"""Test per il sistema di backup professionale."""

import json
import zipfile
from pathlib import Path

import pytest

# Verifica disponibilità crittografia
import subprocess, sys
_res = subprocess.run(
    [sys.executable, "-c",
     "from cryptography.hazmat.primitives.ciphers.aead import AESGCM"],
    capture_output=True
)
_CRYPTO_OK = _res.returncode == 0

skip_crypto = pytest.mark.skipif(
    not _CRYPTO_OK,
    reason="cryptography/cffi non disponibile in questo ambiente"
)

from pct.backup import (
    GestioneBackup,
    TipoBackup,
    StatoBackup,
    FrequenzaBackup,
    ConfigBackup,
    RecordBackup,
    _sha256_file,
)


@pytest.fixture
def dati(tmp_path):
    """Crea file di dati di test."""
    agenda = tmp_path / "agenda.json"
    agenda.write_text('{"appuntamenti": []}', encoding="utf-8")
    clienti = tmp_path / "clienti.json"
    clienti.write_text('{"clienti": []}', encoding="utf-8")
    docs = tmp_path / "documenti"
    docs.mkdir()
    (docs / "doc1.pdf").write_bytes(b"%PDF-1.4 test")
    (docs / "doc2.pdf").write_bytes(b"%PDF-1.4 altro")
    return {
        "agenda": str(agenda),
        "clienti": str(clienti),
        "documenti": str(docs),
    }


@pytest.fixture
def gb(tmp_path, dati):
    return GestioneBackup(
        directory_backup=str(tmp_path / "backup"),
        percorsi_dati=dati,
    )


# ------------------------------------------------------------------ Backup

def test_backup_completo(gb):
    record = gb.esegui_backup(tipo=TipoBackup.COMPLETO, nota="test")
    assert record.stato == StatoBackup.OK
    assert record.num_file > 0
    assert Path(record.percorso_file).exists()
    assert record.hash_file != ""
    assert record.nota == "test"
    assert record.tipo == TipoBackup.COMPLETO


def test_backup_crea_zip_valido(gb):
    record = gb.esegui_backup()
    with zipfile.ZipFile(record.percorso_file, "r") as zf:
        nomi = zf.namelist()
    assert "_manifest.json" in nomi
    assert "_meta.json" in nomi


def test_backup_contiene_tutti_file(gb):
    record = gb.esegui_backup()
    with zipfile.ZipFile(record.percorso_file, "r") as zf:
        nomi = zf.namelist()
    # almeno i JSON dei dati
    assert any("agenda" in n for n in nomi)
    assert any("clienti" in n for n in nomi)


def test_backup_incrementale(gb):
    gb.esegui_backup(tipo=TipoBackup.COMPLETO)
    record = gb.esegui_backup(tipo=TipoBackup.INCREMENTALE)
    assert record.tipo == TipoBackup.INCREMENTALE
    assert record.backup_base_id != ""


def test_backup_componenti_selettivi(gb):
    record = gb.esegui_backup(componenti=["agenda"])
    assert "agenda" in record.componenti
    # solo componenti selezionati
    assert len(record.componenti) == 1


def test_backup_salvato_nel_registro(gb):
    gb.esegui_backup()
    assert len(gb.tutti()) == 1


# ------------------------------------------------------------------ Rotazione

def test_rotazione(tmp_path, dati):
    gb = GestioneBackup(
        directory_backup=str(tmp_path / "backup"),
        percorsi_dati=dati,
    )
    gb._config.max_backup = 3
    for _ in range(5):
        gb.esegui_backup()
    ok_records = [r for r in gb.tutti() if r.stato == StatoBackup.OK]
    assert len(ok_records) <= 3


# ------------------------------------------------------------------ Verifica integrità

def test_verifica_integrita_ok(gb):
    record = gb.esegui_backup()
    ris = gb.verifica_integrita(record.id)
    assert ris["ok"] is True


def test_verifica_integrita_corrotto(gb):
    record = gb.esegui_backup()
    # Corrompi il file
    p = Path(record.percorso_file)
    p.write_bytes(p.read_bytes() + b"CORROTTO")
    ris = gb.verifica_integrita(record.id)
    assert ris["ok"] is False


# ------------------------------------------------------------------ Ripristino

def test_ripristina_completo(gb, tmp_path):
    record = gb.esegui_backup()
    dest = str(tmp_path / "restore")
    ris = gb.ripristina(record.id, dest)
    assert ris["file_ripristinati"] > 0
    assert len(ris["errori"]) == 0


def test_ripristina_file_esistono(gb, tmp_path):
    record = gb.esegui_backup()
    dest = str(tmp_path / "restore2")
    gb.ripristina(record.id, dest)
    # Verifica che almeno un file sia stato estratto
    dest_path = Path(dest)
    extracted = list(dest_path.rglob("*"))
    assert any(f.is_file() for f in extracted)


def test_ripristina_componente_selettivo(gb, tmp_path):
    record = gb.esegui_backup(componenti=["agenda", "clienti"])
    dest = str(tmp_path / "restore_sel")
    ris = gb.ripristina(record.id, dest, componenti=["agenda"])
    assert ris["file_ripristinati"] >= 1


def test_ripristina_senza_sovrascrittura(gb, tmp_path):
    record = gb.esegui_backup()
    dest = str(tmp_path / "restore_noow")
    # Prima volta: ok
    ris1 = gb.ripristina(record.id, dest)
    # Seconda volta senza sovrascrivi: file saltati
    ris2 = gb.ripristina(record.id, dest, sovrascrivi=False)
    assert ris2["file_saltati"] > 0


def test_ripristina_con_sovrascrittura(gb, tmp_path):
    record = gb.esegui_backup()
    dest = str(tmp_path / "restore_ow")
    gb.ripristina(record.id, dest)
    ris2 = gb.ripristina(record.id, dest, sovrascrivi=True)
    assert ris2["file_ripristinati"] > 0


def test_ripristina_backup_inesistente(gb, tmp_path):
    with pytest.raises(ValueError):
        gb.ripristina("nonexistent-id", str(tmp_path / "dest"))


# ------------------------------------------------------------------ Cifratura

@skip_crypto
def test_backup_cifrato(gb, tmp_path):
    record = gb.esegui_backup(password="segreta123")
    assert record.cifrato is True
    p = Path(record.percorso_file)
    assert p.suffix == ".enc"
    assert p.exists()


@skip_crypto
def test_ripristina_cifrato(gb, tmp_path):
    record = gb.esegui_backup(password="segreta123")
    dest = str(tmp_path / "restore_enc")
    ris = gb.ripristina(record.id, dest, password="segreta123")
    assert ris["file_ripristinati"] > 0


@skip_crypto
def test_ripristina_cifrato_senza_password_errore(gb, tmp_path):
    record = gb.esegui_backup(password="segreta123")
    dest = str(tmp_path / "restore_nopass")
    with pytest.raises(ValueError, match="password"):
        gb.ripristina(record.id, dest)


@skip_crypto
def test_ripristina_cifrato_password_sbagliata(gb, tmp_path):
    record = gb.esegui_backup(password="corretta")
    dest = str(tmp_path / "restore_wrongpass")
    with pytest.raises(Exception):
        gb.ripristina(record.id, dest, password="sbagliata")


# ------------------------------------------------------------------ Eliminazione

def test_elimina_backup(gb):
    record = gb.esegui_backup()
    p = Path(record.percorso_file)
    gb.elimina(record.id)
    assert gb.get(record.id) is None
    assert not p.exists()


def test_elimina_inesistente(gb):
    with pytest.raises(ValueError):
        gb.elimina("nonexistent")


# ------------------------------------------------------------------ Query

def test_tutti_ordine_decrescente(gb):
    gb.esegui_backup(nota="primo")
    gb.esegui_backup(nota="secondo")
    records = gb.tutti()
    assert records[0].nota == "secondo"


def test_ultimo_backup(gb):
    assert gb.ultimo() is None
    gb.esegui_backup()
    assert gb.ultimo() is not None


def test_get_backup(gb):
    record = gb.esegui_backup()
    trovato = gb.get(record.id)
    assert trovato is not None
    assert trovato.id == record.id


# ------------------------------------------------------------------ Persistenza

def test_registro_persistito(tmp_path, dati):
    bk_dir = str(tmp_path / "backup")
    gb1 = GestioneBackup(directory_backup=bk_dir, percorsi_dati=dati)
    gb1.esegui_backup()
    gb2 = GestioneBackup(directory_backup=bk_dir, percorsi_dati=dati)
    assert len(gb2.tutti()) == 1


# ------------------------------------------------------------------ Statistiche

def test_statistiche(gb):
    gb.esegui_backup()
    stats = gb.statistiche()
    assert stats["totale"] == 1
    assert stats["ok"] == 1
    assert stats["falliti"] == 0
    assert stats["dimensione_totale_bytes"] > 0
    assert stats["ultimo"] is not None


def test_rotazione_conserva_la_base_di_un_incrementale(gb):
    gb.config.max_backup = 1
    base = gb.esegui_backup(tipo=TipoBackup.COMPLETO)
    anteprima = gb.copie_da_ruotare(TipoBackup.INCREMENTALE)
    incremento = gb.esegui_backup(tipo=TipoBackup.INCREMENTALE)

    assert anteprima == []
    assert incremento.backup_base_id == base.id
    assert {record.id for record in gb.tutti()} == {base.id, incremento.id}
    with pytest.raises(ValueError, match="base di un backup incrementale"):
        gb.elimina(base.id)
    assert Path(base.percorso_file).is_file()
    gb.elimina(incremento.id)
    gb.elimina(base.id)
    assert gb.tutti() == []


def test_ricostruzione_incrementale_usa_base_compatibile_e_delta(tmp_path, dati):
    import os

    gb = GestioneBackup(directory_backup=str(tmp_path / "archivio"), percorsi_dati=dati)
    nome_dati = next(iter(dati))
    percorso = Path(dati[nome_dati])
    percorso.write_text("Versione base", encoding="utf-8")
    base = gb.esegui_backup(tipo=TipoBackup.COMPLETO)
    altro = next(chiave for chiave in dati if chiave != nome_dati)
    gb.esegui_backup(tipo=TipoBackup.COMPLETO, componenti=[altro])
    percorso.write_text("Versione incrementale", encoding="utf-8")
    futuro = percorso.stat().st_mtime + 60
    os.utime(percorso, (futuro, futuro))

    delta = gb.esegui_backup(tipo=TipoBackup.INCREMENTALE)
    assert delta.backup_base_id == base.id
    root = tmp_path / "ricostruzione"
    risultato = gb.ripristina(delta.id, str(root), includi_base=True)
    assert not risultato["errori"]
    assert (root / nome_dati / percorso.name).read_text(encoding="utf-8") == "Versione incrementale"
    assert (root / altro).is_dir()

    with Path(base.percorso_file).open("ab") as copia:
        copia.write(b"alterazione sintetica")
    rifiutata = tmp_path / "non-estratto"
    with pytest.raises(ValueError, match="Integrità"):
        gb.ripristina(delta.id, str(rifiutata), includi_base=True)
    assert not rifiutata.exists()


def test_lex_backup_reale_conferme_verifica_e_ripristino_isolato(gb, tmp_path, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock

    from flask import Flask, g, session

    from lex.http_backup import (
        backup_http_payload, crea_backup_http_payload, elimina_backup_http_payload, ripristina_backup_http_payload,
    )
    from web.services.react_backup_bridge import cartella_ripristini

    app = Flask(__name__)
    app.secret_key = "solo-collaudo"
    app.extensions["core_runtime"] = {"get_backup": lambda: gb}
    audit = Mock()
    monkeypatch.setattr("web.helpers.get_utenti", lambda: audit)
    monkeypatch.setattr("web.services.registro_letture_runtime.percorso_registro", lambda: tmp_path / "registro.json")
    app.config["IUSENTRA_DISABLE_BACKUP_JOBS"] = "0"

    def blocchi(payload):
        return payload["lex_unified_chat"]["renderer_blocks"]

    def conferma(payload):
        azione = blocchi(payload)[0]["actions"][0]
        assert azione["requires_confirmation"]
        return azione["prompt"]

    with app.test_request_context():
        permessi = {"backup.leggi", "backup.esegui"}
        g.utente_corrente = SimpleNamespace(id="operatore", username="prova", ha_permesso=permessi.__contains__)
        session["tenant_slug"] = "studio-prova"
        assert "Nessuna copia" in backup_http_payload("Elenca i backup")["answer"]
        assert "Nessuna esecuzione pianificata" in backup_http_payload("Mostra l’ultimo backup automatico")["answer"]
        assert blocchi(backup_http_payload("Mostra la programmazione dei backup"))[0]["title"] == "Programmazione backup"
        assert blocchi(backup_http_payload("Mostra lo stato dei backup"))[0]["title"] == "Stato dell’archivio backup"
        assert "componente disponibile" in crea_backup_http_payload("Crea un backup per inesistente")["answer"]
        assert "senza markup" in crea_backup_http_payload('Crea un backup per agenda con nota "<rifiuta>"')["answer"]

        crea = conferma(crea_backup_http_payload("Crea un backup completo per agenda e clienti con nota “Collaudo”"))
        assert gb.tutti() == []
        session["tenant_slug"] = "studio-diverso"
        assert "non è più valida" in crea_backup_http_payload(crea)["answer"]
        session["tenant_slug"] = "studio-prova"
        assert blocchi(crea_backup_http_payload(crea))[0]["title"].endswith(".zip")
        [base] = gb.tutti()
        assert base.stato is StatoBackup.OK
        assert set(base.componenti) == {"agenda", "clienti"}
        assert base.nota == "Collaudo"
        assert "non è più valida" in crea_backup_http_payload(crea)["answer"]

        base_id = f"backup id {base.id}"
        assert blocchi(backup_http_payload("Elenca i backup tipo completo stato completato"))[0]["title"] == Path(base.percorso_file).name
        assert "contiene 1 pagine" in backup_http_payload("Elenca i backup pagina 2")["answer"]
        assert "Nessuna copia" in backup_http_payload("Elenca i backup stato fallito")["answer"]
        assert blocchi(backup_http_payload(f"Scarica il {base_id}"))[0]["actions"][0]["href"].endswith(f"/{base.id}/scarica")
        assert "Nessuna copia" in backup_http_payload("Scarica il backup id ignoto")["answer"]

        verifica = conferma(backup_http_payload(f"Verifica l’integrità del {base_id}"))
        permessi.remove("backup.esegui")
        assert "non consente di verificare" in backup_http_payload(verifica)["answer"]
        permessi.add("backup.esegui")
        assert "backup integro" in backup_http_payload(verifica)["answer"]
        assert "non è più valida" in backup_http_payload(verifica)["answer"]

        agenda = tmp_path / "agenda.json"
        agenda.write_text('{"appuntamenti": [{"titolo": "Modifica di prova"}]}', encoding="utf-8")
        incrementale = gb.esegui_backup(tipo=TipoBackup.INCREMENTALE, componenti=["agenda"])
        assert incrementale.backup_base_id == base.id
        assert "base di un backup incrementale" in elimina_backup_http_payload(f"Elimina il {base_id}")["answer"]
        assert "componenti registrati" in ripristina_backup_http_payload(
            f"Ripristina il backup id {incrementale.id} per documenti"
        )["answer"]
        comando = f"Ricostruisci il backup id {incrementale.id} per agenda nella cartella collaudo"
        bozza = ripristina_backup_http_payload(comando)
        assert {"label": "ID copia completa di base", "value": base.id} in blocchi(bozza)[0]["fields"]
        cartella = cartella_ripristini(gb) / "collaudo"
        ripristina = conferma(bozza)
        assert not cartella.exists()
        assert "ripristino" in ripristina_backup_http_payload(ripristina)["answer"].casefold()
        [copia] = list(cartella.rglob("agenda.json"))
        assert copia.read_bytes() == agenda.read_bytes()
        assert "non è più valida" in ripristina_backup_http_payload(ripristina)["answer"]

        elimina = conferma(elimina_backup_http_payload(f"Elimina il backup id {incrementale.id}"))
        assert Path(incrementale.percorso_file).is_file()
        assert "eliminat" in elimina_backup_http_payload(elimina)["answer"]
        assert not Path(incrementale.percorso_file).exists()
        assert Path(base.percorso_file).exists()
        assert audit.registra_evento.call_count == 4

        assert all(handler("Apri l’agenda") is None for handler in (
            backup_http_payload, crea_backup_http_payload, elimina_backup_http_payload, ripristina_backup_http_payload,
        ))
        pianificato = gb.esegui_backup(componenti=["clienti"], giorno_pianificato="2026-03-08")
        ultimo = blocchi(backup_http_payload("Mostra l’ultimo backup automatico"))[0]
        assert ultimo["title"] == Path(pianificato.percorso_file).name
        assert {"label": "Giorno pianificato", "value": "2026-03-08"} in ultimo["fields"]

        percorso = Path(pianificato.percorso_file)
        controllo = conferma(backup_http_payload(f"Verifica il backup id {pianificato.id}"))
        percorso.write_bytes(percorso.read_bytes() + b"anomalia di prova")
        assert "è cambiata" in backup_http_payload(controllo)["answer"]
        controllo = conferma(backup_http_payload(f"Verifica il backup id {pianificato.id}"))
        assert "anomalia" in backup_http_payload(controllo)["answer"]
        assert gb.get(pianificato.id).stato is StatoBackup.CORROTTO
        assert "non risulta integra" in ripristina_backup_http_payload(f"Ripristina il backup id {pianificato.id}")["answer"]
        assert "Nessuna copia" in ripristina_backup_http_payload("Ripristina il backup id ignoto")["answer"]
        assert "Nessuna copia" in elimina_backup_http_payload("Elimina il backup id ignoto")["answer"]

        app.config["IUSENTRA_DISABLE_BACKUP_JOBS"] = "1"
        assert "disattivata" in crea_backup_http_payload("Crea un backup")["answer"]
        permessi.clear()
        assert "non consente" in backup_http_payload("Elenca i backup")["answer"]
        assert "non consente" in crea_backup_http_payload("Crea un backup")["answer"]
        assert "non consente" in ripristina_backup_http_payload(f"Ripristina il {base_id}")["answer"]
        assert "non consente" in elimina_backup_http_payload(f"Elimina il {base_id}")["answer"]
