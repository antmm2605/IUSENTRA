"""Che cosa chiede la domanda: il documento ufficiale (per estremi) da cercare sul sito dell'ente che lo pubblica.

La richiesta si costruisce **solo** dal testo già passato dal filtro unico ``filtra_per_ricerca_esterna``: nomi di
clienti, codici fiscali, numeri di ruolo e ogni altro dato dello studio non arrivano mai a questo punto, e quindi
non possono finire in un indirizzo o in un modulo di ricerca di un sito esterno.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from lex.retrieval.filtro_ricerca_esterna import TestoFiltrato, filtra_per_ricerca_esterna

_MESI = ("gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio", "agosto", "settembre", "ottobre",
         "novembre", "dicembre")
_MESE = "(?:" + "|".join(_MESI) + ")"
_N = r"(?:n\.|nr\.|n°|num\.|numero)"
_LATINI = (r"(?:quinquiesdecies|sexiesdecies|septiesdecies|octiesdecies|quaterdecies|terdecies|duodecies|undecies|"
           r"nonies|quinquies|septies|sexies|octies|novies|decies|quater|bis|ter)")

# tipo di atto → (sigla da mostrare, autorità e tipo della URN NIR di Normattiva, tipo scritto nel file ufficiale)
ATTI_NAZIONALI: tuple[tuple[str, str, str, str], ...] = (
    (r"legge\s+costituzionale|l\.\s*cost\.", "L. cost.", "stato:legge.costituzionale", "LEGGE COSTITUZIONALE"),
    (r"d\.\s*lgs\.?|dlgs\.?|decreto\s+legislativo", "D.Lgs.", "stato:decreto.legislativo", "DECRETO LEGISLATIVO"),
    (r"d\.\s*l\.|decreto[\s-]legge", "D.L.", "stato:decreto.legge", "DECRETO-LEGGE"),
    (r"d\.\s*p\.\s*c\.\s*m\.?|dpcm", "D.P.C.M.", "", "DECRETO DEL PRESIDENTE DEL CONSIGLIO DEI MINISTRI"),
    (r"d\.\s*p\.\s*r\.?|dpr|decreto\s+del\s+presidente\s+della\s+repubblica", "D.P.R.",
     "presidente.repubblica:decreto", "DECRETO DEL PRESIDENTE DELLA REPUBBLICA"),
    (r"r\.\s*d\.|regio\s+decreto", "R.D.", "stato:regio.decreto", "REGIO DECRETO"),
    (r"d\.\s*m\.|decreto\s+ministeriale|decreto\s+(?:del\s+)?minist(?:ero|ro)(?:\s+[a-zà-ù']+){1,9}?", "D.M.", "",
     "DECRETO"),
    (r"legge|l\.", "L.", "stato:legge", "LEGGE"),
)
_TIPO_NAZIONALE = "|".join(f"(?:{espr})" for espr, *_ in ATTI_NAZIONALI)
_ATTO_ESTESO = re.compile(
    rf"(?<![\w.])(?P<tipo>{_TIPO_NAZIONALE})\s*,?\s*(?:del\s+)?(?P<g>\d{{1,2}})\s+(?P<m>{_MESE})\s+(?P<anno>(?:18|19|20)\d{{2}})"
    rf"\s*,?\s*{_N}?\s*(?P<numero>\d{{1,5}})(?![\d/])", re.I)
_ATTO_BREVE = re.compile(
    rf"(?<![\w.])(?P<tipo>{_TIPO_NAZIONALE})\s*,?\s*(?:{_N}\s*)?(?P<numero>\d{{1,5}})\s*(?:/|\s+del\s+)\s*"
    rf"(?P<anno>(?:18|19|20)\d{{2}})(?![\d/])", re.I)
_ARTICOLO = re.compile(rf"\bart(?:icolo|\.)?\s*(?P<articolo>\d{{1,4}}(?:\s*-?\s*{_LATINI})?)", re.I)
_COMMA = re.compile(rf"\b(?:comma|co\.)\s*(?P<comma>\d{{1,3}}(?:\s*-?\s*{_LATINI})?)", re.I)

_ATTO_UE = re.compile(
    r"(?<![\w.])(?:regolamento|reg\.|direttiva|dir\.)(?:\s+(?:delegat[oa]|di\s+esecuzione))?\s*"
    r"(?:\((?:UE|EU|CE|CEE|Euratom)\)\s*(?:n\.\s*)?\d{1,4}/\d{1,4}|(?:n\.\s*)?\d{1,4}/\d{1,4}/(?:UE|CE|CEE))", re.I)

_CONSULTA = re.compile(r"corte\s+cost(?:ituzionale|\.)?|c\.\s*cost\.|consulta", re.I)
_CASSAZIONE = re.compile(r"(?<![\w])cass(?:azione|\.)?(?![a-zà-ù])|sez(?:ioni|\.)?\s+un(?:ite|\.)|(?<![\w])s\.\s*u\.", re.I)
_AMMINISTRATIVA = re.compile(r"(?<![\w])t\.?a\.?r\.?(?![a-zà-ù])|cons(?:iglio|\.)?\s*(?:di\s+)?st(?:ato|\.)", re.I)
_NUMERO_ANNO = re.compile(
    rf"(?:{_N}\s*)?(?<![\d/])(?P<numero>\d{{1,6}})\s*(?:/\s*(?P<anno>(?:19|20)\d{{2}})|\s+del\s+(?:\d{{1,2}}\s+{_MESE}\s+)?"
    rf"(?P<anno2>(?:19|20)\d{{2}}))(?![\d/])", re.I)
_ECLI_CONSULTA = re.compile(r"ECLI:IT:COST:(?P<anno>\d{4}):(?P<numero>\d{1,4})", re.I)

_PRASSI = re.compile(
    rf"(?<![\w])(?P<tipo>risposta(?:\s+a\s+interpello)?|interpello|risoluzione|circolare|messaggio|provvedimento|"
    rf"principio\s+di\s+diritto)\s*(?:dell[a']\s*|del\s+)?(?P<ente>inps|inail|agenzia\s+(?:delle\s+)?entrate|"
    rf"garante[a-zà-ù\s]{{0,48}}?)?\s*,?\s*(?:{_N}\s*)?(?P<numero>\d{{1,5}})(?:\s*/\s*(?P<suffisso>[A-Z]{{1,2}})\b)?"
    rf"(?:\s*/\s*(?P<anno>(?:19|20)\d{{2}})|\s+del\s+(?:(?P<g>\d{{1,2}})\s+(?P<m>{_MESE})\s+)?(?P<anno2>(?:19|20)\d{{2}}))?"
    rf"(?![\d/])", re.I)
_DOCWEB = re.compile(rf"doc(?:umento|\.)?\s*web\s*(?:{_N})?\s*(?P<numero>\d{{5,9}})(?!\d)", re.I)
_ENTE_NEL_TESTO = (
    (re.compile(r"\binps\b", re.I), "inps"),
    (re.compile(r"\binail\b", re.I), "inail"),
    (re.compile(r"agenzia\s+(?:delle\s+)?entrate", re.I), "ade"),
    (re.compile(r"\bgarante\b", re.I), "garante"),
)
_MINISTERI = (
    ("giustizia", "ministero.giustizia", "MINISTERO DELLA GIUSTIZIA"),
    ("economia", "ministero.economia.e.finanze", "MINISTERO DELL'ECONOMIA E DELLE FINANZE"),
    ("lavoro", "ministero.lavoro.e.politiche.sociali", "MINISTERO DEL LAVORO E DELLE POLITICHE SOCIALI"),
    ("interno", "ministero.interno", "MINISTERO DELL'INTERNO"),
    ("salute", "ministero.salute", "MINISTERO DELLA SALUTE"),
    ("imprese", "ministero.imprese.e.made.in.italy", "MINISTERO DELLE IMPRESE E DEL MADE IN ITALY"),
    ("infrastrutture", "ministero.infrastrutture.e.trasporti", "MINISTERO DELLE INFRASTRUTTURE E DEI TRASPORTI"),
    ("istruzione", "ministero.istruzione.e.merito", "MINISTERO DELL'ISTRUZIONE E DEL MERITO"),
)

# Chi pubblica che cosa: la fonte ufficiale del documento chiesto.
ETICHETTE_FONTE = {
    "normattiva": "Normattiva",
    "gazzetta": "Gazzetta Ufficiale",
    "eurlex": "EUR-Lex (Ufficio delle pubblicazioni dell'Unione europea)",
    "consulta": "Corte costituzionale",
    "cassazione": "Corte di cassazione (SentenzeWeb)",
    "amministrativa": "Giustizia amministrativa",
    "ade": "Agenzia delle Entrate",
    "inps": "INPS",
    "inail": "INAIL",
    "garante": "Garante per la protezione dei dati personali",
}


@dataclass(frozen=True)
class Richiesta:
    """Estremi pubblici del documento da cercare. Nessun campo contiene testo libero della domanda originale."""

    fonte: str                       # chiave di ETICHETTE_FONTE
    tipo: str                        # «D.Lgs.», «Circolare», «Sentenza», «Regolamento (UE)» …
    numero: str
    anno: str
    data: str = ""                   # AAAA-MM-GG se la domanda la scrive per esteso
    articolo: str = ""               # «5», «3bis»
    comma: str = ""
    suffisso: str = ""               # «E» delle circolari e risoluzioni dell'Agenzia delle Entrate
    celex: str = ""
    urn: str = ""                    # autorità e tipo della URN NIR, senza data e numero
    tipo_ufficiale: str = ""         # come lo scrive la fonte («DECRETO LEGISLATIVO»)
    emittente: str = ""              # ministero, se la domanda lo nomina
    parole: tuple[str, ...] = field(default_factory=tuple)   # parole giuridiche rimaste dopo il filtro

    @property
    def chiave(self) -> str:
        return "|".join((self.fonte, self.tipo.lower(), self.anno, self.numero + self.suffisso.lower()))

    @property
    def etichetta(self) -> str:
        if self.fonte == "eurlex":
            return self.emittente or f"{self.tipo} {self.anno}/{self.numero}"
        if self.fonte == "garante" and not self.anno:
            return f"provvedimento del Garante, doc. web n. {self.numero}"
        numero = self.numero + (f"/{self.suffisso}" if self.suffisso else "")
        ente = {"inps": " INPS", "inail": " INAIL", "ade": " dell'Agenzia delle Entrate",
                "garante": " del Garante privacy", "consulta": " della Corte costituzionale",
                "cassazione": " della Corte di cassazione"}.get(self.fonte, "")
        if self.fonte in {"normattiva", "gazzetta"}:
            return f"{self.tipo} {numero}/{self.anno}"
        return f"{self.tipo.lower()}{ente} n. {numero} del {self.anno}"

    @property
    def etichetta_fonte(self) -> str:
        return ETICHETTE_FONTE.get(self.fonte, self.fonte)


def _iso(giorno: str | None, mese: str | None, anno: str | None) -> str:
    if not (giorno and mese and anno):
        return ""
    return f"{anno}-{_MESI.index(mese.lower()) + 1:02d}-{int(giorno):02d}"


def _normale(valore: str) -> str:
    return re.sub(r"[\s-]+", "", valore or "").lower()


def _articolo_e_comma(testo: str) -> tuple[str, str]:
    articolo, comma = _ARTICOLO.search(testo), _COMMA.search(testo)
    return (_normale(articolo["articolo"]) if articolo else "", _normale(comma["comma"]) if comma else "")


# Parole che nominano la fonte o il tipo di documento: non dicono quale passo interessa.
_PAROLE_GENERICHE = frozenset(
    "agenzia entrate inps inail garante privacy protezione dati personali circolare circolari risoluzione risposta "
    "interpello messaggio provvedimento sentenza ordinanza pronuncia corte costituzionale cassazione legge decreto "
    "legislativo ministeriale ministero regolamento direttiva testo vigente articolo comma dell della delle degli "
    "dice prevede stabilisce dispone numero ufficiale gazzetta normattiva".split())


def _parole(testo: str, tolti: tuple[re.Match[str] | None, ...]) -> tuple[str, ...]:
    for m in tolti:
        if m:
            testo = testo.replace(m.group(0), " ")
    testo = _ARTICOLO.sub(" ", _COMMA.sub(" ", testo))
    return tuple(dict.fromkeys(w for w in re.findall(r"[a-zà-ù]{4,}", testo.lower()) if w not in _PAROLE_GENERICHE))[:8]


def _ue(testo: str) -> Richiesta | None:
    m = _ATTO_UE.search(testo)
    if not m:
        return None
    from pct.gazzetta.eurlex import celex_da_descrizione

    scritto = re.sub(r"^(reg\.|dir\.)", lambda x: "regolamento" if x.group(0).lower() == "reg." else "direttiva",
                     " ".join(m.group(0).split()), flags=re.I)
    scritto = re.sub(r"\(EU\)", "(UE)", scritto, flags=re.I)
    scritto = re.sub(r"\)\s*(?=\d)", ") ", scritto)
    celex = celex_da_descrizione(scritto)
    if not celex:
        return None
    articolo, comma = _articolo_e_comma(testo.replace(m.group(0), " "))
    tipo = "Regolamento (UE)" if celex[5] == "R" else "Direttiva (UE)"
    # «emittente» conserva gli estremi come li scrive la domanda («regolamento (CE) n. 1215/2012»): sono l'etichetta.
    return Richiesta(fonte="eurlex", tipo=tipo, numero=str(int(celex[6:])), anno=celex[1:5], articolo=articolo,
                     comma=comma, celex=celex, emittente=scritto[0].upper() + scritto[1:], parole=_parole(testo, (m,)))


def _nazionale(testo: str) -> Richiesta | None:
    m = _ATTO_ESTESO.search(testo) or _ATTO_BREVE.search(testo)
    if not m:
        return None
    scritto = " ".join(m["tipo"].split())
    voce = next(v for v in ATTI_NAZIONALI if re.fullmatch(v[0], scritto, re.I))
    data = _iso(m.groupdict().get("g"), m.groupdict().get("m"), m["anno"])
    articolo, comma = _articolo_e_comma(testo[: m.start()] + " " + testo[m.end():])
    urn, emittente = voce[2], ""
    if voce[1] == "D.M.":
        ministero = next((x for x in _MINISTERI if x[0] in scritto.lower() or x[0] in testo.lower()), None)
        if ministero:
            urn, emittente = f"{ministero[1]}:decreto", ministero[2]
    return Richiesta(fonte="normattiva" if urn else "gazzetta", tipo=voce[1], numero=str(int(m["numero"])), anno=m["anno"],
                     data=data, articolo=articolo, comma=comma, urn=urn, tipo_ufficiale=voce[3], emittente=emittente,
                     parole=_parole(testo, (m,)))


def _pronuncia(testo: str) -> Richiesta | None:
    ecli = _ECLI_CONSULTA.search(testo)
    if ecli:
        return Richiesta(fonte="consulta", tipo="Pronuncia", numero=str(int(ecli["numero"])), anno=ecli["anno"])
    for modello, fonte in ((_CONSULTA, "consulta"), (_CASSAZIONE, "cassazione"), (_AMMINISTRATIVA, "amministrativa")):
        organo = modello.search(testo)
        if not organo:
            continue
        estremi = _NUMERO_ANNO.search(testo, organo.end()) or _NUMERO_ANNO.search(testo)
        if not estremi:
            return None
        tipo = "Ordinanza" if re.search(r"\bord(?:inanza|\.)", testo, re.I) else "Sentenza"
        return Richiesta(fonte=fonte, tipo=tipo, numero=str(int(estremi["numero"])),
                         anno=estremi["anno"] or estremi["anno2"], parole=_parole(testo, (organo, estremi)))
    return None


def _prassi(testo: str) -> Richiesta | None:
    docweb = _DOCWEB.search(testo)
    if docweb:
        return Richiesta(fonte="garante", tipo="Provvedimento", numero=docweb["numero"], anno="")
    m = _PRASSI.search(testo)
    if not m:
        return None
    anno = m["anno"] or m["anno2"] or ""
    if not anno:
        return None
    tipo = m["tipo"].lower()
    tipo = "Risposta" if tipo.startswith(("risposta", "interpello")) else tipo.capitalize()
    ente = next((chiave for modello, chiave in _ENTE_NEL_TESTO if modello.search(m["ente"] or "")), "")
    ente = ente or next((chiave for modello, chiave in _ENTE_NEL_TESTO if modello.search(testo)), "")
    suffisso = (m["suffisso"] or "").upper()
    if not ente:
        # Senza ente: la «/E» è dell'Agenzia delle Entrate; i messaggi sono dell'INPS; risoluzioni e risposte a
        # interpello sono dell'Agenzia. Una «circolare n. 5 del 2024» senza ente non si attribuisce a nessuno.
        if suffisso == "E" or tipo in {"Risoluzione", "Risposta"}:
            ente = "ade"
        elif tipo == "Messaggio":
            ente = "inps"
        else:
            return None
    if suffisso and suffisso != "E":
        return None  # «/DF» e simili: altro ente, non collegato
    if ente == "garante":
        return None  # i provvedimenti del Garante si individuano con il numero di doc. web
    if ente == "inps" and tipo not in {"Circolare", "Messaggio"}:
        return None
    if ente == "inail" and tipo != "Circolare":
        return None
    if ente == "ade" and tipo not in {"Circolare", "Risoluzione", "Risposta"}:
        return None
    return Richiesta(fonte=ente, tipo=tipo, numero=str(int(m["numero"])), anno=anno, suffisso="E" if ente == "ade" and tipo != "Risposta" else "",
                     data=_iso(m["g"], m["m"], m["anno2"]), parole=_parole(testo, (m,)))


def riconosci(filtrato: TestoFiltrato) -> Richiesta | None:
    """Il documento ufficiale chiesto per estremi, letto dal solo testo filtrato; None se non ce n'è uno solo."""
    if not isinstance(filtrato, TestoFiltrato) or not filtrato.cercabile or not filtrato.estremi:
        return None
    testo = filtrato.testo
    # Ordine: gli atti dell'Unione prima degli atti nazionali («regolamento (UE) 2016/679» non è un regolamento
    # italiano); la prassi prima delle pronunce («risoluzione n. 5/E del 2026» non è una sentenza).
    return _ue(testo) or _prassi(testo) or _pronuncia(testo) or _nazionale(testo)


def richiesta_da_domanda(domanda: str) -> tuple[TestoFiltrato, Richiesta | None]:
    filtrato = filtra_per_ricerca_esterna(domanda)
    return filtrato, riconosci(filtrato)


__all__ = ["ETICHETTE_FONTE", "Richiesta", "richiesta_da_domanda", "riconosci"]
