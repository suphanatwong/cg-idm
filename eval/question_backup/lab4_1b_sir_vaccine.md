Build a deterministic SIR compartmental ODE model for a directly transmitted infection that incorporates births (f), natural deaths (mu), and an all-or-nothing vaccination program. A proportion pv of newborns is vaccinated before entering the population. The vaccine provides all-or-nothing protection is fully protected against infection with efficacy of pp, while the remaining proportion receives no protection.

Assumptions:
- Compartments: susceptible S, infectious I, recovered/immune R; total population N = S + I + R. Do not add a separate vaccinated compartment: protected newborns enter R.
- Transmission is frequency-dependent: the force of infection is lambda = c*rho*I/N, where c is the contact rate and rho is the probability of transmission per contact.
- Infectious individuals recover at rate nu and are then permanently immune. There is no latent period, no waning immunity (natural or vaccine-derived) and no disease-induced death.
- Births occur at per-capita rate f (total births f*N). Every compartment dies of natural causes at rate mu.
- A proportion pv = 0.8 of newborns is vaccinated before entering the population. The vaccine is all-or-nothing with efficacy pp = 0.75: a vaccinated newborn is either fully protected (probability pp, enters R) or not protected at all (enters S). Unvaccinated newborns enter S. No one is vaccinated after entry.

Use exactly the symbols S, I, R, N, c, rho, nu, f, mu, pv, pp. Return the compartments, the parameters (symbol: description) and one ODE per compartment.
