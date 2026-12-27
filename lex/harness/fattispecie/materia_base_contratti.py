"""Domande generali su contratti, acquisti e responsabilità (banco del 26/12/2026).

Base normativa (testo vigente): artt. 1176, 1218, 1341, 1373, 1382, 1384, 1385, 1418, 1421, 1422, 1425, 1434, 1435, 1441, 1442,
1482, 1490, 1495, 1667, 1669, 1803, 1809, 1810, 2236, 2952 c.c.; artt. 33, 36, 133, 135-bis cod. consumo; artt. 145, 148 cod. ass.;
artt. 5, 7, 8, 9 Reg. CE 261/2004.
"""
from __future__ import annotations

from .domanda_generale import generale, norma

_CON, _CONS, _RC = "contratti", "consumatori", "responsabilità civile"
_FATTI = r"\d{1,2}/\d{1,2}/\d{4}"

SCHEDE = (
    generale(
        "con_nullo_o_annullabile", _CON, "contratto nullo e contratto annullabile",
        (r"\bnull[oaie]\b|nullita", r"annullabil"),
        [norma("Il contratto nullo non vale fin dall'inizio, per esempio perché è contrario a norme imperative: può farlo dichiarare "
               "chiunque vi ha interesse e senza limiti di tempo.",
               "cc:1418", "Il contratto è nullo quando è contrario a norme imperative",
               "cc:1421", "la nullità può essere fatta valere da chiunque vi ha interesse",
               "cc:1422", "L'azione per far dichiarare la nullità non è soggetta a prescrizione"),
         norma("Quello annullabile invece vale finché il giudice non lo annulla: può chiederlo solo la parte protetta dalla legge, entro "
               "cinque anni.",
               "cc:1441", "può essere domandato solo dalla parte nel cui interesse è stabilito dalla legge",
               "cc:1442", "L'azione di annullamento si prescrive in cinque anni")],
        resto=(norma("Sono annullabili, per esempio, i contratti firmati da chi era incapace, per errore, con l'inganno o sotto minaccia.",
                     "cc:1425", "Il contratto è annullabile se una delle parti era legalmente incapace di contrattare"),),
        esclusi=_FATTI + r"|matrimoni|testament|licenziament|delibera",
        dati=("contratto firmato", "motivo per cui non dovrebbe valere", "data della firma"),
        sinonimi=("nullità e annullabilità", "contratto nullo o annullabile"),
        situazioni=("il contratto vale o no", "posso far annullare il contratto", "fino a quando posso contestare il contratto")),
    generale(
        "con_firma_estorta", _CON, "contratto firmato sotto minaccia",
        (r"minacci|costrett|obbligat\w* a firmare|con la forza|sotto pressione|ricatt", r"firm|contratt|sottoscri|accord"),
        [norma("Si può annullare: la minaccia deve essere tale da impressionare una persona ragionevole e farle temere un danno ingiusto e "
               "serio, a sé o ai suoi beni.",
               "cc:1434", "La violenza è causa di annullamento del contratto, anche se esercitata da un terzo",
               "cc:1435", "da farle temere di esporre sé o i suoi beni a un male ingiusto e notevole"),
         norma("Ci sono cinque anni da quando la minaccia è finita. Se il fatto è grave si può anche querelare.",
               "cc:1442", "L'azione di annullamento si prescrive in cinque anni",
               "cc:1442", "il termine decorre dal giorno in cui è cessata la violenza")],
        esclusi=_FATTI + r"|\bdimission",
        rimedio="azione di annullamento del contratto",
        dati=("contratto", "messaggi e testimoni della minaccia", "quando è finita"),
        sinonimi=("violenza morale nel contratto", "contratto estorto"),
        situazioni=("mi hanno costretto a firmare", "ho firmato per paura", "mi hanno ricattato per farmi firmare")),
    generale(
        "con_ipoteca_nascosta", _CON, "casa comprata con un'ipoteca non dichiarata",
        (r"ipotec", r"comprat|acquist|comprand|vendut|venditor", r"nascost|scopert|non (?:mi )?(?:ha detto|sapevo|dichiar)|c e|aveva|risult|salta"),
        [norma("Se non lo sapeva e il venditore non glielo ha detto, può sospendere il pagamento del prezzo e chiedere al giudice un termine "
               "per liberare la casa.",
               "cc:1482", "Il compratore può altresì sospendere il pagamento del prezzo, se la cosa venduta risulta gravata da garanzie reali",
               "cc:1482", "Egli può inoltre far fissare dal giudice un termine"),
         norma("Se in quel termine l'ipoteca non viene tolta il contratto si scioglie e il venditore paga i danni.",
               "cc:1482", "il contratto è risoluto con obbligo del venditore di risarcire il danno")],
        esclusi=_FATTI + r"|cartell|agenzia|riscossion|fiscal|\btass",
        rimedio="diffida al venditore, poi causa",
        dati=("atto di acquisto", "visura ipotecaria aggiornata", "quanto è stato pagato"),
        consigli=("chiedere spiegazioni anche al notaio: di regola controlla i registri prima dell'atto.",),
        sinonimi=("casa ipotecata", "ipoteca non dichiarata dal venditore"),
        situazioni=("ho scoperto un'ipoteca sulla casa che ho comprato", "il venditore non mi ha detto dell'ipoteca", "la casa era ipotecata")),
    generale(
        "con_recesso_preliminare", _CON, "recesso da un compromesso firmato",
        (r"preliminar|compromess", r"recedere|recess|tirar\w* indietro|ripens|uscir|scioglier|cambia\w* idea|non voglio piu|annullar"),
        [norma("Solo se il compromesso lo prevede oppure se l'altra parte non rispetta i patti: il ripensamento, da solo, non basta.",
               "cc:1373", "Se a una delle parti è attribuita la facoltà di recedere dal contratto",
               "cc:1372", "Non può essere sciolto che per mutuo consenso o per cause ammesse dalla legge"),
         norma("Se si tira indietro lei e ha versato una caparra confirmatoria, l'altro può tenerla; se si tira indietro chi l'ha ricevuta, "
               "deve restituirne il doppio.",
               "cc:1385", "Se la parte che ha dato la caparra è inadempiente, l'altra può recedere dal contratto, ritenendo la caparra",
               "cc:1385", "esigere il doppio della caparra")],
        esclusi=_FATTI + r"|euro",
        dati=("testo del compromesso", "somma versata e come è chiamata nel contratto", "motivo del ripensamento"),
        dubbi=("L'altra parte, invece di tenere la caparra, può chiedere al giudice l'esecuzione del contratto e i danni.",),
        sinonimi=("sciogliere il preliminare", "tirarsi indietro dal compromesso"),
        situazioni=("ho firmato il compromesso ma ho cambiato idea", "il venditore non vuole più vendere", "la banca non mi dà il mutuo dopo il compromesso")),
    generale(
        "cons_clausola_vessatoria", _CONS, "clausola vessatoria",
        (r"clausol\w* (?:vessator|abusiv|ingiust|scorrett|in piccolo)|vessatori",),
        [norma("È una clausola che crea un forte squilibrio a danno del consumatore, per esempio perché limita la responsabilità dell'azienda.",
               "dlgs206:33", "determinano a carico del consumatore un significativo squilibrio dei diritti e degli obblighi"),
         norma("È nulla, mentre il resto del contratto resta valido.",
               "dlgs206:36", "sono nulle mentre il contratto rimane valido per il resto")],
        resto=(norma("Fra imprese, o fuori dai contratti di consumo, le clausole più gravose dei moduli valgono solo se approvate per iscritto "
                     "in modo specifico: è la seconda firma.",
                     "cc:1341", "In ogni caso non hanno effetto, se non sono specificamente approvate per iscritto"),),
        esclusi=_FATTI,
        rimedio="contestazione scritta e domanda di nullità della clausola",
        dati=("contratto completo", "se ha firmato come consumatore o come impresa", "come è stata presentata la clausola"),
        sinonimi=("clausola abusiva", "doppia firma"),
        situazioni=("nel contratto c'è una clausola scritta in piccolo", "la palestra non mi fa disdire", "mi chiedono una penale enorme")),
    generale(
        "con_penale", _CON, "clausola penale",
        (r"clausol\w+ penal|\b(?:una|la|di|con|senza|alla) penal[ei]\b|\bpenali\b|\bpenale\b.{0,40}(?:contratt|ritard|consegn|alta|eccessiv)", r"contratt|clausol|ritard|consegn|pag|troppo alt|eccessiv|ridur|cos e|quando"),
        [norma("È la somma decisa nel contratto per chi non rispetta i patti o è in ritardo: si paga anche senza provare il danno.",
               "cc:1382", "in caso d'inadempimento o di ritardo nell'adempimento",
               "cc:1382", "La penale è dovuta indipendentemente dalla prova del danno"),
         norma("Se è manifestamente eccessiva, o se il contratto è stato in parte rispettato, il giudice può ridurla.",
               "cc:1384", "La penale può essere diminuita equamente dal giudice",
               "cc:1384", "l'ammontare della penale è manifestamente eccessivo")],
        esclusi=_FATTI + r"|process\w* penale|diritto penale|avvocato penal|caus\w* penal|reato|querel|denunc|procediment|euro|imputat|condann|udienz",
        dati=("testo della clausola", "che cosa è stato già eseguito", "motivo del ritardo"),
        sinonimi=("penale contrattuale", "riduzione della penale"),
        situazioni=("mi chiedono una penale per il ritardo", "la penale del contratto è troppo alta", "devo pagare la penale se disdico")),
    generale(
        "con_comodato", _CON, "comodato",
        (r"comodat|prestat\w* (?:la |una )?casa|casa (?:in prestito|gratis)|uso gratuito|abit\w* gratis|(?:suocer|genitor|padre|madre|fratell|sorell|zi[oa]|parent)\w*[^.?]{0,20}rivuol\w* (?:la )?casa",),
        [norma("È il prestito gratuito di una cosa, anche di una casa, con l'obbligo di restituirla.",
               "cc:1803", "con l'obbligo di restituire la stessa cosa ricevuta", "cc:1803", "Il comodato è essenzialmente gratuito"),
         norma("Se non è stata decisa una scadenza va restituita appena il proprietario la chiede; se la scadenza c'è, prima solo per un "
               "bisogno urgente e imprevisto.",
               "cc:1810", "il comodatario è tenuto a restituirla non appena il comodante la richiede",
               "cc:1809", "sopravviene un urgente e impreveduto bisogno al comodante")],
        esclusi=_FATTI,
        rimedio="richiesta scritta di restituzione, poi causa di rilascio",
        dati=("accordo scritto o verbale", "scadenza o uso previsto", "chi abita la casa"),
        dubbi=("Se la casa è stata prestata per farci vivere una famiglia con figli la restituzione può non essere immediata: va valutata.",),
        sinonimi=("prestito gratuito della casa", "restituzione della casa prestata"),
        situazioni=("ho prestato la casa a mio figlio e ora la rivoglio", "mio suocero rivuole la casa", "abito gratis nella casa di un parente")),
    generale(
        "rc_errore_professionista", _RC, "errore dell'avvocato o di un altro professionista",
        (r"avvocat|commercialist|notai|geometr|ingegner|architett|professionist|consulent",
         r"sbaglia|error|negligen|dimenticat|non (?:ha|mi ha|hanno) (?:controllat|verificat|avvisat|avvertit|depositat|presentat)|scader|scadut|perso (?:la causa|il termine|i termini)|(?<!non )risponde\b(?! piu)|responsabil|colpa"),
        [norma("Risponde del danno se non ha lavorato con la diligenza che la sua professione richiede.",
               "cc:1176", "la diligenza deve valutarsi con riguardo alla natura dell'attività esercitata",
               "cc:1218", "è tenuto al risarcimento del danno"),
         norma("Aver perso la causa non basta: bisogna provare l'errore e che, senza quell'errore, il risultato sarebbe stato probabilmente "
               "migliore. Nei casi di speciale difficoltà risponde solo per dolo o colpa grave.",
               "cc:2236", "se non in caso di dolo o di colpa grave")],
        esclusi=_FATTI + r"|superbonus|\w*bonus\b|cessione del credito|sconto in fattura|euro|amministrator|parcella|onorari|compenso",
        rimedio="richiesta di risarcimento al professionista e alla sua assicurazione",
        dati=("incarico e atti", "termine scaduto o errore commesso", "danno subito", "polizza del professionista"),
        sinonimi=("responsabilità professionale", "malpractice legale"),
        situazioni=("il mio vecchio avvocato ha fatto scadere il termine", "il commercialista ha sbagliato la dichiarazione",
                    "il notaio non ha visto l'ipoteca")),
    generale(
        "cons_prodotto_difettoso", _CONS, "prodotto o auto usata con difetti",
        (r"difett|guast|non funzion|rott[oa]\b|si e rott|vizi\b|garanzia|problem|chilometr\w*.{0,20}(?:scalat|fals|manomess|sbagliat|tarocc)|incidentat|scassat", r"comprat|acquist|venditor|negozio|concessionari|prodott|auto usata|macchina usata|telefon|elettrodomestic|(?<!interrogatorio di )garanzia"),
        [norma("Se ha comprato da un negozio o da un concessionario come consumatore, il venditore risponde dei difetti che si manifestano "
               "entro due anni dalla consegna (per l'usato il contratto può ridurli, ma non sotto un anno): riparazione o sostituzione e, se "
               "non si può, sconto o rimborso.",
               "dlgs206:133", "si manifesta entro due anni da tale momento",
               "dlgs206:133", "non inferiore ad un anno",
               "dlgs206:135bis", "il consumatore può scegliere tra riparazione e sostituzione",
               "dlgs206:135bis", "a ricevere una riduzione proporzionale del prezzo, o alla risoluzione del contratto"),
         norma("Se ha comprato da un privato i tempi sono stretti: il difetto va denunciato entro otto giorni dalla scoperta e la causa va fatta "
               "entro un anno dalla consegna.",
               "cc:1495", "se non denunzia i vizi al venditore entro otto giorni dalla scoperta",
               "cc:1495", "L'azione si prescrive, in ogni caso, in un anno dalla consegna")],
        esclusi=_FATTI + r"|firm\w* (?:una |la |come )?garan|euro|\bcasa\b|appartament|immobil|appalt|impresa|ristruttur|\blavori\b|affitt|(?:avviso|informazion\w*|firma|lettera) di garanzia|garanzi\w* (?:personal|bancari|ipotecari|patrimonial|real)|fideiuss|\bbanc|\bfigli|locazion|inquilin|caldaia|vetrina|bollett|rott[oa] (?:il|la|lo|un|una) (?:vetr|merce)|sigillo",
        rimedio="reclamo scritto al venditore",
        dati=("ricevuta e data di consegna", "venditore: negozio o privato", "quando ha scoperto il difetto"),
        dubbi=("Per l'usato venduto da un professionista la garanzia può essere ridotta per contratto, ma non sotto un anno: va letto il "
               "contratto.",),
        sinonimi=("garanzia legale", "auto usata difettosa"),
        situazioni=("l'auto usata si è rotta dopo un mese", "il negozio non vuole ripararmi il telefono", "ho comprato una cosa difettosa")),
    generale(
        "cons_bolletta", _CONS, "bolletta sbagliata o troppo alta",
        (r"bollett|fattura (?:della luce|del gas|dell acqua|del telefono)|conguagli", r"sbagliat|alt[aei]\b|contest|esagerat|error|reclam|non (?:e )?(?:giust|corrett|torna)|pag"),
        [norma("Si manda subito un reclamo scritto al fornitore, con la lettura del contatore: chi chiede i soldi deve provare i consumi.",
               "cc:2697", "Chi vuol far valere un diritto in giudizio deve provare i fatti che ne costituiscono il fondamento"),
         norma("Se non risponde, prima della causa bisogna fare la conciliazione: per luce, gas e acqua all'Autorità per l'energia, per il telefono a "
               "quella per le comunicazioni.",
               "dlgs206:141", "il tentativo obbligatorio di conciliazione nelle materie di competenza dell'Autorità per l'energia elettrica, il gas "
                              "e il sistema idrico",
               "dlgs206:141", "il tentativo obbligatorio di conciliazione nel settore delle comunicazioni elettroniche")],
        esclusi=_FATTI + r"|euro|prescri|condomin|inquilin|staccat|distacc",
        rimedio="reclamo scritto, conciliazione, poi causa",
        dati=("bollette e letture del contatore", "consumi degli anni prima", "reclamo e risposta"),
        dubbi=("Per i consumi vecchi può esserci la prescrizione breve: vanno controllate le date delle letture.",),
        lato="attivo",
        sinonimi=("reclamo al fornitore", "conguaglio della luce"),
        situazioni=("la bolletta della luce è altissima", "mi hanno mandato un conguaglio enorme", "minacciano di staccarmi la luce")),
    generale(
        "cons_volo", _CONS, "volo cancellato o in ritardo",
        (r"\bvol[oi]\b|aere[oi]\b|compagnia aerea|overbooking|imbarc", r"cancell|ritard|negat|rimbors|overbooking|persa|risarc|spett"),
        [norma("Per la cancellazione può scegliere fra il rimborso e un altro volo, e ha diritto all'assistenza: pasti e, se serve, albergo.",
               "reg261:8", "al passeggero è offerta la scelta tra", "reg261:9", "a pasti e bevande in congrua relazione alla durata "
                                                                                "dell'attesa"),
         norma("In più, se l'avviso è arrivato meno di due settimane prima e non c'erano circostanze eccezionali, spettano 250, 400 o 600 euro "
               "secondo la distanza.",
               "reg261:7", "250 EUR per tutte le tratte aeree inferiori o pari a 1 500 chilometri", "reg261:7", "400 EUR", "reg261:7", "600 EUR",
               "reg261:5", "almeno due settimane prima dell'orario di partenza previsto",
               "reg261:5", "è dovuta a circostanze eccezionali")],
        esclusi=_FATTI + r"|bagagl|\btreno\b",
        rimedio="reclamo scritto alla compagnia; poi causa davanti al giudice di pace",
        dati=("biglietto e carta d'imbarco", "messaggi della compagnia con l'ora", "ricevute di pasti e albergo"),
        dubbi=("Se il nuovo volo proposto aveva orari vicini a quello cancellato la somma può non spettare. Per il ritardo contano le ore "
               "all'arrivo.",),
        sinonimi=("compensazione pecuniaria del volo", "rimborso del biglietto aereo"),
        situazioni=("mi hanno cancellato il volo", "l'aereo è partito con cinque ore di ritardo", "non mi hanno fatto salire sull'aereo")),
    generale(
        "ass_non_paga", "assicurazioni", "assicurazione che non paga",
        (r"assicurazion|\bpolizza\b|compagnia assicur", r"non (?:mi |vuole |ha |ci )*(?:paga|pagat|risarc|rispond|offert)|rifiuta|ritard|quanto tempo"),
        [norma("Per un incidente stradale con danni alle cose l'assicurazione ha sessanta giorni per fare un'offerta o spiegare perché no; se ci "
               "sono feriti ne ha novanta. Dopo si può fare causa.",
               "dlgs209:148", "Entro sessanta giorni dalla ricezione di tale documentazione",
               "dlgs209:145", "può essere proposta solo dopo che siano decorsi sessanta giorni, ovvero novanta in caso di danno alla persona"),
         norma("Per le altre polizze attenzione ai tempi: i diritti si prescrivono in due anni, quindi va mandata subito una richiesta scritta.",
               "cc:2952", "si prescrivono in due anni dal giorno in cui si è verificato il fatto")],
        esclusi=_FATTI + r"|sulla vita",
        rimedio="diffida scritta all'assicurazione, poi negoziazione o mediazione e causa",
        dati=("polizza", "denuncia del sinistro e data", "risposte dell'assicurazione", "perizie e preventivi"),
        sinonimi=("liquidazione del sinistro", "rifiuto dell'indennizzo"),
        situazioni=("l'assicurazione non risponde", "ho avuto un incidente e non mi pagano", "l'assicurazione della casa rifiuta il danno")),
    generale(
        "app_lavori_fatti_male", "appalti", "lavori di ristrutturazione fatti male",
        (r"\blavori\b|ristruttur|impresa|ditta|idraulic|elettricist|piastrell|muratore|appaltator",
         r"fatt[io] male|mal fatt|disastr|difett|\bvizi\b|sbagliat|rovinat|non (?:ha )?finit|a meta|lasciat"),
        [norma("Va contestato subito per iscritto: i difetti si denunciano entro sessanta giorni dalla scoperta e la causa va fatta entro due "
               "anni dalla consegna dei lavori.",
               "cc:1667", "entro sessanta giorni dalla scoperta", "cc:1667", "si prescrive in due anni dal giorno della consegna dell'opera"),
         norma("Per i difetti gravi di un edificio la garanzia è di dieci anni, con denuncia entro un anno dalla scoperta.",
               "cc:1669", "nel corso di dieci anni dal compimento", "cc:1669", "entro un anno dalla scoperta")],
        resto=(norma("Se l'impresa chiede il saldo, può opporre i difetti denunciati in tempo.",
                     "cc:1667", "Il committente convenuto per il pagamento può sempre far valere la garanzia"),),
        esclusi=_FATTI + r"|superbonus|\w*bonus\b|cessione del credito|sconto in fattura|euro|dipendent|infortun|condomin",
        rimedio="denuncia scritta dei difetti; accertamento tecnico prima di far riparare",
        dati=("contratto o preventivo", "data di consegna dei lavori", "foto e perizia", "pagamenti fatti"),
        consigli=("prima di far riparare da altri, documentare tutto con foto e un tecnico.",),
        lato="attivo",
        sinonimi=("vizi dell'opera", "lavori mal eseguiti"),
        situazioni=("l'impresa ha rovinato il bagno", "i lavori sono pieni di difetti", "la ditta ha lasciato i lavori a metà")),
)
