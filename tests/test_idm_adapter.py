"""idm adapter: idm problem-agent state -> ProblemSpec -> idm model_structure, no LLM."""
import json
from pathlib import Path

import pytest
import sympy as sp

import cgidm.parse
import cgidm.pipeline
from cgidm.adapters.idm_adapter import (derive_flows, modal_structure_agent,
                                        problem_structure_agent, spec_from_idm_state)
from cgidm.verify import parse_expr

FIXTURE = Path(__file__).parent / "fixtures" / "idm_state_prison_flu.json"


@pytest.fixture(autouse=True)
def no_llm(monkeypatch):
    def fail(*a, **k):
        raise AssertionError("LLM called")
    monkeypatch.setattr(cgidm.pipeline, "chat_json", fail)
    monkeypatch.setattr(cgidm.parse, "chat_json", fail)


@pytest.fixture
def state():
    return json.loads(FIXTURE.read_text())


def test_spec_from_idm_state(state):
    spec = spec_from_idm_state(state, use_llm=False)
    assert spec.latent_period is True                       # model_hint "SEIR"
    assert spec.groups == ["prisoner_high_risk", "prisoner_general", "staff"]
    assert spec.outcomes == ["death", "hospitalization"]
    kinds = {iv.name: (iv.kind, iv.targets) for iv in spec.interventions}
    assert kinds["Vaccination"] == ("vaccination", ["prisoner_high_risk"])
    assert kinds["Isolation"] == ("quarantine", ["prisoner_general"])
    assert kinds["Masking"] == ("", [])
    assert {iv.acts_on for iv in spec.interventions} <= {"c", "nu"}  # beta/gamma translated
    assert "V_prisoner_high_risk" in spec.required_compartments


def test_problem_structure_agent_leaves_idm_fields(state):
    before = {k: json.dumps(v, sort_keys=True) for k, v in state.items()}
    out = problem_structure_agent(state, use_llm=False)
    assert {k: json.dumps(out[k], sort_keys=True) for k in before} == before
    assert out["structure_selection"]["template"] == "basic/seir"
    assert out["structure_selection"]["gaps"] == []


def test_modal_structure_agent_idm_format(state):
    out = modal_structure_agent(problem_structure_agent(state, use_llm=False), use_llm=False)
    ms = out["model_structure"]
    for key in ("modelType", "justification", "compartments", "flows", "transitions",
                "parameters", "interventionMapping", "initialConditions", "odes",
                "equations", "verificationIssues"):
        assert key in ms
    assert ms["verificationIssues"] == []
    symbols = [c["symbol"] for c in ms["compartments"]]
    assert all(set(c) == {"symbol", "name", "description"} for c in ms["compartments"])
    for hint in ("V_prisoner_high_risk", "I_T_staff", "I_Q_prisoner_general"):
        assert hint in symbols
    assert all(o.startswith("d") and "/dt = " in o for o in ms["odes"])
    assert set(ms["equations"]) == set(symbols)
    assert set(ms["initialConditions"]) == set(symbols)
    assert sum(ms["initialConditions"].values()) <= 3000
    assert out["required_parameters"] == [p["symbol"] for p in ms["parameters"]]
    assert out["transmission_type"]["mode"] == "directly_transmitted"
    mapping = {m["intervention"]: m for m in ms["interventionMapping"]}
    assert mapping["Vaccination"]["compartmentsAdded"] == ["V_prisoner_high_risk"]
    assert mapping["Masking"]["paramOverrides"]                     # contact rates


def test_flows_reconstruct_odes(state):
    ms = modal_structure_agent(state, use_llm=False)["model_structure"]
    rec = {c["symbol"]: 0 for c in ms["compartments"]}
    for f in ms["flows"]:
        r = parse_expr(f["rate"])
        if f["from"]:
            rec[f["from"]] -= r
        if f["to"]:
            rec[f["to"]] += r
    for o in ms["odes"]:
        lhs, rhs = o.split(" = ", 1)
        assert sp.expand(rec[lhs[1:-3]] - parse_expr(rhs)) == 0


def test_derive_flows_simple():
    flows = derive_flows({"dS": "f*N - c*rho*S*I/N - mu*S", "dI": "c*rho*S*I/N - nu*I",
                          "dR": "nu*I"})
    pairs = {(f["from"], f["to"]) for f in flows}
    assert pairs == {("S", "I"), ("I", "R"), ("", "S"), ("S", "")}


def test_vector_disease_detected(state):
    state["user_input"].update(disease="Dengue", model_hint="")
    state.update(subpopulations=[], interventions=[], outcomes_of_interest=["cases"],
                 scenarios=[])
    out = modal_structure_agent(state, use_llm=False)
    assert out["transmission_type"]["mode"] == "vector_borne"
    assert out["_compartment_design"]["template"] in ("basic/vector_host",
                                                      "keeling_rohani/program_4_4")


def test_unmet_route_reported_as_gap(state):
    """Dengue with an SEIR hint: no vector template has a latent period, so the closest
    combination is reported with transmission_route as an explicit gap for the LLM."""
    state["user_input"]["disease"] = "Dengue"
    out = problem_structure_agent(state, use_llm=False)
    sel = out["structure_selection"]
    if sel["template"] not in ("basic/vector_host", "keeling_rohani/program_4_4"):
        assert "transmission_route" in [g["facet"] for g in sel["gaps"]]


def test_parameter_effect_in_idm_mapping(state):
    """Masking (reducesParam beta) becomes eff_masking on every contact parameter."""
    ms = modal_structure_agent(state, use_llm=False)["model_structure"]
    mask = next(x for x in ms["interventionMapping"] if x["intervention"] == "Masking")
    assert "eff_masking" in mask["paramOverrides"]
    assert all("eff_masking" in o for o in ms["odes"] if o.startswith("dS_"))
    assert ms["verificationIssues"] == []
