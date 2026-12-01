"""Validated JSON configuration schema for the smart elevator simulator."""

from __future__ import annotations

import hashlib
import json
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator


class TrafficProfile(StrEnum):
    """Supported passenger traffic demand profiles."""

    MORNING_UP_PEAK = "morning_up_peak"
    EVENING_DOWN_PEAK = "evening_down_peak"
    LUNCH_TWO_WAY = "lunch_two_way"
    INTERFLOOR_RANDOM = "interfloor_random"
    STRESS_WAVE = "stress_wave"


class TrafficDifficulty(StrEnum):
    """Traffic load tiers that scale fleet demand."""

    LIGHT = "light"
    NORMAL = "normal"
    HEAVY = "heavy"
    EXTREME = "extreme"


class StrictConfigModel(BaseModel):
    """Immutable Pydantic base forbidding unknown keys, blank strings, and NaN/inf."""

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        allow_inf_nan=False,
        str_strip_whitespace=True,
    )


class BuildingConfig(StrictConfigModel):
    """Physical building geometry and floor bounds."""

    name: str = Field(default="Ariel Smart Tower", min_length=1)
    min_floor: StrictInt = 0
    max_floor: StrictInt = 14
    floor_height_m: float = Field(default=3.5, gt=0.0)
    lobby_floor: StrictInt = 0

    @model_validator(mode="after")
    def _validate_floor_bounds(self) -> BuildingConfig:
        if self.max_floor <= self.min_floor:
            raise ValueError(
                f"max_floor ({self.max_floor}) must be strictly greater than "
                f"min_floor ({self.min_floor})"
            )
        if not (self.min_floor <= self.lobby_floor <= self.max_floor):
            raise ValueError(
                f"lobby_floor ({self.lobby_floor}) must lie within "
                f"[{self.min_floor}, {self.max_floor}]"
            )
        return self

    @property
    def num_floors(self) -> int:
        """Total number of discrete floors including basement levels."""
        return self.max_floor - self.min_floor + 1

    def floor_to_meters(self, floor: int) -> float:
        """Convert an integer floor index to vertical position in meters."""
        if isinstance(floor, bool) or not isinstance(floor, int):
            raise TypeError(f"floor must be an int, got {type(floor).__name__}")
        if not (self.min_floor <= floor <= self.max_floor):
            raise ValueError(
                f"floor ({floor}) is outside building range [{self.min_floor}, {self.max_floor}]"
            )
        return float(floor * self.floor_height_m)


class ElevatorsConfig(StrictConfigModel):
    """Elevator fleet kinematics and capacity configuration."""

    count: StrictInt = Field(default=4, ge=1)
    capacity_passengers: StrictInt = Field(default=10, ge=1)
    capacity_kg: float = Field(default=800.0, gt=0.0)
    max_speed_mps: float = Field(default=2.5, gt=0.0)
    acceleration_mps2: float = Field(default=1.0, gt=0.0)
    initial_floors: tuple[StrictInt, ...] | None = None


class DoorsConfig(StrictConfigModel):
    """Dynamic passenger-dependent door timing parameters."""

    open_time_s: float = Field(default=1.5, gt=0.0)
    close_time_s: float = Field(default=1.8, gt=0.0)
    min_dwell_s: float = Field(default=2.0, ge=0.0)
    boarding_time_per_person_s: float = Field(default=0.8, ge=0.0)
    alighting_time_per_person_s: float = Field(default=0.6, ge=0.0)
    close_extra_per_person_s: float = Field(default=0.25, ge=0.0)
    max_door_reopens: StrictInt = Field(default=5, ge=0)


class SimulationSettings(StrictConfigModel):
    """Discrete-time engine execution and timeout parameters."""

    dt_s: float = Field(default=0.05, ge=0.01, le=0.2)
    random_seed: StrictInt = 42
    drain_timeout_s: float = Field(default=600.0, gt=0.0)
    allocator_timeout_ms: float = Field(default=50.0, gt=0.0)


class TrafficConfig(StrictConfigModel):
    """Stress-test request generator parameters."""

    profile: TrafficProfile = TrafficProfile.STRESS_WAVE
    difficulty: TrafficDifficulty = TrafficDifficulty.HEAVY
    duration_s: float = Field(default=300.0, gt=0.0)
    avg_passenger_weight_kg: float = Field(default=75.0, gt=0.0)
    weight_std_kg: float = Field(default=12.0, ge=0.0)
    group_arrival_probability: float = Field(default=0.25, ge=0.0, le=1.0)
    max_group_size: StrictInt = Field(default=4, ge=1)
    scale_with_elevators: bool = True


class SimulationConfig(StrictConfigModel):
    """Root validated configuration document for a simulation or benchmark run."""

    schema_version: Literal["1.0"] = "1.0"
    building: BuildingConfig = Field(default_factory=BuildingConfig)
    elevators: ElevatorsConfig = Field(default_factory=ElevatorsConfig)
    doors: DoorsConfig = Field(default_factory=DoorsConfig)
    simulation: SimulationSettings = Field(default_factory=SimulationSettings)
    traffic: TrafficConfig = Field(default_factory=TrafficConfig)

    @model_validator(mode="after")
    def _validate_cross_field_invariants(self) -> SimulationConfig:
        if self.traffic.max_group_size > self.elevators.capacity_passengers:
            raise ValueError(
                f"traffic.max_group_size ({self.traffic.max_group_size}) cannot exceed "
                f"elevators.capacity_passengers ({self.elevators.capacity_passengers})"
            )

        max_expected_group_weight_kg = (
            self.traffic.max_group_size * self.traffic.avg_passenger_weight_kg
        )
        if max_expected_group_weight_kg > self.elevators.capacity_kg:
            raise ValueError(
                f"Nominal max group weight ({max_expected_group_weight_kg:.1f} kg = "
                f"traffic.max_group_size * traffic.avg_passenger_weight_kg) cannot exceed "
                f"elevators.capacity_kg ({self.elevators.capacity_kg:.1f} kg)"
            )

        if self.elevators.initial_floors is not None:
            if len(self.elevators.initial_floors) != self.elevators.count:
                raise ValueError(
                    f"elevators.initial_floors length ({len(self.elevators.initial_floors)}) "
                    f"must match elevators.count ({self.elevators.count})"
                )
            for idx, floor in enumerate(self.elevators.initial_floors):
                if not (self.building.min_floor <= floor <= self.building.max_floor):
                    raise ValueError(
                        f"elevators.initial_floors[{idx}] ({floor}) is outside "
                        f"[{self.building.min_floor}, {self.building.max_floor}]"
                    )
        return self

    def resolved_initial_floors(self) -> tuple[int, ...]:
        """Return explicit initial floors or default every elevator to lobby_floor."""
        if self.elevators.initial_floors is not None:
            return self.elevators.initial_floors
        return (self.building.lobby_floor,) * self.elevators.count

    def config_hash(self) -> str:
        """Compute deterministic SHA-256 hash independent of JSON key order or null floors."""
        payload = self.model_dump(mode="json")
        payload["elevators"]["initial_floors"] = list(self.resolved_initial_floors())
        canonical = json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def summary_dict(self) -> dict[str, Any]:
        """Return compact JSON-serializable summary metadata for snapshots and logs."""
        return {
            "schema_version": self.schema_version,
            "config_hash": self.config_hash(),
            "building": {
                "name": self.building.name,
                "min_floor": self.building.min_floor,
                "max_floor": self.building.max_floor,
                "num_floors": self.building.num_floors,
                "floor_height_m": self.building.floor_height_m,
                "lobby_floor": self.building.lobby_floor,
            },
            "elevators": {
                "count": self.elevators.count,
                "capacity_passengers": self.elevators.capacity_passengers,
                "capacity_kg": self.elevators.capacity_kg,
                "max_speed_mps": self.elevators.max_speed_mps,
                "acceleration_mps2": self.elevators.acceleration_mps2,
                "initial_floors": list(self.resolved_initial_floors()),
            },
            "doors": self.doors.model_dump(mode="json"),
            "simulation": self.simulation.model_dump(mode="json"),
            "traffic": self.traffic.model_dump(mode="json"),
        }

    @classmethod
    def from_json_file(cls, path: str | Path) -> SimulationConfig:
        """Load and validate a SimulationConfig from a UTF-8 JSON file."""
        raw_text = Path(path).read_text(encoding="utf-8")
        return cls.model_validate_json(raw_text)

    def to_json_file(self, path: str | Path) -> None:
        """Write this SimulationConfig to a UTF-8 formatted JSON file."""
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(self.model_dump_json(indent=2) + "\n", encoding="utf-8")
