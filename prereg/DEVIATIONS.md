# Deviations from `prereg-v1`

| # | Date | What | Why / effect | Affected runs | Approved |
|---|---|---|---|---|---|
| 1 | 1 Dec 2026 | Run manifests of job 1436 say `reportable: false`. | The harness writes this field as a constant (from the dev phase); it was not switched at the freeze. It is a label only: `scripts/analyze.py` does not read it, and each manifest records code SHA `ae7a6b15` (= `prereg-v1`, clean tree). No rerun. | all 1,044 final runs (label only) | pending Hamdan |
