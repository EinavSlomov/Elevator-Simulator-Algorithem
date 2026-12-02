"""Reproducible M7 multi-fleet/profile benchmark matrix & pure-Python SVG charts."""

from __future__ import annotations

import argparse
import html
import json
import math
import threading
import time
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from elevator_sim.allocators import (
    FCFSAllocator,
    NearestElevatorAllocator,
    SCANLookAllocator,
    SmartDestinationDispatchAllocator,
)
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
from elevator_sim.hardware import ESP32HardwareConfig, create_esp32_allocator

REPO_ROOT = Path(__file__).resolve().parents[1]
CONFIGS_DIR = REPO_ROOT / "configs"

ALLOCATOR_COLORS: dict[str, str] = {
    "FCFS": "#94a3b8",
    "Nearest": "#f59e0b",
    "SCANLook": "#a78bfa",
    "SmartDD": "#38bdf8",
    "ESP32 HIL": "#22c55e",
}


def _esp32_firmware_score_mirror(payload: dict[str, Any]) -> int:
    """Pure-Python equivalent of firmware/esp32_allocator/src/allocator_logic.cpp."""
    req = payload["req"]
    bldg = payload["bldg"]
    fh = float(bldg["fh"]) or 3.5
    elevs = bldg["elevs"]
    if not elevs:
        return 0

    src = int(req["src"])
    tgt = int(req["tgt"])
    pax = int(req["pax"])
    wt = float(req["wt"])
    req_dir = 1 if tgt > src else (-1 if tgt < src else 0)

    def _travel(dist_floors: float) -> float:
        d_m = abs(dist_floors) * fh
        if d_m <= 1e-4:
            return 0.0
        v, a = 2.5, 1.0
        if d_m >= (v * v) / a:
            return (d_m / v) + (v / a)
        return 2.0 * math.sqrt(d_m / a)

    best_id = int(elevs[0]["id"])
    best_score = float("inf")
    door_cycle_s = 5.3
    for elev in elevs:
        fl = float(elev["fl"])
        edir = int(elev["dir"])
        stops = [int(s) for s in elev["stops"]]
        if edir == 0 and not stops:
            wait_est = _travel(src - fl)
        elif edir == req_dir and (
            (req_dir > 0 and src >= fl - 0.15) or (req_dir < 0 and src <= fl + 0.15)
        ):
            between = sum(
                1
                for s in stops
                if (req_dir > 0 and fl < s < src) or (req_dir < 0 and fl > s > src)
            )
            wait_est = _travel(src - fl) + between * door_cycle_s
        else:
            extreme = fl
            for s in stops:
                if edir >= 0 and s > extreme:
                    extreme = float(s)
                elif edir < 0 and s < extreme:
                    extreme = float(s)
            wait_est = (
                _travel(extreme - fl)
                + _travel(src - extreme)
                + len(stops) * (0.65 * door_cycle_s)
            )

        new_cost = (wait_est + _travel(float(tgt - src))) * pax
        src_in, tgt_in = src in stops, tgt in stops
        new_stops = (0 if src_in else 1) + (0 if tgt_in else 1)
        existing_delay = 0.65 * int(elev["pax"]) * (new_stops * door_cycle_s)
        bonus = (1.5 if src_in else 0.0) + (1.5 if tgt_in else 0.0)
        overload = (
            120.0
            if (int(elev["pax"]) + pax > int(elev["cap"]))
            or (float(elev["wt"]) + wt > float(elev["cap_w"]) + 1e-3)
            else 0.0
        )
        score = new_cost + existing_delay - bonus + overload
        if score < best_score:
            best_score = score
            best_id = int(elev["id"])
    return best_id


def _start_esp32_twin() -> tuple[ThreadingHTTPServer, int]:
    class _TwinHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/health":
                body = b'{"status":"ok","algo":"esp32_smart_dd"}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

        def do_POST(self) -> None:  # noqa: N802
            n = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(n)
            if self.path == "/allocate":
                payload = json.loads(raw.decode("utf-8"))
                out = json.dumps(
                    {
                        "req_id": payload["req"]["id"],
                        "elevator_id": _esp32_firmware_score_mirror(payload),
                        "stop_queue_override": None,
                        "algo": "esp32_smart_dd",
                        "device_us": 260,
                    }
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)
                return
            self.send_response(404)
            self.end_headers()

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), _TwinHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, int(server.server_address[1])


def _run_suite_for_scenario(
    cfg: SimulationConfig,
    twin_port: int,
    *,
    seed: int,
) -> list[dict[str, Any]]:
    reqs = RequestGenerator(cfg).generate(seed=seed)
    entries: list[tuple[str, Any]] = [
        ("FCFS", FCFSAllocator()),
        ("Nearest", NearestElevatorAllocator()),
        ("SCANLook", SCANLookAllocator()),
        ("SmartDD", SmartDestinationDispatchAllocator()),
        (
            "ESP32 HIL",
            create_esp32_allocator(
                ESP32HardwareConfig(
                    transport="wifi_http",
                    host="127.0.0.1",
                    port=twin_port,
                    timeout_ms=500.0,
                    fallback_on_error=False,
                )
            ),
        ),
    ]
    rows: list[dict[str, Any]] = []
    for label, alloc in entries:
        try:
            res = SimulationEngine(cfg, alloc, reqs).run_headless()
            row = asdict(res)
            row["label"] = label
            tel_fn = getattr(alloc, "get_telemetry", None)
            row["hardware_telemetry"] = tel_fn() if callable(tel_fn) else None
            rows.append(row)
        finally:
            close_fn = getattr(alloc, "close", None)
            if callable(close_fn):
                close_fn()
    return rows


def run_benchmark_matrix(
    *,
    quick: bool = False,
    seed: int = 42,
    duration_override_s: float | None = None,
) -> dict[str, Any]:
    """Execute multi-fleet, 5-profile, and 4E latency breakdown benchmarks."""
    t0 = time.perf_counter()
    dur_override = 30.0 if quick and duration_override_s is None else duration_override_s

    def _maybe_override_duration(cfg: SimulationConfig) -> SimulationConfig:
        if dur_override is None:
            return cfg
        return cfg.model_copy(
            update={"traffic": cfg.traffic.model_copy(update={"duration_s": dur_override})}
        )

    cfg_2e = _maybe_override_duration(
        SimulationConfig.from_json_file(CONFIGS_DIR / "stress_small_2elev.json")
    )
    cfg_4e = _maybe_override_duration(
        SimulationConfig.from_json_file(CONFIGS_DIR / "default_building.json")
    )
    cfg_6e = _maybe_override_duration(
        SimulationConfig.from_json_file(CONFIGS_DIR / "stress_heavy_6elev.json")
    )
    cfg_8e = _maybe_override_duration(
        SimulationConfig(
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
                random_seed=seed,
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
    )

    server, port = _start_esp32_twin()
    try:
        fleet_scaling: dict[str, list[dict[str, Any]]] = {
            "2E": _run_suite_for_scenario(cfg_2e, port, seed=seed),
            "4E": _run_suite_for_scenario(cfg_4e, port, seed=seed),
            "6E": _run_suite_for_scenario(cfg_6e, port, seed=seed),
            "8E": _run_suite_for_scenario(cfg_8e, port, seed=seed),
        }

        profile_dur = 30.0 if quick else (dur_override if dur_override is not None else 180.0)
        profile_comparison: dict[str, list[dict[str, Any]]] = {}
        for profile in TrafficProfile:
            p_cfg = cfg_4e.model_copy(
                update={
                    "traffic": cfg_4e.traffic.model_copy(
                        update={"profile": profile, "duration_s": profile_dur}
                    )
                }
            )
            profile_comparison[profile.value] = _run_suite_for_scenario(p_cfg, port, seed=seed)
    finally:
        server.shutdown()
        server.server_close()

    return {
        "schema_version": "1.0",
        "quick_mode": quick,
        "seed": seed,
        "elapsed_s": round(time.perf_counter() - t0, 2),
        "fleet_scaling": fleet_scaling,
        "profile_comparison": profile_comparison,
        "latency_breakdown_4e": fleet_scaling["4E"],
    }


def _finite_non_neg(value: Any) -> float:
    num = float(value)
    return max(0.0, num) if math.isfinite(num) else 0.0


def _safe_axis_ceiling(values: list[float]) -> float:
    raw_max = max((v for v in values if math.isfinite(v) and v >= 0.0), default=1.0)
    if raw_max <= 1e-6:
        return 10.0
    step = 10.0 if raw_max <= 100.0 else 25.0 if raw_max <= 250.0 else 50.0
    return math.ceil((raw_max * 1.12) / step) * step


def render_grouped_bar_svg(
    *,
    title: str,
    subtitle: str,
    categories: list[str],
    series: list[tuple[str, str, list[float]]],
    y_label: str,
) -> str:
    """Render a self-contained high-contrast grouped vertical bar SVG chart."""
    width, height = 940, 480
    pad_l, pad_r, pad_t, pad_b = 84, 30, 96, 64
    plot_w = width - pad_l - pad_r
    plot_h = height - pad_t - pad_b

    all_vals = [v for _, _, vals in series for v in vals]
    y_max = max(_safe_axis_ceiling(all_vals), 1e-6)

    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" font-family="Segoe UI, Arial, sans-serif">',
        f'<rect width="{width}" height="{height}" rx="12" fill="#0f172a"/>',
        f'<text x="{pad_l}" y="34" fill="#f8fafc" font-size="18" font-weight="700">'
        f"{html.escape(title)}</text>",
        f'<text x="{pad_l}" y="55" fill="#94a3b8" font-size="12">'
        f"{html.escape(subtitle)}</text>",
    ]

    # Top horizontal legend
    lx = pad_l
    for s_name, color, _ in series:
        parts.append(f'<rect x="{lx}" y="68" width="12" height="12" rx="3" fill="{color}"/>')
        parts.append(
            f'<text x="{lx + 17}" y="78" fill="#cbd5e1" font-size="11.5">'
            f"{html.escape(s_name)}</text>"
        )
        lx += 28 + len(s_name) * 7.2

    # Horizontal gridlines
    for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
        gy = pad_t + plot_h * (1.0 - frac)
        val = y_max * frac
        parts.append(
            f'<line x1="{pad_l}" y1="{gy:.1f}" x2="{pad_l + plot_w}" y2="{gy:.1f}" '
            'stroke="#1e293b" stroke-width="1"/>'
        )
        parts.append(
            f'<text x="{pad_l - 10}" y="{gy + 4:.1f}" fill="#94a3b8" '
            f'font-size="11" text-anchor="end">{val:.0f}</text>'
        )

    parts.append(
        f'<text x="24" y="{pad_t + plot_h / 2:.1f}" fill="#cbd5e1" font-size="12" '
        f'text-anchor="middle" transform="rotate(-90 24 {pad_t + plot_h / 2:.1f})">'
        f"{html.escape(y_label)}</text>"
    )

    n_cats = max(len(categories), 1)
    n_series = max(len(series), 1)
    group_w = plot_w / n_cats
    bar_gap = 4.0
    bar_w = min(28.0, max(10.0, (group_w * 0.78 - bar_gap * (n_series - 1)) / n_series))
    cluster_w = n_series * bar_w + (n_series - 1) * bar_gap

    for c_idx, cat in enumerate(categories):
        gx = pad_l + c_idx * group_w + (group_w - cluster_w) / 2.0
        parts.append(
            f'<text x="{pad_l + (c_idx + 0.5) * group_w:.1f}" y="{height - 26}" '
            f'fill="#e2e8f0" font-size="12" font-weight="600" text-anchor="middle">'
            f"{html.escape(cat)}</text>"
        )
        for s_idx, (_s_name, color, vals) in enumerate(series):
            val = _finite_non_neg(vals[c_idx]) if c_idx < len(vals) else 0.0
            bar_h = (val / y_max) * plot_h
            bx = gx + s_idx * (bar_w + bar_gap)
            by = pad_t + plot_h - bar_h
            parts.append(
                f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bar_w:.1f}" '
                f'height="{bar_h:.1f}" rx="3" fill="{color}"/>'
            )
            parts.append(
                f'<text x="{bx + bar_w / 2.0:.1f}" y="{by - 5:.1f}" fill="#cbd5e1" '
                f'font-size="9.5" text-anchor="middle">{val:.1f}</text>'
            )

    parts.append("</svg>")
    return "\n".join(parts) + "\n"


def render_stacked_latency_svg(
    *,
    title: str,
    subtitle: str,
    rows: list[dict[str, Any]],
) -> str:
    """Render horizontal Wait + Ride stacked bars and P95 tail markers."""
    width, height = 940, 420
    pad_l, pad_r, pad_t, pad_b = 140, 175, 92, 48
    plot_w = width - pad_l - pad_r
    plot_h = height - pad_t - pad_b

    all_totals = [
        max(
            float(r.get("avg_wait_time_s", 0.0)) + float(r.get("avg_ride_time_s", 0.0)),
            float(r.get("p95_total_time_s", 0.0)),
        )
        for r in rows
    ]
    x_max = max(_safe_axis_ceiling(all_totals), 1e-6)

    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" font-family="Segoe UI, Arial, sans-serif">',
        f'<rect width="{width}" height="{height}" rx="12" fill="#0f172a"/>',
        f'<text x="32" y="34" fill="#f8fafc" font-size="18" font-weight="700">'
        f"{html.escape(title)}</text>",
        f'<text x="32" y="55" fill="#94a3b8" font-size="12">'
        f"{html.escape(subtitle)}</text>",
        '<rect x="32" y="67" width="12" height="12" rx="3" fill="#38bdf8"/>',
        '<text x="49" y="77" fill="#cbd5e1" font-size="11.5">Mean Wait (W)</text>',
        '<rect x="165" y="67" width="12" height="12" rx="3" fill="#818cf8"/>',
        '<text x="182" y="77" fill="#cbd5e1" font-size="11.5">Mean Ride (R)</text>',
        '<polygon points="300,67 306,73 300,79 294,73" fill="#f43f5e"/>',
        '<text x="313" y="77" fill="#cbd5e1" font-size="11.5">P95 Total Time</text>',
    ]

    for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
        gx = pad_l + plot_w * frac
        parts.append(
            f'<line x1="{gx:.1f}" y1="{pad_t}" x2="{gx:.1f}" y2="{pad_t + plot_h}" '
            'stroke="#1e293b" stroke-width="1"/>'
        )
        parts.append(
            f'<text x="{gx:.1f}" y="{height - 20}" fill="#94a3b8" font-size="11" '
            f'text-anchor="middle">{x_max * frac:.0f}s</text>'
        )

    n_rows = max(len(rows), 1)
    row_h = plot_h / n_rows
    bar_h = min(30.0, row_h * 0.58)

    for idx, row in enumerate(rows):
        wait_s = _finite_non_neg(row.get("avg_wait_time_s", 0.0))
        ride_s = _finite_non_neg(row.get("avg_ride_time_s", 0.0))
        p95_s = _finite_non_neg(row.get("p95_total_time_s", 0.0))
        total_s = wait_s + ride_s

        cy = pad_t + (idx + 0.5) * row_h
        by = cy - bar_h / 2.0
        w_px = (wait_s / x_max) * plot_w
        r_px = (ride_s / x_max) * plot_w
        p95_x = pad_l + (p95_s / x_max) * plot_w

        label = str(row.get("label", f"Alg{idx}"))
        parts.append(
            f'<text x="{pad_l - 12}" y="{cy + 4:.1f}" fill="#e2e8f0" font-size="12" '
            f'font-weight="600" text-anchor="end">{html.escape(label)}</text>'
        )
        parts.append(
            f'<rect x="{pad_l}" y="{by:.1f}" width="{w_px:.1f}" '
            f'height="{bar_h:.1f}" rx="3" fill="#38bdf8"/>'
        )
        parts.append(
            f'<rect x="{pad_l + w_px:.1f}" y="{by:.1f}" width="{r_px:.1f}" '
            f'height="{bar_h:.1f}" rx="3" fill="#818cf8"/>'
        )
        parts.append(
            f'<polygon points="{p95_x:.1f},{cy - 7:.1f} {p95_x + 7:.1f},{cy:.1f} '
            f'{p95_x:.1f},{cy + 7:.1f} {p95_x - 7:.1f},{cy:.1f}" fill="#f43f5e"/>'
        )
        parts.append(
            f'<text x="{width - 18}" y="{cy + 4:.1f}" fill="#cbd5e1" font-size="11" '
            f'text-anchor="end">T={total_s:.1f}s | P95={p95_s:.1f}s</text>'
        )

    parts.append("</svg>")
    return "\n".join(parts) + "\n"


def generate_outputs(
    out_json: Path,
    figures_dir: Path,
    *,
    quick: bool = False,
) -> dict[str, Any]:
    """Run benchmark matrix and write JSON summary + 3 SVG charts (LF endings)."""
    summary = run_benchmark_matrix(quick=quick)
    out_json.parent.mkdir(parents=True, exist_ok=True)
    figures_dir.mkdir(parents=True, exist_ok=True)
    out_json.write_text(
        json.dumps(summary, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )

    alloc_order = ["FCFS", "Nearest", "SCANLook", "SmartDD", "ESP32 HIL"]

    fleet_cats = ["2E", "4E", "6E", "8E"]
    fleet_series: list[tuple[str, str, list[float]]] = []
    for alloc in alloc_order:
        vals = [
            next(
                r["avg_total_time_s"]
                for r in summary["fleet_scaling"][cat]
                if r["label"] == alloc
            )
            for cat in fleet_cats
        ]
        fleet_series.append((alloc, ALLOCATOR_COLORS[alloc], vals))
    (figures_dir / "fleet_scaling_mean_total_time.svg").write_text(
        render_grouped_bar_svg(
            title="Multi-Fleet Scaling: Mean Total Service Time (T = Wait + Ride)",
            subtitle="Canonical stress_wave benchmarks across 2, 4, 6, and 8 elevators (seed=42)",
            categories=fleet_cats,
            series=fleet_series,
            y_label="Mean Total Time (s)",
        ),
        encoding="utf-8",
        newline="\n",
    )

    profile_keys = list(summary["profile_comparison"].keys())
    profile_labels = {
        "morning_up_peak": "Morning Up",
        "evening_down_peak": "Evening Down",
        "lunch_two_way": "Lunch 2-Way",
        "interfloor_random": "Interfloor",
        "stress_wave": "Stress Wave",
    }
    profile_cats = [profile_labels.get(k, k) for k in profile_keys]
    profile_series: list[tuple[str, str, list[float]]] = []
    for alloc in alloc_order:
        vals = [
            next(
                r["avg_total_time_s"]
                for r in summary["profile_comparison"][key]
                if r["label"] == alloc
            )
            for key in profile_keys
        ]
        profile_series.append((alloc, ALLOCATOR_COLORS[alloc], vals))
    (figures_dir / "profile_comparison_4e.svg").write_text(
        render_grouped_bar_svg(
            title="Traffic Profile Matrix (4 Elevators, Heavy Load): Mean Total Time (T)",
            subtitle="All 5 NHPP traffic profiles comparing baselines, SmartDD, and ESP32 HIL",
            categories=profile_cats,
            series=profile_series,
            y_label="Mean Total Time (s)",
        ),
        encoding="utf-8",
        newline="\n",
    )

    (figures_dir / "wait_ride_tail_breakdown.svg").write_text(
        render_stacked_latency_svg(
            title="4-Elevator Heavy Stress Wave: Wait vs. Ride & P95 Tail Latency",
            subtitle="Ariel Smart Tower (F0..14, seed=42) sorted by allocator architecture",
            rows=summary["latency_breakdown_4e"],
        ),
        encoding="utf-8",
        newline="\n",
    )
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out-json",
        type=Path,
        default=REPO_ROOT / "docs" / "results" / "m7_benchmark_summary.json",
    )
    parser.add_argument(
        "--figures-dir",
        type=Path,
        default=REPO_ROOT / "docs" / "figures",
    )
    parser.add_argument(
        "--quick",
        action="store_true",
        help="Run condensed 30s scenarios for fast test verification.",
    )
    args = parser.parse_args(argv)
    summary = generate_outputs(args.out_json, args.figures_dir, quick=args.quick)
    print(f"Generated M7 benchmarks & SVG figures in {summary['elapsed_s']}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
