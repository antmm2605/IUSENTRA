"""Guasti di sistema riconosciuti anche se incapsulati, chiave sbagliata, riavvii e database bloccato.

Revisione del 20/12/2026 dell'isolamento dei guasti (docs/REGISTRO_LETTURE.md, «Isolamento dei guasti e
riparazione automatica»):

* la chiave dei documenti mancante è sempre un guasto di sistema; il sigillo AES-GCM rifiutato da più
  documenti di fila nello stesso giro è della chiave, non dei documenti;
* EIO, ESTALE, EAGAIN, connessioni rifiutate, errori di psycopg/psycopg_pool/sqlite3 anche se avvolti da
  un'altra eccezione sono di sistema; la parola «timeout» nel messaggio non decide più nulla;
* una lettura interrotta più volte (anche per riavvii del servizio) si chiude come errore riprovabile, mai
  come «non leggibile», e «Riprova errori» o la riparazione notturna la riprendono;
* se il database è bloccato mentre si scrive la ricevuta negativa il token si rilascia e il tentativo non
  si conta.

Dati sintetici.
"""
from __future__ import annotations

import errno
import hashlib
import sqlite3

import pytest

from pct.document_intelligence import guasti
from pct.document_intelligence.motivi_lettura import MOTIVI
from pct.registro_letture import Oggetto
from tests.test_document_ai_controller41 import indexed, run  # noqa: F401
from tests.test_guasti_documento_isolati import _letture, _nessuna_prenotazione_appesa, _sani, fonte
from tests.test_registro_letture_controller41 import CASE, TENANT, registry  # noqa: F401


def _invalid_tag():
    from cryptography.exceptions import InvalidTag

    return InvalidTag()


def _incapsulata(interna, esterna=None, *, contesto=False):
    """``esterna`` sollevata da ``interna`` (``from``) o durante la sua gestione (contesto implicito)."""
    esterna = esterna or RuntimeError("estrattore caduto")
    try:
        try:
            raise interna
        except BaseException as causa:
            if contesto:
                raise esterna
            raise esterna from causa
    except BaseException as risultato:
        return risultato


# ---- classificazione ---------------------------------------------------------------------------------

def test_la_chiave_mancante_e_sempre_di_sistema_con_il_suo_codice():
    from pct.document_crypto import ChiaveDocumentiMancante

    for eccezione in (ChiaveDocumentiMancante(), _incapsulata(ChiaveDocumentiMancante())):
        guasto = guasti.classifica(eccezione)
        assert guasti.guasto_di_sistema(eccezione)
        assert guasto.sistema and guasto.riprovabile and guasto.codice == guasti.CODICE_CHIAVE_MANCANTE
        assert "chiave" in guasto.motivo and "PCT_DOC_KEY" not in guasto.motivo


@pytest.mark.parametrize("numero", [errno.EIO, errno.ESTALE, errno.EAGAIN], ids=["EIO", "ESTALE", "EAGAIN"])
def test_errori_del_dispositivo_sono_di_sistema(numero):
    eccezione = OSError(numero, "errore del dispositivo")
    assert guasti.guasto_di_sistema(eccezione) and guasti.classifica(eccezione).sistema


@pytest.mark.parametrize("eccezione", [ConnectionRefusedError(111, "Connection refused"),
                                       ConnectionResetError(104, "Connection reset by peer"),
                                       ConnectionError("rete")], ids=["rifiutata", "interrotta", "generica"])
def test_connessioni_rifiutate_o_interrotte_sono_di_sistema(eccezione):
    assert guasti.classifica(eccezione).sistema


def test_il_tubo_rotto_di_un_estrattore_resta_del_documento():
    guasto = guasti.classifica(BrokenPipeError(32, "Broken pipe"))
    assert not guasto.sistema and guasto.codice == "source_io_error"


def _eccezione_del_modulo(modulo):
    return type("OperationalError", (Exception,), {"__module__": modulo})("server closed the connection")


@pytest.mark.parametrize("interna", [
    sqlite3.OperationalError("database is locked"),
    _eccezione_del_modulo("psycopg.errors"),
    _eccezione_del_modulo("psycopg_pool"),
    _eccezione_del_modulo("psycopg2.extensions"),
    ConnectionRefusedError(111, "Connection refused"),
], ids=["sqlite3", "psycopg", "psycopg_pool", "psycopg2", "connessione"])
@pytest.mark.parametrize("contesto", [False, True], ids=["from", "contesto"])
def test_errori_del_database_incapsulati_restano_di_sistema(interna, contesto):
    eccezione = _incapsulata(interna, contesto=contesto)
    assert isinstance(eccezione, RuntimeError)
    assert guasti.guasto_di_sistema(eccezione) and guasti.classifica(eccezione).sistema


def test_raise_from_none_interrompe_la_catena_delle_cause():
    try:
        try:
            raise sqlite3.OperationalError("database is locked")
        except sqlite3.OperationalError:
            raise RuntimeError("errore del documento") from None
    except RuntimeError as eccezione:
        assert not guasti.guasto_di_sistema(eccezione)


def test_la_catena_con_un_ciclo_non_blocca_la_classificazione():
    prima, seconda = RuntimeError("a"), ValueError("b")
    prima.__cause__, seconda.__cause__ = seconda, prima
    assert guasti.classifica(prima).codice == "source_processing_failed"


def test_la_parola_timeout_nel_messaggio_non_decide_il_codice():
    assert guasti.classifica(RuntimeError("Tesseract process timeout")).codice == "source_processing_failed"
    assert guasti.classifica(ValueError("timeout=30 nel nome del campo")).codice == "source_processing_failed"
    assert guasti.classifica(TimeoutError("tempo massimo")).codice == "reading_timeout"
    dichiarato = RuntimeError("estrattore fermato")
    dichiarato.codice = "reading_timeout"  # timeout dichiarato dall'estrattore
    assert guasti.classifica(dichiarato).codice == "reading_timeout"


def test_sigilli_rifiutati_di_fila_nello_stesso_giro_sono_della_chiave():
    giro = guasti.GiroDiLettura()
    codici = [guasti.classifica(_invalid_tag(), giro=giro) for _ in range(guasti.CHIAVE_RIFIUTATA_CONSECUTIVI)]
    assert [g.sistema for g in codici] == [False] * (guasti.CHIAVE_RIFIUTATA_CONSECUTIVI - 1) + [True]
    assert codici[0].codice == "encrypted_document_damaged"
    assert codici[-1].codice == guasti.CODICE_CHIAVE_RIFIUTATA and codici[-1].riprovabile
    errore = guasti.eccezione_del_giro(codici[-1], _invalid_tag())
    assert isinstance(errore, guasti.ChiaveRifiutata) and guasti.guasto_di_sistema(errore)
    assert type(errore.__cause__).__name__ == "InvalidTag"


@pytest.mark.parametrize("interruzione", ["letto", "altro_errore"])
def test_un_documento_diverso_interrompe_la_serie_dei_sigilli(interruzione):
    giro = guasti.GiroDiLettura()
    for _ in range(guasti.CHIAVE_RIFIUTATA_CONSECUTIVI - 1):
        assert not guasti.classifica(_invalid_tag(), giro=giro).sistema
    if interruzione == "letto":
        giro.interrompi_serie()
    else:
        assert not guasti.classifica(RuntimeError("PDF rovinato"), giro=giro).sistema
    assert not guasti.classifica(_invalid_tag(), giro=giro).sistema


def test_senza_giro_il_sigillo_rifiutato_e_sempre_del_documento():
    for _ in range(guasti.CHIAVE_RIFIUTATA_CONSECUTIVI + 2):
        assert guasti.classifica(_invalid_tag()).codice == "encrypted_document_damaged"


def test_lo_stato_del_giro_vive_nei_conteggi_del_chiamante_solo_quando_serve():
    conteggi = {"letti": 0}
    giro = guasti.GiroDiLettura(conteggi)
    guasti.classifica(_invalid_tag(), giro=giro)
    assert conteggi[giro.CAMPO] == 1
    giro.interrompi_serie()
    assert conteggi == {"letti": 0}


def test_memoria_ed_errore_di_io_si_contano_sul_documento():
    assert guasti.conta_tentativo(MemoryError()) and guasti.conta_tentativo(OSError(errno.EIO, "I/O"))
    assert not guasti.conta_tentativo(sqlite3.OperationalError("locked"))
    assert not guasti.conta_tentativo(OSError(errno.ENOSPC, "pieno"))


# ---- indice documentale ------------------------------------------------------------------------------

def _cifrati(tmp_path, quanti, decifra):
    return [fonte(tmp_path, f"cifrato{numero}", f"atto{numero}.txt", f"PCTENC\x01cifrato {numero}".encode(),
                  decifra=decifra) for numero in range(quanti)]


def test_indice_chiave_sbagliata_ferma_il_giro_senza_segnare_tutto_l_archivio(indexed, tmp_path):
    r, _, _, service = indexed
    stato = {"chiave_giusta": False}

    def decifra(dati):
        if not stato["chiave_giusta"]:
            raise _invalid_tag()
        return dati.replace(b"PCTENC\x01cifrato", b"Atto in chiaro")

    cifrati = _cifrati(tmp_path, guasti.CHIAVE_RIFIUTATA_CONSECUTIVI + 1, decifra)
    (sano1, fonte1), _ = _sani(tmp_path)
    r.registra_inventario(TENANT, CASE, [sano1, *[oggetto for oggetto, _ in cifrati]])

    with pytest.raises(guasti.ChiaveRifiutata):
        run(service, [fonte1, *[sorgente for _, sorgente in cifrati]])

    letture = _letture(r)
    assert letture["sano1"].stato == "letto"
    # I primi due rifiuti restano dei documenti; dal terzo è la chiave: il giro si ferma, nessuna ricevuta.
    attesi = guasti.CHIAVE_RIFIUTATA_CONSECUTIVI - 1
    assert sorted(k for k, v in letture.items() if v.stato == "errore") == [f"cifrato{n}" for n in range(attesi)]
    assert all(f"cifrato{n}" not in letture for n in range(attesi, len(cifrati)))
    _nessuna_prenotazione_appesa(r)

    stato["chiave_giusta"] = True  # l'amministratore ha corretto la chiave
    run(service, [fonte1, *[sorgente for _, sorgente in cifrati]])
    letture = _letture(r)
    assert all(letture[f"cifrato{n}"].stato == "letto" for n in range(attesi, len(cifrati)))
    _nessuna_prenotazione_appesa(r)


def test_indice_chiave_mancante_ferma_il_giro_senza_ricevute_negative(indexed, tmp_path):
    from pct.document_crypto import ChiaveDocumentiMancante

    r, _, _, service = indexed

    def decifra(_dati):
        raise ChiaveDocumentiMancante()

    (sano1, fonte1), (sano2, fonte2) = _sani(tmp_path)
    guasto, fonte_guasta = fonte(tmp_path, "guasto", "atto.txt", b"PCTENC\x01cifrato senza chiave", decifra=decifra)
    r.registra_inventario(TENANT, CASE, [sano1, guasto, sano2])

    with pytest.raises(ChiaveDocumentiMancante):
        run(service, [fonte1, fonte_guasta, fonte2])
    assert "guasto" not in _letture(r)
    _nessuna_prenotazione_appesa(r)


def _riavvii(registro, oggetto, lettore, volte):
    """Il processo cade (riavvio del servizio) a lettura prenotata: la prenotazione resta e scade."""
    for _ in range(volte):
        assert registro.prenota_lettura(TENANT, CASE, oggetto, lettore).prenotazione is not None
        with registro.connection() as conn:
            conn.execute("UPDATE letture_lavori SET lease_until='2000-01-01T00:00:00Z' WHERE tenant_id=? "
                         "AND fascicolo_id=? AND oggetto_id=? AND lettore=?",
                         (TENANT, CASE, oggetto.oggetto_id, lettore))


def test_indice_tre_riavvii_chiudono_come_errore_riprovabile_e_la_riparazione_notturna_lo_riprende(indexed, tmp_path):
    from tests.test_riparazione_documenti import _giro, _studio

    r, _, _, service = indexed
    (sano1, fonte1), (sano2, fonte2) = _sani(tmp_path)
    oggetto, sorgente = fonte(tmp_path, "riavviato", "atto.txt", b"Atto letto durante tre riavvii del servizio.")
    r.registra_inventario(TENANT, CASE, [sano1, oggetto, sano2])
    _riavvii(r, oggetto, "indice_documentale", guasti.TENTATIVI_INTERROTTI_MASSIMI)

    run(service, [fonte1, sorgente, fonte2])
    ricevuta = _letture(r)["riavviato"]
    assert ricevuta.stato == "errore" and ricevuta.esito["error_code"] == guasti.CODICE_LETTORE_CADUTO
    assert ricevuta.esito["motivo"] == MOTIVI[guasti.CODICE_LETTORE_CADUTO] and "di notte" in ricevuta.esito["motivo"]
    _nessuna_prenotazione_appesa(r)

    rapporto = _giro(r, _studio(tmp_path), {"riavviato": (sorgente.content_path, {})})
    assert rapporto["riletture_richieste"] == 1
    sorgente.content_bytes, sorgente.content_path = None, tmp_path / "riavviato-atto.txt"
    run(service, [fonte1, sorgente, fonte2])
    assert _letture(r)["riavviato"].stato == "letto"


# ---- motori dell'archivio ----------------------------------------------------------------------------

LETTORE = "motore_documenti"


def _oggetto(nome="d1", contenuto=b"testo sintetico"):
    impronta = hashlib.sha256(contenuto).hexdigest()
    return Oggetto(tipo="documento", oggetto_id=nome, nome=nome + ".pdf", sha256=impronta,
                   sha256_archivio=impronta, dimensione=len(contenuto))


def _lavoro(registro, oggetto_id, lettore=LETTORE):
    with registro.connection() as conn:
        riga = conn.execute("SELECT stato,token,lease_until,tentativi FROM letture_lavori WHERE tenant_id=? "
                            "AND fascicolo_id=? AND oggetto_id=? AND lettore=?",
                            (TENANT, CASE, oggetto_id, lettore)).fetchone()
    return dict(riga)


def test_archivio_tre_riavvii_chiudono_come_errore_e_riprova_errori_lo_riprende(registry):
    from web.services.archivio_letture_controller import lettura_prenotata, oggetto_letto

    r, _ = registry
    oggetto = _oggetto()
    r.registra_inventario(TENANT, CASE, [oggetto])
    _riavvii(r, oggetto, LETTORE, guasti.TENTATIVI_INTERROTTI_MASSIMI)

    conteggi: dict = {}
    with lettura_prenotata(r, TENANT, CASE, oggetto, LETTORE, "v1", conteggi) as acquisita:
        assert not acquisita
    (ricevuta,) = r.letture(TENANT, CASE, lettore=LETTORE)
    assert ricevuta.stato == "errore" and ricevuta.esito["error_code"] == guasti.CODICE_LETTORE_CADUTO
    assert conteggi["chiusi_per_errore"] == 1 and _lavoro(r, oggetto.oggetto_id)["token"] == ""

    # «Riprova errori» del lettore: la ricevuta errore è un bersaglio, i tentativi ripartono da zero.
    assert r.richiedi_recupero_lettore(TENANT, CASE, LETTORE)["richiesti"] == 1
    with lettura_prenotata(r, TENANT, CASE, oggetto, LETTORE, "v1", conteggi) as acquisita:
        assert acquisita
        r.segna_letto(TENANT, CASE, oggetto_letto(r, TENANT, CASE, oggetto), LETTORE, versione="v1")
    assert r.letture(TENANT, CASE, lettore=LETTORE)[0].stato == "letto"


def test_archivio_database_bloccato_sulla_ricevuta_negativa_rilascia_senza_contare(registry, monkeypatch):
    import web.services.archivio_letture_controller as controller

    r, _ = registry
    oggetto = _oggetto()
    r.registra_inventario(TENANT, CASE, [oggetto])

    def bloccato(*_a, **_k):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(controller, "lettura_non_riuscita", bloccato)
    with pytest.raises(sqlite3.OperationalError):
        with controller.lettura_prenotata(r, TENANT, CASE, oggetto, LETTORE, "v1", {}) as acquisita:
            assert acquisita
            raise RuntimeError("PDF rovinato")
    lavoro = _lavoro(r, oggetto.oggetto_id)
    assert (lavoro["stato"], lavoro["token"], lavoro["lease_until"], lavoro["tentativi"]) == ("pending", "", "", 0)
    assert r.letture(TENANT, CASE, lettore=LETTORE) == []


def test_archivio_chiave_sbagliata_ferma_il_giro_al_terzo_sigillo_rifiutato(registry):
    from web.services.archivio_letture_controller import lettura_prenotata

    r, _ = registry
    oggetti = [_oggetto(f"d{n}", f"cifrato {n}".encode()) for n in range(4)]
    r.registra_inventario(TENANT, CASE, oggetti)
    conteggi: dict = {}
    with pytest.raises(guasti.ChiaveRifiutata):
        for oggetto in oggetti:
            with lettura_prenotata(r, TENANT, CASE, oggetto, LETTORE, "v1", conteggi) as acquisita:
                assert acquisita
                raise _invalid_tag()
    soglia = guasti.CHIAVE_RIFIUTATA_CONSECUTIVI
    assert [_lavoro(r, f"d{n}")["token"] for n in range(soglia)] == [""] * soglia
    assert _lavoro(r, f"d{soglia - 1}")["tentativi"] == 0  # il documento del terzo rifiuto non si conta
    assert all(_lavoro(r, f"d{n}")["stato"] != "running" for n in range(soglia))


# ---- OCR ---------------------------------------------------------------------------------------------

@pytest.fixture
def ocr(registry, tmp_path):
    import pct.ocr_reading as lettura_ocr
    from tests.test_ocr_controller41 import seeded

    lettura_ocr._GIRI.__dict__.clear()
    yield seeded(registry, tmp_path, count=4)
    lettura_ocr._GIRI.__dict__.clear()


def _job(store, sorgente):
    from tests.test_ocr_controller41 import enqueue

    enqueue(store, sorgente)
    return store.claim_next(worker_id="worker")


def test_ocr_database_bloccato_sulla_ricevuta_negativa_rilascia_senza_contare(ocr, monkeypatch):
    import pct.ocr_reading as lettura_ocr

    r, store, (sorgente, *_altre) = ocr
    ricevuta = lettura_ocr._receipt

    def bloccata(registry, job, text, state, **opzioni):
        if state == "errore":
            raise sqlite3.OperationalError("database is locked")
        return ricevuta(registry, job, text, state, **opzioni)

    def estrai(_contenuto, _nome):
        raise RuntimeError("OCR caduto")

    monkeypatch.setattr(lettura_ocr, "_receipt", bloccata)
    job = _job(store, sorgente)
    with pytest.raises(sqlite3.OperationalError):
        lettura_ocr.process(store, job, sorgente, extract=estrai, decrypt=lambda valore: valore)
    lavoro = _lavoro(r, sorgente.object.oggetto_id, "ocr")
    assert (lavoro["stato"], lavoro["token"], lavoro["tentativi"]) == ("pending", "", 0)
    assert r.letture(TENANT, CASE, lettore="ocr") == []


def test_ocr_chiave_sbagliata_ferma_il_lavoratore_al_terzo_sigillo_rifiutato(ocr):
    import pct.ocr_reading as lettura_ocr

    r, store, sorgenti = ocr

    def decifra(_valore):
        raise _invalid_tag()

    soglia = guasti.CHIAVE_RIFIUTATA_CONSECUTIVI
    for sorgente in sorgenti[:soglia - 1]:
        lettura_ocr.process(store, _job(store, sorgente), sorgente, extract=lambda *_a: "", decrypt=decifra)
    with pytest.raises(guasti.ChiaveRifiutata):
        sorgente = sorgenti[soglia - 1]
        lettura_ocr.process(store, _job(store, sorgente), sorgente, extract=lambda *_a: "", decrypt=decifra)
    letture = {lettura.oggetto_id: lettura for lettura in r.letture(TENANT, CASE, lettore="ocr")}
    assert sorted(letture) == [s.object.oggetto_id for s in sorgenti[:soglia - 1]]
    assert all(l.esito["error_code"] == "encrypted_document_damaged" for l in letture.values())
    lavoro = _lavoro(r, sorgenti[soglia - 1].object.oggetto_id, "ocr")
    assert (lavoro["stato"], lavoro["token"], lavoro["tentativi"]) == ("pending", "", 0)
