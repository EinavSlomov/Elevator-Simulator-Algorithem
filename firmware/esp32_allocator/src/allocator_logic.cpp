#include "allocator_logic.h"

#include <cmath>
#include <limits>

namespace elevator_hil {
namespace {

float travel_time_s(float distance_floors, float floor_height_m, const SmartDDParams& params) {
  const float dist_m = std::fabs(distance_floors) * floor_height_m;
  if (dist_m <= 1e-4f) {
    return 0.0f;
  }
  const float v = params.max_speed_mps > 0.1f ? params.max_speed_mps : 2.5f;
  const float a = params.accel_mps2 > 0.1f ? params.accel_mps2 : 1.0f;
  const float d_ramp = (v * v) / a;
  if (dist_m >= d_ramp) {
    return (dist_m / v) + (v / a);
  }
  return 2.0f * std::sqrt(dist_m / a);
}

bool contains_stop(const CompactElevator& elev, int32_t floor) {
  const int count = elev.stop_count < kMaxStops ? elev.stop_count : kMaxStops;
  for (int i = 0; i < count; ++i) {
    if (elev.stops[i] == floor) {
      return true;
    }
  }
  return false;
}

}  // namespace

float score_elevator(
    const CompactRequest& req,
    const CompactElevator& elev,
    const CompactBuilding& bldg,
    const SmartDDParams& params) {
  const float fh = bldg.floor_height_m > 0.1f ? bldg.floor_height_m : params.floor_height_m;
  const int8_t req_dir = (req.target > req.src) ? 1 : (req.target < req.src ? -1 : 0);

  // Estimate pickup + ride latency aligned with LOOK sweep + door stops.
  float wait_est = 0.0f;
  const float direct_floors = static_cast<float>(req.src) - elev.floor_pos;
  const int stop_cnt = elev.stop_count < kMaxStops ? elev.stop_count : kMaxStops;

  if (elev.dir == 0 && stop_cnt == 0) {
    wait_est = travel_time_s(direct_floors, fh, params);
  } else if (elev.dir == req_dir &&
             ((req_dir > 0 && static_cast<float>(req.src) >= elev.floor_pos - 0.15f) ||
              (req_dir < 0 && static_cast<float>(req.src) <= elev.floor_pos + 0.15f))) {
    int intermediate_stops = 0;
    for (int i = 0; i < stop_cnt; ++i) {
      const float s = static_cast<float>(elev.stops[i]);
      if ((req_dir > 0 && s > elev.floor_pos && s < static_cast<float>(req.src)) ||
          (req_dir < 0 && s < elev.floor_pos && s > static_cast<float>(req.src))) {
        ++intermediate_stops;
      }
    }
    wait_est = travel_time_s(direct_floors, fh, params) +
               static_cast<float>(intermediate_stops) * params.door_cycle_s;
  } else {
    // Opposite direction or already passed caller floor: sweep to furthest stop then return.
    float extreme = elev.floor_pos;
    for (int i = 0; i < stop_cnt; ++i) {
      const float s = static_cast<float>(elev.stops[i]);
      if (elev.dir >= 0 && s > extreme) {
        extreme = s;
      } else if (elev.dir < 0 && s < extreme) {
        extreme = s;
      }
    }
    wait_est = travel_time_s(extreme - elev.floor_pos, fh, params) +
               travel_time_s(static_cast<float>(req.src) - extreme, fh, params) +
               static_cast<float>(stop_cnt) * (0.65f * params.door_cycle_s);
  }

  const float ride_est = travel_time_s(static_cast<float>(req.target - req.src), fh, params);
  float new_pax_cost = (wait_est + ride_est) * static_cast<float>(req.pax);

  // Marginal delay inflicted on onboard + queued stops when adding stops not yet queued.
  const bool src_already_queued = contains_stop(elev, req.src);
  const bool tgt_already_queued = contains_stop(elev, req.target);
  const int new_stops = (src_already_queued ? 0 : 1) + (tgt_already_queued ? 0 : 1);
  const float marginal_stop_delay = static_cast<float>(new_stops) * params.door_cycle_s;
  const float existing_delay = params.alpha * static_cast<float>(elev.pax) * marginal_stop_delay;

  float grouping_credit = 0.0f;
  if (src_already_queued) {
    grouping_credit += params.grouping_bonus_s;
  }
  if (tgt_already_queued) {
    grouping_credit += params.grouping_bonus_s;
  }

  float overload_cost = 0.0f;
  const bool pax_over = (elev.pax + req.pax) > elev.cap_pax;
  const bool weight_over = (elev.weight_kg + req.weight_kg) > (elev.cap_kg + 1e-3f);
  if (pax_over || weight_over) {
    overload_cost = params.overload_penalty_s;
  }

  return new_pax_cost + existing_delay - grouping_credit + overload_cost;
}

int32_t select_best_elevator(
    const CompactRequest& req,
    const CompactBuilding& bldg,
    const SmartDDParams& params) {
  if (bldg.elevator_count <= 0) {
    return 0;
  }
  const int count =
      bldg.elevator_count < kMaxElevators ? bldg.elevator_count : kMaxElevators;
  int32_t best_id = bldg.elevators[0].id;
  float best_score = std::numeric_limits<float>::infinity();
  for (int i = 0; i < count; ++i) {
    const float candidate = score_elevator(req, bldg.elevators[i], bldg, params);
    if (candidate < best_score) {
      best_score = candidate;
      best_id = bldg.elevators[i].id;
    }
  }
  if (best_id < 0 || best_id >= count) {
    return 0;
  }
  return best_id;
}

}  // namespace elevator_hil
