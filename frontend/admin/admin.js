"use strict";

const adminState = {
  metrics: null,
  settings: null,
  history: [],
  apps: [],
  audit: [],
  aliases: {},
  prefs: {},
  routines: [],
  activeView: "dashboard",
  ws: null,
  adminToken: localStorage.getItem("kurama_admin_token") || "",
};

function authHeaders() {
  const h = { "Content-Type": "application/json" };
  if (adminState.adminToken) h["X-Kurama-Token"] = adminState.adminToken;
  return h;
}

async function apiFetch(url, options = {}) {
  const res = await fetch(url, {
    headers: { ...authHeaders(), ...(options.headers || {}) },
    ...options,
  });
  if (res.status === 401) {
    const token = window.prompt("Admin token required (X-Kurama-Token):") || "";
    if (token) {
      adminState.adminToken = token;
      localStorage.setItem("kurama_admin_token", token);
      return apiFetch(url, options);
    }
  }
  if (!res.ok) {
    throw new Error((await res.text()) || `HTTP ${res.status}`);
  }
  return res.json();
}

function escapeHtml(val) {
  const div = document.createElement("div");
  div.textContent = String(val ?? "");
  return div.innerHTML;
}

function formatUptime(sec) {
  const s = Math.max(0, Number(sec || 0));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const rem = s % 60;
  return h > 0 ? `${h}h ${m}m` : `${m}m ${rem}s`;
}

function formatLatency(ms) {
  const n = Number(ms || 0);
  if (n >= 1000) return `${(n / 1000).toFixed(2)}s`;
  return `${Math.round(n)}ms`;
}

function relativeTime(iso) {
  if (!iso) return "";
  const diff = Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 1000));
  if (diff < 60) return `${diff}s ago`;
  if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
  if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`;
  return `${Math.floor(diff / 86400)}d ago`;
}

function switchView(viewId) {
  adminState.activeView = viewId;
  document.querySelectorAll(".nav-btn[data-view]").forEach((btn) => {
    btn.classList.toggle("is-active", btn.dataset.view === viewId);
  });
  document.querySelectorAll(".view-panel").forEach((panel) => {
    panel.hidden = panel.id !== `view-${viewId}`;
  });
  if (viewId === "chat-logs") loadHistory();
  if (viewId === "knowledge") loadKnowledge();
  if (viewId === "analytics") loadAudit();
  if (viewId === "system-health") loadSystemHealth();
}

function renderDashboard(data) {
  adminState.metrics = data;
  const { uptime_seconds, status, system_stats, analytics, settings } = data;
  adminState.settings = settings;

  document.getElementById("server-dot").classList.remove("is-off");
  document.getElementById("server-label").textContent = "Server Online";
  document.getElementById("uptime-readout").textContent = `Uptime: ${formatUptime(uptime_seconds)}`;

  const wakeOn = Boolean(status.wake_word_enabled);
  const wakeBtn = document.getElementById("sidebar-wake-toggle");
  wakeBtn.setAttribute("aria-checked", wakeOn ? "true" : "false");
  document.getElementById("sidebar-wake-state").textContent = wakeOn ? "ON" : "OFF";

  const provText = status.active_provider === "local_fallback"
    ? "local intent (add key)"
    : `${status.active_provider} · ${status.effective_model}`;
  document.getElementById("header-provider-pill").textContent = `admin · ${provText}`;
  document.getElementById("perf-provider-badge").textContent = status.active_provider;

  // KPI cards
  document.getElementById("kpi-chats").textContent = String(analytics.total_chats);
  document.getElementById("kpi-chats-today").textContent = `+${analytics.today_chats} today`;
  document.getElementById("kpi-apps").textContent = String(status.apps_indexed || 0);
  document.getElementById("kpi-success").textContent = `${analytics.success_rate}%`;
  document.getElementById("kpi-cpu").textContent = `CPU ${system_stats.cpu_percent}%`;
  document.getElementById("kpi-latency").textContent = formatLatency(analytics.avg_latency_ms);
  document.getElementById("kpi-ram").textContent = `RAM ${system_stats.ram_percent}%`;

  // Bottom Performance cards
  document.getElementById("perf-latency").textContent = formatLatency(analytics.avg_latency_ms);
  document.getElementById("perf-tools").textContent = String(analytics.total_tool_calls);
  document.getElementById("perf-rate").textContent = `${analytics.success_rate}%`;

  renderChatLineChart(analytics.daily_series || []);
  renderIntentDonut(analytics.intent_distribution || {});
  renderRecentActivity(analytics.recent_activity || []);
  renderSparklines(analytics);
  populateSettingsForms(settings);
}

function renderChatLineChart(series) {
  const container = document.getElementById("chat-analytics-chart");
  if (!series.length) {
    container.innerHTML = `<div class="uptime-text">No daily chat activity recorded yet.</div>`;
    return;
  }
  const W = 460;
  const H = 195;
  const padL = 32;
  const padR = 16;
  const padT = 18;
  const padB = 28;
  const maxVal = Math.max(4, ...series.map((d) => d.count));

  const pts = series.map((d, idx) => {
    const x = padL + (idx * (W - padL - padR)) / Math.max(1, series.length - 1);
    const y = H - padB - ((d.count / maxVal) * (H - padT - padB));
    return { x, y, ...d };
  });

  const lineD = pts.map((p, i) => `${i === 0 ? "M" : "L"} ${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join(" ");
  const areaD = `${lineD} L ${pts[pts.length - 1].x.toFixed(1)} ${(H - padB).toFixed(1)} L ${pts[0].x.toFixed(1)} ${(H - padB).toFixed(1)} Z`;

  const gridLines = [0, 0.5, 1].map((t) => {
    const y = H - padB - t * (H - padT - padB);
    const label = Math.round(t * maxVal);
    return `
      <line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="rgba(255,255,255,0.06)" stroke-width="1"/>
      <text x="${padL - 8}" y="${y + 4}" text-anchor="end" fill="#8a7366" font-size="10">${label}</text>
    `;
  }).join("");

  const xLabels = pts.map((p) => `<text x="${p.x}" y="${H - 8}" text-anchor="middle" fill="#8a7366" font-size="10">${escapeHtml(p.label)}</text>`).join("");
  const dots = pts.map((p) => `<circle cx="${p.x}" cy="${p.y}" r="4" fill="#f5b449" stroke="#19110f" stroke-width="1.5"><title>${escapeHtml(p.date)}: ${p.count}</title></circle>`).join("");

  container.innerHTML = `
    <svg class="chart-svg" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">
      <defs>
        <linearGradient id="kuramaAreaGrad" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="#f58435" stop-opacity="0.45"/>
          <stop offset="100%" stop-color="#c8422b" stop-opacity="0.02"/>
        </linearGradient>
      </defs>
      ${gridLines}
      <path d="${areaD}" fill="url(#kuramaAreaGrad)"/>
      <path d="${lineD}" fill="none" stroke="#f58435" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"/>
      ${dots}
      ${xLabels}
    </svg>
  `;
}

function renderIntentDonut(dist) {
  const entries = [
    { label: "Apps", count: dist.Apps || 0, color: "#f58435" },
    { label: "System", count: dist.System || 0, color: "#c8422b" },
    { label: "Web & Files", count: dist["Web & Files"] || 0, color: "#f5b449" },
    { label: "Chat", count: dist.Chat || 0, color: "#685850" },
  ];
  const total = entries.reduce((acc, e) => acc + e.count, 0);
  const svg = document.getElementById("donut-svg");
  const legend = document.getElementById("intent-legend");

  const r = 52;
  const c = 2 * Math.PI * r;
  let offset = 0;

  if (total === 0) {
    svg.innerHTML = `<circle cx="70" cy="70" r="${r}" fill="none" stroke="rgba(245,132,53,0.18)" stroke-width="18"/>`;
  } else {
    svg.innerHTML = entries
      .filter((e) => e.count > 0)
      .map((e) => {
        const seg = (e.count / total) * c;
        const circle = `<circle cx="70" cy="70" r="${r}" fill="none" stroke="${e.color}" stroke-width="18" stroke-dasharray="${seg.toFixed(2)} ${c.toFixed(2)}" stroke-dashoffset="${(-offset).toFixed(2)}" transform="rotate(-90 70 70)"/>`;
        offset += seg;
        return circle;
      })
      .join("");
  }

  legend.innerHTML = entries
    .map((e) => {
      const pct = total > 0 ? Math.round((e.count / total) * 100) : 0;
      return `
        <div class="legend-row">
          <div class="legend-left">
            <span class="legend-swatch" style="background:${e.color};"></span>
            <span>${escapeHtml(e.label)}</span>
          </div>
          <span class="legend-val">${pct}%</span>
        </div>
      `;
    })
    .join("");
}

function renderRecentActivity(items) {
  const box = document.getElementById("recent-activity-list");
  if (!items.length) {
    box.innerHTML = `<div class="uptime-text">No commands executed yet. Send a prompt in the Web Console.</div>`;
    return;
  }
  box.innerHTML = items
    .map(
      (item) => `
      <div class="activity-item" data-status="${escapeHtml(item.status)}">
        <div class="activity-time">${escapeHtml(relativeTime(item.created_at))}</div>
        <div class="activity-title">${escapeHtml(item.title)} — ${escapeHtml(item.detail)}</div>
      </div>
    `
    )
    .join("");
}

function renderSparklines(analytics) {
  const latencies = (analytics.recent_latencies_ms || []).length ? analytics.recent_latencies_ms : [100, 120, 95, 110, 90];
  const maxL = Math.max(1, ...latencies);
  const pts = latencies.map((v, i) => {
    const x = (i * 156) / Math.max(1, latencies.length - 1) + 2;
    const y = 38 - (v / maxL) * 30;
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  }).join(" ");
  document.getElementById("spark-latency").innerHTML = `<polyline fill="none" stroke="#f58435" stroke-width="2" points="${pts}"/>`;

  const daily = analytics.daily_series || [];
  const maxD = Math.max(1, ...daily.map((d) => d.count));
  const bars = daily.map((d, i) => {
    const h = Math.max(4, (d.count / maxD) * 34);
    const x = 6 + i * 22;
    return `<rect x="${x}" y="${40 - h}" width="14" height="${h}" rx="2" fill="#f58435" opacity="0.85"/>`;
  }).join("");
  document.getElementById("spark-bars").innerHTML = bars;

  const ratePts = "2,32 34,26 68,22 102,16 134,12 158,8";
  document.getElementById("spark-rate").innerHTML = `<polyline fill="none" stroke="#f5b449" stroke-width="2" points="${ratePts}"/>`;
}

function populateSettingsForms(s) {
  if (!s) return;
  document.getElementById("ms-provider").value = s.llm_provider || "auto";
  document.getElementById("ms-model").value = s.llm_model || "";
  document.getElementById("ms-active-badge").textContent = `active: ${s.active_provider}`;
  document.getElementById("ms-gemini-key").placeholder = s.masked_keys?.gemini_api_key || "Paste Gemini key to save";
  document.getElementById("ms-openai-key").placeholder = s.masked_keys?.openai_api_key || "Paste OpenAI key to save";
  document.getElementById("ms-groq-key").placeholder = s.masked_keys?.groq_api_key || "Paste Groq key to save";
  document.getElementById("ms-anthropic-key").placeholder = s.masked_keys?.anthropic_api_key || "Paste Anthropic key to save";
  document.getElementById("ms-nvidia-key").placeholder = s.masked_keys?.nvidia_api_key || "Paste Nvidia key (nvapi-...) to save";

  document.getElementById("vs-wake-enabled").value = s.wake_word_enabled ? "true" : "false";
  document.getElementById("vs-wake-phrases").value = (s.wake_phrases || []).join(", ");
  document.getElementById("vs-whisper").value = s.whisper_model || "tiny.en";
  document.getElementById("vs-tts-enabled").value = s.tts_enabled ? "true" : "false";
  document.getElementById("vs-tts-voice").value = s.tts_voice || "en-US-AndrewNeural";

  document.getElementById("sec-policy").value = s.safety_policy || "ask_high_risk";
  document.getElementById("sec-token-enabled").value = s.require_admin_token ? "true" : "false";

  document.getElementById("gs-name").value = s.kurama_name || "Kurama";
  document.getElementById("gs-ollama").value = s.ollama_base_url || "http://127.0.0.1:11434/v1";
}

async function refreshDashboard() {
  try {
    const data = await apiFetch("/api/admin/metrics");
    renderDashboard(data);
  } catch (err) {
    document.getElementById("server-dot").classList.add("is-off");
    document.getElementById("server-label").textContent = "Disconnected";
  }
}

async function loadHistory() {
  const filter = document.getElementById("log-source-filter").value;
  const res = await apiFetch("/api/history?limit=100");
  const items = (res.items || []).filter((m) => filter === "all" || m.source === filter).reverse();
  const tbody = document.getElementById("chat-logs-tbody");
  if (!items.length) {
    tbody.innerHTML = `<tr><td colspan="4" class="uptime-text">No chat logs found.</td></tr>`;
    return;
  }
  tbody.innerHTML = items.map((m) => `
    <tr>
      <td class="mono">${escapeHtml(relativeTime(m.created_at))}</td>
      <td><span class="badge">${escapeHtml(m.source)}</span></td>
      <td>${escapeHtml(m.role)}</td>
      <td>${escapeHtml(m.content)}</td>
    </tr>
  `).join("");
}

async function loadKnowledge() {
  const [aliasesRes, prefsRes, routinesRes] = await Promise.all([
    apiFetch("/api/aliases"),
    apiFetch("/api/preferences"),
    apiFetch("/api/routines"),
  ]);
  const aliases = aliasesRes.aliases || {};
  document.getElementById("aliases-tbody").innerHTML = Object.entries(aliases).map(([k, v]) => `
    <tr>
      <td class="mono">${escapeHtml(k)}</td>
      <td>${escapeHtml(v)}</td>
      <td><button type="button" class="btn-outline" style="height:28px;padding:0 10px;" data-del-alias="${escapeHtml(k)}">Delete</button></td>
    </tr>
  `).join("");

  document.querySelectorAll("[data-del-alias]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      await apiFetch(`/api/aliases/${encodeURIComponent(btn.dataset.delAlias)}`, { method: "DELETE" });
      loadKnowledge();
    });
  });

  const prefs = prefsRes.preferences || {};
  const prefEntries = Object.entries(prefs);
  document.getElementById("prefs-tbody").innerHTML = prefEntries.length
    ? prefEntries.map(([k, v]) => `
        <tr>
          <td class="mono">${escapeHtml(k)}</td>
          <td>${escapeHtml(v)}</td>
          <td><button type="button" class="btn-outline" style="height:28px;padding:0 10px;" data-del-pref="${escapeHtml(k)}">Delete</button></td>
        </tr>
      `).join("")
    : `<tr><td colspan="3" class="uptime-text">No preferences saved yet.</td></tr>`;

  document.querySelectorAll("[data-del-pref]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      await apiFetch(`/api/preferences/${encodeURIComponent(btn.dataset.delPref)}`, { method: "DELETE" });
      loadKnowledge();
    });
  });

  const routines = routinesRes.routines || [];
  document.getElementById("routines-list").innerHTML = routines.map((r) => `
    <div style="display:flex;justify-content:space-between;align-items:center;padding:10px;border:1px solid var(--border-subtle);border-radius:10px;">
      <div>
        <strong>${escapeHtml(r.name)}</strong>
        <div class="uptime-text">${escapeHtml(r.description)} (${r.steps.length} steps)</div>
      </div>
      <button type="button" class="btn-outline" data-run-routine="${escapeHtml(r.name)}">Run</button>
    </div>
  `).join("");

  document.querySelectorAll("[data-run-routine]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      await apiFetch(`/api/routines/${encodeURIComponent(btn.dataset.runRoutine)}/run`, { method: "POST" });
      refreshDashboard();
    });
  });
}

async function loadAudit() {
  const res = await apiFetch("/api/audit?limit=60");
  const items = res.items || [];
  const tbody = document.getElementById("audit-tbody");
  if (!items.length) {
    tbody.innerHTML = `<tr><td colspan="6" class="uptime-text">No tool audit records yet.</td></tr>`;
    return;
  }
  tbody.innerHTML = items.map((row) => `
    <tr>
      <td class="mono">${escapeHtml(relativeTime(row.created_at))}</td>
      <td class="mono">${escapeHtml(row.tool_name)}</td>
      <td>${escapeHtml(row.risk_tier)}</td>
      <td>${escapeHtml(row.source)}</td>
      <td><span class="badge ${row.status === "success" ? "badge--ok" : "badge--err"}">${escapeHtml(row.status)}</span></td>
      <td>${escapeHtml(row.result_summary)}</td>
    </tr>
  `).join("");
}

async function loadSystemHealth() {
  const [statusData, appsData] = await Promise.all([
    apiFetch("/api/admin/metrics"),
    apiFetch("/api/apps"),
  ]);
  const s = statusData.system_stats || {};
  const v = statusData.status?.voice || {};
  document.getElementById("health-details").innerHTML = `
    <div class="perf-tile"><div class="perf-label">CPU / RAM / Disk</div><div class="perf-num">${s.cpu_percent}% · ${s.ram_percent}% · ${s.disk_percent}%</div></div>
    <div class="perf-tile"><div class="perf-label">Active Window</div><div class="mono" style="margin-top:4px;">${escapeHtml(s.active_window || "Desktop")}</div></div>
    <div class="perf-tile"><div class="perf-label">Mic &amp; Whisper</div><div class="mono" style="margin-top:4px;">mic_active=${v.mic_active} · model=${escapeHtml(v.whisper_model)} · loaded=${v.whisper_loaded}</div></div>
  `;
  adminState.apps = appsData.apps || [];
  renderHealthApps();
}

function renderHealthApps() {
  const q = (document.getElementById("health-app-search").value || "").trim().toLowerCase();
  const list = q ? adminState.apps.filter((a) => a.name.toLowerCase().includes(q)) : adminState.apps;
  document.getElementById("health-apps-tbody").innerHTML = list.slice(0, 80).map((a) => `
    <tr>
      <td>${escapeHtml(a.name)}</td>
      <td class="mono">${escapeHtml(a.kind)}</td>
      <td><button type="button" class="btn-outline" style="height:28px;padding:0 10px;" data-open-app="${escapeHtml(a.name)}">Launch</button></td>
    </tr>
  `).join("");

  document.querySelectorAll("[data-open-app]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      await apiFetch("/api/chat", {
        method: "POST",
        body: JSON.stringify({ text: `open ${btn.dataset.openApp}`, source: "web", speak: false }),
      });
    });
  });
}

// Event bindings
document.querySelectorAll(".nav-btn[data-view]").forEach((btn) => {
  btn.addEventListener("click", () => switchView(btn.dataset.view));
});
document.querySelectorAll("[data-jump]").forEach((btn) => {
  btn.addEventListener("click", () => switchView(btn.dataset.jump));
});

document.getElementById("sidebar-wake-toggle").addEventListener("click", async () => {
  const on = document.getElementById("sidebar-wake-toggle").getAttribute("aria-checked") === "true";
  await apiFetch("/api/voice/toggle", { method: "POST", body: JSON.stringify({ enabled: !on }) });
  refreshDashboard();
});

document.getElementById("qa-reindex").addEventListener("click", async () => {
  const el = document.getElementById("qa-status");
  el.textContent = "Re-indexing Windows apps…";
  const res = await apiFetch("/api/apps/reindex", { method: "POST" });
  el.textContent = `Indexed ${res.count} Windows apps.`;
  refreshDashboard();
});

document.getElementById("qa-restart-voice").addEventListener("click", async () => {
  const el = document.getElementById("qa-status");
  await apiFetch("/api/admin/restart-voice", { method: "POST" });
  el.textContent = "Voice listener refreshed.";
  refreshDashboard();
});

document.getElementById("log-source-filter").addEventListener("change", loadHistory);
document.getElementById("clear-logs-btn").addEventListener("click", async () => {
  await apiFetch("/api/history", { method: "DELETE" });
  loadHistory();
  refreshDashboard();
});

document.getElementById("alias-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  await apiFetch("/api/aliases", {
    method: "POST",
    body: JSON.stringify({
      alias: document.getElementById("alias-key").value,
      target: document.getElementById("alias-target").value,
    }),
  });
  e.target.reset();
  loadKnowledge();
});

document.getElementById("pref-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  await apiFetch("/api/preferences", {
    method: "POST",
    body: JSON.stringify({
      key: document.getElementById("pref-key").value,
      value: document.getElementById("pref-val").value,
    }),
  });
  e.target.reset();
  loadKnowledge();
});

document.getElementById("model-settings-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const statusEl = document.getElementById("ms-status");
  statusEl.textContent = "Saving…";
  try {
    const payload = {
      llm_provider: document.getElementById("ms-provider").value,
      llm_model: document.getElementById("ms-model").value,
    };
    for (const [field, id] of [
      ["gemini_api_key", "ms-gemini-key"],
      ["openai_api_key", "ms-openai-key"],
      ["groq_api_key", "ms-groq-key"],
      ["anthropic_api_key", "ms-anthropic-key"],
      ["nvidia_api_key", "ms-nvidia-key"],
    ]) {
      const val = document.getElementById(id).value.trim();
      if (val) payload[field] = val;
    }
    const saved = await apiFetch("/api/settings", { method: "POST", body: JSON.stringify(payload) });
    ["ms-gemini-key", "ms-openai-key", "ms-groq-key", "ms-anthropic-key", "ms-nvidia-key"].forEach((id) => {
      document.getElementById(id).value = "";
    });
    if (payload.nvidia_api_key && !saved?.keys_configured?.nvidia) {
      statusEl.textContent = "Server needs restart to accept Nvidia key — quit Kurama from tray & reopen.";
      return;
    }
    const addedNvidia = Boolean(payload.nvidia_api_key);
    const activeProv = saved?.active_provider || payload.llm_provider;
    if (addedNvidia && activeProv !== "nvidia") {
      statusEl.textContent = `Nvidia key saved! Active provider is still "${activeProv}" — choose "nvidia" in Provider above and Save to switch.`;
    } else {
      statusEl.textContent = `API & Model settings saved (active: ${activeProv}).`;
    }
    refreshDashboard();
  } catch (err) {
    statusEl.textContent = `Save failed: ${err.message}`;
  }
});

document.getElementById("voice-settings-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  await apiFetch("/api/settings", {
    method: "POST",
    body: JSON.stringify({
      wake_word_enabled: document.getElementById("vs-wake-enabled").value === "true",
      wake_phrases: document.getElementById("vs-wake-phrases").value,
      whisper_model: document.getElementById("vs-whisper").value,
      tts_enabled: document.getElementById("vs-tts-enabled").value === "true",
      tts_voice: document.getElementById("vs-tts-voice").value,
    }),
  });
  document.getElementById("vs-status").textContent = "Voice settings applied.";
  refreshDashboard();
});

document.getElementById("security-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const tokenVal = document.getElementById("sec-token-val").value.trim();
  const payload = {
    safety_policy: document.getElementById("sec-policy").value,
    require_admin_token: document.getElementById("sec-token-enabled").value === "true",
  };
  if (tokenVal) {
    payload.admin_token = tokenVal;
    adminState.adminToken = tokenVal;
    localStorage.setItem("kurama_admin_token", tokenVal);
  }
  await apiFetch("/api/settings", { method: "POST", body: JSON.stringify(payload) });
  document.getElementById("sec-status").textContent = "Security settings updated.";
  refreshDashboard();
});

document.getElementById("general-settings-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  await apiFetch("/api/settings", {
    method: "POST",
    body: JSON.stringify({
      kurama_name: document.getElementById("gs-name").value,
      ollama_base_url: document.getElementById("gs-ollama").value,
    }),
  });
  document.getElementById("gs-status").textContent = "General settings saved.";
  refreshDashboard();
});

document.getElementById("refresh-audit-btn").addEventListener("click", loadAudit);
document.getElementById("health-reindex-btn").addEventListener("click", async () => {
  await apiFetch("/api/apps/reindex", { method: "POST" });
  loadSystemHealth();
});
document.getElementById("health-app-search").addEventListener("input", renderHealthApps);

refreshDashboard();
setInterval(refreshDashboard, 5000);
