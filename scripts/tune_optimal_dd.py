"""Multi-profile, multi-fleet, multi-seed hyperparameter sweep for OptimalDDAllocator."""

from __future__ import annotations

import itertools
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from statistics import mean
from typing import Any

from elevator_sim.allocators import (
    NearestElevatorAllocator,
    OptimalDDAllocator,
    SCANLookAllocator,
    SmartDestinationDispatchAllocator,
)
from elevator_sim.core.config import (
    BuildingConfig,
    ElevatorsConfig,
    SimulationConfig,
    SimulationSettings,
    TrafficConfig,
    TrafficDifficulty,
    TrafficProfile,
)
from elevator_sim.core.engine import SimulationEngine
from elevator_sim.generator import RequestGenerator

SEEDS: tuple[int, ...] = (42, 101, 2026)
FLEETS: tuple[tuple[int, int], ...] = ((2, 10), (4, 14), (6, 18))


@dataclass(frozen=True, slots=True)
class CandidateResult:
    label: str
    params: dict[str, Any]
    avg_total: float
    p95_wait: float
    max_wait: float
    overflows: int
    unserved: int
    empty_m: float
    composite: float


def _build_scenarios() -> list[tuple[str, SimulationConfig, list[Any]]]:
    scenarios: list[tuple[str, SimulationConfig, list[Any]]] = []
    for n_elevs, max_f in FLEETS:
        for prof in TrafficProfile:
            for seed in SEEDS:
                cfg = SimulationConfig(
                    building=BuildingConfig(min_floor=0, max_floor=max_f, lobby_floor=0),
                    elevators=ElevatorsConfig(
                        count=n_elevs,
                        capacity_passengers=10,
                        capacity_kg=800.0,
                    ),
                    simulation=SimulationSettings(
                        dt_s=0.05,
                        random_seed=seed,
                        drain_timeout_s=600.0,
                    ),
                    traffic=TrafficConfig(
                        profile=prof,
                        difficulty=TrafficDifficulty.HEAVY,
                        duration_s=120.0,
                        scale_with_elevators=True,
                    ),
                )
                reqs = RequestGenerator(cfg).generate()
                scenarios.append((f"{n_elevs}E-{prof.value}-s{seed}", cfg, reqs))
    return scenarios


_SCENARIOS: list[tuple[str, SimulationConfig, list[Any]]] | None = None


def _get_scenarios() -> list[tuple[str, SimulationConfig, list[Any]]]:
    global _SCENARIOS
    if _SCENARIOS is None:
        _SCENARIOS = _build_scenarios()
    return _SCENARIOS


def _eval_candidate(task: tuple[str, str, dict[str, Any]]) -> CandidateResult:
    kind, label, params = task
    scenarios = _get_scenarios()
    totals: list[float] = []
    p95s: list[float] = []
    max_waits: list[float] = []
    empties: list[float] = []
    ovfs = 0
    unserved = 0

    for _, cfg, reqs in scenarios:
        if kind == "nearest":
            alloc = NearestElevatorAllocator()
        elif kind == "scan":
            alloc = SCANLookAllocator()
        elif kind == "smart_dd":
            alloc = SmartDestinationDispatchAllocator()
        else:
            alloc = OptimalDDAllocator(**params)
        res = SimulationEngine(cfg, alloc, reqs).run_headless()
        totals.append(res.avg_total_time_s)
        p95s.append(res.p95_wait_time_s)
        max_waits.append(res.max_wait_time_s)
        empties.append(res.empty_distance_m)
        ovfs += res.capacity_overflow_count
        unserved += res.unserved_requests

    avg_tot = mean(totals)
    avg_p95 = mean(p95s)
    avg_max = mean(max_waits)
    avg_empty = mean(empties)
    composite = (
        0.50 * avg_tot
        + 0.30 * avg_p95
        + 0.10 * (avg_empty / 25.0)
        + 50.0 * ovfs
        + 500.0 * unserved
    )
    return CandidateResult(
        label=label,
        params=params,
        avg_total=avg_tot,
        p95_wait=avg_p95,
        max_wait=avg_max,
        overflows=ovfs,
        unserved=unserved,
        empty_m=avg_empty,
        composite=composite,
    )


def main() -> None:
    tasks: list[tuple[str, str, dict[str, Any]]] = [
        ("nearest", "Nearest", {}),
        ("scan", "SCANLook", {}),
        ("smart_dd", "SmartDD", {}),
    ]

    grid = itertools.product(
        (0.55, 0.65, 0.75),       # alpha
        (25.0, 35.0),             # starvation_threshold_s
        (1.5, 2.5),               # grouping_bonus_s
        (0.0, 1.5),               # sector_bonus_s
        (0.75, 0.85),             # soft_load_threshold
        (0.02, 0.06),             # distance_weight_s_per_m
        (12.0, 999.0),            # idle_park_delay_s (999 = effectively off)
    )
    for idx, (alpha, starv_t, grp, sec, load_th, dist_w, park_d) in enumerate(grid):
        params = {
            "alpha": alpha,
            "starvation_threshold_s": starv_t,
            "starvation_grace_s": 18.0,
            "max_age_multiplier": 2.0,
            "grouping_bonus_s": grp,
            "sector_bonus_s": sec,
            "sector_mismatch_penalty_s": 0.0,
            "soft_load_threshold": load_th,
            "load_balance_weight_s": 15.0,
            "distance_weight_s_per_m": dist_w,
            "idle_park_delay_s": park_d,
            "park_cooldown_s": 20.0,
            "park_in_balanced": False,
        }
        tasks.append(("optimal_dd", f"Opt#{idx}", params))

    print(f"Evaluating {len(tasks)} configurations across {len(_build_scenarios())} scenarios...")
    with ProcessPoolExecutor() as pool:
        results = list(pool.map(_eval_candidate, tasks))

    baselines = [r for r in results if not r.label.startswith("Opt#")]
    opt_results = sorted(
        (r for r in results if r.label.startswith("Opt#")),
        key=lambda r: r.composite,
    )

    print("\n--- Baselines ---")
    for r in baselines:
        print(
            f"{r.label:10s} | comp={r.composite:6.2f} | avg_tot={r.avg_total:6.2f}s "
            f"| p95_wait={r.p95_wait:6.2f}s | max_wait={r.max_wait:6.2f}s "
            f"| ovf={r.overflows:2d} | empty_m={r.empty_m:6.1f}"
        )

    print("\n--- Top 8 OptimalDD Candidates ---")
    for r in opt_results[:8]:
        print(
            f"{r.label:10s} | comp={r.composite:6.2f} | avg_tot={r.avg_total:6.2f}s "
            f"| p95_wait={r.p95_wait:6.2f}s | max_wait={r.max_wait:6.2f}s "
            f"| ovf={r.overflows:2d} | empty_m={r.empty_m:6.1f} | {r.params}"
        )


if __name__ == "__main__":
    main()
