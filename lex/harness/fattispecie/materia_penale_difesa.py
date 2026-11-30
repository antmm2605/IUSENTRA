"""Penale dal lato dell'indagato o dell'imputato: oblazione, particolare tenuità del fatto, estinzione per condotte
riparatorie, difesa della persona querelata, opposizione al decreto penale di condanna.

Base normativa (testo vigente letto nella biblioteca di consultazione, codici_leggi.sqlite, edizione del 21/11/2026, il
29/11/2026): artt. 124, 131-bis, 155, 162, 162-bis, 162-ter c.p.; artt. 369, 415-bis, 461 c.p.p. Messa alla prova,
patteggiamento e giudizio abbreviato sono in materia_penale.py.
"""
from __future__ import annotations

from .schede import R, Scheda, p

OBLAZIONE = Scheda(
    regola="pen_oblazione", materia="penale", nome="oblazione nelle contravvenzioni",
    segnali=(r"oblazion|162-?bis|contravvenzion\w*[^.]{0,80}(?:pag|estingu|chiuder)|(?:pag|vers)\w*[^.]{0,40}(?:ammenda|"
             r"una somma)[^.]{0,60}(?:estingu|chiuder|cancell|evitare il processo)",),
    esclusi=(r"verbale|codice della strada|autovelox|multa stradale|prefett",), punteggio=6,
    capito="Indagato o imputato di una contravvenzione che vuole estinguere il reato pagando una somma.",
    rimedio="domanda di oblazione prima dell'apertura del dibattimento o del decreto di condanna, con il pagamento della somma",
    conclusione=[
        p("Nelle contravvenzioni punite con la sola ammenda il contravventore è ammesso a pagare, prima dell'apertura del "
          "dibattimento o prima del decreto di condanna, la terza parte del massimo della pena oltre le spese del "
          "procedimento; il pagamento estingue il reato.",
          R("cp:162", "prima dell'apertura del dibattimento, ovvero prima del decreto di condanna"),
          R("cp:162", "alla terza parte del massimo della pena"), R("cp:162", "Il pagamento estingue il reato")),
        p("Se la pena è alternativa (arresto o ammenda) può essere ammesso a pagare la metà del massimo dell'ammenda, da "
          "depositare con la domanda. L'oblazione non è ammessa nei casi di recidiva reiterata, abitualità o "
          "professionalità, né se restano conseguenze dannose o pericolose eliminabili dal contravventore; il giudice può "
          "respingerla per la gravità del fatto.",
          R("cp:162bis", "alla meta' del massimo dell'ammenda"),
          R("cp:162bis", "conseguenze dannose o pericolose del reato eliminabili da parte del contravventore"),
          R("cp:162bis", "avuto riguardo alla gravita' del fatto")),
        p("La domanda respinta può essere riproposta sino all'inizio della discussione finale del dibattimento di primo grado.",
          R("cp:162bis", "sino all'inizio della discussione finale del dibattimento di primo grado")),
    ],
    dati=["contravvenzione contestata e pena prevista (sola ammenda o pena alternativa)", "precedenti", "fase del procedimento",
          "conseguenze del reato ancora da eliminare"],
)

TENUITA = Scheda(
    regola="pen_tenuita", materia="penale", nome="particolare tenuità del fatto",
    segnali=(r"tenuit|131-?bis|(?:fatto|danno|cosa|furto|valore)[^.]{0,30}(?:da poco|di poco conto|irrisori|minim|lievissim|"
             r"banal|insignificant)|(?:pochi|qualche) euro[^.]{0,60}(?:processo|denunciat|accusat|indagat|imputat|reato)",),
    alcuni=(r"processo|denunciat|accusat|indagat|imputat|reato|penal|procura|carabinier|polizia|querelat|pm\b",),
    punteggio=5,
    capito="Indagato o imputato di un fatto di minima offensività che chiede se può non essere punito.",
    rimedio="richiesta di archiviazione o di proscioglimento per particolare tenuità del fatto",
    conclusione=[
        p("Nei reati con pena detentiva non superiore nel minimo a due anni, o con pena pecuniaria, la punibilità è esclusa "
          "quando, per le modalità della condotta e l'esiguità del danno o del pericolo, valutate anche considerando la "
          "condotta successiva al reato, l'offesa è di particolare tenuità e il comportamento non è abituale.",
          R("cp:131bis", "non superiore nel minimo a due anni"),
          R("cp:131bis", "anche in considerazione della condotta susseguente al reato"),
          R("cp:131bis", "il comportamento risulta non abituale")),
        p("Non si applica, fra l'altro, se l'autore ha agito per motivi abietti o futili o con crudeltà, se ha approfittato "
          "della minorata difesa della vittima, per i delitti che la norma elenca espressamente, e quando il comportamento è "
          "abituale (anche per più reati della stessa indole).",
          R("cp:131bis", "motivi abietti o futili"), R("cp:131bis", "condizioni di minorata difesa della vittima"),
          R("cp:131bis", "piu' reati della stessa indole")),
    ],
    dati=["reato contestato e pena minima", "valore del danno", "condotta dopo il fatto (restituzione, risarcimento)",
          "precedenti della stessa indole"],
)

CONDOTTE_RIPARATORIE = Scheda(
    regola="pen_condotte_riparatorie", materia="penale", nome="estinzione del reato per condotte riparatorie",
    segnali=(r"162-?ter|condott\w* riparator|(?:risarc|ripag|rimbors|restitu|pag)\w*[^.]{0,60}(?:vittima|persona offesa|danno|"
             r"querelante|chi mi ha denunciat|chi mi ha querelat)[^.]{0,80}(?:chiud|estingu|cadere|evitare il processo|"
             r"finisc|si ferm)",),
    alcuni=(r"processo|denunciat|accusat|indagat|imputat|reato|penal|querel|pm\b|udienza",), punteggio=5,
    capito="Imputato di un reato procedibile a querela che vuole riparare il danno per estinguere il reato.",
    rimedio="riparazione integrale del danno (restituzioni o risarcimento) entro l'apertura del dibattimento di primo grado",
    conclusione=[
        p("Nei reati procedibili a querela soggetta a remissione il giudice dichiara estinto il reato, sentite le parti e la "
          "persona offesa, se l'imputato ha riparato interamente il danno, con le restituzioni o il risarcimento, entro "
          "l'apertura del dibattimento di primo grado e ha eliminato, ove possibile, le conseguenze dannose o pericolose.",
          R("cp:162ter", "Nei casi di procedibilita' a querela soggetta a remissione"),
          R("cp:162ter", "entro il termine massimo della dichiarazione di apertura del dibattimento di primo grado")),
        p("Il risarcimento può essere riconosciuto anche con un'offerta reale non accettata dalla persona offesa, se il giudice "
          "ne riconosce la congruità; chi dimostra di non aver potuto pagare in tempo per fatto non suo può chiedere un "
          "termine ulteriore non superiore a sei mesi, anche per pagare a rate.",
          R("cp:162ter", "offerta reale"), R("cp:162ter", "non superiore a sei mesi")),
        p("Non si applica agli atti persecutori.",
          R("cp:162ter", "non si applicano nei casi di cui all'articolo 612-bis")),
    ],
    dati=["reato e procedibilità a querela", "danno e somma offerta", "fase del procedimento", "posizione della persona offesa"],
)

DIFESA_QUERELATO = Scheda(
    regola="pen_difesa_querelato", materia="penale", nome="difesa della persona querelata",
    segnali=(r"(?:mi|ci|lo|la|li|gli) (?:ha|hanno) (?:querelat|denunciat)|(?:sono|siamo|e) stat\w* (?:querelat|denunciat)|"
             r"querela contro di (?:me|noi|lui|lei)|(?:ricevut|notificat|arrivat)\w*[^.]{0,30}(?:querela|informazione di "
             r"garanzia|avviso di garanzia|avviso (?:della |di )?conclusione)|\bquerelat[oa]\b",),
    esclusi=(r"decreto penale|ho querelato|abbiamo querelato",), punteggio=4,
    capito="Persona querelata o denunciata che chiede come difendersi.",
    rimedio="nomina del difensore, esame degli atti, verifica della tempestività della querela e delle cause di estinzione",
    conclusione=[
        p("Il diritto di querela si esercita entro tre mesi dal giorno della notizia del fatto: la tempestività della querela "
          "è da verificare per prima.", R("cp:124", "decorsi tre mesi dal giorno della notizia del fatto")),
        p("Con l'informazione di garanzia il pubblico ministero indica il fatto, le norme che si assumono violate e invita a "
          "nominare un difensore di fiducia; con l'avviso di conclusione delle indagini l'indagato e il difensore possono "
          "prendere visione degli atti ed estrarne copia.",
          R("cpp:369", "a esercitare la facolta' di nominare un difensore di fiducia"),
          R("cpp:415bis", "hanno facolta' di prenderne visione ed estrarne copia")),
        p("Se il querelante rimette la querela, la remissione non produce effetto se il querelato la ricusa, anche "
          "tacitamente.", R("cp:155", "La remissione non produce effetto, se il querelato l'ha espressamente o tacitamente ricusata")),
        p("Nei reati procedibili a querela soggetta a remissione, la riparazione integrale del danno entro l'apertura del "
          "dibattimento di primo grado estingue il reato.",
          R("cp:162ter", "Nei casi di procedibilita' a querela soggetta a remissione")),
    ],
    dati=["reato contestato e data del fatto", "data della querela e della notizia del fatto", "atti ricevuti",
          "posizione della persona offesa"],
)

OPPOSIZIONE_DECRETO_PENALE = Scheda(
    regola="pen_opposizione_decreto_penale", materia="penale", nome="opposizione al decreto penale di condanna",
    segnali=(r"decreto penale|461 c\.?\s?p\.?\s?p|(?:condann|multa)\w*[^.]{0,40}senza (?:processo|udienza|essere sentit)",),
    punteggio=7,
    capito="Imputato a cui è stato notificato un decreto penale di condanna.",
    rimedio="opposizione nella cancelleria del giudice entro quindici giorni dalla notificazione del decreto",
    conclusione=[
        p("Contro il decreto penale di condanna l'imputato può proporre opposizione entro quindici giorni dalla notificazione, "
          "nella cancelleria del giudice per le indagini preliminari che lo ha emesso o del tribunale o del giudice di pace "
          "del luogo in cui si trova.", R("cpp:461", "Nel termine di quindici giorni dalla notificazione del decreto")),
        p("L'opposizione indica, a pena di inammissibilità, gli estremi, la data e il giudice del decreto; con l'opposizione "
          "si può chiedere il giudizio immediato, il giudizio abbreviato o l'applicazione della pena.",
          R("cpp:461", "a pena di inammissibilita', gli estremi del decreto di condanna"),
          R("cpp:461", "il giudizio immediato ovvero il giudizio abbreviato o l'applicazione della pena")),
        p("Senza opposizione, o se è inammissibile, il giudice ne ordina l'esecuzione.",
          R("cpp:461", "il giudice che ha emesso il decreto di condanna ne ordina l'esecuzione")),
    ],
    dati=["decreto: estremi, data e giudice", "data della notificazione", "rito da chiedere"],
)

SCHEDE = (OBLAZIONE, TENUITA, CONDOTTE_RIPARATORIE, DIFESA_QUERELATO, OPPOSIZIONE_DECRETO_PENALE)
