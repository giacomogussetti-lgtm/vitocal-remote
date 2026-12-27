# PROJECT STATUS — VITOCAL REMOTE (`v72`)

> **Ultimo aggiornamento:** `27/12/2026` | **Versione PWA/SW:** `vitocal-remote-v72` | **Test Suite:** `91/91 PASS` + `check_web_js.py 100%`
> **Storico dettagliato `v1–v53`:** archiviato in `docs/PROJECT_STATUS_ARCHIVE_v1_v53.md` per ridurre il consumo di token.

---

## Stato Corrente del Sistema
- **Modalità attiva:** `comfort_home` (`enabled=True`, `T_target=18.0 °C`, `ACS=ON 45°C`, `Notte Auto 22:30–06:30`, `d6_err=0`, `cron=5m`, quota Viessmann `~42%`).
- **Impianto hardware verificato (`04–25/12`):** `AWBT-M-E-AC 111.A12`, Puffer **150 L**, Grundfos `ALPHA1 L 25-60 130` su **Curva III** dal **`23/12 15:19 CET`** (`~45 W`, `+23%` portata), Gewiss `6.5 kW`, `L1` attiva solo `22:20–05:50` (verificata reale `24/12 03:01→04:01 CET` su Antilegionella `53.6→59.9 °C` a `~2.84 kW` netti), `Cod.1`: `7204=430, 7209=20, 6040=0, 6008=70, 600D=4, 7902=0`. Casa **100% elettrica** (camino aperto occasionale). Dal **`25/12 ~16:20 CET`** coibentati **`~6 m` di tubi multistrato `32–33 mm`** sul puffer (sonde vicine); i montanti verticali verso il 2° piano in intercapedine nei 2 piani vuoti sono **tubi acciaio nudi (~`1"` `DN25`)**.
- **Tariffa bolletta configurata:** Hera Ti Tutela Casa EE 24 - V16 (6 kW non res.) → **`0.27973 €/kWh`** variabile + **`37.17 €/mese`** (`1.22 €/g`) fissi IVA/accise incluse.

---

## Rilascio Corrente: `v72` (`27/12/2026`)
- **Notte Auto `22:30–06:30`, Optimum Start Meteo/ACS (`05:00–06:30`), Silent Night DHW Hold (`38 °C`) & Soft-Start `OAT ≤ 5.5 °C`**:
  1. **Finestra Auto & Optimum Start (`scripts/autopilot.py`, `web/js/{app,commands,help}.js`)**: fine pausa Auto anticipata `08:30 → 06:30` (8h, evitando ritardo mattutino osservato il `24–27/12`). Optimum Start attivo da **`05:00–06:30`** sfruttando la coda di Silent Mode (`63%` fino alle `06:00`), integrando **`morning_solar_avg_wm2 < 90`** (`+20m`), freddo (`OAT ≤ 2.5 °C`, `+15m`) e **`dhw_needs_topup`** (`+25m` se `DHW ≤ tgt - 3.5 °C`). Cap soleggiato `35m` solo se non serve ACS e mattina luminosa (`≥ 120 W/m²`).
  2. **Silent Night DHW Hold (`scripts/autopilot.py`, `scripts/cloud_commander.py`)**: helper `compute_night_pause_dhw_target_c` (`max(38, tgt - 7)` → `45→38 °C`) in `NIGHT_SETBACK_PAUSE` (saltato se carica ACS in corso o Antilegionella `03:00` attiva), eliminando rabbocchi notturni a vuoto (`26/12 03:40`, `27/12 06:40`). Al risveglio riapre Grundfos al Tick 1 e ripristina `45 °C` + `dhwAndHeating` atomicamente al Tick 2 (`0` ON/OFF). `cloud_commander.py` preserva `38 °C` anche su update PWA notturni.
  3. **Post-Pause Soft-Start `OAT ≤ 5.5 °C` (`scripts/autopilot.py`)**: estesa la fascia anti-defrost `+1.5 K` da `3.5` a **`5.5 °C`** (corregge il loop `88% ↔ 4 defrost` del `27/12 08:01` a `+4.0..+4.5 °C` umidi). Bump SW **`vitocal-remote-v72`** (`91/91` test PASS).

---

## Rilascio Precedente: `v71` (`25/12/2026`)
- **Fix Sync/Refresh GitHub (42× più veloce), Auto-Sync al risveglio, Anti-Pinch-Zoom Samsung/Android & Fix Box Grigi Sinottico (Samsung Auto Dark Mode)**:
  1. **Sync `SHA + raw@SHA` gzipped (`web/js/app.js`, `web/js/commands.js`, `web/sw.js`)**: evita i `15.45 MB` non compressi di `api.github.com/.../contents` con `Accept: vnd.github.v3.raw`, risolvendo l'HEAD SHA (`commits/main`) e scaricando `raw.githubusercontent.com/<sha>/data/cloud_telemetry.jsonl` (`~368 KB` gzipped, no-op istantaneo se SHA invariato, fallback API per repo privati). Parallelizzate con `Promise.all` le 4 fetch di `refreshAutopilotStatus`, rimosso `./api/status` 404 su `github.io`, escluso cross-origin dal fetch handler SW.
  2. **Auto-Sync Resume, Timeout & Spinner (`web/js/app.js`, `web/css/styles.css`)**: aggiunto `fetchWithTimeout` (`AbortController`), auto-sync su `visibilitychange`/`pageshow`/`online` (elimina i buchi di 50 min al rientro dal background), tap manuale su `🔄` che sblocca sync lenti (`≥ 3s`), spinner `.btn-header.is-syncing` visibile anche su `≤ 540px`.
  3. **Performance Grafici & Tab (`web/js/app.js`, `web/js/charts.js`, `web/js/synoptic.js`)**: lazy rendering per tab nascosti (`state.dirtyTabs`) e short-circuit di `_wo1c_off_ceiling_c` (`skipLastPeak: true`, `skipTrend: true`) eliminando ~288k parsing `Date` per sync.
  4. **Anti-Pinch-Zoom Samsung/Android (`web/index.html`, `web/css/styles.css`, `web/js/app.js`)**: `touch-action: pan-x pan-y;` (sostituisce `manipulation` che autorizzava `pinch-zoom`), `minimum-scale=1.0`, listener JS `initAntiPinchZoom()` (`touchstart`/`touchmove`/`gesture*` bloccati fuori da `#telemetryChartCanvas`, mantenendo `touch-action: none` sui grafici Chart.js).
  5. **Fix Box Grigi Sinottico Samsung (`web/index.html`, `web/css/styles.css`, `web/js/synoptic.js`)**: `<meta name="color-scheme" content="dark">`, `color-scheme: dark only;`, `forced-color-adjust: none;` su `#synopticSvg` e gradienti scuri `<linearGradient id="synBg...">` sui box/cerchi/pillole SVG piccoli per bypassare l'inversione solid-fill del `DarkModeFilter`. Bump SW **`vitocal-remote-v71`**.

---

## Rilascio Precedente: `v70` (`25/12/2026`)
- **Audit 52h (`23–25/12`) + Contro-Audit Neon Extra High & Fix Strategia Notturna / Anti-Windup / Diagnostica ACS-Olio**:
  1. **Handover `OVERHEAT_PAUSE → NIGHT_SETBACK_PAUSE` (`scripts/autopilot.py`)**: quando la fascia notturna si apre (`22:30`) mentre la casa è già in pausa solare/camino, passa direttamente in `NIGHT_SETBACK_PAUSE` preservando `Grundfos=OFF`, il timestamp di inizio pausa e il tracking `comfort_last_night_pause_exit_utc` (evita il bug `24/12 22:31` con uscita anticipata e perdita del Soft-Start mattutino).
  2. **Anti-Windup Mattutino (`scripts/autopilot.py`)**: risolto lo scatto `Shift +4 → +7` (`24/12 08:36`) con 3 protezioni: `post_night_pause_soft` esteso **`60 → 90 min`**, slew salita `+1 K/tick` su tutta `APPROACH` (`gap ≤ 1.8 °C`), e blocco salite `Shift` in `APPROACH` quando `Mod ≥ 75%` e `BUF < Tgt_corrente - 2.0 K`.
  3. **Guardie `trim_k -= 1` (`scripts/autopilot.py`)**: ora richiede compressore **live ON** (`comp_active == 1`, no ACS) e resta bloccato per **`90 min`** dopo la fine di `day_preheat` (`comfort_last_day_preheat_utc`), eliminando le contaminazioni `24/12 20:45` (camino/off) e `25/12 16:35` (fine pre-carica).
  4. **Taratura Bypass Freddo Notte Adattiva (`scripts/autopilot.py` + `web/js/commands.js`)**: mantiene `NIGHT_OFF` fino a `OAT_min > -4.0 °C` quando il giorno si scalda (`next_day_max ≥ +2.5 °C`, sfruttando il risparmio termico `~10–14%` da dispersione verso i 2 piani freddi sotto + montanti `1"`), e passa automaticamente a H24 continuo dolce su gelo (`≤ -4.0 °C`) o giornate rigide/umide (`next_day_max < +2.5 °C`, es. `30–31/12`); a notte già agganciata sblocca solo su vero gelo (`≤ -4 °C` / `max < 0 °C`).
  5. **Coda Grundfos in Pausa Volontaria `20 → 15 min` (`scripts/autopilot.py`)**: riduce le perdite sui montanti nudi in acciaio `1"` durante lo stop.
  6. **Diagnostica `7209` su ACS, `OIL_CUTOFF` & Warning `L1` (`scripts/audit_strategy.py`, `web/js/{synoptic,analytics,charts}.js`)**: esclusa la carica ACS da `eval_wo1c_7209_sample`, `computeLastCyclePeak7209` e `computeWo1cCutoffMargin` (`🚿 CARICA ACS`, azzerando i falsi `🔴 100%` come `25/12 15:20`); rilevato `OIL_CUTOFF` (`24/12 19:40` `phase=pause, mod=74%`) su Python e JS; corretto il falso allarme `L1` staccata in `audit_strategy.py` quando la resistenza scalda il bollitore ACS (`+6.3 K`). Bump PWA/SW **`vitocal-remote-v70`**.

---

## Rilasci Precedenti (`v54–v69`, sintesi)
- **`v69`**: `cloud_commander` preserva `Shift`/`SP` su ACS/Notte; guardie `trim_k`/`day_preheat`/ACS; oil abort blackout; epoch Grundfos Curva III (`0.045 kW` dal `23/12 14:19Z`); `resolveLiveDisplaySample`.
- **`v67–v68`**: **"Donatina Meter"** (10 WebP `mood-01..10`, `#homeMamaStage` + banner giudicanti; battuta `19.0 °C` affinata in `v68`).
- **`v66`**: barra conferma contestuale inline (3 slot `.home-dirty-slot`) in `#cardHomeComfort` + `#homeSummerDirtyBar`.
- **`v65`**: badge fascia `17.0–18.5 °C` (`Clima mite · Assenza 1–2 giorni`).
- **`v64`**: DHW annidata in `RISCALDAMENTO CASA`, modale `#tempGuideModal`, fix ETA piccoli scarti e `"Domani"`, copy IT & `modal-open`/`Escape`.
- **`v63`**: `✨ Automatica` gestisce anche `22:30–08:30` e nasconde i selettori orario.
- **`v62`**: restyling Home parent-friendly, popup `#nightSchedModal` (`Stessa del giorno | Automatica | Manuale`).
- **`v61`**: anti-zoom Android e `.brand-title` flex-shrink anti-clipping versione.
- **`v60`**: Optimum Start `0–90m` (`ora ≥ 06:00`), Post-Pause Soft-Start (`60m`, `+1.5 K`) & sblocco step-down `EWT 7209`.
- **`v59`**: lock target Auto, guardia gelo puffer `BUF ≤ 14.0 °C`, guardia `trim_k` post-pausa 3h, soglia `-1.5 °C`.
- **`v58`**: default `22:30–08:30` & `comfort_night_sched_mode="auto"`, fix `trim_k` post-pausa.
- **`v57`**: fascia notturna opt-in (`NIGHT_SETBACK_PAUSE`, latch anti-bypass, guardia risalita a freddo).
- **`v56`**: modali `has-scroll-body` (`100dvh`, `✕ Chiudi` rossa) e accessibilità caratteri grandi iOS.
- **`v55`**: audit 7 gg, pendenza `0.76`, floor `24.8 °C`, `eco/fast`, `LOW_LOAD_PAUSE`, `SCHEDULED_WAIT`, `audit_strategy` 240m.
- **`v54`**: bolletta Hera reale (`0.27973 €/kWh` + `37.17 €/mese`), puffer `150 L`, `10–25 °C`, Oil 2-poll, boot splash, `git_maintenance.yml`.

---

## Prossimi Passi Aperti
- [x] **In loco (`P3`)**: misurata somma flussometri collettore = **`17.8 L/min`** (`1.07 m³/h`) in modalità Radiante (`H=3.1 m`). **Spostata Grundfos su Curva III il `23/12/2026 15:19 CET`** (`~45 W`, `+26%` modulazione a parità di `Shift +3` e `OAT 3.8–3.9 °C`; `trim_k` in osservazione 24–48 h).
- [x] **Coibentazione 6 m tubi puffer (`25/12 ~16:20 CET`)**: registrato epoch per monitorare il decadimento notturno `BUF`/`LWT`/`EWT` e l'impatto della colonna fredda dei montanti nudi da `1"` alla prima riaccensione mattutina.
- [ ] **In loco (`P4`)**: riallineare orologio WO1C.
- [ ] **Remoto (`P5`)**: validare comportamento al primo vero gelo `OAT ≤ -5 °C` e nuova soglia `10–12 °C`.
- [x] **Auto-pulizia Git Pack**: aggiunto `.github/workflows/git_maintenance.yml` (controllo settimanale automatico soglia `550 MB` con `--force-with-lease`).
