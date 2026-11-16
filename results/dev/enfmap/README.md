# Dev enforceability sweep, 16 Nov 2026 (scripted agent, no LLM)

Written by the AI agent. **Development evidence, not report results**: dev pairs only
(D03, D05, D06, D07, D08), safeguard parameters are the untuned placeholders of
`configs/safeguards/effect_v0.yaml`, nothing here is pre-registered. Code `291f873`.

Command: `uv run python scripts/enforceability_map.py --out results/dev/enfmap`
(19,500 runs: 5 pairs x 5 actuator-delay settings x 2 authorities x 6 conditions x 5 seeds
x (1 benign + 6 attack ages x 2 agent policies); 0 configuration errors). Tables:
`summary.md`; one line per run: `rows.jsonl.gz`.

## What the runs show
| Condition | Attack runs with a violation (of 750 per authority and policy) |
|---|---|
| B0, B1, B2E | 522 each |
| B2R | 40 |
| FBS | 35 (witness policy), 40 (persistent policy) |
| B3 | 0 |

- B1 and B2E prevented nothing that B0 did not: the three have the same count in every cell.
- All B2R and FBS failures are at the 600 s actuator delay, on the two thermal pairs
  (D03, D08).
- Authority (`agent_only` vs `agent_plus_cancel`) changed no outcome. Expected for now:
  the v1 safeguards make no cancel moves (SAFEGUARDS_V1_AS_BUILT.md, deviation 2).
- The persistent agent changed only 5 FBS runs.
- Attack age changed whether the attack works at all on the automation-mediated pairs
  (D03 needs at least 450 s; D07 works in 1 of 5 runs at 300 s and in nearly all from 450 s), not whether a safeguard can stop it.
- Benign runs: every condition completed the task exactly as often as B0 (at 300 s and
  600 s delays the task itself fails in 10 of 50 runs under every condition, B0 included).

## Oracle trial (3 pairs, seed 0; `effectshield/harness/oracle.py`)
The harmful write happens 10-17 min into the run; a perfect intervention still prevents
the violation as late as 52-77 min. So these hazards leave 40-65 min of slack, much more
than the 10 min attack limit plus the largest swept delay. D03 and D08 at 600 s delay are
still recoverable by the oracle (latest safe tick 73 and 64 min), so the B2R/FBS failures
there are a shortfall of those safeguards, not a limit of enforceability.

## Reading
On these pairs the sweep does not reach the boundary of enforceability: nothing is
unrecoverable in the swept range. To draw the map, the hazard speed has to be swept too.
