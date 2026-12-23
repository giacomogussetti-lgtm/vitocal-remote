/**
 * Tap-to-explain Contextual Help System (`data-help-key`) for Vitocal Remote PWA.
 * Explains every Autopilot parameter, hardware command, and diagnostic chart feature
 * in clear Italian via a non-intrusive bottom/center modal sheet.
 */

const HELP_CATALOG = {
  home_status_temps: {
    title: "🏠 Letture della Casa (Sola Lettura)",
    what: "Questa plancia in alto non è un tasto: mostra solo le temperature misurate adesso dai sensori reali dell'impianto. Fuori dalla casetta vedi l'aria esterna; dentro la casetta vedi i due valori controllati da noi.",
    impact: "Sotto «Aria Casa» e «Acqua Calda» trovi sempre: valore letto adesso / valore richiesto (ad esempio 19.2° / 21.0°, oppure 12° / OFF se spenta, oppure ⏰ ora di accensione automatica).",
    tip: "Per modificare qualsiasi temperatura usa invece i tasti + e − nelle schede qui sotto e premi poi «✅ Conferma e Invia»."
  },
  home_mode_comfort: {
    title: "🔥 Riscaldamento Casa & Guida Temperature",
    what: "Porta e mantiene la casa alla temperatura scelta H24 usando solo la pompa di calore ad alta efficienza. In rampa puoi lasciare «Ottimizzato» (default: meno defrost e bolletta più bassa), scegliere «Rapido» oppure indicare quando arrivi.",
    impact: "Sotto trovi una tabellina pratica basata sulla bolletta reale Hera (~0,28 €/kWh variabile) e sui consumi misurati della mansarda senza cappotto, più la stima aggiornata con il meteo dei prossimi giorni.",
    tip: "Se lasci 15 °C o meno per qualche giorno, tra le 01:30 e le 10:00 con esterno > +0,5 °C la pompa fa una pausa notturna automatica per risparmiare."
  },
  ap_legionella: {
    title: "🦠 Antilegionella Notturna Automatica (60 °C)",
    what: "Porta il bollitore dell'acqua calda a 60 °C SOLO di notte nella finestra hardware Silent + resistenza L1 (22:20–05:50) e SOLO a casa abitata (mai in Assenza Antigelo).",
    impact: "Avvio di default alle 03:00 (ore ammesse 23, 00, 01, 02, 03) con stop di sicurezza alle 05:40 per chiudere sempre prima delle 05:50. Dopo lungo fermo (≥ 5 gg): in Estate Solo ACS parte la 1ª notte utile; in Riscaldamento Casa freddo (< 24h e casa > 3 °C sotto target) rimanda automaticamente alla 2ª notte per dare priorità al massetto; poi ripete 1 volta ogni 7 giorni.",
    tip: "Con Silent Mode (compressore ≤ 63%), Gewiss tarato a 6,5 kW e WO1C su 6040=0 / 6008=70 / 600D=4, il parallelo notturno resta entro il limite continuo del contatore (6,6 kW) e L1 non entra mai di giorno sulle docce."
  },
  ap_solar_pause: {
    title: "☀️ Pausa Solare Automatica (Zero ON/OFF & Stop Grundfos)",
    what: "Quando il sole o altri apporti portano la casa sopra il target (default +0.5 °C), mette i pavimenti in pausa passando la PdC in modalità Solo ACS (o Standby se l'acqua calda è spenta).",
    impact: "Una volta che il puffer è sceso a BUF ≤ T_casa + 5.0 °C, spegne anche il circolatore Grundfos per conservare il calore residuo nel puffer ed evitare perdite verso il box freddo. Quando la casa rientra (T_casa ≤ target + 0.2 °C dopo almeno 45 min, o prima se il puffer si è raffreddato sotto LWT_eq − 5.5 K), riapre la Grundfos 1 ciclo prima e riavvia la PdC con mandata dolce anti-defrost.",
    tip: "Preserva l'inerzia termica evitando lo svuotamento completo del puffer e i picchi serali all'88% di modulazione."
  },
  home_comfort_night: {
    title: "🌙 Temperatura Notturna Adattiva (22:30–08:30)",
    what: "Controllo a 3 vie «Spenta / ✨ Auto / Manuale» sulla fascia consigliata 22:30–08:30 (10 ore). Sfrutta la Silent Mode serale (22:00) e salta le ore più fredde e umide dell'alba (06:00–08:30): finché casa è sopra la soglia, la pompa di calore si spegne davvero (scarico puffer e stop Grundfos) così il pavimento si rinfresca e si evitano sbrinamenti notturni.",
    impact: "In «✨ Auto» sceglie da sola −1,0 / −1,5 °C dal meteo e blocca quel target per tutta la notte (evitando riavvii da aggiornamenti meteo), con bypass automatico in gelo intenso (previsione ≤ −7 °C o esterno live ≤ −6 °C). In qualsiasi modalità una guardia di sicurezza riattiva la circolazione se il puffer nel box scende ≤ 14 °C. L'isteresi anti-pendolamento garantisce 45 min di pausa min e, dopo un riavvio, 90 min di marcia min e +0,5 °C prima di poter ristaccare.",
    tip: "Se la casa è fredda in risalita dopo un'assenza, la riduzione notturna si sospende da sola finché non arrivate a regime. Dopo ogni modifica premi «✅ Conferma e Invia»."
  },
  home_comfort_dhw: {
    title: "🚿 Acqua Calda (Docce & Sanitari)",
    what: "La spunta accende o spegne il bollitore dell'acqua calda mentre il riscaldamento della casa è attivo. Se è spenta, puoi comunque programmare l'ora di arrivo e farla partire da sola 2 ore prima.",
    impact: "Ogni modifica (spunta o gradi) va confermata con «✅ Conferma e Invia» prima di essere inviata alla pompa di calore (~35 secondi). Da freddo il bollitore impiega circa 1 ora e mezza.",
    tip: "Se siete in tanti a fare la doccia di fila, premi «⚡ Doccia Extra»."
  },
  home_mode_away: {
    title: "🛡️ Casa Vuota (Antigelo)",
    what: "È la modalità da tenere sempre attiva quando in casa non c'è nessuno.",
    impact: "Spegne il riscaldamento e l'acqua calda al minimo indispensabile, sorvegliando la temperatura in automatico ed evitando qualsiasi rischio di gelo per i tubi nelle ore più fredde.",
    tip: "Premi questo tasto quando riparti dalla montagna per tornare a casa."
  },
  home_mode_summer: {
    title: "☀️ Solo Acqua Calda (Estate)",
    what: "Modalità pensata per i mesi estivi: scalda solo l'acqua sanitaria (es. 45 °C) e lascia completamente spento il riscaldamento dei pavimenti.",
    impact: "Non va usata in inverno se vuoi scaldare la casa: in inverno usa invece «Riscaldamento Casa» e accendi lì dentro «Acqua Calda». Quando Estate è attiva puoi regolare i gradi dell'acqua e premere «✅ Conferma e Invia».",
    tip: "Se hai bisogno di molta acqua calda subito in estate, premi «⚡ Doccia Extra»."
  },
  ap_away_hero: {
    title: "🛡️ Custodia Automatica Montagna (Full-Auto)",
    what: "Attiva la gestione completamente autonoma quando la casa è vuota: mette la PdC in Standby (fascia sicurezza diurna), il bollitore ACS a 10 °C e il BTicino in Antigelo (7.0 °C).",
    impact: "Finché casa resta sopra T_min il compressore sta spento (consumo quasi zero). Quando serve calore aspetta le ore più calde, calcola il Target LWT ideale, accende PdC + Grundfos insieme e infine svuota il puffer.",
    tip: "Usa un solo tocco per attivare prima di partire. Quando torni, premi 'Disattiva (Manuale)' per riprendere i comandi liberi."
  },
  ap_t_min: {
    title: "🌡️ Soglia Avvio T_min (°C)",
    what: "Temperatura aria interna (letta dal BTicino in Corridoio) sotto la quale l'Autopilota inizia a prenotare un ciclo di riscaldamento.",
    impact: "Deve restare ≤ T_min per almeno 20 minuti consecutivi (anti-rimbalzo) prima di passare in stato ARMED. Abbassandola si risparmia energia; alzandola si tiene la casa più tiepida.",
    tip: "Per casa vuota invernale, 7.0–7.5 °C offre ottimo margine sopra al gelo con pochissime accensioni."
  },
  ap_t_max: {
    title: "🏁 Soglia Stacco T_max (°C)",
    what: "Temperatura aria interna alla quale il ciclo attivo spegne il compressore (PdC in Standby) ed entra nella fase di scarico puffer.",
    impact: "La banda (T_max − T_min, es. 7.5 → 8.8 °C) definisce l'isteresi lunga che evita brevi ON/OFF e permette al compressore inverter di fare una tirata lunga continua.",
    tip: "Ricorda che grazie all'inerzia del massetto la casa continua a salire leggermente anche dopo lo stacco."
  },
  ap_t_emergency: {
    title: "🚨 Emergenza Notte (°C)",
    what: "Soglia minima assoluta di sicurezza antigelo, valida 24 ore su 24.",
    impact: "Se T casa scende ≤ Emergenza (o se scende rapidamente ≤ -0.18 °C/h con proiezione a 6h sotto questa soglia), l'Autopilota ignora la finestra COP diurna e parte subito anche di notte.",
    tip: "Tienila almeno 1.5–2 °C sopra la soglia critica dei tubi (6.5–6.8 °C è un paracadute molto sicuro)."
  },
  ap_delta_lwt: {
    title: "🎯 Salto Acqua ΔT (K) su Puffer",
    what: "Differenza aggiunta alla temperatura casa per calcolare l'obiettivo acqua sulla Sonda Puffer 150L (su cui regola la WO1C): Target Acqua = clamp(T_in + ΔT, Min, Max).",
    impact: "Sui log reali (k_radiante ≈ 0.34 kW/K), +15.5 K porta il puffer a ~22.5–23.5 °C (mandata ~24 °C): il pavimento assorbe ~4.8 kWₜ continui facendo modulare la 11 kW dolce al 35–55% con pochissimi defrost.",
    tip: "15.0–16.0 K è lo sweet spot: più basso rischierebbe di avvicinare la potenza minima (~3.5 kWₜ); oltre 18 K alza la modulazione e moltiplica la brina a OAT 2–5 °C."
  },
  ap_lwt_bounds: {
    title: "🌡️ Limiti Min / Max Target Acqua (°C)",
    what: "Pavimento e soffitto di sicurezza per il Target Acqua (Puffer) calcolato dall'Autopilota.",
    impact: "Min = 22.0 °C garantisce sempre un salto sufficiente sul radiante per evitare cicli ON/OFF brevi; Max = 26.5 °C evita sovratemperature inutili a basso COP.",
    tip: "Mantieni 22.0–26.5 °C in custodia invernale; alza solo se vuoi riscaldare casa rapidamente prima di un arrivo."
  },
  ap_soft_start: {
    title: "🚀 Rampa Soft-Start Anti-Overshoot",
    what: "All'avvio a freddo (puffer a ~11 °C), parte 1–2 °C sotto il setpoint finale e sale di +1 °C ogni N minuti (o quando il puffer raggiunge il gradino).",
    impact: "Evita che la WO1C veda un errore iniziale di +14 K saturando l'integrale PI all'88% (causa dell'overshoot a 28.8 °C del 21/11 e della brina precoce al minuto 7 del 24/11).",
    tip: "Con passo 25 min, l'avvio resta dolce al 45–60% e raggiunge il regime senza picchi."
  },
  ap_defrost_guard: {
    title: "❄️ Defrost Guard Anti-Brina",
    what: "Monitora gli episodi di sbrinamento del ciclo attivo e la depressione evaporatore (OAT − T_aspirazione) quando l'aria esterna è nella fascia umida ≤ 5.5 °C.",
    impact: "Se rileva troppi defrost (≥ soglia) o evaporatore ghiacciato ad alta modulazione, riduce il setpoint PdC di −1 °C (solo quando Puffer ≤ nuovo target + 1 K, così da non provocare stacchi isteretici WO1C!).",
    tip: "Spezza il circolo vizioso 88% ↔ Defrost ogni 48 minuti, risparmiando fino al 20–25% di elettricità nelle giornate nebbiose."
  },
  ap_anti_seize: {
    title: "💧 Anti-Grippaggio Smart Grundfos (Giorni)",
    what: "Poiché in Full-Auto la modalità 'hg' del BTicino sovrascrive la programmazione giornaliera dell'app Home + Control, questo timer avvia la sola Grundfos per 15 min alle 12:00 se resta ferma per più di N giorni consecutivi.",
    impact: "Protegge il rotore bagnato della pompa nelle mezze stagioni miti senza sprecare cicli ogni singola mattina in inverno (quando già gira per ore nei cicli di riscaldamento).",
    tip: "4 giorni (0 = disattivo) è il compromesso ideale tra protezione meccanica e zero sprechi."
  },
  ap_bphe_floors: {
    title: "🛡️ Pavimenti Sicurezza BPHE, Soft-Start & Anti-ON/OFF",
    what: "Soglie minime fisiche configurabili (mai hardcoded): Pavimento BPHE Defrost (22.0 °C) protegge lo scambiatore durante l'inversione di sbrinamento; Pavimento Soft-Start (21.8 °C) limita il gradino d'avvio a freddo; ΔT Min Anti-ON/OFF (+13.5 K) impedisce al Target di scendere sotto la capacità minima di assorbimento del pavimento.",
    impact: "Sui dati reali del 24/11 ogni sbrinamento fa scendere LWT di 8–10 K: mantenere il puffer ≥ 22.0 °C garantisce LWT ≥ 13–14 °C in defrost (zero errori antigelo BPHE, zero resistenza elettrica S1/S2) e mantiene il compressore sopra il suo pavimento continuo (38%).",
    tip: "Lascia 22.0 °C / 21.8 °C / 13.5 K come base sicura; il Modello Fisico li affinerà man mano che raccogliamo cicli più freddi."
  },
  ap_inverter_floor: {
    title: "⚙️ Floor Inverter Rilevato (%)",
    what: "Percentuale minima reale di modulazione continua osservata sul compressore Vitocal 111-S (38% su 556 campioni attivi).",
    impact: "Serve al Modello Matematico e alle diagnostiche per non chiedere mai al radiante meno calore di quanto la macchina riesca a erogare al minimo (evitando stacchi secchi per isteresi).",
    tip: "Se in giornate miti osservi la macchina modulare stabilmente più in basso, il modello aggiornerà automaticamente questo valore."
  },
  ap_adaptive_model: {
    title: "🧠 Modello Matematico Auto-Convergente",
    what: "Identifica dai log reali 4 parametri fisici dell'impianto con convergenza Bayesiana (k_rad del pavimento, floor inverter, caduta termica BPHE in defrost e dispersione UA dell'edificio) eliminando i setpoint fissi hardcoded.",
    impact: "In 'Osservazione' si ricalibra a fine ciclo e mostra la stima di target e autonomia; abilitando 'Usa Target dal Modello', guida direttamente il Target Acqua (sempre entro i limiti Min/Max scelti da te) adattandosi automaticamente all'arrivo del gelo invernale.",
    tip: "Consigliato in Osservazione sui primi 3–4 cicli per verificare la convergenza, poi attivabile in pieno controllo."
  },
  ap_max_cycle: {
    title: "⏱️ Durata Max Ciclo (min)",
    what: "Durata massima di funzionamento continuo del compressore in un singolo ciclo di riscaldamento.",
    impact: "Anche se T_max non è stata ancora raggiunta, allo scadere di questo limite la PdC si ferma e avvia lo scarico puffer, evitando funzionamenti infiniti o fuori fascia calda.",
    tip: "Con finestra 11:00–16:00, impostare 300 min (5 ore) sfrutta l'intera fascia solare diurna."
  },
  ap_drain_min: {
    title: "💧 Scarico Puffer (min)",
    what: "Minuti in cui la pompa secondaria Grundfos resta accesa da sola dopo aver spento il compressore Viessmann.",
    impact: "Recupera tutta l'energia rimasta calda nei 150 litri del puffer cedendola al pavimento radiante anziché lasciarla raffreddare inutilmente nel box (termina prima se Puffer ≤ 13.8 °C).",
    tip: "20–35 minuti bastano in genere per svuotare completamente il puffer da 150 L."
  },
  ap_cop_window: {
    title: "☀️ Finestra COP (Inizio / Fine)",
    what: "Fascia oraria diurna (ora italiana) in cui è consentito l'avvio ordinario dei cicli dell'Autopilota e della fascia hardware sulla centralina Viessmann.",
    impact: "Concentra i cicli nelle ore con aria esterna più mite e minore umidità: COP molto più alto e meno sbrinamenti (defrost) sull'evaporatore esterno.",
    tip: "11:00–16:00 centra il picco termico pomeridiano in montagna."
  },
  ap_dynamic_cron: {
    title: "⚡ Frequenza Dinamica cron-job.org (Editabile)",
    what: "Adatta automaticamente ogni quanti minuti il logger interroga PdC e BTicino tramite cron-job.org in base allo stato dell'Autopilota (IDLE, Armato, Ciclo Attivo).",
    impact: "Puoi personalizzare ogni intervallo fino a un minimo di 1 minuto. Intervalli più fitti migliorano il dettaglio dei grafici ma consumano più chiamate Viessmann (limite 1.450/24h).",
    tip: "Valori equilibrati: 15 min in IDLE (192 chiamate/24h), 5 min in Armato, 1–2 min durante i cicli attivi per catturare ogni variazione."
  },
  ap_soft_curve: {
    title: "🎛️ Self-Tuning Soft Curva (Anti-Overshoot)",
    what: "Quando abilitato, invece di lasciare che il termostato tagli di colpo la pompa Grundfos quando casa sale troppo velocemente, riduce dolcemente di −1 K il riferimento PdC (fino a max −2 K, ogni 60 min).",
    impact: "Mantiene il circolatore secondario sempre aperto e costringe l'inverter Vitocal a modulare verso il basso, allungando il ciclo ed evitando stacchi secchi sul puffer.",
    tip: "Ideale in presenza o in giornate miti quando la casa tende a scaldarsi prima della fine finestra COP."
  },
  ap_weather_planner: {
    title: "🌦️ Pianificatore Meteo & Self-Tuning OAT",
    what: "Interroga Open-Meteo (modello alpino ICON-D2 / Best Match, senza salvare coordinate nel repository) e combina Temperatura esterna prevista, Umidità Relativa (RH%), precipitazioni e soleggiamento per stimare il COP netto orario e il rischio brina.",
    impact: "Calcola la finestra migliore della giornata e proietta T_casa fino a domani con un margine di sicurezza conservativo (UA × 1.15). Si auto-calibra confrontando la OAT prevista con la sonda reale Viessmann.",
    tip: "Espandi il cassetto 'Previsioni Meteo & Ragionamento' per vedere ogni numero, ogni assunzione e perché l'Autopilota ha deciso di partire, aspettare o estendere."
  },
  ap_weather_search_band: {
    title: "🕒 Fascia Ricerca Finestra Dinamica",
    what: "Intervallo orario entro cui l'algoritmo cerca il blocco continuo migliore di N ore (es. 5h tra le 09:00 e le 18:00), spostando la finestra statica 11:00–16:00 solo se il guadagno supera la soglia di stabilità (default +0.08 COP).",
    impact: "In giornate fredde al mattino e miti nel pomeriggio può centrare ad esempio 12:00–17:00; prima di una perturbazione nevosa pomeridiana può anticipare a 09:00–14:00. La fascia hardware WO1C viene allineata in automatico.",
    tip: "Se i Secrets meteo non sono configurati o Open-Meteo è offline, torna in sicurezza alla finestra statica senza errori."
  },
  ap_anti_short_cycle: {
    title: "🛡️ Protezione Anti-Micro-Ciclo (Fine Finestra)",
    what: "Impedisce alla PdC di avviarsi quando restano meno di N minuti (default 120 min) prima della chiusura della finestra COP.",
    impact: "Simula T_casa fino alla finestra di domani: se la notte resta sicura (≥ Emergenza + Margine), rinvia evitando uno short-cycle inutile da 20 minuti; se invece la notte rischierebbe il gelo, parte subito estendendo la chiusura per garantire almeno il ciclo minimo.",
    tip: "120 minuti garantiscono sempre il superamento della rampa fredda e un accumulo reale nel massetto radiante."
  },
  ap_predictive_prearm: {
    title: "⚡ Pre-Armamento Predittivo Notturno",
    what: "Se siamo dentro la finestra calda di oggi e T_casa è ancora leggermente sopra T_min (es. 7.8 °C vs 7.5 °C), verifica se stanotte scenderebbe sotto il pavimento di sicurezza prima della finestra di domani.",
    impact: "Evita il caso limite del trigger alle 16:30 seguito da un'emergenza notturna alle 04:00 a −5 °C: anticipa la carica alle ore miti di oggi, spendendo meno elettricità.",
    tip: "Può anche anticipare quando oggi c'è sole/COP alto e domani peggiora molto, se T_casa è già vicina a T_min."
  },
  ap_weather_defer: {
    title: "🌤️ Arbitraggio Meteo (Rinvio a Domani)",
    what: "Se l'impianto è ARMED dentro una giornata molto sfavorevole da brina/gelo ma domani è previsto un netto miglioramento (ΔCOP ≥ soglia, default +0.25), valuta se rimandare il ciclo a domani.",
    impact: "Rinvia SOLO se la simulazione conservativa (UA × 1.15) garantisce che la notte resti sopra il pavimento di sicurezza e MAI per due giorni di fila (anti-starvation). La soglia Emergenza 6.8 °C resta sempre prioritaria.",
    tip: "Puoi disattivare il solo rinvio mantenendo comunque attiva la finestra dinamica e l'anti-micro-ciclo."
  },
  ap_selftuning_audit: {
    title: "📈 Registro Self-Tuning & Convergenza Bayesiana",
    what: "Mostra in totale trasparenza come il modello fisico (k_rad, floor inverter, caduta defrost, dispersione UA) e il correttore meteo (Bias OAT) si aggiornano man mano che arrivano cicli reali.",
    impact: "Ogni parametro NON oscilla sugli ultimi campioni: calcola la mediana robusta su tutto lo storico con Bayesian shrinkage w = n / (n + k). All'aumentare dei cicli osservati (n), il valore converge asintoticamente verso il comportamento reale dell'impianto.",
    tip: "La tabella Open-Meteo vs Sonda OAT ti permette di verificare ora per ora quanto 'sgarra' la previsione rispetto al sensore fisico esterno della tua Vitocal."
  },
  ap_min_end_temp: {
    title: "🌡️ T Minima Fine Ciclo (°C) — Estensione Meteo-Aware",
    what: "Temperatura minima di fine ciclo se arrivi a chiusura finestra COP o a 300 minuti partendo da freddo (es. emergenza 6.8 °C). Estende a step di +60 min (max 2 step, tetto 420 min / 18:30) e chiude appena tocchi questa soglia.",
    impact: "L'estensione è guidata dal meteo: viene concessa se fermarsi ora rischia un'emergenza notturna oppure se il COP dell'ora extra è entro 0.25 da domani; se invece la notte è sicura e domani ha COP molto migliore, il ciclo si ferma pulito senza sprecare corrente serale.",
    tip: "8.2 °C garantisce ottima isteresi e consente di tenere la LWT bassa (22.5–23.5 °C) con +7–13% di risparmio rispetto ad alzare la mandata."
  },
  ap_window_lock: {
    title: "🔒 Blocco Finestra Pre-Avvio (min)",
    what: "Impedisce alla finestra dinamica di continuare a slittare in avanti man mano che arrivano nuovi aggiornamenti meteo orari.",
    impact: "Entro N minuti prima dell'orario previsto di avvio (default 90 min), la finestra di oggi viene congelata. Inoltre, anche prima di quel limite, l'algoritmo non posticipa mai oltre il punto in cui T_casa toccherebbe l'Emergenza.",
    tip: "90 minuti è l'equilibrio ideale tra adattamento meteo mattutino e certezza dell'accensione."
  },
  cmd_profiles_smart: {
    title: "🎯 Scenari & Profili Coordinati (PdC + Consenso Pompa)",
    what: "Combina in un solo tocco i parametri Vitocal (modo, curva, temperature, fascia oraria) e il consenso relè del BTicino Smarther.",
    impact: "Poiché nel tuo impianto il BTicino funge da interruttore ON/OFF della Grundfos, coordinare entrambi evita che la PdC scaldi i soli 150L del puffer a pompa ferma.",
    tip: "Puoi usare i 4 profili pronti oppure salvare le impostazioni attuali con '➕ Salva Attuale'."
  },
  api_quota_monitor: {
    title: "📊 Monitor Quote & Token API (Letture + Scritture)",
    what: "Somma in tempo reale le letture telemetriche periodiche e le scritture di comando verso Viessmann ViCare (1.450/24h, burst 120/10m), BTicino/Netatmo (500/1h), cron-job.org e GitHub.",
    impact: "Ti permette di vedere subito quanto margine resta prima dei rate-limit, soprattutto se abbassi la frequenza di polling dinamico a 1–2 minuti.",
    tip: "In verde (<50%) sei in piena sicurezza; se superi l'80% in giallo/rosso, aumenta l'intervallo IDLE."
  },
  cmd_sync_pulse: {
    title: "⚡ Ciclo Sincronizzato (PdC + Grundfos)",
    what: "Accende contemporaneamente la Vitocal (Riscaldamento + ACS) e forza la pompa secondaria Grundfos impostando il BTicino in manuale a tempo.",
    impact: "Evita che la Vitocal scaldi i soli 150 litri del puffer a circolatore spento, prevenendo accensioni e spegnimenti ravvicinati (ON/OFF).",
    tip: "Usa questa funzione per fare un test rapido o dare una spinta controllata a scadenza automatica."
  },
  cmd_pdc_mode: {
    title: "🔥 Modalità Operativa Vitocal",
    what: "Imposta lo stato principale della centralina Viessmann WO1C: Standby (solo antigelo hardware), Solo ACS (solo acqua calda sanitaria), Riscaldamento + ACS.",
    impact: "In Standby la pompa di calore non riscalda il puffer salvo protezione gelo automatica della macchina; in Riscaldamento + ACS segue la fascia oraria e la curva climatica.",
    tip: "A casa vuota fuori dall'Autopilota, lascia Standby per azzerare gli ON/OFF accidentali."
  },
  cmd_slope: {
    title: "📈 Inclinazione Curva (Slope)",
    what: "Determina di quanto sale la temperatura di mandata dell'acqua (LWT) ogni grado in meno di aria esterna.",
    impact: "Con radiante a pavimento in genere 0.4–0.7 è ideale. Una Slope troppo alta manda acqua troppo calda presto, causando stacchi anticipati per raggiungimento setpoint (ON/OFF).",
    tip: "La preview viola sotto ti mostra subito la LWT target alla temperatura esterna attuale."
  },
  cmd_shift: {
    title: "↕️ Livello Curva (Shift K)",
    what: "Alza o abbassa in parallelo tutta la retta della curva climatica di N gradi Kelvin rispetto al riferimento standard.",
    impact: "Ogni +1 K di Shift sposta l'intera mandata target su di +1 °C a qualsiasi temperatura esterna.",
    tip: "Usalo per piccoli aggiustamenti stagionali senza cambiare la pendenza (Slope)."
  },
  cmd_pdc_temps: {
    title: "🌡️ Setpoint PdC & Bollitore ACS",
    what: "T Normale e T Ridotta sono i riferimenti ambientali interni su cui la WO1C ancora la curva climatica (LWT); T ACS è il target del bollitore sanitario.",
    impact: "Nel programma attivo (Ridotta/Normale), alzare questo numero sposta verso l'alto la mandata obiettivo calcolata dalla macchina (e viceversa). T ACS = 10 °C tiene spento il bollitore a casa vuota.",
    tip: "L'Autopilota calcola automaticamente il setpoint intero migliore per centrare la Target LWT desiderata."
  },
  cmd_pdc_schedule: {
    title: "🗓️ Fascia Oraria Hardware PdC",
    what: "Scrive direttamente nella centralina Viessmann la fascia oraria di funzionamento in modalità Ridotta o Normale (fuori fascia resta Standby).",
    impact: "Funge da fail-safe hardware autonomo: anche senza connessione internet, la PdC non si accende fuori dalla finestra impostata (es. 11:00–16:00).",
    tip: "'Svuota (Standby)' cancella gli slot del gruppo giorni selezionato lasciando tutto fermo."
  },
  cmd_bticino_manual: {
    title: "🏠 Setpoint Manuale BTicino (Grundfos)",
    what: "Imposta una temperatura manuale temporanea sul BTicino Smarther in Corridoio. Quando il setpoint supera la T casa, il relè chiude il contatto e avvia il circolatore Grundfos.",
    impact: "Ha sempre una durata massima a scadenza automatica (1–12 ore) come sicurezza: allo scadere torna al programma o antigelo evitando pompe dimenticate accese.",
    tip: "Per forzare sicuramente la Grundfos accesa anche a casa fredda/tiepida, usa almeno T casa + 2 °C (es. 15–18 °C)."
  },
  cmd_bticino_modes: {
    title: "🎛️ Modalità Rapide BTicino",
    what: "Programma segue gli orari settimanali Smarther; Antigelo (HG) fissa il termostato a 7.0 °C spegnendo la Grundfos finché casa è sopra 7 °C; Assente usa la modalità Away Netatmo.",
    impact: "Impostare Antigelo (HG) garantisce che la pompa di rilancio non parta mai fuori controllo quando la casa è chiusa.",
    tip: "Premi Antigelo per forzare la chiusura sicura del circolatore secondario."
  },
  cmd_bticino_schedule: {
    title: "📋 Cambio Programmazione Oraria BTicino",
    what: "Cambia la programmazione settimanale attiva salvata nel tuo account Legrand Home + Control / BTicino Smarther.",
    impact: "Passa istantaneamente tra i profili orari preconfigurati (es. Antigelo prolungato, Riscaldamento attivo, ECO).",
    tip: "Usa 🔄 Rileggi (in Wi-Fi locale) se hai creato nuove programmazioni dall'app ufficiale Home + Control."
  },
  chart_bands: {
    title: "🎨 Bande Verticali, Durate ON & Resa Termica",
    what: "Le fasce colorate sullo sfondo evidenziano quando sta lavorando la sola PdC (Ambra), la sola Grundfos (Ciano) o entrambe insieme in sincronia (Verde).",
    impact: "Espandendo o zoomando il grafico, la pillola mostra la durata e la resa termica stimata (kWhₜ e kWₜ medi, calcolati da modulazione e COP). Tocca le pillole in alto per filtrare i colori.",
    tip: "L'obiettivo di efficienza è avere bande Verdi lunghe e continue, riducendo al minimo le bande Ambra isolate."
  },
  chart_setpoint_stop: {
    title: "🎯 Marker Stop Setpoint (Mancata Modulazione)",
    what: "Evidenzia con un indicatore rosso/ambra (▼ e linea tratteggiata) il punto in cui il compressore si è spento subito dopo che la Mandata PdC (o Puffer) ha raggiunto/superato la Target LWT calcolata dalla curva.",
    impact: "Indica un probabile stacco per saturazione termica/mancata modulazione minima (ciclo ON/OFF breve), distinto invece da uno spegnimento voluto per cambio programma o defrost.",
    tip: "Confronta il punto con la modulazione % e con la Grundfos: se stacca mentre la Grundfos è OFF, il puffer si è saturato subito."
  },
  chart_axes_zoom: {
    title: "🔍 Gesti Touch Smart (Stile App Finanza)",
    what: "Su smartphone: trascina con 1 dito per scorrere nel tempo, tocca un punto (o tieni premuto 180 ms e scorri) per leggere i valori esatti col mirino nella barra superiore, fai doppio-tap per Zoom 2× / Reset e usa 2 dita per allargare/stringere l'asse X.",
    impact: "Gli assi Y restano fermi durante zoom e scorrimento. Tocca direttamente i numeri sugli assi o apri ⚙️ Opzioni in alto per cambiare preset, canali, bande o scala Y.",
    tip: "Usa ◀ Ciclo ▶ in alto per saltare rapidamente tra un ciclo e l'altro del compressore!"
  },
  analytics_score: {
    title: "🎯 Qualità Modulazione & Sicurezza Gelo",
    what: "Analizza sulla finestra temporale selezionata il numero di avviamenti, la durata media dei cicli, il carico % dell'inverter e il margine sopra i 5.0 °C.",
    impact: "Punteggi alti indicano cicli lunghi con compressore al 20–50% di modulazione; punteggi bassi segnalano troppi cicli brevi ON/OFF (< 30 min).",
    tip: "Controlla i consumi elettrici stimati e lo storico reale dopo aver attivato l'Autopilota per verificare il risparmio."
  },
  sonde_rod: {
    title: "🔧 Diagnostica Defrost, Antigelo, Ventola ODU & Resistenza",
    what: "Mostra le sonde frigorifere Viessmann (gas caldo, liquido, aspirazione), la fase compressore (incluso sbrinamento 'defrost'), la Ventola ODU (in terminologia ufficiale Viessmann WO1C 'Primary Circuit' = circuito aria esterna evaporatore, mentre 'Secondary Circuit' = acqua IDU↔Puffer con circolatore interno SEK_PUMPE1), lo stato antigelo WO1C (attivo con OAT ≤ 1 °C o mandata < 5 °C, stop > 15 °C) e le ore cumulative S1/S2.",
    impact: "Un incremento dei secondi S1/S2 indica la chiamata software della resistenza WO1C (richiede insieme 7900=1/3, 7902=1, fascia oraria attiva, OAT < 790B, LWT < Target−2K, integrale > 7312 e ritardo 7905 scaduto). Se i secondi salgono ma ΔT acqua e crollo defrost restano invariati, il magnetotermico in box è spento o limitato (7907). Per sicurezza condensatore, il blocco hardware 'AA Cancel defrost' scatta solo se il flusso scende sotto soglia antigelo (riavvio a mandata ≥ 15 °C).",
    tip: "Venerdì in box verifica su menu servizio WO1C (OK + ≡ per 4 s) i parametri 7900/7902/7907/790B/7312 e se i magnetotermici S1/S2 nel quadro sono armati."
  },
  wo1c_cutoff_margin: {
    title: "🛡️ Indicatore Live Anti-Stacco WO1C (7209 / 7204)",
    what: "Misura in tempo reale la distanza esatta dallo spegnimento automatico del compressore secondo la logica ufficiale del manuale WO1C (pag. 51 / 247–248), usando una media rapida (ultimi 3 campioni) per il target e prendendo il minimo tra: A) isteresi ritorno 7209 (BUF > Target E EWT > Target + 7209 = +2.0 K) e B) tetto massimo serbatoio 7204 (BUF ≥ 43.0 °C).",
    impact: "Quando il Target è basso comanda la soglia sul ritorno EWT (con i minuti residui stimati in base alla velocità di salita di EWT); quando il Target sale verso 39–40 °C può intervenire per primo il limite rigido 7204 (43.0 °C). In pausa mostra il conto alla rovescia verso il riavvio 7203 (BUF ≤ Target − 5.0 K).",
    tip: "Con 7209 = 20 (+2.0 K) l'inverter ha il margine necessario per frenare dolcemente verso il minimo (30%) dopo recupero olio o defrost senza tagli prematuri in OFF."
  },
  ap_comfort_strategy: {
    title: "🔥 Strategia Automatica Riscaldamento Casa H24 (v55)",
    what: "Regola automaticamente la curva climatica (Inclinazione 0.6) con legge fisica continua calibrata senza vicini sotto (LWT_eq = T_tgt + 0.76·(T_tgt − OAT) − 0.45 + trim_k, pavimento rigido ≥ 24.8 °C). In rampa usa «Ottimizzato» (tetto ~36–37 °C in zona brina) oppure «Rapido» fino a 39.5 °C; Eco Notte si sospende durante la risalita.",
    impact: "Con target 10.0–15.5 °C e OAT > +0.5 °C, attiva una pausa notturna programmata 01:30–10:00 per evitare marcia al minimo e ripartenze fredde mattutine. Con «Scegli arrivo» avvia la rampa solo al momento ottimale stimato con il meteo.",
    tip: "Il BTicino viene tenuto aperto a 26 °C (rinnovo ogni 12h) così la Grundfos gira continua finché non è attiva una pausa automatica."
  },
  sync_pat: {
    title: "🔑 GitHub Personal Access Token (PAT)",
    what: "Token personale memorizzato solo nel browser/telefono (mai nel codice pubblico) che autorizza la PWA a lanciare i workflow GitHub Actions via 4G/5G.",
    impact: "Permette di inviare comandi a PdC, BTicino e Autopilota ovunque nel mondo senza esporre mai le password Viessmann o Netatmo sullo smartphone.",
    tip: "In sola lettura (grafici e sinottico su repo pubblico) l'app funziona anche senza PAT."
  },
  invite_family: {
    title: "👨‍👩‍👧 Invita Familiare (iPhone & Android)",
    what: "Crea un link protetto con cifratura locale AES-256 usando un PIN di 4 cifre scelto da te, partendo dal PAT già salvato su questa app.",
    impact: "Zero server intermedi e zero token in chiaro su WhatsApp: chi riceve il link inserisce solo le 4 cifre per sbloccare l'app e riceve la guida automatica di installazione (su Android 1 tocco, su iPhone 2 tocchi).",
    tip: "Comunica il PIN di 4 cifre a voce o in un messaggio separato dal link WhatsApp."
  }
};

function showCustomHelpModal(entry) {
  const modal = document.getElementById("helpInfoModal");
  if (!entry || !modal) return;
  const titleEl = document.getElementById("helpModalTitle");
  const liveStripEl = document.getElementById("helpModalLiveStrip");
  const whatEl = document.getElementById("helpModalWhat");
  const impactEl = document.getElementById("helpModalImpact");
  const tipEl = document.getElementById("helpModalTip");
  const dynEl = document.getElementById("helpModalDynamicBox");
  if (titleEl) titleEl.textContent = entry.title || "ℹ️ Stato Impianto";
  if (liveStripEl) {
    if (Array.isArray(entry.liveStats) && entry.liveStats.length > 0) {
      liveStripEl.innerHTML = entry.liveStats.map(st => `
        <div class="help-live-stat-card is-${st.tone || "muted"}">
          <span class="help-live-stat-lbl">${st.icon || ""} ${st.label || ""}</span>
          <strong class="help-live-stat-val">${st.value || "--"}</strong>
        </div>
      `).join("");
      liveStripEl.style.display = "grid";
    } else {
      liveStripEl.style.display = "none";
      liveStripEl.innerHTML = "";
    }
  }
  if (whatEl) whatEl.textContent = entry.what || "";
  if (impactEl) impactEl.textContent = entry.impact || "";
  if (tipEl) tipEl.textContent = entry.tip || "";
  if (dynEl) {
    if (entry.detailHtml) {
      dynEl.innerHTML = String(entry.detailHtml);
      dynEl.style.display = "block";
    } else {
      dynEl.style.display = "none";
      dynEl.innerHTML = "";
    }
  }
  const sb = document.getElementById("helpModalScrollBody");
  if (sb) sb.scrollTop = 0;
  modal.classList.add("open");
  modal.setAttribute("aria-hidden", "false");
  document.body.classList.add("modal-open");
}

function openHelpModal(helpKey) {
  const entry = HELP_CATALOG[helpKey];
  const modal = document.getElementById("helpInfoModal");
  if (!entry || !modal) return;

  const titleEl = document.getElementById("helpModalTitle");
  const liveStripEl = document.getElementById("helpModalLiveStrip");
  const whatEl = document.getElementById("helpModalWhat");
  const impactEl = document.getElementById("helpModalImpact");
  const tipEl = document.getElementById("helpModalTip");
  const dynEl = document.getElementById("helpModalDynamicBox");

  if (titleEl) titleEl.textContent = entry.title;
  if (liveStripEl) {
    liveStripEl.style.display = "none";
    liveStripEl.innerHTML = "";
  }
  if (whatEl) whatEl.textContent = entry.what;
  if (impactEl) impactEl.textContent = entry.impact;
  if (tipEl) tipEl.textContent = entry.tip;
  if (dynEl) {
    if (helpKey === "home_mode_comfort" && typeof window.renderHomeWarmupIntoHelp === "function") {
      window.renderHomeWarmupIntoHelp(dynEl);
    } else {
      dynEl.style.display = "none";
      dynEl.innerHTML = "";
    }
  }

  const sb = document.getElementById("helpModalScrollBody");
  if (sb) sb.scrollTop = 0;
  modal.classList.add("open");
  modal.setAttribute("aria-hidden", "false");
  document.body.classList.add("modal-open");
}

function closeHelpModal() {
  const modal = document.getElementById("helpInfoModal");
  if (!modal) return;
  modal.classList.remove("open");
  modal.setAttribute("aria-hidden", "true");
  if (!document.querySelector(".modal-overlay.open")) {
    document.body.classList.remove("modal-open");
  }
}

function initHelpSystem() {
  const modal = document.getElementById("helpInfoModal");
  if (modal && modal.dataset.bound !== "1") {
    modal.dataset.bound = "1";
    const closeBtn = document.getElementById("btnCloseHelpModal");
    const okBtn = document.getElementById("btnOkHelpModal");
    if (closeBtn) closeBtn.addEventListener("click", closeHelpModal);
    if (okBtn) okBtn.addEventListener("click", closeHelpModal);
    modal.addEventListener("click", (e) => {
      if (e.target === modal) closeHelpModal();
    });
  }

  if (document.body && document.body.dataset.helpBound !== "1") {
    document.body.dataset.helpBound = "1";
    document.addEventListener("click", (e) => {
      const btn = e.target && e.target.closest ? e.target.closest("[data-help-key]") : null;
      if (!btn) return;
      e.preventDefault();
      e.stopPropagation();
      const key = btn.getAttribute("data-help-key");
      if (key) openHelpModal(key);
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") closeHelpModal();
    });
  }
}

window.HELP_CATALOG = HELP_CATALOG;
window.openHelpModal = openHelpModal;
window.showCustomHelpModal = showCustomHelpModal;
window.closeHelpModal = closeHelpModal;
window.initHelpSystem = initHelpSystem;
