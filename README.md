# cg-idm

Constraint-guided compartmental model generation with local LLMs.

Given a natural-language infectious disease modeling question, cg-idm produces a
compartmental ODE model (compartments, parameters, ODEs). Rather than letting the LLM write
the model from scratch, it constrains generation:

```
question -> parse (ProblemSpec) -> template -> LLM compose -> verify -> repair -> ModelSpec
```

1. **Parse**: the LLM extracts a structured `ProblemSpec` from the question (disease, transmission route, hosts, vital dynamics, latent period, waning immunity, interventions, assumptions).
2. **Template**: a rule-based selector picks a starting structure (no LLM):
   vector or multi-host → `vector_host`; waning immunity or vital dynamics → `sirs_vital`; latent period → `seir`; otherwise `sir`.
3. **Compose**: the LLM changes the template only where the spec requires it.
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
| Conservation   | With birth/death parameters (`f`, `mu`, `b`, `birth`, `death`, `Lambda`, plus `_suffix`) set to 0, the ODEs sum to 0 |
| Vital dynamics | Birth/death parameters are present exactly when the spec asks for vital dynamics |
| Interventions  | Each spec intervention appears in the parameters/ODEs, and its start time is encoded |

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

## How the code works
`generate()` in `cgidm/pipeline.py` runs the whole pipeline:

1. `parse_question()` (`parse.py`) sends the question to the LLM with a fixed JSON schema and
   builds a `ProblemSpec`. This step is skipped when `spec=` is passed.
2. `select_template()` picks a template name with if/else rules. `load_templates()` reads
   every `cgidm/templates/*.json`, which use the same format as the output.
3. The compose prompt (`_COMPOSE`) gives the LLM the spec and the template's JSON and asks for
   a `ModelSpec`.
4. `verify()` (`verify.py`) runs every check and returns a list of issue strings.
5. While issues remain (at most `max_repairs` times), the repair prompt (`_REPAIR`) sends the
   model and its issues back to the LLM, and the result is verified again.

It returns `(model, spec, remaining_issues)`. All LLM calls go through `chat_json()` in
`llm.py`, which calls Ollama in JSON mode at temperature 0. It strips `<think>…</think>` blocks
and parses the first `{…}` in the reply.

## idm integration
`cgidm/adapters/idm_adapter.py` provides a drop-in `modal_structure_agent(state)` for the idm
pipeline:
```python
# in idm/graph.py
from cgidm.adapters.idm_adapter import modal_structure_agent
```
It builds a `ProblemSpec` from the idm state, runs `generate`, and writes
`state["model_structure"]` (idm format, including `verificationIssues`) and
`state["required_parameters"]`.

## Layout
- `cgidm/schema.py`    `ProblemSpec`, `Intervention`, `ModelSpec`
- `cgidm/llm.py`       Ollama client (`chat`, `chat_json`; strips `<think>` blocks)
- `cgidm/parse.py`     question text → `ProblemSpec`; idm state → `ProblemSpec`
- `cgidm/templates/`   predefined structures (SIR, SEIR, SIRS+vital, vector-host)
- `cgidm/verify.py`    structural checks
- `cgidm/pipeline.py`  `generate(question, spec=None, max_repairs=2) -> (ModelSpec, ProblemSpec, issues)`
- `cgidm/adapters/idm_adapter.py`  idm drop-in
- `eval/run_eval.py`   evaluation runner
- `eval/cases/<case>/` `question.md`, `expected_spec.json`, `key.json`
- `tests/`             verifier unit tests
