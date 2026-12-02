#pragma once

#include <cstdint>

namespace elevator_hil {

inline constexpr int kMaxElevators = 16;
inline constexpr int kMaxStops = 16;

struct SmartDDParams {
  float alpha = 0.65f;
  float grouping_bonus_s = 2.5f;
  float overload_penalty_s = 160.0f;
  float starvation_grace_s = 18.0f;
  float starvation_threshold_s = 25.0f;
  float max_age_multiplier = 2.0f;
  float soft_load_threshold = 0.85f;
  float load_balance_weight_s = 15.0f;
  float distance_weight_s_per_m = 0.02f;
  float pax_weight_scale = 0.25f;
  float sector_bonus_s = 1.5f;
  float doors_closing_guard_s = 4.5f;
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
  float velocity_mps = 0.0f;
  int32_t pax = 0;
  int32_t cap_pax = 10;
  float weight_kg = 0.0f;
  float cap_kg = 800.0f;
  float max_wait_s = 0.0f;
  bool doors_closing = false;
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
