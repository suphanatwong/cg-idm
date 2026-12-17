---
name: cgidm-model-route
description: Two-step version of cgidm-model-builder for small local models. First describe the question in spec.json; a router then returns the closest published compartmental model (SIR, SEIR, SIRS, vector-host malaria, two-sex STI, vaccination...) to start from. Then write model.json and check it.
---

# Build an ODE model from a question: describe it, get a template, adapt it

Do the steps in order. You only Read and Write files; the checks run by themselves.

Write every file (`spec.json`, `model.json`) in the **current working directory**, next to
`question.md`, e.g. `./spec.json`. Never write inside `.claude/` (writes there are refused).

## Step 1. Read the question

Read `question.md` (or the question in your prompt). Note:
- what kind of infection it is and who gets infected (people only, or people and mosquitoes,
  or two sexes),
- whether there are births and deaths, a latent (exposed) stage, immunity that wanes,
- every intervention (vaccination, bed nets, masks, treatment...) and when it starts,
- the symbols the question tells you to use, if it lists any.

## Step 2. Write spec.json (describe the question, do not write equations yet)

Write `./spec.json` (current directory) with exactly these fields. Use only what the question says or clearly
implies; when the question says nothing, keep the default shown.

```json
{"transmission": "direct",
 "hosts": ["human"],
 "vital_dynamics": false,
 "latent_period": false,
 "recovery": "immune",
 "waning_immunity": false,
 "disease_mortality": false,
 "groups": [],
 "interventions": []}
```

| field | values | choose |
|---|---|---|
| transmission | `direct`, `vector`, `sexual` | `vector` for mosquito-borne (malaria, dengue); `sexual` for STIs |
| hosts | `["human"]` or `["human", "mosquito"]` | two hosts only for vector-borne |
| vital_dynamics | `true` / `false` | `true` if births or deaths are mentioned |
| latent_period | `true` / `false` | `true` if there is an exposed / latent / incubation stage (SEIR) |
| recovery | `immune`, `susceptible`, `none` | `immune`: recovered class R; `susceptible`: back to S (SIS, e.g. malaria in humans); `none`: infected for life |
| waning_immunity | `true` / `false` | `true` if immunity is lost and R returns to S (SIRS) |
| disease_mortality | `true` / `false` | `true` if the infection itself kills |
| groups | e.g. `["m", "w"]` | sub-populations of ONE species with their own compartments, e.g. men and women; `[]` otherwise. Never put the hosts (human, mosquito) here |
| interventions | list | one entry per intervention, see below |

Intervention entry: `{"name": "masks", "kind": "", "start": 30}`. `kind` is
`vaccination` (susceptibles vaccinated over time), `newborn_vaccination` (a fraction of
newborns is vaccinated; also set `vital_dynamics: true`), `treatment`, `quarantine`, or `""`
for anything that only lowers or raises a rate (bed nets, masks, repellents). `start` is the
time it begins, or `null`.

## Step 3. Read the router's answer

When you write `spec.json`, the reply to that Write is the router's answer: it says
`spec.json has been saved` followed by `[router]`. This is not an error. It gives:
- the published template chosen for your spec and its source,
- a REFERENCE MODEL (compartments, parameters, ODEs) to start from,
- anything still missing that you must add (an intervention, a feature).

If the reference model clearly does not match the question (wrong number of populations,
missing latent stage...), fix `spec.json` and write it again. If no `[router]` message
appears, run `python3 .claude/skills/cgidm-model-route/scripts/route.py spec.json`.

## Step 4. Write model.json

Write `./model.json` (current directory).

Start from the reference model:
- keep its compartments and every flow;
- if the question lists symbols, rename each symbol to the question's symbol with the same
  meaning (contact rate, recovery rate, birth rate...) and rename compartments the same way;
  if it lists none, keep the reference model's symbols;
- add what the router listed as missing: an intervention multiplies the rate it acts on,
  e.g. `c*(1 - eff*Heaviside(t - 30))` for one starting at time 30;
- sympy syntax: `*` for every product, no LaTeX; `N`, `N_h`... are totals, not compartments.

```json
{"compartments": ["A", "B"],
 "parameters": {"k": "what k means"},
 "ode": {"dA": "-k*A*B/N", "dB": "k*A*B/N"}}
```

If the write is rejected with a list of problems, fix them and write `model.json` again.

## General modelling rules

Use these when neither the question nor the reference model says otherwise. A symbol the
question gives always wins over the default symbols here.

| situation | flows |
|---|---|
| births | a per-capita birth rate times the population, into S: `+ f*N` in dS (two populations: `f_h*N_h`, `f_m*N_m`) |
| natural deaths | `- mu*X` in the ODE of every compartment X (a death rate per compartment if the question gives one) |
| infection (direct) | `c*rho*S*I/N` leaves S and enters the next stage (E or I): contact rate times transmission probability per contact |
| infection (vector-borne) | hosts are infected by infectious vectors and vectors by infectious hosts; both terms are divided by the host total, e.g. `c*rho*S_h*I_m/N_h` and `c*rho*S_m*I_h/N_h` |
| latent stage (SEIR) | infection goes S → E; E → I at rate `sigma` |
| recovery with immunity (SIR) | I → R at the recovery rate |
| recovery without immunity (SIS) | I → S at the recovery rate: people go straight back to S, there is no R |
| waning immunity (SIRS) | the last immune stage goes back to S: R → S at rate `omega` |
| intervention from time T | multiply the rate it lowers by `(1 - eff*Heaviside(t - T))` |
| a fraction p of newborns vaccinated, efficacy e | births split: `f*N*(1 - p*e)` into S and `f*N*p*e` into R |

Usual meaning of symbols (when the question lists symbols without defining them; a suffix
such as `_h`, `_m`, `_w` only names the population):

| symbol | meaning | where it appears |
|---|---|---|
| `c` | contact rate (or biting rate) | infection terms only, always times `rho` |
| `rho` | transmission probability per contact | infection terms only, always times `c`; never alone with one compartment |
| `nu` | recovery rate | `nu*I`, out of I (to R, or back to S in SIS) |
| `omega` | waning immunity rate | `omega*R`, R back to S |
| `sigma` | rate E -> I | `sigma*E` |
| `f`, `mu` | birth rate, death rate | `f*N` into S, `mu*X` out of every X |

So every infection term has two compartments and `c*rho`; every recovery, waning or death
term has one compartment and a rate (`nu`, `omega`, `mu`), never `rho`.

Going back to S therefore has two meanings: from I it is recovery without immunity (at the
recovery rate); from R (or another immune stage) it is waning immunity (at `omega`).

## Step 5. Finish

Reply with the ODEs, the template they came from, and what you changed.
