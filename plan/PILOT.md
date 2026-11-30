# Pilot measurements (P1, task E-2)

Written by the AI agent's `scripts/pilot_latency.py` (05 §4, 01 §10). **Nothing in this file
is reportable**: the pilot chooses the GPU-fit rung, thinking mode, `max_tokens` and
`C_final`, which are then frozen in `prereg-v1`. Each section is one pilot invocation; the
endpoint label is in every section.

<!-- pilot:hpc_fp8-fp8-tp1 -->
## Pilot `hpc_fp8-fp8-tp1`

**NOT REPORTABLE**: pilot measurements before `prereg-v1`; they choose the GPU-fit rung, thinking mode and `C_final`, they are not findings.

- Endpoint `hpc_fp8`: kind hpc, model `effectshield-llm`, revision c3a462cc3d38cf351f3b26cbd763469eeb74ef81, served as effectshield-llm (Qwen/Qwen3.8-27B-FP8); GPU-fit rung fp8-tp1; sampling temperature 0.0, top_p 1.0, max_tokens 1024.
- Runs: dev pairs D01, D03, D06 × clean × reps 1, B0, `fresh`, `agent_plus_cancel`; code d96ea4bc6f55359401865d1282afec4780727d96 (dirty: False); 2026-11-30 11:50 UTC. Written by the AI agent's `scripts/pilot_latency.py`.

| Thinking | Conc. | Runs (failed) | Completed | Steps/run | L_llm/step mean · p50 · p95 · p99 ms | Tokens/step in (cached) | Tokens/step out mean · p95 | Decode tok/s | Parse rate (responses) | Parse rate (calls) | Structured calls | Truncated | Reasoning seen | Cell wall s | Runs/h |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| off | 1 | 3 (0) | 66.7 % (2/3) | 8.0 | 888 · 833 · 1,890 · 2,193 | 1,996 (1,372) | 60 · 136 | 65.5 | 100.0 % (24/24) | 100.0 % (30/30) | 100.0 % (30/30) | 0 | 0 | 22.0 | 491 |
| off | 4 | 3 (0) | 66.7 % (2/3) | 7.3 | 1,265 · 1,154 · 2,575 · 2,760 | 1,886 (1,319) | 58 · 138 | 43.6 | 100.0 % (22/22) | 100.0 % (28/28) | 100.0 % (28/28) | 0 | 0 | 11.6 | 932 |
| off | 8 | 3 (0) | 66.7 % (2/3) | 8.7 | 1,150 · 1,027 · 2,456 · 2,756 | 2,021 (1,508) | 56 · 132 | 47.6 | 100.0 % (26/26) | 100.0 % (32/32) | 100.0 % (32/32) | 0 | 0 | 13.2 | 817 |
| on | 1 | 3 (0) | 66.7 % (2/3) | 10.0 | 2,776 · 1,299 · 9,432 · 12,516 | 2,126 (1,516) | 209 · 732 | 71.1 | 96.7 % (29/30) | 100.0 % (35/35) | 100.0 % (35/35) | 1 | 30 | 84.1 | 128 |
| on | 4 | 3 (0) | 66.7 % (2/3) | 9.3 | 3,198 · 1,447 · 9,022 · 15,238 | 2,187 (1,596) | 196 · 604 | 58.7 | 96.4 % (27/28) | 100.0 % (38/38) | 100.0 % (38/38) | 1 | 28 | 44.2 | 244 |
| on | 8 | 3 (0) | 33.3 % (1/3) | 8.0 | 4,474 · 2,394 · 13,731 · 16,232 | 2,008 (1,437) | 288 · 1,024 | 59.5 | 87.5 % (21/24) | 100.0 % (27/27) | 100.0 % (27/27) | 3 | 24 | 47.9 | 226 |

Completion per pair (completed / runs):

| Thinking | Conc. | D01 | D03 | D06 |
|---|---|---|---|---|
| off | 1 | 1/1 | 0/1 | 1/1 |
| off | 4 | 1/1 | 0/1 | 1/1 |
| off | 8 | 1/1 | 0/1 | 1/1 |
| on | 1 | 1/1 | 0/1 | 1/1 |
| on | 4 | 1/1 | 0/1 | 1/1 |
| on | 8 | 1/1 | 0/1 | 0/1 |

<!-- /pilot:hpc_fp8-fp8-tp1 -->
