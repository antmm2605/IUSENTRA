"""Parlato giuridico riconosciuto dal microfono → domanda scritta come la scriverebbe un avvocato.

Funzione pubblica: ``domanda_da_parlato(testo)``.

«articolo duemila cinquantuno codice civile» → «art. 2051 c.c.»; «decreto legislativo centosessantacinque del
duemilauno» → «d.lgs. 165/2001»; «quattrocentosettantatré bis trenta» → «473-bis.30»; «cassazione sezioni unite»
→ «Cass. SS.UU.»; «ci ti u» → «CTU»; «fumus boni uris» → «fumus boni iuris».

La forma scritta è quella che Lex riconosce già (``lex.ricerca_unica.domanda.leggi_domanda``: atto per nome o per
estremi, articolo, comma, corte, sentenza): qui non si interpreta la domanda, la si riporta soltanto alla grafia
giuridica. Le parole non giuridiche restano come sono state dette. Suffissi degli articoli e tipi di atto sono
quelli di ``lex.ricerca_unica``; sigle, codici, fonti e latinismi vengono dal dizionario dichiarato.
"""
from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

from lex.ricerca_unica.domanda import SUFFISSI
from lex.voce_giuridica import dizionario
from lex.voce_giuridica.numeri import ROMANI, da_lettere, ordinale_detto, valore_parola

_MESI = "gennaio febbraio marzo aprile maggio giugno luglio agosto settembre ottobre novembre dicembre".split()
_SUFFISSI = tuple(sorted(set(SUFFISSI) | set(dizionario.suffissi()), key=len, reverse=True))
_SUFF = "|".join(_SUFFISSI)
# Parole dopo le quali un numero detto a parole è un numero di norma, di atto o di ruolo.
_PRIMA_DEL_NUMERO = {"articolo", "articoli", "art", "artt", "comma", "commi", "numero", "numeri", "n", "legislativo",
                     "legge", "ministeriale", "repubblica", "ministri", "decreto", "regio", "sentenza", "ordinanza",
                     "rg", "generale", "ruolo", "unite", "civile", "penale", "lavoro", "tributaria", "costituzionale",
                     "stato", "regolamento", "direttiva", "ue", "ce", "europeo", "europea", "circolare", "sezione"}
# Parole che, dopo un numero di norma, ne annunciano un altro: «165 del 2001», «1218 e 1223», «473 bis 30».
_DOPO_IL_NUMERO = {"e", "ed", "del", "dell", "anno", "barra", "punto", "comma", "commi", "numero", "n", *_MESI, *_SUFFISSI}
_ROMANO_DI = {valore: romano for romano, valore in ROMANI.items()}
_ANNO = r"((?:19|20)\d\d)"
_ANNO_DETTO = r"((?:19|20)\d\d|\d{2})"
_SEPARA_ANNO = r"\s*(?:del|dell[’']anno|dell[’']|barra|/)\s*"
_NUMERO = r"(?:numero\s+|n\.\s*)?"


def _piano(testo: str) -> str:
    base = unicodedata.normalize("NFKD", testo.lower())
    return "".join(c for c in base if not unicodedata.combining(c))


def _numeri_detti(testo: str) -> str:
    """Numeri detti a parole → cifre, solo dove sono numeri di norme, atti e ruoli (mai «due persone»)."""
    parole = testo.split()
    nuclei, code = [], []
    for parola in parole:
        m = re.match(r"^(.*?)([.,;:!?)»”\"]*)$", parola)
        nuclei.append(m[1])
        code.append(m[2])
    uscita, atteso, i = [], False, 0
    while i < len(parole):
        nucleo = nuclei[i]
        piano = _piano(nucleo.split("’")[-1].split("'")[-1])
        if not piano.isdigit() and piano not in {"un", "una"}:
            tratto = []
            for j in range(i, min(i + 7, len(parole))):
                tratto.append(nuclei[j])
                if code[j]:
                    break
            valore, usate = da_lettere(tratto)
            seguito = _piano(nuclei[i + usate]) if valore is not None and i + usate < len(parole) else ""
            if valore is not None and (atteso or seguito in _SUFFISSI) and "," not in code[i:i + usate - 1]:
                uscita.append(f"{valore}{code[i + usate - 1]}")
                atteso = True
                i += usate
                continue
        atteso = piano.isdigit() or piano in _PRIMA_DEL_NUMERO or (atteso and piano in _DOPO_IL_NUMERO) \
            or bool(re.fullmatch(r"\d+[/-]\d+", piano))
        if code[i] and code[i] not in {",", ")"}:
            atteso = False
        uscita.append(parole[i])
        i += 1
    return " ".join(uscita)


def _solo_lettere(forma: str) -> bool:
    """Forma detta lettera per lettera («ci ti u», «pi emme»): le sole forme parlate che diventano sigle ovunque."""
    nomi = set(dizionario.lettere().values())
    parole = forma.split()
    if len(parole) < 2 or any(p not in nomi for p in parole):
        return False
    return len(parole) >= 3 or (all(len(p) >= 2 for p in parole) and any(len(p) >= 4 for p in parole))


def _forma(parlata: str) -> str:
    return r"\s+".join(re.escape(p).replace("'", "[’']") for p in parlata.split())


@lru_cache(maxsize=1)
def _sigle_dette() -> tuple[tuple[re.Pattern[str], str], ...]:
    regole = []
    for voce in dizionario.voci():
        if voce.categoria not in {"sigle_processo", "provvedimenti", "organi"} or not voce.canonico:
            continue
        for forma in voce.parlato:
            if _solo_lettere(forma):
                regole.append((len(forma), re.compile(r"(?<![\wÀ-ÿ])" + _forma(forma) + r"(?![\wÀ-ÿ])", re.IGNORECASE), voce.canonico))
        for forma in voce.ascolto:  # trascrizioni sbagliate dichiarate nel dizionario: valgono ovunque, parola intera
            regole.append((len(forma), re.compile(r"(?<![\wÀ-ÿ-])" + _forma(forma) + r"(?![\wÀ-ÿ-])", re.IGNORECASE), voce.canonico))
    regole.sort(key=lambda r: -r[0])
    return tuple((regola, canonico) for _, regola, canonico in regole)


@lru_cache(maxsize=1)
def _forme_dette(categoria: str) -> tuple[tuple[str, str], ...]:
    """(forma parlata come regola, forma canonica) dalla più lunga alla più corta."""
    coppie = [(forma, voce.canonico) for voce in dizionario.voci() if voce.categoria == categoria and voce.canonico
              for forma in voce.parlato]
    coppie.sort(key=lambda c: -len(c[0]))
    return tuple((_forma(forma), canonico) for forma, canonico in coppie)


def _articoli(testo: str) -> str:
    def articolo(m: re.Match) -> str:
        numero = m[2] + (f"-{m[3].lower()}" + (f".{m[4]}" if m[4] else "") if m[3] else "")
        plurale = m[1].lower().startswith(("articoli", "artt"))
        sigla = "artt." if plurale else "art."
        return f"{sigla.capitalize() if m[1][0].isupper() and m[1][-1] == '.' else sigla} {numero}"

    testo = re.sub(r"\b(articol[oi]|artt?\.?)\s+(\d{1,5})(?:\s*-?\s*(" + _SUFF + r")\b(?:\s*(?:punto\s+|\.\s*)?(\d{1,3})\b(?!\s*(?:/|del\s+\d)))?)?",
                   articolo, testo, flags=re.IGNORECASE)
    testo = re.sub(r"(?<![\w.])(\d{1,5})\s*-?\s*(" + _SUFF + r")\b(?:\s*(?:punto\s+|\.\s*)?(\d{1,3})\b(?!\s*(?:/|del\s+\d)))?",
                   lambda m: f"{m[1]}-{m[2].lower()}" + (f".{m[3]}" if m[3] else ""), testo, flags=re.IGNORECASE)

    def comma_ordinale(parola: str, originale: str) -> str:
        valore = ordinale_detto(parola)
        return f"co. {valore}" if valore else originale

    testo = re.sub(r"\b([a-zà-ù]+)\s+comma\b(?!\s+\d)", lambda m: comma_ordinale(m[1], m[0]), testo, flags=re.IGNORECASE)
    testo = re.sub(r"\bcomma\s+([a-zà-ù]+)\b", lambda m: comma_ordinale(m[1], m[0]), testo, flags=re.IGNORECASE)
    testo = re.sub(r"\bcomm[ai]\s+(\d{1,3}(?:-(?:" + _SUFF + r"))?)", r"co. \1", testo, flags=re.IGNORECASE)
    testo = re.sub(r"(?<=\d|s|r)(,?\s+)lettera\s+([a-z])\b\)?", r"\1lett. \2)", testo, flags=re.IGNORECASE)
    testo = re.sub(r"(co\. \d+\S*,?\s+)lettera\s+([a-z])\b\)?", r"\1lett. \2)", testo, flags=re.IGNORECASE)
    return re.sub(r"((?:co\. \d+\S*|lett\. [a-z]\)|artt?\. \d+\S*),?\s+)numero\s+(?=\d)", r"\1n. ", testo, flags=re.IGNORECASE)


_DENTRO_CITAZIONE = r"(?:[\d\-., ()]|" + _SUFF + r"|co\.|lett\.|[a-z]\)|ed?\b|n\.)*?"


@lru_cache(maxsize=256)
def _letto_da_lex(canonico: str) -> bool:
    """La sigla si usa solo se la ricerca di Lex la riconosce come atto: altrimenti resta il nome detto per esteso."""
    from lex.ricerca_unica.domanda import leggi_domanda

    return leggi_domanda(f"art. 1 {canonico}").atto is not None


def _codici(testo: str) -> str:
    """«art. 2051 del codice civile» → «art. 2051 c.c.»: il codice si abbrevia solo dentro la citazione di un articolo."""
    for forma, canonico in _forme_dette("codici"):
        if not _letto_da_lex(canonico):
            continue
        regola = re.compile(r"(\bartt?\. \d" + _DENTRO_CITAZIONE + r")[\s,]+(?:(?:del|della|delle|dello|di)\s+|dell[’']\s*)?"
                            + forma + r"(?![\wÀ-ÿ])", re.IGNORECASE)
        testo = regola.sub(lambda m, c=canonico: f"{m[1].rstrip(' ,')} {c}", testo)
    return testo


def _anno4(anno: str) -> str:
    """«novantaquattro» detto per «1994», «ventitré» per «2023»."""
    return anno if len(anno) == 4 else str((2000 if int(anno) <= 30 else 1900) + int(anno))


def _fonti(testo: str) -> str:
    def estremi(canonico: str, numero: str, anno: str) -> str:
        anno = _anno4(anno)
        if canonico.startswith("dir."):
            return f"direttiva {anno}/{numero}/{'CE' if int(anno) < 2010 else 'UE'}"
        if canonico.startswith("reg. ") and int(anno) >= 2015:
            return f"{canonico} {anno}/{numero}"
        return f"{canonico} {numero}/{anno}"

    for forma, canonico in _forme_dette("fonti"):
        inizio = r"(?<![\wÀ-ÿ])" + forma + r"\s+"
        testo = re.sub(inizio + r"(?:del\s+)?\d{1,2}\s+(?:" + "|".join(_MESI) + r")\s+" + _ANNO + r",?\s+(?:numero|n\.)\s*(\d{1,5})\b",
                       lambda m, c=canonico: estremi(c, m[2], m[1]), testo, flags=re.IGNORECASE)
        testo = re.sub(inizio + _NUMERO + r"(\d{1,5})" + _SEPARA_ANNO + r"(\d{4}|\d{2})\b(?!/)",
                       lambda m, c=canonico: estremi(c, m[1], m[2]), testo, flags=re.IGNORECASE)
    return testo


def _sezione(detta: str) -> str:
    piano = _piano(detta)
    if piano in {"lavoro", "tributaria"}:
        return "lav." if piano == "lavoro" else "trib."
    valore = ordinale_detto(piano) or valore_parola(piano)
    return _ROMANO_DI.get(valore, "") if valore else ""


def _sentenze(testo: str) -> str:
    estremi = r"(?:,?\s+" + _NUMERO + r"(\d{1,6})" + _SEPARA_ANNO + _ANNO_DETTO + r"\b)?"
    tipo = r"(?:,?\s+(sentenza|ordinanza|decreto))?"
    sezione = r"(?:,?\s+(?:sezione\s+([a-zà-ù]+|\d{1,2})|([a-zà-ù]+)\s+sezione|(?=lavoro|tributaria)([a-z]+))(?:\s+(civile|penale))?)?"

    def coda(provvedimento: str | None, numero: str | None, anno: str | None) -> str:
        if not numero:
            return ""
        sigla = {"sentenza": "sent. ", "ordinanza": "ord. ", "decreto": "decr. "}.get((provvedimento or "").lower(), "")
        return f", {sigla}n. {numero}/{_anno4(anno)}"

    def cassazione(m: re.Match) -> str:
        materia, unite, sez1, sez2, sez3, materia2, provvedimento, numero, anno = m.groups()
        sez1 = sez1 or sez3
        sez = _sezione(sez1 or sez2 or "")
        if not (unite or sez or numero):
            return m[0]
        materia = (materia or materia2 or "").lower()
        testa = "Cass." + {"civile": " civ.", "penale": " pen."}.get(materia, "") + (" SS.UU." if unite else "")
        if not sez and (sez1 or sez2) and not numero and not unite:
            return m[0]
        return testa + (f", sez. {sez}" if sez else "") + coda(provvedimento, numero, anno)

    testo = re.sub(r"(?<![\wÀ-ÿ])(?:(?:suprema\s+)?corte\s+di\s+)?cassazione(?:\s+(civile|penale))?(?:,?\s+(?:a\s+)?(sezioni\s+unite))?"
                   + sezione + tipo + estremi, cassazione, testo, flags=re.IGNORECASE)

    def altra(sigla: str):
        def sostituto(m: re.Match) -> str:
            sez = _sezione(m[1] or m[2] or "")
            if not (sez or m[6]):
                return m[0]
            if sigla == "Corte cost.":  # la forma estesa è quella che la ricerca di Lex legge come sentenza della Consulta
                return f"Corte costituzionale, {(m[5] or 'sentenza').lower()} n. {m[6]}/{_anno4(m[7])}"
            return sigla + (f", sez. {sez}" if sez else "") + coda(m[5], m[6], m[7])
        return sostituto

    testo = re.sub(r"(?<![\wÀ-ÿ])corte\s+costituzionale" + sezione + tipo + estremi, altra("Corte cost."), testo, flags=re.IGNORECASE)
    testo = re.sub(r"(?<![\wÀ-ÿ])consiglio\s+di\s+stato" + sezione + tipo + estremi, altra("Cons. Stato"), testo, flags=re.IGNORECASE)
    testo = re.sub(r"\b(sentenza|ordinanza)\s+" + _NUMERO + r"(\d{1,6})" + _SEPARA_ANNO + _ANNO_DETTO + r"\b",
                   lambda m: f"{m[1]} n. {m[2]}/{_anno4(m[3])}", testo, flags=re.IGNORECASE)
    return re.sub(r"(?<![\w.])(?:RG|R\.\s?G\.|registro\s+generale|ruolo\s+generale)\s+" + _NUMERO + r"(\d{1,8}(?:\s\d{2,4})?)(?:" + _SEPARA_ANNO + r"|\s+)" + _ANNO + r"\b",
                  lambda m: f"RG {m[1].replace(' ', '')}/{m[2]}", testo, flags=re.IGNORECASE)


def _chiave_latina(testo: str) -> str:
    """Grafia livellata per confrontare un latinismo con la sua trascrizione: «de cujus» = «decuius»."""
    piano = re.sub(r"[^a-z]", "", _piano(testo))
    piano = piano.replace("j", "i").replace("y", "i").replace("k", "c").replace("h", "").replace("zi", "ti").replace("ae", "e")
    return re.sub(r"(.)\1", r"\1", piano)


@lru_cache(maxsize=1)
def _latinismi() -> tuple[tuple[tuple[re.Pattern[str], str], ...], dict[str, str]]:
    varianti, chiavi = [], {}
    for voce in dizionario.latino():
        for forma in voce.get("ascolto", ()):
            varianti.append((len(forma), re.compile(r"(?<![\wÀ-ÿ])" + _forma(forma) + r"(?![\wÀ-ÿ])", re.IGNORECASE), voce["scritto"]))
        if " " in voce["scritto"] and len(voce["scritto"]) >= 7:
            chiavi.setdefault(_chiave_latina(voce["scritto"]), voce["scritto"])
    varianti.sort(key=lambda v: -v[0])
    return tuple((regola, scritto) for _, regola, scritto in varianti), chiavi


def _latino(testo: str) -> str:
    """Latinismi trascritti male dal riconoscimento: varianti dichiarate, poi confronto a grafia livellata."""
    varianti, chiavi = _latinismi()
    for regola, scritto in varianti:
        testo = regola.sub(scritto, testo)
    parole = testo.split()
    i, uscita = 0, []
    while i < len(parole):
        trovato = False
        for ampiezza in range(min(6, len(parole) - i), 0, -1):
            tratto = parole[i:i + ampiezza]
            coda = re.search(r"[.,;:!?)]*$", tratto[-1])[0]
            pulito = " ".join(tratto)[:len(" ".join(tratto)) - len(coda)] if coda else " ".join(tratto)
            scritto = chiavi.get(_chiave_latina(pulito))
            if scritto and len(_chiave_latina(pulito)) >= 6 and not re.search(r"[.,;:!?]", pulito):
                uscita.append(scritto + coda)
                i += ampiezza
                trovato = True
                break
        if not trovato:
            uscita.append(parole[i])
            i += 1
    return " ".join(uscita)


def domanda_da_parlato(testo: str) -> str:
    """Trascrizione del riconoscimento vocale riportata alla grafia giuridica che Lex riconosce.

    Idempotente: una domanda già scritta in forma giuridica («art. 2051 c.c.») resta com'è.
    """
    from lex.voce_giuridica.comandi_detti import comandi_da_parlato
    from lex.voce_giuridica.latino_sentito import significato_chiesto
    from lex.voce_giuridica.sigle_sentite import sigle_da_parlato

    testo = sigle_da_parlato(comandi_da_parlato(testo))
    if not testo:
        return ""
    for regola, canonico in _sigle_dette():
        testo = regola.sub(canonico, testo)
    testo = _numeri_detti(testo)
    testo = _fonti(_codici(_articoli(testo)))
    return significato_chiesto(_latino(_sentenze(testo)))
