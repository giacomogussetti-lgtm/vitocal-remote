# PROJECT STATUS — VITOCAL REMOTE (`v69`)

> **Ultimo aggiornamento:** `23/12/2026` | **Versione PWA/SW:** `vitocal-remote-v69` | **Test Suite:** `88/88 PASS` + `check_web_js.py 100%`
> **Storico dettagliato `v1–v53`:** archiviato in `docs/PROJECT_STATUS_ARCHIVE_v1_v53.md` per ridurre il consumo di token.

---

## Stato Corrente del Sistema
- **Modalità attiva:** `comfort_home` (`enabled=True`, `T_target=18.0 °C`, `ACS=ON 45°C`, `Notte Auto 22:30–08:30`, `d6_err=0`, `cron=5m`, quota Viessmann `~45%`).
- **Impianto hardware verificato (`04–23/12`):** `AWBT-M-E-AC 111.A12`, Puffer **150 L**, Grundfos `ALPHA1 L 25-60 130` su **Curva III** dal **`23/12 15:19 CET`** (`~45 W`, `+23%` portata vs `17.8 L/min` su Radiante), Gewiss `6.5 kW`, `L1` attiva solo `22:20–05:50` (Silent Mode), `Cod.1`: `7204=430, 7209=20, 6040=0, 6008=70, 600D=4, 7902=0`.
- **Tariffa bolletta configurata:** Hera Ti Tutela Casa EE 24 - V16 (6 kW non res.) → **`0.27973 €/kWh`** variabile + **`37.17 €/mese`** (`1.22 €/g`) fissi IVA/accise incluse.

---

## Rilascio Corrente: `v69` (`23/12/2026`)
- **Fix target/Shift Comfort, guardia `day_preheat`/ACS, falso `Recupero Olio`, micro-glitch ViCare UI & Grundfos Curva III**:
  1. **`scripts/cloud_commander.py` (`autopilot_update_comfort_targets`)**: quando si aggiornano solo ACS o Notte (senza cambiare `comfort_target_temp_c` né `comfort_ramp_mode`), preserva `Shift`/`SP`/`comfort_last_curve_write_utc` e `day_preheat`, evitando i tagli spuri visti alle `12:50` (`+3 → +1`) e `14:05` (`+3 → +2`). Negli altri casi passa `prev_phase`/`current_shift` e applica guardia `EWT 7209`.
  2. **`scripts/autopilot.py`**: `trim_k += 1` usa `min(base_target_eval, eff_target_t)` (niente drift da `day_preheat +0.3 °C`) ed è bloccato durante ACS attiva o entro `90 min` da uno `Shift` in discesa; rinviate le scritture `Shift` durante carica ACS (`is_dhw_now`).
  3. **Falso `Recupero Olio` + Epoch Grundfos Curva III (`0.045 kW` dal `23/12 14:19Z`)**: `detect_oil_recovery_events` (Python/JS) abortisce ora su blackout/offline o ACS entro `16 min` (rimosso falso `15:15`). Aggiornato `gf_kw` da `0.030` a `0.045 kW` post-`2026-12-23T14:19:00Z` in `storage/analytics.py`, `web/js/analytics.js`, `web/js/charts.js` e `web/js/synoptic.js`.
  4. **Micro-glitch ViCare (`web/js/app.js`, `web/js/commands.js`, `web/js/synoptic.js`)**: introdotto `resolveLiveDisplaySample` così un singolo poll `unreachable` (`≤ 12 min`, BTicino live) non scatena banner rosso OFFLINE né `--` in Sinottico/Home, mostrando banner ambra + `· ⏳ ritardo ViCare`. Mappati `NIGHT_SETBACK_PAUSE`/`LOW_LOAD_PAUSE` → `PAUSA NOTTE 🌙` e `SCHEDULED_WAIT` → `ATTESA ARRIVO 🗓️`. Bump SW **`vitocal-remote-v69`**.

---

## Rilascio Precedente: `v68` (`23/12/2026`)
- Sostituita la battuta `19.0 °C` (`skeptic`) poco incisiva con **`«19 gradi?! Ma almeno un pile e le calze di lana ve li siete messi?»`** e bump SW **`vitocal-remote-v68`**.

---

## Rilascio Precedente: `v67` (`23/12/2026`)
- **"Donatina Meter" (`web/icons/mood/mood-01-saint.webp`..`mood-10-inferno.webp`, `170.8 KB`)**: 10 ritratti Nano Banana 3 (sorgenti raw escluse via `.gitignore`), stage `#homeMamaStage` con fumetto cliccabile sopra il dial `#cardHomeComfort` + banner giudicanti `#cmdConfirmMamaBox`/`#comfortActMamaBox`. Rimossa card ridondante `#homeEnergyQuickCard`.

---

## Rilasci Precedenti (`v54–v66`, sintesi)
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
- [ ] **In loco (`P4`)**: riallineare orologio WO1C.
- [ ] **Remoto (`P5`)**: validare comportamento al primo vero gelo `OAT ≤ -5 °C` e nuova soglia `10–12 °C`.
- [x] **Auto-pulizia Git Pack**: aggiunto `.github/workflows/git_maintenance.yml` (controllo settimanale automatico soglia `550 MB` con `--force-with-lease`).
