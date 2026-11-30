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
- **Intervention check is loose for non-structural interventions:** structural ones are
  checked by their compartment, but any other intervention passes if the text contains `int`,
  `eff`, `vacc` or `pv` anywhere (or its `acts_on` parameter exists), and the start-time check
  is a substring match (`100` also matches `1000`).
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

**How the weights work**

A weight is the **cost of handing one mismatch to the LLM**. Selection does not ask "which
template is most similar to the problem?" but "which template, after the deterministic
modifiers have done what they can, leaves the LLM the least (and least risky) rewriting?".
The weight of a facet estimates how much of the ODE system has to change to fix a mismatch in
it, and therefore how likely the LLM is to get that change wrong.

**The cost formula** (`ontology.differences`, summed in `catalog.select`):

```
cost(template + modifiers) =   Σ  weight(f)                       over single-valued facets f
                                  where planned[f] ≠ wanted[f]
                             + Σ  weight(f) × |planned[f] △ wanted[f]|   over set facets f
                             + weight(population_structure)        if the spec names groups and the
                                                                   template has fixed groups of its own
```

Five properties follow from this formula:

1. **Only the features left after the modifiers count.** `_plan()` first applies every
   accepted modifier the spec wants, and the cost is measured on the *planned* features,
   not on the raw card. A feature that a modifier can add deterministically (births and
   deaths, vaccination, risk groups, …) therefore costs nothing. Weights only rank what the
   LLM would still have to write. This is why a bare `basic/seir` competes with published
   models that already have births and deaths built in.
2. **Missing and extra features cost the same.** A mismatch is a mismatch in either
   direction. A template with a latent period, when the problem has none, costs 3 just as a
   template without one does when the problem needs it, because the LLM would have to remove
   `E` and rewire the flows. So the selector never picks a "bigger" model just because it
   contains everything that was asked for.
3. **Set facets are counted per value.** For `forcing`, `interventions` and `outcomes`, the
   cost is the weight × the number of values in the symmetric difference. Wanting
   `{vaccination, treatment}` from a template that has `{vaccination, culling}` costs
   2 × 2 = 4 (add treatment, remove culling).
4. **Weights are additive, so they encode trade-offs.** A heavy facet outweighs a pile of
   light ones:
   - `formalism` (8) is above every other weight. A template in the wrong simulation paradigm
     (stochastic events, individual-based, network) loses to any ODE template that is wrong
     in one structural way, because changing formalism means rewriting the whole model, not
     editing it.
   - `transmission_route`, `population_structure` and `strains` (6) change the shape of the
     whole state space (a second host, per-group copies, per-strain history classes). One
     such mismatch outweighs a wrong latent period and a wrong intervention together
     (3 + 2 = 5).
   - `infection_outcome` (4) changes the flows out of `I` and sometimes adds or removes `R`.
     `latent_period` and `carrier` (3) add or remove one compartment and reroute one flow.
   - Weight-2 facets add a few terms or one compartment (births/deaths, a disease-death term,
     a seasonal factor, a vaccination flow, an `H`/`D` compartment).
   - Weight-1 facets change one term (`/N` vs no `/N`, an import constant).
5. **Ties are broken deterministically.** Equal costs go to the plan with fewer modifiers
   (prefer a card that already has the feature natively, e.g. a published model, over
   building it), then to the alphabetical template id. The same spec always yields the same
   selection.

**Worked example** (the measles case below). The spec wants `latent_period=True`,
`demography=births_deaths` and `interventions=[newborn_vaccination]`. These are real
`select()` outputs:

| Candidate | Modifiers planned | Remaining mismatches | Cost |
|---|---|---|---|
| `basic/seir` | vital | interventions: + newborn_vaccination (2) | **2** ← chosen |
| `keeling_rohani/program_8_1` | — (K&R cards accept none) | latent_period (3) | 3 |
| `keeling_rohani/program_3_5` | — | staged_periods (2), interventions (2) | 4 |
| `basic/seicr` | vital | carrier (3), interventions (2) | 5 |
| `basic/sir` | vital | latent_period (3), interventions (2) | 5 |
| `basic/seirs` | vital | infection_outcome (4), interventions (2) | 6 |

Without the modifiers, the raw `basic/seir` card would cost 4 (demography 2 + interventions
2). `vital` removes the demography mismatch, so it is not charged. K&R 8.1 already has newborn
vaccination but no `E` class. The weights say adding a vaccination flow (2) to the SEIR is
cheaper than inserting a latent class (3) into 8.1, so the LLM gets the SEIR and the
instruction "add newborn vaccination". 8.1 is listed as the first alternative.

**The stratification penalty.** Cards such as K&R 3.1 (high/low risk) or 7.1 (patches) are
stratified into groups of their own. If the spec names its groups (`ProblemSpec.groups`, e.g.
`["staff", "inmates"]`), such a card's `population_structure` may *match* (`risk_groups`) but
its groups are the wrong ones. `select()` therefore adds the `population_structure` weight
(6) unless the plan stratifies a homogeneous card itself.

**The gaps the LLM sees.** The mismatches of the winning plan become `Selection.gaps`
(`facet`, `want`, `have`, `cost`), and `pipeline._gaps_text()` turns them into explicit
instructions in the compose prompt. Cost 0 means no gaps; if the built model also passes the
verifier, the LLM is not called at all.

**Where the numbers come from, and how to change them.** The weights are set by hand from
the reasoning above (roughly the number of compartments and flows a fix touches). They are
not fitted to data. Only their *order* and *sums* matter, not their absolute values. To
change a weight, edit `FACETS[...]["weight"]` in `cgidm/ontology.py` and run
`pytest tests/test_catalog.py`. The spec-example and selectability tests pin the expected
selection for each case, so a change that flips a decision shows up there. When adding a new
facet, choose its weight by comparing it with the existing ones: "is fixing this harder than
adding a latent period (3)? than changing the route (6)?".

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
# Selection(template='basic/seir', modifiers=['vital'], cost=2,
#           gaps=[{'facet': 'interventions', 'want': ['newborn_vaccination'], 'have': [], 'cost': 2}],
#           alternatives=[keeling_rohani/program_8_1 (3), keeling_rohani/program_3_5 (4), basic/seicr+vital (5)])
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

## How the system works
This section follows one request through the code, file by file.

```
 question text ─► parse.py ─► ProblemSpec ─► catalog.spec_features ─► facets
                  (llm.py)                    catalog.spec_args     ─► modifier args
                                                      │
                     ontology.py (vocabulary) ──► catalog.select ◄── templates/*/*.json
                     modifiers.py (operators) ──►     │                 (model cards)
                                                      ▼
                                       Selection {template, modifiers, gaps}
                                                      │
                                              catalog.build ── modifiers.apply_modifier
                                                      │          modifiers.tidy
                                                      ▼
                                          built template (ModelSpec-shaped dict)
                                                      │
                         no gaps and verifies? ──yes──┼──────────────► ModelSpec
                                   │ no                                   │
                                   ▼                                      │
                     pipeline._COMPOSE ─► llm.chat_json ─► ModelSpec      │
                                                      │                   │
                                                      ▼                   │
                                   verify.py ─► issues ─► pipeline._REPAIR (≤ 2 rounds)
                                                      │
                                                      ▼
                          (model, spec, remaining issues)
                                 │                         │
                    eval/run_eval.py (compare to key)   adapters/idm_adapter.py (idm format)
```

### The data passed between steps
| Object | Defined in | What it holds |
|---|---|---|
| `ProblemSpec` | `schema.py` | What the problem needs structurally: disease, transmission route, hosts, latent period, recovery type, waning, carrier, births/deaths, disease mortality, scaling, population structure, groups, strains, forcing, imports, formalism, outcomes, required compartments, interventions, assumptions |
| `Intervention` | `schema.py` | One intervention: `name`, `kind` (vaccination, treatment, ... or `""` for parameter-only), `targets` (groups), `acts_on` (parameter), `form`, `start` |
| facets | `ontology.py` | A dict `{facet: value}` in the controlled vocabulary, e.g. `{"latent_period": True, "demography": "births_deaths", ...}`; every facet is always present (defaults filled by `normalize`) |
| model card | `templates/<source>/*.json` | One template: `features`, `roles`, `groups`, `accepts_modifiers`, optional `equivalent_to`, `description`, `references`, and the structure (`compartments`, `parameters`, `ode`) |
| `Selection` | `catalog.py` | The chosen `template` id, the `modifiers` to apply in order, their `args`, the `cost`, the remaining `gaps` and the next-best `alternatives` |
| `ModelSpec` | `schema.py` | The output: `compartments`, `parameters` `{symbol: description}`, `ode` `{"dX": "expr"}`, `template` (how it was built), `notes` |

### Step by step
**0. Entry points.** `pipeline.generate(question, spec=None, max_repairs=2, compose=None)` runs
everything. It is called by `eval/run_eval.py` (one call per eval case) and by
`adapters/idm_adapter.modal_structure_agent` (inside the idm pipeline). Passing `spec=` skips
step 1.

**1. Parse — `parse.py` → `ProblemSpec`.** `parse_question()` fills the JSON schema in
`_PROMPT` with the question and sends it through `llm.chat_json()`. `llm.py` posts to Ollama's
`/api/chat` in JSON mode at temperature 0 (model `CGIDM_MODEL`, default `qwen3:8b`), removes
`<think>…</think>` blocks and parses the first `{…}` in the reply. The dict becomes a
`ProblemSpec` via `ProblemSpec.from_dict()`, which also turns each intervention dict into an
`Intervention`. This is the only step that reads free text; everything after it works on the
structured spec. (In idm, `idm_adapter.spec_from_idm_state()` builds the spec instead, mostly
from idm's structured fields; see [idm integration](#idm-integration).)

**2. Spec → facets — `catalog.spec_features()` and `catalog.spec_args()`.** The spec is
translated into the vocabulary that templates use:
- `recovery` + `waning_immunity` → `infection_outcome` (`none` → SI, `susceptible` → SIS,
  immune → SIR, immune + waning → SIRS);
- `transmission == "vector"` or more than one host → `transmission_route = "vector"`;
- `vital_dynamics` → `demography = "births_deaths"`;
- two or more `groups` → `population_structure = "risk_groups"`;
- intervention `kind`s → the `interventions` set; `outcomes` → the `outcomes` set (a `death`
  outcome also sets `disease_mortality`);
- the rest map one to one. `ontology.normalize()` fills defaults and rejects values outside
  the vocabulary.

`spec_args()` collects what some modifiers need: the groups to stratify by and, per
intervention kind, the groups it targets (`[]` = everyone).

**3. Select — `catalog.select()` → `Selection`.**
1. `catalog._load()` reads every `templates/*/*.json` once (cached), gives each an id
   (`basic/seir`, `keeling_rohani/program_8_1`) and normalizes its `features`.
   `candidates()` keeps cards that have `ode` and are not aliases (`equivalent_to`).
2. For each candidate, `_plan()` walks `modifiers.MODIFIERS` in order and adds a modifier
   when the card accepts it (`accepts_modifiers`), its `requires` hold on the current
   features (`modifiers.applicable`), and its `effects` are wanted by the spec and not
   already present (`modifiers.wanted`). The planned features are updated with
   `modifiers.effect_applied` after each one, so a later modifier sees earlier effects.
3. `ontology.differences()` compares the planned features with the spec's facets; the cost
   is the sum of the weights of the facets that still differ (set facets: weight × number of
   values that differ). If the spec names groups and a card is already stratified into fixed
   groups of its own, that card is charged the `population_structure` weight. See
   [How the weights work](#template-knowledge-base) for the reasoning and a scored example.
4. Candidates are ranked by (cost, number of modifiers, id). The best one becomes the
   `Selection`; its remaining differences are the `gaps`, the next three are `alternatives`.

**4. Build — `catalog.build()` → built template.** Loads a copy of the chosen card and calls
`modifiers.apply_modifier()` for each planned modifier, in order. Each call:
- runs the modifier function (`stratify`, `add_vaccination`, `add_treatment`, `add_vital`, …)
  with its args. These edit the ODEs with SymPy and find compartments by `roles`/`groups`,
  never by name: an *infection term* of a susceptible-like class is a negative term that
  contains an infectious class, and its destination is the compartment where the same term
  is positive; the *natural exits* of a class are the flows into non-intervention classes
  (`_natural_inflows_from`). New compartments get a role and group;
- updates the card's `features` with the modifier's `effects`, appends its `description` and
  `references`, and records it in `modifiers`.

If any of stratify / vaccination / prophylaxis / treatment / quarantine ran,
`modifiers.tidy()` rewrites infection flows into a readable grouped form and asserts each
rewritten ODE is identical to the original. Finally, if a card declares
`equivalent_to` this exact template + modifiers (e.g. K&R 2.6 = `basic/seir` + `vital`), its
references are attached and its id is listed in `equivalent_published`.

**5. Compose — `pipeline.generate()`.** The built template is first turned into a
`ModelSpec` and verified. If the selection has no gaps and verification passes, it is
returned as is: no LLM call (`compose=None`; `compose=False` never calls the LLM,
`compose=True` always does). Otherwise `_COMPOSE` is filled with the spec, the template
(`_for_prompt()` keeps name, description, compartments, parameters, ODEs, events and notes)
and the gaps as explicit instructions (`_gaps_text()`, e.g.
`- interventions: SPEC needs ['newborn_vaccination'], template has []`). The LLM's JSON
becomes the `ModelSpec`; `model.template` records `template+modifier+...`.

**6. Verify — `verify.py` → list of issues.** `verify(model, spec)` runs, in order:
`check_ode_coverage` (one ODE per compartment), `check_symbols` (every symbol declared, every
parameter used), `check_conservation` (ODEs sum to 0 once births, deaths, disease deaths and
imports are zeroed), `check_vital`, `check_interventions` and `check_required_compartments`
(see [Verifier checks](#verifier-checks-cgidmverifypy)). Expressions are parsed by
`parse_expr()`, which makes every identifier a plain SymPy `Symbol` (so `S`, `I`, `E`, `N`
are not SymPy built-ins); the modifiers and the adapter use the same parser.

**7. Repair — `pipeline.generate()`.** While issues remain, up to `max_repairs` times,
`_REPAIR` sends the model and the issue list to the LLM, which must fix only those issues;
the result is verified again.

**8. Output.** `generate()` returns `(model, spec, remaining_issues)`.
- `eval/run_eval.py` writes them with a name-level comparison against the case's `key.json`
  to `eval/results/<timestamp>/<case>.json`.
- `idm_adapter.to_idm_structure()` converts them to idm's `model_structure`: compartment names
  from roles, flows from `derive_flows()` (a term of dX containing X that appears negated in
  dY is part of flow X → Y; leftovers are births/deaths/imports), intervention mapping,
  initial conditions.

### Worked example: `eval/cases/ex2_measles_vacc`
Question: *"Conduct a compartmental model of measles with births and deaths. Assume the vaccine
is 100% effective …, there is no waning immunity, and vaccination occurs prior to entry into
the simulated population."*

1. **Parse** → `ProblemSpec(disease="measles", latent_period=True, vital_dynamics=True,
   interventions=[Intervention("vaccination", acts_on="f", kind="newborn_vaccination")], ...)`
   (this is `expected_spec.json`).
2. **Facets** (non-default only) → `{"latent_period": True, "demography": "births_deaths",
   "interventions": ["newborn_vaccination"]}`.
3. **Select** → `basic/seir` + `["vital"]`, cost 2, one gap:
   `interventions: SPEC needs ['newborn_vaccination'], template has []`. Alternatives:
   `keeling_rohani/program_8_1` (cost 3: has the vaccination but no latent period),
   `keeling_rohani/program_3_5` (4), `basic/seicr` + vital (5).
4. **Build** → `SEIR+vital`:
   ```
   dS = f*N - c*rho*S*I/N - mu*S
   dE = c*rho*S*I/N - sigma*E - mu*E
   dI = sigma*E - nu*I - mu*I
   dR = nu*I - mu*R
   ```
   `equivalent_published = ["keeling_rohani/program_2_6"]`, so K&R Program 2.6 is cited.
5. **Compose**: there is a gap, so the LLM is called with this template and the instruction
   to add newborn vaccination (e.g. a fraction `pv` of births entering R).
6. **Verify / repair** until clean or two repair rounds are used.

With idm's prison fixture (`tests/fixtures/idm_state_prison_flu.json`) the same path selects
`basic/seir` + `stratify, vaccination, treatment, quarantine, hospitalization, death` with no
gaps, so step 5 is skipped and the 23-compartment model is produced without any LLM call.

### What each file does
| File | Role | Main functions | Used by |
|---|---|---|---|
| `cgidm/schema.py` | data contracts | `ProblemSpec`, `Intervention`, `ModelSpec` (`from_dict`, `to_dict`) | everything |
| `cgidm/llm.py` | Ollama client | `chat`, `chat_json` | `parse.py`, `pipeline.py` |
| `cgidm/parse.py` | question → spec (LLM) | `parse_question` | `pipeline.generate`, `idm_adapter` |
| `cgidm/ontology.py` | vocabulary | `FACETS` (values, default, weight), `ROLES`, `normalize`, `differences` | `catalog.py`, `scripts/` |
| `cgidm/templates/<source>/*.json` | model cards | `basic/` (11 generic structures), `keeling_rohani/` (38 programs) | `catalog._load` |
| `cgidm/modifiers.py` | deterministic operators | `MODIFIERS` (registry, order = application order), `stratify`, `add_vaccination`, `add_prophylaxis`, `add_treatment`, `add_quarantine`, `add_hospitalization`, `add_death_outcome`, `add_imports`, `add_vital`, `add_disease_mortality`, `set_density_dependent`, `tidy`, `apply_modifier`, `applicable`, `wanted` | `catalog.py` |
| `cgidm/catalog.py` | load, translate, select, build | `load_catalog`, `candidates`, `spec_features`, `spec_args`, `select`, `build`, `Selection` | `pipeline.py`, `idm_adapter`, tests |
| `cgidm/pipeline.py` | orchestration + prompts | `generate`, `select_for`, `build_template`, `_COMPOSE`, `_REPAIR` | `eval/run_eval.py`, `idm_adapter` |
| `cgidm/verify.py` | structural checks | `verify`, `check_*`, `parse_expr` | `pipeline.py`, `modifiers.py`, `idm_adapter`, tests |
| `cgidm/adapters/idm_adapter.py` | idm ↔ cg-idm | `spec_from_idm_state`, `problem_structure_agent`, `modal_structure_agent`, `to_idm_structure`, `derive_flows` | idm (`graph.py`) |
| `scripts/build_keeling_rohani.py` | build-time only | writes `templates/keeling_rohani/*.json` from transcribed equations, tags → facets, roles, `equivalent_to` | run by hand |
| `eval/run_eval.py` | evaluation | runs `generate` per case, compares with `key.json` | run by hand |
| `tests/` | checks without an LLM | `test_verify.py` (verifier), `test_catalog.py` (cards, aliases, selection, modifiers), `test_idm_adapter.py` (adapter on a fixture) | `pytest` |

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
