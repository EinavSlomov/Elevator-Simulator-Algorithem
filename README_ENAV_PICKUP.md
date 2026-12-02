# Enav Pickup Guide — Finishing & Perfecting the Simulator Core

Welcome, Enav! This companion README hands off **the simulator side of the repository** (`src/elevator_sim/core/` and its unit/integration verification suites) so you or your AI coding agent can pick up directly from `main` (`0f7236c`) and execute the final hardening, performance, and physics-perfection pass without breaking any downstream deliverables (CLI, Web UI, Three.js, ESP32 HIL, or M7 docs).

> For full project setup, CLI/Web quickstarts, and benchmark reproduction, see [README.md](README.md).  
> For the complete line-by-line simulator audit and uncovered statement trace, see [docs/SIMULATOR_REVIEW_AND_PERFECTION_PLAN.md](docs/SIMULATOR_REVIEW_AND_PERFECTION_PLAN.md).

---

## Current Baseline at Pickup (`main` @ `0f7236c`)

- **Project Completion (`M0–M7`):** End-to-end simulator, NHPP traffic generator, `SmartDD` + baselines, 3D Web UI, and ESP32 HIL node are implemented and passing (**288 / 288** full suite tests; **183 / 183** unit tests; **63 / 63** Item 10 reconciliation + multi-fleet stress tests).
- **Simulator Core Coverage (`src/elevator_sim/core/`):** **1,089 / 1,143 AST statement lines (`95.3%`)** executed by the 11 core simulator unit test modules (`building.py`, `config.py`, `interfaces.py`, `recorder.py` at `100.0%`; `models.py` at `99.5%`; `engine.py` at `96.8%`; `elevator.py` at `89.8%`).
- **Remaining Work:** Close the **3 Critical (`P0`)**, **6 Important (`P1`)**, and **3 Optimization/Fidelity (`P2`)** items identified during the simulator core code review in [docs/SIMULATOR_REVIEW_AND_PERFECTION_PLAN.md](docs/SIMULATOR_REVIEW_AND_PERFECTION_PLAN.md) (`Sprints S1–S4`).

### Quick Environment Check (PowerShell / Windows or bash)

```powershell
# Verify tests & lint before making changes
.\.venv\Scripts\pytest.exe tests/unit -v
.\.venv\Scripts\pytest.exe -v
.\.venv\Scripts\ruff.exe check src tests scripts
```

---

## Prompt for Enav's Agent (Copy & Paste)

Give the prompt below directly to your coding agent inside this repository:

````markdown
You are picking up the **simulator core (`src/elevator_sim/core/`)** on branch `main` at commit `0f7236c` to complete the simulator-side perfection work documented in `docs/SIMULATOR_REVIEW_AND_PERFECTION_PLAN.md`.

### Step 0 — Read Context & Establish Ground Rules
1. Read `docs/SIMULATOR_REVIEW_AND_PERFECTION_PLAN.md` in full, plus `src/elevator_sim/core/` (`config.py`, `models.py`, `interfaces.py`, `building.py`, `elevator.py`, `engine.py`, `recorder.py`) and `tests/unit/test_presets_and_boundaries.py`.
2. Preserve all hard architectural invariants and repo rules:
   - `src/elevator_sim/core/` MUST retain zero upward imports (`web`, `hardware`, `cli`, `allocators`, `generator`, `fastapi`, `bleak`, `serial`, sockets) — `tests/unit/test_presets_and_boundaries.py` enforces this via AST checks.
   - Do NOT break public contracts consumed by `src/elevator_sim/allocators/`, `src/elevator_sim/web/session.py` (`SimulationEngine.get_ui_frame()` or an adapter called by `web/session.py`), `src/elevator_sim/cli.py`, or `src/elevator_sim/hardware/`.
   - Keep UTF-8 encoding and LF (`\n`) line endings on all edited Python and Markdown files, and keep `ruff check src tests scripts` (`line-length = 100`) 100% clean.
   - Follow strict TDD for every fix: write a failing unit regression test first, watch it fail for the right reason, implement the minimal fix, and confirm all tests pass.
   - On Windows PowerShell 5.1, chain commands with `; if ($LASTEXITCODE -eq 0) { ... }` (never `&&`) and run tools from `.\.venv\Scripts\`.

### Sprint S1 — Fix P0 Correctness & Kinematics Bugs (`C1`, `C2`, `C3`)
Implement and regression-test all three P0 findings in `docs/SIMULATOR_REVIEW_AND_PERFECTION_PLAN.md`:
1. **C1 (Phantom Re-Stop & Double Overflow on Open-Door Full-Car `stop_queue_override`):**
   - Where: `src/elevator_sim/core/engine.py` (`validate_stop_queue_override`, ~L127-166) & `src/elevator_sim/core/elevator.py` (`_step_doors_closing`, ~L611-641).
   - Fix: When `at_open_door` (`DOORS_OPENING` / `BOARDING`) is `True` at `cur_floor` and a waiting call at `cur_floor` cannot board now (`not can_board_now`), require a *subsequent* return visit (`idx > 0`) in `override` rather than letting `floors[0] == cur_floor` pass validation and trigger an immediate second open-door cycle & duplicate overflow count.
2. **C2 (Speed-Unchecked Floor Snapping / Overshoot Teleportation):**
   - Where: `src/elevator_sim/core/elevator.py` (`_step_motion` & `_arrive_at_stop`, ~L356, 383-441).
   - Fix: Guard arrival transitions inside `DECELERATING`, `ACCELERATING`, and `CRUISING` with a physical velocity bound (never teleport/zero arbitrary speed on overshoot); ensure high-speed overshoots (e.g., via close `set_stop_queue`) decelerate smoothly to zero and reverse cleanly.
3. **C3 (`Direction.IDLE` Bug in `_resolve_departure_direction`):**
   - Where: `src/elevator_sim/core/elevator.py` (~L675-688).
   - Fix: Guard `if self.direction in (Direction.UP, Direction.DOWN):` before checking `ahead` so `self.direction is Direction.IDLE` with `DOWN` onboard passengers never returns `Direction.IDLE` and never lets `UP` callers board first.
4. Commit Sprint S1 cleanly (`fix(core): resolve P0 kinematics and override correctness bugs`).

### Sprint S2 — Fix P1 Invariants, Boundary Guards & Coverage (`I1`–`I5` -> >= 98.5% Core Coverage)
1. **I1 (Early Call Dispatch Tolerance):** Prevent `+ 1e-9` heap tolerance in `SimulationEngine.step` (`engine.py:361`) from recording `assignment_time < req.call_time` or negative `wait_time`.
2. **I2 (`DOORS_CLOSING` Reopen vs Override):** Align `validate_stop_queue_override` (`engine.py:87, 132-138`) with `_step_doors_closing`'s remaining `door_reopen_count_this_stop < max_door_reopens` behavior (either explicitly account for remaining reopen budget or document and enforce return-pair safety cleanly).
3. **I3 (Post-`drain_timeout` `inject_live_call()`):** Prevent post-timeout live calls from leaving previously `UNSERVED` requests stuck blocking `all(req.state is CallState.COMPLETED)` (`engine.py:254-284, 394-409`).
4. **I4 (`SimulationRecorder.build_result()` Telemetry):** Add `in_flight_requests` (for partial/mid-run builds) and expose onboard-timed-out wait telemetry (`unserved_boarded_count` / lower-bound wait metrics) without breaking existing JSON/dataclass schema consumers or tests (`tests/unit/test_recorder.py`, `tests/unit/test_m7_deliverables.py`).
5. **I5 (`Elevator.step()` `dt` Guard & `BuildingConfig.floor_height_m` Floor):** Validate finite `dt > 0.0` at entry to `Elevator.step()` and enforce a physical lower bound on `BuildingConfig.floor_height_m` (update any existing config tests only if needed cleanly).
6. **Close Uncovered Core Statements:** Add targeted unit tests in `tests/unit/` covering:
   - `dt_s` bounds (`0.01` and `0.2`), invalid `dt` (`<= 0`, `NaN`), unsorted input requests, and `engine.reset(requests=new_batch)`.
   - Zero-dwell / zero-reopen `DoorsConfig` boundaries.
   - All uncovered branches in `elevator.py` (L366-372 mid-flight reversal, L405-419 arrival checks, L664-688), `engine.py` (L118, 145, 220-221, 269, 297, 357), and `models.py` (L284).
7. Commit Sprint S2 cleanly (`fix(core): harden simulation lifecycle invariants and close unit coverage gaps`).

### Sprint S3 — Clean Architecture & Hot-Loop Speed (`I6`, `O1`, `O2`)
1. **I6 (Decouple Private State & Deduplicate LOOK Logic):**
   - Expose read-only properties `Elevator.stop_departure_direction`, `Elevator.deferred_request_ids`, and `SimulationEngine.requests`; update `validate_stop_queue_override` and tests to use public properties instead of `_stop_departure_dir`, `_deferred_ids`, and `_all_requests`.
   - Unify `Elevator._has_directional_pair` with `validate_stop_queue_override` and remove the duplicated `_standalone_calls` loop in `Elevator.rebuild_default_look_queue` / `_active_sweep_direction` (keep any public methods like `insert_call_default_look` working cleanly).
   - Validate `CallState(self.state)` in `CallRequest.__post_init__` (`models.py`).
   - Extract UI frame presentation serialization cleanly out of `SimulationEngine` into a helper/presenter while keeping `SimulationEngine.get_ui_frame()` or updating `src/elevator_sim/web/session.py` cleanly without breaking REST/WS contracts.
2. **O1 & O2 (Performance & Bounded Memory):**
   - Replace per-tick `O(N)` `all(...)` completion scan in `SimulationEngine.step()` with incremental `_completed_count` (short-circuit on `all_elevators_idle`), skip `Building.to_snapshot()` when an allocator does not override `on_tick`, and cache onboard passenger/weight running totals in `Elevator`.
   - Add an optional `record_boarding_events: bool = True` toggle to `SimulationRecorder` (keeping `True` as default for full backward compatibility).
3. Commit Sprint S3 cleanly (`refactor(core): decouple private state and optimize simulator hot loop`).

### Sprint S4 — Optional MotionProfile Strategy & Final Verification Gate (`O3`)
1. Extract a `MotionProfile` strategy out of `Elevator._step_motion` (defaulting to the exact current trapezoidal profile, cleanly extensible for jerk-limited S-curve kinematics), and explicitly document `step()` vs `run_headless()` empty-queue semantics.
2. Sync `docs/ARCHITECTURE_HLD_LLD.md` and `docs/SIMULATOR_REVIEW_AND_PERFECTION_PLAN.md` with any new classes, signatures, and updated coverage numbers.
3. Run the full verification gate and fix anything that fails:
   - `.\.venv\Scripts\ruff.exe check src tests scripts`
   - `.\.venv\Scripts\pytest.exe tests/unit -v`
   - `.\.venv\Scripts\pytest.exe tests/integration/test_item10_reconciliation.py tests/integration/test_multi_fleet_stress.py -v`
   - `.\.venv\Scripts\pytest.exe -v` (confirm **0 failures**, **0 skipped**, canonical CLI benchmarks `SmartDD` `67.06s` on `configs/default_building.json` remain intact unless an intentional C1–C3/I1 fix slightly improves accuracy — document any exact delta transparently!)
4. Commit and push cleanly to `origin/main`.
````
