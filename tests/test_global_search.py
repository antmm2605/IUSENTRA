import pct.global_search.repository as repository_module

from pct.global_search.adapters import (
    ClientiSearchAdapter,
    DocumentiSearchAdapter,
    FascicoliSearchAdapter,
    ScadenzeSearchAdapter,
)
from pct.global_search.indexer import GlobalSearchIndexer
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
    repository = GlobalSearchRepository(path)
    try:
        indexer = GlobalSearchIndexer(repository, adapters=[FascicoliSearchAdapter()])
        indexer.reindex_all({
            "tenant_id": "tenant-a",
            "fascicoli": FakeManager([
                {"id": "F1", "titolo": "Conferma verifica", "id_cliente": "C1"},
                {"id": "F2", "titolo": "Conferma riservata", "id_cliente": "C2"},
            ]),
        })
    finally:
        repository.close()
    monkeypatch.setattr("web.services.global_search_context.percorso_indice_ricerca_studio", lambda: path)
    monkeypatch.setattr("web.blueprints.global_search._tenant_id", lambda: "tenant-a")
    monkeypatch.setattr("web.services.clienti_visibilita.clienti_condivisi_con_utente", lambda: {"C1"})
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: {"F1": SimpleNamespace(id_cliente="C1")})

    def vietato(*_):
        raise AssertionError("Lex non deve alterare lo schema dell’indice.")

    monkeypatch.setattr(GlobalSearchRepository, "_ensure_schema", vietato)
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda permesso: permesso == "fascicoli.leggi")
        risposta = ricerca_studio_http_payload("Cerca nello studio “Conferma”")
    blocchi = risposta["lex_unified_chat"]["renderer_blocks"]
    assert [(blocco["title"], blocco.get("url")) for blocco in blocchi if blocco["type"] == "client_card"] == [
        ("Conferma verifica", "/fascicoli/F1"),
    ]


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
