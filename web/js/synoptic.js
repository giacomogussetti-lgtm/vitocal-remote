/**
 * Responsive Industrial SCADA Synoptic Canvas (SVG) for Vitocal 111-S & BTicino Smarther.
 * Automatically adapts geometry between Portrait (vertical mobile stack) and
 * Landscape (widescreen schematic) based on viewport dimensions & orientation.
 */

let lastSynopticData = null;
let lastSynopticMode = null;
let resizeTimerSynoptic = null;

function detectSynopticMode() {
  const w = window.innerWidth || document.documentElement.clientWidth || 400;
  const h = window.innerHeight || document.documentElement.clientHeight || 700;
  return (w < 720 && h >= w) ? "portrait" : "landscape";
}

function bindSynopticResizeOnce() {
  if (window._synopticResizeBound) return;
  window._synopticResizeBound = true;

  const handleResize = () => {
    clearTimeout(resizeTimerSynoptic);
    resizeTimerSynoptic = setTimeout(() => {
      const nextMode = detectSynopticMode();
      if (nextMode !== lastSynopticMode) {
        renderSynoptic(lastSynopticData);
      }
    }, 120);
  };

  window.addEventListener("resize", handleResize);
  window.addEventListener("orientationchange", handleResize);
}

function renderSynoptic(data) {
  bindSynopticResizeOnce();
  lastSynopticData = data || lastSynopticData || {};
  const svg = document.getElementById("synopticSvg");
  if (!svg) return;

  const mode = detectSynopticMode();
  lastSynopticMode = mode;

  const m = extractSynopticMetrics(lastSynopticData);

  // Update toolbar indicators & SVG viewport classes
  const titleEl = document.getElementById("synopticToolbarTitle");
  const badgeEl = document.getElementById("synopticOrientationBadge");
  if (mode === "portrait") {
    svg.setAttribute("viewBox", "0 0 420 966");
    svg.classList.add("mode-portrait");
    svg.classList.remove("mode-landscape");
    if (titleEl) titleEl.textContent = "SINOTTICO VERTICALE IMPIANTO";
    if (badgeEl) badgeEl.textContent = "📱 VERTICALE";
  } else {
    svg.setAttribute("viewBox", "0 0 1260 560");
    svg.classList.add("mode-landscape");
    svg.classList.remove("mode-portrait");
    if (titleEl) titleEl.textContent = "SINOTTICO ORIZZONTALE SCADA";
    if (badgeEl) badgeEl.textContent = "🖥️ ORIZZONTALE";
  }

  const sharedDefs = buildSharedSvgDefs(m);
  const body = (mode === "portrait")
    ? renderSynopticPortrait(m)
    : renderSynopticLandscape(m);

  svg.innerHTML = sharedDefs + body;
  renderWo1cCutoffMargin(lastSynopticData);
}

function extractSynopticMetrics(d) {
  const fmt = (v, unit = "°C", decimals = 1, def = "--") => {
    if (v === null || v === undefined || isNaN(Number(v))) return `${def}${unit ? " " + unit : ""}`;
    return `${Number(v).toFixed(decimals)}${unit ? " " + unit : ""}`;
  };

  const oatNum = d.external_temp_c != null ? Number(d.external_temp_c) : null;
  const bufNum = d.buffer_temp_c != null ? Number(d.buffer_temp_c) : null;
  const supNum = d.pdc_supply_temp_c != null ? Number(d.pdc_supply_temp_c) : null;
  const retNum = d.pdc_return_temp_c != null ? Number(d.pdc_return_temp_c) : null;
  const inNum = d.indoor_temp_bticino_c != null ? Number(d.indoor_temp_bticino_c) : null;
  const spNum = d.indoor_setpoint_bticino_c != null ? Number(d.indoor_setpoint_bticino_c) : null;

  const compActive = (d.compressor_active === 1) || ((Number(d.compressor_modulation_percent) || 0) > 0);
  const compModNum = d.compressor_modulation_percent != null ? Number(d.compressor_modulation_percent) : 0;
  const isDefrostNow = String(d.compressor_phase || "").toLowerCase().includes("defrost");
  const oduFanPct = d.primary_pump_rotation_percent != null ? Number(d.primary_pump_rotation_percent) : null;
  const oduFanActive = (oduFanPct || 0) > 0;
  const oduFanText = oduFanPct != null ? `${oduFanPct.toFixed(0)} %` : (compActive ? "ON" : "0 %");
  const oduFanSpinDur = (oduFanPct || 0) >= 70 ? "0.9s" : ((oduFanPct || 0) >= 30 ? "1.3s" : "1.8s");
  const iduWaterPumpActive = compActive || isDefrostNow;
  const iduWaterPumpText = iduWaterPumpActive ? "ATTIVA" : "FERMA";
  const pumpActive = d.grundfos_pump_active === 1;

  const deltaPrim = (supNum != null && retNum != null) ? (supNum - retNum) : null;
  const deltaAir = (inNum != null && oatNum != null) ? (inNum - oatNum) : null;

  // Real target water (Puffer/LWT WO1C) and real room target (Comfort / Summer / Away / Manual)
  const apCfg = (typeof cmdState !== "undefined" && cmdState.lastAutopilotConfig) ? cmdState.lastAutopilotConfig : null;
  const apSt = (typeof cmdState !== "undefined" && cmdState.lastAutopilotState) ? cmdState.lastAutopilotState : null;
  const apEnabled = Boolean(apCfg && apCfg.enabled);
  const cfgMode = apCfg ? String(apCfg.mode || (apSt && apSt.active_mode_profile) || "away_antifrost") : "away_antifrost";
  const apStateCode = apEnabled ? String((apSt && apSt.state) || "IDLE") : "MANUAL";

  const progLower = (d.active_program || "standby").toLowerCase();
  const liveWaterTarget = (typeof computeVitocalTargetLwt === "function") ? computeVitocalTargetLwt(d, false) : null;
  const autoWaterTarget = (apSt && apSt.calculated_target_lwt_c != null) ? Number(apSt.calculated_target_lwt_c) : null;
  const curveStandbyWater = (typeof computeVitocalTargetLwt === "function") ? computeVitocalTargetLwt(d, true) : null;

  let targetWaterVal = "--";
  let targetWaterSub = "Curva PdC";
  if (liveWaterTarget != null && progLower !== "standby") {
    targetWaterVal = `${liveWaterTarget.toFixed(1)} °C`;
    targetWaterSub = "Target Attivo (Puffer)";
  } else if (apEnabled && autoWaterTarget != null) {
    targetWaterVal = `~${autoWaterTarget.toFixed(1)} °C`;
    targetWaterSub = "Auto (al prox. avvio)";
  } else if (curveStandbyWater != null) {
    targetWaterVal = `~${curveStandbyWater.toFixed(1)} °C`;
    targetWaterSub = "Curva (in Standby)";
  }

  let targetRoomReal = fmt(spNum, "°C");
  let targetRoomSub = "Manuale BTicino";
  let deltaTarget = (inNum != null && spNum != null) ? (inNum - spNum) : null;
  let apStateBadge = "MANUALE";
  if (apEnabled && apCfg) {
    if (cfgMode === "comfort_home") {
      const cTarget = Number(apCfg.comfort_target_temp_c != null ? apCfg.comfort_target_temp_c : 21.0);
      const cPhaseRaw = String((apSt && apSt.comfort_phase) || "ACTIVE").toUpperCase();
      const cPhaseLbl = cPhaseRaw === "PREHEAT_BOOST"
        ? "BOOST ⚡"
        : (cPhaseRaw === "PREHEAT_NORMAL"
          ? "RAMPA ECO"
          : (cPhaseRaw === "APPROACH"
            ? "AVVICIN."
            : (cPhaseRaw === "OVERHEAT_PAUSE"
              ? "PAUSA SOLARE ☀️"
              : (cPhaseRaw === "NIGHT_SETBACK_PAUSE" || cPhaseRaw === "LOW_LOAD_PAUSE"
                ? "PAUSA NOTTE 🌙"
                : (cPhaseRaw === "SCHEDULED_WAIT"
                  ? "ATTESA ARRIVO 🗓️"
                  : (cPhaseRaw === "MAINTAIN" || cPhaseRaw === "STEADY" ? "REGIME" : cPhaseRaw))))));
      targetRoomReal = (inNum != null && inNum >= cTarget - 0.2)
        ? `${cTarget.toFixed(1)} °C`
        : `→ ${cTarget.toFixed(1)} °C`;
      targetRoomSub = `Comfort H24 (${cPhaseLbl})`;
      deltaTarget = inNum != null ? (inNum - cTarget) : null;
      apStateBadge = `COMFORT (${cPhaseLbl})`;
    } else if (cfgMode === "summer_dhw") {
      targetRoomReal = "OFF (Estate)";
      targetRoomSub = "Solo Acqua Calda";
      deltaTarget = null;
      apStateBadge = "ESTATE (ACS)";
    } else {
      const tMin = Number(apCfg.t_min_c != null ? apCfg.t_min_c : 7.5);
      const tMax = Number(apCfg.t_max_c != null ? apCfg.t_max_c : 8.8);
      if (apStateCode === "HEATING_SYNC") {
        targetRoomReal = `→ ${tMax.toFixed(1)} °C`;
        targetRoomSub = `Full-Auto (Avvio ${tMin.toFixed(1)}°)`;
        deltaTarget = inNum != null ? (inNum - tMax) : null;
      } else {
        targetRoomReal = `${tMin.toFixed(1)}–${tMax.toFixed(1)} °C`;
        targetRoomSub = `Full-Auto (${apStateCode})`;
        deltaTarget = inNum != null ? (inNum - tMin) : null;
      }
      apStateBadge = `ASSENZA (${apStateCode})`;
    }
  }

  const rod1s = d.heating_rod_level1_s != null ? Number(d.heating_rod_level1_s) : null;
  const rod2s = d.heating_rod_level2_s != null ? Number(d.heating_rod_level2_s) : null;
  const rod1h = rod1s != null ? (rod1s / 3600.0).toFixed(1) : "--";
  const rod2h = rod2s != null ? (rod2s / 3600.0).toFixed(1) : "--";
  const rodHoursStr = (rod1s != null || rod2s != null) ? `${rod1h}h / ${rod2h}h` : "--";
  let rodActive = false;
  const samplesList = (typeof state !== "undefined" && Array.isArray(state.samples)) ? state.samples : [];
  if (samplesList.length >= 2) {
    const prev = samplesList[samplesList.length - 2];
    if (prev) {
      if (rod1s != null && prev.heating_rod_level1_s != null && rod1s > Number(prev.heating_rod_level1_s)) rodActive = true;
      if (rod2s != null && prev.heating_rod_level2_s != null && rod2s > Number(prev.heating_rod_level2_s)) rodActive = true;
    }
  }
  const rodTodayMin = computeRodTodayMinutes(samplesList);
  const rodStatusCompact = rodActive
    ? "⚡ ON"
    : (rodTodayMin > 0 ? `OGGI ${rodTodayMin}m` : "OFF · 0m");

  let pufferTopColor = "#1e3a5f";
  if (bufNum != null) {
    if (bufNum >= 22) pufferTopColor = "#b45309";
    else if (bufNum >= 16) pufferTopColor = "#78350f";
    else if (bufNum >= 12) pufferTopColor = "#1e3a5f";
    else pufferTopColor = "#0f2942";
  }

  // Live instantaneous P_in (kW_e), Resa (kW_t), and COP (distinct from WO1C seasonal counters)
  const isViesOffline = d.viessmann_ok === false || String(d.compressor_phase || "").toLowerCase() === "unreachable";
  let pwrInst = null;
  if (!isViesOffline && typeof window !== "undefined" && typeof window.estimateSamplePower === "function") {
    pwrInst = window.estimateSamplePower(d);
  } else if (!isViesOffline) {
    const sTs = d.timestamp_utc ? Date.parse(d.timestamp_utc) : 0;
    const gfBaseKw = (!isNaN(sTs) && sTs >= Date.parse("2026-12-23T14:19:00Z")) ? 0.045 : 0.030;
    const gfKw = pumpActive ? gfBaseKw : 0.0;
    if (!compActive) {
      pwrInst = { pElecKw: 0.020 + gfKw, pThermalKw: 0, cop: null, isDefrost: false };
    } else if (isDefrostNow) {
      pwrInst = { pElecKw: 1.35 + gfKw, pThermalKw: -3.5, cop: 0, isDefrost: true };
    } else {
      const pCond = d.hot_gas_pressure_bar != null ? Number(d.hot_gas_pressure_bar) : 17.0;
      const pFac = Math.max(0.72, Math.min(1.25, 0.82 + 0.18 * ((pCond - 14.0) / 6.0)));
      const fanKw = 0.045 * ((oduFanPct || 0) / 100.0);
      const pEl = Math.max(0.25, -0.15 + 4.42 * (compModNum / 100.0) * pFac) + fanKw + gfKw;
      const eta = compModNum <= 55 ? 0.36 : (compModNum <= 75 ? 0.355 : 0.35);
      const lwt = supNum != null ? supNum : 25.0;
      const tCond = (typeof window !== "undefined" && typeof window.computeR410aCondTempC === "function" && d.hot_gas_pressure_bar != null)
        ? (window.computeR410aCondTempC(pCond) ?? (lwt + 3.0))
        : (lwt + 3.0);
      const tEvap = d.suction_gas_temp_c != null
        ? Math.min((oatNum != null ? oatNum : 5.0) - 3.5, Number(d.suction_gas_temp_c) + 1.5)
        : ((oatNum != null ? oatNum : 5.0) - 6.5);
      const carnot = (tCond + 273.15) / Math.max(12.0, tCond - tEvap);
      const cop = Math.max(1.7, Math.min(5.0, carnot * eta));
      pwrInst = { pElecKw: pEl, pThermalKw: (pEl - gfKw) * cop, cop, isDefrost: false };
    }
  }

  let pInStr = "--";
  let pResaStr = "--";
  let copInstStr = "--";
  let copInstColor = "#94a3b8";
  if (pwrInst) {
    pInStr = `${pwrInst.pElecKw.toFixed(2)} kWₑ`;
    if (pwrInst.isDefrost) {
      pResaStr = "-3.50 kWₜ";
      copInstStr = "DEF";
      copInstColor = "#38bdf8";
    } else if (!compActive) {
      pResaStr = "0.00 kWₜ";
      copInstStr = "OFF";
      copInstColor = "#94a3b8";
    } else {
      pResaStr = `${pwrInst.pThermalKw.toFixed(2)} kWₜ`;
      if (pwrInst.cop != null) {
        copInstStr = pwrInst.cop.toFixed(2);
        copInstColor = pwrInst.cop >= 3.3 ? "#10b981" : (pwrInst.cop >= 2.5 ? "#fbbf24" : "#fb7185");
      }
    }
  }

  return {
    oat: fmt(oatNum, "°C"),
    dhw: fmt(d.dhw_storage_temp_c, "°C"),
    supply: fmt(supNum, "°C"),
    ret: fmt(retNum, "°C"),
    buffer: fmt(bufNum, "°C"),
    indoor: fmt(inNum, "°C"),
    setpoint: fmt(spNum, "°C"),
    targetWaterVal,
    targetWaterSub,
    targetRoomReal,
    targetRoomSub,
    apStateBadge,
    humidity: fmt(d.humidity_percent, "%", 0),
    compActive,
    compMod: `${compModNum.toFixed(0)} %`,
    compColor: compActive ? "#10b981" : "#64748b",
    compStatusShort: compActive ? `ON (${compModNum.toFixed(0)}%)` : "SPENTO",
    oduFanActive,
    oduFanText,
    oduFanSpinDur,
    iduWaterPumpActive,
    iduWaterPumpText,
    primPumpActive: iduWaterPumpActive,
    primPumpText: iduWaterPumpText,
    primSpinDur: "1.1s",
    pumpActive,
    pumpColor: pumpActive ? "#10b981" : "#1e293b",
    pumpBorder: pumpActive ? "#ffffff" : "#64748b",
    pumpStatusShort: pumpActive ? "ACCESA" : "SPENTA",
    gasPress: fmt(d.hot_gas_pressure_bar, "bar"),
    hotGas: fmt(d.hot_gas_temp_c, "°C"),
    liqGas: fmt(d.liquid_gas_temp_c, "°C"),
    sucGas: fmt(d.suction_gas_temp_c, "°C"),
    copH: compActive && d.cop_heating != null ? Number(d.cop_heating).toFixed(1) : (d.cop_heating != null ? Number(d.cop_heating).toFixed(1) : "--"),
    copTot: d.cop_total != null ? Number(d.cop_total).toFixed(1) : "--",
    pInStr,
    pResaStr,
    copInstStr,
    copInstColor,
    compHours: fmt(d.compressor_hours, "h", 0),
    compStarts: d.compressor_starts != null ? `${d.compressor_starts}` : "--",
    slope: d.heating_curve_slope != null ? Number(d.heating_curve_slope).toFixed(1) : "0.6",
    shift: d.heating_curve_shift != null ? Number(d.heating_curve_shift).toFixed(0) : "0",
    prog: (d.active_program || "standby").toUpperCase(),
    mode: d.active_mode || "dhwAndHeating",
    thermostatMode: (d.active_preset === "cloud_github_actions" ? "PROGRAMMA" : (d.active_preset || "AUTO")).toUpperCase(),
    deltaPrimStr: deltaPrim != null ? `${deltaPrim >= 0 ? "+" : ""}${deltaPrim.toFixed(1)} °C` : "--",
    deltaAirStr: deltaAir != null ? `${deltaAir >= 0 ? "+" : ""}${deltaAir.toFixed(1)} °C` : "--",
    deltaTargetStr: deltaTarget != null ? `${deltaTarget >= 0 ? "+" : ""}${deltaTarget.toFixed(1)} °C` : "--",
    rodActive,
    rodTodayMin,
    rodHoursStr,
    rodStatusCompact,
    rodStatusShort: rodActive ? `⚡ ON (${rodHoursStr})` : `OFF (${rodHoursStr})`,
    rodColor: rodActive ? "#fb7185" : (rodTodayMin > 0 ? "#fbbf24" : "#94a3b8"),
    rodBorder: rodActive ? "#ef4444" : (rodTodayMin > 0 ? "#f59e0b" : "#334155"),
    pufferTopColor,
    wo1cGauge: computeWo1cCutoffMargin(d, samplesList),
  };
}

function computeRodTodayMinutes(samples) {
  if (!Array.isArray(samples) || !samples.length) return 0;
  const todayKey = new Date().toDateString();
  const vals = [];
  for (let i = 0; i < samples.length; i++) {
    const s = samples[i];
    if (!s || !s.timestamp_utc) continue;
    if (s.heating_rod_level1_s == null && s.heating_rod_level2_s == null) continue;
    const d = new Date(s.timestamp_utc);
    if (!isNaN(d.getTime()) && d.toDateString() === todayKey) {
      vals.push(Number(s.heating_rod_level1_s || 0) + Number(s.heating_rod_level2_s || 0));
    }
  }
  if (vals.length < 2) return 0;
  const deltaS = Math.max(0, vals[vals.length - 1] - vals[0]);
  return Math.round(deltaS / 60);
}
window.computeRodTodayMinutes = computeRodTodayMinutes;

function buildSharedSvgDefs(m) {
  return `
    <defs>
      <linearGradient id="pufferGrad" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0%" stop-color="${m.pufferTopColor}" />
        <stop offset="55%" stop-color="#162136" />
        <stop offset="100%" stop-color="#0f172a" />
      </linearGradient>

      <linearGradient id="skyGrad" x1="0" y1="0" x2="1" y2="0">
        <stop offset="0%" stop-color="#0c1e36" />
        <stop offset="50%" stop-color="#102542" />
        <stop offset="100%" stop-color="#0c1e36" />
      </linearGradient>

      <!-- Dark gradients bypass Samsung Internet / Chromium Auto Dark Mode solid-fill inversion on small SVG boxes -->
      <linearGradient id="synBgDark" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0%" stop-color="#0f172a" />
        <stop offset="100%" stop-color="#101a2e" />
      </linearGradient>
      <linearGradient id="synBgCard" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0%" stop-color="#161f30" />
        <stop offset="100%" stop-color="#172235" />
      </linearGradient>
      <linearGradient id="synBgDeep" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0%" stop-color="#0c1526" />
        <stop offset="100%" stop-color="#0d172a" />
      </linearGradient>
      <linearGradient id="synBgPumpOff" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0%" stop-color="#1e293b" />
        <stop offset="100%" stop-color="#192434" />
      </linearGradient>
      <linearGradient id="synBgRodOn" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0%" stop-color="#2a1219" />
        <stop offset="100%" stop-color="#2c141c" />
      </linearGradient>
      <linearGradient id="synBgPill" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0%" stop-color="#162033" />
        <stop offset="100%" stop-color="#172338" />
      </linearGradient>
      <linearGradient id="synBgTrack" x1="0" y1="0" x2="1" y2="0">
        <stop offset="0%" stop-color="#1e293b" />
        <stop offset="100%" stop-color="#1a2538" />
      </linearGradient>

      <style>
        .flow-prim-hot {
          stroke: ${m.primPumpActive ? "#ef4444" : "#7f1d1d"};
          stroke-width: 5.5;
          stroke-linecap: round;
          fill: none;
          ${m.primPumpActive ? "stroke-dasharray: 10, 9; animation: flowFwd 0.9s linear infinite;" : ""}
        }
        .flow-prim-cold {
          stroke: ${m.primPumpActive ? "#38bdf8" : "#1e3a5f"};
          stroke-width: 5.5;
          stroke-linecap: round;
          fill: none;
          ${m.primPumpActive ? "stroke-dasharray: 10, 9; animation: flowFwd 0.9s linear infinite;" : ""}
        }
        .flow-sec-hot {
          stroke: ${m.pumpActive ? "#ef4444" : "#642b2b"};
          stroke-width: 5.5;
          stroke-linecap: round;
          fill: none;
          ${m.pumpActive ? "stroke-dasharray: 10, 9; animation: flowFwd 0.9s linear infinite;" : ""}
        }
        .flow-sec-cold {
          stroke: ${m.pumpActive ? "#3b82f6" : "#1e3a5f"};
          stroke-width: 5.5;
          stroke-linecap: round;
          fill: none;
          ${m.pumpActive ? "stroke-dasharray: 10, 9; animation: flowFwd 0.9s linear infinite;" : ""}
        }
        @keyframes flowFwd {
          from { stroke-dashoffset: 19; }
          to { stroke-dashoffset: 0; }
        }
        .spin-prim {
          transform-origin: 0px 0px;
          ${m.iduWaterPumpActive ? "animation: spinImpeller 1.1s linear infinite;" : ""}
        }
        .spin-gf {
          transform-origin: 0px 0px;
          ${m.pumpActive ? "animation: spinImpeller 1.0s linear infinite;" : ""}
        }
        .spin-fan {
          transform-origin: 0px 0px;
          ${m.oduFanActive ? `animation: spinImpeller ${m.oduFanSpinDur} linear infinite;` : ""}
        }
        @keyframes spinImpeller {
          from { transform: rotate(0deg); }
          to { transform: rotate(360deg); }
        }
      </style>
    </defs>
  `;
}

// =========================================================================
// PORTRAIT LAYOUT (420 x 966) — Zero Horizontal Scroll on Smartphones
// =========================================================================
function renderSynopticPortrait(m) {
  return `
    <rect x="0" y="0" width="420" height="966" fill="#0c1322" rx="10" />

    <!-- 1. ARIA ESTERNA (Outdoor Atmosphere Strip) -->
    <rect x="12" y="8" width="396" height="64" rx="10" fill="url(#skyGrad)" stroke="#38bdf8" stroke-width="1.4" stroke-dasharray="5,4" />
    ${svgCloudThermometerIcon(42, 40)}
    <text x="72" y="29" fill="#94a3b8" font-size="9" font-weight="700" letter-spacing="0.4">ARIA ESTERNA (Sonda PdC)</text>
    <text x="72" y="55" fill="#38bdf8" font-size="20" font-weight="800">${m.oat}</text>
    <g transform="translate(256, 16)">
      <rect x="0" y="0" width="140" height="48" rx="8" fill="url(#synBgDeep)" stroke="#334155" stroke-width="1" />
      <text x="70" y="17" fill="#94a3b8" font-size="8.2" font-weight="700" text-anchor="middle">SALTO CASA vs FUORI</text>
      <text x="70" y="38" fill="#e2e8f0" font-size="14" font-weight="700" text-anchor="middle">${m.deltaAirStr}</text>
    </g>

    <!-- Dashed sensor link down to Heat Pump -->
    <line x1="64" y1="72" x2="64" y2="86" stroke="#38bdf8" stroke-width="1.5" stroke-dasharray="3,2" />

    <!-- 2. POMPA DI CALORE VITOCAL 111-S -->
    <rect x="12" y="86" width="396" height="250" rx="12" fill="#161f30" stroke="#38bdf8" stroke-width="2" />
    <text x="26" y="106" fill="#38bdf8" font-size="11" font-weight="700" letter-spacing="0.4">⚡ PDC VITOCAL 111-S (Inverter R410A)</text>

    <!-- Evaporator Fan + Compressor Status (Left) -->
    <rect x="24" y="114" width="84" height="96" rx="8" fill="url(#synBgDark)" stroke="${m.compColor}" stroke-width="1.3" />
    ${svgEvaporatorFan(66, 144, 20, m.oduFanActive)}
    <text x="66" y="177" fill="${m.oduFanActive ? '#34d399' : '#94a3b8'}" font-size="7.4" font-weight="800" text-anchor="middle">VENT. ODU ${m.oduFanText}</text>
    <text x="66" y="191" fill="#94a3b8" font-size="6.8" font-weight="700" text-anchor="middle">COMPRESSORE</text>
    <text x="66" y="204" fill="${m.compColor}" font-size="9.6" font-weight="800" text-anchor="middle">${m.compStatusShort}</text>

    <!-- Refrigerant & Seasonal COP Badges (Center 2x2 grid) -->
    ${svgBadge(116, 114, 88, 45, "P Gas Caldo", m.gasPress, "#ec4899")}
    ${svgBadge(210, 114, 88, 45, "T Gas Caldo", m.hotGas, "#f87171")}
    ${svgBadge(116, 165, 88, 45, "COP Stag. WO1C", `${m.copH} | ${m.copTot}`, "#10b981")}
    ${svgBadge(210, 165, 88, 45, "Curva Clim.", `${m.slope} / ${m.shift}`, "#60a5fa")}

    <!-- Mini Bollitore ACS 220L (Right) -->
    ${svgMiniBoiler(306, 114, 90, 96, m.dhw)}

    <!-- Live Instantaneous Power & COP Row -->
    ${svgBadge(24, 218, 120, 48, "⚡ P_in (Assorb.)", m.pInStr, "#fde047")}
    ${svgBadge(150, 218, 120, 48, "🔥 Resa Istant.", m.pResaStr, "#fb923c")}
    ${svgBadge(276, 218, 120, 48, "📈 COP Istant.", m.copInstStr, m.copInstColor)}

    <!-- Bottom Strip inside PdC -->
    ${svgBadge(24, 272, 120, 54, "Gas Liq / Aspir.", `${m.liqGas} / ${m.sucGas}`, "#93c5fd")}
    ${svgBadge(150, 272, 120, 54, "Ore / Avvii", `${m.compHours} / ${m.compStarts}`, "#e2e8f0")}
    ${svgBadge(276, 272, 120, 54, "Programma Attivo", m.prog, "#a78bfa")}

    <!-- 3. CIRCUITO PRIMARIO VERTICALE (PdC <-> Puffer + Circolatore P1) -->
    <!-- Supply Pipe (down) -->
    <line x1="125" y1="336" x2="125" y2="456" class="flow-prim-hot" />
    ${svgArrow(125, 354, 0, 1, m.primPumpActive ? "#ef4444" : "#991b1b")}
    ${svgArrow(125, 438, 0, 1, m.primPumpActive ? "#ef4444" : "#991b1b")}

    <!-- Return Pipe (up) -->
    <line x1="295" y1="456" x2="295" y2="336" class="flow-prim-cold" />
    ${svgArrow(295, 438, 0, -1, m.primPumpActive ? "#38bdf8" : "#1e40af")}
    ${svgArrow(295, 354, 0, -1, m.primPumpActive ? "#38bdf8" : "#1e40af")}

    <!-- IDU Water Circulator (Sekundärpumpe) on Supply Pipe -->
    ${svgCirculator(125, 396, 19, m.iduWaterPumpActive, "spin-prim", m.iduWaterPumpActive ? "#10b981" : "#1e293b")}

    <!-- Pipe Tags (Zero Overlap) -->
    <g transform="translate(12, 350)">
      <rect x="0" y="0" width="96" height="36" rx="6" fill="url(#synBgCard)" stroke="#ef4444" stroke-width="1.3" />
      <text x="48" y="13" fill="#94a3b8" font-size="8" font-weight="700" text-anchor="middle">T MANDATA PDC</text>
      <text x="48" y="29" fill="#ef4444" font-size="12" font-weight="800" text-anchor="middle">${m.supply}</text>
    </g>
    <g transform="translate(12, 396)">
      <rect x="0" y="0" width="96" height="36" rx="6" fill="url(#synBgDark)" stroke="${m.iduWaterPumpActive ? '#34d399' : '#475569'}" stroke-width="1.2" />
      <text x="48" y="13" fill="#94a3b8" font-size="7.5" font-weight="700" text-anchor="middle">POMPA IDU</text>
      <text x="48" y="29" fill="${m.iduWaterPumpActive ? '#34d399' : '#94a3b8'}" font-size="11.5" font-weight="800" text-anchor="middle">${m.iduWaterPumpText}</text>
    </g>

    <g transform="translate(174, 356)">
      <rect x="0" y="0" width="72" height="34" rx="6" fill="url(#synBgDark)" stroke="#334155" stroke-width="1" />
      <text x="36" y="12" fill="#94a3b8" font-size="7.2" font-weight="700" text-anchor="middle">ΔT PDC</text>
      <text x="36" y="27" fill="#f8fafc" font-size="10.8" font-weight="700" text-anchor="middle">${m.deltaPrimStr}</text>
    </g>

    ${svgBackupHeaterBlock(174, 396, 72, 28, m)}

    <g transform="translate(312, 378)">
      <rect x="0" y="0" width="96" height="36" rx="6" fill="url(#synBgCard)" stroke="#3b82f6" stroke-width="1.3" />
      <text x="48" y="13" fill="#94a3b8" font-size="8" font-weight="700" text-anchor="middle">T RITORNO PDC</text>
      <text x="48" y="29" fill="#38bdf8" font-size="12" font-weight="800" text-anchor="middle">${m.ret}</text>
    </g>

    <!-- 4. PUFFER INERZIALE 150 L (+ SCADA Anti-Stacco 7209 Gauge) -->
    <rect x="36" y="456" width="348" height="168" rx="26" fill="url(#pufferGrad)" stroke="#f59e0b" stroke-width="2.4" />
    <text x="210" y="475" fill="#f59e0b" font-size="11.2" font-weight="800" text-anchor="middle">PUFFER INERZIALE 150 L (Sensore Regolaz. WO1C)</text>
    <rect x="52" y="483" width="150" height="58" rx="8" fill="#0f172a" stroke="#f59e0b" stroke-width="1.3" />
    <text x="127" y="498" fill="#94a3b8" font-size="7.5" font-weight="700" text-anchor="middle">🌡️ PUFFER REALE</text>
    <text x="127" y="523" fill="#fbbf24" font-size="15.5" font-weight="800" text-anchor="middle">${m.buffer}</text>
    <text x="127" y="536" fill="#64748b" font-size="6.6" text-anchor="middle">Accumulo superiore</text>
    <rect x="218" y="483" width="150" height="58" rx="8" fill="#0f172a" stroke="#e879f9" stroke-width="1.3" />
    <text x="293" y="498" fill="#e879f9" font-size="7.5" font-weight="700" text-anchor="middle">🎯 TARGET ACQUA</text>
    <text x="293" y="523" fill="#f0abfc" font-size="15" font-weight="800" text-anchor="middle">${m.targetWaterVal}</text>
    <text x="293" y="536" fill="#94a3b8" font-size="6.6" text-anchor="middle">${m.targetWaterSub}</text>
    ${svgPufferAntiStaccoPortrait(52, 548, 316, 66, m.wo1cGauge)}

    <!-- 5. CIRCUITO SECONDARIO VERTICALE (Puffer <-> Casetta + Grundfos) -->
    <!-- Supply runs Puffer(125,624) -> Grundfos(125,666) -> bend at y=700 -> x=50 -> floor slab y=908 -->
    <path d="M 125 624 L 125 700 L 50 700 L 50 908" class="flow-sec-hot" />
    ${svgArrow(125, 636, 0, 1, m.pumpActive ? "#ef4444" : "#7f1d1d")}
    ${svgArrow(50, 811, 0, 1, m.pumpActive ? "#ef4444" : "#7f1d1d")}

    <!-- Return runs floor slab(370,908) -> y=700 -> x=295 -> Puffer(295,624) -->
    <path d="M 370 908 L 370 700 L 295 700 L 295 624" class="flow-sec-cold" />
    ${svgArrow(370, 811, 0, -1, m.pumpActive ? "#3b82f6" : "#1e40af")}
    ${svgArrow(295, 636, 0, -1, m.pumpActive ? "#3b82f6" : "#1e40af")}

    <!-- Grundfos Circulator on Secondary Supply -->
    ${svgCirculator(125, 666, 20, m.pumpActive, "spin-gf", m.pumpColor)}

    <g transform="translate(12, 646)">
      <rect x="0" y="0" width="90" height="40" rx="6" fill="url(#synBgCard)" stroke="${m.pumpActive ? '#10b981' : '#475569'}" stroke-width="1.3" />
      <text x="45" y="14" fill="#94a3b8" font-size="8" font-weight="700" text-anchor="middle">GRUNDFOS</text>
      <text x="45" y="31" fill="${m.pumpActive ? '#10b981' : '#94a3b8'}" font-size="11" font-weight="800" text-anchor="middle">${m.pumpStatusShort}</text>
    </g>

    <g transform="translate(166, 648)">
      <rect x="0" y="0" width="88" height="36" rx="6" fill="url(#synBgDark)" stroke="#334155" stroke-width="1" />
      <text x="44" y="13" fill="#94a3b8" font-size="7.5" font-weight="700" text-anchor="middle">CONS. RELÈ</text>
      <text x="44" y="28" fill="${m.pumpActive ? '#10b981' : '#94a3b8'}" font-size="10.5" font-weight="800" text-anchor="middle">${m.pumpActive ? "⚡ ATTIVO" : "⏸ APERTO"}</text>
    </g>

    <g transform="translate(314, 646)">
      <rect x="0" y="0" width="94" height="40" rx="6" fill="url(#synBgDark)" stroke="#334155" stroke-width="1" />
      <text x="47" y="14" fill="#94a3b8" font-size="7.5" font-weight="700" text-anchor="middle">RIT. PAVIM.</text>
      <text x="47" y="29" fill="#64748b" font-size="8.5" font-weight="600" text-anchor="middle">Sonda assente</text>
    </g>

    <!-- 6. CASETTA STILIZZATA (Aria Esterna vs Aria Interna + Pavimento Radiante) -->
    <!-- Pitched House Roof & Room Body -->
    <polygon points="210,742 20,790 400,790" fill="#1b283f" stroke="#10b981" stroke-width="2.2" stroke-linejoin="round" />
    <text x="210" y="778" fill="#10b981" font-size="10.5" font-weight="800" text-anchor="middle" letter-spacing="0.4">🏠 ABITAZIONE (Massetto Radiante)</text>

    <!-- Outdoor badge cleanly in open air between roof slope and return pipe -->
    <g transform="translate(244, 710)">
      <rect x="0" y="0" width="114" height="30" rx="8" fill="#0c1e36" stroke="#38bdf8" stroke-width="1.2" stroke-dasharray="4,3" />
      <text x="57" y="12" fill="#94a3b8" font-size="7.2" font-weight="700" text-anchor="middle">☁️ ARIA FUORI CASA</text>
      <text x="57" y="25" fill="#38bdf8" font-size="10.5" font-weight="800" text-anchor="middle">${m.oat}</text>
    </g>

    <rect x="34" y="790" width="352" height="166" rx="8" fill="#131c2e" stroke="#10b981" stroke-width="2" />

    <!-- Wall-Mounted BTicino Smarther Thermostat & Indoor Air Card -->
    <rect x="52" y="800" width="316" height="88" rx="8" fill="#0f172a" stroke="#334155" stroke-width="1.2" />
    ${svgThermostatWallIcon(64, 814)}
    <text x="102" y="816" fill="#38bdf8" font-size="8.8" font-weight="800">ARIA CASA (Corridoio · ${m.apStateBadge})</text>
    <text x="102" y="838" fill="#10b981" font-size="19" font-weight="800">${m.indoor}</text>
    <text x="180" y="837" fill="#94a3b8" font-size="8.6" font-weight="600">UR ${m.humidity}</text>

    <text x="64" y="861" fill="#94a3b8" font-size="8.2" font-weight="700">🎯 TARGET CASA:</text>
    <text x="148" y="861" fill="#fde047" font-size="11.2" font-weight="800">${m.targetRoomReal}</text>

    <text x="250" y="861" fill="#94a3b8" font-size="8.2" font-weight="700">MARGINE:</text>
    <text x="302" y="861" fill="#e2e8f0" font-size="10.5" font-weight="700">${m.deltaTargetStr}</text>

    <text x="210" y="880" fill="${m.pumpActive ? '#6ee7b7' : '#64748b'}" font-size="8.5" font-weight="700" text-anchor="middle">
      ${m.pumpActive ? "🔥 Rilancio attivo dal Puffer al massetto radiante" : "⏸ Rilancio spento — Puffer disaccoppiato dalla casa"}
    </text>

    <!-- Floor Slab & Radiant Serpentines Connected to Pipes at x=50 and x=370 -->
    <rect x="44" y="894" width="332" height="54" rx="6" fill="#0b1120" stroke="#334155" stroke-width="1" />
    <text x="210" y="906" fill="#64748b" font-size="7.5" font-weight="700" text-anchor="middle">SERPENTINA PAVIMENTO RADIANTE</text>
    <path d="M 50 908
             L 50 914
             L 354 914
             Q 364 920 354 926
             L 66 926
             Q 56 932 66 938
             L 370 938
             L 370 908"
          fill="none" stroke="${m.pumpActive ? '#ef4444' : '#334155'}" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round" />
  `;
}

// =========================================================================
// LANDSCAPE LAYOUT (1260 x 560) — Widescreen Industrial SCADA Schematic
// =========================================================================
function renderSynopticLandscape(m) {
  return `
    <rect x="0" y="0" width="1260" height="560" fill="#0c1322" rx="10" />

    <!-- TOP ATMOSPHERIC BAR: ARIA ESTERNA -->
    <rect x="20" y="10" width="1220" height="46" rx="10" fill="url(#skyGrad)" stroke="#38bdf8" stroke-width="1.3" stroke-dasharray="5,4" />
    ${svgCloudThermometerIcon(46, 33)}
    <text x="74" y="38" fill="#94a3b8" font-size="10.5" font-weight="700">ARIA ESTERNA (Sonda Climatica PdC):</text>
    <text x="305" y="39" fill="#38bdf8" font-size="17" font-weight="800">${m.oat}</text>
    <text x="415" y="37" fill="#cbd5e1" font-size="11" font-weight="600">|  Salto Casa–Fuori: <tspan fill="#10b981" font-weight="800">${m.deltaAirStr}</tspan></text>
    <text x="1222" y="37" fill="#94a3b8" font-size="10.5" font-weight="700" text-anchor="end">MODO: ${m.mode}  •  PROG: ${m.prog}  •  CURVA: ${m.slope}/${m.shift}</text>

    <!-- Dashed outdoor link to PdC -->
    <line x1="80" y1="56" x2="80" y2="70" stroke="#38bdf8" stroke-width="1.5" stroke-dasharray="3,2" />

    <!-- 1. PIPING CONNECTIONS -->
    <!-- Primary Supply (PdC -> P1 -> Puffer) -->
    <line x1="400" y1="168" x2="570" y2="168" class="flow-prim-hot" />
    ${svgArrow(432, 168, 1, 0, m.primPumpActive ? "#ef4444" : "#7f1d1d")}
    ${svgArrow(542, 168, 1, 0, m.primPumpActive ? "#ef4444" : "#7f1d1d")}
    <!-- Primary Return (Puffer -> PdC) -->
    <line x1="570" y1="450" x2="400" y2="450" class="flow-prim-cold" />
    ${svgArrow(525, 450, -1, 0, m.primPumpActive ? "#38bdf8" : "#1e3a5f")}
    ${svgArrow(445, 450, -1, 0, m.primPumpActive ? "#38bdf8" : "#1e3a5f")}

    <!-- Secondary Supply (Puffer -> Grundfos -> House radiant) -->
    <line x1="720" y1="168" x2="880" y2="168" class="flow-sec-hot" />
    ${svgArrow(752, 168, 1, 0, m.pumpActive ? "#ef4444" : "#7f1d1d")}
    ${svgArrow(852, 168, 1, 0, m.pumpActive ? "#ef4444" : "#7f1d1d")}
    <!-- Secondary Return (House -> Puffer) -->
    <line x1="880" y1="450" x2="720" y2="450" class="flow-sec-cold" />
    ${svgArrow(825, 450, -1, 0, m.pumpActive ? "#3b82f6" : "#1e3a5f")}
    ${svgArrow(765, 450, -1, 0, m.pumpActive ? "#3b82f6" : "#1e3a5f")}

    <!-- PIPE TAGS (Primary) -->
    <g transform="translate(425, 96)">
      <rect x="0" y="0" width="120" height="36" rx="6" fill="url(#synBgCard)" stroke="#ef4444" stroke-width="1.4" />
      <text x="60" y="13" fill="#94a3b8" font-size="8.5" font-weight="700" text-anchor="middle">T MANDATA PDC</text>
      <text x="60" y="29" fill="#ef4444" font-size="12.5" font-weight="800" text-anchor="middle">${m.supply}</text>
    </g>

    ${svgCirculator(485, 168, 22, m.iduWaterPumpActive, "spin-prim", m.iduWaterPumpActive ? "#10b981" : "#1e293b")}
    <text x="485" y="206" fill="#94a3b8" font-size="9" font-weight="700" text-anchor="middle">Circolatore IDU</text>
    <text x="485" y="221" fill="${m.iduWaterPumpActive ? '#34d399' : '#64748b'}" font-size="10.5" font-weight="800" text-anchor="middle">${m.iduWaterPumpText}</text>

    <g transform="translate(442, 258)">
      <rect x="0" y="0" width="86" height="36" rx="6" fill="url(#synBgDark)" stroke="#334155" stroke-width="1" />
      <text x="43" y="13" fill="#94a3b8" font-size="7.8" font-weight="700" text-anchor="middle">ΔT ACQUA PDC</text>
      <text x="43" y="29" fill="#f8fafc" font-size="11.2" font-weight="700" text-anchor="middle">${m.deltaPrimStr}</text>
    </g>

    ${svgBackupHeaterBlock(442, 302, 86, 30, m)}

    <g transform="translate(425, 464)">
      <rect x="0" y="0" width="120" height="36" rx="6" fill="url(#synBgCard)" stroke="#3b82f6" stroke-width="1.4" />
      <text x="60" y="13" fill="#94a3b8" font-size="8.5" font-weight="700" text-anchor="middle">T RITORNO PDC</text>
      <text x="60" y="29" fill="#38bdf8" font-size="12.5" font-weight="800" text-anchor="middle">${m.ret}</text>
    </g>

    <!-- 2. ZONE A: VITOCAL 111-S -->
    <rect x="20" y="70" width="380" height="474" rx="12" fill="#161f30" stroke="#38bdf8" stroke-width="2" />
    <text x="36" y="94" fill="#38bdf8" font-size="11.5" font-weight="800" letter-spacing="0.4">⚡ POMPA DI CALORE VIESSMANN (Vitocal 111-S)</text>

    <!-- Evaporator fan + Compressor + Mini ACS -->
    <rect x="34" y="106" width="108" height="106" rx="8" fill="url(#synBgDark)" stroke="${m.compColor}" stroke-width="1.3" />
    ${svgEvaporatorFan(88, 144, 24, m.oduFanActive)}
    <text x="88" y="185" fill="#94a3b8" font-size="8" font-weight="700" text-anchor="middle">COMPRESSORE</text>
    <text x="88" y="202" fill="${m.compColor}" font-size="11" font-weight="800" text-anchor="middle">${m.compStatusShort}</text>

    ${svgBadge(152, 106, 128, 50, "Pressione Gas Caldo", m.gasPress, "#ec4899")}
    ${svgBadge(152, 162, 128, 50, "Ventola ODU (Evap.)", m.oduFanText, m.oduFanActive ? "#34d399" : "#94a3b8")}

    ${svgMiniBoiler(290, 106, 96, 106, m.dhw)}

    ${svgBadge(34, 222, 170, 48, "T Gas Caldo", m.hotGas, "#f87171")}
    ${svgBadge(214, 222, 172, 48, "T Gas Liquido Frigo", m.liqGas, "#38bdf8")}

    ${svgBadge(34, 278, 170, 48, "T Gas Aspirazione", m.sucGas, "#93c5fd")}
    ${svgBadge(214, 278, 172, 48, "Sonda Esterna OAT", m.oat, "#f59e0b")}

    ${svgBadge(34, 334, 112, 48, "⚡ P_in (Assorb.)", m.pInStr, "#fde047")}
    ${svgBadge(154, 334, 112, 48, "🔥 Resa Istant.", m.pResaStr, "#fb923c")}
    ${svgBadge(274, 334, 112, 48, "📈 COP Istant.", m.copInstStr, m.copInstColor)}

    ${svgBadge(34, 390, 170, 48, "Ore Compressore", m.compHours, "#e2e8f0")}
    ${svgBadge(214, 390, 172, 48, "Avvii Totali", m.compStarts, "#e2e8f0")}

    ${svgBadge(34, 446, 170, 48, "Curva Climatica", `Slp ${m.slope} | Shf ${m.shift}`, "#60a5fa")}
    ${svgBadge(214, 446, 172, 48, "Programma Attivo", m.prog, "#a78bfa")}

    <rect x="34" y="502" width="352" height="30" rx="6" fill="#0f172a" stroke="#334155" />
    <text x="210" y="521" fill="#94a3b8" font-size="9" font-weight="700" text-anchor="middle">COP Stag. WO1C: <tspan fill="#10b981" font-weight="800">${m.copH} / ${m.copTot}</tspan>  |  MODO: ${m.mode}</text>

    <!-- 3. ZONE B: PUFFER INERZIALE 150 L (+ SCADA Anti-Stacco 7209 Gauge) -->
    <rect x="570" y="102" width="150" height="414" rx="28" fill="url(#pufferGrad)" stroke="#f59e0b" stroke-width="2.5" />
    <text x="645" y="134" fill="#f59e0b" font-size="12.5" font-weight="800" text-anchor="middle">PUFFER 150 L</text>
    <text x="645" y="149" fill="#94a3b8" font-size="8.5" text-anchor="middle">(Sensore WO1C)</text>

    <rect x="582" y="162" width="126" height="54" rx="8" fill="#0f172a" stroke="#f59e0b" stroke-width="1.3" />
    <text x="645" y="179" fill="#94a3b8" font-size="7.8" font-weight="700" text-anchor="middle">SONDA ACCUMULO</text>
    <text x="645" y="205" fill="#fbbf24" font-size="16" font-weight="800" text-anchor="middle">${m.buffer}</text>

    <rect x="582" y="222" width="126" height="60" rx="8" fill="#0f172a" stroke="#e879f9" stroke-width="1.3" />
    <text x="645" y="239" fill="#e879f9" font-size="7.6" font-weight="700" text-anchor="middle">🎯 TARGET ACQUA</text>
    <text x="645" y="263" fill="#f0abfc" font-size="15" font-weight="800" text-anchor="middle">${m.targetWaterVal}</text>
    <text x="645" y="276" fill="#94a3b8" font-size="6.6" text-anchor="middle">${m.targetWaterSub}</text>

    ${svgPufferAntiStaccoLandscape(580, 290, 130, 154, m.wo1cGauge)}

    <text x="645" y="484" fill="#64748b" font-size="8.2" font-weight="700" text-anchor="middle">Disaccoppiatore Idraulico</text>
    <text x="645" y="497" fill="#64748b" font-size="8.2" text-anchor="middle">Primario / Secondario</text>

    <!-- 4. CIRCOLATORE GRUNDFOS -->
    ${svgCirculator(800, 168, 24, m.pumpActive, "spin-gf", m.pumpColor)}
    <text x="800" y="132" fill="#94a3b8" font-size="9.5" font-weight="700" text-anchor="middle">Circolatore Grundfos</text>
    <text x="800" y="210" fill="${m.pumpActive ? '#10b981' : '#94a3b8'}" font-size="10.5" font-weight="800" text-anchor="middle">${m.pumpStatusShort}</text>

    <g transform="translate(744, 464)">
      <rect x="0" y="0" width="112" height="36" rx="6" fill="url(#synBgDark)" stroke="#334155" stroke-width="1" />
      <text x="56" y="13" fill="#94a3b8" font-size="8" font-weight="700" text-anchor="middle">RITORNO RADIANTE</text>
      <text x="56" y="28" fill="#64748b" font-size="8.5" font-weight="600" text-anchor="middle">Sonda non presente</text>
    </g>

    <!-- 5. ZONE C: CASETTA STILIZZATA (Interno vs Esterno + Massetto Radiante) -->
    <polygon points="1060,78 866,132 1254,132" fill="#1b283f" stroke="#10b981" stroke-width="2.2" stroke-linejoin="round" />
    <text x="1060" y="118" fill="#10b981" font-size="11.5" font-weight="800" text-anchor="middle">🏠 ABITAZIONE (Interno vs Esterno)</text>

    <!-- Outdoor badge cleanly outside right roof slope -->
    <g transform="translate(1120, 64)">
      <rect x="0" y="0" width="124" height="32" rx="8" fill="#0c1e36" stroke="#38bdf8" stroke-width="1.2" stroke-dasharray="4,3" />
      <text x="62" y="13" fill="#94a3b8" font-size="7.5" font-weight="700" text-anchor="middle">☁️ ARIA ESTERNA</text>
      <text x="62" y="26" fill="#38bdf8" font-size="11" font-weight="800" text-anchor="middle">${m.oat}</text>
    </g>

    <rect x="880" y="132" width="360" height="412" rx="10" fill="#131c2e" stroke="#10b981" stroke-width="2" />

    <!-- Internal pipe drop along left inner wall from y=168 to radiant slab y=424 -->
    <line x1="880" y1="168" x2="906" y2="168" class="flow-sec-hot" />
    <line x1="906" y1="168" x2="906" y2="424" class="flow-sec-hot" />
    <line x1="906" y1="450" x2="880" y2="450" class="flow-sec-cold" />

    <!-- BTicino Smarther Card inside room -->
    <rect x="922" y="146" width="302" height="236" rx="10" fill="#0f172a" stroke="#10b981" stroke-width="1.4" />
    ${svgThermostatWallIcon(938, 162)}
    <text x="976" y="172" fill="#38bdf8" font-size="10.5" font-weight="800">BTICINO SMARTHER (Corridoio)</text>
    <text x="976" y="187" fill="#94a3b8" font-size="8.5" font-weight="600">Sensore Aria Interna Casa</text>

    ${svgBadge(936, 202, 132, 50, "Aria Interna", m.indoor, "#10b981")}
    ${svgBadge(1078, 202, 132, 50, "Umidità Relativa", m.humidity, "#60a5fa")}
    ${svgBadge(936, 260, 132, 50, "Target Casa Reale", m.targetRoomReal, "#fde047")}
    ${svgBadge(1078, 260, 132, 50, "Regia Attiva", m.apStateBadge, "#c084fc")}

    <!-- Relay Banner inside house -->
    <rect x="936" y="320" width="274" height="50" rx="8" fill="#161f30" stroke="${m.pumpActive ? '#10b981' : '#334155'}" stroke-width="1.3" />
    <text x="1073" y="341" fill="${m.pumpActive ? '#10b981' : '#94a3b8'}" font-size="11.5" font-weight="800" text-anchor="middle">
      ${m.pumpActive ? "⚡ CONSENSO POMPA ATTIVO" : "⏸ NESSUNA RICHIESTA (Standby)"}
    </text>
    <text x="1073" y="359" fill="#64748b" font-size="8.5" text-anchor="middle">
      ${m.pumpActive ? "Calore trasferito al massetto radiante" : "Puffer disaccoppiato dall'abitazione"}
    </text>

    <!-- Underfloor Radiant Floor Slab (connected to pipes!) -->
    <rect x="896" y="400" width="328" height="128" rx="8" fill="#0b1120" stroke="#334155" stroke-width="1.2" />
    <text x="1060" y="416" fill="#64748b" font-size="8.5" font-weight="700" text-anchor="middle">SERPENTINE PAVIMENTO RADIANTE</text>
    <path d="M 906 424
             L 1200 424
             Q 1214 432 1200 440
             L 928 440
             Q 914 448 928 456
             L 1200 456
             Q 1214 464 1200 472
             L 928 472
             Q 914 480 928 488
             L 1200 488
             Q 1214 498 1200 508
             L 906 508
             L 906 450"
          fill="none" stroke="${m.pumpActive ? '#ef4444' : '#334155'}" stroke-width="4" stroke-linecap="round" stroke-linejoin="round" />
  `;
}

// =========================================================================
// REUSABLE SCADA SVG PRIMITIVES
// =========================================================================
function svgBadge(x, y, w, h, label, value, color) {
  return `
    <g transform="translate(${x}, ${y})">
      <rect x="0" y="0" width="${w}" height="${h}" rx="6" fill="url(#synBgDark)" stroke="#334155" stroke-width="1" />
      <text x="8" y="14" fill="#94a3b8" font-size="7.8" font-weight="700" text-anchor="start">${label.toUpperCase()}</text>
      <text x="8" y="${h - 10}" fill="${color}" font-size="12.5" font-weight="800" text-anchor="start">${value}</text>
    </g>
  `;
}

function svgCirculator(cx, cy, r, active, spinClass, fillCol) {
  const border = active ? "#ffffff" : "#64748b";
  const safeFill = (!active && (fillCol === "#1e293b" || !fillCol)) ? "url(#synBgPumpOff)" : fillCol;
  const bLen = Math.round(r * 0.58);
  const hubR = Math.max(4, Math.round(r * 0.28));
  return `
    <g transform="translate(${cx}, ${cy})">
      <circle cx="0" cy="0" r="${r}" fill="${safeFill}" stroke="${border}" stroke-width="2.2" />
      <g class="${spinClass}">
        <line x1="-${bLen}" y1="0" x2="${bLen}" y2="0" stroke="#ffffff" stroke-width="2.4" stroke-linecap="round" />
        <line x1="0" y1="-${bLen}" x2="0" y2="${bLen}" stroke="#ffffff" stroke-width="2.4" stroke-linecap="round" />
      </g>
      <circle cx="0" cy="0" r="${hubR}" fill="url(#synBgDark)" stroke="#ffffff" stroke-width="1.4" />
    </g>
  `;
}

function svgEvaporatorFan(cx, cy, r, active) {
  const col = active ? "#38bdf8" : "#475569";
  return `
    <g transform="translate(${cx}, ${cy})">
      <circle cx="0" cy="0" r="${r}" fill="url(#synBgDeep)" stroke="${col}" stroke-width="1.6" stroke-dasharray="3,2" />
      <g class="spin-fan">
        <path d="M 0 0 C -5 -14 7 -18 8 -7 C 9 -2 3 0 0 0 Z" fill="${col}" />
        <path d="M 0 0 C 14 2 14 14 4 11 C -1 9 -1 3 0 0 Z" fill="${col}" />
        <path d="M 0 0 C -11 10 -18 0 -10 -7 C -6 -10 -1 -3 0 0 Z" fill="${col}" />
      </g>
      <circle cx="0" cy="0" r="4" fill="url(#synBgDark)" stroke="#e2e8f0" stroke-width="1.2" />
    </g>
  `;
}

function svgMiniBoiler(x, y, w, h, tempStr) {
  const cx = x + w / 2;
  return `
    <g>
      <rect x="${x}" y="${y}" width="${w}" height="${h}" rx="14" fill="url(#synBgDark)" stroke="#c084fc" stroke-width="1.4" />
      <text x="${cx}" y="${y + 15}" fill="#c084fc" font-size="8" font-weight="800" text-anchor="middle">BOLLITORE ACS</text>
      <text x="${cx}" y="${y + 26}" fill="#94a3b8" font-size="7.5" text-anchor="middle">220 Litri</text>
      <path d="M ${cx - 18} ${y + 36} Q ${cx + 22} ${y + 42} ${cx - 18} ${y + 48} Q ${cx + 22} ${y + 54} ${cx - 18} ${y + 60}"
            fill="none" stroke="#a855f7" stroke-width="2" stroke-linecap="round" opacity="0.7" />
      <text x="${cx}" y="${y + h - 12}" fill="#e9d5ff" font-size="13.5" font-weight="800" text-anchor="middle">${tempStr}</text>
    </g>
  `;
}

function svgCloudThermometerIcon(cx, cy) {
  return `
    <g transform="translate(${cx}, ${cy})">
      <path d="M -14 6 C -18 6 -20 2 -18 -2 C -16 -6 -10 -7 -7 -4 C -4 -11 7 -11 10 -3 C 15 -3 18 1 16 5 C 15 7 12 7 9 7 L -14 7 Z"
            fill="#1e3a5f" stroke="#38bdf8" stroke-width="1.4" />
      <rect x="6" y="-8" width="5" height="14" rx="2.5" fill="url(#synBgDark)" stroke="#f59e0b" stroke-width="1.2" />
      <circle cx="8.5" cy="7" r="4" fill="#f59e0b" />
    </g>
  `;
}

function svgThermostatWallIcon(x, y) {
  return `
    <g transform="translate(${x}, ${y})">
      <rect x="0" y="0" width="26" height="26" rx="5" fill="url(#synBgPumpOff)" stroke="#38bdf8" stroke-width="1.4" />
      <rect x="4" y="5" width="18" height="10" rx="2" fill="url(#synBgDeep)" />
      <circle cx="13" cy="20" r="2" fill="#10b981" />
    </g>
  `;
}

function svgArrow(x, y, dx, dy, color) {
  const size = 5;
  let pts = "";
  if (dx > 0) pts = `${x - size},${y - size} ${x + size},${y} ${x - size},${y + size}`;
  else if (dx < 0) pts = `${x + size},${y - size} ${x - size},${y} ${x + size},${y + size}`;
  else if (dy > 0) pts = `${x - size},${y - size} ${x},${y + size} ${x + size},${y - size}`;
  else pts = `${x - size},${y + size} ${x},${y - size} ${x + size},${y + size}`;
  return `<polygon points="${pts}" fill="${color}" />`;
}

function svgBackupHeaterBlock(x, y, w, h, m) {
  const bg = m.rodActive ? "url(#synBgRodOn)" : "url(#synBgDark)";
  return `
    <g transform="translate(${x}, ${y})">
      <rect x="0" y="0" width="${w}" height="${h}" rx="6" fill="${bg}" stroke="${m.rodBorder}" stroke-width="${m.rodActive ? 1.5 : 1}" />
      <text x="${w / 2}" y="11" fill="#94a3b8" font-size="6.8" font-weight="700" text-anchor="middle">RESIST. S1/S2</text>
      <text x="${w / 2}" y="${h - 5}" fill="${m.rodColor}" font-size="8.6" font-weight="800" text-anchor="middle">${m.rodStatusCompact}</text>
    </g>
  `;
}

// =========================================================================
// LIVE WO1C ANTI-STACCO (7209) & HYSTERESIS (7203) / DEFROST BPHE GAUGE
// Verified 3-condition AND-gate cutoff law on Vitocal 111-S logs:
//   WO1C trips OFF (pause) only when ALL THREE converge while pushing:
//     1) LWT >= Tgt_eff + 3.85 K  (primary exchanger outlet ceiling)
//     2) BUF >= Tgt_eff + 2.20 K  (top buffer ceiling while Mod >= 60% / rising)
//     3) EWT >= Tgt_eff - 0.35 K  (bottom return absorption saturation)
//   - 7203 restart occurs when BUF <= Tgt_eff - 5.0 K
//   - Defrost BPHE guard: LWT >= 12.0 C, BUF >= 17.0 C
// =========================================================================
function _sampleTargetLwt(s) {
  if (!s) return null;
  if (s.target_supply_temp_c != null && !isNaN(Number(s.target_supply_temp_c))) {
    return Number(s.target_supply_temp_c);
  }
  if (typeof computeVitocalTargetLwt === "function") {
    return computeVitocalTargetLwt(s, String(s.active_program || "").toLowerCase() === "standby");
  }
  return null;
}

function _computeEffectiveDampedTarget(d, samplesList) {
  const inst = _sampleTargetLwt(d);
  if (!Array.isArray(samplesList) || !samplesList.length) return inst;
  const tgts = [];
  const start = Math.max(0, samplesList.length - 3);
  for (let i = start; i < samplesList.length; i++) {
    const si = samplesList[i];
    if (!si || si.viessmann_ok === false || String(si.active_program || "").toLowerCase() === "standby") continue;
    const t = _sampleTargetLwt(si);
    if (t != null) tgts.push(t);
  }
  if (!tgts.length) return inst;
  const mean = tgts.reduce((a, b) => a + b, 0) / tgts.length;
  return inst != null ? (0.75 * inst + 0.25 * mean) : mean;
}

const WO1C_7204_43C_MS = Date.parse("2026-12-04T16:40:00Z"); // 7204 raised 40 -> 43 C in box
const WO1C_7209_2K_MS = Date.parse("2026-12-06T15:00:00Z");  // 7209 raised 0 -> 20 (+2.0 K) in box

function _evalOfficialWo1cStop(tsMs, targetLwt, buf, ewt) {
  const safeTs = (typeof tsMs === "number" && !isNaN(tsMs)) ? tsMs : Date.now();
  const hyst7209K = safeTs >= WO1C_7209_2K_MS ? 2.0 : 0.0;
  const maxBuf7204C = safeTs >= WO1C_7204_43C_MS ? 43.0 : 40.0;
  const ceilEwt = targetLwt + hyst7209K;
  const remBuf7209 = targetLwt - buf;
  const remEwt7209 = ewt != null ? (ceilEwt - ewt) : remBuf7209;
  const margin7209 = Math.max(remBuf7209, remEwt7209);
  const margin7204 = maxBuf7204C - buf;
  const limitingBy7204 = margin7204 < margin7209;
  const rawMargin = Math.min(margin7209, margin7204);
  const ceilStopC = Math.round(Math.min(maxBuf7204C, ceilEwt) * 10) / 10;
  return {
    hyst7209K,
    maxBuf7204C,
    ceilEwt,
    remBuf7209,
    remEwt7209,
    margin7209,
    margin7204,
    limitingBy7204,
    rawMargin,
    ceilStopC,
  };
}

function computeLastCyclePeak7209(samplesList) {
  if (!Array.isArray(samplesList) || samplesList.length === 0) return null;
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  let foundActive = false;
  let lastActiveMs = null;
  let best = null;

  for (let i = samplesList.length - 1; i >= 0; i--) {
    const s = samplesList[i];
    if (!s || !s.timestamp_utc || s.viessmann_ok === false) continue;
    const tMs = new Date(s.timestamp_utc).getTime();
    if (isNaN(tMs)) continue;

    const mod = s.compressor_modulation_percent != null ? Number(s.compressor_modulation_percent) : 0;
    const active = (s.compressor_active === 1) || (mod > 0);
    const phase = String(s.compressor_phase || "").toLowerCase();

    if (!active) {
      if (foundActive && lastActiveMs != null && (lastActiveMs - tMs) > 45 * 60000) {
        break; // Reached standby before this cycle started
      }
      continue;
    }

    foundActive = true;
    lastActiveMs = tMs;
    if (phase.includes("defrost") || phase === "unreachable") continue;
    const isDhwS = (typeof window !== "undefined" && typeof window.isDhwChargingSampleJs === "function")
      ? window.isDhwChargingSampleJs(s)
      : Boolean(s.dhw_charging_active === true);
    if (isDhwS) continue;

    const buf = s.buffer_temp_c != null ? Number(s.buffer_temp_c) : null;
    const ewt = s.pdc_return_temp_c != null ? Number(s.pdc_return_temp_c) : null;
    const tgt = _computeEffectiveDampedTarget(s, samplesList.slice(Math.max(0, i - 25), i + 1));
    if (buf == null || tgt == null) continue;

    const ev = _evalOfficialWo1cStop(tMs, tgt, buf, ewt);
    const marginOffC = Math.round(Math.max(0, ev.rawMargin) * 10) / 10;
    const sat7209 = clamp((4.5 - ev.margin7209) / 4.5, 0.05, 1.0);
    const sat7204 = clamp((4.5 - ev.margin7204) / 4.5, 0.05, 1.0);
    const pct = Math.round(clamp(Math.max(sat7209, sat7204), 0.05, 1.0) * 100);

    if (!best || pct > best.maxPct) {
      const dt = new Date(tMs);
      const dd = String(dt.getDate()).padStart(2, "0");
      const mm = String(dt.getMonth() + 1).padStart(2, "0");
      const hh = String(dt.getHours()).padStart(2, "0");
      const mi = String(dt.getMinutes()).padStart(2, "0");
      best = {
        maxPct: pct,
        maxTone: marginOffC <= 0.6 ? "danger" : (marginOffC <= 1.5 ? "warn" : "safe"),
        satBufPct: Math.round(sat7209 * 100),
        satEwtPct: Math.round(clamp((4.5 - ev.remEwt7209) / 4.5, 0.05, 1.0) * 100),
        marginOffC,
        marginBuf: ev.remBuf7209,
        marginEwt: ev.remEwt7209,
        buf,
        ewt,
        tgt,
        hyst7209K: ev.hyst7209K,
        maxBuf7204C: ev.maxBuf7204C,
        mod,
        timeStr: `${dd}/${mm} ${hh}:${mi}`,
        shortTime: `${hh}:${mi}`,
      };
    }
  }
  return best;
}

function computeWo1cCutoffMargin(d, samplesList, options = {}) {
  const skipLastPeak = Boolean(options && options.skipLastPeak);
  const skipTrend = Boolean(options && options.skipTrend);
  const lastPeak = skipLastPeak ? null : computeLastCyclePeak7209(samplesList);
  if (!d) {
    return {
      mode: "standby",
      title: "🛡️ Anti-Stacco WO1C",
      badge: "STANDBY",
      tone: "idle",
      pct: 0,
      pctLabel: "STBY",
      satBufPct: 0,
      satEwtPct: 0,
      marginOffC: null,
      ceilLwt: null,
      lastPeak,
      summary: "In attesa dati telemetrici...",
      chips: [],
    };
  }

  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  const progLower = String(d.active_program || "standby").toLowerCase();
  const phaseLower = String(d.compressor_phase || "off").toLowerCase();
  const modNum = d.compressor_modulation_percent != null ? Number(d.compressor_modulation_percent) : 0;
  const compActive = (d.compressor_active === 1) || (modNum > 0);
  const isDefrost = phaseLower.includes("defrost");
  const isDhwNow = (typeof window !== "undefined" && typeof window.isDhwChargingSampleJs === "function")
    ? window.isDhwChargingSampleJs(d)
    : Boolean(d.dhw_charging_active === true);
  const isOffline = d.viessmann_ok === false || phaseLower === "unreachable";

  if (isOffline) {
    return {
      mode: "offline",
      title: "📡 Comunicazione Offline",
      badge: "OFFLINE",
      tone: "idle",
      pct: 0,
      pctLabel: "N/D",
      satBufPct: 0,
      satEwtPct: 0,
      marginOffC: null,
      ceilLwt: null,
      lastPeak,
      summary: "Comunicazione assente o gateway fermo: stato PdC non leggibile in questo istante.",
      chips: [],
    };
  }

  const buf = d.buffer_temp_c != null ? Number(d.buffer_temp_c) : null;
  const ewt = d.pdc_return_temp_c != null ? Number(d.pdc_return_temp_c) : null;
  const lwt = d.pdc_supply_temp_c != null ? Number(d.pdc_supply_temp_c) : null;

  const apSt = (typeof cmdState !== "undefined" && cmdState.lastAutopilotState) ? cmdState.lastAutopilotState : null;
  let targetLwt = _computeEffectiveDampedTarget(d, samplesList);
  if (targetLwt == null && apSt && apSt.calculated_target_lwt_c != null) {
    targetLwt = Number(apSt.calculated_target_lwt_c);
  }

  // Standby: PdC off and outside active heating schedule -> show standby state + last cycle peak memory!
  if (!compActive && progLower === "standby") {
    const pkIcon = lastPeak ? (lastPeak.maxPct >= 85 ? "🔴" : (lastPeak.maxPct >= 64 ? "🟡" : "🟢")) : "⏸";
    const stbySummary = lastPeak
      ? `PdC a riposo. Ultimo ciclo (${lastPeak.timeStr}): picco saturazione ${lastPeak.maxPct}% (marg. min ${lastPeak.marginOffC.toFixed(1)} K).`
      : "PdC in standby: il tachimetro si accende in tempo reale appena parte il compressore.";
    return {
      mode: "standby",
      title: "🛡️ Anti-Stacco WO1C (7209)",
      badge: lastPeak ? `STANDBY · ULT. PICCO ${pkIcon} ${lastPeak.maxPct}%` : "STANDBY (attivo in marcia)",
      tone: "idle",
      level: "neutral",
      pct: 0,
      pctLabel: "OFF",
      ghostPct: lastPeak ? lastPeak.maxPct : null,
      ghostTone: lastPeak ? lastPeak.maxTone : "idle",
      satBufPct: lastPeak ? lastPeak.satBufPct : 0,
      satEwtPct: lastPeak ? lastPeak.satEwtPct : 0,
      marginBuf: null,
      marginEwt: null,
      modNum: 0,
      lastPeak,
      summary: stbySummary,
      headline: "Standby",
      detail: stbySummary,
      chips: lastPeak
        ? [
            {
              lbl: `Picco Testa (${lastPeak.shortTime})`,
              val: `${lastPeak.buf.toFixed(1)}° / ${lastPeak.maxBuf7204C ? lastPeak.maxBuf7204C.toFixed(0) : "43"}°`,
              sub: `Tgt ${lastPeak.tgt.toFixed(1)}° (${lastPeak.marginBuf >= 0 ? "+" : ""}${lastPeak.marginBuf.toFixed(1)} K vs Tgt)`,
            },
            {
              lbl: `Picco Fondo (${lastPeak.shortTime})`,
              val: lastPeak.ewt != null ? `${lastPeak.ewt.toFixed(1)}° / ${(lastPeak.tgt + (lastPeak.hyst7209K || 0)).toFixed(1)}°` : "--",
              sub: lastPeak.marginEwt != null ? `Marg. ${lastPeak.marginEwt >= 0 ? "+" : ""}${lastPeak.marginEwt.toFixed(1)} K (7209)` : "--",
            },
            {
              lbl: "Puffer Ora (Riposo)",
              val: buf != null ? `BUF ${buf.toFixed(1)} °C` : "--",
              sub: `Ult. picco: Mod ${lastPeak.mod.toFixed(0)}% · Sat ${lastPeak.maxPct}%`,
            },
          ]
        : [
            { lbl: "Puffer Attuale", val: buf != null ? `${buf.toFixed(1)} °C` : "--", sub: "Macchina a riposo" },
            { lbl: "Ritorno Attuale", val: ewt != null ? `${ewt.toFixed(1)} °C` : "--", sub: "Circolatori fermi" },
            { lbl: "Soglia WO1C", val: "EWT > Tgt+7209 | BUF ≥ 43°", sub: "Attivo a compressore ON" },
          ],
    };
  }

  // Compute real trend over the last 2.5 - 10 min from telemetry history
  let dBufPerMin = null;
  let dEwtPerMin = null;
  let dModPerMin = null;
  if (!skipTrend && Array.isArray(samplesList) && samplesList.length >= 2 && d.timestamp_utc) {
    const nowMs = new Date(d.timestamp_utc).getTime();
    if (!isNaN(nowMs)) {
      let ref = null;
      for (let i = samplesList.length - 2; i >= 0; i--) {
        const s = samplesList[i];
        if (!s || !s.timestamp_utc) continue;
        const tMs = new Date(s.timestamp_utc).getTime();
        if (isNaN(tMs)) continue;
        const dtMin = (nowMs - tMs) / 60000.0;
        if (dtMin >= 2.5 && dtMin <= 12.0) {
          ref = { s, dtMin };
          break;
        }
        if (dtMin > 12.0) break;
      }
      if (ref && ref.dtMin > 0) {
        if (buf != null && ref.s.buffer_temp_c != null) {
          dBufPerMin = (buf - Number(ref.s.buffer_temp_c)) / ref.dtMin;
        }
        if (ewt != null && ref.s.pdc_return_temp_c != null) {
          dEwtPerMin = (ewt - Number(ref.s.pdc_return_temp_c)) / ref.dtMin;
        }
        if (ref.s.compressor_modulation_percent != null) {
          dModPerMin = (modNum - Number(ref.s.compressor_modulation_percent)) / ref.dtMin;
        }
      }
    }
  }

  // Case A: Defrost active -> Show live BPHE safety reserve (LWT >= 12 C, BUF >= 17 C)
  if (isDefrost) {
    const lwtMarg = lwt != null ? (lwt - 12.0) : null;
    const bufMarg = buf != null ? (buf - 17.0) : null;
    const stressPct = lwt != null ? Math.round(clamp((22.0 - lwt) / 10.0, 0.08, 1.0) * 100) : 50;
    let tone = "defrost";
    let badge = "❄️ DEFROST · BPHE OK";
    let summary = "Sbrinamento in corso: riserva termica scambiatore BPHE nella fascia sicura.";
    if ((lwtMarg != null && lwtMarg < 0.5) || (bufMarg != null && bufMarg < -1.0)) {
      tone = "danger";
      badge = "🔴 DEFROST · BPHE CRITICO";
      summary = "Acqua BPHE sotto margine prudenziale 12 °C (blocco hardware WO1C AA solo sotto soglia antigelo condensatore, riavvio ≥ 15 °C).";
    } else if ((lwtMarg != null && lwtMarg < 2.0) || (bufMarg != null && bufMarg < 0.5)) {
      tone = "warn";
      badge = "⚠️ DEFROST · BPHE IN CALO";
      summary = "Sbrinamento profondo: monitorare LWT minima (soglia sicurezza ≥ 12.0 °C).";
    }
    return {
      mode: "defrost",
      title: "❄️ Riserva BPHE Sbrinamento (Live)",
      badge,
      tone,
      pct: stressPct,
      pctLabel: lwt != null ? `${lwt.toFixed(1)}°` : "--",
      satBufPct: bufMarg != null ? Math.round(clamp((6.0 - bufMarg) / 6.0, 0.05, 1.0) * 100) : 40,
      satEwtPct: lwtMarg != null ? Math.round(clamp((10.0 - lwtMarg) / 10.0, 0.05, 1.0) * 100) : 40,
      marginBuf: bufMarg,
      marginEwt: lwtMarg,
      modNum,
      lastPeak,
      summary,
      chips: [
        {
          lbl: "Mandata BPHE (LWT)",
          val: lwt != null ? `${lwt.toFixed(1)}° / min 12.0°` : "--",
          sub: lwtMarg != null ? `Marg. ${lwtMarg >= 0 ? "+" : ""}${lwtMarg.toFixed(1)} K` : "Soglia guardia 12.0 °C",
        },
        {
          lbl: "Puffer 150L (BUF)",
          val: buf != null ? `${buf.toFixed(1)}° / min 17.0°` : "--",
          sub: bufMarg != null ? `Marg. ${bufMarg >= 0 ? "+" : ""}${bufMarg.toFixed(1)} K` : "Riserva accumulo",
        },
        {
          lbl: "Fase & Ritorno",
          val: `Mod ${modNum.toFixed(0)}% · Defrost`,
          sub: ewt != null ? `EWT ${ewt.toFixed(1)}°C · Vent. ODU ${d.primary_pump_rotation_percent ?? 0}%` : "Inversione 4-vie",
        },
      ],
    };
  }

  // Case A2: Active DHW charging -> 3-way valve is on domestic hot water tank, 7209 buffer cutoff is suspended
  if (compActive && isDhwNow) {
    const dhwT = d.dhw_storage_temp_c != null ? Number(d.dhw_storage_temp_c) : null;
    const dhwSp = d.dhw_setpoint_c != null ? Number(d.dhw_setpoint_c) : null;
    const dhwSummary = (dhwT != null && dhwSp != null)
      ? `Valvola 3-vie deviata su ACS (${dhwT.toFixed(1)}° → ${dhwSp.toFixed(0)}°C): controllo anti-stacco 7209 sul puffer sospeso fino al rientro su riscaldamento.`
      : "Valvola 3-vie deviata sul bollitore ACS: controllo anti-stacco 7209 sul puffer sospeso.";
    return {
      mode: "dhw",
      title: "🚿 Carica Bollitore ACS (7209 sospeso)",
      badge: "CARICA ACS · 7209 SOSPESO",
      tone: "idle",
      level: "neutral",
      pct: 0,
      pctLabel: "ACS",
      ghostPct: lastPeak ? lastPeak.maxPct : null,
      ghostTone: lastPeak ? lastPeak.maxTone : "idle",
      satBufPct: 0,
      satEwtPct: 0,
      marginBuf: null,
      marginEwt: null,
      marginOffC: null,
      ceilLwt: null,
      modNum,
      lastPeak,
      summary: dhwSummary,
      headline: "Carica ACS attiva",
      detail: dhwSummary,
      chips: [
        {
          lbl: "Bollitore ACS",
          val: (dhwT != null && dhwSp != null) ? `${dhwT.toFixed(1)}° / ${dhwSp.toFixed(0)}°C` : "--",
          sub: d.dhw_onetime_charge_active === true ? "Antilegionella / Carica 1×" : "Priorità sanitaria attiva",
        },
        {
          lbl: "Mandata / Ritorno ACS",
          val: (lwt != null && ewt != null) ? `${lwt.toFixed(1)}° / ${ewt.toFixed(1)}°C` : "--",
          sub: `Mod ${modNum.toFixed(0)}% · 3-vie su ACS`,
        },
        {
          lbl: "Puffer 150L (in attesa)",
          val: buf != null ? `${buf.toFixed(1)} °C` : "--",
          sub: "7209 in pausa su ACS",
        },
      ],
    };
  }

  // Case B: Paused / Off / Preparing inside active heating schedule -> WO1C 7203 restart countdown
  if (!compActive && progLower !== "standby") {
    const restartThr = targetLwt != null ? (targetLwt - 5.0) : null;
    const distRestart = (buf != null && restartThr != null) ? (buf - restartThr) : null;
    const coolPct = (buf != null && targetLwt != null)
      ? Math.round(clamp(((targetLwt + 2.5) - buf) / 7.5, 0.05, 1.0) * 100)
      : 50;
    let etaTxt = "";
    if (distRestart != null && distRestart > 0 && dBufPerMin != null && dBufPerMin < -0.05) {
      const mins = Math.max(1, Math.round(distRestart / (-dBufPerMin)));
      if (mins <= 45) etaTxt = ` · riavvio stimato ~${mins} min`;
    }
    const isPrep = phaseLower === "preparing";
    const pauseSummary = isPrep
      ? "Puffer sceso a soglia 7203: compressore in fase di preparazione / riavvio."
      : (distRestart != null && restartThr != null
        ? `Pausa WO1C: riaccensione a BUF ≤ ${restartThr.toFixed(1)} °C (mancano ${Math.max(0, distRestart).toFixed(1)} K${etaTxt}).`
        : "Compressore in pausa termostatica all'interno della fascia attiva.");
    return {
      mode: "pause",
      title: isPrep ? "⏳ Avviamento Compressore WO1C" : "⏸️ Pausa Isteresi WO1C (7203)",
      badge: isPrep ? "AVVIAMENTO..." : "PAUSA 7203",
      tone: "pause",
      level: isPrep ? "amber" : (distRestart != null && distRestart <= 1.2 ? "amber" : "green"),
      pct: isPrep ? 96 : coolPct,
      pctLabel: distRestart != null ? `${distRestart <= 0 ? "0.0" : distRestart.toFixed(1)}K` : "--",
      satBufPct: isPrep ? 96 : coolPct,
      satEwtPct: coolPct,
      marginBuf: distRestart,
      marginEwt: null,
      marginOffC: distRestart != null ? Math.round(Math.max(0, distRestart) * 10) / 10 : null,
      ceilLwt: restartThr != null ? Math.round(restartThr * 10) / 10 : null,
      modNum: 0,
      lastPeak,
      summary: pauseSummary,
      headline: isPrep ? "Avvio imminente" : `Riavvio ≤ ${restartThr != null ? restartThr.toFixed(1) : "--"}°${etaTxt}`,
      detail: pauseSummary,
      chips: [
        {
          lbl: "Puffer (BUF) → Riavvio",
          val: (buf != null && restartThr != null) ? `${buf.toFixed(1)}° → ${restartThr.toFixed(1)}°` : "--",
          sub: distRestart != null ? `Restano ${Math.max(0, distRestart).toFixed(1)} K (7203)` : "Isteresi −5.0 K",
        },
        {
          lbl: "Fondo / Ritorno (EWT)",
          val: (ewt != null && targetLwt != null) ? `${ewt.toFixed(1)}° / Tgt ${targetLwt.toFixed(1)}°` : "--",
          sub: (ewt != null && targetLwt != null) ? `Δ ${(ewt - targetLwt) >= 0 ? "+" : ""}${(ewt - targetLwt).toFixed(1)} K` : "--",
        },
        {
          lbl: "Scarico Puffer",
          val: dBufPerMin != null ? `${dBufPerMin >= 0 ? "+" : ""}${dBufPerMin.toFixed(2)} °C/m` : "In attesa trend",
          sub: d.grundfos_pump_active === 1 ? "Grundfos ON (scarica casa)" : "Grundfos OFF",
        },
      ],
    };
  }

  // Case C: Active Heating -> Official WO1C p. 51 / 247-248 OR(7209, 7204) Cutoff Margin
  if (buf == null || targetLwt == null) {
    return {
      mode: "heating",
      title: "🛡️ Anti-Stacco WO1C (7209/7204)",
      badge: "IN MARCIA",
      tone: "safe",
      level: "green",
      pct: 25,
      pctLabel: "--%",
      satBufPct: 25,
      satEwtPct: 25,
      marginBuf: null,
      marginEwt: null,
      modNum,
      lastPeak,
      summary: "Compressore attivo; in attesa di sonde Puffer/Target per calcolare il margine 7209/7204.",
      headline: "In attesa sonde",
      detail: "Compressore attivo; in attesa di sonde Puffer/Target.",
      chips: [
        { lbl: "Testa Puffer (BUF)", val: buf != null ? `${buf.toFixed(1)} °C` : "--", sub: "--" },
        { lbl: "Fondo / Ritorno (EWT)", val: ewt != null ? `${ewt.toFixed(1)} °C` : "--", sub: "--" },
        { lbl: "Inverter & Trend PI", val: `Mod ${modNum.toFixed(0)}%`, sub: "--" },
      ],
    };
  }

  const tsMs = d.timestamp_utc ? Date.parse(d.timestamp_utc) : Date.now();
  const ev = _evalOfficialWo1cStop(tsMs, targetLwt, buf, ewt);
  const ceilEwt = ev.ceilEwt;
  const maxBuf7204C = ev.maxBuf7204C;
  const hyst7209K = ev.hyst7209K;
  const remBuf = ev.remBuf7209;
  const remEwt = ev.remEwt7209;
  const margin7209 = ev.margin7209;
  const margin7204 = ev.margin7204;
  const limitingBy7204 = ev.limitingBy7204;

  let marginOffC = Math.round(Math.max(0, ev.rawMargin) * 10) / 10;
  const ceilStopC = ev.ceilStopC;

  const sat7209 = clamp((4.5 - margin7209) / 4.5, 0.05, 1.0);
  const sat7204 = clamp((4.5 - margin7204) / 4.5, 0.05, 1.0);

  const govRate = limitingBy7204 ? dBufPerMin : (dEwtPerMin != null ? dEwtPerMin : dBufPerMin);
  let etaMin = null;
  let etaStr = "";
  if (govRate != null && govRate > 0.04 && marginOffC > 0) {
    const est = Math.max(1, Math.round(marginOffC / govRate));
    if (est <= 30) {
      etaMin = est;
      etaStr = ` · ~${etaMin} min a questo ritmo`;
    }
  }

  let satFrac = Math.max(sat7209, sat7204);
  if (govRate != null && govRate <= -0.03) {
    satFrac = Math.min(satFrac, 0.60);
  } else {
    if (marginOffC <= 0.6 || (marginOffC <= 1.6 && etaMin != null && etaMin <= 5)) {
      satFrac = Math.max(satFrac, 0.86);
    } else if (marginOffC <= 1.5 || (marginOffC <= 2.4 && etaMin != null && etaMin <= 10)) {
      satFrac = Math.max(satFrac, 0.66);
    }
  }
  const satPct = Math.round(clamp(satFrac, 0.05, 1.0) * 100);

  const fmtSigned = v => `${v >= 0 ? "+" : ""}${v.toFixed(1)} K`;
  const limTag = limitingBy7204
    ? `Limite 7204 (${maxBuf7204C.toFixed(0)}°)`
    : `7209 (+${hyst7209K.toFixed(1)}K)`;
  let tone = "safe";
  let level = "green";
  let badge = `🟢 MARGINE +${marginOffC.toFixed(1)}°`;
  let summary = limitingBy7204
    ? `Distanza da OFF: +${marginOffC.toFixed(1)} °C (tetto 7204 ${maxBuf7204C.toFixed(0)}° vs BUF ${buf.toFixed(1)}°, EWT ${ewt != null ? ewt.toFixed(1) : "--"}°).`
    : `Distanza da OFF: +${marginOffC.toFixed(1)} °C · EWT ${ewt != null ? ewt.toFixed(1) : "--"}° / stop ${ceilEwt.toFixed(1)}° (7209 +${hyst7209K.toFixed(1)}K) · BUF ${buf.toFixed(1)}° / Tgt ${targetLwt.toFixed(1)}°.`;

  if (marginOffC <= 0.6 || (marginOffC <= 1.6 && etaMin != null && etaMin <= 5)) {
    tone = "danger";
    level = "red";
    badge = `🔴 OFF IMMINENTE (+${marginOffC.toFixed(1)}°)`;
    summary = limitingBy7204
      ? `Vicino a 7204 (${maxBuf7204C.toFixed(0)} °C): BUF ${buf.toFixed(1)} °C${etaStr}.`
      : `Vicino a 7209: BUF ${buf.toFixed(1)}° > Tgt ${targetLwt.toFixed(1)}° ed EWT ${ewt != null ? ewt.toFixed(1) : "--"}° → ${ceilEwt.toFixed(1)}°${etaStr}.`;
  } else if (marginOffC <= 1.5 || (marginOffC <= 2.4 && etaMin != null && etaMin <= 10)) {
    tone = "warn";
    level = "amber";
    badge = `🟡 ATTENZIONE (+${marginOffC.toFixed(1)}°)`;
    summary = `Margine ridotto (+${marginOffC.toFixed(1)} °C su ${limTag}): BUF ${buf.toFixed(1)}°, EWT ${ewt != null ? ewt.toFixed(1) : "--"}° / ${ceilEwt.toFixed(1)}°${etaStr}.`;
  }

  const dEwtTxt = dEwtPerMin != null ? `${dEwtPerMin >= 0 ? "+" : ""}${dEwtPerMin.toFixed(2)}°/m` : (dBufPerMin != null ? `${dBufPerMin >= 0 ? "+" : ""}${dBufPerMin.toFixed(2)}°/m` : "trend --");
  const dModTxt = dModPerMin != null && Math.abs(dModPerMin) >= 0.3 ? ` (${dModPerMin >= 0 ? "+" : ""}${dModPerMin.toFixed(1)}%/m)` : "";
  let piNote = "Regime";
  if (modNum <= 45) piNote = "Inverter dolce ✓";
  else if (dModPerMin != null && dModPerMin <= -0.8) piNote = "PI in frenata ✓";
  else if (modNum >= 75 && buf >= targetLwt - 1.0) piNote = "PI spinge forte!";
  else if (lwt != null) piNote = `LWT ${lwt.toFixed(1)}°C`;

  return {
    mode: "heating",
    title: "🛡️ Anti-Stacco WO1C (7209 / 7204)",
    badge,
    tone,
    level,
    pct: satPct,
    pctLabel: `+${marginOffC.toFixed(1)}°`,
    satLwtPct: Math.round(sat7204 * 100),
    satBufPct: Math.round(clamp((4.5 - remBuf) / 4.5, 0.05, 1.0) * 100),
    satEwtPct: Math.round(clamp((4.5 - remEwt) / 4.5, 0.05, 1.0) * 100),
    marginOffC,
    ceilLwt: ceilStopC,
    targetEff: Math.round(targetLwt * 10) / 10,
    marginLwt: margin7204,
    marginBuf: remBuf,
    marginEwt: remEwt,
    modNum,
    lastPeak,
    summary,
    headline: `${limTag}${etaMin != null ? ` · ~${etaMin}m` : ""}`,
    detail: summary,
    chips: [
      {
        lbl: `Testa Puffer (${maxBuf7204C.toFixed(0)}° / Tgt)`,
        val: `${buf.toFixed(1)}° / ${maxBuf7204C.toFixed(0)}°`,
        sub: `vs Tgt ${fmtSigned(-remBuf)} · Lim 7204 +${Math.max(0, margin7204).toFixed(1)} K`,
      },
      {
        lbl: `Ritorno EWT (7209 +${hyst7209K.toFixed(1)}K)`,
        val: ewt != null ? `${ewt.toFixed(1)}° / ${ceilEwt.toFixed(1)}°` : "--",
        sub: ewt != null
          ? `Marg. ${remEwt >= 0 ? "+" : ""}${remEwt.toFixed(1)} K (${remEwt > 0.6 ? "assorbe" : "vicino stop"})`
          : "Sonda ritorno n.d.",
      },
      {
        lbl: "Inverter & Trend EWT",
        val: `Mod ${modNum.toFixed(0)}%${dModTxt}`,
        sub: `EWT ${dEwtTxt} · ${piNote}`,
      },
    ],
  };
}

function wo1cTonePalette(tone) {
  switch (tone) {
    case "danger":  return { main: "#ef4444", glow: "rgba(239,68,68,0.45)", text: "#fca5a5" };
    case "warn":    return { main: "#f59e0b", glow: "rgba(245,158,11,0.40)", text: "#fde68a" };
    case "defrost": return { main: "#38bdf8", glow: "rgba(56,189,248,0.40)", text: "#bae6fd" };
    case "pause":   return { main: "#a78bfa", glow: "rgba(167,139,250,0.40)", text: "#ddd6fe" };
    case "safe":    return { main: "#10b981", glow: "rgba(16,185,129,0.40)", text: "#6ee7b7" };
    default:        return { main: "#64748b", glow: "rgba(100,116,139,0.25)", text: "#94a3b8" };
  }
}

function renderScadaArcDialInner(cx, cy, r, opts) {
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  const pt = (rad, frac) => {
    const f = clamp(frac, 0, 1);
    const ang = Math.PI * (1.0 - f);
    return [cx + rad * Math.cos(ang), cy - rad * Math.sin(ang)];
  };
  const arc = (rad, f0, f1) => {
    const a0 = clamp(f0, 0, 0.998);
    const a1 = clamp(f1, a0 + 0.002, 1.0);
    const [x0, y0] = pt(rad, a0);
    const [x1, y1] = pt(rad, a1);
    return `M ${x0.toFixed(2)} ${y0.toFixed(2)} A ${rad.toFixed(2)} ${rad.toFixed(2)} 0 0 1 ${x1.toFixed(2)} ${y1.toFixed(2)}`;
  };

  const isStandby = opts.mode === "standby";
  const pal = wo1cTonePalette(opts.tone);
  const ghostPal = wo1cTonePalette(opts.ghostTone || "idle");
  const activeFrac = isStandby
    ? (opts.ghostPct != null ? clamp(opts.ghostPct / 100, 0.03, 1.0) : 0.04)
    : clamp((opts.pct || 0) / 100, 0.03, 1.0);

  const swOuter = Math.max(4.5, r * 0.15);
  const rInner = r - swOuter * 0.92;

  // Floating bezel pointer (leaves center 100% clear for digital readout!)
  const pAng = Math.PI * (1.0 - activeFrac);
  const cosA = Math.cos(pAng);
  const sinA = Math.sin(pAng);
  const pxTip = cx + (r - swOuter * 0.55) * cosA;
  const pyTip = cy - (r - swOuter * 0.55) * sinA;
  const baseR = r + swOuter * 0.62;
  const perp = 2.6;
  const bx1 = cx + baseR * cosA - perp * sinA;
  const by1 = cy - baseR * sinA - perp * cosA;
  const bx2 = cx + baseR * cosA + perp * sinA;
  const by2 = cy - baseR * sinA + perp * cosA;

  // Ticks at 0%, 39% (steady), 64% (warn), 85% (danger), 100%
  const ticks = [0, 0.39, 0.64, 0.85, 1.0].map(tf => {
    const [tx0, ty0] = pt(r - swOuter * 0.65, tf);
    const [tx1, ty1] = pt(r - swOuter * 1.25, tf);
    return `<line x1="${tx0.toFixed(1)}" y1="${ty0.toFixed(1)}" x2="${tx1.toFixed(1)}" y2="${ty1.toFixed(1)}" stroke="#475569" stroke-width="1.1" />`;
  }).join("");

  const ptrColor = isStandby ? (opts.ghostPct != null ? ghostPal.main : "#64748b") : "#f8fafc";
  const progColor = isStandby ? ghostPal.main : pal.main;
  const progDash = isStandby ? `stroke-dasharray="3,2" opacity="0.65"` : `opacity="0.95"`;
  const valFontSize = opts.valFontSize || Math.round(r * 0.36);
  const subFontSize = opts.subFontSize || Math.max(6.2, r * 0.16);

  return `
    <path d="${arc(r, 0, 1)}" fill="none" stroke="#09101d" stroke-width="${(swOuter + 2.5).toFixed(1)}" stroke-linecap="round" />
    <path d="${arc(r, 0.00, 0.625)}" fill="none" stroke="#10b981" stroke-opacity="${isStandby ? 0.22 : 0.34}" stroke-width="${swOuter.toFixed(1)}" />
    <path d="${arc(r, 0.640, 0.835)}" fill="none" stroke="#f59e0b" stroke-opacity="${isStandby ? 0.24 : 0.38}" stroke-width="${swOuter.toFixed(1)}" />
    <path d="${arc(r, 0.850, 1.000)}" fill="none" stroke="#ef4444" stroke-opacity="${isStandby ? 0.26 : 0.44}" stroke-width="${swOuter.toFixed(1)}" />
    ${ticks}
    ${(!isStandby || opts.ghostPct != null)
      ? `<path d="${arc(rInner, 0, activeFrac)}" fill="none" stroke="${progColor}" stroke-width="${Math.max(2.4, swOuter * 0.52).toFixed(1)}" stroke-linecap="round" ${progDash} />`
      : ""}
    <polygon points="${pxTip.toFixed(1)},${pyTip.toFixed(1)} ${bx1.toFixed(1)},${by1.toFixed(1)} ${bx2.toFixed(1)},${by2.toFixed(1)}"
             fill="${ptrColor}" stroke="#0f172a" stroke-width="0.8" />
    <text x="${cx}" y="${(cy - r * 0.28).toFixed(1)}" fill="${isStandby ? (opts.ghostPct != null ? ghostPal.text : '#94a3b8') : '#f8fafc'}"
          font-size="${valFontSize}" font-weight="800" text-anchor="middle">${opts.centerText || "--"}</text>
    <text x="${cx}" y="${(cy - 2).toFixed(1)}" fill="${isStandby ? '#64748b' : pal.text}"
          font-size="${subFontSize.toFixed(1)}" font-weight="700" text-anchor="middle">${opts.subText || ""}</text>
  `;
}

function buildWo1cTachometerSvg(info) {
  const isStby = info.mode === "standby";
  const centerText = isStby
    ? (info.lastPeak ? `${info.lastPeak.maxPct}%` : "OFF")
    : (info.pctLabel || `${info.pct || 0}%`);
  const subText = isStby
    ? (info.lastPeak ? "ULT. PICCO" : "STANDBY")
    : (info.mode === "defrost" ? "BPHE LWT" : (info.mode === "pause" ? "RIAVVIO 7203" : "SATUR. 7209"));
  return `
    <svg viewBox="0 0 118 70" width="100%" height="100%" preserveAspectRatio="xMidYMid meet">
      ${renderScadaArcDialInner(59, 61, 45, {
        mode: info.mode,
        tone: info.tone,
        pct: info.pct,
        ghostPct: info.ghostPct,
        ghostTone: info.ghostTone,
        centerText,
        subText,
        valFontSize: 15.5,
        subFontSize: 6.8,
      })}
    </svg>
  `;
}

function svgPufferAntiStaccoPortrait(x, y, w, h, g) {
  const info = g || { mode: "standby", tone: "idle", pct: 0 };
  const isStby = info.mode === "standby" || info.mode === "offline" || info.mode === "dhw";
  const pal = wo1cTonePalette(info.mode === "standby" && info.lastPeak ? info.lastPeak.maxTone : info.tone);
  const borderCol = info.mode === "dhw" ? "#06b6d4" : (isStby ? "#334155" : pal.main);
  const centerTxt = info.mode === "offline"
    ? "OFFL"
    : (info.mode === "dhw"
      ? "ACS"
      : (info.mode === "standby"
        ? (info.lastPeak ? `+${(info.lastPeak.marginOffC ?? 0).toFixed(1)}°` : "STBY")
        : (info.pctLabel || `${info.pct || 0}%`)));
  const subTxt = info.mode === "offline"
    ? "NO LINK"
    : (info.mode === "dhw"
      ? "3-VIE ACS"
      : (info.mode === "standby" ? (info.lastPeak ? "ULT.MIN" : "RIPOSO") : (info.mode === "defrost" ? "BPHE" : (info.mode === "heating" ? "DA OFF" : "7203"))));

  let pillTxt = "STANDBY";
  if (info.mode === "offline") pillTxt = "OFFLINE";
  else if (info.mode === "dhw") pillTxt = "CARICA ACS";
  else if (!isStby) {
    if (info.mode === "defrost") pillTxt = "DEFROST BPHE";
    else if (info.mode === "pause") pillTxt = "PAUSA 7203";
    else if (info.tone === "danger") pillTxt = "OFF IMMINENTE";
    else if (info.tone === "warn") pillTxt = "AVVICINAMENTO";
    else pillTxt = "MARGINE OK";
  } else if (info.lastPeak) {
    pillTxt = `ULT. ${info.lastPeak.shortTime}`;
  }

  const bPct = Math.max(4, Math.min(100, Number(info.satBufPct || 0)));
  const ePct = Math.max(4, Math.min(100, Number(info.satEwtPct || 0)));
  const bCol = bPct >= 82 ? "#ef4444" : (bPct >= 62 ? "#f59e0b" : "#10b981");
  const eCol = ePct >= 82 ? "#ef4444" : (ePct >= 62 ? "#f59e0b" : "#38bdf8");

  let footLine = "Attivo in marcia (LWT +3.9K · BUF +2.2K · EWT −0.4K)";
  if (info.mode === "offline") {
    footLine = "Comunicazione assente: sensori non aggiornati";
  } else if (info.mode === "dhw") {
    footLine = "🚿 Carica ACS attiva: controllo anti-stacco 7209 sospeso";
  } else if (!isStby && info.mode === "heating") {
    const mOff = info.marginOffC != null ? `+${info.marginOffC.toFixed(1)}°C` : "--";
    const mBufStr = info.marginBuf != null ? `${info.marginBuf >= 0 ? "+" : ""}${info.marginBuf.toFixed(1)}K` : "--";
    const mEwtStr = info.marginEwt != null ? `${info.marginEwt >= 0 ? "+" : ""}${info.marginEwt.toFixed(1)}K` : "--";
    footLine = `Marg. OFF ${mOff} · Testa ${mBufStr} · Fondo ${mEwtStr} · Mod ${(info.modNum || 0).toFixed(0)}%`;
  } else if (!isStby && info.mode === "defrost") {
    const mBufStr = info.marginBuf != null ? `${info.marginBuf >= 0 ? "+" : ""}${info.marginBuf.toFixed(1)}K` : "--";
    const mEwtStr = info.marginEwt != null ? `${info.marginEwt >= 0 ? "+" : ""}${info.marginEwt.toFixed(1)}K` : "--";
    footLine = `Riserva BPHE: LWT ${mEwtStr} su 12° · BUF ${mBufStr} su 17°`;
  } else if (!isStby && info.mode === "pause") {
    const mBufStr = info.marginBuf != null ? `${Math.max(0, info.marginBuf).toFixed(1)}K` : "--";
    footLine = `Attesa riavvio 7203 (−5.0K): mancano ${mBufStr}`;
  } else if (info.lastPeak) {
    const mOffPk = info.lastPeak.marginOffC != null ? `+${info.lastPeak.marginOffC.toFixed(1)}°C` : `${info.lastPeak.maxPct}%`;
    footLine = `Ult. ciclo (${info.lastPeak.timeStr}): min OFF ${mOffPk} (sat ${info.lastPeak.maxPct}%)`;
  }

  return `
    <g transform="translate(${x}, ${y})">
      <rect x="0" y="0" width="${w}" height="${h}" rx="10" fill="#0b1220" stroke="${borderCol}" stroke-width="1.3" />
      ${renderScadaArcDialInner(48, 56, 36, {
        mode: info.mode,
        tone: info.tone,
        pct: info.pct,
        ghostPct: info.ghostPct,
        ghostTone: info.ghostTone,
        centerText: centerTxt,
        subText: subTxt,
        valFontSize: 12.2,
        subFontSize: 5.8,
      })}
      <text x="98" y="15" fill="#cbd5e1" font-size="7.6" font-weight="800">🛡️ ANTI-STACCO WO1C</text>
      <rect x="${w - 86}" y="5" width="78" height="14" rx="7" fill="url(#synBgPill)" stroke="${pal.main}" stroke-width="0.9" />
      <text x="${w - 47}" y="14.5" fill="${pal.text}" font-size="6.5" font-weight="800" text-anchor="middle">${pillTxt}</text>

      <!-- Dual Head / Bottom Micro-Bars -->
      <text x="98" y="31" fill="#94a3b8" font-size="6.4" font-weight="700">TESTA</text>
      <rect x="126" y="25.5" width="66" height="6" rx="3" fill="url(#synBgTrack)" />
      <rect x="126" y="25.5" width="${Math.round(0.66 * bPct)}" height="6" rx="3" fill="${bCol}" opacity="${isStby ? 0.55 : 0.95}" />

      <text x="202" y="31" fill="#94a3b8" font-size="6.4" font-weight="700">FONDO</text>
      <rect x="232" y="25.5" width="66" height="6" rx="3" fill="url(#synBgTrack)" />
      <rect x="232" y="25.5" width="${Math.round(0.66 * ePct)}" height="6" rx="3" fill="${eCol}" opacity="${isStby ? 0.55 : 0.95}" />

      <!-- Zone threshold mini ruler -->
      <rect x="98" y="39" width="126" height="3.5" rx="1.7" fill="#10b981" opacity="0.32" />
      <rect x="226" y="39" width="40" height="3.5" rx="1.7" fill="#f59e0b" opacity="0.36" />
      <rect x="268" y="39" width="38" height="3.5" rx="1.7" fill="#ef4444" opacity="0.40" />

      <text x="98" y="56" fill="#94a3b8" font-size="6.7" font-weight="600">${footLine}</text>
    </g>
  `;
}

function svgPufferAntiStaccoLandscape(x, y, w, h, g) {
  const info = g || { mode: "standby", tone: "idle", pct: 0 };
  const isStby = info.mode === "standby" || info.mode === "offline" || info.mode === "dhw";
  const pal = wo1cTonePalette(info.mode === "standby" && info.lastPeak ? info.lastPeak.maxTone : info.tone);
  const borderCol = info.mode === "dhw" ? "#06b6d4" : (isStby ? "#334155" : pal.main);
  const centerTxt = info.mode === "offline"
    ? "OFFL"
    : (info.mode === "dhw"
      ? "ACS"
      : (info.mode === "standby"
        ? (info.lastPeak ? `+${(info.lastPeak.marginOffC ?? 0).toFixed(1)}°` : "STBY")
        : (info.pctLabel || `${info.pct || 0}%`)));
  const subTxt = info.mode === "offline"
    ? "NO LINK"
    : (info.mode === "dhw"
      ? "CARICA ACS"
      : (info.mode === "standby"
        ? (info.lastPeak ? `ULT. ${info.lastPeak.shortTime}` : "STANDBY")
        : (info.mode === "defrost" ? "BPHE LWT" : (info.mode === "pause" ? "PAUSA 7203" : "DA OFF"))));

  const bPct = Math.max(4, Math.min(100, Number(info.satBufPct || 0)));
  const ePct = Math.max(4, Math.min(100, Number(info.satEwtPct || 0)));
  const bCol = bPct >= 82 ? "#ef4444" : (bPct >= 62 ? "#f59e0b" : "#10b981");
  const eCol = ePct >= 82 ? "#ef4444" : (ePct >= 62 ? "#f59e0b" : "#38bdf8");

  let mBufStr = "--";
  let mEwtStr = "--";
  if (!isStby && info.marginBuf != null) mBufStr = `${info.marginBuf >= 0 ? "+" : ""}${info.marginBuf.toFixed(1)}K`;
  else if (isStby && info.lastPeak) mBufStr = `${info.lastPeak.marginBuf >= 0 ? "+" : ""}${info.lastPeak.marginBuf.toFixed(1)}K`;

  if (!isStby && info.marginEwt != null) mEwtStr = `${info.marginEwt >= 0 ? "+" : ""}${info.marginEwt.toFixed(1)}K`;
  else if (isStby && info.lastPeak && info.lastPeak.marginEwt != null) mEwtStr = `${info.lastPeak.marginEwt >= 0 ? "+" : ""}${info.lastPeak.marginEwt.toFixed(1)}K`;

  const footerTxt = info.mode === "dhw"
    ? "🚿 CARICA ACS (7209 OFF)"
    : (isStby
      ? (info.lastPeak ? `Ult. picco ${info.lastPeak.timeStr}` : "Attivo a PdC accesa")
      : (info.tone === "danger" ? "🔴 RISCHIO STACCO" : (info.tone === "warn" ? "🟡 IN AVVICINAMENTO" : "🟢 MARGINE SICURO")));

  return `
    <g transform="translate(${x}, ${y})">
      <rect x="0" y="0" width="${w}" height="${h}" rx="10" fill="#0b1220" stroke="${borderCol}" stroke-width="1.3" />
      <text x="${w / 2}" y="14" fill="#cbd5e1" font-size="7.4" font-weight="800" text-anchor="middle">🛡️ ANTI-STACCO 7209</text>
      ${renderScadaArcDialInner(w / 2, 74, 41, {
        mode: info.mode,
        tone: info.tone,
        pct: info.pct,
        ghostPct: info.ghostPct,
        ghostTone: info.ghostTone,
        centerText: centerTxt,
        subText: subTxt,
        valFontSize: 13.5,
        subFontSize: 6.2,
      })}
      <text x="8" y="95" fill="#94a3b8" font-size="6.4" font-weight="700">TESTA</text>
      <rect x="38" y="89.5" width="54" height="5.5" rx="2.7" fill="url(#synBgTrack)" />
      <rect x="38" y="89.5" width="${Math.round(0.54 * bPct)}" height="5.5" rx="2.7" fill="${bCol}" opacity="${isStby ? 0.55 : 0.95}" />
      <text x="${w - 7}" y="95" fill="#cbd5e1" font-size="6.4" font-weight="700" text-anchor="end">${mBufStr}</text>

      <text x="8" y="113" fill="#94a3b8" font-size="6.4" font-weight="700">FONDO</text>
      <rect x="38" y="107.5" width="54" height="5.5" rx="2.7" fill="url(#synBgTrack)" />
      <rect x="38" y="107.5" width="${Math.round(0.54 * ePct)}" height="5.5" rx="2.7" fill="${eCol}" opacity="${isStby ? 0.55 : 0.95}" />
      <text x="${w - 7}" y="113" fill="#cbd5e1" font-size="6.4" font-weight="700" text-anchor="end">${mEwtStr}</text>

      <line x1="10" y1="126" x2="${w - 10}" y2="126" stroke="#1e293b" stroke-width="1" />
      <text x="${w / 2}" y="141" fill="${isStby ? '#94a3b8' : pal.text}" font-size="6.8" font-weight="700" text-anchor="middle">${footerTxt}</text>
    </g>
  `;
}

function renderWo1cCutoffMargin(sample) {
  const card = document.getElementById("wo1cCutoffMarginCard");
  if (!card) return;
  const samplesList = (typeof state !== "undefined" && Array.isArray(state.samples)) ? state.samples : [];
  const info = computeWo1cCutoffMargin(sample, samplesList);

  const toggleEl = document.getElementById("wo1cCockpitToggle");
  const dialEl = document.getElementById("wo1cGaugeDialBox");
  const titleEl = document.getElementById("wo1cMarginTitle");
  const badgeEl = document.getElementById("wo1cMarginBadge");
  const markerEl = document.getElementById("wo1cZoneMarker");
  const bodyEl = document.getElementById("wo1cMarginBody");
  const sumEl = document.getElementById("wo1cMarginSummary");

  if (toggleEl && !toggleEl.dataset.boundToggle) {
    toggleEl.dataset.boundToggle = "1";
    const onToggle = (ev) => {
      if (ev.target && ev.target.closest && ev.target.closest(".help-info-btn")) return;
      const b = document.getElementById("wo1cMarginBody");
      if (!b) return;
      const isHidden = b.style.display === "none";
      b.style.display = isHidden ? "" : "none";
      card.dataset.userToggled = isHidden ? "open" : "closed";
    };
    toggleEl.addEventListener("click", onToggle);
    toggleEl.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" || ev.key === " ") {
        ev.preventDefault();
        onToggle(ev);
      }
    });
  }

  const isStandby = info.mode === "standby";
  card.className = `wo1c-margin-card tone-${info.tone || "idle"}${isStandby ? " is-standby" : ""}`;
  if (titleEl) titleEl.textContent = info.title || "🛡️ Anti-Stacco WO1C (7209)";
  if (badgeEl) {
    badgeEl.textContent = info.badge || "STANDBY";
    badgeEl.className = `wo1c-margin-badge tone-${isStandby && info.lastPeak ? info.lastPeak.maxTone : (info.tone || "idle")}`;
  }
  if (dialEl) {
    dialEl.innerHTML = buildWo1cTachometerSvg(info);
  }
  if (markerEl) {
    const markerPct = isStandby
      ? (info.lastPeak ? info.lastPeak.maxPct : 4)
      : Math.max(4, Math.min(98, Number(info.pct || 0)));
    markerEl.style.left = `${markerPct}%`;
    markerEl.style.opacity = isStandby ? (info.lastPeak ? "0.65" : "0.35") : "1";
  }
  if (sumEl) sumEl.textContent = info.summary || "--";

  if (bodyEl) {
    if (card.dataset.lastMode !== info.mode) {
      card.dataset.lastMode = info.mode;
      delete card.dataset.userToggled;
    }
    if (card.dataset.userToggled === "open") {
      bodyEl.style.display = "";
    } else if (card.dataset.userToggled === "closed") {
      bodyEl.style.display = "none";
    } else {
      bodyEl.style.display = isStandby ? "none" : "";
    }
  }

  const c = Array.isArray(info.chips) ? info.chips : [];
  const ids = [
    ["wo1cChipBufLbl", "wo1cChipBuf", "wo1cChipBufSub"],
    ["wo1cChipEwtLbl", "wo1cChipEwt", "wo1cChipEwtSub"],
    ["wo1cChipModLbl", "wo1cChipMod", "wo1cChipModSub"],
  ];
  ids.forEach((tri, idx) => {
    const item = c[idx];
    if (!item) return;
    const eL = document.getElementById(tri[0]);
    const eV = document.getElementById(tri[1]);
    const eS = document.getElementById(tri[2]);
    if (eL) eL.textContent = item.lbl;
    if (eV) eV.textContent = item.val;
    if (eS) eS.textContent = item.sub;
  });
}

window.computeWo1cCutoffMargin = computeWo1cCutoffMargin;
window.renderWo1cCutoffMargin = renderWo1cCutoffMargin;
