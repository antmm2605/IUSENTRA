from pathlib import Path
from web.services.quickorganizer_progress import import_lock
from tests.test_applicazioni import _cfg_web, _crea_operatore, _login
from tests.test_quickorganizer_import import _write_package
from web.app import create_app
from web.services.quickorganizer_import import staging_root_for_anchor


def test_authenticated_import_selection_progress_original_and_reimport(tmp_path: Path):
    app = create_app({**_cfg_web(tmp_path / "studio"), "STORAGE_MODE_DEFAULT": "SQLITE"})
    _crea_operatore(app)
    source = _write_package(tmp_path / "package.zip")
    with app.test_client() as client:
        _login(client)
        with source.open("rb") as stream:
            response = client.post("/api/v1/ui/import/quickorganizer/anteprima", data={"pacchetto": (stream, "package.zip")})
        assert response.status_code == 200
        preview = response.get_json()
        import_id = preview["importId"]
        prefix = f"/api/v1/ui/import/quickorganizer/{import_id}"
        refreshed = client.get(prefix + "/anteprima")
        assert refreshed.status_code == 200
        assert refreshed.get_json()["analysis"]["inventory"]
        full_source = client.get(prefix + "/pacchetto")
        assert full_source.status_code == 200
        assert full_source.data == source.read_bytes()
        original = client.get(prefix + "/originale/0")
        assert original.status_code == 200
        assert original.data
        assert original.headers["Cache-Control"] == "private, no-store"
        payload = {"importId": import_id, "selection": {"matterIds": ["101"], "documents": False, "emails": True, "appointments": False, "unassigned": False}}
        root = staging_root_for_anchor(app.config["FASCICOLI_DB"])
        with import_lock(root / ".import-in-progress.lock"):
            busy = client.post("/api/v1/ui/import/quickorganizer/esegui", json=payload)
        assert busy.status_code == 409
        invalid_source = client.post("/api/v1/ui/import/quickorganizer/esegui", json={**payload, "sourceSha256": "0" * 64})
        assert invalid_source.status_code == 400
        imported = client.post("/api/v1/ui/import/quickorganizer/esegui", json=payload)
        assert imported.status_code == 200, imported.get_json()
        assert imported.get_json()["summary"]["documentsImported"] == 0
        assert imported.get_json()["summary"]["emailsImported"] == 1
        state = client.get(prefix + "/stato").get_json()
        assert state["status"] == "complete"
        elenco_lex = client.post("/api/assistente/context", json={"question": "Mostra i pacchetti di importazione pratiche"})
        assert elenco_lex.status_code == 200
        scheda_lex = elenco_lex.get_json()["lex_unified_chat"]["renderer_blocks"][0]
        assert scheda_lex["title"] == refreshed.get_json()["sourceName"]
        domanda_lex = scheda_lex["actions"][0]["prompt"]
        anteprima_lex = client.post("/api/assistente/context", json={"question": domanda_lex}).get_json()
        pacchetto_lex, stato_lex, _ = anteprima_lex["lex_unified_chat"]["renderer_blocks"]
        assert pacchetto_lex["actions"][0]["href"] == prefix + "/pacchetto"
        assert {"label": "Stato", "value": "Completata"} in stato_lex["fields"]
        repeated = client.post("/api/v1/ui/import/quickorganizer/esegui", json=payload)
        assert repeated.status_code == 200
        assert repeated.get_json()["summary"]["emailsImported"] == 0
        def lex(domanda):
            response = client.post("/api/assistente/context", json={"question": domanda})
            assert response.status_code == 200
            return response.get_json()

        azione_pratiche = next(a for a in pacchetto_lex["actions"] if a["label"] == "Mostra le pratiche")
        pratiche = lex(azione_pratiche["prompt"])["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "ID pratica", "value": "101"} in pratiche[0]["fields"]
        proposta_lex = lex(pratiche[0]["actions"][0]["prompt"])
        inventario = lex(f'Mostra l’inventario del pacchetto pratiche ID {import_id} con filtro "FILE"')
        file_lex = inventario["lex_unified_chat"]["renderer_blocks"][0]
        assert file_lex["actions"][0]["href"] == prefix + "/originale/0"
        assert {"label": "ID voce", "value": "FILE:0"} in file_lex["fields"]
        scheda = proposta_lex["lex_unified_chat"]["renderer_blocks"][0]
        assert {"label": "ID delle pratiche selezionate", "value": "101"} in scheda["fields"]
        conferma = scheda["actions"][-1]["prompt"]
        selettiva = lex(f"Importa pratiche ID 101 dal pacchetto ID {import_id} senza appuntamenti escludi TESTI:0")
        scheda_selettiva = selettiva["lex_unified_chat"]["renderer_blocks"][0]
        assert {"label": "Categorie escluse", "value": "appuntamenti"} in scheda_selettiva["fields"]
        assert {"label": "Voci escluse", "value": "TESTI:0"} in scheda_selettiva["fields"]
        esito_selettivo = lex(scheda_selettiva["actions"][-1]["prompt"])
        assert esito_selettivo["answer"] == "Importazione completata.", esito_selettivo["answer"]
        assert {"label": "Documenti importati", "value": "0"} in esito_selettivo["lex_unified_chat"]["renderer_blocks"][0]["fields"]
        esito_lex = lex(conferma)
        assert esito_lex["answer"] == "Importazione completata.", esito_lex["answer"]
        riepilogo = esito_lex["lex_unified_chat"]["renderer_blocks"][0]
        assert {"label": "Documenti importati", "value": "1"} in riepilogo["fields"]
        assert "non è disponibile" in lex(conferma)["answer"]

        import base64
        import json
        from hashlib import sha256

        originale_lex = source.read_bytes()
        allegato = {"id": "a" * 32, "name": "pacchetto.zip", "archive_sha256": sha256(originale_lex).hexdigest()}

        def chat(domanda, **dati):
            response = client.post("/api/assistente/chat", json={"messages": [{"role": "user", "content": domanda}], **dati})
            assert response.status_code == 200
            evento = next(riga for riga in response.get_data(as_text=True).splitlines() if riga.startswith("data: {"))
            return json.loads(evento[6:])["payload"]

        anteprima_carica = chat("Carica il pacchetto pratiche allegato", archive_attachments=[allegato])
        conferma_carica = anteprima_carica["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]
        assert "non coincide" in chat(conferma_carica, archive_file="YWx0cm8=")["answer"]
        caricato = chat(conferma_carica, archive_file=base64.b64encode(originale_lex).decode("ascii"))
        scheda_caricato = caricato["lex_unified_chat"]["renderer_blocks"][0]
        assert {"label": "Pratiche", "value": "1"} in scheda_caricato["fields"]
        assert client.get(scheda_caricato["actions"][0]["href"]).data == originale_lex
        assert "non è più disponibile" in chat(conferma_carica)["answer"]

    with app.test_client() as anonymous:
        response = anonymous.get(prefix + "/originale/0")
        assert response.status_code in (302, 401, 403)

    other_app = create_app({**_cfg_web(tmp_path / "other-studio"), "STORAGE_MODE_DEFAULT": "SQLITE"})
    _crea_operatore(other_app)
    with other_app.test_client() as other:
        _login(other)
        for endpoint in ("/originale/0", "/pacchetto", "/anteprima"):
            denied = other.get(prefix + endpoint)
            assert denied.status_code == 400
        other_state = other.get(prefix + "/stato").get_json()
        assert other_state["status"] == "idle"


def test_lex_associa_originale_non_collegato_e_verifica_i_byte(tmp_path):
    import zipfile

    from pct.document_crypto import decrypt_doc

    app = create_app({**_cfg_web(tmp_path / "studio"), "STORAGE_MODE_DEFAULT": "SQLITE"})
    _crea_operatore(app)
    source = _write_package(tmp_path / "package.zip")
    contenuto = b"%PDF-1.4\nOriginale libero del collaudo"
    with zipfile.ZipFile(source, "a") as archive:
        archive.writestr("ATTI/originale-libero.pdf", contenuto)

    with app.test_client() as client:
        _login(client)

        def lex(domanda):
            response = client.post("/api/assistente/context", json={"question": domanda})
            assert response.status_code == 200
            return response.get_json()

        with source.open("rb") as stream:
            preview = client.post("/api/v1/ui/import/quickorganizer/anteprima",
                                  data={"pacchetto": (stream, "package.zip")}).get_json()
        import_id = preview["importId"]
        risposta = lex(f'Mostra l’inventario del pacchetto pratiche ID {import_id} con filtro "originale-libero.pdf"')
        file = risposta["lex_unified_chat"]["renderer_blocks"][0]
        campi = {f["label"]: f["value"] for f in file["fields"]}
        assert campi["Associato a una pratica"] == "No"
        file_id = campi["ID voce"]

        rifiuto = lex(f"Importa pratiche ID 101 dal pacchetto ID {import_id} associa {file_id}=999")
        assert "pratica selezionata" in rifiuto["answer"]
        comando = f"Importa pratiche ID 101 dal pacchetto ID {import_id} associa {file_id}=101"
        proposta = lex(comando)["lex_unified_chat"]["renderer_blocks"][0]
        assert {"label": "Originali da associare", "value": f"{file_id} → pratica 101"} in proposta["fields"]
        stato = client.get(f"/api/v1/ui/import/quickorganizer/{import_id}/stato").get_json()
        assert stato["status"] == "idle"
        esito = lex(proposta["actions"][-1]["prompt"])
        assert esito["answer"] == "Importazione completata."
        risultato = esito["lex_unified_chat"]["renderer_blocks"][0]
        assert {"label": "Originali associati e salvati", "value": "1"} in risultato["fields"]
        url_fascicolo = risultato["actions"][0]["href"]
        percorso_fascicolo = Path(app.config["FASCICOLI_DOCS"]) / url_fascicolo.rsplit("/", 1)[-1]
        assert contenuto in [decrypt_doc(p.read_bytes()) for p in percorso_fascicolo.rglob("*.pdf")]
        ripetizione = lex(comando)["lex_unified_chat"]["renderer_blocks"][0]
        esito_ripetuto = lex(ripetizione["actions"][-1]["prompt"])
        assert {"label": "Originali già presenti", "value": "1"} in esito_ripetuto["lex_unified_chat"]["renderer_blocks"][0]["fields"]


def test_lex_recupera_originale_da_identita_e_rg(tmp_path):
    import json
    import zipfile

    from pct.document_crypto import decrypt_doc

    app = create_app({**_cfg_web(tmp_path / "studio"), "STORAGE_MODE_DEFAULT": "SQLITE"})
    _crea_operatore(app)
    source = _write_package(tmp_path / "source.zip")
    rebuilt = tmp_path / "recupero.zip"
    originale = br"{\rtf1\ansi Rossi Mario, c.f. RSSMRA80A01H501U. Tribunale di Milano. R.G. 1234/2025.}"
    incerto = br"{\rtf1\ansi Promemoria senza riferimenti a pratiche o persone.}"
    with zipfile.ZipFile(source) as source_zip, zipfile.ZipFile(rebuilt, "w") as archive:
        payload = json.loads(source_zip.read("quickorganizer-export.json"))
        payload["tables"]["NOMI"][0]["CODICE_FISCALE"] = "RSSMRA80A01H501U"
        for name in source_zip.namelist():
            archive.writestr(name, json.dumps(payload) if name == "quickorganizer-export.json" else source_zip.read(name))
        archive.writestr("ATTI/originale-con-riferimenti.rtf", originale)
        archive.writestr("ATTI/originale-incerto.rtf", incerto)

    with app.test_client() as client:
        _login(client)

        def lex(domanda):
            response = client.post("/api/assistente/context", json={"question": domanda})
            assert response.status_code == 200
            return response.get_json()

        with rebuilt.open("rb") as stream:
            preview = client.post("/api/v1/ui/import/quickorganizer/anteprima",
                                  data={"pacchetto": (stream, "recupero.zip")}).get_json()
        import_id = preview["importId"]
        scheda = lex(f"Mostra l’anteprima del pacchetto pratiche ID {import_id}")["lex_unified_chat"]["renderer_blocks"][0]
        azione = next(a for a in scheda["actions"] if "analisi degli originali" in a["label"])
        proposta = lex(azione["prompt"])["lex_unified_chat"]["renderer_blocks"][0]
        assert any(campo["value"] == "Analizza il contenuto per individuare la destinazione" for campo in proposta["fields"])
        esito = lex(proposta["actions"][-1]["prompt"])
        assert esito["answer"] == "Importazione parziale completata."
        risultato, pendente, _ = esito["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "Originali associati e salvati", "value": "1"} in risultato["fields"]
        assert {"label": "Originali da verificare", "value": "1"} in risultato["fields"]
        assert pendente["title"] == "originale-incerto.rtf"
        percorso = Path(app.config["FASCICOLI_DOCS"]) / risultato["actions"][0]["href"].rsplit("/", 1)[-1]
        salvati = [decrypt_doc(p.read_bytes()) for p in percorso.rglob("*.rtf")]
        assert salvati == [originale]


def test_lex_propone_caricamento_a_blocchi_e_apre_anteprima(tmp_path, monkeypatch):
    import io
    import json
    import zipfile

    from web.blueprints import api_v1_react

    dimensione_blocco = 8 * 1024 * 1024
    monkeypatch.setattr(api_v1_react, "_STUDIO_TELEMATICO_CHUNK_SIZE_BYTES", dimensione_blocco)
    app = create_app({**_cfg_web(tmp_path / "studio"), "STORAGE_MODE_DEFAULT": "SQLITE"})
    _crea_operatore(app)
    source = _write_package(tmp_path / "grande.zip")
    with zipfile.ZipFile(source, "a") as archive:
        archive.writestr("contenuto-dimensione-test.bin", b"x" * (13 * 1024 * 1024), zipfile.ZIP_STORED)
    contenuto = source.read_bytes()

    with app.test_client() as client:
        _login(client)
        response = client.post("/api/assistente/chat", json={
            "messages": [{"role": "user", "content": "Carica il pacchetto pratiche allegato"}],
            "archive_attachments": [{"id": "a" * 32, "name": source.name, "size_bytes": len(contenuto)}],
        })
        evento = next(riga for riga in response.get_data(as_text=True).splitlines() if riga.startswith("data: {"))
        scheda = json.loads(evento[6:])["payload"]["lex_unified_chat"]["renderer_blocks"][0]
        assert scheda["actions"][0]["prompt"] == "Conferma caricamento a blocchi del pacchetto pratiche " + "a" * 32
        assert scheda["actions"][0]["requires_confirmation"]

        base = "/api/v1/ui/import/quickorganizer/upload-session"
        sessione = client.post(base, json={"filename": source.name, "totalSize": len(contenuto)}).get_json()
        assert sessione["ok"] and sessione["totalChunks"] == 2
        url = f"{base}/{sessione['uploadId']}"
        for index in range(sessione["totalChunks"]):
            inizio = index * dimensione_blocco
            blocco = contenuto[inizio:inizio + dimensione_blocco]
            risposta = client.post(url + "/chunk", data={
                "index": str(index), "totalChunks": "2", "chunk": (io.BytesIO(blocco), source.name),
            })
            assert risposta.get_json()["ok"]
        esito = client.post(url + "/completa", json={"totalChunks": 2}).get_json()
        assert esito["ok"], esito
        domanda = f"Mostra l’anteprima del pacchetto pratiche ID {esito['importId']}"
        anteprima = client.post("/api/assistente/context", json={"question": domanda}).get_json()
        scheda = anteprima["lex_unified_chat"]["renderer_blocks"][0]
        assert {"label": "Pratiche", "value": "1"} in scheda["fields"]
        assert client.get(scheda["actions"][0]["href"]).data == contenuto


def test_lex_prepara_pacchetto_dal_pc_e_consulta_lo_stato(tmp_path):
    import re
    from urllib.parse import urlsplit

    app = create_app({**_cfg_web(tmp_path / "studio"), "STORAGE_MODE_DEFAULT": "SQLITE"})
    _crea_operatore(app)

    with app.test_client() as client:
        _login(client)

        def lex(domanda):
            response = client.post("/api/assistente/context", json={"question": domanda})
            assert response.status_code == 200
            return response.get_json()["lex_unified_chat"]["renderer_blocks"][0]

        scheda = lex("Prepara un pacchetto pratiche dal PC")
        campi = {f["label"]: f["value"] for f in scheda["fields"]}
        assert campi["Stato"] == "In attesa sul PC"
        download = scheda["actions"][0]["href"]
        assert download.startswith("/") and "token=" not in download
        sessione = campi["ID preparazione"]
        avviatore = client.get(download)
        assert avviatore.status_code == 200
        assert avviatore.headers["Cache-Control"] == "private, no-store"
        match = re.search(rb'set "TOKEN=([a-zA-Z0-9_-]+)"', avviatore.data)
        assert match is not None
        token = match[1].decode()
        assert token not in str(scheda)
        negato = client.get(urlsplit(download).path + "?lex=" + "0" * 24)
        assert negato.status_code == 403
        progress = client.post(
            f"/api/v1/ui/import/quickorganizer/preparazione/{sessione}/stato",
            headers={"X-IUSENTRA-Auto-Import-Token": token},
            json={"status": "packing", "progress": 35, "detail": "Raccolta file di prova"},
        )
        assert progress.status_code == 200
        aggiornato = lex(scheda["actions"][1]["prompt"])
        assert {"label": "Stato", "value": "Creazione archivio"} in aggiornato["fields"]
        assert {"label": "Avanzamento", "value": "35%"} in aggiornato["fields"]
