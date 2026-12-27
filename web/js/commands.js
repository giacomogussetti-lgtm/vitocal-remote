/**
 * Bidirectional Remote Control Controller for Vitocal 111-S & BTicino Smarther.
 * Routes commands to local Flask API when on LAN Wi-Fi, or securely via
 * GitHub Actions workflow_dispatch (apply_command.yml) when running over 4G/5G.
 */

const CUSTOM_PROFILES_KEY = "vitocal_custom_profiles";
const SAVED_SCHEDULES_KEY = "vitocal_saved_schedules";
const GH_CLIENT_CALLS_KEY = "vitocal_gh_client_calls";

const BUILTIN_PROFILES = {
  standby_hg: {
    summary: "Mettere Vitocal in STANDBY, BTicino in ANTIGELO (Grundfos spenta) e mettere in pausa l'Autopilota?",
    params: {
      profile_name: "Tutto Standby / Antigelo",
      autopilot_enabled: false,
      pdc_mode: "standby",
      bticino_mode: "hg",
    },
  },
  cop_day: {
    summary: "Attivare Carica Diurna Alto COP: PdC 11:00–16:00 (14°C, Risc+ACS) e BTicino 18.0°C per 5h (Grundfos accesa)?",
    params: {
      profile_name: "Carica Diurna Alto COP",
      autopilot_enabled: false,
      pdc_mode: "dhwAndHeating",
      pdc_reduced: 14,
      pdc_normal: 14,
      pdc_schedule: { days: ["mon", "tue", "wed", "thu", "fri", "sat", "sun"], start: "11:00", end: "16:00", mode: "reduced", clear: false },
      bticino_mode: "manual",
      bticino_temp: 18.0,
      bticino_duration_minutes: 300,
    },
  },
  preheat_arrival: {
    summary: "Avviare Pre-Riscaldamento Arrivo: PdC 07:00–22:00 (18°C, ACS 45°C) e BTicino 20.0°C per 4h (Grundfos attiva)?",
    params: {
      profile_name: "Pre-Riscaldamento Arrivo",
      autopilot_enabled: false,
      pdc_mode: "dhwAndHeating",
      pdc_normal: 18,
      pdc_reduced: 18,
      pdc_dhw: 45,
      pdc_schedule: { days: ["mon", "tue", "wed", "thu", "fri", "sat", "sun"], start: "07:00", end: "22:00", mode: "normal", clear: false },
      bticino_mode: "manual",
      bticino_temp: 20.0,
      bticino_duration_minutes: 240,
    },
  },
  comfort_modulate: {
    summary: "Attivare Comfort Modulante Anti-ON/OFF: PdC 07:00–22:00 (20°/17°C, ACS 45°C) e consenso Grundfos attivo 12h (22.0°C)?",
    params: {
      profile_name: "Comfort Modulante Anti-ON/OFF",
      autopilot_enabled: false,
      pdc_mode: "dhwAndHeating",
      pdc_normal: 20,
      pdc_reduced: 17,
      pdc_dhw: 45,
      pdc_schedule: { days: ["mon", "tue", "wed", "thu", "fri", "sat", "sun"], start: "07:00", end: "22:00", mode: "normal", clear: false },
      bticino_mode: "manual",
      bticino_temp: 22.0,
      bticino_duration_minutes: 720,
    },
  },
};

function trackClientGithubCall(count = 1) {
  try {
    const now = Date.now();
    const cutoff = now - 24 * 3600 * 1000;
    const raw = JSON.parse(localStorage.getItem(GH_CLIENT_CALLS_KEY) || "[]");
    const list = Array.isArray(raw) ? raw.filter(ts => typeof ts === "number" && ts >= cutoff) : [];
    for (let i = 0; i < count; i++) list.push(now);
    localStorage.setItem(GH_CLIENT_CALLS_KEY, JSON.stringify(list.slice(-1000)));
  } catch (e) {}
}
window.trackClientGithubCall = trackClientGithubCall;

const cmdState = {
  initialized: false,
  hydratedOnce: false,
  isSending: false,
  autopilotEnabled: false,
  autopilotState: "DISABLED",
  lastAutopilotConfig: null,
  lastAutopilotState: null,
  pendingAction: null,
  saveModalMode: null,
  baseline: {
    pdcMode: "dhwAndHeating",
    slope: 0.6,
    shift: 0,
    normal: 12,
    reduced: 12,
    dhw: 10,
    bticinoSp: 7.0,
    oat: 5.0,
    program: "standby",
  },
  dirty: {
    mode: false,
    curve: false,
    temps: false,
    bticino: false,
  },
};

function initCommandsUI() {
  if (cmdState.initialized) return;
  cmdState.initialized = true;

  populateTimeSelects();
  bindSteppers();
  bindDirtyWatchers();
  bindSchedulePlannerUI();
  bindProfileButtons();
  bindSaveProfileModal();
  bindCommandButtons();
  bindAutopilotButtons();
  bindConfirmModal();
  initHomeTabUI();
  updateCommandsTransportUI();
  updateCronQuotaPreview();
  renderApiQuotaMonitor();
}

function populateTimeSelects() {
  const startSel = document.getElementById("cmdSchedStart");
  const endSel = document.getElementById("cmdSchedEnd");
  if (!startSel || !endSel) return;

  const opts = [];
  for (let h = 0; h < 24; h++) {
    for (let m = 0; m < 60; m += 10) {
      const val = `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}`;
      opts.push(`<option value="${val}">${val}</option>`);
    }
  }
  const html = opts.join("");
  startSel.innerHTML = html;
  endSel.innerHTML = html;
  startSel.value = "11:00";
  endSel.value = "16:00";
}

function bindSteppers() {
  document.querySelectorAll(".btn-step").forEach(btn => {
    btn.addEventListener("click", () => {
      const targetId = btn.dataset.target;
      const stepDelta = parseFloat(btn.dataset.step);
      const input = document.getElementById(targetId);
      if (!input || isNaN(stepDelta)) return;

      const cur = parseFloat(input.value);
      const min = input.min !== "" ? parseFloat(input.min) : -999;
      const max = input.max !== "" ? parseFloat(input.max) : 999;
      const base = isNaN(cur) ? 0 : cur;
      const decimals = (String(Math.abs(stepDelta)).split(".")[1] || "").length;
      const next = Math.max(min, Math.min(max, Number((base + stepDelta).toFixed(decimals))));
      input.value = decimals > 0 ? next.toFixed(decimals) : String(Math.round(next));
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
  });
}

function bindDirtyWatchers() {
  const modeSel = document.getElementById("cmdPdcModeSelect");
  if (modeSel) {
    modeSel.addEventListener("change", () => {
      cmdState.dirty.mode = modeSel.value !== cmdState.baseline.pdcMode;
      updateCommandLeds();
    });
  }

  for (const id of ["cmdSlopeInput", "cmdShiftInput"]) {
    const el = document.getElementById(id);
    if (el) {
      el.addEventListener("input", () => {
        const s = parseFloat(document.getElementById("cmdSlopeInput").value);
        const sh = parseInt(document.getElementById("cmdShiftInput").value, 10);
        cmdState.dirty.curve = (Math.abs(s - cmdState.baseline.slope) > 0.05) || (sh !== cmdState.baseline.shift);
        updateCurvePreview();
        updateCommandLeds();
      });
    }
  }

  for (const id of ["cmdTempNormal", "cmdTempReduced", "cmdTempDhw"]) {
    const el = document.getElementById(id);
    if (el) {
      el.addEventListener("input", () => {
        const tn = parseInt(document.getElementById("cmdTempNormal").value, 10);
        const tr = parseInt(document.getElementById("cmdTempReduced").value, 10);
        const td = parseInt(document.getElementById("cmdTempDhw").value, 10);
        cmdState.dirty.temps = (tn !== cmdState.baseline.normal) || (tr !== cmdState.baseline.reduced) || (td !== cmdState.baseline.dhw);
        updateCurvePreview();
        updateCommandLeds();
      });
    }
  }

  const btSp = document.getElementById("cmdBticinoTemp");
  if (btSp) {
    btSp.addEventListener("input", () => {
      const val = parseFloat(btSp.value);
      cmdState.dirty.bticino = isNaN(val) || Math.abs(val - cmdState.baseline.bticinoSp) > 0.1;
      updateCommandLeds();
    });
  }
}

function updateCurvePreview() {
  const preview = document.getElementById("cmdCurveLwtPreview");
  if (!preview || typeof window.computeVitocalTargetLwt !== "function") return;
  const slope = parseFloat(document.getElementById("cmdSlopeInput").value);
  const shift = parseInt(document.getElementById("cmdShiftInput").value, 10);
  const tNorm = parseInt(document.getElementById("cmdTempNormal").value, 10);
  const tRed = parseInt(document.getElementById("cmdTempReduced").value, 10);

  const synthetic = {
    external_temp_c: cmdState.baseline.oat,
    heating_curve_slope: isNaN(slope) ? cmdState.baseline.slope : slope,
    heating_curve_shift: isNaN(shift) ? cmdState.baseline.shift : shift,
    normal_setpoint_c: isNaN(tNorm) ? cmdState.baseline.normal : tNorm,
    reduced_setpoint_c: isNaN(tRed) ? cmdState.baseline.reduced : tRed,
    active_program: cmdState.baseline.program === "reduced" ? "reduced" : "normal",
  };
  const lwt = window.computeVitocalTargetLwt(synthetic, true);
  const oatStr = cmdState.baseline.oat != null ? `${Number(cmdState.baseline.oat).toFixed(1)} °C` : "--";
  preview.textContent = lwt != null
    ? `🎯 Target LWT stimato (a OAT ${oatStr}): ${lwt.toFixed(1)} °C`
    : "🎯 Target LWT stimato: -- °C";
}

function updateCommandLeds() {
  setLed("ledPdcMode", cmdState.dirty.mode);
  setLed("ledPdcCurve", cmdState.dirty.curve);
  setLed("ledPdcTemps", cmdState.dirty.temps);
  setLed("ledBticinoSp", cmdState.dirty.bticino);
}

function setLed(id, isPending) {
  const el = document.getElementById(id);
  if (!el) return;
  el.textContent = isPending ? "🟠 Da inviare" : "🟢 Sincronizzato";
  el.classList.toggle("pending", isPending);
  el.classList.toggle("synced", !isPending);
}

function syncCommandsFromTelemetry(sample) {
  if (!sample) return;
  if (!cmdState.initialized) initCommandsUI();

  if (sample.active_mode) cmdState.baseline.pdcMode = sample.active_mode;
  if (sample.heating_curve_slope != null) cmdState.baseline.slope = Number(sample.heating_curve_slope);
  if (sample.heating_curve_shift != null) cmdState.baseline.shift = Math.round(Number(sample.heating_curve_shift));
  if (sample.normal_setpoint_c != null) cmdState.baseline.normal = Math.round(Number(sample.normal_setpoint_c));
  if (sample.reduced_setpoint_c != null) cmdState.baseline.reduced = Math.round(Number(sample.reduced_setpoint_c));
  if (sample.dhw_setpoint_c != null) cmdState.baseline.dhw = Math.round(Number(sample.dhw_setpoint_c));
  if (sample.indoor_setpoint_bticino_c != null) cmdState.baseline.bticinoSp = Number(sample.indoor_setpoint_bticino_c);
  if (sample.external_temp_c != null) cmdState.baseline.oat = Number(sample.external_temp_c);
  if (sample.active_program) cmdState.baseline.program = sample.active_program;

  if (!cmdState.dirty.mode) {
    const modeSel = document.getElementById("cmdPdcModeSelect");
    if (modeSel && ["standby", "dhw", "dhwAndHeating"].includes(cmdState.baseline.pdcMode)) {
      modeSel.value = cmdState.baseline.pdcMode;
    }
  }
  if (!cmdState.dirty.curve) {
    const slpEl = document.getElementById("cmdSlopeInput");
    const shfEl = document.getElementById("cmdShiftInput");
    if (slpEl) slpEl.value = cmdState.baseline.slope.toFixed(1);
    if (shfEl) shfEl.value = String(cmdState.baseline.shift);
  }
  if (!cmdState.dirty.temps) {
    const tn = document.getElementById("cmdTempNormal");
    const tr = document.getElementById("cmdTempReduced");
    const td = document.getElementById("cmdTempDhw");
    if (tn) tn.value = String(cmdState.baseline.normal);
    if (tr) tr.value = String(cmdState.baseline.reduced);
    if (td) td.value = String(cmdState.baseline.dhw);
  }
  if (!cmdState.dirty.bticino) {
    const btEl = document.getElementById("cmdBticinoTemp");
    if (btEl) btEl.value = cmdState.baseline.bticinoSp.toFixed(1);
  }

  const presetTag = document.getElementById("cmdPresetLiveState");
  if (presetTag) {
    const compOn = (sample.compressor_active === 1) || ((sample.compressor_modulation_percent || 0) > 0);
    const gfOn = sample.grundfos_pump_active === 1;
    presetTag.textContent = `PdC: ${compOn ? "ON" : "OFF"} | GF: ${gfOn ? "ON" : "OFF"}`;
  }

  const progTag = document.getElementById("cmdPdcActiveProg");
  if (progTag) {
    progTag.textContent = `PROG: ${(sample.active_program || "--").toUpperCase()}`;
  }

  const gfLiveBadge = document.getElementById("bticinoGrundfosLiveBadge");
  if (gfLiveBadge) {
    const gfOn = sample.grundfos_pump_active === 1;
    gfLiveBadge.textContent = gfOn ? "💧 Grundfos: ACCESA (Consenso attivo)" : "⏸ Grundfos: SPENTA (Standby)";
    gfLiveBadge.style.color = gfOn ? "#6ee7b7" : "#94a3b8";
  }

  cmdState.hydratedOnce = true;
  updateCurvePreview();
  updateCommandLeds();
  renderApiQuotaMonitor();
}

function updateCommandsTransportUI() {
  const badge = document.getElementById("cmdTransportBadge");
  const warn = document.getElementById("cmdTokenWarning");
  const hasBackend = typeof state !== "undefined" && state.backendConnected;
  const hasToken = typeof state !== "undefined" && Boolean(state.githubToken);

  if (badge) {
    badge.textContent = hasBackend ? "LAN Locale (Diretto)" : "Cloud Actions (4G/5G)";
    badge.style.color = hasBackend ? "#10b981" : "#38bdf8";
  }
  if (warn) {
    warn.style.display = (!hasBackend && !hasToken) ? "block" : "none";
    if (warn.dataset.bound !== "1") {
      warn.dataset.bound = "1";
      warn.style.cursor = "pointer";
      warn.addEventListener("click", () => {
        if (typeof window.openSettingsModal === "function") window.openSettingsModal();
      });
    }
  }
}

function getSelectedScheduleDays() {
  const chips = document.querySelectorAll("#schedDayPills .sched-day-chip.active");
  const out = [];
  chips.forEach(c => {
    if (c.dataset.day) out.push(c.dataset.day);
  });
  return out;
}

function setSelectedScheduleDays(days) {
  const allow = new Set(days || []);
  document.querySelectorAll("#schedDayPills .sched-day-chip").forEach(c => {
    c.classList.toggle("active", allow.has(c.dataset.day));
  });
}

function hhmmToMinutes(hhmm) {
  const parts = String(hhmm || "00:00").split(":");
  return (parseInt(parts[0], 10) || 0) * 60 + (parseInt(parts[1], 10) || 0);
}

function updateScheduleTimelineUI() {
  const startEl = document.getElementById("cmdSchedStart");
  const endEl = document.getElementById("cmdSchedEnd");
  const modeEl = document.getElementById("cmdSchedMode");
  const blockEl = document.getElementById("pdcScheduleBlock");
  const sumEl = document.getElementById("pdcScheduleSummaryText");
  if (!startEl || !endEl || !blockEl) return;

  const start = startEl.value || "11:00";
  const end = endEl.value || "16:00";
  const mode = modeEl ? modeEl.value : "reduced";
  const m1 = hhmmToMinutes(start);
  const m2 = hhmmToMinutes(end);
  const days = getSelectedScheduleDays();

  if (m2 <= m1) {
    blockEl.style.left = "0%";
    blockEl.style.width = "0%";
    blockEl.textContent = "";
    if (sumEl) sumEl.textContent = "⚠️ Orario fine deve seguire l'inizio.";
    return;
  }

  const leftPct = (m1 / 1440) * 100;
  const widthPct = ((m2 - m1) / 1440) * 100;
  blockEl.style.left = `${leftPct.toFixed(2)}%`;
  blockEl.style.width = `${widthPct.toFixed(2)}%`;
  blockEl.textContent = widthPct >= 14 ? `${start}–${end}` : "";
  blockEl.classList.toggle("is-normal", mode === "normal");

  if (sumEl) {
    const durH = ((m2 - m1) / 60).toFixed(1).replace(/\.0$/, "");
    const modeLabel = mode === "normal" ? "Normale" : "Ridotta";
    const daysLabel = days.length === 7 ? "Tutti i giorni" : `${days.length} gg (${days.join(", ")})`;
    sumEl.textContent = `${daysLabel} · ${start}–${end} (${durH}h, ${modeLabel}) · Fuori fascia: Standby`;
  }
}

function bindSchedulePlannerUI() {
  document.querySelectorAll("#schedDayPills .sched-day-chip").forEach(btn => {
    btn.addEventListener("click", () => {
      btn.classList.toggle("active");
      updateScheduleTimelineUI();
    });
  });

  for (const id of ["cmdSchedStart", "cmdSchedEnd", "cmdSchedMode"]) {
    const el = document.getElementById(id);
    if (el) el.addEventListener("change", updateScheduleTimelineUI);
  }

  document.querySelectorAll(".sched-quick-tpl").forEach(btn => {
    btn.addEventListener("click", () => {
      const sEl = document.getElementById("cmdSchedStart");
      const eEl = document.getElementById("cmdSchedEnd");
      const mEl = document.getElementById("cmdSchedMode");
      if (sEl && btn.dataset.start) sEl.value = btn.dataset.start;
      if (eEl && btn.dataset.end) eEl.value = btn.dataset.end;
      if (mEl && btn.dataset.mode) mEl.value = btn.dataset.mode;
      updateScheduleTimelineUI();
    });
  });

  const btnSaveSched = document.getElementById("btnSaveSchedulePreset");
  if (btnSaveSched) {
    btnSaveSched.addEventListener("click", () => openSaveProfileModal("schedule"));
  }

  renderSavedSchedulePresets();
  updateScheduleTimelineUI();
}

function loadJsonList(storageKey) {
  try {
    const raw = JSON.parse(localStorage.getItem(storageKey) || "[]");
    return Array.isArray(raw) ? raw : [];
  } catch (e) {
    return [];
  }
}

function saveJsonList(storageKey, arr) {
  try {
    localStorage.setItem(storageKey, JSON.stringify(arr));
  } catch (e) {}
}

function renderSavedSchedulePresets() {
  const wrap = document.getElementById("savedSchedulePresets");
  if (!wrap) return;
  const list = loadJsonList(SAVED_SCHEDULES_KEY);
  if (!list.length) {
    wrap.innerHTML = "";
    return;
  }
  wrap.innerHTML = list.map((item, idx) => `
    <span class="saved-chip-item">
      <button type="button" class="saved-chip-apply" data-sched-idx="${idx}">🗓️ ${item.name} (${item.start}–${item.end})</button>
      <button type="button" class="saved-chip-del" data-sched-del="${idx}" title="Elimina">×</button>
    </span>
  `).join("");

  wrap.querySelectorAll("[data-sched-idx]").forEach(btn => {
    btn.addEventListener("click", () => {
      const item = loadJsonList(SAVED_SCHEDULES_KEY)[parseInt(btn.dataset.schedIdx, 10)];
      if (!item) return;
      setSelectedScheduleDays(item.days || ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]);
      const sEl = document.getElementById("cmdSchedStart");
      const eEl = document.getElementById("cmdSchedEnd");
      const mEl = document.getElementById("cmdSchedMode");
      const syncEl = document.getElementById("cmdSchedSyncGrundfos");
      if (sEl) sEl.value = item.start;
      if (eEl) eEl.value = item.end;
      if (mEl) mEl.value = item.mode || "reduced";
      if (syncEl && item.syncGrundfos != null) syncEl.checked = Boolean(item.syncGrundfos);
      updateScheduleTimelineUI();
      showToast(`🗓️ Caricato orario "${item.name}"`);
    });
  });

  wrap.querySelectorAll("[data-sched-del]").forEach(btn => {
    btn.addEventListener("click", () => {
      const idx = parseInt(btn.dataset.schedDel, 10);
      const cur = loadJsonList(SAVED_SCHEDULES_KEY);
      cur.splice(idx, 1);
      saveJsonList(SAVED_SCHEDULES_KEY, cur);
      renderSavedSchedulePresets();
    });
  });
}

function bindProfileButtons() {
  document.querySelectorAll("[data-builtin-profile]").forEach(btn => {
    btn.addEventListener("click", () => {
      const prof = BUILTIN_PROFILES[btn.dataset.builtinProfile];
      if (!prof) return;
      requestCommandConfirm("apply_full_profile", prof.params, prof.summary, "all");
    });
  });

  const btnSaveProf = document.getElementById("btnSaveCustomProfile");
  if (btnSaveProf) {
    btnSaveProf.addEventListener("click", () => openSaveProfileModal("profile"));
  }

  const btnQuickArrival = document.getElementById("btnQuickPreheatArrival");
  if (btnQuickArrival) {
    btnQuickArrival.addEventListener("click", () => {
      const prof = BUILTIN_PROFILES.preheat_arrival;
      if (prof) requestCommandConfirm("apply_full_profile", prof.params, prof.summary, "all");
    });
  }

  renderCustomProfiles();
}

function renderCustomProfiles() {
  const wrap = document.getElementById("customProfilesList");
  if (!wrap) return;
  const list = loadJsonList(CUSTOM_PROFILES_KEY);
  if (!list.length) {
    wrap.innerHTML = '<span class="cmd-muted-note">Nessun profilo personalizzato salvato.</span>';
    return;
  }
  wrap.innerHTML = list.map((p, idx) => `
    <span class="saved-chip-item">
      <button type="button" class="saved-chip-apply" data-prof-idx="${idx}">⭐ ${p.name}</button>
      <button type="button" class="saved-chip-del" data-prof-del="${idx}" title="Elimina">×</button>
    </span>
  `).join("");

  wrap.querySelectorAll("[data-prof-idx]").forEach(btn => {
    btn.addEventListener("click", () => {
      const item = loadJsonList(CUSTOM_PROFILES_KEY)[parseInt(btn.dataset.profIdx, 10)];
      if (!item || !item.params) return;
      const summary = `Applicare profilo salvato "${item.name}" (PdC ${item.params.pdc_mode}, T=${item.params.pdc_normal}/${item.params.pdc_reduced}°C, BTicino ${item.params.bticino_temp || item.params.bticino_mode})?`;
      requestCommandConfirm("apply_full_profile", item.params, summary, "all");
    });
  });

  wrap.querySelectorAll("[data-prof-del]").forEach(btn => {
    btn.addEventListener("click", () => {
      const idx = parseInt(btn.dataset.profDel, 10);
      const cur = loadJsonList(CUSTOM_PROFILES_KEY);
      cur.splice(idx, 1);
      saveJsonList(CUSTOM_PROFILES_KEY, cur);
      renderCustomProfiles();
    });
  });
}

function openSaveProfileModal(mode) {
  cmdState.saveModalMode = mode;
  const modal = document.getElementById("saveProfileModal");
  const titleEl = document.getElementById("saveProfileModalTitle");
  const hintEl = document.getElementById("saveProfileModalHint");
  const inp = document.getElementById("inputSaveProfileName");
  if (!modal) return;
  if (mode === "schedule") {
    if (titleEl) titleEl.textContent = "🗓️ Salva Preset Fascia Oraria";
    if (hintEl) hintEl.textContent = "Salva giorni, orario inizio/fine e coordinazione pompa Grundfos per richiamarli in 1 tocco.";
    if (inp) inp.value = "";
  } else {
    if (titleEl) titleEl.textContent = "⭐ Salva Profilo Impianto Completo";
    if (hintEl) hintEl.textContent = "Salva curva, temperature PdC, fascia oraria e consenso pompa BTicino attualmente impostati a video.";
    if (inp) inp.value = "";
  }
  modal.classList.add("open");
  modal.setAttribute("aria-hidden", "false");
  document.body.classList.add("modal-open");
  if (inp) setTimeout(() => inp.focus(), 40);
}

function closeSaveProfileModal() {
  const modal = document.getElementById("saveProfileModal");
  if (!modal) return;
  modal.classList.remove("open");
  modal.setAttribute("aria-hidden", "true");
  if (!document.querySelector(".modal-overlay.open")) {
    document.body.classList.remove("modal-open");
  }
  cmdState.saveModalMode = null;
}

function bindSaveProfileModal() {
  const modal = document.getElementById("saveProfileModal");
  if (!modal || modal.dataset.bound === "1") return;
  modal.dataset.bound = "1";

  const closeBtn = document.getElementById("btnCloseSaveProfileModal");
  const cancelBtn = document.getElementById("btnCancelSaveProfile");
  const confirmBtn = document.getElementById("btnConfirmSaveProfile");
  if (closeBtn) closeBtn.addEventListener("click", closeSaveProfileModal);
  if (cancelBtn) cancelBtn.addEventListener("click", closeSaveProfileModal);
  modal.addEventListener("click", (e) => {
    if (e.target === modal) closeSaveProfileModal();
  });

  if (confirmBtn) {
    confirmBtn.addEventListener("click", () => {
      const nameEl = document.getElementById("inputSaveProfileName");
      const name = (nameEl ? nameEl.value : "").trim();
      if (!name) {
        showToast("⚠️ Inserisci un nome per il preset.");
        return;
      }

      if (cmdState.saveModalMode === "schedule") {
        const days = getSelectedScheduleDays();
        const start = document.getElementById("cmdSchedStart").value;
        const end = document.getElementById("cmdSchedEnd").value;
        const mode = document.getElementById("cmdSchedMode").value;
        const syncGrundfos = Boolean(document.getElementById("cmdSchedSyncGrundfos").checked);
        const list = loadJsonList(SAVED_SCHEDULES_KEY);
        list.push({ name, days, start, end, mode, syncGrundfos });
        saveJsonList(SAVED_SCHEDULES_KEY, list);
        renderSavedSchedulePresets();
        showToast(`✅ Orario "${name}" salvato!`);
      } else {
        const days = getSelectedScheduleDays();
        const start = document.getElementById("cmdSchedStart").value;
        const end = document.getElementById("cmdSchedEnd").value;
        const schedMode = document.getElementById("cmdSchedMode").value;
        const btTemp = Number(parseFloat(document.getElementById("cmdBticinoTemp").value).toFixed(1));
        const btDur = parseInt(document.getElementById("cmdBticinoDuration").value, 10) || 180;
        const params = {
          profile_name: name,
          autopilot_enabled: false,
          pdc_mode: document.getElementById("cmdPdcModeSelect").value,
          curve_slope: Number(parseFloat(document.getElementById("cmdSlopeInput").value).toFixed(1)),
          curve_shift: parseInt(document.getElementById("cmdShiftInput").value, 10),
          pdc_normal: parseInt(document.getElementById("cmdTempNormal").value, 10),
          pdc_reduced: parseInt(document.getElementById("cmdTempReduced").value, 10),
          pdc_dhw: parseInt(document.getElementById("cmdTempDhw").value, 10),
          pdc_schedule: { days: days.length ? days : ["mon","tue","wed","thu","fri","sat","sun"], start, end, mode: schedMode, clear: false },
          bticino_mode: btTemp <= 7.0 ? "hg" : "manual",
          ...(btTemp > 7.0 ? { bticino_temp: btTemp, bticino_duration_minutes: btDur } : {}),
        };
        const list = loadJsonList(CUSTOM_PROFILES_KEY);
        list.push({ name, params });
        saveJsonList(CUSTOM_PROFILES_KEY, list);
        renderCustomProfiles();
        showToast(`✅ Profilo "${name}" salvato!`);
      }
      closeSaveProfileModal();
    });
  }
}

function bindCommandButtons() {
  // Resets
  const btnResetCurve = document.getElementById("btnResetPdcCurve");
  if (btnResetCurve) {
    btnResetCurve.addEventListener("click", () => {
      document.getElementById("cmdSlopeInput").value = cmdState.baseline.slope.toFixed(1);
      document.getElementById("cmdShiftInput").value = String(cmdState.baseline.shift);
      cmdState.dirty.curve = false;
      updateCurvePreview();
      updateCommandLeds();
    });
  }

  const btnResetBt = document.getElementById("btnResetBticinoSp");
  if (btnResetBt) {
    btnResetBt.addEventListener("click", () => {
      document.getElementById("cmdBticinoTemp").value = cmdState.baseline.bticinoSp.toFixed(1);
      cmdState.dirty.bticino = false;
      updateCommandLeds();
    });
  }

  // Presets
  const btnSyncPulse = document.getElementById("btnPresetSyncPulse");
  if (btnSyncPulse) {
    btnSyncPulse.addEventListener("click", () => {
      const temp = parseFloat(document.getElementById("cmdSyncTemp").value);
      const dur = parseInt(document.getElementById("cmdSyncDuration").value, 10);
      requestCommandConfirm(
        "preset_sync_pulse",
        { temp, duration_minutes: dur },
        `Avviare ciclo sincronizzato: PdC in Riscaldamento + ACS e BTicino a ${temp.toFixed(1)} °C per ${dur} minuti (accendendo la Grundfos)?`,
        "all"
      );
    });
  }

  const btnStopAll = document.getElementById("btnPresetStopAll");
  if (btnStopAll) {
    btnStopAll.addEventListener("click", () => {
      requestCommandConfirm(
        "preset_stop_all",
        {},
        "Mettere la Vitocal 111-S in STANDBY e il BTicino Smarther in modalità ANTIGELO (HG)?",
        "all"
      );
    });
  }

  // Viessmann Mode
  const btnMode = document.getElementById("btnSendPdcMode");
  if (btnMode) {
    btnMode.addEventListener("click", () => {
      const mode = document.getElementById("cmdPdcModeSelect").value;
      requestCommandConfirm(
        "viessmann_mode",
        { mode },
        `Impostare la modalità operativa Vitocal su "${mode}"?`,
        "mode"
      );
    });
  }

  // Viessmann Curve
  const btnCurve = document.getElementById("btnSendPdcCurve");
  if (btnCurve) {
    btnCurve.addEventListener("click", () => {
      const slope = Number(parseFloat(document.getElementById("cmdSlopeInput").value).toFixed(1));
      const shift = parseInt(document.getElementById("cmdShiftInput").value, 10);
      requestCommandConfirm(
        "viessmann_curve",
        { slope, shift },
        `Inviare nuova Curva Climatica alla Vitocal: Slope = ${slope.toFixed(1)}, Shift = ${shift} K?`,
        "curve"
      );
    });
  }

  // Viessmann Temperatures
  const btnTemps = document.getElementById("btnSendPdcTemps");
  if (btnTemps) {
    btnTemps.addEventListener("click", () => {
      const normal = parseInt(document.getElementById("cmdTempNormal").value, 10);
      const reduced = parseInt(document.getElementById("cmdTempReduced").value, 10);
      const dhw = parseInt(document.getElementById("cmdTempDhw").value, 10);
      requestCommandConfirm(
        "viessmann_temps",
        { normal, reduced, dhw },
        `Impostare le temperature Vitocal: Normale = ${normal} °C, Ridotta = ${reduced} °C, Bollitore ACS = ${dhw} °C?`,
        "temps"
      );
    });
  }

  const btnDhwBoost = document.getElementById("btnSendDhwBoost");
  if (btnDhwBoost) {
    btnDhwBoost.addEventListener("click", () => {
      requestCommandConfirm(
        "viessmann_dhw_boost",
        { active: true },
        "Avviare una carica singola rapida del bollitore ACS sanitario?",
        null
      );
    });
  }

  // Viessmann Schedule (Visual 24h Planner + Optional Grundfos Interlock)
  const btnSched = document.getElementById("btnSendPdcSchedule");
  if (btnSched) {
    btnSched.addEventListener("click", () => {
      const days = getSelectedScheduleDays();
      if (!days.length) {
        showToast("⚠️ Seleziona almeno un giorno della settimana.");
        return;
      }
      const start = document.getElementById("cmdSchedStart").value;
      const end = document.getElementById("cmdSchedEnd").value;
      const mode = document.getElementById("cmdSchedMode").value;
      if (start >= end) {
        showToast("⚠️ L'orario di fine deve essere successivo all'inizio.");
        return;
      }
      const syncGf = Boolean(document.getElementById("cmdSchedSyncGrundfos") && document.getElementById("cmdSchedSyncGrundfos").checked);
      if (syncGf) {
        const durMin = Math.max(60, Math.min(720, hhmmToMinutes(end) - hhmmToMinutes(start)));
        const btTarget = Math.max(18.0, parseFloat(document.getElementById("cmdBticinoTemp").value) || 18.0);
        requestCommandConfirm(
          "apply_full_profile",
          {
            profile_name: `Fascia ${start}–${end} + Grundfos`,
            pdc_mode: "dhwAndHeating",
            pdc_schedule: { days, start, end, mode, clear: false },
            bticino_mode: "manual",
            bticino_temp: btTarget,
            bticino_duration_minutes: durMin,
          },
          `Applicare fascia PdC (${days.join(", ")}) ${start}–${end} (${mode}) E attivare il consenso pompa BTicino (${btTarget.toFixed(1)} °C per ${durMin} min) per modulare senza tagli?`,
          "all"
        );
      } else {
        requestCommandConfirm(
          "viessmann_schedule",
          { days, start, end, mode, clear: false },
          `Impostare fascia oraria PdC (${days.join(", ")}) dalle ${start} alle ${end} in modalità "${mode}"?`,
          null
        );
      }
    });
  }

  const btnClearSched = document.getElementById("btnClearPdcSchedule");
  if (btnClearSched) {
    btnClearSched.addEventListener("click", () => {
      const days = getSelectedScheduleDays();
      if (!days.length) {
        showToast("⚠️ Seleziona almeno un giorno della settimana.");
        return;
      }
      requestCommandConfirm(
        "viessmann_schedule",
        { days, clear: true },
        `Svuotare le fasce orarie PdC per (${days.join(", ")}) lasciando il circuito in Standby?`,
        null
      );
    });
  }

  // Quick Grundfos Force Pump ON
  const btnForcePump = document.getElementById("btnBtForcePumpOn");
  if (btnForcePump) {
    btnForcePump.addEventListener("click", () => {
      requestCommandConfirm(
        "bticino_setpoint",
        { mode: "manual", temp: 20.0, duration_minutes: 240 },
        "Forzare il consenso pompa Grundfos ACCESA (BTicino manuale 20.0 °C per 4 ore) affinché la PdC moduli liberamente?",
        "bticino"
      );
    });
  }

  // BTicino Manual Setpoint
  const btnBtManual = document.getElementById("btnSendBticinoManual");
  if (btnBtManual) {
    btnBtManual.addEventListener("click", () => {
      const temp = Number(parseFloat(document.getElementById("cmdBticinoTemp").value).toFixed(1));
      const dur = parseInt(document.getElementById("cmdBticinoDuration").value, 10);
      requestCommandConfirm(
        "bticino_setpoint",
        { mode: "manual", temp, duration_minutes: dur },
        `Impostare BTicino Smarther (Corridoio) in manuale a ${temp.toFixed(1)} °C per ${dur} minuti?`,
        "bticino"
      );
    });
  }

  // BTicino Mode Pills
  document.querySelectorAll(".cmd-bt-mode").forEach(btn => {
    btn.addEventListener("click", () => {
      const mode = btn.dataset.mode;
      const labelMap = { home: "Programma Settimanale (Home)", hg: "Antigelo (HG)", away: "Assente (Away)" };
      requestCommandConfirm(
        "bticino_setpoint",
        { mode },
        `Passare il termostato BTicino Smarther a: ${labelMap[mode] || mode}?`,
        "bticino"
      );
    });
  });

  // BTicino Schedule Switch
  const btnBtSched = document.getElementById("btnSendBticinoSchedule");
  if (btnBtSched) {
    btnBtSched.addEventListener("click", () => {
      const sel = document.getElementById("cmdBticinoScheduleSelect");
      const val = sel ? sel.value : "";
      const opt = sel && sel.selectedOptions ? sel.selectedOptions[0] : null;
      const label = opt ? opt.textContent : val;
      const payload = (opt && opt.dataset.id) ? { schedule_id: opt.dataset.id, schedule_name: label } : { schedule_name: val };
      requestCommandConfirm(
        "bticino_switch_schedule",
        payload,
        `Attivare sul BTicino Smarther la programmazione "${label}"?`,
        null
      );
    });
  }

  const btnRefSched = document.getElementById("btnRefreshSchedules");
  if (btnRefSched) {
    btnRefSched.addEventListener("click", refreshSchedulesFromLocal);
  }
}

async function refreshSchedulesFromLocal() {
  if (!state.backendConnected) {
    showToast("ℹ️ Rilettura dinamica disponibile su Wi-Fi locale; elenco precaricato pronto.");
    return;
  }
  try {
    const res = await fetch("./api/schedules");
    const data = await res.json();
    if (data && data.success && Array.isArray(data.bticino_schedules) && data.bticino_schedules.length) {
      const sel = document.getElementById("cmdBticinoScheduleSelect");
      if (sel) {
        sel.innerHTML = data.bticino_schedules.map(sc =>
          `<option value="${sc.name}" data-id="${sc.id}" ${sc.selected ? "selected" : ""}>${sc.name}${sc.selected ? " (Attiva)" : ""}</option>`
        ).join("");
        showToast("✅ Programmazioni BTicino aggiornate dal server locale.");
      }
    }
  } catch (e) {
    showToast(`⚠️ Errore lettura programmazioni: ${e.message}`);
  }
}

function requestCommandConfirm(command, params, summaryText, dirtyKey) {
  if (cmdState.isSending) {
    showToast("⏳ Un altro comando è già in esecuzione...");
    return;
  }
  updateCommandsTransportUI();
  const forceCloud = command === "cronjob_test";
  const useLocal = state.backendConnected && !forceCloud;
  if (!useLocal && !state.githubToken) {
    showToast("⚠️ Inserisci il GitHub Personal Access Token nella scheda Sync per testare/comandare via GitHub Actions!");
    return;
  }

  cmdState.pendingAction = { command, params, dirtyKey, forceCloud };
  const modal = document.getElementById("commandConfirmModal");
  const sumEl = document.getElementById("cmdConfirmSummary");
  const routeEl = document.getElementById("cmdConfirmRouteHint");
  const cancelBtn = document.getElementById("btnCancelCmdConfirm");

  if (sumEl) sumEl.textContent = summaryText;
  if (routeEl) {
    routeEl.textContent = useLocal
      ? "🔌 Canale: Server Locale Wi-Fi (esecuzione diretta ~2–4 s)."
      : "☁️ Canale: GitHub Actions (apply_command.yml, esecuzione ~25–35 s).";
  }

  // Show Donatina judging banner for heating target changes & away antifrost
  const mamaConfirmBox = document.getElementById("cmdConfirmMamaBox");
  if (mamaConfirmBox) {
    const hasTemp = params && params.comfort_target_temp_c != null;
    const isAwayCmd = command === "autopilot_activate_away";
    if (hasTemp || isAwayCmd) {
      const nextT = isAwayCmd ? 10.0 : Number(params.comfort_target_temp_c);
      const mood = getMamaTempMood(nextT);
      const prevCfgT = (cmdState.lastAutopilotConfig && cmdState.lastAutopilotConfig.comfort_target_temp_c != null)
        ? Number(cmdState.lastAutopilotConfig.comfort_target_temp_c)
        : null;
      const isRaising = !isAwayCmd && prevCfgT != null && nextT > prevCfgT + 0.05 && nextT >= 18.5;
      let qText = mood.confirmQuotes[0];
      if (isAwayCmd) {
        qText = "«Casa vuota e minimo consumo? Bravi, finalmente qualcuno che usa la testa!»";
      } else if (isRaising && mood.raiseQuotes && mood.raiseQuotes.length) {
        qText = mood.raiseQuotes[Math.floor(Math.random() * mood.raiseQuotes.length)];
      } else if (mood.confirmQuotes && mood.confirmQuotes.length) {
        qText = mood.confirmQuotes[Math.floor(Math.random() * mood.confirmQuotes.length)];
      }
      const tagText = isAwayCmd
        ? "😇 Donatina approva!"
        : (nextT >= 21.0
          ? "🔥 ALLARME BOLLETTA! Donatina ti fulmina"
          : (nextT >= 19.5
            ? "😤 Donatina ti sta giudicando male"
            : (nextT >= 18.5 ? "🤨 Donatina controlla il contatore" : "💚 Donatina approva la scelta")));
      applyConfirmMamaBanner("cmdConfirmMama", mood, qText, tagText, true);
    } else {
      mamaConfirmBox.style.display = "none";
    }
  }

  if (modal) {
    modal.classList.add("open");
    modal.setAttribute("aria-hidden", "false");
    document.body.classList.add("modal-open");
    if (cancelBtn) setTimeout(() => cancelBtn.focus(), 40);
  }
}

function closeConfirmModal() {
  const modal = document.getElementById("commandConfirmModal");
  if (!modal) return;
  modal.classList.remove("open");
  modal.setAttribute("aria-hidden", "true");
  if (!document.querySelector(".modal-overlay.open")) {
    document.body.classList.remove("modal-open");
  }
  cmdState.pendingAction = null;
}

function bindConfirmModal() {
  const modal = document.getElementById("commandConfirmModal");
  if (!modal || modal.dataset.bound === "1") return;
  modal.dataset.bound = "1";

  const closeBtn = document.getElementById("btnCloseCmdConfirm");
  const cancelBtn = document.getElementById("btnCancelCmdConfirm");
  const confirmBtn = document.getElementById("btnConfirmSendCmd");

  if (closeBtn) closeBtn.addEventListener("click", closeConfirmModal);
  if (cancelBtn) cancelBtn.addEventListener("click", closeConfirmModal);
  modal.addEventListener("click", (e) => {
    if (e.target === modal) closeConfirmModal();
  });

  if (confirmBtn) {
    confirmBtn.addEventListener("click", async () => {
      if (!cmdState.pendingAction) return;
      const action = cmdState.pendingAction;
      closeConfirmModal();
      await executeCommandAction(action);
    });
  }
}

function setReceiptBanner(statusClass, text) {
  const box = document.getElementById("lastCommandReceiptBox");
  if (!box) return;
  box.className = `cmd-receipt-box ${statusClass || ""}`.trim();
  box.textContent = text;
}

function clearDirtyFlag(dirtyKey) {
  if (!dirtyKey) return;
  if (dirtyKey === "home_targets") {
    homeTabState.comfortEdited = false;
    homeTabState.lastComfortEditAnchor = "thermostat";
    homeTabState.summerEdited = false;
    return;
  }
  if (dirtyKey === "home_comfort") {
    homeTabState.comfortEdited = false;
    homeTabState.lastComfortEditAnchor = "thermostat";
    return;
  }
  if (dirtyKey === "home_summer") {
    homeTabState.summerEdited = false;
    return;
  }
  if (dirtyKey === "all") {
    cmdState.dirty = { mode: false, curve: false, temps: false, bticino: false };
    homeTabState.comfortEdited = false;
    homeTabState.lastComfortEditAnchor = "thermostat";
    homeTabState.summerEdited = false;
  } else if (dirtyKey in cmdState.dirty) {
    cmdState.dirty[dirtyKey] = false;
  }
  updateCommandLeds();
}

function setHomeResultBanner(isOk, text) {
  const banner = document.getElementById("homeResultBanner");
  const txtEl = document.getElementById("homeResultText");
  if (!banner || !txtEl) return;
  if (homeTabState.resultTimer) {
    clearTimeout(homeTabState.resultTimer);
    homeTabState.resultTimer = null;
  }
  banner.classList.remove("is-ok", "is-err");
  banner.classList.add(isOk ? "is-ok" : "is-err");
  txtEl.textContent = text;
  banner.style.display = "flex";
  homeTabState.resultTimer = setTimeout(() => {
    banner.style.display = "none";
  }, 15000);
}

function setHomePendingState(isPending, text) {
  const banner = document.getElementById("homePendingBanner");
  const textEl = document.getElementById("homePendingText");
  const resBanner = document.getElementById("homeResultBanner");
  if (isPending && resBanner) resBanner.style.display = "none";
  if (banner) banner.style.display = isPending ? "flex" : "none";
  if (textEl && text) textEl.textContent = text;
  for (const id of [
    "btnHomeActivateComfort",
    "btnHomeActivateAway",
    "btnHomeActivateSummer",
    "btnHomeApplyTargets",
    "btnHomeCancelComfortTargets",
    "chkHomeComfortDhw",
    "btnHomeLegionellaPostpone",
    "btnHomeEditDhwTimer",
    "btnHomeClearDhwTimer",
    "btnHomeDhwBoost",
    "btnHomeTempMinus",
    "btnHomeTempPlus",
    "btnHomeNightTempMinus",
    "btnHomeNightTempPlus",
    "selHomeNightStart",
    "selHomeNightEnd",
    "btnOpenNightModal",
    "btnApplyNightModal",
    "btnHomeDhwMinus",
    "btnHomeDhwPlus",
    "btnHomeApplySummerDhw",
    "btnHomeCancelSummerDhw",
    "btnHomeSummerDhwBoost",
    "btnHomeSummerDhwMinus",
    "btnHomeSummerDhwPlus",
  ]) {
    const btn = document.getElementById(id);
    if (btn) btn.disabled = Boolean(isPending);
  }
  document.querySelectorAll("#homeNightSegCtrl .home-seg-btn").forEach(btn => {
    btn.disabled = Boolean(isPending);
  });
}

async function executeCommandAction({ command, params, dirtyKey, forceCloud }) {
  cmdState.isSending = true;
  setHomePendingState(true, "Invio comando alla PdC in corso (~35 sec)... Attendi conferma.");

  if (state.backendConnected && !forceCloud) {
    setReceiptBanner("pending", `⏳ Invio comando '${command}' tramite server locale...`);
    try {
      const res = await fetch("./api/command", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ command, params }),
      });
      const data = await res.json();
      if (res.ok && data.success) {
        clearDirtyFlag(dirtyKey);
        setReceiptBanner("ok", `✅ ${data.message}`);
        setHomeResultBanner(true, "✅ Comando ricevuto e confermato dalla PdC!");
        showToast("✅ Comando eseguito e verificato!");
        if (data.sample) {
          state.samples.push(data.sample);
          state.latestSample = data.sample;
          updateUI();
        }
        await refreshAutopilotStatus();
      } else {
        setReceiptBanner("err", `❌ ${data.message || "Errore esecuzione comando"}`);
        setHomeResultBanner(false, `❌ Errore: ${data.message || "Comando non riuscito"}`);
        showToast(`❌ ${data.message || "Errore comando"}`);
      }
    } catch (e) {
      setReceiptBanner("err", `❌ Errore rete locale: ${e.message}`);
      setHomeResultBanner(false, `❌ Errore rete: ${e.message}`);
      showToast(`❌ Errore rete: ${e.message}`);
    } finally {
      cmdState.isSending = false;
      setHomePendingState(false);
    }
    return;
  }

  // Remote execution via GitHub Actions workflow_dispatch
  const dispatchAtMs = Date.now();
  setReceiptBanner("pending", `⏳ Invio '${command}' a GitHub Actions (apply_command.yml)...`);
  try {
    const url = `https://api.github.com/repos/${state.repo}/actions/workflows/apply_command.yml/dispatches`;
    trackClientGithubCall(1);
    const res = await fetch(url, {
      method: "POST",
      headers: {
        "Accept": "application/vnd.github.v3+json",
        "Authorization": `Bearer ${state.githubToken}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        ref: "main",
        inputs: {
          command,
          payload_json: JSON.stringify(params || {}),
        },
      }),
    });

    if (res.status !== 204) {
      const errJson = await res.json().catch(() => ({}));
      throw new Error(`HTTP ${res.status}: ${errJson.message || "Verifica token (permesso Actions/Workflow)"}`);
    }

    showToast("🚀 Comando inviato al cloud! Attendo conferma dall'impianto (~35s)...");
    setReceiptBanner("pending", `🚀 Ordine '${command}' preso in carico dal runner GitHub. Attendo esito...`);
    setHomePendingState(true, "⏳ La PdC sta ricevendo il comando (~30 sec)... Attendi conferma.");

    const receipt = await pollCommandReceipt(dispatchAtMs);
    if (receipt) {
      if (receipt.success) {
        clearDirtyFlag(dirtyKey);
        setReceiptBanner("ok", `✅ [${formatReceiptTime(receipt.timestamp_utc)}] ${receipt.message}`);
        setHomeResultBanner(true, "✅ Comando ricevuto e confermato dalla PdC!");
        showToast("✅ Impianto aggiornato con successo!");
      } else {
        setReceiptBanner("err", `❌ [${formatReceiptTime(receipt.timestamp_utc)}] ${receipt.message}`);
        setHomeResultBanner(false, `❌ Errore: ${receipt.message}`);
        showToast(`⚠️ Comando non riuscito: ${receipt.message}`);
      }
      await syncWithGitHub(false);
      await refreshAutopilotStatus();
    } else {
      setReceiptBanner("pending", "ℹ️ Il runner sta ancora completando l'operazione. Premi 🔄 tra qualche secondo.");
      setHomeResultBanner(true, "⏳ Comando spedito: premi 🔄 tra pochi secondi per confermare.");
    }
  } catch (e) {
    setReceiptBanner("err", `❌ Invio fallito: ${e.message}`);
    setHomeResultBanner(false, `❌ Invio fallito: ${e.message}`);
    showToast(`❌ ${e.message}`);
  } finally {
    cmdState.isSending = false;
    setHomePendingState(false);
  }
}

async function fetchDataJson(filename, refSha = null) {
  const fetcher = (typeof window.fetchWithTimeout === "function")
    ? window.fetchWithTimeout
    : (u, o) => fetch(u, o);
  try {
    if (state.backendConnected) {
      const res = await fetcher(`./data/${filename}?t=${Date.now()}`, { cache: "no-store" }, 12000);
      if (res.ok) return await res.json();
    } else if (refSha) {
      const rawShaUrl = `https://raw.githubusercontent.com/${state.repo}/${refSha}/data/${filename}`;
      let res = await fetcher(rawShaUrl, { cache: "no-store" }, 12000);
      if (!res.ok && (res.status === 404 || res.status === 401 || res.status === 403) && state.githubToken) {
        const apiUrl = `https://api.github.com/repos/${state.repo}/contents/data/${filename}?ref=${refSha}&t=${Date.now()}`;
        trackClientGithubCall(1);
        res = await fetcher(apiUrl, {
          cache: "no-store",
          headers: {
            "Authorization": `Bearer ${state.githubToken}`,
            "Accept": "application/vnd.github.v3.raw",
          },
        }, 12000);
      }
      if (res.ok) return await res.json();
    } else if (state.githubToken) {
      const apiUrl = `https://api.github.com/repos/${state.repo}/contents/data/${filename}?ref=main&t=${Date.now()}`;
      trackClientGithubCall(1);
      const res = await fetcher(apiUrl, {
        cache: "no-store",
        headers: {
          "Authorization": `Bearer ${state.githubToken}`,
          "Accept": "application/vnd.github.v3.raw",
        },
      }, 12000);
      if (res.ok) return await res.json();
    } else {
      const rawUrl = `https://raw.githubusercontent.com/${state.repo}/main/data/${filename}?t=${Date.now()}`;
      const res = await fetcher(rawUrl, { cache: "no-store" }, 12000);
      if (res.ok) return await res.json();
    }
  } catch (e) {
    // File may not exist yet or request timed out
  }
  return null;
}

async function fetchLastCommandReceipt() {
  return fetchDataJson("last_command.json");
}

function clampInt(val, min, max, fallback) {
  const n = parseInt(val, 10);
  if (isNaN(n)) return fallback;
  return Math.max(min, Math.min(max, n));
}

function readAutopilotFormValues() {
  return {
    t_min_c: parseFloat(document.getElementById("apTMin").value),
    t_max_c: parseFloat(document.getElementById("apTMax").value),
    t_emergency_c: parseFloat(document.getElementById("apTEmergency").value),
    target_lwt_delta_k: parseFloat(document.getElementById("apDeltaLwt").value),
    min_target_lwt_c: parseFloat(document.getElementById("apMinLwt")?.value || "24.0"),
    max_target_lwt_c: parseFloat(document.getElementById("apMaxLwt")?.value || "26.5"),
    max_cycle_minutes: parseInt(document.getElementById("apMaxCycle").value, 10),
    puffer_drain_minutes: parseInt(document.getElementById("apDrainMin").value, 10),
    cop_window_start: document.getElementById("apWinStart").value || "11:00",
    cop_window_end: document.getElementById("apWinEnd").value || "16:00",
    soft_start_enabled: Boolean(document.getElementById("apSoftStartEnabled")?.checked),
    soft_start_step_minutes: clampInt(document.getElementById("apSoftStartStep")?.value, 10, 60, 25),
    soft_start_min_lwt_c: parseFloat(document.getElementById("apSoftStartMinLwt")?.value || "21.8"),
    defrost_guard_enabled: Boolean(document.getElementById("apDefrostGuardEnabled")?.checked),
    defrost_trim_threshold_count: clampInt(document.getElementById("apDefrostThresh")?.value, 1, 5, 2),
    defrost_guard_oat_max_c: parseFloat(document.getElementById("apDefrostOatMax")?.value || "5.5"),
    defrost_min_safe_lwt_c: parseFloat(document.getElementById("apDefrostMinSafeLwt")?.value || "22.0"),
    defrost_min_delta_k: parseFloat(document.getElementById("apDefrostMinDeltaK")?.value || "13.5"),
    inverter_min_mod_pct: clampInt(document.getElementById("apInverterMinMod")?.value, 20, 55, 38),
    anti_seize_days: clampInt(document.getElementById("apAntiSeizeDays")?.value, 0, 30, 4),
    dynamic_cron_enabled: Boolean(document.getElementById("apDynamicCron").checked),
    cron_idle_minutes: clampInt(document.getElementById("apCronIdle")?.value, 1, 60, 15),
    cron_armed_minutes: clampInt(document.getElementById("apCronArmed")?.value, 1, 30, 5),
    cron_active_minutes: clampInt(document.getElementById("apCronActive")?.value, 1, 15, 1),
    cron_comfort_startup_minutes: clampInt(document.getElementById("apCronComfortStartup")?.value, 1, 15, 3),
    comfort_startup_hours: clampInt(document.getElementById("apComfortStartupHours")?.value, 1, 12, 5),
    cron_comfort_steady_minutes: clampInt(document.getElementById("apCronComfortSteady")?.value, 2, 30, 5),
    cron_summer_minutes: clampInt(document.getElementById("apCronSummer")?.value, 5, 60, 15),
    comfort_normal_max_lwt_c: parseFloat(document.getElementById("apComfortNormalMaxLwt")?.value || "39.5"),
    comfort_boost_enabled: false,
    comfort_base_shift_k: clampInt(document.getElementById("apComfortBaseShift")?.value, -10, 5, -5),
    comfort_trim_cooldown_minutes: clampInt(document.getElementById("apComfortTrimCooldown")?.value, 60, 480, 180),
    comfort_bticino_force_on_temp_c: parseFloat(document.getElementById("apComfortBticinoForce")?.value || "26.0"),
    comfort_solar_pause_enabled: Boolean(document.getElementById("apSolarPauseEnabled")?.checked ?? true),
    comfort_solar_pause_delta_c: parseFloat(document.getElementById("apSolarPauseDeltaC")?.value || "0.5"),
    comfort_solar_gf_stop_delta_k: parseFloat(document.getElementById("apSolarGfStopDeltaK")?.value || "8.5"),
    comfort_night_eco_enabled: Boolean(document.getElementById("apNightEcoEnabled")?.checked ?? true),
    comfort_night_eco_delta_c: parseFloat(document.getElementById("apNightEcoDeltaC")?.value || "0.8"),
    comfort_day_preheat_enabled: Boolean(document.getElementById("apDayPreheatEnabled")?.checked ?? true),
    comfort_dhw_pre_evening_enabled: Boolean(document.getElementById("apDhwPreEveningEnabled")?.checked ?? true),
    legionella_enabled: Boolean(document.getElementById("apLegionellaEnabled")?.checked ?? true),
    legionella_night_hour: (() => {
      const allowed = [23, 0, 1, 2, 3];
      const v = parseInt(document.getElementById("apLegionellaNightHour")?.value ?? "3", 10);
      return allowed.includes(v) ? v : 3;
    })(),
    legionella_interval_days: clampInt(document.getElementById("apLegionellaIntervalDays")?.value, 3, 30, 7),
    legionella_idle_days_trigger: clampInt(document.getElementById("apLegionellaIdleDays")?.value, 1, 30, 5),
    defrost_clean_finish_enabled: Boolean(document.getElementById("apDefrostCleanFinishEnabled")?.checked),
    defrost_clean_finish_max_wait_min: clampInt(document.getElementById("apDefrostCleanFinishMaxWait")?.value, 5, 30, 20),
    soft_curve_tuning_enabled: Boolean(document.getElementById("apSoftCurveTuning")?.checked),
    adaptive_model_enabled: Boolean(document.getElementById("apAdaptiveModelEnabled")?.checked),
    adaptive_model_apply_targets: Boolean(document.getElementById("apAdaptiveModelApply")?.checked),
    weather_planner_enabled: Boolean(document.getElementById("apWeatherPlannerEnabled")?.checked),
    weather_dynamic_window_enabled: Boolean(document.getElementById("apWeatherDynamicWindow")?.checked),
    anti_short_cycle_enabled: Boolean(document.getElementById("apAntiShortCycleEnabled")?.checked),
    predictive_prearm_enabled: Boolean(document.getElementById("apPredictivePrearmEnabled")?.checked),
    weather_defer_enabled: Boolean(document.getElementById("apWeatherDeferEnabled")?.checked),
    weather_search_start: document.getElementById("apWeatherSearchStart")?.value || "11:00",
    weather_search_end: document.getElementById("apWeatherSearchEnd")?.value || "17:00",
    weather_window_hours: clampInt(document.getElementById("apWeatherWindowHours")?.value, 2, 9, 5),
    min_cycle_minutes: clampInt(document.getElementById("apMinCycleMin")?.value, 45, 240, 120),
    max_window_extension_minutes: clampInt(document.getElementById("apMaxWinExtMin")?.value, 0, 240, 120),
    prearm_max_above_tmin_c: parseFloat(document.getElementById("apPrearmMaxAbove")?.value || "0.6"),
    prearm_emergency_margin_c: parseFloat(document.getElementById("apPrearmEmergMargin")?.value || "0.4"),
    weather_arbitrage_cop_delta: parseFloat(document.getElementById("apWeatherArbDelta")?.value || "0.25"),
    weather_min_cop_gain: parseFloat(document.getElementById("apWeatherMinGain")?.value || "0.08"),
    weather_refresh_hours: clampInt(document.getElementById("apWeatherRefreshH")?.value, 1, 12, 3),
    min_cycle_end_temp_c: parseFloat(document.getElementById("apMinEndTemp")?.value || "8.2"),
    window_lock_before_start_minutes: clampInt(document.getElementById("apWinLockMin")?.value, 15, 240, 90),
  };
}

function updateCronQuotaPreview() {
  const el = document.getElementById("apCronQuotaPreview");
  if (!el) return;
  const idleMin = clampInt(document.getElementById("apCronIdle")?.value, 1, 60, 15);
  const actMin = clampInt(document.getElementById("apCronActive")?.value, 1, 15, 1);
  const cStartMin = clampInt(document.getElementById("apCronComfortStartup")?.value, 1, 15, 3);
  const cSteadyMin = clampInt(document.getElementById("apCronComfortSteady")?.value, 2, 30, 5);
  const idleCalls24 = Math.round((1440 / idleMin) * 2);
  const comfortCalls24 = Math.round((1440 / cSteadyMin) * 2);
  const pctComfort = ((comfortCalls24 / 1450) * 100).toFixed(0);
  const warn = comfortCalls24 > 1100;
  el.textContent = `Stima polling Viessmann: ~${idleCalls24}/24h Casa Vuota IDLE · ~${comfortCalls24}/24h Comfort H24 (${pctComfort}% quota, avvio ${cStartMin}m → regime ${cSteadyMin}m · max ${actMin}m) · Quota Guard auto >1150`;
  el.style.color = warn ? "#fbbf24" : "#bae6fd";
}

function bindAutopilotButtons() {
  const synHeader = document.getElementById("autopilotSynopticHeader") || document.getElementById("autopilotSynopticBanner");
  if (synHeader) {
    synHeader.addEventListener("click", () => {
      const cmdTabBtn = document.querySelector('.nav-item[data-tab="tab-commands"]');
      if (cmdTabBtn) cmdTabBtn.click();
    });
  }

  const btnSynWx = document.getElementById("btnSynWxOpenCommands");
  if (btnSynWx) {
    btnSynWx.addEventListener("click", () => {
      const cmdTabBtn = document.querySelector('.nav-item[data-tab="tab-commands"]');
      if (cmdTabBtn) cmdTabBtn.click();
      const brainDrawer = document.getElementById("apPredictiveBrainDrawer");
      if (brainDrawer) brainDrawer.open = true;
    });
  }

  for (const id of ["apCronIdle", "apCronArmed", "apCronActive", "apCronComfortStartup", "apCronComfortSteady", "apCronSummer"]) {
    const inp = document.getElementById(id);
    if (inp) inp.addEventListener("input", updateCronQuotaPreview);
  }

  const btnAway = document.getElementById("btnActivateFullAutoAway");
  if (btnAway) {
    btnAway.addEventListener("click", () => {
      const vals = readAutopilotFormValues();
      if (isNaN(vals.t_min_c) || isNaN(vals.t_max_c) || vals.t_max_c <= vals.t_min_c) {
        showToast("⚠️ T_max deve essere maggiore di T_min.");
        return;
      }
      const promptMsg = cmdState.autopilotEnabled
        ? `L'Autopilota è già attivo (${cmdState.autopilotState}). Ri-applicare i fail-safe hardware e i parametri attuali (fascia ${vals.cop_window_start}–${vals.cop_window_end}, polling ${vals.cron_idle_minutes}/${vals.cron_armed_minutes}/${vals.cron_active_minutes}m)?`
        : `Attivare CUSTODIA AUTOMATICA MONTAGNA (Full-Auto)?\nMetterà subito la PdC in Standby (fascia sicurezza ${vals.cop_window_start}–${vals.cop_window_end}), BTicino in Antigelo (7.0 °C) e gestirà automaticamente cicli lunghi se T casa scende sotto ${vals.t_min_c.toFixed(1)} °C.`;
      requestCommandConfirm("autopilot_activate_away", vals, promptMsg, null);
    });
  }

  const btnDisable = document.getElementById("btnDisableAutopilot");
  if (btnDisable) {
    btnDisable.addEventListener("click", () => {
      if (!cmdState.autopilotEnabled) {
        showToast("ℹ️ L'Autopilota è già disattivato (controllo manuale).");
        return;
      }
      requestCommandConfirm(
        "autopilot_configure",
        { enabled: false },
        "Disattivare l'Autopilota Full-Auto e tornare al controllo manuale?",
        null
      );
    });
  }

  const btnSave = document.getElementById("btnSaveAutopilotConfig");
  if (btnSave) {
    btnSave.addEventListener("click", () => {
      const vals = readAutopilotFormValues();
      if (isNaN(vals.t_min_c) || isNaN(vals.t_max_c) || vals.t_max_c <= vals.t_min_c) {
        showToast("⚠️ T_max deve essere maggiore di T_min.");
        return;
      }
      requestCommandConfirm(
        "autopilot_configure",
        vals,
        `Salvare parametri Autopilota (Avvio ${vals.t_min_c}°C → Stacco ${vals.t_max_c}°C, Polling ${vals.cron_idle_minutes}/${vals.cron_armed_minutes}/${vals.cron_active_minutes}m${vals.soft_curve_tuning_enabled ? ", Self-Tuning Soft ON" : ""})?`,
        null
      );
    });
  }

  const btnLegNow = document.getElementById("btnTriggerLegionellaNow");
  if (btnLegNow) {
    btnLegNow.addEventListener("click", () => {
      const cfg = cmdState.lastAutopilotConfig || {};
      const allowedH = [23, 0, 1, 2, 3];
      const rawNh = cfg.legionella_night_hour != null ? Number(cfg.legionella_night_hour) : 3;
      const nightHNum = allowedH.includes(rawNh) ? rawNh : 3;
      const nightH = String(nightHNum).padStart(2, "0");
      const nowLoc = new Date();
      const nowMin = nowLoc.getHours() * 60 + nowLoc.getMinutes();
      const inSafeStartWin = (nowMin >= (22 * 60 + 25)) || (nowMin <= (3 * 60 + 45));
      if (inSafeStartWin) {
        requestCommandConfirm(
          "legionella_trigger_now",
          {},
          "Avviare ora un ciclo di sanificazione Antilegionella (ACS a 60 °C in Silent + L1 con chiusura prima delle 05:50)?",
          null
        );
      } else {
        requestCommandConfirm(
          "legionella_postpone_night",
          {},
          `Fuori fascia notturna Silent + L1 (22:20–05:50): di giorno la resistenza elettrica è bloccata da hardware e la PdC non è in Silent Mode.\n\nVuoi prenotare il ciclo Antilegionella (60 °C) per stanotte alle ${nightH}:00?`,
          null
        );
      }
    });
  }
}

async function refreshAutopilotStatus(refSha = null) {
  let cfg = null;
  let st = null;
  if (state.backendConnected) {
    try {
      const fetcher = (typeof window.fetchWithTimeout === "function")
        ? window.fetchWithTimeout
        : (u, o) => fetch(u, o);
      const res = await fetcher("./api/autopilot", { cache: "no-store" }, 12000);
      const data = await res.json();
      if (data && data.success) {
        cfg = data.config;
        st = data.state;
      }
    } catch (e) {}
  }
  const [fCfg, fSt, tm, wf] = await Promise.all([
    cfg ? Promise.resolve(cfg) : fetchDataJson("autopilot_config.json", refSha),
    st ? Promise.resolve(st) : fetchDataJson("autopilot_state.json", refSha),
    fetchDataJson("thermal_model.json", refSha),
    fetchDataJson("weather_forecast.json", refSha),
  ]);
  cfg = fCfg;
  st = fSt;
  if (tm) cmdState.lastThermalModel = tm;
  if (wf) cmdState.lastWeatherForecast = wf;
  if (cfg || st) {
    renderAutopilotUI(cfg || {}, st || {});
  } else {
    if (typeof renderHomeTab === "function") renderHomeTab();
    renderApiQuotaMonitor();
  }
}

function renderAutopilotUI(cfg, st) {
  cmdState.lastAutopilotConfig = cfg;
  cmdState.lastAutopilotState = st;
  if (typeof updateConnectionHealthUI === "function" && typeof state !== "undefined" && state.latestSample) {
    updateConnectionHealthUI(state.latestSample);
  }

  const enabled = Boolean(cfg.enabled);
  const cfgMode = String(cfg.mode || (st && st.active_mode_profile) || "away_antifrost");
  const stateCode = enabled ? (st.state || "IDLE") : "DISABLED";
  cmdState.autopilotEnabled = enabled;
  cmdState.autopilotState = stateCode;

  const tMin = cfg.t_min_c != null ? Number(cfg.t_min_c).toFixed(1) : "7.5";

  const badge = document.getElementById("autopilotStatusBadge");
  if (badge) {
    badge.textContent = stateCode;
    badge.classList.remove("synced", "pending", "state-heating", "state-drain");
    if (stateCode === "HEATING_SYNC" || stateCode === "COMFORT_ACTIVE") badge.classList.add("state-heating");
    else if (stateCode === "PUFFER_DRAIN") badge.classList.add("state-drain");
    else if (stateCode === "ARMED") badge.classList.add("pending");
    else if (enabled) badge.classList.add("synced");
  }

  const btnAway = document.getElementById("btnActivateFullAutoAway");
  if (btnAway) {
    const isAwayActive = enabled && cfgMode === "away_antifrost";
    btnAway.classList.toggle("is-active", isAwayActive);
    if (!enabled) {
      btnAway.textContent = `🛡️ ATTIVA ASSENZA MONTAGNA (Full-Auto ${tMin} °C)`;
    } else if (cfgMode === "comfort_home") {
      btnAway.textContent = "🛡️ PASSA A ASSENZA MONTAGNA (ora: Comfort H24)";
    } else if (cfgMode === "summer_dhw") {
      btnAway.textContent = "🛡️ PASSA A ASSENZA MONTAGNA (ora: Estate ACS)";
    } else if (stateCode === "ARMED") {
      btnAway.textContent = "🟠 ASSENZA ATTIVA — ARMATO (Attesa COP)";
    } else if (stateCode === "HEATING_SYNC") {
      btnAway.textContent = "🔥 ASSENZA ATTIVA — RISCALDAMENTO IN CORSO";
    } else if (stateCode === "PUFFER_DRAIN") {
      btnAway.textContent = "💧 ASSENZA ATTIVA — SCARICO PUFFER";
    } else {
      btnAway.textContent = `✅ ASSENZA ATTIVA (Standby · Avvio ≤ ${tMin} °C)`;
    }
  }

  const btnDisable = document.getElementById("btnDisableAutopilot");
  if (btnDisable) {
    btnDisable.disabled = !enabled;
    btnDisable.style.opacity = enabled ? "1" : "0.55";
    btnDisable.textContent = enabled ? "✋ Disattiva (Torna Manuale)" : "✋ Già in Manuale";
    btnDisable.classList.toggle("btn-danger", enabled);
    btnDisable.classList.toggle("btn-secondary", !enabled);
  }

  const reasonEl = document.getElementById("autopilotStateReason");
  if (reasonEl && st.last_action_reason) {
    reasonEl.textContent = st.last_action_reason;
  }

  const slopeEl = document.getElementById("apMetricSlope");
  const lwtEl = document.getElementById("apMetricLwt");
  const winEl = document.getElementById("apMetricWindow");
  const cronEl = document.getElementById("apMetricCron");
  if (slopeEl) {
    const slp = st.indoor_slope_c_per_h != null ? Number(st.indoor_slope_c_per_h).toFixed(2) : "--";
    slopeEl.textContent = `Pendenza: ${Number(slp) >= 0 ? "+" : ""}${slp} °C/h`;
  }
  if (lwtEl) {
    lwtEl.textContent = st.calculated_target_lwt_c != null
      ? `Target LWT Auto: ${Number(st.calculated_target_lwt_c).toFixed(1)} °C`
      : "Target LWT Auto: -- °C";
  }
  if (winEl) {
    if (enabled && cfgMode === "comfort_home") {
      winEl.textContent = "Regime: H24 Continuo";
    } else if (enabled && cfgMode === "summer_dhw") {
      winEl.textContent = "Regime: Solo ACS Estate";
    } else {
      const wp = st.weather_plan || (cmdState.lastWeatherForecast && cmdState.lastWeatherForecast.plan) || null;
      const wStart = st.active_window_start_local || (wp && wp.effective_window_start) || cfg.cop_window_start || "11:00";
      const wEnd = st.active_window_end_local || (wp && wp.effective_window_end) || cfg.cop_window_end || "16:00";
      winEl.textContent = `Finestra: ${wStart}–${wEnd}`;
    }
  }
  if (cronEl) {
    cronEl.textContent = st.current_cron_interval_min != null
      ? `Polling: ${st.current_cron_interval_min} min`
      : "Polling: -- min";
  }

  const synBanner = document.getElementById("autopilotSynopticBanner");
  const synText = document.getElementById("autopilotSynopticText");
  if (synBanner && synText) {
    synBanner.classList.toggle("active", enabled);
    synBanner.classList.toggle("inactive", !enabled);
    if (!enabled) {
      synText.textContent = "🤖 AUTOPILOTA: DISATTIVATO (Tocca per attivare)";
    } else if (cfgMode === "comfort_home") {
      const cT = cfg.comfort_target_temp_c != null ? Number(cfg.comfort_target_temp_c).toFixed(1) : "21.0";
      const cD = cfg.comfort_dhw_temp_c != null ? Math.round(Number(cfg.comfort_dhw_temp_c)) : 45;
      const dTag = cfg.comfort_dhw_enabled ? `ACS ${cD}°C` : "ACS OFF";
      const phRaw = String(st.comfort_phase || stateCode);
      const phMap = { PREHEAT_NORMAL: "Rampa Piena", APPROACH: "Avvicin.", MAINTAIN: "Regime", OVERHEAT_PAUSE: "Pausa Solare" };
      const phTag = phMap[phRaw] || phRaw;
      synText.textContent = `🔥 COMFORT CASA H24 ATTIVO (Target ${cT}°C · ${dTag} · ${phTag})`;
    } else if (cfgMode === "summer_dhw") {
      const sD = cfg.summer_dhw_temp_c != null ? Math.round(Number(cfg.summer_dhw_temp_c)) : 45;
      synText.textContent = `☀️ ESTATE SOLO ACQUA CALDA ATTIVO (ACS ${sD}°C · Risc. OFF)`;
    } else {
      synText.textContent = `🛡️ AUTOPILOTA FULL-AUTO: ATTIVO (${stateCode} • Avvio ≤ ${tMin} °C)`;
    }
  }

  // Hydrate tuning drawer unless user is currently focused inside it
  const activeEl = document.activeElement;
  const isEditingAp = activeEl && activeEl.id && activeEl.id.startsWith("ap");
  if (!isEditingAp) {
    const mapVals = {
      apTMin: cfg.t_min_c,
      apTMax: cfg.t_max_c,
      apTEmergency: cfg.t_emergency_c,
      apDeltaLwt: cfg.target_lwt_delta_k,
      apMinLwt: cfg.min_target_lwt_c,
      apMaxLwt: cfg.max_target_lwt_c,
      apMaxCycle: cfg.max_cycle_minutes,
      apDrainMin: cfg.puffer_drain_minutes,
      apWinStart: cfg.cop_window_start,
      apWinEnd: cfg.cop_window_end,
      apSoftStartStep: cfg.soft_start_step_minutes,
      apSoftStartMinLwt: cfg.soft_start_min_lwt_c,
      apDefrostThresh: cfg.defrost_trim_threshold_count,
      apDefrostOatMax: cfg.defrost_guard_oat_max_c,
      apDefrostMinSafeLwt: cfg.defrost_min_safe_lwt_c,
      apDefrostMinDeltaK: cfg.defrost_min_delta_k,
      apInverterMinMod: cfg.inverter_min_mod_pct,
      apAntiSeizeDays: cfg.anti_seize_days,
      apCronIdle: cfg.cron_idle_minutes,
      apCronArmed: cfg.cron_armed_minutes,
      apCronActive: cfg.cron_active_minutes,
      apCronComfortStartup: cfg.cron_comfort_startup_minutes,
      apComfortStartupHours: cfg.comfort_startup_hours,
      apCronComfortSteady: cfg.cron_comfort_steady_minutes,
      apCronSummer: cfg.cron_summer_minutes,
      apComfortNormalMaxLwt: cfg.comfort_normal_max_lwt_c != null ? cfg.comfort_normal_max_lwt_c : cfg.comfort_boost_lwt_c,
      apComfortBaseShift: cfg.comfort_base_shift_k,
      apComfortTrimCooldown: cfg.comfort_trim_cooldown_minutes,
      apComfortBticinoForce: cfg.comfort_bticino_force_on_temp_c,
      apSolarPauseDeltaC: cfg.comfort_solar_pause_delta_c != null ? cfg.comfort_solar_pause_delta_c : 0.5,
      apSolarGfStopDeltaK: cfg.comfort_solar_gf_stop_delta_k != null ? cfg.comfort_solar_gf_stop_delta_k : 8.5,
      apNightEcoDeltaC: cfg.comfort_night_eco_delta_c != null ? cfg.comfort_night_eco_delta_c : 0.8,
      apLegionellaNightHour: (() => {
        const allowed = [23, 0, 1, 2, 3];
        const v = cfg.legionella_night_hour != null ? Number(cfg.legionella_night_hour) : 3;
        return String(allowed.includes(v) ? v : 3);
      })(),
      apLegionellaIntervalDays: cfg.legionella_interval_days != null ? cfg.legionella_interval_days : 7,
      apLegionellaIdleDays: cfg.legionella_idle_days_trigger != null ? cfg.legionella_idle_days_trigger : 5,
      apDefrostCleanFinishMaxWait: cfg.defrost_clean_finish_max_wait_min,
      apWeatherSearchStart: cfg.weather_search_start,
      apWeatherSearchEnd: cfg.weather_search_end,
      apWeatherWindowHours: cfg.weather_window_hours,
      apMinCycleMin: cfg.min_cycle_minutes,
      apMaxWinExtMin: cfg.max_window_extension_minutes,
      apPrearmMaxAbove: cfg.prearm_max_above_tmin_c,
      apPrearmEmergMargin: cfg.prearm_emergency_margin_c,
      apWeatherArbDelta: cfg.weather_arbitrage_cop_delta,
      apWeatherMinGain: cfg.weather_min_cop_gain,
      apWeatherRefreshH: cfg.weather_refresh_hours,
      apMinEndTemp: cfg.min_cycle_end_temp_c,
      apWinLockMin: cfg.window_lock_before_start_minutes,
    };
    for (const [elId, val] of Object.entries(mapVals)) {
      const el = document.getElementById(elId);
      if (el && val != null) el.value = val;
    }
    const chk = document.getElementById("apDynamicCron");
    if (chk && cfg.dynamic_cron_enabled != null) chk.checked = Boolean(cfg.dynamic_cron_enabled);
    const chkSs = document.getElementById("apSoftStartEnabled");
    if (chkSs && cfg.soft_start_enabled != null) chkSs.checked = Boolean(cfg.soft_start_enabled);
    const chkDg = document.getElementById("apDefrostGuardEnabled");
    if (chkDg && cfg.defrost_guard_enabled != null) chkDg.checked = Boolean(cfg.defrost_guard_enabled);
    const chkSoft = document.getElementById("apSoftCurveTuning");
    if (chkSoft && cfg.soft_curve_tuning_enabled != null) chkSoft.checked = Boolean(cfg.soft_curve_tuning_enabled);
    const chkAm = document.getElementById("apAdaptiveModelEnabled");
    if (chkAm && cfg.adaptive_model_enabled != null) chkAm.checked = Boolean(cfg.adaptive_model_enabled);
    const chkAmApply = document.getElementById("apAdaptiveModelApply");
    if (chkAmApply && cfg.adaptive_model_apply_targets != null) chkAmApply.checked = Boolean(cfg.adaptive_model_apply_targets);
    const chkWp = document.getElementById("apWeatherPlannerEnabled");
    if (chkWp && cfg.weather_planner_enabled != null) chkWp.checked = Boolean(cfg.weather_planner_enabled);
    const chkWdw = document.getElementById("apWeatherDynamicWindow");
    if (chkWdw && cfg.weather_dynamic_window_enabled != null) chkWdw.checked = Boolean(cfg.weather_dynamic_window_enabled);
    const chkAsc = document.getElementById("apAntiShortCycleEnabled");
    if (chkAsc && cfg.anti_short_cycle_enabled != null) chkAsc.checked = Boolean(cfg.anti_short_cycle_enabled);
    const chkPpa = document.getElementById("apPredictivePrearmEnabled");
    if (chkPpa && cfg.predictive_prearm_enabled != null) chkPpa.checked = Boolean(cfg.predictive_prearm_enabled);
    const chkWdf = document.getElementById("apWeatherDeferEnabled");
    if (chkWdf && cfg.weather_defer_enabled != null) chkWdf.checked = Boolean(cfg.weather_defer_enabled);
    const chkCf = document.getElementById("apDefrostCleanFinishEnabled");
    if (chkCf && cfg.defrost_clean_finish_enabled != null) chkCf.checked = Boolean(cfg.defrost_clean_finish_enabled);
    const chkSolarPause = document.getElementById("apSolarPauseEnabled");
    if (chkSolarPause) chkSolarPause.checked = cfg.comfort_solar_pause_enabled !== false;
    const chkNightEco = document.getElementById("apNightEcoEnabled");
    if (chkNightEco) chkNightEco.checked = cfg.comfort_night_eco_enabled !== false;
    const chkDayPre = document.getElementById("apDayPreheatEnabled");
    if (chkDayPre) chkDayPre.checked = cfg.comfort_day_preheat_enabled !== false;
    const chkDhwPre = document.getElementById("apDhwPreEveningEnabled");
    if (chkDhwPre) chkDhwPre.checked = cfg.comfort_dhw_pre_evening_enabled !== false;
    const chkLeg = document.getElementById("apLegionellaEnabled");
    if (chkLeg) chkLeg.checked = cfg.legionella_enabled !== false;
    updateCronQuotaPreview();
  }

  const legHint = document.getElementById("apLegionellaStatusHint");
  if (legHint) {
    const legSt = String(st.legionella_status || "idle");
    const allowedH = [23, 0, 1, 2, 3];
    const rawNh = cfg.legionella_night_hour != null ? Number(cfg.legionella_night_hour) : 3;
    const nightH = String(allowedH.includes(rawNh) ? rawNh : 3).padStart(2, "0");
    const fmtSchedDate = (dStr) => {
      const p = String(dStr || "").split("-");
      return p.length === 3 ? `${p[2]}/${p[1]}` : "";
    };
    const schedTag = fmtSchedDate(st.legionella_scheduled_night_date || st.legionella_postponed_until_night_date);
    const schedAt = schedTag ? `${schedTag} alle ${nightH}:00` : `stanotte alle ${nightH}:00`;
    const lastOk = st.dhw_last_legionella_ok_utc
      ? new Date(st.dhw_last_legionella_ok_utc).toLocaleString("it-IT", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" })
      : "mai rilevato ≥59°C";
    const mapLbl = {
      idle: "Pronta (notturna Silent + L1)",
      scheduled_night: `🌙 Programmata ${schedAt}${st.legionella_trigger_reason === "winter_second_night" ? " (2ª notte post-riscaldo)" : ""}`,
      waiting_preheat: `🌙 Programmata ${schedAt} (Silent + L1)`,
      running: "🦠 In corso (target 60 °C · max 05:40)",
      postponed_tonight: `🌙 Prenotata per ${schedAt}`,
      completed: "✅ Completata",
      stalled_timeout: `⚠️ Interrotta (${st.legionella_last_error || "timeout"})`,
    };
    legHint.textContent = `🦠 Stato: ${mapLbl[legSt] || legSt} · Ultima OK: ${lastOk}`;
  }

  renderWeatherBrainUI(cfg, st, cmdState.lastWeatherForecast);
  renderSelfTuningAuditUI(st, cmdState.lastThermalModel, cmdState.lastWeatherForecast);
  renderSynopticWeatherDrawer(cfg, st, cmdState.lastWeatherForecast);

  // Render live converging physical model summary
  const tmEl = document.getElementById("apThermalModelSummary");
  if (tmEl) {
    const tm = st.thermal_model || cmdState.lastThermalModel;
    if (tm && tm.k_rad_kw_per_k != null) {
      const conf = tm.confidence_pct != null ? `${tm.confidence_pct}%` : "--";
      const cyc = tm.cycles_observed != null ? tm.cycles_observed : "--";
      const krad = Number(tm.k_rad_kw_per_k).toFixed(3);
      const flr = tm.inverter_min_mod_pct != null ? `${Number(tm.inverter_min_mod_pct).toFixed(0)}%` : "38%";
      const dDef = tm.defrost_lwt_drop_p90_k != null ? `-${Number(tm.defrost_lwt_drop_p90_k).toFixed(1)}K` : "--";
      const ua = tm.ua_building_c_24h_per_k != null ? Number(tm.ua_building_c_24h_per_k).toFixed(3) : "--";
      const recT = tm.recommended_target_lwt_c != null ? `${Number(tm.recommended_target_lwt_c).toFixed(1)} °C` : "--";
      const autH = tm.pred_autonomy_hours != null ? `~${Math.round(Number(tm.pred_autonomy_hours))}h` : "--";
      const modeLbl = cfg.adaptive_model_apply_targets ? "ATTIVO (guida target)" : "OSSERVAZIONE (stima live)";
      tmEl.textContent = `🧠 Modello [${modeLbl} · ${cyc} cicli · conf. ${conf}]: k_rad=${krad} kW/K · Floor=${flr} · ΔBPHE Defrost=${dDef} · UA=${ua} · Target stimato=${recT} (autonomia ${autH})`;
      tmEl.style.color = cfg.adaptive_model_apply_targets ? "#6ee7b7" : "#bae6fd";
    } else {
      tmEl.textContent = "🧠 Modello Fisico: k_rad≈0.344 kW/K · Floor≈38% · ΔBPHE≈-9.8K · in convergenza sui prossimi cicli.";
    }
  }

  // Refresh Synoptic, Home Tab & Sonde (skip hidden heavy tabs and mark them dirty)
  if (typeof state !== "undefined" && state.latestSample) {
    const synTab = document.getElementById("tab-synoptic");
    const sondeTab = document.getElementById("tab-sonde");
    if (synTab && synTab.classList.contains("active")) {
      if (typeof renderSynoptic === "function") renderSynoptic(state.latestSample);
      if (typeof updateSynopticQuickCards === "function") updateSynopticQuickCards(state.latestSample);
      if (state.dirtyTabs) state.dirtyTabs.synoptic = false;
    } else if (state.dirtyTabs) {
      state.dirtyTabs.synoptic = true;
    }
    if (sondeTab && sondeTab.classList.contains("active")) {
      if (typeof renderDetailedSondeList === "function") renderDetailedSondeList(state.latestSample);
      if (state.dirtyTabs) state.dirtyTabs.sonde = false;
    } else if (state.dirtyTabs) {
      state.dirtyTabs.sonde = true;
    }
  }
  if (typeof renderHomeTab === "function") {
    renderHomeTab();
  }
  renderApiQuotaMonitor();
}

function escapeHtmlSafe(str) {
  return String(str == null ? "" : str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function renderWeatherBrainUI(cfg, st, wf) {
  const badgeEl = document.getElementById("apWeatherSummaryBadge");
  const verdictEl = document.getElementById("apWeatherVerdict");
  const traceEl = document.getElementById("apWeatherTraceList");
  const compareEl = document.getElementById("apWeatherCompareGrid");
  const stripEl = document.getElementById("apWeatherHourlyStrip");
  const assumpEl = document.getElementById("apWeatherAssumptionsBox");
  if (!verdictEl || !traceEl || !compareEl || !stripEl || !assumpEl) return;

  const wp = (st && st.weather_plan) || (wf && wf.plan) || null;
  const effStart = (st && st.active_window_start_local) || (wp && wp.effective_window_start) || (cfg && cfg.cop_window_start) || "11:00";
  const effEnd = (st && st.active_window_end_local) || (wp && wp.effective_window_end) || (cfg && cfg.cop_window_end) || "16:00";

  if (badgeEl) {
    if (wp && wp.available && wp.today_window) {
      badgeEl.textContent = `${effStart}–${effEnd} · COP ${Number(wp.today_window.avg_cop_net).toFixed(2)}`;
      badgeEl.style.color = wp.today_window.is_dynamic_shifted ? "#6ee7b7" : "#38bdf8";
    } else {
      badgeEl.textContent = `${effStart}–${effEnd} (Statica)`;
      badgeEl.style.color = "#fbbf24";
    }
  }

  if (!wp) {
    verdictEl.textContent = `Finestra statica ${effStart}–${effEnd}. In attesa della prossima valutazione cloud.`;
    traceEl.innerHTML = "<li>Inserisci i GitHub Secrets WEATHER_LAT e WEATHER_LON (e WEATHER_ELEVATION_M) per attivare le previsioni Open-Meteo alpine.</li>";
    compareEl.innerHTML = "";
    stripEl.innerHTML = '<span class="cmd-muted-note">Nessun dato orario meteo disponibile.</span>';
    assumpEl.textContent = "Assunzioni attive: fallback finestra statica, fattore sicurezza UA × 1.15.";
    return;
  }

  verdictEl.textContent = wp.decision_summary || `Finestra attiva ${effStart}–${effEnd}`;
  const traceItems = Array.isArray(wp.decision_trace) ? wp.decision_trace : [];
  traceEl.innerHTML = traceItems.length
    ? traceItems.map(line => `<li>${escapeHtmlSafe(line)}</li>`).join("")
    : `<li>${escapeHtmlSafe(wp.fallback_reason || "Nessun dettaglio aggiuntivo.")}</li>`;

  const cards = [];
  const buildWinCard = (label, win) => {
    if (!win) {
      return `
        <div class="ap-wx-card">
          <div class="ap-wx-card-head"><span>${label}</span><span class="ap-wx-badge">N/D</span></div>
          <div class="ap-wx-card-main">--</div>
          <div class="ap-wx-card-sub">Dati meteo orari non ancora disponibili</div>
        </div>`;
    }
    const riskCls = `risk-${String(win.frost_risk || "basso").toLowerCase()}`;
    const shiftNote = win.is_dynamic_shifted
      ? `Spostata (+${Number(win.cop_gain_vs_static || 0).toFixed(2)} COP vs statica)`
      : `Allineata a statica (${win.static_start_hhmm}–${win.static_end_hhmm})`;
    return `
      <div class="ap-wx-card ${win.is_dynamic_shifted ? "is-shifted" : ""}">
        <div class="ap-wx-card-head">
          <span>${label}</span>
          <span class="ap-wx-badge ${riskCls}">Brina ${escapeHtmlSafe(win.frost_risk || "--")}</span>
        </div>
        <div class="ap-wx-card-main">${escapeHtmlSafe(win.start_hhmm)}–${escapeHtmlSafe(win.end_hhmm)} · COP ${Number(win.avg_cop_net).toFixed(2)}</div>
        <div class="ap-wx-card-sub">
          OAT ${Number(win.avg_temp_c) >= 0 ? "+" : ""}${Number(win.avg_temp_c).toFixed(1)} °C · RH ${win.avg_rh_pct}% · ${shiftNote}
        </div>
      </div>`;
  };
  cards.push(buildWinCard("📅 Oggi", wp.today_window));
  cards.push(buildWinCard("📆 Domani", wp.tomorrow_window));
  compareEl.innerHTML = cards.join("");

  const hourly = (wf && Array.isArray(wf.hourly_preview)) ? wf.hourly_preview : [];
  if (hourly.length) {
    stripEl.innerHTML = hourly.map(h => {
      const tMode = String(h.tin_mode || "cool");
      const isHeat = (tMode === "heat" || tMode === "heat_est");
      const tinTxt = h.tin_proj_c != null
        ? (isHeat ? `🔥 ${Number(h.tin_proj_c).toFixed(1)}°↑` : `🏠 ${Number(h.tin_proj_c).toFixed(1)}°`)
        : "";
      const tinCls = isHeat ? " is-heat" : (tMode === "now" ? " is-now" : "");
      const modeTip = tMode === "heat"
        ? "ciclo riscaldamento attivo"
        : (tMode === "heat_est" ? "ciclo riscaldamento stimato" : (tMode === "now" ? "T casa live" : "standby"));
      const rainTxt = h.precip_mm > 0.1 ? `💧${Number(h.precip_mm).toFixed(1)}` : "";
      return `
        <div class="ap-hour-pill ${h.in_window ? "in-window" : ""}" title="${escapeHtmlSafe(h.day_tag)} ${escapeHtmlSafe(h.hh)} · Brina ${escapeHtmlSafe(h.frost_risk)} · T casa: ${modeTip}">
          <span class="ap-hour-time">${escapeHtmlSafe(h.day_tag)} ${escapeHtmlSafe(h.hh)}</span>
          <span>${escapeHtmlSafe(h.icon || "🌤️")} ${Number(h.temp_c) >= 0 ? "+" : ""}${Number(h.temp_c).toFixed(1)}°</span>
          <span>RH ${h.rh_pct}% ${rainTxt}</span>
          <span class="ap-hour-cop">COP ${Number(h.cop_net).toFixed(2)}</span>
          ${tinTxt ? `<span class="ap-hour-tin${tinCls}">${tinTxt}</span>` : ""}
        </div>`;
    }).join("");
  } else {
    stripEl.innerHTML = `<span class="cmd-muted-note">${escapeHtmlSafe(wp.fallback_reason || "Anteprima oraria non disponibile (modalità fallback).")}</span>`;
  }

  const a = wp.assumptions || {};
  const biasStr = a.oat_bias_c != null ? `${Number(a.oat_bias_c) >= 0 ? "+" : ""}${Number(a.oat_bias_c).toFixed(2)} °C` : "0.00 °C";
  const maeStr = a.oat_mae_c != null ? `${Number(a.oat_mae_c).toFixed(2)} °C (${a.oat_samples_matched || 0}h)` : "in raccolta";
  const tinMaeStr = a.tin_projection_mae_c != null ? `${Number(a.tin_projection_mae_c).toFixed(2)} °C` : "in raccolta";
  const fetchedTxt = wf && wf.fetched_utc ? formatReceiptTime(wf.fetched_utc) : (wp.evaluated_local || "--");
  assumpEl.innerHTML =
    `<strong>Assunzioni &amp; Self-Tuning (${escapeHtmlSafe((wf && wf.model) || "Open-Meteo")})</strong><br>` +
    `• Bias OAT appreso: <strong>${biasStr}</strong> · MAE OAT: <strong>${maeStr}</strong> · MAE proiezione T_casa: <strong>${tinMaeStr}</strong><br>` +
    `• Dispersione usata: UA=${a.ua_raw_c_24h_k ?? "--"} × ${a.ua_safety_factor ?? 1.15} = <strong>${a.ua_effective_c_24h_k ?? "--"} (°C/24h)/K</strong> · ΔEvap: −${a.t_evap_offset_k ?? 6.5} K · Scala brina: ${a.frost_penalty_scale ?? 1.0}×<br>` +
    `• Pavimento notte sicuro: <strong>${a.safe_floor_c ?? "--"} °C</strong> · Ciclo min: <strong>${a.min_cycle_minutes ?? "--"} min</strong> · Arbitraggio ΔCOP: ≥ ${a.arbitrage_cop_delta ?? "--"} · Agg. ${escapeHtmlSafe(fetchedTxt)}`;
}

function renderSelfTuningAuditUI(st, tm, wf) {
  const badgeEl = document.getElementById("apAuditSummaryBadge");
  const convGrid = document.getElementById("apConvergenceGrid");
  const histList = document.getElementById("apSelfTuningHistoryList");
  const oatBox = document.getElementById("apOatVerifyBox");
  if (!convGrid || !histList || !oatBox) return;

  const model = (tm && tm.diagnostics) ? tm : ((st && st.thermal_model) ? st.thermal_model : tm);
  if (badgeEl) {
    const conf = model && model.confidence_pct != null ? `${model.confidence_pct}%` : "--";
    const cyc = model && model.cycles_observed != null ? model.cycles_observed : "--";
    badgeEl.textContent = `Conf. ${conf} · ${cyc} cicli`;
  }

  const diag = (model && model.diagnostics) || null;
  const deltas = (model && model.last_deltas) || {};
  const specs = [
    { key: "k_rad_kw_per_k", label: "k_rad Pavimento", unit: "kW/K", digits: 3 },
    { key: "inverter_min_mod_pct", label: "Floor Inverter", unit: "%", digits: 1 },
    { key: "defrost_lwt_drop_p90_k", label: "ΔBPHE Defrost (p90)", unit: "K", digits: 1 },
    { key: "ua_building_c_24h_per_k", label: "Dispersione UA", unit: "(°C/24h)/K", digits: 3 },
    { key: "alpha_heat_c_h_per_k", label: "Resa Diretta α", unit: "(°C/h)/K", digits: 4 },
  ];

  if (diag) {
    convGrid.innerHTML = specs.map(sp => {
      const d = diag[sp.key] || {};
      const valStr = d.value != null ? Number(d.value).toFixed(sp.digits) : "--";
      const priorStr = d.prior != null ? Number(d.prior).toFixed(sp.digits) : "--";
      const obsStr = d.raw_observed != null ? Number(d.raw_observed).toFixed(sp.digits) : "--";
      const wPct = Math.max(0, Math.min(100, Number(d.data_weight_pct || 0)));
      const dl = Number(deltas[sp.key] || 0);
      const changed = Math.abs(dl) >= 0.0005;
      const dlText = changed ? `${dl >= 0 ? "+" : ""}${dl.toFixed(sp.digits)}` : "invariato";
      const dlCls = changed ? "is-changed" : "";
      const barCol = wPct >= 70 ? "#10b981" : (wPct >= 45 ? "#38bdf8" : "#f59e0b");
      return `
        <div class="ap-conv-card">
          <div class="ap-conv-head">
            <span>${sp.label}</span>
            <span class="ap-delta-chip ${dlCls}">${dlText}</span>
          </div>
          <div class="ap-conv-val">${valStr} <small>${sp.unit}</small></div>
          <div class="ap-conv-bar-bg"><div class="ap-conv-bar-fill" style="width:${Math.max(4, wPct)}%; background:${barCol};"></div></div>
          <div class="ap-conv-meta">
            <span>Prior ${priorStr} · Obs ${obsStr}</span>
            <span>Peso dati ${wPct}% (n=${d.n_obs ?? 0})</span>
          </div>
        </div>`;
    }).join("");
  } else {
    convGrid.innerHTML = '<span class="cmd-muted-note">Diagnostica convergenza disponibile dopo il prossimo update modello.</span>';
  }

  const hist = (model && Array.isArray(model.history)) ? model.history : [];
  if (hist.length) {
    histList.innerHTML = hist.slice(-6).reverse().map(ev => {
      const ts = ev.ts_utc ? formatReceiptTime(ev.ts_utc) : "--";
      const dtStr = ev.ts_utc ? String(ev.ts_utc).slice(5, 10).split("-").reverse().join("/") : "--/--";
      const chgTxt = Array.isArray(ev.changes) ? ev.changes.join(" · ") : "--";
      return `<li><strong>${dtStr} ${ts}</strong> (cicli=${ev.cycles_observed ?? "-"}, standby=${ev.standby_segments_observed ?? "-"}) — ${escapeHtmlSafe(chgTxt)}</li>`;
    }).join("");
  } else {
    histList.innerHTML = "<li>Nessuna revisione storica ancora registrata.</li>";
  }

  const wp = (st && st.weather_plan) || (wf && wf.plan) || null;
  const a = (wp && wp.assumptions) || (wf && wf.calibration) || {};
  const checks = (wf && Array.isArray(wf.recent_oat_checks)) ? wf.recent_oat_checks : [];
  const biasStr = a.oat_bias_c != null ? `${Number(a.oat_bias_c) >= 0 ? "+" : ""}${Number(a.oat_bias_c).toFixed(2)} °C` : "0.00 °C";
  const rawMae = a.oat_raw_mae_c != null ? `${Number(a.oat_raw_mae_c).toFixed(2)} °C` : "--";
  const corrMae = a.oat_mae_c != null ? `${Number(a.oat_mae_c).toFixed(2)} °C` : "--";
  const maxErr = a.oat_max_abs_err_c != null ? `${Number(a.oat_max_abs_err_c).toFixed(2)} °C` : "--";

  let tableHtml = '<span class="cmd-muted-note">In attesa dei primi confronti orari Open-Meteo vs Sonda OAT (si popola automaticamente dal primo fetch meteo).</span>';
  if (checks.length) {
    const rowsHtml = checks.slice(-8).reverse().map(c => {
      const tShort = String(c.time_local || "").slice(5, 16).replace("T", " ");
      const err = Number(c.err_corr_c || 0);
      const errCls = Math.abs(err) <= 1.2 ? "oat-err-ok" : (Math.abs(err) <= 2.5 ? "oat-err-warn" : "oat-err-high");
      return `
        <tr>
          <td>${escapeHtmlSafe(tShort)}</td>
          <td>${Number(c.forecast_raw_c).toFixed(1)}°</td>
          <td>${Number(c.forecast_corr_c).toFixed(1)}°</td>
          <td><strong>${Number(c.actual_oat_c).toFixed(1)}°</strong></td>
          <td><span class="oat-err-pill ${errCls}">${err >= 0 ? "+" : ""}${err.toFixed(1)}K</span></td>
        </tr>`;
    }).join("");
    tableHtml = `
      <div class="ap-oat-table-wrap">
        <table class="ap-oat-table">
          <thead><tr><th>Ora</th><th>Meteo</th><th>Corr.</th><th>Sonda</th><th>Scarto</th></tr></thead>
          <tbody>${rowsHtml}</tbody>
        </table>
      </div>`;
  }

  oatBox.innerHTML = `
    <div class="ap-oat-kpi-strip">
      <span>Bias: <strong>${biasStr}</strong></span>
      <span>MAE: <strong>${rawMae} → ${corrMae}</strong></span>
      <span>Max: <strong>${maxErr}</strong> (${a.oat_samples_matched || 0}h)</span>
    </div>
    ${tableHtml}
  `;
}

function renderSynopticWeatherDrawer(cfg, st, wf) {
  const drawerEl = document.getElementById("synopticWeatherDrawer");
  const sumEl = document.getElementById("synopticWeatherSummaryText");
  const verdictEl = document.getElementById("synWxVerdict");
  const pairEl = document.getElementById("synWxPair");
  const stripEl = document.getElementById("synWxMiniStrip");
  if (!sumEl || !verdictEl || !pairEl || !stripEl) return;

  const isAutoEnabled = Boolean(cfg && cfg.enabled);
  const cfgMode = String((cfg && cfg.mode) || (st && st.active_mode_profile) || "away_antifrost");
  if (drawerEl) {
    drawerEl.style.display = (isAutoEnabled && cfgMode !== "summer_dhw") ? "" : "none";
  }
  if (!isAutoEnabled || cfgMode === "summer_dhw") return;

  const hourly = (wf && Array.isArray(wf.hourly_preview)) ? wf.hourly_preview.slice(0, 14) : [];

  if (cfgMode === "comfort_home") {
    const cT = (cfg && cfg.comfort_target_temp_c != null) ? Number(cfg.comfort_target_temp_c).toFixed(1) : "21.0";
    const cPhase = String((st && st.comfort_phase) || "ACTIVE");
    const lwtTxt = (st && st.calculated_target_lwt_c != null) ? `${Number(st.calculated_target_lwt_c).toFixed(1)}°C` : "--";
    const cronTxt = (st && st.current_cron_interval_min != null) ? `${st.current_cron_interval_min}m` : "--";
    let oatRangeStr = "";
    let wxChipSub = "Previsioni orarie non disponibili";
    if (hourly.length) {
      const oats = hourly.map(h => Number(h.temp_c)).filter(v => !isNaN(v));
      const frostHrs = hourly.filter(h => Number(h.temp_c) <= 2.5).length;
      if (oats.length) {
        const minOat = Math.min(...oats);
        const maxOat = Math.max(...oats);
        oatRangeStr = ` · OAT ${minOat >= 0 ? "+" : ""}${minOat.toFixed(1)}..${maxOat >= 0 ? "+" : ""}${maxOat.toFixed(1)}°C`;
        wxChipSub = `OAT ${minOat >= 0 ? "+" : ""}${minOat.toFixed(1)}..${maxOat >= 0 ? "+" : ""}${maxOat.toFixed(1)}°C · Ore ≤2.5°C: ${frostHrs}/${hourly.length}h`;
      }
    }
    sumEl.textContent = `🔥 Comfort H24 → ${cT}°C (${cPhase})${oatRangeStr}`;
    verdictEl.textContent = (st && st.last_action_reason) || `Riscaldamento continuo H24 verso ${cT} °C.`;
    pairEl.innerHTML = [
      `<div class="syn-wx-chip"><strong>Regime Attivo</strong><span>Fase ${escapeHtmlSafe(cPhase)} · Target LWT ${escapeHtmlSafe(lwtTxt)} · Polling ${escapeHtmlSafe(cronTxt)}</span></div>`,
      `<div class="syn-wx-chip"><strong>Meteo Prossime ${hourly.length || 14}h</strong><span>${escapeHtmlSafe(wxChipSub)}</span></div>`,
    ].join("");
    if (hourly.length) {
      stripEl.innerHTML = hourly.map(h => `
        <div class="ap-hour-pill">
          <span class="ap-hour-time">${escapeHtmlSafe(h.day_tag)} ${escapeHtmlSafe(h.hh)}</span>
          <span>${escapeHtmlSafe(h.icon || "🌤️")} ${Number(h.temp_c) >= 0 ? "+" : ""}${Number(h.temp_c).toFixed(1)}°</span>
          <span>RH ${h.rh_pct}%</span>
          <span class="ap-hour-cop">COP ${Number(h.cop_net).toFixed(2)}</span>
        </div>`).join("");
    } else {
      stripEl.innerHTML = "";
    }
    return;
  }

  const wp = (st && st.weather_plan) || (wf && wf.plan) || null;
  const effStart = (st && st.active_window_start_local) || (wp && wp.effective_window_start) || (cfg && cfg.cop_window_start) || "11:00";
  const effEnd = (st && st.active_window_end_local) || (wp && wp.effective_window_end) || (cfg && cfg.cop_window_end) || "16:00";
  const lockIcon = (wp && wp.window_locked) ? " 🔒" : "";
  const tw = wp && wp.today_window;
  const tmw = wp && wp.tomorrow_window;
  const isNextTmw = Boolean(wp && wp.next_target_day === "tomorrow" && tmw);
  const copStr = tw && tw.avg_cop_net != null ? ` · COP ${Number(tw.avg_cop_net).toFixed(2)}` : "";
  const proj = wp && wp.projection_to_tomorrow;
  const minTinStr = proj && proj.min_tin_c != null ? ` · Min attesa ${Number(proj.min_tin_c).toFixed(1)}°C` : "";

  if (isNextTmw) {
    const tmwCopStr = tmw.avg_cop_net != null ? ` · COP ${Number(tmw.avg_cop_net).toFixed(2)}` : "";
    sumEl.textContent = `📆 Prossima Finestra (Domani): ${tmw.start_hhmm}–${tmw.end_hhmm}${tmwCopStr}${minTinStr}`;
  } else {
    sumEl.textContent = `☀️ Finestra Target: ${effStart}–${effEnd}${lockIcon}${copStr}${minTinStr}`;
  }
  verdictEl.textContent = (wp && wp.decision_summary) || `Finestra statica ${effStart}–${effEnd}`;

  const chips = [];
  if (tw) {
    chips.push(`<div class="syn-wx-chip"><strong>Oggi ${escapeHtmlSafe(effStart)}–${escapeHtmlSafe(effEnd)}${lockIcon}</strong><span>COP ${Number(tw.avg_cop_net).toFixed(2)} · OAT ${Number(tw.avg_temp_c) >= 0 ? "+" : ""}${Number(tw.avg_temp_c).toFixed(1)}°C · RH ${tw.avg_rh_pct}% · Brina ${escapeHtmlSafe(tw.frost_risk)}</span></div>`);
  }
  if (tmw) {
    chips.push(`<div class="syn-wx-chip"><strong>Domani ${escapeHtmlSafe(tmw.start_hhmm)}–${escapeHtmlSafe(tmw.end_hhmm)}</strong><span>COP ${Number(tmw.avg_cop_net).toFixed(2)} · OAT ${Number(tmw.avg_temp_c) >= 0 ? "+" : ""}${Number(tmw.avg_temp_c).toFixed(1)}°C · RH ${tmw.avg_rh_pct}% · Brina ${escapeHtmlSafe(tmw.frost_risk)}</span></div>`);
  }
  pairEl.innerHTML = chips.join("") || '<span class="cmd-muted-note">Previsioni orarie in caricamento...</span>';

  const awayHourly = (wf && Array.isArray(wf.hourly_preview)) ? wf.hourly_preview.slice(0, 14) : [];
  if (awayHourly.length) {
    stripEl.innerHTML = awayHourly.map(h => {
      const tMode = String(h.tin_mode || "cool");
      const isHeat = (tMode === "heat" || tMode === "heat_est");
      const tinTxt = h.tin_proj_c != null
        ? (isHeat ? `🔥 ${Number(h.tin_proj_c).toFixed(1)}°↑` : `🏠 ${Number(h.tin_proj_c).toFixed(1)}°`)
        : "";
      const tinCls = isHeat ? " is-heat" : (tMode === "now" ? " is-now" : "");
      return `
        <div class="ap-hour-pill ${h.in_window ? "in-window" : ""}">
          <span class="ap-hour-time">${escapeHtmlSafe(h.day_tag)} ${escapeHtmlSafe(h.hh)}</span>
          <span>${escapeHtmlSafe(h.icon || "🌤️")} ${Number(h.temp_c) >= 0 ? "+" : ""}${Number(h.temp_c).toFixed(1)}°</span>
          <span>RH ${h.rh_pct}%</span>
          <span class="ap-hour-cop">COP ${Number(h.cop_net).toFixed(2)}</span>
          ${tinTxt ? `<span class="ap-hour-tin${tinCls}">${tinTxt}</span>` : ""}
        </div>`;
    }).join("");
  } else {
    stripEl.innerHTML = "";
  }
}

function computeApiQuotaSummary() {
  const nowMs = Date.now();
  const cutoff24 = nowMs - 24 * 3600 * 1000;
  const cutoff1h = nowMs - 3600 * 1000;
  const cutoff10m = nowMs - 10 * 60 * 1000;

  const samples = (typeof state !== "undefined" && Array.isArray(state.samples)) ? state.samples : [];
  let sampleCount24 = 0;
  let sampleCount1h = 0;
  let sampleCount10m = 0;
  const sampleTs24 = [];
  for (const s of samples) {
    if (!s || !s.timestamp_utc) continue;
    const t = new Date(s.timestamp_utc).getTime();
    if (isNaN(t)) continue;
    if (t >= cutoff24) {
      sampleCount24++;
      sampleTs24.push(t);
    }
    if (t >= cutoff1h) sampleCount1h++;
    if (t >= cutoff10m) sampleCount10m++;
  }

  const st = cmdState.lastAutopilotState || {};
  const usage = (st && typeof st.api_usage === "object" && st.api_usage) ? st.api_usage : {};
  const events = Array.isArray(usage.recent_events) ? usage.recent_events : [];

  let evVReads24 = 0, evVWrites24 = 0, evBReads24 = 0, evBWrites24 = 0, evCronPatches24 = 0, evGhRuns24 = 0;
  let evB1h = 0, evV10m = 0;
  const trackedPollTs = [];

  for (const ev of events) {
    if (!ev || !ev.ts) continue;
    const t = new Date(ev.ts).getTime();
    if (isNaN(t) || t < cutoff24) continue;
    const vr = Number(ev.vr || 0);
    const vw = Number(ev.vw || 0);
    const br = Number(ev.br || 0);
    const bw = Number(ev.bw || 0);
    const cp = Number(ev.cp || 0);
    const gh = Number(ev.gh || 0);

    evVReads24 += vr;
    evVWrites24 += vw;
    evBReads24 += br;
    evBWrites24 += bw;
    evCronPatches24 += cp;
    evGhRuns24 += gh;
    if (ev.lbl === "telemetry_poll") trackedPollTs.push(t);
    if (t >= cutoff1h) evB1h += (br + bw);
    if (t >= cutoff10m) evV10m += (vr + vw);
  }

  // Reconcile historical samples taken before backend event tracking was deployed
  let untracked24 = 0;
  let untracked1h = 0;
  let untracked10m = 0;
  for (const ts of sampleTs24) {
    const matched = trackedPollTs.some(pt => Math.abs(pt - ts) <= 120000);
    if (!matched) {
      untracked24++;
      if (ts >= cutoff1h) untracked1h++;
      if (ts >= cutoff10m) untracked10m++;
    }
  }

  const vReads24 = evVReads24 + untracked24 * 2;
  const vWrites24 = evVWrites24;
  const vTotal24 = vReads24 + vWrites24;
  const v10m = evV10m + untracked10m * 2;

  const bReads24 = evBReads24 + untracked24 * 2;
  const bWrites24 = evBWrites24;
  const bTotal1h = evB1h + untracked1h * 2;

  const cronTriggers24 = sampleCount24;
  const cronPatches24 = evCronPatches24;
  const ghRuns24 = Math.max(evGhRuns24 + untracked24, sampleCount24);

  let ghClient1h = 0;
  let ghClient24 = 0;
  try {
    const rawCalls = JSON.parse(localStorage.getItem(GH_CLIENT_CALLS_KEY) || "[]");
    for (const ts of rawCalls) {
      if (typeof ts === "number" && ts >= cutoff24) {
        ghClient24++;
        if (ts >= cutoff1h) ghClient1h++;
      }
    }
  } catch (e) {}

  const curCronMin = Number(st.current_cron_interval_min || (cmdState.lastAutopilotConfig && cmdState.lastAutopilotConfig.cron_idle_minutes) || 5);
  const projectedV24 = Math.round((1440 / Math.max(1, curCronMin)) * 2);

  return {
    vReads24, vWrites24, vTotal24, vLimit24: 1450, v10m, vLimit10m: 120,
    bReads24, bWrites24, bTotal1h, bLimit1h: 500,
    cronTriggers24, cronLimit24: 1440, cronPatches24, cronPatchLimit24: 100,
    ghClient1h, ghClient24, ghLimit1h: 5000, ghRuns24,
    curCronMin, projectedV24,
  };
}

function buildQuotaBarColor(pct) {
  if (pct >= 80) return "#ef4444";
  if (pct >= 50) return "#f59e0b";
  return "#10b981";
}

function renderApiQuotaMonitor() {
  const q = computeApiQuotaSummary();
  const vPct = Math.min(100, (q.vTotal24 / q.vLimit24) * 100);
  const bPct = Math.min(100, (q.bTotal1h / q.bLimit1h) * 100);
  const cPct = Math.min(100, (q.cronTriggers24 / q.cronLimit24) * 100);
  const gPct = Math.min(100, (q.ghClient1h / q.ghLimit1h) * 100);

  const cards = [
    {
      name: "Viessmann ViCare (24h)",
      val: `${q.vTotal24} / ${q.vLimit24}`,
      pct: vPct,
      left: `Letture: ${q.vReads24} · Scritture: ${q.vWrites24}`,
      right: `10m: ${q.v10m}/${q.vLimit10m} · Proj: ~${q.projectedV24}/24h`,
    },
    {
      name: "BTicino / Netatmo (1h)",
      val: `${q.bTotal1h} / ${q.bLimit1h}`,
      pct: bPct,
      left: `24h Letture: ${q.bReads24} · Scritture: ${q.bWrites24}`,
      right: `${bPct.toFixed(1)}% usato ora`,
    },
    {
      name: "cron-job.org (24h)",
      val: `${q.cronTriggers24} / ${q.cronLimit24}`,
      pct: cPct,
      left: `Trigger: ${q.cronTriggers24} · PATCH API: ${q.cronPatches24}/${q.cronPatchLimit24}`,
      right: `Freq: ${q.curCronMin} min`,
    },
    {
      name: "GitHub REST & Actions",
      val: `${q.ghClient1h} / ${q.ghLimit1h} (1h)`,
      pct: gPct,
      left: `Client 24h: ${q.ghClient24} · Runner 24h: ${q.ghRuns24}`,
      right: "Repo pubblico: min ∞",
    },
  ];

  const html = cards.map(c => `
    <div class="api-quota-item">
      <div class="api-quota-head">
        <span>${c.name}</span>
        <span class="api-quota-val" style="color:${buildQuotaBarColor(c.pct)}">${c.val} (${c.pct.toFixed(0)}%)</span>
      </div>
      <div class="api-quota-bar-bg">
        <div class="api-quota-bar-fill" style="width:${Math.max(2, c.pct).toFixed(1)}%; background:${buildQuotaBarColor(c.pct)};"></div>
      </div>
      <div class="api-quota-sub">
        <span>${c.left}</span>
        <span>${c.right}</span>
      </div>
    </div>
  `).join("");

  const compactBody = document.getElementById("apiQuotaCompactBody");
  const detailedBody = document.getElementById("apiQuotaDetailedBody");
  if (compactBody) compactBody.innerHTML = html;
  if (detailedBody) detailedBody.innerHTML = html;

  const st = cmdState.lastAutopilotState || {};
  const qGuard = Boolean(st.quota_guard_active);
  const guardTag = qGuard ? " · 🛡️Guard" : "";
  const badgeText = `Viessmann ${vPct.toFixed(0)}% · Cron ${q.curCronMin}m${guardTag}`;
  const b1 = document.getElementById("apiQuotaBadgeCompact");
  const b2 = document.getElementById("apiQuotaBadgeDetailed");
  if (b1) b1.textContent = badgeText;
  if (b2) b2.textContent = badgeText;

  const hdrPill = document.getElementById("btnHeaderApiQuota");
  const hdrText = document.getElementById("headerApiQuotaText");
  if (hdrPill && hdrText) {
    hdrText.textContent = `⚡ ${q.vTotal24}/${q.vLimit24} · ${q.curCronMin}m`;
    hdrPill.classList.remove("quota-ok", "quota-warn", "quota-crit");
    if (vPct >= 80) hdrPill.classList.add("quota-crit");
    else if (vPct >= 55 || qGuard) hdrPill.classList.add("quota-warn");
    else hdrPill.classList.add("quota-ok");
  }
}

window.renderApiQuotaMonitor = renderApiQuotaMonitor;

const homeTabState = {
  targetTempC: 21.0,
  dhwTempC: 45,
  dhwEnabled: false,
  summerDhwTempC: 45,
  nightSchedEnabled: false,
  nightSchedMode: "auto",
  nightSchedTempC: 17.0,
  nightSchedStart: "22:30",
  nightSchedEnd: "06:30",
  rampMode: "eco",
  arrivalTargetIso: null,
  modalRampMode: "eco",
  modalArrivalIso: null,
  comfortEdited: false,
  lastComfortEditAnchor: "thermostat",
  summerEdited: false,
  seasonMode: "winter",
  collapsedManualOverride: null,
  resultTimer: null,
  lastMamaTier: null,
  mamaQuoteIdx: 0,
  initialized: false,
};

function detectHomeSeasonMode(cfg, st, s, samples) {
  const enabled = Boolean(cfg && cfg.enabled);
  const mode = enabled ? String(cfg.mode || (st && st.active_mode_profile) || "away_antifrost") : "disabled";
  if (mode === "comfort_home") return "winter";
  if (mode === "summer_dhw") return "summer";

  const tIn = (s && s.indoor_temp_bticino_c != null) ? Number(s.indoor_temp_bticino_c) : null;
  let oatAvg24 = (s && s.external_temp_c != null) ? Number(s.external_temp_c) : null;
  if (Array.isArray(samples) && samples.length > 0) {
    const cutoff = Date.now() - 24 * 3600 * 1000;
    const recentOats = [];
    for (let i = samples.length - 1; i >= 0; i--) {
      const rec = samples[i];
      if (!rec || rec.external_temp_c == null || !rec.timestamp_utc) continue;
      const ts = new Date(rec.timestamp_utc).getTime();
      if (!isNaN(ts) && ts >= cutoff) recentOats.push(Number(rec.external_temp_c));
      if (!isNaN(ts) && ts < cutoff) break;
    }
    if (recentOats.length >= 3) {
      oatAvg24 = recentOats.reduce((a, b) => a + b, 0) / recentOats.length;
    }
  }
  const month = new Date().getMonth() + 1;
  if (tIn != null && oatAvg24 != null && tIn >= 18.0 && oatAvg24 >= 15.0) return "summer";
  if (month >= 6 && month <= 8 && (tIn == null || tIn >= 17.0) && (oatAvg24 == null || oatAvg24 >= 14.0)) return "summer";
  return "winter";
}

function _wmoIconClient(code, solarWm2 = 0) {
  const c = code != null ? Number(code) : 0;
  if (c === 0) return solarWm2 > 40 ? "☀️" : "🌙";
  if (c === 1 || c === 2) return solarWm2 > 20 ? "⛅" : "☁️";
  if (c === 3) return "☁️";
  if (c === 45 || c === 48) return "🌫️";
  if ((c >= 51 && c <= 67) || (c >= 80 && c <= 82)) return "🌧️";
  if ((c >= 71 && c <= 77) || c === 85 || c === 86) return "❄️";
  if (c >= 95) return "⛈️";
  return "🌤️";
}

function _mixingRatioClient(tempC, rhPct, pHpa = 900.0) {
  const rh = Math.max(5.0, Math.min(100.0, Number(rhPct)));
  const e = (rh / 100.0) * 6.112 * Math.exp((17.67 * tempC) / Math.max(30.0, tempC + 243.5));
  return (621.98 * e) / Math.max(100.0, pHpa - e);
}

function _frostDerateClient(oatH, rhH, precipH, snowH, frostScale) {
  const tEv = oatH - 6.5;
  let frostBase = 0.0;
  if (tEv < 0.0) {
    const dw = Math.max(0.0, _mixingRatioClient(oatH, rhH) - _mixingRatioClient(tEv, 100.0));
    let fEnv = 1.25;
    if (oatH > 2.5) fEnv = Math.max(0.50, 1.25 - 0.25 * (oatH - 2.5));
    else if (oatH < -2.0) fEnv = Math.max(0.75, 1.25 - 0.06 * (-2.0 - oatH));
    frostBase = 0.082 * dw * fEnv;
  }
  let precipLoss = 0.0;
  if (snowH > 0.0 || (precipH > 0.0 && oatH <= 1.2)) {
    precipLoss = Math.min(0.09, 0.05 * snowH + 0.025 * Math.min(3.0, precipH));
  } else if (precipH > 0.0 && oatH > 1.2 && oatH <= 3.5) {
    precipLoss = Math.min(0.035, 0.012 * precipH);
  }
  return Math.min(0.24, Math.max(0.0, Number(frostScale || 1.0)) * (frostBase + precipLoss));
}

function _getRomeNowParts() {
  const now = new Date();
  try {
    const parts = new Intl.DateTimeFormat("en-CA", {
      timeZone: "Europe/Rome",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      hour12: false,
    }).formatToParts(now);
    const map = {};
    for (const p of parts) map[p.type] = p.value;
    const h = map.hour === "24" ? "00" : map.hour;
    const romeMs = Date.UTC(Number(map.year), Number(map.month) - 1, Number(map.day), Number(h), now.getMinutes(), now.getSeconds());
    return { nowMs: now.getTime(), romeOffsetMs: romeMs - now.getTime(), todayStr: `${map.year}-${map.month}-${map.day}` };
  } catch (e) {
    const pad = (n) => String(n).padStart(2, "0");
    return {
      nowMs: now.getTime(),
      romeOffsetMs: -now.getTimezoneOffset() * 60000,
      todayStr: `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`,
    };
  }
}

function computeComfortWarmupEtaClient(tInC, targetTempC, oatC, boostLwtC, dhwTempC, dhwTargetC, startTempC, dhwEnabled = false, weatherForecast = null, rampMode = "eco") {
  const tNow = tInC != null && !isNaN(tInC) ? Number(tInC) : 8.0;
  const tTgt = Number(targetTempC || 21.0);
  const arrivalT = tTgt - 0.3;
  const fallbackOat = oatC != null && !isNaN(oatC) ? Number(oatC) : 2.0;
  const rampModeUsed = String(rampMode || "eco").toLowerCase() === "fast" ? "fast" : "eco";
  const heraRate = (typeof window !== "undefined" && window.BILL_TARIFF && window.BILL_TARIFF.costPerKwh)
    ? Number(window.BILL_TARIFF.costPerKwh)
    : 0.27973;

  const hourlyRaw = Array.isArray(weatherForecast?.hourly) ? weatherForecast.hourly : [];
  const cal = weatherForecast?.calibration || weatherForecast?.plan?.assumptions || {};
  const oatBias = Number(cal.oat_bias_c || 0);
  const frostScale = Math.max(0.85, Number(cal.frost_penalty_scale || 1.0));
  const { nowMs, romeOffsetMs, todayStr } = _getRomeNowParts();

  const tomorrowDateObj = new Date(Date.UTC(Number(todayStr.slice(0, 4)), Number(todayStr.slice(5, 7)) - 1, Number(todayStr.slice(8, 10))) + 86400000);
  const tomorrowStr = tomorrowDateObj.toISOString().slice(0, 10);
  const dayNamesIt = ["Dom", "Lun", "Mar", "Mer", "Gio", "Ven", "Sab"];

  const hourMap = new Map();
  const dailyBuckets = new Map();
  const tailSlots = [];

  for (const rec of hourlyRaw) {
    if (!rec || !rec.time_local) continue;
    const rawT = rec.temp_raw_c != null ? rec.temp_raw_c : rec.temp_c;
    if (rawT == null || isNaN(rawT)) continue;
    const tStr = String(rec.time_local);
    if (tStr.length < 13) continue;
    const dStr = tStr.slice(0, 10);
    const hhStr = tStr.slice(11, 13);
    const tempC = Number(rawT) + oatBias;
    const rhH = rec.rh_pct != null ? Number(rec.rh_pct) : 75.0;
    const windH = Number(rec.wind_kmh || 0);
    const precipH = Number(rec.precip_mm || 0);
    const snowH = Number(rec.snowfall_cm || 0);
    const slot = { tempC, rhH, windH, precipH, snowH };
    hourMap.set(`${dStr} ${hhStr}`, slot);
    tailSlots.push(slot);

    if (dStr >= todayStr) {
      if (!dailyBuckets.has(dStr)) dailyBuckets.set(dStr, []);
      dailyBuckets.get(dStr).push({
        hour: parseInt(hhStr, 10) || 0,
        tempC,
        wmoCode: Number(rec.wmo_code || 0),
        solarWm2: Number(rec.solar_wm2 || 0),
        derate: _frostDerateClient(tempC, rhH, precipH, snowH, frostScale),
      });
    }
  }

  const weatherUsed = hourMap.size >= 6;
  let tailFallback = { tempC: fallbackOat, rhH: 75.0, windH: 0.0, precipH: 0.0, snowH: 0.0 };
  if (tailSlots.length > 0) {
    const tail = tailSlots.slice(-24);
    const nT = tail.length;
    tailFallback = {
      tempC: tail.reduce((a, b) => a + b.tempC, 0) / nT,
      rhH: tail.reduce((a, b) => a + b.rhH, 0) / nT,
      windH: tail.reduce((a, b) => a + b.windH, 0) / nT,
      precipH: tail.reduce((a, b) => a + b.precipH, 0) / nT,
      snowH: tail.reduce((a, b) => a + b.snowH, 0) / nT,
    };
  }

  const dailyOutlook = [];
  for (const dStr of Array.from(dailyBuckets.keys()).sort().slice(0, 7)) {
    const items = dailyBuckets.get(dStr);
    let dLabel = dStr;
    if (dStr === todayStr) dLabel = "Oggi";
    else if (dStr === tomorrowStr) dLabel = "Domani";
    else {
      const dtUtc = new Date(Date.UTC(Number(dStr.slice(0, 4)), Number(dStr.slice(5, 7)) - 1, Number(dStr.slice(8, 10))));
      dLabel = `${dayNamesIt[dtUtc.getUTCDay()]} ${dtUtc.getUTCDate()}/${dtUtc.getUTCMonth() + 1}`;
    }
    let midItem = items[0];
    let bestDiff = 99;
    for (const it of items) {
      const diff = Math.abs(it.hour - 13);
      if (diff < bestDiff) { bestDiff = diff; midItem = it; }
    }
    dailyOutlook.push({
      date: dStr,
      dayLabel: dLabel,
      icon: _wmoIconClient(midItem.wmoCode, midItem.solarWm2),
      tMinC: Math.min(...items.map(x => x.tempC)),
      tMaxC: Math.max(...items.map(x => x.tempC)),
      frostHours: items.filter(x => x.derate >= 0.08).length,
    });
  }

  const forecastDaysCount = dailyOutlook.length;

  if (tNow >= arrivalT) {
    return {
      atTarget: true, hoursMin: 0, hoursMax: 0, progressPct: 100,
      rampModeUsed, estCostEur: 0,
      ecoHoursMin: 0, ecoHoursMax: 0, ecoCostEur: 0,
      fastHoursMin: 0, fastHoursMax: 0, fastCostEur: 0,
      extraFastEur: 0,
      weatherUsed, forecastDaysCount, oatMinC: fallbackOat, oatMaxC: fallbackOat, oatAvgC: fallbackOat,
      frostHours: 0, dailyOutlook,
    };
  }

  const hTot = 0.265;
  const kRad = 0.35;
  const pInit = Math.max(5.2, Math.min(10.5, 8.2 + 0.35 * fallbackOat));
  const dhwRemInit = (dhwEnabled && dhwTempC != null && Number(dhwTempC) < Number(dhwTargetC || 45) - 10) ? 9.0 : 0.0;
  const boostCap = Math.min(40.0, Math.max(32.0, Number(boostLwtC || 39.5)));

  const slotAt = (hOffset) => {
    if (!weatherUsed) return { tempC: fallbackOat, rhH: 75.0, windH: 0.0, precipH: 0.0, snowH: 0.0 };
    const romeIso = new Date(nowMs + romeOffsetMs + hOffset * 3600000).toISOString();
    const key = `${romeIso.slice(0, 10)} ${romeIso.slice(11, 13)}`;
    const sl = hourMap.get(key) || tailFallback;
    let tSlot = sl.tempC;
    if (hOffset < 2.0) {
      const w = Math.max(0.0, Math.min(1.0, hOffset / 2.0));
      tSlot = (1.0 - w) * fallbackOat + w * tSlot;
    }
    return { tempC: tSlot, rhH: sl.rhH, windH: sl.windH, precipH: sl.precipH, snowH: sl.snowH };
  };

  const sim = (cEff, modeKey) => {
    const gapInit = Math.max(0.2, tTgt - tNow);
    const swingRatio = Math.min(1.0, Math.max(0.0, (gapInit - 0.35) / 2.45));
    const cEffSim = cEff * (0.30 + 0.70 * swingRatio);
    const minAppFrac = 0.36 * (1.0 - swingRatio);
    let t = tNow;
    let h = 0.0;
    const dt = 0.25;
    let dhwRem = dhwRemInit;
    let oatMin = 99.0;
    let oatMax = -99.0;
    let oatSum = 0.0;
    let oatSteps = 0;
    let frostSteps = 0;
    let elecKwh = 0.0;
    while (t < arrivalT && h < 168.0) {
      const sl = slotAt(h);
      const oatH = sl.tempC;
      const localHour = new Date(nowMs + romeOffsetMs + h * 3600000).getUTCHours();
      const inSilent = (localHour >= 22 || localHour < 6);
      const fDerateRaw = weatherUsed ? _frostDerateClient(oatH, sl.rhH, sl.precipH, sl.snowH, frostScale) : 0.0;
      const fDerate = modeKey === "eco" ? 0.68 * fDerateRaw : fDerateRaw;
      const pDry = weatherUsed ? Math.max(5.2, Math.min(10.5, 8.2 + 0.35 * oatH)) : pInit;
      let pMaxNet = pDry * (1.0 - fDerate);
      if (inSilent) {
        const pSilent = Math.max(4.8, Math.min(7.6, 6.4 + 0.22 * oatH));
        pMaxNet = Math.min(pMaxNet, pSilent);
      }
      const pModeCap = modeKey === "eco" ? Math.min(pMaxNet, 7.2 + 0.18 * oatH) : pMaxNet;
      const windMult = weatherUsed ? (1.0 + Math.min(0.15, Math.max(0.0, sl.windH - 15.0) * 0.008)) : 1.0;
      if (oatH < oatMin) oatMin = oatH;
      if (oatH > oatMax) oatMax = oatH;
      oatSum += oatH;
      oatSteps++;
      if (fDerateRaw >= 0.08) frostSteps++;

      if (dhwRem > 0) {
        const qD = Math.min(dhwRem, pMaxNet * dt);
        dhwRem -= qD;
        elecKwh += qD / 2.6;
      } else {
        const lwtMaint = Math.max(
          tTgt + (hTot * windMult * Math.max(0, tTgt - oatH)) / kRad + 1.8,
          tTgt + 0.76 * Math.max(0, tTgt - oatH) - 0.45
        );
        const lwtCap = modeKey === "eco"
          ? Math.min(boostCap, Math.max(lwtMaint + 3.0, (oatH >= -2.0 && oatH <= 6.0) ? 36.2 : 38.0))
          : boostCap;
        const gap = tTgt - t;
        let lwt = lwtMaint;
        if (gap > 0.8) {
          lwt = Math.max(lwtMaint, Math.min(lwtCap, Math.max(34.0, t + 24.0)));
        } else {
          const frac = Math.max(minAppFrac, Math.min(1, (gap - 0.3) / 0.5));
          lwt = lwtMaint + frac * Math.max(0, lwtCap - lwtMaint);
        }
        const qFl = Math.max(0, kRad * ((lwt - 1.8) - t));
        const qDel = Math.min(pModeCap, qFl);
        const qLoss = hTot * windMult * (t - oatH);
        t += ((qDel - qLoss) * dt) / cEffSim;
        const copBase = 3.55 + 0.055 * (oatH - 3.5) - 0.085 * Math.max(0.0, lwt - 31.0);
        const highPush = Math.max(0.0, lwt - 36.5) / 3.0;
        let frostCopPen = (0.9 + 0.55 * highPush) * fDerate;
        if (oatH >= -2.0 && oatH <= 5.0 && lwt > 36.5) frostCopPen += 0.22 * highPush;
        const copStep = Math.max(1.9, Math.min(4.2, copBase - frostCopPen));
        elecKwh += (qDel * dt) / copStep;
      }
      h += dt;
    }
    return {
      hours: Math.round(h * 10) / 10,
      oatMinC: oatSteps > 0 ? Math.round(oatMin * 10) / 10 : fallbackOat,
      oatMaxC: oatSteps > 0 ? Math.round(oatMax * 10) / 10 : fallbackOat,
      oatAvgC: oatSteps > 0 ? Math.round((oatSum / oatSteps) * 10) / 10 : fallbackOat,
      frostHours: Math.round(frostSteps * dt * 10) / 10,
      costEur: Math.round(elecKwh * heraRate * 100) / 100,
    };
  };

  const holdCostEur = (hStart, hEnd) => {
    if (hEnd <= hStart) return 0.0;
    let hh = Number(hStart);
    const dtH = 0.25;
    let eKwh = 0.0;
    while (hh < hEnd) {
      const step = Math.min(dtH, hEnd - hh);
      const sl = slotAt(hh);
      const oatH = sl.tempC;
      const windMult = weatherUsed ? (1.0 + Math.min(0.15, Math.max(0.0, sl.windH - 15.0) * 0.008)) : 1.0;
      const fDer = weatherUsed ? 0.68 * _frostDerateClient(oatH, sl.rhH, sl.precipH, sl.snowH, frostScale) : 0.0;
      const lwtM = Math.max(24.8, tTgt + 0.76 * Math.max(0.0, tTgt - oatH) - 0.45);
      const qHold = Math.max(0.0, hTot * windMult * (tTgt - oatH));
      const copM = Math.max(2.1, Math.min(4.2, 3.55 + 0.055 * (oatH - 3.5) - 0.085 * Math.max(0.0, lwtM - 31.0) - 0.9 * fDer));
      eKwh += (qHold * step) / copM;
      hh += step;
    }
    return Math.round(eKwh * heraRate * 100) / 100;
  };

  const ecoMin = sim(25.0, "eco");
  const ecoMax = sim(30.0, "eco");
  const ecoHoursMin = ecoMin.hours;
  const ecoHoursMax = Math.max(ecoHoursMin, ecoMax.hours);

  const fastMin = sim(25.0, "fast");
  const fastMax = sim(30.0, "fast");
  const fastHoursMin = fastMin.hours;
  const fastHoursMax = Math.max(fastHoursMin, fastMax.hours);

  const hCmpMin = Math.max(ecoHoursMin, fastHoursMin);
  const hCmpMax = Math.max(ecoHoursMax, fastHoursMax);
  const ecoCostEur = Math.round(((ecoMin.costEur + holdCostEur(ecoHoursMin, hCmpMin)) + (ecoMax.costEur + holdCostEur(ecoHoursMax, hCmpMax))) / 2.0 * 100) / 100;
  const fastCostEur = Math.round(((fastMin.costEur + holdCostEur(fastHoursMin, hCmpMin)) + (fastMax.costEur + holdCostEur(fastHoursMax, hCmpMax))) / 2.0 * 100) / 100;
  const extraFastEur = Math.round(Math.max(0, fastCostEur - ecoCostEur) * 100) / 100;

  const activeMax = rampModeUsed === "fast" ? fastMax : ecoMax;
  const hMin = rampModeUsed === "fast" ? fastHoursMin : ecoHoursMin;
  const hMax = rampModeUsed === "fast" ? fastHoursMax : ecoHoursMax;
  const estCostEur = rampModeUsed === "fast" ? fastCostEur : ecoCostEur;
  const baseT = (startTempC != null && !isNaN(startTempC) && Number(startTempC) < tNow - 0.05) ? Number(startTempC) : tNow;
  const denom = Math.max(0.5, arrivalT - baseT);
  const pct = Math.max(0, Math.min(99, Math.round((100 * (tNow - baseT)) / denom)));
  return {
    atTarget: false,
    hoursMin: hMin,
    hoursMax: hMax,
    progressPct: pct,
    rampModeUsed,
    estCostEur,
    ecoHoursMin,
    ecoHoursMax,
    ecoCostEur,
    fastHoursMin,
    fastHoursMax,
    fastCostEur,
    extraFastEur,
    weatherUsed,
    forecastDaysCount,
    oatMinC: activeMax.oatMinC,
    oatMaxC: activeMax.oatMaxC,
    oatAvgC: activeMax.oatAvgC,
    frostHours: activeMax.frostHours,
    dailyOutlook,
  };
}

function fmtEtaReadyDate(hoursFromNow) {
  const d = new Date(Date.now() + hoursFromNow * 3600 * 1000);
  const days = ["Dom", "Lun", "Mar", "Mer", "Gio", "Ven", "Sab"];
  const hh = String(d.getHours()).padStart(2, "0");
  const mm = String(d.getMinutes()).padStart(2, "0");
  return `${days[d.getDay()]} ${d.getDate()}/${d.getMonth() + 1} ${hh}:${mm}`;
}

function buildArrivalSuggestions(eta) {
  const nowMs = Date.now();
  const days = ["Dom", "Lun", "Mar", "Mer", "Gio", "Ven", "Sab"];
  const ceil30 = (ms) => new Date(Math.ceil(ms / (30 * 60000)) * 30 * 60000);
  const fmtChip = (d) => `${days[d.getDay()]} ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
  const optMs = nowMs + ((eta && !eta.atTarget ? (eta.ecoHoursMax + 2.0) : 4.0) * 3600000);
  const optDate = ceil30(optMs);
  const chips = [{ label: `🌿 ${fmtChip(optDate)}`, iso: optDate.toISOString(), val: toLocalDatetimeInputValue(optDate) }];

  const d1 = new Date(nowMs);
  d1.setDate(d1.getDate() + 1);
  d1.setHours(19, 0, 0, 0);
  if (d1.getTime() > optDate.getTime() + 2 * 3600000) {
    chips.push({ label: `Domani 19:00`, iso: d1.toISOString(), val: toLocalDatetimeInputValue(d1) });
  }
  const dFri = new Date(nowMs);
  const deltaFri = (5 - dFri.getDay() + 7) % 7 || 7;
  dFri.setDate(dFri.getDate() + deltaFri);
  dFri.setHours(19, 0, 0, 0);
  if (dFri.getTime() > nowMs + 12 * 3600000 && !chips.some(c => Math.abs(new Date(c.iso).getTime() - dFri.getTime()) < 4 * 3600000)) {
    chips.push({ label: `Ven ${dFri.getDate()}/${dFri.getMonth() + 1} 19:00`, iso: dFri.toISOString(), val: toLocalDatetimeInputValue(dFri) });
  }
  const dPlus3 = new Date(nowMs + 72 * 3600000);
  dPlus3.setHours(18, 0, 0, 0);
  if (chips.length < 3) {
    chips.push({ label: `${fmtChip(dPlus3)}`, iso: dPlus3.toISOString(), val: toLocalDatetimeInputValue(dPlus3) });
  }
  return chips.slice(0, 3);
}

function evaluateArrivalFeasibility(arrIso, eta) {
  if (!arrIso || !eta || eta.atTarget) return { ok: true, tone: "eco", text: "" };
  const arrMs = Date.parse(arrIso);
  if (isNaN(arrMs)) return { ok: false, tone: "warn", text: "Scegli giorno e ora di arrivo validi." };
  const hoursLeft = (arrMs - Date.now()) / 3600000;
  if (hoursLeft <= 0.25) return { ok: false, tone: "warn", text: "⚠️ Orario già passato: scegli un arrivo futuro." };
  const neededEco = eta.ecoHoursMax + 2.0;
  if (hoursLeft > neededEco) {
    const startDate = new Date(arrMs - neededEco * 3600000);
    return {
      ok: true,
      tone: "eco",
      text: `✅ Perfetto! Partirà da solo il ${fmtEtaReadyDate((startDate.getTime() - Date.now()) / 3600000)} (~${eta.ecoCostEur.toFixed(2)} € in rampa).`,
    };
  }
  if (hoursLeft >= eta.ecoHoursMin + 0.5) {
    return {
      ok: true,
      tone: "eco",
      text: `🌿 Parte subito in modalità Ottimizzata (arrivo stimato ~${eta.ecoCostEur.toFixed(2)} €).`,
    };
  }
  if (hoursLeft >= eta.fastHoursMin) {
    return {
      ok: true,
      tone: "fast",
      text: `⚡ Serve la modalità Rapida per arrivare in tempo (+${eta.extraFastEur.toFixed(2)} € vs Ottimizzata).`,
    };
  }
  return {
    ok: true,
    tone: "warn",
    text: `⚠️ Tempo stretto: anche in Rapido servono ~${Math.round(eta.fastHoursMin)}–${Math.round(eta.fastHoursMax)} ore.`,
  };
}

function formatShortAutoOn(isoStr) {
  if (!isoStr) return "";
  const d = new Date(isoStr);
  if (isNaN(d.getTime())) return "";
  const days = ["Dom", "Lun", "Mar", "Mer", "Gio", "Ven", "Sab"];
  const hh = String(d.getHours()).padStart(2, "0");
  const mm = String(d.getMinutes()).padStart(2, "0");
  return `${days[d.getDay()]} ${hh}:${mm}`;
}

function toLocalDatetimeInputValue(d) {
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function getDefaultArrivalDate(existingAutoOnIso) {
  if (existingAutoOnIso) {
    const dt = new Date(existingAutoOnIso);
    if (!isNaN(dt.getTime())) return new Date(dt.getTime() + 2 * 3600 * 1000);
  }
  const s = (typeof state !== "undefined" && state.latestSample) ? state.latestSample : null;
  const tIn = (s && s.indoor_temp_bticino_c != null) ? Number(s.indoor_temp_bticino_c) : 10.0;
  if (tIn >= 16.0) {
    const d = new Date(Date.now() + 4 * 3600 * 1000);
    d.setMinutes(d.getMinutes() >= 30 ? 30 : 0, 0, 0);
    return d;
  }
  const d = new Date(Date.now() + 48 * 3600 * 1000);
  d.setHours(19, 0, 0, 0);
  return d;
}

function computeAutoOnFromArrivalInput(inputVal) {
  if (!inputVal) return null;
  const arr = new Date(inputVal);
  if (isNaN(arr.getTime())) return null;
  const autoDt = new Date(arr.getTime() - 2 * 3600 * 1000);
  return {
    arrivalDate: arr,
    autoOnDate: autoDt,
    isImmediate: autoDt.getTime() <= Date.now() + 5 * 60 * 1000,
    autoOnUtcIso: autoDt.toISOString(),
  };
}

function downloadDhwReminderIcs(arrivalDate, dhwTempC) {
  const arr = (arrivalDate && !isNaN(arrivalDate.getTime())) ? arrivalDate : new Date(Date.now() + 48 * 3600 * 1000);
  const rem = new Date(arr.getTime() - 2 * 3600 * 1000);
  const remEnd = new Date(rem.getTime() + 15 * 60 * 1000);
  const fmtIcs = (d) => d.toISOString().replace(/[-:]/g, "").replace(/\.\d{3}Z$/, "Z");
  const lines = [
    "BEGIN:VCALENDAR",
    "VERSION:2.0",
    "PRODID:-//Vitocal Remote//IT",
    "BEGIN:VEVENT",
    `UID:vitocal-dhw-${Date.now()}@vitocal-remote`,
    `DTSTAMP:${fmtIcs(new Date())}`,
    `DTSTART:${fmtIcs(rem)}`,
    `DTEND:${fmtIcs(remEnd)}`,
    `SUMMARY:🚿 Accendi Acqua Calda Montagna (${dhwTempC} °C)`,
    "DESCRIPTION:Apri Vitocal Remote e metti la spunta su Acqua Calda per trovarla pronta all'arrivo.",
    "BEGIN:VALARM",
    "TRIGGER:-PT0M",
    "ACTION:DISPLAY",
    "DESCRIPTION:Accendi Acqua Calda su Vitocal Remote!",
    "END:VALARM",
    "END:VEVENT",
    "END:VCALENDAR",
  ].join("\r\n");
  const blob = new Blob([lines], { type: "text/calendar;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = "accendi-acqua-calda.ics";
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function renderHomeWarmupIntoHelp(containerEl) {
  if (!containerEl) return;
  const s = (typeof state !== "undefined" && state.latestSample) ? state.latestSample : null;
  const cfg = cmdState.lastAutopilotConfig || {};
  const st = cmdState.lastAutopilotState || {};
  const isComfort = Boolean(cfg.enabled) && String(cfg.mode || st.active_mode_profile) === "comfort_home";
  const cfgDhwEnabled = Boolean(cfg.comfort_dhw_enabled);
  const tInNow = (s && s.indoor_temp_bticino_c != null) ? Number(s.indoor_temp_bticino_c) : null;
  const oatNow = (s && s.external_temp_c != null) ? Number(s.external_temp_c) : 2.0;
  const dhwNow = (s && s.dhw_storage_temp_c != null) ? Number(s.dhw_storage_temp_c) : null;

  const eta = computeComfortWarmupEtaClient(
    tInNow,
    homeTabState.targetTempC,
    oatNow,
    cfg.comfort_normal_max_lwt_c || cfg.comfort_boost_lwt_c || 39.5,
    dhwNow,
    homeTabState.dhwTempC,
    st.comfort_start_temp_c,
    isComfort ? cfgDhwEnabled : false,
    cmdState.lastWeatherForecast || null,
    isComfort ? (cfg.comfort_ramp_mode || "eco") : "eco"
  );

  const curT = Number(homeTabState.targetTempC || 18.0);
  const pickBtn = (val) => {
    const isCur = Math.abs(curT - val) < 0.25;
    return `<button type="button" class="temp-guide-pick-btn${isCur ? " is-current" : ""}" data-pick-temp="${val.toFixed(1)}">${isCur ? "✓ Scelta" : "Imposta"}</button>`;
  };
  let html = `<p class="temp-guide-intro">Scegli una riga in base a quanti giorni siete via: puoi impostare i gradi direttamente con un tocco.</p>
    <div class="help-table-scroll">
    <table class="help-temp-guide-table">
      <thead><tr><th>Situazione</th><th>Consiglio</th><th>Azione</th></tr></thead>
      <tbody>
        <tr><td><strong>In casa</strong><br><small style="color:#94a3b8;">Comfort pieno H24</small></td><td>19.5–21.0 °C</td><td>${pickBtn(20.0)}</td></tr>
        <tr><td><strong>Assenza 1–2 giorni</strong><br><small style="color:#94a3b8;">Evita il costo della risalita</small></td><td>18.0 °C</td><td>${pickBtn(18.0)}</td></tr>
        <tr><td><strong>Assenza 3–5 giorni</strong><br><small style="color:#94a3b8;">Pausa notturna auto 01:30–10</small></td><td>15.0 °C</td><td>${pickBtn(15.0)}</td></tr>
        <tr><td><strong>Assenza 6–9 giorni</strong><br><small style="color:#94a3b8;">Massimo risparmio breve</small></td><td>12.0 °C</td><td>${pickBtn(12.0)}</td></tr>
        <tr><td><strong>Assenza ≥ 10 giorni</strong><br><small style="color:#94a3b8;">Solo ore miti (~60 €/mese meno)</small></td><td>Casa Vuota (~8 °C)</td><td><span style="font-size:0.68rem;color:#94a3b8;">In basso</span></td></tr>
      </tbody>
    </table>
    </div>
    <div class="help-temp-guide-note">Stime calibrate sulla bolletta reale Hera (~0,28 €/kWh variabile) e mansarda senza cappotto (~265 W/K).</div>`;

  html += `<div class="temp-guide-eta-card"><span class="help-modal-label">⏱️ Stima tempo e spesa adesso</span>`;
  if (eta.atTarget || (tInNow != null && homeTabState.targetTempC - tInNow < 0.4)) {
    html += `<p>✅ <strong>La casa è già in temperatura</strong> (${tInNow != null ? tInNow.toFixed(1) : "--"} °C → obiettivo ${homeTabState.targetTempC.toFixed(1)} °C).</p>`;
  } else {
    const hLo = Math.max(1, Math.round(eta.hoursMin));
    const hHi = Math.max(hLo, Math.round(eta.hoursMax));
    const rLo = fmtEtaReadyDate(eta.hoursMin);
    const rHi = fmtEtaReadyDate(eta.hoursMax);
    const daysHint = hHi >= 36 ? ` (~${Math.round((hLo + hHi) / 48 * 10) / 10} giorni)` : "";
    const cmpLine = `<div class="help-ramp-cmp">🌿 <strong>Ottimizzata:</strong> ~${Math.round(eta.ecoHoursMin)}–${Math.round(eta.ecoHoursMax)}h (~${eta.ecoCostEur.toFixed(2)} €) &nbsp;·&nbsp; ⚡ <strong>Rapida:</strong> ~${Math.round(eta.fastHoursMin)}–${Math.round(eta.fastHoursMax)}h (~${eta.fastCostEur.toFixed(2)} €)</div>`;
    const progTxt = eta.progressPct > 0 ? `Avanzamento <strong>${eta.progressPct}%</strong> · ` : "";
    const progBar = (isComfort && eta.progressPct > 0)
      ? `<div class="home-warmup-bar-bg" style="margin: 6px 0 8px;"><div class="home-warmup-bar-fill" style="width: ${Math.max(4, eta.progressPct)}%;"></div></div>`
      : "";
    if (isComfort) {
      html += `${progBar}<p>${progTxt}Da <strong>${tInNow != null ? tInNow.toFixed(1) : "--"} °C</strong> a <strong>${homeTabState.targetTempC.toFixed(1)} °C</strong>: circa <strong>${hLo}–${hHi} ore</strong> (arrivo stimato: <strong>${rLo} – ${rHi}</strong>).</p>${cmpLine}`;
    } else {
      html += `<p>Partendo da <strong>${tInNow != null ? tInNow.toFixed(1) : "--"} °C</strong> fino a <strong>${homeTabState.targetTempC.toFixed(1)} °C</strong> servono circa <strong>${hLo}–${hHi} ore${daysHint}</strong> (${rLo} – ${rHi}).</p>${cmpLine}`;
    }
  }
  html += `</div>`;

  if (eta.weatherUsed && Array.isArray(eta.dailyOutlook) && eta.dailyOutlook.length > 0) {
    const maxWarmupDayIdx = eta.atTarget ? -1 : Math.floor(eta.hoursMax / 24);
    const chips = eta.dailyOutlook.map((d, idx) => {
      const inWarmupCls = idx <= maxWarmupDayIdx ? " in-warmup" : "";
      const frostCls = d.frostHours >= 4 ? " is-frost" : "";
      const subTxt = d.frostHours >= 1 ? `❄️${d.frostHours}h` : "OK";
      return `<div class="home-wx-day-chip${inWarmupCls}${frostCls}"><span class="home-wx-day-lbl">${d.dayLabel}</span><span class="home-wx-day-icon">${d.icon}</span><span class="home-wx-day-temps">${Math.round(d.tMinC)}°/${Math.round(d.tMaxC)}°</span><span class="home-wx-day-sub">${subTxt}</span></div>`;
    }).join("");
    html += `<div class="home-warmup-wx-meta" style="margin-top:10px;">🌦️ Previsioni ${eta.forecastDaysCount} gg: esterno ${eta.oatMinC.toFixed(1)}°..${eta.oatMaxC.toFixed(1)} °C</div>`;
    html += `<div class="home-warmup-daily-strip">${chips}</div>`;
  }

  containerEl.innerHTML = html;
  containerEl.style.display = "block";
  containerEl.querySelectorAll("[data-pick-temp]").forEach(btn => {
    btn.addEventListener("click", () => {
      const picked = Number(btn.getAttribute("data-pick-temp"));
      if (isNaN(picked)) return;
      homeTabState.targetTempC = Math.max(10.0, Math.min(24.0, picked));
      const maxNight = Math.max(10.0, Number((homeTabState.targetTempC - 0.5).toFixed(1)));
      if (homeTabState.nightSchedTempC > maxNight) homeTabState.nightSchedTempC = maxNight;
      homeTabState.comfortEdited = true;
      homeTabState.lastComfortEditAnchor = "thermostat";
      closeTempGuideModal();
      renderHomeTab();
      showToast(`🌡️ Impostati ${picked.toFixed(1)} °C — premi «Conferma e Invia» per inviare.`);
    });
  });
}
window.renderHomeWarmupIntoHelp = renderHomeWarmupIntoHelp;

function openTempGuideModal() {
  const modal = document.getElementById("tempGuideModal");
  const body = document.getElementById("tempGuideModalBody");
  if (!modal || !body) return;
  renderHomeWarmupIntoHelp(body);
  const sb = document.getElementById("tempGuideModalScrollBody");
  if (sb) sb.scrollTop = 0;
  modal.classList.add("open");
  modal.setAttribute("aria-hidden", "false");
  document.body.classList.add("modal-open");
}

function closeTempGuideModal() {
  const modal = document.getElementById("tempGuideModal");
  if (!modal) return;
  modal.classList.remove("open");
  modal.setAttribute("aria-hidden", "true");
  if (!document.querySelector(".modal-overlay.open")) {
    document.body.classList.remove("modal-open");
  }
}

function updateComfortModalDynamicUI() {
  const choice = document.querySelector('input[name="comfortDhwChoice"]:checked')?.value || "auto";
  document.querySelectorAll("#comfortActivateModal .comfort-choice-card").forEach(card => {
    card.classList.toggle("is-selected", card.dataset.choice === choice);
  });
  const arrBox = document.getElementById("comfortArrivalBox");
  const icsBtn = document.getElementById("btnComfortDownloadIcs");
  if (arrBox) arrBox.style.display = (choice === "auto" || homeTabState.modalRampMode === "arrival") ? "flex" : "none";
  if (icsBtn) icsBtn.style.display = choice === "manual" ? "inline-block" : "none";

  const inp = document.getElementById("comfortArrivalInput");
  const hint = document.getElementById("comfortAutoCalcHint");
  if (inp && hint) {
    const res = computeAutoOnFromArrivalInput(inp.value);
    if (!res) {
      hint.textContent = "Scegli giorno e ora di arrivo.";
    } else if (res.isImmediate) {
      hint.textContent = "⚡ Mancano meno di 2 ore: l'acqua calda partirà subito!";
    } else {
      hint.textContent = `⏰ Acqua calda si accenderà da sola: ${formatShortAutoOn(res.autoOnUtcIso)} (2 ore prima dell'arrivo)`;
    }
  }

  // Modal smart ramp / arrival selector (shown only when delta >= 1.5 C or non-default)
  const s = (typeof state !== "undefined" && state.latestSample) ? state.latestSample : null;
  const cfg = cmdState.lastAutopilotConfig || {};
  const tInNow = (s && s.indoor_temp_bticino_c != null) ? Number(s.indoor_temp_bticino_c) : null;
  const oatNow = (s && s.external_temp_c != null) ? Number(s.external_temp_c) : 2.0;
  const dhwNow = (s && s.dhw_storage_temp_c != null) ? Number(s.dhw_storage_temp_c) : null;
  const modalRampBox = document.getElementById("comfortModalRampBox");
  const showModalRamp = (tInNow != null && (homeTabState.targetTempC - tInNow) >= 1.5) || homeTabState.modalRampMode !== "eco";
  if (modalRampBox) {
    modalRampBox.style.display = showModalRamp ? "flex" : "none";
    if (showModalRamp) {
      const eta = computeComfortWarmupEtaClient(
        tInNow, homeTabState.targetTempC, oatNow,
        cfg.comfort_normal_max_lwt_c || 39.5, dhwNow, homeTabState.dhwTempC,
        tInNow, choice === "now", cmdState.lastWeatherForecast || null,
        homeTabState.modalRampMode === "fast" ? "fast" : "eco"
      );
      modalRampBox.querySelectorAll(".home-ramp-pill").forEach(btn => {
        btn.classList.toggle("is-active", btn.dataset.modalRamp === homeTabState.modalRampMode);
      });
      const mHint = document.getElementById("comfortModalRampHint");
      const mChips = document.getElementById("comfortModalArrivalChips");
      if (mChips) mChips.style.display = homeTabState.modalRampMode === "arrival" ? "flex" : "none";
      if (mHint) {
        if (homeTabState.modalRampMode === "eco") {
          mHint.className = "home-ramp-hint is-eco";
          mHint.textContent = `🌿 Default consigliato: meno defrost (~${Math.round(eta.ecoHoursMin)}–${Math.round(eta.ecoHoursMax)}h, ~${eta.ecoCostEur.toFixed(2)} €).`;
        } else if (homeTabState.modalRampMode === "fast") {
          mHint.className = "home-ramp-hint is-fast";
          mHint.textContent = `⚡ Arrivo più veloce (~${Math.round(eta.fastHoursMin)}–${Math.round(eta.fastHoursMax)}h, +${eta.extraFastEur.toFixed(2)} € vs Ottimizzato).`;
        } else {
          const inpVal = inp ? inp.value : "";
          const iso = inpVal && !isNaN(new Date(inpVal).getTime()) ? new Date(inpVal).toISOString() : null;
          homeTabState.modalArrivalIso = iso;
          const v = evaluateArrivalFeasibility(iso, eta);
          mHint.className = `home-ramp-hint is-${v.tone}`;
          mHint.textContent = v.text || "Scegli data e ora qui sotto: il riscaldamento partirà al momento giusto.";
        }
      }
      if (mChips && homeTabState.modalRampMode === "arrival") {
        const chips = buildArrivalSuggestions(eta);
        mChips.innerHTML = chips.map(c => `<button type="button" class="home-arrival-chip" data-arrival-val="${c.val}">${c.label}</button>`).join("");
        mChips.querySelectorAll(".home-arrival-chip").forEach(btn => {
          btn.addEventListener("click", () => {
            if (inp) inp.value = btn.dataset.arrivalVal;
            updateComfortModalDynamicUI();
          });
        });
      }
    }
  }
}

function openComfortActivateModal() {
  const modal = document.getElementById("comfortActivateModal");
  if (!modal) return;
  const tC = homeTabState.targetTempC;
  const dC = homeTabState.dhwTempC;
  const recap = document.getElementById("comfortActRoomRecap");
  const dSpan = document.getElementById("comfortChoiceDhwTemp");
  const routeHint = document.getElementById("comfortActRouteHint");
  const arrInp = document.getElementById("comfortArrivalInput");
  if (recap) recap.textContent = `🏠 Casa si scalderà fino a ${tC.toFixed(1)} °C`;
  if (dSpan) dSpan.textContent = String(dC);
  if (routeHint) {
    const useLocal = typeof state !== "undefined" && state.backendConnected;
    routeHint.textContent = useLocal
      ? "🔌 Invio diretto Wi-Fi (~3 sec)."
      : "☁️ Invio remoto alla PdC (~35 sec per la conferma).";
  }
  const actMood = getMamaTempMood(tC);
  const actTag = tC >= 21.0
    ? "🔥 ALLARME BOLLETTA! Ci ripensi?"
    : (tC >= 19.5
      ? "😤 Donatina ti tiene d'occhio"
      : (tC >= 18.5 ? "🤨 Occhio ai consumi…" : "💚 Donatina approva!"));
  const actQuote = (actMood.confirmQuotes && actMood.confirmQuotes.length)
    ? actMood.confirmQuotes[0]
    : actMood.quotes[0];
  applyConfirmMamaBanner("comfortActMama", actMood, actQuote, actTag, true);
  homeTabState.modalRampMode = homeTabState.rampMode || "eco";
  const defArr = homeTabState.arrivalTargetIso ? new Date(homeTabState.arrivalTargetIso) : getDefaultArrivalDate(null);
  if (arrInp && !isNaN(defArr.getTime())) arrInp.value = toLocalDatetimeInputValue(defArr);
  const autoRadio = document.querySelector('input[name="comfortDhwChoice"][value="auto"]');
  if (autoRadio) autoRadio.checked = true;
  updateComfortModalDynamicUI();
  const sb = document.getElementById("comfortModalScrollBody");
  if (sb) sb.scrollTop = 0;
  modal.classList.add("open");
  modal.setAttribute("aria-hidden", "false");
  document.body.classList.add("modal-open");
}

function closeComfortActivateModal() {
  const modal = document.getElementById("comfortActivateModal");
  if (!modal) return;
  modal.classList.remove("open");
  modal.setAttribute("aria-hidden", "true");
  if (!document.querySelector(".modal-overlay.open")) {
    document.body.classList.remove("modal-open");
  }
}

function openDhwTimerModal() {
  const modal = document.getElementById("dhwTimerModal");
  if (!modal) return;
  const cfg = cmdState.lastAutopilotConfig || {};
  const arrInp = document.getElementById("dhwTimerArrivalInput");
  const hint = document.getElementById("dhwTimerCalcHint");
  const defArr = getDefaultArrivalDate(cfg.comfort_dhw_auto_on_utc || null);
  if (arrInp) arrInp.value = toLocalDatetimeInputValue(defArr);
  if (arrInp && hint) {
    const res = computeAutoOnFromArrivalInput(arrInp.value);
    hint.textContent = res
      ? (res.isImmediate ? "⚡ Partirà subito al prossimo controllo (~3 min)." : `⏰ Accensione programmata: ${formatShortAutoOn(res.autoOnUtcIso)}`)
      : "";
  }
  modal.classList.add("open");
  modal.setAttribute("aria-hidden", "false");
  document.body.classList.add("modal-open");
}

function closeDhwTimerModal() {
  const modal = document.getElementById("dhwTimerModal");
  if (!modal) return;
  modal.classList.remove("open");
  modal.setAttribute("aria-hidden", "true");
  if (!document.querySelector(".modal-overlay.open")) {
    document.body.classList.remove("modal-open");
  }
}

function getHomeTempMood(t) {
  const v = Number(t);
  if (isNaN(v)) return { cls: "is-comfy", text: "😊 Comfort ideale in casa" };
  if (v <= 13.5) return { cls: "is-cold", text: "🧊 Mantenimento (assenza 6–9 giorni)" };
  if (v <= 16.5) return { cls: "is-cool", text: "🧣 Casa tiepida (assenza 3–5 giorni)" };
  if (v <= 18.5) return { cls: "is-mild", text: "🏡 Clima mite · Assenza 1–2 giorni (ideale SOLO per Donatina)" };
  if (v <= 21.0) return { cls: "is-comfy", text: "😊 Comfort ideale in casa" };
  return { cls: "is-warm", text: "☀️ Caldo intenso" };
}

const MAMA_MOOD_TIERS = [
  {
    tier: 0,
    key: "saint",
    cls: "is-mood-saint",
    img: "icons/mood/mood-01-saint.webp?v=72",
    badge: "😇",
    anim: "pop",
    quotes: [
      "«Sia lodato il risparmio energetico! Vi faccio il brodo caldo.»",
      "«Miracolo! Il contatore gira al contrario, quasi quasi piango.»",
      "«Una felpa pesante e via: così si diventa santi!»",
    ],
    confirmQuotes: [
      "«Sììì! Manda subito, che questa la incornicio in salotto!»",
      "«Che benedizione: la bolletta di Hera ringrazia commossa.»",
    ],
    raiseQuotes: [],
  },
  {
    tier: 1,
    key: "ecstatic",
    cls: "is-mood-ecstatic",
    img: "icons/mood/mood-02-ecstatic.webp?v=72",
    badge: "🤩",
    anim: "pop",
    quotes: [
      "«Bravissimi! Con il maglione di lana si sta da Dio!»",
      "«Finalmente una soddisfazione in questa famiglia!»",
      "«Perfetto! Con quello che risparmiamo vi offro la pizza.»",
    ],
    confirmQuotes: [
      "«Approvo al 100%! Pollice in su e zero sensi di colpa.»",
      "«Così mi piace: aria fresca, testa lucida e portafoglio salvo!»",
    ],
    raiseQuotes: [],
  },
  {
    tier: 2,
    key: "proud",
    cls: "is-mood-proud",
    img: "icons/mood/mood-03-proud.webp?v=72",
    badge: "😉",
    anim: "pop",
    quotes: [
      "«Mamma fiera! Un bel plaid sul divano e siamo a posto.»",
      "«Occhiolino meritato: state diventando responsabili.»",
      "«17 gradi e mezzo? Ottimo compromesso, non esagerate però!»",
    ],
    confirmQuotes: [
      "«Conferma pure! Mi fate quasi venir voglia di fare i complimenti.»",
      "«Bravi, questa temperatura è proprio da persone perbene.»",
    ],
    raiseQuotes: [],
  },
  {
    tier: 3,
    key: "happy",
    cls: "is-mood-happy",
    img: "icons/mood/mood-04-happy.webp?v=72",
    badge: "😊",
    anim: "pop",
    quotes: [
      "«18 gradi precisi? Così sì che si ragiona!»",
      "«Perfetto, né troppo né poco: bravi ragazzi.»",
      "«Soglia santa dei 18 °C: vietato salire oltre!»",
    ],
    confirmQuotes: [
      "«18 gradi approvati col sorriso. Non osate toccarlo dopo!»",
      "«Va benissimo così, confermate pure con la mia benedizione.»",
    ],
    raiseQuotes: [],
  },
  {
    tier: 4,
    key: "sideeye",
    cls: "is-mood-sideeye",
    img: "icons/mood/mood-05-sideeye.webp?v=72",
    badge: "😏",
    anim: "warn",
    quotes: [
      "«18 e mezzo… faccio finta di niente, ma vi sto guardando.»",
      "«Mezzo grado in più? Avete proprio dimenticato dove stanno i maglioni?»",
      "«Mmh… va bene stavolta, ma tengo gli occhi aperti.»",
    ],
    confirmQuotes: [
      "«Sicuri che quel mezzo grado vi cambi la vita? Vi osservo…»",
      "«Stavolta passa, ma il prossimo mezzo grado lo discutiamo.»",
    ],
    raiseQuotes: [
      "«Eccoci, si comincia a salire! Quel mezzo grado lo pago io, vero?»",
    ],
  },
  {
    tier: 5,
    key: "skeptic",
    cls: "is-mood-skeptic",
    img: "icons/mood/mood-06-skeptic.webp?v=72",
    badge: "🤨",
    anim: "warn",
    quotes: [
      "«Vi vedo eh… mettersi un golfino costa zero!»",
      "«19 gradi in montagna? E la bolletta chi la paga, Babbo Natale?»",
      "«19 gradi?! Ma almeno un pile e le calze di lana ve li siete messi?»",
    ],
    confirmQuotes: [
      "«Guardatemi bene negli occhi prima di premere Conferma…»",
      "«Vi siete almeno messi le calze pesanti prima di osare 19 °C?»",
    ],
    raiseQuotes: [
      "«Ah, lo alzate pure?! Fermi tutti: mettetevi una felpa prima!»",
    ],
  },
  {
    tier: 6,
    key: "annoyed",
    cls: "is-mood-annoyed",
    img: "icons/mood/mood-07-annoyed.webp?v=72",
    badge: "😒",
    anim: "warn",
    quotes: [
      "«Ma cosa siete diventati, dei lucertoloni tropicali?»",
      "«Ho già la nuvoletta sopra la testa al pensiero dei kWh.»",
      "«19 e mezzo?! Qua si bruciano i risparmi della famiglia!»",
    ],
    confirmQuotes: [
      "«Io mi dissocio ufficialmente. Poi non lamentatevi quando arriva la bolletta!»",
      "«Pensateci bene: vi costa meno comprare un piumino nuovo.»",
    ],
    raiseQuotes: [
      "«Pure più su di prima?! State testando la mia pazienza…»",
    ],
  },
  {
    tier: 7,
    key: "angry",
    cls: "is-mood-angry",
    img: "icons/mood/mood-08-angry.webp?v=72",
    badge: "😠",
    anim: "rage",
    quotes: [
      "«VENTI GRADI?! Ma vogliamo girare in canottiera a dicembre?!»",
      "«Adesso mi esce il fumo dalle orecchie: ABBASSATE SUBITO!»",
      "«Io con 20 gradi spengo tutto e vi mando a spaccare legna!»",
    ],
    confirmQuotes: [
      "«ULTIMO AVVISO: giù le mani da quel tasto o vi taglio la paghetta!»",
      "«Stai davvero per mandarmi 20 °C?! Guardami bene, hai coraggio!»",
    ],
    raiseQuotes: [
      "«NO! ALZARLO A 20 °C NO! Giuro che cambio la password del Wi-Fi!»",
    ],
  },
  {
    tier: 8,
    key: "furious",
    cls: "is-mood-furious",
    img: "icons/mood/mood-09-furious.webp?v=72",
    badge: "🤬",
    anim: "rage",
    quotes: [
      "«OH MA SIETE IMPAZZITI?! Senti il fischio delle mie orecchie?!»",
      "«20 e mezzo è una provocazione bella e buona! VERGOGNA!»",
      "«Mi state facendo esplodere insieme al contatore Gewiss!»",
    ],
    confirmQuotes: [
      "«PREMI ANNULLA! Non hai idea di cosa succederà stasera a cena!»",
      "«Chiamate i pompieri perché sono ufficialmente andata in ebollizione!»",
    ],
    raiseQuotes: [
      "«L'HAI ALZATO ANCORA?! Io adesso sradico il termostato dal muro!»",
    ],
  },
  {
    tier: 9,
    key: "inferno",
    cls: "is-mood-inferno",
    img: "icons/mood/mood-10-inferno.webp?v=72",
    badge: "🔥",
    anim: "rage",
    quotes: [
      "«AAAARGH!! NON SERVE LA PDC, VI SCALDO IO A FIAMMATE!!»",
      "«21 GRADI?! SIETE AI CARAIBI O IN MONTAGNA?! VI MALEDICO!»",
      "«FUOCO E FIAMME! È SCATTATA LA MODALITÀ DRAGO DELLA BOLLETTA!»",
    ],
    confirmQuotes: [
      "«COSA STAI FACENDO?! Se premi Conferma incenerisco il contatore e pure te!»",
      "«SECONDA CASA AI TROPICI? Pensaci dieci volte prima di scatenare l'inferno!»",
    ],
    raiseQuotes: [
      "«HAI OSATO ALZARE ANCORA?! CHE LE FIAMME TI AVVOLGANO (ma almeno spegni poi)!»",
    ],
  },
];

function getMamaTempMood(t) {
  const v = Number(t);
  if (isNaN(v)) return MAMA_MOOD_TIERS[3];
  if (v <= 14.5) return MAMA_MOOD_TIERS[0];
  if (v <= 16.5) return MAMA_MOOD_TIERS[1];
  if (v <= 17.5) return MAMA_MOOD_TIERS[2];
  if (v <= 18.0) return MAMA_MOOD_TIERS[3];
  if (v <= 18.5) return MAMA_MOOD_TIERS[4];
  if (v <= 19.0) return MAMA_MOOD_TIERS[5];
  if (v <= 19.5) return MAMA_MOOD_TIERS[6];
  if (v <= 20.0) return MAMA_MOOD_TIERS[7];
  if (v <= 20.5) return MAMA_MOOD_TIERS[8];
  return MAMA_MOOD_TIERS[9];
}

let mamaMoodPreloaded = false;
function preloadMamaMoodAssets() {
  if (mamaMoodPreloaded) return;
  mamaMoodPreloaded = true;
  MAMA_MOOD_TIERS.forEach(m => {
    const img = new Image();
    img.src = m.img;
  });
}

function triggerMamaAvatarAnim(el, animName) {
  if (!el) return;
  el.classList.remove("is-anim-pop", "is-anim-warn", "is-anim-rage");
  void el.offsetWidth;
  if (animName) el.classList.add(`is-anim-${animName}`);
}

function applyConfirmMamaBanner(prefix, mood, quoteText, tagText, show) {
  const box = document.getElementById(`${prefix}Box`);
  const img = document.getElementById(`${prefix}Img`);
  const tag = document.getElementById(`${prefix}Tag`);
  const qEl = document.getElementById(`${prefix}Quote`);
  if (!box) return;
  if (!show || !mood) {
    box.style.display = "none";
    return;
  }
  box.style.display = "flex";
  MAMA_MOOD_TIERS.forEach(m => box.classList.remove(m.cls));
  box.classList.add(mood.cls);
  if (img) {
    if (img.getAttribute("src") !== mood.img) img.setAttribute("src", mood.img);
    triggerMamaAvatarAnim(img, mood.anim);
  }
  if (tag) tag.textContent = tagText || "👀 Il giudizio di Donatina";
  if (qEl) qEl.textContent = quoteText || "";
}

function openNightSchedModal() {
  const modal = document.getElementById("nightSchedModal");
  if (!modal) return;
  renderHomeTab();
  const sb = document.getElementById("nightModalScrollBody");
  if (sb) sb.scrollTop = 0;
  modal.classList.add("open");
  modal.setAttribute("aria-hidden", "false");
  document.body.classList.add("modal-open");
}

function closeNightSchedModal() {
  const modal = document.getElementById("nightSchedModal");
  if (!modal) return;
  modal.classList.remove("open");
  modal.setAttribute("aria-hidden", "true");
  if (!document.querySelector(".modal-overlay.open")) {
    document.body.classList.remove("modal-open");
  }
}

function initHomeTabUI() {
  if (homeTabState.initialized) return;
  homeTabState.initialized = true;

  const stepRoom = (delta) => {
    homeTabState.targetTempC = Math.max(10.0, Math.min(24.0, Number((homeTabState.targetTempC + delta).toFixed(1))));
    const maxNight = Math.max(10.0, Number((homeTabState.targetTempC - 0.5).toFixed(1)));
    if (homeTabState.nightSchedTempC > maxNight) {
      homeTabState.nightSchedTempC = maxNight;
    }
    homeTabState.comfortEdited = true;
    homeTabState.lastComfortEditAnchor = "thermostat";
    renderHomeTab();
  };
  const stepNightTemp = (delta) => {
    const maxNight = Math.min(23.0, Math.max(10.0, Number((homeTabState.targetTempC - 0.5).toFixed(1))));
    homeTabState.nightSchedTempC = Math.max(10.0, Math.min(maxNight, Number((homeTabState.nightSchedTempC + delta).toFixed(1))));
    homeTabState.comfortEdited = true;
    homeTabState.lastComfortEditAnchor = "night";
    renderHomeTab();
  };
  const stepDhw = (delta) => {
    homeTabState.dhwTempC = Math.max(40, Math.min(52, Math.round(homeTabState.dhwTempC + delta)));
    homeTabState.comfortEdited = true;
    homeTabState.lastComfortEditAnchor = "dhw";
    renderHomeTab();
  };
  const stepSummerDhw = (delta) => {
    homeTabState.summerDhwTempC = Math.max(40, Math.min(52, Math.round(homeTabState.summerDhwTempC + delta)));
    homeTabState.summerEdited = true;
    renderHomeTab();
  };

  document.getElementById("btnHomeTempMinus")?.addEventListener("click", () => stepRoom(-0.5));
  document.getElementById("btnHomeTempPlus")?.addEventListener("click", () => stepRoom(0.5));
  preloadMamaMoodAssets();
  document.getElementById("homeMamaAvatarBtn")?.addEventListener("click", () => {
    const mood = getMamaTempMood(homeTabState.targetTempC);
    homeTabState.mamaQuoteIdx = (homeTabState.mamaQuoteIdx + 1) % mood.quotes.length;
    const qEl = document.getElementById("homeMamaQuoteText");
    if (qEl) qEl.textContent = mood.quotes[homeTabState.mamaQuoteIdx];
    triggerMamaAvatarAnim(document.getElementById("homeMamaAvatarImg"), mood.anim);
  });
  document.getElementById("btnHomeNightTempMinus")?.addEventListener("click", () => stepNightTemp(-0.5));
  document.getElementById("btnHomeNightTempPlus")?.addEventListener("click", () => stepNightTemp(0.5));
  document.getElementById("btnHomeDhwMinus")?.addEventListener("click", () => stepDhw(-1));
  document.getElementById("btnHomeDhwPlus")?.addEventListener("click", () => stepDhw(1));
  document.getElementById("btnHomeSummerDhwMinus")?.addEventListener("click", () => stepSummerDhw(-1));
  document.getElementById("btnHomeSummerDhwPlus")?.addEventListener("click", () => stepSummerDhw(1));

  // Dedicated Temperature Guide modal open/close bindings
  document.getElementById("btnOpenTempGuideModal")?.addEventListener("click", openTempGuideModal);
  document.getElementById("btnCloseTempGuideModal")?.addEventListener("click", closeTempGuideModal);
  document.getElementById("btnOkTempGuideModal")?.addEventListener("click", closeTempGuideModal);
  document.getElementById("tempGuideModal")?.addEventListener("click", (e) => {
    if (e.target && e.target.id === "tempGuideModal") closeTempGuideModal();
  });

  // Night Temperature modal open/close/apply bindings
  document.getElementById("btnOpenNightModal")?.addEventListener("click", openNightSchedModal);
  document.getElementById("btnCloseNightModal")?.addEventListener("click", closeNightSchedModal);
  document.getElementById("btnCancelNightModal")?.addEventListener("click", closeNightSchedModal);
  document.getElementById("nightSchedModal")?.addEventListener("click", (e) => {
    if (e.target && e.target.id === "nightSchedModal") closeNightSchedModal();
  });
  document.getElementById("btnApplyNightModal")?.addEventListener("click", () => {
    closeNightSchedModal();
    document.getElementById("btnHomeApplyTargets")?.click();
  });

  // Populate half-hour selectors for custom night schedule (00:00..23:30)
  const nightStartSel = document.getElementById("selHomeNightStart");
  const nightEndSel = document.getElementById("selHomeNightEnd");
  if (nightStartSel && nightEndSel && nightStartSel.options.length === 0) {
    const nOpts = [];
    for (let h = 0; h < 24; h++) {
      for (const mm of [0, 30]) {
        const val = `${String(h).padStart(2, "0")}:${String(mm).padStart(2, "0")}`;
        nOpts.push(`<option value="${val}">${val}</option>`);
      }
    }
    const nHtml = nOpts.join("");
    nightStartSel.innerHTML = nHtml;
    nightEndSel.innerHTML = nHtml;
    nightStartSel.value = homeTabState.nightSchedStart;
    nightEndSel.value = homeTabState.nightSchedEnd;
  }
  document.querySelectorAll("#homeNightSegCtrl .home-seg-btn").forEach(btn => {
    btn.addEventListener("click", () => {
      const seg = btn.dataset.nightSeg || "off";
      if (seg === "off") {
        homeTabState.nightSchedEnabled = false;
      } else if (seg === "manual") {
        homeTabState.nightSchedEnabled = true;
        homeTabState.nightSchedMode = "manual";
      } else {
        homeTabState.nightSchedEnabled = true;
        homeTabState.nightSchedMode = "auto";
      }
      homeTabState.comfortEdited = true;
      homeTabState.lastComfortEditAnchor = "night";
      renderHomeTab();
    });
  });
  nightStartSel?.addEventListener("change", (e) => {
    if (e.target.value === homeTabState.nightSchedEnd) {
      showToast("⚠️ L'orario di inizio e fine notte non possono coincidere.");
      e.target.value = homeTabState.nightSchedStart;
      return;
    }
    homeTabState.nightSchedStart = e.target.value;
    homeTabState.comfortEdited = true;
    homeTabState.lastComfortEditAnchor = "night";
    renderHomeTab();
  });
  nightEndSel?.addEventListener("change", (e) => {
    if (e.target.value === homeTabState.nightSchedStart) {
      showToast("⚠️ L'orario di inizio e fine notte non possono coincidere.");
      e.target.value = homeTabState.nightSchedEnd;
      return;
    }
    homeTabState.nightSchedEnd = e.target.value;
    homeTabState.comfortEdited = true;
    homeTabState.lastComfortEditAnchor = "night";
    renderHomeTab();
  });

  document.getElementById("chkHomeComfortDhw")?.addEventListener("change", (e) => {
    homeTabState.dhwEnabled = Boolean(e.target.checked);
    homeTabState.comfortEdited = true;
    homeTabState.lastComfortEditAnchor = "dhw";
    renderHomeTab();
  });

  document.getElementById("btnHomeLegionellaPostpone")?.addEventListener("click", () => {
    const cfg = cmdState.lastAutopilotConfig || {};
    const allowedH = [23, 0, 1, 2, 3];
    const rawNh = cfg.legionella_night_hour != null ? Number(cfg.legionella_night_hour) : 3;
    const nightH = String(allowedH.includes(rawNh) ? rawNh : 3).padStart(2, "0");
    requestCommandConfirm(
      "legionella_postpone_night",
      {},
      `Vuoi rimandare il ciclo antilegionella (60 °C) a stanotte alle ${nightH}:00?\n\nLa PdC tornerà subito a scaldare casa e farà la pulizia dell'acqua stanotte nella fascia Silent + L1.`,
      null
    );
  });

  document.getElementById("homeLivePhaseCard")?.addEventListener("click", () => {
    try {
      const cfg = cmdState.lastAutopilotConfig || {};
      const st = cmdState.lastAutopilotState || {};
      const rawS = (typeof state !== "undefined" && state.latestSample) ? state.latestSample : null;
      const s = (typeof window !== "undefined" && typeof window.resolveLiveDisplaySample === "function" && typeof state !== "undefined" && Array.isArray(state.samples) && state.samples.length)
        ? (window.resolveLiveDisplaySample(state.samples, st).sample || rawS)
        : rawS;
      const phase = computeParentFriendlyLivePhase(cfg, st, s);
      if (typeof window.showCustomHelpModal === "function" && phase && phase.helpEntry) {
        window.showCustomHelpModal(phase.helpEntry);
      } else if (typeof window.openHelpModal === "function") {
        window.openHelpModal("home_status_temps");
      }
    } catch (err) {
      console.error("Errore apertura dettagli fase:", err);
      if (typeof showToast === "function") showToast("⚠️ Impossibile aprire i dettagli in questo momento.");
    }
  });

  document.getElementById("btnCloseHomeResult")?.addEventListener("click", () => {
    const b = document.getElementById("homeResultBanner");
    if (b) b.style.display = "none";
  });

  document.getElementById("btnHomeCancelComfortTargets")?.addEventListener("click", () => {
    homeTabState.comfortEdited = false;
    homeTabState.lastComfortEditAnchor = "thermostat";
    renderHomeTab();
    showToast("↺ Modifica annullata: ripristinati i valori della PdC");
  });

  document.getElementById("btnHomeCancelSummerDhw")?.addEventListener("click", () => {
    homeTabState.summerEdited = false;
    renderHomeTab();
    showToast("↺ Modifica annullata: ripristinata la temperatura Estate");
  });

  document.getElementById("btnHomeActivateComfort")?.addEventListener("click", () => {
    const cfg = cmdState.lastAutopilotConfig || {};
    const alreadyOn = Boolean(cfg.enabled) && cfg.mode === "comfort_home";
    if (!alreadyOn) {
      openComfortActivateModal();
      return;
    }
    document.getElementById("btnHomeApplyTargets")?.click();
  });

  document.querySelectorAll("#homeComfortRampBox .home-ramp-pill").forEach(btn => {
    btn.addEventListener("click", () => {
      const m = btn.dataset.rampMode || "eco";
      homeTabState.rampMode = m;
      if (m === "arrival" && !homeTabState.arrivalTargetIso) {
        const s = (typeof state !== "undefined" && state.latestSample) ? state.latestSample : null;
        const cfg = cmdState.lastAutopilotConfig || {};
        const eta = computeComfortWarmupEtaClient(
          s ? s.indoor_temp_bticino_c : null, homeTabState.targetTempC,
          s ? s.external_temp_c : 2.0, cfg.comfort_normal_max_lwt_c || 39.5,
          s ? s.dhw_storage_temp_c : null, homeTabState.dhwTempC,
          null, homeTabState.dhwEnabled, cmdState.lastWeatherForecast || null, "eco"
        );
        const chips = buildArrivalSuggestions(eta);
        if (chips.length) homeTabState.arrivalTargetIso = chips[0].iso;
      } else if (m !== "arrival") {
        homeTabState.arrivalTargetIso = null;
      }
      homeTabState.comfortEdited = true;
      homeTabState.lastComfortEditAnchor = "thermostat";
      renderHomeTab();
    });
  });
  document.getElementById("homeArrivalInput")?.addEventListener("input", (e) => {
    const val = e.target.value;
    if (val && !isNaN(new Date(val).getTime())) {
      homeTabState.arrivalTargetIso = new Date(val).toISOString();
      homeTabState.rampMode = "arrival";
      homeTabState.comfortEdited = true;
      homeTabState.lastComfortEditAnchor = "thermostat";
      renderHomeTab();
    }
  });
  document.getElementById("btnHomeStartScheduledNow")?.addEventListener("click", () => {
    requestCommandConfirm(
      "autopilot_update_comfort_targets",
      { comfort_ramp_mode: "eco", comfort_arrival_target_utc: null },
      "Avviare subito il riscaldamento verso il target (annullando l'attesa programmata)?",
      "home_comfort"
    );
  });
  document.getElementById("btnHomeCancelScheduled")?.addEventListener("click", () => {
    const cfg = cmdState.lastAutopilotConfig || {};
    const holdT = cfg.comfort_pre_arrival_hold_c != null ? Number(cfg.comfort_pre_arrival_hold_c) : null;
    if (holdT != null) {
      requestCommandConfirm(
        "autopilot_update_comfort_targets",
        { comfort_target_temp_c: holdT, comfort_ramp_mode: "eco", comfort_arrival_target_utc: null, comfort_pre_arrival_hold_c: null },
        `Annullare l'arrivo programmato e restare a ${holdT.toFixed(1)} °C?`,
        "home_comfort"
      );
    } else {
      requestCommandConfirm(
        "autopilot_update_comfort_targets",
        { comfort_ramp_mode: "eco", comfort_arrival_target_utc: null },
        "Annullare l'orario di arrivo programmato?",
        "home_comfort"
      );
    }
  });

  // Guided Comfort Modal bindings
  document.querySelectorAll("#comfortModalRampBox .home-ramp-pill").forEach(btn => {
    btn.addEventListener("click", () => {
      homeTabState.modalRampMode = btn.dataset.modalRamp || "eco";
      updateComfortModalDynamicUI();
    });
  });
  document.querySelectorAll('input[name="comfortDhwChoice"]').forEach(r => {
    r.addEventListener("change", updateComfortModalDynamicUI);
  });
  document.getElementById("comfortArrivalInput")?.addEventListener("input", updateComfortModalDynamicUI);
  document.getElementById("btnCloseComfortModal")?.addEventListener("click", closeComfortActivateModal);
  document.getElementById("btnCancelComfortModal")?.addEventListener("click", closeComfortActivateModal);
  document.getElementById("comfortActivateModal")?.addEventListener("click", (e) => {
    if (e.target.id === "comfortActivateModal") closeComfortActivateModal();
  });
  document.getElementById("btnComfortDownloadIcs")?.addEventListener("click", () => {
    const inp = document.getElementById("comfortArrivalInput");
    const arrDt = inp && inp.value ? new Date(inp.value) : getDefaultArrivalDate(null);
    downloadDhwReminderIcs(arrDt, homeTabState.dhwTempC);
    showToast("📅 Promemoria scaricato! Aprilo per aggiungerlo al Calendario.");
  });

  document.getElementById("btnConfirmComfortModal")?.addEventListener("click", async () => {
    const tC = homeTabState.targetTempC;
    const dC = homeTabState.dhwTempC;
    const choice = document.querySelector('input[name="comfortDhwChoice"]:checked')?.value || "auto";
    let dOn = false;
    let autoOnIso = null;
    const inpVal = document.getElementById("comfortArrivalInput")?.value;
    if (choice === "now") {
      dOn = true;
    } else if (choice === "auto") {
      const calc = computeAutoOnFromArrivalInput(inpVal);
      if (!calc) {
        showToast("⚠️ Scegli giorno e ora di arrivo validi.");
        return;
      }
      if (calc.isImmediate) {
        dOn = true;
      } else {
        autoOnIso = calc.autoOnUtcIso;
      }
    }
    let arrTargetIso = null;
    const rampSend = homeTabState.modalRampMode === "fast" ? "fast" : "eco";
    if (homeTabState.modalRampMode === "arrival") {
      if (!inpVal || isNaN(new Date(inpVal).getTime())) {
        showToast("⚠️ Scegli giorno e ora di arrivo validi.");
        return;
      }
      arrTargetIso = new Date(inpVal).toISOString();
    }
    closeComfortActivateModal();
    await executeCommandAction({
      command: "autopilot_activate_comfort",
      params: {
        comfort_target_temp_c: tC,
        comfort_dhw_temp_c: dC,
        comfort_dhw_enabled: dOn,
        comfort_dhw_auto_on_utc: autoOnIso,
        comfort_boost_enabled: false,
        comfort_ramp_mode: rampSend,
        comfort_arrival_target_utc: arrTargetIso,
      },
      dirtyKey: "home_comfort",
      forceCloud: false,
    });
  });

  // DHW Auto-ON Timer Modal bindings
  document.getElementById("btnHomeEditDhwTimer")?.addEventListener("click", openDhwTimerModal);
  document.getElementById("btnCloseDhwTimerModal")?.addEventListener("click", closeDhwTimerModal);
  document.getElementById("btnCancelDhwTimerModal")?.addEventListener("click", closeDhwTimerModal);
  document.getElementById("dhwTimerModal")?.addEventListener("click", (e) => {
    if (e.target.id === "dhwTimerModal") closeDhwTimerModal();
  });
  document.getElementById("dhwTimerArrivalInput")?.addEventListener("input", (e) => {
    const hint = document.getElementById("dhwTimerCalcHint");
    const calc = computeAutoOnFromArrivalInput(e.target.value);
    if (hint) {
      hint.textContent = calc
        ? (calc.isImmediate ? "⚡ Mancano meno di 2h: l'acqua partirà subito." : `⏰ Accensione automatica: ${formatShortAutoOn(calc.autoOnUtcIso)}`)
        : "";
    }
  });
  document.getElementById("btnConfirmDhwTimerModal")?.addEventListener("click", () => {
    const inpVal = document.getElementById("dhwTimerArrivalInput")?.value;
    const calc = computeAutoOnFromArrivalInput(inpVal);
    if (!calc) {
      showToast("⚠️ Scegli giorno e ora validi.");
      return;
    }
    closeDhwTimerModal();
    if (calc.isImmediate) {
      requestCommandConfirm(
        "autopilot_update_comfort_targets",
        { comfort_dhw_enabled: true, comfort_dhw_temp_c: homeTabState.dhwTempC, comfort_dhw_auto_on_utc: null },
        `Mancano meno di 2 ore all'arrivo: accendere subito l'Acqua Calda a ${homeTabState.dhwTempC} °C?`,
        "home_comfort"
      );
    } else {
      requestCommandConfirm(
        "autopilot_update_comfort_targets",
        { comfort_dhw_enabled: false, comfort_dhw_auto_on_utc: calc.autoOnUtcIso },
        `Programmare l'accensione automatica dell'Acqua Calda alle ${formatShortAutoOn(calc.autoOnUtcIso)} (2 ore prima dell'arrivo)?`,
        "home_comfort"
      );
    }
  });
  document.getElementById("btnHomeClearDhwTimer")?.addEventListener("click", () => {
    requestCommandConfirm(
      "autopilot_update_comfort_targets",
      { comfort_dhw_auto_on_utc: null },
      "Annullare il timer di accensione automatica dell'Acqua Calda?",
      "home_comfort"
    );
  });

  document.getElementById("btnHomeApplyTargets")?.addEventListener("click", () => {
    const tC = homeTabState.targetTempC;
    const dC = homeTabState.dhwTempC;
    const dOn = Boolean(homeTabState.dhwEnabled);
    const rampSend = homeTabState.rampMode === "fast" ? "fast" : "eco";
    const arrSend = homeTabState.rampMode === "arrival" ? (homeTabState.arrivalTargetIso || null) : null;
    const nEn = Boolean(homeTabState.nightSchedEnabled);
    const nMode = homeTabState.nightSchedMode === "manual" ? "manual" : "auto";
    const nT = Number(homeTabState.nightSchedTempC);
    const effNStart = nMode === "auto" ? "22:30" : (homeTabState.nightSchedStart || "22:30");
    const effNEnd = nMode === "auto" ? "06:30" : (homeTabState.nightSchedEnd || "06:30");
    if (nEn && nMode === "manual" && effNStart === effNEnd) {
      showToast("⚠️ L'orario di inizio e fine notte non possono coincidere.");
      return;
    }
    const sNightApp = (typeof state !== "undefined" && state.latestSample) ? state.latestSample : null;
    const recNightApp = computeRecommendedNightTempClient(
      tC, effNStart, effNEnd, sNightApp && sNightApp.external_temp_c != null ? Number(sNightApp.external_temp_c) : 2.0,
      cmdState.lastWeatherForecast || null
    );
    const nightLine = nEn
      ? (nMode === "auto"
        ? `\n🌙 Notte: Automatica (~${recNightApp.targetC.toFixed(1)} °C, 22:30–06:30)`
        : `\n🌙 Notte: Manuale ${nT.toFixed(1)} °C (${effNStart}–${effNEnd})`)
      : "\n🌙 Notte: Stessa del giorno";
    const acsLine = dOn ? `🚿 Acqua Calda: ACCESA (${dC} °C)` : "🚿 Acqua Calda: SPENTA";
    const rampLine = arrSend
      ? `\n🗓️ Arrivo programmato: ${fmtEtaReadyDate((Date.parse(arrSend) - Date.now()) / 3600000)}`
      : (rampSend === "fast" ? "\n⚡ Rampa: Rapida" : "");
    requestCommandConfirm(
      "autopilot_update_comfort_targets",
      {
        comfort_target_temp_c: tC,
        comfort_dhw_temp_c: dC,
        comfort_dhw_enabled: dOn,
        comfort_boost_enabled: false,
        comfort_ramp_mode: rampSend,
        comfort_arrival_target_utc: arrSend,
        comfort_night_sched_enabled: nEn,
        comfort_night_sched_mode: nMode,
        comfort_night_sched_temp_c: nT,
        comfort_night_sched_start: effNStart,
        comfort_night_sched_end: effNEnd,
      },
      `Confermare e inviare alla pompa di calore?\n\n🏠 Casa: ${tC.toFixed(1)} °C${nightLine}\n${acsLine}${rampLine}`,
      "home_comfort"
    );
  });

  const onDhwBoostClick = () => {
    requestCommandConfirm(
      "viessmann_dhw_boost",
      { active: true },
      "Avviare una carica rapida extra dell'acqua calda (per più docce di fila)?",
      null
    );
  };
  document.getElementById("btnHomeDhwBoost")?.addEventListener("click", onDhwBoostClick);
  document.getElementById("btnHomeSummerDhwBoost")?.addEventListener("click", onDhwBoostClick);

  document.getElementById("btnHomeActivateAway")?.addEventListener("click", () => {
    const vals = readAutopilotFormValues();
    requestCommandConfirm(
      "autopilot_activate_away",
      vals,
      "Attivare CASA VUOTA (ANTIGELO)?\n\nIl riscaldamento e l'acqua calda verranno portati al minimo consumo, proteggendo la casa dal gelo.",
      "home_targets"
    );
  });

  document.getElementById("btnHomeActivateSummer")?.addEventListener("click", () => {
    const dC = homeTabState.summerDhwTempC;
    const sLive = (typeof state !== "undefined" && state.latestSample) ? state.latestSample : null;
    const oatLive = (sLive && sLive.external_temp_c != null) ? Number(sLive.external_temp_c) : null;
    const coldWarning = (oatLive != null && oatLive <= 12.0)
      ? `⚠️ ATTENZIONE: fuori ci sono solo ${oatLive.toFixed(1)} °C!\n\nQuesta modalità è pensata SOLO per l'ESTATE e SPEGNE completamente il riscaldamento dei pavimenti.\nIn inverno usa invece "Acqua Calda" dentro Riscaldamento Casa.\n\nVuoi comunque attivare SOLO ACQUA CALDA (Estate) a ${dC} °C?`
      : `Attivare SOLO ACQUA CALDA (Estate)?\n\nIl riscaldamento dei pavimenti resterà spento e verrà scaldata solo l'acqua sanitaria a ${dC} °C.`;
    requestCommandConfirm(
      "autopilot_activate_summer",
      { summer_dhw_temp_c: dC },
      coldWarning,
      "home_summer"
    );
  });

  document.getElementById("btnHomeApplySummerDhw")?.addEventListener("click", () => {
    const dC = homeTabState.summerDhwTempC;
    requestCommandConfirm(
      "autopilot_update_summer_dhw",
      { summer_dhw_temp_c: dC },
      `Inviare la nuova temperatura dell'acqua alla pompa di calore?\n\n☀️ Estate — Acqua Calda: ${dC} °C`,
      "home_summer"
    );
  });

  // Toggle collapse on secondary seasonal card header (without intercepting '?')
  for (const cardId of ["cardHomeComfort", "cardHomeSummer"]) {
    const hdr = document.querySelector(`#${cardId} .home-mode-header`);
    if (hdr) {
      hdr.addEventListener("click", (ev) => {
        if (ev.target && ev.target.closest && ev.target.closest(".help-info-btn")) return;
        const card = document.getElementById(cardId);
        if (!card || !card.classList.contains("is-seasonal-secondary")) return;
        const currentlyCollapsed = card.classList.contains("is-seasonal-collapsed");
        homeTabState.collapsedManualOverride = currentlyCollapsed ? "open" : "closed";
        renderHomeTab();
      });
    }
  }
}

function isLiveDefrostActive(s, st) {
  if (!s || s.viessmann_ok === false) return false;
  if (String(s.compressor_phase || "").toLowerCase().includes("defrost")) return true;
  if (typeof window.classifyDefrostSample !== "function") return false;
  try {
    const rawList = (typeof state !== "undefined" && Array.isArray(state.samples) && state.samples.length > 0)
      ? state.samples.slice(-6)
      : [s];
    const wrapped = rawList
      .filter(x => x && x.timestamp_utc)
      .map(x => ({ ts: new Date(x.timestamp_utc).getTime(), sample: x }))
      .filter(x => !isNaN(x.ts))
      .sort((a, b) => a.ts - b.ts);
    if (!wrapped.length) return false;
    return Boolean(window.classifyDefrostSample(wrapped, wrapped.length - 1, null));
  } catch (e) {
    return false;
  }
}

function buildParentLiveStats(s, compOn, gfOn) {
  let pElecKw = 0.0;
  if (s && typeof window.estimateSamplePower === "function") {
    const pwr = window.estimateSamplePower(s);
    if (pwr && typeof pwr.pElecKw === "number") pElecKw = pwr.pElecKw;
  } else if (compOn) {
    const mod = Number((s && s.compressor_modulation_percent) || 45);
    pElecKw = 0.1 + 2.8 * (mod / 100.0);
  } else if (gfOn) {
    pElecKw = 0.05;
  }
  const kwTxt = !compOn
    ? (gfOn ? "0.05 kW (quasi zero)" : "0.0 kW")
    : `${pElecKw.toFixed(2)} kW`;

  const rawWater = (s && s.buffer_temp_c != null)
    ? Number(s.buffer_temp_c)
    : ((s && s.pdc_supply_temp_c != null) ? Number(s.pdc_supply_temp_c) : null);
  const waterTxt = rawWater != null ? `${rawWater.toFixed(1)} °C` : "-- °C";
  const circTxt = gfOn ? "In circolo" : "Ferma";

  return [
    { icon: "⚡", label: "Consumo ora", value: kwTxt, tone: compOn ? "warm" : "good" },
    { icon: "🌡️", label: "Acqua pavimenti", value: waterTxt, tone: (rawWater != null && rawWater >= 26) ? "warm" : "cool" },
    { icon: "🔄", label: "Pompa pavimenti", value: circTxt, tone: gfOn ? "good" : "muted" },
  ];
}

function buildLivePhaseTechDetailHtml(cfg, st, s) {
  const esc = (v) => String(v == null ? "--" : v)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
  const num = (v, dec = 1, unit = "") => (v != null && Number.isFinite(Number(v)))
    ? `${Number(v).toFixed(dec)}${unit}`
    : "--";

  const sp = (st && st.comfort_smart_plan) || {};
  const enabled = Boolean(cfg && cfg.enabled);
  const mode = enabled ? String((cfg && cfg.mode) || (st && st.active_mode_profile) || "away_antifrost") : "manual";
  const cPh = String((st && st.comfort_phase) || "MAINTAIN");
  const cPhMap = {
    PREHEAT_NORMAL: sp.ramp_mode_active === "fast" ? "Rampa Rapida (fino 39.5°C)" : "Rampa Ottimizzata (anti-defrost)",
    APPROACH: "Avvicinamento OAT-aware",
    MAINTAIN: "Mantenimento Continuo",
    OVERHEAT_PAUSE: "Pausa Solare (Preserva Puffer)",
    NIGHT_SETBACK_PAUSE: "Pausa Notturna Personalizzata",
    LOW_LOAD_PAUSE: "Pausa Notturna Basso Carico (01:30–10:00)",
    SCHEDULED_WAIT: "Attesa Arrivo Programmato",
  };
  const regMap = {
    night_custom: "🌙 Fascia Notturna Custom",
    night_optimum_start: "🌅 Anticipo Intelligente (Optimum Start)",
    night_eco: "🌙 Eco Notte pieno",
    night_eco_mild: "🌙 Eco Notte dolce (nuvoloso)",
    night_eco_wakeup: "🌅 Risveglio dolce (uscita Eco Notte)",
    night_cold_bypass: "❄️ Bypass Gelo (target pieno)",
    day_preheat: "☀️ Pre-carica diurna (Thermal Shift)",
    normal: "⚖️ Standard",
  };
  const regKey = String(sp.regime || "normal");
  const regLabel = regMap[regKey] || regKey;

  const baseTgt = sp.base_target_c != null ? Number(sp.base_target_c) : (cfg && cfg.comfort_target_temp_c != null ? Number(cfg.comfort_target_temp_c) : null);
  const effTgt = sp.effective_target_c != null ? Number(sp.effective_target_c) : baseTgt;
  const offC = sp.offset_c != null ? Number(sp.offset_c) : 0;
  const offTxt = offC !== 0 ? ` (${offC > 0 ? "+" : ""}${offC.toFixed(1)} °C)` : "";
  const tgtCompare = (mode === "comfort_home" && baseTgt != null)
    ? `${baseTgt.toFixed(1)} °C → ${effTgt != null ? effTgt.toFixed(1) : baseTgt.toFixed(1)} °C${offTxt}`
    : (mode === "away_antifrost" ? `${cfg && cfg.t_min_c != null ? cfg.t_min_c : 7.5}–${cfg && cfg.t_max_c != null ? cfg.t_max_c : 8.8} °C` : "--");

  const tIn = s && s.indoor_temp_bticino_c != null ? num(s.indoor_temp_bticino_c, 1, " °C") : "--";
  const slopeFastVal = sp.slope_fast_c_per_h != null ? Number(sp.slope_fast_c_per_h) : (st && st.indoor_slope_c_per_h != null ? Number(st.indoor_slope_c_per_h) : null);
  const slopeH = slopeFastVal != null
    ? `${slopeFastVal >= 0 ? "+" : ""}${slopeFastVal.toFixed(2)} °C/h`
    : "--";

  const tgtLwt = (st && st.comfort_target_lwt_c != null) ? st.comfort_target_lwt_c : (s && s.target_supply_temp_c);
  const shiftVal = (s && s.heating_curve_shift != null) ? Number(s.heating_curve_shift) : (st && st.calculated_curve_shift != null ? Number(st.calculated_curve_shift) : null);
  const trimVal = (st && st.comfort_trim_k != null) ? Number(st.comfort_trim_k) : null;
  const silentGuard = sp.silent_trim_guard ? " · 🛡️ Silent Guard" : "";
  const curveTxt = `${num(tgtLwt, 1, " °C")} · Shift ${shiftVal != null ? (shiftVal >= 0 ? `+${shiftVal}` : shiftVal) : "--"} · Trim ${trimVal != null ? (trimVal >= 0 ? `+${trimVal}K` : `${trimVal}K`) : "--"}${silentGuard}`;

  const lwt = s && s.pdc_supply_temp_c != null ? num(s.pdc_supply_temp_c, 1, "°") : "--";
  const ewt = s && s.pdc_return_temp_c != null ? num(s.pdc_return_temp_c, 1, "°") : "--";
  const buf = s && s.buffer_temp_c != null ? num(s.buffer_temp_c, 1, " °C") : "--";
  const mod = s && s.compressor_modulation_percent != null ? `${Math.round(Number(s.compressor_modulation_percent))}%` : "--";

  let pwrTxt = "--";
  if (s && typeof window.estimateSamplePower === "function") {
    const pwr = window.estimateSamplePower(s);
    if (pwr && Number.isFinite(pwr.pElecKw)) {
      const copTxt = (!pwr.isDefrost && pwr.cop > 0) ? ` · COP ${pwr.cop.toFixed(2)}` : (pwr.isDefrost ? " · Defrost" : "");
      pwrTxt = `${pwr.pElecKw.toFixed(2)} kWₑ${copTxt}`;
    }
  }

  const oatNow = s && s.external_temp_c != null ? num(s.external_temp_c, 1, " °C") : "--";
  const next2hOat = sp.next_2h_oat_c != null ? `${Number(sp.next_2h_oat_c).toFixed(1)} °C` : "--";
  const nextMaxOat = sp.next_day_max_oat_c != null ? `${Number(sp.next_day_max_oat_c).toFixed(1)} °C` : "--";
  const nextMaxSol = sp.next_day_max_solar_wm2 != null ? `${Math.round(Number(sp.next_day_max_solar_wm2))} W/m²` : "--";
  const nightMinOat = sp.upcoming_night_min_oat_c != null ? `${Number(sp.upcoming_night_min_oat_c).toFixed(1)} °C` : "--";
  const wxTxt = `Ora ${oatNow} · +2h ${next2hOat} · Notte ${nightMinOat} · Domani max ${nextMaxOat} / ${nextMaxSol}`;
  const showPausePred = (mode === "comfort_home" && cPh === "OVERHEAT_PAUSE" && sp.pause_t_proj_c != null);
  const pausePredTxt = showPausePred
    ? `T_proj ${Number(sp.pause_t_proj_c).toFixed(2)} °C (anticipo ${sp.pause_lead_h != null ? Number(sp.pause_lead_h).toFixed(2) : "--"} h)`
    : "";

  const dhwPre = sp.dhw_pre_evening_active || (st && st.comfort_dhw_pre_evening_active);
  const baseDhwC = (cfg && cfg.comfort_dhw_temp_c != null) ? Math.round(Number(cfg.comfort_dhw_temp_c)) : 45;
  const preEvTgtC = Math.min(50, baseDhwC + 2);
  const dhwStatTxt = dhwPre
    ? `🔥 Pre-carica pre-sera attiva (${preEvTgtC} °C)`
    : (cfg && cfg.comfort_dhw_enabled ? `ON ${baseDhwC} °C (auto pre-sera ${cfg.comfort_dhw_pre_evening_enabled !== false ? "ON" : "OFF"})` : "Spenta");

  const hasArrival = Boolean(mode === "comfort_home" && sp.arrival_target_utc);
  const arrTargetLbl = hasArrival ? formatShortAutoOn(sp.arrival_target_utc) : "";
  const arrStartIso = sp.scheduled_start_est_utc || (st && st.comfort_scheduled_start_est_utc);
  const arrStartLbl = arrStartIso ? ` · avvio ~${formatShortAutoOn(arrStartIso)}` : "";
  const arrRowTxt = hasArrival ? `${arrTargetLbl}${arrStartLbl}` : "";

  const hasNightSched = Boolean(mode === "comfort_home" && sp.night_sched_enabled);
  const nightModeLbl = sp.night_sched_mode === "manual" ? "Manuale" : "Automatica";
  const nightStartDisp = sp.night_sched_mode === "manual" ? (sp.night_sched_start || "22:30") : "22:30";
  const nightEndDisp = sp.night_sched_mode === "manual" ? (sp.night_sched_end || "06:30") : "06:30";
  const nightStateLbl = sp.night_sched_bypassed_freeze
    ? "sospesa per gelo intenso"
    : (sp.night_optimum_start_active
      ? `anticipo intelligente (-${sp.night_optimum_start_lead_min || 0}m)`
      : (sp.night_sched_bypassed_warmup ? "sospesa per risalita da freddo" : (sp.night_sched_active ? "ATTIVA ora" : "in attesa")));
  const nightSchedRowTxt = hasNightSched
    ? `${nightModeLbl} ${Number(sp.night_sched_temp_c != null ? sp.night_sched_temp_c : 17.0).toFixed(1)} °C (${nightStartDisp}–${nightEndDisp}) · ${nightStateLbl}`
    : "";

  const reasonStr = sp.reason || (st && st.last_action_reason) || "Nessuna nota operativa.";

  return `
    <div class="help-tech-detail-box">
      <div class="help-tech-head">🔍 Logica Autopilota in Tempo Reale</div>
      <div class="help-tech-grid">
        ${mode === "comfort_home" ? `<div class="help-tech-row"><span>Fase / Strategia</span><strong>${esc(cPhMap[cPh] || cPh)} · ${esc(regLabel)}</strong></div>` : ""}
        <div class="help-tech-row"><span>Obiettivo Casa</span><strong>${esc(tgtCompare)} (ora ${esc(tIn)}, ${esc(slopeH)})</strong></div>
        ${hasNightSched ? `<div class="help-tech-row"><span>Fascia Notturna</span><strong>${esc(nightSchedRowTxt)}</strong></div>` : ""}
        <div class="help-tech-row"><span>Curva &amp; Trim</span><strong>${esc(curveTxt)}</strong></div>
        <div class="help-tech-row"><span>Acqua &amp; Puffer</span><strong>Mandata ${esc(lwt)} / Rit. ${esc(ewt)} · Puffer ${esc(buf)} · Mod ${esc(mod)}</strong></div>
        <div class="help-tech-row"><span>Assorb. Reale (Gewiss)</span><strong>${esc(pwrTxt)}</strong></div>
        <div class="help-tech-row"><span>Meteo Predittivo</span><strong>${esc(wxTxt)}</strong></div>
        ${hasArrival ? `<div class="help-tech-row"><span>Arrivo Programmato</span><strong>${esc(arrRowTxt)}</strong></div>` : ""}
        ${showPausePred ? `<div class="help-tech-row"><span>Proiezione Riavvio</span><strong>${esc(pausePredTxt)}</strong></div>` : ""}
        ${mode === "comfort_home" ? `<div class="help-tech-row"><span>Acqua Calda</span><strong>${esc(dhwStatTxt)}</strong></div>` : ""}
      </div>
      <div class="help-tech-reason">💬 ${esc(reasonStr)}</div>
    </div>
  `;
}

function computeParentFriendlyLivePhase(cfg, st, s) {
  const enabled = Boolean(cfg && cfg.enabled);
  const mode = enabled ? String(cfg.mode || (st && st.active_mode_profile) || "away_antifrost") : "manual";
  const compOn = Boolean(s && Number(s.compressor_active) > 0);
  const gfOn = Boolean(s && Number(s.grundfos_pump_active) > 0);
  const modPct = (s && s.compressor_modulation_percent != null) ? Math.round(Number(s.compressor_modulation_percent)) : null;
  const dhwCharging = typeof window.isDhwChargingSampleJs === "function" ? window.isDhwChargingSampleJs(s) : Boolean(s && s.dhw_charging_active);
  const legStatus = String((st && st.legionella_status) || "idle");
  const isLegLive = legStatus === "running" || Boolean(s && s.dhw_onetime_charge_active && s.dhw_temp2_setpoint_c != null && Number(s.dhw_temp2_setpoint_c) >= 59.0);
  const dhwTempTxt = (s && s.dhw_storage_temp_c != null) ? `${Math.round(Number(s.dhw_storage_temp_c))} °C` : "-- °C";
  const tInNum = (s && s.indoor_temp_bticino_c != null) ? Number(s.indoor_temp_bticino_c) : null;
  const tInTxt = tInNum != null ? `${tInNum.toFixed(1)} °C` : "-- °C";
  const waterNum = (s && s.buffer_temp_c != null)
    ? Number(s.buffer_temp_c)
    : ((s && s.pdc_supply_temp_c != null) ? Number(s.pdc_supply_temp_c) : null);
  const waterTxt = waterNum != null ? `${waterNum.toFixed(1)} °C` : "-- °C";
  const waterShort = waterNum != null ? `${Math.round(waterNum)} °C` : "-- °C";
  const tgtWater = (s && s.target_supply_temp_c != null)
    ? Number(s.target_supply_temp_c)
    : ((st && st.comfort_target_lwt_c != null) ? Number(st.comfort_target_lwt_c) : null);
  const restartWaterTxt = tgtWater != null ? `${Math.max(20.0, tgtWater - 5.0).toFixed(1)} °C` : "~25.5 °C";
  const liveStats = buildParentLiveStats(s, compOn, gfOn);
  const detailHtml = buildLivePhaseTechDetailHtml(cfg, st, s);
  const smartPlan = (st && st.comfort_smart_plan) || {};
  const dhwPreEv = Boolean(smartPlan.dhw_pre_evening_active || (st && st.comfort_dhw_pre_evening_active));

  const isSingleGlitch = Boolean(s && s._singleViessGlitch);
  if (isSingleGlitch) {
    // Allow real operational phase to render using merged prev ViCare + live BTicino sample
  } else if (!s || s.viessmann_ok === false || (st && st.comm_status === "offline")) {
    return {
      cls: "is-offline",
      shortText: "📡 In attesa segnale dalla casa",
      helpEntry: {
        title: "📡 Segnale momentaneamente assente",
        what: "In questo momento l'impianto non ha ancora risposto all'ultimo aggiornamento (o il router in montagna è spento/offline).",
        impact: "La pompa di calore continua comunque a lavorare in sicurezza con l'ultimo comando salvato.",
        tip: "Controlla i grafici tra qualche minuto o usa il pulsante 🔄 in alto a destra.",
        liveStats,
        detailHtml,
      },
    };
  }

  if (isLegLive) {
    const allowedH = [23, 0, 1, 2, 3];
    const rawNh = cfg && cfg.legionella_night_hour != null ? Number(cfg.legionella_night_hour) : 3;
    const nightH = String(allowedH.includes(rawNh) ? rawNh : 3).padStart(2, "0");
    return {
      cls: "is-legionella",
      shortText: `🦠 Pulizia igienica acqua (60 °C) · ora ${dhwTempTxt}`,
      helpEntry: {
        title: "🦠 Ciclo Antilegionella in corso (60 °C)",
        what: `Il sistema sta portando il serbatoio dell'acqua calda a 60 °C (ora è a ${dhwTempTxt}) nella fascia notturna Silent + L1 (chiusura entro le 05:40).`,
        impact: "Durante questo ciclo (~45–90 min) il riscaldamento dei pavimenti attende un attimo, poi riprende da solo.",
        tip: `Se preferisci scaldare subito i pavimenti e spostare la pulizia al prossimo slot notturno, premi «Rimanda a stanotte (${nightH}:00)».`,
        liveStats,
        detailHtml,
      },
    };
  }

  if (isLiveDefrostActive(s, st) && compOn) {
    return {
      cls: "is-defrost",
      shortText: "❄️ Sbrinamento unità esterna in corso (~5 min)",
      helpEntry: {
        title: "❄️ Sbrinamento automatico",
        what: "L'unità esterna sta sciogliendo la brina accumulata con il freddo.",
        impact: "È un'operazione automatica e brevissima (5–8 minuti), dopodiché torna subito a scaldare casa.",
        tip: "Non serve fare nulla.",
        liveStats,
        detailHtml,
      },
    };
  }

  if (dhwCharging) {
    const preEvDhwT = Math.min(50, (cfg && cfg.comfort_dhw_temp_c != null ? Math.round(Number(cfg.comfort_dhw_temp_c)) : 45) + 2);
    return {
      cls: "is-dhw",
      shortText: dhwPreEv
        ? `🚿 Pre-carica acqua calda pre-sera (ora ${dhwTempTxt})`
        : `🚿 Sta scaldando l'acqua delle docce (ora ${dhwTempTxt})`,
      helpEntry: {
        title: dhwPreEv ? "🚿 Pre-carica Acqua Calda pre-sera" : "🚿 Acqua Calda in preparazione",
        what: dhwPreEv
          ? `Approfittiamo dell'aria ancora mite del pomeriggio per riempire il serbatoio (${dhwTempTxt} → ${preEvDhwT} °C) prima delle docce e cucina della sera.`
          : `Il sistema sta scaldando l'acqua per le docce (attualmente a ${dhwTempTxt}).`,
        impact: dhwPreEv
          ? "La sera così il motore si concentra sui consumi bassi senza sovraccaricare il contatore con forno e induzione."
          : "Finché scalda l'acqua sanitaria, i pavimenti aspettano qualche minuto; appena è pronta riprende subito.",
        tip: "Se avete bisogno d'acqua calda subito, conviene lasciar finire il ciclo.",
        liveStats,
        detailHtml,
      },
    };
  }

  if (mode === "comfort_home") {
    const baseCT = cfg.comfort_target_temp_c != null ? Number(cfg.comfort_target_temp_c) : 21.0;
    const cT = smartPlan.effective_target_c != null ? Number(smartPlan.effective_target_c) : baseCT;
    const reg = String(smartPlan.regime || "normal");
    const cPh = String((st && st.comfort_phase) || "MAINTAIN");
    if (cPh === "SCHEDULED_WAIT") {
      const startIso = (st && st.comfort_scheduled_start_est_utc) || smartPlan.scheduled_start_est_utc;
      const startTxt = startIso ? formatShortAutoOn(startIso) : "momento ideale";
      return {
        cls: "is-idle",
        shortText: `🗓️ Attesa intelligente · Rampa parte ~${startTxt}`,
        helpEntry: {
          title: "🗓️ Arrivo Programmato (Attesa Intelligente)",
          what: `Il riscaldamento è pronto e attende il momento migliore per arrivare a ${baseCT.toFixed(1)} °C in tempo per il vostro arrivo.`,
          impact: `Avvio stimato intorno a ${startTxt}: si evita di scaldare la casa troppo presto risparmiando corrente.`,
          tip: "Se anticipate il viaggio, puoi premere «Avvia subito» sotto la temperatura.",
          liveStats,
          detailHtml,
        },
      };
    }
    if (cPh === "NIGHT_SETBACK_PAUSE") {
      const isManN = String(smartPlan.night_sched_mode || cfg.comfort_night_sched_mode || "auto").toLowerCase() === "manual";
      const nStart = isManN ? (smartPlan.night_sched_start || cfg.comfort_night_sched_start || "22:30") : "22:30";
      const nEnd = isManN ? (smartPlan.night_sched_end || cfg.comfort_night_sched_end || "06:30") : "06:30";
      const txt = gfOn
        ? `🌙 Notte: scarica calore residuo (${tInTxt} / ${cT.toFixed(1)} °C)`
        : `🌙 Pausa notturna: PdC spenta (${tInTxt} / ${cT.toFixed(1)} °C)`;
      return {
        cls: "is-pause-circ",
        shortText: txt,
        helpEntry: {
          title: `🌙 Pausa Notturna (${nStart}–${nEnd})`,
          what: `La casa è a ${tInTxt} (sopra la soglia notturna ${cT.toFixed(1)} °C): la pompa di calore è spenta così il pavimento si rinfresca e si evitano sbrinamenti notturni.`,
          impact: gfOn
            ? `La pompa dei pavimenti sta smaltendo gli ultimi gradi residui nel puffer (${waterTxt}) e si fermerà a breve.`
            : "Motore e pompa pavimenti sono fermi (consumo quasi zero). Se fuori fa molto freddo e casa scende a " + cT.toFixed(1) + " °C, riaccenderà da sola dolcemente.",
          tip: `Alle ${nEnd} tornerà automaticamente verso ${baseCT.toFixed(1)} °C.`,
          liveStats,
          detailHtml,
        },
      };
    }
    if (cPh === "LOW_LOAD_PAUSE") {
      return {
        cls: "is-pause-circ",
        shortText: `🌙 Pausa notturna risparmio (${tInTxt} / ${baseCT.toFixed(1)} °C)`,
        helpEntry: {
          title: "🌙 Pausa Notturna Basso Carico (01:30–10:00)",
          what: `Con obiettivo basso (${baseCT.toFixed(1)} °C) e aria esterna sopra lo zero, la pompa fa una pausa programmata tra le 01:30 e le 10:00 per evitare marcia al minimo poco conveniente.`,
          impact: "Sfrutta l'inerzia termica della casa di notte e riparte automaticamente alle 10:00 nelle ore più miti con rendimento migliore.",
          tip: "Se fuori gela o casa scende troppo, la pausa si interrompe da sola in sicurezza.",
          liveStats,
          detailHtml,
        },
      };
    }
    if (cPh === "OVERHEAT_PAUSE") {
      const dhwTag = cfg.comfort_dhw_enabled ? "acqua calda attiva" : "riscaldamento in pausa";
      const txt = gfOn
        ? `☀️ Pausa solare: usa calore nei pavimenti (${tInTxt} / ${baseCT.toFixed(1)} °C)`
        : `☀️ Pausa solare attiva (${tInTxt} / ${baseCT.toFixed(1)} °C · ${dhwTag})`;
      return {
        cls: "is-pause-circ",
        shortText: txt,
        helpEntry: {
          title: "☀️ Pausa Solare Attiva",
          what: `Il sole o il tepore in casa hanno già portato la stanza a ${tInTxt} (sopra l'obiettivo ${baseCT.toFixed(1)} °C). Il riscaldamento si è messo in pausa.`,
          impact: gfOn
            ? `La pompa dei pavimenti sta distribuendo gli ultimi gradi di acqua tiepida (${waterTxt}) e si fermerà presto per conservare calore nel puffer.`
            : "Motore principale e pompa dei pavimenti sono fermi (zero sprechi). L'acqua per le docce resta attiva se spuntata.",
          tip: "Appena la stanza o il puffer scendono sotto soglia, ripartirà tutto in automatico.",
          liveStats,
          detailHtml,
        },
      };
    }
    if (compOn) {
      const atOrNearTarget = tInNum != null && tInNum >= cT - 0.15;
      const powerHint = modPct != null ? ` (${modPct}%)` : "";
      let lbl = atOrNearTarget
        ? `🔥 Riscaldamento acceso${powerHint} · Mantiene ${cT.toFixed(1)}\u00A0°C`
        : `🔥 Riscaldamento acceso${powerHint} · Scalda verso ${cT.toFixed(1)}\u00A0°C`;
      let whatTxt = `Casa ora è a ${tInTxt} e la pompa di calore sta lavorando con acqua ai pavimenti a ${waterTxt} per portarla e mantenerla a ${cT.toFixed(1)} °C.`;
      let impactTxt = "La resistenza elettrica resta spenta: il motore regola la potenza dolcemente al minimo necessario per consumare poco.";
      if (reg === "night_custom") {
        const isManNC = String(smartPlan.night_sched_mode || cfg.comfort_night_sched_mode || "auto").toLowerCase() === "manual";
        const ncStart = isManNC ? (smartPlan.night_sched_start || "22:30") : "22:30";
        const ncEnd = isManNC ? (smartPlan.night_sched_end || "06:30") : "06:30";
        lbl = `🌙 Riduzione notturna${powerHint} · Mantiene ${cT.toFixed(1)}\u00A0°C`;
        whatTxt = `È attiva la riduzione notturna (${ncStart}–${ncEnd}): casa mantiene dolcemente ${cT.toFixed(1)} °C invece di ${baseCT.toFixed(1)} °C.`;
        impactTxt = "Si spegne automaticamente se la casa torna sopra soglia e riparte da sola verso la temperatura giorno a fine fascia.";
      } else if (reg === "night_optimum_start" || smartPlan.night_optimum_start_active) {
        lbl = `🌅 Anticipo risveglio${powerHint} · Preriscalda verso ${baseCT.toFixed(1)}\u00A0°C`;
        whatTxt = `L'anticipo intelligente (Optimum Start) ha avviato il riscaldamento dolcemente prima della fine fascia (06:30) in base a calo, meteo e acqua calda.`;
        impactTxt = "Scalda il massetto con rampa dolce anti-defrost così al risveglio trovi il pavimento già tiepido senza picchi all'88%.";
      } else if (reg === "night_eco" || reg === "night_eco_mild") {
        lbl = `🌙 Eco Notte${powerHint} · Riposo dolce ${cT.toFixed(1)} °C`;
        whatTxt = `È notte (casa ora a ${tInTxt}): invece di spingere forte al freddo per i ${baseCT.toFixed(1)} °C, manteniamo un tepore dolce da riposo a ${cT.toFixed(1)} °C.`;
        impactTxt = "Consumi elettrici e sbrinamenti notturni calano molto, e al mattino torna da solo a regime.";
      } else if (reg === "day_preheat") {
        lbl = `☀️ Pre-carica diurna${powerHint} · Accumula (${cT.toFixed(1)} °C)`;
        whatTxt = `Con il sole e l'aria mite del pomeriggio accumuliamo dolcemente un piccolo anticipo di calore nei pavimenti (${cT.toFixed(1)} °C anziché ${baseCT.toFixed(1)} °C).`;
        impactTxt = "La sera così la pompa lavorerà al minimo lasciando tutta la potenza libera per cucina, forno e docce.";
      } else if (reg === "night_cold_bypass") {
        lbl = `❄️ Notte molto fredda${powerHint} · Mantiene ${baseCT.toFixed(1)} °C`;
        whatTxt = `Le previsioni indicano freddo intenso: il risparmio notturno si disattiva da solo per tenere casa al pieno (${baseCT.toFixed(1)} °C) senza buchi al mattino.`;
      }
      return {
        cls: "is-heating",
        shortText: lbl,
        helpEntry: {
          title: (reg === "night_eco" || reg === "night_eco_mild")
            ? "🌙 Eco Notte Attivo"
            : (reg === "day_preheat" ? "☀️ Pre-carica Diurna nei Pavimenti" : "🔥 Riscaldamento Casa acceso"),
          what: whatTxt,
          impact: impactTxt,
          tip: "I pavimenti radianti conservano il calore per molte ore: sotto trovi i dati tecnici completi in tempo reale.",
          liveStats,
          detailHtml,
        },
      };
    }
    if (gfOn) {
      return {
        cls: "is-pause-circ",
        shortText: `💧 In pausa risparmio · Calore nei pavimenti (${waterShort})`,
        helpEntry: {
          title: "💧 Riscaldamento in pausa risparmio",
          what: `Il motore principale è momentaneamente fermo per risparmiare corrente, mentre la pompa dei pavimenti continua a far circolare l'acqua calda accumulata (${waterTxt}).`,
          impact: `Consumo elettrico quasi a zero. Ripartirà da solo quando l'acqua nei pavimenti scenderà sotto circa ${restartWaterTxt} (oppure prima se la stanza si raffredda).`,
          tip: "Queste pause durante il giorno sono volute e sane: sfruttano il calore già prodotto evitando sprechi e accensioni frequenti.",
          liveStats,
          detailHtml,
        },
      };
    }
    return {
      cls: "is-idle",
      shortText: `⏸️ Impianto a riposo · Casa a ${tInTxt}`,
      helpEntry: {
        title: "⏸️ Riscaldamento in riposo",
        what: `Il controllo automatico è attivo (obiettivo ${cT.toFixed(1)} °C, casa ora a ${tInTxt}). In questo momento motore e pompa dei pavimenti sono fermi.`,
        impact: "Consumo elettrico fermo al minimo mentre i pavimenti rilasciano il calore già accumulato.",
        tip: "Appena la stanza o i pavimenti si raffredderanno leggermente, ripartirà tutto in automatico.",
        liveStats,
        detailHtml,
      },
    };
  }

  if (mode === "away_antifrost") {
    const apSt = String((st && st.state) || "IDLE");
    if (apSt === "HEATING_SYNC" || compOn) {
      return {
        cls: "is-heating",
        shortText: `🛡️ Ciclo antigelo nelle ore miti (${tInTxt})`,
        helpEntry: {
          title: "🛡️ Ciclo Antigelo in corso",
          what: `La casa è in modalità Casa Vuota (${tInTxt}) e sta facendo un ciclo controllato nelle ore più miti per proteggere casa e pavimenti.`,
          impact: "Evita consumi costosi di notte e tiene al sicuro tubazioni e pavimento dal gelo.",
          tip: "A fine ciclo recupererà il calore residuo e tornerà a riposo.",
          liveStats,
          detailHtml,
        },
      };
    }
    if (apSt === "PUFFER_DRAIN" || gfOn) {
      return {
        cls: "is-pause-circ",
        shortText: `💧 Scarico calore residuo nei pavimenti (${waterShort})`,
        helpEntry: {
          title: "💧 Recupero calore nei pavimenti",
          what: "Il motore principale si è spento e l'acqua tiepida rimasta viene spinta nei pavimenti prima della sosta.",
          impact: "Recupera calore già prodotto senza consumare corrente.",
          tip: "Durerà circa 35 minuti.",
          liveStats,
          detailHtml,
        },
      };
    }
    return {
      cls: "is-idle",
      shortText: `Casa Vuota a riposo (${tInTxt} — protetta dal gelo)`,
      helpEntry: {
        title: "🟢 Casa Vuota — Monitoraggio attivo",
        what: `La casa è a ${tInTxt}, sopra la soglia di sicurezza antigelo. L'impianto è fermo a consumo quasi zero.`,
        impact: "Massimo risparmio mentre nessuno è in casa.",
        tip: "Quando vuoi partire per la montagna, premi «Accendi Riscaldamento» prima del viaggio.",
        liveStats,
        detailHtml,
      },
    };
  }

  if (mode === "summer_dhw") {
    return {
      cls: "is-idle",
      shortText: `☀️ Modalità Estate: riscaldamento spento · Acqua ${dhwTempTxt}`,
      helpEntry: {
        title: "☀️ Estate: Solo Acqua Calda",
        what: "Il riscaldamento dei pavimenti è spento e viene scaldata solo l'acqua sanitaria quando serve.",
        impact: "Consumo minimo per le sole docce e rubinetti.",
        tip: "Tocca i pulsanti sotto se vuoi cambiare la temperatura dell'acqua.",
        liveStats,
        detailHtml,
      },
    };
  }

  return {
    cls: compOn ? "is-heating" : (gfOn ? "is-pause-circ" : "is-idle"),
    shortText: compOn
      ? `⚙️ Controllo manuale: Riscaldamento acceso (${tInTxt})`
      : (gfOn ? `⚙️ Controllo manuale: Circolazione pavimenti (${tInTxt})` : `⏸️ Controllo manuale: Impianto fermo (${tInTxt})`),
    helpEntry: {
      title: "⚙️ Modalità Manuale attiva",
      what: `Il controllo automatico è spento: la casa segue le ultime impostazioni manuali (${tInTxt}).`,
      impact: "Nessuna variazione automatica finché non scegli uno dei pulsanti qui sotto.",
      tip: "Usa «Accendi Riscaldamento» quando sei in casa oppure «Casa Vuota» quando vai via.",
      liveStats,
      detailHtml,
    },
  };
}

function computeRecommendedNightTempClient(baseTargetC, startHhmm, endHhmm, oatC, weatherForecast) {
  const baseR = Math.round(Number(baseTargetC || 18.0) * 10) / 10;
  const sm = hhmmToMinutes(startHhmm || "22:30");
  const em = hhmmToMinutes(endHhmm || "06:30");
  let wH = 10.0;
  if (sm !== em) {
    wH = sm > em ? ((1440 - sm) + em) / 60.0 : (em - sm) / 60.0;
  }
  wH = Math.max(1.0, Math.min(16.0, wH));

  let nightMin = null;
  let nextDayMax = null;
  let nextDaySolar = null;
  const hourly = (weatherForecast && Array.isArray(weatherForecast.hourly)) ? weatherForecast.hourly : [];
  if (hourly.length >= 6) {
    const nowMs = Date.now();
    const bias = Number((weatherForecast.calibration && weatherForecast.calibration.oat_bias_c) || 0);
    const nTemps = [];
    const dTemps = [];
    const dSols = [];
    for (const rec of hourly) {
      if (!rec) continue;
      const rawT = rec.temp_raw_c != null ? rec.temp_raw_c : rec.temp_c;
      if (rawT == null || !rec.time_local) continue;
      const dt = new Date(rec.time_local);
      if (isNaN(dt.getTime())) continue;
      const diffH = (dt.getTime() - nowMs) / 3600000.0;
      const tCorr = Number(rawT) + bias;
      const hr = dt.getHours();
      if (diffH >= -1.0 && diffH <= 18.0 && (hr >= 20 || hr <= 7)) nTemps.push(tCorr);
      if (diffH >= -1.0 && diffH <= 24.0 && hr >= 9 && hr <= 17) {
        dTemps.push(tCorr);
        dSols.push(Number(rec.solar_wm2 || 0));
      }
    }
    if (nTemps.length) nightMin = Math.min(...nTemps);
    if (dTemps.length) nextDayMax = Math.max(...dTemps);
    if (dSols.length) nextDaySolar = Math.max(...dSols);
  }

  const nMinEff = nightMin != null ? nightMin : Number(oatC != null ? oatC : 2.0);
  const oatAvgNight = nMinEff + 1.0;
  const estDrop = (0.191 / 24.0) * Math.max(2.0, baseR - oatAvgNight) * wH;

  if (nMinEff <= -4.0 || Number(oatC != null ? oatC : 2.0) <= -4.0 || (nextDayMax != null && nextDayMax < 2.5)) {
    const coldRef = Math.min(nMinEff, Number(oatC != null ? oatC : 2.0));
    const maxPart = nextDayMax != null ? `, max dom. ${nextDayMax >= 0 ? "+" : ""}${nextDayMax.toFixed(1)}°C` : "";
    return {
      targetC: baseR,
      deltaC: 0.0,
      estDropC: Math.round(estDrop * 100) / 100,
      bypassedFreeze: true,
      reason: `❄️ Gelo o giornata rigida (min ${coldRef.toFixed(1)}°C${maxPart}): pausa notturna sospesa per evitare defrost e proteggere massetto/tubi.`,
    };
  }

  const dayMildOrSunny = (nextDayMax != null && nextDayMax >= 4.0) || (nextDaySolar != null && nextDaySolar >= 150.0);
  const coldCaution = nMinEff <= -2.0 || (nextDayMax != null && nextDayMax < 4.0);
  let delta = 1.0;
  if (!(baseR <= 15.5 || coldCaution) && dayMildOrSunny && estDrop >= 1.15) {
    delta = 1.5;
  }
  const recT = Math.max(10.0, Math.round((baseR - delta) * 2) / 2);
  const actualDelta = Math.round((baseR - recT) * 10) / 10;
  const reason = actualDelta >= 1.5
    ? `✨ Domani c'è sole o aria più mite: scende di ${actualDelta.toFixed(1)} °C senza fatica al risveglio.`
    : `✨ Scende di ${actualDelta.toFixed(1)} °C con dolcezza e riparte morbida la mattina.`;
  return {
    targetC: recT,
    deltaC: actualDelta,
    estDropC: Math.round(estDrop * 100) / 100,
    bypassedFreeze: false,
    reason,
  };
}
window.computeRecommendedNightTempClient = computeRecommendedNightTempClient;

function renderHomeTab() {
  const cfg = cmdState.lastAutopilotConfig || {};
  const st = cmdState.lastAutopilotState || {};
  const rawS = (typeof state !== "undefined" && state.latestSample) ? state.latestSample : null;
  const s = (typeof window !== "undefined" && typeof window.resolveLiveDisplaySample === "function" && typeof state !== "undefined" && Array.isArray(state.samples) && state.samples.length)
    ? (window.resolveLiveDisplaySample(state.samples, st).sample || rawS)
    : rawS;

  const cfgTarget = cfg.comfort_target_temp_c != null ? Number(cfg.comfort_target_temp_c) : 21.0;
  const cfgDhw = cfg.comfort_dhw_temp_c != null ? Math.round(Number(cfg.comfort_dhw_temp_c)) : 45;
  const cfgDhwEnabled = Boolean(cfg.comfort_dhw_enabled);
  const cfgAutoOnIso = cfg.comfort_dhw_auto_on_utc || null;
  const cfgNightEnabled = Boolean(cfg.comfort_night_sched_enabled);
  const cfgNightMode = String(cfg.comfort_night_sched_mode || "auto").toLowerCase() === "manual" ? "manual" : "auto";
  const cfgNightTemp = cfg.comfort_night_sched_temp_c != null ? Number(cfg.comfort_night_sched_temp_c) : 17.0;
  const cfgNightStart = String(cfg.comfort_night_sched_start || "22:30");
  const cfgNightEnd = String(cfg.comfort_night_sched_end || "06:30");
  const cfgRampModeRaw = String(cfg.comfort_ramp_mode || "eco").toLowerCase() === "fast" ? "fast" : "eco";
  const cfgArrivalIso = cfg.comfort_arrival_target_utc || null;
  const cfgRampEffective = cfgArrivalIso ? "arrival" : cfgRampModeRaw;
  const cfgSummerDhw = cfg.summer_dhw_temp_c != null ? Math.round(Number(cfg.summer_dhw_temp_c)) : 45;
  if (!homeTabState.comfortEdited) {
    homeTabState.targetTempC = cfgTarget;
    homeTabState.dhwTempC = cfgDhw;
    homeTabState.dhwEnabled = cfgDhwEnabled;
    homeTabState.nightSchedEnabled = cfgNightEnabled;
    homeTabState.nightSchedMode = cfgNightMode;
    homeTabState.nightSchedTempC = cfgNightTemp;
    homeTabState.nightSchedStart = cfgNightStart;
    homeTabState.nightSchedEnd = cfgNightEnd;
    homeTabState.rampMode = cfgRampEffective;
    homeTabState.arrivalTargetIso = cfgArrivalIso;
  }
  if (!homeTabState.summerEdited) {
    homeTabState.summerDhwTempC = cfgSummerDhw;
  }

  // Active mode state
  const enabled = Boolean(cfg.enabled);
  const mode = enabled ? String(cfg.mode || st.active_mode_profile || "away_antifrost") : "disabled";
  const isComfort = enabled && mode === "comfort_home";
  const isSummer = enabled && mode === "summer_dhw";
  const isAway = enabled && mode === "away_antifrost";

  // Read-only House Dashboard (Actual / Requested)
  const tinEl = document.getElementById("homeIndoorTemp");
  const oatEl = document.getElementById("homeOutdoorTemp");
  const dhwEl = document.getElementById("homeDhwTemp");
  const tinReqEl = document.getElementById("homeIndoorTargetDisplay");
  const dhwReqEl = document.getElementById("homeDhwTargetDisplay");

  if (tinEl) tinEl.textContent = (s && s.indoor_temp_bticino_c != null) ? `${Number(s.indoor_temp_bticino_c).toFixed(1)}°` : "--.-°";
  if (oatEl) oatEl.textContent = (s && s.external_temp_c != null) ? `${Number(s.external_temp_c).toFixed(1)}°C` : "--.-°C";
  if (dhwEl) dhwEl.textContent = (s && s.dhw_storage_temp_c != null) ? `${Math.round(Number(s.dhw_storage_temp_c))}°` : "--°";

  if (tinReqEl) {
    tinReqEl.className = "home-read-target";
    if (isComfort) {
      const spDash = (st && st.comfort_smart_plan) || {};
      if (spDash.regime === "night_custom" && spDash.effective_target_c != null) {
        tinReqEl.textContent = `${Number(spDash.effective_target_c).toFixed(1)}° 🌙`;
      } else {
        tinReqEl.textContent = `${cfgTarget.toFixed(1)}°`;
      }
      tinReqEl.classList.add("is-active-tgt");
    } else if (isAway) {
      tinReqEl.textContent = "Antigelo";
    } else if (isSummer) {
      tinReqEl.textContent = "OFF";
      tinReqEl.classList.add("is-off-tgt");
    } else {
      tinReqEl.textContent = "Manuale";
    }
  }
  if (dhwReqEl) {
    dhwReqEl.className = "home-read-target";
    if (isComfort && cfgDhwEnabled) {
      dhwReqEl.textContent = `${cfgDhw}°`;
      dhwReqEl.classList.add("is-active-tgt");
    } else if (isComfort && cfgAutoOnIso) {
      dhwReqEl.textContent = `⏰ ${formatShortAutoOn(cfgAutoOnIso)}`;
      dhwReqEl.classList.add("is-auto-tgt");
    } else if (isSummer) {
      dhwReqEl.textContent = `${cfgSummerDhw}°`;
      dhwReqEl.classList.add("is-active-tgt");
    } else {
      dhwReqEl.textContent = "OFF";
      dhwReqEl.classList.add("is-off-tgt");
    }
  }

  // Steppers display
  const tValEl = document.getElementById("homeTargetTempVal");
  const dValEl = document.getElementById("homeDhwTempVal");
  const sValEl = document.getElementById("homeSummerDhwTempVal");
  const nValEl = document.getElementById("homeNightTempVal");
  if (tValEl) tValEl.textContent = `${homeTabState.targetTempC.toFixed(1)} °C`;
  if (nValEl) nValEl.textContent = `${homeTabState.nightSchedTempC.toFixed(1)} °C`;
  if (dValEl) dValEl.textContent = `${homeTabState.dhwTempC} °C`;
  if (sValEl) sValEl.textContent = `${homeTabState.summerDhwTempC} °C`;

  const cardComfort = document.getElementById("cardHomeComfort");
  const cardDhw = document.getElementById("cardHomeDhw");
  const cardAway = document.getElementById("cardHomeAway");
  const cardSummer = document.getElementById("cardHomeSummer");
  const pillComfort = document.getElementById("homeComfortPill");
  const pillAway = document.getElementById("homeAwayPill");
  const pillSummer = document.getElementById("homeSummerPill");
  const lblComfort = document.getElementById("homeComfortBtnLabel");
  const lblAway = document.getElementById("homeAwayBtnLabel");
  const lblSummer = document.getElementById("homeSummerBtnLabel");

  if (cardComfort) cardComfort.classList.toggle("is-active-comfort", isComfort);
  if (cardDhw) {
    cardDhw.style.display = isComfort ? "block" : "none";
    cardDhw.classList.toggle("is-dhw-on", isComfort && Boolean(homeTabState.dhwEnabled));
  }
  if (cardAway) {
    cardAway.classList.toggle("is-active-away", isAway);
    cardAway.classList.toggle("is-secondary-action", isComfort);
  }
  if (cardSummer) cardSummer.classList.toggle("is-active-summer", isSummer);

  const moodBadgeEl = document.getElementById("homeTempMoodBadge");
  if (moodBadgeEl) {
    const mood = getHomeTempMood(homeTabState.targetTempC);
    moodBadgeEl.className = `home-temp-mood-pill ${mood.cls}`;
    moodBadgeEl.textContent = mood.text;
  }

  // Expressive Donatina Meter avatar + speech bubble
  const mamaStageEl = document.getElementById("homeMamaStage");
  if (mamaStageEl) {
    const mm = getMamaTempMood(homeTabState.targetTempC);
    const tierChanged = homeTabState.lastMamaTier !== null && homeTabState.lastMamaTier !== mm.tier;
    if (tierChanged) {
      homeTabState.mamaQuoteIdx = Math.floor(Math.random() * mm.quotes.length);
    } else if (homeTabState.lastMamaTier === null) {
      homeTabState.mamaQuoteIdx = 0;
    }
    homeTabState.lastMamaTier = mm.tier;
    mamaStageEl.className = `home-mama-stage ${mm.cls}`;
    const mamaImgEl = document.getElementById("homeMamaAvatarImg");
    const mamaLvlEl = document.getElementById("homeMamaLevelBadge");
    const mamaQuoteEl = document.getElementById("homeMamaQuoteText");
    if (mamaImgEl && mamaImgEl.getAttribute("src") !== mm.img) {
      mamaImgEl.setAttribute("src", mm.img);
    }
    if (mamaLvlEl) mamaLvlEl.textContent = mm.badge;
    if (mamaQuoteEl) {
      const qIdx = homeTabState.mamaQuoteIdx % mm.quotes.length;
      mamaQuoteEl.textContent = mm.quotes[qIdx];
    }
    if (tierChanged) {
      triggerMamaAvatarAnim(mamaImgEl, mm.anim);
    }
  }

  if (pillComfort) pillComfort.textContent = isComfort ? "● ATTIVO" : "SPENTO";
  if (pillAway) pillAway.textContent = isAway ? "● ATTIVO" : "SPENTO";
  if (pillSummer) pillSummer.textContent = isSummer ? "● ATTIVO" : "SPENTO";
  if (lblComfort) lblComfort.textContent = isComfort ? "✓ RISCALDAMENTO ATTIVO" : `ACCENDI RISCALDAMENTO (${homeTabState.targetTempC.toFixed(1)} °C)`;
  if (lblAway) lblAway.textContent = isAway ? "✓ CASA VUOTA ATTIVA" : ((isComfort || isSummer) ? "PASSA A CASA VUOTA" : "ATTIVA CASA VUOTA");
  if (lblSummer) lblSummer.textContent = isSummer ? "✓ SOLO ACQUA CALDA ATTIVO" : `ATTIVA SOLO ACQUA (${homeTabState.summerDhwTempC} °C)`;
  document.querySelector("#btnHomeActivateComfort .home-cta-icon")?.style.setProperty("display", isComfort ? "none" : "inline-flex");
  document.querySelector("#btnHomeActivateAway .home-cta-icon")?.style.setProperty("display", isAway ? "none" : "inline-flex");
  document.querySelector("#btnHomeActivateSummer .home-cta-icon")?.style.setProperty("display", isSummer ? "none" : "inline-flex");

  const oatForWinterHint = (s && s.external_temp_c != null) ? Number(s.external_temp_c) : null;
  const isWinterNow = !isSummer && oatForWinterHint != null && oatForWinterHint <= 12.0;
  if (cardSummer) cardSummer.classList.toggle("is-winter-dimmed", isWinterNow);
  const summerWarnEl = document.getElementById("homeSummerColdWarn");
  if (summerWarnEl) {
    if (isWinterNow) {
      summerWarnEl.style.display = "inline-block";
      summerWarnEl.textContent = `❄️ Fuori ${oatForWinterHint.toFixed(1)} °C — solo per estate`;
    } else {
      summerWarnEl.style.display = "none";
    }
  }

  // Automatic seasonal layout & collapsing (Winter hides Summer stepper; Summer hides Winter heating)
  const samplesArr = (typeof state !== "undefined" && Array.isArray(state.samples)) ? state.samples : [];
  const detectedSeason = detectHomeSeasonMode(cfg, st, s, samplesArr);
  if (detectedSeason !== homeTabState.seasonMode) {
    homeTabState.seasonMode = detectedSeason;
    homeTabState.collapsedManualOverride = null;
  }
  const modesStack = document.getElementById("homeModeButtons");
  const divText = document.getElementById("homeSeasonalDividerText");
  const isSummerSeason = detectedSeason === "summer";
  if (modesStack) modesStack.classList.toggle("is-summer-season", isSummerSeason);
  if (divText) {
    divText.textContent = isSummerSeason
      ? "❄️ ALTRA STAGIONE (INVERNO)"
      : "☀️ ALTRA STAGIONE (SOLO ESTATE)";
  }

  const secondaryIsCollapsed = homeTabState.collapsedManualOverride
    ? homeTabState.collapsedManualOverride === "closed"
    : true;
  if (cardSummer) {
    const sumSec = !isSummerSeason && !isSummer;
    cardSummer.classList.toggle("is-seasonal-secondary", sumSec);
    cardSummer.classList.toggle("is-seasonal-collapsed", sumSec && secondaryIsCollapsed);
  }
  if (cardComfort) {
    const comSec = isSummerSeason && !isComfort;
    cardComfort.classList.toggle("is-seasonal-secondary", comSec);
    cardComfort.classList.toggle("is-seasonal-collapsed", comSec && secondaryIsCollapsed);
  }

  // Comfort active panel (Night schedule + DHW checkbox + auto-ON timer + DHW temp + dirty bar)
  const comfortActivePanel = document.getElementById("homeComfortActivePanel");
  if (comfortActivePanel) comfortActivePanel.style.display = isComfort ? "flex" : "none";

  const nightHint = document.getElementById("homeNightSubHint");
  const nightPanel = document.getElementById("homeNightConfigPanel");
  const nightHoursRow = document.getElementById("homeNightHoursRow");
  const selNightStart = document.getElementById("selHomeNightStart");
  const selNightEnd = document.getElementById("selHomeNightEnd");
  const nightAutoSum = document.getElementById("homeNightAutoSummary");
  const nightManualRow = document.getElementById("homeNightManualRow");
  const nightDeltaWarn = document.getElementById("homeNightDeltaWarn");
  const nightModeEff = homeTabState.nightSchedMode === "manual" ? "manual" : "auto";
  const nightSegVal = !homeTabState.nightSchedEnabled ? "off" : (nightModeEff === "manual" ? "manual" : "auto");
  const effNightStart = nightModeEff === "auto" ? "22:30" : (homeTabState.nightSchedStart || "22:30");
  const effNightEnd = nightModeEff === "auto" ? "06:30" : (homeTabState.nightSchedEnd || "06:30");
  const spN = (st && st.comfort_smart_plan) || {};
  const recNightLive = computeRecommendedNightTempClient(
    homeTabState.targetTempC,
    effNightStart,
    effNightEnd,
    (s && s.external_temp_c != null) ? Number(s.external_temp_c) : 2.0,
    cmdState.lastWeatherForecast || null
  );
  const useLockedNightAuto = (
    cfgNightEnabled
    && cfgNightMode === "auto"
    && nightSegVal === "auto"
    && spN.night_sched_auto_locked_c != null
    && Math.abs(homeTabState.targetTempC - cfgTarget) < 0.1
    && !recNightLive.bypassedFreeze
  );
  const effAutoNightC = useLockedNightAuto ? Number(spN.night_sched_auto_locked_c) : recNightLive.targetC;
  const effAutoDeltaC = Math.max(0, Math.round((homeTabState.targetTempC - effAutoNightC) * 10) / 10);

  document.querySelectorAll("#homeNightSegCtrl .home-seg-btn").forEach(btn => {
    btn.classList.toggle("is-active", btn.dataset.nightSeg === nightSegVal);
  });
  const nightOffNote = document.getElementById("homeNightOffNote");
  const nightTriggerBtn = document.getElementById("btnOpenNightModal");
  const nightTriggerIco = document.getElementById("homeNightTriggerIco");
  if (nightOffNote) nightOffNote.style.display = homeTabState.nightSchedEnabled ? "none" : "block";
  if (nightTriggerBtn) nightTriggerBtn.classList.toggle("is-night-on", Boolean(homeTabState.nightSchedEnabled));
  if (nightTriggerIco) {
    nightTriggerIco.textContent = !homeTabState.nightSchedEnabled ? "☀️" : (nightModeEff === "auto" ? "✨" : "🌙");
  }
  if (nightPanel) nightPanel.style.display = homeTabState.nightSchedEnabled ? "flex" : "none";
  if (nightHoursRow) nightHoursRow.style.display = (homeTabState.nightSchedEnabled && nightModeEff === "manual") ? "flex" : "none";
  if (nightAutoSum) {
    nightAutoSum.style.display = (homeTabState.nightSchedEnabled && nightModeEff === "auto") ? "block" : "none";
    if (nightModeEff === "auto") {
      if (recNightLive.bypassedFreeze) {
        nightAutoSum.textContent = recNightLive.reason;
      } else {
        const lockNote = useLockedNightAuto ? " · fisso per stanotte" : "";
        nightAutoSum.textContent = `✨ Orario automatico 22:30 → 06:30 (anticipa fino alle 05:00 se nuvoloso/freddo o serve acqua calda, così casa è pronta alle 08:00). Stanotte punta a ${effAutoNightC.toFixed(1)} °C (−${effAutoDeltaC.toFixed(1)} °C${lockNote}). ${recNightLive.reason.replace(/^✨\s*/, "")}`;
      }
    }
  }
  if (nightManualRow) nightManualRow.style.display = (homeTabState.nightSchedEnabled && nightModeEff === "manual") ? "flex" : "none";
  if (nightDeltaWarn) {
    const manualGap = homeTabState.targetTempC - homeTabState.nightSchedTempC;
    const showWarn = homeTabState.nightSchedEnabled && nightModeEff === "manual" && manualGap >= 2.5;
    nightDeltaWarn.style.display = showWarn ? "inline-block" : "none";
    if (showWarn) {
      nightDeltaWarn.textContent = `⚠️ Differenza grande (−${manualGap.toFixed(1)} °C): la mattina fatica di più a riscaldare`;
    }
  }
  if (selNightStart && document.activeElement !== selNightStart) selNightStart.value = homeTabState.nightSchedStart || "22:30";
  if (selNightEnd && document.activeElement !== selNightEnd) selNightEnd.value = homeTabState.nightSchedEnd || "06:30";
  if (nightHint) {
    if (homeTabState.nightSchedEnabled) {
      const liveTag = (cfgNightEnabled && spN.night_sched_bypassed_freeze)
        ? " · pausa per gelo"
        : ((cfgNightEnabled && spN.night_optimum_start_active)
          ? " · si scalda in anticipo"
          : ((cfgNightEnabled && spN.night_sched_bypassed_warmup)
            ? " · aspetta casa calda"
            : (cfgNightEnabled && spN.night_sched_active ? " · attiva ora" : "")));
      const nHours = `${effNightStart}–${effNightEnd}`;
      const tgtTxt = nightModeEff === "auto"
        ? (recNightLive.bypassedFreeze ? "Sospesa per gelo esterno" : `Automatica · stanotte ${effAutoNightC.toFixed(1)} °C`)
        : `Manuale · ${homeTabState.nightSchedTempC.toFixed(1)} °C`;
      nightHint.textContent = `${tgtTxt} (${nHours})${liveTag}`;
    } else {
      nightHint.textContent = cfgNightEnabled
        ? "Tornerà uguale al giorno (premi Conferma e Invia)"
        : "Stessa temperatura del giorno · tocca per cambiare";
    }
  }

  const chkDhw = document.getElementById("chkHomeComfortDhw");
  const checkCard = document.getElementById("homeDhwCheckCard");
  const dhwHint = document.getElementById("homeDhwSubHint");
  const dhwStepRow = document.getElementById("homeDhwStepperRow");
  const autoBox = document.getElementById("homeDhwAutoTimerBox");
  const autoTxt = document.getElementById("homeDhwAutoTimerText");
  const btnClearTimer = document.getElementById("btnHomeClearDhwTimer");
  const btnEditTimer = document.getElementById("btnHomeEditDhwTimer");

  if (chkDhw) chkDhw.checked = Boolean(homeTabState.dhwEnabled);
  if (checkCard) checkCard.classList.toggle("is-on", Boolean(homeTabState.dhwEnabled));
  if (dhwHint) {
    if (homeTabState.dhwEnabled) {
      dhwHint.textContent = cfgDhwEnabled
        ? `Attiva a ${cfgDhw} °C · pronta in ~1,5 ore da fredda`
        : `Si accenderà a ${homeTabState.dhwTempC} °C (premi Conferma e Invia)`;
    } else {
      dhwHint.textContent = cfgDhwEnabled
        ? "Si spegnerà (premi Conferma e Invia)"
        : "Spenta — tocca l'interruttore per accenderla";
    }
  }
  if (dhwStepRow) dhwStepRow.style.display = homeTabState.dhwEnabled ? "flex" : "none";

  if (autoBox && autoTxt) {
    if (isComfort && !homeTabState.dhwEnabled) {
      autoBox.style.display = "flex";
      autoBox.classList.toggle("is-scheduled", Boolean(cfgAutoOnIso));
      if (cfgAutoOnIso) {
        autoTxt.textContent = `⏰ Accensione automatica: ${formatShortAutoOn(cfgAutoOnIso)}`;
        if (btnEditTimer) btnEditTimer.textContent = "Cambia";
        if (btnClearTimer) btnClearTimer.style.display = "inline-block";
      } else {
        autoTxt.textContent = "";
        if (btnEditTimer) btnEditTimer.textContent = "⏰ Programma accensione arrivo";
        if (btnClearTimer) btnClearTimer.style.display = "none";
      }
    } else {
      autoBox.style.display = "none";
      autoBox.classList.remove("is-scheduled");
    }
  }

function computeNextAutoLegionellaNotice(cfg, st, modeContext, nowMsOverride) {
  const allowedH = [23, 0, 1, 2, 3];
  const rawNh = (cfg && cfg.legionella_night_hour != null) ? Number(cfg.legionella_night_hour) : 3;
  const nightHNum = allowedH.includes(rawNh) ? rawNh : 3;
  const nightH = String(nightHNum).padStart(2, "0");

  if (cfg && cfg.legionella_enabled === false) {
    return { text: "🦠 Antilegionella auto: disattivata", cls: "is-muted" };
  }

  const legSt = String((st && st.legionella_status) || "idle");
  const legReason = String((st && st.legionella_trigger_reason) || "");
  if (legSt === "running") {
    return { text: "🦠 Antilegionella (60 °C) in corso ora · chiusura max 05:40", cls: "is-running" };
  }

  const fmtIsoDateShort = (yyyyMmDd) => {
    const parts = String(yyyyMmDd || "").split("-");
    if (parts.length !== 3) return "";
    const dObj = new Date(Number(parts[0]), Number(parts[1]) - 1, Number(parts[2]), 12, 0, 0);
    if (isNaN(dObj.getTime())) return `${parts[2]}/${parts[1]}`;
    const raw = dObj.toLocaleDateString("it-IT", { weekday: "short", day: "2-digit", month: "2-digit" });
    return raw.charAt(0).toUpperCase() + raw.slice(1);
  };

  if (legSt === "postponed_tonight") {
    const pDate = (st && (st.legionella_postponed_until_night_date || st.legionella_scheduled_night_date)) || "";
    const dTxt = fmtIsoDateShort(pDate) || "stanotte";
    return { text: `🦠 Prossimo Antilegionella (60 °C): prenotato ${dTxt} alle ${nightH}:00 (Silent + L1)`, cls: "" };
  }

  if (legSt === "scheduled_night" && st && st.legionella_scheduled_night_date) {
    const dTxt = fmtIsoDateShort(st.legionella_scheduled_night_date) || "stanotte";
    if (legReason === "winter_second_night") {
      return { text: `🦠 Prossimo Antilegionella auto (60 °C): ${dTxt} alle ${nightH}:00 (2ª notte post-riscaldo)`, cls: "" };
    }
    return { text: `🦠 Prossimo Antilegionella auto (60 °C): ${dTxt} alle ${nightH}:00 (Silent + L1)`, cls: "" };
  }

  const lastOkIso = st && st.dhw_last_legionella_ok_utc;
  if (lastOkIso) {
    const lastOkMs = Date.parse(lastOkIso);
    if (!isNaN(lastOkMs)) {
      const intervalDays = Math.max(1, Number((cfg && cfg.legionella_interval_days) || 7));
      const startWinMin = Math.max(1, Number((cfg && cfg.legionella_start_window_minutes) || 45));
      const dueMs = lastOkMs + intervalDays * 86400000;
      const nowMs = (nowMsOverride != null) ? Number(nowMsOverride) : Date.now();
      const nowDate = new Date(nowMs);
      let chosen = null;
      for (let offset = 0; offset <= 35; offset++) {
        const slotStart = new Date(nowDate.getFullYear(), nowDate.getMonth(), nowDate.getDate() + offset, nightHNum, 0, 0, 0);
        const slotEndMs = slotStart.getTime() + (startWinMin - 1) * 60000;
        if (slotStart.getTime() >= dueMs && slotEndMs >= nowMs) {
          chosen = slotStart;
          break;
        }
      }
      if (chosen) {
        const dayStrRaw = chosen.toLocaleDateString("it-IT", { weekday: "short", day: "2-digit", month: "2-digit" });
        const dayStr = dayStrRaw.charAt(0).toUpperCase() + dayStrRaw.slice(1);
        const lastOkStr = new Date(lastOkMs).toLocaleDateString("it-IT", { day: "2-digit", month: "2-digit" });
        return {
          text: `🦠 Prossimo Antilegionella auto (60 °C): ${dayStr} alle ${nightH}:00 (ultimo OK ${lastOkStr})`,
          cls: "",
        };
      }
    }
  }

  if (modeContext === "summer_dhw") {
    return { text: `🦠 Prossimo Antilegionella auto (60 °C): 1ª notte utile alle ${nightH}:00 (Silent + L1)`, cls: "" };
  }
  return { text: `🦠 Prossimo Antilegionella auto (60 °C): alle ${nightH}:00 (1ª notte a casa calda / 2ª notte in pre-riscaldo)`, cls: "" };
}
window.computeNextAutoLegionellaNotice = computeNextAutoLegionellaNotice;

  // Parent-friendly live operating phase pill + conditional Anti-Legionella banner (isolated in try/catch)
  try {
    const phaseCard = document.getElementById("homeLivePhaseCard");
    const phaseTxt = document.getElementById("homeLivePhaseText");
    if (phaseCard && phaseTxt) {
      const ph = computeParentFriendlyLivePhase(cfg, st, s);
      phaseCard.className = `home-live-phase-pill ${ph.cls}`;
      phaseTxt.textContent = (s && s._singleViessGlitch && ph.cls !== "is-offline")
        ? `${ph.shortText} · ⏳ ritardo ViCare`
        : ph.shortText;
    }

    const legBanner = document.getElementById("homeLegionellaAlertBanner");
    const legMsg = document.getElementById("homeLegionellaAlertText");
    const legPostponeBtn = document.getElementById("btnHomeLegionellaPostpone");
    if (legBanner && legMsg) {
      const legSt = String(st.legionella_status || "idle");
      const legReason = String(st.legionella_trigger_reason || "");
      const allowedH = [23, 0, 1, 2, 3];
      const rawNh = cfg.legionella_night_hour != null ? Number(cfg.legionella_night_hour) : 3;
      const nightH = String(allowedH.includes(rawNh) ? rawNh : 3).padStart(2, "0");
      const fmtSchedDate = (dStr) => {
        const p = String(dStr || "").split("-");
        return p.length === 3 ? `${p[2]}/${p[1]}` : "";
      };
      const schedTag = fmtSchedDate(st.legionella_scheduled_night_date || st.legionella_postponed_until_night_date);
      const schedAt = schedTag ? `${schedTag} alle ${nightH}:00` : `stanotte alle ${nightH}:00`;
      if (legPostponeBtn) {
        legPostponeBtn.textContent = `🌙 Rimanda a stanotte (${nightH}:00)`;
      }
      if (legSt === "running") {
        legBanner.style.display = "flex";
        const dhwC = (s && s.dhw_storage_temp_c != null) ? `${Math.round(Number(s.dhw_storage_temp_c))} °C` : "--";
        legMsg.textContent = legReason === "first_night_after_idle"
          ? `🦠 Prima notte dopo lungo fermo: ciclo Antilegionella (60 °C) in corso in Silent + L1 (ora ${dhwC}, stop max 05:40).`
          : `🦠 Ciclo Antilegionella (60 °C) in corso in fascia Silent + L1 (ora ${dhwC}, stop max 05:40).`;
        if (legPostponeBtn) legPostponeBtn.style.display = "inline-flex";
      } else if (legSt === "scheduled_night" || legSt === "waiting_preheat") {
        legBanner.style.display = "flex";
        legMsg.textContent = legReason === "winter_second_night"
          ? `🌙 Antilegionella (60 °C) programmata il ${schedAt} (2ª notte per dare priorità al riscaldamento casa).`
          : `🌙 Antilegionella (60 °C) programmata per ${schedAt} in fascia Silent + L1 (22:20–05:50).`;
        if (legPostponeBtn) legPostponeBtn.style.display = "none";
      } else if (legSt === "postponed_tonight") {
        legBanner.style.display = "flex";
        legMsg.textContent = `🌙 Pulizia Antilegionella (60 °C) prenotata per ${schedAt} in fascia Silent + L1.`;
        if (legPostponeBtn) legPostponeBtn.style.display = "none";
      } else if (legSt === "stalled_timeout") {
        legBanner.style.display = "flex";
        legMsg.textContent = `⚠️ Antilegionella interrotta per sicurezza (${st.legionella_last_error || "tempo massimo raggiunto"}).`;
        if (legPostponeBtn) legPostponeBtn.style.display = "none";
      } else {
        legBanner.style.display = "none";
      }
    }
  } catch (homePhaseErr) {
    console.error("Errore renderHomeTab fase live:", homePhaseErr);
  }

  const comfortLegNextEl = document.getElementById("homeComfortLegionellaNext");
  if (comfortLegNextEl) {
    if (isComfort && (cfgDhwEnabled || homeTabState.dhwEnabled)) {
      const nComf = computeNextAutoLegionellaNotice(cfg, st, "comfort_home");
      comfortLegNextEl.textContent = nComf.text;
      comfortLegNextEl.className = `home-dhw-legionella-next${nComf.cls ? " " + nComf.cls : ""}`;
      comfortLegNextEl.style.display = "flex";
    } else {
      comfortLegNextEl.style.display = "none";
    }
  }

  const summerLegNextEl = document.getElementById("homeSummerLegionellaNext");
  if (summerLegNextEl) {
    if (isSummer) {
      const nSum = computeNextAutoLegionellaNotice(cfg, st, "summer_dhw");
      summerLegNextEl.textContent = nSum.text;
      summerLegNextEl.className = `home-dhw-legionella-next${nSum.cls ? " " + nSum.cls : ""}`;
      summerLegNextEl.style.display = "flex";
    } else {
      summerLegNextEl.style.display = "none";
    }
  }

  // Live ETA strip + Smart Ramp/Arrival selector (v55 — hidden when house is warm & on default eco)
  const tInLiveNum = (s && s.indoor_temp_bticino_c != null) ? Number(s.indoor_temp_bticino_c) : null;
  const oatLiveNum = (s && s.external_temp_c != null) ? Number(s.external_temp_c) : 2.0;
  const dhwLiveNum = (s && s.dhw_storage_temp_c != null) ? Number(s.dhw_storage_temp_c) : null;
  const etaLive = computeComfortWarmupEtaClient(
    tInLiveNum,
    homeTabState.targetTempC,
    oatLiveNum,
    cfg.comfort_normal_max_lwt_c || 39.5,
    dhwLiveNum,
    homeTabState.dhwTempC,
    st.comfort_start_temp_c,
    isComfort ? cfgDhwEnabled : false,
    cmdState.lastWeatherForecast || null,
    homeTabState.rampMode === "fast" ? "fast" : "eco"
  );

  const etaStrip = document.getElementById("homeComfortEtaStrip");
  if (etaStrip) {
    const waitActive = isComfort && Boolean(st.comfort_scheduled_wait_active);
    const nightPauseUi = isComfort && (
      String(st.comfort_phase || "") === "NIGHT_SETBACK_PAUSE"
      || Boolean(st.comfort_smart_plan && st.comfort_smart_plan.regime === "night_custom")
    );
    const warmingActive = isComfort && !nightPauseUi && !etaLive.atTarget && tInLiveNum != null && tInLiveNum <= cfgTarget - 1.2;
    if (waitActive) {
      const startIso = st.comfort_scheduled_start_est_utc || (st.comfort_smart_plan && st.comfort_smart_plan.scheduled_start_est_utc);
      const startTxt = startIso ? formatShortAutoOn(startIso) : "momento ideale";
      const arrTxt = cfgArrivalIso ? formatShortAutoOn(cfgArrivalIso) : "";
      etaStrip.style.display = "flex";
      document.getElementById("homeEtaStripTitle").textContent = `🗓️ Arrivo ${arrTxt} · Partenza auto ~${startTxt}`;
      document.getElementById("homeEtaStripSub").textContent = cfg.comfort_pre_arrival_hold_c != null
        ? `Mantiene ${Number(cfg.comfort_pre_arrival_hold_c).toFixed(1)} °C fino all'avvio`
        : "Impianto in attesa a consumo minimo";
      const barWrap = document.getElementById("homeEtaBarWrap");
      if (barWrap) barWrap.style.display = "none";
      const waitActs = document.getElementById("homeEtaWaitActions");
      if (waitActs) waitActs.style.display = "flex";
    } else if (warmingActive) {
      etaStrip.style.display = "flex";
      const hLo = Math.max(1, Math.round(etaLive.hoursMin));
      const hHi = Math.max(hLo, Math.round(etaLive.hoursMax));
      document.getElementById("homeEtaStripTitle").textContent = `⏱️ Arrivo stimato: ${fmtEtaReadyDate(etaLive.hoursMin)} – ${fmtEtaReadyDate(etaLive.hoursMax)}`;
      document.getElementById("homeEtaStripSub").textContent = `${etaLive.progressPct > 0 ? `${etaLive.progressPct}% · ` : ""}~${hLo}–${hHi} ore · ~${etaLive.estCostEur.toFixed(2)} € (${etaLive.rampModeUsed === "fast" ? "Rapida" : "Ottimizzata"})`;
      const barWrap = document.getElementById("homeEtaBarWrap");
      const barFill = document.getElementById("homeEtaBarFill");
      if (barWrap) barWrap.style.display = "block";
      if (barFill) barFill.style.width = `${Math.max(4, etaLive.progressPct)}%`;
      const waitActs = document.getElementById("homeEtaWaitActions");
      if (waitActs) waitActs.style.display = "none";
    } else {
      etaStrip.style.display = "none";
    }
  }

  const rampBox = document.getElementById("homeComfortRampBox");
  if (rampBox) {
    const gapVal = tInLiveNum != null ? (homeTabState.targetTempC - tInLiveNum) : 0;
    const showRamp = gapVal >= 1.5 || cfgRampModeRaw === "fast" || Boolean(cfgArrivalIso) || homeTabState.rampMode !== "eco";
    rampBox.style.display = showRamp ? "flex" : "none";
    if (showRamp) {
      rampBox.querySelectorAll(".home-ramp-pill").forEach(btn => {
        btn.classList.toggle("is-active", btn.dataset.rampMode === homeTabState.rampMode);
      });
      const rHint = document.getElementById("homeRampHint");
      const arrCtrl = document.getElementById("homeArrivalPickerRow");
      const arrInp = document.getElementById("homeArrivalInput");
      const arrChips = document.getElementById("homeArrivalChips");
      if (arrCtrl) arrCtrl.style.display = homeTabState.rampMode === "arrival" ? "flex" : "none";
      if (arrChips) arrChips.style.display = homeTabState.rampMode === "arrival" ? "flex" : "none";
      if (homeTabState.rampMode === "arrival") {
        if (arrInp && homeTabState.arrivalTargetIso && document.activeElement !== arrInp) {
          const dArr = new Date(homeTabState.arrivalTargetIso);
          if (!isNaN(dArr.getTime())) arrInp.value = toLocalDatetimeInputValue(dArr);
        }
        if (arrChips) {
          const chips = buildArrivalSuggestions(etaLive);
          arrChips.innerHTML = chips.map(c => `<button type="button" class="home-arrival-chip" data-arrival-iso="${c.iso}">${c.label}</button>`).join("");
          arrChips.querySelectorAll(".home-arrival-chip").forEach(btn => {
            btn.addEventListener("click", () => {
              homeTabState.arrivalTargetIso = btn.dataset.arrivalIso;
              homeTabState.rampMode = "arrival";
              homeTabState.comfortEdited = true;
              homeTabState.lastComfortEditAnchor = "thermostat";
              renderHomeTab();
            });
          });
        }
        const v = evaluateArrivalFeasibility(homeTabState.arrivalTargetIso, etaLive);
        if (rHint) {
          rHint.className = `home-ramp-hint is-${v.tone}`;
          rHint.textContent = v.text || "Scegli giorno e ora di arrivo.";
        }
      } else if (homeTabState.rampMode === "fast") {
        if (rHint) {
          rHint.className = "home-ramp-hint is-fast";
          rHint.textContent = `⚡ Rampa veloce (~${Math.round(etaLive.fastHoursMin)}–${Math.round(etaLive.fastHoursMax)}h, +${etaLive.extraFastEur.toFixed(2)} € vs Ottimizzato). Torna automatica a target.`;
        }
      } else {
        if (rHint) {
          rHint.className = "home-ramp-hint is-eco";
          rHint.textContent = `🌿 Ottimizzato (default): meno defrost (~${Math.round(etaLive.ecoHoursMin)}–${Math.round(etaLive.ecoHoursMax)}h, ~${etaLive.ecoCostEur.toFixed(2)} €).`;
        }
      }
    }
  }

  // Explicit dirty / confirm state for Comfort (when active)
  const roomTempDirty = isComfort && Math.abs(homeTabState.targetTempC - cfgTarget) >= 0.1;
  const nightDirty = isComfort && (
    Boolean(homeTabState.nightSchedEnabled) !== cfgNightEnabled
    || (Boolean(homeTabState.nightSchedEnabled) && (
      nightModeEff !== cfgNightMode
      || (nightModeEff === "manual" && (
        Math.abs(homeTabState.nightSchedTempC - cfgNightTemp) >= 0.1
        || (homeTabState.nightSchedStart || "22:30") !== cfgNightStart
        || (homeTabState.nightSchedEnd || "06:30") !== cfgNightEnd
      ))
    ))
  );
  const dhwToggleDirty = isComfort && Boolean(homeTabState.dhwEnabled) !== cfgDhwEnabled;
  const dhwTempDirty = isComfort && Boolean(homeTabState.dhwEnabled) && Math.round(homeTabState.dhwTempC) !== cfgDhw;
  const rampDirty = isComfort && (homeTabState.rampMode !== cfgRampEffective || (homeTabState.rampMode === "arrival" && (homeTabState.arrivalTargetIso || null) !== (cfgArrivalIso || null)));
  const comfortDirty = roomTempDirty || nightDirty || dhwToggleDirty || dhwTempDirty || rampDirty;
  const tDirtyTag = document.getElementById("homeComfortTempDirtyTag");
  const nDirtyTag = document.getElementById("homeNightDirtyTag");
  const dToggleDirtyTag = document.getElementById("homeComfortDhwToggleDirtyTag");
  const dDirtyTag = document.getElementById("homeComfortDhwDirtyTag");
  const comfortDirtyBar = document.getElementById("homeComfortDirtyBar");
  const comfortDirtySummary = document.getElementById("homeComfortDirtySummary");
  const dirtySlots = {
    thermostat: document.getElementById("homeComfortTempDirtySlot"),
    night: document.getElementById("homeComfortNightDirtySlot"),
    dhw: document.getElementById("homeComfortDhwDirtySlot"),
  };
  if (tDirtyTag) tDirtyTag.style.display = roomTempDirty ? "inline-flex" : "none";
  if (nDirtyTag) nDirtyTag.style.display = nightDirty ? "inline-flex" : "none";
  if (dToggleDirtyTag) dToggleDirtyTag.style.display = dhwToggleDirty ? "inline-flex" : "none";
  if (dDirtyTag) dDirtyTag.style.display = dhwTempDirty ? "inline-flex" : "none";
  if (tValEl) tValEl.classList.toggle("is-dirty", roomTempDirty);
  if (nValEl) nValEl.classList.toggle("is-dirty", nightDirty);
  if (dValEl) dValEl.classList.toggle("is-dirty", dhwTempDirty);
  const tempOrRampDirty = roomTempDirty || rampDirty;
  const nightSectionDirty = nightDirty;
  const dhwSectionDirty = dhwToggleDirty || dhwTempDirty;
  const sectionDirtyMap = {
    thermostat: tempOrRampDirty,
    night: nightSectionDirty,
    dhw: dhwSectionDirty,
  };
  let anchorKey = homeTabState.lastComfortEditAnchor;
  if (!sectionDirtyMap[anchorKey]) {
    anchorKey = tempOrRampDirty ? "thermostat" : (dhwSectionDirty ? "dhw" : "night");
  }
  const targetSlot = dirtySlots[anchorKey] || dirtySlots.thermostat;
  if (comfortDirtyBar && targetSlot && comfortDirty && comfortDirtyBar.parentElement !== targetSlot) {
    targetSlot.appendChild(comfortDirtyBar);
  }
  Object.keys(dirtySlots).forEach(key => {
    const slot = dirtySlots[key];
    if (slot) slot.style.display = (comfortDirty && key === anchorKey) ? "block" : "none";
  });
  if (comfortDirtySummary) {
    const dirtyParts = [];
    if (tempOrRampDirty) {
      if (roomTempDirty) {
        dirtyParts.push(`Casa ${homeTabState.targetTempC.toFixed(1)} °C`);
      } else {
        const rampLbl = homeTabState.rampMode === "arrival"
          ? "Arrivo programmato"
          : (homeTabState.rampMode === "fast" ? "Rampa rapida" : "Rampa ottimizzata");
        dirtyParts.push(`Casa ${homeTabState.targetTempC.toFixed(1)} °C (${rampLbl})`);
      }
    }
    if (nightSectionDirty) {
      const nightTxt = !homeTabState.nightSchedEnabled
        ? "come giorno"
        : (nightModeEff === "auto" ? "Automatica" : `${homeTabState.nightSchedTempC.toFixed(1)} °C`);
      dirtyParts.push(`Notte ${nightTxt}`);
    }
    if (dhwSectionDirty) {
      dirtyParts.push(`Acqua calda ${homeTabState.dhwEnabled ? `${homeTabState.dhwTempC} °C` : "spenta"}`);
    }
    if (comfortDirty && dirtyParts.length > 1) {
      comfortDirtySummary.style.display = "block";
      comfortDirtySummary.textContent = `Modifiche pronte: ${dirtyParts.join(" · ")}`;
    } else {
      comfortDirtySummary.style.display = "none";
    }
  }
  if (comfortDirtyBar) comfortDirtyBar.style.display = comfortDirty ? "grid" : "none";
  const btnApplyNightModal = document.getElementById("btnApplyNightModal");
  const btnCancelNightModal = document.getElementById("btnCancelNightModal");
  if (btnApplyNightModal) btnApplyNightModal.style.display = comfortDirty ? "block" : "none";
  if (btnCancelNightModal) btnCancelNightModal.textContent = comfortDirty ? "Tieni in sospeso" : "Chiudi";

  // Explicit dirty / confirm state for Summer
  const summerDirty = isSummer && Math.round(homeTabState.summerDhwTempC) !== cfgSummerDhw;
  const sDirtyTag = document.getElementById("homeSummerDhwDirtyTag");
  const summerDirtyBar = document.getElementById("homeSummerDirtyBar");
  const summerBoostBtn = document.getElementById("btnHomeSummerDhwBoost");
  if (sDirtyTag) sDirtyTag.style.display = summerDirty ? "inline-flex" : "none";
  if (sValEl) sValEl.classList.toggle("is-dirty", summerDirty);
  if (summerDirtyBar) summerDirtyBar.style.display = summerDirty ? "grid" : "none";
  if (summerBoostBtn) summerBoostBtn.style.display = isSummer ? "inline-block" : "none";

  const btnBoost = document.getElementById("btnHomeDhwBoost");
  if (btnBoost) {
    btnBoost.style.display = (isComfort && cfgDhwEnabled) ? "inline-block" : "none";
  }

  // Flat Status Badge (truthfully reflects compressor / pause / idle state)
  const badge = document.getElementById("homeModeStatusBadge");
  if (badge) {
    badge.classList.remove("is-comfort", "is-away", "is-summer", "is-pause");
    const compLiveOn = Boolean(s && Number(s.compressor_active) > 0);
    const gfLiveOn = Boolean(s && Number(s.grundfos_pump_active) > 0);
    if (isComfort) {
      const cPh = String((st && st.comfort_phase) || "MAINTAIN");
      if (cPh === "SCHEDULED_WAIT") {
        badge.classList.add("is-pause");
        badge.textContent = "🗓️ Attesa arrivo";
      } else if (cPh === "NIGHT_SETBACK_PAUSE") {
        badge.classList.add("is-pause");
        badge.textContent = "🌙 Pausa notturna";
      } else if (cPh === "LOW_LOAD_PAUSE") {
        badge.classList.add("is-pause");
        badge.textContent = "🌙 Pausa notturna";
      } else if (cPh === "OVERHEAT_PAUSE") {
        badge.classList.add("is-pause");
        badge.textContent = "☀️ Pausa solare";
      } else if (compLiveOn) {
        badge.classList.add("is-comfort");
        badge.textContent = "🔥 Riscaldamento acceso";
      } else if (gfLiveOn) {
        badge.classList.add("is-pause");
        badge.textContent = "💧 In pausa (risparmio)";
      } else {
        badge.textContent = "⏸️ In attesa (a riposo)";
      }
    } else if (isSummer) {
      badge.classList.add("is-summer");
      badge.textContent = "☀️ Estate: Solo Acqua";
    } else if (isAway) {
      badge.classList.add("is-away");
      const apSt = String(st.state || "IDLE");
      badge.textContent = apSt === "HEATING_SYNC"
        ? "🛡️ Casa Vuota (Ciclo in corso)"
        : "🛡️ Casa Vuota (Antigelo)";
    } else {
      badge.textContent = compLiveOn ? "⚙️ Manuale (Acceso)" : "⏸️ Modalità manuale";
    }
  }
}

window.initHomeTabUI = initHomeTabUI;
window.renderHomeTab = renderHomeTab;

async function pollCommandReceipt(sinceMs) {
  for (let attempt = 0; attempt < 11; attempt++) {
    await new Promise(r => setTimeout(r, attempt === 0 ? 10000 : 6000));
    const receipt = await fetchLastCommandReceipt();
    if (receipt && receipt.timestamp_utc) {
      const rTs = new Date(receipt.timestamp_utc).getTime();
      if (!isNaN(rTs) && rTs >= (sinceMs - 5000)) {
        return receipt;
      }
    }
  }
  return null;
}

async function refreshLastCommandReceipt() {
  updateCommandsTransportUI();
  const receipt = await fetchLastCommandReceipt();
  if (!receipt) return;
  const cls = receipt.success ? "ok" : "err";
  const icon = receipt.success ? "✅" : "❌";
  setReceiptBanner(cls, `${icon} Ultimo (${formatReceiptTime(receipt.timestamp_utc)} · ${receipt.command}): ${receipt.message}`);
}

function formatReceiptTime(tsIso) {
  if (!tsIso) return "--:--";
  const d = new Date(tsIso);
  if (isNaN(d.getTime())) return "--:--";
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}:${String(d.getSeconds()).padStart(2, "0")}`;
}
