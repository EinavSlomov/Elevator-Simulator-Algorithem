# M2: Scalable Stress-Test Benchmark Generator & Request I/O — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (Native) or superpowers:subagent-driven-development to implement this plan phase-by-phase. Steps use checkbox (`- [ ]`) syntax for tracking. Commit and push to `origin/main` at the end of every phase.

**Goal:** Implement a deterministic, fleet-scaled Non-Homogeneous Poisson Process (NHPP) `RequestGenerator` across all 5 traffic profiles and 4 difficulty levels, plus lossless CSV/JSON request I/O (including Ex3 Item 7 `time, src, target` compatibility) and end-to-end headless simulation verification for Milestone M2 (`28% → 42%`).

**Architecture:** `src/elevator_sim/generator/` consumes only pure-Python `elevator_sim.core` schemas/models (`SimulationConfig`, `Building`, `CallRequest`, `TrafficProfile`, `TrafficDifficulty`) and stdlib (`csv`, `dataclasses`, `io`, `json`, `math`, `pathlib`, `random`, `typing`), leaving `core/` untouched and decoupled from UI/hardware layers. Analytical fleet-throughput scaling (`scaling.py`) feeds Lewis–Shedler NHPP thinning (`request_generator.py`) and deterministic CSV/JSON persistence (`io.py`).

**Tech Stack:** Python 3.12 (`>=3.11`), Pydantic v2 (`SimulationConfig` from M0), M1 `Building` & `SimulationEngine`, stdlib (`csv`, `dataclasses`, `json`, `math`, `pathlib`, `random`), `pytest`, `ruff`.

**Spec, Roadmap & M1 Baseline:**
- `docs/superpowers/specs/2026-11-30-smart-elevator-simulator-design.md` (Sections 5, 6.1, 6.7, 9, 10; Ex3 Item 7)
- `docs/MASTER_ROADMAP.md` (Milestone M2, `28% → 42%`)
- `docs/M1_REVIEW.md` (M1.1 verified baseline: `86 passed`, `Building.validate_request` enforces single-car capacity & floor bounds)

---

## Global Constraints

- **Core Isolation Preserved (Invariant #1):** `src/elevator_sim/core/` must remain untouched with zero imports from `generator/`. Conversely, `src/elevator_sim/generator/` may import **only** from `elevator_sim.core` and Python stdlib (never `fastapi`, `uvicorn`, `web`, `cli`, or `allocators`), enforced by an AST boundary test.
- **Deterministic Reproducibility (Invariant #5):** `RequestGenerator` uses an isolated `random.Random(seed)` instance per generation call (defaulting to `config.simulation.random_seed`) and never mutates global `random` module state. Identical `(SimulationConfig, seed)` inputs produce byte-identical request lists, CSV strings, and JSON payloads.
- **Fleet-Count Scaling (`traffic.scale_with_elevators`):** Target passenger throughput scales linearly with active car count $M_{\text{eff}} = \text{config.elevators.count}$ when `scale_with_elevators=True`, or $M_{\text{eff}} = 1$ when `scale_with_elevators=False`.
- **Every Generated Call Must Pass Engine Validation:** Every generated `CallRequest` satisfies `min_floor <= src, target <= max_floor`, `src != target`, `call_time >= 0.0`, `1 <= passenger_count <= max_group_size <= capacity_passengers`, and `0 < weight_kg <= capacity_kg` (strictly compatible with `Building.validate_request()` and `SimulationEngine`).
- **Windows UTF-8 & LF Hygiene:** All file I/O specifies `encoding="utf-8"` (with `utf-8-sig` tolerated on CSV reads) and writes Unix `\n` (`newline="\n"`, `lineterminator="\n"`). All Python/test runs use `.venv\Scripts\python.exe`, `.venv\Scripts\pytest.exe`, and `.venv\Scripts\ruff.exe`.

## Review Focus

1. **Group-Size Rate Inflation (`λ_pax` vs `λ_calls`):** Generating Poisson arrivals directly at $\lambda_{\text{pax}} = \rho \cdot \mu_{\text{fleet}}$ while each call carries average group size $E[G] > 1$ silently multiplies passenger load by $E[G]$ (turning `heavy` $\rho = 0.85$ into `1.28` overflow). Call arrival rate MUST divide by $E[G]$ so generated passenger throughput calibrates cleanly to $\lambda_{\text{pax}}$.
2. **Gaussian Group Weight Exceeding `capacity_kg`:** `SimulationConfig` checks `max_group_size * avg_passenger_weight_kg <= capacity_kg`, leaving no margin for $+2\sigma$ Gaussian samples (`weight_std_kg = 12.0`). A sampled 4-pax group could sum above `capacity_kg` and trigger `Building.validate_request()` rejection in `SimulationEngine`. Generated weights must be floored cleanly and capped at `elevators.capacity_kg`.
3. **Micro-Building & Basement Edge Topologies (`num_floors == 2` and `min_floor < 0`):** On a 2-floor building (`[0, 1]`, `lobby=0`), there is only 1 non-lobby floor, making `interfloor` (`non_lobby -> non_lobby`, `src != target`) impossible without fallback (`lobby <-> non_lobby`). On basement buildings (`-2..20`, `lobby=0`), negative floors must still receive traffic alongside upper floors without invalid `src == target`.
4. **Ex3 Item 7 Interop vs Canonical 6-Column CSV:** External test/class files may use compact 3-column `time,src,target` (or `call_time,src,target`) CSVs or bare JSON arrays alongside canonical 6-column `id,call_time,src,target,passenger_count,weight_kg` CSVs and envelope JSON. `generator/io.py` must import both formats seamlessly, assign missing `id`/`passenger_count`/`weight_kg` cleanly, and still reject invalid bounds (`src == target`, duplicate IDs, non-finite numbers).
5. **Short Duration / Extreme Burst Consistency:** Very short `duration_s` (`1.0 s`) or zero `weight_std_kg` must not fail rounding/clamping invariants, raise empty-range errors, or violate monotonic `call_time` ordering; meanwhile `extreme` waves on multi-elevator presets must complete with `unserved_requests == 0` in `SimulationEngine`.

---

## Organized M2 File Structure

```text
src/elevator_sim/generator/
├── __init__.py               # Phase 3 (finalized): Public generator & request I/O exports
├── scaling.py                # Phase 1: Kinematic RTT estimator, mu_fleet, rho tiers, intensity curves
├── request_generator.py      # Phase 2: NHPP Lewis-Shedler thinning, 5 OD profiles, RequestGenerator
└── io.py                     # Phase 3: CSV (6-col & Ex3 time,src,target) & JSON load/save + validation

examples/
└── sample_requests.csv       # Phase 5: Checked-in deterministic Ex3 Item 7 sample benchmark stream

tests/
├── unit/
│   ├── test_generator_scaling.py    # Phase 1: Analytical RTT, linear fleet scaling, intensity curves
│   ├── test_generator.py            # Phase 2: Determinism, scaling monotonicity, 5 profiles, edge bounds
│   ├── test_generator_io.py         # Phase 3: CSV/JSON round-trip, Ex3 3-col compat, malformed rejection
│   └── test_presets_and_boundaries.py # Phase 4: AST isolation check for generator/
└── integration/
    ├── __init__.py
    └── test_generator_simulation.py # Phase 4: All 5 profiles x 3 presets + CSV/JSON reload parity in Engine
```

---

## Implementation & Testing Methodology

1. **Pure Math / Stochastic / I/O Separation:** Separating analytical capacity & intensity formulas (`scaling.py`) from RNG sampling (`request_generator.py`) and persistence (`io.py`) keeps every module under ~200 lines and allows exact deterministic unit verification of formulas separately from statistical checks.
2. **Strict Red → Green → Lint Per Phase:** Every phase begins by authoring targeted failing tests (including Review Focus edge-case tests), confirms failure via `pytest`, implements minimal cohesive code, passes full `pytest` + `ruff check src tests`, and commits/pushes to `origin/main`.
3. **Seed-Isolated Statistical & Property Testing:** Statistical profile/scaling assertions in unit tests average or run over sufficient duration (`>= 300s` or multiple seeds) to prevent flaky false failures while catching regressions in direction bias, phase shifts, and monotonic fleet scaling (`2 → 4 → 8` elevators).
4. **End-to-End Engine Invariant Verification:** Phase 4 feeds real `RequestGenerator` streams across all 5 profiles and existing repository presets (`default_building.json`, `stress_small_2elev.json`, `stress_heavy_6elev.json`) through `SimulationEngine` and verifies `unserved_requests == 0`, Item 10 CSV consistency, and exact telemetry parity across raw generation vs CSV/JSON save-and-reload.

---

## Phase Partitioning

| Phase | Band Impact | Deliverable | Primary Verification File |
| :---: | :---: | :--- | :--- |
| **Phase 1** | `+3%` | Analytical kinematic RTT estimator, $\mu_{\text{fleet}}$, difficulty calibration, $E[G]$ & NHPP shape curves (`scaling.py`) | `tests/unit/test_generator_scaling.py` |
| **Phase 2** | `+5%` | Lewis–Shedler NHPP thinning, 5 OD profile samplers, capacity-safe group weights, `RequestGenerator` (`request_generator.py`) | `tests/unit/test_generator.py` |
| **Phase 3** | `+3%` | Canonical 6-col + Ex3 `time,src,target` CSV/JSON serialization, validation & package exports (`io.py`, `__init__.py`) | `tests/unit/test_generator_io.py` |
| **Phase 4** | `+2%` | Multi-fleet end-to-end `SimulationEngine` matrix (5 profiles × 3 presets), reload parity, AST boundary guard | `tests/integration/test_generator_simulation.py` |
| **Phase 5** | `+1%` | Checked-in `examples/sample_requests.csv`, README/Roadmap update (`42%`), final M2 verification gate | Full `pytest` + `ruff` |

---

## Phase 1 (Task 1): Package Skeleton & Analytical Fleet-Throughput Scaling (`scaling.py`)

**Files:**
- Create: `src/elevator_sim/generator/__init__.py` (initial stub exporting Phase 1 symbols)
- Create: `src/elevator_sim/generator/scaling.py`
- Create: `tests/unit/test_generator_scaling.py`

**Interfaces:**
- Consumes (M0 `elevator_sim.core.config`): `BuildingConfig`, `DoorsConfig`, `ElevatorsConfig`, `SimulationConfig`, `TrafficConfig`, `TrafficDifficulty`, `TrafficProfile`.
- Produces in `src/elevator_sim/generator/scaling.py`:
  - `DifficultyParams(@dataclass(frozen=True, slots=True))`: `(load_factor: float, peak_burst_factor: float)`
  - `DIFFICULTY_PARAMS: dict[TrafficDifficulty, DifficultyParams]`
  - `FleetScalingMetrics(@dataclass(frozen=True, slots=True))`:
    - `effective_elevators: int`
    - `nominal_stops: int`
    - `rtt_est_s: float`
    - `fleet_capacity_pps: float`
    - `difficulty_load_factor: float`
    - `base_passenger_rate_pps: float`
    - `expected_group_size: float`
    - `base_call_rate_cps: float`
    - `peak_multiplier: float`
    - `max_call_rate_cps: float`
  - `estimate_round_trip_time_s(building: BuildingConfig, elevators: ElevatorsConfig, doors: DoorsConfig) -> float`
  - `expected_group_size(traffic: TrafficConfig) -> float`
  - `composite_wave_phase(u: float) -> tuple[TrafficProfile, float]` *(returns active sub-profile & burst probability boost for normalized $u \in [0, 1]$)*
  - `profile_intensity_factor(profile: TrafficProfile, u: float, difficulty: TrafficDifficulty) -> float`
  - `compute_fleet_scaling(config: SimulationConfig) -> FleetScalingMetrics`
  - `max_profile_intensity_factor(profile: TrafficProfile, difficulty: TrafficDifficulty) -> float`

### Locked Mathematical Formulas
1. **Kinematics-Aware Nominal RTT (`estimate_round_trip_time_s`):**
   - Shaft span $H = (F_{\max} - F_{\min}) \cdot h$; nominal stop count $K_{\text{stops}} = \min(F_{\max} - F_{\min}, 4)$; nominal round-trip legs $n_{\text{legs}} = \max(2, K_{\text{stops}})$; per-leg distance $d_{\text{leg}} = 2H / n_{\text{legs}}$.
   - Average stop dwell overhead: $\bar{t}_{\text{stop}} = t_{\text{open}} + t_{\text{min\_dwell}} + t_{\text{close}}$.
   - Single-leg kinematic time (matches M1's continuous trapezoidal/triangular profile):
     - Critical triangular threshold $d_{\text{tri}} = v_{\max}^2 / a_{\max}$.
     - If $d_{\text{leg}} \ge d_{\text{tri}}$: $t_{\text{leg}} = \frac{d_{\text{leg}}}{v_{\max}} + \frac{v_{\max}}{a_{\max}}$.
     - Else: $t_{\text{leg}} = 2 \sqrt{\frac{d_{\text{leg}}}{a_{\max}}}$.
   - Total $\text{RTT}_{\text{est}} = n_{\text{legs}} \cdot (t_{\text{leg}} + \bar{t}_{\text{stop}})$. (Matches $\approx 70.4\text{ s}$ for `default_building.json` and smoothly handles short 2-floor shafts).
2. **Fleet Throughput & Load Calibration:**
   - $M_{\text{eff}} = \text{config.elevators.count}$ if `config.traffic.scale_with_elevators` else `1`.
   - $\mu_{\text{fleet}} = \frac{M_{\text{eff}} \cdot C_{\text{pax}}}{\text{RTT}_{\text{est}}}$.
   - Difficulty parameters:
     - `LIGHT`: $\rho = 0.40$, burst $= 1.00$
     - `NORMAL`: $\rho = 0.65$, burst $= 1.00$
     - `HEAVY`: $\rho = 0.85$, burst $= 1.00$
     - `EXTREME`: $\rho = 1.10$, burst $= 1.40 / 1.10$ ($\approx 1.2727$, reaching $1.40 \cdot \mu_{\text{fleet}}$ burst rate)
   - $\lambda_{\text{base, pax}} = \rho \cdot \mu_{\text{fleet}}$ (passengers / second).
   - Expected group size *(Review Focus #1)*:
     - If `max_group_size == 1`: $E[G] = 1.0$.
     - Else: $E[G] = (1 - p_{\text{group}}) \cdot 1.0 + p_{\text{group}} \cdot \frac{2 + G_{\max}}{2}$.
   - Baseline call rate: $\lambda_{\text{base, calls}} = \lambda_{\text{base, pax}} / E[G]$.
3. **Time-Varying Intensity Multipliers $m(u)$ for $u = t / \text{duration\_s} \in [0, 1]$:**
   - `MORNING_UP_PEAK` & `EVENING_DOWN_PEAK`: $m_0(u) = 0.50 + 1.00 \cdot \exp\!\left(-\left(\frac{u - 0.50}{0.22}\right)^2\right)$ (peaks at $1.50$ in middle third).
   - `LUNCH_TWO_WAY`: $m_0(u) = 0.70 + 0.60 \cdot \sin(\pi u)$ (peaks at $1.30$).
   - `INTERFLOOR_RANDOM`: $m_0(u) = 1.00$ (uniform Poisson).
   - `STRESS_WAVE`: 3-phase wave:
     - $0.00 \le u < 0.35$: sub-profile `MORNING_UP_PEAK`, $m_0(u) = 0.75 + 0.65 \cdot \sin\!\left(\frac{\pi u}{0.35}\right)$, group-prob scale `1.0`.
     - $0.35 \le u < 0.70$: sub-profile `LUNCH_TWO_WAY`, $m_0(u) = 0.85 + 0.55 \cdot \sin\!\left(\frac{\pi (u - 0.35)}{0.35}\right)$, group-prob scale `1.35`.
     - $0.70 \le u \le 1.00$: sub-profile `EVENING_DOWN_PEAK`, $m_0(u) = 0.85 + 0.75 \cdot \sin\!\left(\frac{\pi (u - 0.70)}{0.30}\right)$, group-prob scale `1.0`.
   - For `EXTREME` difficulty, peak wave modulation scales by `peak_burst_factor` ($\approx 1.273$ on `STRESS_WAVE` surges or peak bell/bump) and `max_profile_intensity_factor()` gives an exact analytical upper bound $\lambda_{\max}$ for Lewis–Shedler thinning (always $\ge \sup_{u \in [0, 1]} m(u)$).

- [ ] **Step 1: Write failing tests in `tests/unit/test_generator_scaling.py` (TDD Red)**
  Include concrete assertions for:
  - `test_rtt_est_matches_trapezoidal_and_short_triangular_buildings`: verifies exact RTT for `default_building.json` ($\approx 70.4\text{ s}$) and a 2-floor triangular building (`min_floor=0, max_floor=1`).
  - `test_fleet_capacity_scales_linearly_with_elevators_and_respects_flag`: checks `count=2, 4, 8` strictly doubles `fleet_capacity_pps` and `base_call_rate_cps`; when `scale_with_elevators=False`, `effective_elevators == 1` regardless of fleet size.
  - `test_difficulty_ordering_and_expected_group_calibration` *(Review Focus #1)*: `light < normal < heavy < extreme` on `base_passenger_rate_pps`; `base_call_rate_cps * expected_group_size == pytest.approx(base_passenger_rate_pps)` cleanly across `max_group_size in {1, 4}` and `group_arrival_probability in {0.0, 0.25, 1.0}`.
  - `test_intensity_curves_bounded_by_analytical_upper_bound`: samples `u` on a dense grid `[0.0, 0.001, ..., 1.0]` across all 5 profiles and 4 difficulties, verifying `0.0 < profile_intensity_factor(...) <= max_profile_intensity_factor(...)` everywhere and verifying `morning_up_peak` peaks in the middle third (`0.33 <= u <= 0.67`) while `stress_wave` steps through `MORNING_UP_PEAK -> LUNCH_TWO_WAY -> EVENING_DOWN_PEAK`.

- [ ] **Step 2: Run tests to verify they fail**
  Run: `.\.venv\Scripts\pytest.exe tests/unit/test_generator_scaling.py -v`
  Expected: FAIL (`ModuleNotFoundError: No module named 'elevator_sim.generator'`).

- [ ] **Step 3: Implement `src/elevator_sim/generator/scaling.py` and initial `src/elevator_sim/generator/__init__.py`**
  Keep formulas exact, pure, and documented with concise docstrings.

- [ ] **Step 4: Run verification & lint**
  Run:
  ```powershell
  .\.venv\Scripts\pytest.exe -v
  .\.venv\Scripts\ruff.exe check src tests
  ```
  Expected: All existing 86 tests + new scaling tests PASS, and `ruff` reports `All checks passed!`.

- [ ] **Step 5: Commit & push Phase 1**
  ```powershell
  git add src/elevator_sim/generator/__init__.py src/elevator_sim/generator/scaling.py tests/unit/test_generator_scaling.py
  git commit -m "feat(m2): add analytical fleet scaling, RTT estimator, and NHPP intensity curves"
  git push origin main
  ```

---

## Phase 2 (Task 2): NHPP Thinning Engine, 5 Traffic Profiles & `RequestGenerator` (`request_generator.py`)

**Files:**
- Create: `src/elevator_sim/generator/request_generator.py`
- Modify: `src/elevator_sim/generator/__init__.py`
- Create: `tests/unit/test_generator.py`

**Interfaces:**
- Consumes: `SimulationConfig`, `Building`, `CallRequest`, `TrafficDifficulty`, `TrafficProfile` (`elevator_sim.core`); `compute_fleet_scaling`, `profile_intensity_factor`, `composite_wave_phase`, `max_profile_intensity_factor`, `FleetScalingMetrics` (`scaling.py`).
- Produces in `src/elevator_sim/generator/request_generator.py`:
  - `RequestGenerator`:
    - `__init__(self, config: SimulationConfig)`
    - `scaling_metrics: FleetScalingMetrics` (cached/computed cleanly)
    - `generate(self, seed: int | None = None) -> list[CallRequest]`
    - `summary(self) -> dict[str, Any]` *(returns seed, scaling metrics, profile, duration for UI/benchmarks)*
  - Re-exports `FleetScalingMetrics`, `compute_fleet_scaling`, `estimate_round_trip_time_s` for caller convenience.

### Locked Generation Algorithms & Edge Rules
1. **Lewis–Shedler NHPP Thinning (`_sample_arrival_times`):**
   - Initialize isolated RNG `rng = random.Random(seed if seed is not None else self.config.simulation.random_seed)`.
   - Compute $\lambda_{\max} = \text{metrics.max\_call\_rate\_cps}$. If $\lambda_{\max} \le 0$ or `duration_s <= 0`, return `[]`.
   - Thinning loop starting at $t = 0.0$:
     - Draw $E \sim \text{Exp}(\lambda_{\max})$ via `-math.log(max(1.0 - rng.random(), 1e-12)) / lambda_max`; set $t \leftarrow t + E$.
     - Stop when $t \ge \text{duration\_s}$.
     - Evaluate instantaneous call rate $\lambda(t) = \text{base\_call\_rate\_cps} \cdot \text{profile\_intensity\_factor}(\text{profile}, t / \text{duration\_s}, \text{difficulty})$.
     - Accept $t$ with probability $\lambda(t) / \lambda_{\max}$.
   - Quantize timestamps safely (`round(t, 4)` clamped to `[0.0, duration_s - 1e-4]` and ensuring `t_q >= prev_t_q` so `requests` is strictly non-decreasing in `call_time`).
2. **Group Size & Capacity-Safe Passenger Weights *(Review Focus #1 & #2)*:**
   - For each accepted timestamp $t_i$:
     - Determine active sub-profile & group multiplier at $u = t_i / \text{duration\_s}$ (`composite_wave_phase` when `STRESS_WAVE`, else `(config.traffic.profile, 1.0)`).
     - Effective `p_group = min(1.0, traffic.group_arrival_probability * group_boost)`.
     - If `traffic.max_group_size > 1` and `rng.random() < p_group`: draw `pax = rng.randint(2, traffic.max_group_size)`; else `pax = 1`.
     - Draw individual passenger weights `avg_w = traffic.avg_passenger_weight_kg`, `std_w = traffic.weight_std_kg`, minimum positive per-person weight `min_person_w = min(20.0, avg_w * 0.4)` (ensures $> 0$ even for tiny synthetic configs):
       `raw_w = sum(max(min_person_w, rng.gauss(avg_w, std_w)) if std_w > 0.0 else avg_w for _ in range(pax))`.
     - **Capacity clamp (`capacity_kg`):** Clamp `weight_kg = round(min(raw_w, config.elevators.capacity_kg), 2)` so **no** random $+3\sigma$ Gaussian tail can ever cause `Building.validate_request` to reject a generated call!
3. **Origin-Destination Floor Sampling Across All 5 Profiles *(Review Focus #3)*:**
   - Floor partition helpers precomputed cleanly on `[min_floor, max_floor]`:
     - `all_floors = list(range(min_floor, max_floor + 1))`
     - `lobby = building.lobby_floor`
     - `non_lobby = [f for f in all_floors if f != lobby]`
     - Helpers:
       - `_pick_distinct_pair(rng, floors)` -> raises only if `< 2` floors (impossible by `BuildingConfig` invariant `max_floor > min_floor`).
       - `_sample_from_lobby(rng)` -> `(lobby, rng.choice(non_lobby))`
       - `_sample_to_lobby(rng)` -> `(rng.choice(non_lobby), lobby)`
       - `_sample_interfloor(rng)` -> if `len(non_lobby) >= 2`, `tuple(rng.sample(non_lobby, 2))`; else fall back safely to `_sample_from_lobby` or `_sample_to_lobby` with equal probability (solves `num_floors == 2` cleanly!).
   - Profile OD probabilities (acting on `(p_from_lobby, p_to_lobby, p_interfloor)`):
     - `MORNING_UP_PEAK`: `(0.85, 0.05, 0.10)`
     - `EVENING_DOWN_PEAK`: `(0.05, 0.85, 0.10)`
     - `LUNCH_TWO_WAY`: `(0.40, 0.40, 0.20)`
     - `INTERFLOOR_RANDOM`: uniform `_pick_distinct_pair(rng, all_floors)`
     - `STRESS_WAVE`: delegates dynamically to active sub-profile (`MORNING_UP_PEAK` in `[0, 0.35)`, `LUNCH_TWO_WAY` in `[0.35, 0.70)`, `EVENING_DOWN_PEAK` in `[0.70, 1.0]`).
   - Instantiate `CallRequest(id=idx, call_time=ts, src=src, target=target, passenger_count=pax, weight_kg=weight_kg)` with 1-based sequential `id`.

- [ ] **Step 1: Write failing tests in `tests/unit/test_generator.py` (TDD Red)**
  Include concrete assertions for:
  - `test_generator_deterministic_and_isolated_from_global_rng`: same `(cfg, seed)` produces identical request lists; explicit `seed=999` overrides `cfg.simulation.random_seed`; generating does NOT disturb Python's global `random.random()` sequence.
  - `test_scaling_monotonicity_across_elevator_counts`: for `count in (2, 4, 8)` with `scale_with_elevators=True`, total generated passengers increases strictly monotonically across seeds `[1, 2, 3]`; with `scale_with_elevators=False`, counts remain invariant to `count` (`2` vs `8`).
  - `test_all_five_profiles_statistical_characteristics`:
    - `MORNING_UP_PEAK`: `>= 75%` of calls have `src == lobby_floor`.
    - `EVENING_DOWN_PEAK`: `>= 75%` of calls have `target == lobby_floor`.
    - `LUNCH_TWO_WAY`: substantial fractions both departing lobby (`>= 25%`) and arriving at lobby (`>= 25%`).
    - `INTERFLOOR_RANDOM`: spans multiple origins and destinations (`len({r.src for r in reqs}) >= 5`).
    - `STRESS_WAVE`: in `[0, 0.35D)` lobby-out > lobby-in; in `[0.70D, D)` lobby-in > lobby-out.
  - `test_two_floor_and_basement_buildings_preserve_all_invariants` *(Review Focus #3)*:
    - 2-floor building (`min_floor=0, max_floor=1`, all 5 profiles including `interfloor_random`): every call satisfies `src in {0, 1}`, `target in {0, 1}`, `src != target`.
    - Basement building (`min_floor=-2, max_floor=10, lobby_floor=0`): negative floors `-2, -1` appear among generated OD pairs, all `Building.validate_request(r)` pass, `call_time` monotonic non-decreasing, sequential `id == 1..N`.
  - `test_tight_weight_cap_never_exceeds_capacity_kg` *(Review Focus #2)*: config with `capacity_passengers=4, capacity_kg=300.0, avg_passenger_weight_kg=75.0, weight_std_kg=25.0, group_arrival_probability=1.0, max_group_size=4` passes `Building(cfg).validate_request(r)` for 100% of generated requests across extreme `duration_s=600.0` (never exceeding `capacity_kg`).

- [ ] **Step 2: Run tests to verify they fail**
  Run: `.\.venv\Scripts\pytest.exe tests/unit/test_generator.py -v`
  Expected: FAIL (`ModuleNotFoundError: No module named 'elevator_sim.generator.request_generator'`).

- [ ] **Step 3: Implement `src/elevator_sim/generator/request_generator.py` and update `src/elevator_sim/generator/__init__.py`**
  Implement `RequestGenerator`, Lewis–Shedler thinning, profile OD samplers, and capacity-clamped weights cleanly.

- [ ] **Step 4: Run verification & lint**
  Run:
  ```powershell
  .\.venv\Scripts\pytest.exe -v
  .\.venv\Scripts\ruff.exe check src tests
  ```
  Expected: Full `pytest` suite passes and `ruff` reports `All checks passed!`.

- [ ] **Step 5: Commit & push Phase 2**
  ```powershell
  git add src/elevator_sim/generator/__init__.py src/elevator_sim/generator/request_generator.py tests/unit/test_generator.py
  git commit -m "feat(m2): add NHPP RequestGenerator with 5 traffic profiles and fleet scaling"
  git push origin main
  ```

---

## Phase 3 (Task 3): CSV & JSON Request Persistence + Ex3 Item 7 Interop (`io.py`)

**Files:**
- Create: `src/elevator_sim/generator/io.py`
- Modify: `src/elevator_sim/generator/__init__.py`
- Create: `tests/unit/test_generator_io.py`

**Interfaces:**
- Consumes: `SimulationConfig`, `Building`, `CallRequest`, `CallState` (`elevator_sim.core`); `RequestGenerator`, `Scaling` types as needed.
- Produces in `src/elevator_sim/generator/io.py`:
  - `REQUEST_CSV_HEADER: tuple[str, ...] = ("id", "call_time", "src", "target", "passenger_count", "weight_kg")`
  - `requests_to_csv_string(requests: Sequence[CallRequest]) -> str`
  - `save_requests_csv(requests: Sequence[CallRequest], path: str | Path) -> None`
  - `load_requests_csv(path: str | Path, *, config: SimulationConfig | None = None, default_avg_weight_kg: float = 75.0) -> list[CallRequest]`
  - `requests_to_json_dict(requests: Sequence[CallRequest], *, config: SimulationConfig | None = None) -> dict[str, Any]`
  - `save_requests_json(requests: Sequence[CallRequest], path: str | Path, *, config: SimulationConfig | None = None) -> None`
  - `load_requests_json(path: str | Path, *, config: SimulationConfig | None = None, default_avg_weight_kg: float = 75.0) -> list[CallRequest]`
  - `load_requests(path: str | Path, *, config: SimulationConfig | None = None, default_avg_weight_kg: float = 75.0) -> list[CallRequest]`
  - `save_requests(requests: Sequence[CallRequest], path: str | Path, *, config: SimulationConfig | None = None) -> None`
- Finalized `src/elevator_sim/generator/__init__.py` exports: `RequestGenerator`, `FleetScalingMetrics`, `estimate_round_trip_time_s`, `compute_fleet_scaling`, `REQUEST_CSV_HEADER`, `requests_to_csv_string`, `save_requests_csv`, `load_requests_csv`, `requests_to_json_dict`, `save_requests_json`, `load_requests_json`, `save_requests`, `load_requests`.

### Locked Serialization & Validation Rules
1. **Canonical 6-Column LF CSV + Ex3 3-Column `time,src,target` Support *(Review Focus #4)*:**
   - Export always writes header `id,call_time,src,target,passenger_count,weight_kg` using `csv.writer(..., lineterminator="\n")` and `target.write_text(..., encoding="utf-8", newline="\n")` (`call_time` `f"{req.call_time:.4f}"`, `weight_kg` `f"{req.weight_kg:.2f}"`).
   - Import (`load_requests_csv`) reads UTF-8 (`encoding="utf-8-sig"`, `newline=""`), strips header field whitespace, skips empty rows:
     - Requires `src`, `target`, and either `call_time` or `time` (if both exist and conflict, raise `ValueError`).
     - Supports omitted `id` (assigns sequential `1, 2, ...` starting above any explicit IDs), omitted `passenger_count` (defaults to `1`), and omitted `weight_kg` (defaults to `passenger_count * avg_weight`, where `avg_weight = config.traffic.avg_passenger_weight_kg` if `config` provided else `default_avg_weight_kg`).
     - Rejects unrecognized malformed rows (`src == target`, negative `call_time`, non-integer `src`/`target`/`id`, duplicate `id`, missing required columns, extra empty/non-numeric trailing tokens).
2. **JSON Envelope + Bare List Compatibility:**
   - `requests_to_json_dict` emits `{"schema_version": "1.0", "config_hash": config.config_hash() if config else None, "request_count": len(requests), "requests": [...]}` with `json.dumps(..., indent=2, ensure_ascii=False) + "\n"`.
   - `load_requests_json` accepts either `{"requests": [...]}` object or bare JSON array `[...]`, supporting `"time"` alias for `"call_time"`, defaulting optional `id`/`passenger_count`/`weight_kg` cleanly identically to CSV.
3. **Optional `SimulationConfig` Validation & Chronological Ordering:**
   - Whenever `config is not None`, validate every loaded `CallRequest` with `Building(config).validate_request(req)` (`min_floor..max_floor`, `<= capacity_passengers`, `<= capacity_kg`).
   - Sort returned list by `(req.call_time, req.id)` cleanly (preserving deterministic heap order) while checking uniqueness of `req.id`.

- [ ] **Step 1: Write failing tests in `tests/unit/test_generator_io.py` (TDD Red)**
  Include concrete assertions for:
  - `test_csv_round_trip_preserves_exact_fields_and_lf_endings`: generates requests with `RequestGenerator`, writes via `save_requests_csv`, asserts `b"\r\n" not in raw`, reloads via `load_requests_csv`, asserts exact field-for-field equality (`id, call_time, src, target, passenger_count, weight_kg`).
  - `test_json_envelope_and_bare_array_round_trip`: exports via `save_requests_json(..., config=cfg)` (checks `config_hash` metadata + `schema_version == "1.0"`), reloads cleanly, and tests loading a bare JSON array `[{"time": 1.5, "src": 0, "target": 5}]`.
  - `test_ex3_compact_three_column_csv_and_unicode_path_support` *(Review Focus #4)*: writes a compact `time,src,target` CSV to `tmp_path / "בקשות_בדיקה.csv"`, loads with `load_requests(..., config=cfg)`, verifies default `id`, `passenger_count=1`, `weight_kg == cfg.traffic.avg_passenger_weight_kg`.
  - `test_io_rejects_malformed_requests_and_config_violations`: verifies `ValueError` on `src == target`, duplicate `id`s, missing columns, invalid extension `.txt`, out-of-range floor / excess `passenger_count` when `config` supplied, and malformed JSON.

- [ ] **Step 2: Run tests to verify they fail**
  Run: `.\.venv\Scripts\pytest.exe tests/unit/test_generator_io.py -v`
  Expected: FAIL (`ModuleNotFoundError: No module named 'elevator_sim.generator.io'`).

- [ ] **Step 3: Implement `src/elevator_sim/generator/io.py` and finalize `src/elevator_sim/generator/__init__.py`**
  Implement lossless serialization, compact Ex3 CSV compatibility, unified `load_requests`/`save_requests`, and full public exports.

- [ ] **Step 4: Run verification & lint**
  Run:
  ```powershell
  .\.venv\Scripts\pytest.exe -v
  .\.venv\Scripts\ruff.exe check src tests
  ```
  Expected: All unit tests PASS and `ruff` reports `All checks passed!`.

- [ ] **Step 5: Commit & push Phase 3**
  ```powershell
  git add src/elevator_sim/generator/__init__.py src/elevator_sim/generator/io.py tests/unit/test_generator_io.py
  git commit -m "feat(m2): add deterministic CSV/JSON request I/O with Ex3 time,src,target support"
  git push origin main
  ```

---

## Phase 4 (Task 4): Multi-Fleet Simulation Engine Integration & Layer Boundary Guard

**Files:**
- Create: `tests/integration/__init__.py`
- Create: `tests/integration/test_generator_simulation.py`
- Modify: `tests/unit/test_presets_and_boundaries.py`

**Interfaces:**
- Consumes: `SimulationConfig`, `SimulationEngine` (`elevator_sim.core`), `RequestGenerator`, `load_requests`, `save_requests` (`elevator_sim.generator`).
- Verifies full end-to-end integration without modifying `core/` or `generator/` (unless empirical multi-fleet stress testing reveals a scaling calibration adjustment, which must be updated via TDD in `scaling.py` if needed).

### Integration & Boundary Coverage
1. **Generator Boundary Isolation (`test_presets_and_boundaries.py`):**
   - Assert `elevator_sim.generator.__all__` exports all public M2 APIs cleanly.
   - Extend AST import inspection to verify `src/elevator_sim/generator/` imports zero web/hardware packages (`fastapi`, `uvicorn`, `starlette`, `websockets`, `bleak`, `serial`, `socket`, `http`) and zero sibling/upward packages (`elevator_sim.web`, `elevator_sim.cli`, `elevator_sim.allocators`).
2. **All 5 Profiles × SimulationEngine (`test_generator_simulation.py`):**
   - Parameterized test over all 5 `TrafficProfile` values (`60 s`, `heavy` difficulty, 3 elevators): verifies `res.unserved_requests == 0`, `res.completed_requests == len(reqs)`, `len(engine.recorder.stop_events) == res.total_stops`, all elevators finish `IDLE` with closed doors, and all passenger board/alight counts reconcile.
3. **All 3 Repository Presets (`default_building.json`, `stress_small_2elev.json`, `stress_heavy_6elev.json`):**
   - Runs `RequestGenerator(cfg).generate()` on each checked-in preset (`stress_small_2elev.json`, `default_building.json` at shorter duration e.g. `120 s` + full `stress_heavy_6elev.json` extreme check with sufficient `drain_timeout_s`) using a directional LOOK/round-robin test allocator: verifies zero stranded passengers (`unserved_requests == 0`), `capacity_overflow_count > 0` on extreme stress wave (proving genuine stress!), and valid Item 10 CSV output.
4. **Save → Reload → Run Parity:**
   - Generate requests → save both CSV and JSON → reload → run `SimulationEngine` on raw vs CSV-reloaded vs JSON-reloaded requests → assert **identical** `BenchmarkResult` (excluding `compute_time_ms`) and **byte-identical** Item 10 CSV strings!

- [ ] **Step 1: Write failing integration tests & boundary assertions (TDD Red / Empirical Check)**
  Create `tests/integration/__init__.py` and `tests/integration/test_generator_simulation.py`, and extend `tests/unit/test_presets_and_boundaries.py` with `test_generator_public_exports` and `test_generator_has_zero_web_hardware_or_upward_imports`.

- [ ] **Step 2: Run full integration & boundary verification**
  Run:
  ```powershell
  .\.venv\Scripts\pytest.exe -v
  .\.venv\Scripts\ruff.exe check src tests
  ```
  *(Note: If empirical stress on `stress_heavy_6elev.json` reveals `drain_timeout_s = 600s` is too tight or `EXTREME` oversaturates naive baseline beyond recovery, tune `DIFFICULTY_PARAMS` in `scaling.py` cleanly before proceeding so realistic naive round-robin still finishes within `drain_timeout_s` while generating realistic capacity overflow & reopens.)*

- [ ] **Step 3: Commit & push Phase 4**
  ```powershell
  git add tests/integration/__init__.py tests/integration/test_generator_simulation.py tests/unit/test_presets_and_boundaries.py
  git commit -m "test(m2): add multi-profile SimulationEngine integration and generator AST boundary tests"
  git push origin main
  ```

---

## Phase 5 (Task 5): Sample Fixture, Roadmap Closure (`42%`), Review & Final M2 Gate

**Files:**
- Create: `examples/sample_requests.csv` *(deterministic Ex3 Item 7 benchmark generated from `configs/stress_small_2elev.json`)*
- Modify: `docs/MASTER_ROADMAP.md` (update M2 status `Not Started` → `Done`, Total `28% Complete` → `42% Complete`)
- Modify: `tests/unit/test_presets_and_boundaries.py` (add check verifying `examples/sample_requests.csv` loads cleanly and validates against `configs/stress_small_2elev.json`)

- [ ] **Step 1: Add fixture test in `tests/unit/test_presets_and_boundaries.py` (TDD Red)**
  Add `test_sample_requests_example_matches_small_preset`: loads `configs/stress_small_2elev.json` and `examples/sample_requests.csv` via `load_requests(..., config=cfg)`, runs `RequestGenerator(cfg).generate()` and asserts exact equality with the checked-in `examples/sample_requests.csv` contents!

- [ ] **Step 2: Run test to verify it fails**
  Run: `.\.venv\Scripts\pytest.exe tests/unit/test_presets_and_boundaries.py -v`
  Expected: FAIL (`FileNotFoundError` for `examples/sample_requests.csv`).

- [ ] **Step 3: Generate deterministic `examples/sample_requests.csv` & update `docs/MASTER_ROADMAP.md`**
  Generate `examples/sample_requests.csv` cleanly using `save_requests_csv(RequestGenerator(small_cfg).generate(), Path("examples/sample_requests.csv"))` and update `docs/MASTER_ROADMAP.md` (`M2` → `Done`, `Total` → `42% Complete`).

- [ ] **Step 4: Run full M2 Exit Gate verification**
  Run:
  ```powershell
  .\.venv\Scripts\pytest.exe -v
  .\.venv\Scripts\ruff.exe check src tests
  ```
  Verify **Exit Gate (from `docs/MASTER_ROADMAP.md`)**:
  1. Identical `SimulationConfig` + `random_seed` produces byte-identical request streams across runs.
  2. Increasing `elevators.count` (`2 → 4 → 8`) with `scale_with_elevators=True` increases generated demand monotonically.
  3. Generated streams pass 100% floor-bound, `src != target`, and single-car capacity checks, and round-trip cleanly through CSV/JSON I/O (both canonical 6-column and compact Ex3 `time,src,target`).
  4. Zero skipped assertions, 100% pass across all unit + integration tests, and `ruff` reports `All checks passed!`.

- [ ] **Step 5: Commit & push Phase 5**
  ```powershell
  git add examples/sample_requests.csv tests/unit/test_presets_and_boundaries.py docs/MASTER_ROADMAP.md
  git commit -m "feat(m2): add deterministic sample_requests.csv fixture and close M2 (42%)"
  git push origin main
  git status
  ```
  Expected: Clean working tree (`nothing to commit, working tree clean`).
