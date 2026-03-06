const state = {
  runs: [],
  selectedRunId: "",
  currentRun: null,
  liveTimer: null,
  councilData: null,
  leaderboardVisible: false,
  leaderboardData: null,
  leaderboardSortField: "pass_rate",
  leaderboardSortDir: "desc",
  focusIndex: -1,
  benchmarks: [],
};

// XSS-safe HTML escaping
function escapeHtml(str) {
  const div = document.createElement("div");
  div.textContent = str;
  return div.innerHTML;
}

// DOM refs matched to current index.html structure
const runListEl = document.getElementById("runList");
const emptyState = document.getElementById("emptyState");
const runDetail = document.getElementById("runDetail");
const runTitle = document.getElementById("runTitle");
const runMeta = document.getElementById("runMeta");
const summaryGrid = document.getElementById("summaryGrid");
const focusBuckets = document.getElementById("focusBuckets");
const agentOutput = document.getElementById("agentOutput");
const packetPreview = document.getElementById("packetPreview");
const dmuxStream = document.getElementById("dmuxStream");
const globalStatusText = document.getElementById("globalStatusText");
const globalStatusDot = document.getElementById("globalStatusDot");
const streamStatusText = document.getElementById("streamStatusText");
const refreshRunsBtn = document.getElementById("refreshRuns");
const artifactTrail = document.getElementById("artifactTrail");

// Modal refs
const launchModal = document.getElementById("launchModal");
const openLaunchModalBtn = document.getElementById("openLaunchModalBtn");
const cancelLaunchBtn = document.getElementById("cancelLaunchBtn");
const launchForm = document.getElementById("launchForm");
const runIdInput = document.getElementById("runIdInput");
const submitLaunchBtn = document.getElementById("submitLaunchBtn");

// Provider SVG logos (small, inline)
const providerLogos = {
  openai: `<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><defs><linearGradient id="g1" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#6de6ff"/><stop offset="100%" stop-color="#20d0c2"/></linearGradient></defs><circle cx="32" cy="32" r="30" fill="url(#g1)"/><path d="M32 4L20 28h14l-2 28L44 20H30L32 4z" fill="#081019"/></svg>`,
  anthropic: `<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><defs><linearGradient id="g2" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#ffd29e"/><stop offset="100%" stop-color="#ff7eb6"/></linearGradient></defs><rect x="4" y="4" width="56" height="56" rx="10" fill="url(#g2)"/><path d="M16 14h9.5c10 0 18 8 18 18s-8 18-18 18H16V14zm4 30h5c8.3 0 15-6.7 15-15S33.3 14 25 14H20v30z" fill="#0a1420"/></svg>`,
  google: `<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><defs><linearGradient id="g3" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#7fd1ff"/><stop offset="100%" stop-color="#7cffb8"/></linearGradient></defs><circle cx="32" cy="32" r="30" fill="url(#g3)"/><path d="M16 20h20v8H26c-1 5 2 10 7 10 2 0 3.7-.8 5-2l6 5c-3 3-6.8 5-11 5-9 0-16-7-16-16 0-1 .1-2 .2-3h20.8z" fill="#081018"/></svg>`,
  meta: `<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><defs><linearGradient id="g4" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#a9d4ff"/><stop offset="100%" stop-color="#9ad0ff"/></linearGradient></defs><circle cx="32" cy="32" r="30" fill="url(#g4)"/><path d="M20 22h24v4H20zm0 8h24v4H20zm0 8h24v4H20z" fill="#081019"/></svg>`,
  deepseek: `<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><defs><linearGradient id="g5" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#d7b7ff"/><stop offset="100%" stop-color="#7ec8ff"/></linearGradient></defs><rect x="6" y="6" width="52" height="52" rx="14" fill="url(#g5)"/><text x="32" y="40" text-anchor="middle" font-size="22" font-family="Arial" fill="#081018">DS</text></svg>`,
  qwen: `<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><defs><linearGradient id="g6" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#ffd8a8"/><stop offset="100%" stop-color="#ff9f6b"/></linearGradient></defs><rect x="5" y="5" width="54" height="54" rx="16" fill="url(#g6)"/><path d="M16 32c0-9 7-16 16-16h8v8h-8c-4.4 0-8 3.6-8 8s3.6 8 8 8h8v8h-8c-9 0-16-7-16-16z" fill="#09121d"/></svg>`,
  mistral: `<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><defs><linearGradient id="g7" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#f0d16a"/><stop offset="100%" stop-color="#f0a06a"/></linearGradient></defs><circle cx="32" cy="32" r="30" fill="url(#g7)"/><path d="M18 18h28v6H18zm0 11h28v6H18zm0 11h28v6H18z" fill="#081018"/></svg>`,
  unknown: `<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><circle cx="32" cy="32" r="30" fill="#1f3a56"/><path d="M26 22h10v20H26zm0 24h10v6H26z" fill="#d4ecff"/></svg>`,
};

function providerFromModel(model) {
  const v = (model || "").toLowerCase();
  if (v.includes("gpt") || v.includes("openai") || v.includes("o1") || v.includes("o3")) return "openai";
  if (v.includes("claude") || v.includes("anthropic")) return "anthropic";
  if (v.includes("gemini") || v.includes("google") || v.includes("gemma")) return "google";
  if (v.includes("llama")) return "meta";
  if (v.includes("deepseek")) return "deepseek";
  if (v.includes("qwen")) return "qwen";
  if (v.includes("mistral")) return "mistral";
  return "unknown";
}

function setProvider(node, provider) {
  node.innerHTML = providerLogos[provider] || providerLogos.unknown;
}

function makeMetric(label, value) {
  const box = document.createElement("div");
  box.className = "metric";
  const l = document.createElement("span");
  l.className = "metric-label";
  l.textContent = label;
  const val = document.createElement("span");
  val.className = "metric-val";
  val.textContent = value;
  box.append(l, val);
  return box;
}

function setGlobalStatus(text, mode) {
  if (globalStatusText) globalStatusText.textContent = text;
  if (globalStatusDot) {
    if (mode === "live") {
      globalStatusDot.classList.add("live");
    } else {
      globalStatusDot.classList.remove("live");
    }
  }
}

// --- Toast notification (replaces alert()) ---
function showToast(message, level) {
  const existing = document.querySelector(".toast-msg");
  if (existing) existing.remove();
  const el = document.createElement("div");
  el.className = "toast-msg";
  el.setAttribute("role", "alert");
  el.setAttribute("aria-live", "polite");
  el.style.cssText = `position:fixed;bottom:24px;right:24px;z-index:2000;padding:10px 16px;border-radius:8px;font-size:13px;max-width:400px;backdrop-filter:blur(20px);-webkit-backdrop-filter:blur(20px);border:1px solid var(--stroke);animation:fadeIn 0.3s ease-out;`;
  if (level === "error") {
    el.style.background = "rgba(244, 91, 105, 0.2)";
    el.style.color = "var(--accent)";
  } else {
    el.style.background = "rgba(128, 255, 128, 0.15)";
    el.style.color = "var(--positive)";
  }
  el.textContent = message;
  document.body.appendChild(el);
  setTimeout(() => el.remove(), 5000);
}

// --- Sidebar sparkline ---
function renderSidebarSparkline(run) {
  const history = run.pass_rate_history;
  if (!Array.isArray(history) || history.length < 2) return "";
  const w = 48, h = 14;
  const points = history.slice(-10);
  const max = Math.max(...points, 1);
  const min = Math.min(...points, 0);
  const range = max - min || 1;
  const coords = points.map((val, i) => {
    const x = (i / (points.length - 1)) * w;
    const y = h - ((val - min) / range) * (h - 2) - 1;
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  });
  const improving = points[points.length - 1] >= points[0];
  const color = improving ? "var(--positive)" : "var(--accent)";
  const lastCoord = coords[coords.length - 1].split(",");
  return `<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" fill="none" xmlns="http://www.w3.org/2000/svg"><polyline points="${coords.join(" ")}" stroke="${color}" stroke-width="1.5" fill="none" stroke-linecap="round" stroke-linejoin="round"/><circle cx="${lastCoord[0]}" cy="${lastCoord[1]}" r="1.5" fill="${color}"/></svg>`;
}

// --- Pass-rate sparkline for leaderboard ---
function renderPassRateSparkline(history) {
  if (!Array.isArray(history) || history.length < 2) return "";
  const w = 50, h = 16;
  const points = history.slice(-10);
  const max = Math.max(...points, 1);
  const min = Math.min(...points, 0);
  const range = max - min || 1;
  const coords = points.map((val, i) => {
    const x = (i / (points.length - 1)) * w;
    const y = h - ((val - min) / range) * (h - 2) - 1;
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  });
  const improving = points[points.length - 1] >= points[0];
  const color = improving ? "#80FF80" : "#F45B69";
  const lastCoord = coords[coords.length - 1].split(",");
  return `<span class="pass-rate-sparkline"><svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" fill="none" xmlns="http://www.w3.org/2000/svg"><polyline points="${coords.join(" ")}" stroke="${color}" stroke-width="1.5" fill="none" stroke-linecap="round" stroke-linejoin="round"/><circle cx="${lastCoord[0]}" cy="${lastCoord[1]}" r="2" fill="${color}"/></svg></span>`;
}

// --- Delete run ---
function deleteRun(runId, event) {
  if (event) {
    event.stopPropagation();
    event.preventDefault();
  }
  if (!confirm(`Delete run "${runId}"? This cannot be undone.`)) return;
  fetch(`/api/run/${encodeURIComponent(runId)}`, { method: "DELETE" })
    .then((r) => r.json())
    .then((data) => {
      if (data.status === "ok" || data.status === "not_found") {
        showToast(`Run ${runId} deleted`, "ok");
        if (state.selectedRunId === runId) {
          state.selectedRunId = "";
          runDetail.classList.add("hidden");
          emptyState.classList.remove("hidden");
        }
        loadRuns();
      } else {
        showToast(`Delete failed: ${data.status || "unknown error"}`, "error");
      }
    })
    .catch((err) => {
      showToast(`Delete error: ${err.message}`, "error");
    });
}

// --- Sidebar run list ---
function renderRunRows() {
  runListEl.innerHTML = "";
  if (!state.runs.length) {
    const p = document.createElement("p");
    p.className = "empty-state-text";
    p.textContent = "No runs discovered.";
    runListEl.appendChild(p);
    return;
  }
  const template = document.getElementById("runRowTemplate");
  state.runs.forEach((run, index) => {
    const row = template.content.firstElementChild.cloneNode(true);
    const provider = providerFromModel(run.model);
    row.dataset.runId = run.run_id;
    row.className = `run-row${run.run_id === state.selectedRunId ? " active" : ""}${index === state.focusIndex ? " focused" : ""}`;
    row.onclick = () => selectRun(run.run_id);
    setProvider(row.querySelector(".provider-badge"), provider);
    row.querySelector(".run-id").textContent = run.run_id;
    var benchLabel = run.benchmark_key && run.benchmark_key !== "swe_rebench" ? run.benchmark_key : (run.resolved_rebench_dataset || "swe-rebench");
    row.querySelector(".run-subtitle").textContent = (run.model || "Unknown") + " \u00b7 " + benchLabel;
    row.querySelector(".run-pill").textContent = run.status || "unknown";

    // Sidebar sparkline
    const sparklineEl = row.querySelector(".sidebar-sparkline");
    if (sparklineEl) {
      const sparkHtml = renderSidebarSparkline(run);
      if (sparkHtml) {
        sparklineEl.innerHTML = sparkHtml;
      } else {
        sparklineEl.remove();
      }
    }

    // Delete button
    const deleteBtn = row.querySelector(".run-delete-btn");
    if (deleteBtn) {
      deleteBtn.addEventListener("click", (e) => deleteRun(run.run_id, e));
    }

    runListEl.appendChild(row);
  });
}

// --- Artifact trail (XSS-safe: no innerHTML with user data) ---
function renderArtifactTrail(run) {
  artifactTrail.innerHTML = "";
  const files = run.dmux_council?.files || {};
  const paths = [
    { label: "Summary", path: run.summary_path },
    { label: "Prompt", path: files.council_prompt },
    { label: "Focus", path: files.council_focus },
    { label: "Plan", path: files.council_plan },
  ];
  const copySvg = '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="9" width="13" height="13" rx="2" ry="2"></rect><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"></path></svg>';

  paths.forEach((item) => {
    if (!item.path) return;
    const filename = item.path.split("/").pop();
    const chip = document.createElement("div");
    chip.className = "artifact-chip";

    const labelSpan = document.createElement("span");
    labelSpan.textContent = item.label;
    const pathSpan = document.createElement("span");
    pathSpan.textContent = filename;
    pathSpan.title = item.path;
    const copyBtn = document.createElement("button");
    copyBtn.className = "artifact-copy";
    copyBtn.title = "Copy path";
    copyBtn.innerHTML = copySvg;
    copyBtn.addEventListener("click", () => {
      navigator.clipboard.writeText(item.path)
        .then(() => showToast("Path copied", "ok"))
        .catch(() => showToast("Copy failed", "error"));
    });

    chip.append(labelSpan, pathSpan, copyBtn);
    artifactTrail.appendChild(chip);
  });
}

// --- Detail rendering ---
function renderSummary(run) {
  state.currentRun = run;
  const focusGroups = Array.isArray(run.focus_groups) ? run.focus_groups : [];
  const tweaks = Array.isArray(run.ranked_tweaks) ? run.ranked_tweaks : [];

  runTitle.textContent = run.run_id;
  runMeta.textContent = `${run.model || "Unknown model"} \u00b7 ${run.resolved_rebench_dataset || "swe-rebench"} \u00b7 Fails: ${run.raw_failed_rows || 0}`;

  // Metrics grid
  summaryGrid.innerHTML = "";
  summaryGrid.appendChild(makeMetric("Focus Groups", String(run.dmux_council?.focus_groups || 0)));
  summaryGrid.appendChild(makeMetric("Packets", String(run.dmux_council?.packets || 0)));
  summaryGrid.appendChild(makeMetric("Selected", String(run.dmux_council?.selected_packets || 0)));
  summaryGrid.appendChild(makeMetric("Total Rows", String(run.raw_total_rows || 0)));
  summaryGrid.appendChild(makeMetric("Dispatch", run.dmux_council?.dispatch_status || "n/a"));
  summaryGrid.appendChild(makeMetric("Top Pane", run.dmux_council?.pane_id || "unknown"));

  renderArtifactTrail(run);

  // Focus buckets
  focusBuckets.innerHTML = "";
  if (!focusGroups.length) {
    const p = document.createElement("p");
    p.className = "empty-state-text";
    p.textContent = "No focus buckets available.";
    focusBuckets.appendChild(p);
  } else {
    const bucketTpl = document.getElementById("bucketTemplate");
    focusGroups.forEach((bucket) => {
      const node = bucketTpl.content.firstElementChild.cloneNode(true);
      node.querySelector(".item-title").textContent = bucket.root_cause_category;
      node.querySelector(".item-badge").textContent = `${bucket.failure_count || 0} fails`;
      node.querySelector(".item-desc").textContent = (bucket.why_real_world || "").slice(0, 220);
      const taskList = node.querySelector(".item-sublist");
      const taskItems = Array.isArray(bucket.task_name_frequency) ? bucket.task_name_frequency : [];
      taskItems.slice(0, 5).forEach((task) => {
        const li = document.createElement("li");
        li.textContent = `${task.task_name || "unknown"} \u00d7 ${task.count || 0}`;
        taskList.appendChild(li);
      });
      focusBuckets.appendChild(node);
    });
  }

  // Ranked tweaks
  agentOutput.innerHTML = "";
  if (!tweaks.length) {
    const p = document.createElement("p");
    p.className = "empty-state-text";
    p.textContent = "No ranked tweaks received yet.";
    agentOutput.appendChild(p);
  } else {
    const tweakTpl = document.getElementById("tweakTemplate");
    tweaks.slice(0, 18).forEach((entry) => {
      const node = tweakTpl.content.firstElementChild.cloneNode(true);
      node.querySelector(".tweak-priority").textContent = `P${entry.priority || "?"}`;
      node.querySelector(".item-title").textContent = entry.title || "No title";
      node.querySelector(".tweak-scope").textContent = `${entry.impact_scope || "n/a"} \u00b7 ${entry.impacted_module || "n/a"}`;
      node.querySelector(".tweak-acceptance").textContent = entry.acceptance_check || "n/a";
      node.querySelector(".tweak-effect").textContent = entry.expected_behavioral_metric_effect || "n/a";
      node.querySelector(".tweak-evidence").textContent = Array.isArray(entry.evidence_refs) ? entry.evidence_refs.join(", ") : "n/a";
      if (entry.benchmaxing_warning) {
        const w = node.querySelector(".tweak-warning");
        w.classList.remove("hidden");
        w.querySelector(".warning-text").textContent = entry.benchmaxing_warning;
      }
      agentOutput.appendChild(node);
    });
  }

  // Candidate packets
  packetPreview.innerHTML = "";
  const packets = Array.isArray(run.packet_preview) ? run.packet_preview : [];
  if (!packets.length) {
    const p = document.createElement("p");
    p.className = "empty-state-text";
    p.textContent = "No packet previews.";
    packetPreview.appendChild(p);
  } else {
    const packetTpl = document.getElementById("packetTemplate");
    packets.slice(0, 12).forEach((packet) => {
      const node = packetTpl.content.firstElementChild.cloneNode(true);
      node.querySelector(".priority-badge").textContent = `Score ${packet.real_world_priority || 0}`;
      node.querySelector(".domain-badge").textContent = packet.root_cause_domain || "domain";
      node.querySelector(".item-title").textContent = `${packet.task_name || "unknown"} \u00b7 ${packet.root_cause_category || "unknown reason"}`;
      node.querySelector(".secondary-line").textContent = `verifier_fail=${packet.verifier_fail_to_pass_failures || 0} tool_calls=${packet.tool_call_count || 0} results=${packet.tool_result_count || 0}`;
      packetPreview.appendChild(node);
    });
  }
}

// --- Live stream polling (race-condition safe) ---
function renderLive() {
  if (!state.selectedRunId) return;
  const targetRunId = state.selectedRunId;
  fetch(`/api/live/${encodeURIComponent(targetRunId)}`)
    .then((r) => r.json())
    .then((payload) => {
      // Guard: only apply if still viewing the same run
      if (state.selectedRunId !== targetRunId) return;
      if (!payload || payload.status !== "ok") {
        dmuxStream.textContent = `Live status: ${payload?.status || "failed"}`;
        if (streamStatusText) streamStatusText.textContent = "Offline";
        return;
      }
      const capture = payload.capture || {};
      const marker = capture.marker_seen ? " \u00b7 Marker Seen" : "";
      dmuxStream.textContent = capture.excerpt || "[No dmux pane output yet.]";
      if (streamStatusText) {
        streamStatusText.textContent = `Pane ${payload.pane_id || "unknown"}${marker}`;
      }
    })
    .catch((err) => {
      if (state.selectedRunId !== targetRunId) return;
      dmuxStream.textContent = `Live error: ${err.message}`;
      if (streamStatusText) streamStatusText.textContent = "Error";
    });
}

// --- Run selection ---
function selectRun(runId) {
  state.selectedRunId = runId;
  if (state.liveTimer) {
    clearInterval(state.liveTimer);
    state.liveTimer = null;
  }
  // Hide leaderboard if visible
  state.leaderboardVisible = false;
  var lbPanel = document.getElementById("leaderboardPanel");
  var lbToggle = document.getElementById("leaderboardToggle");
  if (lbPanel) lbPanel.classList.add("hidden");
  if (lbToggle) lbToggle.classList.remove("active");

  setGlobalStatus("Loading run...", "idle");
  fetch(`/api/run?id=${encodeURIComponent(runId)}`)
    .then((r) => r.json())
    .then((payload) => {
      if (!payload || payload.status !== "ok") throw new Error(payload?.status || "failed");
      renderRunRows();
      renderSummary(payload.run);
      emptyState.classList.add("hidden");
      runDetail.classList.remove("hidden");
      setGlobalStatus("Streaming", "live");
      renderLive();
      state.liveTimer = setInterval(renderLive, 5000);
    })
    .catch((err) => {
      clearInterval(state.liveTimer);
      runDetail.classList.add("hidden");
      emptyState.classList.remove("hidden");
      const emptyP = emptyState.querySelector("p");
      if (emptyP) emptyP.textContent = `Unable to load run: ${escapeHtml(err.message)}`;
      setGlobalStatus("Offline", "idle");
      state.selectedRunId = "";
      renderRunRows();
    });
}

// --- Run list loading ---
function loadRuns() {
  refreshRunsBtn.disabled = true;
  setGlobalStatus("Loading runs...", "idle");
  fetch("/api/runs")
    .then((r) => r.json())
    .then((payload) => {
      state.runs = Array.isArray(payload.runs) ? payload.runs : [];
      renderRunRows();
      setGlobalStatus(`${state.runs.length} runs available`, "idle");
      const search = new URLSearchParams(window.location.search).get("run");
      if (!state.selectedRunId && search) {
        const selected = state.runs.find((run) => run.run_id === search);
        if (selected) { selectRun(selected.run_id); return; }
      }
      if (!state.selectedRunId && state.runs.length > 0) {
        selectRun(state.runs[0].run_id);
      }
    })
    .catch((err) => {
      state.runs = [];
      runListEl.innerHTML = "";
      const p = document.createElement("p");
      p.className = "empty-state-text";
      p.style.color = "var(--warning)";
      p.textContent = `Failed to load runs: ${err.message}`;
      runListEl.appendChild(p);
      setGlobalStatus("Error loading runs", "idle");
      emptyState.classList.remove("hidden");
      runDetail.classList.add("hidden");
    })
    .finally(() => { refreshRunsBtn.disabled = false; });
}

refreshRunsBtn.onclick = loadRuns;

function loadBenchmarks() {
  fetch("/api/benchmarks")
    .then(function(r) { return r.json(); })
    .then(function(data) {
      if (data.status === "ok" && Array.isArray(data.benchmarks)) {
        state.benchmarks = data.benchmarks;
        var select = document.getElementById("benchmarkSelect");
        if (select) {
          select.innerHTML = "";
          data.benchmarks.forEach(function(b) {
            var opt = document.createElement("option");
            opt.value = b.key;
            opt.textContent = b.label + " (" + b.category + ")";
            select.appendChild(opt);
          });
        }
      }
    })
    .catch(function() {});
}

// --- Focus navigation (j/k keyboard, optimized) ---
function moveFocus(delta) {
  if (!state.runs.length) return;
  const rows = runListEl.querySelectorAll(".run-row");
  if (!rows.length) return;

  // Remove focused from previous
  const prevRow = rows[state.focusIndex];
  if (prevRow) prevRow.classList.remove("focused");

  // Compute new index
  if (state.focusIndex < 0) {
    state.focusIndex = delta > 0 ? 0 : state.runs.length - 1;
  } else {
    state.focusIndex = Math.max(0, Math.min(state.runs.length - 1, state.focusIndex + delta));
  }

  // Add focused to new
  const newRow = rows[state.focusIndex];
  if (newRow) {
    newRow.classList.add("focused");
    newRow.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }
}

function selectFocused() {
  if (state.focusIndex >= 0 && state.focusIndex < state.runs.length) {
    selectRun(state.runs[state.focusIndex].run_id);
  }
}

// --- Focus trap for modals ---
function trapFocus(element) {
  const focusableSelector = 'button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

  function handleKeyDown(e) {
    if (e.key !== "Tab") return;
    const focusable = Array.from(element.querySelectorAll(focusableSelector)).filter(el => el.offsetParent !== null);
    if (!focusable.length) return;
    const first = focusable[0];
    const last = focusable[focusable.length - 1];
    if (e.shiftKey) {
      if (document.activeElement === first) {
        e.preventDefault();
        last.focus();
      }
    } else {
      if (document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    }
  }

  element.addEventListener("keydown", handleKeyDown);
  // Focus first focusable element
  requestAnimationFrame(() => {
    const focusable = element.querySelectorAll(focusableSelector);
    if (focusable.length) focusable[0].focus();
  });

  return function cleanup() {
    element.removeEventListener("keydown", handleKeyDown);
  };
}

// --- Modal (macOS sheet style, uses .active class) ---
let modalFocusTrapCleanup = null;

function generateRunId() {
  const d = new Date();
  const pad = (n) => String(n).padStart(2, "0");
  return `rebench-improve-${d.getFullYear()}${pad(d.getMonth() + 1)}${pad(d.getDate())}-${pad(d.getHours())}${pad(d.getMinutes())}${pad(d.getSeconds())}`;
}

function openModal() {
  runIdInput.value = generateRunId();
  launchModal.classList.add("active");
  const sheet = document.getElementById("launchSheet");
  if (sheet) {
    modalFocusTrapCleanup = trapFocus(sheet);
  }
}

function closeModal() {
  launchModal.classList.remove("active");
  if (modalFocusTrapCleanup) {
    modalFocusTrapCleanup();
    modalFocusTrapCleanup = null;
  }
}

openLaunchModalBtn.onclick = openModal;
cancelLaunchBtn.onclick = closeModal;

launchModal.onclick = (e) => {
  if (e.target === launchModal) closeModal();
};

// --- Keyboard shortcuts ---
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") closeModal();

  // Don't intercept when typing in inputs
  const tag = (e.target.tagName || "").toLowerCase();
  if (tag === "input" || tag === "textarea" || tag === "select") return;

  if (e.key === "j") {
    e.preventDefault();
    moveFocus(1);
  } else if (e.key === "k") {
    e.preventDefault();
    moveFocus(-1);
  } else if (e.key === "Enter") {
    e.preventDefault();
    selectFocused();
  } else if (e.key === "n") {
    e.preventDefault();
    openModal();
  } else if (e.key === "r") {
    e.preventDefault();
    loadRuns();
  }
});

// --- Poll-until-visible after launch ---
function pollForRun(runId, attempts, delay) {
  if (attempts <= 0) {
    showToast(`Run ${runId} not yet visible`, "error");
    return;
  }
  fetch("/api/runs")
    .then((r) => r.json())
    .then((payload) => {
      const runs = Array.isArray(payload.runs) ? payload.runs : [];
      const found = runs.find((r) => r.run_id === runId);
      if (found) {
        state.runs = runs;
        renderRunRows();
        selectRun(runId);
      } else {
        setTimeout(() => pollForRun(runId, attempts - 1, delay), delay);
      }
    })
    .catch(() => {
      setTimeout(() => pollForRun(runId, attempts - 1, delay), delay);
    });
}

launchForm.onsubmit = (e) => {
  e.preventDefault();
  const formData = new FormData(launchForm);
  const runId = formData.get("run_id");
  const model = formData.get("model");
  const workers = formData.get("workers");
  const benchmarkKey = formData.get("benchmark_key") || "swe_rebench";

  submitLaunchBtn.disabled = true;
  submitLaunchBtn.textContent = "Starting...";

  fetch("/api/run/start", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ run_id: runId, model, workers: parseInt(workers, 10), benchmark_key: benchmarkKey }),
  })
    .then((r) => r.json())
    .then((data) => {
      if (data.status === "ok") {
        closeModal();
        showToast(`Run ${runId} launched`, "ok");
        // Poll until the run appears instead of hardcoded delay
        pollForRun(runId, 10, 500);
      } else {
        showToast(`Failed to start run: ${escapeHtml(data.error || data.status)}`, "error");
      }
    })
    .catch((err) => {
      showToast(`Error: ${escapeHtml(err.message)}`, "error");
    })
    .finally(() => {
      submitLaunchBtn.disabled = false;
      submitLaunchBtn.textContent = "Start Run";
    });
};

// --- Tab switching ---
const tabOverview = document.getElementById("tabOverview");
const tabCouncil = document.getElementById("tabCouncil");
const overviewTab = document.getElementById("overviewTab");
const councilTab = document.getElementById("councilTab");
const councilSwimlanes = document.getElementById("councilSwimlanes");
const councilSummaryEl = document.getElementById("councilSummary");

function switchTab(tab) {
  if (tab === "overview") {
    tabOverview.classList.add("active");
    tabCouncil.classList.remove("active");
    overviewTab.classList.remove("hidden");
    councilTab.classList.add("hidden");
  } else if (tab === "council") {
    tabCouncil.classList.add("active");
    tabOverview.classList.remove("active");
    councilTab.classList.remove("hidden");
    overviewTab.classList.add("hidden");
    fetchCouncilReplay();
  }
}

tabOverview.onclick = () => switchTab("overview");
tabCouncil.onclick = () => switchTab("council");

// --- Council Replay ---
function fetchCouncilReplay() {
  fetch("/api/council-replay?last=20")
    .then((r) => r.json())
    .then((data) => {
      state.councilData = data;
      renderCouncilReplay(data);
    })
    .catch((err) => {
      councilSwimlanes.innerHTML = '<p style="color:var(--text-tertiary);font-size:13px;text-align:center;padding:20px;">Failed to load council replay.</p>';
    });
}

function renderCouncilReplay(data) {
  councilSwimlanes.innerHTML = "";
  const runs = Array.isArray(data.runs) ? data.runs : [];
  const tweaks = Array.isArray(data.tweaks) ? data.tweaks : [];
  const summary = data.summary || {};

  // Update summary text
  if (councilSummaryEl) {
    const parts = [];
    if (summary.total_tweaks_seen) parts.push(summary.total_tweaks_seen + " tweaks");
    if (summary.escalated) parts.push(summary.escalated + " escalated");
    if (summary.recurring) parts.push(summary.recurring + " recurring");
    if (summary.resolved) parts.push(summary.resolved + " resolved");
    if (summary.new) parts.push(summary.new + " new");
    councilSummaryEl.textContent = parts.join(" / ");
  }

  if (!tweaks.length) {
    councilSwimlanes.innerHTML = '<p style="color:var(--text-tertiary);font-size:13px;text-align:center;padding:20px;">No council tweaks found across runs.</p>';
    return;
  }

  // Run column headers
  if (runs.length > 0) {
    const headerRow = document.createElement("div");
    headerRow.className = "council-run-headers";
    runs.forEach((run) => {
      const h = document.createElement("div");
      h.className = "council-run-header";
      h.textContent = run.run_id;
      h.title = run.run_id;
      headerRow.appendChild(h);
    });
    councilSwimlanes.appendChild(headerRow);
  }

  // Tweak rows
  tweaks.forEach((tweak) => {
    const row = document.createElement("div");
    row.className = "council-row status-" + escapeHtml(tweak.status || "one-time");

    // Label section
    const label = document.createElement("div");
    label.className = "council-label";

    const titleEl = document.createElement("div");
    titleEl.className = "council-label-title";
    titleEl.textContent = tweak.title || "Untitled";
    titleEl.title = tweak.title || "";

    const moduleEl = document.createElement("div");
    moduleEl.className = "council-label-module";
    moduleEl.textContent = tweak.module || "unknown";

    label.append(titleEl, moduleEl);

    // Delta signal
    const delta = tweak.delta_signal || {};
    const deltaEl = document.createElement("span");
    deltaEl.className = "council-delta " + escapeHtml(delta.direction || "unchanged");
    if (delta.direction === "improved") {
      deltaEl.textContent = "+" + delta.delta + "%";
    } else if (delta.direction === "regressed") {
      deltaEl.textContent = delta.delta + "%";
    } else {
      deltaEl.textContent = "0%";
    }

    // Cells
    const cellsContainer = document.createElement("div");
    cellsContainer.className = "council-cells";

    const runDetail = Array.isArray(tweak.run_detail) ? tweak.run_detail : [];
    runDetail.forEach((rd) => {
      const cell = document.createElement("div");
      cell.className = "council-cell";
      cell.title = rd.run_id || "";

      if (rd.present) {
        // Determine cell color based on tweak status
        if (tweak.status === "escalated") {
          cell.classList.add("cell-escalated");
        } else if (tweak.status === "resolved") {
          cell.classList.add("cell-resolved");
        } else {
          cell.classList.add("cell-present");
        }
        // Show priority number
        if (rd.priority != null) {
          cell.textContent = String(rd.priority);
        }
      } else {
        cell.classList.add("cell-absent");
      }

      cellsContainer.appendChild(cell);
    });

    // Status badge
    const badge = document.createElement("span");
    badge.className = "council-status-badge";
    badge.textContent = tweak.status || "unknown";

    row.append(label, deltaEl, cellsContainer, badge);
    councilSwimlanes.appendChild(row);
  });
}

// --- Cost Sparkline ---
function renderCostSparkline(history) {
  if (!Array.isArray(history) || history.length < 2) return "";
  const values = history.map(function(h) { return h.cost_per_resolved; });
  const W = 60, H = 20;
  const minV = Math.min.apply(null, values);
  const maxV = Math.max.apply(null, values);
  const range = maxV - minV || 1;

  const points = values.map(function(v, i) {
    const x = (i / (values.length - 1)) * W;
    const y = H - ((v - minV) / range) * H;
    return x.toFixed(1) + "," + y.toFixed(1);
  });

  // Green if trending down (improving), red/highlight if up
  var trending = values[values.length - 1] <= values[0] ? "down" : "up";
  var strokeColor = trending === "down" ? "var(--positive)" : "var(--accent)";

  var lastX = (W).toFixed(1);
  var lastY = (H - ((values[values.length - 1] - minV) / range) * H).toFixed(1);

  return '<svg class="cost-sparkline" width="' + W + '" height="' + H + '" viewBox="0 0 ' + W + ' ' + H + '">'
    + '<polyline points="' + escapeHtml(points.join(" ")) + '" fill="none" stroke="' + strokeColor + '" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/>'
    + '<circle cx="' + lastX + '" cy="' + lastY + '" r="2" fill="' + strokeColor + '"/>'
    + '</svg>';
}

// --- Leaderboard ---
const leaderboardToggle = document.getElementById("leaderboardToggle");
const leaderboardPanel = document.getElementById("leaderboardPanel");
const leaderboardBody = document.getElementById("leaderboardBody");
const leaderboardEmpty = document.getElementById("leaderboardEmpty");
const lbSuiteFilter = document.getElementById("lbSuiteFilter");
const lbCategoryFilter = document.getElementById("lbCategoryFilter");
const leaderboardTable = document.getElementById("leaderboardTable");

function toggleLeaderboard() {
  state.leaderboardVisible = !state.leaderboardVisible;
  if (leaderboardToggle) leaderboardToggle.classList.toggle("active", state.leaderboardVisible);

  if (state.leaderboardVisible) {
    // Hide run detail, show leaderboard
    if (runDetail) runDetail.classList.add("hidden");
    if (emptyState) emptyState.classList.add("hidden");
    if (leaderboardPanel) leaderboardPanel.classList.remove("hidden");
    fetchLeaderboard();
  } else {
    // Hide leaderboard, restore previous view
    if (leaderboardPanel) leaderboardPanel.classList.add("hidden");
    if (state.selectedRunId) {
      if (runDetail) runDetail.classList.remove("hidden");
    } else {
      if (emptyState) emptyState.classList.remove("hidden");
    }
  }
}

function fetchLeaderboard() {
  var suite = lbSuiteFilter ? lbSuiteFilter.value : "";
  var category = lbCategoryFilter ? lbCategoryFilter.value : "";
  var params = [];
  if (suite) params.push("suite=" + encodeURIComponent(suite));
  if (category) params.push("category=" + encodeURIComponent(category));
  var url = "/api/leaderboard" + (params.length ? "?" + params.join("&") : "");
  fetch(url)
    .then(function(r) { return r.json(); })
    .then(function(data) {
      if (data.status !== "ok") {
        showLeaderboardEmpty();
        return;
      }
      state.leaderboardData = data;
      // Populate suite filter
      if (lbSuiteFilter && data.suites) {
        var current = lbSuiteFilter.value;
        lbSuiteFilter.innerHTML = '<option value="">All Suites</option>';
        data.suites.forEach(function(s) {
          var opt = document.createElement("option");
          opt.value = s;
          opt.textContent = s;
          if (s === current) opt.selected = true;
          lbSuiteFilter.appendChild(opt);
        });
      }
      renderLeaderboard(data.entries || []);
    })
    .catch(function() {
      showLeaderboardEmpty();
    });
}

function showLeaderboardEmpty() {
  if (leaderboardBody) leaderboardBody.innerHTML = "";
  if (leaderboardEmpty) leaderboardEmpty.classList.remove("hidden");
  if (leaderboardTable) leaderboardTable.querySelector("thead").style.display = "none";
}

function renderLeaderboard(entries) {
  if (!leaderboardBody) return;

  if (!entries.length) {
    showLeaderboardEmpty();
    return;
  }

  if (leaderboardEmpty) leaderboardEmpty.classList.add("hidden");
  if (leaderboardTable) leaderboardTable.querySelector("thead").style.display = "";

  // Sort entries client-side based on current sort
  var sorted = entries.slice();
  var field = state.leaderboardSortField;
  var asc = state.leaderboardSortDir === "asc";
  sorted.sort(function(a, b) {
    var cmp = 0;
    if (field === "agent") {
      cmp = (a.agent || "").localeCompare(b.agent || "");
    } else if (field === "model") {
      cmp = (a.model || "").localeCompare(b.model || "");
    } else if (field === "pass_rate") {
      cmp = (a.pass_rate || 0) - (b.pass_rate || 0);
    } else if (field === "resolved") {
      cmp = (a.resolved || 0) - (b.resolved || 0);
    } else if (field === "cost_per_resolved") {
      var aCost = a.cost_per_resolved != null ? a.cost_per_resolved : 999999;
      var bCost = b.cost_per_resolved != null ? b.cost_per_resolved : 999999;
      cmp = aCost - bCost;
    } else if (field === "date") {
      cmp = (a.date || "").localeCompare(b.date || "");
    }
    return asc ? cmp : -cmp;
  });

  var useServerRanks = field === "pass_rate" && !asc;

  // Update sort indicator on column headers
  if (leaderboardTable) {
    leaderboardTable.querySelectorAll(".lb-th-sortable").forEach(function(th) {
      var col = th.dataset.lbSort;
      th.classList.remove("lb-sort-active", "lb-sort-asc", "lb-sort-desc");
      if (col === field) {
        th.classList.add("lb-sort-active", asc ? "lb-sort-asc" : "lb-sort-desc");
      }
    });
  }

  leaderboardBody.innerHTML = "";
  sorted.forEach(function(entry, idx) {
    var rank = useServerRanks ? entry.rank : idx + 1;
    var tr = document.createElement("tr");
    tr.dataset.runId = entry.run_id;
    tr.onclick = function() {
      state.leaderboardVisible = false;
      if (leaderboardToggle) leaderboardToggle.classList.remove("active");
      if (leaderboardPanel) leaderboardPanel.classList.add("hidden");
      selectRun(entry.run_id);
    };

    // Rank cell
    var tdRank = document.createElement("td");
    tdRank.style.textAlign = "center";
    var rankBadge = document.createElement("span");
    rankBadge.className = "lb-rank-badge";
    if (rank === 1) rankBadge.classList.add("lb-rank-1");
    else if (rank === 2) rankBadge.classList.add("lb-rank-2");
    else if (rank === 3) rankBadge.classList.add("lb-rank-3");
    else rankBadge.classList.add("lb-rank-default");
    rankBadge.textContent = String(rank);
    tdRank.appendChild(rankBadge);
    tr.appendChild(tdRank);

    // Agent cell
    var tdAgent = document.createElement("td");
    var agentWrap = document.createElement("div");
    agentWrap.className = "lb-agent-cell";
    var agentName = document.createElement("span");
    agentName.textContent = entry.agent || "Unknown";
    agentWrap.appendChild(agentName);
    if (entry.agent_type && entry.agent_type !== "default") {
      var typeBadge = document.createElement("span");
      typeBadge.className = "lb-agent-type-badge";
      typeBadge.textContent = entry.agent_type;
      agentWrap.appendChild(typeBadge);
    }
    if (entry.is_personal_best) {
      var star = document.createElement("span");
      star.className = "lb-personal-best";
      star.textContent = "\u2605";
      star.title = "Personal best";
      agentWrap.appendChild(star);
    }
    tdAgent.appendChild(agentWrap);
    tr.appendChild(tdAgent);

    // Model cell
    var tdModel = document.createElement("td");
    tdModel.className = "lb-model-cell";
    tdModel.textContent = entry.model || "unknown";
    tr.appendChild(tdModel);

    // Pass rate cell with bar + trend
    var tdRate = document.createElement("td");
    var rateWrap = document.createElement("div");
    rateWrap.className = "lb-pass-rate";

    var rateBar = document.createElement("div");
    rateBar.className = "lb-pass-rate-bar";
    var rateFill = document.createElement("div");
    rateFill.className = "lb-pass-rate-fill";
    var pct = Math.round((entry.pass_rate || 0) * 100);
    rateFill.style.width = pct + "%";
    if (pct >= 60) rateFill.classList.add("lb-pass-rate-high");
    else if (pct >= 30) rateFill.classList.add("lb-pass-rate-mid");
    else rateFill.classList.add("lb-pass-rate-low");
    rateBar.appendChild(rateFill);

    var rateText = document.createElement("span");
    rateText.className = "lb-pass-rate-text";
    rateText.textContent = (entry.pass_rate * 100).toFixed(1) + "%";

    rateWrap.appendChild(rateBar);
    rateWrap.appendChild(rateText);

    // Trend indicator
    if (entry.trend_direction && entry.trend_direction !== "none") {
      var trend = document.createElement("span");
      trend.className = "lb-trend";
      if (entry.trend_direction === "up") {
        trend.classList.add("lb-trend-up");
        trend.textContent = "\u25B2 +" + (entry.trend_delta * 100).toFixed(1) + "pp";
      } else if (entry.trend_direction === "down") {
        trend.classList.add("lb-trend-down");
        trend.textContent = "\u25BC " + (entry.trend_delta * 100).toFixed(1) + "pp";
      } else {
        trend.classList.add("lb-trend-flat");
        trend.textContent = "\u25C6 0.0pp";
      }
      rateWrap.appendChild(trend);
    }

    tdRate.appendChild(rateWrap);
    tr.appendChild(tdRate);

    // Resolved cell
    var tdResolved = document.createElement("td");
    tdResolved.className = "lb-resolved-cell";
    tdResolved.textContent = entry.resolved + " / " + entry.total;
    tr.appendChild(tdResolved);

    // Cost/Solve cell
    var tdCost = document.createElement("td");
    tdCost.className = "lb-cost-cell";
    if (entry.cost_per_resolved != null) {
      tdCost.textContent = "$" + entry.cost_per_resolved.toFixed(2);
    } else {
      tdCost.textContent = "-";
      tdCost.style.color = "var(--text-tertiary)";
    }
    tr.appendChild(tdCost);

    // Sparkline Trend cell
    var tdSparkline = document.createElement("td");
    tdSparkline.className = "lb-sparkline-cell";
    var sparkHtml = renderCostSparkline(entry.cost_efficiency_history);
    if (sparkHtml) {
      tdSparkline.innerHTML = sparkHtml;
    } else {
      tdSparkline.textContent = "-";
      tdSparkline.style.color = "var(--text-tertiary)";
    }
    tr.appendChild(tdSparkline);

    // Date cell
    var tdDate = document.createElement("td");
    tdDate.className = "lb-date-cell";
    tdDate.textContent = entry.date || "n/a";
    tr.appendChild(tdDate);

    leaderboardBody.appendChild(tr);
  });
}

// Leaderboard toggle button
if (leaderboardToggle) {
  leaderboardToggle.onclick = toggleLeaderboard;
}

// Suite filter change
if (lbSuiteFilter) {
  lbSuiteFilter.addEventListener("change", function() {
    if (state.leaderboardVisible) fetchLeaderboard();
  });
}

if (lbCategoryFilter) {
  lbCategoryFilter.addEventListener("change", function() {
    if (state.leaderboardVisible) fetchLeaderboard();
  });
}

// Column header sorting
if (leaderboardTable) {
  leaderboardTable.addEventListener("click", function(e) {
    var th = e.target.closest(".lb-th-sortable");
    if (!th) return;
    var field = th.dataset.lbSort;
    if (state.leaderboardSortField === field) {
      state.leaderboardSortDir = state.leaderboardSortDir === "desc" ? "asc" : "desc";
    } else {
      state.leaderboardSortField = field;
      // Default sort direction per field
      state.leaderboardSortDir = (field === "pass_rate" || field === "resolved") ? "desc" : "asc";
    }
    if (state.leaderboardData) {
      renderLeaderboard(state.leaderboardData.entries || []);
    }
  });
}

// --- Boot ---
loadRuns();
loadBenchmarks();
