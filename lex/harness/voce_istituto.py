"""Riserva delle domande di diritto in generale: l'istituto o il reato chiesto per nome, spiegato con la sua norma.

Misura del 26/12/2026: chiesti uno per uno («che cos'è la surrogazione?»), solo 321 dei 749 istituti della memoria
giuridica avevano una risposta immediata; per gli altri Lex chiedeva la materia o taceva. Le schede di istituto hanno già
le frasi controllate alla lettera sul testo vigente: qui la domanda si abbina al nome o a un sinonimo dell'istituto
(tutte le parole che contano, nessuna in più), o al nome di un reato del codice penale, e la risposta riporta
quelle frasi, con l'articolo. Decide solo quando nessuna scheda di base risponde (``materia_base.scheda_di_base``) e
l'abbinamento è uno solo.
"""
from __future__ import annotations

import re
from functools import lru_cache

from .fattispecie.domanda_generale import generale
from .fattispecie.schede import Punto, R, Scheda, p, segnali_del_testo
from .fattispecie.voce import CASO, CHIEDE

PREFISSO = "ist_"
ARTICOLO = "art_"
MASSIMO = 420      # caratteri di una frase letta a voce

_DEFINISCE = re.compile(
    r"\b(?:cos e|cosa (?:e|sono|significa|vuol dire|vuole dire|si intende)|che (?:significa|vuol dire)|significat\w+|definizion\w+|"
    r"come funzion\w+|in cosa consiste|parlami|spieg\w+|dimmi cos)\b")
_CASO = re.compile(CASO + r"|\b(?:mio|mia|miei|mie|nostr[oaie]|mi|ci|ho|abbiamo|studio|pratic\w*|fascicol\w*|oggi|domani|ieri)\b")
# Parole della domanda che non dicono l'istituto.
_VUOTE = frozenset(
    "che cos cosa come quando quanto quanti quanta quante quale quali chi dove entro serve servono significa vuol vuole dire "
    "differenza spiega spiegami spiegare parlami dimmi intende funziona funzionano consiste definizione significato fare "
    "sono essere viene vengono deve devono puo possono posso bisogna tempo termine termini chiede chiedere chiesto chiedono "
    "propone proporre applica applicare applicabile caso casi legge italia italiana italiano diritto istituto regola regole "
    "del della dello dei delle degli dal dalla dallo dalle dagli nel nella nello nei nelle negli sul sulla sullo sui sulle sugli "
    "alla allo alle agli con per tra fra una uno gli non piu suo sua suoi sue loro altri altre altro generale generali "
    "usa usare usato disposizioni giuridica giuridico succede prevede prevista previsto obbligatoria obbligatorio".split())
# Frasi che dipendono da quella prima: lette da sole non si capiscono.
_DIPENDE = re.compile(
    r"^(?:tal[ei]\b|quest\w+|anche\b|tuttavia|inoltre|in tal|in quest|nel caso previst|nei casi (?:previst|di cui)|nelle ipotesi|"
    r"l[ao] stess|le stesse|gli stessi|si applica|si osserva|det[ta]|ess[oaie]\b|egli|ella|allo stesso|in mancanza|qualora|"
    r"con (?:lo stesso|la stessa)|altrimenti|negli altri|nello stesso|parimenti|se (?:il fatto|la stessa)|alle stesse|le disposizioni)|"
    r"(?:comma|articolo|commi|articoli) (?:precedent|che precede)|di cui (?:al|ai) comm|(?:primo|secondo|terzo) comma")
# Rubriche che da sole dicono la definizione dell'istituto («Mutuo», art. 1813 c.c., rubrica «Nozione»).
_NOZIONE = re.compile(r"^(?:nozione|definizion[ei]|contenuto|contenuto del diritto)$")
_SEZIONI = (
    (re.compile(r"\b(?:entro|termin\w+|quanto tempo|quanti giorni|prescriv\w+|decad\w+|quando scad\w+)\b"), ("termini",)),
    (re.compile(r"\b(?:prov\w+|dimostr\w+|onere)\b"), ("prove_oneri",)),
    (re.compile(r"\b(?:a chi|dove|quale giudice|che giudice|competent\w+)\b"), ("giudice_rito",)),
    (re.compile(r"\b(?:come si|come posso|rimedi\w*)\b"), ("rimedi", "giudice_rito")),
)


def _radici(testo: str) -> frozenset[str]:
    """Le parole che contano, senza la desinenza: «clausole penali» e «clausola penale» sono la stessa cosa."""
    parole = re.findall(r"[a-z]{3,}", segnali_del_testo(testo))
    return frozenset(re.sub(r"(?:h?[aeio]|i[aeio])$", "", w) if len(w) > 4 else w for w in parole if w not in _VUOTE)


def _parole_tutte(testo: str) -> frozenset[str]:
    """Come ``_radici``, ma toglie solo il modo di chiedere e gli articoli: «decadenza dal termine» non è «decadenza»."""
    t = re.sub(r"^(?:e |ma )?(?:che )?(?:cos|cosa|come|quando|parlami|spieg\w+|dimmi)\b(?: (?:e|sono|significa|vuol dire|si intende per|"
               r"funziona\w*|si applica))?", " ", segnali_del_testo(testo))
    corte = {"del", "della", "dello", "dei", "delle", "degli", "nel", "nella", "alla", "allo", "agli", "alle", "con", "per",
             "uno", "una", "gli", "reato", "dal", "dalla"}
    parole = [w for w in re.findall(r"[a-z]{3,}", t) if w not in corte]
    return frozenset(re.sub(r"(?:h?[aeio]|i[aeio])$", "", w) if len(w) > 4 else w for w in parole)


def _pulito(nome: str) -> str:
    nome = re.sub(r"\s*\([^)]*\)", "", nome)
    return re.sub(r":.*|\bartt?\. ?\d.*", "", nome).strip(" ,;")


@lru_cache(maxsize=1)
def _nomi() -> dict[frozenset[str], dict[str, int]]:
    """Radici del nome → istituti con quel nome (1: titolo, 2: sinonimo)."""
    from lex.conoscenza.consultazione import visibili

    trovati: dict[frozenset[str], dict[str, int]] = {}
    for s in visibili():
        sinonimi = (s.get("descrizione") or {}).get("sinonimi") or ()
        for peso, nome in ((1, s["titolo"]), *((2, x) for x in sinonimi)):
            radici = _radici(_pulito(nome))
            if radici:
                voci = trovati.setdefault(radici, {})
                voci[s["id"]] = min(peso, voci.get(s["id"], 9))
    return trovati


def _radici_chieste(domanda: str) -> frozenset[str] | None:
    """Le parole che dicono l'istituto, se la domanda è in generale e non è un caso né un lavoro dello studio."""
    t = segnali_del_testo(domanda)
    definisce = bool(_DEFINISCE.search(t))
    if not (definisce or re.search(CHIEDE, t)) or _CASO.search(t) or "differenz" in t:
        return None
    radici = _radici(domanda)
    return radici if len(radici) >= (1 if definisce else 2) else None


def istituto_chiesto(domanda: str) -> str | None:
    """L'identificativo dell'istituto nominato nella domanda, se è uno solo e la domanda non dice altro."""
    voci = _nomi().get(_radici_chieste(domanda) or frozenset())
    if not voci:
        return None
    migliore = min(voci.values())
    scelti = [i for i, peso in voci.items() if peso == migliore]
    return scelti[0] if len(scelti) == 1 else None


def _primo_comma(chiave: str) -> str:
    """Le prime frasi dell'articolo vigente, senza numero, rubrica, note e numeri dei commi."""
    from .norme import NORME, testo_norma
    from .rubriche import disposizione

    norma = testo_norma(chiave) if chiave in NORME else None
    if norma is None or not norma.vigente or not norma.url:
        return ""
    testo = disposizione(norma.testo)
    if "[AVVISO" in testo or "ABROGATO" in testo[:400]:
        return ""
    testo = re.sub(r"^Art(?:icolo|\.)?\s*[\d.]+(?:[ -]?[a-z]+)?(?:\.\d+)?\.?\s*", "", testo)
    rubrica = NORME[chiave].rubrica
    testo = re.sub(rf"^\(?\s*{re.escape(rubrica)}\s*\.?\s*\)?\s*\.?\s*", "", testo, flags=re.I)
    testo = re.sub(r"^\([^)]{3,160}\)\s*\.?\s*", "", testo)
    testo = re.sub(r"^1\.\s*", "", testo)
    frasi, preso = re.split(r"(?<=[a-zà-ù\)])\.\s+(?=\d+(?:-?[a-z]+)?\.\s|[A-ZÈÀ])", testo), ""
    for frase in frasi[:2]:
        frase = re.sub(r"^\d+(?:-?[a-z]+)?\.\s*", "", frase).strip().rstrip(".;:") + "."
        if preso and len(preso) + len(frase) > MASSIMO:
            break
        preso = f"{preso} {frase}".strip()
    # Pene ancora scritte in lire o soppresse: il testo dell'articolo non basta, lo spiega una scheda scritta.
    return preso if 25 <= len(preso) <= MASSIMO + 120 and not re.search(r"\blire\b|con la morte\b", preso) else ""


def _dal_testo(chiave: str) -> list[tuple[str, str, str]]:
    from lex.conoscenza.struttura import accenti

    testo = _primo_comma(chiave)
    if not testo or _DIPENDE.search(segnali_del_testo(testo)):
        return []
    return [(accenti(testo), chiave, testo.split(". ")[0].rstrip(".")[:160])]


def _definizione(scheda: dict, nome: frozenset[str]) -> list[tuple[str, str, str]]:
    """Le frasi che dicono davvero che cos'è l'istituto chiesto con quel nome: (testo, norma, parole della norma).

    Una frase vera ma laterale (l'eccezione, la pena accessoria) è una risposta sbagliata a «che cos'è?»: si prende solo
    il primo comma dell'articolo che ha quel nome per rubrica, quello della «Nozione», o la regola scritta e riletta che
    lo nomina (campione del 26/12/2026: quattro frasi su dieci, prese in ordine, erano fuori centro)."""
    propri, nozioni, scritte = [], [], []
    for sezione in ("presupposti", "rimedi", "termini", "eccezioni"):
        for v in ((scheda.get("sezioni") or {}).get(sezione) or {}).get("voci") or ():
            testo = " ".join(str(v.get("testo") or "").split())
            for f in v.get("fonti") or ():
                if f.get("tipo") != "norma" or not f.get("vigente") or not f.get("ancora"):
                    continue
                if _radici(f.get("rubrica") or "") == nome:
                    propri.append(f["chiave"])
                elif _NOZIONE.match(segnali_del_testo(f.get("rubrica") or "")):
                    nozioni.append(f["chiave"])
                if (v.get("etichetta") is None and sezione in {"presupposti", "rimedi"} and 30 <= len(testo) <= MASSIMO
                        and nome <= _radici(testo) and not _DIPENDE.search(segnali_del_testo(testo))):
                    scritte.append((testo, f["chiave"], f["ancora"]))
    for chiave in dict.fromkeys((*propri[:1], *nozioni[:1])):
        if trovata := _dal_testo(chiave):
            return trovata
    return scritte[:2]


@lru_cache(maxsize=1)
def _reati() -> dict[frozenset[str], tuple[str, ...]]:
    """Nome del reato → articoli del codice penale che lo hanno per rubrica. Solo i reati: negli altri codici una rubrica
    breve cambia senso con il capo in cui sta («Sequestro» fra le norme sul pegno, art. 2793 c.c.)."""
    from .norme import NORME
    from .rubriche import _indice

    trovati: dict[frozenset[str], tuple[str, ...]] = {}
    for numero, (rubrica, _) in _indice().get("cp", {}).items():
        radici, chiave = _parole_tutte(rubrica), f"cp:{numero}"
        if radici and 241 <= int(re.match(r"\d+", numero).group()) <= 734 and chiave in NORME:
            trovati[radici] = (*trovati.get(radici, ()), chiave)
    return trovati


def articolo_chiesto(domanda: str) -> str | None:
    """Il reato chiesto con il nome che ha nel codice penale («che cos'è l'usurpazione di funzioni pubbliche?»)."""
    articoli = _reati().get(_parole_tutte(domanda), ()) if _radici_chieste(domanda) else ()
    testo = _dal_testo(articoli[0]) if len(articoli) == 1 else []
    return articoli[0] if testo and re.search(r"\bpunit[oaie]\b", testo[0][0]) else None


def _altre(scheda: dict, sezioni: tuple[str, ...]) -> list[tuple[str, str, str]]:
    """Le altre frasi della scheda leggibili da sole: si leggono solo se l'avvocato chiede il resto."""
    esito = []
    for nome in sezioni:
        for v in ((scheda.get("sezioni") or {}).get(nome) or {}).get("voci") or ():
            fonti = [f for f in v.get("fonti") or () if f.get("tipo") == "norma" and f.get("vigente") and f.get("ancora")]
            testo = " ".join(str(v.get("testo") or "").split())
            if fonti and 30 <= len(testo) <= MASSIMO and not _DIPENDE.search(segnali_del_testo(testo)):
                esito.append((testo, fonti[0]["chiave"], fonti[0]["ancora"]))
    return esito


def _sezioni_chieste(domanda: str) -> tuple[str, ...]:
    t = segnali_del_testo(domanda)
    prime = next((nomi for segnale, nomi in _SEZIONI if segnale.search(t)), ()) if not _DEFINISCE.search(t) else ()
    return (*prime, *(n for n in ("presupposti", "rimedi", "termini", "eccezioni") if n not in prime))


_TUTTE = ("presupposti", "rimedi", "termini", "eccezioni")


@lru_cache(maxsize=256)
def scheda(regola: str, nome: frozenset[str], sezioni: tuple[str, ...] = _TUTTE) -> Scheda | None:
    """La scheda generale: la frase che risponde subito, le altre se l'avvocato chiede il resto."""
    from lex.conoscenza.consultazione import scheda_visibile

    from .norme import NORME, testo_norma

    if regola.startswith(ARTICOLO):
        chiave = regola.removeprefix(ARTICOLO)
        titolo, materia, prima, altre = NORME[chiave].rubrica, "penale", _dal_testo(chiave), []
    else:
        s = scheda_visibile(regola.removeprefix(PREFISSO))
        if s is None:
            return None
        titolo, materia, prima, altre = _pulito(s["titolo"]), s["materia"], _definizione(s, nome), _altre(s, sezioni)
    punti: list[Punto] = []
    for testo, chiave, ancora in (*prima, *altre):
        norma = testo_norma(chiave) if chiave in NORME else None
        if norma is None or not norma.vigente or any(testo[:60] in x.testo for x in punti):
            continue
        punti.append(p(testo, R(chiave, ancora)))
        if len(punti) == len(prima) + 3:
            break
    if not prima or not punti:
        return None
    return generale(regola, materia, titolo, (r".",), punti[:len(prima)], resto=tuple(punti[len(prima):]),
                    sinonimi=(titolo,), situazioni=(titolo,))


def _regola_dello_strumento(ident: str) -> str | None:
    from lex.conoscenza.consultazione import scheda_visibile

    from .fattispecie import REGOLE

    regole = [r for r in (scheda_visibile(ident) or {}).get("regole") or () if any(r == x[0] for x in REGOLE)]
    return regole[0] if len(regole) == 1 else None


def regola_chiesta(domanda: str) -> str | None:
    """La regola che risponde: lo strumento dell'istituto, se è uno solo; poi l'istituto; poi il reato del codice penale."""
    ident = istituto_chiesto(domanda)
    if ident and (strumento := _regola_dello_strumento(ident)):
        return strumento
    if ident and scheda(PREFISSO + ident, _radici_chieste(domanda), _sezioni_chieste(domanda)):
        return PREFISSO + ident
    articolo = articolo_chiesto(domanda)
    return ARTICOLO + articolo if articolo else None


def regola_harness(regola: str, domanda: str):
    """La regola «ist_…» o «art_…» nel formato del catalogo degli strumenti."""
    if not regola.startswith((PREFISSO, ARTICOLO)):
        return None
    s = scheda(regola, _radici_chieste(domanda) or frozenset(), _sezioni_chieste(domanda))
    return s.regola_harness() if s else None


def nome(regola: str) -> str:
    """Il nome da mostrare per una regola «ist_…» o «art_…»; vuoto se non è una di queste."""
    if regola.startswith(PREFISSO):
        from lex.conoscenza.consultazione import scheda_visibile

        return _pulito(str((scheda_visibile(regola.removeprefix(PREFISSO)) or {}).get("titolo") or ""))
    if regola.startswith(ARTICOLO):
        from .norme import NORME

        return NORME[regola.removeprefix(ARTICOLO)].rubrica
    return ""
