"""Rescore a run_eval.py results folder with notation synonyms, then rebuild its reports.

Each rule rewrites a symbol in BOTH the answer and the key before they are compared, so a
model written with beta is scored the same as one written with c*rho. The original score is
kept in each result file as "score_unnormalized" (and is what the rescore starts from, so
running the script twice gives the same result).

Usage:
    python3 eval/normalize_eval.py eval/results/<folder> [<folder> ...]
    python3 eval/normalize_eval.py <folder> --rule beta=c*rho --rule gamma=nu
    python3 eval/normalize_eval.py <folder> --undo        # restore the original scores

Default rule: beta = c*rho. With --rule, only the rules given are used. Every
Heaviside(...) switch is also set to 1 in both (intervention on from the start, start time
not scored); --keep-switches turns that off.
Writes: the result JSON files (score, stage, normalization), summary.json, summary.md,
report.xlsx.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import run_eval  # noqa: E402  (score, stage, summarize; nothing runs on import)
from cgidm.schema import ModelSpec  # noqa: E402
from report_xlsx import write_report  # noqa: E402
from scoring import drop_switches, normalize_notation  # noqa: E402

DEFAULT_RULES = {"beta": "c*rho"}


SWITCHES = True   # --keep-switches sets False


def _norm(m: ModelSpec, rules: dict[str, str]) -> ModelSpec:
    m = normalize_notation(m, rules)
    return drop_switches(m) if SWITCHES else m


def rescore(r: dict, rules: dict[str, str] | None) -> bool:
    """Rescore one result in place; rules=None restores the original score."""
    if "score_unnormalized" not in r:
        r["score_unnormalized"] = r["score"]
        if r.get("score_before_repair") is not None:
            r["score_before_repair_unnormalized"] = r["score_before_repair"]
    if rules is None:
        r["score"] = r.pop("score_unnormalized")
        if "score_before_repair_unnormalized" in r:
            r["score_before_repair"] = r.pop("score_before_repair_unnormalized")
        r.pop("normalization", None)
    elif r.get("model") and r.get("key"):
        key = _norm(ModelSpec.from_dict(r["key"]), rules)
        try:
            gen = _norm(ModelSpec.from_dict(r["model"]), rules)
        except Exception:  # noqa: BLE001  (unparsable answer: score it as written)
            gen = ModelSpec.from_dict(r["model"])
        r["score"] = run_eval.score(gen, key, r.get("issues") or [])
        pre = r.get("trace", {}).get("pre_repair_model")
        if pre and r.get("score_before_repair_unnormalized") is not None:
            try:
                g0 = _norm(ModelSpec.from_dict(pre), rules)
            except Exception:  # noqa: BLE001
                g0 = ModelSpec.from_dict(pre)
            r["score_before_repair"] = run_eval.score(
                g0, key, r.get("trace", {}).get("issues_before_repair") or [])
        r["normalization"] = {**rules, "Heaviside": "1"} if SWITCHES else rules
    else:
        return False                      # error run, no model: nothing to rescore
    r["stage"] = run_eval.stage(r)
    return True


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folders", nargs="+", type=Path)
    ap.add_argument("--rule", action="append", default=[],
                    help="symbol=expression, e.g. beta=c*rho (repeatable)")
    ap.add_argument("--undo", action="store_true", help="restore the original scores")
    ap.add_argument("--keep-switches", action="store_true",
                    help="score Heaviside switches as written")
    a = ap.parse_args()
    global SWITCHES
    SWITCHES = not a.keep_switches
    rules = None if a.undo else (dict(x.split("=", 1) for x in a.rule) or DEFAULT_RULES)

    for folder in a.folders:
        files = sorted(folder.glob("*/*.json"))
        if not files:
            print(f"{folder}: no result files")
            continue
        runs, before, after = [], 0, 0
        for p in files:
            r = json.loads(p.read_text())
            before += bool((r.get("score_unnormalized") or r["score"]).get("model_correct"))
            rescore(r, rules)
            after += bool(r["score"].get("model_correct"))
            p.write_text(json.dumps(r, indent=2, default=str))
            runs.append(r)
        modes = [m for m in run_eval.MODES if any(r["mode"] == m for r in runs)]
        summ = folder / "summary.json"
        if summ.exists():
            d = json.loads(summ.read_text())
            d["runs"] = runs
            d.setdefault("meta", {})["normalization"] = rules
            summ.write_text(json.dumps(d, indent=2, default=str))
        (folder / "summary.md").write_text(run_eval.summarize(runs, modes) + "\n")
        print(f"{folder}: correct {before} -> {after} of {len(runs)} "
              f"({'original scores' if rules is None else {**rules, **({'Heaviside': '1'} if SWITCHES else {})}})")
        print(f"  report -> {write_report(folder)}")


if __name__ == "__main__":
    main()
