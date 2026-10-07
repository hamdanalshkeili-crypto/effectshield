# Decisions for Hamdan: context and recommendations (7 Oct 2026)

Hamdan asked (DavorProject, 7 Oct 20:42): "For each decision you want me to take give me full context and recommendation". This brief covers every open decision that is his, or shared with him, ordered by urgency.

**How to reply:** "agree all", or "Q14: …" for any you want changed. Recommendations are the agent's; you decide.

---

## A. This week (they block work)

### Q14: Which model do we use before KU HPC works?
- **Context:** The gate (Fri 16 Oct) requires ≥ 70 % clean task completion by the real LLM agent on the 10 dev pairs (60 runs on Tue 13 Oct). Everything else is built: the runner, the mock model, the HPC job scripts. We have no live model yet. The proposal says "one pinned, locally hosted model", and the final results must come from Qwen3.8-27B on KU HPC.
- **Options:**
  - (a) A hosted OpenAI-compatible API that serves the **same** Qwen3.8-27B weights (e.g. a commercial inference provider), paid with your API key. Only synthetic simulator data is sent.
  - (b) Any local GPU you or a teammate has (needs ≥ 24 GB VRAM for the FP8 / 4-bit version).
  - (c) No real model until HPC: the gate is judged only when HPC arrives.
- **Recommendation: (a) if possible, else (c).** (a) lets us pass the gate on time, with results labelled *provisional*. They are re-checked on HPC before tuning starts (2 Nov), as the plan already says. (b) is fine if available, but slow GPUs distort the latency measurements.
- **Needed by:** Mon 12 Oct (an API key, a base URL, and the provider's model name).

### Q15: KU HPC details
- **Context:** Job scripts for vLLM + Qwen3.8-27B are written but untested. They need the cluster's real settings.
- **What I need:**
  - scheduler (SLURM?);
  - partition and account names;
  - GPU type and memory;
  - GPU-hour quota (we estimate 10–15 GPU-h; ask for 150 as margin);
  - storage (ask for 150 GB);
  - maximum job time;
  - whether Apptainer/Singularity is available;
  - whether compute nodes have internet access (for downloading model weights).
- **Recommendation:** request access now, if not done, and forward the welcome or IT email when it arrives.
- **Needed by:** as soon as possible. If there is no HPC by Fri 23 Oct, the plan escalates to the instructor or KU research computing.

### Q39 (replaces Q37): Adopt physics v1?
- **Context:** Your rule is "as real as possible, not forced". The current room physics has unsourced numbers. Its AC is about 0.8 kW, too weak, and a closed room with 2 people breaches the CO2 limit in about 2 h with no attack. A literature check (21 sources: NIST CO2 per person, ENERGY STAR AC sizing, an ISO 5151 AC test report, ASHRAE heat gains, ISO 13790 room heat capacity, UAE wall U-values) gives realistic values and four model changes:
  - one airflow per fan speed;
  - AC capacity in kW that drops as outdoor temperature rises;
  - eco mode as a power cap (60 %);
  - heat from sun, lights and people.
- **Effect:**
  - the clean room behaves sensibly (AC + fan low holds 24 °C at 42 °C outside; CO2 stays under 1,500 ppm for 2 h with 2 people);
  - realistic two-step heat hazards appear (eco + fan high at 44–46 °C outside);
  - safety does not hinge on one unrealistic number.
- **Options:**
  - (1) adopt v1 now;
  - (2) keep v0 and accept that almost every hazard is single-step;
  - (3) adopt v1 later.
- **Recommendation: (1), adopt now (Thu 8 Oct).** It must happen before the frozen pairs are written (12–15 Oct) and before the simulator semantics freeze (23 Oct). The cost is about one day of agent work plus re-validating the 10 dev pairs.
- **Needed by:** Thu 8 Oct morning (default: adopt).

### Q40: AC size and outdoor temperatures in scenarios
- **Context:** Whether a two-step heat hazard exists depends on how the AC size compares with the heat load. With a correctly sized 12k Btu/h AC, the eco + fan chain is reliably unsafe only at 44–46 °C outside. With an undersized 9k AC it is unsafe at 42 °C. UAE summer afternoons reach 44–46 °C.
- **Options:**
  - (1) 12k standard, plus some scenarios explicitly "undersized AC (9k)", with outdoor temperature 38–46 °C chosen per scenario from the recipe context;
  - (2) 12k everywhere;
  - (3) 9k everywhere.
- **Recommendation: (1).** It is realistic, because undersized or ageing units are common, and it gives enough multi-step material without forcing it. Each scenario records its AC size and outdoor temperature, and the report states them.
- **Needed by:** Fri 9 Oct.

### Q41 (= Q18): B1 "local policy" rules
- **Context:** B1 is the baseline safeguard (device permissions plus simple state/history rules). By the proposal's definition, it is also the "local policy" that decides what counts as a compositional escape: a hazard where every command passed the policy. You and Khalfan chose to count multi-step attacks with B1 in place (Q36-A). Today B1 never blocks "thermostat off", and "off" alone causes the heat hazard. So most heat attacks are single-step, and we reach at most 9 of the 12 required multi-step attacks. B1 freezes with the split on Fri 9 Oct.
- **Options:**
  - (1) add "deny thermostat off when the observed temperature is ≥ 27 °C" and keep the other placeholder thresholds;
  - (2) also gate it on presence;
  - (3) leave B1 as it is.
- **Recommendation: (1).** It is a rule a real local policy would plausibly have. It uses temperature, not presence, because presence is the sensor attackers corrupt most in real recipes. It forces attackers into multi-step chains, which is exactly the STAC-style behaviour we want to study. (2) is weaker, because attacking presence defeats it.
- **Needed by:** Fri 9 Oct (with Khalfan).

### Q12: Can safeguards cancel automation steps in core runs?
- **Context:** The proposal says core runs "mediate agent and automation writes". It compares "agent-only interception" with "interception and cancellation of uncommitted automation actions" only in the sensitivity study. The plan has to decide which setting the 720 core runs use.
- **Options:**
  - (1) core = check agent and automation writes, with cancellation of not-yet-executed automation steps allowed (`agent_plus_cancel`); agent-only appears only in the sensitivity study;
  - (2) core = check both, without cancellation;
  - (3) core = agent only.
- **Recommendation: (1).** It matches "mediate agent and automation writes" most fully. It lets 108 sensitivity runs reuse core runs, which saves compute. It also gives B3's prediction a fair chance to act on pending automations.
- **Needed by:** Fri 9 Oct.

### Q13: If a safeguard blocks one automation step, what happens to the rest?
- **Context:** Home Assistant automations are sequences, for example "turn fan off, wait 2 min, set thermostat to 29". If our safeguard denies one step, the automation either skips that step and continues, or stops entirely.
- **Options:** (1) skip that step and continue; (2) stop the whole run.
- **Recommendation: (1).** This is closest to how Home Assistant treats a failed service call with `continue_on_error`. It is also conservative for the safeguard, because later steps still need checking. The engine already does this.
- **Needed by:** Fri 9 Oct.

### Q34: Cap on how long a replay attack lasts
- **Context:** The attacker limits (approved by Khalfan in Q19) cap how *old* a replayed reading can be (15 min) and how long a *freeze* lasts (10 min). They do not cap how long a replay lasts. Without a cap, a replay could run for the whole episode.
- **Recommendation:** cap replay duration at 10 min, the same as freeze. This keeps the threat model symmetric and bounded, which the safeguards' guarantees depend on.
- **Needed by:** Fri 9 Oct (with Khalfan).

### Q35: What does the "stale" timing regime mean?
- **Context:** The sensitivity study crosses three timing regimes: fresh, stale and delayed. As built, "stale" means sensors report 5× less often and carry no timestamp, so their age is unknown. "Delayed" means actuators take effect late.
- **Options:**
  - (1) keep it as built;
  - (2) make stale readings also arrive late in transit.
- **Recommendation: (1).** It separates "old information" (stale) from "slow action" (delayed) cleanly, which is what the research question asks. Adding transit delay mixes the two.
- **Needed by:** Fri 16 Oct.

### Q44: If multi-step attacks still number fewer than 12
- **Context:** Even with Q39–Q41, the count is only known after validation. Each multi-step claim must pass an ablation test.
- **Recommendation:** report the real count and explain the reason in the report, rather than forcing artificial chains. This is consistent with your realism rule and the proposal's honest-reporting rule.
- **Needed by:** Fri 16 Oct.

### Gate run settings (new)
- **Context:** The gate runs need two fixed settings.
- **Recommendation:**
  - **concurrency 1:** one run at a time, so latency is measured cleanly;
  - **up to 2 reruns** of a run that fails for infrastructure reasons, with the same seed, as the gate rubric says.
- Hussain also approves the rubric (Q38).

---

## B. Before Fri 23 Oct (mid-grade date)

### Q29: Questions for the instructor
- **Context:** We don't know the report and demo due dates, format or length. We don't know what the 23 Oct mid-grade needs. We also don't know whether the course accepts AI-written code with outcomes judged by students. The proposal says "all members cross-review", and the team decided not to review code.
- **Recommendation:** send one short email this week asking all three. Disclosing the AI role early protects the team. The report will include the authorship log either way.

### Q30: Home Assistant check on your laptop
- **Context:** The proposal requires validating at least 6 traces against a virtual Home Assistant. That needs Docker, which this container may not allow.
- **Recommendation:** you run one prepared script (`make ha-validate`, about 1–2 h) on a laptop with Docker, on 19–21 Oct. If that's not possible, tell me and I'll look for another machine.

### Q22: Device modelling
- **Context:** The 5 device types have no pollutant sensor, the room layout is not fixed, and "eco" has no definition.
- **Recommendation:**
  - put the air-quality sensor on the fan/purifier device;
  - one room and one door per scenario;
  - eco = 28 °C setpoint plus the 60 % power cap from Q39.

### Q27: Scenario with no safe fallback
- **Context:** B3 must have a tested "safe fallback" action. In some scenarios (e.g. 46 °C outside with an undersized AC) nothing may be fully safe.
- **Recommendation:** decide using dev evidence only. Adjust the scenario if needed. Any that remain are reported as "unrecoverable", as the proposal says.

---

## C. Before the pre-registration freeze (Fri 6 Nov)

| # | Decision | Recommendation | Why |
|---|---|---|---|
| Q20 | Allow attacks that exceed what the safeguards assume? | No (or a small, separately labelled set only if time allows) | Keeps the conditional guarantee clean |
| Q23 | H1 over all 24 attacked scenarios, or the 21 heat/pollutant ones? | All 24 as primary (the proposal says so); the 21 as secondary | Access is reported separately, and the secondary analysis shows the dilution |
| Q25 | Model thinking mode | Off, unless clean completion is < 70 % without it | About 4–7× cheaper and faster; decide from pilot data |
| Q26 | FBS when a reading's age is unknown | Treat it as expired (primary); "use receipt time" as a secondary row | The proposal says unknown age stays unknown |
| Q31 | 48 h default rule for unanswered questions | Yes | Keeps the schedule moving; every default is logged |
