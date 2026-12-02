"""High-DPI matplotlib comparison chart generators for CLI, deliverables, and Web exports."""

from __future__ import annotations

import csv
import io
from collections import defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path
from statistics import mean
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

TIER_ORDER: tuple[str, ...] = (
    "Dumb (Nearest)",
    "Intermediate (SCANLook)",
    "Smart (OptimalDD)",
)

TIER_COLORS: dict[str, str] = {
    "Dumb (Nearest)": "#f59e0b",
    "Intermediate (SCANLook)": "#8b5cf6",
    "Smart (OptimalDD)": "#0ea5e9",
}

PROFILE_LABELS: dict[str, str] = {
    "morning_up_peak": "Morning\nUp-Peak",
    "evening_down_peak": "Evening\nDown-Peak",
    "lunch_two_way": "Lunch\nTwo-Way",
    "interfloor_random": "Inter-floor\nRandom",
    "stress_wave": "Stress\nWave",
}


def _bar_chart_5profiles(
    rows: Sequence[Mapping[str, Any]],
    *,
    metric_key: str,
    ylabel: str,
    title: str,
    out_path: Path | None = None,
) -> bytes:
    profiles = list(dict.fromkeys(str(r["Traffic Profile"]) for r in rows))
    tiers_present = [
        t for t in TIER_ORDER if any(str(r["Tier Label"]) == t for r in rows)
    ]
    if not tiers_present:
        tiers_present = list(dict.fromkeys(str(r["Tier Label"]) for r in rows))

    lookup: dict[tuple[str, str], float] = {
        (str(r["Traffic Profile"]), str(r["Tier Label"])): float(r[metric_key])
        for r in rows
    }

    fig, ax = plt.subplots(figsize=(10.5, 5.6), dpi=220)
    n_tiers = max(1, len(tiers_present))
    width = 0.78 / n_tiers
    xs = list(range(len(profiles)))

    for idx, tier in enumerate(tiers_present):
        offset = (idx - (n_tiers - 1) / 2.0) * width
        vals = [lookup.get((p, tier), 0.0) for p in profiles]
        color = TIER_COLORS.get(tier, f"C{idx}")
        bars = ax.bar(
            [x + offset for x in xs],
            vals,
            width=width * 0.92,
            label=tier,
            color=color,
            edgecolor="#0f172a",
            linewidth=0.6,
        )
        for bar, v in zip(bars, vals, strict=True):
            ax.text(
                bar.get_x() + bar.get_width() / 2.0,
                bar.get_height() + 0.8,
                f"{v:.1f}",
                ha="center",
                va="bottom",
                fontsize=8,
                fontweight="bold",
                color="#1e293b",
            )

    ax.set_xticks(xs)
    ax.set_xticklabels([PROFILE_LABELS.get(p, p) for p in profiles], fontsize=9.5)
    ax.set_ylabel(ylabel, fontsize=10.5, fontweight="bold")
    ax.set_title(title, fontsize=12.5, fontweight="bold", pad=12)
    ax.grid(axis="y", linestyle="--", alpha=0.35)
    ax.set_axisbelow(True)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.legend(frameon=True, facecolor="white", edgecolor="#cbd5e1", loc="upper right")
    fig.tight_layout()

    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=220)
    plt.close(fig)
    data = buf.getvalue()
    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(data)
    return data


def _multifleet_subplot(
    rows: Sequence[Mapping[str, Any]],
    *,
    out_path: Path | None = None,
) -> bytes:
    fleets = sorted({int(r["Fleet Size"]) for r in rows})
    tiers_present = [
        t for t in TIER_ORDER if any(str(r["Tier Label"]) == t for r in rows)
    ]
    if not tiers_present:
        tiers_present = list(dict.fromkeys(str(r["Tier Label"]) for r in rows))

    grouped: dict[tuple[int, str], list[Mapping[str, Any]]] = defaultdict(list)
    for r in rows:
        grouped[(int(r["Fleet Size"]), str(r["Tier Label"]))].append(r)

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.5, 5.0), dpi=220)
    n_tiers = max(1, len(tiers_present))
    width = 0.78 / n_tiers
    xs = list(range(len(fleets)))

    for idx, tier in enumerate(tiers_present):
        offset = (idx - (n_tiers - 1) / 2.0) * width
        color = TIER_COLORS.get(tier, f"C{idx}")
        mean_totals = [
            mean(float(r["Mean Total Time (s)"]) for r in grouped[(f, tier)])
            if grouped[(f, tier)]
            else 0.0
            for f in fleets
        ]
        overflows = [
            sum(int(r["Capacity Overflows"]) for r in grouped[(f, tier)])
            for f in fleets
        ]

        b1 = ax1.bar(
            [x + offset for x in xs],
            mean_totals,
            width=width * 0.92,
            label=tier,
            color=color,
            edgecolor="#0f172a",
            linewidth=0.6,
        )
        for bar, v in zip(b1, mean_totals, strict=True):
            ax1.text(
                bar.get_x() + bar.get_width() / 2.0,
                bar.get_height() + 0.8,
                f"{v:.1f}",
                ha="center",
                va="bottom",
                fontsize=8,
                fontweight="bold",
            )

        b2 = ax2.bar(
            [x + offset for x in xs],
            overflows,
            width=width * 0.92,
            label=tier,
            color=color,
            edgecolor="#0f172a",
            linewidth=0.6,
        )
        for bar, v in zip(b2, overflows, strict=True):
            ax2.text(
                bar.get_x() + bar.get_width() / 2.0,
                bar.get_height() + 0.12,
                f"{v}",
                ha="center",
                va="bottom",
                fontsize=8.5,
                fontweight="bold",
            )

    for ax, ylabel, title in (
        (ax1, "Mean Total Time (s)", "Mean Total Time Across Fleet Sizes"),
        (ax2, "Total Capacity Overflows", "Capacity Overflows Across Fleet Sizes"),
    ):
        ax.set_xticks(xs)
        ax.set_xticklabels([f"{f} Elevators" for f in fleets], fontsize=9.5)
        ax.set_ylabel(ylabel, fontsize=10, fontweight="bold")
        ax.set_title(title, fontsize=11, fontweight="bold", pad=10)
        ax.grid(axis="y", linestyle="--", alpha=0.35)
        ax.set_axisbelow(True)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)

    ax1.legend(frameon=True, facecolor="white", edgecolor="#cbd5e1", loc="upper right")
    fig.suptitle(
        "Multi-Fleet Scalability (2E / 4E / 6E × 5 Traffic Profiles)",
        fontsize=13,
        fontweight="bold",
        y=1.01,
    )
    fig.tight_layout()

    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=220, bbox_inches="tight")
    plt.close(fig)
    data = buf.getvalue()
    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(data)
    return data


def generate_all_report_charts(results_dir: Path) -> list[Path]:
    """Generate the 3 official high-DPI PNG charts from CSVs in ``results_dir``."""
    charts_dir = results_dir / "charts"
    charts_dir.mkdir(parents=True, exist_ok=True)

    with (results_dir / "three_tier_comparison_5profiles.csv").open(encoding="utf-8") as f:
        rows_5p = list(csv.DictReader(f))
    with (results_dir / "three_tier_comparison_multifleet.csv").open(encoding="utf-8") as f:
        rows_mf = list(csv.DictReader(f))

    p1 = charts_dir / "chart1_5profiles_mean_total_time.png"
    p2 = charts_dir / "chart2_5profiles_p95_wait_time.png"
    p3 = charts_dir / "chart3_multifleet_scalability.png"

    _bar_chart_5profiles(
        rows_5p,
        metric_key="Mean Total Time (s)",
        ylabel="Mean Total Time (s)",
        title="3-Tier Comparison: Mean Total Time Across 5 Traffic Profiles (4E, Heavy)",
        out_path=p1,
    )
    _bar_chart_5profiles(
        rows_5p,
        metric_key="P95 Wait Time (s)",
        ylabel="P95 Wait Time (s)",
        title="3-Tier Comparison: P95 Wait Time Across 5 Traffic Profiles (4E, Heavy)",
        out_path=p2,
    )
    _multifleet_subplot(rows_mf, out_path=p3)
    return [p1, p2, p3]


def render_web_comparison_charts(
    runs: Sequence[Mapping[str, Any]],
    *,
    charts_dir: Path | None = None,
) -> dict[str, bytes]:
    """Render high-DPI PNG comparison charts from Web UI selected comparison runs."""
    labels = [
        f"{r.get('simName', 'Sim')} | {r.get('label', r.get('allocatorId', 'Algo'))}"
        for r in runs
    ]
    avg_totals = [float(r.get("avgTotal", 0.0)) for r in runs]
    p95_waits = [float(r.get("p95Wait", 0.0)) for r in runs]
    empty_dists = [float(r.get("emptyDistanceM", 0.0)) for r in runs]

    charts: dict[str, bytes] = {}
    chart_specs = (
        (
            "chart_mean_total_time.png",
            avg_totals,
            "Mean Total Time (s)",
            "Selected Runs: Mean Total Time",
            "#0ea5e9",
        ),
        (
            "chart_p95_wait_time.png",
            p95_waits,
            "P95 Wait Time (s)",
            "Selected Runs: P95 Wait Time",
            "#8b5cf6",
        ),
        (
            "chart_empty_distance.png",
            empty_dists,
            "Empty Distance (m)",
            "Selected Runs: Empty Distance",
            "#10b981",
        ),
    )
    for fname, vals, ylabel, title, color in chart_specs:
        fig, ax = plt.subplots(figsize=(max(7.5, 1.35 * len(labels)), 4.8), dpi=220)
        xs = list(range(len(labels)))
        bars = ax.bar(xs, vals, color=color, edgecolor="#0f172a", linewidth=0.6, width=0.58)
        for bar, v in zip(bars, vals, strict=True):
            ax.text(
                bar.get_x() + bar.get_width() / 2.0,
                bar.get_height() + max(0.3, 0.015 * (max(vals) if vals else 1.0)),
                f"{v:.1f}",
                ha="center",
                va="bottom",
                fontsize=8.5,
                fontweight="bold",
            )
        ax.set_xticks(xs)
        ax.set_xticklabels(labels, rotation=22, ha="right", fontsize=8.5)
        ax.set_ylabel(ylabel, fontsize=10, fontweight="bold")
        ax.set_title(title, fontsize=12, fontweight="bold", pad=10)
        ax.grid(axis="y", linestyle="--", alpha=0.35)
        ax.set_axisbelow(True)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        fig.tight_layout()

        buf = io.BytesIO()
        fig.savefig(buf, format="png", dpi=220)
        plt.close(fig)
        png_bytes = buf.getvalue()
        charts[fname] = png_bytes
        if charts_dir is not None:
            charts_dir.mkdir(parents=True, exist_ok=True)
            (charts_dir / fname).write_bytes(png_bytes)

    return charts
