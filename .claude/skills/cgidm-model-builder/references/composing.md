# Composing: from the built template to the question's model

## Contents
1. Notation first
2. Recipes per gap (facet)
3. Vector-borne (host–vector)
4. Sexual / two-sex and other groups
5. Interventions
6. Conventions the verifier relies on

## 1. Notation first

Before closing gaps, map every template symbol to the question's symbol and rewrite the
transmission term in the question's form. Common mappings:

| Template (source) | Typical lab notation |
|---|---|
| `beta*S*I` (K&R, density or rescaled) | `c*rho*S*I/N` (frequency) |
| `gamma` recovery | `nu` |
| `nu` births (K&R) | `f*N` births (per-capita f) |
| `X, Y, Z` (K&R S, I, R) | `S, I, R` |
| `X_H, Y_H, X_M, Y_M` | the question's host/vector names (`S_h, I_h, S_v, I_v`, …) |
| `r` biting rate, `T_HM` per-bite transmission | the question's biting rate and per-bite probability |
| basic `vector_host`: `a, p_h, p_v, r` | whatever the question names |

K&R models often use proportions with births `nu` (constant inflow) rather than `f*N`;
if the question states per-capita births `f*N`, rewrite. Keep the question's parameter
*structure* too: if it defines separate death rates per class, do not merge them into one.

## 2. Recipes per gap

| Gap (facet) | Change |
|---|---|
| infection_outcome SIR→SIRS | add `+ omega*R` to dS, `- omega*R` to dR |
| SIR→SIS | drop R; recovery `nu*I` goes back to S |
| SIR→SI | drop R and recovery |
| latent_period | add E: infection goes S→E, then `sigma*E` E→I |
| demography closed→births_deaths | `+ f*N` into S (or the question's birth form), `- mu*X` from every living class |
| disease_mortality | `- alpha*I` from each infected class (`alpha` name is recognised) |
| transmission_scaling frequency↔density | add/remove `/N` in every infection term |
| imports | `+ import_rate` into E or I |
| interventions | § 5 |
| outcomes hospitalization / death | H class fed from I and discharged; D class collecting `alpha*I` (no births/deaths out of D) |
| population_structure | § 4 |

After each change, every flow must leave one compartment and enter another (conservation),
except births, deaths, disease deaths and imports.

## 3. Vector-borne

Ross–Macdonald shape (basic/vector_host, neutral notation):

```
dS_h = -a*p_h*S_h*I_v/N_h + r*I_h
dI_h =  a*p_h*S_h*I_v/N_h - r*I_h
dS_v = -a*p_v*S_v*I_h/N_h
dI_v =  a*p_v*S_v*I_h/N_h
```

Points that decide correctness against a lab key:
- Both force-of-infection terms divide by the **host** total `N_h` (bites per vector,
  shared among hosts). Check what the question says; some write `N_v` for one direction.
- Which rate is per-vector (biting) and whether a "vector/host ratio" m appears.
- Vector births/deaths: `f_v*N_v` into S_v, `mu_v` out of S_v and I_v. Vectors are usually
  SI (no recovery).
- Host deaths may differ by class; keep them separate if the question does.
- K&R 4.4 is density-dependent with constant inflows; it is often selected because it has
  births; rewrite it to frequency dependence and per-capita births when the question says so.

## 4. Sexual / two-sex and other groups

Two groups with transmission only between them (e.g. heterosexual partnerships), groups
`a` and `b`, generic symbols:

```
dS_a = (births into a) - k_a*q_a*S_a*I_b/N_b - (deaths of S_a)
dI_a =                   k_a*q_a*S_a*I_b/N_b - (deaths of I_a)
```

and the mirror for `b`. Read carefully, because these details decide the key match: who
supplies births and how they split between groups, which group's total is the denominator,
whether contact rates and transmission probabilities are per group (and whether one
contact rate is defined from the other to balance partnerships), and whether death rates
differ by infection status. The `stratify` modifier produces generic groups with a contact
matrix `c_g_from_h`; for cross-only transmission it is usually easier to write the terms
directly.

## 5. Interventions

- **Structural** (`vaccination`, `prophylaxis`, `treatment`, `quarantine`,
  `newborn_vaccination`): normally added by the modifier. If you write it by hand, keep the
  compartment prefixes the verifier expects: V, P, I_T, I_Q.
- **Newborn, all-or-nothing**: if a fraction q of newborns is vaccinated and the vaccine
  fully protects a fraction e of them, births `B*(1 - q*e)` go to S and `B*q*e` to R
  (B = the birth term), in the question's symbols.
- **Rate intervention from time t0** (kind `""`): multiply the parameter where it is used:
  `c*(1 - eff*Heaviside(t - t0))`. Declare `eff` with a description that names the
  intervention ("bed net efficacy") — the verifier looks for the intervention's words in a
  parameter name or description, and for the start time `t0` as a number in the model.
  Apply it to *every* term with that parameter (both directions of vector transmission
  if bites are reduced).
- **Additive** (larvicide raises mortality): `mu_v + kill_rate*Heaviside(t - t0)`; describe
  `kill_rate` as "(adds to mu_v)" so conservation treats it as a death rate.

## 6. Conventions the verifier relies on

- Births/deaths are recognised by name: `f`, `mu`, `b`, `birth`, `death`, `Lambda`
  (+ `_suffix`). Other names (K&R's `nu` births) must be listed in `"nonconserved": [...]`
  or conservation fails. Do not name a non-vital parameter `b_…` — it is read as births.
- Disease death: `alpha` / `alpha_*`. Imports: `import_rate` / `import_rate_*`.
- Totals `N`, `N_x` need no declaration; `t` is time.
- Allowed functions: exp, log, sqrt, sin, cos, Heaviside, Piecewise, Min, Max.
- Every declared parameter should appear in an ODE (or in another parameter's description).
