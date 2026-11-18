import json
from pathlib import Path

import pytest

from cgidm.pipeline import load_templates
from cgidm.schema import ModelSpec, ProblemSpec
from cgidm.verify import verify

CASES = Path(__file__).parent.parent / "eval" / "cases"


def _load(case):
    key = ModelSpec.from_dict(json.loads((CASES / case / "key.json").read_text()))
    spec = ProblemSpec.from_dict(json.loads((CASES / case / "expected_spec.json").read_text()))
    return key, spec


@pytest.mark.parametrize("case", [p.name for p in CASES.iterdir() if p.is_dir()])
def test_keys_pass(case):
    key, spec = _load(case)
    assert verify(key, spec) == []


@pytest.mark.parametrize("name,tpl", load_templates().items())
def test_templates_pass(name, tpl):
    assert verify(ModelSpec.from_dict(tpl)) == []


def test_dropped_outflow_unbalanced():
    key, spec = _load("ex2_measles_vacc")
    key.ode["dE"] = "c*rho*S*I/N - mu*E"          # dropped sigma*E outflow
    assert any("not balanced" in i for i in verify(key, spec))


def test_undeclared_symbol():
    key, spec = _load("ex2_measles_vacc")
    key.ode["dI"] = "sigma*E - gamma*I - mu*I"
    assert any("Undeclared" in i for i in verify(key, spec))


def test_unused_intervention_param():
    key, spec = _load("ex1_malaria_bednet")
    del key.parameters["int_efficacy"]
    key.parameters["c_m"] = "bite rate"
    issues = verify(key, spec)
    assert any("start time" in i for i in issues)


def test_missing_ode():
    key, spec = _load("ex2_measles_vacc")
    del key.ode["dR"]
    assert any("Missing ODE" in i for i in verify(key, spec))
