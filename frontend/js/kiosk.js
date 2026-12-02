export const ELEVATOR_COLORS = [
  "#38bdf8", // E0 sky cyan
  "#a855f7", // E1 purple
  "#22c55e", // E2 emerald
  "#f59e0b", // E3 amber
  "#ec4899", // E4 pink
  "#14b8a6", // E5 teal
  "#f97316", // E6 orange
  "#6366f1", // E7 indigo
];

export function getElevatorColor(elevatorId) {
  const idx = Math.abs(Number(elevatorId) || 0) % ELEVATOR_COLORS.length;
  return ELEVATOR_COLORS[idx];
}

export function formatFloorLabel(floor, lobbyFloor = 0) {
  if (floor < 0) {
    return `B${Math.abs(floor)} (${floor})`;
  }
  if (floor === lobbyFloor) {
    return `L${floor} (Lobby)`;
  }
  return `F${floor}`;
}

export function createKioskController({ onSendCommand }) {
  const srcSelect = document.getElementById("kiosk-src");
  const targetSelect = document.getElementById("kiosk-target");
  const paxSelect = document.getElementById("kiosk-pax");
  const swapBtn = document.getElementById("kiosk-swap-btn");
  const submitBtn = document.getElementById("kiosk-submit-btn");
  const banner = document.getElementById("kiosk-assignment-banner");
  const bannerMain = document.getElementById("kiosk-assignment-main");
  const bannerSub = document.getElementById("kiosk-assignment-sub");
  const errorEl = document.getElementById("kiosk-error-msg");

  let lastBuildingKey = "";

  function showError(message) {
    if (!message) {
      errorEl.textContent = "";
      errorEl.classList.add("hidden");
      return;
    }
    errorEl.textContent = message;
    errorEl.classList.remove("hidden");
  }

  function updateSubmitValidity() {
    const src = Number(srcSelect.value);
    const target = Number(targetSelect.value);
    const same = Number.isNaN(src) || Number.isNaN(target) || src === target;
    submitBtn.disabled = same;
    if (same && srcSelect.options.length > 1) {
      showError("Origin and destination floors must differ.");
    } else {
      showError("");
    }
  }

  function syncBuilding(building) {
    if (!building) {
      return;
    }
    const minFloor = Number(building.min_floor);
    const maxFloor = Number(building.max_floor);
    const lobbyFloor = Number(building.lobby_floor ?? 0);
    const capacity = Number(building.capacity_passengers ?? 10);
    const key = `${minFloor}:${maxFloor}:${lobbyFloor}:${capacity}`;
    if (key === lastBuildingKey) {
      return;
    }
    lastBuildingKey = key;

    const prevSrc = srcSelect.value;
    const prevTarget = targetSelect.value;

    srcSelect.innerHTML = "";
    targetSelect.innerHTML = "";
    for (let fl = maxFloor; fl >= minFloor; fl -= 1) {
      const label = formatFloorLabel(fl, lobbyFloor);
      const opt1 = document.createElement("option");
      opt1.value = String(fl);
      opt1.textContent = label;
      srcSelect.appendChild(opt1);

      const opt2 = document.createElement("option");
      opt2.value = String(fl);
      opt2.textContent = label;
      targetSelect.appendChild(opt2);
    }

    const inRange = (val) => {
      if (val === "") {
        return false;
      }
      const n = Number(val);
      return Number.isInteger(n) && n >= minFloor && n <= maxFloor;
    };

    srcSelect.value = inRange(prevSrc) ? prevSrc : String(lobbyFloor);
    const fallbackTarget = maxFloor !== lobbyFloor ? maxFloor : minFloor;
    targetSelect.value = inRange(prevTarget) ? prevTarget : String(fallbackTarget);
    if (srcSelect.value === targetSelect.value && maxFloor > minFloor) {
      targetSelect.value = String(srcSelect.value === String(maxFloor) ? minFloor : maxFloor);
    }

    const maxGroup = Math.max(1, Math.min(6, capacity));
    const prevPax = paxSelect.value;
    paxSelect.innerHTML = "";
    for (let p = 1; p <= maxGroup; p += 1) {
      const opt = document.createElement("option");
      opt.value = String(p);
      opt.textContent = p === 1 ? "1 Passenger" : `${p} Passengers`;
      paxSelect.appendChild(opt);
    }
    if (Number(prevPax) >= 1 && Number(prevPax) <= maxGroup) {
      paxSelect.value = prevPax;
    }

    updateSubmitValidity();
  }

  function showAssignment(payload) {
    const elevId = Number(payload.assigned_elevator_id);
    const color = getElevatorColor(elevId);
    banner.classList.remove("hidden");
    banner.style.borderColor = color;
    banner.style.boxShadow = `0 0 20px ${color}44`;
    bannerMain.textContent = `Assigned: Go to Elevator #${elevId}`;
    bannerMain.style.color = color;
    const pax = Number(payload.passenger_count || 1);
    const paxText = pax === 1 ? "1 passenger" : `${pax} passengers`;
    bannerSub.textContent = `Request #${payload.request_id} | Floor ${payload.src} \u2192 ${payload.target} (${paxText})`;
    showError("");
  }

  srcSelect.addEventListener("change", updateSubmitValidity);
  targetSelect.addEventListener("change", updateSubmitValidity);

  swapBtn.addEventListener("click", () => {
    const tmp = srcSelect.value;
    srcSelect.value = targetSelect.value;
    targetSelect.value = tmp;
    updateSubmitValidity();
  });

  submitBtn.addEventListener("click", () => {
    const src = Number(srcSelect.value);
    const target = Number(targetSelect.value);
    const passengerCount = Number(paxSelect.value) || 1;
    if (src === target) {
      showError("Origin and destination floors must differ.");
      return;
    }
    const ok = onSendCommand({
      cmd: "kiosk_call",
      src,
      target,
      passenger_count: passengerCount,
    });
    if (!ok) {
      showError("WebSocket is not connected yet.");
    }
  });

  return {
    syncBuilding,
    showAssignment,
    showError,
  };
}
