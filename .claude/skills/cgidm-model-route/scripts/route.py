#!/usr/bin/env python3
"""Router: spec.json (what the question asks for) -> the closest published template.

Step 2 of the route skill. The LLM has parsed the question into spec.json (step 1); this
script does the deterministic part of the cg-idm pipeline:
  cgidm.parse.check_interventions  keyword fixes against question.md (if present)
  cgidm.catalog.select + build      best template + modifiers, gaps, built model
and prints a short text the LLM uses as its reference model (step 3).

Usage:  route.py spec.json [--question question.md]
Normally run by hook_route.py after every Write/Edit of spec.json; it can also be run by hand.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import _repo  # noqa: F401  (puts the repo on sys.path)
from cgidm.catalog import build, select, spec_args, spec_features
from cgidm.parse import check_interventions
from cgidm.pipeline import _gaps_text
from cgidm.ontology import FACETS
from cgidm.schema import ProblemSpec

MARK = "[router]"


def _citation(tpl: dict) -> str:
    refs = tpl.get("references") or []
    return refs[0].get("citation", "") if refs and isinstance(refs[0], dict) else ""


def route(spec_d: dict, question: str | None = None) -> tuple[str, dict]:
    """(text for the LLM, reference info saved for the model.json check)."""
    spec = ProblemSpec.from_dict(spec_d)
    fixes: list[str] = []
    # groups are sub-populations of one species, never the hosts themselves
    host_like = {h.lower() for h in spec.hosts} | {"human", "humans", "h", "mosquito",
                                                   "mosquitoes", "mosquitos", "m", "vector",
                                                   "vectors", "v", "host", "hosts"}
    if spec.groups and (len(spec.hosts) > 1 or spec.transmission == "vector") \
            and all(g.lower() in host_like for g in spec.groups):
        fixes.append(f"groups {spec.groups} removed: hosts are not groups")
        spec.groups = []
    # a kind outside the ontology (e.g. "intervention", "bed net") is a rate-changing
    # intervention: kind "" so it is listed below as something to add
    known = set(FACETS["interventions"]["values"])
    for iv in spec.interventions:
        if iv.kind and iv.kind not in known:
            fixes.append(f"{iv.name}: kind {iv.kind!r} -> \"\" (changes a rate)")
            iv.kind = ""
    if question:
        spec = check_interventions(question, spec)
        fixes += spec.assumptions.pop("parse_corrections", [])
        # model names the question states outright (SIS, SIRS, SEIR...) override the spec
        names = {w.upper() for w in re.findall(r"\b(SEIRS|SEIR|SIRS|SIS|SIR|SEIS|SI)\b",
                                               question, re.I)}
        # plain "SI" (infected for life), unless SIS is also named (vector models: hosts
        # SIS, vectors SI) or the infection is vector-borne
        if ("SI" in names and not names & {"SIS", "SIR", "SIRS", "SEIR", "SEIRS", "SEIS"}
                and spec.transmission != "vector" and len(spec.hosts) < 2
                and spec.recovery != "none"):
            spec.recovery = "none"
            fixes.append("recovery -> none (the question says SI: infected for life)")
        if "SIS" in names and spec.recovery != "susceptible":
            spec.recovery = "susceptible"
            fixes.append("recovery -> susceptible (the question says SIS)")
        if names & {"SIRS", "SEIRS"} and not spec.waning_immunity:
            spec.waning_immunity = True
            fixes.append("waning_immunity -> true (the question says SIRS)")
        if names & {"SEIR", "SEIRS", "SEIS"} and not spec.latent_period:
            spec.latent_period = True
            fixes.append("latent_period -> true (the question names an E class)")
    sel = select(spec_features(spec), groups=spec.groups or None, args=spec_args(spec))
    errors: list[str] = []
    tpl = build(sel, errors=errors)
    model = {k: tpl[k] for k in ("compartments", "parameters", "ode")}

    L = [f"{MARK} spec.json was routed to a published template.",
         f"TEMPLATE: {sel.template}" + (f" + modifiers {sel.modifiers}" if sel.modifiers
                                        else ""),
         ]
    if c := _citation(tpl):
        L.append(f"SOURCE: {c}")
    if fixes:
        L.append(f"SPEC CORRECTED: {fixes}")
    if ign := spec.assumptions.get("ignored_fields"):
        L.append(f"IGNORED spec fields (not in the format): {sorted(ign)}")
    L += ["", "REFERENCE MODEL (start from this):", json.dumps(model, indent=1), ""]
    todo = []
    if sel.gaps:
        todo.append("The template still lacks these features; add them yourself:\n"
                    + _gaps_text(sel.gaps))
    # rate-changing interventions (kind "") that build() did not write into the ODEs
    applied = {e["intervention"] for e in tpl.get("parameter_effects") or []}
    missing = [iv for iv in spec.interventions if not iv.kind and iv.name not in applied]
    if missing:
        todo.append("Interventions NOT yet in the reference model; add them yourself: "
                    + "; ".join(f"{iv.name}" + (f" (starts at t = {iv.start:g})"
                                                if isinstance(iv.start, (int, float)) else "")
                                for iv in missing)
                    + ". Multiply the rate it lowers by (1 - efficacy), e.g. "
                    "c*(1 - eff*Heaviside(t - start)) if it switches on at a start time.")
    if errors:
        todo.append(f"Modifier errors: {errors}")
    L += todo or ["Nothing missing: the reference model already has every feature in "
                  "spec.json."]
    L += ["",
          "NEXT: write model.json. Keep the reference model's compartments and flows. If the "
          "question lists symbols, rename the reference model's symbols to them (same "
          "meaning, the question's names). If the reference model does not fit the "
          "question, correct spec.json and write it again to get another template."]
    info = {"template": sel.template, "modifiers": sel.modifiers, "model": model,
            "has_gaps": bool(sel.gaps) or bool(errors),
            "interventions_to_add": [{"name": iv.name, "start": iv.start} for iv in missing]}
    return "\n".join(L), info


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("spec")
    ap.add_argument("--question")
    ap.add_argument("--save-ref", help="save the reference model + to-do list here (JSON)")
    a = ap.parse_args()
    sp = Path(a.spec)
    q = Path(a.question) if a.question else sp.parent / "question.md"
    text, info = route(json.loads(sp.read_text()), q.read_text() if q.exists() else None)
    if a.save_ref:
        Path(a.save_ref).write_text(json.dumps(info, indent=1))
    print(text)


if __name__ == "__main__":
    main()
