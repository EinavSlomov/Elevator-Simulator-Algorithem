# Benchmark Results, Analysis & Assignment Conclusions (Ex3 Item 12)

> **Submitters / Team Members:**
> - **Einav Shlomov** — GitHub: `EinavSlomov` (`anav12sh@gmail.com`)
> - **Ohad Ben Nun** — GitHub: `ohad-BN` (`ohadbennun25@gmail.com`)

**Date:** 2026-12-03  
**Reproducibility Scripts:** [scripts/generate_deliverables.py](../scripts/generate_deliverables.py) (official 3-tier CSV/JSON/PNG deliverables) & [scripts/generate_m7_benchmarks.py](../scripts/generate_m7_benchmarks.py)  
**Official Deliverables Directory:** [reports/results/README.md](../reports/results/README.md)  
**Machine-Readable Archive:** [m7_benchmark_summary.json](results/m7_benchmark_summary.json)  
**Tuning Archive (M5 & OptimalDD):** [M5_TUNING_REPORT.md](M5_TUNING_REPORT.md) & [scripts/tune_optimal_dd.py](../scripts/tune_optimal_dd.py)

---

## 1. Executive Summary

Across every tested fleet scale (**2, 4, 6, and 8 elevators**) and all **5 NHPP traffic profiles**, `SmartDestinationDispatchAllocator` (`alpha=0.65`, `grouping_bonus_s=1.5`, `overload_penalty_s=120.0`) delivers the lowest Mean Total Service Time $T = W + R$ while preserving **0 unserved requests**:

- On the canonical 4-elevator heavy tower ([configs/default_building.json](../configs/default_building.json), `111` calls, `seed=42`), **`SmartDD` reduces Mean Total Service Time to `67.06 s`**, beating **`SCANLook` (`83.55 s`) by `19.7%`**, **`NearestElevator` (`95.26 s`) by `29.6%`**, and **`FCFS` (`103.40 s`) by `35.1%`**, while cutting capacity overflows from `9–15` down to **`0`**.
- Under saturated **6-elevator extreme** waves (`263` calls, `12` pax / `960 kg`), `Nearest` strands **`23` requests** (`132` overflows) and `SCANLook` incurs `144` overflows at `189.68 s`, whereas `SmartDD` serves **100% (`0` unserved)** at **`122.69 s`** (`-35.3%` vs `SCANLook`) with `24` overflows.
- The **ESP32 Hardware-in-the-Loop (`ESP32 HIL`)** C++17 node executed all scenarios (`2E`, `4E`, `6E`, `8E` + all `5` profiles) with **`0` unserved calls and `0` fallbacks** at `5.43–7.36 ms` mean loopback HTTP RTT across all 9 scenarios (`< 3%` of the `250.0 ms` timeout budget), outperforming `FCFS`, `Nearest`, and `SCANLook` on `4E`, `6E`, `8E`, and peak profiles.

---

## 2. Multi-Fleet Scaling Results (`stress_wave`, `seed=42`)

![Multi-Fleet Mean Total Service Time](figures/fleet_scaling_mean_total_time.svg)

| Fleet | Reqs | Allocator | Unserved | Avg Wait (s) | Avg Ride (s) | Mean Total T (s) | P95 Total (s) | Max Wait (s) | Dist (m) | Stops | Overflows |
|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **2E (`normal`, 180s)** | 36 | `FCFS` | 0 | 33.57 | 25.62 | 59.19 | 122.31 | 153.48 | 416.5 | 44 | 4 |
| | 36 | `Nearest` | 0 | 38.08 | 31.70 | 69.78 | 127.23 | 112.08 | 332.5 | 42 | 2 |
| | 36 | `SCANLook` | 0 | 27.79 | 29.64 | 57.43 | 109.50 | 99.08 | 360.5 | 38 | 5 |
| | 36 | **`SmartDD`** | **0** | **28.09** | **25.50** | **53.59** | **104.23** | **98.43** | **381.5** | **38** | **2** |
| | 36 | `ESP32 HIL` | 0 | 32.09 | 27.50 | 59.59 | 106.41 | 92.63 | 388.5 | 40 | 1 |
| **4E (`heavy`, 300s)** | 111 | `FCFS` | 0 | 65.45 | 37.95 | 103.40 | 188.52 | 247.10 | 1354.5 | 128 | 15 |
| | 111 | `Nearest` | 0 | 57.78 | 37.48 | 95.26 | 168.55 | 220.61 | 1256.5 | 123 | 9 |
| | 111 | `SCANLook` | 0 | 43.26 | 40.29 | 83.55 | 186.74 | 185.15 | 1200.5 | 121 | 13 |
| | 111 | **`SmartDD`** | **0** | **32.97** | **34.09** | **67.06** | **113.41** | **114.14** | **1267.0** | **97** | **0** |
| | 111 | `ESP32 HIL` | 0 | 33.12 | 36.32 | 69.44 | 140.69 | 150.04 | 1267.0 | 111 | 12 |
| **6E (`extreme`, 300s)** | 263 | `FCFS` | 0 | 144.90 | 55.28 | 200.18 | 402.62 | 497.45 | 2803.5 | 305 | 65 |
| | 263 | `Nearest` | 23 | 141.94 | 54.01 | 195.94 | 542.56 | 540.36 | 2677.5 | 271 | 132 |
| | 263 | `SCANLook` | 0 | 136.01 | 53.68 | 189.68 | 447.71 | 523.68 | 2744.0 | 281 | 144 |
| | 263 | **`SmartDD`** | **0** | **78.82** | **43.87** | **122.69** | **238.43** | **272.36** | **2695.0** | **215** | **24** |
| | 263 | `ESP32 HIL` | 0 | 119.62 | 48.44 | 168.05 | 412.19 | 574.30 | 2863.0 | 258 | 68 |
| **8E (`extreme`, 240s)** | 263 | `FCFS` | 0 | 124.41 | 47.79 | 172.20 | 350.89 | 410.84 | 3601.5 | 316 | 50 |
| | 263 | `Nearest` | 0 | 111.80 | 47.70 | 159.50 | 344.83 | 535.49 | 3279.5 | 293 | 63 |
| | 263 | `SCANLook` | 0 | 111.25 | 53.35 | 164.59 | 383.37 | 473.26 | 3209.5 | 297 | 127 |
| | 263 | **`SmartDD`** | **0** | **63.22** | **41.86** | **105.07** | **196.45** | **264.44** | **2982.0** | **215** | **14** |
| | 263 | `ESP32 HIL` | 0 | 96.35 | 47.02 | 143.37 | 375.55 | 407.40 | 3199.0 | 266 | 98 |

---

## 3. Traffic Profile Matrix (`4E`, Heavy Difficulty, `180 s`, `seed=42`)

![4E Traffic Profile Comparison](figures/profile_comparison_4e.svg)

| Profile | Reqs | `FCFS` T (s) | `Nearest` T (s) | `SCANLook` T (s) | **`SmartDD` T (s)** | `ESP32 HIL` T (s) |
|---|---:|---:|---:|---:|---:|---:|
| **`morning_up_peak`** | 45 | 63.56 | 53.08 | 51.73 | **45.70** | 48.39 |
| **`evening_down_peak`** | 45 | 62.56 | 71.75 | 57.15 | **51.77** | 53.55 |
| **`lunch_two_way`** | 59 | 75.34 | 67.56 | 47.52 | **47.45** | 52.31 |
| **`interfloor_random`** | 49 | 70.59 | 65.12 | 56.05 | **51.39** | 54.73 |
| **`stress_wave`** | 68 | 73.96 | 77.68 | 65.30 | **55.28** | 71.11 |

---

## 4. Wait vs. Ride & P95 Tail Latency Analysis (`4E` Heavy)

![Wait vs Ride & P95 Breakdown](figures/wait_ride_tail_breakdown.svg)

1. **Why Destination Dispatch Dominates Classical Dispatchers:** Conventional hall-call strategies (`Nearest`, `SCANLook`) cluster too many riders into a single visible car and cannot trade off onboard rider delay ($\alpha \sum \Delta t$) before assignment. By scoring request-level delay alongside shared-stop grouping (`-1.5 s` per matching source/target stop) and proactive overload avoidance (`+120.0 s`), `SmartDD` cuts total stops (`121–128` down to **`97`** on `4E`) and trims tail P95 service times by **33%–40%** (`39%–40%` vs `SCANLook`/`FCFS`, `32.7%` vs `Nearest`).
2. **Hyperparameter Trade-Off (M5 Empirical Sweep):** Raising `(alpha, grouping_bonus_s, overload_penalty_s)` to `(1.00, 3.0, 60)` lowers weighted mean $T$ across `2E..8E` (`106.158 s -> 102.234 s`), **but** regresses `2E` mean $T$ (`59.313 s -> 62.199 s`) and `4E_evening_down_peak` worst wait (`152.435 s -> 162.255 s`). Retaining `(0.65, 1.5, 120.0)` gives balanced zero-regression behavior across small, mid-size, and extreme fleets.
3. **Embedded ESP32 Trade-Off & HIL Resilience:** The compact C++17 `allocator_logic.cpp` heuristic uses fixed arrays (`kMaxElevators=16`, `kMaxStops=16`) with zero heap allocation, answering HTTP/BLE payloads (`< 4096 B`) reliably. Its lighter per-stop estimate is within `3.5%` of Python `SmartDD` on `4E` (`69.44 s` vs `67.06 s`) and trails under `6E/8E` extreme saturation where full stop-sequence simulation pays off. Under mid-run disconnects, `ESP32Allocator` falls back via its circuit breaker to `SmartDD` with `0` stranded calls.

---

## 5. Complete Ex3 Assignment Traceability Matrix (Items 1–12)

| Ex3 Item | Requirement | Milestone(s) | Primary Artifact(s) & Verification |
| :---: | :--- | :---: | :--- |
| **1** | Construct repository & toolchain | **M0** | [pyproject.toml](../pyproject.toml), modular `src/elevator_sim/` & `frontend/`, `.venv`, Ruff + Pytest |
| **2** | Define optimization problem ($T_i = W_i + R_i$) | **M3, M7** | [ARCHITECTURE_HLD_LLD.md](ARCHITECTURE_HLD_LLD.md#1-optimization-problem-formulation-ex3-item-2), [BenchmarkResult](../src/elevator_sim/core/recorder.py) |
| **3** | High-level design (simulator + ESP32) | **M6, M7** | [ARCHITECTURE_HLD_LLD.md](ARCHITECTURE_HLD_LLD.md#2-high-level-design-hld--ex3-item-3), AST layer guards |
| **4** | Low-level design (classes, methods, params) | **M0, M1, M7** | [ARCHITECTURE_HLD_LLD.md](ARCHITECTURE_HLD_LLD.md#3-low-level-design-lld-uml-class-diagram--ex3-item-4), `src/elevator_sim/core/` |
| **5** | Design allocation method & plugins | **M3** | [smart_dd.py](../src/elevator_sim/allocators/smart_dd.py), [baselines.py](../src/elevator_sim/allocators/baselines.py), [loader.py](../src/elevator_sim/allocators/loader.py) |
| **6** | Detailed simulation JSON parameters | **M0** | [config.py](../src/elevator_sim/core/config.py) (`SimulationConfig`), `configs/*.json` presets |
| **7** | Time-based requests + scalable generator | **M2** | [request_generator.py](../src/elevator_sim/generator/request_generator.py) (5 NHPP profiles), [io.py](../src/elevator_sim/generator/io.py) |
| **8** | Complete building simulation + 3D GUI | **M1, M3, M4** | [engine.py](../src/elevator_sim/core/engine.py), [web/](../src/elevator_sim/web/app.py), [frontend/](../frontend/index.html) |
| **9** | Define & execute testing strategy | **M5, M7** | **326 passing** `pytest` unit/integration/HIL/reconciliation tests (**96% coverage** across `src/elevator_sim`), plus **15 native C++17 tests** in `firmware/esp32_allocator`, [M5_REVIEW.md](M5_REVIEW.md) |
| **10** | Item 10 unified call + stop CSV log | **M1, M5** | [recorder.py](../src/elevator_sim/core/recorder.py), [test_item10_reconciliation.py](../tests/integration/test_item10_reconciliation.py) |
| **11** | ESP32 allocation via WiFi / BLE | **M6** | [src/elevator_sim/hardware/](../src/elevator_sim/hardware/__init__.py), [firmware/esp32_allocator/](../firmware/esp32_allocator/README.md), [M6_HARDWARE_RUNBOOK.md](M6_HARDWARE_RUNBOOK.md) |
| **12** | Conclude assignment & results write-up | **M7** | [RESULTS_AND_CONCLUSIONS.md](RESULTS_AND_CONCLUSIONS.md), [reports/results/](../reports/results/README.md) (CSV/JSON/220-DPI PNGs), [M7_REVIEW.md](M7_REVIEW.md) |

---

## 6. Final `OptimalDD` Upgrade & Official 3-Tier Deliverables (`reports/results/`)

Following the M7 baseline, we implemented **`OptimalDDAllocator`** ([optimal_dd.py](../src/elevator_sim/allocators/optimal_dd.py)) and ported its compact $O(E \cdot S)$ zero-heap counterpart to [allocator_logic.cpp](../firmware/esp32_allocator/src/allocator_logic.cpp):

- **Multi-Criteria Marginal Cost + Damped Pax Scaling:** `pax_weight_scale=0.25` breaks ties in favor of larger groups without starving 1-person calls.
- **Utilization-Adaptive Grouping & `alpha`:** Grouping bonus scales `2.5s -> 3.5s` while `alpha` tapers `0.65 -> 0.50` as fleet average stop-queue depth $\bar{q}$ increases.
- **`DOORS_CLOSING` Departure Guard:** `4.5s` penalty when assigning a same-floor call to a car in `DOORS_CLOSING` with onboard riders or prior reopens.
- **Load-Scaled Anti-Starvation & Idle Parking:** Aging grace scales as `grace_eff = 18.0 + 2.0 * min(5.0, avg_stops)`; preemptible idle parking stages cars at lobby `F0` (Up-Peak) or upper floors (Down-Peak).

### Official 3-Tier Multi-Fleet Summary (`2E / 4E / 6E × 5 Profiles`, `HEAVY`, `120s`, `seed=42`)
| Tier | Mean Total Time | Mean P95 Wait | Total Overflows |
| :--- | ---: | ---: | ---: |
| **Dumb (`Nearest`)** | 65.80s | 93.23s | 9 |
| **Intermediate (`SCANLook`)** | 54.17s | 61.20s | 6 |
| **Smart (`OptimalDD`)** | **51.16s** | **55.90s** | **2** |

Full 5-profile CSV/JSON tables, 220-DPI PNG charts (`reports/results/charts/`), and reproducible `sample_runs/` bundles are archived in [reports/results/README.md](../reports/results/README.md).
