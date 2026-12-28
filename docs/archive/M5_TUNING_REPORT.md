# M5 Hyperparameter Sweep & Tuning Report (`SmartDestinationDispatchAllocator`)

**Date:** 2026-12-02  
**Sweep Script:** [scripts/tune_smart_dd.py](../../scripts/tune_smart_dd.py) (`42.93 s` total runtime across 576 core runs [540 SmartDD + 36 baseline] + 42 spot-check runs)  
**Default Tested:** `SmartDestinationDispatchAllocator(alpha=0.65, grouping_bonus_s=1.5, overload_penalty_s=120.0)`

## 1. Experimental Setup

- **Core Multi-Fleet Matrix (`stress_wave`):**
  - **2E (`configs/stress_small_2elev.json`):** `0..9`, 2 elevators, `normal`, `180 s`
  - **4E (`configs/default_building.json`):** `0..14`, 4 elevators, `heavy`, `300 s`
  - **6E (`configs/stress_heavy_6elev.json`):** `-2..20`, 6 elevators, `extreme`, `300 s`
  - **8E (Extreme Tower):** `-2..22`, 8 elevators (`12` pax / `960 kg`), `extreme`, `240 s`, `drain_timeout_s=900 s`
- **Peak Spot Checks (`4E`, `240 s`):** `morning_up_peak` and `evening_down_peak`.
- **Seeds:** `(42, 101, 2026)` per scenario (`12` core runs per configuration).
- **Grid (`45` configurations):**
  - `alpha in (0.4, 0.5, 0.65, 0.85, 1.0)`
  - `grouping_bonus_s in (0.0, 1.5, 3.0)`
  - `overload_penalty_s in (60.0, 120.0, 200.0)`
- **Baselines:** `FCFSAllocator`, `NearestElevatorAllocator`, `SCANLookAllocator`.

## 2. Aggregate Core Results (`2E` / `4E` / `6E` / `8E`, 12 Runs Each)

| Allocator | Unserved | Weighted Mean T (s) | Mean P95 T (s) | Weighted Wait (s) | Mean Max Wait (s) | Worst Max Wait (s) | Total Stops | Overflows | vs SCANLook |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `FCFS` | 0 | 165.046 | 271.139 | 117.937 | 339.426 | 589.268 | 2327 | 409 | +1.39% |
| `Nearest` | 23 | 165.069 | 306.527 | 117.724 | 374.357 | 689.629 | 2212 | 624 | +1.38% |
| `SCANLook` | 9 | 167.380 | 352.042 | 117.247 | 397.744 | 931.394 | 2227 | 1015 | 0.00% |
| `SmartDD(1.00, 3.0, 60)` (#1) | 0 | 102.234 | 161.698 | 63.128 | 166.855 | 340.962 | 1600 | 85 | +38.92% |
| `SmartDD(1.00, 3.0, 120)` (#2) | 0 | 102.892 | 162.842 | 63.705 | 167.741 | 340.962 | 1608 | 87 | +38.53% |
| `SmartDD(1.00, 3.0, 200)` (#3) | 0 | 103.018 | 163.538 | 63.817 | 168.267 | 340.962 | 1611 | 89 | +38.45% |
| `SmartDD(0.85, 3.0, 60)` (#4) | 0 | 104.865 | 163.611 | 65.249 | 177.652 | 342.163 | 1621 | 119 | +37.35% |
| `SmartDD(0.65, 1.5, 60)` (#11) | 0 | 105.773 | 170.184 | 64.910 | 188.728 | 341.526 | 1691 | 106 | +36.81% |
| **`SmartDD(0.65, 1.5, 120)` (Default, #14)** | **0** | **106.158** | **170.292** | **65.274** | **191.694** | **341.526** | **1700** | **104** | **+36.58%** |

Under `6E` extreme load (`960 kg` / `12` pax), both `Nearest` (`23` unserved) and `SCANLook` (`9` unserved) hit drain timeouts on overloaded routes (their reported `Weighted Mean T` and `Weighted Wait` average completed requests only), whereas every evaluated `SmartDD` configuration completed with `0` unserved calls and cut weighted mean Total Time $T$ by **34.1%–38.9%** relative to `SCANLook`.

## 3. Per-Fleet & Peak Spot-Check Breakdown

| Scenario | Metric | FCFS | Nearest | SCANLook | Default `SmartDD(0.65,1.5,120)` | Rank #1 `SmartDD(1.00,3.0,60)` |
|---|---|---:|---:|---:|---:|---:|
| **2E (`normal`)** | Weighted Mean T (s) | 66.474 | 71.558 | 68.625 | **59.313 (+13.57%)** | 62.199 (+9.36%) |
| | Worst Max Wait (s) | 153.728 | 172.848 | 166.516 | **150.991** | 158.591 |
| **4E (`heavy`)** | Weighted Mean T (s) | 108.379 | 92.724 | 98.531 | 70.979 (+27.96%) | **67.881 (+31.11%)** |
| | Worst Max Wait (s) | 291.931 | 337.058 | 317.248 | 207.431 | **123.885** |
| **6E (`extreme`)** | Weighted Mean T (s) | 196.591 | 206.993 (23 unserved) | 193.587 (9 unserved) | 131.011 (+32.32%) | **125.656 (+35.09%)** |
| | Worst Max Wait (s) | 589.268 | 689.629 | 676.869 | 341.526 | **340.962** |
| **8E (`extreme`)** | Weighted Mean T (s) | 173.228 | 169.003 | 186.299 | 103.804 (+44.28%) | **99.927 (+46.36%)** |
| | Worst Max Wait (s) | 434.731 | 554.340 | 931.394 | 264.444 | **196.278** |
| **4E Morning Up-Peak** | Weighted Mean T (s) | 75.506 | 70.413 | 60.196 | 54.604 (+9.29%) | **53.514 (+11.10%)** |
| | Worst Max Wait (s) | 144.732 | 259.206 | 149.256 | **83.282** | 101.757 |
| **4E Evening Down-Peak** | Weighted Mean T (s) | 83.137 | 83.736 | 70.095 | **55.030 (+21.49%)** | 56.419 (+19.51%) |
| | Worst Max Wait (s) | 239.532 | 204.308 | 194.385 | **152.435** | 162.255 |

## 4. Sensitivity Analysis & Decision

1. **Higher `alpha` (`0.85`–`1.0`) & `grouping_bonus_s = 3.0`:** Under saturated `4E`/`6E`/`8E` `stress_wave` traffic, weighting onboard/queued passenger delay at `alpha = 1.0` with aggressive destination batching (`grouping_bonus_s = 3.0`) prevents crowded cars from making costly detours, cutting stops (`1700 -> 1600`) and shaving `~3.1–5.3 s` off mean $T$ while reducing `4E`/`8E` worst wait latency.
2. **Trade-off on Smaller Fleets (`2E`) and Down-Peak:** The same aggressive batching (`1.00, 3.0, 60`) regresses `2E` mean Total Time (`59.313 s -> 62.199 s`), `2E` P95 (`104.234 s -> 115.551 s`), `2E` worst `max_wait_s` (`150.991 s -> 158.591 s`), and `4E_evening_down_peak` (`55.030 s -> 56.419 s`, worst wait `152.435 s -> 162.255 s`).
3. **`overload_penalty_s` (`60` vs `120` vs `200`):** At `60.0 s`, weighted mean $T$ shifts by less than `0.4%` (`106.158 s -> 105.773 s` for `alpha=0.65, bonus=1.5`) while slightly increasing `capacity_overflow_count` (`104 -> 106`). `120.0 s` maintains balanced overflow avoidance (`104`) without distorting tail waits (`200.0 s` pushes worst `max_wait_s` to `406.043 s` under `alpha=0.65, bonus=1.5`).

**Decision:** Keep `alpha=0.65, grouping_bonus_s=1.5, overload_penalty_s=120.0` unchanged as the general-purpose default in [smart_dd.py](../../src/elevator_sim/allocators/smart_dd.py) per the M5 gating rule (no alternative tuple strictly improves all four fleet sizes `2E, 4E, 6E, 8E` without `max_wait_s` or `2E` regression). Callers running high-density `4–8` elevator `stress_wave` deployments can explicitly instantiate `SmartDestinationDispatchAllocator(alpha=1.0, grouping_bonus_s=3.0, overload_penalty_s=120.0)` when prioritizing peak multi-car throughput.
