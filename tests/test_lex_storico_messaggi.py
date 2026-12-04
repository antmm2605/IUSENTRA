from types import SimpleNamespace

from flask import Flask, g

from lex.http_storico_messaggi import storico_messaggi_http_payload
from pct.messaggi import CanaleMsggio, Messaggio, StatoMessaggio
from web.services import clienti_visibilita, storico_messaggi


def test_storico_controlla_visibilita_anche_aprendo_un_id(monkeypatch):
    riservato = Messaggio(
        id="msg-riservato", id_cliente="cliente-privo-di-condivisione",
        canale=CanaleMsggio.EMAIL, stato=StatoMessaggio.INVIATO,
        oggetto="Riservato", corpo="Testo di un cliente non visibile.",
    )
    visibile = Messaggio(
        id="msg-visibile", id_cliente="cliente-visibile",
        canale=CanaleMsggio.SMS, stato=StatoMessaggio.INVIATO,
        corpo="Testo del cliente visibile.", creato_il="2026-12-03T08:30:00",
    )
    from pct.fascicoli import Fascicolo, TipoFascicolo
    from pct.notifiche_wa import wa_link

    pratiche = {
        "F1": Fascicolo(id="F1", numero="2026/1", titolo="Pratica esatta", tipo=TipoFascicolo.CIVILE,
                        numero_rg="345", anno_rg=2026, tribunale="Tribunale di Palmi"),
        "F2": Fascicolo(id="F2", numero="2026/2", titolo="Altra pratica", tipo=TipoFascicolo.CIVILE,
                        numero_rg="345", anno_rg=2026, tribunale="Tribunale di Reggio Calabria"),
    }
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: SimpleNamespace(
        get=pratiche.get, tutti=lambda **_: list(pratiche.values()),
    ))

    whatsapp = Messaggio(id="msg-wa-manuale", canale=CanaleMsggio.WHATSAPP, stato=StatoMessaggio.IN_CODA)
    whatsapp.sid_esterno = wa_link("+393331234567", "Prova")
    monkeypatch.setattr(storico_messaggi, "leggi_storico_messaggi", lambda: [
        riservato, visibile, whatsapp, Messaggio(id="msg-wa", canale=CanaleMsggio.WHATSAPP, stato=StatoMessaggio.FALLITO),
    ])
    monkeypatch.setattr(clienti_visibilita, "cliente_visibile", lambda id_cliente: id_cliente == visibile.id_cliente)
    cliente_visibile = SimpleNamespace(id=visibile.id_cliente, nome="Alba", cognome="Collaudo", nome_completo="Alba Collaudo")
    cliente_riservato = SimpleNamespace(id=riservato.id_cliente, nome="Nome", cognome="Riservato", nome_completo="Nome Riservato")
    anagrafiche = {c.id: c for c in (cliente_visibile, cliente_riservato)}
    monkeypatch.setattr("web.helpers.get_clienti", lambda: SimpleNamespace(
        get=anagrafiche.get, tutti=lambda **_: list(anagrafiche.values()),
    ))
    monkeypatch.setattr(clienti_visibilita, "clienti_condivisi_con_utente", lambda: {cliente_visibile.id})
    app = Flask(__name__)
    with app.test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda key: key == "messaggi.leggi")
        lista = storico_messaggi_http_payload("Mostrami lo storico dei messaggi")
        dettaglio = storico_messaggi_http_payload("Leggi /messaggi/msg-riservato")
        dettaglio_visibile = storico_messaggi_http_payload("Leggi /messaggi/msg-visibile")
        for domanda in (
            'Mostra lo storico dei messaggi cerca “Alba Collaudo”',
            'Mostra lo storico dei messaggi del cliente “Alba Collaudo”',
        ):
            filtrata = storico_messaggi_http_payload(domanda)
            assert "Comunicazioni registrate 1" in filtrata["answer"]
            assert "Alba Collaudo" in str(filtrata)
        assert "Indica il nome completo" in storico_messaggi_http_payload(
            'Mostra lo storico dei messaggi del cliente “Nome Riservato”'
        )["answer"]
        ricerca = storico_messaggi_http_payload(
            'Mostra lo storico dei messaggi canale SMS cerca “cliente visibile” dal 2026-12-01 al 2026-12-03'
        )
        assert "Comunicazioni registrate 1" in ricerca["answer"]
        altro_periodo = storico_messaggi_http_payload(
            'Mostra lo storico dei messaggi cerca “cliente visibile” dal 2026-11-01 al 2026-11-30'
        )
        assert "Non risultano" in altro_periodo["answer"]
        assert "Indica date valide" in storico_messaggi_http_payload(
            "Mostra lo storico dei messaggi dal 2026-11-31 al 2026-12-03"
        )["answer"]
        assert "data iniziale" in storico_messaggi_http_payload(
            "Mostra lo storico dei messaggi dal 2026-12-03 al 2026-12-01"
        )["answer"]
        visibile.id_fascicolo, riservato.id_fascicolo = "F1", "F2"
        pratica = "Mostra lo storico dei messaggi del fascicolo RG 345/2026"
        assert "non consente di consultare il fascicolo" in storico_messaggi_http_payload(pratica)["answer"]
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda key: key in {"messaggi.leggi", "fascicoli.leggi"})
        assert "Indica un solo fascicolo" in storico_messaggi_http_payload(pratica)["answer"]
        esatto = storico_messaggi_http_payload(pratica + " presso il Tribunale di Palmi")
        assert "Comunicazioni registrate 1" in esatto["answer"]
        assert "/messaggi/msg-visibile" in repr(esatto) and "/messaggi/msg-riservato" not in repr(esatto)
        visibile.id_fascicolo = riservato.id_fascicolo = ""
        filtrati = storico_messaggi_http_payload("Mostra lo storico dei messaggi canale WhatsApp stato fallito")
        assert "Comunicazioni registrate 1" in filtrati["answer"]
        assert "/messaggi/msg-wa" in str(filtrati)
        assert "/messaggi/msg-visibile" not in str(filtrati)
        scheda = filtrati["lex_unified_chat"]["renderer_blocks"][0]
        assert "Messaggio trovato" in storico_messaggi_http_payload(scheda["actions"][0]["prompt"])["answer"]

        sola_lettura = storico_messaggi_http_payload("Leggi /messaggi/msg-wa-manuale")
        assert "completare l’invio" not in str(sola_lettura)
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda key: key in {"messaggi.leggi", "messaggi.scrivi"})
        manuale = storico_messaggi_http_payload("Leggi /messaggi/msg-wa-manuale")
        assert {"label": "Apri WhatsApp Web per completare l’invio", "href": whatsapp.sid_esterno} in (
            manuale["lex_unified_chat"]["renderer_blocks"][-1]["items"]
        )
        assert whatsapp.stato == StatoMessaggio.IN_CODA
    assert "/messaggi/msg-visibile" in str(lista)
    assert "/messaggi/msg-riservato" not in str(lista)
    assert "lex_unified_chat" not in dettaglio
    assert "Testo del cliente visibile." in str(dettaglio_visibile)


def test_lex_invio_telefono_richiede_conferma_e_non_dichiara_inviato_il_fallback(tmp_path, monkeypatch):
    from lex.http_bozza_messaggio import bozza_messaggio_http_payload
    from lex.http_invia_messaggio_telefono import conferma_invio_telefono_http_payload as conferma
    from pct.notifiche_wa import wa_link

    cliente = SimpleNamespace(
        id="CLIENTE-A", nome="Alba", cognome="Collaudo", nome_completo="Alba Collaudo",
        codice_fiscale="", partita_iva="", ragione_sociale="", recapiti=SimpleNamespace(cellulare="+393331234567"),
    )
    clienti = SimpleNamespace(get=lambda id_cliente: cliente if id_cliente == cliente.id else None, tutti=lambda **_: [cliente])
    invii = []

    def sms(**dati):
        invii.append(("SMS", dati))
        return Messaggio(id="SMS-A", canale=CanaleMsggio.SMS, stato=StatoMessaggio.INVIATO)

    def whatsapp(**dati):
        invii.append(("WhatsApp", dati))
        return Messaggio(
            id="WA-A", canale=CanaleMsggio.WHATSAPP, stato=StatoMessaggio.IN_CODA,
            sid_esterno=wa_link(dati["telefono"], dati["testo"]),
        )

    monkeypatch.setattr("web.helpers.get_clienti", lambda: clienti)
    monkeypatch.setattr("web.helpers.get_messaggi", lambda: SimpleNamespace(invia_sms=sms, invia_whatsapp=whatsapp))
    app = Flask(__name__)
    app.config.update(SECRET_KEY="test", FASCICOLI_DB=str(tmp_path / "fascicoli" / "fascicoli.json"))

    def comando(canale):
        proposta = bozza_messaggio_http_payload(f'Invia un {canale} al cliente Alba Collaudo testo "Messaggio di collaudo"')
        return proposta["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]["prompt"]

    with app.test_request_context():
        g.utente_corrente = SimpleNamespace(id="operatore", ha_permesso=lambda _: True)
        sms_id = comando("SMS")
        assert not invii
        g.utente_corrente = SimpleNamespace(id="altro-operatore", ha_permesso=lambda _: True)
        assert "non è valida per la sessione" in conferma(sms_id)["answer"]
        g.utente_corrente = SimpleNamespace(id="operatore", ha_permesso=lambda p: p != "messaggi.scrivi")
        assert "non consente di inviare" in conferma(sms_id)["answer"]
        g.utente_corrente = SimpleNamespace(id="operatore", ha_permesso=lambda _: True)
        assert not invii
        assert conferma(sms_id)["answer"] == "Messaggio SMS inviato."
        assert invii[0][1]["telefono"] == "+393331234567"
        assert "non è più disponibile" in conferma(sms_id)["answer"]
        wa_id = comando("WhatsApp")
        cliente.recapiti.cellulare = "+393331234568"
        assert "recapito è cambiato" in conferma(wa_id)["answer"]
        assert len(invii) == 1
        esito = conferma(comando("WhatsApp"))
        assert "Completa l’invio in WhatsApp Web" in esito["answer"]
        assert len(invii) == 2
        assert any(
            voce["label"] == "Apri WhatsApp Web per inviare"
            for voce in esito["lex_unified_chat"]["renderer_blocks"][-1]["items"]
        )

        def fallito(**dati):
            invii.append(("SMS", dati))
            return Messaggio(id="SMS-FALLITO", canale=CanaleMsggio.SMS, stato=StatoMessaggio.FALLITO)

        monkeypatch.setattr("web.helpers.get_messaggi", lambda: SimpleNamespace(invia_sms=fallito, invia_whatsapp=whatsapp))
        esito = conferma(comando("SMS"))
        assert "Invio SMS non riuscito" in esito["answer"]
        assert "/messaggi/SMS-FALLITO" in repr(esito)


def test_lex_invio_pec_nativo_e_fallback_local_signer_senza_credenziali(tmp_path, monkeypatch):
    from lex.http_bozza_messaggio import bozza_messaggio_http_payload
    from lex.http_invia_messaggio_telefono import conferma_invio_telefono_http_payload as conferma
    from pct.messaggi import GestioneMessaggi
    import web.blueprints.email_client as pec_routes
    import web.blueprints.email_ordinaria as ordinaria_routes
    import web.services.ordinary_smtp_transport as smtp

    cliente = SimpleNamespace(
        id="CLIENTE-A", nome="Alba", cognome="Collaudo", nome_completo="Alba Collaudo",
        codice_fiscale="", partita_iva="", ragione_sociale="",
        recapiti=SimpleNamespace(pec="alba@pec.example.test", email="alba@example.test"),
    )
    clienti = SimpleNamespace(get=lambda id_cliente: cliente if id_cliente == cliente.id else None, tutti=lambda **_: [cliente])
    invii = []
    monkeypatch.setattr("web.helpers.get_clienti", lambda: clienti)
    monkeypatch.setattr(GestioneMessaggi, "__init__", lambda self, **_: None)
    monkeypatch.setattr(GestioneMessaggi, "invia_email", lambda self, **dati: (
        invii.append(dati) or Messaggio(id="PEC-A", canale=CanaleMsggio.EMAIL, stato=StatoMessaggio.INVIATO)
    ))
    monkeypatch.setattr(pec_routes, "_messaggi_config_da_pec", lambda: None)
    monkeypatch.setattr(pec_routes, "_get_gestore", lambda: SimpleNamespace(sincronizza_inviati=lambda _: None))
    monkeypatch.setattr(pec_routes, "_sync_inviati", lambda _: None)
    monkeypatch.setattr(pec_routes, "_audit", lambda *_: None)
    monkeypatch.setattr(ordinaria_routes, "_messaggi_config_da_smtp", lambda: SimpleNamespace(
        email=SimpleNamespace(smtp_host="smtp.example.test", password="credenziale-test-da-non-esporre"),
    ))
    monkeypatch.setattr(smtp, "ordinary_smtp_uses_local_signer", lambda _: True)
    app = Flask(__name__)
    app.config.update(SECRET_KEY="test", FASCICOLI_DB=str(tmp_path / "fascicoli" / "fascicoli.json"))
    app.register_blueprint(pec_routes.email_client)
    app.register_blueprint(ordinaria_routes.email_ordinaria)

    def comando(canale):
        proposta = bozza_messaggio_http_payload(
            f'Invia una {canale} al cliente Alba Collaudo oggetto "Oggetto di prova" testo "Corpo di prova"'
        )
        return proposta["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]["prompt"]

    with app.test_request_context("/api/assistente/chat", method="POST"):
        g.utente_corrente = SimpleNamespace(id="operatore", ha_permesso=lambda _: True)
        pec_id = comando("PEC")
        assert not invii
        assert conferma(pec_id)["answer"] == "PEC inviata dal server dello studio."
        assert invii[0]["destinatario"] == "alba@pec.example.test"
        assert "non è più disponibile" in conferma(pec_id)["answer"]
        ordinaria = conferma(comando("email ordinaria"))
        assert "Completa l’invio dal compositore" in ordinaria["answer"]
        assert "/email-ordinaria/scrivi#lex-bozza" in str(ordinaria)
        assert "credenziale-test-da-non-esporre" not in str(ordinaria)
        assert len(invii) == 1

        monkeypatch.setattr(smtp, "ordinary_smtp_uses_local_signer", lambda _: False)
        monkeypatch.setattr(ordinaria_routes, "_get_gestore", lambda: None)
        monkeypatch.setattr(ordinaria_routes, "_sync_inviati", lambda _: None)
        monkeypatch.setattr(ordinaria_routes, "_audit", lambda *_: None)
        assert conferma(comando("email ordinaria"))["answer"] == "Email ordinaria inviata con successo."
        assert invii[-1]["destinatario"] == "alba@example.test" and len(invii) == 2

        notifica = bozza_messaggio_http_payload(
            'Invia una PEC al cliente Alba Collaudo oggetto "Notificazione ai sensi della legge n. 53 del 1994" testo "Prova"'
        )
        assert "/notifiche-legali" in str(notifica) and len(invii) == 2


def test_lex_ricerca_pec_passando_i_filtri_al_catalogo_nativo(monkeypatch):
    from lex.http_ricerca_email import ricerca_email_http_payload

    chiamate = []

    def ricerca(**filtri):
        chiamate.append(filtri)
        return {"summary": {"filtered": 9}, "items": [{"subject": "Allegato di prova"}]}

    monkeypatch.setattr("web.services.react_email_bridge.build_react_email_payload", ricerca)
    monkeypatch.setattr("web.services.tenant_paths.tenant_data_path", lambda *_, **__: "/collaudo/pec")
    monkeypatch.setattr("web.blueprints.api_v1_react._tenant_runtime_label", lambda: "studio-collaudo")
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda scope: scope == "messaggi.leggi")
        payload = ricerca_email_http_payload(
            'Cerca PEC per testo “atto depositato” cartella ricevute con allegati dal 2026-12-01 al 2026-12-03'
        )
        assert "Pagina 1 di 2" in payload["answer"]
        for chiave, valore in {
            "query": "atto depositato", "folder": "INBOX", "con_allegati": True, "data_da": "2026-12-01",
            "data_a": "2026-12-03", "offset": 0, "sola_lettura": True,
        }.items():
            assert chiamate[0][chiave] == valore
        azione = payload["lex_unified_chat"]["renderer_blocks"][-1]["items"][-1]
        assert "Pagina 2 di 2" in ricerca_email_http_payload(azione["prompt"])["answer"]
        assert chiamate[1] == {**chiamate[0], "offset": 8}


def test_lex_ricerca_email_propone_le_azioni_solo_con_permessi_e_id_validi(monkeypatch):
    from lex.http_ricerca_email import ricerca_email_http_payload as lex

    azioni = []
    righe = [
        {"id": "m1", "subject": "Ricevuta", "folder": "INBOX", "status": "NON_LETTA", "detailHref": "/email/messaggio/m1"},
        {"id": "m2", "subject": "Sposta", "folder": "CESTINO", "status": "LETTA", "detailHref": "/email/messaggio/m2"},
        {"id": "pec-audit:a83", "subject": "Riscontro PCT", "auditOnly": True, "operationalHref": "/presidio/a83"},
    ]

    def leggi(**criteri):
        azioni.append(criteri)
        return {"summary": {"filtered": len(righe)}, "items": righe}

    monkeypatch.setattr("web.services.react_email_bridge.build_react_email_payload", leggi)
    monkeypatch.setattr("web.services.tenant_paths.tenant_data_path", lambda *_, **__: "/collaudo/pec")
    monkeypatch.setattr("web.blueprints.api_v1_react._tenant_runtime_label", lambda: "studio-collaudo")

    with Flask(__name__).test_request_context():
        assert "non consente" in lex("Cerca PEC")["answer"]
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda scope: scope == "messaggi.leggi")
        assert "formato AAAA-MM-GG" in lex("Cerca PEC dal 2026-02-31 al 2026-03-03")["answer"]
        assert "data iniziale" in lex("Cerca PEC dal 2026-03-31 al 2026-03-01")["answer"]
        assert "disponibili nella casella PEC" in lex("Cerca email ordinaria; solo PEC/PST")["answer"]
        assert "un solo esito PCT" in lex("Cerca PEC; esito PCT ERROR; esito PCT OK")["answer"]
        assert not azioni

        risultato = lex("Cerca PEC; solo PEC/PST; esito PCT OK")
        prima, cestino, audit, collegamenti = risultato["lex_unified_chat"]["renderer_blocks"]
        assert all(not scheda.get("actions") for scheda in (prima, cestino, audit))
        assert azioni[-1]["solo_pst"] and azioni[-1]["stato_pct"] == "OK"
        assert {"label": "Leggi in chat · Riscontro PCT", "prompt": "Leggi la PEC da audit ID a83"} in collegamenti["items"]
        assert {"label": "Apri · Riscontro PCT", "href": "/presidio/a83"} in collegamenti["items"]

        g.utente_corrente = SimpleNamespace(ha_permesso=lambda scope: scope in {"messaggi.leggi", "messaggi.scrivi"})
        prima, cestino, audit, _ = lex("Cerca PEC")["lex_unified_chat"]["renderer_blocks"]
        assert prima["actions"][0]["prompt"] == "Segna come letto il messaggio PEC ID m1"
        assert cestino["actions"][0]["prompt"] == "Ripristina dal cestino il messaggio PEC ID m2"
        assert not audit.get("actions")
