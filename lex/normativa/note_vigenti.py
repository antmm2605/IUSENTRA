"""Articoli stampati con le parole anteriori all'ultima modifica: consolidamento in lettura dalle note di Normattiva.

Normattiva a volte stampa un articolo con il testo anteriore a una modifica e riporta la modifica solo nella nota di
aggiornamento. Esempio verificato il 28/11/2026: art. 646 c.p. stampato con «reclusione fino a tre anni e con la multa
fino a lire diecimila», mentre la nota (294) riporta la l. 9 gennaio 2019, n. 3: «le parole: «con la reclusione fino a tre
anni e con la multa fino a euro 1.032» sono sostituite dalle seguenti: «con la reclusione da due a cinque anni e con la
multa da euro 1.000 a euro 3.000»». La nota (356) riporta poi Corte cost. n. 46/2024, che ha dichiarato illegittima la
pena «da due a cinque anni» anziché «fino a cinque anni».

Scelta: consolidamento in lettura, non dato derivato. Il testo archiviato resta quello della fonte (stessa impronta
SHA-256, nessuna scrittura nei database); questa funzione pura ricava dalla nota le parole vigenti ogni volta che
l'articolo si legge (pagina «Codici e leggi», Lex, lettura esatta della biblioteca). Così vale per tutti gli archivi
(consultazione, vigente, storico) senza copie da tenere allineate, e una nuova edizione importata si consolida da sola.

Si consolida soltanto quando il risultato è certo:
- la nota contiene un'istruzione testuale univoca fra virgolette: «le parole «A» sono sostituite dalle seguenti «B»»,
  «la parola «A» è soppressa», «dopo le parole «A» sono inserite le seguenti «B»»; oppure una sentenza sostitutiva
  della Corte costituzionale «nella parte in cui prevede «A» anziché «B»» sullo stesso articolo;
- l'istruzione riguarda questo articolo (se nomina un altro articolo, non si tocca nulla);
- le parole «A» compaiono una volta sola nel testo stampato (o la nota dice «ovunque ricorrono»);
  l'unica tolleranza è l'importo: Normattiva lascia le pene pecuniarie in lire («multa fino a lire diecimila») mentre
  la legge modificatrice cita l'importo convertito in euro per legge («multa fino a euro 1.032»), e l'importo viene
  comunque sostituito per intero dalle parole nuove;
- la nota non parla di decorrenza differita, proroga o efficacia temporanea della modifica.
In ogni altro caso in cui le parole che la nota dice introdotte mancano dal testo stampato, l'articolo riceve l'avviso
«Il testo stampato potrebbe non riportare l'ultima modifica: leggi la nota N».
"""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

_VERIFICATE = Path(__file__).with_name("dati") / "note_vigenti_verificate.json"

_SEPARATORE_NOTE = re.compile(r"\s*-{4,}\s*(?=AGGIORNAMENTO\b)")
_NOTA = re.compile(r"AGGIORNAMENTO\s*\((\d{1,4}[a-z]?)\)\s*(.*)", re.DOTALL)
_ART_INIZIO = re.compile(r"^\s*Art(?:icolo|\.)?\s*([0-9]+(?:[\s.-]*[a-z]+)?)", re.IGNORECASE)

_SOGGETTO = (r"(?:(?:la|una)\s+parola|le\s+parole|l['’]\s*espressione|la\s+locuzione|la\s+cifra|le\s+cifre|il\s+numero|"
             r"la\s+lettera|il\s+riferimento|la\s+frase|il\s+periodo)")
_DUE_PUNTI = r"\s*[:,]?\s*"
_OVUNQUE = r"(?:\s*,?\s*ovunque\s+ricorr\w+\s*,?)?"
# Parole citate fra «», "" o “”: Normattiva usa tutte e tre le forme.
_QUOTA = r"[«\"“]([^«»\"“”]{1,1200})[»\"”]"
_SOSTITUZIONE = re.compile(
    _SOGGETTO + _DUE_PUNTI + _QUOTA + r"(" + _OVUNQUE + r")\s*(?:sono|è|e')\s+sostitui\w+\s+(?:dall[ae]|dal|con\s+l[ae]|con\s+il)\s+"
    r"seguent[ei](?:\s+parol[ae])?" + _DUE_PUNTI + _QUOTA, re.IGNORECASE)
_SOPPRESSIONE = re.compile(
    _SOGGETTO + _DUE_PUNTI + _QUOTA + r"(" + _OVUNQUE + r")\s*(?:sono|è|e')\s+soppress[aeio]\b", re.IGNORECASE)
_INSERIMENTO = re.compile(
    r"\b(dopo|prima\s+del(?:le|la))\s+" + _SOGGETTO.replace("(?:(?:la|una)", "(?:(?:la|una)", 1) + _DUE_PUNTI + _QUOTA
    + r"(" + _OVUNQUE + r")\s*(?:sono|è|e')\s+(?:inserit\w+|aggiunt\w+)\s+(?:le|la|il)\s+seguent[ei](?:\s+parol[ae])?"
    + _DUE_PUNTI + _QUOTA, re.IGNORECASE)
# «dopo le parole «X» sono soppresse le parole «Y»»: cade Y, che segue X.
_SOPPRESSIONE_DOPO = re.compile(
    r"\bdopo\s+" + _SOGGETTO + _DUE_PUNTI + _QUOTA + r"\s*,?\s*(?:sono|è|e')\s+soppress\w+\s+" + _SOGGETTO + _DUE_PUNTI + _QUOTA,
    re.IGNORECASE)
_CONSULTA = re.compile(r"nella\s+parte\s+in\s+cui\s+prevede\s+(?:la\s+pena\s+della\s+\w+\s+)?«([^«»]{1,300})»\s*,?\s*"
                       r"anzich(?:é|e'|e)\s+«([^«»]{1,300})»", re.IGNORECASE)
# Decorrenza differita, proroga, efficacia limitata: il testo vigente oggi non si deduce dalla sola nota.
_TEMPO_INCERTO = re.compile(r"decorrere|prorog|differi|efficacia|entra(?:no)?\s+in\s+vigore|entrata\s+in\s+vigore|"
                            r"si\s+applica(?:no)?\s+(?:a|dal|ai|alle|ai\s+procedimenti)|sino\s+al|fino\s+al\s+\d", re.IGNORECASE)
_ALTRO_ARTICOLO = re.compile(r"\ball['’]\s*art(?:icolo|\.)\s*([0-9]+(?:[\s-]*(?:bis|ter|quater|quinquies|sexies|septies|"
                             r"octies|novies|decies))?)", re.IGNORECASE)
_PARENTESI_ATTO = re.compile(r"\(\s*con\s+l['’]\s*art[^()]*(?:\([^()]*\)[^()]*)*\)", re.IGNORECASE)

_TIPI_ATTO = (
    (r"D\.\s*L(?:gs|GS)\.\s*(?:C\.\s*P\.\s*S\.|Lgt\.|Luogotenenziale)?", "d.lgs."),
    (r"D\.\s*L\.", "d.l."), (r"D\.\s*P\.\s*R\.", "d.p.r."), (r"D\.\s*M\.", "d.m."), (r"D\.\s*P\.\s*C\.\s*M\.", "d.p.c.m."),
    (r"L\.\s*cost\.", "l. cost."), (r"L\.", "l."), (r"R\.\s*D\.(?:\s*L\.)?", "r.d."),
)
_MESI = {m: i for i, m in enumerate(("gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio", "agosto",
                                     "settembre", "ottobre", "novembre", "dicembre"), 1)}
_DATA = re.compile(r"(\d{1,2})[°º]?\s+(" + "|".join(_MESI) + r")\s+(\d{4})", re.IGNORECASE)


# Confine fra i commi durante il consolidamento: non è uno spazio, quindi nessuna sostituzione lo attraversa.
CONFINE_COMMA = "⁣"


@dataclass
class Modifica:
    nota: str
    atto: str
    data_atto: str
    tipo: str  # sostituzione, soppressione, inserimento_dopo, inserimento_prima, sentenza
    stampate: str  # le parole come sono stampate nel testo (per l'inserimento: le parole dopo o prima delle quali si inserisce)
    vigenti: str   # le parole nuove, come le riporta la nota
    occorrenze: int = 1
    # Falso quando le parole sostituite sono quelle introdotte da una modifica precedente (art. 628 c.p.: «quattro»).
    nel_testo_stampato: bool = True

    def come_dict(self) -> dict:
        return {"nota": self.nota, "atto": self.atto, "data_atto": self.data_atto, "tipo": self.tipo,
                "stampate": self.stampate, "vigenti": self.vigenti, "occorrenze": self.occorrenze,
                "nel_testo_stampato": self.nel_testo_stampato}


def _con_articolo(atto: str) -> str:
    if atto.startswith("sentenza"):
        return "la " + atto
    return ("la modifica della " if atto.startswith("l.") else "la modifica del ") + atto


@dataclass
class Consolidamento:
    testo: str
    modifiche: list[Modifica] = field(default_factory=list)
    avvisi: list[dict] = field(default_factory=list)
    # Note senza richiamo nel testo, con parole né stampate né nuove: riguardano un testo poi sostituito per intero.
    superate: list[str] = field(default_factory=list)

    @property
    def consolidato(self) -> bool:
        return bool(self.modifiche)

    def etichetta(self) -> str:
        if not self.modifiche:
            return ""
        parti: list[str] = []
        for m in self.modifiche:
            parte = f"{_con_articolo(m.atto)} (nota {m.nota})"
            if parte not in parti:
                parti.append(parte)
        return "Testo aggiornato con " + " e con ".join(parti)

    def come_dict(self) -> dict:
        return {"etichetta": self.etichetta(), "modifiche": [m.come_dict() for m in self.modifiche], "avvisi": self.avvisi}


def _senza_accenti(testo: str) -> str:
    """Le lettere accentate nella forma di Normattiva (vocale e apostrofo): «è» → «e'»."""
    uscita = []
    for carattere in testo:
        base = unicodedata.normalize("NFD", carattere)
        if len(base) > 1 and base[0] in "aeiouAEIOU" and base[1] in "̀́":
            uscita.append(base[0] + "'")
        else:
            uscita.append(carattere)
    return "".join(uscita).replace("’", "'")


def _norm(testo: str) -> str:
    testo = re.sub(r"\(\(\d{1,4}[a-z]?\)\)|\(\d{1,4}[a-z]?\)", " ", testo)
    testo = _senza_accenti(testo).replace("((", " ").replace("))", " ").replace(CONFINE_COMMA, " ")
    testo = re.sub(r"\s*([.,;:])", r"\1", testo)
    return " ".join(testo.split()).lower()


_VOCALI = {"a": "(?:a'|à|á)", "e": "(?:e'|è|é)", "i": "(?:i'|ì|í)", "o": "(?:o'|ò|ó)", "u": "(?:u'|ù|ú)"}
_MAIUSCOLE = {"a": "À", "e": "È", "i": "Ì", "o": "Ò", "u": "Ù"}
_SEP = r"(?:[ \t\n\r]|\(\(|\)\)|\(\d{1,4}[a-z]?\))"
_IMPORTO = re.compile(r"euro\s+\d{1,3}(?:\.\d{3})*(?:,\d+)?", re.IGNORECASE)
# Importo in lire scritto in lettere, come nei codici («lire diecimila», «a ventimila»).
_IMPORTO_LIRE = (r"(?:lire\s+)?(?=[a-z]*(?:uno|due|tre|quattro|cinque|sei|sette|otto|nove|dieci|undici|dodici|venti|trenta|"
                 r"quaranta|cinquanta|sessanta|settanta|ottanta|novanta|cento|mille|mila|milion))[a-z]+")
_RICHIAMO = r"\(\(?\d{1,4}[a-z]?\)\)?"


def _token_modello(token: str) -> str:
    pezzi, i = [], 0
    while i < len(token):
        c = token[i]
        if i + 1 < len(token) and token[i + 1] == "'" and c.lower() in _VOCALI:
            pezzi.append(_VOCALI[c] if c.islower() else "(?:" + c + "'|" + _MAIUSCOLE[c.lower()] + ")")
            i += 2
            continue
        pezzi.append(re.escape(c))
        i += 1
    return "".join(pezzi)


def _modello(parole: str, *, lire: bool) -> re.Pattern | None:
    """Le parole della nota come espressione che tollera spazi, richiami di nota e segni di modifica di Normattiva.

    Con ``lire`` l'importo «euro N» citato dalla nota può corrispondere all'importo stampato in lire, scritto in
    lettere («lire diecimila»): è l'unica differenza ammessa, e il tratto trovato deve contenere la parola «lire».
    """
    parole = _senza_accenti(parole.strip())
    if lire:
        if not _IMPORTO.search(parole):
            return None
        parole = _IMPORTO.sub(" \x00 ", parole)
    token = re.findall(r"\x00|[\w']+|[^\w\s]", parole)
    if not token:
        return None
    pezzi = []
    for posizione, t in enumerate(token):
        if posizione:
            fra_parole = re.match(r"[\w\x00]", token[posizione - 1]) and re.match(r"[\w\x00]", t)
            pezzi.append(_SEP + ("+" if fra_parole else "*"))
        pezzi.append(_IMPORTO_LIRE if t == "\x00" else _token_modello(t))
    inizio = r"(?<![\w'])" if re.match(r"[\w\x00]", token[0]) else ""
    fine = r"(?![\w])" if re.search(r"[\w\x00]$", token[-1]) else ""
    return re.compile(inizio + "".join(pezzi) + fine)


# Numero, rubrica e avviso editoriale in testa all'articolo: le modifiche riguardano il testo dei commi.
_INTESTAZIONE = re.compile(r"^\s*Art(?:icolo|\.)?\s*[^\s(]*\s*(?:(?:\((?:[^()]|\([^()]*\))*\)|\[AVVISO:[^\]]*\])\s*){0,3}",
                           re.IGNORECASE)


def _trova(corpo: str, parole: str, inizio: int = 0, fine: int | None = None) -> list[re.Match]:
    """Dove le parole della nota compaiono nel testo stampato, fuori dall'intestazione dell'articolo."""
    fine = len(corpo) if fine is None else fine
    intestazione = _INTESTAZIONE.match(corpo)
    inizio = max(inizio, intestazione.end() if intestazione else 0)
    for lire in (False, True):
        modello = _modello(parole, lire=lire)
        if modello is None:
            continue
        trovati = [m for m in modello.finditer(corpo, inizio, fine) if not lire or re.search(r"\blire\b", m.group(0))]
        if trovati:
            return trovati
    return []


def _segmento(corpo: str, id_nota: str) -> tuple[int, int] | None:
    """Il tratto che Normattiva collega alla nota: dal richiamo precedente al richiamo «(N)» di questa nota.

    Il richiamo segue le parole modificate; i richiami consecutivi («(277) (296)») sono un solo gruppo.
    Se il richiamo manca o compare più volte, nessun tratto: vale il testo intero.
    """
    propri = list(re.finditer(r"\(\(?" + re.escape(id_nota) + r"\)\)?", corpo))
    if len(propri) != 1:
        return None
    gruppi = list(re.finditer(r"(?:" + _RICHIAMO + r"\s*)+", corpo))
    for posizione, gruppo in enumerate(gruppi):
        if gruppo.start() <= propri[0].start() < gruppo.end():
            inizio = gruppi[posizione - 1].end() if posizione else 0
            return inizio, gruppo.start()
    return None


_SUFFISSI = r"(?:-?\s?(?:bis|ter|quater|quinquies|sexies|septies|octies|novies|decies))?"
_COMMA_NOTA = re.compile(r"\bal\s+comma\s+(\d{1,3}" + _SUFFISSI + r")\b", re.IGNORECASE)


def _comma_numerato(corpo: str, numero: str) -> tuple[int, int] | None:
    """Il comma numerato «N.» del testo (testi unici e leggi), se compare una volta sola."""
    numero = re.sub(r"[\s-]", "", numero).lower()
    base = re.match(r"\d+", numero).group(0)
    suffisso = numero[len(base):]
    inizio_comma = r"(?:(?<=\s)|(?<=\(\())" 
    proprio = re.compile(inizio_comma + re.escape(base) + (r"[\s-]*" + suffisso if suffisso else "") + r"\.\s+(?=\S)", re.IGNORECASE)
    trovati = list(proprio.finditer(corpo))
    if len(trovati) != 1:
        return None
    seguente = re.compile(inizio_comma + r"\d{1,3}" + _SUFFISSI + r"\.\s+(?=[A-ZÈÀ(«\"])")
    dopo = seguente.search(corpo, trovati[0].end())
    return trovati[0].start(), dopo.start() if dopo else len(corpo)


def _ripulisci(testo: str) -> str:
    testo = re.sub(r"[ \t]{2,}", " ", testo)
    return re.sub(r" +([,.;:])", r"\1", testo)


def _atto(nota: str) -> tuple[str, str]:
    """L'atto che modifica, in forma breve («l. 3/2019», «d.lgs. 154/2013», «sentenza della Corte costituzionale n. 46/2024»)."""
    testa = nota[:400]
    data = _DATA.search(testa)
    data_it = f"{int(data.group(1)):02d}/{_MESI[data.group(2).lower()]:02d}/{data.group(3)}" if data else ""
    if re.match(r"\s*La\s+Corte\s+Costituzionale", testa, re.IGNORECASE):
        numero = re.search(r"\(in\s+G\.U\.", testa)
        estremi = re.search(r"(\d{4})\s*,?\s*n\.\s*(\d{1,4})", testa[:numero.start()] if numero else testa)
        return (f"sentenza della Corte costituzionale n. {estremi.group(2)}/{estremi.group(1)}" if estremi
                else "sentenza della Corte costituzionale"), data_it
    for modello, sigla in _TIPI_ATTO:
        trovato = re.match(r"\s*(?:Il|La|Lo|L['’])\s*" + modello + r"\s+(?:[^,]{0,40}?)(\d{4})\s*,\s*n\.\s*(\d+)", testa)
        if trovato:
            return f"{sigla} {trovato.group(2)}/{trovato.group(1)}", data_it
    return "atto indicato nella nota", data_it


def _numero(testo: str) -> str:
    return re.sub(r"[\s.-]", "", testo).lower()


def _istruzioni(corpo_nota: str) -> list[tuple[int, str, str, str, bool]]:
    """Le istruzioni testuali della nota, in ordine: (posizione, tipo, parole stampate, parole nuove, ovunque)."""
    trovate = []
    invertite = []
    for m in _SOPPRESSIONE_DOPO.finditer(corpo_nota):
        invertite.append((m.start(), m.end()))
        trovate.append((m.start(), "sostituzione", m.group(1) + " " + m.group(2), m.group(1), False))

    def dentro_invertita(posizione: int) -> bool:
        return any(inizio <= posizione < fine for inizio, fine in invertite)

    for m in _SOSTITUZIONE.finditer(corpo_nota):
        if re.search(r"\b(?:dopo|prima\s+del(?:le|la))\s*$", corpo_nota[:m.start()], re.IGNORECASE):
            continue  # «dopo le parole «X» sono sostituite…»: forma non univoca
        trovate.append((m.start(), "sostituzione", m.group(1), m.group(3), bool(m.group(2).strip())))
    for m in _SOPPRESSIONE.finditer(corpo_nota):
        if dentro_invertita(m.start()) or re.search(r"\b(?:dopo|prima\s+del(?:le|la))\s*$", corpo_nota[:m.start()], re.IGNORECASE):
            continue
        trovate.append((m.start(), "soppressione", m.group(1), "", bool(m.group(2).strip())))
    for m in _INSERIMENTO.finditer(corpo_nota):
        tipo = "inserimento_dopo" if m.group(1).lower() == "dopo" else "inserimento_prima"
        trovate.append((m.start(), tipo, m.group(2), m.group(4), bool(m.group(3).strip())))
    return sorted(trovate)


def _altro_articolo(prima: str, numero_articolo: str) -> bool:
    """L'istruzione nomina un articolo diverso da questo (fuori dalla parentesi «con l'art. …» dell'atto che modifica)."""
    citati = [_numero(m.group(1)) for m in _ALTRO_ARTICOLO.finditer(_PARENTESI_ATTO.sub(" ", prima))]
    return bool(citati) and citati[-1] != numero_articolo


def note(testo: str) -> tuple[str, list[tuple[str, str]]]:
    """Il corpo dell'articolo e le note di aggiornamento [(numero, testo)], nell'ordine di Normattiva."""
    parti = _SEPARATORE_NOTE.split(str(testo or ""))
    elenco = []
    for parte in parti[1:]:
        trovata = _NOTA.match(parte.strip())
        if trovata:
            elenco.append((trovata.group(1), trovata.group(2).strip()))
    return parti[0], elenco


def _risultato(tipo: str, stampate: str, vigenti: str) -> str:
    if tipo == "inserimento_dopo":
        return stampate + " " + vigenti
    if tipo == "inserimento_prima":
        return vigenti + " " + stampate
    return vigenti


def _gia_applicata(tratto: str, tipo: str, stampate: str, vigenti: str, trovati: list) -> bool:
    if tipo == "soppressione":
        return not trovati
    risultato = _norm(_risultato(tipo, stampate, vigenti))
    if tipo.startswith("inserimento"):
        return risultato in _norm(tratto)
    return risultato in _norm(tratto) and (not trovati or _norm(stampate) in risultato)


def _sostituto(tipo: str, vigenti: str):
    def sostituto(m: re.Match) -> str:
        if tipo in ("sostituzione", "sentenza"):
            return vigenti
        if tipo == "soppressione":
            return ""
        if tipo == "inserimento_dopo":
            return m.group(0) + ("" if re.match(r"[,.;:]", vigenti) else " ") + vigenti
        return vigenti + " " + m.group(0)
    return sostituto


def _esamina(corpo: str, id_nota: str, tipo: str, stampate: str, vigenti: str, ovunque: bool,
             comma: str = "") -> tuple[str, list | None]:
    """«gia» (la nota non cambia nulla), «applica» con i punti da sostituire, «superata» oppure «incerta».

    Il tratto in cui cercare: il comma numerato che la nota indica («al comma 1»), se il testo lo numera; altrimenti
    il tratto chiuso dal richiamo della nota; altrimenti l'articolo intero.
    """
    tratto = (_comma_numerato(corpo, comma) if comma else None) or _segmento(corpo, id_nota)
    if ovunque or tratto is None:
        trovati = _trova(corpo, stampate)
        if _gia_applicata(corpo, tipo, stampate, vigenti, trovati):
            return "gia", None
        if ovunque and trovati:
            return "applica", trovati
        if len(trovati) == 1 and (tipo != "sostituzione" or _norm(vigenti) not in _norm(corpo)):
            return "applica", trovati
        if not trovati and tratto is None and not re.search(r"\(\(?" + re.escape(id_nota) + r"\)\)?", corpo):
            return "superata", None
        return "incerta", None
    inizio, fine = tratto
    trovati = _trova(corpo, stampate, inizio, fine)
    if _gia_applicata(corpo[inizio:fine], tipo, stampate, vigenti, trovati):
        return "gia", None
    if len(trovati) == 1:
        return "applica", trovati
    return "incerta", None


@lru_cache(maxsize=1)
def _verificate() -> dict[tuple[str, str, str], list[tuple[str, str, bool]]]:
    try:
        voci = json.loads(_VERIFICATE.read_text(encoding="utf-8")).get("voci") or []
    except (OSError, ValueError):
        return {}
    indice: dict[tuple[str, str, str], list[tuple[str, str, bool]]] = {}
    for voce in voci:
        chiave = (voce["urn"], _numero(voce["articolo"]), voce["nota"])
        indice.setdefault(chiave, []).append((voce["stampate"], voce["vigenti"], bool(voce.get("ovunque"))))
    return indice


def _urn_atto(urn: str) -> str:
    return re.split(r"[~!@]", str(urn or ""), maxsplit=1)[0]


def consolida(testo: str, numero_articolo: str = "", urn: str = "") -> Consolidamento:
    """Il testo con le parole vigenti secondo le note, le modifiche applicate e gli avvisi per i casi non certi.

    Il testo restituito conserva le note di aggiornamento così come sono: cambia solo il corpo dell'articolo.
    """
    testo = str(testo or "")
    corpo, elenco = note(testo)
    esito = Consolidamento(testo)
    if not elenco:
        return esito
    if not numero_articolo:
        inizio = _ART_INIZIO.match(corpo)
        numero_articolo = inizio.group(1) if inizio else ""
    numero_articolo = _numero(re.sub(r"^art(?:icolo|\.)?\s*", "", numero_articolo.strip(), flags=re.IGNORECASE))
    note_avviso: list[str] = []
    for id_nota, corpo_nota in elenco:
        atto, data_atto = _atto(corpo_nota)
        istruzioni = []
        verificate = _verificate().get((_urn_atto(urn), numero_articolo, id_nota))
        if verificate:
            istruzioni = [(0, "sostituzione", st, vi, tutte) for st, vi, tutte in verificate]
        elif atto.startswith("sentenza"):
            for m in _CONSULTA.finditer(corpo_nota):
                citati = re.findall(r"costituzionale\s+dell['’]?\s*art\.\s*([0-9]+(?:[\s-]*(?:bis|ter|quater|quinquies|sexies))?)",
                                    corpo_nota[:m.start()], re.IGNORECASE)
                if citati and _numero(citati[-1]) == numero_articolo and "anzich" in m.group(0).lower():
                    istruzioni.append((m.start(), "sentenza", m.group(1), m.group(2), False))
        else:
            istruzioni = _istruzioni(corpo_nota)
        incerta_nel_tempo = not verificate and bool(_TEMPO_INCERTO.search(corpo_nota))
        for posizione, tipo, stampate, vigenti, ovunque in istruzioni:
            if not verificate and _altro_articolo(corpo_nota[:posizione], numero_articolo):
                continue
            vicino = _COMMA_NOTA.findall(corpo_nota[max(0, posizione - 160):posizione])
            stato, trovati = _esamina(corpo, id_nota, tipo, stampate, vigenti, ovunque, vicino[-1] if vicino else "")
            if stato == "gia":
                continue
            if stato == "superata":
                if id_nota not in esito.superate:
                    esito.superate.append(id_nota)
                continue
            if stato == "applica" and not incerta_nel_tempo and trovati:
                sostituto = _sostituto(tipo, vigenti)
                pezzi, ultimo = [], 0
                for m in trovati:
                    pezzi += [corpo[ultimo:m.start()], sostituto(m)]
                    ultimo = m.end()
                nuovo = _ripulisci("".join(pezzi) + corpo[ultimo:])
                if tipo == "soppressione" or _norm(_risultato(tipo, stampate, vigenti)) in _norm(nuovo):
                    corpo = nuovo
                    stampato = re.sub(r"\s*\(\(?\d{1,4}[a-z]?\)\)?|\(\(|\)\)", " ", trovati[0].group(0))
                    esito.modifiche.append(Modifica(id_nota, atto, data_atto, tipo, " ".join(stampato.split()),
                                                    " ".join(vigenti.split()), len(trovati),
                                                    not any(_norm(stampato) in _norm(m.vigenti) for m in esito.modifiche)))
                    continue
            if id_nota not in note_avviso:
                note_avviso.append(id_nota)
    if esito.modifiche:
        esito.testo = corpo + testo[len(note(testo)[0]):]
    for id_nota in note_avviso:
        esito.avvisi.append({"nota": id_nota,
                             "testo": f"Il testo stampato potrebbe non riportare l'ultima modifica: leggi la nota {id_nota}."})
    return esito


def consolida_commi(testo: str, intestazione: str, commi: list[str], numero_articolo: str = "",
                    urn: str = "") -> tuple[Consolidamento, str, list[str]]:
    """Come ``consolida``, sul testo già diviso in commi: nessuna sostituzione attraversa il confine fra due commi.

    Restituisce il consolidamento dell'articolo intero (testo con confini tolti), l'intestazione e i commi aggiornati.
    """
    _corpo, _elenco = note(testo)
    coda = str(testo or "")[len(_corpo):]
    separatore = f" {CONFINE_COMMA} "
    marcato = separatore.join([intestazione, *commi]) + coda
    esito = consolida(marcato, numero_articolo, urn)
    if not esito.modifiche:
        esito.testo = str(testo or "")
        return esito, intestazione, commi
    corpo_nuovo = note(esito.testo)[0]
    parti = [p.strip() for p in corpo_nuovo.split(CONFINE_COMMA)]
    if len(parti) != len(commi) + 1:
        return consolida(testo, numero_articolo, urn), intestazione, commi
    esito.testo = re.sub(r"\s*" + CONFINE_COMMA + r"\s*", " ", corpo_nuovo).strip() + coda
    return esito, parti[0], parti[1:]

