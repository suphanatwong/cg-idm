"""Question text -> ProblemSpec (LLM extraction, no web search)."""
from __future__ import annotations

from .llm import chat_json
from .schema import ProblemSpec

_PROMPT = """Extract the modeling specification from this infectious disease modeling question.
Return JSON only with exactly these keys:
{{
  "disease": str,
  "transmission": "direct" | "vector" | "zoonotic" | "sexual",
  "hosts": [str],                      // e.g. ["human"] or ["human","mosquito"]
  "vital_dynamics": bool,              // births and deaths included?
  "latent_period": bool | null,        // exposed class needed? null if not stated
  "waning_immunity": bool,
  "recovery": "none" | "susceptible" | "immune" | null,  // none = infected for life (SI);
                                       // susceptible = no immunity after recovery (SIS);
                                       // immune = recovered class (SIR); null if not stated
  "carrier": bool,                     // some infections become long-term (chronic) carriers?
  "disease_mortality": bool,           // does the infection itself kill hosts?
  "transmission_scaling": "frequency" | "density",  // density only if contacts grow with
                                       // population size/density; default frequency
  "population_structure": "homogeneous" | "risk_groups" | "age" | "metapopulation" | "lattice"
                          | "network" | "spatial",
  "strains": int,                      // number of pathogen strains, usually 1
  "forcing": ["seasonal" | "term_time" | "seasonal_births"],  // [] if none
  "imports": bool,                     // infection imported from outside the population?
  "formalism": "ode" | "ode+events" | "sde" | "gillespie" | "tau_leap",  // "ode" unless a
                                       // stochastic or event-based model is asked for
  "interventions": [{{"name": str, "acts_on": str, "form": str, "start": number|null,
                     "kind": "vaccination" | "prophylaxis" | "treatment" | "quarantine"
                             | "newborn_vaccination" | "pulse_vaccination" | "culling" | "",
                     "targets": [str]}}],  // kind "" = only changes a parameter (masks, distancing)
  "groups": [str],                     // named sub-populations with their own compartments
  "outcomes": ["hospitalization" | "death"],  // outcomes that need their own compartment
  "assumptions": {{}}                  // explicit numeric/structural assumptions, e.g. {{"rho": 1}}
}}
Only record what the question states or clearly implies. Do not invent interventions.

QUESTION:
{question}
"""


def parse_question(question: str) -> ProblemSpec:
    d = chat_json(_PROMPT.format(question=question))
    return ProblemSpec.from_dict(d)
