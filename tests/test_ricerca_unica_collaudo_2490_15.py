"""Difetti del collaudo a vista della 2.490.15 nella casella unica «Cerca norme, sentenze e prassi».

- Prima ricerca dopo il riavvio: oltre i 2 secondi diceva «non ha risposto»; ora il worker si riscalda all'avvio e,
  finché non è pronto, la ricerca aspetta di più.
- Sentenze che citano un articolo (art. 2051 c.c.): il brano è il passo che cita l'articolo, non l'intestazione con
  difensori e codici fiscali; i codici fiscali non compaiono nei brani; la giustizia amministrativa vale solo se cita
  l'articolo («prot. 2051/2004» o la carta docente non sono l'art. 2051 c.c.).
- «usucapione»: prima gli articoli dei codici con l'istituto nella rubrica (artt. 1158 ss. c.c.), poi le leggi speciali.
- Gazzetta Ufficiale: per parole comuni («prescrizione») vale la pertinenza fra le prime corrispondenze, non la data.
"""
from __future__ import annotations

import time
from pathlib import Path
from threading import Event

import pytest

import lex.ricerca_unica as ricerca_unica
from lex.ricerca_unica import altre_fonti, norme, sentenze
from lex.ricerca_unica.domanda import leggi_domanda
from lex.ricerca_unica.risultato import Risultato, senza_codici_fiscali
from tests.test_ricerca_unica import _catalogo_prova, _corpus

V = 3 * 10**12  # VIGENTE_BASE della biblioteca

INTESTAZIONE = ("REPUBBLICA ITALIANA LA CORTE SUPREMA DI CASSAZIONE ricorso proposto da Mario Rossi rappresentato e "
                "difeso dall'avv. Alberto Bonaiti (c.f. BNTLRT62B14E507W) e dall'avv. Silvia Braga (c.f.BRGSLV70A64F704J), "
                "con domicilio digitale ex lege - ricorrente - contro Comune di Milano. ")


# ---------------------------------------------------------------- codici fiscali

def test_i_codici_fiscali_non_compaiono_nei_brani():
    testo = senza_codici_fiscali(INTESTAZIONE + "Omocodico RSSMRA8LA01H50LU; codice fiscale: CSRNDR59R14L736Y.")
    assert "BNTLRT62B14E507W" not in testo and "BRGSLV70A64F704J" not in testo and "CSRNDR59R14L736Y" not in testo
    assert "RSSMRA8LA01H50LU" not in testo and testo.count("[c.f. omesso]") == 4 and "c.f. [c.f." not in testo
    # Sigle e numeri qualsiasi restano.
    assert senza_codici_fiscali("ABCDEFGHILMNOPQR, R.G. 12112/2023, D.Lgs. 81/2008") == "ABCDEFGHILMNOPQR, R.G. 12112/2023, D.Lgs. 81/2008"
    r = Risultato(tipo="sentenze", chiave="k", titolo="Cass.", brano="difeso dall'avv. X (c.f. BNTLRT62B14E507W)")
    assert r.come_dizionario()["brano"] == "difeso dall'avv. X ([c.f. omesso])"


# ---------------------------------------------------------------- sentenze che citano l'articolo

def test_regola_della_citazione_come_l_indice_ma_non_un_numero_qualsiasi():
    regola = sentenze.regola_citazione(sentenze.interrogazioni_articolo(leggi_domanda("art. 2051 c.c.")))
    for cita in ("ai sensi dell'art.2051 c.c. il custode", "art. 2051, c. c.", "articolo 2051 del codice civile",
                 "artt. 2043 e 2051 cod. civ."):
        assert sentenze.cita_articolo(cita, regola), cita
    for non_cita in ("prot. 2051/2004 del Ministero", "12051 c.c.", "carta docente n. 2051", "art. 2052 c.c."):
        assert not sentenze.cita_articolo(non_cita, regola), non_cita
    assert sentenze.regola_citazione([]) is None and sentenze.regola_citazione(['"2051"']) is None


def test_il_brano_e_il_passo_che_cita_l_articolo_anche_lontano_dall_inizio(tmp_path):
    lungo = (INTESTAZIONE + "FATTI DI CAUSA Il ricorrente conveniva il Comune. " + "Considerazioni sul giudizio. " * 600
             + "Il motivo è fondato. La responsabilità ex art. 2051 c.c. ha natura oggettiva e prescinde dalla colpa del custode. "
             + "Spese come da dispositivo.")
    assert lungo.index("2051") > 8000  # oltre la vecchia lettura dei primi 8.000 caratteri
    archivio = _corpus(tmp_path / "pubblico.db", [(1, "29825", 2026, "Corte di Cassazione — civile", "", lungo)])
    righe, totale = sentenze.cerca_in_archivio(archivio, leggi_domanda("art. 2051 c.c."), nome_fonte="Corte di cassazione — SentenzeWeb",
                                               scadenza=time.monotonic() + 5)
    assert totale == 1
    brano = righe[0]["brano_testo"]
    assert brano.startswith("…La responsabilità ex art. 2051 c.c. ha natura oggettiva")
    assert "Bonaiti" not in brano and "c.f." not in brano
    assert righe[0]["evidenzia"] == ["art. 2051 c.c."]
    r = sentenze.risultato_da_riga(righe[0], nome_fonte="Corte di cassazione — SentenzeWeb")
    assert r.dettagli["evidenzia"] == ["art. 2051 c.c."] and r.dettagli["passo"] == "citazione"
    assert r.dettagli["sezione"] == "3" and r.dettagli["organo"] == "Corte di Cassazione — civile"
    assert r.link == f"/giurisprudenza/?sentenzeweb={righe[0]['id']}"  # lettore interno della Cassazione
    assert r.data == "10/05/2026"


def test_senza_citazione_ne_parole_il_brano_parte_dalla_motivazione():
    testo = INTESTAZIONE + "FATTI DI CAUSA Il ricorrente conveniva il Comune per i danni."
    brano = sentenze._brano_testo(testo, [], citazione=None)
    assert brano.startswith("…FATTI DI CAUSA") and "BNTLRT62B14E507W" not in brano


def test_giustizia_amministrativa_vale_solo_se_cita_l_articolo():
    d = leggi_domanda("art. 2051 c.c.")
    ga = lambda: [  # noqa: E731
        {"numero": "202602051", "anno": "2026", "nome_sede": "TAR Lazio", "tipo": "Sentenza", "pubblicato_il": "2026-03-01",
         "oggetto": "Carta docente - prot. 2051/2004", "url": "https://ga.example/1"},
        {"numero": "202600777", "anno": "2026", "nome_sede": "Consiglio di Stato", "tipo": "Sentenza", "pubblicato_il": "2026-02-01",
         "oggetto": "Risarcimento del danno da cosa in custodia ex art. 2051 c.c. per buca stradale", "url": "https://ga.example/2"}]
    openga = lambda: [{"registro": "2051/2004", "published_at": "2004", "title": "TAR Puglia, sentenza n. 2051/2004",  # noqa: E731
                       "content": "Oggetto: prot. 2051/2004", "reader_href": "/l", "official_url": "https://ga.example/3"}]
    risultati, avvisi, _ = sentenze.cerca_sentenze(d, archivi=[], scadenza=time.monotonic() + 5, ga=ga, openga=openga)
    assert not avvisi and [r.titolo for r in risultati] == ["Consiglio di Stato, sentenza n. 777/2026"]
    # Senza articolo nella domanda le parole bastano, come prima.
    risultati, _, _ = sentenze.cerca_sentenze(leggi_domanda("carta docente"), archivi=[], scadenza=time.monotonic() + 5,
                                              ga=ga, openga=openga)
    assert len(risultati) == 3


# ---------------------------------------------------------------- istituto nella rubrica dei codici

def test_usucapione_prima_gli_articoli_del_codice_civile(monkeypatch):
    _catalogo_prova(monkeypatch)
    codice_civile = {"id": V + 262, "label": "Regio decreto 262/1942 — Approvazione del testo del Codice civile",
                     "title": "Codice civile", "tipo": "Regio decreto", "numero": "262", "data_atto": "1942-03-16",
                     "articles": 3200, "urn": "urn:nir:stato:regio.decreto:1942-03-16;262"}
    vigenti = norme._catalogo_vigenti({}) + [codice_civile]
    monkeypatch.setattr(norme, "_catalogo_vigenti", lambda config: vigenti)
    norme._CACHE_INDICE.clear()
    indice = norme.indice_catalogo({})
    cc = norme._migliore(norme._edizioni_atto(indice, norme.PER_CHIAVE["cc"]))[0]
    assert cc["_origine"] == "vigenti"
    articoli = [{"id": V + 1, "numero": "1158", "rubrica": "Usucapione dei beni immobili e dei diritti reali immobiliari"},
                {"id": V + 2, "numero": "1159", "rubrica": "Usucapione decennale"},
                {"id": V + 3, "numero": "1159-bis", "rubrica": "Usucapione speciale per la piccola proprietà rurale"},
                {"id": V + 4, "numero": "1160", "rubrica": "Usucapione delle universalità di mobili"},
                {"id": V + 5, "numero": "1140", "rubrica": "Possesso"}]
    monkeypatch.setattr(norme, "indice_articoli", lambda act_id: articoli if act_id == cc["id"] else [])
    monkeypatch.setattr(norme, "_inizio_testo", lambda article_id: "Art. 1158. (Usucapione) La proprietà dei beni immobili...")
    speciale = [{"id": V + 99, "number": "5", "title": "Disposizioni varie", "text": "ai fini della usucapione speciale...",
                 "act_id": V + 1301}]
    monkeypatch.setattr(norme, "_articoli_per_parole", lambda parole, scadenza, limite=12: speciale)
    risultati, avviso = norme.cerca_norme(leggi_domanda("usucapione"), config={}, scadenza=time.monotonic() + 5)
    titoli = [r.titolo for r in risultati]
    assert not avviso and titoli[:4] == ["Art. 1158 — Usucapione dei beni immobili e dei diritti reali immobiliari",
                                         "Art. 1159 — Usucapione decennale",
                                         "Art. 1159-bis — Usucapione speciale per la piccola proprietà rurale",
                                         "Art. 1160 — Usucapione delle universalità di mobili"]
    assert risultati[0].estremi.startswith("Codice civile") and "usucapione" in risultati[0].brano.lower()
    assert all(r.punteggio > risultati[-1].punteggio for r in risultati[:4])
    assert norme.articoli_dei_codici_per_rubrica(indice, ["di"]) == []  # parole troppo corte: nessuna ricerca


def test_preleggi_e_articoli_del_codice_con_lo_stesso_numero():
    articoli = [{"id": 1, "numero": "1", "rubrica": "Indicazione delle fonti"},
                {"id": 2, "numero": "1", "rubrica": "Capacità giuridica"}, {"id": 3, "numero": "2", "rubrica": "Maggiore età"}]
    assert [a["id"] for a in norme._senza_preleggi(articoli)] == [2, 3]


# ---------------------------------------------------------------- Gazzetta per pertinenza

def test_gazzetta_per_pertinenza_fra_le_prime_corrispondenze(tmp_path: Path):
    from pct.gazzetta.archivio import ArchivioGazzetta, Filtri

    archivio = ArchivioGazzetta(tmp_path / "g.sqlite")
    base = {"rubrica": "", "emittente": "", "numero_atto": "", "data_atto": "", "codice_redazionale": "", "pagina": "",
            "url": "https://www.gazzettaufficiale.it/a", "url_sommario": "u", "acquisito_il": "x", "serie": "SG",
            "tipo": "legge", "posizione": 0}
    atti = [
        ("recente", "2026-11-20", "LEGGE 10 novembre 2026, n. 150", "Disposizioni in materia di fine vita e suicidio "
         "medicalmente assistito, anche con riguardo alla prescrizione dei farmaci."),
        ("pertinente", "2024-03-01", "LEGGE 1 febbraio 2024, n. 12",
         "Modifiche alla disciplina della prescrizione del reato: sospensione e interruzione della prescrizione."),
        ("requisiti", "2026-11-25", "REGOLAMENTO 20 novembre 2026, n. 3115", "Regolamento (UE) sulle prescrizioni "
         "tecniche: prescrizioni fitosanitarie, prescrizioni di etichettatura e prescrizioni di imballaggio."),
    ]
    for i, (ident, data, intestazione, descrizione) in enumerate(atti):
        archivio.salva_fascicolo({"serie": "SG", "numero": str(100 + i), "data": data, "url_sommario": "u", "letto_il": "x"},
                                 [{**base, "id": ident, "numero_gu": str(100 + i), "data_gu": data,
                                   "intestazione": intestazione, "descrizione": descrizione}])
    lettura = ArchivioGazzetta.in_lettura(tmp_path / "g.sqlite")
    recenti = lettura.cerca(Filtri(q="prescrizione", ordine="recenti", per_pagina=5, tutti=True), solo_atti=True)["atti"]
    assert [a["id"] for a in recenti] == ["requisiti", "recente", "pertinente"]
    pertinenti = lettura.cerca(Filtri(q="prescrizione", ordine="pertinenza_rapida", per_pagina=5, tutti=True), solo_atti=True)["atti"]
    # Prima la parola esatta («prescrizione»), poi le varianti della radice («prescrizioni» tecniche).
    assert [a["id"] for a in pertinenti] == ["pertinente", "recente", "requisiti"]
    # Gli altri filtri valgono anche qui: l'anno 2026 lascia solo l'atto del 2026.
    anno = lettura.cerca(Filtri(q="prescrizione", ordine="pertinenza_rapida", dal="2026-01-01", al="2026-12-31", per_pagina=5,
                                tutti=True), solo_atti=True)["atti"]
    assert [a["id"] for a in anno] == ["recente", "requisiti"]
    assert lettura.cerca(Filtri(q="inesistente", ordine="pertinenza_rapida", tutti=True), solo_atti=True)["atti"] == []


# ---------------------------------------------------------------- prima ricerca dopo il riavvio

@pytest.fixture
def lenta(monkeypatch):
    """Un gruppo che risponde in 2,4 secondi, come «Norme» alla prima ricerca dopo il riavvio."""
    monkeypatch.setattr(ricerca_unica, "TEMPO_MASSIMO", 0.3)
    monkeypatch.setattr(ricerca_unica, "TEMPO_PRIMA_RICERCA", 5.0)

    def lavori(d, tipi, **_k):
        def lavoro():
            time.sleep(0.9)
            return [], [], 0
        return {"norme": lavoro}

    monkeypatch.setattr(ricerca_unica, "_lavori", lavori)
    monkeypatch.setattr(ricerca_unica, "_RISCALDAMENTO_AVVIATO", False)
    pronto = ricerca_unica._PRONTO.is_set()
    ricerca_unica._PRONTO.clear()
    yield
    if pronto:
        ricerca_unica._PRONTO.set()
    else:
        ricerca_unica._PRONTO.clear()


def test_alla_prima_ricerca_la_fonte_lenta_risponde_invece_di_non_ha_risposto(lenta):
    esito = ricerca_unica.cerca("art. 2051 c.c.", ["norme"], config={})
    assert esito["gruppi"]["norme"]["stato"] == "ok"
    assert not ricerca_unica._PRONTO.is_set()  # ha risposto oltre il limite ordinario: ancora a freddo
    ricerca_unica._PRONTO.set()  # fine del riscaldamento: da qui vale il limite ordinario
    esito = ricerca_unica.cerca("art. 2051 c.c.", ["norme"], config={})
    assert esito["gruppi"]["norme"]["stato"] == "tempo_scaduto"
    assert "entro 0 secondi" in esito["gruppi"]["norme"]["avvisi"][0]


def test_senza_riscaldamento_pronta_dopo_una_ricerca_intera_entro_il_limite(monkeypatch):
    monkeypatch.setattr(altre_fonti, "modelli_pronti", lambda: True)
    ok = {"norme": {"stato": "ok"}, "sentenze": {"stato": "ok"}}
    assert ricerca_unica._gia_caldo(ok, {"norme": 0.2, "sentenze": 0.5})
    assert not ricerca_unica._gia_caldo(ok, {"norme": 0.2, "sentenze": 2.4})  # oltre i 2 secondi
    assert not ricerca_unica._gia_caldo({"norme": {"stato": "tempo_scaduto"}}, {"norme": 0.1})
    assert not ricerca_unica._gia_caldo({}, {})
    monkeypatch.setattr(altre_fonti, "modelli_pronti", lambda: False)
    assert not ricerca_unica._gia_caldo(ok, {"norme": 0.2})  # catalogo dei modelli ancora in preparazione


@pytest.mark.parametrize("riscaldamento_avviato", [False, True])
def test_ricerca_completa_aggiorna_la_prontezza_solo_senza_riscaldamento(monkeypatch, riscaldamento_avviato):
    pronto = Event()
    monkeypatch.setattr(ricerca_unica, "_PRONTO", pronto)
    monkeypatch.setattr(ricerca_unica, "_RISCALDAMENTO_AVVIATO", riscaldamento_avviato)
    modello = {"codice": "ricorso", "titolo": "Ricorso per decreto ingiuntivo", "materia": "Civile"}
    monkeypatch.setattr(altre_fonti, "_MODELLI", [(modello, ["ricorso", "decreto", "ingiuntivo"])])

    # La porta pubblica esegue il lavoro, raccoglie i risultati e decide la prontezza:
    # chiamare soltanto _gia_caldo non prova che il processo esca dallo stato a freddo.
    esito = ricerca_unica.cerca("decreto ingiuntivo", ["modelli"], config={})

    assert esito["gruppi"]["modelli"]["stato"] == "ok"
    assert [r["chiave"] for r in esito["gruppi"]["modelli"]["risultati"]] == ["modello:ricorso"]
    assert pronto.is_set() is not riscaldamento_avviato


def test_con_il_riscaldamento_avviato_lo_dichiara_solo_il_riscaldamento(monkeypatch):
    monkeypatch.setattr(ricerca_unica, "_RISCALDAMENTO_AVVIATO", True)
    monkeypatch.setattr(ricerca_unica, "_PREPARATO", False)
    monkeypatch.setattr(ricerca_unica, "_gia_caldo", lambda g, t: True)
    monkeypatch.setattr(ricerca_unica, "_lavori", lambda d, tipi, **_k: {"norme": lambda: ([], [], 0)})
    ricerca_unica._PRONTO.clear()
    try:
        ricerca_unica.cerca("usucapione", ["norme"], config={})
        assert not ricerca_unica._PRONTO.is_set()
        ricerca_unica.prepara({})  # il worker si riscalda già: nessun secondo caricamento
        assert ricerca_unica._PREPARATO
    finally:
        ricerca_unica._PRONTO.set()


def test_il_riscaldamento_rende_pronta_la_ricerca(monkeypatch):
    chiamate = []
    monkeypatch.setattr(ricerca_unica, "cerca", lambda domanda, **k: chiamate.append((domanda, k["tempo"])) or {"tempo_totale": 0.1})
    monkeypatch.setattr(norme, "indice_catalogo", lambda config: {"per_tipo": {}, "per_estremi": {}, "voci": []})
    monkeypatch.setattr(altre_fonti, "_carica_modelli", lambda: None)
    ricerca_unica._PRONTO.clear()
    tempi = ricerca_unica.riscalda({"DATA_DIR": "/dati"})
    assert ricerca_unica._PRONTO.is_set() and [c[0] for c in chiamate] == list(ricerca_unica.DOMANDE_DI_RISCALDAMENTO)
    assert all(t == 60.0 for _, t in chiamate) and "totale" in tempi
    # Anche se un archivio manca, il riscaldamento finisce e la ricerca resta utilizzabile.
    monkeypatch.setattr(norme, "indice_catalogo", lambda config: (_ for _ in ()).throw(OSError("assente")))
    ricerca_unica._PRONTO.clear()
    ricerca_unica.riscalda({})
    assert ricerca_unica._PRONTO.is_set()


def test_riscaldamento_in_sfondo_una_volta_e_non_nello_scheduler(monkeypatch):
    avviati = []
    monkeypatch.setattr(ricerca_unica, "riscalda", lambda config, corpus=None: avviati.append(config))
    monkeypatch.setattr(ricerca_unica, "_RISCALDAMENTO_AVVIATO", False)

    class App:
        def __init__(self, **config):
            self.config = config

    assert ricerca_unica.riscalda_in_sfondo(App(PCT_SCHEDULER_WORKER=True)) is None
    assert ricerca_unica.riscalda_in_sfondo(App(TESTING=True)) is None
    monkeypatch.setenv("IUSENTRA_RICERCA_UNICA_RISCALDA", "0")
    assert ricerca_unica.riscalda_in_sfondo(App()) is None
    monkeypatch.delenv("IUSENTRA_RICERCA_UNICA_RISCALDA")
    filo = ricerca_unica.riscalda_in_sfondo(None)
    filo.join(5)
    assert avviati == [{}] and ricerca_unica.riscalda_in_sfondo(None) is None  # una volta per processo


def test_gunicorn_avvia_il_riscaldamento_dopo_l_avvio_del_worker():
    testo = (Path(__file__).resolve().parents[1] / "gunicorn.conf.py").read_text(encoding="utf-8")
    inizio = testo.index("def post_worker_init")
    assert "riscalda_in_sfondo(getattr(worker, \"wsgi\", None))" in testo[inizio:testo.index("def pre_request")]


def test_tempo_finito_dopo_alcune_citazioni_si_mostrano_quelle_trovate(tmp_path, monkeypatch):
    import sqlite3

    archivio = _corpus(tmp_path / "pubblico.db", [
        (1, "100", 2026, "Corte di Cassazione — civile", "", "La responsabilità ex art. 2051 c.c. del custode."),
        (1, "101", 2025, "Corte di Cassazione — civile", "", "Danno da cosa in custodia, art. 2051 cod. civ."),
    ])
    vera = sentenze._connetti

    class Lenta:
        """Connessione reale; dalla seconda frase della citazione l'indice «non risponde in tempo»."""

        def __init__(self, conn):
            self.conn, self.frasi = conn, 0

        def execute(self, sql, parametri=()):
            if "sentenze_fts MATCH" in sql and "ORDER BY rowid DESC LIMIT 60" in sql:
                self.frasi += 1
                if self.frasi == 2:
                    raise sqlite3.OperationalError("interrupted")
                if self.frasi == 3:
                    raise AssertionError("dopo il tempo finito non si cercano altre frasi")
            return self.conn.execute(sql, parametri)

        def __getattr__(self, nome):
            return getattr(self.conn, nome)

    monkeypatch.setattr(sentenze, "_connetti", lambda percorso: Lenta(vera(percorso)))
    righe, totale = sentenze.cerca_in_archivio(archivio, leggi_domanda("art. 2051 c.c."), nome_fonte="x",
                                               scadenza=time.monotonic() + 5)
    assert totale == 1 and [r["numero_sentenza"] for r in righe] == ["100"]

    class Muta(Lenta):
        def execute(self, sql, parametri=()):
            if "sentenze_fts MATCH" in sql:
                raise sqlite3.OperationalError("interrupted")
            return self.conn.execute(sql, parametri)

    monkeypatch.setattr(sentenze, "_connetti", lambda percorso: Muta(vera(percorso)))
    with pytest.raises(sqlite3.OperationalError):
        sentenze.cerca_in_archivio(archivio, leggi_domanda("art. 2051 c.c."), nome_fonte="x", scadenza=time.monotonic() + 5)


def test_massima_che_non_cita_l_articolo_lascia_il_posto_al_passo_che_lo_cita(tmp_path):
    testo = INTESTAZIONE + "Considerato in diritto. La questione riguarda l'art. 2051 cod. civ. e la prova del caso fortuito."
    archivio = _corpus(tmp_path / "consulta.db", [
        (2, "156", 1999, "Corte costituzionale", "Non è fondata la questione di legittimità costituzionale.", testo),
        (1, "200", 2026, "Corte di Cassazione — civile", "", "Rigetto. Si richiama l'art. 2051 c.c. sulla custodia."),
    ])
    righe, _ = sentenze.cerca_in_archivio(archivio, leggi_domanda("art. 2051 c.c."), nome_fonte="Archivio dello studio",
                                          scadenza=time.monotonic() + 5)
    consulta = next(r for r in righe if r["numero_sentenza"] == "156")
    assert consulta["brano_citazione"].startswith("…La questione riguarda l'art. 2051 cod. civ.")
    r = sentenze.risultato_da_riga(consulta, nome_fonte="Archivio dello studio")
    assert r.brano.startswith("…La questione") and r.dettagli["passo"] == "citazione" and r.punteggio >= 5
    assert r.link == f"/giurisprudenza/{consulta['id']}"
    # Il passo comincia a inizio frase anche se il testo estratto ha perso lo spazio dopo il punto.
    regola = sentenze.regola_citazione(['"2051 c c"'])
    brano = sentenze._brano_testo("contro il Comune de L’Aquila.E’ denunciata la violazione degli artt. 2043 e 2051 c.c.", [],
                                  citazione=regola)
    assert brano == "…E’ denunciata la violazione degli artt. 2043 e 2051 c.c."
    senza_frase = sentenze._brano_testo("x" * 30 + " parola" * 30 + " art. 2051 c.c. fine", [], citazione=regola)
    assert senza_frase.startswith("…parola")
