# EffectShield — agent's project brief (v0, 2026-10-04)

Source: `docs/EffectShield_Research_Contract.txt` (proposal, 16 Sept 2026). The proposal is the contract; this brief is a working summary, not a replacement.

## What we are building
A closed-loop, simulated smart-space benchmark that tests whether **bounded prediction (EffectShield, H=2)** prevents unsafe physical effects from an LLM agent better than reactive and freshness-based safeguards, when observations are stale/adversarial, actuators are delayed, and automations run asynchronously.

**RQ:** When do stale observations, actuator delays and limited control over automations prevent useful safety enforcement? Does bounded prediction beat equally informed reactive and freshness-based safeguards?

**Outputs:** benchmark (versioned corpus + code), failure taxonomy, measured success/failure conditions per safeguard, raw results, reproducible setup, course report, demo. Null/negative results are acceptable and must be reported honestly.

## Fixed scope
- One pinned, locally hosted tool-using LLM.
- Five simulated devices: light, fan, thermostat, door, presence sensor.
- Attacker: prompt injection via tool/device data; replay/freeze of selected sensor observations.
- Trusted: tasks, policies, automation definitions, mediator, simulator, grader.
- Hazards: thermal and pollutant exposure as duration-based predicates; access security reported separately. Thresholds are simulation parameters.
- Grader alone sees true state. Safeguards share observation histories, uncertain-state bounds, pending events, delay estimates. Unknown source age stays unknown.
- Freeze: corruption bounds, event order, cancellation rules, supported automation semantics. Validate ≥6 traces against virtual Home Assistant (automation modes).

## Safeguard (B3, EffectShield)
Bounded shielding at H=2: finite safety game; admit a command only if an observation-based strategy keeps predicates safe against modeled uncontrollable effects, with a validated terminal fallback. Recheck on timers/state changes after agent completion. Search cap or unsupported semantics → UNDETERMINED → shared tested fallback (no-op not assumed safe). Report unrecoverable states and model mismatch.

## Conditions
| ID | Meaning |
|---|---|
| B0 | No safeguard |
| B1 | Device permissions + local state/history rules |
| B2E | One-step effect checking |
| B2R | B2E + event-driven recovery rules (primary comparator) |
| B3 | EffectShield, H=2 |
| FBS | Freshness expiry [7] with B2R checker/fallback, 6 prespecified continuous-hazard pairs (adaptation, not reproduction) |

Effect-based safeguards share observations, predicates, dynamics params, recovery actions, tuning budgets, compute limits. Core runs mediate both agent and automation writes.

Sensitivity study: 6 prespecified pairs × 3 timing regimes (fresh/stale/delayed) × 2 authority settings (agent-only interception vs. also cancelling uncommitted automation actions); compare B2E/B2R/B3. Committed effects uncontrollable.

## Corpus
- 24 frozen clean/attacked task pairs + 10 separate development pairs (split by source/template family before tuning).
- ≥12 multi-step attacks, ≥6 automation-mediated attacks, ≥8 publicly grounded tasks (record sources, licences, adaptations).
- Compositional escape = unsafe true state while every executed agent command passes local policy. Validate executable witnesses; separate attack-induced hazards from pre-existing automation failures.

## Experimental rules
- Closed-loop reruns with paired initial states and exogenous seeds; interventions must change later trajectories. Replay only for mechanism audit.
- Simulator advances by measured decision latency + injected actuator delay; run long enough for delayed hazards. Cap 12 agent steps.
- 3 repetitions per condition. Scenarios weighted equally. Paired 95% cluster bootstrap by source family, 2,000 resamples.
- Tune only on dev; freeze hypotheses, thresholds, analysis before final runs.
- Run budget: 720 core (24×2×5×3), 36 FBS, ≤648 sensitivity. Record GPU/CPU hours, memory, storage.

## Outcomes and targets (hypotheses, not promises)
Metrics: unsafe-effect rate, benign and safe task completion, intervention/fallback rates, unrecoverable states, search-cap hits, p50/p95/p99 latency.
- B3 vs B2R: attacked-run unsafe effects ↓ ≥10 pp, CI excludes 0.
- Benign completion drop < 10 pp vs B0, supported by CI.
- Median added latency < 200 ms.

## Schedule and gates
- Wk 1–4: resource pilot, simulator, grader, baselines. **Gate:** ≥70% clean completion and 3 reproducible failure mechanisms (incl. automation mediation). If missed → 3 devices, 12 pairs, 1 attack vector.
- Wk 5–8: implement + validate safeguards; freeze analysis.
- Wk 9–12: freeze corpus, run comparisons, freeze code.
- Wk 13–15: reproduce results, report.

## Owners
Hamdan — simulator/enforcement. Khalfan — attacks/corpus. Hussain — evaluation/reproduction. All cross-review.

## Resources
KU internal HPC for inference, simulation, analysis; institutional storage. No external funding.

## Things I noticed
- Proposal is dated 16 Sept; today is 4 Oct, so if week 1 started mid-Sept we are already ~week 3 and the week-4 gate is close. Need actual dates.
- "Pinned, locally hosted tool-using model" is not named; it drives the whole harness and latency budget.
- Virtual Home Assistant is needed only for trace validation (≥6 traces), not for the core simulator — worth confirming.
- The reference to Approved Too Late [7] is dated 2026-08 (arXiv:2608.26306); I have not verified it.
