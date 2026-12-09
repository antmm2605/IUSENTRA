"""Una consegna fallita riprende da SQL, senza riaprire documenti già letti."""
from pathlib import Path

import pytest

from pct.registro_letture.controller_modello import PresidiNonDisponibili
from tests.test_archivio_letture_runtime import _app, _seed, _fascicolo
from tests.test_archivio_letture_turni import _registro, _turno
from tests.test_document_ai_controller41 import trace_reads
from tests.test_document_ai_worker41 import _solo_consumer_isolati
from tests.test_rag_controller41 import native_rag
from tests.test_registro_letture_controller41 import registry as registry  # noqa: F401


def test_errore_rag_riprende_solo_destinatario_dopo_lettura_nativa(tmp_path, monkeypatch):
    from lex.providers import local_ai_service
    from web.services import archivio_letture_runtime as runtime

    app = _app(tmp_path)
    fid, _, _ = _seed(app)
    actual_catalog = runtime._aggiorna_catalogo_sql
    _solo_consumer_isolati(monkeypatch)
    monkeypatch.setattr(runtime, "_aggiorna_catalogo_sql", actual_catalog)
    rag = native_rag(tmp_path)
    monkeypatch.setattr(local_ai_service, "get_local_ai_service", lambda: rag)
    index = rag.index_text_document
    failed = []

    def unavailable(**kwargs):
        failed.append(kwargs["source_id"])
        raise RuntimeError("Destinatario SQL temporaneamente indisponibile")

    monkeypatch.setattr(rag, "index_text_document", unavailable)
    registry, tenant = _registro(app)
    with app.app_context():
        manager = app.extensions["core_runtime"]["get_fascicoli"]()
        paths = [Path(manager.documents_dir) / doc.percorso for doc in _fascicolo(app, fid).documenti]
    reads = trace_reads(monkeypatch, paths)
    registry.accoda_evento(tenant, fid, presidi=True)
    _turno(app, fid)
    state = registry.esito_evento(tenant, fid)
    assert state["stato"] == "pending" and state["last_error_code"] == "PresidiNonDisponibili", state
    assert len(reads) == 2 and len(failed) == 1
    assert len(registry.letture(tenant, fid, lettore="indice_documentale")) == 2
    assert all(item.stato == "letto" for item in registry.letture(tenant, fid, lettore="indice_documentale"))
    reads.clear()
    with registry.connection() as conn:
        conn.execute("UPDATE letture_eventi SET available_at='' WHERE tenant_id=? AND fascicolo_id=?", (tenant, fid))
    monkeypatch.setattr(rag, "index_text_document", index)
    monkeypatch.setattr(runtime, "_indicizza_fonti_pendenti",
                        lambda *args, **kwargs: pytest.fail("Il retry dei destinatari non deve preindicizzare."))
    _turno(app, fid)
    assert registry.esito_evento(tenant, fid)["stato"] == "idle"
    assert reads == []
    assert len(registry.letture(tenant, fid, lettore="rag_locale")) == 2
    with rag._connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM rag_documents").fetchone()[0] == 2


def test_cache_presente_e_fascicolo_aperto_significano_scheda_pronta(monkeypatch):
    from types import SimpleNamespace
    from web.blueprints import api_v1_react as api
    from web.services import ragionamento_raccolta

    monkeypatch.setattr(api, "_lettura_cache_key", lambda fid: "chiave-sintetica")
    monkeypatch.setattr(api, "_LETTURA_CACHE", SimpleNamespace(
        get=lambda key: '{"lettura":{"stato":"in_corso"}}'))
    monkeypatch.setattr(ragionamento_raccolta, "salva_percorso_concluso", lambda *args: False)
    assert api.prepara_lettura_in_cache("fascicolo-sintetico") is True


def test_cache_non_preparata_non_diventa_consegna_riuscita(monkeypatch):
    from web.blueprints import api_v1_react as api
    from web.services import archivio_letture_runtime as runtime, obblighi_notifica_sintesi

    monkeypatch.setattr(obblighi_notifica_sintesi, "leggi_completi", lambda *args: [])
    monkeypatch.setattr(api, "prepara_lettura_in_cache", lambda *args: False)
    with pytest.raises(PresidiNonDisponibili, match="ancora da preparare"):
        runtime._prepara_lettura("fascicolo-sintetico")


def test_conferma_presidi_commit_rollback_e_nuova_richiesta_sui_backend_nativi(registry):
    from pct.registro_letture.pubblicazione import completa_presidi_evento

    r, reopen = registry
    tenant, fid, worker = "studio-sintetico", "fascicolo-sintetico", "worker-sintetico"
    r.accoda_evento(tenant, fid, presidi=True)
    evento = r.reclama_evento(tenant, fid, worker)
    with r.evento_in_corso(tenant, fid, worker, evento["generation"]):
        with pytest.raises(PresidiNonDisponibili), r.pubblicazione_evento():
            completa_presidi_evento(r)
            assert not r.presidi_in_corso(tenant, fid)
            raise PresidiNonDisponibili("Cache non confermata")
    assert reopen().presidi_in_corso(tenant, fid)
    with r.evento_in_corso(tenant, fid, worker, evento["generation"]), r.pubblicazione_evento():
        completa_presidi_evento(r)
    assert not reopen().presidi_in_corso(tenant, fid)
    r.accoda_evento(tenant, fid, presidi=True)
    with r.evento_in_corso(tenant, fid, worker, evento["generation"]), r.pubblicazione_evento():
        completa_presidi_evento(r)
        assert r.presidi_in_corso(tenant, fid)
