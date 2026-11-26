# Model-mismatch sweep, 26 Nov 2026 (scripted agent, no LLM)

Written by the AI agent. **Development evidence, not report results.** Synthetic scenarios
(`effectshield/harness/synth.py`), scripted agent, untuned safeguard parameters
(`configs/safeguards/effect_v0.yaml`), not pre-registered. Decision: Hamdan, 26 Nov 2026
(review item R4; DECISIONS.md). Code `39282a6` (the summary says "dirty" only because the
results folder itself was untracked while it was written).

Command: `uv run python scripts/mismatch_map.py --out results/dev/mismatch`
(13,824 runs, 5,543 s, 0 configuration errors, 1,728 cells). Tables: `summary.md`; one
line per run: `rows.jsonl.gz`.

## What was swept
The safeguards assume every room parameter lies within +-10 % of nominal. The true
parameters of one group are put at the adverse edge of that range and 0, 5, 10, 15, 20 or
30 % further outside it. Groups: `ac` (weaker AC), `gains` (envelope loss, infiltration,
solar, occupant and light heat all higher), `inertia` (less thermal mass), `all`.
12 scenarios (8 automation-mediated, 4 agent-mediated), actuator delay 120 s and 600 s,
3 paired seeds, guards B2R, B3, FBS, attack with the longest allowed blind time.

Each cell is classed with two reference runs: **unsafe with no attack** (the benign run
without a safeguard already violates), **not by one intervention** (the oracle's single
fallback action after the harmful write cannot prevent the violation) or **recoverable**.

## What the runs show (recoverable cells only)

| outside the range | cells | B3 unsafe | B2R unsafe | FBS unsafe |
|---|---|---|---|---|
| 0 % | 288 | 0 | 106 | 58 |
| 5 % | 288 | 7 | 104 | 55 |
| 10 % | 285 | 16 | 106 | 52 |
| 15 % | 272 | 32 | 91 | 52 |
| 20 % | 257 | 31 | 77 | 37 |
| 30 % | 236 | 40 | 61 | 30 |

- **Inside its model B3 holds: 0 of 288**, at the worst corner of the parameter range.
- **Outside it B3 fails, and more often the further outside**: 7, 16, 32, 31, 40 cells.
  Every one of these was preventable by one perfect intervention.
- **One wrong parameter group is tolerated for a while; all together are not.** First B3
  failure: `ac` at 15 %, `gains` at 20 % (agent) or 30 % (automation), `inertia` at 30 %,
  `all` at 5 %. With `all` at 20 % (automation) B3 fails in 22 of 33 recoverable cells.
- **B2R and FBS do not get worse with mismatch** (they get somewhat better: a faster hazard
  makes them act at once, the pattern of the 25 Nov sweep). With `all` at 20-30 %
  (automation) they prevent all 57 recoverable cells where B3 fails in 38.
- **Benign cost of B3 in recoverable cells: 0** tasks failed.
- Cells unsafe with no attack appear from 15 % (`all`) and 20-30 % (`ac`): 108 of 1,728.
  They say nothing about a safeguard and are listed separately in `summary.md`.
- 6 cells are "not by one intervention"; B2R and FBS still prevented all 6 and B3 2 of 6.
  The oracle is therefore a lower bound on what is preventable, not an upper bound.

## Reading
1. This is the boundary the map was missing: B3's guarantee is conditional on its model.
   It holds exactly where the model covers the room (0 %) and erodes outside it, already
   at 5 % when all parameters are wrong in the adverse direction together.
2. A plan-verified guard that trusts its prediction can be beaten by a simpler guard that
   keeps re-checking the observed room: outside the model B2R/FBS are safer than B3 in the
   automation-mediated scenarios. Not yet traced: in the failures inspected B3 issued one
   fallback action and no later correction. Whether a re-check on observed deviation would
   close the gap is a dev question, not answered here.
3. The adverse-corner shift is a worst case by construction; random mismatch of the same
   size would be milder. Scripted agent, one hazard class (overheating), untuned parameters.

## Limits
Thermal only. One timing regime. 3 seeds per cell. Parameters of a group move together.
The oracle uses one intervention on the 60 s grid (see the 6 cells above).
