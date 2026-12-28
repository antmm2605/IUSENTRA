"""Quali parole con la maiuscola, dette al telefono, sono il nome di una persona e quali no.

Se una frase nomina un cliente, Lex cerca fra i dati dello studio; se nomina solo un luogo, un ufficio o una sigla può essere
una domanda di legge («mi è scaduto il permesso di soggiorno mentre ero al mio Paese», banco del 28/12/2026).

Un luogo è riconosciuto dal modo in cui è detto («a Milano», «dal Marocco»), perché Messina, Genova o Ferrara sono anche
cognomi: «il telefono di Messina» resta la ricerca di un cliente. Comuni e Stati vengono dall'elenco dei codici catastali
dell'Agenzia delle Entrate già usato per il codice fiscale (``pct/data/belfiore.json``).
"""
from __future__ import annotations

import re
from functools import lru_cache

# Uffici, istituzioni, sigle, marchi e feste: mai il nome di un cliente («l'ordinanza del Garante», prova del 26/12/2026).
_NON_PERSONE = re.compile(
    r"(?:Garante|Ministero|Ministro|Comun[ei]|Provincia|Regione|Stato|Prefetto|Prefettura|Questura|Questore|"
    r"Tribunale|Corte|Suprema|Cassazione|Sezioni|Unite|Consiglio|Consulta|Procura|Avvocatura|Ragioneria|Capitaneria|Agenzia|Entrate|"
    r"Riscossione|Erario|Giudice|Pace|Giustizia|Codice|Commissione|Autorità|Antitrust|Consob|Ispettorato|Soprintendenza|Guardia|"
    r"Motorizzazione|Registro|Cassa|Fondo|Centrale|Beni|Lotto|Pro|Libor|SPRESAL|Albo|Ordine|Organismo|Ufficio|Servizio|Sistema|Interscambio|Gazzetta|Farnesina|Quirinale|"
    r"Costituzione|Europa|Unione|Italia|Paes[ei]|Internet|Facebook|Instagram|Whatsapp|WhatsApp|Google|Amazon|"
    r"TikTok|YouTube|Youtube|Telegram|Linkedin|LinkedIn|Airbnb|Booking|Vinted|Ebay|EBay|Paypal|PayPal|BlaBlaCar|Telepass|Zoom|Teams|"
    r"Enel|Poste|Unicredit|Intesa|Vodafone|Fastweb|Sky|Tim|Wind|Trenitalia|Italo|Frecciarossa|Ryanair|Alitalia|Ikea|Subito|Netflix|"
    r"Capo|Presidente|Repubblica|Governo|Alzheimer|Parkinson|Covid|Down|Equitalia|Corecom|Parlamento|Camera|Senato|Commercio|"
    r"Fisco|Dogana|Finanza|Carabinieri|Polizia|Esercito|Aeronautica|Forze|Natale|Pasqua|Pasquetta|Ferragosto|Capodanno|Ramadan|"
    r"Halloween|Black|Friday|Erasmus|Brexit|Euribor|Onlus|Terzo|Croce|Rossa|Sacra|Rota|Curia|Geova|Dio|"
    r"Settecento|Ottocento|Novecento|Cartabia|Pinto|Fornero|Jobs|Act|Lexitor|"
    r"Naspi|Inps|Inail|Isee|Imu|Tari|Iva|Irpef|Tfr|Caf|Durc|Srl|Spa|SpA|Tar|SerD|PiMUS|"
    r"[A-Z]\d*|[A-Z]{2,6}|[A-Z]{2,}[a-z]+[A-Z]*)")
# Luoghi che l'elenco dei comuni e degli Stati non ha: regioni, continenti, città e isole straniere.
_ALTRI_LUOGHI = (
    "Abruzzo|Basilicata|Calabria|Campania|Emilia|Romagna|Friuli|Lazio|Liguria|Lombardia|Marche|Molise|Piemonte|Puglia|Sardegna|"
    "Sicilia|Toscana|Trentino|Alto Adige|Umbria|Veneto|Val d'Aosta|Valle d'Aosta|Reggio Calabria|Reggio Emilia|Africa|America|"
    "Asia|Oceania|Caraibi|Canarie|Baleari|Balcani|Inghilterra|Scozia|Galles|Gran Bretagna|Olanda|Stati Uniti|Emirati|Corea|"
    "Palestina|Taiwan|Hong Kong|Tibet|Londra|Parigi|Berlino|Francoforte|Amburgo|Madrid|Barcellona|Ibiza|Tenerife|Maiorca|"
    "Lisbona|Vienna|Zurigo|Ginevra|Lugano|Berna|Bruxelles|Strasburgo|Amsterdam|Dublino|Atene|Budapest|Praga|Varsavia|Bucarest|"
    "Sofia|Tirana|Belgrado|Zagabria|Lubiana|Mosca|Kiev|Istanbul|Ankara|Tunisi|Tripoli|Casablanca|Il Cairo|Cairo|Dubai|"
    "Gerusalemme|Tel Aviv|Pechino|Shanghai|Tokyo|New York|Miami|Los Angeles|Las Vegas|California|Florida|Montecarlo|Nizza|"
    "Marsiglia|Lione|Toronto|Sidney|Sydney|Buenos Aires|San Paolo|Rio de Janeiro|Maldive|Sharm")
_LUNGHEZZA = 4  # parole al massimo in un nome di luogo
_PRIMA = 80  # caratteri che bastano per capire che cosa precede un nome: un testo lunghissimo resta svelto
# Quello che viene prima di un luogo: «a Milano», «dal Marocco», «verso Bari», «il Comune di Lodi».
_PRIMA_DI_UN_LUOGO = re.compile(
    r"(?:\b(?:in|a|ad|al|allo|alla|alle|agli|ai|da|dal|dallo|dalla|dalle|dagli|dai|nel|nello|nella|nelle|negli|sul|sulla|verso|dopo|per|"
    r"tra|fra|le|gli|via|viale|piazza|corso|tar)|\ball['’]|\bdall['’]|\bnell['’]|\bl['’]|\bper (?:il|la|lo)|"
    r"\b(?:comune|comuni|città|provincia|regione|tribunale|corte|procura|questura|prefettura|ospedale|carcere|aeroporto|stazione|"
    r"porto|università|stadio|casinò|zona|sede|foro|tabelle) (?:di|del|della|dell['’]))\s{0,4}$", re.IGNORECASE)
_SOLO_DI_UNO_STATO = re.compile(r"(?:\b(?:di|del|della|degli|dei|la|il|lo)|\bdell['’])\s{0,4}$", re.IGNORECASE)
_CHIAMA_UNA_PERSONA = re.compile(
    r"\b(?:signor\w*|sig|client\w*|avvocat\w*|dottor\w*|pratic\w*|caus\w*|fascicol\w*|contro|parte) (?:di |del |della )?$", re.IGNORECASE)
# «Il Ministero della Salute», «sono in Marina»: la parola da sola può essere un nome, detta così no.
_DOPO_UN_MINISTERO = re.compile(r"\bminister\w{0,3} (?:del |della |dell['’]|delle |degli |dei )$", re.IGNORECASE)
_IN_MARINA = re.compile(r"\b(?:in|la|della|dalla|alla|nella) $", re.IGNORECASE)
_LEGA_DUE_LUOGHI = re.compile(r"\s{0,4}(?:(?:,|e|ed|o|oppure|/|-)\s{0,4})?")


@lru_cache(maxsize=1)
def _luoghi() -> tuple[frozenset[str], frozenset[str]]:
    """I nomi di tutti i luoghi e, a parte, quelli degli Stati e delle zone del mondo, che quasi mai sono cognomi."""
    from pct.codice_fiscale import _carica_belfiore

    righe = [(str(nome).lower(), sigla) for nome, sigla in _carica_belfiore().values()]
    grandi = {nome for nome, sigla in righe if sigla == "EE"} | {x.lower() for x in _ALTRI_LUOGHI.split("|")}
    return frozenset({nome for nome, _ in righe} | grandi), frozenset(grandi)


def _luogo_da(testo: str, inizio: int) -> tuple[int, bool]:
    """Dove finisce il nome di luogo che comincia qui («New York», «La Spezia») e se è uno Stato o una zona; 0 se non è un luogo."""
    tutti, grandi = _luoghi()
    parole = list(re.finditer(r"[\wÀ-ÿ]+(?:['’][\wÀ-ÿ]+)*", testo[inizio:inizio + 60]))[:_LUNGHEZZA]
    for quante in range(len(parole), 0, -1):
        fine = parole[quante - 1].end()
        nome = " ".join(testo[inizio:inizio + fine].replace("’", "'").lower().split())
        if nome in tutti:
            return inizio + fine, nome in grandi
    return 0, False


def nomi(testo: str) -> list[tuple[str, bool, int]]:
    """Parole con l'iniziale maiuscola, se aprono la frase (lì la maiuscola non dice che è un nome) e dove cominciano."""
    trovate = []
    for m in re.finditer(r"[A-ZÀ-Ý][\wÀ-ÿ'’]*", testo or ""):
        prima = testo[max(0, m.start() - _PRIMA):m.start()].rstrip()
        trovate.append((m.group(), not prima or prima[-1] in ".!?:;«\"(—-", m.start()))
    return trovate


def nome_detto(testo: str) -> bool:
    """Una parola con l'iniziale maiuscola dentro la frase («il telefono di Bianchi») che è il nome di una persona."""
    fine_luogo = -1
    for parola, apre, inizio in nomi(testo):
        if inizio < fine_luogo:
            continue
        fine, grande = _luogo_da(testo, inizio)
        prima = testo[max(0, inizio - _PRIMA):inizio]
        if fine and not _CHIAMA_UNA_PERSONA.search(prima) and (
                _PRIMA_DI_UN_LUOGO.search(prima) or grande and _SOLO_DI_UNO_STATO.search(prima)
                or fine_luogo >= 0 and _LEGA_DUE_LUOGHI.fullmatch(testo[fine_luogo:inizio])):
            fine_luogo = fine
            continue
        if apre or _NON_PERSONE.fullmatch(parola) or _DOPO_UN_MINISTERO.search(prima):
            continue
        if parola != "Marina" or not _IN_MARINA.search(prima):
            return True
    return False
