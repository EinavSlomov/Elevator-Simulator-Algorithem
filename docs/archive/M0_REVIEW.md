# Milestone M0 Code Review & Remediation Checklist (`0% → 10%`)

> **Status:** All M0.1 hardening items (`I1–I4` and `M1–M5`) have been implemented and verified via TDD (`pytest` + `ruff`).

**Reviewed Range:** `1635e02..9632703` (M0 Phases 1–4)  
**Spec Reference:** [2026-11-30-smart-elevator-simulator-design.md](superpowers/specs/2026-11-30-smart-elevator-simulator-design.md)  
**Roadmap Reference:** [MASTER_ROADMAP.md](MASTER_ROADMAP.md)  
**Baseline Verification:** `25 passed` (`pytest`), `All checks passed!` (`ruff check src tests`), clean working tree on `main`  
**Verdict:** **Ready for M1 after a focused M0.1 hardening pass** (`0 Critical`, `4 Important`, `5 Minor`)

---

## 1. Strengths (What M0 Did Well)

1. **Exact Spec & Preset Fidelity:** All defaults in [src/elevator_sim/core/config.py](../../src/elevator_sim/core/config.py) and presets in [configs/](../../configs) (`default_building.json`, `stress_small_2elev.json`, `stress_heavy_6elev.json`) match Spec Sections 6.1 and 10 verbatim, including negative basement floor math (`min_floor = -2`), `initial_floors` resolution, and explicit UTF-8 I/O on a Unicode Windows workspace path.
2. **DRY Strict Config Base:** `StrictConfigModel` (`config.py:33-40`) uniformly applies `extra="forbid"`, `frozen=True`, and `allow_inf_nan=False` across all six configuration models, while keeping runtime dependencies minimal (`pydantic>=2.7,<3.0` only; `[web]` cleanly isolated in [pyproject.toml](../../pyproject.toml)).
3. **Downstream M3/M6 Readiness:** `CallRequestSnapshot`, `ElevatorSnapshot`, `BuildingSnapshot`, and `SimulationConfig.summary_dict()` expose kinematic, door-timing, capacity, and queue data needed by M3's `SmartDestinationDispatchAllocator` (including standalone `allocate(request, building)` functions) and M6's `ESP32Allocator`. `StrEnum` ensures native JSON compatibility and `slots=True` keeps 20 Hz snapshot allocations lightweight.
4. **Day-1 Architectural Boundary Guard:** [tests/unit/test_presets_and_boundaries.py](../../tests/unit/test_presets_and_boundaries.py) enforces Invariant #1 (headless pure-Python `core/`) via AST inspection.

---

## 2. Important Fixes (Must Fix Before Starting M1)

### I1. Defensive Sequence & Set Freezing on Snapshots
- **Location:** `src/elevator_sim/core/models.py:43-51, 69-105` and `tests/unit/test_models.py:96-143`
- **Empirical Finding:** Python `@dataclass(frozen=True, slots=True)` does not coerce `list` inputs to `tuple` at runtime. Passing `list`s to `ElevatorSnapshot(stop_queue=[5], onboard_requests=[], assigned_waiting_requests=[])` or `BuildingSnapshot(elevators=[...], ...)` leaves mutable `list` instances on the frozen snapshot. Additionally, `_freeze_value()` freezes `Mapping`, `list`, and `tuple`, but leaves `set` and `bytearray` mutable.
- **Why It Matters (M1/M3 Readiness & Invariant #2):** M1's `Elevator.stop_queue`, `Elevator.onboard`, and `Building.elevators` are `list`s. If a `to_snapshot()` helper or test passes a `list` directly, an external `.py` plugin in M3 can mutate `building.elevators[0].stop_queue.append(99)` without raising an error. Since CPython `tuple(existing_tuple)` is an $O(1)$ identity check, coercing in `__post_init__` has negligible overhead.
- **Exact Fix:**
  1. In `_freeze_value()` (`models.py:43-51`), add:
     - `set` → `frozenset(_freeze_value(item) for item in value)`
     - `bytearray` → `bytes(value)`
  2. Add `__post_init__` to `ElevatorSnapshot`:
     ```python
     def __post_init__(self) -> None:
         object.__setattr__(self, "stop_queue", tuple(self.stop_queue))
         object.__setattr__(self, "onboard_requests", tuple(self.onboard_requests))
         object.__setattr__(
             self, "assigned_waiting_requests", tuple(self.assigned_waiting_requests)
         )
     ```
  3. Update `BuildingSnapshot.__post_init__` (`models.py:103-104`) to also coerce `elevators`:
     ```python
     def __post_init__(self) -> None:
         object.__setattr__(self, "elevators", tuple(self.elevators))
         object.__setattr__(self, "config_summary", _freeze_value(self.config_summary))
     ```
  4. Pin in `tests/unit/test_models.py` by constructing snapshots with `list` arguments and `set`/`bytearray` entries in `config_summary`, mutating the caller's original containers afterward, and asserting immutability.

---

### I2. `CallRequest` Strict Integer Typing & Lifecycle Timestamp Invariants
- **Location:** `src/elevator_sim/core/models.py:107-160` and `tests/unit/test_models.py:62-77`
- **Empirical Finding:**
  - `CallRequest` accepts `bool` (`id=True, src=False, target=True, passenger_count=True`) and `float` (`src=0.5, target=2.5`) for integer fields.
  - Optional lifecycle fields (`assigned_elevator_id`, `assignment_time`, `pickup_time`, `dropoff_time`) are unvalidated at init (`pickup_time=5.0, dropoff_time=2.0` with `call_time=10.0` is accepted, yielding negative `wait_time = -8.0` and `ride_time = -3.0`).
  - `total_time` returns `dropoff_time - call_time` even when `pickup_time is None`, breaking Spec Section 4's identity $T_i = W_i + R_i$.
- **Why It Matters (M1/M2 Readiness & Review Focus #3):** M2's CSV/JSON loader (`generator/io.py`) and M1's `SimulationRecorder` construct and aggregate `CallRequest` instances directly. Fractional floors break `waiting_by_floor[int]` lookups, and invalid/inverted timestamps silently corrupt `BenchmarkResult` averages.
- **Exact Fix:**
  1. Add `_require_strict_int(name: str, value: object, *, min_value: int | None = None) -> None` rejecting `bool` and non-`int` values (`ValueError`), and apply it to `id` (`>= 1`), `src`, `target`, `passenger_count` (`>= 1`), and `assigned_elevator_id` (`>= 0` when not `None`).
  2. Validate optional timestamps in `CallRequest.__post_init__`:
     - `assignment_time` (if set): finite and `>= call_time`.
     - `pickup_time` (if set): finite, `>= call_time`, and `>= assignment_time` (if set).
     - `dropoff_time` (if set): requires `pickup_time is not None`, finite, and `>= pickup_time`.
  3. In `CallRequest.total_time` (`models.py:155-159`), return `None` if `self.pickup_time is None or self.dropoff_time is None`.
  4. Pin all new cases in `tests/unit/test_models.py`.

---

### I3. Missing Weight-Capacity Cross-Field Check in `SimulationConfig`
- **Location:** `src/elevator_sim/core/config.py:135-155` and `tests/unit/test_config.py:91-123`
- **Empirical Finding:** `SimulationConfig._validate_cross_field_invariants()` verifies `traffic.max_group_size <= elevators.capacity_passengers`, but permits configs such as `ElevatorsConfig(capacity_kg=100.0)` with `TrafficConfig(max_group_size=4, avg_passenger_weight_kg=75.0)` (`300.0 kg > 100.0 kg`).
- **Why It Matters (M1/M2 Readiness & Review Focus #2):** Spec Section 6.3 states `Elevator.can_fit(request)` enforces **both** `capacity_passengers` and `capacity_kg`, and Destination Dispatch `CallRequest` groups board atomically. An unboardable nominal group weight causes infinite capacity-overflow re-queuing in M1 until `drain_timeout_s` marks requests `UNSERVED`.
- **Exact Fix:**
  1. In `SimulationConfig._validate_cross_field_invariants()` (`config.py:136-142`), enforce:
     ```python
     max_expected_group_weight_kg = (
         self.traffic.max_group_size * self.traffic.avg_passenger_weight_kg
     )
     if max_expected_group_weight_kg > self.elevators.capacity_kg:
         raise ValueError(
             f"Nominal max group weight ({max_expected_group_weight_kg:.1f} kg = "
             f"traffic.max_group_size * traffic.avg_passenger_weight_kg) cannot exceed "
             f"elevators.capacity_kg ({self.elevators.capacity_kg:.1f} kg)"
         )
     ```
     *(All three presets pass comfortably: `4 * 75.0 = 300.0 <= 800.0 / 960.0`. Note for M2: `RequestGenerator` must also clamp sampled group weights to `<= elevators.capacity_kg`.)*
  2. Pin in `tests/unit/test_config.py::test_cross_field_constraints_rejected`.

---

### I4. Missing Dynamic-Door Telemetry Fields on `ElevatorSnapshot`
- **Location:** `src/elevator_sim/core/models.py:69-88`
- **Empirical Finding:** Spec Section 6.3 defines `door_obstructed: bool` and `door_reopen_count_this_stop: int` on `Elevator` to model passenger-dependent door re-openings and the `max_door_reopens` cap, but `ElevatorSnapshot` currently lacks both fields.
- **Why It Matters (M1/M3 Readiness):** In M3, `SmartDestinationDispatchAllocator` evaluates whether sending a late caller to a cabin in `DOORS_CLOSING` will successfully re-open the doors (`door_reopen_count_this_stop < max_door_reopens`) or miss the cycle and force a full round-trip penalty. Adding them now with safe defaults keeps M0 snapshots backward-compatible while preventing a breaking schema change in M1/M3.
- **Exact Fix:**
  1. Add `door_obstructed: bool = False` and `door_reopen_count_this_stop: int = 0` to `ElevatorSnapshot` (`models.py:69-88`).
  2. Update `tests/unit/test_models.py` to exercise both fields on `ElevatorSnapshot`.

---

## 3. Minor / Hardening Fixes (Recommended in the Same M0.1 Pass)

### M1. Canonical `initial_floors` Normalization in `config_hash()` & `summary_dict()`
- **Location:** `src/elevator_sim/core/config.py:163-196`
- **Finding:** `SimulationConfig().config_hash()` (`initial_floors=None`) differs from `SimulationConfig(elevators=ElevatorsConfig(initial_floors=(0, 0, 0, 0))).config_hash()`, even though both resolve to the identical starting state `(0, 0, 0, 0)`. `summary_dict()["elevators"]` also omits `initial_floors`.
- **Fix:** Normalize `payload["elevators"]["initial_floors"] = list(self.resolved_initial_floors())` inside `config_hash()`, and include `"initial_floors": list(self.resolved_initial_floors())` in `summary_dict()["elevators"]`. Pin equality in `tests/unit/test_config.py`.

### M2. Strip String Whitespace & Reject `bool`/`float` for Integer Config Fields
- **Location:** `src/elevator_sim/core/config.py:33-90, 100, 107, 121`
- **Finding:** `BuildingConfig(name="   ")` passes `min_length=1`; `ElevatorsConfig(count=True)` and `ElevatorsConfig(count=4.0)` coerce silently in Python lax mode; `BuildingConfig().floor_to_meters(1.5)` / `floor_to_meters(True)` succeed silently. *(Note: do **not** set global `strict=True` on `StrictConfigModel`, which would reject valid JSON `list`s for `initial_floors: tuple[...]`.)*
- **Fix:**
  - Add `str_strip_whitespace=True` to `StrictConfigModel.model_config`.
  - Annotate integer fields in `config.py` with Pydantic `StrictInt` (`min_floor`, `max_floor`, `lobby_floor`, `count`, `capacity_passengers`, `initial_floors: tuple[StrictInt, ...] | None`, `max_door_reopens`, `random_seed`, `max_group_size`) so `bool` and `float` are rejected while JSON integer lists still coerce to `tuple`.
  - In `BuildingConfig.floor_to_meters(floor: int)`, raise `TypeError` if `isinstance(floor, bool) or not isinstance(floor, int)`.

### M3. Typed `CallEventType(StrEnum)` & `StopEvent`/`CallEvent` Validation
- **Location:** `src/elevator_sim/core/models.py:176-198` and `src/elevator_sim/core/__init__.py`
- **Finding:** `CallEvent.event_type` is an untyped `str`, and `StopEvent` does not clarify whether `boarded`/`alighted` count **passengers** (headcount, per Spec Section 6.9) or `CallRequest`s, nor validate non-negative/finite values.
- **Fix:** Add `CallEventType(StrEnum)` (`CALL = "CALL"`, `BOARD = "BOARD"`, `ALIGHT = "ALIGHT"`), export it from `elevator_sim.core`, type `CallEvent.event_type: CallEventType | str` (preserving `"CALL"` string compatibility), document passenger headcount units in `StopEvent`'s docstring, and validate finite non-negative timings/counts in `__post_init__` on both event DTOs.

### M4. Recursive AST Boundary Check & Complete Config Unknown-Key Coverage
- **Location:** `tests/unit/test_presets_and_boundaries.py:9-16, 129-146` and `tests/unit/test_config.py:80-89`
- **Finding:** `test_core_has_zero_web_or_hardware_imports` uses non-recursive `CORE_DIR.glob("*.py")` and only blocks external packages (`fastapi`, `uvicorn`, `starlette`, `websockets`, `bleak`, `serial`)—missing `core` subpackages, upward internal imports (`elevator_sim.web`, `elevator_sim.cli`), or raw network modules (`socket`, `http`, `urllib`, `requests`, `httpx`). Meanwhile, `test_unknown_or_misspelled_keys_rejected` omits `building`, `simulation`, and `traffic`.
- **Fix:** Use `CORE_DIR.rglob("*.py")`, expand forbidden imports to include internal upward modules (`elevator_sim.web`, `elevator_sim.cli`, `elevator_sim.allocators`, `elevator_sim.generator`) and network modules (`socket`, `http`, `urllib`, `requests`, `httpx`), and add `building`, `simulation`, and `traffic` typo assertions in `test_config.py`.

### M5. Developer Ergonomics (`py.typed`, `.gitattributes`) & M1 Caching Note
- **Finding:** Adding an empty `src/elevator_sim/py.typed` marker (PEP 561) lets M3 external `.py` algorithm authors get full IDE type checking against `elevator_sim.core`. Adding `.gitattributes` (`* text=auto eol=lf`) avoids noisy Windows CRLF warnings on commits.
- **M1 Implementation Note:** Because `SimulationConfig` is frozen, M1's `Building.__init__` should compute and freeze `config_summary` **once** rather than calling `config.summary_dict()` (which computes SHA-256) on every 20 Hz `to_snapshot()` tick.

---

## 4. Intentionally Deferred (Not Defects)

- **`CallRequest` building-floor bounds:** Kept decoupled from `BuildingConfig` per Spec Section 6.2; `Building` / `SimulationEngine` (M1) and `RequestGenerator` (M2) enforce `[min_floor, max_floor]`.
- **`examples/` and `frontend/` folders:** Deferred to M3 and M4 under YAGNI so M0 contains zero empty placeholder files.

---

## 5. M0.1 Hardening Execution Checklist (Before M1 Planning)

1. **TDD Red:** Expand `tests/unit/test_config.py`, `tests/unit/test_models.py`, and `tests/unit/test_presets_and_boundaries.py` with tests pinning **I1–I4** and **M1–M4**; verify new tests fail.
2. **TDD Green (`config.py`):** Implement **I3**, **M1**, and **M2** in `src/elevator_sim/core/config.py`.
3. **TDD Green (`models.py` + exports + hygiene):** Implement **I1**, **I2**, **I4**, and **M3** in `src/elevator_sim/core/models.py` and `src/elevator_sim/core/__init__.py`; add `src/elevator_sim/py.typed` and `.gitattributes` (**M5**).
4. **Verify & Ship:** Run `.\.venv\Scripts\pytest.exe -v` and `.\.venv\Scripts\ruff.exe check src tests`, confirm all tests pass cleanly, commit as `fix(m0): harden snapshot immutability, strict validation, and door telemetry`, and push to `origin/main`.
