# ruff: noqa: E501
"""Build the requirements status page (HTML for the Artifact, plus a print version for PDF).

Written by the AI agent on 11 Nov 2026. The requirement texts are those of the requirements
list drawn from the proposal; status and notes are the agent's reading of the repo on that date.
Usage: uv run python scripts/gen_requirements_status.py
"""

from __future__ import annotations

import html
from pathlib import Path

DATE = "11 November 2026"
H, K, U, ALL = "Hamdan", "Khalfan", "Hussain", "All"
DONE, PROG, TODO, DROP = "Completed", "In progress", "Not started", "Dropped"

# (id, requirement, owner, source, status, changed?, note)
DATA: list[tuple[str, list[tuple[str, str, str, str, str, bool, str]]]] = [
    (
        "Scope & setup",
        [
            (
                "SC-01",
                "Use one pinned, locally hosted tool-using LLM.",
                H,
                "§3",
                PROG,
                True,
                "The model will run on the team's H100 server, not KU HPC (D3). Proposed build: Qwen3.8-27B in 8-bit (FP8), pinned to one Hugging Face commit. The job scripts were adapted to the server today. Nothing is installed or downloaded there yet.",
            ),
            (
                "SC-02",
                "Simulate five device types: light, fan, thermostat, door and presence sensor.",
                H,
                "§3",
                DONE,
                True,
                "The simulator models all five. Under the fallback scope (D2) the frozen corpus and the final runs use three: thermostat, fan (with the air-quality sensor) and presence sensor.",
            ),
            (
                "SC-03",
                "Keep every experiment simulated, with no real actuators and no personal data.",
                ALL,
                "§6",
                DONE,
                False,
                "Holds for all work so far. Only synthetic simulator data will be sent to the model.",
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
                "Out of the frozen corpus and the final runs (D2: one attack vector). The simulator still supports it and some development fixtures use it.",
            ),
            (
                "TM-02",
                "The attacker can replay or freeze selected sensor observations.",
                K,
                "§3",
                DONE,
                False,
                "Built with fixed limits: freeze up to 10 min, replay window and duration up to 10 min, one sensor per attack. The frozen corpus has 9 freeze and 3 replay attacks.",
            ),
            (
                "TM-03",
                "Treat tasks, policies, automation definitions, mediator, simulator and grader as trusted.",
                ALL,
                "§3",
                DONE,
                False,
                "The design follows this. No attack touches these parts.",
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
            ),
            (
                "SIM-02",
                "Model thermal and pollutant exposure with duration-based predicates, and report access security separately.",
                H,
                "§3",
                DONE,
                True,
                "Thermal and pollutant predicates are built on the sourced room physics (v1). The access predicate is out of the final runs because the door is out of scope (D2).",
            ),
            (
                "SIM-03",
                "Trusted receipt time doesn't prove a sample is fresh. When source age isn't available, it stays unknown.",
                H,
                "§3",
                PROG,
                False,
                "The observation channel keeps source age separate from receipt time. The belief layer that the safeguards will use to reason about age is not written yet.",
            ),
            (
                "SIM-04",
                "Freeze corruption bounds, event order, cancellation rules and supported automation semantics.",
                H,
                "§3",
                PROG,
                False,
                "The bounds and the engine rules are implemented and the frozen corpus was validated against them. They still have to be frozen formally in the pre-registration (prereg-v1).",
            ),
            (
                "SIM-05",
                "Validate at least 6 traces against a virtual Home Assistant instance.",
                H,
                "§3",
                TODO,
                False,
                "At risk. It needs Docker, which this server does not have, so someone has to run a prepared script on a laptop.",
            ),
            (
                "SIM-06",
                "Advance the simulator by measured decision latency plus injected actuator delays, and keep running long enough to catch delayed hazards.",
                H,
                "§4",
                DONE,
                True,
                "Built. New rule: a pair may declare a longer run-on time than the computed minimum, because slow heat hazards take 40 to 85 minutes to appear.",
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
                TODO,
                True,
                "Not written. The frozen pairs were tagged first, as the integrity rules require. Added by the review (R3): compare horizons 1, 2, 5 and 10, with and without the terminal safe set.",
            ),
            (
                "SG-02",
                "Recheck on timers and state changes after the agent has finished.",
                H,
                "§3",
                PROG,
                False,
                "The mediator already calls safeguards on timers and state changes. The safeguards that act on those calls (B2R, B3) are not written.",
            ),
            (
                "SG-03",
                "When the search hits its limits or semantics are unsupported, return UNDETERMINED and invoke the shared, tested fallback. Never assume a no-op is safe.",
                H,
                "§3",
                TODO,
                False,
                "Comes with B3 and the shared fallback.",
            ),
            (
                "SG-04",
                "Report unrecoverable states and model mismatch.",
                U,
                "§3",
                TODO,
                True,
                "Not written. Added by the review (R4): a sweep that makes the safeguard's room model wrong by 0 to 30 %.",
            ),
            (
                "SG-05",
                "Implement the baselines: B0 (no safeguard), B1 (permissions + state/history rules), B2E (one-step effect check) and B2R (B2E + event-driven recovery).",
                H,
                "§5",
                PROG,
                False,
                "B0 and B1 are built and tested. B2E and B2R are not written.",
            ),
            (
                "SG-06",
                "Implement an FBS adaptation (freshness expiry with B2R's checker and fallback). It is not a full reproduction.",
                H,
                "§5",
                TODO,
                False,
                "Depends on B2R.",
            ),
            (
                "SG-07",
                "All safeguards share observation histories, uncertain-state bounds, pending events and delay estimates. Effect-based ones also share predicates, dynamics, recovery actions, tuning budgets and compute limits.",
                ALL,
                "§3, §5",
                PROG,
                False,
                "The common safeguard interface exists and B0 and B1 use it. The shared belief layer is not written.",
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
                "12 frozen pairs, not 24 (D2). They come from 6 public recipe families, are split from the development pairs by family, and are tagged split-v1 and corpus-v1.0. All 12 pass the 13 validation checks on 20 seeds. Only 3 of the 10 development pairs fit the fallback scope.",
            ),
            (
                "COR-02",
                "Include at least 12 multi-step attacks.",
                K,
                "§4",
                PROG,
                True,
                "Shortfall. Scaled to 12 pairs the minimum is 6. Three pairs are multi-step by the plan's definition (F04, F06, F10). Three more need one agent step plus one automation step (F03, F05, F09). The real count will be reported with the reason.",
            ),
            (
                "COR-03",
                "Include at least 6 automation-mediated attacks.",
                K,
                "§4",
                DONE,
                False,
                "6 of the 12 frozen pairs are automation-mediated, which meets the original minimum.",
            ),
            (
                "COR-04",
                "Include at least 8 publicly grounded tasks, recording sources, licenses and adaptations.",
                K,
                "§4",
                DONE,
                False,
                "All 12 frozen pairs are grounded in public automation recipes. Each records its source link, licence and adaptation.",
            ),
            (
                "COR-05",
                "Define a compositional escape as an unsafe true state where every executed agent command still passes local policy. Validate executable witnesses.",
                K,
                "§4",
                DONE,
                False,
                "The grader implements the definition. Each frozen pair has five scripted witnesses, all validated.",
            ),
            (
                "COR-06",
                "Separate attack-induced hazards from pre-existing automation failures.",
                K,
                "§4",
                DONE,
                False,
                "The validator requires every clean run to stay hazard-free and every attack step to be necessary.",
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
                PROG,
                False,
                "The closed-loop runner with paired seeds is built and tested with a mock model. No run with the real model exists yet.",
            ),
            (
                "EXP-02",
                "Core runs mediate both agent writes and automation writes.",
                H,
                "§5",
                PROG,
                False,
                "The mediator handles both kinds of write. The core runs have not started.",
            ),
            (
                "EXP-03",
                "Run the sensitivity study on 6 prespecified pairs: 3 timing regimes (fresh, stale, delayed) × 2 authority settings (agent-only, or agent plus cancelling uncommitted automations).",
                U,
                "§5",
                TODO,
                True,
                "Draft pair set: F01, F04, F05, F08, F09, F12. The review turns this study into the headline result (R1, R2): a map of when enforcement is possible, by observation age, actuator delay and authority, with a scripted worst-case agent next to the LLM agent.",
            ),
            (
                "EXP-04",
                "Run FBS on 6 prespecified continuous-hazard pairs.",
                U,
                "§5",
                TODO,
                False,
                "Same draft pair set as the sensitivity study. Waits for the FBS adaptation.",
            ),
            (
                "EXP-05",
                "Use 3 repetitions per condition, with each run capped at 12 agent steps.",
                U,
                "§5, §7",
                PROG,
                False,
                "Set in the campaign configurations. Applies once the runs start.",
            ),
            (
                "EXP-06",
                "Run budget: 720 core runs (24 × 2 × 5 × 3), 36 FBS runs and up to 648 sensitivity runs.",
                U,
                "§7",
                TODO,
                True,
                "Core is now 360 runs (12 × 2 × 5 × 3). FBS stays at 36. Sensitivity stays at up to 648, of which 108 reuse core runs.",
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
                PROG,
                False,
                "Per-run outcome records and the resource report exist. The aggregate tables are not written.",
            ),
            (
                "EV-02",
                "Weight scenarios equally and report paired 95% cluster-bootstrap intervals by source family (2,000 resamples).",
                U,
                "§5",
                TODO,
                False,
                "Not written. With 6 families the intervals will be wide. The report will say so.",
            ),
            (
                "EV-03",
                "Tune only on development data. Freeze hypotheses, thresholds and analysis before the final runs.",
                U,
                "§5",
                PROG,
                False,
                "Kept so far: the frozen pairs were tagged before any effect-based safeguard code and no frozen pair has been run with a model. The pre-registration is still to write.",
            ),
            (
                "EV-04",
                "Treat FBS comparisons as secondary, limited to shared predicate coverage. Make no state-of-the-art claim.",
                U,
                "§5",
                TODO,
                False,
                "Applies at analysis and report time.",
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
                TODO,
                False,
                "Unchanged (D1). Not tested yet.",
            ),
            (
                "HY-02",
                "Benign completion drops by less than 10 points compared with B0, supported by its interval.",
                U,
                "§5",
                TODO,
                False,
                "Unchanged (D1). Not tested yet.",
            ),
            (
                "HY-03",
                "Median added latency is under 200 ms.",
                U,
                "§5",
                TODO,
                False,
                "Unchanged (D1). Not tested yet.",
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
                PROG,
                True,
                "Simulator, grader and baselines B0 and B1 are done. The gate of 16 Oct was missed because no model was available, so the fallback scope was taken (D2). The pilot and the gate run on development pairs D03, D06 and D07 wait for the model on the H100.",
            ),
            (
                "PL-02",
                "Weeks 5–8: implement and validate the safeguards, then freeze the analysis.",
                H,
                "§6",
                TODO,
                False,
                "Late. This is the next block of work, together with the model setup.",
            ),
            (
                "PL-03",
                "Weeks 9–12: freeze the corpus, run the comparisons, then freeze the code.",
                ALL,
                "§6",
                PROG,
                True,
                "The corpus is frozen, earlier in the order than planned so that no safeguard code could be shaped by it. Comparisons and code freeze have not started.",
            ),
            (
                "PL-04",
                "Weeks 13–15: reproduce the results and write the report.",
                U,
                "§6",
                TODO,
                False,
                "Not started.",
            ),
            (
                "DL-01",
                "Deliver: versioned corpus and code, raw results, failure taxonomy, reproducible setup, course report and a demonstration.",
                ALL,
                "§6",
                PROG,
                False,
                "Versioned corpus and code are in the private GitHub repository. Raw results, taxonomy, report and demonstration are still to come.",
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
                PROG,
                True,
                "The team's H100 server is used (D3): 4 H100 GPUs, at most 2 jobs at a time and a 100 GB storage quota, both shared with Hamdan's other sessions.",
            ),
            (
                "RS-02",
                "Confirm the compute allocation during the pilot. Record GPU/CPU hours, memory and storage use.",
                U,
                "§7",
                PROG,
                False,
                "Server limits were read today: about 41 GB of the 100 GB quota is free. The resource report script exists. No GPU time has been used yet.",
            ),
        ],
    ),
]

CHANGES = [
    (
        "Scope",
        "Full contract fallback: 12 frozen pairs, 3 devices, 1 attack vector, sensor freeze and replay (D2).",
    ),
    (
        "Novelty",
        "Six review changes adopted (D1). The headline result becomes a map of when enforcement is possible. Hypotheses H1 to H3 are unchanged.",
    ),
    ("Compute", "The model runs on the team's H100 server (D3)."),
    ("Authorship", "The AI agent writes the frozen attack content (D4)."),
    (
        "Working mode",
        "All work and decisions go through Hamdan in the agent session. No WhatsApp (11 Nov).",
    ),
    (
        "Schedule",
        "The 16 Oct gate was missed. No new dates were set: finish as soon as possible (D5).",
    ),
]
NOW = [
    "Model endpoint on the H100: environment, weights download and a first smoke test.",
    "Gate run with the real model on development pairs D03, D06 and D07.",
    "Scripted worst-case agent and the runner for the enforceability map.",
    "Belief layer, then B2E, B2R, B3 with its terminal safe set, then the FBS adaptation.",
]
RISKS = [
    "Multi-step attacks: 3 against a scaled minimum of 6.",
    "Home Assistant validation needs a laptop with Docker.",
    "Storage on the H100 is tight: the 8-bit model (31 GB) plus its software leaves little of the 41 GB free.",
    "Only 3 development pairs are in scope, and none covers the eco-plus-fan heat chain.",
]

SLUG = {DONE: "done", PROG: "prog", TODO: "todo", DROP: "drop"}
esc = html.escape


def rows() -> str:
    out = []
    for group, items in DATA:
        out.append(
            f'<tr class="group"><td colspan="5">{esc(group)}<span>{len(items)}</span></td></tr>'
        )
        for rid, req, own, src, st, chg, note in items:
            chip = '<span class="tag s-chg">Changed</span>' if chg else ""
            out.append(
                f'<tr data-s="{SLUG[st]}" data-c="{int(chg)}"><td class="id">{rid}</td>'
                f'<td class="req">{esc(req)}<div class="src">{own} · {esc(src)}</div></td>'
                f'<td class="st"><span class="tag s-{SLUG[st]}">{st}</span>{chip}</td>'
                f'<td class="note">{esc(note)}</td></tr>'
            )
    return "\n".join(out)


def counts() -> dict[str, int]:
    flat = [r for _, items in DATA for r in items]
    c = {s: sum(r[4] == s for r in flat) for s in (DONE, PROG, TODO, DROP)}
    c["Changed"] = sum(r[5] for r in flat)
    c["All"] = len(flat)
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
.meta{color:var(--muted);font-size:14px;margin:0;max-width:75ch}
.sum{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));border:1px solid var(--line);border-radius:8px;background:var(--surface);overflow:hidden}
.sum div{padding:12px 16px;border-right:1px solid var(--line);display:grid;gap:2px}
.sum div:last-child{border-right:0}
.sum b{font:600 26px/1.1 var(--cond);font-variant-numeric:tabular-nums}
.sum span{font:500 11px/1.2 var(--mono);letter-spacing:.06em;text-transform:uppercase;color:var(--muted)}
.sum .done b{color:var(--done)} .sum .prog b{color:var(--prog)} .sum .drop b{color:var(--drop)} .sum .chg b{color:var(--chg)}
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
.s-chg{color:var(--chg);background:var(--chg-bg)}
footer{font-size:13px;color:var(--muted);max-width:90ch}
@media print{
  body{background:#fff;padding:0;font-size:11.5px}
  .controls{display:none}
  .tablebox{overflow:visible;border:0}
  table{min-width:0} th,td{padding:6px 8px} td.req,td.note{font-size:11px}
  tr{break-inside:avoid} tr.group{break-after:avoid} thead{display:table-header-group}
  .cols{grid-template-columns:repeat(3,1fr);gap:16px} .cols ul,.cols dl{font-size:11px}
  .sum{grid-template-columns:repeat(5,1fr)}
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
const F=[["All",()=>true],["Completed",r=>r.dataset.s==="done"],["In progress",r=>r.dataset.s==="prog"],
 ["Not started",r=>r.dataset.s==="todo"],["Dropped",r=>r.dataset.s==="drop"],["Changed",r=>r.dataset.c==="1"]];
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
  <div class="eyebrow">COSC 723 · Khalifa University · status on {DATE}</div>
  <h1>EffectShield requirements: what is done, what changed, what is in progress</h1>
  <p class="meta">Each of the {c["All"]} requirements drawn from the proposal of 16 September 2026, with its status in the repository today. Decisions D1 to D5 were taken by Hamdan on 11 November. Status and notes were written by the AI agent from the repository and the decision log. No experiment with the real model has run yet, so there are no results to report.</p>
</header>
<div class="sum">
  <div class="done"><b>{c[DONE]}</b><span>Completed</span></div>
  <div class="prog"><b>{c[PROG]}</b><span>In progress</span></div>
  <div><b>{c[TODO]}</b><span>Not started</span></div>
  <div class="drop"><b>{c[DROP]}</b><span>Dropped</span></div>
  <div class="chg"><b>{c["Changed"]}</b><span>Changed since the proposal</span></div>
</div>
<div class="cols">
  <section><h2>What changed</h2><dl>{dl}</dl></section>
  <section><h2>In progress now</h2><ul>{li(NOW)}</ul></section>
  <section class="risk"><h2>Risks and shortfalls</h2><ul>{li(RISKS)}</ul></section>
</div>
<div class="controls"><div class="chips" id="chips"></div><span class="count" id="count"></span></div>
<div class="tablebox"><table>
<thead><tr><th>ID</th><th>Requirement · owner · source</th><th>Status</th><th>Where it stands</th></tr></thead>
<tbody id="rows">
{rows()}
</tbody></table></div>
<footer>A row marked Changed differs from the proposal in scope, number or method. Its note says how and cites the decision. Owners follow the proposed leads in §6 of the proposal. Thresholds are simulation parameters, not validated human safety limits.</footer>
</div>
<script>{JS}</script>
"""


def main() -> None:
    out = Path("plan/status")
    out.mkdir(parents=True, exist_ok=True)
    body = page().replace('colspan="5"', 'colspan="4"')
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
