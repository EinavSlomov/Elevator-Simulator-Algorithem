"""Python port of the ESP32 firmware scoring logic, for running HIL flows without a board.

``choose_elevator`` mirrors ``firmware/esp32_allocator/src/allocator_logic.cpp`` line by line and
consumes the same compact JSON payload that the device receives over WiFi / BLE.
"""

from __future__ import annotations

import math
from typing import Any

EMULATED_ALGO = "esp32_optimal_dd"

_ALPHA = 0.65
_GROUPING_BONUS_S = 2.5
_OVERLOAD_PENALTY_S = 160.0
_STARVATION_GRACE_S = 18.0
_STARVATION_THRESHOLD_S = 25.0
_MAX_AGE_MULTIPLIER = 2.0
_SOFT_LOAD_THRESHOLD = 0.85
_LOAD_BALANCE_WEIGHT_S = 15.0
_DISTANCE_WEIGHT_S_PER_M = 0.02
_PAX_WEIGHT_SCALE = 0.25
_SECTOR_BONUS_S = 1.5
_DOORS_CLOSING_GUARD_S = 4.5
_MAX_SPEED_MPS = 2.5
_ACCEL_MPS2 = 1.0
_DOOR_CYCLE_S = 5.3


def _travel_time_s(floors: float, floor_h: float) -> float:
    dist_m = abs(floors) * floor_h
    if dist_m <= 1e-4:
        return 0.0
    if dist_m >= _MAX_SPEED_MPS**2 / _ACCEL_MPS2:
        return dist_m / _MAX_SPEED_MPS + _MAX_SPEED_MPS / _ACCEL_MPS2
    return 2.0 * math.sqrt(dist_m / _ACCEL_MPS2)


def _in_first_sweep_leg(elev: dict[str, Any], floor: int, floor_h: float) -> bool:
    if elev["dir"] == 0:
        return True
    braking_m = elev["vel"] ** 2 / (2.0 * _ACCEL_MPS2)
    ahead_m = (floor - elev["fl"]) * elev["dir"] * floor_h
    return ahead_m >= braking_m - 0.02


def _floor_sector(floor: int, bldg: dict[str, Any]) -> int:
    count = len(bldg["elevs"])
    low = bldg["min_f"] + 1
    high = max(low, bldg["max_f"])
    if floor < low:
        return 0
    return min(count - 1, (floor - low) * count // (high - low + 1))


def _score(req: dict[str, Any], elev: dict[str, Any], bldg: dict[str, Any]) -> float:
    floor_h = bldg["fh"]
    src, target, pax = req["src"], req["tgt"], req["pax"]
    pos, direction, stops = elev["fl"], elev["dir"], elev["stops"]
    req_dir = 1 if target > src else -1

    avg_stops = sum(len(e["stops"]) for e in bldg["elevs"]) / len(bldg["elevs"])
    load_util = min(1.0, max(0.0, (avg_stops - 1.5) / 3.5))
    alpha = max(0.35, _ALPHA - 0.15 * load_util)
    grouping = _GROUPING_BONUS_S + load_util
    grace_s = _STARVATION_GRACE_S + 2.0 * min(5.0, avg_stops)

    # 1. New caller: estimated wait + ride
    same_leg = direction == req_dir
    can_stop_ahead = same_leg and _in_first_sweep_leg(elev, src, floor_h)
    added_dist_m = 0.0
    if direction == 0 and not stops:
        wait_s = _travel_time_s(src - pos, floor_h)
        added_dist_m = (abs(src - pos) + abs(target - src)) * floor_h
    elif can_stop_ahead:
        between = sum(1 for s in stops if min(pos, src) < s < max(pos, src))
        wait_s = _travel_time_s(src - pos, floor_h) + between * _DOOR_CYCLE_S
    else:
        extreme = max([pos, *stops]) if direction >= 0 else min([pos, *stops])
        wait_s = (
            _travel_time_s(extreme - pos, floor_h)
            + _travel_time_s(src - extreme, floor_h)
            + len(stops) * 0.65 * _DOOR_CYCLE_S
        )
        added_dist_m = abs(src - extreme) * floor_h
    ride_s = _travel_time_s(target - src, floor_h)
    new_cost = (wait_s + ride_s) * (1.0 + _PAX_WEIGHT_SCALE * max(0, pax - 1))

    # 2. Age-escalated delay inflicted on existing riders
    new_stops = (src not in stops) + (target not in stops)
    age_ratio = max(0.0, elev["max_w"] - grace_s) / _STARVATION_THRESHOLD_S
    age_mult = min(_MAX_AGE_MULTIPLIER, 1.0 + age_ratio**2)
    existing_cost = 0.0
    if stops or elev["pax"] > 0:
        riders = max(elev["pax"], 1 if stops else 0)
        rider_weight = 1.0 + _PAX_WEIGHT_SCALE * max(0, riders - 1)
        existing_cost = alpha * age_mult * rider_weight * new_stops * _DOOR_CYCLE_S

    # 3. Soft capacity curve + hard overload penalty
    load_pax, load_kg = elev["pax"] + pax, elev["wt"] + req["wt"]
    peak = max(load_pax / max(1, elev["cap"]), load_kg / max(1.0, elev["cap_w"]))
    load_cost = _LOAD_BALANCE_WEIGHT_S * max(0.0, peak - _SOFT_LOAD_THRESHOLD) ** 2
    if load_pax > elev["cap"] or load_kg > elev["cap_w"] + 1e-3:
        load_cost += _OVERLOAD_PENALTY_S

    # 4. Grouping, sector affinity and closing-door guard
    credit = 0.0
    if src in stops:
        credit += grouping * (1.0 if can_stop_ahead else 0.35)
    if target in stops:
        on_leg = same_leg and _in_first_sweep_leg(elev, target, floor_h)
        credit += grouping * (1.0 if on_leg else 0.35)
    idle = not stops and elev["pax"] == 0
    if src == bldg["min_f"] and req_dir > 0 and idle and elev["id"] == _floor_sector(target, bldg):
        credit += _SECTOR_BONUS_S
    at_src = math.floor(pos + 0.5) == src
    closing = elev["st"] == "DOORS_CLOSING" and elev["pax"] > 0 and at_src
    guard = _DOORS_CLOSING_GUARD_S if closing else 0.0

    return (
        new_cost
        + existing_cost
        + load_cost
        + _DISTANCE_WEIGHT_S_PER_M * added_dist_m
        + guard
        - credit
    )


def choose_elevator(payload: dict[str, Any]) -> int:
    """Return the elevator ID the firmware would select for a compact wire payload."""
    bldg = payload["bldg"]
    if not bldg["elevs"]:
        return 0
    return min(bldg["elevs"], key=lambda e: (_score(payload["req"], e, bldg), e["id"]))["id"]
