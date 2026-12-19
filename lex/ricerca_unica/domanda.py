"""Lettura della domanda scritta nella casella unica: atto, articolo, comma, corte, anno, parole.

Esempi: «codice della strada» → atto D.Lgs. 285/1992; «art. 186 cod. strada» → atto e articolo 186;
«126 bis cds» → articolo 126-bis; «d.lgs. 81/2008», «81/08», «legge 431/1998» → atto per estremi;
«Cassazione prescrizione» → corte di cassazione e parola «prescrizione»; «Cass. n. 12345/2023» → sentenza per estremi.
Niente viene indovinato: un atto è riconosciuto solo dal suo nome noto (``nomi_atti``) o dai suoi estremi.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from lex.ricerca_unica.nomi_atti import PER_CHIAVE, AttoNoto, atto_per_estremi, normalizza, trova_nomi

SUFFISSI = ("bis", "ter", "quater", "quinquies", "sexies", "septies", "octies", "novies", "nonies", "decies",
            "undecies", "duodecies", "terdecies", "quaterdecies", "quinquiesdecies", "sexiesdecies", "septiesdecies",
            "octiesdecies")
_SUFF = "|".join(sorted(SUFFISSI, key=len, reverse=True))

# Tipo di atto scritto dall'avvocato → (parte NIR, sigla). Con spazi al posto della punteggiatura (``normalizza``).
TIPI = (
    (r"d lgs|dlgs|d legisl|decreto legislativo", "decreto.legislativo", "D.Lgs."),
    (r"d l|dl|decreto legge", "decreto.legge", "D.L."),
    (r"d p r|dpr|decreto del presidente della repubblica", "decreto.del.presidente.della.repubblica", "D.P.R."),
    (r"d p c m|dpcm", "decreto.del.presidente.del.consiglio.dei.ministri", "D.P.C.M."),
    (r"r d|rd|regio decreto", "regio.decreto", "R.D."),
    (r"d m|dm|decreto ministeriale", "decreto", "D.M."),
    (r"l|legge", "legge", "L."),
)
_TIPO = "|".join(f"(?:{modello})" for modello, _, _ in TIPI)
_ESTREMI = re.compile(rf"(?<![a-z0-9])(?:(?P<tipo>{_TIPO})\s+)?(?:n\s+)?(?P<num>\d{{1,5}})\s*/\s*(?P<anno>\d{{4}}|\d{{2}})(?![0-9])")
_ESTREMI_DEL = re.compile(rf"(?<![a-z0-9])(?P<tipo>{_TIPO})\s+(?:n\s+)?(?P<num>\d{{1,5}})\s+del\s+(?:\d{{1,2}}\s+[a-z]+\s+)?(?P<anno>\d{{4}})(?![0-9])")
# Regolamenti UE per estremi: «regolamento (UE) 2016/679», «reg. CE 1896/2006», «Reg. UE n. 1215/2012».
_REGOLAMENTO_UE = re.compile(r"(?<![a-z0-9])(?:regolamento|reg)\s+(?:(?:ue|ce|cee)\s+)?(?:n\s+)?(?P<a>\d{1,4})\s*/\s*(?P<b>\d{1,4})(?![0-9])")
# Direttive europee per estremi: l'anno viene prima del numero («direttiva 2011/83/UE», «dir. 93/13/CEE»,
# «direttiva (UE) 2019/771»). Senza questa lettura «2011/83» diventava l'atto n. 2011 del 1983.
_DIRETTIVA_UE = re.compile(r"(?<![a-z0-9])(?:direttiva|dir)\s+(?:(?:ue|ce|cee)\s+)?(?:n\s+)?(?P<anno>(?:19|20)\d\d|\d{2})\s*/\s*"
                           r"(?P<num>\d{1,4})(?:\s*/\s*(?P<sigla>ue|cee|ce))?(?![0-9])")
# La Corte costituzionale abbreviata («Corte cost.», «C. cost.») contiene «cost», che da solo è la Costituzione:
# la corte va riconosciuta prima dei nomi degli atti.
_CONSULTA = re.compile(r"(?<![a-z0-9])(?:corte costituzionale|corte cost|c cost)(?![a-z0-9])")
# «TUE» scritto in maiuscolo (sigla del Trattato sull'Unione europea): in minuscolo è il possessivo («le tue spese»).
_SIGLA_TUE = re.compile(r"(?<![A-Za-z])T\.?U\.?E\.?(?![A-Za-z])")
_MESI = "gennaio|febbraio|marzo|aprile|maggio|giugno|luglio|agosto|settembre|ottobre|novembre|dicembre"
# Forma ufficiale: «decreto legislativo 9 aprile 2008, n. 81».
_ESTREMI_UFFICIALI = re.compile(rf"(?<![a-z0-9])(?P<tipo>{_TIPO})\s+(?:del\s+)?\d{{1,2}}\s+(?:{_MESI})\s+(?P<anno>\d{{4}})\s+n\s+(?P<num>\d{{1,5}})(?![0-9])")
_ARTICOLO = re.compile(rf"(?<![a-z0-9])(?:art|artt|articolo|articoli)\s+(?P<num>\d{{1,5}})(?:\s*(?P<suff>{_SUFF})(?:\s+(?P<sub>\d{{1,3}})(?!\s*/))?)?(?![a-z0-9/])")
_NUMERO_NUDO = re.compile(rf"^(?:art\s+|articolo\s+)?(?P<num>\d{{1,5}})(?:\s*(?P<suff>{_SUFF})(?:\s+(?P<sub>\d{{1,3}}))?)?$")
_COMMA = re.compile(r"(?<![a-z0-9])(?:comma|co)\s+(?P<comma>\d{1,3})(?![0-9])")
_ANNO = re.compile(r"(?<![0-9/])(19[4-9]\d|20[0-4]\d)(?![0-9/])")

CORTI = (
    ("consulta", "Corte costituzionale", ("corte costituzionale", "corte cost", "consulta", "c cost")),
    ("cassazione", "Corte di cassazione", ("corte di cassazione", "corte suprema di cassazione", "suprema corte",
                                            "cassazione", "cass", "sezioni unite", "ss uu", "sez un", "cass civ",
                                            "cass pen")),
    ("amministrativa", "Giustizia amministrativa", ("consiglio di stato", "cons stato", "giustizia amministrativa",
                                                     "tribunale amministrativo regionale", "tar", "cga")),
    ("merito", "Giudici di merito", ("corte d appello", "corte di appello", "tribunale", "giudice di pace")),
)
TIPI_DI_FONTE = (
    ("prassi", ("circolare", "circolari", "risoluzione", "risoluzioni", "interpello", "interpelli", "prassi", "inps",
                "agenzia delle entrate", "agenzia entrate", "messaggio inps")),
    ("gazzetta", ("gazzetta ufficiale", "gazzetta", "g u")),
    ("sentenze", ("sentenza", "sentenze", "ordinanza", "ordinanze", "massima", "massime", "giurisprudenza", "pronuncia",
                  "pronunce")),
)
_VUOTE = {"il", "lo", "la", "i", "gli", "le", "un", "una", "uno", "di", "del", "dello", "della", "dei", "degli", "delle",
          "a", "al", "allo", "alla", "ai", "agli", "alle", "da", "dal", "dalla", "in", "nel", "nella", "nei", "su",
          "sul", "sulla", "per", "con", "e", "ed", "o", "ex", "art", "artt", "articolo", "n", "nr", "numero", "comma",
          "sensi", "ai sensi", "che", "cosa", "dice", "prevede", "testo"}


@dataclass
class Domanda:
    testo: str
    normalizzata: str
    atto: AttoNoto | None = None
    # Estremi senza nome noto: (parte NIR del tipo o "", numero, anno a 4 cifre).
    estremi: tuple[str, str, str] | None = None
    sigla_estremi: str = ""
    articolo: str = ""          # «186», «126-bis», «473-bis.12»
    comma: str = ""
    corte: str = ""             # «cassazione», «consulta», «amministrativa», «merito»
    anno: str = ""
    sentenza: tuple[str, str] | None = None   # (numero, anno) di una sentenza citata
    ente: str = ""              # prassi: «INPS» o «Agenzia delle Entrate»
    tipi_suggeriti: list[str] = field(default_factory=list)
    parole: list[str] = field(default_factory=list)

    @property
    def descrizione(self) -> str:
        """Come il software ha letto la domanda, in italiano: «Codice della strada · art. 186»."""
        parti = []
        if self.atto:
            parti.append(f"{self.atto.nome} ({self.atto.sigla})" if self.atto.sigla != self.atto.nome else self.atto.nome)
        elif self.estremi:
            parti.append(self.sigla_estremi)
        if self.articolo:
            parti.append(f"art. {self.articolo}" + (f", comma {self.comma}" if self.comma else ""))
        if self.sentenza:
            parti.append(f"sentenza n. {self.sentenza[0]}/{self.sentenza[1]}")
        if self.corte:
            parti.append(next(nome for chiave, nome, _ in CORTI if chiave == self.corte))
        if self.ente:
            parti.append(self.ente)
        if self.anno:
            parti.append(f"anno {self.anno}")
        if self.parole:
            parti.append("parole: " + " ".join(self.parole))
        return " · ".join(parti)

    def come_dizionario(self) -> dict:
        return {
            "atto": {"chiave": self.atto.chiave, "nome": self.atto.nome, "sigla": self.atto.sigla,
                     "estremi": self.atto.estremi, "urn": self.atto.urn} if self.atto else None,
            "estremi": {"tipo": self.estremi[0], "numero": self.estremi[1], "anno": self.estremi[2],
                        "sigla": self.sigla_estremi} if self.estremi else None,
            "articolo": self.articolo, "comma": self.comma, "corte": self.corte, "anno": self.anno, "ente": self.ente,
            "sentenza": {"numero": self.sentenza[0], "anno": self.sentenza[1]} if self.sentenza else None,
            "tipi_suggeriti": list(self.tipi_suggeriti), "parole": list(self.parole), "descrizione": self.descrizione,
        }


def numero_articolo(numero: str, suffisso: str | None = None, sub: str | None = None) -> str:
    """«126», «bis» → «126-bis»; «473», «bis», «12» → «473-bis.12» (forma della biblioteca)."""
    valore = str(int(numero)) if numero.isdigit() else numero
    if suffisso:
        valore += f"-{suffisso}"
        if sub:
            valore += f".{sub}"
    return valore


def _anno4(anno: str) -> str:
    if len(anno) == 4:
        return anno
    return ("19" if int(anno) > 40 else "20") + anno


def _togli(testo: str, inizio: int, fine: int) -> str:
    return testo[:inizio] + " " * (fine - inizio) + testo[fine:]


def _tipo_da_scritto(scritto: str) -> tuple[str, str]:
    for modello, parte, sigla in TIPI:
        if re.fullmatch(modello, scritto or ""):
            return parte, sigla
    return "", ""


def leggi_domanda(testo: str) -> Domanda:
    """Scompone la domanda dell'avvocato. Funzione pura: nessun archivio consultato."""
    norm = normalizza(testo)
    d = Domanda(testo=str(testo or "").strip(), normalizzata=norm)
    resto = norm
    # 1. Sentenza citata per estremi (Cass. n. 12345/2023): gli estremi non sono quelli di una legge.
    from lex.testi_ufficiali import riconosci_sentenza

    sentenza = riconosci_sentenza(str(testo or ""))
    m = _CONSULTA.search(resto)
    if m:
        d.corte = "consulta"
        resto = _togli(resto, *m.span())
    nomi = trova_nomi(resto)
    if nomi:
        d.atto = nomi[0][0]
        for _atto, (inizio, fine) in nomi:
            resto = _togli(resto, inizio, fine)
    for chiave, _nome, sinonimi in CORTI:
        for sinonimo in sorted(sinonimi, key=len, reverse=True):
            m = re.search(rf"(?<![a-z0-9]){re.escape(sinonimo)}(?![a-z0-9])", resto)
            if m:
                d.corte = d.corte or chiave
                resto = _togli(resto, *m.span())
    if sentenza and (d.corte or not d.atto):
        d.sentenza = (sentenza.numero, sentenza.anno)
        d.corte = d.corte or {"costituzionale": "consulta", "consiglio di stato": "amministrativa",
                              "cga": "amministrativa", "tar": "amministrativa"}.get(sentenza.organo, "cassazione"
                                                                                     if sentenza.organo else "")
        m = re.search(rf"(?<![0-9]){re.escape(sentenza.numero)}\s*/\s*{sentenza.anno}", resto)
        if m:
            resto = _togli(resto, *m.span())
    if d.corte == "consulta" and not d.sentenza and not d.atto:
        # «C. cost., ord. n. 207/2018»: accanto alla Corte costituzionale numero e anno sono quelli della pronuncia.
        m = re.search(r"(?<![0-9/])(\d{1,5})\s*/\s*((?:19|20)\d\d)(?![0-9/])", resto)
        if m:
            d.sentenza = (str(int(m.group(1))), m.group(2))
            resto = _togli(resto, *m.span())
    if not d.atto and not d.sentenza:
        m = _REGOLAMENTO_UE.search(resto)
        noto = atto_per_estremi(m.group("a"), m.group("b")) if m else None
        if noto is not None:
            d.atto = noto
            resto = _togli(resto, *m.span())
    if not d.atto and not d.sentenza:
        m = _DIRETTIVA_UE.search(resto)
        if m:
            anno, numero = _anno4(m.group("anno")), str(int(m.group("num")))
            noto = atto_per_estremi(numero, anno)
            if noto is not None and noto.tipo.startswith("unione.europea"):
                d.atto = noto
            else:
                sigla = (m.group("sigla") or ("cee" if int(anno) < 1994 else "ce" if int(anno) < 2010 else "ue")).upper()
                d.estremi = ("direttiva", numero, anno)
                d.sigla_estremi = f"Direttiva {m.group('anno')}/{numero}/{sigla}"
            resto = _togli(resto, *m.span())
    if not d.atto and _SIGLA_TUE.search(str(testo or "")):
        d.atto = PER_CHIAVE["trattato_ue"]
        m = re.search(r"(?<![a-z0-9])t\s?u\s?e(?![a-z0-9])", resto)
        if m:
            resto = _togli(resto, *m.span())
    if not d.sentenza:
        m = _ESTREMI_UFFICIALI.search(resto) or _ESTREMI_DEL.search(resto) or _ESTREMI.search(resto)
        if m and not d.atto and not d.estremi:
            parte, sigla = _tipo_da_scritto(m.group("tipo") or "")
            anno = _anno4(m.group("anno"))
            noto = atto_per_estremi(m.group("num"), anno)
            if noto and (not parte or parte == noto.tipo):
                d.atto = noto
            else:
                d.estremi = (parte, str(int(m.group("num"))), anno)
                d.sigla_estremi = f"{sigla or 'Atto'} {int(m.group('num'))}/{anno}"
            resto = _togli(resto, *m.span())
        elif m and d.atto and d.atto.numero == str(int(m.group("num"))) and d.atto.data.startswith(_anno4(m.group("anno"))):
            resto = _togli(resto, *m.span())  # «codice della strada d.lgs. 285/1992»: stesso atto, scritto due volte
    m = _ARTICOLO.search(resto)
    if m:
        d.articolo = numero_articolo(m.group("num"), m.group("suff"), m.group("sub"))
        resto = _togli(resto, *m.span())
    m = _COMMA.search(resto)
    if m:
        d.comma = m.group("comma")
        resto = _togli(resto, *m.span())
    if (d.atto or d.estremi) and not d.articolo:
        m = _NUMERO_NUDO.match(" ".join(resto.split()))
        if m:  # «186 cds», «cds 126 bis»: il numero accanto al nome del codice è l'articolo
            d.articolo = numero_articolo(m.group("num"), m.group("suff"), m.group("sub"))
            resto = ""
    m = _ANNO.search(resto)
    if m:
        d.anno = m.group(1)
        resto = _togli(resto, *m.span())
    tolte: list[str] = []
    for tipo, parole in TIPI_DI_FONTE:
        for parola in sorted(parole, key=len, reverse=True):
            m = re.search(rf"(?<![a-z0-9]){re.escape(parola)}(?![a-z0-9])", resto)
            if m:
                tolte.append(parola)
                if tipo not in d.tipi_suggeriti:
                    d.tipi_suggeriti.append(tipo)
                if parola == "inps" or parola == "messaggio inps":
                    d.ente = "INPS"
                elif parola.startswith("agenzia"):
                    d.ente = "Agenzia delle Entrate"
                resto = _togli(resto, *m.span())
    if d.corte and "sentenze" not in d.tipi_suggeriti:
        d.tipi_suggeriti.insert(0, "sentenze")
    if d.atto or d.estremi:
        d.tipi_suggeriti.insert(0, "norme")
    d.parole = [p for p in resto.split() if p not in _VUOTE and len(p) > 1 and "/" not in p]
    if not d.parole and not (d.atto or d.estremi or d.articolo or d.sentenza):
        # «interpello», «risoluzione»: la parola è anche il nome della fonte, ma è l'unica cosa cercata.
        d.parole = [p for p in tolte if p not in _SOLO_FONTE]
    return d


# Parole che indicano solo dove cercare: da sole non sono un argomento di ricerca.
_SOLO_FONTE = {"prassi", "inps", "agenzia delle entrate", "agenzia entrate", "messaggio inps", "gazzetta ufficiale",
               "gazzetta", "g u", "sentenza", "sentenze", "massima", "massime", "giurisprudenza", "pronuncia", "pronunce"}


__all__ = ["CORTI", "Domanda", "leggi_domanda", "numero_articolo"]
