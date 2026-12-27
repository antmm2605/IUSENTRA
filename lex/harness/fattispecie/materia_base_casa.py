"""Domande generali su casa, vicini, condominio, edilizia ed espropri (banco del 26/12/2026).

Base normativa (testo vigente): artt. 844, 872, 892, 894, 896, 1027, 1031, 1051, 1122-ter, 1126, 1138, 1575, 2051 c.c.; art. 63
disp. att. c.c.; art. 7 c.p.c.; artt. 614, 615-bis, 659 c.p.; art. 2 l. 431/1998; art. 27 l. 392/1978; artt. 27, 31, 36, 36-bis
d.P.R. 380/2001; artt. 37, 40, 54 d.P.R. 327/2001.
"""
from __future__ import annotations

from .domanda_generale import generale, norma

_CASA, _LOC, _PA = "diritti reali e condominio", "locazioni", "amministrativo"

SCHEDE = (
    generale(
        "prop_rumori_vicino", _CASA, "rumori e immissioni del vicino",
        (r"rumor|discotec\w*.{0,30}(?:sotto casa|vicin|accanto)|movida|schiamazz|musica (?:alta|a tutto volume)|baccano|chiasso|casino|fracasso|urla\b|puzz|odor[ei]|fumo\b|abbai|immission",
         r"vicin|condomin|sotto casa|piano di (?:sopra|sotto)|\bbar\b|locale|discotec|di notte|abbai|ristorant"),
        [norma("Può farli cessare se superano la normale tollerabilità, tenendo conto del luogo in cui vivete.",
               "cc:844", "se non superano la normale tollerabilità, avuto anche riguardo alla condizione dei luoghi"),
         norma("Fra vicini di casa la causa si fa davanti al giudice di pace; se i rumori disturbano il riposo delle persone possono essere "
               "anche un reato.",
               "cpc:7", "immobili adibiti a civile abitazione in materia di immissioni di fumo o di calore, esalazioni, rumori",
               "cp:659", "disturba le occupazioni o il riposo delle persone")],
        esclusi=r"chius\w* (?:il |la |un )?(?:mio |mia )?(?:locale|bar|attivita|negozio)|\d{1,2}/\d{1,2}/\d{4}|\blavor|dipendent",
        rimedio="diffida scritta, poi causa per far cessare le immissioni e chiedere i danni",
        dati=("orari e frequenza dei rumori", "testimoni, registrazioni, interventi delle forze dell'ordine", "regolamento di condominio"),
        consigli=("far misurare i rumori da un tecnico, nelle ore in cui disturbano: è la prova che conta di più.",),
        sinonimi=("immissioni rumorose", "vicino rumoroso"),
        situazioni=("il vicino tiene la musica alta", "il cane del vicino abbaia tutta la notte", "il bar sotto casa non mi fa dormire")),
    generale(
        "cond_moroso", _CASA, "condomino che non paga le spese",
        (r"condomin", r"non (?:pag|vers)|moros|arretrat", r"spes[ae]|quot[ae]|rate|cosa|che|come|amministrator"),
        [norma("L'amministratore può chiedere subito un decreto ingiuntivo immediatamente esecutivo, sulla base delle spese approvate, senza "
               "passare dall'assemblea.",
               "dispattcc:63", "l'amministratore, senza bisogno di autorizzazione di questa, può ottenere un decreto di ingiunzione "
                               "immediatamente esecutivo"),
         norma("Se il ritardo dura più di sei mesi può anche sospendere al condomino i servizi comuni che si possono separare.",
               "dispattcc:63", "In caso di mora nel pagamento dei contributi che si sia protratta per un semestre")],
        resto=(norma("Salvo dispensa dell'assemblea, deve agire entro sei mesi dalla chiusura dell'esercizio.",
                     "cc:1129", "entro sei mesi dalla chiusura dell'esercizio nel quale il credito esigibile è compreso"),),
        esclusi=r"\d{1,2}/\d{1,2}/\d{4}|mio cliente ha ricevuto|mi hanno|decreto ingiuntivo (?:notificat|ricevut)|impugn|delibera",
        rimedio="decreto ingiuntivo immediatamente esecutivo",
        dati=("bilancio e riparto approvati", "verbale dell'assemblea", "solleciti inviati"),
        sinonimi=("condomino moroso", "recupero spese condominiali"),
        situazioni=("un condomino non paga da un anno", "l'amministratore può staccare l'acqua a chi non paga",
                    "chi paga per il condomino moroso")),
    generale(
        "loc_durata", _LOC, "durata del contratto di affitto",
        (r"quanto dura|quando scade|\bdurata\b|quanti anni|quattro piu quattro|tre piu due|sei piu sei|4 ?\+ ?4|3 ?\+ ?2|6 ?\+ ?6",
         r"affitt|locazion|contratto di casa|negozio|quattro piu|tre piu|sei piu|\+"),
        [norma("Per la casa la durata minima è quattro anni, più altri quattro di rinnovo; con il canone concordato è tre anni più due.",
               "l431:2", "contratti di locazione di durata non inferiore a quattro anni, decorsi i quali i contratti sono rinnovati per un "
                         "periodo di quattro anni",
               "l431:2", "non possono avere durata inferiore ai tre anni", "l431:2", "il contratto è prorogato di diritto per due anni"),
         norma("Per negozi, uffici e laboratori la durata minima è sei anni.",
               "l392:27", "non può essere inferiore a sei anni")],
        esclusi=r"disdett|recess|sfratt|\d{1,2}/\d{1,2}/\d{4}|transitori|student|turistic|preavvis",
        dati=("uso dell'immobile", "tipo di contratto e data di registrazione"),
        dubbi=("Contratti transitori, per studenti e turistici hanno durate diverse: va letto il contratto.",),
        sinonimi=("durata della locazione", "contratto quattro più quattro"),
        situazioni=("che contratto di affitto conviene fare", "quando scade l'affitto del negozio", "posso affittare per un anno")),
    generale(
        "loc_proprietario_entra", _LOC, "ingresso del proprietario nella casa affittata",
        (r"proprietari|padrone di casa|locator", r"entra(?:re|to|)\b|chiavi|visitar|ispezion|ispezionar|accede"),
        [norma("No: finché dura l'affitto la casa è a disposizione dell'inquilino, e il proprietario deve garantirgli di viverci in pace.",
               "cc:1575", "garantirne il pacifico godimento durante la locazione"),
         norma("Entrare contro la sua volontà può essere violazione di domicilio, punita con la reclusione da uno a quattro anni.",
               "cp:614", "contro la volontà espressa o tacita di chi ha il diritto di escluderlo",
               "cp:614", "è punito con la reclusione da uno a quattro anni")],
        esclusi=r"\d{1,2}/\d{1,2}/\d{4}|sfratt|rilascio|abusiv",
        rimedio="accordo scritto sulle visite; diffida se entra senza permesso",
        dati=("clausole del contratto sulle visite", "episodi e testimoni"),
        dubbi=("Il contratto può prevedere visite concordate, per esempio per lavori urgenti o per mostrare la casa.",),
        sinonimi=("padrone di casa che entra", "visite del locatore"),
        situazioni=("il proprietario ha le chiavi ed entra quando vuole", "il padrone di casa vuole controllare l'appartamento",
                    "sono il proprietario: posso entrare a vedere la casa")),
    generale(
        "prop_abuso_del_vicino", _PA, "costruzione abusiva del vicino",
        (r"vicin|confinant", r"costrui|edific|abusiv|abuso|ampli|veranda|tettoia|muro", r"abusiv|abuso|senza (?:permess|autorizzazion|titolo|licenza)"),
        [norma("Può fare un esposto al Comune, che deve vigilare e, se l'opera è abusiva, ordinarne la demolizione.",
               "dpr380:27", "la vigilanza sull'attività urbanistico-edilizia nel territorio comunale",
               "dpr380:31", "ingiunge al proprietario e al responsabile dell'abuso la rimozione o la demolizione"),
         norma("Se l'opera le ha fatto danno può chiedere il risarcimento e, se sono state violate le distanze, anche l'abbattimento.",
               "cc:872", "Colui che per effetto della violazione ha subito danno deve esserne risarcito, salva la facoltà di chiedere la "
                         "riduzione in pristino")],
        esclusi=r"\d{1,2}/\d{1,2}/\d{4}",
        rimedio="esposto al Comune e, se c'è un danno, causa civile",
        dati=("foto e misure", "accesso agli atti sulla pratica edilizia", "distanza dal confine"),
        consigli=("chiedere prima al Comune copia della pratica edilizia del vicino con l'accesso agli atti.",),
        sinonimi=("abuso edilizio del vicino", "esposto al Comune"),
        situazioni=("il vicino ha alzato un piano senza permesso", "hanno costruito una tettoia abusiva", "il Comune non fa niente")),
    generale(
        "edil_sanatoria", _PA, "sanatoria di un abuso edilizio",
        (r"\bsana(?:re|to|toria|bile|no|)\b|condono|regolarizz", r"abus|edilizi|costru|veranda|tettoia|difformit|immobil|\bcasa\b"),
        [norma("Si chiede al Comune il permesso in sanatoria. Se l'opera è del tutto senza titolo, deve rispettare le regole sia di quando è "
               "stata fatta sia di oggi.",
               "dpr380:36", "conforme alla disciplina urbanistica ed edilizia vigente sia al momento della realizzazione dello stesso, sia al "
                            "momento della presentazione della domanda"),
         norma("Per le difformità parziali le condizioni sono più leggere: regole urbanistiche di oggi e requisiti edilizi del momento dei "
               "lavori.",
               "dpr380:36bis", "conforme alla disciplina urbanistica vigente al momento della presentazione della domanda, nonché ai "
                               "requisiti prescritti dalla disciplina edilizia vigente al momento della realizzazione")],
        esclusi=r"moros|sfratt|\d{1,2}/\d{1,2}/\d{4}|vicin",
        rimedio="permesso di costruire in sanatoria",
        dati=("titoli edilizi e planimetrie", "data dei lavori", "vincoli paesaggistici", "eventuale ordine di demolizione"),
        consigli=("far fare a un tecnico il confronto fra progetto approvato e stato reale prima di presentare la domanda.",),
        sinonimi=("accertamento di conformità", "sanatoria edilizia"),
        situazioni=("ho chiuso il balcone senza permesso", "voglio vendere ma c'è un abuso", "la planimetria non corrisponde alla casa")),
    generale(
        "espr_indennita", _PA, "indennità di esproprio",
        (r"espropri", r"quant|indennit|spett|val(?:e|ore)|\bpag|poco|opporm|contest|posso|terren|giardin|voglion|casa"),
        [norma("Se il terreno è edificabile, l'indennità è pari al suo valore di mercato; se non lo è, si guarda al valore agricolo e alle "
               "colture.",
               "dpr327:37", "è determinata nella misura pari al valore venale del bene",
               "dpr327:40", "in base al criterio del valore agricolo"),
         norma("Se la cifra non va bene si può fare opposizione alla stima davanti al giudice: il termine è breve, va controllato subito "
               "sull'atto ricevuto.",
               "dpr327:54", "opposizione alla stima")],
        esclusi=r"\d{1,2}/\d{1,2}/\d{4}|pignor|esecuzion|espropriazione forzata",
        rimedio="osservazioni nel procedimento, poi opposizione alla stima",
        dati=("destinazione urbanistica del terreno", "offerta ricevuta e data di notifica", "colture e fabbricati"),
        sinonimi=("esproprio per pubblica utilità", "opposizione alla stima"),
        situazioni=("il Comune vuole il mio terreno per una strada", "mi offrono troppo poco per l'esproprio", "ho ricevuto un avviso di esproprio")),
    generale(
        "prop_servitu", _CASA, "servitù di passaggio",
        (r"servitu|non ha (?:un |una |l )?(?:uscita|accesso|sbocco)|diritto di passaggio|passaggio sul (?:fondo|terreno)|passare sul (?:mio|suo|loro) (?:terreno|fondo)|fondo intercluso",),
        [norma("È il peso messo su un terreno a vantaggio di un altro terreno di un proprietario diverso: per esempio il diritto di passarci.",
               "cc:1027", "consiste nel peso imposto sopra un fondo per l'utilità di un altro fondo appartenente a diverso proprietario"),
         norma("Nasce da un accordo, dal testamento, dall'uso per molti anni o dal giudice: chi ha un terreno senza uscita sulla strada ha "
               "diritto di ottenere il passaggio.",
               "cc:1031", "Le servitù prediali possono essere costituite coattivamente o volontariamente",
               "cc:1031", "per usucapione o per destinazione del padre di famiglia",
               "cc:1051", "ha diritto di ottenere il passaggio sul fondo vicino")],
        esclusi=r"\d{1,2}/\d{1,2}/\d{4}|negatori|confessori|chius|impedi|cancello|sbarr|non mi fa",
        dati=("atti di provenienza dei terreni", "da quanto tempo si passa", "uscite sulla strada pubblica"),
        sinonimi=("diritto di passaggio", "passaggio coattivo"),
        situazioni=("devo passare sul terreno del vicino", "il mio terreno non ha uscita sulla strada", "passano da vent'anni sul mio fondo")),
    generale(
        "prop_alberi_confine", _CASA, "alberi vicino al confine",
        (r"alber[oi]|\brami\b|\bramo\b|radici|siepe|siepi|piante\b", r"confin|vicin"),
        [norma("Può piantarli solo alle distanze giuste: contano il regolamento e gli usi del posto; se mancano, tre metri dal confine per gli "
               "alberi alti.",
               "cc:892", "deve osservare le distanze stabilite dai regolamenti e, in mancanza, dagli usi locali",
               "cc:892", "tre metri per gli alberi di alto fusto"),
         norma("Se sono troppo vicini può chiedere che siano tolti; se i rami invadono il suo terreno può pretendere che siano tagliati.",
               "cc:894", "Il vicino può esigere che si estirpino gli alberi e le siepi",
               "cc:896", "può in qualunque tempo costringerlo a tagliarli")],
        resto=(norma("Le radici che entrano nel suo terreno può tagliarle lei stesso, salvi i regolamenti e gli usi locali.",
                     "cc:896", "può egli stesso tagliare le radici che si addentrano nel suo fondo"),),
        esclusi=r"\d{1,2}/\d{1,2}/\d{4}",
        rimedio="richiesta scritta, poi causa davanti al giudice",
        dati=("altezza e tipo degli alberi", "distanza misurata dal confine", "regolamento comunale", "da quanti anni sono lì"),
        dubbi=("Se gli alberi sono lì da più di vent'anni il vicino può avere acquisito il diritto di tenerli: va controllato.",),
        sinonimi=("distanza degli alberi", "rami del vicino"),
        situazioni=("i rami del vicino entrano nel mio giardino", "le radici rovinano il mio muro", "la siepe del vicino è sul confine")),
    generale(
        "cond_lastrico", _CASA, "spese del lastrico solare",
        (r"lastric|terrazz[ao] (?:condominial|di copertura)|tetto condominial",),
        [norma("Se lo usa in esclusiva uno solo, lui paga un terzo; gli altri due terzi li pagano i condomini che stanno sotto, in "
               "proporzione ai millesimi.",
               "cc:1126", "sono tenuti a contribuire per un terzo nella spesa delle riparazioni o ricostruzioni del lastrico",
               "cc:1126", "gli altri due terzi sono a carico di tutti i condomini dell'edificio o della parte di questo a cui il lastrico "
                          "solare serve")],
        esclusi=r"\d{1,2}/\d{1,2}/\d{4}|risarc|mediazion",
        dati=("chi usa il lastrico", "millesimi e colonne coperte", "tipo di lavori"),
        sinonimi=("terrazzo di copertura", "riparazione del lastrico"),
        situazioni=("il terrazzo all'ultimo piano perde", "devo pagare anche se non uso il terrazzo", "chi paga la guaina del tetto")),
    generale(
        "cond_bnb", _CASA, "bed and breakfast o affitto breve in condominio",
        (r"bed (?:and|e|&) ?breakfast|\bb ?(?:&|e|and) ?b\b|affitt[oi] brev|casa vacanz|airbnb|affittacamere", r"condomin|palazz|regolament|vicin|posso|vietar"),
        [norma("Di regola sì, nel suo appartamento può farlo: il regolamento approvato a maggioranza non può togliere i diritti che ha sulla "
               "sua casa.",
               "cc:1138", "Le norme del regolamento non possono in alcun modo menomare i diritti di ciascun condomino, quali risultano dagli "
                          "atti di acquisto e dalle convenzioni"),
         norma("Deve però leggere il regolamento e il suo atto di acquisto: un divieto accettato da tutti, per esempio nell'atto, vale.",
               "cc:1138", "quali risultano dagli atti di acquisto e dalle convenzioni")],
        esclusi=r"\d{1,2}/\d{1,2}/\d{4}|\btass|cedolare",
        dati=("regolamento e chi lo ha approvato", "atto di acquisto", "regole del Comune e della Regione"),
        consigli=("controllare anche gli adempimenti del Comune e della Regione prima di cominciare.",),
        sinonimi=("affitti brevi in condominio", "casa vacanze"),
        situazioni=("i condomini non vogliono il mio bed and breakfast", "il vicino affitta ai turisti", "l'assemblea può vietare gli affitti brevi")),
    generale(
        "rc_infiltrazioni", "responsabilità civile", "infiltrazioni d'acqua dal piano di sopra",
        (r"infiltraz|\bpiove\b|perdita d ?acqua|\bacqua\b|allagat|macchi[ae] di umid|umidita|tubatur|soffitto", r"piano di sopra|soffitto|vicin|condomin|appartament|\bcasa\b|di sopra|terrazz",
         r"a chi|chi (?:paga|risponde|mi risarcisce)|risarc|dann|rovinat|cosa|che facc|che poss|\bmi\b"),
        [norma("Paga chi ha in custodia la parte da cui arriva l'acqua: il proprietario del piano di sopra se la perdita è sua, il condominio "
               "se viene da una parte comune.",
               "cc:2051", "Ciascuno è responsabile del danno cagionato dalle cose che ha in custodia"),
         norma("Si libera solo se prova il caso fortuito, cioè un fatto imprevedibile.",
               "cc:2051", "salvo che provi il caso fortuito")],
        esclusi=r"\d{1,2}/\d{1,2}/\d{4}|impresa|appaltator|costruttor|venditor|bollett|idraulic|operai|stacc|chius",
        rimedio="lettera di richiesta danni, con avviso alle assicurazioni; poi accertamento tecnico",
        dati=("foto e preventivi", "origine della perdita", "polizza del condominio e del vicino"),
        consigli=("avvisare subito per iscritto vicino e amministratore e, se la causa non è chiara, chiedere un accertamento tecnico "
                  "prima di riparare.",),
        sinonimi=("danni da infiltrazioni", "perdita dal piano di sopra"),
        situazioni=("mi piove in casa dal terrazzo", "il bagno del vicino perde", "ho il soffitto rovinato dall'acqua")),
    generale(
        "rc_buca_stradale", "responsabilità civile", "caduta per una buca o per la strada rovinata",
        (r"\bbuc[ah]e?\b|tombin|marciapied|strada (?:dissestat|rovinat)|sono (?:cadut|inciampat|scivolat)|\bcadut[ao]\b", r"strad|marciapied|\bbuc|tombin|comune\b|supermercat|negozio"),
        [norma("Risponde chi ha in custodia la strada, di solito il Comune, oppure il negozio se è successo lì: deve provare il caso fortuito "
               "per non pagare.",
               "cc:2051", "Ciascuno è responsabile del danno cagionato dalle cose che ha in custodia, salvo che provi il caso fortuito"),
         norma("La richiesta di danni si prescrive in cinque anni, ma conviene farla subito, quando le prove ci sono ancora.",
               "cc:2947", "si prescrive in cinque anni dal giorno in cui il fatto si è verificato")],
        esclusi=r"tavolin|dehor|sedie|tavoli\b|ombrellon|occupat\w* (?:tutto )?(?:il|i) marciapied|\d{1,2}/\d{1,2}/\d{4}|\blavor|infortun|euro",
        rimedio="richiesta danni al custode, poi causa",
        dati=("luogo e ora esatti", "foto della buca", "testimoni e pronto soccorso"),
        dubbi=("Se la buca era grande e ben visibile il risarcimento può ridursi o mancare: conta l'attenzione di chi è caduto.",),
        sinonimi=("insidia stradale", "caduta in strada"),
        situazioni=("sono inciampato in un tombino", "sono caduta sul marciapiede rotto", "ho rotto la gomma in una buca")),
    generale(
        "priv_telecamera_casa", "protezione dei dati personali", "telecamera di sicurezza a casa",
        (r"telecamer|videosorveglian|videocitofon", r"balcon|\bcasa\b|cortil|giardin|cancell|condomin|scal[ae]|garage|vicin|privat|install|puntat"),
        [norma("Sì, per proteggere la sua casa, ma deve inquadrare solo i suoi spazi: riprendere la vita privata degli altri nelle loro case "
               "è reato.",
               "cp:615bis", "mediante l'uso di strumenti di ripresa visiva o sonora, si procura indebitamente notizie o immagini attinenti "
                            "alla vita privata"),
         norma("Per mettere telecamere sulle parti comuni del condominio serve invece il voto dell'assemblea.",
               "cc:1122ter", "Le deliberazioni concernenti l'installazione sulle parti comuni dell'edificio di impianti volti a consentire la "
                             "videosorveglianza su di esse sono approvate dall'assemblea")],
        esclusi=r"\d{1,2}/\d{1,2}/\d{4}|dipendent|lavorator|aziend|\blavoro\b|ufficio|garante",
        rimedio="installazione con inquadratura limitata; diffida se la telecamera del vicino riprende casa sua",
        dati=("che cosa si vede nell'inquadratura", "se è una parte comune", "chi può guardare le immagini"),
        consigli=("evitare di riprendere strada, pianerottolo comune e proprietà dei vicini.",),
        sinonimi=("telecamera sul balcone", "videosorveglianza privata"),
        situazioni=("il vicino ha una telecamera puntata sulla mia porta", "vorrei mettere una telecamera sulle scale",
                    "posso mettere la videosorveglianza nel cortile")),
)
