#!/usr/bin/env python3
"""Numerically integrate a model as a behavioural sanity check (scipy solve_ivp).

Catches what the symbolic verifier cannot: compartments going negative, a total that
drifts in a closed model, an epidemic that never takes off because of a sign error.

Usage:
  simulate.py model.json --param c=10 --param rho=0.05 --param nu=0.1 --init S=990,I=10,R=0
  simulate.py model.json --params params.json --init init.json --t 365
Unset parameters default to 0.1 and unset compartments to 0 (both are reported);
N and N_x are computed from the compartments, t is time.

Prints the state at a few times, min value per compartment, total population drift and
the peak of each infectious-looking compartment (name starting with I).
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import _repo
import numpy as np
import sympy as sp
from scipy.integrate import solve_ivp
from cgidm.schema import ModelSpec
from cgidm.verify import parse_expr
from scoring import _expand_totals  # eval/scoring.py


def _kv(items: list[str]) -> dict[str, float]:
    out: dict[str, float] = {}
    for it in items:
        if it.endswith(".json") and Path(it).exists():
            out |= {k: float(v) for k, v in json.loads(Path(it).read_text()).items()}
            continue
        for part in it.split(","):
            if part.strip():
                k, v = part.split("=")
                out[k.strip()] = float(v)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("model")
    ap.add_argument("--param", "--params", action="append", default=[], dest="params")
    ap.add_argument("--init", action="append", default=[])
    ap.add_argument("--t", type=float, default=200.0)
    a = ap.parse_args()

    m = ModelSpec.from_dict(_repo.load_json(a.model))
    comps = m.compartments
    params, init = _kv(a.params), _kv(a.init)
    exprs = [_expand_totals(parse_expr(m.ode[f"d{c}"]), comps) for c in comps]
    used = set().union(*(e.free_symbols for e in exprs)) - set(map(sp.Symbol, comps)) \
        - {sp.Symbol("t")}
    defaulted = sorted(s.name for s in used if s.name not in params)
    if defaulted:
        print(f"parameters defaulted to 0.1: {defaulted}")
    subs = {s: params.get(s.name, 0.1) for s in used}
    missing_init = [c for c in comps if c not in init]
    if missing_init:
        print(f"initial values defaulted to 0: {missing_init}")
    y0 = [init.get(c, 0.0) for c in comps]
    if not any(y0):
        raise SystemExit("all initial values are 0 (N = 0): pass --init, e.g. S=990,I=10")
    f = sp.lambdify([sp.Symbol("t"), sp.Matrix(list(map(sp.Symbol, comps)))],
                    [e.subs(subs) for e in exprs],
                    modules=[{"Heaviside": lambda x, *_: np.heaviside(x, 1.0)}, "numpy"])
    sol = solve_ivp(lambda t, y: np.asarray(f(t, y), dtype=float).ravel(), (0, a.t), y0,
                    method="LSODA", dense_output=True, rtol=1e-8, atol=1e-8)
    if not sol.success:
        print(f"INTEGRATION FAILED: {sol.message}")
    ts = np.linspace(0, a.t, 6)
    Y = sol.sol(ts)
    print("t      " + "  ".join(f"{c:>10}" for c in comps) + "       total")
    for i, t in enumerate(ts):
        print(f"{t:<6.0f} " + "  ".join(f"{v:>10.3f}" for v in Y[:, i]) + f"  {Y[:, i].sum():>10.3f}")
    full = sol.sol(np.linspace(0, a.t, 2000))
    neg = {c: round(float(full[k].min()), 6) for k, c in enumerate(comps) if full[k].min() < -1e-6}
    print(f"\nnegative compartments: {neg or 'none'}")
    tot = full.sum(axis=0)
    print(f"total population: start {tot[0]:.3f}, end {tot[-1]:.3f}, "
          f"relative drift {(tot[-1] - tot[0]) / max(abs(tot[0]), 1e-12):+.2%}")
    for k, c in enumerate(comps):
        if c.startswith("I"):
            j = int(full[k].argmax())
            print(f"peak {c}: {full[k][j]:.3f} at t={j * a.t / 1999:.1f}")


if __name__ == "__main__":
    main()
