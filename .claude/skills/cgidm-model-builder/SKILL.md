---
name: cgidm-model-builder
description: Build, check and evaluate compartmental ODE models of infectious diseases with the cg-idm repo (ProblemSpec → template + modifiers → compose → verify → repair). Use this whenever the user gives a disease-modeling question or lab exercise (SIR, SEIR, SIRS, SIS, malaria / vector-host, STI two-sex, vaccination, bed nets, births and deaths, interventions) and wants the ODEs, wants a model checked against a key, or asks about the cg-idm pipeline, its templates, modifiers or verifier. Also use it to run, read or debug the ablation eval (eval/run_eval.py, results folders, report.xlsx, failure stages, Ollama/qwen runs) or to add a new eval case or template — even if the user only says "run the eval", "why did lab3 fail" or "write the equations for this question".
---

# cg-idm model builder

This repo turns a natural-language infectious-disease question into a compartmental ODE
model. The deterministic parts (template catalogue, modifiers, verifier, scorer) are Python;
the language parts (reading the question, adapting a template) are normally done by a small
local LLM. In this skill **you** do the language parts and use the scripts for everything
deterministic, so the result is checked by the same code the thesis evaluates.

All scripts live in `.claude/skills/cgidm-model-builder/scripts/` and find the repo
automatically (or via `$CGIDM_ROOT`). Run them from the repo root; `$S` below means that folder:

```bash
S=.claude/skills/cgidm-model-builder/scripts
```

Running a small local model (qwen3 4b/8b class) as the agent? Use the `cgidm-model-lite`
skill instead: a 4-step version of branch A with one check script.

## Pick the branch

| The user wants… | Go to |
|---|---|
| ODEs / a model for a question, lab or scenario | **A. Build a model** |
| a model (theirs or an LLM's) checked, or compared with a key | **A4–A6** only |
| to run the ablation, read results, explain failures, compare models | **B. Eval** → `references/eval.md` |
| a new eval case, or a new template / modifier | **C. Extend** → `references/eval.md` (cases), `references/catalogue.md` (templates) |

## A. Build a model

**Always start by reading the whole question** (the file, or the user's message). It is the
only source of truth: an example model in your instructions only shows the JSON format, and
a model written before reading the question is wrong by construction.

**Fast path — the question already spells out every flow** (lists compartments, the force
of infection, each rate and where it goes, the symbols to use): write the model directly
in the question's symbols and go to A4. Template selection would only hand you a model in
someone else's notation (and modifier extras, e.g. partial transmission from quarantine)
that you then have to undo. Still write `spec.json` (A1) for the verifier's spec checks.

**Template path — anything is left implicit** ("a malaria model with bed nets", "add
vaccination to this", no formulas): follow A1–A3, so that structure you were not told comes
from a published, cited template rather than from memory.

### A1. Write the ProblemSpec

Read the question and write `spec.json` (scratchpad). Fields and how to decide each one are
in `references/problem-spec.md`; read it the first time, it has the traps (e.g. "vaccinated
at birth" is `newborn_vaccination`, not `vaccination`; masks/bed nets are kind `""` with an
`acts_on` parameter). Record only what the question states or clearly implies — the
spec drives selection and the verifier's spec checks, so an invented feature becomes an
invented compartment.

### A2. Select and build the starting model

```bash
python3 $S/select_template.py spec.json --out built.json
```

It prints the chosen template, the modifiers applied, the **gaps** (wanted facets the built
model still lacks), any parameter effects it could not apply, and the built model.

### A3. Compose: close the gaps and adopt the question's notation

Branch on what A2 printed:

- **Cost 0, no gaps, nothing "NOT APPLIED"** → the built model already has the right
  structure. Only rename symbols (next bullet), then go to A4.
- **Gaps listed** → close each one by hand. `references/composing.md` has a recipe per facet
  (latent period, waning, demography, density, vector, groups, interventions, outcomes).
- **"PARAMETER EFFECTS NOT APPLIED"** → the template has no parameter with the intervention's
  `acts_on` name (e.g. Keeling & Rohani call the biting rate `r`, not `a`). Rename first, then
  apply the effect by hand as in `composing.md` § Interventions.
- **Vector-borne, sexual/two-sex, or multi-group** → also read the matching section of
  `composing.md`; these are where templates differ most from lab notation.

**Always rename to the question's symbols.** Templates come in their source's notation
(`beta`, `gamma`, `X_H`, `nu` as births). If the question says "use exactly the symbols …"
or defines rates (c, rho, nu, f, mu…), the final model must use those names and that
parameterisation (`c*rho*S*I/N`, not `beta*S*I`). A structurally right model in the wrong
notation is scored wrong against a key.

**Waning immunity rate is `omega`.** Immunity loss moves people from `R` back to `S` at
rate `omega`: `+ omega*R` in dS and `- omega*R` in dR. Use `omega` unless the question
names another symbol for it.

Model JSON format (what every script reads and the eval scores):

```json
{"compartments": ["S", "I", "R"],
 "parameters": {"c": "contact rate", "rho": "transmission probability per contact", "nu": "recovery rate"},
 "ode": {"dS": "-c*rho*S*I/N", "dI": "c*rho*S*I/N - nu*I", "dR": "nu*I"}}
```

Expressions are sympy syntax: `*` for products, `Heaviside(t - t0)` for a switch at `t0`,
no LaTeX, no `H()`. `N`, `N_h`, `N_v`… are totals and need no declaration (`N_x` = sum of
compartments ending in `_x`). Every other symbol must be a compartment, a declared
parameter, or `t`.

### A4. Verify, repair, repeat

```bash
python3 $S/verify_model.py model.json --spec spec.json
```

Do not deliver until it exits 0, or you can name each remaining issue as a false alarm
(below). Exit 0 means no issues. Otherwise fix each issue; `references/verifier-issues.md` maps every
message to its usual cause. Re-run until clean (stop after ~3 rounds and report what is left
rather than distorting the model to silence a check — some checks are heuristics, and the
file says which ones can be false alarms).

Fix one thing per round and keep the model otherwise unchanged: the pipeline itself rejects
a repair that makes things worse, and you should hold yourself to the same rule.

### A5. Sanity-simulate (recommended)

```bash
python3 $S/simulate.py model.json --param c=10,rho=0.05,nu=0.1 --init S=990,I=10 --t 365
```

Look for negative compartments, a total that drifts in a closed model, no epidemic when one
is expected, and an intervention whose start time leaves no mark. The verifier is symbolic
and cannot see sign errors that still balance; this can.

### A6. Compare with a key (when one exists)

```bash
python3 $S/compare_key.py model.json eval/cases/<case>      # or path/to/key.json
```

This is exactly the eval's scorer: symbolic equality per ODE with totals expanded, plus
missing/extra compartments and parameters. It prints `model - key` for each differing ODE.

### A7. Deliver

Give the user: the equations (as LaTeX-free text or a short math block), a parameter table
(symbol, meaning), the assumptions you added, the template + modifiers it came from, and the
verifier result. Save the model JSON where they asked (or the scratchpad and give the path).
Mention any check you left failing and why.

A worked example, from question to verified and simulated model, is in
`references/worked-example.md`; read it if the steps above feel abstract.

## B. Eval

Read `references/eval.md`. Two evals exist: the **pipeline ablation** (`eval/run_eval.py`;
it currently fails on import because `cgidm/pipeline.py` no longer defines `MODES`,
`normalize_output` and `select_for` — restore them before running it) and the **skill
ablation** (`eval/run_skill_ablation.py`, Claude Code agents with or without this skill).
In short:

```bash
python3 eval/run_eval.py --model qwen3:4b             # all cases × raw, llm, template, modifier, full
python3 $S/eval_status.py                             # newest results: rates, stages, matrix, failures
python3 $S/eval_status.py <folder> --case <case> --mode full   # one run: issues, repairs, ODE diffs
python3 $S/eval_status.py --compare <folderA> <folderB>        # two runs / two models
```

When explaining failures, go from the failure stage to the evidence (spec diff → selection →
issues before/after repair → differing ODEs → the prompts in report.xlsx "Prompts" sheet)
and name the component responsible (parse, selection, compose, repair, normalizer, key).

## C. Extend

- **New eval case** → `references/eval.md` § Adding a case. Verify the key with
  `verify_model.py key.json --spec expected_spec.json` before running anything.
- **New template or modifier** → `references/catalogue.md`. Run `python3 -m pytest -q`
  afterwards.

**Do not leak eval content into the library.** Prompts, modifiers, templates and verifier
rules in `cgidm/` must not contain eval-case symbols, numbers or phrasings (e.g. a case's
intervention parameter name or start time). Use neutral examples. The user removed such
leaks once already; keep it that way. Tests (`tests/`) may use any example.

## Script reference

| Script | Purpose |
|---|---|
| `list_templates.py [--where facet=value] [--show id] [--facets] [--modifiers]` | browse the catalogue, ontology and modifier registry |
| `select_template.py spec.json [--out f] [--no-modifiers]` | selection + build + gaps |
| `verify_model.py model.json [--spec s] [--fix-out f]` | shape-normalize + verifier (exit 0/1/2) |
| `simulate.py model.json --param k=v,… --init X=v,… [--t T]` | numeric sanity check |
| `compare_key.py model.json key.json\|case_dir` | eval scorer + per-ODE diff |
| `eval_status.py [folder] [--case c --mode m] [--compare A B]` | read eval results |

Specs and models can be passed as `-` to read stdin.
