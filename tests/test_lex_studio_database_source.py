from __future__ import annotations

import pytest

from lex.contracts import LexRequest
from lex.retrieval.source_router import SourceRouter
from lex.retrieval.sources.studio_database import StudioDatabaseSource
from pct.global_search.adapters import (
    ComunicazioniSearchAdapter,
    EmailRicevuteSearchAdapter,
    default_adapters,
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


def test_router_aggancia_studio_database_senza_web_libero():
    request = LexRequest(
        tenant_id="tenant-a",
        user_id="u1",
        session_id="s1",
        query="Qual e' l'ultima PEC ricevuta?",
    )

    names = [source.__class__.__name__ for source in SourceRouter().resolve(request, {}, "chat")]

    assert names[0] == "StudioDatabaseSource"

    free_request = LexRequest(
        tenant_id="tenant-a",
        user_id="u1",
        session_id="s1",
        query="cerca liberamente questo tema",
        metadata={"source_mode": "web_libero", "free_web_enabled": True},
    )
    free_names = [source.__class__.__name__ for source in SourceRouter().resolve(free_request, {}, "chat")]

    assert free_names == ["OfficialWebSource"]


def test_default_adapters_includono_email_pec_e_ordinaria():
    adapter_names = [adapter.__class__.__name__ for adapter in default_adapters()]

    assert "EmailRicevuteSearchAdapter" in adapter_names


def test_reindex_indicizza_comunicazioni_pec_email_e_allegati(tmp_path):
    repo = GlobalSearchRepository(tmp_path / "global_search.db")
    try:
        context = {
            "tenant_id": "tenant-a",
            "messaggi": FakeManager(
                [
                    {
                        "id": "MSG-PEC-1",
                        "tipo": "PEC",
                        "oggetto": "Deposito memoria",
                        "mittente": "cancelleria@example.it",
                        "destinatari": "studio@example.it",
                        "corpo": "Comunicazione di cancelleria",
                        "allegati_salvati": [{"nome": "ricevuta-accettazione.eml"}],
                    }
                ]
            ),
            "email_pec": FakeManager(
                [
                    {
                        "id": "PEC-1",
                        "oggetto": "Ultima PEC ricevuta",
                        "mittente": "tribunale@example.it",
                        "destinatari": "studio@example.it",
                        "corpo_testo": "Notifica con allegato",
                        "allegati": [{"nome": "procura.pdf"}],
                        "data": "2026-05-19T09:15:00",
                    }
                ]
            ),
            "email_ordinaria": FakeManager(
                [
                    {
                        "id": "MAIL-1",
                        "oggetto": "Email ordinaria cliente",
                        "mittente": "cliente@example.it",
                        "corpo_testo": "Promemoria operativo",
                        "allegati": [{"nome": "documento-cliente.pdf"}],
                    }
                ]
            ),
        }
        report = GlobalSearchIndexer(
            repo,
            adapters=[ComunicazioniSearchAdapter(), EmailRicevuteSearchAdapter()],
        ).reindex_all(context)

        assert report.indexed == 3
        pec_results = repo.search(tenant_id="tenant-a", query="procura", limit=5)
        mail_results = repo.search(tenant_id="tenant-a", query="documento cliente", limit=5)
        message_results = repo.search(tenant_id="tenant-a", query="ricevuta accettazione", limit=5)

        assert pec_results[0].entity_type == "pec"
        assert pec_results[0].source_url == "/email/messaggio/PEC-1"
        assert pec_results[0].metadata["allegati"] == ["procura.pdf"]
        assert mail_results[0].entity_type == "email"
        assert mail_results[0].source_url == "/email-ordinaria/messaggio/MAIL-1"
        assert message_results[0].entity_type == "pec"
        assert message_results[0].metadata["allegati"] == ["ricevuta-accettazione.eml"]
    finally:
        repo.close()


def test_studio_database_source_filtra_fonti_legali_e_mantiene_identita(tmp_path):
    db_path = tmp_path / "global_search.db"
    repo = GlobalSearchRepository(db_path)
    try:
        repo.upsert_document(
            GlobalSearchDocument(
                tenant_id="tenant-a",
                entity_type="cliente",
                entity_id="C1",
                title="Mario Rossi",
                body="Codice fiscale RSSMRA80A01H501U",
                source_module="clienti",
                source_url="/clienti/C1",
            )
        )
        repo.upsert_document(
            GlobalSearchDocument(
                tenant_id="tenant-a",
                entity_type="legal_intelligence",
                entity_id="L1",
                title="Mario Rossi Cassazione",
                body="Fonte legale gia' trattata dagli adapter dedicati",
                source_module="legal_intelligence",
                source_url="/ricerca-legale",
            )
        )
    finally:
        repo.close()

    request = LexRequest(
        tenant_id="tenant-a",
        user_id="u1",
        session_id="s1",
        query="Mario Rossi",
    )
    items = StudioDatabaseSource().search(
        ["Mario Rossi"],
        request=request,
        context={"tenant_id": "tenant-a", "global_search_db_path": str(db_path)},
    )

    assert len(items) == 1
    assert items[0].source_type == "studio_db:cliente"
    assert items[0].source_id == "C1"
    assert items[0].metadata["source_url"] == "/clienti/C1"
    assert items[0].verified_reference is True


def _http_source_context(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from flask import Flask
    from lex.http_bounded_bridge import _user_id
    import web.helpers as helpers
    import web.services.clienti_visibilita as visibility
    import web.services.global_search_context as paths

    app = Flask(__name__)
    app.config["TESTING"] = True
    actor = SimpleNamespace(id="u1", username="operatore", ha_permesso=lambda name: name == "agenda.leggi")
    tenant = SimpleNamespace(id="tenant-a", slug="studio-a")
    db_path = tmp_path / "authoritative.db"
    foreign_path = tmp_path / "different.db"
    for path, entity in ((db_path, "allowed"), (foreign_path, "foreign-path")):
        repository = GlobalSearchRepository(path)
        try:
            assert repository.fts_enabled
            repository.upsert_document(GlobalSearchDocument(
                tenant_id="tenant-a", entity_type="appuntamento", entity_id=entity,
                title="Riscontro", body="Contenuto sintetico", client_id="C-ok",
                source_module="agenda", source_url="/agenda/" + entity,
            ))
        finally:
            repository.close()
    monkeypatch.setattr(helpers, "tenant_corrente", lambda: tenant)
    monkeypatch.setattr(paths, "percorso_indice_ricerca_studio", lambda: db_path)
    monkeypatch.setattr(visibility, "accesso_globale_clienti", lambda: False)
    monkeypatch.setattr(visibility, "clienti_condivisi_con_utente", lambda: {"C-ok"})
    request = LexRequest(
        tenant_id="tenant-a", user_id=_user_id(actor), session_id="http-source", query="Riscontro",
    )
    return app, actor, request, db_path, foreign_path


@pytest.mark.parametrize("fts", [True, False], ids=["fts", "like"])
def test_http_studio_source_uses_current_permissions_and_tenant_path_before_quota(tmp_path, monkeypatch, fts):
    from flask import g

    app, actor, request, db_path, foreign_path = _http_source_context(tmp_path, monkeypatch)
    repository = GlobalSearchRepository(db_path)
    try:
        repository.remove_entity("tenant-a", "appuntamento", "allowed")
        for index in range(310):
            repository.upsert_document(GlobalSearchDocument(
                tenant_id="tenant-a", entity_type="appuntamento", entity_id=f"hidden-{index}",
                title="Riscontro", body="Riscontro non condiviso", client_id="C-hidden",
                source_module="agenda", source_url=f"/agenda/hidden-{index}",
            ))
        for kind, owner, entity in (
            ("fattura", "", "no-domain"), ("appuntamento", "other", "other-owner"),
            ("appuntamento", "u1", "mine"), ("appuntamento", "", "allowed"),
        ):
            repository.upsert_document(GlobalSearchDocument(
                tenant_id="tenant-a", entity_type=kind, entity_id=entity,
                title="Riscontro", body="Riscontro sintetico", client_id="C-ok",
                source_module="agenda", source_url="/agenda/" + entity,
                visibility="privato" if owner else "studio",
                metadata={"owner_id": owner} if owner else {},
            ))
        repository.upsert_document(GlobalSearchDocument(
            tenant_id="tenant-b", entity_type="appuntamento", entity_id="other-tenant",
            title="Riscontro", source_url="/agenda/other-tenant",
        ))
        if not fts:
            with repository._conn:
                repository._conn.execute("DROP TABLE global_search_index_fts")
    finally:
        repository.close()

    before = {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in (db_path, foreign_path)}
    with app.test_request_context("/api/lex"):
        g.utente_corrente = actor
        # Il contesto fornito al retrieval non può selezionare un altro archivio.
        items = StudioDatabaseSource(limit=2).search(
            ["Riscontro"], request=request,
            context={"tenant_id": "tenant-a", "global_search_db_path": str(foreign_path)},
        )
    assert {item.source_id for item in items} == {"mine", "allowed"}
    assert all(item.source_type == "studio_db:appuntamento" for item in items)
    assert all(item.metadata["source_url"] in {"/agenda/mine", "/agenda/allowed"} for item in items)
    assert {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in before} == before


@pytest.mark.parametrize("problem", [
    "no_actor", "actor_mismatch", "request_tenant", "context_tenant", "path_failure", "no_permissions",
])
def test_http_studio_source_never_falls_back_to_unscoped_search(tmp_path, monkeypatch, problem):
    from dataclasses import replace

    from flask import g
    import pct.global_search.service as service
    import web.services.clienti_visibilita as visibility
    import web.services.global_search_context as paths

    app, actor, request, db_path, _ = _http_source_context(tmp_path, monkeypatch)
    context = {"tenant_id": "tenant-a", "global_search_db_path": str(db_path)}
    called = []

    def unscoped(*args, **kwargs):
        called.append(True)
        return []

    monkeypatch.setattr(service, "search_for_lex", unscoped)
    if problem == "actor_mismatch":
        request = replace(request, user_id="another-user")
    elif problem == "request_tenant":
        request = replace(request, tenant_id="tenant-b")
    elif problem == "context_tenant":
        context["tenant_id"] = "tenant-b"
    elif problem == "path_failure":
        def unavailable():
            raise OSError("synthetic resolver failure")
        monkeypatch.setattr(paths, "percorso_indice_ricerca_studio", unavailable)
    elif problem == "no_permissions":
        actor.ha_permesso = lambda name: False
        monkeypatch.setattr(visibility, "clienti_condivisi_con_utente", lambda: set())
    with app.test_request_context("/api/lex"):
        g.utente_corrente = None if problem == "no_actor" else actor
        assert StudioDatabaseSource().search(["Riscontro"], request=request, context=context) == []
    assert called == []
