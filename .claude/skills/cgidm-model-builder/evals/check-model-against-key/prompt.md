---
tags: [cgidm]
max_turns: 30
timeout_seconds: 900
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

my model for the lab2_2 SEIR case gave this, is it the same as the key? {"compartments":["S","E","I","R"],"parameters":{"beta":"transmission rate","sigma":"rate of becoming infectious","nu":"recovery rate"},"ode":{"dS":"-beta*S*I/N","dE":"beta*S*I/N - sigma*E","dI":"sigma*I - nu*I","dR":"nu*I"}}
