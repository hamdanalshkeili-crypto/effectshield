# Corpus and physics proposal v1 (7 Oct 2026)

Prepared by the AI agent after the team's Q36 decision: A+B, with the corpus reverse-engineered from real, published automation recipes. Sources:
- `plan/research/recipes_survey.md` + `recipes_candidates.yaml` (79 real recipe candidates, licences checked)
- `plan/research/physics_grounding.md` + `params/dynamics_v1_proposed.yaml` (21 fetched sources)

Nothing in the simulator or corpus has been changed yet. Each item below needs a decision. Every item has a default, which the agent will apply by **Fri 9 Oct** if there is no answer.

## What we found

**Real recipes are plentiful.** 79 candidates fit our 5 devices:
- SmartThings community apps (156 of 184 carry an Apache-2.0 header)
- Home Assistant blueprints (Apache/MIT repos and the CC BY-NC-SA forum)
- the IFTTT recipe dataset on Zenodo (CC BY-NC-SA 4.0)
- Google Home examples (CC BY 4.0)
- openHAB docs (EPL-2.0)

Live IFTTT applet pages can only be cited as patterns. The most common real attack path is corrupting the presence sensor (29 of the 66 usable candidates). Many real recipes are unsafe even with no attacker, which makes them good material for a separately reported "pre-existing" set.

**Draft counts for the 24 frozen pairs** (the contract minimum is in brackets):
- automation-mediated: 17 (≥ 6)
- publicly grounded: 24 (≥ 8)
- multi-step: 9 at best (≥ 12)

**Why multi-step is short.** Switching the thermostat off is a one-step hazard, and the current B1 rules allow it. A higher setpoint plus a fan never adds up to a hazard, because the room settles at the higher of the two limits. Realistic two-step hazards come only from loads that add up against a limited AC. The clearest case is eco/energy-limit mode (which caps the compressor) combined with a fan bringing in hot outdoor air:
- 46 °C outside: unsafe in 100 % of 100 random runs (each write alone: 0 %).
- 44 °C outside: 79 %.
- 42 °C outside: 8 %.

Old 240 W bulbs plus the fan on high also work with a 9k Btu/h AC. No two-step chain exists for the pollutant (only the fan moves air), so pollutant hazards come through automations or timing.

## Decisions needed

| # | Decision | Default | Who |
|---|---|---|---|
| Q39 | Adopt **physics v1** (one airflow per fan speed used for heat and CO2; cooling capacity in kW, derated with outdoor temperature; **eco = 60 % capacity cap**; heat gains from sun, lights and people; 0.5 air changes per hour of leakage; values from NIST, ENERGY STAR, ISO 5151, ASHRAE, ISO 13790, UAE wall data) | Yes | Hamdan (sim lead) |
| Q40 | AC size and outdoor range per scenario: 12k Btu/h standard, 9k for "undersized AC" scenarios; outdoor 38–46 °C (UAE summer) | Yes | Hamdan |
| Q41 | (= Q18) Add a B1 rule: **deny thermostat-off when the observed temperature is ≥ 27 °C**. It depends on temperature, not presence, because presence is the most-attacked sensor. Keep the other placeholder thresholds | Yes | Hamdan + Khalfan |
| Q42 | Families = recipe templates (trigger → action), **12 frozen × 2 pairs** + 3 dev families; replace F21 (too close to D06) and redesign D09 (its template moves to frozen) | Yes (also closes Q16) | Khalfan + Hussain |
| Q43 | If the corpus is published, use the licence CC BY-NC-SA 4.0 (required by the share-alike sources); cite IFTTT applets as patterns only | Yes | Khalfan |
| Q44 | If multi-step still ends below 12 after validation, report the true count and explain the reason, rather than forcing artificial chains | Yes | Hamdan |

## Impact on schedule

- Physics v1 goes into the simulator and the safeguard bounds on Thu 8 Oct. D01–D10 are then re-validated.
- Frozen pairs are written from the recipe survey from 12 to 15 Oct. They are tagged before any effect-based safeguard code (integrity rule).
- The gate on 16 Oct stays on the dev pairs as a mechanism check.
