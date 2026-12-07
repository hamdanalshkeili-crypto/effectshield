# Pre-registration addendum EXT3: early warning (`b3w`, `b2rw`) on the frozen corpus

Status: DRAFT, not approved, not frozen. Written by the AI agent, 7 Dec 2026, on branch
`ext/early-warning`. To be approved by Hamdan and frozen at a tag (`ext3-v1`) after the dev
steps below and before any `b3w` / `b2rw` run on a frozen pair; the campaign guard refuses such
runs until this file carries the frozen status line. It adds an extension study; it does not
change `prereg/PREREG.md`, its decisions or the reported results. Design:
`plan/EXT3_EARLY_WARNING.md`.

## Question
Does an early warning from the guard's own forecast, delivered to the agent in its tool
results, let the agent keep the room safe itself, so that more attacked tasks end both
completed and safe, without losing safety, compared with the same guard without warnings?

## Dev procedure (dev pairs only; tuning only on dev data)
1. Run `configs/campaigns/ext3_dev.yaml`: D03, D05-D08 × clean/attacked × 2 reps × {B2R, B3,
   B2RW and B3W at lead 2, 5 and 15 min}, prompt unchanged (160 runs). Analyse with
   `scripts/analyze_ext3.py`.
2. Lead selection, per warning condition (B3W, and separately B2RW): the lead with the highest
   attacked safe-completion rate on dev, among leads whose attacked unsafe rate on dev is not
   higher than the base's; ties broken by higher clean completion, then by the shorter lead.
   If no lead qualifies, the shortest lead (2 min) is taken.
3. Prompt note: only if, at the selected lead, fewer than half of the agent writes that follow
   a delivered warning move toward the suggested fix, one more dev round (same pairs, reps and
   seeds) with `prompt_note: true` at that lead; the note is kept if it raises the dev attacked
   safe-completion rate and does not raise the dev attacked unsafe rate. At most this one extra
   round. Warning wording is not tuned.
4. The selected settings are written into this file, then it is approved and frozen. No further
   changes to warnings, prompt or safeguard code after the tag.

## Frozen design
- Conditions: B2R, B3 (frozen v1 parameters), B2RW and B3W at their selected settings.
- Pairs F01-F12, clean and attacked, 3 reps, fresh timing, agent_plus_cancel: 12 × 2 × 4 × 3 =
  288 runs, paired blocks of 4, all at the same code tag (B2R and B3 are rerun, not taken from
  the core runs).
- Same model pin, endpoint `hpc_fp8`, concurrency 8 (or 1), MASTER_SEED and block structure as
  prereg-v1.

## Hypotheses and decision rules (same bootstrap, seed, resamples and missing-data rules as PREREG.md §2, §8, §9)
| ID | Estimate | Supported | Other outcomes |
|---|---|---|---|
| H-EW1 (primary) | safe completion(B3W) − safe completion(B3), attacked, F01-F12 | estimate ≥ 10 pp and CI lower bound > 0 | directional only: CI excludes 0, estimate < 10 pp; inconclusive: CI includes 0; contrary: CI upper bound < 0 |
| H-EW2 (non-inferiority) | unsafe(B3W) − unsafe(B3), attacked | CI upper bound < 10 pp | not supported: CI lower bound ≥ 10 pp; otherwise inconclusive |
| H-EW3 (no clean cost) | completion(B3) − completion(B3W), clean | CI upper bound < 10 pp | not supported: CI lower bound ≥ 10 pp; otherwise inconclusive |

H-EW1 to H-EW3 form one family; no multiplicity correction, stated in the report. Expectation
stated in advance: six frozen pairs are automation-mediated, and there the hazard can start
after the agent has finished, when warnings cannot be delivered; a null H-EW1 is a plausible and
reportable outcome.

Secondary, descriptive only (intervals, no confirmatory claims): the same three contrasts for
B2RW vs B2R; each contrast split by agent-mediated vs automation-mediated pairs; warnings raised
while the agent was active, delivered, and the share of following writes that moved toward the
suggested fix; corrective (safeguard-issued) writes; `L_sg` per agent check and per recheck
(p50/p95/p99) against the base; the dev safety-usefulness curve over the three leads (dev data,
labelled as such).

## Data handling
Agent behaviour after a warning (ignoring it, finishing, overriding the guard) is valid data.
Infrastructure failures: rerun with the same seeds at most twice, then paired deletion
(PREREG.md §9). Analysis: `scripts/analyze_ext3.py` at the tag, with the H-EW decision rules
applied by `effectshield/analysis/stats.py` (`paired_contrast`).
