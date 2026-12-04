"""Guardrail SQL e API: non attestano un deposito esterno o prove hardware."""
from types import SimpleNamespace

import pytest
from flask import Flask, g

from pct.fascicoli import GestioneFascicoli, TipoFascicolo
from pct.mediazione_procedimenti import MediazioneProcedimentiRepository, normalizza
from pct.storage import StudioDB
from web.bootstrap.mediazione_fascicolo_routes import register_mediazione_fascicolo_routes


@pytest.fixture
def procedure(tmp_path):
    db = StudioDB.get(str(tmp_path / "studio.db"))
    manager = GestioneFascicoli(db_path=str(tmp_path / "fascicoli.json"),
        documents_dir=str(tmp_path / "documenti"), archive_dir=str(tmp_path / "archivio"), studio_db=db)
    case = manager.nuovo(titolo="Prova mediazione", tipo=TipoFascicolo.CIVILE)
    return manager, case, MediazioneProcedimentiRepository(db)


def test_sql_version_conflict_rolls_back_without_losing_audit(procedure):
    _, case, repo = procedure
    payload = normalizza({"titolo": "Bozza riservata"}, set())
    identifier = repo.salva(case.id, "", 0, payload, "avvocato")
    repo.salva(case.id, identifier, 1, dict(payload, titolo="Revisione"), "avvocato")
    with pytest.raises(ValueError, match="aggiornato altrove"):
        repo.salva(case.id, identifier, 1, payload, "altro")
    assert repo.lista(case.id)[0]["titolo"] == "Revisione"
    assert repo.lista(case.id)[0]["versione"] == 2
    assert len(repo.audit(case.id)) == 2
    assert repo.lista("altro-fascicolo") == repo.audit("altro-fascicolo") == []
    with pytest.raises(ValueError):
        repo.salva("altro-fascicolo", identifier, 2, payload, "altro")


def test_missing_sql_never_falls_back_to_json():
    with pytest.raises(RuntimeError, match="nessun salvataggio su JSON"):
        MediazioneProcedimentiRepository(None)


def test_editor_copy_is_linked_only_to_its_registered_module_and_delivery_is_idempotent(procedure):
    _, case, repo = procedure
    payload = normalizza({"titolo": "Decisione manuale conservata", "modulo_verificato": True}, set())
    payload.update(organismo_numero="429", modulo_ufficiale_documento="originale",
                   moduli_organismo=[{"documento": "originale", "fonte": {"organismo_numero": "429"}, "copie_compilate": []}])
    identifier = repo.salva(case.id, "", 0, payload, "avvocato")
    assert repo.collega_copia_modulo(case.id, "originale", "copia", {"originale", "copia"}, "avvocato") == [identifier]
    revision = repo.db.conn.execute("SELECT revision FROM operational_live_revisions WHERE domain='fascicoli'").fetchone()[0]
    updated = repo.lista(case.id)[0]
    assert updated["moduli_organismo"][0]["copie_compilate"] == ["copia"]
    assert updated["modulo_compilato_documento"] == "copia"
    assert updated["titolo"] == "Decisione manuale conservata" and updated["modulo_verificato"]
    assert updated["stato"] == "bozza" and not updated["data_deposito"]
    assert repo.collega_copia_modulo(case.id, "originale", "copia", {"originale", "copia"}, "avvocato") == [identifier]
    assert len(repo.audit(case.id)) == 2 and repo.lista(case.id)[0]["versione"] == 2
    assert repo.db.conn.execute("SELECT revision FROM operational_live_revisions WHERE domain='fascicoli'").fetchone()[0] == revision
    assert repo.collega_copia_modulo("altro-fascicolo", "originale", "copia", {"originale", "copia"}, "avvocato") == []
    with pytest.raises(ValueError, match="fascicolo corrente"):
        repo.collega_copia_modulo(case.id, "originale", "esterno", {"originale", "copia"}, "avvocato")


def test_editor_copy_rebases_a_concurrent_change_without_overwriting_manual_data(procedure, monkeypatch):
    _, case, repo = procedure
    payload = normalizza({}, set())
    payload.update(organismo_numero="429", modulo_ufficiale_documento="originale",
                   moduli_organismo=[{"documento": "originale", "fonte": {"organismo_numero": "429"}, "copie_compilate": []}])
    identifier = repo.salva(case.id, "", 0, payload, "avvocato")
    native_save = repo.salva
    attempts = []

    def competing_save(fid, pid, version, data, actor):
        if not attempts:
            attempts.append(True)
            native_save(fid, pid, version, dict(payload, note_riservate="Nota concorrente da preservare"), "altro")
        return native_save(fid, pid, version, data, actor)

    monkeypatch.setattr(repo, "salva", competing_save)
    assert repo.collega_copia_modulo(case.id, "originale", "copia", {"originale", "copia"}, "avvocato") == [identifier]
    assert repo.lista(case.id)[0]["note_riservate"] == "Nota concorrente da preservare"
    assert repo.lista(case.id)[0]["moduli_organismo"][0]["copie_compilate"] == ["copia"]
    assert len(repo.audit(case.id)) == 3


def test_viewer_registers_only_a_confirmed_native_copy_and_keeps_external_text_protected(procedure, monkeypatch, tmp_path):
    from flask import jsonify
    import web.helpers
    from web.bootstrap.viewer_editor_routes import register_viewer_editor_routes

    manager, case, repo = procedure
    original = SimpleNamespace(id="originale", nome="Modulo.pdf", tags=["modulo_organismo"], hash_sha256="a" * 64)
    copied = SimpleNamespace(id="copia", nome="Modulo (copia).pdf", tags=[], hash_sha256="b" * 64)
    case.documenti = [original, copied]
    payload = normalizza({}, set())
    payload.update(organismo_numero="429", modulo_ufficiale_documento=original.id,
                   moduli_organismo=[{"documento": original.id, "fonte": {"organismo_numero": "429"}, "copie_compilate": []}])
    repo.salva(case.id, "", 0, payload, "avvocato")
    monkeypatch.setattr(web.helpers, "get_fascicoli", lambda: SimpleNamespace(get=lambda fid: case if fid == case.id else None, _studio_db=manager._studio_db))
    monkeypatch.setattr(web.helpers, "_cfg", lambda _: str(tmp_path / "fascicoli.json"))
    app = Flask(__name__)

    @app.before_request
    def user():
        g.utente_corrente = SimpleNamespace(id="avvocato", ha_permesso=lambda p: p in {"fascicoli.leggi", "fascicoli.scrivi"})

    app.view_functions["api_editor_pdf_overlay"] = lambda *_: jsonify(ok=True, destinazione="copia", documento={"id": copied.id})
    register_viewer_editor_routes(app)
    client = app.test_client()
    url = f"/api/v1/ui/fascicoli/{case.id}/documenti/{original.id}/editor-visualizzatore"
    body = {"destinazione": "copia", "expectedHash": original.hash_sha256, "annotations": [{"type": "text", "text": "Controllato"}]}
    headers = {"X-Requested-With": "XMLHttpRequest"}
    assert client.post(url, json=dict(body, annotations=[{"type": "replace"}]), headers=headers).status_code == 403
    assert repo.lista(case.id)[0]["moduli_organismo"][0]["copie_compilate"] == []
    response = client.post(url, json=body, headers=headers)
    assert response.status_code == 200 and response.json["mediazioni_collegate"]
    assert repo.lista(case.id)[0]["moduli_organismo"][0]["copie_compilate"] == [copied.id]


def test_multiple_attachments_are_deduplicated_and_bound_to_current_case():
    payload = normalizza({"allegati_documenti": ["a", "b", "a"]}, {"a", "b"})
    assert payload["allegati_documenti"] == ["a", "b"]
    for data in ({"allegati_documenti": ["esterno"]}, {"ricevuta_documento": "esterno"}):
        with pytest.raises(ValueError, match="fascicolo corrente"):
            normalizza(data, {"a"})


def test_reacquiring_identical_module_preserves_compiled_copies_and_manual_verification(procedure, monkeypatch):
    import web.bootstrap.mediazione_fascicolo_routes as routes

    manager, case, repo = procedure
    original = SimpleNamespace(id="originale", nome="Modulo.pdf")
    copied = SimpleNamespace(id="copia", nome="Copia.pdf")
    case.documenti = [original, copied]
    source = {"organismo_numero": "429", "sha256": "a" * 64, "url": "https://example.org/modulo.pdf"}
    payload = normalizza({"modulo_verificato": True, "note_riservate": "Conservare"}, set())
    payload.update(organismo_numero="429", modulo_ufficiale_documento=original.id,
                   modulo_compilato_documento=copied.id, modulo_fonte=source,
                   moduli_organismo=[{"documento": original.id, "nome": original.nome, "fonte": source, "copie_compilate": [copied.id]}])
    pid = repo.salva(case.id, "", 0, payload, "avvocato")
    monkeypatch.setattr(routes, "acquisisci_modulo", lambda *_: (b"%PDF-test", original.nome, source))
    monkeypatch.setattr(routes, "collega_organismo", lambda target, previous, _: target.update(moduli_organismo=previous["moduli_organismo"]))
    app = Flask(__name__)

    @app.before_request
    def user():
        g.utente_corrente = SimpleNamespace(id="avvocato", ha_permesso=lambda _: True)

    register_mediazione_fascicolo_routes(app, get_fascicoli=lambda: SimpleNamespace(get=lambda _: case, _studio_db=manager._studio_db),
        cliente_accessibile=lambda _: True, salva_documento_fascicolo=lambda *args, **kwargs: original, decrypt_doc=None)
    response = app.test_client().post(f"/api/fascicoli/{case.id}/mediazioni/{pid}/modulo", json={"versione": 1, "url": source["url"]})
    assert response.status_code == 200
    row = repo.lista(case.id)[0]
    assert row["versione"] == 1 and len(repo.audit(case.id)) == 1
    assert row["modulo_verificato"] and row["note_riservate"] == "Conservare"
    assert row["modulo_compilato_documento"] == copied.id and row["moduli_organismo"][0]["copie_compilate"] == [copied.id]


def test_draft_does_not_become_a_filing():
    draft = normalizza({}, set())
    assert draft["stato"] == "bozza" and not draft["data_deposito"]
    with pytest.raises(ValueError):
        normalizza(dict(draft, stato="depositata"), set())


def test_api_save_read_permissions_and_cross_case_id(procedure):
    manager, case, repo = procedure
    app = Flask(__name__)
    permissions = {"fascicoli.leggi", "fascicoli.scrivi"}

    @app.before_request
    def user():
        g.utente_corrente = SimpleNamespace(id="avvocato", ha_permesso=lambda p: p in permissions)

    register_mediazione_fascicolo_routes(app, get_fascicoli=lambda: manager,
        cliente_accessibile=lambda _: True, salva_documento_fascicolo=None, decrypt_doc=None)
    client = app.test_client()
    url = f"/api/fascicoli/{case.id}/mediazioni"
    response = client.post(url, json={"titolo": "Bozza controllata", "versione": 0})
    assert response.status_code == 200
    assert response.json["id_fascicolo"] == case.id
    assert response.json["source_of_truth"] == "sqlite"
    row = response.json["procedimenti"][0]
    assert row["stato"] == "bozza" and len(repo.audit(case.id)) == 1
    assert client.post(url, json={"id": "altrui", "versione": 1}).status_code == 403
    permissions.remove("fascicoli.scrivi")
    assert client.get(url).status_code == 200
    assert client.post(url, json={"versione": 0}).status_code == 403
    permissions.clear()
    assert client.get(url).status_code == 403
    assert len(repo.lista(case.id)) == 1


def test_lex_mediazione_legge_incontri_e_apre_il_procedimento_corretto(procedure, monkeypatch):
    from lex.http_mediazione_fascicolo import mediazione_fascicolo_http_payload

    gestore, pratica, repo = procedure
    identificativo = repo.salva(pratica.id, "", 0, normalizza({
        "titolo": "Mediazione accessi", "protocollo": "MED-21",
        "incontri": [{"data_ora": "2026-12-10T09:30", "luogo": "Sede di Milano", "note": "Primo incontro"}],
    }, set()), "avvocato")
    repo.salva(pratica.id, "", 0, normalizza({"titolo": "Mediazione altra", "protocollo": "MED-22"}, set()), "avvocato")
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: gestore)
    domanda = "Mostrami la mediazione «MED-21» del fascicolo"
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda _: False)
        assert "non consente" in mediazione_fascicolo_http_payload(domanda, pratica.id)["answer"]
        g.utente_corrente = SimpleNamespace(ha_permesso={"fascicoli.leggi"}.__contains__)
        risultato = mediazione_fascicolo_http_payload(domanda, pratica.id)
        scheda = risultato["lex_unified_chat"]["renderer_blocks"][0]
        assert scheda["title"] == "Mediazione accessi"
        assert {"label": "Incontro del 10/12/2026 09:30", "value": "Sede di Milano · Primo incontro"} in scheda["fields"]
        assert scheda["actions"][0]["href"] == f"/fascicoli/{pratica.id}#mediazione?fascicolo={pratica.id}&procedimento={identificativo}"
        assert "MED-22" not in str(risultato)


def test_lex_prepara_nuova_mediazione_senza_creare_il_procedimento(procedure, monkeypatch):
    from urllib.parse import parse_qs, urlsplit

    from lex.http_mediazione_fascicolo import mediazione_fascicolo_http_payload

    gestore, pratica, repo = procedure
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: gestore)
    domanda = "Prepara una nuova mediazione «Mediazione Lex» con oggetto «Accessi comuni» nel fascicolo"
    with Flask(__name__).test_request_context():
        abilitazioni = {"fascicoli.leggi"}
        g.utente_corrente = SimpleNamespace(ha_permesso=abilitazioni.__contains__)
        assert "non consente" in mediazione_fascicolo_http_payload(domanda, pratica.id)["answer"]
        abilitazioni.add("fascicoli.scrivi")
        risultato = mediazione_fascicolo_http_payload(domanda, pratica.id)
        scheda = risultato["lex_unified_chat"]["renderer_blocks"][0]
        link = urlsplit(scheda["actions"][0]["href"])
        assert link.path == f"/fascicoli/{pratica.id}"
        assert parse_qs(link.fragment.split("?", 1)[1]) == {
            "fascicolo": [pratica.id], "nuova": ["1"], "titolo": ["Mediazione Lex"], "oggetto": ["Accessi comuni"],
        }
        assert not repo.lista(pratica.id)


def test_lex_incontro_mediazione_vincola_la_bozza_a_procedimento_e_versione(procedure, monkeypatch, tmp_path):
    from urllib.parse import parse_qs, urlsplit

    from lex.http_mediazione_fascicolo import mediazione_fascicolo_http_payload

    gestore, pratica, repo = procedure
    identificativo = repo.salva(pratica.id, "", 0, normalizza({
        "titolo": "Mediazione accessi", "protocollo": "MED-21",
        "incontri": [{"data_ora": "2026-12-10T09:30", "luogo": "Prima sede"}],
    }, set()), "avvocato")
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: gestore)
    domanda = (
        "Aggiungi un incontro il 18/12/2026 alle 14:15 luogo «Sede nuova» "
        "nella mediazione «MED-21» del fascicolo"
    )
    app = Flask(__name__)
    app.config.update(SECRET_KEY="collaudo", FASCICOLI_DB=str(tmp_path / "fascicoli.json"))
    register_mediazione_fascicolo_routes(
        app, get_fascicoli=lambda: gestore, cliente_accessibile=lambda _: True,
        salva_documento_fascicolo=None, decrypt_doc=lambda dati: dati,
    )
    monkeypatch.setattr("web.services.registro_letture_runtime.percorso_registro", lambda: tmp_path / "letture.json")
    with app.test_request_context(method="POST"):
        abilitazioni = {"fascicoli.leggi"}
        g.utente_corrente = SimpleNamespace(id="qa", ha_permesso=abilitazioni.__contains__)
        assert "non consente" in mediazione_fascicolo_http_payload(domanda, pratica.id)["answer"]
        abilitazioni.add("fascicoli.scrivi")
        esito = mediazione_fascicolo_http_payload(domanda, pratica.id)
        link = esito["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["href"]
        dati = parse_qs(urlsplit(link).fragment.split("?", 1)[1])
        assert dati["procedimento"] == [identificativo] and dati["versione"] == ["1"]
        assert dati["data_ora"] == ["2026-12-18T14:15"] and dati["luogo"] == ["Sede nuova"]
        assert len(repo.lista(pratica.id)[0]["incontri"]) == 1
        assert "data e un orario validi" in mediazione_fascicolo_http_payload(
            domanda.replace("14:15", "26:15"), pratica.id,
        )["answer"]


        def conferma(payload):
            azioni = payload["lex_unified_chat"]["renderer_blocks"][0]["actions"]
            return next(azione["prompt"] for azione in azioni if azione.get("requires_confirmation"))

        precedente = conferma(esito)
        [salvato] = repo.lista(pratica.id)
        repo.salva(pratica.id, identificativo, salvato["versione"], dict(salvato, note_riservate="Nota preservata"), "studio")
        assert "procedimento è cambiato" in mediazione_fascicolo_http_payload(precedente)["answer"]
        proposta = conferma(mediazione_fascicolo_http_payload(domanda, pratica.id))
        assert "Incontro di mediazione registrato" in mediazione_fascicolo_http_payload(proposta)["answer"]
        assert "non è più valida" in mediazione_fascicolo_http_payload(proposta)["answer"]
        assert "già registrato" in mediazione_fascicolo_http_payload(domanda, pratica.id)["answer"]
    [salvato] = repo.lista(pratica.id)
    assert salvato["versione"] == 3 and salvato["note_riservate"] == "Nota preservata"
    assert [riga["luogo"] for riga in salvato["incontri"]] == ["Prima sede", "Sede nuova"]


def test_lex_registra_deposito_proroga_ed_esito_di_mediazione_nella_api_nativa(procedure, monkeypatch, tmp_path):
    from lex.orchestrator_http import _harness_http_payload

    gestore, pratica, repo = procedure
    ids = {"ISTANZA", "RICEVUTA", "VERBALE", "ACCORDO", "PROROGA", "ALLEGATO"}
    pratica.documenti.extend(SimpleNamespace(id=did, nome=f"{did}.pdf", hash_sha256="a" * 64) for did in ids)
    dati = normalizza({
        "titolo": "Mediazione collaudo", "protocollo": "MED-21", "organismo_numero": "123", "sede_id": "collaudo",
        "oggetto": "Accessi", "ragioni": "Ragioni di prova", "competenza": "Verifica", "valore": "1000",
        "parti": [{"nome": "Parte istante", "ruolo": "istante"}, {"nome": "Parte invitata", "ruolo": "invitata"}],
        "competenza_verificata": True, "informativa_avvocato": True, "riservatezza_verificata": True, "modulo_verificato": True,
    }, ids)
    identificativo = repo.salva(pratica.id, "", 0, dati, "avvocato")
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: gestore)
    monkeypatch.setattr("web.services.registro_letture_runtime.percorso_registro", lambda: tmp_path / "letture.json")
    monkeypatch.setattr("web.services.mediazione_fascicolo.organismo", lambda _, numero: {
        "numero": numero, "nome": "Organismo di prova", "sito": "", "registro_fonte": "Collaudo",
        "registro_verificato_il": "2026-01-01", "sedi": [{"id": "collaudo"}],
    })
    app = Flask(__name__)
    app.config.update(SECRET_KEY="collaudo", FASCICOLI_DB=str(tmp_path / "fascicoli.json"))
    register_mediazione_fascicolo_routes(
        app, get_fascicoli=lambda: gestore, cliente_accessibile=lambda _: True,
        salva_documento_fascicolo=None, decrypt_doc=lambda dati: dati,
    )

    with app.test_request_context(method="POST"):
        permessi = {"fascicoli.leggi", "fascicoli.scrivi"}
        g.utente_corrente = SimpleNamespace(id="qa", ha_permesso=permessi.__contains__)

        def lex(testo, fascicolo_id=""):
            return _harness_http_payload(testo, attachments=[], data={"fascicolo_id": fascicolo_id})

        def prepara(comando):
            scheda, = lex(comando, pratica.id)["lex_unified_chat"]["renderer_blocks"]
            return next(azione["prompt"] for azione in scheda["actions"] if azione.get("requires_confirmation"))

        def corrente():
            [procedimento] = repo.lista(pratica.id)
            assert procedimento["id"] == identificativo
            return procedimento

        deposito = (
            "Registra il deposito effettivo del 01/12/2026 istanza «ISTANZA.pdf» ricevuta «RICEVUTA.pdf» "
            "nella mediazione «MED-21» del fascicolo"
        )
        conferma = prepara(deposito)
        assert corrente()["stato"] == "bozza"
        assert "non corrisponde all’azione" in lex(conferma.replace("deposito di mediazione", "esito di mediazione"))["answer"]
        documento = next(doc for doc in pratica.documenti if doc.id == "RICEVUTA")
        documento.hash_sha256 = "b" * 64
        assert "documenti della mediazione sono cambiati" in lex(conferma)["answer"]
        assert corrente()["versione"] == 1
        conferma = prepara(deposito)
        permessi.remove("fascicoli.scrivi")
        assert "non consente di modificare" in lex(conferma)["answer"]
        permessi.add("fascicoli.scrivi")
        assert "Deposito di mediazione registrato" in lex(conferma)["answer"]
        assert corrente()["stato"] == "depositata"
        assert corrente()["ricevuta_documento"] == "RICEVUTA"
        assert "non è più valida" in lex(conferma)["answer"]

        proroga = (
            "Aggiungi una proroga con accordo del 01/05/2027 e nuova scadenza al 01/07/2027 documento «PROROGA.pdf» "
            "nella mediazione «MED-21» del fascicolo"
        )
        superata = prepara(proroga)
        precedente = corrente()
        repo.salva(pratica.id, identificativo, precedente["versione"], dict(precedente, note_riservate="Nota di prova"), "studio")
        assert "procedimento è cambiato" in lex(superata)["answer"]
        assert not corrente()["proroghe"]
        assert "Proroga di mediazione registrata" in lex(prepara(proroga))["answer"]
        assert corrente()["proroghe"][0]["scadenza"] == "2027-07-01"
        assert corrente()["note_riservate"] == "Nota di prova"

        esito = (
            "Registra la conclusione con accordo il 15/05/2027 verbale «VERBALE.pdf» accordo «ACCORDO.pdf» "
            "nella mediazione «MED-21» del fascicolo"
        )
        conferma = prepara(esito)
        assert corrente()["stato"] == "depositata"
        assert "Esito di mediazione registrato" in lex(conferma)["answer"]
        finale = corrente()
        assert finale["stato"] == "accordo" and finale["accordo_documento"] == "ACCORDO"
        assert finale["verbale_documento"] == "VERBALE" and finale["versione"] == 5

        collega = "Collega il documento «ALLEGATO.pdf» come allegato nella mediazione «MED-21» del fascicolo"
        collega_nonce = prepara(collega)
        assert not corrente()["allegati_documenti"]
        assert "Documento di mediazione collegato" in lex(collega_nonce)["answer"]
        assert corrente()["allegati_documenti"] == ["ALLEGATO"]
        scollega_nonce = prepara(collega.replace("Collega", "Scollega"))
        assert "Documento di mediazione scollegato" in lex(scollega_nonce)["answer"]
        assert not corrente()["allegati_documenti"]
        assert corrente()["accordo_documento"] == "ACCORDO"
        assert any(doc.id == "ALLEGATO" for doc in pratica.documenti)

        nuova = prepara('Crea un procedimento di mediazione intitolato "Nuova prova" con oggetto "Accessi comuni" del fascicolo')
        assert len(repo.lista(pratica.id)) == 1
        creata = lex(nuova)
        assert "salvato in bozza" in creata["answer"]
        nuovo, = [voce for voce in repo.lista(pratica.id) if voce["id"] != identificativo]
        assert nuovo["titolo"] == "Nuova prova" and nuovo["oggetto"] == "Accessi comuni"
        assert nuovo["stato"] == "bozza" and nuovo["versione"] == 1
        assert nuovo["id"] in creata["lex_unified_chat"]["renderer_blocks"][0]["items"][0]["href"]
        assert "non è più valida" in lex(nuova)["answer"]


def test_lex_bozza_mediazione_distingue_preparazione_e_download_salvato(procedure, monkeypatch):
    from lex.http_mediazione_fascicolo import mediazione_fascicolo_http_payload

    gestore, pratica, repo = procedure
    payload = normalizza({"titolo": "Mediazione accessi", "protocollo": "MED-21"}, set())
    identificativo = repo.salva(pratica.id, "", 0, payload, "avvocato")
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: gestore)
    domanda = "Prepara la bozza PDF della mediazione «MED-21» del fascicolo"
    with Flask(__name__).test_request_context():
        abilitazioni = {"fascicoli.leggi"}
        g.utente_corrente = SimpleNamespace(ha_permesso=abilitazioni.__contains__)
        assert "non consente" in mediazione_fascicolo_http_payload(domanda, pratica.id)["answer"]
        abilitazioni.add("fascicoli.scrivi")
        esito = mediazione_fascicolo_http_payload(domanda, pratica.id)
        scheda = esito["lex_unified_chat"]["renderer_blocks"][0]
        assert scheda["actions"][0]["href"] == f"/fascicoli/{pratica.id}#mediazione?fascicolo={pratica.id}&procedimento={identificativo}"
        assert not repo.lista(pratica.id)[0]["bozza_documento"]
        apri = domanda.replace("Prepara", "Scarica")
        assert "Non risulta una bozza" in mediazione_fascicolo_http_payload(apri, pratica.id)["answer"]
        pratica.documenti.append(SimpleNamespace(id="DOC1"))
        repo.salva(pratica.id, identificativo, 1, dict(payload, bozza_documento="DOC1"), "avvocato")
        abilitazioni.remove("fascicoli.scrivi")
        esito = mediazione_fascicolo_http_payload(apri, pratica.id)
        scheda = esito["lex_unified_chat"]["renderer_blocks"][0]
        assert scheda["actions"][-1]["href"] == f"/fascicoli/{pratica.id}/documenti/DOC1/scarica"


def test_lex_documenti_mediazione_filtra_verbali_e_rispetta_appartenenza(procedure, monkeypatch):
    from lex.http_mediazione_fascicolo import mediazione_fascicolo_http_payload

    gestore, pratica, repo = procedure
    ids = {"VERBALE", "RICEVUTA", "ALTRO", "NON_PRESENTE", "PROROGA", "GIUDICE", "MODULO", "COMPILATO"}
    pratica.documenti.extend(SimpleNamespace(id=did, nome=f"{did}.pdf") for did in ids if did != "NON_PRESENTE")
    record = normalizza({
        "titolo": "Mediazione accessi", "protocollo": "MED-21", "ricevuta_documento": "RICEVUTA",
        "data_deposito": "2026-11-01",
        "proroghe": [{"data_accordo": "2026-12-01", "scadenza": "2027-06-01", "documento": "PROROGA",
                     "comunicazione_giudice_documento": "GIUDICE"}],
        "allegati_documenti": ["VERBALE", "NON_PRESENTE"],
        "incontri": [{"data_ora": "2026-12-10T09:30", "verbale_documento": "VERBALE"}],
    }, ids)
    record["moduli_organismo"] = [{"documento": "MODULO", "copie_compilate": ["COMPILATO"]}]
    procedimento_id = repo.salva(pratica.id, "", 0, record, "avvocato")
    repo.salva(pratica.id, "", 0, normalizza({
        "titolo": "Altra mediazione", "protocollo": "MED-22", "allegati_documenti": ["ALTRO"],
    }, ids), "avvocato")
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: gestore)
    domanda = "Mostrami i documenti collegati della mediazione «MED-21» del fascicolo"
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso={"fascicoli.leggi"}.__contains__)
        risultato = mediazione_fascicolo_http_payload(domanda, pratica.id)
        schede = risultato["lex_unified_chat"]["renderer_blocks"][:-1]
        assert [scheda["title"] for scheda in schede] == [
            "RICEVUTA.pdf", "VERBALE.pdf", "PROROGA.pdf", "GIUDICE.pdf", "MODULO.pdf", "COMPILATO.pdf",
        ]
        assert schede[1]["subtitle"] == "Verbale incontro 1 · Allegato"
        assert schede[1]["actions"][0]["href"] == f"/fascicoli/{pratica.id}/documenti/VERBALE/visualizza"
        solo_verbali = mediazione_fascicolo_http_payload(domanda.replace("documenti collegati", "verbali"), pratica.id)
        assert [scheda["title"] for scheda in solo_verbali["lex_unified_chat"]["renderer_blocks"][:-1]] == ["VERBALE.pdf"]


        for tema, attesi in (
            ("documenti di proroga", {"PROROGA.pdf": "Accordo di proroga", "GIUDICE.pdf": "Comunicazione al giudice della proroga"}),
            ("moduli dell’organismo", {"MODULO.pdf": "Modulo acquisito", "COMPILATO.pdf": "Copia compilata"}),
        ):
            risposta = mediazione_fascicolo_http_payload(domanda.replace("documenti collegati", tema), pratica.id)
            assert {scheda["title"]: scheda["subtitle"] for scheda in risposta["lex_unified_chat"]["renderer_blocks"][:-1]} == attesi

        ulteriori = [f"FILE-{n}" for n in range(1, 10)]
        pratica.documenti.extend(SimpleNamespace(id=did, nome=f"{did}.pdf") for did in ulteriori)
        record["allegati_documenti"].extend(ulteriori)
        repo.salva(pratica.id, procedimento_id, 1, record, "avvocato")
        prima = mediazione_fascicolo_http_payload(domanda.replace("documenti collegati", "allegati"), pratica.id)
        assert "Pagina 1 di 2" in prima["answer"]
        schede = prima["lex_unified_chat"]["renderer_blocks"]
        assert [scheda["title"] for scheda in schede[:-1]] == ["VERBALE.pdf", *[f"FILE-{n}.pdf" for n in range(1, 8)]]
        avanti = schede[-1]["items"][-1]
        assert avanti["label"] == "Pagina successiva"
        seconda = mediazione_fascicolo_http_payload(avanti["prompt"])
        assert "Pagina 2 di 2" in seconda["answer"]
        schede = seconda["lex_unified_chat"]["renderer_blocks"]
        assert [scheda["title"] for scheda in schede[:-1]] == ["FILE-8.pdf", "FILE-9.pdf"]
        assert schede[-1]["items"][-1]["label"] == "Pagina precedente"
        pagina_assente = mediazione_fascicolo_http_payload(avanti["prompt"].replace("pagina 2", "pagina 3"))
        assert "Ultima pagina dei documenti disponibili 2" in pagina_assente["answer"]


def test_lex_collega_documento_mediazione_dal_fascicolo_senza_sovrascrivere(procedure, monkeypatch):
    from urllib.parse import parse_qs, urlsplit

    from lex.http_mediazione_fascicolo import mediazione_fascicolo_http_payload

    gestore, pratica, repo = procedure
    pratica.documenti.extend([
        SimpleNamespace(id="DOC1", nome="Ricevuta.pdf"),
        SimpleNamespace(id="DOC2", nome="Allegato.pdf"),
    ])
    identificativo = repo.salva(pratica.id, "", 0, normalizza({
        "titolo": "Mediazione accessi", "protocollo": "MED-21", "ricevuta_documento": "DOC1",
    }, {"DOC1", "DOC2"}), "avvocato")
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: gestore)
    domanda = "Collega il documento «Allegato.pdf» come allegato alla mediazione «MED-21» del fascicolo"
    with Flask(__name__).test_request_context():
        abilitazioni = {"fascicoli.leggi"}
        g.utente_corrente = SimpleNamespace(ha_permesso=abilitazioni.__contains__)
        assert "non consente" in mediazione_fascicolo_http_payload(domanda, pratica.id)["answer"]
        abilitazioni.add("fascicoli.scrivi")
        esito = mediazione_fascicolo_http_payload(domanda, pratica.id)
        link = esito["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["href"]
        dati = parse_qs(urlsplit(link).fragment.split("?", 1)[1])
        assert dati["procedimento"] == [identificativo] and dati["versione"] == ["1"]
        assert dati["documento"] == ["DOC2"] and dati["campo"] == ["allegati_documenti"]
        assert not repo.lista(pratica.id)[0]["allegati_documenti"]
        assert "già un documento collegato" in mediazione_fascicolo_http_payload(
            domanda.replace("come allegato", "come ricevuta"), pratica.id,
        )["answer"]
        assert "un solo documento del fascicolo" in mediazione_fascicolo_http_payload(
            domanda.replace("Allegato.pdf", "Esterno.pdf"), pratica.id,
        )["answer"]
        scollega = "Scollega il documento «Ricevuta.pdf» come ricevuta dalla mediazione «MED-21» del fascicolo"
        proposta_scollega = mediazione_fascicolo_http_payload(scollega, pratica.id)
        link = proposta_scollega["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["href"]
        dati = parse_qs(urlsplit(link).fragment.split("?", 1)[1])
        assert dati["azione_doc"] == ["scollega"] and dati["campo"] == ["ricevuta_documento"]
        assert dati["documento"] == ["DOC1"] and dati["versione"] == ["1"]
        assert repo.lista(pratica.id)[0]["ricevuta_documento"] == "DOC1"
        assert "non risulta collegato" in mediazione_fascicolo_http_payload(
            scollega.replace("Ricevuta.pdf", "Allegato.pdf"), pratica.id,
        )["answer"]


def test_lex_storico_mediazione_filtra_prima_del_limite_del_registro(procedure, monkeypatch):
    from lex.http_mediazione_fascicolo import mediazione_fascicolo_http_payload

    gestore, pratica, repo = procedure
    richiesta = normalizza({"titolo": "Mediazione accessi", "protocollo": "MED-21"}, set())
    scelta = repo.salva(pratica.id, "", 0, richiesta, "utente-procedimento")
    repo.salva(pratica.id, scelta, 1, richiesta, "utente-procedimento")
    altra = normalizza({"titolo": "Mediazione altra", "protocollo": "MED-22"}, set())
    altro_id = repo.salva(pratica.id, "", 0, altra, "utente-altro")
    for versione in range(1, 101):
        repo.salva(pratica.id, altro_id, versione, altra, "utente-altro")
    assert all(riga["procedimento_id"] == altro_id for riga in repo.audit(pratica.id))
    assert not repo.audit("ALTRO-FASCICOLO", procedimento_id=scelta)
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: gestore)
    domanda = "Mostrami lo storico delle modifiche della mediazione «MED-21» del fascicolo"
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso={"fascicoli.leggi"}.__contains__)
        risultato = mediazione_fascicolo_http_payload(domanda, pratica.id)
        scheda, fonte = risultato["lex_unified_chat"]["renderer_blocks"]
        assert [riga["label"].split(" · ")[0] for riga in scheda["fields"]] == ["Versione 2", "Versione 1"]
        assert all(riga["value"] == "Salvataggio · Utente utente-procedimento" for riga in scheda["fields"])
        assert "utente-altro" not in str(risultato)
        assert f"procedimento={scelta}&storico=1" in fonte["items"][0]["href"]


def test_lex_parti_mediazione_filtrate_per_ruolo_e_difensore(procedure, monkeypatch):
    from lex.http_mediazione_fascicolo import mediazione_fascicolo_http_payload

    gestore, pratica, repo = procedure
    repo.salva(pratica.id, "", 0, normalizza({
        "titolo": "Mediazione accessi", "protocollo": "MED-21",
        "parti": [
            {"nome": "Alba Bianchi", "ruolo": "istante", "difensore": "Avv. Verdi", "pec": "alba@example.test"},
            {"nome": "Paolo Neri", "ruolo": "invitata"},
        ],
    }, set()), "avvocato")
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: gestore)
    domanda = "Mostrami le parti della mediazione «MED-21» del fascicolo"
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso={"fascicoli.leggi"}.__contains__)
        risultato = mediazione_fascicolo_http_payload(domanda, pratica.id)
        prima, seconda, fonte = risultato["lex_unified_chat"]["renderer_blocks"]
        assert (prima["title"], prima["subtitle"]) == ("Alba Bianchi", "Istante")
        assert {"label": "PEC", "value": "alba@example.test"} in prima["fields"]
        assert (seconda["title"], seconda["subtitle"]) == ("Paolo Neri", "Invitata")
        assert "procedimento=" in fonte["items"][0]["href"]
        con_difensore = mediazione_fascicolo_http_payload(domanda.replace("le parti", "i difensori"), pratica.id)
        scheda = con_difensore["lex_unified_chat"]["renderer_blocks"][0]
        assert scheda["fields"] == [{"label": "Difensore", "value": "Avv. Verdi"}]
        assert "Paolo Neri" not in str(con_difensore)
        solo_invitati = mediazione_fascicolo_http_payload(domanda.replace("le parti", "gli invitati"), pratica.id)
        assert "Alba Bianchi" not in str(solo_invitati) and "Paolo Neri" in str(solo_invitati)


def test_lex_parte_mediazione_precompila_cliente_visibile_e_rispetta_la_versione(procedure, monkeypatch, tmp_path):
    from urllib.parse import parse_qs, urlsplit

    from lex.http_mediazione_fascicolo import mediazione_fascicolo_http_payload
    from pct.clienti import Cliente, Indirizzo, Recapiti, TipoCliente

    gestore, pratica, repo = procedure
    identificativo = repo.salva(pratica.id, "", 0, normalizza({
        "titolo": "Mediazione accessi", "protocollo": "MED-21",
        "parti": [{"nome": "Parte istante", "ruolo": "istante"}],
    }, set()), "avvocato")
    cliente = Cliente(
        id="C1", tipo=TipoCliente.PERSONA_FISICA, nome="Alba", cognome="Bianchi",
        indirizzo_residenza=Indirizzo(via="Via Collaudo", civico="42"),
        recapiti=Recapiti(pec="alba@pec.example.test"),
    )
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: gestore)
    monkeypatch.setattr("web.helpers.get_clienti", lambda: SimpleNamespace(
        tutti=lambda **_: [cliente], get=lambda ident: cliente if ident == cliente.id else None,
    ))
    monkeypatch.setattr("web.services.registro_letture_runtime.percorso_registro", lambda: tmp_path / "letture.json")
    app = Flask(__name__)
    app.config.update(SECRET_KEY="collaudo", FASCICOLI_DB=str(tmp_path / "fascicoli.json"))
    register_mediazione_fascicolo_routes(
        app, get_fascicoli=lambda: gestore, cliente_accessibile=lambda _: True,
        salva_documento_fascicolo=None, decrypt_doc=lambda dati: dati,
    )
    domanda = "Aggiungi il cliente «C1» come aderente con difensore «Avv. Blu» alla mediazione «MED-21» del fascicolo"
    with app.test_request_context(method="POST"):
        abilitazioni = {"fascicoli.leggi", "fascicoli.scrivi"}
        g.utente_corrente = SimpleNamespace(id="qa", ha_permesso=abilitazioni.__contains__)
        assert "anagrafica visibile" in mediazione_fascicolo_http_payload(domanda, pratica.id)["answer"]
        abilitazioni.add("clienti.leggi")
        risultato = mediazione_fascicolo_http_payload(domanda, pratica.id)
        scheda = risultato["lex_unified_chat"]["renderer_blocks"][0]
        link = scheda["actions"][0]["href"]
        dati = parse_qs(urlsplit(link).fragment.split("?", 1)[1])
        assert dati["procedimento"] == [identificativo] and dati["versione"] == ["1"]
        assert dati["indirizzo"] == ["Via Collaudo 42"] and dati["pec"] == ["alba@pec.example.test"]
        assert dati["ruolo"] == ["aderente"] and dati["difensore"] == ["Avv. Blu"]
        assert len(repo.lista(pratica.id)[0]["parti"]) == 1

        def conferma(payload):
            azioni = payload["lex_unified_chat"]["renderer_blocks"][0]["actions"]
            return next(azione["prompt"] for azione in azioni if azione.get("requires_confirmation"))

        assert {"label": "PEC", "value": "alba@pec.example.test"} in scheda["fields"]
        obsoleta = conferma(risultato)
        cliente.recapiti.pec = "aggiornata@pec.example.test"
        assert "anagrafica della parte è cambiata" in mediazione_fascicolo_http_payload(obsoleta)["answer"]
        assert len(repo.lista(pratica.id)[0]["parti"]) == 1
        proposta = conferma(mediazione_fascicolo_http_payload(domanda, pratica.id))
        abilitazioni.remove("clienti.leggi")
        assert "non è più visibile" in mediazione_fascicolo_http_payload(proposta)["answer"]
        abilitazioni.add("clienti.leggi")
        proposta = conferma(mediazione_fascicolo_http_payload(domanda, pratica.id))
        assert "Parte aggiunta alla mediazione" in mediazione_fascicolo_http_payload(proposta)["answer"]
        parti = repo.lista(pratica.id)[0]["parti"]
        originale, aggiunta = parti
        assert aggiunta["nome"] == cliente.nome_completo and aggiunta["pec"] == cliente.recapiti.pec

        rimozione = f"Rimuovi la parte «{cliente.nome_completo}» come aderente dalla mediazione «MED-21» del fascicolo"
        proposta = conferma(mediazione_fascicolo_http_payload(rimozione, pratica.id))
        assert repo.lista(pratica.id)[0]["parti"] == [originale, aggiunta]
        assert "Parte rimossa dalla mediazione" in mediazione_fascicolo_http_payload(proposta)["answer"]
        assert repo.lista(pratica.id)[0]["parti"] == [originale]


def test_lex_rimuovi_parte_mediazione_seleziona_riga_e_ruolo_senza_mutare(procedure, monkeypatch):
    from urllib.parse import parse_qs, urlsplit

    from lex.http_mediazione_fascicolo import mediazione_fascicolo_http_payload

    gestore, pratica, repo = procedure
    identificativo = repo.salva(pratica.id, "", 0, normalizza({
        "titolo": "Mediazione accessi", "protocollo": "MED-21",
        "parti": [
            {"nome": "Alba Bianchi", "ruolo": "istante"},
            {"nome": "Alba Bianchi", "ruolo": "aderente"},
            {"nome": "Paolo Neri", "ruolo": "invitata"},
        ],
    }, set()), "avvocato")
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: gestore)
    domanda = "Rimuovi la parte «Alba Bianchi» dalla mediazione «MED-21» del fascicolo"
    with Flask(__name__).test_request_context():
        abilitazioni = {"fascicoli.leggi"}
        g.utente_corrente = SimpleNamespace(ha_permesso=abilitazioni.__contains__)
        assert "non consente" in mediazione_fascicolo_http_payload(domanda, pratica.id)["answer"]
        abilitazioni.add("fascicoli.scrivi")
        assert "Più parti" in mediazione_fascicolo_http_payload(domanda, pratica.id)["answer"]
        rimuovi_aderente = domanda.replace("dalla", "come aderente dalla")
        scheda = mediazione_fascicolo_http_payload(rimuovi_aderente, pratica.id)["lex_unified_chat"]["renderer_blocks"][0]
        link = scheda["actions"][0]["href"]
        dati = parse_qs(urlsplit(link).fragment.split("?", 1)[1])
        assert dati["procedimento"] == [identificativo] and dati["versione"] == ["1"]
        assert dati["rimuovi_indice"] == ["1"] and dati["ruolo"] == ["aderente"]
        assert len(repo.lista(pratica.id)[0]["parti"]) == 3
        assert "almeno una parte istante" in mediazione_fascicolo_http_payload(
            domanda.replace("dalla", "come istante dalla"), pratica.id,
        )["answer"]


def test_lex_calendario_mediazione_riusa_date_native_e_documento_della_proroga(procedure, monkeypatch):
    from lex.http_mediazione_fascicolo import mediazione_fascicolo_http_payload
    from pct.mediazione_procedimenti import calendario

    gestore, pratica, repo = procedure
    pratica.documenti.append(SimpleNamespace(id="DOC1", nome="Accordo.pdf"))
    dati = normalizza({
        "titolo": "Mediazione accessi", "protocollo": "MED-21", "data_deposito": "2026-12-01",
        "proroghe": [{"data_accordo": "2027-05-01", "scadenza": "2027-07-01", "documento": "DOC1"}],
    }, {"DOC1"})
    repo.salva(pratica.id, "", 0, dati, "avvocato")
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: gestore)
    domanda = "Mostrami il calendario della mediazione «MED-21» del fascicolo"
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso={"fascicoli.leggi"}.__contains__)
        risposta = mediazione_fascicolo_http_payload(domanda, pratica.id)
        scheda, fonte = risposta["lex_unified_chat"]["renderer_blocks"]
        campi = {riga["label"]: riga["value"] for riga in scheda["fields"]}
        data_nativa = calendario(dati)["scadenza"]
        assert campi["Scadenza nel gestionale"] == "/".join(reversed(data_nativa.split("-")))
        assert campi["Proroga 1"] == "Accordo del 01/05/2027 · nuova scadenza 01/07/2027"
        assert fonte["items"][-1]["href"] == f"/fascicoli/{pratica.id}/documenti/DOC1/visualizza"
        solo = mediazione_fascicolo_http_payload(domanda.replace("il calendario", "le proroghe"), pratica.id)
        assert [riga["label"] for riga in solo["lex_unified_chat"]["renderer_blocks"][0]["fields"]] == ["Proroga 1"]


def test_lex_propone_proroga_mediazione_con_controlli_nativi_e_accordo_del_fascicolo(procedure, monkeypatch):
    from urllib.parse import parse_qs, urlsplit

    from lex.http_mediazione_fascicolo import mediazione_fascicolo_http_payload

    gestore, pratica, repo = procedure
    pratica.documenti.append(SimpleNamespace(id="DOC1", nome="Accordo.pdf"))
    identificativo = repo.salva(pratica.id, "", 0, normalizza({
        "titolo": "Mediazione accessi", "protocollo": "MED-21", "data_deposito": "2026-12-01",
    }, {"DOC1"}), "avvocato")
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: gestore)
    domanda = (
        "Aggiungi una proroga con accordo del 01/05/2027 e nuova scadenza al 01/07/2027 documento «Accordo.pdf» "
        "nella mediazione «MED-21» del fascicolo"
    )
    with Flask(__name__).test_request_context():
        abilitazioni = {"fascicoli.leggi"}
        g.utente_corrente = SimpleNamespace(ha_permesso=abilitazioni.__contains__)
        assert "non consente" in mediazione_fascicolo_http_payload(domanda, pratica.id)["answer"]
        abilitazioni.add("fascicoli.scrivi")
        risultato = mediazione_fascicolo_http_payload(domanda, pratica.id)
        scheda = risultato["lex_unified_chat"]["renderer_blocks"][0]
        link = scheda["actions"][0]["href"]
        dati = parse_qs(urlsplit(link).fragment.split("?", 1)[1])
        assert dati["procedimento"] == [identificativo] and dati["versione"] == ["1"]
        assert dati["documento"] == ["DOC1"] and dati["scadenza"] == ["2027-07-01"]
        assert not repo.lista(pratica.id)[0]["proroghe"]
        assert "Il gestionale segnala" in mediazione_fascicolo_http_payload(
            domanda.replace("01/07/2027", "01/12/2027"), pratica.id,
        )["answer"]
        assert "un solo documento del fascicolo" in mediazione_fascicolo_http_payload(
            domanda.replace("Accordo.pdf", "Esterno.pdf"), pratica.id,
        )["answer"]


def test_lex_esito_mediazione_riusa_controlli_e_documenti_del_fascicolo(procedure, monkeypatch):
    from urllib.parse import parse_qs, urlsplit

    from lex.http_mediazione_fascicolo import mediazione_fascicolo_http_payload

    gestore, pratica, repo = procedure
    ids = {"VERBALE", "ACCORDO", "ISTANZA", "RICEVUTA"}
    pratica.documenti.extend(SimpleNamespace(id=did, nome=f"{did}.pdf") for did in ids)
    dati = normalizza({
        "titolo": "Mediazione accessi", "protocollo": "MED-21", "stato": "depositata",
        "organismo_numero": "123", "sede_id": "collaudo", "data_deposito": "2026-12-01",
        "oggetto": "Accessi", "ragioni": "Ragioni di prova", "competenza": "Verifica", "valore": "1000",
        "istanza_documento": "ISTANZA", "ricevuta_documento": "RICEVUTA",
        "parti": [{"nome": "Parte istante", "ruolo": "istante"}, {"nome": "Parte invitata", "ruolo": "invitata"}],
        "competenza_verificata": True, "informativa_avvocato": True, "riservatezza_verificata": True, "modulo_verificato": True,
    }, ids)
    identificativo = repo.salva(pratica.id, "", 0, dati, "avvocato")
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: gestore)
    domanda = (
        "Registra la conclusione con accordo il 15/12/2026 verbale «VERBALE.pdf» accordo «ACCORDO.pdf» "
        "nella mediazione «MED-21» del fascicolo"
    )
    with Flask(__name__).test_request_context():
        abilitazioni = {"fascicoli.leggi"}
        g.utente_corrente = SimpleNamespace(ha_permesso=abilitazioni.__contains__)
        assert "non consente" in mediazione_fascicolo_http_payload(domanda, pratica.id)["answer"]
        abilitazioni.add("fascicoli.scrivi")
        risposta = mediazione_fascicolo_http_payload(domanda, pratica.id)
        scheda = risposta["lex_unified_chat"]["renderer_blocks"][0]
        link = scheda["actions"][0]["href"]
        dati_link = parse_qs(urlsplit(link).fragment.split("?", 1)[1])
        assert dati_link["procedimento"] == [identificativo] and dati_link["versione"] == ["1"]
        assert dati_link["stato"] == ["accordo"] and dati_link["data_chiusura"] == ["2026-12-15"]
        assert dati_link["verbale_documento"] == ["VERBALE"] and dati_link["accordo_documento"] == ["ACCORDO"]
        assert repo.lista(pratica.id)[0]["stato"] == "depositata"
        assert "accordo sottoscritto" in mediazione_fascicolo_http_payload(
            domanda.replace(' accordo «ACCORDO.pdf»', ''), pratica.id,
        )["answer"]
        assert "Il gestionale segnala" in mediazione_fascicolo_http_payload(
            domanda.replace("15/12/2026", "15/11/2026"), pratica.id,
        )["answer"]
        assert "data di conclusione valida" in mediazione_fascicolo_http_payload(
            domanda.replace("15/12/2026", "31/02/2027"), pratica.id,
        )["answer"]
        assert "il verbale conclusivo" in mediazione_fascicolo_http_payload(
            domanda.replace("con accordo", "senza accordo"), pratica.id,
        )["answer"]
        assert "per il verbale conclusivo" in mediazione_fascicolo_http_payload(
            domanda.replace("VERBALE.pdf", "Esterno.pdf"), pratica.id,
        )["answer"]
        nota = "x" * 501
        assert "al massimo 500 caratteri" in mediazione_fascicolo_http_payload(
            domanda.replace("nella mediazione", f'note «{nota}» nella mediazione'), pratica.id,
        )["answer"]



def test_lex_propone_registrazione_deposito_mediazione_dai_documenti_salvati(procedure, monkeypatch):
    from urllib.parse import parse_qs, urlsplit

    from lex.http_mediazione_fascicolo import mediazione_fascicolo_http_payload

    gestore, pratica, repo = procedure
    ids = {"ISTANZA", "RICEVUTA"}
    pratica.documenti.extend(SimpleNamespace(id=did, nome=f"{did}.pdf") for did in ids)
    dati = normalizza({
        "titolo": "Mediazione accessi", "protocollo": "MED-21",
        "organismo_numero": "123", "sede_id": "collaudo",
        "oggetto": "Accessi", "ragioni": "Ragioni di prova", "competenza": "Verifica", "valore": "1000",
        "parti": [{"nome": "Parte istante", "ruolo": "istante"}, {"nome": "Parte invitata", "ruolo": "invitata"}],
        "competenza_verificata": True, "informativa_avvocato": True, "riservatezza_verificata": True, "modulo_verificato": True,
    }, ids)
    identificativo = repo.salva(pratica.id, "", 0, dati, "avvocato")
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: gestore)
    domanda = (
        "Registra il deposito effettivo del 15/12/2026 istanza «ISTANZA.pdf» ricevuta «RICEVUTA.pdf» "
        "protocollo «DEP-9» nella mediazione «MED-21» del fascicolo"
    )
    with Flask(__name__).test_request_context():
        abilitazioni = {"fascicoli.leggi"}
        g.utente_corrente = SimpleNamespace(ha_permesso=abilitazioni.__contains__)
        assert "non consente" in mediazione_fascicolo_http_payload(domanda, pratica.id)["answer"]
        abilitazioni.add("fascicoli.scrivi")
        risposta = mediazione_fascicolo_http_payload(domanda, pratica.id)
        scheda = risposta["lex_unified_chat"]["renderer_blocks"][0]
        link = scheda["actions"][0]["href"]
        dati_link = parse_qs(urlsplit(link).fragment.split("?", 1)[1])
        assert dati_link["procedimento"] == [identificativo] and dati_link["versione"] == ["1"]
        assert dati_link["stato"] == ["depositata"] and dati_link["data_deposito"] == ["2026-12-15"]
        assert dati_link["istanza_documento"] == ["ISTANZA"] and dati_link["ricevuta_documento"] == ["RICEVUTA"]
        assert dati_link["protocollo"] == ["DEP-9"]
        assert repo.lista(pratica.id)[0]["stato"] == "bozza"
        assert "per la ricevuta" in mediazione_fascicolo_http_payload(
            domanda.replace("RICEVUTA.pdf", "Esterno.pdf"), pratica.id,
        )["answer"]
        assert "data valida per il deposito" in mediazione_fascicolo_http_payload(
            domanda.replace("15/12/2026", "31/02/2027"), pratica.id,
        )["answer"]
        protocollo = "x" * 151
        assert "al massimo 150 caratteri" in mediazione_fascicolo_http_payload(
            domanda.replace("DEP-9", protocollo), pratica.id,
        )["answer"]
        repo.salva(pratica.id, identificativo, 1, normalizza({
            **dati, "stato": "depositata", "data_deposito": "2026-12-15", "protocollo": "MED-21",
            "istanza_documento": "ISTANZA", "ricevuta_documento": "RICEVUTA",
        }, ids), "avvocato")
        assert "già registrato" in mediazione_fascicolo_http_payload(
            domanda.replace("DEP-9", "MED-21"), pratica.id,
        )["answer"]



def test_lex_verifiche_mediazione_coincidono_con_checklist_nativa(procedure, monkeypatch):
    from lex.http_mediazione_fascicolo import mediazione_fascicolo_http_payload
    from pct.mediazione_procedimenti import verifica

    gestore, pratica, repo = procedure
    dati = normalizza({
        "titolo": "Mediazione accessi", "protocollo": "MED-21", "regime": "demandata",
        "oggetto": "Accessi comuni", "ragioni": "Ragioni della pretesa", "informativa_avvocato": True,
    }, set())
    repo.salva(pratica.id, "", 0, dati, "avvocato")
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: gestore)
    domanda = "Cosa manca per la mediazione «MED-21» del fascicolo?"
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso={"fascicoli.leggi"}.__contains__)
        risultato = mediazione_fascicolo_http_payload(domanda, pratica.id)
        scheda = risultato["lex_unified_chat"]["renderer_blocks"][0]
        assert [campo["value"] for campo in scheda["fields"]] == [
            controllo["messaggio"] for controllo in verifica(dati) if not controllo["ok"]
        ]
        assert any(campo["label"] == "Ordinanza" for campo in scheda["fields"])
        tutte = mediazione_fascicolo_http_payload(
            "Mostrami le verifiche della mediazione «MED-21» del fascicolo", pratica.id,
        )
        campi = tutte["lex_unified_chat"]["renderer_blocks"][0]["fields"]
        assert {"label": "Informativa dell’avvocato", "value": "Completata"} in campi
        assert {"label": "Oggetto e ragioni", "value": "Completata"} in campi
