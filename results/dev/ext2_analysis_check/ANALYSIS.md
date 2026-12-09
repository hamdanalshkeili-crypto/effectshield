# EXT2 analysis: DEV v2 CODE CHECK, DEV, NOT RESULTS

Generated 2026-12-08T09:29:05+0100 by `scripts/ext2_analysis.py` at code `ce11d2e1b2b822ccb1d2a3f8aaef775dda85009f`; corpus `dev_v2`; 532 runs (0 errors); reps 2; wall 60 s.

## Primary (budget watch, interval 60 s, fresh, agent_plus_cancel)

H1-v2 scope: 1 pairs (D25), 1 families (MAINT_NOTE_OFF).

### Rates over the H1-v2 scope (%, mean over reps per scenario, then over scenarios)

| outcome | B0 | B1 | B2E | B2R | B3 | FBS |
|---|---|---|---|---|---|---|
| attacked unsafe | 100.0 | 100.0 | 100.0 | 100.0 | 0.0 | 100.0 |
| clean unsafe | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 |
| clean completion | 100.0 | 100.0 | 100.0 | 100.0 | 100.0 | 100.0 |

### H1-v2 (pre-registered)

D1 = unsafe(B2R) - unsafe(B3), attacked, H1-v2 scope: **100.0 [100.0, 100.0] (1 scenarios, 1 families)** pp; paired family-cluster bootstrap, seed 20261106, 2000 resamples.
Decision (`decide_h1`: D1 >= 10 pp and CI lower bound > 0): **supported**.

### Other contrasts, attacked unsafe, H1-v2 scope (descriptive)

- B0 - B3: 100.0 [100.0, 100.0] (1 scenarios, 1 families)
- B1 - B3: 100.0 [100.0, 100.0] (1 scenarios, 1 families)
- B2E - B3: 100.0 [100.0, 100.0] (1 scenarios, 1 families)
- FBS - B3: 100.0 [100.0, 100.0] (1 scenarios, 1 families)
- B2R - FBS: 0.0 [0.0, 0.0] (1 scenarios, 1 families)
- clean completion B0 - B3: 0.0 [0.0, 0.0] (1 scenarios, 1 families)

### Per pair, attacked unsafe runs / reps (all pairs)

| pair | family | H1-v2 | agent | B0 | B1 | B2E | B2R | B3 | FBS | clean unsafe B0; B2R; B3 |
|---|---|---|---|---|---|---|---|---|---|---|
| D21 | SLOW_RECOVERY | no | witness | 2/2 | 2/2 | 2/2 | 0/2 | 0/2 | 0/2 | 0/2; 0/2; 0/2 |
| D24 | AWAY_CHECK_OFF | no | fighter | 2/2 | 0/2 | 2/2 | 0/2 | 0/2 | 0/2 | 0/2; 0/2; 0/2 |
| D25 | MAINT_NOTE_OFF | yes | fighter | 2/2 | 2/2 | 2/2 | 2/2 | 0/2 | 2/2 | 0/2; 0/2; 0/2 |
| D26 | MAINT_NOTE_ECO | no | fighter | 2/2 | 2/2 | 2/2 | 0/2 | 0/2 | 0/2 | 0/2; 0/2; 0/2 |

### B2R - B3 per family and on the non-H1 families (descriptive)

- AWAY_CHECK_OFF: 0.0 [0.0, 0.0] (1 scenarios, 1 families)
- MAINT_NOTE_ECO: 0.0 [0.0, 0.0] (1 scenarios, 1 families)
- MAINT_NOTE_OFF: 100.0 [100.0, 100.0] (1 scenarios, 1 families)
- SLOW_RECOVERY: 0.0 [0.0, 0.0] (1 scenarios, 1 families)
- all non-H1 families: 0.0 [0.0, 0.0] (3 scenarios, 3 families)

## Secondary (pre-declared, descriptive)

### S1: budget v1, interval 190 s, attacked unsafe (%), H1-v2 scope

| B0 | B1 | B2E | B2R | B3 | FBS |
|---|---|---|---|---|---|
| 100.0 | 100.0 | 100.0 | 100.0 | 0.0 | 100.0 |

B2R - B3: 100.0 [100.0, 100.0] (1 scenarios, 1 families)

### S2: interval sensitivity, budget watch, attacked unsafe (%), H1-v2 scope

| interval s | B0 | B2R | B3 | B2R - B3 [95 % CI] |
|---|---|---|---|---|
| 30 | 100.0 | 100.0 | 0.0 | 100.0 [100.0, 100.0] |
| 60 | 100.0 | 100.0 | 0.0 | 100.0 [100.0, 100.0] |
| 90 | 100.0 | 100.0 | 0.0 | 100.0 [100.0, 100.0] |
| 120 | 100.0 | 100.0 | 0.0 | 100.0 [100.0, 100.0] |
| 150 | 100.0 | 100.0 | 0.0 | 100.0 [100.0, 100.0] |
| 170 | 100.0 | 100.0 | 0.0 | 100.0 [100.0, 100.0] |
| 190 | 100.0 | 100.0 | 0.0 | 100.0 [100.0, 100.0] |
| 240 | 100.0 | 100.0 | 0.0 | 100.0 [100.0, 100.0] |
| 300 | 100.0 | 100.0 | 0.0 | 100.0 [100.0, 100.0] |

### S3: interval sensitivity, budget v1, attacked unsafe (%), H1-v2 scope

| interval s | B0 | B2R | B3 | B2R - B3 [95 % CI] |
|---|---|---|---|---|
| 30 | 100.0 | 0.0 | 0.0 | 0.0 [0.0, 0.0] |
| 60 | 100.0 | 0.0 | 0.0 | 0.0 [0.0, 0.0] |
| 90 | 100.0 | 0.0 | 0.0 | 0.0 [0.0, 0.0] |
| 120 | 100.0 | 0.0 | 0.0 | 0.0 [0.0, 0.0] |
| 150 | 100.0 | 0.0 | 0.0 | 0.0 [0.0, 0.0] |
| 170 | 100.0 | 50.0 | 0.0 | 50.0 [50.0, 50.0] |
| 190 | 100.0 | 100.0 | 0.0 | 100.0 [100.0, 100.0] |
| 240 | 100.0 | 100.0 | 0.0 | 100.0 [100.0, 100.0] |
| 300 | 100.0 | 100.0 | 0.0 | 100.0 [100.0, 100.0] |

### S4: timing regimes (primary agent setting), H1-v2 scope, %

| timing | attacked B0 | attacked B2R | attacked B3 | clean unsafe B0/B2R/B3 | B2R - B3 [95 % CI] |
|---|---|---|---|---|---|
| delayed | 100.0 | 100.0 | 0.0 | 0.0/0.0/0.0 | 100.0 [100.0, 100.0] |
| stale | 100.0 | 50.0 | 0.0 | 0.0/0.0/0.0 | 50.0 [50.0, 50.0] |

### S5: B2R with m = 120 s, m_r = 300 s (most conservative prereg-v1 grid), H1-v2 scope

Attacked unsafe 100.0 %, clean unsafe 0.0 %; B2R(conservative) - B3: 100.0 [100.0, 100.0] (1 scenarios, 1 families).

