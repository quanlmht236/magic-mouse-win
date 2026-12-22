/**
 * MagicTouch Win (Magic Utilities Style) — Web App Controller & Multi-Touch Simulator.
 */

const DEFAULT_APP_PROFILES = {
  browser: { label: "Trình duyệt (Chrome / Edge / Firefox)", enabled: true, scroll_speed: 34, horizontal_scroll: true, swipe_2f_horizontal: "browser_nav" },
  excel:   { label: "Bảng tính (Excel / Sheets)", enabled: true, scroll_speed: 26, horizontal_scroll: true, swipe_2f_horizontal: "off" },
  design:  { label: "Thiết kế (Figma / Photoshop / Blender)", enabled: true, scroll_speed: 24, horizontal_scroll: true, swipe_2f_horizontal: "off" },
  code:    { label: "Lập trình (VS Code / Cursor / JetBrains)", enabled: true, scroll_speed: 30, horizontal_scroll: true, swipe_2f_horizontal: "browser_nav" },
};

const DEFAULT_CONFIG = {
  enabled: true,
  left_handed: false,
  tap_to_click: false,
  middle_click_mode: "center_click",
  middle_zone_width: 350,
  smart_zoom_enabled: true,
  glass_sensitivity: 100,
  glass_deadzone: 6,
  hswipe_sensitivity: 100,
  suppress_touch_on_move: true,
  scroll_enabled: true,
  natural_scroll: false,
  horizontal_scroll: true,
  scroll_axis_lock: true,
  scroll_speed: 32,
  momentum_enabled: true,
  momentum_friction: 0.91,
  touch_hswipe_gesture: true,
  invert_hswipe: false,
  alt_touch_gestures: true,
  swipe_2f_horizontal: "browser_nav",
  swipe_3f_up: "task_view",
  swipe_3f_down: "show_desktop",
  swipe_3f_horizontal: "virtual_desktop",
  swipe_threshold: 220,
  bootcamp_right_gestures: true,
  low_battery_alert: 20,
  per_app_enabled: true,
  app_profiles: JSON.parse(JSON.stringify(DEFAULT_APP_PROFILES)),
};

const state = {
  config: loadLocalConfig(),
  ws: null,
  wsConnected: false,
  driverStatus: { connected: false, battery: 84, device_name: "Magic Mouse 2 (2015)" },
  simFingers: 1,
  activeTouches: [],
  ripples: [],
  scrollX: 0,
  scrollY: 0,
  localMomentumX: 0,
  localMomentumY: 0,
  toastTimer: null,
  simDragging: false,
  simOrigin: null,
  simLast: null,
  simLastTs: 0,
  simVelX: 0,
  simVelY: 0,
  simFired: false,
  simAxisLock: null,
  simAxisAccX: 0,
  simAxisAccY: 0,
};

const $ = (id) => document.getElementById(id);
const canvas = $("touch-canvas");
const ctx = canvas.getContext("2d");
const mouseSurface = $("magic-mouse-surface");

function loadLocalConfig() {
  try {
    const raw = localStorage.getItem("magictouch_mu_v2");
    if (raw) {
      const parsed = JSON.parse(raw);
      return {
        ...DEFAULT_CONFIG,
        ...parsed,
        app_profiles: { ...JSON.parse(JSON.stringify(DEFAULT_APP_PROFILES)), ...(parsed.app_profiles || {}) },
      };
    }
  } catch {}
  return JSON.parse(JSON.stringify(DEFAULT_CONFIG));
}

function saveLocalConfig() {
  try { localStorage.setItem("magictouch_mu_v2", JSON.stringify(state.config)); } catch {}
}

// Navigation
function initNav() {
  document.querySelectorAll(".nav-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".nav-btn").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".view-section").forEach((v) => v.classList.remove("active"));
      btn.classList.add("active");
      $(`view-${btn.dataset.view}`).classList.add("active");
    });
  });
}

function initTheme() {
  const saved = localStorage.getItem("magictouch_theme") || "light";
  document.documentElement.setAttribute("data-theme", saved);
  $("theme-toggle").checked = saved === "dark";
  $("theme-toggle").addEventListener("change", (e) => {
    const next = e.target.checked ? "dark" : "light";
    document.documentElement.setAttribute("data-theme", next);
    localStorage.setItem("magictouch_theme", next);
  });
}

function initScrollSandbox() {
  const apps = [
    "Chrome", "VS Code", "Excel", "Figma",
    "Explorer", "Notion", "Slack", "Spotify",
    "Photoshop", "Terminal", "Word", "Outlook",
    "PDF", "Blender", "Calendar", "Notes",
  ];
  const frag = document.createDocumentFragment();
  apps.forEach((name, idx) => {
    const d = document.createElement("div");
    d.className = "scroll-tile";
    d.innerHTML = `<span class="scroll-tile-id">#${String(idx + 1).padStart(2, "0")}</span><span class="scroll-tile-title">${name}</span>`;
    frag.appendChild(d);
  });
  $("scroll-content").appendChild(frag);
  updateScrollSandbox();
}

function updateScrollSandbox() {
  state.scrollX = Math.max(-280, Math.min(0, state.scrollX));
  state.scrollY = Math.max(-320, Math.min(0, state.scrollY));
  $("scroll-content").style.transform = `translate3d(${state.scrollX.toFixed(1)}px, ${state.scrollY.toFixed(1)}px, 0)`;
  $("scroll-coords").textContent = `X: ${Math.round(-state.scrollX)} · Y: ${Math.round(-state.scrollY)}`;
}

// Per-App Profiles UI
function renderProfiles() {
  const grid = $("profile-grid");
  grid.innerHTML = "";
  Object.entries(state.config.app_profiles).forEach(([pid, prof]) => {
    const card = document.createElement("div");
    card.className = "profile-card";
    card.style.opacity = state.config.per_app_enabled ? "1" : "0.5";
    card.innerHTML = `
      <div class="profile-head">
        <span class="profile-name">${prof.label}</span>
        <label class="switch">
          <input type="checkbox" data-prof="${pid}" data-field="enabled" ${prof.enabled ? "checked" : ""}>
          <span class="switch-slider"></span>
        </label>
      </div>
      <div class="profile-row">
        <span>Tốc độ cuộn: <strong id="pval-${pid}">${prof.scroll_speed}</strong></span>
        <input class="range-input" style="width:110px" type="range" min="4" max="63" value="${prof.scroll_speed}" data-prof="${pid}" data-field="scroll_speed">
      </div>
      <div class="profile-row">
        <span>Vuốt ngang 2 ngón</span>
        <select class="select-input" data-prof="${pid}" data-field="swipe_2f_horizontal">
          <option value="browser_nav" ${prof.swipe_2f_horizontal === "browser_nav" ? "selected" : ""}>Back / Forward</option>
          <option value="virtual_desktop" ${prof.swipe_2f_horizontal === "virtual_desktop" ? "selected" : ""}>Virtual Desktop</option>
          <option value="off" ${prof.swipe_2f_horizontal === "off" ? "selected" : ""}>Tắt</option>
        </select>
      </div>
    `;
    grid.appendChild(card);
  });

  grid.querySelectorAll("[data-prof]").forEach((el) => {
    const evt = el.type === "range" ? "input" : "change";
    el.addEventListener(evt, (e) => {
      const pid = e.target.dataset.prof;
      const field = e.target.dataset.field;
      const val = el.type === "checkbox" ? el.checked : el.type === "range" ? parseInt(el.value, 10) : el.value;
      const updated = JSON.parse(JSON.stringify(state.config.app_profiles));
      updated[pid][field] = val;
      if (field === "scroll_speed") {
        const lbl = $(`pval-${pid}`);
        if (lbl) lbl.textContent = String(val);
      }
      sendConfigPatch({ app_profiles: updated });
    });
  });
}

// Config Sync
const CHECKBOX_KEYS = [
  "enabled", "left_handed", "tap_to_click", "smart_zoom_enabled",
  "suppress_touch_on_move", "scroll_enabled", "natural_scroll",
  "horizontal_scroll", "scroll_axis_lock", "momentum_enabled",
  "per_app_enabled", "touch_hswipe_gesture", "invert_hswipe",
  "alt_touch_gestures", "bootcamp_right_gestures",
];

const RANGE_KEYS = [
  "glass_sensitivity", "hswipe_sensitivity", "glass_deadzone",
  "scroll_speed", "momentum_friction", "middle_zone_width",
  "swipe_threshold", "low_battery_alert",
];

const GLASS_PRESETS = {
  feather:  { glass_sensitivity: 145, hswipe_sensitivity: 135, glass_deadzone: 2 },
  balanced: { glass_sensitivity: 100, hswipe_sensitivity: 100, glass_deadzone: 6 },
  firm:     { glass_sensitivity: 75,  hswipe_sensitivity: 80,  glass_deadzone: 18 },
};

let meterDecayTimer = null;
function updateGlassMeter(rawIntensity = 0) {
  const dzBar = $("glass-deadzone-bar");
  const sigBar = $("glass-signal-bar");
  const statusEl = $("glass-meter-status");
  if (!dzBar || !sigBar || !statusEl) return;

  const dz = Number(state.config.glass_deadzone || 0);
  const gain = Number(state.config.glass_sensitivity || 100) / 100;
  // Full meter scale = 100 units
  const dzPct = Math.min(64, Math.round((dz * 1.6)));
  dzBar.style.width = `${dzPct}%`;

  const scaledSig = Math.min(100, Math.round(rawIntensity * gain * 1.2));
  sigBar.style.width = `${scaledSig}%`;
  const passed = rawIntensity * 1.6 > dz * 1.6;
  sigBar.style.background = rawIntensity === 0
    ? "var(--accent)"
    : passed ? "var(--success)" : "var(--warning)";

  if (rawIntensity > 0) {
    statusEl.textContent = passed
      ? `Nhận cảm ứng (${scaledSig}%) · Lọc rung: ${dz}`
      : `Đã lọc chạm nhẹ · Lọc rung: ${dz}`;
    clearTimeout(meterDecayTimer);
    meterDecayTimer = setTimeout(() => updateGlassMeter(0), 900);
  } else {
    statusEl.textContent = `Độ nhạy ${state.config.glass_sensitivity}% · Lọc rung: ${dz}`;
  }
}

function formatRangeVal(k, val) {
  if (k === "momentum_friction") return Number(val).toFixed(2);
  if (k === "low_battery_alert" || k === "glass_sensitivity" || k === "hswipe_sensitivity") return `${val}%`;
  return String(val);
}

function applyConfigToUI() {
  const cfg = state.config;
  CHECKBOX_KEYS.forEach((k) => {
    const el = $(`cfg-${k}`);
    if (el) el.checked = Boolean(cfg[k]);
  });
  RANGE_KEYS.forEach((k) => {
    const el = $(`cfg-${k}`);
    const vEl = $(`val-${k}`);
    if (el) el.value = cfg[k];
    if (vEl) vEl.textContent = formatRangeVal(k, cfg[k]);
  });
  ["middle_click_mode", "swipe_2f_horizontal", "swipe_3f_up", "swipe_3f_down", "swipe_3f_horizontal"].forEach((k) => {
    const el = $(`cfg-${k}`);
    if (el) el.value = cfg[k];
  });

  // Highlight matching glass preset pill if any
  document.querySelectorAll("[data-glass-preset]").forEach((btn) => {
    const p = GLASS_PRESETS[btn.dataset.glassPreset];
    const match = p
      && cfg.glass_sensitivity === p.glass_sensitivity
      && cfg.hswipe_sensitivity === p.hswipe_sensitivity
      && cfg.glass_deadzone === p.glass_deadzone;
    btn.classList.toggle("active", Boolean(match));
  });
  updateGlassMeter(0);

  // Update visual Left / Middle / Right click zones
  const showMid = cfg.middle_click_mode === "center_click";
  $("zone-middle").classList.toggle("hidden", !showMid);
  $("row-middle-zone").style.opacity = showMid ? "1" : "0.45";
  const pxW = Math.min(86, Math.max(28, Math.round((cfg.middle_zone_width / 600) * 76)));
  $("zone-middle").style.flexBasis = showMid ? `${pxW}px` : "0px";

  $("zone-left").textContent = cfg.left_handed ? "Phải" : "Trái";
  $("zone-right").textContent = cfg.left_handed ? "Trái" : "Phải";
  $("hand-mode-badge").textContent = cfg.left_handed ? "Thuận tay trái" : "Thuận tay phải";

  updateConnectionUI();
  renderProfiles();
}

function sendConfigPatch(patch) {
  state.config = { ...state.config, ...patch };
  saveLocalConfig();
  applyConfigToUI();
  if (state.ws && state.ws.readyState === WebSocket.OPEN) {
    state.ws.send(JSON.stringify({ type: "update_config", data: patch }));
  }
}

function bindConfigInputs() {
  CHECKBOX_KEYS.forEach((k) => {
    const el = $(`cfg-${k}`);
    if (el) el.addEventListener("change", (e) => sendConfigPatch({ [k]: e.target.checked }));
  });
  RANGE_KEYS.forEach((k) => {
    const el = $(`cfg-${k}`);
    if (!el) return;
    el.addEventListener("input", (e) => {
      const val = k === "momentum_friction" ? parseFloat(e.target.value) : parseInt(e.target.value, 10);
      sendConfigPatch({ [k]: val });
    });
  });
  ["middle_click_mode", "swipe_2f_horizontal", "swipe_3f_up", "swipe_3f_down", "swipe_3f_horizontal"].forEach((k) => {
    $(`cfg-${k}`).addEventListener("change", (e) => sendConfigPatch({ [k]: e.target.value }));
  });

  document.querySelectorAll("[data-glass-preset]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const preset = GLASS_PRESETS[btn.dataset.glassPreset];
      if (preset) {
        sendConfigPatch(preset);
        showToast(`Đã chọn chế độ nhạy mặt kính: ${btn.textContent}`);
      }
    });
  });

  $("cfg-startup").addEventListener("change", (e) => {
    if (state.ws && state.ws.readyState === WebSocket.OPEN) {
      state.ws.send(JSON.stringify({ type: "set_startup", enabled: e.target.checked }));
    } else {
      showToast("Tùy chọn khởi động cùng Windows hoạt động khi chạy Companion Driver");
    }
  });

  $("btn-reset-config").addEventListener("click", () => {
    state.config = JSON.parse(JSON.stringify(DEFAULT_CONFIG));
    saveLocalConfig();
    applyConfigToUI();
    if (state.ws && state.ws.readyState === WebSocket.OPEN) {
      state.ws.send(JSON.stringify({ type: "reset_config" }));
    }
    showToast("Đã khôi phục mặc định");
  });

  $("btn-clear-log").addEventListener("click", () => { $("event-log").innerHTML = ""; });
}

// WebSocket Bridge
let touchFadeTimer = null;
let hzFadeTimer = null;

function connectWebSocket() {
  if (location.protocol === "file:" || !location.host) {
    updateConnectionUI();
    return;
  }
  const wsUrl = `${location.protocol === "https:" ? "wss:" : "ws:"}//${location.host}/ws`;
  try {
    const ws = new WebSocket(wsUrl);
    state.ws = ws;
    ws.onopen = () => {
      state.wsConnected = true;
      updateConnectionUI();
      addLog("Đã kết nối Companion Driver v1.4", "system");
    };
    ws.onmessage = (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        if (msg.type === "init") {
          state.driverStatus = msg.data.status;
          state.config = { ...DEFAULT_CONFIG, ...msg.data.config };
          $("cfg-startup").checked = Boolean(msg.data.startup_enabled);
          applyConfigToUI();
        } else if (msg.type === "status") {
          state.driverStatus = msg.data;
          updateConnectionUI();
        } else if (msg.type === "config") {
          state.config = { ...DEFAULT_CONFIG, ...msg.data };
          applyConfigToUI();
        } else if (msg.type === "startup") {
          $("cfg-startup").checked = Boolean(msg.enabled);
        } else if (msg.type === "telemetry") {
          const { packet, hz, actions, active_profile, touch_intensity } = msg.data;
          if (!state.driverStatus.connected) {
            state.driverStatus.connected = true;
            updateConnectionUI();
          }
          $("hz-badge").textContent = `${hz} Hz`;
          if (typeof touch_intensity === "number") {
            updateGlassMeter(touch_intensity);
          } else if (packet.touches && packet.touches.length) {
            updateGlassMeter(35);
          }
          if (active_profile) {
            const pLabel = state.config.app_profiles[active_profile]?.label || "Mặc định";
            $("active-profile-badge").textContent = `Hồ sơ: ${pLabel.split(" (")[0]}`;
          }
          state.activeTouches = packet.touches || [];
          clearTimeout(touchFadeTimer);
          touchFadeTimer = setTimeout(() => {
            if (!state.simDragging) {
              state.activeTouches = [];
            }
          }, 420);
          clearTimeout(hzFadeTimer);
          hzFadeTimer = setTimeout(() => {
            if (!state.simDragging) {
              $("hz-badge").textContent = "0 Hz";
            }
          }, 1500);
          mouseSurface.classList.toggle("pressed", packet.left_button || packet.right_button);
          if (packet.raw_hex) $("raw-hex-box").textContent = packet.raw_hex;
          (actions || []).forEach(handleActionFeedback);
        } else if (msg.type === "actions") {
          (msg.data || []).forEach(handleActionFeedback);
        }
      } catch {}
    };
    ws.onclose = () => {
      state.wsConnected = false;
      updateConnectionUI();
      setTimeout(connectWebSocket, 3000);
    };
    ws.onerror = () => ws.close();
  } catch {
    updateConnectionUI();
  }
}

function updateConnectionUI() {
  const badge = $("connection-badge");
  const label = $("connection-label");
  if (state.wsConnected && state.driverStatus.connected) {
    badge.className = "status-badge connected";
    label.textContent = "Đã kết nối Bluetooth";
    $("device-name").textContent = state.driverStatus.device_name || "Magic Mouse 2 (2015)";
  } else if (state.wsConnected) {
    badge.className = "status-badge";
    label.textContent = "Driver sẵn sàng · Chờ chuột";
  } else {
    badge.className = "status-badge";
    label.textContent = "Chế độ Mô phỏng (Preview)";
  }

  const bat = state.driverStatus.battery ?? 84;
  $("battery-text").textContent = `${bat}%`;
  $("battery-fill").style.width = `${bat}%`;
  $("battery-fill").style.background = bat <= state.config.low_battery_alert ? "var(--danger)" : bat <= 40 ? "var(--warning)" : "var(--success)";
}

function handleActionFeedback(act) {
  if (act.kind === "scroll_v") {
    state.scrollY += act.value * 0.45;
    updateScrollSandbox();
    if (act.source !== "momentum") showToast(act.label);
  } else if (act.kind === "scroll_h") {
    state.scrollX += act.value * 0.45;
    updateScrollSandbox();
    if (act.source !== "momentum") showToast(act.label);
  } else {
    showToast(act.label);
    addLog(act.label, act.source || "gesture");
    state.ripples.push({ nx: 0.5, ny: 0.34, r: 8, alpha: 0.8 });
  }
}

function showToast(text) {
  const el = $("gesture-toast");
  el.textContent = text;
  el.classList.add("active");
  clearTimeout(state.toastTimer);
  state.toastTimer = setTimeout(() => el.classList.remove("active"), 1400);
}

function addLog(text, tag = "gesture") {
  const item = document.createElement("div");
  item.className = "log-item";
  item.innerHTML = `<span class="log-time">${new Date().toTimeString().slice(0, 8)}</span><span class="log-text">${text}</span><span class="log-tag">${tag}</span>`;
  $("event-log").prepend(item);
  while ($("event-log").children.length > 40) $("event-log").lastChild.remove();
}

// Interactive Multi-Touch Simulator
function initSimulator() {
  document.querySelectorAll(".finger-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".finger-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.simFingers = parseInt(btn.dataset.fingers, 10);
      showToast(`Đang mô phỏng ${state.simFingers} ngón tay — hãy kéo trên chuột`);
    });
  });

  function buildSimTouches(nx, ny, stateByte) {
    const out = [], c = state.simFingers;
    for (let i = 0; i < c; i++) {
      const fx = Math.max(0.08, Math.min(0.92, nx + (i - (c - 1) / 2) * 0.14));
      const fy = Math.max(0.08, Math.min(0.88, ny + (i === 1 && c === 3 ? -0.03 : 0)));
      out.push({ id: i + 1, nx: fx, ny: fy, x: Math.round(-1100 + fx * 2358), y: Math.round(-1589 + (1 - fy) * 3636), state: stateByte });
    }
    return out;
  }

  function emitSim(touches, leftBtn = false) {
    state.activeTouches = touches;
    const h = `12 ${leftBtn ? "01" : "00"} 00 00 00 00 00 00 00 00 00 00 00 00`;
    const b = touches.map((t) => {
      const x12 = t.x & 0xfff, y12 = -t.y & 0xfff;
      return [x12 & 0xff, ((x12 >> 8) & 0xf) | ((y12 & 0xf) << 4), (y12 >> 4) & 0xff, 26, 18, 16 | ((t.id & 3) << 6), ((t.id >> 2) & 3) | (32 << 2), t.state]
        .map((v) => v.toString(16).padStart(2, "0").toUpperCase()).join(" ");
    }).join(" ");
    $("raw-hex-box").textContent = b ? `${h} ${b}` : h;

    if (state.ws && state.ws.readyState === WebSocket.OPEN) {
      state.ws.send(JSON.stringify({ type: "simulate_touches", data: { touches, left_button: leftBtn } }));
    }
  }

  function normPos(e) {
    const r = mouseSurface.getBoundingClientRect();
    return { nx: Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)), ny: Math.max(0, Math.min(1, (e.clientY - r.top) / r.height)) };
  }

  mouseSurface.addEventListener("pointerdown", (e) => {
    e.preventDefault();
    mouseSurface.setPointerCapture(e.pointerId);
    const p = normPos(e);
    state.simDragging = true;
    state.simOrigin = p; state.simLast = p; state.simLastTs = performance.now();
    state.simVelX = 0; state.simVelY = 0; state.localMomentumX = 0; state.localMomentumY = 0;
    state.simFired = false; state.simAxisLock = null; state.simAxisAccX = 0; state.simAxisAccY = 0;
    emitSim(buildSimTouches(p.nx, p.ny, 0x30), false);
    $("hz-badge").textContent = "90 Hz";
  });

  mouseSurface.addEventListener("pointermove", (e) => {
    if (!state.simDragging) return;
    const now = performance.now(), dt = Math.max(0.008, (now - state.simLastTs) / 1000), p = normPos(e);
    emitSim(buildSimTouches(p.nx, p.ny, 0x40), false);

    let dxN = p.nx - state.simLast.nx, dyN = p.ny - state.simLast.ny;
    const simIntensity = Math.min(100, Math.round(Math.hypot(dxN, dyN) * 900));
    updateGlassMeter(simIntensity);

    if (!state.wsConnected && state.config.enabled) {
      const glassGain = Math.max(0.25, Math.min(3.0, (state.config.glass_sensitivity || 100) / 100));
      const hswipeGain = Math.max(0.25, Math.min(3.0, (state.config.hswipe_sensitivity || 100) / 100));
      const totalOriginDist = Math.hypot((p.nx - state.simOrigin.nx) * 180, (p.ny - state.simOrigin.ny) * 180);
      if (totalOriginDist <= (state.config.glass_deadzone || 0) * 0.45) {
        state.simLast = p; state.simLastTs = now;
        return;
      }

      if (state.simFingers === 1 && state.config.scroll_enabled) {
        if (state.config.scroll_axis_lock && !state.simAxisLock) {
          state.simAxisAccX += Math.abs(dxN); state.simAxisAccY += Math.abs(dyN);
          if (state.simAxisAccY > 0.025 || state.simAxisAccX > 0.025) {
            state.simAxisLock = state.simAxisAccY >= state.simAxisAccX * 1.3 ? "v" : "h";
          }
        }
        if (state.simAxisLock === "v") dxN = 0;
        if (state.simAxisLock === "h") dyN = 0;

        const spd = (220 + (state.config.scroll_speed / 63) * 420) * glassGain;
        const dir = state.config.natural_scroll ? 1 : -1;
        const my = dyN * spd * dir, mx = state.config.horizontal_scroll ? dxN * spd * dir : 0;
        state.scrollY += my; state.scrollX += mx; updateScrollSandbox();
        state.simVelY = state.simVelY * 0.5 + (my / dt) * 0.5;
        state.simVelX = state.simVelX * 0.5 + (mx / dt) * 0.5;
        const lockLabel = state.simAxisLock ? ` · Khóa trục ${state.simAxisLock === "v" ? "Dọc" : "Ngang"}` : "";
        showToast(`Cuộn mượt 1 ngón (${state.config.glass_sensitivity}%)${lockLabel}`);
      } else if (state.simFingers >= 2 && !state.simFired) {
        const tdx = (p.nx - state.simOrigin.nx) * 2358, tdy = (state.simOrigin.ny - p.ny) * 3636;
        const th = Math.max(70, state.config.swipe_threshold / (glassGain * hswipeGain));
        if (state.simFingers === 2 && Math.abs(tdx) >= th && state.config.swipe_2f_horizontal !== "off") {
          handleActionFeedback({ kind: "hotkey", label: tdx > 0 ? "Vuốt 2 ngón phải → Forward (Alt+→)" : "Vuốt 2 ngón trái → Back (Alt+←)", source: "2-finger" });
          state.simFired = true;
        } else if (state.simFingers === 3) {
          if (Math.abs(tdy) >= th && Math.abs(tdy) > Math.abs(tdx)) {
            handleActionFeedback({ kind: "hotkey", label: tdy > 0 ? "Vuốt 3 ngón lên → Task View (Win+Tab)" : "Vuốt 3 ngón xuống → Hiện Desktop (Win+D)", source: "3-finger" });
            state.simFired = true;
          } else if (Math.abs(tdx) >= th) {
            handleActionFeedback({ kind: "hotkey", label: tdx > 0 ? "Vuốt 3 ngón phải → Desktop trước" : "Vuốt 3 ngón trái → Desktop kế tiếp", source: "3-finger" });
            state.simFired = true;
          }
        }
      }
    }
    state.simLast = p; state.simLastTs = now;
  });

  function endDrag() {
    if (!state.simDragging) return;
    state.simDragging = false;
    emitSim([], false);
    $("hz-badge").textContent = "0 Hz";
    if (!state.wsConnected && state.simFingers === 1 && state.config.momentum_enabled && state.config.scroll_enabled) {
      if (Math.abs(state.simVelY) > 60 || Math.abs(state.simVelX) > 60) {
        state.localMomentumY = Math.max(-1800, Math.min(1800, state.simVelY));
        state.localMomentumX = Math.max(-1800, Math.min(1800, state.simVelX));
      }
    }
  }
  mouseSurface.addEventListener("pointerup", endDrag);
  mouseSurface.addEventListener("pointercancel", endDrag);

  $("btn-test-middle").onclick = () => {
    mouseSurface.classList.add("pressed");
    setTimeout(() => mouseSurface.classList.remove("pressed"), 140);
    triggerQuickTest("middle_click", true, "Middle Click (Nhấn vùng giữa)");
  };
  $("btn-test-2f").onclick = () => triggerQuickTest("hotkey", ["alt", "left"], "Vuốt 2 ngón trái → Back (Alt+←)");
  $("btn-test-3f-up").onclick = () => triggerQuickTest("hotkey", ["win", "tab"], "Vuốt 3 ngón lên → Task View (Win+Tab)");
  $("btn-test-zoom").onclick = () => triggerQuickTest("hotkey", ["ctrl", "plus"], "Smart Zoom (Ctrl + +)");
}

function triggerQuickTest(kind, value, label) {
  if (state.ws && state.ws.readyState === WebSocket.OPEN) {
    state.ws.send(JSON.stringify({ type: "test_action", kind, value, label }));
  } else {
    handleActionFeedback({ kind, value, label, source: "test" });
  }
}

// Experimental WebHID
$("btn-webhid").addEventListener("click", async () => {
  if (!("hid" in navigator)) {
    showToast("Trình duyệt không hỗ trợ WebHID (hãy dùng Chrome/Edge)");
    return;
  }
  try {
    const devs = await navigator.hid.requestDevice({
      filters: [{ vendorId: 0x004c, productId: 0x0269 }, { vendorId: 0x05ac, productId: 0x0269 }, { vendorId: 0x05ac, productId: 0x030d }],
    });
    if (!devs.length) return;
    const d = devs[0];
    await d.open();
    try { await d.sendFeatureReport(0xf1, new Uint8Array([0x02, 0x01])); } catch {}
    showToast(`WebHID kết nối: ${d.productName}`);
    addLog(`WebHID mở thành công: ${d.productName}`, "webhid");
  } catch (err) {
    showToast("Không mở được qua WebHID — hãy dùng Companion Driver trên Windows");
    addLog(`WebHID: ${err.message}`, "webhid");
  }
});

// 60Hz Renderer
let lastFrameTs = performance.now();
function renderLoop(now) {
  const dt = Math.min(0.05, (now - lastFrameTs) / 1000);
  lastFrameTs = now;
  if (!state.wsConnected && (Math.abs(state.localMomentumY) > 8 || Math.abs(state.localMomentumX) > 8)) {
    const dec = Math.pow(state.config.momentum_friction, dt * 60);
    state.scrollY += state.localMomentumY * dt;
    state.scrollX += state.localMomentumX * dt;
    state.localMomentumY *= dec;
    state.localMomentumX *= dec;
    updateScrollSandbox();
  }

  ctx.clearRect(0, 0, canvas.width, canvas.height);
  for (let i = state.ripples.length - 1; i >= 0; i--) {
    const rp = state.ripples[i];
    rp.r += 220 * dt; rp.alpha -= 1.6 * dt;
    if (rp.alpha <= 0) { state.ripples.splice(i, 1); continue; }
    ctx.beginPath(); ctx.arc(rp.nx * canvas.width, rp.ny * canvas.height, rp.r, 0, Math.PI * 2);
    ctx.strokeStyle = `rgba(0, 113, 227, ${rp.alpha.toFixed(2)})`; ctx.lineWidth = 3; ctx.stroke();
  }
  state.activeTouches.forEach((tp, idx) => {
    const cx = tp.nx * canvas.width, cy = tp.ny * canvas.height;
    ctx.beginPath(); ctx.ellipse(cx, cy, 28, 36, 0, 0, Math.PI * 2); ctx.fillStyle = "rgba(0, 113, 227, 0.16)"; ctx.fill();
    ctx.beginPath(); ctx.ellipse(cx, cy, 21, 29, 0, 0, Math.PI * 2); ctx.fillStyle = "rgba(0, 113, 227, 0.86)"; ctx.fill();
    ctx.fillStyle = "#fff"; ctx.font = "600 18px Inter, sans-serif"; ctx.textAlign = "center"; ctx.textBaseline = "middle";
    ctx.fillText(String(tp.id || idx + 1), cx, cy + 1);
  });
  requestAnimationFrame(renderLoop);
}

initNav();
initTheme();
initScrollSandbox();
applyConfigToUI();
bindConfigInputs();
initSimulator();
connectWebSocket();
addLog("MagicTouch Win (Magic Utilities Style) sẵn sàng", "system");
requestAnimationFrame(renderLoop);
