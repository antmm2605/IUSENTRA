"""Indice documentale: una fonte non allineata non ferma la rilettura degli altri documenti.

Collaudo del 20/12/2026 sul fascicolo 9B9DF2A1: «Riprova errori» falliva con ``FonteSuperata`` non gestita.
Due cause distinte, entrambe a monte del controller:

* inventario storico con l'impronta del file conservato scritta anche come impronta del contenuto (12.153
  documenti su 12.528): per un file cifrato il contenuto decifrato ha un'altra impronta, e la lettura si
  fermava con «Il contenuto letto non coincide con la fonte corrente.» invece di imparare l'impronta in chiaro;
* file conservato alterato sul disco senza passare dall'archivio (18 file .eml/.xml/.txt riscritti il
  09/11/2026): «Il file originale è cambiato prima della lettura.» fermava tutto il giro, mentre è un
  errore di integrità di quel solo documento (art. 20 CAD), da registrare con il suo motivo.
"""
from dataclasses import replace
import hashlib

import pytest

from pct.registro_letture.controller_modello import FonteSuperata, PrenotazionePersa
from pct.document_intelligence.reading_controller import DocumentReadingController
from tests.test_document_ai_controller41 import indexed, run, source  # noqa: F401
from tests.test_registro_letture_controller41 import CASE, TENANT, registry  # noqa: F401

READER = "indice_documentale"


def _lavori(r):
    with r.connection() as conn:
        rows = conn.execute("SELECT oggetto_id,stato,sha256 FROM letture_lavori WHERE tenant_id=? AND fascicolo_id=? "
                            "AND lettore=?", (TENANT, CASE, READER)).fetchall()
    return {row["oggetto_id"]: (row["stato"], row["sha256"]) for row in rows}


def test_impronta_archivio_usata_come_contenuto_si_riallinea_alla_prima_lettura(indexed, tmp_path):
    r, _, _, service = indexed
    obj, item = source(tmp_path, encrypted=True)
    # Inventario storico: l'impronta del file cifrato è scritta anche nel campo del contenuto in chiaro.
    r.registra_inventario(TENANT, CASE, [replace(obj, sha256=obj.sha256_archivio)])
    r.segna_letto(TENANT, CASE, r.oggetto(TENANT, CASE, "documento", "d1"), READER, stato="errore",
                  esito={"motivo": "Lettura precedente non completata.", "error_code": "source_processing_failed"})
    assert r.richiedi_recupero_lettore(TENANT, CASE, READER)["richiesti"] == 1

    result = run(service, [item], retry_errors=True)

    chiaro = hashlib.sha256(b"Contenuto sintetico del documento.").hexdigest()
    corrente = r.oggetto(TENANT, CASE, "documento", "d1")
    assert result.summary.ready == 1 and result.summary.errors == 0
    assert (corrente.sha256, corrente.sha256_archivio) == (chiaro, obj.sha256_archivio)
    letture = {item.sha256: item.stato for item in r.letture(TENANT, CASE, lettore=READER)}
    assert letture[chiaro] == "letto"
    assert _lavori(r)["d1"] == ("completed", chiaro)


def test_file_conservato_alterato_resta_errore_con_il_motivo_e_gli_altri_si_leggono(indexed, tmp_path):
    r, _, _, service = indexed
    one, first = source(tmp_path)
    two, second = source(tmp_path, "d2", b"Secondo documento integro.")
    r.registra_inventario(TENANT, CASE, [one, two])
    # Il file viene riscritto sul disco senza passare dall'archivio: l'impronta registrata non cambia.
    first.content_path.write_bytes(b"Bytes alterati fuori dall'archivio del fascicolo.")

    result = run(service, [first, second])

    assert result.summary.ready == 1 and result.summary.errors == 1
    letture = {item.oggetto_id: item for item in r.letture(TENANT, CASE, lettore=READER)}
    assert letture["d2"].stato == "letto"
    assert letture["d1"].stato == "errore"
    assert letture["d1"].esito["error_code"] == "stored_file_altered"
    assert "impronta" in letture["d1"].esito["motivo"]
    # L'impronta registrata al caricamento resta quella: è la prova che il file non è più l'originale.
    assert r.oggetto(TENANT, CASE, "documento", "d1").sha256_archivio == one.sha256_archivio
    assert _lavori(r)["d1"][0] == "failed"
    # Il motivo arriva all'avvocato in italiano, senza eccezioni del motore.
    from pct.document_intelligence.motivi_lettura import motivo_per_avvocato
    assert "copia di sicurezza" in motivo_per_avvocato("stored_file_altered", letture["d1"].esito["motivo"])


def test_file_alterato_non_si_ritenta_ogni_notte(indexed, tmp_path):
    from pct.registro_letture.recuperi import lettura_interrotta

    r, _, _, service = indexed
    one, first = source(tmp_path)
    r.registra_inventario(TENANT, CASE, [one])
    first.content_path.write_bytes(b"Bytes alterati.")
    run(service, [first])
    assert not lettura_interrotta(r.letture(TENANT, CASE, lettore=READER)[0].esito)


def test_documento_sostituito_durante_la_lettura_non_ferma_il_giro(indexed, tmp_path):
    r, _, _, service = indexed
    one, first = source(tmp_path)
    two, second = source(tmp_path, "d2", b"Secondo documento integro.")
    r.registra_inventario(TENANT, CASE, [one, two])

    def validate_current(obj):
        if obj.oggetto_id == "d1":
            raise FonteSuperata("Documento sostituito durante l'indicizzazione.")

    service._reading_controller_factory = lambda tenant, fid, sources: DocumentReadingController(
        r, tenant, fid, r.oggetti(tenant, fid), validate_current)

    result = run(service, [first, second])

    # Nessuna ricevuta negativa sulla revisione superata; il secondo documento è letto.
    letture = {item.oggetto_id: item.stato for item in r.letture(TENANT, CASE, lettore=READER)}
    assert letture == {"d2": "letto"}
    assert result.summary.ready == 1 and result.summary.errors == 0 and result.summary.indexing == 1
    assert first.metadata.get("_controller_superata") is True
    # La prenotazione è rilasciata: il documento riallineato si rilegge al giro successivo.
    assert _lavori(r)["d1"][0] == "pending"


def test_documento_sostituito_dentro_un_evento_non_ferma_gli_altri_documenti(indexed, tmp_path):
    """Anche nel lavoro in sfondo si salta la sola fonte cambiata: l'evento resta del lavoratore e prosegue."""
    r, _, _, service = indexed
    one, first = source(tmp_path)
    two, second = source(tmp_path, "d2", b"Secondo documento integro.")
    r.registra_inventario(TENANT, CASE, [one, two])
    r.accoda_evento(TENANT, CASE)
    evento = r.reclama_evento(TENANT, CASE, "worker-sintetico")

    def validate_current(obj):
        if obj.oggetto_id == "d1":
            raise FonteSuperata("Documento sostituito durante l'indicizzazione.")

    service._reading_controller_factory = lambda tenant, fid, sources: DocumentReadingController(
        r, tenant, fid, r.oggetti(tenant, fid), validate_current)
    with r.evento_in_corso(TENANT, CASE, "worker-sintetico", int(evento["generation"])):
        result = run(service, [first, second])
    letture = {item.oggetto_id: item.stato for item in r.letture(TENANT, CASE, lettore=READER)}
    assert letture == {"d2": "letto"} and result.summary.indexing == 1
    assert first.metadata.get("_controller_superata") is True
    assert _lavori(r)["d1"][0] == "pending"
    # L'evento è ancora del lavoratore: si conclude normalmente, niente prenotazione appesa.
    r.concludi_evento(TENANT, CASE, "worker-sintetico", int(evento["generation"]))


def test_evento_perso_dentro_il_giro_resta_prenotazione_persa(indexed, tmp_path):
    """La prenotazione del fascicolo passata a un altro lavoratore ferma il giro: non è un guasto del documento."""
    r, _, _, service = indexed
    one, first = source(tmp_path)
    r.registra_inventario(TENANT, CASE, [one])
    r.accoda_evento(TENANT, CASE)
    evento = r.reclama_evento(TENANT, CASE, "worker-sintetico")
    with r.evento_in_corso(TENANT, CASE, "worker-sintetico", int(evento["generation"]) + 7):
        with pytest.raises(PrenotazionePersa):
            run(service, [first])
    assert r.letture(TENANT, CASE, lettore=READER) == []


def test_riepilogo_in_italiano_e_inventario_riallineato_per_le_fonti_superate(monkeypatch):
    from types import SimpleNamespace
    import web.services.registro_letture_runtime as registro_runtime
    from web.services.document_intelligence_runtime import _riallinea_fonti_superate

    riallineati = []
    monkeypatch.setattr(registro_runtime, "documento_aggiornato", lambda fid, *a, **k: riallineati.append(fid))
    fonti = [SimpleNamespace(filename="Ricorso.pdf", metadata={"_controller_superata": True}),
             SimpleNamespace(filename="Procura.pdf", metadata={})]
    payload = {"warnings": ["avviso precedente"]}

    _riallinea_fonti_superate("F1", fonti, payload)

    assert riallineati == ["F1"] and payload["fonti_riallineate"] == 1
    assert payload["warnings"][0].startswith("Ricorso.pdf è cambiato durante la lettura: l'inventario è stato riallineato")
    assert payload["warnings"][1] == "avviso precedente"
    invariato = {"warnings": []}
    _riallinea_fonti_superate("F1", fonti[1:], invariato)
    assert riallineati == ["F1"] and invariato == {"warnings": []}
