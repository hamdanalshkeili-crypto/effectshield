# Home Assistant automation semantics: what HA documents vs what EffectShield implements

Written by the AI agent on 2026-10-07 (block "Wed 7 – Thu 8 Oct", Track A) before building
`effectshield/sim/automations.py` and `effectshield/model/automation_semantics.py`.
Provisional: the semantics are frozen at `sim-semantics-v1` (Fri 23 Oct) only after the
virtual-HA traces V1–V9 (02 §6) have been run by Hamdan.

**Sources** (all accessed 2026-10-07 with a web fetch tool; the tool returns a summary with
quotes, so wording below is quoted as returned, not checked character by character against
the live page):

- [M] Automation modes: https://www.home-assistant.io/docs/automation/modes/
- [T] Automation triggers: https://www.home-assistant.io/docs/automation/trigger/
- [TS] State trigger: https://www.home-assistant.io/triggers/state/
- [TN] Numeric state trigger: https://www.home-assistant.io/triggers/numeric_state/
- [C] Conditions: https://www.home-assistant.io/docs/automation/condition/
- [S] Script syntax / building blocks: https://www.home-assistant.io/docs/scripts/
- [A] Automation actions: https://www.home-assistant.io/docs/automation/services/

No HA version is stated on these pages; the HA image used for the traces will be pinned in
`ha_validation/VERSION`. Items marked **ASSUMPTION** are not documented on these pages and
must be checked by the traces.

## 1. Modes

| Topic | HA documents | We implement | Difference |
|---|---|---|---|
| `single` | "Doesn't start a new run while the automation is running, and logs a warning. This is the default." [M] | New trigger while a run is active is dropped; `automation_run_dropped(reason=single)`. Default mode `single`. | None (the warning becomes a trace record) |
| `restart` | "Stops the current run, including a delay or a wait that is running, and starts a new run." [M] | Active run cancelled via `World.cancel_run(reason="restart")`: its uncommitted steps (calls behind a delay, calls scheduled but not yet handed to the actuator) are dropped; already dispatched calls stay committed; new run starts at once. | None documented. **ASSUMPTION:** a call already sent by HA before the restart is not undone (matches our "committed effects are never cancelled") |
| `queued` | "Starts the new run after all previous runs have finished. The runs start in the order in which the automation was started." [M] | FIFO; the next queued run starts in the same ms the active run ends (or is cancelled by the mediator). | None documented |
| `parallel` | "Starts a new, independent run right away, next to the previous runs." [M] | New concurrent run. | None |
| `max` default/minimum | "The default is 10, and the minimum is 2." [M] | Default 10; the parser rejects `max < 2`. | **`corpus/schema.py` accepts `max: 1`** (stub checks `>= 1`). The engine parser rejects it, so a pair with `max: 1` loads in the schema but fails in the simulator. Fix in the schema (not edited in this block: outside the allowed files) |
| `max` reached | "When the automation starts while the maximum is reached, the new run doesn't start." Message: single "Already running.", queued/parallel "Maximum number of runs exceeded." [M] | Dropped and logged `automation_run_dropped(reason=max)`. | None |
| What `max` counts in `queued` | Not stated [M] | Running run + waiting runs ≤ `max` (so `max: 2` = one running + one waiting; V3: third trigger dropped). | **ASSUMPTION** (V3 checks it) |
| `max_exceeded` log level | Configurable [M] | Not modelled (always logged in our trace). | Logging only; no behavioural effect |

## 2. Triggers

| Topic | HA documents | We implement | Difference |
|---|---|---|---|
| State trigger without `from`/`to` | "fires on all state changes. It also fires when only an attribute changes." [TS] | Our entities are single values (`<device>.<attr>`), so there are no attribute-only changes; fires on any value change. | Attribute semantics not modelled (each attribute is its own entity) |
| State trigger with `from`/`to` | "attribute-only changes do not fire the trigger" [TS] | Fires when the value changes and matches `from`/`to`. | None for our single-value entities |
| `from: null` / `to: null` | Matches any state but only real state changes [TS] | Not supported as a special form (a YAML `null` is compared literally). | Not in the subset; the corpus does not use it |
| `for:` on state | "The amount of time the new state or new attribute value must remain unchanged before the trigger fires." Timer resets on restart/reload [TS] | Timer starts on a matching change; any change of the entity's value before it expires cancels it; a new matching change starts a new timer. Measured on hub state. | **ASSUMPTION:** what exactly resets the timer when `to` is not set and the value changes to another value that also matches (we restart the timer from the new change). The docs do not cover leaving and returning; V5 checks it |
| Numeric state | "fires when a value crosses a threshold. It does not keep firing while the value stays on the same side." Example: "crosses from 30 or below to above 30"; with both limits "fires when the value enters that range." [TN] | Fires on not-in-range → in-range; `above` and `below` are strict (`x > above`, `x < below`). Unknown or non-numeric values count as not in range. | **ASSUMPTION:** strict `below` (only `above` is shown by example); behaviour for unknown/unavailable values |
| `for:` on numeric state | the value "must remain unchanged or stay within the configured threshold before the trigger fires" [TN] | Timer survives changes that stay inside the range; leaving the range cancels it. | None |
| Initial state at load | Not stated | A state already in range when the engine starts does **not** fire (no crossing). | **ASSUMPTION** |
| Time trigger | Wall clock [T] | `at_s` on the simulated clock, fires once. | Sim time instead of time of day (modelling choice) |
| Event trigger | HA event bus [T] | Named scenario events (`AutomationEngine.fire_event`). | Modelling choice |
| Several automations on one change | Not stated | Evaluated in the order the automations are listed in the pair file. | **ASSUMPTION / modelling choice** (V7) |

## 3. Conditions and actions

| Topic | HA documents | We implement | Difference |
|---|---|---|---|
| When automation conditions are checked | "A condition checks the state at the moment the automation runs, not at the moment of the trigger." "If any of the conditions returns `false`, the automation won't start." "The automation will be executed if all conditions return `true`." [C] | Checked once, when the trigger fires (before the mode decision); all must hold (AND); never re-checked during the run (V6). | **ASSUMPTION:** for `queued` runs we check at trigger time, not when the queued run starts. The quoted sentence could be read either way; V3/V6 variants must check it |
| Condition failing vs mode | Not stated | A trigger whose conditions fail neither starts, queues nor drops a run (no `dropped` record). | **ASSUMPTION** |
| `delay` | "pauses the automation or script for a set time." [S] | `delay_s` (integer ms after rounding); the run counts as running during the delay (so `single` drops, `restart` cancels). | None |
| `condition` action | "If it is not met, the sequence stops." "only stops the sequence it is in. Inside another building block, it only stops the actions of that building block." [S] | A false `condition` step stops the sequence it is in: inside a `choose` branch only the rest of that branch is skipped and the run continues after the `choose`; at top level the run ends (`automation_run_end(reason=condition)`). | None (first draft ended the whole run; fixed before commit, test `test_condition_inside_choose_stops_only_the_branch`) |
| `choose` | "runs the actions of the first option whose conditions are all met. If no option matches, it runs the default actions" [S] | Same, at most 2 options (+ `default`), conditions evaluated when the step is reached. | Limited to 2 options (subset rule, 02 §2.5) |
| `wait_template`, `wait_for_trigger`, `repeat`, templates, scripts, `continue_on_error`, `stop` | Documented building blocks [S] | Not supported: parsing raises unless the automation is marked `unsupported: true`; such automations cannot be simulated (safeguards return UNDETERMINED for them, 02 §2.5). | Out of subset by design |
| Stopping a running automation | `automation.turn_off`: "Disable an automation and, unless you say otherwise, stops the actions it is running" [A] | `World.cancel_run(run_id)` under `agent_plus_cancel` drops the run's uncommitted steps; the engine ends the run and starts the next queued run. | Granularity differs: HA turns off the whole automation (all runs, and later triggers); our mediator cancels one run. V9 compares the single-run case only |

## 4. Things HA has that the simulator adds or removes on purpose

- **Hub state, not true state:** triggers and conditions read the hub's values (observations
  after the attacker hook), as HA reads its entity states (02 §2.5 design choice).
- **Mediation:** each automation call is an uncommitted step until the world hands it to the
  mediator (phase 5). A DENY skips that call and the run continues (00 C4 DEFAULT, Hamdan to
  confirm by 9 Oct). HA has no equivalent; this is part of the EffectShield setting, not HA
  semantics.
- **Phase order:** trigger evaluation runs in phase 4 and steps in phase 5 of the same ms
  (00 C5). HA's own scheduling jitter is absorbed by the ±0.5 s timing tolerance of 02 §6.
- **Restart/reload of HA** (which resets `for:` timers [TS][TN]) never happens in a run.
