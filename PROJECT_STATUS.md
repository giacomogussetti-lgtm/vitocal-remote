# PROJECT STATUS — VITOCAL REMOTE (`v68`)

> **Ultimo aggiornamento:** `23/12/2026` | **Versione PWA/SW:** `vitocal-remote-v68` | **Test Suite:** `87/87 PASS` + `check_web_js.py 100%`
> **Storico dettagliato `v1–v53`:** archiviato in `docs/PROJECT_STATUS_ARCHIVE_v1_v53.md` per ridurre il consumo di token.

---

## Stato Corrente del Sistema
- **Modalità attiva:** `comfort_home` (`enabled=True`, `T_target=18.0 °C`, `ACS=OFF 10°C`, `d6_err=0`, `cron=5m`, quota Viessmann `~43%`).
- **Impianto hardware verificato (`04–07/12`):** `AWBT-M-E-AC 111.A12`, Puffer **150 L**, Grundfos `ALPHA1 L 25-60 130` (Pressione Costante Radiante), Gewiss `6.5 kW`, `L1` attiva solo `22:20–05:50` (Silent Mode), `Cod.1`: `7204=430, 7209=20, 6040=0, 6008=70, 600D=4, 7902=0`.
- **Tariffa bolletta configurata:** Hera Ti Tutela Casa EE 24 - V16 (6 kW non res.) → **`0.27973 €/kWh`** variabile + **`37.17 €/mese`** (`1.22 €/g`) fissi IVA/accise incluse.

---

## Rilascio Corrente: `v68` (`23/12/2026`)
- Sostituita la battuta `19.0 °C` (`skeptic`) poco incisiva con **`«19 gradi?! Ma almeno un pile e le calze di lana ve li siete messi?»`** e bump SW **`vitocal-remote-v68`**.

---

## Rilascio Precedente: `v67` (`23/12/2026`)
- **"Donatina Meter" — 10 ritratti espressivi in base al setpoint & popup di conferma giudicanti**:
  - Generati con Nano Banana 3 (`gemini-nano-banana-3`) partendo dalle foto reali locali (ora escluse da Git via `.gitignore`: `immagini per popup/`) **10 ritratti coerenti `320×320` WebP** (`web/icons/mood/mood-01-saint.webp` … `mood-10-inferno.webp`, **`170.8 KB` totali**) dalla beatitudine con aureola (`≤ 14.5 °C`) alla soglia felice (`18.0 °C`), side-eye (`18.5 °C`), occhiali abbassati (`19.0 °C`), nuvoletta (`19.5 °C`), fumo (`20.0–20.5 °C`) fino al **drago sputa-fiamme (`≥ 21.0 °C`)**.
  - **Termostato Home (`#homeMamaStage`)**: sopra il dial di `#cardHomeComfort`, avatar reattivo con animazioni dedicate (`pop` / `warn` / `rage` / glow inferno), fumetto ironico cliccabile per cambiare battuta e badge fascia `#homeTempMoodBadge` preservato. Preload automatico di tutte le 10 immagini.
  - **Popup di conferma giudicanti (`#cmdConfirmMamaBox`, `#comfortActMamaBox`)**: mostrano l'espressione e la battuta di Donatina (con frasi extra se stai *alzando* a `≥ 18.5 °C`) in `#commandConfirmModal` e `#comfortActivateModal`. Rimossa inoltre la card ridondante `Consumi & Rendimento` (`#homeEnergyQuickCard`) in fondo a `#tab-home` (già coperta dal tab `Energia`). Bump SW **`vitocal-remote-v67`** (tutti i 10 WebP in precache).

---

## Rilascio Precedente: `v66` (`23/12/2026`)
- **Barra di conferma contestuale inline in `RISCALDAMENTO CASA`**: rimosso `#homeComfortDirtyBar.is-floating` dal fondo dello schermo e introdotti 3 slot `.home-dirty-slot` (`#homeComfortTempDirtySlot`, `#homeComfortNightDirtySlot`, `#homeComfortDhwDirtySlot`) così `↺ Annulla / ✅ Conferma e Invia` compaiono subito sotto il controllo appena modificato (termostato/rampa, riduzione notturna o acqua calda), con riepilogo compatto (`#homeComfortDirtySummary`) solo quando ci sono modifiche multiple. Stile unificato anche su `#homeSummerDirtyBar`. Bump SW **`vitocal-remote-v66`**.

---

## Rilascio Precedente: `v65` (`23/12/2026`)
- Aggiornata etichetta badge fascia `17.0–18.5 °C` (`getHomeTempMood`) in **`🏡 Clima mite · Assenza 1–2 giorni (ideale SOLO per Donatina)`** + bump SW **`vitocal-remote-v65`**.

---

## Rilascio Precedente: `v64` (`23/12/2026`)
- **Refactoring Home, Guida Gradi dedicata, calibrazione ETA piccoli scarti & audit italiano/obsoleti su tutta l'app**:
  - **Gerarchia annidata**: `#cardHomeDhw` (`🚿 Acqua calda (docce)`) spostata **dentro** `#homeComfortActivePanel` dentro **`🔥 RISCALDAMENTO CASA`** (`.home-nested-dhw-card`), accanto a `🌙 Riduzione notturna`, evitando ambiguità con `SOLO ACQUA CALDA (Estate)`.
  - **Italiano naturale**: `Stessa del giorno | ✨ Automatica | 🎛️ Manuale`, badge fascia `Mantenimento / Casa tiepida / Clima mite / Comfort ideale in casa / Caldo intenso`, `tocca l'interruttore per accenderla`, `PASSA A CASA VUOTA`.
  - **Modale dedicata `#tempGuideModal`** (`#btnOpenTempGuideModal`) con tabellina 1-tap `Imposta` e stima pulita separata dall'help breve `home_mode_comfort`.
  - **Fix fisica ETA & `"Domani"` (`scripts/autopilot.py`, `web/js/commands.js`)**: scala `C_eff` + floor `APPROACH` per piccoli scarti (`gap < 2.8 °C`, `17.5 → 18.0 °C` scende da `10–12h` a `~2h` reali), guard `start_temp_c < t_now`, `"Dom"` → `"Domani"`, pre-sera ACS dinamico (`base + 2`), orari Auto `22:30–08:30` ovunque.
  - **Audit `help.js` / `app.js` / modali**: aggiornati `sonde_rod` (`06/12`: `7902=0`, `L1` solo notte), floor `30%/38%`, limiti `24.5–26.5 °C`, `BOOT_TIPS`, `modal-open` + `Escape` globale, `btnHomeActivateComfort` delega a `btnHomeApplyTargets`. SW **`vitocal-remote-v64`**, **`test_85` PASS (`85/85`)**.

---

## Rilascio Precedente: `v63` (`23/12/2026`)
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

## Rilasci Precedenti (`v54–v58`, sintesi)
- **`v58`**: default `22:30–08:30` & `comfort_night_sched_mode="auto"` (`-1.0 / -1.5 °C`), fix `trim_k` post-pausa.
- **`v57`**: fascia notturna opt-in (`NIGHT_SETBACK_PAUSE`, latch anti-bypass, guardia risalita a freddo).
- **`v56`**: modali `has-scroll-body` (`100dvh`, `✕ Chiudi` rossa) e accessibilità caratteri grandi iOS.
- **`v55`**: audit 7 gg, pendenza `0.76`, floor `24.8 °C`, `eco/fast`, `LOW_LOAD_PAUSE`, `SCHEDULED_WAIT`, `audit_strategy` 240m.
- **`v54`**: bolletta Hera reale (`0.27973 €/kWh` + `37.17 €/mese`), puffer `150 L`, `10–25 °C`, Oil 2-poll, boot splash, `git_maintenance.yml`.

---

## Prossimi Passi Aperti
- [x] **In loco (`P3`)**: misurata somma flussometri collettore = **`17.8 L/min`** (`1.07 m³/h`) in modalità Radiante (`H=3.1 m`). Prossima volta in box: spostare Grundfos su **Curva III** (attesi `~21.5–22 L/min`, `+23%` portata, `LWT -1..-1.5 K`, meno rischio `7209`).
- [ ] **In loco (`P4`)**: riallineare orologio WO1C.
- [ ] **Remoto (`P5`)**: validare comportamento al primo vero gelo `OAT ≤ -5 °C` e nuova soglia `10–12 °C`.
- [x] **Auto-pulizia Git Pack**: aggiunto `.github/workflows/git_maintenance.yml` (controllo settimanale automatico soglia `550 MB` con `--force-with-lease`).
