# PROJECT STATUS — VITOCAL REMOTE (`v54`)

> **Ultimo aggiornamento:** `15/12/2026` | **Versione PWA/SW:** `vitocal-remote-v54` | **Test Suite:** `72/72 PASS` + `check_web_js.py 100%`
> **Storico dettagliato `v1–v53`:** archiviato in `docs/PROJECT_STATUS_ARCHIVE_v1_v53.md` per ridurre il consumo di token.

---

## Stato Corrente del Sistema
- **Modalità attiva:** `comfort_home` (`enabled=True`, `T_target=16.0 °C`, `ACS=OFF 10°C`, `d6_err=0`, `cron=5m`, quota Viessmann `~40%`).
- **Impianto hardware verificato (`04–07/12`):** `AWBT-M-E-AC 111.A12`, Puffer **150 L**, Grundfos `ALPHA1 L 25-60 130` (Pressione Costante Radiante), Gewiss `6.5 kW`, `L1` attiva solo `22:20–05:50` (Silent Mode), `Cod.1`: `7204=430, 7209=20, 6040=0, 6008=70, 600D=4, 7902=0`.
- **Tariffa bolletta configurata:** Hera Ti Tutela Casa EE 24 - V16 (6 kW non res.) → **`0.27973 €/kWh`** variabile + **`37.17 €/mese`** (`1.22 €/g`) fissi IVA/accise incluse.

---

## Rilascio Corrente: `v54` (`15/12/2026`)
1. **Audit completo 8 giorni (`07–15/12`) & verifiche fisiche**:
   - Verificata convergenza `H_tot ≈ 250–310 W/K` (4 finestre indipendenti `16/18/20.5 °C`), modulazione reale fino al **`30%`** (`COP 3.74` @ `16.2 °C`), zero stacchi `7209` (`0` su `192 h`), `heatingRod = +0 s`.
   - Risolto mistero click relè BTicino notte `11–12/12`: nessun bug di rinnovo (12/13 notti perfette senza drop); interventi manuali a muro (`18.0/17.5/16.0/9.5 °C`) seguiti da `ap_comfort_bticino_reassert` ogni 5 min.
   - Risolto "overshoot" ACS `12/12 16:01–16:31` (`47.8 °C` su `SP 45 °C`): causato dalla nostra funzione `ACS Pre-Sera` (`15:00–16:30`, `+2 °C → 47 °C`) + `+0.8 °C` inerzia fisiologica serpentina.
   - Simulazione H24 vs ON/OFF: a casa abitata (`18–20.5 °C`) spegnere di notte costa `+12%..+33%` in più; il vero risparmio a casa vuota è scendere a **`10–12 °C`** (`-35%..-50%`) o `away_antifrost` (`8 °C`).
2. **Aggiornamenti Codice & PWA (`v54`)**:
   - **Bolletta Hera reale** (`0.27973 €/kWh` + `37.17 €/mese` fissi) in `web/js/analytics.js`, `web/js/app.js`, `storage/analytics.py`, `scripts/audit_strategy.py`.
   - **Puffer 150 L** aggiornato ovunque (`synoptic.js`, `charts.js`, `app.js`, `analytics.js`, `help.js`, `storage/analytics.py`, `audit_strategy.py`, `autopilot.py`, `thermal_model.py`, `ui/main_window.py`, `ui/synoptic_widget.py`).
   - **Setpoint Casa Richiesto (`10.0–25.0 °C`)**: abbassato minimo da `16.0 → 10.0 °C` in `commands.js`, `cloud_commander.py`, `autopilot.py`; salvato campo `target_indoor_temp_c` in `models/telemetry.py` + `cloud_logger.py`; aggiunto canale `_target_indoor_temp_c` nei Grafici (`charts.js`).
   - **Riconoscimento Picchi Defrost / Recupero Olio**: supporto plateau 2-poll (`6–10 min`, `30→74→75→30%`) + Silent `≥ 62%` + dedup `15 min` + firma `T_suc ≥ 18 °C` per Defrost (allineati Python & JS: 11/11 recuperi olio su 8 giorni!).
   - **Boot Splash PWA pulito**: rimossa `splash-boot.jpg`, sostituita da sfondo SCADA + **12 pillole rotanti su consumi e utilizzo app** (`index.html`, `styles.css`, `app.js`, `sw.js`).
   - **Rotazione Log & Riduzione Token**: `MAX_HOT_SAMPLES = 15000` (~52 gg, `< 2 MB` gzip) in `cloud_logger.py`; compattati `AGENTS.md` (`111 → 6 KB`) e `PROJECT_STATUS.md` (`120 → 3 KB`) con archiviazione storica in `docs/`.

---

## Prossimi Passi Aperti
- [x] **In loco (`P3`)**: misurata somma flussometri collettore = **`17.8 L/min`** (`1.07 m³/h`) in modalità Radiante (`H=3.1 m`). Prossima volta in box: spostare Grundfos su **Curva III** (attesi `~21.5–22 L/min`, `+23%` portata, `LWT -1..-1.5 K`, meno rischio `7209`).
- [ ] **In loco (`P4`)**: riallineare orologio WO1C.
- [ ] **Remoto (`P5`)**: validare comportamento al primo vero gelo `OAT ≤ -5 °C` e nuova soglia `10–12 °C`.
- [x] **Auto-pulizia Git Pack**: aggiunto `.github/workflows/git_maintenance.yml` (controllo settimanale automatico soglia `550 MB` con `--force-with-lease`).
