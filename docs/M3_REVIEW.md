# Milestone M3 Code Review & Remediation Checklist (`42% → 58%`)

**Reviewed Range:** `f46d5f9..c889469` (M3 Phases 1–6)  
**Spec Reference:** [2026-11-30-smart-elevator-simulator-design.md](./superpowers/specs/2026-11-30-smart-elevator-simulator-design.md)  
**Plan Reference:** [M3-allocators-plugins.md](./superpowers/plans/M3-allocators-plugins.md)  
**Roadmap Reference:** [MASTER_ROADMAP.md](./MASTER_ROADMAP.md)  
**Baseline Verification:** `158 passed` (`pytest`), `All checks passed!` (`ruff check src tests`), clean working tree on `main`  
**Verdict:** **Ready for M4 after a focused M3.1 hardening pass** (`2 Critical`, `3 Important`, `2 Test-Hardening Recommendations`)

> **M3.1 Status (Implemented):** All Critical (`C1–C2`), Important (`I1–I3`), and Test-Hardening (`R1–R2`) findings below have been implemented with TDD regression tests and verified passing (`163 passed`, `ruff` clean).

---

## 1. Strengths (What M3 Did Well)

1. **Strong Destination Dispatch Empirical Performance:** On `default_building.json` (`180 s` `stress_wave`), `SmartDestinationDispatchAllocator` (`alpha=0.5`) cuts mean Total Service Time by ~24–38% vs `SCANLookAllocator`, `NearestElevatorAllocator`, and `FCFSAllocator`, and outperforms all 3 baselines across all tested seeds on `stress_small_2elev.json`, `default_building.json`, and `stress_heavy_6elev.json` with `unserved_requests == 0`.
2. **Windows-Safe Cross-Platform Plugin Isolation (`loader.py`):** UUID-scoped `importlib.util` module loading avoids `sys.modules` filename collisions across uploads, and `ProtectedAllocator` runs hooks on a persistent `daemon=True` worker thread via `queue.Queue` — avoiding `signal.SIGALRM` portability bugs and preventing stalled plugins from blocking Python interpreter shutdown.
3. **Clean Protocol Compliance & Layer Boundaries:** `allocators/` imports exclusively stdlib and `elevator_sim.core`, `core/` and `generator/` remain untouched, and `cli.py` stays free of web/hardware imports, verified by strict AST allowlist guards.
4. **End-to-End Parity with Core Guardrails:** Valid `stop_queue_override` lists are honored while unsafe overrides emit `InvalidStopQueueOverrideWarning` and fall back without stranding passengers.

---

## 2. Critical Fixes (Must Fix Before M4)

### C1. Empty Open-Door Turnaround Misclassified as Counter-Direction (`smart_dd.py` & `baselines.py`)
- **Location:**
  - `src/elevator_sim/allocators/smart_dd.py:81-101, 251-257` (`_resolve_sweep_direction`, `_simulate_queue_dropoffs`)
  - `src/elevator_sim/allocators/baselines.py:51-58` (`_effective_sweep_direction`)
- **Empirical Finding:** When an elevator arrives at its final destination floor (e.g., finishing `5 -> 0` and opening doors at `0`), its `ElevatorSnapshot` enters `DOORS_OPENING` with `stop_queue == ()`, `onboard_requests == ()`, and stale incoming `direction == Direction.DOWN`.
  - **Live Reproduction:** With Car 0 opening its doors right at floor `0` (`stop_queue=()`, `DOORS_OPENING`, stale `direction=DOWN`) and Car 1 `IDLE` at floor `1`, an incoming `(0 -> 10, UP)` call caused `_insert_call_into_snapshot_queue` to output `[0, 10]` instead of `[10]`, adding a phantom `+5.3 s` door re-open cycle (`scores = {0: 28.10, 1: 27.29}`) and **misrouting the call away from the open-door car at floor `0` to Car 1 at floor `1`**.
  - Meanwhile, real `Elevator` physics (`core/elevator.py:590-638`) immediately adopts `departure_dir = UP` and boards `(0 -> 10)` during the current stop (`0` extra stops). `SCANLookAllocator` shares the same stale `elev.direction` assumption in `_effective_sweep_direction`.
- **Why It Matters (M4 3D UI Kiosk):** Live lobby Destination Dispatch calls sent as a car finishes dropping off riders at lobby would misdirect riders away from the open car right in front of them.
- **Exact Fix:**
  1. Add a shared helper `_is_free_turnaround_at_door(elev)` checking `elev.state in _OPEN_DOOR_STATES and not elev.stop_queue and all(r.target == elev.current_floor for r in elev.onboard_requests)`.
  2. In `smart_dd.py`, when `_is_free_turnaround_at_door(elev)` is `True`: `_resolve_sweep_direction` ignores stale `elev.direction` and resolves from `(req.src, req.direction)`, and `_simulate_queue_dropoffs` sets `dep_dir = Direction.IDLE` when no `stop_queue` (or non-same-floor target) dictates direction.
  3. In `baselines.py`, update `_effective_sweep_direction` to return `Direction.IDLE` when `_is_free_turnaround_at_door(elev)` is `True`.

### C2. `SmartDestinationDispatchAllocator._score_elevator` Penalizes Pre-Existing Overflow Instead of Newly Induced Overflow
- **Location:** `src/elevator_sim/allocators/smart_dd.py:436-467` (`_score_elevator`)
- **Empirical Finding:** `_score_elevator` unpacks `old_dropoffs, _ = self._simulate_queue_dropoffs(...)` (discarding `old_overflows`) and then applies `overflow_cost = self.overload_penalty_s * new_overflows`.
  - **Live Reproduction:** Car 0 at floor `1` (`8/10` pax onboard going `0 -> 14`, plus a `4`-pax waiting call at floor `10` so `old_overflows = 1` at floor `10`) receives a short `(2 -> 5, 1 pax)` call that fits (`9/10`) and alights at floor `5` **before** Car 0 even reaches floor `10`. Although assigning `(2 -> 5)` adds zero new overflow (`old_o=1`, `new_o=1`), Car 0 is hit with the full `+120.0 s` overload penalty (`153.18` vs Car 1 `33.05` deadheading from floor `14`).
- **Exact Fix:** Track `old_dropoffs, old_overflows = self._simulate_queue_dropoffs(...)` and compute `added_overflows = max(0, new_overflows - old_overflows)` (`overflow_cost = self.overload_penalty_s * added_overflows`).

---

## 3. Important Fixes (Fix in M3.1)

### I1. `ProtectedAllocator` Reset Leakage, Uncoerced Metadata, and `AlgorithmLoader` Option Footguns (`loader.py`)
- **Location:** `src/elevator_sim/allocators/loader.py:191-263, 346-395`
- **Findings:**
  1. `ProtectedAllocator.on_simulation_start()` does not clear `self.faults` or reset `self.max_observed_ms = 0.0`, leaking run-1 faults/latency into subsequent runs after `SimulationEngine.reset()` (critical for M4 Web UI Reset & repeated benchmarks).
  2. `ProtectedAllocator.__init__` copies `getattr(inner, "name", ...)` / `"version"` without converting to `str`, allowing sloppy external plugins (e.g., `name = 42`) to corrupt `BenchmarkResult` or CLI formatting.
  3. `AlgorithmLoader._discover_allocator` checks `if hasattr(module, "ALLOCATOR_CLASS"):`, causing placeholder `ALLOCATOR_CLASS = None` in external templates to raise `AlgorithmLoadError` instead of falling through to class/function discovery.
  4. Calling `AlgorithmLoader.load_from_file(path, timeout_ms=10.0)` with default `wrap_protected=False` silently drops `timeout_ms`, `fallback`, and `abort_on_error`.
- **Exact Fix:**
  1. Clear `self.faults.clear()` and reset `self.max_observed_ms = 0.0` at the start of `ProtectedAllocator.on_simulation_start()`.
  2. Coerce `str(getattr(inner, "name", ...))` and `str(getattr(inner, "version", "1.0"))` (rejecting empty/whitespace names with fallback to class name).
  3. Only dispatch explicit `ALLOCATOR_CLASS` when `getattr(module, "ALLOCATOR_CLASS", None) is not None`.
  4. Raise `ValueError` in `AlgorithmLoader.load_from_file` if `wrap_protected=False` while any protection option (`timeout_ms is not None`, `fallback is not None`, or `abort_on_error is False`) is supplied.

### I2. `cli.py` Empty/Directory `--allocator` Misdirection & Uncaught `--out-json` `OSError`
- **Location:** `src/elevator_sim/cli.py:40-60, 241-278` (`resolve_allocator`, `main`)
- **Empirical Finding:**
  1. In `resolve_allocator("")`, `Path("").exists()` evaluates to `True` in Python (CWD `"."`), routing empty or directory specs into `AlgorithmLoader.load_from_file` (`AlgorithmLoadError: Plugin file not found: .`) instead of rejecting non-`.py` / invalid allocator specs cleanly.
  2. In `main()`, writing `--out-json` (`lines 267-276`) sits **outside** the `try ... except (AllocatorError, OSError, ValueError):` handler, so an unwritable or directory `--out-json` target crashes with an unhandled traceback instead of exiting cleanly with code `1`.
- **Exact Fix:**
  1. Check `cleaned.lower().endswith(".py") or candidate_path.is_file()` in `resolve_allocator` (and pass `timeout_ms=config.simulation.allocator_timeout_ms` from `run_benchmark_suite` when `timeout_ms is None` so protected `.py` plugins honor `--config` timeout budgets automatically).
  2. Move the `--out-json` write inside the `try ... except (AllocatorError, OSError, ValueError):` block in `main()`.

### I3. Guard Empty Fleet in `examples/sample_external_allocator.py`
- **Location:** `examples/sample_external_allocator.py:34-65`
- **Finding:** `LeastLoadedDestinationAllocator.allocate()` passes `building.elevators` straight into `min(...)` without guarding `if not building.elevators:`, yielding an opaque `ValueError: min() iterable argument is empty` instead of `AlgorithmExecutionError`.
- **Exact Fix:** Guard `if not building.elevators: raise AlgorithmExecutionError(...)`.

---

## 4. Test-Hardening Recommendations (Implement in M3.1)

- **R1 (`tests/integration/test_allocators_simulation.py`):** Extend `test_smart_dd_outperforms_fcfs_and_nearest_on_stress_wave_benchmarks` to verify `SmartDestinationDispatchAllocator` also beats `SCANLookAllocator` on `default_building.json` (`180 s` `stress_wave` across seeds `42`, `101`).
- **R2 (`tests/unit/test_smart_dd.py`, `test_algorithm_loader.py`, `test_cli_and_sample_plugin.py`):** Add targeted TDD regression tests for:
  - `C1` (empty `DOORS_OPENING` car at floor `0` beats Car `1` idle at floor `1` without phantom extra stop in both `SmartDD` and `SCANLook`)
  - `C2` (`old_overflows = 1` does not spuriously penalize an unrelated short call that induces `0` added overflow)
  - `I1` (`ProtectedAllocator` clears `faults` on `on_simulation_start`, coerces non-str `name`, handles `ALLOCATOR_CLASS = None`, rejects `timeout_ms` when `wrap_protected=False`)
  - `I2` (`cli.py` rejects `--allocator ""` and directory paths cleanly; `--out-json` pointed at an existing directory exits with code `1` and stderr message).

---

## 5. M3.1 Execution Plan

1. **Step 1 (TDD Red):** Add failing regression tests for `C1`, `C2`, `I1`, `I2`, `R1`, and `R2`.
2. **Step 2 (TDD Green):** Apply exact fixes in `smart_dd.py`, `baselines.py`, `loader.py`, `cli.py`, and `examples/sample_external_allocator.py`.
3. **Step 3 (Verification Gate):** Run `.\.venv\Scripts\pytest.exe -v` and `.\.venv\Scripts\ruff.exe check src tests` (100% pass, zero skipped assertions, clean ruff).
4. **Step 4 (Close & Push):** Update `M3.1 Status` banner in `docs/M3_REVIEW.md` to Implemented, commit, and push to `origin/main` before beginning M4.
