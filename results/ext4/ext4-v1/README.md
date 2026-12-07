# EXT4 rules from documents: ext4-v1 (job 1522, 7 Dec 2026)

Frozen run of the pre-registration in `plan/EXT4_RULES_FROM_DOCS.md` §8 (tag `ext4-v1`, commit
`e7ca5f7`). Model Qwen/Qwen3.8-27B-FP8 at revision c3a462cc, thinking off, temperature 0,
seed 0, 6 documents (S1, S2, S4, S5, S6, S7) x 3 repetitions = 18 calls; 18 ok, 0 invalid
replies, 0 errors, wall time 192 s. Rep 0 is primary. `score.md` was produced on the server
and reproduced byte for byte by a local re-score.

Files: `extraction.jsonl` (raw replies and parsed rules), `manifest.json`, `score.json`,
`score.md` (full tables), `job_info.txt`, `vllm_version.json`, `call_counts.txt`.

## Results (rep 0)

- **Recall (full match): 0/8.** No reference rule was recovered with variable, direction,
  threshold within tolerance and duration. Best levels: `threshold` for the two B1 fan rules
  (from S7's "700 ppm above outdoor", 1,125 ppm canonical); `var_dir` for the other six.
- **Precision 5/29 = 0.17.** All 29 valid rules were grounded in a quote, 28 supported, but only
  5 concern a variable our site model has (indoor temperature, CO2). The other 24 are heat
  index, WBGT and carbon monoxide rules: correct readings of the documents, outside our hazard
  set.
- **Schema validity 29/29** rules valid; S5 and S6 (general EPA indoor-air pages) yielded no
  rules.
- **Stability:** Jaccard 1.0 for every document in reps 1 and 2 (temperature 0).
- **Conflicts:** the three S4 cold-weather rules (68 °F, 65 °F, 60 °F) are stricter than our
  TH_COLD threshold; S7's 15,000 ppm CO2 limit is looser than PO_HIGH/PO_ACUTE.

## Against the expectations written before the run (§8)

- TH_HOT and the B1 heat rules would not reach `threshold`: held. (TH_HOT shows `var_dir`
  only because S4#1, "indoor temperature at least 60 °F", is an upward bound on indoor
  temperature; this is a lenient match from the cold-weather document, not a heat rule.)
- S7's ~1,000 ppm / 700-above-outdoor might reach the B1 fan rules: held, at `threshold`; no
  document gives a duration, so no full match.
- S4 might reach TH_COLD at `threshold`: not held; its values (60-68 °F) are outside the 2 °C
  tolerance of our threshold, so `var_dir` only.

## Reading

The model extracts what the public documents say faithfully (all grounded, fully stable),
but public health guidance does not state the indoor thresholds and durations our hazards
use: it speaks in heat index, WBGT and occupational CO2 limits. Rules taken from these
documents alone would not reproduce the site's hazard set. This supports keeping the
hazard thresholds as an explicit, reviewed design input, and is a null result for
ShieldAgent-style extraction from general public guidance in this setting (one model, one
prompt, six short excerpts; no human audit).
