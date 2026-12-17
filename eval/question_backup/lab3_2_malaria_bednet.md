Build a deterministic compartmental ODE model of malaria transmission between humans (h) and mosquitoes (m), with births (f_h, f_m) and deaths (mu_S_h, mu_I_h, mu_m) in both populations, to assess the impact of a bed net intervention (int_efficacy). Includes SIS states for humans and SI states for mosquitos. We will assume the transmission probability is 1 between infectious humans/mosquitos.

Assumptions:
- Humans follow SIS dynamics: compartments S_h and I_h, total N_h = S_h + I_h. Infectious humans recover at rate nu and become susceptible again (no immunity).
- Mosquitoes follow SI dynamics: compartments S_m and I_m, total N_m = S_m + I_m. Infected mosquitoes stay infectious for life.
- There is no latent (exposed) period in either host.
- Transmission happens only through mosquito bites. Each mosquito bites humans at rate c_m (bites per mosquito per day); the transmission probability per bite is rho, assumed equal to 1 in both directions but kept as the symbol rho.
- Humans are infected at rate c_m*rho*S_h*I_m/N_h; mosquitoes are infected at rate c_m*rho*S_m*I_h/N_h (both scale with the proportion of humans of the relevant type).
- Human births occur at per-capita rate f_h (total births f_h*N_h) and all newborns are susceptible. Susceptible humans die at rate mu_S_h and infectious humans at rate mu_I_h.
- Mosquito births occur at per-capita rate f_m (total births f_m*N_m) and all newborn mosquitoes are susceptible (no vertical transmission). All mosquitoes die at rate mu_m.
- Bed nets do not change mosquito births or deaths.

Use exactly the symbols S_h, I_h, S_m, I_m, N_h, N_m, c_m, rho, nu, f_h, mu_S_h, mu_I_h, f_m, mu_m, int_efficacy, t. Return the compartments, the parameters (symbol: description) and one ODE per compartment.
