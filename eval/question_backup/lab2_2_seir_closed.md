Build a deterministic SEIR compartmental ODE model of a directly transmitted infection in a closed, well-mixed population (no births and no deaths).

Assumptions:
- Compartments: susceptible S, exposed (infected but not yet infectious) E, infectious I, recovered R; total population N = S + E + I + R is constant.
- Transmission is frequency-dependent: the force of infection is lambda = beta*I/N, where beta is the transmission rate. Newly infected individuals enter E.
- Exposed individuals become infectious at rate sigma (mean latent period 1/sigma).
- Infectious individuals recover at rate nu and are then permanently immune (no waning immunity).
- There is no disease-induced death and no intervention.

Use exactly the symbols S, E, I, R, N, beta, sigma, nu. Return the compartments, the parameters (symbol: description) and one ODE per compartment.
