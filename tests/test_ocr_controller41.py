"""Coda OCR, cache e registro reali: nessun originale al di fuori della fixture."""
from contextlib import contextmanager
from dataclasses import replace
import hashlib
from pathlib import Path
from types import SimpleNamespace

import pytest

from pct.ocr_jobs import OCRJobStore
from pct.ocr_reading import extract_complete, process
from pct.registro_letture.controller_modello import FonteSuperata, PrenotazionePersa
from tests.test_registro_letture_controller41 import CASE, TENANT, doc, registry


class Source:
    """Il confine catalogo è isolato qui; il suo SQL nativo ha test separati."""
    def __init__(self, registry, obj, path):
        self.registry, self.object, self.path, self.name = registry, obj, path, path.name
        self.marked = False

    def validate(self):
        current = self.registry.oggetto(TENANT, CASE, "documento", self.object.oggetto_id)
        if current is None or current.impronta != self.object.impronta:
            raise FonteSuperata("Fonte sostituita")

    @contextmanager
    def publication(self, *, mark=False):
        self.validate()
        yield
        self.marked |= mark


def seeded(registry, tmp_path, *, count=1):
    r, _ = registry
    store = OCRJobStore(str(tmp_path / "queue.db"))
    objects, sources = [], []
    for number in range(count):
        content = f"Originale sintetico {number}".encode()
        obj = doc(str(number), content)
        path = tmp_path / (obj.oggetto_id + ".pdf")
        path.write_bytes(content)
        objects.append(obj)
        sources.append(Source(r, obj, path))
    r.registra_inventario(TENANT, CASE, objects)
    return r, store, sources


def enqueue(store, source, *, digest=None):
    obj = source.object
    return store.enqueue(percorso=str(source.path), hash_sha256=digest or obj.sha256,
        id_fasc=CASE, id_doc=obj.oggetto_id, nome_doc=source.name, tipo_doc="ATTO",
        index_path=str(source.path.parent / "index.db"), tenant_id=TENANT,
        registro_path=str(source.registry.db_path))


def work(store, source, *, extractor=lambda content, name: content.decode()):
    enqueue(store, source)
    job = store.claim_next(worker_id="worker")
    process(store, job, source, extract=extractor, decrypt=lambda value: value)
    return job


def test_ocr_due_zero_uno_zero_e_versione_non_riapre(registry, tmp_path, monkeypatch):
    r, store, sources = seeded(registry, tmp_path, count=2)
    calls = []
    def extract(content, name):
        calls.append(name)
        return content.decode()
    for source in sources:
        work(store, source, extractor=extract)
    assert len(calls) == 2
    monkeypatch.setattr("pct.registro_letture.repository.versione_lettore", lambda reader: "nuova")
    for source in sources:
        work(store, source, extractor=extract)
    assert len(calls) == 2
    changed = sources[0]
    changed.path.write_bytes(b"Revisione nuova")
    changed.object = doc(changed.object.oggetto_id, b"Revisione nuova")
    r.registra_inventario(TENANT, CASE, [source.object for source in sources])
    for source in sources:
        work(store, source, extractor=extract)
    assert calls == ["0.pdf", "1.pdf", "0.pdf"]
    for source in sources:
        work(store, source, extractor=extract)
    assert calls == ["0.pdf", "1.pdf", "0.pdf"]
    assert len([item for item in r.letture(TENANT, CASE, lettore="ocr") if item.stato == "letto"]) == 3


@pytest.mark.parametrize("loss", ["registry_token", "queue_attempt", "revision", "physical"])
def test_ocr_perdita_prenotazione_non_scrive_cache_indice_o_ricevuta(registry, tmp_path, loss):
    r, store, (source,) = seeded(registry, tmp_path)
    def extract(content, name):
        if loss == "registry_token":
            with r.connection() as conn:
                conn.execute("UPDATE letture_lavori SET token='altro-worker' WHERE lettore='ocr'")
        elif loss == "queue_attempt":
            with store.conn:
                store.conn.execute("UPDATE ocr_jobs SET worker_id='altro-worker',attempts=attempts+1")
        elif loss == "revision":
            r.registra_inventario(TENANT, CASE, [doc(source.object.oggetto_id, b"nuovo")])
        else:
            source.path.write_bytes(b"file sostituito durante OCR")
        return "Testo vecchio"
    with pytest.raises(PrenotazionePersa):
        work(store, source, extractor=extract)
    assert not (tmp_path / "index.db").exists()
    assert r.letture(TENANT, CASE, lettore="ocr") == []
    assert r.letture(TENANT, CASE, lettore="motore_documenti") == []
    assert not source.marked


def test_impronta_fisica_discordante_non_arriva_al_motore(registry, tmp_path):
    r, store, (source,) = seeded(registry, tmp_path)
    source.path.write_bytes(b"altro contenuto")
    # File riscritto fuori dall'archivio con l'inventario corrente: errore di quel solo documento con il
    # suo motivo (stored_file_altered, art. 20 CAD), come per l'indice documentale; l'OCR non parte.
    work(store, source, extractor=lambda *args: pytest.fail("OCR su revisione estranea"))
    assert not (tmp_path / "index.db").exists()
    (lettura,) = r.letture(TENANT, CASE, lettore="ocr")
    assert lettura.stato == "errore" and lettura.esito["error_code"] == "stored_file_altered"
    assert "impronta" in lettura.esito["motivo"]


@pytest.mark.parametrize("warnings", [["text_truncated"], ["partial_extraction"]])
def test_testo_parziale_non_diventa_cache_o_successo(registry, tmp_path, monkeypatch, warnings):
    r, store, (source,) = seeded(registry, tmp_path)
    monkeypatch.setattr("pct.document_intelligence.extraction.extract_text_from_document",
                        lambda *a, **k: SimpleNamespace(ok=True, text="Primo frammento", warnings=warnings))
    work(store, source, extractor=extract_complete)
    assert not (tmp_path / "index.db").exists()
    assert not source.marked
    assert [item.stato for item in r.letture(TENANT, CASE, lettore="ocr")] == ["errore"]
    assert store.status_snapshot()["completati"] == 0


def test_errori_ritentati_solo_con_target_e_senza_affamare_il_successivo(registry, tmp_path):
    r, store, sources = seeded(registry, tmp_path, count=13)
    calls = []
    def extract(content, name):
        calls.append(name)
        raise ValueError("OCR indisponibile")
    for source in sources:
        work(store, source, extractor=extract)
    assert len(calls) == 13
    for source in sources:
        work(store, source, extractor=extract)
    assert len(calls) == 13
    r.prepara_recupero(TENANT, CASE, 1)
    def recovered(content, name):
        calls.append(name)
        if name != "12.pdf":
            raise ValueError("Guasto persistente")
        return "Testo disponibile"
    for source in sources:
        work(store, source, extractor=recovered)
    assert len(calls) == 26
    assert [item.oggetto_id for item in r.letture(TENANT, CASE, lettore="ocr") if item.stato == "letto"] == ["12"]
    for source in sources:
        work(store, source, extractor=recovered)
    assert len(calls) == 26


def test_ocr_nuovo_testo_riapre_solo_motore_negativo_preservando_successi(registry, tmp_path):
    r, store, sources = seeded(registry, tmp_path, count=2)
    for index, source in enumerate(sources):
        claim = r.prenota_lettura(TENANT, CASE, source.object, "motore_documenti").prenotazione
        with r.lettura_in_corso(claim):
            r.segna_letto(TENANT, CASE, source.object, "motore_documenti",
                          stato="non_leggibile" if index == 0 else "letto")
    before = next(row for row in r.letture(TENANT, CASE, lettore="motore_documenti")
                  if row.oggetto_id == "1").to_dict()
    work(store, sources[0])
    assert r.da_leggere(TENANT, CASE, "motore_documenti") == [sources[0].object]
    current = next(row for row in r.letture(TENANT, CASE, lettore="motore_documenti") if row.oggetto_id == "1")
    assert current.to_dict() == before
    claim = r.prenota_lettura(TENANT, CASE, sources[0].object, "motore_documenti")
    assert claim.prenotazione is not None
    assert r.esito_evento(TENANT, CASE)["stato"] == "pending"
