"""question -> ProblemSpec -> template -> LLM compose -> verify -> repair."""
from __future__ import annotations

import json

from .catalog import Selection, build, select, spec_args, spec_features
from .llm import chat_json
from .parse import parse_question
from .schema import ModelSpec, ProblemSpec
from .verify import verify


def select_for(spec: ProblemSpec) -> Selection:
    return select(spec_features(spec), groups=spec.groups or None, args=spec_args(spec))


def build_template(spec: ProblemSpec) -> dict:
    """Best template for the spec with its modifiers applied."""
    return build(select_for(spec))


def _for_prompt(tpl: dict) -> dict:
    keep = ("name", "description", "compartments", "parameters", "ode", "events", "notes")
    return {k: tpl[k] for k in keep if tpl.get(k)}


def _gaps_text(gaps: list[dict]) -> str:
    if not gaps:
        return "None: the template already has every structural feature the SPEC needs."
    return "\n".join(f"- {g['facet']}: SPEC needs {g['want']}, template has {g['have']}"
                     for g in gaps)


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

STRUCTURAL GAPS between TEMPLATE and SPEC (change the template to close each one):
{gaps}
"""

#repair prompt: only fix the listed issues, keep everything else the same
_REPAIR = """The model below failed verification. Fix ONLY the listed issues; keep everything else.
Return the same JSON shape.

ISSUES:
{issues}

MODEL:
{model}
"""


def generate(question: str, spec: ProblemSpec | None = None, max_repairs: int = 2,
             compose: bool | None = None) -> tuple[ModelSpec, ProblemSpec, list[str]]:
    """compose=None: call the LLM only if the built template still has gaps or fails
    verification; True: always; False: never (return the built template as is)."""
    spec = spec or parse_question(question)
    sel = select_for(spec)
    tpl = build(sel)
    tname = "+".join([sel.template] + sel.modifiers)
    built = ModelSpec.from_dict({**tpl, "template": tname, "notes": tpl.get("description", "")})
    if compose is False or (compose is None and not sel.gaps and not verify(built, spec)):
        return built, spec, verify(built, spec)

    model = ModelSpec.from_dict(chat_json(_COMPOSE.format(
        spec=json.dumps(spec.to_dict(), indent=2), tname=tname,
        template=json.dumps(_for_prompt(tpl), indent=2), gaps=_gaps_text(sel.gaps))))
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
