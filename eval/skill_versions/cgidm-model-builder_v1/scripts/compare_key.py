#!/usr/bin/env python3
"""Score a model against a reference key exactly as the eval does (eval/run_eval.score):
compartments/parameters missing or extra, and per-compartment symbolic ODE equality with
totals N, N_x expanded. Prints the differing ODEs side by side.

Usage:
  compare_key.py model.json key.json
  compare_key.py model.json eval/cases/lab3_1_malaria      # a case folder: uses key.json

Exit code 0 = model_correct, 1 = not.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import _repo
import sympy as sp
from cgidm.schema import ModelSpec
from cgidm.verify import parse_expr
from scoring import _expand_totals, score  # eval/scoring.py


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("model")
    ap.add_argument("key")
    a = ap.parse_args()
    kp = Path(a.key)
    kp = kp / "key.json" if kp.is_dir() else kp
    gen = ModelSpec.from_dict(_repo.load_json(a.model))
    key = ModelSpec.from_dict(_repo.load_json(str(kp)))
    s = score(gen, key, [])
    print(f"model_correct       {s['model_correct']}")
    print(f"ODEs equal          {s['ode_correct']}/{s['ode_total']}")
    for k in ("compartments_missing", "compartments_extra", "params_missing", "params_extra"):
        if s[k]:
            print(f"{k:19} {s[k]}")
    for c, ok in s["ode_match"].items():
        if ok:
            continue
        g = gen.ode.get(f"d{c}")
        print(f"\nd{c}: {'MISSING/UNPARSABLE' if ok is None else 'DIFFERS'}")
        print(f"  model: {g}")
        print(f"  key:   {key.ode[f'd{c}']}")
        if ok is False:
            diff = sp.simplify(_expand_totals(parse_expr(g), gen.compartments)
                               - _expand_totals(parse_expr(key.ode[f"d{c}"]), key.compartments))
            print(f"  model - key = {diff}")
    sys.exit(0 if s["model_correct"] else 1)


if __name__ == "__main__":
    main()
