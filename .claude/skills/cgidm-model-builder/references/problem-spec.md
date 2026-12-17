# ProblemSpec: fields and how to fill them

Source of truth: `cgidm/schema.py` (`ProblemSpec`, `Intervention`) and the parse prompt in
`cgidm/parse.py`. `ProblemSpec.from_dict` tolerates unknown keys (kept in
`assumptions["ignored_fields"]`), nulls, string booleans and a missing `disease`, but write
clean JSON anyway — `select_template.py` warns about ignored fields.

Selection maps the spec to ontology facets (`catalog.spec_features`); the "facet" column
shows which facet each field drives. Every facet mismatch costs its weight
(`list_templates.py --facets`).

| Field | Values | Facet | Decide by |
|---|---|---|---|
| `disease` | string | – | label only |
| `transmission` | direct, vector, zoonotic, sexual | transmission_route (vector if `vector` or >1 host) | how infection passes |
| `hosts` | e.g. `["human"]`, `["human","mosquito"]` | transmission_route | each species with its own compartments |
| `vital_dynamics` | bool | demography | births and/or natural deaths mentioned |
| `latent_period` | bool / null | latent_period | an exposed (E) class: "latent", "incubating", "infected but not yet infectious" |
| `waning_immunity` | bool | infection_outcome → SIRS | immunity lost, R → S |
| `recovery` | none, susceptible, immune, null | infection_outcome | none = SI (infected for life); susceptible = SIS; immune = SIR; null = immune |
| `carrier` | bool | carrier | chronic carrier class |
| `disease_mortality` | bool | disease_mortality | infection kills (extra death rate `alpha`) |
| `transmission_scaling` | frequency, density | transmission_scaling | density only if contacts grow with N (`β S I` with no `/N`) |
| `population_structure` | homogeneous, risk_groups, age, metapopulation, lattice, network, spatial | population_structure | |
| `groups` | list | population_structure (risk_groups if ≥2) | sub-populations each with their own compartments (e.g. men/women) |
| `strains` | int | strains | |
| `forcing` | seasonal, term_time, seasonal_births | forcing | |
| `imports` | bool | imports | infections arriving from outside |
| `formalism` | ode, ode+events, sde, gillespie, tau_leap | formalism | "ode" unless stochastic/event-based is asked |
| `outcomes` | hospitalization, death | outcomes | only when they need their **own compartment** (H, D) |
| `required_compartments` | list | – | names the question insists on |
| `interventions` | list of Intervention | interventions | see below |
| `assumptions` | dict | – | numeric/structural givens (R0, coverage, start time…) |

## Interventions

```json
{"name": "repellent", "kind": "", "acts_on": "a", "form": "*(1-rep_eff)", "start": 30,
 "targets": [], "effect": "reduce"}
```

- `kind` — the structural type, which decides whether a **modifier** adds compartments:
  - `vaccination`: susceptibles vaccinated over time at a rate → V class
  - `newborn_vaccination`: a fraction of **births** is immune (needs vital dynamics) →
    births split between S and R (or V)
  - `pulse_vaccination`, `culling`: published-model variants, no modifier
  - `prophylaxis` (P), `treatment` (I_T), `quarantine` (I_Q)
  - `""`: changes only a rate — masks, distancing, bed nets, repellents, insecticide
- `acts_on` (kind `""` only) — the parameter it changes, in **template notation**: `c`
  contact rate, `a` vector biting rate, `mu` / `mu_v` death, `nu` recovery, `f` births.
  If the chosen template uses another name, the effect is reported as NOT APPLIED and you
  apply it by hand (`composing.md` § Interventions).
- `form` — `"*(1-eff)"` multiplies, `"+kill_rate"` adds; `""` if the question gives none.
- `effect` — `reduce` (default) or `increase` (larvicide raises `mu_v`).
- `start` — the time it switches on (the verifier checks that number appears in the model).
- `targets` — the groups it applies to; `[]` = everyone.

## Traps

- "vaccinated at birth / before entering the population / a proportion of newborns" →
  `newborn_vaccination`, with `vital_dynamics: true`. With all-or-nothing efficacy, the
  vaccinated-and-protected fraction of births enters R.
- A switch-on time for a rate intervention → kind `""` with `start`, not `ode+events`.
- Two sexes with cross-sex transmission → `transmission: "sexual"`, `groups` named as in
  the question, not two hosts.
- Mosquito + human → `transmission: "vector"`, `hosts: ["human","mosquito"]`; human SIS
  plus vector SI is `recovery: "susceptible"`.
- Disease deaths **counted** in a D class → `outcomes: ["death"]`; deaths only removing
  people → `disease_mortality: true`.
- Don't set `latent_period: true` just because the disease has one in reality; follow the
  question's stated compartments.
