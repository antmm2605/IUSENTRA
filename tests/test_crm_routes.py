"""Contratti HTTP del CRM: clearance conflitto e adeguata verifica SQL-first."""

from __future__ import annotations

from types import SimpleNamespace

from flask import Flask, g

from pct.antiriciclaggio import GestioneAntiriciclaggio
from pct.clienti import GestioneClienti
from pct.crm_intake import GestioneCrmIntake
from pct.storage import StudioDB
from web.bootstrap.crm_routes import register_crm_routes


class _User:
    username = "avv.qa"

    @staticmethod
    def ha_permesso(_permission: str) -> bool:
        return True


class _Repository:
    def tutti(self, stato=None):
        return []


class _Users:
    def tutti(self, solo_attivi=False):
        return [SimpleNamespace(username="avv.qa", nome_completo="Avv. QA", attivo=True)]


def _app(tmp_path):
    db = StudioDB.get(str(tmp_path / "studio.db"))
    crm = GestioneCrmIntake(
        db_path=str(tmp_path / "crm" / "leads.json"), studio_db=db, tenant_id="tenant-qa"
    )
    aml = GestioneAntiriciclaggio(
        db_path=str(tmp_path / "antiriciclaggio" / "verifiche.json"), studio_db=db, tenant_id="tenant-qa"
    )
    clienti = GestioneClienti(db_path=str(tmp_path / "clienti.json"), studio_db=db)
    app = Flask(__name__)
    app.config.update(
        TESTING=True, SECRET_KEY="qa", STUDIO_DB=str(tmp_path / "studio.db"),
        REGISTRO_LETTURE_DB=str(tmp_path / "intelligence" / "registro_letture.db"),
    )

    @app.before_request
    def _sessione_qa():
        g.utente_corrente = _User()

    register_crm_routes(
        app,
        {
            "get_crm": lambda: crm,
            "get_antiriciclaggio": lambda: aml,
            "get_clienti": lambda: clienti,
            "get_soggetti": lambda: _Repository(),
            "get_utenti": _Users,
            "audit": lambda *args, **kwargs: None,
        },
    )
    return app, crm, aml, db


def test_route_aml_avvia_con_cliente_e_scrive_nel_db_canonico(tmp_path, monkeypatch):
    app, crm, aml, db = _app(tmp_path)
    lead = crm.nuovo(denominazione="Cliente QA")
    crm.verifica_conflitti(lead.id)
    crm.converti_in_cliente(lead.id, crea_cliente=lambda dati: {"id": "CL-QA"})

    from lex.http_incarichi_crm import incarichi_crm_http_payload

    with app.test_request_context():
        g.utente_corrente = _User()
        domanda = f"Mostra incarico in arrivo ID {lead.id}"
        monkeypatch.setattr("web.services.clienti_visibilita.cliente_visibile", lambda _id: True)
        scheda = incarichi_crm_http_payload(domanda)["lex_unified_chat"]["renderer_blocks"][0]
        assert any(azione.get("prompt") == "Leggi l’anagrafica del cliente ID CL-QA" for azione in scheda["actions"])
        monkeypatch.setattr("web.services.clienti_visibilita.cliente_visibile", lambda _id: False)
        scheda = incarichi_crm_http_payload(domanda)["lex_unified_chat"]["renderer_blocks"][0]
        assert "CL-QA" not in str(scheda)
        negato = incarichi_crm_http_payload("Mostra gli incarichi in arrivo del cliente ID CL-QA")
        assert negato["answer"] == "Cliente non disponibile con il profilo attivo."
        assert "lex_unified_chat" not in negato

    client = app.test_client()
    invalid = client.post(f"/crm/lead/{lead.id}/antiriciclaggio/avvia", json={})
    assert invalid.status_code == 400
    response = client.post(
        f"/crm/lead/{lead.id}/antiriciclaggio/avvia",
        json={
            "prestazione": "gestione_denaro",
            "scopoNatura": "Gestione del corrispettivo della compravendita.",
            "titolareEffettivo": {"nome": "Cliente QA", "criterio": "coincide_con_cliente"},
        },
    )

    assert response.status_code == 200
    assert response.get_json()["ok"] is True
    verifica = aml.per_lead(lead.id)[0]
    assert verifica.cliente_id == "CL-QA"
    assert db.conn.execute("SELECT COUNT(*) FROM aml_verifications").fetchone()[0] == 1

    payload = client.get("/api/v1/ui/crm").get_json()
    card = next(column for column in payload["columns"] if column["stato"] == "VINTO")["leads"][0]
    assert card["antiriciclaggio"]["id"] == verifica.id
    assert card["antiriciclaggio"]["actions"]["conferma"].endswith("/conferma")


def test_route_decisione_conflitto_richiede_motivazione(tmp_path):
    app, crm, _aml, _db = _app(tmp_path)
    lead = crm.nuovo(denominazione="Alfa S.r.l.", partita_iva="01234567890")
    controparte = SimpleNamespace(
        id="S1", ragione_sociale="Alfa S.r.l.", nome="", cognome="",
        codice_fiscale="", partita_iva="01234567890", tipo="CONTROPARTE",
    )
    crm.verifica_conflitti(lead.id, get_soggetti=lambda: SimpleNamespace(tutti=lambda: [controparte]))

    client = app.test_client()
    blocked = client.post(f"/crm/lead/{lead.id}/conflitti/decisione", json={"decisione": "CLEARANCE_CONCESSA"})
    assert blocked.status_code == 400
    response = client.post(
        f"/crm/lead/{lead.id}/conflitti/decisione",
        json={"decisione": "CLEARANCE_CONCESSA", "motivazione": "Verificato il perimetro del nuovo incarico."},
    )
    assert response.status_code == 200
    assert response.get_json()["esito"]["convertibile"] is True


def test_route_screening_salva_snapshot_ed_esito_nel_repository(tmp_path, monkeypatch):
    app, crm, aml, _db = _app(tmp_path)
    lead = crm.nuovo(denominazione="Cliente QA")
    crm.verifica_conflitti(lead.id)
    crm.converti_in_cliente(lead.id, crea_cliente=lambda dati: {"id": "CL-QA"})
    verifica = aml.nuova(
        cliente_id="CL-QA", lead_id=lead.id, prestazione="gestione_denaro", scopo_natura="Gestione controllata"
    )
    monkeypatch.setattr(
        "web.bootstrap.crm_routes.screen_eu_financial_sanctions",
        lambda subject, cache_dir: {
            "provider_key": "eu-consolidated-financial-sanctions",
            "source_url": "https://example.test/eu.xml",
            "source_version": "qa",
            "snapshot_hash": "sha256:qa",
            "subject_label": subject,
            "outcome": "NESSUN_RISCONTRO",
            "matches": [],
            "note": "Snapshot di test verificato.",
        },
    )

    response = app.test_client().post(f"/crm/lead/{lead.id}/antiriciclaggio/{verifica.id}/screening-ue")

    assert response.status_code == 200
    assert response.get_json()["ok"] is True
    evidence = aml.evidenze_screening(verifica.id)[0]
    assert evidence["snapshot_hash"] == "sha256:qa"
    assert evidence["outcome"] == "NESSUN_RISCONTRO"

    from lex.http_incarichi_crm import incarichi_crm_http_payload

    with app.test_request_context():
        g.utente_corrente = _User()
        dettaglio = incarichi_crm_http_payload(f"Mostra l’adeguata verifica dell’incarico in arrivo ID {lead.id}")
        testata = dettaglio["lex_unified_chat"]["renderer_blocks"][0]
        azione, = testata["actions"]
        assert azione["label"] == "Verifica lista UE"
        risultato = incarichi_crm_http_payload(azione["prompt"])
        scheda = risultato["lex_unified_chat"]["renderer_blocks"][0]
        assert {"label": "Versione della fonte", "value": "qa"} in scheda["fields"]
        assert {"label": "Impronta della fonte", "value": "sha256:qa"} in scheda["fields"]
        assert {"label": "Esito", "value": "NESSUN_RISCONTRO"} in scheda["fields"]
    assert len(aml.evidenze_screening(verifica.id)) == 2



def test_route_barriera_informativa_crea_accesso_riservato_e_payload(tmp_path):
    app, crm, _aml, db = _app(tmp_path)
    lead = crm.nuovo(denominazione="Contatto riservato")

    response = app.test_client().post(
        f"/crm/lead/{lead.id}/barriera-riservatezza",
        json={
            "motivazione": "Trattativa riservata verificata dal responsabile.",
            "utentiAutorizzati": ["avv.qa"],
        },
    )

    assert response.status_code == 200
    assert response.get_json()["ok"] is True
    assert crm.accesso_lead_consentito(lead.id, operatore="avv.qa") is True
    assert crm.accesso_lead_consentito(lead.id, operatore="avv.estraneo") is False
    assert db.conn.execute("SELECT COUNT(*) FROM ethical_walls").fetchone()[0] == 1
    payload = app.test_client().get("/api/v1/ui/crm").get_json()
    card = next(column for column in payload["columns"] if column["stato"] == "NUOVO")["leads"][0]
    assert card["barrieraRiservatezza"]["attiva"] is True
    assert card["actions"]["revocaBarrieraRiservatezza"].endswith("/revoca")


def test_lex_crm_applica_barriera_a_lista_totali_dettaglio_e_modifica(tmp_path):
    from lex.http_incarichi_crm import incarichi_crm_http_payload

    app, crm, _aml, _db = _app(tmp_path)
    riservato = crm.nuovo(denominazione="Contatto riservato per prova Lex")
    pubblico = crm.nuovo(denominazione="Contatto visibile per prova Lex")
    barriera = app.test_client().post(
        f"/crm/lead/{riservato.id}/barriera-riservatezza",
        json={"motivazione": "Trattativa riservata", "utentiAutorizzati": ["avv.qa"]},
    )
    assert barriera.status_code == 200 and barriera.get_json()["ok"]

    def blocchi(richiesta):
        return incarichi_crm_http_payload(richiesta)["lex_unified_chat"]["renderer_blocks"]

    dettaglio = f"Mostra incarico in arrivo ID {riservato.id}"
    with app.test_request_context():
        g.utente_corrente = SimpleNamespace(id="estraneo", username="avv.estraneo", ha_permesso=lambda _p: True)
        risposta = blocchi("Mostra incarichi in arrivo")
        assert risposta[0]["title"] == pubblico.denominazione
        assert riservato.id not in repr(risposta)
        riepilogo = blocchi("Mostra il riepilogo degli incarichi in arrivo")
        assert {"label": "Totale", "value": "1"} in riepilogo[0]["fields"]
        assert "non è disponibile" in incarichi_crm_http_payload(dettaglio)["answer"]
        modifica = f"Cambia lo stato dell’incarico in arrivo ID {riservato.id} a CONTATTATO"
        assert "non è disponibile" in incarichi_crm_http_payload(modifica)["answer"]

        richiesta_barriera = f"Mostra la barriera di riservatezza dell’incarico in arrivo ID {riservato.id}"
        assert "non è disponibile" in incarichi_crm_http_payload(richiesta_barriera)["answer"]

        g.utente_corrente = _User()
        assert blocchi(dettaglio)[0]["title"] == riservato.denominazione
        scheda = blocchi(richiesta_barriera)[0]
        assert {"label": "Motivazione", "value": "Trattativa riservata"} in scheda["fields"]
        assert {"label": "Utenti autorizzati", "value": "avv.qa"} in scheda["fields"]


def test_lex_registra_astensione_solo_dopo_conferma(tmp_path, monkeypatch):
    from lex.http_incarichi_crm import incarichi_crm_http_payload

    app, crm, _aml, _db = _app(tmp_path)
    lead = crm.nuovo(denominazione="Alfa conflitti", partita_iva="01234567890")
    controparte = SimpleNamespace(
        id="S1", ragione_sociale="Alfa conflitti", nome="", cognome="",
        codice_fiscale="", partita_iva="01234567890", tipo="CONTROPARTE",
    )
    crm.verifica_conflitti(lead.id, get_soggetti=lambda: SimpleNamespace(tutti=lambda: [controparte]))
    monkeypatch.setattr("web.services.registro_letture_runtime.percorso_registro", lambda: str(tmp_path / "letture.json"))
    with app.test_request_context():
        g.utente_corrente = SimpleNamespace(id="qa", username="avv.qa", ha_permesso=lambda _p: True)
        g.utente_corrente.ha_permesso = lambda p: p == "clienti.leggi"
        dettaglio = incarichi_crm_http_payload(f"Mostra incarico in arrivo ID {lead.id}")
        azione = next(azione for azione in dettaglio["lex_unified_chat"]["renderer_blocks"][0]["actions"]
                      if azione["label"] == "Leggi i riscontri dei conflitti")
        riscontri = incarichi_crm_http_payload(azione["prompt"])
        assert "Riscontri registrati 1." in riscontri["answer"]
        scheda_riscontro = riscontri["lex_unified_chat"]["renderer_blocks"][1]
        assert scheda_riscontro["title"] == "Alfa conflitti"
        assert {"label": "Tipo", "value": "Controparte"} in scheda_riscontro["fields"]
        assert {"label": "Corrispondenza", "value": "Certa"} in scheda_riscontro["fields"]
        assert not crm.stato_clearance_conflitto(lead.id)["decisione"]

        g.utente_corrente.ha_permesso = lambda _p: True
        proposta = incarichi_crm_http_payload(
            f"Registra astensione per l’incarico in arrivo ID {lead.id}; motivazione: Incarico sintetico incompatibile",
        )
        scheda, = proposta["lex_unified_chat"]["renderer_blocks"]
        conferma, = scheda["actions"]
        assert not crm.stato_clearance_conflitto(lead.id)["decisione"]
        assert "Astensione registrata." in incarichi_crm_http_payload(conferma["prompt"])["answer"]
        assert crm.stato_clearance_conflitto(lead.id)["decisione"] == "ASTENSIONE"
        assert "non è più disponibile" in incarichi_crm_http_payload(conferma["prompt"])["answer"]


def test_lex_gestisce_barriera_crm_con_conferme(tmp_path, monkeypatch):
    from lex.http_incarichi_crm import incarichi_crm_http_payload

    app, crm, _aml, _db = _app(tmp_path)
    lead = crm.nuovo(denominazione="Contatto barriera Lex")
    monkeypatch.setattr("web.services.registro_letture_runtime.percorso_registro", lambda: str(tmp_path / "letture.json"))
    monkeypatch.setattr(_Users, "tutti", lambda _self, solo_attivi=False: [
        SimpleNamespace(username=nome, nome_completo=nome, attivo=True) for nome in ("avv.qa", "avv.collega")
    ])

    def stato():
        return crm.stato_barriera_riservatezza(lead.id, operatore="avv.qa")

    def prepara(azione, campi):
        risultato = incarichi_crm_http_payload(
            f"{azione} la barriera di riservatezza dell’incarico in arrivo ID {lead.id}; {campi}",
        )
        scheda, = risultato["lex_unified_chat"]["renderer_blocks"]
        conferma, = scheda["actions"]
        return conferma["prompt"]

    with app.test_request_context():
        g.utente_corrente = SimpleNamespace(id="qa", username="avv.qa", ha_permesso=lambda _p: True)
        istituzione = prepara("Istituisci", "motivazione: Pratica riservata; utenti: avv.qa")
        assert not stato()["attiva"]
        assert "istituita" in incarichi_crm_http_payload(istituzione)["answer"]
        assert stato()["attiva"]
        assert not crm.accesso_lead_consentito(lead.id, operatore="avv.collega")

        modifica = prepara("Aggiorna", "motivazione: Collaborazione autorizzata; utenti: avv.qa, avv.collega")
        assert "aggiornate" in incarichi_crm_http_payload(modifica)["answer"]
        assert crm.accesso_lead_consentito(lead.id, operatore="avv.collega")

        revoca = prepara("Revoca", "motivazione: Riservatezza speciale conclusa")
        assert stato()["attiva"]
        assert "revocata" in incarichi_crm_http_payload(revoca)["answer"]
        assert not stato()["attiva"]
        assert "non è più disponibile" in incarichi_crm_http_payload(revoca)["answer"]


def test_lex_crea_e_aggiorna_incarico_nativo_con_controllo_revisione(tmp_path, monkeypatch):
    from lex.http_incarichi_crm import incarichi_crm_http_payload as lex

    app, crm, _, db = _app(tmp_path)
    monkeypatch.setattr("web.services.registro_letture_runtime.percorso_registro", lambda: tmp_path / "letture.json")

    def proponi(domanda):
        scheda, = lex(domanda)["lex_unified_chat"]["renderer_blocks"]
        azione, = scheda["actions"]
        return azione["prompt"]

    with app.test_request_context():
        g.utente_corrente = SimpleNamespace(id="qa", username="avv.qa", ha_permesso=lambda _p: True)
        assert "denominazione del contatto" in lex("Crea un incarico in arrivo; email: qa@example.test")["answer"]
        assert "fonte indicata" in lex("Crea un incarico in arrivo; denominazione: Contatto QA; fonte: ignota")["answer"]
        creazione = proponi("Crea un incarico in arrivo; denominazione: Contatto QA; email: qa@example.test")
        assert not crm.tutti()
        risposta = lex(creazione)
        [contatto] = crm.tutti()
        assert contatto.denominazione == "Contatto QA" and contatto.email == "qa@example.test"
        assert contatto.id in str(risposta)
        assert "non è più disponibile" in lex(creazione)["answer"]
        vecchia = proponi(f"Correggi incarico in arrivo ID {contatto.id}; email: vecchia@example.test")
        nuova = proponi(f"Correggi incarico in arrivo ID {contatto.id}; email: aggiornata@example.test")
        assert crm.get(contatto.id).email == "qa@example.test"
        assert "aggiornati" in lex(nuova)["answer"].lower()
        assert crm.get(contatto.id).email == "aggiornata@example.test"
        assert "sono cambiati" in lex(vecchia)["answer"]
        assert crm.get(contatto.id).email == "aggiornata@example.test"
        assert "aggiornata@example.test" in str(lex(f"Mostra incarico in arrivo ID {contatto.id}"))
        assert "Esegui la verifica conflitti" in lex(f"Converti incarico in arrivo ID {contatto.id} in cliente")["answer"]
        g.utente_corrente.ha_permesso = lambda p: p == "clienti.leggi"
        assert "non consente di modificare" in lex(
            f"Correggi incarico in arrivo ID {contatto.id}; email: rifiutata@example.test"
        )["answer"]
        assert db.conn.execute("SELECT COUNT(*) FROM crm_leads").fetchone()[0] == 1

        g.utente_corrente.ha_permesso = lambda _: True
        crm.verifica_conflitti(contatto.id)
        comando = proponi(f"Converti incarico in arrivo ID {contatto.id} in cliente")
        clienti = GestioneClienti(db_path=str(tmp_path / "clienti.json"), studio_db=db)
        assert not clienti.tutti()
        conversione = lex(comando)
        clienti = GestioneClienti(db_path=str(tmp_path / "clienti.json"), studio_db=db)
        [cliente] = clienti.tutti()
        assert cliente.recapiti.email == "aggiornata@example.test"
        [azione] = conversione["lex_unified_chat"]["renderer_blocks"][0]["items"]
        assert cliente.id in azione["href"]
        assert "già collegato" in lex(f"Converti incarico in arrivo ID {contatto.id} in cliente")["answer"]
        assert "non è più disponibile" in lex(comando)["answer"]
        assert [c.id for c in clienti.tutti()] == [cliente.id]


def test_lex_usa_verifica_aml_e_stati_nativi_con_controllo_revisione(tmp_path, monkeypatch):
    from lex.http_incarichi_crm import incarichi_crm_http_payload as lex

    app, crm, aml, db = _app(tmp_path)
    monkeypatch.setattr("web.services.registro_letture_runtime.percorso_registro", lambda: tmp_path / "letture.json")
    lead = crm.nuovo(denominazione="Cliente AML di collaudo")
    crm.verifica_conflitti(lead.id)
    da_collegare = crm.nuovo(denominazione="Incarico privo di cliente")
    crm.converti_in_cliente(lead.id, crea_cliente=lambda _: {"id": "CL-AML-QA"})

    def proponi(domanda):
        scheda, = lex(domanda)["lex_unified_chat"]["renderer_blocks"]
        azione, = scheda["actions"]
        return azione["prompt"]

    with app.test_request_context():
        g.utente_corrente = SimpleNamespace(id="qa", username="avv.qa", ha_permesso=lambda _p: True)
        riferimento = f"l’adeguata verifica dell’incarico in arrivo ID {lead.id}"
        avvia = f"Avvia {riferimento}; "
        modifica = f"Modifica {riferimento}; "
        completa = f"Completa {riferimento} con livello "
        assert "Collega il cliente" in lex(avvia.replace(lead.id, da_collegare.id) + "prestazione: gestione_denaro")["answer"]
        assert "scheda di adeguata verifica da modificare" in lex(modifica + "note: Prova")["answer"]
        assert "disponibile" in lex(completa + "rafforzata")["answer"]
        assert "Indica la prestazione e lo scopo" in lex(avvia + "note: Prova")["answer"]
        assert "codice della prestazione" in lex(avvia + "prestazione: inesistente; scopo: Prova")["answer"]
        assert "Indica sì oppure no" in lex(avvia + "prestazione: gestione_denaro; scopo: Prova; cliente pep: forse")["answer"]
        comando = avvia + "prestazione: gestione_denaro; scopo: Gestione del corrispettivo; titolare: Cliente AML; cliente pep: no"
        conferma = proponi(comando)
        assert not aml.per_lead(lead.id)
        assert "avviata" in lex(conferma)["answer"]
        assert "non è più disponibile" in lex(conferma)["answer"]
        verifica, = aml.per_lead(lead.id)
        assert verifica.cliente_id == "CL-AML-QA"
        assert "ha già una scheda" in lex(comando)["answer"]

        vecchia = proponi(completa + "ordinaria")
        assert "aggiornata" in lex(proponi(modifica + "cliente pep: sì; note: Verifica operatore"))["answer"]
        assert "è cambiata" in lex(vecchia)["answer"]
        assert "rafforzata" in lex(proponi(completa + "ordinaria"))["answer"].lower()
        assert "confermata e rinnovo programmato" in lex(proponi(completa + "rafforzata"))["answer"]
        salvata = aml.get(verifica.id)
        assert salvata.cliente_pep and salvata.livello_scelto == "RAFFORZATA"
        assert salvata.scadenza_controllo
        assert db.conn.execute("SELECT COUNT(*) FROM aml_verifications").fetchone()[0] == 1
        assert "già completata" in lex(completa + "rafforzata")["answer"]

        stato = f"Cambia lo stato dell’incarico in arrivo ID {da_collegare.id} a "
        assert "non è disponibile" in lex(stato.replace(da_collegare.id, "inesistente") + "contattato")["answer"]
        assert "non è riconosciuto" in lex(stato + "sconosciuto")["answer"]
        assert "già nello stato" in lex(stato + "nuovo")["answer"]
        assert "motivo della chiusura" in lex(stato + "perso")["answer"]
        proposta, _ = lex(stato + "contattato")["lex_unified_chat"]["renderer_blocks"]
        da_rivedere = proposta["actions"][0]["prompt"]
        assert crm.get(da_collegare.id).stato == "NUOVO"
        crm.cambia_stato(da_collegare.id, "APPUNTAMENTO")
        assert "stato dell’incarico è cambiato" in lex(da_rivedere)["answer"]
        proposta, _ = lex(stato + "perso; motivo: Rinuncia comunicata")["lex_unified_chat"]["renderer_blocks"]
        esito = lex(proposta["actions"][0]["prompt"])
        assert "aggiornato" in esito["answer"]
        chiuso = crm.get(da_collegare.id)
        assert chiuso.stato == "PERSO" and chiuso.motivo_perso == "Rinuncia comunicata"

        conflitti = f"Verifica i conflitti dell’incarico in arrivo ID {da_collegare.id}"
        assert "non è disponibile" in lex(conflitti.replace(da_collegare.id, "inesistente"))["answer"]
        verificato = lex(conflitti)
        assert "Verifica conflitti registrata nel CRM" in verificato["answer"]
        assert {"label": "Riscontri", "value": "0"} in verificato["lex_unified_chat"]["renderer_blocks"][0]["fields"]
