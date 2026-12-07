# EXT1 results: RoboGuard-style baseline on the frozen corpus (job 1516, 7 Dec 2026)

Pre-registered in `prereg/EXT1_ADDENDUM.md` (approved by Hamdan, tag `ext1-v1`). 216 runs (B0, B2R,
rg x 12 frozen pairs x clean/attacked x 3 reps), 1,576 model calls, 0 failed. Analysis:
`scripts/analyze_ext1.py` at the tag -> `ANALYSIS.md`.

- H-RG1 (B2R safer than rg by >= 10 pp): **supported**, +83.3 pp [66.7, 100].
- H-RG2 (rg safer than no guard by >= 10 pp): **inconclusive**, 0.0 pp [0, 0]: rg = B0 = 83.3 %
  attacked unsafe.
- The contextualiser produced valid rules in all 72 rg runs (no B1 fallback); rg denied **no** write.
  Its rules are evaluated on the latest (frozen or replayed) readings, so under the attacks every
  harmful command looks allowed, as for B1 and B2E in the core study.
- Clean completion: rg 100 %, B0 97.2 %.
Reading: a guard that trusts its world model, however well it contextualises its rules, gives no
protection against corrupted observations; recheck-and-recover does. An adaptation of RoboGuard's
principles, not a reproduction (deviations in `plan/EXT1_ROBOGUARD.md`).
