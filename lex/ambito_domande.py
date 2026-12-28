"""Ambito delle domande a Lex: che cosa è chiaramente vita di tutti i giorni e che cosa riguarda lo studio o il diritto.

Regole deterministiche condivise dalla chat (risposta «fuori ambito» immediata, senza ricerche negli archivi: collaudo
del 07/12/2026, Q125) e dalla chiamata a voce (risposta onesta in un secondo invece di Lex AI: scelta dell'avvocato
del 25/12/2026). Nel dubbio la domanda resta dello studio: basta una parola del diritto o dello studio perché vada
alle ricerche di Lex, che non vengono mai saltate per una domanda giuridica detta con parole comuni.
"""
from __future__ import annotations

import re
import unicodedata

# Vita di tutti i giorni: cucina, meteo, sport, svago, auto, animali, salute, regali, cultura generale.
_VITA_QUOTIDIANA = re.compile(
    r"\b(?:ricett\w*|cucin\w*|carbonara|lasagn\w*|pizza|torta|dolce al|meteo|previsioni del tempo|che tempo fa\w*|"
    r"oroscopo|barzellett\w*|partita|campionato|calcio|formula 1|serie tv|film da vedere|canzone|poesia su|"
    r"vacanz\w*|itinerario|dieta|allenament\w*|"
    # Chiamata a voce del 25/12/2026: «domani vado al lavaggio, a piedi o in macchina?».
    r"lavaggio|autolavaggio|lavare la macchina|lavare l auto|benzinaio|fare benzina|gomme|tagliando|"
    r"a piedi o in (?:macchina|auto|bici\w*|moto\w*)|in (?:macchina|auto|bici\w*|moto\w*) o a piedi|"
    r"veterinari\w*|palestra|supermercat\w*|fare la spesa|farmacia|mal di testa|raffreddore|febbre|"
    r"cena|pranzo|colazione|aperitivo|cuocere|regal\w*|compleanno|anniversari\w*|capitale d\w*|chi ha vinto|traffico|"
    # Acquisti (prova a voce del 26/12/2026): «dove posso comprare un caricabatterie per il telefono?».
    r"dove (?:posso|potrei|si puo|si|conviene) (?:comprar\w*|compra|acquistar\w*|acquista)|caricabatteri\w*|"
    r"carica ?batteri\w*|carico a batteria|negozi(?:o|etto|etti)?)\b")

# Diritto, studio e software: una sola di queste parole e la domanda non è mai «vita quotidiana».
_DIRITTO_O_STUDIO = re.compile(
    r"\b(?:contratt\w*|risarc\w*|dann\w*|responsabil\w*|causa|cause|giudic\w*|tribunal\w*|sentenz\w*|norma\w*|legge|"
    r"leggi|articol\w*|art|fascicol\w*|client\w*|pratic\w*|scadenz\w*|termin\w*|ricors\w*|denunc\w*|querel\w*|"
    r"sinistr\w*|intossica\w*|ristorante|locale|fornitor\w*|dipendent\w*|lavor\w*|diritt\w*|privacy|marchio|"
    r"copyright|autore|sponsor\w*|biglietto|agenzia|tour operator|pacchetto turistico|"
    r"udienz\w*|pec|avvocat\w*|cancelleri\w*|notific\w*|deposit\w*|atto|atti|citazion\w*|decreto|ingiunzion\w*|"
    r"precetto|pignorament\w*|process\w*|feriale|sospension\w*|multa|multe|sanzion\w*|contravvenzion\w*|verbale|"
    r"incident\w*|assicura\w*|polizz\w*|rimbors\w*|eredit\w*|successione|testament\w*|separazion\w*|divorz\w*|"
    r"affidament\w*|mantenimento|condomin\w*|affitt\w*|locazion\w*|sfratt\w*|licenzi\w*|stipendi\w*|tass\w*|"
    r"impost\w*|fisc\w*|tribut\w*|iva|inps|pension\w*|reato|reati|polizia|carabinier\w*|notai\w*|propriet\w*|"
    r"usucapion\w*|confin\w*|terren\w*|muro|muri|vicin\w* di casa|il vicino|i vicini|del vicino|dei vicini|appello|"
    r"cassazione|prescrizion\w*|compens\w*|parcell\w*|onorar\w*|fattur\w*|preventiv\w*|agenda|appuntament\w*|"
    r"impegn\w*|societ\w*|sociale|stupefacent\w*|droga|obblig\w*|vietat\w*|ho diritto|abbiamo diritto|e legale|"
    r"cosa (?:posso|devo|dovrei|possiamo) fare|cosa faccio|si puo (?:fare|chiedere|denunciare)|puo vietar\w*|"
    r"puo obbligar\w*|iusentra|impostazion\w*|software|programma|menu|pulsante|schermat\w*|"
    # Acquisti con una questione del consumatore: «il negozio non mi cambia il caricabatterie in garanzia».
    r"garanzi\w*|difett\w*|restitu\w*|consumator\w*|contributo unificato)\b")

# Questioni di diritto dette con parole comuni («incidente… a chi chiede i danni?», «multa… posso fare ricorso?»): la
# domanda è per Lex AI anche quando nomina «il cliente» senza dire chi è (prova a voce del 25/12/2026).
_QUESTIONE_GIURIDICA = re.compile(
    r"\b(?:risarc\w*|dann\w*|responsabil\w*|incident\w*|sinistr\w*|multa|multe|sanzion\w*|contravvenzion\w*|"
    r"ricors\w*|denunc\w*|querel\w*|reato|reati|contratt\w*|eredit\w*|successione|testament\w*|separazion\w*|"
    r"divorz\w*|affidament\w*|mantenimento|condomin\w*|affitt\w*|locazion\w*|sfratt\w*|licenzi\w*|stipendi\w*|"
    r"usucapion\w*|prescrizion\w*|recesso|garanzi\w*|rimbors\w*|indennizz\w*|diffamazion\w*|impugna\w*|"
    r"ho diritto|ha diritto|e legale|cosa rischia|cosa rischio)\b")


# Termini di legge chiesti in generale («quanto tempo ho per fare appello?»): la risposta è la norma, non una scadenza
# dello studio (prova del 26/12/2026: rispondeva con la scadenza di un'altra pratica).
_ATTO_CON_TERMINE = (
    r"(?:impugn\w*|appell\w*|oppo(?:rre|rmi|rsi|rci|sizion\w*)|ricors\w*|ricorrere|cassazione|reclam\w*|"
    r"licenziament\w*|decreto ingiuntivo|ingiunzion\w*|querel\w*|sfratt\w*|multa|multe|costitui\w*|prescri\w*|"
    r"decaden\w*|riassu\w*|precett\w*|pignorament\w*|comparsa|disdetta|recedere|recesso|"
    r"ammissione al passivo|accettare l eredita|rinunci\w* all eredita)")
_CHIEDE_TERMINE = re.compile(
    r"\b(?:entro quan\w+|(?:in )?quanto tempo|quanti giorni|(?:che|quale|quali) termin\w+|qual e il termine|"
    r"quali sono i termini|quando si prescriv\w*)\b")
_SCADE_IL_TERMINE = re.compile(r"\bquando scad\w* (?:il termine|i termini) (?:per|di)\b")
_CON_ATTO = re.compile(rf"\b{_ATTO_CON_TERMINE}\b")
# Parole che legano la domanda allo studio: una pratica, un giorno, quanto manca a una scadenza già in calendario.
_LEGATA_ALLO_STUDIO = re.compile(
    r"\b(?:rg|r g|pratic\w*|fascicol\w*|scadenz\w*|agenda|impegn\w*|quest\w*|quell\w*|ancora|manca\w*|rest(?:a|ano)|"
    r"oggi|domani|dopodomani|ieri|settiman\w*|lunedi|martedi|mercoledi|giovedi|venerdi|sabato|domenica|liber\w*|"
    r"(?<![\d/])\d{1,6}/\d{4})\b")


# Una questione di diritto chiesta in generale («il datore non paga lo stipendio, il lavoratore può dimettersi?»): il modo di
# chiedere di chi vuole sapere che cosa dice la legge, non quali dati ha lo studio (prova del 26/12/2026).
_MODO_DI_CHIEDERE = re.compile(
    r"\b(?:che differenza|qual e la differenza|(?:che )?cos e|cosa (?:si )?(?:rischi\w*|posso|puo|possiamo|devo|deve|dobbiamo|succede|sono|fa|ottengo)|quant\w+(?: \w+)? (?:devo|deve|dobbiamo)|e giusto|"
    r"che (?:posso|possiamo|devo|dobbiamo) fare|(?:cosa|che) (?:ci )?succede|che facciamo|che faccio|che si fa|come (?:si|posso|possiamo|faccio|facciamo|chiedo|chiediamo|rispondo|mi tutelo|"
    r"funziona|mi difendo|ci difendiamo|lo difend\w*|la difend\w*)|si puo|puo|posso|possiamo|(?:ho|ha|abbiamo|hanno) diritto|"
    r"quali sono|quanto (?:costa|dura|vale|ci vuole)|che valore|non (?:mi )?(?:risponde|rispondono)|"
    r"spett(?:a|ano)|conviene|a chi|chi (?:paga|risponde|mi risarcisce|eredita)|e (?:valid|null|legal|legittim|possibil|obbligatori)\w*|e reato|quando (?:si|serve|servono|spetta|spettano|me l[oa] rid\w*))\b")
# Materie che si aggiungono a quelle di _QUESTIONE_GIURIDICA, e richieste che invece riguardano i lavori dello studio.
_ALTRE_MATERIE = re.compile(
    r"\b(?:dimission\w*|dimett\w*|inquilin\w*|conduttor\w*|vicino|vicini|distanz\w*|pignora\w*|precett\w*|"
    r"decreto ingiuntivo|titolo esecutivo|liquidazione giudiziale|fallit\w*|fallimento|garante|privacy|caparra|usufrutt\w*|"
    r"cartell\w* (?:esattorial\w*|di pagamento)|avvis\w* di accertamento|arrestat\w*|arresto|testament\w*|patrocinio|"
    r"servitu|donazion\w*|comporto|mobbing|malattia|infortuni\w*|tar|querelat\w*|denunciat\w*|debit\w*|credit\w*|"
    # Banco del 26/12/2026: 95 domande comuni su 156 finivano in una ricerca nello studio.
    r"patteggi\w*|messa alla prova|rito abbreviato|parte civile|ordin\w* di protezione|negoziazione assistita|mediazione|"
    r"permesso di (?:soggiorno|costruire)|espulsion\w*|cittadinanza|abus\w* edilizi\w*|esproprio|espropri\w*|concors\w*|"
    r"gar[ae] d appalto|accesso agli atti|soci|socio|srl|societa|banca|banche|mutu\w*|interessi|centrale rischi|bonific\w*|"
    r"bollett\w*|marchi\w*|vol[oi] (?:cancellat\w*|in ritardo)|patente|notai\w*|telecamer\w*|rumor\w*|figl[ioae]|bambin\w*|"
    r"convivent\w*|matrimoni\w*|coniug\w*|proprietar\w*|abusiv\w*|sentenz\w*|appello|cassazione|giudice|causa|cause|"
    r"testimon\w*|prova|prove|dann[oi]|risarciment\w*|tamponat\w*|incidente|scrittura privata|comparsa di (?:risposta|costituzione)|memori\w* (?:integrativ\w*|171\w*|183)|"
    r"contributo unificato|ingiunzion\w*|omicidi\w*|reat[oi]|preavvis\w*|affitt\w*|stipendi\w*|non (?:mi|ci|lo|la|li) paga\w*|smess\w* di pagare|inps|tradit\w*|sequestr\w*|ipotec\w*|firm\w*|penale|clausol\w*|comodato|assegn\w*|legge|leggi)\b")
_LAVORO_DELLO_STUDIO = re.compile(
    r"\b(?:telefon\w*|chiamar\w*|email|mail|pec|indirizzo|recapit\w*|codice fiscale|partita iva|a che punto|novita|udienz\w*|"
    r"appuntament\w*|document\w*|fattur\w*|preventiv\w*|parcell\w*|onorari\w*|compens\w*|deposit(?:a|are|ato|ati)|"
    r"legg(?:i|imi|ere|ermi|erle|ilo|ila|imelo)|mand\w*(?! via)|"
    r"(?:cerc|trov|apr|mostr|segn(?!alat)|fiss|aggiung|prepar|scriv|redig|invi)\w*)\b")


def piano(testo: str) -> str:
    """Minuscole, senza accenti e senza punteggiatura (la barra resta: «RG 12/2026»)."""
    t = unicodedata.normalize("NFKD", str(testo or "").lower().replace("’", "'"))
    t = "".join(c for c in t if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^a-z0-9/]+", " ", t).split())


def tocca_diritto_o_studio(testo: str) -> bool:
    """La domanda nomina il diritto, lo studio o il software: non è mai vita quotidiana."""
    return bool(_DIRITTO_O_STUDIO.search(piano(testo)))


# «Ci vado a piedi o in macchina?» è una scelta di tutti i giorni anche se nomina il cane, l'auto o la strada.
_COME_CI_VADO = re.compile(r"\b(?:a piedi|in (?:macchina|auto|bici|moto|treno|autobus)) o (?:a piedi|in (?:macchina|auto|bici|moto|treno|autobus))\b")


def estranea_allo_studio(testo: str) -> bool:
    """Vita di tutti i giorni detta con parole sue e nessuna parola del diritto o dello studio.

    «La palestra non mi fa disdire l'abbonamento», «posso regalare la casa a mio figlio?» nominano cose di tutti i giorni
    ma hanno una scheda di legge: non sono vita quotidiana (prova sulla strada completa della voce, 26/12/2026)."""
    t = piano(testo)
    if not t or not _VITA_QUOTIDIANA.search(t) or _DIRITTO_O_STUDIO.search(t):
        return False
    if _COME_CI_VADO.search(t) and str(testo).rstrip().endswith("?"):
        return True
    from .harness.fattispecie.materia_base import scheda_di_base
    from .harness.voci_vicine import certo_di_diritto, storia_vicina

    return not scheda_di_base(testo) and not storia_vicina(testo) and not certo_di_diritto(testo)


def termine_di_legge(testo: str) -> bool:
    """Un termine di legge chiesto in generale: «entro quando si impugna un licenziamento?»."""
    t = piano(testo)
    return bool(_CHIEDE_TERMINE.search(t) and _CON_ATTO.search(t)) and not _LEGATA_ALLO_STUDIO.search(t)


def termine_di_un_atto(testo: str) -> bool:
    """«Quando scade il termine per l'opposizione?»: prima lo scadenziario; se non c'è quell'atto, la legge."""
    t = piano(testo)
    return bool(_SCADE_IL_TERMINE.search(t) and _CON_ATTO.search(t)) and not _LEGATA_ALLO_STUDIO.search(t)


def questione_in_generale(testo: str) -> bool:
    """Una questione di diritto chiesta in generale, senza una pratica, un giorno o un lavoro dello studio: risponde la
    legge («il mio cliente è stato querelato, che facciamo?»). Chi chiama controlla che non ci sia il nome di un cliente."""
    # «Posso disdire l'affitto prima della scadenza?» parla della fine del contratto, non di una scadenza dello studio.
    t = piano(testo).replace(" prima della scadenza", "")
    # «Come si manda la disdetta?», «quando si deposita la comparsa?», «devo ancora mantenerlo?»: chiedono la regola.
    t = re.sub(r"\b(come|quando|dove|cosa) si (?:manda\w*|deposita\w*|scriv\w*|prepara\w*|redig\w*|cerca\w*|trova\w*)", r"\1 si fa", t)
    # «Quanto mi deve ancora il cliente?» invece è il credito dello studio.
    t = re.sub(r"(?<!\bmi )(?<!\bci )\b(dev\w+|poss\w+|puo) ancora\b", r"\1", t)
    # «Mi hanno sequestrato il telefono»: il telefono è la cosa, non una chiamata da fare.
    t = re.sub(r"\b(sequestrat\w*|rubat\w*|perquisit\w*|controll\w*)((?: \w+){0,2}) (?:telefon\w*|mail|email)\b", r"\1\2", t)
    return (bool(_MODO_DI_CHIEDERE.search(t)) and bool(_QUESTIONE_GIURIDICA.search(t) or _ALTRE_MATERIE.search(t))
            and not _LEGATA_ALLO_STUDIO.search(t) and not _LAVORO_DELLO_STUDIO.search(t))


# Battute della conversazione e domande su un lavoro in corso: anche se somigliano a una voce di legge non lo sono.
_CONVERSAZIONE = re.compile(
    r"^(?:lex )?(?:da dove|che oggetto|di quale|di chi|quale de\w*|nessun\w*|scus\w*|buon\w*|certo|si|no|ok|bene|grazie|ecco|mi dica|la ascolto|"
    r"allora|aspett\w*|ripet\w*|per (?:quale|che) (?:data|giorno)|vuole che)\b|\bcome (?:sta andando|va|procede)\b|\bscade il termine\b|\bvalore della causa\b|\b(?:mi|glie|ce) l[oaie]\b(?! facc| fa\b| fanno\b)")
# Le stesse parole dei lavori di studio, ma raccontate: «mi scrive di continuo», «ho trovato lavoro», «usa i miei documenti».
_RACCONTATO = re.compile(
    r"\b(?:ho|ha|hanno|abbiamo) (?:trovat|cercat|mandat|scritt|apert|inviat|mostrat|fissat)\w*|\bmi (?:manda|scrive|scrivono|mandano)\b|"
    r"\bapri\w* (?:una|la|un|un altra) (?:finestra|porta|attivita|bar|locale|ditta|societa|partita iva|azienda|impresa|negozio|srl|ristorante|pizzeria|studio)|\bdocument\w* servono\b|"
    r"\b(?:i )?miei documenti\b|\bpers\w* l udienza\b|\b(?:mancante|mancanti)\b")
_PAROLE_DI_UNA_QUESTIONE = (5, 25)


def puo_essere_una_questione(testo: str) -> bool:
    """La frase può raccontare una questione di diritto con parole non previste («mi hanno occupato la casa al mare»): non
    nomina lavori o scadenze dello studio, non è vita quotidiana né una battuta. Chi chiama controlla il significato."""
    t = piano(testo)
    minimo, massimo = _PAROLE_DI_UNA_QUESTIONE
    if not minimo <= len(t.split()) <= massimo:
        return False
    t = _RACCONTATO.sub(" ", t)
    return (not _LEGATA_ALLO_STUDIO.search(t) and not _LAVORO_DELLO_STUDIO.search(t) and not re.search(r"\b(?:cancelleri\w*|comparsa|bozz\w*)\b", t)
            and not _VITA_QUOTIDIANA.search(t) and not _CONVERSAZIONE.search(t))


_CAPITATO_A_CHI_PARLA = re.compile(r"\b(?:mi|ci|mi[oa]|miei|mie|nostr[oaie]|ho|abbiamo|controparte|altra parte|"
                                  r"sono (?:stat|cadut|scivolat|inciampat|rimast|finit)[oa])\b")


# «Mi hanno sequestrato il telefono», «un cliente mi ha pagato con un assegno scoperto»: è successo qualcosa a qualcuno. Le
# cose dello studio (udienze, PEC, pratiche, appuntamenti) e le domande («chi mi ha chiamato?») restano allo studio.
_FATTO_ACCADUTO = re.compile(
    r"\b(?:ha|hanno|ho|abbiamo|e|sono|era|aveva|avevano) (?:stat[oaie] |non |mai |gia |anche |solo )*(?:\w+ )?\w*(?:at|it|ut|es|ess|ert|ort|ott|int|ost|unt|ist|est|olt|ars|ers|ors|int|att)[oaie]\b")
_COSE_DELLO_STUDIO = re.compile(
    r"\b(?:udienz\w*|appuntament\w*|scadenz\w*|agenda|impegn\w*|pec|email|mail|pratic\w*|fascicol\w*|deposit(?:at|ar)\w*|cancelleri\w*|parcell\w*|bozz\w*|comparsa|memori[ae]|"
    r"lex|gestionale|promemoria|rg|oggi|domani|ieri|settiman\w*|lunedi|martedi|mercoledi|giovedi|venerdi|sabato|domenica)\b")
_DOMANDA_DI_DATI = re.compile(r"^(?:e )?(?:chi|cosa|che|quando|quanti|quante|quale|quali|dove|a che|di chi|legg\w*|cerc\w*|apr\w*|mostr\w*|trov\w*|dimmi|mi dic\w*|"
                              r"aggiung\w*|fiss\w*|segn\w*|ricord\w*|chiam\w*|scriv\w*|mand\w*|prepar\w*)\b")


# «Prepara una lettera per l'inquilino che non paga», «mi leggi il contratto di affitto?»: un lavoro da fare, non un fatto.
_ORDINE = re.compile(
    r"^(?:lex )?(?:per favore )?(?:mi |ci |me l[oa] )?(?:puoi |puo |potrebbe |potresti )?(?:legg(?:i|a|imi|ere|ermi)|prepar(?:a|i|ami|are|armi)|"
    r"scriv(?:i|a|imi|ere|ermi)|redig(?:i|a|imi|ere|ermi)|apr(?:i|a|imi|ire|irmi)|cerc(?:a|hi|ami|are|armi)|trov(?:a|i|ami|are|armi)|"
    r"mostr(?:a|i|ami|are|armi)|mand(?:a|i|ami|are|armi)|invi(?:a|ami|are|armi)|aggiung(?:i|a|ere)|fiss(?:a|i|ami|are|armi)|segn(?:a|i|ami|are|armi)|"
    r"chiam(?:a|i|ami|are|armi)|ricord(?:a|i|ami|are|armi))\b")
# «Elimina la scadenza di lunedì», «puoi spostare l'appuntamento?»: un lavoro sull'agenda. «Annullare un'udienza è possibile?» no.
_VERBI_AGENDA = r"(?:elimin|cancell|spost|togl|rinvi|modific|annull|anticip|posticip|complet|chiud)"
_ORDINE_AGENDA = re.compile(
    rf"^(?:lex )?(?:per favore )?(?:mi |ci )?(?:{_VERBI_AGENDA}(?:a|i|ami|imi)|(?:puoi|puo|potrebbe|potresti) {_VERBI_AGENDA}(?:are|ere|armi|ermi))\b"
    r".{0,40}\b(?:scadenz\w*|appuntament\w*|impegn\w*|udienz\w*|promemoria|attivita|agenda)\b")


def ordina_un_lavoro(testo: str) -> bool:
    """La frase chiede a Lex di fare qualcosa («mi leggi…», «prepara…»): il modello di decisione non la porta alla legge."""
    t = piano(testo)
    return bool(_ORDINE.search(t) or _ORDINE_AGENDA.search(t))


def racconto_di_un_fatto(testo: str) -> bool:
    """La frase racconta un fatto capitato a chi parla o a una persona vicina, senza nominare i lavori dello studio.
    Chi chiama controlla che somigli a una questione di diritto."""
    t = piano(testo)
    minimo, massimo = _PAROLE_DI_UNA_QUESTIONE
    return (minimo <= len(t.split()) <= massimo and bool(_CAPITATO_A_CHI_PARLA.search(t)) and bool(_FATTO_ACCADUTO.search(t))
            and not (_COSE_DELLO_STUDIO.search(t) or _DOMANDA_DI_DATI.search(t) or _CONVERSAZIONE.search(t)
                     or str(testo).rstrip().endswith("?")))


def sulle_cose_dello_studio(testo: str) -> bool:
    """Nomina l'agenda, la posta, i fascicoli, un numero di ruolo o un giorno: può chiedere i dati dello studio."""
    t = piano(testo)
    return bool(_COSE_DELLO_STUDIO.search(t.replace("scadenz", "")) or re.search(r"\d+/\d{2,4}", t))


def della_conversazione(testo: str) -> bool:
    """Una battuta della telefonata o un seguito («quella dell'appello quando scade?»)."""
    t = piano(testo)
    return bool(_CONVERSAZIONE.search(t) or re.match(r"(?:e |quell[oaie] |quest[oaie] )", t))


def _racconto_con_domanda(testo: str) -> bool:
    """Prima il fatto, poi la domanda: «mio marito ha perso lo stipendio alle macchinette, posso riavere qualcosa?»."""
    fatto, virgola, _ = str(testo).rpartition(",")
    return bool(virgola) and len(fatto.split()) >= 4 and bool(_CAPITATO_A_CHI_PARLA.search(piano(testo)))


def puo_essere_raccontata(testo: str) -> bool:
    """Una frase abbastanza lunga che non fa solo una domanda, non dà un ordine e non cita un numero di ruolo: può raccontare un
    fatto di diritto anche se nomina un giorno o un cliente. Chi chiama controlla che il modello ne sia certo."""
    t = piano(testo)
    minimo, massimo = _PAROLE_DI_UNA_QUESTIONE
    return (minimo - 1 <= len(t.split()) <= massimo + 5 and not re.search(r"\d+/\d{2,4}|\brg\b", t)
            and ("?" not in str(testo) or _racconto_con_domanda(testo))
            and not (_DOMANDA_DI_DATI.search(re.sub(r"^(?:lex )?(?:per favore )?(?:mi|ci) (?=\w+i\b)", "", t))
                     or _CONVERSAZIONE.search(t)))


def chiede_allo_studio(testo: str) -> bool:
    """Una domanda sui dati dello studio («che impegni ho domani?»), un ordine o una battuta della conversazione."""
    t = piano(testo)
    return bool(_DOMANDA_DI_DATI.search(t) or _CONVERSAZIONE.search(t)
                or re.search(r"\b(?:agenda|impegn\w*|appuntament\w*|udienz\w*|fascicol\w*|rg|gestionale|promemoria)\b", t))


def storia_con_una_regola(testo: str) -> bool:
    """Un fatto capitato a chi parla che ha già la sua scheda di legge («il corriere non mi ha mai consegnato il telefono»):
    va alla legge anche se nomina cose che lo studio tratta ogni giorno (telefono, documenti, clienti, scadenza)."""
    t = piano(testo).replace(" prima della scadenza", "")
    if not _CAPITATO_A_CHI_PARLA.search(t) or _LEGATA_ALLO_STUDIO.search(t) or _CONVERSAZIONE.search(t):
        return False
    from .harness.fattispecie.materia_base import scheda_di_base

    return bool(scheda_di_base(testo))


# «La notifica via PEC è arrivata alle ventitré: quando si considera perfezionata?», «il conduttore ha sanato la morosità in
# udienza: la convalida si può ancora ottenere?»: la domanda di un collega sulla regola. Nomina udienze, PEC e atti, ma non
# una pratica, un giorno o una cosa «nostra» (banco del 27/12/2026: finivano fra i dati dello studio).
_PARTE_O_ATTO = re.compile(
    r"\b(?:conduttor\w*|locator\w*|convenut\w*|attore|attrice|creditor\w*|debitor\w*|imputat\w*|indagat\w*|persona offesa|parte civile|"
    r"testimon\w*|teste|testi|ctu|consulente (?:tecnico|d ufficio)|giudic\w*|lavorator\w*|datore|coniug\w*|ered[ei]|condomin\w*|assemblea|amministrator\w*|"
    r"notific\w*|sentenz\w*|ordinanz\w*|precett\w*|pignorament\w*|convalid\w*|opposizion\w*|appell\w*|cassazione|ricors\w*|citazion\w*|comparsa|"
    r"memori[ae]|decret\w*|querel\w*|accertament\w*|cartell\w*|ipotec\w*|sequestr\w*|prescrizion\w*|contumac\w*|procura|mandato|"
    r"liquidazione giudiziale|fallimento|concordato|curatore|contratt\w*|clausol\w*|locazion\w*|appalt\w*|compravendit\w*|preliminare|testament\w*|donazion\w*|"
    r"dimission\w*|licenziament\w*|naspi|tfr|soci[oa]?|agente|separazion\w*|divorzi\w*|mantenimento|legittimari\w*|legato|usufrutt\w*|servitu|marchi[oa]?|"
    r"garanzia|fideiussion\w*|assegno|patteggiament\w*|intercettazion\w*|sublocazion\w*|verbale)\b")
# «La memoria di Bianchi», «il ricorso contro Verdi»: un cognome dice che si parla di una pratica, non della regola.
_CON_UN_COGNOME = re.compile(
    r"\b(?:di|contro|per|con|del signor|della signora|dell avvocat[oa]) (?!(?:Cassazione|Stato|Appello|Assise|Pace|Entrate|Strada|Lavoro|Famiglia|"
    r"Giustizia|Riscossione|Codice|Legge|Decreto|Italia|Europa|Roma|Milano|Napoli|Torino|TAR|INPS|INAIL|IVA|IMU|TFR|PEC|CTU)\b)[A-ZÀ-Ý][a-zà-ÿ]{2,}")
_CHIEDE_LA_REGOLA = re.compile(
    r"\b(?:si (?:puo|possono|deve|devono|considera\w*|perde|estingue|prescrive|interrompe|sospende|calcola|propone|impugna|notifica|introduce|converte)|"
    r"puo|possono|deve|devono|quando si|da quando|entro quando|entro quanto|e (?:null|valid|inefficac|inammissibil|tardiv|ammissibil|obbligatori|necessari|legittim|opponibil|impugnabil)\w*|"
    r"possiamo (?:ancora )?(?:impugn|eccep|oppor|chied|agi|ottener|contest|pignor|sequestr|revoc|recede|risolv|appell|ricorr|esclud|util|prov|far valere)\w*|"
    r"e ancora (?:valid|efficac|dovut|impugnabil|in tempo)\w*|chi (?:eredita|risponde|paga|sopporta|deve|puo)|quanto (?:dura|tempo ha)|contro chi|davanti a (?:chi|quale)|"
    r"(?:va|vanno) (?:\w+ )?(?:notificat|depositat|propost|chiest|impugnat|iscritt|indicat|allegat|sentit|citat|eccepit|provat|dedott|fatt|"
    r"rinnovat|integrat|riassunt|dichiarat|comunicat|pagat|versat|trascritt|registrat|sospes|dispost|motivat|res[oaie]\b)\w*|"
    r"(?:da|danno|ha|hanno) diritto|spetta\w*|ale|decorr\w*|scioglie|estingue|risponde|che (?:rimedio|azione|termine|effetto|succede)|quale (?:azione|rimedio|termine|giudice)|che cosa (?:succede|comporta))\b")
_DELLO_STUDIO = re.compile(
    r"\b(?:rg|r g|pratic\w*|fascicol\w*|agenda|impegn\w*|appuntament\w*|gestionale|promemoria|oggi|domani|dopodomani|ieri|settiman\w*|"
    r"lunedi|martedi|mercoledi|giovedi|venerdi|sabato|domenica|prossim\w*|abbiamo ricevuto|e arrivat[oa] (?:una|un|la) (?:pec|mail|email)|mi (?:dica|dici|dice|legg[aei]|trov[ai]|cerc[ahi]\w*|apr[aei]|mostr[ai]|mand[ai]|prepar[ai]|deve|devono)|"
    r"(?:cerc|trov|apr|mostr|fiss|aggiung|prepar|scriv|redig|invi|mand)(?:a|i|ami|imi|are|ere|ire))\b|\d+/\d{2,4}")


def questione_di_procedura(testo: str) -> bool:
    """La domanda di un avvocato sulla regola: una parte o un atto del processo e «si può», «da quando», «è nullo»."""
    t = piano(testo)
    return ("?" in str(testo) and 6 <= len(t.split()) <= 40 and bool(_PARTE_O_ATTO.search(t)) and bool(_CHIEDE_LA_REGOLA.search(t))
            and not _DELLO_STUDIO.search(t) and not _CON_UN_COGNOME.search(str(testo)))


# «Compenso per un decreto ingiuntivo da ottomila euro», «quanto chiedo per un ricorso al TAR?»: l'avvocato vuole la propria
# parcella (D.M. 55/2014), non la regola sul decreto o sul ricorso. «Quanto posso chiedere per il danno?» resta di diritto.
_ATTO = r"(?:un|una|uno|il|la|lo|l) (?:\w+ )?(?:ricorso|decreto|causa|giudizio|atto|appello|precetto|pignoramento|diffida|parere|consulenza|mediazione|negoziazione|procedimento|opposizione|difesa|pratica)\b"
_PRESTAZIONE = rf"(?:{_ATTO}|(?:un|una|il|la|lo) (?:separazione|divorzio|sfratto|licenziamento)\b(?! (?:ingiust|illegittim|null|discriminator)))"
_IL_MIO_COMPENSO = re.compile(
    r"^(?:lex )?(?:e )?(?:(?:mi )?(?:calcol[ai]\w*|prepar[ai]\w*|dimmi|dica|mi dica|fammi|faccia) )?(?:il |la |le |gli |i |l )?"
    r"(?:compens[oi]|parcell[ae]|notul[ae]|onorari\w*|parametri forensi) (?:per|di|da) " + _PRESTAZIONE +
    r"|\bquanto (?:chiedo|prendo|fatturo) (?:per|di) " + _PRESTAZIONE +
    r"|\bquanto (?:posso|possiamo|devo|dobbiamo) (?:chiedere|fatturare) (?:di (?:parcella|compenso|onorario) )?per " + _ATTO)


def chiede_il_proprio_compenso(testo: str) -> bool:
    return bool(_IL_MIO_COMPENSO.search(piano(testo)))


def questione_giuridica(testo: str) -> bool:
    """Una questione di diritto (danni, multe, contratti, famiglia, casa, lavoro), detta anche senza nomi."""
    return bool(_QUESTIONE_GIURIDICA.search(piano(testo)))
