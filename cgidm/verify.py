"""Rule-based structural verification. Each check returns a list of issue strings."""
from __future__ import annotations

import re

import sympy as sp
from sympy.core.function import AppliedUndef

from .schema import ModelSpec, ProblemSpec

_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_FUNCS = {"exp", "log", "sqrt", "sin", "cos", "Heaviside", "Piecewise", "Min", "Max"}
# Derived totals allowed without declaration (N, N_h, N_v, ...)
_TOTAL = re.compile(r"^N(_[A-Za-z0-9_]+)?$")
# Vital-dynamics parameters: zeroed for the conservation check
_VITAL = re.compile(r"^(f|mu|b|birth|death|Lambda)(_[A-Za-z0-9_]+)?$", re.I)
# Disease-induced death rates: also removed from the population, also zeroed
_DISEASE_DEATH = re.compile(r"^alpha(_[A-Za-z0-9_]+)?$")
# Imported infections enter from outside the population, also zeroed
_IMPORT = re.compile(r"^import_rate(_[A-Za-z0-9_]+)?$")
# Parameter description written by modifiers.apply_parameter_effects for an additive effect
_ADDS_TO = re.compile(r"\(adds to ([A-Za-z_][A-Za-z0-9_]*)\)")


_CALL = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)\s*\(")


def parse_expr(expr: str) -> sp.Expr:
    """Parse with every identifier as a plain Symbol (avoids S, I, E, N clashes). A name
    other than _FUNCS that is called, e.g. an LLM's Hstep(t - t0), becomes an undefined
    function (reported by check_symbols) instead of crashing the parser."""
    called = set(_CALL.findall(expr)) - _FUNCS
    local = {n: sp.Function(n) if n in called else sp.Symbol(n)
             for n in _IDENT.findall(expr) if n not in _FUNCS}
    return sp.parse_expr(expr.replace("^", "**"), local_dict=local)


def unknown_functions(m: ModelSpec) -> set[str]:
    out: set[str] = set()
    for e in m.ode.values():
        out |= {type(f).__name__ for f in parse_expr(e).atoms(AppliedUndef)}
    return out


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
    if funcs := unknown_functions(m):
        issues.append(f"Unknown functions in ODEs: {sorted(funcs)} (allowed: {sorted(_FUNCS)})")
    undeclared = {s for s in used - known if not _TOTAL.match(s)}
    if undeclared:
        issues.append(f"Undeclared symbols in ODEs: {sorted(undeclared)}")
    # A parameter may modify another one (e.g. c described as c*(1-mask_eff) for t>=t0)
    desc = " ".join(m.parameters.values())
    unused = {s for s in set(m.parameters) - used if not re.search(rf"\b{re.escape(s)}\b", desc)}
    if unused:
        issues.append(f"Declared parameters not used in ODEs: {sorted(unused)}")
    return issues


def check_transmission(m: ModelSpec) -> list[str]:
    """Some ODE term must multiply two different compartments (S*I, S_h*I_v): without one
    nothing is ever infected (catches dummy models such as dX = birth*X - death*X)."""
    comps = {sp.Symbol(c) for c in m.compartments}
    for e in m.ode.values():
        for term in sp.Add.make_args(sp.expand(parse_expr(e))):
            if len(term.free_symbols & comps) >= 2:
                return []
    return ["No transmission term (product of two compartments, e.g. S*I) in any ODE"]


def check_conservation(m: ModelSpec) -> list[str]:
    """With births/deaths (natural and disease-induced) and imports set to 0, the ODEs must
    sum to 0 (every flow leaves one compartment and enters another). Those parameters are
    recognised by name, by an "(adds to mu)" description, or listed in m.nonconserved."""
    total = sp.Add(*(parse_expr(e) for e in m.ode.values()))   # sp.Add: 0 for no ODEs
    zeroed = lambda n: _VITAL.match(n) or _DISEASE_DEATH.match(n) or _IMPORT.match(n)  # noqa: E731
    zero = {s: 0 for s in total.free_symbols if zeroed(s.name)}
    # A rate an intervention adds to one of these is one too (insecticide: mu_v + kill_rate,
    # declared by modifiers.apply_parameter_effects as "... (adds to mu_v)")
    zero |= {sp.Symbol(q): 0 for q, d in m.parameters.items()
             if (a := _ADDS_TO.search(d)) and zeroed(a.group(1))}
    # Declared by the model (ModelSpec.nonconserved). A symbol that divides (carrying
    # capacity K in N/K) goes to infinity instead of 0.
    for q in m.nonconserved:
        s = sp.Symbol(q)
        zero[s] = sp.oo if total.has(1 / s) else 0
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
        tokens = [w for w in re.findall(r"[a-z]+", iv.name.lower()) if len(w) > 2]
        # a non-structural intervention names the parameter it modifies (masks -> c,
        # repellents -> a, insecticide -> mu_v). It is represented if that parameter exists and a
        # parameter the intervention introduces (named after it in its description, or from
        # its form) is used in the ODEs or in the modified parameter's description
        # (c: "c*(1 - mask_eff) for t >= t0"). The parameter merely existing is the
        # no-intervention baseline.
        if iv.acts_on and not iv.kind:
            targets = [q for q in m.parameters
                       if q == iv.acts_on or q.startswith(iv.acts_on + "_")]
            if not targets:
                issues.append(f"Intervention '{iv.name}' acts on {iv.acts_on!r}, which is not "
                              "a parameter of the model")
                continue
            target_desc = " ".join(m.parameters[q] for q in targets)
            used = _syms(m) | set(_IDENT.findall(target_desc))
            mine = {q for q, d in m.parameters.items() if q not in targets and any(
                re.search(rf"\b{w}\b", d.lower()) for w in tokens)}
            if iv.form[:1] in ("*", "+", "-") and iv.form[1:].strip():
                try:
                    mine |= {s.name for s in parse_expr(iv.form[1:]).free_symbols}
                except (sp.SympifyError, SyntaxError, TypeError):
                    pass
            mine &= used - {"t"}
            if not mine:
                issues.append(f"Intervention '{iv.name}' does not change {iv.acts_on!r} in "
                              "the ODEs")
            if iv.start is not None and str(int(iv.start)) not in text:
                issues.append(f"Intervention '{iv.name}' start time t={iv.start} not encoded")
            continue
        # Other interventions (newborn/pulse vaccination, culling, ...): some parameter must
        # be about it, i.e. its name or description mentions a word of the intervention's
        # name or kind (stems of 5 letters: "vaccinated" ~ "vaccination").
        words = {w[:5] for w in tokens + re.findall(r"[a-z]+", iv.kind.lower()) if len(w) > 3}
        about = " ".join(f"{q} {d}" for q, d in m.parameters.items()).lower()
        if words and not any(w in about for w in words):
            issues.append(f"Intervention '{iv.name}' not represented in parameters/ODEs")
        if iv.start is not None and str(int(iv.start)) not in text:
            issues.append(f"Intervention '{iv.name}' start time t={iv.start} not encoded")
    return issues


def check_vital(m: ModelSpec, p: ProblemSpec | None) -> list[str]:
    if not p:
        return []
    has = any(_VITAL.match(s) for s in m.parameters) or bool(m.nonconserved)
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
    # Every check below parses the ODEs: report unparsable ones and skip those checks
    # rather than crash (LLM output can be any string).
    bad = []
    for k, e in m.ode.items():
        try:
            parse_expr(e)
        except Exception as err:  # noqa: BLE001
            bad.append(f"ODE parse error in {k}: {type(err).__name__}: {err}".split("\n")[0])
    if bad:
        return issues + bad + check_vital(m, p) + check_required_compartments(m, p)
    try:
        issues += check_symbols(m) + check_transmission(m) + check_conservation(m)
        issues += check_vital(m, p) + check_interventions(m, p)
    except Exception as err:  # noqa: BLE001
        issues.append(f"Verification error: {type(err).__name__}: {err}".split("\n")[0])
    return issues + check_required_compartments(m, p)
