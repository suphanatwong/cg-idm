"""Structural modifiers: deterministic operators that add one feature to a template.

Each modifier in MODIFIERS declares, in the ontology's vocabulary (cgidm/ontology.py), what it
`requires` of a template's features and what `effects` it has on them; for set-valued facets
an effect adds values. Selection (cgidm/catalog.py) uses these to search template + modifier
combinations, and a template opts in through `accepts_modifiers`. MODIFIERS is ordered: that
is the order in which selected modifiers are applied (stratify before the compartments it
multiplies, births/deaths and disease deaths last so they cover every compartment added).

Modifiers find compartments through the template's `roles` and `groups`, never by name, and
manipulate the ODEs with sympy:
- the *infection terms* of a susceptible-like class X are the negative terms of dX that
  contain an infectious-like class; the compartment where the same term is positive is the
  infection destination (E or I);
- the *exit terms* of a class are its negative terms that reappear positive in another
  compartment (recovery, progression).

Notation follows the basic templates (c*rho*S*I/N, recovery nu, births f, deaths mu, disease
deaths alpha). New parameters never reuse `nu`. Per-group compartments and parameters get the
group as suffix: S_prisoner, V_staff, alpha_prisoner.
"""
from __future__ import annotations

import copy
import re

import sympy as sp

from .verify import parse_expr

INFECTIOUS = {"infectious", "carrier"}                  # appear in the force of infection
SUSCEPTIBLE_LIKE = {"susceptible", "partially_susceptible", "vaccinated", "prophylactic"}
DISEASE_DEATH_FROM = {"infectious", "treated", "quarantined", "hospitalized"}


# ---------------------------------------------------------------- template helpers
def _group(t: dict, comp: str) -> str:
    """Host/sub-population group of a compartment: from the template's `groups` map, else
    the suffix after the first underscore ("S_h" -> "h")."""
    groups = t.get("groups") or {}
    if comp in groups:
        return groups[comp]
    return comp.split("_", 1)[1] if "_" in comp else ""


def _sfx(group: str) -> str:
    return f"_{group}" if group else ""


def _label(group: str) -> str:
    return f" ({group})" if group else ""


def _with_role(t: dict, roles: set | str, comps: list | None = None) -> list[str]:
    roles = {roles} if isinstance(roles, str) else roles
    tr = t.get("roles", {})
    return [c for c in (comps if comps is not None else t["compartments"]) if tr.get(c) in roles]


def _add_compartment(t: dict, name: str, role: str, group: str, ode: str = "0") -> None:
    t["compartments"].append(name)
    t["roles"][name] = role
    t.setdefault("groups", {})[name] = group
    t["ode"][f"d{name}"] = ode


def _expr(t: dict, comp: str) -> sp.Expr:
    return sp.expand(parse_expr(t["ode"][f"d{comp}"]))


def _set(t: dict, comp: str, expr: sp.Expr) -> None:
    t["ode"][f"d{comp}"] = sp.sstr(expr) if expr != 0 else "0"


def _append(t: dict, comp: str, term: str) -> None:
    """Add a term (written with its sign, e.g. '- mu*S') without re-rendering the ODE."""
    cur = t["ode"][f"d{comp}"].strip()
    if cur in ("", "0"):
        t["ode"][f"d{comp}"] = term[2:] if term.startswith("+ ") else "-" + term[2:]
    else:
        t["ode"][f"d{comp}"] = f"{cur} {term}"


def _flow(t: dict, src: str, dst: str, rate: str) -> None:
    _append(t, src, f"- {rate}")
    _append(t, dst, f"+ {rate}")


def _syms(comps) -> set:
    return {sp.Symbol(c) for c in comps}


def _infection_terms(t: dict, comp: str) -> list[tuple[sp.Expr, str]]:
    """(term, destination) for each infection term of a susceptible-like compartment."""
    inf = _syms(_with_role(t, INFECTIOUS))
    out = []
    for term in sp.Add.make_args(_expr(t, comp)):
        if term.could_extract_minus_sign() and term.free_symbols & inf:
            dest = next((c for c in t["compartments"] if c != comp
                         and _contains(_expr(t, c), -term)), None)
            out.append((term, dest))
    return out


CARE = {"treated", "quarantined", "hospitalized", "dead", "vaccinated", "prophylactic"}


def _natural_inflows_from(t: dict, comp: str) -> list[tuple[str, sp.Expr]]:
    """(destination, term) for each natural-history flow out of `comp` (recovery,
    progression, carrier formation): positive terms in another compartment's ODE that
    contain `comp` and are not infection terms. Flows into intervention/outcome classes
    added by other modifiers are excluded."""
    x = sp.Symbol(comp)
    sus = _syms(_with_role(t, SUSCEPTIBLE_LIKE))
    out = []
    for c in t["compartments"]:
        if c == comp or t["roles"].get(c) in CARE:
            continue
        for term in sp.Add.make_args(_expr(t, c)):
            if (x in term.free_symbols and not term.could_extract_minus_sign()
                    and not term.free_symbols & sus):
                out.append((c, term))
    return out


def _contains(expr: sp.Expr, term: sp.Expr) -> bool:
    term = sp.expand(term)
    return any(sp.expand(a - term) == 0 for a in sp.Add.make_args(expr))


def _transmission_subs(t: dict, old: sp.Symbol, new: sp.Expr) -> None:
    """In every infection term, replace infectious class `old` by `new` (e.g. I -> I +
    theta_T*I_T). Other occurrences of `old` (its own exit flows) are untouched."""
    sus = _with_role(t, SUSCEPTIBLE_LIKE)
    for c in t["compartments"]:
        expr = _expr(t, c)
        terms = []
        changed = False
        for term in sp.Add.make_args(expr):
            if old in term.free_symbols and term.free_symbols & _syms(sus):
                terms.append(sp.expand(term.subs(old, new)))
                changed = True
            else:
                terms.append(term)
        if changed:
            _set(t, c, sp.Add(*terms))


def _rename(t: dict, tag: str) -> None:
    t["name"] = t.get("name", "") + f"+{tag}"


# ---------------------------------------------------------------- modifiers
def stratify(tpl: dict, groups: list[str]) -> dict:
    """Split the population into groups (risk groups, sub-populations), each with its own copy
    of every compartment. Transmission mixes groups through a contact matrix: the infection
    term c*rho*S*I/N of group g becomes rho*S_g*sum_h c_g_from_h*I_h/N_h. Every other
    parameter is shared; later modifiers add per-group parameters where needed."""
    t = copy.deepcopy(tpl)
    groups = [g for g in dict.fromkeys(groups) if g]
    base = list(t["compartments"])
    inf = _syms(_with_role(t, INFECTIOUS))
    sus = _syms(_with_role(t, SUSCEPTIBLE_LIKE))
    c, n = sp.Symbol("c"), sp.Symbol("N")
    new_ode, roles, grp = {}, {}, {}
    for g in groups:
        ren = {sp.Symbol(x): sp.Symbol(f"{x}_{g}") for x in base}
        for x in base:
            terms = []
            for term in sp.Add.make_args(_expr(t, x)):
                infs = term.free_symbols & inf
                if infs and term.free_symbols & sus:
                    (j,) = infs  # transmission terms are linear in one infectious class
                    per_n = n in term.free_symbols
                    mix = sp.Add(*[sp.Symbol(f"c_{g}_from_{h}") * sp.Symbol(f"{j}_{h}")
                                   / (sp.Symbol(f"N_{h}") if per_n else 1) for h in groups])
                    term = term.subs({c: 1, n: 1}).xreplace(
                        {**{k: v for k, v in ren.items() if k != j}, j: mix})
                else:
                    term = term.xreplace(ren)
                terms.append(term)
            new_ode[f"d{x}_{g}"] = sp.sstr(sp.Add(*terms))
            roles[f"{x}_{g}"] = t["roles"][x]
            grp[f"{x}_{g}"] = g
    t["compartments"] = list(roles)
    t["ode"], t["roles"], t["groups"] = new_ode, roles, grp
    if "c" in t["parameters"]:
        desc = t["parameters"].pop("c")
        for g in groups:
            for h in groups:
                t["parameters"][f"c_{g}_from_{h}"] = f"{desc} of group {g} with group {h}"
    _rename(t, "stratified")
    return t


def _protect(tpl: dict, groups, comp: str, role: str, rate: str, rate_desc: str,
             eff: str, eff_desc: str, tag: str) -> dict:
    """Shared by vaccination and prophylaxis: S -> X at `rate`; X is infected at (1 - eff)
    times the force of infection on S, into the same destination."""
    t = copy.deepcopy(tpl)
    targets = set(groups or [])
    for s in _with_role(t, "susceptible"):
        g = _group(t, s)
        if targets and g not in targets:
            continue
        x, r = f"{comp}{_sfx(g)}", f"{rate}{_sfx(g)}"
        infection = _infection_terms(t, s)
        _add_compartment(t, x, role, g)
        _flow(t, s, x, f"{r}*{s}")
        t["parameters"][r] = f"{rate_desc}{_label(g)}"
        for term, dest in infection:
            leak = sp.Symbol(x) * term / sp.Symbol(s) * (1 - sp.Symbol(eff))
            _set(t, x, _expr(t, x) + leak)
            if dest:
                _set(t, dest, _expr(t, dest) - leak)
    t["parameters"][eff] = eff_desc
    _rename(t, tag)
    return t


def add_vaccination(tpl: dict, groups: list[str] | None = None) -> dict:
    """Vaccinated class V[_g]: susceptibles vaccinated at rate v[_g]; vaccine efficacy VE
    (leaky: V is infected at (1 - VE) times the force of infection)."""
    return _protect(tpl, groups, "V", "vaccinated", "v", "vaccination rate of susceptibles",
                    "VE", "vaccine efficacy (relative reduction in susceptibility)",
                    "vaccination")


def add_prophylaxis(tpl: dict, groups: list[str] | None = None) -> dict:
    """Prophylaxis-protected class P[_g] (pre/post-exposure prophylaxis): susceptibles
    enter at rate prophylaxis_rate[_g]; efficacy VE_P."""
    return _protect(tpl, groups, "P", "prophylactic", "prophylaxis_rate",
                    "rate susceptibles start prophylaxis", "VE_P",
                    "prophylaxis efficacy (relative reduction in susceptibility)",
                    "prophylaxis")


def _care(tpl: dict, groups, prefix: str, role: str, rate: str, rate_desc: str,
          recovery: str | None, recovery_desc: str, infectiousness: str | None,
          inf_desc: str, tag: str) -> dict:
    """Shared by treatment, quarantine and hospitalization: I -> X at `rate`; X leaves along
    the same exits as I (recovery), with recovery parameter `recovery` in place of nu if
    given; X contributes `infectiousness`*X to transmission wherever I does (if given)."""
    t = copy.deepcopy(tpl)
    targets = set(groups or [])
    recovery_used = False
    for i in _with_role(t, "infectious"):
        g = _group(t, i)
        if targets and g not in targets:
            continue
        x, r = f"{prefix}{_sfx(g)}", f"{rate}{_sfx(g)}"
        exits = _natural_inflows_from(t, i)
        recovery_used |= any(sp.Symbol("nu") in term.free_symbols for _, term in exits)
        _add_compartment(t, x, role, g)
        _flow(t, i, x, f"{r}*{i}")
        t["parameters"][r] = f"{rate_desc}{_label(g)}"
        for dest, term in exits:
            out = term.subs(sp.Symbol(i), sp.Symbol(x))
            if recovery:
                out = out.subs(sp.Symbol("nu"), sp.Symbol(recovery))
            _set(t, x, _expr(t, x) - out)
            _set(t, dest, _expr(t, dest) + out)
        if infectiousness:
            _transmission_subs(t, sp.Symbol(i),
                               sp.Symbol(i) + parse_expr(infectiousness) * sp.Symbol(x))
    if recovery and recovery_used:
        t["parameters"][recovery] = recovery_desc
    if infectiousness:
        for s in re.findall(r"[A-Za-z_][A-Za-z0-9_]*", infectiousness):
            t["parameters"].setdefault(s, inf_desc)
    _rename(t, tag)
    return t


def add_treatment(tpl: dict, groups: list[str] | None = None) -> dict:
    """Treated infectious class I_T[_g]: infectious start treatment at treatment_rate[_g],
    recover at nu_T, and transmit at relative infectiousness theta_T."""
    return _care(tpl, groups, "I_T", "treated", "treatment_rate",
                 "rate infectious individuals start treatment", "nu_T",
                 "recovery rate under treatment", "theta_T",
                 "relative infectiousness of treated individuals", "treatment")


def add_quarantine(tpl: dict, groups: list[str] | None = None) -> dict:
    """Quarantined infectious class I_Q[_g]: infectious are isolated at q_rate[_g], recover
    as I does, and transmit at (1 - quarantine_effectiveness)."""
    return _care(tpl, groups, "I_Q", "quarantined", "q_rate",
                 "rate infectious individuals are quarantined/isolated", None, "",
                 "(1 - quarantine_effectiveness)",
                 "reduction in transmission from quarantined individuals (0-1)", "quarantine")


def add_hospitalization(tpl: dict, groups: list[str] | None = None) -> dict:
    """Hospitalized class H[_g]: infectious are hospitalized at h_rate[_g] and recover at
    nu_H; hospitalized patients do not transmit."""
    return _care(tpl, groups, "H", "hospitalized", "h_rate",
                 "hospitalization rate of infectious individuals", "nu_H",
                 "recovery (discharge) rate from hospital", None, "", "hospitalization")


def add_death_outcome(tpl: dict) -> dict:
    """Dead class D[_g] counting disease deaths: every infected class (infectious, treated,
    quarantined, hospitalized) dies of the disease at alpha[_g] into D[_g]."""
    t = copy.deepcopy(tpl)
    for c in _with_role(t, DISEASE_DEATH_FROM):
        g = _group(t, c)
        d, a = f"D{_sfx(g)}", f"alpha{_sfx(g)}"
        if d not in t["compartments"]:
            _add_compartment(t, d, "dead", g)
        _flow(t, c, d, f"{a}*{c}")
        t["parameters"][a] = f"disease-induced death rate{_label(g)}"
    _rename(t, "deaths")
    return t


def add_imports(tpl: dict) -> dict:
    """Imported infections: import_rate[_g] infected individuals per day enter where local
    infections enter (E or I). Imports add people, so they are exempt from flow balance."""
    t = copy.deepcopy(tpl)
    for s in _with_role(t, "susceptible"):
        g = _group(t, s)
        dests = {d for _, d in _infection_terms(t, s) if d}
        for dest in dests:
            _append(t, dest, f"+ import_rate{_sfx(g)}")
        t["parameters"][f"import_rate{_sfx(g)}"] = f"imported infections per day{_label(g)}"
    _rename(t, "imports")
    return t


def add_vital(tpl: dict) -> dict:
    """Add births (into the susceptible class) and deaths (out of every living class).

    Each host group gets its own birth rate f[_g] (proportional to N[_g]) and death rate mu[_g].
    """
    t = copy.deepcopy(tpl)
    groups: dict[str, list[str]] = {}
    for c in t["compartments"]:
        groups.setdefault(_group(t, c), []).append(c)
    for g, comps in groups.items():
        s, label = _sfx(g), _label(g)
        susceptible = (_with_role(t, "susceptible", comps) or comps)[0]
        t["parameters"][f"f{s}"] = f"birth rate{label}"
        t["parameters"][f"mu{s}"] = f"death rate{label}"
        rhs = t["ode"][f"d{susceptible}"].lstrip()
        sep = " - " if rhs.startswith("-") else " + "
        t["ode"][f"d{susceptible}"] = f"f{s}*N{s}{sep}{rhs.lstrip('+-').lstrip()}"
        for c in comps:
            if t.get("roles", {}).get(c) != "dead":
                _append(t, c, f"- mu{s}*{c}")
    _rename(t, "vital")
    return t


def add_disease_mortality(tpl: dict) -> dict:
    """Add a disease-induced death rate alpha[_g] out of each infected class (deaths not
    counted in a compartment; use the `death` modifier to count them in D).

    K&R (Programs 2.3/2.4) write this as a probability rho of dying before recovering; the
    equivalent extra rate is alpha = rho*(nu + mu)/(1 - rho)."""
    t = copy.deepcopy(tpl)
    for c in _with_role(t, DISEASE_DEATH_FROM):
        g = _group(t, c)
        t["parameters"][f"alpha{_sfx(g)}"] = f"disease-induced death rate{_label(g)}"
        _append(t, c, f"- alpha{_sfx(g)}*{c}")
    _rename(t, "mortality")
    return t


_PER_CAPITA = re.compile(r"/N(_[A-Za-z0-9_]+)?\b")


def set_density_dependent(tpl: dict) -> dict:
    """Switch transmission from frequency dependence (c*rho*S*I/N) to density dependence
    (beta*S*I with numbers, not proportions): the force of infection no longer scales with 1/N."""
    t = copy.deepcopy(tpl)
    t["ode"] = {k: _PER_CAPITA.sub("", v) for k, v in t["ode"].items()}
    for k in ("c", "c_m"):
        if k in t["parameters"]:
            t["parameters"][k] += " per susceptible-infectious pair (density-dependent)"
    _rename(t, "density")
    return t


def _paren(e: str) -> str:
    return f"({e})" if re.search(r"[+-]", e.lstrip("-")) else e


def _render_infection(coef: sp.Expr, x: sp.Symbol, contact: list, inf: list) -> str | None:
    """Render x*coef as  -x*rho*(1 - VE)*(c_a*(I_a + theta_T*I_T_a)/N_a + ...)  or return
    None if coef does not have that shape."""
    coef = sp.expand(coef)
    # sign of the flow: evaluate with every symbol at 0.3 (rates > 0, fractions in (0, 1))
    sign = "-" if coef.subs({sym: sp.Rational(3, 10) for sym in coef.free_symbols}) < 0 else "+"
    if sign == "-":
        coef = sp.expand(-coef)
    factors = []
    for name, f in (("VE", 1 - sp.Symbol("VE")), ("VE_P", 1 - sp.Symbol("VE_P")),
                    ("rho", sp.Symbol("rho"))):
        if sp.Symbol(name) in coef.free_symbols:
            q = sp.expand(sp.cancel(coef / f))
            if sp.Symbol(name) not in q.free_symbols:
                coef, factors = q, factors + [f]
    parts = []
    used = sp.Integer(0)
    for c in [c for c in contact if c in coef.free_symbols] or [sp.Integer(1)]:
        part = sp.expand(coef.coeff(c)) if c != 1 else coef
        num, den = sp.fraction(sp.together(part))
        num = sp.expand(num)
        inner = []
        for j in inf:
            w = sp.expand(num.coeff(j))
            if w != 0:
                inner.append(sp.sstr(j) if w == 1 else f"{_paren(sp.sstr(w))}*{j}")
        if not inner or sp.expand(sum(num.coeff(j) * j for j in inf) - num) != 0:
            return None
        body = " + ".join(inner)
        body = f"({body})" if len(inner) > 1 else body
        cs = "" if c == 1 else f"{c}*"
        parts.append(f"{cs}{body}" + (f"/{sp.sstr(den)}" if den != 1 else ""))
        used += c * part if c != 1 else part
    if sp.expand(used - coef) != 0:
        return None
    pre = "*".join([str(x)] + [_paren(sp.sstr(f)) for f in factors])
    total = " + ".join(parts)
    return f"{sign} {pre}*" + (f"({total})" if len(parts) > 1 else total)


def tidy(tpl: dict) -> dict:
    """Readable ODEs after symbolic edits: each infection flow is written as
    -S*rho*(1 - VE)*(c_a_from_a*(I_a + theta_T*I_T_a)/N_a + c_a_from_b*I_b/N_b), other terms
    as sympy prints them. Falls back to the sympy form if a term has another shape."""
    t = copy.deepcopy(tpl)
    sus = sorted(_syms(_with_role(t, SUSCEPTIBLE_LIKE)), key=str)
    inf = [sp.Symbol(c) for c in t["compartments"]
           if t["roles"].get(c) in INFECTIOUS | {"treated", "quarantined"}]
    contact = sorted({sp.Symbol(p) for p in t["parameters"] if re.match(r"^c(_|$)", p)}, key=str)
    for c in t["compartments"]:
        expr = _expr(t, c)
        if len(sp.Add.make_args(expr)) < 2:
            continue
        rest, rendered = expr, []
        for x in sus:
            coef = sp.Add(*[a for a in sp.Add.make_args(sp.expand(expr.coeff(x)))
                            if a.free_symbols & set(inf)])
            if coef == 0:
                continue
            text = _render_infection(coef, x, contact, inf)
            if text is None:
                rendered = None
                break
            rest = sp.expand(rest - coef * x)
            rendered.append(text)
        if not rendered:
            continue
        head = sp.sstr(rest) if rest != 0 else ""
        body = " ".join(rendered)
        out = f"{head} {body}".strip() if head else (body[2:] if body.startswith("+ ")
                                                       else "-" + body[2:])
        assert sp.expand(parse_expr(out) - expr) == 0, (c, out)
        t["ode"][f"d{c}"] = out
    return t


# ---------------------------------------------------------------- registry
_KR = ("Keeling, M. J. & Rohani, P. (2008). Modeling Infectious Diseases in Humans and Animals. "
       "Princeton University Press.")
_KR_URL = "https://warwick.ac.uk/fac/cross_fac/zeeman_institute/staffv2/keeling/mid/"
_HC = {"citation": "Hethcote, H. W. (2000). The Mathematics of Infectious Diseases. SIAM "
                   "Review, 42(4), 599-653.", "link": "https://doi.org/10.1137/S0036144500371907"}

# Operators over the ontology: `requires` (template features it needs), `effects` (features
# it sets; for set-valued facets, values it adds), `args` (spec-derived arguments it takes),
# plus description and references like a template. Dict order = application order.
MODIFIERS = {
    "density": {
        "apply": set_density_dependent,
        "description": "Density-dependent transmission: the force of infection is c*rho*I "
                       "rather than c*rho*I/N, so contacts grow with population size.",
        "requires": {"transmission_scaling": "frequency"},
        "effects": {"transmission_scaling": "density"},
        "references": [{"citation": _KR + " Program 2.3 (vs 2.4 for frequency dependence).",
                        "link": _KR_URL + "chapter2/program_2_3/"}],
    },
    "stratify": {
        "apply": stratify, "args": ["groups"],
        "description": "Population split into groups, each with its own compartments; "
                       "groups mix through a contact matrix c_g_from_h.",
        "requires": {"population_structure": "homogeneous", "transmission_route": "direct"},
        "effects": {"population_structure": "risk_groups"},
        "references": [{"citation": _KR + " Programs 3.1-3.2.",
                        "link": _KR_URL + "chapter3/program_3_2/"}],
    },
    "vaccination": {
        "apply": add_vaccination, "args": ["groups"],
        "description": "Vaccinated class V: susceptibles vaccinated at rate v, infected at "
                       "(1 - VE) times the force of infection.",
        "requires": {}, "effects": {"interventions": ["vaccination"]},
        "references": [{"citation": _KR + " Program 8.2.",
                        "link": _KR_URL + "chapter8/program_8_2/"}, _HC],
    },
    "prophylaxis": {
        "apply": add_prophylaxis, "args": ["groups"],
        "description": "Prophylaxis class P: susceptibles enter at prophylaxis_rate, infected "
                       "at (1 - VE_P) times the force of infection.",
        "requires": {}, "effects": {"interventions": ["prophylaxis"]},
        "references": [_HC],
    },
    "treatment": {
        "apply": add_treatment, "args": ["groups"],
        "description": "Treated class I_T: infectious start treatment at treatment_rate, "
                       "recover at nu_T and transmit at relative infectiousness theta_T.",
        "requires": {}, "effects": {"interventions": ["treatment"]},
        "references": [_HC],
    },
    "quarantine": {
        "apply": add_quarantine, "args": ["groups"],
        "description": "Quarantined class I_Q: infectious isolated at q_rate, transmitting at "
                       "(1 - quarantine_effectiveness).",
        "requires": {}, "effects": {"interventions": ["quarantine"]},
        "references": [_HC],
    },
    "hospitalization": {
        "apply": add_hospitalization, "args": ["groups"],
        "description": "Hospitalized class H: infectious hospitalized at h_rate, discharged "
                       "at nu_H, not transmitting.",
        "requires": {}, "effects": {"outcomes": ["hospitalization"]},
        "references": [_HC],
    },
    "death": {
        "apply": add_death_outcome,
        "description": "Dead class D: disease deaths at alpha from every infected class are "
                       "counted in D.",
        "requires": {"disease_mortality": False},
        "effects": {"outcomes": ["death"], "disease_mortality": True},
        "references": [{"citation": _KR + " Programs 2.3 and 2.4.",
                        "link": _KR_URL + "chapter2/program_2_4/"}],
    },
    "imports": {
        "apply": add_imports,
        "description": "Imported infections at import_rate per day into the infection "
                       "destination (E or I).",
        "requires": {"imports": False}, "effects": {"imports": True},
        "references": [{"citation": _KR + " Program 6.6.",
                        "link": _KR_URL + "chapter6/program_6_6/"}],
    },
    "vital": {
        "apply": add_vital,
        "description": "Births (f*N into S) and natural deaths (mu from every compartment), "
                       "one f/mu pair per group.",
        "requires": {"demography": "closed"},
        "effects": {"demography": "births_deaths"},
        "references": [{"citation": _KR + " Program 2.2.",
                        "link": _KR_URL + "chapter2/program_2_2/"}],
    },
    "mortality": {
        "apply": add_disease_mortality,
        "description": "Disease-induced deaths at extra rate alpha from each infected class "
                       "(alpha = rho*(nu + mu)/(1 - rho) for K&R's death probability rho).",
        "requires": {"disease_mortality": False},
        "effects": {"disease_mortality": True},
        "references": [{"citation": _KR + " Programs 2.3 and 2.4.",
                        "link": _KR_URL + "chapter2/program_2_4/"}],
    },
}


def effect_applied(feats: dict, effects: dict) -> dict:
    out = dict(feats)
    for k, v in effects.items():
        out[k] = sorted(set(out[k]) | set(v)) if isinstance(v, list) else v
    return out


def wanted(feats: dict, want: dict, effects: dict) -> bool:
    """The effect moves the template toward `want` and is not already present."""
    for k, v in effects.items():
        if isinstance(v, list):
            if not set(v) <= set(want[k]) or set(v) <= set(feats[k]):
                return False
        elif want[k] != v or feats[k] == v:
            return False
    return True


def applicable(tpl_or_feats: dict, name: str, accepts=None) -> bool:
    feats = tpl_or_feats.get("features", tpl_or_feats)
    accepts = tpl_or_feats.get("accepts_modifiers", []) if accepts is None else accepts
    return (name in accepts
            and all(feats[k] == v for k, v in MODIFIERS[name]["requires"].items()))


def apply_modifier(tpl: dict, name: str, args: dict | None = None) -> dict:
    """Apply one modifier: change the structure, the features, the description and the
    references."""
    mod = MODIFIERS[name]
    kwargs = {k: v for k, v in (args or {}).items() if k in mod.get("args", [])}
    t = mod["apply"](tpl, **kwargs)
    t["features"] = effect_applied(t["features"], mod["effects"])
    t["description"] = f"{t.get('description', '')} + {mod['description']}".strip(" +")
    t["references"] = t.get("references", []) + [
        r for r in mod["references"] if r not in t.get("references", [])]
    t["modifiers"] = t.get("modifiers", []) + [name]
    return t
