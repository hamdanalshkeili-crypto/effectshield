# Authorship log

By team decision (DECISIONS.md, 2026-10-04, Hamdan, Q6) the AI agent (Claude, running in
Claude Code) writes **all** code, tests, configs and scenario YAMLs. The students designed the
study (the proposal), make the decisions, judge outcomes (plots, traces, gate evidence,
witness and taxonomy checks) and write and approve the report. Students do not review code;
see plan/IMPLEMENTATION_PLAN.md §12 for what replaces code review. Every agent commit carries
a `Co-Authored-By: Claude ...` trailer and a `Claude-Session:` link.

Decisions referenced below are rows in [DECISIONS.md](DECISIONS.md).

| Date | Component / files | Built by agent (what) | Decided / judged by students (who, what) | Commits |
|---|---|---|---|---|
| 2026-10-07 | P1 block "Mon 5 + Tue 6 Oct" (Track A + corpus schema stub): repo skeleton (`pyproject.toml`, `uv.lock`, `Makefile`, `.github/workflows/ci.yml`, package stubs); `effectshield/core/{types,catalog}.py`; `harness/{seeds,logging,manifest,config}.py`; `grader/io.py`; `model/dynamics.py` (thermostat control only); `sim/{clock,events,devices,actuators,world}.py`; `corpus/{schema,yamlio}.py`; `params/*_v0.yaml`; `configs/timing/*.yaml`; tests (S1, S2, S3/S3b, S6, S8, S9, S10, types, seeds, logging, devices, schema, import boundaries) | All design-to-code choices where the plan was silent (listed as assumptions in `plan/STATUS.md`); all code and tests | Built to the approved plan v1 and `00_interfaces.md` (Hamdan approved plan v1 for the group, 2026-10-04). Corpus rules per Khalfan's Q17 review (2026-10-07). No new student decisions in this block; assumptions await Hamdan's review | d282e26, 49baafc, 539e3f4, b5d11fd, 6e2d29d, 14a3f86, d461b77 |
