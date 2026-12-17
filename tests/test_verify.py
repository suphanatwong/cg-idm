import json
from pathlib import Path

import pytest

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


def test_dropped_outflow_unbalanced():
    key, spec = _load("lab2_2_seir_closed")
    key.ode["dE"] = "beta*S*I/N"                  # dropped sigma*E outflow
    assert any("not balanced" in i for i in verify(key, spec))


def test_undeclared_symbol():
    key, spec = _load("lab2_2_seir_closed")
    key.ode["dI"] = "sigma*E - gamma*I"
    assert any("Undeclared" in i for i in verify(key, spec))


def test_unused_intervention_param():
    key, spec = _load("lab3_2_malaria_bednet")
    key.ode = {k: v.replace("c_m*(1 - int_efficacy*Heaviside(t - 250))", "c_m")
               for k, v in key.ode.items()}
    del key.parameters["int_efficacy"]
    key.parameters["c_m"] = "bite rate"
    issues = verify(key, spec)
    assert any("start time" in i for i in issues)


def test_missing_ode():
    key, spec = _load("lab2_2_seir_closed")
    del key.ode["dR"]
    assert any("Missing ODE" in i for i in verify(key, spec))


