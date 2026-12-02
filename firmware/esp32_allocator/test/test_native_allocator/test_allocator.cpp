#include "allocator_logic.h"

#include <cassert>
#include <cstdio>

using elevator_hil::CompactBuilding;
using elevator_hil::CompactElevator;
using elevator_hil::CompactRequest;
using elevator_hil::kMaxElevators;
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

}  // namespace

int main() {
  test_idle_nearest_selected();
  test_grouping_bonus_prefers_co_destination();
  test_overload_penalty_avoids_full_car();
  test_max_16_elevators_boundary();
  std::puts("All ESP32 native allocator logic tests passed.");
  return 0;
}
