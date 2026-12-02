import json
from pathlib import Path

from elevator_sim.allocators import AlgorithmLoader
from elevator_sim.cli import main
from elevator_sim.core import SimulationConfig, SimulationEngine
from elevator_sim.generator import RequestGenerator

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIGS_DIR = REPO_ROOT / "configs"
EXAMPLES_DIR = REPO_ROOT / "examples"


def test_sample_external_allocator_loads_and_passes_simulation_engine() -> None:
    plugin_path = EXAMPLES_DIR / "sample_external_allocator.py"
    alloc = AlgorithmLoader.load_from_file(plugin_path, wrap_protected=True)

    cfg = SimulationConfig.from_json_file(CONFIGS_DIR / "stress_small_2elev.json")
    reqs = RequestGenerator(cfg).generate()
    res = SimulationEngine(cfg, alloc, reqs).run_headless()

    assert res.total_requests == len(reqs)
    assert res.completed_requests == len(reqs)
    assert res.unserved_requests == 0


def test_cli_runs_all_builtin_allocators_and_exports_json_and_item10_logs(
    tmp_path: Path,
    capsys,
) -> None:
    out_log_dir = tmp_path / "logs"
    out_json = tmp_path / "summary.json"
    exit_code = main(
        [
            "--config",
            str(CONFIGS_DIR / "stress_small_2elev.json"),
            "--allocator",
            "all",
            "--out-log",
            str(out_log_dir),
            "--out-json",
            str(out_json),
        ]
    )
    assert exit_code == 0

    captured = capsys.readouterr()
    assert "FCFSAllocator" in captured.out
    assert "NearestElevatorAllocator" in captured.out
    assert "SCANLookAllocator" in captured.out
    assert "SmartDestinationDispatchAllocator" in captured.out

    assert out_json.is_file()
    raw_json = out_json.read_bytes()
    assert b"\r\n" not in raw_json
    payload = json.loads(raw_json.decode("utf-8"))
    assert payload["schema_version"] == "1.0"
    assert len(payload["results"]) == 4
    assert all(item["unserved_requests"] == 0 for item in payload["results"])

    csv_files = sorted(out_log_dir.glob("*_item10.csv"))
    assert len(csv_files) == 4
    for csv_file in csv_files:
        raw_csv = csv_file.read_bytes()
        assert b"\r\n" not in raw_csv
        assert raw_csv.decode("utf-8").startswith("event_type,time_s,")


def test_cli_runs_custom_requests_csv_and_external_plugin_with_seed_override(
    tmp_path: Path,
    capsys,
) -> None:
    out_json = tmp_path / "custom_run.json"
    exit_code = main(
        [
            "--config",
            str(CONFIGS_DIR / "stress_small_2elev.json"),
            "--requests",
            str(EXAMPLES_DIR / "sample_requests.csv"),
            "--allocator",
            "smart_dd",
            "--allocator",
            str(EXAMPLES_DIR / "sample_external_allocator.py"),
            "--seed",
            "999",
            "--out-json",
            str(out_json),
        ]
    )
    assert exit_code == 0
    captured = capsys.readouterr()
    assert "SmartDestinationDispatchAllocator" in captured.out
    assert "LeastLoadedDestinationAllocator" in captured.out

    payload = json.loads(out_json.read_text(encoding="utf-8"))
    assert len(payload["results"]) == 2
    assert payload["request_count"] == 44
    assert all(r["random_seed"] == 999 for r in payload["results"])


def test_cli_returns_nonzero_exit_on_missing_file_or_unknown_allocator(
    tmp_path: Path,
    capsys,
) -> None:
    rc_missing_cfg = main(["--config", str(tmp_path / "does_not_exist.json")])
    assert rc_missing_cfg != 0
    assert capsys.readouterr().err.strip()

    rc_bad_alloc = main(
        [
            "--config",
            str(CONFIGS_DIR / "stress_small_2elev.json"),
            "--allocator",
            "nonexistent_algo",
        ]
    )
    assert rc_bad_alloc != 0
    assert capsys.readouterr().err.strip()

    rc_missing_reqs = main(
        [
            "--config",
            str(CONFIGS_DIR / "stress_small_2elev.json"),
            "--requests",
            str(tmp_path / "missing.csv"),
        ]
    )
    assert rc_missing_reqs != 0
    assert capsys.readouterr().err.strip()
