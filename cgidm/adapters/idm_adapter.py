"""Drop-in replacement for idm's modal_structure_agent.

In idm/graph.py:
    from cgidm.adapters.idm_adapter import modal_structure_agent
Writes state["model_structure"] / state["required_parameters"] in idm's format.
"""
from __future__ import annotations

from ..parse import from_idm_state
from ..pipeline import generate


def to_idm_structure(model, issues) -> dict:
    odes = [f"d{k[1:] if k.startswith('d') else k}/dt = {v}" for k, v in model.ode.items()]
    return {
        "modelType": model.template,
        "justification": model.notes,
        "compartments": [{"symbol": c, "name": c, "description": ""} for c in model.compartments],
        "flows": [], "transitions": [],
        "parameters": [{"symbol": s, "description": d} for s, d in model.parameters.items()],
        "interventionMapping": [],
        "odes": odes,
        "equations": {k[1:] if k.startswith("d") else k: v for k, v in model.ode.items()},
        "verificationIssues": issues,
    }


def modal_structure_agent(state: dict) -> dict:
    u = state.get("user_input") or {}
    question = u.get("modeling_question") or f"Compartmental model of {u.get('disease', '')}"
    model, _, issues = generate(question, spec=from_idm_state(state))
    state["model_structure"] = to_idm_structure(model, issues)
    state["required_parameters"] = list(model.parameters)
    return state
