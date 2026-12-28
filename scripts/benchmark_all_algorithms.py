"""Fair multi-seed comparison of all five built-in algorithms (fleet x profile x seed)."""

from __future__ import annotations

import argparse
import csv
import os
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from statistics import mean

from elevator_sim.allocators import BUILTIN_ALLOCATORS, get_builtin_allocator
from elevator_sim.core import (
    BuildingConfig,
    ElevatorsConfig,
    SimulationConfig,
    SimulationEngine,
    SimulationSettings,
    TrafficConfig,
    TrafficDifficulty,
    TrafficProfile,
)
from elevator_sim.generator import RequestGenerator

try:
    from scripts.generate_fleet_benchmarks import ALLOCATOR_COLORS, render_grouped_bar_svg
except ModuleNotFoundError:  # executed directly as ``python scripts/...``
    from generate_fleet_benchmarks import ALLOCATOR_COLORS, render_grouped_bar_svg

REPO_ROOT = Path(__file__).resolve().parents[1]
RESULTS_DIR = REPO_ROOT / "reports" / "results"
CHART_PATH = REPO_ROOT / "docs" / "figures" / "all_algorithms_by_profile.svg"
LABELS: dict[str, str] = {
    "fcfs": "FCFS",
    "nearest": "Nearest",
    "scan": "SCANLook",
    "smart_dd": "SmartDD",
    "optimal_dd": "OptimalDD",
}
FLEETS: tuple[tuple[int, int], ...] = ((2, 10), (4, 14), (6, 18))  # (elevators, top floor)
METRICS: tuple[str, ...] = (
    "avg_total_time_s",
    "avg_wait_time_s",
    "p95_wait_time_s",
    "max_wait_time_s",
    "total_distance_m",
    "total_stops",
    "capacity_overflow_count",
    "unserved_requests",
)

Job = tuple[int, int, TrafficProfile, int]
Row = dict[str, float | int | str]


def run_scenario(job: Job) -> list[Row]:
    """Run every built-in algorithm on one identical request stream."""
    elevators, top_floor, profile, seed = job
    cfg = SimulationConfig(
        building=BuildingConfig(min_floor=0, max_floor=top_floor, lobby_floor=0),
        elevators=ElevatorsConfig(count=elevators, capacity_passengers=10, capacity_kg=800.0),
        simulation=SimulationSettings(random_seed=seed),
        traffic=TrafficConfig(
            profile=profile, difficulty=TrafficDifficulty.HEAVY, duration_s=180.0
        ),
    )
    requests = RequestGenerator(cfg).generate()
    rows: list[Row] = []
    for slug in BUILTIN_ALLOCATORS:
        result = SimulationEngine(cfg, get_builtin_allocator(slug), requests).run_headless()
        rows.append(
            {"fleet": elevators, "profile": profile.value, "seed": seed, "algorithm": slug}
            | {m: round(getattr(result, m), 3) for m in METRICS}
        )
    return rows


def mean_total_time(rows: list[Row], slug: str, key: str, value: object) -> float:
    """Mean total time of one algorithm over the rows where ``key == value``."""
    return mean(
        float(r["avg_total_time_s"]) for r in rows if r["algorithm"] == slug and r[key] == value
    )


def render_chart(rows: list[Row]) -> str:
    """Render mean total time per traffic profile for every algorithm."""
    profiles = [p.value for p in TrafficProfile]
    seeds = len({r["seed"] for r in rows})
    return render_grouped_bar_svg(
        title="Mean Total Time by Traffic Profile (lower is better)",
        subtitle=f"Average over 2, 4 and 6 elevators and {seeds} random seeds, heavy load",
        categories=[p.replace("_", " ") for p in profiles],
        series=[
            (
                label,
                ALLOCATOR_COLORS[label],
                [mean_total_time(rows, s, "profile", p) for p in profiles],
            )
            for s, label in LABELS.items()
        ],
        y_label="Mean Total Time (s)",
    )


def summarize(rows: list[Row]) -> str:
    """Render Markdown tables: overall, per profile and per fleet."""
    by_scenario: dict[tuple, dict[str, float]] = defaultdict(dict)
    for r in rows:
        by_scenario[(r["fleet"], r["profile"], r["seed"])][str(r["algorithm"])] = float(
            r["avg_total_time_s"]
        )
    slugs = list(BUILTIN_ALLOCATORS)
    lines = [
        "| Algorithm | " + " | ".join(METRICS) + " | wins |",
        "|---|" + "---:|" * (len(METRICS) + 1),
    ]
    for slug in slugs:
        mine = [r for r in rows if r["algorithm"] == slug]
        wins = sum(1 for s in by_scenario.values() if s[slug] == min(s.values()))
        cells = [f"{mean(float(r[m]) for r in mine):.2f}" for m in METRICS]
        lines.append(f"| {slug} | " + " | ".join(cells) + f" | {wins}/{len(by_scenario)} |")
    for key in ("profile", "fleet"):
        lines += ["", f"| {key} | " + " | ".join(slugs) + " |", "|---|" + "---:|" * len(slugs)]
        for value in dict.fromkeys(r[key] for r in rows):
            cells = [f"{mean_total_time(rows, s, key, value):.2f}" for s in slugs]
            lines.append(f"| {value} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seeds", type=int, default=10, help="Number of seeds (1..N).")
    parser.add_argument("--out", type=Path, default=RESULTS_DIR / "all_algorithms_multiseed.csv")
    args = parser.parse_args()

    jobs: list[Job] = [
        (elevators, top, profile, seed)
        for elevators, top in FLEETS
        for profile in TrafficProfile
        for seed in range(1, args.seeds + 1)
    ]
    workers = max(1, (os.cpu_count() or 2) // 2)
    with ProcessPoolExecutor(max_workers=workers) as pool:
        rows = [row for batch in pool.map(run_scenario, jobs) for row in batch]

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    CHART_PATH.write_text(render_chart(rows), encoding="utf-8", newline="\n")
    print(summarize(rows))


if __name__ == "__main__":
    main()
