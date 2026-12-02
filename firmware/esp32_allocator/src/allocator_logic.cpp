#include "allocator_logic.h"

#include <algorithm>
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

bool in_first_sweep_leg(
    const CompactElevator& elev,
    int32_t floor,
    int8_t sweep_dir,
    float fh,
    float a_max) {
  if (sweep_dir == 0) {
    return true;
  }
  const float d_stop_m = (elev.velocity_mps * elev.velocity_mps) / (2.0f * a_max);
  const float delta_m = (sweep_dir > 0)
                            ? (static_cast<float>(floor) - elev.floor_pos) * fh
                            : (elev.floor_pos - static_cast<float>(floor)) * fh;
  return delta_m >= (d_stop_m - 0.02f);
}

int32_t floor_sector(int32_t floor, const CompactBuilding& bldg) {
  const int32_t n_elevs = bldg.elevator_count > 0 ? bldg.elevator_count : 1;
  const int32_t low = bldg.min_floor + 1;
  const int32_t high = std::max(low, bldg.max_floor);
  if (floor < low) {
    return 0;
  }
  const int32_t span = std::max<int32_t>(1, high - low + 1);
  const int32_t sector = ((floor - low) * n_elevs) / span;
  return std::min(n_elevs - 1, std::max<int32_t>(0, sector));
}

}  // namespace

float score_elevator(
    const CompactRequest& req,
    const CompactElevator& elev,
    const CompactBuilding& bldg,
    const SmartDDParams& params) {
  const float fh = bldg.floor_height_m > 0.1f ? bldg.floor_height_m : params.floor_height_m;
  const float a_max = params.accel_mps2 > 0.1f ? params.accel_mps2 : 1.0f;
  const int8_t req_dir = (req.target > req.src) ? 1 : (req.target < req.src ? -1 : 0);
  const int stop_cnt = elev.stop_count < kMaxStops ? elev.stop_count : kMaxStops;

  // Utilization-adaptive alpha, grouping bonus, and starvation grace (Ideas 1 & 2)
  int total_stops = 0;
  const int n_elevs = bldg.elevator_count > 0
                          ? (bldg.elevator_count < kMaxElevators ? bldg.elevator_count : kMaxElevators)
                          : 1;
  for (int i = 0; i < n_elevs; ++i) {
    const int sc = bldg.elevators[i].stop_count < kMaxStops ? bldg.elevators[i].stop_count : kMaxStops;
    total_stops += sc;
  }
  const float avg_stops = static_cast<float>(total_stops) / static_cast<float>(n_elevs);
  const float load_util = std::min(1.0f, std::max(0.0f, (avg_stops - 1.5f) / 3.5f));
  const float alpha_base = std::max(0.35f, params.alpha - 0.15f * load_util);
  const float grouping_eff = params.grouping_bonus_s + 1.0f * load_util;
  const float grace_eff = params.starvation_grace_s + 2.0f * std::min(5.0f, avg_stops);

  // 1. Velocity-aware braking reachability & LOOK sweep pickup latency
  const bool can_stop_ahead =
      (elev.dir == req_dir) && in_first_sweep_leg(elev, req.src, elev.dir, fh, a_max);

  float wait_est = 0.0f;
  float added_dist_m = 0.0f;
  const float direct_floors = static_cast<float>(req.src) - elev.floor_pos;

  if (elev.dir == 0 && stop_cnt == 0) {
    wait_est = travel_time_s(direct_floors, fh, params);
    added_dist_m = std::fabs(direct_floors) * fh +
                   std::fabs(static_cast<float>(req.target - req.src)) * fh;
  } else if (can_stop_ahead) {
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
    added_dist_m = std::fabs(static_cast<float>(req.src) - extreme) * fh;
  }

  const float ride_est = travel_time_s(static_cast<float>(req.target - req.src), fh, params);
  const float req_pax_w = 1.0f + params.pax_weight_scale * static_cast<float>(std::max<int32_t>(0, req.pax - 1));
  const float new_pax_cost = (wait_est + ride_est) * req_pax_w;

  // 2. Age-escalated marginal delay on existing onboard/waiting passengers
  const bool src_queued = contains_stop(elev, req.src);
  const bool tgt_queued = contains_stop(elev, req.target);
  const int new_stops = (src_queued ? 0 : 1) + (tgt_queued ? 0 : 1);
  const float marginal_stop_delay = static_cast<float>(new_stops) * params.door_cycle_s;

  const float excess_age = std::max(0.0f, elev.max_wait_s - grace_eff);
  const float age_ratio = excess_age / std::max(1.0f, params.starvation_threshold_s);
  const float age_mult = std::min(params.max_age_multiplier, 1.0f + (age_ratio * age_ratio));
  const int32_t eff_pax_cnt = std::max<int32_t>(elev.pax, stop_cnt > 0 ? 1 : 0);
  const float effective_pax = 1.0f + params.pax_weight_scale * static_cast<float>(std::max<int32_t>(0, eff_pax_cnt - 1));
  const float existing_delay =
      alpha_base * age_mult * (stop_cnt > 0 || elev.pax > 0 ? effective_pax : 0.0f) * marginal_stop_delay;

  // 3. Soft quadratic capacity curve + hard overload penalty
  const float cap_pax = static_cast<float>(std::max<int32_t>(1, elev.cap_pax));
  const float cap_kg = std::max(1.0f, elev.cap_kg);
  const float pax_ratio = static_cast<float>(elev.pax + req.pax) / cap_pax;
  const float kg_ratio = (elev.weight_kg + req.weight_kg) / cap_kg;
  const float peak_ratio = std::max(pax_ratio, kg_ratio);
  const float soft_excess = std::max(0.0f, peak_ratio - params.soft_load_threshold);
  const float soft_load_cost = params.load_balance_weight_s * (soft_excess * soft_excess);

  float overload_cost = 0.0f;
  if ((elev.pax + req.pax) > elev.cap_pax ||
      (elev.weight_kg + req.weight_kg) > (elev.cap_kg + 1e-3f)) {
    overload_cost = params.overload_penalty_s;
  }

  // 4. Leg-aware grouping credit + idle lobby-up sector affinity + DOORS_CLOSING guard
  float grouping_credit = 0.0f;
  if (src_queued) {
    const bool src_same_leg = (elev.dir == req_dir) && can_stop_ahead;
    grouping_credit += grouping_eff * (src_same_leg ? 1.0f : 0.35f);
  }
  if (tgt_queued) {
    const bool tgt_same_leg =
        (elev.dir == req_dir) && in_first_sweep_leg(elev, req.target, elev.dir, fh, a_max);
    grouping_credit += grouping_eff * (tgt_same_leg ? 1.0f : 0.35f);
  }

  float sector_credit = 0.0f;
  if (req.src == bldg.min_floor && req_dir > 0 && stop_cnt == 0 && elev.pax == 0) {
    if (elev.id == floor_sector(req.target, bldg)) {
      sector_credit = params.sector_bonus_s;
    }
  }

  float closing_guard = 0.0f;
  if (elev.doors_closing && elev.pax > 0 &&
      static_cast<int32_t>(std::lround(elev.floor_pos)) == req.src) {
    closing_guard = params.doors_closing_guard_s;
  }

  // 5. Added empty/travel distance tie-breaker
  const float dist_cost = params.distance_weight_s_per_m * added_dist_m;

  return new_pax_cost + existing_delay + soft_load_cost + overload_cost + dist_cost +
         closing_guard - grouping_credit - sector_credit;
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
