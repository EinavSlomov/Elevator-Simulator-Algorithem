# Results and Conclusions (Ex3 Item 12)

## 1. Summary

1. **Knowing the destination in advance is worth a lot.** SmartDD and OptimalDD cut the mean trip time to about 55 s, against 64 s for SCANLook, 74 s for Nearest and 76 s for FCFS.
2. **SmartDD and OptimalDD are tied.** The extra logic in OptimalDD helps in some situations and costs in others; on average the difference is not statistically significant.
3. **The advantage grows with load.** With 8 elevators under extreme traffic, SmartDD is 36% faster than SCANLook.
4. **Allocation runs on a physical ESP32**, with an automatic fallback to the computer when the board does not answer.

### Success rates

| Finding | Result | Evidence |
|:---|---:|:---|
| Passengers served in the main experiment, all algorithms | 100% | [Raw results](../reports/results/all_algorithms_multiseed.csv) |
| SmartDD faster than SCANLook | 142 / 150 scenarios (95%) | Same file |
| OptimalDD faster than SCANLook | 141 / 150 scenarios (94%) | Same file |
| Each of the two faster than Nearest | 149 / 150 scenarios (99%) | Same file |
| Each of the two faster than FCFS | 150 / 150 scenarios (100%) | Same file |
| Decisions made by the ESP32 board without fallback | 111 / 111 (100%) | [Recorded run](ESP32_HARDWARE.md#recorded-run-on-a-physical-board) |
| Automated tests passing | 386 / 386, 100% of Python lines run | [Testing](../README.md#testing) |

Not every run succeeded fully: in the overload experiment (section 3), Nearest and the ESP32 version left some passengers unserved with 6 elevators.

How the algorithms work, and when to use each, is explained in [ALGORITHMS.md](ALGORITHMS.md).

## 2. Main experiment: typical heavy load

150 scenarios: 2, 4 and 6 elevators × 5 traffic profiles × 10 random seeds. All algorithms received identical passenger streams, and every passenger was served.

| Algorithm | Mean total time | Compared with SCANLook | P95 wait | Overflows per run | Fastest in |
|:---|---:|---:|---:|---:|---:|
| FCFS | 75.59 s | +17.6% | 104.00 s | 1.78 | 0 / 150 |
| Nearest | 74.31 s | +15.6% | 109.14 s | 1.64 | 1 / 150 |
| SCANLook | 64.26 s | baseline | 86.33 s | 1.89 | 7 / 150 |
| **SmartDD** | **54.94 s** | **−14.5%** | 65.57 s | **0.21** | **79 / 150** |
| **OptimalDD** | 55.11 s | −14.2% | **65.18 s** | **0.21** | 71 / 150 |

Ties count for both algorithms. Data: [all_algorithms_multiseed.csv](../reports/results/all_algorithms_multiseed.csv).

## 3. Scaling experiment: up to 8 elevators

One `stress_wave` run per building (seed 42), using the project's configuration presets. The 6- and 8-elevator buildings run at *extreme* load, above their nominal capacity. Since this is a single seed, treat small gaps as noise.

![Mean total time by fleet size](figures/fleet_scaling_mean_total_time.svg)

| Building | Calls | FCFS | Nearest | SCANLook | SmartDD | OptimalDD | ESP32 (emulated) |
|:---|---:|---:|---:|---:|---:|---:|---:|
| 2 elevators, normal | 36 | 59.19 s | 69.78 s | 57.43 s | **53.59 s** | 53.82 s | 56.32 s |
| 4 elevators, heavy | 111 | 103.40 s | 95.26 s | 83.55 s | **67.06 s** | 68.70 s | 70.53 s |
| 6 elevators, extreme | 263 | 200.18 s | 195.94 s † | 189.68 s | **122.69 s** | 129.58 s | 179.86 s † |
| 8 elevators, extreme | 263 | 172.20 s | 159.50 s | 164.59 s | **105.07 s** | 107.88 s | 139.73 s |

† Some passengers were not served before the time limit: 23 with Nearest and 6 with the ESP32 version. The mean covers served passengers only, so the real result is worse than shown.

Where the time goes, for the 4-elevator building:

![Wait, ride and P95 for 4 elevators](figures/wait_ride_tail_breakdown.svg)

## 4. ESP32

- The board receives the building state as compact JSON (up to 4 KB) over WiFi or Bluetooth and returns the chosen elevator.
- **The algorithm was flashed and run on a physical ESP32-C6.** In the 4-elevator scenario the board made all 111 decisions with the PC fallback disabled. Its mean total time was 70.53 s, the same as the emulated result above. A decision took 0.9 ms on the board and 27 ms including WiFi, on average. [Full record](ESP32_HARDWARE.md#recorded-run-on-a-physical-board).
- **The ESP32 results in the table above are emulated.** They come from a Python port of the firmware's scoring code ([esp32_emulator.py](../scripts/esp32_emulator.py)) behind a local HTTP server. The port was checked against the compiled C++ code and chose the same elevator in all 2,056 decisions tested. The results describe the quality of the decisions; they are not a measurement of a physical board's response time.
- The compact version is weaker than the full algorithm: 3–5% slower than OptimalDD in the 2- and 4-elevator runs above, up to 22% slower in a 4-elevator lunch-traffic run ([chart](figures/profile_comparison_4e.svg)), and 30–39% slower under extreme load. It estimates travel time with a formula rather than simulating every stop.
- If the board disconnects in the middle of a run, the simulator falls back to SmartDD and all passengers are still served. This is covered by automated tests.

## 5. What we learned

- **Consider the passengers already in the car.** Nearest and SCANLook look only at picking up the new caller. Counting the delay to everyone else is what separates the two smart algorithms from the rest.
- **Grouping prevents overflows.** Sharing stops and avoiding full cars cut overflows by almost 90%, and each overflow means a second visit to the same floor.
- **The shortest route is not the fastest service.** SCANLook travels about 8% less than OptimalDD, yet its passengers take longer. Saving energy and saving time are different goals.
- **More rules do not guarantee a better result.** OptimalDD has many more settings than SmartDD and the same average. We only saw this after moving from one random seed to many.
- **Separating the algorithm from the simulation paid off.** Since the engine knows only an interface, the ESP32 and external plugins were added without changing the physics.

## 6. Limitations and future work

- All results are simulated. Passenger behaviour (walking time, choosing the wrong car, cancelling) is not modelled.
- The objective is time. Energy is measured as distance but is not optimized.
- An assigned passenger is never moved to another car, even if a better one becomes available. This follows from the kiosk design.
- A natural next step is choosing between SmartDD and OptimalDD automatically according to the load, and improving the ESP32 estimate of intermediate stops.

## 7. Assignment coverage

| Item | Requirement | Where |
|:---:|:---|:---|
| **1** | Repository | This repository, [pyproject.toml](../pyproject.toml) |
| **2** | Optimization problem | [ARCHITECTURE.md, section 1](ARCHITECTURE.md#1-optimization-problem-formulation-ex3-item-2) |
| **3** | High-level design | [ARCHITECTURE.md, section 2](ARCHITECTURE.md#2-high-level-design-hld--ex3-item-3) |
| **4** | Low-level design: classes and methods | [DIAGRAMS.md](DIAGRAMS.md) |
| **5** | Allocation method | [ALGORITHMS.md](ALGORITHMS.md), [allocators/](../src/elevator_sim/allocators/__init__.py) |
| **6** | Simulation parameters in JSON | [configs/](../configs/default_building.json), [config.py](../src/elevator_sim/core/config.py) |
| **7** | Timed requests and generator | [request_generator.py](../src/elevator_sim/generator/request_generator.py), [sample_requests.csv](../examples/sample_requests.csv) |
| **8** | Building simulation and GUI | [engine.py](../src/elevator_sim/core/engine.py), [frontend/](../frontend/index.html) |
| **9** | Testing strategy | [README, Testing](../README.md#testing), [tests/](../tests/unit/test_engine.py) |
| **10** | Output log with allocations and stops | [recorder.py](../src/elevator_sim/core/recorder.py), [sample log](../reports/results/sample_runs/stress_wave/item10_output.csv) |
| **11** | Allocation on ESP32 over WiFi / BLE | [ESP32_HARDWARE.md](ESP32_HARDWARE.md), [firmware/](../firmware/esp32_allocator/README.md) |
| **12** | Conclusions | This document |
