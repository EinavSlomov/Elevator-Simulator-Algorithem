"""Empirical multi-fleet hyperparameter sweep for SmartDestinationDispatchAllocator."""

from __future__ import annotations

import argparse
import json
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from itertools import product
from pathlib import Path
from statistics import mean
from typing import Any

from elevator_sim.allocators import (
    FCFSAllocator,
    NearestElevatorAllocator,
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
from elevator_sim.core.models import CallRequest
from elevator_sim.generator import RequestGenerator

REPO_ROOT = Path(__file__).resolve().parents[1]
CONFIGS_DIR = REPO_ROOT / "configs"

SEEDS: tuple[int, ...] = (42, 101, 2026)
ALPHA_GRID: tuple[float, ...] = (0.4, 0.5, 0.65, 0.85, 1.0)
GROUPING_BONUS_GRID: tuple[float, ...] = (0.0, 1.5, 3.0)
OVERLOAD_PENALTY_GRID: tuple[float, ...] = (60.0, 120.0, 200.0)


@dataclass(frozen=True, slots=True)
class ScenarioSpec:
    """Named benchmark scenario across a target fleet size and traffic config."""

    label: str
    config: SimulationConfig


@dataclass(frozen=True, slots=True)
class RunSummary:
    """Compact metric record for a single simulation run."""

    scenario: str
    seed: int
    allocator_key: str
    total_requests: int
    unserved_requests: int
    avg_total_time_s: float
    p95_total_time_s: float
    avg_wait_time_s: float
    max_wait_time_s: float
    total_stops: int
    total_door_reopens: int
    capacity_overflow_count: int


def build_core_scenarios() -> list[ScenarioSpec]:
    """Load canonical 2E/4E/6E presets and construct the 8E extreme scenario."""
    cfg_2e = SimulationConfig.from_json_file(CONFIGS_DIR / "stress_small_2elev.json")
    cfg_4e = SimulationConfig.from_json_file(CONFIGS_DIR / "default_building.json")
    cfg_6e = SimulationConfig.from_json_file(CONFIGS_DIR / "stress_heavy_6elev.json")
    cfg_8e = SimulationConfig(
        building=BuildingConfig(
            name="Extreme 8-Elevator Tower",
            min_floor=-2,
            max_floor=22,
            floor_height_m=3.5,
            lobby_floor=0,
        ),
        elevators=ElevatorsConfig(
            count=8,
            capacity_passengers=12,
            capacity_kg=960.0,
            max_speed_mps=2.5,
            acceleration_mps2=1.0,
        ),
        simulation=SimulationSettings(
            dt_s=0.05,
            random_seed=2026,
            drain_timeout_s=900.0,
            allocator_timeout_ms=50.0,
        ),
        traffic=TrafficConfig(
            profile=TrafficProfile.STRESS_WAVE,
            difficulty=TrafficDifficulty.EXTREME,
            duration_s=240.0,
            scale_with_elevators=True,
        ),
    )
    return [
        ScenarioSpec("2E", cfg_2e),
        ScenarioSpec("4E", cfg_4e),
        ScenarioSpec("6E", cfg_6e),
        ScenarioSpec("8E", cfg_8e),
    ]


def build_spot_check_scenarios() -> list[ScenarioSpec]:
    """Construct morning_up_peak and evening_down_peak spot-check scenarios."""
    base_4e = SimulationConfig.from_json_file(CONFIGS_DIR / "default_building.json")
    up_cfg = base_4e.model_copy(
        update={
            "traffic": base_4e.traffic.model_copy(
                update={"profile": TrafficProfile.MORNING_UP_PEAK, "duration_s": 240.0}
            )
        }
    )
    down_cfg = base_4e.model_copy(
        update={
            "traffic": base_4e.traffic.model_copy(
                update={"profile": TrafficProfile.EVENING_DOWN_PEAK, "duration_s": 240.0}
            )
        }
    )
    return [
        ScenarioSpec("4E_morning_up_peak", up_cfg),
        ScenarioSpec("4E_evening_down_peak", down_cfg),
    ]


def _make_allocator(key: str) -> Any:
    if key == "FCFS":
        return FCFSAllocator()
    if key == "Nearest":
        return NearestElevatorAllocator()
    if key == "SCANLook":
        return SCANLookAllocator()
    if key.startswith("SmartDD("):
        inner = key[len("SmartDD(") : -1]
        alpha_s, bonus_s, penalty_s = inner.split(",")
        return SmartDestinationDispatchAllocator(
            alpha=float(alpha_s),
            grouping_bonus_s=float(bonus_s),
            overload_penalty_s=float(penalty_s),
        )
    raise ValueError(f"Unknown allocator key: {key}")


def _evaluate_task(
    task: tuple[str, dict[str, Any], int, list[dict[str, Any]], str],
) -> RunSummary:
    scenario_label, cfg_dict, seed, req_dicts, alloc_key = task
    cfg = SimulationConfig.model_validate(cfg_dict)
    reqs = [CallRequest(**item) for item in req_dicts]
    allocator = _make_allocator(alloc_key)
    res = SimulationEngine(cfg, allocator, reqs).run_headless()
    return RunSummary(
        scenario=scenario_label,
        seed=seed,
        allocator_key=alloc_key,
        total_requests=res.total_requests,
        unserved_requests=res.unserved_requests,
        avg_total_time_s=res.avg_total_time_s,
        p95_total_time_s=res.p95_total_time_s,
        avg_wait_time_s=res.avg_wait_time_s,
        max_wait_time_s=res.max_wait_time_s,
        total_stops=res.total_stops,
        total_door_reopens=res.total_door_reopens,
        capacity_overflow_count=res.capacity_overflow_count,
    )


def _param_key(alpha: float, bonus: float, penalty: float) -> str:
    return f"SmartDD({alpha:.2f},{bonus:.1f},{penalty:.0f})"


def _aggregate_metrics(
    rows: list[RunSummary],
    scan_mean_t: float,
) -> dict[str, Any]:
    total_reqs = sum(r.total_requests for r in rows)
    weighted_mean_t = sum(r.avg_total_time_s * r.total_requests for r in rows) / total_reqs
    weighted_mean_wait = sum(r.avg_wait_time_s * r.total_requests for r in rows) / total_reqs
    equal_mean_t = mean(r.avg_total_time_s for r in rows)
    mean_p95_t = mean(r.p95_total_time_s for r in rows)
    worst_max_wait = max(r.max_wait_time_s for r in rows)
    mean_max_wait = mean(r.max_wait_time_s for r in rows)
    total_stops = sum(r.total_stops for r in rows)
    total_reopens = sum(r.total_door_reopens for r in rows)
    total_overflows = sum(r.capacity_overflow_count for r in rows)
    unserved = sum(r.unserved_requests for r in rows)
    pct_vs_scan = 100.0 * (scan_mean_t - weighted_mean_t) / scan_mean_t
    return {
        "allocator": rows[0].allocator_key,
        "runs": len(rows),
        "unserved": unserved,
        "weighted_mean_t_s": round(weighted_mean_t, 3),
        "equal_mean_t_s": round(equal_mean_t, 3),
        "mean_p95_t_s": round(mean_p95_t, 3),
        "weighted_mean_wait_s": round(weighted_mean_wait, 3),
        "mean_max_wait_s": round(mean_max_wait, 3),
        "worst_max_wait_s": round(worst_max_wait, 3),
        "total_stops": total_stops,
        "total_door_reopens": total_reopens,
        "capacity_overflow_count": total_overflows,
        "improvement_vs_scan_pct": round(pct_vs_scan, 2),
    }


def run_sweep(workers: int | None = None, json_out: Path | None = None) -> dict[str, Any]:
    """Execute full multi-fleet baseline + SmartDD hyperparameter sweep."""
    t0 = time.perf_counter()
    core_scenarios = build_core_scenarios()
    spot_scenarios = build_spot_check_scenarios()

    cached_requests: dict[tuple[str, int], tuple[dict[str, Any], list[dict[str, Any]]]] = {}
    for spec in [*core_scenarios, *spot_scenarios]:
        cfg_dict = spec.config.model_dump(mode="json")
        for seed in SEEDS:
            reqs = RequestGenerator(spec.config).generate(seed=seed)
            req_dicts = [
                {
                    "id": r.id,
                    "call_time": r.call_time,
                    "src": r.src,
                    "target": r.target,
                    "passenger_count": r.passenger_count,
                    "weight_kg": r.weight_kg,
                }
                for r in reqs
            ]
            cached_requests[(spec.label, seed)] = (cfg_dict, req_dicts)

    baseline_keys = ["FCFS", "Nearest", "SCANLook"]
    smart_keys = [
        _param_key(alpha, bonus, penalty)
        for alpha, bonus, penalty in product(
            ALPHA_GRID, GROUPING_BONUS_GRID, OVERLOAD_PENALTY_GRID
        )
    ]
    all_keys = [*baseline_keys, *smart_keys]

    core_tasks: list[tuple[str, dict[str, Any], int, list[dict[str, Any]], str]] = []
    for spec in core_scenarios:
        for seed in SEEDS:
            cfg_dict, req_dicts = cached_requests[(spec.label, seed)]
            for key in all_keys:
                core_tasks.append((spec.label, cfg_dict, seed, req_dicts, key))

    if workers == 1:
        core_results = [_evaluate_task(task) for task in core_tasks]
    else:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            core_results = list(pool.map(_evaluate_task, core_tasks, chunksize=8))

    by_key: dict[str, list[RunSummary]] = {key: [] for key in all_keys}
    for row in core_results:
        by_key[row.allocator_key].append(row)

    scan_total_reqs = sum(r.total_requests for r in by_key["SCANLook"])
    scan_weighted_mean_t = (
        sum(r.avg_total_time_s * r.total_requests for r in by_key["SCANLook"])
        / scan_total_reqs
    )

    baselines_summary = [
        _aggregate_metrics(by_key[key], scan_weighted_mean_t) for key in baseline_keys
    ]
    smart_summaries = [
        _aggregate_metrics(by_key[key], scan_weighted_mean_t) for key in smart_keys
    ]
    smart_summaries.sort(key=lambda item: (item["unserved"], item["weighted_mean_t_s"]))

    default_key = _param_key(0.65, 1.5, 120.0)
    top_smart_keys = [item["allocator"] for item in smart_summaries[:3]]
    if default_key not in top_smart_keys:
        top_smart_keys.append(default_key)

    per_fleet_breakdown: dict[str, list[dict[str, Any]]] = {}
    compare_keys = [*baseline_keys, *dict.fromkeys(top_smart_keys)]
    for spec in core_scenarios:
        fleet_scan_rows = [
            r for r in by_key["SCANLook"] if r.scenario == spec.label
        ]
        fleet_scan_reqs = sum(r.total_requests for r in fleet_scan_rows)
        fleet_scan_t = (
            sum(r.avg_total_time_s * r.total_requests for r in fleet_scan_rows)
            / fleet_scan_reqs
        )
        per_fleet_breakdown[spec.label] = [
            _aggregate_metrics(
                [r for r in by_key[key] if r.scenario == spec.label],
                fleet_scan_t,
            )
            for key in compare_keys
        ]

    spot_tasks: list[tuple[str, dict[str, Any], int, list[dict[str, Any]], str]] = []
    for spec in spot_scenarios:
        for seed in SEEDS:
            cfg_dict, req_dicts = cached_requests[(spec.label, seed)]
            for key in compare_keys:
                spot_tasks.append((spec.label, cfg_dict, seed, req_dicts, key))

    if workers == 1:
        spot_results = [_evaluate_task(task) for task in spot_tasks]
    else:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            spot_results = list(pool.map(_evaluate_task, spot_tasks, chunksize=4))

    spot_summary: dict[str, list[dict[str, Any]]] = {}
    for spec in spot_scenarios:
        spot_scan_rows = [
            r
            for r in spot_results
            if r.scenario == spec.label and r.allocator_key == "SCANLook"
        ]
        spot_scan_reqs = sum(r.total_requests for r in spot_scan_rows)
        spot_scan_t = (
            sum(r.avg_total_time_s * r.total_requests for r in spot_scan_rows)
            / spot_scan_reqs
        )
        spot_summary[spec.label] = [
            _aggregate_metrics(
                [
                    r
                    for r in spot_results
                    if r.scenario == spec.label and r.allocator_key == key
                ],
                spot_scan_t,
            )
            for key in compare_keys
        ]

    elapsed_s = round(time.perf_counter() - t0, 2)
    report: dict[str, Any] = {
        "elapsed_s": elapsed_s,
        "seeds": list(SEEDS),
        "default_key": default_key,
        "baselines": baselines_summary,
        "smart_dd_ranked": smart_summaries,
        "per_fleet_breakdown": per_fleet_breakdown,
        "spot_checks": spot_summary,
    }
    if json_out is not None:
        json_out.parent.mkdir(parents=True, exist_ok=True)
        json_out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def _print_report(report: dict[str, Any]) -> None:
    print(f"SmartDD Multi-Fleet Parameter Sweep finished in {report['elapsed_s']}s")
    print("\n=== Baselines (Core 2E/4E/6E/8E x 3 seeds) ===")
    for row in report["baselines"]:
        print(row)
    print("\n=== Top 10 SmartDD Configurations (Weighted Mean T) ===")
    for rank, row in enumerate(report["smart_dd_ranked"][:10], start=1):
        marker = " [DEFAULT]" if row["allocator"] == report["default_key"] else ""
        print(f"#{rank:2d}{marker}: {row}")
    default_rank = next(
        idx
        for idx, row in enumerate(report["smart_dd_ranked"], start=1)
        if row["allocator"] == report["default_key"]
    )
    total_cfgs = len(report["smart_dd_ranked"])
    print(f"\nDefault {report['default_key']} rank: #{default_rank} / {total_cfgs}")
    print("Default stats:", report["smart_dd_ranked"][default_rank - 1])
    print("\n=== Per-Fleet Breakdown (Baselines + Top SmartDD + Default) ===")
    for fleet, rows in report["per_fleet_breakdown"].items():
        print(f"\n-- {fleet} --")
        for row in rows:
            print(row)
    print("\n=== Spot Checks (morning_up_peak / evening_down_peak) ===")
    for name, rows in report["spot_checks"].items():
        print(f"\n-- {name} --")
        for row in rows:
            print(row)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--workers",
        type=int,
        default=None,
        help="Worker process count (1 disables multiprocessing).",
    )
    parser.add_argument(
        "--json-out",
        type=Path,
        default=None,
        help="Optional path to write full JSON sweep results.",
    )
    args = parser.parse_args()
    report = run_sweep(workers=args.workers, json_out=args.json_out)
    _print_report(report)


if __name__ == "__main__":
    main()
