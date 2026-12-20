"""Riparazione automatica dei documenti difettosi: uno strumento per difetto, mai sull'originale.

Richiesta dell'avvocato del 20/12/2026: «ogni documento difettoso si segna da solo con il motivo, e il software
con tutti i possibili strumenti che oggi ci sono risolve in completa autonomia i problemi del documento
difettoso». Base: art. 20 CAD e art. 3 D.M. 44/2011 (l'originale non si modifica). Dati sintetici.
"""
from __future__ import annotations

import hashlib
import io
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from pct.document_intelligence.extraction import extract_text_from_document
from pct.document_intelligence.riparazione import strumenti, tentativi
from tests import guasti_lettura_fixtures as fabbrica
from tests.test_document_ai_controller41 import indexed, run  # noqa: F401
from tests.test_guasti_documento_isolati import READER, _letture, _nessuna_prenotazione_appesa, _sani, fonte
from tests.test_registro_letture_controller41 import CASE, TENANT, registry  # noqa: F401
from web.services import riparazione_documenti_runtime as giro

TESTO_ATTESO = "TRIBUNALE DI TORINO"


def _pdf_con_password(*, apertura: str) -> bytes:
    import fitz

    with fitz.open(stream=fabbrica.PDF_SANO, filetype="pdf") as documento:
        return documento.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="proprietario", user_pw=apertura)


PDF_DIFETTOSI = {
    "tabella_degli_oggetti_rovinata": lambda: fabbrica.PDF_SANO.replace(b"startxref", b"startxxxx"),
    "coda_troncata": lambda: fabbrica.PDF_SANO[:-40],
    "byte_estranei_prima_dell_intestazione": lambda: b"intestazione di posta\r\n\r\n" + fabbrica.PDF_SANO,
    "solo_password_di_modifica": lambda: _pdf_con_password(apertura=""),
}


@pytest.mark.parametrize("difetto", PDF_DIFETTOSI, ids=list(PDF_DIFETTOSI))
def test_il_pdf_difettoso_si_legge_da_una_copia_riparata_e_l_originale_non_cambia(difetto):
    originale = PDF_DIFETTOSI[difetto]()
    impronta = hashlib.sha256(originale).hexdigest()

    esito = extract_text_from_document(originale, "atto.pdf", "pdf")

    assert esito.ok and TESTO_ATTESO in esito.text
    assert "+riparazione-pdf-" in esito.extraction_engine
    assert "copia di lettura riparata" in esito.warnings[0] and "non è stato modificato" in esito.warnings[0]
    assert hashlib.sha256(originale).hexdigest() == impronta


def test_il_pdf_con_password_di_apertura_dichiara_il_motivo_certo():
    esito = extract_text_from_document(_pdf_con_password(apertura="segreta"), "atto.pdf", "pdf")
    assert not esito.ok and esito.error_code == "pdf_password_protected"


def test_il_pdf_irrecuperabile_resta_in_errore_con_il_suo_codice():
    esito = extract_text_from_document(fabbrica.pdf_troncato(), "atto.pdf", "pdf")
    assert not esito.ok and esito.error_code and "riparazione" not in esito.extraction_engine


def test_il_pdf_sano_non_passa_dalla_riparazione(monkeypatch):
    monkeypatch.setattr(strumenti, "copia_riparata", lambda *a, **k: pytest.fail("riparazione non richiesta"))
    esito = extract_text_from_document(fabbrica.PDF_SANO, "atto.pdf", "pdf")
    assert esito.ok and "riparazione" not in esito.extraction_engine


def test_la_busta_firmata_rovinata_restituisce_il_contenuto_e_dichiara_la_firma_non_verificata():
    busta = fabbrica.p7m(fabbrica.PDF_SANO)
    rovinata = b"\x30\x80" + busta[40:-64]  # intestazione ASN.1 e firma rovinate: la busta non si apre più

    copia = strumenti.estrai_da_busta_firmata(rovinata, "atto.pdf.p7m")

    assert copia is not None and copia.nome == "atto.pdf" and copia.contenuto.startswith(b"%PDF-")
    assert "firma" in copia.nota and "non è stata verificata" in copia.nota
    letto = extract_text_from_document(copia.contenuto, copia.nome, copia.tipo)
    assert letto.ok and TESTO_ATTESO in letto.text


def test_il_messaggio_eml_malformato_si_legge_in_modo_tollerante():
    malformato = ("From: cancelleria@example.test\nSubject: Comunicazione di cancelleria\n"
                  "Content-Type: multipart/mixed; boundary=\"mai-chiuso\"\n\n--mai-chiuso\n"
                  "Content-Type: text/plain; charset=codifica-inesistente\n\n"
                  "Si comunica che l'udienza è rinviata al 12/03/2027 ore 9:30 davanti al giudice istruttore.\n").encode("latin-1")

    copia = strumenti.testo_da_eml(malformato, "comunicazione.eml")

    assert copia is not None and copia.tipo == "txt"
    testo = copia.contenuto.decode("utf-8")
    assert "Oggetto: Comunicazione di cancelleria" in testo and "rinviata al 12/03/2027" in testo


def test_il_messaggio_outlook_danneggiato_restituisce_il_testo_recuperabile():
    corpo = "Gentile avvocato, in allegato la relata di notifica del decreto ingiuntivo numero 123 del 2026."
    danneggiato = b"\xd0\xcf\x11\xe0" + bytes(range(1, 9)) * 30 + corpo.encode("utf-16-le") + b"\x00\xff" * 20

    copia = strumenti.testo_da_msg(danneggiato, "messaggio.msg")

    assert copia is not None and "relata di notifica del decreto ingiuntivo" in copia.contenuto.decode("utf-8")
    assert "allegati" in copia.nota


def test_l_immagine_troncata_diventa_una_copia_png_completa():
    from PIL import Image

    sorgente = io.BytesIO()
    Image.new("RGB", (400, 300), "white").save(sorgente, format="JPEG", quality=95)
    troncata = sorgente.getvalue()[:-200]

    copia = strumenti.ripara_immagine(troncata, "scansione.jpg")

    assert copia is not None and copia.nome == "scansione.png"
    with Image.open(io.BytesIO(copia.contenuto)) as immagine:
        assert immagine.size == (400, 300)


def test_la_copia_di_lettura_porta_le_due_impronte():
    originale = PDF_DIFETTOSI["coda_troncata"]()
    copia = strumenti.copia_riparata(originale, "atto.pdf", "pdf")
    legame = copia.collegamento()
    assert legame["sha256_originale"] == hashlib.sha256(originale).hexdigest()
    assert legame["sha256_copia_lettura"] == hashlib.sha256(copia.contenuto).hexdigest() != legame["sha256_originale"]


# ── Nel giro di lettura e nel giro notturno ──────────────────────────────────────────────────────────────


def _studio(tmp_path):
    cartella = tmp_path / "studio" / "fascicoli" / "documenti"
    cartella.mkdir(parents=True)
    return {"FASCICOLI_DOCS": str(cartella)}


def _giro(r, percorsi, documenti, **opzioni):
    """Il giro notturno sul fascicolo di prova: ``documenti`` è {id: (percorso, attributi del documento)}."""
    fascicolo = SimpleNamespace(documenti=[SimpleNamespace(id=chiave, **attributi) for chiave, (_p, attributi) in documenti.items()])
    return giro.ripara_documenti_difettosi(r, TENANT, percorsi, lambda _fid: fascicolo,
                                           lambda _fid, chiave: documenti[chiave][0], forza=True, **opzioni)


def test_il_documento_riparato_ha_strumento_e_impronte_nella_ricevuta(indexed, tmp_path):
    r, _, _, service = indexed
    (sano1, fonte1), (sano2, fonte2) = _sani(tmp_path)
    guasto, fonte_guasta = fonte(tmp_path, "guasto", "atto.pdf", PDF_DIFETTOSI["tabella_degli_oggetti_rovinata"]())
    originale = fonte_guasta.content_path.read_bytes()
    r.registra_inventario(TENANT, CASE, [sano1, guasto, sano2])

    risultato = run(service, [fonte1, fonte_guasta, fonte2])

    assert risultato.summary.ready == 3
    ricevuta = _letture(r)["guasto"]
    assert ricevuta.stato == "letto" and ricevuta.esito["riparazione"]["esito"] == "riparato"
    assert "PyMuPDF" in ricevuta.esito["riparazione"]["strumento"]
    assert ricevuta.esito["riparazione"]["sha256_originale"] == hashlib.sha256(originale).hexdigest()
    assert (tmp_path / "guasto-atto.pdf").read_bytes() == originale  # l'originale conservato non è stato toccato
    _nessuna_prenotazione_appesa(r)


def test_il_file_senza_permessi_e_un_guasto_di_configurazione_con_il_percorso_e_riparte_da_solo(indexed, tmp_path, monkeypatch):
    r, _, _, service = indexed
    (sano1, fonte1), (sano2, fonte2) = _sani(tmp_path)
    guasto, fonte_guasta = fonte(tmp_path, "guasto", "atto.txt", b"Atto con i permessi sbagliati sul disco del server.")
    percorso = fonte_guasta.content_path
    r.registra_inventario(TENANT, CASE, [sano1, guasto, sano2])
    leggi, accesso = Path.read_bytes, giro.os.access
    negato = [True]

    def leggi_con_permessi(p):
        if negato[0] and p == percorso:
            raise PermissionError(13, "Permission denied", str(p))
        return leggi(p)

    monkeypatch.setattr(Path, "read_bytes", leggi_con_permessi)
    monkeypatch.setattr(giro.os, "access", lambda p, modo: False if negato[0] and Path(p) == percorso else accesso(p, modo))
    run(service, [fonte1, fonte_guasta, fonte2])
    assert _letture(r)["guasto"].esito["error_code"] == "source_access_denied"
    percorsi, documenti = _studio(tmp_path), {"guasto": (percorso, {}), "sano1": (percorso, {}), "sano2": (percorso, {})}

    rapporto = _giro(r, percorsi, documenti)

    assert rapporto["da_configurare"] == 1 and rapporto["riletture_richieste"] == 0
    motivo = _letture(r)["guasto"].esito["motivo"]
    assert str(percorso) in motivo and "permessi" in motivo and "amministratore" in motivo
    assert _letture(r)["guasto"].esito["riparazione"]["esito"] == "da_configurare"

    negato[0] = False  # l'amministratore ha corretto i permessi
    assert _giro(r, percorsi, documenti)["riletture_richieste"] == 1
    fonte_guasta.content_bytes, fonte_guasta.content_path = None, percorso
    run(service, [fonte1, fonte_guasta, fonte2])
    assert _letture(r)["guasto"].stato == "letto"
    assert _giro(r, percorsi, documenti)["riparati"] == 1


def test_il_file_assente_indica_la_fonte_da_cui_recuperarlo(indexed, tmp_path):
    r, _, _, service = indexed
    (sano1, fonte1), (sano2, fonte2) = _sani(tmp_path)
    guasto, fonte_guasta = fonte(tmp_path, "guasto", "atto.txt", b"Atto scaricato dal portale e poi sparito.")
    percorso = fonte_guasta.content_path
    percorso.unlink()
    r.registra_inventario(TENANT, CASE, [sano1, guasto, sano2])
    run(service, [fonte1, fonte_guasta, fonte2])
    documento = {"fonte_documento": "PORTALE_TELEMATICO", "data_deposito_portale": "2026-11-10"}

    rapporto = _giro(r, _studio(tmp_path), {"guasto": (percorso, documento)})

    assert rapporto["da_configurare"] == 1
    motivo = _letture(r)["guasto"].esito["motivo"]
    assert "Fonte da cui recuperarlo: il portale telematico (deposito del 10/11/2026)" in motivo


def test_la_password_di_apertura_non_si_riprova(indexed, tmp_path):
    r, _, _, service = indexed
    (sano1, fonte1), (sano2, fonte2) = _sani(tmp_path)
    guasto, fonte_guasta = fonte(tmp_path, "guasto", "atto.pdf", _pdf_con_password(apertura="segreta"))
    r.registra_inventario(TENANT, CASE, [sano1, guasto, sano2])
    run(service, [fonte1, fonte_guasta, fonte2])
    assert _letture(r)["guasto"].esito["error_code"] == "pdf_password_protected"

    rapporto = _giro(r, _studio(tmp_path), {"guasto": (fonte_guasta.content_path or tmp_path, {})})

    assert rapporto["non_riparabili"] == 1 and rapporto["riletture_richieste"] == 0
    assert "senza password di apertura" in _letture(r)["guasto"].esito["motivo"]


def test_i_tentativi_sono_limitati_e_con_attesa_crescente(indexed, tmp_path, monkeypatch):
    r, _, _, service = indexed
    (sano1, fonte1), (sano2, fonte2) = _sani(tmp_path)
    guasto, fonte_guasta = fonte(tmp_path, "guasto", "atto.pdf", fabbrica.pdf_troncato())
    percorso = fonte_guasta.content_path
    r.registra_inventario(TENANT, CASE, [sano1, guasto, sano2])
    run(service, [fonte1, fonte_guasta, fonte2])
    percorsi, documenti = _studio(tmp_path), {"guasto": (percorso, {})}
    inizio = tentativi.adesso()
    richieste = []
    for notte in range(12):
        monkeypatch.setattr(giro, "adesso", lambda notte=notte: inizio + timedelta(days=notte))
        rapporto = _giro(r, percorsi, documenti)
        richieste.append(rapporto["riletture_richieste"])
        if rapporto["riletture_richieste"]:
            fonte_guasta.content_bytes, fonte_guasta.content_path = None, percorso
            run(service, [fonte1, fonte_guasta, fonte2])
            assert _letture(r)["guasto"].stato == "errore"
            _nessuna_prenotazione_appesa(r)

    # Notte 0, poi dopo 1 giorno, poi dopo altri 2: tre tentativi in tutto, mai più.
    assert [notte for notte, fatte in enumerate(richieste) if fatte] == [0, 1, 3]
    ricevuta = _letture(r)["guasto"]
    assert "tentata 3 volte" in ricevuta.esito["motivo"] and "Ricaricare il PDF originale" in ricevuta.esito["motivo"]
    assert ricevuta.esito["riparazione"]["esito"] == "non_riparabile"
    assert _letture(r)["sano1"].stato == _letture(r)["sano2"].stato == "letto"


def test_il_giro_non_parte_nella_finestra_diurna(indexed, tmp_path, monkeypatch):
    from pct.scheduler_notturno import finestra_diurna

    r, _, _, _service = indexed
    monkeypatch.setattr(finestra_diurna, "in_finestra", lambda *a, **k: True)
    rapporto = giro.ripara_documenti_difettosi(r, TENANT, _studio(tmp_path), lambda _f: None, lambda _f, _d: tmp_path)
    assert rapporto["saltato"] == 1 and rapporto["esaminati"] == 0


def test_il_cifrato_rovinato_dalla_vecchia_riparazione_torna_identico_e_si_rilegge(indexed, tmp_path, monkeypatch):
    pytest.importorskip("pct.recupero_ricodifica")
    from pct.document_crypto import ENC_MAGIC, decrypt_doc, encrypt_doc

    monkeypatch.setenv("PCT_DOC_KEY", "chiave-di-prova-dello-studio")
    r, _, _, service = indexed
    (sano1, fonte1), (sano2, fonte2) = _sani(tmp_path)
    chiaro = ("Da: cancelleria@example.test\nOggetto: comunicazione\n\nSi comunica il deposito del provvedimento "
              "nel procedimento R.G. 123/2026.\n" * 40).encode("utf-8")
    cifrato = encrypt_doc(chiaro)
    guasto, fonte_guasta = fonte(tmp_path, "guasto", "comunicazione.txt", cifrato, decifra=decrypt_doc)
    percorso = fonte_guasta.content_path
    # La vecchia riparazione UTF-8: il cifrato letto come testo byte per byte e risalvato in UTF-8.
    danneggiato = ENC_MAGIC + cifrato[len(ENC_MAGIC):].decode("latin-1").encode("utf-8")
    percorso.write_bytes(danneggiato)
    r.registra_inventario(TENANT, CASE, [sano1, guasto, sano2])
    run(service, [fonte1, fonte_guasta, fonte2])
    assert _letture(r)["guasto"].esito["error_code"] == "stored_file_altered"
    percorsi = _studio(tmp_path)

    rapporto = _giro(r, percorsi, {"guasto": (percorso, {})})

    assert rapporto["ripristinati"] == 1 and rapporto["riletture_richieste"] == 1
    assert percorso.read_bytes() == cifrato  # identico byte per byte: stessa impronta dell'inventario
    conservati = list((Path(percorsi["FASCICOLI_DOCS"]).parent.parent / "riparazioni" / "danneggiati").rglob("*"))
    assert [p.read_bytes() for p in conservati if p.is_file()] == [danneggiato]  # il danneggiato non si perde
    fonte_guasta.content_bytes, fonte_guasta.content_path, fonte_guasta.decrypt = None, percorso, decrypt_doc
    run(service, [fonte1, fonte_guasta, fonte2])
    assert _letture(r)["guasto"].stato == "letto"
    _nessuna_prenotazione_appesa(r)


def test_un_cifrato_alterato_in_altro_modo_non_si_tocca(tmp_path, monkeypatch):
    pytest.importorskip("pct.recupero_ricodifica")
    from pct.document_crypto import encrypt_doc

    monkeypatch.setenv("PCT_DOC_KEY", "chiave-di-prova-dello-studio")
    alterato = bytearray(encrypt_doc(b"Contenuto di un documento cifrato a riposo." * 20))
    alterato[40] ^= 0xFF
    percorso = tmp_path / "alterato.eml"
    percorso.write_bytes(bytes(alterato))

    assert giro.ripristina_cifrato(percorso, tmp_path) is None
    assert percorso.read_bytes() == bytes(alterato) and not (tmp_path / "riparazioni").exists()


# ── Revisione del 20/12/2026: ripristino prudente, impronta dalla fonte certa, giri senza ripetizioni ─────────

def _danneggiato_dalla_vecchia_riparazione(cifrato):
    from pct.document_crypto import ENC_MAGIC

    return ENC_MAGIC + cifrato[len(ENC_MAGIC):].decode("latin-1").encode("utf-8")


def _cifrato_di_prova(monkeypatch):
    pytest.importorskip("pct.recupero_ricodifica")
    from pct.document_crypto import encrypt_doc

    monkeypatch.setenv("PCT_DOC_KEY", "chiave-di-prova-dello-studio")
    return encrypt_doc(("Atto cifrato a riposo del procedimento R.G. 123/2026.\n" * 40).encode("utf-8"))


def test_il_ripristino_non_scrive_se_il_file_cambia_durante_la_ricostruzione(tmp_path, monkeypatch):
    import pct.recupero_ricodifica as ricodifica

    cifrato = _cifrato_di_prova(monkeypatch)
    percorso = tmp_path / "studio" / "fascicoli" / "documenti" / "F1" / "atto.eml"
    percorso.parent.mkdir(parents=True)
    percorso.write_bytes(_danneggiato_dalla_vecchia_riparazione(cifrato))
    originale = ricodifica.recupera_cifrato_ricodificato
    nuovo = b"Originale ricaricato dall'avvocato proprio ora."

    def ricostruisci_mentre_cambia(dati):
        risultato = originale(dati)
        percorso.write_bytes(nuovo)  # nuovo caricamento nel frattempo
        return risultato

    monkeypatch.setattr(ricodifica, "recupera_cifrato_ricodificato", ricostruisci_mentre_cambia)

    assert giro.ripristina_cifrato(percorso, tmp_path / "studio") is None
    assert percorso.read_bytes() == nuovo  # il file caricato dall'avvocato non si sovrascrive
    restanti = [p for p in (tmp_path / "studio").rglob("*") if p.is_file() and p != percorso]
    assert restanti == []  # né copia inutile del danneggiato né file provvisori


def test_il_ripristino_crea_le_cartelle_con_la_scrittura_sicura(tmp_path, monkeypatch):
    import pct.scrittura_sicura as scrittura

    cifrato = _cifrato_di_prova(monkeypatch)
    percorso = tmp_path / "studio" / "fascicoli" / "documenti" / "F1" / "atto.eml"
    percorso.parent.mkdir(parents=True)
    percorso.write_bytes(_danneggiato_dalla_vecchia_riparazione(cifrato))
    create = []
    crea = scrittura.crea_cartella
    monkeypatch.setattr(scrittura, "crea_cartella", lambda cartella: create.append(Path(cartella)) or crea(cartella))

    esito = giro.ripristina_cifrato(percorso, tmp_path / "studio")

    assert esito is not None and percorso.read_bytes() == cifrato
    assert Path(esito["copia_del_danneggiato"]).parent in create
    assert esito["sha256_danneggiato"] == hashlib.sha256(_danneggiato_dalla_vecchia_riparazione(cifrato)).hexdigest()


def test_inventario_allineato_al_file_rovinato_si_riallinea_al_sigillo_e_il_documento_risulta_riparato(
        indexed, tmp_path, monkeypatch):
    from pct.document_crypto import decrypt_doc
    from pct.registro_letture import Oggetto

    cifrato = _cifrato_di_prova(monkeypatch)
    danneggiato = _danneggiato_dalla_vecchia_riparazione(cifrato)
    r, _, _, service = indexed
    (sano1, fonte1), (sano2, fonte2) = _sani(tmp_path)
    # L'inventario era stato allineato al file rovinato: la sua impronta è quella del danneggiato.
    guasto, fonte_guasta = fonte(tmp_path, "guasto", "comunicazione.txt", danneggiato, decifra=decrypt_doc)
    percorso = fonte_guasta.content_path
    r.registra_inventario(TENANT, CASE, [sano1, guasto, sano2])
    run(service, [fonte1, fonte_guasta, fonte2])
    assert _letture(r)["guasto"].stato == "errore"
    chiamate = []
    impronta = hashlib.sha256(cifrato).hexdigest()

    def riallinea(fascicolo_id, documento_id, **dati):
        chiamate.append((fascicolo_id, documento_id, dati))
        return True

    def dopo_ripristino(_fascicolo_id):  # come documento_aggiornato: inventario dal fascicolo riallineato
        r.registra_inventario(TENANT, CASE, [sano1, Oggetto(tipo="documento", oggetto_id="guasto",
                                                            nome="comunicazione.txt", sha256="",
                                                            sha256_archivio=impronta, dimensione=len(cifrato))])

    percorsi = _studio(tmp_path)
    rapporto = _giro(r, percorsi, {"guasto": (percorso, {})}, riallinea_impronta=riallinea,
                     dopo_ripristino=dopo_ripristino)

    assert rapporto["ripristinati"] == 1 and percorso.read_bytes() == cifrato
    ((_f, documento_id, dati),) = chiamate
    assert documento_id == "guasto" and dati["sha256"] == impronta
    assert dati["sha256_danneggiato"] == hashlib.sha256(danneggiato).hexdigest() and "sigillo" in dati["motivo"]
    fonte_guasta.sha256, fonte_guasta.content_bytes, fonte_guasta.content_path = impronta, None, percorso
    run(service, [fonte1, fonte_guasta, fonte2])
    assert _letture(r)["guasto"].stato == "letto"
    # Il giro successivo conta il documento come riparato, anche se la ricevuta della vecchia impronta resta.
    assert _giro(r, percorsi, {"guasto": (percorso, {})})["riparati"] == 1


def test_la_ricevuta_definitiva_non_si_riscrive_a_ogni_giro(indexed, tmp_path, monkeypatch):
    r, _, _, service = indexed
    (sano1, fonte1), (sano2, fonte2) = _sani(tmp_path)
    guasto, fonte_guasta = fonte(tmp_path, "guasto", "atto.pdf", _pdf_con_password(apertura="segreta"))
    r.registra_inventario(TENANT, CASE, [sano1, guasto, sano2])
    run(service, [fonte1, fonte_guasta, fonte2])
    percorsi, documenti = _studio(tmp_path), {"guasto": (fonte_guasta.content_path or tmp_path, {})}
    _giro(r, percorsi, documenti)
    scritture = []
    segna = r.segna_letto
    monkeypatch.setattr(r, "segna_letto", lambda *a, **k: scritture.append(a) or segna(*a, **k))
    inizio = tentativi.adesso()
    for notte in range(1, 4):
        monkeypatch.setattr(giro, "adesso", lambda notte=notte: inizio + timedelta(days=notte))
        assert _giro(r, percorsi, documenti)["non_riparabili"] == 1
    assert scritture == []


def test_un_giro_non_riuscito_si_annota_e_non_si_ripete_subito(tmp_path, monkeypatch):
    from pct.scheduler_notturno import finestra_diurna

    monkeypatch.setattr(finestra_diurna, "in_finestra", lambda *a, **k: False)
    percorsi = _studio(tmp_path)
    registro_rotto = SimpleNamespace(connection=lambda: (_ for _ in ()).throw(sqlite3_errore()))

    rapporto = giro.ripara_documenti_difettosi(registro_rotto, TENANT, percorsi, lambda _f: None,
                                               lambda _f, _d: tmp_path)
    assert rapporto["errore"] == 1
    salvati = tentativi.RegistroTentativi(giro.radice_studio(percorsi)).dati
    assert salvati["ultimo_errore"] and not salvati["ultimo_giro"]
    # Subito dopo: saltato, senza ritentare né riempire il log.
    assert giro.ripara_documenti_difettosi(registro_rotto, TENANT, percorsi, lambda _f: None,
                                           lambda _f, _d: tmp_path)["saltato"] == 1
    # Il contesto dello studio che non si apre: annotato anche quello.
    tentativi.RegistroTentativi(giro.radice_studio(percorsi)).percorso.unlink()
    assert giro.ripara_studio(None, registro_rotto, TENANT, percorsi) == {"errore": 1}
    assert tentativi.RegistroTentativi(giro.radice_studio(percorsi)).dati["ultimo_errore"]


def sqlite3_errore():
    import sqlite3

    return sqlite3.OperationalError("database is locked")


def test_le_copie_dei_danneggiati_scadono_dopo_novanta_giorni(tmp_path):
    radice = tmp_path / "studio"
    documento = radice / "fascicoli" / "documenti" / "F1" / "atto.eml"
    ora = tentativi.adesso()
    vecchia = tentativi.copia_del_danneggiato(radice, documento, ora - timedelta(days=91))
    recente = tentativi.copia_del_danneggiato(radice, documento, ora - timedelta(days=10))
    estraneo = vecchia.parent / "appunti.txt"
    for file in (vecchia, recente, estraneo):
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(b"copia")

    assert tentativi.scadi_copie_del_danneggiato(radice, ora=ora) == 1
    assert not vecchia.exists() and recente.exists() and estraneo.exists()
