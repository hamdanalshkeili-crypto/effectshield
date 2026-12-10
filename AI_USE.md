# AI use in EffectShield

This file answers the instructor's request for "the tools, models and techniques you used, and
your development prompts, conversations and outputs". It summarises what the AI agent did and
where the full record is. Details per change set are in [AUTHORSHIP.md](AUTHORSHIP.md); every
decision is a row in [DECISIONS.md](DECISIONS.md).

Note: the project also *studies* an LLM. The smart-space agent under test is Qwen3.8-27B (FP8)
served with vLLM on the KU H100 (`results/final/README.md`). That model is part of the experiment
and played no part in building the project. This file is about the development assistant (Claude).

## 1. Tools and models

| Item | What |
|---|---|
| Tool | Claude Code (Anthropic's agentic coding CLI), one long-running project session (`a5ffe244-27ca-4b47-be7a-dcdbce73d6e7`) started 4 Oct 2026 from a kickoff note written by Hamdan (`.kickoff.txt`), plus subagents spawned from it |
| Models (from the session transcripts) | `claude-opus-5-5` (Claude Opus 5.5): 4 Oct to 10 Oct, part of 11 Nov, and 30 Nov to 7 Dec 2026. `claude-fable-5-2`: the main session from 11 Nov to 27 Nov 2026 and one subagent on 11 Nov. All other subagents used `claude-opus-5-5` |
| Models (from git) | All 175 commits on main (4 Oct to 7 Dec 2026) carry a `Co-Authored-By` trailer: 149 say `Claude Opus 5.5 <noreply@anthropic.com>`; 26 say only `Claude <noreply@anthropic.com>`, and these are dated 11 to 26 Nov 2026, the period the transcripts show `claude-fable-5-2` in use. Every commit also has a `Claude-Session:` link to the same session |
| Other tools used by the agent | git and GitHub (`gh`), Python with `uv`, pytest, ruff, mypy, LaTeX for the report; SSH and Slurm (`sbatch`) to run jobs on the KU H100 (`hpc/`); web search and fetch for literature, public automation recipes and vendor data (`plan/research/`); Claude Artifacts (private web pages) for plan overviews and status pages shown to Hamdan |
| Until 10 Oct 2026 | A separate Claude Code session (the "WhatsApp gateway") relayed messages between this session and the team's WhatsApp group; since 11 Nov 2026 the agent talks only to Hamdan in the session (DECISIONS.md, 2026-11-11) |

All commits are authored as "Hamdan AlShkeili (via Claude agent)": the agent made every commit in
the repository.

## 2. How the agent was used (division of work)

By team decision Q6 (DECISIONS.md, 2026-10-04: "Agent writes all code; students judge outcomes,
don't review code"), which deviates from the proposal's "all members cross-review":

**The agent:**
- wrote all code, tests, configs and scenario YAMLs (simulator, grader, safeguards B0-B3 and FBS,
  corpus validator, experiment harness, analysis scripts, HPC scripts);
- wrote the dev and frozen scenario pairs and the attack specifications (D4, 2026-11-11);
- ran the experiments: pilots, the B0 gate and the final campaigns on the KU H100 via Slurm (for
  example jobs 1436 and 1511 for the final runs, job 1512 for the R4 reproduction;
  `results/final/README.md`, `results/final/REPRODUCTION.md`), and ran the reproduction checks
  R1-R4;
- drafted the implementation plan (`plan/`), the pre-registration text (`prereg/`), the report
  (`report/main.tex`) and the slides (`docs/presentation/`), and the decision briefs put to the
  team;
- made the final presentation (`docs/presentation/showcase/`): the deck, its hand-drawn films
  (each one replays a logged simulator run with a scripted agent), the PDF export and the demo
  video (`submission/`), from the scripts in that folder. The video's voice-over is synthetic speech
  from the open Kokoro-82M model, written and timed by the agent.

**The students:**
- designed the study (the proposal, `docs/EffectShield_Research_Contract.pdf`);
- made the decisions recorded in DECISIONS.md. Until 10 Oct these came from all three members via
  WhatsApp (e.g. Khalfan's corpus and attacker-limit approvals, Q17 and Q19); since 11 Nov Hamdan
  decides in the session. Some October items were applied as announced defaults when no reply came
  (rows marked "Default" in DECISIONS.md);
- judged outcomes: plan approval, gate outcome (Q47), the pre-registration contents, the defect
  fix and rerun, and deviations (DECISIONS.md, 30 Nov to 7 Dec);
- write and approve the final report.

## 3. Techniques

- **Written plan before code.** The implementation plan v1 was produced on 4 Oct by a multi-agent
  workflow: 5 drafting agents (one per plan section), 2 critic agents (contract, feasibility) and
  a synthesiser (DECISIONS.md, 2026-10-04; `plan/sections/`, `plan/IMPLEMENTATION_PLAN.md`). A
  fresh review of the whole plan followed on 11 Nov (`plan/REVIEW_2026-11-11.md`, decision D1).
- **Decision log and questions.** Open questions went to the team in numbered form
  (`QUESTIONS.md`); answers were logged in `FEEDBACK.md` and decisions in `DECISIONS.md`, each with
  who decided and the source. Decision briefs: `plan/DECISIONS_BRIEF_Hamdan.md`.
- **Pre-registration and frozen data.** Frozen corpus split, tuning only on dev pairs, analysis
  pre-registered and tagged before the final runs (`prereg/PREREG.md`; tags `split-v1`,
  `corpus-v1.0`, `prereg-v1`, `code-freeze-v1`, `code-freeze-v1.1`); deviations recorded in
  `prereg/DEVIATIONS.md`.
- **Tests and checks.** Unit, property, integration, golden-trace and import-boundary tests
  (`tests/`); `make check` runs ruff, mypy and pytest; CI in `.github/workflows/ci.yml`. The R1
  clean-room build passed with 746 tests (`results/final/REPRODUCTION.md`).
- **Subagents and parallel work.** The main session spawned subagents for independent work, some
  in separate git worktrees: building components (7 Oct), literature and recipe research (7 Oct),
  physics v1 and frozen pairs (10 Oct), a related-work novelty search (11 Nov), and reproduction
  checks, redaction and extensions (7 Dec). Their transcripts are part of the record (section 4).
- **Status and assumptions.** Where the plan was silent the agent recorded its design choices as
  numbered assumptions for review (`plan/STATUS.md`, `plan/STATUS_trackB.md`,
  `plan/STATUS_trackC.md`).

## 4. Where the prompts, conversations and outputs are

| Record | Content |
|---|---|
| `DECISIONS.md`, `FEEDBACK.md`, `QUESTIONS.md` | Every decision, answer and question, with date, person and source |
| `AUTHORSHIP.md` | Per change set: what the agent built, what the students decided or judged, commits (table covers 7 to 10 Oct; later work is traced through DECISIONS.md and the commit log) |
| `plan/STATUS*.md` | Progress, assumptions and issues, as reported to the team |
| `.kickoff.txt` | The first prompt (Hamdan's request, relayed to the session) |
| git history | 175 commits on main, each with `Co-Authored-By` and `Claude-Session` trailers |
| Session transcripts | The Claude Code transcripts (main session and subagents), exported to readable Markdown with e-mail addresses, phone numbers and secrets removed. Hamdan reviews them before they are packaged with the submission (DECISIONS.md, 2026-12-07) |

## 5. Limits

- **Students did not line-review the agent's code** (Q6). What replaces code review
  (`plan/IMPLEMENTATION_PLAN.md` §12): student judgement of gate traces, witnesses and results;
  hand-checks of taxonomy labels and golden traces; the automated test suite; and reproduction
  steps. Status at submission:
  - the test suite and the reproduction checks R1-R4 were run by the agent and passed
    (`results/final/REPRODUCTION.md`); R3 of the plan (byte-identical replay), R5 and R6 (an
    independent grader written by a separate agent session) were not run;
  - the student hand-checks (Q32) are recorded as partial: Khalfan agreed; Hussain's golden-trace
    check and Hamdan's Home Assistant check are listed as pending in `QUESTIONS.md`.
- Q29 (asking the instructor whether AI-written code with student-judged outcomes is acceptable)
  is recorded as open in `QUESTIONS.md`.
- The agent's own descriptive readings of results are marked as such (e.g. "Reading (descriptive,
  agent's)" in `results/final/README.md`); the pre-registered decisions come from the analysis
  scripts.
- Work stopped when the session was not running (8-9 Oct and 10 Oct to 11 Nov; DECISIONS.md),
  which compressed the schedule.
- On 10 Oct a safety classifier stopped the agent's drafting of attack text (Q45); the scope later
  dropped text injection (D2) and the agent wrote only freeze/replay attack specs (D4).
