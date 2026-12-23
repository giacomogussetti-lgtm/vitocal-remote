# MEMORIA PERSISTENTE DI PROGETTO: VITOCAL 111-S & BTICINO SMARTHER

> **Regola Agenti AI:** Leggere questo documento compatto prima di modificare il codice. Aggiornare sempre questo file e `PROJECT_STATUS.md` (tenendoli **snelli `< 15 KB`** per non bruciare token; lo storico dettagliato `v1–v53` è archiviato in `docs/AGENTS_ARCHIVE_v1_v53.md` e `docs/PROJECT_STATUS_ARCHIVE_v1_v53.md`).

---

## 1. IMPIANTO FISICO (Seconda Casa Montagna — Zona E, ~900 m)
- **Edificio**: mansarda ultimo piano ~120 m² (3° livello sopra 2 appartamenti spesso vuoti/freddi e box al piano terra), **priva di cappotto**, tetto e 4 lati esposti.
- **Disaccoppiamento Idraulico**: **Puffer parallelo da 150 L** (verificato a vista il 04/12) nel box.
- **Primario (PdC ↔ Puffer 150 L)**:
  - **Viessmann Vitocal 111-S split `AWBT-M-E-AC 111.A12`** (2022, 230 V~, `11.5 kW` @ A7/W35, `7.9 kW` @ A2/W35, **max `5.3 kW` / `29 A`**, R410A `3.2 kg`), bollitore ACS integrato 220 L, resistenza `L1` singolo stadio `~3 kW` (`L2/L3` liberi, `STB` riarmato), controllo carichi **Gewiss `GW96916`/`GWD6916` a `6.5 kW`** (`GW96115 40A` generale).
  - **WO1C (`CU401B_S_64`) — `Cod.1` reali verificati `06/12`**: `7900=3, 7902=0, 7905=3, 7907=1, 790A=0, 790B=500, 6000=470, 6015=1, 6006=600, 6007=40, 6008=70` (`7.0 K`), `600C=600, 600D=4` (`4 K/h`), `601E=0, 6040=0` (reheating parallelo `AND`), `7200=1, 7203=50` (`5.0 K`), `7204=430` (`43.0 °C`), `7209=20` (`+2.0 K`).
  - **Programmi orari WO1C**: `Prog. or. risc. elettr. = 22:20–05:50` tutti i giorni (allineato a **Silent Mode hardware `22:00–06:00`**, cap `~63%` / ventola `~76%` per restare `< 6.5 kW` Gewiss / `6.6 kW` contatore).
- **Secondario (Puffer 150 L ↔ Pavimento Radiante ~120 m² unica zona)**:
  - **Grundfos `ALPHA1 L 25-60 130`**: dal `23/12/2026 15:19 CET` (`2026-12-23T14:19:00Z`) impostata su **Curva III** (`H ≈ 4.5–4.7 m`, `~45 W`, portata stimata `~21.5–22 L/min`, **`+23%`** rispetto ai `17.8 L/min` misurati il `15/12` su Pavimento Radiante `H = 3.1 m`). Epoch `0.030 → 0.045 kW` attiva su tutti e 4 i file `M1`.
  - **Termostato BTicino Smarther (`BNS`)** in corridoio (vicino bagno → attenzione a bias doccia `+0.1..+0.3 °C` / `RH%` nei log; display ora spento per evitare tocchi manuali). Il relè comanda direttamente la Grundfos ON/OFF.

---

## 2. COEFFICIENTI REALI CALIBRATI & BOLLETTA HERA (`15/12/2026`)
- **Dispersione reale casa senza vicini sotto** (convergenza 4 finestre `05–15/12` @ `16.2 / 17.8 / 18.0 / 20.5 °C`): **`H_tot ≈ 250–310 W/K`** (`~2.5–3×` una casa con cappotto), `UA_standby = 0.191 (°C/24h)/K`, `C_edificio ≈ 28 kWh/K`, **`k_rad_steady ≈ 0.33 kW/K`** (`0.40` a freddo).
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
   - Validare sempre JS (`python scripts/check_web_js.py`) e test (`python scripts/test_autopilot_weather.py` — 88/88 PASS) dopo ogni modifica.

---

## 4. ARCHITETTURA ATTIVA (`v69` — `23/12/2026`)
- **Cloud Logging, Rotazione & Auto-Pulizia Git (`scripts/cloud_logger.py`, `.github/workflows/git_maintenance.yml`)**: campionamento 5 min via `cron-job.org` → GitHub Actions `telemetry_logger.yml`. Registra `target_indoor_temp_c` su ogni campione. Buffer hot `cloud_telemetry.jsonl`: **`MAX_HOT_SAMPLES = 15000`** (~52 gg, `< 2 MB` gzip su 4G smartphone), rotazione a `15600` in `data/archive/telemetry_YYYY-MM.jsonl.gz`. Controllo settimanale `git_maintenance.yml` (domenica `03:17 UTC`): se `.git ≥ 550 MB`, compatta la storia con `--force-with-lease` preservando 100% file e archivi. La saponetta 4G in casa fa solo upload Viessmann+BTicino (`< 100 MB/mese`).
- **Autopilota (`scripts/autopilot.py`)**:
  - `away_antifrost`: finestra COP `11:00–17:00`, `Target LWT 24.5–26.5 °C`, `T_min 7.5 / T_max 8.8 / Emerg 6.8 °C`, scarico puffer `35m` (`≤ 13.8 °C`), `Clean-End Guard` (`T_suc ≤ -5.5 °C`).
  - `comfort_home` (`10.0–25.0 °C`, stepper PWA `10.0–24.0 °C`):
    - **Legge continua calibrata (`v55`)**: `LWT_eq = T_tgt_eff + 0.76*max(0, T_tgt_eff-OAT) - 0.45 + trim_k` (migrazione one-shot `trim_k - 2`), **floor rigido `≥ 24.8 °C`** dentro `_solve_shift`.
    - **Rampa `eco` (default) vs `fast` + Arrivo Programmato (`SCHEDULED_WAIT`)**: `eco` limita `PREHEAT_NORMAL` a `~36.0–37.2 °C` in `-2..+6 °C` (garantendo sempre `≥ +3.5 K` sopra `LWT_eq`), `fast` spinge fino a `39.5 °C` (auto-reset a `eco` a `target - 0.5 °C`); `SCHEDULED_WAIT` attende (in `standby` o `comfort_pre_arrival_hold_c`) e avvia la rampa al momento ottimale stimato con meteo + Silent cap (`h_tot=0.265, k_rad=0.35, C_eff=25..30, COP(LWT, OAT, frost)`).
    - **Bypass `Eco Notte` (`22:30–06:30`)**: sospeso automaticamente durante risalita attiva (`T_in < base_t - 0.4`), per target `≤ 15.5 °C` con `OAT > +0.5 °C`, e quando è attiva la fascia notturna personalizzabile (`v57`).
    - **Fascia Notturna Adattiva `NIGHT_SETBACK_PAUSE` + Optimum Start (`v57–v64`)**: opt-in in `RISCALDAMENTO CASA` (`🌙 Riduzione notturna`, popup **`#nightSchedModal`** con **`☀️ Stessa del giorno | ✨ Automatica | 🎛️ Manuale`**). **`✨ Automatica`** gestisce **sia temperatura (`-1.0 / -1.5 °C`, `est_drop ≥ 1.15`, lock notturno, bypass gelo polare `night_min ≤ -7 °C` / `OAT live ≤ -6 °C` / `next_day_max < 0 °C`) sia fascia `22:30–08:30` (+ Optimum Start)** ignorando vecchi orari manuali (nascosti in Automatica, visibili solo in `Manuale`). Spegne la PdC (`standby`/`dhw` + scarico puffer `20m/+8.5K` + Grundfos OFF) con isteresi anti-pendolamento (`+0.3 °C`, min `45m` pausa / `90m` marcia), **guardia gelo puffer (`BUF ≤ 14.0 °C`)**, **latch** + **guardia risalita a freddo**, **guardia `trim_k` post-pausa 3h** (`comfort_last_pause_exit_utc`), **Optimum Start** (`0–90m` prima di `08:30`, `ora ≥ 06:00`, cap `45m` se sole in arrivo), **Post-Pause Soft-Start** (`60m` in `OAT ≤ 3.5 °C`, cap `+1.5 K`), e **step-down `EWT 7209=+2.0 K`** (`-0.7 K` risalita / `-1.9 K` sopra target).
    - **Pausa Notturna Basso Carico (`LOW_LOAD_PAUSE`)**: per `10.0–15.5 °C` in `01:30–10:00` con `OAT > +0.5 °C`, evita marcia al minimo e ripartenze fredde mattutine (rientro auto se `T_in ≤ tgt - 0.8` o `OAT ≤ -0.5`).
    - **Step-down rapido `-2 K`** uscendo da `PREHEAT_NORMAL → APPROACH` (`app_cd = 15m`), `Pre-carica Diurna` (`12:30–16:30`, `+0.3 °C`), `ACS Pre-Sera` (`15:00–16:30`, `+2 °C` ≤ `50 °C`), `Pausa Solare` predittiva (`+0.5 °C`, stop GF coda `20m`/`+8.5K`).
- **Diagnostica & Audit (`web/js/synoptic.js`, `scripts/audit_strategy.py`)**: damping rapido `7209` su **3 campioni (`0.75/0.25`)**, fallback `M1` aggiornato (`-0.15 + 4.42*`, `eta 0.36/0.355/0.35`), finestra `7209` estesa a **240 min (`< 14400 s`)**, fetch live da GitHub anche per `autopilot_config/state` e `weather_forecast`.
- **PWA SCADA (`web/`, SW `vitocal-remote-v69`)**:
  - **Fix `v69`**: (1) `cloud_commander.py` preserva `Shift`/`SP` e `day_preheat` su aggiornamenti ACS/Notte senza cambio target/rampa + guardia `EWT 7209`; (2) `autopilot.py` protegge `trim_k += 1` da `day_preheat`, ACS attiva e discese `Shift` recenti (`90m`) e rinvia scritture `Shift` durante carica ACS; (3) `detect_oil_recovery_events` (Py/JS) abortisce su blackout/offline o ACS recente (`≤ 16m`, eliminato falso `15:15`); (4) `resolveLiveDisplaySample` in `app.js`/`commands.js` gestisce i singoli micro-ritardi ViCare (`≤ 12m`) con banner ambra e fase reale (`· ⏳ ritardo ViCare`); (5) etichette sinottico `PAUSA NOTTE 🌙` / `ATTESA ARRIVO 🗓️` e epoch Grundfos Curva III (`0.045 kW` dal `23/12 15:19`).
  - Bolletta Hera reale (`0.27973 €/kWh` + `37.17 €/mese` fissi), puffer **`150 L`**, canale `Setpoint Casa Richiesto`, Defrost (`T_suc ≥ 18 °C`), Recupero Olio 2-poll, boot splash con pillole aggiornate.
  - **"Donatina Meter" (`v67–v68`)**: 10 ritratti WebP `320×320` (`web/icons/mood/mood-01-saint.webp`..`mood-10-inferno.webp`, `170.8 KB` totali, generati con `gemini-nano-banana-3`; sorgenti raw in `immagini per popup/` escluse da `.gitignore`). Stage animato `#homeMamaStage` con fumetto cliccabile sopra il dial in `#cardHomeComfort` (`#homeTempMoodBadge` preservato) + banner giudicanti `#cmdConfirmMamaBox` / `#comfortActMamaBox` in `#commandConfirmModal` e `#comfortActivateModal`. Rimossa la card ridondante `#homeEnergyQuickCard` in fondo a `#tab-home` (coperta dalla tab `Energia`). In `v68` affinata la battuta a `19.0 °C`. Zero occorrenze parola bare vietata da `security_check.py`.
  - **Conferma inline contestuale (`v66`)**: `#homeComfortDirtyBar` non è più flottante in fondo alla viewport, ma si posiziona direttamente nello slot della sezione modificata (`#homeComfortTempDirtySlot`, `#homeComfortNightDirtySlot`, `#homeComfortDhwDirtySlot`) con riepilogo automatico se più sezioni sono in sospeso. Stesso stile evidenziato per `#homeSummerDirtyBar`.
  - **Gerarchia Home `v64` & nomenclatura naturale**: 3 sole modalità (`RISCALDAMENTO CASA`, `CASA VUOTA (ANTIGELO)`, `SOLO ACQUA CALDA`). Dentro **`#cardHomeComfort`** (termostato grande con badge fascia `🧊/🧣/🏡/😊/☀️` e bottone **`📖 Quanti gradi impostare?`** → modale dedicata **`#tempGuideModal`** con scelta rapida 1-tap, ETA calibrata sui piccoli scarti e label `"Domani"`), le opzioni attive sono **annidate**: **`🌙 Riduzione notturna`** (`#btnOpenNightModal` → `#nightSchedModal`) e **`🚿 Acqua calda (docce)`** (`#cardHomeDhw.home-nested-dhw-card`). Help/boot tip riallineati al `06/12` (`7902=0`, `L1` solo notte, floor `30%/38%`), fix `modal-open` + `Escape` su tutte le modali, `btnHomeActivateComfort` delega a `btnHomeApplyTargets`, anti-zoom Android (`v61`) e `.brand-title` flex-shrink preservati.
