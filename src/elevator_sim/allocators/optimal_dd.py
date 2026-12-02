"""Optimal Destination Dispatch allocator with aging, sectoring, and idle parking."""

from __future__ import annotations

from collections import deque
from collections.abc import Sequence

from elevator_sim.allocators.base import (
    OPEN_DOOR_STATES,
    AlgorithmExecutionError,
)
from elevator_sim.allocators.smart_dd import (
    SmartDestinationDispatchAllocator,
    _compress_consecutive,
    _insert_call_into_snapshot_queue,
    _is_reachable_in_sweep,
    _resolve_sweep_direction,
    _split_existing_queue,
)
from elevator_sim.core import (
    AllocationDecision,
    BuildingSnapshot,
    CallRequestSnapshot,
    Direction,
    ElevatorSnapshot,
    ElevatorState,
    SimulationConfig,
)

__all__ = ["OptimalDDAllocator"]


def _queue_travel_distance_m(
    start_pos_m: float,
    queue: Sequence[int],
    floor_h: float,
) -> float:
    """Compute total vertical travel distance in meters for a stop queue."""
    total_m = 0.0
    cur_m = start_pos_m
    for floor in queue:
        next_m = floor * floor_h
        total_m += abs(next_m - cur_m)
        cur_m = next_m
    return total_m


class OptimalDDAllocator(SmartDestinationDispatchAllocator):
    """Enhanced Destination Dispatch allocator with anti-starvation, sectoring, and parking."""

    name: str = "OptimalDDAllocator"
    version: str = "2.0"

    def __init__(
        self,
        *,
        alpha: float = 0.65,
        grouping_bonus_s: float = 2.5,
        overload_penalty_s: float = 160.0,
        starvation_threshold_s: float = 25.0,
        starvation_grace_s: float = 18.0,
        max_age_multiplier: float = 2.0,
        load_balance_weight_s: float = 15.0,
        soft_load_threshold: float = 0.85,
        distance_weight_s_per_m: float = 0.02,
        pax_weight_scale: float = 0.25,
        sector_bonus_s: float = 1.5,
        sector_mismatch_penalty_s: float = 0.0,
        doors_closing_guard_s: float = 4.5,
        idle_park_delay_s: float = 20.0,
        park_cooldown_s: float = 25.0,
        park_in_balanced: bool = False,
        enable_turnaround_override: bool = False,
        regime_window_s: float = 60.0,
    ) -> None:
        super().__init__(
            alpha=alpha,
            grouping_bonus_s=grouping_bonus_s,
            overload_penalty_s=overload_penalty_s,
        )
        self.starvation_threshold_s = max(1.0, starvation_threshold_s)
        self.starvation_grace_s = max(0.0, starvation_grace_s)
        self.max_age_multiplier = max(1.0, max_age_multiplier)
        self.load_balance_weight_s = max(0.0, load_balance_weight_s)
        self.soft_load_threshold = min(0.99, max(0.0, soft_load_threshold))
        self.distance_weight_s_per_m = max(0.0, distance_weight_s_per_m)
        self.pax_weight_scale = max(0.0, pax_weight_scale)
        self.sector_bonus_s = max(0.0, sector_bonus_s)
        self.sector_mismatch_penalty_s = max(0.0, sector_mismatch_penalty_s)
        self.doors_closing_guard_s = max(0.0, doors_closing_guard_s)
        self.idle_park_delay_s = max(0.0, idle_park_delay_s)
        self.park_cooldown_s = max(0.0, park_cooldown_s)
        self.park_in_balanced = park_in_balanced
        self.enable_turnaround_override = enable_turnaround_override
        self.regime_window_s = max(5.0, regime_window_s)

        self._recent_calls: deque[tuple[float, int, int]] = deque(maxlen=64)
        self._idle_since_s: dict[int, float] = {}
        self._last_park_cmd_s: dict[int, float] = {}
        self._regime: str = "balanced"

    def on_simulation_start(self, config: SimulationConfig) -> None:
        super().on_simulation_start(config)
        self._recent_calls.clear()
        self._idle_since_s.clear()
        self._last_park_cmd_s.clear()
        self._regime = "balanced"

    def _update_regime(self, current_time_s: float, lobby_floor: int) -> None:
        cutoff = current_time_s - self.regime_window_s
        while self._recent_calls and self._recent_calls[0][0] < cutoff:
            self._recent_calls.popleft()

        n_calls = len(self._recent_calls)
        if n_calls < 5:
            self._regime = "balanced"
            return

        up_from_lobby = sum(
            1 for _, src, tgt in self._recent_calls if src == lobby_floor and tgt > src
        )
        down_to_lobby = sum(
            1 for _, src, tgt in self._recent_calls if tgt == lobby_floor and src > tgt
        )
        if up_from_lobby / n_calls >= 0.55:
            self._regime = "up_peak"
        elif down_to_lobby / n_calls >= 0.55:
            self._regime = "down_peak"
        else:
            self._regime = "balanced"

    def _floor_sector(self, floor: int, building: BuildingSnapshot) -> int:
        n_elevs = max(1, len(building.elevators))
        low = building.lobby_floor + 1
        high = max(low, building.max_floor)
        if floor < low:
            return 0
        span = max(1, high - low + 1)
        sector = ((floor - low) * n_elevs) // span
        return min(n_elevs - 1, max(0, sector))

    def _sector_adjustment(
        self,
        elev: ElevatorSnapshot,
        request: CallRequestSnapshot,
        building: BuildingSnapshot,
    ) -> float:
        if self._regime != "up_peak" or request.src != building.lobby_floor:
            return 0.0
        if request.direction is not Direction.UP:
            return 0.0

        req_sector = self._floor_sector(request.target, building)
        active_targets = [
            r.target
            for r in (*elev.onboard_requests, *elev.assigned_waiting_requests)
            if r.target > building.lobby_floor
        ]
        if not active_targets:
            return -self.sector_bonus_s if elev.id == req_sector else 0.0

        elev_sectors = {self._floor_sector(tgt, building) for tgt in active_targets}
        if req_sector in elev_sectors:
            return -self.sector_bonus_s
        return self.sector_mismatch_penalty_s

    def _leg_aware_grouping_credit(
        self,
        elev: ElevatorSnapshot,
        request: CallRequestSnapshot,
        floor_h: float,
        grouping_bonus: float,
    ) -> float:
        if not elev.stop_queue:
            return 0.0

        sweep_dir = _resolve_sweep_direction(elev, floor_h, request)
        leg1, leg2, leg3 = _split_existing_queue(
            elev.stop_queue,
            sweep_dir,
            elev,
            floor_h,
            self._elevators_cfg.acceleration_mps2,
        )
        leg1_set = set(leg1)
        leg2_set = set(leg2)
        leg3_set = set(leg3)
        all_stops = leg1_set | leg2_set | leg3_set

        at_door = elev.state in OPEN_DOOR_STATES and elev.current_floor == request.src
        credit = 0.0

        if request.direction == sweep_dir:
            if request.src in leg1_set or at_door:
                credit += grouping_bonus
            elif request.src in all_stops:
                credit += 0.35 * grouping_bonus

            target_leg = leg1_set if (request.src in leg1_set or at_door) else leg3_set
            if request.target in target_leg:
                credit += grouping_bonus
            elif request.target in all_stops:
                credit += 0.35 * grouping_bonus
        else:
            if request.src in leg2_set:
                credit += grouping_bonus
            elif request.src in all_stops:
                credit += 0.35 * grouping_bonus

            if request.target in leg2_set:
                credit += grouping_bonus
            elif request.target in all_stops:
                credit += 0.35 * grouping_bonus

        return credit

    def _pax_weight(self, pax: int) -> float:
        return 1.0 + self.pax_weight_scale * float(max(0, pax - 1))

    @staticmethod
    def _has_directional_pair(queue: Sequence[int], req: CallRequestSnapshot) -> bool:
        for i in range(len(queue) - 1):
            if queue[i] != req.src:
                continue
            step_dir = Direction.UP if queue[i + 1] > queue[i] else Direction.DOWN
            if step_dir != req.direction:
                continue
            if req.target in queue[i + 1 :]:
                return True
        return False

    def _build_early_turnaround_queue(
        self,
        elev: ElevatorSnapshot,
        request: CallRequestSnapshot,
        building: BuildingSnapshot,
    ) -> list[int] | None:
        if (
            not self.enable_turnaround_override
            or elev.onboard_requests
            or elev.state in OPEN_DOOR_STATES
            or len(elev.assigned_waiting_requests) != 1
            or len(elev.stop_queue) > 2
        ):
            return None

        existing_req = elev.assigned_waiting_requests[0]
        if (building.current_time_s - existing_req.call_time) > self.starvation_grace_s:
            return None

        floor_h = building.floor_height_m
        a_max = self._elevators_cfg.acceleration_mps2
        sweep_dir = _resolve_sweep_direction(elev, floor_h, request)
        if request.direction == sweep_dir:
            return None

        if abs(elev.velocity_mps) > 1e-6 and not _is_reachable_in_sweep(
            request.src, elev, floor_h, sweep_dir, a_max
        ):
            return None

        alt_queue = _compress_consecutive(
            [request.src, request.target, existing_req.src, existing_req.target]
        )
        if len(alt_queue) > 4:
            return None
        if not (
            self._has_directional_pair(alt_queue, request)
            and self._has_directional_pair(alt_queue, existing_req)
        ):
            return None
        return alt_queue

    def _score_candidate_queue(
        self,
        elev: ElevatorSnapshot,
        request: CallRequestSnapshot,
        building: BuildingSnapshot,
        candidate_queue: Sequence[int],
        old_dropoffs: dict[int, float],
        old_overflows: int,
    ) -> float:
        floor_h = building.floor_height_m
        new_dropoffs, new_overflows = self._simulate_queue_dropoffs(
            elev, candidate_queue, building, extra_req=request
        )

        # Utilization-adaptive alpha, grouping bonus, and starvation grace
        n_elevs = max(1, len(building.elevators))
        avg_stops = sum(len(e.stop_queue) for e in building.elevators) / n_elevs
        load_util = min(1.0, max(0.0, (avg_stops - 1.5) / 3.5))
        alpha_base = max(0.35, self.alpha - 0.15 * load_util)
        grouping_eff = self.grouping_bonus_s + 1.0 * load_util
        grace_eff = self.starvation_grace_s + 2.0 * min(5.0, avg_stops)

        # 1. Damped passenger-weighted new call total time
        delta_new = max(0.0, new_dropoffs[request.id] - request.call_time) * self._pax_weight(
            request.passenger_count
        )

        # 2. Damped passenger-weighted & age-escalated existing delay (anti-starvation)
        waiting_ids = {r.id for r in elev.assigned_waiting_requests}
        req_by_id = {
            r.id: r
            for r in (*elev.onboard_requests, *elev.assigned_waiting_requests)
        }
        delta_existing = 0.0
        for req_id, old_t in old_dropoffs.items():
            added_delay = max(0.0, new_dropoffs[req_id] - old_t)
            if added_delay <= 0.0:
                continue
            existing_req = req_by_id.get(req_id)
            pax_w = self._pax_weight(existing_req.passenger_count) if existing_req else 1.0
            if existing_req is not None and req_id in waiting_ids:
                wait_age = max(0.0, building.current_time_s - existing_req.call_time)
                excess_age = max(0.0, wait_age - grace_eff)
                age_mult = min(
                    self.max_age_multiplier,
                    1.0 + (excess_age / self.starvation_threshold_s) ** 2,
                )
                alpha_eff = alpha_base * age_mult
            else:
                alpha_eff = alpha_base
            delta_existing += alpha_eff * pax_w * added_delay

        # 3. Soft quadratic capacity balancing + hard overload penalty
        waiting_pax = sum(r.passenger_count for r in elev.assigned_waiting_requests)
        waiting_kg = sum(r.weight_kg for r in elev.assigned_waiting_requests)
        cap_pax = max(1, elev.capacity_passengers)
        cap_kg = max(1.0, elev.capacity_kg)
        peak_ratio = max(
            (elev.passenger_count + waiting_pax + request.passenger_count) / cap_pax,
            (elev.current_weight_kg + waiting_kg + request.weight_kg) / cap_kg,
        )
        soft_excess = max(0.0, peak_ratio - self.soft_load_threshold)
        soft_load_cost = self.load_balance_weight_s * (soft_excess**2)
        added_overflows = max(0, new_overflows - old_overflows)
        overflow_cost = self.overload_penalty_s * added_overflows

        # 4. Regime-adaptive grouping + Up-Peak sectoring + DOORS_CLOSING guard
        grouping_credit = self._leg_aware_grouping_credit(
            elev, request, floor_h, grouping_eff
        )
        sector_adj = self._sector_adjustment(elev, request, building)
        closing_guard = (
            self.doors_closing_guard_s
            if (
                elev.state is ElevatorState.DOORS_CLOSING
                and request.src == elev.current_floor
                and (elev.onboard_requests or elev.door_reopen_count_this_stop >= 1)
            )
            else 0.0
        )

        # 5. Added distance tie-breaker
        old_dist_m = _queue_travel_distance_m(elev.position_m, elev.stop_queue, floor_h)
        new_dist_m = _queue_travel_distance_m(elev.position_m, candidate_queue, floor_h)
        dist_w = 0.0 if self._regime == "balanced" else self.distance_weight_s_per_m
        added_dist_cost = dist_w * max(0.0, new_dist_m - old_dist_m)

        return (
            delta_new
            + delta_existing
            + soft_load_cost
            + overflow_cost
            + added_dist_cost
            + sector_adj
            + closing_guard
            - grouping_credit
        )

    def _evaluate_elevator(
        self,
        elev: ElevatorSnapshot,
        request: CallRequestSnapshot,
        building: BuildingSnapshot,
    ) -> tuple[float, tuple[int, ...] | None]:
        floor_h = building.floor_height_m
        a_max = self._elevators_cfg.acceleration_mps2

        old_dropoffs, old_overflows = self._simulate_queue_dropoffs(
            elev, elev.stop_queue, building
        )
        default_queue = _insert_call_into_snapshot_queue(elev, request, floor_h, a_max)
        best_score = self._score_candidate_queue(
            elev, request, building, default_queue, old_dropoffs, old_overflows
        )
        best_override: tuple[int, ...] | None = None

        alt_queue = self._build_early_turnaround_queue(elev, request, building)
        if alt_queue is not None and alt_queue != default_queue:
            alt_score = self._score_candidate_queue(
                elev, request, building, alt_queue, old_dropoffs, old_overflows
            )
            if alt_score < best_score - 1.0:
                best_score = alt_score
                best_override = tuple(alt_queue)

        return best_score, best_override

    def _score_elevator(
        self,
        elev: ElevatorSnapshot,
        request: CallRequestSnapshot,
        building: BuildingSnapshot,
    ) -> float:
        score, _ = self._evaluate_elevator(elev, request, building)
        return score

    def on_tick(self, building: BuildingSnapshot) -> None:
        now = building.current_time_s
        self._update_regime(now, building.lobby_floor)
        for elev in building.elevators:
            is_truly_idle = (
                elev.state is ElevatorState.IDLE
                and not elev.stop_queue
                and not elev.onboard_requests
                and not elev.assigned_waiting_requests
            )
            if is_truly_idle:
                self._idle_since_s.setdefault(elev.id, now)
            else:
                self._idle_since_s.pop(elev.id, None)

    def get_idle_parking_targets(
        self,
        building: BuildingSnapshot,
    ) -> dict[int, int] | None:
        n_elevs = len(building.elevators)
        if n_elevs <= 1:
            return None

        now = building.current_time_s
        lobby = building.lobby_floor
        min_f = building.min_floor
        max_f = building.max_floor
        targets: dict[int, int] = {}

        if self._regime == "balanced" and not self.park_in_balanced:
            return None

        if self._regime == "up_peak":
            desired = [lobby for _ in range(n_elevs)]
        elif self._regime == "down_peak":
            upper_lo = max(lobby + 1, min_f + int(0.45 * (max_f - min_f)))
            span = max(1, max_f - upper_lo)
            desired = [
                min(max_f, max(min_f, round(upper_lo + ((i + 0.5) * span) / n_elevs)))
                for i in range(n_elevs)
            ]
        else:
            span = max(1, max_f - min_f)
            desired = [
                min(max_f, max(min_f, round(min_f + ((i + 0.5) * span) / n_elevs)))
                for i in range(n_elevs)
            ]

        for idx, elev in enumerate(building.elevators):
            idle_start = self._idle_since_s.get(elev.id)
            if idle_start is None:
                continue
            if (now - idle_start) < self.idle_park_delay_s:
                continue
            last_cmd = self._last_park_cmd_s.get(elev.id, -1e9)
            if (now - last_cmd) < self.park_cooldown_s:
                continue

            park_floor = desired[idx]
            if abs(elev.current_floor - park_floor) < 2 and not (
                self._regime == "up_peak" and elev.current_floor != lobby
            ):
                continue

            targets[elev.id] = park_floor
            self._last_park_cmd_s[elev.id] = now

        return targets or None

    def allocate(
        self,
        request: CallRequestSnapshot,
        building: BuildingSnapshot,
    ) -> AllocationDecision:
        if not building.elevators:
            raise AlgorithmExecutionError(
                f"Allocator {self.name!r} received building with zero elevators"
            )
        self._recent_calls.append((request.call_time, request.src, request.target))
        self._update_regime(building.current_time_s, building.lobby_floor)

        best_id = building.elevators[0].id
        best_score = float("inf")
        best_override: tuple[int, ...] | None = None
        for elev in building.elevators:
            score, override = self._evaluate_elevator(elev, request, building)
            if score < best_score or (score == best_score and elev.id < best_id):
                best_score = score
                best_id = elev.id
                best_override = override

        return AllocationDecision(
            elevator_id=best_id,
            stop_queue_override=best_override,
            metadata={"score": round(best_score, 4), "regime": self._regime},
        )
