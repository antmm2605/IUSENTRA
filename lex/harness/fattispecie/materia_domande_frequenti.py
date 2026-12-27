"""Domande generali che un avvocato fa a voce, senza un caso in mano: termini e regole di base (prove del 26/12/2026).

«Quanto tempo ho per fare appello?», «in quanto tempo si prescrive un credito di lavoro?», «posso licenziare un
dipendente in malattia?»: Lex chiedeva di scegliere fra strumenti o proponeva una guida estranea. Un collega risponde
subito con la regola e poi chiede i dati del caso.

Base normativa (testo vigente): artt. 325, 326, 327, 479, 617 c.p.c.; artt. 544, 585 c.p.p.; artt. 29, 30, 92 c.p.a.; art. 51
d.lgs. 546/1992; artt. 490, 752, 754, 2110, 2118, 2119, 2935, 2946, 2948 c.c.; art. 6 l. 604/1966; art. 28 d.lgs. 81/2015;
artt. 203, 204-bis cod. strada; artt. 7, 10 d.lgs. 150/2011; artt. 49, 201, 208 CCII.
Sentenze lette negli archivi dello studio: Cass. S.U. 36197/2023 (che riporta Cass. 26246/2022); Cass. 17283/2026 (che
riporta Cass. S.U. 12568/2018).
"""
from __future__ import annotations

from .materia_domande_comuni import SCHEDE as COMUNI
from .materia_domande_di_base import SCHEDE as DI_BASE
from .materia_domande_pratiche import SCHEDE as PRATICHE
from .schede import R, Scadenza, Scheda, p, segnali_del_testo

_CHIEDE_TERMINE = (r"entro quan|quanto tempo|quanti giorni|(?:che|quale|quali) termin|qual e il termine|quali sono i termini|"
                   r"quando si prescriv|quando scad\w* (?:il termine|i termini)")
_RITO_INDICATO = (r"\bcivil|\bpenal|\blavor|licenzi|tribut|fiscal|cartell|\btar\b|consiglio di stato|amministrativ|imputat|"
                  r"condannat|\breat|decreto ingiuntivo|\bdi\b [^.]{0,4}\bd\.i\.|separazion|divorzi|minor|\bordinanza\b|"
                  r"\d{1,2}/\d{1,2}/\d{4}|notificat")
_CASSAZIONE = r"cassazion"

APPELLO_TERMINI = Scheda(
    regola="imp_appello_termini", materia="impugnazioni", nome="termini per l'appello nei diversi processi",
    segnali=(_CHIEDE_TERMINE, r"\bappell"),
    esclusi=(_RITO_INDICATO, _CASSAZIONE, r"prepar|redig|scriv|motiv|incidental"),
    punteggio=9,
    capito="Termini per proporre appello, chiesti in generale: cambiano secondo il processo.",
    rimedio="appello, nei termini del processo in cui è stata pronunciata la sentenza",
    conclusione=[
        p("Nel processo civile l'appello si propone entro trenta giorni dalla notificazione della sentenza; se la sentenza non è "
          "stata notificata, entro sei mesi dalla pubblicazione.",
          R("cpc:325", "Il termine per proporre l'appello"), R("cpc:325", "e' di trenta giorni"),
          R("cpc:326", "sono perentori e decorrono dalla notificazione della sentenza"),
          R("cpc:327", "decorsi sei mesi")),
        p("Nel processo penale i giorni sono quindici, trenta o quarantacinque, secondo il tempo preso dal giudice per la "
          "motivazione.",
          R("cpp:585", "di quindici giorni, per i provvedimenti emessi in seguito a procedimento in camera di consiglio"),
          R("cpp:585", "di trenta giorni, nel caso previsto dall'articolo 544 comma 2"),
          R("cpp:585", "di quarantacinque giorni, nel caso previsto dall'articolo 544 comma 3")),
    ],
    termini=[
        p("In sede penale: quindici giorni se la motivazione è contestuale al dispositivo, trenta se è depositata entro il "
          "quindicesimo giorno, quarantacinque se il giudice si è preso un termine più lungo; il difensore dell'imputato giudicato "
          "in assenza ha quindici giorni in più.",
          R("cpp:544", "non oltre il quindicesimo giorno da quello della pronuncia"),
          R("cpp:585", "sono aumentati di quindici giorni per l'impugnazione del difensore dell'imputato giudicato in assenza")),
        p("Nel processo tributario il termine è di sessanta giorni dalla notificazione della sentenza.",
          R("dlgs546:51", "e' di sessanta giorni, decorrente dalla sua notificazione ad istanza di parte")),
        p("Nel processo amministrativo l'appello si notifica entro sessanta giorni dalla notificazione della sentenza.",
          R("cpa:92", "entro il termine perentorio di sessanta giorni decorrenti dalla notificazione della sentenza")),
    ],
    dati=["processo in cui è stata pronunciata la sentenza", "data di pubblicazione o di lettura", "data della notificazione, "
          "se c'è stata"],
    sinonimi=("termini per l'appello", "quanto tempo per appellare", "giorni per l'appello"),
    situazioni=("voglio sapere quanti giorni ci sono per fare appello", "entro quando si può appellare una sentenza", "ho perso la causa in primo grado: quanti giorni ho"),
)

CASSAZIONE_TERMINI = Scheda(
    regola="imp_cassazione_termini", materia="impugnazioni", nome="termini per il ricorso in cassazione, civile e penale",
    segnali=(_CHIEDE_TERMINE, _CASSAZIONE),
    esclusi=(_RITO_INDICATO, r"prepar|redig|scriv|motiv|incidental|controricors|cosa dice|orientament|\bnotific|\bdeposit"),
    punteggio=9,
    capito="Termini per il ricorso in cassazione, chiesti in generale: cambiano fra processo civile e penale.",
    rimedio="ricorso per cassazione, nei termini del processo in cui è stata pronunciata la sentenza",
    conclusione=[
        p("Nel processo civile il ricorso per cassazione si propone entro sessanta giorni dalla notificazione della sentenza; "
          "senza notificazione, entro sei mesi dalla pubblicazione.",
          R("cpc:325", "Il termine per proporre il ricorso per cassazione e' di giorni sessanta"),
          R("cpc:326", "sono perentori e decorrono dalla notificazione della sentenza"),
          R("cpc:327", "decorsi sei mesi")),
        p("Nel processo penale i giorni sono quindici, trenta o quarantacinque, secondo il tempo preso dal giudice per la "
          "motivazione.",
          R("cpp:585", "di quindici giorni, per i provvedimenti emessi in seguito a procedimento in camera di consiglio"),
          R("cpp:585", "di trenta giorni, nel caso previsto dall'articolo 544 comma 2"),
          R("cpp:585", "di quarantacinque giorni, nel caso previsto dall'articolo 544 comma 3")),
    ],
    termini=[
        p("In sede penale il difensore dell'imputato giudicato in assenza ha quindici giorni in più.",
          R("cpp:585", "sono aumentati di quindici giorni per l'impugnazione del difensore dell'imputato giudicato in assenza")),
    ],
    dati=["processo in cui è stata pronunciata la sentenza", "data di pubblicazione o di lettura", "data della notificazione, "
          "se c'è stata"],
    sinonimi=("termini per la cassazione", "giorni per il ricorso in cassazione"),
    situazioni=("voglio sapere quanti giorni ci sono per andare in cassazione", "entro quando si ricorre in cassazione", "ho perso in appello: quanto tempo ho per la cassazione"),
)

PRESCRIZIONE_CREDITI_LAVORO = Scheda(
    regola="lav_prescrizione_crediti", materia="lavoro", nome="prescrizione dei crediti di lavoro",
    segnali=(r"prescri", r"credit\w* (?:di|da|del) lavor|retribuzion|stipendi|\bpaga\b|buste paga|straordinar|differenze retributive|"
                         r"mensilita|ferie non godute|crediti (?:del|dei) (?:lavorator|dipendent)"),
    esclusi=(r"\breat|contribut\w* (?:inps|previdenzial)|infortun|disciplinar|\btfr\b|trattamento di fine rapporto",),
    punteggio=9,
    capito="Prescrizione dei crediti di lavoro: durata e giorno da cui si conta.",
    rimedio="verifica della prescrizione e, se serve, interruzione con un atto scritto di messa in mora",
    conclusione=[
        p("Le retribuzioni si prescrivono in cinque anni, e in cinque anni anche il TFR e le altre indennità dovute alla fine del "
          "rapporto.",
          R("cc:2948", "tutto cio' che deve pagarsi periodicamente ad anno o in termini piu' brevi"),
          R("cc:2948", "le indennita' spettanti per la cessazione del rapporto di lavoro")),
        p("Nel lavoro privato i cinque anni si contano dalla fine del rapporto, non durante; nel pubblico impiego si contano "
          "invece da quando ogni credito matura.",
          R("cc:2948", "consentono che la prescrizione del diritto alla retribuzione decorra durante il rapporto"),
          R("cc:2935", "dal giorno in cui il diritto puo' essere fatto valere")),
    ],
    termini=[p("I crediti che non si pagano a periodi, come il risarcimento del danno contrattuale, seguono la prescrizione "
               "ordinaria di dieci anni.", R("cc:2946", "si estinguono per prescrizione con il decorso di dieci anni"))],
    dati=["datore di lavoro privato o pubblico", "data di fine del rapporto", "periodi e voci non pagate", "lettere di messa in "
          "mora già inviate"],
    avvertenze=["Giurisprudenza letta — Cass. S.U. n. 36197/2023 (dep. 28/12/2023): nel pubblico impiego la prescrizione matura in "
                "costanza di rapporto; per il lavoro privato riporta Cass. n. 26246/2022: per i diritti non prescritti all'entrata "
                "in vigore della l. 92/2012 decorre dalla cessazione del rapporto."],
    sinonimi=("prescrizione stipendi", "quanto tempo per chiedere gli arretrati", "crediti di lavoro prescritti"),
    situazioni=("il lavoratore chiede stipendi di anni fa", "voglio sapere se gli arretrati sono prescritti", "mi devono buste paga di sei anni fa"),
)

LICENZIAMENTO_MALATTIA = Scheda(
    regola="lav_licenziamento_malattia", materia="lavoro", nome="licenziamento del dipendente in malattia (comporto)",
    segnali=(r"licenzi", r"malatti|\bmalat[oaie]\b|comporto|infortun"),
    esclusi=(r"mi hanno licenziat|sono stat[oa] licenziat|e stat[oa] licenziat|ho ricevuto|ricevuto (?:il|un) licenzi|impugn|"
             r"prepar|redig|scriv|malattia professional",),
    punteggio=9,
    capito="Se e quando si può licenziare un dipendente assente per malattia.",
    rimedio="recesso con preavviso solo dopo il periodo di conservazione del posto (comporto), salva la giusta causa",
    conclusione=[
        p("Non per il solo fatto che è in malattia: il datore può recedere, con il preavviso, solo quando è finito il periodo di "
          "conservazione del posto, il comporto, stabilito dalla legge, dal contratto collettivo, dagli usi o secondo equità.",
          R("cc:2110", "l'imprenditore ha diritto di recedere dal contratto a norma dell'art. 2118, decorso il periodo stabilito "
                       "dalla legge, dalle norme corporative, dagli usi o secondo equita'"),
          R("cc:2118", "dando il preavviso")),
        p("Resta possibile il licenziamento per giusta causa, cioè per un fatto che non consente di proseguire il rapporto nemmeno "
          "provvisoriamente.",
          R("cc:2119", "una causa che non consenta la prosecuzione, anche provvisoria, del rapporto")),
    ],
    termini=[p("Il lavoratore impugna il licenziamento per iscritto entro sessanta giorni da quando lo riceve.",
               R("l604:6", "a pena di decadenza entro sessanta giorni dalla ricezione della sua comunicazione in forma scritta"))],
    dati=["contratto collettivo applicato e durata del comporto", "giorni di assenza e certificati", "anzianità di servizio",
          "motivo del recesso"],
    avvertenze=["Giurisprudenza letta — Cass. n. 17283/2026 (dep. 01/06/2026), che riporta Cass. S.U. n. 12568/2018: il licenziamento "
                "intimato prima che il comporto sia superato è nullo per violazione dell'art. 2110, secondo comma, c.c."],
    sinonimi=("licenziare un dipendente malato", "periodo di comporto", "superamento del comporto"),
    situazioni=("il mio dipendente è in malattia da mesi", "il dipendente malato può essere licenziato", "un operaio è sempre in malattia e voglio mandarlo via"),
)

CONTRATTO_A_TERMINE = Scheda(
    regola="lav_impugnazione_contratto_termine", materia="lavoro", nome="impugnazione del contratto a tempo determinato",
    segnali=(r"contratt\w* a (?:termine|tempo determinato)|contratt\w* a scadenza|assunt\w* a (?:termine|tempo determinato)",
             r"impugn|entro quan|quanto tempo|quanti giorni|decaden|contestar"),
    esclusi=(r"scuola|docent|supplen|\bata\b|pubblic\w* (?:impiego|amministrazion)|ministero|reiterazion|abuso",),
    punteggio=9,
    capito="Lavoratore che vuole contestare il termine apposto al contratto di lavoro.",
    rimedio="impugnazione scritta del contratto a termine e poi ricorso al tribunale in funzione di giudice del lavoro",
    conclusione=[
        p("Il contratto a tempo determinato si impugna per iscritto entro centottanta giorni dalla sua cessazione.",
          R("dlgs81:28", "entro centottanta giorni dalla cessazione del singolo contratto")),
        p("Entro i centottanta giorni successivi va depositato il ricorso in tribunale, o comunicata alla controparte la richiesta "
          "di conciliazione o arbitrato; altrimenti l'impugnazione perde effetto.",
          R("dlgs81:28", "Trova altresi' applicazione il secondo comma del suddetto articolo 6"),
          R("l604:6", "L'impugnazione e' inefficace se non e' seguita, entro il successivo termine di centottanta giorni")),
    ],
    scadenze=[Scadenza("impugnazione scritta del contratto a termine entro", 180, "giorni",
                       r"scadut\w*|cessat\w*|cessazion\w*|terminat\w*|finit\w*|scadenza",
                       (R("dlgs81:28", "entro centottanta giorni dalla cessazione del singolo contratto"),),
                       sospensione_feriale=False, sostanziale=True)],
    termini=[p("Se il termine è illegittimo, il giudice trasforma il contratto a tempo indeterminato e riconosce un'indennità fra 2,5 e "
               "12 mensilità, anche superiore se il lavoratore prova un danno maggiore.",
               R("dlgs81:28", "compresa tra un minimo di 2,5 e un massimo di 12 mensilita'"),
               R("dlgs81:28", "stabilire l'indennita' in misura superiore se il lavoratore dimostra di aver subito un maggior danno"))],
    dati=["contratti, proroghe e rinnovi con le date", "causale indicata", "data di cessazione", "buste paga"],
    lato="attivo",
    sinonimi=("impugnare il contratto a termine", "conversione a tempo indeterminato"),
    situazioni=("il mio contratto a termine è scaduto e non me lo rinnovano", "voglio contestare il contratto a tempo determinato", "mi hanno fatto lavorare anni con contratti a scadenza"),
)

AMMISSIONE_AL_PASSIVO = Scheda(
    regola="crisi_ammissione_passivo", materia="crisi d'impresa", nome="domanda di ammissione al passivo",
    segnali=(r"ammission\w* al passivo|insinuazion\w*|insinuar\w*|stato passivo|domand\w* tardiv\w*|"
             r"liquidazione giudiziale[^.]{0,120}credit|credit[^.]{0,120}liquidazione giudiziale",),
    alcuni=(r"entro quan|quanto tempo|quanti giorni|termin|quando|come (?:si )?(?:propon|present|deposit|fa)|tardiv|domanda|insinua",),
    esclusi=(r"opposizione allo stato passivo|opporsi allo stato passivo|reclamo|prepar|redig|scriv|chiedere la liquidazione|"
             r"apertura della liquidazione giudiziale (?:del|della|contro|nei confronti)|sovraindebit|controllata",),
    punteggio=9,
    capito="Creditore che vuole partecipare alla liquidazione giudiziale del debitore.",
    rimedio="domanda di ammissione al passivo (insinuazione) trasmessa via PEC al curatore",
    conclusione=[
        p("La domanda si trasmette alla PEC del curatore almeno trenta giorni prima dell'udienza per l'esame dello stato passivo.",
          R("ccii:201", "almeno trenta giorni prima dell'udienza fissata per l'esame dello stato passivo"),
          R("ccii:201", "e' trasmesso all'indirizzo di posta elettronica certificata del curatore")),
        p("La data di quell'udienza è nella sentenza di apertura: non oltre centoventi giorni dal deposito, centocinquanta se la "
          "procedura è particolarmente complessa.",
          R("ccii:49", "entro il termine perentorio di non oltre centoventi giorni dal deposito della sentenza, ovvero "
                       "centocinquanta giorni in caso di particolare complessita' della procedura")),
    ],
    termini=[
        p("Dopo quel termine la domanda è tardiva, ma si può ancora presentare entro sei mesi dal deposito del decreto che rende "
          "esecutivo lo stato passivo; il tribunale può portarli a dodici.",
          R("ccii:208", "non oltre quello di sei mesi dal deposito del decreto di esecutivita' dello stato passivo sono considerate "
                        "tardive"),
          R("ccii:208", "puo' prorogare quest'ultimo termine fino a dodici mesi")),
        p("Più tardi ancora è ammessa solo se il ritardo non dipende dal creditore.",
          R("ccii:208", "il ritardo e' dipeso da causa a lui non imputabile")),
    ],
    cosa_fare=["Leggere nella sentenza di apertura la data dell'udienza di esame dello stato passivo e contare trenta giorni indietro.",
               "Prendere la PEC del curatore dall'avviso ai creditori.",
               "Allegare i documenti che provano il credito e l'eventuale privilegio."],
    dati=["data dell'udienza di esame dello stato passivo", "PEC del curatore", "importo e titolo del credito", "eventuale causa di "
          "prelazione"],
    lato="attivo",
    sinonimi=("insinuazione al passivo", "insinuarsi nel fallimento", "domanda tardiva"),
    situazioni=("la ditta che mi deve i soldi è fallita", "il debitore è in liquidazione giudiziale", "il curatore mi ha scritto di presentare la domanda"),
)

MULTA_TERMINI = Scheda(
    regola="cds_termini_multa", materia="codice della strada", nome="termini per contestare una multa stradale",
    segnali=(_CHIEDE_TERMINE, r"\bmult[ae]\b|verbal\w*[^.]{0,30}(?:strada|velocita|autovelox|polizia|vigil)|contravvenzion"),
    esclusi=(r"\bprefett|giudice di pace|cartell|prescri|\btasse\b|agenzia delle entrate|\d{1,2}/\d{1,2}/\d{4}",
             r"\bpunti\b|cassazion|\bappell"),
    punteggio=9,
    capito="Termini per contestare un verbale del codice della strada.",
    rimedio="opposizione al giudice di pace oppure, in alternativa, ricorso al prefetto",
    conclusione=[
        p("Trenta giorni davanti al giudice di pace, oppure sessanta giorni con il ricorso al prefetto; si contano dalla "
          "contestazione o dalla notificazione del verbale.",
          R("dlgs150:7", "entro trenta giorni dalla data di contestazione della violazione o di notificazione del verbale di "
                         "accertamento"),
          R("dlgs285:203", "nel termine di giorni sessanta dalla contestazione o dalla notificazione")),
        p("Le due strade sono alternative, e nessuna delle due è aperta se la multa è già stata pagata in misura ridotta.",
          R("dlgs285:204bis", "Alternativamente alla proposizione del ricorso di cui all'articolo 203"),
          R("dlgs285:204bis", "qualora non sia stato effettuato il pagamento in misura ridotta")),
    ],
    termini=[p("Chi risiede all'estero ha sessanta giorni anche davanti al giudice di pace.",
               R("dlgs150:7", "entro sessanta giorni se il ricorrente risiede all'estero"))],
    dati=["data della contestazione o della notificazione", "verbale", "se la multa è già stata pagata"],
    sinonimi=("contestare una multa", "ricorso contro la multa"),
    situazioni=("ho preso una multa e voglio sapere entro quando fare ricorso", "quanti giorni ho per contestare il verbale", "mi è arrivato un verbale dell'autovelox"),
)

DEBITI_EREDITARI = Scheda(
    regola="suc_debiti_ereditari", materia="successioni", nome="responsabilità dell'erede per i debiti del defunto",
    segnali=(r"\bered[ei]\b|eredit", r"\bdebit"),
    alcuni=(r"rispond|pagar|paga\b|tenut|oltre il valore|di tasca|responsabil|quanto|che (?:debiti|fine)",),
    esclusi=(r"rinunc|tutel|evitar|non vogli|come (?:si )?(?:accett|fa)|inventario[^.]{0,40}(?:come|entro|quando|procedura)|prepar|redig|scriv|"
             r"credit\w* (?:dell|del) (?:erede|defunto)|decreto ingiuntivo|pignor|legittim",),
    punteggio=9,
    capito="Quanto risponde l'erede dei debiti lasciati dal defunto.",
    rimedio="accettazione con beneficio d'inventario se si vuole limitare la responsabilità; rinuncia se non si vuole ereditare",
    conclusione=[
        p("Chi accetta l'eredità senza beneficio d'inventario risponde dei debiti anche con i propri beni e oltre il valore di "
          "quello che ha ricevuto; solo il beneficio d'inventario limita la responsabilità a quel valore.",
          R("cc:490", "l'erede non e' tenuto al pagamento dei debiti ereditari e dei legati oltre il valore dei beni a lui pervenuti"),
          R("cc:490", "tener distinto il patrimonio del defunto da quello dell'erede")),
        p("Se gli eredi sono più di uno, ciascuno risponde verso i creditori in proporzione della sua quota.",
          R("cc:754", "personalmente in proporzione della loro quota ereditaria")),
    ],
    inquadramento=[p("Fra loro i coeredi dividono i debiti in proporzione delle quote, salvo che il testatore abbia disposto "
                     "diversamente.", R("cc:752", "in proporzione delle loro quote ereditarie"))],
    dati=["se e come l'eredità è stata accettata", "data della morte", "quote degli eredi", "elenco dei debiti e dei beni"],
    sinonimi=("debiti del defunto", "l'erede paga i debiti", "responsabilità ultra vires"),
    situazioni=("mio padre è morto e ha lasciato debiti", "gli eredi rispondono dei debiti", "la banca chiede a me i soldi che doveva mio padre"),
)

RISARCIMENTO_INTERESSI_LEGITTIMI = Scheda(
    regola="amm_risarcimento_interessi_legittimi", materia="amministrativo",
    nome="risarcimento del danno da provvedimento illegittimo",
    segnali=(r"risarc|\bdann", r"provvediment\w* (?:amministrativ\w* )?illegittim|interess\w* legittim|azione di annullamento|"
                              r"atto amministrativo illegittim|illegittimo esercizio"),
    esclusi=(r"prepar|redig|scriv|sospensiv|cautelar|condomin|assemble|societ",),
    punteggio=9,
    capito="Rapporto fra la domanda di risarcimento e l'azione di annullamento contro un provvedimento amministrativo illegittimo.",
    rimedio="azione di condanna al risarcimento davanti al giudice amministrativo, insieme all'annullamento o da sola",
    conclusione=[
        p("Il risarcimento si può chiedere insieme all'annullamento oppure da solo: non è più obbligatorio impugnare prima il "
          "provvedimento.",
          R("cpa:30", "puo' essere proposta contestualmente ad altra azione o, nei soli casi di giurisdizione esclusiva e nei casi di "
                      "cui al presente articolo, anche in via autonoma")),
        p("Ma chi non impugna rischia di perdere il risarcimento: il giudice esclude i danni che si potevano evitare con "
          "l'ordinaria diligenza, anche usando gli strumenti di tutela previsti.",
          R("cpa:30", "esclude il risarcimento dei danni che si sarebbero potuti evitare usando l'ordinaria diligenza, anche "
                      "attraverso l'esperimento degli strumenti di tutela previsti")),
    ],
    termini=[
        p("La domanda autonoma si propone entro centoventi giorni dal fatto o dalla conoscenza del provvedimento.",
          R("cpa:30", "entro il termine di decadenza di centoventi giorni decorrente dal giorno in cui il fatto si e' verificato")),
        p("Se è stato chiesto l'annullamento, il risarcimento si può domandare nel giudizio o fino a centoventi giorni dal "
          "passaggio in giudicato della sentenza.",
          R("cpa:30", "sino a centoventi giorni dal passaggio in giudicato della relativa sentenza")),
        p("L'azione di annullamento si propone entro sessanta giorni.",
          R("cpa:29", "nel termine di decadenza di sessanta giorni")),
    ],
    dati=["provvedimento e data in cui è stato conosciuto", "se è stato impugnato", "danni e prove"],
    lato="attivo",
    sinonimi=("pregiudiziale amministrativa", "danno da provvedimento illegittimo"),
    situazioni=("il Comune mi ha negato il permesso e ho perso denaro", "il provvedimento era illegittimo e ho avuto un danno", "non ho impugnato l'atto in tempo ma voglio i danni"),
)

TITOLO_NON_NOTIFICATO = Scheda(
    regola="es_titolo_non_notificato", materia="esecuzione forzata", nome="pignoramento senza notifica del titolo esecutivo",
    segnali=(r"titolo esecutivo|\btitolo\b", r"non (?:e|era|mi e|gli e) (?:mai )?stat\w* notificat|senza (?:la )?notific|mai notificat|"
                                              r"omessa notific|manca\w* (?:la )?notific"),
    alcuni=(r"precett|pignor|esecuzion",),
    esclusi=(r"prepar|redig|scriv|decreto ingiuntivo",),
    punteggio=12,
    capito="Esecuzione iniziata senza avere notificato il titolo esecutivo al debitore.",
    rimedio="opposizione agli atti esecutivi (art. 617 c.p.c.) entro venti giorni",
    conclusione=[
        p("Il pignoramento non è nullo in automatico: il titolo andava notificato prima, ma è il debitore che deve farlo "
          "valere con l'opposizione agli atti esecutivi, entro venti giorni.",
          R("cpc:479", "l'esecuzione forzata deve essere preceduta dalla notificazione"),
          R("cpc:617", "nel termine perentorio di"), R("cpc:617", "venti giorni")),
        p("Se il pignoramento non c'è ancora stato, i venti giorni si contano dalla notifica del precetto; se il vizio riguarda la "
          "notificazione e l'esecuzione è già iniziata, dal primo atto di esecuzione.",
          R("cpc:617", "dalla notificazione del titolo esecutivo o del precetto"),
          R("cpc:617", "dal primo atto di esecuzione, se riguardano il titolo esecutivo o il precetto")),
    ],
    inquadramento=[p("Il precetto può essere scritto di seguito al titolo e notificato insieme: prima di opporsi va controllato se la "
                     "notifica è avvenuta così.",
                     R("cpc:479", "Il precetto puo' essere redatto di seguito al titolo esecutivo ed essere notificato insieme"))],
    dati=["titolo esecutivo", "precetto e data della notifica", "atto di pignoramento e data", "relate di notifica"],
    lato="passivo",
    sinonimi=("titolo mai notificato", "pignoramento senza notifica del titolo"),
    situazioni=("mi hanno pignorato il conto senza avermi mai notificato la sentenza", "è arrivato il precetto ma il titolo no", "hanno iniziato l'esecuzione senza mandarmi la sentenza"),
)

ORDINANZA_DEL_GARANTE = Scheda(
    regola="priv_opposizione_garante", materia="privacy", nome="opposizione all'ordinanza-ingiunzione del Garante per i dati personali",
    segnali=(r"\bgarante\b", r"ordinanz\w*[- ](?:di )?ingiunzion"),
    esclusi=(r"garante (?:della concorrenza|del mercato|delle comunicazioni)|\bagcm\b|\bagcom\b|prepar|redig|scriv",),
    punteggio=9,
    capito="Titolare o responsabile del trattamento sanzionato dal Garante con ordinanza-ingiunzione.",
    rimedio="ricorso al tribunale con il rito del lavoro (art. 152 d.lgs. 196/2003, art. 10 d.lgs. 150/2011)",
    conclusione=[
        p("Il ricorso contro l'ordinanza del Garante si propone al tribunale, a pena di inammissibilità, entro trenta giorni dalla "
          "comunicazione; sono sessanta se chi ricorre risiede all'estero.",
          R("dlgs150:10", "entro trenta giorni dalla data di comunicazione del provvedimento"),
          R("dlgs150:10", "entro sessanta giorni se il ricorrente risiede all'estero")),
        p("È competente il tribunale del luogo in cui ha sede il titolare del trattamento oppure quello di residenza "
          "dell'interessato; si segue il rito del lavoro.",
          R("dlgs150:10", "il tribunale del luogo in cui il titolare del trattamento risiede o ha sede"),
          R("dlgs150:10", "sono regolate dal rito del lavoro"),
          R("privacy:152", "sono attribuite all'autorita' giudiziaria ordinaria")),
    ],
    scadenze=[Scadenza("ricorso al tribunale contro l'ordinanza del Garante entro", 30, "giorni",
                       r"notificat\w*|comunicat\w*|ricevut\w*",
                       (R("dlgs150:10", "entro trenta giorni dalla data di comunicazione del provvedimento"),))],
    dati=["ordinanza e data della comunicazione", "sede del titolare del trattamento", "eventuale pagamento già fatto"],
    lato="passivo",
    sinonimi=("sanzione del Garante privacy", "multa del Garante"),
    situazioni=("il Garante ha sanzionato la mia azienda", "è arrivata un'ordinanza del Garante per i dati personali", "dobbiamo pagare una sanzione per la privacy"),
)

SCHEDE = (APPELLO_TERMINI, CASSAZIONE_TERMINI, PRESCRIZIONE_CREDITI_LAVORO, LICENZIAMENTO_MALATTIA, CONTRATTO_A_TERMINE,
          AMMISSIONE_AL_PASSIVO, MULTA_TERMINI, DEBITI_EREDITARI, RISARCIMENTO_INTERESSI_LEGITTIMI, TITOLO_NON_NOTIFICATO,
          ORDINANZA_DEL_GARANTE)


def piu_completa(domanda: str, regola: str | None) -> str | None:
    """Al posto della voce breve, la domanda frequente che dà la stessa risposta con più sostanza («quanto tempo ho per
    fare appello?»: anche il termine lungo e quello penale); altrimenti la voce stessa."""
    from ..decisione import gemelli

    uguali = gemelli().get(regola or "", frozenset())
    testo = segnali_del_testo(domanda)
    trovate = [s.regola for s in (*SCHEDE, *COMUNI, *DI_BASE, *PRATICHE) if s.regola in uguali and s.corrisponde(testo)]
    return trovate[0] if trovate else regola


def domanda_frequente(domanda: str) -> bool:
    """La domanda è una di queste, detta in generale: nella chiamata va a Lex AI, non a una ricerca nello studio."""
    from ..voce_istituto import regola_chiesta
    from .materia_base import domanda_generale

    testo = segnali_del_testo(domanda)
    return (any(s.corrisponde(testo) for s in (*SCHEDE, *COMUNI, *DI_BASE, *PRATICHE)) or domanda_generale(testo)
            or regola_chiesta(domanda) is not None)
