"""Domande di base su lavoro, contratti, eredità e penale, dette in generale (terzo giro di prove a voce del 26/12/2026).

Base normativa (testo vigente): art. 155 c.p.c.; artt. 1, 2, 3 l. 742/1969; artt. 570, 572, 582, 583, 1325, 1350, 1965, 1969, 1970, 1971, 2109, 2118, 2119 c.c.; artt. 1, 2, 3
l. 604/1966; art. 7 l. 300/1970; art. 10 d.lgs. 66/2003; art. 186 cod. strada; artt. 247, 250, 251, 333, 336, 352 c.p.p.;
artt. 120, 124 c.p. Come in materia_domande_frequenti, si risponde subito con la norma invece di far scegliere uno strumento.
"""
from __future__ import annotations

from .schede import R, Scheda, p

_REDAZIONE = r"\bprepar|\bredig|\bscriv|\bbozza"
_CHIEDE = r"\bposso\b|\bpuo\b|\bpossiamo\b|si puo|come (?:si|faccio|posso)|quando|devo|serve|quanto preavviso"

LICENZIARE = Scheda(
    regola="lav_licenziare_dipendente", materia="lavoro", nome="licenziamento visto dal datore di lavoro",
    segnali=(r"\blicenziar[el]\w*|\blicenzio\b", _CHIEDE, r"dipendent|lavorator|operai|impiegat|preavviso|giusta causa"),
    esclusi=(_REDAZIONE, r"malatti|malat[oa]|comporto|infortun|gravidanz|matern|collettiv|dirigent|colf|badant|apprendist|"
                         r"\bimpugn|sono stat\w* licenziat|mi hanno licenziat|\d{1,2}/\d{1,2}/\d{4}"),
    punteggio=12,
    capito="Datore di lavoro che vuole sapere se e come può licenziare un dipendente.",
    rimedio="licenziamento per giusta causa o per giustificato motivo, sempre scritto e motivato",
    conclusione=[
        p("Senza preavviso si può licenziare solo per giusta causa, cioè per un fatto così grave da non permettere di continuare "
          "nemmeno per poco.",
          R("cc:2119", "qualora si verifichi una causa che non consenta la prosecuzione, anche provvisoria, del rapporto")),
        p("Negli altri casi serve un giustificato motivo, con il preavviso: un notevole inadempimento del dipendente oppure ragioni "
          "dell'azienda.",
          R("l604:1", "non può avvenire che per giusta causa ai sensi dell'articolo 2119 del Codice civile o per giustificato motivo"),
          R("l604:3", "un notevole inadempimento degli obblighi contrattuali del prestatore di lavoro ovvero da ragioni inerenti "
                      "all'attivita' produttiva")),
    ],
    inquadramento=[
        p("Il licenziamento va comunicato per iscritto e con i motivi, altrimenti è inefficace.",
          R("l604:2", "deve comunicare per iscritto il licenziamento"), R("l604:2", "è inefficace")),
        p("Se il motivo è un comportamento del dipendente, prima bisogna contestargli il fatto e sentirlo a sua difesa.",
          R("l300:7", "senza avergli preventivamente contestato l'addebito e senza averlo sentito a sua difesa")),
    ],
    dati=["motivo del licenziamento", "anzianità e contratto collettivo", "numero dei dipendenti", "contestazioni già fatte"],
    sinonimi=("licenziare un dipendente", "licenziamento senza preavviso"),
    situazioni=("vorrei mandare via un dipendente", "il dipendente ruba in cassa: posso licenziarlo subito",
                "come faccio a licenziare per crisi dell'azienda"),
)

CONTRATTO_VERBALE = Scheda(
    regola="con_forma_verbale", materia="contratti", nome="validità del contratto fatto a voce",
    segnali=(r"contratt|accord|vendit|prestit", r"\bverbal[ei]\b|\ba voce\b|\bnon scritt|senza (?:scrittura|contratto scritto)|"
                                               r"stretta di mano|solo a parole"),
    esclusi=(_REDAZIONE, r"verbale (?:di|del|della)|assemblea|polizia|vigili|multa|locazion|affitt|\blavor"),
    punteggio=12,
    capito="Chi chiede se un contratto concluso a voce vale.",
    rimedio="il contratto vale se la legge non chiede la forma scritta; il punto è provarlo",
    conclusione=[
        p("Di regola sì: il contratto vale con l'accordo delle parti, e la forma scritta serve solo quando la legge la impone.",
          R("cc:1325", "l'accordo delle parti"),
          R("cc:1325", "la forma, quando risulta che e' prescritta dalla legge sotto pena di nullita'")),
        p("Per vendere una casa o un terreno, o per affittarli oltre i nove anni, serve lo scritto: senza, il contratto è nullo.",
          R("cc:1350", "sotto pena di nullita': 1) i contratti che trasferiscono la proprieta' di beni immobili"),
          R("cc:1350", "i contratti di locazione di beni immobili per una durata superiore a nove anni")),
    ],
    dati=["oggetto e valore dell'accordo", "messaggi, bonifici e testimoni che lo provano", "che cosa è già stato eseguito"],
    sinonimi=("contratto a voce", "accordo verbale", "contratto non scritto"),
    situazioni=("ci siamo accordati a voce e ora nega tutto", "ho prestato soldi senza scrivere niente",
                "abbiamo solo una stretta di mano"),
)

FERIE = Scheda(
    regola="lav_ferie", materia="lavoro", nome="ferie del lavoratore",
    segnali=(r"\bferie\b", r"quant|spett|diritto|perd|scad|godut|monetizz|pagat|pagar|decide|rifiut|nega"),
    esclusi=(_REDAZIONE, r"sospensione feriale|giudiziari|monitori|ingiuntiv|docent[ei]\b|personale ata", r"\d{1,2}/\d{1,2}/\d{4}"),
    punteggio=12,
    capito="Quante ferie spettano a un lavoratore e quando si possono usare.",
    rimedio="richiesta delle ferie al datore; indennità solo alla fine del rapporto",
    conclusione=[
        p("Spettano almeno quattro settimane di ferie pagate all'anno; il contratto collettivo può darne di più.",
          R("dlgs66:10", "ha diritto ad un periodo annuale di ferie retribuite non inferiore a quattro settimane")),
        p("Due settimane si godono nell'anno in cui maturano, le altre due nei diciotto mesi successivi.",
          R("dlgs66:10", "va goduto per almeno due settimane, consecutive in caso di richiesta del lavoratore, nel corso dell'anno di "
                         "maturazione"),
          R("dlgs66:10", "nei 18 mesi successivi al termine dell'anno di maturazione")),
    ],
    inquadramento=[
        p("Le quattro settimane minime non si possono pagare al posto del riposo, salvo quando il rapporto finisce.",
          R("dlgs66:10", "non può essere sostituito dalla relativa indennità per ferie non godute, salvo il caso di risoluzione del "
                         "rapporto di lavoro")),
        p("Il periodo lo stabilisce il datore, tenendo conto delle esigenze dell'impresa e degli interessi del lavoratore.",
          R("cc:2109", "nel tempo che l'imprenditore stabilisce, tenuto conto delle esigenze dell'impresa e degli interessi del "
                       "prestatore di lavoro")),
    ],
    dati=["contratto collettivo", "ferie maturate e godute in busta paga", "se il rapporto è finito"],
    sinonimi=("giorni di ferie", "ferie non godute", "ferie arretrate"),
    situazioni=("il capo non mi dà le ferie", "ho ferie di due anni fa: le perdo", "quante settimane di ferie ho"),
)

GUIDA_IN_EBBREZZA = Scheda(
    regola="pen_guida_ebbrezza", materia="penale", nome="guida in stato di ebbrezza",
    segnali=(r"ubriac|ebbrezza|\balcol|etilometr|\balcool",
             r"\bguid|patente|etilometr|\bauto\b|macchina|volante|tasso"),
    esclusi=(_REDAZIONE, r"decreto penale|dipendent|licenzi|messa alla prova|lavori di pubblica utilita"),
    punteggio=12,
    capito="Che cosa rischia chi guida dopo avere bevuto.",
    rimedio="difesa sul verbale e sull'accertamento; il processo penale comincia sopra 0,8 grammi per litro",
    conclusione=[
        p("Dipende dal tasso: fra 0,5 e 0,8 grammi per litro c'è una sanzione da 543 a 2.170 euro e la patente sospesa da tre a sei "
          "mesi.",
          R("dlgs285:186", "da € 543 a € 2.170"), R("dlgs285:186", "superiore a 0,5 e non superiore a 0,8 grammi per litro"),
          R("dlgs285:186", "sospensione della patente di guida da tre a sei mesi")),
        p("Sopra 0,8 è reato: ammenda, arresto fino a sei mesi e patente sospesa fino a un anno. Sopra 1,5 l'arresto va da sei mesi a "
          "un anno, la patente è sospesa fino a due anni e il veicolo, se è suo, viene confiscato.",
          R("dlgs285:186", "con l'ammenda da euro 800 a euro 3.200 e l'arresto fino a sei mesi"),
          R("dlgs285:186", "sospensione della patente di guida da sei mesi ad un anno"),
          R("dlgs285:186", "con l'ammenda da euro 1.500 a euro 6.000, l'arresto da sei mesi ad un anno"),
          R("dlgs285:186", "sospensione della patente di guida da uno a due anni"),
          R("dlgs285:186", "e' sempre disposta la confisca del veicolo con il quale e' stato commesso il reato, salvo che il veicolo "
                           "stesso appartenga a persona estranea al reato")),
    ],
    inquadramento=[p("Se chi è in stato di ebbrezza provoca un incidente, le sanzioni raddoppiano.",
                     R("dlgs285:186", "provoca un incidente stradale, le sanzioni di cui al comma 2 del presente articolo e al comma 3 "
                                      "dell'articolo 186-bis sono raddoppiate"))],
    dati=["tasso rilevato nelle due misurazioni", "verbale e scontrini dell'etilometro", "se c'è stato un incidente",
          "età e anni di patente", "precedenti nel biennio"],
    lato="passivo",
    sinonimi=("guida ubriaco", "tasso alcolemico", "alcoltest positivo"),
    situazioni=("mi hanno fermato e l'etilometro era positivo", "ho bevuto e mi hanno ritirato la patente",
                "cosa rischio con 1,2 di tasso"),
)

PERQUISIZIONE = Scheda(
    regola="pen_perquisizione", materia="penale", nome="perquisizione in casa",
    segnali=(r"perquis",),
    alcuni=(r"\bcasa\b|abitazion|domicilio|polizia|carabinier|mandato|decreto|\bposso\b|\bpuo\b|possono|diritt|senza|\borari",),
    esclusi=(_REDAZIONE, r"riesame|dissequestr|fiscal|guardia di finanza|sequestrat"),
    punteggio=12,
    capito="Quando la polizia può perquisire una casa e con quali garanzie.",
    rimedio="assistenza immediata del difensore e controllo del decreto e della convalida",
    conclusione=[
        p("Di regola serve un decreto dell'autorità giudiziaria, e una copia va consegnata a chi è in casa.",
          R("cpp:250", "copia del decreto di perquisizione locale e' consegnata all'imputato, se presente, e a chi abbia l'attuale "
                       "disponibilita' del luogo")),
        p("Senza decreto la polizia può perquisire solo nella flagranza del reato, o in caso di evasione, se ha un motivo fondato di "
          "trovare cose o tracce del reato che possono sparire.",
          R("cpp:352", "Nella flagranza del reato o nel caso di evasione, gli ufficiali di polizia giudiziaria procedono a "
                       "perquisizione personale o locale"),
          R("cpp:352", "che possono essere cancellate o disperse")),
    ],
    inquadramento=[
        p("In casa non si può cominciare prima delle sette né dopo le venti, salvo i casi urgenti.",
          R("cpp:251", "non puo' essere iniziata prima delle ore sette e dopo le ore venti"),
          R("cpp:251", "Tuttavia nei casi urgenti")),
        p("Chi è presente può farsi assistere da una persona di fiducia, se è subito reperibile.",
          R("cpp:250", "farsi rappresentare o assistere da persona di fiducia, purche' questa sia prontamente reperibile")),
    ],
    dati=["decreto e verbale di perquisizione", "ora di inizio", "cose sequestrate", "chi era presente"],
    dubbi=["Leggi speciali su armi e stupefacenti prevedono altre perquisizioni senza decreto: vanno controllate sul verbale."],
    sinonimi=("perquisizione domiciliare", "perquisizione senza mandato"),
    situazioni=("sono venuti a perquisirmi casa", "i carabinieri vogliono entrare senza un decreto",
                "possono perquisire di notte"),
)

IMPUGNARE_UNA_TRANSAZIONE = Scheda(
    regola="con_impugnare_transazione", materia="contratti", nome="impugnazione di una transazione",
    segnali=(r"transazion|accordo transattivo", r"impugn|annull|\bnull[ao]\b|ripensa|tornare indietro|contest|sciogl"),
    esclusi=(_REDAZIONE, r"\blavor|sindacal|bancari|carta di credito|bonific|concordat|fiscal"),
    punteggio=12,
    capito="Chi ha firmato una transazione e vuole contestarla.",
    rimedio="azione di annullamento o di nullità, solo nei casi previsti",
    conclusione=[
        p("Solo in pochi casi: chi ha firmato non può contestarla per un errore di diritto sui punti discussi, né perché ha avuto "
          "troppo poco.",
          R("cc:1969", "La transazione non puo' essere annullata per errore di diritto relativo alle questioni che sono state oggetto "
                       "di controversia"),
          R("cc:1970", "La transazione non può essere impugnata per causa di lesione")),
        p("Si può invece far annullare se l'altra parte sapeva che la sua pretesa era infondata, ed è nulla se riguarda un contratto "
          "illecito.",
          R("cc:1971", "Se una delle parti era consapevole della temerarietà della sua pretesa, l'altra può chiedere l'annullamento"),
          R("cc:1972", "E' nulla la transazione relativa a un contratto illecito")),
    ],
    dati=["testo della transazione e data", "che cosa era in discussione", "documenti scoperti dopo la firma"],
    sinonimi=("annullare una transazione", "contestare un accordo transattivo"),
    situazioni=("ho firmato un accordo e mi sono pentito", "ho scoperto che non mi dovevano niente dopo la transazione",
                "l'accordo che ho firmato era svantaggioso"),
)

QUERELA_O_DENUNCIA = Scheda(
    regola="pen_querela_o_denuncia", materia="penale", nome="differenza fra querela e denuncia",
    segnali=(r"\bquerela", r"\bdenunc", r"differen|distin|cosa cambia|che cambia|meglio|convien|\bo\b"),
    esclusi=(_REDAZIONE, r"mi hanno|contro di me|querelat|remission|ritir|\d{1,2}/\d{1,2}/\d{4}"),
    punteggio=12,
    capito="Differenza fra denuncia e querela, chiesta in generale.",
    rimedio="querela della persona offesa nei tre mesi, se il reato la richiede; denuncia negli altri casi",
    conclusione=[
        p("La denuncia la può fare chiunque abbia notizia di un reato perseguibile d'ufficio. La querela la fa solo la persona offesa, "
          "e serve per i reati che si perseguono soltanto se lei lo chiede.",
          R("cpp:333", "Ogni persona che ha notizia di un reato perseguibile di ufficio puo' farne denuncia"),
          R("cp:120", "Ogni persona offesa da un reato per cui non debba procedersi d'ufficio o dietro richiesta o istanza ha diritto "
                      "di querela")),
        p("La querela ha un termine: di regola tre mesi da quando si è saputo del fatto.",
          R("cp:124", "tre mesi dal giorno della notizia del fatto che costituisce il reato")),
    ],
    inquadramento=[p("Nella querela si deve dire chiaramente che si vuole il processo per quel fatto.",
                     R("cpp:336", "si manifesta la volonta' che si proceda in ordine a un fatto previsto dalla legge come reato"))],
    dati=["fatto e data in cui si è saputo", "chi è la persona offesa", "prove e testimoni"],
    sinonimi=("differenza tra querela e denuncia", "denuncia o querela"),
    situazioni=("devo fare denuncia o querela", "vorrei denunciare una persona: che cosa mi conviene",
                "i carabinieri mi chiedono se voglio querelare"),
)

EREDITA_SENZA_FIGLI = Scheda(
    regola="suc_senza_figli", materia="successioni", nome="eredità di chi non ha figli",
    segnali=(r"eredit|\bered[ei]\b|\bmort[oaei]\b|muore|defunt|successione|testament",
             r"(?:senza|non (?:ci sono|ha|aveva|c erano|abbiamo|ho)) (?:mai avuto )?(?:i |dei )?figli",
             r"eredita|\bquot|spett|\bchi\b|\bva\b|divid|prend|tocca"),
    esclusi=(_REDAZIONE, r"debit|rinunc|donat|donazion|lesion|pretermess|pensione|reversibil"),
    punteggio=12,
    capito="A chi va l'eredità quando il defunto non aveva figli e non c'è un testamento.",
    rimedio="successione legittima; con un testamento vanno controllate le quote riservate",
    conclusione=[
        p("Se c'è il coniuge e ci sono anche genitori, fratelli o sorelle del defunto, al coniuge vanno due terzi e il resto a loro; se "
          "non ci sono, il coniuge prende tutto.",
          R("cc:582", "Al coniuge sono devoluti i due terzi dell'eredita'"),
          R("cc:583", "In mancanza di figli ((...)) , di ascendenti, di fratelli o sorelle, al coniuge si devolve tutta l'eredita'")),
        p("Senza coniuge ereditano i genitori e i fratelli; se non ci sono, i parenti più vicini.",
          R("cc:571", "Se coi genitori o con uno soltanto di essi concorrono fratelli e sorelle germani del defunto"),
          R("cc:570", "succedono i fratelli e le sorelle in parti uguali"),
          R("cc:572", "la successione si apre a favore del parente o dei parenti prossimi")),
    ],
    dati=["se c'è un testamento", "se il defunto era sposato, separato o divorziato", "genitori, fratelli e nipoti viventi"],
    sinonimi=("eredità senza figli", "successione fra fratelli"),
    situazioni=("mio zio è morto senza figli", "non abbiamo figli: a chi va la casa", "è morto mio fratello che non era sposato"),
)

SOSPENSIONE_FERIALE = Scheda(
    regola="proc_sospensione_feriale", materia="processo", nome="sospensione feriale dei termini",
    segnali=(r"\bagosto\b|\bferial[ei]\b|sospensione estiva",
             r"termin[ei]\b|sospes|sospension|scadon|decorr|si contano|corron"),
    esclusi=(_REDAZIONE, r"\d{1,2}/\d{1,2}/\d{4}|\b(?:ho|abbiamo|quali|che) (?:scadenz|termin|impegn|udienz)\w*|\bferie\b"),
    punteggio=12,
    capito="Se in agosto i termini processuali si fermano.",
    rimedio="sospensione dal 1° al 31 agosto, con le eccezioni di legge",
    conclusione=[
        p("Sì, i termini processuali sono sospesi dal 1° al 31 agosto e riprendono a settembre; se il termine dovrebbe cominciare in "
          "agosto, comincia alla fine del periodo.",
          R("l742:1", "e' sospeso di diritto dal 1° al 31 agosto di ciascun anno"),
          R("l742:1", "l'inizio stesso e' differito alla fine di detto periodo")),
        p("Non vale per tutti: le cause di lavoro e previdenza e quelle urgenti, come cautelari, sfratti, alimenti e opposizioni "
          "all'esecuzione, vanno avanti.",
          R("l742:3", "l'articolo 1 non si applica alle cause ed ai procedimenti indicati nell'articolo 92 dell'ordinamento giudiziario"),
          R("l742:3", "alle controversie previste dagli articoli 429 e 459 del codice di procedura civile")),
    ],
    inquadramento=[p("Nel penale la sospensione non opera per gli imputati in custodia cautelare che vi rinunciano.",
                     R("l742:2", "non opera nei procedimenti relativi ad imputati in stato di custodia cautelare, qualora essi o i loro "
                                 "difensori rinunzino alla sospensione dei termini"))],
    dati=["tipo di processo", "data da cui parte il termine", "se il termine è processuale o sostanziale"],
    dubbi=["La sospensione riguarda i termini processuali, non la prescrizione e gli altri termini di diritto sostanziale: per ogni "
           "scadenza va verificata la natura del termine."],
    sinonimi=("termini sospesi ad agosto", "periodo feriale"),
    situazioni=("un termine scade ad agosto: che succede", "posso depositare a settembre", "l'appello scade il 10 agosto"),
)

COMPUTO_DEI_TERMINI = Scheda(
    regola="proc_computo_termini", materia="processo", nome="come si contano i termini",
    segnali=(r"termin[ei]\b|scad|\bgiorni\b", r"\bdomenica\b|\bsabato\b|festiv|giorno iniziale|si (?:calcola|conta|contano|calcolano)"),
    esclusi=(_REDAZIONE, r"\d{1,2}/\d{1,2}/\d{4}|\b(?:ho|abbiamo|quali|che) (?:scadenz|termin|impegn|udienz)\w*|\brg\b|contributo|"
                         r"agosto|ferial|interess|\bferie\b"),
    alcuni=(r"\bse\b|\bcome\b|cad[eo]|scade di|cosa succede|che succede",),
    punteggio=12,
    capito="Come si contano i giorni di un termine processuale e che cosa succede se scade in un giorno festivo.",
    rimedio="calcolo dell'art. 155 c.p.c.",
    conclusione=[
        p("Se l'ultimo giorno è festivo, la scadenza passa al primo giorno non festivo; per gli atti fuori udienza lo stesso vale per il "
          "sabato.",
          R("cpc:155", "Se il giorno di scadenza e' festivo, la scadenza e' prorogata di diritto al primo giorno seguente non festivo"),
          R("cpc:155", "che scadono nella giornata del sabato")),
        p("Il giorno da cui si parte non si conta; i festivi in mezzo invece si contano.",
          R("cpc:155", "si escludono il giorno o l'ora iniziali"), R("cpc:155", "I giorni festivi si computano nel termine")),
    ],
    inquadramento=[p("I termini a mesi o ad anni si contano secondo il calendario comune.",
                     R("cpc:155", "Per il computo dei termini a mesi o ad anni, si osserva il calendario comune"))],
    dati=["data da cui parte il termine", "durata del termine", "tipo di atto e di processo"],
    dubbi=["Nei termini che si contano all'indietro, come i giorni prima dell'udienza, la regola del festivo porta ad anticipare: il "
           "caso va controllato."],
    sinonimi=("calcolo dei termini", "termine che scade di domenica"),
    situazioni=("il termine scade di sabato", "si conta il giorno della notifica", "l'ultimo giorno è Natale"),
)

SCHEDE = (SOSPENSIONE_FERIALE, COMPUTO_DEI_TERMINI, LICENZIARE, CONTRATTO_VERBALE, FERIE, GUIDA_IN_EBBREZZA, PERQUISIZIONE, IMPUGNARE_UNA_TRANSAZIONE, QUERELA_O_DENUNCIA,
          EREDITA_SENZA_FIGLI)
