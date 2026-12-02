"""Generate official 3-tier comparison tables and reproducible sample run bundles."""

from __future__ import annotations

import csv
import json
import zipfile
from pathlib import Path
from typing import Any

from elevator_sim.allocators import get_builtin_allocator
from elevator_sim.charts import generate_all_report_charts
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
from elevator_sim.generator import RequestGenerator, save_requests_json

REPO_ROOT = Path(__file__).resolve().parents[1]
RESULTS_DIR = REPO_ROOT / "reports" / "results"
SAMPLE_RUNS_DIR = RESULTS_DIR / "sample_runs"

TIERS: tuple[tuple[str, str], ...] = (
    ("nearest", "Dumb (Nearest)"),
    ("scan", "Intermediate (SCANLook)"),
    ("optimal_dd", "Smart (OptimalDD)"),
)

CSV_COLUMNS: tuple[str, ...] = (
    "Scenario Name",
    "Traffic Profile",
    "Fleet Size",
    "Algorithm ID",
    "Tier Label",
    "Mean Total Time (s)",
    "Mean Wait Time (s)",
    "P95 Wait Time (s)",
    "Max Wait Time (s)",
    "Empty Distance (m)",
    "Total Stops",
    "Door Reopens",
    "Capacity Overflows",
)


def _run_row(
    scenario_name: str,
    cfg: SimulationConfig,
    reqs: list[Any],
    slug: str,
    tier_label: str,
) -> tuple[dict[str, Any], SimulationEngine]:
    alloc = get_builtin_allocator(slug)
    engine = SimulationEngine(cfg, alloc, reqs)
    res = engine.run_headless()
    row = {
        "Scenario Name": scenario_name,
        "Traffic Profile": cfg.traffic.profile.value,
        "Fleet Size": cfg.elevators.count,
        "Algorithm ID": slug,
        "Tier Label": tier_label,
        "Mean Total Time (s)": round(res.avg_total_time_s, 3),
        "Mean Wait Time (s)": round(res.avg_wait_time_s, 3),
        "P95 Wait Time (s)": round(res.p95_wait_time_s, 3),
        "Max Wait Time (s)": round(res.max_wait_time_s, 3),
        "Empty Distance (m)": round(res.empty_distance_m, 2),
        "Total Stops": res.total_stops,
        "Door Reopens": res.total_door_reopens,
        "Capacity Overflows": res.capacity_overflow_count,
    }
    return row, engine


def _write_table(stem: str, rows: list[dict[str, Any]]) -> None:
    csv_path = RESULTS_DIR / f"{stem}.csv"
    json_path = RESULTS_DIR / f"{stem}.json"
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    json_path.write_text(
        json.dumps({"schema_version": "1.0", "rows": rows}, indent=2) + "\n",
        encoding="utf-8",
    )


def _export_sample_bundle(
    scenario_name: str,
    cfg: SimulationConfig,
    reqs: list[Any],
    engine: SimulationEngine,
) -> None:
    out_dir = SAMPLE_RUNS_DIR / scenario_name
    out_dir.mkdir(parents=True, exist_ok=True)

    cfg_path = out_dir / "config.json"
    reqs_path = out_dir / "requests.json"
    item10_path = out_dir / "item10_output.csv"
    zip_path = out_dir / f"{scenario_name}_bundle.zip"

    cfg_path.write_text(cfg.model_dump_json(indent=2) + "\n", encoding="utf-8")
    save_requests_json(reqs, reqs_path, config=cfg)
    engine.recorder.export_item10_csv(item10_path)

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.write(cfg_path, arcname="config.json")
        zf.write(reqs_path, arcname="requests.json")
        zf.write(item10_path, arcname="item10_output.csv")


def main() -> None:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    SAMPLE_RUNS_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Standard 5-profile comparison (4E, 15 floors 0..14, HEAVY, 180s, seed=42)
    rows_5p: list[dict[str, Any]] = []
    for prof in TrafficProfile:
        cfg = SimulationConfig(
            building=BuildingConfig(
                name="Standard 15-Floor Tower",
                min_floor=0,
                max_floor=14,
                lobby_floor=0,
            ),
            elevators=ElevatorsConfig(count=4, capacity_passengers=10, capacity_kg=800.0),
            simulation=SimulationSettings(dt_s=0.05, random_seed=42, drain_timeout_s=600.0),
            traffic=TrafficConfig(
                profile=prof,
                difficulty=TrafficDifficulty.HEAVY,
                duration_s=180.0,
            ),
        )
        reqs = RequestGenerator(cfg).generate()
        scen_name = f"4E_{prof.value}"
        for slug, tier_label in TIERS:
            row, engine = _run_row(scen_name, cfg, reqs, slug, tier_label)
            rows_5p.append(row)
            if slug == "optimal_dd" and prof in {
                TrafficProfile.MORNING_UP_PEAK,
                TrafficProfile.STRESS_WAVE,
            }:
                _export_sample_bundle(prof.value, cfg, reqs, engine)

    _write_table("three_tier_comparison_5profiles", rows_5p)

    # 2. Multi-fleet comparison (2E/4E/6E x 5 profiles, HEAVY, 120s, seed=42)
    rows_mf: list[dict[str, Any]] = []
    for n_elevs, max_f in ((2, 10), (4, 14), (6, 18)):
        for prof in TrafficProfile:
            cfg = SimulationConfig(
                building=BuildingConfig(
                    name=f"{n_elevs}E Tower",
                    min_floor=0,
                    max_floor=max_f,
                    lobby_floor=0,
                ),
                elevators=ElevatorsConfig(
                    count=n_elevs,
                    capacity_passengers=10,
                    capacity_kg=800.0,
                ),
                simulation=SimulationSettings(dt_s=0.05, random_seed=42, drain_timeout_s=600.0),
                traffic=TrafficConfig(
                    profile=prof,
                    difficulty=TrafficDifficulty.HEAVY,
                    duration_s=120.0,
                    scale_with_elevators=True,
                ),
            )
            reqs = RequestGenerator(cfg).generate()
            scen_name = f"{n_elevs}E_{prof.value}"
            for slug, tier_label in TIERS:
                row, _ = _run_row(scen_name, cfg, reqs, slug, tier_label)
                rows_mf.append(row)

    _write_table("three_tier_comparison_multifleet", rows_mf)
    chart_paths = generate_all_report_charts(RESULTS_DIR)
    print(
        f"Generated {len(rows_5p)} 5-profile rows, {len(rows_mf)} multi-fleet rows, "
        f"and {len(chart_paths)} PNG charts in {RESULTS_DIR}"
    )


if __name__ == "__main__":
    main()
