---
tags: [cgidm]
max_turns: 30
timeout_seconds: 900
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

Write the ODE model for this: a flu-like infection in a closed population (no births or deaths). People are S, E (infected, not yet infectious), I, Q, R. Exposed become infectious at rate sigma. Infectious people recover at rate nu, or get quarantined at rate q into Q; quarantined people do not transmit and recover at rate nu. Recovered people lose immunity at rate omega. Transmission is frequency-dependent: force of infection c*rho*I/N. Use exactly the symbols S, E, I, Q, R, N, c, rho, sigma, nu, q, omega. Check it properly and save it as model.json (compartments / parameters / ode).
