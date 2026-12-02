import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { ELEVATOR_COLORS, getElevatorColor } from "/js/kiosk.js";

const SHAFT_SPACING_M = 3.6;
const CABIN_WIDTH_M = 2.35;
const CABIN_DEPTH_M = 2.35;
const DIR_ARROW = { 1: "\u2191", "-1": "\u2193", 0: "\u2022" };

function disposeObjectTree(root) {
  root.traverse((obj) => {
    if (obj.geometry && !obj.userData.sharedGeometry) {
      obj.geometry.dispose();
    }
    if (obj.material) {
      const mats = Array.isArray(obj.material) ? obj.material : [obj.material];
      for (const mat of mats) {
        if (!mat || mat.userData?.sharedMaterial) {
          continue;
        }
        if (mat.map) {
          mat.map.dispose();
        }
        mat.dispose();
      }
    }
  });
}

function makeFloorBadgeSprite(floor, lobbyFloor, minFloor) {
  const canvas = document.createElement("canvas");
  canvas.width = 192;
  canvas.height = 72;
  const ctx = canvas.getContext("2d");

  const isLobby = floor === lobbyFloor;
  const isBasement = floor < 0;
  ctx.fillStyle = isLobby
    ? "rgba(14, 165, 233, 0.9)"
    : isBasement
      ? "rgba(51, 65, 85, 0.9)"
      : "rgba(15, 23, 42, 0.85)";
  ctx.strokeStyle = isLobby ? "#7dd3fc" : "rgba(148, 163, 184, 0.45)";
  ctx.lineWidth = 3;
  ctx.beginPath();
  ctx.roundRect(4, 4, canvas.width - 8, canvas.height - 8, 12);
  ctx.fill();
  ctx.stroke();

  const label = isLobby
    ? `L${floor}`
    : floor < 0
      ? `B${Math.abs(floor)}`
      : `F${floor}`;
  ctx.fillStyle = "#f8fafc";
  ctx.font = "700 32px Inter, Segoe UI, sans-serif";
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillText(label, canvas.width / 2, canvas.height / 2 + (floor === minFloor ? 0 : 1));

  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  const mat = new THREE.SpriteMaterial({ map: tex, transparent: true, depthWrite: false });
  const sprite = new THREE.Sprite(mat);
  sprite.scale.set(2.2, 0.82, 1);
  return sprite;
}

function updateCabinBadgeCanvas(canvas, elevState, colorHex) {
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, canvas.width, canvas.height);

  ctx.fillStyle = "rgba(9, 13, 22, 0.88)";
  ctx.strokeStyle = colorHex;
  ctx.lineWidth = 4;
  ctx.beginPath();
  ctx.roundRect(4, 4, canvas.width - 8, canvas.height - 8, 14);
  ctx.fill();
  ctx.stroke();

  const arrow = DIR_ARROW[String(elevState.direction)] || "\u2022";
  const text = `E${elevState.id}  ${elevState.passenger_count}/${elevState.capacity_passengers} ${arrow}`;
  ctx.fillStyle = "#f8fafc";
  ctx.font = "700 30px JetBrains Mono, Consolas, monospace";
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillText(text, canvas.width / 2, canvas.height / 2);
}

function getStatusAccentColor(elev) {
  if (elev.door_obstructed) {
    return 0xf97316;
  }
  if (elev.passenger_count >= elev.capacity_passengers) {
    return 0xef4444;
  }
  if (elev.state === "BOARDING" || elev.state === "DOORS_OPENING") {
    return 0x22c55e;
  }
  if (elev.state === "DOORS_CLOSING") {
    return 0xeab308;
  }
  if (
    elev.state === "ACCELERATING" ||
    elev.state === "CRUISING" ||
    elev.state === "DECELERATING"
  ) {
    return 0x38bdf8;
  }
  return 0x64748b;
}

export function createElevatorScene3D(canvas) {
  const renderer = new THREE.WebGLRenderer({
    canvas,
    antialias: true,
    powerPreference: "high-performance",
  });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.setSize(window.innerWidth, window.innerHeight, false);

  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0xeef2f7);
  scene.fog = new THREE.FogExp2(0xeef2f7, 0.0042);

  const camera = new THREE.PerspectiveCamera(
    45,
    Math.max(1, window.innerWidth) / Math.max(1, window.innerHeight),
    0.2,
    400,
  );
  camera.position.set(18, 26, 36);

  const controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;
  controls.dampingFactor = 0.08;
  controls.enablePan = true;
  controls.screenSpacePanning = true;
  controls.panSpeed = 1.1;
  controls.minDistance = 5;
  controls.maxDistance = 320;
  controls.target.set(0, 20, 0);

  // Clean architectural studio lighting
  const ambientLight = new THREE.AmbientLight(0xffffff, 0.95);
  const hemiLight = new THREE.HemisphereLight(0xffffff, 0xcbd5e1, 0.9);
  const keyLight = new THREE.DirectionalLight(0xffffff, 1.15);
  keyLight.position.set(24, 52, 34);
  const rimLight = new THREE.DirectionalLight(0x93c5fd, 0.4);
  rimLight.position.set(-28, 18, -22);
  scene.add(ambientLight, hemiLight, keyLight, rimLight);

  // Scene hierarchy
  const buildingGroup = new THREE.Group();
  const waitingGroup = new THREE.Group();
  const alightingGroup = new THREE.Group();
  scene.add(buildingGroup, waitingGroup, alightingGroup);

  // Shared pooled geometries/materials for 3D passengers
  const sharedBodyGeo = new THREE.CylinderGeometry(0.14, 0.16, 0.72, 10);
  sharedBodyGeo.userData.sharedGeometry = true;
  const sharedHeadGeo = new THREE.SphereGeometry(0.13, 10, 10);
  sharedHeadGeo.userData.sharedGeometry = true;

  const paxMaterials = ELEVATOR_COLORS.map((hex) => {
    const mat = new THREE.MeshStandardMaterial({
      color: new THREE.Color(hex),
      emissive: new THREE.Color(hex),
      emissiveIntensity: 0.22,
      roughness: 0.4,
      metalness: 0.1,
    });
    mat.userData.sharedMaterial = true;
    return mat;
  });

  const headMaterial = new THREE.MeshStandardMaterial({
    color: 0x334155,
    roughness: 0.45,
  });
  headMaterial.userData.sharedMaterial = true;

  function createPassengerFigure(elevId) {
    const g = new THREE.Group();
    const mat = paxMaterials[Math.abs(Number(elevId) || 0) % paxMaterials.length];
    const body = new THREE.Mesh(sharedBodyGeo, mat);
    body.position.y = 0.36;
    const head = new THREE.Mesh(sharedHeadGeo, headMaterial);
    head.position.y = 0.86;
    g.add(body, head);
    return g;
  }

  const waitingPool = [];
  let activeWaitingCount = 0;

  function acquireWaitingFigure(elevId) {
    const mat = paxMaterials[Math.abs(Number(elevId) || 0) % paxMaterials.length];
    if (activeWaitingCount < waitingPool.length) {
      const fig = waitingPool[activeWaitingCount];
      fig.children[0].material = mat;
      fig.visible = true;
      activeWaitingCount += 1;
      return fig;
    }
    const fig = createPassengerFigure(elevId);
    waitingPool.push(fig);
    waitingGroup.add(fig);
    activeWaitingCount += 1;
    return fig;
  }

  const activeAlighting = [];

  let buildingKey = "";
  let buildingMeta = null;
  let elevatorRigs = [];
  let followElevId = null;
  let cameraTransition = null;
  let lastFrame = null;

  const pressedKeys = new Set();
  const keyTempVec = new THREE.Vector3();
  const rightVec = new THREE.Vector3();

  controls.addEventListener("start", () => {
    cameraTransition = null;
  });

  function shaftX(id, elevCount) {
    return (id - (elevCount - 1) / 2) * SHAFT_SPACING_M;
  }

  function rebuildBuilding(meta) {
    disposeObjectTree(buildingGroup);
    buildingGroup.clear();
    elevatorRigs = [];
    buildingMeta = meta;

    const minFloor = Number(meta.min_floor);
    const maxFloor = Number(meta.max_floor);
    const lobbyFloor = Number(meta.lobby_floor ?? 0);
    const floorHeight = Number(meta.floor_height_m ?? 3.5);
    const elevCount = Number(meta.elevator_count ?? 4);
    const cabinHeight = Math.min(2.75, floorHeight * 0.82);

    const spanWidth = Math.max(8, elevCount * SHAFT_SPACING_M + 8.5);
    const minY = minFloor * floorHeight;
    const maxY = (maxFloor + 1) * floorHeight;
    const totalHeight = Math.max(floorHeight, maxY - minY);

    // Subtle ground grid at minFloor
    const gridHelper = new THREE.GridHelper(
      Math.max(40, spanWidth * 2.5),
      28,
      0x1e293b,
      0x0f172a,
    );
    gridHelper.position.set(0, minY - 0.14, 1.2);
    buildingGroup.add(gridHelper);

    // Floor slabs + floor label sprites
    const slabGeo = new THREE.BoxGeometry(spanWidth, 0.1, 7.6);
    const slabMatNormal = new THREE.MeshStandardMaterial({
      color: 0x1e293b,
      transparent: true,
      opacity: 0.42,
      roughness: 0.8,
    });
    const slabMatLobby = new THREE.MeshStandardMaterial({
      color: 0x0369a1,
      emissive: 0x0284c7,
      emissiveIntensity: 0.25,
      transparent: true,
      opacity: 0.62,
      roughness: 0.6,
    });

    for (let fl = minFloor; fl <= maxFloor; fl += 1) {
      const y = fl * floorHeight;
      const isLobby = fl === lobbyFloor;
      const slab = new THREE.Mesh(slabGeo, isLobby ? slabMatLobby : slabMatNormal);
      slab.position.set(0, y - 0.05, 1.6);
      buildingGroup.add(slab);

      const sprite = makeFloorBadgeSprite(fl, lobbyFloor, minFloor);
      sprite.position.set(-spanWidth / 2 - 1.4, y + 0.85, 2.2);
      buildingGroup.add(sprite);
    }

    // Structural cutaway shaft guide rails
    const pillarGeo = new THREE.BoxGeometry(0.11, totalHeight + 0.6, 0.11);
    const pillarMat = new THREE.MeshStandardMaterial({
      color: 0x334155,
      metalness: 0.45,
      roughness: 0.5,
    });

    for (let id = 0; id < elevCount; id += 1) {
      const cx = shaftX(id, elevCount);
      const colorHex = getElevatorColor(id);

      const offsets = [
        [-CABIN_WIDTH_M / 2 - 0.15, -CABIN_DEPTH_M / 2 - 0.12],
        [CABIN_WIDTH_M / 2 + 0.15, -CABIN_DEPTH_M / 2 - 0.12],
        [-CABIN_WIDTH_M / 2 - 0.15, CABIN_DEPTH_M / 2 + 0.12],
        [CABIN_WIDTH_M / 2 + 0.15, CABIN_DEPTH_M / 2 + 0.12],
      ];
      for (const [ox, oz] of offsets) {
        const pillar = new THREE.Mesh(pillarGeo, pillarMat);
        pillar.position.set(cx + ox, minY + totalHeight / 2, oz);
        buildingGroup.add(pillar);
      }

      // Colored shaft identifier strip at back
      const stripGeo = new THREE.BoxGeometry(0.2, totalHeight, 0.08);
      const stripMat = new THREE.MeshStandardMaterial({
        color: new THREE.Color(colorHex),
        emissive: new THREE.Color(colorHex),
        emissiveIntensity: 0.35,
        transparent: true,
        opacity: 0.55,
      });
      const strip = new THREE.Mesh(stripGeo, stripMat);
      strip.position.set(cx, minY + totalHeight / 2, -CABIN_DEPTH_M / 2 - 0.18);
      buildingGroup.add(strip);

      // Elevator car rig
      const carGroup = new THREE.Group();
      carGroup.position.set(cx, lobbyFloor * floorHeight, 0);

      const deckGeo = new THREE.BoxGeometry(CABIN_WIDTH_M, 0.12, CABIN_DEPTH_M);
      const deckMat = new THREE.MeshStandardMaterial({
        color: 0x1e293b,
        metalness: 0.3,
        roughness: 0.6,
      });
      const floorDeck = new THREE.Mesh(deckGeo, deckMat);
      floorDeck.position.y = 0.06;
      const roofDeck = new THREE.Mesh(deckGeo, deckMat);
      roofDeck.position.y = cabinHeight;

      const glassMat = new THREE.MeshStandardMaterial({
        color: 0xbae6fd,
        transparent: true,
        opacity: 0.18,
        roughness: 0.15,
        metalness: 0.1,
        depthWrite: false,
      });
      const backWall = new THREE.Mesh(
        new THREE.BoxGeometry(CABIN_WIDTH_M - 0.08, cabinHeight - 0.12, 0.06),
        glassMat,
      );
      backWall.position.set(0, cabinHeight / 2, -CABIN_DEPTH_M / 2 + 0.04);

      const sideGeo = new THREE.BoxGeometry(0.06, cabinHeight - 0.12, CABIN_DEPTH_M - 0.08);
      const leftWall = new THREE.Mesh(sideGeo, glassMat);
      leftWall.position.set(-CABIN_WIDTH_M / 2 + 0.04, cabinHeight / 2, 0);
      const rightWall = new THREE.Mesh(sideGeo, glassMat);
      rightWall.position.set(CABIN_WIDTH_M / 2 - 0.04, cabinHeight / 2, 0);

      // Status emissive trim around cabin roof
      const trimMat = new THREE.MeshStandardMaterial({
        color: 0x64748b,
        emissive: 0x64748b,
        emissiveIntensity: 0.85,
      });
      const trimStrip = new THREE.Mesh(
        new THREE.BoxGeometry(CABIN_WIDTH_M + 0.08, 0.11, CABIN_DEPTH_M + 0.08),
        trimMat,
      );
      trimStrip.position.y = cabinHeight + 0.08;

      // Dual sliding doors at front (+z)
      const doorHalfW = CABIN_WIDTH_M * 0.48;
      const doorGeo = new THREE.BoxGeometry(doorHalfW, cabinHeight - 0.16, 0.07);
      const doorMat = new THREE.MeshStandardMaterial({
        color: new THREE.Color(colorHex),
        emissive: new THREE.Color(colorHex),
        emissiveIntensity: 0.18,
        transparent: true,
        opacity: 0.72,
        metalness: 0.35,
        roughness: 0.35,
      });
      const doorLeft = new THREE.Mesh(doorGeo, doorMat);
      doorLeft.position.set(-doorHalfW / 2, cabinHeight / 2, CABIN_DEPTH_M / 2 - 0.02);
      const doorRight = new THREE.Mesh(doorGeo, doorMat);
      doorRight.position.set(doorHalfW / 2, cabinHeight / 2, CABIN_DEPTH_M / 2 - 0.02);

      // Overhead dynamic canvas badge
      const badgeCanvas = document.createElement("canvas");
      badgeCanvas.width = 256;
      badgeCanvas.height = 76;
      const badgeTex = new THREE.CanvasTexture(badgeCanvas);
      badgeTex.colorSpace = THREE.SRGBColorSpace;
      const badgeSprite = new THREE.Sprite(
        new THREE.SpriteMaterial({ map: badgeTex, transparent: true, depthWrite: false }),
      );
      badgeSprite.scale.set(2.5, 0.74, 1);
      badgeSprite.position.set(0, cabinHeight + 0.82, 0);

      // Riding passengers container inside cabin
      const ridersGroup = new THREE.Group();
      const riderFigures = [];
      const cap = Math.max(1, Number(meta.capacity_passengers || 10));
      for (let i = 0; i < cap; i += 1) {
        const fig = createPassengerFigure(id);
        const col = i % 3;
        const row = Math.floor(i / 3);
        fig.position.set((col - 1) * 0.56, 0.12, -0.58 + row * 0.45);
        fig.visible = false;
        ridersGroup.add(fig);
        riderFigures.push(fig);
      }

      carGroup.add(
        floorDeck,
        roofDeck,
        backWall,
        leftWall,
        rightWall,
        trimStrip,
        doorLeft,
        doorRight,
        badgeSprite,
        ridersGroup,
      );
      buildingGroup.add(carGroup);

      elevatorRigs.push({
        id,
        colorHex,
        carGroup,
        doorLeft,
        doorRight,
        doorHalfW,
        trimMat,
        badgeCanvas,
        badgeTex,
        badgeKey: "",
        riderFigures,
        targetY: lobbyFloor * floorHeight,
        currentY: lobbyFloor * floorHeight,
        targetDoorRatio: 0,
        currentDoorRatio: 0,
      });
    }

    if (followElevId === null) {
      resetCamera();
    }
  }

  function resetCamera() {
    followElevId = null;
    if (!buildingMeta) {
      cameraTransition = {
        pos: new THREE.Vector3(18, 26, 36),
        target: new THREE.Vector3(0, 18, 0),
        progress: 0,
      };
      return;
    }
    const minFloor = Number(buildingMeta.min_floor);
    const maxFloor = Number(buildingMeta.max_floor);
    const floorHeight = Number(buildingMeta.floor_height_m ?? 3.5);
    const elevCount = Number(buildingMeta.elevator_count ?? 4);
    const centerY = ((minFloor + maxFloor + 0.5) * floorHeight) / 2;
    const totalHeight = Math.max(8, (maxFloor - minFloor + 1) * floorHeight);
    const totalWidth = Math.max(8, elevCount * SHAFT_SPACING_M + 8);
    // Fit full vertical tower height comfortably within 45-deg FOV + toolbar margin
    const dist = Math.max(totalHeight * 1.62, totalWidth * 1.55);

    cameraTransition = {
      pos: new THREE.Vector3(totalWidth * 0.42, centerY + totalHeight * 0.08, dist),
      target: new THREE.Vector3(0, centerY, 0.8),
      progress: 0,
    };
  }

  function setLobbyView() {
    followElevId = null;
    if (!buildingMeta) {
      return;
    }
    const lobbyY = Number(buildingMeta.lobby_floor ?? 0) * Number(buildingMeta.floor_height_m ?? 3.5);
    const elevCount = Number(buildingMeta.elevator_count ?? 4);
    const dist = Math.max(11, elevCount * SHAFT_SPACING_M * 0.95);
    cameraTransition = {
      pos: new THREE.Vector3(0, lobbyY + 4.8, dist),
      target: new THREE.Vector3(0, lobbyY + 1.5, 1.2),
      progress: 0,
    };
  }

  function followElevator(elevId) {
    if (elevId === null || elevId === undefined || Number.isNaN(Number(elevId))) {
      followElevId = null;
      return;
    }
    followElevId = Number(elevId);
    cameraTransition = null;
  }

  function syncWaitingPassengers(frame) {
    const meta = frame.building;
    if (!meta) {
      return;
    }
    activeWaitingCount = 0;
    const floorHeight = Number(meta.floor_height_m ?? 3.5);
    const elevCount = Number(meta.elevator_count ?? 4);
    const laneCounts = new Map();

    for (const req of frame.waiting_requests || []) {
      const elevId = Number(req.assigned_elevator_id ?? 0);
      const laneKey = `${req.src}:${elevId}`;
      const startSlot = laneCounts.get(laneKey) || 0;
      const countToDraw = Math.min(8, Math.max(1, Number(req.passenger_count || 1)));
      const baseX = shaftX(elevId, elevCount);
      const baseY = Number(req.src) * floorHeight;

      for (let i = 0; i < countToDraw; i += 1) {
        const slot = startSlot + i;
        if (slot >= 12) {
          break;
        }
        const row = Math.floor(slot / 3);
        const col = slot % 3;
        const fig = acquireWaitingFigure(elevId);
        fig.position.set(baseX + (col - 1) * 0.48, baseY, 1.85 + row * 0.55);
      }
      laneCounts.set(laneKey, startSlot + countToDraw);
    }

    for (let i = activeWaitingCount; i < waitingPool.length; i += 1) {
      waitingPool[i].visible = false;
    }
  }

  function spawnAlightingBursts(frame) {
    const meta = frame.building;
    if (!meta || !Array.isArray(frame.alighting_bursts)) {
      return;
    }
    const floorHeight = Number(meta.floor_height_m ?? 3.5);
    const elevCount = Number(meta.elevator_count ?? 4);

    for (const burst of frame.alighting_bursts) {
      const count = Math.min(4, Math.max(1, Number(burst.alighted || 1)));
      const baseX = shaftX(Number(burst.elevator_id || 0), elevCount);
      const baseY = Number(burst.floor || 0) * floorHeight;
      for (let i = 0; i < count; i += 1) {
        const fig = createPassengerFigure(burst.elevator_id);
        fig.position.set(baseX + (i - (count - 1) / 2) * 0.42, baseY, 1.4);
        alightingGroup.add(fig);
        activeAlighting.push({
          fig,
          age: 0,
          duration: 0.9,
          vx: (i - (count - 1) / 2) * 0.4,
          vz: 2.6,
        });
      }
    }
  }

  function updateFrame(frame) {
    lastFrame = frame;
    if (!frame || !frame.building) {
      return;
    }
    const b = frame.building;
    const nextKey = `${b.min_floor}:${b.max_floor}:${b.lobby_floor}:${b.floor_height_m}:${b.elevator_count}:${b.capacity_passengers}`;
    if (nextKey !== buildingKey) {
      buildingKey = nextKey;
      rebuildBuilding(b);
    }

    for (const elev of frame.elevators || []) {
      const rig = elevatorRigs[elev.id];
      if (!rig) {
        continue;
      }
      const nextY = Number(elev.position_m || 0);
      if (Math.abs(nextY - rig.currentY) > 6.0 && Number(frame.t || 0) <= 0.1) {
        rig.currentY = nextY;
      }
      rig.targetY = nextY;
      rig.targetDoorRatio = Number(elev.door_open_ratio || 0);

      const accentHex = getStatusAccentColor(elev);
      rig.trimMat.color.setHex(accentHex);
      rig.trimMat.emissive.setHex(accentHex);

      const badgeKey = `${elev.passenger_count}/${elev.capacity_passengers}/${elev.direction}`;
      if (badgeKey !== rig.badgeKey) {
        rig.badgeKey = badgeKey;
        updateCabinBadgeCanvas(rig.badgeCanvas, elev, rig.colorHex);
        rig.badgeTex.needsUpdate = true;
      }

      const paxCount = Number(elev.passenger_count || 0);
      for (let i = 0; i < rig.riderFigures.length; i += 1) {
        rig.riderFigures[i].visible = i < paxCount;
      }
    }

    syncWaitingPassengers(frame);
    spawnAlightingBursts(frame);
  }

  function onResize() {
    const w = Math.max(1, window.innerWidth);
    const h = Math.max(1, window.innerHeight);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
    renderer.setSize(w, h, false);
  }

  function onKeyDown(e) {
    const tag = document.activeElement?.tagName;
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") {
      return;
    }
    pressedKeys.add(e.key.toLowerCase());
  }

  function onKeyUp(e) {
    pressedKeys.delete(e.key.toLowerCase());
  }

  window.addEventListener("resize", onResize);
  window.addEventListener("keydown", onKeyDown);
  window.addEventListener("keyup", onKeyUp);

  let rafId = 0;
  let lastRenderMs = performance.now();

  function animate(nowMs) {
    rafId = window.requestAnimationFrame(animate);
    const dt = Math.min(0.05, Math.max(0.001, (nowMs - lastRenderMs) / 1000));
    lastRenderMs = nowMs;

    const lerpAlpha = Math.min(1, dt * 18);
    for (const rig of elevatorRigs) {
      rig.currentY += (rig.targetY - rig.currentY) * lerpAlpha;
      rig.carGroup.position.y = rig.currentY;

      rig.currentDoorRatio += (rig.targetDoorRatio - rig.currentDoorRatio) * lerpAlpha;
      const shift = rig.currentDoorRatio * rig.doorHalfW * 0.92;
      rig.doorLeft.position.x = -rig.doorHalfW / 2 - shift;
      rig.doorRight.position.x = rig.doorHalfW / 2 + shift;
    }

    // Pulse trim when obstructed
    if (lastFrame && Array.isArray(lastFrame.elevators)) {
      for (const elev of lastFrame.elevators) {
        const rig = elevatorRigs[elev.id];
        if (rig) {
          rig.trimMat.emissiveIntensity = elev.door_obstructed
            ? 0.55 + 0.45 * Math.sin(nowMs * 0.015)
            : 0.85;
        }
      }
    }

    // Alighting exit animations
    for (let i = activeAlighting.length - 1; i >= 0; i -= 1) {
      const item = activeAlighting[i];
      item.age += dt;
      if (item.age >= item.duration) {
        alightingGroup.remove(item.fig);
        activeAlighting.splice(i, 1);
      } else {
        item.fig.position.x += item.vx * dt;
        item.fig.position.z += item.vz * dt;
      }
    }

    // Smooth camera preset transition
    if (cameraTransition) {
      cameraTransition.progress += dt * 3.0;
      const t = Math.min(1, cameraTransition.progress);
      camera.position.lerp(cameraTransition.pos, Math.min(1, dt * 8));
      controls.target.lerp(cameraTransition.target, Math.min(1, dt * 8));
      if (t >= 1 && camera.position.distanceTo(cameraTransition.pos) < 0.05) {
        cameraTransition = null;
      }
    } else if (followElevId !== null && elevatorRigs[followElevId]) {
      const rig = elevatorRigs[followElevId];
      const desiredTargetY = rig.currentY + 1.4;
      const dy = desiredTargetY - controls.target.y;
      controls.target.x += (rig.carGroup.position.x - controls.target.x) * Math.min(1, dt * 8);
      controls.target.y += dy * Math.min(1, dt * 10);
      camera.position.y += dy * Math.min(1, dt * 10);
    }

    // Keyboard WASD / Arrow panning
    if (pressedKeys.size > 0) {
      const panSpeed = 16 * dt;
      camera.getWorldDirection(keyTempVec);
      keyTempVec.y = 0;
      if (keyTempVec.lengthSq() > 1e-6) {
        keyTempVec.normalize();
      }
      rightVec.crossVectors(keyTempVec, camera.up).normalize();

      if (pressedKeys.has("w") || pressedKeys.has("arrowup")) {
        controls.target.y += panSpeed;
        camera.position.y += panSpeed;
      }
      if (pressedKeys.has("s") || pressedKeys.has("arrowdown")) {
        controls.target.y -= panSpeed;
        camera.position.y -= panSpeed;
      }
      if (pressedKeys.has("a") || pressedKeys.has("arrowleft")) {
        controls.target.addScaledVector(rightVec, -panSpeed);
        camera.position.addScaledVector(rightVec, -panSpeed);
      }
      if (pressedKeys.has("d") || pressedKeys.has("arrowright")) {
        controls.target.addScaledVector(rightVec, panSpeed);
        camera.position.addScaledVector(rightVec, panSpeed);
      }
    }

    controls.update();
    renderer.render(scene, camera);
  }

  rafId = window.requestAnimationFrame(animate);

  return {
    updateFrame,
    resetCamera,
    setLobbyView,
    followElevator,
    dispose() {
      window.cancelAnimationFrame(rafId);
      window.removeEventListener("resize", onResize);
      window.removeEventListener("keydown", onKeyDown);
      window.removeEventListener("keyup", onKeyUp);
      controls.dispose();
      disposeObjectTree(scene);
      sharedBodyGeo.dispose();
      sharedHeadGeo.dispose();
      for (const m of paxMaterials) {
        m.dispose();
      }
      headMaterial.dispose();
      renderer.dispose();
    },
  };
}
