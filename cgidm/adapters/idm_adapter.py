"""Adapter between cg-idm and the idm LangGraph pipeline (idm itself is not modified).

Two entry points, both taking and returning idm's AgentState dict:

problem_structure_agent(state)
    The structure-related part of idm's problem formulation. Run after idm's
    problem_formulation_agent (which keeps literature search, interventions and scenario
    design). Reads that agent's output and writes state["problem_spec"] (a ProblemSpec) and
    state["structure_selection"] (chosen template, modifiers, gaps). Deterministic from idm's
    structured fields; the LLM (Ollama) is asked only for natural-history facts idm does not
    state (latent period, immunity, carriers, births/deaths, ...).

modal_structure_agent(state)
    Drop-in replacement for idm's agent_model_structure.modal_structure_agent. Runs
    select -> build -> (compose) -> verify -> repair and writes idm's formats:
    state["model_structure"], state["required_parameters"], state["transmission_type"],
    state["_compartment_design"].

In idm/graph.py:
    from cgidm.adapters.idm_adapter import modal_structure_agent
"""
from __future__ import annotations

import re

import sympy as sp

from ..catalog import build
from ..parse import parse_question
from ..pipeline import generate, select_for
from ..schema import Intervention, ModelSpec, ProblemSpec
from ..verify import parse_expr

# ---------------------------------------------------------------- idm state -> ProblemSpec
_VECTOR_RE = re.compile(r"\b(dengue|malaria|zika|yellow fever|chikungunya|west nile|"
                        r"filariasis|leishmaniasis|trypanosomiasis)\b", re.I)
_ZOONOTIC_RE = re.compile(r"\b(rabies|anthrax|brucellosis|leptospirosis|q fever|"
                          r"avian influenza|h5n1|h5n6|swine flu|nipah|hendra|rift valley)\b",
                          re.I)
_IV_KIND = [  # first match wins
    ("prophylaxis", r"prophyla|\bpep\b|\bprep\b|chemoprevent"),
    ("vaccination", r"vaccin|immuni[sz]"),
    ("quarantine", r"quarantin|isolat|cohort"),
    ("treatment", r"treat|antivir|antibiot|oseltamivir|drug|therap"),
    ("travel_restriction", r"travel|border|flight|entry restriction"),
]
_HINT_KIND = {"V": "vaccination", "P": "prophylaxis", "I_T": "treatment", "I_Q": "quarantine"}
_HINT_RE = re.compile(r"^(I_T|I_Q|V|P)(?:_(.+))?$")
_OUTCOMES = {"hospitalization": ("hospital", "icu", "severe", "daly"),
             "death": ("death", "mortality", "fatal", "daly")}
_MODEL_HINT = re.compile(r"\b(SEIRS|SEIR|SEIS|SEI|SIRS|SIR|SIS|SI)\b")


# idm's parameter vocabulary -> the templates' (contact rate c[_g_from_h] carries beta)
_IDM_PARAM = {"beta": "c", "gamma": "nu", "sigma": "sigma", "mu": "mu"}


def _ascii(s: str) -> str:
    s = re.sub(r"[^\x00-\x7F]+", "", str(s)).strip().lower().replace(" ", "_")
    return re.sub(r"_+", "_", s).strip("_")


def _kind(iv: dict) -> str:
    text = " ".join(str(iv.get(k, "")) for k in ("name", "type", "modelCompartment",
                                                 "description"))
    return next((k for k, pat in _IV_KIND if re.search(pat, text, re.I)), "")


def _hint_targets(scenarios: list, kind: str, groups: list) -> tuple[list, bool]:
    """Groups targeted by `kind` according to scenario compartmentHints, and whether a
    hint names the class without a group (= everyone)."""
    targets, everyone = set(), False
    for sc in scenarios:
        for h in sc.get("compartmentHints") or []:
            m = _HINT_RE.match(_ascii_sym(h))
            if m and _HINT_KIND[m.group(1)] == kind:
                if m.group(2) in groups:
                    targets.add(m.group(2))
                elif not m.group(2):
                    everyone = True
    return sorted(targets), everyone


def _ascii_sym(s: str) -> str:
    return re.sub(r"_+", "_", re.sub(r"[^\x00-\x7F]+", "", str(s))).strip("_")


def _structure_question(state: dict) -> str:
    """Natural-language context for the LLM part of the spec (natural history only)."""
    u = state.get("user_input") or {}
    lit = (state.get("lit_for_model_structure") or {}).get("summary", "")
    notes = [sc.get("structuralNotes", "") for sc in state.get("scenarios") or []]
    return "\n".join(filter(None, [
        f"Disease: {u.get('disease', '')}",
        f"Setting: {u.get('setting', '')}; key population: {u.get('key_population', '')}",
        f"Model hint: {u.get('model_hint', '')}" if u.get("model_hint") else "",
        f"Research question: {u.get('questions', '')}" if u.get("questions") else "",
        f"Literature on model structure: {lit}" if lit else "",
        "Scenario structural notes: " + " ".join(n for n in notes if n) if any(notes) else "",
    ]))


def _apply_model_hint(d: dict, hint: str) -> None:
    m = _MODEL_HINT.search(hint or "")
    if not m:
        return
    h = m.group(1)
    d["latent_period"] = h.startswith("SE")
    tail = h[2:] if h.startswith("SE") else h[1:]
    d["recovery"] = {"I": "none", "IS": "susceptible"}.get(tail, "immune")
    d["waning_immunity"] = tail == "IRS"


def spec_from_idm_state(state: dict, use_llm: bool = True) -> ProblemSpec:
    """idm problem-agent output -> ProblemSpec.

    Taken directly from idm (deterministic): disease, transmission route and hosts,
    sub-populations (groups), outcomes needing compartments, interventions with their type
    and target groups (from scenario compartmentHints), imported cases (travel restriction)
    and the compartments the scenarios require. Asked of the LLM (if use_llm): latent
    period, recovery/immunity, waning, carriers, births/deaths, disease mortality, scaling,
    forcing, strains, formalism. An explicit model hint (e.g. "SEIR") overrides the LLM.
    Intervention timing (startDay) is left to idm's scenarios, and `acts_on` is translated
    to template symbols (beta -> c, gamma -> nu)."""
    u = state.get("user_input") or {}
    disease = u.get("disease", "")
    scenarios = state.get("scenarios") or []

    d: dict = {}
    if use_llm:
        llm = parse_question(_structure_question(state)).to_dict()
        keep = ("latent_period", "recovery", "waning_immunity", "carrier", "vital_dynamics",
                "disease_mortality", "transmission_scaling", "forcing", "strains",
                "formalism", "assumptions")
        d = {k: llm[k] for k in keep if k in llm}
    _apply_model_hint(d, u.get("model_hint", ""))

    if _VECTOR_RE.search(disease):
        d.update(transmission="vector", hosts=["human", "mosquito"])
    elif _ZOONOTIC_RE.search(disease):
        d.update(transmission="zoonotic", hosts=["human", "animal"])

    groups = [g for g in dict.fromkeys(_ascii(g) for g in state.get("subpopulations") or [])
              if g]
    outcomes_in = " ".join(state.get("outcomes_of_interest") or []).lower()
    outcomes = [o for o, keys in _OUTCOMES.items() if any(k in outcomes_in for k in keys)]

    ivs, imports = [], False
    for iv in state.get("interventions") or []:
        kind = _kind(iv)
        if kind == "travel_restriction":
            imports = True
            kind = ""
        targets = []
        if kind:
            targets, everyone = _hint_targets(scenarios, kind, groups)
            tg = _ascii(iv.get("targetGroup", ""))
            if not targets and not everyone and tg in groups:
                targets = [tg]
        ivs.append(Intervention(name=iv.get("name", ""),
                                acts_on=_IDM_PARAM.get(iv.get("reducesParam", ""),
                                                       iv.get("reducesParam", "")),
                                form=iv.get("description", ""), kind=kind, targets=targets,
                                effect="reduce" if iv.get("reducesParam") else ""))

    hints = sorted({_ascii_sym(h) for sc in scenarios for h in sc.get("compartmentHints") or []
                    if _ascii_sym(h)})
    if "H" in hints or any(h.startswith("H_") for h in hints):
        outcomes = sorted(set(outcomes) | {"hospitalization"})
    if "D" in hints or any(h.startswith("D_") for h in hints):
        outcomes = sorted(set(outcomes) | {"death"})

    d = {**d, "disease": disease, "groups": groups, "outcomes": outcomes,
         "interventions": [], "imports": imports or d.get("imports", False),
         "required_compartments": hints}
    spec = ProblemSpec.from_dict(d)
    spec.interventions = ivs
    return spec


def problem_structure_agent(state: dict, use_llm: bool = True) -> dict:
    """Structure step of problem formulation: writes state["problem_spec"] and a preview of
    the template selection. Does not touch any idm field."""
    spec = spec_from_idm_state(state, use_llm=use_llm)
    sel = select_for(spec)
    state["problem_spec"] = spec.to_dict()
    state["structure_selection"] = {"template": sel.template, "modifiers": sel.modifiers,
                                    "cost": sel.cost, "gaps": sel.gaps,
                                    "alternatives": sel.alternatives}
    print(f"  cg-idm structure: {sel.template} + {sel.modifiers} (gaps: "
          f"{[g['facet'] for g in sel.gaps] or 'none'})")
    return state


# ---------------------------------------------------------------- ModelSpec -> idm format
_ROLE_NAME = {"susceptible": "Susceptible", "exposed": "Exposed", "infectious": "Infectious",
              "carrier": "Carrier", "recovered": "Recovered", "vaccinated": "Vaccinated",
              "prophylactic": "On prophylaxis", "treated": "Infectious, on treatment",
              "quarantined": "Infectious, quarantined", "hospitalized": "Hospitalized",
              "dead": "Dead (disease)", "partially_susceptible": "Partially susceptible"}
_PREFIX_ROLE = [("I_T", "treated"), ("I_Q", "quarantined"), ("S", "susceptible"),
                ("E", "exposed"), ("I", "infectious"), ("R", "recovered"), ("C", "carrier"),
                ("V", "vaccinated"), ("P", "prophylactic"), ("H", "hospitalized"),
                ("D", "dead")]
_IV_PARAMS = {"vaccination": ("v", "VE"), "prophylaxis": ("prophylaxis_rate", "VE_P"),
              "treatment": ("treatment_rate", "nu_T", "theta_T"),
              "quarantine": ("q_rate", "quarantine_effectiveness")}


def _role(comp: str, roles: dict) -> str:
    if comp in roles:
        return roles[comp]
    return next((r for p, r in _PREFIX_ROLE if comp == p or comp.startswith(p + "_")), "")


def derive_flows(ode: dict) -> list[dict]:
    """Flows from ODEs, one per (from, to) pair. Mass-action rule: a term of dX that contains
    X and appears negated in dY is part of the flow X -> Y (whatever its sign, so expanded
    factors such as (1 - VE) are attributed correctly). Terms left over leave the system
    (to "": deaths) or enter it (from "": births, imports)."""
    terms = {k[1:]: list(sp.Add.make_args(sp.expand(parse_expr(v)))) for k, v in ode.items()}
    pairs: dict[tuple[str, str], sp.Expr] = {}
    for x in list(terms):
        for t in list(terms[x]):
            if sp.Symbol(x) not in t.free_symbols or t not in terms[x]:
                continue
            dest = next((y for y, ys in terms.items() if y != x and -t in ys), None)
            if dest is None:
                continue
            terms[x].remove(t)
            terms[dest].remove(-t)
            pairs[(x, dest)] = pairs.get((x, dest), 0) - t
    for x, xs in terms.items():
        for t in xs:
            key = (x, "") if t.could_extract_minus_sign() else ("", x)
            pairs[key] = pairs.get(key, 0) + (-t if key[1] == "" else t)
    return [{"from": f, "to": to, "rate": sp.sstr(sp.factor_terms(r))}
            for (f, to), r in pairs.items()]


def _initial_conditions(model: ModelSpec, roles: dict, groups: dict, state: dict) -> dict:
    """S = N - I0 - E0, I = I0, E = E0, others 0; with groups, N, I0 and E0 are split
    equally (idm's parameters agent sets group sizes later)."""
    p = state.get("parsed_data") or {}
    n, i0, e0 = int(p.get("population", 0) or 0), int(p.get("I0", 0) or 0), \
        int(p.get("E0", 0) or 0)
    grp_names = sorted({groups.get(c, "") for c in model.compartments}) or [""]
    k = len(grp_names)
    ic = {c: 0 for c in model.compartments}
    for g in grp_names:
        comps = [c for c in model.compartments if groups.get(c, "") == g]
        by_role = {_role(c, roles): c for c in comps}
        has_e = "exposed" in by_role
        if "infectious" in by_role:
            ic[by_role["infectious"]] = i0 // k
        if has_e:
            ic[by_role["exposed"]] = e0 // k
        if "susceptible" in by_role:
            ic[by_role["susceptible"]] = n // k - i0 // k - (e0 // k if has_e else 0)
    return ic


def to_idm_structure(model: ModelSpec, spec: ProblemSpec, issues: list[str],
                     tpl: dict | None, state: dict) -> dict:
    tpl = tpl or {}
    roles, groups = tpl.get("roles", {}), tpl.get("groups", {})
    odes = [f"d{k[1:]}/dt = {v}" for k, v in model.ode.items()]
    compartments = []
    for c in model.compartments:
        role, g = _role(c, roles), groups.get(c, "")
        name = _ROLE_NAME.get(role, c) + (f" ({g})" if g else "")
        compartments.append({"symbol": c, "name": name,
                             "description": f"{name}; role: {role or 'unspecified'}"})
    flows = derive_flows(model.ode)
    mapping = []
    for iv in spec.interventions:
        prefix = {"vaccination": "V", "prophylaxis": "P", "treatment": "I_T",
                  "quarantine": "I_Q"}.get(iv.kind)
        added = [c for c in model.compartments if prefix and
                 (c == prefix or c.startswith(prefix + "_"))]
        params = {p: model.parameters[p] for p in model.parameters
                  if any(p == b or p.startswith(b + "_") for b in _IV_PARAMS.get(iv.kind, ()))}
        if not iv.kind and iv.acts_on:
            eff = next((e for e in tpl.get("parameter_effects", [])
                        if e["intervention"] == iv.name), None)
            params = {p: f"modified by {iv.name}" for p in (eff["acts_on"] if eff else [
                p for p in model.parameters if p == iv.acts_on or p.startswith(iv.acts_on + "_")])}
            params |= {p: model.parameters[p] for p in (eff["parameters"] if eff else [])
                       if p in model.parameters}
        mapping.append({"intervention": iv.name, "compartmentsAdded": added,
                        "paramOverrides": params})
    return {
        "modelType": model.template.replace("+", " + "),
        "justification": model.notes or tpl.get("description", ""),
        "compartments": compartments,
        "flows": flows,
        "transitions": flows,
        "parameters": [{"symbol": s, "description": d} for s, d in model.parameters.items()],
        "interventionMapping": mapping,
        "initialConditions": _initial_conditions(model, roles, groups, state),
        "odes": odes,
        "equations": {o.split("/dt")[0][1:]: o for o in odes},
        "references": tpl.get("references", []),
        "verificationIssues": issues,
    }


def _transmission_type(spec: ProblemSpec) -> dict:
    if spec.transmission == "vector" or (len(spec.hosts) > 1 and spec.transmission != "zoonotic"):
        return {"mode": "vector_borne", "vector": spec.hosts[-1] if len(spec.hosts) > 1
                else "vector", "multiHostODERequired": True}
    if spec.transmission == "zoonotic":
        return {"mode": "zoonotic", "reservoir": "animal", "multiHostODERequired": True}
    return {"mode": "directly_transmitted", "multiHostODERequired": False}


def modal_structure_agent(state: dict, use_llm: bool = True) -> dict:
    """Drop-in replacement for idm's modal_structure_agent."""
    if state.get("problem_spec"):
        spec = ProblemSpec.from_dict(state["problem_spec"])
    else:
        spec = spec_from_idm_state(state, use_llm=use_llm)
    sel = select_for(spec)
    tpl = build(sel)
    question = _structure_question(state)
    model, spec, issues = generate(question, spec=spec,
                                   compose=None if use_llm else False)
    state["model_structure"] = to_idm_structure(model, spec, issues, tpl, state)
    state["required_parameters"] = list(model.parameters)
    state["transmission_type"] = _transmission_type(spec)
    state["_compartment_design"] = {"template": sel.template, "modifiers": sel.modifiers,
                                    "gaps": sel.gaps, "problem_spec": spec.to_dict()}
    print(f"  cg-idm model: {model.template} | {len(model.compartments)} compartments | "
          f"issues: {issues or 'none'}")
    return state


__all__ = ["problem_structure_agent", "modal_structure_agent", "spec_from_idm_state",
           "to_idm_structure", "derive_flows"]
