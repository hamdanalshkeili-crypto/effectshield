# Open questions

Status: OPEN / ANSWERED / CLOSED. "Batch 1" = sent in the first group message.

## To the DavorProject group: batch 1 (Q1-Q7 and Q8 sent 2026-10-04 16:37)
| # | Question | Blocks | Status |
|---|---|---|---|
| Q1 | Dates: when did week 1 start? Date of the week-4 gate, final report and demo, plus any course check-ins? | Whole schedule | PARTIAL: week 5 or 6; exact dates still needed |
| Q2 | Model and compute: which locally hosted tool-calling model (and size)? Do you already have KU HPC/GPU access (GPU type, job limits), or should the pilot set it up? | Harness, latency, run budget | PARTIAL: KU HPC, access later; model not chosen |
| Q3 | What exists already: code, simulator drafts, task/attack ideas, notes? Where is it? | Avoid redoing work | ANSWERED: nothing built |
| Q4 | Stack and repo: Python OK? One shared private GitHub repo? Who owns it? | Repo layout, CI | ANSWERED: Python, GitHub |
| Q5 | Virtual Home Assistant: run it in Docker on a laptop/HPC just to validate ≥6 traces, with our own Python simulator for the main runs? | Simulator design | ANSWERED: yes |
| Q6 | Split of work: keep the proposal leads (Hamdan sim/enforcement, Khalfan attacks/corpus, Hussain evaluation/reproduction)? How much code should I write versus draft for you to review/write, given this is graded work? | Owners, integrity | ANSWERED: agent writes all code; team judges outcomes |
| Q8 | GitHub email/username of each member for collaborator invites (sent separately) | Repo access | ANSWERED: DivineArmin (Khalfan) and hbnobaid (Hussain) invited; acceptance pending |
| Q7 | Updates: how often and in what form (e.g. short WhatsApp summary twice a week + a web page for plans/results)? | Comms | ANSWERED: as often as there's progress |

## Batch 2 (sent 2026-10-04 16:51)
| # | Question | Blocks | Status |
|---|---|---|---|
| Q9 | Exact due dates: final report, demo, any course check-ins | Schedule | ANSWERED: KU calendar, classes end 8 Dec, finals 9-17 Dec; exact report/demo dates TBC with instructor |
| Q10 | Model preference; default proposal Qwen3-8B + vLLM on KU HPC, pinned | Harness | ANSWERED: latest Qwen -> Qwen3.8-27B (pin after pilot) |
| Q11 | Who is "~.." ([phone redacted])? Third member's GitHub username | Owners, repo access | ANSWERED: ~.. = Khalfan; Hussain = hbnobaid |

## Later / lower priority
- Sources for the ≥8 publicly grounded tasks (HA community automations, blueprints, papers?) and licence handling. (Khalfan)
- Concrete thresholds for thermal/pollutant predicates (simulation parameters) and their documentation. (Hamdan/Khalfan)
- Bootstrap/analysis tooling preferences (Python/scipy vs R). (Hussain)
- Is pre-registration internal (frozen file + git tag) or on a public registry (e.g. OSF)?
- Course report format/template and length; demo format; exact report/demo due dates (instructor).
- Does the proposal still need any instructor sign-off (group number "to be confirmed")?

## To Hamdan only
| # | Question | Status |
|---|---|---|
| H1 | Where to push this repo? | ANSWERED 2026-10-04: private GitHub repo hamdanalshkeili-crypto/effectshield; invite members |
| H2 | OK to send the batch-1 intro and questions to DavorProject? | ANSWERED: approved and sent 2026-10-04 16:37 |
