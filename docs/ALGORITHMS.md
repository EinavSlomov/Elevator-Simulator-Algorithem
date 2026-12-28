# Allocation Algorithms: How They Work and What Each One Gives

Every passenger enters a destination at the kiosk. At that moment the algorithm must pick **one** elevator, without knowing future calls (Ex3 Item 5). We built five algorithms, from a trivial baseline to a full cost simulation, and tested them on identical passenger streams.

## Which one is best?

**The two Destination Dispatch algorithms, SmartDD and OptimalDD, are clearly the best, and they are tied with each other.** They finish a trip about 14% faster than SCANLook and about 26% faster than Nearest.

Averages over 150 scenarios (2, 4 and 6 elevators × 5 traffic profiles × 10 random seeds, heavy load):

| Algorithm | Mean total time | Mean wait | P95 wait | Longest wait | Overflows per run | Distance per run |
|:---|---:|---:|---:|---:|---:|---:|
| FCFS | 75.59 s | 45.52 s | 104.00 s | 136.38 s | 1.78 | 1,034 m |
| Nearest | 74.31 s | 42.19 s | 109.14 s | 135.40 s | 1.64 | 868 m |
| SCANLook | 64.26 s | 31.12 s | 86.33 s | 116.49 s | 1.89 | **786 m** |
| **SmartDD** | **54.94 s** | 26.49 s | 65.57 s | **84.20 s** | **0.21** | 867 m |
| **OptimalDD** | 55.11 s | **26.45 s** | **65.18 s** | 84.26 s | **0.21** | 859 m |

*Total time* = wait + ride. *P95 wait* = 95% of passengers waited less than this. *Overflow* = a car arrived too full to take someone who was waiting for it. *Longest wait* is averaged over the runs.

![Mean total time by traffic profile](figures/all_algorithms_by_profile.svg)

## Comparison at a glance

| Algorithm | Looks at | Strength | Weakness | Use it when |
|:---|:---|:---|:---|:---|
| **FCFS** | Nothing, takes turns | Trivial, spreads calls evenly | Sends cars across the building for no reason | A lower bound to compare against |
| **Nearest** | Distance, free space | Simple, quick pickup in an empty building | Ignores direction and queued stops; worst P95 wait | Very light traffic |
| **SCANLook** | Distance along the car's route, queue length, free space | Lowest travel distance, cheap to compute | Does not see the passenger's destination cost or who gets delayed | Energy matters more than time |
| **SmartDD** | Full simulated trip of everyone in the car | Best mean time, few settings, strongest under extreme load | More computation per call | Default recommendation for saturated buildings |
| **OptimalDD** | SmartDD's cost + waiting age, load, traffic pattern, idle cars | Best P95 wait, best in morning peak and inter-floor traffic | Many settings; no average gain over SmartDD | Peak-hour buildings; the simulator's default |

## How each algorithm works

### 1. FCFS: `fcfs`
Assigns calls in a fixed rotation: elevator 0, 1, 2, and so on. It ignores the state of the building completely. Its purpose is to show the cost of not thinking at all.

### 2. Nearest: `nearest`
Chooses the car physically closest to the caller. A car that would exceed its capacity gets a large penalty. It does not check whether the car is moving *away*, or how many stops it already has, so nearby cars collect long queues. That is why its P95 wait is the worst of the five.

### 3. SCANLook: `scan`
Models the classic elevator rule: continue in the current direction, then turn around. The score is the distance the car will really travel before reaching the caller, plus a small cost for each queued stop and a capacity penalty. It respects braking distance, so a car that can no longer stop in time is not treated as "on the way".

### 4. SmartDD: `smart_dd`
For each car, it **simulates the planned route twice**, with and without the new passenger, including acceleration, doors and boarding times. The score is the damage caused by the assignment:

$$\text{score} = \Delta_{\text{new}} + \alpha \cdot \Delta_{\text{existing}} + 120 \cdot \text{overflows} - 1.5 \cdot \text{shared stops}$$

- $\Delta_{\text{new}}$: total time of the new passenger.
- $\Delta_{\text{existing}}$: delay added to everyone already assigned to this car, with $\alpha = 0.65$.
- *Shared stops*: a bonus for grouping passengers who use the same floors.

The car with the lowest score wins.

### 5. OptimalDD: `optimal_dd`
Extends SmartDD with:

| Addition | Purpose |
|:---|:---|
| Waiting-age factor | Delaying someone who has already waited long costs up to twice as much |
| Load-dependent $\alpha$ and grouping | Under pressure, $\alpha$ drops (0.65 → 0.50) and the grouping bonus rises (2.5 s → 3.5 s) |
| Soft capacity cost | Avoids cars above 85% load before they overflow |
| Closing-door guard (4.5 s) | Avoids reopening doors on a car that is about to leave |
| Traffic detection | Recognizes morning and evening peaks from the last 60 seconds of calls |
| Zoning | In the morning peak, groups passengers going to nearby floors |
| Idle parking | Sends idle cars to the lobby in the morning and to upper floors in the evening |

## Results by situation

Mean total time in seconds, 10 seeds per cell. Bold marks the lowest value.

| Traffic profile | FCFS | Nearest | SCANLook | SmartDD | OptimalDD |
|:---|---:|---:|---:|---:|---:|
| Morning up-peak | 65.03 | 60.34 | 55.48 | 50.65 | **50.17** |
| Evening down-peak | 75.25 | 78.39 | 65.33 | **53.73** | 53.90 |
| Lunch two-way | 77.67 | 74.44 | 64.02 | **54.40** | 55.37 |
| Inter-floor random | 77.64 | 81.16 | 64.25 | 56.42 | **55.94** |
| Stress wave | 82.35 | 77.20 | 72.20 | **59.49** | 60.20 |

| Elevators | FCFS | Nearest | SCANLook | SmartDD | OptimalDD |
|:---|---:|---:|---:|---:|---:|
| 2 | 70.78 | 71.60 | 66.11 | **57.57** | 58.29 |
| 4 | 77.46 | 74.81 | 64.70 | 54.72 | **54.49** |
| 6 | 78.52 | 76.51 | 61.96 | **52.53** | 52.56 |

**Is the SmartDD / OptimalDD gap real?** No. Comparing the same 150 scenarios pair by pair, the average difference is 0.17 s with a 95% confidence interval of ±0.41 s, and OptimalDD is faster in only 67 of the 150. Both beat SCANLook in more than 140 of the 150, by about 9 ± 1 s.

## Choosing the parameters

We searched the settings with parameter sweeps: 45 SmartDD configurations on 2, 4, 6 and 8 elevators ([tune_smart_dd.py](../scripts/tune_smart_dd.py)) and a separate grid for OptimalDD ([tune_optimal_dd.py](../scripts/tune_optimal_dd.py)). For SmartDD, `alpha=1.0` with a 3 s grouping bonus was about 4% faster in large, saturated buildings but slower with 2 elevators, so we kept the balanced values shown above. Details are in the [archived tuning report](archive/M5_TUNING_REPORT.md).

## The ESP32 version

The firmware ([allocator_logic.cpp](../firmware/esp32_allocator/src/allocator_logic.cpp)) runs a **compact approximation** of OptimalDD. It uses the same cost terms, but estimates travel time with a formula instead of simulating the route, and never allocates memory dynamically. It is weaker than the full algorithm, especially under extreme load. See [CONCLUSIONS.md](CONCLUSIONS.md#4-esp32).

## Adding your own algorithm

Write a `.py` file with an `Allocator` subclass or a single `allocate(request, building)` function, then upload it in the web interface or pass it to the command line. A full example is in [sample_external_allocator.py](../examples/sample_external_allocator.py).

```python
from elevator_sim.allocators import Allocator

class RoundRobin(Allocator):
    name = "RoundRobin"

    def allocate(self, request, building) -> int:
        return request.id % len(building.elevators)
```

## Reproducing the numbers

```powershell
.\.venv\Scripts\python.exe scripts\benchmark_all_algorithms.py
```

The run is deterministic. It rewrites [all_algorithms_multiseed.csv](../reports/results/all_algorithms_multiseed.csv) and the chart above, and prints these tables.
