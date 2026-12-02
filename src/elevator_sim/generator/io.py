"""CSV and JSON persistence for elevator call request streams."""

from __future__ import annotations

import csv
import io
import json
import math
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from elevator_sim.core.building import Building
from elevator_sim.core.config import SimulationConfig
from elevator_sim.core.models import CallRequest

REQUEST_CSV_HEADER: tuple[str, ...] = (
    "id",
    "call_time",
    "src",
    "target",
    "passenger_count",
    "weight_kg",
)
_ALLOWED_REQUEST_FIELDS: frozenset[str] = frozenset(
    {"id", "call_time", "time", "src", "target", "passenger_count", "weight_kg"}
)

__all__ = [
    "REQUEST_CSV_HEADER",
    "load_requests",
    "load_requests_csv",
    "load_requests_json",
    "requests_to_csv_string",
    "requests_to_json_dict",
    "save_requests",
    "save_requests_csv",
    "save_requests_json",
]


def _is_blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and value.strip() == "")


def _parse_strict_int(value: Any, field_name: str, row_label: str) -> int:
    if isinstance(value, bool) or isinstance(value, float) or _is_blank(value):
        raise ValueError(f"{row_label}: invalid integer for {field_name!r}: {value!r}")
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        stripped = value.strip()
        try:
            return int(stripped)
        except ValueError as exc:
            raise ValueError(
                f"{row_label}: invalid integer for {field_name!r}: {value!r}"
            ) from exc
    raise ValueError(f"{row_label}: invalid integer for {field_name!r}: {value!r}")


def _parse_finite_float(value: Any, field_name: str, row_label: str) -> float:
    if isinstance(value, bool) or _is_blank(value):
        raise ValueError(f"{row_label}: invalid number for {field_name!r}: {value!r}")
    if isinstance(value, (int, float)):
        parsed = float(value)
    elif isinstance(value, str):
        try:
            parsed = float(value.strip())
        except ValueError as exc:
            raise ValueError(
                f"{row_label}: invalid number for {field_name!r}: {value!r}"
            ) from exc
    else:
        raise ValueError(f"{row_label}: invalid number for {field_name!r}: {value!r}")
    if not math.isfinite(parsed):
        raise ValueError(f"{row_label}: non-finite number for {field_name!r}: {value!r}")
    return parsed


def _resolve_call_time(row: Mapping[str, Any], row_label: str) -> float:
    has_ct = not _is_blank(row.get("call_time"))
    has_time = not _is_blank(row.get("time"))
    if not has_ct and not has_time:
        raise ValueError(f"{row_label}: missing 'call_time' or 'time'")
    if has_ct and has_time:
        ct_val = _parse_finite_float(row["call_time"], "call_time", row_label)
        t_val = _parse_finite_float(row["time"], "time", row_label)
        if abs(ct_val - t_val) > 1e-9:
            raise ValueError(
                f"{row_label}: conflicting 'call_time' ({ct_val}) and 'time' ({t_val})"
            )
        return ct_val
    key = "call_time" if has_ct else "time"
    return _parse_finite_float(row[key], key, row_label)


def _parse_raw_records(
    records: Sequence[Mapping[str, Any]],
    *,
    config: SimulationConfig | None,
    default_avg_weight_kg: float,
) -> list[CallRequest]:
    avg_weight = (
        config.traffic.avg_passenger_weight_kg
        if config is not None
        else default_avg_weight_kg
    )
    if (
        isinstance(avg_weight, bool)
        or not isinstance(avg_weight, (int, float))
        or not math.isfinite(avg_weight)
        or avg_weight <= 0.0
    ):
        raise ValueError(f"default_avg_weight_kg must be finite and > 0, got {avg_weight!r}")

    explicit_ids: list[int | None] = []
    seen_explicit: set[int] = set()
    for idx, row in enumerate(records, start=1):
        row_label = f"row {idx}"
        unknown_fields = set(row.keys()) - _ALLOWED_REQUEST_FIELDS
        if unknown_fields:
            raise ValueError(
                f"{row_label}: unknown request field(s): {sorted(unknown_fields)}"
            )
        raw_id = row.get("id")
        if _is_blank(raw_id):
            explicit_ids.append(None)
            continue
        parsed_id = _parse_strict_int(raw_id, "id", row_label)
        if parsed_id < 1:
            raise ValueError(f"{row_label}: 'id' must be >= 1, got {parsed_id}")
        if parsed_id in seen_explicit:
            raise ValueError(f"{row_label}: duplicate request id {parsed_id}")
        seen_explicit.add(parsed_id)
        explicit_ids.append(parsed_id)

    next_auto_id = max(seen_explicit, default=0) + 1
    building = Building(config) if config is not None else None
    parsed_requests: list[CallRequest] = []

    for idx, (row, explicit_id) in enumerate(zip(records, explicit_ids, strict=True), start=1):
        row_label = f"row {idx}"
        if explicit_id is None:
            req_id = next_auto_id
            next_auto_id += 1
        else:
            req_id = explicit_id

        call_time = _resolve_call_time(row, row_label)
        if "src" not in row or "target" not in row:
            raise ValueError(f"{row_label}: missing required 'src' or 'target' column")
        src = _parse_strict_int(row["src"], "src", row_label)
        target = _parse_strict_int(row["target"], "target", row_label)

        pax = (
            1
            if _is_blank(row.get("passenger_count"))
            else _parse_strict_int(row["passenger_count"], "passenger_count", row_label)
        )
        weight_kg = (
            round(pax * float(avg_weight), 2)
            if _is_blank(row.get("weight_kg"))
            else _parse_finite_float(row["weight_kg"], "weight_kg", row_label)
        )

        req = CallRequest(
            id=req_id,
            call_time=call_time,
            src=src,
            target=target,
            passenger_count=pax,
            weight_kg=weight_kg,
        )
        if building is not None:
            building.validate_request(req)
        parsed_requests.append(req)

    parsed_requests.sort(key=lambda req: (req.call_time, req.id))
    return parsed_requests


def _validate_unique_request_ids(requests: Sequence[CallRequest]) -> None:
    seen_ids: set[int] = set()
    for req in requests:
        if req.id in seen_ids:
            raise ValueError(f"Cannot serialize duplicate request id {req.id}")
        seen_ids.add(req.id)


def requests_to_csv_string(requests: Sequence[CallRequest]) -> str:
    """Serialize CallRequest objects into canonical 6-column LF CSV text."""
    _validate_unique_request_ids(requests)
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(REQUEST_CSV_HEADER)
    for req in requests:
        writer.writerow(
            [
                req.id,
                f"{req.call_time:.4f}",
                req.src,
                req.target,
                req.passenger_count,
                f"{req.weight_kg:.2f}",
            ]
        )
    return buffer.getvalue()


def save_requests_csv(requests: Sequence[CallRequest], path: str | Path) -> None:
    """Write requests to a UTF-8 LF CSV file using the canonical 6-column schema."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(requests_to_csv_string(requests), encoding="utf-8", newline="\n")


def load_requests_csv(
    path: str | Path,
    *,
    config: SimulationConfig | None = None,
    default_avg_weight_kg: float = 75.0,
) -> list[CallRequest]:
    """Load canonical 6-column or Ex3 3-column (time, src, target) CSV requests."""
    source = Path(path)
    with source.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        if not reader.fieldnames:
            raise ValueError(f"CSV file {source} has no header row")

        cleaned_headers: list[str] = []
        for col in reader.fieldnames:
            stripped = col.strip()
            if not stripped:
                raise ValueError(f"CSV file {source} contains an empty column header")
            if stripped in cleaned_headers:
                raise ValueError(f"CSV file {source} contains duplicate column {stripped!r}")
            cleaned_headers.append(stripped)
        reader.fieldnames = cleaned_headers

        header_set = set(cleaned_headers)
        unknown_headers = header_set - _ALLOWED_REQUEST_FIELDS
        if unknown_headers:
            raise ValueError(
                f"CSV file {source} contains unknown column(s): {sorted(unknown_headers)}"
            )
        if "src" not in header_set or "target" not in header_set:
            raise ValueError(f"CSV file {source} must contain 'src' and 'target' columns")
        if "call_time" not in header_set and "time" not in header_set:
            raise ValueError(
                f"CSV file {source} must contain either 'call_time' or 'time' column"
            )

        records: list[dict[str, Any]] = []
        for line_num, raw_row in enumerate(reader, start=2):
            if None in raw_row:
                raise ValueError(
                    f"CSV file {source} line {line_num}: unexpected extra columns {raw_row[None]!r}"
                )
            if all(_is_blank(val) for val in raw_row.values()):
                continue
            records.append(dict(raw_row))

    return _parse_raw_records(
        records,
        config=config,
        default_avg_weight_kg=default_avg_weight_kg,
    )


def requests_to_json_dict(
    requests: Sequence[CallRequest],
    *,
    config: SimulationConfig | None = None,
) -> dict[str, Any]:
    """Serialize CallRequest objects into a metadata-annotated JSON envelope."""
    _validate_unique_request_ids(requests)
    return {
        "schema_version": "1.0",
        "config_hash": config.config_hash() if config is not None else None,
        "request_count": len(requests),
        "requests": [
            {
                "id": req.id,
                "call_time": req.call_time,
                "src": req.src,
                "target": req.target,
                "passenger_count": req.passenger_count,
                "weight_kg": req.weight_kg,
            }
            for req in requests
        ],
    }


def save_requests_json(
    requests: Sequence[CallRequest],
    path: str | Path,
    *,
    config: SimulationConfig | None = None,
) -> None:
    """Write requests to a UTF-8 LF JSON file wrapped in the canonical envelope."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = requests_to_json_dict(requests, config=config)
    rendered = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    target.write_text(rendered, encoding="utf-8", newline="\n")


def load_requests_json(
    path: str | Path,
    *,
    config: SimulationConfig | None = None,
    default_avg_weight_kg: float = 75.0,
) -> list[CallRequest]:
    """Load requests from either an envelope JSON object or a bare JSON array."""
    source = Path(path)
    payload = json.loads(source.read_text(encoding="utf-8-sig"))
    if isinstance(payload, list):
        raw_items = payload
    elif isinstance(payload, dict) and isinstance(payload.get("requests"), list):
        raw_items = payload["requests"]
        if "schema_version" in payload and payload["schema_version"] != "1.0":
            raise ValueError(
                f"JSON file {source} unsupported schema_version {payload['schema_version']!r}"
            )
        if "request_count" in payload:
            rc = payload["request_count"]
            if isinstance(rc, bool) or not isinstance(rc, int) or rc != len(raw_items):
                raise ValueError(
                    f"JSON file {source} request_count ({rc!r}) does not match "
                    f"requests length ({len(raw_items)})"
                )
    else:
        raise ValueError(
            f"JSON file {source} must be a list of requests or an object with a 'requests' list"
        )

    records: list[Mapping[str, Any]] = []
    for idx, item in enumerate(raw_items, start=1):
        if not isinstance(item, Mapping):
            raise ValueError(f"JSON item {idx} in {source} must be an object, got {type(item)}")
        records.append(item)

    return _parse_raw_records(
        records,
        config=config,
        default_avg_weight_kg=default_avg_weight_kg,
    )


def save_requests(
    requests: Sequence[CallRequest],
    path: str | Path,
    *,
    config: SimulationConfig | None = None,
) -> None:
    """Save requests as CSV or JSON selected by file extension."""
    suffix = Path(path).suffix.lower()
    if suffix == ".csv":
        save_requests_csv(requests, path)
        return
    if suffix == ".json":
        save_requests_json(requests, path, config=config)
        return
    raise ValueError(f"Unsupported request file extension {suffix!r}; expected '.csv' or '.json'")


def load_requests(
    path: str | Path,
    *,
    config: SimulationConfig | None = None,
    default_avg_weight_kg: float = 75.0,
) -> list[CallRequest]:
    """Load requests from a CSV or JSON file selected by file extension."""
    suffix = Path(path).suffix.lower()
    if suffix == ".csv":
        return load_requests_csv(
            path,
            config=config,
            default_avg_weight_kg=default_avg_weight_kg,
        )
    if suffix == ".json":
        return load_requests_json(
            path,
            config=config,
            default_avg_weight_kg=default_avg_weight_kg,
        )
    raise ValueError(f"Unsupported request file extension {suffix!r}; expected '.csv' or '.json'")
