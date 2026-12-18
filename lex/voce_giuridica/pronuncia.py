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

from lex.voce_giuridica import dizionario
from lex.voce_giuridica.numeri import MASSIMO, ROMANI, cifre, in_lettere, ordinale

MESI = "gennaio febbraio marzo aprile maggio giugno luglio agosto settembre ottobre novembre dicembre".split()
_ROMANO = "XVIII|XVII|XIII|VIII|XVI|XIV|XIX|XII|VII|III|XV|XX|XI|IX|IV|VI|II|X|V|I"
_IMPORTO = r"(\d{1,3}(?:\.\d{3})+|\d+)(?:,(\d{1,2}))?"
_CF = r"[A-Z]{6}\d{2}[A-EHLMPRST]\d{2}[A-Z]\d{3}[A-Z]"
_CODICE_FISCALE = re.compile(r"(?:(?i:c\.?\s?f\.?|codice fiscale|cod\. fisc\.)\s*:?\s*)?\b(" + _CF + r")\b")
_PARTITA_IVA = re.compile(r"(?i:p\.?\s?iva|partita iva|p\.i\.)\s*:?\s*((?:IT)?\d{11})\b")
_IBAN = re.compile(r"(?:(?i:iban)\s*:?\s*)?\b(IT\s?\d{2}\s?[A-Z]\s?(?:\d\s?){10}(?:[0-9A-Z]\s?){11}[0-9A-Z])\b")
_TARGA = re.compile(r"\b(?i:(targa|targat[oaie]))\s*:?\s*([A-Z]{2}\s?\d{3}\s?[A-Z]{2})\b")
_ECLI = re.compile(r"\bECLI:[A-Z]{2}:[A-Z0-9]+:\d{4}:[A-Z0-9.]+")
_UUID = re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b|\b[0-9a-f]{32,64}\b")
_LINK = re.compile(r"(?:https?://|www\.)\S+")
_EMAIL = re.compile(r"\b[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}\b")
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
    return _EMAIL.sub(lambda m: m[0].replace("@", " chiocciola ").replace(".", " punto ").replace("-", " trattino ")
                      .replace("_", " trattino basso "), testo)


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


def _latino(testo: str) -> str:
    for voce in dizionario.latino():
        regola = re.compile(r"(?<![\wÀ-ÿ])" + re.escape(voce["scritto"]).replace(r"\ ", r"\s+") + r"(?![\wÀ-ÿ])", re.IGNORECASE)
        testo = regola.sub(lambda m, d=voce["detto"]: d[:1].upper() + d[1:] if m[0][:1].isupper() else d, testo)
    return testo


_FINE_FRASE = re.compile(r"\s+[A-ZÀ-Ý«“\"]|\s*$")


def _sigle(testo: str) -> str:
    """Sigle, fonti, organi, abbreviazioni e titoli dal dizionario; il punto di fine frase resta dopo un codice."""
    for regola, voce in dizionario.regole_scritte():
        def sostituto(m: re.Match, voce=voce) -> str:
            detto = voce.detto
            if m[0][:1].isupper() and re.search(r"(?:^|[.!?]\s+)$", m.string[:m.start()]):
                detto = detto[:1].upper() + detto[1:]
            chiude = m[0].endswith(".") and voce.fine_frase and _FINE_FRASE.match(m.string, m.end())
            return detto + ("." if chiude else "")
        testo = regola.sub(sostituto, testo)
    testo = re.sub(r"\b[Tt]rib\.\s+(?:di\s+)?(?=[A-ZÀ-Ý])", "Tribunale di ", testo)
    testo = re.sub(r"\bApp\.\s+(?:di\s+)?(?=[A-ZÀ-Ý])", "Corte d’appello di ", testo)
    testo = re.sub(r"\b([Gg]iudice di pace)\s+(?=[A-ZÀ-Ý][a-zà-ù])", r"\1 di ", testo)
    testo = re.sub(r"(?<![\w.])v\.\s+(?=(?:articol[oi]|anche|Cass|sub|supra|infra|sent|retro|pagin[ae]|document[oi]|allegat[oi])\b)", "vedi ", testo)
    testo = re.sub(r"(?<=\w) (?:c\.|vs\.?) (?=[A-ZÀ-Ý])", " contro ", testo)
    testo = re.sub(r"(?<=,\s)c\.\s*(?=\d)", "comma ", testo)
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
        return ("S" if m[0][0] == "S" and m.start() == 0 else "s") + detto[1:]

    regola = re.compile(r"\b[Ss]ez(?:\.|ione)\s*(?:(" + _ROMANO + r"|\d{1,2})\b(?:\s*[-–]\s*(" + _ROMANO + r"|\d))?|("
                        + chiavi + r")(?![\w]))(?:\s*(civ\.|pen\.))?")
    testo = regola.sub(sezione, testo)
    return re.sub(r"\b([Tt]itolo|[Ll]ibro|[Cc]apo)\s+(" + _ROMANO + r")\b", lambda m: f"{m[1]} {ordinale(ROMANI[m[2]])}", testo)


def _articoli(testo: str) -> str:
    """Suffissi («473-bis.30»), lettere («lett. a)») e preposizione fra articolo e fonte."""
    suffissi = dizionario.suffissi()
    alternative = "|".join(sorted(suffissi, key=len, reverse=True))
    testo = re.sub(r"(\d+)\s*[-–]?\s*(" + alternative + r")\b(?:\s*\.\s*(\d+))?",
                   lambda m: f"{m[1]} {suffissi[m[2].lower()]}" + (f" punto {m[3]}" if m[3] else ""), testo, flags=re.IGNORECASE)
    testo = re.sub(r"(?<=[\wÀ-ÿ])-(" + alternative + r")\b", lambda m: " " + suffissi[m[1].lower()], testo, flags=re.IGNORECASE)
    nomi = dizionario.lettere()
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
    testo = re.sub(r"(?<![\d/])(\d{1,2})[/.-](\d{1,2})[/.-]((?:19|20)\d\d)(?![\d/])", lambda m: _data(m[1], m[2], m[3], m[0]), testo)
    testo = re.sub(r"\b1[°º]\s+(?=(?:" + "|".join(MESI) + r")\b)", "primo ", testo)
    testo = re.sub(r"\b(\d{1,2})([°ºª])", lambda m: ordinale(int(m[1]), femminile=m[2] == "ª"), testo)

    def ora(hh: str, mm: str) -> str:
        return hh.lstrip("0") or "zero" if mm == "00" else f"{hh.lstrip('0') or 'zero'} e {int(mm)}"

    testo = re.sub(r"(?<![\d:,.])([01]?\d|2[0-3]):([0-5]\d)(?![\d:])", lambda m: ora(m[1], m[2]), testo)
    return re.sub(r"\b((?i:ore|alle|h\.?))\s+([01]?\d|2[0-3])\.([0-5]\d)(?![\d.])", lambda m: f"{m[1]} {ora(m[2], m[3])}", testo)


def _intero(testo: str) -> int:
    return int(testo.replace(".", ""))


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


def _decimale(interi: str, decimali: str) -> str:
    parte = cifre(decimali) if decimali.startswith("0") else in_lettere(decimali)
    return f"{in_lettere(_intero(interi))} virgola {parte}"


def _importi_e_tassi(testo: str) -> str:
    testo = re.sub(r"(?:€|\b(?i:euro|eur))\s?" + _IMPORTO + r"(?![\d/])", _euro, testo)
    testo = re.sub(r"(?<![\d/.,])" + _IMPORTO + r"\s?(?:€|(?i:euro|eur)\b)", _euro, testo)
    testo = testo.replace("€", " euro ")
    testo = re.sub(r"(\d{1,3}(?:\.\d{3})+|\d+),(\d+)\s?%", lambda m: _decimale(m[1], m[2]) + " per cento", testo)
    testo = re.sub(r"(\d+)\s?%", lambda m: in_lettere(m[1]) + " per cento", testo)
    testo = re.sub(r"(\d{1,3}(?:\.\d{3})+|\d+),(\d+)\s?‰", lambda m: _decimale(m[1], m[2]) + " per mille", testo)
    testo = re.sub(r"(\d+)\s?‰", lambda m: in_lettere(m[1]) + " per mille", testo)
    testo = re.sub(r"\s?\+\s?(?=\d|[a-zà-ù])", " più ", testo)
    testo = re.sub(r"(?<=\d)\s?(?:GG|gg)\b\.?", " giorni", testo)
    testo = re.sub(r"(?<![\d.,/])1\s+(?=(?:giorno|mese|anno|milione|miliardo|termine)\b)", "un ", testo)
    return re.sub(r"(?<![\d.,/])1\s+(?=(?:settimana|volta|udienza|scadenza|copia|sola)\b)", "una ", testo)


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
    con_fonte = r"((?:decreto(?: [a-zA-Z]+){0,7}|legge(?: [a-z]+)?|regio decreto|circolare|registro generale(?: [a-z]+){0,5}|numero)\s+)"
    testo = re.sub(con_fonte + r"(?:numero\s+)?(\d{1,6})/(\d{2})(?![\d/])",
                   lambda m: f"{m[1] if m[1].strip() == 'numero' else m[1] + 'numero '}{m[2]} del {_anno_breve(m[3])}", testo)
    return re.sub(r"\bnumero numero\b", "numero", testo)


def _numeri(testo: str) -> str:
    """Ogni numero rimasto detto per intero; le sequenze troppo lunghe una cifra alla volta."""
    testo = re.sub(r"(?<![\d.,])(\d{1,3}(?:\.\d{3})+)(?![\d])", lambda m: m[1].replace(".", ""), testo)
    testo = re.sub(r"(?<![\d.,])(\d+),(\d+)(?![\d,.]\d)", lambda m: _decimale(m[1], m[2]), testo)
    testo = re.sub(r"(?<![\d.,])(\d+)\.(\d{1,2})(?![\d.])", r"\1 punto \2", testo)

    def numero(m: re.Match) -> str:
        valore = m[0]
        if len(valore) > 8 or (len(valore) > 1 and valore.startswith("0")):
            return cifre(valore)
        return in_lettere(valore)

    return re.sub(r"\d+", numero, testo)


def _segni_e_pause(testo: str) -> str:
    """Simboli che la voce leggerebbe male e punteggiatura che dà le pause naturali fra le frasi."""
    testo = re.sub(r"[*_#|`~<>\[\]{}]|^\s*[-•·▪◦]\s+", " ", testo, flags=re.MULTILINE)
    testo = re.sub(r"[«»“”\"]", "", testo)
    testo = re.sub(r"\s*(?:→|=>|->|➜)\s*", ", ", testo)
    testo = re.sub(r"\s*\n+\s*", ". ", testo)
    testo = re.sub(r"\s+[-–—]\s+", ", ", testo)
    testo = re.sub(r"\s*\(\s*", ", ", testo)
    testo = re.sub(r"\s*\)\s*(?=[.,;:!?])", "", testo)
    testo = re.sub(r"\s*\)\s*", ", ", testo)
    testo = re.sub(r"\be/o\b", "e o", testo)
    testo = re.sub(r"(?<=[a-zà-ù])/(?=[a-zà-ù])", " o ", testo)
    testo = re.sub(r"\s*/\s*", " barra ", testo)
    testo = testo.replace("&", " e ").replace("…", ".").replace("=", " uguale a ").replace("°", "").replace("º", "")
    testo = re.sub(r"\b[A-ZÀ-Ý]{6,}\b", lambda m: m[0].lower(), testo)
    testo = re.sub(r"\s+([.,;:!?])", r"\1", testo)
    testo = re.sub(r"([.,;:!?])(?=[^\s.,;:!?’'])", r"\1 ", testo)
    testo = re.sub(r"[,;:]+\s*([.!?])", r"\1", testo)
    testo = re.sub(r"([.!?])(?:\s*[.,;:])+", r"\1", testo)
    testo = re.sub(r",(?:\s*,)+", ",", testo)
    testo = re.sub(r"^[\s,;:.]+", "", testo)
    testo = re.sub(r"[\s,;:]+$", ".", testo) if re.search(r"[,;:]\s*$", testo) else testo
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
    testo = _sigle(testo)
    testo = _sezioni(testo)
    testo = _articoli(testo)
    testo = _latino(testo)
    testo = _date_e_ore(testo)
    testo = _importi_e_tassi(testo)
    testo = _TELEFONO.sub(lambda m: cifre(m[0]), testo)
    testo = _estremi(testo)
    testo = _numeri(testo)
    return _segni_e_pause(testo)
