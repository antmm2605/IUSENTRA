"""Nomi comuni, sigle e abbreviazioni dei codici e dei testi unici di uso frequente.

L'avvocato scrive «codice della strada», «c.p.c.», «TUSL», «81/08», «testo unico edilizia»: qui ogni nome porta
all'atto preciso, con tipo, data e numero ufficiali e l'URN NIR di Normattiva (``urn:nir:stato:<tipo>:<data>;<n>``).
Data e numero di ogni voce sono controllati sul catalogo della biblioteca (atti importati da Normattiva) dal test
``tests/test_ricerca_unica_nomi_atti.py``: una voce che non trova il suo atto nel catalogo fa fallire il test.

Fonti: Normattiva (https://www.normattiva.it, URN NIR, D.P.R. 1092/1985 e L. 69/2009 art. 1); le sigle sono quelle
dell'uso forense e delle raccolte ufficiali dei codici.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass


@dataclass(frozen=True)
class AttoNoto:
    chiave: str
    nome: str          # «Codice della strada»
    sigla: str         # «D.Lgs. 285/1992» (estremi brevi)
    tipo: str          # parte NIR del tipo: «decreto.legislativo», «regio.decreto», «legge», ...
    data: str          # data dell'atto, ISO
    numero: str
    nomi: tuple[str, ...]
    tipo_catalogo: str = ""   # per gli atti senza numero (Costituzione, codice deontologico)

    @property
    def urn(self) -> str:
        if self.tipo == "costituzione":
            return f"urn:nir:stato:costituzione:{self.data}"
        if self.tipo == "cnf":
            return f"urn:cnf:codice.deontologico:{self.data}"
        return f"urn:nir:stato:{self.tipo}:{self.data};{self.numero}"

    @property
    def estremi(self) -> str:
        """«D.Lgs. 30/04/1992, n. 285»: estremi completi con la data in gg/mm/aaaa."""
        if not self.numero:
            return self.sigla
        anno, mese, giorno = self.data.split("-")
        return f"{self.sigla.split(' ')[0]} {giorno}/{mese}/{anno}, n. {self.numero}"


def _a(chiave, nome, sigla, tipo, data, numero, *nomi, tipo_catalogo=""):
    return AttoNoto(chiave, nome, sigla, tipo, data, numero, tuple(nomi), tipo_catalogo)


DLGS, DPR, RD, LEGGE = "decreto.legislativo", "decreto.del.presidente.della.repubblica", "regio.decreto", "legge"

ATTI_NOTI: tuple[AttoNoto, ...] = (
    _a("cost", "Costituzione della Repubblica italiana", "Costituzione", "costituzione", "1947-12-27", "",
       "costituzione", "cost", "carta costituzionale", tipo_catalogo="Costituzione"),
    _a("cc", "Codice civile", "R.D. 262/1942", RD, "1942-03-16", "262",
       "codice civile", "c c", "cc", "cod civ", "c civ"),
    _a("cpc", "Codice di procedura civile", "R.D. 1443/1940", RD, "1940-10-28", "1443",
       "codice di procedura civile", "codice procedura civile", "procedura civile", "c p c", "cpc", "cod proc civ"),
    _a("cp", "Codice penale", "R.D. 1398/1930", RD, "1930-10-19", "1398",
       "codice penale", "c p", "cp", "cod pen"),
    _a("cpp", "Codice di procedura penale", "D.P.R. 447/1988", DPR, "1988-09-22", "447",
       "codice di procedura penale", "codice procedura penale", "procedura penale", "c p p", "cpp", "cod proc pen"),
    _a("cds", "Codice della strada", "D.Lgs. 285/1992", DLGS, "1992-04-30", "285",
       "nuovo codice della strada", "codice della strada", "codice strada", "codice stradale", "cod strada",
       "c d s", "cds"),
    _a("tusl", "Testo unico sulla salute e sicurezza sul lavoro", "D.Lgs. 81/2008", DLGS, "2008-04-09", "81",
       "testo unico sulla salute e sicurezza sul lavoro", "testo unico sulla sicurezza sul lavoro",
       "testo unico sicurezza sul lavoro", "testo unico sicurezza lavoro", "testo unico sicurezza",
       "codice della sicurezza sul lavoro", "codice sicurezza sul lavoro", "codice sicurezza lavoro",
       "sicurezza sul lavoro", "t u sicurezza", "tusl", "t u s l", "81/08", "dlgs 81", "d lgs 81"),
    _a("tub", "Testo unico bancario", "D.Lgs. 385/1993", DLGS, "1993-09-01", "385",
       "testo unico delle leggi in materia bancaria e creditizia", "testo unico bancario", "t u bancario", "tub", "t u b"),
    _a("tuf", "Testo unico della finanza", "D.Lgs. 58/1998", DLGS, "1998-02-24", "58",
       "testo unico della finanza", "testo unico finanza", "testo unico finanziario", "t u finanza", "tuf", "t u f"),
    _a("tue", "Testo unico dell'edilizia", "D.P.R. 380/2001", DPR, "2001-06-06", "380",
       "testo unico dell edilizia", "testo unico edilizia", "testo unico edilizio", "t u edilizia", "codice edilizia"),
    _a("consumo", "Codice del consumo", "D.Lgs. 206/2005", DLGS, "2005-09-06", "206",
       "codice del consumo", "codice consumo", "cod cons"),
    _a("privacy", "Codice in materia di protezione dei dati personali", "D.Lgs. 196/2003", DLGS, "2003-06-30", "196",
       "codice in materia di protezione dei dati personali", "codice della privacy", "codice privacy",
       "codice protezione dati personali", "codice protezione dati"),
    _a("appalti", "Codice dei contratti pubblici", "D.Lgs. 36/2023", DLGS, "2023-03-31", "36",
       "codice dei contratti pubblici", "codice contratti pubblici", "nuovo codice degli appalti", "codice degli appalti",
       "codice appalti", "nuovo codice appalti"),
    _a("ccii", "Codice della crisi d'impresa e dell'insolvenza", "D.Lgs. 14/2019", DLGS, "2019-01-12", "14",
       "codice della crisi d impresa e dell insolvenza", "codice della crisi d impresa", "codice della crisi",
       "codice crisi d impresa", "codice crisi", "ccii", "c c i i", "cci"),
    _a("cpa", "Codice del processo amministrativo", "D.Lgs. 104/2010", DLGS, "2010-07-02", "104",
       "codice del processo amministrativo", "codice processo amministrativo", "c p a", "cpa"),
    _a("tui", "Testo unico sull'immigrazione", "D.Lgs. 286/1998", DLGS, "1998-07-25", "286",
       "testo unico sull immigrazione", "testo unico dell immigrazione", "testo unico immigrazione", "t u immigrazione",
       "tui"),
    _a("stupefacenti", "Testo unico sugli stupefacenti", "D.P.R. 309/1990", DPR, "1990-10-09", "309",
       "testo unico sugli stupefacenti", "testo unico stupefacenti", "t u stupefacenti", "legge stupefacenti"),
    _a("navigazione", "Codice della navigazione", "R.D. 327/1942", RD, "1942-03-30", "327",
       "codice della navigazione", "codice navigazione", "cod nav"),
    _a("assicurazioni", "Codice delle assicurazioni private", "D.Lgs. 209/2005", DLGS, "2005-09-07", "209",
       "codice delle assicurazioni private", "codice delle assicurazioni", "codice assicurazioni", "cod ass"),
    _a("riti", "Riti civili speciali (semplificazione dei riti)", "D.Lgs. 150/2011", DLGS, "2011-09-01", "150",
       "semplificazione dei riti", "riti civili speciali", "decreto riti"),
    _a("cad", "Codice dell'amministrazione digitale", "D.Lgs. 82/2005", DLGS, "2005-03-07", "82",
       "codice dell amministrazione digitale", "codice amministrazione digitale", "cad"),
    _a("tuir", "Testo unico delle imposte sui redditi", "D.P.R. 917/1986", DPR, "1986-12-22", "917",
       "testo unico delle imposte sui redditi", "testo unico imposte sui redditi", "tuir"),
    _a("ambiente", "Codice dell'ambiente", "D.Lgs. 152/2006", DLGS, "2006-04-03", "152",
       "codice dell ambiente", "codice ambiente", "testo unico ambientale", "t u ambiente"),
    _a("fallimentare", "Legge fallimentare", "R.D. 267/1942", RD, "1942-03-16", "267",
       "legge fallimentare", "l fall"),
    _a("statuto", "Statuto dei lavoratori", "L. 300/1970", LEGGE, "1970-05-20", "300",
       "statuto dei lavoratori", "statuto lavoratori"),
    _a("antimafia", "Codice delle leggi antimafia", "D.Lgs. 159/2011", DLGS, "2011-09-06", "159",
       "codice delle leggi antimafia", "codice antimafia"),
    _a("spese_giustizia", "Testo unico sulle spese di giustizia", "D.P.R. 115/2002", DPR, "2002-05-30", "115",
       "testo unico sulle spese di giustizia", "testo unico spese di giustizia", "t u spese di giustizia", "tusg"),
    _a("tuel", "Testo unico degli enti locali", "D.Lgs. 267/2000", DLGS, "2000-08-18", "267",
       "testo unico degli enti locali", "testo unico enti locali", "tuel"),
    _a("enti_231", "Responsabilità amministrativa degli enti", "D.Lgs. 231/2001", DLGS, "2001-06-08", "231",
       "responsabilita amministrativa degli enti", "decreto 231"),
    _a("locazioni", "Disciplina delle locazioni abitative", "L. 431/1998", LEGGE, "1998-12-09", "431",
       "legge sulle locazioni abitative", "legge locazioni abitative", "legge locazioni"),
    _a("equo_canone", "Equo canone (locazione di immobili urbani)", "L. 392/1978", LEGGE, "1978-07-27", "392",
       "legge sull equo canone", "legge equo canone", "equo canone"),
    _a("iva", "Decreto IVA", "D.P.R. 633/1972", DPR, "1972-10-26", "633",
       "decreto iva", "legge iva"),
    _a("accertamento", "Disposizioni sull'accertamento delle imposte sui redditi", "D.P.R. 600/1973", DPR,
       "1973-09-29", "600", "decreto accertamento", "accertamento delle imposte sui redditi"),
    _a("procedimento", "Legge sul procedimento amministrativo", "L. 241/1990", LEGGE, "1990-08-07", "241",
       "legge sul procedimento amministrativo", "legge procedimento amministrativo", "legge 241"),
    _a("documentazione", "Testo unico sulla documentazione amministrativa", "D.P.R. 445/2000", DPR, "2000-12-28",
       "445", "testo unico sulla documentazione amministrativa", "testo unico documentazione amministrativa"),
    _a("mediazione", "Mediazione civile e commerciale", "D.Lgs. 28/2010", DLGS, "2010-03-04", "28",
       "decreto mediazione", "mediazione civile e commerciale"),
    _a("cdf", "Codice deontologico forense", "Codice deontologico forense", "cnf", "2014-01-31", "",
       "codice deontologico forense", "codice deontologico", "cdf", tipo_catalogo="Codice deontologico"),
)

PER_CHIAVE = {atto.chiave: atto for atto in ATTI_NOTI}


def normalizza(testo: str) -> str:
    """Minuscole senza accenti; punteggiatura → spazio (restano lettere, cifre e «/»). «c.p.c.» → «c p c»."""
    base = unicodedata.normalize("NFKD", str(testo or "").lower().replace("’", "'"))
    base = "".join(c for c in base if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^a-z0-9/]+", " ", base).split())


# Nomi più lunghi prima: «codice di procedura civile» vince su «codice civile», «c p c» su «c p».
_NOMI = sorted(((normalizza(nome), atto) for atto in ATTI_NOTI for nome in atto.nomi), key=lambda v: -len(v[0]))
_RE_NOMI = [(re.compile(rf"(?<![a-z0-9/]){re.escape(nome)}(?![a-z0-9/])"), nome, atto) for nome, atto in _NOMI]


def trova_nomi(testo_normalizzato: str) -> list[tuple[AttoNoto, tuple[int, int]]]:
    """Atti nominati nel testo già normalizzato, con la posizione; un tratto di testo vale per un solo atto."""
    occupati: list[tuple[int, int]] = []
    trovati: list[tuple[AttoNoto, tuple[int, int]]] = []
    for modello, _nome, atto in _RE_NOMI:
        for m in modello.finditer(testo_normalizzato):
            if any(m.start() < fine and inizio < m.end() for inizio, fine in occupati):
                continue
            occupati.append(m.span())
            if all(a.chiave != atto.chiave for a, _ in trovati):
                trovati.append((atto, m.span()))
    return sorted(trovati, key=lambda v: v[1][0])


def atto_per_estremi(numero: str, data_o_anno: str) -> AttoNoto | None:
    """L'atto noto con quel numero e quella data (o anno): «81» e «2008» → TUSL."""
    for atto in ATTI_NOTI:
        if atto.numero == str(numero).lstrip("0") and atto.data.startswith(str(data_o_anno)):
            return atto
    return None


__all__ = ["ATTI_NOTI", "AttoNoto", "PER_CHIAVE", "atto_per_estremi", "normalizza", "trova_nomi"]
