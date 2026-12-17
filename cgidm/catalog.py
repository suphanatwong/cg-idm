"""Template catalogue and selection.

Every template, from any source folder under cgidm/templates/ (basic/, keeling_rohani/, ...),
is a JSON "model card" described in the ontology's vocabulary (cgidm/ontology.py):

    name, description, references          what it is and where it comes from
    features    {facet: value}             what structure it has (selection key)
    roles       {compartment: role}        what each compartment means (used by modifiers)
    accepts_modifiers [...]                which modifiers may be applied to it
    equivalent_to {template, modifiers, symbols, compartments}
                                           optional: this model IS that basic template plus
                                           those modifiers (an alias, not a separate candidate)
    compartments, parameters, ode          the structure itself (ModelSpec format)
    constraints, defaults, events, notes, verify_skip, ...   optional, source-specific

Selection turns the ProblemSpec into the same facets, then searches every template x the
modifiers that template accepts, scoring the remaining facet differences by weight. The
lowest-cost combination wins (ties: fewer modifiers, then template id). The differences that
remain are returned as `gaps` and passed to the compose prompt as explicit instructions.
"""
from __future__ import annotations

import copy
import json
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from pathlib import Path

from .modifiers import (MODIFIERS, apply_modifier, apply_parameter_effects, applicable,
                        effect_applied, tidy, wanted)
from .ontology import FACETS, differences, normalize
from .schema import ProblemSpec

TEMPLATE_DIR = Path(__file__).parent / "templates"


@lru_cache(maxsize=None)
def _load() -> dict[str, dict]:
    out = {}
    for p in sorted(TEMPLATE_DIR.glob("*/*.json")):
        t = json.loads(p.read_text())
        t["id"] = f"{p.parent.name}/{p.stem}"
        t["source"] = p.parent.name
        t["features"] = normalize(t.get("features"))
        out[t["id"]] = t
    return out


def load_catalog(source: str | None = None) -> dict[str, dict]:
    """All templates (or those of one source), keyed by id, e.g. "basic/sir"."""
    return {k: copy.deepcopy(v) for k, v in _load().items()
            if source is None or v["source"] == source}


def candidates() -> dict[str, dict]:
    """Templates selection can return: has ODEs and is not an alias of another template."""
    return {k: v for k, v in load_catalog().items()
            if v.get("ode") and "equivalent_to" not in v}


def spec_features(p: ProblemSpec) -> dict:
    """ProblemSpec -> ontology facets."""
    recovery = p.recovery or "immune"
    outcome = {"none": "SI", "susceptible": "SIS"}.get(
        recovery, "SIRS" if p.waning_immunity else "SIR")
    structure = p.population_structure
    if structure == "homogeneous" and len(p.groups) > 1:
        structure = "risk_groups"
    outcomes = sorted(set(p.outcomes) & set(FACETS["outcomes"]["values"]))
    return normalize({
        "formalism": p.formalism,
        "infection_outcome": outcome,
        "latent_period": bool(p.latent_period),
        "carrier": p.carrier,
        "transmission_route": "vector" if p.transmission == "vector" or len(p.hosts) > 1
                              else "direct",
        "transmission_scaling": p.transmission_scaling,
        "forcing": list(p.forcing),
        "imports": p.imports,
        "demography": "births_deaths" if p.vital_dynamics else "closed",
        "disease_mortality": p.disease_mortality or "death" in outcomes,
        "population_structure": structure,
        "strains": "multi" if p.strains > 1 else "single",
        "interventions": sorted({iv.kind for iv in p.interventions
                                 if iv.kind in FACETS["interventions"]["values"]}),
        "outcomes": outcomes,
    })


def spec_args(p: ProblemSpec) -> dict:
    """Arguments for modifiers that need them: the groups to stratify by, for each
    compartment-adding intervention the groups it targets ([] = all), and the
    non-structural interventions (kind "") whose parameter effects build() applies."""
    args = {"stratify": {"groups": list(p.groups)}}
    for kind in ("vaccination", "prophylaxis", "treatment", "quarantine",
                 "newborn_vaccination"):
        targets = sorted({g for iv in p.interventions if iv.kind == kind for g in iv.targets
                          if g in p.groups})
        everyone = any(iv.kind == kind and not iv.targets for iv in p.interventions)
        args[kind] = {"groups": [] if everyone else targets}
    args["parameter_effects"] = [asdict(iv) for iv in p.interventions
                                 if not iv.kind and iv.acts_on]
    return args


@dataclass
class Selection:
    template: str
    modifiers: list[str]
    cost: int
    gaps: list[dict] = field(default_factory=list)   # facet, want, have, cost
    alternatives: list[dict] = field(default_factory=list)
    args: dict = field(default_factory=dict)          # modifier -> arguments


def _plan(t: dict, want: dict, use_modifiers: bool = True) -> tuple[list[str], dict]:
    """Apply, in MODIFIERS order, every accepted modifier whose effect the target wants."""
    feats, mods = dict(t["features"]), []
    accepts = t.get("accepts_modifiers", []) if use_modifiers else []
    for name, mod in MODIFIERS.items():
        if applicable(feats, name, accepts) and wanted(feats, want, mod["effects"]):
            feats = effect_applied(feats, mod["effects"])
            mods.append(name)
    return mods, feats


def select(want: dict, n_alternatives: int = 3, groups: list[str] | None = None,
           args: dict | None = None, use_modifiers: bool = True) -> Selection:
    """Best template + modifiers for the target facets `want`.

    `groups`: named sub-populations the problem needs. A template that is already
    stratified into fixed groups of its own (e.g. K&R 3.1's H/L) does not provide them, so it
    is charged the population_structure weight.

    `use_modifiers=False` (ablation): templates only, no structural modifiers and no
    parameter effects."""
    want = normalize(want)
    ranked = []
    for tid, t in candidates().items():
        mods, feats = _plan(t, want, use_modifiers)
        diffs = differences(feats, want)
        if (groups and t["features"]["population_structure"] != "homogeneous"
                and "stratify" not in mods):
            diffs.append(("population_structure", f"groups {groups}",
                          "fixed groups of its own", FACETS["population_structure"]["weight"]))
        ranked.append((sum(d[3] for d in diffs), len(mods), tid, mods, diffs))
    ranked.sort(key=lambda r: r[:3])
    cost, _, tid, mods, diffs = ranked[0]
    return Selection(
        template=tid, modifiers=mods, cost=cost,
        gaps=[{"facet": f, "want": w, "have": h, "cost": c} for f, w, h, c in diffs],
        alternatives=[{"template": r[2], "modifiers": r[3], "cost": r[0]}
                      for r in ranked[1:1 + n_alternatives]],
        args={m: (args or {})[m] for m in [*mods, "parameter_effects"]
              if (args or {}).get(m) and (use_modifiers or m != "parameter_effects")})


def build(sel: Selection, base: dict | None = None, errors: list | None = None) -> dict:
    """The selected template with its modifiers applied. If a published model is known to
    be exactly this combination (an `equivalent_to` alias), its references are attached.
    Non-structural interventions (sel.args["parameter_effects"]) are applied last, as
    changes to the parameters they act on.

    `base`: start from this template dict instead of the catalogue's sel.template (the
    LLM + modifier ablation, where the LLM writes the core model). `errors`: if given, a
    modifier that raises is skipped and "<name>: <error>" is appended instead of raising."""
    t = copy.deepcopy(base) if base is not None else load_catalog()[sel.template]
    t.setdefault("groups", {})
    t.setdefault("references", [])
    applied = []
    for name in sel.modifiers:
        try:
            t = apply_modifier(t, name, sel.args.get(name))
            applied.append(name)
        except Exception as e:  # noqa: BLE001
            if errors is None:
                raise
            errors.append(f"{name}: {e}")
    if {"stratify", "vaccination", "prophylaxis", "treatment", "quarantine"} & set(applied):
        t = tidy(t)
    if sel.args.get("parameter_effects"):
        try:
            t = apply_parameter_effects(t, sel.args["parameter_effects"])
        except Exception as e:  # noqa: BLE001
            if errors is None:
                raise
            errors.append(f"parameter_effects: {e}")
    if base is not None:
        return t
    for alias in load_catalog().values():
        eq = alias.get("equivalent_to")
        if eq and eq["template"] == sel.template and set(eq["modifiers"]) == set(sel.modifiers):
            t.setdefault("equivalent_published", []).append(alias["id"])
            t["references"] += [r for r in alias["references"] if r not in t["references"]]
    return t
