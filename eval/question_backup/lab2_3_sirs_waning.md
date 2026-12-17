Build a deterministic SIRS compartmental ODE model of a directly transmitted infection with waning immunity (omega) in a closed, well-mixed population (no births and no deaths).

Assumptions:
- Compartments: susceptible S, infectious I, recovered (immune) R; total population N = S + I + R is constant.
- Transmission is frequency-dependent: the force of infection is lambda = c*rho*I/N, where c is the contact rate and rho is the probability of transmission per contact.
- Infectious individuals recover at rate nu into R.
- Immunity wanes: recovered individuals return to S at rate omega (mean duration of immunity 1/omega).
- There is no latent (exposed) period, no disease-induced death and no intervention.

Use exactly the symbols S, I, R, N, c, rho, nu, omega. Return the compartments, the parameters (symbol: description) and one ODE per compartment.
