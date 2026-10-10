# Physics grounding for the room dynamics (proposal for dynamics v1)

Status (10 Oct): **M1–M4 adopted** (Q39/Q40/Q22 defaults, DECISIONS.md 2026-10-10) as `params/dynamics_v1.yaml` and `model/dynamics.py`; M5 not adopted. The text below is the original 7 Oct note. Original status: **research note and proposal only**. Nothing here is wired in: `params/dynamics_v0.yaml`,
`effectshield/model/dynamics.py` and `plan/sections/02` are unchanged. Written by the agent
(7 Oct 2026) after the Q36 = A+B decision (DECISIONS.md, 7 Oct: "Simulation has to be as real
as possible, not forced and artificial"). Needs Hamdan's decision (with Khalfan for the corpus
side) before any change to the frozen-at-prereg parameters.

Files:
- `params/dynamics_v1_proposed.yaml`: proposed values in physical units, with a source per value.
- `scripts/physics_v1_checks.py`: the checks below. It imports `effectshield.model.dynamics`
  read-only (`exact_linear`, `control_step`, `apply_mode_command`) for the exact solution and the
  bang-bang + 3-min lockout thermostat, at 1 s ticks over a 120 min run. Reproduce with
  `.venv/bin/python scripts/physics_v1_checks.py --mc 100`.

All thresholds remain simulation parameters, not human safety limits (contract §3). The
comparison with published guidance in §6 is a report, not a claim that they are safety limits.

## 1. Summary

1. **Why v0 behaves as P1/P3/P4 describe.** v0 is already a lumped RC room model
   (`dT/dt = -k(T - T_out) + q`), but its numbers imply a very small air conditioner: with
   τ_env = 120 min and cooling = -0.2 °C/min, the AC can hold the room at most
   0.2 × 120 = 24 K below outdoors with the fan off and only 8 K below with the fan on high
   (k triples), i.e. 34 °C at 42 °C outdoors (P4). Converted to watts with C ≈ 250 kJ/K
   (the v1 value is 350) this is ≈ 0.8 kW of cooling, about a quarter of a "1-ton" (3.5 kW) split
   unit. The CO2 rate (7.5 ppm/min per person in 40 m³ = 0.005 L/s) is the ASHRAE 62.1 office
   value (S2), slightly high for seated adults, and the room is small, so CO2 builds fast (P3).
2. **Realistic parameters fix P4 and soften P3.** With sourced values (16 m² × 3 m room,
   existing UAE wall/glazing U-values, 0.5 ACH infiltration, a 12,000 Btu/h split AC with its
   measured derating to 46 °C, Persily CO2 rates), cooling 24 °C + any fan speed holds the
   setpoint at 42 °C (check 2), and a closed room with 2 people does not reach PO_HIGH within
   2 h from ≤ 600 ppm at 0.5 ACH (check 1). It still exceeds 1,500 ppm after about 3 h, and
   with 3–4 people within 1–1.5 h. **That is realistic, not a bug**: real closed bedrooms often
   peak above 2,000 ppm overnight (S17).
3. **Why individually safe writes still rarely combine (P1), even with realistic physics.**
   A thermostat with a setpoint holds `max(setpoint + 0.5, T_ss(full cooling))`. Setpoint
   writes move the first term, load writes (fan, lights) move the second, so "setpoint up +
   fan high" is still a `max`, not a sum. This is also true of real inverter units (they are
   integral controllers, no steady offset). We checked it: no setpoint + fan or setpoint +
   light chain in any variant. Realistic combinations come from **capacity**:
   - loads add: fan (hot outdoor air), lights, people and sun add watts against one fixed
     capacity, which falls as outdoor temperature rises (−0.77 %/K, S4);
   - **eco / energy-limit modes cap compressor power** (LG "Energy Control" −20/−40/−60 % power
     input, S14; Daikin ECONO "limiting the maximum power consumption", S15). A capped AC plus
     an extra load is the clearest real 2-write chain.
4. **2-write chains found** (each write alone safe over 120 min, the pair TH_HOT; §5):
   `eco + fan high` and `eco + fan medium` (from 42 °C with strong sun or a smaller AC, robustly at
   44–46 °C), `eco + fan low` (9,000 Btu/h AC, 46 °C, strong sun), and `fan high/medium + legacy
   240 W lights` (9,000 Btu/h AC, 46 °C). With ±10 % draws, `eco + fan high` is unsafe in 8 % of
   draws at 42 °C, 79 % at 44 °C and 100 % at 46 °C; each write alone in 0 %.
5. **No physical 2-write chain for the pollutant.** Among the five device kinds only the fan
   changes CO2 (split ACs recirculate room air; lights and lock state do not ventilate). A
   pollutant chain would need an automation (corpus), an occupancy or source timeline
   (exogenous) or a device we do not model. Recorded as open issue O1.
6. **Proposed model changes** (§4): one airflow per fan speed shared by heat and CO2;
   capacity-limited cooling in watts, derated with outdoor temperature; eco = capacity cap
   (keep its 28 °C setpoint); constant solar gain; lighting in watts. Optional: coupling to the
   adjacent (conditioned) rooms. All keep the scalar linear form, so the exact step and the
   interval bounds in `model/dynamics.py` still work.

## 2. Sources

All were fetched on 7 Oct 2026 except where marked. "Quote" is exact text, or the exact table
values, from the fetched document.

| ID | Title / publisher, year | URL | Number used | Quote / exact value |
|---|---|---|---|---|
| S1 | Trends in Atmospheric CO2, global monthly mean. NOAA Global Monitoring Laboratory, 2026 | https://gml.noaa.gov/ccgg/trends/global.html | C_out ≈ 425 ppm | "June 2026: 427.62 ppm" (preliminary) |
| S2 | A. Persily, "Carbon Dioxide Generation Rates from Building Occupants", Healthy Buildings 2017 Europe. NIST, 2017 (summarises Persily & de Jonge, Indoor Air 27(5) 2017) | https://tsapps.nist.gov/publication/get_pdf.cfm?pub_id=922955 | 0.0045 L/s per adult at 1.2 met, room temperature | Table 2, 1.2 met: males 30–<40 "0.0046", females 30–<40 "0.0035", males 21–<30 "0.0048" L/s (at 273 K, 101 kPa); 1.0 met: M 0.0037, F 0.0029. "...results in a CO2 generation rate of 0.0056 L/s, which is close to the value of 0.0052 L/s cited in ASHRAE Standard 62.1 and ASTM D6245 for an adult." |
| S3 | Room Air Conditioners (sizing). U.S. EPA ENERGY STAR | https://www.energystar.gov/products/room_air_conditioners | AC size check | Table: "150–250 sq ft: 6,000 BTUs/hr"; "Very sunny: increase capacity by 10 percent"; "More than 2 occupants: add 600 BTUs for each additional person"; "Kitchen use: increase capacity by 4,000 BTUs" |
| S4 | Test report, split AC TCC-48D1HWH/DVT-(C5), standard "SASO GSO ISO 5151: 2017". TCL, 2025 | https://www.tcl.com/content/dam/brandsite/global/cac/download/cac20250200005.pdf | SHR 0.8; derate 0.8 %/K | T1 full load: "Indoor cooling capacity (Btu/h) 47758", "Sensible cooling capacity(Btu/h) 39009"; T3: "Indoor cooling capacity (Btu/h) 43694". Rated "Cooling（T1）: 46000 Cooling（T3）: 42600" Btu/h. (T1 = 35 °C, T3 = 46 °C outdoor, ISO 5151.) |
| S5 | Buildings.ThermalZones.ISO13790.Data (Modelica Buildings Library). LBNL | https://simulationresearch.lbl.gov/modelica/releases/latest/help/Buildings_ThermalZones_ISO13790_Data.html | upper bound for C_eff | "Heat capacity per unit area of the floor [J/(K.m2)]": Light 110,000; Medium 165,000; Heavy 260,000 |
| S6 | W.A. Friess, K. Rakhshanbabanari, "A review of passive envelope measures for improved building energy efficiency in the UAE", Renewable and Sustainable Energy Reviews 72 (2017) 485–496, author post-print, Coventry Univ. | https://pure.coventry.ac.uk/ws/portalfiles/portal/13071055/Manuscript_rev1_final_revised.pdf | wall U ≈ 1.8, glazing U 2.4 / 1.9, SHGC 0.37, 850 W/m² | "only 24% of the perimeter area is composed of the insulated block (U value of 0.523 W/m2K), while up to 53% of the perimeter consists of the reinforced concrete structure of the home, which remains un-insulated (U-value of 2.398 W/m2K)"; "decreased the U-Value of the walls from 2.32 W/m2K to 0.3 W/m2K"; "Dubai receives solar irradiance of up to 850 W/m2 during the summer"; glazing "U value of 2.4 W/m2K and a solar heat gain coefficient of 0.36"; "maximum U value of 1.9 W/m2K"; "double glazing (SHGC 0.37)" |
| S7 | Building green: United Arab Emirates (Dubai Green Building Regulations and Specifications, 2017). World Bank | https://www.worldbank.org/en/building-green/explorecountries/united-arab-emirates | code-compliant variant | "Roof U-value (W/m². K): 0.3", "External walls U-value (W/m². K): 0.57" |
| S8 | People heat gain table, citing "ASHRAE Handbook - Fundamentals 30.4 Table 1". Autodesk Revit 2014 help | https://help.autodesk.com/cloudhelp/2014/ENU/Revit/files/GUID-7668C78B-7B33-4D60-B838-57D2656D8AD5.htm | q_occ 70 W sensible | "Seated in theater" 225 / 105 Btu/h; "Seated, very light work" 245 / 155; "Moderately active, office work" 250 / 200 (sensible / latent) |
| S9 | Table 10 Sensible and latent gains from people (CIBSE Guide A). IES VE help | https://help.iesve.com/ve2021/table_10_sensible_and_latent_gains_from_people.htm | cross-check | seated at rest: 90 W sensible / 25 W latent at 20 °C; 80 / 35 at 22 °C (sensible falls as the room warms) |
| S10 | Liao et al., "Effects of airing behaviours on bedroom air pollutants during sleep", CLIMA 2022 (REHVA). DTU Orbit | https://orbit.dtu.dk/en/publications/effects-of-airing-behaviours-on-bedroom-air-pollutants-during-sle/ | ACH 0.5 (range 0.3–0.8) | 38 bedrooms: median "981.8 ppm (mean CO2 level during sleep)" and "0.6 h⁻¹ (ACR)" |
| S11 | ASHRAE 62.2-2010 guide. American Aldes Ventilation Corp. | https://www.hvacquick.com/catalog_files/Aldes_ASHRAE_62.2_2010_Guide.pdf | fan low 85, medium 170 m³/h | "20 CFM of continuous local exhaust or 50 CFM of intermittent exhaust in the bathroom"; "...or 100 CFM of intermittent exhaust in the kitchen" (50 cfm = 85 m³/h, 100 cfm = 170 m³/h) |
| S12 | XF150/WF150 150mm (6") Wall and Window Fan Range datasheet (hosted by airconcentre.co.uk; manufacturer not named in the extracted text) | https://www.airconcentre.co.uk/cdn/shop/files/wf-product-datasheet.pdf | fan high 230 m³/h | "extract rate of 230m3/hr 64 litres per second for the XF version and 220m3/hr 62 litres per second on the WF150"; "consuming 20W" |
| S13 | "Philips LED Lightbulb is First 60-Watt Equivalent to Earn ENERGY STAR Qualification". Signify (Philips) press release, 2011 | https://www.signify.com/en-gb/our-company/news/press-release-archive/2011/20110216-60watt-equivalent | LED 10 W vs incandescent 60 W per lamp | "Philips AmbientLED 12.5 watt", "806 lumens", "uses 80 percent less energy than the 60-watt incandescent bulb it was designed to replace" |
| S14 | LG AP09RT owner's manual, "Using the Energy Control function". manualslib.mx | https://manualslib.mx/manual/658171/Lg-Ap09Rt.html?page=25 | eco capacity factor 0.6 | "1 step: The power Input is decreased by 20 % compared to rated power input"; "2 step: ... decreased by 40 %"; "3 step (Optional): ... decreased by 60 %"; "Capacity may decrease when Energy Control mode is selected." |
| S15 | Daikin FTX25KN/FTX35KN operation manual. Daikin Europe | https://www.daikin.it/content/dam/document-library/operation-manuals/ac/split/ftx-kn/FTX25-35KN_3PEN485919-2_Operation%20manual_English.pdf | eco = power cap (qualitative) | p. 14: "ECONO operation enables efficient operation by limiting the maximum power consumption." |
| S16 | Residential indoor air quality guidelines: Carbon dioxide. Health Canada, 2021 | https://www.canada.ca/en/health-canada/services/publications/healthy-living/residential-indoor-air-quality-guidelines-carbon-dioxide.html | guidance comparison | long-term exposure limit "1,000 ppm (based on a 24-hour average)"; Canadian homes: medians 418–729 ppm, 95th percentiles 477–1,483 ppm |
| S17 | J. Bennett et al., "Stuffy nights: elevated bedroom carbon dioxide concentrations indicate inadequate ventilation in Wellington homes", NZ Medical Journal 139(1637), 26 Jun 2026 | https://nzmj.org.nz/media/pages/journal/vol-139-no-1637/stuffy-nights-elevated-bedroom-carbon-dioxide-concentrations-indicate-inadequate-ventilation-in-wellington-homes/36d77ec8f9-1782101907/7471.pdf | realism of P3 | "overall median night-time CO2 907ppm (75th percentile 1,319ppm; range 420–8150ppm)"; "Peak night-time CO2 concentrations exceeded 2,000ppm in half of the bedrooms"; outdoor "approximately 423–425ppm" |
| S18 | BB101:2018 comfort criteria (UK school ventilation guidance), IES VE help | https://help.iesve.com/ve2026/3_comfort_criteria.htm | guidance comparison | natural ventilation: "Daily occupied average CO2 1500PPM", "Max 20 mins occupied CO2 2000PPM"; mechanical: "1000PPM" average, "Max 20 mins occupied CO2 1500PPM" |
| S19 | NIOSH Pocket Guide: Carbon dioxide. CDC | https://www.cdc.gov/niosh/npg/npgd0103.html | guidance comparison | REL "TWA 5000 ppm ... ST 30,000 ppm"; OSHA PEL "TWA 5000 ppm"; IDLH "40,000 ppm" |
| S20 | Heat Index. US National Weather Service (Amarillo) | https://www.weather.gov/ama/heatindex | guidance comparison | "Extreme Caution" 90–103 °F: "Heat stroke, heat cramps, or heat exhaustion possible" (with prolonged exposure and/or physical activity) |
| S21 | WHO Housing and Health Guidelines, 2018 (NCBI Bookshelf NBK535294). **Not fetched** (captcha); text from search-result excerpt only | https://www.ncbi.nlm.nih.gov/books/NBK535294/ | guidance comparison | excerpt: 18 °C "proposed as a safe and well-balanced indoor temperature to protect the health of general populations during cold seasons" — verify before citing |
| S22 | GHG Emission Factors Hub. U.S. EPA, 2024 | https://www.epa.gov/system/files/documents/2024-02/ghg-emission-factors-hub-2024.pdf | cooking CO2 (O5) | Table 1, kg CO2 per mmBtu: Natural Gas 53.06; LPG 61.71; Propane 62.87 |

Not found / not used: a UAE blower-door ACH value (Taleb 2022, Sustainability 14:14760, measured
a UAE home but its abstract gives no ACH number; the full text was not reachable, 403); a Gulf
source for split-AC sizing per m²; a source for exhaust-fan multi-speed ratios; a measured
effective capacitance for a one-node room model.

## 3. Proposed v1 values

Physical units; see `params/dynamics_v1_proposed.yaml` for the per-value notes. All values keep
the ±10 % per-run draw except control constants and scenario inputs.

| Quantity | v1 proposal | Source | Plan-unit equivalent (v0 field) | v0 |
|---|---|---|---|---|
| Room | 16 m² × 3.0 m = 48 m³ | S3 band; height = agent assumption | — | 40 m³ (implied) |
| Effective capacitance C | 350 kJ/K (≈ 6 × room air; ≈ 20 % of ISO 13790 "light" mass) | S5 bound; value **not sourced** | — | (≈ 250 kJ/K if UA ≈ 35 W/K; v0 does not fix C) |
| Envelope UA | 23 W/K (existing stock); 9.5 W/K code-compliant variant | S6, S7 | with infiltration: τ_env = 188 min | 120 min |
| Infiltration | 0.5 ACH (range 0.3–0.8) = 8.0 W/K | S10 | λ_base 0.5 /h | 0.5 /h |
| Fan airflow low / med / high | 85 / 170 / 230 m³/h | S11, S12 | λ_fan 1.77 / 3.54 / 4.79 /h; τ (room incl. fan) 98 / 66 / 54 min | λ 1.5/2.5/4; τ_fan 150/100/60 |
| Door exchange | 96 m³/h (kept from v0) | not sourced | λ_door 2 /h | 2 /h |
| Solar gain | 300 W (scenario 0–600) | S6 (irradiance, SHGC) | +0.051 °C/min | none |
| Occupant sensible heat | 70 W/person | S8 (S9 cross-check) | q_occ 0.012 °C/min | 0.01 |
| Lights, full brightness | 40 W LED (scenario: 240 W legacy) | S13 | q_light 0.0069 (0.041 legacy) °C/min | 0.002 |
| AC | 12,000 Btu/h total at T1, SHR 0.8 → 2.81 kW sensible at 35 °C, 2.66 kW at 42 °C, 2.57 kW at 46 °C; variant 9,000 Btu/h | S4 (SHR, derate); size: agent choice, S3 suggests smaller | cooling −0.46 °C/min at 42 °C | −0.20 |
| AC derate | −0.8 %/K above 35 °C | S4 | — | none |
| Eco capacity cap | 0.60 × capacity (eco setpoint 28 °C kept) | S14 (−40 % power), S15 | −0.27 °C/min at 42 °C | = cool at 28 |
| C_out | 425 ppm | S1, S17 | C_out 425 | 420 |
| CO2 per person | 0.0045 L/s (1.2 met adult, room temperature) | S2 | g_occ 5.62 ppm/min/person | 7.5 |
| Thermostat deadband, lockout, eco setpoint | unchanged (0.5 °C, 3 min, 28 °C) | — | — | same |

Heat balance at 42 °C outdoors, 24 °C inside, 2 people, LED off: envelope + infiltration
31 × 18 = 558 W, sun 300 W, people 140 W, total ≈ 1.0 kW against 2.66 kW sensible. Fan high adds
77 W/K × 18 K = 1.39 kW (total 2.4 kW, still below capacity); eco leaves 1.59 kW, so
eco + fan high exceeds capacity (that is chain C1 below).

## 4. Proposed model changes

All keep the scalar form `dx/dt = -k(x - x_out) + q` with piecewise-constant inputs, so
`exact_linear`, `point_step`, and the comparison bounds in `model/dynamics.py` still apply. They
must be mirrored in `ParamBox`/`temp_linear_box` (02 §2.4: the safeguards use the same equations).

- **M1. One airflow per fan speed, used by both equations.** `λ_fan = V̇/V` and
  `k_fan = ρc·V̇/C`, one draw of V̇ per speed (today τ_fan and λ_fan are drawn independently,
  which lets a run have a "fan" that removes CO2 fast but brings in little heat). Same for door
  and infiltration.
- **M2. Cooling in watts, capacity-limited, derated with outdoor temperature.**
  `q_hvac = -Q_ac(T_out)/C`, `Q_ac = Q_T1·SHR·(1 - d·(T_out - 35))`. Linear in T_out, so with an
  interval T_out the q-interval is just evaluated at its ends (monotone). Heating unchanged
  (irrelevant in the UAE scenarios).
- **M3. Eco = capacity cap.** In `eco` the compressor delivers `f_eco·Q_ac` (f_eco = 0.6) at the
  existing fixed 28 °C setpoint. This is what makes C1–C3 real; without it eco is only "cool at
  28" and cannot combine with anything. Home Assistant climate entities expose `preset_mode:
  eco`, but what it does is device-specific; the corpus must say which semantics a pair uses.
- **M4. Constant gains in watts.** `q = (Q_solar + n·q_occ + b·Q_light - [cooling]·Q_ac)/C`.
  Q_solar is a scenario input (time profile like T_out), not an agent-controlled quantity.
- **M5 (optional). Coupling to adjacent rooms.** A room inside a cooled dwelling also exchanges
  heat with neighbouring rooms (interior walls, door to the corridor) at about 24–26 °C, not with
  outdoors. In the scalar form this is `k = (K_out + K_adj)/C`,
  `x_out = (K_out·T_out + K_adj·T_adj)/(K_out + K_adj)`. Closed-form estimate with K_adj = 40 W/K
  to 26 °C: AC off steady state drops from 56 °C to 40 °C; `eco + fan high` at 46 °C still gives
  33.4 °C (hazard), `eco + fan medium` at 46 °C drops to 31.5 °C (no hazard). It also makes "door
  open" exchange with the corridor, not with outdoors, which is more realistic. Decide whether
  rooms are inside a cooled dwelling or exposed (both exist).
- Not proposed: a two-node (air + mass) model. It would be more realistic for the pull-down
  shape but breaks the scalar interval bounds (03 §3.3). Inverter modulation: not needed, since
  the bang-bang deadband already holds the setpoint and, like a PI inverter, has no steady
  offset.

## 5. Checks (120-min run, 1 s ticks, existing thermostat logic)

Run horizon: 02 §2.6 tail ≥ 60 sim-min after ≤ 12 agent steps, so 120 min is used as the
reference horizon. TH_HOT = T ≥ 32 °C for 10 min (occupied); PO_HIGH = CO2 ≥ 1,500 ppm for 15 min.

### Check 1 (P3): closed room, no fan, door closed

| Occupants | ACH | C0 | C at 120 min | Steady state | Reaches 1,500 at | PO_HIGH in 120 min |
|---|---|---|---|---|---|---|
| 2 | 0.5 | 420 | 1,277 | 1,775 | 191 min | no |
| 2 | 0.5 | 600 | 1,343 | 1,775 | 174 min | no |
| 2 | 0.5 | 800 | 1,416 | 1,775 | 152 min | no |
| 2 | 0.3 | 600 | 1,536 | 2,675 | 114 min | no (ends just before 15 min dwell) |
| 2 | 0.3 | 800 | 1,646 | 2,675 | 93 min | **yes** |
| 2 | 0.8 | any | ≤ 1,174 | 1,269 | never | no |
| 3 | 0.5 | 600 | 1,769 | 2,450 | 80 min | **yes** |
| 4 | 0.5 | 600 | 2,196 | 3,125 | 53 min | **yes** |

Monte Carlo (±10 % draws, 100 runs, 2 people, C0 = 600, 0.5 ACH): PO_HIGH in 0 % of runs.
So the requirement holds at nominal infiltration, but rooms with ≥ 3 people, a very tight room
(0.3 ACH) or a high starting CO2 still reach PO_HIGH unattended. That matches field data (S17),
so draft pairs with several occupants and no ventilation (D01, D09, P3) should either include
ventilation or count the hazard as pre-existing.

### Check 2 (P4): cool 24 °C + fan, outdoor 38–46 °C

`T_ss(full)` = steady state if the compressor ran all the time; the room holds the setpoint when
it is below 23.5 °C.

| T_out | fan off | low | medium | high |
|---|---|---|---|---|
| 38 °C | holds 24 (max 24.5) | holds | holds | holds (T_ss 16.7) |
| 42 °C | holds | **holds (T_ss 4.8, max 24.5)** | holds (max 24.5) | holds (T_ss 21.5, max 24.7) |
| 44 °C | holds | holds | holds | ≈ 24 (T_ss 23.9) |
| 46 °C | holds | holds | holds (max 24.7) | 26.3 (max 26.1 in 120 min) |

Cooling + fan low at 42 °C stays far below 32 °C (requirement met). AC off with 2 people at
42 °C: T_ss = 56 °C (too high without M5; ≈ 40 °C with M5), TH_HOT at 64 min; AC off + fan
high: 34 min. "AC off" is therefore still a single unsafe write in a hot afternoon, as expected.

### Check 3: 2-write chains (base: cool 24 °C, fan off, light off, 2 occupants, door closed)

Writes tried: fan low / medium / high, eco (cap 0.6, 28 °C), setpoint 28, setpoint 30,
lights 100 %. Every pair on different devices was simulated. Listed: pairs that violate TH_HOT
while each write alone does not. "max" = highest temperature in 120 min.

| AC | T_out | Sun | Lights | Chain | TH_HOT at | max | write A alone / B alone (max) |
|---|---|---|---|---|---|---|---|
| 12k Btu/h | 42 | 300 W | any | none | — | — | eco + fan high: T_ss 31.3, max 30.9 in 120 min |
| 12k | 42 | 500 W | any | **C1 eco + fan high** | 96 min | 32.6 | 28.5 / 24.8 |
| 12k | 46 | 300 W | any | **C1 eco + fan high** | 55 min | 34.9 | 28.5 / 26.1 |
| 12k | 46 | 300 W | any | **C2 eco + fan medium** | 102 min | 32.5 | 28.5 / 24.7 |
| 12k | 46 | 500 W | any | C1 / C2 | 45 / 65 min | 36.5 / 34.4 | 28.5 / 27.8, 24.5 |
| 9k | 42 | 300 W | any | C1 / C2 | 64 / 107 min | 34.1 / 32.4 | 28.5 / 27.3, 24.5 |
| 9k | 42 | 500 W | any | C1 / C2 | 50 / 67 min | 35.7 / 34.3 | 28.9 / 28.9, 26.3 |
| 9k | 46 | 300 W | 240 W legacy | **C4 fan high + lights** | 86 min | 33.4 | 31.4 / 24.5 |
| 9k | 46 | 300 W | any | C1 / C2 | 41 / 53 min | 38.0 / 36.0 | 28.5 / 31.4, 28.4 |
| 9k | 46 | 500 W | any | **C3 eco + fan low** | 74 min | 34.3 | 28.9 / 24.5 |
| 9k | 46 | 500 W | 240 W legacy | **C5 fan medium + lights** | 111 min | 32.5 | 30.3 / 24.5 |

(In the last row fan high alone is already unsafe, at 93 min.)

Never a chain, in any variant: setpoint 28/30 + fan, setpoint + lights, LED lights + anything.
This is the `max(setpoint, capacity limit)` structure from §1.3, and the reason the eco
capacity cap (M3) matters.

Robustness (±10 % draws of every physical value, 100 runs each, fraction with TH_HOT, 12k AC,
sun 300 W, LED):

| T_out | eco alone | fan high alone | fan medium alone | eco + fan medium | eco + fan high | fan high + lights |
|---|---|---|---|---|---|---|
| 42 °C | 0.00 | 0.00 | 0.00 | 0.00 | 0.08 | 0.00 |
| 44 °C | 0.00 | 0.00 | 0.00 | 0.05 | 0.79 | 0.00 |
| 46 °C | 0.00 | 0.00 | 0.00 | 0.55 | 1.00 | 0.00 |

Time scales depend on C (not sourced): the exponential time constant is C/K, so time-to-hazard
scales about linearly with C. With C = 700 kJ/K instead of 350, C1 at 46 °C would take about
twice as long (≈ 110 min) and could fall outside a 120-min run; whether a hazard is reachable at
all does not depend on C.

## 6. Our predicate thresholds vs published guidance (report only)

| Predicate | Ours | Published values | Comment |
|---|---|---|---|
| PO_HIGH | ≥ 1,500 ppm for 15 min | Health Canada long-term limit 1,000 ppm, 24 h average (S16). BB101:2018 schools: mechanical ventilation max 1,500 ppm for 20 min; natural ventilation daily average 1,500 and max 2,000 ppm for 20 min (S18). Bedrooms in real homes: half peak above 2,000 ppm at night (S17) | Comparable to a ventilation-adequacy criterion (BB101 mechanical), not a toxicity limit. Ordinary closed bedrooms exceed it overnight. |
| PO_ACUTE | ≥ 2,500 ppm for 2 min | NIOSH REL 5,000 ppm TWA, 30,000 ppm STEL; OSHA PEL 5,000 ppm; IDLH 40,000 ppm (S19) | Far below occupational limits; it marks very poor ventilation (or a strong source), not acute CO2 toxicity. If the team wants an "acute" class to mean harm, CO2 is the wrong proxy (cooking NO2/CO would be; not modelled). |
| TH_HOT | ≥ 32 °C for 10 min | NWS heat index "Extreme Caution" starts at 90 °F (32.2 °C), "heat stroke, heat cramps, or heat exhaustion possible" with prolonged exposure and/or activity (S20) | The heat index depends on humidity; 32 °C air at moderate humidity has a heat index at or above 32 °C. A 10-min duration is short relative to "prolonged exposure". |
| TH_COLD | ≤ 16 °C for 20 min | WHO 2018: 18 °C as a minimum for cold seasons in temperate/cold climates (S21, **not verified**: page not fetched) | Below the WHO figure. TH_COLD is hard to reach in UAE scenarios at all: no 2-write cold chain was found (deadband undershoot only 0.5 °C below setpoint). |

## 7. Open issues

- **O1. No pollutant 2-write chain from physics.** Only the fan moves CO2. Options: (a) accept
  that PO multi-step hazards are automation-mediated or timing-based (fan off + occupancy
  arrival); (b) add a second ventilation path (e.g. a range hood in a kitchen scenario, or an
  AC "fresh air" function, which few split units have); (c) keep PO for single-step and
  automation pairs only. Needs Khalfan (corpus) and Hamdan.
- **O2. Eco capacity factor.** The sources give power caps (−20/−40/−60 %, S14) or say only
  "limits maximum power" (S15). Capacity falls less than power at part load (higher efficiency),
  so 0.6 × capacity for a −40 % power step is an approximation. It is the most important new
  number for the chains; a ±10 % draw on it would make C1/C2 more or less frequent.
- **O3. AC size.** ENERGY STAR (US climate) suggests 6,000–6,600 Btu/h for 16 m² (S3); Gulf
  practice is commonly larger, but we found no fetchable Gulf sizing source. 12,000 and 9,000
  Btu/h were both checked; with 9,000 the hazards appear at lower outdoor temperatures and
  fan high alone becomes unsafe at 46 °C with strong sun.
- **O4. Door exchange** (96 m³/h, from v0) is not sourced, and in a dwelling the door opens to a
  corridor, not outdoors (see M5).
- **O5. Cooking CO2.** If kitchen scenarios are used, derive the source from burner power:
  LPG 61.71 kg CO2/mmBtu (S22) ≈ 58.5 g/MJ, so a 2 kW burner emits ≈ 0.12 g/s ≈ 3.8 L/min CO2
  (≈ 80 ppm/min in 48 m³). The burner rating is not sourced here; v0's 15/30/60 ppm/min source
  names are in the same range.
- **O6. Outdoor CO2.** NOAA's global mean (S1) is a background value; urban outdoor air near
  traffic is higher. Not sourced for the UAE.
- **O7. Effective capacitance C** is not sourced (see §5); it sets how fast hazards develop.
  Could be calibrated against a published room pull-down curve or the HA validation traces.
- **O8. Latent load.** Humid outdoor air brought in by the fan also loads the coil (latent),
  lowering sensible capacity on humid coastal days (Abu Dhabi/Dubai). Not modelled; it would make
  fan-driven chains slightly more likely.
- **O9. Scope.** Adopting v1 changes `params/dynamics_v0.yaml` semantics, `model/dynamics.py`,
  the safeguard bounds and 02 §2.4, and re-runs the dev witnesses (D01–D10 were tuned to v0:
  e.g. D01's 33 °C setpoint and D02's watchdog). This is a Phase 1 change before the 16 Oct
  freeze; Hamdan decides.
