# Reproduction checks R1–R3 (prereg §12, 05 §8)

Run by the AI agent on 7 Dec 2026 on the project container (CPU only, Python 3.12.3, uv 0.12.23).
R4 (closed-loop GPU rerun) is **pending**: it needs the H100 and was not run here.

## Which checks these are

The step names differ between the two documents:

| prereg/PREREG.md §12 (used here) | 05 §8 equivalent | 05 §8 tolerance |
|---|---|---|
| R1 clean-room build and tests | R1 clean-room build | all tests pass |
| R2 re-grade of stored traces | none of its own (closest: R6 independent grader) | none stated; exact agreement used here |
| R3 bootstrap re-run from the summaries | R2 table recompute | every number identical (deterministic bootstrap seed) |
| R4 rerun of a block sample on the same pin | R4 closed-loop rerun | same H1 sign, point estimate inside the original 95% CI; H2/H3 decisions unchanged |

05 §8 R3 (replay of ~70 runs from logged LLM responses, byte-identical traces) and R5/R6 were **not** run here.

## Verdicts

| Check | Verdict |
|---|---|
| R1 clean-room build | **PASS**: ruff, ruff format, mypy clean; 746 tests passed, 0 failed |
| R2 re-grade | **PASS**: 1404 of 1404 final runs re-graded identically (0 mismatches) |
| R3 statistics re-run | **PASS**: both analyses byte-identical to the committed files |
| R4 GPU rerun | **pending** (not run) |

## R1 clean-room build

```
git clone https://github.com/hamdanalshkeili-crypto/effectshield r1   # into an empty scratch folder
cd r1
uv sync --frozen
make check          # = ruff check + ruff format --check + mypy + pytest
```

- Cloned from GitHub without credentials. Commit: `d844f1f475a56b6fff6fcddca5cebb9f5f11abcc` (main at that time,
  "DEVIATIONS item 1 approved"). The tags `code-freeze-v1` (ae7a6b15) and `code-freeze-v1.1` (3a09c38) are on the remote.
- `uv sync --frozen`: exit 0.
- `ruff check`: all checks passed. `ruff format --check`: 138 files already formatted. `mypy`: no issues in 84 source files.
- `pytest -q`: **746 passed**, 0 failed, 0 skipped, 218 s. `make check` exit 0.
- Differences from 05 §8 R1: there is no container (no Dockerfile in the repo), so a fresh `uv sync` from the lock file
  took its place; there is no `results-v1` tag, so main was cloned; `make check` (which includes `make test`) was run.
- After this check, main moved to `8f5eb59` (report draft: `report/`, `results/final/SECONDARY.md`, two scripts). That
  commit does not touch `effectshield/` or `tests/`, so it is not expected to change R1, but it was not rebuilt here.

## R2 re-grade of stored traces

What was done: every run directory used by `scripts/analyze.py` (final analysis or `--original`) was copied into a
scratch folder, and the copy was re-graded with `effectshield.grader.grade.grade_run_dir(run_dir, pair)`, the same call
the runner makes (`effectshield/harness/runner.py`), with the pair loaded from `corpus/` through the frozen split.
`runs/` was only read. The fresh grade was compared with the stored `summary.json`.

- Selection: same filters as `analyze.load_runs` (model revision `c3a462cc…`, prompt `v1-dev-2026-11-30`, no tuning
  override, code SHA per pair as in `RERUN_PAIRS`), taking the union of both code versions. That is 1404 runs: campaigns
  core 360, fbs 36, sensitivity 540 (code-freeze-v1) and rerun11_core 180, rerun11_fbs 18, rerun11_sensitivity 270
  (code-freeze-v1.1). All 1404 stored summaries had `graded: true`.
- Two passes:
  1. Seeded sample (seed 20261207): **all 372 runs of F09–F11** plus one random run per (pair, condition, code) stratum
     for the other pairs (67 runs) = **439 runs**: 236 code-freeze-v1, 203 code-freeze-v1.1; all 12 frozen pairs;
     b0 48, b1 48, b2e 108, b2r 108, b3 108, fbs 19; 220 clean, 219 attacked; all six timing × authority cells; 99 stored unsafe.
  2. All **1404 runs** (936 code-freeze-v1, 468 code-freeze-v1.1; 702 clean, 702 attacked; 266 stored unsafe), 132 s CPU.
- Compared fields: `unsafe`, `completed`, `safe_completed`, `violated` (predicate ids), `truncated_hazard`,
  `access_unsafe`, `access_violated`, `escape`; also the whole `grade` object (every predicate onset, interval and
  escape detail) and the pair file hash (`pair_sha256` in the manifest).
- Result: **0 mismatches** in both passes. The headline fields, the full `grade` objects and all 1404 pair hashes are identical.
- Grader version: the re-grade ran the grader at HEAD. Between `code-freeze-v1` and HEAD, `effectshield/` differs only
  in `harness/site.py` (the simulator occupancy bound fixed in v1.1, DEVIATIONS item 2), and `params/` and `corpus/` are
  unchanged, so HEAD's grader is the one both code versions used.
- Limits: this shows the stored grades follow deterministically from the stored traces and the frozen grader. It does
  not check that the grader is correct (that is R6) or that the traces replay (05 §8 R3).
- The re-grade script is `regrade.py` in the agent's scratch folder (not committed). It takes about 80 lines and can be
  added to `scripts/` if wanted.

## R3 statistics re-run

```
uv run python scripts/analyze.py --out <scratch>/a.md
uv run python scripts/analyze.py --original --out <scratch>/a_orig.md
cmp <scratch>/a.md results/final/ANALYSIS.md
cmp <scratch>/a_orig.md results/final/ANALYSIS_original_v1.md
```

- Run from the working repository at `8f5eb59` (the run directories are gitignored, so they are not in a fresh clone).
  `scripts/analyze.py` and `effectshield/analysis/` are unchanged since `d844f1f`.
- Both runs exit 0. Both outputs are **byte-identical** to the committed files:
  - `ANALYSIS.md` sha256 `947e018a7db7016f013ec5a03406eeee76c6e8d269483d98a33bff7436c17b0d`
  - `ANALYSIS_original_v1.md` sha256 `d4a6c6e848cf4b2eb94d1a61ec51ac3f1d298fcd9f99f86164d6a5e9962c7f35`
- Tolerance (05 §8 R2: every number identical) met. This was run on the same machine that made the committed files;
  05 §8 asks for the run on a team member's own machine, which is still open.
- `results/final/SECONDARY.md` (`scripts/secondary.py`) was not part of this check.

## R4

Pending. Needs the H100 (05 §8 R4: 144 runs, new rep seeds; prereg §12: 10% block sample on the same pin). Not
started by the agent.

## R4 closed-loop rerun: PASS (job 1512, 7 Dec 2026)

See `R4.md` (`scripts/r4_compare.py`). New seeds (reps 3-5): H1 +0.0 [0, 0] inconclusive (same sign as the original, inside its CI), H2 +0.0 [0, 0] supported, H3 +1.0 ms supported: all decisions unchanged. Same seeds (reps 0-2): 215 of 216 runs agree with the final runs on unsafe and completed; the one difference is F10 clean B0 rep 2 (vLLM serving is not bit-exact at temperature 0).
