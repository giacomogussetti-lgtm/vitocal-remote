/**
 * Client-Side Analytics Engine for Vitocal Remote Mobile PWA.
 * Computes compressor starts, cycle durations, inverter modulation quality,
 * electrical consumption (kWh/€), and anti-frost safety margin for the last X hours.
 */

function markFrozenBlackoutSamples(samples) {
  const n = samples ? samples.length : 0;
  const flags = new Array(n).fill(false);
  for (let i = 0; i < n; i++) {
    const s = samples[i];
    if (!s) continue;
    const phase = String(s.compressor_phase || "").toLowerCase();
    if (s.viessmann_ok === false || phase === "unreachable") {
      flags[i] = true;
    }
  }
  const sig = (s) => `${s.compressor_active}|${s.compressor_phase}|${s.pdc_supply_temp_c}|${s.pdc_return_temp_c}|${s.buffer_temp_c}|${s.compressor_hours}|${s.hot_gas_temp_c}|${s.compressor_modulation_percent}`;
  let i = 0;
  while (i < n) {
    const s = samples[i];
    const isAct = s && ((s.compressor_active === 1) || ((Number(s.compressor_modulation_percent) || 0) > 0) || String(s.compressor_phase || "").toLowerCase().includes("defrost"));
    if (!isAct || s.pdc_supply_temp_c == null) {
      i++;
      continue;
    }
    const s0 = sig(s);
    const t0 = new Date(s.timestamp_utc).getTime();
    let j = i + 1;
    while (j < n && samples[j] && sig(samples[j]) === s0) j++;
    const tLast = samples[j - 1] ? new Date(samples[j - 1].timestamp_utc).getTime() : t0;
    if ((j - i) >= 5 && (tLast - t0) >= 4.5 * 60 * 1000) {
      for (let k = i + 1; k < j; k++) flags[k] = true;
    }
    i = j;
  }
  return flags;
}
window.markFrozenBlackoutSamples = markFrozenBlackoutSamples;

const ROD_L1_ARMED_MS = Date.parse("2026-12-04T16:40:00Z");

function isDhwChargingSampleJs(s) {
  if (!s) return false;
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
window.isDhwChargingSampleJs = isDhwChargingSampleJs;

// Real electricity tariff calibrated from Hera Ti Tutela Casa EE 24 - V16 bill (6 kW non-resident):
// Variable: (0.183575 energy + 0.048025 grid/system + 0.022700 excise) * 1.10 VAT = 0.27973 EUR/kWh
// Fixed: (21.93 fixed + 11.86 power 6kW) * 1.10 VAT = 37.17 EUR/month (1.222 EUR/day)
const BILL_TARIFF = {
  costPerKwh: 0.27973,
  fixedMonthlyEur: 37.17,
  fixedDailyEur: 1.222,
  offerName: "Hera Ti Tutela Casa EE 24 (6 kW non res.)",
};
window.BILL_TARIFF = BILL_TARIFF;

function _isDefrostSampleAnalytics(items, idx, blackoutFlags) {
  if (!items || idx < 0 || idx >= items.length) return false;
  if (blackoutFlags && blackoutFlags[idx]) return false;
  const s = items[idx];
  if (!s || s.viessmann_ok === false) return false;
  const phase = String(s.compressor_phase || "").toLowerCase();
  if (phase === "unreachable") return false;
  if (phase.includes("defrost")) return true;

  const mod = Number(s.compressor_modulation_percent) || 0;
  const isRunning = (s.compressor_active === 1) || (mod > 0);
  if (!isRunning) return false;
  const isDhwCur = isDhwChargingSampleJs(s);

  const lwt = s.pdc_supply_temp_c != null ? Number(s.pdc_supply_temp_c) : null;
  const ewt = s.pdc_return_temp_c != null ? Number(s.pdc_return_temp_c) : null;
  const tsuc = s.suction_gas_temp_c != null ? Number(s.suction_gas_temp_c) : null;
  const oat = s.external_temp_c != null ? Number(s.external_temp_c) : null;
  const buf = s.buffer_temp_c != null ? Number(s.buffer_temp_c) : null;
  const phg = s.hot_gas_pressure_bar != null ? Number(s.hot_gas_pressure_bar) : null;

  if (mod > 0 && !isDhwCur && lwt != null && ewt != null && lwt < 45.0 && (lwt - ewt) <= 0.5) return true;
  if (mod > 0 && isDhwCur && lwt != null && ewt != null && lwt < 45.0 && (lwt - ewt) <= 0.0) return true;
  if (tsuc != null && oat != null && (tsuc - oat) >= 8.0) return true;
  if (tsuc != null && !isDhwCur && tsuc >= 18.0) return true;
  if (phg != null && phg <= 12.0 && lwt != null && lwt >= 18.0) return true;

  const curTs = new Date(s.timestamp_utc).getTime();
  for (let p = idx - 1; p >= 0; p--) {
    if (blackoutFlags && blackoutFlags[p]) continue;
    const ps = items[p];
    if (!ps || ps.viessmann_ok === false) continue;
    const ageMs = curTs - new Date(ps.timestamp_utc).getTime();
    if (ageMs <= 0) continue;
    if (ageMs > 10.5 * 60 * 1000) break;
    if (String(ps.compressor_phase || "").toLowerCase() === "heating") {
      const isDhwPrev = isDhwChargingSampleJs(ps);
      const pLwt = ps.pdc_supply_temp_c != null ? Number(ps.pdc_supply_temp_c) : null;
      const pEwt = ps.pdc_return_temp_c != null ? Number(ps.pdc_return_temp_c) : null;
      const pBuf = ps.buffer_temp_c != null ? Number(ps.buffer_temp_c) : null;
      const pTsuc = ps.suction_gas_temp_c != null ? Number(ps.suction_gas_temp_c) : null;
      if (isDhwCur && isDhwPrev && lwt != null && buf != null && (lwt - buf) >= 6.0) {
        if (pLwt != null && pEwt != null && ewt != null && pTsuc != null && tsuc != null) {
          const dlwt = pLwt - lwt;
          const dewt = pEwt - ewt;
          const dtsuc = tsuc - pTsuc;
          if (dlwt >= 4.0 && dlwt <= 14.0 && dewt >= 3.0 && dtsuc >= 5.0) return true;
        }
        break;
      }
      if (isDhwCur || isDhwPrev) break;
      if (lwt != null && pLwt != null && (pLwt - lwt) >= 3.0) return true;
      if (buf != null && pBuf != null && tsuc != null && pTsuc != null) {
        const dbuf = pBuf - buf;
        const dtsuc = tsuc - pTsuc;
        const dlwt = (pLwt != null && lwt != null) ? (pLwt - lwt) : 0;
        if (dbuf >= 1.2 && dtsuc >= 4.0) return true;
        if (dbuf >= 1.5 && dtsuc >= 2.5 && (dlwt >= 0.8 || mod >= 70)) return true;
      }
      break;
    }
  }
  return false;
}

function detectOilRecoveryEventsJs(items, blackoutFlags, defFlags) {
  const events = [];
  if (!items || !items.length) return events;
  const tsList = items.map(s => new Date(s.timestamp_utc).getTime());
  for (let i = 0; i < items.length; i++) {
    if (blackoutFlags && blackoutFlags[i]) continue;
    if (defFlags && defFlags[i]) continue;
    const s = items[i];
    if (!s || s.viessmann_ok === false || isDhwChargingSampleJs(s)) continue;
    const phaseCur = String(s.compressor_phase || "").toLowerCase();
    const modCur = Number(s.compressor_modulation_percent) || 0;
    if (phaseCur !== "heating" && !(phaseCur === "pause" && (s.compressor_active === 1 || modCur >= 62))) continue;
    const curTs = tsList[i];

    // No defrost or off/preparing in previous 16 min
    let abortNear = false;
    for (let p = i - 1; p >= 0; p--) {
      const ageMs = curTs - tsList[p];
      if (ageMs > 16 * 60 * 1000) break;
      if (
        (defFlags && defFlags[p]) ||
        (blackoutFlags && blackoutFlags[p]) ||
        !items[p] ||
        items[p].viessmann_ok === false ||
        isDhwChargingSampleJs(items[p]) ||
        ["off", "pause", "preparing", "standby"].includes(String((items[p] && items[p].compressor_phase) || "").toLowerCase())
      ) {
        abortNear = true;
        break;
      }
    }
    if (abortNear) continue;

    let ps = null;
    for (let p = i - 1; p >= 0; p--) {
      if (blackoutFlags && blackoutFlags[p]) continue;
      const ageMs = curTs - tsList[p];
      if (ageMs <= 0) continue;
      if (ageMs > 10.5 * 60 * 1000) break;
      if (String((items[p] && items[p].compressor_phase) || "").toLowerCase() === "heating" && !isDhwChargingSampleJs(items[p])) {
        ps = items[p];
      }
      break;
    }
    if (!ps) continue;

    let nextIsDef = false;
    for (let n = i + 1; n < Math.min(items.length, i + 3); n++) {
      if ((tsList[n] - curTs) <= 11.0 * 60 * 1000 && defFlags && defFlags[n]) {
        nextIsDef = true;
        break;
      }
    }
    if (nextIsDef) continue;

    // Collect up to 2 valid subsequent heating polls within 13 min (2-poll 6-10m oil recovery plateaus: 30->74->75->30%)
    const nextMods = [];
    for (let n = i + 1; n < items.length; n++) {
      if (blackoutFlags && blackoutFlags[n]) continue;
      if ((tsList[n] - curTs) > 13.0 * 60 * 1000) break;
      const nPh = String((items[n] && items[n].compressor_phase) || "").toLowerCase();
      if (nPh === "heating") {
        nextMods.push(Number(items[n].compressor_modulation_percent) || 0);
        if (nextMods.length >= 2) break;
      } else if (["off", "pause", "standby"].includes(nPh)) {
        nextMods.push(0);
        break;
      }
    }

    const mod = Number(s.compressor_modulation_percent) || 0;
    const pmod = Number(ps.compressor_modulation_percent) || 0;
    const lwt = s.pdc_supply_temp_c != null ? Number(s.pdc_supply_temp_c) : null;
    const plwt = ps.pdc_supply_temp_c != null ? Number(ps.pdc_supply_temp_c) : null;
    const buf = s.buffer_temp_c != null ? Number(s.buffer_temp_c) : null;
    const pbuf = ps.buffer_temp_c != null ? Number(ps.buffer_temp_c) : null;
    const thg = s.hot_gas_temp_c != null ? Number(s.hot_gas_temp_c) : null;
    const pthg = ps.hot_gas_temp_c != null ? Number(ps.hot_gas_temp_c) : null;
    const phg = s.hot_gas_pressure_bar != null ? Number(s.hot_gas_pressure_bar) : null;
    const pphg = ps.hot_gas_pressure_bar != null ? Number(ps.hot_gas_pressure_bar) : null;

    let kind = null;
    const isModJump = (
      (pmod <= 60 && mod >= 68 && (mod - pmod) >= 15)
      || (pmod <= 50 && mod >= 62 && (mod - pmod) >= 18)
    );
    const dropsSoon = (nextMods.length === 0) || nextMods.some(nm => nm <= mod - 12);
    if (isModJump && dropsSoon) {
      if (lwt != null && plwt != null && (lwt - plwt) >= 0.8 && buf != null && pbuf != null && (buf - pbuf) >= -0.2) {
        if ((thg != null && pthg != null && (thg - pthg) >= 4.0) || (phg != null && pphg != null && (phg - pphg) >= 0.7)) {
          kind = (phaseCur === "pause") ? "OIL_CUTOFF" : "OIL_PEAK";
        }
      }
    }
    if (!kind && pmod <= 58 && mod <= 58 && thg != null && pthg != null && (thg - pthg) >= 8.0) {
      if (buf != null && pbuf != null && (buf - pbuf) >= 0.5 && lwt != null && plwt != null && (lwt - plwt) >= 0.5) {
        kind = "OIL_WAKE";
      }
    }
    if (kind) {
      if (events.length > 0 && (curTs - events[events.length - 1].ts) <= 15 * 60 * 1000) {
        continue;
      }
      events.push({ idx: i, ts: curTs, kind });
    }
  }
  return events;
}
window.detectOilRecoveryEventsJs = detectOilRecoveryEventsJs;

function computePeriodAnalytics(samples, hoursRequested = 24, costPerKwh = BILL_TARIFF.costPerKwh, freezeThreshold = 5.0) {
  if (!samples || samples.length === 0) {
    return getEmptyAnalytics(hoursRequested);
  }

  // 1. Filter samples within requested window (relative to latest sample)
  const valid = [];
  for (const s of samples) {
    if (!s.timestamp_utc) continue;
    const d = new Date(s.timestamp_utc);
    if (!isNaN(d.getTime())) {
      valid.push({ d, s });
    }
  }

  if (valid.length === 0) return getEmptyAnalytics(hoursRequested);
  valid.sort((a, b) => a.d - b.d);

  const latestDate = valid[valid.length - 1].d;
  const isTodayMode = (hoursRequested === "today");
  const isAllMode = (hoursRequested === 0 || hoursRequested === "all" || hoursRequested === "0");
  const numericHours = Number(hoursRequested);
  const cutoff = isTodayMode
    ? new Date(latestDate.getFullYear(), latestDate.getMonth(), latestDate.getDate(), 0, 0, 0, 0)
    : (isAllMode
      ? new Date(0)
      : new Date(latestDate.getTime() - (isNaN(numericHours) || numericHours <= 0 ? 24 : numericHours) * 60 * 60 * 1000));

  let windowItems = valid.filter(item => item.d >= cutoff).map(item => item.s);
  if (windowItems.length === 0) {
    windowItems = valid.map(item => item.s);
  }

  const firstDate = new Date(windowItems[0].timestamp_utc);
  const lastDate = new Date(windowItems[windowItems.length - 1].timestamp_utc);
  const effectiveHours = Math.max((lastDate - firstDate) / (1000 * 3600), 0.1);

  // 2. Hardware counters delta
  const startsArr = windowItems.filter(s => s.compressor_starts != null).map(s => s.compressor_starts);
  const hoursArr = windowItems.filter(s => s.compressor_hours != null).map(s => s.compressor_hours);

  const hwStartsDelta = startsArr.length > 0 ? Math.max(0, startsArr[startsArr.length - 1] - startsArr[0]) : 0;
  const hwHoursDelta = hoursArr.length > 0 ? Math.max(0, hoursArr[hoursArr.length - 1] - hoursArr[0]) : 0;

  // 3. Cycle Detection (ignoring corrupted empty polls & frozen gateway blackouts)
  const blackoutFlags = markFrozenBlackoutSamples(windowItems);
  const detectedCycles = [];
  let curCycle = [];
  let defrostEpisodes = 0;
  let defrostMinutes = 0;
  let prevDefrostTs = null;
  const isDefFlags = windowItems.map((_, idx) => _isDefrostSampleAnalytics(windowItems, idx, blackoutFlags));

  for (let idx = 0; idx < windowItems.length; idx++) {
    const s = windowItems[idx];
    if (blackoutFlags[idx]) continue;
    const viessmannCorrupted =
      s.pdc_supply_temp_c == null &&
      s.active_program == null &&
      s.compressor_modulation_percent == null;
    if (viessmannCorrupted) {
      // Do not falsely break an active cycle on a transient empty Viessmann poll
      continue;
    }
    const isActive = (s.compressor_active === 1) || ((s.compressor_modulation_percent || 0) > 0);
    const isDef = isDefFlags[idx];
    const tCur = new Date(s.timestamp_utc).getTime();
    if (isDef) {
      if (prevDefrostTs === null || (tCur - prevDefrostTs) > 10 * 60 * 1000) {
        defrostEpisodes++;
      }
      prevDefrostTs = tCur;
    }

    if (isActive) {
      curCycle.push(s);
    } else {
      if (curCycle.length > 0) {
        detectedCycles.push(summarizeCycleJs(curCycle));
        curCycle = [];
      }
    }
  }
  if (curCycle.length > 0) {
    detectedCycles.push(summarizeCycleJs(curCycle));
  }

  const detectedStarts = detectedCycles.length;
  const totalStarts = Math.max(hwStartsDelta, detectedStarts);
  const detectedHours = detectedCycles.reduce((acc, c) => acc + c.duration_minutes, 0) / 60.0;
  let totalRunHours = Math.max(hwHoursDelta, detectedHours);
  totalRunHours = Math.min(totalRunHours, effectiveHours);
  const standbyHours = Math.max(0, effectiveHours - totalRunHours);
  const dutyCyclePct = ((totalRunHours / effectiveHours) * 100).toFixed(1);

  // 4. Durations
  let durAvg = 0, durMin = 0, durMax = 0;
  if (detectedCycles.length > 0) {
    const durs = detectedCycles.map(c => c.duration_minutes);
    durAvg = (durs.reduce((a, b) => a + b, 0) / durs.length).toFixed(1);
    durMin = Math.min(...durs).toFixed(1);
    durMax = Math.max(...durs).toFixed(1);
  } else if (totalStarts > 0 && totalRunHours > 0) {
    durAvg = ((totalRunHours * 60) / totalStarts).toFixed(1);
    durMin = (durAvg * 0.8).toFixed(1);
    durMax = (durAvg * 1.2).toFixed(1);
  }

  // 5. Modulation Quality Analysis
  const activeMods = windowItems
    .filter((s, idx) => !blackoutFlags[idx] && ((s.compressor_active === 1) || ((s.compressor_modulation_percent || 0) > 0)))
    .map(s => s.compressor_modulation_percent || 0);

  const avgMod = activeMods.length > 0 ? (activeMods.reduce((a, b) => a + b, 0) / activeMods.length).toFixed(1) : 0;
  const maxMod = activeMods.length > 0 ? Math.max(...activeMods).toFixed(0) : 0;

  const lowLoadCount = activeMods.filter(m => m >= 1 && m <= 30).length;
  const midLoadCount = activeMods.filter(m => m >= 31 && m <= 60).length;
  const highLoadCount = activeMods.filter(m => m > 60).length;
  const nAct = Math.max(activeMods.length, 1);

  const lowPct = ((lowLoadCount / nAct) * 100).toFixed(0);
  const midPct = ((midLoadCount / nAct) * 100).toFixed(0);
  const highPct = ((highLoadCount / nAct) * 100).toFixed(0);

  const isShortCycling = totalStarts > 0 && (parseFloat(durAvg) < 20 || (totalStarts / effectiveHours) > 1.8);

  let score = 100;
  let verdict = "";
  let diagnosis = "";

  if (totalStarts === 0) {
    score = 100;
    verdict = "⚪ Standby / Macchina Inattiva";
    diagnosis = "Nessun avviamento del compressore nelle ultime ore. Temperatura interna sempre sopra il setpoint antigelo: zero sprechi!";
  } else if (isShortCycling) {
    score = Math.max(35, 100 - (totalStarts * 10) - (parseFloat(durAvg) < 15 ? 20 : 10));
    verdict = "⚠️ Short-Cycling Rilevato (Cicli Brevi)";
    diagnosis = `La PdC ha effettuato ${totalStarts} avviamenti di soli ${durAvg} min in media. Sui 150L di puffer, la macchina si arresta precocemente. Suggerito sincronizzare con Grundfos.`;
  } else if (parseFloat(durAvg) >= 40) {
    const defrostPenalty = Math.min(20, defrostEpisodes * 3);
    score = Math.max(55, (highPct < 20 ? 95 : (highPct < 55 ? 85 : 75)) - defrostPenalty);
    verdict = defrostEpisodes >= 4
      ? "❄️ Cicli Lunghi ma Alti Sbrinamenti (Defrost)"
      : "🌟 Modulazione Ottimale (Inverter Dolce & Continuo)";
    diagnosis = defrostEpisodes >= 4
      ? `Cicli lunghi (${durAvg} min, carico medio ${avgMod}%) ma ${defrostEpisodes} episodi di defrost che penalizzano il COP netto. Consigliato Soft-Start + Defrost Guard attivi.`
      : `Modulazione eccellente: i cicli durano in media ${durAvg} min a regime medio ${avgMod}%. Il compressore opera in zona ad alta resa energetica.`;
  } else {
    score = 75;
    verdict = "🟢 Modulazione Buona / Regolare";
    diagnosis = `Funzionamento regolare: ${totalStarts} avviamenti con durata media di ${durAvg} min. Ripartizione del carico bilanciata.`;
  }

  // 6. Trapezoidal Time-Integrated Calibrated Consumption & Daily Ledger
  const GRUNDFOS_CURVE3_MS = Date.parse("2026-12-23T14:19:00Z"); // Grundfos switched Radiante -> Curva III
  const fallbackEstimatePower = (s) => {
    const sTs = s && s.timestamp_utc ? Date.parse(s.timestamp_utc) : 0;
    const gfBaseKw = (!isNaN(sTs) && sTs >= GRUNDFOS_CURVE3_MS) ? 0.045 : 0.030;
    const gfKw = s.grundfos_pump_active === 1 ? gfBaseKw : 0.0;
    const isComp = s.compressor_active === 1 || (Number(s.compressor_modulation_percent) || 0) > 0;
    if (!isComp) return { pElecKw: 0.020 + gfKw, pThermalKw: 0, isDefrost: false };
    const isDef = String(s.compressor_phase || "").toLowerCase().includes("defrost");
    if (isDef) return { pElecKw: 1.35 + gfKw, pThermalKw: -3.5, isDefrost: true };
    const mod = Number(s.compressor_modulation_percent) || 0;
    const pCond = s.hot_gas_pressure_bar != null ? Number(s.hot_gas_pressure_bar) : 17.0;
    const pFac = Math.max(0.72, Math.min(1.25, 0.82 + 0.18 * ((pCond - 14.0) / 6.0)));
    const fanKw = 0.045 * ((Number(s.primary_pump_rotation_percent) || 0) / 100.0);
    const pEl = Math.max(0.25, -0.15 + 4.42 * (mod / 100.0) * pFac) + fanKw + gfKw;
    const eta = mod <= 55 ? 0.36 : (mod <= 75 ? 0.355 : 0.35);
    const lwt = s.pdc_supply_temp_c != null ? Number(s.pdc_supply_temp_c) : 25.0;
    const tCond = (typeof window !== "undefined" && typeof window.computeR410aCondTempC === "function" && s.hot_gas_pressure_bar != null)
      ? (window.computeR410aCondTempC(pCond) ?? (lwt + 3.0))
      : (lwt + 3.0);
    const oat = s.external_temp_c != null ? Number(s.external_temp_c) : 5.0;
    const tEvap = s.suction_gas_temp_c != null
      ? Math.min(oat - 3.5, Number(s.suction_gas_temp_c) + 1.5)
      : (oat - 6.5);
    const carnot = (tCond + 273.15) / Math.max(12.0, tCond - tEvap);
    const cop = Math.max(1.7, Math.min(5.0, carnot * eta));
    return { pElecKw: pEl, pThermalKw: (pEl - gfKw) * cop, isDefrost: false };
  };
  const pwrFn = (typeof window !== "undefined" && typeof window.estimateSamplePower === "function")
    ? window.estimateSamplePower
    : fallbackEstimatePower;

  let integElecKwh = 0;
  let integThermalNetKwh = 0;
  let dhwElecKwh = 0;
  let heatingElecKwh = 0;
  let dhwThermalKwh = 0;
  let heatingThermalKwh = 0;
  const dailyMap = new Map();

  for (let i = 0; i < windowItems.length; i++) {
    const s = windowItems[i];
    if (blackoutFlags[i]) continue;
    const tCur = new Date(s.timestamp_utc).getTime();
    let dtH = 5 / 60.0;
    if (i + 1 < windowItems.length && !blackoutFlags[i + 1]) {
      const tNext = new Date(windowItems[i + 1].timestamp_utc).getTime();
      const dtMs = Math.max(15000, Math.min(30 * 60 * 1000, tNext - tCur));
      dtH = dtMs / 3600000.0;
    } else if (i > 0 && !blackoutFlags[i - 1]) {
      const tPrev = new Date(windowItems[i - 1].timestamp_utc).getTime();
      const dtMs = Math.max(15000, Math.min(30 * 60 * 1000, tCur - tPrev));
      dtH = dtMs / 3600000.0;
    }
    const viessmannCorrupted =
      s.pdc_supply_temp_c == null &&
      s.active_program == null &&
      s.compressor_modulation_percent == null;
    const refSample = (viessmannCorrupted && i > 0 && !blackoutFlags[i - 1]) ? windowItems[i - 1] : s;
    const pwr = pwrFn(refSample);
    const dEl = pwr.pElecKw * dtH;
    const dTh = pwr.pThermalKw * dtH;
    integElecKwh += dEl;
    integThermalNetKwh += dTh;
    if (isDhwChargingSampleJs(refSample)) {
      dhwElecKwh += dEl;
      dhwThermalKwh += Math.max(0, dTh);
    } else {
      heatingElecKwh += dEl;
      heatingThermalKwh += Math.max(0, dTh);
    }
    if (pwr.isDefrost) defrostMinutes += dtH * 60.0;

    // Daily bucket (local date)
    const dObj = new Date(tCur);
    const dayKey = `${String(dObj.getDate()).padStart(2, "0")}/${String(dObj.getMonth() + 1).padStart(2, "0")}`;
    if (!dailyMap.has(dayKey)) {
      dailyMap.set(dayKey, {
        day: dayKey,
        sortTs: dObj.getTime(),
        elecKwh: 0,
        thermalNetKwh: 0,
        runMin: 0,
        defrosts: 0,
        prevDef: false,
        tinMin: Infinity,
        tinMax: -Infinity,
      });
    }
    const bucket = dailyMap.get(dayKey);
    bucket.elecKwh += dEl;
    bucket.thermalNetKwh += dTh;
    const compOn = refSample.compressor_active === 1 || (Number(refSample.compressor_modulation_percent) || 0) > 0;
    if (compOn) bucket.runMin += dtH * 60.0;
    const isDefAny = pwr.isDefrost || isDefFlags[i];
    if (isDefAny && (!bucket.lastDefTs || (tCur - bucket.lastDefTs) > 10 * 60 * 1000)) {
      bucket.defrosts++;
    }
    if (isDefAny) bucket.lastDefTs = tCur;
    if (s.indoor_temp_bticino_c != null) {
      const tin = Number(s.indoor_temp_bticino_c);
      bucket.tinMin = Math.min(bucket.tinMin, tin);
      bucket.tinMax = Math.max(bucket.tinMax, tin);
    }
  }

  // Add backup electric heatingRod energy ONLY for samples after STB reset / L1 wiring (2026-12-04T16:40Z)
  let drArmedS = 0;
  let drDhwS = 0;
  for (let i = 1; i < windowItems.length; i++) {
    if (blackoutFlags[i] || blackoutFlags[i - 1]) continue;
    const tCur = new Date(windowItems[i].timestamp_utc).getTime();
    if (tCur < ROD_L1_ARMED_MS) continue;
    const s1a = windowItems[i - 1].heating_rod_level1_s;
    const s1b = windowItems[i].heating_rod_level1_s;
    const s2a = windowItems[i - 1].heating_rod_level2_s;
    const s2b = windowItems[i].heating_rod_level2_s;
    let deltaS = 0;
    if (s1a != null && s1b != null && Number(s1b) > Number(s1a)) deltaS += (Number(s1b) - Number(s1a));
    if (s2a != null && s2b != null && Number(s2b) > Number(s2a)) deltaS += (Number(s2b) - Number(s2a));
    if (deltaS > 0) {
      drArmedS += deltaS;
      if (isDhwChargingSampleJs(windowItems[i]) || windowItems[i].dhw_onetime_charge_active) {
        drDhwS += deltaS;
      }
    }
  }
  const rodElecKwh = (drArmedS / 3600.0) * 3.0;
  const rodDhwKwh = (drDhwS / 3600.0) * 3.0;
  dhwElecKwh += rodDhwKwh;
  heatingElecKwh += Math.max(0, rodElecKwh - rodDhwKwh);
  integElecKwh += rodElecKwh;
  integThermalNetKwh += rodElecKwh;
  const oilEvents = detectOilRecoveryEventsJs(windowItems, blackoutFlags, isDefFlags);

  const totalElecKwh = parseFloat(integElecKwh.toFixed(2));
  const totalThermalNetKwh = parseFloat(Math.max(0, integThermalNetKwh).toFixed(1));
  const realNetCop = (totalElecKwh > 0.2 && totalThermalNetKwh > 0)
    ? parseFloat((totalThermalNetKwh / totalElecKwh).toFixed(2))
    : 0;
  const avgPowerKw = parseFloat((totalElecKwh / effectiveHours).toFixed(3));
  const estimatedCostEur = parseFloat((totalElecKwh * costPerKwh).toFixed(2));
  const fixedCostPeriodEur = parseFloat(((effectiveHours / 24.0) * BILL_TARIFF.fixedDailyEur).toFixed(2));
  const estimatedTotalBillEur = parseFloat((estimatedCostEur + fixedCostPeriodEur).toFixed(2));
  const projectedDailyCost = parseFloat(((totalElecKwh / effectiveHours) * 24 * costPerKwh).toFixed(2));
  const projectedDailyTotalBillEur = parseFloat((projectedDailyCost + BILL_TARIFF.fixedDailyEur).toFixed(2));
  const projectedMonthlyBillEur = parseFloat((projectedDailyCost * 30.44 + BILL_TARIFF.fixedMonthlyEur).toFixed(2));
  const rodKwhClean = parseFloat(rodElecKwh.toFixed(2));
  const elecHeatPumpKwh = parseFloat(Math.max(0, totalElecKwh - rodKwhClean).toFixed(2));
  const freeAirKwh = parseFloat(Math.max(0, totalThermalNetKwh - totalElecKwh).toFixed(1));
  const freeAirPct = totalThermalNetKwh > 0
    ? Math.max(0, Math.min(99, Math.round((freeAirKwh / totalThermalNetKwh) * 100)))
    : 0;

  // Live power telemetry (latest non-blackout sample)
  let liveSample = valid[valid.length - 1].s;
  for (let k = windowItems.length - 1; k >= 0; k--) {
    if (!blackoutFlags[k] && windowItems[k].viessmann_ok !== false) {
      liveSample = windowItems[k];
      break;
    }
  }
  const livePwr = pwrFn(liveSample);
  const liveCompOn = (liveSample.compressor_active === 1) || ((Number(liveSample.compressor_modulation_percent) || 0) > 0);
  const liveGfOn = (liveSample.grundfos_pump_active === 1);
  const liveDhw = isDhwChargingSampleJs(liveSample);
  const liveCop = (liveCompOn && livePwr.pElecKw > 0.15 && livePwr.pThermalKw > 0)
    ? parseFloat((livePwr.pThermalKw / livePwr.pElecKw).toFixed(2))
    : 0;
  const livePower = {
    pElecKw: parseFloat(Math.max(0, livePwr.pElecKw || 0).toFixed(2)),
    pThermalKw: parseFloat(Math.max(0, livePwr.pThermalKw || 0).toFixed(1)),
    liveCop,
    isRunning: liveCompOn,
    gfOn: liveGfOn,
    isDhw: liveDhw,
    isDefrost: Boolean(livePwr.isDefrost),
  };

  // Full-resolution activity runs (heating / hot water ON bands, never lost by downsampling)
  const activityRuns = [];
  const lastSampleTs = lastDate.getTime();
  const isCorruptedItem = (it) => !it || (it.pdc_supply_temp_c == null && it.active_program == null && it.compressor_modulation_percent == null);
  for (let i = 0; i < windowItems.length; i++) {
    if (blackoutFlags[i]) continue;
    const item = windowItems[i];
    if (isCorruptedItem(item) || !item.timestamp_utc) continue;
    const compOn = (item.compressor_active === 1) || ((Number(item.compressor_modulation_percent) || 0) > 0);
    if (!compOn) continue;
    const ts = new Date(item.timestamp_utc).getTime();
    if (isNaN(ts)) continue;
    const isDhw = isDhwChargingSampleJs(item);
    let endTs = ts + 5 * 60 * 1000;
    for (let j = i + 1; j < windowItems.length; j++) {
      if (blackoutFlags[j] || isCorruptedItem(windowItems[j]) || !windowItems[j].timestamp_utc) continue;
      const nextTs = new Date(windowItems[j].timestamp_utc).getTime();
      if (!isNaN(nextTs) && nextTs > ts && (nextTs - ts) <= 15 * 60 * 1000) {
        endTs = Math.max(ts + 60 * 1000, Math.min(nextTs, ts + 10 * 60 * 1000));
      }
      break;
    }
    if (ts < lastSampleTs) endTs = Math.min(endTs, lastSampleTs);
    const prevRun = activityRuns.length ? activityRuns[activityRuns.length - 1] : null;
    if (prevRun && prevRun.isDhw === isDhw && (ts - prevRun.endTs) <= 6 * 60 * 1000) {
      prevRun.endTs = Math.max(prevRun.endTs, endTs);
    } else {
      activityRuns.push({ startTs: ts, endTs, isDhw });
    }
  }

  // Simplified 3-line series (downsample smoothly to <= 240 points for long windows)
  const rawSeries = [];
  for (let i = 0; i < windowItems.length; i++) {
    const item = windowItems[i];
    if (blackoutFlags[i] || !item.timestamp_utc) continue;
    const ts = new Date(item.timestamp_utc).getTime();
    if (isNaN(ts)) continue;
    rawSeries.push({
      ts,
      tIn: item.indoor_temp_bticino_c != null ? Number(item.indoor_temp_bticino_c) : null,
      tFloor: item.buffer_temp_c != null ? Number(item.buffer_temp_c) : (item.pdc_supply_temp_c != null ? Number(item.pdc_supply_temp_c) : null),
      tOut: item.external_temp_c != null ? Number(item.external_temp_c) : null,
    });
  }
  let windowSeries = rawSeries;
  if (rawSeries.length > 240) {
    const stride = Math.ceil(rawSeries.length / 240);
    windowSeries = rawSeries.filter((_, idx) => idx % stride === 0 || idx === rawSeries.length - 1);
  }

  const dailyBreakdown = Array.from(dailyMap.values())
    .sort((a, b) => b.sortTs - a.sortTs)
    .slice(0, 7)
    .map(b => ({
      day: b.day,
      runMin: Math.round(b.runMin),
      defrosts: b.defrosts,
      elecKwh: parseFloat(b.elecKwh.toFixed(2)),
      thermalNetKwh: parseFloat(Math.max(0, b.thermalNetKwh).toFixed(1)),
      netCop: (b.elecKwh > 0.5 && b.thermalNetKwh > 0) ? parseFloat((b.thermalNetKwh / b.elecKwh).toFixed(2)) : null,
      costEur: parseFloat((b.elecKwh * costPerKwh).toFixed(2)),
      tinRange: b.tinMin < Infinity ? `${b.tinMin.toFixed(1)}–${b.tinMax.toFixed(1)}°` : "--",
    }));

  // 7. Anti-frost safety
  const inTemps = windowItems.filter(s => s.indoor_temp_bticino_c != null).map(s => s.indoor_temp_bticino_c);
  const bufTemps = windowItems.filter(s => s.buffer_temp_c != null).map(s => s.buffer_temp_c);
  const outTemps = windowItems.filter(s => s.external_temp_c != null).map(s => s.external_temp_c);

  const minIndoor = inTemps.length > 0 ? Math.min(...inTemps) : 7.8;
  const minBuffer = bufTemps.length > 0 ? Math.min(...bufTemps) : 13.0;
  const minOutdoor = outTemps.length > 0 ? Math.min(...outTemps) : 4.0;
  const safetyMargin = parseFloat((minIndoor - freezeThreshold).toFixed(1));

  let safetyStatus = "safe";
  let safetyVerdict = "";
  let safetyAdvice = "";

  if (safetyMargin >= 2.0) {
    safetyStatus = "safe";
    safetyVerdict = `🛡️ CASA AL SICURO DAL GELO (Margine +${safetyMargin} °C)`;
    safetyAdvice = `Minima interna: ${minIndoor.toFixed(1)} °C. Spesa proiettata a regime: ${projectedDailyCost} €/giorno. Nessun consumo superfluo: sicurezza garantita al costo minimo.`;
  } else if (safetyMargin >= 0.5) {
    safetyStatus = "caution";
    safetyVerdict = `⚠️ MARGINE GELO RIDOTTO (+${safetyMargin} °C)`;
    safetyAdvice = `Minima interna: ${minIndoor.toFixed(1)} °C, vicina alla soglia di guardia (${freezeThreshold} °C).`;
  } else {
    safetyStatus = "danger";
    safetyVerdict = `🚨 RISCHIO GELO ATTIVO!`;
    safetyAdvice = `ALLERTA: Temperatura interna a ${minIndoor.toFixed(1)} °C. Attivare il riscaldamento!`;
  }

  return {
    hoursRequested,
    effectiveHours: effectiveHours.toFixed(1),
    samplesCount: windowItems.length,
    totalStarts,
    totalRunHours: totalRunHours.toFixed(2),
    standbyHours: standbyHours.toFixed(2),
    dutyCyclePct,
    durAvg,
    durMin,
    durMax,
    avgMod,
    maxMod,
    lowPct,
    midPct,
    highPct,
    isShortCycling,
    score,
    verdict,
    diagnosis,
    totalElecKwh,
    totalThermalNetKwh,
    realNetCop,
    defrostEpisodes,
    defrostMinutes: Math.round(defrostMinutes),
    oilRecoveries: oilEvents.length,
    rodElecKwh: rodKwhClean,
    elecHeatPumpKwh,
    freeAirKwh,
    freeAirPct,
    dhwElecKwh: parseFloat(dhwElecKwh.toFixed(2)),
    heatingElecKwh: parseFloat(heatingElecKwh.toFixed(2)),
    livePower,
    activityRuns,
    windowSeries,
    dailyBreakdown,
    avgPowerKw,
    estimatedCostEur,
    fixedCostPeriodEur,
    estimatedTotalBillEur,
    projectedDailyCost,
    projectedDailyTotalBillEur,
    projectedMonthlyBillEur,
    billTariff: BILL_TARIFF,
    minIndoor: minIndoor.toFixed(1),
    minBuffer: minBuffer.toFixed(1),
    minOutdoor: minOutdoor.toFixed(1),
    safetyMargin,
    safetyStatus,
    safetyVerdict,
    safetyAdvice,
    cycles: detectedCycles,
  };
}

function summarizeCycleJs(cycleSamples) {
  const t0 = new Date(cycleSamples[0].timestamp_utc);
  const t1 = new Date(cycleSamples[cycleSamples.length - 1].timestamp_utc);
  let dur = Math.max((t1 - t0) / (1000 * 60), 5.0);
  const mods = cycleSamples.map(s => s.compressor_modulation_percent || 0);

  return {
    start: cycleSamples[0].timestamp_utc,
    end: cycleSamples[cycleSamples.length - 1].timestamp_utc,
    duration_minutes: parseFloat(dur.toFixed(1)),
    avg_modulation: mods.length > 0 ? (mods.reduce((a, b) => a + b, 0) / mods.length).toFixed(1) : 0,
    max_modulation: mods.length > 0 ? Math.max(...mods).toFixed(0) : 0,
  };
}

function getEmptyAnalytics(hours) {
  return {
    hoursRequested: hours, effectiveHours: "0", samplesCount: 0,
    totalStarts: 0, totalRunHours: "0", standbyHours: "0", dutyCyclePct: "0",
    durAvg: "0", durMin: "0", durMax: "0", avgMod: "0", maxMod: "0",
    lowPct: "0", midPct: "0", highPct: "0", isShortCycling: false,
    score: 100, verdict: "In attesa di dati...", diagnosis: "Nessun dato registrato nel periodo.",
    totalElecKwh: 0, totalThermalNetKwh: 0, realNetCop: 0, defrostEpisodes: 0, defrostMinutes: 0, oilRecoveries: 0,
    rodElecKwh: 0, elecHeatPumpKwh: 0, freeAirKwh: 0, freeAirPct: 0, dhwElecKwh: 0, heatingElecKwh: 0,
    livePower: { pElecKw: 0, pThermalKw: 0, liveCop: 0, isRunning: false, gfOn: false, isDhw: false, isDefrost: false },
    activityRuns: [],
    windowSeries: [], dailyBreakdown: [],
    avgPowerKw: 0, estimatedCostEur: 0, fixedCostPeriodEur: 0, estimatedTotalBillEur: 0,
    projectedDailyCost: 0, projectedDailyTotalBillEur: BILL_TARIFF.fixedDailyEur,
    projectedMonthlyBillEur: BILL_TARIFF.fixedMonthlyEur, billTariff: BILL_TARIFF,
    minIndoor: "--", minBuffer: "--", minOutdoor: "--", safetyMargin: 0,
    safetyStatus: "safe", safetyVerdict: "Dati insufficienti", safetyAdvice: "", cycles: []
  };
}
window.computePeriodAnalytics = computePeriodAnalytics;
