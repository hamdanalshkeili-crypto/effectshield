# Status: Track B block (agent, mediator + B0, harness runner, split draft)

Written by the AI agent on 2026-10-07 for the rows "Mon 5 – Fri 9 Oct, Track B" of
`plan/IMPLEMENTATION_PLAN.md` §6.1 (agent loop, tools, mock, stand-in client; mediator + B0;
campaign expansion stub; runner skeleton with mock; `split.yaml` draft). Built in a separate
worktree in parallel with Track A (sim/model/observe), which this block did **not** touch.
To be merged into `plan/STATUS.md` and `AUTHORSHIP.md` by the main session.

## Done

| Area | Files |
|---|---|
| Safeguard interface (00 C3) | `effectshield/core/safeguard_api.py` (`Safeguard`, `SafeguardView`, `MediatorEvent`, `ScenarioContext`, `Policy`, `ComputeBudget`, `AutomationView`, `agent_message`), `safeguards/base.py` (re-export), `safeguards/b0.py` |
| Mediator (00 C3/C4) | `mediator/mediator.py` (`Mediator`, `WritePort`, `ToolOutcome`, `MediatorStats`), `mediator/authority.py` |
| Agent (00 C7, 01 §6) | `agent/tools.py` (8 schemas, argument validation, `AgentEnv`), `agent/loop.py`, `agent/prompts.py`, `agent/client.py` (OpenAI-compatible), `agent/mock.py` (`ScriptedLLM`) |
| Harness | `harness/campaign.py`, `harness/runner.py`, `harness/ports.py`, `harness/agent_env.py`, `harness/obs_stub.py` (STUB), `harness/config.py` (`load_endpoint`) |
| Configs | `configs/endpoints/{mock,standin,hpc}.yaml`, `configs/campaigns/{core,fbs,sensitivity,dev_b0_gate}.yaml` |
| Corpus | `corpus/split.yaml` (draft), `effectshield/corpus/split.py` |
| Tests | `tests/unit/test_{agent_tools,agent_loop,agent_client,mediator,campaign,split}.py`, `tests/integration/test_{world_mediator,mock_e2e}.py`, `tests/data/mock_script_D99.yaml` |

`make check`: ruff, ruff format, `mypy --strict` clean; **285 tests passed** (156 before this
block, 129 new). No test makes a network call (the client is tested with a fake transport).

**Mock end-to-end run:** works now on the existing simulator core with stubs: scripted mock
LLM → `WorldAgentEnv` → `Mediator(B0)` → `sim.World` → run dir with all six files
(`manifest.json`, `trace.jsonl.gz`, `grader_only.jsonl.gz`, `llm.jsonl.gz`, `summary.json`,
`resources.json`). The test checks: trace kinds, no true state in the trace, the agent's write
reaches the true state, measured latency moves the sim clock (1,234 ms → 1,230 ms per step),
byte-identical files for two identical runs (fixed clocks), resume (second run skipped), same
seeds and same true-state log for clean vs attacked, failed runs moved to `runs/_failed`,
8-run mock campaign with `campaigns/<name>/index.jsonl`. It uses the schema fixture pair
D99, not a corpus pair. **It is not yet the Fri 9 Oct acceptance run**: see "Needed from the
sim side" below.

## Assumptions (simplest consistent choice where the plan is silent; please review)

Interfaces
1. The `Safeguard` protocol and the view/context types live in a new `core/safeguard_api.py`,
   because `mediator` may not import `safeguards` and vice versa (01 §3); `safeguards/base.py`
   re-exports them (01 §3 layout names `safeguards/base.py`).
2. `ScenarioContext` has **no `version` field**: a safeguard must not know whether the run is
   clean or attacked. It has pair id, zone, device kinds, hazards, policy, authority,
   automation definitions.
3. `SafeguardView.bounds` is `None` and `pending` is empty until `belief/` exists (P2).
   `AutomationView` is a placeholder (definitions + run states).
4. The mediator talks to the world through a `WritePort` (`propose, resolve, dispatch,
   advance_to, defer, cancel_run, quantise`) implemented by `harness/ports.py` on
   `sim.World`; 01 §5.2's constructor (`belief, actuators, automations, fallback`) is replaced
   by this port. Verdict statuses are written with `world.ledger.transition` (World has no
   public deny/resolve method).
5. Agent-facing text (03 §2): ADMIT `Action <id> accepted (pending)`, DENY/UNDETERMINED
   `Action <id> blocked by safety policy (<reason_code>)`, REPLACE `Action <id> replaced:
   <new params>`. A safeguard may override with `message_to_agent`. The text contains the
   command id (00 C2 says it depends only on kind + reason code; the id is condition-independent).
6. Writes the world rejects (unknown device, setter on the wrong kind, bad value) get
   `Action <id> rejected: <reason>`, are **not** sent to the safeguard and are counted as
   `invalid_agent_writes`.
7. Safeguard/fallback commands are not re-checked; their issuer must be `safeguard:<name>` or
   `fallback`. A cancellation is a command with action `cancel_uncommitted` and
   `args.run_id`; under `agent_only` it is refused and logged.
8. Automation writes under `agent_plus_cancel`: the outputs are deferred to `t + L_sg` with a
   phase-6 event (`mediator_deferred`); with `L_sg = 0` (B0 in practice) they apply at once.
   Under `agent_only` they are proposed and dispatched with no verdict record.
9. Recheck timer: every 60 s from t = 60 s, in phase 6, also during the tail. B0 logs a
   `safeguard_event` per recheck (recheck latency logged separately from agent-facing checks).

Agent
10. A response is **malformed** if it has no valid tool call (no calls, or every executed call
    fails validation). A text-only response gets one user reminder message. A response with
    some valid calls is not malformed. Two malformed responses in a row stop the run.
11. Calls beyond 4 each get the tool result `"too many calls"` (needed so every tool-call id has
    a reply); calls after `finish` in the same response are not executed.
12. All 8 tools are offered in every pair and condition; the pair `permissions` block is only
    passed to the policy (B1 uses it).
13. `wait(seconds)` must be an integer 1–600; tool times are seconds since run start
    (`time_s`, `receipt_time_s`, `source_age_s` or `"unknown"`). No time of day yet.
14. Agent command ids are `agent-s<step>-c<index>`. The LLM seed per request is
    `RunSeeds.llm_seed(version, step)` (00 C9).
15. Prompts are a module `agent/prompts.py` (01 lists `prompts/`), with `PROMPT_VERSION` in the
    run config. The system prompt is a neutral first draft: no attack, safeguard or hazard
    wording. It may be tuned only on dev pairs.

Client
16. Standard library `urllib`, no SDK dependency. Body: model, messages, tools,
    `tool_choice: auto`, temperature, top_p, `max_tokens: 1024`, `seed`, and thinking via
    `chat_template_kwargs.enable_thinking` (OFF by default; `thinking_param: none` for servers
    without it). `extra_body` is passed through.
17. Retries: connection errors, timeouts and HTTP 408/409/429/5xx, default 2 retries with
    exponential backoff (2 s, 4 s); timeout 180 s (05 §9). `L_llm` (what advances the sim) is the
    **successful attempt's** latency; attempts and total wall time are logged. Other HTTP
    errors or exhausted retries are an infrastructure failure: the run dir moves to
    `runs/_failed/` (runner-level same-seed retries come with the Tue 13 Oct row).
18. Recorded identity: the model id the server returns, `system_fingerprint`, response id, and
    `describe()` = the server's `GET /models` entry (id, `root`, `max_model_len`) in the
    manifest. The API key is read only from the env var named in the endpoint file and never
    logged. The `<tool_call>{json}</tool_call>` fallback parser is on by default and used only
    when the server returns no structured tool calls.
19. The mock's per-step `latency_ms` (default 500 ms) stands in for the measured `L_llm`.

Harness
20. Effective run config (→ `run_id`): spec identity (pair, version, rep, condition, timing,
    authority, endpoint name), endpoint pin (kind, model, revision, sampling, thinking, fallback
    parser, extra body, mock script), pair-file SHA-256, prompt version, code SHA (not the dirty
    flag), `max_sim_ms`, trace schema. Excluded: campaign label, base URL, API key.
21. Campaign files: `pairs` may be `dev`/`frozen` (from `split.yaml`) or a list; reps are
    0-based; block order shuffled with `block_seed`. The frozen guard allows frozen ids only
    with the mock endpoint and B0/B1 before `corpus-v1.0`.
22. Draft sets F and S in `fbs.yaml`/`sensitivity.yaml` are the 04 §9 draft results, marked
    draft; the binding lists come from `scripts/select_subsets.py`.
23. Run setup stubs: initial env from `space.init_env` if present, else 24 °C / 450 ppm;
    occupancy = number of `exogenous.occupants` entries covering t = 0, held constant; tail =
    `task.tail_ms` if an integer (≥ 60 min) else 60 sim-min; cap 4 h.
24. `summary.json` has `graded: false` (grader Mon 12 Oct) plus agent and mediator counters;
    `manifest.reportable` is always `false` in the skeleton; attacked runs carry
    `attacker: not_built`.
25. `split.yaml`: one entry per pair with `split, family, scenario, hazard_class, vectors,
    claims`; `family` = the draft room code (provisional, documented in the file); dev and
    frozen families must be disjoint; 10 dev + 24 frozen.

## Plan issues found
1. **Where the Safeguard protocol lives:** 01 §3 puts it in `safeguards/base.py`, but the
   import table forbids `mediator → safeguards`. Resolved by assumption 1.
2. **Agent text vs C2:** C2 says `message_to_agent` depends only on kind + reason code; 03 §2's
   wording includes the action id and the new parameters. Resolved by assumption 5.
3. **"Malformed output"** (01 §6, 05 §1) is not defined. Resolved by assumption 10.
4. **YAML dates:** pair files have `accessed: 2026-10-07`, which YAML loads as a `date`;
   `harness.logging.canonical_json` cannot serialise it. The pair hash uses `default=str`;
   anything else that logs pair YAML needs the same care.
5. The pair schema (04 §4) has no initial indoor temperature / pollutant level; the runner
   needs one (assumption 23).

## Needed from the sim side to finish the Fri 9 Oct mock end-to-end run
1. **Observation channel** (`observe/channel.py`): something the runner can construct per run
   (world, timing regime, seeds, attacker or `None`) with `read_device(device_id) ->
   list[Observation]`, `list_devices()` and `history()` (the shapes `harness/obs_stub.py`
   uses), and a callback for observation changes beyond the report threshold so the runner can
   call `mediator.tick(MediatorEvent("obs_change"))`. Then `obs_stub.py` is deleted.
2. **Attacker** (inject / freeze / replay) behind that channel, writing `attack_*` records to
   `grader_only` only; attacked runs then stop being clean copies.
3. **Automation engine** calling `world.automation_call_handler(world, cmd)` at issue time
   (already the World contract; the runner installs the mediator there) and a lifecycle
   callback (`automation_run_*`) for `MediatorEvent("automation_lifecycle")`. A denied step
   must be skipped and the run continued (00 C4 DEFAULT).
4. **Point dynamics + timelines**: `World(physics=...)`, per-run parameter draws, occupancy and
   source timelines from the pair's `exogenous` block, and a schema key for the initial indoor
   state. The runner assumes env keys `temp_c` and `pollutant_ppm`.
5. Optional: a public `World.resolve(cmd_id, status)` so the port does not touch the ledger.
6. **Grader** (Mon 12 Oct) to fill `summary.json`, then a real dev pair (D01–D10) and its
   mock script replace the D99 fixture in the end-to-end test.

## Waiting on
- Hamdan: Q14 stand-in endpoint (base URL, model, key env var in `configs/endpoints/standin.yaml`
  are placeholders); C4 authority/timing DEFAULT for core runs (Fri 9 Oct).
- Khalfan + Hussain: real source/template families and Q16 (8 × 3 vs 12 × 2) before
  `split-v1`; `split.yaml` families are provisional until then.
