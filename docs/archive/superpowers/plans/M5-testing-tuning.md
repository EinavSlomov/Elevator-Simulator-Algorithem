# M5: Comprehensive Testing, Multi-Fleet Stress Validation & Tuning — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (Native) or superpowers:subagent-driven-development to implement this plan phase-by-phase. Steps use checkbox (`- [ ]`) syntax for tracking. Commit and push to `origin/main` at the end of every phase.

**Goal:** Harden simulator correctness with exhaustive edge-case, Item 10 log-reconciliation, and multi-fleet (`2, 4, 6, 8` elevators) stress tests, empirically benchmark and tune `SmartDestinationDispatchAllocator` parameters (`alpha`, `grouping_bonus_s`, `overload_penalty_s`), and verify 100% pass across all Ex3 Item 9 testing criteria for Milestone M5 (`78% → 86%`).

**Architecture:** All new validation lives under `tests/` (headless unit/integration/reconciliation suites plus a reproducible multi-fleet sweep script) and `docs/` (`M5_TUNING_REPORT.md`, `M5_REVIEW.md`, `MASTER_ROADMAP.md`), leaving `core/`, `generator/`, `web/`, and `frontend/` strictly isolated and unchanged unless empirical tuning proves a clear improvement in `src/elevator_sim/allocators/smart_dd.py` defaults. Parameter tuning runs strictly on deterministic multi-fleet NHPP benchmark streams comparing Mean Total Time ($T$), P95 Total Time, Mean/Max Wait Time, Distance, Re-opens, and Capacity Overflows against all three baselines (`FCFS`, `Nearest`, `SCANLook`).

**Tech Stack:** Python 3.12 (`>=3.11`), `pytest` (`>=8.2`), `ruff` (`>=0.6`), `SimulationEngine`, `RequestGenerator`, `SimulationRecorder`, `SmartDestinationDispatchAllocator`.

**Spec, Roadmap & M4.1 Baseline:**
- `docs/superpowers/specs/2026-11-30-smart-elevator-simulator-design.md` (Sections 5, 6.5, 6.7, 6.9, 9; Ex3 Items 2, 5, 9, 10)
- `docs/MASTER_ROADMAP.md` (Milestone M5, `78% → 86%`)
- `docs/M4_REVIEW.md` (M4.1 verified baseline: `172 passed`, `ruff check src tests` `All checks passed!`)

---

## Global Constraints

- **Downward Layer Isolation Preserved:** `core/`, `generator/`, `allocators/`, and `cli.py` remain 100% pure of web/hardware imports (`test_presets_and_boundaries.py` AST guards must remain green).
- **Zero Skipped or Relaxed Assertions:** All `pytest` tests must execute deterministically with zero `@pytest.mark.skip`, zero `xfail`, and zero weakened tolerance thresholds.
- **No Unfounded Tuning Changes:** Do not alter `SmartDestinationDispatchAllocator` defaults (`alpha=0.65`, `grouping_bonus_s=1.5`, `overload_penalty_s=120.0`) unless reproducible multi-fleet sweep data proves both improved Mean Total Service Time $T$ and non-degraded worst-case `max_wait_s` / zero unserved requests.
- **Windows UTF-8 & LF Hygiene:** All `.py` and `.md` files use UTF-8 with `\n` line endings; all Python/pytest/ruff commands execute via `.\.venv\Scripts\` (PowerShell chaining with `; if ($LASTEXITCODE -eq 0) { ... }`).

## Review Focus

1. **Multi-Fleet Extreme Surge Starvation (`2, 4, 6, 8` elevators):** Verify no car enters door-reopen livelock (`max_door_reopens` cap holds) and every passenger boards/alights within `drain_timeout_s` (`unserved_requests == 0`) even when simultaneous basement + lobby surges trigger repeated capacity overflows.
2. **Estimator vs. Physics Timing Alignment (`smart_dd.py` vs `core/elevator.py`):** Verify predicted dropoff cost trends correlate consistently with actual `SimulationEngine` dropoff times under dynamic boarding/alighting dwell, braking commit limits, and closing-door obstructions.
3. **Tail-Latency Protection Under Parameter Tuning:** Increasing `grouping_bonus_s` or tweaking `alpha` must never starve lone callers on distant inter-floor trips (`max_wait_s` stays bounded relative to baselines).
4. **Item 10 Log Conservation & Chronology:** Parse generated CSV strings and verify every `CALL` maps cleanly to a valid elevator `[0..M-1]`, every `STOP` floor lies in `[min_floor, max_floor]`, timestamps are monotonically non-decreasing, and per-elevator `sum(boarded) == sum(alighted) == sum(assigned passenger_count)`.
5. **Pathological & Boundary Geometries:** Single-step 2-floor shafts (`[0, 1]`), negative-only shafts (`[-3, -1]`), weight-bound (`capacity_kg < pax * weight`) overflows before passenger-count saturation, simultaneous `t = 0.0` burst waves, and empty-request benchmark invariance.

---

## Organized M5 File Structure

```text
tests/
├── unit/
│   └── test_edge_cases_and_invariants.py  # Phase 1: Geometry, weight-limit, simultaneous burst & estimator parity tests
└── integration/
    ├── test_item10_reconciliation.py      # Phase 1: Full Item 10 CSV parser + conservation/chronology proof matrix
    ├── test_multi_fleet_stress.py         # Phase 2: 2/4/6/8-elevator stress sweeps, monotonicity, 10-seed fuzzing
    └── test_smart_dd_tuning.py            # Phase 3: Multi-fleet SmartDD vs FCFS/Nearest/SCAN dominance & sensitivity bounds

scripts/
└── tune_smart_dd.py                       # Phase 3: Reproducible multi-fleet parameter sweep CLI reporting CSV/Markdown tables

docs/
├── M5_TUNING_REPORT.md                    # Phase 3: Empirical hyperparameter sweep table + selected default justification
├── M5_REVIEW.md                           # Phase 4: M5 exit-gate audit & full test coverage matrix
└── MASTER_ROADMAP.md                      # Phase 4: Update M5 -> Done, Total -> 86% Complete
```

---

## Phase Partitioning

| Phase | Band Impact | Deliverable | Primary Verification File |
| :---: | :---: | :--- | :--- |
| **Phase 1** | `+2%` | Boundary/weight/burst invariants + strict Item 10 log conservation & reconciliation matrix | `tests/unit/test_edge_cases_and_invariants.py`, `tests/integration/test_item10_reconciliation.py` |
| **Phase 2** | `+2%` | Multi-fleet (`2, 4, 6, 8` elevators) scaling & seeded fuzz stress suite across all 5 traffic profiles | `tests/integration/test_multi_fleet_stress.py` |
| **Phase 3** | `+2%` | Reproducible `SmartDestinationDispatchAllocator` sensitivity sweep, tuning report & multi-fleet dominance gate | `scripts/tune_smart_dd.py`, `docs/M5_TUNING_REPORT.md`, `tests/integration/test_smart_dd_tuning.py` |
| **Phase 4** | `+2%` | Full CLI/Web/Test parity check, `docs/M5_REVIEW.md`, `docs/MASTER_ROADMAP.md` (`86% Complete`) | Full `pytest` + `ruff` + CLI smoke check |

---

## Phase 1 (Task 1): Boundary Edge Cases & Item 10 Reconciliation Proof

**Files:**
- Create: `tests/unit/test_edge_cases_and_invariants.py`
- Create: `tests/integration/test_item10_reconciliation.py`

**Test Targets (`test_edge_cases_and_invariants.py`):**
- `test_minimal_two_floor_and_negative_only_shafts_serve_all_calls`: Run `SimulationEngine` on `(min_floor=0, max_floor=1)` and `(min_floor=-3, max_floor=-1, lobby_floor=-1)` across all 4 built-in allocators -> `unserved_requests == 0`, final `door_open_ratio == 0.0`, valid floor positions.
- `test_weight_capacity_cap_triggers_overflow_before_passenger_count_cap`: Configure `capacity_passengers=10, capacity_kg=180.0` with three `80 kg` calls at the same floor -> verify 2 board (`160 kg`), 3rd overflows (`capacity_overflow_count >= 1`) cleanly, re-queues, and finishes with `unserved_requests == 0`.
- `test_simultaneous_t0_wave_and_reverse_turnaround_integrity`: 12 simultaneous calls at `t = 0.0` with mixed up/down directions on 2 small-capacity (`4`-pax) cars -> verify zero dropped calls, non-negative `wait_time` & `ride_time`, and `total_time == pytest.approx(wait_time + ride_time)`.
- `test_smart_dd_estimator_monotonic_correlation_with_engine_dropoff`: Compare `SmartDestinationDispatchAllocator._score_elevator` rankings on congested scenarios to confirm non-overloaded co-directional cars consistently finish earlier in real `SimulationEngine` execution.

**Test Targets (`test_item10_reconciliation.py`):**
- `test_item10_csv_full_conservation_and_chronology_across_profiles_and_allocators`: Parametrize across key `(profile, allocator_slug)` combinations (all 5 `TrafficProfile` variants + `smart_dd`/`scan`/`nearest`/`fcfs`), parse CSV via `csv.DictReader`, and verify:
  1. `time_s` monotonically non-decreasing across all `CALL` and `STOP` lines.
  2. Every `CALL` row has integer `src != target` inside `[min_floor, max_floor]`, `passenger_count >= 1`, valid `elevator_id` in `[0, M-1]`, and blank `STOP`-only columns.
  3. Every `STOP` row has valid `elevator_id` in `[0, M-1]`, `stop_floor` in `[min_floor, max_floor]`, `dwell_s >= 0.0`, and blank `CALL`-only columns.
  4. Per-elevator conservation: for each elevator `e`, total `boarded` across `STOP` rows equals total `alighted` across `STOP` rows AND equals `sum(passenger_count)` across all `CALL` rows assigned to `e`.
  5. Sum of `boarded` equals sum of generated passenger counts across the entire request stream.

- [ ] **Step 1:** Create `tests/unit/test_edge_cases_and_invariants.py` and `tests/integration/test_item10_reconciliation.py`.
- [ ] **Step 2:** Run `.\.venv\Scripts\pytest.exe tests/unit/test_edge_cases_and_invariants.py tests/integration/test_item10_reconciliation.py -v` and fix any uncovered edge case cleanly.
- [ ] **Step 3:** Run full `.\.venv\Scripts\pytest.exe -v` & `.\.venv\Scripts\ruff.exe check src tests`, normalize LF, commit & push Phase 1.

---

## Phase 2 (Task 2): Multi-Fleet (`2, 4, 6, 8`) Scaling & Seeded Fuzz Matrix

**Files:**
- Create: `tests/integration/test_multi_fleet_stress.py`

**Test Targets (`test_multi_fleet_stress.py`):**
- `test_multi_fleet_2_4_6_8_elevators_heavy_and_extreme_zero_stranding`: Parametrize `elevator_count ∈ (2, 4, 6, 8)` with proportional floors (`10..22`), `scale_with_elevators=True`, and `stress_wave` (`heavy` and `extreme`, `120 s` duration, `drain_timeout_s=900.0`) under `SmartDestinationDispatchAllocator`:
  - Verify monotonic generated passenger demand (`demand(2) < demand(4) < demand(6) < demand(8)`).
  - Verify `unserved_requests == 0`, `completed_requests == total_requests`, `max(wait_time)` bounded, `total_door_reopens` tracked, and all elevators end `IDLE` with closed doors and empty queues.
- `test_multi_fleet_all_profiles_4_and_8_elevators_complete_without_warnings`: Parametrize across all 5 `TrafficProfile` values for `4` and `8` elevators verifying clean completion and zero `InvalidStopQueueOverrideWarning` warnings when running built-in allocators.
- `test_seeded_multi_fleet_fuzz_invariants`: Loop over deterministic seeds `(7, 19, 42, 73, 101, 256, 512, 999)` across varied `(min_floor, max_floor, elevators, difficulty, profile)` combinations checking engine conservation invariants (`boarded == alighted == total_pax`, no negative metrics, finite timestamps).

- [ ] **Step 1:** Write `tests/integration/test_multi_fleet_stress.py`.
- [ ] **Step 2:** Run `.\.venv\Scripts\pytest.exe tests/integration/test_multi_fleet_stress.py -v` (confirm reasonable CI runtime `< 15 s` by tuning stress durations `60–120 s`).
- [ ] **Step 3:** Run full `.\.venv\Scripts\pytest.exe -v` & `.\.venv\Scripts\ruff.exe check src tests`, commit & push Phase 2.

---

## Phase 3 (Task 3): Empirical `SmartDestinationDispatchAllocator` Sensitivity Sweep & Tuning

**Files:**
- Create: `scripts/tune_smart_dd.py`
- Create: `docs/M5_TUNING_REPORT.md`
- Create: `tests/integration/test_smart_dd_tuning.py`
- Conditional Modify: `src/elevator_sim/allocators/smart_dd.py` *(ONLY if sweep data empirically proves a superior `(alpha, grouping_bonus_s, overload_penalty_s)` tuple across fleets without tail-latency regression)*

**Sweep Design (`scripts/tune_smart_dd.py`):**
- Reproducible script runnable via `.\.venv\Scripts\python.exe scripts/tune_smart_dd.py` evaluating:
  - Scenarios: `2E` (`stress_small_2elev`), `4E` (`default_building`), `6E` (`stress_heavy_6elev`), and `8E` (`extreme` `stress_wave` `-2..22`), across seeds `(42, 101, 2026)` (plus `morning_up_peak` and `evening_down_peak` spot checks).
  - Parameter grid:
    - `alpha ∈ (0.4, 0.5, 0.65, 0.85, 1.0)`
    - `grouping_bonus_s ∈ (0.0, 1.5, 3.0)`
    - `overload_penalty_s ∈ (60.0, 120.0, 200.0)`
  - Baseline comparison reference: `FCFS`, `NearestElevator`, `SCANLook`.
  - Records weighted mean Total Time $T$, P95 $T$, Mean Wait, `max_wait_s`, `total_stops`, `door_reopens`, `capacity_overflow_count`, and aggregate improvement `%` over `SCANLook`.

**Regression Guard (`tests/integration/test_smart_dd_tuning.py`):**
- `test_smart_dd_dominates_all_baselines_across_2_4_6_8_fleet_sizes`: Verifies default `SmartDestinationDispatchAllocator()` beats `FCFSAllocator`, `NearestElevatorAllocator`, and `SCANLookAllocator` on Mean Total Service Time $T$ across `2`, `4`, `6`, and `8` elevator benchmarks (`stress_wave`), with `unserved_requests == 0` and bounded `max_wait_s`.
- `test_smart_dd_grouping_bonus_does_not_starve_lone_interfloor_caller`: Places an active lobby burst alongside an isolated upper inter-floor caller (`F18 -> F3`) verifying the lone caller is served well within `drain_timeout_s` without indefinite starvation.

- [ ] **Step 1:** Implement `scripts/tune_smart_dd.py` and run the multi-fleet parameter sweep via `.venv\Scripts\python.exe scripts/tune_smart_dd.py`.
- [ ] **Step 2:** Record full empirical results in `docs/M5_TUNING_REPORT.md`; update `SmartDestinationDispatchAllocator` defaults in `smart_dd.py` only if an alternative tuple strictly improves aggregate $T$ across `2,4,6,8` fleets without degrading `max_wait_s`.
- [ ] **Step 3:** Add `tests/integration/test_smart_dd_tuning.py` enforcing multi-fleet dominance and non-starvation.
- [ ] **Step 4:** Run full `.\.venv\Scripts\pytest.exe -v` & `.\.venv\Scripts\ruff.exe check src tests`, commit & push Phase 3.

---

## Phase 4 (Task 4): Full Verification Gate, `M5_REVIEW.md` & Roadmap Closure (`86%`)

**Files:**
- Create: `docs/M5_REVIEW.md`
- Modify: `docs/MASTER_ROADMAP.md` (`M5` status `Not Started` → `Done`, Total `78% Complete` → `86% Complete`)

- [ ] **Step 1:** Run end-to-end verification across all subsystems:
  - `.\.venv\Scripts\pytest.exe -v` (100% pass, zero skipped assertions, zero failures)
  - `.\.venv\Scripts\ruff.exe check src tests scripts` (`All checks passed!`)
  - CLI end-to-end verification: `.\.venv\Scripts\elevator-sim.exe --config configs/default_building.json --allocator all` verifying `SmartDestinationDispatchAllocator` leads all baselines and produces clean summary output.
- [ ] **Step 2:** Write `docs/M5_REVIEW.md` documenting Section 9 test coverage, multi-fleet verification metrics, tuning conclusions, and Ex3 Item 9 compliance.
- [ ] **Step 3:** Update `docs/MASTER_ROADMAP.md` (`M5` → `Done`, Total → `86% Complete`), normalize LF endings, verify `git status` clean, commit & push Phase 4.
