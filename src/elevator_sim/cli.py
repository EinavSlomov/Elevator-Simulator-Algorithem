"""Headless CLI runner and multi-algorithm benchmark comparator."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

from elevator_sim.allocators import (
    BUILTIN_ALLOCATORS,
    AlgorithmLoader,
    Allocator,
    AllocatorError,
    get_builtin_allocator,
)
from elevator_sim.core import BenchmarkResult, CallRequest, SimulationConfig, SimulationEngine
from elevator_sim.generator import RequestGenerator, load_requests

__all__ = [
    "build_arg_parser",
    "format_benchmark_table",
    "main",
    "resolve_allocator",
    "run_benchmark_suite",
]

_DEFAULT_BUILTIN_ORDER: tuple[str, ...] = ("fcfs", "nearest", "scan", "smart_dd")


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", value.strip()).strip("_").lower()
    return slug or "allocator"


def resolve_allocator(
    spec: str,
    *,
    timeout_ms: float | None = None,
    wrap_protected: bool = True,
) -> Allocator:
    """Resolve a built-in allocator slug or load an external ``.py`` plugin."""
    cleaned = spec.strip()
    if cleaned.lower() in BUILTIN_ALLOCATORS:
        return get_builtin_allocator(cleaned)

    candidate_path = Path(cleaned)
    if cleaned.lower().endswith(".py") or candidate_path.is_file():
        return AlgorithmLoader.load_from_file(
            candidate_path,
            wrap_protected=wrap_protected,
            timeout_ms=timeout_ms,
        )

    return get_builtin_allocator(cleaned)


def run_benchmark_suite(
    config: SimulationConfig,
    requests: Sequence[CallRequest],
    allocator_specs: Sequence[str],
    *,
    out_log_dir: Path | None = None,
    wrap_protected: bool = True,
    timeout_ms: float | None = None,
) -> list[tuple[BenchmarkResult, str]]:
    """Run all selected allocators on identical config/requests and capture logs."""
    effective_timeout = (
        timeout_ms
        if timeout_ms is not None
        else float(config.simulation.allocator_timeout_ms)
    )
    allocators = [
        resolve_allocator(
            spec,
            timeout_ms=effective_timeout if wrap_protected else None,
            wrap_protected=wrap_protected,
        )
        for spec in allocator_specs
    ]

    if out_log_dir is not None:
        out_log_dir.mkdir(parents=True, exist_ok=True)

    outputs: list[tuple[BenchmarkResult, str]] = []
    used_slugs: set[str] = set()
    for idx, allocator in enumerate(allocators, start=1):
        engine = SimulationEngine(config, allocator, requests)
        result = engine.run_headless()
        item10_csv = engine.recorder.to_item10_csv_string()
        outputs.append((result, item10_csv))

        if out_log_dir is not None:
            base_slug = _slugify(result.algorithm_name)
            slug = base_slug if base_slug not in used_slugs else f"{base_slug}_{idx}"
            used_slugs.add(slug)
            log_path = out_log_dir / f"{slug}_item10.csv"
            log_path.write_text(item10_csv, encoding="utf-8", newline="\n")

    return outputs


def format_benchmark_table(results: Sequence[BenchmarkResult]) -> str:
    """Format benchmark metrics into a clean fixed-width summary table."""
    if not results:
        return "No benchmark results."

    headers = (
        "Algorithm",
        "Reqs",
        "Done",
        "Unserved",
        "AvgWait",
        "P95Wait",
        "AvgTotal",
        "P95Total",
        "Dist(m)",
        "Stops",
        "Reopens",
        "Overflows",
    )
    rows = [
        (
            res.algorithm_name,
            str(res.total_requests),
            str(res.completed_requests),
            str(res.unserved_requests),
            f"{res.avg_wait_time_s:.2f}s",
            f"{res.p95_wait_time_s:.2f}s",
            f"{res.avg_total_time_s:.2f}s",
            f"{res.p95_total_time_s:.2f}s",
            f"{res.total_distance_m:.1f}",
            str(res.total_stops),
            str(res.total_door_reopens),
            str(res.capacity_overflow_count),
        )
        for res in results
    ]
    widths = [
        max(len(headers[col]), *(len(row[col]) for row in rows))
        for col in range(len(headers))
    ]

    def _fmt_row(vals: tuple[str, ...]) -> str:
        parts = [vals[0].ljust(widths[0])]
        parts.extend(vals[i].rjust(widths[i]) for i in range(1, len(vals)))
        return "  ".join(parts)

    sep = "  ".join("-" * w for w in widths)
    lines = [_fmt_row(headers), sep, *(_fmt_row(row) for row in rows)]
    return "\n".join(lines)


def build_arg_parser() -> argparse.ArgumentParser:
    """Build argument parser for the headless elevator benchmark CLI."""
    parser = argparse.ArgumentParser(
        prog="elevator-sim",
        description="Run headless Smart Elevator Destination Dispatch simulations & benchmarks.",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help=(
            "Path to SimulationConfig JSON "
            "(defaults to configs/default_building.json or built-in defaults)."
        ),
    )
    parser.add_argument(
        "--requests",
        type=Path,
        default=None,
        help=(
            "Optional CSV/JSON request stream "
            "(generates traffic with RequestGenerator if omitted)."
        ),
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=None,
        help="Optional RNG seed override for traffic generation and result metadata.",
    )
    parser.add_argument(
        "--allocator",
        action="append",
        default=None,
        help=(
            "Allocator slug (fcfs, nearest, scan, smart_dd), 'all', or .py plugin path. "
            "Can be passed multiple times; defaults to 'smart_dd'."
        ),
    )
    parser.add_argument(
        "--out-log",
        type=Path,
        default=None,
        help="Directory to write <allocator>_item10.csv chronological event logs.",
    )
    parser.add_argument(
        "--out-json",
        type=Path,
        default=None,
        help="File path to write JSON benchmark summary envelope.",
    )
    parser.add_argument(
        "--no-timeout",
        action="store_true",
        help="Disable per-call allocator timeout protection for external .py plugins.",
    )
    return parser


def _expand_allocator_specs(raw_specs: Sequence[str] | None) -> list[str]:
    if not raw_specs:
        return ["smart_dd"]
    expanded: list[str] = []
    for spec in raw_specs:
        if spec.strip().lower() == "all":
            expanded.extend(_DEFAULT_BUILTIN_ORDER)
        else:
            expanded.append(spec)
    return expanded


def _load_config(config_path: Path | None, seed_override: int | None) -> SimulationConfig:
    if config_path is not None:
        config = SimulationConfig.from_json_file(config_path)
    else:
        default_preset = Path("configs/default_building.json")
        config = (
            SimulationConfig.from_json_file(default_preset)
            if default_preset.is_file()
            else SimulationConfig()
        )
    if seed_override is not None:
        config = config.model_copy(
            update={
                "simulation": config.simulation.model_copy(
                    update={"random_seed": seed_override}
                )
            }
        )
    return config


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint returning process exit status (0 on success)."""
    parser = build_arg_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    try:
        config = _load_config(args.config, args.seed)
        if args.requests is not None:
            requests = load_requests(args.requests, config=config)
        else:
            requests = RequestGenerator(config).generate(seed=config.simulation.random_seed)

        specs = _expand_allocator_specs(args.allocator)
        outputs = run_benchmark_suite(
            config,
            requests,
            specs,
            out_log_dir=args.out_log,
            wrap_protected=not args.no_timeout,
        )
        results = [res for res, _ in outputs]
        if args.out_json is not None:
            args.out_json.parent.mkdir(parents=True, exist_ok=True)
            payload: dict[str, Any] = {
                "schema_version": "1.0",
                "config_hash": config.config_hash(),
                "request_count": len(requests),
                "results": [asdict(res) for res in results],
            }
            args.out_json.write_text(
                json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
                newline="\n",
            )
    except (AllocatorError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(format_benchmark_table(results))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
