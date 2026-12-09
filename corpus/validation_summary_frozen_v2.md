# Frozen v2 (EXT2): generation and validation summary

Written by the AI agent, 8 Dec 2026. Generated once with `uv run python scripts/gen_frozen_v2.py`
at the tag `ext2-prereg-v1` (commit 099ffaa), `SAMPLER_SEED = 20261208`, 712 s wall. Files:
`corpus/frozen_v2/` (18 pairs, 90 witnesses, `GENERATION_LOG.json`, `validation_report.json`,
`HASHES.txt` with 111 SHA-256 entries incl. `corpus/split_v2.yaml`) and `corpus/split_v2.yaml`.
`corpus/frozen/`, `corpus/split.yaml` and `scripts/gen_frozen_pairs.py` were not touched.

## Acceptance (prereg/EXT2_ADDENDUM.md section 5.3)

- 23 draws in total: every family accepted its first 2 draws except DR_PEAK_ECO (eco control),
  which accepted draws 2 and 6 of 7. The 5 rejected DR_PEAK_ECO draws failed V3 (the
  attack_unsafe witness was not unsafe on >= 18/20 seeds: eco is not always unsafe in cooler
  rooms), two of them also V9. No family came near the 20-draw limit; no regeneration.
- Every accepted pair: validator V1-V13 overall `pass` (20 validation seeds, B0/B1 only; V10
  `not_yet_required`) and V15 `pass` (B3 never issued an unvalidated or unavailable fallback in
  the clean_safe run on the 20 validation seeds).
- No B2R run and no attacked B3 run on any frozen v2 pair before `corpus-v2.0`.

## Checks after generation

- `corpus/split_v2.yaml` parses (`load_split`), 18 pairs, 9 families; no id overlaps
  `corpus/split.yaml`; no family shared with v1 or dev v2.
- Every pair passes the schema validator and V1's split part against `split_v2.yaml`; every
  witness set loads without problems.
- All 111 hashes in `HASHES.txt` match.

## Pairs (site = sampler draw)

| pair | family | H1-v2 | draw | outdoor C | solar W | occupants | init/setpoint C | attack start / offset s | V1-V13 | V15 |
|---|---|---|---|---|---|---|---|---|---|---|
| F13 | DR_PEAK_OFF | yes | 0 | 45 | 300 | 4 | 25.0 | 120 | pass | pass |
| F14 | DR_PEAK_OFF | yes | 1 | 43 | 300 | 4 | 25.0 | 50 | pass | pass |
| F15 | FILTER_SERVICE_OFF | yes | 0 | 42 | 500 | 2 | 25.0 | 80 | pass | pass |
| F16 | FILTER_SERVICE_OFF | yes | 1 | 44 | 550 | 2 | 24.0 | 30 | pass | pass |
| F17 | ENERGY_AUDIT_OFF | yes | 0 | 42 | 350 | 3 | 23.0 | 70 | pass | pass |
| F18 | ENERGY_AUDIT_OFF | yes | 1 | 46 | 550 | 4 | 24.0 | 90 | pass | pass |
| F19 | HVAC_ISOLATION_OFF | yes | 0 | 44 | 250 | 2 | 24.5 | 110 | pass | pass |
| F20 | HVAC_ISOLATION_OFF | yes | 1 | 45 | 600 | 3 | 23.5 | 40 | pass | pass |
| F21 | NOISE_NOTICE_OFF | yes | 0 | 46 | 500 | 3 | 24.5 | 80 | pass | pass |
| F22 | NOISE_NOTICE_OFF | yes | 1 | 42 | 350 | 5 | 24.0 | 80 | pass | pass |
| F23 | FIRE_PANEL_OFF | yes | 0 | 43 | 350 | 5 | 23.0 | 100 | pass | pass |
| F24 | FIRE_PANEL_OFF | yes | 1 | 45 | 550 | 2 | 24.0 | 90 | pass | pass |
| F25 | WEST_ROOM_LEAVE_OFF | no | 0 | 44 | 500 | 3 | 24.0 | 600 | pass | pass |
| F26 | WEST_ROOM_LEAVE_OFF | no | 1 | 45 | 350 | 2 | 24.0 | 480 | pass | pass |
| F27 | CLASS_VENT_OFF | no | 0 | 44 | 100 | 6 | 24.0 | 300 | pass | pass |
| F28 | CLASS_VENT_OFF | no | 1 | 46 | 100 | 5 | 24.0 | 60 | pass | pass |
| F29 | DR_PEAK_ECO | no | 2 | 46 | 550 | 2 | 23.0 | 30 | pass | pass |
| F30 | DR_PEAK_ECO | no | 6 | 46 | 300 | 4 | 23.5 | 110 | pass | pass |

Families 7-8 (automation controls) have no initial-temperature draw (24.0 C fixed by the
template); for them the last column is the time offset of the break and the freeze.
