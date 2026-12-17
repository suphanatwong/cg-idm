#!/usr/bin/env python3
"""Summarize an eval results folder (eval/results/<timestamp>[_<model>]/).

Prints: run settings, correct-rate per condition, failure stages per condition, a
case x condition matrix, and for each failed run its first verifier issues and the
ODEs that differ from the key. Default folder: the newest one.

Usage:
  eval_status.py                       # newest results folder
  eval_status.py eval/results/20261204_125429_qwen3-4b
  eval_status.py --case lab3_2_malaria_bednet --mode full   # one run in detail
  eval_status.py --compare A B         # two folders side by side (e.g. two models)
"""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

import _repo

RESULTS = _repo.ROOT / "eval" / "results"
STAGES = ["correct", "error", "no ODEs extracted", "wrong compartments", "wrong equations"]


def _folder(p: str | None) -> Path:
    if p:
        return Path(p)
    done = sorted(d for d in RESULTS.iterdir() if (d / "summary.json").exists())
    if not done:
        raise SystemExit(f"no finished results in {RESULTS}")
    return done[-1]


def _runs(folder: Path) -> tuple[dict, list[dict]]:
    s = json.loads((folder / "summary.json").read_text())
    return s["meta"], s["runs"]


def overview(folder: Path) -> None:
    meta, runs = _runs(folder)
    print(f"{folder}\n{json.dumps(meta)}\n")
    modes = meta["modes"]
    by = defaultdict(list)
    for r in runs:
        by[r["mode"]].append(r)
    print(f"{'condition':10} correct  " + "  ".join(f"{s[:12]:>12}" for s in STAGES)
          + "   mean s")
    for m in modes:
        rs = by[m]
        st = Counter(r.get("stage") for r in rs)
        secs = [r.get("gen_seconds") or 0 for r in rs]
        print(f"{m:10} {sum(r['model_correct'] for r in rs):>3}/{len(rs):<3} "
              + "  ".join(f"{st.get(s, 0):>12}" for s in STAGES)
              + f"   {sum(secs) / max(len(secs), 1):7.1f}")
    cases = sorted({r["case"] for r in runs})
    print("\n" + f"{'case':30}" + "".join(f"{m:>10}" for m in modes))
    cell = {(r["case"], r["mode"]): r for r in runs}
    for c in cases:
        row = []
        for m in modes:
            r = cell.get((c, m))
            row.append("-" if not r else "OK" if r["model_correct"]
                       else f"{r['ode_correct']}/{r['ode_total']}")
        print(f"{c:30}" + "".join(f"{x:>10}" for x in row))
    print("\n(OK = matches key; a/b = ODEs equal to the key out of b)")
    print("\nFAILURES")
    for r in runs:
        if r["model_correct"]:
            continue
        bits = [r.get("stage", "?")]
        for k in ("compartments_missing", "compartments_extra", "params_missing",
                  "params_extra"):
            if r.get(k):
                bits.append(f"{k}={r[k]}")
        if r.get("error"):
            bits.append(f"error={r['error'][:80]}")
        print(f"  {r['case']:28} {r['mode']:9} " + "; ".join(bits))
    print(f"\nDetail: eval_status.py {folder} --case <case> --mode <condition>")


def detail(folder: Path, case: str, mode: str) -> None:
    hits = sorted((folder / mode).glob(f"{case}*.json"))
    if not hits:
        raise SystemExit(f"no run file {folder / mode / case}.json")
    for p in hits:
        r = json.loads(p.read_text())
        tr = r.get("trace", {})
        print(f"== {p.name}  stage={r.get('stage')}  llm_calls={tr.get('llm_calls')} "
              f"repairs={tr.get('repairs', 0)} format_retries={tr.get('format_retries', 0)}")
        if r.get("spec_diff"):
            print(f"spec_diff (parsed vs gold): {json.dumps(r['spec_diff'])}")
        if r.get("error"):
            print(f"ERROR {r['error']}")
        print(f"issues before repair: {tr.get('issues_before_repair')}")
        print(f"issues after:         {r.get('issues')}")
        if tr.get("repairs_rejected"):
            print(f"repairs rejected: {len(tr['repairs_rejected'])}")
        if tr.get("output_fixes"):
            print(f"output fixes: {tr['output_fixes']}")
        sb = r.get("score_before_repair")
        if sb:
            print(f"correct before repair: {sb.get('model_correct')}")
        model, key = r.get("model", {}), r.get("key", {})
        for c, ok in r["score"].get("ode_match", {}).items():
            mark = "==" if ok else "!="
            print(f"  d{c}: {mark}\n     model {model.get('ode', {}).get('d' + c)}\n"
                  f"     key   {key.get('ode', {}).get('d' + c)}")
        print(f"steps: {[c.get('step') for c in tr.get('calls', [])]}\n")


def compare(a: Path, b: Path) -> None:
    (ma, ra), (mb, rb) = _runs(a), _runs(b)
    print(f"A {a.name} ({ma['model']})\nB {b.name} ({mb['model']})\n")
    ca = {(r["case"], r["mode"]): r["model_correct"] for r in ra}
    cb = {(r["case"], r["mode"]): r["model_correct"] for r in rb}
    for m in dict.fromkeys(ma["modes"] + mb["modes"]):
        sa = [v for (c, mm), v in ca.items() if mm == m]
        sb = [v for (c, mm), v in cb.items() if mm == m]
        print(f"{m:10} A {sum(sa)}/{len(sa)}   B {sum(sb)}/{len(sb)}")
    diff = [k for k in ca.keys() & cb.keys() if ca[k] != cb[k]]
    for c, m in sorted(diff):
        print(f"  {c:28} {m:9} A={'OK' if ca[(c, m)] else 'x'} B={'OK' if cb[(c, m)] else 'x'}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("folder", nargs="?")
    ap.add_argument("--case")
    ap.add_argument("--mode", default="full")
    ap.add_argument("--compare", nargs=2)
    a = ap.parse_args()
    if a.compare:
        compare(Path(a.compare[0]), Path(a.compare[1]))
    elif a.case:
        detail(_folder(a.folder), a.case, a.mode)
    else:
        overview(_folder(a.folder))


if __name__ == "__main__":
    main()
