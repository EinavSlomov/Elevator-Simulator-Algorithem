#include "allocator_logic.h"

#include <cassert>
#include <cstdio>

using elevator_hil::CompactBuilding;
using elevator_hil::CompactElevator;
using elevator_hil::CompactRequest;
using elevator_hil::kMaxElevators;
using elevator_hil::score_elevator;
using elevator_hil::select_best_elevator;

namespace {

void test_idle_nearest_selected() {
  CompactBuilding bldg;
  bldg.elevator_count = 3;
  bldg.elevators[0].id = 0;
  bldg.elevators[0].floor_pos = 12.0f;
  bldg.elevators[1].id = 1;
  bldg.elevators[1].floor_pos = 1.0f;
  bldg.elevators[2].id = 2;
  bldg.elevators[2].floor_pos = 8.0f;

  CompactRequest req;
  req.id = 1;
  req.src = 0;
  req.target = 9;
  assert(select_best_elevator(req, bldg) == 1);
}

void test_grouping_bonus_prefers_co_destination() {
  CompactBuilding bldg;
  bldg.elevator_count = 2;

  bldg.elevators[0].id = 0;
  bldg.elevators[0].floor_pos = 0.0f;
  bldg.elevators[0].dir = 1;
  bldg.elevators[0].pax = 2;
  bldg.elevators[0].stop_count = 2;
  bldg.elevators[0].stops[0] = 0;
  bldg.elevators[0].stops[1] = 10;

  bldg.elevators[1].id = 1;
  bldg.elevators[1].floor_pos = 2.0f;
  bldg.elevators[1].dir = -1;
  bldg.elevators[1].pax = 2;
  bldg.elevators[1].stop_count = 1;
  bldg.elevators[1].stops[0] = 0;

  CompactRequest req;
  req.id = 2;
  req.src = 0;
  req.target = 10;
  assert(select_best_elevator(req, bldg) == 0);
}

void test_overload_penalty_avoids_full_car() {
  CompactBuilding bldg;
  bldg.elevator_count = 2;

  bldg.elevators[0].id = 0;
  bldg.elevators[0].floor_pos = 0.0f;
  bldg.elevators[0].pax = 9;
  bldg.elevators[0].cap_pax = 10;
  bldg.elevators[0].weight_kg = 760.0f;
  bldg.elevators[0].cap_kg = 800.0f;

  bldg.elevators[1].id = 1;
  bldg.elevators[1].floor_pos = 3.0f;
  bldg.elevators[1].pax = 1;
  bldg.elevators[1].cap_pax = 10;
  bldg.elevators[1].weight_kg = 75.0f;
  bldg.elevators[1].cap_kg = 800.0f;

  CompactRequest req;
  req.id = 3;
  req.src = 0;
  req.target = 6;
  req.pax = 1;
  req.weight_kg = 80.0f;  // Puts elevator 0 over 800kg limit
  assert(select_best_elevator(req, bldg) == 1);
}

void test_max_16_elevators_boundary() {
  CompactBuilding bldg;
  bldg.elevator_count = kMaxElevators;
  for (int i = 0; i < kMaxElevators; ++i) {
    bldg.elevators[i].id = i;
    bldg.elevators[i].floor_pos = static_cast<float>(i == 15 ? 5 : 14);
  }
  CompactRequest req;
  req.id = 4;
  req.src = 5;
  req.target = 12;
  assert(select_best_elevator(req, bldg) == 15);
}

void test_anti_starvation_max_wait_and_braking_vel() {
  CompactBuilding bldg;
  bldg.elevator_count = 2;

  // E0 has a 45s-old waiting call and is moving fast (2.5 m/s) just past floor 4.
  bldg.elevators[0].id = 0;
  bldg.elevators[0].floor_pos = 3.6f;
  bldg.elevators[0].dir = 1;
  bldg.elevators[0].velocity_mps = 2.5f;
  bldg.elevators[0].pax = 2;
  bldg.elevators[0].max_wait_s = 45.0f;
  bldg.elevators[0].stop_count = 1;
  bldg.elevators[0].stops[0] = 8;

  // E1 is at floor 2 going UP with no starving calls.
  bldg.elevators[1].id = 1;
  bldg.elevators[1].floor_pos = 2.0f;
  bldg.elevators[1].dir = 1;
  bldg.elevators[1].velocity_mps = 1.0f;
  bldg.elevators[1].pax = 1;
  bldg.elevators[1].max_wait_s = 0.0f;
  bldg.elevators[1].stop_count = 1;
  bldg.elevators[1].stops[0] = 9;

  CompactRequest req;
  req.id = 5;
  req.src = 4;
  req.target = 10;
  assert(select_best_elevator(req, bldg) == 1);
}

void test_doors_closing_guard_prefers_open_idle_car() {
  CompactBuilding bldg;
  bldg.elevator_count = 2;

  bldg.elevators[0].id = 0;
  bldg.elevators[0].floor_pos = 0.0f;
  bldg.elevators[0].dir = 1;
  bldg.elevators[0].pax = 3;
  bldg.elevators[0].doors_closing = true;
  bldg.elevators[0].stop_count = 1;
  bldg.elevators[0].stops[0] = 8;

  bldg.elevators[1].id = 1;
  bldg.elevators[1].floor_pos = 0.0f;
  bldg.elevators[1].dir = 0;
  bldg.elevators[1].pax = 0;
  bldg.elevators[1].doors_closing = false;

  CompactRequest req;
  req.id = 6;
  req.src = 0;
  req.target = 7;
  assert(select_best_elevator(req, bldg) == 1);
}

void test_zero_elevators_returns_zero() {
  CompactBuilding bldg;
  bldg.elevator_count = 0;
  CompactRequest req;
  req.id = 7;
  req.src = 0;
  req.target = 5;
  assert(select_best_elevator(req, bldg) == 0);
}

void test_single_elevator_always_selected() {
  CompactBuilding bldg;
  bldg.elevator_count = 1;
  bldg.elevators[0].id = 0;
  bldg.elevators[0].floor_pos = 14.0f;
  CompactRequest req;
  req.id = 8;
  req.src = 0;
  req.target = 10;
  assert(select_best_elevator(req, bldg) == 0);
}

void test_tie_breaking_prefers_lower_id() {
  CompactBuilding bldg;
  bldg.elevator_count = 3;
  for (int i = 0; i < 3; ++i) {
    bldg.elevators[i].id = i;
    bldg.elevators[i].floor_pos = 5.0f;
  }
  CompactRequest req;
  req.id = 9;
  req.src = 5;
  req.target = 12;
  assert(select_best_elevator(req, bldg) == 0);
}

void test_negative_basement_floors_and_sector_affinity() {
  CompactBuilding bldg;
  bldg.min_floor = -2;
  bldg.max_floor = 12;
  bldg.elevator_count = 3;
  for (int i = 0; i < 3; ++i) {
    bldg.elevators[i].id = i;
    bldg.elevators[i].floor_pos = -2.0f;
  }
  // Request from min_floor (-2) to top floor (12) maps to sector 2 (elevator 2).
  CompactRequest req;
  req.id = 10;
  req.src = -2;
  req.target = 12;
  assert(select_best_elevator(req, bldg) == 2);
}

void test_passenger_count_overload_avoids_full_car() {
  CompactBuilding bldg;
  bldg.elevator_count = 2;

  bldg.elevators[0].id = 0;
  bldg.elevators[0].floor_pos = 0.0f;
  bldg.elevators[0].pax = 10;
  bldg.elevators[0].cap_pax = 10;
  bldg.elevators[0].weight_kg = 500.0f;
  bldg.elevators[0].cap_kg = 1000.0f;

  bldg.elevators[1].id = 1;
  bldg.elevators[1].floor_pos = 3.0f;
  bldg.elevators[1].pax = 1;
  bldg.elevators[1].cap_pax = 10;
  bldg.elevators[1].weight_kg = 75.0f;
  bldg.elevators[1].cap_kg = 1000.0f;

  CompactRequest req;
  req.id = 11;
  req.src = 0;
  req.target = 6;
  req.pax = 1;
  req.weight_kg = 70.0f;
  assert(select_best_elevator(req, bldg) == 1);
}

void test_soft_load_balancing_prefers_less_loaded_car() {
  CompactBuilding bldg;
  bldg.elevator_count = 2;

  bldg.elevators[0].id = 0;
  bldg.elevators[0].floor_pos = 0.0f;
  bldg.elevators[0].pax = 8;
  bldg.elevators[0].cap_pax = 10;
  bldg.elevators[0].weight_kg = 650.0f;
  bldg.elevators[0].cap_kg = 800.0f;

  bldg.elevators[1].id = 1;
  bldg.elevators[1].floor_pos = 0.0f;
  bldg.elevators[1].pax = 1;
  bldg.elevators[1].cap_pax = 10;
  bldg.elevators[1].weight_kg = 75.0f;
  bldg.elevators[1].cap_kg = 800.0f;

  CompactRequest req;
  req.id = 12;
  req.src = 0;
  req.target = 8;
  req.pax = 1;
  req.weight_kg = 75.0f;
  assert(select_best_elevator(req, bldg) == 1);
}

void test_downward_sweep_prefers_on_way_car() {
  CompactBuilding bldg;
  bldg.elevator_count = 2;

  bldg.elevators[0].id = 0;
  bldg.elevators[0].floor_pos = 10.0f;
  bldg.elevators[0].dir = -1;
  bldg.elevators[0].velocity_mps = -1.0f;
  bldg.elevators[0].pax = 1;
  bldg.elevators[0].stop_count = 1;
  bldg.elevators[0].stops[0] = 2;

  bldg.elevators[1].id = 1;
  bldg.elevators[1].floor_pos = 3.0f;
  bldg.elevators[1].dir = 1;
  bldg.elevators[1].velocity_mps = 2.0f;
  bldg.elevators[1].pax = 2;
  bldg.elevators[1].stop_count = 1;
  bldg.elevators[1].stops[0] = 12;

  CompactRequest req;
  req.id = 13;
  req.src = 7;
  req.target = 2;
  assert(select_best_elevator(req, bldg) == 0);
}

void test_stop_count_clamped_at_max_stops() {
  CompactBuilding bldg;
  bldg.elevator_count = 2;

  bldg.elevators[0].id = 0;
  bldg.elevators[0].floor_pos = 0.0f;
  bldg.elevators[0].dir = 1;
  bldg.elevators[0].stop_count = static_cast<int8_t>(elevator_hil::kMaxStops + 4);
  for (int i = 0; i < elevator_hil::kMaxStops; ++i) {
    bldg.elevators[0].stops[i] = i + 1;
  }

  bldg.elevators[1].id = 1;
  bldg.elevators[1].floor_pos = 1.0f;

  CompactRequest req;
  req.id = 14;
  req.src = 1;
  req.target = 5;

  // An oversized stop_count must be read as exactly kMaxStops (no out-of-bounds stops).
  const float oversized = score_elevator(req, bldg.elevators[0], bldg);
  bldg.elevators[0].stop_count = static_cast<int8_t>(elevator_hil::kMaxStops);
  const float at_limit = score_elevator(req, bldg.elevators[0], bldg);
  assert(oversized == at_limit);
}

void test_out_of_range_best_id_falls_back_to_zero() {
  CompactBuilding bldg;
  bldg.elevator_count = 1;
  bldg.elevators[0].id = 99;
  bldg.elevators[0].floor_pos = 0.0f;

  CompactRequest req;
  req.id = 15;
  req.src = 0;
  req.target = 4;
  assert(select_best_elevator(req, bldg) == 0);
}

}  // namespace

int main() {
  test_idle_nearest_selected();
  test_grouping_bonus_prefers_co_destination();
  test_overload_penalty_avoids_full_car();
  test_max_16_elevators_boundary();
  test_anti_starvation_max_wait_and_braking_vel();
  test_doors_closing_guard_prefers_open_idle_car();
  test_zero_elevators_returns_zero();
  test_single_elevator_always_selected();
  test_tie_breaking_prefers_lower_id();
  test_negative_basement_floors_and_sector_affinity();
  test_passenger_count_overload_avoids_full_car();
  test_soft_load_balancing_prefers_less_loaded_car();
  test_downward_sweep_prefers_on_way_car();
  test_stop_count_clamped_at_max_stops();
  test_out_of_range_best_id_falls_back_to_zero();
  std::puts("All 15 ESP32 native allocator logic tests passed.");
  return 0;
}
