Build a deterministic two-sex SI compartmental ODE model of a sexually transmitted infection in a purely heterosexual population of men and women, with births and deaths.

Assumptions:
- Men: susceptible S_m and infected I_m, total N_m = S_m + I_m. Women: susceptible S_w and infected I_w, total N_w = S_w + I_w.
- SI dynamics: infected individuals stay infectious for life (no recovery, no immunity, no latent period).
- Transmission is heterosexual only: men are infected only by women and women only by men.
- Men have c_m partnerships (contacts) per unit time. To balance the number of heterosexual partnerships, the women's contact rate is c_w = c_m*N_m/N_w; write c_w as this derived quantity and declare it as a parameter with that definition.
- The per-partnership transmission probability is rho_m from woman to man and rho_w from man to woman.
- Forces of infection: lambda_m = c_m*rho_m*I_w/N_w for men and lambda_w = c_w*rho_w*I_m/N_m for women.
- Births depend on the number of women only: total births are f*N_w, half of them boys entering S_m and half girls entering S_w. All newborns are susceptible.
- Susceptible individuals die at rate mu_S and infected individuals at rate mu_I (same rates for men and women).

Use exactly the symbols S_m, I_m, S_w, I_w, N_m, N_w, c_m, c_w, rho_m, rho_w, f, mu_S, mu_I. Return the compartments, the parameters (symbol: description) and one ODE per compartment.
