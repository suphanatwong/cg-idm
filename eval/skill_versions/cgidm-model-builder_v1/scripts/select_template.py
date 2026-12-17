#!/usr/bin/env python3
"""ProblemSpec JSON -> best template + modifiers, remaining gaps, and the built model.

This is the deterministic half of the pipeline (cgidm.pipeline.select_for + catalog.build).
The built model is the starting point; every gap listed must still be closed by hand.

Usage:
  select_template.py spec.json                  # print selection + built model
  select_template.py spec.json --out built.json # also save the built model (ModelSpec JSON)
  select_template.py spec.json --no-modifiers   # templates only (the "template" ablation)
  echo '{...}' | select_template.py -
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import _repo
from cgidm.catalog import build, select, spec_args, spec_features
from cgidm.pipeline import _gaps_text
from cgidm.schema import ProblemSpec


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("spec")
    ap.add_argument("--out")
    ap.add_argument("--no-modifiers", action="store_true")
    a = ap.parse_args()

    spec = ProblemSpec.from_dict(_repo.load_json(a.spec))
    if ign := spec.assumptions.get("ignored_fields"):
        print(f"WARNING: unknown spec fields ignored: {sorted(ign)}")
    sel = select(spec_features(spec), groups=spec.groups or None, args=spec_args(spec),
                 use_modifiers=not a.no_modifiers)
    errors: list[str] = []
    tpl = build(sel, errors=errors)

    print(f"TEMPLATE   {sel.template}")
    print(f"MODIFIERS  {sel.modifiers or '(none)'}")
    print(f"COST       {sel.cost}   (0 = the built model already has every wanted facet)")
    if sel.args:
        print(f"ARGS       {json.dumps(sel.args)}")
    print("GAPS       " + ("(none)" if not sel.gaps else ""))
    if sel.gaps:
        print(_gaps_text(sel.gaps))
    if errors:
        print(f"MODIFIER ERRORS {errors}")
    if skipped := tpl.get("parameter_effects_skipped"):
        print(f"PARAMETER EFFECTS NOT APPLIED (add them by hand): {skipped}")
    print("ALTERNATIVES " + ", ".join(f"{x['template']}+{x['modifiers']} (cost {x['cost']})"
                                      for x in sel.alternatives))
    if tpl.get("equivalent_published"):
        print(f"PUBLISHED EQUIVALENT {tpl['equivalent_published']}")
    model = {k: tpl[k] for k in ("compartments", "parameters", "ode")}
    if tpl.get("nonconserved"):
        model["nonconserved"] = tpl["nonconserved"]
    print("\nBUILT MODEL")
    print(json.dumps(model, indent=2))
    if a.out:
        Path(a.out).write_text(json.dumps(model, indent=2))
        print(f"\nsaved -> {a.out}")


if __name__ == "__main__":
    main()
