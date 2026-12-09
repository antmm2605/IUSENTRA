"""RAG nativo: il destinatario riusa solo SQL e prenota la singola fonte."""
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from pct.local_ai import LocalAIService
from pct.registro_letture.consegne_prenotazioni import prenota, rilascia
from pct.registro_letture.controller_modello import FonteSuperata, PrenotazionePersa, PresidiNonDisponibili
from tests.test_document_ai_controller41 import indexed, source, run
from tests.test_registro_letture_controller41 import registry, TENANT, CASE
from web.services.rag_archivio_controller import pubblicazione_testo
from web.services.rag_archivio_runtime import indicizza_testi_archivio


def native_rag(tmp_path):
    return LocalAIService(
        db_path=str(tmp_path / "rag.db"), policy_path=str(tmp_path / "policy.json"),
        config_path=str(tmp_path / "studio.json"), app_root=str(Path(__file__).resolve().parents[1]),
        models_path=str(tmp_path / "models"),
    )


@pytest.fixture
def chain(indexed, tmp_path, monkeypatch):
    r, reopen, repo, service = indexed
    one, first = source(tmp_path, "d1", b"Il giudice assegna il termine per le note scritte.")
    two, second = source(tmp_path, "d2", b"La parte deposita il ricorso introduttivo del giudizio.")
    r.registra_inventario(TENANT, CASE, [one, two])
    originals = {first.content_path.resolve(), second.content_path.resolve()}
    assert run(service, [first, second]).summary.ready == 2
    case = SimpleNamespace(id=CASE, documenti=[
        SimpleNamespace(id=one.oggetto_id, nome="primo.txt"),
        SimpleNamespace(id=two.oggetto_id, nome="secondo.txt"),
    ])
    original_read = Path.read_bytes

    def forbidden_original(path):
        if path.resolve() in originals:
            raise AssertionError("Il RAG ha riaperto un originale già letto.")
        return original_read(path)

    monkeypatch.setattr(Path, "read_bytes", forbidden_original)
    yield r, reopen, repo, native_rag(tmp_path), case, one, two


def execute(chain, **kwargs):
    r, _, repo, rag, case, _, _ = chain
    return indicizza_testi_archivio(case, repo, rag, r, TENANT, **kwargs)


def test_due_zero_e_ripristino_destinatario_solo_sql(chain, monkeypatch):
    r, _, repo, rag, case, one, _ = chain
    assert execute(chain)["indexed"] == 2
    before = r.letture(TENANT, CASE, lettore="rag_locale")
    with rag._connect() as conn:
        rows = [dict(row) for row in conn.execute("SELECT * FROM rag_chunks ORDER BY id").fetchall()]
    assert rows and {row["practice_id"] for row in rows} == {CASE}
    assert execute(chain)["indexed"] == 0
    assert r.letture(TENANT, CASE, lettore="rag_locale") == before
    original = repo.get_extracted_text
    calls = []

    def counted(*args, **kwargs):
        calls.append(args[2])
        return original(*args, **kwargs)

    monkeypatch.setattr(repo, "get_extracted_text", counted)
    assert execute(chain, retry_document_ids={one.oggetto_id})["indexed"] == 1
    assert len(calls) == 1
    # Una consegna derivata non altera la ricevuta della lettura originale.
    assert r.letture(TENANT, CASE, lettore="rag_locale") == before
    with rag._connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM rag_documents").fetchone()[0] == 2
    calls.clear()
    assert execute(chain)["indexed"] == 0 and calls == []


def test_prenotazione_occupata_non_legge_neppure_il_testo_salvato(chain, monkeypatch):
    r, reopen, repo, _, _, one, two = chain
    held = [prenota(reopen(), TENANT, CASE, "rag_locale:" + obj.oggetto_id) for obj in (one, two)]
    original = repo.get_extracted_text

    def forbidden(*args, **kwargs):
        raise AssertionError("Una consegna già prenotata non deve ripartire.")

    monkeypatch.setattr(repo, "get_extracted_text", forbidden)
    with pytest.raises(PresidiNonDisponibili, match="già in corso"):
        execute(chain)
    assert r.letture(TENANT, CASE, lettore="rag_locale") == []
    monkeypatch.setattr(repo, "get_extracted_text", original)
    for claim in held:
        rilascia(r, claim)
    assert execute(chain)["indexed"] == 2


def test_errore_destinatario_rilascia_e_ritenta_senza_originali(chain, monkeypatch):
    r, _, _, rag, _, _, _ = chain
    original = rag.index_text_document
    attempts = []

    def unavailable(**kwargs):
        attempts.append(kwargs["source_id"])
        raise RuntimeError("Archivio RAG temporaneamente non disponibile")

    monkeypatch.setattr(rag, "index_text_document", unavailable)
    with pytest.raises(RuntimeError, match="temporaneamente"):
        execute(chain)
    assert len(attempts) == 1
    assert r.letture(TENANT, CASE, lettore="rag_locale") == []
    with r.connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM letture_consegne_lavori WHERE token<>''").fetchone()[0] == 0
    monkeypatch.setattr(rag, "index_text_document", original)
    assert execute(chain)["indexed"] == 2
    assert execute(chain)["indexed"] == 0


def test_fonte_cambiata_e_token_sostituito_non_pubblicano(chain, monkeypatch):
    from web.services import rag_archivio_controller as controller
    r, reopen, _, _, _, one, two = chain
    changed = replace(one, sha256="c" * 64, sha256_archivio="c" * 64)
    r.registra_inventario(TENANT, CASE, [changed, two])
    with pytest.raises(FonteSuperata), pubblicazione_testo(r, TENANT, CASE, one):
        pytest.fail("La fonte superata non autorizza alcuna pubblicazione.")
    stale = prenota(r, TENANT, CASE, "rag_locale:" + two.oggetto_id)
    with r.connection() as conn:
        conn.execute("UPDATE letture_consegne_lavori SET lease_until='2000-01-01T00:00:00Z' WHERE token=?",
                     (stale.token,))
    newer = prenota(reopen(), TENANT, CASE, "rag_locale:" + two.oggetto_id)
    assert newer and newer.token != stale.token
    monkeypatch.setattr(controller, "prenota", lambda *args, **kwargs: stale)
    with pytest.raises(PrenotazionePersa), pubblicazione_testo(r, TENANT, CASE, two):
        pytest.fail("Il token scaduto non autorizza alcuna pubblicazione.")
    assert r.letture(TENANT, CASE, lettore="rag_locale") == []
    with r.connection() as conn:
        assert conn.execute("SELECT token FROM letture_consegne_lavori WHERE presidio=?",
                            ("rag_locale:" + two.oggetto_id,)).fetchone()[0] == newer.token


def test_stessa_lista_pendente_non_ripubblica_dopo_ricevuta(chain):
    r, _, _, _, _, one, _ = chain
    assert execute(chain)["indexed"] == 2
    with pubblicazione_testo(r, TENANT, CASE, one) as allowed:
        assert allowed is False


def test_chiave_consegna_isola_studio_fascicolo_e_documento(chain):
    r, reopen, _, _, _, one, _ = chain
    first = prenota(r, TENANT, CASE, "rag_locale:" + one.oggetto_id)
    assert first
    second = prenota(reopen(), "altro-studio", CASE, "rag_locale:" + one.oggetto_id)
    third = prenota(reopen(), TENANT, "altro-fascicolo", "rag_locale:" + one.oggetto_id)
    fourth = prenota(reopen(), TENANT, CASE, "rag_locale:altro-documento")
    assert all((second, third, fourth))

def test_estrazione_parziale_non_alimenta_lex_come_documento_completo(chain):
    r, _, repo, rag, _, one, _ = chain
    record = next(row for row in repo.list_documents(TENANT, CASE) if row.sha256 == one.sha256)
    extracted = repo.get_extracted_text(TENANT, CASE, record.id, record.current_version_id)
    repo.save_extracted_text(replace(extracted, warnings=["Estrazione parziale: pagina non disponibile"]))
    report = execute(chain)
    assert report["indexed"] == 1 and report["waiting_for_text"] == 1
    receipt = next(row for row in r.letture(TENANT, CASE, lettore="rag_locale") if row.oggetto_id == one.oggetto_id)
    assert receipt.stato == "non_leggibile" and "incompleta" in receipt.esito["motivo"]
    with rag._connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM rag_documents WHERE source_id=?", (one.oggetto_id,)).fetchone()[0] == 0
