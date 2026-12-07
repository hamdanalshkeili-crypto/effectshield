# EffectShield

Safety boundaries for LLM-driven smart spaces (Khalifa University COSC 723 research project).

- Contract: `docs/EffectShield_Research_Contract.txt`
- Plan: `plan/IMPLEMENTATION_PLAN.md`; canonical interfaces: `plan/sections/00_interfaces.md`
- Status: `plan/STATUS.md`; authorship: `AUTHORSHIP.md`; decisions: `DECISIONS.md`

## Development

```
uv sync --frozen      # Python >= 3.11, exact versions in uv.lock
make test             # pytest
make lint typecheck   # ruff + mypy --strict
```

All code in this repository is written by an AI agent (Claude) for the three students;
see `AUTHORSHIP.md`.

## Results

Final, pre-registered results are in `results/final/` (`README.md`, `ANALYSIS.md`,
`SECONDARY.md`, `REPRODUCTION.md`, `R4.md`); the pre-registration and its deviations are in
`prereg/`. Reproduce the tables from the raw runs with
`uv run python scripts/analyze.py --out results/final/ANALYSIS.md` (add `--original` for the
analysis before deviation 2). Raw run directories (`runs/`, about 130 MB of traces) are not in
the repository; they are kept on the team's KU HPC storage and are available on request.

## Demo

One attacked test scenario with a scripted agent (no LLM or GPU needed), under no guard (B0),
recovery rules (B2R) and EffectShield (B3):

    uv run python scripts/demo.py --pair F09      # thermal hazard; try F11 for CO2

It prints whether each run ends unsafe and saves `demo_F09.png` with the true room temperature.

## Report

`report/main.tex` (IEEE format; build with `cd report && latexmk -pdf main.tex`).
