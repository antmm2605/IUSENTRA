"""Rotte storiche dei backup: permessi, ripristino confinato e niente uscita dalla cartella."""

from __future__ import annotations

import zipfile
from pathlib import Path

from pct.auth import RuoloUtente
from pct.backup import GestioneBackup, TipoBackup
from tests.test_topbar_operational_api import _cfg_web, _create_user, _login
from web.app import create_app

JSON = {"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"}


def _app(tmp_path: Path):
    cfg = _cfg_web(tmp_path)
    cfg["BACKUP_DIR"] = str(tmp_path / "backup")
    app = create_app(cfg)
    _create_user(app, "admin2", "Admin12345!")
    _create_user(app, "segreteria", "Segreteria123!", ruolo=RuoloUtente.SEGRETERIA)
    Path(app.config["AGENDA_DB"]).parent.mkdir(parents=True, exist_ok=True)
    Path(app.config["AGENDA_DB"]).write_text("[]", encoding="utf-8")
    manager = GestioneBackup(directory_backup=cfg["BACKUP_DIR"], percorsi_dati={"agenda": app.config["AGENDA_DB"]})
    record = manager.esegui_backup(tipo=TipoBackup.COMPLETO)
    return app, record.id


def test_segreteria_non_scarica_ne_elimina_ne_ripristina(tmp_path):
    app, id_bk = _app(tmp_path)
    esterna = tmp_path / "fuori"
    with app.test_client() as client:
        _login(client, "segreteria", "Segreteria123!")
        assert client.get(f"/backup/{id_bk}/scarica", headers=JSON).status_code == 403
        assert client.post(f"/backup/{id_bk}/elimina", headers=JSON).status_code == 403
        assert client.post(f"/backup/{id_bk}/verifica", headers=JSON).status_code == 403
        assert client.post("/backup/esegui", headers=JSON).status_code == 403
        assert client.post(f"/backup/{id_bk}/ripristina", data={"destinazione": str(esterna)}, headers=JSON).status_code == 403
        assert client.get("/api/backup/statistiche").status_code == 403
    assert not esterna.exists()
    assert (tmp_path / "backup").exists() and any((tmp_path / "backup").glob("*.zip"))


def test_ripristino_storico_resta_nella_cartella_dei_ripristini(tmp_path):
    app, id_bk = _app(tmp_path)
    esterna = tmp_path / "fuori"
    with app.test_client() as client:
        _login(client, "admin2", "Admin12345!")
        risposta = client.post(f"/backup/{id_bk}/ripristina", data={"destinazione": str(esterna)})
        assert risposta.status_code == 302
        scarico = client.get(f"/backup/{id_bk}/scarica")
        assert scarico.status_code == 200
    assert not esterna.exists()
    assert (tmp_path / "ripristini" / "fuori").is_dir()


def test_ripristino_ignora_voci_dello_zip_che_escono_dalla_cartella(tmp_path):
    dati = tmp_path / "agenda.json"
    dati.write_text("[]", encoding="utf-8")
    manager = GestioneBackup(directory_backup=str(tmp_path / "backup"), percorsi_dati={"agenda": str(dati)})
    record = manager.esegui_backup(tipo=TipoBackup.COMPLETO)
    percorso = Path(record.percorso_file)
    with zipfile.ZipFile(percorso, "a") as zf:
        zf.writestr("../evaso.txt", "non deve uscire")
    from pct.backup import _sha256_file

    record.hash_file = _sha256_file(percorso)
    manager._salva_registro()
    esito = manager.ripristina(record.id, str(tmp_path / "ripristini" / "prova"))
    assert not (tmp_path / "ripristini" / "evaso.txt").exists()
    assert any("fuori dalla cartella" in e["errore"] for e in esito["errori"])


def test_lex_filtra_e_verifica_backup_dal_registro(tmp_path):
    import json

    app, id_bk = _app(tmp_path)
    app.config["IUSENTRA_DISABLE_BACKUP_JOBS"] = "0"

    def chat(client, domanda):
        stream = client.post("/api/assistente/chat", json={"messages": [{"role": "user", "content": domanda}]}, headers=JSON)
        assert stream.status_code == 200
        evento = next(riga for riga in stream.get_data(as_text=True).splitlines() if riga.startswith("data: {"))
        return json.loads(evento[6:])["payload"]

    with app.test_client() as client:
        _login(client, "admin2", "Admin12345!")
        assert "Nessuna copia" in chat(client, "Mostra i backup tipo incrementale")["answer"]
        elenco = chat(client, "Mostra i backup tipo completo stato completato")
        scheda = elenco["lex_unified_chat"]["renderer_blocks"][0]
        assert {"label": "ID backup", "value": id_bk} in scheda["fields"]
        azione = next(voce["prompt"] for voce in scheda["actions"] if voce["label"] == "Verifica integrità")
        proposta = chat(client, azione)
        conferma = proposta["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]
        esito = chat(client, conferma)
        assert esito["lex_unified_chat"]["renderer_blocks"][0]["title"] == "Verifica integrità backup"
        destinazione = tmp_path / "ripristini" / "verifica-lex"
        sorgente = Path(app.config["AGENDA_DB"])
        prima = sorgente.read_bytes()
        proposta = chat(client, f"Ripristina il backup ID {id_bk} nella cartella verifica-lex")
        scheda = proposta["lex_unified_chat"]["renderer_blocks"][0]
        assert {"label": "Cartella", "value": "ripristini/verifica-lex"} in scheda["fields"]
        assert not destinazione.exists()
        conferma = scheda["actions"][0]["prompt"]
        esito = chat(client, conferma)
        assert esito["lex_unified_chat"]["renderer_blocks"][0]["title"] == "Ripristino backup"
        assert destinazione.is_dir()
        assert any(file.read_bytes() == prima for file in destinazione.rglob("*") if file.is_file())
        assert sorgente.read_bytes() == prima
        assert "non è più valida" in chat(client, conferma)["answer"]
    with app.test_client() as client:
        _login(client, "segreteria", "Segreteria123!")
        assert "non consente" in chat(client, "Mostra i backup tipo completo")["answer"]
