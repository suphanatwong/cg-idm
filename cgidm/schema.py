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


@dataclass
class ProblemSpec:
    disease: str
    transmission: str = "direct"            # direct | vector | zoonotic | sexual
    hosts: list[str] = field(default_factory=lambda: ["human"])
    vital_dynamics: bool = False
    latent_period: bool | None = None       # None = let template/LLM decide
    waning_immunity: bool = False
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
