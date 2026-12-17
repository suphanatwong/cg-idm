"""Ablation conditions for eval/run_eval.py (kept in eval/, outside the cgidm library).

Restored from the 2026-12-02 cgidm/pipeline.py, which had these modes; the library's
pipeline.py was later reset to the plain pipeline and is not changed. Adds "raw".

    raw        LLM direct: question -> LLM -> ODEs, no parse and no repair

`generate(mode=...)` runs the ablation conditions used by eval/run_eval.py. Every mode
parses the same ProblemSpec and ends with the same verify -> repair loop; they differ only in
where the model the LLM starts from comes from:

    llm        LLM only: the LLM writes the model from the question (no template, no modifiers)
    template   LLM + template: closest catalogue template, no modifiers / parameter effects
    modifier   LLM + modifier: the LLM writes the core natural-history model, then the
               deterministic modifiers add births/deaths, interventions, ...
    full       LLM + template + modifier (the cg-idm pipeline)
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import json

from cgidm.catalog import Selection, _plan, build, select, spec_args, spec_features
from cgidm.llm import chat_json
from cgidm.modifiers import MODIFIERS
from cgidm.ontology import FACETS, ROLES, differences, normalize
from cgidm.parse import parse_question
from cgidm.schema import ModelSpec, ProblemSpec
from cgidm.verify import verify

MODES = {"raw": "LLM direct (no parse)", "llm": "LLM only", "guided": "Guided (code builds, LLM renames)", "template": "LLM + template", "modifier": "LLM + modifier",
         "full": "LLM + template + modifier"}


def select_for(spec: ProblemSpec, use_modifiers: bool = True) -> Selection:
    return select(spec_features(spec), groups=spec.groups or None, args=spec_args(spec),
                  use_modifiers=use_modifiers)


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


_RULES = """Rules:
- Every compartment has exactly one ODE keyed "d<compartment>".
- Every symbol in the ODEs is a compartment, a declared parameter, t, or a total N / N_<group>.
- Every flow out of one compartment enters another (except births and deaths).
- Represent each intervention with an explicit parameter; encode start times in the parameter description."""

_JSON = ('Return JSON: {{"compartments": [...], "parameters": {{sym: description}}, '
         '"ode": {{"dX": "expr"}}, "notes": str}}')

_COMPOSE = """You are building a compartmental ODE model. Start from the TEMPLATE and modify it
ONLY as required by the SPEC (add/remove compartments, births/deaths, interventions, assumptions).
""" + _RULES + "\n" + _JSON + """

SPEC:
{spec}

TEMPLATE ({tname}):
{template}

STRUCTURAL GAPS between TEMPLATE and SPEC (change the template to close each one):
{gaps}
"""

# LLM only: the question alone (the SPEC is used by the verifier, not shown to the LLM).
_DIRECT = """You are building a compartmental ODE model for the infectious disease modeling
QUESTION below.
""" + _RULES + "\n" + _JSON + """

QUESTION:
{question}
"""

# LLM + modifier: the LLM writes only what the modifiers cannot add.
_CORE = """You are building the CORE of a compartmental ODE model for the QUESTION below: the
natural history of infection and the transmission terms only.
Leave OUT the following, even if the question asks for them; deterministic code adds them
afterwards:
{omit}
""" + _RULES + """
- Label every compartment with one role from: susceptible, exposed, infectious, carrier,
  recovered.
Return JSON: {{"compartments": [...], "parameters": {{sym: description}},
"ode": {{"dX": "expr"}}, "roles": {{compartment: role}}, "notes": str}}

SPEC:
{spec}

QUESTION:
{question}
"""

_REPAIR = """The model below failed verification. Fix ONLY the listed issues; keep everything else.
Return the same JSON shape.

ISSUES:
{issues}

MODEL:
{model}
"""

# Facets the modifiers can add (MODIFIERS effects): the LLM-written core leaves them out.
_MODIFIER_FACETS = {k for m in MODIFIERS.values() for k in m["effects"]}
_OMIT = {
    "demography": "- births and natural deaths",
    "disease_mortality": "- disease-induced deaths",
    "imports": "- imported infections",
    "interventions": "- interventions that add a compartment (vaccination, prophylaxis, "
                     "treatment, quarantine, newborn vaccination)",
    "outcomes": "- hospitalization and death-count compartments",
    "transmission_scaling": "- density dependence: write frequency-dependent transmission "
                            "(S*I/N)",
    "population_structure": "- splitting the population into groups {groups}: write a "
                            "single homogeneous population",
}


def _model(d: dict) -> ModelSpec:
    """ModelSpec from LLM JSON, tolerating missing keys (the verifier reports them)."""
    return ModelSpec.from_dict({"compartments": d.get("compartments") or [],
                                "parameters": d.get("parameters") or {},
                                "ode": d.get("ode") or {}, "notes": str(d.get("notes", ""))})


def _llm(trace: dict, prompt: str, step: str = "") -> dict:
    """One LLM call, recorded in trace["calls"] for the report's Prompts sheet."""
    trace["llm_calls"] = trace.get("llm_calls", 0) + 1
    call = {"step": step, "prompt": prompt}
    trace.setdefault("calls", []).append(call)
    t0 = time.perf_counter()
    try:
        out = chat_json(prompt)
        call["response"] = out
        return out
    except Exception as e:  # noqa: BLE001
        call["error"] = f"{type(e).__name__}: {e}"
        raise
    finally:
        call["seconds"] = round(time.perf_counter() - t0, 2)


def _guess_role(comp: str) -> str | None:
    return {"S": "susceptible", "E": "exposed", "I": "infectious", "C": "carrier",
            "R": "recovered"}.get(comp[:1])


def _modifier_start(question: str, spec: ProblemSpec, trace: dict) -> tuple[dict, Selection]:
    """LLM + modifier: the LLM writes the core model; the modifiers the spec needs are
    applied to it like to a catalogue template (accepting every modifier)."""
    want = spec_features(spec)
    core_feats = dict(want)
    reset = {f for f in _MODIFIER_FACETS if f != "population_structure"}
    # stratify only splits a directly transmitted population
    if want["transmission_route"] == "direct" and want["population_structure"] == "risk_groups":
        reset.add("population_structure")
    for f in reset:
        core_feats[f] = FACETS[f]["default"]
    omit = [_OMIT[f].format(groups=spec.groups) for f in sorted(reset)
            if want[f] != FACETS[f]["default"] and f in _OMIT]
    rate_ivs = [iv.name for iv in spec.interventions if not iv.kind and iv.acts_on]
    if rate_ivs:
        omit.append(f"- interventions that only change a rate ({', '.join(rate_ivs)}): write "
                    "the rate without them")
    d =_llm(trace, _CORE.format(omit="\n".join(omit) or "- nothing",
                                 spec=json.dumps(spec.to_dict(), indent=2), question=question), "core")
    core = _model(d)
    roles = d.get("roles") if isinstance(d.get("roles"), dict) else {}
    tpl = {"name": "llm_core", "description": "LLM-written core model",
           "features": normalize(core_feats), "accepts_modifiers": list(MODIFIERS),
           "roles": {c: roles.get(c) if roles.get(c) in ROLES else _guess_role(c)
                     for c in core.compartments},
           "references": [], "groups": {}, "compartments": core.compartments,
           "parameters": core.parameters, "ode": core.ode}
    mods, feats = _plan(tpl, want)
    diffs = differences(feats, want)
    args = spec_args(spec)
    sel = Selection(template="llm_core", modifiers=mods, cost=sum(d[3] for d in diffs),
                    gaps=[{"facet": f, "want": w, "have": h, "cost": c} for f, w, h, c in diffs],
                    args={m: args[m] for m in [*mods, "parameter_effects"] if args.get(m)})
    trace["core"] = core.to_dict()
    return tpl, sel


def _verify_repair(model: ModelSpec, spec: ProblemSpec, max_repairs: int, trace: dict,
                   tname: str = "", keep: list | None = None) -> tuple[ModelSpec, ProblemSpec,
                                                                       list[str]]:
    issues = verify(model, spec)
    trace["issues_before_repair"] = issues
    trace["pre_repair_model"] = model.to_dict()
    for _ in range(max_repairs):
        if not issues:
            break
        print(f"  repair: {issues}")
        trace["repairs"] = trace.get("repairs", 0) + 1
        fixed = _llm(trace, _REPAIR.format(issues="\n".join(f"- {i}" for i in issues),
                                           model=json.dumps(model.to_dict(), indent=2)), "repair")
        model = _model(fixed)
        model.template, model.nonconserved = tname, list(keep or [])
        issues = verify(model, spec)
    return model, spec, issues


def generate(question: str, spec: ProblemSpec | None = None, max_repairs: int = 2,
             compose: bool | None = None, mode: str = "full",
             trace: dict | None = None) -> tuple[ModelSpec, ProblemSpec, list[str]]:
    """compose=None: call the LLM only if the built template still has gaps or fails
    verification; True: always; False: never (return the built template as is).
    mode: one of MODES (see the module docstring). `trace`, if given, is filled with what
    happened: start template, gaps, LLM calls, repairs, modifier errors."""
    if mode not in MODES:
        raise ValueError(f"mode must be one of {list(MODES)}")
    trace = {} if trace is None else trace
    trace.update(mode=mode, llm_calls=0, repairs=0, parsed=spec is None, calls=[])
    spec = spec or parse_question(question)

    if mode == "guided":
        return _guided(question, spec, max(max_repairs, 3), trace)

    if mode == "raw":
        # no parse (run_eval passes the gold spec, used only to list verifier issues)
        model = _model(_llm(trace, _DIRECT.format(question=question), "direct"))
        model.template = "none"
        trace.update(start="none", modifiers=[], gaps=[], composed=True)
        return _verify_repair(model, spec, 0, trace, "none")

    if mode == "llm":
        model = _model(_llm(trace, _DIRECT.format(question=question), "direct"))
        model.template = "none"
        trace.update(start="none", modifiers=[], gaps=[], composed=True)
        return _verify_repair(model, spec, max_repairs, trace, "none")

    errors: list[str] = []
    if mode == "modifier":
        base, sel = _modifier_start(question, spec, trace)
        tpl = build(sel, base=base, errors=errors)
    else:
        sel = select_for(spec, use_modifiers=(mode == "full"))
        tpl = build(sel)
    gaps = sel.gaps + [{"facet": e.split(":")[0], "want": "applied",
                        "have": f"modifier failed ({e})"} for e in errors]
    tname = "+".join([sel.template] + [m for m in sel.modifiers
                                       if not any(e.startswith(m + ":") for e in errors)])
    built = ModelSpec.from_dict({**tpl, "template": tname, "notes": tpl.get("description", "")})
    built_issues = verify(built, spec)
    trace.update(start=sel.template, modifiers=sel.modifiers, modifier_errors=errors,
                 gaps=gaps, built=built.to_dict(), built_issues=built_issues)
    if compose is False or (compose is None and not gaps and not built_issues):
        trace["composed"] = False
        return built, spec, built_issues

    trace["composed"] = True
    model = _model(_llm(trace, _COMPOSE.format(
        spec=json.dumps(spec.to_dict(), indent=2), tname=tname,
        template=json.dumps(_for_prompt(tpl), indent=2), gaps=_gaps_text(gaps)), "compose"))
    model.template = tname
    keep = tpl.get("nonconserved", [])        # the template's birth/death symbols (K&R nu)
    model.nonconserved = keep
    return _verify_repair(model, spec, max_repairs, trace, tname, keep)


# ------------------------------------------------------------------ guided mode
# Code does every step it can; the LLM gets only narrow tasks.
#   1. route: the parsed spec, corrected by the question's model names (SI/SIS/SIRS/SEIR)
#      and intervention kinds, selects and builds the reference model (route skill's router)
#   2. one LLM call: rewrite the reference model in the question's symbols and add only
#      the listed missing pieces (thinking off)
#   3. check: check_model (shape, the question's symbols, verifier) + compare_ref (keeps
#      the reference flows, totals per ODE, intervention switch); targeted repair
#   4. keep the candidate with the fewest problems, never one worse than the reference
_ROUTE = Path(__file__).resolve().parent.parent / ".claude/skills/cgidm-model-route/scripts"

_RENAME = """You are given a QUESTION and a REFERENCE MODEL built by code from a published
template that matches it. Write the final model.

Rules:
- Keep every compartment and every term of the reference ODEs (same flows, same totals
  such as N or N_h). Do not add or drop flows except those listed as missing.
- Rename every compartment and parameter to the symbols the question lists, with the same
  meaning. Use only the question's symbols.
- Add each item listed as missing, e.g. an intervention as rate*(1 - eff*Heaviside(t - T)).
- Use plain sympy expressions: * for products, Heaviside(t - T) for a switch.
Return JSON: {{"compartments": [...], "parameters": {{"symbol": "description"}},
"ode": {{"dX": "expression"}}}}

QUESTION:
{question}

{router}
"""

_FIX = """The model below has problems. Fix each one and change nothing else.

PROBLEMS:
{problems}

QUESTION (use its symbols):
{question}

MODEL:
{model}

Return the corrected model as JSON in the same shape."""


def _route_tools():
    if str(_ROUTE) not in sys.path:
        sys.path.insert(0, str(_ROUTE))
    from compare_ref import compare  # noqa: PLC0415
    from route import route  # noqa: PLC0415
    return route, compare


def _check(model_d: dict, question: str, ref: dict, compare) -> list[str]:
    """check_model.py (as the skill's hook runs it) + compare_ref problems, one per item."""
    import re  # noqa: PLC0415
    import subprocess  # noqa: PLC0415
    import tempfile  # noqa: PLC0415
    with tempfile.TemporaryDirectory() as td:
        mp, qp = Path(td) / "model.json", Path(td) / "question.md"
        mp.write_text(json.dumps(model_d))
        qp.write_text(question)
        out = subprocess.run([sys.executable, str(_ROUTE / "check_model.py"), str(mp),
                              "--question", str(qp)], capture_output=True, text=True,
                             timeout=120).stdout
    probs = [] if out.strip().startswith("PASS") else \
        [x.strip() for x in re.split(r"\n\s*\d+\. ", "\n" + out) if x.strip()]
    try:
        probs += compare(model_d, ref)
    except Exception as e:  # noqa: BLE001
        probs.append(f"comparison with the reference failed: {e}")
    return probs


def _guided(question: str, spec: ProblemSpec, max_repairs: int, trace: dict):
    from cgidm import llm  # noqa: PLC0415
    route, compare = _route_tools()
    text, info = route(spec.to_dict(), question)
    router = "\n".join(x for x in text.splitlines() if not x.startswith("NEXT:"))
    router = router.replace("spec.json", "the parsed question")
    tname = "+".join([info["template"]] + list(info["modifiers"]))
    ref_model = ModelSpec.from_dict({**info["model"], "template": tname})
    trace.update(start=info["template"], modifiers=info["modifiers"], gaps=[],
                 built=info["model"], router=router, composed=True,
                 interventions_to_add=info["interventions_to_add"])

    old_think = llm.THINK
    llm.THINK = "false"                       # short, narrow calls: no long thinking
    try:
        cands = [(len(_check(info["model"], question, info, compare)), ref_model)]
        d = _llm(trace, _RENAME.format(question=question.strip(), router=router), "rename")
        model = _model(d)
        model.template = tname
        probs = _check(model.to_dict(), question, info, compare)
        trace["issues_before_repair"] = probs
        trace["pre_repair_model"] = model.to_dict()
        cands.append((len(probs), model))
        for _ in range(max_repairs):
            if not probs:
                break
            trace["repairs"] = trace.get("repairs", 0) + 1
            print(f"  guided repair: {probs[:3]}")
            d = _llm(trace, _FIX.format(problems="\n".join(f"- {p}" for p in probs),
                                        question=question.strip(),
                                        model=json.dumps(model.to_dict(), indent=1)), "repair")
            model = _model(d)
            model.template = tname
            probs = _check(model.to_dict(), question, info, compare)
            cands.append((len(probs), model))
    finally:
        llm.THINK = old_think
    # fewest problems wins; on a tie the later (more repaired) candidate
    best_n, best = min(reversed(cands), key=lambda c: c[0])
    trace["guided_problems"] = [c[0] for c in cands]
    trace["picked"] = "reference" if best is ref_model else "llm"
    return best, spec, verify(best, spec)
