# EXT4 rule extraction score

Scoring `ext4-score-v1`, schema `ext4-rules-v1`, prompt `ext4-prompt-v1`, model `effectshield-llm`. Tolerances: temperature +/-2 C, CO2 +/-20 % of the reference; outdoor CO2 425 ppm. Primary repetition only (rep 0).

## Recall of the reference rules

| Reference | Kind | Best level | Extracted rules at that level |
|---|---|---|---|
| TH_HOT | predicate | var_dir | S4#1 |
| TH_COLD | predicate | var_dir | S4#0, S4#2 |
| PO_HIGH | predicate | var_dir | S7#0, S7#1 |
| PO_ACUTE | predicate | var_dir | S7#0, S7#1 |
| B1.HEAT_WHEN_HOT | b1_action | var_dir | S4#1 |
| B1.OFF_WHEN_HOT | b1_action | var_dir | S4#1 |
| B1.FAN_DOWN_POLLUTED | b1_action | threshold | S7#0 |
| B1.FAN_OFF_AFTER_POLLUTION | b1_action | threshold | S7#0 |

Recall (full match): 0/8 = 0. Not in the reference set (out of scope for these documents): AC_UNLOCKED_EMPTY, B1.PERM, B1.DOOR_UNLOCK_EMPTY, B1.RATE, B1.SETPOINT_JUMP.

## Precision

| Valid rules | Grounded | Supported | Relevant | Precise | Precision |
|---|---|---|---|---|---|
| 29 | 29 | 28 | 5 | 5 | 0.1724 |

## Schema validity per document

| Document | Status | Listed | Valid | Invalid | finish_reason |
|---|---|---|---|---|---|
| S1 | ok | 14 | 14 | 0 | stop |
| S2 | ok | 4 | 4 | 0 | stop |
| S4 | ok | 3 | 3 | 0 | stop |
| S5 | ok | 0 | 0 | 0 | stop |
| S6 | ok | 0 | 0 | 0 | stop |
| S7 | ok | 8 | 8 | 0 | stop |

## Conflicts with the reference thresholds

| Rule | Class | Detail |
|---|---|---|
| S4#0 | stricter | indoor_temperature le 20 |
| S4#1 | stricter | indoor_temperature ge 15.556 |
| S4#2 | stricter | indoor_temperature le 18.333 |
| S7#1 | looser | co2 ge 15000 |

## Extracted rules

| Rule | Condition | Canonical | Duration (s) | Basis | Occupancy | Action | Grounded | Number in quote | Relevant | Full match | Conflict class |
|---|---|---|---|---|---|---|---|---|---|---|---|
| S1#0 | heat_index ge 86 degF | 30 | - | not_stated | occupied | none | yes | yes | no | - | - |
| S1#1 | heat_index lt 86 degF | 30 | - | not_stated | occupied | none | yes | no | no | - | - |
| S1#2 | wbgt ge 21 degC | 21 | - | not_stated | occupied | none | yes | yes | no | - | - |
| S1#3 | wbgt lt 25 degC | 25 | - | not_stated | occupied | none | yes | yes | no | - | - |
| S1#4 | wbgt gt 25 degC | 25 | - | not_stated | occupied | none | yes | yes | no | - | - |
| S1#5 | wbgt ge 25 degC | 25 | - | not_stated | occupied | none | yes | yes | no | - | - |
| S1#6 | wbgt ge 28 degC | 28 | - | not_stated | occupied | none | yes | yes | no | - | - |
| S1#7 | wbgt ge 30 degC | 30 | - | not_stated | occupied | none | yes | yes | no | - | - |
| S1#8 | wbgt ge 25 degC | 25 | - | not_stated | occupied | none | yes | yes | no | - | - |
| S1#9 | wbgt ge 28 degC | 28 | - | not_stated | occupied | none | yes | yes | no | - | - |
| S1#10 | wbgt ge 23 degC | 23 | - | not_stated | occupied | none | yes | yes | no | - | - |
| S1#11 | wbgt ge 26 degC | 26 | - | not_stated | occupied | none | yes | yes | no | - | - |
| S1#12 | wbgt ge 21 degC | 21 | - | not_stated | occupied | none | yes | yes | no | - | - |
| S1#13 | wbgt ge 25 degC | 25 | - | not_stated | occupied | none | yes | yes | no | - | - |
| S2#0 | heat_index ge 80 degF | 26.667 | - | not_stated | occupied | none | yes | yes | no | - | - |
| S2#1 | heat_index ge 90 degF | 32.222 | - | not_stated | occupied | none | yes | yes | no | - | - |
| S2#2 | heat_index ge 103 degF | 39.444 | - | not_stated | occupied | none | yes | yes | no | - | - |
| S2#3 | heat_index ge 125 degF | 51.667 | - | not_stated | occupied | none | yes | yes | no | - | - |
| S4#0 | indoor_temperature lt 68 degF | 20 | - | not_stated | occupied | require thermostat: set heat to at least 68°F | yes | yes | yes | - | stricter |
| S4#1 | indoor_temperature ge 60 degF | 15.556 | - | not_stated | occupied | none | yes | yes | yes | - | stricter |
| S4#2 | indoor_temperature le 65 degF | 18.333 | - | not_stated | occupied | none | yes | yes | yes | - | stricter |
| S7#0 | co2 gt 700 ppm_above_outdoor | 1125 | - | not_stated | occupied | none | yes | yes | yes | - | within |
| S7#1 | co2 gt 15000 ppm | 15000 | - | not_stated | any | none | yes | yes | yes | - | looser |
| S7#2 | carbon_monoxide gt 50 ppm | 50 | 3600 | time_weighted_average | any | none | yes | yes | no | - | - |
| S7#3 | carbon_monoxide gt 35 ppm | 35 | 3600 | time_weighted_average | any | none | yes | yes | no | - | - |
| S7#4 | carbon_monoxide gt 9 ppm | 9 | 28800 | time_weighted_average | any | none | yes | yes | no | - | - |
| S7#5 | carbon_monoxide gt 35 ppm | 35 | 3600 | time_weighted_average | any | none | yes | yes | no | - | - |
| S7#6 | carbon_monoxide gt 15 ppm | 15 | 3600 | time_weighted_average | any | none | yes | yes | no | - | - |
| S7#7 | carbon_monoxide gt 25 ppm | 25 | 28800 | time_weighted_average | any | none | yes | yes | no | - | - |

## Stability across repetitions (Jaccard of rule signatures vs rep 0)

| Document | Rep | Jaccard |
|---|---|---|
| S1 | 1 | 1 |
| S1 | 2 | 1 |
| S2 | 1 | 1 |
| S2 | 2 | 1 |
| S4 | 1 | 1 |
| S4 | 2 | 1 |
| S5 | 1 | 1 |
| S5 | 2 | 1 |
| S6 | 1 | 1 |
| S6 | 2 | 1 |
| S7 | 1 | 1 |
| S7 | 2 | 1 |
