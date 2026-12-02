# REGISTRO STATO DI PROGETTO E CHANGELOG
**Progetto**: Gestionale Unificato Viessmann Vitocal 111-S + BTicino Smarther (Abitazione Climatica Montana - Zona E)  
**Ultimo aggiornamento**: 01 Dicembre 2026  
**Autore / Assistente**: Antigravity AI & Giacomo  

---

## 1. OBIETTIVI RAGGIUNTI (FASE 1 — BANOMETRO & DESKTOP GUI)

- [x] **Integrazione Git CLI & Automazione Deploy GitHub al 100% (Addio Drag-and-Drop)**:
  - Installato e configurato Git per Windows con eccezione TinyWall su `C:\Program Files\Git\ucrt64\libexec\git-core\git-remote-https.exe`.
  - Inizializzato repository Git locale collegato a `origin/main` (`giacomogussetti-lgtm/vitocal-remote`).
  - Eseguito primo push e allineamento con successo: rimossi i vecchi file di cache `__pycache__` remoti, protetti tutti i dati sensibili locali (`.env`, `token.save`, database) via `.gitignore`.
  - L'assistente AI ora opera in piena autonomia con commit e push diretti da terminale senza richiedere nessun intervento manuale dell'utente su GitHub Web.
- [x] **Gestione Ritenzione Dati Cloud & Rotazione Automatica (Campionamento 5 Minuti - Finestra 6 Mesi)**:
  - Progettata e implementata l'architettura **"Hot Buffer + Cold Storage"** in `scripts/cloud_logger.py`:
    - **Hot Window**: `data/cloud_telemetry.jsonl` mantiene una finestra scorrevole degli **ultimi 6 mesi (180 giorni)** di campionamento continuo a 5 minuti (`MAX_HOT_SAMPLES = 51840`, soglia `ROTATION_THRESHOLD = 52500`, `MIN_BYTES_BEFORE_CHECK = 32_000_000`). Pesa circa 34.7 MB uncompressed / solo ~3.8 MB trasferiti su 4G grazie alla compressione gzip nativa di GitHub.
    - **Cold Archive**: al superamento della soglia dei 6 mesi, i campioni più vecchi vengono archiviati mensilmente in formato compresso `data/archive/telemetry_YYYY-MM.jsonl.gz`.
    - **Filtri Web Aggiornati**: aggiunti selettori a 30gg, 3 Mesi e 6 Mesi (Tutti) nell'interfaccia PWA.
    - **Compatibilità Desktop & SQLite**: `DatabaseManager.import_file()` supporta nativamente sia file `.jsonl` sia archivi `.jsonl.gz`, permettendo all'applicazione desktop di conservare a vita l'intero storico su SQLite locale (`vitocal_telemetry.db`).
- [x] **Correzione Asse Temporale Continuo nei Grafici Mobile PWA**:
  - Risolto il problema dei campioni visualizzati a intervalli orizzontali equidistanti:
    * Impositata esplicitamente la modalità `distribution: 'linear'` e `bounds: 'ticks'` sulla scala X (`type: 'time'`).
    * Implementato l'ancoraggio proporzionale esatto calcolando dinamicamente `min` e `max` sulle ore attive (`latestMs - hours`), garantendo che intervalli di durata diversa (es. 5 min vs 2 ore) mostrino distanze grafiche rigorosamente proporzionali alla fisica temporale.
    * Aggiornata la versione cache Service Worker (`vitocal-remote-v3`) per forzare l'aggiornamento automatico e istantaneo su tutti gli smartphone senza residui di vecchie cache.
- [x] **Disaccoppiamento Cron GitHub Actions & Integrazione cron-job.org**:
  - Risolto il ritardo tipico dei cron GitHub su runner gratuiti integrando trigger esterno HTTPS via `cron-job.org` (`POST .../dispatches`).
  - Ottenuto campionamento puntuale al secondo esatto, funzionante 24/7 a computer spento.
  - Semplificato `telemetry_logger.yml` rimuovendo lo scheduler interno ridondante e lasciando `workflow_dispatch` gestito con gruppo di concorrenza `concurrency: telemetry-logger`.
- [x] **Configurazione e Sicurezza (.env)**:
  - Client ID e account Viessmann Developer configurati e operativi.
  - Client ID, Client Secret e `read_smarther`/`write_smarther` Refresh Token BTicino/Netatmo configurati.
  - File `.gitignore` impostato per proteggere token, dump e database da commit accidentali.
- [x] **Connettore Viessmann Cloud (`api/viessmann.py`)**:
  - Autenticazione OAuth2 automatica con cache in `token.save`.
  - Risolto bug di targeting: agganciato correttamente il generatore termico `CU401B_S_64` anziché il gateway `Heatbox3`.
  - Scaricato dump integrale di **193 parametri hardware reali** in `data/dumps/viessmann_features.json`.
  - Mappati sensori termodinamici: mandata, ritorno, puffer 200L, ACS, pressione gas caldo (10 bar), temperature gas circuito frigo, modulazione compressore % e COP calcolati.
  - Implementati metodi di scrittura sicura con *read-back check*: curva climatica (slope/shift), temperature setpoint (normale/ridotta) e modalità.
- [x] **Connettore BTicino Smarther (`api/bticino.py`)**:
  - Risolto problema degli scope: abilitati `read_smarther` e `write_smarther`.
  - Rilevata con successo l'abitazione, stanza `Corridoio`, e termostato modulo Smarther `BNS` (firmware 40).
  - Lettura in tempo reale: temperatura ambiente (**7.8 °C**), setpoint (**7.0 °C**), umidità (**61%**), stato relè/pompa Grundfos (0/1).
  - **Risolto Bug di Scrittura Setpoint (Errore 403 Code 13)**:
    - Identificato che per moduli Smarther (`BNS`), l'endpoint Netatmo Energy `/setroomthermpoint` è bloccato da API (`Operation is forbidden`).
    - Migrato all'endpoint Home + Control `POST /api/setstate` con schema specifico per room `therm_setpoint_mode` e `therm_setpoint_temperature`.
    - Testato e verificato con successo su hardware reale: impostazione setpoint manuale, ripristino programma `home`, e modalità antigelo `hg`.
    - Aggiunta gestione trasparente del token scaduto con re-autenticazione automatica.
    - Aggiunta gestione errore transitorio 6 (`device_unreachable`) per preservare i grafici continui senza drop a zero o `None`.
- [x] **Persistenza Dati SQLite (`storage/database.py`)**:
  - Tabella `telemetry_samples` versionata e indicizzata per storicizzazione serie temporali.
- [x] **Diagnostica & Script CLI**:
  - `scripts/feature_dumper.py`: report diagnostico hardware e albero categorie.
  - `test_bench.py`: console interattiva per testare letture e comandi di scrittura senza GUI.
- [x] **Applicazione Desktop PyQt6 (`ui/main_window.py` & `app.py`)**:
  - **Risolto Contrasto Finestre di Dialogo & Popup**:
    - Abilitato motore di rendering cross-platform `Fusion` in `app.py`.
    - Applicato stile scuro ad alto contrasto per tutti i `QMessageBox`, `QDialog` e `QInputDialog`: sfondo ardesia scuro (`#1e222b`), testo bianco brillante ad alta leggibilità (`#f8fafc`) e pulsanti blu cobalto.
  - **Risolto Falso Mismatch su Scrittura Setpoint Viessmann (`api/viessmann.py`)**:
    - Risolto bug della cache interna PyViCare (60s): introdotta invalidazione forzata `clear_cache()` e gestione della sincronizzazione asincrona del cloud per evitare falsi errori di verifica su temperatura normale e ridotta.
  - **Nuovo Sinottico Impianto & Mappatura Sonde (`ui/synoptic_widget.py`)**:
    - Scheda dedicata ad alta risoluzione in stile SCADA industriale:
    - **Risolto Spaziamento e Sovrapposizioni**: allargato il canvas a 1280x600 px con QScrollArea responsive. Spaziate le sezioni idrauliche per garantire zero sovrapposizioni tra tubazioni, etichette e box.
    - I tag di misura su mandata e ritorno primario sono ora flottanti al centro delle campate con indicatori a trattino, senza collidere con i riquadri della PdC e del Puffer.
    - **Integrazione Telemetria Completa Viessmann (14+ parametri)**:
      * Circuito Frigo: Compressore (Stato/Modulazione %), Pressione Gas Caldo (bar), T Gas Caldo, T Gas Liquido, T Gas Aspirazione.
      * Idraulica & Circolatori: Sonda Esterna OAT, Bollitore ACS 220L, Circolatore Primario PdC (%), COP Riscaldamento, COP Totale, COP ACS.
      * Diagnostica: Ore di funzionamento compressore, numero di avvii totali, Curva Climatica (Slope/Shift), Programma e Modo.
    - Puffer inerziale 200L con sfumatura di stratificazione termica e sonda di accumulo.
    - Pompa di rilancio secondaria Grundfos con simbolo SCADA illuminato verde quando attiva.
    - Abitazione con serpentina massetto radiante (200 m²), scheda termostato BTicino Smarther (Corridoio) con temperatura ambiente, setpoint, umidità e stato consenso relè.
    - **Precaricamento Istantaneo all'Avvio**: la finestra principale precarica l'ultimo campione da SQLite all'apertura, popolando subito il sinottico senza attendere il primo polling cloud.
  - **Nuovo Grafico Interattivo Curva Climatica LWT vs OAT (`ui/heating_curve_widget.py`)**:
    - Visualizzazione grafica della temperatura di mandata calcolata in funzione della temperatura esterna (-20 °C a +20 °C).
    - **Riferimento Curva alla Temperatura Normale ($T_{\text{normale}}$)**: chiarito e implementato il legame fisico Viessmann per cui la curva è pivotata sulla Temperatura Normale desiderata.
    - Aggiunta linea tratteggiata verticale violetta sull'asse X al valore di $T_{\text{normale}}$ reale (es. 12.0 °C) e badge informativo sul grafico che riporta parametri e temperatura di riferimento.
    - Sincronizzazione dinamica bidirezionale: variando la Temperatura Normale nei comandi o ricevendo nuova telemetria, l'intera curva trasla parallelamente in tempo reale.
    - Punto di lavoro reale in tempo reale evidenziato con marker dorato (es. a 5.9 °C ➔ mandata calcolata).
    - Fascia verde di sicurezza pavimento radiante (20-38 °C) e linea di warning rossa a 40 °C (limite massetto).
  - **Risolto Errore Salvataggio Curva Climatica (`api/viessmann.py`)**:
    - Risolto errore `name 'time' is not defined` aggiungendo l'import del modulo `time`.
    - Risolto bug critico dell'ordine degli argomenti in PyViCare: la libreria richiede `setHeatingCurve(shift, slope)`. L'invio ora utilizza parametri espliciti a parola chiave `setHeatingCurve(shift=..., slope=...)` garantendo il corretto salvataggio di Inclinazione e Livello su Viessmann Cloud IoT con esito verificato (`Slope: 0.6, Shift: 0`).
  - **Spazio Predisposto per Preset Multi-Dispositivo**:
    - Rimossi i vecchi pulsanti hardcoded provvisori.
    - Introdotto pulsante fittizio `[ ➕ Crea Nuovo Preset Personalizzato ]` per futura configurazione.
    - Aggiunta scheda promemoria dettagliata con spiegazione dell'orchestrazione congiunta Viessmann + BTicino e dell'obiettivo termodinamico di accumulo termico nel massetto nelle ore a massimo COP.
  - **Doppio Clic sugli Assi del Grafico & Range Personalizzato (Auto vs Fixed)**:
    - Implementata classe `ScalableAxisItem`: doppio clic sugli estremi di un asse apre la finestra di dialogo `AxisRangeDialog` per digitare inizio e fondo scala.
    - Possibilità di fissare la scala a valori custom (es. Asse Sx 0-45 °C, Asse Dx 0-100%) o mantenere Auto-Range.
    - Pulsanti di stato dedicati nella barra del grafico (`📐 Scala Sx: AUTO / FIXED`, `📐 Scala Dx: AUTO / FIXED`).
  - **Continuità e Interpolazione Grafici (`connect="finite"`)**:
    - Abilitato `connect="finite"` su tutte le tracce `PlotCurveItem`: i grafici rimangono continui anche in presenza di campioni isolati senza spezzare le linee o lasciare punti isolati.
    - Aggiunto fallback automatico su SQLite in `FetchDataWorker`: se una chiamata al cloud va temporaneamente in timeout, il logger riutilizza l'ultima misura valida nota anziché inserire buchi `NULL`.
    - Bonificate le righe storiche 10-12 nel database locale riallineando la temperatura a 7.8 °C e il setpoint a 7.0 °C.
  - **Dashboard Live**: visualizzazione grafica moderna delle temperature dei due circuiti, stato compressore, modulazione e consenso Grundfos.
  - **Banchetto Comandi & Preset**: slider/box per curva climatica e setpoint con conferma visiva + 4 preset one-click (*Assenza Diurna*, *Solo Antigelo*, *Pre-Riscaldamento*, *Weekend Comfort*).
  - **JSON Feature Inspector**: ricerca e ispezione interattiva formattata di tutti i 193 parametri hardware.
- [x] **Grafici Multi-Asse Avanzati & Ispezione Dinamica (`pyqtgraph`)**:
  - **Mirino Interattivo a Croce (Crosshair Cursor) & HUD Inspector con Snap Magnetico in X**:
    - **Snap Magnetico sull'Asse X sui Punti Acquisiti Reali**: il cursore verticale (`crosshair_v`) non fluttua più nel vuoto sui segmenti interpolati, ma si ancora magneticamente (tramite ricerca binaria $O(\log N)$) alla coordinata temporale esatta del campione reale più vicino.
    - La linea verticale passa esattamente al centro dei marker (`o`) dei campioni misurati.
    - Barra HUD informativa superiore dinamica (`lbl_chart_hover_info`): riporta il numero del campione reale `📍 Campione #id`, data/ora esatta del prelievo e i valori acquisiti sul campo di tutti i canali attivi con codice colore dedicato, indicando chiaramente che non si tratta di valori interpolati.
  - **Evidenziazione Dinamica delle Tracce (Trace Hover Highlight) & Tooltip Fluttuante Interattivo**:
    - **Highlight Curva al Passaggio del Mouse**: quando il puntatore si avvicina a una linea (soglia di prossimità 28 px), la traccia interessata si **ispessisce a 4.5 px**, ingrandisce i marker di campionamento e viene portata in primo piano (`z-order: 100`), mentre le altre tracce sullo sfondo vengono delicatamente attenuate in trasparenza (`alpha 150`).
    - **Badge Fluttuante Dinamico (Tool Dinamico)**: sopra il punto di campionamento esatto agganciato compare un badge semitrasparente scuro con bordo del colore della traccia, riportante il **Nome della Grandezza** e il **Valore Esatto Misurato** (es. *T Accumulo Puffer 200L: 19.8 °C*), affiancato da un punto marker circolare evidenziato in bianco lucido. All'allontanarsi del mouse, le tracce e i marker ripristinano istantaneamente l'aspetto standard senza alcun lag.
  - **Asse Temporale Assoluto (`AbsoluteTimeAxisItem`)**: formattazione intelligente della data e ora locale (`GG/MM HH:MM` o `HH:MM:SS` in base allo zoom).
  - Etichetta chiara sull'asse X: `Tempo Assoluto (Data & Ora Locale)`.
  - Punti di campionamento evidenziati con simboli a cerchietto colorati (`o`).
  - Doppio asse Y sincronizzato: Asse Sinistro per le Temperature (°C), Asse Destro per Modulazione %, Pressione bar, COP e rotazione pompa.
  - **Evidenziazione Eventi ON/OFF**: fasce temporali colorate in background (Ambra traslucida quando il compressore è ON/modulante, Verde traslucido quando la pompa Grundfos è ON).
    - Rimosse le linee verticali di bordo gialle dai `LinearRegionItem` (`pen` e `hoverPen` trasparenti a larghezza 0) per un'estetica minimale ed elegante a sola campitura morbida.
    - Corretta la delimitazione temporale del ciclo: l'area evidenziata si chiude esattamente sull'ultimo istante in cui il dispositivo era attivo anziché estendersi sul campione spento successivo.
    - Aggiunto controllo di coerenza termodinamica in `api/bticino.py` ($T_{setpoint} \le T_{interna} \rightarrow \text{pompa}=0$) per annullare la latenza di sincronizzazione radio/cloud di Netatmo (~60-120 s).
    - Bonificati nel database i campioni 25 e 26.
  - **Gestore Canali con Ricerca Fuzzy (`RapidFuzz`)**: filtro istantaneo tollerante a errori di battitura per selezionare/deselezionare qualsiasi canale con legenda colorata.
  - Pulsante "Auto-Adatta Assi" (Reset Zoom) e supporto pan/zoom mouse indipendente.
- [x] **Ergonomia Comandi Diretti, Steppers, Pulsanti Reset e LED di Sincronizzazione**:
  - **Risolto Bug Hitbox Frecce Spinbox**: rimosso l'offset delle freccette Qt ridefinendo esplicitamente le dimensioni dei subcontrolli (`::up-button`, `::down-button` a 24x15 px con `subcontrol-origin: border`).
  - **Pulsanti Stepper Affiancati `[-]` e `[+]`**: aggiunti grandi bottoni fisici a ogni controllo numerico per incrementare/decrementare a colpo sicuro (0.1 su slope, 1 K su shift, 0.5 °C sui setpoint).
  - **Pulsante di Reset Singolo `↺`**: ogni parametro dispone di un tasto di ripristino istantaneo per rimettere il valore memorizzato/confermato dalla macchina qualora si cambi idea prima dell'invio.
  - **LED di Stato Sincronizzazione Hardware**:
    * 🟢 *Sincronizzato con Vitocal / BTicino*: parametro a video coincide con l'ultimo valore confermato dalla macchina.
    * 🟠 *Modifica in sospeso / Non inviata*: evidenzia visivamente che il valore è stato modificato a video ma non ancora inviato al cloud.
  - **Finestre di Conferma Modale su Tutti i Comandi**: nessun comando viene inviato alla PdC o a BTicino senza un esplicito clic su "Sì" nella finestra modale di riepilogo parametri, prevenendo invii accidentali.
- [x] **Raffinamento Grafico Curva Climatica (`ui/heating_curve_widget.py`)**:
  - Rimossa la linea verticale di riferimento sull'asse X (che generava confusione poiché l'asse X è la temperatura esterna $OAT$ e non la temperatura ambiente interna).
  - La temperatura target normale di riferimento (es. 12.0 °C) è indicata con chiarezza nel badge informativo in testa al grafico e nella tabella dei punti radianti.
  - Rilassato il clamp minimo a 18.0 °C per consentire la corretta visualizzazione delle rette anche con shift negativi.
- [x] **Architettura di Logging Cloud 24/7 (GitHub Actions)**:
  - Creato script headless `scripts/cloud_logger.py`: interroga le API cloud di Viessmann e BTicino senza bisogno di interfaccia grafica o PC acceso, con salvataggio append in formato JSON Lines `data/cloud_telemetry.jsonl`.
  - Creato workflow automatico `.github/workflows/telemetry_logger.yml`: gira ogni 5 minuti (288 run/giorno a minuti illimitati su repo pubblico), archiviando la telemetria continua dell'impianto con risoluzione ad alta densità per catturare ogni ciclo del compressore e della pompa Grundfos.
    - **Collaudato con successo sul repository reale** (`giacomogussetti-lgtm/vitocal-remote` run #3: **SUCCESS in 21s**, lettura e auto-commit verificati).
  - Aggiunto pulsante `☁️ Sync Cloud (GitHub)` nella barra superiore dell'app desktop: importa con un clic tutti i nuovi campioni registrati dal cloud direttamente nel database SQLite locale, ignorando i duplicati.
  - **Auto-Logger Integrato nella UI**:
    - Timer con conto alla rovescia in tempo reale nella barra superiore (`Prossimo: MM:SS`).
    - Intervallo regolabile (5-60 min) per storicizzare automaticamente su SQLite senza dover cliccare a mano.
  - Creato file launcher per Windows `avvia_gestionale.bat`.
- [x] **Sicurezza, Privacy e Controllo Preventivo Pre-Commit**:
  - Creato script di audit `scripts/security_check.py`: esegue scansione con regex su credenziali, token, email personali, MAC address e toponimi geografici.
  - Creato script di esportazione sicura `scripts/prepare_github_export.py`: genera la cartella pulita `github_ready/` escludendo file bytecode, database locali e segreti, eseguendo l'audit automatico prima di confermare.
  - Definita regola permanente Antigravity in `.agents/rules/security-and-privacy.md`: obbligo per tutti gli agenti di verificare l'assenza di dati sensibili prima di qualsiasi push su GitHub.
  - Anonimizzati i riferimenti geografici e personali nei file del codice, sinottico e documentazione.
- [x] **Bug Fix Sincronizzazione Cloud & Rete Mobile (`ui/main_window.py`, `web/js/app.js`, `web_server.py`)**:
  - **Risolto `NameError: name 'time' is not defined` in `ui/main_window.py`**:
    - Aggiunto `import time` mancante tra gli import standard, ripristinando il corretto funzionamento del pulsante `☁️ Sync Cloud (GitHub)` sia all'avvio che su richiesta.
  - **Risolto Blocco CORS Browser su `raw.githubusercontent.com` (`web/js/app.js`)**:
    - Rimosse le intestazioni personalizzate `Cache-Control` e `Pragma` che causavano l'invio di richieste `OPTIONS` preflight bloccate da GitHub con HTTP 403.
    - Il cache-busting è ora gestito in modo pulito e nativo tramite il parametro query URL `?t=${Date.now()}`.
  - **Aggiunto Endpoint Server-Side Proxy `/api/sync-github` (`web_server.py`)**:
    - Consente all'app mobile e web di sincronizzarsi da GitHub con download Python diretto, aggiornando sia il file `cloud_telemetry.jsonl` che il database SQLite.
  - **Risolto Rilevamento IP VPN (`web_server.py`)**:
    - Filtrati i tunnel VPN virtuali (es. Surfshark WireGuard `10.14.0.2`) e data priorità all'indirizzo fisico LAN/Wi-Fi `192.168.1.66` per la connessione da smartphone.
  - Risolto `IndexError` in `_load_latest_db_sample`: corretto il nome colonna `humidity_percent` (era erroneamente mappato su `humidity_corridoio_percent`), migrando a estrazione sicura con `dict(row)`.
  - Risolto mancato refresh UI al clic su `Sync Cloud`: aggiunto `_load_latest_db_sample()` e `_update_charts()` anche quando i dati cloud sono già allineati nel database locale, popolando istantaneamente tutte le 26 sonde del sinottico.
  - **Bypass Cache CDN GitHub Actions (300s Fastly)**: aggiunto parametro di cache-busting `?t={timestamp}` e header `Cache-Control: no-cache` per evitare che la CDN di GitHub serva risposte vecchie di 5 minuti quando viene aggiunto un nuovo campione.
- [x] **Memoria Persistente di Progetto**:
  - Creato e aggiornato `AGENTS.md` per consentire a qualsiasi nuovo agente in nuove chat di riprendere il lavoro immediatamente senza perdere il contesto.
  - Creata la Skill dedicata `.agents/skills/vitocal-remote-expert/SKILL.md`.

---

## 2. VALORI HARDWARE DI RIFERIMENTO RILEVATI SUL CAMPO

| Parametro Hardware | Valore Rilevato (18/11/2026) | Origine / Note |
| :--- | :--- | :--- |
| **Vitocal Modello** | `AWBT-E-AC 111.A16` (CU401B_S_64) | 11 kW split R410A, S/N 7733734301040129 |
| **Temp. Esterna** | 5.9 °C | Sonda esterna Viessmann |
| **Temp. Puffer Inerziale 200L** | 13.2 °C | Sonda superiore buffer top |
| **Temp. Mandata PdC** | 11.5 °C | Circuito secondario mandata |
| **Temp. Ritorno PdC** | 11.7 °C | Ritorno scambiatore |
| **Temp. Bollitore ACS** | 11.4 °C | Bollitore sanitario integrato |
| **Pressione Gas Caldo** | 10.0 bar | Sensore refrigerante alta pressione |
| **Compressore Stato** | Spento (0% modulazione) | 212 avvii, 153.3 ore totali |
| **Curva Climatica Attuale** | Inclinazione = 0.6 \| Livello = 0 | Setpoint target: 12 °C Normale / 12 °C Ridotta |
| **COP Calcolati da Macchina** | Riscaldamento: 3.1 \| ACS: 2.5 \| Totale: 3.0 | COP istantanei/cumulati |
| **Termostato BTicino** | Smarther Thermostat (`BNS`) | Modulo Smarther, FW 40 |
| **Temp. Interna Corridoio** | 7.8 °C | Misurata dal termostato BTicino |
| **Setpoint BTicino** | 7.0 °C (Modo: `home`) | Soglia di consenso |
| **Umidità Corridoio** | 61 % | Sonda igrometrica integrata |
| **Pompa Grundfos** | 0 (Spenta) | Relè aperto (nessuna circolazione radiante) |

---

## 3. PROSSIMI PASSI (ROADMAP FASE 1 & FASE 2)

1. **Logging Continuo Cloud 24/7 (Senza PC acceso a casa)**:
   - Configurazione workflow GitHub Actions con cron schedulato (es. ogni 10 min).
   - Connessione a database cloud SQLite gratuito (Turso libSQL) per salvare le letture nel cloud a costo zero.
- [x] **Modulo Analytics Avanzato & Statistiche X Ore (Desktop & Mobile PWA)**:
  - **Motore di Calcolo Termodinamico (`storage/analytics.py` & `web/js/analytics.js`)**:
    - **Finestra Temporale Dinamica e Personalizzabile**: selezione rapida (6h, 12h, 24h, 48h, 72h, 7 giorni, Tutto) o inserimento di qualsiasi valore $X$ in ore.
    - **Conteggio Avviamenti Reale**: riconciliazione tra delta contatore hardware Vitotronic WO1C (`compressor_starts`) e rilevamento transizioni di ciclo sui campioni densi.
    - **Durate dei Cicli**: calcolo esatto di durata media ($\bar{D}$ min), minima e massima, ore totali di marcia e Duty Cycle %.
    - **Diagnostica Qualità Modulazione ("Ha modulato bene?")**:
      * Valutazione del carico medio inverter durante il funzionamento e rilevamento *short-cycling* sui 200L di puffer.
      * Ripartizione del tempo per fasce di carico: Basso Carico (1-30%), Medio Carico (31-60%), Alto Carico (>60%).
      * Score di salute modulazione (0-100), verdetto sintetico e diagnosi termodinamica approfondita.
    - **Stima Consumo Elettrico (kWh) e Spesa in Bolletta (€)**:
      * Modello di potenza elettrica calibrato sulla Vitocal 111-S split 11 kW (standby 25W, assorbimento inverter proporzionale a modulazione %, pompa primaria interna).
      * Calcolo energia totale kWh, potenza media assorbita e spesa in euro con tariffa configurabile (default 0.25 €/kWh) e proiezione giornaliera.
    - **Verifica Sicurezza Antigelo ("Casa al Sicuro con Minima Spesa")**:
      * Monitoraggio temperatura interna minima registrata, temperatura minima del puffer e dell'aria esterna.
      * Margine di sicurezza in °C rispetto alla soglia di rischio gelo (5.0 °C) e consiglio operativo per non sprecare energia garantendo la protezione totale dell'immobile.
  - **Integrazione Desktop PyQt6 (`ui/main_window.py`)**:
    - Nuova Scheda dedicata `⏱️ Statistiche & Efficienza (X Ore)` con scroll area, controlli stepper, banner sicurezza gelo, 4 card KPI, box qualità modulazione e tabella dettagliata dei singoli cicli.
  - **Integrazione Mobile PWA (`web/`)**:
    - Nuova scheda `Analisi` nella barra inferiore mobile con motore JavaScript client-side istantaneo e visualizzazione responsive touch.
  - **Endpoint REST Flask (`web_server.py`)**:
    - Nuovo endpoint `GET /api/analytics?hours=X&cost_kwh=0.25` per interrogazioni programmatiche.
- [x] **Applicazione Mobile Android PWA & Micro-Server Flask (`web/`, `web_server.py`)**:
  - **Architettura PWA Standalone per Smartphone Android**:
    - Manifest web standard (`web/manifest.json`), icone responsive (192px e 512px) e Service Worker (`web/sw.js`) per caching offline.
    - Installabile direttamente con 1 tocco su Chrome/Brave Android ("Installa app" / "Aggiungi a Home") per avvio a schermo intero nativo senza barra degli indirizzi.
  - **Sinottico SCADA Mobile Vettoriale SVG Responsive (`web/js/synoptic.js`)**:
    - Layout adattivo automatico su dimensione schermo e orientamento: **Verticale Portrait** (`0 0 420 850`, a tutta larghezza senza scroll orizzontale, KPI compatti 3×2) e **Orizzontale Landscape** (`0 0 1260 560`, schema SCADA orizzontale esteso).
    - Schematizzati tutti gli organi principali: **Circolatore Primario PdC (`P1`)** con girante rotante e %, circolatore Grundfos secondario, ventola evaporatore, mini bollitore ACS 220L, Puffer 200L con stratificazione cromatica dinamica e **casetta con tetto a falde** che confronta visivamente **Aria Esterna (OAT)** e **Aria Interna (BTicino Smarther)** con serpentina radiante collegata al circuito secondario.
  - **Grafici Touch Mobile Avanzati (`web/js/charts.js`, Service Worker `vitocal-remote-v5`)**:
    - **Zoom/Pan Solo X a 2 Dita & Toggle Minimale**: pinch + drag con 2 dita esclusivamente su asse X mantenendo la lettura valori a 1 dito in `👆 Leggi`; toggle compatto in alto a destra per passare a `✋ Sposta` (pan a 1 dito) + pulsante `↺ Reset`.
    - **Asse Y Bloccato & Range Tappabile**: durante zoom/pan in X gli assi Y restano fissi; toccando l'asse Y sinistro/destro o le pillole `°C: Auto` / `%: Auto` si imposta e blocca `Y Min`/`Y Max` (con preset rapidi e salvataggio in `localStorage`).
    - **Area Grafico Verticale Amplificata**: barra filtri compatta su riga singola scorrevole e altezza dinamica `clamp(320px, 50dvh, 560px)`.
    - **Bande Verticali Stato Impianto Adiacenti & Disattivabili**: plugin Chart.js `beforeDatasetsDraw` con fasce traslucide e nastro superiore da 6px per `Solo PdC` (Ambra), `Solo Grundfos` (Ciano) e `PdC + Grundfos` (Verde), attivabili/disattivabili singolarmente da legenda e saldate senza buchi tra cambi di stato adiacenti.
    - **Traccia Target LWT Curva (PdC) & Fix Isteresi BTicino**: traccia calcolata `Target LWT Curva (PdC)` basata sulla formula ufficiale Viessmann WO1C `variant2` (attiva fuori da `standby`); `Setpoint BTicino` disattivato di default per evitare compressioni verticali da picchi anti-grippaggio (30 °C), con riepilogo casa/setpoint sempre nel tooltip. Risolto inoltre il bug `setpoint <= temp` in `api/bticino.py` (`setpoint < temp - 0.3`) che mascherava i cicli PID della Grundfos a soglia `8.5 == 8.5 °C`.
  - **App Mobile PWA Bidirezionale, Autopilota Full-Auto & Grafici Pro (`tab-commands`, `scripts/autopilot.py`, `scripts/git_safe_push.py`, `web/js/charts.js`, `web/js/help.js`, Service Worker `vitocal-remote-v9`)**:
    - **Push Race-Free GitHub Actions (`scripts/git_safe_push.py`)**: elimina i conflitti di push concorrente tra `telemetry_logger.yml` e `apply_command.yml` tramite merge cronologico deduplicato di `cloud_telemetry.jsonl` / `data/archive/` e precedenza comandi espliciti su `autopilot_config.json` / `autopilot_state.json`.
    - **Controllo Remoto Completo (4G/5G + LAN)**: nuova scheda `🎛️ Comandi` con conferma modale obbligatoria, LED `🟢 Sincronizzato / 🟠 Da inviare`, stepper, preview Target LWT e stato dinamico del pulsante Hero (`✅ ASSENZA ATTIVA` vs `🛡️ ATTIVA`).
    - **Pannello One-Click "Custodia Automatica Montagna" ("A Prova di Nonni")**: tasto singolo `🛡️ ATTIVA ASSENZA MONTAGNA` con cassetto parametri tunabili, pulsante verifica Secrets sola lettura + test roundtrip timer 2 min (`cronjob_test` con `roundtrip_2m: true`) e banner rapido sul Sinottico.
    - **Motore Autopilota a Macchina a Stati (`scripts/autopilot.py`)**: gestisce `IDLE` → `ARMED` (anti-rimbalzo 20 min) → `HEATING_SYNC` (finestra COP `11:00–16:00` o emergenza gelo/derivata notturna, max `300 min`, Target LWT calcolato e bloccato all'avvio ciclo con formula inversa WO1C) → `PUFFER_DRAIN` (25 min di scarico puffer a PdC spenta) con doppio fail-safe hardware e adattamento automatico della frequenza `cron-job.org` (15m / 5m / 2m).
    - **Grafici Pro, Modalità Smartphone Landscape Immersiva & Guida `(i)`**: header/barra inferiore nascosti su smartphone orizzontale (toggle `☰`), preset visualizzazione, legenda Grafana ad alto contrasto con valori live/scrubbed e doppio-tap Solo, marker `🎯 Stop SP` per stacchi su Target LWT, pillole durata ON zoom-aware nelle bande, KPI dinamici su finestra visibile, salto `⏭️ Ciclo` e modali informativi `(i)` su tutta l'app.
    - **Diagnostica Avanzata Defrost, Antigelo & Resistenza Elettrica (`api/viessmann.py`)**: mappati e storicizzati `compressor_phase`, `frost_protection_status`, `heating_rod_level1_s` e `heating_rod_level2_s` (secondi reali resistenza backup BPHE) + script di audit `scripts/audit_strategy.py` e regola/skill di rigore termodinamico.
    - **Comandi Viessmann Vitocal & BTicino Smarther**: cambio modalità, curva climatica, temperature, boost ACS, fasce orarie settimanali (`setHeatingSchedule`), setpoint manuale con durata, switch programmazione BTicino (`/api/switchhomeschedule`) e preset sincronizzati via `POST /api/command` (LAN) o `apply_command.yml` (4G/5G).
  - **Audit Forense & Termodinamico 21/11–24/11, Autopilota Full-Auto v2 (Soft-Start + Defrost Guard + Anti-Grippaggio), Sinottico Target Reali & Consumi Calibrati (`vitocal-remote-v13`)**:
    - **Fix Glitch Logger Cloud (`api/bticino.py`, `scripts/cloud_logger.py`)**: su `code 6` Netatmo stateless `grundfos_pump_active` restituisce `None` con fallback sull'ultimo valore valido (risolve i falsi buchi neri e le strisce `Solo PdC` del 21/11 e 24/11); aggiunto fallback completo Viessmann su poll vuoti (risolve il falso `Stop SP` del 21/11 13:41).
    - **Nuovi Sensori Diagnostici & Logbook WO1C (`api/viessmann.py`, `models/telemetry.py`, `storage/database.py`, `web/js/app.js`)**: esposti `primary_supply_temp_c` (aria ingresso ODU), `error_counter_d6` (`0` = zero guasti), classi carico inverter `C1..C5` (`heating.compressors.0.statistics.load`) e logbook WO1C decodificato (`KAELTEKR_UMKEHR`, `VERDICHTER1`, `SEK_PUMPE1`) nella scheda Sonde.
    - **Autopilota Full-Auto v2 Ottimizzato (`scripts/autopilot.py`, `scripts/cloud_commander.py`, `data/autopilot_config.json`)**:
      * Calibrazione su modello numerico reale (`k_rad ≈ 0.344 kW/K`, sensore di regolazione WO1C su `T_buffer_top`, pavimento reale inverter `38%`): `target_lwt_delta_k = 15.5`, `min_target_lwt_c = 22.5`, `max_target_lwt_c = 26.5`, `cron_active_minutes = 1` (alta risoluzione 1 min durante marcia PdC).
      * **Soft-Start Anti-Overshoot** (`soft_start_enabled`, pavimento configurabile `21.8 °C`, gradini `+1 °C` ogni `25 min`, anti PI wind-up WO1C), **Defrost Guard Anti-Brina** (`defrost_guard_enabled`, `-1 °C` fino al pavimento BPHE configurabile `22.0 °C` / `T_in + 13.5 K` con **doppia guardia anti-stacco `BUF ≤ cand + 1.0 K` E `EWT ≤ cand − 0.8 K`** basata sul comportamento reale WO1C `7203/7209`) e **Anti-Grippaggio Grundfos** (`anti_seize_days = 4`).
      * **Grafici Mobile Pro v4 Edge-to-Edge & Touch Stile TradingView (`vitocal-remote-v16`, `web/index.html`, `web/css/styles.css`, `web/js/charts.js`, `web/js/help.js`)**: layout a tutta larghezza su smartphone con +70–100 px orizzontali (nascosti titoli Y ruotati e asse destro `yOther` quando inutilizzato) e +100 px verticali (header su 2 righe scorrevoli + KPI ticker 1-riga), gesti touch naturali (1 dito Pan, Tap/Long-Press 180ms Mirino Magnetico con HUD fissa `#chartScrubHud` anti-occlusione + legenda `tabular-nums`, Doppio-Tap Zoom 2.2×/Reset, 2 dita Pinch X), navigatore multi-ciclo `◀ Ciclo ▶` e filtro legenda `🎯 Solo attivi`.
      * **Zero Soglie Hardcoded & Modello Matematico Auto-Convergente (`scripts/thermal_model.py`, `data/thermal_model.json`, `vitocal-remote-v15`)**: esposte in PWA (`web/index.html`, `commands.js`, `help.js`) e `cloud_commander.py` tutte le soglie fisiche (`defrost_min_safe_lwt_c`, `defrost_min_delta_k`, `soft_start_min_lwt_c`, `defrost_guard_oat_max_c`, `inverter_min_mod_pct`) + motore matematico Bayesiano che identifica `k_rad`, floor inverter, caduta BPHE defrost e dispersione UA edificio a ogni ciclo, con widget live in PWA e regola ferrea anti-hardcoding.
      * **Pianificatore Meteo Dinamico Open-Meteo, Anti-Short-Cycle, Pre-Armamento Predittivo & Glass-Box UI (`scripts/weather_planner.py`, `scripts/autopilot.py`, `scripts/test_autopilot_weather.py`, `vitocal-remote-v17`)**:
        - Finestra COP dinamica oraria basata su $\text{COP}_{\text{netto}}(T_{\text{ext}}, RH\%, \text{precip}, \text{radiazione})$ con coordinate lette solo da GitHub Secrets / `.env` (`WEATHER_LAT`, `WEATHER_LON`, `WEATHER_ELEVATION_M`) e cache sanitizzata `data/weather_forecast.json`.
        - Self-tuning automatico su telemetria reale (`oat_bias_c` con Bayesian shrinkage, `oat_mae_c`, `tin_projection_mae_c`, `frost_penalty_scale`).
        - Risolti i casi limite di fine finestra: **Anti-Micro-Ciclo** (`min_cycle_minutes = 120`, rinvio se notte sicura o estensione garantita fino a `max_window_extension_minutes` con allineamento fascia hardware WO1C), **Pre-Armamento Predittivo** in finestra calda contro gelate notturne, e **Arbitraggio Meteo** anti-starvation.
        - **Unificazione Modelli EN 14511 & Letteratura (`thermal_model.py`, `storage/analytics.py`, `charts.js`, `weather_planner.py`, `vitocal-remote-v19`)**: allineati tutti i modelli di potenza e COP ai dati EN 14511 Vitocal `111.A16` (A7/W35 `4.37–4.50`, A2/W35 `3.32`, A-7/W35 `2.72`), eliminato il gradino binario pioggia sostituendolo con curva continua brina/precipitazioni + infiltrazione vento.
        - **Anti-Slittamento Finestra, Estensione Meteo-Aware & LWT Intelligente su Gelo (`scripts/autopilot.py`, `scripts/weather_planner.py`, `scripts/thermal_model.py`, `data/autopilot_config.json`, `vitocal-remote-v20`)**:
          * **Anti-Slittamento a 3 Livelli**: blocco finestra `window_lock_before_start_minutes = 90` + *Guardia Emergenza* (mai posticipo oltre `≤ T_emerg + 0.2 °C`) + posticipo asimmetrico max 1/giorno.
          * **Estensione Meteo-Aware `T_min` Fine Ciclo (`min_cycle_end_temp_c = 8.2 °C`) + Fix `stop_max_dur`**: risolto bug che poteva fermare il ciclo 5 min dopo l'estensione; ora l'estensione opera a step di `+60 min` (fino a max 2 step / `420 min` / tetto `18:30`, aggiornando sia fascia WO1C sia timer manuale BTicino), **chiude anticipatamente appena `T_casa ≥ 8.2 °C`** durante l'extra, ed estende **solo se** fermarsi mette a rischio emergenza notturna (`min_tin < safe_floor`) oppure il COP dell'ora extra (`next_hour_cop_net`) è entro `0.25` dalla finestra di domani (rifiutando l'estensione serale svantaggiosa se la notte è sicura e domani è molto più mite).
          * **LWT Intelligente SCOP-First con Guardia Anti-ON/OFF (`adaptive_model_apply_targets = true`)**: dimostrato sui dati reali (`k_rad = 0.413`, `α = 0.0161`, `UA = 0.179`) che 6–7h dolci a `LWT 23.0 °C` consumano **`-7%..-13%`** in bolletta rispetto a 3.5–4h a `26.5–28.5 °C`. Aggiornato `recommend_operating_targets` per calcolare il pavimento anti-ON/OFF sulla temperatura di fine ciclo (`ref_tin_end = min(T_max, T_in + 0.8)` → protezione massima a `OAT` miti dove `P_min(OAT)` è alto, es. `24.2 °C` a `+8 °C`), tenere LWT bassa (`22.5–23.5 °C`) a `OAT ≥ 0 °C` usando il budget durata adattivo, e scalare progressivamente verso `26.5 °C` solo su gelo reale (`OAT ≤ -2..-8 °C`). Aggiunta verifica obbligatoria a ogni nuovo giorno in `.agents/rules/thermodynamic-rigor-and-telemetry-audit.md` e `.agents/skills/vitocal-thermodynamic-tuning/SKILL.md` per confermare l'assenza di ON/OFF a `38–42%` (con obbligo di rollback immediato se si verificassero stacchi).
          * **Banner Autopilota Unificato nel Sinottico (`vitocal-remote-v20`)**: innestato il cassetto espandibile `☀️ Finestra Target` con mini previsioni direttamente all'interno del banner `🛡️ AUTOPILOTA FULL-AUTO` in `tab-synoptic` (visibile solo quando Full-Auto è attivo; clic sull'intestazione apre `Comandi`, clic sulla riga finestra espande le previsioni).
          * **Audit Reale 26/11, Contro-Audit Indipendente, Tuning Fine `(SP, Shift)` `0.5 °C`, Anticipo Estensione 15m, Previsione Casa 30h & Indicatore Live Anti-Stacco WO1C Ricalibrato (`vitocal-remote-v22`)**:
            - Rilevati dai log del 26/11 (4 avvii, `SP=12 → Target 21.4 °C`, `Def #1 LWT_min 11.8 °C`, taglio fascia alle `13:56:30` per drift orologio WO1C +3.5m) e perfezionati da contro-audit su tutti i 1.907 campioni e sulle 193 features hardware:
              1. **Tuning Fine `(SP, Shift ∈ [-1, 0, +1])` su `Slope = 0.6` (`compute_optimal_sp_and_shift_for_target_lwt`)**: risolve i salti grossolani da `1.5 °C` del solo `SP` intero portando la precisione a `~0.3–0.5 °C` (es. `23.4 °C` a `OAT +4.7 °C` invece di `24.4 °C`), mantenendo intatta la pendenza `0.6` per sicurezza autonoma anti-gelo offline e resettando `Shift = 0` in `IDLE`; rialzati i pavimenti (`min_target_lwt_c=23.5`, `defrost_min_safe_lwt_c=23.0`, `soft_start_min_lwt_c=22.8`) e disattivato il down-step Soft-Start con brina `MEDIO/ALTO` a `SP ≤ 14` per massimizzare la riserva BPHE prima del 1° defrost.
              2. **Pre-Estensione `-15 min` + Fix `base_window_end_local`**: estende fascia WO1C (+10m buffer anti-drift orologio) prima della scadenza e preserva l'uscita anticipata a `8.2 °C` anche per cicli partiti dopo l'inizio finestra.
              3. **Revisione Meteo & `T_casa` 30h**: `tin_projection_mae_c` filtrato solo su standby, striscia `hourly_preview` continua su 30h (`🏠` vs `🔥 °↑`), clamp `cop_dry = 6.0`, `Guardia Emergenza` affinata a `t_emerg + 0.10` (`6.9 °C`) e blocco `committed_window_start` solo dalle `05:00` (evita anticipi notturni prematuri alle `09:00`).
              4. **Tachimetro SCADA Live Anti-Stacco WO1C (`7209` / `7203` / BPHE Defrost) Integrato nel Sinottico, Cockpit, Grafici & Audit (`vitocal-remote-v23`)**:
                 - Ridisegnato `#wo1cCutoffMarginCard` in stile Cockpit industriale con quadrante semicircolare SVG a 3 zone (`0–63%` Verde, `64–84%` Ambra, `85–100%` Rosso), indice flottante anti-sovrapposizione, memoria del picco dell'ultimo ciclo anche in Standby (espandibile con un tocco) e ricalibrazione sui 1.907 campioni reali (`~38% 🟢` a regime stazionario).
                 - Innestato direttamente dentro il cilindro **Puffer 200L** sia nel Sinottico PWA (`web/js/synoptic.js` Portrait + Landscape con micro-barre `TESTA` e `FONDO`) sia nel Sinottico Desktop PyQt6 (`ui/synoptic_widget.py`), oltre al nuovo canale grafico storico `Saturaz. Anti-Stacco 7209 (%)` (`_wo1c_sat_pct` in `web/js/charts.js`).
                 - Integrato il monitoraggio obbligatorio dell'indicatore `7209` in `scripts/audit_strategy.py` (`--- AUDIT INDICATORE ANTI-STACCO WO1C (7209 / 7203) ---` con `SatMax %`, ripartizione `% 🟢/🟡/🔴` e near-miss `≥ 82%`) e nelle regole/skill di inizio conversazione.
              5. **Affinamento Asintotico `k_rad_end` (`t ≥ 90m`), Bilancio Chiuso `H_tot` & Checklist Prove Future (`P1..P6`)**: aggiunto `k_rad_end_kw_per_k` in `scripts/thermal_model.py` per catturare il decadimento `-15%..-35%` dello scambio pavimento a massetto caldo nel calcolo anti-ON/OFF; documentato `H_tot = 189–231 W/K` (`~210 W/K` centrale) e curva comfort `21.0 °C` di riferimento (`Slope = 0.6, Shift = -5..-6 K`); escluso il test locale *Modalità Silenziosa* WO1C poiché non attivabile/disattivabile da remoto (`P1..P6` in `vitocal-thermodynamic-tuning/SKILL.md`).
        - Fix `scripts/git_safe_push.py` (`telemetry` mode ora committa `data/thermal_model.json` e `data/weather_forecast.json`) + suite da 20 test isolati (`python scripts/test_autopilot_weather.py`).
  - **Allineamento Riferimenti UI Mode-Aware, Separazione Ventola ODU / Pompa IDU & Documentazione Manuale Ufficiale WO1C `6150133 GB` (`vitocal-remote-v37`, 02/12/2026)**:
    - **Sinottico & UI Mode-Aware (`web/js/synoptic.js`, `web/js/commands.js`, `web/js/app.js`)**: risolto il bug in cui in `comfort_home` o `summer_dhw` il Sinottico SVG (`Target Casa Reale`, `apStateBadge`) e il cassetto meteo (`renderSynopticWeatherDrawer`) mostravano il target `7.5–8.8 °C` e la finestra `11:00–16:00` di `away_antifrost`; sistemati anche `btnActivateFullAutoAway`, `apMetricWindow`, badge `COMFORT_ACTIVE` e `updateConnectionHealthUI`.
    - **Separazione Ventola ODU vs Circolatore Acqua IDU (`web/js/synoptic.js`, `scripts/autopilot.py`, `ui/synoptic_widget.py`, `web/js/help.js`)**: sul tubo acqua IDU→Puffer ripristinata l'etichetta **`POMPA IDU / Circolatore IDU`** (animata anche durante defrost), mentre `heating.primaryCircuit.sensors.rotation` (`%`) pilota graficamente l'elica evaporatore dentro il box PdC (**`VENT. ODU`**); in `autopilot.py`, `_decode_wo1c_logbook` traduce `PRIMAERQUELLE1` → `"Ventola ODU (Evaporatore)"` e `SEK_PUMPE1` → `"Circolatore IDU (Acqua)"`.
    - **Documentazione Autorevole dal Manuale `documenti esterni/Vitotronic 200-WO1C Service Instructions.pdf` (`6150133 GB`) & Fix Fascia Continua `00:00–24:00`**: mappati in `AGENTS.md`, `vitocal-remote-expert/SKILL.md` e `vitocal-thermodynamic-tuning/SKILL.md` i 3 circuiti ufficiali (`primaryCircuit` = aria ODU, `secondaryCircuit` = acqua IDU↔Puffer, `HC1` = pavimento radiante), `5010`, allarmi `AA`/`AB`, antigelo `Standby`, criteri completi `heatingRod` (`7900/7902/7905/7907/790B/7312`), `Defrost integral` (`10–35` vs `40–70 K·min`), `Load class C1..C5 = ΔTV`, parametri avvio `730E/730F/7310`, schermata locale `Fig. 33` per calibrazione `Mod % ↔ Hz` e Silent Mode `8801`. Risolto anche il buco notturno `23:45–23:55` in `api/viessmann.py` / `scripts/cloud_commander.py` / `scripts/autopilot.py` abilitando `end="24:00"` (con fallback automatico `23:50`) + auto-upgrade one-shot live (`comfort_schedule_24h_applied`). Suite **`43/43` test PASS**, Service Worker **`vitocal-remote-v37`**.
  - **Audit 01/12 (30/11 + Comfort H24), Fix Micro-Offline/`Stop SP`, Ventola ODU (`P1`), Calibrazione `M1`/NIST R410A, Rollback `24.5 °C` & Decision Ledger (`vitocal-remote-v36`, 01/12/2026)**:
    - **Fix Micro-Offline & Falsi `Stop SP` (`web/js/charts.js`, `storage/analytics.py`, `web/js/analytics.js`)**: aggiunto `bridgeShortOfflineStates` (`≤ 10 min`) per non spezzare cicli né generare falsi `🎯 Stop SP` sui bordi di singoli poll `unreachable` (il `30/11` passa da falsi `5 cicli / 4 Stop SP` agli esatti **`3 cicli / 2 Stop SP`**); corretto inoltre `_sig` in `mark_frozen_blackout_samples` (aggiunti `compressor_active` e `compressor_phase`) per non marcare mai campioni standby come cloni blackout.
    - **Correzione Fisica `P1 = Ventola ODU` (`web/js/*`, `ui/*`, `scripts/audit_strategy.py`)**: chiarito e rinominato in tutta la UI che `heating.primaryCircuit.sensors.rotation` è la velocità della **Ventola ODU** (evaporatore esterno), mentre la pompa acqua interna IDU→Puffer lavora a portata fissa al 100%.
    - **Tabella NIST R410A + Calibrazione `M1` Unificata & De-Contaminazione `thermal_model.py`**: sostituita la formula logaritmica `22.86*ln(P)-38.4` con la tabella NIST R410A su `storage/analytics.py` e `scripts/thermal_model.py` (già presente in `charts.js`), riallineata `M1` (`0.10 + 3.10*(m/100)*p_factor + FanODU + GF`, `η = 0.42/0.41/0.39`, cap `5.0`) alla fisica idraulica `ΔT = LWT − EWT` a portata costante, esclusi blackout e sessioni `comfort_home` da `fit_thermal_model` e normalizzato il check stazionario `|ΔBUF|/dt ≤ 0.06 K/min` (`k_rad = 0.410`, `FloorInv = 38.9%`, `P_min = 5.33 kWₜ`, `ΔBPHE = -9.3 K / ΔBuf = -5.5 K`, `UA = 0.191`).
    - **Autopilota `v36`, Comfort H24 & Governance Granitica (`scripts/autopilot.py`, `data/autopilot_config.json`, `SKILL.md`)**: rollback `min_target_lwt_c: 24.0 → 24.5 °C` (`target_lwt_delta_k: 16.5 → 17.0 K`), `puffer_drain_minutes: 25 → 35m`, `Clean-End Guard` stretto a `T_suc <= -5.5 °C`, ripulitura `last_action_reason` offline al ripristino in `HEATING_SYNC`, grazia 5m post-avvio Comfort contro falso reassert BTicino, anti ping-pong `Shift ±1` in `PREHEAT_BOOST`, diagnosi `Comp vs Resistenza` in `audit_strategy.py`, più **Sezione 6 (Decision & Experiment Ledger)** e **Sezione 7 (`HTG Normale` vs `HTG Boost` + Checklist Box `04/12`)** in `vitocal-thermodynamic-tuning/SKILL.md`. Suite **`41/41` test PASS**, Service Worker **`vitocal-remote-v36`**.
  - **Cache-Busting Icone Home (`logo-app-*.png`) & Collasso Stagionale Automatico `Inverno ↔ Estate` (`vitocal-remote-v35`, 29/11/2026)**:
    - Create `web/icons/logo-app-180.png`, `logo-app-192.png`, `logo-app-512.png` e aggiornati `manifest.json`, `index.html` e `sw.js` (`vitocal-remote-v35`) per forzare il refresh dell'icona Home Screen su Android/iOS rispetto ai vecchi file `icon-*.png`.
    - Implementato **`detectHomeSeasonMode`** (`web/js/commands.js`, `web/css/styles.css`): in inverno (o con `comfort_home` attivo) collassa automaticamente `☀️ Solo Acqua Calda` in una sola riga sotto `#homeSeasonalDivider` nascondendo stepper e tasto (zero tocchi sbagliati dei genitori!); in estate (`summer_dhw` oppure in `Casa Vuota` con `T_casa ≥ 18 °C` e media `OAT_24h ≥ 15 °C`) sposta `☀️ Solo Acqua Calda` in cima e collassa `🔥 Riscaldamento Casa`, mantenendo sempre espandibile al tocco l'altra stagione.
  - **Logo App & Boot Splash Screen Personalizzati (`vitocal-remote-v34`, 29/11/2026)**:
    - Rigenerate le icone PWA (`icon-180.png`, `icon-192.png`, `icon-512.png`, ritratto di famiglia senza metadati EXIF, centrato `maskable`-safe con sfumatura laterale morbida) e `.brand-icon` circolare nell'header.
    - Aggiunto `#appBootSplash` full-screen all'avvio dell'app (`web/icons/splash-boot.jpg` senza EXIF, ~2s con barra di avanzamento e chiusura istantanea al tocco, bypass su `#invite=` e su reload tecnico di aggiornamento Service Worker **`vitocal-remote-v34`**).
  - **Plancia Casetta `Letta / Richiesta`, Popup Guidato Avvio + Timer Auto Acqua & Stima Tempo nell'Help `?` (`vitocal-remote-v33`, 29/11/2026)**:
    - **Plancia Grafica Casetta Sola Lettura (`.home-house-dashboard`, `web/index.html`, `web/css/styles.css`, `web/js/commands.js`)**: separazione visiva netta dai pulsanti azione; `🌲 Esterno` è isolato fuori dal tetto SVG della casetta mentre dentro la casetta compaiono `🏠 Aria Casa` e `🚿 Acqua Calda` nel formato **`Ora / Richiesta`** (es. `19.2° / 21.0°`, `8.2° / Antigelo`, `12° / OFF`, o `12° / ⏰ Ven 17:00`).
    - **Stepper Sempre Visibili + Popup Guidato all'Avvio (`#comfortActivateModal`)**: rimossi i micro-cassetti che si perdevano; `Temperatura Casa desiderata` è subito visibile sopra `ACCENDI RISCALDAMENTO` (e `Temperatura Acqua desiderata` sopra `ATTIVA SOLO ACQUA CALDA`). All'accensione del Riscaldamento si apre un popup guidato che chiede cosa fare con l'acqua calda tra 3 scelte: **`⏰ Accendila da sola prima dell'arrivo`** (2h prima, salvando `comfort_dhw_auto_on_utc`), **`🚿 Sì, accendila subito`**, o **`⏸️ No, la accenderò io a mano`** con opzione **`📅 Salva promemoria in Calendario` (`.ics`)**.
    - **Automazione Timer Acqua Lato Server (`scripts/autopilot.py`, `scripts/cloud_commander.py`)**: `_run_comfort_home_tick` controlla `comfort_dhw_auto_on_utc` e all'orario previsto attiva in automatico `comfort_dhw_enabled = True` scrivendo il bollitore a `comfort_dhw_temp_c` anche a telefono spento (resettato automaticamente su passaggio a `Casa Vuota` o `Estate`; test `37/37` PASS).
    - **Checkbox `🚿 Acqua Calda` + Conferma Esplicita & Stima Tempo nell'Help (`web/js/help.js`)**: in Riscaldamento attivo, `chkHomeComfortDhw` gestisce la spunta dell'acqua calda con box timer `#homeDhwAutoTimerBox` (imposta/cambia/annulla via `#dhwTimerModal`) e barra obbligatoria `↺ Annulla / ✅ Conferma e Invia`. La stima tempo + meteo è stata spostata dinamicamente dentro il `?` di `RISCALDAMENTO CASA` (`renderHomeWarmupIntoHelp`), alleggerendo la schermata principale. Service Worker aggiornato a **`vitocal-remote-v33`**.
  - **Semplificazione Radicata Tab `🏠 Casa` (Opzione A), Help `?`, Controllo Acqua Estate & Conferma Esplicita (`vitocal-remote-v32`, 29/11/2026)**:
    - **Fascia Sola Lettura Piatta (`.home-telemetry-strip`, `web/index.html`, `web/css/styles.css`)**: rimossi i 3 box bordati stile bottone (`Casa Adesso`, `Esterno`, `Acqua Calda`) sostituendoli con una barra di lettura piatta separata da sottili linee verticali (`Casa | Esterno | Acqua`) e stato sintetico in alto, per eliminare l'ambiguità visiva dei box cliccabili.
    - **Taglio Testi & Aiuto `?` per Genitori (`web/js/help.js`)**: rimossi tutti i sottotitoli prolissi dalle card di `🏠 Casa`; aggiunti 5 bottoni circolari **`?`** (`home_status_temps`, `home_mode_comfort`, `home_comfort_dhw`, `home_mode_away`, `home_mode_summer`) con spiegazioni brevi e chiare prive di gergo tecnico.
    - **Stima Tempo Integrata in Riscaldamento Casa (`<details id="homeWarmupDetails">`)**: eliminato il rettangolone separato `#homeWarmupCard` in fondo alla pagina; ora vive dentro `#cardHomeComfort` come espandibile compatto (1 riga chiusa + micro-barra `%` quando attiva, dettaglio e previsioni multi-giorno al tocco).
    - **Opzione A + Controllo Temperatura Estate (`scripts/cloud_commander.py`, `web/js/commands.js`)**: pannelli controlli visibili direttamente solo sulla card della modalità attiva (sulle card spente rimane un piccolo espandibile discreto `⚙️ Temperatura di avvio`), aggiunto stepper `Temperatura Acqua` (`40–52 °C`) + `⚡ Doccia Extra` in `☀️ Solo Acqua Calda (Estate)` e nuovo comando validato `autopilot_update_summer_dhw` (`1` sola scrittura `set_dhw_temperature` quando Estate è attiva; suite test ampliata a **36/36 test PASS**).
    - **Conferma Esplicita Obbligatoria su Ogni Setpoint & Toggle**: nessun finto cambio stato locale senza invio; ogni variazione con `+`/`−` mostra la pillola `Da inviare` e la barra **`↺ Annulla` / `✅ Conferma e Invia`** (`#homeComfortDirtyBar`, `#homeSummerDirtyBar`) passando sempre dalla modale di conferma e mostrando `#homeResultBanner` (`✅ Comando ricevuto e confermato dalla PdC!`) alla risposta del server. Service Worker aggiornato a **`vitocal-remote-v32`**.
  - **Onboarding Familiare Cifrato con PIN, Ottimizzazione iPhone (Notch/Safe-Area/Anti-Zoom) & Installazione 1-Tap Android (`vitocal-remote-v31`, 29/11/2026)**:
    - **Ottimizzazione Nativa iOS & Android (`web/index.html`, `web/manifest.json`, `web/css/styles.css`, `web/icons/icon-180.png`)**: aggiunti `env(safe-area-inset-top/left/right/bottom)` su `header`, `nav.bottom-nav`, modali e controlli landscape (fix notch e Dynamic Island su iPhone), `font-size: 16px` su `.form-input` touch (previene lo zoom automatico di Safari), `<meta name="apple-mobile-web-app-title" content="Vitocal">`, icona Apple `180x180`, e `id`/`scope` nel manifest. Aggiornati gli header GitHub REST API in `app.js`/`commands.js` da `token` a `Bearer` per piena compatibilità anche con Fine-Grained PAT.
    - **Invito Familiare Cifrato AES-256-GCM + Wizard Guidato (`web/js/invite.js`, `web/js/help.js`, `web/sw.js`)**:
      * In `⚙️ Impostazioni` (`#inviteFamilyCard`), il sistema pesca automaticamente il `repo` e il `PAT` già salvati (con opzione avanzata per PAT dedicato), cifra localmente con **WebCrypto AES-256-GCM + PBKDF2-SHA256** protetto da **PIN a 4 cifre** (con fallback HMAC-SHA256 su HTTP LAN) e genera un link `#invite=...` condivisibile con un tocco su WhatsApp (`navigator.share` / `wa.me`), senza mai trasmettere il token in chiaro.
      * Su **Android (Chrome)**: l'apertura del link chiede solo le 4 cifre del PIN, verifica la chiave live su GitHub, salva in `localStorage` e propone l'installazione 1-tap tramite `beforeinstallprompt`.
      * Su **iPhone (iOS)**: riconosce browser in-app (WhatsApp/Instagram) avvisando di aprire in Safari; in Safari guida al **1° tocco «Copia Chiave»** (aggirando l'isolamento del `localStorage` tra Safari e Home Screen) → **«Aggiungi alla schermata Home»**; all'apertura dell'icona sulla Home apre in automatico la schermata `Incolla Chiave + PIN 4 cifre` con verifica live immediata.
  - **Gerarchia Visiva `🏠 Casa`, Cornice Animata Attiva & Guardia Invernale Estate (`vitocal-remote-v29`, 29/11/2026)**:
    - **Contrasto Inequivocabile Attivo vs Spento (`web/css/styles.css`, `web/js/commands.js`)**: eliminati i colori fluo dai pulsanti spenti (ora su fondo scuro con solo bordo sottile d'accento); **solo** la modalità attiva riceve la barra CTA piena e una **cornice animata a bagliore e onda luminosa perimetrale** con badge `● ATTIVO ORA` pulsante e label pulita `✓ ... ATTIVO ORA`.
    - **Separazione Modalità Estate (Opzione 1, `web/index.html`, `web/js/commands.js`)**: `☀️ SOLO ACQUA CALDA (ESTATE)` spostata sotto il divisore `☀️ SOLO MESI ESTIVI`, stile discreto, sottotitolo esplicito che rimanda ad «Acqua Calda Sanitaria» sopra, avviso inline con `OAT <= 12 °C` e avviso dedicato nel popup di conferma se premuta col freddo.
    - **Checklist `P7` & Protocollo Verifica Trigger Defrost WO1C**: documentato in `SKILL.md`, `thermodynamic-rigor-and-telemetry-audit.md` e `AGENTS.md` il test empirico su `cold_evap_minutes_since_defrost` (`T_suc <= -1.5 °C`, `≥15m` reali vs eventuali trigger WO1C più sensibili a `T_suc < 0 °C` / rugiada). Service Worker aggiornato a **`vitocal-remote-v30`** (sostituito `⏻` con SVG power inline per compatibilità font Android).
  - **Fix Deploy GitHub Pages, Auto-Aggiornamento PWA, Testi "PdC" & Clean-End Guard Intelligente (`vitocal-remote-v28`, 29/11/2026)**:
    - **Deploy PWA ripristinato (`.github/workflows/deploy_pwa.yml`)**: le versioni `v26` e `v27` non erano mai arrivate online (`deploy-pages@v4` falliva con `No artifacts named "github-pages"` pur essendo l'artifact caricato). Workflow riscritto nella pipeline ufficiale a 2 job (`build` → `deploy`) con `upload-pages-artifact@v5` / `deploy-pages@v5`.
    - **Auto-aggiornamento PWA (`web/js/app.js`)**: `reg.update()` all'apertura + ricarica automatica una sola volta su `controllerchange` quando viene pubblicata una nuova versione (Service Worker `vitocal-remote-v28`).
    - **Testi corretti**: eliminato ogni riferimento a "caldaia" nella PWA, sostituito con "PdC" / "pompa di calore (PdC)".
    - **Clean-End Guard consapevole dell'evaporatore (`scripts/autopilot.py`)**: nuovo accumulatore `cold_evap_minutes_since_defrost` (minuti di compressore con `T_suc <= -1.5 °C`, o `OAT <= 2.5 °C` se la sonda manca). L'attesa parte **solo** se l'evaporatore è davvero in brina e il timer freddo cumulato è a `30–52 min` (oppure `30–52m` post-defrost con almeno `15m` reali di brina se già tracciato); senza brina stop immediato, e attesa interrotta subito se `T_suc` risale sopra `0 °C`. Tetto rigido sempre `20 min`. Aggiunto anche `reconfigure(encoding="utf-8")` in `scripts/audit_strategy.py` per esecuzione pulita su console Windows `cp1252`. Suite **35/35 test PASS**.
  - **Stima Riscaldamento Meteo Multi-Giorno (7 giorni / 168h) & Pulsanti CTA Casa ad Alta Visibilità (`vitocal-remote-v27`, 29/11/2026)**:
    - **Previsioni Open-Meteo 7 Giorni & ETA Fisica (`scripts/weather_planner.py`, `scripts/autopilot.py`, `web/js/commands.js`)**: estesa la query Open-Meteo da 3 a **7 giorni (168h)** senza consumare chiamate extra e preservando la storia past calibration (`hourly_clean[:72]`). La simulazione ETA (`compute_comfort_warmup_eta` + `computeComfortWarmupEtaClient`) integra ora ora-per-ora le previsioni su tutti i giorni di riscaldamento con bias OAT calibrato, carico vento e derating psicrometrico brina/defrost, mostrando in `#homeWarmupCard` sia il riepilogo meteo sia la striscia scorrevole multi-giorno `#homeWarmupDailyStrip`.
    - **Tasti Modalità Immediati & Inequivocabili in `🏠 Casa` (`web/index.html`, `web/css/styles.css`, `web/js/commands.js`, `web/sw.js`)**: ridisegnate le card modalità con pulsanti CTA a tutta larghezza ad alto contrasto (`ACCENDI RISCALDAMENTO CASA`, `ATTIVA CASA VUOTA`, `ATTIVA SOLO ACQUA CALDA`, oltre a `ACCENDI` sul sotto-tasto ACS) che si trasformano in barra di conferma attiva (`✅ ... ATTIVO ORA`) quando selezionati. Suite ampliata a **34/34 test PASS**.
  - **Sotto-Tasto Separato Acqua Calda in Comfort, Defrost Clean-End Guard & Audit Automatico Comfort H24 (`vitocal-remote-v26`, 29/11/2026)**:
    - **ACS Separata in Comfort (`comfort_dhw_enabled = false` di default)**: in `🏠 Casa` il bollitore sanitario ha un sotto-tasto dedicato `🚿 ACQUA CALDA SANITARIA` (SPENTA a `10 °C` finché la casa si scalda in anticipo, accendibile a `45 °C` ~1.5–2h prima dell'arrivo anche a Comfort già in corso), con ricalcolo immediato della stima ETA.
    - **Defrost Clean-End Guard (`scripts/autopilot.py`)**: a fine ciclo `away_antifrost` con `OAT <= 5.0 °C`, se l'impianto si trova tra `30` e `55 min` dall'ultimo defrost (prossimo al timer cumulativo WO1C di `46 min`), rimanda lo spegnimento di max `+20 min` per completare lo sbrinamento su puffer caldo (~25 °C) e staccare subito dopo, azzerando il timer ed evitando defrost immediati a freddo alla ripartenza successiva.
    - **Audit Automatico Comfort H24 & Regola #0-bis (`scripts/audit_strategy.py`, `.agents/rules/thermodynamic-rigor-and-telemetry-audit.md`)**: aggiunta sezione `AUDIT SESSIONI HEATING COMFORT H24 & QUOTE API` nell'audit automatico di inizio chat (rateo `°C/h` vs ETA, modulazione `<=48%`, overshoot, trim, ripristini BTicino e quota API 24h). Suite ampliata a **32/32 test PASS**.
  - **Nuova Tab Principale "🏠 Casa" A Prova di Genitori, Modalità Comfort H24 a 3 Fasi, Estate Solo ACS, Quota Guard & Fix `ap_cold_drop_lift` (`vitocal-remote-v25`, 29/11/2026)**:
    - **Audit 29/11 & Fix `ap_cold_drop_lift` (`scripts/autopilot.py`, `data/autopilot_config.json`)**: verificato su `18` episodi defrost reali il timer cumulativo WO1C (`46.0 ± 1.0 min` di compressore freddo persistente anche tra soste notturne, causa del defrost dopo 6 min alle `11:12`), zero stacchi `7209` sul ciclo `11:04–14:44`, e corretto `ap_cold_drop_lift` (soglia `min_target_lwt_c - 0.8` e preferenza `Shift +1` invece di `SP +1`), portando il Core Casa Vuota a `min_target_lwt_c = 24.0 °C` / `target_lwt_delta_k = 16.5 K`.
    - **Modalità `comfort_home` (Riscaldamento Casa H24) & `summer_dhw` (`scripts/autopilot.py`, `scripts/cloud_commander.py`)**: controllo automatico a 3 fasi su curva `Slope = 0.6` (`PREHEAT_BOOST` fino a `39 °C` max `40 °C`, `APPROACH`, `MAINTAIN` `Shift -5 K` con auto-trim lento `±1 K` cooldown `180m`, `OVERHEAT_PAUSE`), BTicino come relè puro ON/OFF (`26.0 °C`, timer `24h` rinnovato ogni `12h`, ripristinato al tick successivo in caso di tocco a muro), nuovi comandi `autopilot_activate_comfort`, `autopilot_update_comfort_targets`, `autopilot_activate_summer`, più reset completo (`dhw=10 °C`, `Shift=0`, `SP=12 °C`) su `autopilot_activate_away`.
    - **Polling Dinamico Multi-Modalità & Quota Guard Anti-429 (`scripts/autopilot.py`)**: `3 min` nelle prime `5h` dall'avvio Comfort, poi `5 min` H24, `15 min` in Estate Solo ACS, `15/5/1 min` in Casa Vuota, con protezione automatica **Quota Guard** (`≥1150` chiamate Viessmann 24h → cron `≥5m`; `≥1300` → cron `≥10m`).
    - **PWA `v25`: Tab `🏠 Casa`, Stima ETA & Contatore API Sempre Visibile (`web/index.html`, `web/css/styles.css`, `web/js/app.js`, `web/js/commands.js`, `web/js/help.js`, `web/sw.js`)**: nuova schermata iniziale semplificata con tastoni giganti a stato inequivocabile, stepper `T_casa` (`21.0 °C`) e `ACS` (`45 °C`), blocco doppio-clic durante l'invio, stima dinamica tempo di riscaldamento + barra avanzamento `%`, pillola live Quote API nell'header (`⚡ X/1450 · Ym`) e card compatta ripristinata in `Comandi`. Suite `test_autopilot_weather.py` ampliata e superata (**29/29 test PASS**).
  - **Hardening Blackout, Autopilota Core Solido (`11:00–16:00`), Legge Esatta Stacco `7209` a 3 Condizioni & Pulizia PWA 5 Tab (`vitocal-remote-v24`, 28/11/2026)**:
    - **Protezione Blackout & Cloni Gateway (`models/telemetry.py`, `scripts/cloud_logger.py`, `storage/analytics.py`, `web/js/analytics.js`, `web/js/charts.js`, `web/js/app.js`)**: tracciati flag espliciti `viessmann_ok`, `bticino_ok`, `stale_fallback`; rilevamento cloni congelati (`>=5` campioni attivi identici) per escludere automaticamente falsi defrost e ore attive fantasma (es. `27/11 14:08–15:16`); banner globale `#commOfflineBanner`, pallino stato rosso e banda grafica grigia `📡 Offline`.
    - **Autopilota Core Solido (`data/autopilot_config.json`, `scripts/autopilot.py`, `scripts/weather_planner.py`, `scripts/cloud_commander.py`)**: ricerca meteo limitata alla fascia solare `>= 11:00` (`11:00–17:00`), disattivati di default `predictive_prearm_enabled`, `soft_start_enabled`, `defrost_guard_enabled`, `soft_curve_tuning_enabled` e `adaptive_model_apply_targets` (mantenendo **tutti** i micro-parametri visibili/editabili in UI), target acqua basale rialzato (`target_lwt_delta_k = 17.0`, `min_target_lwt_c = 24.5 °C`), buffer orologio WO1C `+10 min` su tutte le fasce inclusa la `11:00–16:00`, fix `_load_recent_samples(limit=2500)` e lock finestra solo da `ARMED`/`HEATING_SYNC`.
    - **Legge Esatta Stacco `7209` & Indicatori Grafici (`web/js/synoptic.js`, `web/js/charts.js`, `scripts/audit_strategy.py`)**: calibrazione AND-gate a 3 condizioni reali (`LWT >= Tgt_eff + 3.85 K`, `BUF >= Tgt_eff + 2.20 K` in salita, `EWT >= Tgt_eff - 0.35 K`, con alleggerimento in frenata PI `Mod <= 52%`); rimossa la card Cockpit ridondante dal Sinottico lasciando il misuratore nel Puffer 200L SVG; aggiunta nei Grafici la barra immediata live/scrub `#chartOffMarginStrip` (`Lontano da OFF: +X.X °C`) + traccia rossa tratteggiata `Soglia Stacco OFF` (`_wo1c_off_ceiling_c`).
    - **Riorganizzazione PWA a 5 Tab Pulite (`vitocal-remote-v24`)**: bottom-nav a 5 schede (`Sinottico`, `Grafici`, `Comandi`, `Analisi`, `Sonde`), spostate `Sync`, `PAT` e `Monitor Quote API` nella modale header `⚙️` (`#settingsModal`), rimosse card duplicate/obsolete in `Sinottico` e `Comandi`, fix `Antigelo Hardware WO1C` (`SORVEGLIANZA (<2°C)`), correzione refuso `~120 m²` in `ui/synoptic_widget.py` e suite ampliata a 23 test (`test_autopilot_weather.py`).
    - **Audit Quantitativo Storico & Documentazione Fisica (`28/11/2026`, `AGENTS.md`, rules & skills)**: verificato su `1.088` campioni stazionari il pavimento continuo inverter (`38–41%`, `~5.93 kWₜ`), la correlazione diretta `88% ↔ T_suc -12..-18 °C ↔ defrost 45 min` vs `40% ↔ T_suc -1.5 °C`, il bilancio reale `4.5–5h` in fascia calda (`~7.86 kWhₑ/gg`) rispetto a cicli extra-lunghi `8.5h` fuori fascia (`~8.03 kWhₑ/gg`) o spinti a `28.5 °C` (`~9.23 kWhₑ/gg`), il dimensionamento `~1.05 kW` (custodia `8 °C`, `~6×`) vs `~6.3 kW` (`20 °C` abitati a `-10 °C` Zona E su `182.4 h` / `C1..C5 = 24/49/62/29/0 h`), e il comportamento di memoria non volatile (`Zeitprogramm`) del *Funzionamento silenzioso* locale WO1C.
        - Rafforzata la **Regola #0 di Inizio Conversazione** nelle rules e skill di progetto per eseguire sempre `audit_strategy.py` e `thermal_model.py` prima di ogni analisi.
      * **Protocollo Ferreo Post-Ciclo (7 punti)** codificato in `.agents/rules/thermodynamic-rigor-and-telemetry-audit.md`, `.agents/skills/vitocal-thermodynamic-tuning/SKILL.md` e `scripts/audit_strategy.py`.
    - **Sinottico PWA & Desktop con Target Reali (`web/js/synoptic.js`, `web/index.html`, `ui/synoptic_widget.py`)**: sostituito il setpoint dummy BTicino con **Target Acqua (Puffer)** e **Target Casa Reale** (`7.5–8.8 °C`).
    - **Grafici Pro v3 & Consumi Calibrati (`web/js/charts.js`, `web/js/analytics.js`, `storage/analytics.py`)**: filtro anti-glitch sulle bande di stato, 6 canali diagnostici R410A (condensazione NIST, sottoraffreddamento, depressione evaporatore, surriscaldamento scarico, ΔPuffer-Target, aria ODU), integrazione trapezoidale kWh elettrici/termici con penalità defrost e COP netto reale, più registro consumi giornalieri (`#dailyConsumptionLedger`).
  - **Grafici Pro v2 (Resa Termica, ΔT Primario, P1 & Cerca Canali), Sinottico Ottimizzato, UX Comandi & Monitor Quote API (`web/`, `scripts/autopilot.py`, `scripts/cloud_commander.py`, Service Worker `vitocal-remote-v12`)**:
    - **Resa Termica nelle Bande ON & KPI (`web/js/charts.js`)**: espandendo/zoomando il grafico, le pillole sulle bande mostrano progressivamente anche la resa termica stimata del ciclo (`~kWhₜ` e `kWₜ` medi da modulazione + COP) e il riepilogo totale entra nella barra KPI `#chartWindowStats` e nel tooltip.
    - **Nuove Tracce Core & Cerca Canali Espandibile (`🔍 + Canali`)**: aggiunte `ΔT Primario (LWT−EWT)` e `Circolatore Primario P1 (%)` tra i canali core (attive di default nel preset `Inverter`), più `#channelSearchDrawer` subito sotto `.chart-header` per aggiungere/rimuovere 18 canali extra con persistenza in `localStorage`. Fix v12: `✕` (`#btnClearChannelSearch`) ed `Esc` chiudono/puliscono la barra di ricerca ridimensionando il canvas, isolato `#btnToggleChannelSearch` da `.btn-preset-chip[data-preset]`, sbloccato X-pan continuo su tutto lo storico (`getPanLimits` + drag desktop in `Leggi`/`Sposta`, reset sicuro `suppressSingleTouchUntilRelease` e ricalcolo scala Y al toggle canali da zoomato).
    - **Sinottico Ottimizzato, Letture Rapide Collassabili & Mini-Badge Resistenza S1/S2 (`web/js/synoptic.js`, `web/index.html`)**: rimossa la riga testuale Grundfos; spostato lo stato Autopilota in cima alla tab Sinottico con le 6 card di lettura rapida racchiuse sotto in `<details id="synopticKpiDrawer">` chiuso di default; mini-badge compatto `RESIST. S1/S2` allineato sotto `ΔT PRIM.` (mostra stato/minuti di oggi `OFF · 0m`, mentre la scheda Sonde distingue `Oggi` vs totale storico di vita `133.5h / 132.2h`).
    - **UX Comandi Ridisegnata, Profili Smart & Timeline 24h (`web/js/commands.js`, `scripts/cloud_commander.py`)**: introdotti scenari preconfigurati e profili personalizzati salvabili (`apply_full_profile`) che coordinano PdC + consenso pompa BTicino, più il pianificatore grafico 24h (`#pdcScheduleTimeline`) con selezione rapida dei 7 giorni, template e preset orari salvabili.
    - **Frequenza Dinamica Editabile (`min 1 min`), Self-Tuning Soft & Monitor Quote API (`scripts/autopilot.py`, `scripts/cloud_logger.py`)**: rimossi i bottoni di test cron, sostituiti da intervalli editabili (`IDLE` 1–60m, `ARMED` 1–30m, `ATTIVO` 1–15m), opzione opzionale *Self-Tuning Soft Curva* (`−1 K` anti-overshoot senza tagliare Grundfos) e monitor quote live (letture + scritture) per Viessmann, BTicino/Netatmo, cron-job.org e GitHub.
  - **Grafici Touch Mobile Interattivi (`web/js/charts.js`)**:
    - **Risolto Bug di Spaziatura Temporale (Scala Continua su Asse X)**:
      * Sostituita la precedente scala a categorie (che posizionava i campioni in modo rigidamente equidistante, distorcendo i buchi temporali o le letture ravvicinate) con una scala temporale continua reale (`type: 'time'`).
      * Integrato l'adapter `chartjs-adapter-date-fns` con dataset a coordinate `{ x: timestamp_ms, y: val }`: ora 58 minuti di intervallo occupano esattamente 58 volte lo spazio di un campione a 1 minuto, preservando fedelmente le reali pendenze fisiche del raffreddamento termico.
      * Bundle delle librerie (`chart.min.js` e `chartjs-adapter-date-fns.bundle.min.js`) salvati localmente in `web/js/` e gestiti dal Service Worker v2 offline-first per funzionamento garantito senza internet né CDN.
      * Multi-asse Y per temperature (°C) e grandezze modulazione/bar/COP.
      * Selettori rapidi d'intervallo temporale (6h, 24h, 3 giorni, Tutti) e pillole per accendere/spegnere singoli canali con tooltip informativo esteso e formattazione italiana.
  - **Sincronizzazione Intelligente a 3 Vie (`web/js/app.js`)**:
    1. *Sync Automatico Cloud GitHub*: polling in background ogni 120s da `raw.githubusercontent.com` con cache-busting per leggere gli aggiornamenti generati ogni 5 minuti da GitHub Actions.
    2. *Trigger Campionamento On-Demand (GitHub Action)*: pulsante per avviare subito il workflow GitHub Actions (`workflow_dispatch`) con token.
    3. *Interrogazione Diretta API Live (Backend Locale)*: endpoint `/api/refresh-direct` per campionamento istantaneo senza passare dal cloud quando connessi in rete locale.
  - **Launcher Doppio-Clic & Micro-Server Python (`web_server.py`, `avvia_app_mobile.bat`)**:
    - Server Flask leggero su porta 8080 con rilevamento automatico dell'IP locale per connessione immediata da smartphone nella stessa rete Wi-Fi.
  - **Workflow Deploy Automatico su GitHub Pages (`.github/workflows/deploy_pwa.yml`)**:
    - Pubblicazione automatica dell'app web PWA su GitHub Pages per l'accesso 24/7 da smartphone in 4G/5G da qualsiasi parte del mondo a costo zero.
  - **Compilatore Automatico APK Android Nativo (`.github/workflows/build_apk.yml`)**:
    - Workflow cloud che ad ogni aggiornamento della cartella `web/` compila automaticamente l'app in pacchetto nativo `.apk` (via Capacitor), scaricabile direttamente da GitHub Actions Artifacts.
  - **Skill Dedicate per l'Assistente AI (`.agents/skills/`)**:
    - `vitocal-remote-expert`: manuale operativo di bordo, mappatura sensori, runbook e protezione termodinamica.
    - `vitocal-build-deploy`: guida per esportazione, audit di sicurezza pre-commit, gestione dei file nascosti (`.github/workflows/`) su GitHub Web e controllo della finestra di ritenzione.
    - `vitocal-thermodynamic-tuning`: workflow obbligatorio di audit telemetria (`scripts/audit_strategy.py`) prima di qualsiasi modifica a strategie o soglie, unito alla regola di rigore fisico (zero supposizioni non misurate).

---

## 3. WORK IN PROGRESS & ROADMAP (FASE 2)

### A. Verifica Portata Circolatore in Centrale Termica
- Verifica a vista del modello esatto del circolatore secondario in centrale termica (UPM3 / ALPHA1 L) e test di portata/durata cicli con curva III costante vs Radiante.
- Calibrazione fine della curva di pre-riscaldamento Comfort sul primo soggiorno reale (`8 °C → 21 °C`).

### B. Decimazione Dati Adattiva nei Grafici Web (LTTB - Largest Triangle Three Buckets)
- Inserimento di un algoritmo di decimazione client-side leggero per visualizzare grafici plurimensili (fino a 6 mesi / 50.000 campioni) a 60 fps fluidi su qualsiasi smartphone senza rallentamenti grafici.

### C. Completato (29/11/2026) — Auto-Reset BTicino in `IDLE` / `ARMED` / `SUMMER_DHW`
- Implementato `_enforce_bticino_idle_antifrost` in `scripts/autopilot.py`: se qualcuno alza il termostato da app Home+Control o a muro durante `IDLE`, `ARMED` o `SUMMER_DHW`, al tick successivo (`≤ 15 min` in `IDLE`/`SUMMER_DHW`, `≤ 5 min` in `ARMED`) l'autopilota riporta automaticamente il BTicino in modalità antigelo `hg` (`ap_idle_bticino_reassert` / `ap_summer_bticino_reassert`).
- Protette con `bticino_allow_on_until_utc` le aperture legittime della Grundfos (`ap_anti_seize` 17 min, `ap_antifrost_assist` 32 min) e bloccata qualsiasi scrittura se `bticino_ok == False`. Suite `scripts/test_autopilot_weather.py` estesa e superata (**38/38 test PASS**).
