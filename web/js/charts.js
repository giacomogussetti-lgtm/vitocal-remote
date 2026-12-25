/**
 * Pro-Grade Telemetry Charts for Vitocal Remote Mobile App.
 * Features:
 * - Chart.js v4 continuous TimeScale (date-fns adapter)
 * - High-contrast colorblind-safe palette & distinct stroke patterns
 * - 1-tap View Presets + structured Grafana-style legend with live/scrubbed readouts & Solo isolate
 * - Setpoint-saturation cutoff detector (`🎯 Stop SP`) with anti-overlap diamond pointers & tooltips
 * - Defrost markers & vertical crosshair
 * - Seamless 3-color PdC / Grundfos activity bands with zoom-aware ON-duration pills
 * - X-only 2-finger pinch + drag, 1-finger Read/Pan toggle, `⏭️ Ciclo` jump, locked/tappable Y-axes
 * - Dynamic visible-window KPI summary strip (`#chartWindowStats`)
 */

let telemetryChart = null;
let currentSamples = [];
let activeTimeframeHours = 24;
let activePresetKey = "thermo";

function isCompactChartViewport() {
  return typeof window !== "undefined" && window.innerWidth < 768;
}

let chartInteractionMode = isCompactChartViewport() ? "pan" : "read"; // Touch uses unified Pan+Tap/Hold; desktop supports hover read + drag pan
let xZoomRange = null; // { min, max } when zoomed/panned in X
let yAutoFrozen = { yTemp: null, yOther: null };
let activeModalAxis = null;
let visibleActivityBands = { 1: true, 2: true, 3: true };
let showSetpointMarkers = true;
let soloBackupActive = null;
let activeCycleNavIndex = -1;
let legendOnlyActive = false;
let isScrubHudOpen = false;

const MIN_X_SPAN_MS = 15 * 60 * 1000;
const Y_SCALE_STORAGE_KEY = "vitocal_y_scales";
const EXTRA_CHANNELS_STORAGE_KEY = "vitocal_extra_channels";

let yAxisCustom = loadYAxisCustom();

const R410A_T_PTS = [-20, -15, -10, -5, 0, 5, 10, 15, 20, 25, 30, 35, 40, 45];
const R410A_P_ABS = [3.996, 4.801, 5.731, 6.798, 8.006, 9.369, 10.900, 12.612, 14.518, 16.633, 18.970, 21.440, 24.280, 27.380];

function computeR410aCondTempC(pBarAbs) {
  if (pBarAbs == null || isNaN(Number(pBarAbs))) return null;
  const p = Number(pBarAbs);
  if (p < R410A_P_ABS[0] || p > R410A_P_ABS[R410A_P_ABS.length - 1]) return null;
  for (let i = 0; i < R410A_P_ABS.length - 1; i++) {
    if (p >= R410A_P_ABS[i] && p <= R410A_P_ABS[i + 1]) {
      const frac = (p - R410A_P_ABS[i]) / (R410A_P_ABS[i + 1] - R410A_P_ABS[i]);
      return Math.round((R410A_T_PTS[i] + frac * 5.0) * 10) / 10;
    }
  }
  return null;
}
window.computeR410aCondTempC = computeR410aCondTempC;

/**
 * Calibrated physics + defrost-aware power estimator for Vitocal 111-S (AWBT-E-AC 111.A16).
 * Accounts for compressor modulation, condensing pressure, Carnot-based instantaneous COP,
 * reverse-cycle defrost penalty (draws electricity while extracting heat from buffer),
 * and Grundfos/electronic auxiliaries.
 */
const ROD_L1_ARMED_MS_CHART = Date.parse("2026-12-04T16:40:00Z");

function isDhwChargingSampleChart(s) {
  if (!s) return false;
  if (typeof window.isDhwChargingSampleJs === "function") return window.isDhwChargingSampleJs(s);
  if (s.dhw_charging_active === true) return true;
  const lwt = s.pdc_supply_temp_c != null ? Number(s.pdc_supply_temp_c) : null;
  const ewt = s.pdc_return_temp_c != null ? Number(s.pdc_return_temp_c) : null;
  const buf = s.buffer_temp_c != null ? Number(s.buffer_temp_c) : null;
  const dhw = s.dhw_storage_temp_c != null ? Number(s.dhw_storage_temp_c) : null;
  const dhwSp = s.dhw_setpoint_c != null ? Number(s.dhw_setpoint_c) : null;
  if (lwt != null && buf != null && (lwt - buf) >= 8.0 && lwt >= 42.0) return true;
  if (lwt != null && ewt != null && buf != null && (buf - lwt) >= 6.0 && (lwt - ewt) >= 2.0 && dhw != null && dhwSp != null && (dhwSp - dhw) >= 3.0) {
    return true;
  }
  return false;
}

function computeHeatingRodInterval(sample, prevSample) {
  const zero = { deltaS1: 0, deltaS2: 0, deltaS: 0, dtSec: 0, dutyPct: 0, isArmed: false, on: false };
  if (!sample || !prevSample || sample.viessmann_ok === false || prevSample.viessmann_ok === false) return zero;
  const tCur = sample.timestamp_utc ? new Date(sample.timestamp_utc).getTime() : NaN;
  const tPrev = prevSample.timestamp_utc ? new Date(prevSample.timestamp_utc).getTime() : NaN;
  if (isNaN(tCur) || isNaN(tPrev)) return zero;
  const dtSec = (tCur - tPrev) / 1000.0;
  if (dtSec <= 10 || dtSec > 1800) return zero;
  const d1 = (sample.heating_rod_level1_s != null && prevSample.heating_rod_level1_s != null)
    ? Math.max(0, Number(sample.heating_rod_level1_s) - Number(prevSample.heating_rod_level1_s))
    : 0;
  const d2 = (sample.heating_rod_level2_s != null && prevSample.heating_rod_level2_s != null)
    ? Math.max(0, Number(sample.heating_rod_level2_s) - Number(prevSample.heating_rod_level2_s))
    : 0;
  const deltaS = d1 + d2;
  const dutyPct = clamp(Math.round((Math.max(d1, d2) / dtSec) * 100), 0, 100);
  const isArmed = tCur >= ROD_L1_ARMED_MS_CHART;
  return { deltaS1: d1, deltaS2: d2, deltaS, dtSec, dutyPct, isArmed, on: deltaS > 0 };
}

function computeSmoothedHeatingRodInterval(arr, idx) {
  const getS = (i) => (Array.isArray(arr) && i >= 0 && i < arr.length) ? (arr[i]?.sample || arr[i]) : null;
  const s = getS(idx);
  const prevS = getS(idx - 1);
  const cur = computeHeatingRodInterval(s, prevS);
  if (!Array.isArray(arr) || idx <= 0 || cur.dtSec <= 10 || cur.dtSec > 330) return cur;
  if (cur.deltaS === 0 && idx + 1 < arr.length) {
    const nxt = computeHeatingRodInterval(getS(idx + 1), s);
    if (nxt.deltaS > 0 && nxt.dtSec > 10 && nxt.dtSec <= 330 && nxt.deltaS > nxt.dtSec * 1.15) {
      const dtTot = cur.dtSec + nxt.dtSec;
      const dutyPct = clamp(Math.round((Math.max(nxt.deltaS1, nxt.deltaS2) / dtTot) * 100), 0, 100);
      return { ...cur, dutyPct, isArmed: nxt.isArmed, on: dutyPct > 0, smoothed: true };
    }
    if (idx - 2 >= 0 && nxt.deltaS > 0 && nxt.dtSec > 10 && nxt.dtSec <= 330) {
      const prv = computeHeatingRodInterval(prevS, getS(idx - 2));
      if (prv.deltaS >= 180) {
        const dtTot = cur.dtSec + nxt.dtSec;
        const dutyPct = clamp(Math.max(5, Math.round((Math.max(nxt.deltaS1, nxt.deltaS2) / dtTot) * 100)), 0, 100);
        return { ...cur, dutyPct, isArmed: nxt.isArmed, on: true, smoothed: true };
      }
    }
  }
  if (cur.deltaS > 0 && cur.deltaS > cur.dtSec * 1.15 && idx - 2 >= 0) {
    const prv = computeHeatingRodInterval(prevS, getS(idx - 2));
    if (prv.deltaS === 0 && prv.dtSec > 10 && prv.dtSec <= 330) {
      const dtTot = prv.dtSec + cur.dtSec;
      const dutyPct = clamp(Math.round((Math.max(cur.deltaS1, cur.deltaS2) / dtTot) * 100), 0, 100);
      return { ...cur, dutyPct, smoothed: true };
    }
  }
  return cur;
}

const GRUNDFOS_CURVE3_MS = Date.parse("2026-12-23T14:19:00Z"); // Grundfos switched Radiante -> Curva III

function estimateSamplePower(sample, prevSample = null) {
  if (!sample) return { pElecKw: 0, pThermalKw: 0, cop: null, isDefrost: false, rodKw: 0 };
  const sTs = sample.timestamp_utc ? Date.parse(sample.timestamp_utc) : 0;
  const gfBaseKw = (!isNaN(sTs) && sTs >= GRUNDFOS_CURVE3_MS) ? 0.045 : 0.030;
  const gfKw = sample.grundfos_pump_active === 1 ? gfBaseKw : 0.0;
  const standbyKw = 0.020 + gfKw;
  const rod = prevSample ? computeHeatingRodInterval(sample, prevSample) : { dutyPct: 0, isArmed: false };
  const rodKw = (rod.isArmed && rod.dutyPct > 0) ? (3.0 * (rod.dutyPct / 100.0)) : 0.0;
  const isComp = sample.compressor_active === 1 || (Number(sample.compressor_modulation_percent) || 0) > 0;
  if (!isComp) {
    const pEl = standbyKw + rodKw;
    return { pElecKw: pEl, pThermalKw: rodKw, cop: rodKw > 0.05 ? (rodKw / pEl) : null, isDefrost: false, rodKw };
  }

  const phase = String(sample.compressor_phase || "").toLowerCase();
  const isDefrost = phase.includes("defrost");
  const mod = Math.max(0, Math.min(100, Number(sample.compressor_modulation_percent) || 0));

  if (isDefrost) {
    // Reverse-cycle defrost: draws ~1.35 kW_e while extracting ~3.5 kW_t from the buffer
    return { pElecKw: 1.35 + gfKw + rodKw, pThermalKw: -3.5 + rodKw, cop: 0, isDefrost: true, rodKw };
  }

  const pCond = sample.hot_gas_pressure_bar != null ? Number(sample.hot_gas_pressure_bar) : 17.0;
  const pressFactor = clamp(0.82 + 0.18 * ((pCond - 14.0) / 6.0), 0.72, 1.25);
  const fanKw = 0.045 * ((Number(sample.primary_pump_rotation_percent) || 0) / 100.0);
  const hpElecKw = Math.max(0.25, -0.15 + 4.42 * (mod / 100.0) * pressFactor) + fanKw + gfKw;

  // Dynamic EN 14511 / R410A Carnot-calibrated COP from real condensing/evaporating temperatures
  const lwt = sample.pdc_supply_temp_c != null ? Number(sample.pdc_supply_temp_c) : 25.0;
  const tCondC = sample.hot_gas_pressure_bar != null
    ? (computeR410aCondTempC(pCond) ?? (lwt + 3.0))
    : (lwt + 3.0);
  const oat = sample.external_temp_c != null ? Number(sample.external_temp_c) : 5.0;
  const tEvapC = sample.suction_gas_temp_c != null
    ? Math.min(oat - 3.5, Number(sample.suction_gas_temp_c) + 1.5)
    : (oat - 6.5);
  const liftK = Math.max(12.0, tCondC - tEvapC);
  const carnotCop = (tCondC + 273.15) / liftK;
  // Calibrated Second-Law efficiency consistent with 3-point Gewiss GWD6916 readings (41%..86%)
  const partLoadEff = mod <= 55 ? 0.36 : (mod <= 75 ? 0.355 : 0.35);
  const dynCop = clamp(carnotCop * partLoadEff, 1.7, 5.0);
  const hpThermalKw = (hpElecKw - gfKw) * dynCop;
  const pElecKw = hpElecKw + rodKw;
  const pThermalKw = hpThermalKw + rodKw;
  const totalCop = pElecKw > 0.05 ? (pThermalKw / pElecKw) : dynCop;
  return { pElecKw, pThermalKw, cop: totalCop, isDefrost: false, rodKw };
}
window.estimateSamplePower = estimateSamplePower;

function loadExtraChannelsSet() {
  try {
    const raw = localStorage.getItem(EXTRA_CHANNELS_STORAGE_KEY);
    if (raw) {
      const arr = JSON.parse(raw);
      if (Array.isArray(arr)) return new Set(arr);
    }
  } catch (e) {}
  return new Set();
}

function saveExtraChannelsSet() {
  try {
    const extras = CHANNEL_DEFS.filter(c => !c.defaultInLegend && c.inLegend).map(c => c.key);
    localStorage.setItem(EXTRA_CHANNELS_STORAGE_KEY, JSON.stringify(extras));
  } catch (e) {}
}

/**
 * Calculates the Viessmann Vitotronic WO1C target supply temperature (LWT)
 * using PyViCare's heat_curve_formular_variant2 (single-circuit heatpump).
 * Returns null in standby unless allowStandby is true.
 */
function computeVitocalTargetLwt(sample, allowStandby = false) {
  if (!sample) return null;
  const prog = (sample.active_program || "").toLowerCase();
  if (!allowStandby && prog === "standby") return null;

  if (!allowStandby && sample.target_supply_temp_c != null && !isNaN(Number(sample.target_supply_temp_c))) {
    return Math.round(Number(sample.target_supply_temp_c) * 10) / 10;
  }

  if (sample.external_temp_c == null || isNaN(Number(sample.external_temp_c))) return null;
  const oat = Number(sample.external_temp_c);
  const slope = sample.heating_curve_slope != null ? Number(sample.heating_curve_slope) : 0.6;
  const shift = sample.heating_curve_shift != null ? Number(sample.heating_curve_shift) : 0.0;

  let tRef = 12.0;
  if (prog === "reduced" && sample.reduced_setpoint_c != null) {
    tRef = Number(sample.reduced_setpoint_c);
  } else if (sample.normal_setpoint_c != null) {
    tRef = Number(sample.normal_setpoint_c);
  }

  const delta = oat - tRef;
  const raw = tRef + shift - slope * delta * (1.148987 + 0.021 * delta + 247.9e-6 * delta * delta) + 5.0;
  const clamped = Math.max(10.0, Math.min(40.0, raw));
  return Math.round(clamped * 10) / 10;
}

window.computeVitocalTargetLwt = computeVitocalTargetLwt;

const CHANNEL_DEFS = [
  // --- Default Core Channels ---
  { key: "pdc_supply_temp_c", label: "Mandata PdC", unit: "°C", color: "#ff3b30", yAxis: "yTemp", group: "temp", borderWidth: 2.4, active: true, defaultInLegend: true, keywords: "lwt mandata primaria pdc" },
  {
    key: "_target_lwt_c",
    label: "Target LWT Curva",
    unit: "°C",
    color: "#e879f9",
    yAxis: "yTemp",
    group: "temp",
    borderDash: [7, 4],
    borderWidth: 2.0,
    active: true,
    defaultInLegend: true,
    spanGaps: false,
    keywords: "target lwt curva climatica setpoint mandata",
    computed: (s) => computeVitocalTargetLwt(s, false),
  },
  {
    key: "_wo1c_off_ceiling_c",
    label: "Soglia Stacco OFF",
    unit: "°C",
    color: "#fb7185",
    yAxis: "yTemp",
    group: "temp",
    borderDash: [3, 3],
    borderWidth: 1.9,
    active: true,
    defaultInLegend: true,
    spanGaps: false,
    keywords: "soglia stacco off anti stacco 7209 tetto mandata target",
    computed: (s, idx, arr) => {
      if (typeof computeWo1cCutoffMargin !== "function" || !s) return null;
      if (s.viessmann_ok === false || (s.compressor_active !== 1 && !(Number(s.compressor_modulation_percent) > 0))) {
        return null;
      }
      const slice = Array.isArray(arr) ? arr.slice(Math.max(0, idx - 2), idx + 1) : [s];
      const info = computeWo1cCutoffMargin(s, slice, { skipLastPeak: true, skipTrend: true });
      return (info && info.mode === "heating" && info.ceilLwt != null) ? Number(info.ceilLwt) : null;
    },
  },
  { key: "buffer_temp_c", label: "Puffer 150L", unit: "°C", color: "#ff9f0a", yAxis: "yTemp", group: "temp", borderWidth: 2.2, active: true, defaultInLegend: true, keywords: "puffer accumulo inerziale 150l" },
  { key: "indoor_temp_bticino_c", label: "T Casa Corridoio", unit: "°C", color: "#22c55e", yAxis: "yTemp", group: "temp", borderWidth: 2.4, active: true, defaultInLegend: true, keywords: "interna casa corridoio bticino smarther" },
  {
    key: "_target_indoor_temp_c",
    label: "Setpoint Casa Richiesto",
    unit: "°C",
    color: "#10b981",
    yAxis: "yTemp",
    group: "temp",
    stepped: true,
    borderDash: [6, 3],
    borderWidth: 2.0,
    active: false,
    defaultInLegend: true,
    keywords: "setpoint casa richiesto target ambiente comfort temperatura desiderata",
    computed: (s, idx, arr) => {
      if (!s) return null;
      if (s.target_indoor_temp_c != null && !isNaN(Number(s.target_indoor_temp_c))) {
        return Math.round(Number(s.target_indoor_temp_c) * 10) / 10;
      }
      // Fallback for legacy pre-v54 samples without target_indoor_temp_c:
      // in comfort_home (BTicino forced >= 24 C) normal_setpoint_c tracks the integer room setpoint;
      // in away_antifrost (BTicino <= 18 C) use configured t_min_c (default 7.5 C).
      const cfg = (typeof cmdState !== "undefined" && cmdState && cmdState.lastAutopilotConfig) ? cmdState.lastAutopilotConfig : null;
      if (Array.isArray(arr) && idx === arr.length - 1 && cfg && cfg.enabled !== false) {
        if (cfg.mode === "comfort_home" && cfg.comfort_target_temp_c != null) return Number(cfg.comfort_target_temp_c);
        if (cfg.mode === "away_antifrost" && cfg.t_min_c != null) return Number(cfg.t_min_c);
      }
      const btSp = s.indoor_setpoint_bticino_c != null ? Number(s.indoor_setpoint_bticino_c) : null;
      const nSp = s.normal_setpoint_c != null ? Number(s.normal_setpoint_c) : null;
      if (btSp != null && btSp >= 24.0 && nSp != null && nSp >= 10.0 && nSp <= 24.0) {
        return Math.round(nSp * 10) / 10;
      }
      if (btSp != null && btSp <= 10.0) {
        return (cfg && cfg.t_min_c != null) ? Number(cfg.t_min_c) : 7.5;
      }
      return null;
    },
  },
  { key: "external_temp_c", label: "T Esterna OAT", unit: "°C", color: "#00d4ff", yAxis: "yTemp", group: "temp", borderWidth: 2.0, active: true, defaultInLegend: true, keywords: "esterna oat fuori sonda climatica" },
  { key: "pdc_return_temp_c", label: "Ritorno PdC", unit: "°C", color: "#818cf8", yAxis: "yTemp", group: "temp", borderDash: [4, 3], borderWidth: 2.0, active: false, defaultInLegend: true, keywords: "ewt ritorno scambiatore primaria" },
  {
    key: "_delta_lwt_ewt",
    label: "ΔT Primario (LWT−EWT)",
    unit: "K",
    color: "#38bdf8",
    yAxis: "yTemp",
    group: "temp",
    borderDash: [5, 2],
    borderWidth: 2.1,
    active: false,
    defaultInLegend: true,
    keywords: "delta lwt ewt mandata ritorno primario salto termico",
    computed: (s) => (s && s.pdc_supply_temp_c != null && s.pdc_return_temp_c != null)
      ? Math.round((Number(s.pdc_supply_temp_c) - Number(s.pdc_return_temp_c)) * 10) / 10
      : null,
  },
  { key: "dhw_storage_temp_c", label: "Bollitore ACS", unit: "°C", color: "#c084fc", yAxis: "yTemp", group: "temp", borderDash: [2, 3], borderWidth: 2.0, active: false, defaultInLegend: true, keywords: "acs sanitario bollitore acqua calda" },
  { key: "indoor_setpoint_bticino_c", label: "Setpoint BTicino", unit: "°C", color: "#a3e635", yAxis: "yTemp", group: "temp", stepped: true, borderDash: [5, 4], borderWidth: 1.8, active: false, defaultInLegend: true, keywords: "setpoint bticino termostato" },
  {
    key: "_delta_sup_buf",
    label: "ΔT Mandata−Puffer",
    unit: "K",
    color: "#fb7185",
    yAxis: "yTemp",
    group: "temp",
    borderDash: [2, 2],
    borderWidth: 1.8,
    active: false,
    defaultInLegend: true,
    keywords: "delta mandata puffer stratificazione scambio",
    computed: (s) => (s && s.pdc_supply_temp_c != null && s.buffer_temp_c != null)
      ? Math.round((Number(s.pdc_supply_temp_c) - Number(s.buffer_temp_c)) * 10) / 10
      : null,
  },
  {
    key: "compressor_modulation_percent",
    label: "Modulazione Inverter",
    unit: "%",
    color: "#fde047",
    yAxis: "yOther",
    group: "system",
    borderWidth: 1.8,
    fill: true,
    backgroundColor: "rgba(253, 224, 71, 0.08)",
    active: true,
    defaultInLegend: true,
    keywords: "modulazione inverter compressore percentuale carico",
  },
  { key: "primary_pump_rotation_percent", label: "Ventola ODU (Primario)", unit: "%", color: "#34d399", yAxis: "yOther", group: "system", borderWidth: 2.0, active: false, defaultInLegend: true, keywords: "ventola odu evaporatore primario p1 velocità rotazione" },
  { key: "hot_gas_pressure_bar", label: "Gas Caldo", unit: "bar", color: "#f472b6", yAxis: "yOther", group: "system", borderDash: [6, 3], borderWidth: 1.8, active: false, defaultInLegend: true, keywords: "pressione gas caldo bar refrigerante" },
  {
    key: "_cop_instant",
    label: "COP Istantaneo",
    unit: "COP",
    color: "#10b981",
    yAxis: "yOther",
    group: "system",
    borderWidth: 2.0,
    active: false,
    defaultInLegend: true,
    keywords: "cop istantaneo rendimento efficienza reale en14511",
    computed: (s) => {
      if (!s || s.viessmann_ok === false || String(s.compressor_phase || "").toLowerCase() === "unreachable") return null;
      const p = estimateSamplePower(s);
      return p.cop != null ? Number(p.cop.toFixed(2)) : null;
    },
  },
  { key: "cop_heating", label: "COP Stag. WO1C", unit: "COP", color: "#2dd4bf", yAxis: "yOther", group: "system", borderWidth: 2.0, active: false, defaultInLegend: true, keywords: "cop stagionale wo1c rendimento efficienza riscaldamento" },
  { key: "humidity_percent", label: "Umidità Casa", unit: "%", color: "#94a3b8", yAxis: "yOther", group: "system", borderDash: [3, 4], borderWidth: 1.8, active: false, defaultInLegend: true, keywords: "umidità relativa casa" },

  // --- Extra Searchable Channels (Added on demand via 🔍 + Canali) ---
  {
    key: "_t_cond_c",
    label: "T Condensazione R410A",
    unit: "°C",
    color: "#f472b6",
    yAxis: "yTemp",
    group: "temp",
    borderDash: [4, 2],
    borderWidth: 1.9,
    active: false,
    defaultInLegend: false,
    keywords: "condensazione r410a saturazione pressione gas caldo",
    computed: (s) => s ? computeR410aCondTempC(s.hot_gas_pressure_bar) : null,
  },
  {
    key: "_subcooling_k",
    label: "Sottoraffreddamento R410A",
    unit: "K",
    color: "#22d3ee",
    yAxis: "yTemp",
    group: "temp",
    borderWidth: 2.0,
    active: false,
    defaultInLegend: false,
    keywords: "subcooling sottoraffreddamento carica gas refrigerante frigo",
    computed: (s) => {
      if (!s || s.liquid_gas_temp_c == null) return null;
      const tc = computeR410aCondTempC(s.hot_gas_pressure_bar);
      return tc != null ? Math.round((tc - Number(s.liquid_gas_temp_c)) * 10) / 10 : null;
    },
  },
  {
    key: "_evap_depression_k",
    label: "Depressione Evap. (OAT−Tsuc)",
    unit: "K",
    color: "#38bdf8",
    yAxis: "yTemp",
    group: "temp",
    borderDash: [5, 2],
    borderWidth: 2.0,
    active: false,
    defaultInLegend: false,
    keywords: "depressione evaporatore brina defrost ghiaccio aspirazione oat",
    computed: (s) => (s && s.external_temp_c != null && s.suction_gas_temp_c != null)
      ? Math.round((Number(s.external_temp_c) - Number(s.suction_gas_temp_c)) * 10) / 10
      : null,
  },
  {
    key: "_discharge_superheat_k",
    label: "Surriscald. Scarico (Thot−Tc)",
    unit: "K",
    color: "#fb923c",
    yAxis: "yTemp",
    group: "temp",
    borderDash: [3, 2],
    borderWidth: 1.8,
    active: false,
    defaultInLegend: false,
    keywords: "surriscaldamento scarico discharge superheat gas caldo carica",
    computed: (s) => {
      if (!s || s.hot_gas_temp_c == null) return null;
      const tc = computeR410aCondTempC(s.hot_gas_pressure_bar);
      return tc != null ? Math.round((Number(s.hot_gas_temp_c) - tc) * 10) / 10 : null;
    },
  },
  {
    key: "_delta_buf_target",
    label: "Scarto Puffer − Target LWT",
    unit: "K",
    color: "#e879f9",
    yAxis: "yTemp",
    group: "temp",
    borderDash: [4, 3],
    borderWidth: 1.9,
    active: false,
    defaultInLegend: false,
    keywords: "scarto puffer target lwt isteresi stacco setpoint wo1c",
    computed: (s) => {
      const tgt = computeVitocalTargetLwt(s, false);
      return (s && s.buffer_temp_c != null && tgt != null)
        ? Math.round((Number(s.buffer_temp_c) - tgt) * 10) / 10
        : null;
    },
  },
  { key: "primary_supply_temp_c", label: "T Aria Ingresso ODU", unit: "°C", color: "#7dd3fc", yAxis: "yTemp", group: "temp", borderWidth: 1.8, active: false, defaultInLegend: false, keywords: "aria ingresso evaporatore odu esterna primaria" },
  { key: "hot_gas_temp_c", label: "T Gas Caldo Frigo", unit: "°C", color: "#f97316", yAxis: "yTemp", group: "temp", borderWidth: 1.8, active: false, defaultInLegend: false, keywords: "temperatura gas caldo scarico compressore frigo" },
  { key: "liquid_gas_temp_c", label: "T Gas Liquido Frigo", unit: "°C", color: "#06b6d4", yAxis: "yTemp", group: "temp", borderWidth: 1.8, active: false, defaultInLegend: false, keywords: "temperatura gas liquido condensatore frigo" },
  { key: "suction_gas_temp_c", label: "T Gas Aspirazione", unit: "°C", color: "#60a5fa", yAxis: "yTemp", group: "temp", borderWidth: 1.8, active: false, defaultInLegend: false, keywords: "temperatura gas aspirazione evaporatore frigo" },
  {
    key: "_delta_buf_ewt",
    label: "ΔT Puffer−Ritorno",
    unit: "K",
    color: "#fbbf24",
    yAxis: "yTemp",
    group: "temp",
    borderDash: [4, 2],
    borderWidth: 1.8,
    active: false,
    defaultInLegend: false,
    keywords: "delta puffer ritorno ewt stratificazione secondario",
    computed: (s) => (s && s.buffer_temp_c != null && s.pdc_return_temp_c != null)
      ? Math.round((Number(s.buffer_temp_c) - Number(s.pdc_return_temp_c)) * 10) / 10
      : null,
  },
  {
    key: "_delta_in_oat",
    label: "ΔT Casa−Esterno",
    unit: "K",
    color: "#4ade80",
    yAxis: "yTemp",
    group: "temp",
    borderDash: [3, 3],
    borderWidth: 1.8,
    active: false,
    defaultInLegend: false,
    keywords: "salto termico casa esterna dispersione involucro",
    computed: (s) => (s && s.indoor_temp_bticino_c != null && s.external_temp_c != null)
      ? Math.round((Number(s.indoor_temp_bticino_c) - Number(s.external_temp_c)) * 10) / 10
      : null,
  },
  {
    key: "_wo1c_sat_pct",
    label: "Saturaz. Anti-Stacco 7209",
    unit: "%",
    color: "#f43f5e",
    yAxis: "yOther",
    group: "other",
    borderDash: [4, 2],
    borderWidth: 2.1,
    active: false,
    defaultInLegend: false,
    keywords: "anti stacco 7209 saturazione margine puffer on off isteresi",
    computed: (s, idx, arr) => {
      if (typeof computeWo1cCutoffMargin !== "function" || !s) return null;
      const slice = Array.isArray(arr) ? arr.slice(Math.max(0, idx - 25), idx + 1) : [s];
      const info = computeWo1cCutoffMargin(s, slice);
      return (info && info.mode === "heating" && info.pct != null) ? Number(info.pct) : null;
    },
  },
  { key: "normal_setpoint_c", label: "Setpoint Normale PdC", unit: "°C", color: "#f43f5e", yAxis: "yTemp", group: "temp", stepped: true, borderDash: [6, 3], borderWidth: 1.7, active: false, defaultInLegend: false, keywords: "setpoint normale pdc curva" },
  { key: "reduced_setpoint_c", label: "Setpoint Ridotta PdC", unit: "°C", color: "#ec4899", yAxis: "yTemp", group: "temp", stepped: true, borderDash: [3, 3], borderWidth: 1.7, active: false, defaultInLegend: false, keywords: "setpoint ridotta pdc curva" },
  { key: "dhw_setpoint_c", label: "Setpoint Bollitore ACS", unit: "°C", color: "#a855f7", yAxis: "yTemp", group: "temp", stepped: true, borderDash: [2, 3], borderWidth: 1.7, active: false, defaultInLegend: false, keywords: "setpoint bollitore acs sanitario" },
  { key: "heating_curve_shift", label: "Curva Livello (Shift)", unit: "K", color: "#c084fc", yAxis: "yTemp", group: "temp", stepped: true, borderWidth: 1.7, active: false, defaultInLegend: false, keywords: "curva shift livello parallelo" },
  {
    key: "_thermal_power_kw",
    label: "Potenza Termica Stimata",
    unit: "kWₜ",
    color: "#fb923c",
    yAxis: "yOther",
    group: "system",
    borderWidth: 2.0,
    active: false,
    defaultInLegend: false,
    keywords: "potenza resa termica kw calore",
    computed: (s, idx, arr) => s ? Number(estimateSamplePower(s, (Array.isArray(arr) && idx > 0) ? arr[idx - 1] : null).pThermalKw.toFixed(2)) : null,
  },
  {
    key: "_elec_power_kw",
    label: "Potenza Elettrica Stimata",
    unit: "kWₑ",
    color: "#eab308",
    yAxis: "yOther",
    group: "system",
    borderWidth: 1.8,
    active: false,
    defaultInLegend: false,
    keywords: "potenza elettrica assorbita kw consumo",
    computed: (s, idx, arr) => s ? Number(estimateSamplePower(s, (Array.isArray(arr) && idx > 0) ? arr[idx - 1] : null).pElecKw.toFixed(2)) : null,
  },
  { key: "cop_total", label: "COP Totale Macchina", unit: "COP", color: "#14b8a6", yAxis: "yOther", group: "system", borderWidth: 1.8, active: false, defaultInLegend: false, keywords: "cop totale rendimento" },
  { key: "cop_dhw", label: "COP Sanitario ACS", unit: "COP", color: "#a78bfa", yAxis: "yOther", group: "system", borderWidth: 1.8, active: false, defaultInLegend: false, keywords: "cop acs sanitario" },
  { key: "heating_curve_slope", label: "Curva Inclinazione (Slope)", unit: "", color: "#38bdf8", yAxis: "yOther", group: "system", stepped: true, borderWidth: 1.7, active: false, defaultInLegend: false, keywords: "curva slope inclinazione" },
  {
    key: "_heating_rod_duty_pct",
    label: "Resistenza Elettrica ON/OFF",
    unit: "%",
    color: "#f43f5e",
    backgroundColor: "rgba(244, 63, 94, 0.18)",
    fill: true,
    yAxis: "yOther",
    group: "system",
    stepped: true,
    borderWidth: 2.0,
    active: false,
    defaultInLegend: false,
    keywords: "resistenza elettrica backup s1 s2 on off duty runtime",
    computed: (s, idx, arr) => {
      if (!s || s.heating_rod_level1_s == null) return null;
      return computeSmoothedHeatingRodInterval(arr, idx).dutyPct;
    },
  },
  { key: "compressor_hours", label: "Ore Compressore", unit: "h", color: "#cbd5e1", yAxis: "yOther", group: "system", borderWidth: 1.7, active: false, defaultInLegend: false, keywords: "ore compressore totali runtime" },
  { key: "compressor_starts", label: "Avvii Compressore", unit: "avvii", color: "#94a3b8", yAxis: "yOther", group: "system", stepped: true, borderWidth: 1.7, active: false, defaultInLegend: false, keywords: "avvii starts compressore accensioni" },
  { key: "grundfos_pump_active", label: "Stato Grundfos (0/1)", unit: "", color: "#10b981", yAxis: "yOther", group: "system", stepped: true, borderWidth: 1.8, active: false, defaultInLegend: false, keywords: "grundfos pompa rilancio consenso stato" },
];

(function hydrateChannelLegendFlags() {
  const savedExtras = loadExtraChannelsSet();
  for (let i = 0; i < CHANNEL_DEFS.length; i++) {
    const ch = CHANNEL_DEFS[i];
    ch.inLegend = Boolean(ch.defaultInLegend || savedExtras.has(ch.key));
  }
})();

const CHART_PRESETS = {
  thermo: ["pdc_supply_temp_c", "_target_lwt_c", "_wo1c_off_ceiling_c", "buffer_temp_c", "indoor_temp_bticino_c", "external_temp_c", "compressor_modulation_percent"],
  inverter: ["pdc_supply_temp_c", "pdc_return_temp_c", "_target_lwt_c", "_wo1c_off_ceiling_c", "_delta_lwt_ewt", "primary_pump_rotation_percent", "compressor_modulation_percent", "hot_gas_pressure_bar", "_cop_instant"],
  home: ["indoor_temp_bticino_c", "indoor_setpoint_bticino_c", "external_temp_c", "buffer_temp_c", "humidity_percent"],
  all: null,
};

const Y_AXIS_CONFIG = {
  yTemp: {
    title: "🌡️ Scala Asse Sinistro (°C)",
    shortLabel: "°C",
    presets: [
      { label: "-5 .. 35 °C", min: -5, max: 35 },
      { label: "0 .. 30 °C", min: 0, max: 30 },
      { label: "0 .. 45 °C", min: 0, max: 45 },
      { label: "5 .. 25 °C", min: 5, max: 25 },
    ],
  },
  yOther: {
    title: "📊 Scala Asse Destro (% / bar / COP)",
    shortLabel: "%",
    presets: [
      { label: "0 .. 100 %", min: 0, max: 100 },
      { label: "0 .. 50", min: 0, max: 50 },
      { label: "0 .. 25", min: 0, max: 25 },
      { label: "0 .. 10", min: 0, max: 10 },
    ],
  },
};

const ACTIVITY_STYLES = {
  1: { fill: "rgba(245, 158, 11, 0.14)", ribbon: "rgba(245, 158, 11, 0.90)", pillBorder: "#f59e0b", pillLabel: "PdC", text: "🔥 Stato: Solo PdC ON" },
  2: { fill: "rgba(56, 189, 248, 0.14)", ribbon: "rgba(56, 189, 248, 0.90)", pillBorder: "#38bdf8", pillLabel: "GF", text: "💧 Stato: Solo Grundfos ON" },
  3: { fill: "rgba(16, 185, 129, 0.19)", ribbon: "rgba(16, 185, 129, 0.94)", pillBorder: "#10b981", pillLabel: "PdC+GF", text: "⚡ Stato: PdC + Grundfos ON" },
};

function loadYAxisCustom() {
  const defaults = {
    yTemp: { locked: false, min: null, max: null },
    yOther: { locked: false, min: null, max: null },
  };
  try {
    const raw = localStorage.getItem(Y_SCALE_STORAGE_KEY);
    if (!raw) return defaults;
    const parsed = JSON.parse(raw);
    for (const key of ["yTemp", "yOther"]) {
      if (parsed[key] && parsed[key].locked && typeof parsed[key].min === "number" && typeof parsed[key].max === "number" && parsed[key].max > parsed[key].min) {
        defaults[key] = { locked: true, min: parsed[key].min, max: parsed[key].max };
      }
    }
  } catch (e) {}
  return defaults;
}

function saveYAxisCustom() {
  try {
    localStorage.setItem(Y_SCALE_STORAGE_KEY, JSON.stringify(yAxisCustom));
  } catch (e) {}
}

function clamp(v, lo, hi) {
  return Math.max(lo, Math.min(hi, v));
}

function formatDurationCompact(minutes) {
  const m = Math.max(0, Math.round(minutes || 0));
  if (m < 60) return `${m}m`;
  const h = Math.floor(m / 60);
  const rem = m % 60;
  return rem === 0 ? `${h}h` : `${h}h${String(rem).padStart(2, "0")}m`;
}

function parseSamplesChrono(samples) {
  if (!samples || !samples.length) return [];
  const list = [];
  for (let i = 0; i < samples.length; i++) {
    const s = samples[i];
    if (!s || !s.timestamp_utc) continue;
    const ts = new Date(s.timestamp_utc).getTime();
    if (!isNaN(ts) && ts > 0) {
      list.push({ sample: s, ts });
    }
  }
  list.sort((a, b) => a.ts - b.ts);
  return list;
}

function getBlackoutFlags(chronoFiltered) {
  if (!chronoFiltered || !chronoFiltered.length) return [];
  const rawSamples = chronoFiltered.map(it => it.sample);
  if (typeof window.markFrozenBlackoutSamples === "function") {
    return window.markFrozenBlackoutSamples(rawSamples);
  }
  return rawSamples.map(s => Boolean(
    s && (
      s.viessmann_ok === false ||
      String(s.compressor_phase || "").toLowerCase() === "unreachable"
    )
  ));
}

function buildOfflineRuns(chronoFiltered, blackoutFlags) {
  const runs = [];
  if (!chronoFiltered || !chronoFiltered.length || !blackoutFlags) return runs;
  let cur = null;
  const maxGapMs = 20 * 60 * 1000;
  for (let i = 0; i < chronoFiltered.length; i++) {
    const ts = chronoFiltered[i].ts;
    const isOff = Boolean(blackoutFlags[i]);
    if (!isOff) {
      if (cur) {
        runs.push(cur);
        cur = null;
      }
      continue;
    }
    if (cur && (ts - cur.endTs) <= maxGapMs) {
      cur.endTs = ts;
      cur.endIdx = i;
    } else {
      if (cur) runs.push(cur);
      cur = { startTs: ts, endTs: ts, startIdx: i, endIdx: i, segStart: ts, segEnd: ts, durationMin: 0 };
    }
  }
  if (cur) runs.push(cur);
  for (let i = 0; i < runs.length; i++) {
    const r = runs[i];
    if (r.startIdx > 0 && (r.startTs - chronoFiltered[r.startIdx - 1].ts) <= maxGapMs) {
      r.segStart = (chronoFiltered[r.startIdx - 1].ts + r.startTs) / 2;
    }
    if (r.endIdx + 1 < chronoFiltered.length && (chronoFiltered[r.endIdx + 1].ts - r.endTs) <= maxGapMs) {
      r.segEnd = (r.endTs + chronoFiltered[r.endIdx + 1].ts) / 2;
    }
    r.durationMin = Math.max(1, Math.round((r.segEnd - r.segStart) / 60000));
  }
  return runs;
}

/**
 * Classifies each sample into 0=Standby, 1=Solo PdC, 2=Solo Grundfos, 3=PdC+Grundfos,
 * smoothing isolated single-sample nulls and transient cloud glitches (e.g. Viessmann empty
 * poll with all sensors null, or BTicino Wi-Fi sleep code 6 logging GF=0 while SP >> T_in).
 * Blackout/frozen fallback samples are kept strictly neutral (state=0) so offline bands render cleanly.
 */
function classifyActivityStates(chronoFiltered, blackoutFlags) {
  const n = chronoFiltered.length;
  const bo = Array.isArray(blackoutFlags) ? blackoutFlags : getBlackoutFlags(chronoFiltered);
  const raw = chronoFiltered.map(({ sample, ts }, idx) => {
    if (bo[idx]) {
      return { ts, compOn: false, gfOn: false, btDemanding: false, offline: true };
    }
    const viessmannCorrupted =
      sample.viessmann_ok === false ||
      (sample.pdc_supply_temp_c == null &&
       sample.active_program == null &&
       sample.compressor_modulation_percent == null);
    const compKnown = !viessmannCorrupted && (sample.compressor_active != null || sample.compressor_modulation_percent != null);
    const compOn = compKnown ? (sample.compressor_active === 1 || (Number(sample.compressor_modulation_percent) || 0) > 0) : null;
    const gfKnown = sample.grundfos_pump_active != null;
    const gfOn = gfKnown ? (sample.grundfos_pump_active === 1) : null;
    const btDemanding =
      sample.indoor_setpoint_bticino_c != null &&
      sample.indoor_temp_bticino_c != null &&
      Number(sample.indoor_setpoint_bticino_c) >= Number(sample.indoor_temp_bticino_c) + 1.5;
    return { ts, compOn, gfOn, btDemanding, offline: false };
  });

  const maxNeighborSpan = 20 * 60 * 1000;
  const maxGlitchSpan = 6 * 60 * 1000;
  return raw.map((item, i) => {
    if (item.offline) {
      return { ts: item.ts, state: 0, comp: false, gf: false, offline: true };
    }
    let comp = item.compOn;
    if (comp === null) {
      comp = (i > 0 && i < n - 1 && (raw[i + 1].ts - raw[i - 1].ts) <= maxNeighborSpan && raw[i - 1].compOn === true && raw[i + 1].compOn === true);
    }
    let gf = item.gfOn;
    if (gf === null) {
      gf = (i > 0 && i < n - 1 && (raw[i + 1].ts - raw[i - 1].ts) <= maxNeighborSpan && raw[i - 1].gfOn === true && raw[i + 1].gfOn === true);
    } else if (
      gf === false &&
      item.btDemanding &&
      i > 0 &&
      i < n - 1 &&
      (raw[i + 1].ts - raw[i - 1].ts) <= maxGlitchSpan &&
      raw[i - 1].gfOn === true &&
      raw[i + 1].gfOn === true
    ) {
      // Smooth historical 1-sample Netatmo code 6 Wi-Fi sleep drop while thermostat setpoint >> room temp
      gf = true;
    }
    const state = (comp ? 1 : 0) + (gf ? 2 : 0);
    return { ts: item.ts, state, comp: Boolean(comp), gf: Boolean(gf), offline: false };
  });
}

/**
 * Bridges brief transient offline polls (<= 10 min) between identical active states so
 * single-poll gateway drops do not split continuous cycles or create false Stop SP markers,
 * while preserving original `offlineRuns` bands and HUD offline inspection.
 */
function bridgeShortOfflineStates(states, maxBridgeMs = 10 * 60 * 1000) {
  if (!Array.isArray(states) || !states.length) return [];
  const out = states.map(s => ({ ...s }));
  let i = 0;
  while (i < out.length) {
    if (!out[i].offline) {
      i++;
      continue;
    }
    let j = i;
    while (j < out.length && out[j].offline) j++;
    const prevIdx = i - 1;
    const nextIdx = j;
    if (prevIdx >= 0 && nextIdx < out.length && (out[nextIdx].ts - out[prevIdx].ts) <= maxBridgeMs) {
      const prev = out[prevIdx];
      const next = out[nextIdx];
      if ((prev.comp && next.comp) || (!prev.comp && prev.gf && !next.comp && next.gf)) {
        const comp = prev.comp && next.comp;
        const gf = prev.gf && next.gf ? true : ((!prev.gf && !next.gf) ? false : prev.gf);
        const state = (comp ? 1 : 0) + (gf ? 2 : 0);
        for (let k = i; k < j; k++) {
          out[k] = { ts: out[k].ts, state, comp, gf, offline: false, bridged: true };
        }
      }
    }
    i = j;
  }
  return out;
}

function computeRunEnergyMetrics(startIdx, endIdx, durationMin, chronoFiltered) {
  let thermalKwh = 0;
  let elecKwh = 0;
  let totalH = 0;
  let lastValidSample = null;
  if (chronoFiltered && chronoFiltered.length) {
    for (let k = startIdx; k <= endIdx && k < chronoFiltered.length; k++) {
      const rawS = chronoFiltered[k].sample;
      const isOfflineSample = !rawS || rawS.viessmann_ok === false || String(rawS.compressor_phase || "").toLowerCase() === "unreachable" || (rawS.pdc_supply_temp_c == null && rawS.compressor_modulation_percent == null);
      const refS = (isOfflineSample && lastValidSample) ? lastValidSample : rawS;
      if (!isOfflineSample && rawS) lastValidSample = rawS;
      const prevRef = (k > startIdx && chronoFiltered[k - 1]) ? chronoFiltered[k - 1].sample : null;
      const pwr = estimateSamplePower(refS, prevRef);
      let dtMs = 60000;
      if (k < endIdx && k + 1 < chronoFiltered.length) {
        dtMs = clamp(chronoFiltered[k + 1].ts - chronoFiltered[k].ts, 15000, 15 * 60 * 1000);
      } else if (k > startIdx) {
        dtMs = clamp(chronoFiltered[k].ts - chronoFiltered[k - 1].ts, 15000, 15 * 60 * 1000);
      } else {
        dtMs = Math.max(1, durationMin) * 60000;
      }
      const dtH = dtMs / 3600000.0;
      thermalKwh += pwr.pThermalKw * dtH;
      elecKwh += pwr.pElecKw * dtH;
      totalH += dtH;
    }
  }
  const durH = totalH > 0 ? totalH : (Math.max(1, durationMin) / 60.0);
  return {
    avgThermalKw: Math.max(0, thermalKwh / durH),
    avgElecKw: Math.max(0, elecKwh / durH),
    thermalKwh: Math.max(0, thermalKwh),
    elecKwh: Math.max(0, elecKwh),
  };
}

/**
 * Integrates energy, thermal yield, active runtime, and net COP strictly clipped to [vMin, vMax].
 * Keeps every visible-span KPI (top strip + zoomed activity-band pills) 100% consistent with plotted X bounds.
 */
function computeSpanEnergyStats(chrono, blackoutFlags, vMin, vMax, runStates = null) {
  const spanMs = Math.max(0, (vMax != null && vMin != null) ? (vMax - vMin) : 0);
  if (!Array.isArray(chrono) || !chrono.length || vMin == null || vMax == null || vMax <= vMin) {
    return { spanMs, onMin: 0, elecKwh: 0, thermalKwh: 0, avgElecKw: 0, avgThermalKw: 0, netCop: null };
  }
  const bo = Array.isArray(blackoutFlags) ? blackoutFlags : getBlackoutFlags(chrono);
  const maxNeighborMs = 25 * 60 * 1000;
  let elecKwh = 0;
  let thermalKwh = 0;
  let compElecKwh = 0;
  let onMs = 0;
  let lastValidSample = null;

  for (let i = 0; i < chrono.length; i++) {
    if (bo[i]) continue;
    const item = chrono[i];
    const s = item.sample;
    const phase = String((s && s.compressor_phase) || "").toLowerCase();
    const isCorrupted = !s || s.viessmann_ok === false || phase === "unreachable" ||
      (s.pdc_supply_temp_c == null && s.compressor_modulation_percent == null);
    let refS = s;
    if (isCorrupted) {
      if (runStates && runStates[i] && runStates[i].bridged && lastValidSample) {
        refS = lastValidSample;
      } else {
        continue;
      }
    } else {
      lastValidSample = s;
    }

    const leftEdge = (i > 0 && !bo[i - 1] && (item.ts - chrono[i - 1].ts) <= maxNeighborMs)
      ? (chrono[i - 1].ts + item.ts) / 2
      : (item.ts - 150000);
    const rightEdge = (i + 1 < chrono.length && !bo[i + 1] && (chrono[i + 1].ts - item.ts) <= maxNeighborMs)
      ? (item.ts + chrono[i + 1].ts) / 2
      : (item.ts + 150000);

    const segStart = Math.max(leftEdge, vMin);
    const segEnd = Math.min(rightEdge, vMax);
    if (segEnd <= segStart) continue;

    const dtMs = segEnd - segStart;
    const dtH = dtMs / 3600000.0;
    const prevRef = (i > 0 && !bo[i - 1] && chrono[i - 1]) ? chrono[i - 1].sample : null;
    const pwr = estimateSamplePower(refS, prevRef);
    elecKwh += pwr.pElecKw * dtH;
    thermalKwh += pwr.pThermalKw * dtH;
    const isComp = (refS.compressor_active === 1) || ((Number(refS.compressor_modulation_percent) || 0) > 0);
    if (isComp) {
      onMs += dtMs;
      compElecKwh += pwr.pElecKw * dtH;
    }
  }

  const netThermal = Math.max(0, thermalKwh);
  const onH = onMs / 3600000.0;
  return {
    spanMs,
    onMin: Math.round(onMs / 60000),
    elecKwh,
    thermalKwh: netThermal,
    avgElecKw: onH > 0 ? (compElecKwh / onH) : 0,
    avgThermalKw: onH > 0 ? (netThermal / onH) : 0,
    netCop: (elecKwh > 0.05 && netThermal > 0) ? (netThermal / elecKwh) : null,
  };
}

function buildActivityRuns(states, chronoFiltered) {
  const runs = [];
  let cur = null;
  let prevTs = null;
  const maxGapMs = 25 * 60 * 1000;

  for (let i = 0; i < states.length; i++) {
    const { ts, state } = states[i];
    if (state === 0) {
      if (cur) {
        runs.push(cur);
        cur = null;
      }
    } else if (cur && cur.state === state && prevTs !== null && (ts - prevTs) <= maxGapMs) {
      cur.endTs = ts;
      cur.endIdx = i;
    } else {
      if (cur) runs.push(cur);
      cur = { state, startTs: ts, endTs: ts, startIdx: i, endIdx: i, segStart: ts, segEnd: ts, durationMin: 0 };
    }
    prevTs = ts;
  }
  if (cur) runs.push(cur);

  for (let i = 0; i < runs.length; i++) {
    const r = runs[i];
    const hasAdjacentPrev = i > 0 && r.startIdx === runs[i - 1].endIdx + 1 && (r.startTs - runs[i - 1].endTs) <= maxGapMs;
    const hasAdjacentNext = i < runs.length - 1 && runs[i + 1].startIdx === r.endIdx + 1 && (runs[i + 1].startTs - r.endTs) <= maxGapMs;

    if (hasAdjacentPrev) {
      const mid = (runs[i - 1].endTs + r.startTs) / 2;
      runs[i - 1].segEnd = mid;
      r.segStart = mid;
    } else if (r.startTs === r.endTs && !hasAdjacentNext) {
      r.segStart = r.startTs - 150000;
    } else {
      r.segStart = r.startTs;
    }

    if (!hasAdjacentNext) {
      if (r.startTs === r.endTs && !hasAdjacentPrev) {
        r.segEnd = r.endTs + 150000;
      } else {
        r.segEnd = r.endTs;
      }
    }
  }

  for (let i = 0; i < runs.length; i++) {
    const r = runs[i];
    r.durationMin = Math.max(1, Math.round((r.segEnd - r.segStart) / 60000));
    if (r.state === 1 || r.state === 3) {
      const metrics = computeRunEnergyMetrics(r.startIdx, r.endIdx, r.durationMin, chronoFiltered);
      r.avgThermalKw = metrics.avgThermalKw;
      r.avgElecKw = metrics.avgElecKw;
      r.thermalKwh = metrics.thermalKwh;
      r.elecKwh = metrics.elecKwh;
    } else {
      r.avgThermalKw = 0;
      r.avgElecKw = 0;
      r.thermalKwh = 0;
      r.elecKwh = 0;
    }
  }

  return runs;
}

function buildCompressorOnRuns(states, chronoFiltered) {
  const runs = [];
  let cur = null;
  let prevTs = null;
  const maxGapMs = 25 * 60 * 1000;

  for (let i = 0; i < states.length; i++) {
    const s = states[i];
    if (!s.comp) {
      if (cur) {
        runs.push(cur);
        cur = null;
      }
    } else if (cur && prevTs !== null && (s.ts - prevTs) <= maxGapMs) {
      cur.endTs = s.ts;
      cur.endIdx = i;
    } else {
      if (cur) runs.push(cur);
      cur = { startTs: s.ts, endTs: s.ts, startIdx: i, endIdx: i };
    }
    prevTs = s.ts;
  }
  if (cur) runs.push(cur);

  for (let i = 0; i < runs.length; i++) {
    const r = runs[i];
    const startEdge = (r.startIdx > 0 && (r.startTs - states[r.startIdx - 1].ts) <= maxGapMs)
      ? (states[r.startIdx - 1].ts + r.startTs) / 2
      : r.startTs;
    const endEdge = (r.endIdx + 1 < states.length && (states[r.endIdx + 1].ts - r.endTs) <= maxGapMs)
      ? (r.endTs + states[r.endIdx + 1].ts) / 2
      : r.endTs;
    r.durationMin = Math.max(2, Math.round((endEdge - startEdge) / 60000));
    const metrics = computeRunEnergyMetrics(r.startIdx, r.endIdx, r.durationMin, chronoFiltered);
    r.avgThermalKw = metrics.avgThermalKw;
    r.avgElecKw = metrics.avgElecKw;
    r.thermalKwh = metrics.thermalKwh;
    r.elecKwh = metrics.elecKwh;
  }
  return runs;
}

/**
 * Detects events where the heat pump compressor shut off immediately after reaching
 * or exceeding its calculated Target LWT (saturation / inability to modulate lower).
 */
function detectSetpointCutoffEvents(chronoFiltered, states) {
  const events = [];
  if (!chronoFiltered || !chronoFiltered.length || !states || states.length !== chronoFiltered.length) {
    return events;
  }

  const maxGapMs = 25 * 60 * 1000;
  let runStart = null;

  for (let i = 0; i < states.length; i++) {
    if (states[i].comp) {
      if (runStart === null) runStart = i;
      continue;
    }
    if (runStart === null) continue;

    const endIdx = i - 1;
    const offIdx = i;
    if ((chronoFiltered[offIdx].ts - chronoFiltered[endIdx].ts) <= maxGapMs) {
      const endSample = chronoFiltered[endIdx].sample;
      const offSample = chronoFiltered[offIdx].sample;
      const phaseOff = String(offSample.compressor_phase || "").toLowerCase();
      const isOffPollOffline = Boolean(
        states[offIdx].offline ||
        offSample.viessmann_ok === false ||
        phaseOff === "unreachable" ||
        !offSample.active_program
      );
      if (isOffPollOffline) {
        runStart = null;
        continue;
      }
      const progEnd = (endSample.active_program || "").toLowerCase();
      const progOff = (offSample.active_program || "").toLowerCase();
      const phaseEnd = String(endSample.compressor_phase || "").toLowerCase();

      if (progEnd !== "standby" && progOff !== "standby" && !phaseEnd.includes("defrost")) {
        const targetLwt = computeVitocalTargetLwt(endSample, false);
        if (targetLwt !== null) {
          const checkStart = Math.max(runStart, endIdx - 1);
          let peakSup = -Infinity;
          let peakBuf = -Infinity;
          for (let k = checkStart; k <= offIdx; k++) {
            const sk = chronoFiltered[k].sample;
            if (sk.pdc_supply_temp_c != null && !isNaN(Number(sk.pdc_supply_temp_c))) {
              peakSup = Math.max(peakSup, Number(sk.pdc_supply_temp_c));
            }
            if (sk.buffer_temp_c != null && !isNaN(Number(sk.buffer_temp_c))) {
              peakBuf = Math.max(peakBuf, Number(sk.buffer_temp_c));
            }
          }
          if (peakSup >= targetLwt - 0.5 || peakBuf >= targetLwt - 0.5) {
            const lastOnSup = endSample.pdc_supply_temp_c != null ? Number(endSample.pdc_supply_temp_c) : null;
            const yVal = (lastOnSup !== null && !isNaN(lastOnSup)) ? lastOnSup : (peakSup > -Infinity ? peakSup : targetLwt);
            const durMin = Math.max(2, Math.round((chronoFiltered[offIdx].ts - chronoFiltered[runStart].ts) / 60000));
            events.push({
              ts: chronoFiltered[endIdx].ts,
              offTs: chronoFiltered[offIdx].ts,
              yVal,
              peakSup: peakSup > -Infinity ? Math.round(peakSup * 10) / 10 : yVal,
              peakBuf: peakBuf > -Infinity ? Math.round(peakBuf * 10) / 10 : null,
              targetLwt,
              lastMod: endSample.compressor_modulation_percent != null ? Math.round(Number(endSample.compressor_modulation_percent)) : null,
              durationMin: durMin,
              gfOn: Boolean(states[endIdx].gf),
            });
          }
        }
      }
    }
    runStart = null;
  }

  return events;
}

function classifyDefrostSample(chronoFiltered, idx, blackoutFlags) {
  if (!Array.isArray(chronoFiltered) || typeof idx !== "number" || idx < 0 || idx >= chronoFiltered.length) return null;
  if (Array.isArray(blackoutFlags) && blackoutFlags[idx]) return null;
  const item = chronoFiltered[idx];
  const s = item && item.sample ? item.sample : item;
  if (!s || s.viessmann_ok === false) return null;
  const phase = String(s.compressor_phase || "").toLowerCase();
  if (phase === "unreachable") return null;
  if (phase.includes("defrost")) return { hidden: false };

  const mod = Number(s.compressor_modulation_percent) || 0;
  const isRunning = (s.compressor_active === 1) || (mod > 0);
  if (!isRunning) return null;
  const isDhwCur = isDhwChargingSampleChart(s);

  const lwt = s.pdc_supply_temp_c != null ? Number(s.pdc_supply_temp_c) : null;
  const ewt = s.pdc_return_temp_c != null ? Number(s.pdc_return_temp_c) : null;
  const tsuc = s.suction_gas_temp_c != null ? Number(s.suction_gas_temp_c) : null;
  const oat = s.external_temp_c != null ? Number(s.external_temp_c) : null;
  const buf = s.buffer_temp_c != null ? Number(s.buffer_temp_c) : null;
  const phg = s.hot_gas_pressure_bar != null ? Number(s.hot_gas_pressure_bar) : null;

  if (mod > 0 && !isDhwCur && lwt != null && ewt != null && lwt < 45.0 && (lwt - ewt) <= 0.5) return { hidden: true };
  if (mod > 0 && isDhwCur && lwt != null && ewt != null && lwt < 45.0 && (lwt - ewt) <= 0.0) return { hidden: true };
  if (tsuc != null && oat != null && (tsuc - oat) >= 8.0) return { hidden: true };
  if (tsuc != null && !isDhwCur && tsuc >= 18.0) return { hidden: true };
  if (phg != null && phg <= 12.0 && lwt != null && lwt >= 18.0) return { hidden: true };

  const curTs = chronoFiltered[idx].ts;
  for (let p = idx - 1; p >= 0; p--) {
    if (Array.isArray(blackoutFlags) && blackoutFlags[p]) continue;
    const ageMs = curTs - chronoFiltered[p].ts;
    if (ageMs <= 0) continue;
    if (ageMs > 10.5 * 60 * 1000) break;
    const ps = chronoFiltered[p].sample;
    if (!ps || ps.viessmann_ok === false) continue;
    if (String(ps.compressor_phase || "").toLowerCase() === "heating") {
      const isDhwPrev = isDhwChargingSampleChart(ps);
      const pLwt = ps.pdc_supply_temp_c != null ? Number(ps.pdc_supply_temp_c) : null;
      const pEwt = ps.pdc_return_temp_c != null ? Number(ps.pdc_return_temp_c) : null;
      const pBuf = ps.buffer_temp_c != null ? Number(ps.buffer_temp_c) : null;
      const pTsuc = ps.suction_gas_temp_c != null ? Number(ps.suction_gas_temp_c) : null;
      if (isDhwCur && isDhwPrev && lwt != null && buf != null && (lwt - buf) >= 6.0) {
        if (pLwt != null && pEwt != null && ewt != null && pTsuc != null && tsuc != null) {
          const dlwt = pLwt - lwt;
          const dewt = pEwt - ewt;
          const dtsuc = tsuc - pTsuc;
          if (dlwt >= 4.0 && dlwt <= 14.0 && dewt >= 3.0 && dtsuc >= 5.0) return { hidden: true };
        }
        break;
      }
      if (isDhwCur || isDhwPrev) break;
      if (lwt != null && pLwt != null && (pLwt - lwt) >= 3.0) return { hidden: true };
      if (buf != null && pBuf != null && tsuc != null && pTsuc != null) {
        const dbuf = pBuf - buf;
        const dtsuc = tsuc - pTsuc;
        const dlwt = (pLwt != null && lwt != null) ? (pLwt - lwt) : 0;
        if (dbuf >= 1.2 && dtsuc >= 4.0) return { hidden: true };
        if (dbuf >= 1.5 && dtsuc >= 2.5 && (dlwt >= 0.8 || mod >= 70)) return { hidden: true };
      }
      break;
    }
  }
  return null;
}

function detectOilRecoveryEvents(chronoFiltered, blackoutFlags) {
  if (!chronoFiltered || !chronoFiltered.length) return [];
  const bo = Array.isArray(blackoutFlags) ? blackoutFlags : getBlackoutFlags(chronoFiltered);
  const raw = chronoFiltered.map(it => it.sample);
  const defFlags = chronoFiltered.map((_, i) => Boolean(classifyDefrostSample(chronoFiltered, i, bo)));
  if (typeof window.detectOilRecoveryEventsJs === "function") {
    return window.detectOilRecoveryEventsJs(raw, bo, defFlags).map(ev => ({
      ts: chronoFiltered[ev.idx].ts,
      kind: ev.kind,
      sample: chronoFiltered[ev.idx].sample,
    }));
  }
  return [];
}

const OPERATING_PHASE_META = {
  heating: { key: "heating", icon: "🏠", short: "Casa", full: "🏠 Riscaldamento Casa", color: "#f59e0b", pillBg: "rgba(180, 83, 9, 0.25)", pillBorder: "rgba(245, 158, 11, 0.72)" },
  dhw: { key: "dhw", icon: "🚿", short: "Acqua", full: "🚿 Riscaldamento Acqua", color: "#06b6d4", pillBg: "rgba(8, 145, 178, 0.25)", pillBorder: "rgba(6, 182, 212, 0.72)" },
  legionella: { key: "legionella", icon: "🦠", short: "Antilegionella", full: "🦠 Antilegionella (60°C)", color: "#d946ef", pillBg: "rgba(162, 28, 175, 0.28)", pillBorder: "rgba(217, 70, 239, 0.80)" },
  standby: { key: "standby", icon: "⏸", short: "Riposo", full: "⏸ Riposo / Standby", color: "#64748b", pillBg: "rgba(51, 65, 85, 0.22)", pillBorder: "rgba(148, 163, 184, 0.45)" },
};

function classifySampleOperatingPhase(s) {
  if (!s || s.viessmann_ok === false || String(s.compressor_phase || "").toLowerCase() === "unreachable") {
    return null;
  }
  const compRun = s.compressor_active === 1 || (Number(s.compressor_modulation_percent) || 0) > 0;
  const isDhw = isDhwChargingSampleChart(s);
  const dhwT = s.dhw_storage_temp_c != null ? Number(s.dhw_storage_temp_c) : 0;
  const dhwSp = s.dhw_setpoint_c != null ? Number(s.dhw_setpoint_c) : 0;
  if (s.dhw_onetime_charge_active === true || (isDhw && (dhwT >= 54.0 || dhwSp >= 58.0))) {
    return "legionella";
  }
  if (isDhw) return "dhw";
  if (compRun || s.grundfos_pump_active === 1) return "heating";
  return "standby";
}

function buildOperatingPhaseRuns(chronoFiltered, blackoutFlags) {
  const runs = [];
  if (!chronoFiltered || !chronoFiltered.length) return runs;
  const bo = Array.isArray(blackoutFlags) ? blackoutFlags : getBlackoutFlags(chronoFiltered);
  const maxGapMs = 25 * 60 * 1000;
  let cur = null;
  for (let i = 0; i < chronoFiltered.length; i++) {
    if (bo[i]) {
      if (cur) { runs.push(cur); cur = null; }
      continue;
    }
    const ph = classifySampleOperatingPhase(chronoFiltered[i].sample);
    const ts = chronoFiltered[i].ts;
    if (!ph) {
      if (cur) { runs.push(cur); cur = null; }
      continue;
    }
    if (cur && cur.phase === ph && (ts - cur.endTs) <= maxGapMs) {
      cur.endTs = ts;
      cur.endIdx = i;
    } else {
      if (cur) runs.push(cur);
      cur = { phase: ph, startTs: ts, endTs: ts, startIdx: i, endIdx: i, segStart: ts, segEnd: ts };
    }
  }
  if (cur) runs.push(cur);

  for (let i = 0; i < runs.length; i++) {
    const r = runs[i];
    if (i > 0 && r.startIdx === runs[i - 1].endIdx + 1 && (r.startTs - runs[i - 1].endTs) <= maxGapMs) {
      const mid = (runs[i - 1].endTs + r.startTs) / 2;
      runs[i - 1].segEnd = mid;
      r.segStart = mid;
    } else if (r.startTs === r.endTs) {
      r.segStart = r.startTs - 150000;
      r.segEnd = r.endTs + 150000;
    }
    r.meta = OPERATING_PHASE_META[r.phase] || OPERATING_PHASE_META.standby;
  }
  return runs;
}

function buildHeatingRodRuns(chronoFiltered, blackoutFlags) {
  const runs = [];
  if (!chronoFiltered || chronoFiltered.length < 2) return runs;
  const bo = Array.isArray(blackoutFlags) ? blackoutFlags : getBlackoutFlags(chronoFiltered);
  const maxGapMs = 7 * 60 * 1000;
  let cur = null;
  for (let i = 1; i < chronoFiltered.length; i++) {
    if (bo[i] || bo[i - 1]) {
      if (cur) { runs.push(cur); cur = null; }
      continue;
    }
    const ivRaw = computeHeatingRodInterval(chronoFiltered[i].sample, chronoFiltered[i - 1].sample);
    const iv = computeSmoothedHeatingRodInterval(chronoFiltered, i);
    if (!iv.on) {
      if (cur && (chronoFiltered[i].ts - cur.segEnd) > maxGapMs) {
        runs.push(cur);
        cur = null;
      }
      continue;
    }
    const segS = (chronoFiltered[i - 1].ts + chronoFiltered[i].ts) / 2;
    const segE = chronoFiltered[i].ts;
    if (cur && (segS - cur.segEnd) <= maxGapMs) {
      cur.segEnd = segE;
      cur.totalSec += ivRaw.deltaS;
      cur.dutyMax = Math.max(cur.dutyMax, iv.dutyPct);
    } else {
      if (cur) runs.push(cur);
      cur = { segStart: segS, segEnd: segE, totalSec: ivRaw.deltaS, dutyMax: iv.dutyPct, armed: iv.isArmed };
    }
  }
  if (cur) runs.push(cur);
  return runs;
}

function drawOilDropMarker(ctx, px, py) {
  ctx.save();
  ctx.beginPath();
  ctx.moveTo(px, py - 7);
  ctx.bezierCurveTo(px + 5.5, py - 1, px + 5.5, py + 5.5, px, py + 6.5);
  ctx.bezierCurveTo(px - 5.5, py + 5.5, px - 5.5, py - 1, px, py - 7);
  ctx.closePath();
  ctx.fillStyle = "#f59e0b";
  ctx.fill();
  ctx.lineWidth = 1.2;
  ctx.strokeStyle = "#fef3c7";
  ctx.stroke();
  ctx.restore();
}

function detectDefrostEvents(chronoFiltered, blackoutFlags) {
  const episodes = [];
  if (!chronoFiltered || !chronoFiltered.length) return episodes;
  const bo = Array.isArray(blackoutFlags) ? blackoutFlags : getBlackoutFlags(chronoFiltered);
  let cur = null;
  for (let i = 0; i < chronoFiltered.length; i++) {
    if (bo[i]) {
      if (cur) {
        episodes.push(cur);
        cur = null;
      }
      continue;
    }
    const cls = classifyDefrostSample(chronoFiltered, i, bo);
    const ts = chronoFiltered[i].ts;
    if (cls) {
      if (cur && (ts - cur.endTs) <= 10 * 60 * 1000) {
        cur.endTs = ts;
        cur.samples++;
        if (!cls.hidden) cur.hidden = false;
      } else {
        if (cur) episodes.push(cur);
        cur = {
          ts,
          endTs: ts,
          samples: 1,
          hidden: Boolean(cls.hidden),
          phase: chronoFiltered[i].sample.compressor_phase,
        };
      }
    } else if (cur) {
      episodes.push(cur);
      cur = null;
    }
  }
  if (cur) episodes.push(cur);
  for (const ep of episodes) {
    ep.durationMin = Math.max(2, Math.round((ep.endTs - ep.ts) / 60000) + 1);
  }
  return episodes;
}

window.detectSetpointCutoffEvents = detectSetpointCutoffEvents;
window.classifyActivityStates = classifyActivityStates;
window.bridgeShortOfflineStates = bridgeShortOfflineStates;

function drawRoundedRect(ctx, x, y, w, h, r) {
  const radius = Math.min(r, w / 2, h / 2);
  ctx.beginPath();
  ctx.moveTo(x + radius, y);
  ctx.lineTo(x + w - radius, y);
  ctx.quadraticCurveTo(x + w, y, x + w, y + radius);
  ctx.lineTo(x + w, y + h - radius);
  ctx.quadraticCurveTo(x + w, y + h, x + w - radius, y + h);
  ctx.lineTo(x + radius, y + h);
  ctx.quadraticCurveTo(x, y + h, x, y + h - radius);
  ctx.lineTo(x, y + radius);
  ctx.quadraticCurveTo(x, y, x + radius, y);
  ctx.closePath();
}

const activityBandsPlugin = {
  id: "activityBands",
  beforeDatasetsDraw(chart) {
    const runs = chart._activityRuns || [];
    const offlineRuns = chart._offlineRuns || [];
    const area = chart.chartArea;
    const xScale = chart.scales && chart.scales.x;
    if ((!runs.length && !offlineRuns.length) || !area || !xScale) return;

    const ctx = chart.ctx;
    const viewMin = xScale.min;
    const viewMax = xScale.max;

    ctx.save();
    ctx.beginPath();
    ctx.rect(area.left, area.top, area.right - area.left, area.bottom - area.top);
    ctx.clip();

    ctx.font = "700 10px -apple-system, BlinkMacSystemFont, sans-serif";
    ctx.textBaseline = "middle";
    ctx.textAlign = "center";

    for (let i = 0; i < runs.length; i++) {
      const r = runs[i];
      if (!visibleActivityBands[r.state]) continue;
      const style = ACTIVITY_STYLES[r.state];
      if (!style) continue;

      const t1 = r.segStart;
      const t2 = r.segEnd;
      if (t2 < viewMin || t1 > viewMax) continue;

      let x1 = xScale.getPixelForValue(t1);
      let x2 = xScale.getPixelForValue(t2);
      if (x2 - x1 < 4) {
        const mid = (x1 + x2) / 2;
        x1 = mid - 2;
        x2 = mid + 2;
      }
      const w = x2 - x1;

      ctx.fillStyle = style.fill;
      ctx.fillRect(x1, area.top, w, area.bottom - area.top);

      // Top 6px ribbon
      ctx.fillStyle = style.ribbon;
      ctx.fillRect(x1, area.top, w, 6);

      // Zoom-aware duration + thermal yield + COP pill clipped to the visible X window
      const visLeft = Math.max(area.left + 2, x1);
      const visRight = Math.min(area.right - 2, x2);
      const visW = visRight - visLeft;
      const isClipped = (t1 < viewMin || t2 > viewMax);
      let dispDurMin = r.durationMin;
      let dispThKwh = r.thermalKwh;
      let dispAvgThKw = r.avgThermalKw;
      let dispCop = (r.elecKwh > 0.05 && r.thermalKwh > 0) ? (r.thermalKwh / r.elecKwh) : null;
      if (isClipped && chart._activityChrono && chart._activityChrono.length) {
        const spanStats = computeSpanEnergyStats(
          chart._activityChrono,
          chart._blackoutFlags,
          Math.max(t1, viewMin),
          Math.min(t2, viewMax),
          chart._bridgedStates || null
        );
        dispDurMin = Math.max(1, Math.round((Math.min(t2, viewMax) - Math.max(t1, viewMin)) / 60000));
        dispThKwh = spanStats.thermalKwh;
        dispAvgThKw = spanStats.avgThermalKw;
        dispCop = spanStats.netCop;
      }
      const basePill = `${style.pillLabel} ${formatDurationCompact(dispDurMin)}`;
      let pillText = basePill;
      if ((r.state === 1 || r.state === 3) && dispThKwh > 0) {
        const copPart = dispCop != null ? ` · COP ${dispCop.toFixed(2)}` : "";
        const fullPill = `${basePill} · ~${dispThKwh.toFixed(1)} kWhₜ (${dispAvgThKw.toFixed(1)} kWₜ)${copPart}`;
        const medPill = `${basePill} · ~${dispThKwh.toFixed(1)} kWhₜ${copPart}`;
        if (visW >= ctx.measureText(fullPill).width + 20) {
          pillText = fullPill;
        } else if (visW >= ctx.measureText(medPill).width + 20) {
          pillText = medPill;
        }
      }
      const tw = ctx.measureText(pillText).width;
      const pillW = tw + 12;

      if (visW >= Math.max(46, pillW + 8)) {
        const cx = (visLeft + visRight) / 2;
        const px = cx - pillW / 2;
        const py = area.top + 8;
        const ph = 16;

        drawRoundedRect(ctx, px, py, pillW, ph, 5);
        ctx.fillStyle = "rgba(12, 19, 34, 0.88)";
        ctx.fill();
        ctx.lineWidth = 1;
        ctx.strokeStyle = style.pillBorder;
        ctx.stroke();

        ctx.fillStyle = "#f8fafc";
        ctx.fillText(pillText, cx, py + ph / 2 + 0.5);
      }
    }

    // Minimal Operating Phase strip (zoom-adaptive labels; full label on zoom or hover)
    const phaseRuns = chart._phaseRuns || [];
    for (let i = 0; i < phaseRuns.length; i++) {
      const pr = phaseRuns[i];
      if (pr.segEnd < viewMin || pr.segStart > viewMax) continue;
      let x1 = xScale.getPixelForValue(pr.segStart);
      let x2 = xScale.getPixelForValue(pr.segEnd);
      if (x2 - x1 < 3) {
        const mid = (x1 + x2) / 2;
        x1 = mid - 1.5;
        x2 = mid + 1.5;
      }
      const visLeft = Math.max(area.left + 2, x1);
      const visRight = Math.min(area.right - 2, x2);
      const visW = visRight - visLeft;
      ctx.fillStyle = pr.meta.color;
      ctx.fillRect(x1, area.top + 25, x2 - x1, 3);
      if (pr.phase !== "standby" && visW >= 24) {
        const fullLbl = `${pr.meta.icon} ${pr.meta.short}`;
        const pillText = visW >= 82 ? fullLbl : pr.meta.icon;
        ctx.font = "700 9.5px -apple-system, BlinkMacSystemFont, sans-serif";
        const pw = ctx.measureText(pillText).width + 10;
        if (visW >= pw + 4) {
          const cx = (visLeft + visRight) / 2;
          const py = area.top + 30;
          const ph = 14;
          drawRoundedRect(ctx, cx - pw / 2, py, pw, ph, 4);
          ctx.fillStyle = pr.meta.pillBg;
          ctx.fill();
          ctx.lineWidth = 1;
          ctx.strokeStyle = pr.meta.pillBorder;
          ctx.stroke();
          ctx.fillStyle = "#f8fafc";
          ctx.fillText(pillText, cx, py + ph / 2 + 0.5);
        }
      }
    }

    // Heating Rod ON/OFF bottom band (S1/S2 active)
    const rodRuns = chart._rodRuns || [];
    for (let i = 0; i < rodRuns.length; i++) {
      const rr = rodRuns[i];
      if (rr.segEnd < viewMin || rr.segStart > viewMax) continue;
      let x1 = xScale.getPixelForValue(rr.segStart);
      let x2 = xScale.getPixelForValue(rr.segEnd);
      if (x2 - x1 < 4) {
        const mid = (x1 + x2) / 2;
        x1 = mid - 2;
        x2 = mid + 2;
      }
      const w = x2 - x1;
      ctx.fillStyle = "rgba(244, 63, 94, 0.14)";
      ctx.fillRect(x1, area.top, w, area.bottom - area.top);
      ctx.fillStyle = "#f43f5e";
      ctx.fillRect(x1, area.bottom - 5, w, 5);
      const visLeft = Math.max(area.left + 2, x1);
      const visRight = Math.min(area.right - 2, x2);
      const visW = visRight - visLeft;
      if (visW >= 54) {
        const lbl = `⚡ Res. ON`;
        const pw = ctx.measureText(lbl).width + 8;
        if (visW >= pw + 4) {
          const cx = (visLeft + visRight) / 2;
          drawRoundedRect(ctx, cx - pw / 2, area.bottom - 20, pw, 13, 4);
          ctx.fillStyle = "rgba(15, 23, 42, 0.90)";
          ctx.fill();
          ctx.strokeStyle = "#f43f5e";
          ctx.lineWidth = 1;
          ctx.stroke();
          ctx.fillStyle = "#fda4af";
          ctx.fillText(lbl, cx, area.bottom - 13);
        }
      }
    }

    // Blackout / Offline cloud intervals
    for (let i = 0; i < offlineRuns.length; i++) {
      const r = offlineRuns[i];
      if (r.segEnd < viewMin || r.segStart > viewMax) continue;
      let x1 = xScale.getPixelForValue(r.segStart);
      let x2 = xScale.getPixelForValue(r.segEnd);
      if (x2 - x1 < 4) {
        const mid = (x1 + x2) / 2;
        x1 = mid - 2;
        x2 = mid + 2;
      }
      const w = x2 - x1;
      ctx.fillStyle = "rgba(100, 116, 139, 0.14)";
      ctx.fillRect(x1, area.top, w, area.bottom - area.top);

      ctx.fillStyle = "rgba(148, 163, 184, 0.65)";
      ctx.fillRect(x1, area.top, w, 6);

      const visLeft = Math.max(area.left + 2, x1);
      const visRight = Math.min(area.right - 2, x2);
      const visW = visRight - visLeft;
      const pillText = `📡 Offline ${formatDurationCompact(r.durationMin)}`;
      const pillW = ctx.measureText(pillText).width + 12;
      if (visW >= Math.max(48, pillW + 8)) {
        const cx = (visLeft + visRight) / 2;
        const px = cx - pillW / 2;
        const py = area.top + 8;
        const ph = 16;
        drawRoundedRect(ctx, px, py, pillW, ph, 5);
        ctx.fillStyle = "rgba(15, 23, 42, 0.92)";
        ctx.fill();
        ctx.lineWidth = 1;
        ctx.strokeStyle = "rgba(148, 163, 184, 0.6)";
        ctx.stroke();
        ctx.fillStyle = "#cbd5e1";
        ctx.fillText(pillText, cx, py + ph / 2 + 0.5);
      }
    }

    ctx.restore();
  },
};

const telemetryAnnotationsPlugin = {
  id: "telemetryAnnotations",
  afterDatasetsDraw(chart) {
    const area = chart.chartArea;
    const xScale = chart.scales && chart.scales.x;
    const yTempScale = chart.scales && chart.scales.yTemp;
    if (!area || !xScale || !yTempScale) return;

    const ctx = chart.ctx;
    const viewMin = xScale.min;
    const viewMax = xScale.max;

    ctx.save();
    ctx.beginPath();
    ctx.rect(area.left, area.top, area.right - area.left, area.bottom - area.top);
    ctx.clip();

    // 1. Active vertical crosshair while scrubbing / reading
    if (typeof chart._activeHoverX === "number" && chart._activeHoverX >= area.left && chart._activeHoverX <= area.right) {
      ctx.save();
      ctx.setLineDash([4, 4]);
      ctx.lineWidth = 1;
      ctx.strokeStyle = "rgba(56, 189, 248, 0.55)";
      ctx.beginPath();
      ctx.moveTo(chart._activeHoverX, area.top);
      ctx.lineTo(chart._activeHoverX, area.bottom);
      ctx.stroke();
      ctx.restore();
    }

    // 2. Defrost event markers (explicit + hidden Silent Mode between-poll defrosts)
    const defrosts = chart._defrostEvents || [];
    let lastDefrostX = -999;
    ctx.font = "700 10px -apple-system, BlinkMacSystemFont, sans-serif";
    ctx.textBaseline = "middle";
    ctx.textAlign = "center";
    for (let i = 0; i < defrosts.length; i++) {
      const df = defrosts[i];
      if (df.ts < viewMin || df.ts > viewMax) continue;
      const px = xScale.getPixelForValue(df.ts);
      if (px - lastDefrostX < 22) continue;
      lastDefrostX = px;
      ctx.fillStyle = df.hidden ? "rgba(125, 211, 252, 0.85)" : "rgba(56, 189, 248, 0.98)";
      ctx.fillText("❄️", px, area.top + 52);
    }

    // 2b. Oil-recovery high-frequency pulse markers (amber oil droplet)
    const oilEvents = chart._oilEvents || [];
    let lastOilX = -999;
    for (let i = 0; i < oilEvents.length; i++) {
      const ev = oilEvents[i];
      if (ev.ts < viewMin || ev.ts > viewMax) continue;
      const px = xScale.getPixelForValue(ev.ts);
      if (px - lastOilX < 22) continue;
      lastOilX = px;
      drawOilDropMarker(ctx, px, area.top + 52);
    }

    // 3. Setpoint-saturation stop markers
    const cutoffs = showSetpointMarkers ? (chart._setpointCutoffs || []) : [];
    let lastLabelRightPx = -999;

    for (let i = 0; i < cutoffs.length; i++) {
      const ev = cutoffs[i];
      if (ev.ts < viewMin || ev.ts > viewMax) continue;

      const px = xScale.getPixelForValue(ev.ts);
      const rawPy = yTempScale.getPixelForValue(ev.yVal);
      const py = clamp(rawPy, area.top + 12, area.bottom - 12);

      // Vertical dashed drop line
      ctx.save();
      ctx.setLineDash([3, 3]);
      ctx.lineWidth = 1.4;
      ctx.strokeStyle = "rgba(255, 69, 58, 0.72)";
      ctx.beginPath();
      ctx.moveTo(px, Math.max(area.top + 26, py - 20));
      ctx.lineTo(px, py);
      ctx.stroke();
      ctx.restore();

      // High-contrast downward pointer diamond centered at cutoff point
      ctx.save();
      ctx.beginPath();
      ctx.moveTo(px, py + 6);
      ctx.lineTo(px - 6, py);
      ctx.lineTo(px, py - 6);
      ctx.lineTo(px + 6, py);
      ctx.closePath();
      ctx.fillStyle = "#ff453a";
      ctx.fill();
      ctx.lineWidth = 2;
      ctx.strokeStyle = "#fef08a";
      ctx.stroke();
      ctx.restore();

      // Zoom-aware badge above marker (suppressed when adjacent labels would collide)
      const labelTxt = `⊘ SP ${ev.peakSup.toFixed(1)}°`;
      const tw = ctx.measureText(labelTxt).width;
      const badgeW = tw + 10;
      const badgeH = 16;
      const badgeX = clamp(px - badgeW / 2, area.left + 2, area.right - badgeW - 2);
      const badgeY = Math.max(area.top + 27, py - 24);

      if (badgeX >= lastLabelRightPx + 6) {
        drawRoundedRect(ctx, badgeX, badgeY, badgeW, badgeH, 5);
        ctx.fillStyle = "rgba(15, 23, 42, 0.92)";
        ctx.fill();
        ctx.lineWidth = 1.2;
        ctx.strokeStyle = "#ff453a";
        ctx.stroke();

        ctx.fillStyle = "#fecaca";
        ctx.fillText(labelTxt, badgeX + badgeW / 2, badgeY + badgeH / 2 + 0.5);
        lastLabelRightPx = badgeX + badgeW;
      }
    }

    ctx.restore();
  },
};

function initCharts(samples) {
  currentSamples = samples || [];
  renderChannelPills();
  initChartControls();
  buildChart();
}

function initChartControls() {
  const optsBtn = document.getElementById("btnToggleChartOptions");
  const optsDrawer = document.getElementById("chartOptionsDrawer");
  if (optsBtn && optsBtn.dataset.bound !== "1") {
    optsBtn.dataset.bound = "1";
    optsBtn.addEventListener("click", () => {
      if (!optsDrawer) return;
      const isOpen = optsDrawer.classList.toggle("open");
      optsBtn.classList.toggle("active", isOpen);
      if (!isOpen) {
        const searchDrawer = document.getElementById("channelSearchDrawer");
        if (searchDrawer) searchDrawer.classList.remove("open");
      }
    });
  }

  const marginStrip = document.getElementById("chartOffMarginStrip");
  if (marginStrip && marginStrip.dataset.bound !== "1") {
    marginStrip.dataset.bound = "1";
    marginStrip.addEventListener("click", () => {
      marginStrip.classList.toggle("is-expanded");
    });
  }

  const jumpBtn = document.getElementById("btnJumpLastCycle");
  if (jumpBtn && jumpBtn.dataset.bound !== "1") {
    jumpBtn.dataset.bound = "1";
    jumpBtn.addEventListener("click", () => jumpToCycle("last"));
  }

  const prevCycBtn = document.getElementById("btnPrevCycle");
  if (prevCycBtn && prevCycBtn.dataset.bound !== "1") {
    prevCycBtn.dataset.bound = "1";
    prevCycBtn.addEventListener("click", () => jumpToCycle(-1));
  }

  const nextCycBtn = document.getElementById("btnNextCycle");
  if (nextCycBtn && nextCycBtn.dataset.bound !== "1") {
    nextCycBtn.dataset.bound = "1";
    nextCycBtn.addEventListener("click", () => jumpToCycle(1));
  }

  const closeHudBtn = document.getElementById("btnCloseScrubHud");
  if (closeHudBtn && closeHudBtn.dataset.bound !== "1") {
    closeHudBtn.dataset.bound = "1";
    closeHudBtn.addEventListener("click", () => clearScrubSelection());
  }

  const resetBtn = document.getElementById("btnResetChartZoom");
  if (resetBtn && resetBtn.dataset.bound !== "1") {
    resetBtn.dataset.bound = "1";
    resetBtn.addEventListener("click", resetChartXZoom);
  }

  const pillTemp = document.getElementById("btnScaleYTemp");
  if (pillTemp && pillTemp.dataset.bound !== "1") {
    pillTemp.dataset.bound = "1";
    pillTemp.addEventListener("click", () => openYAxisModal("yTemp"));
  }

  const pillOther = document.getElementById("btnScaleYOther");
  if (pillOther && pillOther.dataset.bound !== "1") {
    pillOther.dataset.bound = "1";
    pillOther.addEventListener("click", () => openYAxisModal("yOther"));
  }

  document.querySelectorAll(".activity-legend-btn[data-band]").forEach(btn => {
    if (btn.dataset.bound === "1") return;
    btn.dataset.bound = "1";
    btn.addEventListener("click", () => {
      const band = parseInt(btn.dataset.band, 10);
      if (![1, 2, 3].includes(band)) return;
      visibleActivityBands[band] = !visibleActivityBands[band];
      btn.classList.toggle("active", visibleActivityBands[band]);
      if (telemetryChart) telemetryChart.update("none");
    });
  });

  const spBtn = document.getElementById("btnToggleSetpointMarkers");
  if (spBtn && spBtn.dataset.bound !== "1") {
    spBtn.dataset.bound = "1";
    spBtn.addEventListener("click", () => {
      showSetpointMarkers = !showSetpointMarkers;
      spBtn.classList.toggle("active", showSetpointMarkers);
      if (telemetryChart) telemetryChart.update("none");
    });
  }

  const presetWrap = document.getElementById("chartPresetButtons");
  if (presetWrap && presetWrap.dataset.bound !== "1") {
    presetWrap.dataset.bound = "1";
    presetWrap.querySelectorAll(".btn-preset-chip[data-preset]").forEach(btn => {
      btn.addEventListener("click", () => {
        applyChartPreset(btn.dataset.preset);
      });
    });
  }

  initChannelSearchDrawer();
  bindYAxisModalEvents();
  updateModeButtonUI();
  updateAxisPillsUI();
  updatePresetButtonsUI();
}

function getAllPresetKeys() {
  return CHANNEL_DEFS.filter(ch => ch.inLegend || ch.defaultInLegend).map(ch => ch.key);
}

function applyChartPreset(presetKey) {
  const keys = presetKey === "all" ? getAllPresetKeys() : CHART_PRESETS[presetKey];
  if (!keys) return;
  soloBackupActive = null;
  activePresetKey = presetKey;
  const allowSet = new Set(keys);
  for (let i = 0; i < CHANNEL_DEFS.length; i++) {
    CHANNEL_DEFS[i].active = allowSet.has(CHANNEL_DEFS[i].key);
  }
  yAutoFrozen = { yTemp: null, yOther: null };
  updatePresetButtonsUI();
  renderChannelPills();
  renderChannelSearchResults();
  updateChartData(currentSamples);
}

function syncPresetFromActiveChannels() {
  const curKeys = CHANNEL_DEFS.filter(c => c.active).map(c => c.key).sort().join(",");
  let matched = null;
  for (const [k, list] of Object.entries(CHART_PRESETS)) {
    const targetList = k === "all" ? getAllPresetKeys() : list;
    if (targetList && [...targetList].sort().join(",") === curKeys) {
      matched = k;
      break;
    }
  }
  activePresetKey = matched;
  updatePresetButtonsUI();
}

function updatePresetButtonsUI() {
  const presetWrap = document.getElementById("chartPresetButtons");
  if (!presetWrap) return;
  presetWrap.querySelectorAll(".btn-preset-chip[data-preset]").forEach(btn => {
    btn.classList.toggle("active", btn.dataset.preset === activePresetKey);
  });
}

function updateModeButtonUI() {
  const isPan = chartInteractionMode === "pan";
  const canvas = document.getElementById("telemetryChartCanvas");
  if (canvas) {
    canvas.style.cursor = isPan ? "grab" : "crosshair";
  }
}

function updateResetButtonUI() {
  const resetBtn = document.getElementById("btnResetChartZoom");
  if (!resetBtn) return;
  resetBtn.style.display = xZoomRange ? "inline-flex" : "none";
}

function updateAxisPillsUI() {
  for (const axisId of ["yTemp", "yOther"]) {
    const btn = document.getElementById(axisId === "yTemp" ? "btnScaleYTemp" : "btnScaleYOther");
    if (!btn) continue;
    const cfg = yAxisCustom[axisId];
    const short = Y_AXIS_CONFIG[axisId].shortLabel;
    if (cfg.locked) {
      btn.textContent = `${short}: ${formatCompactNum(cfg.min)}..${formatCompactNum(cfg.max)} 🔒`;
      btn.classList.add("locked");
    } else {
      btn.textContent = `${short}: Auto`;
      btn.classList.remove("locked");
    }
  }
}

function formatCompactNum(n) {
  return Number.isInteger(n) ? String(n) : n.toFixed(1);
}

function jumpToCycle(directionOrLast = "last") {
  const chronoAll = parseSamplesChrono(currentSamples);
  if (!chronoAll.length) return;
  const allStates = bridgeShortOfflineStates(classifyActivityStates(chronoAll));
  const compRuns = buildCompressorOnRuns(allStates, chronoAll);
  if (!compRuns.length) {
    if (typeof showToast === "function") showToast("ℹ️ Nessun ciclo compressore trovato nei dati disponibili.");
    return;
  }

  if (directionOrLast === "last" || activeCycleNavIndex < 0 || activeCycleNavIndex >= compRuns.length) {
    activeCycleNavIndex = compRuns.length - 1;
  } else if (typeof directionOrLast === "number") {
    activeCycleNavIndex = clamp(activeCycleNavIndex + directionOrLast, 0, compRuns.length - 1);
  }

  const targetRun = compRuns[activeCycleNavIndex];
  const reqMin = targetRun.startTs - 20 * 60 * 1000;
  const reqMax = targetRun.endTs + 45 * 60 * 1000;

  let fullBounds = getFullXBounds(chronoAll, activeTimeframeHours);
  if (fullBounds.min !== undefined && reqMin < fullBounds.min) {
    setChartTimeframe(0);
    fullBounds = getFullXBounds(chronoAll, 0);
  }
  if (!telemetryChart) buildChart();
  freezeAutoYIfNeeded();
  const minClamp = clamp(reqMin, fullBounds.min, fullBounds.max - MIN_X_SPAN_MS);
  const maxClamp = clamp(reqMax, minClamp + MIN_X_SPAN_MS, fullBounds.max);
  xZoomRange = { min: minClamp, max: maxClamp };
  telemetryChart.options.scales.x.min = xZoomRange.min;
  telemetryChart.options.scales.x.max = xZoomRange.max;
  applyYScaleOptions(telemetryChart);
  updateResetButtonUI();
  telemetryChart.update("none");
  updateVisibleWindowStats();
  if (typeof showToast === "function") {
    const d = new Date(targetRun.startTs);
    const dayStr = `${String(d.getDate()).padStart(2, "0")}/${String(d.getMonth() + 1).padStart(2, "0")}`;
    showToast(`⏭️ Ciclo ${activeCycleNavIndex + 1}/${compRuns.length} (${dayStr} · ${formatDurationCompact(targetRun.durationMin)})`);
  }
}

function jumpToLastCycle() {
  jumpToCycle("last");
}

function updateChartOffMarginStrip(entry) {
  const strip = document.getElementById("chartOffMarginStrip");
  if (!strip) return;
  const titleEl = document.getElementById("chartOffMarginTitle");
  const valueEl = document.getElementById("chartOffMarginValue");
  const detailEl = document.getElementById("chartOffMarginDetail");
  const fillEl = document.getElementById("chartOffMarginFill");

  const wasExpanded = strip.classList.contains("is-expanded");
  const setStripState = (stateCls) => {
    strip.className = `chart-off-margin-strip ${stateCls}${wasExpanded ? " is-expanded" : ""}`;
  };

  const chrono = (telemetryChart && telemetryChart._activityChrono && telemetryChart._activityChrono.length)
    ? telemetryChart._activityChrono
    : parseSamplesChrono(currentSamples);
  if (!chrono.length || typeof computeWo1cCutoffMargin !== "function") {
    setStripState("state-neutral");
    if (titleEl) titleEl.textContent = "🛡️ Margine OFF";
    if (valueEl) valueEl.textContent = "--";
    if (detailEl) detailEl.textContent = "In attesa telemetria";
    if (fillEl) fillEl.style.width = "0%";
    return;
  }

  let targetEntry = entry;
  let isInspecting = Boolean(targetEntry && targetEntry.sample);
  if (!targetEntry) {
    targetEntry = chrono[chrono.length - 1];
  }
  const idx = chrono.indexOf(targetEntry);
  const startSlice = idx >= 0 ? Math.max(0, idx - 25) : Math.max(0, chrono.length - 26);
  const endSlice = idx >= 0 ? idx + 1 : chrono.length;
  const sliceSamples = chrono.slice(startSlice, endSlice).map(it => it.sample);
  const boFlags = (telemetryChart && telemetryChart._blackoutFlags) ? telemetryChart._blackoutFlags : [];
  const isOffline = (idx >= 0 && boFlags[idx]) ||
    targetEntry.sample.viessmann_ok === false ||
    String(targetEntry.sample.compressor_phase || "").toLowerCase() === "unreachable";

  const d = new Date(targetEntry.ts);
  const hhmm = `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
  const prefix = isInspecting ? `📍 ${hhmm}` : "🛡️ Live";

  if (isOffline) {
    setStripState("state-offline");
    if (titleEl) titleEl.textContent = `${prefix} · Offline`;
    if (valueEl) valueEl.textContent = "N/D";
    if (detailEl) detailEl.textContent = "Blackout connettività cloud — dato sospeso";
    if (fillEl) fillEl.style.width = "0%";
    return;
  }

  const info = computeWo1cCutoffMargin(targetEntry.sample, sliceSamples);
  if (!info || info.mode === "standby" || info.mode === "idle") {
    setStripState("state-neutral");
    if (titleEl) titleEl.textContent = `${prefix} · Standby`;
    if (valueEl) valueEl.textContent = "OFF";
    if (detailEl) detailEl.textContent = (info && info.detail) ? info.detail : "Compressore fermo";
    if (fillEl) fillEl.style.width = "0%";
    return;
  }
  if (info.mode === "dhw") {
    setStripState("state-neutral");
    if (titleEl) titleEl.textContent = `${prefix} · 🚿 Carica ACS`;
    if (valueEl) valueEl.textContent = "ACS";
    if (detailEl) detailEl.textContent = info.detail || info.summary || "Carica bollitore ACS in corso (controllo 7209 sospeso)";
    if (fillEl) fillEl.style.width = "0%";
    return;
  }
  if (info.mode === "pause") {
    setStripState("state-neutral");
    const pctP = Math.max(0, Math.min(100, Math.round(Number(info.pct) || 0)));
    if (titleEl) titleEl.textContent = `${prefix} · Pausa 7203`;
    if (valueEl) valueEl.textContent = info.marginBuf != null ? `-${Math.max(0, info.marginBuf).toFixed(1)}°` : "PAUSA";
    if (detailEl) detailEl.textContent = info.detail || info.summary || "Pausa termostatica";
    if (fillEl) fillEl.style.width = `${pctP}%`;
    return;
  }
  if (info.mode === "offline") {
    setStripState("state-offline");
    if (titleEl) titleEl.textContent = `${prefix} · Offline`;
    if (valueEl) valueEl.textContent = "N/D";
    if (detailEl) detailEl.textContent = info.detail || "Connessione assente";
    if (fillEl) fillEl.style.width = "0%";
    return;
  }

  const pct = Math.max(0, Math.min(100, Math.round(Number(info.pct) || 0)));
  const marginStr = info.marginOffC != null
    ? `${info.marginOffC >= 0 ? "+" : ""}${info.marginOffC.toFixed(1)}°C`
    : "--";
  const levelClass = info.level === "red"
    ? "state-red"
    : (info.level === "amber" ? "state-amber" : "state-green");

  setStripState(levelClass);
  if (titleEl) titleEl.textContent = `${prefix} · Lontano da OFF:`;
  if (valueEl) valueEl.textContent = marginStr;
  if (detailEl) {
    detailEl.textContent = `${info.headline || (info.ceilLwt != null ? `Soglia ${info.ceilLwt.toFixed(1)}°` : "")} · Sat ${pct}% · ${info.detail || ""}`.trim();
  }
  if (fillEl) fillEl.style.width = `${pct}%`;
}

function renderScrubHud(entry) {
  const hud = document.getElementById("chartScrubHud");
  if (!hud || !entry || !entry.sample || !telemetryChart) return;
  const s = entry.sample;
  const targetTs = entry.ts;

  const d = new Date(targetTs);
  const tsStr = `${String(d.getDate()).padStart(2, "0")}/${String(d.getMonth() + 1).padStart(2, "0")} ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}:${String(d.getSeconds()).padStart(2, "0")}`;

  let stateTxt = "⏸ Standby";
  let blockTxt = "";
  const st = findClosestByTs(telemetryChart._activityStates, targetTs);
  if (st && st.offline) {
    stateTxt = "📡 Offline (dati congelati/assenti)";
  } else if (st) {
    const info = ACTIVITY_STYLES[st.state];
    const runsList = telemetryChart._activityRuns || [];
    const hitRun = runsList.find(r => targetTs >= r.segStart && targetTs <= r.segEnd);
    const durTxt = hitRun ? ` (${formatDurationCompact(hitRun.durationMin)})` : "";
    stateTxt = (info ? info.text.replace("Stato: ", "") : "⏸ Standby") + durTxt;
    if (hitRun && (hitRun.state === 1 || hitRun.state === 3) && hitRun.thermalKwh > 0) {
      blockTxt = `🔥 ~${hitRun.thermalKwh.toFixed(1)} kWhₜ (${hitRun.avgThermalKw.toFixed(1)} kWₜ)`;
    }
  }

  const metaParts = [];
  if (blockTxt) metaParts.push(`<span style="color:#fde047;">${blockTxt}</span>`);
  if (!(st && st.offline)) {
    const chronoIdx = telemetryChart._activityChrono ? telemetryChart._activityChrono.indexOf(entry) : -1;
    const prevS = (chronoIdx > 0 && telemetryChart._activityChrono[chronoIdx - 1]) ? telemetryChart._activityChrono[chronoIdx - 1].sample : null;
    const opPhaseKey = classifySampleOperatingPhase(s);
    const opPhaseMeta = opPhaseKey ? OPERATING_PHASE_META[opPhaseKey] : null;
    if (opPhaseMeta) {
      metaParts.push(`<span style="color:${opPhaseMeta.color};font-weight:700;">${opPhaseMeta.full}</span>`);
    }
    const pInst = estimateSamplePower(s, prevS);
    const isCompRun = s.compressor_active === 1 || (Number(s.compressor_modulation_percent) || 0) > 0;
    if (isCompRun && !pInst.isDefrost && pInst.cop != null) {
      metaParts.push(`<span style="color:#34d399;">⚡ P_in ${pInst.pElecKw.toFixed(2)}kW · 🔥 ${pInst.pThermalKw.toFixed(2)}kW · COP ${pInst.cop.toFixed(2)}</span>`);
    } else if (pInst.isDefrost) {
      metaParts.push(`<span style="color:#38bdf8;">⚡ P_in ${pInst.pElecKw.toFixed(2)}kW · Defrost -3.5kWₜ</span>`);
    }
    const rodIv = (chronoIdx >= 0 && telemetryChart._activityChrono) ? computeSmoothedHeatingRodInterval(telemetryChart._activityChrono, chronoIdx) : { on: false };
    if (rodIv.on) {
      const rodTag = rodIv.smoothed ? `${rodIv.dutyPct}% medio` : `+${rodIv.deltaS}s · ${rodIv.dutyPct}%`;
      metaParts.push(`<span style="color:#fb7185;font-weight:700;">⚡ Res. ON (${rodTag})</span>`);
    }
    if (s.pdc_supply_temp_c != null && s.pdc_return_temp_c != null) {
      const dtPrim = (Number(s.pdc_supply_temp_c) - Number(s.pdc_return_temp_c)).toFixed(1);
      const p1Txt = s.primary_pump_rotation_percent != null ? ` · Vent. ODU ${Math.round(Number(s.primary_pump_rotation_percent))}%` : "";
      metaParts.push(`<span>ΔTp ${Number(dtPrim) >= 0 ? "+" : ""}${dtPrim}K${p1Txt}</span>`);
    }
    if (s.pdc_supply_temp_c != null && s.buffer_temp_c != null) {
      const dtSb = (Number(s.pdc_supply_temp_c) - Number(s.buffer_temp_c)).toFixed(1);
      metaParts.push(`<span>ΔLWT−Buf ${Number(dtSb) >= 0 ? "+" : ""}${dtSb}K</span>`);
    }
    const phase = String(s.compressor_phase || "").toLowerCase();
    const defCls = chronoIdx >= 0 ? classifyDefrostSample(telemetryChart._activityChrono, chronoIdx, telemetryChart._blackoutFlags) : null;
    if (phase.includes("defrost")) {
      metaParts.push('<span style="color:#38bdf8;font-weight:700;">❄️ DEFROST</span>');
    } else if (defCls && defCls.hidden) {
      metaParts.push('<span style="color:#7dd3fc;font-weight:700;">❄️ DEFROST (stimato)</span>');
    }
    const nearOil = (telemetryChart._oilEvents || []).find(ev => Math.abs(ev.ts - targetTs) <= 6 * 60 * 1000);
    if (nearOil) {
      metaParts.push('<span style="color:#fbbf24;font-weight:700;">💧 Recupero Olio</span>');
    }
  }
  if (s.indoor_temp_bticino_c != null) {
    const gfTxt = s.grundfos_pump_active === 1 ? "GF ON" : "GF OFF";
    metaParts.push(`<span>🏠 ${Number(s.indoor_temp_bticino_c).toFixed(1)}°C (${gfTxt})</span>`);
  }
  const nearbyCutoff = (telemetryChart._setpointCutoffs || []).find(ev => Math.abs(ev.ts - targetTs) <= 10 * 60 * 1000);
  if (nearbyCutoff) {
    metaParts.push(`<span style="color:#fca5a5;font-weight:700;">🎯 Stop SP ${nearbyCutoff.peakSup.toFixed(1)}°</span>`);
  }

  const timeEl = document.getElementById("scrubHudTime");
  const stEl = document.getElementById("scrubHudState");
  const metaEl = document.getElementById("scrubHudMeta");
  if (timeEl) timeEl.textContent = tsStr;
  if (stEl) stEl.textContent = stateTxt;
  if (metaEl) metaEl.innerHTML = metaParts.join("");

  hud.classList.add("active");
  isScrubHudOpen = true;
  document.querySelectorAll(".legend-chip").forEach(el => el.classList.add("is-scrubbing"));
  updateLegendValues(s, telemetryChart._activityChrono);
  updateChartOffMarginStrip(entry);
}

function clearScrubSelection() {
  const hud = document.getElementById("chartScrubHud");
  if (hud) hud.classList.remove("active");
  isScrubHudOpen = false;
  document.querySelectorAll(".legend-chip").forEach(el => el.classList.remove("is-scrubbing"));
  if (telemetryChart) {
    telemetryChart._activeHoverX = null;
    telemetryChart.setActiveElements([]);
    if (telemetryChart.tooltip) telemetryChart.tooltip.setActiveElements([], { x: 0, y: 0 });
    telemetryChart.update("none");
  }
  const chronoAll = parseSamplesChrono(currentSamples);
  updateLegendValues(chronoAll.length ? chronoAll[chronoAll.length - 1].sample : null, chronoAll);
  updateChartOffMarginStrip(null);
}

function scrubChartAtClientX(clientX) {
  if (!telemetryChart || !telemetryChart.chartArea || !telemetryChart.scales || !telemetryChart.scales.x) return;
  const rect = telemetryChart.canvas.getBoundingClientRect();
  const relX = clamp(clientX - rect.left, telemetryChart.chartArea.left, telemetryChart.chartArea.right);
  const ts = telemetryChart.scales.x.getValueForPixel(relX);
  const entry = findClosestByTs(telemetryChart._activityChrono, ts);
  if (!entry) return;
  const snappedPx = telemetryChart.scales.x.getPixelForValue(entry.ts);
  telemetryChart._activeHoverX = clamp(snappedPx, telemetryChart.chartArea.left, telemetryChart.chartArea.right);
  telemetryChart.update("none");
  renderScrubHud(entry);
}

function resetChartXZoom() {
  xZoomRange = null;
  yAutoFrozen = { yTemp: null, yOther: null };
  updateResetButtonUI();
  if (!telemetryChart) return;
  const chrono = parseSamplesChrono(currentSamples);
  const bounds = getFullXBounds(chrono, activeTimeframeHours);
  if (bounds.min !== undefined && bounds.max !== undefined) {
    telemetryChart.options.scales.x.min = bounds.min;
    telemetryChart.options.scales.x.max = bounds.max;
  } else {
    delete telemetryChart.options.scales.x.min;
    delete telemetryChart.options.scales.x.max;
  }
  applyYScaleOptions(telemetryChart);
  telemetryChart.update("none");
  updateVisibleWindowStats();
}

function applyYScaleOptions(chart) {
  if (!chart || !chart.options || !chart.options.scales) return;
  const compact = isCompactChartViewport();
  const hasRightChannel = CHANNEL_DEFS.some(c => c.active && c.yAxis === "yOther");
  if (chart.options.scales.yOther) {
    chart.options.scales.yOther.display = hasRightChannel;
  }
  if (chart.options.scales.yTemp && chart.options.scales.yTemp.title) {
    chart.options.scales.yTemp.title.display = !compact;
  }
  if (chart.options.scales.yOther && chart.options.scales.yOther.title) {
    chart.options.scales.yOther.title.display = !compact && hasRightChannel;
  }
  const btnOther = document.getElementById("btnScaleYOther");
  if (btnOther) btnOther.style.display = hasRightChannel ? "inline-flex" : "none";

  for (const axisId of ["yTemp", "yOther"]) {
    const scaleOpt = chart.options.scales[axisId];
    if (!scaleOpt) continue;
    const custom = yAxisCustom[axisId];
    if (custom && custom.locked) {
      scaleOpt.min = custom.min;
      scaleOpt.max = custom.max;
      delete scaleOpt.grace;
    } else if (xZoomRange !== null && yAutoFrozen[axisId]) {
      scaleOpt.min = yAutoFrozen[axisId].min;
      scaleOpt.max = yAutoFrozen[axisId].max;
      delete scaleOpt.grace;
    } else {
      delete scaleOpt.min;
      delete scaleOpt.max;
      if (axisId === "yTemp") {
        scaleOpt.grace = "14%";
      } else {
        delete scaleOpt.grace;
      }
    }
  }
  updateAxisPillsUI();
}

function freezeAutoYIfNeeded() {
  if (!telemetryChart || !telemetryChart.scales) return;
  for (const axisId of ["yTemp", "yOther"]) {
    if (!yAxisCustom[axisId].locked && !yAutoFrozen[axisId]) {
      const sc = telemetryChart.scales[axisId];
      if (sc && typeof sc.min === "number" && typeof sc.max === "number" && sc.max > sc.min) {
        yAutoFrozen[axisId] = { min: sc.min, max: sc.max };
      }
    }
  }
}

function updateChartData(samples) {
  currentSamples = samples || [];
  if (!telemetryChart) {
    renderChannelPills();
    initChartControls();
    buildChart();
    return;
  }

  const chronoAll = parseSamplesChrono(currentSamples);
  const fullBounds = getFullXBounds(chronoAll, activeTimeframeHours);
  const panLimits = getPanLimits(chronoAll, activeTimeframeHours);

  const blackoutFlags = getBlackoutFlags(chronoAll);
  const offlineRuns = buildOfflineRuns(chronoAll, blackoutFlags);
  const states = classifyActivityStates(chronoAll, blackoutFlags);
  const runStates = bridgeShortOfflineStates(states);
  telemetryChart._activityChrono = chronoAll;
  telemetryChart._blackoutFlags = blackoutFlags;
  telemetryChart._offlineRuns = offlineRuns;
  telemetryChart._activityStates = states;
  telemetryChart._bridgedStates = runStates;
  telemetryChart._activityRuns = buildActivityRuns(runStates, chronoAll);
  telemetryChart._compRuns = buildCompressorOnRuns(runStates, chronoAll);
  telemetryChart._setpointCutoffs = detectSetpointCutoffEvents(chronoAll, runStates);
  telemetryChart._defrostEvents = detectDefrostEvents(chronoAll, blackoutFlags);
  telemetryChart._oilEvents = detectOilRecoveryEvents(chronoAll, blackoutFlags);
  telemetryChart._phaseRuns = buildOperatingPhaseRuns(chronoAll, blackoutFlags);
  telemetryChart._rodRuns = buildHeatingRodRuns(chronoAll, blackoutFlags);
  telemetryChart.data.datasets = getDatasets(chronoAll, blackoutFlags, offlineRuns);

  if (xZoomRange && panLimits.min !== undefined && panLimits.max !== undefined) {
    const panSpan = Math.max(MIN_X_SPAN_MS, panLimits.max - panLimits.min);
    const curSpan = clamp(xZoomRange.max - xZoomRange.min, Math.min(MIN_X_SPAN_MS, panSpan), panSpan);
    const minVal = clamp(xZoomRange.min, panLimits.min, panLimits.max - curSpan);
    xZoomRange = { min: minVal, max: minVal + curSpan };

    if ((!yAutoFrozen.yTemp || !yAutoFrozen.yOther) && fullBounds.min !== undefined && fullBounds.max !== undefined) {
      telemetryChart.options.scales.x.min = fullBounds.min;
      telemetryChart.options.scales.x.max = fullBounds.max;
      applyYScaleOptions(telemetryChart);
      telemetryChart.update("none");
      freezeAutoYIfNeeded();
    }

    telemetryChart.options.scales.x.min = xZoomRange.min;
    telemetryChart.options.scales.x.max = xZoomRange.max;
  } else if (fullBounds.min !== undefined && fullBounds.max !== undefined) {
    telemetryChart.options.scales.x.min = fullBounds.min;
    telemetryChart.options.scales.x.max = fullBounds.max;
  } else {
    delete telemetryChart.options.scales.x.min;
    delete telemetryChart.options.scales.x.max;
  }

  applyYScaleOptions(telemetryChart);
  updateResetButtonUI();
  telemetryChart.update("none");
  updateLegendValues(chronoAll.length ? chronoAll[chronoAll.length - 1].sample : null, chronoAll);
  updateChartOffMarginStrip(null);
  renderChannelSearchResults();
  updateVisibleWindowStats();
}

function setChartTimeframe(hours) {
  activeTimeframeHours = hours;
  xZoomRange = null;
  yAutoFrozen = { yTemp: null, yOther: null };
  updateResetButtonUI();

  const container = document.getElementById("chartTimeframeButtons");
  if (container) {
    container.querySelectorAll(".btn-filter").forEach(btn => {
      btn.classList.toggle("active", parseInt(btn.dataset.hours, 10) === hours);
    });
  }
  updateChartData(currentSamples);
}

function getFullXBounds(chronoAll, hours) {
  if (!chronoAll || chronoAll.length === 0) {
    return { min: undefined, max: undefined };
  }
  const firstTs = chronoAll[0].ts;
  const lastTs = chronoAll[chronoAll.length - 1].ts;
  if (hours <= 0) {
    const pad = firstTs === lastTs ? 15 * 60 * 1000 : 0;
    return { min: firstTs - pad, max: lastTs + pad };
  }
  const latestMs = Math.max(Date.now(), lastTs);
  const cutoff = latestMs - hours * 60 * 60 * 1000;
  return { min: cutoff, max: latestMs };
}

function getPanLimits(chronoAll, hours) {
  if (!chronoAll || chronoAll.length === 0) {
    return { min: undefined, max: undefined };
  }
  const full = getFullXBounds(chronoAll, hours);
  const firstTs = chronoAll[0].ts;
  const lastTs = chronoAll[chronoAll.length - 1].ts;
  if (full.min === undefined || full.max === undefined) {
    return { min: firstTs, max: lastTs };
  }
  return {
    min: Math.min(firstTs, full.min),
    max: Math.max(lastTs, full.max),
  };
}

function filterChronoByBounds(chronoAll, bounds) {
  if (!chronoAll || chronoAll.length === 0) return [];
  if (bounds.min === undefined) return chronoAll;
  const filtered = chronoAll.filter(item => item.ts >= bounds.min && item.ts <= bounds.max);
  return filtered.length > 0 ? filtered : chronoAll.slice(-Math.min(50, chronoAll.length));
}

const BTICINO_ONLY_KEYS = new Set([
  "indoor_temp_bticino_c",
  "indoor_setpoint_bticino_c",
  "humidity_percent",
  "grundfos_pump_active",
]);

function getDatasets(chronoFiltered, blackoutFlags, offlineRuns) {
  const bo = Array.isArray(blackoutFlags) ? blackoutFlags : getBlackoutFlags(chronoFiltered);
  const offRuns = Array.isArray(offlineRuns) ? offlineRuns : buildOfflineRuns(chronoFiltered, bo);
  const rawSamples = chronoFiltered.map(item => item.sample);

  const spanCrossesOffline = (x0, x1) => {
    if (!offRuns.length || x0 == null || x1 == null) return false;
    for (let k = 0; k < offRuns.length; k++) {
      const r = offRuns[k];
      if (x1 > r.segStart && x0 < r.segEnd) return true;
    }
    return false;
  };

  return CHANNEL_DEFS.filter(ch => ch.active).map(ch => {
    const isBticinoOnly = BTICINO_ONLY_KEYS.has(ch.key);
    const points = chronoFiltered.map(({ sample, ts }, idx) => {
      if (!isBticinoOnly && (bo[idx] || sample.viessmann_ok === false)) {
        return { x: ts, y: null };
      }
      const val = ch.computed ? ch.computed(sample, idx, rawSamples) : sample[ch.key];
      const num = (val !== null && val !== undefined && val !== "") ? Number(val) : null;
      return {
        x: ts,
        y: (num !== null && !isNaN(num)) ? num : null,
      };
    });

    const ds = {
      label: ch.label,
      data: points,
      borderColor: ch.color,
      backgroundColor: ch.backgroundColor || (ch.color + "22"),
      fill: ch.fill ? "origin" : false,
      stepped: ch.stepped ? "before" : false,
      borderWidth: ch.borderWidth || 2,
      pointRadius: points.length > 70 ? 0 : 2.5,
      pointHoverRadius: 6,
      tension: (ch.stepped || ch.spanGaps === false) ? 0 : 0.18,
      borderDash: ch.borderDash || [],
      yAxisID: ch.yAxis,
      spanGaps: ch.spanGaps !== undefined ? ch.spanGaps : true,
    };

    if (!isBticinoOnly && offRuns.length) {
      ds.segment = {
        borderColor: ctx => spanCrossesOffline(ctx.p0.parsed.x, ctx.p1.parsed.x) ? "rgba(100, 116, 139, 0.25)" : undefined,
        borderDash: ctx => spanCrossesOffline(ctx.p0.parsed.x, ctx.p1.parsed.x) ? [3, 4] : undefined,
      };
    }

    return ds;
  });
}

function findClosestByTs(list, targetTs) {
  if (!list || !list.length) return null;
  let lo = 0;
  let hi = list.length - 1;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (list[mid].ts < targetTs) lo = mid + 1;
    else hi = mid;
  }
  if (lo > 0 && Math.abs(list[lo - 1].ts - targetTs) < Math.abs(list[lo].ts - targetTs)) {
    return list[lo - 1];
  }
  return list[lo];
}

function formatSpanEdge(tsMs) {
  const d = new Date(tsMs);
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}

function updateVisibleWindowStats() {
  const box = document.getElementById("chartWindowStats");
  if (!box) return;
  const chrono = (telemetryChart && telemetryChart._activityChrono) ? telemetryChart._activityChrono : parseSamplesChrono(currentSamples);
  if (!chrono || !chrono.length) {
    box.innerHTML = '<span class="chart-stat-item">Nessun dato nella finestra.</span>';
    return;
  }

  const xScale = telemetryChart && telemetryChart.scales ? telemetryChart.scales.x : null;
  const vMin = (xZoomRange && xZoomRange.min != null) ? xZoomRange.min : ((xScale && typeof xScale.min === "number") ? xScale.min : chrono[0].ts);
  const vMax = (xZoomRange && xZoomRange.max != null) ? xZoomRange.max : ((xScale && typeof xScale.max === "number") ? xScale.max : chrono[chrono.length - 1].ts);

  const boAll = (telemetryChart && Array.isArray(telemetryChart._blackoutFlags) && telemetryChart._blackoutFlags.length === chrono.length)
    ? telemetryChart._blackoutFlags
    : getBlackoutFlags(chrono);
  const bridgedAll = (telemetryChart && Array.isArray(telemetryChart._bridgedStates) && telemetryChart._bridgedStates.length === chrono.length)
    ? telemetryChart._bridgedStates
    : bridgeShortOfflineStates(classifyActivityStates(chrono, boAll));
  const compRunsAll = (telemetryChart && Array.isArray(telemetryChart._compRuns))
    ? telemetryChart._compRuns
    : buildCompressorOnRuns(bridgedAll, chrono);
  const offlineRunsAll = (telemetryChart && Array.isArray(telemetryChart._offlineRuns))
    ? telemetryChart._offlineRuns
    : buildOfflineRuns(chrono, boAll);
  const cutoffsAll = (telemetryChart && Array.isArray(telemetryChart._setpointCutoffs))
    ? telemetryChart._setpointCutoffs
    : detectSetpointCutoffEvents(chrono, bridgedAll);
  const defrostsAll = (telemetryChart && Array.isArray(telemetryChart._defrostEvents))
    ? telemetryChart._defrostEvents
    : detectDefrostEvents(chrono, boAll);
  const oilAll = (telemetryChart && Array.isArray(telemetryChart._oilEvents))
    ? telemetryChart._oilEvents
    : detectOilRecoveryEvents(chrono, boAll);
  const rodRunsAll = (telemetryChart && Array.isArray(telemetryChart._rodRuns))
    ? telemetryChart._rodRuns
    : buildHeatingRodRuns(chrono, boAll);

  const spanStats = computeSpanEnergyStats(chrono, boAll, vMin, vMax, bridgedAll);
  const visibleCompRuns = compRunsAll.filter(r => r.endTs >= vMin && r.startTs <= vMax);
  const visibleDefrosts = defrostsAll.filter(df => df.endTs >= vMin && df.ts <= vMax);
  const visibleOils = oilAll.filter(ev => ev.ts >= vMin && ev.ts <= vMax);
  const visibleRodSec = rodRunsAll
    .filter(r => r.segEnd >= vMin && r.segStart <= vMax)
    .reduce((acc, r) => acc + (r.totalSec || 0), 0);
  const visibleCutoffs = cutoffsAll.filter(ev => ev.ts >= vMin && ev.ts <= vMax);
  let totalOfflineMin = 0;
  for (const r of offlineRunsAll) {
    const os = Math.max(r.segStart, vMin);
    const oe = Math.min(r.segEnd, vMax);
    if (oe > os) totalOfflineMin += Math.max(1, Math.round((oe - os) / 60000));
  }

  let tinMin = Infinity, tinMax = -Infinity;
  let oatMin = Infinity, oatMax = -Infinity;
  for (let i = 0; i < chrono.length; i++) {
    if (chrono[i].ts < vMin || chrono[i].ts > vMax) continue;
    const sample = chrono[i].sample;
    if (sample.indoor_temp_bticino_c != null) {
      const v = Number(sample.indoor_temp_bticino_c);
      tinMin = Math.min(tinMin, v);
      tinMax = Math.max(tinMax, v);
    }
    if (!boAll[i] && sample.external_temp_c != null) {
      const v = Number(sample.external_temp_c);
      oatMin = Math.min(oatMin, v);
      oatMax = Math.max(oatMax, v);
    }
  }

  const spanDurMin = Math.max(1, Math.round(spanStats.spanMs / 60000));
  const spanBadge = (xZoomRange !== null)
    ? `${formatSpanEdge(vMin)}–${formatSpanEdge(vMax)} (${formatDurationCompact(spanDurMin)})`
    : formatDurationCompact(spanDurMin);

  const parts = [];
  parts.push(`<span class="chart-stat-item chart-stat-pill">📐 Span: <strong>${spanBadge}</strong></span>`);

  if (spanStats.onMin > 0 || visibleCompRuns.length > 0) {
    const copCol = spanStats.netCop != null
      ? (spanStats.netCop >= 3.3 ? "#34d399" : (spanStats.netCop >= 2.5 ? "#fbbf24" : "#fb7185"))
      : "#94a3b8";
    const copStr = spanStats.netCop != null ? spanStats.netCop.toFixed(2) : "--";
    parts.push(`<span class="chart-stat-item chart-stat-pill" style="color:${copCol};">📈 COP Span: <strong>${copStr}</strong></span>`);
    parts.push(`<span class="chart-stat-item chart-stat-pill" style="color:#fb923c;">🔥 Resa: <strong>~${spanStats.thermalKwh.toFixed(1)} kWhₜ</strong> (${spanStats.avgThermalKw.toFixed(1)} kWₜ)</span>`);
    parts.push(`<span class="chart-stat-item chart-stat-pill" style="color:#fde047;">⚡ P_in: <strong>~${spanStats.elecKwh.toFixed(1)} kWhₑ</strong> (${spanStats.avgElecKw.toFixed(2)} kWₑ)</span>`);
    parts.push(`<span class="chart-stat-item chart-stat-pill">⏱️ PdC ON: <strong>${formatDurationCompact(spanStats.onMin)}</strong> (${visibleCompRuns.length} cicli)</span>`);
  } else {
    parts.push('<span class="chart-stat-item chart-stat-pill">⏸ PdC ON: <strong>0m</strong></span>');
  }

  if (visibleDefrosts.length > 0) {
    const hidCount = visibleDefrosts.filter(df => df.hidden).length;
    const hidNote = hidCount > 0 ? ` <small style="opacity:0.8;">(${hidCount} stim.)</small>` : "";
    parts.push(`<span class="chart-stat-item chart-stat-pill" style="color:#38bdf8;">❄️ Defrost: <strong>${visibleDefrosts.length}</strong>${hidNote}</span>`);
  }
  if (visibleOils.length > 0) {
    parts.push(`<span class="chart-stat-item chart-stat-pill" style="color:#fbbf24;">💧 Olio: <strong>${visibleOils.length}</strong></span>`);
  }
  if (visibleRodSec > 0) {
    const rodMin = Math.max(1, Math.round(visibleRodSec / 60));
    parts.push(`<span class="chart-stat-item chart-stat-pill" style="color:#fb7185;">⚡ Res.: <strong>${formatDurationCompact(rodMin)}</strong></span>`);
  }
  if (visibleCutoffs.length > 0) {
    parts.push(`<span class="chart-stat-item chart-stat-pill" style="color:#fca5a5;">🎯 Stop SP: <strong>${visibleCutoffs.length}</strong></span>`);
  }
  if (totalOfflineMin > 0) {
    parts.push(`<span class="chart-stat-item chart-stat-pill" style="color:#cbd5e1;">📡 Offline: <strong>${formatDurationCompact(totalOfflineMin)}</strong></span>`);
  }
  if (tinMin < Infinity) {
    parts.push(`<span class="chart-stat-item chart-stat-pill">🏠 Casa: <strong>${tinMin.toFixed(1)}–${tinMax.toFixed(1)}°</strong></span>`);
  }
  if (oatMin < Infinity) {
    parts.push(`<span class="chart-stat-item chart-stat-pill">🌡️ OAT: <strong>${oatMin.toFixed(1)}–${oatMax.toFixed(1)}°</strong></span>`);
  }
  box.innerHTML = parts.join("");
}

function updateLegendValues(sample, chronoRef) {
  const arr = Array.isArray(chronoRef) ? chronoRef.map(it => it.sample) : null;
  const idx = (arr && sample) ? arr.indexOf(sample) : -1;
  document.querySelectorAll(".legend-val[data-legend-key]").forEach(el => {
    const key = el.getAttribute("data-legend-key");
    const ch = CHANNEL_DEFS.find(c => c.key === key);
    if (!ch || !sample) {
      el.textContent = "--";
      return;
    }
    if (!BTICINO_ONLY_KEYS.has(ch.key) && sample.viessmann_ok === false) {
      el.textContent = "--";
      return;
    }
    const raw = ch.computed ? ch.computed(sample, idx >= 0 ? idx : 0, arr || [sample]) : sample[ch.key];
    if (raw === null || raw === undefined || raw === "" || isNaN(Number(raw))) {
      el.textContent = "--";
      return;
    }
    const num = Number(raw);
    const valStr = Number.isInteger(num) ? String(num) : num.toFixed(1);
    el.textContent = `${valStr}${ch.unit === "COP" ? "" : ch.unit}`;
  });
}

function buildChart() {
  const canvas = document.getElementById("telemetryChartCanvas");
  if (!canvas) return;

  const chronoAll = parseSamplesChrono(currentSamples);
  const bounds = getFullXBounds(chronoAll, activeTimeframeHours);
  const blackoutFlags = getBlackoutFlags(chronoAll);
  const offlineRuns = buildOfflineRuns(chronoAll, blackoutFlags);
  const states = classifyActivityStates(chronoAll, blackoutFlags);
  const runStates = bridgeShortOfflineStates(states);
  const runs = buildActivityRuns(runStates, chronoAll);
  const compRuns = buildCompressorOnRuns(runStates, chronoAll);
  const cutoffs = detectSetpointCutoffEvents(chronoAll, runStates);
  const defrosts = detectDefrostEvents(chronoAll, blackoutFlags);
  const oilEvents = detectOilRecoveryEvents(chronoAll, blackoutFlags);
  const phaseRuns = buildOperatingPhaseRuns(chronoAll, blackoutFlags);
  const rodRuns = buildHeatingRodRuns(chronoAll, blackoutFlags);

  if (telemetryChart) {
    telemetryChart.destroy();
  }

  const ctx = canvas.getContext("2d");
  const compact = isCompactChartViewport();
  const hasRightChannel = CHANNEL_DEFS.some(c => c.active && c.yAxis === "yOther");
  telemetryChart = new Chart(ctx, {
    type: "line",
    plugins: [activityBandsPlugin, telemetryAnnotationsPlugin],
    data: {
      datasets: getDatasets(chronoAll, blackoutFlags, offlineRuns),
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      animation: false,
      layout: {
        padding: { left: 0, right: compact ? 2 : 4, top: 2, bottom: 0 },
      },
      interaction: {
        mode: "nearest",
        axis: "x",
        intersect: false,
      },
      plugins: {
        legend: {
          display: false,
        },
        tooltip: {
          enabled: !compact && chartInteractionMode === "read",
          backgroundColor: "rgba(15, 23, 42, 0.96)",
          titleColor: "#38bdf8",
          bodyColor: "#f8fafc",
          borderColor: "#334155",
          borderWidth: 1,
          padding: 10,
          cornerRadius: 8,
          callbacks: {
            title: function(items) {
              if (!items || !items.length) return "";
              const ts = items[0].parsed.x;
              const d = new Date(ts);
              const day = String(d.getDate()).padStart(2, "0");
              const mon = String(d.getMonth() + 1).padStart(2, "0");
              const h = String(d.getHours()).padStart(2, "0");
              const m = String(d.getMinutes()).padStart(2, "0");
              const s = String(d.getSeconds()).padStart(2, "0");
              return `${day}/${mon} ${h}:${m}:${s}`;
            },
            label: function(context) {
              const chDef = CHANNEL_DEFS.find(ch => ch.label === context.dataset.label);
              const unit = chDef ? chDef.unit : "";
              const val = context.parsed.y;
              const formattedVal = (val !== null && val !== undefined)
                ? (typeof val === "number" ? val.toLocaleString("it-IT", { maximumFractionDigits: 1 }) : val)
                : "--";
              return ` ${context.dataset.label}: ${formattedVal} ${unit}`.trim();
            },
            afterBody: function(items) {
              if (!items || !items.length || !telemetryChart) return [];
              const targetTs = items[0].parsed.x;
              if (items[0].element && typeof items[0].element.x === "number") {
                telemetryChart._activeHoverX = items[0].element.x;
              }
              const lines = [];
              const st = findClosestByTs(telemetryChart._activityStates, targetTs);
              let hitRun = null;
              if (st) {
                const info = ACTIVITY_STYLES[st.state];
                let bandDurTxt = "";
                const runsList = telemetryChart._activityRuns || [];
                hitRun = runsList.find(r => targetTs >= r.segStart && targetTs <= r.segEnd);
                if (hitRun) bandDurTxt = ` (${formatDurationCompact(hitRun.durationMin)})`;
                lines.push((info ? info.text : "⏸ Stato: Standby") + bandDurTxt);
                if (hitRun && (hitRun.state === 1 || hitRun.state === 3) && hitRun.thermalKwh > 0) {
                  lines.push(`🔥 Resa blocco: ~${hitRun.thermalKwh.toFixed(2)} kWhₜ · media ${hitRun.avgThermalKw.toFixed(1)} kWₜ`);
                }
              }
              const rawEntry = findClosestByTs(telemetryChart._activityChrono, targetTs);
              if (rawEntry && rawEntry.sample) {
                const s = rawEntry.sample;
                updateLegendValues(s, telemetryChart._activityChrono);
                updateChartOffMarginStrip(rawEntry);
                const tin = s.indoor_temp_bticino_c != null ? `${Number(s.indoor_temp_bticino_c).toFixed(1)}°C` : "--";
                const sp = s.indoor_setpoint_bticino_c != null ? `${Number(s.indoor_setpoint_bticino_c).toFixed(1)}°C` : "--";
                const gfTxt = s.grundfos_pump_active === 1 ? "GF ON" : (s.grundfos_pump_active === 0 ? "GF OFF" : "GF --");
                lines.push(`🏠 Casa: ${tin} / SP ${sp} → ${gfTxt}`);
                const rawIdx = telemetryChart._activityChrono ? telemetryChart._activityChrono.indexOf(rawEntry) : -1;
                const prevS = (rawIdx > 0 && telemetryChart._activityChrono[rawIdx - 1]) ? telemetryChart._activityChrono[rawIdx - 1].sample : null;
                const opPhaseKey = classifySampleOperatingPhase(s);
                if (opPhaseKey && OPERATING_PHASE_META[opPhaseKey]) {
                  lines.push(`🎯 Fase: ${OPERATING_PHASE_META[opPhaseKey].full}`);
                }
                const pInst = estimateSamplePower(s, prevS);
                const isCompRun = s.compressor_active === 1 || (Number(s.compressor_modulation_percent) || 0) > 0;
                if (isCompRun && !pInst.isDefrost && pInst.cop != null) {
                  lines.push(`⚡ Istant.: P_in ${pInst.pElecKw.toFixed(2)} kWₑ · Resa ${pInst.pThermalKw.toFixed(2)} kWₜ · COP ${pInst.cop.toFixed(2)}`);
                } else if (pInst.isDefrost) {
                  lines.push(`⚡ Istant.: P_in ${pInst.pElecKw.toFixed(2)} kWₑ · Defrost -3.50 kWₜ`);
                }
                const rodIv = (rawIdx >= 0 && telemetryChart._activityChrono) ? computeSmoothedHeatingRodInterval(telemetryChart._activityChrono, rawIdx) : { on: false };
                if (rodIv.on) {
                  const rodTag = rodIv.smoothed ? `${rodIv.dutyPct}% medio` : `+${rodIv.deltaS}s · ${rodIv.dutyPct}%`;
                  lines.push(`⚡ Resistenza S1/S2: ON (${rodTag})`);
                }
                const nearOil = (telemetryChart._oilEvents || []).find(ev => Math.abs(ev.ts - targetTs) <= 6 * 60 * 1000);
                if (nearOil) {
                  lines.push(`💧 Recupero Olio Compressore (${nearOil.kind})`);
                }
                if (s.pdc_supply_temp_c != null && s.pdc_return_temp_c != null) {
                  const dtPrim = (Number(s.pdc_supply_temp_c) - Number(s.pdc_return_temp_c)).toFixed(1);
                  const p1Txt = s.primary_pump_rotation_percent != null ? ` · Vent. ODU ${Math.round(Number(s.primary_pump_rotation_percent))}%` : "";
                  lines.push(`🔁 ΔT Primario (LWT−EWT): ${Number(dtPrim) >= 0 ? "+" : ""}${dtPrim} K${p1Txt}`);
                }
                if (s.pdc_supply_temp_c != null && s.buffer_temp_c != null) {
                  const dtSupBuf = (Number(s.pdc_supply_temp_c) - Number(s.buffer_temp_c)).toFixed(1);
                  lines.push(`🌡️ ΔT Mandata−Puffer: ${Number(dtSupBuf) >= 0 ? "+" : ""}${dtSupBuf} K`);
                }
                if ((s.active_program || "").toLowerCase() === "standby") {
                  const potentialLwt = computeVitocalTargetLwt(s, true);
                  if (potentialLwt !== null) {
                    lines.push(`🎯 Curva PdC (in Standby): ${potentialLwt.toFixed(1)} °C`);
                  }
                }
                const nearbyCutoff = (telemetryChart._setpointCutoffs || []).find(ev => Math.abs(ev.ts - targetTs) <= 10 * 60 * 1000);
                if (nearbyCutoff) {
                  const modTxt = nearbyCutoff.lastMod != null ? `mod ${nearbyCutoff.lastMod}%` : "";
                  lines.push(`⊘ Stop Setpoint: Mandata ${nearbyCutoff.peakSup.toFixed(1)}°C ≥ Target ${nearbyCutoff.targetLwt.toFixed(1)}°C (${modTxt}, ciclo ${formatDurationCompact(nearbyCutoff.durationMin)})`);
                }
                const phase = String(s.compressor_phase || "").toLowerCase();
                const chronoIdx = telemetryChart._activityChrono ? telemetryChart._activityChrono.indexOf(rawEntry) : -1;
                const defCls = chronoIdx >= 0 ? classifyDefrostSample(telemetryChart._activityChrono, chronoIdx, telemetryChart._blackoutFlags) : null;
                if (phase.includes("defrost")) {
                  lines.push(`❄️ SBRINAMENTO ATTIVO (${s.compressor_phase})`);
                } else if (defCls && defCls.hidden) {
                  lines.push("❄️ SBRINAMENTO STIMATO (tra poll 5m)");
                }
                if (String(s.frost_protection_status || "").toLowerCase() === "on") {
                  lines.push("🛡️ Antigelo Hardware PdC ON");
                }
              }
              return lines;
            },
          },
        },
      },
      scales: {
        x: {
          type: "time",
          distribution: "linear",
          bounds: "ticks",
          min: xZoomRange ? xZoomRange.min : bounds.min,
          max: xZoomRange ? xZoomRange.max : bounds.max,
          time: {
            displayFormats: {
              millisecond: "HH:mm:ss",
              second: "HH:mm:ss",
              minute: "HH:mm",
              hour: "HH:mm",
              day: "dd/MM",
              month: "MM/yyyy",
              year: "yyyy",
            },
            tooltipFormat: "dd/MM/yyyy HH:mm:ss",
          },
          grid: { color: "rgba(51, 65, 85, 0.3)" },
          ticks: {
            color: "#94a3b8",
            maxRotation: 0,
            autoSkip: true,
            maxTicksLimit: 7,
            source: "auto",
            font: { size: 10 },
          },
        },
        yTemp: {
          type: "linear",
          position: "left",
          grace: "14%",
          title: { display: !compact, text: "°C", color: "#94a3b8", font: { size: 10 } },
          grid: { color: "rgba(51, 65, 85, 0.38)" },
          ticks: { color: "#cbd5e1", font: { size: compact ? 9.5 : 10 }, padding: compact ? 2 : 4, maxTicksLimit: compact ? 6 : 8 },
        },
        yOther: {
          type: "linear",
          position: "right",
          display: hasRightChannel,
          title: { display: !compact && hasRightChannel, text: "% / bar", color: "#94a3b8", font: { size: 10 } },
          grid: { drawOnChartArea: false },
          ticks: { color: "#cbd5e1", font: { size: compact ? 9.5 : 10 }, padding: compact ? 2 : 4, maxTicksLimit: compact ? 6 : 8 },
        },
      },
    },
  });

  telemetryChart._activityChrono = chronoAll;
  telemetryChart._blackoutFlags = blackoutFlags;
  telemetryChart._offlineRuns = offlineRuns;
  telemetryChart._activityStates = states;
  telemetryChart._bridgedStates = runStates;
  telemetryChart._activityRuns = runs;
  telemetryChart._compRuns = compRuns;
  telemetryChart._setpointCutoffs = cutoffs;
  telemetryChart._defrostEvents = defrosts;
  telemetryChart._oilEvents = oilEvents;
  telemetryChart._phaseRuns = phaseRuns;
  telemetryChart._rodRuns = rodRuns;
  telemetryChart._activeHoverX = null;

  applyYScaleOptions(telemetryChart);
  telemetryChart.update("none");
  updateLegendValues(chronoAll.length ? chronoAll[chronoAll.length - 1].sample : null, chronoAll);
  updateChartOffMarginStrip(null);
  updateVisibleWindowStats();

  attachChartInteractions(canvas);
}

function attachChartInteractions(canvas) {
  if (!canvas || canvas.dataset.interactionsBound === "1") return;
  canvas.dataset.interactionsBound = "1";

  let isPinching = false;
  let pinchState = null;
  let isPanning1F = false;
  let pan1State = null;
  let isScrubbing1F = false;
  let longPressTimer = null;
  let tapCandidate = null;
  let lastPlotTap = { time: 0, x: 0, y: 0 };
  let suppressSingleTouchUntilRelease = false;
  let isMouseDragging = false;
  let mouseDragState = null;
  let lastTouchTapAt = 0;
  let justFinishedMouseDragAt = 0;

  function cancelLongPress() {
    if (longPressTimer) {
      clearTimeout(longPressTimer);
      longPressTimer = null;
    }
  }

  function getRelativePoint(clientX, clientY) {
    const rect = canvas.getBoundingClientRect();
    return { x: clientX - rect.left, y: clientY - rect.top };
  }

  function getActiveBounds() {
    const chrono = parseSamplesChrono(currentSamples);
    const full = getFullXBounds(chrono, activeTimeframeHours);
    const panLimits = getPanLimits(chrono, activeTimeframeHours);
    const xScale = telemetryChart && telemetryChart.scales && telemetryChart.scales.x;
    const curMin = (xScale && typeof xScale.min === "number") ? xScale.min : full.min;
    const curMax = (xScale && typeof xScale.max === "number") ? xScale.max : full.max;
    return { full, panLimits, curMin, curMax };
  }

  function applyXRange(reqMin, reqMax) {
    if (!telemetryChart) return;
    const chrono = parseSamplesChrono(currentSamples);
    const full = getFullXBounds(chrono, activeTimeframeHours);
    const panLimits = getPanLimits(chrono, activeTimeframeHours);
    if (panLimits.min === undefined || panLimits.max === undefined || panLimits.max <= panLimits.min) return;

    const panSpan = panLimits.max - panLimits.min;
    const fullSpan = (full.min !== undefined && full.max !== undefined) ? (full.max - full.min) : panSpan;
    const minSpan = Math.min(MIN_X_SPAN_MS, panSpan);
    const targetSpan = clamp(reqMax - reqMin, minSpan, panSpan);
    const clampedMin = clamp(reqMin, panLimits.min, panLimits.max - targetSpan);
    const clampedMax = clampedMin + targetSpan;

    const tol = Math.max(15000, fullSpan * 0.002);
    const matchesDefaultFull = (full.min !== undefined && full.max !== undefined)
      && Math.abs(targetSpan - fullSpan) <= tol
      && Math.abs(clampedMin - full.min) <= tol;
    const coversAllAtZeroTf = (activeTimeframeHours <= 0 && targetSpan >= panSpan * 0.995);

    if (coversAllAtZeroTf || matchesDefaultFull) {
      xZoomRange = null;
      yAutoFrozen = { yTemp: null, yOther: null };
      telemetryChart.options.scales.x.min = full.min;
      telemetryChart.options.scales.x.max = full.max;
    } else {
      xZoomRange = { min: clampedMin, max: clampedMax };
      telemetryChart.options.scales.x.min = xZoomRange.min;
      telemetryChart.options.scales.x.max = xZoomRange.max;
    }

    applyYScaleOptions(telemetryChart);
    updateResetButtonUI();
    telemetryChart.update("none");
    updateVisibleWindowStats();
  }

  function setTooltipTempEnabled(enabled) {
    if (!telemetryChart) return;
    telemetryChart.options.plugins.tooltip.enabled = enabled && !isCompactChartViewport() && (chartInteractionMode === "read");
    if (!enabled) {
      telemetryChart._activeHoverX = null;
      telemetryChart.setActiveElements([]);
      if (telemetryChart.tooltip) telemetryChart.tooltip.setActiveElements([], { x: 0, y: 0 });
    }
  }

  canvas.addEventListener("touchstart", (e) => {
    if (!telemetryChart || !telemetryChart.chartArea) return;
    const area = telemetryChart.chartArea;
    cancelLongPress();

    if (e.touches.length === 2) {
      e.preventDefault();
      isPinching = true;
      isPanning1F = false;
      isScrubbing1F = false;
      tapCandidate = null;
      setTooltipTempEnabled(false);
      freezeAutoYIfNeeded();

      const p1 = getRelativePoint(e.touches[0].clientX, e.touches[0].clientY);
      const p2 = getRelativePoint(e.touches[1].clientX, e.touches[1].clientY);
      const dist = Math.max(20, Math.hypot(p2.x - p1.x, p2.y - p1.y));
      const midX = (p1.x + p2.x) / 2;
      const { curMin, curMax } = getActiveBounds();
      if (curMin === undefined || curMax === undefined) return;

      pinchState = {
        startDist: dist,
        startMin: curMin,
        startMax: curMax,
        startFrac: clamp((midX - area.left) / Math.max(1, area.right - area.left), 0, 1),
      };
      return;
    }

    if (e.touches.length === 1) {
      suppressSingleTouchUntilRelease = false;
      isPinching = false;
      isScrubbing1F = false;
      pinchState = null;
      const touch = e.touches[0];
      const pt = getRelativePoint(touch.clientX, touch.clientY);
      tapCandidate = { x: pt.x, y: pt.y, clientX: touch.clientX, time: Date.now(), moved: false };

      const inPlotX = pt.x >= area.left - 8 && pt.x <= area.right + 8;
      if (chartInteractionMode === "read" && inPlotX) {
        isScrubbing1F = true;
        scrubChartAtClientX(touch.clientX);
      } else if (chartInteractionMode === "pan" && inPlotX) {
        const { curMin, curMax } = getActiveBounds();
        if (curMin !== undefined && curMax !== undefined) {
          isPanning1F = true;
          pan1State = { startX: pt.x, startMin: curMin, startMax: curMax, frozen: false };
        }
        // TradingView-style Long Press (180 ms) engages magnetic crosshair scrubbing without switching modes!
        longPressTimer = setTimeout(() => {
          if (tapCandidate && !tapCandidate.moved && !isPinching) {
            isPanning1F = false;
            pan1State = null;
            isScrubbing1F = true;
            if (typeof navigator !== "undefined" && typeof navigator.vibrate === "function") {
              try { navigator.vibrate(12); } catch (_) {}
            }
            scrubChartAtClientX(tapCandidate.clientX);
          }
        }, 180);
      }
    }
  }, { passive: false });

  canvas.addEventListener("touchmove", (e) => {
    if (!telemetryChart || !telemetryChart.chartArea) return;
    const area = telemetryChart.chartArea;
    const plotW = Math.max(1, area.right - area.left);

    if (e.touches.length === 2 && isPinching && pinchState) {
      e.preventDefault();
      cancelLongPress();
      const p1 = getRelativePoint(e.touches[0].clientX, e.touches[0].clientY);
      const p2 = getRelativePoint(e.touches[1].clientX, e.touches[1].clientY);
      const curDist = Math.max(20, Math.hypot(p2.x - p1.x, p2.y - p1.y));
      const curMidX = (p1.x + p2.x) / 2;

      const startSpan = pinchState.startMax - pinchState.startMin;
      const { panLimits } = getActiveBounds();
      const fullSpan = (panLimits.max !== undefined && panLimits.min !== undefined) ? (panLimits.max - panLimits.min) : startSpan;
      const newSpan = clamp(startSpan * (pinchState.startDist / curDist), Math.min(MIN_X_SPAN_MS, fullSpan), fullSpan);
      const anchorTs = pinchState.startMin + pinchState.startFrac * startSpan;
      const curFrac = clamp((curMidX - area.left) / plotW, 0, 1);
      const newMin = anchorTs - curFrac * newSpan;
      applyXRange(newMin, newMin + newSpan);
      return;
    }

    if (e.touches.length === 1 && !suppressSingleTouchUntilRelease) {
      const touch = e.touches[0];
      const pt = getRelativePoint(touch.clientX, touch.clientY);
      if (tapCandidate && Math.hypot(pt.x - tapCandidate.x, pt.y - tapCandidate.y) > 8) {
        tapCandidate.moved = true;
        cancelLongPress();
      }

      if (isScrubbing1F) {
        e.preventDefault();
        scrubChartAtClientX(touch.clientX);
      } else if (chartInteractionMode === "pan" && isPanning1F && pan1State && tapCandidate && tapCandidate.moved) {
        e.preventDefault();
        if (!pan1State.frozen) {
          freezeAutoYIfNeeded();
          pan1State.frozen = true;
        }
        const dx = pt.x - pan1State.startX;
        const span = pan1State.startMax - pan1State.startMin;
        const shiftMs = -(dx / plotW) * span;
        applyXRange(pan1State.startMin + shiftMs, pan1State.startMax + shiftMs);
      } else if (chartInteractionMode === "read" && tapCandidate && tapCandidate.x >= area.left && tapCandidate.x <= area.right) {
        e.preventDefault();
        scrubChartAtClientX(touch.clientX);
      }
    }
  }, { passive: false });

  function handleTouchEnd(e) {
    cancelLongPress();
    if (isPinching && e.touches.length < 2) {
      isPinching = false;
      pinchState = null;
      if (e.touches.length === 1) {
        suppressSingleTouchUntilRelease = true;
      }
    }

    if (e.touches.length === 0) {
      setTooltipTempEnabled(true);
      if (telemetryChart && chartInteractionMode === "read" && !isCompactChartViewport()) {
        telemetryChart.update("none");
      }

      if (!suppressSingleTouchUntilRelease && tapCandidate && !tapCandidate.moved && (Date.now() - tapCandidate.time) < 350 && telemetryChart && telemetryChart.chartArea) {
        const area = telemetryChart.chartArea;
        if (tapCandidate.y >= area.top - 12 && tapCandidate.y <= area.bottom + 18) {
          if (tapCandidate.x <= area.left + 12) {
            lastTouchTapAt = Date.now();
            openYAxisModal("yTemp");
          } else if (tapCandidate.x >= area.right - 12 && telemetryChart.scales.yOther && telemetryChart.scales.yOther.width > 0) {
            lastTouchTapAt = Date.now();
            openYAxisModal("yOther");
          } else if (tapCandidate.x > area.left + 12 && tapCandidate.x < area.right - 12) {
            const nowMs = Date.now();
            const isDoubleTap = (nowMs - lastPlotTap.time) < 300 && Math.hypot(tapCandidate.x - lastPlotTap.x, tapCandidate.y - lastPlotTap.y) < 36;
            if (isDoubleTap) {
              lastPlotTap = { time: 0, x: 0, y: 0 };
              const { panLimits, curMin, curMax } = getActiveBounds();
              if (curMin !== undefined && curMax !== undefined && panLimits.min !== undefined) {
                const curSpan = curMax - curMin;
                if (xZoomRange !== null && curSpan <= 3 * 3600 * 1000) {
                  resetChartXZoom();
                } else {
                  freezeAutoYIfNeeded();
                  const fullSpan = panLimits.max - panLimits.min;
                  const newSpan = clamp(curSpan / 2.2, Math.min(MIN_X_SPAN_MS, fullSpan), fullSpan);
                  const frac = clamp((tapCandidate.x - area.left) / Math.max(1, area.right - area.left), 0, 1);
                  const anchorTs = curMin + frac * curSpan;
                  applyXRange(anchorTs - frac * newSpan, anchorTs + (1 - frac) * newSpan);
                }
              }
            } else {
              lastPlotTap = { time: nowMs, x: tapCandidate.x, y: tapCandidate.y };
              // Single tap on plot pins magnetic crosshair + HUD immediately!
              scrubChartAtClientX(tapCandidate.clientX);
            }
          }
        }
      }

      isPanning1F = false;
      isScrubbing1F = false;
      pan1State = null;
      tapCandidate = null;
      suppressSingleTouchUntilRelease = false;
    }
  }

  canvas.addEventListener("touchend", handleTouchEnd);
  canvas.addEventListener("touchcancel", handleTouchEnd);

  canvas.addEventListener("mouseleave", () => {
    if (telemetryChart) {
      telemetryChart._activeHoverX = null;
      telemetryChart.update("none");
    }
    const chronoAll = parseSamplesChrono(currentSamples);
    updateLegendValues(chronoAll.length ? chronoAll[chronoAll.length - 1].sample : null, chronoAll);
    updateChartOffMarginStrip(null);
  });

  // Desktop mouse wheel X-only zoom
  canvas.addEventListener("wheel", (e) => {
    if (!telemetryChart || !telemetryChart.chartArea) return;
    const area = telemetryChart.chartArea;
    const pt = getRelativePoint(e.clientX, e.clientY);
    if (pt.x < area.left || pt.x > area.right) return;
    e.preventDefault();

    freezeAutoYIfNeeded();
    const { panLimits, curMin, curMax } = getActiveBounds();
    if (curMin === undefined || curMax === undefined || panLimits.min === undefined) return;

    const fullSpan = panLimits.max - panLimits.min;
    const curSpan = curMax - curMin;
    const factor = e.deltaY > 0 ? 1.2 : 0.83;
    const newSpan = clamp(curSpan * factor, Math.min(MIN_X_SPAN_MS, fullSpan), fullSpan);
    const frac = clamp((pt.x - area.left) / Math.max(1, area.right - area.left), 0, 1);
    const anchorTs = curMin + frac * curSpan;
    const newMin = anchorTs - frac * newSpan;
    applyXRange(newMin, newMin + newSpan);
  }, { passive: false });

  // Desktop mouse drag X-pan (always available on left drag; in Read mode activates after 4px)
  canvas.addEventListener("mousedown", (e) => {
    if (e.button !== 0 || !telemetryChart || !telemetryChart.chartArea) return;
    const pt = getRelativePoint(e.clientX, e.clientY);
    const area = telemetryChart.chartArea;
    if (pt.x < area.left || pt.x > area.right) return;
    const { curMin, curMax } = getActiveBounds();
    if (curMin === undefined || curMax === undefined) return;
    e.preventDefault();
    const immediatePan = chartInteractionMode === "pan" || e.shiftKey;
    isMouseDragging = true;
    mouseDragState = {
      startX: pt.x,
      startMin: curMin,
      startMax: curMax,
      moved: immediatePan,
      frozenY: false,
    };
    if (immediatePan) {
      freezeAutoYIfNeeded();
      mouseDragState.frozenY = true;
      canvas.style.cursor = "grabbing";
    }
  });

  window.addEventListener("mousemove", (e) => {
    if (!isMouseDragging || !mouseDragState || !telemetryChart || !telemetryChart.chartArea) return;
    const area = telemetryChart.chartArea;
    const pt = getRelativePoint(e.clientX, e.clientY);
    const dx = pt.x - mouseDragState.startX;
    if (!mouseDragState.moved) {
      if (Math.abs(dx) <= 4) return;
      mouseDragState.moved = true;
      setTooltipTempEnabled(false);
      canvas.style.cursor = "grabbing";
      if (!mouseDragState.frozenY) {
        freezeAutoYIfNeeded();
        mouseDragState.frozenY = true;
      }
    }
    const span = mouseDragState.startMax - mouseDragState.startMin;
    const shiftMs = -(dx / Math.max(1, area.right - area.left)) * span;
    applyXRange(mouseDragState.startMin + shiftMs, mouseDragState.startMax + shiftMs);
  });

  window.addEventListener("mouseup", () => {
    if (!isMouseDragging) return;
    if (mouseDragState && mouseDragState.moved) {
      justFinishedMouseDragAt = Date.now();
    }
    isMouseDragging = false;
    mouseDragState = null;
    setTooltipTempEnabled(true);
    canvas.style.cursor = chartInteractionMode === "pan" ? "grab" : "crosshair";
    if (telemetryChart && chartInteractionMode === "read") {
      telemetryChart.update("none");
    }
  });

  // Desktop click on left/right Y-axis zones
  canvas.addEventListener("click", (e) => {
    if (Date.now() - lastTouchTapAt < 600) return;
    if (Date.now() - justFinishedMouseDragAt < 300) return;
    if (!telemetryChart || !telemetryChart.chartArea) return;
    const pt = getRelativePoint(e.clientX, e.clientY);
    const area = telemetryChart.chartArea;
    if (pt.y < area.top - 12 || pt.y > area.bottom + 18) return;
    if (pt.x <= area.left + 14) {
      openYAxisModal("yTemp");
    } else if (pt.x >= area.right - 14) {
      openYAxisModal("yOther");
    }
  });
}

// -------------------------------------------------------------
// Y-AXIS RANGE MODAL
// -------------------------------------------------------------
function openYAxisModal(axisId) {
  const modal = document.getElementById("yAxisModal");
  const titleEl = document.getElementById("yAxisModalTitle");
  const hintEl = document.getElementById("yAxisModalHint");
  const presetsEl = document.getElementById("yAxisPresets");
  const minInput = document.getElementById("inputYMin");
  const maxInput = document.getElementById("inputYMax");
  if (!modal || !Y_AXIS_CONFIG[axisId]) return;

  activeModalAxis = axisId;
  const cfg = Y_AXIS_CONFIG[axisId];
  const custom = yAxisCustom[axisId];
  const liveScale = telemetryChart && telemetryChart.scales ? telemetryChart.scales[axisId] : null;
  const curMin = custom.locked ? custom.min : (liveScale && typeof liveScale.min === "number" ? Number(liveScale.min.toFixed(1)) : 0);
  const curMax = custom.locked ? custom.max : (liveScale && typeof liveScale.max === "number" ? Number(liveScale.max.toFixed(1)) : 40);

  if (titleEl) titleEl.textContent = cfg.title;
  if (hintEl) {
    hintEl.textContent = custom.locked
      ? `Bloccato manualmente (${curMin} .. ${curMax}). Resta fisso durante lo zoom in X.`
      : `Attualmente automatico (${curMin} .. ${curMax}). Fissa un range per mantenere Y bloccato.`;
  }
  if (minInput) minInput.value = curMin;
  if (maxInput) maxInput.value = curMax;

  if (presetsEl) {
    presetsEl.innerHTML = cfg.presets.map(p =>
      `<button type="button" class="modal-preset-btn" data-min="${p.min}" data-max="${p.max}">${p.label}</button>`
    ).join("");
    presetsEl.querySelectorAll(".modal-preset-btn").forEach(btn => {
      btn.addEventListener("click", () => {
        if (minInput) minInput.value = btn.dataset.min;
        if (maxInput) maxInput.value = btn.dataset.max;
      });
    });
  }

  modal.classList.add("open");
  modal.setAttribute("aria-hidden", "false");
}

function closeYAxisModal() {
  const modal = document.getElementById("yAxisModal");
  if (!modal) return;
  modal.classList.remove("open");
  modal.setAttribute("aria-hidden", "true");
  activeModalAxis = null;
}

function bindYAxisModalEvents() {
  const modal = document.getElementById("yAxisModal");
  if (!modal || modal.dataset.bound === "1") return;
  modal.dataset.bound = "1";

  const closeBtn = document.getElementById("btnCloseYAxisModal");
  const cancelBtn = document.getElementById("btnCancelYScale");
  const applyBtn = document.getElementById("btnApplyYScale");
  const resetBtn = document.getElementById("btnResetYScale");

  if (closeBtn) closeBtn.addEventListener("click", closeYAxisModal);
  if (cancelBtn) cancelBtn.addEventListener("click", closeYAxisModal);
  modal.addEventListener("click", (e) => {
    if (e.target === modal) closeYAxisModal();
  });

  if (applyBtn) {
    applyBtn.addEventListener("click", () => {
      if (!activeModalAxis) return;
      const minVal = parseFloat(document.getElementById("inputYMin").value);
      const maxVal = parseFloat(document.getElementById("inputYMax").value);
      if (isNaN(minVal) || isNaN(maxVal) || maxVal <= minVal) {
        if (typeof showToast === "function") {
          showToast("⚠️ Inserisci valori validi (Y Max deve essere maggiore di Y Min).");
        }
        return;
      }
      yAxisCustom[activeModalAxis] = { locked: true, min: minVal, max: maxVal };
      saveYAxisCustom();
      applyYScaleOptions(telemetryChart);
      if (telemetryChart) telemetryChart.update("none");
      if (typeof showToast === "function") {
        showToast(`🔒 Asse ${Y_AXIS_CONFIG[activeModalAxis].shortLabel} bloccato: ${minVal} .. ${maxVal}`);
      }
      closeYAxisModal();
    });
  }

  if (resetBtn) {
    resetBtn.addEventListener("click", () => {
      if (!activeModalAxis) return;
      yAxisCustom[activeModalAxis] = { locked: false, min: null, max: null };
      yAutoFrozen[activeModalAxis] = null;
      saveYAxisCustom();
      applyYScaleOptions(telemetryChart);
      if (telemetryChart) {
        telemetryChart.update("none");
        if (xZoomRange !== null) {
          freezeAutoYIfNeeded();
          applyYScaleOptions(telemetryChart);
          telemetryChart.update("none");
        }
      }
      if (typeof showToast === "function") {
        showToast(`✨ Asse ${Y_AXIS_CONFIG[activeModalAxis].shortLabel} ripristinato in Auto`);
      }
      closeYAxisModal();
    });
  }
}

function toggleSoloChannel(idx, prevSnapshot = null) {
  const targetKey = CHANNEL_DEFS[idx].key;
  const activeCount = CHANNEL_DEFS.filter(c => c.active).length;
  if (activeCount === 1 && CHANNEL_DEFS[idx].active && soloBackupActive) {
    for (let i = 0; i < CHANNEL_DEFS.length; i++) {
      CHANNEL_DEFS[i].active = Boolean(soloBackupActive[i]);
    }
    soloBackupActive = null;
  } else {
    soloBackupActive = prevSnapshot || CHANNEL_DEFS.map(c => c.active);
    for (let i = 0; i < CHANNEL_DEFS.length; i++) {
      CHANNEL_DEFS[i].active = (CHANNEL_DEFS[i].key === targetKey);
    }
  }
  yAutoFrozen = { yTemp: null, yOther: null };
  syncPresetFromActiveChannels();
  renderChannelPills();
  updateChartData(currentSamples);
}

function renderChannelPills() {
  const container = document.getElementById("channelPillsContainer");
  if (!container) return;

  const groups = [
    { id: "temp", title: "🌡️ Temperature (°C / K)" },
    { id: "system", title: "⚙️ Inverter, Circolatori, Pressioni & COP" },
  ];

  const activeTotal = CHANNEL_DEFS.filter(ch => ch.inLegend && ch.active).length;
  const legendTotal = CHANNEL_DEFS.filter(ch => ch.inLegend).length;
  const miniBarHtml = `
    <div class="legend-toolbar-mini">
      <span>Tap: on/off · 2×Tap: isola (${activeTotal}/${legendTotal} attivi)</span>
      <button type="button" class="btn-legend-filter ${legendOnlyActive ? "active" : ""}" id="btnToggleLegendOnlyActive">
        ${legendOnlyActive ? "👁️ Mostra tutti" : "🎯 Solo attivi"}
      </button>
    </div>
  `;

  const groupsHtml = groups.map(grp => {
    const items = CHANNEL_DEFS
      .map((ch, idx) => ({ ch, idx }))
      .filter(({ ch }) => ch.group === grp.id && ch.inLegend && (!legendOnlyActive || ch.active));
    if (!items.length) return "";

    const chipsHtml = items.map(({ ch, idx }) => {
      const styleClass = ch.borderDash ? (ch.borderDash[0] <= 3 ? "dotted" : "dashed") : "";
      const removeBadge = !ch.defaultInLegend
        ? `<span class="legend-chip-remove" data-remove-idx="${idx}" title="Rimuovi dalla legenda">×</span>`
        : "";
      return `
        <button type="button" class="legend-chip ${ch.active ? "active" : ""} ${isScrubHudOpen ? "is-scrubbing" : ""}" data-idx="${idx}" style="--chip-color: ${ch.color}">
          <span class="legend-chip-left">
            <span class="legend-line-swatch ${styleClass}"></span>
            <span class="legend-chip-label">${ch.label}</span>
          </span>
          <span class="legend-chip-right">
            <span class="legend-val" data-legend-key="${ch.key}">--</span>
            ${removeBadge}
          </span>
        </button>
      `;
    }).join("");

    return `
      <div class="legend-group">
        <div class="legend-group-header">
          <span>${grp.title}</span>
        </div>
        <div class="legend-chips-grid">${chipsHtml}</div>
      </div>
    `;
  }).join("");

  container.innerHTML = miniBarHtml + groupsHtml;

  const filterBtn = document.getElementById("btnToggleLegendOnlyActive");
  if (filterBtn) {
    filterBtn.addEventListener("click", () => {
      legendOnlyActive = !legendOnlyActive;
      renderChannelPills();
    });
  }

  container.querySelectorAll(".legend-chip-remove").forEach(rm => {
    rm.addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      const idx = parseInt(rm.dataset.removeIdx, 10);
      if (isNaN(idx) || !CHANNEL_DEFS[idx]) return;
      CHANNEL_DEFS[idx].inLegend = false;
      CHANNEL_DEFS[idx].active = false;
      saveExtraChannelsSet();
      yAutoFrozen = { yTemp: null, yOther: null };
      syncPresetFromActiveChannels();
      renderChannelPills();
      renderChannelSearchResults();
      updateExtraChannelsBadge();
      updateChartData(currentSamples);
    });
  });

  let lastChipTap = { idx: -1, at: 0, snapshot: null };
  container.querySelectorAll(".legend-chip").forEach(btn => {
    btn.addEventListener("click", () => {
      const idx = parseInt(btn.dataset.idx, 10);
      const now = Date.now();
      if (lastChipTap.idx === idx && (now - lastChipTap.at) < 340) {
        const snap = lastChipTap.snapshot;
        lastChipTap = { idx: -1, at: 0, snapshot: null };
        toggleSoloChannel(idx, snap);
        return;
      }
      lastChipTap = { idx, at: now, snapshot: CHANNEL_DEFS.map(c => c.active) };

      soloBackupActive = null;
      CHANNEL_DEFS[idx].active = !CHANNEL_DEFS[idx].active;
      btn.classList.toggle("active", CHANNEL_DEFS[idx].active);
      yAutoFrozen = { yTemp: null, yOther: null };
      syncPresetFromActiveChannels();
      renderChannelSearchResults();
      updateChartData(currentSamples);
    });
  });

  const chronoAll = parseSamplesChrono(currentSamples);
  if (chronoAll.length) {
    updateLegendValues(chronoAll[chronoAll.length - 1].sample);
  }
  updateExtraChannelsBadge();
}

function updateExtraChannelsBadge() {
  const btn = document.getElementById("btnToggleChannelSearch");
  if (!btn) return;
  const extraCount = CHANNEL_DEFS.filter(c => !c.defaultInLegend && c.inLegend).length;
  btn.textContent = extraCount > 0 ? `🔍 + Canali (${extraCount})` : "🔍 + Canali";
  btn.classList.toggle("has-extras", extraCount > 0);
}

function closeChannelSearchDrawer() {
  const toggleBtn = document.getElementById("btnToggleChannelSearch");
  const drawer = document.getElementById("channelSearchDrawer");
  const input = document.getElementById("inputChannelSearch");
  if (drawer) drawer.classList.remove("open");
  if (toggleBtn) toggleBtn.classList.remove("active");
  if (input) {
    input.value = "";
    input.blur();
  }
  renderChannelSearchResults();
  if (telemetryChart) {
    requestAnimationFrame(() => {
      if (telemetryChart) telemetryChart.resize();
    });
  }
}

function initChannelSearchDrawer() {
  const toggleBtn = document.getElementById("btnToggleChannelSearch");
  const drawer = document.getElementById("channelSearchDrawer");
  const input = document.getElementById("inputChannelSearch");
  const clearBtn = document.getElementById("btnClearChannelSearch");

  if (toggleBtn && toggleBtn.dataset.bound !== "1") {
    toggleBtn.dataset.bound = "1";
    toggleBtn.addEventListener("click", () => {
      if (!drawer) return;
      const open = drawer.classList.toggle("open");
      if (open) {
        toggleBtn.classList.add("active");
        renderChannelSearchResults();
        if (input) setTimeout(() => input.focus({ preventScroll: true }), 40);
        if (telemetryChart) {
          requestAnimationFrame(() => {
            if (telemetryChart) telemetryChart.resize();
          });
        }
      } else {
        closeChannelSearchDrawer();
      }
    });
  }

  if (input && input.dataset.bound !== "1") {
    input.dataset.bound = "1";
    input.addEventListener("input", renderChannelSearchResults);
    input.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        e.preventDefault();
        closeChannelSearchDrawer();
      }
    });
  }

  if (clearBtn && clearBtn.dataset.bound !== "1") {
    clearBtn.dataset.bound = "1";
    clearBtn.addEventListener("click", () => {
      closeChannelSearchDrawer();
    });
  }

  renderChannelSearchResults();
  updateExtraChannelsBadge();
}

function renderChannelSearchResults() {
  const listEl = document.getElementById("channelSearchResults");
  if (!listEl) return;
  const input = document.getElementById("inputChannelSearch");
  const q = (input ? input.value : "").trim().toLowerCase();

  const chronoAll = parseSamplesChrono(currentSamples);
  const latestSample = chronoAll.length ? chronoAll[chronoAll.length - 1].sample : null;

  const matches = CHANNEL_DEFS.map((ch, idx) => ({ ch, idx })).filter(({ ch }) => {
    if (!q) return !ch.defaultInLegend || ch.active;
    const hay = `${ch.label} ${ch.key} ${ch.unit || ""} ${ch.yAxis} ${ch.keywords || ""}`.toLowerCase();
    return q.split(/\s+/).every(tok => hay.includes(tok));
  });

  if (!matches.length) {
    listEl.innerHTML = '<div class="channel-search-empty">Nessun canale trovato per la ricerca.</div>';
    return;
  }

  listEl.innerHTML = matches.map(({ ch, idx }) => {
    let valText = "--";
    if (latestSample) {
      const raw = ch.computed ? ch.computed(latestSample) : latestSample[ch.key];
      if (raw !== null && raw !== undefined && raw !== "" && !isNaN(Number(raw))) {
        const num = Number(raw);
        valText = `${Number.isInteger(num) ? num : num.toFixed(1)}${ch.unit ? " " + ch.unit : ""}`;
      }
    }
    const axisTag = ch.yAxis === "yTemp" ? "Asse °C/K" : "Asse %/kW";
    const btnLabel = ch.inLegend ? (ch.active ? "✓ Attivo" : "+ Mostra") : "+ Aggiungi";
    return `
      <div class="channel-search-item ${ch.active ? "is-active" : ""}">
        <div class="channel-search-info">
          <span class="channel-search-dot" style="background:${ch.color};"></span>
          <div class="channel-search-text">
            <span class="channel-search-name">${ch.label}</span>
            <span class="channel-search-meta">${axisTag} · live: <strong>${valText}</strong></span>
          </div>
        </div>
        <button type="button" class="btn-channel-toggle ${ch.active ? "active" : ""}" data-search-idx="${idx}">${btnLabel}</button>
      </div>
    `;
  }).join("");

  listEl.querySelectorAll(".btn-channel-toggle").forEach(btn => {
    btn.addEventListener("click", () => {
      const idx = parseInt(btn.dataset.searchIdx, 10);
      const ch = CHANNEL_DEFS[idx];
      if (!ch) return;
      soloBackupActive = null;
      if (!ch.inLegend) {
        ch.inLegend = true;
        ch.active = true;
      } else {
        ch.active = !ch.active;
      }
      saveExtraChannelsSet();
      yAutoFrozen = { yTemp: null, yOther: null };
      syncPresetFromActiveChannels();
      renderChannelPills();
      renderChannelSearchResults();
      updateChartData(currentSamples);
    });
  });
}

let familySimpleChart = null;

const familyActivityBandsPlugin = {
  id: "familyActivityBands",
  beforeDatasetsDraw(chart) {
    const pluginOpts = (chart.options && chart.options.plugins && chart.options.plugins.familyActivityBands) || {};
    const runs = Array.isArray(pluginOpts.runs) ? pluginOpts.runs : (chart._activityRuns || []);
    const area = chart.chartArea;
    const xScale = chart.scales && chart.scales.x;
    if (!area || !xScale || !runs.length) return;
    const ctx = chart.ctx;
    const viewMin = xScale.min;
    const viewMax = xScale.max;
    const h = area.bottom - area.top;
    ctx.save();
    for (let i = 0; i < runs.length; i++) {
      const r = runs[i];
      if (!r || r.endTs < viewMin || r.startTs > viewMax) continue;
      let x1 = Math.max(area.left, xScale.getPixelForValue(r.startTs));
      let x2 = Math.min(area.right, xScale.getPixelForValue(r.endTs));
      if (x2 < x1) continue;
      if (x2 - x1 < 2) {
        const mid = (x1 + x2) / 2;
        x1 = Math.max(area.left, mid - 1);
        x2 = Math.min(area.right, mid + 1);
      }
      const w = Math.max(2, x2 - x1);
      ctx.fillStyle = r.isDhw ? "rgba(6, 182, 212, 0.18)" : "rgba(249, 115, 22, 0.16)";
      ctx.fillRect(x1, area.top, w, h);
      ctx.fillStyle = r.isDhw ? "rgba(6, 182, 212, 0.78)" : "rgba(249, 115, 22, 0.75)";
      ctx.fillRect(x1, area.top, w, 3);
    }
    ctx.restore();
  },
};

function renderFamilySimpleChart(series, periodHours, activityRuns = []) {
  const canvas = document.getElementById("familySimpleChartCanvas");
  if (!canvas || typeof Chart === "undefined") return;

  const list = Array.isArray(series) ? series : [];
  const runs = Array.isArray(activityRuns) ? activityRuns : [];
  const indoorPts = [];
  const floorPts = [];
  const outdoorPts = [];
  for (let i = 0; i < list.length; i++) {
    const pt = list[i];
    if (!pt || pt.ts == null) continue;
    if (pt.tIn != null) indoorPts.push({ x: pt.ts, y: pt.tIn });
    if (pt.tFloor != null) floorPts.push({ x: pt.ts, y: pt.tFloor });
    if (pt.tOut != null) outdoorPts.push({ x: pt.ts, y: pt.tOut });
  }

  const lastPt = list.length ? list[list.length - 1] : null;
  const elIn = document.getElementById("famLegIndoor");
  const elFl = document.getElementById("famLegFloor");
  const elOut = document.getElementById("famLegOutdoor");
  if (elIn) elIn.textContent = (lastPt && lastPt.tIn != null) ? `${lastPt.tIn.toFixed(1)}°` : "--°";
  if (elFl) elFl.textContent = (lastPt && lastPt.tFloor != null) ? `${lastPt.tFloor.toFixed(1)}°` : "--°";
  if (elOut) elOut.textContent = (lastPt && lastPt.tOut != null) ? `${lastPt.tOut.toFixed(1)}°` : "--°";

  const isLong = periodHours === 0 || Number(periodHours) > 48;
  const timeUnit = (periodHours === 0 || Number(periodHours) >= 168) ? "day" : "hour";

  const datasets = [
    {
      label: "Casa",
      data: indoorPts,
      borderColor: "#10b981",
      backgroundColor: "rgba(16, 185, 129, 0.12)",
      borderWidth: 2.8,
      pointRadius: 0,
      pointHoverRadius: 5,
      tension: 0.28,
      spanGaps: true,
    },
    {
      label: "Acqua Pavimenti",
      data: floorPts,
      borderColor: "#f59e0b",
      backgroundColor: "rgba(245, 158, 11, 0.08)",
      borderWidth: 2.2,
      pointRadius: 0,
      pointHoverRadius: 4,
      tension: 0.25,
      spanGaps: true,
    },
    {
      label: "Esterno",
      data: outdoorPts,
      borderColor: "#38bdf8",
      backgroundColor: "rgba(56, 189, 248, 0.08)",
      borderWidth: 2.0,
      pointRadius: 0,
      pointHoverRadius: 4,
      tension: 0.25,
      spanGaps: true,
    },
  ];

  if (familySimpleChart) {
    familySimpleChart._activityRuns = runs;
    if (!familySimpleChart.options.plugins.familyActivityBands) {
      familySimpleChart.options.plugins.familyActivityBands = {};
    }
    familySimpleChart.options.plugins.familyActivityBands.runs = runs;
    familySimpleChart.data.datasets = datasets;
    familySimpleChart.options.scales.x.time.unit = timeUnit;
    familySimpleChart.options.scales.x.time.displayFormats = { hour: "HH:mm", day: "dd/MM" };
    familySimpleChart.options.scales.x.ticks.maxTicksLimit = isLong ? 6 : 7;
    familySimpleChart.update("none");
    return;
  }

  familySimpleChart = new Chart(canvas.getContext("2d"), {
    type: "line",
    data: { datasets },
    plugins: [familyActivityBandsPlugin],
    options: {
      responsive: true,
      maintainAspectRatio: false,
      animation: false,
      interaction: { mode: "index", intersect: false },
      plugins: {
        legend: { display: false },
        familyActivityBands: { runs },
        tooltip: {
          backgroundColor: "rgba(15, 23, 42, 0.96)",
          borderColor: "rgba(56, 189, 248, 0.4)",
          borderWidth: 1,
          titleColor: "#38bdf8",
          bodyColor: "#f8fafc",
          padding: 10,
          callbacks: {
            title: (items) => {
              if (!items || !items.length) return "";
              const d = new Date(items[0].parsed.x);
              return `${String(d.getDate()).padStart(2, "0")}/${String(d.getMonth() + 1).padStart(2, "0")} ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
            },
            label: (ctx) => {
              const v = ctx.parsed && ctx.parsed.y != null ? ctx.parsed.y.toFixed(1) : "--";
              return ` ${ctx.dataset.label}: ${v} °C`;
            },
            afterBody: (items) => {
              if (!items || !items.length) return "";
              const ts = items[0].parsed.x;
              const curRuns = (familySimpleChart && familySimpleChart._activityRuns) || runs;
              const hit = curRuns.find(r => ts >= r.startTs - 180000 && ts <= r.endTs + 180000);
              if (hit) {
                return hit.isDhw ? "🚿 Impianto: Scalda acqua docce" : "🔥 Impianto: Riscaldamento acceso";
              }
              return "⚪ Impianto in pausa";
            },
          },
        },
      },
      scales: {
        x: {
          type: "time",
          time: {
            unit: timeUnit,
            displayFormats: { hour: "HH:mm", day: "dd/MM" },
          },
          grid: { color: "rgba(51, 65, 85, 0.35)" },
          ticks: {
            color: "#94a3b8",
            font: { size: 10 },
            maxTicksLimit: isLong ? 6 : 7,
            maxRotation: 0,
          },
        },
        y: {
          grid: { color: "rgba(51, 65, 85, 0.35)" },
          ticks: {
            color: "#cbd5e1",
            font: { size: 10 },
            callback: (v) => `${v}°`,
          },
        },
      },
    },
  });
  familySimpleChart._activityRuns = runs;
}

function resizeFamilySimpleChart() {
  if (familySimpleChart) familySimpleChart.resize();
}

window.renderFamilySimpleChart = renderFamilySimpleChart;
window.resizeFamilySimpleChart = resizeFamilySimpleChart;
