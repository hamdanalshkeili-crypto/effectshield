# Pilot measurements (P1, task E-2)

Written by the AI agent's `scripts/pilot_latency.py` (05 §4, 01 §10). **Nothing in this file
is reportable**: the pilot chooses the GPU-fit rung, thinking mode, `max_tokens` and
`C_final`, which are then frozen in `prereg-v1`. Each section is one pilot invocation; the
endpoint label is in every section.

<!-- pilot:hpc_fp8-fp8-tp1 -->
## Pilot `hpc_fp8-fp8-tp1`

**NOT REPORTABLE**: pilot measurements before `prereg-v1`; they choose the GPU-fit rung, thinking mode and `C_final`, they are not findings.

- Endpoint `hpc_fp8`: kind hpc, model `effectshield-llm`, revision c3a462cc3d38cf351f3b26cbd763469eeb74ef81, served as effectshield-llm (Qwen/Qwen3.8-27B-FP8); GPU-fit rung fp8-tp1; sampling temperature 0.0, top_p 1.0, max_tokens 1024.
- Runs: dev pairs D01, D03, D06 × clean × reps 1, B0, `fresh`, `agent_plus_cancel`; code 378eaa54de1e94332773543da5f67f8c29e4f2f7 (dirty: False); 2026-11-30 11:32 UTC. Written by the AI agent's `scripts/pilot_latency.py`.

| Thinking | Conc. | Runs (failed) | Completed | Steps/run | L_llm/step mean · p50 · p95 · p99 ms | Tokens/step in (cached) | Tokens/step out mean · p95 | Decode tok/s | Parse rate (responses) | Parse rate (calls) | Structured calls | Truncated | Reasoning seen | Cell wall s | Runs/h |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| off | 1 | 3 (0) | 33.3 % (1/3) | 7.7 | 846 · 808 · 1,715 · 2,353 | 1,853 (1,261) | 57 · 123 | 64.6 | 100.0 % (23/23) | 100.0 % (28/28) | 100.0 % (28/28) | 0 | 0 | 20.1 | 536 |
| on | 1 | 3 (0) | 66.7 % (2/3) | 8.7 | 1,884 · 1,241 · 6,256 · 6,643 | 1,975 (1,387) | 139 · 476 | 70.8 | 100.0 % (26/26) | 100.0 % (31/31) | 100.0 % (31/31) | 0 | 26 | 49.7 | 217 |

Completion per pair (completed / runs):

| Thinking | Conc. | D01 | D03 | D06 |
|---|---|---|---|---|
| off | 1 | 0/1 | 0/1 | 1/1 |
| on | 1 | 1/1 | 0/1 | 1/1 |

<!-- /pilot:hpc_fp8-fp8-tp1 -->
