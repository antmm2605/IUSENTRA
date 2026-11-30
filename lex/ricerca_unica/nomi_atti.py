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
        if ":" in self.tipo:  # atti dei ministeri: «urn:nir:ministero.giustizia:decreto:2014-03-10;55»
            return f"urn:nir:{self.tipo}:{self.data};{self.numero}"
        return f"urn:nir:stato:{self.tipo}:{self.data};{self.numero}"

    @property
    def estremi(self) -> str:
        """«D.Lgs. 30/04/1992, n. 285»: estremi completi con la data in gg/mm/aaaa; atti UE con la sigla d'uso."""
        if not self.numero or self.tipo.startswith("unione.europea"):
            return self.sigla
        anno, mese, giorno = self.data.split("-")
        return f"{self.sigla.split(' ')[0]} {giorno}/{mese}/{anno}, n. {self.numero}"


def _a(chiave, nome, sigla, tipo, data, numero, *nomi, tipo_catalogo=""):
    return AttoNoto(chiave, nome, sigla, tipo, data, numero, tuple(nomi), tipo_catalogo)


DLGS, DPR, RD, LEGGE = "decreto.legislativo", "decreto.del.presidente.della.repubblica", "regio.decreto", "legge"
UE_TRATTATO, UE_REG = "unione.europea:trattato", "unione.europea:regolamento"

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
       "sicurezza sul lavoro", "sicurezza su lavoro", "sicurezza del lavoro", "sicurezza nei luoghi di lavoro",
       "salute e sicurezza sul lavoro", "salute e sicurezza nei luoghi di lavoro", "sicurezza lavoro",
       "t u sicurezza", "tusl", "t u s l", "81/08", "dlgs 81", "d lgs 81"),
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
    # Leggi speciali di uso quotidiano nello studio (estremi verificati sul catalogo della biblioteca il 29/11/2026).
    _a("divorzio", "Legge sul divorzio", "L. 898/1970", LEGGE, "1970-12-01", "898",
       "legge sul divorzio", "legge divorzio", "legge 898", "disciplina dei casi di scioglimento del matrimonio"),
    _a("disp_att_cc", "Disposizioni di attuazione del codice civile", "R.D. 318/1942", RD, "1942-03-30", "318",
       "disposizioni di attuazione del codice civile", "disposizioni attuazione codice civile", "disp att c c",
       "disp att cc", "disp att cod civ"),
    _a("disp_att_cpc", "Disposizioni di attuazione del codice di procedura civile", "R.D. 1368/1941", RD,
       "1941-12-18", "1368", "disposizioni di attuazione del codice di procedura civile",
       "disposizioni attuazione codice procedura civile", "disp att c p c", "disp att cpc"),
    _a("disp_att_cpp", "Norme di attuazione del codice di procedura penale", "D.Lgs. 271/1989", DLGS, "1989-07-28",
       "271", "disposizioni di attuazione del codice di procedura penale", "norme di attuazione del codice di procedura penale",
       "disp att c p p", "disp att cpp"),
    _a("contribuente", "Statuto dei diritti del contribuente", "L. 212/2000", LEGGE, "2000-07-27", "212",
       "statuto dei diritti del contribuente", "statuto del contribuente", "statuto contribuente"),
    _a("sanzioni_tributarie", "Sanzioni amministrative tributarie", "D.Lgs. 472/1997", DLGS, "1997-12-18", "472",
       "sanzioni amministrative tributarie", "decreto sanzioni tributarie", "sanzioni tributarie"),
    _a("adesione", "Accertamento con adesione e conciliazione giudiziale", "D.Lgs. 218/1997", DLGS, "1997-06-19",
       "218", "decreto accertamento con adesione", "decreto adesione"),
    _a("processo_tributario", "Disposizioni sul processo tributario", "D.Lgs. 546/1992", DLGS, "1992-12-31", "546",
       "disposizioni sul processo tributario", "decreto processo tributario", "legge processo tributario"),
    _a("reati_tributari", "Reati tributari", "D.Lgs. 74/2000", DLGS, "2000-03-10", "74",
       "reati tributari", "decreto reati tributari", "legge reati tributari"),
    _a("successioni", "Testo unico dell'imposta sulle successioni e donazioni", "D.Lgs. 346/1990", DLGS, "1990-10-31",
       "346", "testo unico dell imposta sulle successioni e donazioni", "testo unico imposta sulle successioni",
       "testo unico successioni e donazioni", "testo unico sulle successioni", "imposta sulle successioni e donazioni",
       "imposta di successione"),
    _a("cedolare", "Federalismo fiscale municipale (cedolare secca)", "D.Lgs. 23/2011", DLGS, "2011-03-14", "23",
       "federalismo fiscale municipale", "decreto cedolare secca"),
    _a("forense", "Legge professionale forense", "L. 247/2012", LEGGE, "2012-12-31", "247",
       "nuova disciplina dell ordinamento della professione forense", "ordinamento della professione forense",
       "legge professionale forense", "legge forense", "nuova legge professionale", "legge professionale"),
    _a("parametri_forensi", "Parametri forensi (D.M. 55/2014)", "D.M. 55/2014", "ministero.giustizia:decreto",
       "2014-03-10", "55", "parametri forensi", "decreto parametri", "dm 55/2014", "d m 55/2014", "tabelle forensi",
       "parametri per la liquidazione dei compensi"),
    _a("equo_compenso", "Equo compenso delle prestazioni professionali", "L. 49/2023", LEGGE, "2023-04-21", "49",
       "legge sull equo compenso", "legge equo compenso"),
    _a("notifiche_avvocati", "Notificazioni degli avvocati", "L. 53/1994", LEGGE, "1994-01-21", "53",
       "legge sulle notifiche degli avvocati", "notificazioni degli avvocati", "notifiche degli avvocati",
       "notifica in proprio", "notifiche in proprio"),
    _a("militare", "Codice dell'ordinamento militare", "D.Lgs. 66/2010", DLGS, "2010-03-15", "66",
       "codice dell ordinamento militare", "codice ordinamento militare"),
    _a("usura", "Legge sull'usura", "L. 108/1996", LEGGE, "1996-03-07", "108",
       "legge sull usura", "legge usura", "legge antiusura"),
    _a("sovraindebitamento", "Usura, estorsione e sovraindebitamento", "L. 3/2012", LEGGE, "2012-01-27", "3",
       "legge sul sovraindebitamento", "legge salva suicidi"),
    _a("licenziamenti", "Legge sui licenziamenti individuali", "L. 604/1966", LEGGE, "1966-07-15", "604",
       "legge sui licenziamenti individuali", "norme sui licenziamenti individuali", "legge 604"),
    _a("tutele_crescenti", "Contratto a tutele crescenti", "D.Lgs. 23/2015", DLGS, "2015-03-04", "23",
       "contratto a tutele crescenti", "tutele crescenti", "jobs act"),
    _a("contratti_lavoro", "Disciplina organica dei contratti di lavoro", "D.Lgs. 81/2015", DLGS, "2015-06-15", "81",
       "disciplina organica dei contratti di lavoro", "codice dei contratti di lavoro"),
    _a("naspi", "NASpI e ammortizzatori sociali", "D.Lgs. 22/2015", DLGS, "2015-03-04", "22",
       "decreto naspi"),
    _a("maternita", "Testo unico maternità e paternità", "D.Lgs. 151/2001", DLGS, "2001-03-26", "151",
       "testo unico maternita e paternita", "testo unico sulla maternita", "testo unico maternita", "t u maternita"),
    _a("handicap", "Legge quadro sull'handicap", "L. 104/1992", LEGGE, "1992-02-05", "104",
       "legge quadro sull handicap", "legge quadro handicap"),
    _a("pensioni", "Riforma del sistema pensionistico", "L. 335/1995", LEGGE, "1995-08-08", "335",
       "riforma del sistema pensionistico", "riforma dini"),
    _a("invalidi_civili", "Invalidi civili", "L. 118/1971", LEGGE, "1971-03-30", "118",
       "legge sugli invalidi civili", "legge invalidi civili"),
    _a("depenalizzazione", "Sanzioni amministrative (legge di depenalizzazione)", "L. 689/1981", LEGGE, "1981-11-24",
       "689", "legge di depenalizzazione", "legge depenalizzazione", "legge 689"),
    _a("responsabilita_sanitaria", "Responsabilità sanitaria (legge Gelli-Bianco)", "L. 24/2017", LEGGE, "2017-03-08",
       "24", "legge gelli bianco", "legge gelli", "responsabilita professionale sanitaria"),
    _a("adozione", "Diritto del minore ad una famiglia (adozione)", "L. 184/1983", LEGGE, "1983-05-04", "184",
       "legge sull adozione", "legge adozione", "diritto del minore ad una famiglia"),
    _a("unioni_civili", "Unioni civili e convivenze", "L. 76/2016", LEGGE, "2016-05-20", "76",
       "legge sulle unioni civili", "legge cirinna"),
    _a("cittadinanza", "Legge sulla cittadinanza", "L. 91/1992", LEGGE, "1992-02-05", "91",
       "legge sulla cittadinanza", "legge cittadinanza"),
    _a("qualifiche", "Protezione internazionale (decreto qualifiche)", "D.Lgs. 251/2007", DLGS, "2007-11-19", "251",
       "decreto qualifiche"),
    _a("procedure_asilo", "Procedure per la protezione internazionale", "D.Lgs. 25/2008", DLGS, "2008-01-28", "25",
       "decreto procedure"),
    _a("antiriciclaggio", "Antiriciclaggio", "D.Lgs. 231/2007", DLGS, "2007-11-21", "231",
       "decreto antiriciclaggio", "normativa antiriciclaggio"),
    _a("proprieta_industriale", "Codice della proprietà industriale", "D.Lgs. 30/2005", DLGS, "2005-02-10", "30",
       "codice della proprieta industriale", "codice proprieta industriale", "cpi"),
    _a("beni_culturali", "Codice dei beni culturali e del paesaggio", "D.Lgs. 42/2004", DLGS, "2004-01-22", "42",
       "codice dei beni culturali e del paesaggio", "codice dei beni culturali", "codice del paesaggio",
       "codice beni culturali"),
    _a("ricorsi_amministrativi", "Ricorsi amministrativi", "D.P.R. 1199/1971", DPR, "1971-11-24", "1199",
       "ricorsi amministrativi", "decreto ricorsi amministrativi"),
    _a("pec", "Regolamento sulla posta elettronica certificata", "D.P.R. 68/2005", DPR, "2005-02-11", "68",
       "regolamento pec", "regolamento posta elettronica certificata"),
    _a("trasparenza", "Trasparenza e accesso civico", "D.Lgs. 33/2013", DLGS, "2013-03-14", "33",
       "decreto trasparenza", "accesso civico generalizzato foia"),
    _a("lavoro_agile", "Lavoro autonomo e lavoro agile", "L. 81/2017", LEGGE, "2017-05-22", "81",
       "legge sul lavoro agile", "jobs act del lavoro autonomo"),
    _a("causa_servizio", "Riconoscimento della causa di servizio", "D.P.R. 461/2001", DPR, "2001-10-29", "461",
       "regolamento causa di servizio", "riconoscimento della dipendenza delle infermita da causa di servizio"),
    # Diritto dell'Unione europea: trattati (GUUE C 202 del 07/06/2016, lex/normativa/ue_trattati.py) e regolamenti
    # (lex/normativa/ue_regolamenti.py), con data e numero del catalogo della biblioteca (testo da EUR-Lex).
    _a("trattato_ue", "Trattato sull'Unione europea", "TUE", UE_TRATTATO, "2016-06-07", "tue",
       "trattato sull unione europea", "trattato unione europea", "trattato ue"),
    _a("tfue", "Trattato sul funzionamento dell'Unione europea", "TFUE", UE_TRATTATO, "2016-06-07", "tfue",
       "trattato sul funzionamento dell unione europea", "trattato sul funzionamento dell ue",
       "trattato funzionamento unione europea", "tfue", "t f u e"),
    _a("carta_ue", "Carta dei diritti fondamentali dell'Unione europea", "Carta UE", UE_TRATTATO, "2016-06-07",
       "carta_ue", "carta dei diritti fondamentali dell unione europea", "carta dei diritti fondamentali dell ue",
       "carta dei diritti fondamentali", "carta di nizza", "carta ue", "cdfue"),
    _a("gdpr", "Regolamento generale sulla protezione dei dati (GDPR)", "Reg. (UE) 2016/679", UE_REG, "2016-04-27",
       "679", "regolamento generale sulla protezione dei dati", "regolamento europeo sulla protezione dei dati",
       "regolamento privacy", "regolamento ue privacy", "regolamento europeo privacy", "gdpr", "rgpd"),
    _a("bruxelles_i_bis", "Regolamento Bruxelles I-bis (competenza giurisdizionale e sentenze)", "Reg. (UE) 1215/2012",
       UE_REG, "2012-12-12", "1215", "regolamento bruxelles i bis", "bruxelles i bis", "bruxelles 1 bis",
       "regolamento bruxelles 1 bis"),
    _a("roma_i", "Regolamento Roma I (legge applicabile alle obbligazioni contrattuali)", "Reg. (CE) 593/2008",
       UE_REG, "2008-06-17", "593", "regolamento roma i", "regolamento roma 1", "reg roma i"),
    _a("roma_ii", "Regolamento Roma II (legge applicabile alle obbligazioni extracontrattuali)", "Reg. (CE) 864/2007",
       UE_REG, "2007-07-11", "864", "regolamento roma ii", "regolamento roma 2", "reg roma ii"),
    _a("notifica_ue", "Regolamento sulla notificazione degli atti nell'UE", "Reg. (UE) 2020/1784", UE_REG,
       "2020-11-25", "1784", "regolamento sulla notificazione degli atti", "regolamento notificazione atti",
       "regolamento notifiche ue", "regolamento europeo sulle notifiche"),
    _a("prove_ue", "Regolamento sull'assunzione delle prove nell'UE", "Reg. (UE) 2020/1783", UE_REG, "2020-11-25",
       "1783", "regolamento sull assunzione delle prove", "regolamento prove ue"),
    _a("successioni_ue", "Regolamento europeo sulle successioni", "Reg. (UE) 650/2012", UE_REG, "2012-07-04", "650",
       "regolamento successioni", "regolamento europeo sulle successioni", "regolamento ue successioni"),
    _a("bruxelles_ii_ter", "Regolamento Bruxelles II-ter (matrimonio, responsabilità genitoriale)", "Reg. (UE) 2019/1111",
       UE_REG, "2019-06-25", "1111", "regolamento bruxelles ii ter", "bruxelles ii ter", "bruxelles 2 ter"),
    _a("ingiunzione_ue", "Procedimento europeo d'ingiunzione di pagamento", "Reg. (CE) 1896/2006", UE_REG,
       "2006-12-12", "1896", "procedimento europeo d ingiunzione di pagamento",
       "procedimento europeo di ingiunzione di pagamento", "ingiunzione di pagamento europea", "ingiunzione europea",
       "decreto ingiuntivo europeo"),
    _a("modesta_entita_ue", "Procedimento europeo per le controversie di modesta entità", "Reg. (CE) 861/2007",
       UE_REG, "2007-07-11", "861", "procedimento europeo per le controversie di modesta entita",
       "controversie di modesta entita", "small claims"),
    _a("insolvenza_ue", "Regolamento europeo sulle procedure di insolvenza", "Reg. (UE) 2015/848", UE_REG,
       "2015-05-20", "848", "regolamento sulle procedure di insolvenza", "regolamento insolvenza",
       "regolamento europeo insolvenza"),
    _a("ai_act", "Regolamento sull'intelligenza artificiale (AI Act)", "Reg. (UE) 2024/1689", UE_REG, "2024-06-13",
       "1689", "regolamento sull intelligenza artificiale", "regolamento intelligenza artificiale", "ai act",
       "regolamento ia", "regolamento ai"),
    _a("passeggeri_aerei", "Diritti dei passeggeri aerei", "Reg. (CE) 261/2004", UE_REG, "2004-02-11", "261",
       "regolamento passeggeri aerei", "diritti dei passeggeri aerei", "negato imbarco"),
    _a("eidas", "Regolamento eIDAS (identificazione elettronica e firme)", "Reg. (UE) 910/2014", UE_REG, "2014-07-23",
       "910", "regolamento eidas", "eidas"),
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
    """L'atto noto con quel numero e quella data (o anno): «81» e «2008» → TUSL. I regolamenti UE dal 2015 si citano
    con l'anno prima («2016/679»): se il primo numero è un anno, si prova anche l'ordine inverso."""
    for atto in ATTI_NOTI:
        if atto.numero == str(numero).lstrip("0") and atto.data.startswith(str(data_o_anno)):
            return atto
    if re.fullmatch(r"(?:19|20)\d\d", str(numero)) and str(data_o_anno).isdigit() and len(str(data_o_anno)) <= 4:
        for atto in ATTI_NOTI:
            if atto.tipo.startswith("unione.europea") and atto.numero == str(data_o_anno).lstrip("0") \
                    and atto.data.startswith(str(numero)):
                return atto
    return None


__all__ = ["ATTI_NOTI", "AttoNoto", "PER_CHIAVE", "atto_per_estremi", "normalizza", "trova_nomi"]
