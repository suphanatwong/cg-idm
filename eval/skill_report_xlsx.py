"""Excel report for the skill ablation (eval/run_skill_ablation.py), in the style of
eval/report_xlsx.py.

Usage:
    python3 eval/skill_report_xlsx.py                    # all skill_* folders
        -> eval/results/skill_ablation_report.xlsx, plus <folder>/report.xlsx for each
    python3 eval/skill_report_xlsx.py <folder> [...]     # only these folders

Folders with the same agent model are pooled (e.g. a model's conditions 1-3 and its lite
conditions 4-6 run in two folders).

Sheets:
    Findings    what each experiment showed, from eval/results/findings.json (kept up to date
                by hand after every experiment; first sheet)
    Summary     one row per (agent model, condition): correctness rates with 95% Wilson
                intervals, read question.md, turns, time, tokens, cost, errors
    Stats       Fisher exact tests between conditions, per agent model
    Structural  notation-free structural level per (agent model, condition): equivalent to
                the key / nested (key is a special case or generalisation) / same flows,
                parameters tied differently / different / no model
    Matrix      case x (agent model, condition): correct runs · ODEs correct
    Stages      where each condition's runs end up (correct / wrong equations / ...)
    Runs        one row per run: scores, missing / extra symbols, verifier issues, tools,
                skill scripts and references used, hook rejections, effort, error
    Equations   one row per (run, compartment): generated ODE vs key ODE
    Transcript  every tool call of every run, in order, with its (truncated) result
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from openpyxl import Workbook
from scipy.stats import fisher_exact

from report_xlsx import GREEN, GREY, RED, _j, _sheet
from skill_ablation_report import COND_LABEL, CONDITIONS, RESULTS, wilson
from skill_ablation_report import label as _label
from skill_ablation_report import load
from structural_score import structural_score
import run_skill_ablation  # noqa: F401  (puts the repo on sys.path)
from cgidm.schema import ModelSpec

LEVELS = ["equivalent", "nested", "same flows", "different", "no model"]


def label(plan: dict, folder: Path) -> str:
    l = _label(plan, folder)
    if plan.get("question_part") == "first":
        l = l[:-1] + ", first paragraph only)"
    return l


def _struct(r: dict) -> dict | None:
    """Structural score: stored by the runner, else computed here (not written back)."""
    s = (r.get("score") or {}).get("structural")
    if s is None and r.get("model") and r.get("case"):
        key = _key(r["case"])
        try:
            s = (structural_score(ModelSpec.from_dict(r["model"]), ModelSpec.from_dict(key))
                 if key else None)
        except Exception as e:  # noqa: BLE001
            s = {"reason": f"scorer error: {e}"}
    return s


def level(r: dict) -> str:
    s = r.get("_struct")
    if not r.get("model") or s is None:
        return "no model"
    if s.get("structural_correct"):
        return "equivalent"
    if s.get("nested"):
        return "nested"
    if s.get("same_flows"):
        return "same flows"
    return "different"

REPO = Path(__file__).resolve().parent.parent
CASES = REPO / "eval" / "cases"
STAGES = ["correct", "wrong equations", "wrong compartments", "no model.json",
          "unreadable model.json", "timeout", "error"]
CAP = 32000  # Excel's cell limit is 32,767 characters


def _ci(k: int, n: int) -> str:
    lo, hi = wilson(k, n)
    return f"{lo:.0%}–{hi:.0%}"


def _mean(xs) -> float | None:
    xs = [x for x in xs if x is not None]
    return round(sum(xs) / len(xs), 2) if xs else None


def _median(xs) -> float | None:
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return None
    m = len(xs) // 2
    return round(xs[m] if len(xs) % 2 else (xs[m - 1] + xs[m]) / 2, 2)


def _key(case: str) -> dict:
    p = CASES / case / "key.json"
    return json.loads(p.read_text()) if p.exists() else {}


def _tool_calls(tp: Path) -> list[tuple[str, str, str]]:
    """(tool, input, result) for every tool call in a stream-json transcript."""
    if not tp.exists():
        return []
    calls, results = [], {}
    for line in tp.read_text().splitlines():
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        msg = ev.get("message") if isinstance(ev, dict) else None
        content = msg.get("content") if isinstance(msg, dict) else None
        if not isinstance(content, list):
            continue
        for b in content:
            if not isinstance(b, dict):
                continue
            if b.get("type") == "tool_use":
                calls.append((b.get("id"), b.get("name"), json.dumps(b.get("input"))))
            elif b.get("type") == "tool_result":
                c = b.get("content")
                if isinstance(c, list):
                    c = "\n".join(x.get("text", "") for x in c if isinstance(x, dict))
                results[b.get("tool_use_id")] = str(c)
    return [(n, i, results.get(k, "")) for k, n, i in calls]


def collect(folders: list[Path]) -> tuple[list[dict], list[str]]:
    runs, models = [], []
    for f in folders:
        plan, rows = load(f)
        m = label(plan, f)
        if m not in models:
            models.append(m)
        for r in rows:
            r["_model"], r["_folder"] = m, f.name
            r["_struct"] = _struct(r)
            r["_level"] = level(r)
        runs += rows
    runs.sort(key=lambda r: (models.index(r["_model"]), r["case"], r["repeat"],
                             CONDITIONS.index(r["condition"])))
    return runs, models


def write(folders: list[Path], out: Path) -> Path:
    runs, models = collect(folders)
    groups = [(m, c) for m in models for c in CONDITIONS
              if any(r["_model"] == m and r["condition"] == c for r in runs)]
    sel = lambda m, c: [r for r in runs if r["_model"] == m and r["condition"] == c]  # noqa
    wb = Workbook()
    wb.remove(wb.active)

    # ---- Findings (eval/results/findings.json), newest first
    fpath = RESULTS / "findings.json"
    found = json.loads(fpath.read_text()) if fpath.exists() else []
    names = {f.name for f in folders}
    if len(folders) == 1:  # per-folder workbook: only the findings about this folder
        found = [x for x in found if names & set(x.get("folders") or [])]
    _sheet(wb, "Findings", ["date", "experiment", "finding", "evidence (sheet / column)",
                            "status", "results folders"],
           [[x.get("date"), x.get("experiment"), x.get("finding"), x.get("evidence"),
             x.get("status"), "\n".join(x.get("folders") or [])]
            for x in sorted(found, key=lambda x: x.get("date", ""), reverse=True)],
           widths={"date": 11, "experiment": 34, "finding": 100,
                   "evidence (sheet / column)": 30, "status": 24, "results folders": 48})

    # ---- Summary
    rows = []
    for m, c in groups:
        rs = sel(m, c)
        n = len(rs)
        s = [r.get("score") or {} for r in rs]
        k = sum(r["_stage"] == "correct" for r in rs)
        readq = [r for r in rs if r.get("read_question")]
        rows.append([
            m, COND_LABEL[c], n, k / n, _ci(k, n),
            sum(bool(x.get("verified")) for x in s) / n,
            sum(bool(x.get("compartments_exact")) for x in s) / n,
            sum(bool(x.get("params_exact")) for x in s) / n,
            sum(x.get("ode_correct", 0) for x in s) / max(1, sum(x.get("ode_total", 0)
                                                                for x in s)),
            len(readq) / n,
            (sum(r["_stage"] == "correct" for r in readq) / len(readq)) if readq else None,
            sum(r["_level"] == "equivalent" for r in rs) / n,
            sum(r["_level"] in ("equivalent", "nested") for r in rs) / n,
            sum(r["_level"] in ("equivalent", "nested", "same flows") for r in rs) / n,
            _median([r.get("num_turns") for r in rs]),
            _median([r.get("wall_s") for r in rs]),
            _median([r.get("input_tokens") for r in rs]),
            _median([r.get("output_tokens") for r in rs]),
            _mean([r.get("cost_usd") for r in rs]) if rs[0].get("backend") != "ollama"
            else None,
            sum(bool(r.get("error")) for r in rs)])
    _sheet(wb, "Summary",
           ["agent model", "condition", "runs", "model correct", "95% CI",
            "verified",
            "compartments exact", "params exact", "ODEs correct", "read question.md",
            "correct | read question", "structural: equivalent",
            "structural: nested or better", "structural: same flows or better", "median turns", "median time (s)",
            "median input tokens", "median output tokens", "mean cost ($)", "errors"],
           rows, widths={"agent model": 34, "condition": 30, "95% CI": 12})
    ws = wb["Summary"]
    for row in ws.iter_rows(min_row=2):
        for i in (3, 5, 6, 7, 8, 9, 10, 11, 12, 13):
            row[i].number_format = "0%"

    # ---- Stats: Fisher exact tests between conditions of one agent model
    srows = []
    for m in models:
        cs = [c for mm, c in groups if mm == m]
        for i, a in enumerate(cs):
            for b in cs[i + 1:]:
                ra, rb = sel(m, a), sel(m, b)
                ka = sum(r["_stage"] == "correct" for r in ra)
                kb = sum(r["_stage"] == "correct" for r in rb)
                if ka + kb in (0, len(ra) + len(rb)):
                    p = 1.0
                else:
                    p = fisher_exact([[ka, len(ra) - ka], [kb, len(rb) - kb]])[1]
                srows.append([m, COND_LABEL[a], f"{ka}/{len(ra)}", COND_LABEL[b],
                              f"{kb}/{len(rb)}", round(float(p), 4), bool(p < 0.05)])
    _sheet(wb, "Stats", ["agent model", "condition A", "A correct", "condition B",
                         "B correct", "Fisher exact p (two-sided)", "p < 0.05"], srows,
           widths={"agent model": 34, "condition A": 30, "condition B": 30},
           bool_cols=("p < 0.05",))
    ws = wb["Stats"]
    ws.append([])
    ws.append(["Runs of the same case are not independent and no correction for multiple "
               "comparisons is applied: read p-values as descriptive."])

    # ---- Structural
    _sheet(wb, "Structural", ["agent model", "condition", "runs"] + LEVELS
           + ["nested or better", "95% CI (nested or better)"],
           [[m, COND_LABEL[c], len(sel(m, c))]
            + [sum(r["_level"] == x for r in sel(m, c)) for x in LEVELS]
            + [sum(r["_level"] in ("equivalent", "nested") for r in sel(m, c)),
               _ci(sum(r["_level"] in ("equivalent", "nested") for r in sel(m, c)),
                   len(sel(m, c)))]
            for m, c in groups],
           widths={"agent model": 34, "condition": 30})
    ws = wb["Structural"]
    ws.append([])
    for t in ["Notation-free scoring (eval/structural_score.py): compartments are matched by "
              "permutation and each ODE's flows (state part of every term) must match the key.",
              "equivalent: each model reproduces the other for some parameter values (same "
              "model, other names or parameterisation).",
              "nested: one model is a special case of the other (e.g. births = mu*N, one death "
              "rate shared by all compartments).",
              "same flows: same flows between the same compartments, parameters tied "
              "differently in both directions.",
              "different: flows differ under every compartment mapping (or a different number "
              "of compartments)."]:
        ws.append([t])

    # ---- Matrix
    cases = sorted({r["case"] for r in runs})
    heads = [f"{m} · {COND_LABEL[c]}" for m, c in groups]
    mrows = []
    for cs in cases:
        row = [cs]
        for m, c in groups:
            rs = [r for r in sel(m, c) if r["case"] == cs]
            ok = sum(r["_stage"] == "correct" for r in rs)
            ode = sum((r.get("score") or {}).get("ode_correct", 0) for r in rs)
            tot = sum((r.get("score") or {}).get("ode_total", 0) for r in rs)
            row.append(f"{ok}/{len(rs)} correct · ODE {ode}/{tot}" if rs else "")
        mrows.append(row)
    _sheet(wb, "Matrix", ["case"] + heads, mrows,
           widths={"case": 28, **{h: 26 for h in heads}})
    ws = wb["Matrix"]
    for row in ws.iter_rows(min_row=2, min_col=2):
        for cell in row:
            v = str(cell.value or "")
            if v:
                ok, n = v.split(" ")[0].split("/")
                cell.fill = GREEN if ok == n else RED if ok == "0" else GREY

    # ---- Stages
    _sheet(wb, "Stages", ["agent model", "condition", "runs"] + STAGES + [
        "read question.md", "used a skill script", "used a reference",
        "hook rejected a write", "lenient JSON re-parse"],
        [[m, COND_LABEL[c], len(sel(m, c))]
         + [sum(r["_stage"] == x for r in sel(m, c)) for x in STAGES]
         + [sum(bool(r.get("read_question")) for r in sel(m, c)),
            sum(bool(r.get("scripts")) for r in sel(m, c)),
            sum(bool(r.get("refs")) for r in sel(m, c)),
            sum(bool(r.get("hook_denials")) for r in sel(m, c)),
            sum(bool(r.get("output_fixes")) and any("\\n" in f for f in r["output_fixes"])
                for r in sel(m, c))]
         for m, c in groups],
        widths={"agent model": 34, "condition": 30})

    # ---- Runs
    rrows = []
    for r in runs:
        s, mdl = r.get("score") or {}, r.get("model") or {}
        rrows.append([
            r["_model"], r["case"], COND_LABEL[r["condition"]], r["repeat"], r["_stage"],
            r["_level"], (r["_struct"] or {}).get("reason", ""),
            _j((r["_struct"] or {}).get("mapping")),
            s.get("model_correct"), s.get("verified"), s.get("compartments_exact"),
            s.get("params_exact"), f"{s.get('ode_correct', 0)}/{s.get('ode_total', 0)}",
            _j(s.get("compartments_missing")), _j(s.get("compartments_extra")),
            _j(s.get("params_missing")), _j(s.get("params_extra")),
            _j(mdl.get("compartments")), _j(sorted((mdl.get("parameters") or {}))),
            _j(r.get("issues")), bool(r.get("read_question")),
            _j(dict(r.get("tools") or {})), _j(dict(r.get("scripts") or {})),
            _j(dict(r.get("refs") or {})), r.get("hook_denials"), r.get("route_calls"),
            _j(r.get("templates")),
            _j(r.get("output_fixes")), r.get("num_turns"), r.get("wall_s"),
            r.get("input_tokens"), r.get("output_tokens"), r.get("max_call_input_tokens"),
            r.get("cost_usd"), r.get("error", ""), (r.get("final_text") or "")[:CAP],
            r["_folder"]])
    _sheet(wb, "Runs",
           ["agent model", "case", "condition", "repeat", "failure stage", "structural level",
            "structural reason", "compartment mapping", "model correct",
            "verified", "compartments exact", "params exact", "ODEs correct",
            "compartments missing", "compartments extra", "params missing", "params extra",
            "compartments", "parameters", "verifier issues (gold spec)", "read question.md",
            "tool calls", "skill scripts used", "references read", "hook rejections",
            "router answers", "routed templates",
            "output fixes", "turns", "time (s)", "input tokens", "output tokens",
            "max prompt / call", "cost ($)", "error", "final reply", "results folder"], rrows,
           widths={"agent model": 26, "case": 26, "condition": 26, "failure stage": 18,
                   "verifier issues (gold spec)": 40, "tool calls": 24, "parameters": 30,
                   "compartments": 22, "params missing": 22, "params extra": 22,
                   "error": 36, "final reply": 80, "output fixes": 30,
                   "results folder": 36, "structural reason": 40,
                   "compartment mapping": 30},
           bool_cols=("model correct", "verified", "compartments exact", "params exact",
                      "read question.md"))

    # ---- Equations
    erows = []
    keys = {c: _key(c) for c in cases}
    for r in runs:
        key, mdl = keys[r["case"]], r.get("model") or {}
        match = (r.get("score") or {}).get("ode_match") or {}
        comps = list(key.get("compartments", []))
        comps += [c for c in (mdl.get("compartments") or []) if c not in comps]
        for c in comps:
            erows.append([r["_model"], r["case"], COND_LABEL[r["condition"]], r["repeat"], c,
                          match.get(c) if c in match else None,
                          (mdl.get("ode") or {}).get(f"d{c}", "(missing)"),
                          key.get("ode", {}).get(f"d{c}", "(not in key)")])
    _sheet(wb, "Equations", ["agent model", "case", "condition", "repeat", "compartment",
                             "match", "generated equation", "key equation"], erows,
           widths={"agent model": 26, "case": 26, "condition": 26,
                   "generated equation": 70, "key equation": 70}, bool_cols=("match",))

    # ---- Transcript: the agent's tool calls, in order
    trows = []
    for r in runs:
        for i, (name, inp, res) in enumerate(_tool_calls(r["_dir"] / "transcript.jsonl"), 1):
            trows.append([r["_model"], r["case"], COND_LABEL[r["condition"]], r["repeat"], i,
                          name, inp[:CAP], res[:CAP]])
    _sheet(wb, "Transcript", ["agent model", "case", "condition", "repeat", "call #", "tool",
                              "input", "result"], trows,
           widths={"agent model": 26, "case": 24, "condition": 26, "input": 90,
                   "result": 90})
    for row in wb["Transcript"].iter_rows(min_row=2):
        wb["Transcript"].row_dimensions[row[0].row].height = 120

    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("folders", nargs="*")
    ap.add_argument("--out", default=None, help="combined workbook path")
    ap.add_argument("--no-per-folder", action="store_true")
    a = ap.parse_args()
    folders = ([Path(f).resolve() for f in a.folders]
               or sorted(d for d in RESULTS.glob("skill_*") if d.is_dir()))
    folders = [f for f in folders if any(f.glob("*/*/result.json"))]
    if not a.no_per_folder:
        for f in folders:
            print(write([f], f / "report.xlsx"))
    print(write(folders, Path(a.out) if a.out else RESULTS / "skill_ablation_report.xlsx"))


if __name__ == "__main__":
    main()
