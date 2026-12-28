const SAVED_RUNS_KEY = "elevator_sim_saved_runs_v1";

const DEFAULT_ALGO_LABELS = {
  fcfs: "Dumb (FCFS)",
  nearest: "Nearest",
  scan: "Medium (SCAN)",
  smart_dd: "Smart (SmartDD)",
  optimal_dd: "Smart (OptimalDD)",
};

function defaultLabelFor(item) {
  return DEFAULT_ALGO_LABELS[item.id] || item.name || item.id;
}

function triggerBlobDownload(content, filename, mimeType) {
  const blob = new Blob([content], { type: mimeType });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function csvCell(val) {
  const s = String(val ?? "");
  if (/[",\n\r]/.test(s)) {
    return `"${s.replace(/"/g, '""')}"`;
  }
  return s;
}

async function readErrorDetail(resp) {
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

export function createScoreboardController({
  onAllocatorChanged,
  onNotifyError,
  getRunContext,
  presets,
  presetNames,
  onConfigRestored,
}) {
  const allocatorSelect = document.getElementById("select-allocator");
  const pluginFileInput = document.getElementById("plugin-file-input");
  const pluginFileName = document.getElementById("plugin-file-name");
  const uploadPluginBtn = document.getElementById("btn-upload-plugin");
  const pluginErrorBox = document.getElementById("plugin-error-box");
  const esp32Transport = document.getElementById("esp32-transport");
  const esp32WifiFields = document.getElementById("esp32-wifi-fields");
  const esp32BleFields = document.getElementById("esp32-ble-fields");
  const esp32Host = document.getElementById("esp32-host");
  const esp32Port = document.getElementById("esp32-port");
  const esp32BleName = document.getElementById("esp32-ble-name");
  const esp32TimeoutMs = document.getElementById("esp32-timeout-ms");
  const connectEsp32Btn = document.getElementById("btn-connect-esp32");
  const esp32StatusPill = document.getElementById("esp32-status-pill");
  const esp32TelemetryLine = document.getElementById("esp32-telemetry-line");
  const runBenchmarkBtn = document.getElementById("btn-run-benchmark");
  const benchmarkStatus = document.getElementById("benchmark-status");
  const benchmarkTakeaway = document.getElementById("benchmark-takeaway");
  const benchmarkTbody = document.getElementById("benchmark-tbody");
  const benchmarkAlgoList = document.getElementById("benchmark-algo-list");
  const benchmarkRunMode = document.getElementById("benchmark-run-mode");
  const benchmarkBatchPresets = document.getElementById("benchmark-batch-presets");

  const savedRunsBadge = document.getElementById("saved-runs-badge");
  const historySelectedCount = document.getElementById("history-selected-count");
  const historyFilterSim = document.getElementById("history-filter-sim");
  const historyFilterAlgo = document.getElementById("history-filter-algo");
  const historySelectAllBtn = document.getElementById("btn-history-select-all");
  const historyDeselectAllBtn = document.getElementById("btn-history-deselect-all");
  const historyClearBtn = document.getElementById("btn-history-clear");
  const historyTbody = document.getElementById("history-tbody");
  const exportSelectedCsvBtn = document.getElementById("btn-export-selected-csv");
  const exportSelectedJsonBtn = document.getElementById("btn-export-selected-json");
  const exportComparisonBundleBtn = document.getElementById("btn-export-comparison-bundle");

  let registeredAllocators = [];
  const algoSelections = new Map();
  let savedRuns = [];

  try {
    const raw = window.localStorage.getItem(SAVED_RUNS_KEY);
    const parsed = raw ? JSON.parse(raw) : [];
    if (Array.isArray(parsed)) {
      savedRuns = parsed;
    }
  } catch {
    savedRuns = [];
  }

  function persistSavedRuns() {
    try {
      window.localStorage.setItem(SAVED_RUNS_KEY, JSON.stringify(savedRuns));
    } catch {
      // Ignore storage quota errors cleanly.
    }
  }

  function getFilteredHistory() {
    const simQ = (historyFilterSim?.value || "").trim().toLowerCase();
    const algoQ = (historyFilterAlgo?.value || "").trim().toLowerCase();
    return savedRuns.filter((row) => {
      const simMatch = !simQ || String(row.simName || "").toLowerCase().includes(simQ);
      const algoText = `${row.allocatorId || ""} ${row.label || ""}`.toLowerCase();
      const algoMatch = !algoQ || algoText.includes(algoQ);
      return simMatch && algoMatch;
    });
  }

  function updateHistoryCounters() {
    const selected = savedRuns.filter((r) => r.selected);
    if (savedRunsBadge) {
      savedRunsBadge.textContent = String(savedRuns.length);
    }
    if (historySelectedCount) {
      historySelectedCount.textContent = `${selected.length} selected`;
    }
    if (exportSelectedCsvBtn) {
      exportSelectedCsvBtn.disabled = selected.length === 0;
    }
    if (exportSelectedJsonBtn) {
      exportSelectedJsonBtn.disabled = selected.length === 0;
    }
    if (exportComparisonBundleBtn) {
      exportComparisonBundleBtn.disabled = selected.length === 0;
    }
  }

  function renderSavedRuns() {
    updateHistoryCounters();
    if (!historyTbody) {
      return;
    }
    const visible = getFilteredHistory();
    if (visible.length === 0) {
      historyTbody.innerHTML =
        '<tr><td colspan="13" class="bench-empty">No matching saved runs.</td></tr>';
      return;
    }
    historyTbody.innerHTML = "";
    visible.forEach((row) => {
      const tr = document.createElement("tr");

      const tdChk = document.createElement("td");
      const chk = document.createElement("input");
      chk.type = "checkbox";
      chk.checked = Boolean(row.selected);
      chk.addEventListener("change", () => {
        row.selected = chk.checked;
        persistSavedRuns();
        updateHistoryCounters();
      });
      tdChk.appendChild(chk);

      const tdSim = document.createElement("td");
      const simSpan = document.createElement("span");
      simSpan.className = "sim-name-editable";
      simSpan.textContent = row.simName || "Sim";
      simSpan.title = "Click to rename simulation";
      simSpan.addEventListener("click", () => {
        const input = document.createElement("input");
        input.type = "text";
        input.className = "sim-name-inline-input";
        input.value = row.simName || "";
        let finished = false;
        const commit = (save) => {
          if (finished) {
            return;
          }
          finished = true;
          if (save) {
            const trimmed = input.value.trim();
            if (trimmed) {
              row.simName = trimmed;
              persistSavedRuns();
            }
          }
          renderSavedRuns();
        };
        input.addEventListener("keydown", (ev) => {
          if (ev.key === "Enter") {
            commit(true);
          } else if (ev.key === "Escape") {
            commit(false);
          }
        });
        input.addEventListener("blur", () => commit(true));
        tdSim.innerHTML = "";
        tdSim.appendChild(input);
        input.focus();
        input.select();
      });
      tdSim.appendChild(simSpan);

      const tdProf = document.createElement("td");
      tdProf.textContent = row.scenarioProfile || "-";
      tdProf.title = row.scenarioProfile || "";

      const tdAlgo = document.createElement("td");
      tdAlgo.textContent = row.allocatorId || "-";

      const tdLbl = document.createElement("td");
      tdLbl.textContent = row.label || row.allocatorId || "-";

      const tdTotal = document.createElement("td");
      tdTotal.textContent = `${Number(row.avgTotal || 0).toFixed(2)}s`;

      const tdWait = document.createElement("td");
      tdWait.textContent = `${Number(row.avgWait || 0).toFixed(2)}s`;

      const tdP95 = document.createElement("td");
      tdP95.textContent = `${Number(row.p95Wait || 0).toFixed(2)}s`;

      const tdEmpty = document.createElement("td");
      tdEmpty.textContent = `${Number(row.emptyDistanceM || 0).toFixed(1)}`;

      const tdStops = document.createElement("td");
      tdStops.textContent = String(Number(row.totalStops || 0));

      const tdReopens = document.createElement("td");
      tdReopens.textContent = String(Number(row.doorReopens || 0));

      const tdOverflows = document.createElement("td");
      tdOverflows.textContent = String(Number(row.overflows || 0));

      const tdDel = document.createElement("td");
      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "row-del-btn";
      delBtn.textContent = "\u00d7";
      delBtn.title = "Delete row";
      delBtn.addEventListener("click", () => {
        savedRuns = savedRuns.filter((r) => r.uid !== row.uid);
        persistSavedRuns();
        renderSavedRuns();
      });
      tdDel.appendChild(delBtn);

      tr.append(
        tdChk,
        tdSim,
        tdProf,
        tdAlgo,
        tdLbl,
        tdTotal,
        tdWait,
        tdP95,
        tdEmpty,
        tdStops,
        tdReopens,
        tdOverflows,
        tdDel,
      );
      historyTbody.appendChild(tr);
    });
  }

  function renderAlgoCheckList() {
    if (!benchmarkAlgoList) {
      return;
    }
    benchmarkAlgoList.innerHTML = "";
    for (const item of registeredAllocators) {
      if (!algoSelections.has(item.id)) {
        algoSelections.set(item.id, {
          checked: item.source === "builtin" || item.source === "uploaded",
          label: defaultLabelFor(item),
        });
      }
      const state = algoSelections.get(item.id);
      const row = document.createElement("div");
      row.className = "algo-check-row";

      const chk = document.createElement("input");
      chk.type = "checkbox";
      chk.checked = Boolean(state.checked);
      chk.addEventListener("change", () => {
        state.checked = chk.checked;
      });

      const idSpan = document.createElement("span");
      idSpan.className = "algo-check-id";
      idSpan.textContent = item.id;
      idSpan.title = `${item.name} (${item.id})`;

      const lblInput = document.createElement("input");
      lblInput.type = "text";
      lblInput.className = "algo-label-input";
      lblInput.value = state.label;
      lblInput.placeholder = "Custom label";
      lblInput.addEventListener("input", () => {
        state.label = lblInput.value;
      });

      row.append(chk, idSpan, lblInput);
      benchmarkAlgoList.appendChild(row);
    }
  }

  function setPluginError(message) {
    if (!message) {
      pluginErrorBox.textContent = "";
      pluginErrorBox.classList.add("hidden");
      return;
    }
    pluginErrorBox.textContent = message;
    pluginErrorBox.classList.remove("hidden");
  }

  function renderAllocators(data) {
    registeredAllocators = Array.isArray(data.allocators) ? data.allocators : [];
    const activeId = data.active_allocator_id || "optimal_dd";
    allocatorSelect.innerHTML = "";
    for (const item of registeredAllocators) {
      const opt = document.createElement("option");
      opt.value = item.id;
      const tag =
        item.source === "uploaded"
          ? " [py]"
          : item.source === "hardware"
            ? " [hw]"
            : "";
      opt.textContent = `${item.name} (${item.id})${tag}`;
      allocatorSelect.appendChild(opt);
    }
    allocatorSelect.value = activeId;
    renderAlgoCheckList();
  }

  async function refreshAllocators() {
    const resp = await fetch("/api/allocators");
    if (!resp.ok) {
      throw new Error(await readErrorDetail(resp));
    }
    const data = await resp.json();
    renderAllocators(data);
    return data;
  }

  function syncActiveId(activeId) {
    if (activeId && allocatorSelect.value !== activeId) {
      const exists = Array.from(allocatorSelect.options).some((o) => o.value === activeId);
      if (exists) {
        allocatorSelect.value = activeId;
      }
    }
  }

  function renderBenchmarkResults(payload) {
    const results = Array.isArray(payload.results) ? payload.results : [];
    if (results.length === 0) {
      benchmarkTbody.innerHTML =
        '<tr><td colspan="5" class="bench-empty">No benchmark results returned.</td></tr>';
      if (benchmarkTakeaway) {
        benchmarkTakeaway.classList.add("hidden");
        benchmarkTakeaway.textContent = "";
      }
      return;
    }

    const bestTotal = Math.min(...results.map((r) => Number(r.avg_total_time_s ?? Infinity)));
    const bestWait = Math.min(...results.map((r) => Number(r.avg_wait_time_s ?? Infinity)));

    const ranked = [...results].sort((a, b) => {
      const aUnserved = Number(a.unserved_requests || 0);
      const bUnserved = Number(b.unserved_requests || 0);
      if (aUnserved !== bUnserved) {
        return aUnserved - bUnserved;
      }
      const aTotal = Number(a.avg_total_time_s ?? Infinity);
      const bTotal = Number(b.avg_total_time_s ?? Infinity);
      if (Math.abs(aTotal - bTotal) > 1e-6) {
        return aTotal - bTotal;
      }
      return Number(a.avg_wait_time_s ?? Infinity) - Number(b.avg_wait_time_s ?? Infinity);
    });
    const winner = ranked[0];
    const runnerUp = ranked.length > 1 ? ranked[1] : null;

    if (benchmarkTakeaway && winner) {
      const winName = winner.algorithm_name || winner.allocator_id || "unknown";
      const winTotal = Number(winner.avg_total_time_s || 0);
      const winWait = Number(winner.avg_wait_time_s || 0);
      const winOverflows = Number(winner.capacity_overflow_count || 0);
      let gainText = "";
      if (runnerUp && Number(runnerUp.avg_total_time_s || 0) > winTotal + 1e-6) {
        const pct = (
          ((Number(runnerUp.avg_total_time_s) - winTotal) / Number(runnerUp.avg_total_time_s)) *
          100
        ).toFixed(1);
        const runnerName = runnerUp.algorithm_name || runnerUp.allocator_id || "runner-up";
        gainText = ` (${pct}% faster than ${runnerName})`;
      }
      benchmarkTakeaway.textContent = `Winner: ${winName} — ${winTotal.toFixed(2)}s Mean T${gainText}, ${winWait.toFixed(2)}s avg wait, ${winOverflows} overflows.`;
      benchmarkTakeaway.classList.remove("hidden");
    }

    benchmarkTbody.innerHTML = "";
    results.forEach((row) => {
      const isWinner = row === winner;
      const tr = document.createElement("tr");
      if (isWinner) {
        tr.classList.add("bench-best-row");
      }

      const avgTotal = Number(row.avg_total_time_s || 0);
      const avgWait = Number(row.avg_wait_time_s || 0);
      const p95Wait = Number(row.p95_wait_time_s || 0);
      const reopens = Number(row.total_door_reopens || 0);
      const overflows = Number(row.capacity_overflow_count || 0);

      const tdName = document.createElement("td");
      const rawName = row.algorithm_name || row.allocator_id || "unknown";
      tdName.textContent = isWinner ? `\u2605 ${rawName}` : rawName;
      tdName.title = `${rawName} (${Number(row.total_distance_m || 0).toFixed(0)}m)`;

      const tdTotal = document.createElement("td");
      tdTotal.textContent = `${avgTotal.toFixed(2)}s`;
      if (Math.abs(avgTotal - bestTotal) < 1e-6) {
        tdTotal.classList.add("bench-best-val");
      }

      const tdWait = document.createElement("td");
      tdWait.textContent = `${avgWait.toFixed(2)}s`;
      if (Math.abs(avgWait - bestWait) < 1e-6) {
        tdWait.classList.add("bench-best-val");
      }

      const tdP95 = document.createElement("td");
      tdP95.textContent = `${p95Wait.toFixed(2)}s`;

      const tdRo = document.createElement("td");
      tdRo.textContent = `${reopens}/${overflows}`;
      tdRo.title = `Completed ${row.completed_requests}/${row.total_requests}, Unserved ${row.unserved_requests}`;

      tr.append(tdName, tdTotal, tdWait, tdP95, tdRo);
      benchmarkTbody.appendChild(tr);
    });
  }

  allocatorSelect.addEventListener("change", async () => {
    const selectedId = allocatorSelect.value;
    try {
      const resp = await fetch("/api/allocators/select", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ allocator_id: selectedId }),
      });
      if (!resp.ok) {
        throw new Error(await readErrorDetail(resp));
      }
      const info = await resp.json();
      setPluginError("");
      if (onAllocatorChanged) {
        onAllocatorChanged(info);
      }
    } catch (err) {
      onNotifyError(String(err.message || err));
      await refreshAllocators().catch(() => {});
    }
  });

  if (pluginFileInput && pluginFileName) {
    pluginFileInput.addEventListener("change", () => {
      const f = pluginFileInput.files && pluginFileInput.files[0];
      pluginFileName.textContent = f ? f.name : "No file selected";
    });
  }

  uploadPluginBtn.addEventListener("click", async () => {
    const file = pluginFileInput.files && pluginFileInput.files[0];
    if (!file) {
      setPluginError("Choose a .py allocator plugin file first.");
      return;
    }
    setPluginError("");
    uploadPluginBtn.disabled = true;
    try {
      const formData = new FormData();
      formData.append("file", file);
      const resp = await fetch("/api/allocators/upload", {
        method: "POST",
        body: formData,
      });
      if (!resp.ok) {
        throw new Error(await readErrorDetail(resp));
      }
      const info = await resp.json();
      await refreshAllocators();
      const selectResp = await fetch("/api/allocators/select", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ allocator_id: info.id }),
      });
      if (selectResp.ok) {
        allocatorSelect.value = info.id;
        if (onAllocatorChanged) {
          onAllocatorChanged(info);
        }
      }
      pluginFileInput.value = "";
      if (pluginFileName) {
        pluginFileName.textContent = "No file selected";
      }
    } catch (err) {
      setPluginError(String(err.message || err));
    } finally {
      uploadPluginBtn.disabled = false;
    }
  });

  function appendResultsToHistory(results, simName, scenarioProfile) {
    const ts = Date.now();
    for (const r of results) {
      const allocId = r.allocator_id || r.algorithm_name || "unknown";
      const sel = algoSelections.get(allocId);
      const customLabel = (sel && sel.label.trim()) || r.algorithm_name || allocId;
      savedRuns.push({
        uid: `${ts}-${Math.random().toString(36).slice(2, 8)}`,
        selected: true,
        simName,
        scenarioProfile,
        allocatorId: allocId,
        label: customLabel,
        avgTotal: Number(r.avg_total_time_s || 0),
        avgWait: Number(r.avg_wait_time_s || 0),
        p95Wait: Number(r.p95_wait_time_s || 0),
        emptyDistanceM: Number(r.empty_distance_m || 0),
        totalStops: Number(r.total_stops || 0),
        doorReopens: Number(r.total_door_reopens || 0),
        overflows: Number(r.capacity_overflow_count || 0),
        unserved: Number(r.unserved_requests || 0),
        completed: Number(r.completed_requests || 0),
        totalRequests: Number(r.total_requests || 0),
      });
    }
    persistSavedRuns();
    renderSavedRuns();
  }

  if (benchmarkRunMode && benchmarkBatchPresets) {
    benchmarkRunMode.addEventListener("change", () => {
      benchmarkBatchPresets.classList.toggle("hidden", benchmarkRunMode.value !== "batch");
    });
  }

  if (historyFilterSim) {
    historyFilterSim.addEventListener("input", renderSavedRuns);
  }
  if (historyFilterAlgo) {
    historyFilterAlgo.addEventListener("input", renderSavedRuns);
  }
  if (historySelectAllBtn) {
    historySelectAllBtn.addEventListener("click", () => {
      const visibleIds = new Set(getFilteredHistory().map((r) => r.uid));
      savedRuns.forEach((r) => {
        if (visibleIds.has(r.uid)) {
          r.selected = true;
        }
      });
      persistSavedRuns();
      renderSavedRuns();
    });
  }
  if (historyDeselectAllBtn) {
    historyDeselectAllBtn.addEventListener("click", () => {
      const visibleIds = new Set(getFilteredHistory().map((r) => r.uid));
      savedRuns.forEach((r) => {
        if (visibleIds.has(r.uid)) {
          r.selected = false;
        }
      });
      persistSavedRuns();
      renderSavedRuns();
    });
  }
  if (historyClearBtn) {
    historyClearBtn.addEventListener("click", () => {
      savedRuns = [];
      persistSavedRuns();
      renderSavedRuns();
    });
  }
  if (exportSelectedCsvBtn) {
    exportSelectedCsvBtn.addEventListener("click", () => {
      const selected = savedRuns.filter((r) => r.selected);
      if (selected.length === 0) {
        return;
      }
      const header = [
        "sim_name",
        "scenario_profile",
        "allocator_id",
        "label",
        "mean_total_s",
        "mean_wait_s",
        "p95_wait_s",
        "empty_distance_m",
        "total_stops",
        "door_reopens",
        "capacity_overflows",
        "completed_requests",
        "total_requests",
      ];
      const lines = [
        header.join(","),
        ...selected.map((r) =>
          [
            r.simName,
            r.scenarioProfile,
            r.allocatorId,
            r.label,
            Number(r.avgTotal).toFixed(4),
            Number(r.avgWait).toFixed(4),
            Number(r.p95Wait).toFixed(4),
            Number(r.emptyDistanceM).toFixed(2),
            r.totalStops,
            r.doorReopens,
            r.overflows,
            r.completed,
            r.totalRequests,
          ]
            .map(csvCell)
            .join(","),
        ),
      ];
      triggerBlobDownload(lines.join("\n") + "\n", "selected_comparison.csv", "text/csv;charset=utf-8");
    });
  }
  if (exportSelectedJsonBtn) {
    exportSelectedJsonBtn.addEventListener("click", () => {
      const selected = savedRuns.filter((r) => r.selected);
      if (selected.length === 0) {
        return;
      }
      const payload = {
        exported_at: new Date().toISOString(),
        row_count: selected.length,
        runs: selected.map(({ uid: _uid, selected: _sel, ...rest }) => rest),
      };
      triggerBlobDownload(
        JSON.stringify(payload, null, 2) + "\n",
        "selected_comparison.json",
        "application/json;charset=utf-8",
      );
    });
  }
  if (exportComparisonBundleBtn) {
    exportComparisonBundleBtn.addEventListener("click", async () => {
      const selected = savedRuns.filter((r) => r.selected);
      if (selected.length === 0) {
        return;
      }
      exportComparisonBundleBtn.disabled = true;
      const origText = exportComparisonBundleBtn.textContent;
      exportComparisonBundleBtn.textContent = "Generating Charts & Bundle...";
      try {
        const resp = await fetch("/api/export/comparison-bundle", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            runs: selected.map(({ uid: _uid, selected: _sel, ...rest }) => rest),
          }),
        });
        if (!resp.ok) {
          throw new Error(`Export failed (${resp.status})`);
        }
        const blob = await resp.blob();
        const url = URL.createObjectURL(blob);
        const link = document.createElement("a");
        link.href = url;
        link.download = "comparison_bundle.zip";
        document.body.appendChild(link);
        link.click();
        link.remove();
        URL.revokeObjectURL(url);
      } catch (err) {
        onNotifyError(err instanceof Error ? err.message : String(err));
      } finally {
        exportComparisonBundleBtn.textContent = origText;
        exportComparisonBundleBtn.disabled = false;
      }
    });
  }

  renderSavedRuns();

  runBenchmarkBtn.addEventListener("click", async () => {
    const selectedIds = registeredAllocators
      .filter((a) => algoSelections.get(a.id)?.checked)
      .map((a) => a.id);
    if (selectedIds.length === 0) {
      onNotifyError("Select at least one algorithm to benchmark.");
      return;
    }

    const mode = benchmarkRunMode ? benchmarkRunMode.value : "current";
    runBenchmarkBtn.disabled = true;
    try {
      if (mode === "batch" && presets) {
        const checkedPresets = Array.from(
          benchmarkBatchPresets?.querySelectorAll("input[type='checkbox']:checked") || [],
        ).map((el) => el.value);
        if (checkedPresets.length === 0) {
          onNotifyError("Select at least one preset scenario for batch run.");
          return;
        }
        const ctx = getRunContext ? getRunContext() : {};
        const prevConfig = ctx.currentConfig;
        let lastData = null;
        for (const key of checkedPresets) {
          const presetCfg = presets[key];
          if (!presetCfg) {
            continue;
          }
          benchmarkStatus.textContent = `Running batch preset: ${key}...`;
          const cfgResp = await fetch("/api/config", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(presetCfg),
          });
          if (!cfgResp.ok) {
            throw new Error(await readErrorDetail(cfgResp));
          }
          const bResp = await fetch("/api/benchmark", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ allocator_ids: selectedIds }),
          });
          if (!bResp.ok) {
            throw new Error(await readErrorDetail(bResp));
          }
          lastData = await bResp.json();
          const pName = (presetNames && presetNames[key]) || `Batch - ${key}`;
          const pProfile = `${presetCfg.traffic.profile} (${presetCfg.traffic.difficulty}, ${presetCfg.elevators.count}E)`;
          appendResultsToHistory(lastData.results || [], pName, pProfile);
        }
        if (prevConfig) {
          const restoreResp = await fetch("/api/config", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(prevConfig),
          });
          if (restoreResp.ok && onConfigRestored) {
            onConfigRestored(await restoreResp.json());
          }
        }
        if (lastData) {
          renderBenchmarkResults(lastData);
        }
        benchmarkStatus.textContent = `Saved ${checkedPresets.length * selectedIds.length} runs to Comparisons & Exports.`;
      } else {
        benchmarkStatus.textContent = "Running headless simulations across selected algorithms...";
        const resp = await fetch("/api/benchmark", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ allocator_ids: selectedIds }),
        });
        if (!resp.ok) {
          throw new Error(await readErrorDetail(resp));
        }
        const data = await resp.json();
        renderBenchmarkResults(data);
        const ctx = getRunContext ? getRunContext() : {};
        appendResultsToHistory(
          data.results || [],
          ctx.simName || "Sim 1",
          ctx.scenarioProfile || "custom",
        );
        benchmarkStatus.textContent = `Benchmarked ${data.results.length} algorithms (${data.request_count} reqs) & saved to Comparisons.`;
      }
    } catch (err) {
      const msg = String(err.message || err);
      benchmarkStatus.textContent = `Benchmark failed: ${msg}`;
      onNotifyError(msg);
    } finally {
      runBenchmarkBtn.disabled = false;
    }
  });

  function updateHardwareTelemetry(tel) {
    if (!esp32TelemetryLine || !esp32StatusPill) {
      return;
    }
    if (!tel) {
      esp32StatusPill.classList.remove("ok", "warn");
      esp32StatusPill.textContent = "Disconnected";
      esp32TelemetryLine.textContent = "RTT: -- ms | Hits: 0 | Fallbacks: 0";
      return;
    }
    const rttText =
      typeof tel.last_rtt_ms === "number" ? `${tel.last_rtt_ms.toFixed(1)} ms` : "-- ms";
    const hits = Number(tel.hardware_hits || 0);
    const fallbacks = Number(tel.fallback_count || 0);
    esp32TelemetryLine.textContent = `RTT: ${rttText} | Hits: ${hits} | Fallbacks: ${fallbacks}`;
    esp32StatusPill.classList.remove("ok", "warn");
    if (tel.circuit_open || fallbacks > hits || !tel.connected) {
      esp32StatusPill.textContent = "Fallback Mode";
      esp32StatusPill.classList.add("warn");
    } else {
      esp32StatusPill.textContent = "Connected";
      esp32StatusPill.classList.add("ok");
    }
  }

  if (esp32Transport) {
    esp32Transport.addEventListener("change", () => {
      const isBle = esp32Transport.value === "ble_uart";
      if (esp32WifiFields) {
        esp32WifiFields.classList.toggle("hidden", isBle);
      }
      if (esp32BleFields) {
        esp32BleFields.classList.toggle("hidden", !isBle);
      }
    });
  }

  if (connectEsp32Btn) {
    connectEsp32Btn.addEventListener("click", async () => {
      connectEsp32Btn.disabled = true;
      setPluginError("");
      try {
        const body = {
          transport: esp32Transport ? esp32Transport.value : "wifi_http",
          host: esp32Host ? esp32Host.value.trim() : "192.168.4.1",
          port: Number(esp32Port ? esp32Port.value : 80),
          ble_device_name: esp32BleName ? esp32BleName.value.trim() : "ElevatorESP32",
          timeout_ms: Number(esp32TimeoutMs ? esp32TimeoutMs.value : 250),
          select_immediately: true,
        };
        const resp = await fetch("/api/allocators/esp32", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        });
        if (!resp.ok) {
          throw new Error(await readErrorDetail(resp));
        }
        const status = await resp.json();
        if (esp32StatusPill) {
          esp32StatusPill.classList.remove("ok", "warn");
          esp32StatusPill.textContent = status.health_ok ? "Connected" : "Fallback Mode";
          esp32StatusPill.classList.add(status.health_ok ? "ok" : "warn");
        }
        if (esp32TelemetryLine) {
          esp32TelemetryLine.textContent = status.detail || "ESP32 registered";
        }
        await refreshAllocators();
        if (status.allocator_id) {
          allocatorSelect.value = status.allocator_id;
          if (onAllocatorChanged) {
            onAllocatorChanged({ id: status.allocator_id, name: "ESP32HardwareAllocator" });
          }
        }
      } catch (err) {
        setPluginError(String(err.message || err));
      } finally {
        connectEsp32Btn.disabled = false;
      }
    });
  }

  return {
    refreshAllocators,
    syncActiveId,
    updateHardwareTelemetry,
  };
}
