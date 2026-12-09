"""Prove applicative del controllo letture, con fascicoli e PDF sintetici."""
from dataclasses import replace
from types import SimpleNamespace

import pytest

from pct.registro_letture import Oggetto, RegistroLetture
from tests.test_archivio_letture_runtime import _app, _fascicolo, _pdf, _seed
from tests.test_archivio_letture_turni import lettura, _registro, _turno


@pytest.fixture(params=["sqlite", "postgres"])
def registry(tmp_path, request):
    from tests.test_registro_letture_controller41 import registry as controller_registry
    yield from controller_registry.__wrapped__(tmp_path, request)


def test_pdf_reali_due_zero_uno_zero_e_versione_non_riapre(tmp_path, monkeypatch):
    from pct.document_crypto import encrypt_doc
    from web.services import archivio_letture_runtime as runtime
    app = _app(tmp_path)
    fid, changed_id, unchanged_id = _seed(app)
    calls = []
    original = runtime._leggi_un_documento

    def traced(*args, **kwargs):
        calls.append(args[5].oggetto_id)
        return original(*args, **kwargs)

    monkeypatch.setattr(runtime, "_leggi_un_documento", traced)
    with app.app_context():
        first = runtime.leggi_fascicolo(_fascicolo(app, fid))
        assert first["documenti"]["letti"] == 2
    calls.clear()
    monkeypatch.setattr(runtime, "VERSIONE_MOTORE_DOCUMENTI", runtime.VERSIONE_MOTORE_DOCUMENTI + "-nuova")
    with app.app_context():
        second = runtime.leggi_fascicolo(_fascicolo(app, fid), rileggi_superati=True)
        assert second["documenti"]["letti"] == 0 and calls == []
        manager = app.extensions["core_runtime"]["get_fascicoli"]()
        manager.sostituisci_documento(
            fid, changed_id, "decreto.pdf",
            encrypt_doc(_pdf(["TRIBUNALE DI TORINO R.G. 777/2026",
                             "Il Giudice rinvia l'udienza al 20/01/2027 alle ore 10:00.",
                             "Si comunichi alle parti costituite a cura della cancelleria."])),
            caricato_da="Collaudo sintetico")
    with app.app_context():
        third = runtime.leggi_fascicolo(_fascicolo(app, fid))
        assert third["documenti"]["letti"] == 1
        assert calls == [changed_id] and unchanged_id not in calls
    calls.clear()
    with app.app_context():
        fourth = runtime.leggi_fascicolo(_fascicolo(app, fid))
        assert fourth["documenti"]["letti"] == 0 and calls == []


def test_perdita_claim_durante_estrazione_non_salva_fatti_ne_negativo(tmp_path, monkeypatch):
    from pct.registro_letture.controller_modello import PrenotazionePersa
    from web.services import archivio_letture_runtime as runtime
    from web.services.registro_letture_runtime import registro_corrente, tenant_corrente
    app = _app(tmp_path)
    fid, _, _ = _seed(app)

    def ownership_lost(*args, **kwargs):
        registry = registro_corrente()
        with registry.connection() as conn:
            conn.execute("UPDATE letture_lavori SET token='nuovo-proprietario' WHERE stato='running'")
        return []

    monkeypatch.setattr(runtime, "leggi_testo", ownership_lost)
    with app.app_context():
        registry, tenant = registro_corrente(), tenant_corrente()
        with pytest.raises(PrenotazionePersa):
            runtime.leggi_fascicolo(_fascicolo(app, fid))
        assert registry.letture(tenant, fid, lettore=runtime.LETTORE_DOCUMENTI) == []
        assert registry.fatti(tenant, fid) == []
        assert registry.impronta_fascicolo(tenant, fid, runtime.LETTORE_DOCUMENTI) == {}


def test_pec_negativa_non_diventa_fascicolo_completo(tmp_path):
    from web.services import archivio_letture_runtime as runtime
    registry = RegistroLetture(tmp_path / "pec.db")
    sources = [Oggetto(tipo="pec", oggetto_id="m", sha256="a" * 64),
               Oggetto(tipo="allegato_pec", oggetto_id="a", sha256="b" * 64)]
    registry.registra_inventario("s", "f", sources)
    registry.segna_letto("s", "f", sources[0], runtime.LETTORE_PEC)
    registry.segna_letto("s", "f", sources[1], runtime.LETTORE_PEC, stato="non_leggibile")
    runtime._segna_riga_pec(registry, "s", "f", impronta="sintetica")
    row = registry.impronta_fascicolo("s", "f", runtime.LETTORE_PEC)
    assert row["stato"] == "errore" and row["oggetti_letti"] == 1 and row["oggetti_totali"] == 2


def test_proroga_negata_interrompe_prima_della_cache_e_del_finally(lettura, monkeypatch):
    from web.services import archivio_letture_runtime as runtime
    app, fid, _, _ = lettura
    registry, tenant = _registro(app)
    registry.accoda_evento(tenant, fid)
    original = RegistroLetture.rinnova_evento
    calls = 0
    prepared = []

    def renew(self, tenant, case, worker, generation, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            with self.connection() as conn:
                conn.execute("UPDATE letture_eventi SET worker_id='nuovo-proprietario' "
                             "WHERE tenant_id=? AND fascicolo_id=?", (tenant, case))
            return False
        return original(self, tenant, case, worker, generation, **kwargs)

    monkeypatch.setattr(RegistroLetture, "rinnova_evento", renew)
    monkeypatch.setattr(runtime, "_prepara_lettura", lambda *a, **k: prepared.append(a) or True)
    # Una sola partita: il secondo rinnovo è la prima proroga dei passi finali.
    monkeypatch.setattr(runtime, "OGGETTI_PER_GIRO", 20)
    _turno(app, fid)
    assert calls == 2 and prepared == []
    with registry.connection() as conn:
        row = conn.execute("SELECT worker_id,stato FROM letture_eventi "
                           "WHERE tenant_id=? AND fascicolo_id=?", (tenant, fid)).fetchone()
    assert row["worker_id"] == "nuovo-proprietario" and row["stato"] == "running"
    assert all(l.stato == "letto" for l in registry.letture(tenant, fid, lettore=runtime.LETTORE_DOCUMENTI))


def test_nome_uguale_non_associa_testo_sql_di_un_altro_hash(tmp_path, monkeypatch):
    from web.services import archivio_letture_runtime as runtime
    import web.services.document_intelligence_runtime as document_ai
    import web.services.registro_letture_runtime as registro_runtime
    app = _app(tmp_path)
    fid, did, _ = _seed(app)
    repository = SimpleNamespace(
        list_documents=lambda *a: [SimpleNamespace(id="altro", status="ready", sha256="f" * 64,
                                                   original_filename="decreto.pdf", updated_at="2026",
                                                   current_version_id="v1")],
        get_extracted_text=lambda *a: pytest.fail("L'omonimia non è una prova dell'impronta"))
    monkeypatch.setattr(document_ai, "build_document_ai_service", lambda: SimpleNamespace(repository=repository))
    monkeypatch.setattr(registro_runtime, "impronte_contenuto", lambda *a: None)
    monkeypatch.setattr(runtime, "_testo_ocr", lambda *a: "")
    with app.app_context():
        assert runtime.testi_indice_archivio(_fascicolo(app, fid), documento_ids={did}) == {}


def test_testo_sql_parziale_non_certifica_una_lettura_completa(tmp_path, monkeypatch):
    from web.services import archivio_letture_runtime as runtime
    import web.services.document_intelligence_runtime as document_ai
    import web.services.registro_letture_runtime as registro_runtime
    app = _app(tmp_path)
    fid, did, _ = _seed(app)
    with app.app_context():
        fascicolo = _fascicolo(app, fid)
        source = next(d for d in fascicolo.documenti if d.id == did)
        record = SimpleNamespace(id="r", status="ready", sha256=source.hash_sha256,
                                 original_filename=source.nome, updated_at="2026", current_version_id="v1")
        repository = SimpleNamespace(
            list_documents=lambda *a: [record],
            get_extracted_text=lambda *a: SimpleNamespace(text="primo estratto", warnings=["text_truncated"]))
        monkeypatch.setattr(document_ai, "build_document_ai_service", lambda: SimpleNamespace(repository=repository))
        monkeypatch.setattr(registro_runtime, "impronte_contenuto", lambda *a: None)
        monkeypatch.setattr(runtime, "_testo_ocr", lambda *a: "")
        with pytest.raises(ValueError, match="parziale"):
            runtime.testi_indice_archivio(fascicolo, documento_ids={did})


def test_consultazione_solo_testo_salvato_non_riapre_un_originale(tmp_path, monkeypatch):
    from web.services import archivio_letture_runtime as runtime
    monkeypatch.setattr(runtime, "_testo_ocr", lambda *a: "")
    monkeypatch.setattr(runtime, "_testo_indice", lambda *a: "")
    monkeypatch.setattr(runtime, "_testo_nativo", lambda *a: pytest.fail("Riapertura originale non richiesta"))
    assert runtime.testi_documento(SimpleNamespace(id="f"), SimpleNamespace(id="d"), preferisci_salvati=True) == []


@pytest.mark.parametrize("wrapper,module,operation", [
    ("_allinea_obblighi_notifica", "web.services.obblighi_notifica_runtime", "allinea_scadenze"),
    ("_aggiorna_rag", "web.services.rag_archivio_runtime", "aggiorna_rag_da_archivio"),
    ("_riallinea_notifiche_del_fascicolo", "web.services.fascicolo_lettura_verifiche", "verifica_notifiche"),
    ("_registra_esiti_udienze", "pct.esito_udienza", "registra_esiti"),
])
def test_derivati_non_assorbono_la_perdita_della_prenotazione(monkeypatch, wrapper, module, operation):
    import importlib
    from pct.registro_letture.controller_modello import PrenotazionePersa
    from web.services import archivio_letture_runtime as runtime

    def lost(*args, **kwargs):
        raise PrenotazionePersa("Token sostituito da un altro worker")

    monkeypatch.setattr(importlib.import_module(module), operation, lost)
    if wrapper == "_allinea_obblighi_notifica":
        monkeypatch.setattr(importlib.import_module("web.services.obblighi_notifica_sintesi"),
                            "valuta", lambda fascicolo: [])
    if wrapper == "_registra_esiti_udienze":
        monkeypatch.setattr(runtime, "fatti_fascicolo", lambda fascicolo: [])
        helpers = importlib.import_module("web.helpers")
        monkeypatch.setattr(helpers, "get_scadenziario", lambda: SimpleNamespace())
        monkeypatch.setattr(helpers, "get_agenda", lambda: SimpleNamespace())
    args = ("f",) if wrapper == "_riallinea_notifiche_del_fascicolo" else (SimpleNamespace(id="f"),)
    if wrapper == "_aggiorna_rag":
        args += (SimpleNamespace(),)
    with pytest.raises(PrenotazionePersa):
        getattr(runtime, wrapper)(*args)


@pytest.mark.parametrize("decision", ["", "corretta", "ignorata"])
def test_rilettura_pec_generica_conserva_fatti_verificati_e_decisioni(registry, decision):
    from pct.registro_letture import Fatto
    r, _ = registry
    source = Oggetto(tipo="pec", oggetto_id="ricevuta", sha256="a" * 64)
    r.registra_inventario("s", "f", [source])
    proof = Fatto(categoria="data", campo="consegna_pec_gestore", valore="2026-12-08",
                  valore_letto="2026-12-08", origine="ricevute_pec_gestore", verifica="verificata",
                  prove=[{"codice": "firma_gestore", "esito": "verificata"}])
    r.registra_fatti("s", "f", source, "pec", [proof], campo=proof.campo)
    initial = r.fatti("s", "f")[0]
    if decision:
        r.decidi_fatto("s", initial.id, verifica=decision, valore="2026-12-09", utente_id="avvocato")
    before = next(f for f in r.fatti("s", "f", verifiche=None) if f.id == initial.id).to_dict()
    generic = Fatto(categoria="data", campo="udienza", valore="2027-01-20", origine="testo")
    r.registra_fatti("s", "f", source, "pec", [generic])
    # Anche la collisione sulla stessa chiave conserva la verifica più specifica.
    r.registra_fatti("s", "f", source, "pec", [
        replace(generic, valore="2027-02-20"), replace(proof, origine="testo", prove=[])])
    after = next(f for f in r.fatti("s", "f", verifiche=None) if f.id == initial.id).to_dict()
    assert after == before
    assert [f.valore for f in r.fatti("s", "f", campo="udienza")] == ["2027-02-20"]
    changed = replace(proof, prove=[{"codice": "firma_gestore", "esito": "nuovo_riscontro"}])
    r.registra_fatti("s", "f", source, "pec", [changed], campo=proof.campo)
    current = next(f for f in r.fatti("s", "f", verifiche=None) if f.id == initial.id).to_dict()
    assert current == before if decision else current["prove"] == changed.prove


@pytest.mark.parametrize("lost", [False, True])
def test_cache_obblighi_fallita_non_diventa_successo_del_worker(registry, monkeypatch, lost):
    import sqlite3
    from flask import Flask
    from pct.registro_letture.controller_modello import PrenotazionePersa, PresidiNonDisponibili
    from web.services import obblighi_notifica_sintesi as summary
    from web.services import registro_letture_runtime as runtime

    r, _ = registry
    r.accoda_evento("s", "f", presidi=True)
    event = r.reclama_evento("s", "f", "worker")
    monkeypatch.setattr(runtime, "registro_corrente", lambda **k: r)
    monkeypatch.setattr(runtime, "tenant_corrente", lambda: "s")
    def fail(*args, **kwargs):
        if lost:
            raise PrenotazionePersa("token non più corrente")
        raise sqlite3.OperationalError("cache indisponibile")
    monkeypatch.setattr(r, "payload_cache_set", fail)
    with Flask(__name__).test_request_context("/worker"), r.evento_in_corso(
            "s", "f", "worker", event["generation"]):
        with pytest.raises(PrenotazionePersa if lost else PresidiNonDisponibili):
            summary.salva("f", [])
