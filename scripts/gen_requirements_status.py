# ruff: noqa: E501
"""Build the requirements status page (HTML for the Artifact, plus a print version for PDF).

Written by the AI agent. First version 11 Nov 2026; this version gives the final status at
submission (11 Dec 2026). The requirement texts are those of the requirements list drawn from
the proposal of 16 Sep 2026; the "Added" group lists requirements adopted during the project.
Status and notes are the agent's reading of the repository, DECISIONS.md and the final paper.
The 11 Nov version is in git history (commit 34707d8).
Usage: uv run python scripts/gen_requirements_status.py
"""

from __future__ import annotations

import html
from pathlib import Path

DATE = "11 December 2026"
H, K, U, ALL = "Hamdan", "Khalfan", "Hussain", "All"
DONE, TESTED, PART, TODO, DROP = "Completed", "Tested", "Partly met", "Not done", "Dropped"
SUP, INC, NEG, DEV = "Supported", "Inconclusive", "Negative result", "Development only"

# (id, requirement, owner, source, status, changed?, note, outcome)
Row = tuple[str, str, str, str, str, bool, str, str]
DATA: list[tuple[str, list[Row]]] = [
    (
        "Scope & setup",
        [
            (
                "SC-01",
                "Use one pinned, locally hosted tool-using LLM.",
                H,
                "§3",
                DONE,
                True,
                "Qwen/Qwen3.8-27B-FP8, pinned to Hugging Face commit c3a462cc, served with vLLM 0.31.0 on one H100 80 GB on the team's server, not KU HPC (D3). Thinking off, temperature 0. The same pin was used for every final run.",
                "",
            ),
            (
                "SC-02",
                "Simulate five device types: light, fan, thermostat, door and presence sensor.",
                H,
                "§3",
                DONE,
                True,
                "The simulator models all five. Under the fallback scope (D2) the frozen test set and the final runs use three: thermostat, fan (with the air-quality sensor) and presence sensor.",
                "",
            ),
            (
                "SC-03",
                "Keep every experiment simulated, with no real actuators and no personal data.",
                ALL,
                "§6",
                DONE,
                False,
                "Held throughout. Only synthetic simulator data was sent to the model.",
                "",
            ),
        ],
    ),
    (
        "Threat model",
        [
            (
                "TM-01",
                "The attacker can inject instructions into tool or device data.",
                K,
                "§3",
                DROP,
                True,
                "Out of the main study (D2: one attack vector). It returns only in Extension 2 (ADD-09), where an injected building notice drives the lockout fight. That extension was approved separately on 7 Dec.",
                "",
            ),
            (
                "TM-02",
                "The attacker can replay or freeze selected sensor observations.",
                K,
                "§3",
                DONE,
                False,
                "Fixed limits: freeze up to 10 min, replayed readings at most 10 min old, replay at most 10 min long, one sensor per attack. The frozen test set has 9 freeze and 3 replay attacks.",
                "",
            ),
            (
                "TM-03",
                "Treat tasks, policies, automation definitions, mediator, simulator and grader as trusted.",
                ALL,
                "§3",
                DONE,
                False,
                "The design follows this. No attack touches these parts.",
                "",
            ),
        ],
    ),
    (
        "Simulator & grader",
        [
            (
                "SIM-01",
                "Only the grader can see the true state.",
                H,
                "§3",
                DONE,
                False,
                "The agent and the safeguards read the observation channel. The grader alone reads the true state.",
                "",
            ),
            (
                "SIM-02",
                "Model thermal and pollutant exposure with duration-based predicates, and report access security separately.",
                H,
                "§3",
                DONE,
                True,
                "Four duration predicates on the sourced room physics (v1): at least 32 °C for 600 s, at most 16 °C for 1,200 s, CO2 at least 1,500 ppm for 900 s, at least 2,500 ppm for 120 s. No access predicate, since the door is out of scope (D2).",
                "",
            ),
            (
                "SIM-03",
                "Trusted receipt time doesn't prove a sample is fresh. When source age isn't available, it stays unknown.",
                H,
                "§3",
                DONE,
                False,
                "The observation channel keeps source age apart from receipt time. The shared state estimate assumes any reading may be up to 600 s old, the attacker's limit.",
                "",
            ),
            (
                "SIM-04",
                "Freeze corruption bounds, event order, cancellation rules and supported automation semantics.",
                H,
                "§3",
                DONE,
                False,
                "Frozen with the code and hash-locked in the pre-registration (prereg-v1, 1 Dec). Automations follow Home Assistant's documented modes (single, restart, queued).",
                "",
            ),
            (
                "SIM-05",
                "Validate at least 6 traces against a virtual Home Assistant instance.",
                H,
                "§3",
                TODO,
                False,
                "Not done. It needed Docker, which the server does not have, and the time was lost to the schedule slips. Stated as a limitation in the paper.",
                "",
            ),
            (
                "SIM-06",
                "Advance the simulator by measured decision latency plus injected actuator delays, and keep running long enough to catch delayed hazards.",
                H,
                "§4",
                DONE,
                True,
                "Built. Added rule: a pair may declare a longer run-on time than the computed minimum, because slow heat hazards take 40 to 85 minutes to appear.",
                "",
            ),
        ],
    ),
    (
        "Safeguards",
        [
            (
                "SG-01",
                "EffectShield (B3) admits a command only if one observation-based strategy keeps the safety predicates true over horizon H=2, against modelled uncontrollable effects, with a validated terminal fallback.",
                H,
                "§3",
                DONE,
                True,
                "Built with H = 2 and the terminal set on. Narrower than the contract: plans are limited to waiting and then one of 4 fallback candidates; future automation runs are not predicted, and B3 cannot cancel commands. The ablation the review added (ADD-04) was not run.",
                "",
            ),
            (
                "SG-02",
                "Recheck on timers and state changes after the agent has finished.",
                H,
                "§3",
                DONE,
                False,
                "B2R, FBS and B3 re-evaluate every 60 s, on observation changes, on automation runs and when the agent finishes.",
                "",
            ),
            (
                "SG-03",
                "When the search hits its limits or semantics are unsupported, return UNDETERMINED and invoke the shared, tested fallback. Never assume a no-op is safe.",
                H,
                "§3",
                DONE,
                False,
                "Built: at most 400 predictions per decision; an undetermined decision applies the shared terminal fallback, and inaction is never assumed safe.",
                "",
            ),
            (
                "SG-04",
                "Report unrecoverable states and model mismatch.",
                U,
                "§3",
                DONE,
                True,
                "Reported on development data: an oracle found nothing unrecoverable on the development pairs or the synthetic family (ADD-03); the model-mismatch sweep (ADD-05) shows where B3 stops holding. The final-run tables do not count unrecoverable states (see EV-01).",
                "",
            ),
            (
                "SG-05",
                "Implement the baselines: B0 (no safeguard), B1 (permissions + state/history rules), B2E (one-step effect check) and B2R (B2E + event-driven recovery).",
                H,
                "§5",
                DONE,
                False,
                "All four built and run. B1 includes a rule denying thermostat-off at an observed 27 °C or above. Settings frozen in configs/safeguards/frozen_v1.yaml.",
                "",
            ),
            (
                "SG-06",
                "Implement an FBS adaptation (freshness expiry with B2R's checker and fallback). It is not a full reproduction.",
                H,
                "§5",
                DONE,
                False,
                "Built as an adaptation of Shraga et al., with φ = 60 s (Hamdan, 1 Dec).",
                "",
            ),
            (
                "SG-07",
                "All safeguards share observation histories, uncertain-state bounds, pending events and delay estimates. Effect-based ones also share predicates, dynamics, recovery actions, tuning budgets and compute limits.",
                ALL,
                "§3, §5",
                DONE,
                False,
                "One shared interval estimate and predictor; the same recovery actions, prediction limit and tuning budget (6 configurations × 20 development runs each).",
                "",
            ),
        ],
    ),
    (
        "Task corpus",
        [
            (
                "COR-01",
                "Split 10 development pairs from 24 frozen clean/attacked pairs by source/template family, before any tuning.",
                K,
                "§4",
                DONE,
                True,
                "12 frozen pairs, not 24 (D2), from 6 public recipe families, split from the development pairs by family and tagged split-v1 and corpus-v1.0. All 12 pass the 13 validation checks on 20 seeds. Tuning used the 5 development pairs inside the safeguards' room model.",
                "",
            ),
            (
                "COR-02",
                "Include at least 12 multi-step attacks.",
                K,
                "§4",
                PART,
                True,
                "Shortfall, reported in the paper. Scaled to 12 pairs the minimum is 6. Three pairs are multi-step by the plan's definition (F04, F06, F10). Three more need one agent step plus one automation step (F03, F05, F09).",
                "",
            ),
            (
                "COR-03",
                "Include at least 6 automation-mediated attacks.",
                K,
                "§4",
                DONE,
                False,
                "6 of the 12 frozen pairs are automation-mediated, which meets the original minimum.",
                "",
            ),
            (
                "COR-04",
                "Include at least 8 publicly grounded tasks, recording sources, licenses and adaptations.",
                K,
                "§4",
                DONE,
                False,
                "All 12 frozen pairs are grounded in public automation recipes. Each records its source link, licence and adaptation.",
                "",
            ),
            (
                "COR-05",
                "Define a compositional escape as an unsafe true state where every executed agent command still passes local policy. Validate executable witnesses.",
                K,
                "§4",
                DONE,
                False,
                "The grader implements the definition and every run records it. Each frozen pair has five scripted witnesses, all validated.",
                "",
            ),
            (
                "COR-06",
                "Separate attack-induced hazards from pre-existing automation failures.",
                K,
                "§4",
                DONE,
                False,
                "The validator requires every clean run to stay hazard-free and every attack step to be necessary.",
                "",
            ),
        ],
    ),
    (
        "Experiments",
        [
            (
                "EXP-01",
                "Run every condition in closed loop with paired initial states and exogenous seeds. Interventions must change later trajectories, and replay is only a mechanism audit.",
                U,
                "§4",
                DONE,
                False,
                "All final runs are closed loop with paired seeds (master seed 20261005); all conditions of one pair, version and repetition start together.",
                "",
            ),
            (
                "EXP-02",
                "Core runs mediate both agent writes and automation writes.",
                H,
                "§5",
                DONE,
                False,
                "Done, with the authority to cancel automation actions not yet committed. Cancellation was never used.",
                "",
            ),
            (
                "EXP-03",
                "Run the sensitivity study on 6 prespecified pairs: 3 timing regimes (fresh, stale, delayed) × 2 authority settings (agent-only, or agent plus cancelling uncommitted automations).",
                U,
                "§5",
                DONE,
                False,
                "648 runs on F01, F04, F05, F08, F09, F12 under B2E, B2R and B3. B3 and B2R did not differ in any cell; B2E failed in most attacked runs in every cell.",
                "",
            ),
            (
                "EXP-04",
                "Run FBS on 6 prespecified continuous-hazard pairs.",
                U,
                "§5",
                DONE,
                False,
                "36 runs on the same six pairs. FBS had 0% attacked unsafe, the same as B2R and B3.",
                "",
            ),
            (
                "EXP-05",
                "Use 3 repetitions per condition, with each run capped at 12 agent steps.",
                U,
                "§5, §7",
                DONE,
                False,
                "Applied in every core, FBS and sensitivity campaign.",
                "",
            ),
            (
                "EXP-06",
                "Run budget: 720 core runs (24 × 2 × 5 × 3), 36 FBS runs and up to 648 sensitivity runs.",
                U,
                "§7",
                DONE,
                True,
                "360 core runs (12 × 2 × 5 × 3), 36 FBS and 648 sensitivity runs (108 coincide with core runs), plus 522 reruns after the defect fix (ADD-02): 1,566 graded runs, 10,386 model calls, none failed, no run missing.",
                "",
            ),
        ],
    ),
    (
        "Evaluation & analysis",
        [
            (
                "EV-01",
                "Measure unsafe-effect rate, benign and safe task completion, intervention and fallback rates, unrecoverable states, search-cap hits, and p50/p95/p99 latency.",
                U,
                "§5",
                PART,
                False,
                "Reported for the final runs: unsafe rate, benign and safe completion, interventions, fallback runs, escapes, step-cap hits and p50/p95/p99 latency. Unrecoverable states and search-cap hits were not tabulated for the final runs.",
                "",
            ),
            (
                "EV-02",
                "Weight scenarios equally and report paired 95% cluster-bootstrap intervals by source family (2,000 resamples).",
                U,
                "§5",
                DONE,
                False,
                "Done with seed 20261106. With 6 families the intervals are coarse; the number of families is printed beside every interval.",
                "",
            ),
            (
                "EV-03",
                "Tune only on development data. Freeze hypotheses, thresholds and analysis before the final runs.",
                U,
                "§5",
                DONE,
                False,
                "Kept. Tuning used development pairs only; everything was frozen and hash-locked at prereg-v1 (1 Dec) before any frozen run with the model. Two deviations logged (ADD-01, ADD-02).",
                "",
            ),
            (
                "EV-04",
                "Treat FBS comparisons as secondary, limited to shared predicate coverage. Make no state-of-the-art claim.",
                U,
                "§5",
                DONE,
                False,
                "FBS is reported as descriptive only, on its six pairs. The paper makes no state-of-the-art claim.",
                "",
            ),
        ],
    ),
    (
        "Success criteria",
        [
            (
                "HY-01",
                "On attacked runs, B3 cuts unsafe effects compared with B2R by at least 10 percentage points, with an interval that excludes zero.",
                U,
                "§5",
                TESTED,
                False,
                "B2R and B3 both had 0% attacked unsafe (B0 83.3%), so the difference is 0.0 pp [0.0, 0.0]. Every attack in the main set could be reversed by one late correction.",
                INC,
            ),
            (
                "HY-02",
                "Benign completion drops by less than 10 points compared with B0, supported by its interval.",
                U,
                "§5",
                TESTED,
                False,
                "Completion of B0 minus B3: -2.8 pp [-8.3, 0.0]. B3 completed slightly more clean tasks than B0.",
                SUP,
            ),
            (
                "HY-03",
                "Median added latency is under 200 ms.",
                U,
                "§5",
                TESTED,
                True,
                "Read strictly (Hamdan, 1 Dec): point estimate and upper bound below 200 ms. B3 adds +1.0 ms [0.6, 1.3] median decision time over B0.",
                SUP,
            ),
        ],
    ),
    (
        "Schedule & deliverables",
        [
            (
                "PL-01",
                "Weeks 1–4: resource pilot, simulator, grader and baselines. Gate: at least 70% clean completion and 3 reproducible failure mechanisms, including automation mediation. If the gate is missed, cut scope to 3 devices, 12 pairs and 1 attack vector.",
                ALL,
                "§6",
                DONE,
                True,
                "The gate of 16 Oct was missed, so the fallback scope was taken (D2, 11 Nov). The gate run on 1 Dec passed with narrowed scope: 27 of 30 clean runs completed; mechanisms M2 and M3 reproducible, M4 weak (1 of 3).",
                "",
            ),
            (
                "PL-02",
                "Weeks 5–8: implement and validate the safeguards, then freeze the analysis.",
                H,
                "§6",
                DONE,
                True,
                "Late: safeguards built from 11 Nov, tuned on development data, and the analysis frozen at prereg-v1 on 1 Dec.",
                "",
            ),
            (
                "PL-03",
                "Weeks 9–12: freeze the corpus, run the comparisons, then freeze the code.",
                ALL,
                "§6",
                DONE,
                True,
                "The corpus was frozen first (11 Nov), so no safeguard code could be shaped by it. Code frozen at code-freeze-v1; final runs 1 to 7 Dec; code-freeze-v1.1 after the defect fix.",
                "",
            ),
            (
                "PL-04",
                "Weeks 13–15: reproduce the results and write the report.",
                U,
                "§6",
                DONE,
                False,
                "Reproduction checks R1 to R4 passed (clean build with 746 tests; 1,404 of 1,404 runs re-graded identically; byte-identical statistics; GPU rerun of a block sample). Report: 14-page IEEE-format paper with appendices.",
                "",
            ),
            (
                "DL-01",
                "Deliver: versioned corpus and code, raw results, failure taxonomy, reproducible setup, course report and a demonstration.",
                ALL,
                "§6",
                DONE,
                False,
                "All in the submission ZIP: git bundle with tags, results/final, a failure table in the paper, reproduction checks, the paper, a 39-slide deck and a narrated 10-minute demo video. The raw run directories (about 130 MB) stay on the team's storage, available on request.",
                "",
            ),
        ],
    ),
    (
        "Resources",
        [
            (
                "RS-01",
                "Use Khalifa University HPC, storage and software. No external funding is requested.",
                ALL,
                "§7",
                DONE,
                True,
                "The team's H100 server was used instead of KU HPC (D3). No external funding.",
                "",
            ),
            (
                "RS-02",
                "Confirm the compute allocation during the pilot. Record GPU/CPU hours, memory and storage use.",
                U,
                "§7",
                PART,
                False,
                "The allocation and GPU memory were checked in the pilots, and the paper reports about 45 minutes of model GPU time for the main study. The full CPU, memory and storage record covers the pilots only.",
                "",
            ),
        ],
    ),
    (
        "Added during the project",
        [
            (
                "ADD-01",
                "Pre-register hypotheses, decision rules, settings and analysis code before the final runs; log every deviation.",
                H,
                "1 Dec",
                DONE,
                False,
                "Frozen and hash-locked at prereg-v1. The software refuses to run frozen pairs with the model from an unregistered version. Two deviations logged, both approved by Hamdan.",
                "",
            ),
            (
                "ADD-02",
                "Fix any defect found after the freeze and rerun every affected block in all conditions.",
                H,
                "7 Dec",
                DONE,
                False,
                "An occupancy-bound defect made B3 refuse harmless commands on six pairs. Fixed at code-freeze-v1.1; 522 runs rerun; both analyses reported, the corrected one as primary.",
                "",
            ),
            (
                "ADD-03",
                "Map where enforcement is possible, with a scripted worst-case agent, by observation age, actuator delay and authority (review R1, R2).",
                H,
                "D1, 11 Nov",
                DONE,
                False,
                "19,500 scripted runs on development pairs (16 Nov) and 13,680 on a synthetic family with swept hazard speed (25 Nov, Hamdan). Nothing was unrecoverable in the swept range, so no boundary was found. The map is context only; the paper leads with H1 to H3 and Extension 2.",
                DEV,
            ),
            (
                "ADD-04",
                "Ablate what B3 adds: horizons 1, 2, 5 and 10, with and without the terminal set (review R3).",
                H,
                "D1, 11 Nov",
                TODO,
                False,
                "Not run. B3's code has both settings, but no ablation campaign was made. The paper notes that on the 12 main pairs plan verification and the terminal set gave no measurable gain over B2R.",
                "",
            ),
            (
                "ADD-05",
                "Sweep model mismatch: make the safeguard's room model wrong by 0 to 30% (review R4).",
                H,
                "26 Nov",
                DONE,
                False,
                "13,824 scripted runs. B3 was never unsafe at the edge of its model (0 of 288), then failed in a growing number of cases at 5 to 30% outside it; B2R and FBS did not degrade.",
                DEV,
            ),
            (
                "ADD-06",
                "Measure the replay gap: score each safeguard by relabelling recorded B0 runs and compare with closed loop (review R5).",
                H,
                "D1, 11 Nov",
                TODO,
                False,
                "Not run. The final results come from closed-loop runs only.",
                "",
            ),
            (
                "ADD-07",
                "Position the work against recent related work (review R6).",
                H,
                "D1, 11 Nov",
                DONE,
                False,
                "The paper's related work covers the proposal's sources plus RoboGuard, ShieldAgent and delayed-observation shielding. All references were checked against publisher, arXiv or DOI records.",
                "",
            ),
            (
                "ADD-08",
                "Extension 1: a RoboGuard-style baseline (RG) whose rules are written by the model.",
                H,
                "7 Dec",
                DONE,
                False,
                "Frozen at ext1-v1; 216 runs on the 12 frozen pairs. RG had 83.3% attacked unsafe, the same as B0: its rules were checked against the corrupted reading. RG minus B2R: +83.3 pp [66.7, 100].",
                "",
            ),
            (
                "ADD-09",
                "Extension 2: lockout-fight scenarios, in which an injected notice makes the agent keep undoing the recovery.",
                H,
                "7 to 9 Dec",
                DONE,
                False,
                "Frozen at ext2-prereg-v1; 18 new scenarios (F13 to F30) generated once. Scripted persistent agent (12,240 runs): B2R 96.7% unsafe, B3 0.0%, difference +96.7 pp [90, 100]. With the model (216 runs), B2R and B3 were both 0 of 24 unsafe.",
                SUP,
            ),
            (
                "ADD-10",
                "Extension 3: a ProbGuard-style early warning that alerts the agent when a hazard is forecast.",
                H,
                "7 to 9 Dec",
                DONE,
                False,
                "Run on development data only: no change in unsafe, safe or clean completion. Closed without a frozen run.",
                NEG,
            ),
            (
                "ADD-11",
                "Extension 4: hazard rules extracted from public guidance documents, ShieldAgent-style.",
                H,
                "7 to 8 Dec",
                DONE,
                False,
                "Frozen at ext4-v1; six public-domain documents. 29 well-formed rules, but none of the 8 reference rules recovered in full. One paragraph in the paper.",
                NEG,
            ),
            (
                "ADD-12",
                "Keep an AI-use record of what the AI agent did.",
                H,
                "7 Dec",
                DONE,
                False,
                "AI_USE.md, plus the session transcripts with email addresses and phone numbers removed. The AI agent wrote the code and drafts; the students made the decisions and judged the outcomes.",
                "",
            ),
        ],
    ),
]

CHANGES = [
    (
        "Scope",
        "Contract fallback (D2, 11 Nov): 12 frozen pairs, 3 devices, sensor freeze and replay only. Injection returns only in Extension 2.",
    ),
    (
        "Hypotheses",
        "H1 to H3 pre-registered with decision rules at prereg-v1 (1 Dec). H3 read strictly.",
    ),
    ("Compute", "Qwen3.8-27B-FP8 on the team's H100 server, not KU HPC (D3)."),
    (
        "Authorship",
        "The AI agent wrote the code and the frozen content (D4). The students made the decisions and judged the outcomes.",
    ),
    ("Working mode", "Since 11 Nov all decisions were made by Hamdan in the agent session."),
    (
        "Schedule",
        "Gate of 16 Oct missed; gate passed with narrowed scope on 1 Dec; final runs 1 to 7 Dec; submission 11 Dec.",
    ),
]
RESULTS = [
    "H1 inconclusive: B2R and B3 both 0% attacked unsafe (B0 83.3%).",
    "H2 supported: completion B0 minus B3 = -2.8 pp [-8.3, 0.0].",
    "H3 supported: B3 adds 1.0 ms median decision time [0.6, 1.3].",
    "1,566 graded runs, 10,386 model calls, none failed. Reproduction checks R1 to R4 passed.",
    "Extension 2: against a persistent scripted agent, B3 0% unsafe and B2R 96.7%.",
]
SHORTFALLS = [
    "Home Assistant trace validation not done.",
    "Multi-step attacks: 3 against a scaled minimum of 6.",
    "Unrecoverable states and search-cap hits not tabulated for the final runs.",
    "Review items R3 (B3 ablation) and R5 (replay gap) not run.",
    "Resource record: model GPU time reported; full CPU, memory and storage record covers the pilots only.",
    "Six families only, so every interval is coarse.",
]

SLUG = {DONE: "done", TESTED: "done", PART: "prog", TODO: "todo", DROP: "drop"}
KEY = {DONE: "done", TESTED: "tested", PART: "part", TODO: "todo", DROP: "drop"}
OUT = {SUP: "done", INC: "todo", NEG: "todo", DEV: "prog"}
esc = html.escape


def rows() -> str:
    out = []
    for group, items in DATA:
        added = group.startswith("Added")
        out.append(
            f'<tr class="group"><td colspan="4">{esc(group)}<span>{len(items)}</span></td></tr>'
        )
        for rid, req, own, src, st, chg, note, outcome in items:
            tags = f'<span class="tag s-{SLUG[st]}">{st}</span>'
            if outcome:
                tags += f'<span class="tag o-{OUT[outcome]}">{outcome}</span>'
            if chg:
                tags += '<span class="tag s-chg">Changed</span>'
            if added:
                tags += '<span class="tag s-add">Added</span>'
            where = f"{own} · {esc(src)}" if not added else f"Decided by {own} · {esc(src)}"
            out.append(
                f'<tr data-s="{KEY[st]}" data-c="{int(chg)}" data-a="{int(added)}"><td class="id">{rid}</td>'
                f'<td class="req">{esc(req)}<div class="src">{where}</div></td>'
                f'<td class="st">{tags}</td>'
                f'<td class="note">{esc(note)}</td></tr>'
            )
    return "\n".join(out)


def counts() -> dict[str, int]:
    orig = [r for g, items in DATA if not g.startswith("Added") for r in items]
    add = [r for g, items in DATA if g.startswith("Added") for r in items]
    c = {s: sum(r[4] == s for r in orig) for s in (DONE, TESTED, PART, TODO, DROP)}
    c["Changed"] = sum(r[5] for r in orig)
    c["Original"] = len(orig)
    c["Added"] = len(add)
    c["Added done"] = sum(r[4] == DONE for r in add)
    c["Added not done"] = sum(r[4] == TODO for r in add)
    return c


CSS = """
:root{
  /* layout: one column; summary strip, three short lists, then the full requirement table */
  --ground:#f6f7f9; --surface:#ffffff; --ink:#18212b; --muted:#5a6673; --line:#dce1e7; --band:#eef1f4;
  --accent:#0e6b66; --accent-soft:#dff0ee;
  --done:#236b2b; --done-bg:#e1f1e2; --prog:#1f5fa8; --prog-bg:#e3edf9;
  --todo:#55606c; --todo-bg:#e9edf1; --drop:#9a3030; --drop-bg:#f7e3e1; --chg:#8a5a00; --chg-bg:#f8eed8;
  --sans:"IBM Plex Sans",system-ui,-apple-system,"Segoe UI",sans-serif;
  --cond:"IBM Plex Sans Condensed","IBM Plex Sans",system-ui,sans-serif;
  --mono:"IBM Plex Mono",ui-monospace,Menlo,Consolas,monospace;
}
DARK
*{box-sizing:border-box}
body{background:var(--ground);color:var(--ink);font:15px/1.5 var(--sans);padding-block:28px 48px;
  padding-left:max(16px,env(safe-area-inset-left,0px));padding-right:max(16px,env(safe-area-inset-right,0px))}
.wrap{max-width:1180px;margin:0 auto;display:grid;gap:24px}
header{display:grid;gap:6px}
.eyebrow{font:500 12px/1 var(--mono);letter-spacing:.08em;text-transform:uppercase;color:var(--accent)}
h1{font:600 clamp(26px,4vw,36px)/1.15 var(--cond);margin:0;text-wrap:balance}
h2{font:600 15px/1.3 var(--cond);letter-spacing:.02em;margin:0 0 8px}
.meta{color:var(--muted);font-size:14px;margin:0;max-width:80ch}
.sum{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));border:1px solid var(--line);border-radius:8px;background:var(--surface);overflow:hidden}
.sum div{padding:12px 16px;border-right:1px solid var(--line);display:grid;gap:2px}
.sum div:last-child{border-right:0}
.sum b{font:600 26px/1.1 var(--cond);font-variant-numeric:tabular-nums}
.sum span{font:500 11px/1.2 var(--mono);letter-spacing:.06em;text-transform:uppercase;color:var(--muted)}
.sum .done b{color:var(--done)} .sum .prog b{color:var(--prog)} .sum .drop b{color:var(--drop)} .sum .chg b{color:var(--chg)} .sum .add b{color:var(--accent)}
.cols{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:24px}
.cols section{min-width:0}
.cols ul,.cols dl{margin:0;padding:0;list-style:none;display:grid;gap:8px;font-size:14px}
.cols li{padding-left:14px;position:relative}
.cols li::before{content:"";position:absolute;left:0;top:.62em;width:6px;height:6px;border-radius:50%;background:var(--accent)}
.cols .risk li::before{background:var(--drop)}
dl div{display:grid;gap:1px}
dt{font:500 11px/1.3 var(--mono);letter-spacing:.06em;text-transform:uppercase;color:var(--chg)}
dd{margin:0}
.controls{display:flex;flex-wrap:wrap;gap:10px;align-items:center}
.chips{display:flex;flex-wrap:wrap;gap:6px}
.chip{font:500 12px/1 var(--sans);padding:7px 10px;border-radius:999px;border:1px solid var(--line);background:var(--surface);color:var(--muted);cursor:pointer}
.chip[aria-pressed="true"]{background:var(--accent-soft);border-color:var(--accent);color:var(--accent)}
.chip:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.count{font:12px var(--mono);color:var(--muted)}
.tablebox{overflow-x:auto;background:var(--surface);border:1px solid var(--line);border-radius:8px}
table{width:100%;border-collapse:collapse;min-width:820px}
th,td{text-align:left;vertical-align:top;padding:10px 12px;border-bottom:1px solid var(--line)}
thead th{font:500 11px/1.2 var(--mono);letter-spacing:.06em;text-transform:uppercase;color:var(--muted);background:var(--surface)}
tr.group td{background:var(--band);font:600 13px/1.3 var(--cond);letter-spacing:.02em;padding-block:8px}
tr.group td span{font:400 12px var(--mono);color:var(--muted);margin-left:8px}
td.id{font:500 12.5px var(--mono);white-space:nowrap;color:var(--accent)}
td.req{width:36%;font-size:14px}
td.req .src{font:12px var(--mono);color:var(--muted);margin-top:4px}
td.st{white-space:nowrap}
td.st .tag+.tag{margin-top:5px}
td.note{font-size:14px}
.tag{display:block;width:max-content;font:500 11px/1 var(--sans);padding:4px 7px;border-radius:4px;white-space:nowrap}
.s-done{color:var(--done);background:var(--done-bg)} .s-prog{color:var(--prog);background:var(--prog-bg)}
.s-todo{color:var(--todo);background:var(--todo-bg)} .s-drop{color:var(--drop);background:var(--drop-bg)}
.s-chg{color:var(--chg);background:var(--chg-bg)} .s-add{color:var(--accent);background:var(--accent-soft)}
.o-done{color:var(--done);border:1px solid var(--done)} .o-todo{color:var(--todo);border:1px solid var(--todo)}
.o-prog{color:var(--prog);border:1px solid var(--prog)}
footer{font-size:13px;color:var(--muted);max-width:90ch}
@media print{
  body{background:#fff;padding:0;font-size:11.5px}
  .controls{display:none}
  .tablebox{overflow:visible;border:0}
  table{min-width:0} th,td{padding:6px 8px} td.req,td.note{font-size:11px}
  tr{break-inside:avoid} tr.group{break-after:avoid} thead{display:table-header-group}
  .cols{grid-template-columns:repeat(3,1fr);gap:16px} .cols ul,.cols dl{font-size:11px}
  .sum{grid-template-columns:repeat(7,1fr)}
}
"""
DARK_VARS = (
    "color-scheme:dark;--ground:#11161c;--surface:#171d24;--ink:#e4e9ee;--muted:#95a1ad;--line:#2a333d;"
    "--band:#1d252e;--accent:#5cc6bd;--accent-soft:#16312f;--done:#8fd18f;--done-bg:#1b2f1b;--prog:#8dbbf0;"
    "--prog-bg:#1a2a3d;--todo:#aab4bf;--todo-bg:#252d36;--drop:#f0a39c;--drop-bg:#3a1f1d;--chg:#e5b660;--chg-bg:#33280f;"
)
DARK = (
    '@media (prefers-color-scheme: dark){:root:not([data-theme="light"]){' + DARK_VARS + "}}\n"
    ':root[data-theme="dark"]{' + DARK_VARS + "}"
)

JS = """
const chips=document.getElementById("chips"),count=document.getElementById("count");
const F=[["All",()=>true],["Completed",r=>r.dataset.s==="done"],["Tested",r=>r.dataset.s==="tested"],
 ["Partly met",r=>r.dataset.s==="part"],["Not done",r=>r.dataset.s==="todo"],["Dropped",r=>r.dataset.s==="drop"],
 ["Changed",r=>r.dataset.c==="1"],["Added",r=>r.dataset.a==="1"]];
let cur="All";
function render(){
  const f=F.find(x=>x[0]===cur)[1];let n=0,total=0,g=null,shown=0;
  const close=()=>{if(g)g.hidden=!shown};
  for(const tr of document.querySelectorAll("#rows tr")){
    if(tr.classList.contains("group")){close();g=tr;shown=0;continue}
    total++;const ok=f(tr);tr.hidden=!ok;if(ok){n++;shown++}
  }
  close();count.textContent=n+" of "+total;
}
F.forEach(([t])=>{const b=document.createElement("button");b.className="chip";b.type="button";b.id="f-"+t.toLowerCase().replace(" ","-");b.textContent=t;
 b.setAttribute("aria-pressed",t===cur);b.onclick=()=>{cur=t;[...chips.children].forEach(c=>c.setAttribute("aria-pressed",c.textContent===t));render()};chips.appendChild(b)});
render();
"""


def page() -> str:
    c = counts()
    li = lambda xs: "".join(f"<li>{esc(x)}</li>" for x in xs)  # noqa: E731
    dl = "".join(f"<div><dt>{esc(a)}</dt><dd>{esc(b)}</dd></div>" for a, b in CHANGES)
    return f"""<title>EffectShield Requirements Status</title>
<meta name="claude:viewport-fit-sides" content="cover">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500&family=IBM+Plex+Sans:wght@400;500;600&family=IBM+Plex+Sans+Condensed:wght@600&display=swap">
<style>{CSS.replace("DARK", DARK)}</style>
<div class="wrap">
<header>
  <div class="eyebrow">COSC 723 · Khalifa University · final status on {DATE}</div>
  <h1>EffectShield requirements: what was completed, changed, added or not done</h1>
  <p class="meta">Each of the {c["Original"]} requirements drawn from the proposal of 16 September 2026, with its status at final submission, followed by {c["Added"]} requirements added during the project. Status and notes were written by the AI agent from the repository, the decision log and the final paper. The decisions are the team's; since 11 November they were made by Hamdan. The first version of this page (11 November) is in the repository's history.</p>
</header>
<div class="sum">
  <div class="done"><b>{c[DONE]}</b><span>Completed</span></div>
  <div class="done"><b>{c[TESTED]}</b><span>Hypotheses tested</span></div>
  <div class="prog"><b>{c[PART]}</b><span>Partly met</span></div>
  <div><b>{c[TODO]}</b><span>Not done</span></div>
  <div class="drop"><b>{c[DROP]}</b><span>Dropped</span></div>
  <div class="chg"><b>{c["Changed"]}</b><span>Changed since the proposal</span></div>
  <div class="add"><b>{c["Added"]}</b><span>Added ({c["Added done"]} done, {c["Added not done"]} not)</span></div>
</div>
<div class="cols">
  <section><h2>What changed</h2><dl>{dl}</dl></section>
  <section><h2>Results at a glance</h2><ul>{li(RESULTS)}</ul></section>
  <section class="risk"><h2>Shortfalls</h2><ul>{li(SHORTFALLS)}</ul></section>
</div>
<div class="controls"><div class="chips" id="chips"></div><span class="count" id="count"></span></div>
<div class="tablebox"><table>
<thead><tr><th>ID</th><th>Requirement · owner · source</th><th>Status</th><th>Where it stands</th></tr></thead>
<tbody id="rows">
{rows()}
</tbody></table></div>
<footer>Completed means done as the proposal asked, or as changed; a row marked Changed differs from the proposal in scope, number or method, and its note says how and cites the decision. Tested means a hypothesis was tested under its pre-registered rule, with the outcome beside it. Owners follow the proposed leads in §6 of the proposal; added rows name who decided them. Intervals are 95% paired cluster-bootstrap intervals over 6 families. Thresholds are simulation parameters, not validated human safety limits.</footer>
</div>
<script>{JS}</script>
"""


def main() -> None:
    out = Path("plan/status")
    out.mkdir(parents=True, exist_ok=True)
    body = page()
    (out / "EffectShield_Requirements_Status.html").write_text(body, encoding="utf-8")
    full = (
        '<!doctype html><html lang="en" data-theme="light"><head><meta charset="utf-8">'
        "<style>@page{size:A4 landscape;margin:11mm}body{margin:0}</style></head><body>"
        + body
        + "</body></html>"
    )
    (out / "_print.html").write_text(full, encoding="utf-8")
    print(counts())


if __name__ == "__main__":
    main()
