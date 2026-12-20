"""Il software non deve creare documenti difettosi; se succede, il controllo notturno lo dice il giorno dopo."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import pytest

RADICE_REPO = Path(__file__).resolve().parents[1]
EML = (
    "Received: from mx.pec.example.it by host; Mon, 25 May 2026 15:51:50 +0000\r\n"
    "Subject: POSTA CERTIFICATA: notifica\r\nContent-Type: text/plain; charset=utf-8\r\n\r\n"
    "Si comunica che l'udienza è fissata; perché così è deciso — però «città».\r\n"
    "UEsDBBQAAAAIAA+/abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789+/\r\n"
)


@pytest.fixture
def chiave(monkeypatch):
    monkeypatch.setenv("PCT_DOC_KEY", "chiave-di-prova-integrita")


def _riscrivi_come_testo(cifrato: bytes) -> bytes:
    """La vecchia riparazione notturna (fino al 20/11/2026): decodifica, «corregge» e risalva in UTF-8."""
    from pct.utf8_integrity import _decode_best, repair_text_encoding

    testo, _codifica, _errore = _decode_best(cifrato)
    return repair_text_encoding(testo).encode("utf-8")


# ── Cifratura: una volta sola ────────────────────────────────────────────────────────────────────────


def test_cifrare_un_documento_gia_cifrato_non_lo_cifra_due_volte(chiave):
    from pct.document_crypto import decrypt_doc, encrypt_doc, gia_cifrato

    cifrato = encrypt_doc(b"%PDF-1.7 atto")
    assert gia_cifrato(cifrato) and not gia_cifrato(b"%PDF-1.7 atto")
    assert encrypt_doc(cifrato) == cifrato
    assert decrypt_doc(encrypt_doc(cifrato)) == b"%PDF-1.7 atto"


def test_un_contenuto_che_inizia_come_un_cifrato_ma_non_lo_e_viene_cifrato(chiave):
    from pct.document_crypto import ENC_MAGIC, decrypt_doc, encrypt_doc

    finto = ENC_MAGIC + b"x" * 64
    assert decrypt_doc(encrypt_doc(finto)) == finto


# ── Recupero dei cifrati riscritti come testo (caso reale: 5 PEC del 26/05/2026, 20 file del 09/11/2026) ──


@pytest.mark.parametrize("dimensione", [20_000, 300_000])
def test_il_cifrato_riscritto_come_testo_si_recupera_identico(chiave, dimensione):
    from cryptography.exceptions import InvalidTag

    from pct.document_crypto import decrypt_doc, encrypt_doc
    from pct.recupero_ricodifica import recupera_cifrato_ricodificato, sembra_ricodificato_come_testo

    chiaro = (EML * (dimensione // len(EML) + 1))[:dimensione].encode("utf-8")
    recuperati = 0
    for _ in range(4):
        cifrato = encrypt_doc(chiaro)
        danneggiato = _riscrivi_come_testo(cifrato)
        if danneggiato == cifrato:
            continue
        assert len(danneggiato) > len(cifrato) * 1.3 and sembra_ricodificato_come_testo(danneggiato)
        with pytest.raises(InvalidTag):
            decrypt_doc(danneggiato)
        recupero = recupera_cifrato_ricodificato(danneggiato)
        assert recupero is not None
        assert recupero.cifrato_originale == cifrato  # byte per byte: stessa impronta dell'inventario
        assert recupero.contenuto == chiaro
        recuperati += 1
    assert recuperati


def test_il_ripristino_riscrive_il_file_solo_se_identico_all_originale(tmp_path, chiave):
    from click.testing import CliRunner

    from pct.cli import cli
    from pct.document_crypto import decrypt_doc, encrypt_doc
    from pct.recupero_ricodifica import ripristina_file_ricodificato

    chiaro = (EML * 300).encode("utf-8")
    cifrato = encrypt_doc(chiaro)
    danneggiato = _riscrivi_come_testo(cifrato)
    assert danneggiato != cifrato
    pec = tmp_path / "F1" / "pec.eml"
    pec.parent.mkdir()
    pec.write_bytes(danneggiato)
    sano = tmp_path / "F1" / "sano.pdf"
    sano.write_bytes(encrypt_doc(b"%PDF sano"))

    # Impronta dell'inventario diversa: non si tocca.
    assert ripristina_file_ricodificato(pec, impronta_attesa="0" * 64) is None
    assert pec.read_bytes() == danneggiato
    # Senza --applica il comando elenca soltanto.
    elenco = CliRunner().invoke(cli, ["recupera-ricodificati", "--root", str(tmp_path)])
    assert elenco.exit_code == 0, elenco.output
    assert "RECUPERABILE" in elenco.output and "Recuperabili: 1" in elenco.output and pec.read_bytes() == danneggiato
    applicato = CliRunner().invoke(cli, ["recupera-ricodificati", "--root", str(tmp_path), "--applica"])
    assert applicato.exit_code == 0 and "Ripristinati: 1" in applicato.output, applicato.output
    assert pec.read_bytes() == cifrato and decrypt_doc(pec.read_bytes()) == chiaro
    assert decrypt_doc(sano.read_bytes()) == b"%PDF sano"


def test_il_recupero_non_inventa_un_cifrato_alterato_resta_non_recuperabile(chiave):
    from pct.document_crypto import encrypt_doc
    from pct.recupero_ricodifica import recupera_cifrato_ricodificato

    cifrato = bytearray(encrypt_doc(EML.encode("utf-8") * 50))
    assert recupera_cifrato_ricodificato(bytes(cifrato)) is None  # integro: non è il caso
    danneggiato = bytearray(_riscrivi_come_testo(bytes(cifrato)))
    # Altera un byte ASCII (il file resta UTF-8 valido, come dopo una modifica vera): il sigillo non torna.
    posizione = next(i for i in range(len(danneggiato) // 2, len(danneggiato)) if 0x41 <= danneggiato[i] < 0x5A)
    danneggiato[posizione] += 1
    assert recupera_cifrato_ricodificato(bytes(danneggiato)) is None


# ── Controllo notturno ──────────────────────────────────────────────────────────────────────────────


def _studio(tmp_path: Path) -> tuple[Path, Path]:
    radice = tmp_path / "tenants" / "studio"
    documenti = radice / "fascicoli" / "documenti" / "F1"
    documenti.mkdir(parents=True)
    return radice, documenti


def test_il_controllo_trova_ogni_tipo_di_difetto_con_la_causa(tmp_path, chiave):
    from pct.document_crypto import encrypt_doc
    from pct.integrita_documenti import controlla_studio, difetti_fascicolo

    radice, documenti = _studio(tmp_path)
    sano = encrypt_doc(b"%PDF-1.7 sano")
    (documenti / "sano.pdf").write_bytes(sano)
    (documenti / "chiaro.pdf").write_bytes(b"%PDF-1.7 in chiaro")
    (documenti / "vuoto.pdf").write_bytes(b"")
    pec = encrypt_doc((EML * 400).encode("utf-8"))
    riscritta = _riscrivi_come_testo(pec)
    assert riscritta != pec
    (documenti / "pec.eml").write_bytes(riscritta)
    (documenti / "troncato.pdf").write_bytes(sano[:20])
    (documenti / "alterato.pdf").write_bytes(sano[:-1] + bytes([sano[-1] ^ 1]))
    (documenti / "sostituito.pdf").write_bytes(b"%PDF-1.7 altro contenuto")
    impronte = {
        "fascicoli/documenti/F1/sano.pdf": hashlib.sha256(sano).hexdigest(),
        "fascicoli/documenti/F1/sostituito.pdf": hashlib.sha256(b"%PDF-1.7 originale").hexdigest(),
    }
    prima = {p.name: p.read_bytes() for p in documenti.iterdir()}

    esito = controlla_studio(radice, impronte=impronte)

    codici = {Path(d["percorso"]).name: (d["codice"], d["recuperabile"]) for d in esito["difetti"]}
    assert codici == {
        "vuoto.pdf": ("vuoto", False),
        "pec.eml": ("cifrato_ricodificato", True),
        "troncato.pdf": ("cifrato_troncato", False),
        "alterato.pdf": ("cifrato_non_decifrabile", False),
        "sostituito.pdf": ("impronta_diversa", False),
    }
    assert esito["nuovi"] == 5 and esito["completo"]
    assert all(d["causa"] and d["descrizione"] and d["modificato_il"] and d["rilevato_il"] for d in esito["difetti"])
    # Sola lettura: nessun documento è cambiato.
    assert {p.name: p.read_bytes() for p in documenti.iterdir()} == prima
    assert len(difetti_fascicolo(radice, "F1")) == 5 and difetti_fascicolo(radice, "F2") == []


def test_il_giro_successivo_segnala_solo_i_difetti_nuovi_e_chiude_quelli_spariti(tmp_path, chiave):
    from pct.document_crypto import encrypt_doc
    from pct.integrita_documenti import controlla_studio

    radice, documenti = _studio(tmp_path)
    (documenti / "a.pdf").write_bytes(encrypt_doc(b"a"))
    (documenti / "vuoto.pdf").write_bytes(b"")
    primo = controlla_studio(radice)
    assert (primo["controllati"], primo["nuovi"]) == (2, 1)
    rilevato = primo["difetti"][0]["rilevato_il"]

    secondo = controlla_studio(radice)
    assert (secondo["nuovi"], secondo["difetti_aperti"]) == (0, 1)
    assert secondo["difetti"][0]["rilevato_il"] == rilevato  # la prima rilevazione resta la sua data

    # Il software danneggia un documento: il giorno dopo è l'unico difetto nuovo.
    (documenti / "a.pdf").write_bytes(b"PCTENC\x01" + b"corrotto" * 10)
    (documenti / "vuoto.pdf").unlink()
    terzo = controlla_studio(radice)
    assert terzo["risolti"] == 1
    assert [Path(d["percorso"]).name for d in terzo["nuovi_difetti"]] == ["a.pdf"]
    registro = json.loads((radice / "intelligence" / "integrita_documenti.json").read_text(encoding="utf-8"))
    assert list(registro["difetti"]) == ["fascicoli/documenti/F1/a.pdf"]


def test_un_file_non_cambiato_dall_ultimo_giro_non_si_rilegge_uno_riscritto_si(tmp_path, chiave):
    import time

    from pct.integrita_documenti import controlla_studio

    radice, documenti = _studio(tmp_path)
    (documenti / "a.pdf").write_bytes(b"%PDF a")
    (documenti / "b.pdf").write_bytes(b"%PDF b")
    (documenti / ".blocco.lock").write_bytes(b"")  # file di servizio: non è un documento
    domani = time.time_ns() + 3600 * 1_000_000_000
    primo = controlla_studio(radice, adesso_ns=lambda: domani)  # giro concluso «dopo» la nascita dei file
    assert (primo["controllati"], primo["difetti_aperti"]) == (2, 0)
    secondo = controlla_studio(radice, adesso_ns=lambda: domani)
    assert (secondo["controllati"], secondo["invariati"]) == (0, 2)
    # completo=True rilegge tutto comunque.
    assert controlla_studio(radice, completo=True, adesso_ns=lambda: domani)["controllati"] == 2
    # Un giro concluso «prima» della riscrittura: il file riscritto (anche con la data di modifica
    # riportata indietro) si rilegge, perché la data di cambio dello stato non si può retrodatare.
    controlla_studio(radice, adesso_ns=lambda: 120 * 1_000_000_000)
    (documenti / "b.pdf").write_bytes(b"")
    os.utime(documenti / "b.pdf", ns=(1, 1))
    terzo = controlla_studio(radice, adesso_ns=lambda: domani)
    assert [Path(d["percorso"]).name for d in terzo["nuovi_difetti"]] == ["b.pdf"]


def test_il_file_non_leggibile_dall_app_e_segnalato_con_proprietario_e_permessi(tmp_path, chiave, monkeypatch):
    import builtins

    from pct import integrita_documenti

    radice, documenti = _studio(tmp_path)
    riservato = documenti / "nota.html"
    riservato.write_bytes(b"<p>nota</p>")
    riservato.chmod(0o600)
    vero_open = builtins.open

    def open_negato(percorso, *args, **kwargs):
        if str(percorso) == str(riservato):
            raise PermissionError(13, "Permission denied")
        return vero_open(percorso, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", open_negato)
    esito = integrita_documenti.controlla_studio(radice, salva=False)
    assert [(d["codice"], "600" in d["dettaglio"]) for d in esito["difetti"]] == [("non_leggibile", True)]


def test_il_controllo_si_ferma_al_tempo_massimo_e_riprende(tmp_path, chiave):
    from pct.integrita_documenti import controlla_studio

    radice, documenti = _studio(tmp_path)
    for indice in range(5):
        (documenti / f"d{indice}.pdf").write_bytes(b"%PDF")
    tempo = iter(range(100))
    primo = controlla_studio(radice, durata_massima_s=3, orologio=lambda: next(tempo))
    assert not primo["completo"] and 0 < primo["controllati"] < 5
    secondo = controlla_studio(radice, durata_massima_s=None)
    # Riprende dal file raggiunto, senza ricominciare.
    assert secondo["completo"] and primo["controllati"] + secondo["controllati"] == 5


def test_il_pannello_riceve_i_difetti_del_fascicolo_con_date_italiane(tmp_path, chiave):
    from flask import Flask

    from pct.integrita_documenti import controlla_studio
    from web.services.integrita_documenti_runtime import integrita_fascicolo_payload, integrita_studio_payload

    radice, documenti = _studio(tmp_path)
    (documenti / "vuoto.pdf").write_bytes(b"")
    controlla_studio(radice)
    app = Flask(__name__)
    app.config["FASCICOLI_DOCS"] = str(radice / "fascicoli" / "documenti")
    with app.app_context():
        fascicolo = integrita_fascicolo_payload("F1")
        studio = integrita_studio_payload()
    voce = fascicolo["difetti"][0]
    assert (voce["nome"], voce["codice"], voce["fascicoloId"]) == ("vuoto.pdf", "vuoto", "F1")
    import re
    assert re.fullmatch(r"\d{2}/\d{2}/\d{4} \d{2}:\d{2}", voce["dataFile"]) and re.fullmatch(r"\d{2}/\d{2}/\d{4} \d{2}:\d{2}", fascicolo["ultimoControllo"])
    assert len(studio["difetti"]) == 1 and studio["completo"]


def test_il_lavoro_notturno_e_dichiarato_ovunque():
    from pct.scheduler_notturno.sequenza import FASI
    from pct.scheduler_registry import template_catalog

    assert any(t.key == "integrita_documenti_nightly" for t in template_catalog())
    assert any(passo.lavoro == "integrita_documenti_nightly" for fase in FASI for passo in fase.passi)
    assert 'id="integrita_documenti_nightly"' in (RADICE_REPO / "pct" / "scheduler.py").read_text(encoding="utf-8")


# ── I punti che scrivono documenti usano la scrittura sicura ─────────────────────────────────────────


@pytest.mark.parametrize("modulo, vietati", [
    ("pct/fascicoli.py", (".write_bytes(", "shutil.copy")),
    ("pct/email_client.py", ("target.write_bytes(", "self.db_path.write_text(")),
    ("pct/email_mailbox_repository.py", ("NamedTemporaryFile(",)),
    ("pct/utf8_integrity.py", ("path.write_text(",)),
])
def test_i_documenti_non_si_scrivono_piu_in_modo_non_atomico(modulo, vietati):
    sorgente = (RADICE_REPO / modulo).read_text(encoding="utf-8")
    assert "scrivi_atomico" in sorgente
    for vietato in vietati:
        assert vietato not in sorgente, f"{modulo}: {vietato}"


def test_il_documento_salvato_nel_fascicolo_non_lascia_provvisori_e_resta_leggibile(tmp_path, chiave):
    from pct.document_crypto import decrypt_doc, encrypt_doc
    from pct.fascicoli import GestioneFascicoli, TipoDocumento, TipoFascicolo

    gestore = GestioneFascicoli(db_path=str(tmp_path / "fascicoli.json"), documents_dir=str(tmp_path / "documenti"),
                                archive_dir=str(tmp_path / "archivio"))
    fascicolo = gestore.nuovo(titolo="Prova integrità", tipo=TipoFascicolo.CIVILE, nome_cliente="Mario Rossi")
    documento = gestore.aggiungi_documento(fascicolo.id, "atto.pdf", TipoDocumento.ALLEGATO, encrypt_doc(b"%PDF-1.7 atto"))
    percorso = Path(gestore.documents_dir) / documento.percorso
    assert decrypt_doc(percorso.read_bytes()) == b"%PDF-1.7 atto"
    assert hashlib.sha256(percorso.read_bytes()).hexdigest() == documento.hash_sha256
    assert percorso.stat().st_mode & 0o044 == 0o044 & ~_umask()
    assert [p.name for p in percorso.parent.iterdir() if p.name.endswith(".tmp")] == []


def _umask() -> int:
    corrente = os.umask(0)
    os.umask(corrente)
    return corrente


# ── Revisione 20/12/2026: leggibilità dai permessi, esiti memorizzati, tempo, file grandi ────────────


def _stato(uid, gid, modo):
    from types import SimpleNamespace

    return SimpleNamespace(st_uid=uid, st_gid=gid, st_mode=0o100000 | modo)


@pytest.mark.parametrize("stato, leggibile", [
    (_stato(0, 0, 0o600), False),       # file di root riservato: lo scheduler lo apre, l'app no
    (_stato(0, 0, 0o640), False),       # gruppo di root, non dell'app
    (_stato(0, 101, 0o640), True),      # gruppo dell'app con lettura per il gruppo
    (_stato(0, 0, 0o644), True),        # lettura per tutti
    (_stato(100, 101, 0o600), True),    # dell'app
    (_stato(100, 101, 0o044), False),   # dell'app ma senza lettura per il proprietario (vale solo quella)
])
def test_la_leggibilita_per_l_app_si_decide_dai_permessi_non_dall_apertura(stato, leggibile):
    from pct.integrita_documenti import leggibile_dall_app

    assert leggibile_dall_app(stato, (100, 101)) is leggibile
    assert leggibile_dall_app(stato, (0, 0)) is True  # app amministratore: legge tutto


def test_il_file_riservato_e_segnalato_anche_se_il_controllo_gira_come_amministratore(tmp_path, chiave):
    from pct.integrita_documenti import controlla_studio

    radice, documenti = _studio(tmp_path)
    (documenti / "riservato.eml").write_bytes(b"From: x")
    (documenti / "riservato.eml").chmod(0o600)
    (documenti / "pubblico.eml").write_bytes(b"From: y")
    (documenti / "pubblico.eml").chmod(0o644)
    altro = os.getuid() + 4242  # l'app è un altro utente: chi controlla qui riesce ad aprire tutto
    esito = controlla_studio(radice, salva=False, utente_app=(altro, os.getgid() + 4242))
    assert [(Path(d["percorso"]).name, d["codice"]) for d in esito["difetti"]] == [("riservato.eml", "non_leggibile")]
    assert "permessi 600" in esito["difetti"][0]["dettaglio"]


def test_l_utente_dell_app_viene_dalla_configurazione_o_dalla_cartella_dello_studio(tmp_path, monkeypatch):
    from pct.integrita_documenti import utente_dell_app

    monkeypatch.delenv("IUSENTRA_WEB_UID_GID", raising=False)
    assert utente_dell_app(tmp_path) == (os.stat(tmp_path).st_uid, os.stat(tmp_path).st_gid)
    monkeypatch.setenv("IUSENTRA_WEB_UID_GID", "100:101")
    assert utente_dell_app(tmp_path) == (100, 101)


def test_l_esito_del_recupero_si_memorizza_per_impronta_e_non_si_ricalcola(tmp_path, chiave, monkeypatch):
    from pct import recupero_ricodifica
    from pct.document_crypto import encrypt_doc
    from pct.integrita_documenti import controlla_studio, leggi_registro

    radice, documenti = _studio(tmp_path)
    danneggiato = _riscrivi_come_testo(encrypt_doc((EML * 40).encode("utf-8")))
    (documenti / "pec.eml").write_bytes(danneggiato)
    primo = controlla_studio(radice)
    voce = primo["difetti"][0]
    assert (voce["codice"], voce["recuperabile"]) == ("cifrato_ricodificato", True)
    assert voce["impronta"] == hashlib.sha256(danneggiato).hexdigest()
    assert voce["versione_recupero"] == recupero_ricodifica.VERSIONE_RECUPERO

    def vietato(_dati):
        raise AssertionError("recupero ricalcolato per un difetto già noto")

    monkeypatch.setattr(recupero_ricodifica, "recupera_cifrato_ricodificato", vietato)
    secondo = controlla_studio(radice, completo=True)
    assert [(d["codice"], d["recuperabile"]) for d in secondo["difetti"]] == [("cifrato_ricodificato", True)]
    # Un esito memorizzato con un metodo precedente si ricalcola.
    registro = leggi_registro(radice)
    registro["difetti"]["fascicoli/documenti/F1/pec.eml"]["versione_recupero"] = 1
    (radice / "intelligence" / "integrita_documenti.json").write_text(json.dumps(registro), encoding="utf-8")
    chiamate: list[int] = []
    monkeypatch.setattr(recupero_ricodifica, "recupera_cifrato_ricodificato", lambda dati: chiamate.append(1) or object())
    controlla_studio(radice, salva=False)
    assert chiamate == [1]


def test_il_tempo_massimo_vale_anche_per_i_difetti_gia_noti(tmp_path, chiave):
    from pct.integrita_documenti import controlla_studio

    radice, documenti = _studio(tmp_path)
    for indice in range(4):
        (documenti / f"v{indice}.pdf").write_bytes(b"")
    controlla_studio(radice)
    (documenti / "nuovo.pdf").write_bytes(b"")
    tempo = iter(range(100))
    esito = controlla_studio(radice, durata_massima_s=2, orologio=lambda: next(tempo), completo=True)
    # Scade mentre riguarda i difetti noti: nessun file nuovo letto, il giro resta da completare.
    assert not esito["completo"] and esito["controllati"] == 0


def test_all_inizio_della_finestra_diurna_il_controllo_si_ferma(tmp_path, chiave):
    from pct.integrita_documenti import controlla_studio

    radice, documenti = _studio(tmp_path)
    (documenti / "a.pdf").write_bytes(b"")
    esito = controlla_studio(radice, fermati=lambda: True, salva=False)
    assert not esito["completo"] and esito["controllati"] == 0 and esito["difetti"] == []


def test_il_cifrato_grande_si_verifica_a_flusso_senza_tenerlo_in_memoria(tmp_path, chiave, monkeypatch):
    from pct import integrita_documenti
    from pct.document_crypto import ENC_MAGIC, encrypt_doc

    monkeypatch.setattr(integrita_documenti, "SOGLIA_IN_MEMORIA", 256)
    monkeypatch.setattr(integrita_documenti, "_BLOCCO", 100)  # blocchi piccoli: sigillo a cavallo dei blocchi

    def vietato(*_args, **_kwargs):
        raise AssertionError("file grande tenuto intero in memoria")

    monkeypatch.setattr(integrita_documenti, "diagnosi_cifrato", vietato)
    chiaro = (EML * 20).encode("utf-8")
    integro = tmp_path / "integro.eml"
    integro.write_bytes(encrypt_doc(chiaro))
    assert integrita_documenti.diagnosi_file(integro, impronta_attesa=hashlib.sha256(integro.read_bytes()).hexdigest()) is None
    danneggiato = tmp_path / "danneggiato.eml"
    danneggiato.write_bytes(_riscrivi_come_testo(encrypt_doc(chiaro)))
    difetto = integrita_documenti.diagnosi_file(danneggiato)
    assert (difetto.codice, difetto.recuperabile) == ("cifrato_ricodificato", False) and "recupero" in difetto.dettaglio
    doppio = tmp_path / "doppio.pdf"
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    from pct.document_crypto import doc_key
    interno = encrypt_doc(chiaro)
    doppio.write_bytes(ENC_MAGIC + b"n" * 12 + AESGCM(doc_key()).encrypt(b"n" * 12, interno, None))
    assert integrita_documenti.diagnosi_file(doppio).codice == "doppia_cifratura"
    alterato = bytearray(encrypt_doc(bytes(range(256)) * 4))
    alterato[-1] ^= 1
    (tmp_path / "alterato.pdf").write_bytes(bytes(alterato))
    assert integrita_documenti.diagnosi_file(tmp_path / "alterato.pdf").codice == "cifrato_non_decifrabile"


def test_un_cifrato_di_3_mb_riscritto_come_testo_si_recupera_in_pochi_secondi(chiave):
    import time

    from pct.document_crypto import encrypt_doc
    from pct.recupero_ricodifica import recupera_cifrato_ricodificato

    dimensione = 3 * 1024 * 1024
    chiaro = (EML * (dimensione // len(EML) + 1))[:dimensione].encode("utf-8")
    cifrato = encrypt_doc(chiaro)
    danneggiato = _riscrivi_come_testo(cifrato)
    inizio = time.monotonic()
    recupero = recupera_cifrato_ricodificato(danneggiato)
    assert recupero is not None and recupero.cifrato_originale == cifrato
    assert time.monotonic() - inizio < 30  # 3 s circa sul PC; prima era rifiutato (oltre 2^16 combinazioni)


def test_il_controllo_notturno_si_ferma_fra_uno_studio_e_l_altro_quando_inizia_il_giorno(monkeypatch):
    from types import SimpleNamespace

    from flask import Flask

    import pct.tenant
    from web.services import fascicoli_presidi_runtime, integrita_documenti_runtime

    app = Flask(__name__)
    app.config["TENANTS_REGISTRY"] = "registro.json"
    monkeypatch.setattr(fascicoli_presidi_runtime, "_active_tenants",
                        lambda _app: [SimpleNamespace(slug="primo"), SimpleNamespace(slug="secondo")])
    monkeypatch.setattr(fascicoli_presidi_runtime, "_attach_tenant_context", lambda *_a: None)
    monkeypatch.setattr(pct.tenant, "GestioneTenant", lambda **_k: object())
    giorno = iter([False, True])
    monkeypatch.setattr(integrita_documenti_runtime, "_inizia_il_giorno", lambda: next(giorno))
    controllati: list[str] = []
    monkeypatch.setattr(integrita_documenti_runtime, "controlla_studio_corrente",
                        lambda: controllati.append("x") or {"controllati": 3, "completo": True, "difetti": []})
    esito = integrita_documenti_runtime.esegui_controllo_notturno(app)
    assert controllati == ["x"] and esito["rinviati"] == ["secondo"]
    assert esito["status"] == "parziale" and "rinviati" in esito["message"]


def test_il_documento_ricaricato_gia_cifrato_ha_impronte_coerenti(tmp_path, chiave):
    from pct.document_crypto import decrypt_doc, encrypt_doc, impronta_contenuto
    from pct.integrita_documenti import diagnosi_file

    chiaro = b"%PDF-1.7 atto"
    gia_cifrato = encrypt_doc(chiaro)
    conservato = encrypt_doc(gia_cifrato)  # ricaricato: resta com'è, nessuna doppia cifratura
    assert conservato == gia_cifrato and decrypt_doc(conservato) == chiaro
    # hash_sha256 (byte conservati) è quella che il controllo notturno confronta con il disco.
    file = tmp_path / "atto.pdf"
    file.write_bytes(conservato)
    assert diagnosi_file(file, impronta_attesa=hashlib.sha256(conservato).hexdigest()) is None
    # hash_contenuto_sha256 è quella del contenuto in chiaro, non dei byte ricevuti (ancora cifrati).
    assert impronta_contenuto(gia_cifrato) == hashlib.sha256(chiaro).hexdigest()
    assert impronta_contenuto(chiaro) == hashlib.sha256(chiaro).hexdigest()
