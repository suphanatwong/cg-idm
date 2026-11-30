"""Rule-based structural verification. Each check returns a list of issue strings."""
from __future__ import annotations

import re

import sympy as sp

from .schema import ModelSpec, ProblemSpec

_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_FUNCS = {"exp", "log", "sqrt", "sin", "cos", "Heaviside", "Piecewise", "Min", "Max"}
# Derived totals allowed without declaration (N, N_h, N_m, ...)
_TOTAL = re.compile(r"^N(_[A-Za-z0-9_]+)?$")
# Vital-dynamics parameters: zeroed for the conservation check
_VITAL = re.compile(r"^(f|mu|b|birth|death|Lambda)(_[A-Za-z0-9_]+)?$", re.I)
# Disease-induced death rates: also removed from the population, also zeroed
_DISEASE_DEATH = re.compile(r"^alpha(_[A-Za-z0-9_]+)?$")
# Imported infections enter from outside the population, also zeroed
_IMPORT = re.compile(r"^import_rate(_[A-Za-z0-9_]+)?$")


def parse_expr(expr: str) -> sp.Expr:
    """Parse with every identifier as a plain Symbol (avoids S, I, E, N clashes)."""
    local = {n: sp.Symbol(n) for n in _IDENT.findall(expr) if n not in _FUNCS}
    return sp.parse_expr(expr.replace("^", "**"), local_dict=local)


def _syms(m: ModelSpec) -> set[str]:
    out: set[str] = set()
    for e in m.ode.values():
        out |= {s.name for s in parse_expr(e).free_symbols}
    return out


def check_ode_coverage(m: ModelSpec) -> list[str]:
    keys = {k[1:] if k.startswith("d") else k for k in m.ode}
    issues = []
    if missing := set(m.compartments) - keys:
        issues.append(f"Missing ODE for compartments: {sorted(missing)}")
    if extra := keys - set(m.compartments):
        issues.append(f"ODE for undeclared compartments: {sorted(extra)}")
    return issues


def check_symbols(m: ModelSpec) -> list[str]:
    used = _syms(m)
    known = set(m.compartments) | set(m.parameters) | {"t"}
    issues = []
    undeclared = {s for s in used - known if not _TOTAL.match(s)}
    if undeclared:
        issues.append(f"Undeclared symbols in ODEs: {sorted(undeclared)}")
    # A parameter may modify another one (e.g. c_m*(1-int_efficacy) for t>=250)
    desc = " ".join(m.parameters.values())
    unused = {s for s in set(m.parameters) - used if not re.search(rf"\b{re.escape(s)}\b", desc)}
    if unused:
        issues.append(f"Declared parameters not used in ODEs: {sorted(unused)}")
    return issues


def check_conservation(m: ModelSpec) -> list[str]:
    """With births/deaths (natural and disease-induced) set to 0, the ODEs must sum to 0
    (every flow leaves one compartment and enters another)."""
    total = sum(parse_expr(e) for e in m.ode.values())
    zero = {s: 0 for s in total.free_symbols
            if _VITAL.match(s.name) or _DISEASE_DEATH.match(s.name) or _IMPORT.match(s.name)}
    residual = sp.simplify(total.subs(zero))
    return [] if residual == 0 else [f"Flows not balanced; residual = {residual}"]


# Compartment prefix that represents a structural intervention (see cgidm/modifiers.py)
_IV_COMPARTMENT = {"vaccination": "V", "prophylaxis": "P", "treatment": "I_T",
                   "quarantine": "I_Q"}


def check_interventions(m: ModelSpec, p: ProblemSpec | None) -> list[str]:
    if not p or not p.interventions:
        return []
    text = " ".join(list(m.parameters) + list(m.parameters.values()) + list(m.ode.values())).lower()
    issues = []
    for iv in p.interventions:
        prefix = _IV_COMPARTMENT.get(iv.kind)
        if prefix:
            if not any(c == prefix or c.startswith(prefix + "_") for c in m.compartments):
                issues.append(f"Intervention '{iv.name}' ({iv.kind}) has no {prefix} compartment")
            continue
        # a non-structural intervention that names the parameter it modifies is represented
        # if that parameter exists (e.g. masks act on the contact rate c / c_g_from_h)
        if iv.acts_on and any(q == iv.acts_on or q.startswith(iv.acts_on + "_")
                              for q in m.parameters) and iv.start is None:
            continue
        tokens = [w for w in re.findall(r"[a-z]+", iv.name.lower()) if len(w) > 2]
        if tokens and not any(w in text for w in tokens + ["int", "eff", "pv", "vacc"]):
            issues.append(f"Intervention '{iv.name}' not represented in parameters/ODEs")
        if iv.start is not None and str(int(iv.start)) not in text:
            issues.append(f"Intervention '{iv.name}' start time t={iv.start} not encoded")
    return issues


def check_vital(m: ModelSpec, p: ProblemSpec | None) -> list[str]:
    if not p:
        return []
    has = any(_VITAL.match(s) for s in m.parameters)
    if p.vital_dynamics and not has:
        return ["Problem requires births/deaths but no birth/death parameters found"]
    if not p.vital_dynamics and has:
        return ["Birth/death parameters present but not requested"]
    dis = any(_DISEASE_DEATH.match(s) for s in m.parameters)
    if p.disease_mortality and not dis:
        return ["Problem requires disease-induced mortality but no alpha parameter found"]
    return []


def check_required_compartments(m: ModelSpec, p: ProblemSpec | None) -> list[str]:
    """Compartments the problem asks for by name (e.g. idm scenario compartmentHints). A
    name X is satisfied by X itself or a per-group X_<group>."""
    if not p or not p.required_compartments:
        return []
    missing = [x for x in p.required_compartments
               if not any(c == x or c.startswith(x + "_") for c in m.compartments)]
    return [f"Required compartments missing: {missing}"] if missing else []


def verify(m: ModelSpec, p: ProblemSpec | None = None) -> list[str]:
    issues = check_ode_coverage(m)
    try:
        issues += check_symbols(m) + check_conservation(m)
    except (sp.SympifyError, SyntaxError, TypeError) as e:
        issues.append(f"ODE parse error: {e}")
    return (issues + check_vital(m, p) + check_interventions(m, p)
            + check_required_compartments(m, p))
