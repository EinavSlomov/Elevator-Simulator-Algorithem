# M0: Project Foundation, Repo & Schemas — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Establish a clean, reproducible Python `src/`-layout repository, validated `SimulationConfig` JSON schema, immutable core domain models/snapshots, preset JSON configs, and automated `pytest` + `ruff` verification for Milestone M0 (`0% → 10%`).

**Architecture:** Pure Python package (`src/elevator_sim/core/`) using Pydantic v2 (`extra="forbid"`, `frozen=True`, `allow_inf_nan=False`) for strict JSON configuration validation and `@dataclass(frozen=True, slots=True)` + `MappingProxyType` for deeply immutable snapshots passed to allocators.

**Tech Stack:** Python 3.12 (`requires-python = ">=3.11"`), `setuptools>=68`, `pydantic>=2.7,<3.0`, `pytest>=8.2`, `ruff>=0.6` (with optional `[web]` extra reserved for M4).

**Spec & Roadmap:**
- `docs/superpowers/specs/2026-11-30-smart-elevator-simulator-design.md` (Sections 5, 6.1, 6.2, 10)
- `docs/MASTER_ROADMAP.md` (Milestone M0)

---

## Global Constraints

- **Headless pure-Python core (Invariant #1):** `src/elevator_sim/core/` must have zero imports from `fastapi`, `uvicorn`, `starlette`, `bleak`, `websockets`, or frontend modules.
- **Deeply immutable snapshots (Invariant #2):** All Snapshot DTOs use `@dataclass(frozen=True, slots=True)`, `tuple` collections, and `MappingProxyType` for dictionary fields.
- **Strict JSON validation:** Every `SimulationConfig` model sets `model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)` and enforces `schema_version == "1.0"`.
- **Exact spec defaults for `SimulationConfig`:**
  - `building`: `name="Ariel Smart Tower"`, `min_floor=0`, `max_floor=14`, `floor_height_m=3.5`, `lobby_floor=0`
  - `elevators`: `count=4`, `capacity_passengers=10`, `capacity_kg=800.0`, `max_speed_mps=2.5`, `acceleration_mps2=1.0`, `initial_floors=None` (resolves to `[lobby_floor] * count`; `configs/default_building.json` explicitly sets `[0, 0, 7, 14]` per spec Section 6.1)
  - `doors`: `open_time_s=1.5`, `close_time_s=1.8`, `min_dwell_s=2.0`, `boarding_time_per_person_s=0.8`, `alighting_time_per_person_s=0.6`, `close_extra_per_person_s=0.25`, `max_door_reopens=5`
  - `simulation`: `dt_s=0.05` (range `[0.01, 0.2]`), `random_seed=42`, `drain_timeout_s=600.0`, `allocator_timeout_ms=50.0`
  - `traffic`: `profile="stress_wave"`, `difficulty="heavy"`, `duration_s=300.0`, `avg_passenger_weight_kg=75.0`, `weight_std_kg=12.0`, `group_arrival_probability=0.25`, `max_group_size=4`, `scale_with_elevators=True`
- **Windows UTF-8 safety:** Workspace path contains non-ASCII characters; all file reads and writes must explicitly pass `encoding="utf-8"`.
- **Virtual environment convention:** Execute Python tools via `.venv\Scripts\python.exe`, `.venv\Scripts\pytest.exe`, and `.venv\Scripts\ruff.exe`.
- **YAGNI:** Create only files owned by M0 (no empty placeholder files for M1–M6 modules).

## Review Focus

1. **Unknown or misspelled JSON keys** in any nested config block (e.g., `"max_speed"` instead of `"max_speed_mps"`) → must raise Pydantic `ValidationError` (`extra="forbid"`), pinned in Phase 2 (`tests/unit/test_config.py`).
2. **Unboardable group size or invalid `initial_floors`** (`traffic.max_group_size > elevators.capacity_passengers`, or `initial_floors` length != `elevators.count` / floor outside `[min_floor, max_floor]`) → must raise `ValidationError` at config load time, pinned in Phase 2 (`tests/unit/test_config.py`).
3. **Non-finite floats (`NaN`, `inf`, `-inf`) or impossible `CallRequest` bounds** (`src == target`, `id < 1`, `call_time < 0`, `passenger_count < 1`, `weight_kg <= 0`) → must raise `ValidationError`/`ValueError` immediately, pinned in Phase 2 (`tests/unit/test_config.py`) and Phase 3 (`tests/unit/test_models.py`).
4. **Nested snapshot mutation attempts** (`building_snapshot.config_summary["x"] = 1` or attribute/tuple reassignment on `CallRequestSnapshot` / `ElevatorSnapshot` / `BuildingSnapshot`) → must raise `TypeError` or `FrozenInstanceError`, pinned in Phase 3 (`tests/unit/test_models.py`).
5. **JSON key-order / whitespace drift in `config_hash()` & UTF-8 Windows path round-trip** → semantically identical configs serialized with different key order or whitespace must yield identical SHA-256 `config_hash()` strings, pinned in Phase 2 (`tests/unit/test_config.py`) and Phase 4 (`tests/unit/test_presets_and_boundaries.py`).

---

## Organized Project Folder Structure (M0 Now vs. M1–M7 Growth Map)

### Files Created / Owned by M0
```text
Elivetors/
├── .gitignore
├── pyproject.toml
├── README.md
├── configs/
│   ├── default_building.json
│   ├── stress_small_2elev.json
│   └── stress_heavy_6elev.json
├── docs/
│   ├── MASTER_ROADMAP.md
│   └── superpowers/
│       ├── specs/2026-11-30-smart-elevator-simulator-design.md
│       └── plans/M0-foundation-schemas.md
├── src/
│   └── elevator_sim/
│       ├── __init__.py
│       └── core/
│           ├── __init__.py
│           ├── config.py
│           └── models.py
└── tests/
    ├── __init__.py
    └── unit/
        ├── __init__.py
        ├── test_package_smoke.py
        ├── test_config.py
        ├── test_models.py
        └── test_presets_and_boundaries.py
```

### Clean Growth Map (Where M1–M7 Slot In Without Restructuring)
| Milestone | Directories / Files Added Later | Depends on M0 |
| :--- | :--- | :--- |
| **M1** | `src/elevator_sim/core/{elevator.py, building.py, engine.py, recorder.py}` | `SimulationConfig`, `models.py` |
| **M2** | `src/elevator_sim/generator/{request_generator.py, io.py}` | `SimulationConfig`, `CallRequest` |
| **M3** | `src/elevator_sim/allocators/{base.py, baselines.py, smart_dd.py, loader.py}`, `cli.py`, `examples/` | Snapshot DTOs, `SimulationConfig` |
| **M4** | `src/elevator_sim/web/{app.py, session.py, schemas.py}`, `frontend/` | `SimulationConfig`, `core/`, `generator/`, `allocators/` |
| **M5** | `tests/integration/`, multi-fleet benchmark & tuning suites | Full simulator + M0 fixtures |
| **M6** | `src/elevator_sim/allocators/esp32_adapter.py`, firmware directory | Snapshot DTOs |
| **M7** | Final UML/HLD/LLD docs & benchmark report artifacts | All milestones |

---

## Testing Methodology & Efficiency Guidelines

- **Strict TDD Cycle per Phase:** Every code module is driven by a failing test first (**Red**), implemented minimally to satisfy the contract (**Green**), linted with `ruff`, and committed atomically.
- **Why `src/` layout + editable install:** Prevents Python from accidentally importing unbuilt files from the current working directory and ensures `pytest` tests the exact installed package.
- **Why `slots=True` + frozen dataclasses for Snapshots:** In M1–M3, `SimulationEngine` runs at 20 Hz and `SmartDestinationDispatchAllocator` evaluates marginal costs across candidate elevators; `slots=True` avoids per-instance `__dict__` allocations while `MappingProxyType` guarantees zero accidental mutation.
- **Why one runtime dependency in M0 (`pydantic`):** Keeps `.venv` bootstrap fast and isolates `[web]` (`fastapi`, `uvicorn`) as an optional extra until M4.

---

## Phase 1 (Task 1): Repository Initialization, Package Scaffolding & Dev Toolchain

**Files:**
- Create: `.gitignore`
- Create: `pyproject.toml`
- Create: `src/elevator_sim/__init__.py`
- Create: `src/elevator_sim/core/__init__.py`
- Create: `tests/__init__.py`
- Create: `tests/unit/__init__.py`
- Create: `tests/unit/test_package_smoke.py`

**Interfaces:**
- Consumes: Workspace `docs/` files, Python `>=3.11` (`3.12.10` verified).
- Produces:
  - Installable package `elevator-sim` (`elevator_sim.__version__ == "0.1.0"`)
  - Working `.venv` with `pytest` and `ruff` configured in `pyproject.toml`
  - Initialized Git repository on branch `main`

- [ ] **Step 1: Initialize Git repository (if not already initialized)**

Run in PowerShell:
```powershell
if (-not (Test-Path .git)) { git init -b main }
git status
```
Expected: `On branch main` with `docs/` shown as untracked.

- [ ] **Step 2: Create `.gitignore` and `pyproject.toml`**

Create `.gitignore` covering Python/venv/tooling artifacts (`.venv/`, `__pycache__/`, `*.py[cod]`, `.pytest_cache/`, `.ruff_cache/`, `*.egg-info/`, `dist/`, `build/`, `.coverage`, `htmlcov/`, `.vscode/`, `.idea/`).

Create `pyproject.toml`:
- `[build-system]`: `requires = ["setuptools>=68"]`, `build-backend = "setuptools.build_meta"`
- `[project]`: `name = "elevator-sim"`, `version = "0.1.0"`, `requires-python = ">=3.11"`, `dependencies = ["pydantic>=2.7,<3.0"]`
- `[project.optional-dependencies]`: `web = ["fastapi>=0.111", "uvicorn[standard]>=0.30", "python-multipart>=0.0.9"]`, `dev = ["pytest>=8.2", "ruff>=0.6"]`
- `[tool.setuptools.packages.find]`: `where = ["src"]`
- `[tool.pytest.ini_options]`: `testpaths = ["tests"]`, `addopts = "-ra"`
- `[tool.ruff]`: `line-length = 100`, `target-version = "py311"`, `[tool.ruff.lint] select = ["E", "F", "I", "UP", "B"]`

- [ ] **Step 3: Create virtual environment and write the failing smoke test first (TDD Red)**

Create `tests/__init__.py` and `tests/unit/__init__.py` (empty), and create `tests/unit/test_package_smoke.py`:
```python
import sys


def test_python_version_floor() -> None:
    assert sys.version_info >= (3, 11)


def test_package_import_and_version() -> None:
    import elevator_sim
    import elevator_sim.core

    assert elevator_sim.__version__ == "0.1.0"
    assert elevator_sim.core is not None
```

Run `.venv` setup (installing `pytest` & `ruff` before creating `src/elevator_sim/`):
```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install pydantic pytest ruff
.\.venv\Scripts\pytest.exe tests/unit/test_package_smoke.py -v
```
Expected: `test_python_version_floor` PASSES, `test_package_import_and_version` FAILS with `ModuleNotFoundError: No module named 'elevator_sim'`.

- [ ] **Step 4: Create package `__init__.py` files and install editable package (TDD Green)**

Create `src/elevator_sim/__init__.py` defining `__version__ = "0.1.0"` and `src/elevator_sim/core/__init__.py` (docstring only for now; explicit exports added in Phase 4).

Install editable package with dev dependencies:
```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

- [ ] **Step 5: Run smoke tests and linter to verify Green**

Run:
```powershell
.\.venv\Scripts\pytest.exe tests/unit/test_package_smoke.py -v
.\.venv\Scripts\ruff.exe check src tests
```
Expected: `2 passed`, `All checks passed!`.

- [ ] **Step 6: Commit Phase 1**

```powershell
git add .gitignore pyproject.toml docs src tests
git commit -m "chore: initialize M0 repo layout, pyproject, and smoke test"
```

---

## Phase 2 (Task 2): `SimulationConfig` Pydantic v2 Schema, Cross-Field Validators & Canonical Hash

**Files:**
- Create: `src/elevator_sim/core/config.py`
- Create: `tests/unit/test_config.py`

**Interfaces:**
- Consumes: `pydantic>=2.7,<3.0` (`BaseModel`, `ConfigDict`, `Field`, `model_validator`), `hashlib`, `json`, `pathlib.Path`, `enum.StrEnum`.
- Produces in `src/elevator_sim/core/config.py`:
  - `TrafficProfile(StrEnum)`: `"morning_up_peak"`, `"evening_down_peak"`, `"lunch_two_way"`, `"interfloor_random"`, `"stress_wave"`
  - `TrafficDifficulty(StrEnum)`: `"light"`, `"normal"`, `"heavy"`, `"extreme"`
  - `BuildingConfig(BaseModel)`: `name: str`, `min_floor: int`, `max_floor: int`, `floor_height_m: float`, `lobby_floor: int`; property `num_floors -> int`; method `floor_to_meters(floor: int) -> float`
  - `ElevatorsConfig(BaseModel)`: `count: int`, `capacity_passengers: int`, `capacity_kg: float`, `max_speed_mps: float`, `acceleration_mps2: float`, `initial_floors: tuple[int, ...] | None`
  - `DoorsConfig(BaseModel)`: `open_time_s: float`, `close_time_s: float`, `min_dwell_s: float`, `boarding_time_per_person_s: float`, `alighting_time_per_person_s: float`, `close_extra_per_person_s: float`, `max_door_reopens: int`
  - `SimulationSettings(BaseModel)`: `dt_s: float`, `random_seed: int`, `drain_timeout_s: float`, `allocator_timeout_ms: float`
  - `TrafficConfig(BaseModel)`: `profile: TrafficProfile`, `difficulty: TrafficDifficulty`, `duration_s: float`, `avg_passenger_weight_kg: float`, `weight_std_kg: float`, `group_arrival_probability: float`, `max_group_size: int`, `scale_with_elevators: bool`
  - `SimulationConfig(BaseModel)`: `schema_version: Literal["1.0"] = "1.0"`, `building: BuildingConfig`, `elevators: ElevatorsConfig`, `doors: DoorsConfig`, `simulation: SimulationSettings`, `traffic: TrafficConfig`; methods `resolved_initial_floors() -> tuple[int, ...]`, `config_hash() -> str`, `summary_dict() -> dict[str, Any]`, `@classmethod from_json_file(cls, path: str | Path) -> SimulationConfig`, `to_json_file(self, path: str | Path) -> None`

- [ ] **Step 1: Write the failing unit tests in `tests/unit/test_config.py` (TDD Red)**

Include concrete assertions for:
- `test_default_config_matches_spec_values`: instantiating `SimulationConfig()` yields exact defaults (`"Ariel Smart Tower"`, `0..14`, `3.5`, `count=4`, `dt_s=0.05`, `stress_wave`, `heavy`, `max_door_reopens=5`, `resolved_initial_floors() == (0, 0, 0, 0)`).
- `test_negative_basement_floors_and_floor_to_meters`: `min_floor=-2, max_floor=10, floor_height_m=3.5` gives `num_floors == 13`, `floor_to_meters(-2) == -7.0`, `floor_to_meters(0) == 0.0`, and raises `ValueError` for out-of-range floors.
- `test_unknown_or_misspelled_keys_rejected` *(Review Focus #1)*: passing `{"elevators": {"max_speed": 2.5}}` raises `ValidationError`.
- `test_cross_field_constraints_rejected` *(Review Focus #2)*:
  - `traffic.max_group_size > elevators.capacity_passengers` raises `ValidationError`.
  - `elevators.initial_floors` with wrong length (`[0, 1]` when `count=4`) or out-of-range floor (`[0, 0, 0, 99]`) raises `ValidationError`.
  - `max_floor <= min_floor`, `lobby_floor` outside `[min_floor, max_floor]`, or `schema_version="2.0"` raises `ValidationError`.
- `test_non_finite_floats_and_invalid_ranges_rejected` *(Review Focus #3)*: `float("nan")`, `float("inf")`, `dt_s=0.005`, `dt_s=0.5`, negative weights/timings raise `ValidationError`.
- `test_config_hash_key_order_invariant_and_utf8_round_trip` *(Review Focus #5)*: writing JSON with reversed key order / extra whitespace to `tmp_path / "עברית_config.json"` and loading via `SimulationConfig.from_json_file()` yields an equal object and identical 64-char hex `config_hash()`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `.\.venv\Scripts\pytest.exe tests/unit/test_config.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'elevator_sim.core.config'`.

- [ ] **Step 3: Implement `src/elevator_sim/core/config.py`**

Implement all enums and Pydantic v2 models using a shared `StrictConfigModel(BaseModel)` base (`model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)`) so validation rules are DRY and uniform:
- Numeric bounds via `Field(...)` (`gt=0`, `ge=0`, `dt_s` `ge=0.01, le=0.2`, `group_arrival_probability` `ge=0.0, le=1.0`, `max_group_size >= 1`, `max_door_reopens >= 0`).
- `BuildingConfig` model validator: `max_floor > min_floor` and `min_floor <= lobby_floor <= max_floor`.
- `SimulationConfig` model validator:
  - If `elevators.initial_floors is not None`: `len == elevators.count` and every floor in `[building.min_floor, building.max_floor]`.
  - `traffic.max_group_size <= elevators.capacity_passengers`.
- `config_hash()`: serialize `self.model_dump(mode="json")` with `json.dumps(..., sort_keys=True, separators=(",", ":"))` and return `hashlib.sha256(...).hexdigest()`.
- `from_json_file` / `to_json_file`: read/write `Path(path)` explicitly with `encoding="utf-8"`.

- [ ] **Step 4: Run tests and linter to verify Green**

Run:
```powershell
.\.venv\Scripts\pytest.exe tests/unit/test_config.py -v
.\.venv\Scripts\ruff.exe check src tests
```
Expected: All tests in `test_config.py` PASS, `All checks passed!`.

- [ ] **Step 5: Commit Phase 2**

```powershell
git add src/elevator_sim/core/config.py tests/unit/test_config.py
git commit -m "feat(core): add Pydantic SimulationConfig schema and validators"
```

---

## Phase 3 (Task 3): Core Domain Models, Enums, Frozen Snapshots & Event DTOs

**Files:**
- Create: `src/elevator_sim/core/models.py`
- Create: `tests/unit/test_models.py`

**Interfaces:**
- Consumes: `dataclasses` (`dataclass`, `field`), `enum` (`IntEnum`, `StrEnum`), `math.isfinite`, `types.MappingProxyType`, `typing.Any`.
- Produces in `src/elevator_sim/core/models.py`:
  - `Direction(IntEnum)`: `DOWN = -1`, `IDLE = 0`, `UP = 1`
  - `CallState(StrEnum)`: `PENDING`, `WAITING`, `ONBOARD`, `COMPLETED`, `UNSERVED`
  - `ElevatorState(StrEnum)`: `IDLE`, `ACCELERATING`, `CRUISING`, `DECELERATING`, `DOORS_OPENING`, `BOARDING`, `DOORS_CLOSING`
  - `CallRequestSnapshot(@dataclass(frozen=True, slots=True))`: `(id, call_time, src, target, direction, passenger_count, weight_kg, assigned_elevator_id, state)`
  - `ElevatorSnapshot(@dataclass(frozen=True, slots=True))`: `(id, position_m, current_floor, velocity_mps, direction, state, door_open_ratio, door_timer_s, stop_queue: tuple[int, ...], onboard_requests: tuple[CallRequestSnapshot, ...], assigned_waiting_requests: tuple[CallRequestSnapshot, ...], passenger_count, current_weight_kg, capacity_passengers, capacity_kg)`
  - `BuildingSnapshot(@dataclass(frozen=True, slots=True))`: `(current_time_s, min_floor, max_floor, lobby_floor, floor_height_m, elevators: tuple[ElevatorSnapshot, ...], active_waiting_count: int, config_summary: Mapping[str, Any])` — converts any `dict` passed to `config_summary` into a deep read-only `MappingProxyType` in `__post_init__`
  - `CallRequest(@dataclass(slots=True))`: fields `(id, call_time, src, target, passenger_count=1, weight_kg=75.0, assigned_elevator_id=None, assignment_time=None, pickup_time=None, dropoff_time=None, state=CallState.PENDING)`; properties `direction`, `wait_time`, `ride_time`, `total_time`; method `to_snapshot() -> CallRequestSnapshot`
  - `StopEvent(@dataclass(frozen=True, slots=True))`: `(time_s, elevator_id, stop_floor, boarded, alighted, dwell_s)`
  - `CallEvent(@dataclass(frozen=True, slots=True))`: `(event_type, time_s, request_id, elevator_id, src, target, passenger_count)`

- [ ] **Step 1: Write the failing unit tests in `tests/unit/test_models.py` (TDD Red)**

Include concrete assertions for:
- `test_enums_match_spec_values`: `Direction.DOWN == -1`, `Direction.IDLE == 0`, `Direction.UP == 1`, all `CallState` and `ElevatorState` string values.
- `test_call_request_direction_and_timing_properties`: `UP` vs `DOWN` based on `src`/`target`; `wait_time`, `ride_time`, `total_time` are `None` initially, then match `pickup_time - call_time`, `dropoff_time - pickup_time`, `dropoff_time - call_time` when populated.
- `test_call_request_validation_rejects_invalid_inputs` *(Review Focus #3)*: `id < 1`, `call_time < 0`, `src == target`, `passenger_count < 1`, `weight_kg <= 0`, `call_time=float("nan")`, and `weight_kg=float("inf")` each raise `ValueError`.
- `test_snapshot_isolation_from_live_mutation`: mutating `req.state`, `req.assigned_elevator_id`, and `req.pickup_time` after calling `req.to_snapshot()` leaves the returned `CallRequestSnapshot` unchanged.
- `test_snapshots_are_deeply_immutable` *(Review Focus #4)*:
  - Assigning an attribute on `CallRequestSnapshot`, `ElevatorSnapshot`, or `BuildingSnapshot` raises `FrozenInstanceError` (subclass of `AttributeError`).
  - Attempting `building_snap.config_summary["new_key"] = 123` (even when constructed from a plain `dict`) raises `TypeError`, and mutating the caller's original `dict` afterward does not alter `building_snap.config_summary`.
- `test_event_dtos_immutable`: `StopEvent` and `CallEvent` store exact fields and raise `FrozenInstanceError` on mutation.

- [ ] **Step 2: Run tests to verify they fail**

Run: `.\.venv\Scripts\pytest.exe tests/unit/test_models.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'elevator_sim.core.models'`.

- [ ] **Step 3: Implement `src/elevator_sim/core/models.py`**

Implement the enums, snapshot DTOs, `CallRequest`, and event DTOs:
- In `CallRequest.__post_init__`: validate `id >= 1`, `math.isfinite(call_time) and call_time >= 0.0`, `src != target`, `passenger_count >= 1`, `math.isfinite(weight_kg) and weight_kg > 0.0`.
- Implement a small helper `_freeze_value(value: Any) -> Any` in `models.py` that recursively freezes `dict` -> `MappingProxyType` and `list` -> `tuple`, called from `BuildingSnapshot.__post_init__` via `object.__setattr__(self, "config_summary", _freeze_value(dict(self.config_summary)))`.

- [ ] **Step 4: Run tests and linter to verify Green**

Run:
```powershell
.\.venv\Scripts\pytest.exe tests/unit/test_models.py -v
.\.venv\Scripts\ruff.exe check src tests
```
Expected: All tests in `test_models.py` PASS, `All checks passed!`.

- [ ] **Step 5: Commit Phase 3**

```powershell
git add src/elevator_sim/core/models.py tests/unit/test_models.py
git commit -m "feat(core): add CallRequest, enums, immutable snapshots, and event DTOs"
```

---

## Phase 4 (Task 4): Preset Configs, Public API Exports, Architectural Boundary Tests & M0 Exit Gate

**Files:**
- Create: `configs/default_building.json`
- Create: `configs/stress_small_2elev.json`
- Create: `configs/stress_heavy_6elev.json`
- Create: `README.md`
- Create: `tests/unit/test_presets_and_boundaries.py`
- Modify: `src/elevator_sim/core/__init__.py`
- Modify: `src/elevator_sim/__init__.py`
- Modify: `docs/MASTER_ROADMAP.md` (mark M0 `Done` and `10% Complete` only after all tests pass)

**Interfaces:**
- Consumes: `src/elevator_sim/core/config.py`, `src/elevator_sim/core/models.py`.
- Produces:
  - Validated JSON presets in `configs/`
  - Explicit `__all__` public API exports on `elevator_sim.core` and `elevator_sim`
  - AST-enforced architecture boundary test for Invariant #1

- [ ] **Step 1: Write the failing preset & boundary tests in `tests/unit/test_presets_and_boundaries.py` (TDD Red)**

Include concrete assertions for:
- `test_all_preset_configs_load_cleanly`: iterates over `default_building.json`, `stress_small_2elev.json`, and `stress_heavy_6elev.json` in `configs/`, loads each via `SimulationConfig.from_json_file()`, asserts `schema_version == "1.0"`, verifies `default_building.json` matches spec Section 6.1 (`initial_floors == (0, 0, 7, 14)`, `count == 4`, `max_floor == 14`, `profile == TrafficProfile.STRESS_WAVE`), and verifies `stress_heavy_6elev.json` has `count == 6`, `min_floor == -2`, `difficulty == TrafficDifficulty.EXTREME`.
- `test_preset_hash_deterministic_across_reloads` *(Review Focus #5)*: loading `default_building.json`, writing via `to_json_file()` to `tmp_path`, and reloading produces the exact same `config_hash()`.
- `test_core_public_exports`: `from elevator_sim.core import SimulationConfig, BuildingConfig, ElevatorsConfig, DoorsConfig, SimulationSettings, TrafficConfig, TrafficProfile, TrafficDifficulty, CallRequest, Direction, CallState, ElevatorState, CallRequestSnapshot, ElevatorSnapshot, BuildingSnapshot, StopEvent, CallEvent` succeeds and `__all__` contains all exported symbols.
- `test_core_has_zero_web_or_hardware_imports`: parses every `.py` file under `src/elevator_sim/core/` using Python `ast` and asserts none import `fastapi`, `uvicorn`, `starlette`, `websockets`, `bleak`, or `serial` (Invariant #1).

- [ ] **Step 2: Run tests to verify they fail**

Run: `.\.venv\Scripts\pytest.exe tests/unit/test_presets_and_boundaries.py -v`
Expected: FAIL (`FileNotFoundError` for preset JSON files and `ImportError` for `elevator_sim.core` exports).

- [ ] **Step 3: Create preset configs, export public APIs, and write `README.md`**

- Create `configs/default_building.json` matching spec Section 6.1 verbatim (including `"initial_floors": [0, 0, 7, 14]`).
- Create `configs/stress_small_2elev.json` as a complete JSON config using `SimulationConfig` defaults for `doors`/`simulation`, with `building` (`min_floor: 0`, `max_floor: 9`, `lobby_floor: 0`), `elevators` (`count: 2`, `initial_floors: [0, 9]`), and `traffic` (`profile: "stress_wave"`, `difficulty: "normal"`, `duration_s: 180.0`), `simulation.random_seed: 101`.
- Create `configs/stress_heavy_6elev.json` as a complete JSON config using `SimulationConfig` defaults for `doors`/`simulation`, with `building` (`min_floor: -2`, `max_floor: 20`, `lobby_floor: 0`), `elevators` (`count: 6`, `capacity_passengers: 12`, `capacity_kg: 960.0`), and `traffic` (`profile: "stress_wave"`, `difficulty: "extreme"`, `duration_s: 300.0`), `simulation.random_seed: 2026`.
- Update `src/elevator_sim/core/__init__.py` and `src/elevator_sim/__init__.py` with explicit `__all__` exports covering all config models/enums and domain/snapshot/event classes.
- Create `README.md` with project overview, repo layout, Windows/Unix `.venv` setup, and `pytest`/`ruff` verification commands.

- [ ] **Step 4: Run full M0 verification gate**

Run:
```powershell
.\.venv\Scripts\pytest.exe -v
.\.venv\Scripts\ruff.exe check src tests
```
Expected: All unit tests across `test_package_smoke.py`, `test_config.py`, `test_models.py`, and `test_presets_and_boundaries.py` PASS with zero warnings/skips, and `ruff` reports `All checks passed!`.

- [ ] **Step 5: Update `docs/MASTER_ROADMAP.md` M0 status and commit Phase 4**

Update Milestone M0 status in `docs/MASTER_ROADMAP.md` from `Not Started` (`0% Complete`) to `Done` (`10% Complete`), then commit:
```powershell
git add configs README.md src/elevator_sim/__init__.py src/elevator_sim/core/__init__.py tests/unit/test_presets_and_boundaries.py docs/MASTER_ROADMAP.md
git commit -m "feat(m0): add preset configs, core exports, boundary tests, and close M0"
git status
```
Expected: Clean working tree (`nothing to commit, working tree clean`).
