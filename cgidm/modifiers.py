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


_TOKEN = r"(?<![A-Za-z0-9_]){}(?![A-Za-z0-9_])"   # a whole identifier / expression
_BIRTH = re.compile(r"^(f|b|birth|Lambda)(_[A-Za-z0-9_]+)?$")


def add_newborn_vaccination(tpl: dict, groups: list[str] | None = None) -> dict:
    """A proportion pv[_g] of births is vaccinated before entering the population and is
    born immune (K&R Program 8.1): the birth term B of each susceptible class becomes
    (1 - pv)*B there and pv*B in the recovered class of the same group (or in a new
    vaccinated class V[_g] with the group's natural deaths if there is no recovered class).
    `groups`: only these groups' newborns are vaccinated ([] = all). Needs births."""
    t = copy.deepcopy(tpl)
    done = False
    for x in _with_role(t, "susceptible"):
        g = _group(t, x)
        if groups and g not in groups:
            continue
        births = [a for a in sp.Add.make_args(_expr(t, x))
                  if a.could_extract_minus_sign() is False and sp.Symbol(x) not in a.free_symbols
                  and any(_BIRTH.match(q.name) for q in a.free_symbols)]
        if not births:
            continue
        s, label = _sfx(g), _label(g)
        pv = f"pv{s}"
        t["parameters"][pv] = f"proportion of newborns vaccinated (born immune){label}"
        b = sp.Add(*births)
        dest = next((c for c in _with_role(t, "recovered") if _group(t, c) == g), None)
        if dest is None:
            dest = f"V{s}"
            deaths = [a for a in sp.Add.make_args(_expr(t, x)) if a.could_extract_minus_sign()
                      and a.free_symbols - {sp.Symbol(x)} and all(
                          _BIRTH.match(q.name) is None for q in a.free_symbols)
                      and all(q.name.startswith("mu") or q == sp.Symbol(x)
                              for q in a.free_symbols)]
            _add_compartment(t, dest, "vaccinated", g)
            for d in deaths:
                _append(t, dest, f"- {sp.sstr(-d.subs(sp.Symbol(x), sp.Symbol(dest)))}")
        # rewrite the birth term in place: f*N -> f*N*(1 - pv); else append - pv*B
        before = parse_expr(t["ode"][f"d{x}"])
        bstr = f"f{s}*N{s}" if b == sp.Symbol(f"f{s}") * sp.Symbol(f"N{s}") else sp.sstr(b)
        text = re.sub(_TOKEN.format(re.escape(f"f{s}*N{s}")), f"f{s}*N{s}*(1 - {pv})",
                      t["ode"][f"d{x}"], count=1)
        if text == t["ode"][f"d{x}"] or sp.simplify(
                parse_expr(text) - (before - sp.Symbol(pv) * b)) != 0:
            text = t["ode"][f"d{x}"] + f" - {pv}*{bstr}"
        t["ode"][f"d{x}"] = text
        _append(t, dest, f"+ {pv}*{bstr}")
        done = True
    if not done:
        raise ValueError("newborn_vaccination needs births into a susceptible class")
    _rename(t, "newborn_vaccination")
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
    for k in ("c", "a"):           # contact rate / vector biting rate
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
    "newborn_vaccination": {
        "apply": add_newborn_vaccination, "args": ["groups"],
        "description": "Newborn vaccination: a proportion pv of births is vaccinated before "
                       "entering the population and is born immune (into R, or a new V).",
        "requires": {"demography": "births_deaths"},
        "effects": {"interventions": ["newborn_vaccination"]},
        "references": [{"citation": _KR + " Program 8.1.",
                        "link": _KR_URL + "chapter8/program_8_1/"}],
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


# ---------------------------------------------------------------- parameter effects
# Interventions with kind "" add no compartment: they change a rate the template already has
# (masks reduce contact, repellents reduce biting, insecticide raises vector mortality). They are not an
# ontology facet (they do not change structure, so they play no part in selection); after
# the structural modifiers, apply_parameter_effects() rewrites the target parameter p in
# every ODE:
#     p  ->  p * Π (1 - eff_i [*Heaviside(t - start_i)])  +  Σ delta_j [*Heaviside(t - start_j)]
# Effects on the same parameter combine: reductions multiply (independent protection),
# increases add (independent extra rates).


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "intervention"


def effect_targets(t: dict, iv: dict) -> list[str]:
    """Parameters an intervention acts on: `acts_on` itself or its per-group versions
    (c -> c_a_from_b, mu -> mu_h), limited to `targets` groups when the model is stratified."""
    base = iv.get("acts_on") or ""
    ps = [p for p in t["parameters"] if base and (p == base or p.startswith(base + "_"))]
    targets = iv.get("targets") or []
    if targets:
        ps = [p for p in ps if p == base or p[len(base) + 1:].split("_from_")[0] in targets]
    return ps


def _effect(iv: dict, base: str) -> tuple[str, sp.Expr, dict] | None:
    """("mul", factor, new params) or ("add", term, new params). A `form` starting with *, +
    or - is used as written (None if it does not parse); otherwise (no form, or a form in
    words) `effect` picks the default: reduce -> *(1 - eff_<name>), increase ->
    + delta_<name>."""
    name, slug = iv.get("name", ""), _slug(iv.get("name", ""))
    form = (iv.get("form") or "").strip()
    if form[:1] in "*+-" and form:
        try:
            e = parse_expr(form[1:])
        except Exception:  # noqa: BLE001 - not an expression: leave it to the LLM
            return None
        op, e = ("mul", e) if form[0] == "*" else ("add", e if form[0] == "+" else -e)
        how = "multiplies" if op == "mul" else "adds to"
        new = {s.name: f"parameter of {name} ({how} {base})" for s in e.free_symbols
               if s.name != "t"}
    elif iv.get("effect") not in (None, "", "reduce", "increase"):
        return None
    elif iv.get("effect") == "increase":
        p = f"delta_{slug}"
        op, e, new = "add", sp.Symbol(p), {p: f"increase due to {name} (adds to {base})"}
    else:
        p = f"eff_{slug}"
        op, e, new = "mul", 1 - sp.Symbol(p), {
            p: f"efficacy of {name}: fraction by which it reduces {base} (0-1)"}
    if iv.get("start") is not None:
        h = sp.Heaviside(sp.Symbol("t") - sp.nsimplify(iv["start"]))
        e = 1 + sp.expand((e - 1) * h) if op == "mul" else e * h
    return op, e, new


def _factor_str(f: sp.Expr) -> str:
    """1 - eff*Heaviside(t - t0) rather than sympy's -eff*Heaviside(t - t0) + 1."""
    g = sp.expand(1 - f)
    if g == 0 or (g.is_number and not f.is_number):
        return sp.sstr(f)
    gs = sp.sstr(g)
    return f"1 - ({gs})" if g.is_Add else f"1 - {gs}"


def _sub_param(ode: str, p: str, new: str, wrap: bool) -> str:
    """Replace the token p by `new`, in parentheses where precedence needs it."""
    def repl(m):
        before, after = ode[:m.start()].rstrip(), ode[m.end():].lstrip()
        need = wrap or before.endswith("/") or after.startswith(("**", "^"))
        return f"({new})" if need else new
    return re.sub(_TOKEN.format(re.escape(p)), repl, ode)


def apply_parameter_effects(tpl: dict, interventions: list[dict]) -> dict:
    """Rewrite each target parameter as above. Interventions that cannot be applied (no
    acts_on, no such parameter, a form in words) are listed in `parameter_effects_skipped`
    and left to the compose step; the verifier flags them."""
    t = copy.deepcopy(tpl)
    per_param: dict[str, dict[str, list]] = {}
    applied, skipped = [], []
    original = {"parameters": dict(t["parameters"])}   # targets never include added parameters
    for iv in interventions:
        ps = effect_targets(original, iv)
        eff = _effect(iv, iv.get("acts_on", "")) if ps else None
        if not eff:
            skipped.append(iv.get("name", ""))
            continue
        op, e, new = eff
        for p in ps:
            per_param.setdefault(p, {"mul": [], "add": []})[op].append(e)
        for k, v in new.items():
            t["parameters"].setdefault(k, v)
        applied.append({"intervention": iv.get("name", ""), "acts_on": ps,
                        "parameters": list(new), "form": op})
    for p, ch in per_param.items():
        text = p + "".join(f"*({_factor_str(f)})" for f in ch["mul"])
        for a in ch["add"]:
            s = sp.sstr(a)
            text += f" - {s[1:]}" if s.startswith("-") else f" + {s}"
        sym = sp.Symbol(p)
        for k, ode in t["ode"].items():
            out = _sub_param(ode, p, text, wrap=bool(ch["add"]))
            if out != ode:
                assert sp.simplify(parse_expr(out) - parse_expr(ode).xreplace(
                    {sym: parse_expr(text)})) == 0, (k, out)
                t["ode"][k] = out
    if applied:
        t["parameter_effects"] = applied
        t["description"] = (f"{t.get('description', '')} + parameter effects: "
                            + ", ".join(a["intervention"] for a in applied)).strip(" +")
    if skipped:
        t["parameter_effects_skipped"] = skipped
    return t
