from types import SimpleNamespace

from flask import Flask, g, session

from lex.http_archivia_pec import archivia_pec_http_payload
from pct.fascicoli import GestioneFascicoli, TipoFascicolo
from pct.pec_pipeline import PecAuditRepository
from web import helpers
from web.blueprints import pec_pipeline_api


def test_archivia_pec_originale_dopo_conferma_monouso(tmp_path, monkeypatch):
    from web.services import registro_letture_runtime

    monkeypatch.setattr(registro_letture_runtime, "percorso_registro", lambda: tmp_path / "letture.json")
    db_path = tmp_path / "fascicoli.json"
    documents = tmp_path / "documenti"

    def gestore():
        return GestioneFascicoli(db_path=str(db_path), documents_dir=str(documents), carica_tutto=False)

    fascicolo = gestore().nuovo("Test fascicolo PEC", next(iter(TipoFascicolo)))
    repo = PecAuditRepository(tmp_path / "pec.sqlite", tenant_id="test", fascicoli_db_path=db_path,
                              fascicoli_docs_path=documents)
    raw = b"From: mittente@example.test\r\nTo: studio@example.test\r\nSubject: PEC di prova\r\n\r\nTest\r\n"
    pec = repo.ingest_mime(raw, account_email="studio@example.test", enqueue=False)
    monkeypatch.setattr(pec_pipeline_api, "_repo", lambda: repo)
    monkeypatch.setattr(pec_pipeline_api, "_actor", lambda: "utente-test")
    monkeypatch.setattr(helpers, "get_fascicoli", gestore)

    app = Flask(__name__)
    app.secret_key = "solo test"
    with app.test_request_context():
        session["tenant_slug"] = "test"
        g.utente_corrente = SimpleNamespace(id="1", ha_permesso=lambda _: True)
        richiesta = f"Archivia la PEC audit ID {pec['id']} nel fascicolo ID {fascicolo.id}"
        assert "un solo fascicolo visibile" in archivia_pec_http_payload(
            richiesta.replace(fascicolo.id, "inesistente"),
        )["answer"]
        assert "PEC o la conferma non è più disponibile" in archivia_pec_http_payload(
            richiesta.replace(pec["id"], "inesistente"),
        )["answer"]
        assert repo.save_to_fascicolo(pec["id"], fascicolo_id=fascicolo.id, expected_mime_sha256="errato")["ok"] is False
        proposta = archivia_pec_http_payload(richiesta)["lex_unified_chat"]["renderer_blocks"][0]
        assert proposta["title"] == "PEC di prova"
        assert not gestore().get(fascicolo.id).documenti
        conferma = proposta["actions"][0]["prompt"]
        session["tenant_slug"] = "altro-studio"
        assert "lex_unified_chat" not in archivia_pec_http_payload(conferma)
        session["tenant_slug"] = "test"
        g.utente_corrente.ha_permesso = lambda p: p != "fascicoli.scrivi"
        assert "lex_unified_chat" not in archivia_pec_http_payload(conferma)
        g.utente_corrente.ha_permesso = lambda _: True
        esito = archivia_pec_http_payload(conferma)["lex_unified_chat"]["renderer_blocks"][0]
        assert esito["title"] == "PEC archiviata"
        assert raw in [file.read_bytes() for file in documents.rglob("*.eml")]
        assert "lex_unified_chat" not in archivia_pec_http_payload(conferma)
        assert len(gestore().get(fascicolo.id).documenti) == 1

        seconda_pec = repo.ingest_mime(
            raw.replace(b"PEC di prova", b"PEC per confronto"), account_email="studio@example.test", enqueue=False,
        )
        comando = f"Archivia la PEC audit ID {seconda_pec['id']} nel fascicolo ID {fascicolo.id}"
        fascicolo.tribunale = "Tribunale di Roma"
        fascicolo.numero_rg, fascicolo.anno_rg = 123, 2025
        from lex import http_archivia_pec

        monkeypatch.setattr(http_archivia_pec, "fascicoli_per_riferimento", lambda *args: [fascicolo])
        leggi_dettaglio = repo.get_message_detail

        def dettaglio_con_ufficio(message_id):
            dettaglio = leggi_dettaglio(message_id)
            dettaglio["validation_report"] = {
                "procedural_profile": {"ufficio": "Tribunale di Milano", "numero_rg": "123/2025"},
            }
            return dettaglio

        azioni = archivia_pec_http_payload(comando)["lex_unified_chat"]["renderer_blocks"][0]["actions"]
        assert azioni[-1]["label"] == "Conferma archiviazione PEC"
        monkeypatch.setattr(repo, "get_message_detail", dettaglio_con_ufficio)
        assert "sono cambiati" in archivia_pec_http_payload(azioni[-1]["prompt"])["answer"]
        scheda = archivia_pec_http_payload(comando)["lex_unified_chat"]["renderer_blocks"][0]
        assert {"label": "Riscontro PEC e fascicolo", "value": "Ufficio giudiziario discordante"} in scheda["fields"]
        assert scheda["actions"] == [
            {"label": "Apri il controllo PEC", "href": f"/email/?audit_id={seconda_pec['id']}"},
            {"label": "Verifica il fascicolo con PolisWeb", "prompt": f"Verifica il fascicolo id {fascicolo.id} con PolisWeb"},
        ]
        assert len(gestore().get(fascicolo.id).documenti) == 1


def test_chat_archivia_pec_dopo_indicazione_del_fascicolo(tmp_path):
    import json
    from pathlib import Path

    from pct.storage import StudioDB
    from pct.tenant import GestioneTenant
    from tests.test_lex_assistente_context_real_requests import _login
    from tests.test_web_bootstrap import _cfg_web, _seed_tenant_admin, _write_studio_config
    from web.app import create_app

    _write_studio_config(tmp_path / "config" / "studio.json")
    app = create_app(_cfg_web(tmp_path))
    studio, admin = _seed_tenant_admin(app, studio_nome="Studio PEC Lex", studio_slug="studio-pec-lex")
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    _write_studio_config(Path(paths["CONFIG_STUDIO_DB"]))
    gestore = GestioneFascicoli(db_path=paths["FASCICOLI_DB"], documents_dir=paths["FASCICOLI_DOCS"],
                               studio_db=StudioDB.get(paths["STUDIO_DB"]))
    fascicolo = gestore.nuovo("Fascicolo PEC", next(iter(TipoFascicolo)))
    pec_db = Path(paths.get("PEC_AUDIT_DB") or Path(paths["EMAIL_CASELLA_DB"]).parent / "pec_audit.sqlite")
    repo = PecAuditRepository(pec_db, tenant_id=studio.slug)
    raw = b"From: mittente@example.test\r\nTo: studio@example.test\r\nSubject: PEC di prova\r\n\r\nTest\r\n"
    pec = repo.ingest_mime(raw, account_email="studio@example.test", enqueue=False)
    richiesta = f"Archivia la PEC audit ID {pec['id']}"

    def chat(client, messages):
        response = client.post("/api/assistente/chat", json={"messages": messages})
        assert response.status_code == 200
        evento = next(line for line in response.get_data(as_text=True).splitlines() if line.startswith("data: {"))
        return json.loads(evento[6:])["payload"]

    with app.test_client() as client:
        _login(client, studio, admin)
        storia = [{"role": "user", "content": richiesta}]
        domanda = chat(client, storia)
        assert "rispondi con" in domanda["answer"]
        storia.extend([
            {"role": "assistant", "content": domanda["answer"]},
            {"role": "user", "content": f"Nel fascicolo ID {fascicolo.id}"},
        ])
        proposta = chat(client, storia)["lex_unified_chat"]["renderer_blocks"][0]
        conferma = proposta["actions"][0]["prompt"]
        assert not gestore.get(fascicolo.id).documenti
        esito = chat(client, [{"role": "user", "content": conferma}])
        assert esito["lex_unified_chat"]["renderer_blocks"][0]["title"] == "PEC archiviata"
        assert raw in [file.read_bytes() for file in Path(paths["FASCICOLI_DOCS"]).rglob("*.eml")]

        richiesta_allegati = f"Prepara la richiesta per gli allegati mancanti della PEC audit ID {pec['id']}"
        esito_allegati = chat(client, [{"role": "user", "content": richiesta_allegati}])
        assert "Non risultano allegati obbligatori mancanti" in esito_allegati["answer"]

        mime = client.get(f"/api/pec/messages/{pec['id']}/mime")
        assert mime.status_code == 200 and mime.data == raw
        assert mime.mimetype == "message/rfc822"

        richiesta_scadenza = f"Mostra la proposta di scadenza della PEC audit ID {pec['id']}"
        esito_scadenza = chat(client, [{"role": "user", "content": richiesta_scadenza}])
        assert "non contiene una proposta" in esito_scadenza["answer"]

        comando_riesame = f"Riesegui il controllo della PEC audit ID {pec['id']}"
        proposta_riesame = chat(client, [{"role": "user", "content": comando_riesame}])
        conferma_riesame = proposta_riesame["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]
        assert not repo.get_message_detail(pec["id"])["validation_report"]
        esito_riesame = chat(client, [{"role": "user", "content": conferma_riesame}])
        assert "Controllo PEC aggiornato" in esito_riesame["answer"]
        assert repo.get_message_detail(pec["id"])["validation_report"]
        comando_rapporto = f"Leggi il rapporto di controllo della PEC audit ID {pec['id']}"
        rapporto = chat(client, [{"role": "user", "content": comando_rapporto}])
        blocchi = rapporto["lex_unified_chat"]["renderer_blocks"]
        assert blocchi[0]["title"] == "PEC di prova"
        rapporto_archivio = repo.get_message_detail(pec["id"])["validation_report"]
        titoli = [blocco["title"] for blocco in blocchi]
        assert all(rilievo["title"] in titoli for rilievo in rapporto_archivio["issues"])
        assert blocchi[-1]["items"][0]["href"] == f"/api/pec/messages/{pec['id']}/mime"

        comando_fascicoli = f"Mostra i fascicoli candidati della PEC audit ID {pec['id']}"
        esito_fascicoli = chat(client, [{"role": "user", "content": comando_fascicoli}])
        assert esito_fascicoli["ok"]

        replica_riesame = chat(client, [{"role": "user", "content": conferma_riesame}])
        assert "non è più valida" in replica_riesame["answer"]

        from datetime import date, timedelta
        from email import policy
        from email.message import EmailMessage

        from pct.agenda import Agenda
        from pct.scadenziario import GestioneScadenziario

        giorno = date.today() + timedelta(days=45)
        comunicazione = EmailMessage()
        comunicazione["Subject"] = "Comunicazione di cancelleria: fissazione udienza"
        comunicazione["From"] = "cancelleria@civile.ptel.giustiziacert.it"
        comunicazione["To"] = "studio@example.test"
        comunicazione["Message-ID"] = "<udienza-lex@example.test>"
        comunicazione.set_content(f"Udienza del {giorno:%d/%m/%Y} ore 09:15.")
        udienza = repo.ingest_mime(comunicazione.as_bytes(policy=policy.SMTP),
                                  account_email="studio@example.test", folder="INBOX")
        repo.run_pending_jobs(limit=30, actor="pytest")

        studio_db = StudioDB.get(paths["STUDIO_DB"])

        def scadenze():
            return GestioneScadenziario(paths["SCADENZIARIO_DB"], studio_db=studio_db).tutte(solo_aperte=False)

        assert not scadenze()
        domanda_udienza = f"Mostra la proposta di scadenza della PEC audit ID {udienza['id']}"
        proposta_udienza = chat(client, [{"role": "user", "content": domanda_udienza}])
        scheda = proposta_udienza["lex_unified_chat"]["renderer_blocks"][0]
        assert {"label": "Data proposta", "value": giorno.isoformat()} in scheda["fields"]
        conferma_udienza = scheda["actions"][0]["prompt"]
        assert not scadenze()
        risposta_udienza = chat(client, [{"role": "user", "content": conferma_udienza}])
        assert len(scadenze()) == 1, risposta_udienza["answer"]
        assert scadenze()[0].data_scadenza.startswith(giorno.isoformat())
        def eventi_agenda():
            return Agenda(paths["AGENDA_DB"], studio_db=studio_db).tutti()

        eventi = eventi_agenda()
        udienze = [evento for evento in eventi if not evento.external_uid.startswith("PEC_RICEZIONE:")]
        assert len(udienze) == 1
        assert udienze[0].data_ora.startswith(giorno.isoformat())
        assert sum(evento.external_uid.startswith("PEC_RICEZIONE:") for evento in eventi) == 1
        chat(client, [{"role": "user", "content": conferma_udienza}])
        assert len(scadenze()) == 1
        assert len(eventi_agenda()) == len(eventi)

        from pct.email_client import EmailRicevuta, StatoEmail
        from web.services.email_storage_runtime import create_email_mailbox

        casella = create_email_mailbox(paths["EMAIL_CASELLA_DB"])
        email_id = "PEC-LOCALE-LEX"
        eml = casella._salva_eml_originale(email_id, raw.replace(b"PEC di prova", b"PEC locale da acquisire"))
        casella.aggiungi(EmailRicevuta(
            id=email_id, cartella="INBOX", stato=StatoEmail.NON_LETTA,
            mittente="mittente@example.test", destinatari="studio@example.test",
            oggetto="PEC locale da acquisire", eml_file=eml["eml_file"], eml_sha256=eml["eml_sha256"],
        ))
        proposta_locale = chat(client, [{"role": "user", "content": f"Acquisisci la PEC locale ID {email_id}"}])
        scheda_locale = proposta_locale["lex_unified_chat"]["renderer_blocks"][0]
        assert scheda_locale["title"] == "PEC locale da acquisire"
        conferma_locale = scheda_locale["actions"][0]["prompt"]
        acquisita = chat(client, [{"role": "user", "content": conferma_locale}])
        rapporto_locale = acquisita["lex_unified_chat"]["renderer_blocks"][0]["items"][0]["prompt"]
        assert chat(client, [{"role": "user", "content": rapporto_locale}])["lex_unified_chat"]["renderer_blocks"][0]["title"] == "PEC locale da acquisire"
        assert "non è più valida" in chat(client, [{"role": "user", "content": conferma_locale}])["answer"]

    with repo.connect() as conn:
        audit = conn.execute(
            "SELECT resource_id FROM pec_audit_log WHERE action=?",
            ("pec.missing_attachment.requested",),
        ).fetchall()
    assert [row["resource_id"] for row in audit] == [pec["id"]]


def test_scadenza_pec_distingue_proposta_e_udienza(monkeypatch):
    from lex.http_archivia_pec import scadenze_pec_http_payload

    proposta = {"due_date": "2027-01-03", "title": "Deposito note", "reason": "Data rilevata nell’atto"}
    udienza = {"due_date": "2027-01-10", "event_time": "11:30", "title": "Udienza"}
    repo = SimpleNamespace(get_message_detail=lambda _: {
        "validation_report": {"deadline_proposal": proposta, "hearing_proposals": [udienza, udienza]},
    })

    def apri_repo(*, read_only):
        assert read_only
        return repo

    monkeypatch.setattr(pec_pipeline_api, "_repo", apri_repo)
    app = Flask(__name__)
    with app.test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda _: True)
        domanda = "Mostra le scadenze della PEC audit ID pec_test"
        blocchi = scadenze_pec_http_payload(domanda)["lex_unified_chat"]["renderer_blocks"]
        assert [blocco["title"] for blocco in blocchi] == ["Deposito note", "Udienza", "Fonte"]
        assert {"label": "Ora", "value": "11:30"} in blocchi[1]["fields"]
        assert blocchi[2]["items"][0]["href"] == "/api/pec/messages/pec_test/mime"
        g.utente_corrente.ha_permesso = lambda p: p != "scadenziario.leggi"
        assert "lex_unified_chat" not in scadenze_pec_http_payload(domanda)


def test_registra_scadenza_solo_con_proposta_invariata_e_conferma_monouso(tmp_path, monkeypatch):
    from lex.http_archivia_pec import scadenze_pec_http_payload
    from web.services import registro_letture_runtime

    monkeypatch.setattr(registro_letture_runtime, "percorso_registro", lambda: tmp_path / "letture.json")
    proposta = {"due_date": "2027-01-03", "title": "Deposito note", "auto_create": True}
    chiamate = []

    def schedula(pec_id, **kwargs):
        chiamate.append((pec_id, kwargs["report"]["deadline_proposal"]["due_date"]))
        return {"ok": True, "message": "Termine registrato"}

    repo = SimpleNamespace(
        get_message_detail=lambda _: {"validation_report": {"deadline_proposal": proposta}},
        schedule_deadline_from_payload=schedula,
    )
    monkeypatch.setattr(pec_pipeline_api, "_repo", lambda *, read_only: repo)
    app = Flask(__name__)
    domanda = "Mostra la proposta di scadenza della PEC audit ID pec_test"

    def prepara():
        return scadenze_pec_http_payload(domanda)["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]

    with app.test_request_context():
        g.utente_corrente = SimpleNamespace(id="1", ha_permesso=lambda _: True)
        conferma = prepara()
        assert chiamate == []
        proposta["due_date"] = "2027-01-07"
        assert "è cambiato" in scadenze_pec_http_payload(conferma)["answer"]
        assert chiamate == []
        conferma = prepara()
        g.utente_corrente.ha_permesso = lambda p: p != "agenda.scrivi"
        assert "permessi" in scadenze_pec_http_payload(conferma)["answer"]
        g.utente_corrente.ha_permesso = lambda _: True
        assert scadenze_pec_http_payload(conferma)["answer"] == "Termine registrato"
        assert "non è più valida" in scadenze_pec_http_payload(conferma)["answer"]
        assert chiamate == [("pec_test", "2027-01-07")]


def test_fascicoli_pec_mostra_ufficio_e_omette_candidati_invisibili(monkeypatch):
    from lex import http_archivia_pec as operazioni

    fascicolo = SimpleNamespace(id="VISIBILE", titolo="Pratica visibile", tribunale="Tribunale di Palmi",
                                numero_rg="10", anno_rg=2026, rg_completo="RG 10/2026",
                                nome_cliente="Cliente di prova")
    repo = SimpleNamespace(get_message_detail=lambda _: {
        "message": {"linked_fascicolo_id": "VISIBILE"},
        "fascicolo_link": {"candidates": [
            {"id": "VISIBILE", "reasons": ["RG coincidente"]},
            {"id": "RISERVATO", "title": "Pratica riservata"},
        ]},
    })
    monkeypatch.setattr(pec_pipeline_api, "_repo", lambda *, read_only: repo)
    monkeypatch.setattr(helpers, "get_fascicoli", lambda: None)
    monkeypatch.setattr(operazioni, "fascicoli_per_riferimento",
                        lambda _, riferimento, id_: [fascicolo] if id_ == "VISIBILE" else [])
    app = Flask(__name__)
    with app.test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda permesso: permesso != "fascicoli.scrivi")
        domanda = "Mostra i fascicoli candidati della PEC audit ID pec_test"
        blocchi = operazioni.fascicoli_pec_http_payload(domanda)["lex_unified_chat"]["renderer_blocks"]
        assert [blocco["title"] for blocco in blocchi] == ["Pratica visibile"]
        assert {"label": "Ufficio giudiziario", "value": "Tribunale di Palmi"} in blocchi[0]["fields"]
        assert {"label": "Motivi della proposta", "value": "RG coincidente"} in blocchi[0]["fields"]
        assert blocchi[0]["actions"] == [
            {"label": "Apri il fascicolo", "href": "/fascicoli/VISIBILE"},
            {"label": "Verifica il fascicolo con PolisWeb", "prompt": "Verifica il fascicolo id VISIBILE con PolisWeb"},
        ]


def test_riscontro_pec_distingue_ufficio_con_rg_uguale():
    from lex.http_archivia_pec import _riscontro_fascicolo_pec

    fascicolo = SimpleNamespace(id="F1", numero_rg="10", anno_rg=2026, tribunale="Tribunale di Palmi")
    profilo = {"numero_ruolo_certificato": "10/2026", "ufficio": "Tribunale di Reggio Calabria"}
    dettaglio = {"validation_report": {"procedural_profile": profilo}}
    riscontro = _riscontro_fascicolo_pec(dettaglio, fascicolo)
    assert riscontro == {
        "rg": "10/2026", "ufficio": profilo["ufficio"], "esito": "Ufficio giudiziario discordante",
        "conflitti": ["Ufficio giudiziario discordante"],
    }

    for parziale, messaggio in (
        ({"numero_rg": "10/2026"}, "RG coincidente. Ufficio giudiziario da verificare"),
        ({"ufficio": "Tribunale di Palmi"}, "Ufficio giudiziario coincidente. RG da verificare"),
    ):
        riscontro = _riscontro_fascicolo_pec({"parsed": {"procedural_profile": parziale}}, fascicolo)
        assert riscontro["esito"] == messaggio
        assert riscontro["conflitti"] == []
    profilo["ufficio"] = "Tribunale di Palmi"
    assert "RG e ufficio giudiziario coincidono" in _riscontro_fascicolo_pec(dettaglio, fascicolo)["esito"]
    dettaglio["message"] = {"linked_fascicolo_id": "F2"}
    assert "già collegata a un altro fascicolo" in _riscontro_fascicolo_pec(dettaglio, fascicolo)["esito"]
