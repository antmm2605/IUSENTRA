"""Isolamento dei guasti di lettura nell'indice documentale: un documento guasto non ferma il fascicolo.

Richiesta dell'avvocato del 20/12/2026: «un sistema infallibile che non causi più il fallimento dell'intera
rilettura del fascicolo». Per ogni tipo di guasto (fault injection) un fascicolo sintetico ha tre documenti:
uno guasto in mezzo a due sani. Si verifica che:

a) il solo documento guasto si chiuda con il suo codice e un motivo in italiano con l'azione suggerita;
b) i due documenti sani risultino letti;
c) nessuna prenotazione resti appesa;
d) il documento guasto non venga riaperto al giro successivo.

Solo i guasti di sistema (database, memoria) interrompono il giro, con le prenotazioni rilasciate e la
ripresa al giro successivo. Base: art. 3 D.M. 44/2011 e art. 20 CAD. Dati sintetici.
"""
from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

import pytest

from pct.document_intelligence import guasti
from pct.document_intelligence.motivi_lettura import MOTIVI
from pct.document_intelligence.reading_controller import DocumentReadingController
from pct.document_intelligence.sources import DocumentAISource
from pct.registro_letture import Oggetto
from pct.registro_letture.controller_modello import FonteSuperata
from tests import guasti_lettura_fixtures as fabbrica
from tests.test_document_ai_controller41 import indexed, run  # noqa: F401
from tests.test_registro_letture_controller41 import CASE, TENANT, registry  # noqa: F401

READER = "indice_documentale"
_MIME = {"txt": "text/plain", "pdf": "application/pdf", "png": "image/png", "eml": "message/rfc822",
         "msg": "application/vnd.ms-outlook"}


def fonte(tmp_path, identificativo, nome, contenuto, *, decifra=None):
    """Un documento del fascicolo sul disco, con il suo oggetto d'inventario."""
    percorso = tmp_path / f"{identificativo}-{nome}"
    percorso.write_bytes(contenuto)
    impronta = hashlib.sha256(contenuto).hexdigest()
    tipo = "pdf" if nome.endswith(".p7m") else nome.rsplit(".", 1)[-1]
    oggetto = Oggetto(tipo="documento", oggetto_id=identificativo, nome=nome,
                      sha256="" if decifra else impronta, sha256_archivio=impronta, dimensione=len(contenuto))
    sorgente = DocumentAISource(TENANT, CASE, identificativo, "documenti_fascicolo", nome, nome, tipo,
                                _MIME.get(tipo), len(contenuto), impronta, "",
                                metadata={"documento_id": identificativo}, content_path=percorso, decrypt=decifra)
    return oggetto, sorgente


def _sani(tmp_path):
    return (fonte(tmp_path, "sano1", "primo.txt", b"Primo documento sano del fascicolo."),
            fonte(tmp_path, "sano2", "ultimo.txt", b"Ultimo documento sano del fascicolo."))


def _lavori(registro):
    with registro.connection() as conn:
        righe = conn.execute("SELECT oggetto_id,stato,token,lease_until FROM letture_lavori WHERE tenant_id=? "
                             "AND fascicolo_id=? AND lettore=?", (TENANT, CASE, READER)).fetchall()
    return {riga["oggetto_id"]: dict(riga) for riga in righe}


def _nessuna_prenotazione_appesa(registro):
    appese = {chiave: riga for chiave, riga in _lavori(registro).items()
              if riga["stato"] == "running" or riga["token"] or riga["lease_until"]}
    assert appese == {}, f"prenotazioni rimaste appese: {appese}"


def _letture(registro):
    return {lettura.oggetto_id: lettura for lettura in registro.letture(TENANT, CASE, lettore=READER)}


def _motivo_per_avvocato(esito: dict) -> str:
    motivo = str(esito.get("motivo") or "")
    assert motivo and motivo != esito.get("error_code"), f"motivo assente o solo codice: {esito}"
    for tecnico in ("Traceback", "Errno", "Error:", "Exception", "InvalidTag", "/tmp/", "0x"):
        assert tecnico not in motivo, f"motivo con dettagli tecnici: {motivo}"
    return motivo


# ---- le iniezioni di guasto --------------------------------------------------------------------------

def _permessi(tmp_path, monkeypatch, service):
    oggetto, sorgente = fonte(tmp_path, "guasto", "atto.txt", b"Atto con permessi sbagliati.")
    originale = Path.read_bytes

    def leggi(percorso):
        if percorso == sorgente.content_path:
            raise PermissionError(13, "Permission denied", str(percorso))
        return originale(percorso)

    monkeypatch.setattr(Path, "read_bytes", leggi)
    return oggetto, sorgente


def _assente(tmp_path, monkeypatch, service):
    oggetto, sorgente = fonte(tmp_path, "guasto", "atto.txt", b"Atto il cui file non c'e' piu'.")
    sorgente.content_path.unlink()
    return oggetto, sorgente


def _cifrato_danneggiato(tmp_path, monkeypatch, service):
    from cryptography.exceptions import InvalidTag

    def decifra(_dati):
        raise InvalidTag()

    return fonte(tmp_path, "guasto", "atto.txt", b"PCTENC\x01cifrato danneggiato", decifra=decifra)


def _chiave_mancante(tmp_path, monkeypatch, service):
    from pct.document_crypto import ChiaveDocumentiMancante

    def decifra(_dati):
        raise ChiaveDocumentiMancante()

    return fonte(tmp_path, "guasto", "atto.txt", b"PCTENC\x01cifrato senza chiave", decifra=decifra)


def _alterato(tmp_path, monkeypatch, service):
    oggetto, sorgente = fonte(tmp_path, "guasto", "atto.txt", b"Atto originale.")
    sorgente.content_path.write_bytes(b"Byte riscritti fuori dall'archivio.")
    return oggetto, sorgente


def _file(nome, contenuto):
    def crea(tmp_path, monkeypatch, service):
        return fonte(tmp_path, "guasto", nome, contenuto() if callable(contenuto) else contenuto)
    return crea


def _enorme(tmp_path, monkeypatch, service):
    service.max_size_bytes = 4096
    return fonte(tmp_path, "guasto", "enorme.txt", b"Riga di un file oltre il limite.\n" * 400)


def _estrattore(eccezione):
    def crea(tmp_path, monkeypatch, service):
        import pct.document_intelligence.service as servizio

        originale = servizio.extract_text_from_document

        def estrai(contenuto, nome, tipo, **opzioni):
            if "guasto" in nome or nome == "atto.txt":
                raise eccezione
            return originale(contenuto, nome, tipo, **opzioni)

        monkeypatch.setattr(servizio, "extract_text_from_document", estrai)
        return fonte(tmp_path, "guasto", "atto.txt", b"Atto che fa cadere l'estrattore.")
    return crea


def _ocr(eccezione):
    def crea(tmp_path, monkeypatch, service):
        import pct.document_intelligence.extraction as estrazione

        def leggi(*_a, **_k):
            raise eccezione

        monkeypatch.setattr(estrazione, "_read_tesseract_text_best", leggi)
        monkeypatch.setattr(estrazione, "_extract_with_unlimited_ocr_for_index", lambda *a, **k: None)
        return fonte(tmp_path, "guasto", "scansione.png", fabbrica.immagine_valida())
    return crea


# (nome, iniezione, codici ammessi nella ricevuta)
GUASTI = [
    ("permessi", _permessi, {"source_access_denied"}),
    ("file_assente", _assente, {"source_unavailable"}),
    ("cifrato_danneggiato", _cifrato_danneggiato, {"encrypted_document_damaged"}),
    ("chiave_mancante_un_file", _chiave_mancante, {"document_key_missing"}),
    ("impronta_diversa", _alterato, {"stored_file_altered"}),
    ("pdf_troncato", _file("troncato.pdf", fabbrica.pdf_troncato), {"pdf_inspector_failed", "pdf_extraction_failed"}),
    ("pdf_con_password", _file("protetto.pdf", fabbrica.pdf_con_password),
     {"pdf_inspector_failed", "pdf_extraction_failed", "pdf_password_protected"}),
    ("p7m_malformato", _file("atto.pdf.p7m", fabbrica.p7m_malformato), {"pdf_payload_unavailable", "invalid_cms"}),
    ("ocr_eccezione", _ocr(RuntimeError("Tesseract si e' interrotto")), None),
    ("ocr_timeout", _ocr(RuntimeError("Tesseract process timeout")), None),
    ("estrattore_tempo_massimo", _estrattore(TimeoutError("tempo massimo superato")), {"reading_timeout"}),
    ("file_enorme", _enorme, {"file_too_large"}),
    ("eccezione_imprevista", _estrattore(RuntimeError("guasto imprevisto 0xDEADBEEF")), {"source_processing_failed"}),
    ("ricorsione", _estrattore(RecursionError("maximum recursion depth exceeded")), {"document_too_complex"}),
]
# File malformati che il lettore tollerante riesce comunque a leggere: non devono fermare né fallire.
TOLLERATI = [
    ("immagine_non_decodificabile", _file("foto.png", fabbrica.immagine_non_decodificabile)),
    ("eml_malformato", _file("messaggio.eml", fabbrica.eml_malformato)),
    ("msg_malformato", _file("messaggio.msg", fabbrica.msg_malformato)),
    ("p7m_annidato_firma_non_valida", _file("atto.pdf.p7m", fabbrica.p7m_annidato_firma_non_valida)),
]


@pytest.mark.parametrize("nome,inietta,codici", GUASTI, ids=[riga[0] for riga in GUASTI])
def test_un_documento_guasto_si_chiude_da_solo_e_gli_altri_si_leggono(indexed, tmp_path, monkeypatch, nome, inietta, codici):
    r, _, _, service = indexed
    (sano1, fonte1), (sano2, fonte2) = _sani(tmp_path)
    guasto, fonte_guasta = inietta(tmp_path, monkeypatch, service)
    r.registra_inventario(TENANT, CASE, [sano1, guasto, sano2])

    risultato = run(service, [fonte1, fonte_guasta, fonte2])  # (b) nessuna eccezione esce dal giro

    letture = _letture(r)
    assert letture["sano1"].stato == letture["sano2"].stato == "letto"
    assert risultato.summary.ready == 2
    esito = letture["guasto"]
    assert esito.stato in {"errore", "non_leggibile"}  # (a)
    if codici is not None:
        assert esito.esito["error_code"] in codici, esito.esito
    assert esito.esito["error_code"]
    _motivo_per_avvocato(esito.esito)
    _nessuna_prenotazione_appesa(r)  # (c)
    # (d) al giro successivo il documento guasto non si riapre: serve il recupero mirato o la riparazione.
    aperture = []
    originale = Path.read_bytes
    monkeypatch.setattr(Path, "read_bytes", lambda p: (aperture.append(p.name), originale(p))[1])
    secondo = run(service, [fonte1, fonte_guasta, fonte2])
    assert not [nome_file for nome_file in aperture if nome_file.startswith("guasto-")]
    assert secondo.summary.ready == 2 and _letture(r)["guasto"].stato == esito.stato
    _nessuna_prenotazione_appesa(r)


@pytest.mark.parametrize("nome,inietta", TOLLERATI, ids=[riga[0] for riga in TOLLERATI])
def test_un_file_malformato_tollerato_non_ferma_il_giro(indexed, tmp_path, monkeypatch, nome, inietta):
    r, _, _, service = indexed
    (sano1, fonte1), (sano2, fonte2) = _sani(tmp_path)
    guasto, fonte_guasta = inietta(tmp_path, monkeypatch, service)
    r.registra_inventario(TENANT, CASE, [sano1, guasto, sano2])

    run(service, [fonte1, fonte_guasta, fonte2])

    letture = _letture(r)
    assert letture["sano1"].stato == letture["sano2"].stato == "letto"
    assert letture["guasto"].stato in {"letto", "errore", "non_leggibile"}
    if letture["guasto"].stato != "letto":
        _motivo_per_avvocato(letture["guasto"].esito)
    _nessuna_prenotazione_appesa(r)


def test_la_firma_non_valida_non_impedisce_la_lettura_del_contenuto(indexed, tmp_path, monkeypatch):
    r, _, _, service = indexed
    oggetto, sorgente = fonte(tmp_path, "firmato", "atto.pdf.p7m", fabbrica.p7m_annidato_firma_non_valida())
    r.registra_inventario(TENANT, CASE, [oggetto])
    assert run(service, [sorgente]).summary.ready == 1
    assert _letture(r)["firmato"].stato == "letto"


def test_fonte_superata_salta_il_solo_documento(indexed, tmp_path):
    r, _, _, service = indexed
    (sano1, fonte1), (sano2, fonte2) = _sani(tmp_path)
    guasto, fonte_guasta = fonte(tmp_path, "guasto", "atto.txt", b"Atto sostituito durante la lettura.")
    r.registra_inventario(TENANT, CASE, [sano1, guasto, sano2])

    def corrente(oggetto):
        if oggetto.oggetto_id == "guasto":
            raise FonteSuperata("Documento sostituito durante l'indicizzazione.")

    service._reading_controller_factory = lambda tenant, fid, sources: DocumentReadingController(
        r, tenant, fid, r.oggetti(tenant, fid), corrente)
    risultato = run(service, [fonte1, fonte_guasta, fonte2])
    letture = _letture(r)
    assert {chiave: lettura.stato for chiave, lettura in letture.items()} == {"sano1": "letto", "sano2": "letto"}
    assert risultato.summary.ready == 2 and fonte_guasta.metadata.get("_controller_superata") is True
    _nessuna_prenotazione_appesa(r)


def test_fonte_sempre_cambiata_non_si_ritenta_all_infinito(indexed, tmp_path):
    """Una fonte che risulta cambiata a ogni giro, con la stessa impronta, si chiude al quarto tentativo."""
    r, _, _, service = indexed
    guasto, fonte_guasta = fonte(tmp_path, "guasto", "atto.txt", b"Atto che risulta sempre cambiato.")
    r.registra_inventario(TENANT, CASE, [guasto])
    stato = {"attivo": True}

    def corrente(_oggetto):
        if stato["attivo"]:
            raise FonteSuperata("Documento sostituito durante l'indicizzazione.")

    service._reading_controller_factory = lambda tenant, fid, sources: DocumentReadingController(
        r, tenant, fid, r.oggetti(tenant, fid), corrente)
    for _ in range(guasti.TENTATIVI_INTERROTTI_MASSIMI):
        run(service, [fonte_guasta])
        assert _letture(r) == {}
        _nessuna_prenotazione_appesa(r)
    stato["attivo"] = False  # la chiusura si pubblica sulla revisione che il registro conosce
    run(service, [fonte_guasta])
    esito = _letture(r)["guasto"]
    assert esito.stato == "errore" and esito.esito["error_code"] == guasti.CODICE_LETTORE_CADUTO
    assert esito.esito["motivo"] == MOTIVI[guasti.CODICE_LETTORE_CADUTO]
    _nessuna_prenotazione_appesa(r)


@pytest.mark.parametrize("eccezione", [
    sqlite3.OperationalError("database is locked"), OSError(28, "No space left on device"),
], ids=["database", "disco_pieno"])
def test_guasto_di_sistema_interrompe_il_giro_con_stato_coerente_e_ripresa(indexed, tmp_path, monkeypatch, eccezione):
    r, _, _, service = indexed
    (sano1, fonte1), (sano2, fonte2) = _sani(tmp_path)
    guasto, fonte_guasta = _estrattore(eccezione)(tmp_path, monkeypatch, service)
    r.registra_inventario(TENANT, CASE, [sano1, guasto, sano2])

    with pytest.raises(type(eccezione)):
        run(service, [fonte1, fonte_guasta, fonte2])

    # Il documento già letto resta letto; nessuna ricevuta negativa per il documento in lettura; nulla appeso.
    letture = _letture(r)
    assert letture["sano1"].stato == "letto" and "guasto" not in letture
    _nessuna_prenotazione_appesa(r)
    # Ripresa: tornato il sistema, lo stesso giro legge tutto senza recuperi a mano.
    monkeypatch.undo()
    assert run(service, [fonte1, fonte_guasta, fonte2]).summary.ready == 3
    assert {lettura.stato for lettura in _letture(r).values()} == {"letto"}


def test_memoria_esaurita_sempre_sullo_stesso_documento_non_blocca_il_fascicolo_per_sempre(indexed, tmp_path, monkeypatch):
    r, _, _, service = indexed
    (sano1, fonte1), (sano2, fonte2) = _sani(tmp_path)
    guasto, fonte_guasta = _estrattore(MemoryError())(tmp_path, monkeypatch, service)
    r.registra_inventario(TENANT, CASE, [sano1, guasto, sano2])
    for _ in range(guasti.TENTATIVI_INTERROTTI_MASSIMI):
        with pytest.raises(MemoryError):
            run(service, [fonte1, fonte_guasta, fonte2])
        _nessuna_prenotazione_appesa(r)
    # Al quarto giro il documento che esaurisce la memoria si chiude da solo e l'ultimo documento si legge.
    risultato = run(service, [fonte1, fonte_guasta, fonte2])
    letture = _letture(r)
    assert risultato.summary.ready == 2 and letture["sano2"].stato == "letto"
    assert letture["guasto"].esito["error_code"] == guasti.CODICE_LETTORE_CADUTO
    _nessuna_prenotazione_appesa(r)


def test_classificazione_centrale_dei_guasti():
    from cryptography.exceptions import InvalidTag

    from pct.document_crypto import ChiaveDocumentiMancante
    from pct.registro_letture import RegistroLettureError

    for eccezione in (sqlite3.OperationalError("locked"), RegistroLettureError("registro"), MemoryError(),
                      OSError(28, "No space left on device"), OSError(30, "Read-only file system")):
        assert guasti.guasto_di_sistema(eccezione) and guasti.classifica(eccezione).sistema
    attesi = {PermissionError(13, "Permission denied"): "source_access_denied",
              FileNotFoundError(2, "No such file"): "source_unavailable", InvalidTag(): "encrypted_document_damaged",
              ChiaveDocumentiMancante(): "document_key_missing", TimeoutError(): "reading_timeout",
              OSError(5, "Input/output error"): "source_io_error", RuntimeError("boh"): "source_processing_failed",
              KeyError("campo"): "source_processing_failed"}
    for eccezione, codice in attesi.items():
        guasto = guasti.classifica(eccezione)
        assert (guasto.codice, guasto.sistema) == (codice, False), eccezione
        assert guasto.motivo == MOTIVI[codice] and type(eccezione).__name__ in guasto.causa
    # Gli alias storici rispondono dalla stessa classificazione.
    from pct.document_intelligence.publication import system_failure
    from web.services.archivio_letture_tentativi import errore_di_sistema

    assert system_failure(MemoryError()) and errore_di_sistema(sqlite3.OperationalError("x"))
    assert not system_failure(PermissionError()) and not errore_di_sistema(RuntimeError("x"))
