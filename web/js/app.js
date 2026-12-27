/**
 * Vitocal Remote - Mobile App Controller
 * Manages GitHub Sync, Direct API requests, PWA lifecycle, and UI navigation.
 */

const APP_VERSION = "v72";
window.APP_VERSION = APP_VERSION;

const BOOT_TIPS = [
  { cat: "⚡ PILLOLA CONSUMI", text: "Ogni grado in meno a casa vuota conta: scendere da 16 °C a 10–12 °C taglia i consumi del 35–50% grazie al salto termico ridotto." },
  { cat: "💶 BOLLETTA HERA", text: "Tariffa reale Hera (6 kW non res.): 0,280 €/kWh variabile (energia + rete + accisa + IVA 10%) più 37,17 €/mese di quote fisse (1,22 €/g)." },
  { cat: "🔥 MODULAZIONE CONTINUA", text: "A casa abitata (18–21 °C), la modulazione continua dolce al 30–45% (o una leggera riduzione notturna di 1–1,5 °C) evita riaccensioni pesanti all'88%." },
  { cat: "🎛️ TERMOSTATO A MURO", text: "Non modificare la temperatura dal BTicino in corridoio: serve solo come relè della pompa Grundfos. Cambia sempre i gradi da questa app!" },
  { cat: "☀️ PAUSA SOLARE", text: "Quando il sole scalda la casa oltre il target (+0,5 °C), l'Autopilota ferma PdC e Grundfos conservando il calore nel puffer da 150 L." },
  { cat: "🌙 RIDUZIONE NOTTURNA AUTOMATICA", text: "Con «✨ Automatica» (22:30–06:30) la pompa riposa di notte, sospende i rabbocchi ACS a vuoto e anticipa dolcemente (fino alle 05:00) per casa calda alle 08:00." },
  { cat: "🚿 ACQUA CALDA (ACS)", text: "Tra le 15:00 e le 16:30 «ACS Pre-Sera» può pre-caricare il bollitore di +2 °C con aria esterna più calda per risparmiare prima delle docce." },
  { cat: "🛡️ SICUREZZA 6,5 kW", text: "La resistenza elettrica (L1) è abilitata solo di notte (22:20–05:50) in Silent Mode per non superare mai il limite carichi Gewiss da 6,5 kW." },
  { cat: "📊 GRAFICI INTERATTIVI", text: "Nella scheda Grafici puoi attivare «Setpoint Casa Richiesto», COP istantaneo e vedere i marker automatici di Defrost e Recupero Olio." },
  { cat: "❄️ ANTIGELO CASA VUOTA", text: "Quando la casa resta vuota per giorni, usa la modalità «Casa Vuota (Antigelo)»: scalda solo nelle ore più calde (11:00–17:00) al massimo COP." },
  { cat: "🛢️ RECUPERO OLIO", text: "Ogni ~4 ore di marcia dolce al 30%, la Vitocal fa uno spunto breve (6–10 min al 74%) per riportare l'olio al compressore: è del tutto normale!" },
  { cat: "🔄 AGGIORNAMENTO APP", text: "In Impostazioni trovi il tasto «↻ Forza aggiornamento» per svuotare subito la cache e avere sempre l'ultima versione SCADA installata." },
];

const APP_CONFIG = {
  defaultRepo: "giacomogussetti-lgtm/vitocal-remote",
  pollIntervalSec: 120, // Check for new GitHub data every 2 minutes
};

// Application State
const state = {
  repo: localStorage.getItem("vitocal_repo") || APP_CONFIG.defaultRepo,
  githubToken: localStorage.getItem("vitocal_token") || "",
  samples: [],
  latestSample: null,
  isSyncing: false,
  autoPollTimer: null,
  lastSyncTime: null,
  lastTelemetrySha: null,
  activeSyncController: null,
  syncStartedAt: 0,
  notifyOnSyncDone: false,
  lastResumeSyncAt: 0,
  dirtyTabs: { charts: false, analytics: false, synoptic: false, sonde: false },
  backendConnected: false,
  analyticsHours: "today",
};

function isTabActive(tabId) {
  const el = document.getElementById(tabId);
  return Boolean(el && el.classList.contains("active"));
}

async function fetchWithTimeout(url, options = {}, timeoutMs = 15000, parentSignal = null) {
  const controller = new AbortController();
  let timedOut = false;
  const onParentAbort = () => controller.abort();
  if (parentSignal) {
    if (parentSignal.aborted) {
      controller.abort();
    } else {
      parentSignal.addEventListener("abort", onParentAbort, { once: true });
    }
  }
  const timer = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);
  try {
    return await fetch(url, { ...options, signal: controller.signal });
  } catch (err) {
    if (timedOut) {
      const timeoutErr = new Error(`Timeout dopo ${Math.round(timeoutMs / 1000)}s`);
      timeoutErr.name = "AbortError";
      throw timeoutErr;
    }
    throw err;
  } finally {
    clearTimeout(timer);
    if (parentSignal) {
      parentSignal.removeEventListener("abort", onParentAbort);
    }
  }
}
window.fetchWithTimeout = fetchWithTimeout;

function initAntiPinchZoom() {
  const isInsideChartCanvas = (target) => Boolean(target && target.closest && target.closest("#telemetryChartCanvas"));
  document.addEventListener("touchstart", (e) => {
    if (e.touches && e.touches.length > 1 && !isInsideChartCanvas(e.target)) {
      e.preventDefault();
    }
  }, { passive: false });
  document.addEventListener("touchmove", (e) => {
    if (e.touches && e.touches.length > 1 && !isInsideChartCanvas(e.target)) {
      e.preventDefault();
    }
  }, { passive: false });
  document.addEventListener("gesturestart", (e) => {
    if (!isInsideChartCanvas(e.target)) e.preventDefault();
  }, { passive: false });
  document.addEventListener("gesturechange", (e) => {
    if (!isInsideChartCanvas(e.target)) e.preventDefault();
  }, { passive: false });
}

function initResumeAutoSync() {
  const triggerResumeSync = () => {
    const now = Date.now();
    if (now - state.lastResumeSyncAt < 5000) return;
    state.lastResumeSyncAt = now;
    const isStale = !state.lastSyncTime || (now - state.lastSyncTime.getTime()) >= 15000 || state.samples.length === 0;
    if (isStale) {
      syncWithGitHub(false);
    }
    startAutoPoll();
  };
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") {
      checkPwaSwUpdate();
      triggerResumeSync();
    }
  });
  window.addEventListener("pageshow", (e) => {
    if (e && e.persisted) triggerResumeSync();
  });
  window.addEventListener("online", () => {
    syncWithGitHub(false);
  });
}

// DOM Initialization
document.addEventListener("DOMContentLoaded", () => {
  initBootSplash();
  initAntiPinchZoom();
  initPWA();
  initResumeAutoSync();
  initAppVersionUI();
  initNavigation();
  initSettingsForm();
  initActionButtons();
  initAnalyticsListeners();
  if (typeof initChartControls === "function") {
    initChartControls();
  }
  if (typeof initCommandsUI === "function") {
    initCommandsUI();
  }
  if (typeof initHelpSystem === "function") {
    initHelpSystem();
  }
  initLandscapeChromeToggle();
  initSettingsModal();
  if (typeof initInviteAndOnboarding === "function") {
    initInviteAndOnboarding();
  }

  // Initial Sync
  loadCachedSamples();
  checkBackendConnection().then(() => {
    if (typeof updateCommandsTransportUI === "function") updateCommandsTransportUI();
    if (typeof refreshHomeSetupBanners === "function") refreshHomeSetupBanners();
    syncWithGitHub(false);
  });

  // Start Auto-Polling
  startAutoPoll();
});

function initBootSplash() {
  const splash = document.getElementById("appBootSplash");
  if (!splash) return;
  const skipTechnical = sessionStorage.getItem("vitocal_skip_boot") === "1";
  if (skipTechnical) {
    try { sessionStorage.removeItem("vitocal_skip_boot"); } catch (e) {}
  }
  const hasInvite = window.location.hash && window.location.hash.includes("invite=");
  if (skipTechnical || hasInvite) {
    splash.remove();
    return;
  }
  // Pick a rotating energy/usage tip pill for this boot
  const catEl = document.getElementById("appBootTipCategory");
  const txtEl = document.getElementById("appBootTipText");
  if (catEl && txtEl && BOOT_TIPS.length > 0) {
    let tipIdx = Math.floor(Math.random() * BOOT_TIPS.length);
    try {
      const prevIdx = parseInt(localStorage.getItem("vitocal_last_boot_tip") || "-1", 10);
      if (!isNaN(prevIdx) && prevIdx >= 0) {
        tipIdx = (prevIdx + 1) % BOOT_TIPS.length;
      }
      localStorage.setItem("vitocal_last_boot_tip", String(tipIdx));
    } catch (e) {}
    const tip = BOOT_TIPS[tipIdx];
    catEl.textContent = tip.cat;
    txtEl.textContent = tip.text;
  }

  let dismissed = false;
  const dismiss = () => {
    if (dismissed) return;
    dismissed = true;
    splash.classList.add("is-hidden");
    setTimeout(() => splash.remove(), 450);
  };
  splash.addEventListener("click", dismiss);
  setTimeout(dismiss, 2550);
}

// PWA Service Worker Registration
function initPWA() {
  if ("serviceWorker" in navigator) {
    // Auto-reload once when a newly deployed Service Worker takes control
    // (only if a previous controller existed, so first-time visits never double-reload).
    const hadController = Boolean(navigator.serviceWorker.controller);
    let reloadedForSw = false;
    navigator.serviceWorker.addEventListener("controllerchange", () => {
      if (!hadController || reloadedForSw) return;
      reloadedForSw = true;
      try { sessionStorage.setItem("vitocal_skip_boot", "1"); } catch (e) {}
      window.location.reload();
    });
    navigator.serviceWorker.register("./sw.js")
      .then(reg => {
        console.log("Service Worker registrato con successo:", reg.scope);
        try { reg.update(); } catch (e) {}
      })
      .catch(err => console.warn("Registrazione Service Worker fallita:", err));
  }
}

function checkPwaSwUpdate() {
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.getRegistration()
      .then(reg => { if (reg) reg.update(); })
      .catch(() => {});
  }
}

function initAppVersionUI() {
  const headerBadge = document.getElementById("appVersionBadge");
  if (headerBadge) {
    headerBadge.textContent = APP_VERSION;
    headerBadge.title = `Versione app installata (${APP_VERSION})`;
  }
  const settingsBadge = document.getElementById("settingsAppVersionBadge");
  if (settingsBadge) {
    settingsBadge.textContent = APP_VERSION;
  }
  const forceBtn = document.getElementById("btnForcePwaReload");
  if (forceBtn && forceBtn.dataset.bound !== "1") {
    forceBtn.dataset.bound = "1";
    forceBtn.addEventListener("click", () => {
      forcePwaHardRefresh();
    });
  }
}

async function forcePwaHardRefresh() {
  if (typeof showToast === "function") {
    showToast("🔄 Controllo e ricarica versione app...", "info");
  }
  try {
    if ("serviceWorker" in navigator) {
      const regs = await navigator.serviceWorker.getRegistrations();
      await Promise.all(regs.map(reg => reg.update().catch(() => {})));
    }
    if (typeof caches !== "undefined" && caches && typeof caches.keys === "function") {
      const keys = await caches.keys();
      await Promise.all(keys.map(k => caches.delete(k).catch(() => {})));
    }
  } catch (e) {}
  try { sessionStorage.setItem("vitocal_skip_boot", "1"); } catch (e) {}
  window.location.reload();
}
window.forcePwaHardRefresh = forcePwaHardRefresh;

// Navigation between tabs
function initNavigation() {
  const navItems = document.querySelectorAll(".nav-item");
  const tabContents = document.querySelectorAll(".tab-content");

  navItems.forEach(item => {
    item.addEventListener("click", () => {
      const tabId = item.dataset.tab;
      navItems.forEach(n => n.classList.remove("active"));
      tabContents.forEach(t => t.classList.remove("active"));

      item.classList.add("active");
      const targetTab = document.getElementById(tabId);
      if (targetTab) {
        targetTab.classList.add("active");
        if (document.body.classList.contains("landscape-chrome-open")) {
          document.body.classList.remove("landscape-chrome-open");
          const fab = document.getElementById("btnLandscapeNavToggle");
          if (fab) fab.textContent = "☰";
        }
        if (tabId === "tab-charts") {
          setTimeout(() => {
            if (state.dirtyTabs.charts || typeof telemetryChart === "undefined" || !telemetryChart) {
              updateChartData(state.samples);
              state.dirtyTabs.charts = false;
            }
            if (typeof telemetryChart !== "undefined" && telemetryChart) telemetryChart.resize();
          }, 50);
        } else if (tabId === "tab-analytics") {
          updateAnalyticsUI(state.analyticsHours);
          state.dirtyTabs.analytics = false;
          setTimeout(() => {
            if (typeof resizeFamilySimpleChart === "function") resizeFamilySimpleChart();
          }, 60);
        } else if (tabId === "tab-commands") {
          if (typeof updateCommandsTransportUI === "function") updateCommandsTransportUI();
          if (typeof refreshLastCommandReceipt === "function") refreshLastCommandReceipt();
          if (typeof refreshAutopilotStatus === "function") refreshAutopilotStatus();
          if (typeof renderApiQuotaMonitor === "function") renderApiQuotaMonitor();
        } else if (tabId === "tab-synoptic" && state.latestSample) {
          const apSt = (typeof cmdState !== "undefined" && cmdState.lastAutopilotState) ? cmdState.lastAutopilotState : null;
          const displaySample = resolveLiveDisplaySample(state.samples, apSt).sample || state.latestSample;
          renderSynoptic(displaySample);
          updateSynopticQuickCards(displaySample);
          state.dirtyTabs.synoptic = false;
        } else if (tabId === "tab-sonde" && state.latestSample) {
          const sondeContainer = document.getElementById("sondeCardsContainer");
          if (state.dirtyTabs.sonde || !sondeContainer || !sondeContainer.children.length) {
            const apSt = (typeof cmdState !== "undefined" && cmdState.lastAutopilotState) ? cmdState.lastAutopilotState : null;
            const displaySample = resolveLiveDisplaySample(state.samples, apSt).sample || state.latestSample;
            renderDetailedSondeList(displaySample);
            state.dirtyTabs.sonde = false;
          }
        } else if (tabId === "tab-home") {
          if (typeof renderHomeTab === "function") renderHomeTab();
        }
      }
    });
  });

  // Chart timeframe filter buttons (strictly scoped to chart tab)
  document.querySelectorAll("#chartTimeframeButtons .btn-filter").forEach(btn => {
    btn.addEventListener("click", () => {
      const hours = parseInt(btn.dataset.hours, 10);
      setChartTimeframe(hours);
    });
  });
}

function initLandscapeChromeToggle() {
  const fab = document.getElementById("btnLandscapeNavToggle");
  if (fab && fab.dataset.bound !== "1") {
    fab.dataset.bound = "1";
    fab.addEventListener("click", () => {
      const isOpen = document.body.classList.toggle("landscape-chrome-open");
      fab.textContent = isOpen ? "✕" : "☰";
    });
  }

  let resizeTimer = null;
  const handleLayoutChange = () => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => {
      if (document.body.classList.contains("landscape-chrome-open") && window.innerHeight > 540) {
        document.body.classList.remove("landscape-chrome-open");
        if (fab) fab.textContent = "☰";
      }
      if (typeof telemetryChart !== "undefined" && telemetryChart) {
        telemetryChart.resize();
      }
    }, 150);
  };
  window.addEventListener("resize", handleLayoutChange);
  window.addEventListener("orientationchange", handleLayoutChange);
}

// Action Buttons
function initActionButtons() {
  // Header Quick Refresh
  const btnHeaderRefresh = document.getElementById("btnHeaderRefresh");
  if (btnHeaderRefresh) {
    btnHeaderRefresh.addEventListener("click", () => syncWithGitHub(true));
  }

  // Settings Tab Sync Buttons
  const btnSyncGithub = document.getElementById("btnSyncGithub");
  if (btnSyncGithub) {
    btnSyncGithub.addEventListener("click", () => syncWithGitHub(true));
  }

  const btnTriggerAction = document.getElementById("btnTriggerAction");
  if (btnTriggerAction) {
    btnTriggerAction.addEventListener("click", triggerGitHubWorkflow);
  }

  const btnDirectApi = document.getElementById("btnDirectApi");
  if (btnDirectApi) {
    btnDirectApi.addEventListener("click", refreshDirectApi);
  }
}

// Analytics Listeners (Oggi / 24h / 48h / 7gg / 30gg / Tutto / Custom Hours)
function setAnalyticsTimeframe(hours) {
  state.analyticsHours = hours;
  const containers = [
    document.getElementById("analyticsFilterButtons"),
    document.getElementById("familyChartTimeframeButtons"),
  ];
  const rawMatch = (hours === "today" || hours === "all") ? String(hours) : String(hours);
  containers.forEach(c => {
    if (!c) return;
    c.querySelectorAll(".btn-filter").forEach(btn => {
      const r = btn.dataset.hours;
      const match = (r === rawMatch) || (typeof hours === "number" && !isNaN(parseFloat(r)) && parseFloat(r) === hours);
      btn.classList.toggle("active", Boolean(match));
    });
  });
  const customInput = document.getElementById("customAnalyticsHours");
  if (customInput && typeof hours === "number" && hours > 0) customInput.value = hours;
  updateAnalyticsUI(hours);
}

function initAnalyticsListeners() {
  [
    document.getElementById("analyticsFilterButtons"),
    document.getElementById("familyChartTimeframeButtons"),
  ].forEach(container => {
    if (!container) return;
    container.querySelectorAll(".btn-filter").forEach(btn => {
      if (btn.dataset.bound === "1") return;
      btn.dataset.bound = "1";
      btn.addEventListener("click", () => {
        const raw = btn.dataset.hours;
        const hours = (raw === "today" || raw === "all") ? raw : parseFloat(raw);
        setAnalyticsTimeframe(hours);
      });
    });
  });

  const btnApplyCustom = document.getElementById("btnApplyCustomHours");
  if (btnApplyCustom) {
    btnApplyCustom.addEventListener("click", () => {
      const customInput = document.getElementById("customAnalyticsHours");
      if (customInput) {
        const val = parseFloat(customInput.value);
        if (!isNaN(val) && val > 0) {
          setAnalyticsTimeframe(val);
          showToast(`Statistiche calcolate per le ultime ${val} ore.`);
        }
      }
    });
  }
}

function setSemiGauge(arcId, pct, strokeColor) {
  const arc = document.getElementById(arcId);
  if (!arc) return;
  const clamped = Math.max(0, Math.min(100, Number(pct) || 0));
  arc.style.strokeDashoffset = String((100 - clamped).toFixed(1));
  if (strokeColor) arc.style.stroke = strokeColor;
}

function updateAnalyticsUI(hours) {
  if (typeof computePeriodAnalytics !== "function") return;
  const res = computePeriodAnalytics(state.samples, hours);

  // Effective period info
  const span = document.getElementById("analyticsEffectiveSpan");
  if (span) span.textContent = `Analisi su ${res.effectiveHours}h (${res.samplesCount} campioni)`;

  // Anti-frost Safety Banner
  const safetyBanner = document.getElementById("safetyBanner");
  const verdictText = document.getElementById("safetyVerdictText");
  const marginBadge = document.getElementById("safetyMarginBadge");
  const adviceText = document.getElementById("safetyAdviceText");

  if (verdictText) verdictText.textContent = res.safetyVerdict;
  if (marginBadge) marginBadge.textContent = `+${res.safetyMargin} °C`;
  if (adviceText) adviceText.textContent = res.safetyAdvice;

  if (safetyBanner) {
    safetyBanner.className = `pump-banner ${res.safetyStatus === 'safe' ? 'active' : (res.safetyStatus === 'caution' ? 'inactive' : 'danger')}`;
    if (res.safetyStatus === 'safe') {
      safetyBanner.style.backgroundColor = "rgba(16, 185, 129, 0.15)";
      safetyBanner.style.borderColor = "rgba(16, 185, 129, 0.4)";
    } else if (res.safetyStatus === 'caution') {
      safetyBanner.style.backgroundColor = "rgba(245, 158, 11, 0.15)";
      safetyBanner.style.borderColor = "rgba(245, 158, 11, 0.4)";
    } else {
      safetyBanner.style.backgroundColor = "rgba(239, 68, 68, 0.2)";
      safetyBanner.style.borderColor = "rgba(239, 68, 68, 0.5)";
    }
  }

  // Starts & Cycle Durations KPIs
  const elStarts = document.getElementById("kpiStarts");
  const elDuty = document.getElementById("kpiDutyCycle");
  const elDurAvg = document.getElementById("kpiDurAvg");
  const elDurMinMax = document.getElementById("kpiDurMinMax");
  const elRunHours = document.getElementById("kpiRunHours");
  const elStandbyHours = document.getElementById("kpiStandbyHours");
  const elCostEur = document.getElementById("kpiCostEur");
  const elDailyProj = document.getElementById("kpiDailyProjected");
  const elElecKwh = document.getElementById("kpiElecKwh");
  const elAvgKw = document.getElementById("kpiAvgKw");
  const elThermalNet = document.getElementById("kpiThermalNetKwh");
  const elRealCop = document.getElementById("kpiRealNetCop");
  const elDefSum = document.getElementById("kpiDefrostSummary");
  const elLedger = document.getElementById("dailyConsumptionLedger");

  if (elStarts) elStarts.textContent = res.totalStarts;
  if (elDuty) elDuty.textContent = `Duty Cycle: ${res.dutyCyclePct}%`;
  if (elDurAvg) elDurAvg.innerHTML = `${res.durAvg} <small style="font-size: 0.8rem;">min</small>`;
  if (elDurMinMax) elDurMinMax.textContent = `Min: ${res.durMin}m | Max: ${res.durMax}m`;
  if (elRunHours) elRunHours.innerHTML = `${res.totalRunHours} <small style="font-size: 0.8rem;">h</small>`;
  if (elStandbyHours) elStandbyHours.textContent = `Standby: ${res.standbyHours}h`;
  if (elCostEur) elCostEur.innerHTML = `${res.estimatedCostEur.toFixed(2)} <small style="font-size: 0.8rem;">€ var</small>`;
  if (elDailyProj) {
    const totDaily = res.projectedDailyTotalBillEur != null ? res.projectedDailyTotalBillEur.toFixed(2) : (res.projectedDailyCost + 1.22).toFixed(2);
    elDailyProj.textContent = `${res.projectedDailyCost.toFixed(2)} €/g var · ${totDaily} €/g bolletta (0,28€/kWh + 37,17€/m)`;
  }
  if (elElecKwh) elElecKwh.innerHTML = `${res.totalElecKwh} <small>kWhₑ</small>`;
  if (elThermalNet) elThermalNet.innerHTML = `${res.totalThermalNetKwh != null ? res.totalThermalNetKwh : "--"} <small>kWhₜ</small>`;
  if (elRealCop) {
    const copTxt = res.realNetCop > 0 ? res.realNetCop.toFixed(2) : "--";
    elRealCop.innerHTML = `COP netto: <strong>${copTxt}</strong> · P media: <span id="kpiAvgKw">${res.avgPowerKw}</span> kW`;
  } else if (elAvgKw) {
    elAvgKw.innerHTML = `${res.avgPowerKw} <small>kW</small>`;
  }
  if (elDefSum) {
    const rodNote = res.rodElecKwh > 0 ? ` · Resist. ${res.rodElecKwh} kWh` : " · Resist. 0 kWh";
    elDefSum.textContent = `Defrost: ${res.defrostEpisodes || 0} (${res.defrostMinutes || 0}m)${rodNote}`;
  }
  if (elLedger) {
    const rows = Array.isArray(res.dailyBreakdown) ? res.dailyBreakdown : [];
    if (rows.length > 0) {
      elLedger.innerHTML = `
        <div style="font-size:0.7rem; color:#94a3b8; font-weight:700; margin-bottom:4px;">📅 REGISTRO GIORNALIERO (EL. / RESA NETTA / COP / DEFROST):</div>
        <div style="display:flex; flex-direction:column; gap:4px;">
          ${rows.map(r => `
            <div style="display:flex; justify-content:space-between; align-items:center; background:rgba(15,23,42,0.7); border:1px solid #334155; border-radius:6px; padding:5px 8px; gap:6px; flex-wrap:wrap;">
              <strong>${r.day}</strong>
              <span>🔥 ${r.runMin}m${r.defrosts > 0 ? ` · ❄️${r.defrosts}` : ""}</span>
              <span style="color:#facc15;">⚡ ${r.elecKwh.toFixed(1)} kWhₑ (${r.costEur.toFixed(2)}€)</span>
              <span style="color:#10b981;">🔆 ${r.thermalNetKwh.toFixed(1)} kWhₜ${r.netCop ? ` · COP ${r.netCop.toFixed(2)}` : ""}</span>
              <span style="color:#94a3b8;">🏠 ${r.tinRange}</span>
            </div>
          `).join("")}
        </div>
      `;
    } else {
      elLedger.innerHTML = "";
    }
  }

  // Modulation Quality
  const modScoreBadge = document.getElementById("modScoreBadge");
  const modVerdict = document.getElementById("modVerdictText");
  const modDiag = document.getElementById("modDiagnosisText");

  if (modScoreBadge) {
    modScoreBadge.textContent = `Score ${res.score}/100`;
    modScoreBadge.style.color = res.score >= 80 ? "#10b981" : (res.score >= 50 ? "#facc15" : "#f87171");
  }
  if (modVerdict) modVerdict.textContent = res.verdict;
  if (modDiag) modDiag.textContent = res.diagnosis;

  // Load Distribution Bars
  const barLow = document.getElementById("barLowLoad");
  const barMid = document.getElementById("barMidLoad");
  const barHigh = document.getElementById("barHighLoad");
  const txtLow = document.getElementById("txtLowLoad");
  const txtMid = document.getElementById("txtMidLoad");
  const txtHigh = document.getElementById("txtHighLoad");

  if (barLow) barLow.style.width = `${res.lowPct}%`;
  if (barMid) barMid.style.width = `${res.midPct}%`;
  if (barHigh) barHigh.style.width = `${res.highPct}%`;

  if (txtLow) txtLow.textContent = `${res.lowPct}%`;
  if (txtMid) txtMid.textContent = `${res.midPct}%`;
  if (txtHigh) txtHigh.textContent = `${res.highPct}%`;

  // === FAMILY-FRIENDLY ENERGIA DASHBOARD ===
  // A. 3 Semi-Circular Live Gauges
  const live = res.livePower || { pElecKw: 0, pThermalKw: 0, liveCop: 0, isRunning: false, gfOn: false, isDhw: false, isDefrost: false };
  const elecPct = Math.min(100, (live.pElecKw / 5.0) * 100);
  const elecColor = !live.isRunning ? "#10b981" : (live.pElecKw >= 3.2 ? "#ef4444" : (live.pElecKw >= 1.8 ? "#f59e0b" : "#10b981"));
  setSemiGauge("gaugeElecArc", Math.max(live.isRunning ? 8 : 3, elecPct), elecColor);
  const elGElecVal = document.getElementById("gaugeElecVal");
  const elGElecSub = document.getElementById("gaugeElecSub");
  if (elGElecVal) elGElecVal.textContent = `${live.pElecKw.toFixed(2)} kW`;
  if (elGElecSub) {
    elGElecSub.textContent = !live.isRunning
      ? (live.gfOn ? "Solo pompa pavimenti" : "Motore in pausa")
      : (live.pElecKw >= 3.2 ? "Consumo alto" : (live.pElecKw >= 1.8 ? "Consumo medio" : "Consumo leggero"));
  }

  const thKw = Math.max(0, live.pThermalKw);
  const thPct = Math.min(100, (thKw / 10.0) * 100);
  setSemiGauge("gaugeThermalArc", live.isRunning ? Math.max(8, thPct) : 0, live.isDhw ? "#06b6d4" : "#f97316");
  const elGThVal = document.getElementById("gaugeThermalVal");
  const elGThSub = document.getElementById("gaugeThermalSub");
  if (elGThVal) elGThVal.textContent = `${thKw.toFixed(1)} kW`;
  if (elGThSub) {
    elGThSub.textContent = !live.isRunning
      ? "In attesa"
      : (live.isDefrost ? "Sbrinamento breve" : (live.isDhw ? "Scalda acqua docce" : "Scalda casa"));
  }

  const copVal = live.liveCop > 0 ? live.liveCop : (res.realNetCop > 0 ? res.realNetCop : 0);
  const copPct = copVal > 0 ? Math.max(8, Math.min(100, ((copVal - 1.0) / 4.0) * 100)) : 0;
  const copColor = copVal >= 3.2 ? "#10b981" : (copVal >= 2.4 ? "#f59e0b" : "#f87171");
  setSemiGauge("gaugeCopArc", live.isRunning ? copPct : 0, copColor);
  const elGCopVal = document.getElementById("gaugeCopVal");
  const elGCopSub = document.getElementById("gaugeCopSub");
  if (elGCopVal) elGCopVal.textContent = live.isRunning && live.liveCop > 0 ? `${live.liveCop.toFixed(1)}×` : (res.realNetCop > 0 ? `${res.realNetCop.toFixed(1)}×` : "--");
  if (elGCopSub) {
    if (live.isRunning && live.liveCop > 0) {
      elGCopSub.textContent = `1 kWh → ${live.liveCop.toFixed(1)} cal.`;
    } else if (res.realNetCop > 0) {
      elGCopSub.textContent = "Media del periodo";
    } else {
      elGCopSub.textContent = "In pausa";
    }
  }

  // B. Parent Period Cards
  const periodLbl = hours === "today"
    ? "Oggi (da 00:00)"
    : (hours === 0 || hours === "0" || hours === "all" ? `Tutto (${res.effectiveHours}h)` : `Ultime ${res.effectiveHours}h`);
  const elPeriodLbl = document.getElementById("energyPeriodSpanBadge");
  if (elPeriodLbl) elPeriodLbl.textContent = periodLbl;

  const hasEnergyData = res.totalThermalNetKwh > 0.05 || res.totalElecKwh > 0.05;
  const paidPct = hasEnergyData ? Math.max(0, 100 - (res.freeAirPct || 0)) : 0;

  const setTxt = (id, t) => {
    const el = document.getElementById(id);
    if (el) el.textContent = t;
  };
  setTxt("energyPeriodCost", `${res.estimatedCostEur.toFixed(2)} €`);
  const totBillPeriod = res.estimatedTotalBillEur != null ? res.estimatedTotalBillEur.toFixed(2) : res.estimatedCostEur.toFixed(2);
  const totMonth = res.projectedMonthlyBillEur != null ? Math.round(res.projectedMonthlyBillEur) : Math.round(res.projectedDailyCost * 30.44 + 37.17);
  setTxt(
    "energyPeriodCostSub",
    hours === "today"
      ? `Consumi 0,28€/kWh · +1,22€/g fissi (~${totMonth}€/mese)`
      : `Tot. bolletta ${totBillPeriod}€ (con 37,17€/m fissi · ~${totMonth}€/m)`
  );
  setTxt("energyPeriodElec", `${res.totalElecKwh.toFixed(1)} kWh`);
  setTxt("energyPeriodElecSub", `Media ${res.avgPowerKw.toFixed(2)} kW`);
  setTxt("energyPeriodFreeAir", `${res.totalThermalNetKwh.toFixed(1)} kWh`);
  setTxt("energyPeriodFreeAirSub", hasEnergyData ? `di cui ${res.totalElecKwh.toFixed(1)} kWh elettrici (${paidPct}%)` : "Impianto a riposo");
  setTxt("energyPeriodCop", res.realNetCop > 0 ? `${res.realNetCop.toFixed(2)}×` : "--");
  setTxt("energyPeriodCopSub", res.realNetCop > 0 ? `1 kWh luce → ${res.realNetCop.toFixed(1)} kWh calore` : "Nessun ciclo nel periodo");

  // C. SVG Donut (100% = Resa Termica Totale; fettina gialla = Energia Elettrica Inserita)
  const thTot = Math.max(0.01, (res.freeAirKwh || 0) + (res.elecHeatPumpKwh || 0) + (res.rodElecKwh || 0));
  const pctFree = hasEnergyData ? ((res.freeAirKwh || 0) / thTot) * 100 : 0;
  const pctElec = hasEnergyData ? ((res.elecHeatPumpKwh || 0) / thTot) * 100 : 0;
  const pctRod = hasEnergyData ? ((res.rodElecKwh || 0) / thTot) * 100 : 0;

  const arcFree = document.getElementById("donutArcFree");
  const arcElec = document.getElementById("donutArcElec");
  const arcRod = document.getElementById("donutArcRod");
  if (arcFree) {
    arcFree.style.strokeDasharray = `${pctFree.toFixed(2)} 100`;
    arcFree.style.strokeDashoffset = "0";
  }
  if (arcElec) {
    arcElec.style.strokeDasharray = `${pctElec.toFixed(2)} 100`;
    arcElec.style.strokeDashoffset = `${(-pctFree).toFixed(2)}`;
  }
  if (arcRod) {
    arcRod.style.strokeDasharray = `${pctRod.toFixed(2)} 100`;
    arcRod.style.strokeDashoffset = `${(-(pctFree + pctElec)).toFixed(2)}`;
  }
  const centerYieldTxt = !hasEnergyData
    ? "--"
    : (res.totalThermalNetKwh >= 100 ? String(Math.round(res.totalThermalNetKwh)) : res.totalThermalNetKwh.toFixed(1));
  setTxt("donutCenterPct", centerYieldTxt);
  setTxt("donutLegFreeVal", `${(res.freeAirKwh || 0).toFixed(1)} kWh (${Math.round(pctFree)}%)`);
  setTxt("donutLegElecVal", `${(res.elecHeatPumpKwh || 0).toFixed(1)} kWh (${Math.round(pctElec)}%)`);
  const rodRow = document.getElementById("donutLegRodRow");
  if (rodRow) rodRow.style.display = (res.rodElecKwh || 0) > 0.05 ? "flex" : "none";
  setTxt("donutLegRodVal", `${(res.rodElecKwh || 0).toFixed(1)} kWh (${Math.round(pctRod)}%)`);

  const explainTxt = (hasEnergyData && res.realNetCop > 0)
    ? `💡 Su ${res.totalThermalNetKwh.toFixed(1)} kWh di resa termica totale ceduta a casa, solo la fettina gialla (${res.totalElecKwh.toFixed(1)} kWh, ${paidPct}%) è energia elettrica inserita: il resto (${res.freeAirPct || 0}%) è calore guadagnato grazie alla pompa di calore.`
    : "💡 In questo periodo l'impianto è rimasto quasi sempre a riposo (consumo minimo).";
  setTxt("energySavingsExplain", explainTxt);

  // D. Casa vs Acqua Calda split bar
  const splitTot = Math.max(0.01, (res.heatingElecKwh || 0) + (res.dhwElecKwh || 0));
  const heatSharePct = hasEnergyData ? Math.round(((res.heatingElecKwh || 0) / splitTot) * 100) : 100;
  const dhwSharePct = hasEnergyData ? Math.max(0, 100 - heatSharePct) : 0;
  const elSplitHeatBar = document.getElementById("splitHeatBar");
  const elSplitDhwBar = document.getElementById("splitDhwBar");
  if (elSplitHeatBar) elSplitHeatBar.style.width = `${heatSharePct}%`;
  if (elSplitDhwBar) elSplitDhwBar.style.width = `${dhwSharePct}%`;
  setTxt("splitHeatLabel", `🏠 Riscaldamento Casa: ${(res.heatingElecKwh || 0).toFixed(1)} kWh (${heatSharePct}%)`);
  setTxt("splitDhwLabel", `🚿 Acqua Calda: ${(res.dhwElecKwh || 0).toFixed(1)} kWh (${dhwSharePct}%)`);

  // E. Simplified 3-Line Family Chart with ON Activity Bands
  const runs = Array.isArray(res.activityRuns) ? res.activityRuns : [];
  const dhwPill = document.getElementById("famLegDhwPill");
  if (dhwPill) dhwPill.style.display = runs.some(r => r.isDhw) ? "inline-flex" : "none";
  const famHintTxt = hours === "today"
    ? "Oggi (da 00:00)"
    : (hours === 0 || hours === "0" || hours === "all"
      ? `Tutto (${res.effectiveHours}h)`
      : (hours === 168 ? "Ultimi 7 giorni" : (hours === 720 ? "Ultimi 30 giorni" : `Ultime ${hours}h`)));
  setTxt("familyChartSpanHint", famHintTxt);
  if (typeof renderFamilySimpleChart === "function") {
    renderFamilySimpleChart(res.windowSeries || [], hours, runs);
  }
}

// Settings form
function initSettingsForm() {
  const repoInput = document.getElementById("settingRepo");
  const tokenInput = document.getElementById("settingToken");
  const btnSave = document.getElementById("btnSaveSettings");

  if (repoInput) repoInput.value = state.repo;
  if (tokenInput) tokenInput.value = state.githubToken;

  if (btnSave) {
    btnSave.addEventListener("click", () => {
      state.repo = repoInput.value.trim() || APP_CONFIG.defaultRepo;
      state.githubToken = tokenInput.value.trim();
      localStorage.setItem("vitocal_repo", state.repo);
      localStorage.setItem("vitocal_token", state.githubToken);
      if (typeof updateCommandsTransportUI === "function") updateCommandsTransportUI();
      if (typeof refreshInviteSettingsUI === "function") refreshInviteSettingsUI(true);
      showToast("Impostazioni salvate con successo!");
      syncWithGitHub(true);
    });
  }
}

function initSettingsModal() {
  const modal = document.getElementById("settingsModal");
  const openBtn = document.getElementById("btnOpenSettingsModal");
  const closeBtn = document.getElementById("btnCloseSettingsModal");
  if (!modal) return;

  const openFn = () => {
    const sb = document.getElementById("settingsModalScrollBody");
    if (sb) sb.scrollTop = 0;
    modal.classList.add("open");
    modal.setAttribute("aria-hidden", "false");
    document.body.classList.add("modal-open");
    if (typeof renderApiQuotaMonitor === "function") renderApiQuotaMonitor();
    if (typeof refreshInviteSettingsUI === "function") refreshInviteSettingsUI(false);
  };
  const closeFn = () => {
    modal.classList.remove("open");
    modal.setAttribute("aria-hidden", "true");
    if (!document.querySelector(".modal-overlay.open")) {
      document.body.classList.remove("modal-open");
    }
  };
  window.openSettingsModal = openFn;

  if (openBtn && openBtn.dataset.bound !== "1") {
    openBtn.dataset.bound = "1";
    openBtn.addEventListener("click", openFn);
  }
  const quotaPillBtn = document.getElementById("btnHeaderApiQuota");
  if (quotaPillBtn && quotaPillBtn.dataset.bound !== "1") {
    quotaPillBtn.dataset.bound = "1";
    quotaPillBtn.addEventListener("click", openFn);
  }
  if (closeBtn && closeBtn.dataset.bound !== "1") {
    closeBtn.dataset.bound = "1";
    closeBtn.addEventListener("click", closeFn);
  }
  if (modal.dataset.bound !== "1") {
    modal.dataset.bound = "1";
    modal.addEventListener("click", (e) => {
      if (e.target === modal) closeFn();
    });
  }
}

// Check if running alongside local Python backend (Flask server)
async function checkBackendConnection() {
  const badge = document.getElementById("backendStatusBadge");
  const btnDirect = document.getElementById("btnDirectApi");
  const host = (typeof window !== "undefined" && window.location) ? window.location.hostname : "";
  const proto = (typeof window !== "undefined" && window.location) ? window.location.protocol : "";
  if (host.endsWith("github.io") || proto === "capacitor:" || proto === "file:") {
    state.backendConnected = false;
    if (badge) {
      badge.textContent = "Offline (Modalità Cloud GitHub)";
      badge.style.color = "#38bdf8";
    }
    return false;
  }
  try {
    const res = await fetchWithTimeout("./api/status", { method: "GET", cache: "no-cache" }, 2500);
    if (res.ok) {
      state.backendConnected = true;
      if (badge) {
        badge.textContent = "Connesso (Server Locale)";
        badge.style.color = "#10b981";
      }
      if (btnDirect) btnDirect.disabled = false;
      return true;
    }
  } catch (e) {
    state.backendConnected = false;
    if (badge) {
      badge.textContent = "Offline (Modalità Cloud GitHub)";
      badge.style.color = "#38bdf8";
    }
  }
  return false;
}

async function resolveLatestHeadSha(signal, allowUnauth = false) {
  if (!state.githubToken && !allowUnauth) return null;
  try {
    const url = `https://api.github.com/repos/${state.repo}/commits/main?t=${Date.now()}`;
    const headers = { "Accept": "application/vnd.github.sha" };
    if (state.githubToken) {
      headers["Authorization"] = `Bearer ${state.githubToken}`;
      if (typeof trackClientGithubCall === "function") trackClientGithubCall(1);
    }
    const res = await fetchWithTimeout(url, { headers, cache: "no-store" }, 10000, signal);
    if (!res.ok) return null;
    const sha = (await res.text()).trim();
    return /^[0-9a-f]{40}$/i.test(sha) ? sha : null;
  } catch (e) {
    return null;
  }
}

function formatShortTimeHHMM(sampleOrDate) {
  let d = null;
  if (sampleOrDate instanceof Date) {
    d = sampleOrDate;
  } else if (sampleOrDate && sampleOrDate.timestamp_utc) {
    d = new Date(sampleOrDate.timestamp_utc);
  }
  if (!d || isNaN(d.getTime())) return "--:--";
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}

// -------------------------------------------------------------
// GITHUB TELEMETRY SYNC
// -------------------------------------------------------------
async function syncWithGitHub(showNotification = false) {
  if (state.isSyncing) {
    const elapsedMs = Date.now() - state.syncStartedAt;
    if (showNotification) {
      if (elapsedMs < 3000) {
        state.notifyOnSyncDone = true;
        showToast("🔄 Sincronizzazione in corso...");
        return;
      }
      if (state.activeSyncController) {
        state.activeSyncController.abort();
      }
    } else if (elapsedMs > 30000 && state.activeSyncController) {
      state.activeSyncController.abort();
    } else {
      return;
    }
  }
  if (showNotification) {
    checkPwaSwUpdate();
    showToast("🔄 Sincronizzazione con GitHub...");
  }

  const controller = new AbortController();
  state.activeSyncController = controller;
  state.syncStartedAt = Date.now();
  state.notifyOnSyncDone = Boolean(showNotification);
  setSyncIndicator(true);

  // 1. If connected to local Python backend, use server-side proxy
  if (state.backendConnected) {
    try {
      const res = await fetchWithTimeout("./api/sync-github", { method: "POST" }, 20000, controller.signal);
      const data = await res.json();
      if (state.activeSyncController !== controller) return;
      if (data && data.success && data.samples && data.samples.length > 0) {
        state.samples = data.samples;
        state.latestSample = data.samples[data.samples.length - 1];
        localStorage.setItem("cached_telemetry", JSON.stringify(state.samples.slice(-100)));
        state.lastSyncTime = new Date();
        updateUI();
        if (typeof refreshAutopilotStatus === "function") await refreshAutopilotStatus();
        if (state.notifyOnSyncDone) {
          showToast(`✅ Aggiornato · ${formatShortTimeHHMM(state.latestSample)} (${data.total_lines} campioni)`);
        }
        return;
      }
    } catch (backendErr) {
      if (state.activeSyncController !== controller) return;
      console.warn("Server-side sync fallback to direct:", backendErr);
    }
  }

  // 2. Direct fast fetch via immutable SHA + gzipped raw.githubusercontent.com (~368 KB vs 15.4 MB API raw)
  try {
    const headSha = await resolveLatestHeadSha(controller.signal, showNotification);
    if (state.activeSyncController !== controller) return;

    if (headSha && state.lastTelemetrySha === headSha && state.samples.length > 100) {
      state.lastSyncTime = new Date();
      updateConnectionHealthUI(state.latestSample);
      if (showNotification && typeof refreshAutopilotStatus === "function") {
        await refreshAutopilotStatus(headSha);
      }
      if (state.activeSyncController !== controller) return;
      if (state.notifyOnSyncDone) {
        showToast(`✅ Già aggiornato (ultimo dato ${formatShortTimeHHMM(state.latestSample)})`);
      }
      return;
    }

    const apPromise = (typeof refreshAutopilotStatus === "function")
      ? refreshAutopilotStatus(headSha).catch(() => {})
      : Promise.resolve();

    const rawUrl = headSha
      ? `https://raw.githubusercontent.com/${state.repo}/${headSha}/data/cloud_telemetry.jsonl`
      : `https://raw.githubusercontent.com/${state.repo}/main/data/cloud_telemetry.jsonl?t=${Date.now()}`;
    let res = await fetchWithTimeout(rawUrl, { cache: "no-store" }, 20000, controller.signal);

    if (!res.ok && (res.status === 404 || res.status === 401 || res.status === 403) && state.githubToken) {
      const apiUrl = `https://api.github.com/repos/${state.repo}/contents/data/cloud_telemetry.jsonl?ref=${headSha || "main"}&t=${Date.now()}`;
      if (typeof trackClientGithubCall === "function") trackClientGithubCall(1);
      res = await fetchWithTimeout(apiUrl, {
        cache: "no-store",
        headers: {
          "Authorization": `Bearer ${state.githubToken}`,
          "Accept": "application/vnd.github.v3.raw",
        },
      }, 30000, controller.signal);
    }

    if (!res.ok) throw new Error(`HTTP ${res.status} da GitHub`);
    const text = await res.text();
    if (state.activeSyncController !== controller) return;

    const parsedSamples = parseJsonl(text);

    if (parsedSamples.length > 0) {
      state.samples = parsedSamples;
      state.latestSample = parsedSamples[parsedSamples.length - 1];
      if (headSha) state.lastTelemetrySha = headSha;
      localStorage.setItem("cached_telemetry", JSON.stringify(state.samples.slice(-100)));
      state.lastSyncTime = new Date();

      updateUI();
      await apPromise;
      if (state.activeSyncController !== controller) return;
      if (state.notifyOnSyncDone) {
        showToast(`✅ Aggiornato · ${formatShortTimeHHMM(state.latestSample)} (${parsedSamples.length} campioni)`);
      }
    } else {
      await apPromise;
      if (state.notifyOnSyncDone) showToast("File cloud vuoto o nessun nuovo dato.");
    }
  } catch (error) {
    if (state.activeSyncController !== controller) return;
    console.warn("Errore sync GitHub:", error);
    if (state.backendConnected) {
      await fallbackLocalFetch();
    } else if (state.notifyOnSyncDone) {
      if (error && error.name === "AbortError") {
        showToast("⚠️ Timeout connessione GitHub: riprova con 🔄");
      } else {
        showToast(`⚠️ Sincronizzazione fallita: ${error.message}`);
      }
    }
  } finally {
    if (state.activeSyncController === controller) {
      state.activeSyncController = null;
      state.notifyOnSyncDone = false;
      setSyncIndicator(false);
    }
  }
}

function parseJsonl(text) {
  const lines = text.split("\n");
  const samples = [];
  for (const line of lines) {
    const trimmed = line.trim();
    if (!trimmed) continue;
    try {
      const obj = JSON.parse(trimmed);
      samples.push(obj);
    } catch (e) {
      // Skip corrupted line
    }
  }
  return samples;
}

// -------------------------------------------------------------
// ON-DEMAND REFRESH (API DIRETTA O GITHUB ACTION DISPATCH)
// -------------------------------------------------------------

// Trigger GitHub Actions Workflow via API
async function triggerGitHubWorkflow() {
  const btn = document.getElementById("btnTriggerAction");
  if (!state.githubToken) {
    showToast("⚠️ Inserisci un GitHub Personal Access Token nelle Impostazioni per avviare il workflow!");
    return;
  }

  btn.disabled = true;
  btn.textContent = "⏳ Invio ordine a GitHub Actions...";

  try {
    const url = `https://api.github.com/repos/${state.repo}/actions/workflows/telemetry_logger.yml/dispatches`;
    if (typeof trackClientGithubCall === "function") trackClientGithubCall(1);
    const res = await fetch(url, {
      method: "POST",
      headers: {
        "Accept": "application/vnd.github.v3+json",
        "Authorization": `Bearer ${state.githubToken}`,
        "Content-Type": "application/json"
      },
      body: JSON.stringify({ ref: "main" })
    });

    if (res.status === 204) {
      showToast("🚀 Workflow GitHub avviato! Il nuovo campione sarà pronto tra 20-30s.");
      // Auto re-check in 25 seconds
      setTimeout(() => syncWithGitHub(true), 25000);
    } else {
      const errJson = await res.json().catch(() => ({}));
      showToast(`Errore GitHub (${res.status}): ${errJson.message || 'Controlla token e permessi'}`);
    }
  } catch (e) {
    showToast(`Errore di rete: ${e.message}`);
  } finally {
    btn.disabled = false;
    btn.textContent = "⚡ Campiona Ora (GitHub Action)";
  }
}

// Direct local API refresh (when using Flask web_server.py)
async function refreshDirectApi() {
  const btn = document.getElementById("btnDirectApi");
  if (!state.backendConnected) {
    showToast("⚠️ Il server Python locale non è attivo. Usa il Sync da GitHub!");
    return;
  }

  btn.disabled = true;
  btn.textContent = "⏳ Interrogazione diretta Vitocal & BTicino...";

  try {
    const res = await fetch("./api/refresh-direct", { method: "POST" });
    const data = await res.json();
    if (data.success && data.sample) {
      state.samples.push(data.sample);
      state.latestSample = data.sample;
      updateUI();
      showToast("✅ Campionamento diretto eseguito con successo!");
    } else {
      showToast(`Errore API: ${data.error || 'Risposta non valida'}`);
    }
  } catch (e) {
    showToast(`Errore connessione server locale: ${e.message}`);
  } finally {
    btn.disabled = false;
    btn.textContent = "🔌 Interrogazione Diretta (API Live)";
  }
}

async function fallbackLocalFetch() {
  try {
    const fileRes = await fetch(`./data/cloud_telemetry.jsonl?t=${Date.now()}`);
    if (fileRes.ok) {
      const text = await fileRes.text();
      const parsed = parseJsonl(text);
      if (parsed.length > 0) {
        state.samples = parsed;
        state.latestSample = parsed[parsed.length - 1];
        updateUI();
        return;
      }
    }
  } catch (fe) {}

  try {
    const res = await fetch("./api/history");
    const data = await res.json();
    if (data && data.samples && data.samples.length > 0) {
      state.samples = data.samples;
      state.latestSample = data.samples[data.samples.length - 1];
      updateUI();
    }
  } catch (e) {}
}

// -------------------------------------------------------------
// UI RENDERING & UPDATES
// -------------------------------------------------------------
function updateSynopticQuickCards(s) {
  if (!s) return;
  const setTxt = (id, txt) => {
    const el = document.getElementById(id);
    if (el) el.textContent = txt;
  };
  setTxt("cardOat", s.external_temp_c != null ? `${s.external_temp_c.toFixed(1)} °C` : "--");
  setTxt("cardBuffer", s.buffer_temp_c != null ? `${s.buffer_temp_c.toFixed(1)} °C` : "--");
  setTxt("cardSupply", s.pdc_supply_temp_c != null ? `${s.pdc_supply_temp_c.toFixed(1)} °C` : "--");
  setTxt("cardIndoor", s.indoor_temp_bticino_c != null ? `${s.indoor_temp_bticino_c.toFixed(1)} °C` : "--");

  const m = (typeof extractSynopticMetrics === "function") ? extractSynopticMetrics(s) : null;
  const spEl = document.getElementById("cardSetpoint");
  const spSub = document.getElementById("cardTargetRoomSub");
  if (spEl) {
    spEl.textContent = m ? m.targetWaterVal : (s.target_supply_temp_c != null ? `${Number(s.target_supply_temp_c).toFixed(1)} °C` : "--");
  }
  if (spSub) {
    spSub.textContent = m ? `Casa: ${m.targetRoomReal}` : "Target Reale Impianto";
  }

  const compActive = (s.compressor_active === 1) || ((s.compressor_modulation_percent || 0) > 0);
  const compEl = document.getElementById("cardComp");
  if (compEl) {
    compEl.textContent = compActive ? `${(s.compressor_modulation_percent || 0).toFixed(0)} %` : "OFF";
    compEl.style.color = compActive ? "#10b981" : "#94a3b8";
  }
}
window.updateSynopticQuickCards = updateSynopticQuickCards;

function resolveLiveDisplaySample(samples, apSt) {
  if (!Array.isArray(samples) || !samples.length) return { sample: null, singleViessGlitch: false, ageMin: null, latestFrozen: false };
  const s = samples[samples.length - 1];
  if (!s) return { sample: null, singleViessGlitch: false, ageMin: null, latestFrozen: false };

  const apMode = String((apSt && apSt.state) || "IDLE").toUpperCase();
  const isHeatingMode = apMode === "HEATING_SYNC" || apMode === "PUFFER_DRAIN" || apMode === "COMFORT_ACTIVE";
  const cronMin = (apSt && apSt.current_cron_interval_min) ? Number(apSt.current_cron_interval_min) : 15;
  const staleThresholdMin = isHeatingMode ? Math.max(10, cronMin * 3) : (apMode === "ARMED" ? 20 : Math.max(25, cronMin * 2));

  let ageMin = null;
  if (s.timestamp_utc) {
    const tsMs = new Date(s.timestamp_utc).getTime();
    if (!isNaN(tsMs) && tsMs > 0) ageMin = Math.round((Date.now() - tsMs) / 60000);
  }

  let latestFrozen = false;
  if (typeof window.markFrozenBlackoutSamples === "function") {
    const tail = samples.slice(-12);
    const flags = window.markFrozenBlackoutSamples(tail);
    latestFrozen = Boolean(flags[flags.length - 1]);
  }

  const rawViessOff = s.viessmann_ok === false || String(s.compressor_phase || "").toLowerCase() === "unreachable";
  const bticinoOff = s.bticino_ok === false;
  const isStaleAge = ageMin !== null && ageMin > staleThresholdMin;

  let singleViessGlitch = false;
  let merged = s;
  if (rawViessOff && !bticinoOff && !isStaleAge && !latestFrozen && samples.length >= 2) {
    const prevSample = samples[samples.length - 2];
    const prevOnline = prevSample && prevSample.viessmann_ok !== false && String(prevSample.compressor_phase || "").toLowerCase() !== "unreachable";
    let gapMin = 999;
    if (prevSample && prevSample.timestamp_utc && s.timestamp_utc) {
      gapMin = (new Date(s.timestamp_utc).getTime() - new Date(prevSample.timestamp_utc).getTime()) / 60000;
    }
    if (prevOnline && gapMin >= 0 && gapMin <= 12) {
      singleViessGlitch = true;
      merged = Object.assign({}, prevSample, {
        timestamp_utc: s.timestamp_utc,
        indoor_temp_bticino_c: s.indoor_temp_bticino_c != null ? s.indoor_temp_bticino_c : prevSample.indoor_temp_bticino_c,
        humidity_percent: s.humidity_percent != null ? s.humidity_percent : prevSample.humidity_percent,
        indoor_setpoint_bticino_c: s.indoor_setpoint_bticino_c != null ? s.indoor_setpoint_bticino_c : prevSample.indoor_setpoint_bticino_c,
        grundfos_pump_active: s.grundfos_pump_active != null ? s.grundfos_pump_active : prevSample.grundfos_pump_active,
        bticino_ok: s.bticino_ok,
        target_indoor_temp_c: s.target_indoor_temp_c != null ? s.target_indoor_temp_c : prevSample.target_indoor_temp_c,
        bticino_mode: s.bticino_mode != null ? s.bticino_mode : prevSample.bticino_mode,
        _singleViessGlitch: true,
        _viessBackupTs: prevSample.timestamp_utc,
      });
    }
  }

  return { sample: merged, rawSample: s, singleViessGlitch, ageMin, latestFrozen, rawViessOff, bticinoOff, isStaleAge };
}
window.resolveLiveDisplaySample = resolveLiveDisplaySample;

function updateConnectionHealthUI(s) {
  const banner = document.getElementById("commOfflineBanner");
  const dot = document.getElementById("statusDot");
  if (!s) return;

  const apSt = (typeof cmdState !== "undefined" && cmdState.lastAutopilotState) ? cmdState.lastAutopilotState : null;
  const resolved = resolveLiveDisplaySample(
    (typeof state !== "undefined" && Array.isArray(state.samples) && state.samples.length) ? state.samples : [s],
    apSt
  );
  const singleViessGlitch = Boolean(resolved.singleViessGlitch);
  const ageMin = resolved.ageMin;
  const latestFrozen = Boolean(resolved.latestFrozen);
  const bticinoOff = Boolean(resolved.bticinoOff);
  const isStaleAge = Boolean(resolved.isStaleAge);
  const viessOff = Boolean(resolved.rawViessOff || (!singleViessGlitch && apSt && apSt.comm_status === "offline"));

  const isOffline = viessOff || latestFrozen || isStaleAge || bticinoOff;

  if (dot && !state.isSyncing) {
    dot.className = `status-dot ${(isOffline && !singleViessGlitch) ? "offline" : "active"}`;
  }

  if (!banner) return;
  if (!isOffline) {
    banner.classList.remove("is-soft-warn");
    banner.style.display = "none";
    banner.textContent = "";
    return;
  }

  if (singleViessGlitch) {
    let hhmm = "--:--";
    if (s.timestamp_utc) {
      const d = new Date(s.timestamp_utc);
      if (!isNaN(d.getTime())) {
        hhmm = d.toLocaleTimeString("it-IT", { hour: "2-digit", minute: "2-digit" });
      }
    }
    banner.classList.add("is-soft-warn");
    banner.style.display = "flex";
    banner.innerHTML = `<span>⚠️ <strong>Micro-ritardo Cloud ViCare:</strong> singolo prelievo saltato (${hhmm}) — impianto normalmente operativo, verifica automatica al prossimo ciclo (5 min).</span>`;
    return;
  }

  banner.classList.remove("is-soft-warn");
  const reasons = [];
  if (viessOff) reasons.push("Viessmann ViCare non raggiungibile (possibile calo router/uplink)");
  if (bticinoOff) reasons.push("Termostato BTicino non raggiungibile");
  if (latestFrozen && !viessOff) reasons.push("Dati gateway bloccati (snapshot congelato)");
  if (isStaleAge) reasons.push(`Nessun campione recente da ${ageMin} min`);

  banner.style.display = "flex";
  banner.innerHTML = `<span>📡 <strong>Connettività / Cloud Offline:</strong> ${reasons.join(" · ")}. L'Autopilota mantiene lo stato attuale in sicurezza.</span>`;
}
window.updateConnectionHealthUI = updateConnectionHealthUI;

function updateUI() {
  if (!state.latestSample) return;
  const s = state.latestSample;
  const apSt = (typeof cmdState !== "undefined" && cmdState.lastAutopilotState) ? cmdState.lastAutopilotState : null;
  const resolved = resolveLiveDisplaySample(state.samples, apSt);
  const displaySample = resolved.sample || s;

  // 1. Render SCADA Synoptic & Quick Cards (lazy if hidden)
  if (isTabActive("tab-synoptic")) {
    renderSynoptic(displaySample);
    updateSynopticQuickCards(displaySample);
    state.dirtyTabs.synoptic = false;
  } else {
    state.dirtyTabs.synoptic = true;
  }

  // 2. Render Charts (lazy if hidden)
  if (isTabActive("tab-charts")) {
    updateChartData(state.samples);
    state.dirtyTabs.charts = false;
  } else {
    state.dirtyTabs.charts = true;
  }

  // 3. Update Sonde Details Table (lazy if hidden)
  if (isTabActive("tab-sonde")) {
    renderDetailedSondeList(displaySample);
    state.dirtyTabs.sonde = false;
  } else {
    state.dirtyTabs.sonde = true;
  }

  // 4. Connection Health & Header Status Timestamp
  updateConnectionHealthUI(s);
  const lastUpdateSpan = document.getElementById("lastUpdateText");
  if (lastUpdateSpan && s.timestamp_utc) {
    lastUpdateSpan.textContent = `Ultimo: ${formatShortTimeHHMM(s)}`;
  }

  // 5. Update Energia / Analytics (lazy if hidden)
  if (isTabActive("tab-analytics")) {
    updateAnalyticsUI(state.analyticsHours || "today");
    state.dirtyTabs.analytics = false;
  } else {
    state.dirtyTabs.analytics = true;
  }

  // 6. Sync Bidirectional Commands Controls & Home Tab
  if (typeof syncCommandsFromTelemetry === "function") {
    syncCommandsFromTelemetry(displaySample);
  }
  if (typeof renderHomeTab === "function") {
    renderHomeTab();
  }
  if (typeof renderApiQuotaMonitor === "function") {
    renderApiQuotaMonitor();
  }
}

function renderDetailedSondeList(s) {
  const container = document.getElementById("sondeCardsContainer");
  if (!container) return;

  const apSt = (typeof cmdState !== "undefined" && cmdState.lastAutopilotState) ? cmdState.lastAutopilotState : null;
  const tCond = (typeof computeR410aCondTempC === "function") ? computeR410aCondTempC(s.hot_gas_pressure_bar) : null;
  const subcool = (tCond != null && s.liquid_gas_temp_c != null) ? (tCond - Number(s.liquid_gas_temp_c)).toFixed(1) : null;
  const evapDep = (s.external_temp_c != null && s.suction_gas_temp_c != null) ? (Number(s.external_temp_c) - Number(s.suction_gas_temp_c)).toFixed(1) : null;
  const errD6 = s.error_counter_d6 != null ? s.error_counter_d6 : (apSt && apSt.error_counter_d6 != null ? apSt.error_counter_d6 : 0);
  const lcVals = [s.load_class_1_h, s.load_class_2_h, s.load_class_3_h, s.load_class_4_h, s.load_class_5_h];
  const hasLoadClasses = lcVals.some(v => v != null);
  const lcStr = hasLoadClasses ? lcVals.map(v => `${v != null ? Math.round(v) : "-"}h`).join(" / ") : "--";
  const wo1cEv = (apSt && Array.isArray(apSt.recent_wo1c_events) && apSt.recent_wo1c_events.length)
    ? apSt.recent_wo1c_events.slice(0, 2).map(e => {
        const hhmm = e.ts ? String(e.ts).slice(11, 16) : "";
        return `${hhmm ? `[${hhmm}] ` : ""}${e.actor}: ${e.desc}`;
      }).join(" · ")
    : "Nessun evento recente";
  const compIsRunning = s.compressor_active === 1 || (Number(s.compressor_modulation_percent) || 0) > 0;
  const oduFanRunning = (Number(s.primary_pump_rotation_percent) || 0) > 0;
  const frostRaw = String(s.frost_protection_status || "off").toLowerCase();
  const frostLabel = frostRaw === "on"
    ? ((compIsRunning || oduFanRunning) ? "ATTIVO (POMPA/PDC)" : "SORVEGLIANZA (<2°C)")
    : frostRaw.toUpperCase();
  const frostColor = (frostRaw === "on" && (compIsRunning || oduFanRunning)) ? "#f59e0b" : "#94a3b8";

  const items = [
    { label: "Temperatura Esterna (Sonda PdC)", val: s.external_temp_c, unit: "°C", color: "#38bdf8" },
    { label: "Aria Ingresso ODU Evaporatore", val: s.primary_supply_temp_c, unit: "°C", color: "#7dd3fc" },
    { label: "Accumulo Puffer 150 Litri", val: s.buffer_temp_c, unit: "°C", color: "#f59e0b" },
    { label: "Mandata Pompa di Calore", val: s.pdc_supply_temp_c, unit: "°C", color: "#ef4444" },
    { label: "Ritorno Pompa di Calore", val: s.pdc_return_temp_c, unit: "°C", color: "#3b82f6" },
    { label: "Bollitore ACS Sanitario 220L", val: s.dhw_storage_temp_c, unit: "°C", color: "#c084fc" },
    { label: "Temperatura Corridoio (BTicino)", val: s.indoor_temp_bticino_c, unit: "°C", color: "#10b981" },
    { label: "Consenso BTicino (Relè Grundfos)", val: s.indoor_setpoint_bticino_c != null ? `${s.indoor_setpoint_bticino_c} °C (${s.grundfos_pump_active === 1 ? "ON" : "OFF"})` : "--", unit: "", color: "#eab308" },
    { label: "Umidità Relativa Corridoio", val: s.humidity_percent, unit: "%", color: "#60a5fa" },
    { label: "Pressione Gas Caldo Refrigerante", val: s.hot_gas_pressure_bar, unit: "barₐ", color: "#ec4899" },
    { label: "T Condensazione / Sottoraffredd.", val: tCond != null ? `${tCond}°C / ${subcool ?? "--"} K` : "--", unit: "", color: "#22d3ee" },
    { label: "Temperatura Gas Caldo", val: s.hot_gas_temp_c, unit: "°C", color: "#f87171" },
    { label: "Temperatura Gas Liquido", val: s.liquid_gas_temp_c, unit: "°C", color: "#38bdf8" },
    { label: "T Aspirazione / Depress. Evap.", val: s.suction_gas_temp_c != null ? `${s.suction_gas_temp_c}°C (Δ ${evapDep ?? "--"} K)` : "--", unit: "", color: "#93c5fd" },
    { label: "Modulazione Compressore Inverter", val: s.compressor_modulation_percent, unit: "%", color: "#facc15" },
    { label: "Ore Funzionamento Compressore", val: s.compressor_hours, unit: "h", color: "#e2e8f0" },
    { label: "Avvii Totali Compressore", val: s.compressor_starts, unit: "avvii", color: "#e2e8f0" },
    { label: "Classi Carico Inverter (C1..C5)", val: lcStr, unit: "", color: "#a5f3fc" },
    { label: "COP Stagionale WO1C (Risc / Tot)", val: `${s.cop_heating ?? "--"} / ${s.cop_total ?? "--"}`, unit: "", color: "#10b981" },
    { label: "Ventola ODU (Evaporatore · ViCare Primary)", val: s.primary_pump_rotation_percent, unit: "%", color: "#34d399" },
    { label: "Curva Climatica (Inclinazione / Livello)", val: `${s.heating_curve_slope || 0.6} / ${s.heating_curve_shift || 0}`, unit: "", color: "#60a5fa" },
    { label: "Programma Operativo PdC", val: (s.active_program || "standby").toUpperCase(), unit: "", color: "#a78bfa" },
    { label: "Fase Compressore / Defrost", val: (s.compressor_phase || "off").toUpperCase(), unit: "", color: String(s.compressor_phase || "").includes("defrost") ? "#38bdf8" : "#cbd5e1" },
    { label: "Errori Attivi Centralina WO1C (d6)", val: errD6 === 0 ? "0 (Nessun Guasto)" : `${errD6} ATTIVI`, unit: "", color: errD6 === 0 ? "#10b981" : "#ef4444" },
    { label: "Ultimi Eventi Attuatori WO1C", val: wo1cEv, unit: "", color: "#cbd5e1" },
    { label: "Antigelo Hardware WO1C", val: frostLabel, unit: "", color: frostColor },
    {
      label: "Resistenza Backup (Oggi / Tot S1·S2)",
      val: (s.heating_rod_level1_s != null || s.heating_rod_level2_s != null)
        ? `Oggi: ${typeof computeRodTodayMinutes === "function" ? computeRodTodayMinutes(state.samples) : 0}m | ${(Number(s.heating_rod_level1_s || 0) / 3600).toFixed(1)}h / ${(Number(s.heating_rod_level2_s || 0) / 3600).toFixed(1)}h`
        : "--",
      unit: "",
      color: "#fb7185"
    },
  ];

  container.innerHTML = items.map(item => `
    <div class="status-card">
      <span class="card-label">${item.label}</span>
      <span class="card-value" style="color: ${item.color}">${item.val != null ? item.val : '--'} <small style="font-size: 0.75rem; color: #94a3b8;">${item.unit}</small></span>
    </div>
  `).join("");
}

function loadCachedSamples() {
  const cached = localStorage.getItem("cached_telemetry");
  if (cached) {
    try {
      state.samples = JSON.parse(cached);
      if (state.samples.length > 0) {
        state.latestSample = state.samples[state.samples.length - 1];
        updateUI();
      }
    } catch (e) {}
  }
}

function startAutoPoll() {
  if (state.autoPollTimer) clearInterval(state.autoPollTimer);
  state.autoPollTimer = setInterval(() => {
    syncWithGitHub(false);
  }, APP_CONFIG.pollIntervalSec * 1000);
}

function setSyncIndicator(isSyncing) {
  state.isSyncing = isSyncing;
  const dot = document.getElementById("statusDot");
  if (dot) {
    dot.className = `status-dot ${isSyncing ? "syncing" : "active"}`;
  }
  for (const id of ["btnHeaderRefresh", "btnSyncGithub"]) {
    const btn = document.getElementById(id);
    if (btn) {
      btn.classList.toggle("is-syncing", isSyncing);
      btn.setAttribute("aria-busy", isSyncing ? "true" : "false");
    }
  }
}

let _toastHideTimer = null;
function showToast(msg) {
  let toast = document.getElementById("toast");
  if (!toast) {
    toast = document.createElement("div");
    toast.id = "toast";
    document.body.appendChild(toast);
  }
  toast.textContent = msg;
  toast.classList.add("show");
  if (_toastHideTimer) clearTimeout(_toastHideTimer);
  _toastHideTimer = setTimeout(() => {
    toast.classList.remove("show");
    _toastHideTimer = null;
  }, 3500);
}
