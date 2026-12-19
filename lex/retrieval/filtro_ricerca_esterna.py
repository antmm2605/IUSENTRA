"""Filtro unico di ciò che esce verso i motori di ricerca esterni.

Decisione dell'avvocato del 06/12/2026: «togli i dati del cliente ma lasciamo la ricerca». Ogni domanda che Lex
manda a un motore esterno (DuckDuckGo, Yahoo, Google, SearXNG di Local Deep Research) passa da qui e ne esce solo
ciò che è in un elenco di cose ammesse; tutto il resto resta sul PC.

Escono soltanto:

- estremi normativi: articolo e comma, legge, d.lgs., d.l., d.P.R., d.m., regio decreto, regolamenti e direttive UE,
  CELEX, codici redazionali della Gazzetta Ufficiale, sigle dei codici (c.p.c., c.c., TFUE, TUIR...);
- estremi di sentenze: organo, sezione, numero, anno, ECLI, numero di causa della Corte di giustizia;
- parole del lessico giuridico di Lex: lessico forense (``legal_ocr/lessico/forense.py``), nomi degli istituti
  (``lex/ricerca_unica/istituti.py``), nomi dei codici e dei testi unici (``lex/ricerca_unica/nomi_atti.py``),
  parole chiave delle materie (``lex/research/privacy_safe_query_rewriter.py``);
- parole tecniche dei siti ufficiali (testo vigente, circolare, interpello, risoluzione...);
- l'anno, solo subito dopo una parola che lo richiede («legge di bilancio 2026», «interpello 2025»).

Non escono mai: nomi di persone e società (anche scritti in minuscolo), codice fiscale, partita IVA, e-mail,
telefoni, IBAN, indirizzi, targhe, numeri di ruolo generale o di procedimento, importi, date, numeri sciolti, nomi
dell'anagrafica dello studio. Una parola giuridica che fa parte di un nome dell'anagrafica («Mario Giudice») non
esce: i nomi si leggono solo in locale, dal database dello studio della richiesta in corso.

Se dopo il filtro non resta niente di giuridico, la ricerca esterna non parte: Lex usa solo gli archivi locali.
Il tracciamento registra il fatto e i conteggi, mai la domanda originale.
"""
from __future__ import annotations

import logging
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from functools import lru_cache

from lex.ricerca_unica.nomi_atti import ATTI_NOTI, normalizza

_LOG = logging.getLogger(__name__)

_MESI = r"(?:gennaio|febbraio|marzo|aprile|maggio|giugno|luglio|agosto|settembre|ottobre|novembre|dicembre)"
_SUFFISSI_ARTICOLO = r"(?:bis|ter|quater|quinquies|sexies|septies|octies|novies|decies|undecies|duodecies|terdecies)"
_NUMERO = r"(?:n\.|nr\.|n°|num\.|numero)"

# ---------------------------------------------------------------------------
# 1. Dati che si tolgono per primi, prima di cercare gli estremi giuridici
#    (così un numero di ruolo non diventa mai «un numero di sentenza»).
# ---------------------------------------------------------------------------
_DATI_PERSONALI: tuple[re.Pattern[str], ...] = (
    re.compile(r"https?://\S+", re.I),
    re.compile(r"\b[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,253}\.[A-Za-z]{2,24}\b"),
    re.compile(r"\b[A-Z]{6}\s?\d{2}\s?[A-Z]\s?\d{2}\s?[A-Z]\s?\d{3}\s?[A-Z]\b", re.I),  # codice fiscale
    re.compile(r"\b[A-Z]{2}\d{2}\s?[A-Z]\s?(?:\d\s?){10}(?:[A-Z0-9]\s?){12}\b", re.I),  # IBAN
    re.compile(r"\b(?:p\.?\s*iva|partita\s+iva|c\.?\s*f\.?|codice\s+fiscale)\s*[:n.°]*\s*[A-Z0-9]{11,16}\b", re.I),
    re.compile(r"\b\d{11}\b"),  # partita IVA scritta da sola
    re.compile(r"(?:\+|00)\d{2}[\s.-]?\d{2,4}[\s.-]?\d{3,4}[\s.-]?\d{2,4}"),  # telefono internazionale
    re.compile(r"\b(?:3\d{2}|0\d{1,3})[\s.-]?\d{3,4}[\s.-]?\d{3,4}\b"),  # telefono italiano
    # Numeri di ruolo generale e di procedimento, in tutte le forme d'uso.
    re.compile(
        r"(?:\br\.?\s*g\.?\s*(?:n\.?\s*r\.?|e\.?|l\.?|a\.?|v\.?|gip\.?|dib\.?|trib\.?)?(?![a-z])|\bruolo\s+generale|"
        r"\bn\.?\s*r\.?\s*g\.?(?![a-z])|\bproc(?:edimento|\.)?\s*(?:pen(?:ale|\.)?)?\s*(?=n)|\brgnr\b|\brg\b)"
        r"\s*(?:" + _NUMERO + r"|n)?\s*\d{1,8}\s*/\s*\d{2,4}",
        re.I,
    ),
    re.compile(r"\b\d{1,8}\s*/\s*\d{2,4}\s*(?:r\.?\s*g\.?|n\.?\s*r\.?|rgnr|rg)(?![a-z])", re.I),
    re.compile(r"\b[A-Z]{2}\s?\d{3}\s?[A-Z]{2}\b"),  # targa
    re.compile(r"(?:€|eur\b|euro\b)\s*\d[\d.,]*|\d[\d.,]*\s*(?:€|eur\b|euro\b)", re.I),  # importi
    re.compile(r"\b\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}\b"),  # date scritte con le cifre
)

# ---------------------------------------------------------------------------
# 2. Estremi giuridici: escono così come sono scritti.
# ---------------------------------------------------------------------------
_TIPO_ATTO = (
    r"(?<![\w.])(?:legge|l\.|d\.\s*lgs\.?|dlgs\.?|decreto\s+legislativo|d\.\s*l\.|decreto[- ]legge|d\.\s*p\.\s*r\.?|"
    r"dpr|decreto\s+del\s+presidente\s+della\s+repubblica|d\.\s*m\.|decreto\s+ministeriale|d\.\s*p\.\s*c\.\s*m\.?|"
    r"dpcm|r\.\s*d\.|regio\s+decreto|reg\.|regolamento|direttiva|dir\.|l\.\s*r\.|legge\s+regionale)"
)
# Enti che emanano prassi e ministeri: elenchi chiusi di nomi pubblici (mai un nome libero dopo «circolare» o «decreto»).
_ENTE_PRASSI = (
    r"(?:inps|inail|agenzia\s+(?:delle\s+)?entrate|garante(?:\s+(?:per\s+la\s+protezione\s+dei\s+dati\s+personali|"
    r"(?:della\s+)?privacy))?|anac|agcom|ispettorato\s+nazionale\s+del\s+lavoro)"
)
_PAROLA_MINISTERO = (
    r"(?:giustizia|economia|finanze|lavoro|politiche|sociali|interno|salute|imprese|made|in|italy|infrastrutture|"
    r"trasporti|ambiente|sicurezza|energetica|istruzione|merito|universita|università|ricerca|cultura|difesa|affari|"
    r"esteri|cooperazione|internazionale|agricoltura|sovranita|sovranità|alimentare|foreste|turismo|sviluppo|"
    r"economico|e|ed|del|dello|della|dell'|delle|dei|degli)"
)
_MINISTERO = r"(?:" + _PAROLA_MINISTERO + r"\s+){0,8}" + _PAROLA_MINISTERO
_ESTREMI: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bECLI:[A-Z]{2}:[A-Z0-9]{1,7}:\d{4}:[A-Z0-9.]{1,25}", re.I),
    re.compile(r"(?<![\w-])CELEX:?\s*[1-9CE]\d{4}[A-Z]{1,2}\d{4}(?:\(\d{2}\))?\b", re.I),
    re.compile(r"\b[1-9]\d{4}[A-Z]{1,2}\d{4}\b"),  # numero CELEX
    re.compile(r"\b\d{2}[A-Z]\d{5}\b"),  # codice redazionale della Gazzetta Ufficiale
    re.compile(r"(?<![\w-])(?:causa\s+)?[CT]-\d{1,4}/\d{2}(?:\s*P)?\b"),  # causa della Corte di giustizia
    # Articoli: «art. 641 c.p.c.», «artt. 1218 e 1223», «art. 2, comma 3-bis, lett. a)».
    re.compile(
        r"(?<![\w])(?:artt?\.?|articol[oi])\s*\d{1,4}(?:\s*-?\s*" + _SUFFISSI_ARTICOLO + r")?"
        r"(?:\s*(?:,|e|-)\s*\d{1,4}(?:\s*-?\s*" + _SUFFISSI_ARTICOLO + r")?(?![\d/]))*"
        r"(?:\s*,?\s*(?:comma|commi|co\.)\s*\d{1,3}(?:\s*-?\s*" + _SUFFISSI_ARTICOLO + r")?)?"
        r"(?:\s*,?\s*lett(?:era|\.)?\s*[a-z]{1,2}\)?(?![a-z]))?",
        re.I,
    ),
    re.compile(r"\b(?:comma|commi)\s+\d{1,3}(?:\s*-?\s*" + _SUFFISSI_ARTICOLO + r")?\b", re.I),
    # Atti normativi: «d.lgs. 13 marzo 2026, n. 39», «l. 241/1990», «regolamento (UE) 2016/679».
    re.compile(
        _TIPO_ATTO + r"\s*(?:\((?:ue|ce|cee|euratom)\)\s*)?(?:del\s+)?"
        r"(?:\d{1,2}\s+" + _MESI + r"\s+\d{4}\s*,?\s*)?(?:" + _NUMERO + r"\s*)?\d{1,5}"
        r"(?:\s*/\s*\d{2,4}(?:\s*/\s*(?:ue|ce|cee))?)?(?:\s*,?\s*del\s+\d{4})?(?![\d/])",
        re.I,
    ),
    # Sentenze con l'organo: «Cass. civ., sez. III, 12 marzo 2024, n. 1234», «Corte cost. n. 242/2019».
    re.compile(
        r"(?<![\w])(?:cass(?:azione)?\.?|corte\s+(?:di\s+)?cass(?:azione|\.)|corte\s+cost(?:ituzionale|\.)?|c\.\s*cost\.|"
        r"cons(?:iglio|\.)?\s*(?:di\s+)?st(?:ato|\.)|corte\s+(?:dei\s+)?conti|t\.?a\.?r\.?|cgue|c\.?g\.?u\.?e\.?|"
        r"corte\s+giust(?:izia|\.)?(?:\s+ue)?|cedu|corte\s+edu|s\.\s*u\.|sez(?:ioni|\.)?\s+un(?:ite|\.)?)"
        r"(?![a-zà-ÿ])(?:\s*,?\s*(?:civ\.?|pen\.?|lav\.?|trib\.?|sez(?:ione|\.)?\s*(?:un(?:ite|\.)?|[ivx]{1,4}|lav\.?|trib\.?|\d{1,2})"
        r"(?![a-z])|s\.\s*u\.|ord(?:inanza|\.)?|sent(?:enza|\.)?|decr(?:eto|\.)?|" + _NUMERO + r"|del|"
        r"\d{1,2}\s+" + _MESI + r"\s+\d{4}|\d{1,2}[./]\d{1,2}[./]\d{4}|\d{1,6}\s*/\s*\d{2,4}|\d{1,6}(?![\d/])))*",
        re.I,
    ),
    # Sentenze e ordinanze con il numero: «sentenza n. 1234/2024», «ord. n. 5 del 2023».
    re.compile(
        r"(?<![\w])(?:sentenza|sent\.|ordinanza|ord\.)\s*(?:" + _NUMERO + r")?\s*\d{1,6}"
        r"(?:\s*/\s*\d{2,4}|\s+del\s+(?:\d{1,2}\s+" + _MESI + r"\s+)?\d{4})(?![\d/])",
        re.I,
    ),
    # Documenti di prassi: «interpello 123/2025», «risoluzione n. 12/E», «circolare n. 5/E del 2024».
    re.compile(
        r"(?<![\w])(?:interpello|risposta(?:\s+a\s+interpello)?|risoluzione|ris\.|circolare|circ\.|messaggio|"
        r"principio\s+di\s+diritto)\s*(?:" + _NUMERO + r")?\s*\d{1,5}(?:\s*/\s*[A-Z]{1,2}\b)?"
        r"(?:\s*/\s*\d{4}|\s+del\s+(?:\d{1,2}\s+" + _MESI + r"\s+)?\d{4})?(?![\d/])",
        re.I,
    ),
    # Prassi con l'ente fra il tipo e il numero (19/12/2026): «circolare INPS n. 12 del 2026», «messaggio INPS
    # n. 4258 del 18 dicembre 2026», «circolare dell'Agenzia delle Entrate n. 15/E del 2026», «circolare INAIL n. 20
    # del 2026», «provvedimento del Garante n. 243 del 2024». L'ente è un nome pubblico scelto da un elenco chiuso.
    re.compile(
        r"(?<![\w])(?:interpello|risposta(?:\s+a\s+interpello)?|risoluzione|circolare|messaggio|provvedimento|"
        r"principio\s+di\s+diritto)\s+(?:dell[a']\s*|del\s+)?" + _ENTE_PRASSI + r"\s*,?\s*" + _NUMERO + r"\s*\d{1,5}"
        r"(?:\s*/\s*[A-Z]{1,2}\b)?(?:\s*/\s*\d{4}|\s+del\s+(?:\d{1,2}\s+" + _MESI + r"\s+)?\d{4})?(?![\d/])",
        re.I,
    ),
    # Decreto di un ministero con data e numero: «decreto del Ministero della giustizia 7 agosto 2023, n. 110».
    re.compile(
        r"(?<![\w])decreto\s+(?:del\s+)?minist(?:ero|ro)\s+" + _MINISTERO + r"\s*,?\s*(?:del\s+)?"
        r"(?:\d{1,2}\s+" + _MESI + r"\s+\d{4}\s*,?\s*)?" + _NUMERO + r"\s*\d{1,5}(?:\s*/\s*\d{4}|\s+del\s+\d{4})?(?![\d/])",
        re.I,
    ),
    # Documento del Garante per la protezione dei dati personali: «doc. web n. 9870832».
    re.compile(r"(?<![\w])doc(?:umento|\.)?\s*web\s*(?:" + _NUMERO + r")?\s*\d{5,9}(?!\d)", re.I),
)

# ---------------------------------------------------------------------------
# 3. Parole ammesse.
# ---------------------------------------------------------------------------
_VUOTE = frozenset(
    "il lo la i gli le l un una uno un' di del dello della dei degli delle d a al allo alla ai agli alle all da dal "
    "dallo dalla dai dagli dalle dall in nel nello nella nei negli nelle nell con col coi su sul sullo sulla sui "
    "sugli sulle sull per tra fra e ed o od ma se che chi cui non come dove quando quanto quale quali cosa ne ci "
    "si mi ti vi lui lei loro mio mia suo sua nostro nostra è e' ha hanno ho abbiamo sono era erano essere avere "
    "stato stata questo questa questi queste quello quella quelli quelle anche ancora gia già più piu molto poi "
    "ex ad".split()
)
_TECNICHE = frozenset(
    "testo vigente vigenti coordinato aggiornato aggiornata aggiornamento aggiornamenti versione originale "
    "multivigente storico consolidato consolidata gazzetta ufficiale normattiva eur lex curia gu suppl ordinario "
    "circolare circolari interpello interpelli risoluzione risoluzioni risposta risposte messaggio messaggi "
    "prassi principio principi faq guida guide istruzioni modello modelli modulo moduli specifiche tecniche "
    "regole provvedimento provvedimenti parere pareri delibera delibere comunicato comunicati nota note "
    "massima massime massimario giurisprudenza orientamento orientamenti pronuncia pronunce sentenza sentenze "
    "ordinanza ordinanze decisione decisioni bilancio finanziaria stabilita delegazione europea milleproroghe "
    "attuazione attuativo attuativi recepimento abrogazione abrogato abrogata modifiche modifica novita "
    "entrata vigore proroga scadenza scadenze adempimento adempimenti dichiarazione redditi irpef ires irap imu "
    "tari iva 730 cassazione cass corte costituzionale cost consiglio stato tar conti cgue cedu edu giustizia "
    "tribunale appello sezione sezioni sez unite civ pen lav trib inps inail anac agcom agenzia entrate garante "
    "ministero cnf ordine avvocati studio legale prassi operativa commento professionale pratica ecli celex "
    "art artt articolo articoli comma commi lettera lett disp att trans prel cod ss segg tfue tue cdfue ue ce cee "
    "c.c. c.p. c.p.c. c.p.p. pct pst telematico telematica deposito notifica pec pregiudiziale pregiudiziali "
    "rimessione legittimita costituzionalita incostituzionalita illegittimita cassa integrazione guadagni "
    "ammortizzatori".split()
)
# Parole che possono precedere un anno («legge di bilancio 2026», «interpello 2025»).
_PRIMA_DELL_ANNO = frozenset(
    "bilancio finanziaria stabilita milleproroghe delegazione europea legge leggi decreto riforma circolare "
    "circolari interpello interpelli risoluzione risoluzioni messaggio sentenza sentenze ordinanza ordinanze "
    "giurisprudenza novita redditi dichiarazione modello 730 irpef imu tari iva relazione massimario rapporto".split()
)
# Parole che reggono un nome di persona o di luogo: si tolgono con il nome che segue.
_TITOLI = frozenset("sig sigra sig.ra signor signora signore sigg dott dottssa dott.ssa dr avv ing geom prof profssa "
                    "prof.ssa rag arch notaio".split())
_INDIRIZZI = frozenset("via viale piazza piazzale corso largo vicolo contrada localita loc frazione fraz pzza "
                       "p.zza borgo lungomare".split())
_FORME_SOCIETARIE = frozenset("srl srls spa snc sas sapa scarl scrl coop onlus ets odv aps sca".split())
_NON_AMMESSE = frozenset("banca ditta".split())  # da sole non dicono niente: davanti a un nome lo rivelano


@lru_cache(maxsize=1)
def _vocabolario_giuridico() -> frozenset[str]:
    parole: set[str] = set()
    try:
        from legal_ocr.lessico.forense import LESSICO

        parole.update(LESSICO)
    except Exception:  # pragma: no cover - il lessico è nel repository
        _LOG.warning("Lessico forense non disponibile per il filtro della ricerca esterna.")
    try:
        from lex.research.privacy_safe_query_rewriter import _LEGAL_KEYWORDS

        for voce in _LEGAL_KEYWORDS:
            parole.update(normalizza(voce).split())
    except Exception:  # pragma: no cover
        _LOG.warning("Parole chiave delle materie non disponibili per il filtro della ricerca esterna.")
    try:
        from lex.ricerca_unica.istituti import ISTITUTI

        for istituto in ISTITUTI:
            for nome in istituto.nomi:
                parole.update(p for p in normalizza(nome).split() if len(p) >= 4)
    except Exception:  # pragma: no cover
        _LOG.warning("Istituti non disponibili per il filtro della ricerca esterna.")
    for atto in ATTI_NOTI:
        for nome in atto.nomi:
            pezzi = normalizza(nome).split()
            if len(pezzi) == 1 and not pezzi[0][:1].isdigit():
                parole.add(pezzi[0])
    normalizzate = {normalizza(p).replace(" ", "") for p in parole}
    return frozenset(p for p in normalizzate if p and p not in _VUOTE and p not in _NON_AMMESSE)


@lru_cache(maxsize=1)
def _vocabolario_tecnico() -> frozenset[str]:
    return frozenset(c for c in (normalizza(p).replace(" ", "") for p in _TECNICHE) if c not in _VUOTE)


@lru_cache(maxsize=1)
def _nomi_di_atti() -> tuple[tuple[str, ...], ...]:
    """Nomi di più parole dei codici e delle leggi («legge Gelli Bianco», «regolamento Roma I»): escono interi."""
    nomi = {tuple(p for p in normalizza(nome).split() if p not in _VUOTE) for atto in ATTI_NOTI for nome in atto.nomi}
    return tuple(sorted((n for n in nomi if len(n) >= 2), key=len, reverse=True))


# ---------------------------------------------------------------------------
# 4. Anagrafica dello studio: letta solo in locale.
# ---------------------------------------------------------------------------
FornitoreAnagrafica = Callable[[frozenset[str]], Iterable[str]]
_fornitore_anagrafica: FornitoreAnagrafica | None = None


def imposta_fornitore_anagrafica(fornitore: FornitoreAnagrafica | None) -> None:
    """Sostituisce la lettura dell'anagrafica (per i test o per un processo senza Flask)."""
    global _fornitore_anagrafica
    _fornitore_anagrafica = fornitore


def _anagrafica_dello_studio(parole: frozenset[str]) -> list[str]:
    """Nomi di clienti, soggetti, controparti e giudici dello studio che contengono una delle parole rimaste.

    Si interroga il database dello studio della richiesta in corso, in sola lettura e solo per le poche parole
    giuridiche rimaste dopo il filtro: un nome che non contiene parole giuridiche è già escluso.
    """
    if _fornitore_anagrafica is not None:
        return [str(n) for n in _fornitore_anagrafica(parole) if n]
    if not parole:
        return []
    try:
        from flask import has_request_context

        if not has_request_context():
            return []
        from web.helpers import _studio_db

        studio_db = _studio_db()
    except Exception:
        return []
    if studio_db is None or not hasattr(studio_db, "fetchall_readonly"):
        return []
    nomi: list[str] = []
    interrogazioni = (
        "SELECT nome, cognome, ragione_sociale FROM clienti WHERE LOWER(COALESCE(cognome,''))=? "
        "OR LOWER(COALESCE(nome,''))=? OR LOWER(COALESCE(ragione_sociale,'')) LIKE ? LIMIT 50",
        "SELECT nome, cognome, ragione_sociale FROM soggetti WHERE LOWER(COALESCE(cognome,''))=? "
        "OR LOWER(COALESCE(nome,''))=? OR LOWER(COALESCE(ragione_sociale,'')) LIKE ? LIMIT 50",
        "SELECT controparte, nome_cliente, giudice FROM fascicoli WHERE LOWER(COALESCE(controparte,'')) LIKE ? "
        "OR LOWER(COALESCE(nome_cliente,'')) LIKE ? OR LOWER(COALESCE(giudice,'')) LIKE ? LIMIT 50",
    )
    for parola in sorted(parole)[:12]:
        simile = f"%{parola}%"
        for numero, sql in enumerate(interrogazioni):
            parametri = (simile, simile, simile) if numero == 2 else (parola, parola, simile)
            try:
                righe = studio_db.fetchall_readonly(sql, parametri)
            except Exception:
                continue
            for riga in righe or []:
                valori = [str(riga[i] or "").strip() for i in range(3)]
                if numero < 2:
                    nome, cognome, ragione = valori
                    if nome and cognome:
                        nomi.extend((f"{nome} {cognome}", f"{cognome} {nome}"))
                    elif cognome:
                        nomi.append(cognome)
                    if ragione:
                        nomi.append(ragione)
                else:
                    nomi.extend(v for v in valori if v)
    return nomi


# ---------------------------------------------------------------------------
# 5. Il filtro.
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class TestoFiltrato:
    """Il solo testo che può uscire verso un motore esterno. Si costruisce soltanto con ``filtra_per_ricerca_esterna``."""

    testo: str
    giuridico: bool
    parole_tolte: int
    estremi: int

    @property
    def cercabile(self) -> bool:
        return bool(self.testo) and self.giuridico

    def __str__(self) -> str:  # pragma: no cover - comodità di lettura
        return self.testo


_SEGNAPOSTO = "\u0000{}\u0000"
_TOKEN_RE = re.compile(
    r"\u0000\d+\u0000"
    r"|[A-Za-zÀ-ÖØ-öø-ÿ](?:[A-Za-zÀ-ÖØ-öø-ÿ0-9]|\.(?=[A-Za-zÀ-ÖØ-öø-ÿ]))*\.?"
    r"|\d+(?:[.,/]\d+)*"
    r"|[,;:()\[\]\"«»!?]"
)


def _chiave(token: str) -> str:
    return normalizza(token).replace(" ", "")


def _maiuscola(token: str) -> bool:
    return token[:1].isupper()


def _parola(token: str) -> bool:
    return bool(token) and token[0] != "\u0000" and token[0].isalpha()


def _sequenze(chiavi: list[str], sequenza: tuple[str, ...]) -> Iterable[range]:
    """Posizioni in cui ``sequenza`` compare tra le chiavi delle parole (saltando le parole vuote)."""
    piene = [i for i, c in enumerate(chiavi) if c and c not in _VUOTE]
    valori = [chiavi[i] for i in piene]
    n = len(sequenza)
    for inizio in range(len(valori) - n + 1):
        if tuple(valori[inizio:inizio + n]) == sequenza:
            yield range(piene[inizio], piene[inizio + n - 1] + 1)


def filtra_per_ricerca_esterna(domanda: str, *, nomi_esclusi: Iterable[str] = ()) -> TestoFiltrato:
    """Riduce la domanda ai soli termini giuridici pubblici. Vedi la descrizione del modulo."""
    testo = " ".join(str(domanda or "").replace("’", "'").split())
    if not testo:
        return TestoFiltrato("", False, 0, 0)
    for modello in _DATI_PERSONALI:
        testo = modello.sub(" ", testo)

    estremi: list[str] = []

    def _proteggi(match: re.Match[str]) -> str:
        estremi.append(" ".join(match.group(0).split()).rstrip(" ,;"))
        return f" {_SEGNAPOSTO.format(len(estremi) - 1)} "

    for modello in _ESTREMI:
        testo = modello.sub(_proteggi, testo)
    # Gli apostrofi separano le parole: «dell'opposizione» → «dell» «opposizione».
    testo = testo.replace("'", " ")

    token = _TOKEN_RE.findall(testo)
    chiavi = [_chiave(t) if _parola(t) else "" for t in token]
    giuridiche = _vocabolario_giuridico()
    tecniche = _vocabolario_tecnico()
    tieni = [False] * len(token)
    togli = [False] * len(token)

    # Nomi composti di codici e leggi («legge Gelli Bianco»): escono interi.
    for nome in _nomi_di_atti():
        for posizioni in _sequenze(chiavi, nome):
            for i in posizioni:
                if chiavi[i] and chiavi[i] not in _VUOTE:
                    tieni[i] = True

    for i, t in enumerate(token):
        if not _parola(t):
            continue
        chiave = chiavi[i]
        # Titoli («avv. Rossi», «sig.ra Bianchi»): via il titolo e il nome che segue.
        if chiave in _TITOLI:
            togli[i] = True
            j = i + 1
            while j < len(token) and j <= i + 3 and _parola(token[j]) and chiavi[j] not in _VUOTE:
                togli[j] = True
                j += 1
        # Indirizzi («Via Giudice 3»): via la via e il nome che segue, non «in via preliminare».
        elif chiave in _INDIRIZZI and not (i and chiavi[i - 1] in {"in", "per"}):
            j = i + 1
            while j < len(token) and chiavi[j] in _VUOTE and chiavi[j]:
                j += 1
            if j < len(token) and _parola(token[j]) and _maiuscola(token[j]):
                for k in range(i, min(len(token), j + 4)):
                    if not _parola(token[k]) or token[k][0] == "\u0000":
                        break
                    togli[k] = True
        # Forme societarie («Edil Appalti srl»): via la forma e le parole del nome che la precedono.
        elif chiave in _FORME_SOCIETARIE:
            togli[i] = True
            j = i - 1
            while j >= 0 and i - j <= 4 and _parola(token[j]) and chiavi[j] not in _VUOTE:
                togli[j] = True
                j -= 1

    # Sequenze di parole con l'iniziale maiuscola che contengono una parola non giuridica: sono nomi propri
    # («Mario Giudice», «Banca X»), escono per intero o per niente.
    i = 0
    while i < len(token):
        if _parola(token[i]) and _maiuscola(token[i]) and chiavi[i] not in _VUOTE:
            j = i
            while j < len(token) and _parola(token[j]) and _maiuscola(token[j]) and chiavi[j] not in _VUOTE:
                j += 1
            if j - i >= 2 and any(
                not tieni[k] and chiavi[k] not in giuridiche and chiavi[k] not in tecniche for k in range(i, j)
            ):
                for k in range(i, j):
                    togli[k] = True
            i = j
        else:
            i += 1

    # Le parole ammesse.
    for i, t in enumerate(token):
        if togli[i] or not _parola(t):
            continue
        if chiavi[i] in giuridiche or chiavi[i] in tecniche:
            tieni[i] = True

    # Anagrafica dello studio: un nome che contiene parole rimaste non esce.
    candidate = frozenset(chiavi[i] for i in range(len(token)) if tieni[i] and not togli[i] and len(chiavi[i]) >= 3)
    nomi = [*(str(n) for n in nomi_esclusi if n), *_anagrafica_dello_studio(candidate)]
    for nome in nomi:
        sequenza = tuple(p for p in normalizza(nome).split() if p not in _VUOTE and p not in _FORME_SOCIETARIE)
        if not sequenza:
            continue
        for posizioni in _sequenze(chiavi, sequenza):
            if len(sequenza) == 1:
                # Un cognome che è anche una parola giuridica («Giudice») si toglie solo scritto come nome.
                i = posizioni[0]
                if not (_maiuscola(token[i]) and i > 0 and not token[i - 1].endswith((".", "!", "?", ":"))):
                    continue
            for i in posizioni:
                togli[i] = True
                tieni[i] = False

    uscita: list[str] = []
    giuridico = False
    parole_tolte = 0
    usati = 0
    for i, t in enumerate(token):
        if t.startswith("\u0000"):
            uscita.append(estremi[int(t.strip("\u0000"))])
            giuridico = True
            usati += 1
            continue
        if re.fullmatch(r"(?:19|20)\d{2}", t):
            precedenti = [chiavi[k] for k in range(max(0, i - 3), i) if tieni[k] and not togli[k]]
            if precedenti and precedenti[-1] in _PRIMA_DELL_ANNO:
                uscita.append(t)
                continue
        if not _parola(t):
            if t[:1].isdigit():
                parole_tolte += 1
            continue
        if tieni[i] and not togli[i]:
            forma = t if ("." in t[:-1] or chiavi[i] in {"art", "artt", "cass", "sez", "lett", "civ", "pen", "lav"}) \
                else t.rstrip(".")
            uscita.append(forma)
            giuridico = giuridico or chiavi[i] in giuridiche or chiavi[i] in _PRIMA_DELL_ANNO
        elif chiavi[i] not in _VUOTE:
            parole_tolte += 1
    return TestoFiltrato(" ".join(uscita).strip(), giuridico, parole_tolte, usati)


def traccia_ricerca_esterna_saltata(canale: str, filtrato: TestoFiltrato,
                                    diagnostics: list[dict] | None = None) -> None:
    """Annota che la ricerca esterna non è partita. Mai la domanda: solo canale e conteggi."""
    voce = {
        "engine": canale,
        "status": "skipped_privacy_filter",
        "reason": "nessun termine giuridico pubblico dopo il filtro: usati solo gli archivi locali",
        "removed_terms": filtrato.parole_tolte,
    }
    if diagnostics is not None:
        diagnostics.append(voce)
    _LOG.info("Ricerca esterna %s non avviata: nessun termine giuridico dopo il filtro (%d parole tolte).",
              canale, filtrato.parole_tolte)


__all__ = [
    "TestoFiltrato",
    "filtra_per_ricerca_esterna",
    "imposta_fornitore_anagrafica",
    "traccia_ricerca_esterna_saltata",
]
