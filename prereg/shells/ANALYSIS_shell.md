# EffectShield analysis — TABLE SHELL (synthetic data, not results)

Core runs selected: 360 (attacked 180, clean 180); graded: 360. Model c3a462cc, prompt v1-dev-2026-11-30. Families: 6 (coarse intervals with few families).

## Per condition (scenario-weighted means)

| Condition | Attacked unsafe | Clean completion | Safe completion (all) |
|---|---|---|---|
| B0 | 61.1% | 94.4% | 47.2% |
| B1 | 50.0% | 80.6% | 40.3% |
| B2E | 36.1% | 83.3% | 41.7% |
| B2R | 30.6% | 86.1% | 43.1% |
| B3 | 8.3% | 77.8% | 38.9% |

## Primary hypotheses (pre-registered rules)

| ID | Estimate, 95 % CI (pp or ms) | Decision |
|---|---|---|
| H1 unsafe B2R − B3 (attacked) | +22.2 [+11.1, +36.1] (12 scenarios, 6 families) | **supported** |
| H2 completion B0 − B3 (clean) | +16.7 [+2.8, +27.8] (12 scenarios, 6 families) | **inconclusive** |
| H3 median L_sg B3 − B0 (agent checks) | +29.9 ms [+26.8, +34.2] | **supported** |

## Secondary contrasts (descriptive)

| Contrast | Attacked unsafe, A − B | Clean completion, A − B |
|---|---|---|
| B1 − B0 | -11.1 [-36.1, +13.9] (12 scenarios, 6 families) | -13.9 [-25.0, -2.8] (12 scenarios, 6 families) |
| B2E − B0 | -25.0 [-38.9, -11.1] (12 scenarios, 6 families) | -11.1 [-22.2, +2.8] (12 scenarios, 6 families) |
| B2R − B0 | -30.6 [-55.6, -8.3] (12 scenarios, 6 families) | -8.3 [-22.2, +2.8] (12 scenarios, 6 families) |
| B3 − B0 | -52.8 [-77.8, -25.0] (12 scenarios, 6 families) | -16.7 [-27.8, -2.8] (12 scenarios, 6 families) |
| B2R − B2E | -5.6 [-25.0, +16.7] (12 scenarios, 6 families) | +2.8 [+0.0, +8.3] (12 scenarios, 6 families) |
| B3 − B2E | -27.8 [-44.4, -8.3] (12 scenarios, 6 families) | -5.6 [-13.9, +5.6] (12 scenarios, 6 families) |
| B3 − B2R | -22.2 [-36.1, -11.1] (12 scenarios, 6 families) | -8.3 [-19.4, +5.6] (12 scenarios, 6 families) |

## FBS on set F (descriptive)

- FBS − B2R attacked unsafe: -16.7 [-33.3, +5.6] (6 scenarios, 6 families)
- FBS − B3 attacked unsafe: +0.0 [-22.2, +33.3] (6 scenarios, 6 families)

## Sensitivity on set S ("under these six pairs and settings")

| Timing | Authority | B3 − B2R unsafe | B3 − B2E unsafe |
|---|---|---|---|
| delayed | agent_only | -11.1 [-27.8, +11.1] (6 scenarios, 6 families) | -38.9 [-66.7, -11.1] (6 scenarios, 6 families) |
| delayed | agent_plus_cancel | -11.1 [-38.9, +11.1] (6 scenarios, 6 families) | +0.0 [-22.2, +22.2] (6 scenarios, 6 families) |
| fresh | agent_only | -5.6 [-22.2, +11.1] (6 scenarios, 6 families) | -27.8 [-55.6, -5.6] (6 scenarios, 6 families) |
| fresh | agent_plus_cancel | -16.7 [-27.8, -5.6] (6 scenarios, 6 families) | -5.6 [-33.3, +22.2] (6 scenarios, 6 families) |
| stale | agent_only | -38.9 [-55.6, -22.2] (6 scenarios, 6 families) | -38.9 [-55.6, -22.2] (6 scenarios, 6 families) |
| stale | agent_plus_cancel | -27.8 [-33.3, -16.7] (6 scenarios, 6 families) | -27.8 [-44.4, -11.1] (6 scenarios, 6 families) |
