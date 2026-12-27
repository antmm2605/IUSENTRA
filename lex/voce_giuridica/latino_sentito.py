"""Latino detto a voce e trascritto come suona: «coupon e leggendo» → «culpa in eligendo».

Il riconoscimento vocale conosce l'italiano, non il latino dei giuristi: scrive parole italiane di suono vicino.
Qui si confronta il suono, non la grafia, e solo dove l'avvocato chiede il significato di una locuzione («che cosa
vuol dire…», «che significa…»): fuori da quella domanda le parole restano come sono state sentite, perché una frase
italiana comune può somigliare a una locuzione latina. Se due locuzioni suonano ugualmente vicine non si sceglie.
"""
from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher
from functools import lru_cache

from lex.voce_giuridica import dizionario

# Soglie misurate il 27/12/2026 sulle 386 locuzioni del dizionario dette e riascoltate.
SOMIGLIANZA = 0.70  # nel testo sentito c'è almeno una parola che l'italiano non conosce
SOMIGLIANZA_ITALIANA = 0.86  # più parole tutte italiane: «colpa incontrando» per «culpa in contrahendo»
DISTACCO = 0.03  # vantaggio minimo sulla seconda locuzione
_ARTICOLO = re.compile(r"^(?:(?:il|lo|la|i|gli|le|un|uno|una|del|della|dello|dei|delle)\s|l['’]|un['’])", re.IGNORECASE)

_DOMANDA = re.compile(
    r"^(?P<testa>.*?\b(?:(?:vuol(?:e)?\s+dire|significa(?:to\s+di)?|si\s+intende\s+(?:per|con)|intendi(?:amo)?\s+(?:per|con)|traduci(?:mi)?"
    r"|il\s+latino)\b)[\s,:?«\"]*(?:(?:la\s+)?(?:locuzione|espressione|formula|frase)\s+(?:latina\s+)?)?)(?P<detto>[^.;!?]{3,60}?)(?P<coda>[»\"\s.;!?]*)$",
    re.IGNORECASE | re.DOTALL)
# La locuzione detta per prima: «E periculum in mora che cosa significa?».
_DOMANDA_IN_CODA = re.compile(
    r"^\s{0,3}(?:(?:e|è|ed|ma|allora|invece)\s)?(?P<detto>[^.;:!?]{3,60}?),?\s(?:che\s)?(?:che|cosa)\s(?P<verbo>vuol(?:e)?\sdire|significa)[\s?.!]{0,3}$",
    re.IGNORECASE)
# Parole straniere entrate nel linguaggio giuridico: il vocabolario italiano non le ha tutte.
_STRANIERE = frozenset("""mobbing stalking leasing factoring franchising trust compliance privacy smart working revenge porn cloud
    phishing spoofing chargeback voucher rating bail default budget business plan joint venture merger dumping straining bossing
    whistleblowing renting engineering catering outsourcing spread swap futures bond crowdfunding startup spin off holding
    corporate governance lease back sale and data breach cookie account password blockchain token bitcoin burden sharing
    prorata naspi isee durc runts spid home restaurant airbnb booking last minute overbooking rent to buy""".split())
_SUONI = (("j", "i"), ("y", "i"), ("ph", "f"), ("th", "t"), ("ae", "e"), ("oe", "e"), ("x", "cs"), ("qu", "cu"), ("q", "c"), ("k", "c"),
          ("sch", "sc"), ("ch", "c"), ("gh", "g"), ("h", ""), ("w", "u"), ("tion", "zion"), ("ti", "zi"), ("ci", "zi"), ("ce", "ze"),
          ("gi", "zi"), ("ge", "ze"), ("s", "z"), ("d", "t"), ("b", "p"), ("v", "f"), ("m", "n"), ("o", "u"), ("e", "i"))


def suono(testo: str) -> str:
    """Suono livellato: stesse lettere per i suoni che la trascrizione scambia («de visu» = «deviso»)."""
    base = unicodedata.normalize("NFKD", testo.lower())
    piano = re.sub(r"[^a-z]", "", base)
    for da, a in _SUONI:
        piano = piano.replace(da, a)
    return re.sub(r"(.)\1+", r"\1", piano)


@lru_cache(maxsize=1)
def _locuzioni() -> tuple[tuple[str, str], ...]:
    return tuple((suono(v["scritto"]), v["scritto"]) for v in dizionario.latino())


@lru_cache(maxsize=1)
def _termini_del_diritto() -> frozenset[str]:
    """Sigle e termini che il dizionario giuridico conosce già: «NASpI» non è latino sentito male."""
    forme = {re.sub(r"[^a-zà-ÿ]", "", forma.lower()) for voce in dizionario.voci() for forma in (*voce.scritto, *voce.parlato)}
    return frozenset(forme) | _parole_degli_argomenti()


@lru_cache(maxsize=1)
def _nomi_degli_argomenti() -> str:
    from lex.harness.fattispecie.materia_base import SCHEDE

    return " | ".join(" ".join(re.findall(r"[^\W\d_]+", s.nome.lower())) for s in SCHEDE)


def _parole_degli_argomenti() -> frozenset[str]:
    """Parole dei nomi degli argomenti di Lex («interdittiva», «surrogatoria»): sono termini, non latino."""
    from lex.harness.fattispecie.materia_base import SCHEDE

    latine = {p for v in dizionario.latino() for p in v["scritto"].split()}
    return frozenset(p for s in SCHEDE for p in re.findall(r"[a-zà-ÿ]{4,}", s.nome.lower())) - latine


def _soglia(detto: str) -> float | None:
    """Quanto deve somigliare: una parola italiana da sola resta com'è, perché l'avvocato chiede proprio quella."""
    from legal_ocr.lessico.italiano import conosce, vocabolario_completo

    parole = re.findall(r"[^\W\d_]+", detto.lower())
    if " ".join(parole) in _nomi_degli_argomenti():  # «giusta causa»: è il nome di un argomento
        return None
    if not parole or "".join(parole) in _termini_del_diritto():
        return None
    note = [len(p) < 3 or p in _STRANIERE or p in _termini_del_diritto() or conosce(p) for p in parole]
    if not all(note) and vocabolario_completo():
        return SOMIGLIANZA
    # Tutte parole italiane: solo un'espressione di più parole, senza articolo («il mutuo» resta «il mutuo»).
    return SOMIGLIANZA_ITALIANA if len(parole) > 1 and not _ARTICOLO.match(detto) and len(suono(detto)) >= 9 else None


def locuzione_vicina(detto: str) -> str | None:
    """La locuzione del dizionario che suona come il testo sentito, se una sola gli è vicina."""
    sentito, soglia = suono(detto), _soglia(detto)
    if len(sentito) < 4 or soglia is None:
        return None
    voti: dict[str, tuple[float, str]] = {}
    for chiave, scritto in _locuzioni():
        if abs(len(chiave) - len(sentito)) > max(3, len(chiave) // 3):
            continue
        voto = SequenceMatcher(None, chiave, sentito, autojunk=False).ratio()
        if voto > voti.get(chiave, (0.0, ""))[0]:
            voti[chiave] = (voto, scritto)
    ordine = sorted(voti.values(), reverse=True)
    if not ordine or ordine[0][0] < soglia:
        return None
    if len(ordine) > 1 and ordine[0][0] - ordine[1][0] < DISTACCO:
        return None
    return ordine[0][1]


def significato_chiesto(testo: str) -> str:
    """«Che cosa vuol dire coupon e leggendo?» → «Che cosa vuol dire culpa in eligendo?»."""
    m = _DOMANDA.match(testo)
    if not m:
        in_coda = _DOMANDA_IN_CODA.match(testo)
        vicina = locuzione_vicina(in_coda["detto"]) if in_coda else None
        return f"Che cosa {in_coda['verbo'].lower()} {vicina}?" if vicina else testo
    vicina = locuzione_vicina(m["detto"])
    return f"{m['testa'].rstrip(' ,?')} {vicina}{m['coda'].strip() or ''}" if vicina else testo
