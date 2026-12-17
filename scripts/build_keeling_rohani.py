"""Build cgidm/templates/keeling_rohani/*.json: every program from Keeling & Rohani (2008),
"Modeling Infectious Diseases in Humans and Animals" (programs 2.1-8.4; the website's
Program 8.5 page has no content).

Source of truth is each program's page on the book website:
- equations: the page's equation image, in the page's notation (nu births, mu deaths, m
  disease mortality, alpha_0/alpha_1 birth forcing, K carrying capacity, ...);
- parameter descriptions, requirements, units and titles: the page's text, copied verbatim
  into scripts/keeling_rohani_website.json and attached to each card as `parameter_table`;
- the published code (linked in `references`) only where the page has no equation, or
  where the page's equation contains an evident typo. Every such case, and every equation
  written out that the page leaves implicit (e.g. R = 1 - S - I), is listed in `notes`.

Births/deaths written in K&R notation are declared in `nonconserved`, so the verifier's
flow-balance check does not depend on symbol names (K&R's nu is a birth rate; in the basic
templates nu is recovery).

Each entry is described in the ontology's vocabulary (cgidm/ontology.py): `features` (facets,
derived from the tags given below), `roles` (compartment meanings) and, for programs that a
basic template plus modifiers reproduces exactly, `equivalent_to` (checked by
tests/test_catalog.py).

Run:  python3 scripts/build_keeling_rohani.py
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT.parent / "cgidm" / "templates" / "keeling_rohani"
WEBSITE = json.loads((ROOT / "keeling_rohani_website.json").read_text())
WEB = WEBSITE["programs"]
SITE = "https://warwick.ac.uk/fac/cross_fac/zeeman_institute/staffv2/keeling/mid"
BOOK = ("Keeling, M. J. & Rohani, P. (2008). Modeling Infectious Diseases in Humans and "
        "Animals. Princeton University Press.")
CHAPTERS = {2: "Introduction to simple epidemic models", 3: "Host heterogeneities",
            4: "Multi-pathogen / multi-host models", 5: "Temporally forced models",
            6: "Stochastic dynamics", 7: "Spatial models", 8: "Controlling infectious diseases"}

ENTRIES: list[dict] = []


FORMALISM = {"ode": "ode", "ode+events": "ode+events", "sde": "sde",
             "stochastic_event": "gillespie", "individual_based": "individual_based",
             "network": "network", "cellular_automaton": "cellular_automaton"}
STRUCTURE = [("lattice", "lattice"), ("network", "network"), ("risk_groups", "risk_groups"),
             ("age_structure", "age"), ("metapopulation", "metapopulation"),
             ("spatial", "spatial")]


def facets(tags, kind):
    """Descriptive tags -> ontology facets (cgidm/ontology.py)."""
    t = set(tags)
    f = {"formalism": "tau_leap" if "tau_leap" in t else FORMALISM[kind]}
    for tag, outcome in (("SIS", "SIS"), ("SIRS", "SIRS"), ("SI", "SI")):
        if tag in t:
            f["infection_outcome"] = outcome
    if t & {"latent_period", "SEIR"}:
        f["latent_period"] = True
    for flag in ("staged_periods", "carrier", "imports", "disease_mortality"):
        if flag in t:
            f[flag] = True
    if "vector" in t:
        f["transmission_route"] = "vector"
    if "density_dependent" in t:
        f["transmission_scaling"] = "density"
    forcing = [v for k, v in (("seasonal_forcing", "seasonal"), ("term_time_forcing",
               "term_time"), ("seasonal_births", "seasonal_births")) if k in t]
    if forcing:
        f["forcing"] = forcing
    if "vital_dynamics" in t:
        f["demography"] = "births_deaths"
    for tag, value in STRUCTURE:
        if tag in t:
            f["population_structure"] = value
            break
    if "multi_strain" in t:
        f["strains"] = "multi"
    iv = sorted(t & {"newborn_vaccination", "random_vaccination", "pulse_vaccination",
                     "targeted_vaccination", "culling"})
    if iv:
        f["interventions"] = iv
    return f


ROLE_BY_PREFIX = {"S": "susceptible", "X": "susceptible", "E": "exposed", "I": "infectious",
                  "Y": "infectious", "R": "recovered", "Z": "recovered", "C": "carrier",
                  "P": "partially_susceptible", "lam": "force_of_infection", "XY": "pair",
                  "N": "status", "epsilon": "status", "tree": "susceptible",
                  "burning": "infectious", "empty": "recovered", "susceptible": "susceptible",
                  "exposed": "exposed", "infectious": "infectious", "reported": "infectious",
                  "culled": "removed"}


def roles(compartments, override=None):
    out = {c: ROLE_BY_PREFIX[c.split("_")[0]] for c in compartments or []}
    out.update(override or {})
    return out


# Programs that a basic template + modifiers reproduces exactly. `symbols` substitutes into
# the basic template's ODEs (simultaneously) to get K&R's notation; `compartments` renames.
KR_SYMBOLS = {"c": "beta", "rho": "1", "nu": "gamma", "N": "1"}
EQUIVALENT = {
    "2.1": {"template": "basic/sir", "modifiers": [], "symbols": KR_SYMBOLS},
    "2.2": {"template": "basic/sir", "modifiers": ["vital"], "symbols": {**KR_SYMBOLS,
                                                                         "f": "mu"}},
    "2.3": {"template": "basic/sir", "modifiers": ["density", "vital", "mortality"],
            "symbols": {**KR_SYMBOLS, "f": "nu", "alpha": "rho*(gamma + mu)/(1 - rho)"},
            "compartments": {"S": "X", "I": "Y", "R": "Z"}},
    "2.4": {"template": "basic/sir", "modifiers": ["vital", "mortality"],
            "symbols": {"c": "beta", "rho": "1", "nu": "gamma", "f": "nu/N",
                        "alpha": "rho*(gamma + mu)/(1 - rho)"},
            "compartments": {"S": "X", "I": "Y", "R": "Z"}},
    "2.5": {"template": "basic/sis", "modifiers": [], "symbols": KR_SYMBOLS},
    "2.6": {"template": "basic/seir", "modifiers": ["vital"], "symbols": {**KR_SYMBOLS,
                                                                          "f": "mu"}},
    "2.7": {"template": "basic/sicr", "modifiers": ["vital"],
            "symbols": {**KR_SYMBOLS, "f": "mu", "nu_c": "Gamma"}},
}

# ---------------------------------------------------------------- parameter descriptions
GREEK = {"alpha": "α", "beta": "β", "gamma": "γ", "Gamma": "Γ", "delta": "δ",
         "epsilon": "ε", "mu": "μ", "nu": "ν", "rho": "ρ", "sigma": "σ", "tau": "τ",
         "omega": "ω", "phi": "φ", "xi": "ξ", "psi": "ψ", "lam": "λ"}
_FUNCS = {"sin", "cos", "exp", "log", "sqrt", "Heaviside"}
_TOTAL = re.compile(r"^N(_[A-Za-z0-9_]+)?$")


def web_symbol(sym: str) -> str:
    base, _, idx = sym.partition("_")
    return GREEK.get(base, base) + (f"_{idx}" if idx else "")


def describe(prog: str, sym: str, extra: dict, alias: dict) -> str:
    """The page's description of `sym`. Indexed parameters take the description of their
    family (β_HL from the matrix β, γ_H from γ_i, ...) with the entry named."""
    if sym in extra:                 # wording states its own source
        return extra[sym]
    table = {r["symbol"]: r["description"] for r in WEB[prog]["parameters"]}
    w = alias.get(sym, web_symbol(sym))
    if w in table:
        return table[w]
    base = w.split("_")[0]
    for family in (f"{base}_i", f"{base}_ij", f"{base}_l", f"{base}ij", base):
        if family in table:
            return f"{table[family]} (this parameter: {w})"
    raise KeyError(f"Program {prog}: no description for {sym!r} ({w})")


def ode_symbols(ode: dict, compartments: list) -> list[str]:
    seen = []
    for e in ode.values():
        for s in re.findall(r"[A-Za-z_][A-Za-z0-9_]*", e):
            if s not in seen and s not in compartments and s not in _FUNCS and s != "t":
                seen.append(s)
    return seen


def add(prog, kind, description, compartments=None, ode=None, *, params=(), extra=None,
        alias=None, features=(), role_override=None, defaults=None, events=None, notes=(),
        verify_skip=(), nonconserved=(), code="py"):
    """`params`: parameters for a card without `ode`, or table symbols used only in N
    (e.g. N itself). With `ode`, the parameters are the ODE's symbols (minus derived
    totals N/N_* unless listed in `params`)."""
    ch = int(prog.split(".")[0])
    pid = prog.replace(".", "_")
    web = WEB[prog]
    page = f"{SITE}/chapter{ch}/program_{pid}/"
    title = web["title"]
    refs = [{"citation": f"{BOOK} Program {prog}: {title}.", "link": page}]
    if code:
        fname = "program_5_1.py" if prog == "5.1" else f"Program_{pid}.{code}"
        lang = {"py": "Python", "m": "MATLAB"}[code]
        refs.append({"citation": f"Program {prog} {lang} code (book website).",
                     "link": page + fname})
    syms = [s for s in ode_symbols(ode, compartments) if not _TOTAL.match(s)] if ode else []
    syms += [p for p in params if p not in syms]
    parameters = {s: describe(prog, s, extra or {}, alias or {}) for s in syms}
    ENTRIES.append({
        "name": f"KR_{pid}", "program": prog, "title": title,
        "chapter": f"{ch}. {CHAPTERS[ch]}", "kind": kind, "description": description,
        "tags": list(features), "features": facets(features, kind),
        "roles": roles(compartments, role_override), "accepts_modifiers": [],
        **({"equivalent_to": EQUIVALENT[prog]} if prog in EQUIVALENT else {}),
        "constraints": [web["requirements"]] if web["requirements"] else [],
        "units": web["units"], "references": refs,
        "compartments": compartments, "parameters": parameters, "ode": ode,
        "parameter_table": web["parameters"],
        **({"nonconserved": list(nonconserved)} if nonconserved else {}),
        **({"events": events} if events else {}),
        "defaults": defaults or {}, "notes": list(notes), "verify_skip": list(verify_skip),
    })


def total(terms):
    return "(" + " + ".join(terms) + ")"


FROM_CODE = " (not in the website's parameter table; from the program code)"
R_NOTE = "The page gives no equation for {r} ({r} = {rest}); it is written out here."

# ---------------------------------------------------------------- Chapter 2
add("2.1", "ode",
    "Closed population SIR with frequency-dependent transmission (proportions).",
    ["S", "I", "R"],
    {"dS": "-beta*S*I", "dI": "beta*S*I - gamma*I", "dR": "gamma*I"},
    features=["SIR"], defaults={"beta": 1.4247, "gamma": 0.14286})

add("2.2", "ode",
    "SIR with births equal to deaths (rate mu), so the population size is constant.",
    ["S", "I", "R"],
    {"dS": "mu - beta*S*I - mu*S", "dI": "beta*S*I - gamma*I - mu*I", "dR": "gamma*I - mu*R"},
    features=["SIR", "vital_dynamics"],
    defaults={"mu": 1 / (70 * 365), "beta": 520 / 365, "gamma": 1 / 7})

add("2.3", "ode",
    "SIR in numbers (X, Y, Z) with births nu, natural deaths mu, disease mortality given as "
    "a probability rho and density-dependent transmission beta*X*Y.",
    ["X", "Y", "Z"],
    {"dX": "nu - beta*X*Y - mu*X", "dY": "beta*X*Y - (gamma + mu)*Y/(1 - rho)",
     "dZ": "gamma*Y - mu*Z"},
    features=["SIR", "vital_dynamics", "disease_mortality", "density_dependent"],
    defaults={"rho": 0.5, "nu": 1 / (70 * 365), "mu": 1 / (70 * 365), "beta": 520 / 365,
              "gamma": 1 / 7},
    nonconserved=["nu", "mu"],
    notes=["Infection-induced deaths are implicit in (gamma + mu)*Y/(1 - rho); the "
           "equivalent explicit rate is rho*(gamma + mu)/(1 - rho)."],
    verify_skip=["conservation"])

add("2.4", "ode",
    "As Program 2.3, but transmission is beta*X*Y/N (N = X + Y + Z), so it does not "
    "change as the population declines.",
    ["X", "Y", "Z"],
    {"dX": "nu - beta*X*Y/N - mu*X", "dY": "beta*X*Y/N - (gamma + mu)*Y/(1 - rho)",
     "dZ": "gamma*Y - mu*Z"},
    features=["SIR", "vital_dynamics", "disease_mortality", "frequency_dependent"],
    defaults={"rho": 0.5, "nu": 1 / (70 * 365), "mu": 1 / (70 * 365), "beta": 520 / 365,
              "gamma": 1 / 7},
    nonconserved=["nu", "mu"],
    notes=["Infection-induced deaths are implicit in (gamma + mu)*Y/(1 - rho); the "
           "equivalent explicit rate is rho*(gamma + mu)/(1 - rho)."],
    verify_skip=["conservation"])

add("2.5", "ode",
    "No immunity: recovered individuals return straight to S. No births or deaths.",
    ["S", "I"],
    {"dS": "gamma*I - beta*I*S", "dI": "beta*S*I - gamma*I"},
    features=["SIS"], defaults={"beta": 1.4247, "gamma": 0.14286})

add("2.6", "ode",
    "SIR with a latent (exposed, not yet infectious) class E, with births and deaths.",
    ["S", "E", "I", "R"],
    {"dS": "mu - (beta*I + mu)*S", "dE": "beta*S*I - (mu + sigma)*E",
     "dI": "sigma*E - (mu + gamma)*I", "dR": "gamma*I - mu*R"},
    features=["SEIR", "latent_period", "vital_dynamics"],
    defaults={"mu": 1 / (70 * 365), "beta": 520 / 365, "sigma": 1 / 14, "gamma": 1 / 7})

add("2.7", "ode",
    "A proportion q of recovering acute infections become chronic carriers C, who transmit "
    "at a reduced relative rate epsilon and recover at rate Gamma.",
    ["S", "I", "C", "R"],
    {"dS": "mu - (beta*I + epsilon*beta*C)*S - mu*S",
     "dI": "(beta*I + epsilon*beta*C)*S - gamma*I - mu*I",
     "dC": "gamma*q*I - Gamma*C - mu*C",
     "dR": "gamma*(1 - q)*I + Gamma*C - mu*R"},
    features=["SIR", "carrier", "vital_dynamics"],
    defaults={"beta": 0.2, "epsilon": 0.1, "gamma": 0.01, "Gamma": 0.001,
              "mu": 1 / (50 * 365), "q": 0.4})

# ---------------------------------------------------------------- Chapter 3
add("3.1", "ode",
    "SIS with a high-risk (H) and low-risk (L) group and a 2x2 matrix of transmission rates. "
    "Variables are proportions of the total population.",
    ["S_H", "I_H", "S_L", "I_L"],
    {"dS_H": "-(beta_HH*S_H*I_H + beta_HL*S_H*I_L) + gamma*I_H",
     "dI_H": "beta_HH*S_H*I_H + beta_HL*S_H*I_L - gamma*I_H",
     "dS_L": "-(beta_LH*S_L*I_H + beta_LL*S_L*I_L) + gamma*I_L",
     "dI_L": "beta_LH*S_L*I_H + beta_LL*S_L*I_L - gamma*I_L"},
    features=["SIS", "risk_groups"],
    defaults={"beta_HH": 10, "beta_HL": 0.1, "beta_LH": 0.1, "beta_LL": 1, "gamma": 1,
              "n_H": 0.2},
    notes=["The page gives only dI_H and dI_L (S_H = n_H - I_H, S_L = 1 - n_H - I_L); "
           "dS_H and dS_L are written out here."])

M = 5
c32, o32 = [], {}
for i in range(1, M + 1):
    c32 += [f"S_{i}", f"I_{i}"]
for i in range(1, M + 1):
    inf = " + ".join(f"beta_{i}{j}*S_{i}*I_{j}" for j in range(1, M + 1))
    o32[f"dS_{i}"] = f"-({inf}) + gamma_{i}*I_{i}"
    o32[f"dI_{i}"] = f"{inf} - gamma_{i}*I_{i}"
add("3.2", "ode",
    "SIS with m risk groups and an m x m transmission matrix (instantiated with the code's "
    "m = 5).", c32, o32,
    features=["SIS", "risk_groups"],
    defaults={"m": 5, "n": [0.06, 0.31, 0.52, 0.08, 0.03], "gamma": 0.2},
    notes=["The page gives only dI_i (S_i = n_i - I_i); dS_i is written out here."])

add("3.3", "ode",
    "Two age classes, children (C) and adults (A). Children are born at rate nu, mature at "
    "rate l_C, and the two classes mix through a 2x2 transmission matrix.",
    ["S_C", "I_C", "R_C", "S_A", "I_A", "R_A"],
    {"dS_C": "nu - S_C*(beta_CC*I_C + beta_CA*I_A) - mu_C*S_C - l_C*S_C",
     "dI_C": "S_C*(beta_CC*I_C + beta_CA*I_A) - gamma*I_C - mu_C*I_C - l_C*I_C",
     "dR_C": "gamma*I_C - mu_C*R_C - l_C*R_C",
     "dS_A": "l_C*S_C - S_A*(beta_AC*I_C + beta_AA*I_A) - mu_A*S_A",
     "dI_A": "l_C*I_C + S_A*(beta_AC*I_C + beta_AA*I_A) - gamma*I_A - mu_A*I_A",
     "dR_A": "l_C*R_C + gamma*I_A - mu_A*R_A"},
    features=["SIR", "age_structure", "vital_dynamics"],
    defaults={"l_C": 0.066667, "mu_C": 0.0, "mu_A": 0.0166667, "beta_CC": 100,
              "beta_AC": 10, "beta_CA": 10, "beta_AA": 20, "gamma": 10,
              "nu": "(l_C + mu_A)*n_C", "n_C": "mu_A/(l_C + mu_A)"},
    nonconserved=["nu", "mu_C", "mu_A"],
    notes=["The page gives no equations for R_C and R_A; they are written out here (moving "
           "with the children like S and I).",
           "The code's dI_A omits the l_C*I_C maturation inflow that the page's equation "
           "has; the page is followed."])

AG = 4
c34, o34 = [], {}
for comp in "SEIR":
    c34 += [f"{comp}_{i}" for i in range(1, AG + 1)]
for i in range(1, AG + 1):
    inf = f"{total([f'beta_{i}{j}*I_{j}' for j in range(1, AG + 1)])}*S_{i}"
    o34[f"dS_{i}"] = f"nu_{i}*n_4 - {inf} - mu_{i}*S_{i}"
    o34[f"dE_{i}"] = f"{inf} - sigma*E_{i} - mu_{i}*E_{i}"
    o34[f"dI_{i}"] = f"sigma*E_{i} - gamma*I_{i} - mu_{i}*I_{i}"
    o34[f"dR_{i}"] = f"gamma*I_{i} - mu_{i}*R_{i}"
add("3.4", "ode+events",
    "Age-structured SEIR with groups 0-6, 6-10, 10-20 and 20+ years. Infection, births and "
    "deaths are continuous; aging happens once a year as a discrete step.",
    c34, o34,
    extra={"n_4": "proportion of the population in age group 4 (adults), 55/75" + FROM_CODE},
    features=["SEIR", "age_structure", "vital_dynamics", "latent_period"],
    events=[{"when": "every 365 days",
             "action": "for each Q in S, E, I, R: Q_1 = Q_1 - Q_1/6; "
                       "Q_2 = Q_2 + Q_1/6 - Q_2/4; Q_3 = Q_3 + Q_2/4 - Q_3/10; "
                       "Q_4 = Q_4 + Q_3/10"}],
    defaults={"sigma": 1 / 8, "gamma": 1 / 5, "nu": [1 / (55 * 365), 0, 0, 0],
              "mu": [0, 0, 0, 1 / (55 * 365)], "n": [6 / 75, 4 / 75, 10 / 75, 55 / 75]},
    nonconserved=[f"nu_{i}" for i in range(1, AG + 1)] + [f"mu_{i}" for i in range(1, AG + 1)],
    notes=["As on the page, every group has a birth rate nu_i and a death rate mu_i; the "
           "code sets nu = (1/(55*365), 0, 0, 0) and mu = (0, 0, 0, 1/(55*365))."])

NS, ME = 13, 8
c35 = ["S"] + [f"I_{k}" for k in range(1, NS + 1)] + ["R"]
itot = total([f"I_{k}" for k in range(ME + 1, NS + 1)])
o35 = {"dS": f"nu - beta*S*{itot} - mu*S",
       "dI_1": f"beta*S*{itot} - gamma*n*I_1 - mu*I_1"}
for k in range(2, NS + 1):
    o35[f"dI_{k}"] = f"gamma*n*I_{k - 1} - gamma*n*I_{k} - mu*I_{k}"
o35["dR"] = f"gamma*n*I_{NS} - mu*R"
add("3.5", "ode",
    "The infected period is split into n sequential stages I_1..I_n, each left at rate "
    "gamma*n; the first m stages are exposed (not infectious), stages m+1..n infectious. "
    "Instantiated with the code's n = 13, m = 8.", c35, o35, params=["n"],
    extra={"nu": "birth rate (not a separate row in the website's parameter table; its "
                 "row for mu says: we assume that nu = mu)"},
    features=["SEIR", "latent_period", "vital_dynamics", "staged_periods"],
    role_override={f"I_{k}": "exposed" for k in range(1, ME + 1)},
    defaults={"n": NS, "m": ME, "gamma": 1 / 13, "beta": 17 / 5, "mu": 1 / (55 * 365),
              "nu": 1 / (55 * 365)},
    nonconserved=["nu", "mu"],
    notes=[R_NOTE.format(r="R", rest="1 - S - sum of I_i"),
           "The code writes the births as mu (the page: nu = mu)."])

# ---------------------------------------------------------------- Chapter 4
I1 = "(N_IS + a_1*N_IR)"
I2 = "(N_SI + a_2*N_RI)"
add("4.1", "ode",
    "Two strains. N_AB is the proportion with status A for strain 1 and B for strain 2 "
    "(S, I or R). Recovery from one strain changes susceptibility (alpha_i) to, and "
    "transmission (a_i) of, the other. I_1 = N_IS + a_1*N_IR, I_2 = N_SI + a_2*N_RI.",
    ["N_SS", "N_IS", "N_RS", "N_SI", "N_RI", "N_SR", "N_IR", "N_RR"],
    {"dN_SS": f"nu - beta_1*N_SS*{I1} - beta_2*N_SS*{I2} - mu*N_SS",
     "dN_IS": f"beta_1*N_SS*{I1} - gamma_1*N_IS - mu*N_IS",
     "dN_RS": f"gamma_1*N_IS - alpha_2*beta_2*N_RS*{I2} - mu*N_RS",
     "dN_SI": f"beta_2*N_SS*{I2} - gamma_2*N_SI - mu*N_SI",
     "dN_RI": f"alpha_2*beta_2*N_RS*{I2} - gamma_2*N_RI - mu*N_RI",
     "dN_SR": f"gamma_2*N_SI - alpha_1*beta_1*N_SR*{I1} - mu*N_SR",
     "dN_IR": f"alpha_1*beta_1*N_SR*{I1} - gamma_1*N_IR - mu*N_IR",
     "dN_RR": "gamma_1*N_IR + gamma_2*N_RI - mu*N_RR"},
    features=["SIR", "multi_strain", "partial_immunity", "vital_dynamics"],
    defaults={"beta": [260 / 365, 520 / 365], "gamma": [1 / 7, 1 / 7], "mu": 1 / (70 * 365),
              "nu": 1 / (70 * 365), "alpha": [0.5, 0.4], "a": [0.4, 0.5]},
    nonconserved=["nu", "mu"],
    notes=["The page's dN_SR reads gamma_1*N_IS - alpha_1*beta_1*N_SR*I_1 - mu*N_RS: N_IS "
           "recovers into N_RS (already counted there) and the death term names the wrong "
           "class. The flow out of N_SI (gamma_2*N_SI) and mu*N_SR are used, as in the code "
           "(which writes gamma[0]*N_SI; equal with the default gamma_1 = gamma_2)."])

NSTR = 4
c42 = ([f"S_{i}" for i in range(1, NSTR + 1)] + [f"P_{i}" for i in range(1, NSTR + 1)]
       + [f"R_{i}" for i in range(1, NSTR + 1)] + [f"lam_{i}" for i in range(1, NSTR + 1)])
o42 = {}
for i in range(1, NSTR + 1):
    lft, rgt = (i - 2) % NSTR + 1, i % NSTR + 1
    o42[f"dS_{i}"] = f"mu - S_{i}*(lam_{lft} + lam_{i} + lam_{rgt}) - mu*S_{i}"
    o42[f"dP_{i}"] = f"S_{i}*(lam_{lft} + lam_{rgt}) - P_{i}*lam_{i} - mu*P_{i}"
    o42[f"dR_{i}"] = f"(S_{i} + P_{i})*lam_{i} - mu*R_{i}"
    o42[f"dlam_{i}"] = f"beta*(S_{i} + a*P_{i})*lam_{i} - gamma*lam_{i} - mu*lam_{i}"
add("4.2", "ode",
    "n strains on a circle; c_ij = 1 if i = j or i and j are neighbours. Infection with a "
    "strain gives partial immunity (reduced transmission a) to its neighbours. Status-based: "
    "S_i is susceptible to strain i, P_i partially immune, R_i immune, lam_i the force of "
    "infection of strain i. Instantiated with the code's n = 4.", c42, o42,
    features=["multi_strain", "partial_immunity", "vital_dynamics"],
    defaults={"n": NSTR, "beta": 40, "gamma": 9.98, "mu": 0.02, "a": 0.4},
    notes=["The code does not integrate R_i (it is not needed for the dynamics); the page's "
           "dR_i is included here.",
           "lam_i (force of infection) is a state variable, not a population class, and "
           "S_i/P_i/R_i overlap across strains, so flows are not conserved."],
    verify_skip=["conservation"])

o43 = {
    "dS": "nu*N - (lam_1 + lam_2)*S - mu*S",
    "dE_1": "lam_1*S - phi_2*lam_2*E_1 - (sigma_1 + mu)*E_1",
    "dE_2": "lam_2*S - phi_1*lam_1*E_2 - (sigma_2 + mu)*E_2",
    "dI_1": "sigma_1*E_1 - phi_2*lam_2*I_1 - (gamma_1 + mu)*I_1",
    "dI_2": "sigma_2*E_2 - phi_1*lam_1*I_2 - (gamma_2 + mu)*I_2",
    "dC_1": "gamma_1*I_1 - xi_2*phi_2*lam_2*C_1 - (delta_1 + mu)*C_1",
    "dC_2": "gamma_2*I_2 - xi_1*phi_1*lam_1*C_2 - (delta_2 + mu)*C_2",
    "dR_1": "(1 - rho_1)*delta_1*C_1 - alpha_2*lam_2*R_1 - mu*R_1",
    "dR_2": "(1 - rho_2)*delta_2*C_2 - alpha_1*lam_1*R_2 - mu*R_2",
    "dR_12": "(1 - rho_1)*(1 - rho_2)*(lam_2*(phi_2*E_1 + phi_2*I_1 + xi_2*phi_2*C_1) "
             "+ lam_1*(phi_1*E_2 + phi_1*I_2 + xi_1*phi_1*C_2)) "
             "+ (1 - psi_2*rho_2)*alpha_2*lam_2*R_1 + (1 - psi_1*rho_1)*alpha_1*lam_1*R_2 "
             "- mu*R_12",
    "depsilon_1": "lam_1*S + phi_1*lam_1*E_2 + phi_1*lam_1*I_2 + xi_1*phi_1*lam_1*C_2 "
                  "+ alpha_1*lam_1*R_2 - (sigma_1 + mu)*epsilon_1",
    "depsilon_2": "lam_2*S + phi_2*lam_2*E_1 + phi_2*lam_2*I_1 + xi_2*phi_2*lam_2*C_1 "
                  "+ alpha_2*lam_2*R_1 - (sigma_2 + mu)*epsilon_2",
    "dlam_1": "beta_1*sigma_1*epsilon_1 - (gamma_1 + mu)*lam_1",
    "dlam_2": "beta_2*sigma_2*epsilon_2 - (gamma_2 + mu)*lam_2",
}
c43 = [k[1:] for k in o43]
add("4.3", "ode",
    "Two-strain SEIR-type model with a convalescent class C_i, co-infection (phi_i), "
    "temporary (xi_i) and permanent (alpha_i) immuno-suppression/cross-immunity, and "
    "infection-induced mortality (rho_i, psi_i). epsilon_i is everyone exposed to strain i "
    "whatever their history, lam_i the force of infection of strain i (book section 4.1.5).",
    c43, o43, params=["N"],
    features=["SEIR", "multi_strain", "partial_immunity", "disease_mortality",
              "vital_dynamics"],
    role_override={"C_1": "convalescent", "C_2": "convalescent", "R_12": "recovered",
                   "epsilon_1": "status", "epsilon_2": "status"},
    nonconserved=["nu", "mu"],
    notes=["The website publishes no code for this program; the equations are transcribed "
           "from the page's equation image, so there are no default values.",
           "In dR_12 the page prints (lam_2*phi_2*E_1 + phi_2*I_1 + xi_2*phi_2*C_1 + "
           "lam_1*phi_1*E_2 + phi_1*I_2 + xi_1*phi_1*C_2): lam_2 (lam_1) multiplies all "
           "three strain-1 (strain-2) terms, matching the co-infection losses of E, I and C "
           "in their own equations, so the parentheses are restored here.",
           "epsilon_i and lam_i are not population classes, so flows are not conserved."],
    verify_skip=["conservation"], code=None)

add("4.4", "ode",
    "Host-vector model in numbers with density-dependent biting. Humans (H) are infected "
    "only by mosquitoes (M) and vice versa; humans recover, mosquitoes do not.",
    ["X_H", "Y_H", "Z_H", "X_M", "Y_M"],
    {"dX_H": "nu_H - r*T_HM*Y_M*X_H - mu_H*X_H",
     "dY_H": "r*T_HM*Y_M*X_H - mu_H*Y_H - gamma_H*Y_H",
     "dZ_H": "gamma_H*Y_H - mu_H*Z_H",
     "dX_M": "nu_M - r*T_MH*Y_H*X_M - mu_M*X_M",
     "dY_M": "r*T_MH*Y_H*X_M - mu_M*Y_M"},
    features=["vector", "multi_host", "vital_dynamics", "density_dependent"],
    defaults={"r": 0.5e-3, "T_HM": 0.5, "T_MH": 0.8, "gamma_H": 0.033, "mu_H": 5.5e-5,
              "mu_M": 0.143, "nu_H": 5.5e-2, "nu_M": 1.443e3},
    nonconserved=["nu_H", "nu_M", "mu_H", "mu_M"],
    notes=[R_NOTE.format(r="Z_H", rest="N_H - X_H - Y_H")])

# ---------------------------------------------------------------- Chapter 5
B51 = "beta_0*(1 + beta_1*sin(omega*t))"
add("5.1", "ode",
    "SIR with births/deaths and seasonal transmission beta(t) = beta_0*(1 + "
    "beta_1*sin(omega*t)).", ["S", "I", "R"],
    {"dS": f"mu - {B51}*S*I - mu*S", "dI": f"{B51}*S*I - gamma*I - mu*I",
     "dR": "gamma*I - mu*R"},
    features=["SIR", "vital_dynamics", "seasonal_forcing"],
    defaults={"beta_0": 17 / 13, "beta_1": 0.1, "gamma": 1 / 13, "mu": 1 / (50 * 365),
              "omega": "2*pi/365"},
    notes=[R_NOTE.format(r="R", rest="1 - S - I")])

B52 = "beta_0*(1 + b_1*Term)"
add("5.2", "ode",
    "SIR with births/deaths and term-time forcing beta(t) = beta_0*(1 + b_1*Term(t)), "
    "Term = +1 in school terms and -1 in holidays.", ["S", "I", "R"],
    {"dS": f"mu - {B52}*S*I - mu*S", "dI": f"{B52}*S*I - gamma*I - mu*I",
     "dR": "gamma*I - mu*R"},
    extra={"Term": "Term(t) = +1 during school terms (days 7-100, 116-200, 252-300 and "
                   "308-356 of each year) and -1 during holidays" + FROM_CODE},
    features=["SIR", "vital_dynamics", "term_time_forcing"],
    defaults={"beta_0": 17 / 13, "b_1": 0.25, "gamma": 1 / 13, "mu": 1 / (50 * 365)},
    notes=[R_NOTE.format(r="R", rest="1 - S - I"),
           "The code integrates holidays and terms separately with beta = beta0 -/+ beta1 "
           "(beta0 rescaled so the yearly mean is Beta0); the page's beta_0*(1 + b_1*Term) "
           "is followed here."])

add("5.3", "ode",
    "SIR whose birth rate varies seasonally: alpha(t) = alpha_0*(1 + alpha_1*sin(omega*t)), "
    "with death rate mu = alpha_0.", ["S", "I", "R"],
    {"dS": "alpha_0*(1 + alpha_1*sin(omega*t)) - beta*S*I - mu*S",
     "dI": "beta*S*I - gamma*I - mu*I", "dR": "gamma*I - mu*R"},
    extra={"beta": "transmission rate" + FROM_CODE},
    features=["SIR", "vital_dynamics", "seasonal_births"],
    defaults={"beta": 17 / 13, "gamma": 1 / 13, "alpha_0": 1 / (50 * 365), "alpha_1": 0.25,
              "mu": 1 / (50 * 365), "omega": "2*pi/365"},
    nonconserved=["alpha_0", "mu"],
    notes=[R_NOTE.format(r="R", rest="1 - S - I")])

A54, B54 = "alpha_0*(1 + alpha_1*sin(omega*t))", "beta_0*(1 + beta_1*sin(omega*t))"
add("5.4", "ode",
    "Rabbit population in numbers (X, Y and total N) with seasonal births alpha(t) and "
    "transmission beta(t), density-dependent deaths N/K (carrying capacity K), "
    "infection-induced mortality m and density-dependent transmission.", ["X", "Y", "N"],
    {"dX": f"{A54}*N - {B54}*X*Y - (mu + N/K)*X",
     "dY": f"{B54}*X*Y - (gamma + m + mu + N/K)*Y",
     "dN": f"({A54} - mu - N/K)*N - m*Y"},
    features=["SIR", "vital_dynamics", "disease_mortality", "density_dependent",
              "seasonal_forcing", "seasonal_births", "carrying_capacity"],
    role_override={"N": "total"},
    defaults={"beta_0": 0.936, "beta_1": 0.1, "gamma": 0.025, "alpha_0": 0.02,
              "alpha_1": 0.1, "mu": 0.01, "m": 0.475, "K": 1e4, "omega": "2*pi/365"},
    nonconserved=["alpha_0", "mu", "m", "K"],
    notes=["The page's dN includes a -gamma*N term; recovery does not change the population "
           "size and the code has no such term, so it is left out.",
           "N is the total population (a state variable), so the ODEs do not sum to zero "
           "flow; recovered Z = N - X - Y."],
    verify_skip=["conservation"])

# ---------------------------------------------------------------- Chapter 6
SIR_N_ODE = {"dX": "mu*N - beta*X*Y/N - mu*X", "dY": "beta*X*Y/N - gamma*Y - mu*Y",
             "dZ": "gamma*Y - mu*Z"}


def sir_events(birth="mu*N"):
    return [{"event": "infection", "rate": "beta*X*Y/N", "change": {"X": -1, "Y": 1}},
            {"event": "recovery", "rate": "gamma*Y", "change": {"Y": -1, "Z": 1}},
            {"event": "birth", "rate": birth, "change": {"X": 1}},
            {"event": "death susceptible", "rate": "mu*X", "change": {"X": -1}},
            {"event": "death infected", "rate": "mu*Y", "change": {"Y": -1}},
            {"event": "death recovered", "rate": "mu*Z", "change": {"Z": -1}}]


STOCH_NOTE = ("`ode` is the mean-field (deterministic) version; the program simulates the "
              "`events` stochastically.")
NOISE_NOTE = ("The page's dY prints beta*X*Y without /N; the page's dX, its event table and "
              "the code use beta*X*Y/N, which is used here.")
add("6.1", "sde",
    "SIR in numbers with noise f*xi added to the transmission term only (time-stepped with "
    "step dt).", ["X", "Y", "Z"],
    {"dX": "mu*N - beta*X*Y/N - mu*X", "dY": "beta*X*Y/N - gamma*Y - mu*Y",
     "dZ": "gamma*Y - mu*Z"},
    features=["SIR", "vital_dynamics", "stochastic", "additive_noise"],
    events=[{"event": "noise", "rate": "f*xi", "change": {"X": -1, "Y": 1},
             "note": "xi drawn each time step, scaled by the step size"}],
    defaults={"beta": 1.0, "f": 10, "gamma": 0.1, "mu": 1 / (50 * 365), "N": 1e6},
    notes=[STOCH_NOTE + " The noise f*xi is in `events`.", NOISE_NOTE,
           R_NOTE.format(r="Z", rest="N - X - Y")])

add("6.2", "sde",
    "SIR in numbers where each process (birth, infection, recovery, deaths) gets its own "
    "noise term scaled by the square root of its rate.", ["X", "Y", "Z"],
    {"dX": "nu*N - beta*X*Y/N - mu*X", "dY": "beta*X*Y/N - gamma*Y - mu*Y",
     "dZ": "gamma*Y - mu*Z"},
    alias={"nu": "νN"},
    features=["SIR", "vital_dynamics", "stochastic", "scaled_noise"],
    events=[{**e, "note": "plus sqrt(rate)*xi_k noise"} for e in sir_events("nu*N")],
    defaults={"beta": 1.0, "gamma": 0.1, "mu": 1 / (50 * 365), "nu": 1 / (50 * 365),
              "N": 1e6},
    nonconserved=["nu", "mu"],
    notes=[STOCH_NOTE, "The code's dX subtracts mu*Y (a typo for mu*X, as on the page)."])

add("6.3", "stochastic_event",
    "Event-driven (Gillespie) SIS with integer counts: infection and recovery only.",
    ["X", "Y"],
    {"dX": "-beta*X*Y/N + gamma*Y", "dY": "beta*X*Y/N - gamma*Y"},
    params=["N"],
    features=["SIS", "stochastic", "gillespie"],
    events=[{"event": "infection", "rate": "beta*X*Y/N", "change": {"X": -1, "Y": 1}},
            {"event": "recovery", "rate": "gamma*Y", "change": {"X": 1, "Y": -1}}],
    defaults={"beta": 0.03, "gamma": 0.01, "N": 100, "Y(0)": 70},
    notes=[STOCH_NOTE, NOISE_NOTE])
add("6.4", "stochastic_event",
    "Event-driven (Gillespie direct method) SIR with births and deaths; six events.",
    ["X", "Y", "Z"], dict(SIR_N_ODE), params=["N"],
    features=["SIR", "vital_dynamics", "stochastic", "gillespie"], events=sir_events(),
    defaults={"beta": 1.0, "gamma": 0.1, "mu": 5e-4, "N": 5000},
    notes=[STOCH_NOTE, NOISE_NOTE])
add("6.5", "stochastic_event",
    "As Program 6.4, but each fixed step tau draws a Poisson number of every event "
    "(Gillespie 2001 tau-leap).", ["X", "Y", "Z"], dict(SIR_N_ODE), params=["N"],
    features=["SIR", "vital_dynamics", "stochastic", "tau_leap"],
    events=[{**e, "note": "Poisson(tau*rate) events per step"} for e in sir_events()],
    defaults={"beta": 1.0, "gamma": 0.1, "mu": 5e-4, "N": 5000, "tau": 1.0},
    notes=[STOCH_NOTE, NOISE_NOTE])
add("6.6", "stochastic_event",
    "Event-driven SIR with infection imported from an external force of infection "
    "(epsilon*X) and from infectious immigrants (delta).", ["X", "Y", "Z"],
    {"dX": "mu*N - beta*X*Y/N - epsilon*X - mu*X",
     "dY": "beta*X*Y/N + epsilon*X + delta - gamma*Y - mu*Y", "dZ": "gamma*Y - mu*Z"},
    params=["N"],
    features=["SIR", "vital_dynamics", "stochastic", "gillespie", "imports"],
    events=sir_events() + [
        {"event": "import via immigration", "rate": "delta", "change": {"Y": 1}},
        {"event": "import via external infection", "rate": "epsilon*X",
         "change": {"X": -1, "Y": 1}}],
    defaults={"beta": 1.0, "gamma": 0.1, "mu": 5e-4, "N": 5000, "delta": 0.01,
              "epsilon": "delta*10/N"},
    nonconserved=["mu", "delta"],
    notes=[STOCH_NOTE, NOISE_NOTE])

# ---------------------------------------------------------------- Chapter 7
NP = 3
c71 = [f"{c}_{i}" for c in "XYZ" for i in range(1, NP + 1)]
o71 = {}
for i in range(1, NP + 1):
    others = [j for j in range(1, NP + 1) if j != i]

    def mig(c, i=i, others=others):
        return ("".join(f" + m_{i}{j}*{c}_{j}" for j in others)
                + "".join(f" - m_{j}{i}*{c}_{i}" for j in others))
    o71[f"dX_{i}"] = f"nu_{i} - beta_{i}*X_{i}*Y_{i} - mu_{i}*X_{i}" + mig("X")
    o71[f"dY_{i}"] = f"beta_{i}*X_{i}*Y_{i} - gamma_{i}*Y_{i} - mu_{i}*Y_{i}" + mig("Y")
    o71[f"dZ_{i}"] = f"gamma_{i}*Y_{i} - mu_{i}*Z_{i}" + mig("Z")
add("7.1", "ode",
    "Patches coupled by random migration of animals (m_ij: to i from j); "
    "density-dependent transmission within each patch. Instantiated with 3 patches (code "
    "default 5).", c71, o71,
    features=["SIR", "metapopulation", "migration", "vital_dynamics", "density_dependent"],
    defaults={"n": 5, "beta": 1.0, "gamma": 0.1, "nu": 1e-4, "mu": 1e-4, "m": 0.001},
    nonconserved=[f"nu_{i}" for i in range(1, NP + 1)] + [f"mu_{i}" for i in range(1, NP + 1)],
    notes=[R_NOTE.format(r="Z_i", rest="N_i - X_i - Y_i") + " Z_i migrates like X_i and "
           "Y_i."])

c72 = [f"{c}_{i}{j}" for c in "XYN" for i in range(1, NP + 1) for j in range(1, NP + 1)]
o72 = {}
for i in range(1, NP + 1):
    yloc = total([f"Y_{i}{k}" for k in range(1, NP + 1)])
    nloc = total([f"N_{i}{k}" for k in range(1, NP + 1)])
    for j in range(1, NP + 1):
        foi = f"beta_{i}*X_{i}{j}*{yloc}/{nloc}"
        for c in "XYN":
            if i == j:
                mv = ("".join(f" - l_{k}{i}*{c}_{i}{i}" for k in range(1, NP + 1) if k != i)
                      + "".join(f" + r_{k}{i}*{c}_{k}{i}" for k in range(1, NP + 1)
                                if k != i))
            else:
                mv = f" + l_{i}{j}*{c}_{j}{j} - r_{i}{j}*{c}_{i}{j}"
            base = {"X": f"nu_{i}{j} - {foi}", "Y": f"{foi} - gamma_{i}*Y_{i}{j}",
                    "N": f"nu_{i}{j}"}[c]
            o72[f"d{c}_{i}{j}"] = base + mv + f" - mu_{i}{j}*{c}_{i}{j}"
add("7.2", "ode",
    "Commuter model: X_ij, Y_ij, N_ij are hosts currently in location i whose home is j. "
    "People commute out at rate l and return at rate r; infection happens where they are, "
    "with frequency dependence on everyone in location i. Instantiated with 3 locations "
    "(code default 5).", c72, o72,
    features=["SIR", "metapopulation", "commuting", "vital_dynamics"],
    role_override={c: "total" for c in c72 if c.startswith("N_")},
    defaults={"n": 5, "beta": 1.0, "gamma": 0.3, "r": 2.0, "l": "see code", "nu": 0,
              "mu": 0},
    nonconserved=[f"{p}_{i}{j}" for p in ("nu", "mu") for i in range(1, NP + 1)
                  for j in range(1, NP + 1)],
    notes=["The page's equations write the recovery rate as gamma; its parameter table and "
           "the code give one gamma_i per location, which is used here.",
           "The code has no births or deaths (nu = mu = 0).",
           "N_ij is the number of hosts (a state variable), so the ODEs do not sum to zero "
           "flow; recovered Z_ij = N_ij - X_ij - Y_ij."],
    verify_skip=["conservation"])

L = 3
c73 = [f"{c}_{i}{j}" for c in "XYZ" for i in range(1, L + 1) for j in range(1, L + 1)]
o73 = {}
for i in range(1, L + 1):
    for j in range(1, L + 1):
        nbrs = [(i + di, j + dj) for di, dj in ((-1, 0), (1, 0), (0, -1), (0, 1))
                if 1 <= i + di <= L and 1 <= j + dj <= L]
        k = len(nbrs)
        own = f"(1 - {k}*rho)"
        num = f"({own}*Y_{i}{j} + rho*{total([f'Y_{a}{b}' for a, b in nbrs])})"
        den = f"({own}*N_{i}{j} + rho*{total([f'N_{a}{b}' for a, b in nbrs])})"
        foi = f"beta*X_{i}{j}*{num}/{den}"
        o73[f"dX_{i}{j}"] = f"nu - {foi} - mu*X_{i}{j}"
        o73[f"dY_{i}{j}"] = f"{foi} - gamma*Y_{i}{j} - mu*Y_{i}{j}"
        o73[f"dZ_{i}{j}"] = f"gamma*Y_{i}{j} - mu*Z_{i}{j}"
add("7.3", "ode",
    "n x n lattice of SIR subpopulations; each interacts with its nearest neighbours at "
    "rate rho (rho_ij = rho for neighbours, 0 otherwise). N_ij = X_ij + Y_ij + Z_ij. "
    "Instantiated as a 3 x 3 lattice (code default 25 x 25).", c73, o73,
    features=["SIR", "metapopulation", "lattice", "vital_dynamics"],
    defaults={"n": 25, "beta": 1.0, "gamma": 0.1, "mu": 1e-4, "nu": "mu*N", "rho": 0.1},
    nonconserved=["nu", "mu"],
    notes=[R_NOTE.format(r="Z_ij", rest="N_ij - X_ij - Y_ij"),
           "As on the page, the sums over j run over a cell's actual neighbours (2 at a "
           "corner, 3 on an edge, 4 inside) and the denominator is the weighted population "
           "(1 - sum_j rho_ij)*N_i + sum_j rho_ij*N_j. The code instead uses (1 - 4*rho) "
           "everywhere and divides by the cell's own N_ij."])

add("7.4", "cellular_automaton",
    "SIRS-type infection on an N x N lattice where each site is empty (recovered), a tree "
    "(susceptible) or burning (infectious). Fire spreads to neighbouring trees; lightning "
    "imports infection.", ["empty", "tree", "burning"],
    params=["tau", "gamma", "nu", "epsilon", "N"],
    features=["SIRS", "lattice", "stochastic", "spatial"],
    notes=["Not an ODE system; no `ode`."])
add("7.5", "individual_based",
    "Spatially explicit individual-based SIR: N hosts placed at random in a square; force "
    "of infection on i sums over infectious j with a power-law kernel (exponent alpha).",
    ["S", "I", "R"], params=["beta", "alpha", "gamma", "N", "Size"],
    features=["SIR", "spatial", "stochastic", "individual_based"],
    notes=["Not an ODE system; no `ode`."], code="m")
add("7.6", "individual_based",
    "Farm-level spatial model of UK foot-and-mouth: farms are exposed (5 days), infectious "
    "(6 days), reported on day 10 and culled on day 12, with ring culling on day 13.",
    ["susceptible", "exposed", "infectious", "reported", "culled"],
    params=["s_l", "t_l", "Ring", "N", "Size"],
    features=["SEIR", "spatial", "stochastic", "individual_based", "culling"],
    notes=["Not an ODE system; no `ode`."], code="m")
add("7.7", "network",
    "Individual-based SIS on a contact network (random, lattice, small-world or spatial).",
    ["S", "I"], params=["tau", "gamma", "n", "N", "Type"],
    features=["SIS", "network", "stochastic", "individual_based"],
    notes=["Not an ODE system; no `ode`."], code="m")
add("7.8", "ode",
    "Pair-approximation ODE for SIS on a random network with n contacts each: tracks "
    "susceptibles [X] and susceptible-infected pairs [XY]; [Y] = N - [X]. Triples are "
    "closed with [ABC] = (n - 1)/n*[AB][BC]/[B].", ["X", "XY"],
    {"dX": "gamma*(N - X) - tau*XY",
     "dXY": "tau*(n - 1)*(n*X - XY)*XY/(n*X) + gamma*(n*N - n*X - XY) - tau*XY "
            "- tau*(n - 1)*XY**2/(n*X) - gamma*XY"},
    params=["N"],
    features=["SIS", "network", "pair_approximation"],
    defaults={"n": 4, "tau": 0.1, "gamma": 0.05, "N": 10000, "Y(0)": 1},
    notes=["XY counts pairs, not individuals, so flows are not conserved."],
    verify_skip=["conservation"])

# ---------------------------------------------------------------- Chapter 8
add("8.1", "ode",
    "A proportion p of newborns is vaccinated into R. p = 0 until t_V.", ["S", "I", "R"],
    {"dS": "nu*(1 - p) - beta*S*I - mu*S", "dI": "beta*S*I - (gamma + mu)*I",
     "dR": "gamma*I + nu*p - mu*R"},
    features=["SIR", "vital_dynamics", "vaccination", "newborn_vaccination"],
    defaults={"beta": 17 / 13, "gamma": 1 / 13, "mu": 1 / (70 * 365),
              "nu": 1 / (70 * 365), "p": 0.95, "t_V": 100 * 365},
    nonconserved=["nu", "mu"],
    notes=["The code writes the births as mu (the page: nu = mu)."])
add("8.2", "ode",
    "Random vaccination of susceptibles at rate v (0 until t_V).", ["S", "I", "R"],
    {"dS": "mu - (beta*I + mu + v)*S", "dI": "beta*S*I - (gamma + mu)*I",
     "dR": "gamma*I + v*S - mu*R"},
    features=["SIR", "vital_dynamics", "vaccination", "random_vaccination"],
    defaults={"beta": 520 / 365, "gamma": 1 / 7, "mu": 1 / (10 * 365), "v": 0.002,
              "t_V": 5 * 365},
    notes=["The page's equations write the births as mu (its table: nu = mu)."])
add("8.3", "ode+events",
    "SIR with births/deaths; from t_V, a proportion p_V of susceptibles is vaccinated every "
    "T days (the page's - p_V*sum_n S(nT-)*delta(t - nT) term is given as `events`).",
    ["S", "I", "R"],
    {"dS": "mu - beta*S*I - mu*S", "dI": "beta*S*I - gamma*I - mu*I",
     "dR": "gamma*I - mu*R"},
    features=["SIR", "vital_dynamics", "vaccination", "pulse_vaccination"],
    events=[{"when": "every T days from t_V", "action": "R += p_V*S; S -= p_V*S"}],
    defaults={"beta": 520 / 365, "gamma": 1 / 7, "mu": 1 / (70 * 365), "p_V": 0.1,
              "T": 2 * 365, "t_V": 30 * 365},
    notes=[R_NOTE.format(r="R", rest="1 - S - I")
           + " Vaccinated susceptibles move to R."])
o84 = {}
for g, h in (("H", "L"), ("L", "H")):
    inf = f"(beta_{g}H*I_H + beta_{g}L*I_L)*S_{g}"
    o84[f"dS_{g}"] = f"mu_{g}*(1 - p_{g}) - {inf} - mu*S_{g}"
    o84[f"dI_{g}"] = f"{inf} - gamma*I_{g} - mu*I_{g}"
    o84[f"dR_{g}"] = f"mu_{g}*p_{g} + gamma*I_{g} - mu*R_{g}"
add("8.4", "ode",
    "Two risk groups (H, L) with a 2x2 transmission matrix; a proportion p_X of each "
    "group's newborns is vaccinated from t_V. Total death rate mu = mu_H + mu_L.",
    ["S_H", "I_H", "R_H", "S_L", "I_L", "R_L"],
    {k: o84[k] for k in ("dS_H", "dI_H", "dR_H", "dS_L", "dI_L", "dR_L")},
    features=["SIR", "risk_groups", "vital_dynamics", "vaccination", "targeted_vaccination"],
    defaults={"beta_HH": 1, "beta_HL": 0.01, "beta_LH": 0.01, "beta_LL": 0.1,
              "gamma": 0.1, "mu_H": 1e-5, "mu_L": 4e-5, "p_H": 0.4, "p_L": 0.1,
              "t_V": 50 * 365},
    nonconserved=["mu_H", "mu_L", "mu"],
    notes=["The page gives the high-risk equations; the low-risk ones are the same with H "
           "and L swapped.",
           R_NOTE.format(r="R_H, R_L", rest="n_X - S_X - I_X"),
           "The code allows one gamma per group (both 0.1); the page uses a single gamma."])


if __name__ == "__main__":
    assert sorted(WEB) == sorted(e["program"] for e in ENTRIES), "programs missing"
    OUT.mkdir(parents=True, exist_ok=True)
    for old in OUT.glob("*.json"):
        old.unlink()
    for e in ENTRIES:
        (OUT / f"program_{e['program'].replace('.', '_')}.json").write_text(
            json.dumps(e, indent=2, ensure_ascii=False) + "\n")
    print(f"wrote {len(ENTRIES)} programs to {OUT}")
