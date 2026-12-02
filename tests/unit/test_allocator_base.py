import pytest

from elevator_sim.allocators.base import (
    AlgorithmExecutionError,
    AlgorithmLoadError,
    AlgorithmTimeoutError,
    AllocationDecision,
    Allocator,
    AllocatorError,
    AllocatorProtocol,
    InvalidStopQueueOverrideWarning,
    normalize_allocation_decision,
    validate_stop_queue_override,
)
from elevator_sim.core.config import SimulationConfig
from elevator_sim.core.models import (
    BuildingSnapshot,
    CallRequestSnapshot,
    CallState,
    Direction,
    ElevatorSnapshot,
    ElevatorState,
)


def _dummy_snapshots() -> tuple[CallRequestSnapshot, BuildingSnapshot]:
    req = CallRequestSnapshot(
        id=1,
        call_time=0.0,
        src=0,
        target=5,
        direction=Direction.UP,
        passenger_count=1,
        weight_kg=75.0,
        assigned_elevator_id=None,
        state=CallState.PENDING,
    )
    elev = ElevatorSnapshot(
        id=0,
        position_m=0.0,
        current_floor=0,
        velocity_mps=0.0,
        direction=Direction.IDLE,
        state=ElevatorState.IDLE,
        door_open_ratio=0.0,
        door_timer_s=0.0,
        stop_queue=(),
        onboard_requests=(),
        assigned_waiting_requests=(),
        passenger_count=0,
        current_weight_kg=0.0,
        capacity_passengers=10,
        capacity_kg=800.0,
    )
    bldg = BuildingSnapshot(
        current_time_s=0.0,
        min_floor=0,
        max_floor=10,
        lobby_floor=0,
        floor_height_m=3.5,
        elevators=(elev,),
        active_waiting_count=0,
        config_summary={},
    )
    return req, bldg


def test_allocator_abc_cannot_be_instantiated_without_allocate() -> None:
    with pytest.raises(TypeError):
        Allocator()  # type: ignore[abstract]

    class _ConcreteStub(Allocator):
        name = "StubAlloc"
        version = "2.1"

        def allocate(
            self,
            request: CallRequestSnapshot,
            building: BuildingSnapshot,
        ) -> int:
            return 0

    stub = _ConcreteStub()
    assert isinstance(stub, AllocatorProtocol)
    assert stub.name == "StubAlloc"
    assert stub.version == "2.1"

    cfg = SimulationConfig()
    req, bldg = _dummy_snapshots()
    stub.on_simulation_start(cfg)
    assert stub.allocate(req, bldg) == 0
    stub.on_tick(bldg)

    assert InvalidStopQueueOverrideWarning is not None
    assert callable(validate_stop_queue_override)


def test_normalize_allocation_decision_accepts_valid_and_rejects_bad_outputs() -> None:
    d_int = normalize_allocation_decision(0, elevator_count=4, allocator_name="Test")
    assert d_int == AllocationDecision(elevator_id=0)

    d_obj = AllocationDecision(elevator_id=3, stop_queue_override=[2, 5])
    assert normalize_allocation_decision(d_obj, elevator_count=4) is d_obj

    for bad_val in (True, False, 1.0, None, "0", [], -1, 4):
        with pytest.raises(AlgorithmExecutionError):
            normalize_allocation_decision(
                bad_val,  # type: ignore[arg-type]
                elevator_count=4,
                allocator_name="BadAlloc",
            )

    with pytest.raises(AlgorithmExecutionError):
        normalize_allocation_decision(0, elevator_count=0, allocator_name="EmptyFleet")


def test_allocator_exception_hierarchy() -> None:
    assert issubclass(AlgorithmLoadError, AllocatorError)
    assert issubclass(AlgorithmExecutionError, AllocatorError)
    assert issubclass(AlgorithmTimeoutError, AlgorithmExecutionError)
    assert issubclass(AlgorithmTimeoutError, AllocatorError)
