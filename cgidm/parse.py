"""Question text -> ProblemSpec (LLM extraction, no web search)."""
from __future__ import annotations

import re

from .llm import chat_json
from .schema import Intervention, ProblemSpec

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
                     "targets": [str],
                     "effect": "reduce" | "increase"}}],
                     // kind "" = only changes a parameter (masks, distancing, repellents,
                     // insecticide). acts_on: the rate it changes, in template notation:
                     // c (contact rate), a (vector biting rate), mu / mu_v (natural /
                     // vector death), nu (recovery), f (births). effect: reduce (masks
                     // -> c) or increase (larvicide -> mu_v). form: "" unless the question
                     // gives one, e.g. "*(1-mask_eff)" or "+kill_rate".
  "groups": [str],                     // named sub-populations with their own compartments
  "outcomes": ["hospitalization" | "death"],  // outcomes that need their own compartment
  "assumptions": {{}}                  // explicit numeric/structural assumptions, e.g. {{"R0": 2.5}}
}}
Only record what the question states or clearly implies. List EVERY intervention the question
mentions, even if it gives no timing, coverage or efficacy (record those in assumptions).
Intervention kinds:
  vaccination          susceptibles are vaccinated over time (at a rate)
  newborn_vaccination  people are vaccinated at birth or before they enter the population;
                       a fraction of births is born immune (acts_on "f")
  pulse_vaccination    a fraction of susceptibles is vaccinated at regular intervals
  prophylaxis          preventive drug for susceptibles (PrEP, chemoprevention)
  treatment            infectious people are treated (antivirals, antibiotics)
  quarantine           infectious people are isolated or quarantined
  culling              infected animals or farms are removed
  ""                   anything that only changes a rate (masks, distancing, repellents)

QUESTION:
{question}
"""


# Keyword check on the question after the LLM (small models drop interventions, or call
# vaccination before entry plain "vaccination"). First match per family wins.
_VACCINE = r"vaccin|immuni[sz]"
_NEWBORN = (r"newborn|new-born|at birth|neonat|infant|p(a)?ediatric|childhood|prior to entry"
            r"|before entry|before entering|before they enter|upon entry|on entry")
_KEYWORDS = [  # (kind, family, pattern)
    ("prophylaxis", "prophylaxis", r"prophyla|\bprep\b|chemoprevent"),
    ("pulse_vaccination", "vaccination", r"puls\w*\W+(\w+\W+)?vaccin|vaccin\w*\W+(\w+\W+)?puls"),
    ("vaccination", "vaccination", _VACCINE),
    ("treatment", "treatment", r"\btreat|antivir|antibiot"),
    ("quarantine", "quarantine", r"quarantin|\bisolat"),
    ("culling", "culling", r"\bcull"),
]
_FAMILY = {"vaccination": "vaccination", "newborn_vaccination": "vaccination",
           "pulse_vaccination": "vaccination", "random_vaccination": "vaccination",
           "targeted_vaccination": "vaccination"}


def check_interventions(question: str, spec: ProblemSpec) -> ProblemSpec:
    """Add an intervention the question names but the LLM left out, and correct a plain
    "vaccination" to "newborn_vaccination" when the question says vaccination happens at
    birth or before entry. Changes are listed in assumptions["parse_corrections"]."""
    q = question.lower()
    newborn = re.search(_VACCINE, q) and re.search(_NEWBORN, q)
    fixes = []
    for iv in spec.interventions:
        if iv.kind == "vaccination" and newborn:
            iv.kind, iv.acts_on = "newborn_vaccination", iv.acts_on or "f"
            fixes.append(f"{iv.name}: vaccination -> newborn_vaccination")
    have = {_FAMILY.get(iv.kind, iv.kind) for iv in spec.interventions}
    for kind, family, pat in _KEYWORDS:
        if family in have or not re.search(pat, q):
            continue
        if family == "vaccination" and newborn:
            kind = "newborn_vaccination"
        spec.interventions.append(Intervention(name=kind.replace("_", " "), kind=kind,
                                               acts_on="f" if kind == "newborn_vaccination"
                                               else ""))
        have.add(family)
        fixes.append(f"added {kind} (named in the question)")
    if fixes:
        spec.assumptions = {**spec.assumptions, "parse_corrections": fixes}
    return spec


def parse_question(question: str, trace: dict | None = None) -> ProblemSpec:
    """`trace`, if given, gets {"step", "prompt", "response"} for the Prompts sheet."""
    prompt = _PROMPT.format(question=question)
    if trace is not None:
        trace.update(step="parse", prompt=prompt)
    d = chat_json(prompt)
    if trace is not None:
        trace["response"] = d
    return check_interventions(question, ProblemSpec.from_dict(d))
