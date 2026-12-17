"""Scoring helpers shared by the eval harnesses and the skill scripts.

Same logic as eval/run_eval.py (score, ode_match, _expand_totals), kept here so it can be
imported without cgidm.pipeline, plus a small normalize_output for model-JSON shapes.
"""
from __future__ import annotations

import re

import sympy as sp

from cgidm.schema import ModelSpec
from cgidm.verify import parse_expr

_TOTAL = re.compile(r"^N(_[A-Za-z0-9_]+)?$")


def normalize_output(d: dict) -> tuple[dict, list[str]]:
    """Coerce common reply shapes into {compartments, parameters, ode: {dX: expr}}."""
    fixes: list[str] = []
    if not isinstance(d, dict):
        return {}, ["reply is not a JSON object"]
    for k in ("model", "result"):
        if "ode" not in d and isinstance(d.get(k), dict):
            d, _ = d[k], fixes.append(f"unwrapped '{k}'")
    if "ode" not in d:
        for k in ("odes", "equations", "ODEs"):
            if k in d:
                d = {**d, "ode": d[k]}
                fixes.append(f"renamed '{k}' -> 'ode'")
                break
    ode = d.get("ode") or {}
    if isinstance(ode, list):  # ["dS/dt = ...", ...] or [{"compartment":..}]
        out = {}
        for e in ode:
            if isinstance(e, str) and "=" in e:
                lhs, rhs = e.split("=", 1)
                out[lhs.strip()] = rhs.strip()
        ode, _ = out, fixes.append("ode list -> dict")
    clean = {}
    for k, v in ode.items():
        k2 = re.sub(r"/dt$", "", str(k).strip())
        if not k2.startswith("d"):
            k2 = "d" + k2
        if k2 != k:
            fixes.append(f"ode key {k!r} -> {k2!r}")
        clean[k2] = str(v).strip()
    params = d.get("parameters") or {}
    if isinstance(params, list):
        params, _ = {str(p): "" for p in params}, fixes.append("parameters list -> dict")
    comps = d.get("compartments") or [k[1:] for k in clean]
    return {**d, "compartments": comps, "parameters": params, "ode": clean}, fixes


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


# Notation synonyms, applied to the answer AND the key before the "normalized" score:
# beta = c*rho (transmission), gamma = nu (recovery), f = mu (births = deaths).
NOTATION = {"beta": "c*rho", "gamma": "nu", "f": "mu"}


def normalize_notation(m: ModelSpec, subs: dict[str, str] | None = None) -> ModelSpec:
    """Rewrite a model with the NOTATION synonyms (exact symbol names only)."""
    subs = NOTATION if subs is None else subs
    rep = {sp.Symbol(k): parse_expr(v) for k, v in subs.items()}
    ode = {k: str(parse_expr(e).xreplace(rep)) for k, e in m.ode.items()}
    params: dict[str, str] = {}
    for q, desc in m.parameters.items():
        for r in (sorted(parse_expr(subs[q]).free_symbols, key=str) if q in subs
                  else [sp.Symbol(q)]):
            params.setdefault(r.name, desc)
    return ModelSpec.from_dict({**m.to_dict(), "parameters": params, "ode": ode})


def drop_switches(m: ModelSpec) -> ModelSpec:
    """Every Heaviside(...) switch set to 1: an intervention counts as on from the start, so
    rate*(1 - eff*Heaviside(t - 250)) is compared as rate*(1 - eff) and the start time is
    not scored."""
    ode = {}
    for k, e in m.ode.items():
        x = parse_expr(e)
        ode[k] = str(x.xreplace({h: 1 for h in x.atoms(sp.Heaviside)}))
    return ModelSpec.from_dict({**m.to_dict(), "ode": ode})


def score(gen: ModelSpec, key: ModelSpec, issues: list[str]) -> dict:
    """Compare an answer with the key after normalize_notation() and drop_switches() on
    both."""
    try:
        key = drop_switches(normalize_notation(key))
        gen = drop_switches(normalize_notation(gen))
    except Exception:  # noqa: BLE001  (unparsable answer: compare as written)
        pass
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


