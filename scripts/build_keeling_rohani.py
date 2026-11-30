"""Build cgidm/templates/keeling_rohani/*.json: every program from Keeling & Rohani (2008),
"Modeling Infectious Diseases in Humans and Animals" (programs 2.1-8.4).

Equations follow the published Python code on the book's website (one file per program,
linked in each entry's `references`). Where an entry deviates from that code (an implicit
recovered class written out, a renamed symbol, a code typo), the deviation is listed in
`notes`.

Symbol conventions (needed by cgidm.verify): K&R names are kept (beta, gamma, sigma, mu, ...)
except that birth rates are written f / b (K&R nu / alpha) and disease-induced death rates
alpha (K&R m), so the flow-balance check can recognise them.

Each entry is described in the ontology's vocabulary (cgidm/ontology.py): `features` (facets,
derived from the tags given below), `roles` (compartment meanings) and, for programs that a
basic template plus modifiers reproduces exactly, `equivalent_to` (checked by
tests/test_catalog.py).

Run:  python3 scripts/build_keeling_rohani.py
"""
from __future__ import annotations

import json
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "cgidm" / "templates" / "keeling_rohani"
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
                  "N": "status", "tree": "susceptible", "burning": "infectious",
                  "empty": "recovered", "susceptible": "susceptible", "exposed": "exposed",
                  "infectious": "infectious", "reported": "infectious", "culled": "removed"}


def roles(compartments):
    return {c: ROLE_BY_PREFIX[c.split("_")[0]] for c in compartments or []}


# Programs that a basic template + modifiers reproduces exactly. `symbols` substitutes into
# the basic template's ODEs to get K&R's notation; `compartments` renames compartments.
KR_SYMBOLS = {"c": "beta", "rho": "1", "nu": "gamma", "N": "1"}
EQUIVALENT = {
    "2.1": {"template": "basic/sir", "modifiers": [], "symbols": KR_SYMBOLS},
    "2.2": {"template": "basic/sir", "modifiers": ["vital"], "symbols": {**KR_SYMBOLS,
                                                                         "f": "mu"}},
    "2.3": {"template": "basic/sir", "modifiers": ["density", "vital", "mortality"],
            "symbols": {**KR_SYMBOLS, "alpha": "rho*(gamma + mu)/(1 - rho)"},
            "compartments": {"S": "X", "I": "Y", "R": "Z"}},
    "2.4": {"template": "basic/sir", "modifiers": ["vital", "mortality"],
            "symbols": {"c": "beta", "rho": "1", "nu": "gamma", "f": "f/N",
                        "alpha": "rho*(gamma + mu)/(1 - rho)"},
            "compartments": {"S": "X", "I": "Y", "R": "Z"}},
    "2.5": {"template": "basic/sis", "modifiers": [], "symbols": KR_SYMBOLS},
    "2.6": {"template": "basic/seir", "modifiers": ["vital"], "symbols": {**KR_SYMBOLS,
                                                                          "f": "mu"}},
    "2.7": {"template": "basic/sicr", "modifiers": ["vital"],
            "symbols": {**KR_SYMBOLS, "f": "mu", "nu_c": "Gamma"}},
}


def add(prog, title, kind, description, compartments=None, parameters=None, ode=None, *,
        features=(), requirements=(), defaults=None, events=None, notes=(),
        verify_skip=(), code="py"):
    ch = int(prog.split(".")[0])
    pid = prog.replace(".", "_")
    page = f"{SITE}/chapter{ch}/program_{pid}/"
    refs = [{"citation": f"{BOOK} Program {prog}: {title}.", "link": page}]
    if code:
        fname = "program_5_1.py" if prog == "5.1" else f"Program_{pid}.{code}"
        lang = {"py": "Python", "m": "MATLAB"}[code]
        refs.append({"citation": f"Program {prog} {lang} code (book website).",
                     "link": page + fname})
    ENTRIES.append({
        "name": f"KR_{pid}", "program": prog, "title": title,
        "chapter": f"{ch}. {CHAPTERS[ch]}", "kind": kind, "description": description,
        "tags": list(features), "features": facets(features, kind),
        "roles": roles(compartments), "accepts_modifiers": [],
        **({"equivalent_to": EQUIVALENT[prog]} if prog in EQUIVALENT else {}),
        "constraints": list(requirements), "references": refs,
        "compartments": compartments, "parameters": parameters, "ode": ode,
        **({"events": events} if events else {}),
        "defaults": defaults or {}, "notes": list(notes), "verify_skip": list(verify_skip),
    })


def total(terms):
    return "(" + " + ".join(terms) + ")"


# ---------------------------------------------------------------- Chapter 2
SIR_P = {"beta": "transmission rate", "gamma": "recovery rate (1/gamma = infectious period)"}
add("2.1", "Simple SIR model", "ode",
    "Closed population SIR with frequency-dependent transmission (proportions).",
    ["S", "I", "R"], dict(SIR_P),
    {"dS": "-beta*S*I", "dI": "beta*S*I - gamma*I", "dR": "gamma*I"},
    features=["SIR"], requirements=["S(0) + I(0) <= 1"],
    defaults={"beta": 1.4247, "gamma": 0.14286})

add("2.2", "SIR model with births and deaths", "ode",
    "SIR with births equal to deaths (rate mu), so the population size is constant.",
    ["S", "I", "R"], {**SIR_P, "mu": "per-capita death rate (= population birth rate)"},
    {"dS": "mu - beta*S*I - mu*S", "dI": "beta*S*I - gamma*I - mu*I", "dR": "gamma*I - mu*R"},
    features=["SIR", "vital_dynamics"], requirements=["S(0) + I(0) <= 1"],
    defaults={"mu": 1 / (70 * 365), "beta": 520 / 365, "gamma": 1 / 7})

MORT_P = {**SIR_P, "mu": "natural per-capita death rate",
          "f": "population birth rate (K&R nu)",
          "rho": "probability an infected individual dies of the infection before recovering "
                 "or dying naturally (0 <= rho < 1)"}
MORT_NOTE = ["Infection-induced deaths are implicit in (gamma + mu)*Y/(1 - rho); the "
             "equivalent explicit rate is alpha = rho*(gamma + mu)/(1 - rho).",
             "Births renamed nu -> f (the code sets nu = mu)."]
add("2.3", "SIR with infection-induced mortality: density-dependent transmission", "ode",
    "SIR in numbers (X, Y, Z) with disease mortality given as a probability rho and "
    "density-dependent transmission beta*X*Y.",
    ["X", "Y", "Z"], dict(MORT_P),
    {"dX": "f - beta*X*Y - mu*X", "dY": "beta*X*Y - (gamma + mu)*Y/(1 - rho)",
     "dZ": "gamma*Y - mu*Z"},
    features=["SIR", "vital_dynamics", "disease_mortality", "density_dependent"],
    requirements=["rho <= 1"], defaults={"rho": 0.5, "f": 1 / (70 * 365),
                                          "mu": 1 / (70 * 365), "beta": 520 / 365,
                                          "gamma": 1 / 7},
    notes=MORT_NOTE, verify_skip=["conservation"])

add("2.4", "SIR with infection-induced mortality: frequency-dependent transmission", "ode",
    "As Program 2.3, but transmission is beta*X*Y/N (N = X + Y + Z), so it does not "
    "change as the population declines.",
    ["X", "Y", "Z"], dict(MORT_P),
    {"dX": "f - beta*X*Y/N - mu*X", "dY": "beta*X*Y/N - (gamma + mu)*Y/(1 - rho)",
     "dZ": "gamma*Y - mu*Z"},
    features=["SIR", "vital_dynamics", "disease_mortality", "frequency_dependent"],
    requirements=["rho <= 1"], defaults={"rho": 0.5, "f": 1 / (70 * 365),
                                          "mu": 1 / (70 * 365), "beta": 520 / 365,
                                          "gamma": 1 / 7},
    notes=MORT_NOTE, verify_skip=["conservation"])

add("2.5", "The SIS model", "ode",
    "No immunity: recovered individuals return straight to S. No births or deaths.",
    ["S", "I"], dict(SIR_P),
    {"dS": "-beta*S*I + gamma*I", "dI": "beta*S*I - gamma*I"},
    features=["SIS"], requirements=["I(0) <= 1"],
    defaults={"beta": 1.4247, "gamma": 0.14286},
    notes=["The page notes S = 1 - I, so the S equation is redundant."])

add("2.6", "SEIR model", "ode",
    "SIR with a latent (exposed, not yet infectious) class E, with births and deaths.",
    ["S", "E", "I", "R"],
    {**SIR_P, "sigma": "rate from E to I (1/sigma = latent period)",
     "mu": "per-capita death rate (= population birth rate)"},
    {"dS": "mu - beta*S*I - mu*S", "dE": "beta*S*I - sigma*E - mu*E",
     "dI": "sigma*E - gamma*I - mu*I", "dR": "gamma*I - mu*R"},
    features=["SEIR", "latent_period", "vital_dynamics"],
    requirements=["S(0) + E(0) + I(0) <= 1"],
    defaults={"mu": 1 / (70 * 365), "beta": 520 / 365, "sigma": 1 / 14, "gamma": 1 / 7},
    notes=["R is implicit in the code (R = 1 - S - E - I); written out here."])

add("2.7", "SIR model with carrier state", "ode",
    "A proportion q of recovering acute infections become chronic carriers C, who transmit "
    "at a reduced relative rate epsilon and recover at rate Gamma.",
    ["S", "I", "C", "R"],
    {**SIR_P, "mu": "per-capita death rate (= population birth rate)",
     "epsilon": "relative transmission from carriers compared with I",
     "q": "proportion of infections that become carriers",
     "Gamma": "carrier recovery rate (1/Gamma = carrier duration)"},
    {"dS": "mu - beta*S*(I + epsilon*C) - mu*S",
     "dI": "beta*S*(I + epsilon*C) - gamma*I - mu*I",
     "dC": "q*gamma*I - Gamma*C - mu*C",
     "dR": "(1 - q)*gamma*I + Gamma*C - mu*R"},
    features=["SIR", "carrier", "vital_dynamics"],
    requirements=["S(0) + I(0) + C(0) <= 1"],
    defaults={"beta": 0.2, "epsilon": 0.1, "gamma": 0.01, "Gamma": 0.001,
              "mu": 1 / (50 * 365), "q": 0.4},
    notes=["R is implicit in the code; written out here."])

# ---------------------------------------------------------------- Chapter 3
add("3.1", "SIS model with 2 risk groups", "ode",
    "SIS with a high-risk (H) and low-risk (L) group and a 2x2 matrix of transmission rates. "
    "Variables are proportions of the total population.",
    ["S_H", "I_H", "S_L", "I_L"],
    {"beta_HH": "transmission rate, high-risk to high-risk",
     "beta_HL": "transmission rate to high-risk from low-risk",
     "beta_LH": "transmission rate to low-risk from high-risk",
     "beta_LL": "transmission rate, low-risk to low-risk",
     "gamma": "recovery rate"},
    {"dS_H": "-(beta_HH*I_H + beta_HL*I_L)*S_H + gamma*I_H",
     "dI_H": "(beta_HH*I_H + beta_HL*I_L)*S_H - gamma*I_H",
     "dS_L": "-(beta_LH*I_H + beta_LL*I_L)*S_L + gamma*I_L",
     "dI_L": "(beta_LH*I_H + beta_LL*I_L)*S_L - gamma*I_L"},
    features=["SIS", "risk_groups"], requirements=["n_H = proportion in high-risk group"],
    defaults={"beta_HH": 10, "beta_HL": 0.1, "beta_LH": 0.1, "beta_LL": 1, "gamma": 1,
              "n_H": 0.2})

M = 5
c32, p32, o32 = [], {}, {}
for i in range(1, M + 1):
    c32 += [f"S_{i}", f"I_{i}"]
for i in range(1, M + 1):
    for j in range(1, M + 1):
        p32[f"beta_{i}{j}"] = f"transmission rate to group {i} from group {j}"
for i in range(1, M + 1):
    p32[f"gamma_{i}"] = f"recovery rate, group {i}"
    foi = total([f"beta_{i}{j}*I_{j}" for j in range(1, M + 1)])
    o32[f"dS_{i}"] = f"-{foi}*S_{i} + gamma_{i}*I_{i}"
    o32[f"dI_{i}"] = f"{foi}*S_{i} - gamma_{i}*I_{i}"
add("3.2", "SIS model with multiple risk groups", "ode",
    "SIS with m risk groups and an m x m transmission matrix (instantiated with the code's "
    "m = 5).", c32, p32, o32,
    features=["SIS", "risk_groups"], requirements=["m <= 20", "beta usually symmetric"],
    defaults={"m": 5, "n": [0.06, 0.31, 0.52, 0.08, 0.03], "gamma": 0.2},
    notes=["The code tracks only I_i with S_i = n_i - I_i; S_i is written out here."])

add("3.3", "SIR model with children and adults", "ode",
    "Two age classes, children (C) and adults (A). Children are born at rate f, mature at "
    "rate l_C, and the two classes mix through a 2x2 transmission matrix.",
    ["S_C", "I_C", "R_C", "S_A", "I_A", "R_A"],
    {"beta_CC": "transmission rate, child to child", "beta_CA": "to children from adults",
     "beta_AC": "to adults from children", "beta_AA": "transmission rate, adult to adult",
     "gamma": "recovery rate", "l_C": "rate children mature into adults",
     "mu_C": "death rate, children", "mu_A": "death rate, adults",
     "f": "birth rate into the child class (K&R nu = (l_C + mu_A)*n_C)"},
    {"dS_C": "f - (beta_CC*I_C + beta_CA*I_A)*S_C - mu_C*S_C - l_C*S_C",
     "dI_C": "(beta_CC*I_C + beta_CA*I_A)*S_C - gamma*I_C - mu_C*I_C - l_C*I_C",
     "dR_C": "gamma*I_C - mu_C*R_C - l_C*R_C",
     "dS_A": "l_C*S_C - (beta_AC*I_C + beta_AA*I_A)*S_A - mu_A*S_A",
     "dI_A": "l_C*I_C + (beta_AC*I_C + beta_AA*I_A)*S_A - gamma*I_A - mu_A*I_A",
     "dR_A": "l_C*R_C + gamma*I_A - mu_A*R_A"},
    features=["SIR", "age_structure", "vital_dynamics"],
    defaults={"l_C": 0.066667, "mu_C": 0.0, "mu_A": 0.0166667, "beta_CC": 100,
              "beta_AC": 10, "beta_CA": 10, "beta_AA": 20, "gamma": 10},
    notes=["As printed, the code's dI_A omits the l_C*I_C maturation inflow, while dS_A "
           "includes l_C*S_C. Maturation is added to I_A here, and R_C/R_A are written "
           "out, so that flows balance.",
           "Births renamed nu -> f."])

AG = 4
c34, p34, o34 = [], {}, {}
for comp in "SEIR":
    c34 += [f"{comp}_{i}" for i in range(1, AG + 1)]
for i in range(1, AG + 1):
    for j in range(1, AG + 1):
        p34[f"beta_{i}{j}"] = f"transmission rate to age group {i} from age group {j}"
p34.update({"sigma": "rate from E to I (1/sigma = latent period)",
            "gamma": "recovery rate (1/gamma = infectious period)",
            "mu_4": "death rate (only adults, group 4, die)",
            "f": "birth rate into age group 1 (K&R nu_1*n_4: only adults give birth)"})
for i in range(1, AG + 1):
    inf = f"{total([f'beta_{i}{j}*I_{j}' for j in range(1, AG + 1)])}*S_{i}"
    d = lambda c: f" - mu_4*{c}" if i == AG else ""  # noqa: E731
    o34[f"dS_{i}"] = ("f - " if i == 1 else "-") + inf + d(f"S_{i}")
    o34[f"dE_{i}"] = f"{inf} - sigma*E_{i}" + d(f"E_{i}")
    o34[f"dI_{i}"] = f"sigma*E_{i} - gamma*I_{i}" + d(f"I_{i}")
    o34[f"dR_{i}"] = f"gamma*I_{i}" + d(f"R_{i}")
add("3.4", "SEIR model with 4 age groups and yearly aging", "ode+events",
    "Age-structured SEIR with groups 0-6, 6-10, 10-20 and 20+ years. Infection, births and "
    "deaths are continuous; aging happens once a year as a discrete step.",
    c34, p34, o34,
    features=["SEIR", "age_structure", "vital_dynamics", "latent_period"],
    events=[{"when": "every 365 days",
             "action": "for each of S, E, I, R: move 1/6 of group 1 to group 2, 1/4 of "
                       "group 2 to group 3, 1/10 of group 3 to group 4"}],
    defaults={"sigma": 1 / 8, "gamma": 1 / 5, "mu_4": 1 / (55 * 365), "f": 1 / (55 * 365),
              "n": [6 / 75, 4 / 75, 10 / 75, 55 / 75]},
    notes=["Death rates for groups 1-3 are 0 in the code and are left out."])

NS, ME = 13, 8
c35 = ["S"] + [f"E_{k}" for k in range(1, ME + 1)] + [f"I_{k}" for k in range(1, NS - ME + 1)]
c35.append("R")
stages = c35[1:-1]
itot = total([f"I_{k}" for k in range(1, NS - ME + 1)])
o35 = {"dS": f"mu - beta*S*{itot} - mu*S"}
for k, c in enumerate(stages):
    inflow = f"beta*S*{itot}" if k == 0 else f"n*gamma*{stages[k - 1]}"
    o35[f"d{c}"] = f"{inflow} - n*gamma*{c} - mu*{c}"
o35["dR"] = f"n*gamma*{stages[-1]} - mu*R"
add("3.5", "SEIR model with multiple E and I classes", "ode",
    "Latent and infectious periods split into n sequential stages (m exposed, n - m "
    "infectious), giving gamma-distributed durations. Instantiated with the code's n = 13, "
    "m = 8.", c35,
    {"beta": "transmission rate", "gamma": "recovery rate (each stage is left at n*gamma)",
     "n": "total number of stages (13)", "mu": "per-capita death rate (= birth rate)"},
    o35, features=["SEIR", "latent_period", "vital_dynamics", "staged_periods"],
    requirements=["m < n"],
    defaults={"n": 13, "m": 8, "gamma": 1 / 13, "beta": 17 / 5, "mu": 1 / (55 * 365)},
    notes=["R is implicit in the code; written out here."])

# ---------------------------------------------------------------- Chapter 4
lam1 = "beta_1*(N_IS + a_1*N_IR)"
lam2 = "beta_2*(N_SI + a_2*N_RI)"
add("4.1", "SIR model with partial immunity", "ode",
    "Two strains. N_XY is the proportion with status X for strain 1 and Y for strain 2 "
    "(S, I or R). Recovery from one strain changes susceptibility (alpha_i) to, and "
    "transmission (a_i) of, the other.",
    ["N_SS", "N_IS", "N_RS", "N_RI", "N_SI", "N_SR", "N_IR", "N_RR"],
    {"beta_1": "transmission rate, strain 1", "beta_2": "transmission rate, strain 2",
     "gamma_1": "recovery rate, strain 1", "gamma_2": "recovery rate, strain 2",
     "mu": "per-capita death rate (= birth rate)",
     "alpha_1": "modified susceptibility to strain 1 after recovery from strain 2",
     "alpha_2": "modified susceptibility to strain 2 after recovery from strain 1",
     "a_1": "modified transmission of strain 1 by those recovered from strain 2",
     "a_2": "modified transmission of strain 2 by those recovered from strain 1"},
    {"dN_SS": f"mu - N_SS*({lam1} + {lam2}) - mu*N_SS",
     "dN_IS": f"N_SS*{lam1} - gamma_1*N_IS - mu*N_IS",
     "dN_RS": f"gamma_1*N_IS - alpha_2*N_RS*{lam2} - mu*N_RS",
     "dN_RI": f"alpha_2*N_RS*{lam2} - gamma_2*N_RI - mu*N_RI",
     "dN_SI": f"N_SS*{lam2} - gamma_2*N_SI - mu*N_SI",
     "dN_SR": f"gamma_2*N_SI - alpha_1*N_SR*{lam1} - mu*N_SR",
     "dN_IR": f"alpha_1*N_SR*{lam1} - gamma_1*N_IR - mu*N_IR",
     "dN_RR": "gamma_1*N_IR + gamma_2*N_RI - mu*N_RR"},
    features=["SIR", "multi_strain", "partial_immunity", "vital_dynamics"],
    defaults={"beta": [260 / 365, 520 / 365], "gamma": [1 / 7, 1 / 7], "mu": 1 / (70 * 365),
              "alpha": [0.5, 0.4], "a": [0.4, 0.5]},
    notes=["The code's dN_SR uses gamma[0] for the N_SI -> N_SR recovery although N_SI "
           "loses gamma[1]; gamma_2 is used here so flows balance (identical with the "
           "default gamma_1 = gamma_2)."])

NSTR = 4
c42 = ([f"S_{i}" for i in range(1, NSTR + 1)] + [f"P_{i}" for i in range(1, NSTR + 1)]
       + [f"lam_{i}" for i in range(1, NSTR + 1)])
o42 = {}
for i in range(1, NSTR + 1):
    lft, rgt = (i - 2) % NSTR + 1, i % NSTR + 1
    o42[f"dS_{i}"] = f"mu - S_{i}*(lam_{i} + lam_{lft} + lam_{rgt}) - mu*S_{i}"
    o42[f"dP_{i}"] = f"S_{i}*(lam_{lft} + lam_{rgt}) - P_{i}*lam_{i} - mu*P_{i}"
    o42[f"dlam_{i}"] = f"beta*(S_{i} + a*P_{i})*lam_{i} - gamma*lam_{i} - mu*lam_{i}"
add("4.2", "Partial immunity model that cycles", "ode",
    "Four strains on a circle. Infection with a strain gives partial immunity (reduced "
    "transmission a) to its two neighbours. Status-based: S_i is fully susceptible to "
    "strain i, P_i partially susceptible, and lam_i the force of infection of strain i.",
    c42, {"beta": "transmission rate (all strains)", "gamma": "recovery rate (all strains)",
          "mu": "per-capita death rate", "a": "modified transmission under partial "
          "immunity (a < 1)"}, o42,
    features=["multi_strain", "partial_immunity", "vital_dynamics"],
    defaults={"N": 4, "beta": 40, "gamma": 9.98, "mu": 0.02, "a": 0.4},
    notes=["lam_i (force of infection) is a state variable, not a population class, and "
           "S_i/P_i overlap across strains, so flows are not conserved."],
    verify_skip=["conservation"])

add("4.3", "Full partial immunity model", "ode",
    "Two-strain SEIR-type model with convalescence, co-infection, temporary and permanent "
    "cross-immunity and differential mortality (book section 4.1.5).",
    ["S", "E_1", "E_2", "I_1", "I_2", "C_1", "C_2", "R_1", "R_2", "R_12"],
    {"beta_i": "transmission rate, strain i", "sigma_i": "rate from E to I",
     "gamma_i": "recovery rate", "delta_i": "rate leaving the convalescent class",
     "nu": "per-capita birth rate", "mu": "per-capita death rate",
     "rho_i": "probability of infection-induced mortality",
     "phi_i": "co-infection probability",
     "xi_i": "temporary immuno-suppression / cross-immunity",
     "alpha_i": "permanent immuno-suppression / cross-immunity",
     "psi_i": "differential infection-induced mortality"},
    None, features=["SEIR", "multi_strain", "partial_immunity", "disease_mortality"],
    requirements=["rho_i, phi_i, psi_i in [0, 1]", "N = 1"],
    notes=["The website publishes no code for this program, and its equations exist only "
           "as an image, so `ode` is left empty. See book section 4.1.5."], code=None)

add("4.4", "SIR model for mosquito vectors", "ode",
    "Host-vector model in numbers with density-dependent biting. Humans (H) are infected "
    "only by mosquitoes (M) and vice versa; humans recover, mosquitoes do not.",
    ["X_H", "Y_H", "Z_H", "X_M", "Y_M"],
    {"r": "rate at which humans are bitten", "T_HM": "transmission probability to a "
     "human from an infectious mosquito bite", "T_MH": "transmission probability to a "
     "mosquito biting an infectious human", "gamma_H": "human recovery rate",
     "mu_H": "human death rate", "mu_M": "mosquito death rate",
     "f_H": "human birth rate (K&R nu_H)", "f_M": "mosquito birth rate (K&R nu_M)"},
    {"dX_H": "f_H - X_H*r*T_HM*Y_M - mu_H*X_H",
     "dY_H": "X_H*r*T_HM*Y_M - gamma_H*Y_H - mu_H*Y_H",
     "dZ_H": "gamma_H*Y_H - mu_H*Z_H",
     "dX_M": "f_M - X_M*r*T_MH*Y_H - mu_M*X_M",
     "dY_M": "X_M*r*T_MH*Y_H - mu_M*Y_M"},
    features=["vector", "multi_host", "vital_dynamics", "density_dependent"],
    defaults={"r": 0.5e-3, "T_HM": 0.5, "T_MH": 0.8, "gamma_H": 0.033, "mu_H": 5.5e-5,
              "mu_M": 0.143, "f_H": 5.5e-2, "f_M": 1.443e3},
    notes=["Recovered humans Z_H are implicit in the code; written out here.",
           "Births renamed nu_i -> f_i."])

# ---------------------------------------------------------------- Chapter 5
FORCED_P = {"gamma": "recovery rate", "mu": "per-capita death rate (= birth rate)",
            "omega": "forcing frequency (2*pi/365: annual)"}
add("5.1", "SIR model with sinusoidal forcing", "ode",
    "SIR with births/deaths and seasonal transmission beta(t) = beta_0*(1 + "
    "beta_1*sin(omega*t)).", ["S", "I", "R"],
    {"beta_0": "mean transmission rate", "beta_1": "amplitude of seasonal forcing",
     **FORCED_P},
    {"dS": "mu - beta_0*(1 + beta_1*sin(omega*t))*S*I - mu*S",
     "dI": "beta_0*(1 + beta_1*sin(omega*t))*S*I - mu*I - gamma*I",
     "dR": "gamma*I - mu*R"},
    features=["SIR", "vital_dynamics", "seasonal_forcing"],
    requirements=["beta_1 <= 1", "S(0) + I(0) <= 1"],
    defaults={"beta_0": 17 / 13, "beta_1": 0.1, "gamma": 1 / 13, "mu": 1 / (50 * 365),
              "omega": "2*pi/365"})

add("5.2", "SIR model with corrected term-time forcing", "ode",
    "SIR with births/deaths and transmission switching between school terms and holidays: "
    "beta(t) = beta_0 + beta_1*Term(t).", ["S", "I", "R"],
    {"beta_0": "mean transmission rate", "beta_1": "amplitude of term-time forcing",
     "Term": "+1 during school terms (days 7-100, 116-200, 252-300, 308-356 of each year), "
             "-1 during holidays", "gamma": "recovery rate",
     "mu": "per-capita death rate (= birth rate)"},
    {"dS": "mu - (beta_0 + beta_1*Term)*S*I - mu*S",
     "dI": "(beta_0 + beta_1*Term)*S*I - mu*I - gamma*I",
     "dR": "gamma*I - mu*R"},
    features=["SIR", "vital_dynamics", "term_time_forcing"], requirements=["beta_1 <= 1"],
    defaults={"beta_0": 17 / 13, "beta_1": 0.25, "gamma": 1 / 13, "mu": 1 / (50 * 365)},
    notes=["The code integrates holiday and term periods separately with beta_0 -/+ "
           "beta_1; Term is that step function of t."])

add("5.3", "SIR model with sinusoidal births", "ode",
    "SIR whose birth rate varies seasonally: b(t) = b_0*(1 + b_1*sin(omega*t)), with "
    "death rate mu = b_0.", ["S", "I", "R"],
    {"beta": "transmission rate", "b_0": "mean birth rate (K&R alpha_0)",
     "b_1": "amplitude of birth forcing (K&R alpha_1)", **FORCED_P},
    {"dS": "b_0*(1 + b_1*sin(omega*t)) - beta*S*I - mu*S",
     "dI": "beta*S*I - mu*I - gamma*I", "dR": "gamma*I - mu*R"},
    features=["SIR", "vital_dynamics", "seasonal_births"],
    defaults={"beta": 17 / 13, "gamma": 1 / 13, "b_0": 1 / (50 * 365), "b_1": 0.25,
              "mu": 1 / (50 * 365), "omega": "2*pi/365"},
    notes=["Birth rates renamed alpha_0/alpha_1 -> b_0/b_1 (alpha is reserved for "
           "disease-induced death)."])

add("5.4", "Rabbit Hemorrhagic Disease model", "ode",
    "Rabbit population in numbers with seasonal births and transmission, density-dependent "
    "deaths (carrying capacity K), infection-induced mortality and density-dependent "
    "transmission. N = X + Y + Z.", ["X", "Y", "Z"],
    {"beta_0": "mean transmission rate", "beta_1": "amplitude of seasonal transmission",
     "b_0": "mean per-capita birth rate (K&R alpha_0)",
     "b_1": "amplitude of birth forcing (K&R alpha_1)",
     "omega": "forcing frequency (2*pi/365)", "gamma": "recovery rate",
     "mu": "per-capita death rate", "alpha": "infection-induced mortality rate (K&R m)",
     "mu_K": "density-dependent death coefficient, 1/K (K = carrying capacity)"},
    {"dX": "b_0*(1 + b_1*sin(omega*t))*N - beta_0*(1 + beta_1*sin(omega*t))*X*Y "
           "- (mu + mu_K*N)*X",
     "dY": "beta_0*(1 + beta_1*sin(omega*t))*X*Y - (mu + alpha + gamma + mu_K*N)*Y",
     "dZ": "gamma*Y - (mu + mu_K*N)*Z"},
    features=["SIR", "vital_dynamics", "disease_mortality", "density_dependent",
              "seasonal_forcing", "seasonal_births", "carrying_capacity"],
    requirements=["b_1, beta_1 <= 1"],
    defaults={"beta_0": 0.936, "beta_1": 0.1, "gamma": 0.025, "b_0": 0.02, "b_1": 0.1,
              "mu": 0.01, "alpha": 0.475, "mu_K": 1e-4, "omega": "2*pi/365"},
    notes=["The code tracks (X, Y, N); Z = N - X - Y is used instead, with "
           "dZ = dN - dX - dY.", "Renamed alpha_i -> b_i, m -> alpha, 1/K -> mu_K."])

# ---------------------------------------------------------------- Chapter 6
SIR_N = {"beta": "transmission rate", "gamma": "recovery rate",
         "mu": "per-capita death rate (births mu*N keep N constant)"}
SIR_N_ODE = {"dX": "mu*N - beta*X*Y/N - mu*X", "dY": "beta*X*Y/N - gamma*Y - mu*Y",
             "dZ": "gamma*Y - mu*Z"}
SIR_EVENTS = [
    {"event": "infection", "rate": "beta*X*Y/N", "change": {"X": -1, "Y": 1}},
    {"event": "recovery", "rate": "gamma*Y", "change": {"Y": -1, "Z": 1}},
    {"event": "birth", "rate": "mu*N", "change": {"X": 1}},
    {"event": "death of susceptible", "rate": "mu*X", "change": {"X": -1}},
    {"event": "death of infectious", "rate": "mu*Y", "change": {"Y": -1}},
    {"event": "death of recovered", "rate": "mu*Z", "change": {"Z": -1}}]
STOCH_NOTE = ["`ode` is the mean-field (deterministic) version; the program simulates "
              "the `events` stochastically."]
add("6.1", "SIR model with constant additive noise", "sde",
    "SIR in numbers with Gaussian noise added to the transmission term only "
    "(time-stepped with step dt).", ["X", "Y", "Z"], {**SIR_N},
    dict(SIR_N_ODE), features=["SIR", "vital_dynamics", "stochastic", "additive_noise"],
    events=[{"event": "noise", "rate": "noise*xi(t)",
             "change": {"X": -1, "Y": 1}, "note": "xi ~ N(0, 1) drawn each step, "
             "scaled by the step size"}],
    defaults={"beta": 1.0, "noise": 10, "gamma": 0.1, "mu": 1 / (50 * 365), "N": 1e6},
    notes=STOCH_NOTE)
add("6.2", "SIR model with scaled additive noise", "sde",
    "SIR in numbers where each process (birth, infection, recovery, deaths) gets its own "
    "noise term scaled by the square root of its rate.", ["X", "Y", "Z"], {**SIR_N},
    dict(SIR_N_ODE), features=["SIR", "vital_dynamics", "stochastic", "scaled_noise"],
    events=[{**e, "note": "plus sqrt(rate)*xi_k(t) noise"} for e in SIR_EVENTS],
    defaults={"beta": 1.0, "gamma": 0.1, "mu": 1 / (50 * 365), "N": 1e6},
    notes=STOCH_NOTE + ["The code's dX subtracts mu*Y (a typo for mu*X)."])
add("6.3", "SIS model with demographic stochasticity", "stochastic_event",
    "Event-driven (Gillespie) SIS with integer counts: infection and recovery only.",
    ["X", "Y"], {"beta": "transmission rate", "gamma": "recovery rate"},
    {"dX": "-beta*X*Y/N + gamma*Y", "dY": "beta*X*Y/N - gamma*Y"},
    features=["SIS", "stochastic", "gillespie"],
    events=[{"event": "infection", "rate": "beta*X*Y/N", "change": {"X": -1, "Y": 1}},
            {"event": "recovery", "rate": "gamma*Y", "change": {"Y": -1, "X": 1}}],
    defaults={"beta": 0.03, "gamma": 0.01, "N": 100, "Y(0)": 70}, notes=STOCH_NOTE)
add("6.4", "SIR model with demographic stochasticity", "stochastic_event",
    "Event-driven (Gillespie direct method) SIR with births and deaths; six events.",
    ["X", "Y", "Z"], {**SIR_N}, dict(SIR_N_ODE),
    features=["SIR", "vital_dynamics", "stochastic", "gillespie"], events=SIR_EVENTS,
    defaults={"beta": 1.0, "gamma": 0.1, "mu": 5e-4, "N": 5000}, notes=STOCH_NOTE)
add("6.5", "SIR model with tau-leap method", "stochastic_event",
    "As Program 6.4, but each fixed step tau draws a Poisson number of every event "
    "(Gillespie 2001 tau-leap).", ["X", "Y", "Z"], {**SIR_N}, dict(SIR_N_ODE),
    features=["SIR", "vital_dynamics", "stochastic", "tau_leap"], events=SIR_EVENTS,
    requirements=["tau must be specified"],
    defaults={"beta": 1.0, "gamma": 0.1, "mu": 5e-4, "N": 5000, "tau": 1.0},
    notes=STOCH_NOTE)
add("6.6", "SIR model with two types of imports", "stochastic_event",
    "Event-driven SIR with infection imported from an external force of infection "
    "(epsilon*X) and from infectious immigrants (delta).", ["X", "Y", "Z"],
    {**SIR_N, "epsilon": "external force of infection on susceptibles",
     "delta": "rate infectious individuals arrive from outside"},
    {"dX": "mu*N - beta*X*Y/N - epsilon*X - mu*X",
     "dY": "beta*X*Y/N + epsilon*X + delta - gamma*Y - mu*Y", "dZ": "gamma*Y - mu*Z"},
    features=["SIR", "vital_dynamics", "stochastic", "gillespie", "imports"],
    events=SIR_EVENTS + [
        {"event": "external infection", "rate": "epsilon*X", "change": {"X": -1, "Y": 1}},
        {"event": "infectious immigrant", "rate": "delta", "change": {"Y": 1}}],
    defaults={"beta": 1.0, "gamma": 0.1, "mu": 5e-4, "N": 5000, "delta": 0.01,
              "epsilon": "delta*10/N"},
    notes=STOCH_NOTE + ["Immigration (delta) adds individuals, so flows are not "
                        "conserved."], verify_skip=["conservation"])

# ---------------------------------------------------------------- Chapter 7
NP = 3
c71, p71, o71 = [], {}, {}
c71 = [f"{c}_{i}" for c in "XYZ" for i in range(1, NP + 1)]
for i in range(1, NP + 1):
    p71[f"beta_{i}"] = f"transmission rate, patch {i}"
    p71[f"gamma_{i}"] = f"recovery rate, patch {i}"
    p71[f"f_{i}"] = f"total birth rate, patch {i} (K&R nu_{i})"
    p71[f"mu_{i}"] = f"per-capita death rate, patch {i}"
for i in range(1, NP + 1):
    for j in range(1, NP + 1):
        if i != j:
            p71[f"m_{i}{j}"] = f"migration rate to patch {i} from patch {j}"
for i in range(1, NP + 1):
    def mig(c, i=i):
        return "".join(f" + m_{i}{j}*{c}_{j} - m_{j}{i}*{c}_{i}"
                       for j in range(1, NP + 1) if j != i)
    o71[f"dX_{i}"] = f"f_{i} - beta_{i}*X_{i}*Y_{i} - mu_{i}*X_{i}" + mig("X")
    o71[f"dY_{i}"] = f"beta_{i}*X_{i}*Y_{i} - gamma_{i}*Y_{i} - mu_{i}*Y_{i}" + mig("Y")
    o71[f"dZ_{i}"] = f"gamma_{i}*Y_{i} - mu_{i}*Z_{i}" + mig("Z")
add("7.1", "SIR metapopulation model for animals", "ode",
    "Patches coupled by random migration of animals; density-dependent transmission within "
    "each patch. Instantiated with 3 patches (code default 5).", c71, p71, o71,
    features=["SIR", "metapopulation", "migration", "vital_dynamics", "density_dependent"],
    defaults={"n": 5, "beta": 1.0, "gamma": 0.1, "f": 1e-4, "mu": 1e-4, "m": 0.001},
    notes=["Recovered Z_i is implicit in the code; written out here (moving like X, Y).",
           "Births renamed nu_i -> f_i."])

c72, p72, o72 = [], {}, {}
for c in "XYZ":
    c72 += [f"{c}_{i}{j}" for i in range(1, NP + 1) for j in range(1, NP + 1)]
for i in range(1, NP + 1):
    p72[f"beta_{i}"] = f"transmission rate in location {i}"
    p72[f"gamma_{i}"] = f"recovery rate in location {i}"
for i in range(1, NP + 1):
    for j in range(1, NP + 1):
        if i != j:
            p72[f"l_{i}{j}"] = f"rate residents of {j} leave home to commute to {i}"
            p72[f"r_{i}{j}"] = f"rate residents of {j} return home from {i}"
for i in range(1, NP + 1):
    yloc = total([f"Y_{i}{j}" for j in range(1, NP + 1)])
    for j in range(1, NP + 1):
        foi = f"beta_{i}*X_{i}{j}*{yloc}/N_{i}"
        for c in "XYZ":
            if i == j:
                mv = "".join(f" + r_{k}{j}*{c}_{k}{j} - l_{k}{j}*{c}_{j}{j}"
                             for k in range(1, NP + 1) if k != j)
            else:
                mv = f" + l_{i}{j}*{c}_{j}{j} - r_{i}{j}*{c}_{i}{j}"
            base = {"X": f"-{foi}", "Y": f"{foi} - gamma_{i}*Y_{i}{j}",
                    "Z": f"gamma_{i}*Y_{i}{j}"}[c]
            o72[f"d{c}_{i}{j}"] = base + mv
add("7.2", "SIR metapopulation model for humans", "ode",
    "Commuter model: X_ij, Y_ij, Z_ij are hosts currently in location i whose home is j. "
    "People commute out at rate l and return at rate r; infection happens where they are. "
    "N_i = sum over j of (X_ij + Y_ij + Z_ij). Instantiated with 3 locations (code "
    "default 5).", c72, p72, o72,
    features=["SIR", "metapopulation", "commuting"],
    requirements=["diagonals of l and r are zero"],
    defaults={"n": 5, "beta": 1.0, "gamma": 0.3, "r": 2.0, "l": "see code"},
    notes=["The code tracks N_ij instead of Z_ij (Z_ij = N_ij - X_ij - Y_ij).",
           "The page lists births/deaths (nu_ij, mu_ij), but the code has none."])

L = 3
c73 = [f"{c}_{i}{j}" for c in "XYZ" for i in range(1, L + 1) for j in range(1, L + 1)]
o73 = {}
for i in range(1, L + 1):
    for j in range(1, L + 1):
        nbrs = [(i + di, j + dj) for di, dj in ((-1, 0), (1, 0), (0, -1), (0, 1))
                if 1 <= i + di <= L and 1 <= j + dj <= L]
        foi = (f"beta*(1 - 4*rho)*X_{i}{j}*Y_{i}{j}/N_{i}{j}"
               + "".join(f" + beta*rho*X_{i}{j}*Y_{a}{b}/N_{i}{j}" for a, b in nbrs))
        o73[f"dX_{i}{j}"] = f"f - ({foi}) - mu*X_{i}{j}"
        o73[f"dY_{i}{j}"] = f"{foi} - (gamma + mu)*Y_{i}{j}"
        o73[f"dZ_{i}{j}"] = f"gamma*Y_{i}{j} - mu*Z_{i}{j}"
add("7.3", "Coupled lattice model with commuter-like coupling", "ode",
    "n x n lattice of SIR subpopulations; each interacts with its 4 nearest neighbours at "
    "rate rho. N_ij = X_ij + Y_ij + Z_ij. Instantiated as a 3 x 3 lattice (code default "
    "25 x 25).", c73,
    {"beta": "within-subpopulation transmission rate", "gamma": "recovery rate",
     "mu": "per-capita death rate", "f": "birth rate into each subpopulation (K&R nu)",
     "rho": "coupling to each neighbouring subpopulation"}, o73,
    features=["SIR", "metapopulation", "lattice", "vital_dynamics"],
    requirements=["sum_j rho_ji <= 1, so rho <= 1/(number of neighbours)"],
    defaults={"n": 25, "beta": 1.0, "gamma": 0.1, "mu": 1e-4, "f": 1e-4, "rho": 0.1},
    notes=["As in the code, the within-cell term uses (1 - 4*rho) even on the edges.",
           "Recovered Z_ij is implicit in the code; written out here."])

add("7.4", "Forest fire model", "cellular_automaton",
    "SIRS-type infection on an N x N lattice where each site is empty (recovered), a tree "
    "(susceptible) or burning (infectious). Fire spreads to neighbouring trees; lightning "
    "imports infection.", ["empty", "tree", "burning"],
    {"tau": "transmission rate between neighbouring sites", "gamma": "burning-out rate",
     "nu": "tree regrowth rate (birth or waning immunity)",
     "epsilon": "lightning (import) rate into tree sites", "N": "lattice side length"},
    None, features=["SIRS", "lattice", "stochastic", "spatial"],
    notes=["Not an ODE system; no `ode`."])
add("7.5", "Individual-based SIR model", "individual_based",
    "Spatially explicit individual-based SIR: N hosts placed at random in a square; force "
    "of infection on i sums over infectious j with power-law kernel K(d) = d^-alpha.",
    ["S", "I", "R"],
    {"beta": "transmission rate (scales the kernel)", "alpha": "kernel power-law exponent",
     "gamma": "recovery rate", "N": "population size", "Size": "side of the square (km)"},
    None, features=["SIR", "spatial", "stochastic", "individual_based"],
    notes=["Not an ODE system; no `ode`."], code="m")
add("7.6", "Individual-based foot-and-mouth disease model", "individual_based",
    "Farm-level spatial model of UK foot-and-mouth: farms are exposed (5 days), infectious "
    "(6 days), reported on day 10 and culled on day 12, with ring culling on day 13.",
    ["susceptible", "exposed", "infectious", "reported", "culled"],
    {"s_l": "susceptibility of species l (sheep 1, cows 10.5)",
     "t_l": "transmissibility of species l (sheep 5.1e-7, cows 7.7e-7)",
     "Ring": "ring-cull radius (km)", "N": "number of farms", "Size": "landscape side (km)"},
    None, features=["SEIR", "spatial", "stochastic", "individual_based", "culling"],
    notes=["Not an ODE system; no `ode`."], code="m")
add("7.7", "SIS model on a network", "network",
    "Individual-based SIS on a contact network (random, lattice, small-world or spatial).",
    ["S", "I"],
    {"tau": "transmission rate across a contact", "gamma": "recovery rate",
     "n": "average number of contacts", "N": "population size",
     "Type": "network type: Random | Lattice | SmallWorld | Spatial"},
    None, features=["SIS", "network", "stochastic", "individual_based"],
    notes=["Not an ODE system; no `ode`."], code="m")
add("7.8", "Pairwise SIS approximation", "ode",
    "Pair-approximation ODE for SIS on a random network with n contacts each: tracks "
    "susceptibles [X] and susceptible-infected pairs [XY]; [Y] = N - [X].", ["X", "XY"],
    {"tau": "transmission rate across a contact", "gamma": "recovery rate",
     "n": "connections per individual"},
    {"dX": "gamma*(N - X) - tau*XY",
     "dXY": "tau*(n - 1)*(n*X - XY)*XY/(n*X) + gamma*(n*N - n*X - XY) - tau*XY "
            "- tau*(n - 1)*XY**2/(n*X) - gamma*XY"},
    features=["SIS", "network", "pair_approximation"],
    defaults={"n": 4, "tau": 0.1, "gamma": 0.05, "N": 10000, "Y(0)": 1},
    notes=["XY counts pairs, not individuals, so flows are not conserved."],
    verify_skip=["conservation"])

# ---------------------------------------------------------------- Chapter 8
VAC_P = {"beta": "transmission rate", "gamma": "recovery rate",
         "mu": "per-capita death rate (= birth rate)"}
add("8.1", "SIR model with paediatric vaccination", "ode",
    "A proportion p of newborns is vaccinated into R. p = 0 until tV.", ["S", "I", "R"],
    {**VAC_P, "p": "proportion of newborns vaccinated (0 before tV)"},
    {"dS": "mu*(1 - p) - beta*S*I - mu*S", "dI": "beta*S*I - gamma*I - mu*I",
     "dR": "mu*p + gamma*I - mu*R"},
    features=["SIR", "vital_dynamics", "vaccination", "newborn_vaccination"],
    requirements=["0 <= p <= 1"],
    defaults={"beta": 17 / 13, "gamma": 1 / 13, "mu": 1 / (70 * 365), "p": 0.95,
              "tV": 100 * 365})
add("8.2", "SIR model with wildlife vaccination", "ode",
    "Random vaccination of susceptibles at rate v (0 until tV).", ["S", "I", "R"],
    {**VAC_P, "v": "vaccination rate of susceptibles (0 before tV)"},
    {"dS": "mu - beta*S*I - mu*S - v*S", "dI": "beta*S*I - gamma*I - mu*I",
     "dR": "v*S + gamma*I - mu*R"},
    features=["SIR", "vital_dynamics", "vaccination", "random_vaccination"],
    defaults={"beta": 520 / 365, "gamma": 1 / 7, "mu": 1 / (10 * 365), "v": 0.002,
              "tV": 5 * 365})
add("8.3", "SIR model with pulsed vaccination", "ode+events",
    "SIR with births/deaths; from tV, a proportion p of susceptibles is vaccinated every T "
    "days.", ["S", "I", "R"], {**VAC_P},
    {"dS": "mu - beta*S*I - mu*S", "dI": "beta*S*I - gamma*I - mu*I",
     "dR": "gamma*I - mu*R"},
    features=["SIR", "vital_dynamics", "vaccination", "pulse_vaccination"],
    events=[{"when": "every T days from tV", "action": "R += p*S; S -= p*S"}],
    requirements=["0 <= p <= 1"],
    defaults={"beta": 520 / 365, "gamma": 1 / 7, "mu": 1 / (70 * 365), "p": 0.1,
              "T": 2 * 365, "tV": 30 * 365})
add("8.4", "SIR model with 2 risk classes and targeted vaccination", "ode",
    "Two risk groups (H, L) with a 2x2 transmission matrix; a proportion p_i of each "
    "group's newborns is vaccinated from tV. Total death rate mu = mu_H + mu_L.",
    ["S_H", "I_H", "R_H", "S_L", "I_L", "R_L"],
    {"beta_HH": "transmission rate, high to high", "beta_HL": "to high from low",
     "beta_LH": "to low from high", "beta_LL": "transmission rate, low to low",
     "gamma_H": "recovery rate, high-risk", "gamma_L": "recovery rate, low-risk",
     "mu_H": "birth rate into the high-risk group", "mu_L": "birth rate into the low-risk "
     "group", "mu": "per-capita death rate (= mu_H + mu_L)",
     "p_H": "proportion of high-risk newborns vaccinated (0 before tV)",
     "p_L": "proportion of low-risk newborns vaccinated (0 before tV)"},
    {"dS_H": "mu_H*(1 - p_H) - (beta_HH*I_H + beta_HL*I_L)*S_H - mu*S_H",
     "dI_H": "(beta_HH*I_H + beta_HL*I_L)*S_H - gamma_H*I_H - mu*I_H",
     "dR_H": "mu_H*p_H + gamma_H*I_H - mu*R_H",
     "dS_L": "mu_L*(1 - p_L) - (beta_LH*I_H + beta_LL*I_L)*S_L - mu*S_L",
     "dI_L": "(beta_LH*I_H + beta_LL*I_L)*S_L - gamma_L*I_L - mu*I_L",
     "dR_L": "mu_L*p_L + gamma_L*I_L - mu*R_L"},
    features=["SIR", "risk_groups", "vital_dynamics", "vaccination", "targeted_vaccination"],
    requirements=["0 <= p_H, p_L <= 1"],
    defaults={"beta_HH": 1, "beta_HL": 0.01, "beta_LH": 0.01, "beta_LL": 0.1,
              "gamma": [0.1, 0.1], "mu_H": 1e-5, "mu_L": 4e-5, "p_H": 0.4, "p_L": 0.1,
              "tV": 50 * 365},
    notes=["Recovered classes are implicit in the code; written out here."])


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for old in OUT.glob("*.json"):
        old.unlink()
    for e in ENTRIES:
        (OUT / f"program_{e['program'].replace('.', '_')}.json").write_text(
            json.dumps(e, indent=2, ensure_ascii=False) + "\n")
    print(f"wrote {len(ENTRIES)} programs to {OUT}")
