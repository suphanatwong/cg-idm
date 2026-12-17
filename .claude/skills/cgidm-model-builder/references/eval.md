# Ablation eval

## Contents
1. What is compared
2. Running
3. Outputs
4. Diagnosing failures
5. Adding a case
6. Known pitfalls

## 1. What is compared

> **Status (2026-12-13):** `run_eval.py` fails on import: the trimmed `cgidm/pipeline.py`
> lacks `MODES`, `normalize_output` and `select_for`. The scorer and shape normalizer now
> live in `eval/scoring.py` (used by the skill scripts); the modes below describe the
> pipeline as `run_eval.py` expects it.
>
> A second eval, `eval/run_skill_ablation.py`, runs Claude Code itself (Anthropic API or
> Ollama) on each case under skill conditions (no skill, SKILL.md only, full skill, lite
> skill …) in isolated temp workspaces; `eval/skill_ablation_report.py` writes
> `eval/results/skill_ablation_report.md`; `eval/skill_report_xlsx.py` writes the Excel
> workbook (`skill_ablation_report.xlsx` + `<folder>/report.xlsx`). `--status` monitors a
> running folder.

`cgidm.pipeline.MODES` — one LLM (Ollama) under five conditions:

| Mode | Pipeline |
|---|---|
| `raw` | question → LLM → ODEs (no parse, no repair) |
| `llm` | parse → LLM writes the model → verify → repair |
| `template` | parse → template (no modifiers) → LLM composes → verify → repair |
| `modifier` | parse → LLM writes the core model → modifiers applied → LLM composes → verify → repair |
| `full` | parse → template + modifiers → LLM composes → verify → repair |

All except `raw` share one parsed spec per case and repeat. Scoring
(`eval/run_eval.py: score`) compares with `key.json`: compartments, parameters (totals `N*`
and `t` excluded) and per-ODE symbolic equality with totals expanded. `model_correct` =
same compartments and every ODE equal.

## 2. Running

Needs `ollama serve` and the model pulled (`ollama list`). From the repo root:

```bash
python3 eval/run_eval.py --model qwen3:4b                 # all cases, all modes
python3 eval/run_eval.py lab3_2_malaria_bednet --modes llm,full
python3 eval/run_eval.py --gold-spec                      # isolate parsing: use expected_spec.json
python3 eval/run_eval.py --no-repair --repeats 3
python3 eval/run_eval.py --model qwen3:4b,qwen3:8b        # one folder per model
python3 eval/run_eval.py --compose auto                   # template/full may skip the LLM
```

Env vars: `CGIDM_MODEL` (default qwen3:8b), `CGIDM_TIMEOUT` (600 s per call),
`CGIDM_NUM_PREDICT` (0 = no cap), `CGIDM_THINK` (`false` disables qwen3 thinking — much
faster on small models). A full run on qwen3:4b takes tens of minutes; run it in the
background and check with `eval_status.py`.

## 3. Outputs

`eval/results/<timestamp>_<model>/`:
- `<mode>/<case>[_r<i>].json` — everything about one run: `model`, `issues`, `score`,
  `score_before_repair`, `stage`, `spec`, `spec_diff`, `trace` (calls with prompts and
  replies, repairs, `repairs_rejected`, `format_retries`, `output_fixes`, `composed`,
  `core`), `parse_calls`, timings, `key_issues`.
- `summary.json`, `summary.md` — one row per run.
- `report.xlsx` — sheets Summary, Matrix, Runs, Stages, Equations, Parse, Prompts.
  Rebuild with `python3 eval/report_xlsx.py <folder>`.

## 4. Diagnosing failures

Stages (first failure wins): `correct`, `error` (exception — see `error`/`traceback`),
`no ODEs extracted` (format), `wrong compartments`, `wrong equations`.

Work backwards through the pipeline, and name the responsible component:

1. **Parse** — `spec_diff` non-empty? A wrong spec misleads every non-raw mode. Re-run
   with `--gold-spec` to confirm.
2. **Selection** — run `select_template.py` on the run's `spec` (copy it from the run
   JSON): wrong template/modifiers, or gaps that the LLM then failed to close?
3. **Compose** — first `compose` call in `trace.calls`: did the LLM rename into the
   question's notation, keep the template's structure?
4. **Repair** — `issues_before_repair` vs `issues`; `score_before_repair.model_correct`
   true but final false = repair broke it; `repairs_rejected` shows blocked ones.
5. **Format** — `format_retries`, `output_fixes`; `no ODEs extracted` means the
   normalizer couldn't read the reply.
6. **Key** — `key_issues` non-empty means the key itself fails the verifier under that
   spec (often a heuristic false alarm, sometimes a key bug).

`eval_status.py <folder> --case <case> --mode <mode>` prints all of this for one run.
To check a hypothesis about an LLM output, copy `model` from the run JSON and run
`compare_key.py` / `verify_model.py` on it.

## 5. Adding a case

`eval/cases/<labN_M_short_name>/`:
- `question.md` — unambiguous: list compartments, the force of infection formula, each
  flow, what is excluded (no latent period, no disease deaths…), and end with
  "Use exactly the symbols …. Return the compartments, the parameters (symbol:
  description) and one ODE per compartment."
- `key.json` — the reference ModelSpec, in the question's symbols.
- `expected_spec.json` — the gold ProblemSpec (only non-default fields needed).

Then check:

```bash
python3 $S/verify_model.py eval/cases/<case>/key.json --spec eval/cases/<case>/expected_spec.json
python3 $S/select_template.py eval/cases/<case>/expected_spec.json
python3 eval/run_eval.py <case> --gold-spec --modes full
```

The key should verify (or have only an understood heuristic issue). Never copy the case's
symbols or numbers into `cgidm/` to make it pass — that is eval leakage.

## 6. Known pitfalls

- Results folders made before a code fix don't reflect it; re-run.
- Small models return strings for booleans, omit `disease`, wrap the JSON, invent values
  (`population_structure: "two sexes"`), or answer in LaTeX. `ProblemSpec.from_dict`
  coerces or defaults these (invalid values are kept in `assumptions["invalid_fields"]`,
  unknown keys in `assumptions["ignored_fields"]`) and `pipeline.normalize_output` fixes
  reply shapes (`trace.output_fixes`). A spec that no longer crashes can still be *wrong*
  (missing `transmission`/`hosts` → direct, human-only): always look at `spec_diff`
  before blaming selection or composition.
- HTTP 404 from Ollama = model not (fully) pulled.
- Timeouts are recorded as that run's `error`; raise `CGIDM_TIMEOUT` or set
  `CGIDM_THINK=false`.
