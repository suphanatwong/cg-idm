"""Question text -> ProblemSpec (LLM extraction, no web search)."""
from __future__ import annotations

import json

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
  "interventions": [{{"name": str, "acts_on": str, "form": str, "start": number|null}}],
  "assumptions": {{}}                  // explicit numeric/structural assumptions, e.g. {{"rho": 1}}
}}
Only record what the question states or clearly implies. Do not invent interventions.

QUESTION:
{question}
"""


def parse_question(question: str) -> ProblemSpec:
    d = chat_json(_PROMPT.format(question=question))
    return ProblemSpec.from_dict(d)


def from_idm_state(state: dict) -> ProblemSpec:
    """Translate idm agent_problem output into a ProblemSpec (adapter path)."""
    ivs = []
    for iv in state.get("interventions") or []:
        name = iv.get("name", str(iv)) if isinstance(iv, dict) else str(iv)
        ivs.append({"name": name})
    return ProblemSpec.from_dict({
        "disease": (state.get("user_input") or {}).get("disease", ""),
        "interventions": ivs,
        "assumptions": {"idm_state": json.dumps(
            {k: state.get(k) for k in ("scenarios", "subpopulations",
                                       "outcomes_of_interest")}, default=str)[:4000]},
    })
