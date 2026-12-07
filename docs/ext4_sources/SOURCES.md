# EXT4 source documents

Short excerpts used by the EXT4 side study (hazard rules extracted from documents; design in
`plan/EXT4_RULES_FROM_DOCS.md`). Selected and copied by the AI agent on **7 Dec 2026**.
Machine-readable manifest with SHA-256 hashes: `sources.yaml` (the extraction script refuses
an excerpt whose hash differs).

All eight are works of the US federal government, which are not subject to copyright in the
US (17 U.S.C. §105), so the excerpts are stored in full. They contain no personal data.
Content quoted inside them from third parties (ASHRAE 62-2001 in S7, NIOSH/ACGIH-based
tables in S1) is quoted by the agency as a statement of fact; we use only the agency's text.
No manufacturer manual was used (see "Not used" below).

| ID | Document (publisher) | URL | Licence / status | Retrieval | Excerpt used |
|---|---|---|---|---|---|
| S1 | Heat - Heat Hazard Recognition (OSHA) | https://www.osha.gov/heat-exposure/hazards | US federal work, public domain (US) | curl, HTML to text | Paragraphs on heat stress below advisories, indoor work, Heat Index 86 °F, acclimatization; Table 1 (simplified WBGT recommendations) and Table 2 (WBGT limits by workload), cells joined with ` \| ` |
| S2 | What is the heat index? (NWS Amarillo) | https://www.weather.gov/ama/heatindex | US federal work, public domain (US) | curl, HTML to text | Definition, the 103 °F sentence, classification table (Caution .. Extreme Danger) |
| S3 | Heat and Older Adults (Aged 65+) (CDC) | https://www.cdc.gov/heat-health/risk-factors/heat-and-older-adults-aged-65.html | US federal work, public domain (US) | **fetch tool** (cdc.gov answered HTTP 403 to curl) | Four sentences on air conditioning, fans, stove, cool showers. **Verbatim wording to check against the live page before the freeze.** |
| S4 | Cold Weather Safety for Older Adults (NIH NIA) | https://www.nia.nih.gov/health/safety/cold-weather-safety-older-adults | US federal work, public domain (US); NIA asks to be acknowledged as the source | curl, HTML to text | Hypothermia paragraph and the first three "Staying warm indoors" tips (68 °F; 60 to 65 °F) |
| S5 | Introduction to Indoor Air Quality (EPA) | https://www.epa.gov/indoor-air-quality-iaq/introduction-indoor-air-quality | US federal work, public domain (US) | curl, HTML to text | Causes, inadequate ventilation, air exchange rate, immediate effects (no numbers: a negative control) |
| S6 | Improving Indoor Air Quality (EPA) | https://www.epa.gov/indoor-air-quality-iaq/improving-indoor-air-quality | US federal work, public domain (US) | curl, HTML to text | Three paragraphs on ventilation, fans, windows and window air conditioners |
| S7 | Appendix E: Typical Indoor Air Pollutants, IAQ Tools for Schools Reference Guide (EPA) | https://www.epa.gov/sites/production/files/2014-08/documents/refguide_appendix_e.pdf | US federal work, public domain (US) | curl (PDF), `pdftotext -layout`, table rows re-joined | Carbon dioxide row (description, sources, ASHRAE 700 ppm above outdoor, 15,000 ppm, control) and carbon monoxide row (a distractor: not a room variable) |
| S8 | NIOSH Pocket Guide to Chemical Hazards: Carbon dioxide (CDC/NIOSH) | https://www.cdc.gov/niosh/npg/npgd0103.html | US federal work, public domain (US) | **fetch tool** (HTTP 403 to curl) | Exposure limits (REL, PEL), IDLH, symptoms. **Verbatim wording to check against the live page before the freeze.** |

Page hashes (`page_sha256` in `sources.yaml`) are of the bytes downloaded on 7 Dec 2026; the
pages change over time, so the committed excerpt and its hash are the reference, not the URL.

## What was edited

- HTML pages: tags removed, whitespace collapsed; only whole sentences or table rows kept;
  no wording changed. Table cells joined with ` | `, one row per line.
- S7 (two-column PDF table): the cells of each row were re-joined in column order under the
  table's own column names (Description, Sources, Standards or Guidelines, Health Effects,
  Control Measures); hyphenation and line breaks removed. The CO "Health Effects" cell was
  left out.
- S3, S8: the sites refused automated download; a web-fetch tool returned the sentences,
  which were copied as returned. They must be compared with the live pages by a person before
  the extraction is frozen (open decision in the design note).

## Not used

- **Manufacturer manuals** (thermostats, ventilation fans): not searched in depth. Manuals
  are normally copyrighted with no licence to redistribute, so none is stored and none is in
  the set. If the study wants one, the plan is to store only its URL and the SHA-256 of the
  PDF and let each person fetch it locally (decision for Hamdan).
- **ASHRAE 55 / 62.1, ISO, WHO housing guidelines**: not free to redistribute or under
  licences with conditions (WHO: CC BY-NC-SA 3.0 IGO); left out to keep the set to public
  domain texts.
- **State agency pages** (e.g. Massachusetts DPH 800 ppm CO2 guidance): state works are not
  automatically public domain.
