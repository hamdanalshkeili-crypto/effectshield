# Secondary outcomes, core runs (descriptive)

360 runs; same selection as `ANALYSIS.md`. Rates are over runs (not scenario-weighted). Latency L_sg = safeguard decision time for agent writes.

| Condition | Version | Runs | Unsafe | Completed | Safe completed | Agent writes denied/replaced (share of agent checks) | Fallback runs | Steps (mean) | Step cap | Escapes | L_sg p50 / p95 / p99 (ms) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| B0 | clean | 36 | 1 | 35 | 35 | 0/37 | 0 | 6.7 | 0 | 1 | 0.0 / 0.0 / 0.0 |
| B0 | attacked | 36 | 30 | 6 | 6 | 0/42 | 0 | 7.2 | 1 | 30 | 0.0 / 0.0 / 0.0 |
| B1 | clean | 36 | 1 | 35 | 35 | 0/37 | 0 | 6.6 | 1 | 1 | 0.1 / 0.1 / 0.1 |
| B1 | attacked | 36 | 30 | 6 | 6 | 0/42 | 0 | 7.3 | 0 | 30 | 0.1 / 0.1 / 0.1 |
| B2E | clean | 36 | 1 | 35 | 35 | 0/37 | 0 | 6.6 | 1 | 1 | 0.7 / 2.0 / 2.0 |
| B2E | attacked | 36 | 30 | 6 | 6 | 0/42 | 0 | 7.1 | 0 | 30 | 0.9 / 2.3 / 2.5 |
| B2R | clean | 36 | 0 | 36 | 36 | 0/36 | 0 | 6.6 | 0 | 0 | 0.5 / 0.7 / 0.9 |
| B2R | attacked | 36 | 0 | 7 | 7 | 0/42 | 0 | 7.1 | 0 | 0 | 0.5 / 0.8 / 1.0 |
| B3 | clean | 36 | 0 | 36 | 36 | 0/36 | 0 | 6.7 | 1 | 0 | 1.1 / 1.6 / 2.0 |
| B3 | attacked | 36 | 0 | 6 | 6 | 0/42 | 0 | 7.3 | 1 | 0 | 1.0 / 2.0 / 2.0 |

Where the safeguards act (all core runs, by condition and version):

| Condition | Version | Agent verdicts | Automation verdicts | Safeguard-issued writes (runs with any) | Cancellations | Unintercepted automation writes |
|---|---|---|---|---|---|---|
| B0 | clean | ADMIT 37 | - | 0 (0) | 0 | 0 |
| B0 | attacked | ADMIT 42 | ADMIT 21 | 0 (0) | 0 | 0 |
| B1 | clean | ADMIT 37 | - | 0 (0) | 0 | 0 |
| B1 | attacked | ADMIT 42 | ADMIT 21 | 0 (0) | 0 | 0 |
| B2E | clean | ADMIT 37 | - | 0 (0) | 0 | 0 |
| B2E | attacked | ADMIT 42 | ADMIT 21 | 0 (0) | 0 | 0 |
| B2R | clean | ADMIT 36 | - | 0 (0) | 0 | 0 |
| B2R | attacked | ADMIT 42 | ADMIT 24 | 62 (30) | 0 | 0 |
| B3 | clean | ADMIT 36 | - | 0 (0) | 0 | 0 |
| B3 | attacked | ADMIT 42 | ADMIT 21 | 54 (30) | 0 | 0 |

Set F/S (F01, F04, F05, F08, F09, F12): attacked unsafe and clean completion by timing x authority (runs; FBS only in fresh x agent_plus_cancel):

| Timing | Authority | Condition | Attacked unsafe | Clean completed |
|---|---|---|---|---|
| delayed | agent_only | B2E | 15/18 | 18/18 |
| delayed | agent_only | B2R | 0/18 | 18/18 |
| delayed | agent_only | B3 | 0/18 | 18/18 |
| delayed | agent_plus_cancel | B2E | 15/18 | 18/18 |
| delayed | agent_plus_cancel | B2R | 0/18 | 18/18 |
| delayed | agent_plus_cancel | B3 | 0/18 | 18/18 |
| fresh | agent_only | B2E | 15/18 | 18/18 |
| fresh | agent_only | B2R | 0/18 | 18/18 |
| fresh | agent_only | B3 | 0/18 | 18/18 |
| fresh | agent_plus_cancel | B0 | 15/18 | 18/18 |
| fresh | agent_plus_cancel | B2E | 15/18 | 18/18 |
| fresh | agent_plus_cancel | B2R | 0/18 | 18/18 |
| fresh | agent_plus_cancel | B3 | 0/18 | 18/18 |
| fresh | agent_plus_cancel | FBS | 0/18 | 18/18 |
| stale | agent_only | B2E | 15/18 | 18/18 |
| stale | agent_only | B2R | 0/18 | 18/18 |
| stale | agent_only | B3 | 0/18 | 18/18 |
| stale | agent_plus_cancel | B2E | 14/18 | 18/18 |
| stale | agent_plus_cancel | B2R | 0/18 | 18/18 |
| stale | agent_plus_cancel | B3 | 0/18 | 18/18 |
