"""Scadenze dai PDF: la richiesta non apre file, i PDF si leggono una volta in sfondo."""

from __future__ import annotations

import hashlib
import sqlite3
import threading
import time
from collections import Counter
from io import BytesIO
from pathlib import Path

import pytest

from pct.document_crypto import encrypt_doc
from pct.fascicoli import TipoDocumento, TipoFascicolo
from pct.registro_letture.controller_modello import StatoPrenotazione
from tests.test_lex_module import _app_lex_sql
from tests.test_pdf_deadline_import import _pdf_with_deadline_and_link
from tests.test_react_shell import _fascicoli_repository
from web.services import pdf_deadline_import, scadenze_pdf_lettura
from web.services.registro_letture_runtime import aggiorna_inventario, registro_corrente

HEADERS = {"X-API-Key": "react-test-key"}
URL = "/api/v1/ui/scadenziario/pdf-scadenze/anteprima"


def _app(tmp_path):
    app = _app_lex_sql(tmp_path)
    app.config["API_KEY"] = "react-test-key"
    return app


def _pdf_pagine(testi):
    pytest.importorskip("reportlab")
    from reportlab.pdfgen import canvas

    buffer = BytesIO()
    documento = canvas.Canvas(buffer)
    for testo in testi:
        documento.drawString(72, 720, testo)
        documento.showPage()
    documento.save()
    return buffer.getvalue()


def _pdf_misto(tutte_immagini):
    import fitz
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    testo = "Documento sintetico leggibile senza riferimenti temporali e senza adempimenti."
    stream = BytesIO()
    documento = canvas.Canvas(stream)

    def immagine(frase):
        sorgente = fitz.open(stream=_pdf_pagine([frase]), filetype="pdf")
        try:
            png = sorgente[0].get_pixmap(matrix=fitz.Matrix(3, 3)).tobytes("png")
        finally:
            sorgente.close()
        documento.drawImage(ImageReader(BytesIO(png)), 0, 0, width=595, height=842)

    if tutte_immagini:
        immagine(testo)
    else:
        documento.drawString(72, 720, testo)
    documento.showPage()
    if not tutte_immagini:
        documento.showPage()  # pagina fisicamente bianca: nessuna lettura OCR necessaria
    immagine("Termine per deposito memoria: 10/06/2026.")
    if not tutte_immagini:
        documento.drawString(72, 760, "Copia del documento originale")
    documento.showPage()
    documento.save()
    return stream.getvalue()


def _attendi(client, fascicolo_id: str, secondi: float = 10.0) -> dict:
    fine = time.monotonic() + secondi
    while True:
        dati = client.get(URL, query_string={"fascicoloId": fascicolo_id}, headers=HEADERS).get_json()
        if not dati["summary"]["pending"] or time.monotonic() > fine:
            return dati
        time.sleep(0.2)


@pytest.mark.parametrize("cifrato", [False, True])
def test_anteprima_dal_registro_e_lettura_in_sfondo(tmp_path: Path, monkeypatch, cifrato):
    if cifrato:
        monkeypatch.setenv("PCT_DOC_KEY", "scadenze-pdf-chiave-sintetica")
    else:
        monkeypatch.delenv("PCT_DOC_KEY", raising=False)
    app = _app(tmp_path)
    fascicoli = _fascicoli_repository(app)
    fascicolo = fascicoli.nuovo("Prova PDF", TipoFascicolo.CIVILE, nome_cliente="Rossi Mario", numero_rg="12345", anno_rg=2026)
    contenuto = _pdf_with_deadline_and_link()
    primo = fascicoli.aggiungi_documento(fascicolo.id, "ordinanza.pdf", TipoDocumento.ORDINANZA, encrypt_doc(contenuto))
    secondo = fascicoli.aggiungi_documento(fascicolo.id, "ordinanza-collegata.pdf", TipoDocumento.ORDINANZA, encrypt_doc(contenuto))
    percorsi = {Path(fascicoli.percorso_documento_lettura(fascicolo.id, doc.id)) for doc in (primo, secondo)}

    letture: list[str] = []
    aperture: list[tuple[Path, str]] = []
    originale = pdf_deadline_import._candidates_from_document
    leggi_bytes = Path.read_bytes

    def conta_aperture(path):
        if path in percorsi:
            aperture.append((path, threading.current_thread().name))
        return leggi_bytes(path)

    def conta(**kwargs):
        letture.append(kwargs["documento"].id)
        return originale(**kwargs)

    monkeypatch.setattr(pdf_deadline_import, "_candidates_from_document", conta)
    monkeypatch.setattr(Path, "read_bytes", conta_aperture)
    with app.test_client() as client:
        prima = client.get(URL, query_string={"fascicoloId": fascicolo.id}, headers=HEADERS).get_json()
        assert prima["ok"] is True
        assert prima["summary"]["pending"] == 2 or prima["candidates"]

        dati = _attendi(client, fascicolo.id)
        assert dati["summary"]["pending"] == 0
        assert {c["due_date"] for c in dati["candidates"]} == {"2026-06-10", "2026-06-20"}
        assert Counter(letture) == {primo.id: 1, secondo.id: 1}
        assert len(aperture) == 2
        assert all(thread.startswith("scadenze-pdf-") for _path, thread in aperture)

        # Due polling non riaprono gli originali, neppure quando il registro
        # ha imparato l'impronta in chiaro del documento cifrato.
        with sqlite3.connect(app.config["REGISTRO_LETTURE_DB"]) as controllo:
            revisione = controllo.execute("PRAGMA data_version").fetchone()[0]
            for _ in range(2):
                client.get(URL, query_string={"fascicoloId": fascicolo.id}, headers=HEADERS)
            assert controllo.execute("PRAGMA data_version").fetchone()[0] == revisione
        assert len(letture) == len(aperture) == 2

        ids = [c["id"] for c in dati["candidates"]]
        esito = client.post(
            "/api/v1/ui/scadenziario/pdf-scadenze/importa",
            json={"selectedIds": ids, "fascicoloId": fascicolo.id},
            headers=HEADERS,
        ).get_json()
        assert esito["ok"] is True and esito["created"] == 2
        assert len(letture) == len(aperture) == 2

        dopo = client.get(URL, query_string={"fascicoloId": fascicolo.id}, headers=HEADERS).get_json()
        assert all(c["duplicate"] for c in dopo["candidates"])

        modificato = contenuto + b"\n% revisione sintetica del solo primo documento\n"
        with app.test_request_context("/__sostituzione-sintetica", method="POST"):
            fascicoli.sostituisci_documento(fascicolo.id, primo.id, "ordinanza.pdf", encrypt_doc(modificato))
            aggiorna_inventario(fascicoli.get(fascicolo.id), con_pec=False)
            percorsi.add(Path(fascicoli.percorso_documento_lettura(fascicolo.id, primo.id)))
        aggiornato = _attendi(client, fascicolo.id)
        assert aggiornato["summary"]["pending"] == 0
        assert Counter(letture) == {primo.id: 2, secondo.id: 1}
        assert len(aperture) == 3
        for _ in range(2):
            client.get(URL, query_string={"fascicoloId": fascicolo.id}, headers=HEADERS)
        assert len(letture) == len(aperture) == 3

    with app.test_request_context("/__verifica-registro"):
        registro = registro_corrente(sola_lettura=True)
        oggetti = {o.oggetto_id: o for o in registro.oggetti("single-studio", fascicolo.id)}
        assert oggetti[primo.id].sha256 == hashlib.sha256(modificato).hexdigest()
        assert oggetti[secondo.id].sha256 == hashlib.sha256(contenuto).hexdigest()
        assert oggetti[primo.id].sha256_archivio == fascicoli.get(fascicolo.id).documenti[0].hash_sha256
        ricevute = registro.letture("single-studio", fascicolo.id, lettore=scadenze_pdf_lettura.LETTORE)
        assert len(ricevute) == 3 and all(r.stato == "letto" for r in ricevute)
    assert not scadenze_pdf_lettura._IN_CORSO


def test_prenotazione_pdf_occupata_non_apre_il_documento(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("PCT_DOC_KEY", raising=False)
    app = _app(tmp_path)
    fascicoli = _fascicoli_repository(app)
    fascicolo = fascicoli.nuovo("Prova prenotazione PDF", TipoFascicolo.CIVILE)
    documento = fascicoli.aggiungi_documento(fascicolo.id, "ordinanza.pdf", TipoDocumento.ORDINANZA, _pdf_with_deadline_and_link())
    percorso = Path(fascicoli.percorso_documento_lettura(fascicolo.id, documento.id))
    aperture = []
    originale = Path.read_bytes

    def conta(path):
        if path == percorso:
            aperture.append(path)
        return originale(path)

    monkeypatch.setattr(Path, "read_bytes", conta)
    with app.test_request_context("/__scadenze-pdf"):
        registro = registro_corrente()
        aggiorna_inventario(fascicoli.get(fascicolo.id), con_pec=False)
        oggetto, = registro.oggetti("single-studio", fascicolo.id)
        prenotazione = registro.prenota_lettura("single-studio", fascicolo.id, oggetto, scadenze_pdf_lettura.LETTORE)
        assert prenotazione.stato == StatoPrenotazione.ACQUISITA
        assert scadenze_pdf_lettura.leggi_documento(
            registro, "single-studio", fascicolo, documento, percorso, oggetto,
        ) == 0
        assert aperture == []
        registro.rilascia_lettura(prenotazione.prenotazione)
        assert scadenze_pdf_lettura.leggi_documento(
            registro, "single-studio", fascicolo, documento, percorso, oggetto,
        ) == 2
        assert scadenze_pdf_lettura.leggi_documento(
            registro, "single-studio", fascicolo, documento, percorso, oggetto,
        ) == 0
        assert aperture == [percorso]


def test_worker_pdf_superato_non_pubblica_la_vecchia_fonte(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("PCT_DOC_KEY", "scadenze-pdf-concorrenza-sintetica")
    app = _app(tmp_path)
    fascicoli = _fascicoli_repository(app)
    fascicolo = fascicoli.nuovo("Prova sostituzione PDF", TipoFascicolo.CIVILE)
    contenuto = _pdf_with_deadline_and_link()
    documento = fascicoli.aggiungi_documento(fascicolo.id, "ordinanza.pdf", TipoDocumento.ORDINANZA, encrypt_doc(contenuto))
    with app.test_request_context("/__inventario-sintetico", method="POST"):
        aggiorna_inventario(fascicoli.get(fascicolo.id), con_pec=False)
    iniziata, prosegui = threading.Event(), threading.Event()
    originale = pdf_deadline_import._candidates_from_document
    letture = []

    def estrai(**kwargs):
        candidati = originale(**kwargs)
        letture.append(kwargs["documento"].id)
        if len(letture) == 1:
            iniziata.set()
            assert prosegui.wait(10), "La sostituzione sintetica non ha sbloccato il worker"
        return candidati

    monkeypatch.setattr(pdf_deadline_import, "_candidates_from_document", estrai)
    with app.test_client() as client:
        client.get(URL, query_string={"fascicoloId": fascicolo.id}, headers=HEADERS)
        try:
            assert iniziata.wait(10)
            # Un importatore nativo fuori dal contesto HTTP cambia il catalogo:
            # il vecchio worker deve rifiutare la pubblicazione anche prima che
            # l'evento abbia riallineato l'inventario nel registro.
            modificato = contenuto + b"\n% revisione durante l'estrazione\n"
            errori = []

            def sostituisci():
                try:
                    fascicoli.sostituisci_documento(fascicolo.id, documento.id, "ordinanza.pdf", encrypt_doc(modificato))
                except Exception as exc:
                    errori.append(exc)

            importatore = threading.Thread(target=sostituisci)
            importatore.start()
            importatore.join(10)
            assert not importatore.is_alive() and not errori
        finally:
            prosegui.set()
        fine = time.monotonic() + 10
        while scadenze_pdf_lettura._IN_CORSO and time.monotonic() < fine:
            time.sleep(0.02)
        assert not scadenze_pdf_lettura._IN_CORSO
        with app.test_request_context("/__verifica-registro"):
            registro = registro_corrente(sola_lettura=True)
            assert registro.letture("single-studio", fascicolo.id, lettore=scadenze_pdf_lettura.LETTORE) == []
        corrente = _attendi(client, fascicolo.id)
        assert corrente["summary"]["pending"] == 0
        assert len(letture) == 2
        with app.test_request_context("/__verifica-registro"):
            registro = registro_corrente(sola_lettura=True)
            ricevuta, = registro.letture("single-studio", fascicolo.id, lettore=scadenze_pdf_lettura.LETTORE)
            assert ricevuta.sha256 == hashlib.sha256(modificato).hexdigest()
            assert ricevuta.stato == "letto"
        client.get(URL, query_string={"fascicoloId": fascicolo.id}, headers=HEADERS)
        assert len(letture) == 2


@pytest.mark.parametrize("guasto", ["chiave", "pdf_corrotto", "file_mancante"])
def test_errore_pdf_resta_distinto_da_esito_vuoto_e_non_si_rilegge(tmp_path: Path, monkeypatch, guasto):
    monkeypatch.setenv("PCT_DOC_KEY", "scadenze-chiave-originale-sintetica")
    app = _app(tmp_path)
    fascicoli = _fascicoli_repository(app)
    fascicolo = fascicoli.nuovo("Prova PDF non decifrabile", TipoFascicolo.CIVILE)
    contenuto = b"%PDF-1.7\nPDF sintetico danneggiato\n%%EOF" if guasto == "pdf_corrotto" else _pdf_with_deadline_and_link()
    documento = fascicoli.aggiungi_documento(fascicolo.id, "ordinanza.pdf", TipoDocumento.ORDINANZA, encrypt_doc(contenuto))
    if guasto == "chiave":
        monkeypatch.setenv("PCT_DOC_KEY", "scadenze-chiave-diversa-sintetica")
    elif guasto == "file_mancante":
        Path(fascicoli.percorso_documento_lettura(fascicolo.id, documento.id)).unlink()
    with app.test_client() as client:
        dati = _attendi(client, fascicolo.id)
        assert dati["summary"]["pending"] == 0
        assert dati["summary"]["scannedDocuments"] == 0
        assert dati["summary"]["skippedDocuments"] == 1
        assert dati["candidates"] == []
        assert any("recupero mirato" in messaggio for messaggio in dati["warnings"])
        with sqlite3.connect(app.config["REGISTRO_LETTURE_DB"]) as controllo:
            revisione = controllo.execute("PRAGMA data_version").fetchone()[0]
            for _ in range(2):
                successiva = client.get(URL, query_string={"fascicoloId": fascicolo.id}, headers=HEADERS).get_json()
                assert successiva["summary"]["scanning"] is False
            assert controllo.execute("PRAGMA data_version").fetchone()[0] == revisione
    with app.test_request_context("/__verifica-registro"):
        ricevuta, = registro_corrente(sola_lettura=True).letture("single-studio", fascicolo.id, lettore=scadenze_pdf_lettura.LETTORE)
        assert ricevuta.stato == "errore"


@pytest.mark.parametrize("con_scadenza", [False, True])
def test_worker_legge_tutte_le_pagine_e_distingue_pdf_senza_date(tmp_path: Path, monkeypatch, con_scadenza):
    monkeypatch.delenv("PCT_DOC_KEY", raising=False)
    app = _app(tmp_path)
    fascicoli = _fascicoli_repository(app)
    fascicolo = fascicoli.nuovo("Prova nove pagine PDF", TipoFascicolo.CIVILE)
    pagine = ["Documento sintetico leggibile senza riferimenti temporali." for _ in range(9)]
    if con_scadenza:
        pagine[-1] = "Termine per deposito memoria: 10/06/2026."
    fascicoli.aggiungi_documento(fascicolo.id, "ordinanza.pdf", TipoDocumento.ORDINANZA, _pdf_pagine(pagine))
    with app.test_client() as client:
        dati = _attendi(client, fascicolo.id)
        assert dati["summary"]["pending"] == dati["summary"]["skippedDocuments"] == 0
        assert dati["summary"]["scannedDocuments"] == 1
        if con_scadenza:
            proposta, = dati["candidates"]
            assert proposta["page"] == 9 and proposta["due_date"] == "2026-06-10"
        else:
            assert dati["candidates"] == []
    with app.test_request_context("/__verifica-registro"):
        ricevuta, = registro_corrente(sola_lettura=True).letture("single-studio", fascicolo.id, lettore=scadenze_pdf_lettura.LETTORE)
        assert ricevuta.stato == "letto"


def test_recupero_pdf_esplicito_legge_solo_la_fonte_negativa(tmp_path: Path, monkeypatch):
    from pct.registro_letture.recuperi import richiedi_fonte

    monkeypatch.setenv("PCT_DOC_KEY", "scadenze-recupero-chiave-originale")
    app = _app(tmp_path)
    fascicoli = _fascicoli_repository(app)
    fascicolo = fascicoli.nuovo("Prova recupero mirato PDF", TipoFascicolo.CIVILE)
    contenuto = _pdf_with_deadline_and_link()
    negativo = fascicoli.aggiungi_documento(fascicolo.id, "da-recuperare.pdf", TipoDocumento.ORDINANZA, encrypt_doc(contenuto))
    positivo = fascicoli.aggiungi_documento(fascicolo.id, "gia-letto.pdf", TipoDocumento.ORDINANZA, contenuto)
    percorsi = {doc.id: Path(fascicoli.percorso_documento_lettura(fascicolo.id, doc.id)) for doc in (negativo, positivo)}
    aperture = Counter()
    originale = Path.read_bytes

    def conta(path):
        if path in percorsi.values():
            aperture[path] += 1
        return originale(path)

    monkeypatch.setattr(Path, "read_bytes", conta)
    monkeypatch.setenv("PCT_DOC_KEY", "scadenze-recupero-chiave-errata")
    with app.test_client() as client:
        prima = _attendi(client, fascicolo.id)
        assert prima["summary"]["pending"] == 0
        assert prima["summary"]["skippedDocuments"] == prima["summary"]["scannedDocuments"] == 1
        assert aperture == Counter({path: 1 for path in percorsi.values()})
        monkeypatch.setenv("PCT_DOC_KEY", "scadenze-recupero-chiave-originale")
        with app.test_request_context("/__recupero-sintetico", method="POST"):
            registro = registro_corrente()
            oggetti = {o.oggetto_id: o for o in registro.oggetti("single-studio", fascicolo.id)}
            assert richiedi_fonte(registro, "single-studio", fascicolo.id, oggetti[negativo.id], scadenze_pdf_lettura.LETTORE) == 1
            assert richiedi_fonte(registro, "single-studio", fascicolo.id, oggetti[positivo.id], scadenze_pdf_lettura.LETTORE) == 0
        dopo = _attendi(client, fascicolo.id)
        assert dopo["summary"]["pending"] == dopo["summary"]["skippedDocuments"] == 0
        assert dopo["summary"]["scannedDocuments"] == 2
        assert aperture == Counter({percorsi[negativo.id]: 2, percorsi[positivo.id]: 1})
        for _ in range(2):
            client.get(URL, query_string={"fascicoloId": fascicolo.id}, headers=HEADERS)
        assert aperture == Counter({percorsi[negativo.id]: 2, percorsi[positivo.id]: 1})


def test_errore_storico_pdf_richiede_recupero_esplicito_e_non_rilegge_il_positivo(tmp_path: Path, monkeypatch):
    from pct.registro_letture.recuperi import richiedi_fonte

    monkeypatch.delenv("PCT_DOC_KEY", raising=False)
    app = _app(tmp_path)
    fascicoli = _fascicoli_repository(app)
    fascicolo = fascicoli.nuovo("Prova errore PDF storico", TipoFascicolo.CIVILE)
    negativo = fascicoli.aggiungi_documento(fascicolo.id, "errore-storico.pdf", TipoDocumento.ORDINANZA, _pdf_with_deadline_and_link())
    positivo = fascicoli.aggiungi_documento(
        fascicolo.id, "gia-letto.pdf", TipoDocumento.ORDINANZA,
        _pdf_pagine(["Documento sintetico leggibile senza riferimenti temporali."]),
    )
    percorsi = {doc.id: Path(fascicoli.percorso_documento_lettura(fascicolo.id, doc.id)) for doc in (negativo, positivo)}
    with app.test_request_context("/__ricevuta-storica-sintetica", method="POST"):
        registro = registro_corrente()
        aggiorna_inventario(fascicoli.get(fascicolo.id), con_pec=False)
        oggetti = {o.oggetto_id: o for o in registro.oggetti("single-studio", fascicolo.id)}
        registro.segna_letto(
            "single-studio", fascicolo.id, oggetti[negativo.id], scadenze_pdf_lettura.LETTORE,
            versione="scadenze-pdf.v1", esito={"candidati": [], "errore": "documento non leggibile"},
        )
        assert scadenze_pdf_lettura.leggi_documento(
            registro, "single-studio", fascicolo, positivo, percorsi[positivo.id], oggetti[positivo.id],
        ) == 0

    aperture = []
    originale = Path.read_bytes

    def conta(path):
        if path in percorsi.values():
            aperture.append(path)
        return originale(path)

    monkeypatch.setattr(Path, "read_bytes", conta)
    with app.test_client() as client:
        with sqlite3.connect(app.config["REGISTRO_LETTURE_DB"]) as controllo:
            revisione = controllo.execute("PRAGMA data_version").fetchone()[0]
            for _ in range(2):
                dati = client.get(URL, query_string={"fascicoloId": fascicolo.id}, headers=HEADERS).get_json()
                assert dati["summary"]["pending"] == 0
                assert dati["summary"]["skippedDocuments"] == dati["summary"]["scannedDocuments"] == 1
                assert dati["candidates"] == []
                assert any("recupero mirato" in warning for warning in dati["warnings"])
            assert controllo.execute("PRAGMA data_version").fetchone()[0] == revisione
        assert aperture == []

        with app.test_request_context("/__recupero-storico-sintetico", method="POST"):
            registro = registro_corrente()
            oggetti = {o.oggetto_id: o for o in registro.oggetti("single-studio", fascicolo.id)}
            assert richiedi_fonte(registro, "single-studio", fascicolo.id, oggetti[negativo.id], scadenze_pdf_lettura.LETTORE) == 1
            assert richiedi_fonte(registro, "single-studio", fascicolo.id, oggetti[positivo.id], scadenze_pdf_lettura.LETTORE) == 0
        recuperato = _attendi(client, fascicolo.id)
        assert recuperato["summary"]["pending"] == recuperato["summary"]["skippedDocuments"] == 0
        assert recuperato["summary"]["scannedDocuments"] == 2
        assert {c["due_date"] for c in recuperato["candidates"]} == {"2026-06-10", "2026-06-20"}
        assert aperture == [percorsi[negativo.id]]
        with sqlite3.connect(app.config["REGISTRO_LETTURE_DB"]) as controllo:
            revisione = controllo.execute("PRAGMA data_version").fetchone()[0]
            for _ in range(2):
                client.get(URL, query_string={"fascicoloId": fascicolo.id}, headers=HEADERS)
            assert controllo.execute("PRAGMA data_version").fetchone()[0] == revisione
        assert aperture == [percorsi[negativo.id]]


@pytest.mark.parametrize("tutte_immagini", [False, True])
def test_pdf_misto_completa_ocr_ultima_pagina_con_limite_di_una_pagina(tmp_path: Path, monkeypatch, tutte_immagini):
    """PDF, rasterizzazione, parser e OCR reali; il backend legacy espone il cap storico."""
    import shutil
    from pypdf import PdfReader
    from pct.document_intelligence import extraction

    assert shutil.which("tesseract"), "Questo collaudo nativo richiede il binario Tesseract"
    monkeypatch.delenv("PCT_DOC_KEY", raising=False)
    monkeypatch.setenv("IUSENTRA_DOCUMENT_AI_OCR_MAX_PAGES", "1")
    monkeypatch.setenv("IUSENTRA_DOCUMENT_AI_OCR_LANG", "eng")
    # È un adattatore reale del prodotto: nessun testo OCR viene simulato.
    monkeypatch.setattr(pdf_deadline_import, "extract_text_from_document", lambda content, *_args: extraction._extract_pdf(content))
    chiamate_ocr = []
    ocr = extraction._extract_scanned_pdf_with_ocr

    def conta_ocr(content, **kwargs):
        chiamate_ocr.append(len(PdfReader(BytesIO(content)).pages))
        return ocr(content, **kwargs)

    monkeypatch.setattr(extraction, "_extract_scanned_pdf_with_ocr", conta_ocr)
    app = _app(tmp_path)
    fascicoli = _fascicoli_repository(app)
    fascicolo = fascicoli.nuovo("Prova PDF misto con scansione", TipoFascicolo.CIVILE)
    documento = fascicoli.aggiungi_documento(fascicolo.id, "ordinanza.pdf", TipoDocumento.ORDINANZA, _pdf_misto(tutte_immagini))
    percorso = Path(fascicoli.percorso_documento_lettura(fascicolo.id, documento.id))
    aperture = []
    originale = Path.read_bytes

    def conta(path):
        if path == percorso:
            aperture.append(path)
        return originale(path)

    monkeypatch.setattr(Path, "read_bytes", conta)
    with app.test_client() as client:
        dati = _attendi(client, fascicolo.id, secondi=35)
        assert dati["summary"]["pending"] == dati["summary"]["skippedDocuments"] == 0
        proposta, = dati["candidates"]
        assert proposta["due_date"] == "2026-06-10"
        assert proposta["page"] == (2 if tutte_immagini else 3)
        assert chiamate_ocr == ([1, 1] if tutte_immagini else [1])
        for _ in range(2):
            client.get(URL, query_string={"fascicoloId": fascicolo.id}, headers=HEADERS)
        assert aperture == [percorso]
        assert chiamate_ocr == ([1, 1] if tutte_immagini else [1])


def test_worker_pdf_non_cambia_backend_dopo_la_prenotazione(tmp_path: Path, monkeypatch, caplog):
    app = _app(tmp_path)
    fascicoli = _fascicoli_repository(app)
    fascicolo = fascicoli.nuovo("Prova backend PDF", TipoFascicolo.CIVILE)
    fascicoli.aggiungi_documento(fascicolo.id, "ordinanza.pdf", TipoDocumento.ORDINANZA, _pdf_with_deadline_and_link())
    avvii = []

    class ThreadRinviato:
        def __init__(self, *, target, **_kwargs):
            self.target = target

        def start(self):
            avvii.append(self.target)

    monkeypatch.setattr(scadenze_pdf_lettura.threading, "Thread", ThreadRinviato)
    with app.test_request_context("/__avvio-sintetico"):
        assert scadenze_pdf_lettura._avvia_in_sfondo([fascicolo.id])
    diverso = tmp_path / "backend-diverso" / "registro.db"
    app.config["REGISTRO_LETTURE_DB"] = str(diverso)
    avvio, = avvii
    avvio()
    assert not diverso.exists()
    assert not scadenze_pdf_lettura._IN_CORSO
    assert "backend delle scadenze cambiato" in caplog.text
