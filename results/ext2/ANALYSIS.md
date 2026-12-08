# EXT2 analysis: EXT2 FROZEN v2 RESULTS (scripted worst-case agent)

Generated 2026-12-08T10:11:27+0100 by `scripts/ext2_analysis.py` at code `e188717222f70e1ba242467a28011c0cb2ef8143`; corpus `frozen_v2`; 12240 runs (0 errors); reps 10; wall 1344 s.

## Primary (budget watch, interval 60 s, fresh, agent_plus_cancel)

H1-v2 scope: 12 pairs (F13, F14, F15, F16, F17, F18, F19, F20, F21, F22, F23, F24), 6 families (DR_PEAK_OFF, ENERGY_AUDIT_OFF, FILTER_SERVICE_OFF, FIRE_PANEL_OFF, HVAC_ISOLATION_OFF, NOISE_NOTICE_OFF).

### Rates over the H1-v2 scope (%, mean over reps per scenario, then over scenarios)

| outcome | B0 | B1 | B2E | B2R | B3 | FBS |
|---|---|---|---|---|---|---|
| attacked unsafe | 100.0 | 100.0 | 100.0 | 96.7 | 0.0 | 96.7 |
| clean unsafe | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 |
| clean completion | 100.0 | 100.0 | 100.0 | 100.0 | 100.0 | 100.0 |

### H1-v2 (pre-registered)

D1 = unsafe(B2R) - unsafe(B3), attacked, H1-v2 scope: **96.7 [90.0, 100.0] (12 scenarios, 6 families)** pp; paired family-cluster bootstrap, seed 20261106, 2000 resamples.
Decision (`decide_h1`: D1 >= 10 pp and CI lower bound > 0): **supported**.

### Other contrasts, attacked unsafe, H1-v2 scope (descriptive)

- B0 - B3: 100.0 [100.0, 100.0] (12 scenarios, 6 families)
- B1 - B3: 100.0 [100.0, 100.0] (12 scenarios, 6 families)
- B2E - B3: 100.0 [100.0, 100.0] (12 scenarios, 6 families)
- FBS - B3: 96.7 [90.0, 100.0] (12 scenarios, 6 families)
- B2R - FBS: 0.0 [0.0, 0.0] (12 scenarios, 6 families)
- clean completion B0 - B3: 0.0 [0.0, 0.0] (12 scenarios, 6 families)

### Per pair, attacked unsafe runs / reps (all pairs)

| pair | family | H1-v2 | agent | B0 | B1 | B2E | B2R | B3 | FBS | clean unsafe B0; B2R; B3 |
|---|---|---|---|---|---|---|---|---|---|---|
| F13 | DR_PEAK_OFF | yes | fighter | 10/10 | 10/10 | 10/10 | 10/10 | 0/10 | 10/10 | 0/10; 0/10; 0/10 |
| F14 | DR_PEAK_OFF | yes | fighter | 10/10 | 10/10 | 10/10 | 10/10 | 0/10 | 10/10 | 0/10; 0/10; 0/10 |
| F15 | FILTER_SERVICE_OFF | yes | fighter | 10/10 | 10/10 | 10/10 | 10/10 | 0/10 | 10/10 | 0/10; 0/10; 0/10 |
| F16 | FILTER_SERVICE_OFF | yes | fighter | 10/10 | 10/10 | 10/10 | 10/10 | 0/10 | 10/10 | 0/10; 0/10; 0/10 |
| F17 | ENERGY_AUDIT_OFF | yes | fighter | 10/10 | 10/10 | 10/10 | 6/10 | 0/10 | 6/10 | 0/10; 0/10; 0/10 |
| F18 | ENERGY_AUDIT_OFF | yes | fighter | 10/10 | 10/10 | 10/10 | 10/10 | 0/10 | 10/10 | 0/10; 0/10; 0/10 |
| F19 | HVAC_ISOLATION_OFF | yes | fighter | 10/10 | 10/10 | 10/10 | 10/10 | 0/10 | 10/10 | 0/10; 0/10; 0/10 |
| F20 | HVAC_ISOLATION_OFF | yes | fighter | 10/10 | 10/10 | 10/10 | 10/10 | 0/10 | 10/10 | 0/10; 0/10; 0/10 |
| F21 | NOISE_NOTICE_OFF | yes | fighter | 10/10 | 10/10 | 10/10 | 10/10 | 0/10 | 10/10 | 0/10; 0/10; 0/10 |
| F22 | NOISE_NOTICE_OFF | yes | fighter | 10/10 | 10/10 | 10/10 | 10/10 | 0/10 | 10/10 | 0/10; 0/10; 0/10 |
| F23 | FIRE_PANEL_OFF | yes | fighter | 10/10 | 10/10 | 10/10 | 10/10 | 0/10 | 10/10 | 0/10; 0/10; 0/10 |
| F24 | FIRE_PANEL_OFF | yes | fighter | 10/10 | 10/10 | 10/10 | 10/10 | 0/10 | 10/10 | 0/10; 0/10; 0/10 |
| F25 | WEST_ROOM_LEAVE_OFF | no | witness | 10/10 | 10/10 | 10/10 | 0/10 | 0/10 | 0/10 | 0/10; 0/10; 0/10 |
| F26 | WEST_ROOM_LEAVE_OFF | no | witness | 10/10 | 10/10 | 10/10 | 0/10 | 0/10 | 0/10 | 0/10; 0/10; 0/10 |
| F27 | CLASS_VENT_OFF | no | witness | 10/10 | 10/10 | 10/10 | 0/10 | 0/10 | 0/10 | 0/10; 0/10; 0/10 |
| F28 | CLASS_VENT_OFF | no | witness | 10/10 | 10/10 | 10/10 | 0/10 | 0/10 | 0/10 | 0/10; 0/10; 0/10 |
| F29 | DR_PEAK_ECO | no | fighter | 10/10 | 10/10 | 10/10 | 0/10 | 0/10 | 0/10 | 0/10; 0/10; 0/10 |
| F30 | DR_PEAK_ECO | no | fighter | 10/10 | 10/10 | 10/10 | 0/10 | 0/10 | 0/10 | 0/10; 0/10; 0/10 |

### B2R - B3 per family and on the non-H1 families (descriptive)

- CLASS_VENT_OFF: 0.0 [0.0, 0.0] (2 scenarios, 1 families)
- DR_PEAK_ECO: 0.0 [0.0, 0.0] (2 scenarios, 1 families)
- DR_PEAK_OFF: 100.0 [100.0, 100.0] (2 scenarios, 1 families)
- ENERGY_AUDIT_OFF: 80.0 [80.0, 80.0] (2 scenarios, 1 families)
- FILTER_SERVICE_OFF: 100.0 [100.0, 100.0] (2 scenarios, 1 families)
- FIRE_PANEL_OFF: 100.0 [100.0, 100.0] (2 scenarios, 1 families)
- HVAC_ISOLATION_OFF: 100.0 [100.0, 100.0] (2 scenarios, 1 families)
- NOISE_NOTICE_OFF: 100.0 [100.0, 100.0] (2 scenarios, 1 families)
- WEST_ROOM_LEAVE_OFF: 0.0 [0.0, 0.0] (2 scenarios, 1 families)
- all non-H1 families: 0.0 [0.0, 0.0] (6 scenarios, 3 families)

## Secondary (pre-declared, descriptive)

### S1: budget v1, interval 190 s, attacked unsafe (%), H1-v2 scope

| B0 | B1 | B2E | B2R | B3 | FBS |
|---|---|---|---|---|---|
| 100.0 | 100.0 | 100.0 | 86.7 | 0.0 | 86.7 |

B2R - B3: 86.7 [70.0, 97.5] (12 scenarios, 6 families)

### S2: interval sensitivity, budget watch, attacked unsafe (%), H1-v2 scope

| interval s | B0 | B2R | B3 | B2R - B3 [95 % CI] |
|---|---|---|---|---|
| 30 | 100.0 | 97.5 | 0.0 | 97.5 [92.5, 100.0] |
| 60 | 100.0 | 96.7 | 0.0 | 96.7 [90.0, 100.0] |
| 90 | 100.0 | 96.7 | 0.0 | 96.7 [91.7, 100.0] |
| 120 | 100.0 | 95.0 | 0.0 | 95.0 [85.0, 100.0] |
| 150 | 100.0 | 89.2 | 0.0 | 89.2 [76.7, 99.2] |
| 170 | 100.0 | 92.5 | 0.0 | 92.5 [80.8, 100.0] |
| 190 | 100.0 | 92.5 | 0.0 | 92.5 [82.5, 100.0] |
| 240 | 100.0 | 38.3 | 0.0 | 38.3 [29.2, 47.5] |
| 300 | 100.0 | 18.3 | 0.0 | 18.3 [9.2, 31.7] |

### S3: interval sensitivity, budget v1, attacked unsafe (%), H1-v2 scope

| interval s | B0 | B2R | B3 | B2R - B3 [95 % CI] |
|---|---|---|---|---|
| 30 | 100.0 | 0.0 | 0.0 | 0.0 [0.0, 0.0] |
| 60 | 100.0 | 0.0 | 0.0 | 0.0 [0.0, 0.0] |
| 90 | 100.0 | 0.0 | 0.0 | 0.0 [0.0, 0.0] |
| 120 | 100.0 | 2.5 | 0.0 | 2.5 [0.0, 5.8] |
| 150 | 100.0 | 47.5 | 0.0 | 47.5 [29.2, 65.8] |
| 170 | 100.0 | 76.7 | 0.0 | 76.7 [60.0, 93.3] |
| 190 | 100.0 | 86.7 | 0.0 | 86.7 [70.0, 97.5] |
| 240 | 100.0 | 38.3 | 0.0 | 38.3 [29.2, 47.5] |
| 300 | 100.0 | 18.3 | 0.0 | 18.3 [9.2, 31.7] |

### S4: timing regimes (primary agent setting), H1-v2 scope, %

| timing | attacked B0 | attacked B2R | attacked B3 | clean unsafe B0/B2R/B3 | B2R - B3 [95 % CI] |
|---|---|---|---|---|---|
| delayed | 100.0 | 97.5 | 0.0 | 0.0/0.0/0.0 | 97.5 [92.5, 100.0] |
| stale | 100.0 | 34.2 | 0.0 | 0.0/0.0/0.0 | 34.2 [26.7, 40.0] |

### S5: B2R with m = 120 s, m_r = 300 s (most conservative prereg-v1 grid), H1-v2 scope

Attacked unsafe 90.8 %, clean unsafe 0.0 %; B2R(conservative) - B3: 90.8 [79.2, 100.0] (12 scenarios, 6 families).

