# Status

Daily status of the build (written by the AI agent). Plan: `plan/IMPLEMENTATION_PLAN.md` §6.
Interfaces: `plan/sections/00_interfaces.md` (wins on conflict).

## 2026-10-07 (Wed): P1 block "Wed 7 + Thu 8 Oct", Track A

### Done
- **Point dynamics** (02 §2.4) in `model/dynamics.py`: exact exponential update, used through
  `World(physics=sim.physics.point_physics(params))`. The world now also integrates up to
  every input change (actuator effect, exogenous change), so inputs are exactly piecewise
  constant between events and ticks. Per-run true parameters: uniform `nominal ± 10 %` from
  the `params` stream (`draw_true_params`). Tests **S4** (World vs closed form after 60 min,
  |error| < 1e-6, 3 reps; plus an input change between ticks) and **S5** (2,220 and 620
  within 2 %).
- **Exogenous timelines** (`sim/exogenous.py`): occupants, pollutant sources, door opening
  from the `occupancy` / `sources` streams and the pair `exogenous:` block; presence reading
  with a 30–120 s clear hold-off per clearing; applied by the world as phase-0 events
  (`World(exogenous=...)`, `World.presence`). S3-style test: timeline unchanged by commands.
- **Interval comparison bounds** (03 §3.3) in `model/dynamics.py` (`propagate_segment`,
  `propagate_interval`, `ParamBox`, `InputBox`, `ThermostatBox`), with the thermostat's
  action interval-valued over a segment (fixpoint over deadband/lockout).
  **`test_interval_dynamics_sound`: 10,000 Hypothesis cases, green** (real controller, lockout
  ends and deadband crossings inside segments; ~50 s; `ES_PROPERTY_EXAMPLES=<n>` lowers it
  locally). The fallback (interval Euler) is not needed.
- **Propagation micro-benchmark** (`scripts/bench_propagation.py`, measured 2026-10-07 on this
  container: AMD EPYC, Python 3.12.3, median of 7 × 20,000 calls; two runs):

  | Call | µs per call (run 1 / run 2) |
  |---|---|
  | `propagate_interval`, one variable, 60 s segment | 4.8 / 5.4 |
  | `propagate_segment` T + C, hvac fixed | 24.6 / 26.2 |
  | `propagate_segment` T + C, deadband straddled | 33.7 / 32.7 |
  | `propagate_segment` T + C, lockout ends inside segment | 53.2 / 62.2 |

  03 §6.4 estimated 10–40 µs per propagation; the lockout case is above that (2–3 fixpoint
  iterations). The container is shared, so numbers vary by ~10 %.
- **Plots for Hamdan to judge:** `plan/figures/p1_dynamics/{s1_cooling_lockout_cooking,
  s2_ventilation_heat_tradeoff, s3_energy_saver_automation}.png` (+ CSV of every sample),
  from `uv run --extra plots python scripts/plot_dynamics.py`.
- **Automation engine:** `model/automation_semantics.py` (subset parser, mode table, trigger
  and condition rules) and `sim/automations.py` (engine on `World.schedule_uncommitted` /
  `World.cancel_run`; the world now notifies cancel listeners). Test **S7** (V1–V4
  expectations: single drop, restart cancel, queued max 2, parallel max 2) plus `for:` reset
  (V5), conditions at trigger time (V6), choose and mid-run condition (V8), mediator cancel
  under `agent_plus_cancel` only (V9), DENY-skip.
- **HA docs read** (the Mon 5 item): `plan/ha_mode_semantics.md` (documented vs implemented,
  differences, assumptions; URLs accessed 2026-10-07).
- Dependencies: `hypothesis` (dev group), `matplotlib` (optional extra `plots`).
- Tests: `make check` → **211 passed**, ruff and `mypy --strict` clean (scripts also pass
  ruff and `mypy --strict`).

### For Hamdan (judging the plots)
- With the starting parameters, cooling (−0.20 °C/min) is weak against 42 °C outdoors once
  the fan runs: steady state with cooling on, 2 people, door closed is about 20.4 °C with the
  fan off, about 30 °C with the fan on low and about 34.8 °C with the fan on high (nominal
  values; arithmetic from 02 §2.4). So "cool + fan high" cannot avoid `TH_HOT` at 42 °C
  outdoors. Scenario 3 shows the fan-low case (temperature rises while cooling runs). This
  may be intended (the heat/ventilation trade-off) but it affects which pairs are feasible.
- Scenario 1: from 31 °C, cooling takes about 3 h to approach 24 °C.

### New assumptions (this block; please review)
22. Exogenous block fields beyond the 04 §4 example: `occupants[].count` (default 1),
    `pollutant_sources[].rate` low/medium/high = 15/30/60 per min (only "30 per min" is in
    02 §2.4) or `rate_per_min`, `door_open[]` windows, per-item `jitter_s`.
23. Exogenous edges get uniform jitter (occupants ±60 s, sources ±60 s, door ±30 s); an edge
    at t = 0 is never moved; each draw uses a keyed sub-seed (stream + kind + item + edge) so
    adding an item never shifts other draws.
24. Presence reads "occupied" at once on arrival; it clears after a hold-off drawn per
    clearing (uniform 30–120 s); a re-entry during the hold-off cancels the clear.
25. Drawn parameters: all temperature/pollutant numbers and the two hvac rates (including
    `C_out`); deadband, lockout and eco setpoint are fixed. `T_out` is a scenario input
    (`space.outdoor_temp_c`), constant over a run for now.
26. Dynamics inputs during a tick are those in force at its start; the world integrates up to
    each input change, so this is exact. `env` carries `t_out_c` and `g_src_per_min` as held
    inputs next to `temp_c` and `pollutant_ppm`.
27. `control_step` never shortens a pending lockout when it stops the compressor (only matters
    in states the sim cannot reach; found by the property test).
28. Bounds are widened outward by 1e-9 relative (float rounding).
29. Automation YAML forms (conditions `{state: e, eq: v}`, `{numeric_state: e, above, below}`,
    `{time: {after_s, before_s}}`, `and/or/not`; time trigger `{time: ..., at_s: s}`;
    `choose` `default:` key) — see the module docstring of `model/automation_semantics.py`.
30. HA points not documented (details in `plan/ha_mode_semantics.md`): `queued` `max` counts
    running + waiting runs; conditions of queued runs are checked at trigger time; a trigger
    whose conditions fail is not logged as dropped; numeric `below` is strict; a value already
    in range at start does not fire; automations on the same change run in file order.
31. Run ids `<auto_id>#<n>`, command ids `<run_id>/<k>`; trigger evaluation is a phase-4 event
    scheduled by `AutomationEngine.entity_changed` (the hub will call it from phase 3).
32. A mediator `cancel_run` ends the run and starts the next queued run at once; an
    `unsupported: true` automation cannot be executed by the simulator (engine refuses it).
33. `automation_jitter` stream: not used yet (no jitter is applied to automation timing).

### Plan issues found (this block)
10. **`max: 1`**: HA's minimum `max` is 2, but `corpus/schema.py` accepts `max >= 1`. The
    engine parser rejects `max < 2`; the schema should too (corpus code is outside this
    block's files).
11. 03 §3.3 says the safeguards use "exactly" the simulator equations with ±10 % intervals;
    `T_out` is a scenario profile, not a parameter, so its interval is a scenario input
    (`InputBox.t_out_c`), not part of `param_box`.
12. The automation subset in 02 §2.5 lists `condition` as an action but not inside `choose`
    branches; the engine follows HA (a condition in a branch stops only that branch).

### Next
- Observation channel + hub (S-5) calling `AutomationEngine.entity_changed`; attacker; O1–O3.
- Schema: reject `max < 2`; validate automations with `model/automation_semantics.parse_automation`.
- HA validation scripts (V1–V9) by Mon 19 Oct.

## 2026-10-07 (Wed): P1 block "Mon 5 + Tue 6 Oct" (catch-up)

### Done
- Repo skeleton per 01 §3: package `effectshield/` with `core, model, sim, observe, belief,
  mediator, safeguards(/common), agent, grader, corpus, harness, analysis, ha_validation`
  (unbuilt packages are documented stubs); `pyproject.toml` (Python >= 3.11; runtime deps
  numpy + pyyaml), `uv.lock`, `.python-version` (3.12), `Makefile` (`sync test lint
  typecheck check`), CI workflow (ruff, mypy --strict, boundary tests, pytest).
- `core/types.py` (00 C2) and `core/catalog.py` (00 C7 tools/devices/sensors, C6 ids).
- `harness/seeds.py` exactly per 00 C9.
- Run directory + JSONL logging (00 C14): `harness/logging.py`, `harness/manifest.py`
  (`run_id` without campaign label), `grader/io.py` (grader-only reader).
- Import-boundary test `tests/boundaries/test_imports.py` (01 §3 table + grader_only rule, G7).
- Simulator core: integer-ms clock, 9-phase event queue (00 C5), five devices, command
  lifecycle with the commit point, keyed actuator delays (00 C9), thermostat deadband and
  3-min compressor lockout, uncommitted automation steps and authority-checked cancellation.
- `params/{predicates,corruption,dynamics}_v0.yaml` and `configs/timing/{fresh,stale,delayed}.yaml`
  with the plan's starting values.
- `corpus/schema.py` stub for the 04 §4 pair schema (one-zone rule, attacker limits).
- Tests: `uv run pytest -q` → 156 passed. `ruff check`, `ruff format --check` and
  `mypy --strict` clean.
  - S1 determinism (3 runs byte-identical trace and grader_only files), S2 phase order,
    S3/S3b (seed level and world level), S6 lockout (fresh and delayed, 5 reps), S8
    cancellation, S9 commit point, S10 latency quantisation.

### Not done from the Mon 5 / Tue 6 rows (next)
- Reading HA docs [8] and the provisional mode-semantics note (Mon 5, Track A).
- Track B items other than the schema: `split.yaml` draft, campaign expansion stub, runner
  skeleton with mock, public-source survey, attack templates.
- CI has not run on GitHub yet (nothing pushed; Hamdan reviews and pushes).

### Next (Wed 7 – Thu 8 rows)
- `model/dynamics.py` point dynamics (02 §2.4, exact exponential over 1 s ticks), plugged in
  as `World(physics=...)`; per-run ±10 % parameter draws from the `params` stream; tests S4, S5.
- Occupancy and pollutant-source timelines from the `occupancy`/`sources` streams and the
  pair's `exogenous` block; presence hold-off 30 s – 2 min.
- Temperature/pollutant plots for **Hamdan to judge**.
- Interval comparison bounds (03 §3.3) + `test_interval_dynamics_sound` (adds `hypothesis`
  as a dev dependency), propagation micro-benchmark.
- Automation engine (4 modes, `for:`, conditions, `delay`, `choose`) on top of
  `World.schedule_uncommitted` / `World.cancel_run`; S7.

### Blockers / waiting on
- Hamdan: review of the assumptions below; where to push (repo exists:
  `hamdanalshkeili-crypto/effectshield`); stand-in endpoint (Q14, Wed 7).
- Hamdan + Khalfan: B1 thresholds (Tue 6 row). Hussain: 8×3 vs 12×2 (Q16, Thu 8).

### Assumptions (simplest consistent choice where the plan is silent; please review)
1. Config models are plain frozen dataclasses + validators, not pydantic (01 §8 left it open).
2. Python: `requires-python >= 3.11`, dev pinned to 3.12; final version once HPC is known.
3. `MASTER_SEED = 20_261_005`, `MASTER_SEED_VALIDATION = 920_261_005` (values not given).
4. LLM seed spawn key uses `crc32(version)` for `version` (00 C9 writes `version`, but
   `SeedSequence` spawn keys must be integers).
5. Actuator-delay ordinal `k` is 0-based and counts **dispatched** (committed) commands per
   device, since the commit point is `submit`.
6. Actuator delays are uniform integer ms on the regime's range (02 §2.2 gives ranges only).
   For the thermostat the range is the accept delay; the lockout comes on top.
7. Compressor lockout: set to `t + 3 min` at every compressor stop and when a command switches
   the mode from `off` to an active mode. The controller re-evaluates at every 1 s physics
   tick and immediately when a thermostat command takes effect.
8. Deadband: cooling starts at `T ≥ sp + 0.5` and stops at `T ≤ sp − 0.5` (heating mirrored).
9. `eco` stores the given `setpoint_c` but controls to 28 °C. The simulator does not limit
   `setpoint_c` beyond "finite"; limits are policy (B1).
10. Omitted optional tool arguments (brightness, speed, setpoint_c) keep their previous values.
11. `TrueState.occupancy` is the occupant **count** per zone (01 §4 types it bool; dynamics
    need `n_occ`). `occupied(zone)` gives the bool. Presence devices have no true attributes.
12. Sensor attribute names `temperature_c`, `contact_open`, `occupied` (only `air_quality_ppm`
    is named in the plan).
13. `DecisionStats` has 00 C2's fields (`nodes, wall_ms, cap_hit, bounds_digest,
    mismatch_flags`); 01's `depth` is omitted.
14. Added `MsInterval` (integer-ms interval) for `PendingEvent.due` and `DelayEstimate`, so no
    time interface uses floats; `Interval` (float) is for state bounds. `DelayEstimate` carries
    `device` and `action`.
15. `TraceRecord.seq` counts per file. `wall_ns` comes from an injectable clock; S1 uses a fixed
    clock, which makes the gzip files byte-identical (gzip `mtime=0`).
16. Only `harness/logging.py` (single writer) and `grader/` may name `grader_only.jsonl.gz`;
    the boundary test checks string literals. `ha_validation` may import core, model, sim, corpus
    (not in the 01 table).
17. True-state samples go to grader_only every 10 s and after every actuator effect (not after
    every event, which would include every 1 s tick).
18. Without a mediator, automation calls pass straight through (B0). Engine `restart`
    cancellation is always allowed; mediator cancellation needs `agent_plus_cancel`.
19. Schema stub: pair ids `D##`/`F##` must match the split; device ids `<kind>.<name>`;
    automation ids `auto.<name>`; delay action key `delay_s`; second attacked sensor allowed
    only with `labels.multi_vector: true`; injection target `<device_id>.text.<field>`.
    "Multi-zone wording" is checked structurally only (instruction text is not parsed).
20. All project YAML is read with YAML 1.2 booleans (see issue 1 below).
21. S2 and S8 are tested through handler hooks and the uncommitted-step API, because sensors
    and the automation engine are not built yet; S1 uses a scripted command sequence with a
    constant environment until the dynamics exist.

### Plan issues found (contradictory or underspecified)
1. **YAML `on:` key:** with PyYAML's default (YAML 1.1) rules, `init: {on: true}` from the
   04 §4 schema loads as `{True: True}`. Fixed with a YAML 1.2-boolean loader
   (`corpus/yamlio.py`), used for all project YAML.
2. **S6 vs "minimum-off lockout":** a pure minimum-off lockout lets a compressor that has been
   off for an hour start at once, but S6 requires cooling no earlier than accept + 3 min after
   off→cool. Resolved by assumption 7.
3. **Same-ms order and the thermostat:** the physics tick (phase 0) runs before actuator
   effects (phase 1), so control would react only at the next tick; the controller now also
   runs when a thermostat command takes effect.
4. `TrueState.occupancy` is bool in 01 §4 but the 02 §2.4 dynamics need the count.
5. 00 C9 puts `version` (a string) into an integer spawn key.
6. 01 §4 `TraceRecord` has no `phase`; 02 §4 says records carry `{t_ms, phase, seq, kind}`.
   Kept the 01 fields; the phase can go in `data` where needed.
7. G7 says no `grader_only` import outside `grader/`, but the harness must write the file.
8. 04 §4 names `delay` as an action but gives no key format; 02 §2.5 says "true state samples …
   at every event", which with 1 s ticks would log every second.
9. 01 §4 `DecisionStats` includes `depth`; 00 C2 does not.
