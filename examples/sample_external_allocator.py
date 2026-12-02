"""Template external Destination Dispatch allocator plugin for Ex3.

Compatible with both CLI (`--allocator examples/sample_external_allocator.py`)
and Web UI `.py` uploads via ``AlgorithmLoader``.

Alternative minimal function interface (when no ``Allocator`` subclass is
defined in the file):

    def allocate(request, building):
        # Return an elevator index (0 .. len(building.elevators) - 1)
        return request.id % len(building.elevators)
"""

from __future__ import annotations

from elevator_sim.allocators import AlgorithmExecutionError, Allocator
from elevator_sim.core.models import (
    BuildingSnapshot,
    CallRequestSnapshot,
    ElevatorSnapshot,
)


class LeastLoadedDestinationAllocator(Allocator):
    """Balanced Destination Dispatch plugin combining load, queue length, and stop reuse."""

    name: str = "LeastLoadedDestinationAllocator"
    version: str = "1.0"

    def allocate(
        self,
        request: CallRequestSnapshot,
        building: BuildingSnapshot,
    ) -> int:
        if not building.elevators:
            raise AlgorithmExecutionError(
                f"Allocator {self.name!r} received building with zero elevators"
            )
        req_y = request.src * building.floor_height_m

        def _score(elev: ElevatorSnapshot) -> tuple[float, int]:
            waiting_pax = sum(r.passenger_count for r in elev.assigned_waiting_requests)
            waiting_kg = sum(r.weight_kg for r in elev.assigned_waiting_requests)
            active_pax = elev.passenger_count + waiting_pax
            active_kg = elev.current_weight_kg + waiting_kg

            overflow_penalty = (
                200.0
                if (
                    active_pax + request.passenger_count > elev.capacity_passengers
                    or active_kg + request.weight_kg > elev.capacity_kg + 1e-9
                )
                else 0.0
            )
            shared_stops = int(request.src in elev.stop_queue) + int(
                request.target in elev.stop_queue
            )
            dist_floors = abs(elev.position_m - req_y) / building.floor_height_m
            cost = (
                dist_floors
                + 2.5 * len(elev.stop_queue)
                + 0.75 * active_pax
                + overflow_penalty
                - 2.0 * shared_stops
            )
            return (cost, elev.id)

        return min(building.elevators, key=_score).id
