"""Ablation eval: every case x every condition, scored against the case's key.

Conditions (eval/pipeline_modes.py MODES):
    raw        LLM direct: question -> LLM -> ODEs, no parse and no repair (the gold
               expected_spec.json is used only to score verifier issues)
    llm        LLM only
    template   LLM + template
    modifier   LLM + modifier
    full       LLM + template + modifier

All conditions except raw share the parsed ProblemSpec (parsed once per case, or the gold
expected_spec.json with --gold-spec) and the same verify -> repair loop.

Usage:
    python3 eval/run_eval.py                              # all cases, all 4 conditions
    python3 eval/run_eval.py lab3_2_malaria_bednet        # specific case(s)
    python3 eval/run_eval.py --modes llm,full             # subset of conditions
    python3 eval/run_eval.py --model qwen3:4b             # another Ollama model
    python3 eval/run_eval.py --model qwen3:4b,qwen3:8b    # one results folder per model
    python3 eval/run_eval.py --no-assumptions             # drop the "Assumptions:" paragraph
    python3 eval/run_eval.py --gold-spec                  # skip LLM parsing
    python3 eval/run_eval.py --no-repair                  # max_repairs = 0
    python3 eval/run_eval.py --repeats 3                  # run each (case, condition) 3x
    python3 eval/run_eval.py --compose auto               # let template/full skip the LLM when
                                                          # the built model has no gaps and
                                                          # verifies (default: always compose,
                                                          # so every condition is "LLM + X")

Output: eval/results/<timestamp>/<condition>/<case>[_r<i>].json, summary.json, summary.md
"""
from __future__ import annotations

import json
import re
import sys
import time
import traceback
import urllib.request
from datetime import datetime
from pathlib import Path

# Run as a script, Python puts eval/ (not the project root) on sys.path; make `cgidm`
# importable even when it is not pip-installed in the active environment.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import sympy as sp  # noqa: E402

import cgidm.llm as llm  # noqa: E402
from cgidm.llm import NUM_PREDICT, THINK, TIMEOUT  # noqa: E402
from cgidm.parse import parse_question  # noqa: E402
from pipeline_modes import MODES, generate  # noqa: E402  (eval/; cgidm/pipeline.py has no modes)
from cgidm.schema import ModelSpec, ProblemSpec  # noqa: E402
from cgidm.verify import parse_expr, verify  # noqa: E402

CASES = Path(__file__).parent / "cases"
OUT = Path(__file__).parent / "results" / datetime.now().strftime("%Y%m%d_%H%M%S")
_TOTAL = re.compile(r"^N(_[A-Za-z0-9_]+)?$")


def _expand_totals(expr: sp.Expr, comps: list[str]) -> sp.Expr:
    """N -> sum of all compartments, N_x -> sum of compartments ending in _x."""
    subs = {}
    for s in expr.free_symbols:
        if _TOTAL.match(s.name):
            sfx = s.name[1:]
            members = [c for c in comps if c.endswith(sfx)] if sfx else comps
            subs[s] = sp.Add(*map(sp.Symbol, members))
    return expr.xreplace(subs)


def ode_match(gen: ModelSpec, key: ModelSpec) -> dict[str, bool | None]:
    """Per key compartment: True if the generated ODE is symbolically equal to the key's
    (totals N expanded), False if different, None if missing or unparsable."""
    out = {}
    for c in key.compartments:
        g = gen.ode.get(f"d{c}")
        if g is None:
            out[c] = None
            continue
        try:
            diff = (_expand_totals(parse_expr(g), gen.compartments)
                    - _expand_totals(parse_expr(key.ode[f"d{c}"]), key.compartments))
            out[c] = sp.simplify(diff) == 0
        except Exception:  # noqa: BLE001
            out[c] = None
    return out


def score(gen: ModelSpec, key: ModelSpec, issues: list[str]) -> dict:
    gc, kc = set(gen.compartments), set(key.compartments)
    # population totals (N, N_h) declared as parameters are not counted as extra
    gp = {q for q in gen.parameters if not _TOTAL.match(q) and q != "t"}
    kp = {q for q in key.parameters if not _TOTAL.match(q) and q != "t"}
    odes = ode_match(gen, key)
    return {
        "verified": not issues,
        "compartments_exact": gc == kc,
        "params_exact": gp == kp,
        "ode_correct": sum(bool(v) for v in odes.values()),
        "ode_total": len(odes),
        "model_correct": gc == kc and all(odes.values()),
        "compartments_missing": sorted(kc - gc), "compartments_extra": sorted(gc - kc),
        "params_missing": sorted(kp - gp), "params_extra": sorted(gp - kp),
        "ode_match": odes,
    }


STAGES = ["correct", "error", "no ODEs extracted", "wrong compartments", "wrong equations"]


def stage(res: dict) -> str:
    """Where the run went wrong, first failure wins."""
    s = res["score"]
    if s["model_correct"]:
        return "correct"
    if "error" in res:
        return "error"
    if not res.get("model", {}).get("ode"):
        return "no ODEs extracted"
    if not s["compartments_exact"]:
        return "wrong compartments"
    return "wrong equations"


NO_ASSUMPTIONS = False   # --no-assumptions


def question_text(case: Path) -> str:
    """The question as the LLM gets it. With --no-assumptions the paragraph that starts with
    "Assumptions:" is dropped; the task statement and the symbol line are kept."""
    q = (case / "question.md").read_text()
    if NO_ASSUMPTIONS:
        q = "\n\n".join(p for p in q.split("\n\n")
                         if not p.lstrip().startswith("Assumptions:"))
    return q


def run_one(case: Path, mode: str, spec: ProblemSpec, key: ModelSpec, max_repairs: int,
            compose: bool | None) -> dict:
    trace: dict = {}
    t0 = time.perf_counter()
    try:
        model, _, issues = generate(question_text(case), spec=spec,
                                    mode=mode, max_repairs=max_repairs, compose=compose,
                                    trace=trace)
    except Exception as e:  # noqa: BLE001 - record and continue with the other runs
        return {"case": case.name, "mode": mode, "error": f"{type(e).__name__}: {e}",
                "traceback": traceback.format_exc(), "trace": trace,
                "gen_seconds": round(time.perf_counter() - t0, 2),
                "score": {"verified": False, "compartments_exact": False,
                          "params_exact": False, "ode_correct": 0,
                          "ode_total": len(key.compartments), "model_correct": False}}
    return {"case": case.name, "mode": mode, "model": model.to_dict(), "issues": issues,
            "score": score(model, key, issues), "trace": trace,
            "score_before_repair": score(ModelSpec.from_dict(trace["pre_repair_model"]), key,
                                         trace.get("issues_before_repair", []))
            if trace.get("pre_repair_model") else None,
            "gen_seconds": round(time.perf_counter() - t0, 2)}


def parse_with_retry(question: str, gold: ProblemSpec, tries: int = 3,
                     calls: list | None = None) -> tuple[ProblemSpec, str | None]:
    """Parse the question; after `tries` failures (bad JSON, wrong types) fall back to the
    gold spec so the conditions still run, and return the error (shown in the Parse sheet)."""
    err = None
    for i in range(tries):
        call: dict = {}
        if calls is not None:
            calls.append(call)
        t0 = time.perf_counter()
        try:
            spec = parse_question(question, trace=call)
            call["seconds"] = round(time.perf_counter() - t0, 2)
            return spec, None
        except Exception as e:  # noqa: BLE001
            err = f"{type(e).__name__}: {e}"
            call.update(error=err, seconds=round(time.perf_counter() - t0, 2))
            print(f"  parse failed ({i + 1}/{tries}): {err}")
    return gold, f"{err} -> used expected_spec.json"


def spec_diff(parsed: ProblemSpec, gold: ProblemSpec) -> dict:
    """Fields where the parsed spec differs from expected_spec.json (assumptions ignored)."""
    a, b = parsed.to_dict(), gold.to_dict()
    out = {}
    for k in b:
        if k in ("assumptions", "disease"):
            continue
        if k == "interventions":
            key = lambda ivs: sorted((i["kind"], i["acts_on"], i["start"]) for i in ivs)  # noqa: E731
            if key(a[k]) != key(b[k]):
                out[k] = {"parsed": key(a[k]), "expected": key(b[k])}
        elif a[k] != b[k]:
            out[k] = {"parsed": a[k], "expected": b[k]}
    return out


def summarize(rows: list[dict], modes: list[str]) -> str:
    cases = sorted({r["case"] for r in rows})
    head = ["case"] + [MODES[m] for m in modes]
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]

    def cell(rs):
        if not rs:
            return "-"
        n = len(rs)
        ok = sum(r["score"]["model_correct"] for r in rs)
        ver = sum(r["score"]["verified"] for r in rs)
        ode = sum(r["score"]["ode_correct"] for r in rs)
        tot = sum(r["score"]["ode_total"] for r in rs)
        err = " ERR" if any("error" in r for r in rs) else ""
        return f"{'✅' if ok == n else '❌'} {ok}/{n} · ODE {ode}/{tot} · ver {ver}/{n}{err}"

    for c in cases:
        lines.append("| " + " | ".join(
            [c] + [cell([r for r in rows if r["case"] == c and r["mode"] == m])
                   for m in modes]) + " |")
    tot = ["**total**"]
    for m in modes:
        rs = [r for r in rows if r["mode"] == m]
        n = len(rs) or 1
        tot.append(f"correct {sum(r['score']['model_correct'] for r in rs)}/{len(rs)} · "
                   f"verified {sum(r['score']['verified'] for r in rs)}/{len(rs)} · "
                   f"LLM calls {sum(r['trace'].get('llm_calls', 0) for r in rs) / n:.1f}/run")
    lines.append("| " + " | ".join(tot) + " |")
    return "\n".join(lines)


def _run(argv: list[str]) -> None:
    gold = "--gold-spec" in argv
    max_repairs = 0 if "--no-repair" in argv else 2
    modes, repeats, names, compose, it = list(MODES), 1, [], True, iter(argv)
    for a in it:
        if a == "--compose":
            compose = {"always": True, "auto": None}[next(it)]
            continue
        if a == "--modes":
            modes = next(it).split(",")
        elif a == "--repeats":
            repeats = int(next(it))
        elif not a.startswith("--"):
            names.append(a)
    if bad := set(modes) - set(MODES):
        sys.exit(f"unknown modes {sorted(bad)}; choose from {list(MODES)}")
    OUT.mkdir(parents=True, exist_ok=True)

    rows = []
    for case in sorted(p for p in CASES.iterdir() if p.is_dir()):
        if names and case.name not in names:
            continue
        key = ModelSpec.from_dict(json.loads((case / "key.json").read_text()))
        gold_spec = ProblemSpec.from_dict(json.loads((case / "expected_spec.json").read_text()))
        for r in range(repeats):
            # one parse per (case, repeat), shared by every condition
            t0 = time.perf_counter()
            spec, parse_error, parse_calls = gold_spec, None, []
            if not gold and set(modes) - {"raw"}:
                spec, parse_error = parse_with_retry(question_text(case),
                                                     gold_spec, calls=parse_calls)
            parse_seconds = 0.0 if gold else round(time.perf_counter() - t0, 2)
            pdiff = spec_diff(spec, gold_spec)
            if parse_error:
                pdiff = {"parse_error": parse_error, **pdiff}
            for mode in modes:
                print(f"\n== {case.name} [{MODES[mode]}]" + (f" r{r}" if repeats > 1 else ""))
                raw = mode == "raw"
                res = run_one(case, mode, gold_spec if raw else spec, key, max_repairs,
                              compose)
                res["stage"] = stage(res)
                res.update(repeat=r, spec=None if raw else spec.to_dict(),
                           expected_spec=gold_spec.to_dict(),
                           spec_diff={} if raw else pdiff,
                           parse_seconds=0.0 if raw else parse_seconds, key=key.to_dict(),
                           parse_calls=[] if raw else parse_calls,
                           key_issues=verify(key, gold_spec if raw else spec))
                d = OUT / mode
                d.mkdir(exist_ok=True)
                fn = f"{case.name}_r{r}.json" if repeats > 1 else f"{case.name}.json"
                (d / fn).write_text(json.dumps(res, indent=2, default=str))
                print(json.dumps({k: v for k, v in res["score"].items() if k != "ode_match"}))
                rows.append(res)

    table = summarize(rows, modes)
    meta = {"model": llm.MODEL, "timeout": TIMEOUT, "num_predict": NUM_PREDICT, "think": THINK,
            "gold_spec": gold, "max_repairs": max_repairs, "repeats": repeats,
            "modes": modes, "compose": "always" if compose else "auto"}
    (OUT / "summary.json").write_text(json.dumps(
        {"meta": meta, "runs": [{"case": r["case"], "mode": r["mode"], "repeat": r["repeat"],
                                 **{k: v for k, v in r["score"].items()},
                                 "llm_calls": r["trace"].get("llm_calls", 0),
                                 "repairs": r["trace"].get("repairs", 0),
                                 "stage": r["stage"],
                                 "format_retries": r["trace"].get("format_retries", 0),
                                 "gen_seconds": r.get("gen_seconds"),
                                 "parse_seconds": r.get("parse_seconds"),
                                 "error": r.get("error")} for r in rows]}, indent=2))
    (OUT / "summary.md").write_text(f"# Ablation results\n\n`{json.dumps(meta)}`\n\n{table}\n")
    print("\n" + table + f"\n\nResults -> {OUT}")
    try:
        from report_xlsx import write_report
        print(f"Excel report -> {write_report(OUT)}")
    except ImportError as e:
        print(f"(no Excel report: {e}; pip install openpyxl, then "
              f"python3 eval/report_xlsx.py {OUT})")


def main(argv: list[str]) -> None:
    """--model a,b,...: run everything once per Ollama model (default: $CGIDM_MODEL), each
    into its own folder eval/results/<timestamp>_<model>/."""
    global OUT, NO_ASSUMPTIONS
    models, rest, it = [llm.MODEL], [], iter(argv)
    for a in it:
        if a == "--model":
            models = next(it).split(",")
        elif a == "--no-assumptions":
            NO_ASSUMPTIONS = True
        else:
            rest.append(a)
    try:
        with urllib.request.urlopen(f"{llm.OLLAMA_URL}/api/tags", timeout=10) as r:
            have = {x["name"] for x in json.loads(r.read())["models"]}
    except OSError as e:
        sys.exit(f"Ollama not reachable at {llm.OLLAMA_URL} ({e}); start it with `ollama serve`")
    have |= {n.removesuffix(":latest") for n in have}
    if missing := [m for m in models if m not in have]:
        sys.exit(f"model(s) not installed: {missing}; installed: {sorted(have)}. "
                 f"Run `ollama pull {missing[0]}` (wait until it finishes).")
    base = OUT
    for m in models:
        llm.MODEL = m                    # chat() reads llm.MODEL at call time
        OUT = base.with_name(f"{base.name}_{re.sub(r'[^A-Za-z0-9.]+', '-', m)}"
                             + ("_noassump" if NO_ASSUMPTIONS else ""))
        print(f"\n######## model {m} -> {OUT}")
        _run(rest)


if __name__ == "__main__":
    main(sys.argv[1:])
