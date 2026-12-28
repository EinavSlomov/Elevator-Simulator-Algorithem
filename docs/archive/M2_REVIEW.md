# Milestone M2 Code Review & Remediation Checklist (`28% → 42%`)

**Reviewed Range:** `44975f7..10f43a3` (M2 Phases 1–5)  
**Spec Reference:** [2026-11-30-smart-elevator-simulator-design.md](superpowers/specs/2026-11-30-smart-elevator-simulator-design.md)  
**Plan Reference:** [M2-stress-generator.md](superpowers/plans/M2-stress-generator.md)  
**Roadmap Reference:** [MASTER_ROADMAP.md](MASTER_ROADMAP.md)  
**Baseline Verification:** `109 passed` (`pytest`), `All checks passed!` (`ruff check src tests`), clean working tree on `main`  
**Verdict:** **Ready for M3 after a focused M2.1 hardening pass** (`2 Critical`, `3 Important`, `2 Test-Hardening Recommendations`)

> **M2.1 Status (Implemented):** All Critical (`C1–C2`), Important (`I1–I3`), and Test-Hardening (`R1–R2`) findings below have been implemented with TDD regression tests and verified passing (`114 passed`, `ruff` clean).

---

## 1. Strengths (What M2 Did Well)

1. **Clean Separation of Analytical Scaling, Stochastic Thinning, and I/O:** Keeping [scaling.py](../../src/elevator_sim/generator/scaling.py), [request_generator.py](../../src/elevator_sim/generator/request_generator.py), and [io.py](../../src/elevator_sim/generator/io.py) decoupled makes formulas directly testable without RNG noise and keeps every module cohesive and concise.
2. **Verified Empirical Stress Calibration:** On `configs/stress_heavy_6elev.json` (6 elevators, `-2..20` floors, `EXTREME` `stress_wave` over 300s), the baseline round-robin allocator completes with `unserved_requests == 0` while triggering genuine `capacity_overflow_count > 0`, and `INTERFLOOR_RANDOM` with `E[G] = 3.0` tracks `base_passenger_rate_pps` closely (`0.4214` vs `0.4392 pax/s`, ratio `0.959`).
3. **Deterministic Isolation & Save/Reload Parity:** `RequestGenerator` uses an isolated `random.Random(seed)` instance (zero global RNG mutation), and raw vs CSV-reloaded vs JSON-reloaded runs produce byte-identical Ex3 Item 10 CSV logs and identical `BenchmarkResult` metrics.
4. **Ex3 Item 7 Interoperability:** `io.py` cleanly supports both canonical 6-column LF UTF-8 CSV/envelope JSON and compact 3-column `time,src,target` CSV / bare JSON arrays, including Unicode paths and BOM-prefixed CSVs.

---

## 2. Critical Fixes (Must Fix Before M3)

### C1. Post-Clamp `round(..., 2)` Can Exceed `capacity_kg` or Round Synthetic Weights to `0.0`
- **Location:** `src/elevator_sim/generator/request_generator.py:131-143` (`_sample_group_weight_kg`)
- **Empirical Finding:** `_sample_group_weight_kg` computes `round(min(raw_w, self.config.elevators.capacity_kg), 2)`. When `capacity_kg` has >2 decimal places whose 3rd digit rounds upward (e.g., `capacity_kg = 299.996`), `min(raw_w, 299.996)` returns `299.996`, and `round(299.996, 2)` returns `300.0 > 299.996`!
  - **Live Reproduction:** Running `RequestGenerator` with `capacity_kg = 299.996, avg_passenger_weight_kg = 74.99, max_group_size = 4` produced **`4/16` requests rejected by `Building.validate_request()`** (`ValueError: req.weight_kg (300.0) exceeds capacity_kg (299.996)`).
  - Similarly, if `avg_passenger_weight_kg` or `capacity_kg` is `< 0.005` (valid under `gt=0.0`), `round(..., 2)` yields `0.0` and crashes `CallRequest.__post_init__`.
- **Why It Matters (M3–M5):** Violates M2 Global Constraint #4 (*"Every generated call must pass `Building.validate_request()`"*).
- **Exact Fix:**
  ```python
  clamped = min(raw_w, self.config.elevators.capacity_kg)
  rounded = round(clamped, 2)
  if rounded <= 0.0 or rounded > self.config.elevators.capacity_kg:
      return clamped
  return rounded
  ```

### C2. Silent Data Loss on Unknown/Misspelled CSV Columns, JSON Keys, and Unvalidated JSON Envelope Metadata
- **Location:** `src/elevator_sim/generator/io.py:95-172, 224-241, 294-315`
- **Empirical Finding:**
  1. `load_requests_csv` and `load_requests_json` never reject unknown keys. A typo such as `passanger_count` or `wieght_kg` in a CSV header or `{"time": 1.0, "src": 0, "target": 5, "passengers": 4}` in JSON is silently ignored, loading `passenger_count=1` and default weight with zero error—directly contradicting M0's strict `extra="forbid"` philosophy.
  2. `load_requests_json` ignores envelope `schema_version` and `request_count`: a corrupted/truncated envelope with `"schema_version": "2.0"` or `"request_count": 99` alongside 1 item loads without error.
- **Why It Matters (M3 CLI / External Grader Files):** Silent schema drift corrupts benchmark inputs without warning.
- **Exact Fix:**
  1. Define `_ALLOWED_REQUEST_FIELDS = frozenset({"id", "call_time", "time", "src", "target", "passenger_count", "weight_kg"})` and reject any unknown field in both `load_requests_csv` (header validation) and `_parse_raw_records` (per-record validation for JSON).
  2. In `load_requests_json`, if the envelope dict specifies `"schema_version"`, require `"1.0"`; if it specifies `"request_count"`, require a strict `int` equal to `len(raw_items)`.

---

## 3. Important Fixes (Fix in M2.1)

### I1. `save_requests_*` / `requests_to_*` Can Serialize Duplicate Request IDs into Unloadable Files
- **Location:** `src/elevator_sim/generator/io.py:175-199, 249-285`
- **Finding:** `requests_to_csv_string` and `requests_to_json_dict` do not check `req.id` uniqueness before serializing, allowing callers to write files that immediately fail `load_requests_*` with `duplicate request id`.
- **Exact Fix:** Add `_validate_unique_request_ids(requests: Sequence[CallRequest]) -> None` and invoke it in both `requests_to_csv_string` and `requests_to_json_dict`.

### I2. Boolean Type Coercion in `generate(seed=...)`, `_validate_unit_interval(u)`, and Missing `seed` Override in `summary()`
- **Location:** `src/elevator_sim/generator/request_generator.py:49-54, 84-93`, `src/elevator_sim/generator/scaling.py:51-54`
- **Finding:**
  1. Python's `bool` subclasses `int`, so `RequestGenerator.generate(seed=True)` silently seeds with `1`, and `profile_intensity_factor(..., True, ...)` silently evaluates `u = 1.0`.
  2. `RequestGenerator.summary()` always reports `config.simulation.random_seed` and offers no optional `seed: int | None = None` override for M3 CLI / M4 UI callers running custom seeds.
- **Exact Fix:**
  1. Reject `isinstance(u, bool) or not isinstance(u, (int, float))` in `_validate_unit_interval()`.
  2. Add `_resolve_seed(self, seed: int | None) -> int` rejecting `bool`/non-`int` seeds, and use it in both `generate(seed=None)` and `summary(seed=None)`.

### I3. AST Boundary Isolation Guard Misses Relative Upward Imports and Future Sibling Packages
- **Location:** `tests/unit/test_presets_and_boundaries.py:175-242`
- **Finding:** `_assert_directory_imports_isolated` checks `node.module` without checking `node.level > 0` (so `from ..web import app` would bypass `FORBIDDEN_CORE_INTERNAL_PREFIXES`), and `test_generator_has_zero_web_hardware_or_upward_imports` uses a 3-entry denylist instead of allowlisting only `elevator_sim.core` and `elevator_sim.generator`.
- **Exact Fix:** Reject `node.level > 1` on `ast.ImportFrom`, and enforce strict internal allowlists (`("elevator_sim.core",)` for `core/`, `("elevator_sim.core", "elevator_sim.generator")` for `generator/`).

---

## 4. Test-Hardening Recommendations (Implement in M2.1)

- **R1 (`tests/unit/test_generator.py`):** Add `test_empirical_passenger_rate_calibrates_with_group_size` verifying that `INTERFLOOR_RANDOM` with `group_arrival_probability=1.0, max_group_size=4` ($E[G] = 3.0$) matches `scaling_metrics.base_passenger_rate_pps` within `±15%` across 5 seeds.
- **R2 (`tests/unit/test_generator_io.py`):** Add round-trip coverage for empty request streams (`[]`) across both CSV and JSON, plus negative tests for duplicate IDs on save, unknown/misspelled CSV & JSON fields, mismatched JSON `request_count`, and unsupported `schema_version`.

---

## 5. M2.1 Execution Plan

1. **Step 1 (TDD Red):** Add failing regression tests covering `C1`, `C2`, `I1`, `I2`, `I3`, `R1`, and `R2` across `test_generator_scaling.py`, `test_generator.py`, `test_generator_io.py`, and `test_presets_and_boundaries.py`.
2. **Step 2 (TDD Green):** Implement exact fixes in `scaling.py`, `request_generator.py`, `io.py`, and `test_presets_and_boundaries.py`.
3. **Step 3 (Full Verification):** Run `.\.venv\Scripts\pytest.exe -v` and `.\.venv\Scripts\ruff.exe check src tests` (must pass 100% with zero warnings/skips).
4. **Step 4 (Close & Push):** Update the status banner in `docs/M2_REVIEW.md` to Implemented, commit all M2.1 hardening changes, and push to `origin/main`.
