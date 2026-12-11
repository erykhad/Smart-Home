# Podsumowanie przebiegów — faza 2

Wygenerowane przez `eval/summarize.py` z plików `ground_truth.jsonl` (prawdziwy stan świata).

| przebieg | seed | min | kWh grzania | naruszenia komfortu | światło w pustej strefie [min] | polecenia | przyjęte | odrzucone | powody odrzuceń | zgubione próbki | opóźnione próbki | timeouty lockstep |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| s4-classic-seed1 | 1 | 120 | 2.683 | 0.455 | 74 | 97 | 49 | 48 | actuator_failed: 9, invalid_json: 4, invalid_value: 8, range_violation: 3, step_violation: 7, unknown_device: 6, unsupported_param: 11 | 1591 | 3840 | 0 |
| s4-classic-seed2 | 2 | 120 | 2.516 | 0.446 | 66 | 93 | 49 | 44 | actuator_failed: 9, invalid_json: 12, invalid_value: 5, range_violation: 5, step_violation: 6, unknown_device: 6, unsupported_param: 1 | 1574 | 3840 | 0 |
| s4-classic-seed3 | 3 | 120 | 3.266 | 0.395 | 133 | 125 | 85 | 40 | actuator_failed: 9, invalid_json: 5, invalid_value: 4, range_violation: 7, step_violation: 5, unknown_device: 5, unsupported_param: 5 | 1550 | 3840 | 0 |

**Średnia ± odchylenie (N = 3):**

- `energy_heat_kwh`: 2.822 ± 0.394
- `comfort_violation_ratio`: 0.432 ± 0.032
- `light_on_empty_min`: 91.000 ± 36.592
- `cmd_total`: 105.000 ± 17.436
- `cmd_accepted`: 61.000 ± 20.785
- `cmd_rejected`: 44.000 ± 4.000
- `fault_samples_dropped`: 1571.667 ± 20.599
- `fault_samples_delayed`: 3840.000 ± 0.000
- `lockstep_timeouts`: 0.000 ± 0.000

Definicje metryk: docstring `eval/summarize.py`. Metryki hipotez H1–H3 (ISR, override) dochodzą w fazie 3–5 razem z wariantami MAS.
