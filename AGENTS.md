# MEMORIA PERSISTENTE DI PROGETTO: GESTIONALE VITOCAL 111-S & BTICINO SMARTHER

> **ATTENZIONE PER QUALSIASI AGENTE AI (NUOVE CHAT E SUB-AGENTI):**
> Questo file è la memoria centrale del progetto. Quando inizi una nuova conversazione, leggi questo documento prima di fare qualsiasi modifica. **Regola fondamentale:** ogni volta che implementi nuove funzioni o risolvi problemi, AGGIORNA sempre questo file e `PROJECT_STATUS.md`.

---

## 1. CONTESTO DELL'IMPIANTO FISICO (Abitazione di Montagna - Zona Climatica E)
L'abitazione è una seconda casa di montagna non presidiata nei giorni feriali (abitata tipicamente nelle festività principali), soggetta a rigide temperature invernali e rischio gelo per radiante e tubazioni.
- **Disposizione edificio & involucro**: IDU e Puffer 200 L si trovano nel box al piano terra; sopra il box insistono due appartamenti intermedi e al 3° livello (ultimo piano mansardato) si trova l'appartamento gestito (~120 m², privo di cappotto termico, pareti perimetrali e tetto esposti all'esterno).
- **Unità Esterna (ODU)**: posizionata su terrapieno dietro al box, rialzata rispetto all'IDU di circa $\Delta H \approx 7\text{ m} \pm 2.5\text{ m}$.
L'impianto è idraulicamente disaccoppiato in due sottosistemi tramite un **Puffer parallelo da 200 litri**:

1. **Circuito Primario (PdC <-> Puffer)**:
   * **Pompa di Calore**: Viessmann Vitocal 111-S split (AWBT-E-AC 111.A16, 11 kW nominali, refrigerante R410A) con bollitore ACS integrato e resistenza elettrica di backup integrata (`heatingRod` a 2 stadi).
   * **Centralina**: Vitotronic 200 tipo WO1C collegata a Vitoconnect Optolink ViCare.
   * **Dispositivo reale nel cloud Viessmann**: `CU401B_S_64` (Device tipo `heating`, 193 features hardware).
   * **Regolazione**: Curva climatica con Inclinazione (Slope) = 0.6, Livello (Shift) = 0, mandata max 40 °C. Setpoint Normale/Ridotta = 12 °C (o 10 °C baseline).
2. **Circuito Secondario (Puffer <-> Pavimento)**:
   * **Rilancio**: Circolatore Grundfos (modello esatto da confermare a vista, tipo UPM3/ALPHA1 L, attualmente su curva Radiante) che pesca dal puffer 200 L e alimenta direttamente l'intero pavimento radiante (~120 m², **unica zona aperta senza testine né valvole di zona**).
   * **Termostato Ambiente**: BTicino Smarther (modello `BNS`, firmware 40) installato in "Corridoio".
   * **Comando**: Il consenso ON/OFF del termostato comanda direttamente il circolatore di rilancio.
3. **Criticità Termodinamica & Regola di Rigore**:
   * Se la Grundfos è spenta, la PdC da 11 kW satura rapidamente i soli 200 L di puffer e lavora a cicli brevi ad alto consumo.
   * Il sistema software orchestra cicli sincronizzati lunghi nelle ore calde ad alto COP + scarico finale del puffer.
   * **Regola ferrea (Zero Supposizioni)**: non trattare come certezze grandezze idrauliche non misurate (es. rapporto esatto di portata secondario/primario o curva esatta pompa non ancora letta da etichetta). Prima di ogni tuning strategico eseguire `python scripts/audit_strategy.py`.

---

## 2. REGOLE ARCHITETTURALI E PITFALLS DA EVITARE ASSOLUTAMENTE

### A. Pitfall Viessmann ViCare API:
1. **Selezione Dispositivo Hardware**:
   * Quando chiami `vicare.devices`, l'indice 0 è il gateway `Heatbox3` (tipo `vitoconnect`).
   * `dev.asHeatPump()` NON lancia eccezioni neanche sui gateway! **Non fidarsi di `dev.asHeatPump()` da solo**.
   * Bisogna **sempre** cercare il dispositivo con `dev.getDeviceType() == 'heating'` o ruolo `'type:heatpump'` / `'interface:circuit;heating'` (che è `CU401B_S_64`).
2. **Metodi Feature Dump**:
   * La chiamata `dev.service.fetch_all_features()` richiede obbligatoriamente `dev.accessor` come argomento: `dev.service.fetch_all_features(dev.accessor)`.
   * **Sensori e Modulazione Compressore & Nomenclatura Ufficiale WO1C (`documenti esterni/Vitotronic 200-WO1C Service Instructions.pdf`, 6150133 GB, 9/2020 — Controller `[7]/[7-1]`, p. 22–25, 152–154)**:
     - **ATTENZIONE TERMINOLOGIA VIESSMANN**: nel cloud ViCare e nella WO1C, **`primaryCircuit` (`PRIMAERQUELLE1`) = Aria Esterna / Evaporatore ODU** (`heating.primaryCircuit.sensors.rotation` = **Ventola ODU %** Fig. 33 Pos. K, `0%` in defrost, `76%` in Silent Mode `22:00`; `heating.primaryCircuit.sensors.temperature.supply` = aria ingresso ODU Pos. H; `return` = `notConnected`).
     - **`secondaryCircuit` (`SEK_PUMPE1`) = Acqua Condensatore IDU ↔ Puffer 200 L** (pompa interna IDU Fig. 5 Pos. D, parametri `7340/7343/735A`, `LWT`/`EWT` e `heatingRod` S1/S2; i `%` PWM di `SEK_PUMPE1` non sono esposti come sensore continuo ViCare ma compaiono su display locale Pos. U e negli eventi `logbook`).
     - **`HC1/A1` (`circuits.0`) = Puffer 200 L ↔ Pavimento Radiante** (rilancio esterno Grundfos sotto BTicino Smarther).
     - Inverter Hz e RPM ventola NON sono esposti via Cloud ViCare (confinati nel bus interno WO1C/Modbus).
     - **Modulazione reale compressore (0-100%)**: `heating.compressors.0.sensors.power`. Classi carico (`C1..C5`, `heating.compressors.0.statistics.load`): da manuale p. 144 Fig. 28 rappresentano ore per fascia di **$\Delta TV = T_{\text{cond}} - T_{\text{evap}}$** (`<25 / 25–32 / 32–41 / 41–50 / >50 K`), NON `%` inverter; la frequenza esatta `Hz (/s)` e `SEK_PUMPE1 %` (`Pos. U`) sono leggibili localmente su display `Fig. 33` (p. 152–154).
     - Pressione gas caldo ($\text{bar}_a$): `heating.sensors.pressure.hotGas`. Circuit frigo: `heating.sensors.temperature.hotGas`, `liquidGas`, `suctionGas`. COP live: `heating.cop.heating`, `dhw`, `total`.
     - **Defrost & `heatingRod` da manuale `6150133 GB`**: `5010` non ha effetto su `111-S` (p. 217); **`Defrost integral`** (p. 131) è `10–35 K·min` su `EWT` freddo vs `40–70 K·min` su `EWT` caldo; **`AA Cancel defrost`** (p. 100) ferma il compressore finché `LWT ≥ 15 °C` solo se l'acqua condensatore scende sotto soglia antigelo; antigelo Standby (p. 60) attivo a `OAT < 1 °C` o `LWT < 5 °C` fino a `LWT > 15 °C`; **`heatingRod`** (`7900=1/3`, `7902=1`, fascia attiva, `OAT < 790B`, `LWT < Tgt-2K`, integrale `> 7312`, ritardo `7905`, cap stadi `7907`, p. 45–46, 233–239) bypassa i criteri normali in emergenza antigelo; **`AB Instant.htg wtr heater`** (p. 45, 101) non scatta finché il compressore mantiene `ΔT ≥ 1 K`. Nota `comfort_home`: la precedente fascia `00:00–23:50` (+ drift orologio WO1C) causò lo stacco `23:45–23:55` del `01/12`; ora `set_heating_schedule_simple` supporta `end="24:00"` (con fallback a `23:50`) e `_run_comfort_home_tick` aggiorna automaticamente via `comfort_schedule_24h_applied`.
4. **Caching PyViCare e Verifica Read-Back Scrittura**:
   * `ViCareCachedService` mantiene una cache in memoria di 60 secondi per tutte le letture.
   * Quando si invia un comando di scrittura (`setNormalTemperature`, `setReducedTemperature`, `setHeatingCurve`), chiamare sempre `device_config.service.clear_cache()` prima del read-back per evitare falsi mismatch con il valore vecchio memorizzato nella cache.
5. **Ordine Parametri `setHeatingCurve` in PyViCare**:
   * **ATTENZIONE CRITICA**: In PyViCare la firma del metodo è `circuit.setHeatingCurve(shift, slope)` (Shift PRIMA, Slope SECONDO!).
   * Passare sempre argomenti espliciti con keyword: `circuit.setHeatingCurve(shift=int(shift), slope=round(float(slope), 1))` per evitare che lo slope venga convertito a zero.
6. **Curva Climatica, Riferimento Temperatura Normale ($T_{\text{normale}}$) e Sensore di Regolazione Puffer**:
   * La curva climatica Viessmann è ancorata alla Temperatura Ambiente Desiderata (Normale/Ridotta):
     $LWT = T_{\text{normale}} + \text{Shift} + \text{Slope} \cdot 1.83 \cdot (T_{\text{normale}} - OAT)^{0.8}$
   * **Logica reale di regolazione WO1C su questo impianto (Verificata su 175 campioni stazionari 21/11 + 4 picchi 21/11 & 24/11 + manuale WO1C `7200/7203/7209`)**:
     - **Regime stazionario & Riaccensione (`7200 = 1`, `7203 ≈ 5.0 K`)**: la Vitotronic WO1C regola sulla **sonda superiore Puffer (`T_buffer_top`)** rispetto al target della curva (con `OAT` smorzata interna ~2–3h). A regime piatto (21/11 `13:00–15:55`, 175 campioni): `BUF − Target = +0.45 K`, `LWT − Target = +1.46 K`, `EWT − Target = −1.37 K`. La riaccensione avviene esattamente quando `BUF` scende a `Target − 4.9..5.0 K` (parametro `7203` di fabbrica = `5.0 K`; provato alle `14:25:39` del 24/11 con `BUF = 19.5 °C` vs `Target = 24.4 °C`, mentre `EWT` era `20.9 °C` e `LWT` `21.5 °C`).
     - **Ritardo di modulazione (~10–12 min)**: sui transitori da freddo o post-defrost, il regolatore PI WO1C accumula integral wind-up (`81–88%`) e inizia a frenare solo `~10–12 min` dopo il superamento del target (~`-2%/min`).
     - **Stacco di carica completa (`7209`, verificato su tutti i 4 picchi)**: il compressore NON stacca sul solo overshoot temporaneo di `BUF_top` finché il ritorno `EWT` (fondo puffer) resta sotto target (21/11 `11:55` `BUF +3.1 K / EWT −0.4 K` → resta ON; 24/11 `13:27` `BUF +2.9 K / EWT −0.2 K` → resta ON; 24/11 `15:17` `BUF +2.2 K / EWT +0.1 K` → resta ON). Stacca in pausa termostatica (`heating → pause → off`, 24/11 `14:11`) quando l'intero puffer è saturo testa-fondo (**`BUF ≥ Target + 2.7 K` E `EWT ≥ Target`** con `OAT` smorzata stabilizzata). Per questo la guardia anti-stacco di `autopilot.py` verifica sia `BUF <= candidate + 1.0 K` sia `EWT <= candidate - 0.8 K`.
   * **Contatore guasti e logbook WO1C**: `device.messages.errors.counter.d6` conta gli errori attivi (`0` = nessun guasto). `device.messages.logbook` usa nomi di errore/stato rimappati dal cloud ViCare con etichette fuorvianti (`Inverter_CPU_error`, `Inverter_Under_voltage`) anche su normali transizioni di fine defrost o fine fascia oraria (`KAELTEKR_UMKEHR`, `VERDICHTER1`, `SEK_PUMPE1`); fare sempre fede all'attore + `status` e a `d6`.
   * **Pressione gas caldo**: `heating.sensors.pressure.hotGas` è **pressione assoluta ($\text{bar}_a$)** (verificata a riposo contro la curva di saturazione NIST R410A).
   * Il widget `ui/heating_curve_widget.py` visualizza esplicitamente la linea di riferimento violetta per $T_{\text{normale}}$, il badge informativo e calcola i punti coerentemente con il setpoint reale impostato sulla macchina.

### B. Pitfall BTicino / Netatmo Energy API:
1. **OAuth2 Scopes per BTicino Smarther**:
   * `read_thermostat` e `write_thermostat` funzionano SOLO sui termostati bianchi a marchio Netatmo!
   * Per il **BTicino Smarther** (tipo modulo `BNS`, MAC `00:03:50:...`) i soli scope validi sono:
     `read_smarther` e `write_smarther`.
   * Se usi gli scope errati, `/homesdata` restituisce la stanza "Corridoio" ma con `modules: []` vuoto e temperature `None`.
2. **Grant Type Password Bloccato da WAF**:
   * Le chiamate OAuth direct password su `api.netatmo.com` sono bloccate con 403 da Cloudflare.
   * Si DEVE usare `NETATMO_REFRESH_TOKEN` generato dalla sezione "Token generator" del portale [dev.netatmo.com/apps](https://dev.netatmo.com/apps).
3. **Cache Token Invalidation**:
   * Il connettore `api/bticino.py` usa una cache su file in `data/netatmo_token.json`. Se l'utente aggiorna il refresh token in `.env`, eliminare la cache per forzare la rigenerazione dell'access token con i nuovi permessi.
4. **Rilevamento Pompa Grundfos**:
   * Il consenso Grundfos corrisponde a `heating_power_request > 0` o `boiler_status == True` nel JSON del modulo/stanza.
5. **Endpoint di Scrittura Setpoint / Modalità (Risolto Errore 403 Code 13)**:
   * **NON** usare `POST /api/setroomthermpoint`! Netatmo Energy API restituisce errore `403 Forbidden: {"code": 13, "message": "Operation is forbidden"}` perché tale endpoint è riservato ai dispositivi Energy puri (`NATherm1`, `NRV`).
   * Per il **BTicino Smarther (`BNS`)** si DEVE usare l'endpoint Legrand Home + Control:
     `POST https://api.netatmo.com/api/setstate`
     con payload:
     `{"home": {"id": "<home_id>", "rooms": [{"id": "<room_id>", "therm_setpoint_mode": "manual", "therm_setpoint_temperature": 7.0, "therm_setpoint_end_time": <ts>}]}}`
     oppure `"therm_setpoint_mode": "home"` (per tornare al programma) / `"hg"` (antigelo).
6. **Gestione Error Code 6 (`device_unreachable`) in `/homestatus`**:
   * Se il termostato cade momentaneamente dal Wi-Fi o è in sleep radio, la risposta JSON contiene `"errors": [{"code": 6}]` e `rooms: []` è vuoto.
   * `api/bticino.py` usa una cache `last_status` per evitare che la telemetria inserisca valori `None` o salti a zero nei grafici temporali.
7. **Continuità Tracce e Prevenzione Gap nei Grafici**:
   * In `ui/main_window.py`, `FetchDataWorker` esegue un fallback sull'ultimo record valido presente in SQLite nel caso in cui un campionamento non riceva risposta, impedendo l'inserimento di righe `NULL`.
   * Le tracce `pyqtgraph` utilizzano `connect="finite"` per interpolare e congiungere i punti validi con linee continue.
8. **Rilevamento Pompa Grundfos e Regola Termodinamica $T_{setpoint} \le T_{ambient}$**:
   * Quando il setpoint viene abbassato sotto la temperatura ambiente (es. da 12.0 °C a 7.0 °C con stanza a 7.8 °C), i server Netatmo impiegano 60-120 secondi a sincronizzare lo spegnimento del relè fisico dal modulo Smarther.
   * `api/bticino.py` applica un controllo di coerenza fisica: se $T_{setpoint} \le T_{indoor}$, `grundfos_pump_active` è impostato a 0, evitando falsi positivi da ritardo cloud.
   * In `ui/main_window.py`, le bande verticali gialle di delimitazione delle regioni `LinearRegionItem` sono azzerate con `pen=null_pen` e `hoverPen=null_pen`, lasciando solo la campitura colorata pulita (verde per Grundfos, ambra per compressore) che si chiude esattamente sull'ultimo istante in cui il dispositivo era attivo.
9. **Snap Magnetico del Cursore su Asse X (`_on_chart_mouse_moved`)**:
   * Per evitare letture su valori interpolati astratti tra un prelievo e l'altro, il cursore verticale `crosshair_v` aggancia via `bisect` la coordinata temporale esatta del campione reale più vicino.
   * L'HUD superiore visualizza il codice `📍 Campione #id` e i valori effettivi registrati a database in quell'istante.
10. **Evidenziazione Dinamica Tracce & Badge Fluttuante (`_apply_curve_highlight`)**:
   * Quando il puntatore si trova entro 28 px da una curva, la traccia si ispessisce a 4.5 px con `zValue=100` e punti ingranditi, mentre le altre curve si attenuano leggermente in trasparenza.
   * Un badge `pg.TextItem` con marker `pg.ScatterPlotItem` compare sopra il punto per visualizzare il nome della traccia e il valore esatto registrato.

### C. Ergonomia UI, Stepper, Reset e Finestre di Conferma:
1. **Hitbox Spinbox Qt**:
   * Quando si applica padding a `QSpinBox` / `QDoubleSpinBox`, definire sempre esplicitamente `::up-button` e `::down-button` con larghezza (es. 24px) e `subcontrol-origin: border` per evitare click a vuoto o freccette offsettate.
   * Affiancare sempre pulsanti stepper fisici `[-]` e `[+]` (`.btn-step`) a ogni controllo numerico.
2. **Pulsanti Reset `↺` & LED di Stato**:
   * Ogni parametro (Slope, Shift, Temp Normale, Temp Ridotta, Setpoint BTicino) dispone di un tasto di reset `↺` per ripristinare il valore attualmente salvato sulla macchina.
   * I LED (`🟢 Sincronizzato` / `🟠 Modifica in sospeso`) tracciano in tempo reale se il valore a video differisce da quello confermato dall'hardware.
3. **Conferma Modale Obbligatoria prima dell'Invio**:
   * Nessun comando di scrittura verso Viessmann o BTicino deve partire senza un `QMessageBox.question` di riepilogo con pulsante di default su `No`.

### D. Architettura Cloud Logging GitHub Actions & cron-job.org (24/7 Headless):
1. **Orchestrazione Ibrida e Bypass Limitazioni Cron**:
   * Repository GitHub collegato: `giacomogussetti-lgtm/vitocal-remote`.
   * Per evitare i ritardi imprevedibili (20-45 min) dello scheduler `cron` interno dei runner gratuiti di GitHub, il campionamento è pilotato via HTTPS da `cron-job.org` tramite `POST .../dispatches` con token PAT (`workflow_dispatch`).
   * Esegue `scripts/cloud_logger.py`, che interroga Viessmann e BTicino (1 sola chiamata ciascuno) e fa append a `data/cloud_telemetry.jsonl`.
   * Il workflow gestisce la concorrenza con `concurrency: group: telemetry-logger`, impedendo sovrapposizioni.
   * Consumo API: a 10-15 minuti di intervallo, consumo Viessmann 96-144 chiamate/giorno su 1.440 (~7-10%). Precisione al secondo.
2. **Sincronizzazione Cloud -> SQLite**:
   * L'applicazione desktop dispone del pulsante `☁️ Sync Cloud (GitHub)` nella barra superiore, che importa i campioni da `cloud_telemetry.jsonl` nel database SQLite locale scartando i duplicati basandosi sull'indice `timestamp_utc`.
   * **Bypass Cache CDN Fastly GitHub (300s)**: `raw.githubusercontent.com` applica una cache CDN di 5 minuti. L'URL include `?t={int(time.time())}` con intestazioni `Cache-Control: no-cache` e `Pragma: no-cache` per garantire che ogni clic scarichi sempre l'ultimo commit in tempo reale senza attendere il refresh della CDN.
3. **Politica di Ritenzione Dati & Rotazione Hot/Cold (Campionamento 5 Minuti - Finestra 6 Mesi)**:
   * Con campionamento ogni 5 minuti (288 campioni/giorno = 8.640 campioni/mese), un log continuo non segmentato raggiungerebbe 72 MB/anno, eccedendo i limiti di commit Git e saturando la memoria.
   * `scripts/cloud_logger.py` adotta una **sliding window estesa di 6 mesi / 180 giorni** (`MAX_HOT_SAMPLES = 51840`, soglia isteresi `ROTATION_THRESHOLD = 52500`, `MIN_BYTES_BEFORE_CHECK = 32_000_000`).
   * `cloud_telemetry.jsonl` conserva sempre gli ultimi 6 mesi completi (~34.7 MB raw, ma solo ~3.8 MB scaricati effettivamente via 4G/Wi-Fi grazie alla compressione automatica gzip di GitHub).
   * I campioni che superano i 6 mesi vengono automaticamente compressi e archiviati per mese in `data/archive/telemetry_YYYY-MM.jsonl.gz`.
   * `DatabaseManager.import_file()` su desktop supporta in modo trasparente sia `.jsonl` che `.jsonl.gz`, archiviando a lungo termine tutto lo storico su SQLite (`vitocal_telemetry.db`).

### E. Regole Mandatorie di Sicurezza, Privacy e Controllo Pre-Commit:
1. **Anonimizzazione Geografica e Dati Personali (Anti-Intrusione)**:
   * Nei file pubblici, esportati o versionati non devono MAI comparire toponimi di comuni/paesi specifici né indirizzi email personali o MAC address fisici.
   * **Motivo di sicurezza fisica**: trattandosi di una seconda casa non presidiata nei feriali, associare la località con le letture di temperatura o setpoint (es. 7.0 °C fissa) rivelerebbe che la casa è disabitata.
   * Usare sempre definizioni tecniche generiche: *"Abitazione di Montagna (Zona Climatica E)"*, *"Circuito Secondario"*.
2. **Scanner di Sicurezza Automatico**:
   * Prima di caricare file su GitHub o modificare `github_ready/`, eseguire sempre:
     `python scripts/prepare_github_export.py`
     oppure:
     `python scripts/security_check.py`
   * Lo script blocca l'operazione con codice di errore se rileva password, token, email personali o toponimi geografici.

### F. Gestione Precaricamento SQLite & Sincronizzazione Cloud:
1. **Estrazione Sicura Dizionario da SQLite**:
   * La funzione `_load_latest_db_sample` usa `row_dict = dict(row)` con `.get()` per evitare `IndexError`/`KeyError` in caso di variazioni schema tra migrazioni.
   * Il campo umidità nel database è `humidity_percent`.
2. **Refresh Grafico su Sincronizzazione**:
   * Nel metodo `_on_sync_cloud_clicked`, il richiamo di `_load_latest_db_sample()` e `_update_charts()` è eseguito sia quando vengono aggiunti nuovi record (`imported_count > 0`), sia nel ramo `else` (quando i dati scaricati sono già archiviati), garantendo il ricaricamento istantaneo del sinottico e dei grafici.

### I. Gestione Automatica dei Workflow YAML & CI/CD:
1. **Responsabilità Esclusiva dell'Agente AI**:
   - L'utente non deve mai comporre o correggere a mano file YAML o workflow di GitHub Actions.
   - L'agente genera, modifica e valida direttamente tutti i file `.github/workflows/*.yml` nel workspace.
   - Ogni modifica viene replicata in `github_ready/` ed esportata tramite `python scripts/prepare_github_export.py`.

### J. Architettura Comandi Remoti da Mobile (Scrittura Setpoint & Curva Climatica):
1. **Stesse API Cloud del Desktop (Zero Duplicazione Credenziali)**:
   - Le credenziali API Viessmann e BTicino/Netatmo appartengono all'impianto (alla PdC e al termostato), NON ai singoli smartphone.
   - Non serve rigenerare token diversi per ogni dispositivo o per ogni smartphone: tutti fanno riferimento allo stesso impianto.
2. **Esecuzione Comandi via Cloud Executor (GitHub Actions)**:
   - I browser mobili su GitHub Pages non possono fare chiamate dirette a PyViCare a causa del CORS e per ragioni di sicurezza (mai esporre password Viessmann nel frontend web).
   - Soluzione: l'app mobile invia un `workflow_dispatch` con parametri (es. `action: set_temperature`, `target: bticino`, `value: 12.0`) a un workflow dedicato (`apply_command.yml`).
   - Il runner GitHub esegue lo script Python in ambiente isolato usando i **GitHub Secrets** già memorizzati (`VIESSMANN_USER`, `NETATMO_REFRESH_TOKEN`), verifica il read-back e conferma il risultato all'app mobile.
   - In questo modo sul cellulare serve SOLO il Personal Access Token di GitHub (PAT), garantendo massima sicurezza e funzionamento 24/7 in 4G/5G ovunque nel mondo.

### K. Grafici Web / PWA Mobile (Chart.js Continuous Time vs Category Scale):
1. **Pitfall Scala a Categorie in Chart.js**:
   - Se a Chart.js vengono passati `labels: [...]` e un array ordinario di valori `data: [y1, y2, ...]`, la libreria usa di default una **Category Scale**.
   - Nella scala a categorie, ogni campione è distanziato a intervalli orizzontali identici indipendentemente dall'orario reale (un salto di 1 ora occuperebbe lo stesso spazio a video di un intervallo di 1 minuto, falsando visivamente la pendenza termica).
   - Per una telemetria termodinamica coerente, si DEVE usare una scala temporale continua: `type: 'time'` con date adapter (`chartjs-adapter-date-fns`).
   - I punti nei dataset devono avere coordinate `{ x: timestamp_ms, y: value }`. In questo modo la coordinata orizzontale riflette i minuti effettivi, le tacche orarie vengono calcolate ad intervalli uniformi (es. 01:00, 01:30, 02:00) e l'interazione touch (`mode: 'nearest', axis: 'x'`) aggancia la fetta temporale corretta con tooltip completo.
   - Le librerie (`chart.min.js` e `chartjs-adapter-date-fns.bundle.min.js`) sono salvate in `web/js/` e gestite dal Service Worker (`sw.js`) in modalità offline-first, funzionando senza necessità di connessione a CDN esterne.
2. **Prevenzione Campioni Equidistanti (`distribution: 'linear'`, `bounds: 'ticks'`)**:
   - Per impedire che i campioni vengano disegnati a distanze orizzontali identiche nonostante intervalli temporali diversi (es. un buco di 1 ora o campioni a 5 min), la scala temporale adotta esplicitamente `distribution: 'linear'` e `bounds: 'ticks'`.
   - In `web/js/charts.js`, le funzioni `buildChart` e `updateChartData` calcolano dinamicamente `min = latestMs - hours` e `max = latestMs` ancorando l'asse X all'esatto intervallo temporale selezionato.
   - La cache PWA in `web/sw.js` è versionata (`vitocal-remote-v24`, con query cache-buster `?v=24` sugli asset in `web/index.html`) per forzare il refresh immediato su tutti i dispositivi mobili.
   - **Pulizia 5 Tab & Indicatori `v24`**: bottom-nav ridotta a 5 tab (`Sinottico`, `Grafici`, `Comandi`, `Analisi`, `Sonde`); `Sync`, `PAT` e `Monitor Quote API` spostati in `#settingsModal` (`⚙️` header); in `Sinottico` l'indicatore Anti-Stacco `7209` vive **solo dentro il Puffer 200L SVG** (niente card Cockpit superiore né drawer duplicato); in `Grafici` sono attivi la barra immediata live/scrub `#chartOffMarginStrip` (`Lontano da OFF: +X.X °C`), la curva rossa tratteggiata `Soglia Stacco OFF` (`_wo1c_off_ceiling_c`) e la banda grigia `📡 Offline` (con esclusione automatica di cloni blackout da defrost e consumi tramite `markFrozenBlackoutSamples`); banner globale di errore `#commOfflineBanner` e pallino rosso `#statusDot.offline` su caduta cloud/gateway.
3. **Grafici Pro Mobile Edge-to-Edge, Touch Stile TradingView, Resa Termica & Cerca Canali (`web/js/charts.js`, `web/js/help.js`, `web/css/styles.css`)**:
   - **Layout Mobile Edge-to-Edge & Zero Chrome Sprecato**: su smartphone `< 640px` la card grafica è a tutta larghezza, i controlli sopra sono compattati in 2 righe scorrevoli (Timeframe + navigatore `◀ Ciclo ▶` + Preset/Scale/Bande) e `#chartWindowStats` scorre su 1 riga fissa; gli assi Y nascondono i titoli ruotati e l'asse destro `yOther` sparisce automaticamente quando nessun canale lo usa (+70–100 px orizzontali e +100 px verticali!).
   - **Gesti Touch Stile TradingView & HUD Fissa (`#chartScrubHud`)**: su smartphone 1 dito trascina fluidamente l'asse X (`✋ Pan`), Tap o Long-Press 180 ms (con micro-vibrazione) aggancia il mirino magnetico con barra HUD fissa sopra il canvas (zero occlusione delle curve sotto al dito!) + valori aggiornati in tempo reale nei chip della legenda (`tabular-nums`, con filtro rapido `🎯 Solo attivi`), Doppio-Tap fa Zoom 2.2× / Reset, e 2 dita eseguono pinch zoom + drag su asse X. Su smartphone orizzontale (`orientation: landscape` + `max-height: 540px`) `header` e `nav.bottom-nav` spariscono lasciando solo il pulsante flottante `☰`.
   - **Asse Y Bloccato & Modale Tappabile**: durante zoom/pan in X gli assi Y restano congelati (`yAutoFrozen`, con `grace: '14%'` in auto su `yTemp` per lasciare spazio a bande e badge); toccando l'asse o le pillole `°C` / `%` si fissa il range in `localStorage`. Quando si aggiunge/rimuove un canale da zoomato, `updateChartData` ricalcola il riferimento Y sulla finestra del timeframe prima di ricongelare l'asse.
   - **Bande Verticali, Durate ON, Anti-Glitch Cloud & Resa Calibrata (`activityBandsPlugin`)**: mostra fasce + nastro 6px per `Solo PdC`, `Solo Grundfos`, `PdC + Grundfos` con filtro anti-glitch sui poll Viessmann vuoti (evita falsi `Stop SP`) e sui singoli drop `code 6` BTicino (`GF=0` con `BT_SP >= T_in + 2°C`). Calcolo energetico a integrazione trapezoidale con COP dinamico (curva Carnot) e penalità defrost (`-3.5 kWₜ`, `+1.35 kWₑ`), conteggio episodi defrost distinti (`❄️ Defrost: N (Xm)`) e COP netto reale in `#chartWindowStats`.
   - **Nuove Tracce Core & Cerca Canali Espandibile (`🔍 + Canali`)**: esposte tra le tracce core `ΔT Primario (LWT−EWT)` (`_delta_lwt_ewt`) e `Circolatore Primario P1` (`primary_pump_rotation_percent`, incluse nel preset `Inverter`), più `#channelSearchDrawer` posizionato subito sotto `.chart-header` per aggiungere on-demand 24 canali extra inclusi canali diagnostici R410A (`_t_cond_c`, `_subcooling_k`, `_evap_depression_k`, `_discharge_superheat_k`, `_delta_buf_target`, `primary_supply_temp_c`).
   - **Preset Rapidi, Legenda ad Alto Contrasto & Stop Setpoint (`telemetryAnnotationsPlugin`)**: preset (`Termo`, `Inverter`, `Casa`, `Tutto`), legenda raggruppata Grafana-style con valori live/scrubbed + doppio-tap *Solo*, salto rapido `⏭️ Ciclo`, e marker `🎯 Stop SP` (`detectSetpointCutoffEvents`).
   - **Guida Contestuale `(i)` Ovunque (`web/js/help.js`)**: ogni parametro dell'Autopilota, profilo, comando PdC/BTicino, grafico e monitor quote espone un pulsante `i` con scheda esplicativa modale (*Cos'è / Effetto / Consiglio*).
4. **Sinottico SCADA PWA/Desktop Responsive, Target Reali & Resistenza Backup (`web/js/synoptic.js`, `ui/synoptic_widget.py`)**:
   - Rilevamento automatico viewport/orientamento (`detectSynopticMode` + listener `resize`/`orientationchange`) tra **Verticale Portrait** (`viewBox 0 0 420 850`, zero scroll orizzontale) e **Orizzontale Landscape** (`viewBox 0 0 1260 560`).
   - **Target Acqua & Target Casa Reali al posto del Setpoint Dummy BTicino**: nel sinottico SVG (Portrait/Landscape), nelle 6 card rapide (`#synopticKpiDrawer`) e nel sinottico Desktop PyQt6, il setpoint fittizio BTicino (`6.5 °C` / `18.0 °C`) è sostituito da **Target Acqua (Puffer)** e **Target Casa Reale** (es. `7.5–8.8 °C` in Full-Auto).
   - Mini-badge compatto **`RESIST. S1/S2`** (`svgBackupHeaterBlock`, allineato sotto `ΔT PRIM.`) che distingue attivazione/minuti odierni (`OFF · 0m` / `OGGI Xm` / `⚡ ON`) rispetto ai contatori storici cumulativi in scheda Sonde (`480.774s` S1 / `475.751s` S2).
   - Schematizzati: circolatore primario PdC `P1` con girante rotante e %, circolatore Grundfos secondario, ventilatore evaporatore, mini bollitore ACS 220L, puffer con gradiente termico dinamico e casetta con tetto a falde che contrappone aria esterna (`T Esterna OAT`) ad aria interna (`BTicino Smarther`) e serpentina radiante collegata alle tubazioni.
5. **PWA Bidirezionale, Scenari Coordinati, Timeline Oraria 24h & Monitor Quote (`api/bticino.py`, `scripts/cloud_commander.py`, `web/js/commands.js`, `.github/workflows/apply_command.yml`)**:
   - **Fix Soglia `setpoint == indoor_temp` in `api/bticino.py`**: il sanity check anti-lag cloud usa `setpoint < (temp - 0.3)` anziché `setpoint <= temp`, evitando di mascherare a `0` le reali attivazioni PID/isteresi di Smarther quando il setpoint coincide con la temperatura stanza (es. `8.5 °C == 8.5 °C`).
   - **UX Tab Comandi Ridisegnata**: scenari rapidi preconfigurati e salvabili (`apply_full_profile`) che coordinano PdC + consenso pompa BTicino; **Pianificatore Orario Grafico 24h** (`#pdcScheduleTimeline`) con chip giorni e preset salvabili; controlli diretti con conferma modale obbligatoria, LED di sincronizzazione, stepper, preview curva LWT e Monitor Quote API (`renderApiQuotaMonitor`) su letture + scritture.

### M. Autopilota Custodia Montagna Full-Auto v2, Soft-Start, Defrost Guard, Anti-Grippaggio & Quote API (`scripts/autopilot.py`, `scripts/audit_strategy.py`):
1. **Sensori Diagnostici Esposti (`api/viessmann.py`, `scripts/cloud_logger.py`)**:
   - `compressor_phase` (`heating.compressors.0.phase`), `frost_protection_status`, `heating_rod_level1_s` / `heating_rod_level2_s`, `primary_supply_temp_c` (aria ingresso ODU), `error_counter_d6` (`device.messages.errors.counter.d6`), `load_class_1_h..5_h` (`heating.compressors.0.statistics.load`) e logbook WO1C decodificato in `autopilot_state.json`.
   - **Resilienza Logger (`api/bticino.py`, `scripts/cloud_logger.py`)**: su `code 6` Netatmo stateless `grundfos_pump_active` torna `None` (non `0`) e viene ripristinato dall'ultimo campione valido; su timeout/fallimento Viessmann `cloud_logger.py` esegue fallback completo senza mai registrare falsi `compressor_active = 0`.
2. **Macchina a Stati Autopilota Full-Auto v2/v3 (`scripts/autopilot.py`)**:
   - **Evidenze Quantitative `28/11` (Floor Inverter, `88% ↔ Brina`, Dimensionamento & Bilancio `4.5–5h` vs `8.5h`)**:
     * **Floor minimo inverter verificato**: su `1.088` campioni di riscaldamento stazionario reali (`21/11–28/11`), il minimo continuo è **`38–41%`** (`FloorInv = 38.8%`, `~5.93 kWₜ`). A `OAT +1.5..+4 °C` la spinta PI a `83–88%` abbatte `T_suc` a `-12..-18 °C` (`OAT − T_suc = 11–13.6 K`) causando defrost ogni `~45 min`; superata la fase fredda, al `39–46%` `T_suc` risale a `~-1.5 °C` (`ΔT 4.5 K`, zero brina). A parità di `OAT = +3.0 °C` / `LWT = 24.5 °C`, COP `40% ≈ 4.19` vs `88% ≈ 3.81` (`+10%`), ma **non** bisogna abbassare il target durante la spinta PI (avvicina la soglia `7209` causando stacchi come alle `11:22` del `28/11`).
     * **Bilancio isteresi**: su parametri reali (`H_tot ≈ 210 W/K`, `UA = 0.177`) a `OAT = +2..+3 °C`, un ciclo pulito da `4.5–5h` in `11:00–17:00` (`~7.86 kWhₑ/gg`) batte sia cicli extra-lunghi `8.5h` che sconfinano in sera/alba fredda (`~8.03 kWhₑ/gg` + più brina/dispersioni) sia cicli spinti a `28.5 °C` (`~9.23 kWhₑ/gg`).
     * **Dimensionamento `111.A16`**: in custodia a `8 °C` è `~6×` sovradimensionata (`~1.05 kW` dispersi @ `+3 °C` vs `~5.93 kWₜ` min), mentre in utilizzo abitato a `20 °C` con `-10 °C` esterni (`~6.3 kW` continui + ACS + ripresa `~300–360 kWh`, storico vita `182.4 h` / `229` avvii, classi `C1=24h, C2=49h, C3=62h, C4=29h, C5=0h`) è dimensionata correttamente per la Zona E senza cappotto. Il *Funzionamento silenzioso* locale su IDU (programmabile via `Zeitprogramm` ma non via ViCare) resta escluso dall'automazione remota, eventualmente valutabile solo come prova locale `Stufe 1` in presenza.
   - **Configurazione Core Solido (`vitocal-remote-v24`, 28/11/2026)** in `data/autopilot_config.json`: ricerca meteo limitata alla finestra solare `11:00–17:00`, `predictive_prearm_enabled = False` (avvio solo a `T_casa <= T_min = 7.5 °C` o emergenza `<= 6.8 °C`), `target_lwt_delta_k = 17.0`, `min_target_lwt_c = 24.5`, `max_target_lwt_c = 26.5`, disattivati i ping-pong di curva in ciclo (`soft_start_enabled = False`, `defrost_guard_enabled = False`, `soft_curve_tuning_enabled = False`, `adaptive_model_apply_targets = False` mantenendo tutti i parametri modificabili in UI), buffer orologio WO1C `+10 min` applicato a **tutte** le fasce inclusa `11:00–16:00` (`16:10`), `_load_recent_samples(limit=2500)` su ~9 giorni, blocco sicuro in caso di blackout cloud (`comm_status = "offline"`), clear di `committed_window` in `IDLE` e verifica Anti-Stacco `7209` a 3 condizioni AND (`LWT >= Tgt_eff + 3.85 K`, `BUF >= Tgt_eff + 2.20 K` in salita, `EWT >= Tgt_eff - 0.35 K`, con alleggerimento se `Mod <= 52%`).
   - Configurazione calibrata storica v2/v3: `target_lwt_delta_k = 15.5`, `min_target_lwt_c = 23.5`, `max_target_lwt_c = 26.5`, `defrost_min_safe_lwt_c = 23.0`, `soft_start_min_lwt_c = 22.8`, `cron_active_minutes = 1` (massima risoluzione 1 min durante marcia PdC; jitter reale misurato 26/11: med `60s`, p95 `86s`, max `114s`, 0 gap > 120s).
   - **Fix Audit, Contro-Audit & Upgrade SCADA `7209` (`vitocal-remote-v22` / `v23`)**: (1) `compute_optimal_sp_and_shift_for_target_lwt(..., min_lwt_floor_c)` combina `SP` intero e `Shift ∈ [-1, 0, +1]` mantenendo `Slope = 0.6` come fail-safe autonomo offline (risoluzione fine `~0.3–0.5 °C` senza mai scendere sotto `min_target_lwt_c = 23.5 °C`, reset a `Shift = 0` in `IDLE`; `Slope = 0.0` mandata fissa scartato perché insicuro se cade internet col gelo); (2) Soft-Start disattivato automaticamente in condizioni di brina `MEDIO/ALTO` a `regime_sp ≤ 14` (dai log 21–26/11 non riduce la rampa 0–20m ma ridurrebbe la riserva BPHE prima del 1° defrost); (3) `ap_min_end_ext` pre-estende fascia WO1C (+10m margine anti-drift orologio WO1C ~+3.5m) con **15 min di anticipo** e salva `base_window_end_local` per non perdere l'uscita anticipata a `8.2 °C`; (4) `thermal_model.py` stima anche **`k_rad_end_kw_per_k`** (`t ≥ 90m`, decadimento `-15%..-35%` dello scambio a massetto caldo) per il pavimento anti-ON/OFF, mentre il bilancio chiuso misura **`H_tot ≈ 210 W/K`** (`189 W/K` soleggiato – `231 W/K` coperto; curva comfort `21.0 °C` di riferimento: `T_norm=21 °C, Slope=0.6, Shift=-5 K`, o `-6 K` con vicini sotto accesi); (5) **Tachimetro SCADA Anti-Stacco WO1C (`7209` / `7203` / BPHE Defrost, `v23`)** integrato dentro il Puffer 200L nel Sinottico SVG (Portrait + Landscape), nel Sinottico Desktop PyQt6 (`ui/synoptic_widget.py`), nel Cockpit interattivo `#wo1cCutoffMarginCard` (con memoria dell'ultimo picco anche in Standby), nel canale grafico `_wo1c_sat_pct` (`charts.js`) e nella sezione obbligatoria `AUDIT INDICATORE ANTI-STACCO WO1C` di `scripts/audit_strategy.py`.
   - **Nota Limite Hardware Cloud ViCare & Checklist Prove Future (`P1..P6` in `vitocal-thermodynamic-tuning/SKILL.md`)**: il *Funzionamento silenzioso* locale WO1C non è controllabile da remoto via API ViCare ed è escluso per scelta progettuale; restano attive le verifiche `P1..P6` (fix ciclo umido `P1`, audit indicatore `7209` `P2`, curva Grundfos `P3`, clock WO1C `P4`, gelo sotto zero `P5`, taratura contatore elettrico `P6`).
   - **Soft-Start Anti-Overshoot (`soft_start_enabled = True`, `soft_start_step_minutes = 25`)**: parte 1–2 °C sotto il target di regime a puffer freddo (pavimento `≥ 21.8 °C` per garantire riserva termica BPHE anche su defrost precoci) e sale dolcemente a gradini di +1 °C per evitare picchi 88% e stacchi di isteresi.
   - **Defrost Guard Anti-Brina (`defrost_guard_enabled = True`, `defrost_trim_threshold_count = 2`, `defrost_guard_oat_max_c = 5.5`)**: se rileva ≥2 episodi defrost nel ciclo o forte depressione evaporatore (`OAT - T_suc >= 13 K` a `Mod >= 75%` con `OAT <= 5.5 °C`), abbassa dolcemente il target di `-1 °C` (fino al pavimento di sicurezza BPHE/inverter `max(22.0, T_in + 13.5)` — mai sotto `22.0 °C` per garantire `LWT_min >= 13-14 °C` in sbrinamento e restare sopra il floor inverter reale `38%`), **protetto da guardia isteresi (`buf_temp <= candidate_lwt + 1.0 K`)** per non innescare mai uno stacco immediato del compressore.
   - **Anti-Grippaggio Grundfos Nativo (`anti_seize_days = 4`)**: sostituisce la fascia BTicino 08:00–08:15 (che Full-Auto sovrascrive con modalità `hg` fissa) facendo girare la sola Grundfos 15 min tra le 12:00 e le 12:45 se l'impianto resta fermo ≥4 giorni in `IDLE`.
   - **Zero Soglie Hardcoded & Modello Matematico Auto-Convergente (`scripts/thermal_model.py`, `data/thermal_model.json`)**: tutte le soglie di sicurezza (`defrost_min_safe_lwt_c`, `defrost_min_delta_k`, `soft_start_min_lwt_c`, `defrost_guard_oat_max_c`, `inverter_min_mod_pct`, `adaptive_model_enabled`, `adaptive_model_apply_targets`) sono configurabili dalla PWA e validate da `cloud_commander.py`. A ogni ciclo completato (`PUFFER_DRAIN -> IDLE`), `thermal_model.py` aggiorna con Bayesian shrinkage `k_rad`, floor inverter, caduta BPHE in defrost e dispersione UA dell'edificio, permettendo al sistema di convergere su target matematici data-driven.
   - **Pianificatore Meteo Dinamico, Anti-Short-Cycle & Pre-Armamento Predittivo (`scripts/weather_planner.py`, `data/weather_forecast.json`, `vitocal-remote-v19`)**:
     * Interroga Open-Meteo (`best_match` / ICON-D2 con correzione altimetrica) leggendo `WEATHER_LAT`, `WEATHER_LON`, `WEATHER_ELEVATION_M` **esclusivamente** da GitHub Secrets / `.env` locale e sanitizzando la cache (zero coordinate e zero toponimi nei file versionati).
     * **Modelli Unificati EN 14511 & Letteratura (`thermal_model.py`, `storage/analytics.py`, `charts.js`, `weather_planner.py`)**: curva COP calibrata su Vitocal `111.A16` (A7/W35 `4.37–4.50`, A2/W35 `3.32`, A-7/W35 `2.72`), modello brina continuo senza gradini binari (`T_evap = OAT - 6.5 K`, envelope brina + pioggia/neve proporzionale) e fattore vento su dispersione `UA`.
     * **Gestione Casi Limite & Anti-Slittamento**: (1) *Blocco Finestra Pre-Avvio* (`window_lock_before_start_minutes = 90`) + *Guardia Emergenza* (non posticipa mai oltre il punto in cui `T_in ≤ T_emerg + 0.2 °C`) + *Posticipo Asimmetrico* (max 1/giorno su guadagno COP forte); (2) *T Min Fine Ciclo* (`min_cycle_end_temp_c = 8.2`: estende fino a `+60 min`, max `18:30`, se partito da freddo intenso non ha ancora accumulato isteresi sufficiente); (3) *Anti-Micro-Ciclo* (`min_cycle_minutes = 120`); (4) *Pre-Armamento Predittivo* e *Arbitraggio Rinvio Meteo* anti-starvation.
     * **Trasparenza Glass-Box, Sinottico & Audit Self-Tuning in PWA (`vitocal-remote-v19`)**: cassetto espandibile `☀️ Finestra Target` direttamente nella tab **Sinottico** + cassetti `🌦️ Previsioni Meteo` e `📈 Registro Self-Tuning, Convergenza & Verifica Meteo` in **Comandi** con diagnostica Bayesiana, storico `thermal_model.json["history"]` e tabella oraria `Open-Meteo vs Sonda Reale OAT`.
     * **Fix `scripts/git_safe_push.py`**: in modalità `telemetry` ora committa anche `data/thermal_model.json` e `data/weather_forecast.json`.
   - **Self-Tuning Soft Curva (`soft_curve_tuning_enabled = True`, cooldown `45 min`)**: anch'esso protetto dalla guardia isteresi sul puffer.
   - **Doppio Fail-Safe Hardware & Push Race-Free (`scripts/git_safe_push.py`)**: manuale BTicino sempre con scadenza automatica + fascia hardware `heating.schedule` Vitocal; merge deduplicato senza conflitti tra `telemetry_logger.yml` e `apply_command.yml`.
3. **Audit Strategia Obbligatorio (Regola #0 di Inizio Chat), Zero Bias & Rollback Data-Driven (`scripts/audit_strategy.py`, `scripts/thermal_model.py`, regola `.agents/rules/thermodynamic-rigor-and-telemetry-audit.md`)**:
   - **A ogni inizio conversazione** e prima di qualsiasi tuning su ON/OFF, defrost, meteo o soglie, eseguire `git pull --rebase origin main`, `python scripts/audit_strategy.py` e `python scripts/thermal_model.py` per verificare dati reali, modalità applicate, durata cicli, pendenze termiche, margine BPHE, contatori resistenza elettrica e **self-tuning meteo** (`oat_bias_c`, `oat_mae_c`, `tin_projection_mae_c`, `frost_penalty_scale`).
   - **Zero Bias & Marcia Indietro**: confrontare sempre i nuovi cicli con la baseline storica pre-modifica (21/11 e 24/11) senza difendere nuove logiche per pregiudizio; se dai dati emerge che l'impianto andava meglio prima, dichiararlo apertamente ed eseguire rollback mirato.
   - **Consumi Reali (`storage/analytics.py`, `web/js/analytics.js`)**: la Vitotronic 200 WO1C (`CU401B_S_64`) non espone nativamente `heating.power.consumption.*` né `heating.heat.production.*` via ViCare API; il gestionale usa un modello calibrato a integrazione trapezoidale + COP dinamico Carnot + penalità defrost + contatori resistenza backup + registro giornaliero (`dailyBreakdown`). Per misura fiscale ±1%, consigliato contatore esterno tipo Shelly EM / Pro 1PM sul magnetotermico PdC+Grundfos.

### L. Procedura di Deploy su GitHub (Automatizzata al 100% via Git CLI):
1. **Automazione Git Completa (Nessun Upload Manuale nel Browser)**:
   - È configurato Git per Windows con eccezione TinyWall su `C:\Program Files\Git\ucrt64\libexec\git-core\git-remote-https.exe`.
   - Il repository locale è collegato a `origin/main` (`giacomogussetti-lgtm/vitocal-remote`).
   - L'agente AI gestisce modifiche, commit e push direttamente via riga di comando (`git push origin main`).
   - Il caricamento manuale drag-and-drop su browser è superato: l'agente esegue lo scanner di sicurezza (`python scripts/security_check.py`), verifica `.gitignore` e invia le modifiche in autonomia senza rischi di esporre file nascosti o token.

---

## 3. STRUTTURA DEL REPOSITORY
```text
vitocal remote/
├── .agents/
│   ├── rules/
│   │   ├── security-and-privacy.md               # Regola permanente di audit pre-commit
│   │   └── thermodynamic-rigor-and-telemetry-audit.md # Rigore fisico & audit obbligatorio
│   └── skills/
│       ├── vitocal-remote-expert/                # Skill runbook, architettura e troubleshooting
│       ├── vitocal-build-deploy/                 # Skill checklist e release su GitHub
│       └── vitocal-thermodynamic-tuning/         # Procedura periodica di audit log & calibrazione
├── .github/
│   └── workflows/
│       ├── telemetry_logger.yml                  # Workflow GitHub Actions 24/7 (cron + autopilot)
│       ├── apply_command.yml                     # Executor comandi remoti PWA -> Vitocal/BTicino/Autopilota
│       ├── deploy_pwa.yml                        # Deploy automatico dell'app web PWA su GitHub Pages
│       └── build_apk.yml                         # Compilatore cloud APK nativo Android Capacitor
├── .env                                          # Credenziali e token (NON versionare)
├── .env.example                                  # Template credenziali anonimizzato
├── .gitignore                                    # Esclusioni git (token, cache, db, dumps)
├── requirements_cloud.txt                        # Dipendenze headless minime per GitHub Actions
├── config.py                                     # Validazione e caricamento impostazioni
├── app.py                                        # ENTRY POINT APPLICAZIONE DESKTOP PYQT6
├── web_server.py                                 # SERVER FLASK PER APP MOBILE ANDROID (PWA)
├── avvia_gestionale.bat                          # Launcher desktop Windows doppio-clic
├── avvia_app_mobile.bat                          # Launcher server mobile Android doppio-clic
├── test_bench.py                                 # Banchetto prova interattivo CLI
├── web/                                          # Frontend Web & PWA per Smartphone Android
│   ├── index.html                                # Layout mobile SCADA con 6 Tab (Casa, Impianto, Grafici, Comandi, Analisi, Sonde)
│   ├── manifest.json                             # Manifest per installazione nativa Android
│   ├── sw.js                                     # Service Worker per caching e offline (`vitocal-remote-v38`)
│   ├── css/styles.css                            # Tema SCADA scuro industriale per schermi touch
│   ├── icons/                                    # Icone 180px (iOS), 192px e 512px per mobile
│   └── js/
│       ├── synoptic.js                           # Motore SVG responsive del Sinottico animato
│       ├── charts.js                             # Grafici Pro (zoom X, Stop SP, durata bande, preset)
│       ├── commands.js                           # Logica controlli bidirezionali & pannello Autopilota
│       ├── help.js                               # Catalogo spiegazioni contestuali tap `(i)`
│       ├── invite.js                             # Invito familiare cifrato PIN + onboarding guidato iOS/Android
│       └── app.js                                # Controller PWA, sync GitHub, analytics & trigger
├── api/
│   ├── viessmann.py                              # Connettore Viessmann PyViCare (lettura/scrittura + diagnostica)
│   └── bticino.py                                # Connettore Netatmo/BTicino Smarther (read/write_smarther)
├── storage/
│   └── database.py                               # Manager SQLite (tabella telemetry_samples versionata)
├── models/
│   └── telemetry.py                              # Modelli Pydantic per telemetria
├── ui/
│   ├── main_window.py                            # Interfaccia grafica desktop PyQt6
│   ├── heating_curve_widget.py                   # Visualizzatore dinamico Curva Climatica LWT vs OAT
│   └── synoptic_widget.py                        # Sinottico SCADA vettoriale desktop
├── scripts/
│   ├── feature_dumper.py                         # Diagnostica completa e dump 193 features
│   ├── cloud_logger.py                           # Logger headless 24/7 + tick autopilota
│   ├── cloud_commander.py                        # Esecutore sicuro comandi remoti & ricevute
│   ├── git_safe_push.py                          # Helper push concorrente race-free per Actions
│   ├── autopilot.py                              # Macchina a stati Custodia Montagna & cron dinamico
│   ├── weather_planner.py                        # Pianificatore meteo Open-Meteo, finestra COP dinamica & look-ahead
│   ├── test_autopilot_weather.py                 # Test isolati casi limite autopilota & meteo
│   ├── audit_strategy.py                         # Report audit termodinamico su log reali
│   ├── security_check.py                         # Scanner preventivo di privacy e sicurezza pre-commit
│   └── prepare_github_export.py                  # Preparatore automatico cartella github_ready/
├── github_ready/                                 # Cartella pulita, verificata e anonimizzata per upload Git
├── data/
│   ├── vitocal_telemetry.db                      # Database SQLite locale
│   ├── cloud_telemetry.jsonl                     # Log telemetrico rolling live (6 mesi / 180 giorni)
│   ├── autopilot_config.json                     # Parametri tunabili Autopilota Full-Auto
│   ├── autopilot_state.json                      # Stato persistente macchina a stati Autopilota
│   ├── last_command.json                         # Ricevuta ultimo comando remoto eseguito
│   ├── archive/                                  # Archivi mensili compressi (telemetry_YYYY-MM.jsonl.gz)
│   └── dumps/                                    # Dump JSON reali delle API
├── AGENTS.md                                     # Questa memoria persistente per tutte le chat
├── PROJECT_STATUS.md                             # Registro avanzamento e changelog
└── README.md                                     # Istruzioni d'uso
```

---

## 4. PROCEDURA DI AVVIO E RIPRESA LAVORO (REGOLA OBBLIGATORIA NUOVO GIORNO)
Se l'utente apre una nuova chat (specialmente in un nuovo giorno) e chiede di continuare o analizzare l'impianto:
1. Leggi questo `AGENTS.md`, `PROJECT_STATUS.md`, `.agents/rules/thermodynamic-rigor-and-telemetry-audit.md` e `.agents/skills/vitocal-thermodynamic-tuning/SKILL.md`.
2. **PRIMA di proporre o commentare strategie**: esegui `git pull --rebase origin main`, `python scripts/audit_strategy.py --hours 168` e `python scripts/thermal_model.py --write`.
3. **Audit Strategia, Modello Matematico, Modalità Core `v24–v25` & Comfort H24 (`v25`)**:
   - **Audit 29/11/2026 & Fix `ap_cold_drop_lift`**: verificato sui log reali del 29/11 (`11:04–14:44`) che: (a) il contatore interno defrost WO1C (`~46.0 ± 1.0 min` cumulativi di compressore freddo) persiste anche tra spegnimenti notturni (spiegando il defrost dopo `6 min` alle `11:12`); (b) zero stacchi `7209` in 3h40m; (c) il salto a `25.4 °C` delle `12:32` era causato da `ap_cold_drop_lift`, ora corretto (scatta solo a `live_lwt < min_target_lwt_c - 0.8` e preferisce `Shift +1` a `SP +1`), portando il pavimento Core Casa Vuota a `min_target_lwt_c = 24.0 °C`, `target_lwt_delta_k = 16.5 K`.
   - **Modalità Comfort H24 (`comfort_home`), Estate Solo ACS (`summer_dhw`), Quota Guard & Tab `🏠 Casa` (`v25`)**:
     * **`comfort_home`**: controllo continuo H24 su curva `Slope = 0.6` in 3 fasi (`PREHEAT_BOOST` fino a `39 °C` max `40 °C`, `APPROACH` dolce, `MAINTAIN` con `Shift -5 K` + auto-trim lento `±1 K` cooldown `180 min`, `OVERHEAT_PAUSE` a `≥ target + 1.8 °C`). Il BTicino opera da relè puro ON/OFF a `26.0 °C` (`1440 min` fail-safe, rinnovo `12h`, e ripristino immediato al tick successivo se toccato a muro). Polling dinamico: `3 min` per le prime `5h`, poi `5 min` H24, protetto da **Quota Guard anti-429** (`≥1150 -> ≥5m`, `≥1300 -> ≥10m`).
     * **`summer_dhw`** & **Hardening `autopilot_activate_away`**: `summer_dhw` imposta `mode="dhw"` (`45 °C`, BTicino `hg`, cron `15m`); al rientro in `away_antifrost`, `autopilot_activate_away` resetta sempre anche `dhw=10 °C`, `Shift=0`, `SP=12 °C`.
     * **PWA `v25–v27`**: nuova tab principale `🏠 Casa` a prova di genitori con tastoni CTA ad alto contrasto (`ACCENDI RISCALDAMENTO CASA` / `ATTIVA CASA VUOTA` / `ATTIVA SOLO ACQUA CALDA`, barra verde/arancio inequivocabile quando attivi), stepper `T_casa` `21.0 °C`, **sotto-tasto separato `🚿 ACQUA CALDA SANITARIA`** spento di default in pre-riscaldamento e attivabile ~2h prima dell'arrivo con stepper `45 °C`, banner invio bloccante, stima ETA riscaldamento integrata con **previsioni meteo orarie Open-Meteo fino a 7 giorni (168h)** (bias OAT calibrato, carico vento, penalità brina/defrost e striscia meteo giornaliera in `#homeWarmupDailyStrip`), pillola live Quote API nell'header (`⚡ X/1450 · Ym`), più **Defrost Clean-End Guard** in `away_antifrost`.
     * **`v28–v29` — Deploy, Clean-End Guard & Gerarchia Visiva `🏠 Casa`**: `deploy_pwa.yml` usa la pipeline ufficiale a 2 job (`build` → `deploy`, `upload-pages-artifact@v5` / `deploy-pages@v5`). **Dopo ogni push su `web/` verificare SEMPRE che il run `deploy_pwa.yml` sia `success` e che GitHub Pages serva la nuova `CACHE_NAME`.** La PWA si auto-ricarica su `controllerchange`. Nei testi usare sempre "PdC" / "pompa di calore", mai "caldaia". Il Clean-End Guard accumula `cold_evap_minutes_since_defrost` solo con `T_suc <= -1.5 °C` (`30–52 min`, o `≥15 min` reali di brina post-defrost se tracciato), esce subito se `T_suc > 0 °C`, tetto `20 min`: **da verificare nei prossimi cicli (`P7`)** che la WO1C non sia più sensibile (es. basti un breve `T_suc < 0 °C` o punto di rugiada). In `v29` solo la card attiva in `🏠 Casa` ha barra piena + cornice animata, mentre le card spente sono sobrie e `Solo Acqua Calda (Estate)` è separata sotto `SOLO MESI ESTIVI` con guardia fredda `OAT <= 12 °C`.
     * **`v31` — Supporto Nativo iPhone/Android, Installazione 1-Tap & Invito Familiare Cifrato (`web/js/invite.js`)**: aggiunte safe-area complete (`env(safe-area-inset-top/left/right/bottom)`) su `header`, `nav.bottom-nav`, modali e landscape FAB (anti-notch/Dynamic Island iPhone), `font-size: 16px` su `.form-input` touch (anti auto-zoom Safari iOS), icona `180x180` + meta `apple-mobile-web-app-title`, header GitHub API aggiornato a `Authorization: Bearer` (compatibile anche con Fine-Grained PAT), cattura `beforeinstallprompt` per installazione Android 1-tap, generatore **Invita Familiare** in `#settingsModal` (cifratura locale WebCrypto AES-256-GCM + PBKDF2-SHA256 con PIN 4 cifre dal PAT già salvato → link `#invite=...` condivisibile su WhatsApp) e wizard guidato anti-trappola `localStorage` iOS (Safari copy-code → Home Screen → primo avvio standalone `Incolla + PIN` + verifica live GitHub).
     * **`v32` — Tab `🏠 Casa` Ultra-Semplificata (Opzione A), Help `?`, Controllo Acqua Estate & Conferma Esplicita Obbligatoria (`web/index.html`, `web/css/styles.css`, `web/js/commands.js`, `web/js/help.js`, `scripts/cloud_commander.py`)**:
       - **Fascia superiore piatta non-cliccabile (`.home-telemetry-strip`)**: rimossi i 3 box bordati stile bottone (`Casa Adesso`, `Esterno`, `Acqua Calda`), sostituiti da una barra di lettura piatta con divisori verticali sottili (`Casa | Esterno | Acqua`) e stato sintetico in alto, per distinguere nettamente le letture dai tasti azione.
       - **Zero testi prolissi + Aiuto `?` contestuale**: eliminati i sottotitoli fissi ripetitivi dalle card modalità; aggiunti 5 pulsanti circolari **`?`** (`.help-q-btn`, `home_status_temps`, `home_mode_comfort`, `home_comfort_dhw`, `home_mode_away`, `home_mode_summer`) con spiegazioni in italiano semplice per i genitori.
       - **Stima Tempo & Meteo integrata dentro Riscaldamento Casa**: rimosso il rettangolone separato `#homeWarmupCard` in fondo alla pagina; sostituito da `<details id="homeWarmupDetails">` dentro `#cardHomeComfort` (da chiuso mostra 1 riga `⏱️ Tempo stimato` o `🔥 Mancano ~X–Y ore` + micro-barra `%`, aprendolo mostra barra completa e previsione multi-giorno).
       - **Opzione A (Controlli attivi vs pre-configurazione discreta) & Controllo Acqua Estate (`autopilot_update_summer_dhw`)**: i pannelli setpoint (`#homeComfortActivePanel` con `T Casa`, toggle `Acqua Calda`, `T Acqua`, `⚡ Doccia Extra`; `#homeSummerActivePanel` con `T Acqua` + `⚡ Doccia Extra`) sono visibili direttamente **solo** sulla modalità attiva; quando la modalità è spenta resta solo un piccolo espandibile discreto `⚙️ Temperatura di avvio` (`#homeComfortPreconfigDrawer`, `#homeSummerPreconfigDrawer`). Sul backend (`scripts/cloud_commander.py`) aggiunto `autopilot_update_summer_dhw` (aggiorna `summer_dhw_temp_c` 35–58 °C con 1 sola scrittura `set_dhw_temperature` quando Estate è attiva).
       - **Regola di Conferma Esplicita (Zero Finti Stati / Zero Invii Silenziosi)**: nessun toggle cambia stato in locale senza conferma (il toggle `🚿 Acqua Calda` in Riscaldamento è visibile solo a Riscaldamento attivo e apre sempre la modale di conferma); ogni modifica su `+`/`−` di `T Casa`, `T Acqua (Comfort)` o `T Acqua (Estate)` marca il valore con pillola `Da inviare` e mostra la barra **`↺ Annulla` / `✅ Conferma e Invia`** (`#homeComfortDirtyBar` / `#homeSummerDirtyBar`) che passa sempre da `requestCommandConfirm` e mostra al termine il banner di esito `#homeResultBanner` (`✅ Comando ricevuto e confermato dalla PdC!`).
     * **`v33` — Plancia Casetta `Letta / Richiesta`, Popup Guidato Avvio + Timer Automatico Acqua (`comfort_dhw_auto_on_utc`) & Stima Tempo nell'Help `?`**:
       - **Plancia Grafica Casetta Non-Cliccabile (`.home-house-dashboard`)**: sostituisce la fascia rettangolare precedente; mostra fuori dal tetto il pill `🌲 Esterno` separato dai parametri controllati e dentro la casetta SVG le due colonne `🏠 Aria Casa` e `🚿 Acqua Calda` in formato `Ora / Richiesta` (es. `19.2° / 21.0°`, `8.2° / Antigelo`, `12° / OFF`, oppure `12° / ⏰ Ven 17:00`). Resta rigorosamente di sola lettura (zero controlli duplicati in alto).
       - **Stepper `🏠 Temperatura Casa desiderata` e `🚿 Temperatura Acqua desiderata` sempre ben visibili**: eliminati i micro-cassetti nascosti; lo stepper della temperatura casa sta sempre in evidenza sopra `ACCENDI RISCALDAMENTO` (e quello acqua sopra `ATTIVA SOLO ACQUA CALDA`), aggiornando in chiaro il testo del tasto CTA.
       - **Popup Guidato all'Avvio (`#comfortActivateModal`) & Accensione Automatica Bollitore (`comfort_dhw_auto_on_utc`)**: cliccando `ACCENDI RISCALDAMENTO` (da spento) si apre il popup che chiede cosa fare con l'acqua calda tra 3 scelte: (1) **`⏰ Accendila da sola prima dell'arrivo`** *(Consigliato)*: l'utente indica l'ora di arrivo, il sistema calcola `arrivo - 2h` e salva `comfort_dhw_auto_on_utc` in `autopilot_config.json`; `_run_comfort_home_tick` in `scripts/autopilot.py` accende da solo `comfort_dhw_enabled = True` e scrive `set_dhw_temperature(comfort_dhw_temp_c)` all'ora stabilita (anche a telefono spento, ripulito automaticamente se si passa a Casa Vuota o Estate); (2) **`🚿 Sì, accendila subito`**; (3) **`⏸️ No, la accenderò a mano`** con bottone opzionale `📅 Salva promemoria in Calendario` (`.ics` compatibile iOS/Android).
       - **Checkbox `🚿 Acqua Calda (Docce)` + Timer Modificabile + Conferma Esplicita**: quando Riscaldamento Casa è attivo, la checkbox `#chkHomeComfortDhw` mostra lo stato reale e quando è spenta espone `#homeDhwAutoTimerBox` (per impostare/cambiare/annullare `#dhwTimerModal`). Ogni modifica su Casa, checkbox Acqua o gradi Acqua passa sempre da `↺ Annulla / ✅ Conferma e Invia`.
       - **Stima Tempo dentro `?` (`#helpModalDynamicBox`, `renderHomeWarmupIntoHelp`)**: rimossa la sezione stima tempo dalla card Riscaldamento Casa e spostata dinamicamente dentro il modal `?` di `RISCALDAMENTO CASA` (`home_mode_comfort`), mantenendo così la schermata principale pulitissima per i genitori.
     * **`v34` — Logo & Boot Splash Screen Personalizzati (`web/icons/`, `web/index.html`, `web/js/app.js`, `web/css/styles.css`)**:
       - Rigenerate le icone PWA e `.brand-icon` circolare con il ritratto di famiglia ottimizzato (zero metadati EXIF, centrato in safe-zone `maskable`).
       - Aggiunto `#appBootSplash` a tutto schermo all'avvio (`web/icons/splash-boot.jpg`, zero EXIF, ~2s con chiusura immediata al tocco e bypass automatico su link `#invite=` o reload tecnici di Service Worker).
     * **`v35` — Icone con Nuovo Filename (`logo-app-*.png`) & Collasso Stagionale Automatico `Inverno ↔ Estate` (`web/manifest.json`, `web/index.html`, `web/css/styles.css`, `web/js/commands.js`, `web/sw.js`)**:
       - **Cache-busting Icone OS Home Screen**: salvate e referenziate in `manifest.json` e `index.html` con nuovi nomi `logo-app-180.png`, `logo-app-192.png`, `logo-app-512.png` per forzare l'aggiornamento dell'icona sulla Home Screen di iOS/Android.
       - **Collasso & Riordino Stagionale Automatico (`detectHomeSeasonMode`)**: per evitare che in inverno i genitori tocchino lo stepper acqua di *Solo Acqua Calda (Estate)* (o in estate quello di *Riscaldamento Casa*), `#homeModeButtons` rileva automaticamente la stagione attiva: (1) dalla modalità impostata (`comfort_home` → inverno, `summer_dhw` → estate), (2) in `away_antifrost` / manuale dai sensori reali (`T_casa ≥ 18 °C` e media `OAT 24h ≥ 15 °C`, oppure mesi `6–8` miti → estate, altrimenti inverno). La card dell'altra stagione viene spostata in fondo sotto `#homeSeasonalDivider` e collassata in una sola riga (`.is-seasonal-collapsed` nasconde `.home-card-body` finché non si tocca l'header per espanderla; `collapsedManualOverride` preserva l'eventuale apertura manuale fino al cambio stagione). Service Worker **`vitocal-remote-v35`**.
     * **`v36` — Audit 01/12, Fix Micro-Offline/`Stop SP`, Ventola ODU (`P1`), Calibrazione `M1`/NIST R410A, Rollback `24.5 °C` & Decision Ledger (`web/js/charts.js`, `storage/analytics.py`, `scripts/thermal_model.py`, `scripts/autopilot.py`, `SKILL.md`)**:
       - **Fix Micro-Offline & Falsi `Stop SP` (`web/js/charts.js`, `storage/analytics.py`, `web/js/analytics.js`)**: introdotto `bridgeShortOfflineStates` (`≤ 10 min`) per `buildActivityRuns`, `buildCompressorOnRuns` e `detectSetpointCutoffEvents` + guardia esplicita su `offline`/`unreachable` (sul 30/11 i falsi `5 cicli / 4 Stop SP` diventano esattamente **`3 cicli / 2 Stop SP`**). Corretto anche `_sig` in `mark_frozen_blackout_samples` includendo `compressor_active` e `compressor_phase`.
       - **Correzione Fisica `P1 = Ventola ODU` (`web/js/*`, `ui/*`, `scripts/audit_strategy.py`)**: `heating.primaryCircuit.sensors.rotation` rappresenta la velocità della **ventola ODU** (in terminologia Viessmann `primaryCircuit` = lato aria esterna; la pompa acqua interna IDU→Puffer lavora a portata fissa 100% e non espone RPM via ViCare).
       - **Unificazione Curva NIST R410A & Ricalibrazione `M1`**: sostituita `22.86*ln(P)-38.4` con tabella NIST R410A ovunque; ricalibrata `M1` (`0.10 + 3.10*(m/100)*p_factor + FanODU + GF`, `η = 0.42/0.41/0.39`, cap `5.0`) coerente con `ΔT` idraulico; in `thermal_model.py` esclusi blackout e sessioni `comfort_home` (`k_rad=0.410`, `FloorInv=38.9%`, `P_min=5.33 kWₜ`, `ΔBPHE=-9.3K / ΔBuf=-5.5K`, `UA=0.191`).
       - **Autopilota `v36` & Comfort H24**: rollback data-driven `min_target_lwt_c: 24.0 → 24.5 °C` (`target_lwt_delta_k: 16.5 → 17.0 K`), `puffer_drain_minutes: 25 → 35m`, `Clean-End Guard` stretto a `T_suc <= -5.5 °C`, ripulitura `last_action_reason` offline al ripristino in `HEATING_SYNC`, grazia 5m post-avvio Comfort contro falso `ap_comfort_bticino_reassert` e stop ping-pong `Shift ±1` in `PREHEAT_BOOST`.
       - **Silent Mode Hardware `22:00`, `heatingRod` S1/S2 & Governance Granitica (`SKILL.md` Sez. 6–7)**: rilevato cap notturno WO1C alle `22:00` (`Mod 63% / Ventola ODU 76%`) e chiamata software `S1+S2` 100% in `PREHEAT_BOOST` senza aumento `ΔT` acqua (`4.2 K` — sospetto magnetotermico staccato o limite potenza da verificare in box `04/12`). Aggiunti **Decision & Experiment Ledger** e roadmap `HTG Normale`/`HTG Boost` in `SKILL.md`. Suite **`41/41` test PASS**, Service Worker **`vitocal-remote-v36`**.
   - **Cosa verificare OGNI nuovo giorno sui log reali (Regola #0, #0-bis & #0-ter)**: (a) esaminare sempre `AUDIT INDICATORE ANTI-STACCO WO1C (7209 / 7203)`, `AUDIT SESSIONI HEATING COMFORT H24 & QUOTE API` e **Sezione 6 (Decision Ledger)** di `SKILL.md` (`SatMax %`, `% tempo 🟢/🟡/🔴`, rateo `°C/h` Comfort vs ETA + Silent Mode `22:00`, `PREHEAT_NORMAL` `PingPong == 0`, `SpintaRampa >= 72%`, `heatingRod S1/S2 = +0s`, overshoot, `MAINTAIN` `<=48%`, auto-trim `Shift`, `ap_comfort_bticino_reassert`, `comfort_dhw_enabled`, Clean-End Guard e `QuotaGuard`); (b) che `LWT_min` in defrost resti `≥ 12.0 °C` con `heatingRod` reale `= +0s`; (c) escludere eventuali blackout cloud (`viessmann_ok = False` / `mark_frozen_blackout_samples`) dai confronti COP/defrost; (d) cambiare max 1–2 leve per audit e non ripetere esperimenti marcati `❌`. Se dai dati emerge che l'impianto andava meglio prima di qualsiasi modifica, **dichiararlo apertamente e fare rollback immediato**.
   - **Separazione Resistenza WO1C & Doppia Modalità Comfort (`v38`, 02/12/2026)**:
     * Da manuale ufficiale `6150133 GB` (p. 229, 233–235), i parametri WO1C consentono di tenere la resistenza attiva **solo per ACS ed emergenze antigelo ma MAI in riscaldamento** impostando **`7900 = 1`**, **`6015 = 1`** e **`7902 = 0`** (con **`7907`** per il limite stadi `1=3kW / 2=6kW / 3=9kW`). Inoltre sui log `01/12` (`ΔT = 3.0 K` con S1+S2 ON vs `3.3 K` con S1+S2 OFF dopo mezzanotte in condizioni identiche `63%`) è emerso che la resistenza quasi certamente non sta assorbendo potenza reale (da verificare fisicamente in box `04/12`).
     * Implementata in `scripts/autopilot.py`, `scripts/cloud_commander.py`, `scripts/audit_strategy.py` e PWA (`vitocal-remote-v38`) la doppia modalità **`PREHEAT_NORMAL` (`comfort_boost_enabled = false`, default genitori)** vs **`PREHEAT_BOOST` (`comfort_boost_enabled = true`, opt-in con warning sintetico COP 1)**: in `PREHEAT_NORMAL` l'Autopilota insegue `max(LWT_live + 1.8, BUF_live + 3.3)` (pavimento `24.5 °C`) con deadband asimmetrico anti-ping-pong (`+0.6 K` salita / `-0.8 K` & `Target - LWT >= 3.0 K` discesa), blocco discese in defrost/+15m e cooldown asimmetrici (`10m` salita / `25–35m` discesa), evitando l'integrale `7312` senza far modulare prematuramente il compressore.
4. Verifica che i connettori `api/viessmann.py` e `api/bticino.py` siano integri e mantieni sempre sincronizzati codice, `AGENTS.md` e `PROJECT_STATUS.md`.
5. Se l'utente vuole avviare l'app desktop o mobile locale: `avvia_gestionale.bat` / `avvia_app_mobile.bat` (`python web_server.py`).

---

      * **`v37` — Audit Coerenza Riferimenti UI & Manuale Ufficiale WO1C (`vitocal-remote-v37`, 02/12/2026)**:
        - **Sinottico Target Casa Reale & Cassetto Meteo Mode-Aware (`web/js/synoptic.js`, `web/js/commands.js`, `web/js/app.js`)**: risolto il bug per cui `comfort_home` e `summer_dhw` mostravano ancora sul Sinottico e nelle quick-cards il Target `7.5–8.8 °C` e la finestra COP `11:00–16:00` di `away_antifrost` (`Target Casa Reale` ora mostra `→ 21.0 °C` / `COMFORT (RAMPA)` o `OFF (Estate)`; `autopilotSynopticBanner` e `btnActivateFullAutoAway` riflettono il profilo reale attivo; `updateConnectionHealthUI` tratta `COMFORT_ACTIVE` come marcia attiva).
        - **Separazione Visiva & Logica Ventola ODU vs Circolatore Acqua IDU (`synoptic.js`, `autopilot.py`, `ui/synoptic_widget.py`, `help.js`)**: basandosi sul manuale ufficiale `Vitotronic 200-WO1C Service Instructions.pdf` (`6150133 GB`), la pompa sul tubo acqua IDU→Puffer nel Sinottico è tornata **`POMPA IDU / Circolatore IDU`** (animata dal circuito idraulico anche in defrost), mentre **`Ventola ODU`** mostra `heating.primaryCircuit.sensors.rotation` sulla ventola evaporatore dentro al box PdC (fermandosi allo `0%` durante il defrost). In `scripts/autopilot.py`, `_decode_wo1c_logbook` distingue `PRIMAERQUELLE1` → `"Ventola ODU (Evaporatore)"` e `SEK_PUMPE1` → `"Circolatore IDU (Acqua)"`. Service Worker **`vitocal-remote-v37`**.

## 5. STATO CORRENTE & HANDOFF RAPIDO PER NUOVE SESSIONI (02/12/2026)
Questa sezione riassume esattamente dov'è arrivato il progetto, cosa è già live in produzione e cosa è eventualmente rimasto da testare sul campo:

- **Versione PWA Live su GitHub Pages (`https://giacomogussetti-lgtm.github.io/vitocal-remote/`)**: **`vitocal-remote-v38`** (deploy `deploy_pwa.yml`).
  * **Ultimi passi completati (`v25 → v38`)**:
    1. **Audit 02/12 Sera, Fix Tetto `37.5 °C` + Freeze Riavvio (`v38.2`), Defrost Nascosti (`v38.1`) & Foto Morsettiera `L2`**:
       - **Stato Live `02/12 19:55`**: `T_casa = 14.5 °C` (`+7.0 K` da `01/12 08:31` in `35.4 h`, rateo pomeridiano `+0.22 °C/h`, progresso `53%`, `ETA 04/12 05:43–13:55`), `OAT = 1.6 °C`, `LWT = 41.2 °C`, `EWT = 36.8 °C`, `BUF = 39.9 °C`, `Mod = 85%`, `Vent. ODU = 97%`, `d6 = 0`, **`R1/R2 = +0 s` da oltre `9.5 h` (`10:25 → 19:55`, inclusi 6 defrost)**.
       - **Fix `v38.2` (`scripts/autopilot.py`, `scripts/audit_strategy.py`, `49/49` test PASS)**:
         * Rilevato stacco hardware su limite `40.0 °C` alle `18:41` (`BUF = 39.8 °C`, `LWT = 41.3–41.6 °C` con `Shift = +3 → Target = 38.7 °C`, sfiorato nuovamente alle `19:55` a `BUF = 39.9 °C`) + mini ping-pong post-riavvio `19:01–19:31` (`+3 → +2 → +3`). Aggiunto `comfort_normal_max_lwt_c = 37.5 °C` in `PREHEAT_NORMAL` (e non-boost `APPROACH`) così da limitare il target (es. `Shift +2 → 37.7 °C`) evitando il tetto `40 °C`, più freeze `15 min` post-OFF (`comfort_last_off_utc`) al riavvio compressore.
         * `audit_strategy.py`: valutazione `7209` sulla coda del ciclo (ultimi 3 campioni) per distinguere gli stacchi `STACCO LIMITE MAX 40°C!` (`BUF ≥ 39.6` / `LWT ≥ 41.0`) da `7209`.
       - **Fix `v38.1` (`scripts/autopilot.py`, `scripts/audit_strategy.py`)**:
         * Rilevato che alcuni defrost brevi (~2 min) terminati poco prima del poll a 5 min (`02/12 03:55`, `07:20`, `09:50`, `11:55`) arrivavano già con `compressor_phase = 'heating'` ma `LWT < EWT` / `T_suc = 25..38 °C`, causando un crollo curva (`Shift -3 → -7 → -5 → -3`). Aggiunto `_is_defrost_or_post_defrost_sample` (inversione `LWT−EWT ≤ 0.5 K`, `T_suc−OAT ≥ 8.0 K`, o crollo `LWT ≥ 3.0 K` entro 10 min) con freeze 15m + cap discesa max `-1 K/tick` in `PREHEAT_NORMAL`, più guardia steady-state `Tgt − LWT ≤ 2.0 K` ed esclusione tetto massetto `LWT ≥ 38 °C` in `audit_strategy.py`.
       - **Foto Confermate Morsettiera `L3|L2|L1|PE|PE|N3|N2|N1` & Quadro Box**: dalle 3 foto dell'utente si osserva cavo grigio monofase `3G` dedicato (fase su **`L2`**, **`L1`/`L3` vuoti senza ponticelli**, ponticelli rossi di fabbrica presenti su **`N1–N2–N3`**) che sale fuori dall'IDU separato dal fascio principale; `ΔT` su 4 stati (`4.1→4.1 K` allo stacco `R2` `08:00`) + calorimetria `28.8 h` (`201.2 kWhₜ` solo compressore) indicano `0 kW` reali (verosimilmente magnetotermico dedicato OFF o `STB`, utente senza accesso portale e-distribuzione → verifica diretta in box venerdì `04/12`, insieme a foto etichetta circolatore Grundfos nero in alto a destra e impostazione `7902=0 / 7900=1 / 6015=1 / 6040=1 / 7907=1`).
    2. **Doppia Modalità Comfort `Normale (No Resistenza)` vs `Boost Rapido (COP 1)` & Regola Granitica `0-ter` (`vitocal-remote-v38`, 02/12/2026)**:
       - `scripts/autopilot.py`: aggiunti `comfort_boost_enabled = false` (default), `comfort_normal_lead_k = 1.8 K`, `comfort_normal_min_lwt_c = 24.5 °C`, `PREHEAT_NORMAL` con rampa tracciata anti-ping-pong (`deadband` asimmetrico, freeze defrost + 15m post-defrost, salita `10m` / discesa `25–35m`), più cap anti-salto in `APPROACH` quando `comfort_boost_enabled = false`.
       - `scripts/cloud_commander.py` & `scripts/audit_strategy.py`: validazione/toggle `comfort_boost_enabled`, reset automatico a `false` su `Casa Vuota`/`Estate`, audit automatico `PingPong`, `SpintaRampa >= 72%` (`<68%`) e `S1/S2`.
       - PWA `🏠 Casa`: checkbox `⚡ Boost Rapido (Resistenza)` sia in `#comfortActivateModal` (spenta di default) sia in `#homeComfortActivePanel` con warning sintetico `COP 1` e conferma esplicita obbligatoria; documentazione codici WO1C `7900=1 / 6015=1 / 7902=0 / 7907`. Suite **`47/47` test PASS**, Service Worker **`vitocal-remote-v38`**.
    2. **Allineamento Riferimenti UI & Documentazione Manuale Ufficiale WO1C `6150133 GB` (`vitocal-remote-v37`, 02/12/2026)**: separata la *Ventola ODU* (`primaryCircuit.sensors.rotation`, dentro al box PdC) dal *Circolatore acqua IDU↔Puffer* (`SEK_PUMPE1`, sul tubo idraulico), corretti `Target Casa Reale`, `btnActivateFullAutoAway`, badge stato, health-check e cassetto meteo del Sinottico in `comfort_home`/`summer_dhw`, aggiornati testi Help/Logbook e documentata in dettaglio la mappatura ufficiale `Vitotronic 200-WO1C Service Instructions.pdf` (`p.22–25, 45–46, 50–54, 60, 100–101, 152–154, 217, 229, 233–248, 289`).
    2. **Convergenza `v36` (01/12/2026 — Audit 30/11 & Prima Sessione `comfort_home`)**: fix micro-offline/`Stop SP` in `charts.js` + `_sig` blackout in `analytics.py`/`analytics.js`, rinomina `P1 → Ventola ODU`, tabella NIST R410A + calibrazione `M1` unificata, de-contaminazione `thermal_model.py` (`k_rad=0.410`, `FloorInv=38.9%`, `P_min=5.33 kWₜ`, `UA=0.191`), rollback Core `24.5 °C` (`ΔT 17.0 K`), `PUFFER_DRAIN 35m`, `Clean-End Guard T_suc <= -5.5 °C`, fix ripulitura `offline` in `HEATING_SYNC`, grazia 5m + anti ping-pong `Shift` in `comfort_home`, e **Decision Ledger + Roadmap `HTG Normale/Boost` + Checklist Box `04/12`** in `SKILL.md` (`41/41` unit test PASS).
    3. **Logo & Boot Splash Screen Personalizzati + Collasso Stagionale (`v34–v35`)**: icone PWA con nuovo URL cache-busted (`logo-app-180.png`, `logo-app-192.png`, `logo-app-512.png`, `.brand-icon` in header), boot splash full-screen `#appBootSplash` (`splash-boot.jpg`, zero EXIF), e collasso/riordino automatico stagionale (`detectHomeSeasonMode`: in inverno nasconde corpo e stepper di *Solo Acqua Calda (Estate)*; in estate porta *Solo Acqua Calda* in cima e collassa *Riscaldamento Casa*, basandosi su modalità attiva o `T_casa`/`OAT_24h` in `Casa Vuota`).
    4. Tab principale **`🏠 Casa`** ridisegnata per i genitori (`v32–v33`): plancia grafica Casetta di sola lettura (`Esterno` separato fuori tetto; dentro casetta `Aria Casa` e `Acqua Calda` in formato `Ora / Richiesta`), stepper `Temperatura Casa desiderata` e `Temperatura Acqua desiderata` sempre ben visibili, popup guidato all'accensione Riscaldamento (`#comfortActivateModal`) con **accensione automatica bollitore 2h prima dell'arrivo** (`comfort_dhw_auto_on_utc` eseguita da `autopilot.py` anche a telefono spento + opzione `.ics`), checkbox `🚿 Acqua Calda` + timer modificabile quando attivo, conferma esplicita obbligatoria (`↺ Annulla / ✅ Conferma e Invia` + `#homeResultBanner`), stima tempo/meteo spostata dinamicamente dentro il `?` di Riscaldamento Casa (`helpModalDynamicBox`), e comando dedicato `autopilot_update_summer_dhw` per Estate.
    5. **Ottimizzazione iPhone + Android & Onboarding Familiare (`web/js/invite.js`, `v31`)**: safe-area iOS (`env(safe-area-inset-top/left/right/bottom)` su `header`, `nav.bottom-nav`, modali, landscape FAB), anti-zoom `16px` su `.form-input` touch, `web/icons/icon-180.png` + `apple-mobile-web-app-title`, `Authorization: Bearer` per compatibilità Fine-Grained PAT, installazione Android 1-tap via `beforeinstallprompt`, generatore **`👨‍👩‍👧 Invita Familiare`** in `#settingsModal` (cifratura locale AES-256-GCM + PBKDF2-SHA256 con PIN 4 cifre dal PAT già salvato → link `#invite=...` condivisibile su WhatsApp) e wizard guidato anti-trappola `localStorage` iOS.
  * **Stato Autopilota & Verifiche Sul Campo Aperte (`P1..P7` + Box `04/12`)**:
    - Sessione attiva al momento: **`comfort_home`** (`enabled=true`, target `21.0 °C`, `PREHEAT_NORMAL`, ACS `OFF 10 °C`, **`7.5 → 14.5 °C` (`+7.0 K`) in `35.4 h`**, `R1/R2 OFF` da oltre `9.5 h` dalle `10:25`). Parametri `away_antifrost` aggiornati a `min_target_lwt_c = 24.5 °C`, `target_lwt_delta_k = 17.0 K`, `puffer_drain_minutes = 35m`, `Clean-End Guard T_suc <= -5.5 °C` (`49/49` test passati).
    - **Auto-reset BTicino in antigelo (`hg`) in `IDLE`, `ARMED` e `SUMMER_DHW` (`_enforce_bticino_idle_antifrost`, `scripts/autopilot.py`)**: ripristina automaticamente `hg` al tick successivo (`≤ 15 min` in `IDLE`/`SUMMER_DHW`, `≤ 5 min` in `ARMED`) se qualcuno alza il setpoint da Home+Control o a muro, proteggendo con `bticino_allow_on_until_utc` le aperture autorizzate (`ap_anti_seize`, `ap_antifrost_assist`) e agendo solo con `bticino_ok == True`.
    - Da verificare in box venerdì **`04/12`** (Checklist completa Sez. 7 `SKILL.md` da richiamare sul posto con le foto):
      * **3 Anelli WO1C (`6150133 GB`, p. 46, 51, 238–239)**: puffer `7203/7209` (`ON` su `BUF`, `OFF` su `BUF AND EWT`), resistenza `7312` (`LWT < Tgt − 2 K`), modulazione inverter **`730E` + spunto `730F/7310`** (guarda `Tgt − LWT` → verificare su `02/12` se `+1.8 K` in `PREHEAT_NORMAL` tiene `SpintaRampa >= 72%`; prima evidenza `01:31–01:35` OK `Mod 61%` / `S2 +0 s`).
      * **Mistero Resistenza & Ricetta Anti-Blackout Casa 100% Elettrica**: resistenza `111-S` unica in linea prima 3-vie (p. 23, serve anche antilegionella `60 °C`); `6014=0`, `6015=1`, `7902=1` da dump, ma relè `211.3/224.4` senza amperometro (`ΔT` identico `3.0 K` ON vs `3.3 K` OFF) → verificare quadro elettrico/linea potenza, termostato riarmo manuale **`STB`** (p. 101) e consumi `01/12` su contatore (`~30–40 kWh` solo PdC vs `75–160 kWh`). **Target anti-blackout consigliato**: **`7900=1`** (antigelo garantito), **`7902=0`** (no resistenza in riscaldamento), **`6015=1`**, **`6040=1`** (ACS post-riscaldamento **a compressore SPENTO**, p. 49), **`7907=1`** (`~3 kW` Stadio 1 → picco PdC sempre `≤ 3.2 kW`), **`Time prog DHW`** con 1 sola fascia notturna **`Temp. 2` (`600C=60 °C`, es. `03:00–04:30`)** e **`Time prog elec heater`** solo notturno (`02:30–05:00`).
      * **Foto richieste in loco**: `Fig. 33` (`Mod % / Hz / Ventola ODU / SEK_PUMPE1 %`) a 2–3 carichi, `Integral/Timer/Logbook`, `Coding level 1` (`7900..790B`, `6014/6015/6040/600C`, `730E/730F/7310/7312/7340/7343/735A`, `7200/7203/7209`, `8801`), quadro elettrico + `STB`, orologio `P4`, Grundfos `P3`, contatore `P6`.
      * **Dimensionamento & Mantenimento `15 °C`**: `111.A16` centrata per `21 °C` Zona E (`H_tot ≈ 210 W/K`, `C1..C5 = 24/51/74/38/0 h`); a `15 °C` H24 continuo è `3×` sovradimensionata (`ON/OFF`), quindi per assenze a `14–15 °C` usare cicli diurni stile `away_antifrost`.
