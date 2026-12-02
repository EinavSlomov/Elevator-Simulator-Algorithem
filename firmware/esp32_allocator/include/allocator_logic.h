#pragma once

#include <cstdint>

namespace elevator_hil {

inline constexpr int kMaxElevators = 16;
inline constexpr int kMaxStops = 16;

struct SmartDDParams {
  float alpha = 0.65f;
  float grouping_bonus_s = 1.5f;
  float overload_penalty_s = 120.0f;
  float floor_height_m = 3.5f;
  float max_speed_mps = 2.5f;
  float accel_mps2 = 1.0f;
  float door_cycle_s = 5.3f;
};

struct CompactRequest {
  int32_t id = 0;
  float call_time_s = 0.0f;
  int32_t src = 0;
  int32_t target = 0;
  int32_t pax = 1;
  float weight_kg = 75.0f;
};

struct CompactElevator {
  int32_t id = 0;
  float floor_pos = 0.0f;
  int8_t dir = 0;      // -1 DOWN, 0 IDLE, 1 UP
  int32_t pax = 0;
  int32_t cap_pax = 10;
  float weight_kg = 0.0f;
  float cap_kg = 800.0f;
  int8_t stop_count = 0;
  int32_t stops[kMaxStops] = {};
};

struct CompactBuilding {
  float current_time_s = 0.0f;
  int32_t min_floor = 0;
  int32_t max_floor = 14;
  float floor_height_m = 3.5f;
  int32_t elevator_count = 0;
  CompactElevator elevators[kMaxElevators] = {};
};

float score_elevator(
    const CompactRequest& req,
    const CompactElevator& elev,
    const CompactBuilding& bldg,
    const SmartDDParams& params = SmartDDParams{});

int32_t select_best_elevator(
    const CompactRequest& req,
    const CompactBuilding& bldg,
    const SmartDDParams& params = SmartDDParams{});

}  // namespace elevator_hil
