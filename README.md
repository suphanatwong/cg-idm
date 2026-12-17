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
| `CGIDM_TIMEOUT` | `600` | seconds per LLM call (a timeout is recorded as that run's error) |
| `CGIDM_NUM_PREDICT` | `0` (no cap) | max output tokens per call, stops runaway generation |
| `CGIDM_THINK` | unset (model default) | `false` turns off qwen3 thinking |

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

### Evaluation (ablation)
`eval/run_eval.py` runs every case under six modes and scores each against the key. The modes
live in `eval/pipeline_modes.py`, so `cgidm/pipeline.py` itself is unchanged:

| mode | condition | where the model the LLM starts from comes from |
|---|---|---|
| `raw` | LLM direct (no parse) | nothing: question → LLM → ODEs in one call; no parse, no verify/repair (the gold spec is used only to score) |
| `llm` | LLM only | nothing: the LLM writes the model from the question (with parse + verify → repair) |
| `template` | LLM + template | closest catalogue template, no modifiers or parameter effects |
| `modifier` | LLM + modifier | the LLM writes the core natural-history model; the deterministic modifiers add births/deaths, interventions, groups, ... |
| `full` | LLM + template + modifier | the cg-idm pipeline |
| `guided` | code builds, LLM renames | the routed reference model (template + modifiers, as in the route skill below); the LLM may only rename symbols to the question's and add the listed missing items, with thinking off. Each candidate (the untouched reference, the rename, up to 3 fixes) is checked with the route skill's `check_model.py` and `compare_ref.py`, and the one with the fewest problems is returned, so the result is never worse than the reference by those checks |

Every LLM answer goes through `pipeline.normalize_output`, which fixes only the JSON shape (ODEs under another key or inside `compartments`, `dX/dt = …`, `H()` for Heaviside) and logs each fix in the trace (`LLM output fixes` column in the report).

All conditions except `raw` share the same parsed `ProblemSpec` (parsed once per case) and the same
verify → repair loop. By default the eval always runs the compose step (`--compose always`), so
every condition is "LLM + X". `--compose auto` lets `template` and `full` return the built
template without calling the LLM when it has no gaps and passes verification.

```bash
python3 eval/run_eval.py                              # all cases, all modes
python3 eval/run_eval.py lab3_2_malaria_bednet        # specific case(s)
python3 eval/run_eval.py --modes llm,full             # subset of conditions
python3 eval/run_eval.py --gold-spec                  # expected_spec.json instead of LLM parsing
python3 eval/run_eval.py --no-repair --repeats 3      # no repair loop; 3 runs per cell
python3 eval/run_eval.py --model qwen3:4b             # another Ollama model
python3 eval/run_eval.py --model qwen3:4b,qwen3:8b    # several models, one folder each
python3 eval/run_eval.py --modes raw,llm,full,guided --model qwen3-8b-32k
python3 eval/run_eval.py --no-assumptions             # drop a question's "Assumptions:" paragraph
```
Scores per run: `verified` (no verifier issues), `compartments_exact` and `params_exact` (name
sets equal to the key), `ode_correct` (ODEs symbolically equal to the key's, with `N`/`N_x`
expanded to compartment sums), and `model_correct` (same compartments and every ODE correct).
Results go to `eval/results/<timestamp>/<mode>/<case>.json` (model, issues, score, trace:
start template, modifiers, gaps, LLM calls, repairs), plus `summary.json` and a
`summary.md` table (case × condition). Git ignores `eval/results/`.

`--gold-spec` separates errors in model composition from errors in parsing the question.

**Scoring rules** (`eval/scoring.py`, used by the skill runs; `eval/normalize_eval.py` applies
the same rules to a finished `run_eval.py` folder). Before comparing, both the answer and the
key are rewritten with common notation synonyms (`beta = c*rho`, `gamma = nu`, `f = mu`), and
every `Heaviside(...)` switch is set to 1, so an intervention that starts at another time, or
from the start, still matches the key's intervention. The start time is therefore not scored.

```bash
python3 eval/normalize_eval.py eval/results/<folder> --rule 'beta=c*rho' --rule 'gamma=nu' --rule 'f=mu'
python3 eval/normalize_eval.py eval/results/<folder> --undo      # restore the original scores
```
Quote each rule in zsh. The original score stays in each result file as `score_unnormalized`.

**Structural score** (`eval/structural_score.py`). When the question does not fix every symbol,
a notation-free score says whether a model is the key's model family whatever its symbols are
called: `equivalent` > `nested` (the key's model plus or minus free parameters) > `same_flows`
(same transitions, parameters tied differently) > `different`. The skill reports below use it.

**Excel report.** With `openpyxl` installed (`pip install -e ".[eval]"`), each run also writes
`report.xlsx` to its results folder: `Summary` (rates, mean time, LLM calls per condition),
`Matrix` (case × condition), `Runs` (missing/extra compartments and parameters, verifier
issues, template + modifiers, gaps, time), `Equations` (generated vs key ODE per compartment)
`Parse` (parsed spec vs `expected_spec.json`), `Stages` (where runs fail) and `Prompts` (every LLM call: step, prompt, response, time). Rebuild it for any finished run with
`python3 eval/report_xlsx.py eval/results/<timestamp>` (no argument: the latest run).

Cases (`eval/cases/`, from the course labs). Each question gives the task statement and the
symbols to use; it does not spell out the flows, so the model structure has to be chosen.
(Earlier runs used questions that also had an "Assumptions:" paragraph listing every flow.)
The cases are not in this repository branch yet.

| case | model |
|---|---|
| `lab2_1_sir_births_deaths` | SIR, births and deaths |
| `lab2_2_seir_closed` | SEIR, closed population, `beta*I/N` |
| `lab2_3_sirs_waning` | SIRS, waning immunity `omega`, closed |
| `lab3_1_malaria` | human SIS / mosquito SI, births and deaths, `rho = 1` |
| `lab3_2_malaria_bednet` | Lab 3.1 + bed net cutting `c_m` by `int_efficacy` from t = 250 |
| `lab4_1b_sir_vaccine` | SIR, births and deaths, all-or-nothing newborn vaccine (`pv = 0.8`, `pp = 0.75`) |
| `lab5_1_sti_two_sex` | two-sex heterosexual SI STI, births `f*N_w` split 50/50 |

### Agent skill (`cgidm-model-route`) and the skill ablation
`.claude/skills/cgidm-model-route/` gives a coding agent (Claude Code, with Claude or a local
Ollama model) the pipeline as a skill. It is written for small local models, which seldom run
scripts on their own, so the checks run from hooks on every file write:

1. The agent reads the question and writes `spec.json` (a short problem description, no
   equations; fields in `SKILL.md`).
2. The hook (`scripts/hook_route.py`) runs the router (`scripts/route.py`): it corrects common
   misreadings (SIS/SIRS/SI named in the question, hosts put in `groups`, unknown intervention
   kinds), selects the template and modifiers with `cgidm.catalog`, and returns the reference
   model plus what is still missing (e.g. an intervention and its start time) as the reply to
   the write.
3. The agent writes `model.json` from the reference model. Before it is saved, the hook runs
   `scripts/check_model.py` (JSON shape, the question's symbol list, `cgidm.verify`, and the
   parameter-role check) and `scripts/compare_ref.py` (same flows as the reference model,
   listed interventions present, the intervention switch inside the rate, the right population
   total in each denominator). A failing write is refused with the problems and a fix for each,
   up to 5 times. A `model.json` written before `spec.json` is also refused.

The **parameter-role check** classifies each ODE term by how many compartments it contains: a
term with two compartments is an infection and must contain both a contact rate and a
transmission probability; a term with one compartment (recovery, waning, death) must not contain
a probability, and a recovery-type rate must not appear in an infection term. Roles come from
the notation of `cgidm/templates/basic/` (`c` contact rate, `rho` probability, `nu`, `omega`,
`sigma` rates); a suffix such as `_h` only names the population. It applies only when the
question's symbol list uses that notation.

`eval/run_skill_ablation.py` runs Claude Code headless on every case, each run in a fresh
workspace outside the repo, and scores the saved `model.json` with `eval/scoring.py`:

```bash
python3 eval/run_skill_ablation.py --conditions route --backend ollama --model qwen3-8b-32k \
    --jobs 1 --question-in-prompt --timeout 1200 --keep-workspaces
python3 eval/run_skill_ablation.py lab3_1_malaria --conditions no_skill,route   # some cases
python3 eval/run_skill_ablation.py --status                                     # progress
```
`no_skill` (the agent alone) and `route` work from this repository; the other conditions in the
script need skills that are not in this branch. `--backend ollama` points Claude Code at Ollama's
Anthropic-compatible endpoint. Results go to
`eval/results/skill_<timestamp>_<model>_.../<condition>/<case>_r<i>/` (result.json, model.json,
transcript.jsonl). `python3 eval/skill_report_xlsx.py` writes a `report.xlsx` for each skill run
folder, and `python3 eval/skill_ablation_report.py` a report across all of them
(`eval/results/skill_ablation_report.xlsx` and `.md`).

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
| Conservation   | With birth/death parameters (`f`, `mu`, `b`, `birth`, `death`, `Lambda`), disease deaths (`alpha`), imports (`import_rate`), all with optional `_suffix`, rates an intervention adds to one of them (description "(adds to mu_v)") and the model's `nonconserved` parameters (a divisor such as carrying capacity `K` goes to infinity) set to 0, the ODEs sum to 0 |
| Vital dynamics | Birth/death parameters are present exactly when the spec asks for vital dynamics |
| Interventions  | A structural intervention (vaccination, prophylaxis, treatment, quarantine) has its compartment (`V`, `P`, `I_T`, `I_Q`, or per group). A parameter-only intervention (`kind` "") with `acts_on`: that parameter exists, *and* a parameter of the intervention (named after it in its description, or from its `form`) is used in the ODEs or in the modified parameter's description. The unmodified baseline fails. Without `acts_on`: its name appears in the parameters/ODEs. Start time encoded if given |
| Required compartments | Every name in `spec.required_compartments` (e.g. idm scenario `compartmentHints`) exists, as `X` or a per-group `X_<group>` |

ODE expressions are parsed with SymPy, with every identifier forced to a plain `Symbol` so that
`S`, `I`, `E` and `N` are not read as SymPy built-ins.

### Known limitations
- **Birth/death names:** a parameter counts as a birth or death rate by its name alone, and a
  bare `b` matches. In a host–vector model, a parameter named `b` for the biting rate would be
  zeroed in the conservation check and flagged by the vital-dynamics check.
- **Intervention check is loose without `acts_on`:** structural interventions are checked by
  their compartment, and parameter-only ones with `acts_on` by their parameter. Any other
  intervention passes if the text contains `int`, `eff`, `vacc` or `pv` anywhere. The
  start-time check is a substring match (`100` also matches `1000`).
- **Parameter effects are a rescaling, not new structure:** `apply_parameter_effects` covers
  "reduces rate p" and "adds to rate p". An effect that needs a compartment (people who own a
  bed net vs. not) or a coverage-dependent form must be written by the LLM, from a `kind`
  or a gap.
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
| `nonconserved` | optional: parameters that add or remove individuals (births, deaths, disease deaths, imports, carrying capacity) when their names are not the verifier's convention, e.g. K&R's births `nu` (`nu` is recovery in the basic templates). Carried into `ModelSpec.nonconserved` |
| optional | `constraints`, `units`, `parameter_table` (the source's parameter table, verbatim), `defaults`, `events`, `notes` (deviations from the source), `verify_skip`, `tags`, `program`, `kind` |

**Facets** (`ontology.FACETS`; weight = cost of a mismatch, i.e. how hard the change is for
the LLM)

| Facet | Values | Weight |
|---|---|---|
| `formalism` | ode, ode+events, sde, gillespie, tau_leap, individual_based, network, cellular_automaton | 8 |
| `transmission_route` | direct, vector | 6 |
| `population_structure` | homogeneous, risk_groups, age, metapopulation, lattice, network, spatial | 6 |
| `strains` | single, multi | 6 |
| `infection_outcome` | SI, SIS, SIR, SIRS | 4 |
| `interventions` (set: vaccination, prophylaxis, treatment, quarantine, newborn / random / pulse / targeted vaccination, culling) | | 4 |
| `latent_period`, `carrier` | bool | 3 |
| `staged_periods`, `demography` (closed / births_deaths), `disease_mortality`, `forcing` (set: seasonal, term_time, seasonal_births), `outcomes` (set: hospitalization, death) | | 2 |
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
   4 × 2 = 8 (add treatment, remove culling).
4. **Weights are additive, so they encode trade-offs.** A heavy facet outweighs a pile of
   light ones:
   - `formalism` (8) is above every other weight. A template in the wrong simulation paradigm
     (stochastic events, individual-based, network) loses to any ODE template that is wrong
     in one structural way, because changing formalism means rewriting the whole model, not
     editing it.
   - `transmission_route`, `population_structure` and `strains` (6) change the shape of the
     whole state space (a second host, per-group copies, per-strain history classes). One
     such mismatch outweighs a wrong latent period and a wrong seasonal forcing together
     (3 + 2 = 5).
   - `infection_outcome` (4) changes the flows out of `I` and sometimes adds or removes `R`.
   - `interventions` (4) is weighted for the composing LLM's difficulty, not just the size
     of the edit. An intervention left to the LLM is a new mechanism (flows, parameters,
     often timing) that small local models (7-8B) often get wrong or leave out. Adding a
     latent class, by contrast, is a textbook edit. So an intervention gap costs more
     than a latent-period gap (3). The common interventions have modifiers and cost nothing,
     so this weight only applies to the remaining ones (random, pulse, targeted vaccination,
     culling).
   - `latent_period` and `carrier` (3) add or remove one compartment and reroute one flow.
   - Weight-2 facets add a few terms or one compartment (births/deaths, a disease-death term,
     a seasonal factor, an `H`/`D` compartment).
   - Weight-1 facets change one term (`/N` vs no `/N`, an import constant).
5. **Ties are broken deterministically.** Equal costs go to the plan with fewer modifiers
   (prefer a card that already has the feature natively, e.g. a published model, over
   building it), then to the alphabetical template id. The same spec always yields the same
   selection.

**Worked example.** The spec wants an SEIR model with births and deaths and *random*
vaccination of susceptibles (`latent_period=True`, `demography=births_deaths`,
`interventions=[random_vaccination]`). No modifier adds random vaccination. These are real
`select()` outputs:

| Candidate | Modifiers planned | Remaining mismatches | Cost |
|---|---|---|---|
| `keeling_rohani/program_8_2` | — (K&R cards accept none) | latent_period (3) | **3** ← chosen |
| `basic/seir` | vital | interventions: + random_vaccination (4) | 4 |
| `keeling_rohani/program_3_5` | — | staged_periods (2), interventions (4) | 6 |
| `basic/seicr` | vital | carrier (3), interventions (4) | 7 |
| `basic/sir` | vital | latent_period (3), interventions (4) | 7 |
| `basic/seirs` | vital | infection_outcome (4), interventions (4) | 8 |

Without the modifiers, the raw `basic/seir` card would cost 6 (demography 2 + interventions
4). `vital` removes the demography mismatch, so it is not charged. K&R 8.2 already has the
vaccination flow but no `E` class. The LLM is therefore handed the published vaccination
model with the instruction "add a latent period", rather than an SEIR with the instruction
to invent the vaccination. With the earlier intervention weight of 2 the SEIR would have won
(2 < 3).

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
| `newborn_vaccination(groups)` | births_deaths → + newborn_vaccination | a proportion `pv` of births is born immune: `f*N*(1 - pv)` into S, `pv*f*N` into R (or a new `V` with deaths if there is no R); K&R 8.1 | `pv[_g]` |
| `mortality` | no → yes disease_mortality | `- alpha*X` from every infected class (not counted) | `alpha[_g]` |

`[_g]` = one per group when stratified, or per targeted group (`Intervention.targets`).
Parameter names avoid `nu` for anything but recovery (idm uses `nu` for vaccination).

**Parameter-only interventions** (bed nets, masks, distancing, insecticide, larvicide: `kind`
"" with an `acts_on` parameter) add no compartment, so they are not a facet and do not affect
selection. `modifiers.apply_parameter_effects` runs after the modifiers and `tidy`, and
rewrites every occurrence of the target parameter in the ODEs:

```
p  ->  p * Π_i (1 - eff_i [*Heaviside(t - start_i)])  +  Σ_j delta_j [*Heaviside(t - start_j)]
```

| Intervention field | Effect |
|---|---|
| `acts_on` | target parameter; per-group versions are included (`c` → every `c_g_from_h`, `mu` → `mu_h`), limited to `targets` groups when the model is stratified |
| `effect` | `reduce` (default) → factor `(1 - eff_<name>)`; `increase` → adds `delta_<name>` |
| `form` | used as written if it starts with `*`, `+` or `-` (e.g. `*(1-int_efficacy)`, `+kill_rate`); its new symbols are declared. A form in words is ignored and `effect` applies |
| `start` | wraps the change in `Heaviside(t - start)`. idm leaves timing to its scenarios, so the adapter passes no start |

Several effects on one parameter combine: reductions multiply (independent protection) and
increases add (independent extra rates). Bed net + insecticide on the vector model gives:

```
dS_h = f_h*N_h - a*(1 - eff_bed_net)*p_h*S_h*I_v/N_h + r*I_h - mu_h*S_h
dS_v = f_v*N_v - a*(1 - eff_bed_net)*p_v*S_v*I_h/N_h - (mu_v + delta_insecticide_spraying)*S_v
```

and bed net (t ≥ 250) + indoor residual spraying (t ≥ 300) on the same biting rate gives
`a*(1 - eff_bed_net*Heaviside(t - 250))*(1 - eff_irs*Heaviside(t - 300))`. Every rewrite is
checked with SymPy against substituting the new expression for `p`. An intervention whose
parameter does not exist (e.g. `acts_on="beta"` on a `c*rho` template) is listed in
`parameter_effects_skipped` and flagged by the verifier, so the compose step handles it. The
applied ones are recorded in `parameter_effects`.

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

**Keeling & Rohani notes**: every card follows its program's page on the book website
(<https://warwick.ac.uk/fac/cross_fac/zeeman_institute/staffv2/keeling/mid/>; Program 8.5's
page has no content, so there are 38 programs).
- **Equations** are transcribed from the page's equation image, in the page's notation: `nu`
  births separate from `mu` deaths (e.g. 8.1: `nu*(1 - p)`), `m` disease mortality and `K`
  carrying capacity (5.4), `alpha_0`/`alpha_1` birth forcing (5.3, 5.4), `b_1` (5.2), `p_V`
  and `T` (8.3). These symbols are declared in `nonconserved`. 4.3 has no published code; its
  ODEs come from the image.
- **Parameter descriptions** are the page's parameter table, word for word, stored in
  `scripts/keeling_rohani_website.json` and on each card as `parameter_table`. An indexed
  parameter takes its family's row with the entry named (`β_HL`: the β matrix row,
  "(this parameter: β_HL)"). The few symbols the table does not list say so and give their
  source. Titles, requirements (`constraints`) and units are the page's too.
- **Deviations** are listed in each card's `notes`:
  - Equations the page leaves implicit are written out, e.g. `R = 1 - S - I`, or `S_i` in
    3.1/3.2.
  - Evident typos in an image are corrected to match the program's code: 4.1 `dN_SR`, an
    extra `-gamma*N` in 5.4's `dN`, and a missing `/N` in chapter 6. In 4.3, which has no
    code, the parentheses missing from `dR_12` are restored to match the losses in the
    other equations.
  - Where the page and the code differ, the page is followed and the code is noted (5.2, 7.2,
    7.3, 8.4).
- **Sizes:** grouped models are written out at a fixed size (3.2: 5 groups, 7.1/7.2: 3
  patches, 7.3: 3x3 lattice; the build script generates any size).
- **Chapter 6:** entries store the mean-field `ode` plus the stochastic `events`.
- **Non-ODE programs:** 7.4-7.7 (individual-based, network, cellular automaton) have no `ode`.
- **Aliases:** programs 2.1-2.7 are aliases of basic templates + modifiers (K&R notation:
  `beta = c*rho`, `gamma = nu`, births `nu = f`, `Gamma = nu_c`).
- **Tests:** `tests/test_catalog.py` checks every card against the website file.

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
| `Intervention` | `schema.py` | One intervention: `name`, `kind` (vaccination, treatment, ... or `""` for parameter-only), `targets` (groups), `acts_on` (parameter), `effect` (reduce / increase, for parameter-only), `form`, `start` |
| facets | `ontology.py` | A dict `{facet: value}` in the controlled vocabulary, e.g. `{"latent_period": True, "demography": "births_deaths", ...}`; every facet is always present (defaults filled by `normalize`) |
| model card | `templates/<source>/*.json` | One template: `features`, `roles`, `groups`, `accepts_modifiers`, optional `equivalent_to`, `description`, `references`, and the structure (`compartments`, `parameters`, `ode`) |
| `Selection` | `catalog.py` | The chosen `template` id, the `modifiers` to apply in order, their `args`, the `cost`, the remaining `gaps` and the next-best `alternatives` |
| `ModelSpec` | `schema.py` | The output: `compartments`, `parameters` `{symbol: description}`, `ode` `{"dX": "expr"}`, `template` (how it was built), `notes` |

### Step by step
**0. Entry points.** `pipeline.generate(question, spec=None, max_repairs=2, compose=None)` runs
everything. It is called by `eval/run_eval.py` (one call per eval case) and by
`adapters/idm_adapter.modal_structure_agent` (inside the idm pipeline). Passing `spec=` skips
step 1.

**1. Parse — `parse.py` → `ProblemSpec`.** `parse_question()` fills the JSON schema in `_PROMPT` with the question and sends it through `llm.chat_json()`. `llm.py` posts to Ollama's
`/api/chat` in JSON mode at temperature 0 (model `CGIDM_MODEL`, default `qwen3:8b`), removes
`<think>…</think>` blocks and parses the first `{…}` in the reply. The dict becomes a
`ProblemSpec` via `ProblemSpec.from_dict()`, which also turns each intervention dict into an
`Intervention`. Then `check_interventions()` compares the spec with keywords in the
question (vaccin-, treat-, quarantin-/isolat-, prophyla-, cull-, pulse vaccination). It adds
an intervention the LLM left out, and turns a plain `vaccination` into `newborn_vaccination`
when the question says vaccination happens at birth or before entry. Each change is listed
in `assumptions["parse_corrections"]`. This is the only step that reads free text; everything after it works on the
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
rewritten ODE is identical to the original. Next, `modifiers.apply_parameter_effects()`
applies the parameter-only interventions that `catalog.spec_args()` put in
`sel.args["parameter_effects"]` (see [Template knowledge base](#template-knowledge-base)).
Finally, if a card declares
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

### Worked example: measles with newborn vaccination
Question: *"Conduct a compartmental model of measles with births and deaths. Assume the vaccine
is 100% effective …, there is no waning immunity, and vaccination occurs prior to entry into
the simulated population."*

1. **Parse** → `ProblemSpec(disease="measles", latent_period=True, vital_dynamics=True,
   interventions=[Intervention("vaccination", acts_on="f", kind="newborn_vaccination")], ...)`
   (`MEASLES_SPEC` in `tests/test_catalog.py`). If the LLM leaves the vaccination out, or calls it plain
   `vaccination`, `parse.check_interventions` adds or corrects it: the question names a
   vaccine and says it happens "prior to entry".
2. **Facets** (non-default only) → `{"latent_period": True, "demography": "births_deaths",
   "interventions": ["newborn_vaccination"]}`.
3. **Select** → `basic/seir` + `["vital", "newborn_vaccination"]`, cost 0, no gaps.
   Alternatives: `keeling_rohani/program_8_1` (cost 3: has the vaccination but no latent
   period), `basic/seicr` + modifiers (3), `basic/sir` + modifiers (3).
4. **Build**:
   ```
   dS = f*N*(1 - pv) - c*rho*S*I/N - mu*S
   dE = c*rho*S*I/N - sigma*E - mu*E
   dI = sigma*E - nu*I - mu*I
   dR = nu*I - mu*R + pv*f*N
   ```
5. **Compose**: no gaps and the verifier passes, so the LLM is not called again; this is
   the model returned. It has the key's compartments (S, E, I, R) and its `pv`.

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
| `cgidm/modifiers.py` | deterministic operators | `MODIFIERS` (registry, order = application order), `stratify`, `add_vaccination`, `add_prophylaxis`, `add_treatment`, `add_quarantine`, `add_hospitalization`, `add_death_outcome`, `add_imports`, `add_vital`, `add_disease_mortality`, `set_density_dependent`, `tidy`, `apply_modifier`, `apply_parameter_effects`, `applicable`, `wanted` | `catalog.py` |
| `cgidm/catalog.py` | load, translate, select, build | `load_catalog`, `candidates`, `spec_features`, `spec_args`, `select`, `build`, `Selection` | `pipeline.py`, `idm_adapter`, tests |
| `cgidm/pipeline.py` | orchestration + prompts | `generate`, `select_for`, `build_template`, `_COMPOSE`, `_REPAIR` | `eval/run_eval.py`, `idm_adapter` |
| `cgidm/verify.py` | structural checks | `verify`, `check_*`, `parse_expr` | `pipeline.py`, `modifiers.py`, `idm_adapter`, tests |
| `cgidm/adapters/idm_adapter.py` | idm ↔ cg-idm | `spec_from_idm_state`, `problem_structure_agent`, `modal_structure_agent`, `to_idm_structure`, `derive_flows` | idm (`graph.py`) |
| `scripts/build_keeling_rohani.py` | build-time only | writes `templates/keeling_rohani/*.json` from transcribed equations, tags → facets, roles, `equivalent_to` | run by hand |
| `eval/run_eval.py` | ablation eval | runs `generate` per case × mode, scores against `key.json` | run by hand |
| `eval/pipeline_modes.py` | ablation modes | `MODES`, `generate` (raw, llm, template, modifier, full), `_guided` (guided mode) | `eval/run_eval.py` |
| `eval/scoring.py` | scoring | `score`, `normalize_notation`, `drop_switches`, `normalize_output` | eval scripts, route skill |
| `eval/structural_score.py` | notation-free score | equivalent / nested / same_flows / different | skill reports |
| `eval/normalize_eval.py` | rescoring | applies the notation rules to a `run_eval.py` folder | run by hand |
| `eval/run_skill_ablation.py` | skill ablation | Claude Code headless per case × condition | run by hand |
| `eval/report_xlsx.py`, `eval/skill_report_xlsx.py`, `eval/skill_ablation_report.py` | reports | Excel and Markdown reports | eval scripts, by hand |
| `.claude/skills/cgidm-model-route/` | agent skill | `SKILL.md`, `hooks.json`, `scripts/route.py`, `hook_route.py`, `check_model.py`, `compare_ref.py` | `eval/run_skill_ablation.py`, `guided` mode |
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
| `interventions[]` | `Intervention(kind, targets, acts_on)`: kind from name/type/compartment (vaccination, prophylaxis, treatment, quarantine; travel restriction → `imports`; anything else non-structural); targets from scenario `compartmentHints` (`V_<group>`, `I_T_<group>`, ...) or `targetGroup`; `reducesParam` beta/gamma → `c`/`nu` with `effect="reduce"` (so masking becomes `c_g_from_h*(1 - eff_masking)`) |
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
| `model_structure.interventionMapping` | per intervention: compartments added, its parameters; for parameter-only ones, the parameters it modifies plus its `eff_`/`delta_` parameter |
| `model_structure.initialConditions` | `S = N - I0 - E0`, `I = I0`, `E = E0`; with groups split equally |
| `model_structure.modelType`, `justification`, `references`, `verificationIssues` | template + modifiers, descriptions, citations, verifier |
| `transmission_type`, `_compartment_design` | spec; selection |

Compartment and parameter names follow idm's conventions (`V_<group>`, `P_<group>`,
`I_T_<group>`, `I_Q_<group>`, `H`, `D`, `q_rate`, `theta_T`, `VE`, `VE_P`,
`quarantine_effectiveness`); transmission keeps the template notation `c*rho` (idm's `beta`).
`tests/test_idm_adapter.py` runs both agents on `tests/fixtures/idm_state_prison_flu.json`
without an LLM.
