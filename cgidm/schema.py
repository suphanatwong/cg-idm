"""Data contracts. ModelSpec matches the appendix output format:
{"compartments": [...], "parameters": {sym: desc}, "ode": {"dX": "expr"}}"""
from __future__ import annotations

from dataclasses import MISSING, asdict, dataclass, field, fields
from typing import Any


def _known(cls, d: dict) -> dict:
    """Keep only cls's fields; drop nulls for fields that have a default; record the rest."""
    names = {f.name: f for f in fields(cls)}
    out = {k: v for k, v in d.items() if k in names
           and not (v is None and (names[k].default is not MISSING
                                   or names[k].default_factory is not MISSING)
                    and names[k].default is not None)}
    extra = {k: v for k, v in d.items() if k not in names}
    if extra and "assumptions" in names:
        a = out.get("assumptions") if isinstance(out.get("assumptions"), dict) else {}
        out["assumptions"] = {**a, "ignored_fields": extra}
    return out


# Allowed values of ProblemSpec's enumerated fields (the parse prompt's vocabulary)
_CHOICES = {
    "transmission": {"direct", "vector", "zoonotic", "sexual"},
    "recovery": {"none", "susceptible", "immune", None},
    "transmission_scaling": {"frequency", "density"},
    "population_structure": {"homogeneous", "risk_groups", "age", "metapopulation", "lattice",
                             "network", "spatial"},
    "formalism": {"ode", "ode+events", "sde", "gillespie", "tau_leap", "individual_based",
                  "network", "cellular_automaton"},
}
_MULTI = {"forcing": {"seasonal", "term_time", "seasonal_births"},
          "outcomes": {"hospitalization", "death"}}


@dataclass
class Intervention:
    name: str
    acts_on: str = ""          # parameter it modifies, e.g. "c" or "f" (entry)
    form: str = ""             # e.g. "*(1-mask_eff)", "+kill_rate", "births into R"
    start: float | None = None # time step it starts; None = from t=0
    kind: str = ""             # ontology intervention type, e.g. "vaccination", "quarantine"
    targets: list[str] = field(default_factory=list)  # groups it targets; [] = everyone
    effect: str = ""           # kind "" only: "reduce" (default) or "increase" acts_on


@dataclass
class ProblemSpec:
    disease: str
    transmission: str = "direct"            # direct | vector | zoonotic | sexual
    hosts: list[str] = field(default_factory=lambda: ["human"])
    vital_dynamics: bool = False
    latent_period: bool | None = None       # None = let template/LLM decide
    waning_immunity: bool = False
    recovery: str | None = None             # none (SI) | susceptible (SIS) | immune (SIR); None = immune
    carrier: bool = False                   # chronic carrier class C after acute infection
    disease_mortality: bool = False         # infection-induced deaths
    transmission_scaling: str = "frequency" # frequency (S*I/N) | density (S*I)
    population_structure: str = "homogeneous"  # risk_groups | age | metapopulation | lattice | network | spatial
    strains: int = 1                        # number of pathogen strains
    forcing: list[str] = field(default_factory=list)  # seasonal | term_time | seasonal_births
    imports: bool = False                   # infection imported from outside
    formalism: str = "ode"                  # ode | ode+events | sde | gillespie | tau_leap | ...
    groups: list[str] = field(default_factory=list)   # sub-populations, e.g. ["prisoner", "staff"]
    outcomes: list[str] = field(default_factory=list) # hospitalization | death (need compartments)
    required_compartments: list[str] = field(default_factory=list)  # names the model must have
    interventions: list[Intervention] = field(default_factory=list)
    assumptions: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, d: dict) -> "ProblemSpec":
        """Tolerant of LLM output: unknown keys are kept in assumptions["ignored_fields"]
        instead of raising, and null values fall back to the field default."""
        # small models sometimes wrap the spec: {"ProblemSpec": {...}} / {"spec": {...}}
        names = set(cls.__dataclass_fields__)
        if isinstance(d, dict) and not names & set(d):
            inner = [v for v in d.values() if isinstance(v, dict) and names & set(v)]
            if len(inner) == 1:
                d = inner[0]
        d = _known(cls, d)
        # small models write booleans/ints as strings ("true", "2"); coerce by field type
        for f in fields(cls):
            v = d.get(f.name)
            if isinstance(v, str) and f.type in ("bool", "bool | None"):
                b = {"true": True, "yes": True, "false": False, "no": False}.get(v.strip().lower())
                if b is None:
                    d.pop(f.name)          # unreadable -> field default
                else:
                    d[f.name] = b
            elif f.type == "int" and not isinstance(v, int) and v is not None:
                try:
                    d[f.name] = int(float(v))
                except (TypeError, ValueError):
                    d.pop(f.name)
        # values outside the vocabulary ("two sexes", "none") -> field default, recorded
        bad = {}
        for name, ok in _CHOICES.items():
            v = d.get(name)
            if name in d and (v.strip().lower() if isinstance(v, str) else v) not in ok:
                bad[name] = d.pop(name)
            elif isinstance(v, str):
                d[name] = v.strip().lower()
        for name, ok in _MULTI.items():
            v = d.get(name)
            if name in d:
                vals = v if isinstance(v, list) else [v]
                d[name] = [x for x in vals if x in ok]
                if dropped := [x for x in vals if x not in ok]:
                    bad[name] = dropped
        if bad:
            a = d.get("assumptions") if isinstance(d.get("assumptions"), dict) else {}
            d["assumptions"] = {**a, "invalid_fields": bad}
        if not isinstance(d.get("disease"), str) or not d["disease"].strip():
            d["disease"] = "unspecified"    # required field; the LLM may leave it out
        ivs = d.get("interventions") or []
        d["interventions"] = [Intervention(**_known(Intervention, {"name": "", **i}))
                              for i in ivs if isinstance(i, dict)]
        if not isinstance(d.get("assumptions"), dict):
            d["assumptions"] = {}
        return cls(**d)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class ModelSpec:
    compartments: list[str]
    parameters: dict[str, str]
    ode: dict[str, str]                     # {"dS": "expr", ...}
    template: str = ""
    notes: str = ""
    # Parameters whose terms add or remove individuals (births, deaths, disease deaths,
    # imports, carrying capacity) when their names do not follow the convention the
    # verifier recognises (f, mu, alpha, import_rate, ...), e.g. K&R's births "nu".
    nonconserved: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, d: dict) -> "ModelSpec":
        return cls(
            compartments=list(d["compartments"]),
            parameters=dict(d["parameters"]),
            ode=dict(d["ode"]),
            template=d.get("template", ""),
            notes=d.get("notes", ""),
            nonconserved=list(d.get("nonconserved", [])),
        )

    def to_dict(self) -> dict:
        return asdict(self)
