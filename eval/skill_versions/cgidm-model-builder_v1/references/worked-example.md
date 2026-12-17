# Worked example (neutral, not an eval case)

**Question.** Dengue spreads between humans and *Aedes* mosquitoes. Humans are SIR with
births and natural deaths; mosquitoes are SI with births and deaths and never recover.
Transmission is frequency dependent on the human population. From day 30 an insect
repellent prevents a fraction `rep_eff` of bites. Use symbols S_h, I_h, R_h, S_v, I_v, a
(biting rate), p_h, p_v (per-bite transmission to human / to mosquito), gamma, f_h, mu_h,
f_v, mu_v, rep_eff.

## A1 spec.json

```json
{"disease": "dengue", "transmission": "vector", "hosts": ["human", "mosquito"],
 "vital_dynamics": true, "latent_period": false, "recovery": "immune",
 "interventions": [{"name": "insect repellent", "acts_on": "a", "form": "*(1-rep_eff)",
                    "start": 30, "kind": "", "effect": "reduce"}]}
```

## A2 select_template.py spec.json --out built.json

```
TEMPLATE   keeling_rohani/program_4_4
MODIFIERS  (none)
COST       1
GAPS       - transmission_scaling: SPEC needs frequency, template has density
PARAMETER EFFECTS NOT APPLIED (add them by hand): ['insect repellent']
ALTERNATIVES basic/vector_host+['vital'] (cost 4), ...
```

Built ODEs (K&R notation): `dX_H = nu_H - r*T_HM*Y_M*X_H - mu_H*X_H`, … — density
dependent, constant inflow `nu_H`, biting rate `r`, so the repellent on `a` could not be
applied.

## A3 compose

- Rename: X_H,Y_H,Z_H,X_M,Y_M → S_h,I_h,R_h,S_v,I_v; r → a; T_HM → p_h; T_MH → p_v;
  gamma_H → gamma; mu_H → mu_h; mu_M → mu_v.
- Close the gap: divide both infection terms by N_h (frequency dependence).
- Births: constant `nu_H` → per-capita `f_h*N_h` (as the question defines f_h), same for
  vectors; the names f_*/mu_* are recognised, so no `nonconserved` list is needed.
- Intervention: `a` → `a*(1 - rep_eff*Heaviside(t - 30))` in **both** directions.

```json
{"compartments": ["S_h", "I_h", "R_h", "S_v", "I_v"],
 "parameters": {"a": "mosquito biting rate", "rep_eff": "insect repellent efficacy: fraction of bites prevented from t = 30",
  "p_h": "per-bite transmission, mosquito -> human", "p_v": "per-bite transmission, human -> mosquito",
  "gamma": "human recovery rate", "f_h": "human birth rate", "mu_h": "human death rate",
  "f_v": "mosquito birth rate", "mu_v": "mosquito death rate"},
 "ode": {
  "dS_h": "f_h*N_h - a*(1 - rep_eff*Heaviside(t - 30))*p_h*S_h*I_v/N_h - mu_h*S_h",
  "dI_h": "a*(1 - rep_eff*Heaviside(t - 30))*p_h*S_h*I_v/N_h - gamma*I_h - mu_h*I_h",
  "dR_h": "gamma*I_h - mu_h*R_h",
  "dS_v": "f_v*N_v - a*(1 - rep_eff*Heaviside(t - 30))*p_v*S_v*I_h/N_h - mu_v*S_v",
  "dI_v": "a*(1 - rep_eff*Heaviside(t - 30))*p_v*S_v*I_h/N_h - mu_v*I_v"}}
```

## A4 verify_model.py final.json --spec spec.json

```
VERIFIED: no issues
```

(Before the rename, the built model gave
`Intervention 'insect repellent' acts on 'a', which is not a parameter of the model`.)

## A5 simulate.py final.json --param a=0.5,rep_eff=0.6,p_h=0.4,p_v=0.4,gamma=0.14,f_h=0.00004,mu_h=0.00004,f_v=0.07,mu_v=0.07 --init S_h=9990,I_h=10,S_v=20000 --t 200

```
negative compartments: none
total population: start 30000.000, end 30000.000, relative drift -0.00%
peak I_h: 790.693 at t=30.0
```

The human peak lands exactly at the repellent start, so the switch works, and with births
equal to deaths the total is constant, as expected.

## A7 deliver

Equations, parameter table, "built from keeling_rohani/program_4_4 (Keeling & Rohani
Program 4.4), rewritten to frequency dependence and per-capita births; repellent applied to
the biting rate in both directions; verifier: no issues."
