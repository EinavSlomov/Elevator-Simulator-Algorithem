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

export function createScoreboardController({ onAllocatorChanged, onNotifyError }) {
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

  let registeredAllocators = [];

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
    const activeId = data.active_allocator_id || "smart_dd";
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

  runBenchmarkBtn.addEventListener("click", async () => {
    runBenchmarkBtn.disabled = true;
    benchmarkStatus.textContent = "Running headless simulations across all algorithms...";
    try {
      const ids = registeredAllocators.map((a) => a.id);
      const resp = await fetch("/api/benchmark", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(ids.length > 0 ? { allocator_ids: ids } : {}),
      });
      if (!resp.ok) {
        throw new Error(await readErrorDetail(resp));
      }
      const data = await resp.json();
      renderBenchmarkResults(data);
      benchmarkStatus.textContent = `Benchmarked ${data.results.length} algorithms on ${data.request_count} requests.`;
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
