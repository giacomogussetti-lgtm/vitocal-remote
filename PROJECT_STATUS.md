# PROJECT STATUS — VITOCAL REMOTE (`v63`)

> **Ultimo aggiornamento:** `23/12/2026` | **Versione PWA/SW:** `vitocal-remote-v63` | **Test Suite:** `84/84 PASS` + `check_web_js.py 100%`
> **Storico dettagliato `v1–v53`:** archiviato in `docs/PROJECT_STATUS_ARCHIVE_v1_v53.md` per ridurre il consumo di token.

---

## Stato Corrente del Sistema
- **Modalità attiva:** `comfort_home` (`enabled=True`, `T_target=18.0 °C`, `ACS=OFF 10°C`, `d6_err=0`, `cron=5m`, quota Viessmann `~43%`).
- **Impianto hardware verificato (`04–07/12`):** `AWBT-M-E-AC 111.A12`, Puffer **150 L**, Grundfos `ALPHA1 L 25-60 130` (Pressione Costante Radiante), Gewiss `6.5 kW`, `L1` attiva solo `22:20–05:50` (Silent Mode), `Cod.1`: `7204=430, 7209=20, 6040=0, 6008=70, 600D=4, 7902=0`.
- **Tariffa bolletta configurata:** Hera Ti Tutela Casa EE 24 - V16 (6 kW non res.) → **`0.27973 €/kWh`** variabile + **`37.17 €/mese`** (`1.22 €/g`) fissi IVA/accise incluse.

---

## Rilascio Corrente: `v63` (`23/12/2026`)
- **`✨ Auto fresca` gestisce automaticamente anche la fascia oraria `22:30–08:30` (+ Optimum Start) e nasconde i selettori orario**:
  - **Backend (`scripts/autopilot.py`, `scripts/cloud_commander.py`)**: in `eval_comfort_custom_night_schedule`, quando `sched_mode == "auto"` usa sempre **`22:30 → 08:30`** ignorando eventuali orari manuali residui (come `23:00–06:30` sul cloud), mentre `manual` continua a rispettare gli orari scelti dall'utente.
  - **PWA (`web/index.html`, `web/js/commands.js`, `web/js/help.js`, SW `vitocal-remote-v63`)**: nascosta `#homeNightHoursRow` quando è attiva `✨ Auto fresca` (visibile solo in `🎛️ Scegli io`), testo riepilogo auto esplicito (`Orario automatico 22:30 → 08:30`), `nightDirty` ignora differenze orarie in Auto. Aggiornato `test_78` (esplicita `mode="manual"`) e aggiunto `test_84` (**84/84 PASS**).

---

## Rilascio Precedente: `v62` (`23/12/2026`)
- **Restyling Home UX a prova di nonno/bambino (2 schede separate, termostato giocoso & popup Notte)**:
  - **Separazione schede (`web/index.html`, `web/css/styles.css`, `web/js/commands.js`)**: quando `CALDO IN CASA` è attivo, la schermata principale si divide in **`🔥 CALDO IN CASA`** (`#cardHomeComfort`, termostato centrale grande `[ − ]  😊 18.0 °C  [ + ]` con badge umore `🧊/🧣/😊/☀️` + 1 sola riga cliccabile `#btnOpenNightModal`) e **`🚿 ACQUA CALDA (DOCCE)`** (`#cardHomeDhw`, scheda autonoma con switch, timer arrivo, gradi e `⚡ Doccia Extra`).
  - **Popup Temperatura di Notte (`#nightSchedModal`)**: rimossa l'etichetta fuorviante `"Spenta"` → **`☀️ Uguale al giorno | ✨ Auto fresca | 🎛️ Scegli io`**, testo caldo senza tecnicismi (eliminato *"decumulo dolce ottimale"*), header/footer fissi con `✕ Chiudi` rossa (`has-scroll-body`), pulsante diretto `✅ Conferma e Invia`.
  - **Ulteriore pulizia visiva**: strip ETA nascosta durante mantenimento (`gap < 1.2 °C`), barra di conferma **`#homeComfortDirtyBar`** resa flottante (`is-floating`, sticky sopra bottom nav), card Away compatta (`🧳 Vado via (Casa Vuota)`). Help `home_comfort_night` / `home_comfort_dhw` e SW **`vitocal-remote-v62`** aggiornati.

---

## Rilascio Precedente: `v61` (`23/12/2026`)
- **Fix Mega-Zoom Android, Badge Versione Header Non Tagliato & Anti-Orfano `°C`**:
  - **Viewport Android anti-zoom (`web/index.html`, `web/css/styles.css`)**: ripristinato `maximum-scale=1.0, user-scalable=no` + `touch-action: manipulation` su `html`/`body` (ferma il mega pinch/double-tap zoom accidentale su Android mantenendo intatti caratteri giganti iOS, modali scrollabili `v56` e `touch-action: none` sui grafici Chart.js).
  - **Header anti-clipping**: rimosso il `<div>` anonimo attorno a `.brand-title` e aggiunto `flex: 0 1 auto; min-width: 0;` + `clamp(0.75rem, 3.2vw, 1.02rem)` (spostata soglia nascondimento badge a `max-width: 320px` e preservato `var(--safe-top)` su `@media (max-width: 420px)`): il titolo tronca con `…` se lo spazio è stretto e `v61` non viene mai tagliato a metà.
  - **Polish Home (`web/js/commands.js`)**: spazio indivisibile `\u00A0°C` nella pillola di stato live; SW bump a **`vitocal-remote-v61`**.
  - **Conferma live `v60`**: lo sblocco `EWT 7209` ha già portato `Shift +4 → +3` alle `11:45 CET`, abbassando la modulazione stabile al `44–46%` con zero defrost.

---

## Rilascio Precedente: `v60` (`23/12/2026`)
- **Audit Reale 1ª Notte `NIGHT_SETBACK_PAUSE` (`23/12 01:52–11:05 CET`) → Optimum Start, Soft-Start Post-Notte & Fix Step-Down EWT `7209`**:
  - **Evidenze telemetria reale**: pausa `01:52–06:30` perfetta (`0.21 kWhₑ`, 0 defrost, puffer `25.6 → 24.6 °C` in 4h10m, calo `-0.13 °C/h` identico al modello `UA=0.191`). Ma il riavvio alle `06:35` (`OAT +0.4 °C`) con salto diretto `Shift 0 → +4` (`Target 36.0 °C`) ha inchiodato il compressore all'`88%` per 3h15m con 4 defrost (`15.09 kWhₑ`, `COP 2.47`) e `T_in` ancora a `16.9 °C` alle `08:30`; inoltre tra le `10:05` e le `11:05` il vecchio `buf_drop_guard (BUF - 1.5)` ha tenuto bloccato `Shift = +4` pur con `EWT = 34.2 °C` (`+1.4 K` margine sotto `7209`).
  - **Fix backend (`scripts/autopilot.py`, `scripts/cloud_commander.py`)**:
    1. **Optimum Start adattivo in `Auto`**: negli ultimi `90 min` prima di `Alle` (solo `ora ≥ 06:00`), anticipa l'avvio (`0–90m`, con latch `comfort_night_optimum_start_active`) in funzione di `gap`, gradiente `dT/dt` e temperatura puffer; se `next_2h_oat ≥ OAT + 2.0 °C` (sole in arrivo) limita l'anticipo a `45 min` per preriscaldare il massetto senza sprecare ore nel picco di brina.
    2. **Post-Pause Soft-Start (`60m`)**: all'uscita da `NIGHT_SETBACK_PAUSE` / `LOW_LOAD_PAUSE` con `OAT ≤ 3.5 °C`, limita l'extra `APPROACH` a `+1.5 K` (anziché `+3.8 K`) evitando spunti all'`88%` e raffiche di defrost.
    3. **Sblocco step-down su `EWT` reale (`7209 = +2.0 K`)**: sostituita la vecchia guardia `BUF - 1.5` con `Tgt ≥ EWT - 0.7 K` (`-1.9 K` sopra target) e `max_step_down = 1` in `APPROACH`, sbloccando la discesa graduale del `Shift` appena sale la OAT.
  - **PWA (`vitocal-remote-v60`)**: badge/stato live `🌅 Anticipo risveglio`, chip `· anticipo`, dettaglio tecnico `night_optimum_start`, help `home_comfort_night` e pillola boot aggiornati.

---

## Rilascio Precedente: `v59` (`23/12/2026`)
- **Audit Sicurezza PdC per Notte Auto Live + Restyling Moderno Home UI**:
  - **4 fix sicurezza backend (`scripts/autopilot.py`, `scripts/cloud_commander.py`)**:
    1. **Lock target `Auto` anti-oscillazione meteo** (`comfort_night_auto_locked_temp_c`): blocca la T notturna scelta a inizio notte contro gli aggiornamenti Open-Meteo ogni 3h; il bypass gelo live (`OAT ≤ -6.0 °C` o `night_min ≤ -7.0 °C` o `next_day_max < 0.0 °C`) rompe sempre il lock.
    2. **Guardia gelo Puffer / BPHE nel box freddo (`BUF ≤ 14.0 °C`)**: forza l'uscita immediata da `NIGHT_SETBACK_PAUSE` (anche in Manuale e prima dei 45m) pre-aprendo la Grundfos, e blocca nuovi ingressi finché `BUF ≤ 14.0 °C`.
    3. **Guardia `trim_k` post-pausa 3h** (`comfort_last_pause_exit_utc` + `slope_1h ≤ 0.05`): impedisce drift `+1 K` al mattino mentre la regressione 3h include ancora la coda notturna.
    4. **Soglia `-1.5 °C` calibrata (`est_drop ≥ 1.15`)**: evita risvegli anticipati alle 06:40 in brina su notti `+1.5 °C` con giornata mite/soleggiata.
  - **Restyling Home (`vitocal-remote-v59`)**: Hero card dark-glass unificata, bordi puliti (rimossi neon pesanti), nascosto maxi-bottone CTA quando la modalità è già attiva, nuovo **controllo segmentato 3 vie `Spenta | ✨ Auto | Manuale`** (`#homeNightSegCtrl`) con avviso scarto manuale `≥ 2.5 °C`, switch pillola moderno per `🚿 Acqua Calda` (`home-switch-track`), strip timer discreta se non programmata, help `home_comfort_night` e pillola boot aggiornati.

---

## Rilascio Precedente: `v58` (`23/12/2026`)
- **Fascia Notturna Ottimale (`22:30–08:30`), Temperatura Notturna Adattiva (`🤖 Auto` vs `🎛️ Manuale`) & Fix Trim Post-Pausa**:
  - **Backend (`scripts/autopilot.py`, `scripts/cloud_commander.py`)**: nuovi default **`22:30 → 08:30`** e `comfort_night_sched_mode = "auto"`, funzione `compute_recommended_night_temp_c` (`-1.0 / -1.5 °C` in base a meteo/sole/durata finestra, cap `-1.5 °C` per rientro sempre in `APPROACH`, bypass gelo polare `night_min ≤ -7 °C` o `next_day_max < 0 °C`), anti-pendolamento `v57.1` (`+0.3 °C` 1° ingresso, min `45m` pausa, dopo riavvio min `90m` marcia + `+0.5 °C`), e fix `and comp_was_heating` su `comfort_trim_k += 1` (evita drift `+1 K` al risveglio dopo pausa).
  - **PWA (`vitocal-remote-v58`)**: pillole `🤖 Auto (consigliata)` / `🎛️ Manuale` in `#homeNightConfigPanel`, riepilogo live `computeRecommendedNightTempClient` 1:1 con Python, stepper visibile solo in Manuale, help `home_comfort_night` aggiornato.

---

## Rilascio Precedente: `v57` (`23/12/2026`)
- **Fascia Notturna Personalizzabile con Pausa Reale (`NIGHT_SETBACK_PAUSE`)**:
  - **Backend (`scripts/autopilot.py`, `scripts/cloud_commander.py`, `scripts/cloud_logger.py`)**: 4 nuovi parametri opt-in (`comfort_night_sched_enabled=False`, `comfort_night_sched_temp_c=17.0`, `comfort_night_sched_start="23:00"`, `comfort_night_sched_end="08:00"`), helper `eval_comfort_custom_night_schedule` con **latch anti-falso-bypass** e **guardia risalita a freddo** (`SCHEDULED_WAIT`, `arrival_active_ramp`, `fast`, `PREHEAT_NORMAL`, o `T_in < base_t - 0.8` non latched), disattivazione automatica di `Eco Notte` quando abilitata, vera pausa PdC (`standby`/`dhw` + scarico puffer `20m/+8.5K` + Grundfos OFF) finché `T_in > T_notte + 0.1`, uscita predittiva/riavvio dolce, congelamento `trim_k`, transizione immediata via `cloud_commander.py` e logging target notturno in `cloud_logger.py`.
  - **PWA (`web/index.html`, `web/css/styles.css`, `web/js/commands.js`, `web/js/help.js`, `web/js/app.js`, `web/sw.js`)**: toggle `🌙 Temperatura Notturna` nella tab principale (`#homeComfortActivePanel`) con stepper `10.0–23.0 °C`, selettori `Dalle/Alle` (`00:00–23:30`), dirty-state integrato in `✅ Conferma e Invia`, help `home_comfort_night`, badge fase live `NIGHT_SETBACK_PAUSE` / `night_custom`, SW `vitocal-remote-v57`.

---

## Rilascio Precedente: `v56` (`22/12/2026`)
- **Modali scrollabili con chiusura sempre visibile (`web/index.html`, `web/css/styles.css`, `web/js/help.js`, `web/js/commands.js`)**: `#helpInfoModal`, `#comfortActivateModal` e `#settingsModal` passano a layout flex `has-scroll-body` (`max-height: calc(100dvh - ...)`), header e footer fissi, `.modal-scroll-body` indipendente (reset `scrollTop = 0`, blocco scroll sotto con `body.modal-open`), pillola rossa **`✕ Chiudi`** ben visibile e footer **`✕ Chiudi guida`**.
- **Accessibilità iPhone caratteri giganti**: rimosso `maximum-scale=1.0, user-scalable=no`, aggiunto `-webkit-text-size-adjust: 100%`, header/bottom-nav/badge/stepper/pillole rampa e card Energia resi fluidi con `flex-wrap`, `auto-fit`, `clamp(...)` e `.help-table-scroll` (zero overflow orizzontale su display stretti).

---

## Rilascio Precedente: `v55` (`22/12/2026`)
1. **Audit 7 giorni (`15–22/12`, `170 h`, `2.045` campioni)**:
   - Totali: `198.82 kWhₑ` (`55.62 €` variabili), `670.5 kWhₜ` netti, `COP = 3.37`, `15` cicli (`536 min/avvio`), `55` defrost espliciti + `7` nascosti, `5` recuperi olio, `heatingRod = +0 s`.
   - Individuati 9 stacchi `7209` (`60–185m`, tutti a `15–16 °C` e 0 a `18 °C`), aggravati dal floor `_solve_shift` non rigido (`23.7–24.3 °C`); `audit_strategy.py` li nascondeva per filtro `< 3600 s`.
   - Confermata pendenza equilibrio senza vicini sotto `≈ 0.76 K/°C` (vs `0.62` che saturava `trim_k` a `+3/+4 K`), e stallo `Eco Notte` durante la rampa `21/12` (`17.1 °C` per 8h).
2. **Aggiornamenti Codice & PWA (`v55`)**:
   - **Termodinamica & Autopilota (`scripts/autopilot.py`, `scripts/cloud_commander.py`)**: pendenza `0.76` + migrazione one-shot `trim_k - 2`; floor rigido **`≥ 24.8 °C`** in `_solve_shift`; bypass `Eco Notte` in risalita attiva e per `≤ 15.5 °C` (`OAT > +0.5 °C`); modalità rampa **`eco` (default, tetto anti-defrost `~36.0–37.2 °C` con margine `≥ +3.5 K` sopra `LWT_eq`)** vs **`fast` (`39.5 °C`, auto-reset a `eco`)**; **`LOW_LOAD_PAUSE`** (`10.0–15.5 °C`, `01:30–10:00`, `OAT > +0.5 °C`); **`SCHEDULED_WAIT`** (arrivo programmato con `hold` o `standby` + auto-accelerazione); step-down rapido `-2 K` uscendo da `PREHEAT_NORMAL` (`app_cd = 15m`).
   - **Modello ETA & Costo Hera calibrati**: `h_tot=0.265`, `k_rad=0.35`, `C_eff=25..30`, Silent cap `22–06`, `eff_frost_scale ≥ 0.85`, e **COP continuo basato su `LWT`, `OAT` e brina** (Python & JS allineati 1:1).
   - **Diagnostica (`web/js/synoptic.js`, `scripts/audit_strategy.py`)**: damping rapido `7209` su 3 campioni (`0.75/0.25`), fallback `M1` allineato (`-0.15 + 4.42*`, `eta 0.36/0.355/0.35`), finestra `7209` estesa a `240 min` (`< 14400 s`), fetch cloud live per `config/state/weather`.
   - **PWA parent-proof (`vitocal-remote-v55`)**: link `📖 Quanti gradi impostare?` con tabellina break-even (`19.5–21 / 18 / 15 / 12 / Away ~8 °C`), strip ETA/costo live (`#homeComfortEtaStrip`), selettore 3 pillole `🌿 Ottimizzato / ⚡ Rapido / 🗓️ Scegli arrivo` visibile solo in risalita (`gap ≥ 1.5 °C`) o pianificazione attiva (sincronizzato con `#comfortArrivalInput` in modale).

---

## Rilascio Precedente: `v54` (`15/12/2026`)
- Bolletta Hera reale (`0.27973 €/kWh` + `37.17 €/mese`), Puffer `150 L` ovunque, setpoint `10.0–25.0 °C` + canale grafici `_target_indoor_temp_c`, Oil Recovery 2-poll, boot splash con 12 pillole, `MAX_HOT_SAMPLES = 15000` e `git_maintenance.yml`.

---

## Prossimi Passi Aperti
- [x] **In loco (`P3`)**: misurata somma flussometri collettore = **`17.8 L/min`** (`1.07 m³/h`) in modalità Radiante (`H=3.1 m`). Prossima volta in box: spostare Grundfos su **Curva III** (attesi `~21.5–22 L/min`, `+23%` portata, `LWT -1..-1.5 K`, meno rischio `7209`).
- [ ] **In loco (`P4`)**: riallineare orologio WO1C.
- [ ] **Remoto (`P5`)**: validare comportamento al primo vero gelo `OAT ≤ -5 °C` e nuova soglia `10–12 °C`.
- [x] **Auto-pulizia Git Pack**: aggiunto `.github/workflows/git_maintenance.yml` (controllo settimanale automatico soglia `550 MB` con `--force-with-lease`).
