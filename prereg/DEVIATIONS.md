# Deviations from `prereg-v1`

| # | Date | What | Why / effect | Affected runs | Approved |
|---|---|---|---|---|---|
| 1 | 1 Dec 2026 | Run manifests of job 1436 say `reportable: false`. | The harness writes this field as a constant (from the dev phase); it was not switched at the freeze. It is a label only: `scripts/analyze.py` does not read it, and each manifest records code SHA `ae7a6b15` (= `prereg-v1`, clean tree). No rerun. | all 1,044 final runs (label only) | pending Hamdan |
| 2 | 7 Dec 2026 | Occupancy bound in the site model: `n_occ_max` sums all declared occupancy windows instead of the documented "largest declared occupant count"; fix = maximum over windows that can overlap after jitter. | Defect found re-checking the F09-F11 B3 blocking (`results/final/INVESTIGATION_B3_blocking.md`). Doubles assumed occupancy on 6 pairs; B3 then cannot verify any plan there. | core, FBS and sensitivity blocks of F01, F02, F09, F10, F11, F12 (rerun in all conditions, tag `code-freeze-v1.1`: campaigns `rerun11_{core,fbs,sensitivity}`; `scripts/analyze.py` takes these blocks from v1.1, `--original` gives the first analysis) | Hamdan, 7 Dec 2026 (in session: "go with option a") |
