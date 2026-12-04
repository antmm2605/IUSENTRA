"""API JSON dei collaboratori del fascicolo (sostituiscono la pagina classica collaboratori_fascicolo.html)."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from pct.auth import GestioneUtenti, RuoloUtente
from tests.test_applicazioni import _crea_operatore, _login
from tests.test_react_condivisioni import _seed_condivisioni
from tests.test_react_shell import _app


def _gestore_utenti(app) -> GestioneUtenti:
    return GestioneUtenti(
        db_path=app.config["AUTH_DB"],
        audit_path=app.config["AUDIT_DB"],
        secret_key=app.secret_key,
        bootstrap_admin_password=app.config["BOOTSTRAP_ADMIN_PASSWORD"],
        bootstrap_admin_credentials_path=app.config["BOOTSTRAP_ADMIN_CREDENTIALS_PATH"],
    )


def _crea_utente(app, username: str, ruolo: RuoloUtente) -> str:
    with app.app_context():
        utente = _gestore_utenti(app).crea(
            username=username,
            password="Collaudo123!",
            ruolo=ruolo,
            email=f"{username}@example.it",
            nome_completo=f"Profilo {username}",
            must_change_password=False,
        )
    return utente.id


def _audit(app) -> str:
    path = Path(app.config["AUDIT_DB"])
    return path.read_text(encoding="utf-8") if path.exists() else ""


def test_collaboratori_fascicolo_api_elenco_condivisione_revoca_e_audit(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)
    id_collega = _crea_utente(app, "collega", RuoloUtente.AVVOCATO)
    _cliente, fascicolo = _seed_condivisioni(app)
    base = f"/api/v1/fascicoli/{fascicolo.id}/collaboratori"

    with app.test_client() as client:
        _login(client)
        vecchia = client.get(f"/fascicoli/{fascicolo.id}/collaboratori")
        elenco = client.get(base).get_json()
        passato = client.post(base, json={"id_utente": id_collega, "data_scadenza": "2020-01-01"})
        ruolo_errato = client.post(base, json={"id_utente": id_collega, "ruolo": "PADRONE"})
        scadenza = (datetime.now(ZoneInfo("Europe/Rome")).date() + timedelta(days=30)).isoformat()
        condiviso = client.post(
            base,
            json={"id_utente": id_collega, "ruolo": "scrittura", "data_scadenza": scadenza, "tags": "udienza, CTU", "note": "Udienza"},
        )
        dopo = client.get(base).get_json()
        revoca = client.delete(f"{base}/{id_collega}")
        revoca_doppia = client.delete(f"{base}/{id_collega}")
        finale = client.get(base).get_json()
        assente = client.get("/api/v1/fascicoli/inesistente/collaboratori")

    assert vecchia.status_code == 302
    assert vecchia.headers["Location"].endswith(f"/fascicoli/{fascicolo.id}#collaboratori-fascicolo")
    assert elenco["matter"]["id"] == fascicolo.id
    assert [voce["idUser"] for voce in elenco["collaborators"]] == ["collab-1"]
    assert id_collega in {voce["id"] for voce in elenco["availableUsers"]}
    assert "operatore" not in {voce["username"] for voce in elenco["availableUsers"]}
    assert passato.status_code == 400
    assert ruolo_errato.status_code == 400
    assert condiviso.status_code == 201
    nuovo = next(voce for voce in dopo["collaborators"] if voce["idUser"] == id_collega)
    assert nuovo["role"] == "SCRITTURA"
    assert nuovo["tags"] == ["udienza", "CTU"]
    assert nuovo["deadline"] == scadenza
    assert id_collega not in {voce["id"] for voce in dopo["availableUsers"]}
    assert revoca.status_code == 200
    assert revoca_doppia.status_code == 404
    assert id_collega not in {voce["idUser"] for voce in finale["collaborators"]}
    assert assente.status_code == 404
    registro = _audit(app)
    assert "condivisione.fascicolo.condividi" in registro
    assert "condivisione.fascicolo.revoca" in registro


def test_collaboratori_fascicolo_api_richiede_permesso_di_gestione(tmp_path: Path):
    """Senza fascicoli.scrivi serve il ruolo GESTORE sul fascicolo, come nella pagina classica."""
    from pct.condivisione import RuoloCondivisione

    app = _app(tmp_path)
    _crea_operatore(app)
    id_praticante = _crea_utente(app, "praticante", RuoloUtente.PRATICANTE)
    _cliente, fascicolo = _seed_condivisioni(app)
    base = f"/api/v1/fascicoli/{fascicolo.id}/collaboratori"

    with app.test_client() as anonimo:
        assert anonimo.get(base, headers={"Accept": "application/json"}).status_code == 401

    def _accedi(client):
        response = client.post("/login", data={"username": "praticante", "password": "Collaudo123!"}, follow_redirects=True)
        assert response.status_code == 200

    with app.test_client() as client:
        _accedi(client)
        negato = [client.get(base), client.post(base, json={"id_utente": "collab-1"}), client.delete(f"{base}/collab-1")]
    assert [risposta.status_code for risposta in negato] == [403, 403, 403]

    def _condividi(ruolo):
        with app.app_context():
            app.extensions["core_runtime"]["get_condivisioni"]().condividi_fascicolo(
                id_fascicolo=fascicolo.id,
                id_cliente=fascicolo.id_cliente,
                id_utente=id_praticante,
                username="praticante",
                nome_completo="Profilo praticante",
                ruolo=ruolo,
                condiviso_da="operatore",
            )

    def _azione_lex(client):
        import json

        risposta = client.post("/api/assistente/chat", json={"messages": [
            {"role": "user", "content": "Mostra i fascicoli ricevuti"},
        ]})
        assert risposta.status_code == 200
        evento = next(riga for riga in risposta.get_data(as_text=True).splitlines() if riga.startswith("data: {"))
        blocchi = json.loads(evento[6:])["payload"]["lex_unified_chat"]["renderer_blocks"]
        scheda = next(blocco for blocco in blocchi if blocco.get("subtitle") == "Fascicolo")
        return scheda.get("actions", [])

    _condividi(RuoloCondivisione.LETTURA)
    with app.test_client() as client:
        _accedi(client)
        assert client.get(base).status_code == 403
        assert not _azione_lex(client)

    _condividi(RuoloCondivisione.GESTORE)
    with app.test_client() as client:
        _accedi(client)
        gestore = client.get(base)
        assert _azione_lex(client) == [{
            "label": "Mostra i collaboratori",
            "prompt": f"Mostra i collaboratori del fascicolo id {fascicolo.id}",
        }]
    assert gestore.status_code == 200
    assert id_praticante not in {voce["id"] for voce in gestore.get_json()["availableUsers"]}


def test_lex_condivide_e_revoca_tramite_le_rotte_native(tmp_path: Path, monkeypatch):
    import json
    from urllib.parse import parse_qs, urlsplit
    from pct.auth import Utente
    from pct.messaggi import GestioneMessaggi

    notifiche = []
    monkeypatch.setattr(GestioneMessaggi, "invia_email", lambda self, **dati: notifiche.append(dati))

    app = _app(tmp_path)
    _crea_operatore(app)
    id_collega = _crea_utente(app, "collega-lex", RuoloUtente.AVVOCATO)
    cliente, fascicolo = _seed_condivisioni(app)
    base = f"/api/v1/fascicoli/{fascicolo.id}/collaboratori"

    with app.app_context():
        registro = app.extensions["core_runtime"]["get_condivisioni"]()
        token, link_temporaneo = registro.crea_link_temporaneo(cliente.id, "operatore", descrizione="Link di prova")

    with app.test_client() as client:
        _login(client)

        def chiedi(domanda):
            response = client.post("/api/assistente/chat", json={"messages": [{"role": "user", "content": domanda}]})
            assert response.status_code == 200
            riga = next(riga for riga in response.get_data(as_text=True).splitlines() if riga.startswith("data: {"))
            return json.loads(riga[6:])["payload"]

        def conferma(payload):
            return payload["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]["prompt"]

        def accessi():
            return {riga["idUser"]: riga for riga in client.get(base).get_json()["collaborators"]}

        riepilogo = chiedi("Mostra il riepilogo delle cartelle condivise")
        campi = riepilogo["lex_unified_chat"]["renderer_blocks"][0]["fields"]
        assert {voce["label"]: voce["value"] for voce in campi}["Link temporanei attivi"] == "2"
        comando_scadenze = "Mostra gli accessi in scadenza per istruttoria scrittura"
        elenco_scadenze = chiedi(comando_scadenze)["lex_unified_chat"]["renderer_blocks"]
        scheda_scadenza = elenco_scadenze[0]
        assert scheda_scadenza["title"] == cliente.nome_completo
        assert {voce["label"]: voce["value"] for voce in scheda_scadenza["fields"]}["Tag"] == "istruttoria"
        assert {"label": "Stato", "value": "In scadenza"} in scheda_scadenza["fields"]
        assert "disponibili in 1 pagine" in chiedi(comando_scadenze + " pagina 2")["answer"]
        assert "Nessuna condivisione visibile" in chiedi("Mostra gli accessi scaduti")["answer"]

        elenco = chiedi(f"Mostra i collaboratori del fascicolo id {fascicolo.id}")
        assert "collab-1" in json.dumps(elenco)
        filtrate = chiedi("Mostra gli accessi condivisi per lettura")
        schede = filtrate["lex_unified_chat"]["renderer_blocks"][:-1]
        assert [scheda["subtitle"] for scheda in schede] == ["Fascicolo"]
        assert {"label": "Ruolo", "value": "Lettura"} in schede[0]["fields"]
        assert any(campo["label"] == "Data condivisione" for campo in schede[0]["fields"])
        azione = schede[0]["actions"][0]["prompt"]
        assert "collab-1" in json.dumps(chiedi(azione))
        domanda_id = f"Condividi il fascicolo ID {fascicolo.id} con il collaboratore ID {id_collega} con ruolo"
        assert "Ruolo non valido" in chiedi(domanda_id + " sconosciuto")["answer"]
        assert "scadenza non è valida" in chiedi(domanda_id + " lettura fino al 2099-02-31")["answer"]
        assert "scadenza non può essere nel passato" in chiedi(domanda_id + " lettura fino al 2000-01-01")["answer"]
        assert "non è disponibile" in chiedi(domanda_id.replace(id_collega, "inesistente") + " lettura")["answer"]
        assert "non accessibile nello studio attivo" in chiedi(
            "Mostra i collaboratori del fascicolo ID inesistente",
        )["answer"]
        assert id_collega not in accessi()
        domanda_nominativa = f"Condividi il fascicolo id {fascicolo.id} con collega-lex come lettura fino al 2099-01-31"
        payload = chiedi(domanda_nominativa)
        link = payload["lex_unified_chat"]["renderer_blocks"][-1]["items"][1]["href"]
        url = urlsplit(link)
        assert url.path == f"/fascicoli/{fascicolo.id}"
        assert url.fragment == "collaboratori-fascicolo"
        assert parse_qs(url.query) == {
            "lex_collaboratore": [id_collega], "lex_ambito": [fascicolo.id],
            "lex_accesso": ["LETTURA"], "lex_scadenza": ["2099-01-31"],
        }
        assert "username" in chiedi(domanda_nominativa.replace("collega-lex", "utente-inesistente"))["answer"]
        assert id_collega not in accessi()
        assert payload["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]["requires_confirmation"]
        autorizza = conferma(payload)
        assert id_collega not in accessi()
        assert "Fascicolo condiviso" in json.dumps(chiedi(autorizza))
        assert accessi()[id_collega]["role"] == "LETTURA"
        assert accessi()[id_collega]["deadline"] == "2099-01-31"
        payload = chiedi(f"Revoca l’accesso di collega-lex al fascicolo id {fascicolo.id}")
        link = payload["lex_unified_chat"]["renderer_blocks"][-1]["items"][1]["href"]
        assert parse_qs(urlsplit(link).query) == {
            "lex_collaboratore": [id_collega], "lex_ambito": [fascicolo.id],
            "lex_revoca": [accessi()[id_collega]["sharedAt"]],
        }
        assert id_collega in accessi()
        assert "Accesso al fascicolo revocato" in json.dumps(chiedi(conferma(payload)))
        assert id_collega not in accessi()
        assert "non è più disponibile" in json.dumps(chiedi(autorizza), ensure_ascii=False)

        cartella = f"/api/v1/clienti/{cliente.id}/condivisioni"
        assert id_collega in json.dumps(chiedi(f"Mostra i collaboratori disponibili per la cartella cliente id {cliente.id}"))
        proposta = chiedi(f"Condividi la cartella cliente id {cliente.id} con collega-lex come lettura")
        assert "notifica" in json.dumps(proposta)
        assert not notifiche
        assert "aggiunto" in json.dumps(chiedi(conferma(proposta)))
        assert any(voce["idUser"] == id_collega for voce in client.get(cartella).get_json()["collaborators"])
        proposta = chiedi(f"Revoca l’accesso di collega-lex alla cartella cliente id {cliente.id}")
        assert "notifica" in json.dumps(proposta) and len(notifiche) == 1
        assert "revocato" in json.dumps(chiedi(conferma(proposta)))
        assert all(voce["idUser"] != id_collega for voce in client.get(cartella).get_json()["collaborators"])
        assert [mail["destinatario"] for mail in notifiche] == ["collega-lex@example.it"] * 2

        elenco = chiedi("Mostra i link temporanei attivi")
        assert "Link di prova" in json.dumps(elenco) and token not in json.dumps(elenco)
        revoca_link = f"Revoca il link temporaneo id {link_temporaneo.id} della cartella cliente id {cliente.id}"
        assert "Non risulta un link attivo" in chiedi(revoca_link.replace(cliente.id, "inesistente"))["answer"]
        assert "Non risulta un link attivo" in chiedi(revoca_link.replace(link_temporaneo.id, "inesistente"))["answer"]
        obsoleta = conferma(chiedi(revoca_link))
        with app.app_context():
            app.extensions["core_runtime"]["get_clienti"]().aggiorna(cliente.id, nome="Giulia Aggiornata")
        assert "Il link o la cartella è cambiato" in chiedi(obsoleta)["answer"]
        proposta = chiedi(revoca_link)
        with app.app_context():
            assert app.extensions["core_runtime"]["get_condivisioni"]().verifica_link_temporaneo(token) is not None
        [azione] = proposta["lex_unified_chat"]["renderer_blocks"][-1]["items"]
        assert azione["kind"] == "mutation" and azione["requires_confirmation"]
        conferma_link = azione["prompt"]
        assert "Link temporaneo revocato" in chiedi(conferma_link)["answer"]
        assert "non è più disponibile" in chiedi(conferma_link)["answer"]
        assert link_temporaneo.id not in json.dumps(chiedi("Mostra i link temporanei attivi"))
        with app.app_context():
            assert app.extensions["core_runtime"]["get_condivisioni"]().verifica_link_temporaneo(token) is None

        with app.app_context():
            registro = app.extensions["core_runtime"]["get_condivisioni"]()
            registro.crea_link_temporaneo(cliente.id, "operatore", ore_validita=-1)
        pulizia = chiedi("Pulisci le condivisioni scadute dello studio")
        comando_pulizia = conferma(pulizia)
        with app.app_context():
            registro = app.extensions["core_runtime"]["get_condivisioni"]()
            assert len(registro.piano_pulizia_scaduti()["link"]) == 1
            registro.crea_link_temporaneo(cliente.id, "operatore", ore_validita=-1)
        assert "sono cambiate" in json.dumps(chiedi(comando_pulizia))
        pulizia = chiedi("Pulisci le condivisioni scadute dello studio")
        conferma_pulizia = conferma(pulizia)
        permesso = Utente.ha_permesso
        with monkeypatch.context() as limitato:
            limitato.setattr(Utente, "ha_permesso", lambda utente, chiave: chiave != "utenti.scrivi" and permesso(utente, chiave))
            assert "non consente di pulire" in chiedi(conferma_pulizia)["answer"]
            with app.app_context():
                assert len(app.extensions["core_runtime"]["get_condivisioni"]().piano_pulizia_scaduti()["link"]) == 2
        assert "Link rimossi: 2" in json.dumps(chiedi(conferma_pulizia))
        assert "non è più disponibile" in chiedi(conferma_pulizia)["answer"]
        assert "non contiene condivisioni scadute" in chiedi("Pulisci le condivisioni scadute dello studio")["answer"]
        with app.app_context():
            assert not app.extensions["core_runtime"]["get_condivisioni"]().piano_pulizia_scaduti()["link"]

    assert "condivisione.fascicolo.condividi" in _audit(app)
    assert "condivisione.fascicolo.revoca" in _audit(app)
    assert "condivisione.link.revoca" in _audit(app)
    assert "condivisione.pulizia" in _audit(app)


def test_lex_archivia_con_zip_e_ripristina_lo_stesso_fascicolo(tmp_path: Path, monkeypatch):
    import json
    from zipfile import ZipFile

    from pct.auth import Utente

    app = _app(tmp_path)
    _crea_operatore(app)
    _, fascicolo = _seed_condivisioni(app)

    with app.test_client() as client:
        _login(client)

        def chiedi(domanda):
            response = client.post("/api/assistente/chat", json={"messages": [{"role": "user", "content": domanda}]})
            assert response.status_code == 200
            riga = next(riga for riga in response.get_data(as_text=True).splitlines() if riga.startswith("data: {"))
            return json.loads(riga[6:])["payload"]

        def azione(payload):
            return payload["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]["prompt"]

        def leggi():
            with app.app_context():
                return app.extensions["core_runtime"]["get_fascicoli"]().get(fascicolo.id)

        nativo = client.get(f"/api/v1/ui/fascicoli/{fascicolo.id}/quadro").get_json()
        quadro = chiedi(f"Mostra il quadro del fascicolo id {fascicolo.id}")
        schede_quadro = quadro["lex_unified_chat"]["renderer_blocks"]
        assert any(campo["value"] == nativo["stato"]["etichetta"] for campo in schede_quadro[0]["fields"])
        for riga in nativo["righe"]:
            if riga["tema"] in {"economia", "documenti"}:
                assert any(
                    campo["value"] == riga["testo"]
                    for scheda in schede_quadro for campo in scheda.get("fields", [])
                )

        proposta = chiedi(azione(chiedi(f"Archivia il fascicolo id {fascicolo.id}")))
        assert leggi().stato.value != "ARCHIVIATO"
        conferma = azione(proposta)
        assert conferma.startswith("Conferma archiviazione fascicolo ")
        discordante = conferma.replace("archiviazione", "eliminazione")
        assert "non corrisponde all’azione proposta" in chiedi(discordante)["answer"]
        assert leggi().stato.value != "ARCHIVIATO"
        confermato = chiedi(conferma)
        assert "archiviato con ZIP" in confermato["answer"]
        azioni = confermato["lex_unified_chat"]["renderer_blocks"][-1]["items"]
        href = next(voce["href"] for voce in azioni if voce["label"] == "Scarica ZIP fascicolo")
        indice = next(voce["prompt"] for voce in azioni if voce["label"] == "Mostra indice ZIP")
        assert "indice_documenti.json" in json.dumps(chiedi(indice))
        scaricato = client.get(href)
        assert scaricato.status_code == 200 and scaricato.headers["Content-Disposition"].startswith("attachment")
        archiviato = leggi()
        assert archiviato.stato.value == "ARCHIVIATO"
        assert scaricato.data == Path(archiviato.archivio.percorso_zip).read_bytes()
        with ZipFile(archiviato.archivio.percorso_zip) as zip_fascicolo:
            assert json.loads(zip_fascicolo.read("fascicolo.json"))["id"] == fascicolo.id
        domanda_archivio = "Mostra i fascicoli archiviati"
        elenco = chiedi(domanda_archivio)
        scheda = next(
            blocco for blocco in elenco["lex_unified_chat"]["renderer_blocks"]
            if blocco.get("title") == fascicolo.titolo
        )
        catalogo = next(
            blocco for blocco in elenco["lex_unified_chat"]["renderer_blocks"]
            if blocco.get("title") == "Azioni del catalogo"
        )
        href_csv = next(voce["href"] for voce in catalogo["items"] if voce["label"].endswith("CSV"))
        export = client.get(href_csv)
        assert export.status_code == 200 and export.mimetype == "text/csv"
        assert fascicolo.titolo in export.get_data(as_text=True)
        assert len(export.get_data(as_text=True).strip().splitlines()) == 2
        pdf_lex = chiedi(f'Esporta i fascicoli archiviati cerca “{fascicolo.titolo}” in PDF')
        azione_pdf = pdf_lex["lex_unified_chat"]["renderer_blocks"][0]["items"][0]
        pdf = client.get(azione_pdf["href"])
        assert pdf.status_code == 200 and pdf.mimetype == "application/pdf"
        assert pdf.data.startswith(b"%PDF-")
        ripristino = next(voce["prompt"] for voce in scheda["actions"] if voce["label"] == "Prepara il ripristino")
        proposta = chiedi(ripristino)
        assert leggi().stato.value == "ARCHIVIATO"
        assert "ripristinato nello stato Aperto" in chiedi(azione(proposta))["answer"]
        assert leggi().stato.value == "APERTO"
        assert fascicolo.titolo not in json.dumps(chiedi(domanda_archivio), ensure_ascii=False)

        assert "Il fascicolo non è archiviato" in chiedi(f"Ripristina in chat il fascicolo ID {fascicolo.id}")["answer"]
        assert "Indica un solo fascicolo visibile" in chiedi("Sospendi in chat il fascicolo ID inesistente")["answer"]
        domanda_sospendi = azione(chiedi(f"Sospendi il fascicolo id {fascicolo.id}"))
        conferma_sospensione = azione(chiedi(domanda_sospendi))
        assert leggi().stato.value == "APERTO"
        permesso = Utente.ha_permesso
        with monkeypatch.context() as limitato:
            limitato.setattr(Utente, "ha_permesso", lambda utente, chiave: chiave != "fascicoli.scrivi" and permesso(utente, chiave))
            assert "non consente" in chiedi(conferma_sospensione)["answer"]
            assert "non consente" in chiedi(domanda_sospendi)["answer"]
        with app.app_context():
            app.extensions["core_runtime"]["get_fascicoli"]().aggiorna(fascicolo.id, note="Nuova revisione di prova")
        assert "Il fascicolo è cambiato" in chiedi(conferma_sospensione)["answer"]
        assert leggi().stato.value == "APERTO"
        conferma_sospensione = azione(chiedi(domanda_sospendi))
        assert "Fascicolo sospeso" in chiedi(conferma_sospensione)["answer"]
        assert "stato attuale" in chiedi(domanda_sospendi)["answer"].lower()
        assert leggi().stato.value == "SOSPESO"
        proposta = chiedi(f"Riprendi in chat il fascicolo id {fascicolo.id}")
        assert "stato In corso" in chiedi(azione(proposta))["answer"]
        assert leggi().stato.value == "IN_CORSO"
        proposta = chiedi(azione(chiedi(f'Definisci il fascicolo id {fascicolo.id} con esito "Accordo di prova"')))
        assert leggi().stato.value == "IN_CORSO"
        assert "Fascicolo definito con ZIP" in chiedi(azione(proposta))["answer"]
        definito = leggi()
        assert definito.stato.value == "DEFINITO"
        assert definito.archivio.esito_finale == "Accordo di prova"
        assert Path(definito.archivio.percorso_zip).is_file()

        disattiva = f"Disattiva i controlli automatici di conformità del fascicolo id {fascicolo.id}"
        leggi_controlli = f"Mostra i controlli automatici di conformità del fascicolo id {fascicolo.id}"
        proposta = chiedi(disattiva)
        assert leggi().compliance_controls_enabled
        permesso = Utente.ha_permesso
        with monkeypatch.context() as limitato:
            limitato.setattr(Utente, "ha_permesso", lambda utente, chiave: chiave != "fascicoli.scrivi" and permesso(utente, chiave))
            stato = chiedi(leggi_controlli)
            assert "Attivi" in json.dumps(stato) and "Prepara modifica" not in json.dumps(stato)
            assert "non consente" in chiedi(azione(proposta))["answer"]
        with app.app_context():
            app.extensions["core_runtime"]["get_fascicoli"]().aggiorna(fascicolo.id, note="Nuova revisione di conformità")
        assert "Il fascicolo è cambiato" in chiedi(azione(proposta))["answer"]
        assert leggi().compliance_controls_enabled
        conferma = azione(chiedi(disattiva))
        assert "Controlli automatici disattivati" in chiedi(conferma)["answer"]
        assert "non è più disponibile" in chiedi(conferma)["answer"]
        assert "già nello stato" in chiedi(disattiva)["answer"]
        assert not leggi().compliance_controls_enabled
        stato = chiedi(f"Mostra i controlli automatici di conformità del fascicolo id {fascicolo.id}")
        assert "Disattivati" in json.dumps(stato)
        proposta = chiedi(f"Attiva i controlli automatici di conformità del fascicolo id {fascicolo.id}")
        assert "Controlli automatici attivati" in chiedi(azione(proposta))["answer"]
        assert leggi().compliance_controls_enabled

        prima = leggi()
        base_modifica = f"Modifica i dati del fascicolo id {fascicolo.id} "
        proposta = chiedi(base_modifica + '{"titolo":"Titolo aggiornato in Lex","note":"Nota operativa di prova"}')
        assert leggi().titolo == prima.titolo
        assert "Dati del fascicolo aggiornati" in chiedi(azione(proposta))["answer"]
        dopo = leggi()
        assert dopo.titolo == "Titolo aggiornato in Lex" and dopo.note == "Nota operativa di prova"
        assert dopo.id_cliente == prima.id_cliente and dopo.numero_rg == prima.numero_rg and dopo.tribunale == prima.tribunale
        assert "campo modificabile" in chiedi(base_modifica + '{"id_cliente":"altro"}')["answer"]
        proposta = chiedi(base_modifica + '{"note":"Proposta superata"}')
        with app.app_context():
            app.extensions["core_runtime"]["get_fascicoli"]().aggiorna(fascicolo.id, note="Modifica concorrente")
        assert "Il fascicolo è cambiato" in chiedi(azione(proposta))["answer"]
        assert leggi().note == "Modifica concorrente"

        proposta = chiedi(f'Aggiungi in chat la nota "Promemoria di prova" al fascicolo id {fascicolo.id}')
        assert leggi().note == "Modifica concorrente"
        assert "Dati del fascicolo aggiornati" in chiedi(azione(proposta))["answer"]
        assert leggi().note == "Modifica concorrente\nPromemoria di prova"
        richiesta = chiedi(f'Modifica le note operative del fascicolo id {fascicolo.id} con "Nota sostitutiva"')
        proposta = chiedi(azione(richiesta))
        assert "Dati del fascicolo aggiornati" in chiedi(azione(proposta))["answer"]
        assert leggi().note == "Nota sostitutiva"

        from pct.fascicoli import GestioneFascicoli, TipoDocumento

        with app.app_context():
            gestore = app.extensions["core_runtime"]["get_fascicoli"]()
            documento = gestore.aggiungi_documento(fascicolo.id, "prova.txt", TipoDocumento.ALTRO, b"Documento di collaudo")
        cartella_doc = Path(app.config["FASCICOLI_DOCS"])
        originale = (cartella_doc / documento.percorso).read_bytes()
        proposta = chiedi(f"Elimina il fascicolo id {fascicolo.id}")
        assert "recupero manuale" in proposta["answer"]
        assert leggi() is not None
        comando = azione(proposta)
        assert "Fascicolo rimosso" in chiedi(comando)["answer"]
        assert leggi() is None
        assert "non è più disponibile" in chiedi(comando)["answer"]
        conservato, = (cartella_doc / GestioneFascicoli.CESTINO_FASCICOLI).glob(f"{fascicolo.id}-*")
        assert json.loads((conservato / "fascicolo.json").read_text(encoding="utf-8"))["id"] == fascicolo.id
        assert (conservato / Path(documento.percorso).name).read_bytes() == originale
