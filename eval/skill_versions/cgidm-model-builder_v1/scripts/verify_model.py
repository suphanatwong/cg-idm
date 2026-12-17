#!/usr/bin/env python3
"""Normalize the JSON shape of a model, then run the rule-based verifier (cgidm.verify).

Checks: one ODE per compartment, declared symbols, a transmission term, flow conservation
(births/deaths/imports zeroed), births/deaths and interventions as the spec asks.

Usage:
  verify_model.py model.json                 # structural checks only
  verify_model.py model.json --spec spec.json  # + spec-dependent checks
  verify_model.py model.json --fix-out clean.json  # save the shape-normalized model

Exit code 0 = no issues, 1 = issues (listed), 2 = no ODE could be read.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import _repo
from scoring import normalize_output  # eval/scoring.py
from cgidm.schema import ModelSpec, ProblemSpec
from cgidm.verify import verify


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("model")
    ap.add_argument("--spec")
    ap.add_argument("--fix-out")
    a = ap.parse_args()

    d, fixes = normalize_output(_repo.load_json(a.model))
    for f in fixes:
        print(f"shape fix: {f}")
    if not d.get("ode"):
        print("NO ODEs could be read: return {compartments, parameters, ode: {dX: expr}}")
        sys.exit(2)
    m = ModelSpec.from_dict({"compartments": d.get("compartments") or
                             [k[1:] for k in d["ode"]],
                             "parameters": d.get("parameters") or {},
                             "ode": d["ode"],
                             "nonconserved": d.get("nonconserved", [])})
    spec = ProblemSpec.from_dict(_repo.load_json(a.spec)) if a.spec else None
    if a.fix_out:
        Path(a.fix_out).write_text(json.dumps(m.to_dict(), indent=2))
    issues = verify(m, spec)
    if not issues:
        print("VERIFIED: no issues")
        return
    print(f"{len(issues)} ISSUE(S):")
    for i in issues:
        print(f"  - {i}")
    sys.exit(1)


if __name__ == "__main__":
    main()
