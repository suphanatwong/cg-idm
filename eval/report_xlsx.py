"""Excel report for an ablation run of eval/run_eval.py.

Usage:
    python3 eval/report_xlsx.py eval/results/<timestamp>     # -> <timestamp>/report.xlsx
    python3 eval/report_xlsx.py                              # latest results folder

Sheets:
    Summary     one row per condition: correctness rates, mean time, LLM calls, repairs
    Matrix      case x condition: model correct? (ODEs correct / total)
    Runs        one row per (case, condition, repeat): scores, missing / extra compartments
                and parameters, verifier issues, template + modifiers, gaps, time, errors
    Equations   one row per (case, condition, repeat, compartment): generated ODE vs key ODE
    Parse       one row per (case, repeat): parsed ProblemSpec fields vs expected_spec.json
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from openpyxl import Workbook
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

RESULTS = Path(__file__).parent / "results"
MODES = {"raw": "LLM direct (no parse)", "llm": "LLM only", "template": "LLM + template",
         "modifier": "LLM + modifier", "full": "LLM + template + modifier"}
GREEN, RED, GREY = (PatternFill("solid", fgColor=c) for c in ("C6EFCE", "FFC7CE", "EDEDED"))
HEAD = PatternFill("solid", fgColor="1F3864")
WRAP = Alignment(wrap_text=True, vertical="top")


def _j(v) -> str:
    if v in (None, [], {}):
        return ""
    return v if isinstance(v, str) else "; ".join(map(str, v)) if isinstance(v, list) \
        else json.dumps(v, default=str)


def _sheet(wb: Workbook, title: str, header: list[str], rows: list[list],
           widths: dict[str, int] | None = None, bool_cols: tuple = ()) -> None:
    ws = wb.create_sheet(title)
    ws.append(header)
    for c in ws[1]:
        c.font, c.fill = Font(bold=True, color="FFFFFF"), HEAD
        c.alignment = Alignment(wrap_text=True, vertical="center")
    for r in rows:
        ws.append(r)
    for i, h in enumerate(header, 1):
        col = get_column_letter(i)
        ws.column_dimensions[col].width = (widths or {}).get(h, max(10, min(len(h) + 2, 18)))
        for cell in ws[col][1:]:
            cell.alignment = WRAP
        if h in bool_cols and rows:
            rng = f"{col}2:{col}{len(rows) + 1}"
            ws.conditional_formatting.add(rng, CellIsRule(operator="equal", formula=["TRUE"],
                                                          fill=GREEN))
            ws.conditional_formatting.add(rng, CellIsRule(operator="equal", formula=["FALSE"],
                                                          fill=RED))
    ws.freeze_panes = "B2" if title == "Matrix" else "A2"
    ws.auto_filter.ref = ws.dimensions


def load(folder: Path) -> tuple[dict, list[dict]]:
    meta = {}
    if (folder / "summary.json").exists():
        meta = json.loads((folder / "summary.json").read_text()).get("meta", {})
    runs = [json.loads(p.read_text()) for p in sorted(folder.glob("*/*.json"))]
    for r in runs:      # results written before stages were tracked
        if "stage" not in r:
            s = r["score"]
            r["stage"] = ("correct" if s["model_correct"] else "error" if "error" in r
                          else "no ODEs extracted" if not r.get("model", {}).get("ode")
                          else "wrong compartments" if not s["compartments_exact"]
                          else "wrong equations")
    order = list(MODES)
    runs.sort(key=lambda r: (r["case"], r.get("repeat", 0),
                             order.index(r["mode"]) if r["mode"] in order else 99))
    return meta, runs


def write_report(folder: Path) -> Path:
    folder = Path(folder)
    meta, runs = load(folder)
    modes = [m for m in MODES if any(r["mode"] == m for r in runs)]
    wb = Workbook()
    wb.remove(wb.active)

    # ---- Summary
    rows = []
    for m in modes:
        rs = [r for r in runs if r["mode"] == m]
        n = len(rs)
        s = [r["score"] for r in rs]
        mean = lambda xs: round(sum(xs) / len(xs), 2) if xs else None  # noqa: E731
        rows.append([
            MODES[m], n,
            sum(x["model_correct"] for x in s) / n,
            sum(x["verified"] for x in s) / n,
            sum(x["compartments_exact"] for x in s) / n,
            sum(x["params_exact"] for x in s) / n,
            sum(x["ode_correct"] for x in s) / max(1, sum(x["ode_total"] for x in s)),
            mean([r.get("gen_seconds") or 0 for r in rs]),
            mean([(r.get("gen_seconds") or 0) + (r.get("parse_seconds") or 0) for r in rs]),
            mean([r["trace"].get("llm_calls", 0) for r in rs]),
            mean([r["trace"].get("repairs", 0) for r in rs]),
            sum("error" in r for r in rs)])
    _sheet(wb, "Summary",
           ["condition", "runs", "model correct", "verified", "compartments exact",
            "params exact", "ODEs correct", "mean gen time (s)", "mean time incl. parse (s)",
            "mean LLM calls", "mean repairs", "errors"], rows,
           widths={"condition": 28})
    ws = wb["Summary"]
    for row in ws.iter_rows(min_row=2, min_col=3, max_col=7):
        for c in row:
            c.number_format = "0%"
    ws.append([])
    for k, v in meta.items():
        ws.append([k, _j(v)])

    # ---- Matrix
    cases = sorted({r["case"] for r in runs})
    mrows = []
    for c in cases:
        row = [c]
        for m in modes:
            rs = [r for r in runs if r["case"] == c and r["mode"] == m]
            ok = sum(r["score"]["model_correct"] for r in rs)
            ode = sum(r["score"]["ode_correct"] for r in rs)
            tot = sum(r["score"]["ode_total"] for r in rs)
            row.append(f"{ok}/{len(rs)} correct · ODE {ode}/{tot}" if rs else "")
        mrows.append(row)
    _sheet(wb, "Matrix", ["case"] + [MODES[m] for m in modes], mrows,
           widths={"case": 28, **{MODES[m]: 26 for m in modes}})
    ws = wb["Matrix"]
    for row in ws.iter_rows(min_row=2, min_col=2):
        for cell in row:
            v = str(cell.value or "")
            if v:
                ok, n = v.split(" ")[0].split("/")
                cell.fill = GREEN if ok == n else RED if ok == "0" else GREY

    # ---- Runs
    rrows = []
    for r in runs:
        s, t = r["score"], r.get("trace", {})
        b = r.get("score_before_repair") or {}
        first = (t.get("llm_responses") or [None])[0]
        rrows.append([
            r["case"], MODES.get(r["mode"], r["mode"]), r.get("repeat", 0),
            r.get("stage", ""), s["model_correct"], b.get("model_correct"),
            t.get("format_retries", 0), len(t.get("repairs_rejected", [])), s["verified"], s["compartments_exact"], s["params_exact"],
            f"{s['ode_correct']}/{s['ode_total']}",
            _j(s.get("compartments_missing")), _j(s.get("compartments_extra")),
            _j(s.get("params_missing")), _j(s.get("params_extra")),
            _j(r.get("model", {}).get("compartments")), _j(r.get("issues")),
            _j(t.get("issues_before_repair")),
            t.get("start", ""), _j(t.get("modifiers")),
            _j([f"{g['facet']}: want {g['want']}, have {g['have']}" for g in t.get("gaps", [])]),
            _j(t.get("modifier_errors")), _j(t.get("output_fixes")), t.get("composed"),
            t.get("llm_calls", 0), t.get("repairs", 0),
            r.get("gen_seconds"), r.get("parse_seconds"), r.get("error", ""),
            json.dumps(first, default=str)[:3000] if first is not None else ""])
    _sheet(wb, "Runs",
           ["case", "condition", "repeat", "failure stage", "model correct",
            "correct before repair", "format retries", "repairs rejected", "verified", "compartments exact",
            "params exact", "ODEs correct", "compartments missing", "compartments extra",
            "params missing", "params extra", "compartments", "verifier issues (final)",
            "verifier issues (before repair)", "start template", "modifiers", "gaps",
            "modifier errors", "LLM output fixes", "LLM composed", "LLM calls", "repairs", "gen time (s)",
            "parse time (s)", "error", "first LLM answer (raw)"], rrows,
           widths={"case": 26, "condition": 24, "verifier issues (final)": 40,
                   "verifier issues (before repair)": 40, "gaps": 40, "params missing": 24,
                   "params extra": 24, "compartments": 24, "start template": 24,
                   "error": 40, "LLM output fixes": 36, "failure stage": 20,
                   "first LLM answer (raw)": 80},
           bool_cols=("model correct", "correct before repair", "verified",
                      "compartments exact", "params exact"))

    # ---- Stages: where each condition's runs end up (and what repair changed)
    stages = ["correct", "error", "no ODEs extracted", "wrong compartments", "wrong equations"]
    srows = []
    for m in modes:
        rs = [r for r in runs if r["mode"] == m]
        srows.append([MODES[m], len(rs)] + [sum(r.get("stage") == x for r in rs)
                                            for x in stages] + [
            sum(bool((r.get("score_before_repair") or {}).get("model_correct")) for r in rs),
            sum(r["trace"].get("format_retries", 0) > 0 for r in rs),
            sum(r["trace"].get("repairs", 0) > 0 for r in rs),
            sum(bool(r["trace"].get("repairs_rejected")) for r in rs),
            sum(bool(r["trace"].get("output_fixes")) for r in rs)])
    _sheet(wb, "Stages", ["condition", "runs"] + stages + [
        "correct before repair", "runs needing format retry", "runs repaired",
        "runs with a repair rejected", "runs needing output fixes"], srows,
        widths={"condition": 28})

    # ---- Equations
    erows = []
    for r in runs:
        key, model = r.get("key", {}), r.get("model", {})
        match = r["score"].get("ode_match", {})
        comps = list(key.get("compartments", []))
        comps += [c for c in model.get("compartments", []) if c not in comps]
        for c in comps:
            erows.append([r["case"], MODES.get(r["mode"], r["mode"]), r.get("repeat", 0), c,
                          match.get(c) if c in match else None,
                          model.get("ode", {}).get(f"d{c}", "(missing)"),
                          key.get("ode", {}).get(f"d{c}", "(not in key)")])
    _sheet(wb, "Equations", ["case", "condition", "repeat", "compartment", "match",
                             "generated equation", "key equation"], erows,
           widths={"case": 26, "condition": 24, "generated equation": 70,
                   "key equation": 70}, bool_cols=("match",))

    # ---- Parse (once per case x repeat)
    prows, seen = [], set()
    for r in runs:
        k = (r["case"], r.get("repeat", 0))
        if k in seen or not r.get("spec"):          # raw runs have no parse
            continue
        seen.add(k)
        spec, exp, diff = r["spec"], r.get("expected_spec", {}), r.get("spec_diff", {})
        prows.append([r["case"], k[1], not diff, _j(sorted(diff)), r.get("parse_seconds"),
                      spec.get("transmission"), _j(spec.get("hosts")),
                      spec.get("vital_dynamics"), spec.get("latent_period"),
                      spec.get("waning_immunity"), spec.get("recovery"),
                      spec.get("population_structure"), _j(spec.get("groups")),
                      _j([f"{i['name']} [{i['kind'] or 'rate'}] on {i['acts_on']}"
                          + (f" from t={i['start']}" if i.get("start") is not None else "")
                          for i in spec.get("interventions", [])]),
                      _j(spec.get("assumptions")), _j(diff)])
    _sheet(wb, "Parse",
           ["case", "repeat", "parse correct", "fields wrong", "parse time (s)",
            "transmission", "hosts", "vital dynamics", "latent period", "waning immunity",
            "recovery", "population structure", "groups", "interventions", "assumptions",
            "differences (parsed vs expected)"], prows,
           widths={"case": 26, "interventions": 36, "assumptions": 36,
                   "differences (parsed vs expected)": 60, "fields wrong": 24},
           bool_cols=("parse correct",))

    # ---- Prompts: every LLM call of every run, in order (parse calls are shared by the
    # conditions of a case/repeat and listed with each of them)
    cap = 32000                              # Excel's cell limit is 32,767 characters
    prows = []
    for r in runs:
        calls = [{"step": "parse", **c} for c in r.get("parse_calls", [])] + \
            r.get("trace", {}).get("calls", [])
        for i, c in enumerate(calls, 1):
            resp = c.get("response")
            prows.append([r["case"], MODES.get(r["mode"], r["mode"]), r.get("repeat", 0), i,
                          c.get("step", ""), c.get("seconds"),
                          (c.get("prompt") or "")[:cap],
                          json.dumps(resp, indent=1, default=str)[:cap]
                          if resp is not None else "",
                          c.get("error", "")])
    _sheet(wb, "Prompts", ["case", "condition", "repeat", "call #", "step", "time (s)",
                           "prompt", "LLM response", "error"], prows,
           widths={"case": 24, "condition": 22, "step": 18, "prompt": 90,
                   "LLM response": 90, "error": 30})
    for row in wb["Prompts"].iter_rows(min_row=2):
        wb["Prompts"].row_dimensions[row[0].row].height = 150

    out = folder / "report.xlsx"
    wb.save(out)
    return out


if __name__ == "__main__":
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else max(
        (p for p in RESULTS.iterdir() if p.is_dir() and any(p.glob("*/*.json"))),
        key=lambda p: p.name)
    print(write_report(folder))
