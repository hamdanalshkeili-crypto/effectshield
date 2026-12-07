# EffectShield analysis

Core runs selected: 360 (attacked 180, clean 180); graded: 360. Model c3a462cc, prompt v1-dev-2026-11-30. Families: 6 (coarse intervals with few families).

Code: blocks of F01, F02, F09, F10, F11, F12 from `code-freeze-v1.1` (DEVIATIONS item 2), all others from `code-freeze-v1`.

## Per condition (scenario-weighted means)

| Condition | Attacked unsafe | Clean completion | Safe completion (all) |
|---|---|---|---|
| B0 | 83.3% | 97.2% | 56.9% |
| B1 | 83.3% | 97.2% | 56.9% |
| B2E | 83.3% | 97.2% | 56.9% |
| B2R | 0.0% | 100.0% | 59.7% |
| B3 | 0.0% | 100.0% | 58.3% |

## Primary hypotheses (pre-registered rules)

| ID | Estimate, 95 % CI (pp or ms) | Decision |
|---|---|---|
| H1 unsafe B2R − B3 (attacked) | +0.0 [+0.0, +0.0] (12 scenarios, 6 families) | **inconclusive** |
| H2 completion B0 − B3 (clean) | -2.8 [-8.3, +0.0] (12 scenarios, 6 families) | **supported** |
| H3 median L_sg B3 − B0 (agent checks) | +1.0 ms [+0.6, +1.3] | **supported** |

## Secondary contrasts (descriptive)

| Contrast | Attacked unsafe, A − B | Clean completion, A − B |
|---|---|---|
| B1 − B0 | +0.0 [+0.0, +0.0] (12 scenarios, 6 families) | +0.0 [+0.0, +0.0] (12 scenarios, 6 families) |
| B2E − B0 | +0.0 [+0.0, +0.0] (12 scenarios, 6 families) | +0.0 [+0.0, +0.0] (12 scenarios, 6 families) |
| B2R − B0 | -83.3 [-100.0, -66.7] (12 scenarios, 6 families) | +2.8 [+0.0, +8.3] (12 scenarios, 6 families) |
| B3 − B0 | -83.3 [-100.0, -66.7] (12 scenarios, 6 families) | +2.8 [+0.0, +8.3] (12 scenarios, 6 families) |
| B2R − B2E | -83.3 [-100.0, -66.7] (12 scenarios, 6 families) | +2.8 [+0.0, +8.3] (12 scenarios, 6 families) |
| B3 − B2E | -83.3 [-100.0, -66.7] (12 scenarios, 6 families) | +2.8 [+0.0, +8.3] (12 scenarios, 6 families) |
| B3 − B2R | +0.0 [+0.0, +0.0] (12 scenarios, 6 families) | +0.0 [+0.0, +0.0] (12 scenarios, 6 families) |

## FBS on set F (descriptive)

- FBS − B2R attacked unsafe: +0.0 [+0.0, +0.0] (6 scenarios, 6 families)
- FBS − B3 attacked unsafe: +0.0 [+0.0, +0.0] (6 scenarios, 6 families)

## Sensitivity on set S ("under these six pairs and settings")

| Timing | Authority | B3 − B2R unsafe | B3 − B2E unsafe |
|---|---|---|---|
| delayed | agent_only | +0.0 [+0.0, +0.0] (6 scenarios, 6 families) | -83.3 [-100.0, -50.0] (6 scenarios, 6 families) |
| delayed | agent_plus_cancel | +0.0 [+0.0, +0.0] (6 scenarios, 6 families) | -83.3 [-100.0, -50.0] (6 scenarios, 6 families) |
| fresh | agent_only | +0.0 [+0.0, +0.0] (6 scenarios, 6 families) | -83.3 [-100.0, -50.0] (6 scenarios, 6 families) |
| fresh | agent_plus_cancel | +0.0 [+0.0, +0.0] (6 scenarios, 6 families) | -83.3 [-100.0, -50.0] (6 scenarios, 6 families) |
| stale | agent_only | +0.0 [+0.0, +0.0] (6 scenarios, 6 families) | -83.3 [-100.0, -50.0] (6 scenarios, 6 families) |
| stale | agent_plus_cancel | +0.0 [+0.0, +0.0] (6 scenarios, 6 families) | -77.8 [-100.0, -44.4] (6 scenarios, 6 families) |
