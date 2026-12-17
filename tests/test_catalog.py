import json
from pathlib import Path

import pytest
import sympy as sp

from cgidm.catalog import Selection, build, candidates, load_catalog, select, spec_features
from cgidm.modifiers import MODIFIERS
from cgidm.ontology import ROLES
from cgidm.pipeline import build_template, select_for
from cgidm.schema import Intervention, ModelSpec, ProblemSpec
from cgidm.verify import check_conservation, check_ode_coverage, check_symbols, parse_expr, verify

CAT = load_catalog()
KR = load_catalog("keeling_rohani")


# ---------------------------------------------------------------- knowledge base integrity
@pytest.mark.parametrize("tid", CAT)
def test_card_metadata(tid):
    t = CAT[tid]
    assert t["description"] and t["references"]
    assert all(r["citation"] and r["link"].startswith("https://") for r in t["references"])
    assert set(t["roles"]) == set(t["compartments"] or [])
    assert set(t["roles"].values()) <= ROLES
    assert set(t["accepts_modifiers"]) <= set(MODIFIERS)


@pytest.mark.parametrize("tid", [k for k, t in CAT.items() if t["ode"]])
def test_card_ode_verifies(tid):
    t = CAT[tid]
    m = ModelSpec.from_dict(t)
    issues = check_ode_coverage(m) + check_symbols(m)
    if "conservation" not in t.get("verify_skip", []):
        issues += check_conservation(m)
    assert issues == []


def test_keeling_rohani_complete():
    expected = {2: 7, 3: 5, 4: 4, 5: 4, 6: 6, 7: 8, 8: 4}
    progs = [t["program"] for t in KR.values()]
    for ch, count in expected.items():
        assert sorted(p for p in progs if p.startswith(f"{ch}.")) == \
            [f"{ch}.{i}" for i in range(1, count + 1)]


# ---------------------------------------------------------------- K&R = the book website
WEBSITE = json.loads((Path(__file__).parent.parent / "scripts"
                      / "keeling_rohani_website.json").read_text())["programs"]


@pytest.mark.parametrize("tid", KR)
def test_keeling_rohani_matches_website(tid):
    """Title, requirements, units and parameter table are the page's, verbatim; every
    parameter's description is the page's (for an indexed parameter, its family's row) or
    says where else it comes from."""
    t, web = KR[tid], WEBSITE[KR[tid]["program"]]
    assert t["title"] == web["title"]
    assert t["parameter_table"] == web["parameters"]
    assert t["units"] == web["units"]
    assert t["constraints"] == ([web["requirements"]] if web["requirements"] else [])
    rows = {r["description"] for r in web["parameters"]}
    for sym, desc in t["parameters"].items():
        assert (desc in rows or desc.split(" (this parameter: ")[0] in rows
                or "parameter table" in desc), (sym, desc)


@pytest.mark.parametrize("tid", [k for k, t in KR.items() if t.get("nonconserved")])
def test_nonconserved_declares_births_and_deaths(tid):
    """K&R births/deaths (nu, m, K, ...) are declared, and are what makes flows balance."""
    t = KR[tid]
    m = ModelSpec.from_dict(t)
    assert set(t["nonconserved"]) <= set(t["parameters"])
    if "conservation" not in t["verify_skip"]:
        assert check_conservation(m) == []
        if any(p in t["nonconserved"] for p in ("nu", "nu_1", "nu_H", "m", "K", "delta")):
            assert check_conservation(ModelSpec.from_dict({**t, "nonconserved": []}))


# ---------------------------------------------------------------- aliases are exact
@pytest.mark.parametrize("tid", [k for k, t in CAT.items() if "equivalent_to" in t])
def test_equivalent_to_is_exact(tid):
    """basic template + modifiers, rewritten in the source's notation == the source model."""
    alias = CAT[tid]
    eq = alias["equivalent_to"]
    built = build(Selection(eq["template"], eq["modifiers"], 0))
    subs = {sp.Symbol(k): parse_expr(v) for k, v in eq["symbols"].items()}
    rename = eq.get("compartments", {})
    subs.update({sp.Symbol(k): sp.Symbol(v) for k, v in rename.items()})
    assert [rename.get(c, c) for c in built["compartments"]] == alias["compartments"]
    for c in built["compartments"]:
        ours = parse_expr(built["ode"]["d" + c]).subs(subs, simultaneous=True)
        theirs = parse_expr(alias["ode"]["d" + rename.get(c, c)])
        assert sp.simplify(ours - theirs) == 0, c
    # and selecting by the alias's features finds that combination and cites the alias
    sel = select(alias["features"])
    assert (sel.template, set(sel.modifiers), sel.cost) == \
        (eq["template"], set(eq["modifiers"]), 0)
    assert tid in build(sel)["equivalent_published"]


# ---------------------------------------------------------------- selection
@pytest.mark.parametrize("tid", candidates())
def test_every_candidate_selectable(tid):
    """Asking for a template's own features costs 0 and returns it (or a template with the
    same features)."""
    sel = select(CAT[tid]["features"])
    assert sel.cost == 0 and sel.modifiers == []
    assert sel.template == tid or CAT[sel.template]["features"] == CAT[tid]["features"]


def test_gaps_reported():
    # age-structured SIS: no template has it, nearest is reported with the gap
    sel = select({"infection_outcome": "SIS", "population_structure": "age"})
    assert sel.cost > 0
    assert {g["facet"] for g in sel.gaps} <= {"infection_outcome", "population_structure",
                                              "demography"}


def test_spec_examples():
    def pick(**kw):
        s = select_for(ProblemSpec(disease="x", **kw))
        return s.template, s.modifiers, s.cost
    assert pick() == ("basic/sir", [], 0)
    assert pick(latent_period=True, vital_dynamics=True) == ("basic/seir", ["vital"], 0)
    vector = dict(transmission="vector", hosts=["human", "mosquito"], vital_dynamics=True)
    assert pick(recovery="susceptible", **vector) == ("basic/vector_host", ["vital"], 0)
    assert pick(transmission_scaling="density", **vector) == \
        ("keeling_rohani/program_4_4", [], 0)      # humans recover with immunity
    assert pick(population_structure="age", vital_dynamics=True) == \
        ("keeling_rohani/program_3_3", [], 0)
    assert pick(vital_dynamics=True, forcing=["seasonal"]) == \
        ("keeling_rohani/program_5_1", [], 0)
    assert pick(vital_dynamics=True, formalism="gillespie") == \
        ("keeling_rohani/program_6_4", [], 0)
    # K&R 8.1 is density-dependent (beta*S*I), so a frequency-dependent spec gets the
    # basic SIR with the newborn-vaccination modifier; a density spec still gets K&R 8.1
    assert pick(vital_dynamics=True, interventions=[
        Intervention("vaccination", kind="newborn_vaccination")]) == \
        ("basic/sir", ["vital", "newborn_vaccination"], 0)
    assert pick(vital_dynamics=True, transmission_scaling="density", interventions=[
        Intervention("vaccination", kind="newborn_vaccination")]) == \
        ("keeling_rohani/program_8_1", [], 0)
    assert pick(strains=2, vital_dynamics=True)[0] == "keeling_rohani/program_4_1"


@pytest.mark.parametrize("latent", [False, True])
@pytest.mark.parametrize("recovery", [None, "none", "susceptible", "immune"])
@pytest.mark.parametrize("waning", [False, True])
@pytest.mark.parametrize("vital", [False, True])
@pytest.mark.parametrize("carrier", [False, True])
@pytest.mark.parametrize("mortality", [False, True])
@pytest.mark.parametrize("scaling", ["frequency", "density"])
def test_basic_combinations_build_and_verify(latent, recovery, waning, vital, carrier,
                                             mortality, scaling):
    spec = ProblemSpec(disease="x", latent_period=latent, recovery=recovery,
                       waning_immunity=waning, vital_dynamics=vital, carrier=carrier,
                       disease_mortality=mortality, transmission_scaling=scaling)
    sel = select_for(spec)
    tpl = build(sel)
    assert verify(ModelSpec.from_dict(tpl), spec) == []
    assert tpl["features"] == {**spec_features(spec), **{
        g["facet"]: g["have"] for g in sel.gaps}}


def test_vital_vector_host_per_group():
    spec = ProblemSpec(disease="malaria", transmission="vector", hosts=["human", "mosquito"],
                       vital_dynamics=True, recovery="susceptible")
    tpl = build_template(spec)
    assert {"f_h", "mu_h", "f_v", "mu_v"} <= set(tpl["parameters"])
    assert tpl["ode"]["dS_v"].startswith("f_v*N_v")
    assert verify(ModelSpec.from_dict(tpl), spec) == []


def test_modifier_metadata_merged():
    tpl = build_template(ProblemSpec(disease="x", vital_dynamics=True))
    assert MODIFIERS["vital"]["references"][0] in tpl["references"]
    assert MODIFIERS["vital"]["description"] in tpl["description"]
    assert tpl["features"]["demography"] == "births_deaths"


# ---------------------------------------------------------------- deterministic modifiers
STRUCTURAL_KINDS = ["vaccination", "prophylaxis", "treatment", "quarantine"]


@pytest.mark.parametrize("base", [dict(), dict(latent_period=True), dict(recovery="susceptible"),
                                  dict(recovery="none"), dict(carrier=True),
                                  dict(waning_immunity=True),
                                  dict(transmission="vector", hosts=["human", "mosquito"],
                                       recovery="susceptible")])
@pytest.mark.parametrize("groups", [[], ["a", "b"]])
@pytest.mark.parametrize("extra", [
    {"interventions": [Intervention(k, kind=k)]} for k in STRUCTURAL_KINDS] + [
    {"outcomes": ["hospitalization"]}, {"outcomes": ["death"]}, {"imports": True},
    {"vital_dynamics": True, "disease_mortality": True},
    {"interventions": [Intervention(k, kind=k) for k in STRUCTURAL_KINDS],
     "outcomes": ["hospitalization", "death"], "imports": True, "vital_dynamics": True}])
def test_modifier_combinations_verify(base, groups, extra):
    if groups and base.get("transmission") == "vector":
        pytest.skip("stratify applies to direct transmission only")
    spec = ProblemSpec(disease="x", groups=groups, **base, **extra)
    sel = select_for(spec)
    assert sel.gaps == [], sel.gaps
    tpl = build(sel)
    assert verify(ModelSpec.from_dict(tpl), spec) == []
    assert set(tpl["roles"]) == set(tpl["compartments"])


def test_targeted_intervention_only_in_target_group():
    spec = ProblemSpec(disease="x", groups=["a", "b"],
                       interventions=[Intervention("vax", kind="vaccination", targets=["a"])])
    tpl = build_template(spec)
    assert "V_a" in tpl["compartments"] and "V_b" not in tpl["compartments"]
    assert "v_a" in tpl["parameters"] and "v_b" not in tpl["parameters"]


def test_stratified_force_of_infection_mixes_groups():
    tpl = build_template(ProblemSpec(disease="x", groups=["a", "b"]))
    ode = tpl["ode"]["dS_a"]
    for sym in ("c_a_from_a", "c_a_from_b", "I_a", "I_b", "N_a", "N_b"):
        assert sym in ode
    assert "c" not in tpl["parameters"]


def test_treatment_reduces_infectiousness_and_recovers():
    tpl = build_template(ProblemSpec(disease="x", interventions=[
        Intervention("t", kind="treatment")]))
    assert "theta_T*I_T" in tpl["ode"]["dS"]
    assert "I_T*nu_T" in tpl["ode"]["dR"]


def test_tidy_preserves_equations():
    """tidy() asserts equality itself; this exercises it on the largest combination."""
    spec = ProblemSpec(disease="x", latent_period=True, groups=["a", "b", "c"],
                       interventions=[Intervention(k, kind=k) for k in STRUCTURAL_KINDS],
                       outcomes=["hospitalization", "death"], vital_dynamics=True)
    assert verify(ModelSpec.from_dict(build_template(spec)), spec) == []


# ---------------------------------------------------------------- parameter effects
def _malaria(*ivs):
    return ProblemSpec(disease="malaria", transmission="vector", hosts=["human", "mosquito"],
                       vital_dynamics=True, recovery="susceptible", interventions=list(ivs))


def _check(spec):
    tpl = build_template(spec)
    return tpl, verify(ModelSpec.from_dict(tpl), spec)


def test_bed_net_plus_insecticide():
    """Two non-structural interventions: no gap, no LLM needed, both in the ODEs."""
    spec = _malaria(Intervention("bed net", acts_on="a"),
                    Intervention("insecticide spraying", acts_on="mu_v", effect="increase"))
    assert select_for(spec).gaps == []
    tpl, issues = _check(spec)
    assert issues == []
    c, mu = sp.Symbol("a"), sp.Symbol("mu_v")
    eff, delta = sp.Symbol("eff_bed_net"), sp.Symbol("delta_insecticide_spraying")
    base = load_catalog()["basic/vector_host"]
    # dI_v = base card with a -> a*(1 - eff), plus deaths at the raised rate
    got = parse_expr(tpl["ode"]["dI_v"])
    want = (parse_expr(base["ode"]["dI_v"]).xreplace({c: c * (1 - eff)})
            - (mu + delta) * sp.Symbol("I_v"))
    assert sp.simplify(got - want) == 0
    assert [e["intervention"] for e in tpl["parameter_effects"]] == ["bed net",
                                                                     "insecticide spraying"]


def test_effects_on_same_parameter_multiply_and_start_times():
    spec = _malaria(Intervention("bed net", acts_on="a", start=250),
                    Intervention("irs", acts_on="a", start=300),
                    Intervention("larvicide", acts_on="mu_v", form="+kill_rate"))
    tpl, issues = _check(spec)
    assert issues == []
    ode = tpl["ode"]["dS_h"]
    assert ("a*(1 - eff_bed_net*Heaviside(t - 250))*(1 - eff_irs*Heaviside(t - 300))"
            in ode)
    assert "(mu_v + kill_rate)*S_v" in tpl["ode"]["dS_v"]


def test_effect_form_as_written():
    spec = _malaria(Intervention("bed net", acts_on="a", form="*(1-net_eff)",
                                 start=100))
    tpl, issues = _check(spec)
    assert issues == [] and "net_eff" in tpl["parameters"]
    assert "a*(1 - net_eff*Heaviside(t - 100))" in tpl["ode"]["dI_h"]


def test_effect_targets_groups():
    spec = ProblemSpec(disease="x", groups=["a", "b"],
                       interventions=[Intervention("masks", acts_on="c", targets=["a"])])
    tpl, issues = _check(spec)
    assert issues == []
    assert "eff_masks" in tpl["ode"]["dS_a"] and "eff_masks" not in tpl["ode"]["dS_b"]


def test_unappliable_effect_is_flagged():
    """Unknown parameter: skipped by the operator, reported by the verifier (-> compose)."""
    spec = _malaria(Intervention("bed net", acts_on="beta"))
    tpl, issues = _check(spec)
    assert tpl["parameter_effects_skipped"] == ["bed net"]
    assert any("not a parameter" in i for i in issues)


def test_baseline_does_not_count_as_intervention():
    """The parameter existing is not enough: the unmodified template is flagged."""
    spec = _malaria(Intervention("bed net", acts_on="a"))
    base = load_catalog()["basic/vector_host"]
    assert any("does not change" in i for i in verify(ModelSpec.from_dict(base), spec))


# ---------------------------------------------------------------- newborn vaccination
MEASLES_QUESTION = (
    "Conduct a SEIR compartmental model of measles with births and deaths. Assume the vaccine "
    "is 100% effective for all who receive it, there is no waning immunity, and vaccination "
    "occurs prior to entry into the simulated population.")
MEASLES_SPEC = {
    "disease": "measles", "transmission": "direct", "hosts": ["human"],
    "vital_dynamics": True, "latent_period": True, "waning_immunity": False,
    "interventions": [{"name": "vaccination", "acts_on": "f", "start": None,
                       "form": "fraction pv of births enter R",
                       "kind": "newborn_vaccination"}],
    "assumptions": {"vaccine_efficacy": 1.0, "vaccination_timing": "before entry"}}


def test_newborn_vaccination_measles_needs_no_llm():
    """The measles eval spec is built deterministically: births f*N*(1 - pv) into S,
    pv*f*N into R (K&R 8.1 with a latent class)."""
    spec = ProblemSpec.from_dict(MEASLES_SPEC)
    sel = select_for(spec)
    assert (sel.template, sel.modifiers, sel.cost, sel.gaps) == \
        ("basic/seir", ["vital", "newborn_vaccination"], 0, [])
    tpl = build_template(spec)
    assert verify(ModelSpec.from_dict(tpl), spec) == []
    f, N, pv = sp.symbols("f N pv")
    assert sp.simplify(parse_expr(tpl["ode"]["dR"]) - parse_expr("nu*I - mu*R") - pv * f * N) == 0
    assert "f*N*(1 - pv)" in tpl["ode"]["dS"]


def test_newborn_vaccination_without_recovered_class():
    """SIS has no R: vaccinated newborns go to a new V with natural deaths; targets kept."""
    spec = ProblemSpec(disease="x", vital_dynamics=True, recovery="susceptible",
                       groups=["a", "b"],
                       interventions=[Intervention("v", kind="newborn_vaccination",
                                                   targets=["a"])])
    tpl = build_template(spec)
    assert verify(ModelSpec.from_dict(tpl), spec) == []
    assert "V_a" in tpl["compartments"] and "V_b" not in tpl["compartments"]
    assert sp.simplify(parse_expr(tpl["ode"]["dV_a"])
                       - parse_expr("pv_a*f_a*N_a - mu_a*V_a")) == 0


def test_intervention_gap_outweighs_latent_gap():
    """An intervention the LLM would have to invent (4) costs more than adding E (3): the
    published random-vaccination model is preferred to a bare SEIR."""
    sel = select({"latent_period": True, "demography": "births_deaths",
                  "interventions": ["random_vaccination"]})
    assert (sel.template, sel.cost) == ("keeling_rohani/program_8_2", 3)
    assert [g["facet"] for g in sel.gaps] == ["latent_period"]


# ---------------------------------------------------------------- parse keyword check
def test_check_interventions_adds_and_corrects():
    from cgidm.parse import check_interventions
    q = MEASLES_QUESTION
    added = check_interventions(q, ProblemSpec(disease="measles"))
    assert [(i.kind, i.acts_on) for i in added.interventions] == [("newborn_vaccination", "f")]
    fixed = check_interventions(q, ProblemSpec(disease="measles", interventions=[
        Intervention("vaccination", kind="vaccination")]))
    assert [i.kind for i in fixed.interventions] == ["newborn_vaccination"]
    many = check_interventions("flu with antiviral treatment, isolation of cases and pulse "
                               "vaccination every 2 years", ProblemSpec(disease="flu"))
    assert [i.kind for i in many.interventions] == ["pulse_vaccination", "treatment",
                                                    "quarantine"]
    assert check_interventions("malaria with bed nets", ProblemSpec(disease="m")) \
        .interventions == []
