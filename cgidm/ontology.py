"""Controlled vocabulary for describing model structure.

Templates, modifiers and problem specs are all described with the same facets, so template
selection is a comparison in one vocabulary instead of hand-written if/else rules.

- FACETS: what a model *is* (structure, not parameter values). Each facet has allowed values,
  a default (the value a template or spec has when it does not mention the facet) and a
  weight: the cost of a mismatch, i.e. how hard it is for the LLM to add or remove the
  feature during composition. Set-valued facets cost weight x size of the difference.
- ROLES: what each compartment *means*, independent of its symbol (S, X, S_h, ...).
  Modifiers use roles, so they work on templates from any source.
"""
from __future__ import annotations

from typing import Any

FACETS: dict[str, dict[str, Any]] = {
    # How the model is simulated. A different formalism is a different kind of model.
    "formalism": {"values": ["ode", "ode+events", "sde", "gillespie", "tau_leap",
                             "individual_based", "network", "cellular_automaton"],
                  "default": "ode", "weight": 8},
    # Natural history of infection
    "infection_outcome": {"values": ["SI", "SIS", "SIR", "SIRS"], "default": "SIR",
                          "weight": 4,
                          "doc": "SI: infected for life; SIS: no immunity; SIR: lasting "
                                 "immunity; SIRS: waning immunity"},
    "latent_period": {"values": [False, True], "default": False, "weight": 3},
    "staged_periods": {"values": [False, True], "default": False, "weight": 2,
                       "doc": "latent/infectious periods split into sequential stages"},
    "carrier": {"values": [False, True], "default": False, "weight": 3},
    # Transmission
    "transmission_route": {"values": ["direct", "vector"], "default": "direct", "weight": 6},
    "transmission_scaling": {"values": ["frequency", "density"], "default": "frequency",
                             "weight": 1},
    "forcing": {"values": ["seasonal", "term_time", "seasonal_births"], "default": [],
                "set": True, "weight": 2},
    "imports": {"values": [False, True], "default": False, "weight": 1,
                "doc": "infection imported from outside the population"},
    # Population
    "demography": {"values": ["closed", "births_deaths"], "default": "closed", "weight": 2},
    "disease_mortality": {"values": [False, True], "default": False, "weight": 2},
    "population_structure": {"values": ["homogeneous", "risk_groups", "age", "metapopulation",
                                        "lattice", "network", "spatial"],
                             "default": "homogeneous", "weight": 6},
    # Pathogen
    "strains": {"values": ["single", "multi"], "default": "single", "weight": 6},
    # Control. vaccination, prophylaxis, treatment, quarantine and newborn_vaccination
    # have deterministic modifiers; the rest are published-model variants. Interventions
    # that only change a parameter (masks, distancing) are not structural and not listed.
    # Weight 4 (above a latent period): an intervention the LLM must add is a new mechanism
    # (flows, parameters, often timing) that small models get wrong or drop.
    "interventions": {"values": ["vaccination", "prophylaxis", "treatment", "quarantine",
                                 "newborn_vaccination", "random_vaccination",
                                 "pulse_vaccination", "targeted_vaccination", "culling"],
                      "default": [], "set": True, "weight": 4},
    # Outcomes that need their own compartment
    "outcomes": {"values": ["hospitalization", "death"], "default": [], "set": True,
                 "weight": 2},
}

ROLES = {
    "susceptible", "partially_susceptible", "exposed", "infectious", "carrier", "recovered",
    "status",             # multi-strain history class (e.g. N_RS in K&R 4.1)
    "force_of_infection", # a state variable that is a rate, not a population class
    "pair",               # pair counts in pair-approximation models
    "removed",            # removed by control (e.g. culled)
    "vaccinated", "prophylactic", "treated", "quarantined", "hospitalized",
    "dead",               # absorbing: no births or natural deaths
    "convalescent",       # recovered from infection but not yet immune (K&R 4.3 C_i)
    "total",              # population total tracked as a state variable (K&R 5.4 N)
}


def normalize(features: dict | None) -> dict:
    """Fill unspecified facets with defaults and check every value is in the vocabulary."""
    features = dict(features or {})
    unknown = set(features) - set(FACETS)
    if unknown:
        raise ValueError(f"Unknown facets: {sorted(unknown)}")
    out = {}
    for name, f in FACETS.items():
        v = features.get(name, f["default"])
        vals = set(v) if f.get("set") else {v}
        if not vals <= set(f["values"]):
            raise ValueError(f"Facet {name!r}: {v!r} not in {f['values']}")
        out[name] = sorted(vals) if f.get("set") else v
    return out


def differences(have: dict, want: dict) -> list[tuple[str, Any, Any, int]]:
    """(facet, wanted, template has, cost) for every facet that differs."""
    diffs = []
    for name, f in FACETS.items():
        a, b = want[name], have[name]
        if f.get("set"):
            n = len(set(a) ^ set(b))
            if n:
                diffs.append((name, a, b, f["weight"] * n))
        elif a != b:
            diffs.append((name, a, b, f["weight"]))
    return diffs
