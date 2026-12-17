---
name: cgidm-model-lite
description: Short, step-by-step version of cgidm-model-builder for small local models. Use it to write the compartmental ODE model (SIR, SEIR, SIRS, malaria, STI, vaccination...) that a question file asks for, and to check it.
---

# Build an ODE model from a question file

Do all four steps in order. You are not finished until step 3 is done.

## Step 1. Read the question file

Open the question file (for example `question.md`) with the Read tool and read all of it.
The question is the only source of truth. An example model in your instructions only shows
the JSON format: never copy its compartments or symbols.

From the question, write down:
- the compartments (for example `A, B, C` or `A_x, B_x, A_y, B_y` for two populations)
- the exact symbols it tells you to use (look for "Use exactly the symbols ...")
- every flow: from which compartment, to which compartment, at what rate
- every formula the question gives (for example an infection rate): copy it exactly,
  including its denominator. Do not "correct" it.

## Step 2. Write the model

One ODE per compartment, using only the question's symbols. Rules:
- Each flow appears twice: with `-` in the ODE it leaves and `+` in the ODE it enters.
  Example: a flow `g*B` from `B` back to `A` gives `- g*B` in `dB` and `+ g*B` in `dA`.
- Only births (enter from nowhere) and deaths (leave to nowhere) appear once.
- Waning immunity returns people from `R` to `S` at rate `omega` (unless the question
  names another symbol): `+ omega*R` in `dS` and `- omega*R` in `dR`.
- Infection always multiplies two compartments, e.g. `k*A*B/N`.
- `N`, `N_x`, `N_y` are totals: use them, but do not list them as compartments or parameters.
- Sympy syntax: `*` for every product, `Heaviside(t - 7)` for a switch on at time 7,
  no LaTeX.

Write `model.json` with real line breaks or on one line (never the characters `\n`):

```json
{"compartments": ["A", "B"],
 "parameters": {"k": "what k means, from the question"},
 "ode": {"dA": "-k*A*B/N", "dB": "k*A*B/N"}}
```

## Step 3. Check the model

If the file `.claude/skills/cgidm-model-lite/scripts/check_model.py` exists, run:

```bash
python3 .claude/skills/cgidm-model-lite/scripts/check_model.py model.json --question question.md
```

It prints `PASS`, or numbered problems each with a fix. Fix the problems in `model.json` and
run it again. Repeat until `PASS` (at most 3 rounds). Do not reply before you have run it
at least once.

If a Write of `model.json` is rejected with a list of problems, the check ran for you:
fix those problems and write the file again.

If the script does not exist, check by hand: every compartment has one ODE; every symbol is
one the question lists; every flow has its `-` and `+` partner; the JSON is valid.

## Step 4. Finish

Reply with the ODEs and the last line the check printed (or, without the script, the hand
check you did).
