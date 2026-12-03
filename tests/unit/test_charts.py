"""Unit tests for elevator_sim.charts and scripts/generate_charts.py."""

from __future__ import annotations

import csv
import importlib.util
from pathlib import Path

from elevator_sim.charts import (
    _bar_chart_5profiles,
    _multifleet_subplot,
    generate_all_report_charts,
    render_web_comparison_charts,
)

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def test_bar_chart_and_multifleet_subplot_custom_tiers(tmp_path: Path) -> None:
    rows_5p = [
        {
            "Traffic Profile": "morning_up_peak",
            "Tier Label": "CustomTierA",
            "Mean Total Time (s)": 42.5,
            "P95 Wait Time (s)": 28.1,
        },
        {
            "Traffic Profile": "lunch_two_way",
            "Tier Label": "CustomTierA",
            "Mean Total Time (s)": 51.0,
            "P95 Wait Time (s)": 34.0,
        },
    ]
    out_bar = tmp_path / "bar.png"
    bar_bytes = _bar_chart_5profiles(
        rows_5p,
        metric_key="Mean Total Time (s)",
        ylabel="Mean Total Time (s)",
        title="Custom Bar",
        out_path=out_bar,
    )
    assert bar_bytes.startswith(PNG_MAGIC)
    assert out_bar.read_bytes() == bar_bytes

    rows_mf = [
        {
            "Fleet Size": 2,
            "Tier Label": "CustomTierA",
            "Mean Total Time (s)": 60.0,
            "Capacity Overflows": 2,
        },
        {
            "Fleet Size": 4,
            "Tier Label": "CustomTierA",
            "Mean Total Time (s)": 35.0,
            "Capacity Overflows": 0,
        },
    ]
    out_mf = tmp_path / "mf.png"
    mf_bytes = _multifleet_subplot(rows_mf, out_path=out_mf)
    assert mf_bytes.startswith(PNG_MAGIC)
    assert out_mf.read_bytes() == mf_bytes


def test_generate_all_report_charts_and_script(tmp_path: Path, monkeypatch) -> None:
    csv_5p = tmp_path / "three_tier_comparison_5profiles.csv"
    with csv_5p.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "Traffic Profile",
                "Tier Label",
                "Mean Total Time (s)",
                "P95 Wait Time (s)",
            ],
        )
        writer.writeheader()
        for prof in ("morning_up_peak", "evening_down_peak"):
            for tier, tot, p95 in (
                ("Dumb (Nearest)", 80.0, 65.0),
                ("Intermediate (SCANLook)", 55.0, 40.0),
                ("Smart (OptimalDD)", 42.0, 26.0),
            ):
                writer.writerow(
                    {
                        "Traffic Profile": prof,
                        "Tier Label": tier,
                        "Mean Total Time (s)": tot,
                        "P95 Wait Time (s)": p95,
                    }
                )

    csv_mf = tmp_path / "three_tier_comparison_multifleet.csv"
    with csv_mf.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "Fleet Size",
                "Tier Label",
                "Mean Total Time (s)",
                "Capacity Overflows",
            ],
        )
        writer.writeheader()
        for fleet in (2, 4):
            for tier, tot, ovf in (
                ("Dumb (Nearest)", 90.0 / fleet, 3 if fleet == 2 else 1),
                ("Intermediate (SCANLook)", 70.0 / fleet, 1 if fleet == 2 else 0),
                ("Smart (OptimalDD)", 55.0 / fleet, 0),
            ):
                writer.writerow(
                    {
                        "Fleet Size": fleet,
                        "Tier Label": tier,
                        "Mean Total Time (s)": tot,
                        "Capacity Overflows": ovf,
                    }
                )

    paths = generate_all_report_charts(tmp_path)
    assert len(paths) == 3
    for p in paths:
        assert p.is_file()
        assert p.read_bytes().startswith(PNG_MAGIC)

    # Also exercise scripts/generate_charts.py main()
    script_path = Path(__file__).resolve().parents[2] / "scripts" / "generate_charts.py"
    spec = importlib.util.spec_from_file_location("generate_charts", script_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod, "RESULTS_DIR", tmp_path)
    mod.main()


def test_render_web_comparison_charts(tmp_path: Path) -> None:
    runs = [
        {
            "simName": "Morning Rush",
            "allocatorId": "nearest",
            "label": "Dumb (Nearest)",
            "avgTotal": 78.4,
            "p95Wait": 61.2,
            "emptyDistanceM": 420.0,
        },
        {
            "simName": "Morning Rush",
            "allocatorId": "optimal_dd",
            "label": "Smart (OptimalDD)",
            "avgTotal": 44.1,
            "p95Wait": 25.0,
            "emptyDistanceM": 195.5,
        },
    ]
    charts_dir = tmp_path / "web_charts"
    rendered = render_web_comparison_charts(runs, charts_dir=charts_dir)
    expected = {
        "chart_mean_total_time.png",
        "chart_p95_wait_time.png",
        "chart_empty_distance.png",
    }
    assert set(rendered.keys()) == expected
    for fname, png in rendered.items():
        assert png.startswith(PNG_MAGIC)
        assert (charts_dir / fname).read_bytes() == png
