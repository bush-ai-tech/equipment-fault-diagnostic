# Evaluation results

Held-out seeds 1000+ (10 runs per fault type; thresholds tuned on seeds 0-19 only).
Each run: 600 s of 1 Hz telemetry, fault onset at a random time between 200 s and 330 s,
ramp 60-200 s, severity 0.4-1.0 of full effect. Normal runs include ambient drift and load changes.

| Metric | Result |
|---|---|
| Faults detected (after onset) | 129/130 (99%) |
| Correct fault ranked first | 127/130 (98%) |
| Correct fault in top 3 | 127/130 (98%) |
| Mild faults (severity < 0.7) ranked first | 37/39 (95%) |
| False alarms on normal runs | 2/90 (2%) |
| Alarms raised before the fault started | 0 |
| Detection delay after onset, median / p90 | 21 s / 44 s |
| Onset to diagnosis shown to operator, median | 61 s (detection + 40 s evidence window) |

## Per fault

| Fault | Runs | Detected | Ranked first |
|---|---|---|---|
| drum_baghouse_clog | 10 | 10 | 10 |
| drum_burner_fault | 10 | 9 | 9 |
| drum_trunnion_wear | 10 | 10 | 10 |
| gen_cooling_failure | 10 | 10 | 10 |
| gen_injector_fault | 10 | 10 | 8 |
| gen_low_oil_pressure | 10 | 10 | 10 |
| pump_bearing_wear | 10 | 10 | 10 |
| pump_cavitation | 10 | 10 | 10 |
| pump_discharge_blockage | 10 | 10 | 10 |
| pump_seal_leak | 10 | 10 | 10 |
| sensor_stuck (asphalt_drum) | 10 | 10 | 10 |
| sensor_stuck (generator) | 10 | 10 | 10 |
| sensor_stuck (pump) | 10 | 10 | 10 |

## Misses and misdiagnoses

| Fault | Seed | Severity | Detected | Ranked first |
|---|---|---|---|---|
| gen_injector_fault (generator) | 1000 | 0.59 | yes | - |
| gen_injector_fault (generator) | 1001 | 0.52 | yes | - |
| drum_burner_fault (asphalt_drum) | 1008 | 0.96 | no | - |
