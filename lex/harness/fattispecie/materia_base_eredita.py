"""Domande generali su eredità, separazione e figli dette con parole di tutti i giorni (secondo banco del 26/12/2026).

Base normativa (testo vigente): artt. 337-ter, 476, 480, 484, 485, 490, 519, 536, 537, 540, 542, 554, 557, 566, 581, 582, 752 c.c.;
artt. 473-bis.12, 473-bis.39, 473-bis.51 c.p.c.; art. 3 l. 898/1970; artt. 6, 12 d.l. 132/2014; art. 13 d.P.R. 115/2002;
art. 31 d.lgs. 346/1990; art. 5 d.lgs. 28/2010.
"""
from __future__ import annotations

from .domanda_generale import generale, norma

_SUC, _FAM = "successioni", "famiglia"
_FATTI = r"\d{1,2}/\d{1,2}/\d{4}|euro"
_MORTE = r"\bmort[oaei]\b|\bmuore|\bmorire|decedut|decess|mancat[oa]\b|venut[oa] a mancare|defunt"
_PARENTE = r"padre|madre|genitor|marito|moglie|\bzi[oa]\b|nonn[oa]|fratell|sorell|figli"

SCHEDE = (
    generale(
        "suc_primi_passi", _SUC, "primi passi dopo una morte",
        (_MORTE + r"|\bsuccessione\b", r"cosa (?:devo|dobbiamo|si deve|bisogna) fare|cosa (?:c e|ce) da fare|da dove (?:comincio|si comincia)|primi passi|"
                 r"entro quand|quanto tempo (?:ho|abbiamo|c e)"),
        [norma("Prima si decide se accettare: per l'eredità ci sono dieci anni, ma chi vive nella casa o usa i beni del defunto deve fare "
               "l'inventario entro tre mesi, altrimenti risponde di tutti i debiti.",
               "cc:480", "Il diritto di accettare l'eredità si prescrive in dieci anni",
               "cc:485", "deve fare l'inventario entro tre mesi dal giorno dell'apertura della successione"),
         norma("Poi la dichiarazione di successione al Fisco, entro dodici mesi dalla morte.",
               "dlgs346:31", "entro dodici mesi dalla data di apertura della successione")],
        resto=(norma("Attenzione agli atti che valgono come accettazione, per esempio vendere un bene del defunto.",
                     "cc:476", "compie un atto che presuppone necessariamente la sua volontà di accettare"),),
        esclusi=_FATTI + r"|testament|\bincident|omicid|inquilin|\bdebit",
        dati=("data della morte", "eredi e grado di parentela", "testamento, se c'è", "beni e debiti", "chi usa la casa"),
        consigli=("prima di toccare conti e beni, controllare i debiti: banche, Fisco, finanziarie.",),
        sinonimi=("apertura della successione", "cosa fare quando muore un parente"),
        situazioni=("è morto mio marito, cosa devo fare", "è mancato mio padre, da dove si comincia", "quanto tempo ho per la successione")),
    generale(
        "suc_debiti_defunto", _SUC, "debiti lasciati dal defunto",
        (r"\bdebit|cartell|finanziament|\bmutuo\b", _PARENTE + r"|eredit|\bered[ei]\b", _MORTE + r"|eredit|\bered[ei]\b|\baveva\b|lasciat",
         r"\bpag|rispond|tocca|dev[oe]|rinunc|\bdebiti\b"),
        [norma("Solo se accetti l'eredità, e ognuno paga in proporzione alla sua quota.",
               "cc:752", "in proporzione delle loro quote ereditarie"),
         norma("Per non pagare si può rinunciare, dal notaio o in tribunale. Se invece vuoi l'eredità ma non i debiti oltre il suo valore, "
               "la accetti con beneficio d'inventario.",
               "cc:519", "La rinunzia all'eredità deve farsi con dichiarazione, ricevuta da un notaio o dal cancelliere del tribunale",
               "cc:490", "l'erede non è tenuto al pagamento dei debiti ereditari e dei legati oltre il valore")],
        resto=(norma("Chi vive nella casa del defunto o ne usa i beni ha tre mesi per l'inventario: dopo è erede a tutti gli effetti.",
                     "cc:485", "è considerato erede puro e semplice"),),
        esclusi=_FATTI + r"|creditor\w* dell|gia rinunciat|ho rinunciat|separa|divorz|accettat|condomin",
        dati=("data della morte", "debiti conosciuti", "chi usa i beni", "atti già compiuti sui beni"),
        consigli=("non vendere, non prelevare e non pagare debiti con i soldi del defunto prima di decidere.",),
        lato="passivo",
        sinonimi=("debiti ereditari", "eredità con debiti"),
        situazioni=("mio padre aveva tanti debiti, devo pagarli io", "chi paga i debiti di chi muore", "ho paura di ereditare i debiti")),
    generale(
        "suc_quote_senza_testamento", _SUC, "quote di eredità senza testamento",
        (r"quant\w* spett|cosa spett|a chi (?:va|vanno|spett)|che quota|quali quote|come si divide|chi eredita|quanto (?:eredita|tocca)|divide l ?eredita|senza (?:fare )?testamento",
         r"moglie|marito|coniug|vedov|\bfigli|eredit|\bered[ei]\b|fratell|genitor"),
        [norma("Senza testamento, con un figlio solo metà va al coniuge e metà al figlio; con più figli un terzo al coniuge e il resto ai figli "
               "in parti uguali.",
               "cc:581", "il coniuge ha diritto alla metà dell'eredità, se alla successione concorre un solo figlio, e ad un terzo negli altri casi",
               "cc:566", "succedono i figli, in parti uguali"),
         norma("Se non ci sono figli, al coniuge vanno due terzi quando ci sono genitori o fratelli del defunto.",
               "cc:582", "Al coniuge sono devoluti i due terzi dell'eredità se egli concorre con ascendenti")],
        resto=(norma("Al coniuge resta in ogni caso il diritto di abitare la casa di famiglia.",
                     "cc:540", "sono riservati i diritti di abitazione sulla casa adibita a residenza familiare"),
               norma("Il testamento può cambiare le quote, ma non sotto la parte garantita ai familiari più stretti.",
                     "cc:536", "Le persone a favore delle quali la legge riserva una quota di eredità")),
        esclusi=_FATTI + r"|(?:non (?:ha|aveva|ho|abbiamo)|senza) (?:\w+ )?figli|\bzi[oa]\b|separa|divorz|manten|legittima|assegno|\bcasa coniugale|alimenti|diseredat|donazion|conviven",
        dati=("data della morte", "stato di famiglia", "testamento, se c'è", "donazioni fatte in vita"),
        sinonimi=("successione legittima", "divisione dell'eredità per legge"),
        situazioni=("quanto spetta alla moglie se ci sono due figli", "chi eredita se non c'è testamento", "come si divide l'eredità fra i figli")),
    generale(
        "suc_lasciato_fuori", _SUC, "figlio o coniuge lasciato fuori dal testamento",
        (r"(?:lasciat|dato|intestat|donat|regalat)\w* (?:tutto|ogni cosa|tutti i beni|tutta l eredita)|non mi ha lasciato (?:niente|nulla)|lasciat\w* fuori|lasciat\w* senza (?:niente|nulla)|sono rimast\w* senza eredita",
         _PARENTE + r"|testament|eredit"),
        [norma("La legge garantisce una parte ai figli e al coniuge, qualunque cosa dica il testamento: un figlio solo ha almeno metà, "
               "più figli due terzi in tutto.",
               "cc:537", "a questi è riservata la metà del patrimonio",
               "cc:537", "è loro riservata la quota dei due terzi, da dividersi in parti uguali tra tutti i figli"),
         norma("Se la tua parte è stata toccata, si chiede al giudice di ridurre il testamento e, se non basta, le donazioni. C'è tempo dieci anni.",
               "cc:554", "sono soggette a riduzione nei limiti della quota medesima",
               "cc:2946", "con il decorso di dieci anni")],
        resto=(norma("Se c'è anche il coniuge le quote cambiano: un terzo ciascuno con un figlio solo; metà ai figli e un quarto al coniuge con più figli.",
                     "cc:542", "ad essi è complessivamente riservata la metà del patrimonio e al coniuge spetta un quarto"),
               norma("Prima della causa serve la mediazione.", "dlgs28:5", "successioni ereditarie")),
        esclusi=_FATTI + r"|\bcasa a met|prestit|lavor|azienda|debitor|creditor",
        rimedio="azione di riduzione",
        dati=("data della morte", "testamento", "donazioni fatte in vita", "familiari del defunto", "valore dei beni"),
        lato="attivo",
        sinonimi=("quota di legittima violata", "escluso dall'eredità"),
        situazioni=("mio padre ha lasciato tutto a mio fratello", "mia madre non mi ha lasciato niente", "sono stato lasciato fuori dal testamento")),
    generale(
        "fam_separarsi", _FAM, "come ci si separa",
        (r"\bseparar(?:mi|ci|si|e)\b|chiedere la separazione|lasciare (?:mio marito|mia moglie)|\bseparazione\b",
         r"da dove (?:comincio|si comincia|parto|inizio)|come (?:si )?(?:fa|faccio|funziona|posso|devo)|cosa (?:devo|serve|bisogna)|\bvoglio\b|\bvorrei\b|che documenti|primi passi"),
        [norma("Se siete d'accordo ci sono tre strade: un unico ricorso in tribunale, un accordo con gli avvocati, oppure il Comune se non ci "
               "sono figli minori.",
               "cpc:473bis51", "Il ricorso è sottoscritto anche dalle parti",
               "dl132:6", "per le soluzioni consensuali di separazione personale",
               "dl132:12", "non si applicano in presenza di figli minori"),
         norma("Senza accordo decide il tribunale, che stabilisce casa, figli e contributi.",
               "cc:151", "fatti tali da rendere intollerabile la prosecuzione della convivenza")],
        resto=(norma("Con figli minori o richieste di denaro servono le dichiarazioni dei redditi degli ultimi tre anni.",
                     "cpc:473bis12", "le dichiarazioni dei redditi degli ultimi tre anni"),),
        esclusi=_FATTI + r"|quanto costa|\bcosti\b|consensual[^.?]{0,40}giudizial|separazione dei beni|via di casa|\bquota\b|\bsoci|figli\w* (?:maggiorenn|adult)|mantenim",
        dati=("data del matrimonio e regime dei beni", "figli ed età", "redditi dei due", "casa: di chi è", "accordo possibile o no"),
        sinonimi=("iniziare la separazione", "strade per separarsi"),
        situazioni=("voglio separarmi, da dove comincio", "come si fa a separarsi", "cosa serve per la separazione")),
    generale(
        "fam_costo_separazione", _FAM, "costi della separazione e del divorzio",
        (r"quanto cost|\bcosti\b|quanto si spende|\bspese per\b", r"separa|divorz"),
        [norma("La tassa di iscrizione è di quarantatré euro se siete d'accordo e di novantotto se decide il giudice.",
               "dpr115:13", "euro 43 per i processi di valore fino a 1.100 euro",
               "dpr115:13", "per i procedimenti contenziosi di cui all'articolo 473-bis.47"),
         norma("A questa si aggiunge il compenso dell'avvocato, che va messo per iscritto prima. In Comune, senza figli minori, l'avvocato è facoltativo.",
               "dl132:12", "con l'assistenza facoltativa di un avvocato")],
        resto=(norma("Con redditi bassi c'è il patrocinio a spese dello Stato.", "dpr115:76", "Può essere ammesso al patrocinio"),),
        esclusi=_FATTI + r"|\bbeni\b",
        dati=("accordo possibile o no", "figli minori", "reddito della famiglia"),
        sinonimi=("spese di separazione", "tassa per il divorzio"),
        situazioni=("quanto costa separarsi", "quanto si spende per il divorzio", "costi della separazione consensuale")),
    generale(
        "fam_divorzio_quando", _FAM, "quando si può chiedere il divorzio",
        (r"divorz", r"\bbreve\b|dopo quanto|quando (?:posso|si puo|possiamo)|quanto tempo (?:deve|dopo|dalla|serve|ci vuole|bisogna)|sei mesi|come funziona|tempi"),
        [norma("Dopo sei mesi se la separazione è consensuale, dopo dodici mesi se l'ha decisa il giudice: si contano dall'udienza in cui i coniugi "
               "sono comparsi.",
               "l898:3", "da almeno dodici mesi dalla data dell'udienza di comparizione dei coniugi nella procedura di separazione personale e "
                         "da sei mesi nel caso di separazione consensuale"),
         norma("Se siete d'accordo si fa anche con gli avvocati, senza andare in tribunale.",
               "dl132:6", "di cessazione degli effetti civili o di scioglimento del matrimonio")],
        resto=(norma("Con l'accordo fatto dagli avvocati o in Comune il tempo parte dalla data dell'accordo.",
                     "l898:3", "dalla data certificata nell'accordo di separazione"),),
        esclusi=_FATTI + r"|assegno|manten|\bcasa\b|pension",
        dati=("data dell'udienza di separazione o dell'accordo", "tipo di separazione", "figli minori"),
        sinonimi=("divorzio breve", "tempi per il divorzio"),
        situazioni=("come funziona il divorzio breve", "dopo quanto posso divorziare", "quanto tempo deve passare dalla separazione")),
    generale(
        "fam_figli_non_visti", _FAM, "genitore che non fa vedere i figli",
        (r"non (?:mi )?(?:fa|lascia|permette|vuole far\w*|fanno)[^.?]{0,20}\bveder|impedisce di veder|nega (?:le )?visite|non rispetta (?:i giorni|le visite|gli orari)|non riesco a vedere|non vedo (?:piu )?",
         r"\bfigli|bambin|\bnipot"),
        [norma("Il figlio ha diritto a un rapporto costante con tutti e due i genitori: nessuno può impedirlo da solo.",
               "cc:337ter", "mantenere un rapporto equilibrato e continuativo con ciascuno dei genitori"),
         norma("Si chiede al giudice di far rispettare i giorni: può ammonire chi ostacola, fissare una somma per ogni violazione e cambiare "
               "l'affidamento.",
               "cpc:473bis39", "ammonire il genitore inadempiente",
               "cpc:473bis39", "la somma di denaro dovuta dall'obbligato per ogni violazione")],
        resto=(norma("Se un provvedimento del giudice non c'è ancora, va chiesto: decide affidamento e tempi con ciascun genitore.",
                     "cc:337ter", "determina i tempi e le modalità della loro presenza presso ciascun genitore"),),
        esclusi=_FATTI + r"|\bvideo\b|\bfoto|document|fascicol",
        rimedio="ricorso al giudice della famiglia",
        dati=("provvedimento o accordo in vigore", "giorni saltati", "messaggi e testimoni", "età dei figli"),
        consigli=("annotare ogni visita saltata e chiedere per iscritto i giorni previsti.", "non sospendere il mantenimento per ritorsione."),
        lato="attivo",
        sinonimi=("diritto di visita ostacolato", "genitore che ostacola i rapporti"),
        situazioni=("non mi fa vedere i bambini", "la mia ex nega le visite", "non riesco a vedere mio figlio")),
    generale(
        "fam_affidamento", _FAM, "affidamento condiviso ed esclusivo",
        (r"affid(?:o|ament\w*)\b", r"condivis|esclusiv|cos e|cosa (?:e|significa|vuol)|come funziona|differenz|\bfigli|bambin"),
        [norma("Di regola i figli restano affidati a tutti e due i genitori, che decidono insieme le cose importanti.",
               "cc:337ter", "i figli minori restino affidati a entrambi i genitori"),
         norma("L'affidamento a uno solo si dà quando stare con l'altro sarebbe contrario all'interesse del figlio, e il giudice deve spiegare perché.",
               "cc:337quater", "contrario all'interesse del minore")],
        esclusi=_FATTI + r"|adozion|servizi sociali|\bprova\b|fiduciari|etero|comunit|appalt|\bcane\b|animal",
        dati=("età dei figli", "chi se ne occupa oggi", "fatti che riguardano la cura dei figli"),
        sinonimi=("affido congiunto", "affido esclusivo"),
        situazioni=("che differenza c'è tra affidamento condiviso ed esclusivo", "a chi vengono affidati i figli", "come funziona l'affido")),
)
