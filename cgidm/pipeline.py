"""question -> ProblemSpec -> template -> LLM compose -> verify -> repair."""
from __future__ import annotations

import json
from pathlib import Path

from .llm import chat_json
from .parse import parse_question
from .schema import ModelSpec, ProblemSpec
from .verify import verify

TEMPLATE_DIR = Path(__file__).parent / "templates"


def load_templates() -> dict[str, dict]:
    return {p.stem: json.loads(p.read_text()) for p in TEMPLATE_DIR.glob("*.json")}


def select_template(p: ProblemSpec) -> str:
    """Rule-based template choice (no LLM)."""
    if p.transmission == "vector" or len(p.hosts) > 1:
        return "vector_host"
    if p.waning_immunity or p.vital_dynamics:
        return "sirs_vital"
    if p.latent_period:
        return "seir"
    return "sir"


_COMPOSE = """You are building a compartmental ODE model. Start from the TEMPLATE and modify it
ONLY as required by the SPEC (add/remove compartments, births/deaths, interventions, assumptions).
Rules:
- Every compartment has exactly one ODE keyed "d<compartment>".
- Every symbol in the ODEs is a compartment, a declared parameter, t, or a total N / N_<group>.
- Every flow out of one compartment enters another (except births and deaths).
- Represent each intervention with an explicit parameter; encode start times in the parameter description.
Return JSON: {{"compartments": [...], "parameters": {{sym: description}}, "ode": {{"dX": "expr"}}, "notes": str}}

SPEC:
{spec}

TEMPLATE ({tname}):
{template}
"""

_REPAIR = """The model below failed verification. Fix ONLY the listed issues; keep everything else.
Return the same JSON shape.

ISSUES:
{issues}

MODEL:
{model}
"""


def generate(question: str, spec: ProblemSpec | None = None,
             max_repairs: int = 2) -> tuple[ModelSpec, ProblemSpec, list[str]]:
    spec = spec or parse_question(question)
    tname = select_template(spec)
    tpl = load_templates()[tname]

    model = ModelSpec.from_dict(chat_json(_COMPOSE.format(
        spec=json.dumps(spec.to_dict(), indent=2), tname=tname,
        template=json.dumps(tpl, indent=2))))
    model.template = tname

    issues = verify(model, spec)
    for _ in range(max_repairs):
        if not issues:
            break
        print(f"  repair: {issues}")
        fixed = chat_json(_REPAIR.format(issues="\n".join(f"- {i}" for i in issues),
                                         model=json.dumps(model.to_dict(), indent=2)))
        model = ModelSpec.from_dict({**fixed, "template": tname})
        issues = verify(model, spec)
    return model, spec, issues
