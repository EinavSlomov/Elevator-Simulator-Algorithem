import json
from pathlib import Path

import pytest

from elevator_sim.core.config import SimulationConfig
from elevator_sim.core.models import CallRequest
from elevator_sim.generator.io import (
    REQUEST_CSV_HEADER,
    load_requests,
    load_requests_csv,
    load_requests_json,
    requests_to_csv_string,
    requests_to_json_dict,
    save_requests,
    save_requests_csv,
    save_requests_json,
)
from elevator_sim.generator.request_generator import RequestGenerator

CONFIGS_DIR = Path(__file__).resolve().parents[2] / "configs"


def test_csv_round_trip_preserves_exact_fields_and_lf_endings(tmp_path: Path) -> None:
    cfg = SimulationConfig.from_json_file(CONFIGS_DIR / "default_building.json")
    reqs = RequestGenerator(cfg).generate(seed=42)

    csv_path = tmp_path / "nested" / "requests.csv"
    save_requests_csv(reqs, csv_path)

    raw_bytes = csv_path.read_bytes()
    assert b"\r\n" not in raw_bytes
    text = raw_bytes.decode("utf-8")
    assert text.splitlines()[0] == ",".join(REQUEST_CSV_HEADER)
    assert requests_to_csv_string(reqs) == text

    loaded = load_requests_csv(csv_path, config=cfg)
    assert loaded == reqs


def test_json_envelope_and_bare_array_round_trip(tmp_path: Path) -> None:
    cfg = SimulationConfig.from_json_file(CONFIGS_DIR / "default_building.json")
    reqs = RequestGenerator(cfg).generate(seed=101)

    json_path = tmp_path / "requests.json"
    save_requests_json(reqs, json_path, config=cfg)

    raw_bytes = json_path.read_bytes()
    assert b"\r\n" not in raw_bytes
    payload = json.loads(raw_bytes.decode("utf-8"))
    assert payload["schema_version"] == "1.0"
    assert payload["config_hash"] == cfg.config_hash()
    assert payload["request_count"] == len(reqs)

    loaded = load_requests_json(json_path, config=cfg)
    assert loaded == reqs

    bare_path = tmp_path / "bare.json"
    bare_path.write_text(
        json.dumps([{"time": 1.5, "src": 0, "target": 5}]),
        encoding="utf-8",
        newline="\n",
    )
    bare_loaded = load_requests(bare_path, config=cfg)
    assert bare_loaded == [
        CallRequest(
            id=1,
            call_time=1.5,
            src=0,
            target=5,
            passenger_count=1,
            weight_kg=cfg.traffic.avg_passenger_weight_kg,
        )
    ]


def test_ex3_compact_three_column_csv_and_unicode_path_support(tmp_path: Path) -> None:
    cfg = SimulationConfig.from_json_file(CONFIGS_DIR / "default_building.json")
    unicode_csv = tmp_path / "בקשות_בדיקה.csv"
    unicode_csv.write_text(
        "\ufefftime, src, target\n"
        "5.0,0,10\n"
        "\n"
        "1.25,4,0\n",
        encoding="utf-8",
        newline="\n",
    )

    loaded = load_requests(unicode_csv, config=cfg)
    assert loaded == [
        CallRequest(
            id=2,
            call_time=1.25,
            src=4,
            target=0,
            passenger_count=1,
            weight_kg=cfg.traffic.avg_passenger_weight_kg,
        ),
        CallRequest(
            id=1,
            call_time=5.0,
            src=0,
            target=10,
            passenger_count=1,
            weight_kg=cfg.traffic.avg_passenger_weight_kg,
        ),
    ]

    # Auto-assigned IDs start above any explicit IDs when mixed
    mixed_csv = tmp_path / "mixed_ids.csv"
    mixed_csv.write_text(
        "id,call_time,src,target\n"
        ",2.0,0,3\n"
        "5,1.0,2,0\n",
        encoding="utf-8",
        newline="\n",
    )
    mixed = load_requests_csv(mixed_csv, config=cfg, default_avg_weight_kg=80.0)
    assert [(r.id, r.call_time) for r in mixed] == [(5, 1.0), (6, 2.0)]


def test_io_rejects_malformed_requests_and_config_violations(tmp_path: Path) -> None:
    cfg = SimulationConfig.from_json_file(CONFIGS_DIR / "default_building.json")

    bad_csv_cases = [
        ("same_floor.csv", "time,src,target\n1.0,3,3\n"),
        ("duplicate_ids.csv", "id,time,src,target\n1,1.0,0,5\n1,2.0,1,4\n"),
        ("missing_col.csv", "time,src\n1.0,0\n"),
        ("extra_token.csv", "time,src,target\n1.0,0,5,extra\n"),
        ("conflicting_time.csv", "time,call_time,src,target\n1.0,2.0,0,5\n"),
        ("float_src.csv", "time,src,target\n1.0,2.5,5\n"),
        ("negative_time.csv", "time,src,target\n-0.5,0,5\n"),
    ]
    for filename, content in bad_csv_cases:
        bad_path = tmp_path / filename
        bad_path.write_text(content, encoding="utf-8", newline="\n")
        with pytest.raises(ValueError):
            load_requests_csv(bad_path)

    # Out-of-range floor and excess capacity rejected when config supplied
    out_of_bounds_csv = tmp_path / "oob.csv"
    out_of_bounds_csv.write_text("time,src,target\n1.0,0,99\n", encoding="utf-8", newline="\n")
    with pytest.raises(ValueError):
        load_requests_csv(out_of_bounds_csv, config=cfg)

    oversized_csv = tmp_path / "oversized.csv"
    oversized_csv.write_text(
        "time,src,target,passenger_count,weight_kg\n1.0,0,5,25,500.0\n",
        encoding="utf-8",
        newline="\n",
    )
    with pytest.raises(ValueError):
        load_requests_csv(oversized_csv, config=cfg)

    bad_ext = tmp_path / "requests.txt"
    bad_ext.write_text("hello", encoding="utf-8")
    with pytest.raises(ValueError):
        load_requests(bad_ext)
    with pytest.raises(ValueError):
        save_requests([], bad_ext)

    bad_json = tmp_path / "malformed.json"
    bad_json.write_text("{not valid json", encoding="utf-8")
    with pytest.raises(ValueError):
        load_requests_json(bad_json)


def test_empty_request_stream_round_trips_csv_and_json(tmp_path: Path) -> None:
    cfg = SimulationConfig.from_json_file(CONFIGS_DIR / "default_building.json")

    csv_p = tmp_path / "empty.csv"
    save_requests_csv([], csv_p)
    assert load_requests_csv(csv_p) == []

    json_p = tmp_path / "empty.json"
    save_requests_json([], json_p, config=cfg)
    assert json.loads(json_p.read_text(encoding="utf-8"))["request_count"] == 0
    assert load_requests_json(json_p, config=cfg) == []


def test_io_rejects_unknown_fields_corrupt_envelope_and_duplicate_save_ids(
    tmp_path: Path,
) -> None:
    typo_csv = tmp_path / "typo_cols.csv"
    typo_csv.write_text(
        "id,call_time,src,target,passanger_count,wieght_kg\n"
        "1,0.5,0,5,4,300.0\n",
        encoding="utf-8",
        newline="\n",
    )
    with pytest.raises(ValueError):
        load_requests_csv(typo_csv)

    typo_json = tmp_path / "typo_keys.json"
    typo_json.write_text(
        json.dumps([{"time": 1.0, "src": 0, "target": 5, "passengers": 4}]),
        encoding="utf-8",
        newline="\n",
    )
    with pytest.raises(ValueError):
        load_requests_json(typo_json)

    bad_ver = tmp_path / "bad_ver.json"
    bad_ver.write_text(
        json.dumps({"schema_version": "2.0", "requests": []}),
        encoding="utf-8",
        newline="\n",
    )
    with pytest.raises(ValueError):
        load_requests_json(bad_ver)

    bad_count = tmp_path / "bad_count.json"
    bad_count.write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "request_count": 5,
                "requests": [{"time": 1.0, "src": 0, "target": 5}],
            }
        ),
        encoding="utf-8",
        newline="\n",
    )
    with pytest.raises(ValueError):
        load_requests_json(bad_count)

    bool_count = tmp_path / "bool_count.json"
    bool_count.write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "request_count": True,
                "requests": [{"time": 1.0, "src": 0, "target": 5}],
            }
        ),
        encoding="utf-8",
        newline="\n",
    )
    with pytest.raises(ValueError):
        load_requests_json(bool_count)

    dup_reqs = [
        CallRequest(id=1, call_time=0.5, src=0, target=4),
        CallRequest(id=1, call_time=1.0, src=2, target=0),
    ]
    with pytest.raises(ValueError):
        requests_to_csv_string(dup_reqs)
    with pytest.raises(ValueError):
        requests_to_json_dict(dup_reqs)
