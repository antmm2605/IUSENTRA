"""Lex consulta metadati immutabili degli invii senza dedurre consegne certificate."""
from flask import Flask
import pytest

from lex.retrieval import originali_notificati as originals


def _row():
    return {"fascicoloId":"F1","snapshotPlanId":"p1","snapshotAttachmentId":"a1",
            "sha256":"a"*64,"filename":"ricorso.pdf","displayName":"ricorso (originale notificato).pdf",
            "notificationId":"n1","sourceDocumentId":"doc1",
            "evidenceType":"local_signer_smtp_ack","deliveryCertified":False,
            "downloadPath":"/api/v1/ui/notifiche-legali/originali-notificati/p1/a1?fascicolo_id=F1",
            "accompanyingPdfPath":"/api/v1/ui/notifiche-legali/originali-notificati/p1/a1/scheda.pdf?fascicolo_id=F1",
            "sent":[{"sentAt":"2026-12-08T10:00:00+01:00","recipientPec":"ente@pec.test",
                     "recipientName":"Ente","fiscalId":"12345678901","senderPec":"studio@pec.test",
                     "messageId":"<real@pec.test>"}]}


def test_riferimenti_originale_e_prova_di_consegna_restantano_distinti():
    item=originals._item("F1","studio",_row())
    assert item.source_type=="documento_originale_notificato"
    assert item.metadata["sha256"]=="a"*64
    assert item.metadata["file_reads"]==0 and item.metadata["delivery_certified"] is False
    assert item.metadata["shared_catalog_eligible"] is False
    for text in ("ricorso","<real@pec.test>","ente@pec.test","12345678901","2026-12-08T10:00:00+01:00"):
        assert text in item.content or text in item.title


def test_originale_di_altro_fascicolo_non_produce_evidenza():
    with pytest.raises(ValueError):
        originals._item("other","studio",_row())


def test_consultazione_paginata_dichiara_che_esistono_altri_invii(monkeypatch):
    from web.services import local_pec_snapshot_http, document_intelligence_runtime
    monkeypatch.setattr(local_pec_snapshot_http,"lista_originali_fascicolo",
                        lambda fid,**kw: {"items":[_row()],"hasMore":True,"nextOffset":25})
    monkeypatch.setattr(document_intelligence_runtime,"document_ai_tenant_id",lambda:"studio")
    with Flask(__name__).test_request_context():
        items=originals.search_sent_originals("F1","quali notifiche")
    assert len(items)==2
    assert items[1].metadata["has_more"] and items[1].metadata["next_offset"]==25
    assert "non dedurre l'assenza" in items[1].content


def test_errore_dell_archivio_non_diventa_notifica_da_eseguire(monkeypatch):
    from web.services import local_pec_snapshot_http
    def failed(*args,**kwargs):
        raise RuntimeError("sql unavailable")
    monkeypatch.setattr(local_pec_snapshot_http,"lista_originali_fascicolo",failed)
    with Flask(__name__).test_request_context():
        [item]=originals.search_sent_originals("F1","notifica")
    assert item.metadata["status"]=="unavailable"
    assert "non attesta" in item.content
    assert "sql unavailable" not in item.content


def test_permesso_negato_non_rivela_riferimenti(monkeypatch):
    from web.services import local_pec_snapshot_http
    def denied(*args,**kwargs):
        raise PermissionError("private")
    monkeypatch.setattr(local_pec_snapshot_http,"lista_originali_fascicolo",denied)
    with Flask(__name__).test_request_context():
        assert originals.search_sent_originals("F1","notifica")==[]



def test_scheda_pdf_usa_il_link_nativo_senza_creare_una_seconda_prova(monkeypatch):
    from web.services import local_pec_snapshot_http, document_intelligence_runtime
    monkeypatch.setattr(local_pec_snapshot_http, "lista_originali_fascicolo",
                        lambda fid, **kw: {"items": [_row()], "hasMore": False, "nextOffset": 1})
    monkeypatch.setattr(document_intelligence_runtime, "document_ai_tenant_id", lambda: "studio")
    with Flask(__name__).test_request_context():
        [item] = originals.search_sent_originals("F1", "esporta la scheda dell'invio")
    assert item.source_type == "documento_scheda_invio"
    assert item.metadata["href"] == _row()["accompanyingPdfPath"]
    assert item.metadata["original_href"] == _row()["downloadPath"]
    assert item.metadata["document_kind"] == "submission_metadata_sheet"
    assert item.metadata["delivery_certified"] is False and item.metadata["file_reads"] == 0
    assert item.metadata["shared_catalog_eligible"] is False
    assert "documento separato" in item.content


@pytest.mark.parametrize("path", [
    "https://other.test/scheda.pdf",
    "/api/v1/ui/notifiche-legali/originali-notificati/p1/a1/scheda.pdf?fascicolo_id=F2",
])
def test_link_scheda_non_puo_uscire_dal_fascicolo(path):
    row = _row()
    row["accompanyingPdfPath"] = path
    with pytest.raises(ValueError):
        originals._item("F1", "studio", row, accompanying_sheet=True)
