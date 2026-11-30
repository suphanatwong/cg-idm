"""Data contracts. ModelSpec matches the appendix output format:
{"compartments": [...], "parameters": {sym: desc}, "ode": {"dX": "expr"}}"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any


@dataclass
class Intervention:
    name: str
    acts_on: str = ""          # parameter it modifies, e.g. "c_m" or "f" (entry)
    form: str = ""             # e.g. "*(1-int_efficacy)", "births into R"
    start: float | None = None # time step it starts; None = from t=0
    kind: str = ""             # ontology intervention type, e.g. "vaccination", "quarantine"
    targets: list[str] = field(default_factory=list)  # groups it targets; [] = everyone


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
        d = dict(d)
        d["interventions"] = [Intervention(**i) for i in d.get("interventions", [])]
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

    @classmethod
    def from_dict(cls, d: dict) -> "ModelSpec":
        return cls(
            compartments=list(d["compartments"]),
            parameters=dict(d["parameters"]),
            ode=dict(d["ode"]),
            template=d.get("template", ""),
            notes=d.get("notes", ""),
        )

    def to_dict(self) -> dict:
        return asdict(self)
