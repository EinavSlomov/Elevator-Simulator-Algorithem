# M5 Review: Comprehensive Testing, Multi-Fleet Stress Validation & Tuning

**Milestone:** M5 (`78% -> 86%`, Ex3 Item 9)  
**Date:** 2026-12-02  
**Plan:** [M5-testing-tuning.md](superpowers/plans/M5-testing-tuning.md)  
**Tuning Report:** [M5_TUNING_REPORT.md](M5_TUNING_REPORT.md)

## 1. Summary & Exit Gate Verdict

M5 passes all Section 9 verification criteria and closes Ex3 Item 9 (`Testing & Edge Cases`):

- **Full Test Suite (`pytest -v`):** **252 passed** in `36.33 s` (`0` failed, `0` skipped; single external `StarletteDeprecationWarning` from `fastapi/testclient.py`).
- **Static Analysis (`ruff check src tests scripts`):** **All checks passed!**
- **CLI End-to-End Benchmark (`elevator-sim --config configs/default_building.json --allocator all`):** `SmartDestinationDispatchAllocator` leads every baseline cleanly (`67.06 s` mean total service time vs `83.55 s` SCANLook, `95.26 s` Nearest, `103.40 s` FCFS) with `0` unserved calls and `0` capacity overflows.

## 2. Section 9 Test & Invariant Coverage

| Phase | Artifact | Coverage Added | Verified Result |
|---|---|---|---|
| **Phase 1** (`8a6ecfa`) | [test_edge_cases_and_invariants.py](../../tests/unit/test_edge_cases_and_invariants.py) | 2-floor `(0..1)` & negative-only `(-3..-1)` shafts across all 4 built-ins, kg-before-pax overflow, simultaneous `t=0` bursts with turnaround integrity, and `_score_elevator` monotonic drop-off validation | **12 new unit/invariant assertions passed** |
| **Phase 1** (`8a6ecfa`) | [test_item10_reconciliation.py](../../tests/integration/test_item10_reconciliation.py) | Full Item 10 CSV chronology (`CALL`/`STOP`), blank column discipline, and per-elevator `boarded == alighted == assigned_pax == total_pax` conservation across all 5 `TrafficProfile` variants x 4 built-in allocators | **20 parametrized reconciliation runs passed** |
| **Phase 2** (`6e51603`) | [test_multi_fleet_stress.py](../../tests/integration/test_multi_fleet_stress.py) | `2, 4, 6, 8` elevator `heavy`/`extreme` `stress_wave` scaling monotonicity + zero stranding, 5-profile x `(4, 8)` fleet x 4 built-in warning-free drain (`0` `InvalidStopQueueOverrideWarning`), and 8-seed multi-fleet fuzz conservation invariants | **43 integration stress tests passed (`10.81 s`)** |
| **Phase 3** (`f15207b`) | [tune_smart_dd.py](../../scripts/tune_smart_dd.py), [M5_TUNING_REPORT.md](M5_TUNING_REPORT.md), [test_smart_dd_tuning.py](../../tests/integration/test_smart_dd_tuning.py) | 45-tuple empirical sweep `(alpha, grouping_bonus_s, overload_penalty_s)` across `2E/4E/6E/8E` + peak spot checks + regression tests (`SmartDD` beats all 3 baselines across `2, 4, 6, 8` fleets and does not starve lone upper inter-floor `F18 -> F3` caller) | **5 regression guard tests passed (`5.36 s`)** |

## 3. CLI Benchmark Verification (`configs/default_building.json`, seed `42`, `300 s` heavy `stress_wave`)

| Algorithm | Reqs | Done | Unserved | AvgWait | P95Wait | AvgTotal | P95Total | Dist (m) | Stops | Reopens | Overflows |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `FCFSAllocator` | 111 | 111 | 0 | 65.45s | 146.33s | 103.40s | 188.52s | 1354.5 | 128 | 0 | 15 |
| `NearestElevatorAllocator` | 111 | 111 | 0 | 57.78s | 135.15s | 95.26s | 168.55s | 1256.5 | 123 | 0 | 9 |
| `SCANLookAllocator` | 111 | 111 | 0 | 43.26s | 130.66s | 83.55s | 186.74s | 1200.5 | 121 | 0 | 13 |
| **`SmartDestinationDispatchAllocator`** | **111** | **111** | **0** | **32.97s** | **77.44s** | **67.06s** | **113.41s** | **1267.0** | **97** | **1** | **0** |

## 4. Tuning Summary & Default Parameters Decision

Across 540 SmartDD core multi-fleet runs (`576` total core runs including `36` baseline runs across `2E`, `4E`, `6E`, `8E` x seeds `42, 101, 2026`), default `SmartDestinationDispatchAllocator(alpha=0.65, grouping_bonus_s=1.5, overload_penalty_s=120.0)` achieved `106.158 s` weighted mean Total Time $T$ (`+36.58%` improvement over `SCANLook`'s `167.380 s`) with `0` unserved calls. Although `SmartDD(1.00, 3.0, 60)` reached `102.234 s` overall (`+38.92%` vs `SCANLook`), it regressed `2E` mean Total Time (`59.313 s -> 62.199 s`) and `2E` worst `max_wait_s` (`150.991 s -> 158.591 s`) as well as `4E_evening_down_peak` (`55.030 s -> 56.419 s`; worst wait `152.435 s -> 162.255 s`). In keeping with the Phase 3 zero-regression gate, `(0.65, 1.5, 120.0)` remains the default in [smart_dd.py](../../src/elevator_sim/allocators/smart_dd.py).
