"""Domande generali su famiglia e successioni (banco del 26/12/2026).

Base normativa (testo vigente): artt. 143, 146, 151, 159, 162, 177, 179, 250, 254, 316-bis, 337-ter, 337-sexies, 404, 406,
407, 417, 463, 536, 537, 542, 555, 557, 565, 602, 606, 713, 720, 737, 1102, 1111 c.c.; artt. 572, 574-bis c.p.; artt.
473-bis.51, 473-bis.69, 473-bis.70 c.p.c.; art. 5 l. 898/1970; art. 1, commi 42 e 44, l. 76/2016; artt. 28, 31 d.lgs. 346/1990.
"""
from __future__ import annotations

from .domanda_generale import generale, norma

_FAM, _SUC = "famiglia", "successioni"

SCHEDE = (
    generale(
        "fam_amministrazione_sostegno", _FAM, "amministrazione di sostegno",
        (r"amministra(?:zione|tor\w*) di sostegno|interdizion|inabilitazion|"
         r"non (?:e|sono|riesc\w*) (?:piu )?(?:in grado|capac\w*|a)\b[^.?]{0,20}(?:gestir|badar|provveder|cavarsel)|"
         r"\b(?:demenza|alzheimer)\b|(?:madre|padre|mamma|papa|nonn[oa]|genitor\w*|marito|moglie|zi[oa]|anzian\w*).{0,25}non (?:capisce|ricorda|connette|ragiona)",),
        [norma("Serve quando una persona, per una malattia o una menomazione, non riesce a provvedere ai propri interessi: il giudice "
               "tutelare del luogo in cui vive nomina un amministratore di sostegno.",
               "cc:404", "si trova nella impossibilità, anche parziale o temporanea, di provvedere ai propri interessi, può essere "
                         "assistita da un amministratore di sostegno, nominato dal giudice tutelare del luogo"),
         norma("Il ricorso lo può presentare la persona stessa, il coniuge, chi convive stabilmente con lei, i parenti fino al quarto "
               "grado e gli affini fino al secondo.",
               "cc:406", "può essere proposto dallo stesso soggetto beneficiario",
               "cc:417", "dal coniuge, dalla persona stabilmente convivente, dai parenti entro il quarto grado, dagli affini entro il "
                         "secondo grado")],
        resto=(norma("Il giudice ascolta di persona chi deve essere aiutato e, se occorre, va a trovarlo.",
                     "cc:407", "Il giudice tutelare deve sentire personalmente la persona cui il procedimento si riferisce"),),
        esclusi=r"rendicont|autorizzazion|vendere|condomini",
        rimedio="ricorso al giudice tutelare",
        dati=("certificati medici", "parenti da indicare nel ricorso", "atti urgenti da compiere: banca, pensione, cure"),
        sinonimi=("amministratore di sostegno", "tutela di un anziano"),
        situazioni=("mia madre non riesce più a gestire i soldi", "mio padre ha la demenza", "chi firma per mio fratello disabile")),
    generale(
        "fam_figlio_adulto", _FAM, "mantenimento del figlio maggiorenne",
        (r"maggiorenn|\bfigli[oa]\b[^.?]{0,30}(?:adult|trent|vent|diciott|diciannov|\d\d anni)", r"manten|assegno|lavor|studi|pag|autosufficien|casa"),
        [norma("Finché non è economicamente autonomo sì, ma non per sempre: il figlio adulto deve impegnarsi a studiare o a cercare lavoro.",
               "cc:337septies", "in favore dei figli maggiorenni non indipendenti economicamente il pagamento di un assegno periodico"),
         norma("L'assegno non si smette di pagare da soli: se il figlio lavora o non si impegna si chiede al giudice di toglierlo o ridurlo.",
               "cpc:473bis29", "la revisione dei provvedimenti")],
        resto=(norma("Per i maggiorenni non indipendenti il giudice può fissare un assegno periodico, che di regola si versa direttamente "
                     "al figlio, salvo che il giudice decida diversamente.",
                     "cc:337septies", "salvo diversa determinazione del giudice, è versato direttamente all'avente diritto"),),
        esclusi=r"\d{1,2}/\d{1,2}/\d{4}|euro|disabil|handicap",
        rimedio="domanda di revisione dell'assegno",
        dati=("età, studi e lavoro del figlio", "provvedimento che fissa l'assegno", "prove dei redditi o del disimpegno"),
        sinonimi=("mantenimento del figlio adulto", "figlio che non lavora"),
        situazioni=("mio figlio ha trent'anni e non lavora", "fino a quando devo mantenere mia figlia", "mio figlio ha lasciato gli studi")),
    generale(
        "fam_spese_straordinarie", _FAM, "spese straordinarie dei figli",
        (r"spes[ae] (?:straordinari|extra|medich|scolastich|mediche|del dentista)", r"figli|bambin|madre|padre|genitor"),
        [norma("Le pagano entrambi i genitori: nella parte fissata dal giudice o dall'accordo oppure, se manca, ciascuno in proporzione "
               "al proprio reddito.",
               "cc:337ter", "misura proporzionale al proprio reddito",
               "cc:316bis", "in proporzione alle rispettive sostanze")],
        esclusi=r"\d{1,2}/\d{1,2}/\d{4}|condomin",
        consigli=("prima di tutto leggere il provvedimento: di solito dice quali spese sono straordinarie, la percentuale di ciascuno e "
                  "quando serve il consenso dell'altro genitore.",),
        rimedio="richiesta scritta di rimborso con le ricevute; poi l'azione di recupero",
        dati=("provvedimento o accordo", "ricevute", "messaggi con cui la spesa è stata comunicata"),
        dubbi=("L'elenco delle spese straordinarie cambia fra i tribunali: va controllato il protocollo richiamato nel provvedimento.",),
        sinonimi=("spese extra dei figli", "rimborso spese mediche dei figli"),
        situazioni=("il padre non paga metà del dentista", "chi paga la gita scolastica", "la madre ha iscritto il figlio alla scuola privata")),
    generale(
        "fam_figli_estero", _FAM, "trasferimento dei figli in un'altra città o all'estero",
        (r"\bestero\b|altro paese|altra nazione|altra citta|altra regione|altro comune|\btrasferi", r"\bfigli\w*|bambin|\bminor[ei]"),
        [norma("Sì: la residenza dei figli minori si decide insieme e, se i genitori non sono d'accordo, decide il giudice.",
               "cc:337ter", "residenza abituale del minore sono assunte di comune accordo",
               "cc:337ter", "In caso di disaccordo la decisione è rimessa al giudice"),
         norma("Portare o trattenere un figlio all'estero contro la volontà dell'altro genitore è reato, punito con la reclusione da uno "
               "a quattro anni.",
               "cp:574bis", "conducendolo o trattenendolo all'estero contro la volontà del medesimo genitore",
               "cp:574bis", "è punito con la reclusione da uno a quattro anni")],
        esclusi=r"maggiorenn|adozion|lavorator|\bsede\b",
        rimedio="ricorso al giudice della famiglia, anche urgente",
        dati=("provvedimenti già presi sui figli", "età dei figli", "biglietti, iscrizioni a scuola e altre prove del trasferimento"),
        consigli=("se la partenza è vicina, chiedere subito al giudice un provvedimento urgente e segnalare il rischio per i documenti "
                  "di espatrio dei figli.",),
        sinonimi=("espatrio dei figli", "sottrazione internazionale di minori"),
        situazioni=("la madre vuole trasferirsi all'estero con i bambini", "il padre non mi riporta il figlio dall'estero",
                    "posso trasferirmi con mia figlia in un'altra città")),
    generale(
        "fam_riconoscimento_figlio", _FAM, "riconoscimento del figlio nato fuori dal matrimonio",
        (r"riconosc|dichiar\w* (?:di |la )?paternita", r"\bfigli[oa]?\b|bambin|nat[oa] fuori|paternita", r"\bcome|\bposso|\bpuo\b|fuori (?:dal|del) matrimonio|consenso|deve"),
        [norma("Si fa nell'atto di nascita oppure dopo, con una dichiarazione davanti all'ufficiale dello stato civile, in un atto pubblico "
               "o in un testamento.",
               "cc:254", "è fatto nell'atto di nascita, oppure con una apposita dichiarazione, posteriore alla nascita o al concepimento, "
                         "davanti ad un ufficiale dello stato civile o in un atto pubblico o in un testamento"),
         norma("Se il figlio ha meno di quattordici anni serve il consenso dell'altro genitore che lo ha già riconosciuto; dai quattordici "
               "anni in poi serve il suo assenso.",
               "cc:250", "Il riconoscimento del figlio che non ha compiuto i quattordici anni non può avvenire senza il consenso",
               "cc:250", "Il riconoscimento del figlio che ha compiuto i quattordici anni non produce effetto senza il suo assenso")],
        esclusi=r"disconosc|debit|sentenz|titolo",
        rimedio="dichiarazione allo stato civile; se il consenso è negato, ricorso al giudice",
        dati=("età del figlio", "se l'altro genitore lo ha già riconosciuto", "eventuale rifiuto del consenso"),
        sinonimi=("riconoscere un figlio", "figlio naturale"),
        situazioni=("la madre non mi fa riconoscere il bambino", "vorrei dare il cognome a mio figlio", "il padre non lo ha riconosciuto")),
    generale(
        "suc_diseredare", _SUC, "esclusione di un figlio dall'eredità",
        (r"diseredat?\w*|diseredar|escluder\w*[^.?]{0,25}(?:eredita|testament)|(?:testament|eredita)[^.?]{0,25}esclu",),
        [norma("Del tutto no: a coniuge, figli e, se mancano i figli, ai genitori la legge riserva una quota di eredità.",
               "cc:536", "Le persone a favore delle quali la legge riserva una quota di eredità o altri diritti nella successione sono"),
         norma("Fa eccezione chi è indegno per fatti gravissimi, per esempio chi ha ucciso o tentato di uccidere il genitore.",
               "cc:463", "È escluso dalla successione come indegno",
               "cc:463", "chi ha volontariamente ucciso o tentato di uccidere la persona della cui successione si tratta")],
        resto=(norma("Se il testamento toglie la quota riservata, solo i legittimari e i loro eredi o aventi causa possono chiedere al "
                     "giudice di riprenderla con l'azione di riduzione.",
                     "cc:557", "non può essere domandata che dai legittimari e dai loro eredi o aventi causa"),),
        rimedio="testamento che rispetti la quota di legittima; per chi è stato escluso, azione di riduzione",
        dati=("testamento", "coniuge e figli viventi", "donazioni fatte in vita"),
        sinonimi=("diseredare", "escludere un erede"),
        situazioni=("non voglio lasciare niente a mio figlio", "mio padre mi ha escluso dal testamento",
                    "posso lasciare tutto a un estraneo")),
    generale(
        "suc_legittima", _SUC, "quota di legittima",
        (r"\blegittima\b|legittimari|quota (?:di riserva|riservata)", r"\bquota|quant|cos e|cosa (?:e|sono)|spett|funzion"),
        [norma("È la parte di eredità che la legge riserva ai parenti più stretti, anche contro il testamento: un figlio solo ha diritto "
               "alla metà, più figli insieme ai due terzi.",
               "cc:536", "la legge riserva una quota di eredità",
               "cc:537", "se il genitore lascia un figlio solo", "cc:537", "a questi è riservata la metà del patrimonio",
               "cc:537", "Se i figli sono più, è loro riservata la quota dei due terzi"),
         norma("Se c'è anche il coniuge: con un figlio, un terzo ciascuno; con più figli, un quarto al coniuge e la metà ai figli.",
               "cc:542", "a quest'ultimo è riservato un terzo del patrimonio ed un altro terzo spetta al coniuge",
               "cc:542", "ad essi è complessivamente riservata la metà del patrimonio e al coniuge spetta un quarto")],
        esclusi=r"legittima difesa|azione di riduzione|\d{1,2}/\d{1,2}/\d{4}|e legittim[ao] (?:il|la|un)",
        rimedio="azione di riduzione se la quota è stata intaccata",
        dati=("coniuge, figli e genitori viventi", "testamento", "beni e donazioni fatte in vita"),
        sinonimi=("quota di riserva", "quota dei figli per legge"),
        situazioni=("quanto spetta per forza ai figli", "mio padre ha lasciato tutto a mia sorella", "quanto posso lasciare a chi voglio")),
    generale(
        "suc_donazione_contestata", _SUC, "donazione contestata dagli eredi",
        (r"donazion|donat[oaie]\b|regalat", r"ered[ei]|fratell|sorell|legittim|\bzi[oa]\b|\bnonn[oa]\b", r"contest|prima di morire|posso fare|impugn|restitu|ridurr|riduzion|pretend|spett"),
        [norma("Sì, se la donazione ha intaccato la quota che la legge riserva a coniuge e figli: dopo la morte del donante possono "
               "chiederne la riduzione.",
               "cc:555", "Le donazioni, il cui valore eccede la quota della quale il defunto poteva disporre, sono soggette a riduzione",
               "cc:557", "non può essere domandata che dai legittimari"),
         norma("Inoltre i figli e il coniuge, quando dividono l'eredità, devono mettere nel conto ciò che hanno ricevuto in dono, salvo che "
               "il defunto li abbia dispensati.",
               "cc:737", "devono conferire ai coeredi tutto ciò che hanno ricevuto dal defunto per donazione",
               "cc:737", "salvo che il defunto non li abbia da ciò dispensati")],
        resto=(norma("Finché il donante è vivo nessuno può rinunciare a questo diritto.",
                     "cc:557", "Essi non possono rinunziare a questo diritto, finchè vive il donante"),),
        esclusi=r"revocatori|creditor|\d{1,2}/\d{1,2}/\d{4}",
        dati=("atto di donazione", "valore dei beni lasciati e donati", "eventuale dispensa dalla collazione"),
        sinonimi=("donazione ai figli", "collazione"),
        situazioni=("mio padre ha donato la casa a mio fratello", "devo restituire quello che ho ricevuto in vita",
                    "i miei fratelli contestano la donazione")),
    generale(
        "suc_casa_occupata_coerede", _SUC, "casa ereditata usata da un solo erede",
        (r"\bcasa\b|appartament|immobile", r"eredit|comune|fratell|sorell|comproprieta|coered",
         r"\bvive\b|\babita\b|occupa|\busa\b|tiene|non (?:mi )?paga|chiavi|non mi fa entrare|da solo"),
        [norma("Può usarla, ma non può impedire agli altri comproprietari di usarla anche loro: può chiedere le chiavi e un uso regolato "
               "fra tutti.",
               "cc:1102", "non impedisca agli altri partecipanti di farne parimenti uso secondo il loro diritto"),
         norma("Se non vi mettete d'accordo, ciascuno può sempre chiedere la divisione: se la casa non si può dividere, va a chi la vuole "
               "pagando gli altri, oppure si vende.",
               "cc:1111", "Ciascuno dei partecipanti può sempre domandare lo scioglimento della comunione",
               "cc:720", "con addebito dell'eccedenza", "cc:720", "si fa luogo alla vendita all'incanto")],
        esclusi=r"inquilin|affitt|locazion|abusiv|testament|separa",
        rimedio="lettera agli altri comproprietari, mediazione e domanda di divisione",
        dati=("quote di ciascuno", "da quando la casa è usata da uno solo", "richieste scritte già fatte"),
        dubbi=("L'indennità per il passato dipende da che cosa è successo: conta se l'uso è stato chiesto e negato agli altri. Va provato "
               "con lettere e messaggi.",),
        sinonimi=("immobile in comunione", "uso esclusivo della casa comune"),
        situazioni=("mia sorella abita nella casa dei genitori", "mio fratello non mi dà le chiavi", "la casa è di tutti ma la usa uno solo")),
    generale(
        "suc_divisione_casa", _SUC, "divisione di una casa fra fratelli o eredi",
        (r"non vuole vendere|litig\w*|non (?:siamo|andiamo|troviamo) (?:d )?accordo|\bdivi(?:sione|dere|diamo|dono)\b|sciogl\w* (?:la )?comunion", r"\bcasa\b|immobil|terren|appartament",
         r"fratell|sorell|ered|comproprietar"),
        [norma("Ciascuno può chiedere la divisione in ogni momento. Se siete tutti d'accordo si fa dal notaio.",
               "cc:713", "I coeredi possono sempre domandare la divisione"),
         norma("Senza accordo decide il tribunale: se la casa non si divide comodamente va a uno degli eredi, che paga agli altri la loro "
               "parte, oppure si vende. Prima della causa è obbligatoria la mediazione.",
               "cc:720", "devono preferibilmente essere compresi per intero, con addebito dell'eccedenza",
               "cc:720", "si fa luogo alla vendita all'incanto",
               "dlgs28:5", "e' tenuto preliminarmente a esperire il procedimento di mediazione")],
        esclusi=r"separazion|divorz|coniug|marito|moglie|\d{1,2}/\d{1,2}/\d{4}|pignor",
        rimedio="accordo dal notaio; altrimenti mediazione e causa di divisione",
        dati=("quote e successione trascritta", "valore della casa", "chi la vuole tenere", "abusi edilizi o mutui"),
        sinonimi=("divisione ereditaria della casa", "vendere la casa ereditata"),
        situazioni=("mia sorella non vuole vendere la casa", "come dividiamo l'appartamento dei genitori",
                    "vorrei la mia parte in soldi")),
    generale(
        "suc_testamento_olografo", _SUC, "testamento scritto a mano",
        (r"testament", r"olograf|da solo|a casa\b|a penna|a mano|come (?:si )?(?:scriv|fa|faccio)|scritt\w* al computer|valid|firma"),
        [norma("Va scritto tutto a mano da chi fa testamento, con la data completa di giorno, mese e anno, e firmato alla fine.",
               "cc:602", "deve essere scritto per intero, datato e sottoscritto di mano del testatore",
               "cc:602", "La sottoscrizione deve essere posta alla fine delle disposizioni",
               "cc:602", "La data deve contenere l'indicazione del giorno, mese e anno"),
         norma("Se non è scritto a mano o manca la firma è nullo; per gli altri difetti di forma si può annullare entro cinque anni da "
               "quando è stato eseguito.",
               "cc:606", "Il testamento è nullo quando manca l'autografia o la sottoscrizione",
               "cc:606", "si prescrive nel termine di cinque anni dal giorno in cui è stata data esecuzione")],
        esclusi=r"\bfals|contest|impugn|diseredat|esclus|\d{1,2}/\d{1,2}/\d{4}|quot|legittim|biologic",
        rimedio="testamento olografo, oppure dal notaio",
        dati=("eredi che hanno diritto alla quota riservata", "beni da lasciare"),
        consigli=("conservarlo in un luogo sicuro o depositarlo dal notaio, perché chi lo trova deve pubblicarlo.",),
        sinonimi=("testamento olografo", "testamento fatto in casa"),
        situazioni=("vorrei fare testamento da solo", "mia nonna ha scritto il testamento al computer", "manca la data sul testamento")),
    generale(
        "suc_dichiarazione", _SUC, "dichiarazione di successione",
        (r"dichiarazion\w* di successione|voltura|(?:fare|presentare|denuncia di|pratica di) (?:la )?successione",),
        [norma("Va presentata all'Agenzia delle Entrate entro dodici mesi dalla morte.",
               "dlgs346:31", "La dichiarazione deve essere presentata entro dodici mesi dalla data di apertura della successione"),
         norma("Si presenta per via telematica.",
               "dlgs346:28", "La dichiarazione della successione è presentata con le modalità telematiche")],
        esclusi=r"rinunc|testament",
        rimedio="dichiarazione telematica",
        dati=("data della morte", "eredi e quote", "immobili, conti e debiti del defunto"),
        consigli=("se ci sono immobili, chiedere la voltura catastale insieme alla dichiarazione.",),
        sinonimi=("denuncia di successione", "voltura catastale"),
        situazioni=("è morto mio padre: che pratiche devo fare", "come si intesta la casa agli eredi", "non ho ancora fatto la successione")),
    generale(
        "fam_casa_coniugale", _FAM, "assegnazione della casa familiare",
        (r"\bcasa (?:coniugale|familiare)|(?:a chi|chi)[^.?]{0,20}\bcasa\b[^.?]{0,40}(?:separa|divorz)|"
         r"(?:separa|divorz)[^.?]{0,40}(?:a chi|chi)[^.?]{0,20}\bcasa\b|vuole la casa|assegnazione della casa",),
        [norma("Il giudice guarda prima di tutto all'interesse dei figli: di solito la casa resta al genitore con cui vivono, anche se è "
               "dell'altro.",
               "cc:337sexies", "Il godimento della casa familiare è attribuito tenendo prioritariamente conto dell'interesse dei figli"),
         norma("Il diritto si perde se chi l'ha avuta non ci abita più, va a convivere stabilmente con un'altra persona o si risposa.",
               "cc:337sexies", "non abiti o cessi di abitare stabilmente nella casa familiare o conviva more uxorio o contragga nuovo "
                               "matrimonio")],
        esclusi=r"\d{1,2}/\d{1,2}/\d{4}|andar\w* via|allontan|muore|mort[oa]",
        rimedio="domanda di assegnazione nella separazione, nel divorzio o nel procedimento sui figli",
        dati=("figli minori o non ancora autonomi e con chi vivono", "proprietario della casa o contratto di affitto", "mutuo"),
        dubbi=("Se non ci sono figli minori o non autosufficienti cambia tutto: conta soprattutto di chi è la casa.",),
        sinonimi=("casa familiare", "assegnazione casa"),
        situazioni=("mia moglie vuole restare in casa", "la casa è mia ma ci vivono i figli", "mio marito vuole la casa e ho due figli")),
    generale(
        "fam_assegno_divorzio", _FAM, "assegno di divorzio",
        (r"assegno (?:di divorzio|divorzile)|divorz[^.?]{0,40}assegno|\bex\b[^.?]{0,40}(?:convive|risposat|spos)[^.?]{0,50}assegno", r"spett|diritt|quand|quant|cos e|come si|fin[ei]|perd|convive|rispos"),
        [norma("Spetta a chi non ha mezzi adeguati e non può procurarseli per ragioni oggettive.",
               "l898:5", "quando quest'ultimo non ha mezzi adeguati o comunque non può procurarseli per ragioni oggettive"),
         norma("Il giudice guarda i redditi, il contributo dato alla famiglia e al patrimonio, le ragioni della decisione e quanto è durato "
               "il matrimonio.",
               "l898:5", "del contributo personale ed economico dato da ciascuno alla conduzione familiare",
               "l898:5", "anche in rapporto alla durata del matrimonio")],
        resto=(norma("L'assegno finisce se chi lo riceve si risposa.", "l898:5", "passa a nuove nozze"),),
        esclusi=r"revision|modific|ridur|aument|\d{1,2}/\d{1,2}/\d{4}|non (?:mi )?(?:paga|versa)",
        rimedio="domanda nel giudizio di divorzio",
        dati=("redditi e patrimonio di entrambi", "durata del matrimonio", "lavoro lasciato per la famiglia"),
        sinonimi=("assegno divorzile", "mantenimento dopo il divorzio"),
        situazioni=("mia moglie non ha mai lavorato", "la mia ex convive con un altro", "ho lasciato il lavoro per i figli")),
    generale(
        "fam_convivente_casa", _FAM, "convivente superstite e casa",
        (r"conviven|convive|compagn[oa]\b|coppia di fatto", r"\bcasa\b|abita|affitt|eredit", r"muore|mort[oaei]\b|decess|scompars|eredit"),
        [norma("Può restare nella casa del compagno per due anni, o per il tempo della convivenza se è durata di più, ma non oltre cinque "
               "anni.",
               "l76:1", "ha diritto di continuare ad abitare nella stessa per due anni o per un periodo pari alla convivenza se superiore "
                        "a due anni e comunque non oltre i cinque anni"),
         norma("Il convivente non è fra gli eredi per legge: per lasciargli qualcosa serve un testamento.",
               "cc:565", "l'eredità si devolve al coniuge, ai discendenti", "cc:565", "agli altri parenti e allo Stato")],
        resto=(norma("Se nella casa vivono figli minori o disabili del convivente, il periodo non può essere inferiore a tre anni.",
                     "l76:1", "per un periodo non inferiore a tre anni"),),
        esclusi=r"divorz|separa",
        dati=("durata della convivenza", "proprietario della casa", "testamento", "figli minori o disabili"),
        sinonimi=("coppia di fatto", "diritti del convivente"),
        situazioni=("il mio compagno è morto e i figli vogliono la casa", "convivevamo da dieci anni", "gli eredi mi vogliono mandare via")),
    generale(
        "fam_comunione_beni", _FAM, "comunione dei beni fra coniugi",
        (r"comunione (?:dei beni|legale)|separazione dei beni|regime patrimoniale",),
        [norma("È il regime normale del matrimonio, se non se ne sceglie un altro: ciò che si compra durante il matrimonio è di tutti e due, "
               "anche se compra uno solo.",
               "cc:159", "in mancanza di diversa convenzione stipulata a norma dell'articolo 162, è costituito dalla comunione dei beni",
               "cc:177", "gli acquisti compiuti dai due coniugi insieme o separatamente durante il matrimonio"),
         norma("Restano personali i beni che uno aveva già prima delle nozze e quelli ricevuti in donazione o in eredità.",
               "cc:179", "i beni di cui, prima del matrimonio, il coniuge era proprietario",
               "cc:179", "i beni acquisiti successivamente al matrimonio per effetto di donazione o successione")],
        resto=(norma("La separazione dei beni si può scegliere il giorno delle nozze o dopo, con un atto pubblico.",
                     "cc:162", "La scelta del regime di separazione può anche essere dichiarata nell'atto di celebrazione del matrimonio",
                     "cc:162", "Le convenzioni possono essere stipulate in ogni tempo"),),
        esclusi=r"pignor|creditor|\d{1,2}/\d{1,2}/\d{4}",
        dati=("data del matrimonio e regime scelto", "data e origine degli acquisti"),
        sinonimi=("regime patrimoniale", "beni comuni dei coniugi"),
        situazioni=("la casa comprata dopo il matrimonio di chi è", "ho ereditato una casa: è anche di mia moglie",
                    "vogliamo passare alla separazione dei beni")),
    generale(
        "fam_andare_via_di_casa", _FAM, "allontanamento dalla casa coniugale",
        (r"andat\w* (?:di|da) casa|(?:andar\w*|andat\w*|vado|esser\w*) via (?:di|da) casa|lasciar\w* (?:la )?casa|allontan\w*|abbandono del tetto|uscir\w* di casa",
         r"separa|coniug|marito|moglie|tetto"),
        [norma("Meglio non farlo senza un motivo serio: chi se ne va senza giusta causa e rifiuta di tornare perde il diritto "
               "all'assistenza dell'altro coniuge.",
               "cc:146", "è sospeso nei confronti del coniuge che, allontanatosi senza giusta causa dalla residenza familiare, rifiuta di "
                         "tornarvi"),
         norma("Dopo aver depositato la domanda di separazione invece può farlo: la domanda è già una giusta causa.",
               "cc:146", "costituisce giusta causa di allontanamento dalla residenza familiare")],
        resto=(norma("La coabitazione è uno dei doveri del matrimonio: violarla può pesare nella separazione, se è la causa della crisi.",
                     "cc:143", "alla coabitazione"),),
        esclusi=r"\d{1,2}/\d{1,2}/\d{4}|picchi|violen|ordine di protezion",
        dati=("motivo dell'allontanamento", "figli minori", "se la separazione è già stata depositata"),
        consigli=("se ci sono figli, concordare prima per iscritto con chi restano; se c'è violenza, mettersi subito al sicuro.",),
        sinonimi=("abbandono del tetto coniugale", "lasciare la casa coniugale"),
        situazioni=("non sopporto più mio marito: posso andarmene", "mia moglie è andata via di casa", "vado a vivere da mia madre")),
    generale(
        "fam_violenza_in_casa", _FAM, "violenza in famiglia",
        (r"picchi|mena\b|maltratt|violen(?:za|to|ta)|alza le mani|minacci",
         r"marito|moglie|compagn|conviven|famiglia|\bex\b|padre|madre|genitor|\bcasa\b"),
        [norma("Se c'è pericolo adesso, chiami subito il 112 e si metta al sicuro. I maltrattamenti in famiglia sono un reato, punito con la "
               "reclusione da tre a sette anni.",
               "cp:572", "maltratta una persona della famiglia o comunque convivente",
               "cp:572", "è punito con la reclusione da tre a sette anni"),
         norma("Il giudice può ordinare in tempi brevi a chi è violento di lasciare la casa e di non avvicinarsi.",
               "cpc:473bis70", "dispone l'allontanamento dalla casa familiare",
               "cpc:473bis70", "di non avvicinarsi ai luoghi abitualmente frequentati")],
        esclusi=r"\d{1,2}/\d{1,2}/\d{4}|accusat|denunciat|contratt|firmat|\bfigli\w* .{0,30}ha picchiat|compagn\w* di (?:scuola|classe|banco)",
        rimedio="denuncia e ordine di protezione",
        dati=("referti del pronto soccorso", "messaggi, foto e testimoni", "figli presenti"),
        consigli=("conservare i referti e fotografare le lesioni; è attivo anche il numero 1522 contro la violenza e lo stalking.",),
        sinonimi=("maltrattamenti in famiglia", "marito violento"),
        situazioni=("mio marito mi picchia", "il mio compagno mi minaccia", "ho paura di tornare a casa")),
    generale(
        "fam_consensuale_o_giudiziale", _FAM, "separazione consensuale e separazione giudiziale",
        (r"consensual", r"giudizial|differen|cos e|cambia|come (?:si|funziona)|convien|meglio"),
        [norma("Consensuale: siete d'accordo su figli, casa e soldi e presentate insieme un solo ricorso, firmato da tutti e due.",
               "cpc:473bis51", "La domanda congiunta", "cpc:473bis51", "Il ricorso è sottoscritto anche dalle parti"),
         norma("Giudiziale: la chiede uno solo, quando la convivenza è diventata intollerabile, e su ciò che non è concordato decide il "
               "giudice.",
               "cc:151", "tali da rendere intollerabile la prosecuzione della convivenza")],
        resto=(norma("Nella giudiziale si può chiedere l'addebito, cioè che il giudice dica di chi è la colpa della crisi.",
                     "cc:151", "dichiara, ove ne ricorrano le circostanze"),),
        esclusi=r"\d{1,2}/\d{1,2}/\d{4}|omolog",
        rimedio="ricorso congiunto se c'è accordo; altrimenti ricorso di uno solo",
        dati=("punti già concordati", "figli e redditi", "casa e mutuo"),
        sinonimi=("separazione di comune accordo", "separazione con causa"),
        situazioni=("ci separiamo d'accordo", "mia moglie non vuole la separazione", "conviene accordarsi")),
)
