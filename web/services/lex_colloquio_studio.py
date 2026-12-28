"""Dialogo consultivo in italiano. Le risposte sono composte dai record visibili del turno."""
from __future__ import annotations

from datetime import date, datetime, timedelta
import re
import unicodedata

from flask import current_app, g
from itsdangerous import BadData, SignatureExpired, URLSafeTimedSerializer

from pct.cronologia_processuale import estremi
from web.services.agenda_note_sostitutive import written_hearing
from web import helpers
from web.services import lex_colloquio_fonti as db
from web.services.lex_colloquio_ponte import aggiorna_storia, attivo as ponte_attivo
from web.services.lex_voce_naturale import colloquio_parlato
from web.services.lex_colloquio_seguiti import seguito
from web.services.lex_colloquio_udienza import con_chi, con_cliente, fascicolo as _fascicolo_udienza, ruolo_e_cliente, ufficio as _ufficio
from web.services.lex_giudice_voci import collega as _collega_giudice
from web.services.lex_colloquio_panoramica import panoramica

_collega_giudice()


def norm(value):
    text = unicodedata.normalize("NFKD", str(value or "").lower())
    return " ".join(re.findall(r"[a-z0-9]+", "".join(c for c in text if not unicodedata.combining(c))))


def short(value, length=125):
    text = " ".join(str(value or "").split())
    return text if len(text) <= length else text[:length].rsplit(" ", 1)[0] + "…"


def rg(value):
    value = re.sub(r"\b\d{1,2}[/.-]\d{1,2}[/.-]\d{4}\b", "", str(value))
    value = re.sub(r"\b(?:r\.?\s*g\.?|registro generale)\s+(?:(?:numero|n\.?)\s+)?(\d{1,8})\s+((?:19|20)\d\d)\b", r"RG \1/\2", value, flags=re.IGNORECASE)
    match = re.search(r"\b(\d{1,8})\s*(?:/|del|barra|-)\s*((?:19|20)\d\d)\b", str(value), re.I)
    return f"{int(match[1])}/{match[2]}" if match else ""


def reference(case):
    return rg(case.numero_rg) or (rg(case.rg_completo) if case.anno_rg else "")


def label(case):
    number = "RG " + reference(case) if reference(case) else "pratica " + case.numero
    return ", ".join(filter(None, [short(case.titolo, 85), number, short(case.tribunale, 70)]))


class Clarify(Exception):
    def __init__(self, message, repair=None):
        super().__init__(message)
        self.repair = repair


def _repair_prompt(kind, attempt, opened):
    case_access = db.allowed("fascicoli.leggi")
    agenda_access = db.allowed("agenda.leggi")
    if kind == "document" and case_access:
        if attempt == 1:
            return "Restiamo sul documento. Le interessa cosa chiedeva la parte o cosa ha deciso il giudice?"
        if attempt == 2:
            return "Mi aiuti a restringere il punto. Cerca un termine di deposito, una data d’udienza o un altro atto?"
        return "Mi fermo per non ripetermi. Quando vuole, riprendiamo dal documento o ne scegliamo un altro."
    if attempt == 1:
        intro = ("Non avevamo ancora scelto cosa controllare."
                 if kind == "unbound_reply" else "Mi manca un riferimento per capire la richiesta.")
        if case_access and agenda_access:
            return intro + (" Vuole verificare il fascicolo aperto o l’agenda?"
                            if opened else " Vuole consultare una pratica o l’agenda?")
        if case_access:
            return intro + " Vuole consultare una pratica?"
        if agenda_access:
            return intro + " Vuole consultare l’agenda?"
        if db.allowed("messaggi.leggi"):
            return intro + " Vuole consultare le PEC in arrivo?"
        return intro + " Mi dica quale dato cerca."
    if attempt == 2:
        if opened and case_access:
            return ("Partiamo da una cosa sola. Per vedere gli atti della pratica aperta "
                    "dica «Documenti». Altrimenti mi dica il numero di ruolo e l’anno.")
        if agenda_access:
            return "Partiamo da una cosa sola. Per esempio, dica «Quali udienze ho oggi?»."
        if case_access:
            return "Mi basta il numero di ruolo e l’anno della pratica, senza ripetere tutta la domanda."
        if db.allowed("messaggi.leggi"):
            return "Per esempio, può chiedermi «Quali PEC sono in arrivo?»."
        return "Mi dica soltanto il dato che cerca. Può anche scrivere la domanda."
    return "Non sono riuscito a capire con certezza. Mi fermo qui: può scrivere la domanda o avviare un nuovo ascolto."


_MESI = "gennaio febbraio marzo aprile maggio giugno luglio agosto settembre ottobre novembre dicembre".split()
_DATA_DETTA = re.compile(rf"\b(\d{{1,2}}) (?:(\d{{1,2}}) (\d{{4}})|({'|'.join(_MESI)})(?: (\d{{4}}))?)\b")


def _data_detta(match, today, dopo=None):
    """Data di ``_DATA_DETTA``. Senza l'anno: la prima non prima di ``dopo`` se indicato, altrimenti la più vicina a oggi."""
    try:
        if match[2]:
            return date(int(match[3]), int(match[2]), int(match[1]))
        mese = _MESI.index(match[4]) + 1
        if match[5]:
            return date(int(match[5]), mese, int(match[1]))
        vicine = []
        for anno in (today.year - 1, today.year, today.year + 1, today.year + 2):
            try:
                vicine.append(date(anno, mese, int(match[1])))
            except ValueError:
                continue
        if dopo is not None:
            return min(d for d in vicine if d >= dopo)
        return min(vicine, key=lambda d: (abs((d - today).days), d < today))
    except ValueError:
        raise Clarify("La data non è valida. Può indicarmi giorno, mese e anno?") from None


def _periodo_detto(q, today):
    """«Dal 04/01/2027 al 10/01/2027», «dal 4 al 10 gennaio», «fra il … e il …», «fino al …»; None se non è un periodo.

    Prima si prendeva solo la prima data: «che impegni ho dal 4 al 10 gennaio?» diventava il solo 4 gennaio (25/12/2026).
    """
    if stesso_mese := re.search(rf"\bdal (\d{{1,2}}) al (\d{{1,2}}) ({'|'.join(_MESI)})(?: (\d{{4}}))?\b", q):
        anno = f" {stesso_mese[4]}" if stesso_mese[4] else ""
        q = q.replace(stesso_mese[0], f"dal {stesso_mese[1]} {stesso_mese[3]}{anno} al {stesso_mese[2]} {stesso_mese[3]}{anno}")
    dette = list(_DATA_DETTA.finditer(q))
    if len(dette) >= 2 and re.search(r"\b(?:dal|da|fra|tra)\b", q):
        inizio = _data_detta(dette[0], today)
        fine = _data_detta(dette[1], today, dopo=inizio if not (dette[1][3] or dette[1][5]) else None)
        if fine < inizio:
            raise Clarify("La seconda data viene prima della prima. Può ripetermi il periodo?")
        return inizio, fine
    if len(dette) == 1 and re.search(r"\b(?:fino a|fino al|fino all|entro il|entro)\b", q):
        fine = _data_detta(dette[0], today, dopo=today if not (dette[0][3] or dette[0][5]) else None)
        if fine >= today:
            return today, fine
    if giorni := re.search(r"\b(?:prossimi|prossime) (\d{1,3}) giorni\b", q):
        return today, today + timedelta(days=int(giorni[1]))
    if dette:
        return None
    if "questo mese" in q:
        return today, _fine_mese(today)
    if re.search(r"\b(?:mese prossimo|prossimo mese|mese successivo|mese che viene)\b", q):
        inizio = _fine_mese(today) + timedelta(days=1)
        return inizio, _fine_mese(inizio)
    if mese := re.search(rf"\b({'|'.join(_MESI)})(?: (\d{{4}}))?\b", q):
        numero = _MESI.index(mese[1]) + 1
        anno = int(mese[2]) if mese[2] else today.year + (numero < today.month)
        inizio = date(anno, numero, 1)
        return inizio, _fine_mese(inizio)
    return None


def _fine_mese(giorno):
    return (giorno.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)


def period(q, today, kind):
    weekdays = "lunedi martedi mercoledi giovedi venerdi sabato domenica".split()
    if detto := _periodo_detto(q, today):
        return detto
    if match := re.search(r"\b(\d{1,2}) (\d{1,2}) (\d{4})\b", q):
        try:
            start = date(int(match[3]), int(match[2]), int(match[1]))
        except ValueError:
            raise Clarify("Può precisare la data?") from None
    elif any(d in q.split() for d in weekdays):
        day = next(i for i, d in enumerate(weekdays) if d in q.split())
        delta = (day - today.weekday()) % 7
        if "scors" in q:
            delta -= 7
        elif not delta and "prossim" in q:
            delta = 7
        start = today + timedelta(days=delta)
    elif "dopodomani" in q:
        start = today + timedelta(days=2)
    elif "domani" in q:
        start = today + timedelta(days=1)
    elif "ieri" in q:
        start = today - timedelta(days=1)
    elif "oggi" in q or "stamattina" in q or "stasera" in q:
        start = today
    elif "settimana" in q:
        monday = today - timedelta(days=today.weekday())
        if re.search(r"settimana (?:prossima|dopo|successiva|che viene|entrante)|prossima settimana", q):
            monday += timedelta(days=7)
        elif "scorsa" in q:
            monday -= timedelta(days=7)
        return monday, monday + timedelta(days=6)
    elif match := re.search(r"\b(\d{1,2}) (gennaio|febbraio|marzo|aprile|maggio|giugno|luglio|agosto|settembre|ottobre|novembre|dicembre)(?: (\d{4}))?\b", q):
        month = "gennaio febbraio marzo aprile maggio giugno luglio agosto settembre ottobre novembre dicembre".split().index(match[2]) + 1
        try:
            if match[3]:
                start = date(int(match[3]), month, int(match[1]))
            else:
                # Senza l'anno vale la data più vicina a oggi: «il 12 gennaio» detto a dicembre è il prossimo gennaio,
                # «il 3 dicembre» detto a metà dicembre è quello appena passato.
                vicine = []
                for anno in (today.year - 1, today.year, today.year + 1):
                    try:
                        vicine.append(date(anno, month, int(match[1])))
                    except ValueError:
                        continue
                if not vicine:
                    raise ValueError
                start = min(vicine, key=lambda d: (abs((d - today).days), d < today))
        except ValueError:
            raise Clarify("La data non è valida. Può indicarmi giorno, mese e anno?") from None
    elif "scadut" in q and kind == "scadenze":
        return date.min, today - timedelta(days=1)
    elif kind == "pec":
        return date.min, today
    else:
        return today, today + timedelta(days=365 if kind != "scadenze" else 30)
    return start, start


# «Cosa devo fare la settimana dopo?», «che ho domani?»: detto con un giorno o una settimana chiede l'agenda, non un
# consiglio professionale (prova a voce del 24/12/2026).
_QUANDO_DETTO = (r"(?:oggi|domani|dopodomani|stamattina|stasera|pomeriggio|settimana|lunedi|martedi|mercoledi|giovedi|"
                 r"venerdi|sabato|domenica|prossimi giorni|weekend|fine settimana)")
# Chi chiede se è libero o disponibile chiede di udienze, appuntamenti e scadenze insieme; la stessa forma vale per il
# gestore dell'agenda (``lex_colloquio_panoramica._agenda``), che altrimenti passerebbe la domanda a un argomento vecchio.
LIBERO_DETTO = (r"sono liber[oa]|siamo liberi|sono impegnat[oa]|siamo impegnati|ho tempo|abbiamo tempo|"
                r"sono disponibil[ei]|siamo disponibili|ho impegni|abbiamo impegni")
_AGENDA_DETTA = re.compile(
    r"\b(?:cosa|che cosa|che) (?:devo|dobbiamo|ho|abbiamo|c e) (?:da )?(?:fare )?(?:in programma )?"
    rf"(?:\w+ ){{0,3}}{_QUANDO_DETTO}\b"
    # «Domani ho qualcosa di importante?», «sono libero domani?», «domani cosa ho?» (prova a voce del 24/12/2026):
    # con un giorno detto, «qualcosa» vuol dire udienze, appuntamenti e scadenze insieme.
    # Le novità di una pratica («c'è niente di nuovo sulla pratica Rossi oggi?») non sono l'agenda.
    rf"|(?=.*\b{_QUANDO_DETTO}\b)(?!.*\b(?:di nuovo|novita|aggiornament\w*|notizie)\b)(?=.*\b(?:{LIBERO_DETTO}|"
    r"ho qualcosa|c e qualcosa|abbiamo qualcosa|qualcosa di (?:importante|urgente)|qualcosa da fare|ho da fare|cosa ho|"
    r"che ho|ho niente|c e niente|ho nulla|c e nulla|"
    # «Chi devo chiamare oggi?», «chi vedo domani?»: le persone della giornata sono in agenda (prova del 26/12/2026).
    r"chi (?:devo|dobbiamo|c e da) (?:chiamare|richiamare|sentire|vedere|incontrare|ricevere)|chi (?:vedo|incontro|viene|ricevo)"
    r")\b)")


def topic(q, previous):
    # Ordine solo se il verbo apre la frase («notifica l'atto»), non quando è un nome («come si fa la notifica?»).
    if re.search(r"^(?:(?:ok|allora|senti|lex|per favore|puoi|potresti|mi)\s+)*"
                 r"(invia|manda|cancella|crea|sposta|modifica|elimina|segna|deposita|scrivi|firma|notifica|aggiungi)\b", q):
        raise Clarify("Posso consultare i dati, ma non eseguire operazioni. Non ho modificato nulla.")
    if "pec" in q and re.search(r"\b(consegnata|consegna|inviata|inviate|accettazione)\b", q):
        raise Clarify("Posso consultare le PEC in arrivo. Non posso confermare la consegna da questo elenco.")
    if re.search(r"\b(telefono|email|numero di telefono|cellulare|recapit\w*|email del cliente|pec del cliente|indirizzo pec|contatt\w*|come lo chiamo)\b", q):
        return "recapiti"
    if re.search(r"\b(pec|p e c|posta certificata|posta in arrivo|messaggi certificati|posta elettronica certificata)\b", q):
        return "pec"
    if re.search(r"\b(note scritte|note sostitutive|trattazione scritta|cartolare|udienz\w*|in aula|comparire|comparizione|torniamo in tribunale)\b", q):
        return "udienze"
    if re.search(r"\b(appuntament\w*|incontr\w*|riunion\w*)\b", q):
        return "appuntamenti"
    if re.search(r"\b(scadenz\w*|scad\w*|termini|termine)\b", q):
        return "scadenze"
    if re.search(r"\b(impegn\w*|agenda|calendario|programma)\b", q) or _AGENDA_DETTA.search(q):
        # «Che impegni ho la prossima settimana?»: udienze, appuntamenti e scadenze insieme (24/12/2026).
        return "impegni"
    if re.search(r"\b(depositi|deposito|depositato|depositata)\b", q):
        return "depositi"
    if re.search(r"\b(chi e il cliente|cliente del fascicolo|cliente della pratica|chi assistiamo|chi e l assistito)\b", q):
        return "clienti"
    if re.search(r"\b(fascicol\w*|pratic\w*|causa|procediment\w*|giudice|magistrato|tribunale|controparte|sezione|oggetto|novita|aggiornamenti|attivita|stato|rg|r g)\b", q):
        return "fascicoli"
    if re.search(r"\b(client\w*|assistit\w*|anagrafica)\b", q):
        return "clienti"
    if previous and re.search(r"\b(domani|dopodomani|oggi|stamattina|stasera|settimana|prossima|ieri|lunedi|martedi|mercoledi|"
                              r"giovedi|venerdi|sabato|domenica|intendevo|dove|che ora|quando|non lette|mittente|da chi|quante|orario)\b", q):
        return previous
    return ""


IGNORED = set("""senti ascolta allora qualcosa importante importanti urgente urgenti liberi impegnato impegnata
niente nulla fare esattamente
riassumimi riepilogami spiegami ricordami raccontami aggiornami contro versus confronti nei analizza analisi esamina inquadramento quadro termine termini depositare previsti previste fissati fissate scadono dobbiamo sostituiscono scritte note sostitutive trattazione cartolare sostituzione assistiamo collegata collegati registrato registrata risulta assegnato assegnata risulta indicato indicata notizia darmi suo suoi sua sue trovi aggiornare chi qual sai dici dai puoi potresti dirmi raccontami quante ricevuto arrivato ricevuta
ci oggi orario ora ore dove fissata sara prossimamente novita mittente posta elettronica certificata messaggi certificati
magistrato oggetto generalita collegati collegato relative relativi scadute aperte da leggere dopodomani scorsa successiva
lunedi martedi mercoledi giovedi venerdi sabato domenica gennaio febbraio marzo aprile maggio giugno luglio agosto settembre ottobre novembre dicembre
nei nella nel nelle allo ai alla al sugli sulle sui agli sullo nostre nostro nostri nostra nuovi nuove nuova ultime
a al alla alle della delle degli dello del da di per sul sulla sui in un uno una i il la le lo gli e o mi puoi potrebbe
dare dimmi parla parlami cerca trova apri sapere vorrei dammi fammi vedere cosa che come va sono ho quali quale quanto quanti quando
riguarda su con ha abbiamo ci questo questa quel quella cliente clienti assistito assistita fascicolo fascicoli pratica pratiche
causa procedimento stato notizie aggiornamenti giudice tribunale sezione controparte udienza udienze prossima prossime prossimo prossimi
appuntamento appuntamenti scadenza scadenze deposito depositi ultimo ultima ultime ultimamente ultime pec arrivate ricevute arrivo nuove
nuova arrivata oggi domani ieri settimana corrente numero telefono cellulare email indirizzo recapiti recapito suo sua suoi suoi
lex avvocato studio mio mia miei mie favore grazie cortesemente puoi consultare informazioni situazione dettaglio dettagli
mostrami sapere ci sono tutte tutti non lette leggere riassumi riepilogo aggiornami da parte intestato intestata relativo relativa
signor signora signore sig dottor dottore dottoressa novita attivita punto siamo cosa successo risulta risulta anche dell all l
anagrafica anagrafiche anagrafico dati dato scheda completa completo completi leggi leggimi impegni impegno agenda calendario
programma com cos codice fiscale partita iva residenza nascita""".split())


def search_terms(q):
    words = [w for w in q.split() if len(w) > 1 and w not in IGNORED and not w.isdigit()]
    return words[:8]


def matches(words, value):
    return set(words).issubset(norm(value).split())


def clienti_nominati(words, clienti):
    """Clienti il cui nome contiene tutte le parole dette. Se nessuno, si toglie una parola sola, purché restino
    almeno nome e cognome: il riconoscimento vocale aggiunge parole storpiate («Comitne il numero di…», «Mi dè il
    numero di…», prove a voce del 24/12/2026), anche uguali all'inizio di un cognome («de»)."""
    clienti = list(clienti)
    trovati = [c for c in clienti if matches(words, c.nome_completo)]
    if trovati or len(words) < 3:
        return trovati
    for i in range(len(words)):
        resto = words[:i] + words[i + 1:]
        trovati += [c for c in clienti if matches(resto, c.nome_completo) and c not in trovati]
    return trovati


def cliente_detto(words, clienti, frase):
    """I clienti nominati e se chiedere conferma: quando per trovarli si è tolta una parola detta accanto al nome
    («telefono di Gian Mario Rossi» → Rossi Mario) potrebbe essere un'altra persona, e una persona chiederebbe
    «Intende Rossi Mario?». La parola storpiata lontana dal nome («Comitne il numero di…») non lo richiede."""
    clienti = list(clienti)
    if [c for c in clienti if matches(words, c.nome_completo)]:
        return clienti_nominati(words, clienti), False
    trovati = clienti_nominati(words, clienti)
    parole = frase.split()
    vicine = set()
    for i, parola in enumerate(parole):
        if parola in words and any(c for c in trovati if not matches([parola], c.nome_completo)):
            vicine |= {parole[j] for j in (i - 1, i + 1) if 0 <= j < len(parole)}
    nome = {w for c in trovati for w in norm(c.nome_completo).split()}
    return trovati, bool(trovati and vicine & nome)


def dated(value):
    dt = db.instant(value)
    return dt.strftime("%d/%m/%Y") if dt else "data non indicata"


def describe_case(f, q, today=None):
    if "giudice" in q or "magistrato" in q:
        return "Giudice indicato: " + (short(f.giudice) or "dato non disponibile") + "."
    if "controparte" in q:
        return "Controparte registrata: " + (short(f.controparte) or "dato non disponibile") + "."
    if "sezione" in q or "tribunale" in q:
        return f"Ufficio: {short(f.tribunale) or 'non indicato'}. Sezione: {short(f.sezione) or 'non indicata'}."
    parts = [label(f), "Stato: " + norm(f.stato.value)]
    if f.oggetto:
        parts.append("Oggetto: " + short(f.oggetto))
    if f.giudice:
        parts.append("Giudice: " + short(f.giudice))
    past, future = estremi(getattr(f, "attivita", ()), today)
    if past:
        parts.append(f"Ultima attività registrata al {past[0]:%d/%m/%Y}: {short(past[1].titolo)}")
    elif future or "attivita" in q:
        parts.append("Non trovo attività datate fino a oggi")
    if future:
        parts.append(f"Annotazione futura del {future[0]:%d/%m/%Y}, da verificare in agenda: {short(future[1].titolo)}")
    return ". ".join(parts) + "."


_RECAPITO_MANCANTE = {"telefono": "un numero di telefono", "cellulare": "un numero di cellulare",
                      "email": "un indirizzo email", "pec": "un indirizzo PEC"}


def describe_client(c, q, contact):
    info = [short(c.nome_completo)]
    fields = [("telefono", "Telefono"), ("cellulare", "Cellulare"), ("email", "Email"), ("pec", "PEC")]
    if contact:
        selected = [(k, title) for k, title in fields if k in q]
        for k, title in selected or fields:
            value = short(getattr(c.recapiti, k, ""))
            if value:
                info.append(f"{title}: {value}")
            elif selected:
                # «Il telefono è non registrato» non si dice: si dice che il dato manca (prova a voce del 24/12/2026).
                info.append("Non ho " + _RECAPITO_MANCANTE[k] + " registrato")
        if len(info) == 1:
            info.append("Non trovo recapiti registrati")
    elif re.search(r"\b(anagrafic\w*|dati|scheda|codice fiscale|partita iva|indirizzo|residenza|sede|nato|nata|nascita)\b", q):
        info.extend(scheda_anagrafica(c))
    else:
        info.append("Stato: " + norm(c.stato.value))
        info.append("Può chiedermi l’anagrafica, i recapiti o i fascicoli collegati")
    return ". ".join(info) + "."


def scheda_anagrafica(c):
    """I dati identificativi del cliente così come sono registrati; ciò che manca si dice (24/12/2026)."""
    righe = []
    if getattr(c, "partita_iva", ""):
        righe.append("Partita IVA: " + short(c.partita_iva))
    righe.append("Codice fiscale: " + (short(getattr(c, "codice_fiscale", "")) or "non registrato"))
    if getattr(c, "data_nascita", ""):
        nascita = dated(c.data_nascita)
        luogo = short(getattr(c, "luogo_nascita", ""))
        righe.append(f"Nato il {nascita}" + (f" a {luogo}" if luogo else ""))
    for campo, titolo in (("indirizzo_sede_legale", "Sede legale"), ("indirizzo_residenza", "Residenza"),
                          ("indirizzo_domicilio", "Domicilio")):
        indirizzo = str(getattr(c, campo, "") or "").strip()
        if indirizzo:
            righe.append(f"{titolo}: {short(indirizzo)}")
    if getattr(c, "rappresentante_legale", ""):
        righe.append("Legale rappresentante: " + short(c.rappresentante_legale))
    for k, titolo in (("telefono", "Telefono"), ("cellulare", "Cellulare"), ("email", "Email"), ("pec", "PEC")):
        valore = short(getattr(c.recapiti, k, ""))
        if valore:
            righe.append(f"{titolo}: {valore}")
    return righe


def context_signer():
    user = g.utente_corrente
    tenant = g.get("tenant")
    return URLSafeTimedSerializer(current_app.secret_key, salt=f"lex-read-v1:{getattr(tenant, 'id', '')}:{getattr(tenant, 'slug', '')}:{user.id}")


_RG_RETTIFICA = r"(?:rg|r g|registro generale) (?:n |numero )?\d{1,8} (?:del |barra )?(?:19|20)\d\d"
_DOMANDA_RETTIFICA = re.compile(
    r"(?:no )?(?:(?:intendevo|volevo sapere) )?"
    r"(?:(?:la |l )?(?:prossima )?udienza|(?:a che ora|quando) (?:dobbiamo presentarci|ci presentiamo))"
    r"(?: (?:(?:del fascicolo|della pratica|per il fascicolo|per la pratica|di|per) )?"
    rf"(?P<rg>{_RG_RETTIFICA}))?"
)


def _e_correzione(question):
    """Chi interrompe Lex per correggerla («no, intendevo…», un numero di ruolo) e non per fare una domanda nuova."""
    # «Scusa, aspetta, quella dell'appello quando scade?» è una domanda nuova detta con garbo, non una correzione:
    # «scusa» corregge solo da solo o seguito da una correzione (prova a voce del 24/12/2026).
    detta = norm(question)
    q = re.sub(r"^(?:scusa|scusi|scusami|mi scusi)(?: (?:aspetta|aspetti|un attimo|un momento))?(?: |$)", "", detta)
    return bool(detta and not q
                or re.match(r"(?:no|non quella|non questa|sbagliato)\b", q)
                or re.search(r"\b(?:intendevo|volevo dire|volevo sapere|mi riferivo)\b", q)
                or _DOMANDA_RETTIFICA.fullmatch(q)
                or re.fullmatch(r"(?:(?:la |il )?(?:pratica|fascicolo|causa) )?(?:(?:rg|r g|registro generale) (?:n |numero )?)?"
                                r"\d{1,8} (?:del |barra )?(?:19|20)\d\d", q))


def _rettifica_udienza(question, interrupted, retry):
    """Una domanda annullata non è un contesto firmato. Non eseguirla di nuovo."""
    prompt = "Intende la pratica che ha appena nominato? Mi indica il numero di ruolo e l’anno?"
    hearing = _DOMANDA_RETTIFICA.fullmatch(norm(question))
    if not retry and not hearing:
        return None, ("Ho interrotto la verifica. Mi ripete la domanda indicando anche il numero di ruolo "
                      "e l’anno?", "", {})
    # Un RG esplicito nella correzione sostituisce interamente quello
    # interrotto, anche se non viene trovato o non è più accessibile.
    explicit = retry or (hearing and hearing["rg"])
    value = question if explicit else interrupted
    if explicit or re.fullmatch(
            r"(?:(?:consulta|apri|controlla|verifica|cerca|mostrami) )?"
            r"(?:(?:la |il )?(?:pratica|fascicolo|causa) )?"
            r"(?:(?:rg|r g|registro generale) (?:n |numero )?)?"
            r"\d{1,8} (?:del |barra )?(?:19|20)\d\d", norm(value)):
        number = rg(value)
        if number and db.allowed("fascicoli.leggi") and db.allowed("agenda.leggi"):
            matches = [case for case in db.cases(number.split("/")[0]) if reference(case) == number]
            if len(matches) == 1:
                case = db.case_by_id(matches[0].id)
                if case and reference(case) == number:
                    return case.id, None
    if retry:
        return None, ("Non riesco a individuare una sola pratica. Può aprire il fascicolo "
                      "e chiedermi la prossima udienza di questa pratica?", "", {})
    return None, (prompt, "", {"rettifica_udienza": 1})


_OPERAZIONE = "Posso consultare i dati, ma non eseguire operazioni"
# Materie che il colloquio non tratta e che Lex AI risolve con i suoi strumenti dedicati
# (calcolatori, tariffe, economia dello studio, ricerca giuridica, redazione).
_MATERIE_LEX_AI = re.compile(
    r"\b(?:consigli\w*|suggeri\w*|cosa (?:devo|dovrei|posso) (?:fare|preparare)|come (?:mi )?prepar\w*|strategi\w*|"
    r"cosa ne pensi|differenza tra|che differenza|entro quan\w*|quanti giorni ha|quanto dura|secondo la legge|requisit\w*|qual e la procedura|che procedura|in che modo|cosa serve per|che cosa serve per|come si \w+|come (?:si )?(?:calcol|propon|notific|deposit|nomin|impugn|redig|iscriv|introduc|instaur)\w*|cosa cambia|riforma \w+|cosa prevede|cosa dice (?:la legge|il codice|l art\w*)|"
    r"quanto (?:mi|ci|gli|le) spetta|quanto (?:posso|possiamo|devo) chiedere|quanto (?:chiedo|prendo|fatturo)|"
    r"costo della (?:causa|difesa)|contributo unificato|marca da bollo|spese di giustizia|compens\w*|parcell\w*|onorar\w*|parametri forensi|"
    r"preventiv\w*|fattur\w*|incass\w*|pagament\w*|prima nota|timesheet|ore lavorate|calcol\w*|"
    r"interessi legali|rivalutazion\w*|quanto costa|quanto si paga|giurisprudenz\w*|cassazione|massim\w*|"
    r"sentenz\w* (?:della|di) cassazione|redig\w*|bozza|modello di|template|statistich\w*|privacy|antiriciclaggio|"
    r"impostazion\w*|firma digitale|local signer)\b")


_CORTESIA = re.compile(r"(?:(?:grazie|ok|va bene|perfetto|ciao|buongiorno|buonasera|arrivederci|a dopo|a domani|a presto|lex|"
                       r"mille|tante|molte|a tutti|a te|a lei|di tutto|di cuore|davvero|ancora|allora|ci sentiamo(?: dopo| domani| presto)?|ci vediamo|"
                       r"alla prossima|buon pomeriggio|buonanotte|buona notte|gentilissimo|gentile|ottimo|benissimo|d accordo|buona serata|buona giornata|"
                       r"buon lavoro|avvocato|per ora|per adesso|per oggi|e tutto|nient altro|niente altro|a posto cosi|"
                       r"basta cosi|sono a posto|non mi serve altro|non serve altro)\s*)+")


# Richieste di operazione dette a voce («fissami», «mettimi in agenda»): le esegue solo Lex AI, con le sue conferme.
_OPERAZIONI_LEX_AI = re.compile(
    r"^(?:(?:ok|allora|senti|lex|per favore|puoi|potresti|mi)\s+)*(?:crea|fissa\w*|prenota\w*|sposta\w*|rinvia\w*|"
    r"annulla\w*|modifica\w*|elimina\w*|cancella\w*|invia\w*|manda\w*|registra(?:mi|re)?|segna(?:mi|re)?|aggiungi\w*|"
    r"inserisci\w*|metti(?:mi)?|programma(?:mi)?|ricordami|deposita\w*|scrivi\w*|prepara\w*|redigi|completa\w*|"
    r"archivia\w*)\b")
_DESINENZE_VOCALI = re.compile(r"\b(fissa|prenota|sposta|crea|registra|segna|aggiungi|inserisci|metti|programma|prepara|scrivi|"
                               r"manda|invia)(?:mi|ci|melo|mela|gli|le)\b")


# Chiavi del contesto che indicano una richiesta lasciata a metà (conferma, dato mancante, offerta).
_IN_SOSPESO = ("conferma_lex", "operazione", "atto_in_sospeso", "offer", "offerta", "compensi", "pending")


_CONGEDO_FINALE = re.compile(r".*\b(?:a dopo|a domani|a presto|ciao|arrivederci|buona serata|buona giornata|buon lavoro|"
                             r"e tutto|nient altro|niente altro|a posto cosi|basta cosi|sono a posto|non mi serve altro|"
                             r"non serve altro|ci sentiamo(?: dopo| domani| presto)?|ci vediamo|alla prossima|buonanotte|buona notte)$")
# «Grazie Lex, a dopo» sentito «Grazie legs, a dopo»: fra il grazie e il saluto al massimo due parole capite male.
_GRAZIE_E_SALUTO = re.compile(r"grazie(?: [a-z]+){0,2} (?:a dopo|a domani|a presto|arrivederci|buona serata|buona giornata|buon lavoro)")
# Lo stesso saluto sentito «Grazie, la sera dopo.» (prova a voce del 27/12/2026): finiva a Lex AI per ventotto secondi.
# «Grazie, e la settimana dopo?» chiede l'agenda e non è un saluto.
_GRAZIE_DOPO = re.compile(r"grazie(?: (?!e |settiman|giorn|mes|ann|lune|marte|merco|giove|vener|sabat|domenic|udienz|che |cosa |quand)[a-z]{1,12}){0,3} dopo")


# Il nome di Lex dopo un ringraziamento, com'è stato sentito nelle telefonate vere («Grazie, lei.», «Grazie, Lexa»).
_NOME_SENTITO = re.compile(r"\b(grazie(?: mille| tante)?) (?:lei|legs|lexa|alexa|alex|less|lecs|leks|rex)\b")


def _cortesia(question):
    """Ringraziamenti e saluti finali: una risposta da persona, mai una ricerca."""
    if not ponte_attivo():
        return None
    # «Grazie, ad dopo»: il riconoscimento a volte aggiunge la «d» (prova a voce del 25/12/2026).
    q = _NOME_SENTITO.sub(r"\1 lex", re.sub(r"\bad (dopo|domani|presto)\b", r"a \1", norm(question)))
    sentito_male = "?" not in question and bool(_GRAZIE_DOPO.fullmatch(q))
    if not (_CORTESIA.fullmatch(q) or _GRAZIE_E_SALUTO.fullmatch(q) or sentito_male) or q in {"lex", "ok", "allora", "ancora", "davvero"}:
        return None
    if sentito_male or _CONGEDO_FINALE.fullmatch(q):
        from web.services.lex_segretaria import titolo

        return (f"A domani{titolo()}." if "domani" in q else f"A dopo{titolo()}. Buon lavoro."), "", {}
    if "grazie" in q:
        from web.services.lex_segretaria import titolo

        return f"È un piacere{titolo()}. Sono qui se serve altro.", "", {}
    if re.fullmatch(r"(?:(?:buongiorno|buonasera|buon pomeriggio|ciao|lex)\s*)+", q):
        return None
    return "Bene. Mi dica pure.", "", {}


def _stato_dopo_lex_ai(state, lex_ai):
    after = {k: v for k, v in state.items() if k in {"case", "client", "ultimo_compenso"}}
    after["via_lex"] = True
    if getattr(lex_ai[1], "resto", ""):
        # Parte della risposta non detta perché lunga: si legge se l'avvocato accetta l'offerta («sì», «continua»).
        after["resto"] = str(lex_ai[1].resto)[:1800]
    if lex_ai[3]:
        after["conferma_lex"] = str(lex_ai[3])
        # Tipo di rischio e descrizione dell'operazione: servono a pretendere la conferma esplicita e a ripeterla.
        after["conferma_tipo"] = getattr(lex_ai[3], "tipo", "") or "scrittura"
        after["conferma_cosa"] = str(getattr(lex_ai[3], "cosa", "") or "")[:240]
    return after


def _turno_operazione(question, state, storia, opened):
    """Conferma a voce di un'operazione proposta da Lex AI, oppure nuova richiesta di operazione.

    Restituisce (testo, fonte, stato, risposta di Lex AI) o None se il turno non riguarda un'operazione.
    """
    from web.services.lex_colloquio_operazioni import comando_appuntamento, esito_parlato, risposta_conferma
    from web.services.lex_colloquio_ponte import chiedi_a_lex

    if not ponte_attivo():
        return None
    q = norm(question)
    from web.services import lex_segretaria_conferme as conferme

    if re.search(r"\b[a-f0-9]{24}\b", question.lower()):
        # I codici di conferma non si dettano: partono solo dal contesto firmato, dopo la conferma esplicita.
        return "Non ho operazioni in sospeso da confermare. Mi dica pure cosa devo fare.", "", {}, None
    in_attesa = state.pop("conferma_lex", "")
    tipo = state.pop("conferma_tipo", "") or conferme.SCRITTURA
    cosa = state.pop("conferma_cosa", "")
    if in_attesa:
        scelta = risposta_conferma(q, tipo)
        if scelta == "no" or (not scelta and conferme.rifiuto_di_una_proposta(q)):
            return "Va bene, non ho fatto nulla.", "", {k: v for k, v in state.items() if k in {"case", "client"}}, None
        if scelta == "ambigua":
            # Un «ok» o un sì generico non bastano: la proposta resta in sospeso e si chiede la frase esplicita.
            sospesa = dict(state, conferma_lex=in_attesa, conferma_tipo=tipo, conferma_cosa=cosa)
            return conferme.richiamo(tipo, cosa), "", sospesa, None
        if scelta == "si":
            esito = chiedi_a_lex(in_attesa, dict(state, storia=storia), opened)
            parlato = esito_parlato(esito[0])
            return esito[0], esito[2], _stato_dopo_lex_ai(state, esito), (esito[0], parlato, esito[2], esito[3])
    if conferme.e_assenso(q) and state.get("via_lex") and not state.get("operazione"):
        return "Non ho operazioni in sospeso da confermare. Mi dica pure cosa devo fare.", "", {}, None
    if conferme.e_annullamento(q):
        # «Annulla» non è mai una domanda per Lex AI: chiude la richiesta lasciata a metà (un dato che mancava,
        # una pratica da precisare) oppure, se non c'è nulla in sospeso, si rassicura e basta.
        resta = {k: v for k, v in state.items() if k in {"case", "client"}}
        if not any(state.get(k) for k in _IN_SOSPESO):
            return "Non c’è nulla in sospeso: non ho fatto nessuna operazione. Mi dica pure.", "", resta, None
        if state.get("pending") and not any(state.get(k) for k in _IN_SOSPESO if k != "pending"):
            return "Va bene, lascio stare. Non ho fatto nulla.", "", resta, None
    from web.services.lex_colloquio_comandi import comando_parlato, deposito_a_voce

    if deposito := deposito_a_voce(question):
        return deposito, "", {}, None
    from web.services.lex_colloquio_comandi import ore_a_voce

    if ore := ore_a_voce(question):
        domanda, comando = ore
        return domanda, "Timesheet", ({"conferma_lex": comando, "conferma_cosa": domanda[:240]} if comando else {}), None
    sospesa = state.pop("operazione", "")
    if sospesa and (conferme.e_annullamento(q) or q in {"no", "no grazie", "niente", "nessuno", "nessuna"}):
        # Richiesta lasciata a metà (mancava un dato): «annulla» la chiude, non la ripropone.
        return "Va bene, lascio stare. Non ho fatto nulla.", "", {}, None
    richiesta = f"{sospesa} {question}" if sospesa else question
    oggi = datetime.now(db.ROME).date()
    from web.services.lex_segretaria_comandi import comando_segretaria

    # Note, atti, invio della bozza riletta, correzioni: richieste della segretaria tradotte nei comandi di Lex AI.
    tradotta = comando_segretaria(richiesta, state, opened, oggi)
    if tradotta is not None:
        resta = {k: v for k, v in state.items() if k in {"case", "client", "via_lex"}}
        if tradotta["chiarimento"]:
            return tradotta["chiarimento"], "", dict(resta, **tradotta["stato"]), None
        if tradotta["tipo"] == "atto":
            from web.services.lex_segretaria_atti import turno_atto

            esito = turno_atto(tradotta["comando"], dict(state, storia=storia), tradotta["aperto"] or opened,
                               dettaglio=tradotta.get("dettaglio", ""))
        else:
            esito = chiedi_a_lex(tradotta["comando"], dict(state, storia=storia), tradotta["aperto"] or opened)
        return esito[0], esito[2], dict(_stato_dopo_lex_ai(state, esito), **tradotta["stato"]), esito
    from web.services.lex_colloquio_operazioni import comando_compensi

    if not (_OPERAZIONI_LEX_AI.search(q) or sospesa) or (not sospesa and any(comando_compensi(question))):
        return None
    comando, chiarimento = comando_appuntamento(operazione_per_lex_ai(richiesta), oggi)
    if not (comando or chiarimento):
        comando, chiarimento = comando_parlato(operazione_per_lex_ai(richiesta), oggi)
    if chiarimento:
        # Alla domanda «Che oggetto metto?» la risposta successiva è l'oggetto, anche se non dice «oggetto».
        seguito = " con oggetto" if chiarimento == "Che oggetto metto?" else ""
        return chiarimento, "", {"operazione": richiesta[:240] + seguito}, None
    if comando.startswith("crea una scadenza ") and "; fascicolo " not in comando:
        # Scadenza chiesta senza dire la pratica mentre si parla di una pratica (pagina aperta o discorso in corso):
        # si propone per quella, e la proposta lo dice prima della conferma.
        pratica = str(opened or state.get("case") or "")
        if pratica and db.case_by_id(pratica):
            comando += f"; fascicolo {pratica}"
    if comando.startswith("prepara una bozza "):
        from web.services.lex_segretaria_atti import cliente_esatto, turno_messaggio

        comando = cliente_esatto(comando)
        esito, pronta = turno_messaggio(comando, dict(state, storia=storia), opened, richiesta)
        dopo = _stato_dopo_lex_ai(state, esito)
        if pronta:
            # La bozza riletta resta nel contesto: «inviala» diventa la proposta di invio, mai un invio diretto.
            dopo["bozza_messaggio"] = comando[:900]
        return esito[0], esito[2], dopo, esito
    esito = chiedi_a_lex(comando or operazione_per_lex_ai(richiesta), dict(state, storia=storia), opened)
    return esito[0], esito[2], _stato_dopo_lex_ai(state, esito), esito


def _turno_consultazione(question, state, storia, opened):
    """Domanda parlata sulla pratica tradotta nel comando deterministico di Lex AI (controlli, notifiche, parti)."""
    from web.services.lex_colloquio_consultazioni import comando_consultazione
    from web.services.lex_colloquio_ponte import chiedi_a_lex

    if not ponte_attivo():
        return None
    tradotta = comando_consultazione(question, state)
    if tradotta is None:
        return None
    comando, chiarimento = tradotta
    if chiarimento:
        return chiarimento, "", {k: v for k, v in state.items() if k in {"ultimo_fascicolo"}}, None
    esito = chiedi_a_lex(comando, dict(state, storia=storia), opened)
    return esito[0], esito[2], dict(_stato_dopo_lex_ai(state, esito), case=comando.rsplit(" ", 1)[-1]), esito


def _aperto_citato(question, opened):
    """La pratica aperta a schermo, se la domanda dice «questa pratica»: vale come pratica del discorso."""
    if opened and re.search(r"\bquest[ao] (?:pratica|causa|fascicolo)\b", norm(question)):
        return opened
    return ""


def _turno_resto(question, state):
    """Seguito di una risposta lunga di Lex AI, se l'avvocato accetta l'offerta di ascoltarlo."""
    from web.services.lex_voce_naturale import chiede_il_resto, resto_parlato

    resto = state.pop("resto", "")
    fonte = state.pop("resto_fonte", "") or "Lex AI"
    if not resto or state.get("conferma_lex") or not ponte_attivo() or not chiede_il_resto(question):
        return None
    detto, avanzo = resto_parlato(resto)
    # Il documento aperto resta aperto: dopo il seguito del riassunto si può ancora dire «leggilo» o «continua».
    dopo = {k: v for k, v in state.items() if k in {"case", "client", "via_lex", "ultimo_compenso", "atto", "impronta"}}
    if avanzo:
        dopo["resto"] = avanzo[:1800]
        dopo["resto_fonte"] = fonte
    scritto = resto[:len(resto) - len(avanzo)].strip() if avanzo else resto
    return scritto, fonte, dopo, (scritto, detto, fonte, "")


def _turno_norma(question, state, storia, opened):
    """Lettura a voce di un articolo o di un comma dal testo ufficiale (``lex_segretaria_norme``)."""
    from web.services.lex_segretaria_norme import turno_norma

    if state.get("atto"):
        return None
    if norm(question) in {"continua", "avanti", "prosegui", "vai avanti"} and not any(
            state.get(k) for k in ("norma", "lettura", "more", "history", "resto", "hearing_refs", "pec_refs", "choices")):
        return "Non ho una lettura in corso. Mi dica che cosa vuole che le legga.", "", state
    if re.fullmatch(r"(?:riassumi(?:lo|la|melo|mela)?|fammi (?:un|il) riassunto|in breve|sintesi)", norm(question)):
        # «Riassumilo» senza un documento aperto non è una domanda di diritto: si chiede quale documento.
        return "Non ho un documento aperto da riassumere. Mi dica quale documento vuole che le legga.", "", state
    return turno_norma(question, state, storia, opened)


_SEGUE_IL_COMPENSO = re.compile(r"\b(?:cassa forense|cassa avvocati|cpa|iva|lordo|totale|in tutto|ridott\w*|riduc\w*|riduzion\w*|sconto|quinto|"
                                r"complessita|spese generali)\b")


def _segue_il_compenso(question, state):
    """«E con cassa forense e IVA?» subito dopo il compenso: parla ancora di quel calcolo, non dell'IVA in generale."""
    detto = norm(question)
    return bool(state.get("via_compensi")) and len(detto.split()) <= 9 and bool(_SEGUE_IL_COMPENSO.search(detto))


def _turno_compensi(question, state, storia, opened):
    """Compenso dell'avvocato chiesto a voce: calcolatore nativo dei compensi (D.M. 55/2014) tramite Lex AI."""
    from web.services.lex_colloquio_operazioni import comando_compensi, solo_totale
    from web.services.lex_colloquio_ponte import chiedi_a_lex

    if not ponte_attivo():
        return None
    sospesa = state.pop("compensi", "")
    seguito_calcolo = state.get("via_compensi") and not re.search(r"contribut|spese|bollo|marca", norm(question)) \
        and re.search(r"\d|mila|milion|decreto|appello|tar|lavoro|penale|"
                                                              r"precetto|giudice di pace|cassazione|complessita", norm(question))
    richiesta = f"{sospesa} {question}" if sospesa else (f"compenso {question}" if seguito_calcolo else question)
    comando, chiarimento = comando_compensi(richiesta)
    ultimo = state.get("ultimo_compenso", "")
    complessita = re.search(r"\bcomplessita (molto alta|alta|media|bassa)\b", norm(question))
    if ultimo and complessita and not re.search(r"\d|mila|milion", norm(question)):
        comando, chiarimento = re.sub(r"; complessità=[^;]+", "", ultimo) + f"; complessità={complessita[1]}", ""
    ripete = bool(ultimo and not comando
                  and re.search(r"\b(?:cassa (?:forense|avvocati)|cpa|iva|lordo|totale|in tutto)\b", norm(question)))
    if ripete:
        comando, chiarimento = ultimo, ""  # stesso calcolo: si dice soltanto il totale
    if not (comando or chiarimento):
        return None
    if chiarimento:
        return chiarimento, "", {"compensi": question[:240]}, None
    esito = chiedi_a_lex(comando, dict(state, storia=storia), opened)
    dopo = dict(_stato_dopo_lex_ai(state, esito), via_compensi=True, ultimo_compenso=comando)
    if ripete:
        esito = (esito[0], solo_totale(esito[1]), *esito[2:])  # a voce il totale, scritto resta il conto intero
    return esito[0], esito[2], dopo, esito


def operazione_per_lex_ai(question):
    """«fissami un appuntamento…» → «fissa un appuntamento…», la forma che i comandi di Lex AI riconoscono."""
    return _DESINENZE_VOCALI.sub(r"\1", question.strip())


def _materia_per_lex_ai(question, state):
    """Materia di Lex AI, oppure seguito di un turno a cui ha già risposto Lex AI («e se il valore fosse…»)."""
    if not ponte_attivo() or state.get("atto"):
        return False
    q = norm(question)
    if _CORTESIA.fullmatch(q):
        return False
    if _MATERIE_LEX_AI.search(q) and not _AGENDA_DETTA.search(q):
        return True
    if not state.get("via_lex"):
        return False
    try:
        return not topic(q, None) and not rg(question)
    except Clarify:
        return True


def _con_lex_ai(question, state, storia, opened):
    """La domanda a Lex AI (o alla Guida pratica, se Lex AI non ha una risposta): testo, fonte, stato ed esito."""
    from web.services.lex_colloquio_ponte import chiedi_a_lex

    esito = _con_guida(question, chiedi_a_lex(question, dict(state, storia=storia), opened))
    dopo, esito = _con_le_scelte(question, _stato_dopo_lex_ai(state, esito), esito)
    return esito[0], esito[2], dopo, esito


def _con_le_scelte(question, dopo, esito):
    """Ricorda le voci che Lex AI ha proposto, da qualunque strada sia passata la domanda (27/12/2026: «la seconda» dopo
    «mi sono sposato in Marocco, vale anche qui?» riceveva «non le ho proposto una scelta»)."""
    from web.services import lex_colloquio_scelte as scelte

    if in_sospeso := scelte.proposte(question, esito[0]):
        # «Intende questo o quello?»: la prossima frase può essere la scelta.
        return {**dopo, "scelta_lex": in_sospeso}, (scelte.scritta(in_sospeso), *esito[1:])
    if altre := scelte.altre_letture(question, esito[0]):
        return {**dopo, "altre_lex": altre}, esito  # «no, non è questo»: le altre letture si propongono subito
    return dopo, esito


def _con_guida(question, esito):
    """Se Lex AI non ha una risposta verificata, risponde la scheda pertinente della Guida pratica dello studio."""
    from web.services.lex_colloquio_guide import risposta_da_guida, senza_risposta

    if not esito or esito[3] or not senza_risposta(esito[1]):
        return esito
    try:
        guida = risposta_da_guida(question)
    except Exception:  # la guida è un aiuto: un suo errore non deve togliere la risposta di Lex AI
        guida = None
    if not guida:
        return esito
    return guida[0], guida[1], "Guida pratica", ""


def _domanda_per_lex_ai(exc, question, state, opened):
    """Argomento fuori dal colloquio od operazione richiesta: risponde il motore completo di Lex AI."""
    from web.services.lex_colloquio_ponte import chiedi_a_lex

    if not ponte_attivo():
        return None
    fuori_tema = exc.repair == "topic" and not state.get("atto")
    if not fuori_tema and not str(exc).startswith(_OPERAZIONE):
        return None
    return chiedi_a_lex(question, state, opened)


_NESSUN_CLIENTE = "Non trovo un cliente con questo nominativo."
_SOSPESO_SCADUTO = "È passato troppo tempo e ho annullato quello che era in sospeso. Mi ripete la richiesta?"


def _dopo_la_pausa(signer, token, exc):
    """Contesto scaduto (più di un quarto d'ora) o non valido: la chiamata riprende da capo e la domanda ha risposta.

    Il browser smette di ascoltare dopo un minuto ma la chiamata resta aperta: prima la domanda riceveva «Il contesto è
    scaduto», senza risposta (25/12/2026). None solo se era in sospeso una conferma, una scelta o una lettura: dopo
    tanto tempo non vale più e si dice."""
    if isinstance(exc, SignatureExpired):
        try:
            vecchio = signer.loads(token)  # la firma è valida, è solo vecchia: si guarda che cosa era in sospeso
        except BadData:
            vecchio = {}
        if isinstance(vecchio, dict) and (vecchio.get("atto") or vecchio.get("choices")
                                          or any(k in vecchio for k in _IN_SOSPESO)):
            return None
    return {"salutato": True}


# Uffici e sigle con la maiuscola: non sono il nome di un cliente («l'ordinanza del Garante», prova del 26/12/2026).
_ISTITUZIONE = re.compile(r"(?:Garante|Ministero|Ministro|Comune|Provincia|Regione|Stato|Prefetto|Prefettura|Questura|Questore|"
                          r"Tribunale|Corte|Cassazione|Consiglio|Procura|Agenzia|Entrate|Riscossione|Giudice|Pace|Codice|"
                          r"Costituzione|Europa|Unione|Italia|Internet|Facebook|Instagram|Whatsapp|WhatsApp|Google|Amazon|"
                          r"TikTok|YouTube|Youtube|Telegram|Linkedin|LinkedIn|Airbnb|Booking|Vinted|Ebay|EBay|Paypal|PayPal|Enel|Poste|"
                          r"Capo|Presidente|Repubblica|Governo|Alzheimer|Parkinson|Covid|Down|Unicredit|Intesa|Vodafone|Fastweb|Sky|Tim|Wind|Trenitalia|Italo|Ryanair|Alitalia|Ikea|Subito|Netflix|Equitalia|Corecom|Parlamento|Camera|Senato|Fisco|Dogana|Finanza|Carabinieri|"
                          r"Polizia|Natale|Pasqua|Ferragosto|Capodanno|Naspi|Inps|Inail|Isee|Imu|Tari|Iva|Irpef|Tfr|Caf|Durc|Srl|Spa|SpA|Tar|"
                          r"[A-Z]{2,6}|[A-Z]{2,}[a-z]+[A-Z]*)")


def _nome_detto(question):
    """Una parola con l'iniziale maiuscola dentro la frase («il telefono di Bianchi»): è un nome, non vita quotidiana."""
    from web.services.lex_colloquio_naturale import _nomi

    return any(not a_inizio_frase and not _ISTITUZIONE.fullmatch(parola) for parola, a_inizio_frase in _nomi(question))


def _vita_quotidiana(question, token, opened):
    """Vita quotidiana che nomina un giorno: l'agenda di quel giorno, letta dal colloquio, dopo la frase onesta.

    None se la frase non nomina un giorno o l'agenda non si può leggere: resta la sola frase onesta."""
    from web.services import lex_colloquio_vita as vita

    giorno = vita.giorno_detto(question)
    if not giorno or not db.allowed("agenda.leggi"):
        return None
    return dialogue(f"impegni di {giorno}", token, opened, "", _riformulata=True, _premessa=vita.premessa())


def _non_capita(token):
    """Come una persona al telefono: «Scusi, non ho capito bene», senza cercare nulla e senza perdere il filo (il
    contesto resta quello di prima, così «me lo ripeti?» ridice ancora l'ultima risposta)."""
    testo = "Scusi, non ho capito bene. Può ripetere?"
    return {"text": testo, "voice": testo, "source": "", "context": token}


def _da_capire(question, state, segretaria):
    """La frase non nomina un argomento che le regole conoscono: è il caso in cui il modello aiuta a capire."""
    from lex.ambito_domande import chiede_il_proprio_compenso
    from web.services.lex_filo_dialogo import _PAUSA_PROPOSTA

    q = norm(question)
    if len(q.split()) < 3 or state.get("pending") or segretaria.risposta_al_saluto(q) or segretaria.presentazione(q):
        return False
    if chiede_il_proprio_compenso(question) or _segue_il_compenso(question, state) or (
            state.get("compensi") and re.search(r"\d|mila|milion", q)):
        # La parcella la calcola il tariffario: il modello la riscriveva come una richiesta dell'agenda (27/12/2026).
        return False
    if _PAUSA_PROPOSTA.fullmatch(q):
        # «Ne parliamo dopo», «aspetta un momento»: pause che il filo del dialogo gestisce (25/12/2026).
        return False
    try:
        # Senza l'argomento precedente: «e domani?» o «mi ricordi cosa devo fare dopo?» non nominano un argomento,
        # e il modello, che vede la conversazione, capisce il seguito meglio delle regole (prova a voce, 24/12/2026).
        return topic(q, None) == ""
    except Clarify:
        return False


ULTIMA_CARATTERI = 1500


def _taglio(testo: str) -> str:
    """Al più ``ULTIMA_CARATTERI``, tagliando a fine frase quando si può."""
    if len(testo) <= ULTIMA_CARATTERI:
        return testo
    pezzo = testo[:ULTIMA_CARATTERI]
    fine = pezzo.rfind(". ")
    return pezzo[:fine + 1] if fine > ULTIMA_CARATTERI // 2 else pezzo


def _ultima_risposta(testo: str, voce: str, fonte: str) -> dict:
    """L'ultima risposta da ridire se l'avvocato chiede di ripetere; il contesto firmato ha un limite, quindi una
    risposta lunga si conserva tagliata e lo si dice («le ripeto l'inizio»)."""
    ultima = {"testo": _taglio(testo), "voce": _taglio(voce), "fonte": fonte[:160]}
    if ultima["testo"] != testo or ultima["voce"] != voce:
        ultima["tagliata"] = True
        ultima["testo"] += " … Il resto è nella risposta precedente."
    return ultima
_RIPETERE = re.compile(r"\b(?:ripet\w*|ridic\w*|ridimmi|come hai detto|cosa hai detto|che hai detto|non ho sentito|"
                       r"non ho capito|non ho sentito bene|non ti ho sentito|non l ho sentito)\b")


# Parole di chi chiede soltanto di ridire: se resta qualunque altra parola («il numero di telefono di Rossi», «chi è
# il giudice») la frase è una domanda vera e si risponde (revisione del 25/12/2026).
_SOLO_RIPETERE = set("""scusa scusi scusami mi me ce te lo la li le l puoi potresti puo potrebbe ripeti ripetere ripetimi ripeta
ripeto
ripetermelo ripetermi ripetilo ripetila ridici ridimmi ridica ridirmi dire per favore cortesia bene non ho ti capito sentito
cosa come che hai ha detto lex avvocato eh prego ancora di nuovo un una attimo momento piu piano lentamente forte ultima
ultimo risposta quello quella quanto appena altra volta ok allora aspetta senti""".split())


def _chiede_di_ripetere(question):
    """Frase con cui l'avvocato chiede soltanto di ridire l'ultima risposta (ripetere, non avere sentito o capito)."""
    q = norm(question)
    return bool(q and _RIPETERE.search(q) and set(q.split()) <= _SOLO_RIPETERE)


# Parole che da sole non chiedono nulla: chi le sente al telefono risponde «Mi dica» e aspetta (telefonate del
# 25/12/2026: «Allora.», rimasto da un'interruzione, finiva a Lex AI e la risposta arrivava dopo 17-60 secondi).
# Le pause («un attimo», «aspetta») e la ripresa («eccomi») restano a ``lex_filo_dialogo``.
_INTERCALARI = frozenset("""allora ecco dunque ehm eh ehi em mmm mm mh mhm uhm uh beh be mah boh vediamo cioe
diciamo insomma praticamente lex""".split())
_RICHIAMI = frozenset("senti senta ascolta ascolti".split())


def _solo_intercalare(question, state=None) -> str:
    """«Mi dica.» per un intercalare detto da solo, «Certo, la ascolto.» per «senti», altrimenti "".

    Con una conferma, una scelta o una lettura in corso la frase resta ai loro gestori («mh» non conferma nulla).
    """
    state = state or {}
    if state.get("atto") or any(k in state for k in _IN_SOSPESO):
        return ""
    parole = norm(question).split()
    if not parole or len(parole) > 4 or not set(parole) <= _INTERCALARI | _RICHIAMI or set(parole) == {"lex"}:
        return ""
    return "Certo, la ascolto." if set(parole) & _RICHIAMI else "Mi dica."


_TUTTO_DETTO = "Non c’è altro da leggere: le ho già detto tutto. Se vuole, glielo ripeto."
# Chiavi del contesto che hanno un seguito proprio per «continua»: elenchi, letture, conferme in sospeso.
_HA_UN_SEGUITO = ("resto", "more", "lettura", "atto", "atti_offset", "norma", "history", "choices", "conferma_lex",
                  "operazione", "atto_in_sospeso", "offer", "offerta", "compensi", "pending")


# Una ricerca non riuscita non è una risposta detta per intero: «continua» non può sentirsi dire «le ho già detto tutto».
_NON_RIUSCITA = re.compile(r"\bè lent[oa]\b|\bnon (?:risponde|ha completato|ho trovato|trovo|riesco)\b|\briprov\w+", re.IGNORECASE)


def _niente_altro(question, state):
    """«Leggimi il resto», «continua» dopo una risposta detta per intero: non è una ricerca nuova (26/12/2026)."""
    from web.services.lex_voce_naturale import chiede_il_resto

    detta = (state.get("ultima") or {}).get("voce") or ""
    if not detta or _NON_RIUSCITA.search(detta) or any(state.get(k) for k in _HA_UN_SEGUITO):
        return False
    return chiede_il_resto(question) and bool(re.search(
        r"\b(?:il resto|il seguito|risposta completa|continu\w+|prosegu\w+|avanti)\b", norm(question)))


def dialogue(question, token, opened="", interrupted="", _riformulata=False, _premessa=""):
    from lex.ambito_domande import (
        chiede_il_proprio_compenso, estranea_allo_studio, questione_giuridica, questione_in_generale, storia_con_una_regola, termine_di_legge,
        termine_di_un_atto,
    )
    from lex.harness import decisione
    from lex.harness.fattispecie.materia_domande_frequenti import domanda_frequente
    from lex.harness.voci_vicine import questione_di_legge
    from web.services import lex_colloquio_battute as battute
    from web.services import lex_colloquio_naturale as naturale
    from web.services import lex_colloquio_vita as vita
    from web.services.lex_dialogo_professionale import colloquio

    signer = context_signer()
    naturale.testi_liberi_dichiarati()  # una dichiarazione rimasta da un turno precedente non vale per questo
    naturale.prepara()
    state = {}
    if token:
        try:
            state = signer.loads(token, max_age=900)
        except BadData as exc:
            state = _dopo_la_pausa(signer, token, exc)
            if state is None:
                return {"text": _SOSPESO_SCADUTO, "voice": _SOSPESO_SCADUTO, "context": "", "source": ""}
    ultima = state.get("ultima") or {}
    if ultima.get("voce") and not state.get("atto") and _chiede_di_ripetere(question):
        # Chiesto di ripetere: una persona ridice quello che ha appena detto, non cerca altro (prova a voce del
        # 24/12/2026). Nella lettura di un atto resta la ripetizione propria della lettura.
        inizio = "Certo, le ripeto l’inizio. " if ultima.get("tagliata") else "Certo, le ripeto. "
        return {"text": ultima.get("testo") or ultima["voce"], "voice": inizio + ultima["voce"],
                "source": ultima.get("fonte", ""), "context": signer.dumps(state)}
    if _niente_altro(question, state):
        return {"text": _TUTTO_DETTO, "voice": _TUTTO_DETTO, "source": "", "context": token}
    if attesa := _solo_intercalare(question, state):
        # Il contesto resta lo stesso: l'offerta in sospeso e «me lo ripeti?» valgono ancora.
        return {"text": attesa, "voice": attesa, "source": "", "context": token}
    if ponte_attivo() and not interrupted and not any(state.get(k) for k in ("atto", "scelta_lex", *_IN_SOSPESO)):
        # «E quindi?», «ho capito», «può parlare più piano?»: si risponde subito, senza ricerche (27/12/2026).
        battuta, al_posto = battute.risposta(norm(question), ultima=ultima, resto=bool(state.get("resto")))
        if battuta:
            return {"text": battuta, "voice": battuta, "source": "", "context": token}
        question = al_posto or question
    from web.services import lex_colloquio_scelte as scelte

    altre_lex = state.pop("altre_lex", None)
    # Con una conferma o una richiesta a metà il «no» la fa cadere (``_turno_operazione``): rispondere qui la lascerebbe
    # valida, e un «sì, confermo» detto dopo eseguirebbe ciò che è stato appena rifiutato (28/12/2026).
    in_sospeso = any(state.get(k) for k in ("atto", *_IN_SOSPESO))
    if altre_lex and not in_sospeso and scelte.non_era_questo(question, altre_lex, resto_offerto=bool(state.get("resto"))):
        state = {k: v for k, v in state.items() if k != "resto"} | {"scelta_lex": altre_lex}
        interrupted = ""
        if scelte.domanda_scelta(question, altre_lex) in {"", "no", "quale"}:
            testo = scelte.richiede(altre_lex)
            return {"text": testo, "voice": testo, "source": "", "context": signer.dumps(state)}
    elif (ponte_attivo() and not in_sospeso and not interrupted and str(ultima.get("fonte", "")).startswith("Lex AI") and not state.get("scelta_lex")
          and scelte.non_era_questo(question, {"nomi": []}, resto_offerto=True)):
        # Nessun'altra lettura da proporre: Lex chiede un particolare, non di ripetere la stessa frase.
        return {"text": scelte.NESSUNA, "voice": scelte.NESSUNA, "source": "", "context": token}
    repair = state.pop("repair", None)
    storia = state.pop("storia", None) or []
    ultimo = state.pop("ultimo_fascicolo", "") or state.get("case", "")
    pause_voice = False
    lex_ai = None
    tentata = False  # il modello ha già provato a capire questa frase: non si richiama
    fuori = False  # vita quotidiana (lex_colloquio_vita): al posto di Lex AI risponde la frase onesta
    if interrupted and not _e_correzione(question):
        # Una domanda nuova detta sopra la voce di Lex («aspetta, e domani?») è una domanda nuova, con la stessa
        # conversazione; solo «no, intendevo…» o un numero di ruolo correggono la verifica interrotta (24/12/2026).
        # Se Lex non aveva ancora risposto, il browser non ha il contesto nuovo: un seguito («e domani?») prende
        # l'argomento dalla domanda interrotta, che è sempre più recente del contesto.
        try:
            argomento = topic(norm(interrupted), None)
        except Clarify:
            argomento = ""
        if argomento:
            state["topic"] = argomento
        interrupted = ""
    from web.services import lex_segretaria as segretaria

    # Promemoria offerto all'apertura della chiamata («vuole che gliele legga?»): il sì diventa la domanda.
    question, rifiuto = segretaria.risposta_all_offerta(question, state.pop("offerta", ""))
    # «La prima», «quella del testamento» dopo «Intende questo o quello?»: torna la domanda di prima con la voce scelta.
    proposte_lex = state.pop("scelta_lex", None)
    scelta = "" if (interrupted or rifiuto) else scelte.domanda_scelta(question, proposte_lex)
    racconto = state.pop("racconto", None)
    if scelta in {"quale", "no"}:
        testo = scelte.richiama(proposte_lex) if scelta == "quale" else scelte.NESSUNA
        if scelta == "no":
            state["racconto"] = scelte.racconto_in_sospeso(proposte_lex)
        return {"text": testo, "voice": testo, "source": "", "context": token if scelta == "quale" else signer.dumps(state)}
    if (not (interrupted or rifiuto or repair) and not any(state.get(k) for k in ("topic", "case", "atto", *_IN_SOSPESO))
            and scelte.scelta_a_vuoto(question, proposte_lex)):
        return {"text": scelte.A_VUOTO, "voice": scelte.A_VUOTO, "source": "", "context": token}
    # Dopo «nessuna di queste» il particolare aggiunto si legge insieme alla frase di prima, senza le voci rifiutate.
    completo = "" if (interrupted or rifiuto or scelta) else scelte.racconto_completo(question, racconto)
    question = scelta or completo or question
    try:
        retry = 0 if interrupted else state.pop("rettifica_udienza", 0)
        if interrupted or retry:
            opened, state = "", {}
        letto = _turno_resto(question, state) if not (rifiuto or scelta or completo) else None
        operazione = _turno_operazione(question, state, storia, opened) if not (rifiuto or letto or scelta or completo) else None
        cortesia = _cortesia(question) if not (operazione or letto or scelta or completo) else None
        # «Quanto tempo ho per fare appello?» senza una pratica in discorso: risponde la legge, non lo scadenziario.
        in_generale = (ponte_attivo() and not (interrupted or retry or opened or state.get("case") or state.get("atto"))
                       and not any(k in state for k in _IN_SOSPESO) and not _nome_detto(question)
                       and not _segue_il_compenso(question, state))
        di_un_atto = in_generale and termine_di_un_atto(question)  # prima lo scadenziario, poi la legge
        # «Quanto posso chiedere per un decreto ingiuntivo da 8.000 euro?» è la parcella dell'avvocato, non la regola.
        di_legge = bool(scelta or completo) or in_generale and not di_un_atto and not chiede_il_proprio_compenso(question) and (
            termine_di_legge(question) or domanda_frequente(question) or questione_in_generale(question)
            or storia_con_una_regola(question)
            or not (letto or rifiuto or operazione or cortesia) and questione_di_legge(question))
        if not (_riformulata or letto or rifiuto or operazione or cortesia or interrupted or retry or di_legge) \
                and _da_capire(question, state, segretaria):
            # Frase detta liberamente («mi ricordi cosa devo fare la settimana dopo?»): il modello locale la riporta
            # a una richiesta che il colloquio sa leggere; i dati restano quelli del colloquio (24/12/2026).
            if estranea_allo_studio(question):
                # Vita di tutti i giorni detta con parole sue («a piedi o in macchina?»): il modello non serve.
                fuori = True
            else:
                richiesta, tentata = naturale.capisci(question, storia), True
                if richiesta == naturale.NON_CAPITA:
                    return _non_capita(token)
                if richiesta == naturale.FUORI_AMBITO:
                    fuori = True
                elif richiesta is not None:
                    question, _riformulata = richiesta, True
        if letto:
            text, source, state, lex_ai = letto
        elif rifiuto:
            text, source, state = rifiuto, "", {}
        elif ponte_attivo() and not operazione and (
                # Dopo il saluto d'apertura («Buonasera, Avvocato Rossi») il cognome non si ripete: al primo turno la
                # storia è ancora vuota e lo dice lo stato dell'apertura (prova a voce h11 del 25/12/2026).
                saluto := segretaria.risposta_al_saluto(norm(question), in_corso=bool(storia or state.get("salutato")))):
            text, source = saluto, ""
        elif ponte_attivo() and not operazione and (presentazione := segretaria.presentazione(norm(question))):
            text, source = presentazione, ""
        elif cortesia:
            text, source, state = cortesia
            # «Grazie, per ora è tutto»: Lex saluta e smette di ascoltare, come chi chiude una telefonata.
            detto = re.sub(r"\bad (dopo|domani|presto)\b", r"a \1", norm(question))
            pause_voice = bool(_CONGEDO_FINALE.fullmatch(detto) or _GRAZIE_DOPO.fullmatch(detto))
        elif operazione:
            text, source, state, lex_ai = operazione
        elif retry and norm(question) in {"si", "esatto", "si grazie", "quella", "proprio quella", "confermo"}:
            text, source = "Per trovare l’udienza mi servono ancora il numero di ruolo e l’anno.", ""
            if retry == 1:
                state = {"rettifica_udienza": 2}
            else:
                text = "Lasciamo in sospeso l’udienza. Può scrivermi l’RG completo quando lo ha davanti."
                pause_voice = True
                state = {"rettifica_udienza": 3}
        elif interrupted or (retry and re.fullmatch(r"(?:rg |r g |registro generale )?(?:n |numero )?"
                                                   r"\d{1,8} (?:del |barra )?(?:19|20)\d\d", norm(question))):
            key, clarification = _rettifica_udienza(question, interrupted, retry)
            if clarification:
                text, source, state = clarification
            else:
                text, source, state = colloquio("Prossima udienza di questa pratica", {"case": key}, key)
        elif di_legge:
            with decisione.senza(racconto["scartate"] if completo else ()):
                text, source, state, lex_ai = _con_lex_ai(question, state, storia, opened)
        elif ponte_attivo() and (risposta_panoramica := panoramica(question, dict(state, ultimo_fascicolo=ultimo or _aperto_citato(question, opened)))) is not None:
            text, source, state = risposta_panoramica
        elif ponte_attivo() and (risposta_seguito := seguito(question, dict(state, storia=storia))) is not None:
            text, source, state = risposta_seguito
        elif (consultazione := _turno_consultazione(question, state, storia, opened)) is not None:
            text, source, state, lex_ai = consultazione
        elif (compensi := _turno_compensi(question, state, storia, opened)) is not None:
            text, source, state, lex_ai = compensi
        elif ponte_attivo() and (norma := _turno_norma(question, state, storia, opened)) is not None:
            text, source, state = norma
        elif fuori:
            # Nessun gestore dello studio ha riconosciuto la frase ed è vita quotidiana: una persona risponde subito,
            # non dopo un minuto di ricerche di Lex AI (prova a voce del 25/12/2026, «lavaggio: a piedi o in macchina?»).
            if (agenda := _vita_quotidiana(question, token, opened)) is not None:
                return agenda
            text, source = vita.risposta(), ""
        elif _materia_per_lex_ai(question, state) or di_un_atto:
            text, source, state, lex_ai = _con_lex_ai(question, state, storia, opened)
        else:
            prima = dict(state)
            text, source, state = colloquio(question, state, opened)
            if (not (_riformulata or tentata) and not interrupted and text.startswith(_NESSUN_CLIENTE)
                    and not _nome_detto(question)):
                if ponte_attivo() and questione_giuridica(question):
                    # «Il mio cliente ha avuto un incidente, a chi chiede i danni?»: una domanda di diritto detta in
                    # generale, non la ricerca di un cliente; va a Lex AI senza riformularla (prova del 25/12/2026).
                    text, source, state, lex_ai = _con_lex_ai(question, prima, storia, opened)
                elif estranea_allo_studio(question):
                    # «Dove compro un caricabatterie per il telefono?» è vita quotidiana anche senza il modello della
                    # voce, che di notte Lex AI può aver tolto dalla scheda video (prova a voce del 26/12/2026).
                    if (agenda := _vita_quotidiana(question, token, opened)) is not None:
                        return agenda
                    text, source, state = vita.risposta(), "", {}
                else:
                    # «Dove compro un caricabatterie per il telefono?»: «telefono» fa cercare i recapiti di un cliente
                    # che la frase non nomina. Il modello locale la rilegge una volta, come le frasi senza argomento.
                    richiesta, tentata = naturale.capisci(question, storia), True
                    if richiesta == naturale.NON_CAPITA:
                        return _non_capita(token)
                    if richiesta == naturale.FUORI_AMBITO:
                        if (agenda := _vita_quotidiana(question, token, opened)) is not None:
                            return agenda
                        text, source, state = vita.risposta(), "", {}
                    elif richiesta is not None:
                        return dialogue(richiesta, token, opened, interrupted, _riformulata=True)
    except db.TooMany:
        text, source, state = "Ci sono molti risultati. Può precisare il numero di ruolo e l’anno?", "", {}
    except PermissionError:
        text, source, state = "Questi dati non sono disponibili con i permessi attuali.", "", {}
    except Clarify as exc:
        text, source = str(exc), ""
        # Frase detta liberamente che le regole non riconoscono: il modello locale la riporta a una richiesta
        # che il colloquio sa leggere, una volta sola, e i dati li legge di nuovo il colloquio (24/12/2026).
        if not (_riformulata or tentata) and not interrupted and (exc.repair == "topic" or text.startswith("Non trovo un cliente")):
            if not any(k in state for k in _IN_SOSPESO) and (richiesta := naturale.capisci(question, storia)) is not None:
                if richiesta == naturale.NON_CAPITA:
                    return _non_capita(token)
                if richiesta != naturale.FUORI_AMBITO:
                    return dialogue(richiesta, token, opened, interrupted, _riformulata=True)
                fuori = True
        if not interrupted and not state.get("atto") and (
                fuori or (exc.repair == "topic" and estranea_allo_studio(question))):
            if (agenda := _vita_quotidiana(question, token, opened)) is not None:
                return agenda
            text, source, exc.repair = vita.risposta(), "", None
        else:
            lex_ai = _domanda_per_lex_ai(exc, question, dict(state, storia=storia), opened)
            lex_ai = _con_guida(question, lex_ai) if lex_ai else lex_ai
        if lex_ai:
            state, lex_ai = _con_le_scelte(question, _stato_dopo_lex_ai(state, lex_ai), lex_ai)
            text, source = lex_ai[0], lex_ai[2]
            exc.repair = None
        if exc.repair in {"topic", "unbound_reply", "document"}:
            kind = "document" if state.get("atto") else exc.repair
            last = repair["attempt"] if repair and repair["kind"] == kind else 0
            attempt = min(3, last + 1)
            text = _repair_prompt(kind, attempt, opened or state.get("case"))
            pause_voice = attempt == 3
            if not pause_voice:
                state["repair"] = {"kind": kind, "attempt": attempt}
    # La risposta dei dati detta come in una telefonata; resta quella dei dati se la guardia dei fatti la scarta.
    # Si riformula solo una risposta che ha dichiarato i suoi testi liberi (anche nessuno): altrimenti resta com'è.
    liberi = naturale.testi_liberi_dichiarati()
    # Si riformulano solo le risposte costruite dai dati strutturati dello studio; PEC, documenti e atti li scrive
    # qualcun altro e si leggono come sono (revisione di sicurezza del 24/12/2026).
    naturale_detto = None if (lex_ai or pause_voice or state.get("conferma_lex") or text.startswith("Riassunto di ")
                              or state.get("atto") or (source or "") not in naturale.FONTI_RIFORMULABILI
                              or liberi is None) \
        else naturale.parla(question, text, storia, liberi)
    voice = lex_ai[1] if lex_ai else colloquio_parlato(naturale_detto or text)
    if not lex_ai:
        # Codici fiscali, IBAN e targhe si leggono lettera per lettera solo se la domanda lo chiede.
        from lex.voce_giuridica import chiede_lettura_per_esteso, codici_riservati

        if chiede_lettura_per_esteso(question):
            voice = codici_riservati(voice, per_esteso=True)
    if ponte_attivo():
        # I nomi dei documenti si dicono senza estensione e senza codici del deposito.
        from web.services.lex_segretaria_documenti import voce_documenti

        voice = voce_documenti(voice)
        if not lex_ai:
            from web.services.lex_voce_naturale import quadro_parlato, resto_parlato

            voice = quadro_parlato(voice)
            if text.startswith("Riassunto di ") and len(voice) > 650 and not state.get("conferma_lex"):
                # Un riassunto lungo al telefono si dice a porzioni: prima le parti e le richieste, poi, se
                # l'avvocato lo chiede («sì», «continua»), il seguito. Il testo scritto resta completo.
                detto, avanzo = resto_parlato(text, massimo=450)
                if avanzo:
                    voice = voce_documenti(detto)
                    state["resto"], state["resto_fonte"] = avanzo[:1800], source[:160]
    if _premessa:
        # Domanda di vita quotidiana con un giorno: prima la frase onesta, poi ciò che dice l'agenda di quel giorno.
        text, voice = vita.con_agenda(_premessa, text, source), vita.con_agenda(_premessa, voice, source)
    if ponte_attivo() and not interrupted:
        state["storia"] = storia
        # La pratica di cui si sta parlando resta il riferimento dei seguiti («ci sono documenti?»).
        if state.get("case") or ultimo:
            state["ultimo_fascicolo"] = state.get("case") or ultimo
        aggiorna_storia(state, question, voice)
        state["ultima"] = _ultima_risposta(text, voice, source)
    result = {"text": text, "voice": voice, "source": source, "context": signer.dumps(state) if state else ""}
    if pause_voice:
        result["pause_voice"] = True
    return result


def resolve(question, state, opened):
    now = datetime.now(db.ROME).replace(tzinfo=None)
    q = norm(question)
    if q in {"ricomincia", "cambia argomento", "nuova ricerca", "azzera", "ripartiamo"}:
        return "Ho chiuso il riferimento precedente. Cosa vuole consultare?", "", {}
    if q in {"grazie", "buongiorno", "ciao", "buonasera", "salve", "ciao lex", "aiuto", "cosa puoi fare"}:
        return "Posso consultare lo studio in sola lettura. Indicami una pratica, un cliente o un periodo per agenda e PEC.", "", state
    offset = 0
    choice = re.fullmatch(r"(?:(?:il|la|numero) )?(prim[oa]|second[oa]|terz[oa]|[123])", q)
    if not choice and len(state.get("choices") or []) == 1 and re.fullmatch(
            r"(?:si|sì|esatto|esattamente|certo|confermo|proprio (?:lui|lei)|si (?:lui|lei|esatto|proprio (?:lui|lei)))", q):
        choice = re.fullmatch(r"(1)", "1")  # «Intende Rossi Mario?» «Sì.»: l'unica scelta proposta
    if state.get("hearing_refs") and (choice or re.search(r"\b(?:del|della|sul|sulla|dell|per la|per il) (prim[oa]|second[oa]|terz[oa])\b", q)) and not rg(question):
        ordinal = choice[1] if choice else re.search(r"\b(prim[oa]|second[oa]|terz[oa])\b", q)[1]
        idx = "pst".index(ordinal[0]) if ordinal.isalpha() else int(ordinal) - 1
        refs = state["hearing_refs"]
        if idx >= len(refs) or not refs[idx]:
            raise Clarify("Mi indichi il numero di ruolo e l’anno del fascicolo?")
        question = ("fascicolo" if choice else question) + " RG " + refs[idx]
        q = norm(question)
        state = {}
    if choice and state.get("choices"):
        index = {"p": 0, "s": 1, "t": 2}.get(choice[1][0], int(choice[1]) - 1 if choice[1].isdigit() else 0)
        if index >= len(state["choices"]):
            raise Clarify("Indica uno dei numeri che ho appena elencato.")
        key = state["choices"][index]
        state = {state["pick"]: key}
        q = "cliente" if "client" in state else "fascicolo"
        question = q
    elif q in {"continua", "avanti", "gli altri", "le altre"} and state.get("more"):
        question = state["more"]
        q = norm(question)
        offset = state["offset"]
    if re.search(r"\b(tutto lo studio|in generale|tutti i clienti|tutte le pratiche|tutti i fascicoli)\b", q):
        state = {}
        q = q.replace("in generale", "").replace("tutto lo studio", "")
    kind = topic(q, state.get("topic"))
    number = rg(question)
    if number:
        kind = kind or "fascicoli"
    if not kind and state.get("pending"):
        kind = state["pending"]
    if not kind:
        raise Clarify("Può precisare che cosa vuole consultare?", repair="topic")
    permission = {"pec": "messaggi", "recapiti": "clienti", "depositi": "fascicoli",
                  "udienze": "agenda", "appuntamenti": "agenda", "impegni": "agenda",
                  "scadenze": "scadenziario"}.get(kind, kind)
    # Gli impegni uniscono agenda e scadenziario: basta poter leggere uno dei due, l'altro resta escluso.
    if not (db.allowed(permission + ".leggi") or (kind == "impegni" and db.allowed("scadenziario.leggi"))):
        raise PermissionError
    opened_reference = bool(opened and not number and re.search(
        r"\b(?:quest[oa] (?:fascicolo|pratica|causa)|"
        r"(?:fascicolo|pratica|causa)(?: che (?:sto|stiamo|abbiamo))? "
        r"(?:consultando|guardando|esaminando|apert[oa]|qui davanti|in questa schermata))\b", q
    ))
    words = [] if opened_reference else (search_terms(q) if not number else [])
    explicit = bool(number or words and re.search(r"\b(fascicolo|pratica|causa|cliente|assistito|assistita|per|di|del|della)\b", q))
    case = client = None
    cid, fid = state.get("client", ""), state.get("case", "")
    if not explicit and (re.search(r"\b(in studio|dello studio)\b", q) or (kind == "pec" and "in arrivo" in q)):
        fid = cid = ""
    if (explicit and words) or number or (words and kind in {"clienti", "recapiti", "fascicoli"}):
        fid = cid = ""
    if (not explicit and not opened_reference and kind in {"udienze", "appuntamenti", "scadenze", "impegni"}
            and (re.search(r"\b(?:ho|abbiamo|devo|dobbiamo)\b", q) or _AGENDA_DETTA.search(q))
            and re.search(r"\b(?:oggi|domani|dopodomani|settimana|mese|lunedi|martedi|mercoledi|giovedi|venerdi|sabato|domenica)\b", q)
            and not re.search(r"\b(?:pratica|causa|fascicolo|cliente|procedimento)\b", q)):
        # «Quali udienze ho questa settimana?» e «sono libero domani?» riguardano l'agenda dell'avvocato, non la pratica
        # di cui si parlava (revisione del 25/12/2026: dentro una pratica si rispondeva «libero» con un termine altrove).
        fid = cid = ""
    if (not explicit and not opened_reference and kind == "pec"
            and re.search(r"\b(?:ci sono|sono arrivat\w*|e arrivat\w*|nuov[ae]|oggi|stamattina|ieri)\b", q)
            and not re.search(r"\b(?:pratica|causa|fascicolo|cliente|quest[oa]|su[oaei]|suoi|lui|lei|stess[oa])\b", q)):
        # «Ci sono PEC nuove oggi?» riguarda la casella dello studio, non il cliente di cui si parlava (prova a voce
        # del 25/12/2026: dopo il telefono di un cliente si cercava il suo domicilio PEC).
        fid = cid = ""
    if opened_reference:
        fid, cid = opened, ""
    if fid:
        case = db.case_by_id(fid)
        if case is None:
            raise PermissionError
    if cid:
        if not db.allowed("clienti.leggi"):
            raise PermissionError
        client = helpers.get_clienti().get(cid)
        if not client:
            raise PermissionError

    def choose(rows, key, title, display):
        visible = rows[offset:offset+3]
        if not visible:
            return f"Non trovo altre corrispondenze in {title}.", title, {}
        options = " ".join(f"{i}. {display(row)}." for i, row in enumerate(visible, 1))
        follow = {"choices": [v.id for v in visible], "pick": key, "topic": kind}
        if len(rows) > offset+3:
            follow.update(more=question, offset=offset+3)
        return f"{title}: {options} Quale vuole approfondire?" + (" Può anche dire continua." if "more" in follow else ""), title, follow

    if kind in {"clienti", "recapiti"} and case and not number:
        if not case.id_cliente:
            raise Clarify("Nel fascicolo non risulta un cliente collegato.")
        client = helpers.get_clienti().get(case.id_cliente)
        if not client:
            raise PermissionError
    elif not number and words and (kind in {"clienti", "recapiti"} or "cliente" in q):
        candidates, confermare = (cliente_detto(words, helpers.get_clienti().tutti(), q) if db.allowed("clienti.leggi")
                                  else ([], False))
        if not candidates:
            return "Non trovo un cliente con questo nominativo. Può precisare nome e cognome?", "Anagrafica", {"pending": "clienti"}
        if confermare and len(candidates) == 1:
            return (f"Intende {short(candidates[0].nome_completo)}? Mi dica sì, oppure nome e cognome.", "Anagrafica",
                    {"choices": [candidates[0].id], "pick": "client", "topic": kind})
        if len(candidates) > 1:
            return choose(candidates, "client", "Clienti", lambda c: short(c.nome_completo))
        client = candidates[0]
    if (kind in {"fascicoli", "depositi"} and not case) or number or (explicit and not client and words):
        if not number and not words and not client:
            return "Quale fascicolo vuole consultare? Mi dica il numero di ruolo con l’anno oppure il nome del cliente.", "", {"pending": "fascicoli"}
        records = db.cases(number.split("/")[0] if number else max(words, key=len, default=""), client.id if client else "")
        if number:
            records = [f for f in records if reference(f) == number]
        elif not client:
            records = [f for f in records if matches(words, f"{f.titolo} {f.nome_cliente} {f.controparte} {f.numero}")]
        if not records:
            return "Non trovo una pratica visibile con questo riferimento. Può precisare RG e anno?", "Fascicoli", {"pending": "fascicoli"}
        if len(records) > 1:
            return choose(records, "case", "Fascicoli", label)
        case = records[0]
    if kind in {"clienti", "recapiti"}:
        if case and case.id_cliente:
            client = helpers.get_clienti().get(case.id_cliente)
        if not client:
            return "Di quale cliente parliamo? Indicami il nome o la ragione sociale.", "", {"pending": kind}
        context = {"case": case.id} if case else {"client": client.id}
        # L'anagrafica è fatta di campi strutturati inseriti dallo studio: nessun testo libero da nascondere.
        from web.services import lex_colloquio_naturale as naturale

        naturale.dichiara_testi_liberi(())
        return describe_client(client, q, kind == "recapiti"), "Anagrafica", dict(context, topic=kind)
    current = {"topic": kind}
    if case:
        current["case"] = case.id
    elif client:
        current["client"] = client.id
    if kind == "fascicoli":
        return describe_case(case, q), "Fascicolo", current
    if kind == "impegni":
        return impegni(q, question, current, now, case, client, offset)
    return events(kind, q, question, current, now, offset, case, client)


def already_held(kind, gone, end):
    """Periodo senza impegni futuri ma con impegni già trascorsi (es. «questa settimana» chiesto di sabato).

    Gli impegni dello stesso giorno, dello stesso tipo e dello stesso ufficio si dicono insieme, con i numeri di ruolo.
    """
    groups = {}
    for dt, written, detail, office in gone:
        when = f"{dt:%d/%m/%Y}" if written else f"{dt:%d/%m/%Y alle %H:%M}"
        groups.setdefault((when, written, office), []).append(detail)
    hearings = kind == "udienze"
    rows = []
    for (when, written, office), details in list(groups.items())[:3]:
        details = list(dict.fromkeys(filter(None, details)))
        if written:
            what = ("trattazione scritta in sostituzione dell’udienza" if len(details) < 2
                    else f"{len(details)} trattazioni scritte in sostituzione dell’udienza")
        else:
            what = "" if len(details) < 2 else f"{len(details)} {'udienze' if hearings else 'appuntamenti'}"
        rows.append(", ".join(filter(None, [when, what, office, ", ".join(details)])))
    text = (f"Da oggi fino al {end:%d/%m/%Y} non risultano {'altre udienze' if hearings else 'altri appuntamenti'} in Agenda. "
            f"Nel periodo sono già {'trascorse' if hearings else 'trascorsi'}: {'; '.join(rows)}.")
    if len(groups) > 3:
        text += " Ce ne sono anche in altri giorni del periodo."
    return text


def nessun_riscontro(title):
    """Elenco vuoto: una sola frase chiara, mai «non trovo riscontri» seguito dal titolo di un elenco."""
    title = re.sub(r", dal(?:la)? più recente", "", title)
    if not title.startswith("PEC "):
        title = title[:1].lower() + title[1:]
    return ("Non ci sono " if title.startswith("PEC non lette") else "Non risultano ") + title + "."


def events(kind, q, question, state, now, offset, case, client, periodo=None):
    start, end = periodo or period(q, now.date(), kind)
    day = start.strftime("%d/%m/%Y")
    interval = f"il {day}" if start == end else f"dal {day} al {end:%d/%m/%Y}"
    if start == date.min:
        interval = f"fino al {end:%d/%m/%Y}"
    prefix = f"Per {label(case)}. " if case else (f"Per {short(client.nome_completo)}. " if client else "")
    items = []
    warning = ""
    slots = []
    if kind == "depositi":
        rows = sorted(case.depositi_pct, key=lambda x: db.instant(x.timestamp) or datetime.min, reverse=True)
        for row in rows:
            items.append(f"{dated(row.timestamp)}, {short(row.tipo_atto)}. Stato registrato: {short(row.stato).replace('_', ' ')}")
        source, title = "Depositi del fascicolo", "Depositi registrati, dal più recente"
    elif kind in {"udienze", "appuntamenti"}:
        source, title = "Agenda", f"{kind.capitalize()} in agenda {interval}"
        if kind == "udienze":
            title = f"Udienze in agenda {interval}, escluse le trattazioni scritte"
        written_only = kind == "udienze" and bool(re.search(r"\b(note scritte|note sostitutive|trattazione scritta|cartolare)\b", q))
        if written_only:
            title = f"Trattazioni scritte in agenda {interval}"
        schedule = sorted(db.appointments(start, end, kind == "udienze"), key=lambda e: e.data_ora_dt)
        notes = []
        gone = []
        for event in schedule:
            dt = event.data_ora_dt
            written = kind == "udienze" and written_hearing(event)
            # L'ora dello slot non può far risultare scaduta una trattazione scritta.
            past = dt.date() < now.date() if written else dt < now
            if client and event.id_cliente != client.id:
                continue
            if past and end >= now.date() and (start != end or "prossim" in q):
                # Impegni del periodo chiesto già trascorsi: non si elencano come futuri, ma non si tacciono.
                if start != end and dt.date() >= start and (not case or event.id_fascicolo == case.id):
                    gone.append((dt, written, short(event.procedimento) or short(event.titolo, 90), _ufficio(event, 75), event))
                continue
            extra = ""
            if case and event.id_fascicolo != case.id:
                if event.id_fascicolo or not reference(case) or rg(event.procedimento) != reference(case):
                    continue
                if event.id_cliente and event.id_cliente != case.id_cliente:
                    continue
                extra = "Coincidenza di RG, collegamento da verificare"
            ref = rg(event.procedimento)
            if kind == "udienze":
                if written:
                    if not written_only:
                        notes.append((dt.date(), ref, event))
                        continue
                elif written_only:
                    continue
                fields = [short(event.procedimento) or short(event.titolo, 90),
                          _ufficio(event, 75), extra]
            else:
                fields = [short(event.titolo), short(event.luogo), short(event.procedimento), extra]
            detail = ", ".join(dict.fromkeys(filter(None, fields)))
            if written_only:
                items.append((f"{dt:%d/%m/%Y} (data in Agenda)", detail, event,
                              ". Orario di deposito non verificato: consulta il provvedimento"))
                continue
            slots.append((dt.replace(second=0, microsecond=0), detail, ref, event))
            items.append((f"{dt:%d/%m/%Y alle %H:%M}", detail, event, ""))
        if notes and not offset:
            earlier = [n for n in notes if not slots or n[0] <= slots[0][0].date()]
            if earlier:
                moment = earlier[0][0]
                group = [n for n in earlier if n[0] == moment]
                refs = ", ".join(dict.fromkeys(ruolo_e_cliente("RG " + n[1], n[2], case, client) for n in group[:3] if n[1]))
                prefix += (f"Il {moment:%d/%m/%Y} risultano in Agenda trattazioni scritte "
                           f"in sostituzione dell’udienza{': ' + refs if refs else ''}. Orario di deposito non verificato. "
                           "Verifica i provvedimenti prima di organizzare la comparizione. ")
        if slots and kind == "udienze" and not written_only and re.search(r"\b(prossima|prima)\b", q) \
                and not re.search(r"\b(?:prossima settimana|settimana prossima)\b", q):
            return hearing_slot(slots, offset, prefix, state, question, case, client)
        if slots and kind == "udienze":
            state["hearing_refs"] = [row[2] for row in slots[offset:offset+3]]
    elif kind == "scadenze":
        source, title = "Scadenziario", f"Scadenze aperte {interval}"
        for due, item in db.deadlines(start, end, case.id if case else "", client.id if client else ""):
            # Titolo senza la coda tecnica, con la pratica; la stessa scadenza registrata da più ricevute PEC dello
            # stesso evento si dice una volta sola, come negli impegni (25/12/2026).
            titolo = str(item.titolo).split(" — ")[0].strip() or str(item.titolo)
            voce = (f"{due:%d/%m/%Y}, {short(titolo)}" + ("" if case else _di_quale_pratica(item))
                    + (", termine perentorio" if item.perentorio else ""))
            if voce not in items:
                items.append(voce)
    else:
        source = "PEC ricevute"
        rows, partial = db.inbox()
        unread = bool(re.search(r"non lett|da leggere|ancora (?:da )?leggere|devo (?:ancora )?leggere|non ho (?:ancora )?letto|da aprire", q))
        title = ("PEC non lette" if unread else "PEC ricevute") + (" " + interval if start != date.min else "") + ", dalla più recente"
        if partial:
            warning = " Verifica limitata alle ultime 100 PEC indicizzate con data disponibile."
        if client:
            address = str(client.recapiti.pec or "").strip().casefold()
            if not address:
                raise Clarify("Non trovo un indirizzo PEC per il cliente. Per la casella completa chieda le PEC di tutto lo studio.")
            title += " dal domicilio PEC registrato"
        if case:
            deposits = {d.id for d in case.depositi_pct if d.id}
        pec_refs = []
        for received, row in rows:
            if not start <= received.date() <= end or (unread and row.get("stato") != "NON_LETTA"):
                continue
            subject = row.get("oggetto", "")
            if client and str(row.get("mittente") or "").strip().casefold() != address:
                continue
            link = ""
            if case and row.get("id_deposito_pct") not in deposits:
                if not reference(case) or rg(subject) != reference(case):
                    continue
                link = "Possibile corrispondenza per RG. "
            sender = short(row.get("mittente_nome") or row.get("mittente"), 80) or "mittente non indicato"
            pec_refs.append([str(row.get("id") or ""), sender])
            items.append(f"{link}{received:%d/%m/%Y alle %H:%M}, da {sender}. Oggetto: {short(subject) or 'assente'}")
    if not items and kind == "udienze" and notes:
        return prefix + f"Non trovo altre udienze {interval}.", source, state
    if not items and kind in {"udienze", "appuntamenti"} and gone:
        held = [(dt, written, ruolo_e_cliente(detail, event, case, client) if kind == "udienze" else detail, office)
                for dt, written, detail, office, event in gone]
        return prefix + already_held(kind, held, end), source, state
    if not items:
        return prefix + nessun_riscontro(title) + warning, source, state
    size = 1 if re.search(r"\b(prossima|prossimo|ultima|ultimo|prima|primo)\b", q) else 3
    if re.search(r"\b(ultima|ultimo)\b", q) and kind in {"udienze", "appuntamenti", "scadenze"}:
        items.reverse()
    # Il cliente si cerca solo per le voci dette ora: un anno di agenda non costa un anno di fascicoli.
    page = [item if isinstance(item, str) else f"{item[0]}, {con_cliente(item[1], item[2], case, client)}{item[3]}"
            for item in items[offset:offset+size]]
    more = offset + size < len(items)
    # Contesto minimo per i seguiti («cosa dice quella del tribunale?», «a che ora è?»): lex_colloquio_seguiti.
    if kind == "pec":
        state["pec_refs"] = pec_refs[offset:offset+size]
    elif kind == "udienze" and len(slots) == 1 and len(page) == 1:
        state["udienza"] = udienza_in_focus(slots[0][3])
    if more:
        state.update(more=question, offset=offset+size)
    return (prefix + title + f": {len(items)}. " + ". ".join(page) + "." + warning
            + (" Dica “continua” per proseguire." if more else "")), source, state

_CONTINUA = " Dica “continua” per proseguire."


_GIORNI = "lunedì martedì mercoledì giovedì venerdì sabato domenica".split()
MESI = "gennaio febbraio marzo aprile maggio giugno luglio agosto settembre ottobre novembre dicembre".split()


def _giorno_parlato(giorno, oggi):
    """«oggi», «domani», «lunedì 28» (con il mese se diverso da quello corrente): come lo direbbe una segretaria."""
    if giorno == oggi:
        return "oggi"
    if giorno == oggi + timedelta(days=1):
        return "domani"
    testo = f"{_GIORNI[giorno.weekday()]} {giorno.day}"
    if giorno.month != oggi.month:
        testo += " " + MESI[giorno.month - 1]
    return testo


def _di_quale_pratica(item):
    """« per la pratica X» dal fascicolo collegato o, se manca, da cliente e RG scritti nella descrizione."""
    pratica = db.case_by_id(item.id_fascicolo) if getattr(item, "id_fascicolo", "") else None
    if pratica and pratica.titolo:
        return f" per la pratica {short(pratica.titolo, 60)}"
    descrizione = str(getattr(item, "descrizione", "") or "")
    cliente = re.search(r"Cliente:\s*(.+?)(?=\s+(?:Evento|RG|Ufficio|Giudice):|$)", descrizione)
    ruolo = re.search(r"RG:?\s*(\d{1,7}/\d{4})", descrizione)
    if cliente:
        nome = " ".join(p.capitalize() if p.isupper() else p for p in cliente[1].split())
        return f" per {short(nome, 60)}" + (f", RG {ruolo[1]}" if ruolo else "")
    return f" per la causa RG {ruolo[1]}" if ruolo else ""


def impegni(q, question, state, now, case, client, offset=0):
    """Udienze, appuntamenti e scadenze dello stesso periodo, detti come in una conversazione (24/12/2026).

    Senza un periodo detto valgono i prossimi sette giorni: «che impegni ho?» non è l'anno intero.
    """
    from web.services import lex_colloquio_naturale as naturale

    oggi = now.date()
    start, end = period(q, oggi, "impegni")
    if (start, end) == (oggi, oggi + timedelta(days=365)):
        start, end = oggi, oggi + timedelta(days=7)
    if start == end:
        quando = _giorno_parlato(start, oggi)
    elif "settimana" in q:
        quando = ("la prossima settimana" if re.search(r"prossim|successiv|settimana (?:dopo|che viene|entrante)", q)
                  else "la settimana scorsa" if "scors" in q else "questa settimana")
    else:
        quando = f"dal {start:%d/%m/%Y} al {end:%d/%m/%Y}"
    voci = []
    for udienze in ((True, False) if db.allowed("agenda.leggi") else ()):
        for e in db.appointments(start, end, udienze):
            if udienze and written_hearing(e):
                continue
            if case and e.id_fascicolo != case.id:
                continue
            if client and e.id_cliente != client.id:
                continue
            if udienze:
                liberi = (short(e.procedimento), _ufficio(e, 60))
                cosa = "udienza " + con_cliente(", ".join(filter(None, liberi)), e, case, client)
            else:
                liberi = (short(e.titolo), short(getattr(e, "luogo", "") or ""))
                cosa = liberi[0] + (f" in {liberi[1]}" if liberi[1] else "")
                cosa = cosa if case or client else con_chi(cosa, e)
            voci.append((e.data_ora_dt.date(), e.data_ora_dt.strftime("%H:%M"), cosa.strip(", "),
                         tuple(t.strip(", ") for t in liberi if t.strip(", "))))
    if db.allowed("scadenziario.leggi"):
        for due, item in db.deadlines(start, end, case.id if case else "", client.id if client else ""):
            titolo = short(str(item.titolo).split(" — ")[0])
            # La pratica («per Mario Rossi, RG 166/2026») resta visibile: nomi e numeri li verifica la guardia dei fatti.
            nome = titolo[:1].lower() + titolo[1:]
            voci.append((due, "", "scade " + nome + ("" if case else _di_quale_pratica(item))
                         + (", termine perentorio" if item.perentorio else ""), (nome,) if nome else ()))
    stato = dict(state, topic="impegni")
    agenda, scadenze = db.allowed("agenda.leggi"), db.allowed("scadenziario.leggi")
    fonte = "Agenda e scadenziario" if agenda and scadenze else "Agenda" if agenda else "Scadenziario"
    # «Ho tempo lunedì?», «sono impegnato lunedì?»: una persona risponde prima sì o no (prova a voce del 25/12/2026).
    chiede_libero = re.search(r"\b(?:sono liber[oa]|siamo liberi|ho tempo|abbiamo tempo|sono disponibil[ei]|"
                              r"siamo disponibili)\b", q)
    chiede_impegni = re.search(r"\b(?:sono impegnat[oa]|siamo impegnati|ho impegni|abbiamo impegni|ho qualcosa)\b", q)

    def apertura(occupato):
        risposta = ("No, " if occupato else "Sì, ") if chiede_libero else ("Sì, " if occupato else "No, ") \
            if chiede_impegni else ""
        return risposta + quando if risposta else quando[:1].upper() + quando[1:]

    if not voci:
        naturale.dichiara_testi_liberi(())
        if not (agenda and scadenze):
            # Con una sola delle due fonti non si può dire «libero» (revisione di sicurezza del 25/12/2026).
            letto = "non ha udienze né appuntamenti" if agenda else "non ha scadenze"
            manca = "Lo scadenziario non è consultabile" if agenda else "L’agenda non è consultabile"
            return f"{quando[:1].upper() + quando[1:]} {letto}. {manca} con i permessi attuali.", fonte, stato
        cosa = "nessuna udienza, nessun appuntamento e nessuna scadenza"
        return f"{apertura(False)} è libero: {cosa}.", fonte, stato
    # La stessa scadenza registrata più volte (per esempio da due PEC dello stesso evento) si dice una volta sola.
    voci = sorted(dict.fromkeys(voci), key=lambda v: (v[0], v[1] or "99"))
    n_u = sum(v[2].startswith("udienza") for v in voci)
    n_s = sum(v[2].startswith("scade ") for v in voci)
    n_a = len(voci) - n_u - n_s
    conti = [f"{n} {sing if n == 1 else plur}" for n, sing, plur in
             ((n_u, "udienza", "udienze"), (n_a, "appuntamento", "appuntamenti"), (n_s, "scadenza", "scadenze")) if n]
    riepilogo = ", ".join(conti[:-1]) + (" e " if len(conti) > 1 else "") + conti[-1]
    pagina = voci[offset:offset + 5]
    righe = []
    for giorno, ora, cosa, _ in pagina:
        # Un giorno solo è già detto nel riepilogo: non si ripete a ogni voce («Lunedì 28 ha… Lunedì 28, scade…»).
        quando_voce = "" if start == end else _giorno_parlato(giorno, oggi)
        righe.append(", ".join(filter(None, [" ".join(filter(None, [quando_voce, "alle " + ora if ora else ""])), cosa])))
    # Titoli, luoghi, uffici e procedimenti sono testi liberi, a volte scritti da chi ha mandato la PEC: il modello
    # non li legge mai. Si dichiarano esattamente quelli detti, e solo con questa dichiarazione la voce si riformula.
    naturale.dichiara_testi_liberi(dict.fromkeys(t for voce in pagina for t in voce[3]))
    # Il seguito («sì», «continua») riprende da dove si era arrivati, senza ripetere il riepilogo (25/12/2026).
    testo = ("Proseguo. " if offset else f"{apertura(True)} ha {riepilogo}. ") + \
        " ".join(r[:1].upper() + r[1:] + "." for r in righe)
    if len(voci) > offset + 5:
        testo += f" Ce ne sono altri {len(voci) - offset - 5}: vuole che continui?"
        stato.update(more=question, offset=offset + 5)
    # Niente «vuole che le apra le scadenze nel dettaglio?»: il dettaglio è già detto e al «sì» non c'era seguito
    # («Non avevamo ancora scelto cosa controllare», prova scritta del 25/12/2026).
    return testo, fonte, stato


def udienza_in_focus(event):
    """Dati essenziali dell'udienza appena citata, firmati nel contesto del colloquio."""
    return {"quando": event.data_ora_dt.strftime("%d/%m/%Y alle %H:%M"), "luogo": short(getattr(event, "luogo", ""), 90),
            "ufficio": _ufficio(event), "rg": rg(getattr(event, "procedimento", "")) or "",
            "case": str(getattr(event, "id_fascicolo", "") or getattr(_fascicolo_udienza(event), "id", "") or "")}


def _hearing_key(event):
    """Nel contesto firmato solo il giorno e un'impronta, mai il testo delle note."""
    from hashlib import sha256

    if not getattr(event, "id", ""):
        return None
    identity = (event.id, event.data_ora_dt.isoformat(), getattr(event, "id_fascicolo", ""),
                getattr(event, "id_cliente", ""), rg(event.procedimento), event.tribunale)
    return [event.data_ora_dt.date().isoformat(), sha256(repr(identity).encode()).hexdigest()]


def _hearing_kind(event):
    # Una domanda di parte o una fissazione generica non provano il tipo di udienza.
    when = event.data_ora_dt
    raw = str(getattr(event, "note", "") or "")
    # Agenda mostra le righe di arrivo come un'unica frase. Leggere i campi
    # originali senza troncarli e rifiutare descrizioni o decorrenze discordanti.
    labels = set()
    dates = set()
    for line in raw.splitlines():
        key, sep, value = line.strip().partition(":")
        if not sep:
            continue
        field = norm(key)
        if field in {"evento", "descrizione evento"}:
            labels.add(norm(value))
        elif field == "decorrenza letta":
            dates.add(value.strip().rstrip("."))
        elif field == "termine proposto":
            return ""
    if labels or dates:
        if len(labels) != 1 or len(dates) != 1:
            return ""
        if re.search(r"\b(?:revocat\w*|annullat\w*|respint\w*|rettific\w*|istanza|richiest\w*)\b", norm(raw)):
            return ""
        stamp = dates.pop()
        if not re.fullmatch(r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d(?::\d\d(?:\.\d+)?)?(?:Z|[+-]\d\d:\d\d)?", stamp):
            return ""
        if db.instant(stamp) != when:
            return ""
        label = labels.pop()
        return {"rinvio d ufficio": "rinvio d’ufficio", "rinvio": "rinvio",
                "prima fissazione": "prima fissazione"}.get(label, "")
    note = norm(raw)
    match = re.fullmatch(
        r"(rinvio(?: d ufficio)?|prima fissazione)"
        r"(?: (?:decorrenza|data) (\d{1,2}) (\d{1,2}) (\d{4}) ore (\d{1,2}) (\d{2}))?", note)
    if not match or (match[2] and tuple(map(int, match.groups()[1:])) != (
            when.day, when.month, when.year, when.hour, when.minute)):
        return ""
    return match[1].replace("d ufficio", "d’ufficio")


def hearing_detail(state, *, source=False):
    if not db.allowed("agenda.leggi"):
        raise PermissionError
    case = db.case_by_id(state["case"]) if state.get("case") else None
    if state.get("case") and not case:
        raise PermissionError
    key = state.get("hearing_key")
    if not key:
        raise Clarify("Di quale udienza parliamo? Mi indichi il fascicolo e la data.")
    day = date.fromisoformat(key[0])
    rows = [e for e in db.appointments(day, day, True) if _hearing_key(e) == key and not written_hearing(e)]
    if case:
        ref = reference(case)
        rows = [e for e in rows if e.id_fascicolo == case.id and
                (not ref or not rg(e.procedimento) or rg(e.procedimento) == ref)]
    if len(rows) != 1:
        return "Non ritrovo la stessa voce. Devo ricontrollare la prossima udienza.", "Agenda", {}
    event = rows[0]
    kind = _hearing_kind(event)
    when = event.data_ora_dt
    date_time = f"{when:%d/%m/%Y} alle {when:%H:%M}"
    past = " La data è già trascorsa." if when < datetime.now(db.ROME).replace(tzinfo=None) else ""
    # Una domanda sulla fonte può interrompere due richieste di conferma.
    # Contare gli intenti separatamente, senza conservare risposte o annotazioni.
    counter = "hearing_sources" if source else "hearing_checks"
    count = state.get(counter, 0)
    after = dict(state)
    after[counter] = (count + 1) % 3
    if count == 2:
        detail = f" indica «{kind}»" if kind else " riporta solo la data e l’ora"
        text = f"Per il {date_time} l’agenda{detail}.{past} "
        if not case:
            return text + "Per verificare l’atto, mi indica il fascicolo?", "Agenda", after
        text += "Per verificare il provvedimento, vuole che le elenchi i documenti del fascicolo?"
        return text, "Agenda", dict(after, hearing_documents=True)
    if source and count == 1:
        detail = f" La dicitura è «{kind}»." if kind else ""
        text = (f"La fonte è l’agenda dello studio, alla voce del {date_time}.{detail} "
                "Non ho ancora un riscontro sul provvedimento.")
    elif source:
        text = f"Ho letto la voce del {date_time} in agenda."
        if kind:
            text += f" La nota riporta «{kind}»."
        text += " Per verificare la decisione del giudice occorre il provvedimento."
    elif not kind and not count:
        text = (f"Per il {date_time} l’agenda non distingue tra rinvio e prima fissazione. "
                "Per chiarirlo serve il provvedimento.")
    elif not kind:
        text = "Dall’agenda ricavo solo la data e l’ora. Mi indica quale documento leggere?"
    elif count:
        text = f"La nota in agenda riporta «{kind}» per il {date_time}. Per confermarlo serve l’atto."
    else:
        text = f"In agenda l’udienza del {date_time} risulta come {kind}. Resta da verificare il provvedimento."
    return text + past, "Agenda", after


def hearing_slot(slots, offset, prefix, state, question, case=None, client=None):
    """Mantiene insieme le udienze simultanee quando si chiede la prossima."""
    if offset >= len(slots):
        return "Non risultano altre udienze nel periodo richiesto.", "Agenda", state
    when = slots[offset][0]
    end = offset + 1
    while end < len(slots) and slots[end][0] == when:
        end += 1
    count = end - offset
    page = [(dt, con_cliente(detail, event, case, client), ref, event)
            for dt, detail, ref, event in slots[offset:min(end, offset + 3)]]
    date_time = f"il {when:%d/%m/%Y} alle {when:%H:%M}"
    if count == 1:
        if not state.get("client"):
            state["hearing_key"] = _hearing_key(page[0][3])
        if state.get("case") and norm(question) == "quando e la prossima udienza di questa pratica":
            text = (f"In agenda risulta {date_time}. {page[0][1]}. "
                    "Per confermare la presenza in aula serve il provvedimento.")
        else:
            text = f"La prossima udienza in agenda, escluse le trattazioni scritte, è {date_time}{', ' if page[0][1][:1].islower() else '. '}{page[0][1]}."
    else:
        text = f"Ci sono {count} udienze in contemporanea {date_time}. "
        text += " ".join(f"{i}. {item[1]}." for i, item in enumerate(page, 1))
    state["hearing_refs"] = [item[2] for item in page]
    following = offset + len(page)
    if following < len(slots):
        state.update(more=question, offset=following)
        text += " Dica “continua” per le altre udienze."
    return prefix + text, "Agenda", state
