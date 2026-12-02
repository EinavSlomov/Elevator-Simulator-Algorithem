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
  const uploadPluginBtn = document.getElementById("btn-upload-plugin");
  const pluginErrorBox = document.getElementById("plugin-error-box");
  const runBenchmarkBtn = document.getElementById("btn-run-benchmark");
  const benchmarkStatus = document.getElementById("benchmark-status");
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
      const tag = item.source === "uploaded" ? " [py]" : "";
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
      return;
    }

    const bestTotal = Math.min(...results.map((r) => Number(r.avg_total_time_s ?? Infinity)));
    const bestWait = Math.min(...results.map((r) => Number(r.avg_wait_time_s ?? Infinity)));

    benchmarkTbody.innerHTML = "";
    results.forEach((row, index) => {
      const tr = document.createElement("tr");
      if (index === 0) {
        tr.classList.add("bench-best-row");
      }

      const avgTotal = Number(row.avg_total_time_s || 0);
      const avgWait = Number(row.avg_wait_time_s || 0);
      const p95Wait = Number(row.p95_wait_time_s || 0);
      const reopens = Number(row.total_door_reopens || 0);
      const overflows = Number(row.capacity_overflow_count || 0);

      const tdName = document.createElement("td");
      tdName.textContent = row.algorithm_name || row.allocator_id || "unknown";
      tdName.title = `${tdName.textContent} (${Number(row.total_distance_m || 0).toFixed(0)}m)`;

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

  return {
    refreshAllocators,
    syncActiveId,
  };
}
