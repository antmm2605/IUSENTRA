from __future__ import annotations

import json
import io
import sqlite3
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from pct.clienti import GestioneClienti, TipoCliente
from pct.fascicoli import GestioneFascicoli, TipoFascicolo
from tests.test_applicazioni import _crea_operatore, _login
from tests.test_web_bootstrap import _cfg_web, _write_studio_config
from web.app import create_app


def _app(tmp_path: Path):
    _write_studio_config(tmp_path / "config" / "studio.json")
    app = create_app(_cfg_web(tmp_path))
    app.config["API_KEY"] = "client-portal-test-key"
    return app


def _seed_cliente_fascicolo(app):
    with app.app_context():
        clienti = GestioneClienti(db_path=app.config["CLIENTI_DB"])
        cliente = clienti.nuovo(
            tipo=TipoCliente.PERSONA_FISICA,
            nome="Mario",
            cognome="Rossi",
            codice_fiscale="RSSMRA80A01H501U",
        )
        clienti.aggiorna_recapiti(cliente.id, email="mario.rossi@example.it", cellulare="3331234567")
        fascicoli = GestioneFascicoli(
            db_path=app.config["FASCICOLI_DB"],
            documents_dir=app.config["FASCICOLI_DOCS"],
            archive_dir=app.config["FASCICOLI_ARCH"],
        )
        fascicolo = fascicoli.nuovo(
            "Pratica responsabilità contrattuale",
            TipoFascicolo.CIVILE,
            id_cliente=cliente.id,
            nome_cliente=cliente.nome_completo,
        )
    return cliente, fascicolo


def _create_invite(client, cliente_id: str, fascicolo_id: str) -> tuple[str, dict]:
    response = client.post(
        "/api/v1/ui/client-portal/studio/invites",
        json={"clientId": cliente_id, "matterId": fascicolo_id, "expiresDays": 7},
    )
    payload = response.get_json()
    assert response.status_code == 200
    assert payload["ok"] is True
    assert payload["inviteUrl"].startswith("http://localhost/portale-cliente/invito/")
    token = payload["inviteUrl"].rsplit("/", 1)[-1]
    return token, payload


def test_client_portal_studio_api_richiede_login(tmp_path: Path):
    app = _app(tmp_path)

    with app.test_client() as client:
        response = client.get("/api/v1/ui/client-portal/dashboard")

    assert response.status_code == 401
    assert response.get_json()["code"] == "unauthorized"


def test_client_portal_blocca_tenant_id_anche_autenticato(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)

    with app.test_client() as client:
        _login(client)
        response = client.post(
            "/api/v1/ui/client-portal/studio/invites",
            json={"clientId": "CLI", "matterId": "FASC", "tenant_id": "studio-b"},
        )

    assert response.status_code == 400
    payload = response.get_json()
    assert payload["code"] == "backend_security_control_param"
    assert "tenant_id" in {item["key"] for item in payload["violations"]}
    assert "studio-b" not in response.get_data(as_text=True)


def test_client_portal_non_propone_fascicoli_di_prova(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)
    cliente, _fascicolo = _seed_cliente_fascicolo(app)
    with app.app_context():
        fascicoli = GestioneFascicoli(
            db_path=app.config["FASCICOLI_DB"],
            documents_dir=app.config["FASCICOLI_DOCS"],
            archive_dir=app.config["FASCICOLI_ARCH"],
        )
        fascicolo_prova = fascicoli.nuovo(
            "Procedimento penale demo",
            TipoFascicolo.PENALE,
            id_cliente=cliente.id,
            nome_cliente=cliente.nome_completo,
        )

    with app.test_client() as client:
        _login(client)
        dashboard = client.get("/api/v1/ui/client-portal/dashboard")
        create = client.post(
            "/api/v1/ui/client-portal/studio/invites",
            json={"clientId": cliente.id, "matterId": fascicolo_prova.id, "expiresDays": 7},
        )

    assert dashboard.status_code == 200
    labels = [item["label"].lower() for item in dashboard.get_json()["matterOptions"]]
    assert "pratica responsabilità contrattuale" in labels
    assert all("demo" not in label for label in labels)
    assert create.status_code == 422
    assert create.get_json()["code"] == "validation_error"


def test_client_portal_invito_associa_fascicolo_del_cliente_se_unico(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)
    cliente, fascicolo = _seed_cliente_fascicolo(app)

    with app.test_client() as client:
        _login(client)
        response = client.post(
            "/api/v1/ui/client-portal/studio/invites",
            json={"clientId": cliente.id, "expiresDays": 7},
        )

    payload = response.get_json()
    assert response.status_code == 200
    assert payload["ok"] is True
    assert payload["invite"]["matter_id"]
    assert payload["dashboard"]["matters"][0]["fascicolo_id"] == fascicolo.id
    assert payload["inviteUrl"].startswith("http://localhost/portale-cliente/invito/")


def test_client_portal_videocall_visibile_e_validata(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)
    cliente, fascicolo = _seed_cliente_fascicolo(app)

    with app.test_client() as client:
        _login(client)
        token, invite_payload = _create_invite(client, cliente.id, fascicolo.id)
        matter_id = invite_payload["invite"]["matter_id"]

        missing_date = client.post(
            "/api/v1/ui/client-portal/studio/appointments",
            json={"matterId": matter_id, "videoUrl": "https://meet.example.test/studio/rossi"},
        )
        assert missing_date.status_code == 422
        assert missing_date.get_json()["message"] == "Indica data e ora dell'appuntamento."

        invalid = client.post(
            "/api/v1/ui/client-portal/studio/appointments",
            json={"matterId": matter_id, "startsAt": "2026-06-08T10:00", "videoUrl": "javascript:alert(1)"},
        )
        assert invalid.status_code == 422
        assert invalid.get_json()["code"] == "validation_error"

        appointment = client.post(
            "/api/v1/ui/client-portal/studio/appointments",
            json={
                "matterId": matter_id,
                "startsAt": "2026-06-08T10:00",
                "videoUrl": "https://meet.example.test/studio/rossi",
            },
        )
        appointment_payload = appointment.get_json()
        assert appointment.status_code == 200
        assert appointment_payload["ok"] is True
        assert appointment_payload["item"]["starts_at"] == "2026-06-08T08:00:00+00:00"
        assert appointment_payload["item"]["starts_at_label"] == "08/06/2026 10:00"
        assert appointment_payload["item"]["video_url"] == "https://meet.example.test/studio/rossi"

        accepted = client.post(f"/api/v1/ui/client-portal/public/invites/{token}/accept", json={})
        assert accepted.status_code == 200
        dashboard = client.get(
            "/api/v1/ui/client-portal/public/dashboard",
            headers={"X-Client-Portal-Token": token},
        )

    payload = dashboard.get_json()
    assert dashboard.status_code == 200
    assert payload["appointments"][0]["starts_at_label"] == "08/06/2026 10:00"
    assert payload["appointments"][0]["video_url"] == "https://meet.example.test/studio/rossi"


def test_client_portal_invito_cliente_chat_upload_e_consenso(tmp_path: Path):
    import fitz

    app = _app(tmp_path)
    _crea_operatore(app)
    cliente, fascicolo = _seed_cliente_fascicolo(app)

    with app.test_client() as client:
        _login(client)
        token, invite_payload = _create_invite(client, cliente.id, fascicolo.id)

        portal_db = tmp_path / "client_portal" / "client_portal.db"
        with sqlite3.connect(portal_db) as conn:
            rows = conn.execute("SELECT token_hash FROM client_portal_invites").fetchall()
        assert rows
        assert token not in portal_db.read_text(encoding="latin-1", errors="ignore")
        assert "token_hash" not in str(invite_payload)

        preview = client.get(f"/api/v1/ui/client-portal/public/invites/{token}")
        assert preview.status_code == 200
        assert preview.get_json()["ok"] is True
        assert preview.get_json()["matter"]["title"] == "Pratica responsabilità contrattuale"

        accepted = client.post(f"/api/v1/ui/client-portal/public/invites/{token}/accept", json={})
        assert accepted.status_code == 200
        assert accepted.get_json()["ok"] is True

        dashboard = client.get(
            "/api/v1/ui/client-portal/public/dashboard",
            headers={"X-Client-Portal-Token": token},
        )
        payload = dashboard.get_json()
        assert dashboard.status_code == 200
        assert payload["ok"] is True
        assert payload["client"]["display_name"] == "Rossi Mario"
        assert payload["activityCenter"]["openItems"] >= 1

        consent = client.post(
            "/api/v1/ui/client-portal/public/consents",
            json={"key": "privacy_portale_cliente", "accepted": True},
            headers={"X-Client-Portal-Token": token},
        )
        assert consent.status_code == 200
        assert consent.get_json()["ok"] is True

        def lex(domanda):
            response = client.post("/api/assistente/context", json={"question": domanda})
            assert response.status_code == 200
            return response.get_json()

        ambito = f"nel Portale Clienti del fascicolo ID {fascicolo.id}"
        lettura = f"Mostra la conversazione {ambito}"
        assert "non contiene messaggi" in lex(lettura)["answer"]
        assert "non contiene documenti" in lex(f"Elenca i documenti {ambito}")["answer"]
        assert "1 a 4000 caratteri" in lex(f'Pubblica un messaggio “ ” {ambito}')["answer"]

        message = client.post(
            "/api/v1/ui/client-portal/public/messages",
            json={"body": "Buongiorno studio, ho caricato il documento."},
            headers={"X-Client-Portal-Token": token},
        )
        assert message.status_code == 200
        assert message.get_json()["ok"] is True

        with fitz.open() as pdf:
            pdf.new_page().insert_text(
                (50, 50), "Documento dimostrativo del portale dello studio.\n"
                "La relazione contiene un paragrafo di prova per verificare la lettura del documento originale.",
            )
            originale = pdf.tobytes()
        request_id = payload["documentRequests"][0]["id"]
        upload = client.post(
            "/api/v1/ui/client-portal/public/documents",
            data={
                "requestId": request_id,
                "file": (io.BytesIO(originale), "../../carta-identita.pdf"),
            },
            content_type="multipart/form-data",
            headers={"X-Client-Portal-Token": token},
        )
        upload_payload = upload.get_json()
        assert upload.status_code == 200
        assert upload_payload["ok"] is True
        assert upload_payload["item"]["filename"] == "carta-identita.pdf"
        assert "stored_name" not in upload_payload["item"]
        assert ".." not in str(upload_payload)
        with sqlite3.connect(portal_db) as conn:
            stored_name = conn.execute("SELECT stored_name FROM client_portal_documents").fetchone()[0]
        assert stored_name.endswith("_carta-identita.pdf")
        assert ".." not in stored_name
        assert "/" in stored_name

        documenti = lex(f"Elenca i documenti {ambito}")["lex_unified_chat"]["renderer_blocks"]
        [scheda] = documenti
        assert scheda["title"] == "carta-identita.pdf"
        azioni = {azione["label"]: azione for azione in scheda["actions"]}
        opened = client.get(azioni["Apri PDF"]["href"])
        assert opened.data == originale and opened.mimetype == "application/pdf"
        assert client.get(azioni["Scarica il documento"]["href"]).data == originale
        testo = lex(azioni["Leggi il testo"]["prompt"])["lex_unified_chat"]["renderer_blocks"]
        assert "La relazione contiene" in str(testo)
        riassunto = lex(f'Sintetizza il documento "carta-identita.pdf" {ambito}')
        assert "documento originale" in str(riassunto["lex_unified_chat"]["renderer_blocks"])
        assert "Nessun documento" in lex(f"Mostra il documento ID inesistente {ambito}")["answer"]
        assert "carta-identita.pdf" in lex(f'Apri il documento "carta-identita.pdf" {ambito}')["answer"]
        for domanda in (lettura, f"Elenca i documenti {ambito}"):
            errata = lex(domanda.replace(fascicolo.id, "inesistente"))
            assert "un solo fascicolo visibile" in errata["answer"]
            assert not errata.get("lex_unified_chat")

        iniziali = lex(lettura)["lex_unified_chat"]["renderer_blocks"]
        assert "ho caricato il documento" in str(iniziali)
        testo_risposta = "Ricezione del documento confermata nel collaudo."
        anteprima = lex(f'Pubblica un messaggio “{testo_risposta}” {ambito}')
        azione, = anteprima["lex_unified_chat"]["renderer_blocks"][-1]["items"]
        assert "Ricezione del documento" not in str(lex(lettura)["lex_unified_chat"]["renderer_blocks"])
        assert "Messaggio pubblicato" in lex(azione["prompt"])["answer"]
        assert "non è più valida" in lex(azione["prompt"])["answer"]
        corrente = client.get("/api/v1/ui/client-portal/public/dashboard", headers={"X-Client-Portal-Token": token})
        assert testo_risposta in corrente.get_data(as_text=True)
        esporta = lex(f"Esporta la conversazione {ambito}")["lex_unified_chat"]["renderer_blocks"][0]
        scarica = client.get(esporta["actions"][0]["href"])
        assert scarica.status_code == 200 and testo_risposta in scarica.get_data(as_text=True)

        assert "pagina richiesta non è disponibile" in lex(lettura + " pagina 2")["answer"]
        assert "pagina richiesta non è disponibile" in lex(f"Elenca i documenti {ambito} pagina 2")["answer"]
        percorso = portal_db.parent / "uploads" / stored_name
        assert percorso.read_bytes() == originale
        percorso.write_bytes(b"Contenuto alterato nel collaudo")
        assert "L’impronta del file non corrisponde" in lex(azioni["Leggi il testo"]["prompt"])["answer"]
        assert client.get(azioni["Scarica il documento"]["href"]).status_code != 200


def test_client_portal_shell_studio_e_cliente(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)

    with app.test_client() as client:
        public = client.get("/portale-cliente")
        studio_without_login = client.get("/app/portale-clienti")
        _login(client)
        studio = client.get("/app/portale-clienti")

    assert public.status_code == 200
    assert '<html lang="it" class="react-shell-document">' in public.get_data(as_text=True)
    assert "react-shell-page--client-portal-public" in public.get_data(as_text=True)
    assert studio_without_login.status_code in {302, 303}
    assert "/login" in studio_without_login.headers["Location"]
    assert studio.status_code == 200
    assert '<html lang="it" class="react-shell-document">' in studio.get_data(as_text=True)
    assert "react-shell-page--client-portal-studio" in studio.get_data(as_text=True)


def test_client_portal_public_conversation_export_coerente_con_dashboard(tmp_path: Path):
    """L'anonimo su /public/conversation-export riceve 401 come /public/dashboard.

    Prima conversation-export rispondeva 403 (forbidden) dove la rotta gemella
    dashboard rispondeva 401 (unauthorized): incoerenza di stato sulla stessa
    superficie pubblica autenticata da token.
    """
    app = _app(tmp_path)

    with app.test_client() as client:
        dashboard = client.get("/api/v1/ui/client-portal/public/dashboard")
        export = client.get("/api/v1/ui/client-portal/public/conversation-export?matterId=qualsiasi")

    assert dashboard.status_code == 401
    assert dashboard.get_json()["code"] == "unauthorized"
    # Coerenza: stesso stato e stesso code sulla rotta gemella.
    assert export.status_code == 401
    assert export.get_json()["code"] == "unauthorized"
    # Nessun dettaglio interno (tenant, pratica, stack) trapela.
    body = export.get_data(as_text=True)
    assert "Traceback" not in body
    assert "tenant" not in body.lower()


def test_public_row_non_espone_evidence_pack_al_cliente():
    """Le evidenze di firma (hash IP, UA, token ref) restano lato studio."""
    from web.services.react_client_portal_bridge import _public_row

    row = {
        "id": "sig-1",
        "status": "firmato",
        "evidence_json": '{"ipHash": "ipv:abc", "userAgent": "UA", "tokenRef": "tok:xyz"}',
    }
    client_view = _public_row(dict(row))
    studio_view = _public_row(dict(row), include_private=True)

    assert "evidence" not in client_view
    assert "evidence_json" not in client_view
    assert client_view["status"] == "firmato"
    # Lato studio l'evidence resta disponibile per l'audit.
    assert studio_view["evidence"]["ipHash"] == "ipv:abc"


def test_client_portal_anagrafica_parte_dalla_scheda_dello_studio(tmp_path: Path):
    """Il cliente conferma i dati che lo studio ha gia', non li riscrive.

    Prima il portale leggeva solo `preferences.anagrafica`, riempito unicamente
    quando era il cliente a compilare: la scheda dello studio non arrivava mai
    all'interessato e il contatore dei campi diceva il falso.

    Base normativa: GDPR artt. 5 § 1 lett. d) e 16.
    """
    app = _app(tmp_path)
    _crea_operatore(app)
    cliente, fascicolo = _seed_cliente_fascicolo(app)
    with app.app_context():
        clienti = GestioneClienti(db_path=app.config["CLIENTI_DB"])
        clienti.aggiorna(cliente.id, data_nascita="1980-01-01", luogo_nascita="Milano")
        clienti.aggiorna_indirizzo(
            cliente.id,
            "residenza",
            via="Via Verdi",
            civico="8",
            cap="20121",
            comune="Milano",
            provincia="MI",
        )
    with app.test_client() as client:
        _login(client)
        token, _ = _create_invite(client, cliente.id, fascicolo.id)
        client.post(f"/api/v1/ui/client-portal/public/invites/{token}/accept", json={})
        dashboard = client.get(
            "/api/v1/ui/client-portal/public/dashboard",
            headers={"X-Client-Portal-Token": token},
        ).get_json()

    anagrafica = dashboard["client"]["preferences"]["anagrafica"]
    assert anagrafica["birthPlace"] == "Milano"
    assert anagrafica["address"] == "Via Verdi 8"
    assert anagrafica["cap"] == "20121"
    assert anagrafica["province"] == "MI"
    assert dashboard["client"]["email"] == "mario.rossi@example.it"
    # Il conteggio misura il dato reale, non solo quello riscritto dal cliente.
    assert dashboard["profileCompletion"]["complete"] is True
    assert dashboard["profileCompletion"]["missing"] == []
    # Nessun campo risulta dichiarato dal cliente finche' il cliente non scrive.
    origine = dashboard["client"]["anagrafica_origine"]
    assert origine["address"] == "studio"
    assert origine["profession"] == ""


def test_client_portal_conversazione_tiene_viva_la_chat_senza_perdere_messaggi(tmp_path: Path):
    """La chat si tiene viva chiedendo la coda, non tutto lo storico.

    Prima i messaggi comparivano solo ricaricando la pagina: chi scriveva non
    sapeva se l'altro avesse risposto. Ora si chiede a partire da un
    segnalibro. La coda comprende l'ultimo secondo gia' visto, perche' gli
    orari si salvano al secondo e due messaggi simultanei non sarebbero
    distinguibili: chi legge scarta per identificativo quelli che ha gia'.
    Ripetere e' recuperabile, perdere un messaggio fra avvocato e cliente no.
    """
    app = _app(tmp_path)
    _crea_operatore(app)
    cliente, fascicolo = _seed_cliente_fascicolo(app)
    with app.test_client() as client:
        _login(client)
        token, _ = _create_invite(client, cliente.id, fascicolo.id)
        client.post(f"/api/v1/ui/client-portal/public/invites/{token}/accept", json={})
        dashboard = client.get(
            "/api/v1/ui/client-portal/public/dashboard",
            headers={"X-Client-Portal-Token": token},
        ).get_json()
        matter_id = dashboard["matter"]["id"]

        client.post(
            "/api/v1/ui/client-portal/studio/messages",
            json={"matterId": matter_id, "body": "Buongiorno, le confermo l'udienza."},
        )
        prima = client.get(f"/api/v1/ui/client-portal/studio/conversation?matterId={matter_id}").get_json()
        assert prima["ok"] is True
        assert [row["body"] for row in prima["messages"]] == ["Buongiorno, le confermo l'udienza."]
        segnalibro = prima["cursor"]
        assert segnalibro
        visti = {row["id"] for row in prima["messages"]}

        # Due messaggi nello stesso secondo: nessuno dei due si perde.
        client.post(
            "/api/v1/ui/client-portal/public/messages",
            json={"body": "Grazie, ci sarò."},
            headers={"X-Client-Portal-Token": token},
        )
        client.post(
            "/api/v1/ui/client-portal/studio/messages",
            json={"matterId": matter_id, "body": "Le mando il promemoria."},
        )
        dopo = client.get(
            f"/api/v1/ui/client-portal/studio/conversation?matterId={matter_id}&since={segnalibro}"
        ).get_json()
        nuovi = [row["body"] for row in dopo["messages"] if row["id"] not in visti]
        assert nuovi == ["Grazie, ci sarò.", "Le mando il promemoria."]
        assert dopo["messages"][0]["sender_type"] in {"studio", "cliente"}

        lex = client.post("/api/assistente/context", json={
            "question": f"Mostra la conversazione del Portale Clienti del fascicolo ID {fascicolo.id}",
        }).get_json()
        blocchi = lex["lex_unified_chat"]["renderer_blocks"]
        testi_lex = [blocco["text"] for blocco in blocchi if blocco["type"] == "document_text"]
        assert sorted(testi_lex) == sorted(row["body"] for row in dopo["messages"])
        link = next(azione["href"] for azione in blocchi[-1]["items"] if azione["label"] == "Apri Portale Clienti")
        assert urlsplit(link).path == "/app/portale-clienti"
        assert parse_qs(urlsplit(link).query) == {"id_cliente": [cliente.id], "id_pratica_portale": [matter_id]}

        # Il cliente, dal suo lato, vede la conversazione della propria pratica.
        lato_cliente = client.get(
            "/api/v1/ui/client-portal/public/conversation",
            headers={"X-Client-Portal-Token": token},
        ).get_json()
        assert [row["body"] for row in lato_cliente["messages"]] == [
            "Buongiorno, le confermo l'udienza.",
            "Grazie, ci sarò.",
            "Le mando il promemoria.",
        ]


def test_client_portal_conversazione_ripete_l_ultimo_secondo_e_non_salta_nulla(tmp_path: Path):
    """Il segnalibro e' inclusivo: meglio un messaggio ripetuto che perso."""
    app = _app(tmp_path)
    _crea_operatore(app)
    cliente, fascicolo = _seed_cliente_fascicolo(app)
    with app.test_client() as client:
        _login(client)
        token, _ = _create_invite(client, cliente.id, fascicolo.id)
        client.post(f"/api/v1/ui/client-portal/public/invites/{token}/accept", json={})
        matter_id = client.get(
            "/api/v1/ui/client-portal/public/dashboard",
            headers={"X-Client-Portal-Token": token},
        ).get_json()["matter"]["id"]
        client.post(
            "/api/v1/ui/client-portal/studio/messages",
            json={"matterId": matter_id, "body": "Primo."},
        )
        prima = client.get(f"/api/v1/ui/client-portal/studio/conversation?matterId={matter_id}").get_json()

        ferma = client.get(
            f"/api/v1/ui/client-portal/studio/conversation?matterId={matter_id}&since={prima['cursor']}"
        ).get_json()

    # Nessun messaggio nuovo: torna il solo messaggio di confine, che il
    # chiamante gia' conosce e scarta per identificativo.
    assert [row["id"] for row in ferma["messages"]] == [row["id"] for row in prima["messages"]]
    assert ferma["cursor"] == prima["cursor"]


def test_client_portal_conversazione_cliente_senza_token_non_espone_nulla(tmp_path: Path):
    app = _app(tmp_path)
    with app.test_client() as client:
        risposta = client.get("/api/v1/ui/client-portal/public/conversation").get_json()

    assert risposta["ok"] is False


def test_client_portal_link_invito_si_rivede_cifrato_e_non_viaggia_nei_payload(tmp_path: Path, monkeypatch):
    """L'avvocato rivede il link; il token cifrato non lascia il server.

    Il database conserva del token solo l'impronta: senza una copia cifrata il
    link esisterebbe solo nell'istante in cui nasce. La copia sta accanto
    all'invito, protetta con la stessa chiave dei documenti, e si decifra solo
    per l'avvocato autenticato.

    Base normativa: GDPR art. 32 § 1 lett. a).
    """
    monkeypatch.setenv("PCT_DOC_KEY", "chiave-di-prova-per-il-portale")
    app = _app(tmp_path)
    _crea_operatore(app)
    cliente, fascicolo = _seed_cliente_fascicolo(app)
    with app.test_client() as client:
        _login(client)
        token, invito = _create_invite(client, cliente.id, fascicolo.id)
        invite_id = invito["invite"]["id"]

        risposta = client.get(f"/api/v1/ui/client-portal/studio/invites/{invite_id}/link").get_json()
        dashboard = client.get("/api/v1/ui/client-portal/dashboard").get_json()

    assert risposta["ok"] is True
    assert risposta["available"] is True
    assert risposta["url"].endswith(f"/portale-cliente/invito/{token}")

    # Il token cifrato resta sul server: nei payload non compare mai.
    riga = next(voce for voce in dashboard["invites"] if voce["id"] == invite_id)
    assert "token_cifrato" not in (riga.get("metadata") or {})
    assert token not in json.dumps(dashboard)


def test_client_portal_link_invito_senza_chiave_dice_di_rigenerare(tmp_path: Path, monkeypatch):
    """Fail-closed: niente chiave, niente token conservato, e lo si dice."""
    monkeypatch.delenv("PCT_DOC_KEY", raising=False)
    app = _app(tmp_path)
    _crea_operatore(app)
    cliente, fascicolo = _seed_cliente_fascicolo(app)
    with app.test_client() as client:
        _login(client)
        _token, invito = _create_invite(client, cliente.id, fascicolo.id)
        risposta = client.get(
            f"/api/v1/ui/client-portal/studio/invites/{invito['invite']['id']}/link"
        ).get_json()

    assert risposta["ok"] is True
    assert risposta["available"] is False
    assert risposta["url"] == ""
    assert "Rigenera" in risposta["message"] or "rigenera" in risposta["message"]


def test_client_portal_scarica_documento_con_la_sessione_senza_codice_nel_link(tmp_path: Path):
    """Il codice del cliente non deve stare nel link di scarico (registri, cronologia, Referer)."""
    app = _app(tmp_path)
    _crea_operatore(app)
    cliente, fascicolo = _seed_cliente_fascicolo(app)

    with app.test_client() as studio:
        _login(studio)
        token, _ = _create_invite(studio, cliente.id, fascicolo.id)

    with app.test_client() as primo_accesso:
        assert primo_accesso.post(f"/api/v1/ui/client-portal/public/invites/{token}/accept", json={}).get_json()["ok"]
        dashboard = primo_accesso.get("/api/v1/ui/client-portal/public/dashboard", headers={"X-Client-Portal-Token": token})
        upload = primo_accesso.post(
            "/api/v1/ui/client-portal/public/documents",
            data={
                "requestId": dashboard.get_json()["documentRequests"][0]["id"],
                "file": (io.BytesIO(b"%PDF-1.4\ncontenuto"), "carta-identita.pdf"),
            },
            content_type="multipart/form-data",
            headers={"X-Client-Portal-Token": token},
        )
        documento = upload.get_json()["item"]["id"]

    # il cliente torna il giorno dopo: il portale si apre con il codice salvato nel browser
    with app.test_client() as ritorno:
        assert ritorno.get("/api/v1/ui/client-portal/public/dashboard", headers={"X-Client-Portal-Token": token}).get_json()["ok"]
        scarico = ritorno.get(f"/api/v1/ui/client-portal/public/documents/{documento}/download")
        assert scarico.status_code == 200
        assert scarico.data.startswith(b"%PDF")

    with app.test_client() as estraneo:
        negato = estraneo.get(f"/api/v1/ui/client-portal/public/documents/{documento}/download")
        assert not negato.data.startswith(b"%PDF")
        assert negato.get_json()["ok"] is False


def test_lex_propone_e_legge_appuntamenti_nel_portale_cliente(tmp_path):
    app = _app(tmp_path)
    _crea_operatore(app)
    cliente, fascicolo = _seed_cliente_fascicolo(app)

    with app.test_client() as client:
        _login(client)
        def lex(domanda):
            response = client.post("/api/assistente/context", json={"question": domanda})
            assert response.status_code == 200
            return response.get_json()

        def appuntamenti_cliente():
            response = client.get("/api/v1/ui/client-portal/public/dashboard", headers={"X-Client-Portal-Token": token})
            assert response.status_code == 200
            return response.get_json()["appointments"]

        base = f"nel Portale Clienti del fascicolo ID {fascicolo.id}"
        elenco = f"Elenca gli appuntamenti {base}"
        assert "non risulta una pratica" in lex(elenco)["answer"]
        assert "un solo fascicolo visibile" in lex(elenco.replace(fascicolo.id, "inesistente"))["answer"]
        token, _ = _create_invite(client, cliente.id, fascicolo.id)
        assert client.post(f"/api/v1/ui/client-portal/public/invites/{token}/accept", json={}).status_code == 200
        assert "non contiene appuntamenti" in lex(elenco)["answer"]
        comando = f"Proponi un appuntamento “Colloquio di collaudo” {base}"
        assert "ambiguo o inesistente" in lex(f"{comando}; 2026-10-25 02:30")["answer"]
        assert "superiore a zero" in lex(f"{comando}; 2026-06-08 10:00; durata 0 minuti")["answer"]
        assert "data e un’ora valide" in lex(f"{comando}; 2026-02-31 10:00")["answer"]
        assert "link HTTP o HTTPS" in lex(f"{comando}; 2026-06-08 10:00; videocall ftp://riunione.example.test/collaudo")["answer"]
        assert appuntamenti_cliente() == []
        anteprima = lex(f"{comando}; 2026-06-08 10:00; durata 30 minuti; luogo Aula QA; "
                        "videocall https://meet.example.test/studio/collaudo")
        scheda, = anteprima["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "Inizio", "value": "08/06/2026 10:00"} in scheda["fields"]
        assert {"label": "Fine", "value": "08/06/2026 10:30"} in scheda["fields"]
        conferma, = scheda["actions"]
        assert conferma["requires_confirmation"]
        assert not appuntamenti_cliente()
        assert "Appuntamento proposto nel Portale Clienti" in lex(conferma["prompt"])["answer"]
        [evento] = appuntamenti_cliente()
        assert evento["title"] == "Colloquio di collaudo" and evento["starts_at"] == "2026-06-08T08:00:00+00:00"
        assert evento["video_url"] == "https://meet.example.test/studio/collaudo"
        assert "non è più valida" in lex(conferma["prompt"])["answer"]
        assert "Aula QA" in str(lex(elenco)["lex_unified_chat"]["renderer_blocks"])
        assert "pagina richiesta non è disponibile" in lex(elenco + " pagina 2")["answer"]


def test_lex_crea_e_revoca_inviti_del_portale_senza_esporre_il_token(tmp_path):
    app = _app(tmp_path)
    _crea_operatore(app)
    cliente, fascicolo = _seed_cliente_fascicolo(app)

    with app.test_client() as client:
        _login(client)

        def lex(domanda):
            response = client.post("/api/assistente/context", json={"question": domanda})
            assert response.status_code == 200
            return response.get_json()

        def proponi(domanda):
            scheda, = lex(domanda)["lex_unified_chat"]["renderer_blocks"]
            azione, = scheda["actions"]
            assert azione["requires_confirmation"]
            return azione["prompt"]

        elenco = f"Mostra gli inviti del portale del cliente ID {cliente.id}"
        assert "Nessun invito visibile" in lex(elenco)["answer"]
        comando = f"Crea un invito al portale del cliente ID {cliente.id}; fascicolo ID {fascicolo.id}"
        assert "1 a 90 giorni" in lex(comando + "; durata 91 giorni")["answer"]
        assert "collegato al cliente" in lex(comando.replace(fascicolo.id, "inesistente"))["answer"]
        conferma = proponi(comando + "; durata 15 giorni")
        assert "Nessun invito visibile" in lex(elenco)["answer"]
        esito = lex(conferma)
        assert "Invito creato" in esito["answer"]
        assert "/portale-cliente/invito/" not in json.dumps(esito)
        scheda, = esito["lex_unified_chat"]["renderer_blocks"]
        identificativo, = [c["value"] for c in scheda["fields"] if c["label"] == "ID invito"]
        attivi = lex(elenco)
        assert identificativo in json.dumps(attivi) and "/portale-cliente/invito/" not in json.dumps(attivi)
        revoca = proponi(f"Revoca l’invito del portale ID {identificativo}")
        assert "Invito revocato" in lex(revoca)["answer"]
        [scheda_revocata] = lex(elenco)["lex_unified_chat"]["renderer_blocks"]
        assert scheda_revocata["subtitle"] == "Revocato"
        assert "non è più valida" in lex(revoca)["answer"]


def test_lex_modifica_impostazioni_del_portale_e_rileva_revisioni(tmp_path):
    app = _app(tmp_path)
    _crea_operatore(app)

    with app.test_client() as client:
        _login(client)
        nativo = "/api/v1/ui/client-portal/studio/settings"

        def lex(domanda):
            response = client.post("/api/assistente/context", json={"question": domanda})
            assert response.status_code == 200
            return response.get_json()

        def proponi(campi):
            scheda, = lex(f"Modifica le impostazioni del Portale Clienti {campi}")["lex_unified_chat"]["renderer_blocks"]
            conferma, = scheda["actions"]
            assert conferma["requires_confirmation"]
            return conferma["prompt"]

        prima = client.get(nativo).get_json()["settings"]
        lettura = "Mostra le impostazioni del Portale Clienti"
        assert f"{prima['inviteExpiresDays']} giorni" in str(lex(lettura)["lex_unified_chat"]["renderer_blocks"])
        comando = "Modifica le impostazioni del Portale Clienti "
        assert "una sola volta" in lex(comando + "durata inviti 20; durata inviti 21")["answer"]
        assert "attiva o disattiva" in lex(comando + "notifiche email forse")["answer"]
        vecchia = proponi("durata inviti 23; limite upload 30; notifiche email no")
        assert client.get(nativo).get_json()["settings"] == prima
        assert client.post(nativo, json={"inviteExpiresDays": 19}).get_json()["ok"]
        assert "sono cambiate" in lex(vecchia)["answer"]
        conferma = proponi("durata inviti 23; limite upload 30; notifiche email no")
        assert "aggiornate" in lex(conferma)["answer"]
        valori = client.get(nativo).get_json()["settings"]
        assert valori["inviteExpiresDays"] == 23 and valori["maxUploadMb"] == 30
        assert not valori["notifications"]["email"]
        assert "23 giorni" in str(lex(lettura)["lex_unified_chat"]["renderer_blocks"])
        assert "non è più valida" in lex(conferma)["answer"]


def test_lex_legge_le_risposte_pubblicate_e_i_sondaggi_della_pratica(tmp_path):
    app = _app(tmp_path)
    _crea_operatore(app)
    cliente, fascicolo = _seed_cliente_fascicolo(app)

    with app.test_client() as client:
        _login(client)
        token, _ = _create_invite(client, cliente.id, fascicolo.id)
        base = "/api/v1/ui/client-portal/public"
        assert client.post(f"{base}/invites/{token}/accept", json={}).status_code == 200
        headers = {"X-Client-Portal-Token": token}
        cruscotto = client.get(f"{base}/dashboard", headers=headers).get_json()
        questionario, = cruscotto["questionnaires"]
        ambito = f"nel Portale Clienti del fascicolo ID {fascicolo.id}"

        def lex(domanda):
            response = client.post("/api/assistente/context", json={"question": domanda})
            assert response.status_code == 200
            return response.get_json()

        elenco = f"Mostra i questionari {ambito}"
        sondaggi = f"Mostra i sondaggi {ambito}"
        assert "Nessun sondaggio" in lex(sondaggi)["answer"]
        scheda, = lex(elenco)["lex_unified_chat"]["renderer_blocks"]
        assert scheda["title"] == questionario["title"]
        prompt = scheda["actions"][0]["prompt"]
        assert "Risposta assente." in str(lex(prompt)["lex_unified_chat"]["renderer_blocks"])
        assert "non appartiene alla pratica" in lex(prompt.replace(questionario["id"], "inesistente"))["answer"]
        assert "pagina richiesta non è disponibile" in lex(elenco + " pagina 2")["answer"]

        risultato = client.post(f"{base}/questionnaires/{questionario['id']}", headers=headers, json={
            "responses": {"obiettivo": "Ottenere copia del contratto", "nota": "Originale disponibile"},
        }).get_json()
        assert risultato["ok"], risultato
        blocchi = lex(prompt)["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "Stato", "value": "Inviato"} in blocchi[0]["fields"]
        assert {voce["text"] for voce in blocchi if voce["type"] == "document_text"} == {
            "Ottenere copia del contratto", "Risposta assente.", "Originale disponibile",
        }

        risultato = client.post(f"{base}/surveys", headers=headers, json={
            "rating": 4, "comment": "Il quadro cronologico è chiaro.",
        }).get_json()
        assert risultato["ok"], risultato
        sondaggio, = lex(sondaggi)["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "Valutazione", "value": "4 su 5"} in sondaggio["fields"]
        assert {"label": "Commento", "value": "Il quadro cronologico è chiaro."} in sondaggio["fields"]


def test_lex_crea_una_richiesta_documentale_visibile_dal_portale_cliente(tmp_path):
    app = _app(tmp_path)
    _crea_operatore(app)
    cliente, fascicolo = _seed_cliente_fascicolo(app)

    with app.test_client() as client:
        _login(client)
        token, _ = _create_invite(client, cliente.id, fascicolo.id)
        base = "/api/v1/ui/client-portal/public"
        assert client.post(f"{base}/invites/{token}/accept", json={}).status_code == 200
        headers = {"X-Client-Portal-Token": token}
        ambito = f"nel portale del fascicolo ID {fascicolo.id}"

        def lex(domanda):
            response = client.post("/api/assistente/context", json={"question": domanda})
            assert response.status_code == 200
            return response.get_json()

        def richieste():
            return client.get(f"{base}/dashboard", headers=headers).get_json()["documentRequests"]

        prima = {item["id"] for item in richieste()}
        comando = f'Richiedi il documento "Contratto sottoscritto" {ambito}'
        assert "Indica il titolo" in lex(comando.replace("Contratto sottoscritto", " "))["answer"]
        assert "scadenza valida" in lex(comando + "; scadenza 2027-02-31")["answer"]
        assert "un solo fascicolo visibile" in lex(comando.replace(fascicolo.id, "inesistente"))["answer"]
        proposta = lex(comando + "; facoltativo; scadenza 2027-03-15; formati pdf,pdf; descrizione Copia firmata")
        scheda, = proposta["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "Obbligatorio", "value": "No"} in scheda["fields"]
        assert {"label": "Formati", "value": "pdf"} in scheda["fields"]
        assert {item["id"] for item in richieste()} == prima
        conferma = scheda["actions"][0]["prompt"]
        assert "Richiesta documento aggiunta" in lex(conferma)["answer"]
        nuova, = [item for item in richieste() if item["id"] not in prima]
        assert nuova["title"] == "Contratto sottoscritto"
        assert nuova["description"] == "Copia firmata"
        assert not nuova["required"]
        blocchi = lex(f"Mostra le richieste di documenti {ambito}")["lex_unified_chat"]["renderer_blocks"]
        richiesta = next(blocco for blocco in blocchi if blocco["title"] == nuova["title"])
        assert {"label": "ID richiesta", "value": nuova["id"]} in richiesta["fields"]
        assert {"label": "Scadenza", "value": "2027-03-15"} in richiesta["fields"]
        assert "non è più valida" in lex(conferma)["answer"]


def test_lex_crea_e_ritrova_il_riepilogo_finale_nella_pratica_nativa(tmp_path):
    app = _app(tmp_path)
    _crea_operatore(app)
    cliente, fascicolo = _seed_cliente_fascicolo(app)

    with app.test_client() as client:
        _login(client)
        token, invito = _create_invite(client, cliente.id, fascicolo.id)
        base = "/api/v1/ui/client-portal"
        assert client.post(f"{base}/public/invites/{token}/accept", json={}).status_code == 200
        headers = {"X-Client-Portal-Token": token}
        ambito = f"nel Portale Clienti del fascicolo ID {fascicolo.id}"

        def lex(domanda):
            response = client.post("/api/assistente/context", json={"question": domanda})
            assert response.status_code == 200
            return response.get_json()

        def riepiloghi():
            return client.get(f"{base}/public/dashboard", headers=headers).get_json()["evidencePacks"]

        elenco = f"Elenca i riepiloghi finali {ambito}"
        assert "non contiene riepiloghi finali" in lex(elenco)["answer"]
        assert "un solo fascicolo visibile" in lex(elenco.replace(fascicolo.id, "inesistente"))["answer"]
        assert not riepiloghi()
        proposta = lex(f"Prepara il riepilogo finale {ambito}")
        scheda, = proposta["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "ID fascicolo", "value": fascicolo.id} in scheda["fields"]
        assert not riepiloghi()
        conferma = scheda["actions"][0]["prompt"]
        creata = lex(conferma)
        assert "Riepilogo finale preparato" in creata["answer"]
        assert "non è più valida" in lex(conferma)["answer"]
        registro, = riepiloghi()
        attestazione, = creata["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "ID riepilogo", "value": registro["id"]} in attestazione["fields"]
        assert {"label": "Documenti", "value": "0"} in attestazione["fields"]
        assert "pagina richiesta non è disponibile" in lex(elenco + " pagina 2")["answer"]

        for _ in range(12):
            nativo = client.post(f"{base}/studio/evidence-packs", json={"matterId": invito["invite"]["matter_id"]}).get_json()
            assert nativo["ok"], nativo
        prima = lex(elenco)["lex_unified_chat"]["renderer_blocks"]
        assert len(prima) == 13
        prompt = prima[-1]["items"][0]["prompt"]
        assert prima[-1]["items"][0]["label"] == "Pagina successiva"
        seconda = lex(prompt)
        assert "Pagina 2 di 2" in seconda["answer"]
        blocchi_seconda = seconda["lex_unified_chat"]["renderer_blocks"]
        assert len(blocchi_seconda) == 2

        def ids(blocchi):
            return {campo["value"] for voce in blocchi if voce["type"] == "client_card"
                    for campo in voce["fields"] if campo["label"] == "ID riepilogo"}

        assert ids(prima).isdisjoint(ids(blocchi_seconda))
        assert ids(prima) | ids(blocchi_seconda) == {voce["id"] for voce in riepiloghi()}


def test_lex_distingue_l_informativa_corrente_dalla_prova_registrata(tmp_path, monkeypatch):
    from web.services import client_portal_privacy_testi as testi

    app = _app(tmp_path)
    _crea_operatore(app)
    cliente, fascicolo = _seed_cliente_fascicolo(app)
    with app.test_client() as client:
        _login(client)
        token, _ = _create_invite(client, cliente.id, fascicolo.id)
        base = "/api/v1/ui/client-portal/public"
        assert client.post(f"{base}/invites/{token}/accept", json={}).status_code == 200
        headers = {"X-Client-Portal-Token": token}
        ambito = f"nel Portale Clienti del fascicolo ID {fascicolo.id}"

        def lex(domanda):
            response = client.post("/api/assistente/context", json={"question": domanda})
            assert response.status_code == 200
            return response.get_json()

        elenco = f"Mostra i consensi privacy {ambito}"
        corrente = f"Mostra l’informativa privacy corrente {ambito}"
        schede = lex(elenco)["lex_unified_chat"]["renderer_blocks"]
        originali = [scheda for scheda in schede if scheda["type"] == "client_card"]
        assert any(voce["subtitle"] == "Presa visione non registrata" for voce in originali)
        assert "pagina richiesta non è disponibile" in lex(elenco + " pagina 2")["answer"]
        assert "un solo fascicolo visibile" in lex(elenco.replace(fascicolo.id, "inesistente"))["answer"]
        assert "non appartiene alla pratica" in lex(f"Leggi l’informativa registrata del consenso ID inesistente {ambito}")["answer"]

        testo_originario = lex(corrente)["lex_unified_chat"]["renderer_blocks"][0]["text"]
        consenso = client.post(f"{base}/consents", headers=headers, json={
            "key": testi.CHIAVE_INFORMATIVA, "accepted": True, "version": "versione-del-browser",
            "testo_informativa": "testo-manomesso",
        }).get_json()
        assert consenso["ok"], consenso
        assert consenso["item"]["version"] == testi.VERSIONE_INFORMATIVA
        blocchi = lex(elenco)["lex_unified_chat"]["renderer_blocks"]
        presa_visione = next(voce for voce in blocchi if voce.get("subtitle") == "Presa visione registrata")
        assert {"label": "ID consenso", "value": consenso["item"]["id"]} in presa_visione["fields"]

        monkeypatch.setattr(testi, "VERSIONE_INFORMATIVA", "versione-nuova-di-prova")
        monkeypatch.setattr(testi, "testo_informativa", lambda: "Testo corrente aggiornato")
        nuovo = lex(corrente)["lex_unified_chat"]["renderer_blocks"][0]
        assert nuovo["text"] == "Testo corrente aggiornato"
        prova = lex(presa_visione["actions"][0]["prompt"])["lex_unified_chat"]["renderer_blocks"]
        assert prova[0]["text"] == testo_originario
        assert prova[1]["text"] == testi.DICHIARAZIONE_INFORMATIVA
        assert "testo-manomesso" not in repr(prova)
