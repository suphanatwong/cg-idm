#!/usr/bin/env python3
"""Does model.json keep the structure of the reference model the router returned?

Compares the model with the routed template (never with an answer key), using the
notation-free structural scorer (eval/structural_score.py): renaming symbols and compartments
is fine, dropping or changing a flow is not. Interventions the router listed must appear.

  1. same number of compartments as the reference (skipped if the router listed gaps)
  2. same flows: the model, with every intervention switched off (Heaviside -> 0), is
     equivalent to the reference, nested with it, or has the same flows (skipped if gaps)
  3. every intervention the router listed is in the model (a Heaviside switch at its start
     time, or a parameter named after it)

Usage:  compare_ref.py model.json reference.json
Prints PASS and exits 0, or numbered problems and exits 1.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import _repo  # noqa: F401  (puts the repo and eval/ on sys.path)
import sympy as sp
from cgidm.schema import ModelSpec
from cgidm.verify import parse_expr
from scoring import normalize_output
from structural_score import structural_score


def _off(expr: str) -> str:
    """The equation before any intervention starts: every Heaviside switch set to 0."""
    e = parse_expr(expr)
    return str(e.xreplace({h: 0 for h in e.atoms(sp.Heaviside)}))


def _switch_outside(expr: str, comps: set[str]) -> bool:
    """True when a switched term has no unswitched partner, i.e. the rate is 0 before the
    start: rate*(1 - eff)*Heaviside(t - T) instead of rate*(1 - eff*Heaviside(t - T))."""
    e = sp.expand(parse_expr(expr))
    terms = sp.Add.make_args(e)
    plain = [t for t in terms if not t.atoms(sp.Heaviside)]
    for t in terms:
        if not t.atoms(sp.Heaviside):
            continue
        need = {str(x) for x in t.free_symbols} & comps
        if need and not any(need <= {str(x) for x in p.free_symbols} for p in plain):
            return True
    return False


def _denoms(expr: str, comps: list[str]) -> set[str]:
    """Totals the infection terms are divided by, sums of compartments written as N_x."""
    e = sp.expand(parse_expr(expr))
    groups: dict[str, list] = {}
    for c in comps:
        suf = c.rsplit("_", 1)[1] if "_" in c else ""
        groups.setdefault(suf, []).append(sp.Symbol(c))
    totals = {sp.Add(*v): sp.Symbol(f"N_{k}" if k else "N") for k, v in groups.items()}
    out = set()
    for t in sp.Add.make_args(e):
        den = sp.fraction(sp.together(t))[1]
        if den != 1:
            out.add(str(den.xreplace(totals) if den in totals else den))
    return out


def _denom_hints(gen: ModelSpec, refm: ModelSpec) -> list[str]:
    """Where compartment names match the reference, name the ODEs divided by another total."""
    if set(gen.compartments) != set(refm.compartments):
        return []
    hints = []
    for k, v in gen.ode.items():
        rv = refm.ode.get(k)
        if rv is None:
            continue
        mine, theirs = _denoms(_off(v), gen.compartments), _denoms(rv, refm.compartments)
        if mine != theirs:
            hints.append(f"in {k} the reference divides by {sorted(theirs) or 'nothing'} but "
                         f"yours divides by {sorted(mine) or 'nothing'}")
    return hints


def _show(ode: dict) -> str:
    return "\n".join(f"     {k} = {v}" for k, v in ode.items())


def compare(model_d: dict, ref: dict) -> list[str]:
    d, _ = normalize_output(model_d)
    gen = ModelSpec.from_dict(d)
    rm = ref["model"]
    refm = ModelSpec.from_dict(rm)
    problems = []
    text = json.dumps(d)

    if not ref.get("has_gaps"):
        if len(gen.compartments) != len(refm.compartments):
            problems.append(
                f"your model has {len(gen.compartments)} compartments, the reference model "
                f"has {len(refm.compartments)} ({', '.join(refm.compartments)}). fix: keep the "
                "reference model's compartments (you may rename them)")
        else:
            off = ModelSpec.from_dict({**d, "ode": {k: _off(v) for k, v in gen.ode.items()}})
            st = structural_score(off, refm)
            if not (st.get("structural_correct") or st.get("nested") or st.get("same_flows")):
                problems.append(
                    "your equations do not have the same flows as the reference model. fix: "
                    "keep every term of the reference ODEs, including totals such as N and "
                    "N_h (births are a rate times N, infection is divided by N), and only "
                    "rename symbols.\n   reference model:\n" + _show(rm["ode"])
                    + "\n   your model:\n" + _show(gen.ode)
                    + "".join(f"\n   - {h}" for h in _denom_hints(gen, refm)))

    comps = set(gen.compartments)
    bad = [k for k, v in gen.ode.items() if _switch_outside(v, comps)]
    if bad:
        problems.append(
            f"in {', '.join(bad)} a rate is 0 before the intervention starts: the Heaviside "
            "switch is outside the bracket, e.g. rate*(1 - eff)*Heaviside(t - T). fix: put it "
            "inside, rate*(1 - eff*Heaviside(t - T)), so the full rate applies before T and "
            "the reduced rate after")

    for iv in ref.get("interventions_to_add") or []:
        name, start = iv.get("name", ""), iv.get("start")
        if isinstance(start, (int, float)):
            ok = re.search(rf"Heaviside\(\s*t\s*-\s*{start:g}(\.0*)?\s*\)", text)
            if not ok:
                problems.append(
                    f"the intervention '{name}' starting at t = {start:g} is missing. fix: "
                    f"multiply the rate it lowers by (1 - eff*Heaviside(t - {start:g})) and "
                    "declare eff in parameters")
        else:
            words = [w for w in re.findall(r"[a-z]+", name.lower()) if len(w) > 2]
            params = " ".join(list(gen.parameters) + list(gen.parameters.values())).lower()
            if words and not any(w in params for w in words):
                problems.append(
                    f"the intervention '{name}' is missing. fix: multiply the rate it lowers "
                    "by (1 - eff) and declare eff in parameters with a description naming "
                    f"'{name}'")
    return problems


def main() -> None:
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    model_d = json.loads(Path(sys.argv[1]).read_text())
    ref = json.loads(Path(sys.argv[2]).read_text())
    problems = compare(model_d, ref)
    if not problems:
        print("PASS: the model keeps the reference model's structure")
        return
    for i, p in enumerate(problems, 1):
        print(f"{i}. {p}")
    sys.exit(1)


if __name__ == "__main__":
    main()
