"""Catena intera: un fascicolo con un documento per ciascun guasto e due sani attraversa tutti i lettori.

Richiesta dell'avvocato del 20/12/2026: nessun documento difettoso deve più far fallire la rilettura del
fascicolo. Qui girano i percorsi veri, con l'archivio dei fascicoli, il registro delle letture e l'indice
documentale SQL di uno studio sintetico:

* la coda degli eventi dello scheduler (``avvia_lettura_in_background``): indice documentale, motore dei
  documenti, catalogo e consegne;
* «Riprova errori» (``build_lex_indexing_summary_payload(process=True, retry_errors=True)``);
* la lettura automatica dello scheduler (``lettura_automatica_corrente``).

Si verifica che i due documenti sani siano letti da ogni lettore, che ogni guasto abbia il suo codice e un
motivo in italiano, che nessuna eccezione esca, che nessuna prenotazione resti appesa e che l'evento del
fascicolo non resti «in lavoro». Base: art. 3 D.M. 44/2011 e art. 20 CAD. Dati sintetici.
"""
from __future__ import annotations

import hashlib
import threading
from pathlib import Path

import pytest

from pct.fascicoli import TipoDocumento
from tests import guasti_lettura_fixtures as fabbrica
from tests.test_archivio_letture_runtime import _app, _seed

INDICE, MOTORE = "indice_documentale", "motore_documenti"

# nome del file -> (contenuto, codici ammessi nella ricevuta dell'indice; None = può anche risultare letto)
DOCUMENTI_GUASTI = {
    "permessi.pdf": (fabbrica.pdf_testo(["Atto con permessi sbagliati sul disco del server."]), {"source_access_denied"}),
    "assente.pdf": (fabbrica.pdf_testo(["Atto il cui file non si trova piu' nell'archivio."]), {"source_unavailable"}),
    "alterato.pdf": (fabbrica.pdf_testo(["Atto riscritto fuori dall'archivio del fascicolo."]), {"stored_file_altered"}),
    "cifrato-danneggiato.pdf": (fabbrica.pdf_testo(["Atto il cui cifrato e' danneggiato."]), {"encrypted_document_damaged"}),
    # La chiave dei documenti mancante è un guasto di sistema che ferma il giro (revisione del 20/12/2026):
    # tests/test_guasti_sistema_e_riavvii.py::test_indice_chiave_mancante_ferma_il_giro_senza_ricevute_negative.
    "troncato.pdf": (fabbrica.pdf_troncato(), {"pdf_inspector_failed", "pdf_extraction_failed"}),
    "protetto.pdf": (fabbrica.pdf_con_password(), {"pdf_inspector_failed", "pdf_extraction_failed", "pdf_password_protected"}),
    "scansione.png": (fabbrica.immagine_valida(), {"image_ocr_failed"}),
    "busta-rotta.pdf.p7m": (fabbrica.p7m_malformato(), {"pdf_payload_unavailable", "invalid_cms"}),
    "estrattore.txt": (b"Documento che fa cadere l'estrattore con un errore imprevisto.", {"source_processing_failed"}),
    "lento.txt": (b"Documento la cui estrazione supera il tempo massimo.", {"reading_timeout"}),
    "enorme.txt": (b"Riga di un documento oltre il limite di lettura.\n" * 6000, {"file_too_large"}),
    "foto-rotta.png": (fabbrica.immagine_non_decodificabile(), None),
    "messaggio-rotto.eml": (fabbrica.eml_malformato(), None),
    "messaggio-rotto.msg": (fabbrica.msg_malformato(), None),
    "firma-non-valida.pdf.p7m": (fabbrica.p7m_annidato_firma_non_valida(), None),
}
LIMITE_BYTE = 200 * 1024


@pytest.fixture
def studio(tmp_path, monkeypatch):
    """Studio sintetico: due documenti sani, un documento per guasto e uno che fa cadere il solo catalogo."""
    from tests.test_catena_notturna_fascicolo_completo import _ai_sintetica
    from web.services import archivio_letture_runtime as runtime

    _ai_sintetica(monkeypatch)
    monkeypatch.setenv("PCT_SEMAFORO_DB", str(tmp_path / "semaforo_motori.sqlite"))
    monkeypatch.delenv("PCT_DOC_KEY", raising=False)
    app = _app(tmp_path)
    app.config["DOCUMENT_AI_MAX_UPLOAD_BYTES"] = LIMITE_BYTE
    fid, decreto, relata = _seed(app)
    identificativi: dict[str, str] = {}
    percorsi: dict[str, Path] = {}
    with app.app_context():
        archivio = app.extensions["core_runtime"]["get_fascicoli"]()
        for nome, (contenuto, _codici) in DOCUMENTI_GUASTI.items():
            documento = archivio.aggiungi_documento(fid, nome_file=nome, tipo=TipoDocumento.ALTRO, contenuto=contenuto)
            identificativi[nome] = documento.id
            percorsi[nome] = Path(archivio.percorso_documento_lettura(fid, documento.id))
        catalogo = archivio.aggiungi_documento(
            fid, nome_file="solo-catalogo.pdf", tipo=TipoDocumento.ALTRO,
            contenuto=fabbrica.pdf_testo(["Nota di deposito del 10/11/2026 nel procedimento R.G. 777/2026."]))
    _inietta_guasti(monkeypatch, percorsi)
    monkeypatch.setattr("web.services.discordanze_letture_runtime.verifica_discordanze_fascicolo", lambda *a, **k: {})
    monkeypatch.setattr(runtime, "OGGETTI_PER_GIRO", 50)
    return {"app": app, "fid": fid, "sani": [decreto, relata], "guasti": identificativi, "percorsi": percorsi,
            "catalogo": catalogo.id}


def _inietta_guasti(monkeypatch, percorsi):
    import pct.document_crypto as cifratura
    import pct.document_intelligence.catalog_pipeline as catalogo
    import pct.document_intelligence.extraction as estrazione
    import pct.document_intelligence.service as servizio
    import web.services.document_crypto as cifratura_web
    from cryptography.exceptions import InvalidTag

    percorsi["assente.pdf"].unlink()
    percorsi["alterato.pdf"].write_bytes(b"Byte riscritti fuori dall'archivio del fascicolo.")
    negato = percorsi["permessi.pdf"]
    leggi = Path.read_bytes

    def leggi_con_permessi(percorso):
        if percorso == negato:
            raise PermissionError(13, "Permission denied", str(percorso))
        return leggi(percorso)

    monkeypatch.setattr(Path, "read_bytes", leggi_con_permessi)
    danneggiato = hashlib.sha256(leggi(percorsi["cifrato-danneggiato.pdf"])).hexdigest()
    decifra = cifratura.decrypt_doc

    def decifra_con_guasto(dati):
        if hashlib.sha256(dati).hexdigest() == danneggiato:
            raise InvalidTag()
        return decifra(dati)

    monkeypatch.setattr(cifratura, "decrypt_doc", decifra_con_guasto)
    monkeypatch.setattr(cifratura_web, "decrypt_doc", decifra_con_guasto)
    estrai = servizio.extract_text_from_document

    def estrai_con_guasto(contenuto, nome, tipo, **opzioni):
        if nome.startswith("estrattore"):
            raise RuntimeError("guasto imprevisto dell'estrattore 0xDEADBEEF")
        if nome.startswith("lento"):
            raise TimeoutError("tempo massimo superato")
        return estrai(contenuto, nome, tipo, **opzioni)

    monkeypatch.setattr(servizio, "extract_text_from_document", estrai_con_guasto)

    def ocr_caduto(*_a, **_k):
        raise RuntimeError("Tesseract si e' interrotto")

    monkeypatch.setattr(estrazione, "_read_tesseract_text_best", ocr_caduto)
    monkeypatch.setattr(estrazione, "_extract_with_unlimited_ocr_for_index", lambda *a, **k: None)
    classifica = catalogo.resolve_document_catalog

    def classifica_con_guasto(**dati):
        if dati.get("filename") == "solo-catalogo.pdf":
            raise RuntimeError("guasto imprevisto del catalogo")
        return classifica(**dati)

    monkeypatch.setattr(catalogo, "resolve_document_catalog", classifica_con_guasto)


def _turno(app, fid):
    from web.services import archivio_letture_runtime as runtime

    with app.app_context():
        avviato = runtime.avvia_lettura_in_background(app, fid, paths=None, _accoda_evento=False)
    for thread in threading.enumerate():
        if thread.name == f"archivio-letture-{fid}":
            thread.join(timeout=300)
    return avviato


def _registro(app):
    from web.services.registro_letture_runtime import registro_corrente, tenant_corrente

    with app.app_context():
        return registro_corrente(), tenant_corrente()


def _letture(registro, tenant, fid, lettore):
    return {lettura.oggetto_id: lettura for lettura in registro.letture(tenant, fid, lettore=lettore)
            if lettura.tipo == "documento"}


def _prenotazioni_appese(registro, tenant, fid):
    with registro.connection() as conn:
        righe = conn.execute("SELECT oggetto_id,lettore,stato,token FROM letture_lavori WHERE tenant_id=? AND "
                             "fascicolo_id=? AND (stato='running' OR token<>'')", (tenant, fid)).fetchall()
    return [dict(riga) for riga in righe]


def _verifica_esiti(studio, registro, tenant):
    fid = studio["fid"]
    indice = _letture(registro, tenant, fid, INDICE)
    for sano in [*studio["sani"], studio["catalogo"]]:
        assert indice[sano].stato == "letto", f"documento sano non letto dall'indice: {indice.get(sano)}"
    for nome, (_contenuto, codici) in DOCUMENTI_GUASTI.items():
        lettura = indice.get(studio["guasti"][nome])
        assert lettura is not None, f"{nome}: nessun esito registrato dall'indice"
        if codici is None:
            assert lettura.stato in {"letto", "errore", "non_leggibile"}, nome
        else:
            assert lettura.stato in {"errore", "non_leggibile"}, f"{nome}: {lettura.stato}"
            assert lettura.esito.get("error_code") in codici, f"{nome}: {lettura.esito}"
        if lettura.stato != "letto":
            motivo = str(lettura.esito.get("motivo") or "")
            assert motivo and motivo != lettura.esito.get("error_code"), f"{nome}: motivo assente {lettura.esito}"
            for tecnico in ("Traceback", "Errno", "0xDEADBEEF", "InvalidTag", "RuntimeError"):
                assert tecnico not in motivo, f"{nome}: motivo tecnico «{motivo}»"
    assert _prenotazioni_appese(registro, tenant, fid) == []


def test_la_coda_dello_scheduler_legge_i_sani_e_chiude_ogni_guasto_con_il_suo_motivo(studio):
    app, fid = studio["app"], studio["fid"]
    registro, tenant = _registro(app)
    registro.accoda_evento(tenant, fid)

    assert _turno(app, fid)  # nessuna eccezione esce dal lavoratore

    _verifica_esiti(studio, registro, tenant)
    # Il motore dei documenti ha letto i sani e non ha lasciato nessun oggetto «da leggere» o «in corso».
    motore = _letture(registro, tenant, fid, MOTORE)
    for sano in studio["sani"]:
        assert motore[sano].stato == "letto"
    assert not [lettura for lettura in motore.values() if lettura.stato == "in_corso"]
    assert registro.da_leggere(tenant, fid, MOTORE, tipi=("documento",)) == []
    # L'evento del fascicolo non resta «in lavoro»: è concluso, con l'esito governato delle fonti in errore.
    evento = registro.esito_evento(tenant, fid)
    assert evento["stato"] != "running" and evento["last_error_code"] in {"", "LettureIncomplete"}, evento
    # Il documento che fa cadere il solo catalogo è letto; gli altri documenti sani sono catalogati.
    with app.test_request_context("/__collaudo/catalogo"):
        from web.services.document_intelligence_runtime import build_document_ai_repository, document_ai_tenant_id

        assegnazioni = {a.document_id for a in build_document_ai_repository().list_catalog_assignments(
            document_ai_tenant_id(), fid)}
    assert set(studio["sani"]) <= assegnazioni and studio["catalogo"] not in assegnazioni

    # Secondo turno: nessun documento guasto viene riaperto (niente ritentativi all'infinito).
    aperture: list[str] = []
    leggi = Path.read_bytes
    guasti = {percorso.name for percorso in studio["percorsi"].values()}
    originale = Path.read_bytes
    try:
        Path.read_bytes = lambda p: (aperture.append(p.name), leggi(p))[1]  # type: ignore[method-assign]
        registro.accoda_evento(tenant, fid)
        _turno(app, fid)
    finally:
        Path.read_bytes = originale  # type: ignore[method-assign]
    assert not [nome for nome in aperture if nome in guasti], aperture
    _verifica_esiti(studio, registro, tenant)
    assert registro.esito_evento(tenant, fid)["stato"] != "running"


def test_riprova_errori_non_fallisce_e_conserva_i_motivi(studio):
    from web.services.document_intelligence_runtime import build_lex_indexing_summary_payload

    app, fid = studio["app"], studio["fid"]
    registro, tenant = _registro(app)
    contesto = {"user": None, "user_id": "collaudo", "skip_permission_check": True}
    with app.test_request_context("/__collaudo/riprova", method="POST"):
        primo = build_lex_indexing_summary_payload(fid, process=True, retry_errors=False, user_context=contesto,
                                                   apply_automations=False)
    assert primo["ready"] >= 3
    _verifica_esiti(studio, registro, tenant)

    with app.test_request_context("/__collaudo/riprova", method="POST"):
        riprova = build_lex_indexing_summary_payload(fid, process=True, retry_errors=True, user_context=contesto,
                                                     apply_automations=False)

    assert riprova["ready"] >= 3 and riprova["recupero"]["in_errore"] >= 12
    # Ogni errore del riepilogo porta il nome del file e un motivo in italiano.
    for errore in riprova["source_errors"]:
        assert errore["filename"] and errore["message"] and "Errno" not in errore["message"]
    _verifica_esiti(studio, registro, tenant)
    for thread in threading.enumerate():
        if thread.name == f"archivio-letture-{fid}":
            thread.join(timeout=300)
    assert registro.esito_evento(tenant, fid)["stato"] != "running"


def test_la_lettura_automatica_dello_scheduler_prosegue_oltre_i_documenti_guasti(studio):
    from web.services import archivio_letture_runtime as runtime

    app, fid = studio["app"], studio["fid"]
    registro, tenant = _registro(app)
    with app.test_request_context("/__collaudo/automatica"):
        for _ in range(4):  # tre tentativi per oggetto, poi la chiusura con il motivo
            rapporto = runtime.lettura_automatica_corrente(limite_oggetti=200)
    assert rapporto["esaminati"] >= 1
    motore = _letture(registro, tenant, fid, MOTORE)
    for sano in studio["sani"]:
        assert motore[sano].stato == "letto"
    assert not [lettura for lettura in motore.values() if lettura.stato == "in_corso"]
    for nome in ("permessi.pdf", "assente.pdf", "alterato.pdf", "cifrato-danneggiato.pdf"):
        lettura = motore[studio["guasti"][nome]]
        assert lettura.stato == "non_leggibile", f"{nome}: {lettura.stato}"
        assert lettura.esito.get("error_code") in DOCUMENTI_GUASTI[nome][1], f"{nome}: {lettura.esito}"
        assert "Errno" not in lettura.esito["motivo"] and "InvalidTag" not in lettura.esito["motivo"]
    assert _prenotazioni_appese(registro, tenant, fid) == []
