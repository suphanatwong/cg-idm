"""Notation-free scoring: is a generated model the same model family as the key?

Used when the question does not fix the symbols (e.g. only its first paragraph is given),
so the strict scorer (exact names, exact ODEs) would mark almost everything wrong.

Two models are *structurally equivalent* when, after renaming compartments, each one can
reproduce the other's vector field for some non-negative parameter values:

  key  -> gen : for random key parameters, least squares finds gen parameters that make every
                ODE identical at many random states (so beta*S*I/N matches c*rho*S*I/N);
  gen  -> key : the same in the other direction (so a model with extra freedom, e.g. separate
                death rates where the key has one, is "contains_key" but not equivalent, and
                one with tied parameters, e.g. births = deaths, is "within_key").

Both also require the same flow terms per equation (_signature), so a missing flow cannot
hide inside a re-valued parameter.

Levels, strictest first: structural_correct (same model family) > nested (one family
contains the other) > same_flows (same flows between the same compartments, parameters
tied differently, e.g. one death rate for all vs one per compartment) > different.

"nested" = either direction holds: the model and the key differ only in how many free
parameters they use, not in which flows exist.

Parameters are bounded to [0, 100]: a sign error cannot be absorbed by a negative rate.
Totals (N, N_x) are expanded with each model's own compartments. A switch Heaviside(...) is
treated as a 0/1 indicator, so the switch time is reported but not scored.
"""
from __future__ import annotations

import itertools
import re
import sys
from pathlib import Path

import numpy as np
import sympy as sp
from scipy.optimize import least_squares

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cgidm.schema import ModelSpec  # noqa: E402
from cgidm.verify import parse_expr  # noqa: E402
from scoring import _TOTAL, _expand_totals  # noqa: E402

H = sp.Symbol("__H")
T = sp.Symbol("t")
TOL = 1e-6


def _flow_form(raw: sp.Expr, comps: list[str], uid: list[int]) -> sp.Expr:
    """The equation with every term's parameter coefficient replaced by a fresh symbol, then
    totals expanded. Keeps flows that the algebra would cancel: births mu*N minus deaths
    mu*S must still show an S-birth and an S-death term, as f*N - mu*S does."""
    states = {sp.Symbol(c) for c in comps} | {s for s in raw.free_symbols if _TOTAL.match(s.name)}
    terms = []
    for t in sp.Add.make_args(sp.expand(raw)):
        neg = t.could_extract_minus_sign()
        t = -t if neg else t
        state = sp.Mul(*[f for f in sp.Mul.make_args(t) if f.free_symbols & states])
        uid[0] += 1
        terms.append((-1 if neg else 1) * sp.Symbol(f"__p{uid[0]}") * state)
    return sp.expand(_expand_totals(sp.Add(*terms), comps))


def _odes(m: ModelSpec):
    comps = [c for c in m.compartments if not _TOTAL.match(c)]
    eqs, flows, switches, uid = [], [], [], [0]
    for c in comps:
        raw = parse_expr(m.ode[f"d{c}"])
        e = _expand_totals(raw, comps)
        hs = list(e.atoms(sp.Heaviside))
        switches += [str(h.args[0]) for h in hs]
        eqs.append(e.xreplace({h: H for h in hs}))
        hr = {h: H for h in raw.atoms(sp.Heaviside)}
        flows.append(_flow_form(raw.xreplace(hr), comps, uid))
    return comps, eqs, flows, switches


def _signature(eqs: list[sp.Expr], states: set) -> list:
    """Per equation, the multiset of flow terms as (state part, sign): which compartments a
    term involves and in which direction, with the parameters stripped. Two vector fields
    can coincide numerically while their flows differ (e.g. a missing recovery-to-S term
    absorbed into a larger birth rate); equal signatures rule that out."""
    out = []
    for e in eqs:
        terms = []
        for t in sp.Add.make_args(sp.expand(e)):
            neg = t.could_extract_minus_sign()
            t = -t if neg else t
            state = sp.Mul(*[f for f in sp.Mul.make_args(t) if f.free_symbols & states])
            terms.append((sp.srepr(state), neg))
        out.append(sorted(terms))
    return out


def _fits(src_eqs, src_params, dst_eqs, dst_params, xs, rng, draws=2, starts=6) -> bool:
    """Can dst reproduce src (for random src parameters) with some dst parameters >= 0?"""
    if not dst_params and not src_params:
        return all(sp.simplify(a - b) == 0 for a, b in zip(src_eqs, dst_eqs))
    fs = sp.lambdify([xs, src_params], src_eqs, "numpy")
    fd = sp.lambdify([xs, dst_params], dst_eqs, "numpy")
    npts = max(40, 4 * (len(dst_params) + 1))
    pts = rng.uniform(0.1, 1.0, (npts, len(xs)))
    hcol = [i for i, x in enumerate(xs) if x == H]
    for i in hcol:
        pts[:, i] = rng.integers(0, 2, npts)
    for i, x in enumerate(xs):
        if x == T:
            pts[:, i] = rng.uniform(0, 500, npts)
    for _ in range(draws):
        ps = rng.uniform(0.05, 0.95, len(src_params))
        target = np.array([np.broadcast_to(np.asarray(fs(p, ps), float), (len(src_eqs),))
                           for p in pts]).ravel()
        scale = max(1.0, np.abs(target).max())

        def resid(q):
            got = np.array([np.broadcast_to(np.asarray(fd(p, q), float), (len(dst_eqs),))
                            for p in pts]).ravel()
            return (got - target) / scale

        best = np.inf
        for _s in range(starts):
            q0 = rng.uniform(0.05, 1.0, len(dst_params))
            try:
                r = least_squares(resid, q0, bounds=(0, 100), xtol=1e-12, ftol=1e-12,
                                  gtol=1e-12, max_nfev=2000)
                best = min(best, np.abs(r.fun).max())
            except Exception:  # noqa: BLE001
                continue
            if best < TOL:
                break
        if best >= TOL:
            return False
    return True


def structural_score(gen: ModelSpec, key: ModelSpec, seed: int = 0) -> dict:
    out = {"structural_correct": False, "contains_key": False, "within_key": False,
           "nested": False, "same_flows": False, "mapping": None, "reason": ""}
    try:
        gc, ge, gf, gsw = _odes(gen)
        kc, ke, kf, ksw = _odes(key)
    except Exception as e:  # noqa: BLE001
        out["reason"] = f"unparsable: {type(e).__name__}: {e}"
        return out
    out["switch_args"] = {"gen": gsw, "key": ksw}
    if len(gc) != len(kc):
        out["reason"] = f"{len(gc)} compartments vs key's {len(kc)}"
        return out
    ksyms = [sp.Symbol(c) for c in kc]
    xs = ksyms + [H] + [T]
    kparams = sorted((set().union(*[e.free_symbols for e in ke]) - set(xs)), key=str)
    contains = within = same = None
    ksig = _signature(kf, set(ksyms))
    for perm in itertools.permutations(range(len(gc))):
        # gen compartment gc[perm[j]] plays key compartment kc[j]
        tmp = {sp.Symbol(gc[perm[j]]): sp.Symbol(f"__k{j}") for j in range(len(kc))}
        back = {sp.Symbol(f"__k{j}"): ksyms[j] for j in range(len(kc))}
        geqs = [ge[perm[j]].xreplace(tmp).xreplace(back) for j in range(len(kc))]
        gparams = sorted((set().union(*[e.free_symbols for e in geqs]) - set(xs)), key=str)
        mapping = {gc[perm[j]]: kc[j] for j in range(len(kc))}
        gflows = [gf[perm[j]].xreplace(tmp).xreplace(back) for j in range(len(kc))]
        if _signature(gflows, set(ksyms)) != ksig:
            continue
        same = same or mapping
        a = _fits(ke, kparams, geqs, gparams, xs, np.random.default_rng(seed))  # gen covers key
        b = _fits(geqs, gparams, ke, kparams, xs, np.random.default_rng(seed + 1))  # key covers gen
        if a and b:
            out.update(structural_correct=True, contains_key=True, within_key=True,
                       nested=True, same_flows=True, mapping=mapping, reason="")
            return out
        if a and contains is None:
            contains = mapping
        if b and within is None:
            within = mapping
    out["contains_key"], out["within_key"] = contains is not None, within is not None
    out["nested"] = out["contains_key"] or out["within_key"]
    out["same_flows"] = same is not None
    out["mapping"] = contains or within or same
    out["reason"] = ("model is more general than the key (extra free parameters)" if contains
                     else "model is a special case of the key (parameters tied or fixed)"
                     if within else "same flows as the key, parameters tied differently"
                     if same else "flows differ from the key under every compartment mapping")
    return out

if __name__ == "__main__":
    import json
    g = ModelSpec.from_dict(json.loads(Path(sys.argv[1]).read_text()))
    kp = Path(sys.argv[2])
    k = ModelSpec.from_dict(json.loads((kp / "key.json" if kp.is_dir() else kp).read_text()))
    print(json.dumps(structural_score(g, k), indent=2))
