"""Domande comuni di famiglia, vicinato, eredità, lavoro e costi, dette in generale (prove a voce del 26/12/2026).

Come in materia_domande_frequenti: chi fa la domanda non ha ancora un caso con le sue date, vuole sapere che cosa dice la
legge. Lex risponde subito con la norma vigente invece di far scegliere fra strumenti del processo.

Base normativa (testo vigente): artt. 149, 150, 156, 540, 542, 566, 581, 582, 585, 872, 873, 905, 2118, 2119 c.c.; artt. 3, 5
l. 898/1970; art. 473-bis.49 c.p.c.; art. 13, comma 6-bis, d.P.R. 115/2002; art. 3 d.lgs. 22/2015.
Sentenza letta negli archivi dello studio: Cass. 21438/2023.
"""
from __future__ import annotations

from .schede import R, Scheda, p

_REDAZIONE = r"\bprepar|\bredig|\bscriv|\bbozza"

SEPARAZIONE_O_DIVORZIO = Scheda(
    regola="fam_separazione_o_divorzio", materia="famiglia", nome="differenza fra separazione e divorzio",
    segnali=(r"separa", r"divorz", r"differen|distin|cosa cambia|che cambia|meglio|convien"),
    esclusi=(_REDAZIONE,),
    punteggio=10,
    capito="Differenza fra separazione e divorzio, chiesta in generale.",
    rimedio="separazione, consensuale o giudiziale, e poi divorzio; le due domande si possono fare insieme",
    conclusione=[
        p("Con la separazione i coniugi restano sposati, ma vivono separati; il divorzio scioglie il matrimonio.",
          R("cc:150", "E' ammessa la separazione personale dei coniugi"),
          R("cc:149", "Il matrimonio si scioglie con la morte di uno dei coniugi e negli altri casi previsti dalla legge")),
        p("Di regola prima ci si separa: il divorzio si può chiedere dopo sei mesi se la separazione è consensuale, dopo dodici "
          "mesi se è giudiziale.",
          R("l898:3", "da almeno dodici mesi dalla data dell'udienza di comparizione dei coniugi"),
          R("l898:3", "da sei mesi nel caso di separazione consensuale")),
    ],
    inquadramento=[
        p("Chi è separato senza addebito conserva i diritti di erede del coniuge; con il divorzio il matrimonio non c'è più.",
          R("cc:585", "ha gli stessi diritti successori del coniuge non separato")),
        p("Con la separazione può spettare il mantenimento a chi non ha redditi adeguati e non ha avuto l'addebito; con il "
          "divorzio può spettare un assegno a chi non ha mezzi adeguati e non può procurarseli.",
          R("cc:156", "quanto e' necessario al suo mantenimento, qualora egli non abbia adeguati redditi propri"),
          R("l898:5", "quando quest'ultimo non ha mezzi adeguati o comunque non può procurarseli per ragioni oggettive")),
        p("Le due domande si possono proporre nello stesso atto: quella di divorzio si decide dopo il termine di legge e quando la "
          "sentenza di separazione è definitiva.",
          R("cpc:473bis49", "possono proporre anche domanda di scioglimento o cessazione degli effetti civili del matrimonio"),
          R("cpc:473bis49", "previo passaggio in giudicato della sentenza che pronuncia la separazione personale")),
    ],
    dati=["se i coniugi sono d'accordo", "se ci sono figli minori o non autosufficienti", "redditi e casa familiare"],
    sinonimi=("differenza tra separazione e divorzio", "separati o divorziati"),
    situazioni=("voglio capire se mi conviene separarmi o divorziare", "che cosa cambia fra separarsi e divorziare",
                "siamo separati da anni: siamo ancora sposati"),
)

DISTANZE = Scheda(
    regola="prop_distanze_costruzioni", materia="proprietà e vicinato", nome="distanze fra le costruzioni",
    segnali=(r"costru|edific|fabbric|tettoia|\bmuro\b",
             r"distan[tz]|\b(?:un|uno|due|mezzo|\d) (?:solo )?metr\w* (?:e mezzo )?(?:dal|dalla|di distanza)|"
             r"(?:troppo )?(?:vicin\w*|attaccat\w*|ridosso) (?:al|alla|del) (?:mi[oa]|nostr[oa]|confine)"),
    alcuni=(r"vicin|confin|mi[oa]\b|nostr|distanz",),
    # Lavori ancora in corso: è la denuncia di nuova opera, che li ferma subito.
    esclusi=(_REDAZIONE, r"condomini|autovelox|semafor|licenz\w* commercial|sismic",
             r"sta(?:nno)? (?:costru|edific|alzan|facend)|lavori (?:in corso|iniziat)|fermar|bloccar"),
    punteggio=9,
    capito="Distanza minima fra una costruzione e quella del vicino.",
    rimedio="domanda di riduzione in pristino e di risarcimento del danno davanti al giudice civile",
    conclusione=[
        p("Le costruzioni su fondi vicini, se non sono unite o aderenti, devono stare ad almeno tre metri; il regolamento del "
          "Comune può chiedere una distanza maggiore.",
          R("cc:873", "devono essere tenute a distanza non minore di tre metri"),
          R("cc:873", "Nei regolamenti locali puo' essere stabilita una distanza maggiore")),
        p("Se la distanza non è rispettata, chi ha subito il danno può chiedere il ripristino, cioè l'arretramento o la "
          "demolizione della parte irregolare, e il risarcimento.",
          R("cc:872", "deve esserne risarcito, salva la facolta' di chiedere la riduzione in pristino")),
    ],
    inquadramento=[
        p("Finestre che affacciano sul fondo del vicino e balconi hanno una regola propria: almeno un metro e mezzo.",
          R("cc:905", "non vi e' la distanza di un metro e mezzo")),
    ],
    dati=["misura esatta della distanza, meglio con un rilievo tecnico", "regolamento edilizio e piano del Comune",
          "da quanto tempo c'è la costruzione", "se le pareti hanno finestre", "titolo edilizio del vicino"],
    lato="attivo",
    sinonimi=("distanze legali", "distanza dal confine", "costruzione troppo vicina"),
    situazioni=("il vicino ha costruito troppo vicino a casa mia", "a quanti metri si può costruire",
                "hanno alzato un muro attaccato al mio"),
)

QUOTE_EREDITA = Scheda(
    regola="suc_quote_eredita", materia="successioni", nome="quote di eredità senza testamento",
    segnali=(r"eredit|\bered[ei]\b|testament|\bmort[oaei]\b|muore|defunt|successione",
             r"mogli|marit|coniug|vedov|figli|madre|padre",
             r"\bquot|quanto spett|(?:cosa|che cosa) spett|come si (?:divid|ripart)|a chi (?:va|spetta|tocca)|in che parti|"
             r"quanto (?:prend|eredit|tocca)|chi eredita"),
    esclusi=(_REDAZIONE, r"debit|rinunc|donat|donazion|escluso dal|lesion|pretermess|\blegittim[ae]\b|coered\w* non|"
                         r"non (?:si accord|vuole)|divorz|causa di divisione|pensione|reversibil"),
    punteggio=10,
    capito="Come si divide l'eredità fra il coniuge e i figli, quando non c'è un testamento.",
    rimedio="successione legittima; con un testamento vanno controllate le quote riservate",
    conclusione=[
        p("Senza testamento, se ci sono il coniuge e più figli, al coniuge va un terzo e ai figli gli altri due terzi, in parti "
          "uguali; se il figlio è uno solo, metà e metà.",
          R("cc:581", "il coniuge ha diritto alla meta' dell'eredita', se alla successione concorre un solo figlio, e ad un "
                      "terzo negli altri casi"),
          R("cc:566", "succedono i figli, in parti uguali")),
        p("Al coniuge spettano anche il diritto di abitazione sulla casa familiare e l'uso dei mobili, se erano del defunto o "
          "comuni.",
          R("cc:540", "sono riservati i diritti di abitazione sulla casa adibita a residenza familiare e di uso sui mobili")),
    ],
    inquadramento=[
        p("Se c'è un testamento, una parte è comunque riservata: con più figli, metà ai figli e un quarto al coniuge; con un figlio "
          "solo, un terzo ciascuno.",
          R("cc:542", "ad essi e' complessivamente riservata la meta' del patrimonio e al coniuge spetta un quarto"),
          R("cc:542", "a quest'ultimo e' riservato un terzo del patrimonio ed un altro terzo spetta al coniuge")),
        p("Se non ci sono figli ma genitori, fratelli o sorelle del defunto, al coniuge vanno i due terzi.",
          R("cc:582", "Al coniuge sono devoluti i due terzi dell'eredita'")),
    ],
    dati=["se c'è un testamento", "quanti sono i figli", "se i coniugi erano separati con addebito o divorziati",
          "donazioni fatte in vita", "elenco dei beni e dei debiti"],
    sinonimi=("successione legittima", "quote ereditarie", "eredità senza testamento"),
    situazioni=("è morto mio padre e non ha lasciato testamento", "quanto spetta alla moglie e quanto ai figli",
                "come si divide l'eredità in famiglia"),
)

COSTO_RICORSO_TAR = Scheda(
    regola="amm_costo_ricorso_tar", materia="amministrativo", nome="contributo unificato per il ricorso al TAR",
    segnali=(r"\btar\b|tribunale amministrativo|consiglio di stato|ricorso amministrativo",
             r"quanto (?:(?:mi |ci |gli )?costa|si paga|viene|verrebbe|devo pagare)|\bcost[oi]\b|contributo unificato|\btass[ae] (?:per|del|di) |\bspes[ae] (?:per|del|di)"),
    esclusi=(_REDAZIONE, r"condann|compensat|rimbors|omess|invito al pagamento"),
    punteggio=10,
    capito="Costo di un ricorso al TAR: il contributo unificato da versare.",
    rimedio="versamento del contributo unificato, oltre al compenso dell'avvocato",
    conclusione=[
        p("Per un ricorso ordinario al TAR il contributo unificato è di 650 euro; a questo si aggiunge il compenso dell'avvocato.",
          R("dpr115:13", "in tutti gli altri casi non previsti dalle lettere precedenti"),
          R("dpr115:13", "il contributo dovuto e' di euro 650")),
        p("Sono 300 euro per accesso agli atti, silenzio, cittadinanza, soggiorno e ottemperanza; 1.800 euro per le materie con rito "
          "abbreviato.",
          R("dpr115:13", "per i ricorsi previsti dagli articoli 116 e 117 del decreto legislativo 2 luglio 2010, n. 104"),
          R("dpr115:13", "il contributo dovuto e' di euro 300"),
          R("dpr115:13", "il contributo dovuto e' di euro 1.800")),
    ],
    inquadramento=[
        p("Per gli appalti pubblici dipende dal valore: 2.000 euro fino a 200.000 euro, 4.000 euro fino a un milione, 6.000 euro "
          "oltre.",
          R("dpr115:13", "il contributo dovuto e' di euro 2.000 quando il valore della controversia e' pari o inferiore ad euro "
                         "200.000"),
          R("dpr115:13", "il contributo dovuto e' di euro 4.000"), R("dpr115:13", "e' pari ad euro 6.000")),
        p("Gli importi aumentano della metà se il difensore non indica la propria PEC o se nel ricorso manca il codice fiscale della "
          "parte.",
          R("dpr115:13", "sono aumentati della meta' ove il difensore non indichi il proprio indirizzo di posta elettronica "
                         "certificata")),
    ],
    dati=["materia del ricorso", "valore dell'appalto, se è una gara", "se chi ricorre ha diritto al patrocinio a spese dello Stato"],
    sinonimi=("contributo unificato TAR", "spese per il ricorso al TAR"),
    situazioni=("vorrei sapere quanto si spende per andare al TAR", "quanto devo versare per depositare il ricorso al TAR",
                "il cliente chiede il costo del ricorso amministrativo"),
)

DIMISSIONI_GIUSTA_CAUSA = Scheda(
    regola="lav_dimissioni_giusta_causa", materia="lavoro", nome="dimissioni per giusta causa",
    segnali=(r"dimission|dimett", r"giusta causa|non (?:mi |lo |la )?paga|stipend|retribuzion|mobbing|molest|disoccupazion|naspi"),
    esclusi=(_REDAZIONE, r"licenziat\w* per giusta causa|dimissioni in bianco|annull|revoc|"
                         r"(?:prima|dopo) (?:del|di|le|aver)\w*[^.?]{0,20}dimission|mi sono (?:gia )?dimess|si e (?:gia )?dimess"),
    punteggio=10,
    capito="Lavoratore che vuole dimettersi per giusta causa.",
    rimedio="dimissioni per giusta causa, senza preavviso, e recupero delle retribuzioni non pagate",
    conclusione=[
        p("Il lavoratore può dimettersi per giusta causa, senza preavviso, se il datore commette una mancanza così grave da non "
          "consentire di continuare nemmeno per poco: il mancato pagamento dello stipendio può esserlo.",
          R("cc:2119", "qualora si verifichi una causa che non consenta la prosecuzione, anche provvisoria, del rapporto")),
        p("Gli spettano l'indennità di mancato preavviso, le retribuzioni arretrate e, se ha i requisiti, la disoccupazione (NASpI).",
          R("cc:2119", "al prestatore di lavoro che recede per giusta causa compete l'indennita' indicata nel secondo comma"),
          R("dlgs22:3", "ai lavoratori che hanno rassegnato le dimissioni per giusta causa")),
    ],
    inquadramento=[
        p("L'indennità è pari alla retribuzione che sarebbe spettata per il periodo di preavviso.",
          R("cc:2118", "un'indennita' equivalente all'importo della retribuzione che sarebbe spettata per il periodo di preavviso")),
        p("Per la NASpI servono almeno tredici settimane di contributi nei quattro anni precedenti.",
          R("dlgs22:3", "almeno tredici settimane di contribuzione")),
    ],
    dati=["mensilità non pagate e buste paga", "contratto collettivo e periodo di preavviso", "solleciti già inviati al datore",
          "data prevista e ricevuta delle dimissioni"],
    avvertenze=["Giurisprudenza letta — Cass. n. 21438/2023 (dep. 19/07/2023): se la giusta causa è il mancato pagamento delle "
                "retribuzioni, le dimissioni vanno date in un tempo ragionevole, valutato sul caso concreto; non si guarda solo al "
                "primo stipendio saltato."],
    lato="attivo",
    sinonimi=("dimissioni senza preavviso", "dimettersi perché non pagano lo stipendio"),
    situazioni=("non mi pagano da mesi e voglio andarmene", "se mi dimetto prendo la disoccupazione",
                "il datore non versa lo stipendio: posso lasciare subito il lavoro"),
)

SCHEDE = (SEPARAZIONE_O_DIVORZIO, DISTANZE, QUOTE_EREDITA, COSTO_RICORSO_TAR, DIMISSIONI_GIUSTA_CAUSA)
