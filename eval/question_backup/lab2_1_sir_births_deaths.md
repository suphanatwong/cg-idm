Build a deterministic SIR compartmental ODE model of a directly transmitted infection in a single, well-mixed human population with births (f) and deaths (m).

Assumptions:
- Compartments: susceptible S, infectious I, recovered R; total population N = S + I + R.
- Transmission is frequency-dependent: the force of infection is lambda = c*rho*I/N, where c is the contact rate and rho is the probability of transmission per contact.
- Infectious individuals recover at rate nu and are then permanently immune (no waning immunity).
- There is no latent (exposed) period and no disease-induced death.
- All newborns enter the susceptible class; births occur at per-capita rate f, so total births are f*N.
- Every compartment dies of natural causes at the same per-capita rate mu.

Use exactly the symbols S, I, R, N, c, rho, nu, f, mu. Return the compartments, the parameters (symbol: description) and one ODE per compartment.
