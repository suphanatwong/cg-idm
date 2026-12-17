Build a deterministic compartmental ODE model of malaria transmission between humans (h) and mosquitoes (m), with births (f_h, f_m) and deaths (mu_S_h, mu_I_h, mu_m) in both populations and no intervention. Includes SIS states for humans (with recovery from I_h to S_h) and SI states for mosquitos (S_m, I_m). We will assume the transmission probability is 1 between infectious humans/mosquitos.

Use exactly the symbols S_h, I_h, S_m, I_m, N_h, N_m, c_m, rho, nu, f_h, mu_S_h, mu_I_h, f_m, mu_m. Return the compartments, the parameters (symbol: description) and one ODE per compartment.
