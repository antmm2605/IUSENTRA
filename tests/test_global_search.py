import sqlite3
from contextlib import closing
from types import SimpleNamespace

import pytest

import pct.global_search.repository as repository_module
from pct.global_search.adapters import (
    ClientiSearchAdapter,
    DocumentiSearchAdapter,
    FascicoliSearchAdapter,
    ScadenzeSearchAdapter,
)
from pct.global_search.indexer import GlobalSearchIndexer
from pct.global_search.models import GlobalSearchDocument
from pct.global_search.repository import GlobalSearchRepository


class FakeManager:
    def __init__(self, items):
        self._items = items

    def tutti(self, **kwargs):
        return list(self._items)

    def tutte(self, **kwargs):
        return list(self._items)


def _repo(tmp_path):
    return GlobalSearchRepository(tmp_path / "global_search.db")


def test_indicizza_e_cerca_fascicolo_cliente_documento_scadenza(tmp_path):
    repo = _repo(tmp_path)
    try:
        context = {
            "tenant_id": "tenant-a",
            "fascicoli": FakeManager([
                {
                    "id": "F1",
                    "numero_rg": "466/2023",
                    "titolo": "Risarcimento danno stradale",
                    "nome_cliente": "Alessi Robertino",
                    "controparte": "Zurich Ass.ni",
                    "documenti": [
                        {
                            "id": "D1",
                            "nome": "SentenzaDefinitiva_33581101.pdf",
                            "tipo_atto": "SentenzaDefinitiva",
                            "note": "Rigetto parziale e compensazione spese",
                            "firmato": True,
                        }
                    ],
                }
            ]),
            "clienti": FakeManager([
                {
                    "id": "C1",
                    "nome": "Robertino",
                    "cognome": "Alessi",
                    "codice_fiscale": "LSSRRT64L01L063H",
                    "email": "alessi@example.it",
                }
            ]),
            "scadenziario": FakeManager([
                {"id": "S1", "titolo": "Termine deposito note", "data_scadenza": "2026-05-10", "priorita": "alta"}
            ]),
        }
        indexer = GlobalSearchIndexer(
            repo,
            adapters=[
                FascicoliSearchAdapter(),
                ClientiSearchAdapter(),
                DocumentiSearchAdapter(),
                ScadenzeSearchAdapter(),
            ],
        )
        report = indexer.reindex_all(context)
        assert report.indexed == 4
        assert repo.search(tenant_id="tenant-a", query="466/2023", limit=5)[0].entity_type == "fascicolo"
        assert repo.search(tenant_id="tenant-a", query="LSSRRT64L01L063H", limit=5)[0].entity_type == "cliente"
        assert repo.search(tenant_id="tenant-a", query="Zurich", limit=5)[0].entity_type == "fascicolo"
        assert repo.search(tenant_id="tenant-a", query="SentenzaDefinitiva", entity_types=["documento"], limit=5)
        assert repo.search(tenant_id="tenant-a", query="deposito note", entity_types=["scadenza"], limit=5)
    finally:
        repo.close()


def test_isolamento_tenant_nessun_leakage(tmp_path):
    repo = _repo(tmp_path)
    try:
        for tenant, title in (("tenant-a", "Fascicolo Rossi"), ("tenant-b", "Fascicolo Bianchi")):
            GlobalSearchIndexer(repo, adapters=[FascicoliSearchAdapter()]).reindex_all(
                {
                    "tenant_id": tenant,
                    "fascicoli": FakeManager([{"id": tenant, "numero_rg": "100/2026", "titolo": title}]),
                }
            )
        results_a = repo.search(tenant_id="tenant-a", query="Bianchi", limit=10)
        results_b = repo.search(tenant_id="tenant-b", query="Bianchi", limit=10)
        assert results_a == []
        assert len(results_b) == 1
    finally:
        repo.close()


def test_riapertura_indice_pronto_non_riesegue_schema_core(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    repo.close()

    monkeypatch.setattr(repository_module, "SQLITE_SCHEMA", "SQL NON VALIDO")
    reopened = _repo(tmp_path)
    try:
        assert reopened.stats("tenant-a")["total"] == 0
    finally:
        reopened.close()


def test_lex_ricerca_indice_in_sola_lettura_e_rispetta_cartella_condivisa(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from flask import Flask, g

    from lex.http_ricerca_studio import ricerca_studio_http_payload

    path = tmp_path / "global_search.db"
    numerati = [{"id": f"N{n}", "nome": f"Promemoria {n}.pdf"} for n in range(1, 10)]
    repository = GlobalSearchRepository(path)
    try:
        indexer = GlobalSearchIndexer(repository, adapters=[FascicoliSearchAdapter(), DocumentiSearchAdapter()])
        indexer.reindex_all({
            "tenant_id": "tenant-a",
            "fascicoli": FakeManager([
                {
                    "id": "F1", "titolo": "Conferma verifica", "id_cliente": "C1",
                    "documenti": [
                        {"id": "D1", "nome": "Sentenza campione.pdf"},
                        {"id": "D2", "nome": "Sentenza superata.pdf"},
                        *numerati,
                    ],
                },
                {"id": "F2", "titolo": "Conferma riservata", "id_cliente": "C2"},
            ]),
        })
    finally:
        repository.close()
    from web.blueprints import global_search

    monkeypatch.setattr("web.services.global_search_context.percorso_indice_ricerca_studio", lambda: path)
    monkeypatch.setattr(global_search, "_tenant_id", lambda: "tenant-a")
    monkeypatch.setattr("web.services.clienti_visibilita.clienti_condivisi_con_utente", lambda: {"C1"})
    fascicolo = SimpleNamespace(
        id="F1", id_cliente="C1", titolo="Conferma verifica", numero="1/2026", rg_completo="23/2026",
        documenti=[
            SimpleNamespace(id="D1", eliminato_il=None),
            SimpleNamespace(id="D2", eliminato_il="2026-12-01"),
            *(SimpleNamespace(id=doc["id"], eliminato_il=None) for doc in numerati),
        ],
    )
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: SimpleNamespace(
        get={"F1": fascicolo}.get,
        tutti=lambda **_: [fascicolo],
    ))

    def vietato(*_):
        raise AssertionError("Lex non deve alterare lo schema dell’indice.")

    monkeypatch.setattr(GlobalSearchRepository, "_ensure_schema", vietato)
    with Flask(__name__).test_request_context():
        assert "Accedi allo studio" in ricerca_studio_http_payload("Cerca nello studio Conferma")["answer"]
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda permesso: permesso == "fascicoli.leggi")
        risposta = ricerca_studio_http_payload("Cerca nello studio “Conferma” solo in fascicoli")
        suggerimenti = ricerca_studio_http_payload("Mostra i suggerimenti di ricerca nello studio per “Conferma”")
        scorciatoie = suggerimenti["lex_unified_chat"]["renderer_blocks"][0]["items"]
        assert scorciatoie == [{"label": "Conferma verifica", "href": "/fascicoli/F1"}]
        assert "disponibili in 1" in ricerca_studio_http_payload("Cerca nello studio “Conferma” pagina 2")["answer"]
        assert "Non ho trovato risultati visibili" in ricerca_studio_http_payload("Cerca nello studio nessunrisultato")["answer"]
        assert "da 2 a 200 caratteri" in ricerca_studio_http_payload("Cerca nello studio x")["answer"]
        assert "Indica un solo fascicolo visibile" in ricerca_studio_http_payload(
            "Cerca nello studio Conferma nel fascicolo ID F2"
        )["answer"]
        documenti = ricerca_studio_http_payload("Cerca nello studio Sentenza solo in documenti nel fascicolo ID F1")
        assert "Fascicolo «Conferma verifica»" in documenti["answer"]
        schede = [b for b in documenti["lex_unified_chat"]["renderer_blocks"] if b["type"] == "client_card"]
        assert [(b["title"], b["url"]) for b in schede] == [
            ("Sentenza campione.pdf", "/fascicoli/F1/documenti/D1/visualizza"),
        ]
        invertiti = ricerca_studio_http_payload("Cerca nello studio Sentenza nel fascicolo ID F1 solo in documenti")
        assert invertiti["answer"] == documenti["answer"]
        assert invertiti["lex_unified_chat"] == documenti["lex_unified_chat"]
        assert "Indica una categoria" in ricerca_studio_http_payload(
            "Cerca nello studio Sentenza nel fascicolo ID F1 solo in sconosciuta"
        )["answer"]
        prima = ricerca_studio_http_payload("Cerca nello studio Promemoria solo in documenti")
        ultima = ricerca_studio_http_payload("Cerca nello studio Promemoria solo in documenti pagina 2")
        assert "pagina 2" in prima["answer"]
        prima_pagina = {b["url"] for b in prima["lex_unified_chat"]["renderer_blocks"] if b["type"] == "client_card"}
        seconda_pagina = {b["url"] for b in ultima["lex_unified_chat"]["renderer_blocks"] if b["type"] == "client_card"}
        assert len(prima_pagina) == 8 and len(seconda_pagina) == 1
        assert prima_pagina.isdisjoint(seconda_pagina)
        assert "Indica una categoria" in ricerca_studio_http_payload(
            "Cerca nello studio Conferma solo in sconosciuta"
        )["answer"]
        assert "non consente di consultare questa categoria" in ricerca_studio_http_payload(
            "Cerca nello studio Conferma solo in economia"
        )["answer"]
        g.utente_corrente.ha_permesso = lambda p: p == "agenda.leggi"
        assert "non consente di consultare il fascicolo" in ricerca_studio_http_payload(
            "Cerca nello studio Conferma nel fascicolo ID F1"
        )["answer"]
    blocchi = risposta["lex_unified_chat"]["renderer_blocks"]
    assert [(blocco["title"], blocco.get("url")) for blocco in blocchi if blocco["type"] == "client_card"] == [
        ("Conferma verifica", "/fascicoli/F1"),
    ]




def test_lex_stato_indice_visibile_soltanto_a_chi_configura_lo_studio(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from flask import Flask, g

    from lex.http_ricerca_studio import stato_indice_ricerca_http_payload
    from web.blueprints import global_search

    path = tmp_path / "global_search.db"
    monkeypatch.setattr("web.services.global_search_context.percorso_indice_ricerca_studio", lambda: path)
    monkeypatch.setattr(global_search, "_tenant_id", lambda: "studio-a")
    domanda = "Mostra lo stato dell’indice di Ricerca Studio"
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda p: p == "fascicoli.leggi")
        assert "richiede il permesso" in stato_indice_ricerca_http_payload(domanda)["answer"]
        g.utente_corrente.ha_permesso = lambda p: p == "admin.configura"
        assert "non è ancora disponibile" in stato_indice_ricerca_http_payload(domanda)["answer"]

        repository = GlobalSearchRepository(path)
        try:
            indexer = GlobalSearchIndexer(repository, adapters=[FascicoliSearchAdapter()])
            for tenant in ("studio-a", "studio-b"):
                entries = [{"id": f"F{n}", "titolo": f"Fascicolo {n}"} for n in range(1 if tenant == "studio-a" else 2)]
                indexer.reindex_all({"tenant_id": tenant, "fascicoli": FakeManager(entries)})
        finally:
            repository.close()

        risultato = stato_indice_ricerca_http_payload(domanda)
        scheda, tipologie, collegamento = risultato["lex_unified_chat"]["renderer_blocks"]
        assert any(campo["label"] == "Voci indicizzate" and str(campo["value"]) == "1" for campo in scheda["fields"])
        assert tipologie["fields"][0]["label"] == "Fascicolo"
        assert collegamento["items"][0]["href"] == "/global-search"


def test_lex_aggiorna_indice_solo_dopo_conferma_dello_stesso_studio(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from flask import Flask, g, session

    from lex.http_ricerca_studio import aggiorna_ricerca_studio_http_payload

    app = Flask(__name__)
    app.secret_key = "solo-collaudo-indice"
    chiamate = []

    def aggiorna():
        chiamate.append(session["tenant_slug"])
        return {"stats": {"total": 3}, "report": {"errors": ["fonte indisponibile"]}}, 200

    monkeypatch.setattr("web.services.registro_letture_runtime.percorso_registro", lambda: tmp_path / "letture.json")
    monkeypatch.setattr("web.blueprints.global_search._tenant_id", lambda: session["tenant_slug"])
    monkeypatch.setattr("web.blueprints.global_search.aggiorna_indice_studio", aggiorna)
    with app.test_request_context():
        session["tenant_slug"] = "studio-a"
        g.utente_corrente = SimpleNamespace(id="operatore", ha_permesso=lambda _: False)
        domanda = "Aggiorna l’indice di Cerca nello studio"
        assert "richiede il permesso" in aggiorna_ricerca_studio_http_payload(domanda)["answer"]

        g.utente_corrente.ha_permesso = lambda p: p == "fascicoli.leggi"
        prima = dict(session)
        negato = aggiorna_ricerca_studio_http_payload(domanda)
        assert "richiede il permesso" in negato["answer"]
        assert "requires_confirmation" not in str(negato)
        assert dict(session) == prima and chiamate == []

        g.utente_corrente.ha_permesso = lambda p: p in {"fascicoli.leggi", "admin.configura"}
        proposta = aggiorna_ricerca_studio_http_payload(domanda)
        azione, = proposta["lex_unified_chat"]["renderer_blocks"][0]["items"]
        assert azione["requires_confirmation"]
        assert chiamate == []

        session["tenant_slug"] = "studio-b"
        conferma = azione["prompt"]
        assert "non è più valida" in aggiorna_ricerca_studio_http_payload(conferma)["answer"]
        assert chiamate == []

        session["tenant_slug"] = "studio-a"
        risposta = aggiorna_ricerca_studio_http_payload(conferma)
        assert "Voci indicizzate: 3." in risposta["answer"]
        assert "ha restituito errori" in risposta["answer"]
        assert "non è più valida" in aggiorna_ricerca_studio_http_payload(conferma)["answer"]
        assert chiamate == ["studio-a"]



def test_lex_reindicizza_la_scheda_scelta_e_ricontrolla_i_permessi(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from flask import Flask, g, session

    from lex.http_ricerca_studio import aggiorna_ricerca_studio_http_payload

    app = Flask(__name__)
    app.secret_key = "solo-collaudo-scheda"
    clienti = {"C1": SimpleNamespace(id="C1", nome_completo="Cliente collaudo")}
    documento = SimpleNamespace(id="D1", nome="Sentenza campione.pdf", eliminato_il=None)
    fascicolo = SimpleNamespace(id="F1", id_cliente="C1", titolo="Fascicolo collaudo", documenti=[documento])
    chiamate = []

    def aggiorna(tipo, identificativo):
        chiamate.append((tipo, identificativo))
        return {"report": {"indexed": True}}, 200

    monkeypatch.setattr("web.services.registro_letture_runtime.percorso_registro", lambda: tmp_path / "letture.json")
    monkeypatch.setattr("web.blueprints.global_search._tenant_id", lambda: session["tenant_slug"])
    monkeypatch.setattr("web.blueprints.global_search.aggiorna_voce_indice_studio", aggiorna)
    monkeypatch.setattr("web.helpers.get_clienti", lambda: clienti)
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: SimpleNamespace(tutti=lambda **_: [fascicolo]))
    with app.test_request_context():
        session["tenant_slug"] = "studio"
        permessi = {"clienti.leggi"}
        g.utente_corrente = SimpleNamespace(id="operatore", ha_permesso=permessi.__contains__)
        domanda = "Reindicizza il cliente ID C1"
        assert "richiede il permesso" in aggiorna_ricerca_studio_http_payload(domanda)["answer"]

        permessi.add("admin.configura")
        assert "non è consultabile" in aggiorna_ricerca_studio_http_payload("Reindicizza il cliente ID C2")["answer"]

        proposta = aggiorna_ricerca_studio_http_payload(domanda)
        assert "Cliente collaudo" in proposta["answer"]
        conferma = proposta["lex_unified_chat"]["renderer_blocks"][0]["items"][0]["prompt"]
        permessi.remove("admin.configura")
        assert "richiede il permesso" in aggiorna_ricerca_studio_http_payload(conferma)["answer"]
        assert chiamate == []

        permessi.add("admin.configura")
        proposta = aggiorna_ricerca_studio_http_payload(domanda)
        conferma = proposta["lex_unified_chat"]["renderer_blocks"][0]["items"][0]["prompt"]
        assert "Scheda aggiornata" in aggiorna_ricerca_studio_http_payload(conferma)["answer"]
        assert chiamate == [("cliente", "C1")]

        reindicizza = "Reindicizza il documento ID D1 del fascicolo ID F1"
        assert "non è consultabile" in aggiorna_ricerca_studio_http_payload(reindicizza)["answer"]
        permessi.add("fascicoli.leggi")
        proposta = aggiorna_ricerca_studio_http_payload(reindicizza)
        assert "Sentenza campione.pdf" in proposta["answer"]
        conferma = proposta["lex_unified_chat"]["renderer_blocks"][0]["items"][0]["prompt"]
        documento.eliminato_il = "2026-12-01"
        assert "non è consultabile" in aggiorna_ricerca_studio_http_payload(conferma)["answer"]

        proposta = aggiorna_ricerca_studio_http_payload("Reindicizza il fascicolo ID F1")
        assert "Fascicolo collaudo" in proposta["answer"]
        conferma = proposta["lex_unified_chat"]["renderer_blocks"][0]["items"][0]["prompt"]
        assert "Scheda aggiornata" in aggiorna_ricerca_studio_http_payload(conferma)["answer"]
        assert chiamate == [("cliente", "C1"), ("fascicolo", "F1")]


def test_filtri_fascicolo_e_tipo_sono_applicati_prima_del_limite(tmp_path):
    repo = _repo(tmp_path)
    try:
        indexer = GlobalSearchIndexer(repo, adapters=[FascicoliSearchAdapter(), DocumentiSearchAdapter()])
        fascicoli = [
            {"id": f"F{i}", "titolo": "Oggetto condiviso", "documenti": [
                {"id": "D1", "nome": "Oggetto condiviso.pdf"},
            ]}
            for i in range(12)
        ]
        indexer.reindex_all({"tenant_id": "tenant-a", "fascicoli": FakeManager(fascicoli)})
        for usa_fts in (repo.fts_enabled, False):
            repo.fts_enabled = usa_fts
            risultati = repo.search(
                tenant_id="tenant-a", query="Oggetto", entity_types=["documento"], limit=1, fascicolo_id="F11",
            )
            assert [(r.entity_type, r.fascicolo_id, r.entity_id) for r in risultati] == [
                ("documento", "F11", "F11:D1"),
            ]
            assert repo.search(tenant_id="tenant-b", query="Oggetto", limit=1, fascicolo_id="F11") == []
    finally:
        repo.close()


def test_un_errore_aprendo_indice_non_lascia_bloccata_la_ricostruzione(monkeypatch):
    from types import SimpleNamespace

    import pytest

    from web.blueprints import global_search

    monkeypatch.setattr(global_search, "_tenant_id", lambda: "studio-collaudo")
    monkeypatch.setattr(global_search, "_reindex_ultimo", {})

    def errore():
        raise OSError("Archivio temporaneamente non disponibile")

    monkeypatch.setattr(global_search, "_service", errore)
    with pytest.raises(OSError):
        global_search.aggiorna_indice_studio()
    monkeypatch.setattr(global_search, "_context", lambda: {"tenant_id": "studio-collaudo"})
    monkeypatch.setattr(global_search, "_service", lambda: SimpleNamespace(
        reindex=lambda _: {"ok": True, "stats": {"total": 42}},
        repository=SimpleNamespace(close=lambda: None),
    ))
    risultato, stato = global_search.aggiorna_indice_studio()
    assert stato == 200 and risultato["stats"]["total"] == 42
    assert global_search.aggiorna_indice_studio()[1] == 429


@pytest.fixture(params=("fts", "like"))
def motore_ricerca(request):
    return request.param


def _voce_ricerca(repository, ident, **fields):
    values = {
        "tenant_id": "tenant-a", "entity_type": "documento", "entity_id": ident,
        "title": "Campione indicizzato", "source_url": "/fascicoli/F1",
        "fascicolo_id": "F1", "updated_at": "2026-12-01",
    }
    values.update(fields)
    return repository.upsert_document(GlobalSearchDocument(**values))


def _imposta_motore(repository, motore):
    assert repository.fts_enabled, "La regressione FTS deve usare davvero SQLite FTS5."
    repository.fts_enabled = motore == "fts"


def test_ricerca_supera_trecento_privati_prima_del_risultato_visibile(tmp_path, motore_ricerca):
    with closing(_repo(tmp_path)) as repository:
        for n in range(300):
            _voce_ricerca(repository, f"privato-{n}", visibility="privato", metadata={"owner_id": "altro"})
        _voce_ricerca(repository, "visibile", updated_at="2026-11-30")
        _voce_ricerca(repository, "proprio", visibility="privato", metadata={"owner_id": 7}, updated_at="2026-11-30")
        _imposta_motore(repository, motore_ricerca)

        risultati = repository.search(tenant_id="tenant-a", query="Campione", limit=100, user=SimpleNamespace(id="7"))
        assert {r.entity_id for r in risultati} == {"visibile", "proprio"}
        assert [r.entity_id for r in repository.search(tenant_id="tenant-a", query="Campione", limit=100)] == ["visibile"]


def test_ricerca_conserva_tenant_tipo_fascicolo_oltre_i_candidati_negati(tmp_path, motore_ricerca):
    with closing(_repo(tmp_path)) as repository:
        for n in range(305):
            _voce_ricerca(repository, f"negato-{n}", visibility="privato", metadata={"owner_id": "altro"})
        _voce_ricerca(repository, "altro-studio", tenant_id="tenant-b")
        _voce_ricerca(repository, "altro-tipo", entity_type="fascicolo")
        _voce_ricerca(repository, "altro-fascicolo", fascicolo_id="F2")
        _voce_ricerca(repository, "visibile", updated_at="2026-11-30")
        _imposta_motore(repository, motore_ricerca)

        risultati = repository.search(
            tenant_id="tenant-a", query="Campione", entity_types=["documento"],
            fascicolo_id="F1", limit=100, user=SimpleNamespace(id="utente"),
        )
        assert [(r.tenant_id, r.entity_type, r.fascicolo_id, r.entity_id) for r in risultati] == [
            ("tenant-a", "documento", "F1", "visibile"),
        ]
        assert repository.search(tenant_id="tenant-assente", query="Campione", limit=100) == []


def test_visibilita_privata_con_metadati_mancanti_invalidi_e_id_numerico(tmp_path, motore_ricerca):
    with closing(_repo(tmp_path)) as repository:
        metadati = {
            "proprio-numero": '{"owner_id": 7}', "proprio-testo": '{"owner_id": "7"}',
            "altro": '{"owner_id": "8"}', "assente": "{}", "vuoto": '{"owner_id": ""}',
            "nullo": "null", "lista": "[]", "testo": '"7"', "non-json": "{",
        }
        for ident, raw in metadati.items():
            row_id = _voce_ricerca(repository, ident, visibility="privato")
            with repository._conn:
                repository._conn.execute("UPDATE global_search_index SET metadata_json = ? WHERE id = ?", (raw, row_id))
        _voce_ricerca(repository, "studio")
        _imposta_motore(repository, motore_ricerca)

        assert {r.entity_id for r in repository.search(tenant_id="tenant-a", query="Campione", user=SimpleNamespace(id=7))} == {
            "proprio-numero", "proprio-testo", "studio",
        }
        assert [r.entity_id for r in repository.search(tenant_id="tenant-a", query="Campione", user=None)] == ["studio"]


def test_fts_senza_visibili_prova_like_su_risultati_consultabili(tmp_path):
    with closing(_repo(tmp_path)) as repository:
        _voce_ricerca(repository, "privato", title="Atti", visibility="privato", metadata={"owner_id": "altro"})
        _voce_ricerca(repository, "visibile", title="Contratti consultabili")
        assert repository.fts_enabled
        risultati = repository.search(tenant_id="tenant-a", query="atti", user=SimpleNamespace(id="utente"))
        assert [r.entity_id for r in risultati] == ["visibile"]


def test_filtro_dominio_precede_il_limite_e_non_elabora_tutto_indice(tmp_path, monkeypatch, motore_ricerca):
    with closing(_repo(tmp_path)) as repository:
        for n in range(310):
            _voce_ricerca(repository, f"negato-{n}", client_id="C2")
        for n in range(700):
            _voce_ricerca(repository, f"visibile-{n:04d}", client_id="C1", updated_at="2026-11-30")
        _imposta_motore(repository, motore_ricerca)
        filtrati, descritti, caricati = [], [], []
        originale = repository_module.make_snippet

        def conta_corpi(cursor, values):
            if any(colonna[0] == "body" for colonna in cursor.description):
                caricati.append(1)
            return sqlite3.Row(cursor, values)

        def consultabile(row):
            filtrati.append(row["entity_id"])
            return row["client_id"] == "C1"

        def descrivi(*args, **kwargs):
            descritti.append(1)
            return originale(*args, **kwargs)

        monkeypatch.setattr(repository_module, "make_snippet", descrivi)
        repository._conn.row_factory = conta_corpi
        risultati = repository.search(tenant_id="tenant-a", query="Campione", limit=100, result_filter=consultabile)
        assert len(risultati) == 100
        assert all(r.client_id == "C1" for r in risultati)
        assert len(filtrati) <= 610
        assert len(descritti) <= 300
        assert len(caricati) <= 909


def test_ranking_dei_risultati_visibili_resta_compatibile(tmp_path, motore_ricerca):
    # Baseline osservata su main e553eac: la finestra di reranking resta limit * 3.
    # L'uguaglianza del punteggio mantiene l'ordine stabile dei candidati.
    with closing(_repo(tmp_path)) as repository:
        for n in range(30):
            _voce_ricerca(
                repository, f"voce-{n}", updated_at="",
                title=("Campione", "Campione aggiuntivo", "Una nota sul Campione")[n % 3],
                metadata={"ufficiale": "true" if n % 5 == 0 else ""},
            )
        with repository._conn:
            repository._conn.execute("UPDATE global_search_index SET indexed_at = ?", ("2026-12-01",))
        _imposta_motore(repository, motore_ricerca)
        attesi = (
            [("voce-0", 240.0), ("voce-15", 240.0), ("voce-3", 220.0), ("voce-6", 220.0), ("voce-9", 220.0)]
            if motore_ricerca == "fts" else
            [("voce-0", 140.0), ("voce-3", 120.0), ("voce-6", 120.0), ("voce-9", 120.0), ("voce-12", 120.0)]
        )
        assert [(r.entity_id, r.score) for r in repository.search(tenant_id="tenant-a", query="Campione", limit=5)] == attesi


def test_coda_privata_non_degrada_in_query_per_singola_riga(tmp_path, motore_ricerca):
    with closing(_repo(tmp_path)) as repository:
        for n in range(299):
            _voce_ricerca(repository, f"visibile-{n:04d}")
        for n in range(1000):
            _voce_ricerca(
                repository, f"privato-{n:04d}", visibility="privato",
                metadata={"owner_id": "altro"}, updated_at="2026-11-30",
            )
        _voce_ricerca(repository, "altro-studio", tenant_id="tenant-b")
        _imposta_motore(repository, motore_ricerca)
        query = []
        repository._conn.set_trace_callback(query.append)
        risultati = repository.search(tenant_id="tenant-a", query="Campione", limit=100, user=SimpleNamespace(id="utente"))
        assert len(risultati) == 100
        assert all(r.tenant_id == "tenant-a" and r.entity_id.startswith("visibile-") for r in risultati)
        assert len([sql for sql in query if sql.lstrip().upper().startswith("SELECT")]) < 20


def test_lex_pagina_solo_voci_consultabili_oltre_i_limiti_sql(tmp_path, monkeypatch, motore_ricerca):
    from flask import Flask, g

    from lex.http_ricerca_studio import ricerca_studio_http_payload
    from web.blueprints import global_search

    path = tmp_path / "global_search.db"
    with closing(GlobalSearchRepository(path)) as repository:
        for n in range(305):
            fields = (
                {"client_id": "C2"},
                {"fascicolo_id": "F-assente"},
                {"entity_id": f"F1:eliminato-{n}"},
                {"entity_id": f"F2:estraneo-{n}"},
                {"entity_type": "fascicolo", "fascicolo_id": "", "source_url": "https://example.invalid/riservato"},
            )[n % 5]
            _voce_ricerca(repository, f"negato-{n}", **fields)
        for n in range(17):
            _voce_ricerca(repository, f"F1:D{n:02d}", client_id="C1", updated_at="2026-11-30")
        _voce_ricerca(repository, "F1:privato", visibility="privato", metadata={"owner_id": "altro"})
        _voce_ricerca(repository, "F1:altro-studio", tenant_id="tenant-b")
        assert repository.fts_enabled
    if motore_ricerca == "like":
        monkeypatch.setattr(GlobalSearchRepository, "_has_fts", lambda _: False)
    monkeypatch.setattr("web.services.global_search_context.percorso_indice_ricerca_studio", lambda: path)
    monkeypatch.setattr(global_search, "_tenant_id", lambda: "tenant-a")
    monkeypatch.setattr("web.services.clienti_visibilita.clienti_condivisi_con_utente", lambda: {"C1"})
    fascicolo = SimpleNamespace(
        id="F1", id_cliente="C1", titolo="Fascicolo condiviso",
        documenti=[
            *(SimpleNamespace(id=f"D{n:02d}", eliminato_il=None) for n in range(17)),
            *(SimpleNamespace(id=f"eliminato-{n}", eliminato_il="2026-12-01") for n in range(305)),
            SimpleNamespace(id="privato", eliminato_il=None), SimpleNamespace(id="altro-studio", eliminato_il=None),
        ],
    )
    letture = []

    def leggi_fascicolo(fid):
        letture.append(fid)
        return fascicolo if fid == "F1" else None

    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: SimpleNamespace(get=leggi_fascicolo))
    prima = path.read_bytes()
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(id="utente", ha_permesso=lambda permesso: permesso == "fascicoli.leggi")
        pagine = []
        for pagina in range(1, 4):
            letture.clear()
            risposta = ricerca_studio_http_payload(f"Cerca nello studio Campione pagina {pagina}")
            assert f"Pagina {pagina} di 3" in risposta["answer"]
            assert letture.count("F1") == 1 and letture.count("F-assente") == 1
            pagine.append([r["url"] for r in risposta["lex_unified_chat"]["renderer_blocks"] if r["type"] == "client_card"])
        assert [len(pagina) for pagina in pagine] == [8, 8, 1]
        urls = [url for pagina in pagine for url in pagina]
        assert len(set(urls)) == 17
        assert set(urls) == {f"/fascicoli/F1/documenti/D{n:02d}/visualizza" for n in range(17)}
        ripetuta = ricerca_studio_http_payload("Cerca nello studio Campione pagina 2")
        assert [r["url"] for r in ripetuta["lex_unified_chat"]["renderer_blocks"] if r["type"] == "client_card"] == pagine[1]
        assert "disponibili in 3 pagine" in ricerca_studio_http_payload("Cerca nello studio Campione pagina 4")["answer"]
        suggerimenti = ricerca_studio_http_payload("Mostra i suggerimenti di ricerca nello studio per Campione pagina 2")
        assert [r["href"] for r in suggerimenti["lex_unified_chat"]["renderer_blocks"][0]["items"]] == pagine[1]
    assert path.read_bytes() == prima


def test_lex_non_si_ferma_a_soggetti_non_piu_esistenti(tmp_path, monkeypatch, motore_ricerca):
    from flask import Flask, g

    from lex.http_ricerca_studio import ricerca_studio_http_payload
    from web.blueprints import global_search

    path = tmp_path / "global_search.db"
    with closing(GlobalSearchRepository(path)) as repository:
        for n in range(101):
            _voce_ricerca(repository, f"assente-{n}", entity_type="soggetto", fascicolo_id="")
        _voce_ricerca(repository, "presente", entity_type="soggetto", fascicolo_id="", source_url="/soggetti/presente", updated_at="2026-11-30")
        assert repository.fts_enabled
    if motore_ricerca == "like":
        monkeypatch.setattr(GlobalSearchRepository, "_has_fts", lambda _: False)
    monkeypatch.setattr("web.services.global_search_context.percorso_indice_ricerca_studio", lambda: path)
    monkeypatch.setattr(global_search, "_tenant_id", lambda: "tenant-a")
    monkeypatch.setattr("web.helpers.get_soggetti", lambda: SimpleNamespace(
        get=lambda ident: SimpleNamespace(id="presente", id_cliente="C1") if ident == "presente" else None,
    ))
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(id="utente", ha_permesso=lambda permesso: permesso == "clienti.leggi")
        risposta = ricerca_studio_http_payload("Cerca nello studio Campione solo in soggetto")
    assert [r["url"] for r in risposta["lex_unified_chat"]["renderer_blocks"] if r["type"] == "client_card"] == ["/soggetti/presente"]


def test_lex_guasto_indice_espone_avviso_senza_modificare_db(
    tmp_path, monkeypatch, caplog,
):
    from urllib.parse import parse_qs, urlsplit

    from flask import Flask, g

    from lex.http_ricerca_studio import ricerca_studio_http_payload
    from web.blueprints import global_search

    path = tmp_path / "global_search.db"
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("CREATE TABLE sentinella (valore TEXT NOT NULL)")
        conn.execute("INSERT INTO sentinella (valore) VALUES (?)", ("intatto",))
        conn.commit()
        schema_prima = conn.execute(
            "SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY type, name"
        ).fetchall()

    bytes_prima = path.read_bytes()
    nomi_prima = {item.name for item in tmp_path.iterdir()}
    schemi_richiesti = []
    connessioni_chiuse = []
    ensure_schema_nativo = GlobalSearchRepository._ensure_schema
    close_nativo = GlobalSearchRepository.close

    def osserva_schema(self):
        schemi_richiesti.append(self.db_path)
        return ensure_schema_nativo(self)

    def osserva_chiusura(self):
        close_nativo(self)
        connessioni_chiuse.append(self._conn)

    monkeypatch.setattr(GlobalSearchRepository, "_ensure_schema", osserva_schema)
    monkeypatch.setattr(GlobalSearchRepository, "close", osserva_chiusura)
    monkeypatch.setattr(
        "web.services.global_search_context.percorso_indice_ricerca_studio",
        lambda: path,
    )
    monkeypatch.setattr(global_search, "_tenant_id", lambda: "tenant-a")

    domanda = "Cerca nello studio Campione solo in fascicoli"
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(
            id="qa",
            ha_permesso=lambda permesso: permesso in {
                "fascicoli.leggi", "clienti.leggi",
            },
        )
        for _ in range(2):
            risposta = ricerca_studio_http_payload(domanda)
            assert risposta["answer"] == (
                "Ricerca Studio non è disponibile in questo momento."
            )
            blocchi = risposta["lex_unified_chat"]["renderer_blocks"]
            avvisi = [blocco for blocco in blocchi if blocco["type"] == "warning"]
            assert len(avvisi) == 1
            assert avvisi[0]["items"] == risposta["warnings"]
            assert len(risposta["warnings"]) == 1
            assert "Non è stato possibile consultare" in risposta["warnings"][0]
            assert not any(blocco["type"] == "client_card" for blocco in blocchi)

            collegamenti = [
                item
                for blocco in blocchi
                if blocco["type"] == "actions"
                for item in blocco["items"]
            ]
            assert len(collegamenti) == 1
            destinazione = urlsplit(collegamenti[0]["href"])
            assert destinazione.path == "/global-search"
            assert parse_qs(destinazione.query) == {
                "q": ["Campione"], "type": ["fascicoli"],
            }

    assert any(
        record.exc_info
        and isinstance(record.exc_info[1], sqlite3.OperationalError)
        and "no such table: global_search_index" in str(record.exc_info[1])
        for record in caplog.records
    )
    assert schemi_richiesti == []
    assert len(connessioni_chiuse) == 2
    for conn in connessioni_chiuse:
        with pytest.raises(sqlite3.ProgrammingError, match="closed"):
            conn.execute("SELECT 1")

    assert path.read_bytes() == bytes_prima
    assert {item.name for item in tmp_path.iterdir()} == nomi_prima
    with closing(
        sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    ) as conn:
        assert conn.execute(
            "SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY type, name"
        ).fetchall() == schema_prima
        assert conn.execute("SELECT valore FROM sentinella").fetchall() == [
            ("intatto",),
        ]
