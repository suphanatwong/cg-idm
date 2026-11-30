# cg-idm

Constraint-guided compartmental model generation with local LLMs.

Given a natural-language infectious disease modeling question, cg-idm produces a
compartmental ODE model (compartments, parameters, ODEs). Rather than letting the LLM write
the model from scratch, it constrains generation:

```
question -> parse (ProblemSpec) -> template -> LLM compose -> verify -> repair -> ModelSpec
```

1. **Parse**: the LLM extracts a structured `ProblemSpec` from the question (disease, transmission route, hosts, vital dynamics, latent period, waning immunity, recovery type, carrier state, disease mortality, density/frequency transmission, population structure, strains, forcing, imports, formalism, interventions, assumptions).
2. **Select**: the spec is translated into the template vocabulary and the closest template +
   modifiers is found by weighted search (no LLM). See [Template knowledge base](#template-knowledge-base).
3. **Compose**: the LLM changes the template only where the spec requires it; the selector's
   remaining `gaps` are listed in the prompt as explicit changes to make.
4. **Verify**: rule-based structural checks (see below).
5. **Repair**: if the checks find problems, the issues go back to the LLM (up to `max_repairs=2` rounds).

## Requirements
- Python ≥ 3.9 (dependencies: `sympy`, `numpy`, `scipy`)
- [Ollama](https://ollama.com) running locally. The pipeline calls its `/api/chat` endpoint in JSON mode at temperature 0.

## Setup
```bash
python3 -m venv .venv && source .venv/bin/activate
python3 -m pip install -e ".[dev]"
ollama pull qwen3:8b          # default local model
pytest                        # verifier tests (no LLM needed)
```

### Configuration (environment variables)
| Variable      | Default                  | Purpose                 |
|---------------|--------------------------|-------------------------|
| `CGIDM_MODEL` | `qwen3:8b`               | Ollama model name       |
| `OLLAMA_URL`  | `http://localhost:11434` | Ollama server address   |

## Usage

### Python
```python
from cgidm.pipeline import generate

model, spec, issues = generate(
    "Build a compartmental model of measles with vaccination starting at t=100 ..."
)
print(model.compartments, model.parameters, model.ode)
print(issues)   # remaining verifier issues; [] if the model passed
```
If you already have a `ProblemSpec`, pass `spec=...` to skip the parse step.

### Evaluation
```bash
python3 eval/run_eval.py                       # all cases in eval/cases/
python3 eval/run_eval.py ex1_malaria_bednet    # specific case(s)
python3 eval/run_eval.py --gold-spec           # use expected_spec.json instead of LLM parsing
```
For each case the script saves the parsed spec, the generated model, the remaining verifier
issues, and a compartment/parameter comparison against `key.json`. Results go to
`eval/results/<timestamp>/<case>.json`, which git ignores.

`--gold-spec` separates errors in model composition from errors in parsing the question.

### Adding an eval case
Create `eval/cases/<case>/` with:
- `question.md`: the modeling question
- `expected_spec.json`: the gold `ProblemSpec`
- `key.json`: the reference `ModelSpec` (`compartments`, `parameters`, `ode`)

`pytest` checks that every key passes the verifier against its expected spec.

## Output format (`ModelSpec`)
```json
{
  "compartments": ["S", "I", "R"],
  "parameters": {"c": "contact rate", "rho": "transmission probability per contact", "nu": "recovery rate"},
  "ode": {"dS": "-c*rho*S*I/N", "dI": "c*rho*S*I/N - nu*I", "dR": "nu*I"}
}
```
Conventions: each ODE is keyed `d<compartment>`. Expressions are SymPy-parsable (`^` is
accepted). Totals `N` and `N_<group>` and the time variable `t` do not need to be declared.

## Verifier checks (`cgidm/verify.py`)
| Check          | Rule |
|----------------|------|
| ODE coverage   | Exactly one ODE per compartment, and no ODEs for undeclared compartments |
| Symbols        | Every ODE symbol is a compartment, a parameter, `t`, or `N`/`N_*`. Every parameter is used in the ODEs or referenced in another parameter's description |
| Conservation   | With birth/death parameters (`f`, `mu`, `b`, `birth`, `death`, `Lambda`), disease deaths (`alpha`) and imports (`import_rate`), all with optional `_suffix`, set to 0, the ODEs sum to 0 |
| Vital dynamics | Birth/death parameters are present exactly when the spec asks for vital dynamics |
| Interventions  | A structural intervention (vaccination, prophylaxis, treatment, quarantine) has its compartment (`V`, `P`, `I_T`, `I_Q`, or per group). Any other intervention appears in the parameters/ODEs (or names an existing parameter in `acts_on`), and its start time is encoded |
| Required compartments | Every name in `spec.required_compartments` (e.g. idm scenario `compartmentHints`) exists, as `X` or a per-group `X_<group>` |

ODE expressions are parsed with SymPy, with every identifier forced to a plain `Symbol` so that
`S`, `I`, `E` and `N` are not read as SymPy built-ins.

### Known limitations
- **Birth/death names:** a parameter counts as a birth or death rate by its name alone, and a
  bare `b` matches. In a host–vector model, a parameter named `b` for the biting rate would be
  zeroed in the conservation check and flagged by the vital-dynamics check.
- **Intervention check is loose:** it passes if the text contains `int`, `eff`, `vacc` or `pv`
  anywhere, and the start-time check is a substring match (`100` also matches `1000`). Models
  that leave out an intervention can still pass.
- **Eval scoring:** `eval/run_eval.py` compares compartment and parameter names with the key,
  not the equations. A correct model with different symbols (e.g. `beta` instead of `c*rho`)
  is reported as both missing and extra.

## Template knowledge base
Templates are model cards in a shared vocabulary, so templates from any source can be compared
with each other and with the problem.

```
cgidm/ontology.py        vocabulary: FACETS (structural features) and compartment ROLES
cgidm/templates/<source>/*.json   model cards; one folder per source
    basic/               generic building blocks: SI SIS SIR SIRS SEI SEIS SEIR SEIRS SICR SEICR vector-host
    keeling_rohani/      all 38 programs of Keeling & Rohani (2008), built by scripts/build_keeling_rohani.py
cgidm/modifiers.py       operators that add one feature to a template
cgidm/catalog.py         loading, ProblemSpec -> facets, selection, building
```

**Model card fields**

| Field | Purpose |
|---|---|
| `features` | facet values (below); the selection key. Unlisted facets take their default |
| `roles` | meaning of each compartment (`susceptible`, `exposed`, `infectious`, `carrier`, `recovered`, ...), so modifiers work whatever the compartments are called |
| `accepts_modifiers` | which modifiers may be applied (basic: all; K&R: none, used as published) |
| `equivalent_to` | the card *is* a basic template + modifiers in other notation (symbol and compartment maps). Aliases are not candidates; when that combination is built, the alias's references are attached (`equivalent_published`). `tests/test_catalog.py` checks each alias with sympy |
| `description`, `references` | what it is, citations with links |
| `compartments`, `parameters`, `ode` | the structure, in `ModelSpec` format (`ode` is null for non-ODE models) |
| optional | `constraints`, `defaults`, `events`, `notes` (deviations from the source), `verify_skip`, `tags`, `program`, `kind` |

**Facets** (`ontology.FACETS`; weight = cost of a mismatch, i.e. how hard the change is for
the LLM)

| Facet | Values | Weight |
|---|---|---|
| `formalism` | ode, ode+events, sde, gillespie, tau_leap, individual_based, network, cellular_automaton | 8 |
| `transmission_route` | direct, vector | 6 |
| `population_structure` | homogeneous, risk_groups, age, metapopulation, lattice, network, spatial | 6 |
| `strains` | single, multi | 6 |
| `infection_outcome` | SI, SIS, SIR, SIRS | 4 |
| `latent_period`, `carrier` | bool | 3 |
| `staged_periods`, `demography` (closed / births_deaths), `disease_mortality`, `forcing` (set: seasonal, term_time, seasonal_births), `interventions` (set: vaccination, prophylaxis, treatment, quarantine, newborn / random / pulse / targeted vaccination, culling), `outcomes` (set: hospitalization, death) | | 2 |
| `transmission_scaling` (frequency / density), `imports` | | 1 |

**Modifiers** are deterministic operators: each has `requires` (facet values the template
must have), `effects` (facet values it sets; for set facets, values it adds), optional `args`
taken from the spec (groups, intervention targets), `description` and `references`. They find
compartments by role and edit the ODEs with SymPy: an *infection term* of a susceptible-like
class contains an infectious class, and its destination is the compartment where the same term
is positive; *natural exits* of a class are the flows into non-intervention classes. They are
applied in the table's order, then `tidy()` rewrites infection flows readably
(`-S_a*rho*(c_a_from_a*(I_a + theta_T*I_T_a)/N_a + c_a_from_b*I_b/N_b)`) and asserts the
result is unchanged.

| Modifier | Requires → effect | Does | New parameters |
|---|---|---|---|
| `density` | frequency → density | force of infection without `/N` | |
| `stratify(groups)` | homogeneous, direct → risk_groups | one copy of every compartment per group; group g is infected by `rho*S_g*Σ_h c_g_from_h*I_h/N_h` | `c_g_from_h` (replaces `c`) |
| `vaccination(groups)` | + vaccination | `V[_g]`: `v*S → V`; V infected at `(1 - VE)` × force of infection | `v[_g]`, `VE` |
| `prophylaxis(groups)` | + prophylaxis | `P[_g]`, as vaccination | `prophylaxis_rate[_g]`, `VE_P` |
| `treatment(groups)` | + treatment | `I_T[_g]`: `treatment_rate*I → I_T`; leaves like I at `nu_T`; transmits `theta_T*I_T` | `treatment_rate[_g]`, `nu_T`, `theta_T` |
| `quarantine(groups)` | + quarantine | `I_Q[_g]`: `q_rate*I → I_Q`; leaves like I; transmits `(1 - quarantine_effectiveness)*I_Q` | `q_rate[_g]`, `quarantine_effectiveness` |
| `hospitalization` | + hospitalization | `H[_g]`: `h_rate*I → H`; discharged like I at `nu_H`; no transmission | `h_rate[_g]`, `nu_H` |
| `death` | + death, disease_mortality | `D[_g]`: `alpha*X → D` from every infected class (I, I_T, I_Q, H) | `alpha[_g]` |
| `imports` | no → yes imports | `+ import_rate[_g]` into the infection destination (E or I) | `import_rate[_g]` |
| `vital` | closed → births_deaths | births `f*N` into the susceptible class, deaths `mu` from every living class, per group | `f[_g]`, `mu[_g]` |
| `mortality` | no → yes disease_mortality | `- alpha*X` from every infected class (not counted) | `alpha[_g]` |

`[_g]` = one per group when stratified, or per targeted group (`Intervention.targets`).
Parameter names avoid `nu` for anything but recovery (idm uses `nu` for vaccination).

**Selection** (`catalog.select`): for every candidate (has `ode`, not an alias), apply the
accepted modifiers whose effect the spec wants, then cost = sum of weights of the facets that
still differ. Lowest cost wins; ties go to fewer modifiers, then template id. The result
lists the remaining `gaps` and the next-best `alternatives`:

```python
from cgidm.catalog import select, build
sel = select({"demography": "births_deaths", "latent_period": True,
              "interventions": ["newborn_vaccination"]})
# Selection(template='basic/seir', modifiers=['vital'], cost=1,
#           gaps=[{'facet': 'interventions', 'want': ['newborn_vaccination'], 'have': [], ...}],
#           alternatives=[keeling_rohani/program_3_5 (3), keeling_rohani/program_8_1 (3), ...])
build(sel)   # the template with modifiers applied, features/description/references updated
```

**Adding a template or source**: drop a JSON card in `cgidm/templates/<source>/` with
`features`, `roles`, `accepts_modifiers`, `description`, `references` and the structure. The
tests check that its facets and roles are in the vocabulary, its ODEs pass the verifier, and
asking for its own features selects it. If it duplicates an existing combination, give it
`equivalent_to` instead of making it a competing candidate. A new structural feature goes in
`FACETS` first (with a weight and default), then in `spec_features()` and the parse prompt.

**Keeling & Rohani notes**: equations follow the book website's published code (linked per
program). Grouped models are written out at a fixed size (3.2: 5 groups, 7.1/7.2: 3 patches,
7.3: 3x3 lattice; the build script generates any size). Births are written `f`/`b` and
disease deaths `alpha` so the verifier's flow check recognises them. Chapter 6 entries store
the mean-field `ode` plus the stochastic `events`; 7.4-7.7 (individual-based, network,
cellular automaton) and 4.3 (no published code) have no `ode`. Programs 2.1-2.7 are aliases
of basic templates + modifiers (K&R notation: `beta = c*rho`, `gamma = nu`, `Gamma = nu_c`).

## How the code works
`generate()` in `cgidm/pipeline.py` runs the whole pipeline:

1. `parse_question()` (`parse.py`) sends the question to the LLM with a fixed JSON schema and
   builds a `ProblemSpec`. This step is skipped when `spec=` is passed.
2. `select_for()` turns the spec into facets (`catalog.spec_features`) and runs
   `catalog.select`; `catalog.build` applies the chosen modifiers.
3. If the built template has no gaps and passes verification, it is returned as is: no LLM
   call (`compose=None`, the default; `True` always composes, `False` never does). Otherwise
   the compose prompt (`_COMPOSE`) gives the LLM the spec, the template's structure and the
   remaining gaps, and asks for a `ModelSpec`.
4. `verify()` (`verify.py`) runs every check and returns a list of issue strings.
5. While issues remain (at most `max_repairs` times), the repair prompt (`_REPAIR`) sends the
   model and its issues back to the LLM, and the result is verified again.

It returns `(model, spec, remaining_issues)`. All LLM calls go through `chat_json()` in
`llm.py`, which calls Ollama in JSON mode at temperature 0. It strips `<think>…</think>` blocks
and parses the first `{…}` in the reply.

## idm integration
`cgidm/adapters/idm_adapter.py` connects cg-idm to the idm LangGraph pipeline without changing
idm. cg-idm takes over only the structure-related work; idm keeps literature search,
intervention design and scenario design.

```python
from cgidm.adapters.idm_adapter import problem_structure_agent, modal_structure_agent
state = problem_structure_agent(state)   # after idm's problem_formulation_agent
state = modal_structure_agent(state)     # replaces idm's agent_model_structure
```

**`problem_structure_agent(state)`** → `state["problem_spec"]`, `state["structure_selection"]`
(template, modifiers, gaps, alternatives). It changes no idm field. From idm's structured
output, deterministically:

| idm field | ProblemSpec |
|---|---|
| `user_input.disease` | `disease`; vector-borne / zoonotic by name → `transmission`, `hosts` |
| `user_input.model_hint` (e.g. "SEIR") | `latent_period`, `recovery`, `waning_immunity` (overrides the LLM) |
| `subpopulations` | `groups` (ASCII snake_case) |
| `outcomes_of_interest`, hints `H` / `D` | `outcomes` (hospitalization, death) |
| `interventions[]` | `Intervention(kind, targets, acts_on)`: kind from name/type/compartment (vaccination, prophylaxis, treatment, quarantine; travel restriction → `imports`; anything else non-structural); targets from scenario `compartmentHints` (`V_<group>`, `I_T_<group>`, ...) or `targetGroup`; `reducesParam` beta/gamma → `c`/`nu` |
| `scenarios[].compartmentHints` | `required_compartments` (checked by the verifier) |

The LLM (Ollama, `use_llm=True`) is asked only for natural-history facts idm does not state
(latent period, immunity, waning, carriers, births/deaths, disease mortality, scaling, forcing,
strains, formalism), from the disease, setting, model hint, research question,
`lit_for_model_structure` and scenario `structuralNotes`. Intervention timing (`startDay`)
stays in idm's scenarios.

**`modal_structure_agent(state)`** uses `state["problem_spec"]` (or builds it), runs the
pipeline, and writes idm's formats:

| idm field | Source |
|---|---|
| `model_structure.compartments` `[{symbol, name, description}]` | names from compartment roles and groups |
| `model_structure.odes` `["dX/dt = ..."]`, `equations` `{X: "dX/dt = ..."}` | the model |
| `model_structure.flows` / `transitions` `[{from, to, rate}]` | `derive_flows()`: one per pair; `from`/`to` `""` for births, deaths, imports; flows reproduce the ODEs exactly |
| `model_structure.parameters` `[{symbol, description}]`, `required_parameters` | the model |
| `model_structure.interventionMapping` | per intervention: compartments added, its parameters (or the parameters it modifies) |
| `model_structure.initialConditions` | `S = N - I0 - E0`, `I = I0`, `E = E0`; with groups split equally |
| `model_structure.modelType`, `justification`, `references`, `verificationIssues` | template + modifiers, descriptions, citations, verifier |
| `transmission_type`, `_compartment_design` | spec; selection |

Compartment and parameter names follow idm's conventions (`V_<group>`, `P_<group>`,
`I_T_<group>`, `I_Q_<group>`, `H`, `D`, `q_rate`, `theta_T`, `VE`, `VE_P`,
`quarantine_effectiveness`); transmission keeps the template notation `c*rho` (idm's `beta`).
`tests/test_idm_adapter.py` runs both agents on `tests/fixtures/idm_state_prison_flu.json`
without an LLM.

## Layout
- `cgidm/schema.py`    `ProblemSpec`, `Intervention`, `ModelSpec`
- `cgidm/llm.py`       Ollama client (`chat`, `chat_json`; strips `<think>` blocks)
- `cgidm/parse.py`     question text → `ProblemSpec`; idm state → `ProblemSpec`
- `cgidm/ontology.py`  template vocabulary: facets, weights, compartment roles
- `cgidm/templates/`   model cards: `basic/` and `keeling_rohani/` (built by `scripts/build_keeling_rohani.py`)
- `cgidm/modifiers.py` operators that add a feature to a template (births/deaths, disease mortality, density dependence)
- `cgidm/catalog.py`   loading, spec → facets, selection, building
- `cgidm/verify.py`    structural checks
- `cgidm/pipeline.py`  `generate(question, spec=None, max_repairs=2) -> (ModelSpec, ProblemSpec, issues)`
- `cgidm/adapters/idm_adapter.py`  idm drop-in
- `eval/run_eval.py`   evaluation runner
- `eval/cases/<case>/` `question.md`, `expected_spec.json`, `key.json`
- `tests/`             verifier, catalogue and idm-adapter tests
