# Milestone M1 Code Review & Remediation Checklist (`10% → 28%`)

**Reviewed Range:** `b61ea67..48acef6` (M1 Phases 1–5)  
**Spec Reference:** [2026-11-30-smart-elevator-simulator-design.md](superpowers/specs/2026-11-30-smart-elevator-simulator-design.md)  
**Plan Reference:** [M1-physics-engine.md](superpowers/plans/M1-physics-engine.md)  
**Roadmap Reference:** [MASTER_ROADMAP.md](MASTER_ROADMAP.md)  
**Baseline Verification:** `74 passed` (`pytest`), `All checks passed!` (`ruff check src tests`), clean working tree on `main`  
**Verdict:** **Ready for M2 after a focused M1.1 hardening pass** (`3 Critical`, `3 Important`, `4 Minor`, `2 Test-Hardening Recommendations`)

> **M1.1 Status (Implemented):** All Critical (`C1–C3`), Important (`I1–I3`), Minor (`M1–M4`), and Test-Hardening (`R1–R2`) findings below have been implemented with TDD regression tests and verified passing.

---

## 1. Strengths (What M1 Did Well)

1. **Rock-Solid Continuous Kinematics:** Lookahead deceleration (`dist_after_accel <= d_stop_after_accel`) plus sub-tick alignment in [src/elevator_sim/core/elevator.py](../../src/elevator_sim/core/elevator.py) (`lines 82–104, 312–393`) passed parameter-grid stress tests across `dt_s` in `[0.01, 0.20]`, `floor_height_m` in `[0.5, 10.0]`, speeds up to `10.0 m/s`, accelerations in `[0.1, 15.0 m/s²]`, and negative basements `-2..20` with **zero overshoots, zero creeping hangs, and exact `total_distance_m`**.
2. **Clean Dependency Inversion:** Placing `AllocationDecision`, `AllocatorProtocol`, and `InvalidStopQueueOverrideWarning` in [src/elevator_sim/core/interfaces.py](../../src/elevator_sim/core/interfaces.py) keeps `core/` 100% pure Python with zero upward or web/hardware imports, verified by the recursive AST boundary test.
3. **20 Hz Snapshot Efficiency & Reset Isolation:** [src/elevator_sim/core/building.py](../../src/elevator_sim/core/building.py) caches the frozen `config_summary` proxy once in `__init__` (zero per-tick SHA-256 overhead), and [src/elevator_sim/core/engine.py](../../src/elevator_sim/core/engine.py) clones fresh `CallRequest` instances from immutable `_RequestSpec`s on `reset()`.
4. **Proportional Dynamic Door Mechanics:** Passenger-scaled dwell, live boarding dwell extension, crowd-scaled door closing, proportional re-opening from `door_open_ratio`, and `max_door_reopens` starvation protection match Spec Section 6.3 cleanly.

---

## 2. Critical Fixes (Must Fix Before M2 / M3)

### C1. Premature Simulation Termination Cuts Off Final `BOARDING` + `DOORS_CLOSING` and Drops Final `StopEvent`s
- **Location:** `src/elevator_sim/core/engine.py:329-333` (interacting with `src/elevator_sim/core/elevator.py:401, 447, 554-561`)
- **Empirical Finding:** `SimulationEngine.step()` marks `self.is_finished = True` the instant `all(req.state is CallState.COMPLETED for req in self._all_requests)` becomes `True`. Because `Elevator._enter_boarding()` (`elevator.py:447`) sets `req.state = CallState.COMPLETED` at the **start** of `BOARDING`, while `_arrive_at_stop()` (`elevator.py:401`) already incremented `total_stops += 1` and `_step_doors_closing()` (`elevator.py:554-561`) only emits `StopEvent` when `DOORS_CLOSING` finishes, the simulation halts mid-`BOARDING`.
  - **Live Reproduction:** Running 5 calls on `default_building.json` reports `total_stops == 10` in `BenchmarkResult` while writing only `9` `STOP` rows to the Ex3 Item 10 CSV (and with simultaneous drop-offs across $M$ cars, up to $M$ final `STOP` rows vanish).
- **Why It Matters (M4, M5 & Ex3 Item 10):**
  - Violates Spec Section 9 Invariant #6 (*"every boarding/alighting matches a `STOP` line for the same `elevator_id`"*).
  - Leaves completed 3D runs in M4 frozen with cabins in `BOARDING` and open doors (`door_open_ratio == 1.0`) instead of returning to `IDLE`.
- **Exact Fix:**
  1. In `SimulationEngine.step()` (`engine.py:329-333`), require both all requests `COMPLETED` **and** all elevators `IDLE`:
     ```python
     if self._all_requests and not self._pending_heap:
         all_completed = all(
             req.state is CallState.COMPLETED for req in self._all_requests
         )
         all_elevators_idle = all(
             elev.state is ElevatorState.IDLE for elev in self.building.elevators
         )
         if all_completed and all_elevators_idle:
             self.is_finished = True
             return
     ```
  2. In `tests/unit/test_engine.py`, assert `len(engine.recorder.stop_events) == res1.total_stops`, `sum(s.alighted for s in engine.recorder.stop_events) == sum(r.passenger_count for r in requests)`, and `all(e.state is ElevatorState.IDLE and e.door_open_ratio == 0.0 for e in engine.building.elevators)`.

---

### C2. Turnaround Direction Desync Causes Boundary-Floor Overflow Livelock & Mid-Sweep Wrong-Way Passenger Dragging
- **Location:** `src/elevator_sim/core/elevator.py:221-225, 464-486, 572-586, 613-638`
- **Empirical Findings (Three Interlocking Defects Reproduced Live):**
  1. **Boundary-Floor Overflow Livelock (`elevator.py:221-225, 464, 572`):** `_enter_boarding()` resolves `self._stop_departure_dir` (e.g., turning from `DOWN` to `UP` at `min_floor = -2`), but never updates `self.direction`, and `_active_sweep_direction()` (`line 221`) checks only `{DOORS_OPENING, BOARDING}`—omitting `DOORS_CLOSING`. When `_step_doors_closing()` calls `rebuild_default_look_queue(defer_current_floor=True)` (`line 572`) after a capacity overflow at `-2`, `_active_sweep_direction()` falls back to the stale `self.direction == DOWN`, placing `[-2, 0, 3]` into `leg2` with `-2` at index `0`. The cabin then loops forever at `-2` (`0.0 m` traveled, `128` stops, `UNSERVED` timeout).
  2. **Mid-Sweep Direction Hijack Dragging `DOWN` Riders `UP` (`elevator.py:613-634`):** When `onboard` empties at intermediate floor `5` (after alighting `0 -> 5`) while `stop_queue` is `[8, 5, 2, 1]` (continuing `UP` to `8` for `8 -> 2` before sweeping `DOWN` for `5 -> 1`), `_resolve_departure_direction()` sees no `UP` call *at floor `5`* and flips `_stop_departure_dir` to `DOWN`—boarding `(5 -> 1, DOWN)` immediately and then dragging them `UP` to floor `8` when stale `self.direction == UP` rebuilds `[8, 2, 1]`!
  3. **Same-Floor Re-Stop Bogus Tick (`elevator.py:579-582`):** When `stop_queue[0] == cur_floor` on door close (e.g., `max_door_reopens == 0` with a deferred rider on an empty car), `next_y > position_m` evaluates `False`, setting `direction = DOWN` and `ACCELERATING` for 1 tick before snapping back to `cur_floor`.
- **Why It Matters (M2–M5):** Deadlocks basement/lobby rush-hour overflows in `stress_heavy_6elev.json`, drags counter-direction passengers the wrong way, and exposes stale pre-turnaround `ElevatorSnapshot.direction` to M3 allocators and M4's 3D arrows.
- **Exact Fix (`src/elevator_sim/core/elevator.py`):**
  1. Add `ElevatorState.DOORS_CLOSING` to `_active_sweep_direction()` (`line 221`).
  2. Sync `if self._stop_departure_dir != Direction.IDLE: self.direction = self._stop_departure_dir` in `_enter_boarding()` and `_step_boarding()`.
  3. Simplify `_resolve_departure_direction()` (`lines 590-638`) to match Spec Section 6.3 strictly: if `self.stop_queue and self.stop_queue[0] != cur_floor`, return `UP` if `stop_queue[0] > cur_floor` else `DOWN`; otherwise pick FIFO earliest non-deferred `assigned_waiting` at `cur_floor`; otherwise `Direction.IDLE`.
  4. In `_step_doors_closing()` (`lines 579-586`): pop a leading `cur_floor` if no `assigned_waiting` remain at `cur_floor`; if `stop_queue[0]` legitimately equals `cur_floor` (`abs(next_y - position_m) <= _POSITION_EPS_M`), call `self._arrive_at_stop(next_y, doors_cfg)` directly.
  5. Add regression tests in `tests/unit/test_capacity.py` (`test_turnaround_overflow_at_min_floor_does_not_livelock`) and `tests/unit/test_door_physics.py` (`test_intermediate_alight_with_higher_down_call_never_drags_down_rider_up`).

---

### C3. Option 2 `stop_queue_override` Validation & Post-Override Overflow Recovery Can Trap Riders `ONBOARD` in an `IDLE` Car
- **Location:** `src/elevator_sim/core/engine.py:86-120` and `src/elevator_sim/core/elevator.py:484-485, 504-505, 564-573`
- **Empirical Findings (Three Override Holes Verified Live):**
  1. **Directional Departure Not Checked (`engine.py:111-119`):** `validate_stop_queue_override` checks that `target` appears after `first_src`, without checking that `floors[i + 1]` departs `req.src` in `req.direction`. For `r1 = (2 -> 8, UP)` and `r2 = (5 -> 1, DOWN)`, `override = [2, 5, 8, 1]` passes validation, skips `r2` at `5` (car heading `UP` to `8`), re-appends `5` at the tail (`[8, 1, 5]`) without re-appending `1` (`1 in stop_queue` was `True`!), visits `5` last, boards `r2` into `stop_queue == []`, and goes **`IDLE` with `r2` trapped `ONBOARD` forever (`unserved_requests = 1`)**.
  2. **Runtime Overflow Under Valid Override Traps Riders (`elevator.py:564-570`):** Even for a valid override `[0, 5]` with two `3`-pax calls `0 -> 5` (`cap = 4`), `g2` overflows at `0`, `lines 566-570` turn `[5]` into `[5, 0]` (skipping `5` because `5 in [5, 0]`), and on return to `0`, `g2` boards into `stop_queue == []` and stays trapped `ONBOARD` in an `IDLE` car.
  3. **Open-Door Validation Edge Cases (`engine.py:86-109`):** During `DOORS_OPENING` at `cur_floor`, riders with `req.target == cur_floor` haven't alighted yet, falsely rejecting valid overrides omitting `cur_floor`; meanwhile `can_board_now` ignores remaining capacity and effective departure direction during `DOORS_OPENING`.
- **Why It Matters (M3 & M6, Invariant #3):** Option 2 override guardrails must never strand passengers on invalid overrides or runtime capacity overflows.
- **Exact Fix:**
  1. In `validate_stop_queue_override()` (`engine.py:86-120`):
     - Exclude `onboard` riders with `at_open_door and req.target == cur_floor` (about to alight) and credit their freed capacity when computing remaining open-door `(pax, kg)` capacity and effective departure direction for `can_board_now`.
     - For every waiting call not boarding at the current open-door stop, require **some** index `i` (`0 <= i < len(floors) - 1`) where `floors[i] == req.src`, `(floors[i + 1] > req.src) == (req.direction == Direction.UP)`, and `req.target in floors[i + 1 :]`.
  2. In `Elevator` (`elevator.py:484-485, 504-505, 564-573`):
     - Whenever `_has_custom_stop_override` is `True` during `_enter_boarding` or `_step_boarding` and any `req in self.onboard` has `req.target not in self.stop_queue`, clear `_has_custom_stop_override = False` and call `rebuild_default_look_queue()`.
     - In `_step_doors_closing`, if `_has_custom_stop_override` is `True` and any remaining `assigned_waiting` at `cur_floor` lacks a valid future directional `(src @ i, target @ j > i)` pair in `self.stop_queue`, clear `_has_custom_stop_override = False` and call `rebuild_default_look_queue(defer_current_floor=True)`.
  3. Pin all 3 cases in `tests/unit/test_engine.py`.

---

## 3. Important Fixes (Fix Before M2 / M3 Build on These APIs)

### I1. `_dispatch_request` Mutates `Building.waiting_by_floor` Before `allocate()` & Validation, Plus Missing Single-Car Capacity & Duplicate-ID Checks
- **Location:** `src/elevator_sim/core/engine.py:138-191, 207-247` and `src/elevator_sim/core/building.py:63-70`
- **Finding:**
  1. `_dispatch_request()` calls `building.add_waiting_request(req)` **before** taking `building_snap` and calling `allocator.allocate(...)`, inflating `building_snap.active_waiting_count` by `+1` while `req` is still `PENDING`, and leaving `req` orphaned in `waiting_by_floor` (and `_all_requests` on `inject_live_call`) if `allocate()` raises `ValueError`.
  2. Requests exceeding single-cabin capacity (`passenger_count > capacity_passengers` or `weight_kg > capacity_kg`) or sharing duplicate `req.id`s are not rejected upfront—causing unboardable infinite loops or dict-overwrite leaks in `req_by_id`.
- **Exact Fix:**
  - Add `Building.validate_request(req: CallRequest) -> None` checking `[min_floor, max_floor]`, `passenger_count <= capacity_passengers`, and `weight_kg <= capacity_kg`.
  - Validate unique `req.id`s and `building.validate_request(req)` upfront in `SimulationEngine.reset()` and at the start of `inject_live_call()` / `_dispatch_request()`.
  - Append to `building.waiting_by_floor` and `_all_requests` **only after** `allocate()` returns a valid `elevator_id`.

---

### I2. Same-Floor `IDLE` Assignment Lag (`+dt_s`) & Stale `IDLE` Snapshot
- **Location:** `src/elevator_sim/core/elevator.py:36-47, 139-144, 286-290` and `src/elevator_sim/core/building.py:35-41`
- **Finding:** Assigning a call with `src == cur_floor` to an `IDLE` elevator leaves `state == IDLE` during the dispatch tick (`on_tick`, subsequent same-tick `allocate()` calls, paused UI frames), and `Elevator.step()` (`lines 287-289`) calls `_arrive_at_stop()` and returns `[]` without advancing `DOORS_OPENING` by `dt`, making `open_time_s = 1.50s` take `1.55s` (`31` ticks instead of `30`).
- **Exact Fix:**
  - Add optional `doors_cfg: DoorsConfig | None = None` to `Elevator.__init__` (passed by `Building.reset()`, backward-compatible when omitted in standalone tests).
  - In `assign_call()`: if `state is IDLE`, `stop_queue` starts at `cur_floor`, and `self.doors_cfg is not None`, call `self._arrive_at_stop(next_y, self.doors_cfg)` immediately.
  - In `Elevator.step()` (`lines 287-289`): remove `return []` after `_arrive_at_stop(...)` so an `IDLE` car without pre-bound `doors_cfg` still advances `_step_doors_opening` on that tick (`open_time_s` = exact `30` ticks).

---

### I3. Standalone `insert_call_default_look` Call Loss, Mid-Braking Committed Stop Preservation & Transient `stop_queue` Snapshot Pollution
- **Location:** `src/elevator_sim/core/elevator.py:98-104, 145-214, 498-506`
- **Finding:**
  1. Calling `insert_call_default_look(src, target)` directly while `onboard`/`assigned_waiting` is non-empty calls `rebuild_default_look_queue()` and drops `(src, target)`.
  2. If `rebuild_default_look_queue()` runs while `state is DECELERATING` toward `stop_queue[0]`, sub-tick alignment (`a_applied > a_max`) can place `position_m` within a few centimeters past `d_stop - 0.02`, causing `can_stop_at_floor(stop_queue[0])` to return `False` and abort a stop the car is already braking into.
  3. During `BOARDING`/`DOORS_CLOSING`, unboardable same-floor calls (capacity overflow or `door_reopen_count_this_stop >= max_door_reopens`) transiently leave `req.target` in Leg 1 and omit `req.src` in `ElevatorSnapshot.stop_queue` until door close completes.
- **Exact Fix:**
  - Track standalone `(src, target)` pairs in `insert_call_default_look` (validating `src != target` and floor bounds) so they participate in 3-leg partitioning alongside `onboard` and `assigned_waiting`.
  - In `can_stop_at_floor(floor)`: if `state is DECELERATING and stop_queue and floor == stop_queue[0]` (and `target_m` is not behind `position_m` beyond `_POSITION_EPS_M`), return `True`.
  - In `rebuild_default_look_queue()` and `_step_boarding()`: treat same-floor waiting calls as `at_same_door_floor` only when they can still board during the current stop (door open or closing below `max_door_reopens`, and fitting remaining capacity), and rebuild immediately when `_deferred_ids` grows.

---

## 4. Minor Hardening Fixes & Test Recommendations

### M1. Add `p95_ride_time_s` and `max_ride_time_s` to `BenchmarkResult`
- **Location:** `src/elevator_sim/core/recorder.py:53-79, 127-164`
- **Fix:** Spec Section 4 (`line 119`) includes `p95` and `max` Ride Time $R_i$; `ride_times` is already sorted in `build_result()`. Add `p95_ride_time_s: float` and `max_ride_time_s: float` to `BenchmarkResult` before M3/M4 lock scoreboard schemas.

### M2. Enforce LF Line Endings in `SimulationRecorder.export_item10_csv()`
- **Location:** `src/elevator_sim/core/recorder.py:213-217`
- **Fix:** Pass `newline="\n"` to `target.write_text(...)` so exported CSV files on Windows match `to_item10_csv_string()` and `.gitattributes` (`eol=lf`).

### M3. Graceful `InvalidStopQueueOverrideWarning` Fallback on Non-Int Override Elements
- **Location:** `src/elevator_sim/core/interfaces.py:30-37` and `src/elevator_sim/core/engine.py:64-65`
- **Fix:** In `AllocationDecision.__post_init__`, reject `isinstance(self.stop_queue_override, str | bytes)` (`ValueError`) and freeze `tuple(self.stop_queue_override)` without calling `_require_strict_int` on elements there—allowing `validate_stop_queue_override()` in `engine.py` to emit `InvalidStopQueueOverrideWarning` and fall back safely to LOOK if an external plugin returns e.g. `[3.0, 5]`.

### M4. Incremental `_req_by_id` Lookup Dict on `SimulationEngine`
- **Location:** `src/elevator_sim/core/engine.py:302`
- **Fix:** Maintain `self._req_by_id: dict[int, CallRequest]` in `reset()` and `_dispatch_request()` instead of rebuilding `{req.id: req ...}` on every 20 Hz tick.

### R1 & R2. Test-Suite Hardening
- **R1 (`tests/unit/test_capacity.py`):** Add `test_partial_boarding_skips_oversized_group_and_boards_smaller_following_call` verifying a `1`-pax call behind an overflowing `3`-pax call (`2/4` free) boards cleanly on the same stop.
- **R2 (`tests/unit/test_engine.py`):** Add `test_multi_seed_fuzz_invariants` running 30 seeded random request mixes (`min_floor=-2..8`, `capacity_passengers=4`, `max_door_reopens in {0, 1, 2}`) in `< 0.25s` and asserting `unserved_requests == 0`, all elevators `IDLE` with closed doors, `len(stop_events) == total_stops`, and `sum(boarded) == sum(alighted) == total_passengers`.

---

## 5. Intentionally Deferred (Not Defects)

- **`allocator_timeout_ms` (`50.0 ms`) enforcement:** Owned by Milestone M3 (`AlgorithmLoader` / plugin wrapper) per Spec Section 6.6 and Roadmap M3. Fixing **I1** ensures `_dispatch_request` leaves zero dirty state when M3 timeouts raise.
- **Default LOOK visiting intermediate pickup floors while temporarily full:** Intentional per Spec Sections 4, 6.3, and 6.5 so naive baselines (`FCFS`, `Nearest`) incur realistic `capacity_overflow_count` stop penalties that M3's `SmartDestinationDispatchAllocator` avoids.

---

## 6. M1.1 Hardening Execution Checklist (Before M2 Planning)

1. **TDD Red:** Add regression and invariant tests for **C1–C3**, **I1–I3**, **M1–M3**, and **R1–R2** across `test_elevator_physics.py`, `test_door_physics.py`, `test_capacity.py`, `test_building.py`, `test_recorder.py`, and `test_engine.py`; run `pytest` and verify new tests fail.
2. **TDD Green (`interfaces.py`, `elevator.py`, `building.py`):** Implement **C2**, **C3** (elevator recovery), **I1** (`validate_request`), **I2**, **I3**, and **M3**.
3. **TDD Green (`recorder.py`, `engine.py`):** Implement **C1**, **C3** (override validator), **I1** (pre-validation & clean dispatch order), **M1**, **M2**, and **M4**; mark status banner in `docs/M1_REVIEW.md`.
4. **Verify & Ship:** Run `.\.venv\Scripts\pytest.exe -v` and `.\.venv\Scripts\ruff.exe check src tests`, confirm 100% pass (including the 30-seed fuzz invariant test), commit as `fix(m1): resolve final stop termination, turnaround livelocks, and override safety`, and push to `origin/main`.
