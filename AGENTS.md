# MEMORIA PERSISTENTE DI PROGETTO: VITOCAL 111-S & BTICINO SMARTHER

> **Regola Agenti AI:** Leggere questo documento compatto prima di modificare il codice. Aggiornare sempre questo file e `PROJECT_STATUS.md` (tenendoli **snelli `< 15 KB`** per non bruciare token; lo storico dettagliato `v1–v53` è archiviato in `docs/AGENTS_ARCHIVE_v1_v53.md` e `docs/PROJECT_STATUS_ARCHIVE_v1_v53.md`).

---

## 1. IMPIANTO FISICO (Seconda Casa Montagna — Zona E, ~900 m)
- **Edificio**: mansarda ultimo piano ~120 m² (3° livello sopra 2 appartamenti spesso vuoti/freddi e box al piano terra), **priva di cappotto**, tetto e 4 lati esposti. **100% elettrica** (induzione/forno, zero gas); presente camino aperto in soggiorno (solo atmosfera/saltuario, es. `24/12` dalle ~15:30).
- **Disaccoppiamento Idraulico & Tubazioni**: **Puffer parallelo da 150 L** (verificato `04/12`) nel box. Dal **`25/12/2026 ~16:20 CET`** coibentati **`~6 m` di tubi multistrato `32–33 mm`** attorno al puffer (dove risiedono le sonde `LWT`/`EWT`/`BUF`). Oltre la Grundfos, mandata e ritorno salgono verso il 2° piano in intercapedine nei 2 piani vuoti tramite **tubi in acciaio nudi (~`1"` `DN25`, `Ø_ext 33.7 mm`, `~10–12 L` colonna statica, `~14–16 W/K` in marcia)**: a pompa ferma le sonde puffer restano calde e vedono il ritorno della colonna fredda solo al riavvio Grundfos (es. `25/12 18:05`: `BUF 25.6→24.4 °C`).
- **Primario (PdC ↔ Puffer 150 L)**:
  - **Viessmann Vitocal 111-S split `AWBT-M-E-AC 111.A12`** (2022, 230 V~, `11.5 kW` @ A7/W35, `7.9 kW` @ A2/W35, **max `5.3 kW` / `29 A`**, R410A `3.2 kg`), bollitore ACS integrato 220 L, resistenza `L1` singolo stadio `~3 kW` (`L2/L3` liberi, `STB` riarmato), controllo carichi **Gewiss `GW96916`/`GWD6916` a `6.5 kW`** (`GW96115 40A` generale).
  - **WO1C (`CU401B_S_64`) — `Cod.1` reali verificati `06/12`**: `7900=3, 7902=0, 7905=3, 7907=1, 790A=0, 790B=500, 6000=470, 6015=1, 6006=600, 6007=40, 6008=70` (`7.0 K`), `600C=600, 600D=4` (`4 K/h`), `601E=0, 6040=0` (reheating parallelo `AND`), `7200=1, 7203=50` (`5.0 K`), `7204=430` (`43.0 °C`), `7209=20` (`+2.0 K`).
  - **Programmi orari WO1C**: `Prog. or. risc. elettr. = 22:20–05:50` tutti i giorni (allineato a **Silent Mode hardware `22:00–06:00`**, cap `~63%` / ventola `~76%` per restare `< 6.5 kW` Gewiss / `6.6 kW` contatore).
- **Secondario (Puffer 150 L ↔ Pavimento Radiante ~120 m² unica zona)**:
  - **Grundfos `ALPHA1 L 25-60 130`**: dal `23/12/2026 15:19 CET` (`2026-12-23T14:19:00Z`) impostata su **Curva III** (`H ≈ 4.5–4.7 m`, `~45 W`, portata stimata `~21.5–22 L/min`, **`+23%`** rispetto ai `17.8 L/min` misurati il `15/12` su Pavimento Radiante `H = 3.1 m`). Epoch `0.030 → 0.045 kW` attiva su tutti e 4 i file `M1`.
  - **Termostato BTicino Smarther (`BNS`)** in corridoio (vicino bagno → attenzione a bias doccia `+0.1..+0.3 °C` / `RH%` nei log; display ora spento per evitare tocchi manuali). Il relè comanda direttamente la Grundfos ON/OFF.

---

## 2. COEFFICIENTI REALI CALIBRATI & BOLLETTA HERA (`15/12/2026`)
- **Dispersione reale casa senza vicini sotto** (convergenza 4 finestre `05–15/12` @ `16.2 / 17.8 / 18.0 / 20.5 °C`): **`H_tot ≈ 250–310 W/K`** (`~2.5–3×` una casa con cappotto), `UA_standby = 0.191 (°C/24h)/K`, `C_edificio ≈ 28 kWh/K`, **`k_rad_steady ≈ 0.33 kW/K`** (`0.38–0.47` con Grundfos Curva III). Sotto i 2 piani vuoti (`~8–10 °C`) il massetto disperde anche verso il basso (`~60–95 W/K`), rendendo `NIGHT_SETBACK_PAUSE` conveniente fino a `OAT_min ~-3.5 °C` se il giorno risale (`≥ +2.5 °C`) e si evita lo spunto `88%` mattutino.
- **Floor modulazione inverter**: `30%` reale su `LWT 26–31 °C` (`~1.21 kWₑ`, `COP 3.7–3.8`); `38.9%` a `LWT 24.5 °C` (`away_antifrost`). Ogni `~4h 05m–4h 15m` al `30%`, la WO1C esegue un **Recupero Olio** di `6–10 min` (`74–75%`, spesso su 2 poll consecutivi da 5 min) o un defrost periodico.
- **Modello Elettrico `M1` (3 punti Gewiss `4.10 kW @ 86%`, `1.92 kW @ 41%/+7°C`, `2.04 kW @ 41%/0°C`)**:
  `p_el = max(0.25, -0.15 + 4.42*(mod/100)*p_factor) + Fan(0.045*rot/100) + GF(0.030→0.045 dal 23/12 15:19)`, `T_cond = NIST_R410A(P_hg)`, `η = 0.36/0.355/0.35`.
- **Tariffa Reale Bolletta Hera (`Hera Ti Tutela Casa EE 24 - V16`, 6 kW Domestico Non Residente, scad. 28/02/2027)**:
  - **Variabile marginale tutto incluso**: `(0.183575 energia + 0.048025 rete/oneri + 0.022700 accisa non res.) × 1.10 IVA` = **`0.27973 €/kWh`** (`~0.280 €/kWh`).
  - **Quote fisse + potenza 6 kW (con IVA 10%)**: `(21.93 + 11.86) × 1.10` = **`37.17 €/mese`** (`1.222 €/giorno`, `446.03 €/anno`).

---

## 3. PITFALL HARDWARE & API DA NON VIOLARE MAI
1. **Viessmann ViCare (`api/viessmann.py`)**:
   - Selezionare sempre `CU401B_S_64` (`getDeviceType() == 'heating'`), mai `devices[0]` (`Heatbox3`).
   - Dopo scritture, chiamare `service.clear_cache()` prima del read-back.
   - `setHeatingCurve(shift=int(shift), slope=round(float(slope), 1))`: **Shift PRIMA, Slope SECONDO** (usare sempre keyword!). **Mai** impostare `slope=0.0` (serve fail-safe antigelo hardware).
   - **Nomenclatura WO1C**: `primaryCircuit` (`PRIMAERQUELLE1`) = **Aria Esterna / Ventola ODU** (`0%` in defrost, `76%` in Silent); `secondaryCircuit` (`SEK_PUMPE1`) = **Acqua IDU ↔ Puffer 150 L** (`LWT/EWT`); `HC1` = **Puffer ↔ Pavimento**.
   - **Stacco WO1C (`7209`/`7204`, p. 51/248)**: stacca su `OR((BUF > Tgt AND EWT > Tgt + 7209), BUF ≥ 7204)`; riaccende su `BUF ≤ Tgt - 5.0 K` (`7203=50`). Pressione `hot_gas_pressure_bar` è **assoluta (`bar_a`)**; usare sempre tabella **NIST R410A**.
2. **BTicino / Netatmo (`api/bticino.py`)**:
   - Solo scope `read_smarther` / `write_smarther` + `NETATMO_REFRESH_TOKEN`.
   - Scrittura solo via `POST /api/setstate` (mai `/setroomthermpoint` → 403 code 13).
   - `comfort_home` mantiene `26.0 °C manual (1440m)` rinnovato ogni 12h (zero click relè); i click del `11–12/12` sono stati causati da interventi manuali a muro (`18.0/17.5/16.0/9.5 °C`) seguiti da `ap_comfort_bticino_reassert`.
   - Coerenza fisica: `setpoint < T_in - 0.3 → GF = 0`; su `code 6` riuso cache max 20m (`10m` GF) poi `None` in `cloud_logger.py`.
3. **Sicurezza & Regola Rigore**:
   - Mai committare `.env`, token, `data/netatmo_token.json` o `data/vicare_token.json`.
   - Prima di ogni tuning strategico eseguire `git pull --rebase origin main` + `python scripts/audit_strategy.py --hours 168`.
   - Mai abilitare `L1` di giorno con PdC all'86% (`4.0 + 3.0 > 6.5 kW` Gewiss). Antilegionella solo notturna (`03:00`, cutoff `05:40`).
   - Validare sempre JS (`python scripts/check_web_js.py`) e test (`python scripts/test_autopilot_weather.py` — 90/90 PASS) dopo ogni modifica.

---

## 4. ARCHITETTURA ATTIVA (`v72` — `27/12/2026`)
- **Cloud Logging, Rotazione & Auto-Pulizia Git (`scripts/cloud_logger.py`, `.github/workflows/git_maintenance.yml`)**: campionamento 5 min via `cron-job.org` → GitHub Actions `telemetry_logger.yml`. Registra `target_indoor_temp_c` su ogni campione. Buffer hot `cloud_telemetry.jsonl`: **`MAX_HOT_SAMPLES = 15000`** (~52 gg, `< 2 MB` gzip su 4G smartphone), rotazione a `15600` in `data/archive/telemetry_YYYY-MM.jsonl.gz`. Controllo settimanale `git_maintenance.yml` (domenica `03:17 UTC`): se `.git ≥ 550 MB`, compatta la storia con `--force-with-lease` preservando 100% file e archivi. La saponetta 4G in casa fa solo upload Viessmann+BTicino (`< 100 MB/mese`).
- **Autopilota (`scripts/autopilot.py`)**:
  - `away_antifrost`: finestra COP `11:00–17:00`, `Target LWT 24.5–26.5 °C`, `T_min 7.5 / T_max 8.8 / Emerg 6.8 °C`, scarico puffer `35m` (`≤ 13.8 °C`), `Clean-End Guard` (`T_suc ≤ -5.5 °C`).
  - `comfort_home` (`10.0–25.0 °C`, stepper PWA `10.0–24.0 °C`):
    - **Legge continua calibrata (`v55`)**: `LWT_eq = T_tgt_eff + 0.76*max(0, T_tgt_eff-OAT) - 0.45 + trim_k` (migrazione one-shot `trim_k - 2`), **floor rigido `≥ 24.8 °C`** dentro `_solve_shift`.
    - **Rampa `eco` (default) vs `fast` + Arrivo Programmato (`SCHEDULED_WAIT`)**: `eco` limita `PREHEAT_NORMAL` a `~36.0–37.2 °C` in `-2..+6 °C` (garantendo sempre `≥ +3.5 K` sopra `LWT_eq`), `fast` spinge fino a `39.5 °C` (auto-reset a `eco` a `target - 0.5 °C`); `SCHEDULED_WAIT` attende (in `standby` o `comfort_pre_arrival_hold_c`) e avvia la rampa al momento ottimale stimato con meteo + Silent cap (`h_tot=0.265, k_rad=0.35, C_eff=25..30, COP(LWT, OAT, frost)`).
    - **Bypass `Eco Notte` (`22:30–06:30`)**: sospeso automaticamente durante risalita attiva (`T_in < base_t - 0.4`), per target `≤ 15.5 °C` con `OAT > +0.5 °C`, e quando è attiva la fascia notturna personalizzabile (`v57`).
    - **Fascia Notturna Adattiva `NIGHT_SETBACK_PAUSE` + Optimum Start + Silent Night DHW Hold (`v57–v72`)**: opt-in in `RISCALDAMENTO CASA` (`🌙 Riduzione notturna`, popup **`#nightSchedModal`** con **`☀️ Stessa del giorno | ✨ Automatica | 🎛️ Manuale`**). **`✨ Automatica`** gestisce **sia temperatura (`-1.0 / -1.5 °C`, `est_drop ≥ 1.15`, lock notturno, bypass gelo/giornata rigida `v70`: `night_min ≤ -4.0 °C` / `OAT live ≤ -4.0 °C` / `next_day_max < +2.5 °C`; a notte già agganciata sblocca solo su vero gelo `≤ -4 °C` o `max < 0 °C`) sia fascia `22:30–06:30` (`v72`, + Optimum Start `05:00–06:30` sfruttando coda Silent `63%`, con anticipo nuvoloso `+20m`, freddo `+15m` e ACS `+25m` se `DHW ≤ tgt - 3.5 °C`)** ignorando vecchi orari manuali. **Silent Night DHW Hold (`v72`)**: in `NIGHT_SETBACK_PAUSE` (fuori carica attiva e fuori Antilegionella `03:00`) abbassa `dhw_setpoint` a `max(38, tgt - 7)` (`45→38 °C`) eliminando rabbocchi notturni a vuoto; al risveglio riapre Grundfos al Tick 1 e ripristina `45 °C` + `dhwAndHeating` atomicamente al Tick 2 (`0` ON/OFF). Passaggio pulito **`OVERHEAT_PAUSE → NIGHT_SETBACK_PAUSE`** alle `22:30` preservando `GF=OFF` e timestamp pausa (`v70`). Spegne la PdC (`standby`/`dhw` + scarico puffer **`15m`**/ `+8.5K` + Grundfos OFF) con isteresi anti-pendolamento (`+0.3 °C`, min `45m` pausa / `90m` marcia), **guardia gelo puffer (`BUF ≤ 14.0 °C`)**, **guardia `trim_k` post-pausa 3h**, **Post-Pause Soft-Start `90m`** (`v70–v72`, cap `+1.5 K` esteso a **`OAT ≤ 5.5 °C`**), **anti-windup mattutino `APPROACH`** (slew `+1 K` su `gap ≤ 1.8 °C` + blocco salita `Shift` a `Mod ≥ 75%` e `BUF < Tgt - 2.0 K`), e **step-down `EWT 7209=+2.0 K`**.
    - **Pausa Notturna Basso Carico (`LOW_LOAD_PAUSE`)**: per `10.0–15.5 °C` in `01:30–10:00` con `OAT > +0.5 °C`, evita marcia al minimo e ripartenze fredde mattutine (rientro auto se `T_in ≤ tgt - 0.8` o `OAT ≤ -0.5`).
    - **Step-down rapido `-2 K`** uscendo da `PREHEAT_NORMAL → APPROACH` (`app_cd = 15m`), `Pre-carica Diurna` (`12:30–16:30`, `+0.3 °C`, protetta `90m` da `trim_k -= 1`), `ACS Pre-Sera` (`15:00–16:30`, `+2 °C` ≤ `50 °C`), `Pausa Solare` predittiva (`+0.5 °C`, stop GF coda `15m`/`+8.5K`).
- **Diagnostica & Audit (`web/js/synoptic.js`, `scripts/audit_strategy.py`, `web/js/analytics.js`)**: damping rapido `7209` su **3 campioni (`0.75/0.25`)** con **esclusione carica ACS (`mode="dhw"`, `🚿 CARICA ACS`)**, rilevamento `OIL_CUTOFF` (stacco su recupero olio `24/12 19:40`), verifica reale `L1` su ACS/Antilegionella, fallback `M1` aggiornato (`-0.15 + 4.42*`, `eta 0.36/0.355/0.35`), finestra `7209` **240 min (`< 14400 s`)**, fetch live da GitHub anche per `autopilot_config/state` e `weather_forecast`.
- **PWA SCADA (`web/`, SW `vitocal-remote-v72`)**:
  - **Fix `v72`**: Notte Auto `22:30–06:30`, Optimum Start `05:00–06:30` meteo+ACS, Silent Night DHW Hold `38 °C`, `post_night_pause_soft` `OAT ≤ 5.5 °C`, test `91/91 PASS`.
  - **Fix `v71`**: sync `SHA + raw@SHA` gzipped (~`368 KB`), timeout `AbortController`, no-op SHA invariato, `Promise.all`, skip cross-origin SW; auto-sync `visibilitychange`/`pageshow`/`online`, spinner `.is-syncing`; lazy tab + short-circuit `_wo1c_off_ceiling_c`; anti-pinch-zoom (`touch-action: pan-x pan-y;`, `initAntiPinchZoom`); fix box grigi Sinottico Samsung (`color-scheme: dark only;`, `forced-color-adjust: none;`, `url(#synBg...)`).
  - **Fix `v70`**: handover `OVERHEAT_PAUSE → NIGHT_SETBACK_PAUSE`, anti-windup mattutino, `trim_k -= 1` live ON + guardia `90m`, bypass freddo `-4.0 / < +2.5 °C`, coda GF `15m`, `7209` escluso su ACS + `OIL_CUTOFF` + fix `L1` audit.
  - **Fix `v69`**: `cloud_commander` preserva `Shift`/`SP` su ACS/Notte; guardie `trim_k`/ACS; oil abort blackout/ACS; `resolveLiveDisplaySample`; epoch Curva III (`0.045 kW` dal `23/12 14:19Z`).
  - **"Donatina Meter" (`v67–v68`)**: 10 WebP `320×320` (`web/icons/mood/mood-01..10.webp`, `170.8 KB`, raw esclusi da `.gitignore`), `#homeMamaStage` + banner giudicanti `#cmdConfirmMamaBox`/`#comfortActMamaBox`, battuta `19.0 °C` affinata (`v68`).
  - **UX Home (`v64–v66`)**: conferma inline contestuale (`#homeComfortDirtyBar` nei 3 slot `.home-dirty-slot`); 3 sole modalità, `🌙 Riduzione notturna` (`#nightSchedModal`) e `🚿 Acqua calda` annidate in `#cardHomeComfort`, `#tempGuideModal` 1-tap, fix `modal-open`/`Escape`.
