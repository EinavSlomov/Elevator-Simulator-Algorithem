# Live Demo Script (5 minutes)

## Before you start

1. Run `start_simulator.bat` once on the demo computer, so the installation is already done.
2. For the hardware part, power on the flashed ESP32 and connect the computer to its network ([setup guide](ESP32_HARDWARE.md)).

## 1. The 3D simulator (1.5 minutes)

1. Double-click [start_simulator.bat](../start_simulator.bat). The browser opens by itself.
2. In **Live Kiosk**, choose from `L0` to `F10`, 2 passengers, and press **Request Elevator**. Point out the immediate answer: *Go to Elevator #k*.
3. Press **Play**, raise the speed to `10x`, and show **Lobby View** and the option to follow one elevator.

## 2. Comparing the algorithms (1.5 minutes)

1. Under **Algorithms**, press **Run Benchmark & Save**. All five run on the same passengers.
2. On the default building the mean total times are: FCFS `103.40 s`, Nearest `95.26 s`, SCANLook `83.55 s`, SmartDD `67.06 s`, OptimalDD `68.70 s`.
3. Explain that this is one scenario. Over 150 scenarios SmartDD and OptimalDD are tied, and both are about 14% faster than SCANLook ([ALGORITHMS.md](ALGORITHMS.md)).

The same comparison from the command line, which also writes the Item 10 logs:

```powershell
.\.venv\Scripts\elevator-sim.exe --config configs/default_building.json --allocator all --out-log outputs/demo
```

Open one of the files in `outputs/demo/` and show the `CALL` rows (with the assigned elevator) and the `STOP` rows (boarded, alighted, dwell time).

## 3. An external algorithm (30 seconds)

In **Algorithms**, upload [sample_external_allocator.py](../examples/sample_external_allocator.py). It joins the list and can be selected or benchmarked like the built-in ones.

## 4. ESP32 (1.5 minutes)

1. In the ESP32 section under **Algorithms**, enter the address (`192.168.4.1`, port `80`) or choose Bluetooth, then press **Connect & Register ESP32**.
2. Play the simulation and show the response time and the hit counter rising.
3. Unplug the board. The status changes to *Fallback Mode*, SmartDD takes over and passengers are still served.

Without a board, step 1 shows the fallback directly.
