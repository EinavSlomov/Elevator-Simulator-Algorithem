import { createKioskController, getElevatorColor } from "/js/kiosk.js";
import { createScoreboardController } from "/js/scoreboard.js";

const BASE_DOORS_CFG = {
  open_time_s: 1.5,
  close_time_s: 1.8,
  min_dwell_s: 2.0,
  boarding_time_per_person_s: 0.8,
  alighting_time_per_person_s: 0.6,
  close_extra_per_person_s: 0.25,
  max_door_reopens: 5,
};

const BASE_SIM_CFG = {
  dt_s: 0.05,
  drain_timeout_s: 600.0,
  allocator_timeout_ms: 50.0,
};

const BASE_TRAFFIC_CFG = {
  avg_passenger_weight_kg: 75.0,
  weight_std_kg: 12.0,
  group_arrival_probability: 0.25,
  max_group_size: 4,
  scale_with_elevators: true,
};

const CANONICAL_PRESETS = {
  default: {
    schema_version: "1.0",
    building: { name: "Ariel Smart Tower", min_floor: 0, max_floor: 14, floor_height_m: 3.5, lobby_floor: 0 },
    elevators: { count: 4, capacity_passengers: 10, capacity_kg: 800.0, max_speed_mps: 2.5, acceleration_mps2: 1.0, initial_floors: [0, 0, 7, 14] },
    doors: { ...BASE_DOORS_CFG },
    simulation: { ...BASE_SIM_CFG, random_seed: 42 },
    traffic: { ...BASE_TRAFFIC_CFG, profile: "stress_wave", difficulty: "heavy", duration_s: 300.0 },
  },
  small: {
    schema_version: "1.0",
    building: { name: "Small Stress Tower", min_floor: 0, max_floor: 9, floor_height_m: 3.5, lobby_floor: 0 },
    elevators: { count: 2, capacity_passengers: 10, capacity_kg: 800.0, max_speed_mps: 2.5, acceleration_mps2: 1.0, initial_floors: [0, 9] },
    doors: { ...BASE_DOORS_CFG },
    simulation: { ...BASE_SIM_CFG, random_seed: 101 },
    traffic: { ...BASE_TRAFFIC_CFG, profile: "stress_wave", difficulty: "normal", duration_s: 180.0 },
  },
  heavy: {
    schema_version: "1.0",
    building: { name: "Heavy Stress Tower", min_floor: -2, max_floor: 20, floor_height_m: 3.5, lobby_floor: 0 },
    elevators: { count: 6, capacity_passengers: 12, capacity_kg: 960.0, max_speed_mps: 2.5, acceleration_mps2: 1.0, initial_floors: null },
    doors: { ...BASE_DOORS_CFG },
    simulation: { ...BASE_SIM_CFG, random_seed: 2026 },
    traffic: { ...BASE_TRAFFIC_CFG, profile: "stress_wave", difficulty: "extreme", duration_s: 300.0 },
  },
};

const DIR_GLYPHS = { 1: "\u2191", "-1": "\u2193", 0: "\u2022" };

function buildWsUrl() {
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${window.location.host}/ws/sim`;
}

async function parseError(resp) {
  try {
    const body = await resp.json();
    if (body && typeof body.detail === "string") {
      return body.detail;
    }
    return JSON.stringify(body);
  } catch {
    return `${resp.status} ${resp.statusText}`;
  }
}

function initApp() {
  const wsDot = document.getElementById("ws-status-dot");
  const buildingSubtitle = document.getElementById("building-subtitle");
  const simClock = document.getElementById("sim-clock");
  const finishedBadge = document.getElementById("sim-finished-badge");
  const activeAllocatorBadge = document.getElementById("badge-active-allocator");
  const toastBanner = document.getElementById("toast-banner");
  const scenePlaceholder = document.getElementById("scene-placeholder");
  const scenePlaceholderMsg = document.getElementById("scene-placeholder-msg");
  const simCanvas = document.getElementById("sim-canvas");

  const playPauseBtn = document.getElementById("btn-play-pause");
  const stepBtn = document.getElementById("btn-step");
  const speedSelect = document.getElementById("select-speed");
  const resetSimBtn = document.getElementById("btn-reset-sim");
  const resetCameraBtn = document.getElementById("btn-reset-camera");
  const followSelect = document.getElementById("select-follow-elevator");

  const drawerLeft = document.getElementById("drawer-left");
  const drawerRight = document.getElementById("drawer-right");
  const collapseLeftBtn = document.getElementById("btn-collapse-left");
  const collapseRightBtn = document.getElementById("btn-collapse-right");
  const toggleLeftBtn = document.getElementById("btn-toggle-left");
  const toggleRightBtn = document.getElementById("btn-toggle-right");

  const cfgMinFloor = document.getElementById("cfg-min-floor");
  const cfgMaxFloor = document.getElementById("cfg-max-floor");
  const cfgElevCount = document.getElementById("cfg-elev-count");
  const cfgCapacity = document.getElementById("cfg-capacity");
  const cfgSimName = document.getElementById("cfg-sim-name");
  const cfgProfile = document.getElementById("cfg-profile");
  const cfgDifficulty = document.getElementById("cfg-difficulty");
  const cfgDuration = document.getElementById("cfg-duration");
  const cfgSeed = document.getElementById("cfg-seed");
  const cfgJsonEditor = document.getElementById("config-json-editor");
  const applyConfigBtn = document.getElementById("btn-apply-config");
  const regenerateBtn = document.getElementById("btn-regenerate-only");
  const requestsFileInput = document.getElementById("requests-file-input");
  const uploadRequestsBtn = document.getElementById("btn-upload-requests");
  const requestsStatus = document.getElementById("requests-status");
  const requestsCountBadge = document.getElementById("requests-count-badge");
  const configErrorBox = document.getElementById("config-error-box");

  const metricServed = document.getElementById("metric-served");
  const metricWaiting = document.getElementById("metric-waiting");
  const metricAvgTotal = document.getElementById("metric-avg-total");
  const metricWait = document.getElementById("metric-wait");
  const metricP95Wait = document.getElementById("metric-p95-wait");
  const metricEmptyDist = document.getElementById("metric-empty-dist");
  const metricReopens = document.getElementById("metric-reopens");
  const metricOverflows = document.getElementById("metric-overflows");
  const hudProgressPct = document.getElementById("hud-progress-pct");
  const fleetStatusList = document.getElementById("fleet-status-list");
  const eventTicker = document.getElementById("event-ticker");
  const requestsFileName = document.getElementById("requests-file-name");
  const downloadBundleBtn = document.getElementById("btn-download-bundle");
  const bundleSimLabel = document.getElementById("bundle-sim-label");

  const PRESET_SIM_NAMES = {
    small: "Sim - Small (2E)",
    default: "Sim - Default (4E)",
    heavy: "Sim - Heavy (6E)",
  };

  function slugifySimName(name) {
    return (name || "simulation_run").trim().replace(/[^a-zA-Z0-9_-]+/g, "_").replace(/^_+|_+$/g, "") || "simulation_run";
  }

  function syncBundleLink() {
    const simName = (cfgSimName && cfgSimName.value.trim()) || "Sim 1 - Default Tower";
    const slug = slugifySimName(simName);
    if (downloadBundleBtn) {
      downloadBundleBtn.href = `/api/export/bundle?name=${encodeURIComponent(simName)}`;
      downloadBundleBtn.download = `${slug}_bundle.zip`;
    }
    if (bundleSimLabel) {
      bundleSimLabel.textContent = simName;
    }
  }

  if (cfgSimName) {
    cfgSimName.addEventListener("input", syncBundleLink);
    syncBundleLink();
  }

  let ws = null;
  let reconnectDelayMs = 500;
  let toastTimer = null;
  let currentConfig = null;
  let lastIsPlaying = false;
  let lastElevCount = -1;
  let scene3d = null;
  let latestFrame = null;

  function showToast(message) {
    if (!message) {
      return;
    }
    toastBanner.textContent = message;
    toastBanner.classList.remove("hidden");
    if (toastTimer) {
      window.clearTimeout(toastTimer);
    }
    toastTimer = window.setTimeout(() => {
      toastBanner.classList.add("hidden");
    }, 4500);
  }

  function setConfigError(message) {
    if (!message) {
      configErrorBox.textContent = "";
      configErrorBox.classList.add("hidden");
      return;
    }
    configErrorBox.textContent = message;
    configErrorBox.classList.remove("hidden");
  }

  function sendWsCommand(payload) {
    if (!ws || ws.readyState !== WebSocket.OPEN) {
      return false;
    }
    ws.send(JSON.stringify(payload));
    return true;
  }

  const kiosk = createKioskController({ onSendCommand: sendWsCommand });
  const scoreboard = createScoreboardController({
    onAllocatorChanged: (info) => {
      activeAllocatorBadge.textContent = `${info.name}`;
    },
    onNotifyError: showToast,
    getRunContext: () => ({
      simName: (cfgSimName && cfgSimName.value.trim()) || "Sim 1 - Default Tower",
      scenarioProfile: currentConfig
        ? `${currentConfig.traffic?.profile || "stress_wave"} (${currentConfig.traffic?.difficulty || "heavy"}, ${currentConfig.elevators?.count || 4}E)`
        : `${cfgProfile.value} (${cfgDifficulty.value}, ${cfgElevCount.value}E)`,
      currentConfig: currentConfig ? structuredClone(currentConfig) : null,
    }),
    presets: CANONICAL_PRESETS,
    presetNames: PRESET_SIM_NAMES,
    onConfigRestored: (cfg) => {
      if (cfg) {
        populateConfigControls(cfg);
      }
    },
  });

  function populateConfigControls(cfg) {
    currentConfig = structuredClone(cfg);
    cfgMinFloor.value = String(cfg.building.min_floor);
    cfgMaxFloor.value = String(cfg.building.max_floor);
    cfgElevCount.value = String(cfg.elevators.count);
    if (cfgCapacity) {
      cfgCapacity.value = String(cfg.elevators.capacity_passengers);
    }
    cfgProfile.value = cfg.traffic.profile;
    cfgDifficulty.value = cfg.traffic.difficulty;
    cfgDuration.value = String(cfg.traffic.duration_s);
    cfgSeed.value = String(cfg.simulation.random_seed);
    cfgJsonEditor.value = JSON.stringify(cfg, null, 2);
  }

  function readQuickFieldsIntoConfig() {
    let base = currentConfig ? structuredClone(currentConfig) : {};
    try {
      const parsedEditor = JSON.parse(cfgJsonEditor.value);
      if (parsedEditor && typeof parsedEditor === "object") {
        base = parsedEditor;
      }
    } catch {
      // Keep base config if editor was not edited or invalid JSON; POST error surfaces cleanly below.
    }

    const nextElevCount = Number(cfgElevCount.value);
    const prevCount = base.elevators?.count;
    base.building = {
      ...(base.building || {}),
      min_floor: Number(cfgMinFloor.value),
      max_floor: Number(cfgMaxFloor.value),
    };
    base.elevators = {
      ...(base.elevators || {}),
      count: nextElevCount,
      capacity_passengers: cfgCapacity
        ? Number(cfgCapacity.value)
        : base.elevators?.capacity_passengers,
    };
    if (prevCount !== nextElevCount) {
      base.elevators.initial_floors = null;
    }
    base.simulation = {
      ...(base.simulation || {}),
      random_seed: Number(cfgSeed.value),
    };
    base.traffic = {
      ...(base.traffic || {}),
      profile: cfgProfile.value,
      difficulty: cfgDifficulty.value,
      duration_s: Number(cfgDuration.value),
    };
    return base;
  }

  function syncJsonFromQuickFields() {
    if (!currentConfig) {
      return;
    }
    const updated = readQuickFieldsIntoConfig();
    cfgJsonEditor.value = JSON.stringify(updated, null, 2);
  }

  [
    cfgMinFloor,
    cfgMaxFloor,
    cfgElevCount,
    cfgCapacity,
    cfgProfile,
    cfgDifficulty,
    cfgDuration,
    cfgSeed,
  ]
    .filter(Boolean)
    .forEach((el) => {
      el.addEventListener("change", syncJsonFromQuickFields);
    });

  function syncFollowDropdown(elevCount) {
    if (elevCount === lastElevCount) {
      return;
    }
    lastElevCount = elevCount;
    const prev = followSelect.value;
    followSelect.innerHTML =
      '<option value="">Overview (Free)</option><option value="lobby">Lobby View</option>';
    for (let id = 0; id < elevCount; id += 1) {
      const opt = document.createElement("option");
      opt.value = String(id);
      opt.textContent = `Follow E#${id}`;
      followSelect.appendChild(opt);
    }
    if (prev === "lobby" || (prev !== "" && Number(prev) >= 0 && Number(prev) < elevCount)) {
      followSelect.value = prev;
    }
  }

  function renderFleetStatus(elevators, floorHeightM) {
    fleetStatusList.innerHTML = "";
    for (const elev of elevators) {
      const row = document.createElement("div");
      row.className = "fleet-row";

      const dot = document.createElement("span");
      dot.className = "fleet-dot";
      dot.style.background = getElevatorColor(elev.id);

      const floorApprox = (elev.position_m / (floorHeightM || 3.5)).toFixed(1);
      const dir = DIR_GLYPHS[String(elev.direction)] || "\u2022";
      const stateLabel = elev.door_obstructed ? "OBSTRUCTED" : elev.state;
      const queueText = elev.stop_queue.length > 0 ? `[${elev.stop_queue.join(",")}]` : "[]";

      const mid = document.createElement("span");
      mid.className = "fleet-state";
      mid.textContent = `E${elev.id} F${floorApprox} ${dir} ${stateLabel} ${queueText}`;

      const load = document.createElement("span");
      load.textContent = `${elev.passenger_count}/${elev.capacity_passengers}`;
      if (elev.passenger_count >= elev.capacity_passengers) {
        load.style.color = "#f87171";
      }

      row.append(dot, mid, load);
      fleetStatusList.appendChild(row);
    }
  }

  function renderEvents(events) {
    eventTicker.innerHTML = "";
    const recent = [...(events || [])].reverse().slice(0, 12);
    for (const ev of recent) {
      const li = document.createElement("li");
      li.className = "event-item";
      if (ev.elevator_id !== null && ev.elevator_id !== undefined) {
        li.style.borderLeftColor = getElevatorColor(ev.elevator_id);
      }
      const tVal = typeof ev.t === "number" ? ev.t.toFixed(1) : "0.0";
      li.textContent = `[${tVal}s] ${ev.text || ev.type}`;
      eventTicker.appendChild(li);
    }
  }

  function handleIncomingFrame(frame) {
    latestFrame = frame;
    lastIsPlaying = Boolean(frame.is_playing);

    simClock.textContent = `t = ${Number(frame.t || 0).toFixed(2)}s`;
    playPauseBtn.textContent = lastIsPlaying ? "Pause" : "Play";
    finishedBadge.classList.toggle("hidden", !frame.is_finished);

    const speedStr = String(Number(frame.speed || 1));
    if (Array.from(speedSelect.options).some((o) => o.value === speedStr)) {
      speedSelect.value = speedStr;
    }

    if (frame.building) {
      const cap = frame.building.capacity_passengers ?? "-";
      buildingSubtitle.textContent = `${frame.building.name} | F${frame.building.min_floor}..${frame.building.max_floor} | ${frame.building.elevator_count}E | Cap ${cap}`;
      kiosk.syncBuilding(frame.building);
      syncFollowDropdown(frame.building.elevator_count);
    }

    if (frame.active_allocator) {
      activeAllocatorBadge.textContent = frame.active_allocator.name;
    }
    if (frame.active_allocator_id) {
      scoreboard.syncActiveId(frame.active_allocator_id);
    }
    if (typeof scoreboard.updateHardwareTelemetry === "function") {
      scoreboard.updateHardwareTelemetry(frame.hardware_telemetry || null);
    }

    if (frame.last_error) {
      showToast(frame.last_error);
    }

    const m = frame.metrics || {};
    const total = Number(m.total || 0);
    const completed = Number(m.completed || 0);
    const waiting = Array.isArray(frame.waiting_requests) ? frame.waiting_requests.length : 0;
    const pct = total > 0 ? Math.round((completed / total) * 100) : 0;

    requestsCountBadge.textContent = `${total} reqs`;
    hudProgressPct.textContent = `${pct}%`;
    metricServed.textContent = `${completed} / ${total}`;
    metricWaiting.textContent = String(waiting);
    metricAvgTotal.textContent = `${Number(m.avg_total_s || 0).toFixed(2)}s`;
    metricWait.textContent = `${Number(m.avg_wait_s || 0).toFixed(2)}s`;
    if (metricP95Wait) {
      metricP95Wait.textContent = `${Number(m.p95_wait_s || 0).toFixed(2)}s`;
    }
    if (metricEmptyDist) {
      metricEmptyDist.textContent = `${Number(m.empty_distance_m || 0).toFixed(1)}m`;
    }
    metricReopens.textContent = String(Number(m.door_reopens || 0));
    metricOverflows.textContent = String(Number(m.overflows || 0));

    renderFleetStatus(frame.elevators || [], frame.building?.floor_height_m);
    renderEvents(frame.recent_events || []);

    if (scene3d) {
      scene3d.updateFrame(frame);
    } else if (scenePlaceholderMsg) {
      scenePlaceholderMsg.textContent = `Connected (t = ${Number(frame.t || 0).toFixed(2)}s, ${total} requests). Loading 3D cutaway...`;
    }
  }

  function connectWebSocket() {
    if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) {
      return;
    }
    ws = new WebSocket(buildWsUrl());

    ws.addEventListener("open", () => {
      reconnectDelayMs = 500;
      wsDot.classList.remove("disconnected");
      wsDot.classList.add("connected");
    });

    ws.addEventListener("message", (event) => {
      let msg = null;
      try {
        msg = JSON.parse(event.data);
      } catch {
        return;
      }
      if (msg.type === "frame") {
        handleIncomingFrame(msg);
      } else if (msg.type === "kiosk_assignment") {
        kiosk.showAssignment(msg);
      } else if (msg.type === "error") {
        showToast(msg.message || "WebSocket command error");
      }
    });

    ws.addEventListener("close", () => {
      wsDot.classList.remove("connected");
      wsDot.classList.add("disconnected");
      window.setTimeout(connectWebSocket, reconnectDelayMs);
      reconnectDelayMs = Math.min(3000, Math.round(reconnectDelayMs * 1.5));
    });
  }

  // Toolbar controls
  playPauseBtn.addEventListener("click", () => {
    sendWsCommand({ cmd: lastIsPlaying ? "pause" : "play" });
  });
  stepBtn.addEventListener("click", () => {
    sendWsCommand({ cmd: "step" });
  });
  speedSelect.addEventListener("change", () => {
    sendWsCommand({ cmd: "set_speed", speed: Number(speedSelect.value) });
  });
  resetSimBtn.addEventListener("click", () => {
    sendWsCommand({ cmd: "reset" });
  });

  resetCameraBtn.addEventListener("click", () => {
    followSelect.value = "";
    if (scene3d && typeof scene3d.resetCamera === "function") {
      scene3d.resetCamera();
    }
  });
  followSelect.addEventListener("change", () => {
    const val = followSelect.value;
    if (!scene3d) {
      return;
    }
    if (val === "lobby" && typeof scene3d.setLobbyView === "function") {
      scene3d.setLobbyView();
    } else if (typeof scene3d.followElevator === "function") {
      scene3d.followElevator(val === "" ? null : Number(val));
    }
  });

  // Keep drawers cleanly below top toolbar even when toolbar wraps on narrower viewports
  const topToolbar = document.getElementById("top-toolbar");
  const syncDrawerTopOffset = () => {
    if (!topToolbar) {
      return;
    }
    const bottom = Math.ceil(topToolbar.getBoundingClientRect().bottom);
    document.documentElement.style.setProperty("--drawer-top", `${bottom + 8}px`);
  };
  if (topToolbar) {
    syncDrawerTopOffset();
    if (typeof ResizeObserver === "function") {
      new ResizeObserver(syncDrawerTopOffset).observe(topToolbar);
    }
    window.addEventListener("resize", syncDrawerTopOffset);
  }

  // Drawer toggles
  collapseLeftBtn.addEventListener("click", () => drawerLeft.classList.add("collapsed"));
  collapseRightBtn.addEventListener("click", () => drawerRight.classList.add("collapsed"));
  toggleLeftBtn.addEventListener("click", () => drawerLeft.classList.toggle("collapsed"));
  toggleRightBtn.addEventListener("click", () => drawerRight.classList.toggle("collapsed"));

  // Horizontal drawer resizing via inner edge handles
  document.querySelectorAll(".drawer-resizer").forEach((handle) => {
    handle.addEventListener("pointerdown", (ev) => {
      const side = handle.dataset.resize;
      const targetDrawer = side === "left" ? drawerLeft : drawerRight;
      if (!targetDrawer) {
        return;
      }
      ev.preventDefault();
      handle.classList.add("dragging");
      const startX = ev.clientX;
      const startWidth = targetDrawer.getBoundingClientRect().width;
      const minW = 260;
      const maxW = Math.max(320, Math.min(640, window.innerWidth - 120));

      const onMove = (moveEv) => {
        const dx = moveEv.clientX - startX;
        const nextW = side === "left" ? startWidth + dx : startWidth - dx;
        const clamped = Math.max(minW, Math.min(maxW, nextW));
        targetDrawer.style.width = `${Math.round(clamped)}px`;
      };

      const onUp = () => {
        handle.classList.remove("dragging");
        window.removeEventListener("pointermove", onMove);
        window.removeEventListener("pointerup", onUp);
      };

      window.addEventListener("pointermove", onMove);
      window.addEventListener("pointerup", onUp);
    });
  });

  // Tab switching inside drawers
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const drawer = btn.dataset.drawer;
      const tab = btn.dataset.tab;
      if (!drawer || !tab) {
        return;
      }
      document.querySelectorAll(`.tab-btn[data-drawer="${drawer}"]`).forEach((b) => {
        const active = b.dataset.tab === tab;
        b.classList.toggle("active", active);
        b.setAttribute("aria-selected", active ? "true" : "false");
      });
      document.querySelectorAll(`.tab-pane[data-drawer="${drawer}"]`).forEach((pane) => {
        pane.classList.toggle("active", pane.dataset.tabPane === tab);
      });
    });
  });

  // Custom file picker label sync
  if (requestsFileInput && requestsFileName) {
    requestsFileInput.addEventListener("change", () => {
      const f = requestsFileInput.files && requestsFileInput.files[0];
      requestsFileName.textContent = f ? f.name : "No file selected";
    });
  }

  // Config & traffic actions
  async function applyConfigPayload(payload) {
    setConfigError("");
    applyConfigBtn.disabled = true;
    try {
      const resp = await fetch("/api/config", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (!resp.ok) {
        throw new Error(await parseError(resp));
      }
      const saved = await resp.json();
      populateConfigControls(saved);
      requestsStatus.textContent = "Config updated and new traffic generated.";
    } catch (err) {
      setConfigError(String(err.message || err));
    } finally {
      applyConfigBtn.disabled = false;
    }
  }

  document.querySelectorAll(".preset-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const key = btn.dataset.preset;
      const preset = CANONICAL_PRESETS[key];
      if (!preset) {
        return;
      }
      const nextCfg = structuredClone(preset);
      if (cfgSimName && PRESET_SIM_NAMES[key]) {
        cfgSimName.value = PRESET_SIM_NAMES[key];
        syncBundleLink();
      }
      populateConfigControls(nextCfg);
      await applyConfigPayload(nextCfg);
    });
  });

  applyConfigBtn.addEventListener("click", async () => {
    let payload;
    try {
      payload = JSON.parse(cfgJsonEditor.value);
    } catch (err) {
      setConfigError(`Invalid JSON: ${err.message}`);
      return;
    }
    await applyConfigPayload(payload);
  });

  regenerateBtn.addEventListener("click", async () => {
    setConfigError("");
    regenerateBtn.disabled = true;
    try {
      const resp = await fetch("/api/generate", { method: "POST" });
      if (!resp.ok) {
        throw new Error(await parseError(resp));
      }
      const gen = await resp.json();
      requestsStatus.textContent = `Generated ${gen.request_count} requests (hash ${gen.config_hash.slice(0, 8)}).`;
    } catch (err) {
      setConfigError(String(err.message || err));
    } finally {
      regenerateBtn.disabled = false;
    }
  });

  uploadRequestsBtn.addEventListener("click", async () => {
    const file = requestsFileInput.files && requestsFileInput.files[0];
    if (!file) {
      setConfigError("Choose a .csv or .json request file first.");
      return;
    }
    setConfigError("");
    uploadRequestsBtn.disabled = true;
    try {
      const formData = new FormData();
      formData.append("file", file);
      const resp = await fetch("/api/requests/upload", {
        method: "POST",
        body: formData,
      });
      if (!resp.ok) {
        throw new Error(await parseError(resp));
      }
      const gen = await resp.json();
      requestsStatus.textContent = `Loaded ${gen.request_count} uploaded requests from ${file.name}.`;
      requestsFileInput.value = "";
      if (requestsFileName) {
        requestsFileName.textContent = "No file selected";
      }
    } catch (err) {
      setConfigError(String(err.message || err));
    } finally {
      uploadRequestsBtn.disabled = false;
    }
  });

  // Load optional Phase 5 3D renderer cleanly if available
  import("/js/scene3d.js")
    .then((mod) => {
      if (mod && typeof mod.createElevatorScene3D === "function") {
        scene3d = mod.createElevatorScene3D(simCanvas);
        scenePlaceholder.classList.add("hidden");
        if (latestFrame) {
          scene3d.updateFrame(latestFrame);
        }
      }
    })
    .catch(() => {
      if (scenePlaceholderMsg) {
        scenePlaceholderMsg.textContent =
          "UI shell connected. 3D scene renderer (/js/scene3d.js) pending Phase 5.";
      }
    });

  // Bootstrap config, allocators, and live WS
  fetch("/api/config")
    .then((r) => (r.ok ? r.json() : Promise.reject(new Error("Failed to load config"))))
    .then(populateConfigControls)
    .catch((err) => showToast(String(err.message || err)));

  scoreboard.refreshAllocators().catch((err) => showToast(String(err.message || err)));
  connectWebSocket();
}

window.addEventListener("DOMContentLoaded", initApp);
