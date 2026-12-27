"""Domande pratiche che un cliente o un avvocato fa a voce, dette in generale (prove del 26/12/2026).

Stipendio e pensione pignorabili, spese di causa, patrocinio a spese dello Stato, arresto, prescrizione dei reati, multa non
pagata, danni da animali, incidente, mantenimento non versato, testamento falso, telefonata registrata. Lex risponde subito
con la norma vigente (materia_domande_frequenti spiega perché).

Base normativa (testo vigente): artt. 91, 92, 545, 473-bis.36, 473-bis.37 c.p.c.; artt. 74, 76, 79, 92 d.P.R. 115/2002; art.
72-ter d.P.R. 602/1973; artt. 386,
390, 391 c.p.p.; artt. 157, 158, 161, 161-bis, 570-bis, 617 c.p.; artt. 202, 203 cod. strada; artt. 602, 606, 2052, 2712, 2947
c.c.; art. 145 d.lgs. 209/2005; artt. 19, 21, 47 d.lgs. 546/1992; artt. 19, 50 d.P.R. 602/1973.
Sentenze lette negli archivi dello studio: Cass. 23612/2024 e 32827/2021 (che riportano Cass. S.U. 12307/2015); Cass. pen.
21992/2023 (che riporta Cass. pen. S.U. 36747/2003).
"""
from __future__ import annotations

from .schede import R, Scheda, p

_REDAZIONE = r"\bprepar|\bredig|\bscriv|\bbozza"

LIMITI_DEL_PIGNORAMENTO = Scheda(
    regola="es_limiti_pignoramento", materia="esecuzione forzata", nome="limiti al pignoramento dello stipendio",
    segnali=(r"pignor", r"stipendi|salari|\bconto\b|\btfr\b",
             r"quanto|quanta|si puo|\bpuo\b|possono|\blimit|fino a|\bquinto\b|impignorabil|che parte"),
    esclusi=(_REDAZIONE, r"opposizion|pension|debitor|dichiarazione del terzo|notificat|come (?:si )?(?:pignor|faccio|procedo)|bloccare"),
    # Il doppio della regola generale sul pignoramento presso terzi (6): segnale forte, senza far scegliere.
    punteggio=12,
    capito="Quanto si può pignorare di uno stipendio, di una pensione o del conto su cui sono accreditati.",
    rimedio="pignoramento presso terzi nei limiti di legge; oltre i limiti il pignoramento è inefficace per la parte in più",
    conclusione=[
        p("Lo stipendio si può pignorare fino a un quinto; se ci sono insieme più pignoramenti di natura diversa, non oltre la metà.",
          R("cpc:545", "nella misura di un quinto per i tributi dovuti allo Stato, alle province e ai comuni, ed in eguale misura "
                       "per ogni altro credito"),
          R("cpc:545", "non puo' estendersi oltre alla meta' dell'ammontare delle somme predette")),
        p("La pensione è intoccabile fino al doppio dell'assegno sociale, e comunque fino a mille euro; si pignora un quinto solo "
          "della parte che supera quella soglia.",
          R("cpc:545", "per un ammontare corrispondente al doppio della misura massima mensile dell'assegno sociale, con un minimo "
                       "di 1.000 euro"),
          R("cpc:545", "La parte eccedente tale ammontare e' pignorabile nei limiti previsti")),
    ],
    inquadramento=[
        p("Se stipendio o pensione sono già sul conto prima del pignoramento, si può pignorare solo quello che supera il triplo "
          "dell'assegno sociale; per gli accrediti successivi valgono i limiti ordinari.",
          R("cpc:545", "per l'importo eccedente il triplo dell'assegno sociale, quando l'accredito ha luogo in data anteriore al "
                       "pignoramento")),
        p("Per i debiti con il fisco l'agente della riscossione prende meno: un decimo degli stipendi fino a 2.500 euro, un settimo fino "
          "a 5.000 euro.",
          R("dpr602:72ter", "in misura pari ad un decimo per importi fino a 2.500 euro e in misura pari ad un settimo per importi "
                            "superiori a 2.500 euro e non superiori a 5.000 euro")),
        p("Per i crediti alimentari la misura la autorizza il giudice.",
          R("cpc:545", "possono essere pignorate per crediti alimentari nella misura autorizzata")),
    ],
    dati=["importo netto mensile", "altri pignoramenti o cessioni in corso", "tipo di credito", "data degli accrediti sul conto"],
    sinonimi=("quinto dello stipendio", "minimo impignorabile"),
    situazioni=("voglio sapere quanto possono prendermi dello stipendio", "il debitore ha solo lo stipendio",
                "ho già una trattenuta sullo stipendio: possono prenderne ancora"),
)

PENSIONE_PIGNORABILE = Scheda(
    regola="es_pensione_pignorabile", materia="esecuzione forzata", nome="limiti al pignoramento della pensione",
    segnali=(r"pignor", r"pension",
             r"quanto|quanta|si puo|\bpuo\b|possono|\blimit|fino a|\bquinto\b|impignorabil|che parte"),
    esclusi=(_REDAZIONE, r"opposizion|debitor|dichiarazione del terzo|notificat|come (?:si )?(?:pignor|faccio|procedo)|bloccare|\[importo"),
    # Il doppio della regola generale sul pignoramento presso terzi (6): segnale forte, senza far scegliere.
    punteggio=12,
    capito="Quanto si può pignorare di una pensione o del conto su cui è accreditata.",
    rimedio="pignoramento presso terzi nei limiti di legge; oltre i limiti il pignoramento è inefficace per la parte in più",
    conclusione=[
        p("La pensione è intoccabile fino al doppio dell'assegno sociale, e comunque fino a mille euro; si pignora un quinto solo "
          "della parte che supera quella soglia.",
          R("cpc:545", "per un ammontare corrispondente al doppio della misura massima mensile dell'assegno sociale, con un minimo "
                       "di 1.000 euro"),
          R("cpc:545", "La parte eccedente tale ammontare e' pignorabile nei limiti previsti")),
        p("Lo stipendio si può pignorare fino a un quinto; se ci sono insieme più pignoramenti di natura diversa, non oltre la metà.",
          R("cpc:545", "nella misura di un quinto per i tributi dovuti allo Stato, alle province e ai comuni, ed in eguale misura "
                       "per ogni altro credito"),
          R("cpc:545", "non puo' estendersi oltre alla meta' dell'ammontare delle somme predette")),
    ],
    inquadramento=[
        p("Se stipendio o pensione sono già sul conto prima del pignoramento, si può pignorare solo quello che supera il triplo "
          "dell'assegno sociale; per gli accrediti successivi valgono i limiti ordinari.",
          R("cpc:545", "per l'importo eccedente il triplo dell'assegno sociale, quando l'accredito ha luogo in data anteriore al "
                       "pignoramento")),
        p("Per i debiti con il fisco l'agente della riscossione prende meno: un decimo degli stipendi fino a 2.500 euro, un settimo fino "
          "a 5.000 euro.",
          R("dpr602:72ter", "in misura pari ad un decimo per importi fino a 2.500 euro e in misura pari ad un settimo per importi "
                            "superiori a 2.500 euro e non superiori a 5.000 euro")),
        p("Per i crediti alimentari la misura la autorizza il giudice.",
          R("cpc:545", "possono essere pignorate per crediti alimentari nella misura autorizzata")),
    ],
    dati=["importo netto mensile", "altri pignoramenti o cessioni in corso", "tipo di credito", "data degli accrediti sul conto"],
    sinonimi=("pensione impignorabile", "minimo vitale della pensione"),
    situazioni=("prendo la pensione: me la possono pignorare", "il debitore è un pensionato",
                "mi hanno bloccato il conto della pensione"),
)

SPESE_DI_CAUSA = Scheda(
    regola="proc_spese_di_causa", materia="processo civile", nome="chi paga le spese della causa",
    segnali=(r"\bspes[ae]\b|avvocato dell altra parte|avvocato avversario",
             r"\bperd\w*|\bvinc\w*|soccomben|chi (?:le )?paga|compensa(?:re|zione|te)"),
    alcuni=(r"\bcaus[ae]\b|process|giudizi|\blite\b|legali|avvocat|soccomben|tribunal",),
    esclusi=(_REDAZIONE, r"condomin|mantenimento|straordinari|mediazion|nota spese|precett|penale|imputat|querel|\btar\b|tribut"),
    punteggio=9,
    capito="Chi paga le spese del processo civile quando si vince o si perde.",
    rimedio="condanna alle spese della parte che perde, salvo compensazione",
    conclusione=[
        p("Di regola paga chi perde: il giudice condanna la parte soccombente a rimborsare all'altra le spese e il compenso "
          "dell'avvocato.",
          R("cpc:91", "condanna la parte soccombente al rimborso delle spese a favore dell'altra parte e ne liquida l'ammontare "
                      "insieme con gli onorari di difesa")),
        p("Il giudice può compensarle, in tutto o in parte, se ciascuno ha perso su qualcosa, se la questione è del tutto nuova o se "
          "la giurisprudenza è cambiata.",
          R("cpc:92", "Se vi è soccombenza reciproca ovvero nel caso di assoluta novità della questione trattata o mutamento della "
                      "giurisprudenza rispetto alle questioni dirimenti")),
    ],
    inquadramento=[
        p("Chi ha rifiutato senza un buon motivo una proposta di conciliazione e poi ottiene non di più paga le spese maturate dopo "
          "la proposta.",
          R("cpc:91", "condanna la parte che ha rifiutato senza giustificato motivo la proposta al pagamento delle spese")),
    ],
    dati=["valore e tipo della causa", "eventuali proposte di conciliazione", "se una parte ha il patrocinio a spese dello Stato"],
    sinonimi=("spese di lite", "soccombenza", "chi perde paga"),
    situazioni=("se perdo devo pagare anche l'altro avvocato", "ho vinto la causa: mi rimborsano le spese",
                "il cliente vuole sapere quanto rischia se perde"),
)

PATROCINIO_STATO = Scheda(
    regola="proc_patrocinio_stato", materia="spese di giustizia", nome="patrocinio a spese dello Stato",
    segnali=(r"(?:gratuito )?patrocinio|avvocato gratis|avvocato gratuito|non (?:posso|puo|riesco a) (?:permett|pag)\w* (?:un |l )?avvocato|non (?:ho|ha|abbiamo) (?:i )?sold[oi] per (?:un |l |pagare (?:un |l )?)?avvocat",),
    alcuni=(r"spese dello stato|gratuit|gratis|permett|reddit|funziona|requisit|ammission|chieder|quando|spett|diritto|non (?:ho|ha|abbiamo|posso|riesco)",),
    esclusi=(_REDAZIONE, r"revoca|opposizion|liquidazion|cassazionist|patrocinio in cassazione"),
    punteggio=9,
    capito="Come funziona il patrocinio a spese dello Stato e chi può averlo.",
    rimedio="istanza di ammissione con la dichiarazione dei redditi della famiglia",
    conclusione=[
        p("Chi ha un reddito imponibile fino a 13.659,64 euro può avere l'avvocato pagato dallo Stato; se vive con il coniuge o con "
          "altri familiari, si sommano i redditi di tutti.",
          R("dpr115:76", "Può essere ammesso al patrocinio chi è titolare di un reddito imponibile"),
          R("dpr115:76", "è aggiornato a euro 13.659,64"),
          R("dpr115:76", "il reddito è costituito dalla somma dei redditi conseguiti nel medesimo periodo da ogni componente della "
                         "famiglia")),
        p("Vale nel penale e anche nel civile, amministrativo e tributario, se le ragioni non sono manifestamente infondate.",
          R("dpr115:74", "È assicurato il patrocinio nel processo penale per la difesa del cittadino non abbiente"),
          R("dpr115:74", "nel processo civile, amministrativo, contabile, tributario e negli affari di volontaria giurisdizione")),
    ],
    inquadramento=[
        p("Nel penale il limite sale di 1.032,91 euro per ogni familiare convivente.",
          R("dpr115:92", "sono elevati di euro 1.032,91 per ognuno dei familiari conviventi")),
        p("Conta il solo reddito personale nelle cause sui diritti della personalità o contro i familiari conviventi.",
          R("dpr115:76", "Si tiene conto del solo reddito personale quando sono oggetto della causa diritti della personalità")),
        p("L'istanza si fa in carta semplice, con i codici fiscali della famiglia e la dichiarazione sul reddito complessivo.",
          R("dpr115:79", "L'istanza è redatta in carta semplice e, a pena di inammissibilità, contiene")),
    ],
    dati=["ultima dichiarazione dei redditi di tutta la famiglia convivente", "stato di famiglia e codici fiscali",
          "tipo di processo", "documenti sulle ragioni della domanda"],
    sinonimi=("gratuito patrocinio", "avvocato pagato dallo Stato", "difesa dei non abbienti"),
    situazioni=("il cliente non può permettersi l'avvocato", "chi ha diritto all'avvocato gratis",
                "qual è il limite di reddito per il gratuito patrocinio"),
)

ARRESTO = Scheda(
    regola="pen_arresto_convalida", materia="penale", nome="arresto e udienza di convalida",
    segnali=(r"\barrestat|\barresto\b|\bfermo\b di polizia|convalida dell arresto|fermat\w* dalla polizia",),
    alcuni=(r"succede|facciamo|faccio|\bfare\b|quando|entro|quanto|tempi|ore\b|convalida|diritti|udienza",),
    esclusi=(_REDAZIONE, r"domiciliar|mandato di arresto europeo|estradizion|riesame|ingiusta detenzion|arresto cardiac"),
    punteggio=9,
    capito="Persona arrestata: che cosa succede nelle prime ore.",
    rimedio="nomina del difensore, colloquio e udienza di convalida",
    conclusione=[
        p("Entro quarantotto ore dall'arresto il pubblico ministero chiede la convalida al giudice, che fissa l'udienza entro le "
          "quarantotto ore successive; se i termini non sono rispettati l'arresto perde efficacia.",
          R("cpp:390", "Entro quarantotto ore dall'arresto o dal fermo il pubblico ministero"),
          R("cpp:390", "comunque entro le quarantotto ore successive"),
          R("cpp:390", "L'arresto o il fermo diviene inefficace")),
        p("All'udienza il difensore è obbligatorio: il giudice convalida o no, e poi applica una misura cautelare oppure ordina la "
          "liberazione.",
          R("cpp:391", "con la partecipazione necessaria del difensore dell'arrestato o del fermato"),
          R("cpp:391", "il giudice dispone l'applicazione di una misura coercitiva"),
          R("cpp:391", "il giudice dispone con ordinanza la immediata liberazione dell'arrestato o del fermato")),
    ],
    inquadramento=[
        p("L'arrestato può nominare subito un avvocato di fiducia e, se ne ha i requisiti, chiedere il patrocinio a spese dello Stato.",
          R("cpp:386", "della facolta' di nominare un difensore di fiducia e di essere ammesso al patrocinio a spese dello Stato")),
        p("Contro l'ordinanza sulla convalida si può ricorrere per cassazione.",
          R("cpp:391", "il pubblico ministero e l'arrestato o il fermato possono proporre ricorso per cassazione")),
    ],
    dati=["giorno e ora dell'arresto", "reato contestato", "dove si trova la persona", "verbale di arresto", "nomina del difensore"],
    lato="passivo",
    sinonimi=("convalida dell'arresto", "arrestato in flagranza"),
    situazioni=("mio figlio è stato arrestato stanotte", "hanno arrestato un cliente: quanto tempo abbiamo",
                "la polizia ha fermato un ragazzo"),
)

PRESCRIZIONE_REATO = Scheda(
    regola="pen_prescrizione_reato", materia="penale", nome="prescrizione del reato",
    segnali=(r"prescri", r"\breat[oi]\b|truff|furt[oi]\b|lesion|diffamazion|\bpenale\b|appropriazione indebita|rapina|estorsion|"
                         r"stalking|ricettazion|omicid|delitt|contravvenzion"),
    esclusi=(_REDAZIONE, r"risarc|\bdann[oi]\b|querela entro|disciplinar|tribut|contributiv"),
    punteggio=10,
    capito="Dopo quanto tempo si prescrive un reato.",
    rimedio="calcolo sulla pena massima del reato, sulla data del fatto e sugli atti che interrompono o sospendono",
    conclusione=[
        p("Un reato si prescrive in un tempo pari al massimo della pena prevista, ma mai in meno di sei anni per i delitti e di "
          "quattro anni per le contravvenzioni.",
          R("cp:157", "decorso il tempo corrispondente al massimo della pena edittale stabilita dalla legge e comunque un tempo non "
                      "inferiore a sei anni se si tratta di delitto e a quattro anni se si tratta di contravvenzione")),
        p("Il tempo parte dal giorno del reato e, se ci sono atti che lo interrompono, di regola si allunga al massimo di un "
          "quarto.",
          R("cp:158", "Il termine della prescrizione decorre, per il reato consumato, dal giorno della consumazione"),
          R("cp:161", "l'aumento di piu' di un quarto del tempo necessario a prescrivere")),
    ],
    inquadramento=[
        p("La prescrizione smette di correre con la sentenza di primo grado.",
          R("cp:161bis", "cessa definitivamente con la pronunzia della sentenza di primo grado")),
        p("Per alcuni reati gravi i termini sono raddoppiati, e i reati puniti con l'ergastolo non si prescrivono.",
          R("cp:157", "sono raddoppiati per i reati di cui agli articoli"),
          R("cp:157", "La prescrizione non estingue i reati per i quali la legge prevede la pena dell'ergastolo")),
    ],
    dati=["reato contestato e aggravanti", "data del fatto", "recidiva", "atti che interrompono o sospendono la prescrizione",
          "data della sentenza di primo grado, se c'è"],
    avvertenze=["Il calcolo cambia con la data del fatto: le regole sulla prescrizione sono state modificate più volte, e quella più "
                "favorevole va verificata sul caso."],
    sinonimi=("quando si prescrive un reato", "reato prescritto", "tempo necessario a prescrivere"),
    situazioni=("il fatto è di otto anni fa: è prescritto", "dopo quanti anni cade un'accusa",
                "vorrei sapere quando si estingue il reato"),
)

MULTA_NON_PAGATA = Scheda(
    regola="cds_multa_non_pagata", materia="sanzioni amministrative", nome="conseguenze di una multa non pagata",
    segnali=(r"\bmult[ae]\b|verbale (?:della|dei) (?:polizia|vigili)|contravvenzion|autovelox",
             r"non (?:la |le |l ho |ho )?pag|succede|sconto|ridott|entro (?:quando|quanto|quanti)[^.?]{0,20}pag"),
    esclusi=(_REDAZIONE, r"ricors|impugn|oppo|annull|contest|cartell|fermo amministrativ|garante|penale|decreto penale"),
    punteggio=9,
    capito="Che cosa succede se una multa stradale non viene pagata.",
    rimedio="pagamento entro sessanta giorni, ricorso nei termini oppure riscossione con la cartella",
    conclusione=[
        p("Entro sessanta giorni si paga il minimo, con lo sconto del trenta per cento nei primi cinque giorni.",
          R("dlgs285:202", "entro sessanta giorni dalla contestazione o dalla notificazione, una somma pari al minimo fissato dalle "
                           "singole norme"),
          R("dlgs285:202", "Tale somma e' ridotta del 30 per cento se il pagamento e' effettuato entro cinque giorni")),
        p("Se non si paga e non si fa ricorso, il verbale diventa titolo esecutivo per la metà del massimo della sanzione, più le "
          "spese, e l'importo viene riscosso.",
          R("dlgs285:203", "costituisce titolo esecutivo per una somma pari alla meta' del massimo della sanzione amministrativa "
                           "edittale e per le spese di procedimento")),
    ],
    inquadramento=[p("Lo sconto non vale quando sono previste la confisca del veicolo o la sospensione della patente.",
                     R("dlgs285:202", "la sanzione amministrativa accessoria della sospensione della patente di guida"))],
    dati=["data della contestazione o della notifica", "importo e norma violata", "se è stato fatto ricorso"],
    lato="passivo",
    sinonimi=("multa scaduta", "non ho pagato la multa"),
    situazioni=("ho dimenticato di pagare una multa", "la multa è scaduta: quanto devo pagare adesso",
                "entro quando si paga una multa con lo sconto"),
)

DANNI_DA_ANIMALI = Scheda(
    regola="rc_danni_animali", materia="responsabilità civile", nome="danni causati da un animale",
    segnali=(r"\bcan[ei]\b|\bgatt[oi]\b|\banimal[ei]\b|\bcavall[oi]\b", r"mors[oi]?\b|\bmord|aggredit|danneggiat|\bdann[oi]\b|ferit"),
    esclusi=(_REDAZIONE, r"condomin\w* vieta|regolamento condominial|selvatic|cinghial|fauna|macchina ha investito"),
    punteggio=9,
    capito="Persona o cosa danneggiata dall'animale di un altro.",
    rimedio="richiesta di risarcimento al proprietario o a chi usa l'animale, e alla sua assicurazione se c'è",
    conclusione=[
        p("Risponde il proprietario dell'animale, o chi lo aveva in uso, anche se era smarrito o fuggito; si libera solo se prova il "
          "caso fortuito.",
          R("cc:2052", "e' responsabile dei danni cagionati dall'animale, sia che fosse sotto la sua custodia, sia che fosse smarrito "
                       "o fuggito, salvo che provi il caso fortuito")),
        p("Il risarcimento si chiede entro cinque anni dal fatto.",
          R("cc:2947", "si prescrive in cinque anni dal giorno in cui il fatto si e' verificato")),
    ],
    dati=["chi è il proprietario dell'animale", "referto del pronto soccorso e spese mediche", "testimoni e fotografie",
          "polizza di responsabilità civile del proprietario", "segnalazione alla ASL"],
    lato="attivo",
    sinonimi=("morso di un cane", "responsabilità del proprietario dell'animale"),
    situazioni=("sono stato morso da un cane", "il cane del vicino ha ucciso le mie galline", "un cavallo mi ha danneggiato l'auto"),
)

SINISTRO_TERMINI = Scheda(
    regola="rc_sinistro_termini", materia="responsabilità civile", nome="termini per il risarcimento di un incidente stradale",
    segnali=(r"incident|sinistr|tampon|investit", r"entro quan|quanto tempo|quanti (?:anni|giorni)|(?:che|quale|quali) termin|prescri"),
    esclusi=(_REDAZIONE, r"\blavoro\b|infortunio|medic|ospedal|appello|cassazione|"
                         r"\d{1,2}/\d{1,2}/\d{4}|aspettar|attender"),
    punteggio=10,
    capito="Entro quando si chiede il risarcimento dopo un incidente stradale.",
    rimedio="richiesta di risarcimento all'assicurazione, poi negoziazione assistita e causa",
    conclusione=[
        p("Il diritto al risarcimento per un incidente stradale si prescrive in due anni; se il fatto è anche reato, per esempio "
          "lesioni, vale la prescrizione più lunga del reato.",
          R("cc:2947", "circolazione dei veicoli di ogni specie il diritto si prescrive in due anni"),
          R("cc:2947", "se il fatto e' considerato dalla legge come reato e per il reato e' stabilita una prescrizione piu' lunga")),
        p("Prima della causa bisogna chiedere il risarcimento all'assicurazione e aspettare sessanta giorni, novanta se ci sono "
          "feriti.",
          R("dlgs209:145", "decorsi sessanta giorni, ovvero novanta in caso di danno alla persona")),
    ],
    dati=["data dell'incidente", "modulo di constatazione o verbale", "referti e danni al veicolo", "assicurazioni coinvolte",
          "data della richiesta di risarcimento"],
    lato="attivo",
    sinonimi=("prescrizione incidente stradale", "termini per il risarcimento auto"),
    situazioni=("ho fatto un incidente l'anno scorso: sono ancora in tempo", "quanto tempo ho per chiedere i danni dell'incidente",
                "l'assicurazione non risponde da due mesi"),
)

MANTENIMENTO_NON_PAGATO = Scheda(
    regola="fam_mantenimento_non_pagato", materia="famiglia", nome="mantenimento non versato",
    segnali=(r"mantenimento|assegno (?:per i figli|divorzil|dei figli)|\balimenti\b|(?:marito|moglie|\bex\b|padre|madre).{0,25}l assegno",
             r"non (?:mi |ci |le |gli )?(?:versa|paga|da\b|corrispond|ha (?:mai )?(?:versat|pagat))|arretrat|smess\w* di (?:pagar|versar)"),
    esclusi=(_REDAZIONE, r"modific|ridu|aument|revision|non (?:ce la faccio|riesco|posso) (?:piu )?(?:a )?pag|non pago"),
    punteggio=10,
    capito="Chi deve ricevere il mantenimento stabilito dal giudice e non lo riceve.",
    rimedio="precetto e pignoramento sul provvedimento già esecutivo, oppure pagamento diretto dal datore di lavoro",
    conclusione=[
        p("Il provvedimento del giudice sul mantenimento è subito esecutivo: con quello si può fare il precetto e poi pignorare.",
          R("cpc:473bis36", "sono immediatamente esecutivi e costituiscono titolo per l'iscrizione dell'ipoteca giudiziale")),
        p("Se il ritardo è di almeno trenta giorni, dopo la messa in mora si può chiedere al datore di lavoro o all'INPS di pagare "
          "direttamente.",
          R("cpc:473bis37", "dopo la costituzione in mora del debitore, inadempiente per un periodo di almeno trenta giorni"),
          R("cpc:473bis37", "con la richiesta di versargli direttamente le somme dovute")),
    ],
    inquadramento=[
        p("Non versare l'assegno dopo la separazione o il divorzio può essere anche un reato.",
          R("cp:570bis", "si applicano al coniuge che si sottrae all'obbligo di corresponsione di ogni tipologia di assegno")),
        p("Per le violazioni gravi il giudice può anche ammonire il genitore e condannarlo a una sanzione da 75 a 5.000 euro.",
          R("cpc:473bis39", "da un minimo di 75 euro a un massimo di 5.000 euro")),
    ],
    dati=["provvedimento o accordo che stabilisce l'assegno", "mesi e importi non pagati", "datore di lavoro o ente che paga l'altro "
          "genitore", "lettera di messa in mora"],
    lato="attivo",
    sinonimi=("assegno di mantenimento non pagato", "il padre non paga il mantenimento"),
    situazioni=("il mio ex non versa i soldi per i figli", "non ricevo l'assegno da tre mesi",
                "l'altro genitore ha smesso di pagare il mantenimento"),
)

TESTAMENTO_FALSO = Scheda(
    regola="suc_testamento_falso", materia="successioni", nome="contestazione di un testamento falso",
    segnali=(r"testament|olograf", r"\bfals[oi]\b|\bfalsificat|non (?:e|era) (?:la sua|sua) (?:firma|scrittura|calligrafia)|autentic|"
                                   r"firma (?:falsa|contraffatta)|contraffatt"),
    esclusi=(_REDAZIONE,),
    punteggio=10,
    capito="Chi sostiene che un testamento scritto a mano non è del defunto.",
    rimedio="causa civile per accertare che il testamento non è del defunto, con perizia sulla scrittura",
    conclusione=[
        p("Per un testamento scritto a mano si chiede al giudice civile di accertare che la scrittura non è del defunto; non serve la "
          "querela di falso, ma la prova spetta a chi lo contesta. In causa decide di solito la perizia sulla grafia.",
          R("cc:602", "deve essere scritto per intero, datato e sottoscritto di mano del testatore")),
        p("Se manca la scrittura a mano o la firma del testatore, il testamento è nullo.",
          R("cc:606", "Il testamento e' nullo quando manca l'autografia o la sottoscrizione nel caso di testamento olografo")),
    ],
    dati=["originale del testamento e verbale di pubblicazione", "firme e scritti sicuri del defunto per il confronto",
          "altri testamenti", "chi sarebbe erede senza quel testamento"],
    avvertenze=["Giurisprudenza letta — Cass. n. 23612/2024 (dep. 03/09/2024), che riporta Cass. S.U. n. 12307/2015: chi contesta "
                "l'autenticità del testamento olografo deve proporre domanda di accertamento negativo della provenienza della "
                "scrittura, e ha l'onere della prova."],
    lato="attivo",
    sinonimi=("testamento olografo falso", "impugnare un testamento falso"),
    situazioni=("la firma sul testamento non è di mia madre", "è spuntato un testamento che non ha scritto lui",
                "sospettiamo che il testamento sia contraffatto"),
)

TELEFONATA_REGISTRATA = Scheda(
    regola="prova_registrazione_conversazione", materia="prove", nome="registrazione di una conversazione",
    segnali=(r"registra", r"telefonat|conversazion|colloqui|chiamat|riunion|\bvocal[ei]\b|quello che dice"),
    esclusi=(_REDAZIONE, r"intercettazion|contratto registrat|agenzia delle entrate|registrazione del contratto"),
    punteggio=10,
    capito="Chi vuole registrare di nascosto una conversazione e usarla come prova.",
    rimedio="registrazione fatta da chi partecipa al colloquio, da produrre in causa",
    conclusione=[
        p("Sì, se chi registra partecipa alla conversazione: la registrazione, anche fatta di nascosto, è lecita e si può usare come "
          "prova nel processo.",
          R("cpp:234", "E' consentita l'acquisizione di scritti o di altri documenti che rappresentano fatti, persone o cose"),
          R("cc:2712", "le registrazioni fonografiche")),
        p("È invece reato captare di nascosto una telefonata fra altre persone.",
          R("cp:617", "fraudolentamente, prende cognizione di una comunicazione o di una conversazione, telefoniche o telegrafiche, "
                      "tra altre persone o comunque a lui non dirette")),
    ],
    inquadramento=[p("Nel civile la registrazione fa piena prova se l'altra parte non contesta che corrisponda ai fatti.",
                     R("cc:2712", "se colui contro il quale sono prodotte non ne disconosce la conformita' ai fatti"))],
    dati=["chi ha registrato e se era presente", "file originale e data", "a che cosa serve la prova"],
    avvertenze=["Giurisprudenza letta — Cass. pen. n. 21992/2023 (dep. 22/05/2023), che riporta Cass. pen. S.U. n. 36747/2003: la "
                "registrazione di un colloquio fatta da chi vi partecipa, anche clandestina, non è un'intercettazione e si può usare "
                "come prova. Diffonderla è un'altra cosa: restano i divieti di divulgazione."],
    sinonimi=("registrare di nascosto", "registrazione come prova"),
    situazioni=("posso registrare il mio capo mentre parla", "ho la registrazione della telefonata: vale in tribunale",
                "vorrei registrare una riunione senza dirlo"),
)

CARTELLA_RICEVUTA = Scheda(
    regola="risc_cartella_ricevuta", materia="tributi e riscossione", nome="cosa fare dopo una cartella di pagamento",
    segnali=(r"cartell\w* (?:esattorial|di pagamento|dell agenzia|dell ader|delle tasse)|cartell\w*[^.?]{0,40}riscossion",
             r"ricevut|arrivat|notificat|che (?:cosa )?(?:posso|possiamo|devo|dobbiamo|faccio|facciamo|succede)|cosa (?:posso|"
             r"possiamo|devo|dobbiamo|faccio|facciamo|succede)|non (?:la )?pag|rate|rateizz"),
    esclusi=(_REDAZIONE, r"\d{1,2}/\d{1,2}/\d{4}|prescri|\binps\b|contribut|\bmult[ae]\b|intimazion|pignor|ipotec|fermo|preavviso|"
                         r"mai (?:stata )?notificat|decadut|\biva\b|\birpef\b|\bimu\b|\btari\b"),
    punteggio=12,
    capito="Chi ha ricevuto una cartella di pagamento e chiede che cosa può fare.",
    rimedio="pagare, chiedere le rate oppure fare ricorso, secondo il tipo di debito e la data della notifica",
    conclusione=[
        p("Ci sono sessanta giorni dalla notifica: entro quel termine si paga oppure, se il debito è un tributo, si fa ricorso al "
          "giudice tributario.",
          R("dlgs546:21", "entro sessanta giorni dalla data di notificazione dell'atto impugnato"),
          R("dlgs546:19", "il ruolo e la cartella di pagamento"),
          R("dpr602:50", "sessanta giorni dalla notificazione della cartella di pagamento")),
        p("Se il cliente è in difficoltà si possono chiedere le rate: fino a 120.000 euro basta la domanda, con un massimo di "
          "ottantaquattro rate mensili.",
          R("dpr602:19", "di importo inferiore o pari a 120.000 euro"),
          R("dpr602:19", "ottantaquattro rate mensili, per le richieste presentate negli anni 2025 e 2026")),
    ],
    inquadramento=[
        p("Con il ricorso si può chiedere anche la sospensione, se pagare subito crea un danno grave e irreparabile.",
          R("dlgs546:47", "un danno grave ed irreparabile")),
        p("Passati i sessanta giorni senza pagamento, l'agente della riscossione può iniziare l'esecuzione.",
          R("dpr602:50", "procede ad espropriazione forzata quando è inutilmente decorso il termine di sessanta giorni")),
    ],
    dubbi=["Se il debito non è un tributo (contributi previdenziali, multe stradali) cambiano il giudice e il termine: va letto il "
           "dettaglio degli addebiti nella cartella."],
    dati=["data e modo della notifica", "dettaglio degli addebiti: ente, anno e tipo di debito", "atti ricevuti prima della cartella",
          "pagamenti già fatti"],
    lato="passivo",
    sinonimi=("cartella esattoriale", "cartella dell'Agenzia delle Entrate-Riscossione"),
    situazioni=("mi è arrivata una cartella e non so che fare", "il cliente ha una cartella esattoriale da pagare",
                "vorrei pagare la cartella a rate"),
)

SCHEDE = (CARTELLA_RICEVUTA, LIMITI_DEL_PIGNORAMENTO, PENSIONE_PIGNORABILE, SPESE_DI_CAUSA, PATROCINIO_STATO, ARRESTO, PRESCRIZIONE_REATO, MULTA_NON_PAGATA,
          DANNI_DA_ANIMALI, SINISTRO_TERMINI, MANTENIMENTO_NON_PAGATO, TESTAMENTO_FALSO, TELEFONATA_REGISTRATA)
