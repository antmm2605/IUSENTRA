"""Testo giuridico scritto → testo da dare alla sintesi vocale, letto come lo leggerebbe un avvocato.

Funzione pubblica: ``pronuncia(testo, per_esteso=False)``.

«art. 2051 c.c.» → «articolo duemilacinquantuno del codice civile»; «473-bis.30» → «quattrocentosettantatré bis
punto trenta»; «d.lgs. 30 marzo 2001, n. 165» → «decreto legislativo trenta marzo duemilauno, numero
centosessantacinque»; «Cass. civ., sez. III, ord. n. 1234/2024» → «Cassazione civile, sezione terza, ordinanza
numero milleduecentotrentaquattro del duemilaventiquattro». Sigle, fonti, organi, abbreviazioni e latinismi stanno
nel dizionario dichiarato (``dizionario.json``): qui ci sono solo le regole di lettura (numeri, date, importi,
estremi, grammatica dell'articolo). La funzione è idempotente: applicata due volte dà lo stesso testo.

Codici fiscali, partite IVA, IBAN, targhe ed ECLI non si leggono lettera per lettera: a voce si dice che sono
riportati per iscritto, salvo ``per_esteso=True`` (richiesta esplicita, vedi ``chiede_lettura_per_esteso``).
"""
from __future__ import annotations

import re
from functools import lru_cache

from lex.voce_giuridica import dizionario
from lex.voce_giuridica.numerali import leggi_intervalli, leggi_quote, leggi_romani
from lex.voce_giuridica.numeri import MASSIMO, ROMANI, cifre, in_lettere, ordinale
from lex.voce_giuridica.parti import leggi_parti, leggi_sigle_puntate, nomi_in_maiuscolo

MESI = "gennaio febbraio marzo aprile maggio giugno luglio agosto settembre ottobre novembre dicembre".split()
_ROMANO = "XVIII|XVII|XIII|VIII|XVI|XIV|XIX|XII|VII|III|XV|XX|XI|IX|IV|VI|II|X|V|I"
_IMPORTO = r"(\d{1,3}(?:\.\d{3})+|\d+)(?:,(\d{1,2}))?"
_CF = r"[A-Z]{6}\d{2}[A-EHLMPRST]\d{2}[A-Z]\d{3}[A-Z]"
# «\s*(?::\s*)?» e non «\s*:?\s*»: due spazi ripetibili accostati rallentavano in modo quadratico (CodeQL 21/12/2026).
_CODICE_FISCALE = re.compile(r"(?:(?i:c\.?\s?f\.?|codice fiscale|cod\. fisc\.)\s*(?::\s*)?)?\b(" + _CF + r")\b")
_PARTITA_IVA = re.compile(r"(?i:p\.?\s?iva|partita iva|p\.i\.)\s*(?::\s*)?((?:IT)?\d{11})\b")
_IBAN = re.compile(r"(?:(?i:iban)\s*(?::\s*)?)?\b(IT\s?\d{2}\s?[A-Z]\s?(?:\d\s?){10}(?:[0-9A-Z]\s?){11}[0-9A-Z])\b")
_TARGA = re.compile(r"\b(?i:(targa|targat[oaie]))\s*(?::\s*)?([A-Z]{2}\s?\d{3}\s?[A-Z]{2})\b")
_ECLI = re.compile(r"\bECLI:[A-Z]{2}:[A-Z0-9]+:\d{4}:[A-Z0-9.]+")
_UUID = re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b|\b[0-9a-f]{32,64}\b")
_LINK = re.compile(r"(?:https?://|www\.)\S+")
# Indirizzo email: si parte da ogni «@» e la parte locale si cerca all'indietro a mano; l'espressione unica
# «\b[a-zA-Z0-9._%+-]+@…» era quadratica su lunghe serie senza «@» (CodeQL 21/12/2026).
_EMAIL_LOCALE = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._%+-")
_EMAIL_DOMINIO = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-")
_TELEFONO = re.compile(r"(?<![\d/.,])(?:\+39\s?)?(?:0\d{1,3}|3\d{2})[\s.-]?\d{3,4}[\s.-]?\d{3,4}(?![\d/]|[.,]\d)")
_RICHIESTA_PER_ESTESO = re.compile(
    r"lettera per lettera|cifra per cifra|compita|dett(?:ami|i|are|amelo|amela)|scandisc|per esteso|"
    r"(?:qual ?e|quale e|dimmi|mi dica|mi dici|leggi|leggimi|mi legga|ripet\w+)\b.{0,30}\b(?:codice fiscale|iban|targa|partita iva)")


def chiede_lettura_per_esteso(domanda: str) -> bool:
    """La domanda chiede espressamente un codice («qual è l'IBAN di Rossi?», «me lo detti lettera per lettera»)."""
    piano = (domanda or "").lower().replace("è", "e").replace("’", " ").replace("'", " ")
    return bool(_RICHIESTA_PER_ESTESO.search(piano))


def lettera_per_lettera(codice: str) -> str:
    """«AB123CD» → «a bi, uno due tre, ci di»: lettere col loro nome, cifre una alla volta, pausa a ogni cambio."""
    nomi = dizionario.lettere()
    gruppi: list[list[str]] = []
    precedente = None
    for carattere in codice:
        if not carattere.isalnum():
            continue
        tipo = carattere.isdigit()
        if tipo != precedente or len(gruppi[-1]) >= 4:
            gruppi.append([])
        precedente = tipo
        gruppi[-1].append(cifre(carattere) if tipo else nomi.get(carattere.lower(), carattere))
    return ", ".join(" ".join(g) for g in gruppi)


def codici_riservati(testo: str, per_esteso: bool = False) -> str:
    """Codici fiscali, partite IVA, IBAN e targhe: «riportato per iscritto», oppure lettera per lettera se richiesto.

    Pubblica perché chi conosce la domanda dell'avvocato (colloquio, chiamata) può sciogliere i codici prima della
    sintesi: ``codici_riservati(risposta, per_esteso=chiede_lettura_per_esteso(domanda))``.
    """
    frasi = dizionario.non_letti()

    def codice(nome: str, etichetta: str):
        def sostituto(m: re.Match) -> str:
            if per_esteso:
                return f"{etichetta} {lettera_per_lettera(m[m.lastindex])}"
            return frasi[nome]
        return sostituto

    def targa(m: re.Match) -> str:
        if per_esteso:
            return f"{m[1]} {lettera_per_lettera(m[2])}"
        return frasi["targa"] if m[1].lower() == "targa" else "con " + frasi["targa"]

    testo = _IBAN.sub(codice("iban", "IBAN"), testo)
    testo = _CODICE_FISCALE.sub(codice("codice_fiscale", "codice fiscale"), testo)
    testo = _PARTITA_IVA.sub(codice("partita_iva", "partita IVA"), testo)
    return _TARGA.sub(targa, testo)


def _recapiti_e_identificativi(testo: str) -> str:
    """ECLI, collegamenti e identificativi tecnici non si leggono; gli indirizzi si dicono «chiocciola» e «punto»."""
    frasi = dizionario.non_letti()
    testo = _ECLI.sub(frasi["ecli"], testo)
    testo = _LINK.sub(frasi["link"], testo)
    testo = _UUID.sub(frasi["identificativo"], testo)
    return sostituisci_email(testo, _email_detta)


def _di_parola(carattere: str) -> bool:
    return carattere.isalnum() or carattere == "_"


def _email_detta(indirizzo) -> str:
    indirizzo = indirizzo[0]
    return (indirizzo.replace("@", " chiocciola ").replace(".", " punto ").replace("-", " trattino ")
            .replace("_", " trattino basso "))


def _fine_dominio(testo: str, inizio: int) -> int:
    """Fine del dominio come «[a-zA-Z0-9.-]+\\.[a-zA-Z]{2,}\\b» dal punto ``inizio`` (0 se non c'è), in tempo lineare.

    Il dominio finisce dopo una serie di almeno due lettere preceduta da un punto (non in prima posizione)
    e seguita da un confine di parola; vale la fine più lontana, come nell'espressione golosa.
    """
    fine = inizio
    while fine < len(testo) and testo[fine] in _EMAIL_DOMINIO:
        fine += 1
    migliore, lettere = 0, 0
    for k in range(inizio, fine):
        lettere = lettere + 1 if testo[k].isascii() and testo[k].isalpha() else 0
        dopo = testo[k + 1] if k + 1 < len(testo) else ""
        confine = not dopo or not _di_parola(dopo)
        partenza = k - lettere  # posizione del punto prima delle lettere
        if lettere >= 2 and confine and partenza > inizio and testo[partenza] == ".":
            migliore = k + 1
    return migliore


def sostituisci_email(testo: str, sostituto) -> str:
    """Come ``re.sub(r"\\b[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\\.[a-zA-Z]{2,}\\b", sostituto, testo)``, in tempo lineare.

    ``sostituto`` riceve un oggetto con l'indirizzo in ``[0]`` (come una corrispondenza).
    """
    parti: list[str] = []
    pos = 0
    for chiocciola in re.finditer("@", testo):
        at = chiocciola.start()
        if at < pos:
            continue
        inizio = at
        while inizio > pos and testo[inizio - 1] in _EMAIL_LOCALE:
            inizio -= 1
        # Come «\b»: la parte locale comincia dove cambia fra carattere di parola e non di parola.
        while inizio < at and (inizio > 0 and _di_parola(testo[inizio - 1])) == _di_parola(testo[inizio]):
            inizio += 1
        fine_dominio = _fine_dominio(testo, at + 1)
        if inizio == at or not fine_dominio:
            continue
        parti += [testo[pos:inizio], sostituto((testo[inizio:fine_dominio],))]
        pos = fine_dominio
    parti.append(testo[pos:])
    return "".join(parti)


_CITAZIONE = re.compile(r"^(artt?\.)\s+([^\s,;]+(?:,\s*(?:co\.|comma|commi|c\.)\s*[\w-]+)?)\s+(\S.*)$")


def _raggruppa_citazioni(testo: str) -> str:
    """«(art. 325 c.p.c.; art. 326 c.p.c.; art. 327 c.p.c.)» → «(artt. 325, 326 e 327 c.p.c.)»: a voce la fonte si dice una volta."""
    def gruppo(m: re.Match) -> str:
        parti = [p.strip() for p in m[1].split(";")]
        letti = [_CITAZIONE.match(p) for p in parti]
        if len(parti) < 2 or not all(letti) or any(c[1].lower() != "art." for c in letti):
            return m[0]
        uscita: list[tuple[str, list[str]]] = []
        for c in letti:
            if uscita and uscita[-1][0] == c[3]:
                uscita[-1][1].append(c[2])
            else:
                uscita.append((c[3], [c[2]]))
        detti = []
        for fonte, numeri in uscita:
            elenco = numeri[0] if len(numeri) == 1 else ", ".join(numeri[:-1]) + " e " + numeri[-1]
            detti.append(f"{'art.' if len(numeri) == 1 else 'artt.'} {elenco} {fonte}")
        return "(" + "; ".join(detti) + ")"

    testo = re.sub(r"\(([^()]{8,400})\)", gruppo, testo)
    # La citazione messa dopo il punto («… pubblicazione. (art. 327 c.p.c.)») a voce appartiene alla frase che chiude.
    return re.sub(r"(?<!\.[A-Za-z])([.!?])\s*\(((?:artt?\.|cfr\.|v\.|Cass\.|Corte |Cons\. |[dlr]\.)(?:[^()]|\([^()]*\))*)\)\s*\.?",
                  r" (\2)\1", testo)


@lru_cache(maxsize=1)
def _regole_latine() -> tuple[tuple[dict, re.Pattern[str]], ...]:
    """Una regola per locuzione; «juris» e «judicata» valgono come «iuris» e «iudicata»."""
    def forma(scritto: str) -> str:
        return re.sub(r"(?<![a-z])iu", "[ij]u", re.escape(scritto).replace(r"\ ", r"\s+"))
    return tuple((voce, re.compile(r"(?<![\wÀ-ÿ])" + forma(voce["scritto"]) + r"(?![\wÀ-ÿ])", re.IGNORECASE))
                 for voce in dizionario.latino())


def _latino(testo: str) -> str:
    for voce, regola in _regole_latine():
        testo = regola.sub(lambda m, d=voce["detto"]: d[:1].upper() + d[1:] if m[0][:1].isupper() else d, testo)
    return testo


_INIZIO_DI_FRASE = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZ" + "".join(chr(c) for c in range(ord("À"), ord("Ý") + 1)) + "«“\"")


def _spazi_prima(testo: str, posizione: int) -> int:
    """Indice del primo spazio della serie che finisce in ``posizione`` (scansione all'indietro, lineare)."""
    while posizione > 0 and testo[posizione - 1].isspace():
        posizione -= 1
    return posizione


def _spazi_dopo(testo: str, posizione: int) -> int:
    while posizione < len(testo) and testo[posizione].isspace():
        posizione += 1
    return posizione


def _chiude_la_frase(testo: str, fine: int) -> bool:
    """Dopo la sigla finisce il testo o, dopo almeno uno spazio, inizia una frase nuova."""
    dopo = _spazi_dopo(testo, fine)
    return dopo == len(testo) or (dopo > fine and testo[dopo] in _INIZIO_DI_FRASE)


def _inizio_di_frase(testo: str, inizio: int) -> bool:
    """Prima della sigla c'è l'inizio del testo o un punto fermo seguito da spazi."""
    if inizio == 0:
        return True
    prima = _spazi_prima(testo, inizio)
    return 0 < prima < inizio and testo[prima - 1] in ".!?"


def _con_spazi_attorno(testo: str, segno: str, sostituto, *, spazi_prima: int = 0, spazi_dopo: int | None = 0,
                       seguito: str = "") -> str:
    """Come ``re.sub(r"\\s*SEGNO\\s*", ...)`` ma in tempo lineare (CodeQL, 21/12/2026).

    Il segno si cerca da solo; gli spazi intorno si aggiungono con una scansione a mano.
    ``spazi_prima``/``spazi_dopo``: quanti spazi servono almeno (``spazi_dopo=None``: quelli dopo restano);
    ``seguito``: caratteri che devono venire dopo gli spazi finali (come un lookahead).
    """
    parti: list[str] = []
    pos = 0
    for m in re.finditer(segno, testo):
        if m.start() < pos:
            continue
        inizio = max(_spazi_prima(testo, m.start()), pos)
        fine = m.end() if spazi_dopo is None else _spazi_dopo(testo, m.end())
        if m.start() - inizio < spazi_prima or (spazi_dopo and fine - m.end() < spazi_dopo):
            continue
        if seguito and (fine >= len(testo) or testo[fine] not in seguito):
            continue
        parti += [testo[pos:inizio], sostituto(m) if callable(sostituto) else sostituto]
        pos = fine
    parti.append(testo[pos:])
    return "".join(parti)


def _sigle(testo: str) -> str:
    """Sigle, fonti, organi, abbreviazioni e titoli dal dizionario; il punto di fine frase resta dopo un codice."""
    for regola, voce in dizionario.regole_scritte():
        def sostituto(m: re.Match, voce=voce) -> str:
            detto = voce.detto
            if m[0][:1].isupper() and _inizio_di_frase(m.string, m.start()):
                detto = detto[:1].upper() + detto[1:]
            chiude = m[0].endswith(".") and voce.fine_frase and _chiude_la_frase(m.string, m.end())
            attaccata = m.string[m.end():m.end() + 1].isalnum()  # «D.L.n.18» si scrive anche senza spazi
            return detto + ("." if chiude else " " if attaccata else "")
        testo = regola.sub(sostituto, testo)
    testo = re.sub(r"\b[Tt]rib\.\s+(?:di\s+)?(?=[A-ZÀ-Ý])", "Tribunale di ", testo)
    testo = re.sub(r"\bApp\.\s+(?:di\s+)?(?=[A-ZÀ-Ý])", "Corte d’appello di ", testo)
    testo = re.sub(r"\b([Gg]iudice di pace)\s+(?=[A-ZÀ-Ý][a-zà-ù])", r"\1 di ", testo)
    testo = re.sub(r"(?<![\w.])v\.\s+(?=(?:articol[oi]|anche|Cass|sub|supra|infra|sent|retro|pagin[ae]|document[oi]|allegat[oi])\b)", "vedi ", testo)
    testo = re.sub(r"(?<=\w) (?:c\.|vs\.?) (?=[A-ZÀ-Ý])(?![IVX]+\b(?!\.))", " contro ", testo)
    # Dopo la forma sociale detta a lettere serve una pausa: «esse erre elle contro» si sentiva «le contro».
    testo = re.sub(r"\b(esse (?:erre elle|pi a|enne ci|a esse)) contro\b", r"\1, contro", testo)
    testo = re.sub(r"(?<=[,\d]\s)c\.\s*(?=\d|[IVX]+\b)", "comma ", testo)
    return re.sub(r"\be e (successive|seguenti)\b", r"e \1", testo)


def _sezioni(testo: str) -> str:
    nomi = dizionario.sezioni()
    chiavi = "|".join(re.escape(k) for k in sorted(nomi, key=len, reverse=True))

    def numero(valore: str) -> int:
        return ROMANI[valore] if valore in ROMANI else int(valore)

    def sezione(m: re.Match) -> str:
        if m[3]:
            detto = "sezione " + nomi[m[3]]
        else:
            detto = "sezione " + ordinale(numero(m[1]), femminile=True)
            if m[2]:
                detto += ", sottosezione " + ordinale(numero(m[2]), femminile=True)
        if m[4]:
            detto += " " + nomi[m[4].lower()]
        return ("S" if m[0][:2] == "Se" and m.start() == 0 else "s") + detto[1:]

    regola = re.compile(r"\b(?:[Ss]ez|SEZ)(?:\.|ione)\s*(?:(" + _ROMANO + r"|\d{1,2})\b(?:\s*[-–]\s*(" + _ROMANO + r"|\d))?|("
                        + chiavi + r")(?![\w]))(?:\s*(civ\.|pen\.))?")
    testo = regola.sub(sezione, testo)
    return re.sub(r"\b([Tt]itolo|[Ll]ibro|[Cc]apo)\s+(" + _ROMANO + r")\b", lambda m: f"{m[1]} {ordinale(ROMANI[m[2]])}", testo)


def _articoli(testo: str) -> str:
    """Suffissi («473-bis.30»), lettere («lett. a)») e preposizione fra articolo e fonte."""
    suffissi = dizionario.suffissi()
    alternative = "|".join(sorted(suffissi, key=len, reverse=True))
    # Il numero si cerca da solo e il suffisso si prova subito dopo: «(\d+)\s*[-–]?\s*(bis…)» era quadratico.
    dopo_numero = re.compile(r"(?:[-–]\s*)?(" + alternative + r")\b(?:\s*\.\s*(\d+))?", re.IGNORECASE)
    parti, pos = [], 0
    for numero in re.finditer(r"\d+", testo):
        m = dopo_numero.match(testo, _spazi_dopo(testo, numero.end()))
        if m:
            parti += [testo[pos:numero.start()], f"{numero[0]} {suffissi[m[1].lower()]}" + (f" punto {m[2]}" if m[2] else "")]
            pos = m.end()
    testo = "".join(parti) + testo[pos:]
    testo = re.sub(r"(?<=[\wÀ-ÿ])-(" + alternative + r")\b", lambda m: " " + suffissi[m[1].lower()], testo, flags=re.IGNORECASE)
    nomi = dizionario.lettere()
    testo = re.sub(r"\b((?i:le|alle|delle|nelle|dalle|sulle)) lettera\b", r"\1 lettere", testo)
    testo = re.sub(r"\b(lettera|lettere)\s+([a-z])\)?(?![\wÀ-ÿ])", lambda m: f"{m[1]} {nomi[m[2]]}", testo)
    testo = re.sub(r"(?<=\be )([a-z])\)(?![\wÀ-ÿ])", lambda m: nomi[m[1]], testo)
    preposizioni = dizionario.preposizioni()
    detti = "|".join(re.escape(s) for s in sorted(set(suffissi.values()), key=len, reverse=True))
    elemento = (r"(?:\d+(?:\.\d+)?|" + detti + r"|punto|comma|commi|lettera|lettere|numero|numeri|seguenti|ed?|o|primo|secondo|"
                r"terzo|quarto|quinto|ultimo|capoverso|[a-z]{1,2}|doppia vu|i lunga|effe|acca|cappa|elle|emme|enne|erre|"
                r"esse|ics|ipsilon|zeta)")
    fonti = "|".join(preposizioni)
    citazione = re.compile(r"(\b[Aa]rticol[oi]\s+" + elemento + r"(?:[\s,]+" + elemento + r")*?)[\s,]+(" + fonti + r")\b")
    return citazione.sub(lambda m: f"{m[1]} {preposizioni[m[2]]} {m[2]}", testo)


def _data(giorno: str, mese: str, anno: str, originale: str) -> str:
    g, m = int(giorno), int(mese)
    if not (1 <= g <= 31 and 1 <= m <= 12):
        return originale
    return f"{'primo' if g == 1 else g} {MESI[m - 1]} {anno}"


def _intervalli(testo: str) -> str:
    """«1-31 agosto» → «dal primo al trentuno agosto»; «3-5 anni» → «da 3 a 5 anni»."""
    mesi = "|".join(MESI)
    testo = re.sub(r"(?<![\w/.,-])(\d{1,2})[°º]?\s?[-–]\s?(\d{1,2})\s+(?=(?:" + mesi + r")\b)",
                   lambda m: f"dal {'primo' if m[1] == '1' else m[1]} al {m[2]} ", testo)
    return re.sub(r"(?:\bda\s+)?(?<![\w/.,-])(\d{1,4})\s?[-–]\s?(\d{1,4})\s+(?=(?:giorni|mesi|anni|ore|euro|punti|settimane)\b)", r"da \1 a \2 ", testo)


def _date_e_ore(testo: str) -> str:
    testo = _intervalli(testo)
    testo = re.sub(r"\b(?:alle )?h\.?\s?(?=\d{1,2}(?:[.,:]\d\d)?(?![\d/]))", lambda m: "alle ore " if m[0][0] == "a" else "ore ", testo)
    testo = re.sub(r"(?<![\d/])(\d{1,2})[/.-](\d{1,2})[/.-]((?:19|20)\d\d)(?![\d/])", lambda m: _data(m[1], m[2], m[3], m[0]), testo)
    testo = re.sub(r"(?<![\d/])(\d{1,2})/(\d{1,2})/(\d\d)(?![\d/])", lambda m: _data(m[1], m[2], str(_anno_breve(m[3])), m[0]), testo)
    # Anno scolastico, accademico o giudiziario: «2025/26».
    testo = re.sub(r"\b(20\d\d)/(\d\d)(?![\d/])", lambda m: f"{m[1]} {m[2]}" if (int(m[1]) + 1) % 100 == int(m[2]) else m[0], testo)
    testo = re.sub(r"\b1[°º]\s+(?=(?:" + "|".join(MESI) + r")\b)", "primo ", testo)
    testo = re.sub(r"\b(\d{1,2})([°ºª])", lambda m: ordinale(int(m[1]), femminile=m[2] == "ª"), testo)

    def ora(hh: str, mm: str) -> str:
        return hh.lstrip("0") or "zero" if mm == "00" else f"{hh.lstrip('0') or 'zero'} e {int(mm)}"

    testo = re.sub(r"(?<![\d:,.])([01]?\d|2[0-3]):([0-5]\d)(?![\d:])", lambda m: ora(m[1], m[2]), testo)
    return re.sub(r"\b((?i:ore|alle|h\.?))\s+([01]?\d|2[0-3])[.,]([0-5]\d)(?![\d.])", lambda m: f"{m[1]} {ora(m[2], m[3])}", testo)


def _intero(testo: str) -> int:
    cifre_intere = testo.replace(".", "")
    # Oltre le 13 cifre il numero non si pronuncia (MASSIMO) e int() rifiuta i testi lunghissimi.
    return MASSIMO + 1 if len(cifre_intere.lstrip("0")) > 13 else int(cifre_intere)


def _euro(m: re.Match) -> str:
    interi, cent = _intero(m[1]), (m[2] or "")
    cent = int(cent.ljust(2, "0")) if cent else 0
    if interi > MASSIMO:
        return m[0]
    if interi == 0 and cent:
        return "un centesimo" if cent == 1 else f"{in_lettere(cent)} centesimi"
    if interi == 1:
        detto = "un euro"
    elif interi >= 1_000_000 and interi % 1_000_000 == 0:
        detto = f"{in_lettere(interi)} di euro"
    else:
        detto = f"{in_lettere(interi)} euro"
    if cent:
        detto += " e un centesimo" if cent == 1 else f" e {in_lettere(cent)} centesimi"
    return detto


# Numeri: ogni serie di cifre, punti e virgole si prende intera una volta sola e si decide guardando
# che cosa contiene e che cosa la segue. Le espressioni con «(?<![\d.,])» erano quadratiche (CodeQL 21/12/2026).
_SERIE_NUMERICA = re.compile(r"[\d.,]+")


def _decimale_con_migliaia(serie: str) -> tuple[str, str] | None:
    """«1.234,5» o «12,5» → (parte intera, decimali); come «(\\d{1,3}(?:\\.\\d{3})+|\\d+),(\\d+)» ma senza espressione."""
    interi, virgola, decimali = serie.partition(",")
    if not virgola or not decimali.isdigit() or not decimali.isascii():
        return None
    gruppi = interi.split(".")
    if len(gruppi) == 1:
        return (interi, decimali) if interi.isdigit() and interi.isascii() else None
    primo_ok = 1 <= len(gruppi[0]) <= 3 and gruppi[0].isdigit()
    resto_ok = all(len(gruppo) == 3 and gruppo.isdigit() for gruppo in gruppi[1:])
    return (interi, decimali) if primo_ok and resto_ok and interi.isascii() else None
_SOLO_CIFRE = re.compile(r"\d+")


def _per_numeri(testo: str, trasforma) -> str:
    """``trasforma(testo, serie)`` rende ``(detto, fine)`` per sostituire la serie fino a ``fine``, o None."""
    parti: list[str] = []
    pos = 0
    for serie in _SERIE_NUMERICA.finditer(testo):
        esito = trasforma(testo, serie)
        if esito is not None:
            parti += [testo[pos:serie.start()], esito[0]]
            pos = esito[1]
    parti.append(testo[pos:])
    return "".join(parti)


def _con_segno(testo: str, serie: re.Match, segno: str, parole: str):
    """«12,5 %» e «12%»: la serie intera è il numero e il segno segue subito o dopo un solo spazio."""
    fine = serie.end()
    if fine < len(testo) and testo[fine].isspace() and testo.startswith(segno, fine + 1):
        fine += 1  # «\s?»: al più un solo spazio fra il numero e il segno
    if not testo.startswith(segno, fine):
        return None
    if decimale := _decimale_con_migliaia(serie[0]):
        return _decimale(decimale[0], decimale[1]) + parole, fine + len(segno)
    if _SOLO_CIFRE.fullmatch(serie[0]):
        return _numero_detto(serie[0]) + parole, fine + len(segno)
    return None


def _cifre_iniziali(serie: str) -> int:
    fine = 0
    while fine < len(serie) and serie[fine].isdigit():
        fine += 1
    return fine


def _decimale_con_virgola(_testo: str, serie: re.Match):
    """«12,5» → «dodici virgola cinque», se dopo i decimali non viene un altro segno seguito da cifra."""
    testo = serie[0]
    interi = _cifre_iniziali(testo)
    if not interi or interi >= len(testo) or testo[interi] != ",":
        return None
    decimali = interi + 1 + _cifre_iniziali(testo[interi + 1:])
    if decimali == interi + 1 or (decimali + 1 < len(testo) and testo[decimali] in ".," and testo[decimali + 1].isdigit()):
        return None
    return _decimale(testo[:interi], testo[interi + 1:decimali]) + testo[decimali:], serie.end()


def _decimale_con_punto(_testo: str, serie: re.Match):
    """«3.5» → «3 punto 5»: una o due cifre dopo il punto e nessun altro punto subito dopo."""
    testo = serie[0]
    interi = _cifre_iniziali(testo)
    if not interi or interi >= len(testo) or testo[interi] != ".":
        return None
    decimali = interi + 1 + _cifre_iniziali(testo[interi + 1:])
    if not 1 <= decimali - interi - 1 <= 2 or (decimali < len(testo) and testo[decimali] == "."):
        return None
    return f"{testo[:interi]} punto {testo[interi + 1:decimali]}" + testo[decimali:], serie.end()


def _numero_detto(numero: str) -> str:
    return in_lettere(numero) if _intero(numero) <= MASSIMO else cifre(numero)


def _decimale(interi: str, decimali: str) -> str:
    parte = cifre(decimali) if decimali.startswith("0") or _intero(decimali) > MASSIMO else in_lettere(decimali)
    intero = _intero(interi)
    return f"{in_lettere(intero) if intero <= MASSIMO else cifre(interi.replace('.', ''))} virgola {parte}"


def _importi_e_tassi(testo: str) -> str:
    testo = re.sub(r"(?:€|\b(?i:euro|eur))\s?" + _IMPORTO + r"(?![\d/])", _euro, testo)
    testo = re.sub(r"(?<![\d/.,])" + _IMPORTO + r"\s?(?:€|(?i:euro|eur)\b)", _euro, testo)
    testo = testo.replace("€", " euro ")
    testo = _per_numeri(testo, lambda t, n: _con_segno(t, n, "%", " per cento"))
    testo = _per_numeri(testo, lambda t, n: _con_segno(t, n, "‰", " per mille"))
    testo = re.sub(r"\s?\+\s?(?=\d|[a-zà-ù])", " più ", testo)
    testo = re.sub(r"(?<=\d)\s?(?:GG|gg)\b\.?", " giorni", testo)
    testo = re.sub(r"(?<![\d.,/])1\s+(?=(?:giorno|mese|anno|milione|miliardo|termine|appuntamento)\b)", "un ", testo)
    # Davanti a vocale il femminile si elide, come al telefono: «un'udienza», non «una udienza» (prova a voce del
    # 25/12/2026).
    testo = re.sub(r"(?<![\d.,/])1\s+(?=udienza\b)", "un'", testo)
    return re.sub(r"(?<![\d.,/])1\s+(?=(?:settimana|volta|scadenza|copia|sola)\b)", "una ", testo)


def _anno_breve(aa: str) -> int:
    return (2000 if int(aa) <= 30 else 1900) + int(aa)


def _estremi(testo: str) -> str:
    """Numero e anno degli atti: «165/2001» → «numero 165 del 2001»; regolamenti e direttive europee; cause CGUE."""
    testo = re.sub(r"\b(?:(caus[ae])\s+)?C[-‑–]\s?(\d{1,4})/(\d{2})\b",
                   lambda m: f"{m[1] or 'causa'} ci {m[2]} barra {m[3]}", testo)
    europee = r"((?:[Rr]egolament[oi]|[Dd]irettiv[ae])(?: dell[’']Unione europea| della Comunità europea| delegato| di esecuzione)?)"
    testo = re.sub(europee + r"\s+(?:\((?:UE|CE|CEE)\)\s*)?(?:numero\s+)?((?:19|20)\d\d)/(\d{1,4})(?:/(?:UE|CE|CEE|Euratom))?(?![\d/])",
                   r"\1 numero \3 del \2", testo)
    testo = re.sub(europee + r"\s+(?:numero\s+)?(\d{2})/(\d{1,4})/(?:UE|CE|CEE)\b",
                   lambda m: f"{m[1]} numero {m[3]} del {_anno_breve(m[2])}", testo)

    def numero_anno(m: re.Match) -> str:
        if 1900 <= int(m[2]) <= 2099 and int(m[3]) - int(m[2]) == 1:
            return f"{m[1]}{m[2]} {m[3]}"
        prima = m.string[:m.start(2)].rstrip().lower()
        return f"{m[1]}{m[2]} del {m[3]}" if prima.endswith(("numero", "numeri")) else f"{m[1]}numero {m[2]} del {m[3]}"

    testo = re.sub(r"(^|[^\d/])(\d{1,7})\s?/\s?((?:19|20)\d\d)(?![\d/])", numero_anno, testo)
    con_fonte = r"((?:decreto(?: [a-zA-Z]+){0,7}|legge(?: [a-z]+)?|regio decreto|circolare|[Rr]egistro generale(?: [a-z]+){0,7}|numero)\s+)"
    testo = re.sub(con_fonte + r"(?:numero\s+)?(\d{1,6})/(\d{2})(?![\d/])",
                   lambda m: f"{m[1] if m[1].strip() == 'numero' else m[1] + 'numero '}{m[2]} del {_anno_breve(m[3])}", testo)
    # Quel che resta («interno 12/4») sono due numeri separati da una barra, non un'alternativa.
    testo = re.sub(r"(?<=\d)\s?/\s?(?=\d)", " barra ", testo)
    return re.sub(r"\bnumero numero\b", "numero", testo)


def _numeri(testo: str) -> str:
    """Ogni numero rimasto detto per intero; le sequenze troppo lunghe una cifra alla volta."""
    testo = re.sub(r"(?<![\d.,])(\d{1,3}(?:\.\d{3})+)(?![\d])", lambda m: m[1].replace(".", ""), testo)
    testo = _per_numeri(testo, _decimale_con_virgola)
    testo = _per_numeri(testo, _decimale_con_punto)

    def numero(m: re.Match) -> str:
        valore = m[0]
        if len(valore) > 8 or (len(valore) > 1 and valore.startswith("0")):
            return cifre(valore)
        return in_lettere(valore)

    return re.sub(r"\d+", numero, testo)


def _segni_e_pause(testo: str) -> str:
    """Simboli che la voce leggerebbe male e punteggiatura che dà le pause naturali fra le frasi."""
    testo = re.sub(r"[*_#|`~<>\[\]{}]|^[^\S\n]*[-•·▪◦]\s+", " ", testo, flags=re.MULTILINE)
    testo = re.sub(r"[«»“”\"]", "", testo)
    testo = _con_spazi_attorno(testo, r"→|=>|->|➜", ", ")
    testo = re.sub(r"\s+", lambda m: ". " if "\n" in m[0] else m[0], testo)
    testo = _con_spazi_attorno(testo, r"[-–—]", ", ", spazi_prima=1, spazi_dopo=1)
    testo = _con_spazi_attorno(testo, r"\(", ", ")
    testo = _con_spazi_attorno(testo, r"\)", "", seguito=".,;:!?")
    testo = _con_spazi_attorno(testo, r"\)", ", ")
    testo = re.sub(r"\be/o\b", "e o", testo)
    testo = re.sub(r"(?<=[a-zà-ù])/(?=[a-zà-ù])", " o ", testo)
    testo = _con_spazi_attorno(testo, r"/", " barra ")
    testo = testo.replace("&", " e ").replace("…", ".").replace("=", " uguale a ").replace("°", "").replace("º", "")
    testo = nomi_in_maiuscolo(testo)
    testo = _con_spazi_attorno(testo, r"[.,;:!?]", lambda m: m[0], spazi_prima=1, spazi_dopo=None)
    testo = re.sub(r"([.,;:!?])(?=[^\s.,;:!?’'])", r"\1 ", testo)
    # Corrispondenze che non possono fallire (parte finale facoltativa): nessun ritorno indietro.
    testo = re.sub(r"[,;:]+\s*[.!?]?", lambda m: m[0][-1] if m[0][-1] in ".!?" else m[0], testo)
    testo = re.sub(r"([.!?])(?:\s*[.,;:])*", r"\1", testo)
    testo = re.sub(r",(?:\s*,)+", ",", testo)
    testo = re.sub(r"^[\s,;:.]+", "", testo)
    if testo.rstrip()[-1:] in {",", ";", ":"} and testo.rstrip():
        testo = testo.rstrip(" \t\n\r\f\v,;:") + "."
    return re.sub(r"\s{2,}", " ", testo).strip()


def pronuncia(testo: str, *, per_esteso: bool = False) -> str:
    """Testo pronto per la sintesi vocale: linguaggio giuridico sciolto e numeri detti per intero.

    ``per_esteso=True`` legge lettera per lettera codici fiscali, partite IVA, IBAN e targhe (solo su richiesta
    esplicita dell'avvocato); altrimenti a voce si dice che il dato è riportato per iscritto.
    """
    testo = (testo or "").replace(" ", " ").replace("'", "’") if False else (testo or "").replace(" ", " ")
    if not testo.strip():
        return ""
    testo = _recapiti_e_identificativi(codici_riservati(testo, per_esteso))
    testo = _raggruppa_citazioni(testo)
    testo = leggi_parti(testo)
    testo = leggi_sigle_puntate(_sigle(testo))
    testo = leggi_intervalli(testo)
    testo = leggi_romani(_sezioni(testo))
    testo = _articoli(testo)
    testo = _latino(testo)
    testo = leggi_quote(_date_e_ore(testo))
    testo = _importi_e_tassi(testo)
    testo = _TELEFONO.sub(lambda m: cifre(m[0]), testo)
    testo = _estremi(testo)
    testo = _numeri(testo)
    return _segni_e_pause(testo)
