# Verifier issues → cause → fix

Source: `cgidm/verify.py`. "Heuristic" marks checks that can fire on a correct model.

| Message (start) | Usual cause | Fix |
|---|---|---|
| `Missing ODE for compartments` | compartment declared, no `dX` | add the ODE, or drop the compartment |
| `ODE for undeclared compartments` | `dX` for a name not in compartments | declare it, or fix a typo/case (`dS_H` vs `S_h`) |
| `ODE parse error in dX` | LaTeX, `^` inside names, `H(...)`, implicit multiplication `2S` | plain sympy: `2*S`, `Heaviside(...)` |
| `Unknown functions in ODEs` | called a name that is not allowed (`step(t-30)`, `H(t)`) | `Heaviside(t - 30)`; never multiply by `(…)` directly after a symbol without `*` (`c(1-e)` is a call) |
| `Undeclared symbols in ODEs` | parameter used but not declared | declare it with a description |
| `Declared parameters not used in ODEs` | leftover template parameter | remove it, or use it |
| `No transmission term` | no product of two compartments anywhere | the infection term is missing or was replaced by a constant |
| `Flows not balanced; residual = …` | a flow leaves one class but enters none, sign error, or a birth/death parameter with an unrecognised name | read the residual: a lone `nu*I` means recovery doesn't arrive; for K&R births named `nu` add `"nonconserved": ["nu"]` |
| `Problem requires births/deaths but no birth/death parameters found` | spec has vital dynamics, model has none (or they use unrecognised names) | add `f`/`mu`, or list custom names in `nonconserved` |
| `Birth/death parameters present but not requested` (heuristic) | closed model with `f`, `mu`, `b_*`… | remove them; or rename a non-vital `b_*` parameter (e.g. per-bite probability) |
| `Problem requires disease-induced mortality but no alpha` | | add `alpha` |
| `Intervention '…' (kind) has no V/P/I_T/I_Q compartment` (naming heuristic) | structural intervention missing, or present under the question's own name (e.g. `Q`) | if missing, add it; if the question names it ("Q"), keep the question's name and report this as a naming false alarm — the question's symbols win |
| `Intervention '…' acts on 'x', which is not a parameter` | spec's `acts_on` uses template notation the model doesn't (`a` vs `r`) | rename the parameter, or correct `acts_on` in the spec if the spec was wrong |
| `Intervention '…' does not change 'x' in the ODEs` | efficacy parameter declared but not multiplied in | `x*(1 - eff*Heaviside(t - t0))` everywhere x appears |
| `Intervention '…' not represented in parameters/ODEs` (heuristic) | no parameter whose name/description contains a 5-letter stem of the intervention's name or kind | describe the parameter in plain words ("proportion of newborns vaccinated") |
| `Intervention '…' start time t=… not encoded` | the switch time number does not appear | write `Heaviside(t - 30)` with the number, not a symbol `t0` (or also put the value in the description) |
| `Required compartments missing` | spec lists names the model doesn't have | add/rename |
| `Verification error: …` | a check crashed on odd input | read the error; usually a parse issue upstream |

A model can verify and still be wrong (e.g. wrong denominator, swapped rates). That is what
`simulate.py` and `compare_key.py` are for.
