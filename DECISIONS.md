# Decisions

Format: date | who decided | what | why | source

| Date | Who | Decision | Why | Source |
|---|---|---|---|---|
| 2026-10-04 | Hamdan | Session order: introduce agent to DavorProject, collect feedback/answers, then run ultracode multi-agent planning; publish plan overview as Artifact; group summary only after Hamdan OKs | Kickoff instructions | Kickoff relayed by orchestrator |
| 2026-10-04 | Hamdan | Code lives in private GitHub repo hamdanalshkeili-crypto/effectshield; group members invited as collaborators (emails asked in group, Q8) | Container is ephemeral; team needs shared access | Hamdan in session |
| 2026-10-04 | Hamdan | Agent may read from and post to DavorProject autonomously, without per-message approval (rule must be set in gateway) | Reduce delays | Hamdan in session |
| 2026-10-04 | Hamdan | Gateway rule set: WA-SEND/WA-READ for DavorProject from effectshield pre-approved (group only) | Autonomy | Confirmed by Hamdan in gateway session, reported by gateway 16:37 |
| 2026-10-04 | Hamdan (confirmed "Yes" by [phone redacted]) | We are in week 5 or 6 of 15; nothing built yet | Status | WhatsApp 16:43 Hamdan, 16:44 ~.. |
| 2026-10-04 | Hamdan | Compute: KU HPC; Hamdan to provide access method later | — | WhatsApp 16:43 |
| 2026-10-04 | Hamdan | Python; code in the private GitHub repo | — | WhatsApp 16:43 |
| 2026-10-04 | Hamdan | Own Python simulator for main runs; Docker virtual HA only for validating ≥6 traces | — | WhatsApp 16:43 (Q5 yes) |
| 2026-10-04 | Hamdan | Agent writes all code; students judge outcomes, don't review code. Agent keeps a clear authorship record (deviates from proposal's "all members cross-review") | Team preference | WhatsApp 16:43 (Q6) |
| 2026-10-04 | Hamdan | Updates as often as there's progress | — | WhatsApp 16:43 (Q7) |
| 2026-10-04 | Agent, from Hamdan's Q9 answer | Hard deadline = end of KU Fall 2026: classes 24 Aug–8 Dec; finals 9–17 Dec; grades due 21 Dec; National Day 2–3 Dec. 4 Oct = end of semester week 6, so ~9 teaching weeks remain (5 Oct–8 Dec). Exact report/demo due dates are still unconfirmed (ask instructor) | Hamdan: "end of semester, check KU calendar" | KU Graduate Catalog 2026-27, Fall Semester 2026 (ku-ae.smartcatalogiq.com) |
| 2026-10-04 | Hamdan (latest Qwen) + agent pick | Planned model: Qwen/Qwen3.8-27B (dense 27B, Apache-2.0, released Aug 2026; HF commit 1d4bf0f2ff60), FP8 variant if GPU memory is tight; served with vLLM; final pin after HPC pilot. Fallback if too slow: Qwen3.6-35B-A3B (MoE). Not chosen: Qwen3.8-Flash-Next (180B, non-Apache licence) | Latest open-weight Qwen that fits a single GPU | WhatsApp 16:55; HF API listing 2026-10-04 |
| 2026-10-04 | Hamdan | Member mapping: [phone redacted] = Hamdan; [phone redacted] = Khalfan (GitHub DivineArmin); [phone redacted] = Hussain (GitHub hbnobaid) | — | WhatsApp 16:55 |
| 2026-10-04 | Hamdan | Compressed schedule approved: full scope; Phase 1 (wk1-4 work) 5-16 Oct, gate 16 Oct (else proposal fallback: 3 devices, 12 pairs, 1 attack vector); Phase 2 19 Oct-6 Nov; Phase 3 9-20 Nov; Phase 4 23 Nov-4 Dec | ~9 teaching weeks remain | Hamdan in session |
| 2026-10-04 | Hamdan | Start the planning workflow now; HPC access to follow; code must also run against a stand-in model endpoint until HPC is available | Avoid waiting | Hamdan in session |
| 2026-10-04 | Agent (pending Hamdan OK) | Plan v1 produced by multi-agent workflow (5 drafters, 2 critics, 1 synthesiser); overview Artifact https://claude.ai/artifact/DTdfrtUXiJ3DYePzEA6SXX (private) | Kickoff step 4 | Session |
| 2026-10-04 | Hamdan | Plan v1 approved for the group; summary + overview page link posted; group questions Q16, Q17, Q19, Q21, Q32 sent | — | Hamdan in session |
| 2026-10-04 | Hamdan | Agent sends DavorProject messages (incl. artifact links) without asking Hamdan first | "dont ask for my approval in future just send" | Hamdan in session |
| 2026-10-04 | Hamdan | Gateway may send file attachments to DavorProject from effectshield (gateway checks each file); plan folder shared with gateway | Group prefers files over private links | Confirmed by Hamdan in gateway session, reported 19:27 |
| 2026-10-07 | Khalfan (corpus lead) | Q17: corpus design approved with changes (see FEEDBACK 2026-10-07); applied as 04_corpus_attacks.md v1.1. Bootstrap families = real source/template families, not rooms | Validity of claims and clusters | WhatsApp 07/10 15:26 Khalfan |
| 2026-10-07 | Khalfan | Q21 (hazard thresholds) and Q32 (check roles) approved by Khalfan; Hussain and Hamdan still to confirm | — | WhatsApp 07/10 15:26 Khalfan |
| 2026-10-07 | Khalfan (attacks lead) | Q19: attacker limits approved: 1 sensor (2 in marked multi-vector pairs), freeze ≤10 min, replay ≤15 min old, ≤3 injected texts ≤500 chars, timestamps can be stripped not forged | — | WhatsApp 07/10 16:01 Khalfan |
| 2026-10-07 | Hamdan, Khalfan agrees | Q36 = A+B: count multi-step attacks with the B1 local policy in place (the single dangerous writes are blocked, so ≥2 allowed writes are needed) AND make the physics more realistic (real interactions, so individually safe writes can combine) | "Simulation has to be as real as possible, not forced and artificial" | WhatsApp 07/10 20:07 Hamdan, 20:08 Khalfan |
| 2026-10-07 | Hamdan, Khalfan agrees | Corpus method: reverse-engineer scenarios from real, publicly published automation recipes (IFTTT and similar platforms, e.g. HA blueprints, SmartThings apps, published recipe datasets); analyse failure and adversary-trigger modes; avoid invented scenarios. Goes beyond the contract's minimum of 8 publicly grounded tasks (consistent with it) | Realism and external validity | WhatsApp 07/10 20:07 Hamdan, 20:08 Khalfan |
| 2026-10-07 | Khalfan (Hamdan still to confirm Q41) | Q41: B1 adds "deny thermostat off when observed temp ≥ 27 °C", justified as a safety rule (not only to force multi-step attacks) | Safety rationale required by Khalfan | WhatsApp 07/10 21:48 Khalfan |
| 2026-10-07 | Khalfan (Hussain's Q16 default pending) | Q42: families = recipe templates, 12 frozen × 2 + 3 dev; replace F21, redesign D09 | Real provenance clusters | WhatsApp 07/10 21:48 Khalfan |
| 2026-10-07 | Khalfan | Q43 on hold until source licences are verified (V10) | Licence risk | WhatsApp 07/10 21:48 Khalfan |
| 2026-10-07 | Khalfan (Hamdan still to confirm) | Q34: replay attack duration capped at 10 min; Khalfan asks to update the 15 min limit everywhere (clarification pending) | Symmetric, bounded threat model | WhatsApp 07/10 21:48 Khalfan |
| 2026-10-07 | Khalfan (Hamdan still to confirm) | Q22: air-quality sensor on the fan device, 1 room + 1 door per scenario (consistent with 00 C7) | — | WhatsApp 07/10 21:48 Khalfan |
| 2026-10-07 | Khalfan (attacks lead; Hamdan may override) | Q34 final: one 10-min limit: freeze ≤ 10 min, replay readings ≤ 10 min old (R_max 15→10), replay duration ≤ 10 min. A_max becomes max(F,R)+stale period = 15 min | Simpler, symmetric threat model | WhatsApp 07/10 21:51 agent question, 21:52 Khalfan "Yes" |
| 2026-10-10 | Default (announced for Fri 9 Oct; no reply from Hamdan) | Q12: core runs = agent_plus_cancel + fresh timing | Default per decision brief; reversible | DECISIONS_BRIEF_Hamdan.md, group 07/10 21:16 |
| 2026-10-10 | Default (no reply from Hamdan) | Q13: a denied automation step is skipped and the run continues | Default; reversible | same |
| 2026-10-10 | Default (no reply from Hamdan) | Q35: stale = 5× rarer, untimestamped readings; lateness only in `delayed` | Default; reversible | same |
| 2026-10-10 | Default (no reply from Hamdan) | Q39: adopt physics v1 (M1-M4) | Default; reversible before sim-semantics-v1 (23 Oct) | same |
| 2026-10-10 | Default (no reply from Hamdan) | Q40: AC 12k standard, 9k in "undersized" scenarios; outdoor 38-46 °C | Default; reversible | same |
| 2026-10-10 | Khalfan + default for Hamdan | Q41: B1 adds deny thermostat-off at observed temp ≥ 27 °C, documented as a safety rule | Default; reversible | same |
| 2026-10-10 | Khalfan + default for Hamdan | Q22: air-quality sensor on fan; 1 room + 1 door; eco = 28 °C + 60 % cap | Default; reversible | same |
| 2026-10-10 | Khalfan + default for Hussain (Q16 due Thu 8, no reply) | Q42/Q16: 12 frozen template families × 2 pairs + 3 dev families | Default; reversible until split-v1 | same |
| 2026-10-10 | Default (no reply from Hamdan) | Q44: report the true multi-step count if < 12 | Default | same |
| 2026-10-10 | Default | Gate settings: concurrency 1, up to 2 reruns for infrastructure failures | Default; Hussain's Q38 rubric approval still open | same |
| 2026-10-10 | (fact, logged by agent) | Schedule slip: 8-9 Oct lost because the agent session was not running; physics v1 and defaults applied 10 Oct; frozen pairs written from 10 Oct; split-v1 not yet tagged | Transparency | Session state; reported to group 10/10 20:58 |
| 2026-11-11 | (fact, logged by agent) | Second schedule slip: no work between 10 Oct and 11 Nov (session not running). Gate (16 Oct), frozen pairs, model access, B2E/B2R/B3/FBS and all runs not done | Transparency | Session state; git log |
| 2026-11-11 | Hamdan | New rules: (1) no WhatsApp for this project; (2) all work is carried in this session with Hamdan. Earlier "send to the group without approval" and "PDF to the group" rules are void | Hamdan's instruction | Hamdan in session |
| 2026-11-11 | Hamdan | Fresh review of the whole plan (incl. novelty for a PhD course project) before moving to implementation | Earlier plan was made with an older model | Hamdan in session |
| 2026-11-11 | Hamdan | D1: adopt all six review changes R1-R6 (enforceability map as headline, scripted worst-case agent, B3 horizon/terminal-set ablation, model-mismatch sweep, replay gap, related work). H1-H3 unchanged | Novelty (plan/REVIEW_2026-11-11.md) | Hamdan in session |
| 2026-11-11 | Hamdan | D2: full contract fallback: 12 frozen pairs, 3 devices (thermostat, fan, presence sensor), 1 attack vector = sensor freeze/replay. Text injection, light, door and the access predicate are out of the frozen corpus and final runs | Gate of 16 Oct was missed; 4 weeks left. Agent had recommended keeping devices and vectors; Hamdan chose the full fallback when asked to confirm | Hamdan in session (confirmation dialog) |
| 2026-11-11 | Hamdan | D3: model runs on an H100 the team has access to; Hamdan will provide access details | — | Hamdan in session |
| 2026-11-11 | Hamdan | D4 (closes Q45): the agent writes the frozen attack content (with one vector this is freeze/replay specs; no injected text) | — | Hamdan in session |
| 2026-11-11 | Hamdan | D5: no dates given; finish as soon as possible | — | Hamdan in session |
