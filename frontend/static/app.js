"use strict";

const appState = {
  activeView: "dashboard",
  metrics: null,
  apps: [],
  messages: [],
  approvals: [],
  ws: null,
  adminToken: localStorage.getItem("kurama_admin_token") || "",
};

function authHeaders() {
  const h = { "Content-Type": "application/json" };
  if (appState.adminToken) h["X-Kurama-Token"] = appState.adminToken;
  return h;
}

async function apiFetch(url, options = {}) {
  const res = await fetch(url, {
    headers: { ...authHeaders(), ...(options.headers || {}) },
    ...options,
  });
  if (res.status === 401) {
    const tok = window.prompt("Admin token required (X-Kurama-Token):") || "";
    if (tok) {
      appState.adminToken = tok;
      localStorage.setItem("kurama_admin_token", tok);
      return apiFetch(url, options);
    }
  }
  if (!res.ok) {
    throw new Error((await res.text()) || `HTTP ${res.status}`);
  }
  return res.json();
}

function escapeHtml(val) {
  const d = document.createElement("div");
  d.textContent = String(val ?? "");
  return d.innerHTML;
}

function formatUptime(sec) {
  const n = Math.max(0, Number(sec || 0));
  const d = Math.floor(n / 86400);
  const h = Math.floor((n % 86400) / 3600);
  const m = Math.floor((n % 3600) / 60);
  const s = n % 60;
  if (d > 0) return `${d}d ${h}h`;
  if (h > 0) return `${h}h ${m}m`;
  return `${m}m ${s}s`;
}

function formatLatency(ms) {
  const v = Number(ms || 0);
  return v >= 1000 ? `${(v / 1000).toFixed(2)}s` : `${Math.round(v)}ms`;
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
  appState.activeView = viewId;
  document.querySelectorAll('section[id^="view-"]').forEach((sec) => {
    sec.hidden = sec.id !== `view-${viewId}`;
  });
  document.querySelectorAll("button.nav-btn[data-view]").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.view === viewId);
  });
  window.scrollTo({ top: 0 });

  if (viewId === "command-console") loadConsoleView();
  if (viewId === "chat-logs") loadChatLogs();
  if (viewId === "knowledge-base") loadKnowledgeBase();
  if (viewId === "analytics") loadAudit();
  if (viewId === "system-health") loadSystemHealth();
}

function renderVoiceAndStatus(status, systemStats) {
  if (!status) return;
  const wakeOn = Boolean(status.wake_word_enabled);
  const ttsOn = Boolean(status.tts_enabled);
  const curState = status.state || "idle";

  const wakeBtn = document.getElementById("toggle-wake-word");
  const sideWakeBtn = document.getElementById("sidebar-wake-toggle");
  wakeBtn.setAttribute("aria-checked", wakeOn ? "true" : "false");
  sideWakeBtn.setAttribute("aria-checked", wakeOn ? "true" : "false");
  document.getElementById("wake-label").textContent = `Hey Kurama: ${wakeOn ? "ON" : "OFF"}`;

  const ttsBtn = document.getElementById("toggle-tts");
  ttsBtn.setAttribute("aria-checked", ttsOn ? "true" : "false");
  document.getElementById("tts-label").textContent = `Voice Reply: ${ttsOn ? "ON" : "OFF"}`;

  const stopBtn = document.getElementById("stop-speech-btn");
  if (stopBtn) stopBtn.hidden = curState !== "speaking";

  const provText = status.active_provider === "local_fallback"
    ? "Local Intent"
    : `${status.active_provider}`;
  document.getElementById("top-provider-label").textContent = provText;

  if (systemStats) {
    document.getElementById("kpi-cpu").textContent = `CPU ${systemStats.cpu_percent}%`;
    document.getElementById("kpi-ram").textContent = `RAM ${systemStats.ram_used_gb} GB`;
  }
}

function renderDashboard(data) {
  appState.metrics = data;
  const { uptime_seconds, status, system_stats, analytics, settings } = data;
  renderVoiceAndStatus(status, system_stats);

  document.getElementById("server-beacon").classList.remove("off");
  document.getElementById("server-status-label").textContent = "Server Online";
  document.getElementById("sidebar-uptime").textContent = `Uptime: ${formatUptime(uptime_seconds)}`;

  document.getElementById("kpi-chats").textContent = String(analytics.total_chats);
  document.getElementById("kpi-chats-today").textContent = `+${analytics.today_chats} today`;
  document.getElementById("kpi-apps").textContent = String(status.apps_indexed || 0);
  document.getElementById("kpi-tools-count").textContent = `${analytics.total_tool_calls} runs logged`;
  document.getElementById("kpi-success").textContent = `${analytics.success_rate}%`;
  document.getElementById("kpi-latency").textContent = formatLatency(analytics.avg_latency_ms);

  document.getElementById("perf-latency").textContent = formatLatency(analytics.avg_latency_ms);
  document.getElementById("perf-tools").textContent = String(analytics.total_tool_calls);
  document.getElementById("perf-rate").textContent = `${analytics.success_rate}%`;

  renderChatAreaChart(analytics.daily_series || []);
  renderIntentDonut(analytics.intent_distribution || {});
  renderRecentActivity(analytics.recent_activity || []);
  renderSparklines(analytics);
  populateSettingsForms(settings);
}

function renderChatAreaChart(series) {
  const box = document.getElementById("chat-analytics-chart");
  const days = document.getElementById("chat-analytics-days");
  if (!series.length) return;

  const W = 420;
  const H = 190;
  const left = 36;
  const right = 408;
  const top = 16;
  const bottom = 165;
  const maxVal = Math.max(4, ...series.map((d) => d.count));

  const pts = series.map((d, idx) => {
    const x = left + (idx * (right - left)) / Math.max(1, series.length - 1);
    const y = bottom - ((d.count / maxVal) * (bottom - top));
    return { x, y, ...d };
  });

  const lineD = pts.map((p, i) => `${i === 0 ? "M" : "L"}${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join(" ");
  const areaD = `${lineD} L${right} ${bottom} L${left} ${bottom}Z`;
  const midTick = Math.round(maxVal / 2);

  box.innerHTML = `
    <svg viewBox="0 0 ${W} ${H}" width="100%" height="190" preserveAspectRatio="none">
      <defs>
        <linearGradient id="ga" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stop-color="#f58435" stop-opacity=".5"/>
          <stop offset="1" stop-color="#f58435" stop-opacity="0"/>
        </linearGradient>
      </defs>
      <g stroke="rgba(235,118,52,.15)">
        <line x1="30" x2="415" y1="16" y2="16"/>
        <line x1="30" x2="415" y1="90" y2="90"/>
        <line x1="30" x2="415" y1="165" y2="165"/>
      </g>
      <g fill="#b99e8e" font-size="10">
        <text x="0" y="20">${maxVal}</text>
        <text x="0" y="94">${midTick}</text>
        <text x="8" y="169">0</text>
      </g>
      <path d="${areaD}" fill="url(#ga)"/>
      <path class="glowline" d="${lineD}" fill="none" stroke="#f58435" stroke-width="2.5" stroke-linejoin="round"/>
      <g fill="#f58435">
        ${pts.map((p) => `<circle cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="3.5"><title>${escapeHtml(p.date)}: ${p.count}</title></circle>`).join("")}
      </g>
    </svg>
  `;
  days.innerHTML = series.map((d) => `<span>${escapeHtml(d.label)}</span>`).join("");
}

function renderIntentDonut(dist) {
  const entries = [
    { label: "Apps", count: dist.Apps || 0, color: "#f58435" },
    { label: "System", count: dist.System || 0, color: "#c8422b" },
    { label: "Web & Files", count: dist["Web & Files"] || 0, color: "#e9c9ad" },
    { label: "Chat", count: dist.Chat || 0, color: "#5a4640" },
  ];
  const total = entries.reduce((acc, e) => acc + e.count, 0);
  const svg = document.getElementById("intent-donut-svg");
  const r = 52;
  const c = 2 * Math.PI * r;
  let offset = 0;

  if (total === 0) {
    svg.innerHTML = `<g fill="none" stroke-width="18"><circle cx="70" cy="70" r="${r}" stroke="rgba(235,118,52,.22)"/></g>`;
  } else {
    const segs = entries
      .filter((e) => e.count > 0)
      .map((e) => {
        const len = (e.count / total) * c;
        const circle = `<circle cx="70" cy="70" r="${r}" stroke="${e.color}" stroke-dasharray="${len.toFixed(1)} ${c.toFixed(1)}" stroke-dashoffset="${(-offset).toFixed(1)}"/>`;
        offset += len;
        return circle;
      })
      .join("");
    svg.innerHTML = `<g fill="none" stroke-width="18">${segs}</g>`;
  }

  document.getElementById("intent-legend").innerHTML = entries
    .map((e) => {
      const pct = total > 0 ? Math.round((e.count / total) * 100) : 0;
      return `<li class="flex justify-between"><span><i style="display:inline-block;width:9px;height:9px;border-radius:50%;background:${e.color};margin-right:8px"></i>${escapeHtml(e.label)}</span><b>${pct}%</b></li>`;
    })
    .join("");
}

function renderRecentActivity(items) {
  const ul = document.getElementById("recent-activity-list");
  if (!items.length) {
    ul.innerHTML = `<li><span class="badge"><svg><use href="#i-check"/></svg></span><div><div>Kurama ready</div><div class="text-[11px] mut">waiting for command</div></div></li>`;
    return;
  }
  ul.innerHTML = items.slice(0, 5).map((item) => {
    const icon = item.kind === "tool"
      ? (item.status === "success" ? "#i-check" : "#i-app")
      : "#i-chat";
    const colorStyle = item.status === "success" ? ' style="color:var(--ok)"' : "";
    return `
      <li>
        <span class="badge"${colorStyle}><svg><use href="${icon}"/></svg></span>
        <div class="min-w-0">
          <div class="truncate">${escapeHtml(item.title)}</div>
          <div class="text-[11px] mut truncate">${escapeHtml(relativeTime(item.created_at))}</div>
        </div>
      </li>
    `;
  }).join("");
}

function renderSparklines(analytics) {
  const lats = (analytics.recent_latencies_ms || []).length ? analytics.recent_latencies_ms : [80, 95, 70, 85, 65];
  const maxL = Math.max(1, ...lats);
  const pts = lats.map((v, i) => {
    const x = 2 + (i * 116) / Math.max(1, lats.length - 1);
    const y = 36 - (v / maxL) * 28;
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  }).join(" ");
  document.getElementById("spark-latency").innerHTML = `<polyline class="glowline" fill="none" stroke="#f58435" stroke-width="2" points="${pts}"/>`;

  const daily = analytics.daily_series || [];
  const maxD = Math.max(1, ...daily.map((d) => d.count));
  const bars = daily.map((d, i) => {
    const h = Math.max(4, (d.count / maxD) * 32);
    const x = 4 + i * 16;
    return `<rect x="${x}" y="${40 - h}" width="11" height="${h}" opacity="${(0.5 + i * 0.07).toFixed(2)}"/>`;
  }).join("");
  document.getElementById("spark-bars").innerHTML = `<g fill="#f58435">${bars}</g>`;
}

function renderApprovals() {
  const region = document.getElementById("approval-region");
  const textEl = document.getElementById("approval-text");
  if (!appState.approvals.length) {
    region.hidden = true;
    return;
  }
  const apr = appState.approvals[0];
  region.hidden = false;
  textEl.textContent = `${apr.tool_name} (${apr.risk_tier}): ${apr.reason} — ${JSON.stringify(apr.arguments)}`;
}

function renderConsoleTranscript() {
  const box = document.getElementById("console-transcript");
  if (!box) return;
  if (!appState.messages.length) {
    box.innerHTML = `<div class="msg k">Kurama online. Say “Hey Kurama” or type a command.</div>`;
    return;
  }
  box.innerHTML = appState.messages.map((m) => {
    const cls = m.role === "user" ? "u" : "k";
    return `<div class="msg ${cls}">${escapeHtml(m.content)}</div>`;
  }).join("");
  box.scrollTop = box.scrollHeight;
}

function populateSettingsForms(s) {
  if (!s) return;
  document.getElementById("ms-provider").value = s.llm_provider || "auto";
  document.getElementById("ms-model").value = s.llm_model || "";
  document.getElementById("ms-active-badge").textContent = `active: ${s.active_provider}`;
  document.getElementById("ms-gemini-key").placeholder = s.masked_keys?.gemini_api_key || "Paste Gemini key";
  document.getElementById("ms-openai-key").placeholder = s.masked_keys?.openai_api_key || "Paste OpenAI key";
  document.getElementById("ms-groq-key").placeholder = s.masked_keys?.groq_api_key || "Paste Groq key";
  document.getElementById("ms-anthropic-key").placeholder = s.masked_keys?.anthropic_api_key || "Paste Anthropic key";
  document.getElementById("ms-nvidia-key").placeholder = s.masked_keys?.nvidia_api_key || "Paste Nvidia key (nvapi-...)";

  document.getElementById("vs-wake-enabled").checked = Boolean(s.wake_word_enabled);
  document.getElementById("vs-wake-phrases").value = (s.wake_phrases || []).join(", ");
  document.getElementById("vs-whisper").value = s.whisper_model || "tiny.en";
  document.getElementById("vs-tts-enabled").checked = Boolean(s.tts_enabled);
  document.getElementById("vs-tts-voice").value = s.tts_voice || "en-US-AndrewNeural";

  document.getElementById("sec-policy").value = s.safety_policy || "ask_high_risk";
  document.getElementById("sec-token-enabled").checked = Boolean(s.require_admin_token);

  const nameInp = document.getElementById("gs-name");
  const ollamaInp = document.getElementById("gs-ollama");
  if (document.activeElement !== nameInp) nameInp.value = s.kurama_name || "Kurama";
  if (document.activeElement !== ollamaInp) ollamaInp.value = s.ollama_base_url || "http://127.0.0.1:11434/v1";

  const qbEnabled = document.getElementById("gs-quickbox-enabled");
  const qbAutoMic = document.getElementById("gs-quickbox-automic");
  const qbHotkey = document.getElementById("gs-quickbox-hotkey");
  if (qbEnabled) qbEnabled.checked = s.quick_box_enabled !== false;
  if (qbAutoMic) qbAutoMic.checked = Boolean(s.quick_box_auto_mic);
  if (qbHotkey && document.activeElement !== qbHotkey && !appState.recordingHotkey) {
    qbHotkey.value = s.quick_box_hotkey || "Win+Shift";
  }
}

async function refreshAll() {
  try {
    const data = await apiFetch("/api/admin/metrics");
    renderDashboard(data);
  } catch {
    document.getElementById("server-beacon").classList.add("off");
    document.getElementById("server-status-label").textContent = "Disconnected";
  }
}

async function loadConsoleView() {
  const [histRes, appsRes] = await Promise.all([apiFetch("/api/history?limit=60"), apiFetch("/api/apps")]);
  appState.messages = histRes.items || [];
  renderConsoleTranscript();
  appState.apps = appsRes.apps || [];
  document.getElementById("console-apps-count").textContent = `${appsRes.count} apps`;
  renderConsoleApps();
}

function renderConsoleApps() {
  const q = (document.getElementById("console-app-filter").value || "").trim().toLowerCase();
  const list = q ? appState.apps.filter((a) => a.name.toLowerCase().includes(q)) : appState.apps;
  const ul = document.getElementById("console-apps-list");
  ul.innerHTML = list.slice(0, 60).map((a) => `
    <li class="flex justify-between items-center py-2 gap-2" style="border-bottom:1px solid rgba(235,118,52,.1)">
      <span class="truncate">${escapeHtml(a.name)}</span>
      <button type="button" class="btn-ghost" data-launch-app="${escapeHtml(a.name)}">Launch</button>
    </li>
  `).join("");
  ul.querySelectorAll("[data-launch-app]").forEach((btn) => {
    btn.addEventListener("click", () => executeCommand(`open ${btn.dataset.launchApp}`));
  });
}

async function loadChatLogs() {
  const filter = document.getElementById("log-source-filter").value;
  const res = await apiFetch("/api/history?limit=100");
  const items = (res.items || []).filter((m) => !filter || m.source === filter).slice().reverse();
  document.getElementById("chat-logs-tbody").innerHTML = items.length
    ? items.map((m) => `
      <tr>
        <td class="mut">${escapeHtml(relativeTime(m.created_at))}</td>
        <td>${escapeHtml(m.source)}</td>
        <td>${escapeHtml(m.role)}</td>
        <td>${escapeHtml(m.content)}</td>
      </tr>
    `).join("")
    : `<tr><td colspan="4" class="mut">No chat logs yet.</td></tr>`;
}

async function loadKnowledgeBase() {
  const [aliasesRes, prefsRes, routinesRes] = await Promise.all([
    apiFetch("/api/aliases"),
    apiFetch("/api/preferences"),
    apiFetch("/api/routines"),
  ]);
  document.getElementById("aliases-tbody").innerHTML = Object.entries(aliasesRes.aliases || {}).map(([k, v]) => `
    <tr>
      <td>${escapeHtml(k)}</td>
      <td>${escapeHtml(v)}</td>
      <td style="text-align:right"><button type="button" class="btn-ghost" style="padding:4px 10px" data-del-alias="${escapeHtml(k)}">Delete</button></td>
    </tr>
  `).join("");
  document.querySelectorAll("[data-del-alias]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      await apiFetch(`/api/aliases/${encodeURIComponent(btn.dataset.delAlias)}`, { method: "DELETE" });
      loadKnowledgeBase();
    });
  });

  const prefs = Object.entries(prefsRes.preferences || {});
  document.getElementById("prefs-tbody").innerHTML = prefs.length
    ? prefs.map(([k, v]) => `
      <tr>
        <td>${escapeHtml(k)}</td>
        <td>${escapeHtml(v)}</td>
        <td style="text-align:right"><button type="button" class="btn-ghost" style="padding:4px 10px" data-del-pref="${escapeHtml(k)}">Delete</button></td>
      </tr>
    `).join("")
    : `<tr><td colspan="3" class="mut">No preferences saved yet.</td></tr>`;
  document.querySelectorAll("[data-del-pref]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      await apiFetch(`/api/preferences/${encodeURIComponent(btn.dataset.delPref)}`, { method: "DELETE" });
      loadKnowledgeBase();
    });
  });

  document.getElementById("routines-list").innerHTML = (routinesRes.routines || []).map((r) => `
    <li class="flex justify-between items-center py-2" style="border-bottom:1px solid rgba(235,118,52,.1)">
      <div><strong>${escapeHtml(r.name)}</strong> — <span class="mut">${escapeHtml(r.description)}</span></div>
      <button type="button" class="btn-ghost" data-run-routine="${escapeHtml(r.name)}">Run</button>
    </li>
  `).join("");
  document.querySelectorAll("[data-run-routine]").forEach((btn) => {
    btn.addEventListener("click", () => executeCommand(`run routine ${btn.dataset.runRoutine}`));
  });
}

async function loadAudit() {
  const res = await apiFetch("/api/audit?limit=60");
  const items = res.items || [];
  document.getElementById("audit-tbody").innerHTML = items.length
    ? items.map((row) => `
      <tr>
        <td class="mut">${escapeHtml(relativeTime(row.created_at))}</td>
        <td>${escapeHtml(row.tool_name)}</td>
        <td>${escapeHtml(row.risk_tier)}</td>
        <td>${escapeHtml(row.source)}</td>
        <td style="color:${row.status === "success" ? "var(--ok)" : "var(--neg)"}">${escapeHtml(row.status)}</td>
        <td>${escapeHtml(row.result_summary)}</td>
      </tr>
    `).join("")
    : `<tr><td colspan="6" class="mut">No tool audit records yet.</td></tr>`;
}

async function loadSystemHealth() {
  const [m, appsRes] = await Promise.all([apiFetch("/api/admin/metrics"), apiFetch("/api/apps")]);
  const s = m.system_stats || {};
  const v = m.status?.voice || {};
  document.getElementById("health-details").textContent =
    `Server online · Provider: ${m.status?.active_provider} · CPU ${s.cpu_percent}% · RAM ${s.ram_used_gb}/${s.ram_total_gb} GB · Disk ${s.disk_percent}% · Voice mic=${v.mic_active} (${v.whisper_model})`;
  appState.apps = appsRes.apps || [];
  renderHealthApps();
}

function renderHealthApps() {
  const q = (document.getElementById("health-app-search").value || "").trim().toLowerCase();
  const list = q ? appState.apps.filter((a) => a.name.toLowerCase().includes(q)) : appState.apps;
  document.getElementById("health-apps-tbody").innerHTML = list.slice(0, 80).map((a) => `
    <tr>
      <td>${escapeHtml(a.name)}</td>
      <td class="mut">${escapeHtml(a.launch_target)}</td>
      <td style="text-align:right"><button type="button" class="btn-ghost" data-launch-app="${escapeHtml(a.name)}">Launch</button></td>
    </tr>
  `).join("");
  document.querySelectorAll("#health-apps-tbody [data-launch-app]").forEach((btn) => {
    btn.addEventListener("click", () => executeCommand(`open ${btn.dataset.launchApp}`));
  });
}

async function executeCommand(text) {
  const cleaned = String(text || "").trim();
  if (!cleaned) return;
  const sendBtn = document.getElementById("kurama-send-btn");
  sendBtn.disabled = true;
  try {
    const res = await apiFetch("/api/chat", {
      method: "POST",
      body: JSON.stringify({ text: cleaned, source: "web", speak: true }),
    });
    document.getElementById("live-reply-banner").hidden = false;
    document.getElementById("live-reply-text").textContent = res.reply || "Done.";
    refreshAll();
  } catch (err) {
    document.getElementById("live-reply-banner").hidden = false;
    document.getElementById("live-reply-text").textContent = `Error: ${err.message}`;
  } finally {
    sendBtn.disabled = false;
  }
}

async function toggleWakeWord() {
  const cur = document.getElementById("toggle-wake-word").getAttribute("aria-checked") === "true";
  const res = await apiFetch("/api/voice/toggle", {
    method: "POST",
    body: JSON.stringify({ enabled: !cur }),
  });
  if (res.status) renderVoiceAndStatus(res.status);
  if (res.voice?.last_error && !cur) {
    document.getElementById("live-reply-banner").hidden = false;
    document.getElementById("live-reply-text").textContent = res.voice.last_error;
  }
}

async function toggleTts() {
  const cur = document.getElementById("toggle-tts").getAttribute("aria-checked") === "true";
  await apiFetch("/api/voice/tts", {
    method: "POST",
    body: JSON.stringify({ enabled: !cur }),
  });
  refreshAll();
}

function connectWebSocket() {
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  const ws = new WebSocket(`${proto}//${location.host}/ws`);
  appState.ws = ws;
  ws.onclose = () => setTimeout(connectWebSocket, 2500);
  ws.onmessage = (ev) => {
    let msg;
    try { msg = JSON.parse(ev.data); } catch { return; }
    const { type, payload } = msg;
    if (type === "hello") {
      if (payload.status) renderVoiceAndStatus(payload.status);
      if (Array.isArray(payload.history)) {
        appState.messages = payload.history;
        renderConsoleTranscript();
      }
      if (Array.isArray(payload.approvals)) {
        appState.approvals = payload.approvals;
        renderApprovals();
      }
    } else if (type === "state_change") {
      renderVoiceAndStatus(payload);
    } else if (type === "transcript") {
      if (!appState.messages.some((m) => m.id && m.id === payload.id)) {
        appState.messages.push(payload);
        renderConsoleTranscript();
      }
      if (payload.role === "assistant") {
        document.getElementById("live-reply-banner").hidden = false;
        document.getElementById("live-reply-text").textContent = payload.content;
      }
      refreshAll();
    } else if (type === "approval_required") {
      appState.approvals = [...appState.approvals.filter((a) => a.id !== payload.id), payload];
      renderApprovals();
    } else if (type === "approval_resolved") {
      appState.approvals = appState.approvals.filter((a) => a.id !== payload.id);
      renderApprovals();
    } else if (type === "system_metrics") {
      document.getElementById("kpi-cpu").textContent = `CPU ${payload.cpu_percent}%`;
      document.getElementById("kpi-ram").textContent = `RAM ${payload.ram_used_gb} GB`;
    } else if (type === "history_cleared") {
      appState.messages = [];
      renderConsoleTranscript();
    }
  };
}

// Event Wiring
document.querySelectorAll("button.nav-btn[data-view]").forEach((btn) => {
  btn.addEventListener("click", () => switchView(btn.dataset.view));
});
document.querySelectorAll("[data-view-jump]").forEach((btn) => {
  btn.addEventListener("click", () => switchView(btn.dataset.viewJump));
});
document.querySelectorAll("[data-quick]").forEach((btn) => {
  btn.addEventListener("click", () => executeCommand(btn.dataset.quick));
});

document.getElementById("toggle-wake-word").addEventListener("click", toggleWakeWord);
document.getElementById("sidebar-wake-toggle").addEventListener("click", toggleWakeWord);
document.getElementById("toggle-tts").addEventListener("click", toggleTts);
document.getElementById("ptt-btn").addEventListener("click", () => apiFetch("/api/voice/push-to-talk", { method: "POST" }));
document.getElementById("stop-speech-btn").addEventListener("click", () => apiFetch("/api/voice/stop-speaking", { method: "POST" }));
document.getElementById("live-reply-close").addEventListener("click", () => { document.getElementById("live-reply-banner").hidden = true; });

document.getElementById("approve-btn").addEventListener("click", async () => {
  const apr = appState.approvals[0];
  if (apr) await apiFetch(`/api/approvals/${encodeURIComponent(apr.id)}`, { method: "POST", body: JSON.stringify({ approved: true }) });
});
document.getElementById("deny-btn").addEventListener("click", async () => {
  const apr = appState.approvals[0];
  if (apr) await apiFetch(`/api/approvals/${encodeURIComponent(apr.id)}`, { method: "POST", body: JSON.stringify({ approved: false }) });
});

document.getElementById("command-bar-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const inp = document.getElementById("kurama-cmd-input");
  const val = inp.value.trim();
  if (!val) return;
  inp.value = "";
  await executeCommand(val);
});

document.getElementById("console-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const inp = document.getElementById("console-input");
  const val = inp.value.trim();
  if (!val) return;
  inp.value = "";
  await executeCommand(val);
});

document.getElementById("console-clear-btn").addEventListener("click", async () => {
  await apiFetch("/api/history", { method: "DELETE" });
  appState.messages = [];
  renderConsoleTranscript();
  refreshAll();
});

document.getElementById("qa-reindex").addEventListener("click", async () => {
  const el = document.getElementById("qa-status");
  el.textContent = "Scanning apps…";
  const res = await apiFetch("/api/apps/reindex", { method: "POST" });
  el.textContent = `Indexed ${res.count} apps`;
  refreshAll();
});
document.getElementById("qa-restart-voice").addEventListener("click", async () => {
  await apiFetch("/api/admin/restart-voice", { method: "POST" });
  document.getElementById("qa-status").textContent = "Voice refreshed";
  refreshAll();
});

document.getElementById("console-app-filter").addEventListener("input", renderConsoleApps);
document.getElementById("health-app-search").addEventListener("input", renderHealthApps);
document.getElementById("health-reindex-btn").addEventListener("click", async () => {
  await apiFetch("/api/apps/reindex", { method: "POST" });
  loadSystemHealth();
});
document.getElementById("log-source-filter").addEventListener("change", loadChatLogs);
document.getElementById("clear-logs-btn").addEventListener("click", async () => {
  await apiFetch("/api/history", { method: "DELETE" });
  loadChatLogs();
  refreshAll();
});
document.getElementById("refresh-audit-btn").addEventListener("click", loadAudit);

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
  loadKnowledgeBase();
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
  loadKnowledgeBase();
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
      statusEl.textContent = `Saved! Active provider: ${activeProv}`;
    }
    refreshAll();
  } catch (err) {
    statusEl.textContent = `Save failed: ${err.message}`;
  }
});

document.getElementById("voice-settings-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  await apiFetch("/api/settings", {
    method: "POST",
    body: JSON.stringify({
      wake_word_enabled: document.getElementById("vs-wake-enabled").checked,
      wake_phrases: document.getElementById("vs-wake-phrases").value,
      whisper_model: document.getElementById("vs-whisper").value,
      tts_enabled: document.getElementById("vs-tts-enabled").checked,
      tts_voice: document.getElementById("vs-tts-voice").value,
    }),
  });
  document.getElementById("vs-status").textContent = "Saved!";
  refreshAll();
});

document.getElementById("security-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const tok = document.getElementById("sec-token-val").value.trim();
  const payload = {
    safety_policy: document.getElementById("sec-policy").value,
    require_admin_token: document.getElementById("sec-token-enabled").checked,
  };
  if (tok) {
    payload.admin_token = tok;
    appState.adminToken = tok;
    localStorage.setItem("kurama_admin_token", tok);
  }
  await apiFetch("/api/settings", { method: "POST", body: JSON.stringify(payload) });
  document.getElementById("sec-status").textContent = "Saved!";
  refreshAll();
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
  document.getElementById("gs-status").textContent = "Saved!";
  refreshAll();
});

document.querySelectorAll("[data-hotkey-preset]").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.getElementById("gs-quickbox-hotkey").value = btn.dataset.hotkeyPreset;
  });
});

document.getElementById("gs-test-quickbox").addEventListener("click", async () => {
  const statusEl = document.getElementById("gs-quickbox-status");
  try {
    const res = await apiFetch("/api/quickbox/toggle", { method: "POST" });
    statusEl.textContent = res.ok ? "Toggled Quick Box." : "Run Kurama via desktop launcher to show overlay.";
  } catch (err) {
    statusEl.textContent = err.message;
  }
});

const recordBtn = document.getElementById("gs-record-hotkey");
recordBtn.addEventListener("click", () => {
  const inp = document.getElementById("gs-quickbox-hotkey");
  const statusEl = document.getElementById("gs-quickbox-status");
  appState.recordingHotkey = true;
  recordBtn.textContent = "Press keys…";
  statusEl.textContent = "Press a key combo (or click Win+Shift preset above).";

  const onKey = (ev) => {
    ev.preventDefault();
    ev.stopPropagation();
    const parts = [];
    if (ev.metaKey) parts.push("Win");
    if (ev.ctrlKey) parts.push("Ctrl");
    if (ev.altKey) parts.push("Alt");
    if (ev.shiftKey) parts.push("Shift");

    const rawKey = ev.key;
    const isMod = ["Meta", "Control", "Alt", "Shift", "OS"].includes(rawKey);
    if (!isMod) {
      const clean = rawKey === " " ? "Space" : (rawKey.length === 1 ? rawKey.toUpperCase() : rawKey);
      parts.push(clean);
    } else if (parts.length < 2) {
      return;
    }

    inp.value = parts.join("+");
    if (!isMod || parts.length >= 2) {
      cleanup();
      statusEl.textContent = `Captured ${inp.value} — click Save Shortcut.`;
    }
  };

  const cleanup = () => {
    appState.recordingHotkey = false;
    recordBtn.textContent = "Record Key";
    window.removeEventListener("keydown", onKey, true);
  };

  window.addEventListener("keydown", onKey, true);
});

document.getElementById("quickbox-settings-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const statusEl = document.getElementById("gs-quickbox-status");
  try {
    const res = await apiFetch("/api/settings", {
      method: "POST",
      body: JSON.stringify({
        quick_box_enabled: document.getElementById("gs-quickbox-enabled").checked,
        quick_box_auto_mic: document.getElementById("gs-quickbox-automic").checked,
        quick_box_hotkey: document.getElementById("gs-quickbox-hotkey").value.trim(),
      }),
    });
    document.getElementById("gs-quickbox-hotkey").value = res.quick_box_hotkey;
    statusEl.textContent = `Active shortcut saved: ${res.quick_box_hotkey}`;
    refreshAll();
  } catch (err) {
    statusEl.textContent = err.message;
  }
});

refreshAll();
connectWebSocket();
setInterval(refreshAll, 5000);
