from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from pct.storage import StudioDB
from tests.test_web_bootstrap import _cfg_web, _seed_tenant_admin, _write_studio_config


QSP_ATTACHMENT_OCR_TEXT = (
    "CORTE SUPREMA DI CASSAZIONE QUINTA SEZIONE PENALE. Oggetto: ricorso n. 9966/2026 R.G. "
    "E' pervenuto all'esame preliminare di questo Ufficio il ricorso RG 9966/26, proposto nell'interesse "
    "di Gianfranco Greco avverso la sentenza della Corte d'appello di Caltanissetta del 10 ottobre 2025. "
    "La pena è stata concordata tra le parti ex art. 599-bis cod. proc. pen. "
    "Il ricorrente deduce, con quattro motivi, le seguenti censure: - l'illegalità della pena, per non "
    "essere stato motivato il giudizio di comparazione tra la recidiva e le ulteriori circostanze; - il difetto "
    "di controllo giudiziale sull'accordo; - la motivazione apparente in ordine all'esclusione di cause di "
    "proscioglimento ex art. 129 cod. proc. pen.; - la violazione dei limiti del concordato. "
    "Al netto del riferimento nominalistico alla illegalità della pena, il ricorso pone il tema della deducibilità "
    "dell'erronea determinazione della sanzione, concordata tra le parti ex art. 599-bis cod. proc. pen., "
    "con richiamo all'art. 81, comma secondo, cod. pen."
)


def _seed_studio_con_moscato(tmp_path: Path, *, multi_tenant: bool = False):
    from pct.agenda import Agenda, TipoAppuntamento
    from pct.clienti import GestioneClienti, Indirizzo, Recapiti, TipoCliente
    from pct.tenant import GestioneTenant
    from web.app import create_app

    _write_studio_config(tmp_path / "config" / "studio.json")
    app = create_app({**_cfg_web(tmp_path), "MULTI_TENANT": multi_tenant})
    studio, admin = _seed_tenant_admin(
        app,
        studio_nome="Studio Lex Client Test",
        studio_slug="studio-lex-client-test",
    )
    manager = GestioneTenant(app.config["TENANTS_REGISTRY"])
    paths = manager.percorsi_dati(studio.slug, reconcile_aliases=False)
    _write_studio_config(Path(paths["CONFIG_STUDIO_DB"]))
    studio_db = StudioDB.get(paths["STUDIO_DB"])

    clienti = GestioneClienti(db_path=paths["CLIENTI_DB"], studio_db=studio_db)
    cliente = clienti.nuovo(
        TipoCliente.PERSONA_FISICA,
        nome="Marco",
        cognome="Moscato",
        codice_fiscale="MSCMRC80A01H501Z",
    )
    clienti.aggiorna(
        cliente.id,
        indirizzo_residenza=Indirizzo(via="Via Roma", civico="12", cap="89029", comune="Taurianova", provincia="RC"),
        consenso_trattamento=True,
        data_consenso="2026-03-15",
        modalita_consenso="digitale",
        tag=["Collaudo"],
        recapiti=Recapiti(
            telefono="0966123456",
            email="marco.moscato@example.test",
            pec="marco.moscato@pec.example.test",
        ),
    )

    agenda = Agenda(db_path=paths["AGENDA_DB"], studio_db=studio_db)
    agenda.aggiungi(
        "Udienza istruttoria Moscato",
        TipoAppuntamento.UDIENZA,
        "2026-04-10T09:30:00",
        durata_minuti=45,
        luogo="Aula 2",
        cliente="Marco Moscato",
        id_cliente=cliente.id,
        procedimento="RG 23/2026",
        tribunale="Tribunale di Palmi",
    )
    return app, studio, admin


def _login(client, studio, admin) -> None:
    response = client.post(
        "/login",
        data={
            "username": admin.username,
            "password": "PasswordSicura!123",
            "studio_slug": studio.slug,
        },
        follow_redirects=False,
    )
    assert response.status_code == 302


def test_assistente_context_risponde_con_dati_cliente_reali(tmp_path: Path):
    from pct.clienti import GestioneClienti, TipoCliente
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    clienti = GestioneClienti(db_path=paths["CLIENTI_DB"], studio_db=StudioDB.get(paths["STUDIO_DB"]))
    clienti.nuovo(TipoCliente.PERSONA_GIURIDICA, ragione_sociale="Società Collaudo",
                 codice_ateco="62.01", data_costituzione="2010-03-05")


    with app.test_client() as client:
        _login(client, studio, admin)
        response = client.post(
            "/api/assistente/context",
            json={"question": "mi dati i dati del cliente marco moscato", "context_label": "Contesto clienti"},
        )

        anagrafica = client.post("/api/assistente/context", json={
            "question": "Mostra la scheda anagrafica del cliente Marco Moscato",
        }).get_json()

        mirata = client.post("/api/assistente/context", json={
            "question": "Mostra il consenso del cliente Marco Moscato",
        }).get_json()
        mirata_societa = client.post("/api/assistente/context", json={
            "question": "Mostra i dati societari del cliente Società Collaudo",
        }).get_json()
        societa = client.post("/api/assistente/context", json={
            "question": "Mostra la scheda anagrafica del cliente Società Collaudo",
        }).get_json()

    payload = response.get_json()
    answer = payload.get("answer", "")
    assert response.status_code == 200
    assert payload["ok"] is True
    assert payload["query_type"] == anagrafica["query_type"]
    dati_cliente = payload["lex_unified_chat"]["renderer_blocks"]
    assert dati_cliente == anagrafica["lex_unified_chat"]["renderer_blocks"]
    assert dati_cliente[0]["title"] == "Moscato Marco"
    recapiti = next(blocco["fields"] for blocco in dati_cliente if blocco["title"] == "Recapiti")
    assert {"label": "Email", "value": "marco.moscato@example.test"} in recapiti
    assert {"label": "PEC", "value": "marco.moscato@pec.example.test"} in recapiti
    assert {"label": "Telefono", "value": "0966123456"} in recapiti
    assert "base documentale disponibile non e' ancora sufficiente" not in answer
    assert "Non ho trovato dati reali sufficienti" not in answer


    blocchi = anagrafica["lex_unified_chat"]["renderer_blocks"]
    privacy = next(blocco for blocco in blocchi if blocco["title"] == "Consenso al trattamento")
    assert privacy["fields"] == [
        {"label": "Consenso registrato", "value": "Sì"},
        {"label": "Data del consenso", "value": "2026-03-15"},
        {"label": "Modalità del consenso", "value": "digitale"},
    ]
    studio = next(blocco for blocco in blocchi if blocco["title"] == "Dati dello studio")
    assert {"label": "Tag", "value": "Collaudo"} in studio["fields"]
    cliente, solo_consenso, _fonte = mirata["lex_unified_chat"]["renderer_blocks"]
    assert cliente["title"] == "Moscato Marco"
    assert solo_consenso == privacy
    assert "marco.moscato@example.test" not in json.dumps(mirata)
    _cliente, dati_societari, _fonte = mirata_societa["lex_unified_chat"]["renderer_blocks"]
    assert {"label": "Codice ATECO", "value": "62.01"} in dati_societari["fields"]

    scheda_societa = next(blocco for blocco in societa["lex_unified_chat"]["renderer_blocks"] if blocco["title"] == "Anagrafica")
    assert {"label": "Codice ATECO", "value": "62.01"} in scheda_societa["fields"]
    assert {"label": "Data di costituzione", "value": "2010-03-05"} in scheda_societa["fields"]

def test_assistente_legge_campi_mirati_della_scheda_cliente(tmp_path: Path):
    from pct.clienti import DocumentoIdentita, GestioneClienti, Indirizzo
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    clienti = GestioneClienti(db_path=paths["CLIENTI_DB"], studio_db=StudioDB.get(paths["STUDIO_DB"]))
    cliente = clienti.tutti()[0]
    clienti.aggiorna(
        cliente.id,
        indirizzo_domicilio=Indirizzo(via="Via Milano", civico="5"),
        note="Richiamare al mattino.",
        note_riservate="Nota interna assente dalla scheda nativa.",
        provenienza="Passaparola",
        documento=DocumentoIdentita(numero="COLLAUDO123", data_scadenza="2030-01-30"),
    )

    with app.test_client() as client:
        _login(client, studio, admin)
        for domanda, indirizzi_attesi in (
            ("Mostra la residenza", ["Residenza"]),
            ("Mostra il domicilio", ["Domicilio"]),
            ("Mostra gli indirizzi", ["Residenza", "Domicilio"]),
        ):
            payload = client.post("/api/assistente/context", json={
                "question": f"{domanda} del cliente Marco Moscato",
            }).get_json()
            blocchi = payload["lex_unified_chat"]["renderer_blocks"]
            assert [campo["label"] for campo in blocchi[1]["fields"]] == indirizzi_attesi
            assert blocchi[2]["items"][0]["href"] == f"/clienti/{cliente.id}/cartella"

        payload = client.post("/api/assistente/context", json={
            "question": "Mostra i dati del documento d’identità del cliente Marco Moscato",
        }).get_json()
        documento = payload["lex_unified_chat"]["renderer_blocks"][1]
        assert documento["title"] == "Documento d’identità"
        assert {"label": "Numero", "value": "COLLAUDO123"} in documento["fields"]
        assert {"label": "Data scadenza", "value": "2030-01-30"} in documento["fields"]

        for domanda, campo, valore in (
            ("Mi dai il numero di telefono", "Telefono", "0966123456"),
            ("Qual è l’indirizzo PEC", "PEC", "marco.moscato@pec.example.test"),
            ("Mostra l’email", "Email", "marco.moscato@example.test"),
            ("Qual è il codice fiscale", "Codice fiscale", cliente.codice_fiscale),
        ):
            payload = client.post("/api/assistente/context", json={
                "question": f"{domanda} del cliente Marco Moscato",
            }).get_json()
            assert [blocco["type"] for blocco in payload["lex_unified_chat"]["renderer_blocks"]] == [
                "client_card", "client_card", "actions",
            ]
            assert payload["lex_unified_chat"]["renderer_blocks"][1]["fields"] == [{"label": campo, "value": valore}]



        for richiesta, campi_attesi in (
            ("Mostra le note", [{"label": "Note", "value": "Richiamare al mattino."}]),
            ("Mostra i dati dello studio", [{"label": "Provenienza", "value": "Passaparola"}]),
        ):
            response = client.post("/api/assistente/context", json={
                "question": f"{richiesta} del cliente Marco Moscato",
            })
            assert "Nota interna assente" not in response.get_data(as_text=True)
            campi = response.get_json()["lex_unified_chat"]["renderer_blocks"][1]["fields"]
            assert all(campo in campi for campo in campi_attesi)
            if richiesta == "Mostra le note":
                assert campi == campi_attesi


def test_assistente_chat_stream_risponde_con_dati_cliente_reali(tmp_path: Path):
    app, studio, admin = _seed_studio_con_moscato(tmp_path)

    with app.test_client() as client:
        _login(client, studio, admin)
        response = client.post(
            "/api/assistente/chat",
            json={"message": "mi dati i dati del cliente marco moscato", "context_label": "Contesto clienti"},
        )

        stream = response.get_data(as_text=True)
        assert response.status_code == 200
        assert "Moscato Marco" in stream
        assert "marco.moscato@example.test" in stream
        assert "base documentale disponibile non e' ancora sufficiente" not in stream

        studio_nativo = client.get("/api/v1/ui/studio").get_json()
        studio_lex = client.post("/api/assistente/chat", json={"messages": [
            {"role": "user", "content": "Mostra il quadro organizzativo dello studio"},
        ]})
        raw = next(riga for riga in studio_lex.get_data(as_text=True).splitlines() if riga.startswith("data: {"))
        quadro = json.loads(raw[6:])["payload"]
        assert quadro["query_type"] == "organizzazione_studio"
        nativo_clienti = next(voce for voce in studio_nativo["metrics"] if voce["id"] == "clienti")
        scheda_clienti = next(scheda for scheda in quadro["lex_unified_chat"]["renderer_blocks"]
                              if scheda.get("title") == nativo_clienti["label"])
        assert {"label": "Valore", "value": str(nativo_clienti["value"])} in scheda_clienti["fields"]

        nativo_archivio = next(voce for voce in studio_nativo["metricContexts"]["fascicoli"] if voce["id"] == "archiviati")
        scheda_fascicoli = next(scheda for scheda in quadro["lex_unified_chat"]["renderer_blocks"]
                                if scheda.get("title") == "Fascicoli")
        dettaglio = client.post("/api/assistente/context", json={"question": scheda_fascicoli["actions"][0]["prompt"]}).get_json()
        scheda_archivio = next(scheda for scheda in dettaglio["lex_unified_chat"]["renderer_blocks"]
                               if scheda.get("title") == nativo_archivio["label"])
        assert scheda_archivio["actions"][0]["href"] == nativo_archivio["href"]
        assert {"label": "Valore", "value": str(nativo_archivio["value"])} in scheda_archivio["fields"]

        elenco = client.post("/api/assistente/chat", json={"messages": [
            {"role": "user", "content": "Mostra i clienti attivi cerca Moscato Marco"},
        ]})
        native = client.get("/api/v1/ui/clienti").get_json()["items"]
        atteso = next(voce for voce in native if voce["name"] == "Moscato Marco")
        raw = next(riga for riga in elenco.get_data(as_text=True).splitlines() if riga.startswith("data: {"))
        payload = json.loads(raw[6:])["payload"]
        scheda = payload["lex_unified_chat"]["renderer_blocks"][0]
        assert payload["query_type"] == "elenco_clienti"
        assert scheda["title"] == atteso["name"]
        assert scheda["actions"][0]["href"] == atteso["href"]
        export = client.post("/api/assistente/chat", json={"messages": [
            {"role": "user", "content": f"Esporta i clienti ID {atteso['id']} in CSV"},
        ]})
        raw = next(riga for riga in export.get_data(as_text=True).splitlines() if riga.startswith("data: {"))
        azione = json.loads(raw[6:])["payload"]["lex_unified_chat"]["renderer_blocks"][0]["items"][0]
        csv = client.get(azione["href"])
        assert csv.status_code == 200 and csv.mimetype == "text/csv"
        assert len(csv.get_data(as_text=True).strip().splitlines()) == 2
        assert atteso["id"] in csv.get_data(as_text=True)
        azione_pagina = next(
            voce for voce in payload["lex_unified_chat"]["renderer_blocks"][-1]["items"]
            if voce["label"] == "Esporta questa pagina in CSV"
        )
        assert client.get(azione_pagina["href"]).data == csv.data
        pdf_evento = client.post("/api/assistente/chat", json={"messages": [
            {"role": "user", "content": "Esporta i clienti attivi in PDF"},
        ]})
        raw = next(riga for riga in pdf_evento.get_data(as_text=True).splitlines() if riga.startswith("data: {"))
        azione_pdf = json.loads(raw[6:])["payload"]["lex_unified_chat"]["renderer_blocks"][0]["items"][0]
        pdf = client.get(azione_pdf["href"])
        assert pdf.status_code == 200 and pdf.mimetype == "application/pdf"
        assert pdf.data.startswith(b"%PDF-")


def test_assistente_chat_questione_penale_rg_non_finisce_nell_editor(tmp_path: Path, monkeypatch):
    from pct.legal_update_repository import LegalUpdateRepository, derive_legal_updates_db_path

    monkeypatch.setattr(
        "lex.legal_sources.tools.search_legal_sources",
        lambda query, limit=6: {"data": {"passages": []}},
    )
    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    repo = LegalUpdateRepository(
        db_path=derive_legal_updates_db_path(app.config["LEGAL_INTELLIGENCE_DB"]),
        json_path="",
    )
    with sqlite3.connect(repo.db_path) as conn:
        conn.executemany(
            """
            INSERT INTO web_verification_evidence (
                evidence_key, source_code, source_name, query, origin, title,
                source_url, attachment_url, attachment_type, sha256, is_official,
                context_chars, excerpt, content_text, matched_terms_json,
                verification_status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    "qsp-page",
                    "cassazione_massimario",
                    "Corte Suprema di Cassazione",
                    "Questione Penale Pendente del ricorso R.G. 9926/2026",
                    "pagina_fonte_ufficiale",
                    "Questione Penale Pendente del ricorso R.G. 9926/2026 ud. 09/07/2026",
                    "https://www.cortedicassazione.it/it/qsp_dettaglio.page?contentId=QSP50194",
                    "",
                    "",
                    "a" * 64,
                    1,
                    915,
                    "Questione penale pendente R.G. 9926/2026. Se, avverso la sentenza emessa a seguito di concordato in appello, siano deducibili con il ricorso per cassazione i vizi attinenti alla determinazione della pena non comportanti l'illegalità della stessa.",
                    "Data inserimento: 05 maggio 2026 Questione penale Pendente del ricorso R.G. n. 9926/2026 ud. 09/07/2026 Se, avverso la sentenza emessa a seguito di concordato in appello, siano deducibili con il ricorso per cassazione i vizi attinenti alla determinazione della pena non comportanti l'illegalità della stessa. Ricorrente: Turco G. Relatore: E. Morosini Data udienza: 09 luglio 2026 Riferimenti normativi: Cod. proc. pen. artt. 599-bis e 606 Allegati Ordinanza di rimessione.",
                    '["questione penale", "9926/2026"]',
                    "verified",
                ),
                (
                    "qsp-attachment",
                    "cassazione_massimario",
                    "Corte Suprema di Cassazione",
                    "Questione Penale Pendente del ricorso R.G. 9926/2026",
                    "allegato_fonte_ufficiale",
                    "Ordinanza di rimessione",
                    "https://www.cortedicassazione.it/it/qsp_dettaglio.page?contentId=QSP50194",
                    "https://www.cortedicassazione.it/resources/cms/documents/Nota_Ufficio_Spoglio_V_Sez._penale_RG_9966_2026_1.pdf",
                    "pdf",
                    "b" * 64,
                    1,
                    620,
                    "R.G. 9966/2026. Ordinanza di rimessione.",
                    QSP_ATTACHMENT_OCR_TEXT,
                    '["ordinanza", "rimessione", "9966/2026"]',
                    "verified",
                ),
            ],
        )
        conn.commit()

    question = "Questione Penale Pendente del ricorso R.G. 9926/2026"
    with app.test_client() as client:
        _login(client, studio, admin)
        response = client.post(
            "/api/assistente/chat",
            json={
                "messages": [
                    {"role": "user", "content": "Come mi supporta Lex nell'editor professionale per una bozza?"},
                    {"role": "assistant", "content": "Editor Lex: supporto alla redazione."},
                    {"role": "user", "content": question},
                ],
                "context_label": "Lex",
                "page_context": "editor",
                "page_path": "/redazione-atti",
                "mode": "fascicolo",
            },
        )

    wire_stream = response.get_data(as_text=True)
    assert response.status_code == 200
    events = [json.loads(line[6:]) for line in wire_stream.splitlines()
              if line.startswith("data: ") and line != "data: [DONE]"]
    payloads = [event["payload"] for event in events if "payload" in event]
    assert len(payloads) == 1, "La risposta governata deve conservare il payload e le fonti."
    payload = payloads[0]
    assert payload["metadata"]["studio_reasoner"]["plan"]["intent"] == "official_sources_lookup"
    assert any(source.get("title") == "Ordinanza di rimessione" for source in payload["sources"])
    # I nomi tecnici nei metadati non sono testo mostrato né prova di routing editor.
    # Le verifiche del contenuto restano sul testo decodificato letto dall'utente.
    stream = payload["answer"]
    assert "Allegato: **Ordinanza di rimessione**." in stream
    assert "### Sintesi" in stream
    assert "Non risulta una sentenza" in stream
    assert "Motivi/censure dal PDF collegato" in stream
    assert "PDF ufficialmente collegato" in stream
    assert "principio in discussione" in stream
    assert "concordato in appello" in stream
    assert "Cod. proc. pen. artt. 599-bis e 606" in stream
    assert "Punto da verificare" in stream
    assert "Apri PDF ufficiale" in stream
    assert "Nota%5FUfficio%5FSpoglio%5FV%5FSez.%5Fpenale%5FRG%5F9966%5F2026%5F1.pdf" in stream
    assert "R.G. 9926/2026" in stream
    assert "R.G. 9966/2026" in stream
    assert "Contesto processuale" not in stream
    assert "Gianfranco Greco" not in stream
    assert "Estratto leggibile" not in stream
    assert "Editor Lex" not in stream
    assert "template_atti" not in stream


def test_assistente_context_ultime_udienze_legge_agenda_reale(tmp_path: Path):
    app, studio, admin = _seed_studio_con_moscato(tmp_path)

    with app.test_client() as client:
        _login(client, studio, admin)
        response = client.post("/api/assistente/context", json={"question": "ultime udienze"})

    payload = response.get_json()
    answer = payload.get("answer", "")
    assert response.status_code == 200
    assert payload["ok"] is True
    assert "Udienza istruttoria Moscato" in answer
    assert "Non ho trovato dati reali sufficienti" not in answer


def test_assistente_context_diffida_chiede_fascicolo_prima_di_compilare_senza_fonti_irreali(tmp_path: Path):
    app, studio, admin = _seed_studio_con_moscato(tmp_path)

    with app.test_client() as client:
        _login(client, studio, admin)
        response = client.post(
            "/api/assistente/context",
            json={
                "question": "scrivi diffida per il cliente marco moscato",
                "context_label": "Contesto clienti",
            },
        )

    payload = response.get_json()
    answer = payload.get("answer", "")
    assert response.status_code == 200
    assert payload["ok"] is True
    # L'anagrafica consente la precompilazione. La scelta del fascicolo e la
    # creazione della bozza richiedono ancora l'intervento dell'operatore.
    assert "Moscato Marco" in answer
    assert "Quale fascicolo o procedimento vuoi collegare?" in answer
    assert "Nessuna bozza" in answer
    assert "**Fatto**" not in answer
    assert "Udienza istruttoria Moscato" not in answer
    assert "[Studio Legale / Avv. Nome Cognome]" not in answer
    assert "Fonti consultate" not in answer
    assert "Contesto fonte" not in answer
    assert "\ufffd" not in answer


def test_chat_procura_legge_anagrafica_e_fascicolo_indicati(tmp_path: Path, monkeypatch):
    from pct.clienti import GestioneClienti
    from pct.fascicoli import GestioneFascicoli, TipoFascicolo
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    db = StudioDB.get(paths["STUDIO_DB"])
    clienti = GestioneClienti(db_path=paths["CLIENTI_DB"], studio_db=db)
    cliente = next(c for c in clienti.tutti() if c.codice_fiscale == "MSCMRC80A01H501Z")
    fascicoli = GestioneFascicoli(db_path=paths["FASCICOLI_DB"], documents_dir=paths["FASCICOLI_DOCS"], studio_db=db)

    with app.test_client() as client:
        _login(client, studio, admin)

        def chat(domanda):
            response = client.post("/api/assistente/chat", json={"messages": [{"role": "user", "content": domanda}]})
            assert response.status_code == 200
            evento = next(riga for riga in response.get_data(as_text=True).splitlines() if riga.startswith("data: {"))
            return json.loads(evento[6:])["payload"]

        solo_cliente = chat("Genera una procura alle liti di Marco Moscato")
        assert "Anteprima della procura da completare" in solo_cliente["answer"]
        assert "MSCMRC80A01H501Z" in solo_cliente["answer"] and "Via Roma" in solo_cliente["answer"]
        assert f"id_cliente={cliente.id}" in json.dumps(solo_cliente, ensure_ascii=False)

        pratica = fascicoli.nuovo("Recupero credito Moscato", TipoFascicolo.CIVILE, id_cliente=cliente.id,
                                 nome_cliente=cliente.nome_completo, numero_rg="23", anno_rg=2026,
                                 tribunale="Tribunale di Palmi")
        risultato = chat("Genera una procura alle liti per Marco Moscato, RG 23/2026 presso il Tribunale di Palmi")
        risposta = risultato["answer"]
        assert "Anteprima della procura" in risposta
        bozza = risposta.split("Anteprima della procura", 1)[1]
        assert "MSCMRC80A01H501Z" in bozza
        assert "Taurianova" in bozza and "Via Roma" in bozza
        assert "Palmi" in bozza and "23/2026" in bozza
        assert pratica.id.lower() in json.dumps(risultato, ensure_ascii=False).lower()
        discordante = chat("Genera una procura alle liti per Marco Moscato, RG 23/2026 presso il Tribunale di Milano")
        assert "Anteprima della procura" not in discordante["answer"]
        assert "MSCMRC80A01H501Z" not in json.dumps(discordante, ensure_ascii=False)

        from io import BytesIO
        from zipfile import ZipFile

        from pct.clienti import Indirizzo
        from pct.document_crypto import decrypt_doc

        comando_salva = next(
            voce["prompt"] for blocco in risultato["lex_unified_chat"]["renderer_blocks"]
            for voce in blocco.get("items", []) if isinstance(voce, dict) and voce.get("id") == "save_template_in_case"
        )
        assert comando_salva.endswith(f"fascicolo id {pratica.id} per il cliente id {cliente.id}")
        cliente_non_coincidente = comando_salva.removesuffix(cliente.id) + "CLIENTE-DIVERSO"
        negato = chat(cliente_non_coincidente)
        assert "non coincide" in negato["answer"] and not negato.get("lex_unified_chat")
        assert not fascicoli.get(pratica.id).documenti
        proposta = chat(comando_salva)["lex_unified_chat"]["renderer_blocks"]
        assert "Via Roma" in proposta[0]["text"]
        prima_conferma = proposta[1]["actions"][0]["prompt"]
        assert not fascicoli.get(pratica.id).documenti
        clienti.aggiorna(cliente.id, indirizzo_residenza=Indirizzo(
            via="Via Verdi", civico="5", cap="89029", comune="Taurianova", provincia="RC",
        ))
        assert "dati della bozza sono cambiati" in chat(prima_conferma)["answer"]
        proposta = chat(comando_salva)["lex_unified_chat"]["renderer_blocks"]
        assert "Via Verdi" in proposta[0]["text"]
        conferma = proposta[1]["actions"][0]["prompt"]
        salvata = chat(conferma)
        assert "Procura salvata come bozza modificabile" in salvata["answer"]
        blocco_salva = salvata["lex_unified_chat"]["renderer_blocks"][0]
        elenco = chat(blocco_salva["items"][1]["prompt"])["lex_unified_chat"]["renderer_blocks"]
        assert len(elenco) == 1
        doc_id = next(campo["value"] for campo in elenco[0]["fields"] if campo["label"] == "ID documento")
        assert doc_id in blocco_salva["items"][0]["href"]
        archivio = GestioneFascicoli(db_path=paths["FASCICOLI_DB"], documents_dir=paths["FASCICOLI_DOCS"],
                                    studio_db=db, carica_tutto=False)
        assert any(doc.id == doc_id for doc in archivio.get(pratica.id).documenti)
        documento = decrypt_doc(archivio.percorso_documento(pratica.id, doc_id).read_bytes())
        with ZipFile(BytesIO(documento)) as docx:
            contenuto = docx.read("word/document.xml")
        assert b"Via Verdi" in contenuto and b"MSCMRC80A01H501Z" in contenuto
        assert db.conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'practice_audit_events'"
        ).fetchone() is None
        download = client.get(f"/fascicoli/{pratica.id}/documenti/{doc_id}/scarica")
        assert download.status_code == 200 and download.data == documento
        audit = db.conn.execute(
            "SELECT actor, payload_json FROM practice_audit_events WHERE fascicolo_id = ? AND event_type = ?",
            (pratica.id, "DOC_DOWNLOADED"),
        ).fetchone()
        assert audit["actor"] == admin.username
        assert json.loads(audit["payload_json"])["document_id"] == doc_id
        traccia = chat(f"Mostra l’audit del documento id {doc_id} del fascicolo id {pratica.id}")
        scaricato, _fonte = traccia["lex_unified_chat"]["renderer_blocks"]
        assert scaricato["title"] == "Documento scaricato"
        assert {"label": "Operatore", "value": admin.username} in scaricato["fields"]
        assert doc_id in scaricato["actions"][0]["href"]
        assert "non è più valida" in chat(conferma)["answer"]

        senza_cliente = fascicoli.nuovo("Collaudo senza cliente", TipoFascicolo.CIVILE)
        assert "Collega l’anagrafica" in chat(f"Salva la bozza di procura nel fascicolo ID {senza_cliente.id}")["answer"]
        assert "fascicolo accessibile" in chat("Salva la bozza di procura nel fascicolo ID inesistente")["answer"]
        modello_assente = f"Salva la bozza del modello INESISTENTE nel fascicolo ID {pratica.id}"
        assert "modello richiesto non è disponibile" in chat(modello_assente)["answer"]
        permesso = type(admin).ha_permesso
        with monkeypatch.context() as limitato:
            limitato.setattr(type(admin), "ha_permesso", lambda utente, chiave: chiave != "fascicoli.scrivi" and permesso(utente, chiave))
            assert "non consente di salvare" in chat(comando_salva)["answer"]


def test_chat_sentenza_ambigua_richiede_ufficio_e_riassume_pdf_corretto(tmp_path: Path, monkeypatch):
    from hashlib import sha256
    import fitz

    from pct.clienti import GestioneClienti
    from pct.fascicoli import GestioneFascicoli, TipoDocumento, TipoFascicolo
    from pct.tenant import GestioneTenant

    def ocr_inatteso(*args, **kwargs):
        raise AssertionError("Le pagine della sentenza di collaudo hanno testo nativo estraibile.")

    monkeypatch.setattr("web.services.document_ocr_documento.recognize_page", ocr_inatteso)
    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    db = StudioDB.get(paths["STUDIO_DB"])
    cliente = next(iter(GestioneClienti(db_path=paths["CLIENTI_DB"], studio_db=db).tutti()))
    fascicoli = GestioneFascicoli(db_path=paths["FASCICOLI_DB"], documents_dir=paths["FASCICOLI_DOCS"], studio_db=db)

    def archivia_sentenza(ufficio, esito, *, pagina_senza_testo=False):
        fascicolo = fascicoli.nuovo(f"Contenzioso Moscato - {ufficio}", TipoFascicolo.CIVILE,
                                    id_cliente=cliente.id, nome_cliente=cliente.nome_completo,
                                    numero_rg="23", anno_rg=2026, tribunale=f"Tribunale di {ufficio}")
        with fitz.open() as pdf:
            pagina = pdf.new_page()
            pagina.insert_text((60, 60), f"TRIBUNALE DI {ufficio.upper()}\nRG 23/2026\nSENTENZA\n"
                               "Tra Marco Moscato e la controparte.\nIn fatto: controversia contrattuale.\n"
                               "In diritto: il giudice esamina i documenti prodotti.")
            if pagina_senza_testo:
                pdf.new_page()
            pdf.new_page().insert_text(
                (60, 60),
                f"P.Q.M.\nIl Tribunale {esito}.\n"
                "La decisione riguarda le richieste formulate dalle parti e i documenti esaminati.\n"
                "La cancelleria provvede alla comunicazione della sentenza.",
            )
            originale = pdf.tobytes()
        doc = fascicoli.aggiungi_documento(
            fascicolo.id, f"Sentenza {ufficio}.pdf", TipoDocumento.SENTENZA, originale,
            id_documento_portale="DOC-PALMI" if ufficio == "Palmi" else "",
        )
        return fascicolo, doc, originale

    palmi, doc_palmi, originale_palmi = archivia_sentenza("Palmi", "accoglie la domanda")
    palmi = fascicoli.aggiorna(palmi.id, codice_ufficio_portale="PALMI")
    reggio, doc_reggio, originale_reggio = archivia_sentenza("Reggio Calabria", "rigetta la domanda")
    altra_versione = fascicoli.aggiungi_documento(
        palmi.id, "Copia diversa di prova.pdf", TipoDocumento.ALTRO, originale_reggio,
    )


    with app.test_client() as client:
        _login(client, studio, admin)

        def chat(storia):
            response = client.post("/api/assistente/chat", json={"messages": storia})
            assert response.status_code == 200
            evento = next(riga for riga in response.get_data(as_text=True).splitlines() if riga.startswith("data: {"))
            return json.loads(evento[6:])["payload"]

        def verifica_file(domanda):
            return chat([{"role": "user", "content": domanda}])

        procura = verifica_file("Genera una procura alle liti di Marco Moscato")
        constatazione, anteprima = procura["answer"].split("Anteprima della procura da completare", 1)
        assert "Scegli il fascicolo per completare la procura" in constatazione
        assert palmi.titolo in constatazione and reggio.titolo in constatazione
        assert "MSCMRC80A01H501Z" in anteprima and "Via Roma" in anteprima
        assert "23/2026" not in anteprima and "Reggio Calabria" not in anteprima and "Tribunale di Palmi" not in anteprima
        assert not procura.get("created_document")
        assert "Scegli il fascicolo" in {
            blocco.get("title") for blocco in procura["lex_unified_chat"]["renderer_blocks"]
        }

        impronta = verifica_file(f"Calcola impronta SHA-256 del documento ID {doc_palmi.id} del fascicolo ID {palmi.id}")
        assert impronta["query_type"] == "impronta_documenti"
        assert sha256(originale_palmi).hexdigest() in json.dumps(impronta)
        assert "coincidono byte per byte" in verifica_file(
            f"Confronta i documenti ID {doc_palmi.id} e ID {doc_palmi.id} del fascicolo ID {palmi.id}"
        )["answer"]
        assert "contenuti binari diversi" in verifica_file(
            f"Confronta i documenti ID {doc_palmi.id} e ID {altra_versione.id} del fascicolo ID {palmi.id}"
        )["answer"]
        confronto_testi = verifica_file(
            f"Confronta il testo dei documenti ID {doc_palmi.id} e ID {altra_versione.id} del fascicolo ID {palmi.id}"
        )
        differenze = next(blocco["text"] for blocco in confronto_testi["lex_unified_chat"]["renderer_blocks"]
                          if blocco["type"] == "document_text")
        assert "Rimossa" in differenze and "accoglie la domanda" in differenze
        assert "Aggiunta" in differenze and "rigetta la domanda" in differenze
        assert "non è disponibile nel fascicolo indicato" in verifica_file(
            f"Confronta i documenti ID {doc_palmi.id} e ID {doc_reggio.id} del fascicolo ID {palmi.id}"
        )["answer"]

        due_rg = verifica_file(
            "Mostra la sentenza del cliente Marco Moscato RG 23/2026 o RG 24/2026 presso il Tribunale di Palmi"
        )
        assert "Indica un solo numero di R.G." in due_rg["answer"]
        assert not due_rg.get("lex_unified_chat")
        selezionata = verifica_file(
            "Visualizza la sentenza arrivata per il cliente Marco Moscato con numero RG 23 e anno 2026 presso il Tribunale di Palmi"
        )
        pdf_parlato = next(b for b in selezionata["lex_unified_chat"]["renderer_blocks"] if b["type"] == "sentenza_pdf")
        assert client.get(pdf_parlato["href"]).data == originale_palmi
        con_ufficio_prima = verifica_file(
            "Apri la sentenza del cliente Marco Moscato presso il Tribunale di Palmi, con R.G. 23/2026"
        )
        pdf_ufficio = next(b for b in con_ufficio_prima["lex_unified_chat"]["renderer_blocks"] if b["type"] == "sentenza_pdf")
        assert client.get(pdf_ufficio["href"]).data == originale_palmi

        storia = [{"role": "user", "content": "Mostra la sentenza del cliente Marco Moscato con RG 23/2026"}]
        scelta = chat(storia)
        assert "Indica anche l’ufficio giudiziario" in scelta["answer"]
        assert not any(b["type"] == "sentenza_pdf" for b in scelta["lex_unified_chat"]["renderer_blocks"])
        storia.extend([
            {"role": "assistant", "content": scelta["answer"]},
            {"role": "user", "content": "Tribunale di Palmi"},
        ])
        sentenza = chat(storia)
        blocchi = sentenza["lex_unified_chat"]["renderer_blocks"]
        pdf = next(b for b in blocchi if b["type"] == "sentenza_pdf")
        assert palmi.id in pdf["href"] and doc_palmi.id in pdf["href"]
        assert reggio.id not in pdf["href"]
        risposta_pdf = client.get(pdf["href"])
        assert risposta_pdf.mimetype == "application/pdf"
        assert risposta_pdf.data == originale_palmi
        per_titolo = verifica_file(f"Visualizza la sentenza del fascicolo «{palmi.titolo}»")
        pdf_titolo = next(b for b in per_titolo["lex_unified_chat"]["renderer_blocks"] if b["type"] == "sentenza_pdf")
        assert pdf_titolo["href"] == pdf["href"]
        per_numero = verifica_file(f"Scarica la sentenza del fascicolo numero {palmi.numero}")
        fonte_numero = next(b for b in per_numero["lex_unified_chat"]["renderer_blocks"] if b["type"] == "actions")
        assert fonte_numero["items"][0]["kind"] == "download"
        assert client.get(fonte_numero["items"][0]["href"]).data == originale_palmi
        fascicoli.nuovo(palmi.titolo, TipoFascicolo.CIVILE)
        doppio_titolo = verifica_file(f"Visualizza la sentenza del fascicolo «{palmi.titolo}»")
        assert "Più fascicoli visibili" in doppio_titolo["answer"]
        assert not doppio_titolo.get("lex_unified_chat")

        riscontro = next(b for b in blocchi if b.get("title") == "Riscontro sull’intestazione del PDF")
        campi_riscontro = {riga["label"]: riga["value"] for riga in riscontro["fields"]}
        assert campi_riscontro["Ufficio registrato"] == "Tribunale di Palmi"
        assert campi_riscontro["Confronto ufficio"] == "Coincide"
        assert campi_riscontro["Confronto RG"] == "Coincide"
        assert campi_riscontro["SHA-256 del PDF archiviato"] == sha256(originale_palmi).hexdigest()
        scheda_allineamento = next(b for b in blocchi if b.get("title") == "Allineamento del fascicolo con PolisWeb")
        stato_allineamento = {riga["label"]: riga["value"] for riga in scheda_allineamento["fields"]}
        assert stato_allineamento["Riscontro del documento"] == "Da verificare nel catalogo PolisWeb"
        assert stato_allineamento["Consultazione del registro"] == "Eseguibile con «Verifica con PolisWeb»"
        assert stato_allineamento["Confronto con l’originale ministeriale"] == "Confronto dei byte da eseguire"
        storia.extend([
            {"role": "assistant", "content": sentenza["answer"]},
            {"role": "user", "content": "Mi fai una sintesi della sentenza?"},
        ])
        sintesi = chat(storia)
        testo = next(b["text"] for b in sintesi["lex_unified_chat"]["renderer_blocks"] if b["type"] == "document_text")
        assert "accoglie la domanda" in testo
        assert "rigetta la domanda" not in testo
        azione_sintesi = next(
            voce for blocco in blocchi for voce in blocco.get("items", [])
            if isinstance(voce, dict) and voce.get("label") == "Sintetizza questo PDF"
        )
        sintesi_da_pulsante = verifica_file(azione_sintesi["prompt"])
        blocchi_sintesi = sintesi_da_pulsante["lex_unified_chat"]["renderer_blocks"]
        fonte = next(b for b in blocchi_sintesi if b["type"] == "actions")
        pagina_pdf = next(item for item in fonte["items"] if item["label"] == "Apri il PDF a pagina 1")
        assert pagina_pdf["href"] == pdf["href"] + "#page=1"
        assert client.get(pagina_pdf["href"].split("#", 1)[0]).data == originale_palmi

        from urllib.parse import parse_qs, urlsplit

        from web.services import polisweb_fascicolo_sync

        consultazioni = []

        def verifica_per_rg(fascicolo, **_):
            consultazioni.append(fascicolo.id)
            return {"ok": False, "requires_local_signer": True, "message": "Riscontro con smart card."}

        monkeypatch.setattr(polisweb_fascicolo_sync, "verifica_fascicolo_nel_registro", verifica_per_rg)
        for domanda, risposta in (
            ("Verifica il fascicolo RG 23/2026 con PolisWeb", "Indica anche l’ufficio giudiziario"),
            ("Verifica il fascicolo RG 23/2026 presso Tribunale di Roma con PolisWeb", "non è accessibile"),
        ):
            assert risposta in chat([{"role": "user", "content": domanda}])["answer"]
        assert not consultazioni
        for ufficio in ("Tribunale di Palmi", "PALMI"):
            esito = chat([{"role": "user", "content": f"Verifica il fascicolo RG 23/2026 presso {ufficio} con PolisWeb"}])
            assert esito["query_type"] == "verifica_polisweb"
        assert consultazioni == [palmi.id, palmi.id]
        ambigua = chat([{"role": "user", "content": (
            f"Verifica il fascicolo RG 23/2026 documento id {doc_palmi.id} "
            f"con impronta {sha256(originale_palmi).hexdigest()} con PolisWeb"
        )}])
        opzioni = ambigua["lex_unified_chat"]["renderer_blocks"][0]["items"]
        assert len(opzioni) == 2
        scelta_palmi = next(opzione for opzione in opzioni if opzione["label"].startswith("Tribunale di Palmi"))
        assert f"documento id {doc_palmi.id} con impronta {sha256(originale_palmi).hexdigest()}" in scelta_palmi["prompt"]
        scelta_reggio = next(opzione for opzione in opzioni if opzione["label"].startswith("Tribunale di Reggio Calabria"))
        errato = chat([{"role": "user", "content": scelta_reggio["prompt"]}])
        assert "La sentenza indicata non è disponibile nel fascicolo" in errato["answer"]
        impronta_errata = scelta_palmi["prompt"].replace(sha256(originale_palmi).hexdigest(), "0" * 64)
        alterato = chat([{"role": "user", "content": impronta_errata}])
        assert "Il PDF della sentenza è cambiato o non è leggibile" in alterato["answer"]
        assert consultazioni == [palmi.id, palmi.id]
        chat([{"role": "user", "content": scelta_palmi["prompt"]}])
        assert consultazioni == [palmi.id, palmi.id, palmi.id]
        titolo_ambiguo = verifica_file(f"Verifica la sentenza del fascicolo «{palmi.titolo}» con PolisWeb")
        assert "Più fascicoli visibili" in titolo_ambiguo["answer"]
        assert consultazioni == [palmi.id, palmi.id, palmi.id]
        numero_interno = verifica_file(f"Verifica la sentenza del fascicolo numero {palmi.numero} con PolisWeb")
        parametri_numero = parse_qs(urlsplit(numero_interno["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]["href"]).query)
        assert parametri_numero["fascicolo_id"] == [palmi.id]
        assert parametri_numero["id_documento"] == ["DOC-PALMI"]
        assert consultazioni[-1] == palmi.id


        senza_id = chat([{"role": "user", "content": (
            "Mostra la sentenza del cliente Marco Moscato con RG 23/2026 presso Tribunale di Reggio Calabria"
        )}])
        azione_reggio = next(voce for blocco in senza_id["lex_unified_chat"]["renderer_blocks"]
                             if blocco["type"] == "actions" for voce in blocco["items"]
                             if voce["label"] == "Verifica i dati del fascicolo con PolisWeb")
        assert f"documento id {doc_reggio.id} con impronta {sha256(originale_reggio).hexdigest()}" in azione_reggio["prompt"]
        riscontro_reggio = chat([{"role": "user", "content": azione_reggio["prompt"]}])
        stato, opzioni_reggio = riscontro_reggio["lex_unified_chat"]["renderer_blocks"]
        assert any("Identificativo PolisWeb del PDF assente" in valore["value"] for valore in stato["fields"])
        parametri_reggio = parse_qs(urlsplit(opzioni_reggio["items"][0]["href"]).query)
        assert parametri_reggio["fascicolo_id"] == [reggio.id]
        assert "id_documento" not in parametri_reggio
        assert consultazioni[-1] == reggio.id
        assert opzioni_reggio["items"][0]["label"] == "Verifica il fascicolo con smart card"
        prima = list(consultazioni)
        comando = "Verifica la sentenza del cliente Marco Moscato con RG 23/2026"
        incompleta = verifica_file(comando + " con PolisWeb")
        assert "Indica anche l’ufficio giudiziario" in incompleta["answer"]
        conflitto = verifica_file(comando + " o RG 24/2026 presso Tribunale di Palmi con PolisWeb")
        assert "Indica un solo numero di R.G." in conflitto["answer"]
        assert consultazioni == prima
        diretto = verifica_file(comando + " presso Tribunale di Palmi con PolisWeb")
        quadro, _ = diretto["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "SHA-256 del PDF archiviato", "value": sha256(originale_palmi).hexdigest()} in quadro["fields"]
        assert consultazioni == [*prima, palmi.id]
        continuazione = chat([
            {"role": "user", "content": comando + " con PolisWeb"},
            {"role": "assistant", "content": incompleta["answer"]},
            {"role": "user", "content": "Tribunale di Palmi"},
        ])
        assert continuazione["query_type"] == "verifica_polisweb"
        assert consultazioni == [*prima, palmi.id, palmi.id]
        azioni_ufficio = incompleta["lex_unified_chat"]["renderer_blocks"][0]["items"]
        pulsante = next(azione["prompt"] for azione in azioni_ufficio if azione["label"] == "Tribunale di Palmi")
        assert "Verifica la sentenza" in pulsante and pulsante.endswith("con PolisWeb")
        assert verifica_file(pulsante)["query_type"] == "verifica_polisweb"
        assert consultazioni == [*prima, palmi.id, palmi.id, palmi.id]
        assert {"label": "SHA-256 del PDF archiviato", "value": sha256(originale_reggio).hexdigest()} in stato["fields"]

        from web.bootstrap.fascicoli_document_helpers import percorso_documento_lettura

        percorso_reggio = percorso_documento_lettura(fascicoli, reggio.id, doc_reggio.id)
        bytes_archiviati = percorso_reggio.read_bytes()
        richieste_prima = list(consultazioni)
        try:
            percorso_reggio.write_bytes(originale_palmi)
            cambiato = chat([{"role": "user", "content": azione_reggio["prompt"]}])
            assert "Il PDF della sentenza è cambiato" in cambiato["answer"]
            assert consultazioni == richieste_prima
        finally:
            percorso_reggio.write_bytes(bytes_archiviati)


        def fascicolo_remoto(fascicolo, *, auth_mode, documento_portale, cliente):
            assert fascicolo.id == palmi.id
            assert documento_portale == "DOC-PALMI"
            return {
                "ok": True, "occorrenze_documento": 1, "riscontro_documento": "metadati",
                "consultato_il": "2026-03-10T10:00:00+01:00", "numero": 23, "anno": 2026,
                "ufficio": "Tribunale di Palmi", "codice_ufficio": "PALMI", "registro": "SICID",
                "id_fascicolo": "PRATICA-PALMI", "riscontro_cliente": "identificativo",
            }

        azione = next(voce for blocco in blocchi if blocco["type"] == "actions" for voce in blocco["items"]
                      if voce["label"] == "Verifica con PolisWeb")
        monkeypatch.setattr(polisweb_fascicolo_sync, "verifica_fascicolo_nel_registro", lambda *args, **kwargs: {
            "ok": False, "requires_local_signer": True,
            "message": "Il riscontro con il registro richiede la smart card.",
        })
        da_verificare = chat([{"role": "user", "content": azione["prompt"]}])
        stato, opzioni = da_verificare["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "Stato", "value": "Da completare con smart card"} in stato["fields"]
        assert {"label": "Contenuto PDF", "value": "Confronto dei byte non eseguito"} in stato["fields"]
        assert opzioni["items"][0]["label"] == "Verifica con smart card"
        assistita = parse_qs(urlsplit(opzioni["items"][0]["href"]).query)
        assert assistita["impronta_documento_archiviato"] == [sha256(originale_palmi).hexdigest()]
        assert not any("originale ministeriale" in voce["label"] for voce in opzioni["items"])
        monkeypatch.setattr(polisweb_fascicolo_sync, "verifica_fascicolo_nel_registro", fascicolo_remoto)
        esito_pst = chat([{"role": "user", "content": azione["prompt"]}])
        scheda_pst, azioni_pst = esito_pst["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "Contenuto PDF", "value": "Confronto dei byte non eseguito"} in scheda_pst["fields"]
        confronto = azioni_pst["items"][0]
        assert confronto["label"] == "Confronta il PDF archiviato con l’originale ministeriale"
        parametri = parse_qs(urlsplit(confronto["href"]).query)
        assert parametri["id_documento"] == ["DOC-PALMI"]
        assert parametri["id_documento_archiviato"] == [doc_palmi.id]
        assert parametri["impronta_documento_archiviato"] == [sha256(originale_palmi).hexdigest()]

        def deposito_remoto_discordante(*args, **kwargs):
            return {
                **fascicolo_remoto(*args, **kwargs),
                "riscontro_documento": "deposito_discordante",
                "sub_procedimento": "2",
            }

        monkeypatch.setattr(polisweb_fascicolo_sync, "verifica_fascicolo_nel_registro", deposito_remoto_discordante)
        difforme = chat([{"role": "user", "content": azione["prompt"]}])
        assert "Il documento presenta dati discordanti e il PDF non è stato confrontato." in difforme["answer"]
        scheda_difforme, azioni_difformi = difforme["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "Subprocedimento", "value": "2"} in scheda_difforme["fields"]
        assert not any("originale ministeriale" in voce["label"] for voce in azioni_difformi["items"])
        monkeypatch.setattr(polisweb_fascicolo_sync, "verifica_fascicolo_nel_registro", fascicolo_remoto)

        richiesta_pst = {
            "verifica_fascicolo_id": palmi.id, "verifica_documento_archiviato": doc_palmi.id,
            "verifica_impronta_documento": sha256(originale_palmi).hexdigest(),
            "target_document": {"idDocumento": "DOC-PALMI"},
            "selection": {"payload": {
                "numero": "23", "anno": "2026", "nome_ufficio": "Tribunale di Palmi",
                "codice_ufficio": palmi.codice_ufficio_portale, "registro_portale": "SICID",
            }},
        }
        voce_catalogo = {"id_documento": "DOC-PALMI", "numero_fascicolo": "23", "anno_fascicolo": "2026"}

        def anteprima_pst(voci):
            risposta = client.post("/api/portali/pst/acquisizione/preview", json={**richiesta_pst, "documenti": voci})
            return risposta.get_json()["preview"]["riscontro_pst"]

        duplicata = anteprima_pst([voce_catalogo, voce_catalogo])
        assert len(duplicata["documenti"]) == 2 and "download_archivio" not in duplicata
        discordante_pst = anteprima_pst([{**voce_catalogo, "sub_procedimento": "99"}])
        assert discordante_pst["metadati_documento_discordanti"] and "download_archivio" not in discordante_pst
        fascicoli.sincronizza_deposito_portale(
            palmi.id, fonte="PolisWeb / PST", id_deposito_esterno="B-PALMI",
            documenti_portale=[{**voce_catalogo, "nome": "Sentenza Palmi.pdf", "data_deposito": "2026-12-01"}],
        )
        deposito_discordante = anteprima_pst([{**voce_catalogo, "id_deposito": "B-ERRATA"}])
        assert deposito_discordante["deposito_documento_discordante"]
        assert "download_archivio" not in deposito_discordante and "confronta_p7m" not in deposito_discordante
        verificata = anteprima_pst([voce_catalogo])
        assert verificata["procedimento"] == {
            "numero": "23", "anno": "2026", "ufficio": "Tribunale di Palmi",
            "codice_ufficio": palmi.codice_ufficio_portale, "registro": "SICID", "sub_procedimento": "",
        }
        altro_ufficio = {**richiesta_pst["selection"]["payload"], "nome_ufficio": "Tribunale di Reggio Calabria"}
        non_riscontrato = client.post("/api/portali/pst/acquisizione/preview", json={
            **richiesta_pst, "selection": {"payload": altro_ufficio}, "documenti": [voce_catalogo],
        }).get_json()["preview"]["riscontro_pst"]
        assert non_riscontrato == {}
        assert client.get(verificata["download_archivio"]).data == originale_palmi

        from tests.buste_firma_fixtures import busta_p7m

        assert "confronta_p7m" not in duplicata and "confronta_p7m" not in discordante_pst
        url_p7m = verificata["confronta_p7m"]
        stesso = client.post(url_p7m, data=busta_p7m(originale_palmi), content_type="application/pkcs7-mime")
        assert stesso.get_json() == {"ok": True, "identici": True, "firma_busta": "assente"}
        from tests.test_pec_allegati_firmati import _busta_cades

        firmato = client.post(url_p7m, data=_busta_cades(originale_palmi), content_type="application/pkcs7-mime")
        assert firmato.get_json() == {"ok": True, "identici": True, "firma_busta": "integrita_verificata"}
        diverso = client.post(url_p7m, data=busta_p7m(originale_palmi + b"%altra versione"),
                              content_type="application/pkcs7-mime")
        assert diverso.get_json() == {"ok": True, "identici": False, "firma_busta": "assente"}
        invalida = client.post(url_p7m, data=originale_palmi, content_type="application/pkcs7-mime")
        assert invalida.status_code == 422

        domanda_base = "Mostra la sentenza del cliente Marco Moscato con RG 23/2026 ufficio Tribunale di Palmi"
        pagina = chat([
            {"role": "user", "content": domanda_base},
            {"role": "user", "content": "Fammi una sintesi"},
            {"role": "user", "content": "Apri pagina 2 della sentenza"},
        ])
        [anteprima_pdf] = [riga for riga in pagina["lex_unified_chat"]["renderer_blocks"] if riga["type"] == "sentenza_pdf"]
        assert anteprima_pdf["href"] == (
            f"/fascicoli/{palmi.id}/documenti/{doc_palmi.id}/visualizza"
            f"?impronta={sha256(originale_palmi).hexdigest()}#page=2"
        )
        pagina_precedente = chat([
            {"role": "user", "content": domanda_base},
            {"role": "user", "content": "Fammi una sintesi"},
            {"role": "user", "content": "Apri pagina 2 della sentenza"},
            {"role": "user", "content": "Apri pagina 1 della sentenza"},
        ])
        [anteprima_precedente] = [riga for riga in pagina_precedente["lex_unified_chat"]["renderer_blocks"]
                                 if riga["type"] == "sentenza_pdf"]
        assert anteprima_precedente["href"] == anteprima_pdf["href"].removesuffix("#page=2") + "#page=1"

        navigazione = [
            {"role": "user", "content": domanda_base},
            {"role": "user", "content": "Apri pagina 1 della sentenza"},
            {"role": "user", "content": "Apri pagina 2 della sentenza"},
        ]
        sintesi_dopo_pagina = chat([*navigazione, {"role": "user", "content": "Fammi una sintesi"}])
        assert sintesi_dopo_pagina["riferimento_sentenza"] == pagina["riferimento_sentenza"]
        testo_dopo_pagina = next(
            blocco["text"] for blocco in sintesi_dopo_pagina["lex_unified_chat"]["renderer_blocks"]
            if blocco["type"] == "document_text"
        )
        assert "accoglie la domanda" in testo_dopo_pagina
        assert "rigetta la domanda" not in testo_dopo_pagina
        download_dopo_pagina = chat([*navigazione, {"role": "user", "content": "Scaricala"}])
        assert download_dopo_pagina["riferimento_sentenza"] == pagina["riferimento_sentenza"]
        azione_download = next(
            azione for blocco in download_dopo_pagina["lex_unified_chat"]["renderer_blocks"]
            for azione in blocco.get("items", []) if azione["label"] == "Scarica la sentenza originale"
        )
        assert client.get(azione_download["href"]).data == originale_palmi

        dopo_altra_domanda = chat([
            navigazione[0],
            {"role": "user", "content": "Mostra il menu completo"},
            navigazione[-1],
            {"role": "user", "content": "Fammi una sintesi"},
        ])
        assert "Indica la sentenza" in dopo_altra_domanda["answer"]
        assert not dopo_altra_domanda.get("riferimento_sentenza")
        fuori = chat([{"role": "user", "content": (
            f"Apri pagina 99 della sentenza id {doc_palmi.id} del fascicolo id {palmi.id}"
        )}])
        assert "Indica una pagina da 1 a" in fuori["answer"]
        assert all(riga["type"] != "sentenza_pdf" for riga in fuori["lex_unified_chat"]["renderer_blocks"])

        memoria = pagina["riferimento_sentenza"]
        domanda_download = "Scarica la sentenza del cliente Marco Moscato con RG 23/2026"
        selezione_ufficio = verifica_file(domanda_download)
        [uffici] = selezione_ufficio["lex_unified_chat"]["renderer_blocks"]
        pulsante_palmi = next(item for item in uffici["items"] if item["label"] == "Tribunale di Palmi")
        assert pulsante_palmi["prompt"].startswith("Scarica la sentenza")
        da_pulsante = verifica_file(pulsante_palmi["prompt"])
        da_ufficio = chat([
            {"role": "user", "content": domanda_download},
            {"role": "assistant", "content": selezione_ufficio["answer"]},
            {"role": "user", "content": "Tribunale di Palmi"},
        ])
        for esito in (da_pulsante, da_ufficio):
            assert esito["riferimento_sentenza"] == memoria
            blocchi_download = esito["lex_unified_chat"]["renderer_blocks"]
            assert all(blocco["type"] != "sentenza_pdf" for blocco in blocchi_download)
            fonte_download = next(blocco for blocco in blocchi_download if blocco["type"] == "actions")
            assert fonte_download["items"][0]["label"] == "Scarica la sentenza originale"

        scaricata = client.post("/api/assistente/context", json={
            "question": "Scaricala", "riferimento_sentenza": memoria,
        }).get_json()
        assert scaricata["riferimento_sentenza"] == memoria
        azioni_download = next(blocco["items"] for blocco in scaricata["lex_unified_chat"]["renderer_blocks"]
                               if blocco["type"] == "actions")
        assert azioni_download[0]["label"] == "Scarica la sentenza originale"
        assert client.get(azioni_download[0]["href"]).data == originale_palmi
        assert all(blocco["type"] != "sentenza_pdf" for blocco in scaricata["lex_unified_chat"]["renderer_blocks"])

        domanda_riscontro = "Verificala con l’ufficio giudiziario"
        risposta_riscontro = client.post("/api/assistente/context", json={
            "question": domanda_riscontro, "riferimento_sentenza": memoria,
        }).get_json()
        assert risposta_riscontro["question"] == domanda_riscontro
        assert risposta_riscontro["query_type"] == "verifica_polisweb"
        azione_riscontro = risposta_riscontro["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]
        assert azione_riscontro["href"] == confronto["href"]
        senza_memoria = client.post("/api/assistente/context", json={"question": domanda_riscontro}).get_json()
        assert "indicando cliente, R.G. e ufficio giudiziario" in senza_memoria["answer"]
        for domanda, titolo in (("Fammi una sintesi", "Sintesi per estratti"),
                                ("Mostra il dispositivo della sentenza", "Dispositivo")):
            seguito = client.post("/api/assistente/context", json={
                "question": domanda, "riferimento_sentenza": memoria,
            }).get_json()
            assert seguito["riferimento_sentenza"] == memoria
            assert any(riga.get("title") == titolo for riga in seguito["lex_unified_chat"]["renderer_blocks"])
        percorso_pdf = fascicoli.percorso_documento(palmi.id, doc_palmi.id)
        percorso_pdf.write_bytes(originale_reggio)
        for operazione in ("Mostra", "Sintetizza", "Scarica"):
            conflitto = chat([{"role": "user", "content": (
                f"{operazione} la sentenza del cliente Marco Moscato con RG 23/2026 ufficio Tribunale di Palmi"
            )}])
            assert "intestazione del PDF è in conflitto con il fascicolo" in conflitto["answer"]
            assert "Ufficio giudiziario discordante" in conflitto["answer"]
            blocchi_conflitto = conflitto.get("lex_unified_chat", {}).get("renderer_blocks", [])
            assert not any(b["type"] in {"sentenza_pdf", "document_text", "actions"} for b in blocchi_conflitto)
        percorso_pdf.write_bytes(originale_palmi + b"\n% nuova versione di prova\n")
        assert client.get(verificata["download_archivio"]).status_code == 409
        assert client.head(verificata["download_archivio"]).status_code == 409
        riscontro_obsoleto = client.post("/api/assistente/context", json={
            "question": domanda_riscontro, "riferimento_sentenza": memoria,
        }).get_json()
        assert "Il PDF della sentenza è cambiato" in riscontro_obsoleto["answer"]
        assert not riscontro_obsoleto.get("lex_unified_chat")
        for domanda in ("Apri pagina 2 della sentenza", "Fammi una sintesi", "Mostra il dispositivo della sentenza", "Scaricala"):
            obsoleta = client.post("/api/assistente/context", json={
                "question": domanda, "riferimento_sentenza": memoria,
            }).get_json()
            assert "La sentenza è cambiata" in obsoleta["answer"]
            assert not obsoleta.get("lex_unified_chat")

        from web.services.document_tools import DocumentToolError

        terza, doc_terza, originale_terza = archivia_sentenza(
            "Vibo Valentia", "dichiara inammissibile il ricorso", pagina_senza_testo=True,
        )

        def ocr_non_disponibile(*args, **kwargs):
            raise DocumentToolError("Motore OCR non disponibile")

        with monkeypatch.context() as ocr_assente:
            ocr_assente.setattr("web.services.document_ocr_documento.recognize_page", ocr_non_disponibile)
            domanda = (
                "Sintetizza la sentenza RG n° 23/2026 presso il Tribunale di Vibo Valentia "
                "per il cliente Marco Moscato"
            )
            parziale = verifica_file(domanda)
            documento = verifica_file(f"Sintetizza il documento ID {doc_terza.id} nel fascicolo ID {terza.id}")
        assert "lettura testuale è parziale" in documento["answer"]
        testo_documento, fonte_documento = documento["lex_unified_chat"]["renderer_blocks"]
        assert "Pagina 3" in testo_documento["text"] and "dichiara inammissibile il ricorso" in testo_documento["text"]
        assert "Pagine senza testo estratto. 2." in testo_documento["items"]
        assert client.get(fonte_documento["items"][0]["href"]).data == originale_terza
        assert "lettura testuale è parziale" in parziale["answer"]
        estratto, *_, fonti = parziale["lex_unified_chat"]["renderer_blocks"]
        assert "2 pagine lette su 3" in estratto["subtitle"]
        assert "dichiara inammissibile il ricorso" in estratto["text"]
        assert "Pagine senza testo estratto: 2" in estratto["items"]
        pagina_decisione = next(azione["href"] for azione in fonti["items"] if azione["label"] == "Apri il PDF a pagina 3")
        assert terza.id in pagina_decisione and doc_terza.id in pagina_decisione
        assert client.get(pagina_decisione.split("#", 1)[0]).data == originale_terza

        percorso_pdf.write_bytes(originale_palmi)
        copie = {doc_palmi.id: "DOC-PALMI"}
        for indice in range(6):
            identificativo = f"DOC-COLLAUDO-{indice}"
            copia = fascicoli.aggiungi_documento(
                palmi.id, f"Sentenza collaudo {indice}.pdf", TipoDocumento.SENTENZA, originale_palmi,
                id_documento_portale=identificativo,
            )
            copie[copia.id] = identificativo
        monkeypatch.setattr(polisweb_fascicolo_sync, "verifica_fascicolo_nel_registro", verifica_per_rg)
        elenco = verifica_file(f"Verifica la sentenza del fascicolo numero {palmi.numero} con PolisWeb")
        assert "Pagina 1 di 2" in elenco["answer"]
        avanti = next(azione["prompt"] for blocco in elenco["lex_unified_chat"]["renderer_blocks"]
                      for azione in blocco.get("items", []) if azione.get("label") == "Pagina successiva")
        assert avanti.endswith("pagina 2 con PolisWeb")
        seconda = verifica_file(avanti)
        assert "Pagina 2 di 2" in seconda["answer"]
        scheda = next(b for b in seconda["lex_unified_chat"]["renderer_blocks"] if b["type"] == "client_card")
        scelto = next(campo["value"] for campo in scheda["fields"] if campo["label"] == "ID documento")
        azione = next(voce for voce in scheda["actions"] if voce["label"] == "Verifica con PolisWeb")
        assert scelto in azione["prompt"]
        verifica_scelta = verifica_file(azione["prompt"])
        query = parse_qs(urlsplit(verifica_scelta["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]["href"]).query)
        assert query["fascicolo_id"] == [palmi.id] and query["id_documento"] == [copie[scelto]]




def test_assistente_legge_le_viste_di_amministrazione(tmp_path: Path):
    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    base = "/api/v1/ui/amministrazione"
    with app.test_client() as client:
        _login(client, studio, admin)
        views = (
            ("Mostra il riepilogo di amministrazione", "", "Amministrazione"),
            ("Mostra la prontezza del prodotto", "/prontezza-prodotto", "Prontezza prodotto"),
            ("Verifica la consistenza dei dati dello studio", "/consistenza-dati", "Coerenza dati"),
        )
        for question, suffix, title in views:
            native = client.get(base + suffix)
            assert native.status_code == 200
            assert native.get_json()["ok"], native.get_json()
            response = client.post("/api/assistente/context", json={"question": question})
            assert response.status_code == 200
            chat = response.get_json()["lex_unified_chat"]
            assert chat["engine"] == title
            blocks = chat["renderer_blocks"]
            assert blocks[0]["fields"]
            if not suffix:
                assert blocks[0]["fields"][0]["value"] == str(native.get_json()["metrics"][0]["value"])
                sezioni = [s for s in native.get_json()["sections"] if s["kind"] in {"roles", "security"}]
                assert blocks[1:-1] == [
                    {"type": "client_card", "title": sezione["title"], "fields": [
                        {"label": voce["label"], "value": str(voce["value"])} for voce in sezione["items"]
                    ]}
                    for sezione in sezioni
                ]
            elif suffix == "/prontezza-prodotto":
                assert blocks[0]["fields"][0]["value"] == str(native.get_json()["summary"]["total"])
            else:
                assert blocks[0]["title"] == native.get_json()["domains"][0]["label"]
                assert blocks[0]["fields"][0]["value"] == str(native.get_json()["domains"][0]["records"])

        amministrazione = client.get(base).get_json()
        risposta_moduli = client.post("/api/assistente/context", json={
            "question": "Elenca i moduli di amministrazione protetti",
        }).get_json()
        scheda_moduli, azioni_moduli, _link = risposta_moduli["lex_unified_chat"]["renderer_blocks"]
        assert scheda_moduli["title"] == "Aree protette"
        assert azioni_moduli["items"] == [
            {"label": modulo["label"], "href": modulo["href"]}
            for modulo in amministrazione["legacy_routes"]
        ]
        categoria = next(sezione for sezione in amministrazione["sections"] if sezione["kind"] == "permissions")
        risposta_permessi = client.post("/api/assistente/context", json={
            "question": f'Mostra i permessi della categoria "{categoria["title"]}"',
        }).get_json()
        scheda_permessi = risposta_permessi["lex_unified_chat"]["renderer_blocks"][0]
        assert scheda_permessi["title"] == categoria["title"]
        assert scheda_permessi["fields"] == [
            {"label": riga["label"], "value": f"{riga['id']} · {riga['value']} ruoli predefiniti"}
            for riga in categoria["items"]
        ]

        consistenza = client.get(base + "/consistenza-dati").get_json()
        area = next(riga for riga in consistenza["domains"] if riga["id"] == "identita")
        risposta_area = client.post("/api/assistente/context", json={
            "question": 'Controlla la coerenza dei dati per "Identità e audit"',
        }).get_json()
        scheda_area = risposta_area["lex_unified_chat"]["renderer_blocks"][0]
        assert scheda_area["title"] == area["label"]
        campi_area = {riga["label"]: riga["value"] for riga in scheda_area["fields"]}
        assert campi_area["Origine"] == consistenza["sourceOfTruth"]
        for tabella in area["tables"]:
            assert campi_area[tabella["table"]] == str(tabella["count"])

        registro = client.get(base + "/prontezza-prodotto").get_json()
        funzione = registro["capabilities"][0]
        dettaglio = client.post("/api/assistente/context", json={
            "question": f'Mostra la prontezza della funzione "{funzione["id"]}"',
        }).get_json()
        scheda, *prove, _link = dettaglio["lex_unified_chat"]["renderer_blocks"]
        assert scheda["title"] == funzione["module"]
        campi = {riga["label"]: riga["value"] for riga in scheda["fields"]}
        assert campi["Stato"] == funzione["statusLabel"]
        assert campi["Prossimo passo"] == funzione["nextAction"]
        assert [prova["title"] for prova in prove] == [prova["label"] for prova in funzione["evidence"]]


def test_assistente_filtra_e_pagina_eventi_di_coerenza_dati(tmp_path: Path):
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    timestamp = "2026-01-01T10:00:00Z"
    with StudioDB.get(paths["STUDIO_DB"]).conn as conn:
        for i in range(53):
            evento = f"collaudo-{i:02d}"
            stato = "FAILED" if i < 52 else "PENDING"
            conn.execute(
                "INSERT INTO transactional_outbox "
                "(id, tenant_id, aggregate_type, aggregate_id, aggregate_version, event_type, "
                "idempotency_key, actor_id, correlation_id, payload_json, status, available_at, created_at) "
                "VALUES (?, ?, 'fascicolo', ?, 1, 'fascicolo.verifica', ?, ?, ?, ?, ?, ?, ?)",
                (evento, studio.slug, evento, evento, "attore-riservato", evento,
                 '{"segreto":"payload-riservato"}', stato, timestamp, timestamp),
            )

    with app.test_client() as client:
        _login(client, studio, admin)
        native = client.get(
            "/api/v1/ui/amministrazione/consistenza-dati",
            query_string={"stato_eventi": "FAILED", "q_eventi": "collaudo-", "pagina_eventi": 2},
        ).get_json()["events"]
        assert native["total"] == 52
        response = client.post("/api/assistente/context", json={
            "question": 'Elenca gli eventi di coerenza dati falliti cerca "collaudo-" pagina 2',
        })

    assert response.status_code == 200
    raw = response.get_data(as_text=True)
    assert "payload-riservato" not in raw
    assert "attore-riservato" not in raw
    blocks = response.get_json()["lex_unified_chat"]["renderer_blocks"]
    summary = {field["label"]: field["value"] for field in blocks[0]["fields"]}
    assert summary == {"Eventi trovati": "52", "Pagina": "2", "Stato": "FAILED", "Ricerca": "collaudo-"}
    assert [block["fields"][0]["value"] for block in blocks[1:-1]] == [row["id"] for row in native["records"]]


def test_assistente_legge_programmazione_backup_dello_studio(tmp_path: Path):
    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    with app.test_client() as client:
        _login(client, studio, admin)
        native = client.get("/api/v1/ui/backup")
        assert native.status_code == 200
        assert native.get_json()["ok"]
        stato = native.get_json()["status"]
        response = client.post("/api/assistente/context", json={
            "question": "Mostra la programmazione dei backup automatici",
        })

    assert response.status_code == 200
    pianificazione, componenti, _link = response.get_json()["lex_unified_chat"]["renderer_blocks"]
    campi = {riga["label"]: riga["value"] for riga in pianificazione["fields"]}
    assert campi["Backup automatico"] == ("Attivo" if stato["automaticEnabled"] else "Disattivato")
    assert campi["Massimo copie"] == str(stato["maxBackups"])
    assert [riga["label"] for riga in componenti["fields"]] == [
        voce["label"] for voce in stato["configuredComponents"]
    ]


def test_assistente_abilita_e_imposta_orario_backup_in_una_conferma(tmp_path: Path, monkeypatch, request):
    from datetime import datetime
    from threading import Event

    from apscheduler.events import EVENT_JOB_ERROR, EVENT_JOB_EXECUTED
    from pct.scheduler_worker import start_scheduler_worker
    from pct.daily_plan.clock import ROME_TZ
    from pct.scheduler_backup_studi import esegui_backup_studi
    from tests.test_legal_updates_pipeline import _seed_platform_superadmin

    app, studio, admin = _seed_studio_con_moscato(tmp_path, multi_tenant=True)
    altro_studio, altro_admin = _seed_tenant_admin(
        app, studio_nome="Secondo studio collaudo", studio_slug="secondo-studio-collaudo",
    )
    username_piattaforma, password_piattaforma = _seed_platform_superadmin(app)
    richiesta_cronologia = {"question": "Mostra la cronologia delle pianificazioni id backup_pianificato_studi"}
    assert app.config["MULTI_TENANT"]
    app.config.update(BACKUP_ORA="03:10", WA_REMINDER_ORA="20:05", IUSENTRA_DISABLE_BACKUP_JOBS="0")
    monkeypatch.delenv("PCT_DISABLE_SCHEDULER", raising=False)
    monkeypatch.delenv("PCT_SCHEDULER_RUNNING", raising=False)
    monkeypatch.setenv("IUSENTRA_DISABLE_BACKUP_JOBS", "0")
    monkeypatch.setattr(
        "web.services.archivio_letture_runtime.riprendi_eventi_lettura",
        lambda app: {"tenant": 1, "trovati": 0, "avviati": 0},
    )
    worker = start_scheduler_worker({
        **_cfg_web(tmp_path), "MULTI_TENANT": True, "IUSENTRA_DISABLE_BACKUP_JOBS": "0",
    })
    scheduler = worker.config["PCT_SCHEDULER"]
    request.addfinalizer(lambda: scheduler.shutdown(wait=True))
    job = scheduler.get_job("backup_pianificato_studi")
    assert str(job.trigger.timezone) == "Europe/Rome"
    assert worker is not app

    with app.test_client() as altro_client:
        _login(altro_client, altro_studio, altro_admin)
        iniziale_altro = altro_client.get("/api/v1/ui/impostazioni").get_json()["scheduler"]
        scheduler_altro = {**iniziale_altro, "backup_abilitato": False, "backup_ora": "05:47"}
        modifica = altro_client.post("/api/v1/ui/impostazioni/scheduler", json=scheduler_altro)
        assert modifica.status_code == 200
        assert altro_client.get("/api/v1/ui/backup").get_json()["backups"] == []

    with app.test_client() as client:
        _login(client, studio, admin)
        url = "/api/v1/ui/impostazioni"
        iniziale = client.get(url).get_json()["scheduler"]
        proposta = client.post("/api/assistente/context", json={
            "question": "Abilita il backup automatico alle 05:47",
        }).get_json()
        scheda = proposta["lex_unified_chat"]["renderer_blocks"][0]
        assert {"label": "Nuovo valore", "value": "Attiva · 05:47"} in scheda["fields"]
        assert client.get(url).get_json()["scheduler"] == iniziale
        conferma = {"question": scheda["actions"][0]["prompt"]}
        esito = client.post("/api/assistente/context", json=conferma).get_json()
        assert "Preferenza salvata" in esito["answer"]
        nuovo = client.get(url).get_json()["scheduler"]
        assert nuovo == {**iniziale, "backup_abilitato": True, "backup_ora": "05:47"}
        assert app.config["BACKUP_ORA"] == "03:10"
        assert app.config["WA_REMINDER_ORA"] == "20:05"
        ripetizione = client.post("/api/assistente/context", json=conferma).get_json()
        assert "non è più valida" in ripetizione["answer"]

        adesso = datetime(2026, 12, 3, 5, 47, tzinfo=ROME_TZ)
        anticipato = esegui_backup_studi(worker, adesso=adesso.replace(minute=46))
        assert anticipato["backups"] == {}
        completato = Event()
        risultati = []

        def registra(evento):
            if evento.job_id == job.id:
                risultati.append(evento)
                completato.set()

        scheduler.add_listener(registra, EVENT_JOB_EXECUTED | EVENT_JOB_ERROR)
        job.modify(kwargs={"adesso": adesso}, next_run_time=datetime.now(ROME_TZ))
        assert completato.wait(15), "Il worker non ha completato il backup di collaudo"
        assert risultati[0].exception is None
        esecuzione = risultati[0].retval
        assert esecuzione["ok"], esecuzione
        assert set(esecuzione["backups"]) == {studio.slug}
        from pct.scheduler_registry import scheduler_registry_repository

        repo = scheduler_registry_repository(worker.config)
        run, = repo.list_recent_runs(10, job_id=job.id)
        assert run["status"] == "completed"
        negato = client.post("/api/assistente/context", json=richiesta_cronologia).get_json()
        assert "amministratore di piattaforma" in negato["answer"]
        assert run["run_id"] not in str(negato)
        assert esegui_backup_studi(worker, adesso=adesso)["backups"] == {}
        copie = client.get("/api/v1/ui/backup").get_json()["backups"]
        assert [copia["id"] for copia in copie] == [esecuzione["backups"][studio.slug]]
        esito_lex = client.post("/api/assistente/context", json={
            "question": "Mostra l’ultimo backup automatico dello studio",
        }).get_json()
        assert "Completato" in esito_lex["answer"]
        scheda_esito = esito_lex["lex_unified_chat"]["renderer_blocks"][0]
        assert {"label": "Giorno pianificato", "value": "2026-12-03"} in scheda_esito["fields"]


    with app.test_client() as altro_client:
        _login(altro_client, altro_studio, altro_admin)
        assert altro_client.get("/api/v1/ui/impostazioni").get_json()["scheduler"] == scheduler_altro
        assert altro_client.get("/api/v1/ui/backup").get_json()["backups"] == []


    with app.test_client() as piattaforma:
        login = piattaforma.post("/login", data={
            "username": username_piattaforma, "password": password_piattaforma,
        })
        assert login.status_code == 302
        risposta = piattaforma.post("/api/assistente/context", json=richiesta_cronologia)
        assert risposta.status_code == 200
        scheda = risposta.get_json()["lex_unified_chat"]["renderer_blocks"][0]
        assert scheda["title"] == "Backup automatici degli studi"
        assert {"label": "ID esecuzione", "value": run["run_id"]} in scheda["fields"]


def test_assistente_legge_proposte_scadenze_pdf_del_fascicolo(tmp_path: Path):
    import time

    from pct.fascicoli import GestioneFascicoli, TipoDocumento, TipoFascicolo
    from pct.tenant import GestioneTenant
    from tests.test_pdf_deadline_import import _pdf_with_deadline_and_link

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    fascicoli = GestioneFascicoli(
        db_path=paths["FASCICOLI_DB"], documents_dir=paths["FASCICOLI_DOCS"], studio_db=StudioDB.get(paths["STUDIO_DB"]),
    )
    fascicolo = fascicoli.nuovo("Prova scadenze Lex", TipoFascicolo.CIVILE)
    originale = _pdf_with_deadline_and_link()
    fascicoli.aggiungi_documento(fascicolo.id, "ordinanza.pdf", TipoDocumento.ORDINANZA, originale)
    domanda = {"question": f"Mostra le scadenze dai PDF del fascicolo id {fascicolo.id}"}

    with app.test_client() as client:
        _login(client, studio, admin)
        prima = client.post("/api/assistente/context", json=domanda).get_json()
        assert prima["lex_unified_chat"]["engine"] == "Scadenze dai PDF"
        fine = time.monotonic() + 15
        while True:
            vista = client.get("/api/v1/ui/scadenziario/pdf-scadenze/anteprima",
                               query_string={"fascicoloId": fascicolo.id}).get_json()
            if not vista["summary"]["pending"] or time.monotonic() >= fine:
                break
            time.sleep(0.1)
        assert not vista["summary"]["pending"]
        assert {voce["due_date"] for voce in vista["candidates"]} == {"2026-06-10", "2026-06-20"}
        lex = client.post("/api/assistente/context", json=domanda).get_json()
        vista_studio = client.post("/api/assistente/context", json={
            "question": "Mostra le scadenze dai PDF dello studio",
        }).get_json()
        riepilogo_studio, *proposte_studio = vista_studio["lex_unified_chat"]["renderer_blocks"]
        assert riepilogo_studio["title"] == "Fascicoli visibili dello studio"
        assert len(proposte_studio) == len(vista["candidates"])
        scheda = lex["lex_unified_chat"]["renderer_blocks"][1]
        fonte = next(azione["href"] for azione in scheda["actions"] if azione["label"] == "Apri PDF di origine")
        nativa = vista["candidates"][0]
        assert fonte == f"{nativa['document_href']}#page={nativa['page']}"
        documento = client.get(fonte.partition("#")[0])
        assert documento.status_code == 200
        assert documento.mimetype == "application/pdf"
        assert documento.data == originale
        selezione = client.post("/api/assistente/context", json={"question": scheda["actions"][0]["prompt"]}).get_json()
        conferma = {"question": selezione["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]["prompt"]}
        prima_importazione = client.get("/api/v1/ui/scadenziario/pdf-scadenze/anteprima",
                                       query_string={"fascicoloId": fascicolo.id}).get_json()
        assert not any(voce["duplicate"] for voce in prima_importazione["candidates"])
        salvata = client.post("/api/assistente/context", json=conferma).get_json()
        assert {"label": "Create", "value": "1"} in salvata["lex_unified_chat"]["renderer_blocks"][0]["fields"]
        dopo = client.get("/api/v1/ui/scadenziario/pdf-scadenze/anteprima",
                          query_string={"fascicoloId": fascicolo.id}).get_json()
        assert sum(voce["duplicate"] for voce in dopo["candidates"]) == 1
        ripetuta = client.post("/api/assistente/context", json=conferma).get_json()
        assert "non è più valida" in ripetuta["answer"]

        seleziona_pagina = lex["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]
        multipla = client.post("/api/assistente/context", json={"question": seleziona_pagina}).get_json()
        schede_multiple = multipla["lex_unified_chat"]["renderer_blocks"]
        assert len(schede_multiple) == 3
        comando_multiplo = schede_multiple[-1]["items"][0]["prompt"]
        salvata_multipla = client.post("/api/assistente/context", json={"question": comando_multiplo}).get_json()
        assert {"label": "Create", "value": "1"} in salvata_multipla["lex_unified_chat"]["renderer_blocks"][0]["fields"]
        finale = client.get("/api/v1/ui/scadenziario/pdf-scadenze/anteprima",
                           query_string={"fascicoloId": fascicolo.id}).get_json()
        assert all(voce["duplicate"] for voce in finale["candidates"])

    riepilogo, *schede = lex["lex_unified_chat"]["renderer_blocks"]
    assert riepilogo["title"] == fascicolo.titolo
    assert {campo["value"] for scheda in schede for campo in scheda["fields"] if campo["label"] == "ID proposta"} == {
        voce["id"] for voce in vista["candidates"]
    }


def test_assistente_consulta_catalogo_modelli_termini(tmp_path: Path):
    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    with app.test_client() as client:
        _login(client, studio, admin)
        native = client.get("/api/v1/ui/scadenziario/termini/templates").get_json()["templates"]
        assert native
        lista = client.post("/api/assistente/context", json={"question": "Elenca i modelli dei termini processuali"})
        assert lista.status_code == 200
        riepilogo, prima, *_altre = lista.get_json()["lex_unified_chat"]["renderer_blocks"]
        assert riepilogo["fields"][0]["value"] == str(len(native))
        modello = native[0]
        assert prima["title"] == (modello.get("displayName") or modello["name"])
        risposta = client.post("/api/assistente/context", json={"question": prima["actions"][0]["prompt"]}).get_json()
        dettaglio = risposta["lex_unified_chat"]["renderer_blocks"][0]
        campi = {riga["label"]: riga["value"] for riga in dettaglio["fields"]}
        assert campi["Codice"] == modello["code"]
        assert campi["Valore"] == str(modello["base_value"])
        assert campi["Sospensione feriale"] == modello["ferial_suspension_policy"]


def test_assistente_calcola_con_modello_nativo_termini(tmp_path: Path):
    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    with app.test_client() as client:
        _login(client, studio, admin)
        native = client.post("/api/v1/ui/scadenziario/termini/calculate", json={
            "template_code": "CIV_APPELLO_BREVE", "input_date": "2026-07-31",
        }).get_json()["result"]
        risposta = client.post("/api/assistente/context", json={
            "question": "Calcola il termine con il modello CIV_APPELLO_BREVE dal 31/07/2026",
        }).get_json()
        scheda = risposta["lex_unified_chat"]["renderer_blocks"][0]
        campi = {riga["label"]: riga["value"] for riga in scheda["fields"]}
        assert campi["Termine calcolato"] == native["deadline"]
        assert campi["Regole applicate"] == ", ".join(native["rulesApplied"])
        assert campi["ID calcolo nello storico"] != native["audit"]["id"]
        storico = client.post("/api/assistente/context", json={
            "question": "Mostra lo storico dei calcoli dei termini processuali",
        }).get_json()
        ultime = storico["lex_unified_chat"]["renderer_blocks"]
        assert [riga["fields"][0]["value"] for riga in ultime] == [
            campi["ID calcolo nello storico"], native["audit"]["id"],
        ]
        dettaglio = client.post("/api/assistente/context", json={
            "question": ultime[0]["actions"][0]["prompt"],
        }).get_json()["lex_unified_chat"]["renderer_blocks"][0]
        assert {"label": "Termine registrato", "value": native["deadline"]} in dettaglio["fields"]
        assert {"label": "Regole applicate", "value": campi["Regole applicate"]} in dettaglio["fields"]
        id_lex = campi["ID calcolo nello storico"]
        prompt = next(azione["prompt"] for azione in dettaglio["actions"] if azione["label"] == "Mostra i passaggi")
        spiegazione = client.post("/api/assistente/context", json={"question": prompt}).get_json()
        riepilogo, *passaggi = spiegazione["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "ID calcolo", "value": id_lex} in riepilogo["fields"]
        assert [passo["title"] for passo in passaggi] == [passo["label"] for passo in native["steps"][:8]]
        pagina_due = client.post("/api/assistente/context", json={
            "question": riepilogo["actions"][0]["prompt"],
        }).get_json()
        assert [passo["title"] for passo in pagina_due["lex_unified_chat"]["renderer_blocks"][1:]] == [
            passo["label"] for passo in native["steps"][8:16]
        ]
        invalida = client.post("/api/assistente/context", json={
            "question": "Calcola il termine con il modello CIV_APPELLO_BREVE dal 30/02/2026",
        }).get_json()
        assert "data evento valida" in invalida["answer"]


def test_assistente_calcola_con_materia_del_fascicolo(tmp_path: Path):
    from pct.fascicoli import GestioneFascicoli, TipoFascicolo
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    fascicoli = GestioneFascicoli(
        db_path=paths["FASCICOLI_DB"], documents_dir=paths["FASCICOLI_DOCS"], studio_db=StudioDB.get(paths["STUDIO_DB"]),
    )
    lavoro = fascicoli.nuovo("Contenzioso lavoro", TipoFascicolo.LAVORO)

    with app.test_client() as client:
        _login(client, studio, admin)
        native = client.post("/api/v1/ui/scadenziario/termini/calculate", json={
            "template_code": "CIV_APPELLO_BREVE", "input_date": "2026-07-30", "id_fascicolo": lavoro.id,
        }).get_json()["result"]
        risposta = client.post("/api/assistente/context", json={
            "question": f"Calcola il termine con il modello CIV_APPELLO_BREVE dal 30/07/2026 nel fascicolo id {lavoro.id}",
        }).get_json()
        scheda = risposta["lex_unified_chat"]["renderer_blocks"][0]
        campi = {riga["label"]: riga["value"] for riga in scheda["fields"]}
        assert campi["Fascicolo"] == lavoro.titolo
        assert campi["Materia applicata"] == native["template"]["matter_type"] == "labor"
        assert campi["Termine calcolato"] == native["deadline"]
        assert campi["Regole applicate"] == ", ".join(native["rulesApplied"])


def test_assistente_crea_scadenza_da_calcolo_registrato(tmp_path: Path):
    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    with app.test_client() as client:
        _login(client, studio, admin)
        calcolo = client.post("/api/v1/ui/scadenziario/termini/calculate", json={
            "template_code": "CIV_APPELLO_BREVE", "input_date": "2030-07-30",
        }).get_json()["result"]
        id_calcolo = calcolo["audit"]["id"]
        dettaglio = client.post("/api/assistente/context", json={
            "question": f"Mostra il calcolo del termine processuale id {id_calcolo}",
        }).get_json()["lex_unified_chat"]["renderer_blocks"][0]
        proposta = client.post("/api/assistente/context", json={
            "question": dettaglio["actions"][0]["prompt"],
        }).get_json()
        scheda = proposta["lex_unified_chat"]["renderer_blocks"][0]
        assert {"label": "Termine registrato", "value": calcolo["deadline"]} in scheda["fields"]
        scadenziario = "/api/v1/ui/scadenziario?vista=tutte"
        prima = client.get(scadenziario).get_data(as_text=True)
        assert calcolo["deadline"] not in prima
        conferma = {"question": scheda["actions"][0]["prompt"]}
        esito = client.post("/api/assistente/context", json=conferma).get_json()
        salvata = esito["lex_unified_chat"]["renderer_blocks"][0]
        id_scadenza = salvata["fields"][0]["value"]
        vista = client.get(scadenziario).get_data(as_text=True)
        assert id_scadenza in vista and calcolo["deadline"] in vista
        ripetizione = client.post("/api/assistente/context", json=conferma).get_json()
        assert "non è più valida" in ripetizione["answer"]


def test_assistente_registra_rettifica_motivata_del_calcolo(tmp_path: Path):
    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    with app.test_client() as client:
        _login(client, studio, admin)
        calcolo = client.post("/api/v1/ui/scadenziario/termini/calculate", json={
            "template_code": "CIV_APPELLO_BREVE", "input_date": "2030-07-30",
        }).get_json()["result"]
        id_calcolo = calcolo["audit"]["id"]
        url_storico = "/api/v1/ui/scadenziario/termini/audit"
        domanda = f'Rettifica il calcolo id {id_calcolo} al 15/09/2030 motivo "Data verificata nel fascicolo"'
        proposta = client.post("/api/assistente/context", json={"question": domanda}).get_json()
        scheda = proposta["lex_unified_chat"]["renderer_blocks"][0]
        assert {"label": "Nuovo termine", "value": "2030-09-15"} in scheda["fields"]
        assert [riga["id"] for riga in client.get(url_storico).get_json()["items"]] == [id_calcolo]
        conferma = {"question": scheda["actions"][0]["prompt"]}
        esito = client.post("/api/assistente/context", json=conferma).get_json()
        assert "Rettifica motivata registrata" in esito["answer"]
        nuovo, precedente = client.get(url_storico).get_json()["items"]
        assert precedente["id"] == id_calcolo
        assert precedente["calculated_deadline"] == calcolo["deadline"]
        assert nuovo["is_override"]
        assert nuovo["calculated_deadline"] == "2030-09-15"
        assert nuovo["override_reason"] == "Data verificata nel fascicolo"
        ripetuta = client.post("/api/assistente/context", json=conferma).get_json()
        assert "non è più valida" in ripetuta["answer"]


def test_assistente_verifica_calcolo_con_gli_avvisi_nativi(tmp_path: Path):
    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    base = "/api/v1/ui/scadenziario/termini"
    with app.test_client() as client:
        _login(client, studio, admin)
        dati = {
            "template_code": "CIV_APPELLO_BREVE", "input_date": "2030-07-30",
            "direction": "backward", "urgent": True,
        }
        calcolo = client.post(base + "/calculate", json=dati).get_json()["result"]
        nativo = client.post(base + "/validate", json=dati).get_json()
        assert nativo["warnings"]
        id_calcolo = calcolo["audit"]["id"]
        risposta = client.post("/api/assistente/context", json={
            "question": f"Verifica il calcolo del termine processuale id {id_calcolo}",
        }).get_json()
        scheda = risposta["lex_unified_chat"]["renderer_blocks"][0]
        assert [riga["value"] for riga in scheda["fields"] if riga["label"] == "Avviso"] == nativo["warnings"]
        assert {"label": "Verifica professionale richiesta", "value": "Sì"} in scheda["fields"]
        assert [riga["id"] for riga in client.get(base + "/audit").get_json()["items"]] == [id_calcolo]


def test_assistente_legge_stato_indice_ricerca_studio(tmp_path: Path):
    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    with app.test_client() as client:
        _login(client, studio, admin)
        native = client.post("/api/global-search/reindex").get_json()
        assert native["ok"] and native["stats"]["total"] > 0
        stato = client.get("/api/global-search/stats").get_json()["stats"]
        risposta = client.post("/api/assistente/context", json={
            "question": "Mostra lo stato dell'indice di ricerca dello studio",
        }).get_json()
        riepilogo, conteggi, _link = risposta["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "Voci indicizzate", "value": str(stato["total"])} in riepilogo["fields"]
        assert sum(int(voce["value"]) for voce in conteggi["fields"]) == stato["total"]
        completa = client.post("/api/assistente/context", json={
            "question": 'Cerca nello studio "Moscato" solo in clienti',
        }).get_json()["lex_unified_chat"]["renderer_blocks"]
        suggerimenti = client.post("/api/assistente/context", json={
            "question": 'Mostra i suggerimenti di ricerca nello studio per "Moscato" solo in clienti',
        }).get_json()["lex_unified_chat"]["renderer_blocks"][0]
        assert suggerimenti["title"] == "Suggerimenti di ricerca"
        assert suggerimenti["items"] == [
            {"label": riga["title"], "href": riga["url"]} for riga in completa if riga["type"] == "client_card"
        ]
        assert any("Moscato" in voce["label"] for voce in suggerimenti["items"])
        from urllib.parse import parse_qs, urlsplit

        risultato = next(riga for riga in completa if riga["type"] == "client_card")
        destinazione = urlsplit(risultato["actions"][0]["href"])
        parametri = parse_qs(destinazione.query)
        nativo = client.get("/api/global-search?q=Moscato&type=clienti").get_json()["results"][0]
        assert destinazione.path == "/global-search"
        assert parametri["q"] == ["Moscato"] and parametri["type"] == ["clienti"]
        assert parametri["risultato"] == [f"cliente-{nativo['entity_id']}"]



def test_assistente_reindicizza_la_singola_scheda_confermata(tmp_path: Path):
    from pct.clienti import GestioneClienti
    from pct.fascicoli import GestioneFascicoli, TipoDocumento, TipoFascicolo
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    clienti = GestioneClienti(db_path=paths["CLIENTI_DB"], studio_db=StudioDB.get(paths["STUDIO_DB"]))
    cliente = next(iter(clienti.tutti()))
    fascicoli = GestioneFascicoli(
        db_path=paths["FASCICOLI_DB"], documents_dir=paths["FASCICOLI_DOCS"], studio_db=StudioDB.get(paths["STUDIO_DB"]),
    )
    fascicolo = fascicoli.nuovo("Contenzioso reindicizzazione", TipoFascicolo.CIVILE, id_cliente=cliente.id)
    documento = fascicoli.aggiungi_documento(fascicolo.id, "Nota-indicizzata.txt", TipoDocumento.ALTRO, b"Documento di collaudo")


    with app.test_client() as client:
        _login(client, studio, admin)
        url = "/api/global-search/stats"
        iniziale = client.get(url).get_json()["stats"]["total"]
        proposta = client.post("/api/assistente/context", json={
            "question": f"Reindicizza il cliente id {cliente.id}",
        }).get_json()
        assert cliente.nome_completo in proposta["answer"]
        assert client.get(url).get_json()["stats"]["total"] == iniziale
        conferma = {"question": proposta["lex_unified_chat"]["renderer_blocks"][0]["items"][0]["prompt"]}
        esito = client.post("/api/assistente/context", json=conferma).get_json()
        assert "Scheda aggiornata" in esito["answer"]
        finale = client.get(url).get_json()["stats"]
        assert finale["total"] == iniziale + 1
        assert finale["per_type"]["cliente"] == 1
        assert "non è più valida" in client.post("/api/assistente/context", json=conferma).get_json()["answer"]


        proposta_fascicolo = client.post("/api/assistente/context", json={
            "question": f"Reindicizza il fascicolo id {fascicolo.id}",
        }).get_json()
        assert fascicolo.titolo in proposta_fascicolo["answer"]
        assert client.get(url).get_json()["stats"]["per_type"] == finale["per_type"]
        conferma_fascicolo = {"question": proposta_fascicolo["lex_unified_chat"]["renderer_blocks"][0]["items"][0]["prompt"]}
        esito_fascicolo = client.post("/api/assistente/context", json=conferma_fascicolo).get_json()
        assert "Scheda aggiornata" in esito_fascicolo["answer"]
        assert client.get(url).get_json()["stats"]["per_type"] == {**finale["per_type"], "fascicolo": 1}
        for testo, tipo, identificativo in (
            ("Moscato", "cliente", cliente.id), ("reindicizzazione", "fascicolo", fascicolo.id),
        ):
            risultati = client.get("/api/global-search", query_string={"q": testo, "type": tipo}).get_json()["results"]
            assert [voce["entity_id"] for voce in risultati] == [identificativo]


        domanda_documento = f"Reindicizza il documento id {documento.id} del fascicolo id {fascicolo.id}"
        proposta_documento = client.post("/api/assistente/context", json={"question": domanda_documento}).get_json()
        assert documento.nome in proposta_documento["answer"]
        comando_documento = proposta_documento["lex_unified_chat"]["renderer_blocks"][0]["items"][0]["prompt"]
        esito_documento = client.post("/api/assistente/context", json={"question": comando_documento}).get_json()
        assert "Scheda aggiornata" in esito_documento["answer"]
        ricerca_documento = client.get("/api/global-search", query_string={"q": "Nota-indicizzata", "type": "documento"})
        assert [riga["entity_id"] for riga in ricerca_documento.get_json()["results"]] == [f"{fascicolo.id}:{documento.id}"]


def test_assistente_legge_lavorazione_appuntamento(tmp_path: Path):
    from pct.agenda import Agenda, TipoAppuntamento
    from pct.scadenziario import GestioneScadenziario, StatoTermine, TipoTermine
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    agenda = Agenda(db_path=paths["AGENDA_DB"], studio_db=StudioDB.get(paths["STUDIO_DB"]))
    impegno = agenda.aggiungi(
        "Riunione di collaudo", TipoAppuntamento.RIUNIONE, "2026-12-10T09:00:00",
        note="Attività per l'avvocato: verificare gli allegati della pratica",
    )
    scadenziario = GestioneScadenziario(db_path=paths["SCADENZIARIO_DB"], studio_db=StudioDB.get(paths["STUDIO_DB"]))
    proposta = scadenziario.nuova("Proposta collegata", TipoTermine.ALTRO, "2030-12-10",
                                  id_appuntamento=impegno.id, stato=StatoTermine.BOZZA)
    da_scartare = scadenziario.nuova("Proposta da escludere", TipoTermine.ALTRO, "2030-12-11",
                                     id_appuntamento=impegno.id, stato=StatoTermine.BOZZA)
    decorsa = scadenziario.nuova(
        "Proposta di appello decorsa", TipoTermine.IMPUGNAZIONE, "2024-12-01", stato=StatoTermine.BOZZA,
        deadline_profile_code="CIV_APPELLO_LUNGO", perentorio=True,
    )
    with app.test_client() as client:
        _login(client, studio, admin)
        nativo = client.get("/api/v1/ui/agenda/lavorazione", query_string={"id": impegno.id}).get_json()
        assert nativo["ok"] and nativo["prossimo"]
        risposta = client.post("/api/assistente/context", json={
            "question": f"Mostra la lavorazione dell’appuntamento id {impegno.id}",
        }).get_json()
        scheda = risposta["lex_unified_chat"]["renderer_blocks"][0]
        assert scheda["title"] == impegno.titolo
        assert {"label": "Prossimo passo registrato", "value": nativo["prossimo"]} in scheda["fields"]


        scheda_proposta = risposta["lex_unified_chat"]["renderer_blocks"][1]
        assert scheda_proposta["title"] == proposta.titolo
        nativa_scadenza = client.get("/api/v1/ui/agenda/lavorazione", query_string={"id": f"scadenza-{proposta.id}"}).get_json()
        assert nativa_scadenza["propostaPropria"]
        vista_scadenza = client.post("/api/assistente/context", json={
            "question": f"Mostra la lavorazione della scadenza id {proposta.id}",
        }).get_json()
        riepilogo_scadenza, relativa, link = vista_scadenza["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "ID scadenza", "value": proposta.id} in riepilogo_scadenza["fields"]
        assert relativa["title"] == nativa_scadenza["proposte"][0]["titolo"]
        assert link["items"][0]["href"] == f"/scadenziario/{proposta.id}"
        def lex(domanda):
            return client.post("/api/assistente/context", json={"question": domanda}).get_json()

        assert scheda_proposta["actions"][0]["prompt"].endswith(proposta.id)
        elenco = lex("Mostra le proposte di scadenza in attesa")["lex_unified_chat"]["renderer_blocks"]
        assert {voce["title"] for voce in elenco if voce["type"] == "client_card"} == {proposta.titolo, da_scartare.titolo}
        scadute = lex("Mostra le proposte di scadenza decorse")["lex_unified_chat"]["renderer_blocks"]
        assert scadute[0]["title"] == decorsa.titolo
        assert "già decorso" in lex(f"Conferma la proposta di scadenza «{decorsa.titolo}»")["answer"]
        assert "già decorso" in lex(f"Conferma la proposta di scadenza ID {decorsa.id}")["answer"]
        assert scadenziario.get(decorsa.id).stato is StatoTermine.BOZZA
        assert "Non risultano proposte visibili" in lex("Esamina la proposta di scadenza «Altra proposta»")["answer"]
        assert "disponibili in 1 pagine" in lex("Mostra le proposte di scadenza in attesa pagina 2")["answer"]
        non_trovato = lex("Mostra le proposte di scadenza del fascicolo ID inesistente")
        assert "un solo fascicolo visibile" in non_trovato["answer"]
        assert proposta.titolo not in repr(non_trovato)
        assert not non_trovato.get("lex_unified_chat", {}).get("renderer_blocks")
        domanda_proposta = f"Conferma la proposta di scadenza «{proposta.titolo}»"
        anteprima = lex(domanda_proposta)["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]
        scadenziario.aggiorna(proposta.id, note="Fonte aggiornata durante il riesame")
        assert "La proposta è cambiata" in lex(anteprima)["answer"]
        decisione = lex(domanda_proposta)
        conferma = decisione["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]
        prima = client.get("/api/v1/ui/agenda/lavorazione", query_string={"id": impegno.id}).get_json()
        assert [riga["id"] for riga in prima["proposte"]] == [proposta.id, da_scartare.id]
        esito = client.post("/api/assistente/context", json={"question": conferma}).get_json()
        assert "Proposta confermata" in esito["answer"]
        dopo = client.get("/api/v1/ui/agenda/lavorazione", query_string={"id": impegno.id}).get_json()
        assert [riga["id"] for riga in dopo["proposte"]] == [da_scartare.id]
        decisione_scarto = client.post("/api/assistente/context", json={
            "question": f'Scarta la proposta di scadenza id {da_scartare.id} motivo "Proposta già sostituita"',
        }).get_json()
        conferma_scarto = decisione_scarto["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]
        esito_scarto = client.post("/api/assistente/context", json={"question": conferma_scarto}).get_json()
        assert "Proposta scartata" in esito_scarto["answer"]
        finale = client.get("/api/v1/ui/agenda/lavorazione", query_string={"id": impegno.id}).get_json()
        assert finale["proposte"] == []


def test_assistente_mostra_solo_collegamenti_verificati_in_lavorazione(tmp_path: Path):
    from pct.agenda import Agenda, TipoAppuntamento
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    agenda = Agenda(db_path=paths["AGENDA_DB"], studio_db=StudioDB.get(paths["STUDIO_DB"]))
    url = "https://teams.microsoft.com/l/meetup-join/19%3ameeting_Collaudo%40thread.v2/0"
    udienze = [
        agenda.aggiungi(
            f"Udienza remota di collaudo {ora}", TipoAppuntamento.UDIENZA, f"2026-12-10T{ora}:00:00",
            remote_hearing_url=url, remote_hearing_platform="Teams", remote_hearing_verified=verificato,
        )
        for ora, verificato in [("09", True), ("11", False)]
    ]
    with app.test_client() as client:
        _login(client, studio, admin)
        for udienza, verificato in zip(udienze, (True, False)):
            response = client.post("/api/assistente/context", json={
                "question": f"Mostra la lavorazione dell’appuntamento id {udienza.id}",
            }).get_json()
            blocchi = response["lex_unified_chat"]["renderer_blocks"]
            scheda = next(blocco for blocco in blocchi if blocco["title"] == "Collegamento remoto")
            assert {"label": "Stato", "value": "Verificato" if verificato else "Da verificare"} in scheda["fields"]
            if verificato:
                assert scheda["actions"] == [{"label": "Apri collegamento verificato", "href": url}]
            else:
                assert "actions" not in scheda
                assert url not in json.dumps(response)


def test_assistente_registra_revoca_del_consenso_cliente(tmp_path: Path):
    from pct.clienti import GestioneClienti
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    clienti = GestioneClienti(db_path=paths["CLIENTI_DB"], studio_db=StudioDB.get(paths["STUDIO_DB"]))
    cliente = next(iter(clienti.tutti()))
    with app.test_client() as client:
        _login(client, studio, admin)
        url = f"/api/v1/ui/clienti/{cliente.id}/cartella"
        proposta = client.post("/api/assistente/context", json={
            "question": f"Registra il consenso revocato del cliente id {cliente.id} del 01/12/2026 via email",
        }).get_json()
        scheda = proposta["lex_unified_chat"]["renderer_blocks"][0]
        assert {"label": "Decisione del cliente", "value": "Consenso revocato"} in scheda["fields"]
        assert client.get(url).get_json()["cliente"]["privacyOk"]
        conferma = {"question": scheda["actions"][0]["prompt"]}
        esito = client.post("/api/assistente/context", json=conferma).get_json()
        assert "Consenso aggiornato" in esito["answer"]
        assert not client.get(url).get_json()["cliente"]["privacyOk"]
        aggiornata = client.post("/api/assistente/context", json={
            "question": "Mostra la scheda anagrafica del cliente Marco Moscato",
        }).get_json()
        consenso = next(b for b in aggiornata["lex_unified_chat"]["renderer_blocks"] if b["title"] == "Consenso al trattamento")
        assert {"label": "Data del consenso", "value": "2026-12-01"} in consenso["fields"]
        assert {"label": "Modalità del consenso", "value": "email"} in consenso["fields"]
        assert "non è più valida" in client.post("/api/assistente/context", json=conferma).get_json()["answer"]


def test_assistente_scarica_informativa_privacy_del_cliente(tmp_path: Path):
    import fitz

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    with app.test_client() as client:
        _login(client, studio, admin)
        risposta = client.post("/api/assistente/context", json={
            "question": "Scarica l’informativa privacy del cliente Marco Moscato",
        }).get_json()
        scheda = risposta["lex_unified_chat"]["renderer_blocks"][0]
        assert scheda["title"] == "Moscato Marco"
        href = scheda["actions"][0]["href"]
        pdf = client.get(href)
        assert pdf.status_code == 200 and pdf.mimetype == "application/pdf"
        with fitz.open(stream=pdf.data, filetype="pdf") as documento:
            testo = " ".join(pagina.get_text() for pagina in documento)
        assert "Moscato Marco" in testo
        assert "Studio Refactor" in testo


def test_assistente_esporta_dati_cliente_json(tmp_path: Path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from pct.clienti import GestioneClienti
    from pct.fascicoli import GestioneFascicoli, TipoFascicolo
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    db = StudioDB.get(paths["STUDIO_DB"])
    cliente = next(iter(GestioneClienti(db_path=paths["CLIENTI_DB"], studio_db=db).tutti()))
    fascicoli = GestioneFascicoli(db_path=paths["FASCICOLI_DB"], documents_dir=paths["FASCICOLI_DOCS"], studio_db=db)
    fascicolo = fascicoli.nuovo("Fascicolo riservato ai profili abilitati", TipoFascicolo.CIVILE, id_cliente=cliente.id)
    kwargs = {
        "db_path": paths["AUTH_DB"], "audit_path": paths["AUDIT_DB"], "secret_key": app.secret_key,
        "crea_admin_se_vuoto": False,
    }
    utenti = GestioneUtenti(**kwargs, studio_db=db)
    utenti_json = GestioneUtenti(**kwargs)
    limitati = []
    for username, permesso in (("solo-anagrafica", "fascicoli.leggi"), ("senza-anagrafica", "clienti.leggi")):
        profilo = utenti.crea(
            username=username, password="PasswordSicura!123", ruolo=RuoloUtente.AMMINISTRATORE,
            tenant_slug=studio.slug, must_change_password=False, permessi_negati=[permesso],
        )
        utenti_json.importa_utente_esistente(profilo, tenant_slug=studio.slug, preserve_id=True)
        limitati.append(profilo)

    with app.test_client() as client:
        _login(client, studio, admin)
        risposta = client.post("/api/assistente/context", json={
            "question": "Esporta i dati personali del cliente Marco Moscato in JSON",
        }).get_json()
        scheda = risposta["lex_unified_chat"]["renderer_blocks"][0]
        assert scheda["title"] == "Moscato Marco"
        assert "MSCMRC80A01H501Z" not in json.dumps(risposta)
        href = scheda["actions"][0]["href"]
        esportazione = client.get(href)
        assert esportazione.status_code == 200 and esportazione.mimetype == "application/json"
        assert "attachment" in esportazione.headers["Content-Disposition"]
        dati = esportazione.get_json()
        assert dati["anagrafica"]["codice_fiscale"] == "MSCMRC80A01H501Z"
        assert dati["metadati"]["estratto_da"] == admin.username
        assert "Via Roma" in dati["indirizzi"]["residenza"]


        assert [riga["titolo"] for riga in dati["fascicoli"]] == [fascicolo.titolo]

    with app.test_client() as solo_anagrafica:
        _login(solo_anagrafica, studio, limitati[0])
        esportazione = solo_anagrafica.get(href)
        assert esportazione.status_code == 200
        assert esportazione.get_json()["anagrafica"]["codice_fiscale"] == cliente.codice_fiscale
        assert esportazione.get_json()["fascicoli"] == []
        assert fascicolo.titolo not in esportazione.get_data(as_text=True)

    with app.test_client() as senza_anagrafica:
        _login(senza_anagrafica, studio, limitati[1])
        assert senza_anagrafica.get(href).status_code == 403


def test_assistente_filtra_fascicoli_del_soggetto_per_ruolo(tmp_path: Path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from pct.fascicoli import GestioneFascicoli, TipoFascicolo
    from pct.soggetti import GestioneSoggetti, RuoloSoggetto, TipoSoggetto
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    db = StudioDB.get(paths["STUDIO_DB"])
    fascicoli = GestioneFascicoli(db_path=paths["FASCICOLI_DB"], documents_dir=paths["FASCICOLI_DOCS"], studio_db=db)
    primo = fascicoli.nuovo("Pratica testimonianza", TipoFascicolo.CIVILE)
    secondo = fascicoli.nuovo("Pratica controparte", TipoFascicolo.CIVILE)
    archivio = GestioneSoggetti(paths["SOGGETTI_DB"], paths["SOGGETTI_PARTI_DB"], studio_db=db)
    soggetto = archivio.crea(TipoSoggetto.PERSONA_FISICA, nome="Piero", cognome="Collaudo")
    archivio.aggiungi_parte(primo.id, soggetto.id, RuoloSoggetto.TESTIMONE, note="Annotazione testimonianza")
    archivio.aggiungi_parte(secondo.id, soggetto.id, RuoloSoggetto.CONTROPARTE, note="Annotazione controparte")

    with app.test_client() as client:
        _login(client, studio, admin)
        risposta = client.post("/api/assistente/context", json={
            "question": f"Mostra i fascicoli del soggetto id {soggetto.id} solo come testimone",
        }).get_json()
        assert "lex_unified_chat" in risposta, risposta.get("answer")
        scheda, _fonte = risposta["lex_unified_chat"]["renderer_blocks"]
        assert scheda["title"] == primo.titolo
        assert primo.id in scheda["url"]
        assert any(campo["value"] == "Annotazione testimonianza" for campo in scheda["fields"])
        assert secondo.titolo not in json.dumps(risposta)
        assert "Annotazione controparte" not in json.dumps(risposta)

        risposta = client.post("/api/assistente/context", json={
            "question": f"Elenca soggetti fascicolo id {primo.id}; ruolo testimone",
        }).get_json()
        scheda, _fonte = risposta["lex_unified_chat"]["renderer_blocks"]
        assert scheda["title"] == soggetto.nome_completo
        assert {"label": "Ruolo nel fascicolo", "value": "Testimone"} in scheda["fields"]

        azione = next(voce["prompt"] for voce in scheda["actions"] if voce["label"] == "Mostra i fascicoli collegati")
        collegati = client.post("/api/assistente/context", json={"question": azione}).get_json()
        assert primo.titolo in json.dumps(collegati)
        assert secondo.titolo not in json.dumps(collegati)
        assert "solo come Testimone" in azione

        esclusa = client.post("/api/assistente/context", json={
            "question": f"Elenca soggetti fascicolo id {secondo.id}; ruolo testimone",
        }).get_json()
        assert "Nessun soggetto visibile" in esclusa["answer"]

        generale = client.post("/api/assistente/context", json={
            "question": "Elenca soggetti ruolo testimone",
        }).get_json()
        scheda, _fonte = generale["lex_unified_chat"]["renderer_blocks"]
        assert scheda["title"] == soggetto.nome_completo
        assert {"label": "Ruolo nei fascicoli visibili", "value": "Testimone"} in scheda["fields"]

        def chat(domanda):
            stream = client.post("/api/assistente/chat", json={"messages": [{"role": "user", "content": domanda}]})
            assert stream.status_code == 200
            evento = next(riga for riga in stream.get_data(as_text=True).splitlines() if riga.startswith("data: {"))
            return json.loads(evento[6:])["payload"]

        nuovo = (
            f"Crea un nuovo soggetto Nome Giulia; Cognome Collaudo; Ruolo testimone; Fascicolo ID {primo.id}; "
            "Nota collegamento Presente al sopralluogo"
        )
        assert "Indica il ruolo della nuova parte" in chat(nuovo.replace("Ruolo testimone", "Ruolo inesistente"))["answer"]
        assert "un solo fascicolo visibile" in chat(nuovo.replace(primo.id, "inesistente"))["answer"]
        assert "tipo di soggetto supportato" in chat(nuovo + "; Tipo inesistente")["answer"]
        assert "dati identificativi non corrispondono" in chat(nuovo + "; Tipo Persona giuridica")["answer"]
        assert "nome e cognome oppure la ragione sociale" in chat(nuovo.replace("Cognome Collaudo; ", ""))["answer"]
        assert "già una scheda anagrafica compatibile" in chat(
            "Crea un nuovo soggetto Nome Marco; Cognome Moscato; Codice fiscale MSCMRC80A01H501Z",
        )["answer"]
        obsoleta = chat(nuovo)["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]
        fascicoli.aggiorna(primo.id, codice_ufficio_portale="UFFICIO-VERIFICA")
        assert "I dati identificativi del fascicolo sono cambiati" in chat(obsoleta)["answer"]
        proposta = chat(nuovo)
        scheda = proposta["lex_unified_chat"]["renderer_blocks"][0]
        assert {"label": "Codice ufficio giudiziario", "value": "UFFICIO-VERIFICA"} in scheda["fields"]
        assert primo.titolo in json.dumps(scheda)
        assert "Giulia Collaudo" not in client.get("/api/v1/ui/soggetti").get_data(as_text=True)
        conferma = scheda["actions"][0]["prompt"]
        creato = chat(conferma)
        assert "creato e collegato come Testimone" in creato["answer"]
        nuovo_id = creato["lex_unified_chat"]["renderer_blocks"][0]["fields"][0]["value"]
        assert "non è più valida" in chat(conferma)["answer"]
        aggiornato = GestioneSoggetti(paths["SOGGETTI_DB"], paths["SOGGETTI_PARTI_DB"], studio_db=db)
        legame = next(legame for legame, parte in aggiornato.parti_fascicolo(primo.id) if parte.id == nuovo_id)
        assert legame.ruolo == RuoloSoggetto.TESTIMONE
        assert legame.note == "Presente al sopralluogo"

    auth_config = {
        "db_path": paths["AUTH_DB"], "audit_path": paths["AUDIT_DB"], "secret_key": app.secret_key,
        "crea_admin_se_vuoto": False,
    }
    profilo = GestioneUtenti(**auth_config, studio_db=db).crea(
        username="soggetti-senza-fascicoli", password="PasswordSicura!123", ruolo=RuoloUtente.AMMINISTRATORE,
        tenant_slug=studio.slug, must_change_password=False, permessi_negati=["fascicoli.leggi"],
    )
    with app.test_client() as client:
        _login(client, studio, profilo)
        scheda_anagrafica = client.post("/api/assistente/context", json={
            "question": f"Mostra il soggetto id {soggetto.id}",
        }).get_json()
        assert scheda_anagrafica["lex_unified_chat"]["renderer_blocks"][0]["title"] == soggetto.nome_completo
        for domanda in (
            "Elenca soggetti ruolo testimone",
            f"Elenca soggetti fascicolo id {primo.id}; ruolo testimone",
            f"Mostra i fascicoli del soggetto id {soggetto.id} solo come testimone",
            f"Crea un nuovo soggetto Nome Nuovo; Cognome Testimone; Ruolo testimone; Fascicolo ID {primo.id}",
        ):
            risposta = client.post("/api/assistente/context", json={"question": domanda}).get_json()
            assert "non consente" in risposta["answer"]
            contenuto = json.dumps(risposta)
            assert primo.titolo not in contenuto
            assert soggetto.nome_completo not in contenuto
            assert "Annotazione testimonianza" not in contenuto


def test_assistente_registra_ore_con_tariffa_note_e_contesto(tmp_path: Path):
    from pct.clienti import GestioneClienti
    from pct.tenant import GestioneTenant
    from pct.timesheet import GestioneTimesheet, StatoTimesheet

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    db = StudioDB.get(paths["STUDIO_DB"])
    cliente = next(iter(GestioneClienti(db_path=paths["CLIENTI_DB"], studio_db=db).tutti()))
    timesheet = GestioneTimesheet(paths["TIMESHEET_DB"], studio_db=db)
    with app.test_client() as client:
        _login(client, studio, admin)
        base = 'Registra 75 minuti per "Revisione fascicolo" il 03/12/2026'
        errata = client.post("/api/assistente/context", json={"question": base + "; tariffa oraria -5"}).get_json()
        assert "tariffa oraria non negativa" in errata["answer"]
        assert not timesheet.tutte()
        assente = client.post("/api/assistente/context", json={"question": base + "; cliente Nessuno Collaudo"}).get_json()
        assert "un solo cliente visibile" in assente["answer"]
        risposta = client.post("/api/assistente/context", json={
            "question": base + "; tariffa oraria 125,50 euro; note Prima revisione; contesto Preparazione udienza; cliente Marco Moscato",
        }).get_json()
        assert "Ho registrato" in risposta["answer"]
        scheda = risposta["lex_unified_chat"]["renderer_blocks"][0]
        assert any(campo["label"] == "Tariffa oraria" for campo in scheda["fields"])
    voce, = GestioneTimesheet(paths["TIMESHEET_DB"], studio_db=db).tutte()
    assert voce.id_cliente == cliente.id
    assert not voce.id_fascicolo
    assert voce.minuti == 75
    assert voce.data_attivita == "2026-12-03"
    assert voce.valore_unitario == 125.50
    assert voce.note == "Prima revisione"
    assert voce.dati_json["contesto"] == "Preparazione udienza"
    with app.test_client() as client:
        _login(client, studio, admin)
        lettura = client.post("/api/assistente/context", json={
            "question": f"Mostra la voce timesheet id {voce.id}",
        }).get_json()
        _, scheda, fonte = lettura["lex_unified_chat"]["renderer_blocks"]
        campi = {campo["label"]: campo["value"] for campo in scheda["fields"]}
        assert campi["Contesto"] == "Preparazione udienza"
        assert "125,50" in campi["Tariffa oraria"]
        assert "156,88" in campi["Valore totale"]
        assert fonte["items"][0]["href"] == f"/timesheet?id_voce={voce.id}#voce-timesheet"



        domanda_parcella = f"Prepara la parcella dal timesheet della voce id {voce.id}"
        aperta = client.post("/api/assistente/context", json={"question": domanda_parcella}).get_json()
        assert "Non ci sono voci validate" in aperta["answer"]
        def prepara_validazione():
            validazione = client.post("/api/assistente/context", json={
                "question": f"Valida la voce del timesheet id {voce.id}",
            }).get_json()
            azioni = validazione["lex_unified_chat"]["renderer_blocks"][-1]["items"]
            return next(azione["prompt"] for azione in azioni if azione.get("requires_confirmation"))

        conferma_obsoleta = prepara_validazione()
        archivio = GestioneTimesheet(paths["TIMESHEET_DB"], studio_db=db)
        archivio.aggiorna(voce.id, note="Prima revisione aggiornata")
        rifiutata = client.post("/api/assistente/context", json={"question": conferma_obsoleta}).get_json()
        assert "La voce è cambiata" in rifiutata["answer"]
        assert GestioneTimesheet(paths["TIMESHEET_DB"], studio_db=db).get(voce.id).stato == StatoTimesheet.APERTO
        conferma = prepara_validazione()
        validata = client.post("/api/assistente/context", json={"question": conferma}).get_json()
        assert "Stato registrato" in validata["answer"]
        ripetizione = client.post("/api/assistente/context", json={"question": conferma}).get_json()
        assert "conferma non è più valida" in ripetizione["answer"]
        riepilogo = client.post("/api/assistente/context", json={
            "question": "Mostra le ore lavorate del cliente Marco Moscato; cerca Revisione fascicolo",
        }).get_json()
        opzioni = riepilogo["lex_unified_chat"]["renderer_blocks"][-1]["items"]
        prepara = next(azione["href"] for azione in opzioni if azione["label"] == "Verifica le voci per la parcella")
        vista = client.get("/api/v1/ui" + prepara.split("#")[0]).get_json()
        assert vista["billing"]["entryIds"] == [voce.id]
        assert vista["filters"]["q"] == "Revisione fascicolo"
        assert vista["billing"]["revision"] in prepara
        parcella = client.post("/api/assistente/context", json={"question": domanda_parcella}).get_json()
        scheda, azioni = parcella["lex_unified_chat"]["renderer_blocks"]
        assert scheda["title"] == voce.descrizione
        url = azioni["items"][0]["href"]
        pannello = client.get("/api/v1/ui" + url.split("#")[0]).get_json()
        assert pannello["billing"]["entryIds"] == [voce.id]
        assert pannello["billing"]["ready"]
        archivio = GestioneTimesheet(paths["TIMESHEET_DB"], studio_db=db)
        seconda = archivio.crea(descrizione="Seconda revisione", minuti=30, id_cliente=cliente.id)
        altra = archivio.crea(descrizione="Terza revisione", minuti=15, id_cliente=cliente.id)
        archivio.cambia_stato(altra.id, StatoTimesheet.VALIDATO)
        domanda_multipla = f"Prepara la parcella dal timesheet delle voci id {voce.id}, {seconda.id}"
        mista = client.post("/api/assistente/context", json={"question": domanda_multipla}).get_json()
        assert "non validate" in mista["answer"]
        archivio.cambia_stato(seconda.id, StatoTimesheet.VALIDATO)
        multipla = client.post("/api/assistente/context", json={"question": domanda_multipla}).get_json()
        url_multipla = multipla["lex_unified_chat"]["renderer_blocks"][1]["items"][0]["href"]
        pannello_multiplo = client.get("/api/v1/ui" + url_multipla.split("#")[0]).get_json()
        assert set(pannello_multiplo["billing"]["entryIds"]) == {voce.id, seconda.id}
        azione = pannello["billing"]["action"]
        revisione = pannello["entries"][0]["revision"]
        dati = {"entry_ids": voce.id, "entry_revisions": json.dumps({voce.id: revisione})}
        intestazioni = {"Accept": "application/json"}
        obsoleta = client.post(azione, data={**dati, "entry_revisions": json.dumps({voce.id: "vecchia"})},
                               headers=intestazioni)
        assert obsoleta.status_code == 409
        generata = client.post(azione, data=dati, headers=intestazioni)
        assert generata.status_code == 200, generata.get_json()
        assert generata.get_json()["ok"]
        assert generata.get_json()["id"] in generata.get_json()["redirect"]
        riletta = GestioneTimesheet(paths["TIMESHEET_DB"], studio_db=db).get(voce.id)
        assert riletta.stato == StatoTimesheet.FATTURATO
        ripetuta = client.post(azione, data=dati, headers=intestazioni)
        assert ripetuta.status_code == 409


def test_assistente_filtra_ore_lavorate_per_fascicolo(tmp_path: Path):
    from pct.clienti import GestioneClienti
    from pct.fascicoli import GestioneFascicoli, TipoFascicolo
    from pct.tenant import GestioneTenant
    from pct.timesheet import GestioneTimesheet, StatoTimesheet

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    db = StudioDB.get(paths["STUDIO_DB"])
    fascicoli = GestioneFascicoli(db_path=paths["FASCICOLI_DB"], documents_dir=paths["FASCICOLI_DOCS"], studio_db=db)
    cliente = next(iter(GestioneClienti(db_path=paths["CLIENTI_DB"], studio_db=db).tutti()))
    primo = fascicoli.nuovo("Pratica uno", TipoFascicolo.CIVILE, id_cliente=cliente.id)
    secondo = fascicoli.nuovo("Pratica due", TipoFascicolo.CIVILE)
    ore = GestioneTimesheet(paths["TIMESHEET_DB"], studio_db=db)
    ore.crea(descrizione="Ricerca documenti", minuti=60, username=admin.username, note="Estratto archivio", id_cliente=cliente.id, id_fascicolo=primo.id, data_attivita="2026-12-03")
    ore.crea(descrizione="Attività esterna", minuti=90, id_fascicolo=secondo.id, data_attivita="2026-12-03")
    ore.crea(descrizione="Attività fuori periodo", minuti=120, id_fascicolo=primo.id, data_attivita="2026-11-30")
    validata = ore.crea(descrizione="Voce validata", minuti=30, valore_unitario=100, id_fascicolo=primo.id, data_attivita="2026-12-03")
    ore.cambia_stato(validata.id, StatoTimesheet.VALIDATO)
    with app.test_client() as client:
        _login(client, studio, admin)
        risposta = client.post("/api/assistente/context", json={
            "question": f"Mostra le ore lavorate del fascicolo id {primo.id} dal 01/12/2026 al 03/12/2026 stato aperto",
        }).get_json()
        assert "lex_unified_chat" in risposta, risposta.get("answer")
        totali, voce, fonte = risposta["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "Voci conteggiate", "value": "1"} in totali["fields"]
        assert voce["title"] == "Ricerca documenti"
        assert f"id_fascicolo={primo.id}" in fonte["items"][0]["href"]

        for periodo, titoli, filtro, escluso in (
            ("dal 01/12/2026", {"Ricerca documenti", "Voce validata"}, "data_da=2026-12-01", "data_a="),
            ("fino al 30/11/2026", {"Attività fuori periodo"}, "data_a=2026-11-30", "data_da="),
            ("il 03/12/2026", {"Ricerca documenti", "Voce validata"}, "data_da=2026-12-03", ""),
        ):
            selezione = client.post("/api/assistente/context", json={
                "question": f"Mostra le ore lavorate del fascicolo id {primo.id} {periodo}",
            }).get_json()
            _, *righe, azioni_periodo = selezione["lex_unified_chat"]["renderer_blocks"]
            assert {riga["title"] for riga in righe} == titoli
            href_periodo = azioni_periodo["items"][0]["href"]
            assert filtro in href_periodo
            if escluso:
                assert escluso not in href_periodo
            else:
                assert "data_a=2026-12-03" in href_periodo

        for domanda, messaggio in (
            ("Mostra le ore lavorate dal 31/02/2026 al 02/03/2026", "due date valide"),
            ("Mostra le ore lavorate dal 03/12/2026 al 01/12/2026", "data iniziale deve precedere"),
            ("Mostra le ore lavorate; stato sconosciuto", "stati disponibili"),
            ("Mostra le ore lavorate stato aperto; stato validato", "stato una sola volta"),
            ("Mostra le ore lavorate; fatturabile forse", "indica sì o no"),
            ("Mostra le ore lavorate; ordina per cliente", "ordinare le voci per tempo o valore"),
            ("Quante ore ho lavorato; operatore altro-operatore", "Togli il filtro operatore"),
        ):
            risposta = client.post("/api/assistente/context", json={"question": domanda}).get_json()
            assert messaggio in risposta["answer"]
            assert "lex_unified_chat" not in risposta
        assert "stato=APERTO" in fonte["items"][0]["href"]
        azioni = {azione["label"]: azione["prompt"] for azione in voce["actions"]}
        assert set(azioni) == {"Valida", "Annulla"}
        proposta = client.post("/api/assistente/context", json={"question": azioni["Valida"]}).get_json()
        conferma = proposta["lex_unified_chat"]["renderer_blocks"][1]["items"][0]
        id_voce = azioni["Valida"].split()[-1]
        assert ore.get(id_voce).stato == StatoTimesheet.APERTO
        assert conferma["requires_confirmation"]
        assert conferma["prompt"].startswith("Conferma stato voce timesheet ")

        ricerca = client.post("/api/assistente/context", json={
            "question": f"Mostra le ore lavorate; operatore {admin.username}; cerca Estratto archivio; fatturabile sì",
        }).get_json()
        _, voce, fonte = ricerca["lex_unified_chat"]["renderer_blocks"]
        assert voce["title"] == "Ricerca documenti"
        assert "fatturabile=1" in fonte["items"][0]["href"]
        assert f"utente={admin.username}" in fonte["items"][0]["href"]
        esclusa = client.post("/api/assistente/context", json={
            "question": "Mostra le ore lavorate; cerca Estratto archivio; fatturabile no",
        }).get_json()
        assert "Non risultano voci" in esclusa["answer"]

        ordinata = client.post("/api/assistente/context", json={
            "question": "Mostra le ore lavorate; ordina per tempo",
        }).get_json()
        totali, *voci, fonte = ordinata["lex_unified_chat"]["renderer_blocks"]
        vista_nativa = client.get("/api/v1/ui/timesheet").get_json()
        nativo = vista_nativa["summary"]
        campi = {campo["label"]: campo["value"] for campo in totali["fields"]}
        for etichetta, chiave in (
            ("Voci aperte", "open"), ("Voci validate", "validated"), ("Voci fatturate", "invoiced"),
            ("Voci fatturabili", "billable"), ("Voci interne", "notBillable"),
        ):
            assert campi[etichetta] == str(nativo[chiave])
        assert [voce["title"] for voce in voci] == [
            "Attività fuori periodo", "Attività esterna", "Ricerca documenti", "Voce validata",
        ]
        parcella = vista_nativa["billing"]
        assert parcella["entryIds"] == [validata.id]
        assert campi["Voci validate e fatturabili"] == str(parcella["count"]) == "1"
        assert "50,00" in campi["Valore delle voci validate e fatturabili"]
        assert campi["Parcella"] == parcella["nextAction"]
        assert fonte["items"][0]["href"] == "/timesheet?ordina=tempo"
        voce_api = client.get("/api/v1/ui" + voci[0]["url"].split("#")[0]).get_json()
        assert [voce["description"] for voce in voce_api["entries"]] == ["Attività fuori periodo"]

        for minuti in range(1, 10):
            ore.crea(descrizione=f"Revisione serie {minuti}", minuti=minuti, id_fascicolo=primo.id)
        richiesta = f"Mostra le ore lavorate del fascicolo id {primo.id}; cerca Revisione serie; ordina per tempo"
        prima = client.post("/api/assistente/context", json={"question": richiesta}).get_json()
        totali, *voci, fonte = prima["lex_unified_chat"]["renderer_blocks"]
        assert [voce["title"] for voce in voci] == [f"Revisione serie {n}" for n in range(9, 1, -1)]
        avanti = next(azione["prompt"] for azione in fonte["items"] if azione["label"] == "Pagina successiva")
        seconda = client.post("/api/assistente/context", json={"question": avanti}).get_json()
        totali_seconda, voce, fonte = seconda["lex_unified_chat"]["renderer_blocks"]
        assert totali_seconda == totali
        assert voce["title"] == "Revisione serie 1"
        indietro = next(azione["prompt"] for azione in fonte["items"] if azione["label"] == "Pagina precedente")
        assert indietro == richiesta + " pagina 1"

        congiunta = client.post("/api/assistente/context", json={
            "question": f"Mostra le ore lavorate del cliente Marco Moscato; fascicolo id {primo.id}",
        }).get_json()
        _, *voci_congiunte, fonte = congiunta["lex_unified_chat"]["renderer_blocks"]
        voce = next(voce for voce in voci_congiunte if voce["title"] == "Ricerca documenti")
        assert all(voce["title"] != "Attività esterna" for voce in voci_congiunte)
        assert voce["title"] == "Ricerca documenti"
        assert f"id_cliente={cliente.id}" in fonte["items"][0]["href"]
        assert f"id_fascicolo={primo.id}" in fonte["items"][0]["href"]

        comando = 'Registra 25 minuti per "Verifica congiunta" nel fascicolo id '
        rifiutata = client.post("/api/assistente/context", json={
            "question": comando + secondo.id + "; cliente Marco Moscato",
        }).get_json()
        assert "privo di un cliente associato" in rifiutata["answer"]
        acquisita = client.post("/api/assistente/context", json={
            "question": comando + primo.id + "; cliente Marco Moscato",
        }).get_json()
        assert "Ho registrato" in acquisita["answer"]
        archivio = GestioneTimesheet(paths["TIMESHEET_DB"], studio_db=db)
        voce, = [voce for voce in archivio.tutte() if voce.descrizione == "Verifica congiunta"]
        assert (voce.id_cliente, voce.id_fascicolo) == (cliente.id, primo.id)


def test_assistente_legge_verifica_notifiche_del_fascicolo(tmp_path: Path, monkeypatch):
    from pct.fascicoli import GestioneFascicoli, TipoDocumento, TipoFascicolo
    from pct.tenant import GestioneTenant
    from web.services import verifica_notifiche_runtime

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    fascicoli = GestioneFascicoli(
        db_path=paths["FASCICOLI_DB"], documents_dir=paths["FASCICOLI_DOCS"], studio_db=StudioDB.get(paths["STUDIO_DB"]),
    )
    fascicolo = fascicoli.nuovo("Verifica notifiche di prova", TipoFascicolo.CIVILE)
    atto = fascicoli.aggiungi_documento(fascicolo.id, "Atto.txt", TipoDocumento.ALTRO, b"Atto di prova.")
    prova = fascicoli.aggiungi_documento(fascicolo.id, "Prova.txt", TipoDocumento.ALTRO, b"Prova documentale.")
    monkeypatch.setattr(verifica_notifiche_runtime, "valuta", lambda pratica: [{
        "regola": "prova", "documentoId": atto.id, "documento": "Provvedimento di prova",
        "stato": "da_verificare", "scadenza": "2027-01-05",
        "dati_mancanti": [{"descrizione": "Indicare la data di conoscenza"}],
        "calcoli": [{"formula": "Calcolo di prova", "explanation": "Data di base da verificare"}],
        "prove_documenti": [prova.id, "altro-fascicolo"],
        "destinatari": [{"nome": "Parte di prova", "presso": "presso il difensore", "fonte": "Fonte di prova"}],
    }] if pratica.id == fascicolo.id else [])
    registrate = []
    monkeypatch.setattr(verifica_notifiche_runtime, "salva", lambda fid, _voci: registrate.append(fid))
    with app.test_client() as client:
        _login(client, studio, admin)
        domanda = f"Mostra la verifica documentale delle notifiche del fascicolo id {fascicolo.id}"
        esito = client.post("/api/assistente/context", json={"question": domanda}).get_json()
        scheda, fonte = esito["lex_unified_chat"]["renderer_blocks"]
        assert scheda["url"] == f"/fascicoli/{fascicolo.id}/documenti/{atto.id}/visualizza"
        campi = {riga["label"]: riga["value"] for riga in scheda["fields"]}
        assert campi["Termine proposto"] == "2027-01-05"
        assert "Parte di prova" in campi["Destinatari"]
        assert campi["Dati da verificare"] == "Indicare la data di conoscenza"
        assert "Data di base da verificare" in campi["Computo"]
        assert [azione["href"] for azione in scheda["actions"]] == [
            f"/fascicoli/{fascicolo.id}/documenti/{prova.id}/visualizza",
        ]
        assert fonte["title"] == fascicolo.titolo
        assert registrate == [fascicolo.id]
        filtrata = client.post("/api/assistente/context", json={"question": domanda + f"; atto id {atto.id}"}).get_json()
        assert filtrata["lex_unified_chat"]["renderer_blocks"][0]["url"] == scheda["url"]
        assente = client.post("/api/assistente/context", json={"question": domanda + f"; atto id {prova.id}"}).get_json()
        assert "per l’atto indicato" in assente["answer"]
        assert len(assente["lex_unified_chat"]["renderer_blocks"]) == 1
        inesistente = client.post("/api/assistente/context", json={"question": domanda + "; atto id assente"}).get_json()
        assert "non è disponibile nel fascicolo" in inesistente["answer"]
        assert registrate == [fascicolo.id] * 3


def test_assistente_cerca_nel_catalogo_notifiche_nativo(tmp_path: Path):
    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    with app.test_client() as client:
        _login(client, studio, admin)
        nativo = client.get("/api/v1/ui/controllo-studio/conoscenza-notifiche", query_string={"q": "controricorso"}).get_json()
        risposta = client.post("/api/assistente/context", json={
            "question": "Consulta il catalogo delle notifiche cerca controricorso",
        }).get_json()
        blocchi = risposta["lex_unified_chat"]["renderer_blocks"]
        schede = [blocco for blocco in blocchi if blocco["type"] == "document_text"]
        assert schede
        assert [scheda["text"] for scheda in schede] == [scheda["research_text"] for scheda in nativo["schede"]]
        assert nativo["avvertenza"] in risposta["answer"]
        fonti = [azione["href"] for blocco in blocchi for azione in blocco.get("actions", [])]
        assert any(href.endswith("/cpc_370") for href in fonti)


def test_assistente_salva_dati_verificati_notifiche_con_revisione(tmp_path: Path):
    from pct.fascicoli import GestioneFascicoli, TipoDocumento, TipoFascicolo
    from pct.notifiche_verifica_repository import VerificaNotificheRepository
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    db = StudioDB.get(paths["STUDIO_DB"])
    fascicoli = GestioneFascicoli(
        db_path=paths["FASCICOLI_DB"], documents_dir=paths["FASCICOLI_DOCS"], studio_db=db,
    )
    pratica = fascicoli.nuovo("Verifica con fonte", TipoFascicolo.CIVILE)
    atto = fascicoli.aggiungi_documento(pratica.id, "Atto.txt", TipoDocumento.ALTRO, b"Atto per il test.")
    fonte = fascicoli.aggiungi_documento(pratica.id, "Fonte.txt", TipoDocumento.ALTRO, b"Fonte per il test.")
    archivio = VerificaNotificheRepository(db, studio.slug)
    domanda = (
        f"Registra i dati verificati delle notifiche del fascicolo id {pratica.id} atto id {atto.id} fonte id {fonte.id}"
        "; notifica estero=no; sospensione feriale=sì; atto studio=no; regime corrente=sì; pubblicazione=2026-12-01"
    )
    with app.test_client() as client:
        _login(client, studio, admin)

        def chat(testo):
            return client.post("/api/assistente/context", json={"question": testo}).get_json()

        def prepara():
            esito = chat(domanda)
            assert "lex_unified_chat" in esito, esito.get("answer")
            scheda, azioni = esito["lex_unified_chat"]["renderer_blocks"]
            assert fonte.id in scheda["url"]
            return azioni["items"][0]["prompt"]

        assert "Non risultano dati verificati" in chat(
            f"Mostra i dati verificati delle notifiche del fascicolo id {pratica.id} atto id {atto.id}",
        )["answer"]
        assert "Indica ciascun dato una sola volta" in chat(domanda + "; notifica estero=no")["answer"]
        assert "Per le condizioni indica sì o no" in chat(domanda.replace("estero=no", "estero=forse"))["answer"]
        assert "Indica notifica estero" in chat(domanda.replace("; notifica estero=no", ""))["answer"]

        conferma = prepara()
        obsoleta = prepara()
        assert not archivio.elenco(pratica.id)
        salvata = chat(conferma)
        assert "salvati nel fascicolo" in salvata["answer"]
        prompt = salvata["lex_unified_chat"]["renderer_blocks"][0]["items"][0]["prompt"]
        letta = chat(prompt)["lex_unified_chat"]["renderer_blocks"][0]
        campi = {campo["label"]: campo["value"] for campo in letta["fields"]}
        assert campi["Revisione"] == "1"
        assert campi["Pubblicazione"] == "2026-12-01"
        assert campi["Riscontro con i documenti correnti"] == "Impronte coincidenti"
        assert fonte.id in letta["url"]
        dati = archivio.elenco(pratica.id)[atto.id]
        assert dati["fonte_sha256"] == fonte.hash_sha256
        assert dati["atto_sha256"] == atto.hash_sha256
        assert dati["pubblicazione"] == "2026-12-01"
        assert dati["sospensione_feriale"] is True
        assert "altro operatore" in chat(obsoleta)["answer"]
        assert archivio.elenco(pratica.id)[atto.id]["revisione"] == 1


def test_assistente_legge_recupero_crediti_in_serie(tmp_path: Path):
    from pct.recupero_crediti.archivio import ArchivioRecupero
    from pct.recupero_crediti.modello import DocumentoCredito, Posizione
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    posizione = Posizione(debitore="Debitore di prova", creditore="Creditore di prova", lotto="Lotto uno", acconti=25,
                          documenti=[DocumentoCredito(numero="F-001", importo=200)])
    ArchivioRecupero.accanto_a(paths["CONFIG_STUDIO_DB"]).salva([posizione, Posizione(debitore="Posizione chiusa", lotto="Lotto uno", stato="chiusa_pagata")])
    with app.test_client() as client:
        _login(client, studio, admin)
        nativo = client.get("/api/v1/ui/recupero-crediti").get_json()
        assert nativo["riepilogo"]["capitale"] == 175
        lista = client.post("/api/assistente/context", json={"question": "Mostra il recupero crediti in serie lotto Lotto uno stato da diffidare"}).get_json()
        riepilogo, scheda, _fonte = lista["lex_unified_chat"]["renderer_blocks"]
        assert scheda["title"] == posizione.debitore
        assert "175,00" in riepilogo["fields"][1]["value"]
        dettaglio = client.post("/api/assistente/context", json={"question": scheda["actions"][0]["prompt"]}).get_json()
        voce = dettaglio["lex_unified_chat"]["renderer_blocks"][0]
        assert any(campo["label"] == "Documento del credito" and "F-001" in campo["value"] for campo in voce["fields"])

        nativo = client.get(f"/api/v1/ui/recupero-crediti/{posizione.id}/conteggio").get_json()
        calcolo = client.post("/api/assistente/context", json={"question": voce["actions"][0]["prompt"]}).get_json()
        scheda = calcolo["lex_unified_chat"]["renderer_blocks"][0]
        campi = {campo["label"]: campo["value"] for campo in scheda["fields"]}
        from pct.formatting import format_euro_it

        assert campi["Data di conteggio"] == nativo["al"]
        assert campi["Totale"] == format_euro_it(nativo["totale"])
        assert campi["Indennizzo forfettario"] == format_euro_it(nativo["indennizzo_forfettario"])

        archivio = ArchivioRecupero.accanto_a(paths["CONFIG_STUDIO_DB"])
        apertura = next(azione["prompt"] for azione in voce["actions"] if azione["label"] == "Prepara apertura fascicolo")
        proposta = client.post("/api/assistente/context", json={"question": apertura}).get_json()
        conferma = proposta["lex_unified_chat"]["renderer_blocks"][-1]["items"][-1]["prompt"]
        assert not archivio.get(posizione.id).fascicolo_id
        aperto = client.post("/api/assistente/context", json={"question": conferma}).get_json()
        assert "Fascicoli aperti: 1" in aperto["answer"]
        fid = archivio.get(posizione.id).fascicolo_id
        assert fid
        ripetuta = client.post("/api/assistente/context", json={"question": conferma}).get_json()
        assert "conferma non è più valida" in ripetuta["answer"]
        assert archivio.get(posizione.id).fascicolo_id == fid

        preparazione = f"Prepara le bozze di diffida per la posizione di recupero crediti id {posizione.id}"
        bozza = client.post("/api/assistente/context", json={"question": preparazione}).get_json()
        conferma = bozza["lex_unified_chat"]["renderer_blocks"][-1]["items"][-1]["prompt"]
        assert not archivio.get(posizione.id).eventi
        esito = client.post("/api/assistente/context", json={"question": conferma}).get_json()
        assert "Bozze create nei fascicoli: 1." in esito["answer"]
        evento, = archivio.get(posizione.id).eventi
        assert evento.nota.startswith("Bozza diffida creata (")
        assert evento.nota != "Bozza diffida creata ()"
        azioni = esito["lex_unified_chat"]["renderer_blocks"][0]["items"]
        editor = next(azione["href"] for azione in azioni if azione["label"].startswith("Apri la bozza"))
        assert fid in editor
        assert evento.nota.removesuffix(")").rsplit("(", 1)[-1] in editor
        assert client.get(editor).status_code == 200
        ripetuta = client.post("/api/assistente/context", json={"question": conferma}).get_json()
        assert "conferma non è più valida" in ripetuta["answer"]

        registrata = archivio.get(posizione.id)
        registrata.stato = "ricorso_depositato"
        archivio.salva([registrata])
        avanzamento = f"Avanza la posizione di recupero crediti id {posizione.id} a stato decreto_emesso il 2026-09-10"
        for non_valida, atteso in (
            (avanzamento.replace("2026-09-10", "2026-02-31"), "data valida per l’evento"),
            (avanzamento.replace("2026-09-10", "2099-12-01"), "non può essere futura"),
            (avanzamento.replace("decreto_emesso", "sconosciuto"), "passaggio di stato non è ammesso"),
        ):
            rifiutata = client.post("/api/assistente/context", json={"question": non_valida}).get_json()
            assert atteso in rifiutata["answer"]
        assert archivio.get(posizione.id).stato == "ricorso_depositato"
        anteprima = client.post("/api/assistente/context", json={"question": avanzamento}).get_json()
        scheda, azioni = anteprima["lex_unified_chat"]["renderer_blocks"]
        assert any("Notifica del decreto" in campo["label"] for campo in scheda["fields"])
        assert archivio.get(posizione.id).stato == "ricorso_depositato"
        conferma = azioni["items"][-1]["prompt"]
        discordante = conferma.replace("avanzamento posizioni", "generazione bozze")
        rifiutata = client.post("/api/assistente/context", json={"question": discordante}).get_json()
        assert "non corrisponde all’azione proposta" in rifiutata["answer"]
        assert archivio.get(posizione.id).stato == "ricorso_depositato"
        aggiornata = client.post("/api/assistente/context", json={"question": conferma}).get_json()
        assert "Posizioni aggiornate: 1. Scadenze registrate: 1." in aggiornata["answer"]
        assert archivio.get(posizione.id).stato == "decreto_emesso"
        from pct.scadenziario import GestioneScadenziario

        scadenziario = GestioneScadenziario(paths["SCADENZIARIO_DB"], studio_db=StudioDB.get(paths["STUDIO_DB"]))
        scadenza, = [voce for voce in scadenziario.tutte(solo_aperte=False) if voce.id_fascicolo == fid]
        assert scadenza.note.startswith(f"RECUPERO:{posizione.id}:")


def test_assistente_importa_csv_recupero_crediti_archiviato(tmp_path: Path):
    from pct.clienti import GestioneClienti
    from pct.fascicoli import GestioneFascicoli, TipoDocumento, TipoFascicolo
    from pct.recupero_crediti.archivio import ArchivioRecupero
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    db = StudioDB.get(paths["STUDIO_DB"])
    creditore = next(iter(GestioneClienti(db_path=paths["CLIENTI_DB"], studio_db=db).tutti()))
    fascicoli = GestioneFascicoli(
        db_path=paths["FASCICOLI_DB"], documents_dir=paths["FASCICOLI_DOCS"], studio_db=db,
    )
    pratica = fascicoli.nuovo("Importazione CSV", TipoFascicolo.CIVILE, id_cliente=creditore.id)
    file = fascicoli.aggiungi_documento(
        pratica.id, "Debitori.csv", TipoDocumento.ALTRO,
        b"Debitore;Importo;Data fattura\nDebitore prova;120;2020-01-03\nIncompleto;;2020-01-03\n",
    )
    archivio = ArchivioRecupero.accanto_a(paths["CONFIG_STUDIO_DB"])
    domanda = (
        f"Importa il CSV di recupero crediti documento id {file.id} del fascicolo id {pratica.id} "
        f"per il creditore id {creditore.id}; lotto Prova CSV"
    )
    with app.test_client() as client:
        _login(client, studio, admin)

        def chat(testo):
            return client.post("/api/assistente/context", json={"question": testo}).get_json()

        assert "fascicolo richiesto non è disponibile" in chat(
            domanda.replace(f"del fascicolo id {pratica.id}", "del fascicolo id inesistente"),
        )["answer"]
        assert "creditore non è disponibile" in chat(
            domanda.replace(f"per il creditore id {creditore.id}", "per il creditore id inesistente"),
        )["answer"]
        assert "Indica un documento CSV archiviato" in chat(
            domanda.replace(f"documento id {file.id}", "documento id inesistente"),
        )["answer"]
        assert not archivio.tutte()

        proposta = chat(domanda)
        scheda, azioni = proposta["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "Righe da correggere", "value": "1"} in scheda["fields"]
        assert not archivio.tutte()
        conferma = azioni["items"][0]["prompt"]
        percorso = fascicoli.percorso_documento(pratica.id, file.id)
        originale = percorso.read_bytes()
        percorso.write_bytes(originale + b"\n")
        assert "documento o l’anagrafica del creditore è cambiata" in chat(conferma)["answer"]
        assert not archivio.tutte()
        percorso.write_bytes(originale)
        conferma = chat(domanda)["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]["prompt"]
        importata = chat(conferma)
        assert "Posizioni importate: 1." in importata["answer"]
        lotto = chat(importata["lex_unified_chat"]["renderer_blocks"][0]["items"][0]["prompt"])
        assert lotto["lex_unified_chat"]["renderer_blocks"][1]["title"] == "Debitore prova"
        posizione, = archivio.tutte()
        assert posizione.lotto == "Prova CSV"
        assert posizione.capitale == 120
        assert posizione.creditore_id == creditore.id
        assert "conferma non è più valida" in chat(conferma)["answer"]


def test_assistente_calcola_compensi_per_procedimento_e_fase(tmp_path: Path):
    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    parametri = {
        "area": "Civile di cognizione", "procedimento": "civile_cognizione_primo_grado",
        "fasi": ["Fase di studio"], "valore_controversia": "30000", "complessita": "media",
    }
    domanda = (
        "Calcola i compensi forensi; area=Civile di cognizione; procedimento=civile_cognizione_primo_grado"
        "; fasi=Fase di studio; valore=30000; complessità=media"
    )
    with app.test_client() as client:
        _login(client, studio, admin)
        nativo = client.post("/api/v1/ui/compensi-forensi/calcola", json=parametri).get_json()
        esito = client.post("/api/assistente/context", json={"question": domanda}).get_json()
        assert "lex_unified_chat" in esito, esito.get("answer")
        scheda = esito["lex_unified_chat"]["renderer_blocks"][0]
        campi = {riga["label"]: riga["value"] for riga in scheda["fields"]}
        assert campi["Tabella"].startswith("A2 ")
        assert campi["Scaglione"] == "Da € 26.000 a € 52.000"
        for riga in nativo["result"]["economic"]["rows"]:
            assert campi[riga["label"]] == riga["value"]
        dettaglio = esito["lex_unified_chat"]["renderer_blocks"][1]
        assert dettaglio["title"] == "Dettaglio per fase e livello"
        righe = {riga["label"]: riga["value"] for riga in dettaglio["fields"]}
        for riga in nativo["result"]["table"]["rows"]:
            assert all(importo in righe[riga["label"]] for importo in riga["values"].values())

        catalogo = client.get("/api/v1/ui/compensi-forensi").get_json()["parameters"]
        consulta = client.post("/api/assistente/context", json={
            "question": "Mostra il catalogo dei compensi forensi",
        }).get_json()
        aree = consulta["lex_unified_chat"]["renderer_blocks"][0]["items"]
        assert [area["label"] for area in aree] == [area["label"] for area in catalogo["areas"]]
        civile = next(area["prompt"] for area in aree if area["label"] == "Civile di cognizione")
        dettaglio = client.post("/api/assistente/context", json={"question": civile}).get_json()
        campi = {riga["label"]: riga["value"] for riga in dettaglio["lex_unified_chat"]["renderer_blocks"][0]["fields"]}
        for procedimento in catalogo["proceedings"]:
            if procedimento["area"] == "Civile di cognizione":
                assert campi[procedimento["label"]] == procedimento["value"]
        assert "studio" in campi["Fasi"].lower()

        nome_procedimento = next(voce["label"] for voce in catalogo["proceedings"]
                                  if voce["value"] == parametri["procedimento"])
        per_etichetta = domanda.replace(parametri["procedimento"], nome_procedimento)
        per_etichetta = per_etichetta.replace("Civile di cognizione", "civile di cognizione").replace("=media", "=Media")
        risultato = client.post("/api/assistente/context", json={"question": per_etichetta}).get_json()
        assert risultato["lex_unified_chat"]["renderer_blocks"] == esito["lex_unified_chat"]["renderer_blocks"]


def test_assistente_analizza_estratto_conto_archiviato(tmp_path: Path, monkeypatch):
    from io import BytesIO

    from lex import fascicolo_accesso
    from pct.auth import Utente
    from pct.fascicoli import GestioneFascicoli, TipoDocumento, TipoFascicolo
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    fascicoli = GestioneFascicoli(
        db_path=paths["FASCICOLI_DB"], documents_dir=paths["FASCICOLI_DOCS"], studio_db=StudioDB.get(paths["STUDIO_DB"]),
    )
    pratica = fascicoli.nuovo("Riconciliazione di prova", TipoFascicolo.CIVILE)
    csv = b"Data;Descrizione;Importo\n01/08/2026;Bonifico di prova;1220,50\n03/08/2026;Addebito di prova;-237,00\n"
    fonte = fascicoli.aggiungi_documento(pratica.id, "Estratto.csv", TipoDocumento.ALTRO, csv)
    with app.test_client() as client:
        _login(client, studio, admin)
        nativo = client.post("/prima-nota/riconciliazione/analizza",
                            data={"estratto": (BytesIO(csv), "Estratto.csv")}).get_json()
        domanda = f"Analizza l’estratto conto documento id {fonte.id} del fascicolo id {pratica.id}"
        risposta = client.post("/api/assistente/context", json={"question": domanda}).get_json()
        assert "lex_unified_chat" in risposta, risposta.get("answer")
        *voci, azioni = risposta["lex_unified_chat"]["renderer_blocks"]
        assert [voce["title"] for voce in voci] == [proposta["riga"]["descrizione"] for proposta in nativo["proposte"]]
        for voce, proposta in zip(voci, nativo["proposte"]):
            assert {"label": "ID riga", "value": proposta["riga"]["id"]} in voce["fields"]
            assert {"label": "Esito", "value": "Nuovo movimento"} in voce["fields"]
        assert azioni["items"][0]["href"] == "/prima-nota#riconciliazione-bancaria"

        def lex(question):
            response = client.post("/api/assistente/context", json={"question": question})
            assert response.status_code == 200
            return response.get_json()["answer"]

        apertura = client.post("/api/assistente/context", json={
            "question": "Apri la riconciliazione bancaria in Prima nota",
        }).get_json()
        [pannello] = apertura["lex_unified_chat"]["renderer_blocks"]
        assert pannello["items"][0]["href"] == "/prima-nota#riconciliazione-bancaria"
        permesso = Utente.ha_permesso
        with monkeypatch.context() as limitato:
            limitato.setattr(Utente, "ha_permesso", lambda utente, chiave:
                             chiave != "fatturazione.scrivi" and permesso(utente, chiave))
            assert "non consente di analizzare estratti conto" in lex(domanda)
        with monkeypatch.context() as limitato:
            limitato.setattr(Utente, "ha_permesso", lambda utente, chiave:
                             chiave != "fascicoli.leggi" and permesso(utente, chiave))
            assert "non consente di consultare il fascicolo" in lex(domanda)

        assert "Il fascicolo richiesto non è disponibile" in lex(domanda.replace(pratica.id, "inesistente"))
        assert "Indica un estratto conto CSV" in lex(domanda.replace(fonte.id, "inesistente"))
        assert "disponibili in 1 pagine" in lex(domanda + " pagina 2")
        percorso = fascicoli.percorso_documento(pratica.id, fonte.id)
        originale = percorso.read_bytes()
        conferma_superata = voci[0]["actions"][0]["prompt"]
        try:
            percorso.write_bytes(csv + b"\n")
            assert "L’estratto conto è cambiato" in lex(conferma_superata)
            assert not client.get("/api/v1/ui/prima-nota").get_json()["movimenti"]
        finally:
            percorso.write_bytes(originale)

        protocollo = client.get("/api/v1/ui/prima-nota").get_json()["writeProtocol"]
        dati = {"data": "2026-08-01", "tipo": "INCASSO", "importo": 1220.50,
                "categoria": "onorari", "metodo": "banca", "causale": "Causale movimento riservato",
                "fascicoloId": pratica.id}
        if protocollo["persistentCommands"]:
            dati.update(expectedRevision=protocollo["revision"], commandKey="prova-estratto-conto")
        creata = client.post("/prima-nota/registra", json=dati).get_json()
        assert creata["ok"], creata
        analisi = client.post("/api/assistente/context", json={"question": domanda}).get_json()
        scheda = analisi["lex_unified_chat"]["renderer_blocks"][0]
        assert {"label": "Esito", "value": "Abbinamento proposto"} in scheda["fields"]
        conferma = scheda["actions"][0]["prompt"]
        with monkeypatch.context() as m:
            m.setattr(fascicolo_accesso, "fascicolo_accessibile", lambda _: False)
            riservata = client.post("/api/assistente/context", json={"question": domanda}).get_json()
            assert "Causale movimento riservato" not in repr(riservata)
            scheda_riservata = riservata["lex_unified_chat"]["renderer_blocks"][0]
            assert {"label": "Esito", "value": "Da verificare in Prima nota"} in scheda_riservata["fields"]
            assert not scheda_riservata["actions"]
            assert "La proposta non è più disponibile" in lex(conferma)
        esito = client.post("/api/assistente/context", json={"question": conferma}).get_json()
        assert "Movimento riconciliato" in esito["answer"]
        ripetuta = client.post("/api/assistente/context", json={"question": conferma}).get_json()
        assert "conferma non è più valida" in ripetuta["answer"]

        pagamento = analisi["lex_unified_chat"]["renderer_blocks"][1]
        assert {"label": "Categoria proposta", "value": "Altri pagamenti"} in pagamento["fields"]
        nuova = pagamento["actions"][0]["prompt"]
        salvata = client.post("/api/assistente/context", json={"question": nuova}).get_json()
        assert "Movimento bancario registrato e riconciliato" in salvata["answer"]
        ripetuta = client.post("/api/assistente/context", json={"question": nuova}).get_json()
        assert "conferma non è più valida" in ripetuta["answer"]
        riletta = client.post("/api/assistente/context", json={"question": domanda}).get_json()
        for voce in riletta["lex_unified_chat"]["renderer_blocks"][:2]:
            assert {"label": "Esito", "value": "Già riconciliato"} in voce["fields"]
            assert not voce["actions"]


def test_assistente_registra_movimento_manual_prima_nota(tmp_path: Path):
    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    with app.test_client() as client:
        _login(client, studio, admin)

        def chat(testo):
            return client.post("/api/assistente/context", json={"question": testo}).get_json()

        domanda = 'Registra un incasso in Prima nota di 45,50 euro il 2026-10-21 categoria "onorari" causale "Prova Lex"'
        for non_valida, atteso in (
            (domanda.replace("45,50", "0,00"), "importo positivo"),
            (domanda.replace("2026-10-21", "31/02/2026"), "data valida"),
            (domanda.replace('"onorari"', '"categoria inesistente"'), "Valore di categoria assente"),
            (domanda + ' causale "Duplicata"', "ciascun campo una sola volta"),
            (domanda + ' campo sconosciuto "Valore"', "Indica importo e data"),
        ):
            assert atteso in chat(non_valida)["answer"]
        assert not client.get("/api/v1/ui/prima-nota").get_json()["movimenti"]
        proposta = chat(domanda)
        assert not client.get("/api/v1/ui/prima-nota").get_json()["movimenti"]
        azioni = proposta["lex_unified_chat"]["renderer_blocks"][-1]["items"]
        conferma = next(azione["prompt"] for azione in azioni if azione.get("requires_confirmation"))
        esito = chat(conferma)
        assert "Movimento registrato in Prima nota." in esito["answer"]
        movimento, = client.get("/api/v1/ui/prima-nota").get_json()["movimenti"]
        assert movimento["causale"] == "Prova Lex"
        assert "conferma non è più valida" in chat(conferma)["answer"]
        assert len(client.get("/api/v1/ui/prima-nota").get_json()["movimenti"]) == 1

        periodo = "dal 21/10/2026 al 21/10/2026"
        nativo = client.get("/api/v1/ui/prima-nota?dal=2026-10-21&al=2026-10-21&categoria=onorari").get_json()
        riepilogo = chat(f"Mostra il riepilogo della prima nota {periodo}; categoria onorari")
        blocchi = riepilogo["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "Incassi", "value": nativo["filteredSummary"]["incassiLabel"]} in blocchi[1]["fields"]
        assert blocchi[2]["title"] == "Totali per categoria"
        filtrato = chat(f"Mostra gli incassi in prima nota {periodo}; categoria onorari")
        scheda = next(blocco for blocco in filtrato["lex_unified_chat"]["renderer_blocks"] if "Prova Lex" in blocco["title"])
        assert {"label": "ID movimento", "value": movimento["id"]} in scheda["fields"]
        esportazione = chat(f"Esporta gli incassi in prima nota {periodo}; categoria onorari")
        collegamento = esportazione["lex_unified_chat"]["renderer_blocks"][0]["items"][0]["href"]
        csv = client.get(collegamento)
        assert csv.status_code == 200 and csv.mimetype == "text/csv"
        assert "Prova Lex" in csv.get_data(as_text=True)

        from urllib.parse import parse_qs, urlsplit

        for limite, chiave, valore in (
            ("dal 21/10/2026", "dal", "2026-10-21"),
            ("fino al 21/10/2026", "al", "2026-10-21"),
        ):
            lista = chat(f"Mostra gli incassi in prima nota {limite}; categoria onorari")
            blocchi = lista["lex_unified_chat"]["renderer_blocks"]
            voce = next(blocco for blocco in blocchi if "Prova Lex" in blocco.get("title", ""))
            assert {"label": "ID movimento", "value": movimento["id"]} in voce["fields"]
            esporta = chat(f"Esporta gli incassi in prima nota {limite}; categoria onorari")
            href = esporta["lex_unified_chat"]["renderer_blocks"][0]["items"][0]["href"]
            parametri = parse_qs(urlsplit(href).query)
            assert parametri[chiave] == [valore]
            assert ({"dal", "al"} & parametri.keys()) == {chiave}
            dati = client.get(href)
            assert dati.status_code == 200 and dati.mimetype == "text/csv"
            assert dati.get_data() == csv.get_data()
        assert "Non risultano movimenti" in chat("Mostra gli incassi in prima nota fino al 20/10/2026")["answer"]
        assert "1 pagine" in chat(f"Mostra gli incassi in prima nota {periodo} pagina 2")["answer"]
        assert "Non risultano movimenti" in chat(f"Mostra i pagamenti in prima nota {periodo}")["answer"]
        assert "movimenti da riconciliare" in repr(chat("Mostra i movimenti da riconciliare in prima nota").get("lex_unified_chat"))
        assert "una sola categoria" in chat("Mostra la prima nota; categoria onorari; categoria spese")["answer"]
        assert "non corrisponde" in chat("Mostra la prima nota; metodo inesistente")["answer"]
        assert "deve precedere" in chat("Mostra la prima nota dal 22/10/2026 al 21/10/2026")["answer"]
        assert "Non ho trovato" in chat("Mostra il movimento di prima nota ID inesistente")["answer"]
        assert "Non ho trovato" in chat("Mostra il movimento di prima nota per riga estratto conto ID inesistente")["answer"]
        assert "Indica il periodo" in chat("Esporta la prima nota CSV a ottobre")["answer"]
        assert "Indica date valide" in chat("Mostra la prima nota dal 31/02/2026 al 21/10/2026")["answer"]
        banca = chat("Mostra la prima nota; metodo bonifico")["lex_unified_chat"]["renderer_blocks"]
        assert banca[-1]["items"][-1]["href"] == "/prima-nota?metodo=banca"
        assert any("Prova Lex" in blocco["title"] for blocco in banca)
        assert "Non ho trovato" in chat('Storna il movimento di prima nota ID inesistente motivo "Verifica"')["answer"]
        assert "massimo 250 caratteri" in chat(f'Storna il movimento di prima nota ID {movimento["id"]} motivo "' + "x" * 251 + '"')["answer"]
        assert "data corrente" in chat(f'Storna il movimento di prima nota ID {movimento["id"]} in data 2026-10-22 motivo "Verifica"')["answer"]

        richiesta_storno = f'Storna il movimento di Prima nota id {movimento["id"]} motivo "Correzione di prova"'
        proposta = chat(richiesta_storno)
        azioni = proposta["lex_unified_chat"]["renderer_blocks"][-1]["items"]
        conferma = next(azione["prompt"] for azione in azioni if azione.get("requires_confirmation"))
        assert len(client.get("/api/v1/ui/prima-nota").get_json()["movimenti"]) == 1
        assert "Storno registrato" in chat(conferma)["answer"]
        assert "già stornato" in chat(richiesta_storno)["answer"]
        movimenti = client.get("/api/v1/ui/prima-nota").get_json()["movimenti"]
        originali = {voce["id"]: voce for voce in movimenti}
        assert originali[movimento["id"]]["causale"] == "Prova Lex"
        storno, = [voce for voce in movimenti if voce["stornoDi"] == movimento["id"]]
        assert "Correzione di prova" in storno["note"]
        dettaglio = chat(f"Leggi il movimento di Prima nota id {storno['id']}")
        scheda = dettaglio["lex_unified_chat"]["renderer_blocks"][0]
        assert {"label": "Storno di", "value": movimento["id"]} in scheda["fields"]
        originale = next(azione["prompt"] for azione in scheda["actions"] if azione["label"] == "Leggi il movimento originale")
        assert "Prova Lex" in chat(originale)["lex_unified_chat"]["renderer_blocks"][0]["title"]
        assert "conferma non è più valida" in chat(conferma)["answer"]


def test_lex_elimina_selezione_clienti_solo_dopo_conferma(tmp_path: Path, monkeypatch):
    from pct.clienti import GestioneClienti, TipoCliente
    from pct.fascicoli import GestioneFascicoli, TipoFascicolo
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    db = StudioDB.get(paths["STUDIO_DB"])
    clienti = GestioneClienti(db_path=paths["CLIENTI_DB"], studio_db=db)
    primo = clienti.nuovo(TipoCliente.PERSONA_FISICA, nome="Primo", cognome="Collaudo")
    secondo = clienti.nuovo(TipoCliente.PERSONA_FISICA, nome="Secondo", cognome="Collaudo")
    protetto = next(voce for voce in clienti.tutti() if voce.nome_completo == "Moscato Marco")
    fascicoli = GestioneFascicoli(db_path=paths["FASCICOLI_DB"], documents_dir=paths["FASCICOLI_DOCS"], studio_db=db)
    fascicoli.nuovo("Pratica collegata", TipoFascicolo.CIVILE, id_cliente=protetto.id)

    with app.test_client() as client:
        _login(client, studio, admin)

        def chat(testo):
            risposta = client.post("/api/assistente/chat", json={"messages": [{"role": "user", "content": testo}]})
            assert risposta.status_code == 200
            evento = next(riga for riga in risposta.get_data(as_text=True).splitlines() if riga.startswith("data: {"))
            return json.loads(evento[6:])["payload"]

        def ids_correnti():
            return {voce["id"] for voce in client.get("/api/v1/ui/clienti").get_json()["items"]}

        assert "ha fascicoli collegati" in chat(f"Elimina i clienti ID {primo.id}, ID {protetto.id}")["answer"]
        selezione = {primo.id, secondo.id}
        assert "almeno due ID cliente distinti" in chat(f"Elimina i clienti ID {primo.id}, ID {primo.id}")["answer"]
        assert "non è accessibile" in chat(f"Elimina i clienti ID {primo.id}, ID inesistente")["answer"]

        def prepara():
            proposta = chat(f"Elimina i clienti ID {primo.id}, ID {secondo.id}")
            assert selezione <= ids_correnti()
            return proposta["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]["prompt"]

        precedente = prepara()
        clienti.aggiorna_recapiti(secondo.id, email="cambiato@example.test")
        assert "scheda cliente è cambiata" in chat(precedente)["answer"]
        durante_scrittura = prepara()
        elimina_selezione = GestioneClienti.elimina_schede

        def aggiorna_prima_della_transazione(archivio, ids, **opzioni):
            GestioneClienti(db_path=paths["CLIENTI_DB"], studio_db=db).aggiorna_recapiti(
                secondo.id, email="aggiornamento.concorrente@example.test",
            )
            return elimina_selezione(archivio, ids, **opzioni)

        with monkeypatch.context() as concorrente:
            concorrente.setattr(GestioneClienti, "elimina_schede", aggiorna_prima_della_transazione)
            assert "aggiornata da un altro utente" in chat(durante_scrittura)["answer"]
        assert selezione <= ids_correnti()

        conferma = prepara()
        discordante = conferma.replace("anagrafica clienti", "anagrafica cliente")
        assert "non corrisponde al numero di schede" in chat(discordante)["answer"]
        assert selezione <= ids_correnti()
        assert "2 schede cliente eliminate" in chat(conferma)["answer"]
        assert ids_correnti() == {protetto.id}
        assert "non è più valida" in chat(conferma)["answer"]
        assert "una sola scheda cliente" in chat("Elimina il cliente Nome inesistente")["answer"]
        singolo = GestioneClienti(db_path=paths["CLIENTI_DB"], studio_db=db).nuovo(
            TipoCliente.PERSONA_FISICA, nome="Singolo", cognome="Collaudo",
        )
        proposta = chat(f"Elimina il cliente ID {singolo.id}")
        azione = proposta["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]
        assert singolo.id in ids_correnti()
        assert "Scheda cliente eliminata" in chat(azione["prompt"])["answer"]
        assert ids_correnti() == {protetto.id}


def test_lex_crea_cliente_e_rilegge_anagrafica(tmp_path: Path):
    from pct.fascicoli import GestioneFascicoli, TipoFascicolo
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    with app.test_client() as client:
        _login(client, studio, admin)

        def chat(testo):
            risposta = client.post("/api/assistente/chat", json={"messages": [{"role": "user", "content": testo}]})
            assert risposta.status_code == 200
            evento = next(riga for riga in risposta.get_data(as_text=True).splitlines() if riga.startswith("data: {"))
            return json.loads(evento[6:])["payload"]

        def elenco():
            return client.get("/api/v1/ui/clienti").get_json()["items"]

        domanda = (
            "Crea un nuovo cliente Nome Alba; Cognome Verifica; Email alba@example.test; PEC alba@pec.example.test; "
            "Codice fiscale VRFLBA80A41H501R; Residenza Via Verifica, 14, 00100 Roma (RM); "
            "Tipo documento Passaporto; Numero documento P-COLLAUDO"
        )
        for variazione, messaggio in (
            ("; Tipo inesistente", "tipo Persona fisica o Persona giuridica"),
            ("; Tipo Persona giuridica", "indica la ragione sociale"),
            ("; Codice fiscale rappresentante invalido", "codice fiscale del rappresentante non è valido"),
        ):
            assert messaggio in chat(domanda + variazione)["answer"]
        assert "tipo di documento non corrisponde" in chat(domanda.replace("Passaporto", "Sconosciuto"))["answer"]
        assert "Indica almeno un dato del documento" in chat(domanda.removesuffix("; Numero documento P-COLLAUDO"))["answer"]
        assert "via, civico e CAP" in chat(domanda.replace("Via Verifica, 14, 00100 Roma (RM)", "Senza civico"))["answer"]
        proposta = chat(domanda)
        assert not any(voce["name"] == "Verifica Alba" for voce in elenco())
        comando = proposta["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]
        confermata = chat(comando)
        assert "aggiunto all’anagrafica" in confermata["answer"]
        scheda = confermata["lex_unified_chat"]["renderer_blocks"][0]
        id_cliente = scheda["fields"][0]["value"]
        voce = next(voce for voce in elenco() if voce["id"] == id_cliente)
        assert voce["email"] == "alba@example.test" and voce["pec"] == "alba@pec.example.test"
        lettura = chat(scheda["actions"][0]["prompt"])
        assert "P-COLLAUDO" in json.dumps(lettura)
        paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
        db = StudioDB.get(paths["STUDIO_DB"])
        fascicoli = GestioneFascicoli(db_path=paths["FASCICOLI_DB"], documents_dir=paths["FASCICOLI_DOCS"], studio_db=db)
        fascicoli.nuovo(
            "Pratica Verifica", TipoFascicolo.CIVILE, id_cliente=id_cliente, nome_cliente=voce["name"],
            numero_rg="68", anno_rg=2026, tribunale="Tribunale di Roma",
        )
        azione_procura = next(voce["prompt"] for voce in scheda["actions"] if voce["label"] == "Prepara una procura alle liti")
        procura = chat(azione_procura + ", RG 68/2026 presso il Tribunale di Roma")["answer"]
        assert "Anteprima della procura" in procura
        assert "VRFLBA80A41H501R" in procura and "Via Verifica" in procura

        assert "corrisponde già" in chat(domanda)["answer"]


def test_lex_procura_societaria_usa_anagrafica_e_rappresentante(tmp_path: Path):
    from io import BytesIO
    from zipfile import ZipFile

    from pct.fascicoli import GestioneFascicoli, TipoFascicolo
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    with app.test_client() as client:
        _login(client, studio, admin)

        def chat(testo):
            risposta = client.post("/api/assistente/chat", json={"messages": [{"role": "user", "content": testo}]})
            assert risposta.status_code == 200
            evento = next(riga for riga in risposta.get_data(as_text=True).splitlines() if riga.startswith("data: {"))
            return json.loads(evento[6:])["payload"]

        proposta = chat(
            "Crea un nuovo cliente Ragione sociale Società Verifica Lex; Partita IVA 00001234566; "
            "Rappresentante legale Alba Verifica; Codice fiscale rappresentante VRFLBA80A41H501R; "
            "Sede legale Via Verifica, 14, 00100 Roma (RM)"
        )
        conferma = proposta["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]
        creata = chat(conferma)
        assert "aggiunto all’anagrafica" in creata["answer"]
        id_cliente = creata["lex_unified_chat"]["renderer_blocks"][0]["fields"][0]["value"]
        paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
        db = StudioDB.get(paths["STUDIO_DB"])
        fascicoli = GestioneFascicoli(db_path=paths["FASCICOLI_DB"], documents_dir=paths["FASCICOLI_DOCS"], studio_db=db)
        fascicolo = fascicoli.nuovo(
            "Pratica societaria Lex", TipoFascicolo.CIVILE, id_cliente=id_cliente, nome_cliente="Società Verifica Lex",
            numero_rg="68", anno_rg=2026, tribunale="Tribunale di Roma",
        )
        anteprima = chat(
            "Genera una procura alle liti per la cliente Società Verifica Lex con partita IVA 00001234566, "
            "RG 68/2026 presso il Tribunale di Roma"
        )["answer"]
        assert "Anteprima della procura" in anteprima
        for dato in ("Società Verifica Lex", "Alba Verifica", "00001234566", "Via Verifica", "68/2026"):
            assert dato in anteprima
        discordante = chat(
            "Genera una procura alle liti per la cliente Società Verifica Lex con partita IVA 00001234567, "
            "RG 68/2026 presso il Tribunale di Roma"
        )["answer"]
        assert "Anteprima della procura" not in discordante
        assert "Alba Verifica" not in discordante
        assert not fascicoli.get(fascicolo.id).documenti
        preparazione = chat(f"Salva la bozza di procura nel fascicolo ID {fascicolo.id}")
        blocchi = preparazione["lex_unified_chat"]["renderer_blocks"]
        assert "Alba Verifica" in blocchi[0]["text"]
        conferma = blocchi[1]["actions"][0]["prompt"]
        salvata = chat(conferma)
        assert "Procura salvata come bozza modificabile" in salvata["answer"]
        elenco_prompt = salvata["lex_unified_chat"]["renderer_blocks"][0]["items"][1]["prompt"]
        [scheda] = chat(elenco_prompt)["lex_unified_chat"]["renderer_blocks"]
        id_documento = next(campo["value"] for campo in scheda["fields"] if campo["label"] == "ID documento")
        scaricato = client.get(f"/fascicoli/{fascicolo.id}/documenti/{id_documento}/scarica")
        assert scaricato.status_code == 200
        with ZipFile(BytesIO(scaricato.data)) as docx:
            testo = docx.read("word/document.xml").decode("utf-8")
        for dato in ("Società Verifica Lex", "Alba Verifica", "00001234566", "Via Verifica", "68/2026"):
            assert dato in testo

        bozza_precedente = chat(f"Salva la bozza di procura nel fascicolo ID {fascicolo.id}")
        conferma_precedente = bozza_precedente["lex_unified_chat"]["renderer_blocks"][1]["actions"][0]["prompt"]
        aggiorna = f'Aggiorna il legale rappresentante del cliente ID {id_cliente} a "Mario Rossi"'
        valido = aggiorna + " con codice fiscale RSSMRA80A01H501U"
        assert "non è accessibile in scrittura" in chat(valido.replace(id_cliente, "inesistente"))["answer"]
        assert "disponibile per le persone giuridiche" in chat(valido.replace(f"ID {id_cliente}", "Marco Moscato"))["answer"]
        assert "codice fiscale del rappresentante non è valido" in chat(aggiorna + " con CF NONVALIDO")["answer"]
        assert "Indica il nome del legale rappresentante" in chat(valido.replace("Mario Rossi", "  "))["answer"]
        proposta = chat(valido.replace(f"ID {id_cliente}", "Società Verifica Lex con partita IVA 00001234566"))
        [scheda_rappresentante] = proposta["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "Rappresentante registrato", "value": "Alba Verifica"} in scheda_rappresentante["fields"]
        assert {"label": "Nuovo rappresentante", "value": "Mario Rossi"} in scheda_rappresentante["fields"]
        conferma_rappresentante = scheda_rappresentante["actions"][0]["prompt"]
        assert "Legale rappresentante aggiornato" in chat(conferma_rappresentante)["answer"]
        assert "già registrato" in chat(valido)["answer"]
        assert "non è più valida" in chat(conferma_rappresentante)["answer"]
        assert "I dati della bozza sono cambiati" in chat(conferma_precedente)["answer"]

        nuova = chat(f"Salva la bozza di procura nel fascicolo ID {fascicolo.id}")
        anteprima, nuova_scheda = nuova["lex_unified_chat"]["renderer_blocks"]
        assert "Mario Rossi" in anteprima["text"] and "Alba Verifica" not in anteprima["text"]
        nuova_bozza = chat(nuova_scheda["actions"][0]["prompt"])
        assert "Procura salvata come bozza modificabile" in nuova_bozza["answer"]
        documenti = chat(elenco_prompt)["lex_unified_chat"]["renderer_blocks"]
        ids = {campo["value"] for voce in documenti for campo in voce["fields"] if campo["label"] == "ID documento"}
        assert id_documento in ids and len(ids) == 2
        altra = next(iter(ids - {id_documento}))
        nuova_copia = client.get(f"/fascicoli/{fascicolo.id}/documenti/{altra}/scarica").data
        with ZipFile(BytesIO(nuova_copia)) as docx:
            testo = docx.read("word/document.xml").decode("utf-8")
        assert "Mario Rossi" in testo and "Alba Verifica" not in testo
        assert client.get(f"/fascicoli/{fascicolo.id}/documenti/{id_documento}/scarica").data == scaricato.data



def test_lex_elenco_fatture_pagina_e_apre_documenti_filtrati(tmp_path: Path):
    from pct.clienti import GestioneClienti
    from pct.fascicoli import GestioneFascicoli, TipoFascicolo
    from pct.fatturazione import GestioneFatturazione, VoceParcella
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    db = StudioDB.get(paths["STUDIO_DB"])
    cliente = GestioneClienti(db_path=paths["CLIENTI_DB"], studio_db=db).tutti()[0]
    fascicoli = GestioneFascicoli(db_path=paths["FASCICOLI_DB"], documents_dir=paths["FASCICOLI_DOCS"], studio_db=db)
    primo = fascicoli.nuovo("Pratica inclusa", TipoFascicolo.CIVILE, id_cliente=cliente.id)
    secondo = fascicoli.nuovo("Pratica esclusa", TipoFascicolo.CIVILE, id_cliente=cliente.id)
    fatture = GestioneFatturazione(db_path=paths["FATTURAZIONE_DB"], studio_db=db)
    ids = {fatture.crea(
        id_cliente=cliente.id, id_fascicolo=primo.id, data_emissione="2026-12-01",
        voci=[VoceParcella(descrizione=f"Compenso {i}", prezzo_unitario=100, quantita=1)],
    ).id for i in range(9)}
    fatture.crea(id_cliente=cliente.id, id_fascicolo=secondo.id,
                 voci=[VoceParcella(descrizione="Escluso", prezzo_unitario=100, quantita=1)])

    with app.test_client() as client:
        _login(client, studio, admin)

        def chat(testo, **contesto):
            risposta = client.post("/api/assistente/chat", json={"messages": [{"role": "user", "content": testo}], **contesto})
            assert risposta.status_code == 200
            evento = next(riga for riga in risposta.get_data(as_text=True).splitlines() if riga.startswith("data: {"))
            return json.loads(evento[6:])["payload"]

        elenco = chat("Mostra i documenti di fatturazione in bozza", fascicolo_id=primo.id)
        assert "9. Pagina 1 di 2" in elenco["answer"]
        azioni = elenco["lex_unified_chat"]["renderer_blocks"][-1]["items"]
        pagina = next(voce["prompt"] for voce in azioni if voce["label"] == "Pagina successiva")
        seconda = chat(pagina)
        assert "9. Pagina 2 di 2" in seconda["answer"]
        scheda = seconda["lex_unified_chat"]["renderer_blocks"][0]
        dettaglio = scheda["actions"][0]["prompt"]
        assert dettaglio.split()[-1] in ids
        assert "Fattura" in str(chat(dettaglio))
        href = next(voce["href"] for voce in azioni if voce["label"] == "Esporta tutti i risultati in CSV")
        csv = client.get(href)
        assert csv.status_code == 200 and csv.mimetype == "text/csv"
        assert len(csv.get_data(as_text=True).strip().splitlines()) == 10

        from urllib.parse import parse_qs, urlsplit

        fatture.crea(
            id_cliente=cliente.id, id_fascicolo=primo.id, data_emissione="2026-11-30",
            voci=[VoceParcella(descrizione="Compenso precedente", prezzo_unitario=100, quantita=1)],
        )
        for periodo, chiave, valore, totale in (
            ("dal 01/12/2026", "data_da", "2026-12-01", 9),
            ("fino al 2026-11-30", "data_a", "2026-11-30", 1),
        ):
            filtro = f"documenti di fatturazione in bozza del fascicolo ID {primo.id} {periodo}"
            lista = chat(f"Mostra i {filtro}")
            assert f"visibili {totale}." in lista["answer"]
            link = lista["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]["href"]
            parametri = parse_qs(urlsplit(link).query)
            assert parametri[chiave] == [valore]
            assert ({"data_da", "data_a"} & parametri.keys()) == {chiave}
            export = chat(f"Esporta i {filtro} in CSV")
            link_csv = export["lex_unified_chat"]["renderer_blocks"][0]["items"][0]["href"]
            assert parse_qs(urlsplit(link_csv).query)[chiave] == [valore]
            risposta_csv = client.get(link_csv)
            assert risposta_csv.status_code == 200 and risposta_csv.mimetype == "text/csv"
            assert len(risposta_csv.get_data(as_text=True).strip().splitlines()) == totale + 1


def test_lex_inventario_documenti_filtra_e_pagina_nel_fascicolo_richiesto(tmp_path: Path):
    from pct.fascicoli import GestioneFascicoli, TipoDocumento, TipoFascicolo
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    fascicoli = GestioneFascicoli(
        db_path=paths["FASCICOLI_DB"], documents_dir=paths["FASCICOLI_DOCS"],
        studio_db=StudioDB.get(paths["STUDIO_DB"]),
    )
    richiesto = fascicoli.nuovo("Pratica richiesta", TipoFascicolo.CIVILE)
    altro = fascicoli.nuovo("Pratica diversa", TipoFascicolo.CIVILE)
    nomi = {f"Allegato {numero:02}.txt" for numero in range(9)}
    for nome in sorted(nomi | {"Relazione.txt"}):
        fascicoli.aggiungi_documento(richiesto.id, nome, TipoDocumento.ALTRO, nome.encode())
    estraneo = fascicoli.aggiungi_documento(altro.id, "Allegato 00.txt", TipoDocumento.ALTRO, b"Altro fascicolo")

    fascicoli.aggiungi_documento(
        richiesto.id, "Bozza modifica.docx", TipoDocumento.ATTO_GIUDIZIARIO, b"Bozza di collaudo",
        tags=["bozza-editor"], fonte_documento="TEMPLATE_ATTI_COMPILATORE",
    )
    fascicoli.aggiungi_documento(
        richiesto.id, "Bozza solo nel nome.txt", TipoDocumento.ALTRO, b"Documento ordinario",
        tags=["bozza-editor"],
    )

    with app.test_client() as client:
        _login(client, studio, admin)

        def chat(domanda):
            risposta = client.post("/api/assistente/context", json={"question": domanda, "fascicolo_id": altro.id})
            assert risposta.status_code == 200
            payload = risposta.get_json()
            assert payload["query_type"] == "inventario_documenti"
            return payload["lex_unified_chat"]["renderer_blocks"]

        comando = f'Elenca i documenti archiviati del fascicolo ID {richiesto.id} con nome contenente “ALLEGATO”'
        prima = chat(comando)
        successiva = next(a["prompt"] for b in prima for a in b.get("items", []) if a.get("label") == "Pagina successiva")
        seconda = chat(successiva)
        precedente = next(a["prompt"] for b in seconda for a in b.get("items", []) if a.get("label") == "Pagina precedente")

        schede = [b for b in prima + seconda if b["type"] == "client_card"]
        assert len(schede) == 9
        assert {b["title"] for b in schede} == nomi
        assert all(richiesto.id in a["href"] and estraneo.id not in a["href"]
                   for b in schede for a in b["actions"] if a.get("href"))
        assert [b["title"] for b in chat(precedente) if b["type"] == "client_card"] == [
            b["title"] for b in prima if b["type"] == "client_card"
        ]

        bozze = chat(f"Elenca i documenti in bozza del fascicolo ID {richiesto.id}")
        schede_bozze = [blocco for blocco in bozze if blocco["type"] == "client_card"]
        assert [scheda["title"] for scheda in schede_bozze] == ["Bozza modifica.docx"]
        scheda = schede_bozze[0]
        assert {"label": "Stato redazionale", "value": "Bozza"} in scheda["fields"]
        assert any(azione["label"] == "Apri la bozza nell’editor" for azione in scheda["actions"])


def test_lex_cerca_modello_per_codice_e_collega_la_scheda_del_catalogo(tmp_path: Path):
    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    from urllib.parse import unquote
    codice = "CIV_ORD_001"
    with app.test_client() as client:
        _login(client, studio, admin)
        risposta = client.post("/api/assistente/context", json={
            "question": f"Cerca nel catalogo atti il modello “{codice.lower()}”",
        })
        assert risposta.status_code == 200
        testo = risposta.get_json()["answer"]
        assert "Template atti compatibili: 1." in testo
        assert f"({codice})](/template-atti/catalogo?scheda={codice})" in unquote(testo)

        inesistente = client.post("/api/assistente/context", json={
            "question": "Cerca nel catalogo atti il modello “CIV_ORD_001_99999”",
        }).get_json()
        assert "Nessun modello corrispondente" in inesistente["answer"]
        assert "/template-atti/catalogo?scheda=" not in inesistente["answer"]


def test_lex_mostra_i_campi_della_scheda_compilazione_nativa(tmp_path: Path):
    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    with app.test_client() as client:
        _login(client, studio, admin)
        guida = client.get("/api/v1/ui/template-atti/catalogo/CIV_ORD_001/scheda-compilazione").get_json()["compilazione"]
        ricerca = client.post("/api/assistente/context", json={
            "question": "Cerca nel catalogo atti il modello “civ_ord_001”",
        }).get_json()
        azioni = [
            voce for blocco in ricerca["lex_unified_chat"]["renderer_blocks"]
            if blocco["type"] == "actions"
            for voce in blocco.get("items", [])
            if voce.get("label") == "Mostra scheda di compilazione · CIV_ORD_001"
        ]
        azione, = azioni
        risposta = client.post("/api/assistente/context", json={"question": azione["prompt"]}).get_json()
        assert risposta["query_type"] == "scheda_compilazione_modello"
        blocchi = risposta["lex_unified_chat"]["renderer_blocks"]
        schede = [blocco for blocco in blocchi if blocco["type"] == "client_card"]
        assert [scheda["title"] for scheda in schede] == [campo["etichetta"] for campo in guida["campi"]]
        assert [scheda["fields"][0]["value"] for scheda in schede] == [
            "Sì" if campo["obbligatorio"] else "No" for campo in guida["campi"]
        ]
        assert blocchi[-1]["items"][0]["href"] == "/template-atti/catalogo?scheda=CIV_ORD_001"


def test_lex_consulta_revisioni_guidate_dal_catalogo_nativo(tmp_path: Path):
    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    app.config["FEATURE_FLAGS"] = {"lex.legalSkills.enabled": True}
    domanda = "Mostra le aree di revisione guidata"
    with app.test_client() as client:
        _login(client, studio, admin)
        aree = client.get("/api/v1/legal-skills/packs").get_json()["packs"]
        esito = client.post("/api/assistente/context", json={"question": domanda}).get_json()
        schede = esito["lex_unified_chat"]["renderer_blocks"][:-1]
        assert [scheda["title"] for scheda in schede] == [area["name"] for area in aree]
        id_area = aree[0]["pack_id"]
        native = client.get(f"/api/v1/legal-skills/packs/{id_area}/skills").get_json()["skills"]
        comando = schede[0]["actions"][0]["prompt"]
        dettaglio = client.post("/api/assistente/context", json={"question": comando}).get_json()
        assert [scheda["title"] for scheda in dettaglio["lex_unified_chat"]["renderer_blocks"][:-1]] == [
            voce["name"] for voce in native
        ]
        app.config["FEATURE_FLAGS"] = {"lex.legalSkills.enabled": False}
        negato = client.post("/api/assistente/context", json={"question": domanda}).get_json()
        assert negato["query_type"] == "revisioni_guidate"
        assert not negato.get("lex_unified_chat")


def test_lex_legge_il_percorso_guidato_e_l_avanzamento_del_fascicolo(tmp_path: Path):
    from pct.fascicoli import GestioneFascicoli, TipoFascicolo
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path, multi_tenant=True)
    app.config["FEATURE_FLAGS"] = {"lex.legalSkills.enabled": True}
    base = "/api/v1/legal-skills/prompt-library/percorsi"
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    fascicolo = GestioneFascicoli(
        db_path=paths["FASCICOLI_DB"], documents_dir=paths["FASCICOLI_DOCS"],
        studio_db=StudioDB.get(paths["STUDIO_DB"]),
    ).nuovo("Pratica monitoria di prova", TipoFascicolo.CIVILE)
    with app.test_client() as client:
        _login(client, studio, admin)

        def chat(domanda):
            return client.post("/api/assistente/context", json={"question": domanda}).get_json()

        nativi = client.get(base).get_json()["percorsi"]
        elenco = chat("Mostra i percorsi guidati per procedimento")
        schede = elenco["lex_unified_chat"]["renderer_blocks"][:-1]
        assert [scheda["title"] for scheda in schede] == [percorso["nome"] for percorso in nativi]
        indice = next(i for i, percorso in enumerate(nativi) if percorso["percorso_id"] == "recupero_credito_monitorio")
        comando = schede[indice]["actions"][0]["prompt"]
        codice = nativi[indice]["percorso_id"]
        risorsa = f"{base}/{codice}?fascicolo={fascicolo.id}"
        assert client.get(risorsa).get_json()["percorso"]["passi"][0]["completato"] is False
        prima = chat(f"{comando} del fascicolo ID {fascicolo.id}")
        pulsante = next(voce for voce in prima["lex_unified_chat"]["renderer_blocks"][0]["actions"]
                        if voce["label"] == "Segna come completato")
        proposta = chat(pulsante["prompt"])
        azione = proposta["lex_unified_chat"]["renderer_blocks"][0]["items"][0]
        assert azione["requires_confirmation"]
        assert client.get(risorsa).get_json()["percorso"]["passi"][0]["completato"] is False
        esito = chat(azione["prompt"])
        assert esito["answer"] == "Passo completato."
        assert "non è più valida" in chat(azione["prompt"])["answer"]
        passi_nativi = client.get(risorsa).get_json()["percorso"]["passi"]
        assert passi_nativi[0]["completato"] is True

        aggiorna = esito["lex_unified_chat"]["renderer_blocks"][0]["items"][0]["prompt"]
        dettaglio = chat(aggiorna)
        passi = dettaglio["lex_unified_chat"]["renderer_blocks"][:-1]
        assert [passo["title"] for passo in passi] == [passo["nome"] for passo in passi_nativi]
        assert {"label": "Stato", "value": "Completato"} in passi[0]["fields"]
        assert {"label": "Stato", "value": "Da completare"} in passi[1]["fields"]
        assert passi_nativi[1]["nome"] in dettaglio["answer"]
        riapri = next(voce for voce in passi[0]["actions"] if voce["label"] == "Riapri il passo")
        riapertura = chat(riapri["prompt"])
        conferma = riapertura["lex_unified_chat"]["renderer_blocks"][0]["items"][0]["prompt"]
        assert chat(conferma)["answer"] == "Passo riaperto."
        assert client.get(risorsa).get_json()["percorso"]["passi"][0]["completato"] is False
        assert "Fascicolo non trovato" in chat(f"{comando} del fascicolo ID non-disponibile")["answer"]


def test_lex_cerca_e_mostra_una_richiesta_della_libreria_nativa(tmp_path: Path):
    from urllib.parse import quote

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    app.config["FEATURE_FLAGS"] = {"lex.legalSkills.enabled": True}
    base = "/api/v1/legal-skills/prompt-library/prompts"
    with app.test_client() as client:
        _login(client, studio, admin)
        attese = client.get(base, query_string={"q": "diffida", "limit": 12}).get_json()["prompts"]
        risultato = client.post("/api/assistente/context", json={
            "question": "Cerca nella libreria delle richieste “diffida”",
        }).get_json()
        schede = [b for b in risultato["lex_unified_chat"]["renderer_blocks"] if b["type"] == "client_card"]
        assert [scheda["title"] for scheda in schede] == [voce["titolo"] for voce in attese]
        comando = schede[0]["actions"][0]["prompt"]
        id_voce = quote(attese[0]["prompt_id"], safe="")
        nativa = client.get(f"{base}/{id_voce}").get_json()["prompt"]
        dettaglio = client.post("/api/assistente/context", json={"question": comando}).get_json()
        blocco = dettaglio["lex_unified_chat"]["renderer_blocks"][0]
        assert blocco["text"] == nativa["testo"]

        primo = client.get(base, query_string={"limit": 1}).get_json()["prompts"][0]
        filtri = {"area": primo["area_id"], "limit": 24}
        attese_filtrate = client.get(base, query_string=filtri).get_json()["prompts"]
        assert len(attese_filtrate) > 12
        elenco = f"Elenca le richieste della libreria area ID {filtri['area']}"
        prima = client.post("/api/assistente/context", json={"question": elenco}).get_json()
        blocchi_prima = prima["lex_unified_chat"]["renderer_blocks"]
        prossimo = next(voce["prompt"] for blocco in blocchi_prima if blocco.get("title") == "Pagine della libreria"
                        for voce in blocco["items"] if voce["label"] == "Pagina successiva")
        assert prossimo == elenco + " pagina 2"
        seconda = client.post("/api/assistente/context", json={"question": prossimo}).get_json()
        blocchi_seconda = seconda["lex_unified_chat"]["renderer_blocks"]
        assert [b["title"] for b in blocchi_prima + blocchi_seconda if b["type"] == "client_card"] == [
            voce["titolo"] for voce in attese_filtrate
        ]

        solo_forma = client.post("/api/assistente/context", json={
            "question": elenco + f" forma ID {primo['forma']}",
        }).get_json()
        attese_forma = client.get(base, query_string={**filtri, "forma": primo["forma"]}).get_json()["prompts"]
        assert [b["title"] for b in solo_forma["lex_unified_chat"]["renderer_blocks"] if b["type"] == "client_card"] == [
            voce["titolo"] for voce in attese_forma
        ]

        filtri_nativi = client.get("/api/v1/legal-skills/prompt-library/aree").get_json()
        for chiave, nome, filtro, codice in (
            ("aree", "nome", "area", "area_id"),
            ("forme", "label", "forma", "forma_id"),
        ):
            esito = client.post("/api/assistente/context", json={
                "question": f"Mostra le {chiave} della libreria delle richieste",
            }).get_json()
            schede = esito["lex_unified_chat"]["renderer_blocks"][:-1]
            assert [scheda["title"] for scheda in schede] == [voce[nome] for voce in filtri_nativi[chiave]]
            id_voce = filtri_nativi[chiave][0][codice]
            secondo = client.post("/api/assistente/context", json={"question": schede[0]["actions"][0]["prompt"]}).get_json()
            native = client.get(base, query_string={filtro: id_voce, "limit": 12}).get_json()["prompts"]
            assert [b["title"] for b in secondo["lex_unified_chat"]["renderer_blocks"] if b["type"] == "client_card"] == [
                voce["titolo"] for voce in native
            ]


def test_lex_consulta_i_lavori_automatici_e_le_esecuzioni_native(tmp_path: Path):
    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    app.config["FEATURE_FLAGS"] = {"lex.workflowAgents.enabled": True, "routes.appV2.workflowAgents.home": True}
    base = "/api/v1/ui/workflow-agents"
    with app.test_client() as client:
        _login(client, studio, admin)
        esito = client.post(base + "/preview", json={"workflow_code": "triage_giornaliero"})
        assert esito.status_code == 200
        run_id = esito.get_json()["run"]["id"]
        nativo = client.get(base).get_json()

        def chat(domanda):
            risposta = client.post("/api/assistente/context", json={"question": domanda}).get_json()
            assert risposta["query_type"] == "lavori_automatici"
            return risposta["lex_unified_chat"]["renderer_blocks"]

        catalogo = chat("Mostra i lavori automatici di Lex")
        assert [b["title"] for b in catalogo if b["type"] == "client_card"] == [
            voce["title"] for voce in nativo["workflows"]
        ]
        ultime = chat("Mostra le ultime esecuzioni di Lex")
        assert run_id in ultime[0]["url"]
        blocchi = chat(ultime[0]["actions"][0]["prompt"])
        dettaglio = blocchi[0]
        esecuzione = client.get(base + f"/runs/{run_id}").get_json()["run"]
        assert {"label": "Stato", "value": esecuzione["status"]} in dettaglio["fields"]
        assert {"label": "Proposte", "value": str(len(esecuzione["proposals"]))} in dettaglio["fields"]

        passi = [b for b in blocchi if b.get("subtitle") == "Piano e letture"]
        proposte = [b for b in blocchi if b.get("subtitle") == "Proposta da revisione"]
        assert passi and len(passi) == len(esecuzione["plan"]["steps"])
        assert [b["title"] for b in passi] == [voce["title"] for voce in esecuzione["plan"]["steps"]]
        assert [b["title"] for b in proposte] == [voce["title"] for voce in esecuzione["proposals"]]
        for scheda, proposta in zip(proposte, esecuzione["proposals"], strict=True):
            assert {"label": "Stato", "value": proposta["status"]} in scheda["fields"]

        coda_nativa = client.get(base + "/approvals").get_json()["approvals"]
        assert coda_nativa
        coda = chat("Mostra la coda di approvazione dei lavori automatici di Lex")
        assert [b["title"] for b in coda if b["type"] == "client_card"] == [p["title"] for p in coda_nativa]
        assert coda[-1]["items"][0]["href"] == "/workflow-agents/approvals"

        metriche_native = client.get(base + "/metrics").get_json()["metrics"]
        metriche = chat("Mostra le statistiche dei lavori automatici di Lex")
        assert {"label": "Esecuzioni", "value": str(metriche_native["run_count"])} in metriche[0]["fields"]
        assert {"label": "Minuti risparmiati", "value": str(metriche_native["saved_minutes"])} in metriche[0]["fields"]

        rifiuta = next(voce for voce in coda[0]["actions"] if voce["label"] == "Rifiuta la proposta")
        proposta = client.post("/api/assistente/context", json={"question": rifiuta["prompt"]}).get_json()
        conferma = proposta["lex_unified_chat"]["renderer_blocks"][0]["items"][0]
        assert conferma["requires_confirmation"]
        assert client.get(base + "/approvals").get_json()["approvals"] == coda_nativa
        esito = client.post("/api/assistente/context", json={"question": conferma["prompt"]}).get_json()
        assert esito["answer"] == "Proposta rifiutata."
        residue = client.get(base + "/approvals").get_json()["approvals"]
        assert {voce["id"] for voce in residue} == {voce["id"] for voce in coda_nativa[1:]}
        replay = client.post("/api/assistente/context", json={"question": conferma["prompt"]}).get_json()
        assert "non è più valida" in replay["answer"]


def test_lex_approva_solo_la_proposta_automatica_confermata(tmp_path: Path):
    from pct.fascicoli import GestioneFascicoli, TipoFascicolo
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    app.config["FEATURE_FLAGS"] = {"lex.workflowAgents.enabled": True, "lex.workflowAgents.writeActions": True}
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    fascicolo = GestioneFascicoli(
        db_path=paths["FASCICOLI_DB"], documents_dir=paths["FASCICOLI_DOCS"],
        studio_db=StudioDB.get(paths["STUDIO_DB"]),
    ).nuovo("Verifica approvazione Lex", TipoFascicolo.CIVILE)
    base = "/api/v1/ui/workflow-agents"
    with app.test_client() as client:
        _login(client, studio, admin)

        def chat(domanda):
            return client.post("/api/assistente/context", json={"question": domanda}).get_json()

        comando = "Prepara l’anteprima del lavoro automatico di Lex ID triage_giornaliero nel fascicolo ID "
        assert "non è disponibile" in chat(comando + "inesistente")["answer"]
        assert client.get(base).get_json()["latest_runs"] == []
        preparata = chat(comando + fascicolo.id)
        assert preparata["query_type"] == "anteprima_lavoro_automatico"
        azioni = preparata["lex_unified_chat"]["renderer_blocks"][0]["items"]
        href = next(voce["href"] for voce in azioni if "href" in voce)
        risorsa = base + "/runs/" + href.rsplit("/", 1)[-1]
        anteprima = client.get(risorsa).get_json()["run"]
        assert anteprima["fascicolo_id"] == fascicolo.id
        assert all(voce["status"] == "pending" for voce in anteprima["proposals"])
        assert [voce["id"] for voce in client.get(base).get_json()["latest_runs"]] == [anteprima["id"]]
        proposta = next(voce for voce in anteprima["proposals"] if voce["tool_name"] == "create_deadline")
        richiesta = chat(f"Approva la proposta automatica di Lex ID {proposta['id']}")
        conferma = richiesta["lex_unified_chat"]["renderer_blocks"][0]["items"][0]
        assert conferma["requires_confirmation"]
        risorsa = base + f"/runs/{anteprima['id']}"
        assert client.get(risorsa).get_json()["run"]["proposals"] == anteprima["proposals"]
        assert chat(conferma["prompt"])["answer"] == "Proposta approvata ed eseguita."
        esito = client.get(risorsa).get_json()["run"]
        assert {voce["id"]: voce["status"] for voce in esito["proposals"]} == {
            voce["id"]: "executed" if voce["id"] == proposta["id"] else "pending" for voce in anteprima["proposals"]
        }
        assert "non è più valida" in chat(conferma["prompt"])["answer"]


def test_lex_consulta_stato_proposte_e_fonti_dell_apprendimento(tmp_path: Path, monkeypatch):
    from tests.test_react_lex_learning_bridge import _prepara_memoria

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    _prepara_memoria(tmp_path, monkeypatch)
    app.config["FEATURE_FLAGS"] = {"lex.autonomousLearning": True}
    with app.test_client() as client:
        _login(client, studio, admin)
        nativo = client.get("/api/v1/ui/lex-learning").get_json()
        assert nativo["proposte"] and nativo["letture"]

        def chat(domanda):
            return client.post("/api/assistente/context", json={"question": domanda}).get_json()

        stato = chat("Cosa sta imparando Lex?")
        assert stato["query_type"] == "apprendimento_lex"
        azioni = stato["lex_unified_chat"]["renderer_blocks"][-1]["items"]
        assert not any(voce.get("href") == "/admin/pianificazioni" for voce in azioni)
        for label, chiave in (("Proposte di apprendimento", "proposte"), ("Fonti lette", "letture")):
            azione = next(voce for voce in azioni if voce["label"] == label)
            blocchi = chat(azione["prompt"])["lex_unified_chat"]["renderer_blocks"]
            assert [b["title"] for b in blocchi if b["type"] == "client_card"] == [v["titolo"] for v in nativo[chiave]]

        app.config["FEATURE_FLAGS"] = {"lex.autonomousLearning": False}
        assert not chat("Cosa sta imparando Lex?").get("lex_unified_chat")


def test_lex_apre_il_foglio_bianco_sul_fascicolo_indicato(tmp_path: Path, monkeypatch):
    from urllib.parse import parse_qs, urlsplit

    from pct.fascicoli import GestioneFascicoli, TipoFascicolo
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    fascicolo = GestioneFascicoli(
        db_path=paths["FASCICOLI_DB"], documents_dir=paths["FASCICOLI_DOCS"],
        studio_db=StudioDB.get(paths["STUDIO_DB"]),
    ).nuovo("Bozza di collaudo", TipoFascicolo.CIVILE)

    with app.test_client() as client:
        _login(client, studio, admin)

        def chat(domanda):
            return client.post("/api/assistente/context", json={"question": domanda}).get_json()

        esito = chat(f"Apri un foglio bianco nel fascicolo ID {fascicolo.id}")
        assert esito["query_type"] == "editor_libero"
        href = esito["lex_unified_chat"]["renderer_blocks"][0]["items"][0]["href"]
        url = urlsplit(href)
        assert url.path == "/template-atti/editor"
        assert parse_qs(url.query) == {"id_fascicolo": [fascicolo.id]}
        nativo = client.get("/api/v1/ui/template-atti/compila/STR_COM_001?" + url.query + "&editor_libero=1")
        assert nativo.status_code == 200
        assert nativo.get_json()["selectors"]["selectedFascicoloId"] == fascicolo.id
        assert "non è disponibile" in chat("Apri un foglio bianco nel fascicolo ID inesistente")["answer"]

        testo = "Prima riga & seconda riga"
        precompilato = chat(f'Prepara un foglio bianco nel fascicolo ID {fascicolo.id} con testo “{testo}”')
        href = precompilato["lex_unified_chat"]["renderer_blocks"][0]["items"][0]["href"]
        assert parse_qs(urlsplit(href).fragment) == {"testo_lex": [testo]}
        assert "Indica il testo" in chat('Prepara un foglio bianco con testo “   ”')["answer"]

        from uuid import uuid4

        documento = client.post(f"/api/editor/{fascicolo.id}/nuovo", json={
            "titolo": "Bozza di collaudo", "html": "<p>Prima riga &amp; seconda riga</p>", "command_id": str(uuid4()),
        })
        assert documento.status_code == 201
        did = documento.get_json()["document_id"]
        comando = f"Apri la bozza ID {did} del fascicolo ID {fascicolo.id} nell’editor"
        link = chat(comando)["lex_unified_chat"]["renderer_blocks"][0]["items"][0]["href"]
        assert link == f"/fascicoli/{fascicolo.id}/documenti/{did}/editor"
        assert client.get(link).status_code == 200
        assert "bozza richiesta non è disponibile" in chat(comando.replace(did, "inesistente"))["answer"]
        permesso = type(admin).ha_permesso
        monkeypatch.setattr(type(admin), "ha_permesso", lambda utente, scope: scope != "fascicoli.scrivi" and permesso(utente, scope))
        assert "non consente di aprire la bozza in modifica" in chat(comando)["answer"]


def test_lex_legge_anteprima_ics_e_importa_solo_eventi_confermati(tmp_path: Path, monkeypatch):
    import base64
    from hashlib import sha256

    from pct.agenda import Agenda
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    def appuntamenti():
        return Agenda(db_path=paths["AGENDA_DB"], studio_db=StudioDB.get(paths["STUDIO_DB"])).tutti()

    prima_id = {evento.id for evento in appuntamenti()}
    raw = ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\n" + "".join(
        f"BEGIN:VEVENT\r\nUID:{n}@esempio.test\r\nSUMMARY:Evento di prova {n:02}\r\n"
        f"DTSTART:202701{n:02}T100000\r\nDTEND:202701{n:02}T110000\r\nEND:VEVENT\r\n"
        for n in range(1, 10)
    ) + "END:VCALENDAR\r\n").encode()
    identificativo = "a" * 32
    allegato = {"id": identificativo, "name": "agenda.ics", "archive_sha256": sha256(raw).hexdigest()}
    with app.test_client() as client:
        _login(client, studio, admin)

        def chat(testo, file_ics=raw, allegati=None):
            risposta = client.post("/api/assistente/chat", json={
                "messages": [{"role": "user", "content": testo}],
                "archive_attachments": [allegato] if allegati is None else allegati,
                "archive_file": base64.b64encode(file_ics).decode(),
            })
            assert risposta.status_code == 200
            evento = next(riga for riga in risposta.get_data(as_text=True).splitlines() if riga.startswith("data: {"))
            return json.loads(evento[6:])["payload"]

        importazione = "Importa il calendario ICS"
        fonte = chat(importazione, allegati=[])["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["href"]
        assert fonte == "/agenda/importa" and client.get(fonte).status_code == 200
        alternativa = {**allegato, "id": "b" * 32, "name": "altra-agenda.ics"}
        assert "Sono presenti più file ICS" in chat(importazione, allegati=[allegato, alternativa])["answer"]
        assert "non è disponibile nella chat" in chat(importazione + ' "non-allegato.ics"')["answer"]
        scelta = chat(importazione + ' "agenda.ics"', allegati=[allegato, alternativa])
        assert scelta["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["attachment_id"] == identificativo
        proposta = chat(importazione)
        scheda = proposta["lex_unified_chat"]["renderer_blocks"][0]
        comando = next(a["prompt"] for a in scheda["actions"] if a["label"] == "Mostra gli eventi in Lex")
        assert "non coincide" in chat(comando, raw + b"\n")["answer"]
        prima = chat(comando)
        assert prima["query_type"] == "anteprima_eventi_ics"
        blocchi = prima["lex_unified_chat"]["renderer_blocks"]
        assert [b["title"] for b in blocchi if b["type"] == "client_card"] == [f"Evento di prova {n:02}" for n in range(1, 9)]
        successiva = next(a["prompt"] for a in blocchi[-1]["items"] if a["label"] == "Pagina successiva")
        seconda = chat(successiva)["lex_unified_chat"]["renderer_blocks"]
        assert [b["title"] for b in seconda if b["type"] == "client_card"] == ["Evento di prova 09"]
        assert {evento.id for evento in appuntamenti()} == prima_id

        assert "Pagina non disponibile" in chat(comando + " pagina 3")["answer"]
        assert "originale non è disponibile" in chat(comando, b"")["answer"]
        assert "non appartengono al file" in chat(f"Importa gli eventi 2, 10 del file ICS ID {identificativo}")["answer"]
        richiesta = f"Importa gli eventi 2, 9 del file ICS ID {identificativo}"
        proposta_importazione = chat(richiesta)
        assert proposta_importazione["query_type"] == "importazione_eventi_ics"
        schede = proposta_importazione["lex_unified_chat"]["renderer_blocks"]
        assert [b["title"] for b in schede[:-1]] == ["Evento di prova 02", "Evento di prova 09"]
        conferma = schede[-1]["items"][0]
        assert conferma["requires_confirmation"]
        assert {evento.id for evento in appuntamenti()} == prima_id
        esito = chat(conferma["prompt"], b"")
        campo = esito["lex_unified_chat"]["renderer_blocks"][0]["fields"]
        assert {"label": "Creati", "value": "2"} in campo
        assert {evento.titolo for evento in appuntamenti() if evento.id not in prima_id} == {
            "Evento di prova 02", "Evento di prova 09",
        }
        assert "non è più valida" in chat(conferma["prompt"], b"")["answer"]
        ripetuta = chat(richiesta)["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]["prompt"]
        contatori = chat(ripetuta, b"")["lex_unified_chat"]["renderer_blocks"][0]["fields"]
        assert {"label": "Già allineati", "value": "2"} in contatori

        from pct.agenda import TipoAppuntamento

        gestione = Agenda(db_path=paths["AGENDA_DB"], studio_db=StudioDB.get(paths["STUDIO_DB"]))
        gestione.aggiungi("Impegno sovrapposto", TipoAppuntamento.ALTRO, "2027-01-01T10:15:00", durata_minuti=30)
        prepara = chat(f"Importa gli eventi 1, 3 del file ICS ID {identificativo}")
        conferma_conflitto = prepara["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]["prompt"]
        riepilogo, bloccato, creato = chat(conferma_conflitto, b"")["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "Conflitti", "value": "1"} in riepilogo["fields"]
        assert bloccato["title"] == "Evento di prova 01"
        assert {"label": "Dettaglio", "value": "Impegno sovrapposto"} in bloccato["fields"]
        assert creato["title"] == "Evento di prova 03"
        assert client.get(creato["url"]).status_code == 200
        assert {voce.titolo for voce in appuntamenti()} >= {"Impegno sovrapposto", "Evento di prova 03"}
        assert "Evento di prova 01" not in {voce.titolo for voce in appuntamenti()}

        permesso = type(admin).ha_permesso
        monkeypatch.setattr(
            type(admin), "ha_permesso", lambda utente, scope: scope != "agenda.scrivi" and permesso(utente, scope),
        )
        sola_lettura = chat(comando)["lex_unified_chat"]["renderer_blocks"][-1]
        assert [azione["label"] for azione in sola_lettura["items"]] == ["Pagina successiva"]
        assert "non consente di importare" in chat(richiesta)["answer"]


def test_lex_apre_agenda_da_stampare_con_vista_data_e_ricerca(tmp_path: Path):
    from urllib.parse import parse_qs, urlsplit

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    with app.test_client() as client:
        _login(client, studio, admin)
        esito = client.post("/api/assistente/context", json={
            "question": "Stampa l’agenda giornaliera del 2026-04-10 con ricerca “Moscato”",
        }).get_json()
        assert esito["query_type"] == "stampa_agenda"
        url = urlsplit(esito["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["href"])
        assert url.path == "/agenda"
        assert parse_qs(url.query) == {"vista": ["day"], "data": ["2026-04-10"], "q": ["Moscato"], "stampa": ["1"]}
        assert client.get(url.geturl()).status_code == 200
        invalida = client.post("/api/assistente/context", json={
            "question": "Stampa l’agenda del 2026-02-30",
        }).get_json()
        assert "data valida" in invalida["answer"]


def test_assistente_visualizza_documento_identita_archiviato(tmp_path: Path, monkeypatch):
    from types import SimpleNamespace

    from pct.clienti import GestioneClienti
    from pct.fascicoli import GestioneFascicoli, TipoDocumento, TipoFascicolo
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    db = StudioDB.get(paths["STUDIO_DB"])
    cliente = GestioneClienti(db_path=paths["CLIENTI_DB"], studio_db=db).tutti()[0]
    fascicoli = GestioneFascicoli(
        db_path=paths["FASCICOLI_DB"], documents_dir=paths["FASCICOLI_DOCS"], studio_db=db,
    )
    fascicolo = fascicoli.nuovo("Pratica con allegato", TipoFascicolo.CIVILE, id_cliente=cliente.id)
    originale = b"Documento di riconoscimento di collaudo"
    documento = fascicoli.aggiungi_documento(fascicolo.id, "identita.txt", TipoDocumento.ALTRO, originale)
    catalogazione = SimpleNamespace(
        status="confirmed", document_nature="documento_identita", document_id=documento.id,
        document_sha256=documento.hash_contenuto_sha256, document_label="Documento di riconoscimento",
        metadata={"identity_client_id": cliente.id, "identity_holder": cliente.nome_completo},
    )
    monkeypatch.setattr(
        "web.services.react_fascicoli_bridge._sql_document_catalog_by_id",
        lambda pratica: {documento.id: catalogazione} if pratica.id == fascicolo.id else {},
    )

    with app.test_client() as client:
        _login(client, studio, admin)
        payload = client.post("/api/assistente/context", json={
            "question": "Mostra i documenti d’identità del cliente Marco Moscato",
        }).get_json()
        blocchi = payload["lex_unified_chat"]["renderer_blocks"]
        scheda = next(blocco for blocco in blocchi if blocco.get("title") == catalogazione.document_label)
        assert cliente.nome_completo in scheda["subtitle"]
        assert {"label": "Occorrenze nei fascicoli", "value": "1"} in scheda["fields"]
        azione = next(
            voce for blocco in blocchi for voce in blocco.get("items", [])
            if voce["label"] == "Visualizza documento originale"
        )
        assert azione["href"] == f"/fascicoli/{fascicolo.id}/documenti/{documento.id}/visualizza?viewer=mobile"
        assert client.get(azione["href"]).status_code == 200


def test_assistente_consulta_verifica_antiriciclaggio_e_pdf_nativo(tmp_path: Path):
    from pct.antiriciclaggio import PRESTAZIONI_IN_AMBITO
    from pct.clienti import GestioneClienti
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    cliente = GestioneClienti(db_path=paths["CLIENTI_DB"], studio_db=StudioDB.get(paths["STUDIO_DB"])).tutti()[0]
    with app.test_client() as client:
        _login(client, studio, admin)
        base = f"/clienti/{cliente.id}/antiriciclaggio"
        creazione = client.post(base + "/avvia", json={
            "prestazione": next(iter(PRESTAZIONI_IN_AMBITO)),
            "scopoNatura": "Scopo verificato nel collaudo",
            "documentoNumero": "TEST-127",
            "note": "Annotazione della verifica",
        })
        assert creazione.status_code == 200, creazione.get_json()
        verifica = creazione.get_json()["verificaId"]
        nativa = client.get("/api/v1/ui" + base).get_json()["schede"][0]
        payload = client.post("/api/assistente/context", json={
            "question": "Mostra l’adeguata verifica del cliente Marco Moscato",
        }).get_json()
        blocchi = payload["lex_unified_chat"]["renderer_blocks"]
        assert blocchi[0]["title"] == f"Verifica {verifica}"
        assert {"label": "Scopo e natura", "value": nativa["scopo_natura"]} in blocchi[0]["fields"]
        dettagli, download = blocchi[-1]["items"]
        risposta = client.post("/api/assistente/context", json={"question": dettagli["prompt"]}).get_json()
        scheda = risposta["lex_unified_chat"]["renderer_blocks"][1]
        assert {"label": "Numero documento", "value": "TEST-127"} in scheda["fields"]
        assert {"label": "Note", "value": "Annotazione della verifica"} in scheda["fields"]
        estranea = client.post("/api/assistente/context", json={
            "question": "Mostra l’adeguata verifica id 000000000000 del cliente Marco Moscato",
        }).get_json()
        assert "Nessuna verifica disponibile" in estranea["answer"]
        pdf = client.get(download["href"])
        assert pdf.status_code == 200
        assert pdf.data.startswith(b"%PDF")


def test_assistente_apre_adeguata_verifica_solo_dopo_conferma(tmp_path: Path):
    from pct.antiriciclaggio import PRESTAZIONI_IN_AMBITO
    from pct.clienti import GestioneClienti
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    cliente = GestioneClienti(db_path=paths["CLIENTI_DB"], studio_db=StudioDB.get(paths["STUDIO_DB"])).tutti()[0]
    with app.test_client() as client:
        _login(client, studio, admin)
        url = f"/api/v1/ui/clienti/{cliente.id}/antiriciclaggio"
        domanda = (
            "Avvia una adeguata verifica per il cliente Marco Moscato; "
            f"prestazione {next(iter(PRESTAZIONI_IN_AMBITO.values()))}; scopo Rapporto di collaudo"
        )
        def chiedi(question):
            return client.post("/api/assistente/context", json={"question": question}).get_json()

        proposta = chiedi(domanda)
        assert not client.get(url).get_json()["schede"]
        assert "lex_unified_chat" in proposta, proposta.get("answer")
        conferma = proposta["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]
        salvata = chiedi(conferma)
        assert "aperta" in salvata["answer"]
        chiedi(conferma)
        schede = client.get(url).get_json()["schede"]
        assert len(schede) == 1
        assert schede[0]["scopo_natura"] == "Rapporto di collaudo"
        comando = salvata["lex_unified_chat"]["renderer_blocks"][0]["items"][0]["prompt"]
        assert chiedi(comando)["lex_unified_chat"]["renderer_blocks"][0]["title"] == f"Verifica {schede[0]['id']}"
        verifica_id = schede[0]["id"]
        domanda_modifica = (
            f"Modifica la verifica antiriciclaggio id {verifica_id} del cliente Marco Moscato; "
            "scopo = Scopo rettificato; note = Modifica di collaudo; "
            "nome titolare = Ada Prova; criterio titolare = Controllo; "
            "tipo documento = passaporto; data rilascio documento = 2024-02-13; "
            "cliente pep = sì; valutazione sos = In valutazione; indice 1 punteggio = 4"
        )
        def prompt_modifica():
            return chiedi(domanda_modifica)["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]

        modifica = prompt_modifica()
        assert client.get(url).get_json()["schede"][0]["scopo_natura"] == "Rapporto di collaudo"
        assert client.post(f"/clienti/{cliente.id}/antiriciclaggio/{verifica_id}/aggiorna",
                           json={"note": "Modifica dal pannello"}).status_code == 200
        assert "verifica è cambiata" in chiedi(modifica)["answer"]
        assert "aggiornata" in chiedi(prompt_modifica())["answer"]
        scheda = client.get(url).get_json()["schede"][0]
        assert scheda["scopo_natura"] == "Scopo rettificato"
        assert scheda["note"] == "Modifica di collaudo"
        assert scheda["titolare_effettivo"]["nome"] == "Ada Prova"
        assert scheda["titolare_effettivo"]["criterio"] == "Controllo"
        assert scheda["documento_tipo"] == "passaporto"
        assert scheda["documento_data_rilascio"] == "2024-02-13"
        assert scheda["cliente_pep"] is True
        assert scheda["sos_valutazione"] == "in_valutazione"
        assert scheda["indici"][0]["punteggio"] == 4
        dettaglio = chiedi(comando)["lex_unified_chat"]["renderer_blocks"]
        for numero, indice in enumerate(scheda["indici"], 1):
            evidenza_indice = next(
                blocco for blocco in dettaglio if blocco.get("title") == f"Indicatore {numero} · {indice['descrizione']}"
            )
            assert {"label": "Punteggio", "value": str(indice["punteggio"])} in evidenza_indice["fields"]
        errore_punteggio = chiedi(
            f"Modifica la verifica antiriciclaggio id {verifica_id} del cliente id {cliente.id}; indice 1 punteggio = 6"
        )
        assert "punteggio di ogni indice va da 1 a 5" in errore_punteggio["answer"]
        assert client.get(url).get_json()["schede"][0]["indici"][0]["punteggio"] == 4

        proposta_finale = chiedi(
            f"Completa la verifica antiriciclaggio id {verifica_id} del cliente Marco Moscato; livello rafforzata"
        )
        conferma_finale = proposta_finale["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]
        assert not client.get(url).get_json()["schede"][0]["scadenza_controllo"]
        assert "rinnovo del controllo costante programmato" in chiedi(conferma_finale)["answer"]
        finale = client.get(url).get_json()["schede"][0]
        assert finale["livello_scelto"] == "RAFFORZATA"
        assert finale["scadenza_controllo"]




def test_assistente_screening_ue_registra_evidenza_una_sola_volta(tmp_path: Path, monkeypatch):
    from pct.antiriciclaggio import PRESTAZIONI_IN_AMBITO
    from pct.clienti import GestioneClienti
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    cliente = GestioneClienti(db_path=paths["CLIENTI_DB"], studio_db=StudioDB.get(paths["STUDIO_DB"])).tutti()[0]
    chiamate = []

    def screening(nome, *, cache_dir):
        chiamate.append(nome)
        return {
            "provider_key": "eu-consolidated-financial-sanctions", "source_url": "https://example.test/ue",
            "source_version": "collaudo", "snapshot_hash": "a" * 64, "subject_label": nome,
            "outcome": "POTENZIALE_RISCONTRO", "note": "Possibile corrispondenza di collaudo",
            "matches": [{
                "entity_id": "UE-COLLAUDO-42", "matched_name": nome, "aliases": ["Nome alternativo"],
                "match_type": "nome_normalizzato_esatto", "manual_review_required": True,
            }],
        }

    monkeypatch.setattr("pct.aml_screening.screen_eu_financial_sanctions", screening)
    with app.test_client() as client:
        _login(client, studio, admin)
        base = f"/clienti/{cliente.id}/antiriciclaggio"
        esito = client.post(base + "/avvia", json={
            "prestazione": next(iter(PRESTAZIONI_IN_AMBITO)), "scopoNatura": "Collaudo screening",
        }).get_json()
        verifica = esito["verificaId"]

        def chiedi(question):
            return client.post("/api/assistente/context", json={"question": question}).get_json()

        dettaglio = chiedi(f"Mostra l’adeguata verifica id {verifica} del cliente Marco Moscato")
        azione = next(
            voce for blocco in dettaglio["lex_unified_chat"]["renderer_blocks"] for voce in blocco.get("items", [])
            if isinstance(voce, dict) and voce.get("label") == "Prepara lo screening UE"
        )
        proposta = chiedi(azione["prompt"])
        comando = proposta["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]
        assert not chiamate
        assert "Possibile riscontro" in chiedi(comando)["answer"]
        chiedi(comando)
        assert chiamate == [cliente.nome_completo]
        nativa = client.get("/api/v1/ui" + base).get_json()["schede"][0]["evidenze"]
        assert len(nativa) == 1
        assert nativa[0]["outcome"] == "POTENZIALE_RISCONTRO"
        dettaglio = chiedi(f"Mostra l’adeguata verifica id {verifica} del cliente id {cliente.id}")
        blocchi = dettaglio["lex_unified_chat"]["renderer_blocks"]
        prova = next(blocco for blocco in blocchi if blocco.get("title") == "Evidenza di screening registrata")
        assert {"label": "Fonte consultata", "value": nativa[0]["source_url"]} in prova["fields"]
        assert {"label": "Impronta della lista", "value": nativa[0]["snapshot_hash"]} in prova["fields"]
        riscontro = next(blocco for blocco in blocchi if blocco.get("title") == "Possibile riscontro 1")
        assert {"label": "ID nella lista", "value": "UE-COLLAUDO-42"} in riscontro["fields"]
        assert {"label": "Nomi alternativi", "value": "Nome alternativo"} in riscontro["fields"]
        assert {"label": "Valutazione manuale", "value": "Richiesta"} in riscontro["fields"]
        for _ in range(5):
            assert client.post(f"{base}/{verifica}/screening-ue").status_code == 200
        assert len(client.get("/api/v1/ui" + base).get_json()["schede"][0]["evidenze"]) == 5
        azione_storico = next(
            voce for blocco in blocchi for voce in blocco.get("items", [])
            if isinstance(voce, dict) and voce.get("label") == "Mostra lo storico dello screening UE"
        )
        storico = chiedi(azione_storico["prompt"])
        assert "6 evidenze" in storico["answer"]
        pagine = storico["lex_unified_chat"]["renderer_blocks"][-1]
        seconda = chiedi(pagine["items"][0]["prompt"])
        assert "Pagina 2" in seconda["answer"]
        blocchi_seconda = seconda["lex_unified_chat"]["renderer_blocks"]
        assert sum(blocco.get("title") == "Evidenza di screening registrata" for blocco in blocchi_seconda) == 1
        assert blocchi_seconda[-1]["items"][0]["label"] == "Pagina precedente"




def test_assistente_antiriciclaggio_distingue_clienti_omonimi(tmp_path: Path):
    from pct.antiriciclaggio import PRESTAZIONI_IN_AMBITO
    from pct.clienti import GestioneClienti, TipoCliente
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    clienti = GestioneClienti(db_path=paths["CLIENTI_DB"], studio_db=StudioDB.get(paths["STUDIO_DB"]))
    primo = clienti.tutti()[0]
    secondo = clienti.nuovo(TipoCliente.PERSONA_FISICA, nome=primo.nome, cognome=primo.cognome,
                            codice_fiscale="MSCMRC81A01H501A")

    with app.test_client() as client:
        _login(client, studio, admin)
        def chiedi(question):
            return client.post("/api/assistente/context", json={"question": question}).get_json()

        creata = client.post(f"/clienti/{primo.id}/antiriciclaggio/avvia", json={
            "prestazione": next(iter(PRESTAZIONI_IN_AMBITO)), "scopoNatura": "Contenuto del primo omonimo",
        }).get_json()
        verifica = creata["verificaId"]
        assert "Più schede" in chiedi("Mostra l’antiriciclaggio del cliente Marco Moscato")["answer"]
        richiesta = f"Mostra l’adeguata verifica id {verifica} del cliente codice fiscale "
        assert chiedi(richiesta + primo.codice_fiscale)["lex_unified_chat"]["renderer_blocks"][0]["title"] == f"Verifica {verifica}"
        assert "Nessuna verifica disponibile" in chiedi(richiesta + secondo.codice_fiscale)["answer"]
        assert "scheda cliente" in chiedi(richiesta.replace("codice fiscale", "partita IVA") + primo.codice_fiscale)["answer"]
        modifica = f"Modifica la verifica antiriciclaggio id {verifica} del cliente codice fiscale "
        negata = chiedi(modifica + secondo.codice_fiscale + "; note = Non applicare")
        assert "non trovata per questo cliente" in negata["answer"]
        proposta = chiedi(modifica + primo.codice_fiscale + "; note = Da verificare")
        assert proposta["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["requires_confirmation"]


def test_assistente_legge_stato_sdi_dalle_impostazioni_native(tmp_path: Path):
    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    with app.test_client() as client:
        _login(client, studio, admin)
        nativo = client.get("/api/v1/ui/impostazioni").get_json()
        dati = nativo["sdi"]
        risposta = client.post("/api/assistente/context", json={"question": "Mostra lo stato dello SdI"}).get_json()
        blocchi = risposta["lex_unified_chat"]["renderer_blocks"]
        campi = {campo["label"]: campo["value"] for campo in blocchi[0]["fields"]}
        assert campi["Modalità"].casefold().startswith(dati["modalita"].replace("_", " "))
        assert campi["Canale configurato"] == ("Sì" if dati["canale_configurato"] else "No")
        assert dati["presidio"] in risposta["answer"]
        assert blocchi[0]["actions"][0]["href"] == "/impostazioni/sdi"
        fonti = client.post("/api/assistente/context", json={"question": "Mostra le fonti SdI"}).get_json()
        collegamenti = fonti["lex_unified_chat"]["renderer_blocks"][-1]["items"]
        assert [voce["href"] for voce in collegamenti[1:]] == [fonte["url"] for fonte in dati["fonti"]]

        proposta = client.post("/api/assistente/context", json={
            "question": "Imposta il nome intermediario SdI a Intermediario di collaudo",
        }).get_json()
        conferma = proposta["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]
        assert client.get("/api/v1/ui/impostazioni").get_json()["sdi"]["nome_intermediario"] == dati["nome_intermediario"]
        client.post("/api/assistente/context", json={"question": conferma})
        salvata = client.get("/api/v1/ui/impostazioni").get_json()["sdi"]
        assert salvata["nome_intermediario"] == "Intermediario di collaudo"
        assert salvata["modalita"] == dati["modalita"]
        assert salvata["password"] == dati["password"]


def test_assistente_pagina_ricevute_sdi_della_fattura_esatta(tmp_path: Path):
    from pct.clienti import GestioneClienti
    from pct.fatturazione import GestioneFatturazione, VoceParcella
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    db = StudioDB.get(paths["STUDIO_DB"])
    cliente = GestioneClienti(db_path=paths["CLIENTI_DB"], studio_db=db).tutti()[0]
    fatture = GestioneFatturazione(db_path=paths["FATTURAZIONE_DB"], studio_db=db)
    fattura = fatture.crea(id_cliente=cliente.id, voci=[VoceParcella(descrizione="Collaudo", prezzo_unitario=100, quantita=1)])
    ricevute = [{"status": "CONSEGNATA", "sdi_id": str(i), "filename": f"ricevuta-{i}.xml"} for i in range(1, 10)]
    ricevute[0].update(sha256="a" * 64, source={"message_id": "id-allegato", "href": "https://example.test/estraneo"})
    fatture.aggiorna(
        fattura.id, sdi_stato="CONSEGNATA", sdi_ricevuta="Protocollo di collaudo",
        dati_personalizzati={"fatturapa_workflow": {
            "sdi_receipts": ricevute, "sdi_manual_outcome": {"status": "CONSEGNATA"},
        }},
    )
    with app.test_client() as client:
        _login(client, studio, admin)

        def chiedi(question):
            return client.post("/api/assistente/context", json={"question": question}).get_json()

        prima = chiedi(f"Mostra le ricevute SdI della fattura ID {fattura.id}")
        assert "Pagina 1 di 2" in prima["answer"]
        schede = prima["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "Origine dello stato", "value": "Registrazione manuale"} in schede[0]["fields"]
        assert {"label": "Ricevuta o protocollo registrato", "value": "Protocollo di collaudo"} in schede[0]["fields"]
        azioni = schede[-1]["items"]
        assert all("example.test" not in voce.get("href", "") for voce in azioni)
        assert not any(voce["label"] == "Apri l’allegato PEC della ricevuta 1" for voce in azioni)
        pagina = next(voce["prompt"] for voce in azioni if voce["label"] == "Pagina successiva")
        assert fattura.id in pagina
        seconda = chiedi(pagina)
        assert "Pagina 2 di 2" in seconda["answer"]
        blocchi = seconda["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "File trasmesso", "value": "ricevuta-9.xml"} in blocchi[1]["fields"]
        assert blocchi[-1]["items"][-1]["label"] == "Pagina precedente"
        fuori = chiedi(f"Mostra le ricevute SdI della fattura ID {fattura.id} pagina 3")
        assert "occupano 2 pagine" in fuori["answer"]
        assert fuori["lex_unified_chat"]["renderer_blocks"][-1]["items"][-1]["prompt"] == pagina


def test_assistente_legge_solo_ricevute_sdi_non_abbinate_del_tenant(tmp_path: Path, monkeypatch):
    import hashlib
    from contextlib import nullcontext
    from types import SimpleNamespace

    from pct.fatturazione import GestioneFatturazione, VoceParcella
    from pct.clienti import GestioneClienti
    from pct.fatturazione_sdi_receipts import ingest_sdi_receipt
    from pct.tenant import GestioneTenant
    from tests.test_fatturazione_sdi_receipts import XML

    app, studio, admin = _seed_studio_con_moscato(tmp_path, multi_tenant=True)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    fatture = GestioneFatturazione(db_path=paths["FATTURAZIONE_DB"], studio_db=StudioDB.get(paths["STUDIO_DB"]))
    fonte = {"message_id": "pec-collaudo", "attachment_id": "1", "received_at": "2026-10-08T09:00:00+02:00",
             "href": "/api/v1/ui/email/source/pec-collaudo?name=ricevuta.xml"}
    for i in range(9):
        esito = ingest_sdi_receipt(fatture, XML.replace(b"12345</", str(10000 + i).encode() + b"</"),
                                   tenant_id=str(studio.id), source=fonte)
        assert esito["persisted"]
    estranea = ingest_sdi_receipt(fatture, XML.replace(b"12345</", b"88888</"), tenant_id="altro-studio", source=fonte)
    cliente = GestioneClienti(db_path=paths["CLIENTI_DB"], studio_db=StudioDB.get(paths["STUDIO_DB"])).tutti()[0]
    fattura = fatture.crea(id_cliente=cliente.id, voci=[VoceParcella(descrizione="Collaudo", prezzo_unitario=100, quantita=1)])
    fatture.aggiorna(fattura.id, dati_personalizzati={
        "fatturapa_workflow": {"signed_xml": {"fileName": "IT12345678901_00001.xml.p7m"}},
    })
    with app.test_client() as client:
        _login(client, studio, admin)

        def chiedi(question):
            return client.post("/api/assistente/context", json={"question": question}).get_json()

        prima = chiedi("Mostra le ricevute SdI da abbinare")
        assert "Pagina 1" in prima["answer"]
        blocchi = prima["lex_unified_chat"]["renderer_blocks"]
        assert len(blocchi) == 9
        assert {"label": "Fatture candidate all’acquisizione", "value": "0"} in blocchi[0]["fields"]
        pagina = blocchi[-1]["items"][-1]
        assert pagina["label"] == "Pagina successiva"
        seconda = chiedi(pagina["prompt"])
        assert "Pagina 2" in seconda["answer"]
        assert len(seconda["lex_unified_chat"]["renderer_blocks"]) == 2
        assert "88888" not in repr((prima, seconda))
        dettaglio = chiedi(blocchi[0]["actions"][0]["prompt"])
        scheda = dettaglio["lex_unified_chat"]["renderer_blocks"][0]
        assert "Nome file non valido" in scheda["items"]
        azioni = dettaglio["lex_unified_chat"]["renderer_blocks"][-1]["items"]
        assert any(voce.get("href") == f"/fatturazione?id_documento={fattura.id}&tab=xml" for voce in azioni)
        assert fatture.get(fattura.id).sdi_identificativo == ""

        assert any(campo["label"] == "Impronta SHA-256" for campo in scheda["fields"])
        negata = chiedi(f"Mostra la ricevuta SdI da abbinare ID {estranea['receipt_id']}")
        assert "Nessuna ricevuta" in negata["answer"]
        assert not negata.get("lex_unified_chat")
        identificativo = next(campo["value"] for campo in scheda["fields"] if campo["label"] == "Identificativo SdI")
        allegato = SimpleNamespace(
            index=1, filename="ricevuta.xml", data=XML.replace(b"12345</", identificativo.encode() + b"</"),
        )
        repo_pec = SimpleNamespace(
            connect=lambda: nullcontext(None),
            _attachment_payloads_for_message=lambda *_: (
                {"row": {"tenant_id": studio.slug, "received_at": fonte["received_at"], "original_mime": b"PEC test"}},
                [allegato],
            ),
        )
        monkeypatch.setattr("web.services.pec_pipeline_runtime.repository_from_paths", lambda *_, **__: repo_pec)
        monkeypatch.setattr("pct.sdi_pec_provenance.verify_sdi_pec_provenance", lambda *_, **__: {
            "verified": True, "code": "verified", "message": "Collaudo PEC", "retryable": False,
            "method": "agid_ca1_native_root_smime_crl_v1", "envelope_sha256": "a" * 64,
            "receipt_hashes": [hashlib.sha256(allegato.data).hexdigest()],
        })
        comando = next(voce["prompt"] for voce in azioni if voce.get("requires_confirmation"))
        originale = allegato.data
        allegato.data = originale + b" "
        assert "impronta registrata" in chiedi(comando)["answer"]
        assert fatture.get(fattura.id).sdi_identificativo == ""
        allegato.data = originale

        def nuova_conferma():
            dettaglio = chiedi(blocchi[0]["actions"][0]["prompt"])
            azioni = dettaglio["lex_unified_chat"]["renderer_blocks"][-1]["items"]
            return next(voce["prompt"] for voce in azioni if voce.get("requires_confirmation"))

        comando = nuova_conferma()
        concorrente = fatture.crea(
            id_cliente=cliente.id, voci=[VoceParcella(descrizione="Altra fattura", prezzo_unitario=20, quantita=1)],
        )
        fatture.aggiorna(concorrente.id, sdi_identificativo=identificativo)
        assert "non è più univoco" in chiedi(comando)["answer"]
        assert fatture.get(fattura.id).sdi_identificativo == ""
        fatture.aggiorna(concorrente.id, sdi_identificativo="")
        comando = nuova_conferma()
        assert "verificata e abbinata" in chiedi(comando)["answer"]
        assert "conferma non è più valida" in chiedi(comando)["answer"]
        associata = chiedi(f"Mostra le ricevute SdI della fattura ID {fattura.id}")
        assert "Ricevute associate 1" in associata["answer"]



def test_assistente_sentenza_stesso_rg_e_ufficio_sceglie_registro(tmp_path: Path, monkeypatch):
    import fitz

    from pct.clienti import GestioneClienti
    from pct.fascicoli import GestioneFascicoli, TipoDocumento, TipoFascicolo
    from pct.tenant import GestioneTenant

    def ocr_inatteso(*args, **kwargs):
        raise AssertionError("La sentenza di collaudo ha testo nativo estraibile.")

    monkeypatch.setattr("web.services.document_ocr_documento.recognize_page", ocr_inatteso)
    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    db = StudioDB.get(paths["STUDIO_DB"])
    cliente = GestioneClienti(db_path=paths["CLIENTI_DB"], studio_db=db).tutti()[0]
    fascicoli = GestioneFascicoli(db_path=paths["FASCICOLI_DB"], documents_dir=paths["FASCICOLI_DOCS"], studio_db=db)
    documenti = {}
    for registro in ("CONTENZIOSO_CIVILE", "LAVORO"):
        fascicolo = fascicoli.nuovo(
            f"Pratica {registro}", TipoFascicolo.LAVORO if registro == "LAVORO" else TipoFascicolo.CIVILE,
            id_cliente=cliente.id, nome_cliente=cliente.nome_completo,
            numero_rg="91", anno_rg=2026,
            tribunale="Tribunale di Palmi", registro_portale=registro,
            sub_procedimento="2" if registro == "LAVORO" else "",
        )
        with fitz.open() as pdf:
            pdf.new_page().insert_text(
                (60, 60),
                "TRIBUNALE DI PALMI\nRG 91/2026\nSENTENZA\nMarco Moscato\n"
                "La parte ha depositato la documentazione indicata in udienza.\n"
                "Il giudice ha esaminato la domanda e le osservazioni delle parti.\n"
                f"P.Q.M.\n{registro}",
            )
            originale = pdf.tobytes()
        documento = fascicoli.aggiungi_documento(fascicolo.id, f"Sentenza {registro}.pdf", TipoDocumento.SENTENZA, originale)
        documenti[registro] = documento.id, originale, fascicolo.id

    with app.test_client() as client:
        _login(client, studio, admin)

        def chiedi(question):
            return client.post("/api/assistente/context", json={"question": question}).get_json()

        risposta = chiedi("Mostra la sentenza del cliente Marco Moscato con RG 91/2026 presso Tribunale di Palmi")
        blocchi = risposta["lex_unified_chat"]["renderer_blocks"]
        assert all(blocco["type"] != "sentenza_pdf" for blocco in blocchi)
        assert any(blocco.get("title") == "Pratica LAVORO" for blocco in blocchi), (risposta["answer"], blocchi)
        lavoro = next(blocco for blocco in blocchi if blocco["title"] == "Pratica LAVORO")
        assert any(campo["label"] == "Registro" and "lavoro" in campo["value"].casefold() for campo in lavoro["fields"]), lavoro
        risultato = chiedi(lavoro["actions"][0]["prompt"])
        pdf = next(blocco for blocco in risultato["lex_unified_chat"]["renderer_blocks"] if blocco["type"] == "sentenza_pdf")
        assert documenti["LAVORO"][0] in pdf["href"]
        assert client.get(pdf["href"]).data == documenti["LAVORO"][1]

        diretto = chiedi(
            "Mostra la sentenza del cliente Marco Moscato con RG 91/2026 presso Tribunale di Palmi; "
            "registro Lavoro; subprocedimento 2"
        )
        pdf_diretto = next(
            blocco for blocco in diretto["lex_unified_chat"]["renderer_blocks"] if blocco["type"] == "sentenza_pdf"
        )
        assert documenti["LAVORO"][0] in pdf_diretto["href"]
        ufficio_in_coda = chiedi(
            "Mostra la sentenza del cliente Marco Moscato con RG 91/2026 registro Lavoro; "
            "subprocedimento 2 presso Tribunale di Palmi"
        )
        pdf_ufficio_in_coda = next(
            blocco for blocco in ufficio_in_coda["lex_unified_chat"]["renderer_blocks"] if blocco["type"] == "sentenza_pdf"
        )
        assert documenti["LAVORO"][0] in pdf_ufficio_in_coda["href"]
        assert client.get(pdf_ufficio_in_coda["href"]).data == documenti["LAVORO"][1]
        errato = chiedi(
            "Mostra la sentenza del cliente Marco Moscato con RG 91/2026 presso Tribunale di Palmi; "
            "registro Lavoro; subprocedimento 9"
        )
        assert "Nessun fascicolo visibile" in errato["answer"]
        assert not errato.get("lex_unified_chat")

        consultazioni = []

        def verifica_locale(fascicolo, **_):
            consultazioni.append(fascicolo.id)
            return {"ok": False, "requires_local_signer": True, "message": "Riscontro con smart card."}

        monkeypatch.setattr("web.services.polisweb_fascicolo_sync.verifica_fascicolo_nel_registro", verifica_locale)
        ufficio_discordante = chiedi(
            "Verifica la sentenza del cliente Marco Moscato con RG 91/2026 registro Lavoro; "
            "subprocedimento 2 presso Tribunale di Milano con PolisWeb"
        )
        assert "l’ufficio «Tribunale di Milano» non coincide" in ufficio_discordante["answer"]
        assert not consultazioni
        richiesta = "Verifica il fascicolo RG 91/2026 presso Tribunale di Palmi"
        ambigua = chiedi(richiesta + " con PolisWeb")
        opzioni = ambigua["lex_unified_chat"]["renderer_blocks"][0]["items"]
        assert any("Subprocedimento 2" in voce["label"] for voce in opzioni)
        assert not consultazioni
        errata = chiedi(richiesta + "; registro Lavoro; subprocedimento 9 con PolisWeb")
        assert "Nessun fascicolo visibile" in errata["answer"]
        assert not consultazioni
        precisa = chiedi(richiesta + "; registro Lavoro; subprocedimento 2 con PolisWeb")
        assert precisa["query_type"] == "verifica_polisweb"
        assert consultazioni == [documenti["LAVORO"][2]]

        from pct.clienti import TipoCliente

        omonimo = GestioneClienti(db_path=paths["CLIENTI_DB"], studio_db=db).nuovo(
            TipoCliente.PERSONA_FISICA, nome="Marco", cognome="Moscato", codice_fiscale="MSCMRC81A01H501C",
        )
        riferimenti = "del cliente Marco Moscato RG 91/2026 registro Lavoro; subprocedimento 2 presso Tribunale di Palmi"
        ambigua = chiedi("Mostra la sentenza " + riferimenti)
        [scelte] = ambigua["lex_unified_chat"]["renderer_blocks"]
        assert scelte["title"] == "Scegli il cliente"
        assert len(scelte["items"]) == 2
        scelta = next(voce["prompt"] for voce in scelte["items"] if f"ID {cliente.id} " in voce["prompt"])
        esclusa = next(voce["prompt"] for voce in scelte["items"] if f"ID {omonimo.id} " in voce["prompt"])
        result = chiedi(scelta)
        [pdf_cliente] = [blocco for blocco in result["lex_unified_chat"]["renderer_blocks"] if blocco["type"] == "sentenza_pdf"]
        assert client.get(pdf_cliente["href"]).data == documenti["LAVORO"][1]
        con_cf = chiedi("Mostra la sentenza " + riferimenti.replace("Marco Moscato", f"codice fiscale {cliente.codice_fiscale}"))
        assert con_cf["riferimento_sentenza"] == result["riferimento_sentenza"]
        assert "Nessun fascicolo visibile" in chiedi(esclusa)["answer"]

        pagina_ambigua = chiedi("Apri pagina 1 della sentenza " + riferimenti)
        [scelte_pagina] = pagina_ambigua["lex_unified_chat"]["renderer_blocks"]
        pagina = next(voce["prompt"] for voce in scelte_pagina["items"] if f"ID {cliente.id} " in voce["prompt"])
        confermata = chiedi(pagina)
        [pdf_pagina] = [blocco for blocco in confermata["lex_unified_chat"]["renderer_blocks"] if blocco["type"] == "sentenza_pdf"]
        assert pdf_pagina["href"] == pdf_cliente["href"] + "#page=1"

        riscontro = chiedi("Verifica la sentenza " + riferimenti + " con PolisWeb")
        [scelte_verifica] = riscontro["lex_unified_chat"]["renderer_blocks"]
        assert all(voce["prompt"].startswith("Verifica la sentenza del cliente ID ")
                   and voce["prompt"].endswith(" con PolisWeb") for voce in scelte_verifica["items"])
        assert consultazioni == [documenti["LAVORO"][2]]


def test_assistente_buste_polisweb_mostra_metadati_e_documenti_per_busta(tmp_path: Path):
    from hashlib import sha256
    from urllib.parse import parse_qs, urlsplit

    from pct.clienti import GestioneClienti
    from pct.fascicoli import GestioneFascicoli, TipoDocumento, TipoFascicolo
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    db = StudioDB.get(paths["STUDIO_DB"])
    cliente = GestioneClienti(db_path=paths["CLIENTI_DB"], studio_db=db).tutti()[0]
    fascicoli = GestioneFascicoli(db_path=paths["FASCICOLI_DB"], documents_dir=paths["FASCICOLI_DOCS"], studio_db=db)
    fascicolo = fascicoli.nuovo(
        "Catalogo buste", TipoFascicolo.CIVILE, id_cliente=cliente.id,
        numero_rg="91", anno_rg=2026, tribunale="Tribunale di Palmi", codice_ufficio_portale="0580010",
        registro_portale="LAV", sub_procedimento="2",
    )
    for fonte, busta in (("PolisWeb / PST", "PST-1"), ("PolisWeb / PST", "PST-2"), ("PDP", "PDP-1")):
        deposito = fascicoli.sincronizza_deposito_portale(
            fascicolo.id, fonte=fonte, id_deposito_esterno=busta, tipo_atto="Atto",
            documenti_portale=[{"id_documento": f"{busta}-{i}", "nome": f"{busta}-{i}.pdf", "id_cat": f"CAT-{busta}-{i}"} for i in range(7)],
        )
        if busta == "PST-1":
            origine = b"%PDF-1.4 originale di prova"
            documento = fascicoli.aggiungi_documento(
                fascicolo.id, "PST-1-6.pdf", TipoDocumento.ALTRO, origine,
                id_deposito_pct=deposito.id, id_documento_portale="PST-1-6",
                fonte_documento="PolisWeb / PST",
            )
            fascicoli.aggiungi_documento(
                fascicolo.id, "Copia con metadati incompatibili.pdf", TipoDocumento.ALTRO, b"%PDF-1.4 copia",
                id_deposito_pct=deposito.id, id_documento_portale="ALTRO-ID", id_cat_portale="CAT-PST-1-5",
                fonte_documento="PolisWeb / PST",
            )
    with app.test_client() as client:
        _login(client, studio, admin)

        def chiedi(question):
            return client.post("/api/assistente/context", json={"question": question}).get_json()

        elenco = chiedi(f"Mostra le buste PolisWeb del fascicolo ID {fascicolo.id}")
        assert "2 buste" in elenco["answer"]
        blocchi = elenco["lex_unified_chat"]["renderer_blocks"]
        busta = next(blocco for blocco in blocchi if blocco.get("title") == "PST-1")
        assert not any(blocco.get("title") == "PDP-1" for blocco in blocchi)
        documenti = chiedi(busta["actions"][0]["prompt"])
        assert "7 documenti" in documenti["answer"]
        azioni = documenti["lex_unified_chat"]["renderer_blocks"][-1]["items"]
        pagina = next(voce["prompt"] for voce in azioni if voce["label"] == "Pagina successiva")
        seconda = chiedi(pagina)
        scheda = seconda["lex_unified_chat"]["renderer_blocks"][0]
        assert scheda["title"].startswith("PST-1-")
        assert {"label": "File originale", "value": "Da acquisire"} in scheda["fields"]
        href = scheda["actions"][0]["href"]
        url = urlsplit(href)
        assert url.path == "/portali/pst/acquisizione"
        query = parse_qs(url.query)
        attesi = {
            "single_document": "1", "non_duplicare_documenti": "1", "id_deposito": "PST-1",
            "id_documento": "PST-1-0", "id_fasc": fascicolo.id, "numero": "91", "anno": "2026",
            "ufficio_codice": "0580010", "registro_portale": "LAV", "sub_procedimento": "2",
        }
        assert all(query.get(chiave) == [valore] for chiave, valore in attesi.items()), query
        assert client.get(href.split("#", 1)[0], follow_redirects=True).status_code == 200
        prima_pagina = documenti["lex_unified_chat"]["renderer_blocks"]
        discordante = next(b for b in prima_pagina if b.get("title") == "PST-1-5.pdf")
        assert {"label": "File originale", "value": "Corrispondenza da verificare"} in discordante["fields"]
        assert not discordante.get("actions")
        acquisito = next(b for b in prima_pagina if b.get("title") == "PST-1-6.pdf")
        link_originale = acquisito["actions"][0]["href"]
        assert documento.id in link_originale
        assert client.get(link_originale).data == origine
        verifica = next(azione["href"] for azione in acquisito["actions"] if azione["label"] == "Verifica con PolisWeb")
        parametri = parse_qs(urlsplit(verifica).query)
        assert parametri["verifica_pst"] == ["1"]
        assert parametri["id_documento"] == ["PST-1-6"]
        assert parametri["id_documento_archiviato"] == [documento.id]
        assert parametri["impronta_documento_archiviato"] == [sha256(origine).hexdigest()]
        assert parametri["sub_procedimento"] == ["2"]

        diretto = chiedi(f"Cerca il documento PolisWeb ID ministeriale PST-1-6 del fascicolo ID {fascicolo.id}")
        schede = diretto["lex_unified_chat"]["renderer_blocks"]
        assert schede[0]["title"] == "PST-1-6.pdf"
        assert schede[0]["actions"][0]["href"] == link_originale
        catalogo = chiedi(f"Mostra il documento PolisWeb ID catalogo CAT-PST-1-0 del fascicolo ID {fascicolo.id}")
        assert catalogo["lex_unified_chat"]["renderer_blocks"][0]["title"] == "PST-1-0.pdf"
        inesistente = chiedi(f"Cerca il documento PolisWeb ID ministeriale PST-1 del fascicolo ID {fascicolo.id}")
        assert "Nessun documento PolisWeb" in inesistente["answer"]



def test_assistente_comandi_lettura_dei_sottomenu_gestione(tmp_path: Path):
    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    with app.test_client() as client:
        _login(client, studio, admin)
        for domanda, tipo, destinazione in (
            ("Mostra i pacchetti di importazione pratiche", "importa_pratiche", "/importa-pratiche"),
            ("Mostra lo stato del database tecnico", "database_studio", "/admin/database"),
            ("Mostra le impostazioni dei pagamenti", "canali_studio", "/impostazioni?tab=pagamenti"),
        ):
            payload = client.post("/api/assistente/context", json={"question": domanda}).get_json()
            assert payload["query_type"] == tipo, payload["answer"]
            blocchi = payload["lex_unified_chat"]["renderer_blocks"]
            azioni = [voce for blocco in blocchi for voce in [*blocco.get("actions", []), *blocco.get("items", [])]]
            assert any(isinstance(voce, dict) and voce.get("href") == destinazione for voce in azioni)


def test_assistente_disabilita_e_riattiva_utente_con_conferma(tmp_path: Path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    kwargs = {"db_path": paths["AUTH_DB"], "audit_path": paths["AUDIT_DB"], "secret_key": app.secret_key,
              "crea_admin_se_vuoto": False}
    utenti = GestioneUtenti(**kwargs, studio_db=StudioDB.get(paths["STUDIO_DB"]))
    account = utenti.crea(username="segreteria-collaudo", password="PasswordSicura!123",
                          ruolo=RuoloUtente.SEGRETERIA, tenant_slug=studio.slug)
    with app.test_client() as client:
        _login(client, studio, admin)

        def chiedi(question):
            return client.post("/api/assistente/context", json={"question": question}).get_json()

        def stato():
            dati = client.get("/api/v1/ui/utenti").get_json()
            return next(voce["active"] for voce in dati["users"] if voce["id"] == account.id)

        assert "sessione corrente" in chiedi(f"Disabilita l’utente {admin.username}")["answer"]
        for verbo, atteso in (("Disabilita", False), ("Riattiva", True)):
            proposta = chiedi(f"{verbo} l’utente {account.username}")
            comando = proposta["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]
            assert stato() is not atteso
            assert "conferma non è più valida" in chiedi(comando.replace("stato account", "ruolo utente"))["answer"]
            assert stato() is not atteso
            assert "Stato account aggiornato" in chiedi(comando)["answer"]
            assert stato() is atteso
            assert "conferma non è più valida" in chiedi(comando)["answer"]

        vietata = chiedi(f"Cambia il ruolo dell’utente {account.username} a Superadmin")
        assert "ruolo di studio disponibile" in vietata["answer"]
        proposta = chiedi(f"Cambia il ruolo dell’utente {account.username} a Avvocato")
        blocco = proposta["lex_unified_chat"]["renderer_blocks"][0]
        assert {"label": "Ruolo attuale", "value": RuoloUtente.SEGRETERIA.value} in blocco["fields"]
        assert {"label": "Ruolo proposto", "value": RuoloUtente.AVVOCATO.value} in blocco["fields"]
        assert "Ruolo utente aggiornato" in chiedi(blocco["actions"][0]["prompt"])["answer"]
        dati = client.get("/api/v1/ui/utenti").get_json()
        assert next(voce["role"] for voce in dati["users"] if voce["id"] == account.id) == RuoloUtente.AVVOCATO.value
        ultimo = chiedi(f"Cambia il ruolo dell’utente {admin.username} a Avvocato")
        assert "Ultimo amministratore attivo" in chiedi(
            ultimo["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]
        )["answer"]

        richiesta = f"Modifica il profilo dell’utente {account.username}; nome completo = Anna Riva"
        assert "Indica un indirizzo email valido" in chiedi(richiesta + "; email = errato")["answer"]
        assert "Indica una sola volta" in chiedi(richiesta + "; nome completo = Altro nome")["answer"]
        assert "nome completo = valore" in chiedi(richiesta + "; ruolo = avvocato")["answer"]
        proposta = chiedi(richiesta)
        comando = proposta["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]
        assert client.post(f"/api/v1/ui/utenti/{account.id}/profilo", json={
            "name": "Anna", "email": "anna@example.test",
        }).status_code == 200
        assert "L’account è cambiato" in chiedi(comando)["answer"]
        proposta = chiedi(richiesta)
        comando = proposta["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]
        assert "Profilo utente aggiornato" in chiedi(comando)["answer"]
        dati = client.get("/api/v1/ui/utenti").get_json()
        profilo = next(voce for voce in dati["users"] if voce["id"] == account.id)
        assert profilo["name"] == "Anna Riva"
        assert profilo["email"] == "anna@example.test"
        reimposta = chiedi(f"Apri la reimpostazione password dell’utente ID {account.id}")
        href = reimposta["lex_unified_chat"]["renderer_blocks"][0]["items"][0]["href"]
        assert href == f"/utenti/{account.id}/modifica#reimpostazione-credenziale"
        assert client.get(href.split("#", 1)[0], follow_redirects=True).status_code == 200
        assert client.get("/api/v1/ui/utenti").get_json()["users"] == dati["users"]
        riepilogo = chiedi("Mostra il riepilogo degli utenti dello studio")
        campi = riepilogo["lex_unified_chat"]["renderer_blocks"][0]["fields"]
        assert all({"label": m["label"], "value": str(m["value"])} in campi for m in dati["metrics"])
        secondo_fattore = chiedi("Mostra gli utenti con secondo fattore dello studio")
        assert "Nessuna voce" in secondo_fattore["answer"]
        fonte = secondo_fattore["lex_unified_chat"]["renderer_blocks"][-1]
        assert fonte["items"][0]["href"] == "/utenti?stato=secondo-fattore"

        profili = "/api/v1/ui/profili"

        def permessi():
            nativo = client.get(profili)
            assert nativo.status_code == 200
            return next((voce for voce in nativo.get_json()["overrides"] if voce["id"] == account.id), {})

        def proponi_permesso(istruzione):
            scheda, azioni = chiedi(istruzione)["lex_unified_chat"]["renderer_blocks"]
            assert {"label": "ID utente", "value": account.id} in scheda["fields"]
            [azione] = azioni["items"]
            assert azione["requires_confirmation"]
            return azione["prompt"]

        concedi = f"Concedi il permesso utenti.leggi all’utente {account.username}"
        assert "non è riconosciuto" in chiedi(concedi.replace("utenti.leggi", "utenti.inesistente"))["answer"]
        assert "un solo utente" in chiedi(concedi.replace(account.username, "inesistente"))["answer"]
        precedente = proponi_permesso(concedi)
        assert not permessi().get("extraPermissions")
        nativo = client.post(profili, json={"targetUserId": account.id, "extraPermissions": [],
                                           "deniedPermissions": ["backup.leggi"]})
        assert nativo.status_code == 200
        assert "permessi dell’utente sono cambiati" in chiedi(precedente)["answer"]
        assert "non è più disponibile" in chiedi(precedente)["answer"]
        conferma = proponi_permesso(concedi)
        assert "Permesso aggiornato" in chiedi(conferma)["answer"]
        assert permessi()["extraPermissions"] == ["utenti.leggi"]
        assert permessi()["deniedPermissions"] == ["backup.leggi"]
        assert "ha già la configurazione" in chiedi(concedi)["answer"]

        ripristina = concedi.replace("Concedi", "Ripristina")
        assert "Permesso aggiornato" in chiedi(proponi_permesso(ripristina))["answer"]
        assert not permessi()["extraPermissions"]
        assert permessi()["deniedPermissions"] == ["backup.leggi"]
        assert "non è più disponibile" in chiedi(conferma)["answer"]
        nega = f"Nega il permesso agenda.leggi all’utente {account.id}"
        assert "Permesso aggiornato" in chiedi(proponi_permesso(nega))["answer"]
        assert permessi()["deniedPermissions"] == ["agenda.leggi", "backup.leggi"]




def test_assistente_prepara_utente_nel_modulo_senza_creare_account(tmp_path: Path):
    from urllib.parse import parse_qs, urlsplit

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    with app.test_client() as client:
        _login(client, studio, admin)
        prima = client.get("/api/v1/ui/utenti").get_json()["users"]
        richiesta = "Prepara un nuovo utente anna-riva; ruolo Avvocato; nome completo = Anna Riva; email = anna@example.test"
        payload = client.post("/api/assistente/context", json={"question": richiesta}).get_json()
        assert payload["query_type"] == "prepara_nuovo_utente"
        href = payload["lex_unified_chat"]["renderer_blocks"][0]["items"][0]["href"]
        url = urlsplit(href)
        assert url.path == "/utenti/nuovo" and not url.query
        assert parse_qs(url.fragment.split("?", 1)[1]) == {
            "username": ["anna-riva"], "ruolo": ["AVVOCATO"],
            "nome_completo": ["Anna Riva"], "email": ["anna@example.test"],
        }
        assert client.get(url.path, follow_redirects=True).status_code == 200
        assert client.get("/api/v1/ui/utenti").get_json()["users"] == prima


def test_assistente_riepilogo_impostazioni_e_sezioni_da_completare(tmp_path: Path):
    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    with app.test_client() as client:
        _login(client, studio, admin)
        native = client.get("/api/v1/ui/impostazioni").get_json()["sections"]
        for domanda, filtro in (
            ("Mostra il riepilogo delle impostazioni dello studio", False),
            ("Mostra le impostazioni dello studio da completare", True),
        ):
            payload = client.post("/api/assistente/context", json={"question": domanda}).get_json()
            blocchi = payload["lex_unified_chat"]["renderer_blocks"]
            attese = [voce for voce in native if not filtro or voce["status"] == "da completare"]
            assert [blocco["title"] for blocco in blocchi] == [voce["label"] for voce in attese]
            for blocco, voce in zip(blocchi, attese):
                assert {"label": "Stato configurazione", "value": voce["status"]} in blocco["fields"]
            if not filtro:
                sdi = next(blocco for blocco in blocchi if blocco["title"] == "Canali SdI")
                assert sdi["actions"][0]["href"] == "/impostazioni?tab=sdi"


def test_lex_pagina_il_registro_whatsapp_dello_studio(tmp_path: Path):
    import json

    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    percorsi = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug)
    registro = Path(percorsi["NOTIFICHE_LOG"])
    registro.parent.mkdir(parents=True, exist_ok=True)
    registro.write_text(json.dumps([
        {"tipo": f"Promemoria {i}", "cliente": f"Cliente {i}", "ts": "2026-12-01T10:00:00",
         "numero": f"390000000{i:02}", "esito": {"ok": True}}
        for i in range(32)
    ]), encoding="utf-8")
    with app.test_client() as client:
        _login(client, studio, admin)

        def chiedi(domanda):
            return client.post("/api/assistente/context", json={"question": domanda}).get_json()

        prima = chiedi("Mostra il registro delle notifiche WhatsApp")
        assert "32. Pagina 1 di 2" in prima["answer"]
        blocchi = prima["lex_unified_chat"]["renderer_blocks"]
        assert [riga["title"] for riga in blocchi[:-1]] == [f"Promemoria {i}" for i in range(30)]
        azione = next(item for item in blocchi[-1]["items"] if item["label"] == "Pagina successiva")
        seconda = chiedi(azione["prompt"])
        assert "32. Pagina 2 di 2" in seconda["answer"]
        blocchi = seconda["lex_unified_chat"]["renderer_blocks"]
        assert [riga["title"] for riga in blocchi[:-1]] == ["Promemoria 30", "Promemoria 31"]
        assert {"label": "Numero", "value": "39000000031"} in blocchi[1]["fields"]
        assert not any(item["label"] == "Pagina successiva" for item in blocchi[-1]["items"])

        filtrata = chiedi('Cerca nel registro delle notifiche WhatsApp per cliente “CLIENTE”')
        assert "Notifiche trovate: 32." in filtrata["answer"]
        avanti = filtrata["lex_unified_chat"]["renderer_blocks"][-1]["items"][-1]["prompt"]
        assert 'per cliente “CLIENTE” pagina 2' in avanti
        assert "Notifiche trovate: 32. Pagina 2 di 2." in chiedi(avanti)["answer"]

        for filtro in ('cliente “Cliente 3”', 'numero +39 (000) 000 003'):
            esito = chiedi(f"Cerca nel registro delle notifiche WhatsApp per {filtro}")
            assert "Notifiche trovate: 1." in esito["answer"]
            [riga, _] = esito["lex_unified_chat"]["renderer_blocks"]
            assert riga["title"] == "Promemoria 3"
        nessuna = chiedi("Cerca nel registro delle notifiche WhatsApp per numero 390000")
        assert "Notifiche trovate: 0." in nessuna["answer"]


def test_registro_whatsapp_conserva_scritture_concorrenti(tmp_path: Path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    import json

    import pytest
    from web.services import react_impostazioni_notifications as notifiche

    path = tmp_path / "notifiche" / "log.json"
    monkeypatch.setattr(notifiche, "_log_path", lambda: path)

    def registra(indice):
        notifiche._scrivi_log({"tipo": f"Promemoria {indice}", "esito": {"ok": True}})
        assert notifiche.pagina_registro_notifiche()["totale"] > 0

    with ThreadPoolExecutor(max_workers=8) as esecutore:
        list(esecutore.map(registra, range(64)))
    righe = [riga for pagina in range(1, 4) for riga in notifiche.pagina_registro_notifiche(pagina)["righe"]]
    assert len(righe) == 64
    assert {riga["tipo"] for riga in righe} == {f"Promemoria {indice}" for indice in range(64)}

    originale = path.read_bytes()
    with pytest.raises(TypeError):
        notifiche._scrivi_log({"esito": object()})
    assert path.read_bytes() == originale
    assert len(list(path.parent.glob(".log.json-*"))) == 0

    path.write_text("{", encoding="utf-8")
    with pytest.raises(json.JSONDecodeError):
        notifiche._scrivi_log({"tipo": "Nuova notifica"})
    assert path.read_text(encoding="utf-8") == "{"


def test_lex_salva_insieme_le_preferenze_delle_automazioni(tmp_path: Path):
    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    with app.test_client() as client:
        _login(client, studio, admin)
        url = "/api/v1/ui/impostazioni"

        def chiedi(domanda):
            return client.post("/api/assistente/context", json={"question": domanda}).get_json()

        richiesta = (
            "Imposta le automazioni dello studio; backup automatico attivo alle 22:30; "
            "promemoria WhatsApp disattivi alle 09:00"
        )
        iniziale = client.get(url).get_json()["scheduler"]
        assert "orari validi" in chiedi(richiesta.replace("22:30", "26:30"))["answer"]

        def proponi():
            scheda = chiedi(richiesta)["lex_unified_chat"]["renderer_blocks"][0]
            assert {"label": "Promemoria WhatsApp dopo la conferma", "value": "Disattiva · 09:00"} in scheda["fields"]
            return scheda["actions"][0]["prompt"]

        precedente = proponi()
        assert client.get(url).get_json()["scheduler"] == iniziale
        intermedia = {**iniziale, "backup_ora": "03:59"}
        assert client.post(f"{url}/scheduler", json=intermedia).get_json()["ok"]
        assert "sono cambiate" in chiedi(precedente)["answer"]
        assert client.get(url).get_json()["scheduler"] == intermedia

        conferma = proponi()
        assert "Preferenza salvata" in chiedi(conferma)["answer"]
        assert client.get(url).get_json()["scheduler"] == {
            **intermedia, "backup_abilitato": True, "backup_ora": "22:30",
            "wa_reminder_abilitato": False, "wa_reminder_ora": "09:00",
        }
        assert "non è più valida" in chiedi(conferma)["answer"]


def test_lex_prepara_un_solo_promemoria_whatsapp(tmp_path: Path, monkeypatch):
    from datetime import date, timedelta
    from pct.agenda import Agenda, StatoAppuntamento, TipoAppuntamento
    from pct.clienti import GestioneClienti, Recapiti, TipoCliente
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug)
    db = StudioDB.get(paths["STUDIO_DB"])
    agenda = Agenda(paths["AGENDA_DB"], studio_db=db)
    clienti = GestioneClienti(paths["CLIENTI_DB"], studio_db=db)
    domani = (date.today() + timedelta(days=1)).isoformat()

    for indice, nome in ((1, "Uno"), (2, "Due")):
        cliente = clienti.nuovo(TipoCliente.PERSONA_FISICA, nome=nome, cognome="Collaudo",
                                recapiti=Recapiti(cellulare=f"+39000000000{indice}"))
        agenda.aggiungi(f"Appuntamento {nome}", TipoAppuntamento.CONSULTAZIONE,
                        f"{domani}T{10+indice}:00:00", id_cliente=cliente.id)

    inviati = []
    monkeypatch.setattr("pct.notifiche_wa.invia_messaggio",
                        lambda numero, *_: inviati.append(numero) or {"ok": True})

    with app.test_client() as client:
        _login(client, studio, admin)

        def chiedi(domanda):
            return client.post("/api/assistente/context", json={"question": domanda}).get_json()

        def prepara(voce):
            elenco = chiedi("Mostra i promemoria WhatsApp di domani")
            riga = next(r for r in elenco["lex_unified_chat"]["renderer_blocks"] if r.get("title") == f"Appuntamento {voce}")
            comando = riga["actions"][0]["prompt"]
            proposta = chiedi(comando)["lex_unified_chat"]["renderer_blocks"]
            assert len(proposta) == 2
            assert voce in proposta[0]["title"]
            assert not inviati
            return comando, proposta[-1]["actions"][0]["prompt"]

        comando, scaduta = prepara("Uno")
        agenda.cambia_stato(comando.rsplit(" ", 1)[-1], StatoAppuntamento.ANNULLATO)
        assert "sono cambiati" in chiedi(scaduta)["answer"]
        assert not inviati
        _, conferma = prepara("Due")
        assert "Promemoria inviati: 1." in chiedi(conferma)["answer"]
        assert inviati == ["+390000000002"]
        assert "non è più valida" in chiedi(conferma)["answer"]


def test_lex_procura_omonimi_sceglie_cf_e_fascicolo_senza_scambiare_anagrafica(tmp_path: Path):
    from pct.clienti import GestioneClienti, Indirizzo, TipoCliente
    from pct.fascicoli import GestioneFascicoli, TipoFascicolo
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug)
    db = StudioDB.get(paths["STUDIO_DB"])
    clienti = GestioneClienti(paths["CLIENTI_DB"], studio_db=db)
    primo = next(c for c in clienti.tutti() if c.codice_fiscale == "MSCMRC80A01H501Z")
    secondo = clienti.nuovo(TipoCliente.PERSONA_FISICA, nome="Marco", cognome="Moscato",
                             codice_fiscale="MSCMRC81A01H501C")
    clienti.aggiorna(secondo.id, indirizzo_residenza=Indirizzo(
        via="Via Collaudo Milano", civico="2", comune="Milano", provincia="MI", cap="20100",
    ))
    fascicoli = GestioneFascicoli(
        paths["FASCICOLI_DB"], documents_dir=paths["FASCICOLI_DOCS"], studio_db=db,
    )
    for cliente, sede in ((primo, "Palmi"), (secondo, "Milano")):
        fascicoli.nuovo(
            f"Collaudo procura {sede}", TipoFascicolo.CIVILE, id_cliente=cliente.id,
            nome_cliente=cliente.nome_completo, numero_rg="345", anno_rg=2026, tribunale=f"Tribunale di {sede}",
        )

    with app.test_client() as client:
        _login(client, studio, admin)

        def chat(domanda):
            response = client.post("/api/assistente/chat", json={"messages": [{"role": "user", "content": domanda}]})
            evento = next(riga for riga in response.get_data(as_text=True).splitlines() if riga.startswith("data: {"))
            return json.loads(evento[6:])["payload"]

        sconosciuto = chat("Genera una procura alle liti per Giacomo Collaudofittizio")
        assert "Non ho trovato un cliente visibile in anagrafica" in sconosciuto["answer"]
        assert "Nessuna bozza è stata creata" in sconosciuto["answer"]

        base = "Genera una procura alle liti per Marco Moscato"
        riferimento = ", RG 345/2026 presso il Tribunale di Palmi"
        ambigua = chat(base + riferimento)
        assert "Anteprima della procura" not in ambigua["answer"]
        opzioni = next(blocco["items"] for blocco in ambigua["lex_unified_chat"]["renderer_blocks"]
                       if blocco.get("title") == "Scegli il cliente")
        scelta = next(voce["prompt"] for voce in opzioni if primo.id.lower() in voce["prompt"].lower())
        assert len(opzioni) == 2
        scheda = chat(f"Leggi l’anagrafica del cliente ID {primo.id}")
        prepara_procura = next(
            voce["prompt"] for blocco in scheda["lex_unified_chat"]["renderer_blocks"]
            for voce in blocco.get("items", []) if voce.get("label") == "Prepara una procura alle liti"
        )
        assert prepara_procura == f"Genera l’atto modello CIV_PROC_001 per il cliente ID {primo.id}"
        assert secondo.id not in prepara_procura
        for domanda in (scelta, prepara_procura + riferimento,
                        base + f" con codice fiscale {primo.codice_fiscale}" + riferimento):
            risposta = chat(domanda)["answer"]
            assert "Anteprima della procura" in risposta, (domanda, risposta)
            bozza = risposta.split("Anteprima della procura", 1)[1]
            assert primo.codice_fiscale in bozza and "Via Roma" in bozza
            assert secondo.codice_fiscale not in bozza and "Via Collaudo Milano" not in bozza
        domanda_invertita = "Genera una procura alle liti per RG 345/2026 presso il Tribunale di Palmi per il cliente "
        con_fascicolo = chat(domanda_invertita + f"codice fiscale {primo.codice_fiscale}")["answer"]
        bozza_invertita = con_fascicolo.split("Anteprima della procura", 1)[1]
        assert primo.codice_fiscale in bozza_invertita and "Via Roma" in bozza_invertita
        assert "345/2026" in bozza_invertita and "Palmi" in bozza_invertita
        fascicolo_discordante = chat(domanda_invertita + f"codice fiscale {secondo.codice_fiscale}")["answer"]
        assert "Anteprima della procura" not in fascicolo_discordante
        incompatibile = chat(base + f" con codice fiscale {secondo.codice_fiscale}" + riferimento)["answer"]
        assert "Anteprima della procura" not in incompatibile
        assert primo.codice_fiscale not in incompatibile and "Via Roma" not in incompatibile
        modello_inesistente = chat(scelta.replace("CIV_PROC_001", "CIV_PROC_99999"))["answer"]
        assert "Il codice indicato non è presente nel catalogo atti" in modello_inesistente
        assert "Anteprima della procura" not in modello_inesistente


def test_lex_apre_acquisizione_pst_e_accesso_atti_pdp_del_fascicolo(tmp_path: Path):
    from urllib.parse import parse_qs, urlsplit

    from pct.fascicoli import GestioneFascicoli, TipoFascicolo
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug)
    archivio = GestioneFascicoli(
        paths["FASCICOLI_DB"], documents_dir=paths["FASCICOLI_DOCS"], studio_db=StudioDB.get(paths["STUDIO_DB"]),
    )
    civile = archivio.nuovo(
        "Collaudo PST", TipoFascicolo.CIVILE, numero_rg="345", anno_rg=2026, tribunale="Tribunale di Palmi",
    )
    penale = archivio.nuovo(
        "Collaudo PDP", TipoFascicolo.PENALE, numero_rg="345", anno_rg=2026, tribunale="Tribunale di Roma",
    )
    archivio.aggiorna(civile.id, registro_portale="CC", id_dfa="DFA-COLLAUDO")

    with app.test_client() as client:
        _login(client, studio, admin)

        def apri(portale, fascicolo_id):
            domanda = f"Apri l’acquisizione guidata {portale} del fascicolo ID {fascicolo_id}"
            return client.post("/api/assistente/context", json={"question": domanda}).get_json()

        pst = apri("PST", civile.id)["lex_unified_chat"]["renderer_blocks"][0]
        destinazione = urlsplit(pst["actions"][0]["href"])
        parametri = parse_qs(destinazione.query)
        assert destinazione.path == "/portali/pst/acquisizione"
        assert parametri["fascicolo_id"] == [civile.id]
        assert parametri["ufficio"] == ["Tribunale di Palmi"]
        assert parametri["numero"] == ["345"]
        assert parametri["anno"] == ["2026"]
        assert parametri["registro_portale"] == ["CC"]
        assert parametri["id_dfa"] == ["DFA-COLLAUDO"]

        pdp = apri("PDP", penale.id)["lex_unified_chat"]["renderer_blocks"][0]
        assert pdp["actions"][0]["href"] == f"/fascicoli/{penale.id}?pdp=accesso#penale-pdp"
        assert {"label": "Ufficio giudiziario", "value": "Tribunale di Roma"} in pdp["fields"]
        assert {"label": "Registro", "value": "345/2026"} in pdp["fields"]
        assert "non è compatibile" in apri("PDP", civile.id)["answer"]
        assert "non è compatibile" in apri("PST", penale.id)["answer"]


def test_lex_inventario_documenti_portale_non_nasconde_atti_omonimi(tmp_path: Path):
    from urllib.parse import parse_qs, urlsplit

    from pct.fascicoli import GestioneFascicoli, TipoDocumento, TipoFascicolo
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug)
    archivio = GestioneFascicoli(
        paths["FASCICOLI_DB"], documents_dir=paths["FASCICOLI_DOCS"], studio_db=StudioDB.get(paths["STUDIO_DB"]),
    )
    fascicolo = archivio.nuovo(
        "Collaudo atti con lo stesso nome", TipoFascicolo.CIVILE,
        numero_rg="345", anno_rg=2026, tribunale="Tribunale di Palmi",
    )
    depositi = {}
    for identificativo in ("DOC-1", "DOC-2"):
        depositi[identificativo] = archivio.sincronizza_deposito_portale(
            fascicolo.id, fonte="PolisWeb / PST", id_deposito_esterno=f"BUSTA-{identificativo}",
            documenti_portale=[{
                "id_documento": identificativo, "nome": "atto.pdf", "tipo_atto": "Memoria",
                "data_deposito": "2026-03-29", "disponibile": True,
            }],
        )
    archivio.aggiungi_documento(
        fascicolo.id, "atto.pdf", TipoDocumento.MEMORIA, b"Contenuto acquisito",
        fonte_documento="PST", nome_portale="atto.pdf", id_documento_portale="DOC-1",
        id_deposito_pct=depositi["DOC-1"].id,
    )

    with app.test_client() as client:
        _login(client, studio, admin)
        risposta = client.post("/api/assistente/context", json={
            "question": f"Elenca i documenti del portale del fascicolo ID {fascicolo.id}",
        }).get_json()
        blocchi = risposta["lex_unified_chat"]["renderer_blocks"]
        schede = {
            campi["ID sul portale"]: (campi, blocco)
            for blocco in blocchi if blocco["type"] == "client_card"
            for campi in [{campo["label"]: campo["value"] for campo in blocco["fields"]}]
        }
        assert set(schede) == {"DOC-1", "DOC-2"}
        assert schede["DOC-1"][0]["Disponibilità"] == "In archivio"
        azioni_archivio = {azione["label"]: azione for azione in schede["DOC-1"][1]["actions"]}
        download = client.get(azioni_archivio["Scarica documento"]["href"])
        assert download.status_code == 200 and download.data == b"Contenuto acquisito"
        dettagli = client.post("/api/assistente/context", json={
            "question": azioni_archivio["Metadati del documento"]["prompt"],
        }).get_json()
        scheda_dettagli = dettagli["lex_unified_chat"]["renderer_blocks"][0]
        assert {"label": "ID documento nel portale", "value": "DOC-1"} in scheda_dettagli["fields"]
        domanda = f"Apri il documento ID ministeriale DOC-1 nel fascicolo ID {fascicolo.id}"
        apertura = client.post("/api/assistente/context", json={"question": domanda}).get_json()
        originale = apertura["lex_unified_chat"]["renderer_blocks"][0]["items"][0]["href"]
        assert originale == azioni_archivio["Scarica documento"]["href"].removesuffix("/scarica") + "/visualizza"
        assente = client.post("/api/assistente/context", json={
            "question": domanda.replace("DOC-1", "DOC-2"),
        }).get_json()
        assert "ancora da acquisire" in assente["answer"]
        azioni_mancante = assente["lex_unified_chat"]["renderer_blocks"][0]["items"]
        assert len(azioni_mancante) == 1
        fuori_pagina = client.post("/api/assistente/context", json={
            "question": domanda.replace("DOC-1", "DOC-2") + " corrispondenze pagina 2",
        }).get_json()
        assert "Le corrispondenze sono disponibili" in fuori_pagina["answer"]
        assert not fuori_pagina.get("lex_unified_chat")
        dettagli_portale = client.post("/api/assistente/context", json={
            "question": f"Mostra i metadati del documento ID ministeriale DOC-2 nel fascicolo ID {fascicolo.id}",
        }).get_json()
        scheda_portale = dettagli_portale["lex_unified_chat"]["renderer_blocks"][0]
        campi_portale = {campo["label"]: campo["value"] for campo in scheda_portale["fields"]}
        assert campi_portale["Disponibilità"] == "Da acquisire"
        assert campi_portale["ID sul portale"] == "DOC-2"
        assert campi_portale["ID deposito sul portale"] == "BUSTA-DOC-2"
        assert campi_portale["Data deposito"] == "29/03/2026"
        inesistente = client.post("/api/assistente/context", json={
            "question": domanda.replace("DOC-1", "DOC-999"),
        }).get_json()
        assert "Non ho trovato il documento richiesto" in inesistente["answer"]
        assert schede["DOC-2"][0]["Disponibilità"] == "Da acquisire"
        assert schede["DOC-2"][0]["ID deposito sul portale"] == "BUSTA-DOC-2"
        assert not schede["DOC-2"][1].get("actions")
        azione = next(
            voce for blocco in blocchi for voce in blocco.get("items", [])
            if voce["label"].startswith("Vai all’acquisizione")
        )
        assert azioni_mancante[0]["href"] == azione["href"]
        destinazione = parse_qs(urlsplit(azione["href"]).query)
        assert destinazione["fascicolo_id"] == [fascicolo.id]
        assert destinazione["id_documento"] == ["DOC-2"]
        assert destinazione["id_deposito"] == ["BUSTA-DOC-2"]
        assert destinazione["ufficio"] == ["Tribunale di Palmi"]
        assert destinazione["numero"] == ["345"]
        assert destinazione["anno"] == ["2026"]
        assert destinazione["single_document"] == ["1"]

        def inventario_filtrato(criterio):
            return client.post("/api/assistente/context", json={
                "question": f"Elenca i documenti del portale del fascicolo ID {fascicolo.id} {criterio}",
            }).get_json()

        for criterio in ("con ID documento doc-2", "con ID deposito sul portale «BUSTA-DOC-2»"):
            filtrato = inventario_filtrato(criterio)
            schede_filtrate = [
                blocco for blocco in filtrato["lex_unified_chat"]["renderer_blocks"] if blocco["type"] == "client_card"
            ]
            assert len(schede_filtrate) == 1
            assert {"label": "ID sul portale", "value": "DOC-2"} in schede_filtrate[0]["fields"]
        assert "non contiene documenti" in inventario_filtrato("con ID documento DOC")["answer"]
        archiviato_per_busta = inventario_filtrato("con ID deposito BUSTA-DOC-1")
        scheda_archiviata = archiviato_per_busta["lex_unified_chat"]["renderer_blocks"][0]
        assert {"label": "ID sul portale", "value": "DOC-1"} in scheda_archiviata["fields"]
        assert {"label": "Disponibilità", "value": "In archivio"} in scheda_archiviata["fields"]


def test_lex_distingue_sentenze_omonime_censite_nel_catalogo_pst(tmp_path: Path, monkeypatch):
    from pct.clienti import GestioneClienti
    from pct.fascicoli import GestioneFascicoli, TipoFascicolo
    from pct.pst_servizi_catalogo import SERVIZIO_PST_DOCUMENTI_FASCICOLO
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug)
    db = StudioDB.get(paths["STUDIO_DB"])
    cliente = next(iter(GestioneClienti(paths["CLIENTI_DB"], studio_db=db).tutti()))
    archivio = GestioneFascicoli(paths["FASCICOLI_DB"], documents_dir=paths["FASCICOLI_DOCS"], studio_db=db)
    fascicolo = archivio.nuovo(
        "Collaudo sentenze", TipoFascicolo.CIVILE, id_cliente=cliente.id, nome_cliente=cliente.nome_completo,
        numero_rg="345", anno_rg=2026, tribunale="Tribunale di Palmi",
    )
    archivio.aggiorna(fascicolo.id, codice_ufficio_portale="0800570099", registro_portale="CC")
    for riferimento, giorno in (("S-1", "29"), ("S-2", "30")):
        archivio.sincronizza_deposito_portale(
            fascicolo.id, fonte="PolisWeb / PST", id_deposito_esterno=f"B-{riferimento}",
            servizio_portale=SERVIZIO_PST_DOCUMENTI_FASCICOLO, documenti_portale=[{
                "id_documento": riferimento, "nome": "sentenza.pdf", "tipo_atto": "Sentenza",
                "data_deposito": f"2026-03-{giorno}", "numero_fascicolo": "345", "anno_fascicolo": "2026",
                "codice_ufficio_portale": "0800570099", "registro_portale": "CC",
            }],
        )

    with app.test_client() as client:
        _login(client, studio, admin)
        risposta = client.post("/api/assistente/context", json={
            "question": f"Sintetizza la sentenza del cliente {cliente.nome_completo} con RG 345/2026 ufficio Tribunale di Palmi",
        }).get_json()
        assert "Acquisisci il PDF" in risposta["answer"]
        schede = risposta["lex_unified_chat"]["renderer_blocks"]
        assert {scheda["actions"][0]["label"] for scheda in schede} == {"Acquisisci · S-1", "Acquisisci · S-2"}
        campi = [{campo["label"]: campo["value"] for campo in scheda["fields"]} for scheda in schede]
        assert {voce["ID deposito sul portale"] for voce in campi} == {"B-S-1", "B-S-2"}
        assert {voce["Data deposito"] for voce in campi} == {"29/03/2026", "30/03/2026"}
        from urllib.parse import parse_qs, urlsplit

        for scheda in schede:
            acquisizione, verifica = scheda["actions"]
            id_documento = acquisizione["label"].split(" · ")[1]
            assert verifica["label"] == f"Verifica con PolisWeb · {id_documento}"
            parametri = parse_qs(urlsplit(verifica["href"]).query)
            assert parametri["verifica_pst"] == ["1"]
            assert parametri["id_documento"] == [id_documento]
            assert parametri["ufficio_codice"] == ["0800570099"]
            assert "id_documento_archiviato" not in parametri

        chiamate = []

        def verifica_registro(fascicolo_richiesto, *, auth_mode, documento_portale, cliente):
            chiamate.append((fascicolo_richiesto.id, auth_mode, documento_portale, cliente.id))
            return {
                "ok": True, "numero": "345", "anno": "2026", "ufficio": "Tribunale di Palmi",
                "codice_ufficio": "0800570099", "registro": "CC", "id_fascicolo": "PST-COLLAUDO",
                "consultato_il": "2026-03-30T12:00:00+02:00", "occorrenze_documento": 1,
                "riscontro_documento": "metadati", "riscontro_cliente": "identificativo",
            }

        monkeypatch.setitem(app.extensions, "polisweb_aggiornamento_registro", {"canale": lambda: "reale"})
        monkeypatch.setattr("web.services.polisweb_fascicolo_sync.verifica_fascicolo_nel_registro", verifica_registro)
        richiesta = f"Sintetizza la sentenza del cliente {cliente.nome_completo} con RG 345/2026 ufficio Tribunale di Palmi"
        server = client.post("/api/assistente/context", json={"question": richiesta}).get_json()
        scelta = next(scheda["actions"][1] for scheda in server["lex_unified_chat"]["renderer_blocks"]
                      if scheda["actions"][1]["label"].endswith("S-2"))
        riscontro = client.post("/api/assistente/context", json={"question": scelta["prompt"]}).get_json()
        assert "PolisWeb ha restituito un fascicolo corrispondente" in riscontro["answer"]
        assert chiamate == [(fascicolo.id, "reale", "S-2", cliente.id)]
        respinto = client.post("/api/assistente/context", json={"question": scelta["prompt"].replace("S-2", "S-999")}).get_json()
        assert "non risulta nel catalogo acquisito" in respinto["answer"]
        assert len(chiamate) == 1


def test_lex_elenca_e_apre_solo_sentenza_eml_con_rg_e_ufficio_coincidenti(tmp_path: Path, monkeypatch):
    from email.message import EmailMessage
    from hashlib import sha256
    from urllib.parse import parse_qs, urlsplit

    import fitz

    from pct.clienti import GestioneClienti
    from pct.fascicoli import GestioneFascicoli, TipoDocumento, TipoFascicolo
    from pct.tenant import GestioneTenant
    from tests.test_pec_allegati_firmati import _busta_cades

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    db = StudioDB.get(paths["STUDIO_DB"])
    cliente = GestioneClienti(db_path=paths["CLIENTI_DB"], studio_db=db).tutti()[0]
    fascicoli = GestioneFascicoli(db_path=paths["FASCICOLI_DB"], documents_dir=paths["FASCICOLI_DOCS"], studio_db=db)
    fascicolo = fascicoli.nuovo(
        "Fascicolo EML di collaudo", TipoFascicolo.CIVILE, id_cliente=cliente.id, nome_cliente=cliente.nome_completo,
        numero_rg="23", anno_rg=2026, tribunale="Tribunale di Palmi",
    )

    def pdf_sentenza(ufficio, esito, epigrafe="TRA Marco Moscato e la controparte.\n", titolo="SENTENZA"):
        with fitz.open() as pdf:
            pdf.new_page().insert_text(
                (65, 65),
                f"TRIBUNALE DI {ufficio.upper()}\nRG 23/2026\n{titolo}\n{epigrafe}"
                "Il giudice ha esaminato la domanda e la documentazione depositata dalle parti.\n"
                f"P.Q.M.\n{esito}.",
            )
            return pdf.tobytes()

    messaggio = EmailMessage()
    messaggio["Subject"] = "Atto archiviato per collaudo"
    messaggio.set_content("Testo del messaggio controllato.")
    validi = {f"Sentenza {n}.pdf": pdf_sentenza("Palmi", f"Il giudice decide sulla domanda {n}") for n in range(1, 8)}
    errato = "Sentenza di altro ufficio.pdf"
    for nome, documento in {**validi, errato: pdf_sentenza("Reggio Calabria", "Il giudice rigetta la domanda")}.items():
        messaggio.add_attachment(documento, maintype="application", subtype="pdf", filename=nome)
    fascicoli.aggiungi_documento(fascicolo.id, "Comunicazione.eml", TipoDocumento.ALTRO, messaggio.as_bytes())

    with app.test_client() as client:
        _login(client, studio, admin)

        def chiedi(domanda, **riferimenti):
            risposta = client.post("/api/assistente/context", json={"question": domanda, **riferimenti})
            assert risposta.status_code == 200
            return risposta.get_json()

        elenco = f"Elenca le sentenze allegate del fascicolo ID {fascicolo.id}"
        prima = chiedi(elenco)
        assert "Pagina 1 di 2" in prima["answer"], prima["answer"]
        schede = prima["lex_unified_chat"]["renderer_blocks"]
        assert [b["title"] for b in schede if b["type"] == "client_card"] == list(validi)[:6]
        successiva = schede[-1]["items"][0]["prompt"]
        ultima = chiedi(successiva)
        assert "Pagina 2 di 2" in ultima["answer"]
        scheda = ultima["lex_unified_chat"]["renderer_blocks"][0]
        assert scheda["title"] == "Sentenza 7.pdf"
        apri, riassumi = [azione["prompt"] for azione in scheda["actions"] if "prompt" in azione]
        impronta = sha256(validi["Sentenza 7.pdf"]).hexdigest()
        assert impronta in apri and errato not in str(ultima)
        diversa = chiedi(apri.replace(impronta, "0" * 64))
        assert "non è disponibile o non coincide più" in diversa["answer"]
        assert not diversa.get("lex_unified_chat")

        aperta = chiedi(apri)
        pdf = next(b for b in aperta["lex_unified_chat"]["renderer_blocks"] if b["type"] == "sentenza_pdf")
        assert client.get(pdf["href"]).data == validi["Sentenza 7.pdf"]
        sintesi = chiedi(riassumi)
        testo = next(b["text"] for b in sintesi["lex_unified_chat"]["renderer_blocks"] if b["type"] == "document_text")
        assert "domanda 7" in testo
        assert "rigetta la domanda" not in testo
        assert "Ultima pagina" in chiedi(elenco + " pagina 3")["answer"]

        from pct.email_client import EmailRicevuta, GestioneEmailRicevute
        from web.services.email_storage_runtime import create_email_mailbox

        pdf_pec = pdf_sentenza("Palmi", "La domanda depositata via PEC è accolta")
        nome_firmata_pec = "Sentenza firmata PEC.pdf.p7m"
        pdf_firmata_pec = pdf_sentenza("Palmi", "Conferma la decisione del giudizio di opposizione")
        busta_firmata_pec = _busta_cades(pdf_firmata_pec)
        nome_generico_pec = "provvedimento-905.pdf"
        pdf_generico_pec = pdf_sentenza("Palmi", "Pronuncia accoglimento sulla querela", titolo="S E N T E N Z A")
        provvedimento_estraneo = pdf_sentenza(
            "Palmi", "Fissa l’udienza", titolo="ORDINANZA",
            epigrafe="TRA Marco Moscato e la controparte.\nRichiamata la sentenza di altro giudizio.\n",
        )
        with app.app_context():
            casella = create_email_mailbox(paths["EMAIL_CASELLA_DB"])
            for messaggio_id, nome, dati in (
                ("pec-esatta", "Sentenza PEC.pdf", pdf_pec),
                ("pec-duplicata", "Sentenza PEC duplicata.pdf", pdf_pec),
                ("pec-firmata", nome_firmata_pec, busta_firmata_pec),
                ("pec-generica", nome_generico_pec, pdf_generico_pec),
                ("pec-ordinanza", "Sentenza nome errato.pdf", provvedimento_estraneo),
                ("pec-errata", errato, pdf_sentenza("Reggio Calabria", "Rigetta la domanda")),
            ):
                mime = "application/pkcs7-mime" if nome.endswith(".p7m") else "application/pdf"
                allegato = casella._salva_allegato(messaggio_id, nome, dati)
                casella._carica()[messaggio_id] = EmailRicevuta(
                    id=messaggio_id, allegati=[{**allegato, "nome": nome, "size": len(dati), "mime": mime}],
                    mittente="cancelleria@giustiziacert.test",
                    oggetto="Provvedimento depositato RG 23/2026" if messaggio_id == "pec-generica" else "Sentenza depositata RG 23/2026",
                    data="2026-12-01T12:00:00+01:00",
                )
            for i in range(205):
                messaggio_id = f"pec-altra-pratica-{i:03}"
                casella._carica()[messaggio_id] = EmailRicevuta(
                    id=messaggio_id, mittente="cancelleria@giustiziacert.test",
                    oggetto=f"Sentenza depositata RG {1000 + i}/2026", data="2026-12-02T12:00:00+01:00",
                )
            casella._salva()

        percorso_originale = GestioneEmailRicevute.percorso_allegato
        percorsi_in_transito = []

        def percorso_durante_riordino(casella, email, indice):
            if email.id == "pec-esatta":
                percorsi_in_transito.append(email.id)
                return tmp_path / "allegato-spostato.pdf"
            return percorso_originale(casella, email, indice)

        with monkeypatch.context() as riordino:
            riordino.setattr(GestioneEmailRicevute, "percorso_allegato", percorso_durante_riordino)
            seconda_con_pec = chiedi(elenco + " pagina 2")
        assert percorsi_in_transito == ["pec-esatta"]
        schede = seconda_con_pec["lex_unified_chat"]["renderer_blocks"]
        dalla_pec, = [voce for voce in schede if voce.get("title", "").startswith("Sentenza PEC")]
        assert {voce["label"]: voce["value"] for voce in dalla_pec["fields"]}["Provenienza"] == "PEC"
        azione = next(voce for voce in dalla_pec["actions"] if voce["label"] == "Mostra il PDF")
        leggi = chiedi(azione["prompt"])
        pdf = next(voce for voce in leggi["lex_unified_chat"]["renderer_blocks"] if voce["type"] == "sentenza_pdf")
        assert client.get(pdf["href"]).data == pdf_pec
        assert errato not in repr(seconda_con_pec)

        ulteriori = {f"Sentenza {n}.pdf": pdf_sentenza("Palmi", f"Il giudice decide sulla domanda {n}")
                     for n in range(8, 14)}
        seconda_mail = EmailMessage()
        seconda_mail["Subject"] = "Altre sentenze di collaudo"
        seconda_mail.set_content("Testo del secondo messaggio.")
        for nome, documento in ulteriori.items():
            seconda_mail.add_attachment(documento, maintype="application", subtype="pdf", filename=nome)
        nome_generico_eml = "atto 842.pdf"
        pdf_generico_eml = pdf_sentenza("Palmi", "Decide sul ricorso di collaudo")
        seconda_mail.add_attachment(pdf_generico_eml, maintype="application", subtype="pdf", filename=nome_generico_eml)
        nome_firmata = "Sentenza firmata.pdf.p7m"
        pdf_firmata = pdf_sentenza(
            "Palmi", "Accoglie la domanda di diritto di passaggio", epigrafe="Frontespizio: Marco Moscato.\n",
        )
        busta_firmata = _busta_cades(pdf_firmata)
        seconda_mail.add_attachment(busta_firmata, maintype="application", subtype="pkcs7-mime", filename=nome_firmata)
        seconda_mail.add_attachment(
            b"%PDF-1.7\nPDF danneggiato", maintype="application", subtype="pdf", filename="Sentenza illeggibile.pdf",
        )
        seconda_mail.add_attachment(
            b"Allegato senza busta CMS", maintype="application", subtype="pkcs7-mime", filename="Sentenza non firmata.pdf.p7m",
        )
        fascicoli.aggiungi_documento(fascicolo.id, "Altra comunicazione.eml", TipoDocumento.ALTRO, seconda_mail.as_bytes())

        indice = {}
        for pagina in range(1, 4):
            risultato = chiedi(f"{elenco} pagina {pagina}")
            assert f"Pagina {pagina} di 3" in risultato["answer"]
            raccolte = risultato["lex_unified_chat"]["renderer_blocks"]
            for voce in raccolte:
                if voce["type"] == "client_card":
                    assert voce["title"] not in indice
                    indice[voce["title"]] = voce
        assert set(indice) == {*validi, *ulteriori, dalla_pec["title"], nome_firmata, nome_firmata_pec,
                               nome_generico_pec, nome_generico_eml}
        for nome, documento in ((nome_generico_pec, pdf_generico_pec), (nome_generico_eml, pdf_generico_eml)):
            azioni_generico = {azione["label"]: azione for azione in indice[nome]["actions"]}
            blocchi_generico = chiedi(azioni_generico["Mostra il PDF"]["prompt"])["lex_unified_chat"]["renderer_blocks"]
            pdf = next(voce for voce in blocchi_generico if voce["type"] == "sentenza_pdf")
            assert client.get(pdf["href"]).data == documento
        for nome, originale, interno, frase in (
            (nome_firmata, busta_firmata, pdf_firmata, "diritto di passaggio"),
            (nome_firmata_pec, busta_firmata_pec, pdf_firmata_pec, "giudizio di opposizione"),
        ):
            azioni_firmata = {azione["label"]: azione for azione in indice[nome]["actions"]}
            comando_firmata = azioni_firmata["Mostra il PDF"]["prompt"]
            impronta = sha256(originale).hexdigest()
            assert impronta in comando_firmata
            lettura_firmata = chiedi(comando_firmata)
            assert "R.G. e ufficio giudiziario coincidono" in lettura_firmata["answer"]
            if nome == nome_firmata:
                assert "Il riscontro come parte identificata nell’epigrafe è assente" in lettura_firmata["answer"]
            firmata = lettura_firmata["lex_unified_chat"]["renderer_blocks"]
            pdf = next(voce for voce in firmata if voce["type"] == "sentenza_pdf")
            anteprima = client.get(pdf["href"])
            assert anteprima.mimetype == "application/pdf" and anteprima.data == interno
            assert client.get(pdf["href"].replace(impronta, "0" * 64)).status_code == 409
            assert client.get(azioni_firmata["Scarica la sentenza originale"]["href"]).data == originale
            testo_firmata = chiedi(azioni_firmata["Sintetizza la sentenza"]["prompt"])["lex_unified_chat"]["renderer_blocks"]
            assert any(frase in voce.get("text", "") for voce in testo_firmata)
        scheda = indice["Sentenza 13.pdf"]
        visualizza = next(azione["prompt"] for azione in scheda["actions"] if azione["label"] == "Mostra il PDF")
        ritrovata = chiedi(visualizza)
        documento = next(voce for voce in ritrovata["lex_unified_chat"]["renderer_blocks"] if voce["type"] == "sentenza_pdf")
        assert client.get(documento["href"]).data == ulteriori["Sentenza 13.pdf"]

        elenco_archivio = f"Elenca le sentenze archiviate del fascicolo ID {fascicolo.id}"
        assert "Non risultano sentenze archiviate" in chiedi(elenco_archivio)["answer"]
        for nome, documento in validi.items():
            fascicoli.aggiungi_documento(fascicolo.id, nome, TipoDocumento.SENTENZA, documento)
        prima_archiviata = chiedi(elenco_archivio)
        assert "Pagina 1 di 2" in prima_archiviata["answer"]
        schede = prima_archiviata["lex_unified_chat"]["renderer_blocks"]
        seconda_archiviata = chiedi(schede[-1]["items"][0]["prompt"])
        assert "Pagina 2 di 2" in seconda_archiviata["answer"]
        ultima, navigazione = seconda_archiviata["lex_unified_chat"]["renderer_blocks"]
        assert {voce["title"] for voce in schede[:-1]} | {ultima["title"]} == set(validi)
        assert navigazione["items"][0]["label"] == "Pagina precedente"
        aperta = chiedi(ultima["actions"][0]["prompt"])
        pdf = next(b for b in aperta["lex_unified_chat"]["renderer_blocks"] if b["type"] == "sentenza_pdf")
        assert client.get(pdf["href"]).data == validi[ultima["title"]]
        assert "Ultima pagina" in chiedi(elenco_archivio + " pagina 3")["answer"]

        consultazioni = []

        def riscontra(fascicolo_richiesto, *, documento_portale, **_):
            consultazioni.append((fascicolo_richiesto.id, documento_portale))
            return {"ok": False, "requires_local_signer": True, "message": "Riscontro con smart card."}

        monkeypatch.setattr("web.services.polisweb_fascicolo_sync.verifica_fascicolo_nel_registro", riscontra)
        verifica = "Verifica questa sentenza con PolisWeb"
        riferimento = leggi["riferimento_sentenza"]
        sbagliato = riferimento.replace(sha256(pdf_pec).hexdigest(), "0" * 64)
        assert "non è disponibile o non coincide più" in chiedi(verifica, riferimento_sentenza=sbagliato)["answer"]
        assert consultazioni == []

        sola_pratica = chiedi(verifica, riferimento_sentenza=riferimento)
        assert "Questo riscontro riguarda il fascicolo" in sola_pratica["answer"]
        assert consultazioni == [(fascicolo.id, "")]

        fascicoli.aggiungi_documento(
            fascicolo.id, "Sentenza ministeriale diversa.pdf", TipoDocumento.SENTENZA,
            validi["Sentenza 1.pdf"], id_documento_portale="ID-ALTRO-PDF",
        )
        copia = fascicoli.aggiungi_documento(
            fascicolo.id, "Copia della sentenza PEC.pdf", TipoDocumento.SENTENZA, pdf_pec,
            id_documento_portale="ID-STESSO-PDF",
        )
        con_pdf = chiedi(verifica, riferimento_sentenza=riferimento)
        assert consultazioni[-1] == (fascicolo.id, "ID-STESSO-PDF")
        azioni = con_pdf["lex_unified_chat"]["renderer_blocks"][-1]["items"]
        query = parse_qs(urlsplit(azioni[0]["href"]).query)
        assert query["id_documento_archiviato"] == [copia.id]
        assert query["impronta_documento_archiviato"] == [sha256(pdf_pec).hexdigest()]


def test_lex_distingue_catalogo_polisweb_pdf_archiviato_e_originale_da_verificare(tmp_path: Path):
    import fitz

    from pct.clienti import GestioneClienti
    from pct.fascicoli import GestioneFascicoli, TipoDocumento, TipoFascicolo
    from pct.pst_servizi_catalogo import SERVIZIO_PST_DOCUMENTI_FASCICOLO
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    db = StudioDB.get(paths["STUDIO_DB"])
    cliente = GestioneClienti(db_path=paths["CLIENTI_DB"], studio_db=db).tutti()[0]
    fascicoli = GestioneFascicoli(db_path=paths["FASCICOLI_DB"], documents_dir=paths["FASCICOLI_DOCS"], studio_db=db)
    fascicolo = fascicoli.nuovo(
        "Consultazione del registro", TipoFascicolo.LAVORO, id_cliente=cliente.id, nome_cliente=cliente.nome_completo,
        numero_rg="95", anno_rg=2026, tribunale="Tribunale di Palmi", codice_ufficio_portale="PALMI",
        registro_portale="LAVORO", sub_procedimento="2",
    )
    anagrafica = {
        "codice_ufficio_portale": "PALMI", "numero_fascicolo": "00095", "anno_fascicolo": "2026",
        "registro_portale": "LAVORO", "sub_procedimento": "2", "tipo_atto": "SENTENZA",
    }
    fascicoli.sincronizza_deposito_portale(
        fascicolo.id, fonte="PolisWeb / PST", servizio_portale=SERVIZIO_PST_DOCUMENTI_FASCICOLO,
        id_deposito_esterno="DEP-PALMI-95", tipo_atto="SENTENZA",
        documenti_portale=[
            {**anagrafica, "id_documento": "DOC-95", "nome": "Sentenza 95.pdf"},
            {**anagrafica, "id_documento": "DOC-ERRATO", "nome": "Sentenza di altra sede.pdf",
             "codice_ufficio_portale": "REGGIO"},
        ],
    )
    with app.test_client() as client:
        _login(client, studio, admin)

        def chiedi():
            risposta = client.post("/api/assistente/context", json={"question": (
                "Mostra la sentenza del cliente Marco Moscato con RG 95/2026 presso Tribunale di Palmi; "
                "registro Lavoro; subprocedimento 2"
            )})
            assert risposta.status_code == 200
            return risposta.get_json()

        prima = chiedi()
        blocchi = prima["lex_unified_chat"]["renderer_blocks"]
        assert not any(b["type"] == "sentenza_pdf" for b in blocchi)
        assert any(b.get("title") == "Sentenza 95.pdf" for b in blocchi)
        assert "DOC-95" in str(blocchi)
        assert "DOC-ERRATO" not in str(blocchi)

        with fitz.open() as pdf:
            pdf.new_page().insert_text(
                (65, 65),
                "TRIBUNALE DI PALMI\nRG 95/2026\nSENTENZA\nTRA Marco Moscato e la controparte.\n"
                "Il giudice ha esaminato la domanda e la documentazione depositata dalle parti.\nP.Q.M.\nAccoglie.",
            )
            originale = pdf.tobytes()
        fascicoli.aggiungi_documento(fascicolo.id, "Sentenza 95.pdf", TipoDocumento.SENTENZA,
                                     originale, id_documento_portale="DOC-95")
        archiviata = chiedi()
        assert "Registro verificato nel catalogo: LAVORO." in archiviata["answer"]
        assert "Subprocedimento verificato: 2." in archiviata["answer"]
        blocchi = archiviata["lex_unified_chat"]["renderer_blocks"]
        pdf_archiviato = next(b for b in blocchi if b["type"] == "sentenza_pdf")
        assert client.get(pdf_archiviato["href"]).data == originale
        allineamento = next(b for b in blocchi if b.get("title") == "Allineamento del fascicolo con PolisWeb")
        campi = {f["label"]: f["value"] for f in allineamento["fields"]}
        assert campi["Riscontro del documento"] == "Corrispondenza nel catalogo acquisito"
        assert campi["Confronto con l’originale ministeriale"] == "Confronto dei byte da eseguire"


def test_lex_dettagli_agenda_e_scadenziario_scelgono_il_fascicolo_esatto(tmp_path, monkeypatch):
    from pct.agenda import Agenda, TipoAppuntamento
    from pct.auth import Utente
    from pct.fascicoli import GestioneFascicoli, TipoDocumento, TipoFascicolo
    from pct.pec_pipeline import PecAuditRepository
    from pct.scadenziario import GestioneScadenziario, TipoTermine
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path, multi_tenant=True)
    percorsi = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    db = StudioDB.get(percorsi["STUDIO_DB"])
    fascicoli = GestioneFascicoli(
        db_path=percorsi["FASCICOLI_DB"], documents_dir=percorsi["FASCICOLI_DOCS"], studio_db=db,
    )
    agenda = Agenda(db_path=percorsi["AGENDA_DB"], studio_db=db)
    termini = GestioneScadenziario(db_path=percorsi["SCADENZIARIO_DB"], studio_db=db)
    righe = {}
    for giorno, citta in enumerate(("Palmi", "Reggio Calabria"), 21):
        pratica = fascicoli.nuovo(f"Fascicolo {citta}", TipoFascicolo.CIVILE,
                                  numero_rg="881", anno_rg=2026, tribunale=f"Tribunale di {citta}")
        evento = agenda.aggiungi("Esame istruttorio", TipoAppuntamento.UDIENZA, f"2027-01-{giorno}T11:00",
                                 durata_minuti=60, luogo=f"Aula {citta}", id_fascicolo=pratica.id)
        scadenza = termini.nuova("Deposito memoria", TipoTermine.DEPOSITO_MEMORIA, "2027-01-19",
                                 id_fascicolo=pratica.id, note=f"Nota {citta}")
        righe[citta] = pratica, evento, scadenza

    pratica_palmi = righe["Palmi"][0]
    fonte_registrata = fascicoli.aggiungi_documento(
        pratica_palmi.id, "Fonte della scadenza.txt", TipoDocumento.ALTRO, b"Fonte di collaudo.",
    )
    fonte = termini.nuova(
        "Termine con fonte", TipoTermine.DEPOSITO_MEMORIA, "2027-01-21", id_fascicolo=pratica_palmi.id,
        note=f"PEC_DOCUMENT_PRESIDIO:docpresidio:{pratica_palmi.id}:{fonte_registrata.id}:prova:1",
    )
    senza_file = termini.nuova(
        "Termine con fonte rimossa", TipoTermine.DEPOSITO_MEMORIA, "2027-01-21", id_fascicolo=pratica_palmi.id,
        note=f"PEC_DOCUMENT_PRESIDIO:docpresidio:{pratica_palmi.id}:NON-PRESENTE:prova:1",
    )

    pec_audit = PecAuditRepository(Path(percorsi["EMAIL_CASELLA_DB"]).parent / "pec_audit.sqlite", tenant_id=studio.slug)
    messaggio = pec_audit.ingest_mime(
        b"From: fonte@example.test\r\nTo: studio@example.test\r\nSubject: Fonte del termine\r\n\r\nProva\r\n",
        account_email="studio@example.test", enqueue=False,
    )
    fonte_pec = termini.nuova(
        "Termine da PEC", TipoTermine.DEPOSITO_MEMORIA, "2027-01-21", id_fascicolo=pratica_palmi.id,
        source_message_id=messaggio["id"],
    )

    with app.test_client() as client:
        _login(client, studio, admin)

        def chat(domanda):
            response = client.post("/api/assistente/chat", json={"messages": [{"role": "user", "content": domanda}]})
            assert response.status_code == 200
            evento = next(riga for riga in response.get_data(as_text=True).splitlines() if riga.startswith("data: {"))
            return json.loads(evento[6:])["payload"]

        pratica, evento, scadenza = righe["Palmi"]
        for comando, richiesta_id, tipo, atteso, indirizzo in [
            ("Mostra i dettagli dell’udienza Esame istruttorio", f"Mostra l’udienza ID {evento.id}",
             "dettaglio_appuntamento", "Aula Palmi", f"/agenda/{evento.id}"),
            ("Mostra i dettagli della scadenza Deposito memoria", f"Mostra la scadenza ID {scadenza.id}",
             "dettaglio_scadenza", "Nota Palmi", f"/scadenziario/{scadenza.id}"),
        ]:
            ambiguo = chat(comando)
            assert "Più" in ambiguo["answer"] and not ambiguo.get("lex_unified_chat")
            esito = chat(f"{comando} del fascicolo ID {pratica.id}")
            assert esito["query_type"] == tipo
            blocchi = esito["lex_unified_chat"]["renderer_blocks"]
            assert atteso in str(blocchi) and "Reggio Calabria" not in str(blocchi)
            assert indirizzo in str(blocchi)
            assert atteso in str(chat(richiesta_id)["lex_unified_chat"]["renderer_blocks"])
            altro_fascicolo = righe["Reggio Calabria"][0].id
            negato = chat(f"{richiesta_id} del fascicolo ID {altro_fascicolo}")
            assert "Non ho trovato" in negato["answer"] and not negato.get("lex_unified_chat")

        dettaglio = chat(f"Mostra la scadenza ID {fonte.id}")
        azioni = dettaglio["lex_unified_chat"]["renderer_blocks"][1]["items"]
        assert {"label": "Apri il documento nel fascicolo",
                "href": f"/fascicoli/{pratica_palmi.id}/documenti/{fonte_registrata.id}/visualizza"} in azioni
        dettaglio = chat(f"Mostra la scadenza ID {senza_file.id}")
        azioni = dettaglio["lex_unified_chat"]["renderer_blocks"][1]["items"]
        assert all(azione["label"] != "Apri il documento nel fascicolo" for azione in azioni)

        domanda_pec = f"Mostra la scadenza ID {fonte_pec.id}"
        dettaglio = chat(domanda_pec)
        azioni = dettaglio["lex_unified_chat"]["renderer_blocks"][1]["items"]
        assert any(azione["label"] == "Apri la fonte PEC" and messaggio["id"] in azione["href"] for azione in azioni)
        permesso = Utente.ha_permesso
        with monkeypatch.context() as limitato:
            limitato.setattr(Utente, "ha_permesso", lambda utente, chiave:
                             chiave != "messaggi.leggi" and permesso(utente, chiave))
            dettaglio = chat(domanda_pec)
            assert "Termine da PEC" in repr(dettaglio) and messaggio["id"] not in repr(dettaglio)


def test_lex_archivia_i_byte_originali_e_controlla_la_sostituzione(tmp_path, monkeypatch):
    import base64
    from hashlib import sha256
    from uuid import uuid4

    import fitz

    from pct.fascicoli import GestioneFascicoli, TipoFascicolo
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path, multi_tenant=True)
    percorsi = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    def archivio():
        return GestioneFascicoli(db_path=percorsi["FASCICOLI_DB"], documents_dir=percorsi["FASCICOLI_DOCS"],
                                studio_db=StudioDB.get(percorsi["STUDIO_DB"]))

    pratica = archivio().nuovo("Fascicolo allegati QA", TipoFascicolo.CIVILE)

    def pdf(testo):
        with fitz.open() as documento:
            pagina = documento.new_page()
            pagina.insert_text((50, 50), testo)
            pagina.insert_text((50, 130), "La pagina contiene testo nativo, leggibile senza il riconoscimento ottico.")
            pagina.insert_text((50, 160), "I riferimenti di collaudo restano identici nelle diverse versioni del PDF.")
            return documento.tobytes()

    originale = pdf("Documento originale di collaudo")
    aggiornato = pdf("Documento di collaudo aggiornato")

    with app.test_client() as client:
        _login(client, studio, admin)

        def chat(domanda, **extra):
            risposta = client.post("/api/assistente/chat", json={
                "messages": [{"role": "user", "content": domanda}], **extra,
            })
            assert risposta.status_code == 200
            evento = next(riga for riga in risposta.get_data(as_text=True).splitlines() if riga.startswith("data: {"))
            return json.loads(evento[6:])["payload"]

        def proponi(domanda, dati, nome):
            allegato = {"id": uuid4().hex, "name": nome, "archive_sha256": sha256(dati).hexdigest()}
            esito = chat(domanda, archive_attachments=[allegato])
            scheda, = esito["lex_unified_chat"]["renderer_blocks"]
            azione, = scheda["actions"]
            assert azione["requires_confirmation"]
            return azione["prompt"]

        def conferma(comando, dati):
            return chat(comando, archive_file=base64.b64encode(dati).decode("ascii"))

        archivia = f"Archivia l’allegato nel fascicolo ID {pratica.id}"
        assert "Allega un solo file" in chat(archivia)["answer"]
        assert "un solo fascicolo visibile" in chat(archivia.replace(pratica.id, "inesistente"))["answer"]
        dato_allegato = {"id": uuid4().hex, "name": "Collaudo.pdf", "archive_sha256": sha256(originale).hexdigest()}
        assert "file originale non è più disponibile" in chat(
            archivia, archive_attachments=[{**dato_allegato, "archive_sha256": ""}],
        )["answer"]
        vecchio = proponi(archivia, originale, "Collaudo.pdf")
        archivio().aggiorna(pratica.id, tribunale="Tribunale di Palmi")
        assert "riferimenti del fascicolo sono cambiati" in conferma(vecchio, originale)["answer"]
        assert not archivio().get(pratica.id).documenti
        comando = proponi(archivia, originale, "Collaudo.pdf")
        assert "file originale non è più disponibile" in chat(comando)["answer"]
        assert "file originale non è leggibile" in chat(comando, archive_file="%%%")["answer"]
        nonce, allegato_atteso = comando.rsplit(" ", 1)
        allegato_diverso = "f" * 32 if allegato_atteso != "f" * 32 else "a" * 32
        assert "non è più valida" in conferma(f"{nonce} {allegato_diverso}", originale)["answer"]
        assert "Il file non coincide" in conferma(comando, aggiornato)["answer"]
        assert not archivio().get(pratica.id).documenti
        esito = conferma(comando, originale)
        assert "lex_unified_chat" in esito, esito["answer"]
        [documento] = archivio().get(pratica.id).documenti
        [scheda] = esito["lex_unified_chat"]["renderer_blocks"]
        download = next(a["href"] for a in scheda["actions"] if a["href"].endswith("/scarica"))
        assert client.get(download).data == originale
        assert "non è più valida" in conferma(comando, originale)["answer"]

        sostituisci = f"Sostituisci il documento ID {documento.id} con l’allegato nel fascicolo ID {pratica.id}"
        comando = proponi(sostituisci, aggiornato, "Collaudo.pdf")
        assert client.get(download).data == originale
        assert "Nuova versione salvata" in conferma(comando, aggiornato)["answer"]
        assert client.get(download).data == aggiornato
        [recente] = archivio().get(pratica.id).documenti
        assert recente.id == documento.id and recente.hash_sha256 == sha256(aggiornato).hexdigest()
        [precedente] = recente.versioni
        assert precedente.hash_sha256 == sha256(originale).hexdigest()

        riferimento = f"documento ID {documento.id} nel fascicolo ID {pratica.id}"
        storico = chat(f"Mostra le versioni del {riferimento}")
        _, attuale, storica = storico["lex_unified_chat"]["renderer_blocks"]
        assert attuale["title"] == "Versione attuale" and storica["title"] == "Versione 1"
        scarica_storica = next(a["href"] for a in storica["actions"] if a.get("kind") == "download")
        assert client.get(scarica_storica).data == originale
        assert client.get(attuale["actions"][0]["href"]).data == aggiornato
        confronto = next(a["prompt"] for a in storica["actions"] if a["label"] == "Confronta con la versione attuale")
        esito = chat(confronto)
        assert "Confronto del testo estratto" in esito["answer"], esito["answer"]
        modifica, *_ = esito["lex_unified_chat"]["renderer_blocks"]
        differenza = {riga["label"]: riga["value"] for riga in modifica["fields"]}
        assert "Documento originale di collaudo" in differenza["Prima"]
        assert "Documento di collaudo aggiornato" in differenza["Dopo"]
        confronto_byte = next(a["prompt"] for a in storica["actions"] if "byte per byte" in a["label"])
        diverso = chat(confronto_byte)
        assert "contenuti binari diversi" in diverso["answer"]
        assert [client.get(riga["actions"][0]["href"]).data
                for riga in diverso["lex_unified_chat"]["renderer_blocks"]] == [originale, aggiornato]
        assert "file completi" in chat(confronto_byte + " pagina 1")["answer"]
        assert "due versioni diverse" in chat(f"Confronta le versioni 1 e 1 del {riferimento}")["answer"]
        assert "una sola pagina" in chat(confronto + " da pagina 1 a pagina 2")["answer"]
        assert "Indica il numero" in chat(f"Sintetizza le versioni del {riferimento}")["answer"]
        assert "non è nello storico" in chat(f"Mostra la versione 100 del {riferimento}")["answer"]
        assert "disponibile in 1 pagine" in chat(f"Mostra le versioni del {riferimento} pagina 2")["answer"]
        assert "non è disponibile" in chat(f"Confronta le versioni 1 e 100 del {riferimento}")["answer"]
        letta = chat(f"Leggi la versione 1 del {riferimento} pagina 1")
        assert "Documento originale di collaudo" in str(letta["lex_unified_chat"]["renderer_blocks"])
        sintetizzata = chat(f"Sintetizza la versione attuale del {riferimento}")
        assert "Documento di collaudo aggiornato" in str(sintetizzata["lex_unified_chat"]["renderer_blocks"])
        ripristina = next(a["prompt"] for a in storica["actions"] if "ripristino" in a["label"])
        assert "un solo fascicolo visibile" in chat(ripristina.replace(pratica.id, "inesistente"))["answer"]
        assert "un solo documento presente" in chat(ripristina.replace(documento.id, "inesistente"))["answer"]
        proposta = chat(ripristina)["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]
        from pct.auth import Utente

        permesso = Utente.ha_permesso
        with monkeypatch.context() as limitato:
            limitato.setattr(Utente, "ha_permesso", lambda utente, chiave:
                             chiave != "fascicoli.scrivi" and permesso(utente, chiave))
            assert "non consente di ripristinare" in chat(proposta)["answer"]
        assert client.get(download).data == aggiornato
        assert "Versione 1 ripristinata" in chat(proposta)["answer"]
        assert client.get(download).data == originale
        assert "non è più valida" in chat(proposta)["answer"]
        assert "coincidono byte per byte" in chat(confronto_byte)["answer"]
        assert "stesso testo" in chat(confronto)["answer"]
        assert [v.hash_sha256 for v in archivio().get(pratica.id).documenti[0].versioni] == [
            sha256(originale).hexdigest(), sha256(aggiornato).hexdigest(),
        ]

        assert "coincide con il file corrente" in chat(ripristina)["answer"]
        assert "non è nello storico" in chat(ripristina.replace("versione 1", "versione 100"))["answer"]
        seconda_versione = ripristina.replace("versione 1", "versione 2")
        obsoleta = chat(seconda_versione)["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]
        nuova = pdf("Versione di collaudo 3")
        archivio().sostituisci_documento(pratica.id, documento.id, "Collaudo.pdf", nuova)
        assert "cambiato" in chat(obsoleta)["answer"]
        assert client.get(download).data == nuova

        for numero in range(4, 10):
            archivio().sostituisci_documento(pratica.id, documento.id, "Collaudo.pdf", pdf(f"Versione di collaudo {numero}"))
        prima = chat(f"Mostra le versioni del {riferimento}")
        assert "Pagina 1 di 2" in prima["answer"]
        copertina, *righe_prima, prossima = prima["lex_unified_chat"]["renderer_blocks"]
        [azione] = prossima["items"]
        assert azione["label"] == "Pagina successiva"
        seconda = chat(azione["prompt"])
        assert "Pagina 2 di 2" in seconda["answer"]
        copertina_due, *righe_seconda, precedente = seconda["lex_unified_chat"]["renderer_blocks"]
        assert copertina == copertina_due
        assert {riga["title"] for riga in righe_prima}.isdisjoint(riga["title"] for riga in righe_seconda)
        assert len(righe_prima) + len(righe_seconda) == len(archivio().get(pratica.id).documenti[0].versioni) + 1
        [azione] = precedente["items"]
        assert azione["label"] == "Pagina precedente"
        assert chat(azione["prompt"])["lex_unified_chat"]["renderer_blocks"] == prima["lex_unified_chat"]["renderer_blocks"]


def test_lex_modifica_scheda_anagrafica_e_conserva_i_dati_non_selezionati(tmp_path):
    from pct.clienti import GestioneClienti, TipoCliente
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    archivio = GestioneClienti(db_path=paths["CLIENTI_DB"], studio_db=StudioDB.get(paths["STUDIO_DB"]))
    cliente, = archivio.tutti()
    archivio.nuovo(TipoCliente.PERSONA_GIURIDICA, ragione_sociale="Azienda Verifica", partita_iva="01234567890")

    with app.test_client() as client:
        _login(client, studio, admin)

        def lex(domanda):
            response = client.post("/api/assistente/context", json={"question": domanda})
            assert response.status_code == 200
            return response.get_json()

        def prepara(campi):
            scheda, = lex(comando + campi)["lex_unified_chat"]["renderer_blocks"]
            return scheda["actions"][0]["prompt"]

        comando = f"Modifica la scheda del cliente ID {cliente.id}; "
        assert "Indica la scheda e i campi" in lex(comando + "Campo inesistente ABC")["answer"]
        assert "Indica una sola scheda" in lex("Modifica la scheda del cliente Inesistente; Note Test")["answer"]
        assert "persone giuridiche" in lex(comando + "Ragione sociale Ditta Prova")["answer"]
        assert "persone fisiche" in lex("Modifica la scheda del cliente Azienda Verifica; Nome Marco")["answer"]
        assert "già registrati" in lex(comando + "Email marco.moscato@example.test")["answer"]
        assert "tipo di documento" in lex(comando + "Tipo documento Sconosciuto")["answer"]

        vecchia = prepara("Note Prima revisione")
        archivio.aggiorna(cliente.id, note="Valore aggiornato dallo studio")
        assert "scheda cliente è cambiata" in lex(vecchia)["answer"]
        assert archivio.get(cliente.id).note == "Valore aggiornato dallo studio"

        campi = "Email nuovo@example.test; Residenza Via Verdi, 5, 89029 Taurianova (RC); Numero documento COLLAUDO125"
        conferma = prepara(campi)
        assert archivio.get(cliente.id).recapiti.email == cliente.recapiti.email
        assert "aggiornata" in lex(conferma)["answer"]
        salvato = GestioneClienti(db_path=paths["CLIENTI_DB"], studio_db=StudioDB.get(paths["STUDIO_DB"])).get(cliente.id)
        assert salvato.recapiti.email == "nuovo@example.test"
        assert salvato.recapiti.pec == cliente.recapiti.pec
        assert salvato.indirizzo_residenza.via == "Via Verdi"
        assert salvato.documento.numero == "COLLAUDO125"
        assert salvato.note == "Valore aggiornato dallo studio"
        assert "non è più valida" in lex(conferma)["answer"]


def test_lex_note_faldone_condivise_con_la_scrittura_nativa(tmp_path, monkeypatch):
    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    with app.test_client() as client:
        _login(client, studio, admin)

        def lex(domanda):
            response = client.post("/api/assistente/context", json={"question": domanda})
            assert response.status_code == 200
            return response.get_json()

        elenco = client.get("/api/v1/ui/clienti").get_json()["items"]
        cliente = next(voce for voce in elenco if voce["name"] == "Moscato Marco")
        ambito = f"del faldone del cliente ID {cliente['id']}"
        lettura = f"Leggi le note {ambito}"
        endpoint = f"/clienti/{cliente['id']}/faldone/note"

        def scrivi_nativo(sezione, testo):
            risposta = client.post(endpoint, json={"sezione": sezione, "testo": testo}).get_json()
            assert risposta["ok"], risposta

        def proposta(sezione, testo):
            domanda = f'Aggiorna la nota della sezione {sezione} {ambito} a "{testo}"'
            return lex(domanda)

        assert "non contiene note" in lex(lettura)["answer"]
        assert "una sola scheda" in lex("Mostra le note del faldone del cliente Inesistente")["answer"]
        assert "sezione valida" in proposta("_riservata", "Testo")["answer"]
        scrivi_nativo("Mandato", "Prima nota")
        scrivi_nativo("Contatti", "Conservare il recapito principale")
        assert "già registrato" in proposta("mandato", "Prima nota")["answer"]
        vecchia = proposta("mandato", "Modifica superata")["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]
        scrivi_nativo("Mandato", "Revisione nativa")
        assert "sono cambiate" in lex(vecchia)["answer"]

        scheda, = proposta("mandato", "Nota aggiornata")["lex_unified_chat"]["renderer_blocks"]
        assert scheda["subtitle"] == "Mandato"
        conferma = scheda["actions"][0]["prompt"]
        assert "Nota aggiornata" not in str(lex(lettura)["lex_unified_chat"]["renderer_blocks"])
        assert "aggiornata nel faldone" in lex(conferma)["answer"]
        campi = lex(lettura)["lex_unified_chat"]["renderer_blocks"][0]["fields"]
        assert {"label": "Mandato", "value": "Nota aggiornata"} in campi
        assert {"label": "Contatti", "value": "Conservare il recapito principale"} in campi
        assert "non è più valida" in lex(conferma)["answer"]

        scrivi_nativo("Mandáto", "Sezione distinta")
        assert "Più sezioni corrispondono" in proposta("mandato", "Non scegliere automaticamente")["answer"]
        campi = lex(lettura)["lex_unified_chat"]["renderer_blocks"][0]["fields"]
        assert {"label": "Mandáto", "value": "Sezione distinta"} in campi

        permesso = type(admin).ha_permesso
        with monkeypatch.context() as limitato:
            limitato.setattr(type(admin), "ha_permesso", lambda utente, chiave: chiave != "clienti.scrivi" and permesso(utente, chiave))
            assert "non consente di aggiornare" in proposta("Contatti", "Modifica negata")["answer"]
            assert "Conservare il recapito principale" in repr(lex(lettura))
        with monkeypatch.context() as limitato:
            limitato.setattr(type(admin), "ha_permesso", lambda utente, chiave: chiave != "clienti.leggi" and permesso(utente, chiave))
            rifiuto = lex(lettura)
            assert "non consente di consultare" in rifiuto["answer"] and "Nota aggiornata" not in repr(rifiuto)


def test_lex_modifica_dati_fascicolo_con_etichette_e_conferma(tmp_path):
    from pct.fascicoli import GestioneFascicoli, TipoFascicolo
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    fascicoli = GestioneFascicoli(
        db_path=paths["FASCICOLI_DB"], documents_dir=paths["FASCICOLI_DOCS"], studio_db=StudioDB.get(paths["STUDIO_DB"]),
    )
    pratica = fascicoli.nuovo("Procedimento di collaudo", TipoFascicolo.CIVILE, numero_rg="95", anno_rg=2026,
                             tribunale="Tribunale di Palmi", note="Nota originale")
    with app.test_client() as client:
        _login(client, studio, admin)

        def lex(domanda):
            response = client.post("/api/assistente/context", json={"question": domanda})
            assert response.status_code == 200
            return response.get_json()

        def prepara(campi):
            risposta = lex(comando + campi)
            pulsanti = risposta["lex_unified_chat"]["renderer_blocks"][-1]
            return pulsanti["items"][0]["prompt"]

        comando = f"Aggiorna i dati del fascicolo ID {pratica.id}"
        assert "Giudice = Maria Rossi" in lex(comando)["answer"]
        for campi in ("; Giudice = Rossi; Giudice = Verdi", "; Numero RG = 96", "; mia nota"):
            assert "Campo = valore" in lex(comando + campi)["answer"]
        assert "Scegli una sola operazione" in lex(comando + "; Note = A; Aggiungi nota = B")["answer"]
        assert "titolo del fascicolo è obbligatorio" in lex(comando + "; Titolo = ")["answer"]
        assert "già i valori" in lex(comando + "; Titolo = Procedimento di collaudo")["answer"]

        vecchia = prepara(' {"giudice":"Modifica superata"}')
        fascicoli.aggiorna(pratica.id, note="Ultima nota dello studio")
        assert "fascicolo è cambiato" in lex(vecchia)["answer"]

        conferma = prepara("; Giudice = Maria Rossi; Sezione = Civile; Aggiungi nota = Nominativo verificato.")
        assert "Dati del fascicolo aggiornati" in lex(conferma)["answer"]
        assert "non è più disponibile" in lex(conferma)["answer"]
        aggiornato = GestioneFascicoli(
            db_path=paths["FASCICOLI_DB"], documents_dir=paths["FASCICOLI_DOCS"], studio_db=StudioDB.get(paths["STUDIO_DB"]),
        ).get(pratica.id)
        assert aggiornato.giudice == "Maria Rossi"
        assert aggiornato.sezione == "Civile"
        assert aggiornato.note == "Ultima nota dello studio\nNominativo verificato."
        assert aggiornato.numero_rg == "95"
        assert aggiornato.tribunale == "Tribunale di Palmi"


def test_lex_modifica_soggetto_preservando_identita_e_collegamenti(tmp_path):
    from pct.fascicoli import GestioneFascicoli, TipoFascicolo
    from pct.soggetti import GestioneSoggetti, RuoloSoggetto, TipoSoggetto
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    db = StudioDB.get(paths["STUDIO_DB"])
    fascicoli = GestioneFascicoli(db_path=paths["FASCICOLI_DB"], documents_dir=paths["FASCICOLI_DOCS"], studio_db=db)
    pratica = fascicoli.nuovo("Collaudo testimonianza", TipoFascicolo.CIVILE)
    archivio = GestioneSoggetti(paths["SOGGETTI_DB"], paths["SOGGETTI_PARTI_DB"], studio_db=db)
    soggetto = archivio.crea(TipoSoggetto.PERSONA_FISICA, nome="Piero", cognome="Collaudo", qualifica="Collaudatore")
    archivio.aggiungi_parte(pratica.id, soggetto.id, RuoloSoggetto.TESTIMONE, note="Annotazione da conservare")

    with app.test_client() as client:
        _login(client, studio, admin)

        def lex(domanda):
            response = client.post("/api/assistente/context", json={"question": domanda})
            assert response.status_code == 200
            return response.get_json()

        def prepara(campi):
            scheda, = lex(comando + campi)["lex_unified_chat"]["renderer_blocks"]
            return scheda["actions"][0]["prompt"]

        comando = f"Modifica la scheda del soggetto ID {soggetto.id}; "
        assert "Indica la scheda" in lex(comando + "Campo inesistente ABC")["answer"]
        assert "Indica una sola scheda" in lex("Modifica la scheda del soggetto Inesistente; Note Test")["answer"]
        assert "già registrati" in lex(comando + "Qualifica Collaudatore")["answer"]
        assert "non corrispondono al tipo" in lex(comando + "Ragione sociale Esempio")["answer"]
        assert "già una scheda anagrafica" in lex(comando + "Nome Marco; Cognome Moscato")["answer"]

        vecchia = prepara("Note Prima revisione")
        archivio.aggiorna(soggetto.id, note="Valore aggiornato dallo studio")
        assert "scheda soggetto è cambiata" in lex(vecchia)["answer"]

        conferma = prepara("Qualifica Consulente tecnico; Tag revisione, collaudo")
        assert "Consulente tecnico" not in client.get(f"/api/v1/ui/soggetti/{soggetto.id}/modifica").get_data(as_text=True)
        assert "aggiornata" in lex(conferma)["answer"]
        assert "Consulente tecnico" in client.get(f"/api/v1/ui/soggetti/{soggetto.id}/modifica").get_data(as_text=True)
        nuovo_archivio = GestioneSoggetti(paths["SOGGETTI_DB"], paths["SOGGETTI_PARTI_DB"], studio_db=db)
        legame, salvato = next(iter(nuovo_archivio.parti_fascicolo(pratica.id)))
        assert legame.ruolo == RuoloSoggetto.TESTIMONE
        assert legame.note == "Annotazione da conservare"
        assert salvato.id == soggetto.id
        assert salvato.note == "Valore aggiornato dallo studio"
        assert salvato.tag == ["revisione", "collaudo"]
        assert "non è più valida" in lex(conferma)["answer"]

        assert "collegato a un fascicolo" in lex(f"Elimina il soggetto ID {soggetto.id}")["answer"]
        assert "Indica una sola scheda" in lex("Elimina il soggetto Inesistente")["answer"]
        eliminabile = nuovo_archivio.crea(TipoSoggetto.PERSONA_FISICA, nome="Pietro", cognome="Collaudo")
        comando_elimina = f"Elimina il soggetto ID {eliminabile.id}"

        def prepara_eliminazione():
            [scheda] = lex(comando_elimina)["lex_unified_chat"]["renderer_blocks"]
            assert {"label": "ID soggetto", "value": eliminabile.id} in scheda["fields"]
            return scheda["actions"][0]["prompt"]

        vecchia_eliminazione = prepara_eliminazione()
        nuovo_archivio.aggiorna(eliminabile.id, note="Cambio da conservare fino alla nuova conferma")
        assert "scheda soggetto è cambiata" in lex(vecchia_eliminazione)["answer"]
        conferma_eliminazione = prepara_eliminazione()
        assert client.get(f"/api/v1/ui/soggetti/{eliminabile.id}/modifica").status_code == 200
        assert "eliminato" in lex(conferma_eliminazione)["answer"]
        assert client.get(f"/api/v1/ui/soggetti/{eliminabile.id}/modifica").status_code == 404
        assert "non è più valida" in lex(conferma_eliminazione)["answer"]
        assert client.get(f"/api/v1/ui/soggetti/{soggetto.id}/modifica").status_code == 200

        primo = nuovo_archivio.crea(TipoSoggetto.PERSONA_FISICA, nome="Alberto", cognome="Collaudo")
        secondo = nuovo_archivio.crea(TipoSoggetto.PERSONA_FISICA, nome="Anna", cognome="Collaudo")

        assert "almeno due ID soggetto distinti" in lex(f"Elimina i soggetti {primo.id}, ID {primo.id}")["answer"]
        assert "non è accessibile" in lex(f"Elimina i soggetti ID {primo.id}, inesistente")["answer"]
        assert "soggetto collegato" in lex(f"Elimina i soggetti ID {primo.id}, {soggetto.id}")["answer"]
        gruppo = f"Elimina i soggetti ID {primo.id}, ID {secondo.id}"

        def conferma_gruppo():
            schede = lex(gruppo)["lex_unified_chat"]["renderer_blocks"]
            assert [voce["fields"][0]["value"] for voce in schede[:-1]] == [primo.id, secondo.id]
            return schede[-1]["items"][0]["prompt"]

        revisione_precedente = conferma_gruppo()
        nuovo_archivio.aggiorna(secondo.id, note="Cambio a una sola scheda")
        assert "Una scheda è cambiata" in lex(revisione_precedente)["answer"]
        for voce in (primo, secondo):
            assert client.get(f"/api/v1/ui/soggetti/{voce.id}/modifica").status_code == 200
        eliminazione = conferma_gruppo()
        assert "2 schede soggetto eliminate" in lex(eliminazione)["answer"]
        assert "non è più valida" in lex(eliminazione)["answer"]
        for voce in (primo, secondo):
            assert client.get(f"/api/v1/ui/soggetti/{voce.id}/modifica").status_code == 404
        assert client.get(f"/api/v1/ui/soggetti/{soggetto.id}/modifica").status_code == 200

        recapito = f"Imposta la PEC del testimone del fascicolo ID {pratica.id} a prova@pec.example.test"
        [scheda] = lex(recapito)["lex_unified_chat"]["renderer_blocks"]
        conferma_recapito = next(azione["prompt"] for azione in scheda["actions"] if azione.get("requires_confirmation"))
        collega = nuovo_archivio.crea(TipoSoggetto.PERSONA_FISICA, nome="Alba", cognome="Collaudo")
        nuovo_archivio.aggiungi_parte(pratica.id, collega.id, RuoloSoggetto.TESTIMONE)
        assert "ruolo nel fascicolo è cambiato" in lex(conferma_recapito)["answer"]
        assert not nuovo_archivio.get(soggetto.id).recapiti.pec
        [scheda] = lex(recapito.replace("testimone del", "testimone «Piero Collaudo» del"))["lex_unified_chat"]["renderer_blocks"]
        conferma_recapito = next(azione["prompt"] for azione in scheda["actions"] if azione.get("requires_confirmation"))
        assert "PEC aggiornata" in lex(conferma_recapito)["answer"]
        rileggi = GestioneSoggetti(paths["SOGGETTI_DB"], paths["SOGGETTI_PARTI_DB"], studio_db=db)
        assert rileggi.get(soggetto.id).recapiti.pec == "prova@pec.example.test"
        assert not rileggi.get(collega.id).recapiti.pec


def test_lex_conferma_solo_il_collegamento_di_pagamento_esatto_e_ancora_atteso(tmp_path):
    from pct.clienti import GestioneClienti, TipoCliente
    from pct.fatturazione import GestioneFatturazione, VoceParcella
    from pct.pagamenti import GestionePagamenti
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    db = StudioDB.get(paths["STUDIO_DB"])
    anagrafiche = GestioneClienti(db_path=paths["CLIENTI_DB"], studio_db=db)
    cliente, = anagrafiche.tutti()
    altro_cliente = anagrafiche.nuovo(TipoCliente.PERSONA_FISICA, nome="Piero", cognome="Collaudo")
    fatture = GestioneFatturazione(db_path=paths["FATTURAZIONE_DB"], studio_db=db)
    pagamenti = GestionePagamenti(paths["PAGAMENTI_DIR"], studio_db=db)

    def crea_link(anagrafica, importo, causale):
        parcella = fatture.crea(id_cliente=anagrafica.id, voci=[VoceParcella(descrizione=causale, prezzo_unitario=importo)])
        return pagamenti.crea_link(parcella.id, anagrafica.id, parcella.netto_a_pagare, causale)

    primo = crea_link(cliente, 42.50, "Rimborso collaudo")
    secondo = crea_link(cliente, 13.00, "Diritti collaudo")
    nascosto = crea_link(altro_cliente, 80.00, "Non visibile")

    with app.test_client() as client:
        _login(client, studio, admin)

        def lex(domanda):
            response = client.post("/api/assistente/context", json={"question": domanda})
            assert response.status_code == 200
            return response.get_json()

        def prepara(link):
            risposta = lex(f"Segna il link di pagamento ID {link.id} del cliente ID {cliente.id} come fallito")
            actions = risposta["lex_unified_chat"]["renderer_blocks"][-1]["items"]
            assert link.token not in repr(risposta)
            return next(azione["prompt"] for azione in actions if azione.get("requires_confirmation"))

        def stato(link):
            gestore = GestionePagamenti(paths["PAGAMENTI_DIR"], studio_db=db)
            return next(item.stato for item in gestore.tutti_link() if item.id == link.id)

        comando = "Mostra i link di pagamento attesi del cliente Marco Moscato"
        elenco = lex(comando)
        assert primo.id in repr(elenco) and secondo.id in repr(elenco)
        assert nascosto.id not in repr(elenco)
        assert primo.token not in repr(elenco)
        assert "disponibili in 1 pagine" in lex(comando + " pagina 2")["answer"]
        assert "Non risultano" in lex(f"Mostra il link di pagamento ID {nascosto.id} del cliente ID {cliente.id}")["answer"]
        assert "un solo cliente" in lex("Mostra i link di pagamento del cliente Inesistente")["answer"]

        vecchia = prepara(secondo)
        nativo = client.post(f"/api/v1/ui/incassi-pagamenti/{secondo.id}/stato", json={
            "stato": "FALLITO", "expected_state": "ATTESO",
        })
        assert nativo.status_code == 200 and nativo.get_json()["ok"]
        assert "collegamento è cambiato" in lex(vecchia)["answer"]

        proposta = prepara(primo)
        assert stato(primo) == "ATTESO"
        assert "segnato come fallito" in lex(proposta)["answer"]
        assert stato(primo) == "FALLITO" and stato(secondo) == "FALLITO" and stato(nascosto) == "ATTESO"
        assert "non è più valida" in lex(proposta)["answer"]
        assert "un link atteso" in lex(f"Segna il link di pagamento ID {primo.id} come fallito")["answer"]
        esportazione = lex(f"Esporta i link di pagamento ID {primo.id} del cliente ID {cliente.id} in CSV")
        href = esportazione["lex_unified_chat"]["renderer_blocks"][0]["items"][0]["href"]
        csv = client.get(href)
        assert csv.status_code == 200 and csv.mimetype == "text/csv"
        contenuto = csv.get_data(as_text=True)
        assert primo.descrizione in contenuto and secondo.descrizione not in contenuto
        assert primo.token not in contenuto


def test_lex_procedimenti_distingue_annotazioni_fascicoli_e_uffici(tmp_path):
    from pct.clienti import GestioneClienti, TipoCliente
    from pct.fascicoli import GestioneFascicoli, TipoFascicolo
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    db = StudioDB.get(paths["STUDIO_DB"])
    clienti = GestioneClienti(db_path=paths["CLIENTI_DB"], studio_db=db)
    cliente, = clienti.tutti()
    altro = clienti.nuovo(TipoCliente.PERSONA_FISICA, nome="Piero", cognome="Collaudo")
    fascicoli = GestioneFascicoli(db_path=paths["FASCICOLI_DB"], documents_dir=paths["FASCICOLI_DOCS"], studio_db=db)

    with app.test_client() as client:
        _login(client, studio, admin)

        def lex(domanda):
            response = client.post("/api/assistente/context", json={"question": domanda})
            assert response.status_code == 200
            return response.get_json()

        oggetto = f"cliente ID {cliente.id}"
        elenco = f"Mostra i procedimenti del {oggetto}"
        comando = f"Aggiungi un procedimento per il {oggetto}; RG 0023/2026"
        assert "Nessun procedimento visibile" in lex(elenco)["answer"]
        assert "Indica una sola scheda" in lex("Mostra i procedimenti del cliente Inesistente")["answer"]
        assert "separati da un punto e virgola" in lex(f"Aggiungi un procedimento per il {oggetto}")["answer"]
        assert "data di apertura valida" in lex(comando + " presso il Tribunale di Palmi; data apertura 2026-02-31")["answer"]
        assert "denominazione completa" in lex(comando + " presso Palmi")["answer"]

        studio_nativo = client.post(f"/clienti/{cliente.id}/procedimento", data={
            "numero_rg": "23", "anno": "2026", "tribunale": "Tribunale di Palmi",
            "data_apertura": "2026-02-21", "descrizione": "Annotazione da gestionale",
        })
        assert studio_nativo.status_code == 302
        pratica = fascicoli.nuovo("Fascicolo collegato di Palmi", TipoFascicolo.CIVILE, id_cliente=cliente.id,
                                  numero_rg="23", anno_rg=2026, tribunale="Tribunale di Palmi")
        sfondo = fascicoli.nuovo("Fascicolo di altro cliente", TipoFascicolo.CIVILE, id_cliente=altro.id,
                                 numero_rg="23", anno_rg=2026, tribunale="Tribunale di Palmi")

        def prepara(ufficio):
            proposta = lex(comando + f" presso il {ufficio}; data apertura 2026-05-30; descrizione Nuova annotazione")
            scheda, = proposta["lex_unified_chat"]["renderer_blocks"]
            return scheda["actions"][0]["prompt"]

        assert "già annotato" in lex(comando + " presso il Tribunale di Palmi")["answer"]
        vecchia = prepara("Tribunale di Milano")
        cliente_corrente = GestioneClienti(db_path=paths["CLIENTI_DB"], studio_db=db)
        cliente_corrente.aggiorna(cliente.id, note="Nuova revisione della scheda")
        assert "scheda cliente è cambiata" in lex(vecchia)["answer"]

        conferma = prepara("Tribunale di Milano")
        assert "Tribunale di Milano" not in repr(lex(elenco))
        assert "annotato nella scheda" in lex(conferma)["answer"]
        assert "non è più valida" in lex(conferma)["answer"]
        blocchi = lex(elenco)["lex_unified_chat"]["renderer_blocks"]
        assert {voce["subtitle"] for voce in blocchi} == {"Annotazione nella scheda cliente", "Fascicolo collegato"}
        assert pratica.id in repr(blocchi) and sfondo.id not in repr(blocchi)
        assert {"value": "Tribunale di Milano", "label": "Ufficio giudiziario"} in [
            campo for voce in blocchi if voce["subtitle"] == "Annotazione nella scheda cliente" for campo in voce["fields"]
        ]
        aggiornato = GestioneClienti(db_path=paths["CLIENTI_DB"], studio_db=db).get(cliente.id)
        assert [(voce.numero_rg, voce.tribunale) for voce in aggiornato.procedimenti] == [
            ("23", "Tribunale di Palmi"), ("23", "Tribunale di Milano"),
        ]


def test_lex_aggiorna_dal_registro_solo_dopo_conferma_e_con_ufficio_coerente(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from pct.fascicoli import GestioneFascicoli, TipoFascicolo
    from pct.tenant import GestioneTenant
    from web.services import polisweb_fascicolo_sync

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    db = StudioDB.get(paths["STUDIO_DB"])

    def fascicoli():
        return GestioneFascicoli(db_path=paths["FASCICOLI_DB"], documents_dir=paths["FASCICOLI_DOCS"], studio_db=db)

    pratica = fascicoli().nuovo("Allineamento registro", TipoFascicolo.CIVILE, numero_rg="890", anno_rg=2026,
                                tribunale="Tribunale di Milano")
    incompleto = fascicoli().nuovo("Fascicolo senza ruolo", TipoFascicolo.CIVILE)
    registrato = SimpleNamespace(numero_rg="000890", anno_rg=2026, nome_ufficio="Tribunale di Milano",
                                codice_ufficio="0151460099", sub_procedimento="")
    risultati = [SimpleNamespace(numero_rg="890", anno_rg=2026, nome_ufficio="Tribunale di Roma",
                                  codice_ufficio="0580910099", sub_procedimento="")]
    consultazioni = []

    class TrasportoControllato:
        def ricerca_fascicoli(self, ufficio, **parametri):
            consultazioni.append((ufficio, parametri["numero_rg"], parametri["anno_rg"]))
            return risultati

        def sincronizza_fascicolo_esistente(self, fonte, locale, gestore, _clienti, **_):
            assert fonte is registrato and locale.id == pratica.id
            gestore.aggiorna(locale.id, last_sync_at="2026-10-12T10:00:00", sync_status="SINCRONIZZATO")
            return SimpleNamespace(successo=True, messaggio="Dati ricevuti", avvisi=[], depositi_importati=2,
                                   documenti_importati=1)

        def consulta_scadenze(self, *_args, **_kwargs):
            return []

        def consulta_comunicazioni(self, *_args, **_kwargs):
            return []

    monkeypatch.setattr(polisweb_fascicolo_sync, "crea_client", lambda **_: TrasportoControllato())
    monkeypatch.delenv("PCT_FIRMA_P12", raising=False)
    monkeypatch.delenv("PCT_FIRMA_CERT", raising=False)
    monkeypatch.delenv("PCT_FIRMA_KEY", raising=False)
    with app.test_client() as client:
        _login(client, studio, admin)

        def lex(domanda):
            response = client.post("/api/assistente/context", json={"question": domanda})
            assert response.status_code == 200
            return response.get_json()

        comando = f"Aggiorna il fascicolo ID {pratica.id} dal registro di cancelleria"
        assert "indica il suo ID" in lex("Aggiorna il fascicolo dal registro di cancelleria")["answer"]
        assert "non è accessibile" in lex(comando.replace(pratica.id, "inesistente"))["answer"]
        assert "servono ufficio giudiziario" in lex(comando.replace(pratica.id, incompleto.id))["answer"]
        percorso_assistito = lex(comando)
        assert "smart card nel percorso assistito" in percorso_assistito["answer"]
        assert "/fascicoli/" + pratica.id in repr(percorso_assistito)
        assert not consultazioni

        monkeypatch.setenv("PCT_FIRMA_P12", str(tmp_path / "certificato-simulato.p12"))

        def prepara():
            scheda, _ = lex(comando)["lex_unified_chat"]["renderer_blocks"]
            assert {"label": "R.G.", "value": "890/2026"} in scheda["fields"]
            return scheda["actions"][0]["prompt"]

        vecchia = prepara()
        fascicoli().aggiorna(pratica.id, last_sync_at="2026-10-10T09:00:00")
        assert "ultimo allineamento è cambiato" in lex(vecchia)["answer"]
        assert not consultazioni
        errata = lex(prepara())
        assert "Aggiornamento dal registro completato" not in errata["answer"]
        assert fascicoli().get(pratica.id).last_sync_at == "2026-10-10T09:00:00"

        risultati.append(registrato)
        conferma = prepara()
        assert len(consultazioni) == 1
        aggiornata = lex(conferma)
        assert "Aggiornamento dal registro completato" in aggiornata["answer"]
        assert fascicoli().get(pratica.id).last_sync_at == "2026-10-12T10:00:00"
        assert fascicoli().get(pratica.id).sync_status == "SINCRONIZZATO"
        assert consultazioni == [("Tribunale di Milano", "890", 2026)] * 2
        assert "non è più valida" in lex(conferma)["answer"]


def test_lex_registra_e_rettifica_un_esito_manuale_del_deposito(tmp_path):
    from pct.fascicoli import GestioneFascicoli, TipoFascicolo
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    db = StudioDB.get(paths["STUDIO_DB"])

    def fascicoli():
        return GestioneFascicoli(db_path=paths["FASCICOLI_DB"], documents_dir=paths["FASCICOLI_DOCS"], studio_db=db)

    pratica = fascicoli().nuovo("Deposito da rettificare", TipoFascicolo.CIVILE)
    fonte = fascicoli().aggiungi_esito_deposito(pratica.id, "MEMORIA", "", stato="IMPORTATO_DA_PORTALE")
    with app.test_client() as client:
        _login(client, studio, admin)

        def lex(domanda):
            response = client.post("/api/assistente/context", json={"question": domanda})
            assert response.status_code == 200
            return response.get_json()

        def prepara(comando):
            blocco, = lex(comando)["lex_unified_chat"]["renderer_blocks"]
            assert blocco["items"][0]["href"].startswith(f"/fascicoli/{pratica.id}#sezione-deposito?")
            return next(azione["prompt"] for azione in blocco["items"] if azione.get("requires_confirmation"))

        ambito = f"nel fascicolo ID {pratica.id}"
        comando = f'Registra un esito di deposito per atto Memoria stato Consegnato con nota "Prova" {ambito}'
        assert "stato indicato non è disponibile" in lex(comando.replace("Consegnato", "Sconosciuto"))["answer"]
        assert "tipo di atto del registro" in lex(comando.replace("Memoria", "Atto sconosciuto"))["answer"]
        assert "massimo 500 caratteri" in lex(comando.replace("Prova", "x" * 501))["answer"]
        da_fonte = f"Rettifica lo stato del deposito ID {fonte.id} a Errore {ambito}"
        assert "privo di fonti ufficiali" in lex(da_fonte)["answer"]

        vecchia = prepara(comando)
        fascicoli().aggiorna(pratica.id, titolo="Nuova descrizione del fascicolo")
        assert "fascicolo è cambiato" in lex(vecchia)["answer"]
        assert len(fascicoli().get(pratica.id).depositi_pct) == 1

        conferma = prepara(comando)
        assert len(fascicoli().get(pratica.id).depositi_pct) == 1
        assert "Esito manuale registrato" in lex(conferma)["answer"]
        assert "non è più valida" in lex(conferma)["answer"]
        manuale, = [esito for esito in fascicoli().get(pratica.id).depositi_pct if esito.id != fonte.id]
        assert manuale.stato == "CONSEGNATO" and manuale.note == "Prova"
        assert manuale.registrato_da == admin.username

        rettifica = f'Rettifica lo stato del deposito ID {manuale.id} a Errore con nota "Aggiornamento Lex" {ambito}'
        superata = prepara(rettifica)
        nativo = client.post(f"/fascicoli/{pratica.id}/depositi/{manuale.id}/modifica", data={
            "risposta_json": "1", "revision": manuale.revisione, "stato": "CONSEGNATO", "note": "Revisione nativa",
        })
        assert nativo.status_code == 200 and nativo.get_json()["ok"]
        assert "deposito è cambiato" in lex(superata)["answer"]

        conferma_rettifica = prepara(rettifica)
        assert "Esito manuale aggiornato" in lex(conferma_rettifica)["answer"]
        per_id = {esito.id: esito for esito in fascicoli().get(pratica.id).depositi_pct}
        assert set(per_id) == {manuale.id, fonte.id}
        assert per_id[manuale.id].stato == "ERRORE" and per_id[manuale.id].note == "Aggiornamento Lex"
        assert per_id[fonte.id].stato == "IMPORTATO_DA_PORTALE"


def test_lex_modifica_domicilio_e_stato_del_cliente_senza_confondere_conferme(tmp_path):
    from pct.clienti import GestioneClienti, StatoCliente
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    db = StudioDB.get(paths["STUDIO_DB"])

    def anagrafiche():
        return GestioneClienti(db_path=paths["CLIENTI_DB"], studio_db=db)

    cliente, = anagrafiche().tutti()
    with app.test_client() as client:
        _login(client, studio, admin)

        def lex(domanda):
            response = client.post("/api/assistente/context", json={"question": domanda})
            assert response.status_code == 200
            return response.get_json()

        def prepara(comando):
            blocco, = lex(comando)["lex_unified_chat"]["renderer_blocks"]
            return next(azione["prompt"] for azione in blocco["actions"] if azione.get("requires_confirmation"))

        riferimento = f"cliente ID {cliente.id}"
        assert "email valido" in lex(f'Imposta l’email del {riferimento} a "manca-chiocciola"')["answer"]
        assert "telefono valido" in lex(f'Imposta il telefono del {riferimento} a "non numerico"')["answer"]
        assert "civico" in lex(f'Modifica il domicilio del {riferimento} in "Via senza civico"')["answer"]
        domicilio = f'Modifica il domicilio del {riferimento} in "Rue du Lac, 14, 1207, Genève, Svizzera"'
        prima = prepara(domicilio)
        falsa = prima.replace("indirizzo cliente", "stato cliente")
        assert "non corrisponde alla proposta" in lex(falsa)["answer"]
        assert "Indirizzo aggiornato" in lex(prima)["answer"]
        salvata = anagrafiche().get(cliente.id)
        assert salvata.indirizzo_domicilio.comune == "Genève"
        assert salvata.indirizzo_domicilio.cap == "1207"
        assert salvata.indirizzo_domicilio.nazione == "Svizzera"
        assert salvata.indirizzo_residenza == cliente.indirizzo_residenza
        assert "già registrato" in lex(domicilio)["answer"]

        assert "Provincia" in lex(
            f'Modifica la residenza del {riferimento} in "Via Roma, 19, 00185, Roma, Italia"',
        )["answer"]
        assert anagrafiche().get(cliente.id).indirizzo_residenza == cliente.indirizzo_residenza
        residenza = prepara(f'Modifica la residenza del {riferimento} in "Via Roma, 19, 00185 Roma (rm)"')
        assert "Indirizzo aggiornato" in lex(residenza)["answer"]
        aggiornata = anagrafiche().get(cliente.id)
        assert aggiornata.indirizzo_residenza.comune == "Roma"
        assert aggiornata.indirizzo_residenza.provincia == "RM"
        assert aggiornata.indirizzo_residenza.cap == "00185"
        assert aggiornata.indirizzo_domicilio == salvata.indirizzo_domicilio

        email = f'Imposta l’email del {riferimento} a "nuovo.recapito@example.test"'
        recapito_obsoleto = prepara(email)
        anagrafiche().aggiorna_recapiti(cliente.id, email="altro.recapito@example.test")
        assert "L’anagrafica è cambiata" in lex(recapito_obsoleto)["answer"]
        assert anagrafiche().get(cliente.id).recapiti.email == "altro.recapito@example.test"
        recapito = prepara(email)
        assert "Email aggiornata" in lex(recapito)["answer"]
        assert anagrafiche().get(cliente.id).recapiti.email == "nuovo.recapito@example.test"
        assert "conferma non è più valida" in lex(recapito)["answer"]

        archivia = prepara(f"Archivia il {riferimento}")
        assert anagrafiche().get(cliente.id).stato == StatoCliente.ATTIVO
        assert "archiviata" in lex(archivia)["answer"].lower()
        assert anagrafiche().get(cliente.id).stato == StatoCliente.ARCHIVIATO
        assert "già archiviato" in lex(f"Archivia il {riferimento}")["answer"]
        riattiva = prepara(f"Riattiva il {riferimento}")
        assert "riattivata" in lex(riattiva)["answer"].lower()
        assert anagrafiche().get(cliente.id).stato == StatoCliente.ATTIVO


def test_lex_scadenze_filtra_e_esporta_lo_stesso_insieme_nativo(tmp_path):
    from pct.clienti import GestioneClienti, TipoCliente
    from pct.fascicoli import GestioneFascicoli, TipoFascicolo
    from pct.scadenziario import GestioneScadenziario, TipoTermine
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    db = StudioDB.get(paths["STUDIO_DB"])
    clienti = GestioneClienti(db_path=paths["CLIENTI_DB"], studio_db=db)
    cliente, = clienti.tutti()
    altro = clienti.nuovo(TipoCliente.PERSONA_FISICA, nome="Piero", cognome="Collaudo")
    fascicoli = GestioneFascicoli(db_path=paths["FASCICOLI_DB"], documents_dir=paths["FASCICOLI_DOCS"], studio_db=db)
    pratica = fascicoli.nuovo("Pratica inclusa", TipoFascicolo.CIVILE, id_cliente=cliente.id)
    esclusa = fascicoli.nuovo("Pratica esclusa", TipoFascicolo.CIVILE, id_cliente=altro.id)
    scadenziario = GestioneScadenziario(db_path=paths["SCADENZIARIO_DB"], studio_db=db)
    attesi = {f"Memoria inclusa {giorno:02d}" for giorno in range(10, 19)}
    for giorno in range(10, 19):
        scadenziario.nuova(f"Memoria inclusa {giorno:02d}", TipoTermine.DEPOSITO_MEMORIA, f"2027-01-{giorno:02d}",
                           id_fascicolo=pratica.id, perentorio=True)
    scadenziario.nuova("Memoria esclusa per fascicolo", TipoTermine.DEPOSITO_MEMORIA, "2027-01-15",
                       id_fascicolo=esclusa.id, perentorio=True)
    scadenziario.nuova("Memoria esclusa per periodo", TipoTermine.DEPOSITO_MEMORIA, "2027-02-15",
                       id_fascicolo=pratica.id, perentorio=True)

    scadenziario.nuova("Memoria da programmare", TipoTermine.DEPOSITO_MEMORIA, "2099-03-15",
                       id_fascicolo=pratica.id)
    scadenziario.nuova("Memoria da programmare altro fascicolo", TipoTermine.DEPOSITO_MEMORIA, "2099-03-15",
                       id_fascicolo=esclusa.id)

    with app.test_client() as client:
        _login(client, studio, admin)

        def lex(question):
            response = client.post("/api/assistente/context", json={"question": question})
            assert response.status_code == 200
            return response.get_json()

        periodo = "dal 10/01/2027 al 18/01/2027"
        filtri = f"del cliente ID {cliente.id} {periodo}; fascicolo ID {pratica.id}; tipo deposito memoria; solo perentorie"
        domanda = f"Mostra tutte le scadenze {filtri}"
        prima = lex(domanda)["lex_unified_chat"]["renderer_blocks"]
        assert len(prima) == 9
        prompt = next(azione["prompt"] for azione in prima[-1]["items"] if azione["label"] == "Pagina successiva")
        seconda = lex(prompt)["lex_unified_chat"]["renderer_blocks"]
        assert len(seconda) == 2
        assert {voce["title"] for voce in prima[:-1] + seconda[:-1]} == attesi
        assert "disponibili in 2 pagine" in lex(domanda + " pagina 3")["answer"]

        from urllib.parse import parse_qs, urlsplit

        domanda_naturale = f"tutte le scadenze del fascicolo «{pratica.titolo}» {periodo}"
        vista_naturale = lex(f"Mostra {domanda_naturale}")["lex_unified_chat"]["renderer_blocks"]
        parametri_naturali = parse_qs(urlsplit(vista_naturale[-1]["items"][0]["href"]).query)
        assert parametri_naturali["id_fascicolo"] == [pratica.id]
        download_naturale = lex(f"Esporta {domanda_naturale} in CSV")["lex_unified_chat"]["renderer_blocks"][0]["items"][0]["href"]
        assert parse_qs(urlsplit(download_naturale).query) == parametri_naturali
        contenuto = client.get(download_naturale).get_data(as_text=True)
        assert all(titolo in contenuto for titolo in attesi) and "Memoria esclusa" not in contenuto
        assert "Non ho trovato un fascicolo visibile" in lex("Mostra le scadenze del fascicolo «Inesistente»")["answer"]
        senza_tutte = lex(f"Mostra le scadenze del fascicolo «{pratica.titolo}» {periodo}")
        assert senza_tutte["query_type"] == "scadenze_registrate"
        href_senza_tutte = senza_tutte["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]["href"]
        assert parse_qs(urlsplit(href_senza_tutte).query)["id_fascicolo"] == [pratica.id]

        ambito = f"; fascicolo ID {pratica.id}; tipo deposito memoria; solo perentorie"
        for limite, chiave, valore, titoli in (
            ("dal 01/02/2027", "dal", "2027-02-01", {"Memoria esclusa per periodo"}),
            ("fino al 12/01/2027", "al", "2027-01-12", {f"Memoria inclusa {g}" for g in (10, 11, 12)}),
        ):
            vista = lex(f"Mostra tutte le scadenze {limite}{ambito}")
            blocchi = vista["lex_unified_chat"]["renderer_blocks"]
            assert {voce["title"] for voce in blocchi[:-1]} == titoli
            href_vista = blocchi[-1]["items"][0]["href"]
            parametri = parse_qs(urlsplit(href_vista).query)
            assert parametri[chiave] == [valore]
            assert ({"dal", "al"} & parametri.keys()) == {chiave}
            esportazione = lex(f"Esporta tutte le scadenze {limite}{ambito} in CSV")
            href_csv = esportazione["lex_unified_chat"]["renderer_blocks"][0]["items"][0]["href"]
            assert parse_qs(urlsplit(href_csv).query) == parametri
            csv = client.get(href_csv)
            assert csv.status_code == 200 and csv.mimetype == "text/csv"
            contenuto = csv.get_data(as_text=True)
            assert all(titolo in contenuto for titolo in titoli)
            assert all(titolo not in contenuto for titolo in (attesi | {"Memoria esclusa per periodo"}) - titoli)

        for formato, mime in (("CSV", "text/csv"), ("iCal", "text/calendar")):
            risposta = lex(f"Esporta le scadenze tutte {filtri} in {formato}")
            href = risposta["lex_unified_chat"]["renderer_blocks"][0]["items"][0]["href"]
            risorsa = client.get(href)
            assert risorsa.status_code == 200 and risorsa.mimetype == mime
            contenuto = risorsa.get_data(as_text=True)
            assert all(titolo in contenuto for titolo in attesi)
            assert "Memoria esclusa" not in contenuto

        risposta = lex(
            f'Esporta le scadenze in CSV stato tutte priorità bassa tipo "deposito memoria" fascicolo "ID {pratica.id}"',
        )
        href = risposta["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["href"]
        risorsa = client.get(href)
        assert risorsa.status_code == 200 and risorsa.mimetype == "text/csv"
        contenuto = risorsa.get_data(as_text=True)
        assert "Memoria da programmare" in contenuto
        assert "altro fascicolo" not in contenuto and "Memoria inclusa" not in contenuto
        assert "un solo fascicolo visibile" in lex('Esporta le scadenze CSV fascicolo "ID inesistente"')["answer"]

        assert "Rimuovi il numero di pagina" in lex(f"Esporta le scadenze tutte {filtri} pagina 2 in CSV")["answer"]
        assert "non corrisponde a un valore" in lex("Mostra le scadenze; tipo inesistente")["answer"]
        assert "una sola volta" in lex("Mostra le scadenze; cerca uno; cerca due")["answer"]
        assert "Usa filtri" in lex("Mostra le scadenze; colore rosso")["answer"]
        assert "data valida" in lex("Mostra le scadenze dal 32/01/2027 al 18/01/2027")["answer"]
        assert "deve precedere" in lex("Mostra le scadenze dal 19/01/2027 al 18/01/2027")["answer"]
        assert "Non ho trovato una scheda cliente" in lex("Mostra le scadenze del cliente Inesistente")["answer"]
        assert "Indica il cliente, il fascicolo o il periodo" in lex("Mostra le scadenze del prossimo triennio")["answer"]
        assert "un solo fascicolo visibile" in lex("Mostra le scadenze; fascicolo ID inesistente")["answer"]
        assert "Non risultano scadenze registrate visibili" in lex("Mostra le scadenze; cerca inesistente")["answer"]
        assert "Non risultano scadenze registrate visibili" in lex("Esporta tutte le scadenze; cerca inesistente in CSV")["answer"]
        singola = lex(f"Esporta tutte le scadenze {filtri}; cerca Memoria inclusa 10 in CSV")
        assert "1 scadenza visibile" in singola["answer"]


def test_lex_agenda_conserva_fascicolo_e_filtri_nel_cambio_pagina(tmp_path):
    from pct.agenda import Agenda, StatoAppuntamento, TipoAppuntamento
    from pct.clienti import GestioneClienti
    from pct.fascicoli import GestioneFascicoli, TipoFascicolo
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    db = StudioDB.get(paths["STUDIO_DB"])
    cliente, = GestioneClienti(db_path=paths["CLIENTI_DB"], studio_db=db).tutti()
    fascicoli = GestioneFascicoli(db_path=paths["FASCICOLI_DB"], documents_dir=paths["FASCICOLI_DOCS"], studio_db=db)
    pratica = fascicoli.nuovo("Pratica inclusa", TipoFascicolo.CIVILE, id_cliente=cliente.id)
    esclusa = fascicoli.nuovo("Pratica esclusa", TipoFascicolo.CIVILE, id_cliente=cliente.id)
    agenda = Agenda(db_path=paths["AGENDA_DB"], studio_db=db)
    attesi = {f"Istruttoria {giorno:02d}" for giorno in range(10, 19)}

    def inserisci(titolo, giorno, tipo, fascicolo_id, **kwargs):
        return agenda.aggiungi(titolo, tipo, f"2027-01-{giorno:02d}T09:00", id_fascicolo=fascicolo_id,
                              allow_overlap=True, **kwargs)

    for giorno in range(10, 19):
        inserisci(f"Istruttoria {giorno:02d}", giorno, TipoAppuntamento.UDIENZA, pratica.id, avvocato="Verifica")
    inserisci("Istruttoria esclusa per fascicolo", 15, TipoAppuntamento.UDIENZA, esclusa.id, avvocato="Verifica")
    inserisci("Istruttoria esclusa per ruolo", 16, TipoAppuntamento.UDIENZA, pratica.id, avvocato="Diverso")
    inserisci("Istruttoria cancellata", 17, TipoAppuntamento.UDIENZA, pratica.id, avvocato="Verifica", stato=StatoAppuntamento.ANNULLATO)
    inserisci("Istruttoria completata", 17, TipoAppuntamento.UDIENZA, pratica.id, avvocato="Verifica", stato=StatoAppuntamento.COMPLETATO)
    inserisci("Istruttoria esclusa per tipo", 18, TipoAppuntamento.ALTRO, pratica.id, avvocato="Verifica")
    inserisci("Comparizione senza parola cercata", 18, TipoAppuntamento.UDIENZA, pratica.id, avvocato="Verifica")

    with app.test_client() as client:
        _login(client, studio, admin)

        def lex(question):
            response = client.post("/api/assistente/context", json={"question": question})
            assert response.status_code == 200
            return response.get_json()

        periodo = "dal 10/01/2027 al 18/01/2027"
        filtri = f"del cliente ID {cliente.id} {periodo}; fascicolo ID {pratica.id}; responsabile Verifica; stato aperti; priorità media; cerca istruttoria"
        domanda = f"Mostra le udienze {filtri}"
        prima = lex(domanda)["lex_unified_chat"]["renderer_blocks"]
        assert len(prima) == 9

        from urllib.parse import parse_qs, urlsplit

        href = next(voce["href"] for voce in prima[-1]["items"] if voce["label"] == "Apri Agenda")
        parametri = parse_qs(urlsplit(href).query)
        assert parametri["id_cliente"] == [cliente.id]
        assert parametri["fascicolo"] == [pratica.id]
        assert parametri["dal"] == ["2027-01-10"] and parametri["al"] == ["2027-01-18"]
        assert parametri["vista"] == ["timeline"]
        prompt = next(azione["prompt"] for azione in prima[-1]["items"] if azione["label"] == "Pagina successiva")
        assert prompt == domanda + " pagina 2"
        seconda = lex(prompt)["lex_unified_chat"]["renderer_blocks"]
        assert len(seconda) == 2
        assert {voce["title"] for voce in prima[:-1] + seconda[:-1]} == attesi
        assert seconda[-1]["items"][-1] == {"label": "Pagina precedente", "prompt": domanda + " pagina 1"}
        assert "disponibili in 2 pagine" in lex(domanda + " pagina 3")["answer"]
        assert "Nessun impegno" in lex(f"Mostra le udienze {periodo}; stato rinviato")["answer"]

        for stato, titolo in (("annullato", "Istruttoria cancellata"), ("completato", "Istruttoria completata")):
            storico = lex(f"Mostra le udienze {periodo}; stato {stato}; fascicolo ID {pratica.id}")
            scheda, = storico["lex_unified_chat"]["renderer_blocks"]
            assert scheda["title"] == titolo
            assert {"label": "Stato", "value": stato.capitalize()} in scheda["fields"]
            azione = scheda["actions"][0]
            assert azione["label"] == "Leggi appuntamento"
            dettaglio = lex(azione["prompt"])["lex_unified_chat"]["renderer_blocks"][0]
            assert dettaglio["title"] == titolo
        assert "Scegli una priorità" in lex(f"Mostra le udienze {periodo}; priorità insolita")["answer"]
        assert "scegli stato programmato" in lex(f"Mostra le udienze {periodo}; stato insolito")["answer"]
        assert "Indica una sola volta" in lex(f"Mostra le udienze {periodo}; cerca uno; cerca due")["answer"]
        assert "data valida" in lex("Mostra le udienze dal 32/01/2027 al 18/01/2027")["answer"]
        assert "deve precedere" in lex("Mostra le udienze dal 19/01/2027 al 18/01/2027")["answer"]
        assert "un solo fascicolo visibile" in lex(f"Mostra le udienze {periodo}; fascicolo ID inesistente")["answer"]
        assert "Non ho trovato una scheda cliente" in lex(f"Mostra le udienze del cliente Inesistente {periodo}")["answer"]
        assert "Indica una data o un intervallo" in lex("Mostra le udienze quando ho tempo")["answer"]


def test_lex_salva_conferimento_nativo_esatto_e_riusa_il_risultato(tmp_path):
    from pct.clienti import TipoCliente
    from pct.preventivi import StatoPreventivo, TipoVoce, VocePreventivo
    from tests.test_applicazioni import _cfg_web as cfg_applicazioni, _crea_operatore, _login as login_operatore
    from tests.test_preventivi_conferimento_route import _completa_cliente_conferimento
    from web.app import create_app
    from web.helpers import get_clienti, get_preventivi

    app = create_app(cfg_applicazioni(tmp_path))
    _crea_operatore(app)

    with app.app_context():
        clienti = get_clienti()
        cliente = clienti.nuovo(TipoCliente.PERSONA_FISICA, nome="Mario", cognome="Rossi", codice_fiscale="RSSMRA80A01H501U")
        _completa_cliente_conferimento(clienti, cliente)
        preventivi = get_preventivi()
        bozza = preventivi.crea_preventivo(
            id_cliente=cliente.id, oggetto="Preventivo ancora in bozza",
            voci=[VocePreventivo(descrizione="Studio", importo=200.0, tipo=TipoVoce.ONORARIO)],
        )
        preventivo = preventivi.crea_preventivo(
            id_cliente=cliente.id, oggetto="Primo oggetto del preventivo",
            voci=[VocePreventivo(descrizione="Studio", importo=700.0, tipo=TipoVoce.ONORARIO)],
        )
        preventivi.cambia_stato_preventivo(preventivo.id, StatoPreventivo.INVIATO)

    def conferimento():
        with app.app_context():
            return get_preventivi().get_conferimento_principale_preventivo(preventivo.id)

    with app.test_client() as client:
        login_operatore(client)

        def lex(domanda):
            response = client.post("/api/assistente/context", json={"question": domanda})
            assert response.status_code == 200
            return response.get_json()

        def prepara(comando):
            esito = lex(comando)
            scheda, azioni = esito["lex_unified_chat"]["renderer_blocks"]
            assert {"label": "Cliente", "value": "Rossi Mario"} in scheda["fields"]
            return azioni["items"][0]["prompt"]

        comando = f"Salva il conferimento dal preventivo ID {preventivo.id} del 2027-01-15 con avvocato referente Avv. Collaudo"
        assert "preventivo non è accessibile" in lex(comando.replace(preventivo.id, "inesistente"))["answer"]
        assert "non è più disponibile" in lex("Conferma salvataggio conferimento " + "0" * 24)["answer"]
        assert "stato del preventivo" in lex(comando.replace(preventivo.id, bozza.id))["answer"]
        assert "Indica una data valida" in lex(comando.replace("2027-01-15", "2027-01-32"))["answer"]
        vecchia = prepara(comando)
        assert conferimento() is None
        with app.app_context():
            get_preventivi().aggiorna_preventivo(preventivo.id, oggetto="Oggetto verificato dello studio")
        assert "dati sono cambiati" in lex(vecchia)["answer"]
        assert conferimento() is None

        proposta = prepara(comando)
        seconda = prepara(comando)
        salvata = lex(proposta)
        assert "Conferimento salvato" in salvata["answer"]
        registrazione = conferimento()
        assert registrazione.id_cliente == cliente.id
        assert registrazione.id_preventivo == preventivo.id
        assert registrazione.oggetto == "Oggetto verificato dello studio"
        assert not registrazione.firma_cliente_eseguita
        assert client.get(salvata["lex_unified_chat"]["renderer_blocks"][0]["items"][0]["href"]).status_code == 200
        assert "già un conferimento" in lex(seconda)["answer"]
        assert conferimento().id == registrazione.id
        assert "già un conferimento" in lex(comando)["answer"]

        accetta = f"Registra l’accettazione in studio del preventivo ID {bozza.id}"
        assert "non è accessibile" in lex(accetta.replace(bozza.id, "inesistente"))["answer"]
        assert "non è più disponibile" in lex("Conferma accettazione in studio " + "0" * 24)["answer"]
        superata = prepara(accetta)
        with app.app_context():
            gp = get_preventivi()
            assert gp.get_preventivo(bozza.id).stato is StatoPreventivo.BOZZA
            gp.aggiorna_preventivo(bozza.id, oggetto="Preventivo accettato da Rossi Mario")
        assert "dati sono cambiati" in lex(superata)["answer"]
        conferma = prepara(accetta)
        esito = lex(conferma)
        assert "Accettazione cliente registrata in studio" in esito["answer"]
        azioni = esito["lex_unified_chat"]["renderer_blocks"][0]["items"]
        with app.app_context():
            gp = get_preventivi()
            accettato = gp.get_preventivo(bozza.id)
            incarico = gp.get_conferimento_principale_preventivo(bozza.id)
        assert accettato.stato is StatoPreventivo.ACCETTATO and accettato.accettato_via == "STUDIO"
        assert incarico.id_preventivo == bozza.id and incarico.id_cliente == cliente.id
        assert incarico.oggetto == "Conferimento incarico - Preventivo accettato da Rossi Mario" and not incarico.firma_cliente_eseguita
        assert azioni[0]["href"] == f"/preventivi/conferimento/{incarico.id}"
        assert azioni[1]["prompt"].endswith(incarico.id)
        assert client.get(azioni[0]["href"]).status_code == 200
        assert "già accettato" in lex(conferma)["answer"]
        assert "già accettato" in lex(accetta)["answer"]


        firma = azioni[1]["prompt"]
        assert "non è accessibile" in lex(firma.replace(incarico.id, "inesistente"))["answer"]
        assert "non è più disponibile" in lex("Conferma firma già apposta " + "0" * 24)["answer"]
        conferma_firma = prepara(firma)
        altra_conferma = prepara(firma)
        with app.app_context():
            gp = get_preventivi()
            assert not gp.get_conferimento(incarico.id).firma_cliente_eseguita
        esito_firma = lex(conferma_firma)
        assert "Firma cliente registrata" in esito_firma["answer"]
        destinazione = esito_firma["lex_unified_chat"]["renderer_blocks"][0]["items"][0]["href"]
        assert client.get(destinazione).status_code == 200
        with app.app_context():
            gp = get_preventivi()
            firmato = gp.get_conferimento(incarico.id)
            assert firmato.firma_cliente_eseguita and firmato.firma_cliente_via == "STUDIO"
            assert firmato.id_fascicolo
            assert destinazione == f"/fascicoli/{firmato.id_fascicolo}"
            assert firmato.id_cliente == cliente.id
            assert not gp.get_conferimento(registrazione.id).firma_cliente_eseguita
        assert "già registrata" in lex(altra_conferma)["answer"]
        assert "già registrata" in lex(firma)["answer"]


def test_lex_presa_visione_discordanze_conserva_revisione_studio_e_fonte(tmp_path, monkeypatch):
    from pct.discordanze_letture_repository import RegistroDiscordanze
    from pct.fascicoli import GestioneFascicoli, TipoFascicolo
    from pct.registro_letture import RegistroLetture
    from pct.tenant import GestioneTenant
    from web.services import controllo_studio_letture, discordanze_letture_runtime

    app, studio, admin = _seed_studio_con_moscato(tmp_path, multi_tenant=True)
    percorsi = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    fascicoli = GestioneFascicoli(db_path=percorsi["FASCICOLI_DB"], documents_dir=percorsi["FASCICOLI_DOCS"],
                                 studio_db=StudioDB.get(percorsi["STUDIO_DB"]))
    pratica = fascicoli.nuovo("Pratica con discordanza", TipoFascicolo.CIVILE)
    altra = fascicoli.nuovo("Pratica estranea alla discordanza", TipoFascicolo.CIVILE)
    registro = RegistroLetture(tmp_path / "letture-collaudo.sqlite")
    repo = RegistroDiscordanze(registro)
    monkeypatch.setattr(controllo_studio_letture, "registro_corrente", lambda: registro)
    monkeypatch.setattr(discordanze_letture_runtime, "registro_corrente", lambda: registro)
    url = f"/fascicoli/{pratica.id}/documenti/originale/visualizza"
    estraneo = f"/fascicoli/{altra.id}/documenti/originale/visualizza"
    voce = {
        "chiave": "giudice", "titolo": "Giudice da verificare", "valoreAnagrafica": "Giudice registrato",
        "valoriAtto": ["Giudice nel provvedimento"],
        "fonti": [{"href": url, "label": "Provvedimento"}, {"href": estraneo, "label": "Altra pratica"}],
    }
    repo.riconcilia(studio.slug, pratica.id, "giudice_da_fonte", [voce])
    repo.riconcilia("studio-estraneo", pratica.id, "giudice_da_fonte", [{**voce, "titolo": "Altra organizzazione"}])

    with app.test_client() as client:
        _login(client, studio, admin)

        def lex(domanda):
            response = client.post("/api/assistente/context", json={"question": domanda})
            assert response.status_code == 200
            return response.get_json()

        def prepara():
            risposta = lex("Mostra le discordanze dello studio")
            scheda, azioni = risposta["lex_unified_chat"]["renderer_blocks"]
            assert "Altra organizzazione" not in repr(risposta)
            assert scheda["actions"] == [{"label": "Provvedimento", "href": url}]
            assert {"label": "Presa visione", "value": "Da registrare"} in scheda["fields"]
            return next(azione["prompt"] for azione in azioni["items"] if azione.get("requires_confirmation"))

        vecchia = prepara()
        repo.riconcilia(studio.slug, pratica.id, "giudice_da_fonte", [{**voce, "valoriAtto": ["Nuova fonte"]}])
        assert "verifica è cambiata" in lex(vecchia)["answer"]
        conferma = prepara()
        assert "Presa visione salvata per 1" in lex(conferma)["answer"]
        assert "non è più valida" in lex(conferma)["answer"]
        nativo = client.get("/api/v1/ui/controllo-studio/discordanze").get_json()
        [registrata] = nativo["voci"]
        assert registrata["fascicoloId"] == pratica.id and registrata["giaLetta"]
        assert registrata["valoriAtto"] == ["Nuova fonte"]
        blocchi = lex("Mostra le discordanze dello studio")["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "Presa visione", "value": "Registrata"} in blocchi[0]["fields"]
        assert not any(azione.get("requires_confirmation") for azione in blocchi[-1]["items"])


def test_lex_modifica_dati_studio_con_la_revisione_della_configurazione_nativa(tmp_path):
    app, studio, admin = _seed_studio_con_moscato(tmp_path, multi_tenant=True)
    with app.test_client() as client:
        _login(client, studio, admin)
        url = "/api/v1/ui/impostazioni"

        def nativo():
            esito = client.get(url)
            assert esito.status_code == 200
            return esito.get_json()["studio"]

        def lex(domanda):
            esito = client.post("/api/assistente/context", json={"question": domanda})
            assert esito.status_code == 200
            return esito.get_json()

        def prepara(domanda):
            scheda, = lex(domanda)["lex_unified_chat"]["renderer_blocks"]
            conferma, = scheda["actions"]
            assert conferma["requires_confirmation"]
            return conferma["prompt"]

        domanda = 'Modifica il telefono dello studio a "0966123000"'
        assert "Indica un campo" in lex('Modifica il campo inesistente dello studio a "x"')["answer"]
        assert "tra 0 e 31" in lex('Imposta il giorno patrono dello studio a "99"')["answer"]
        prima = nativo()
        superata = prepara(domanda)
        assert nativo() == prima
        scritta = client.post(url + "/studio", json={**prima, "telefono": "0966123999"})
        assert scritta.status_code == 200 and scritta.get_json()["ok"]
        assert "sono cambiati" in lex(superata)["answer"]
        assert nativo()["telefono"] == "0966123999"

        conferma = prepara(domanda)
        risultato = lex(conferma)["lex_unified_chat"]["renderer_blocks"][0]
        assert {"label": "telefono", "value": "0966123000"} in risultato["fields"]
        assert nativo()["telefono"] == "0966123000"
        assert "non è più valida" in lex(conferma)["answer"]
        recapiti, *_ = lex("Mostra i recapiti dello studio")["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "Telefono", "value": "0966123000"} in recapiti["fields"]
        assert nativo()["nome"] == prima["nome"]


def test_lex_esegue_il_ciclo_del_cestino_del_fascicolo_su_documenti_distinti(tmp_path):
    from pct.fascicoli import GestioneFascicoli, TipoDocumento, TipoFascicolo
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path, multi_tenant=True)
    percorsi = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)

    def archivio():
        return GestioneFascicoli(db_path=percorsi["FASCICOLI_DB"], documents_dir=percorsi["FASCICOLI_DOCS"],
                                studio_db=StudioDB.get(percorsi["STUDIO_DB"]))

    gestore = archivio()
    fascicolo = gestore.nuovo("Cestino di collaudo", TipoFascicolo.CIVILE)
    primo = gestore.aggiungi_documento(fascicolo.id, "Allegato.txt", TipoDocumento.ALLEGATO, b"Versione da conservare.")
    omonimo = gestore.aggiungi_documento(fascicolo.id, "Allegato.txt", TipoDocumento.ALLEGATO, b"Documento diverso.",
                                        nome_originale=primo.nome)
    base = f"/fascicoli/{fascicolo.id}/documenti"
    percorso = gestore.percorso_documento_lettura(fascicolo.id, primo.id)

    with app.test_client() as client:
        _login(client, studio, admin)

        def lex(domanda):
            esito = client.post("/api/assistente/context", json={"question": domanda})
            assert esito.status_code == 200
            return esito.get_json()

        def prepara(comando):
            esito = lex(comando)
            scheda, = esito["lex_unified_chat"]["renderer_blocks"]
            conferma, = scheda["actions"]
            assert conferma["requires_confirmation"]
            return conferma["prompt"], esito["answer"]

        elenco = f"Mostra il cestino del fascicolo ID {fascicolo.id}"
        assert "è vuoto" in lex(elenco)["answer"]
        assert "Indica un solo fascicolo" in lex("Mostra il cestino del fascicolo ID inesistente")["answer"]
        suffisso = f"nel fascicolo ID {fascicolo.id}"
        assert "il nome è ambiguo" in lex(f'Sposta nel cestino il documento "{primo.nome}" {suffisso}')["answer"]

        def metadati(campo, valore, documento=None):
            identificativo = documento or f"ID {primo.id}"
            return f'Aggiorna {campo} del documento {identificativo} a {valore} {suffisso}'

        assert "il nome è ambiguo" in lex(metadati("note", '"Nota"', f'"{primo.nome}"'))["answer"]
        assert "data valida" in lex(metadati("data", "2026-02-31"))["answer"]
        assert "Indica un solo fascicolo" in lex(metadati("data", "2026-02-13").replace(fascicolo.id, "inesistente"))["answer"]
        note = metadati("note", '"Nota Lex verificata"')
        superata, _ = prepara(note)
        risposta_nativa = client.post(f"{base}/{primo.id}/metadati", headers={"Accept": "application/json"},
                                      data={"note": "Nota nativa", "data_documento": "2026-02-10", "tags": "nativo"})
        assert risposta_nativa.get_json()["ok"]
        assert "dati cambiati nel frattempo" in lex(superata)["answer"]
        assert "Dati del documento aggiornati" in lex(prepara(note)[0])["answer"]
        assert "già questo valore" in lex(note)["answer"]
        aggiorna_tag, _ = prepara(metadati("etichette", '"atto, urgenza, atto"'))
        assert "Dati del documento aggiornati" in lex(aggiorna_tag)["answer"]
        assert "non è più valida" in lex(aggiorna_tag)["answer"]
        aggiorna_data, _ = prepara(metadati("data", "2026-02-11"))
        aggiornata = lex(aggiorna_data)
        assert "Dati del documento aggiornati" in aggiornata["answer"]
        assert aggiornata["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["href"].endswith("#documenti")

        correnti = {doc.id: doc for doc in archivio().get(fascicolo.id).documenti}
        assert correnti[primo.id].note == "Nota Lex verificata"
        assert set(correnti[primo.id].tags) == {"atto", "urgenza"}
        assert correnti[primo.id].data_documento == "2026-02-11"
        assert not correnti[omonimo.id].note and not correnti[omonimo.id].tags
        assert client.get(f"{base}/{primo.id}/scarica").data == b"Versione da conservare."
        sposta = f"Sposta nel cestino il documento ID {primo.id} {suffisso}"
        recupera = f"Ripristina il documento ID {primo.id} dal cestino {suffisso}"
        definitivo = f"Elimina definitivamente il documento ID {primo.id} dal cestino {suffisso}"

        proposta, _ = prepara(sposta)
        assert percorso.exists() and not archivio().get(fascicolo.id).documenti_cestino
        assert "spostato nel cestino" in lex(proposta)["answer"]
        assert "non è più valida" in lex(proposta)["answer"]
        assert percorso.exists()
        voce, fonte = lex(elenco)["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "ID documento", "value": primo.id} in voce["fields"]
        assert fonte["items"][0]["href"] == f"/documenti?scope=cestino&fascicolo={fascicolo.id}"
        assert "ha 1 pagine" in lex(elenco + " pagina 2")["answer"]

        proposta, _ = prepara(recupera)
        assert "ripristinato nel fascicolo" in lex(proposta)["answer"]
        assert client.get(f"{base}/{primo.id}/scarica").data == b"Versione da conservare."
        assert "è vuoto" in lex(elenco)["answer"]

        assert "spostato nel cestino" in lex(prepara(sposta)[0])["answer"]
        proposta, avviso = prepara(definitivo)
        assert "è definitiva" in avviso and percorso.exists()
        assert client.post(f"{base}/{primo.id}/ripristina", headers={"Accept": "application/json"}).get_json()["ok"]
        assert client.post(f"{base}/{primo.id}/elimina", headers={"Accept": "application/json"}).get_json()["ok"]
        assert "Il documento è cambiato" in lex(proposta)["answer"]
        assert percorso.exists()
        assert "eliminato definitivamente" in lex(prepara(definitivo)[0])["answer"]
        assert "è vuoto" in lex(elenco)["answer"] and not percorso.exists()
        assert client.get(f"{base}/{omonimo.id}/scarica").data == b"Documento diverso."


def test_lex_crediti_paginati_e_csv_conservano_cliente_e_riepilogo(tmp_path):
    import csv
    from datetime import date
    from hashlib import sha256
    from io import StringIO
    from urllib.parse import parse_qs, urlsplit
    from uuid import uuid4

    from pct.clienti import GestioneClienti, TipoCliente
    from pct.fatturazione import GestioneFatturazione, StatoParcella, VoceParcella, parcella_revision
    from pct.parcella_incassi_repository import ParcellaIncassiRepository
    from pct.prima_nota_repository import PrimaNotaRepository
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path, multi_tenant=True)
    percorsi = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    db = StudioDB.get(percorsi["STUDIO_DB"])
    clienti = GestioneClienti(db_path=percorsi["CLIENTI_DB"], studio_db=db)
    primo, = clienti.tutti()
    omonimo = clienti.nuovo(TipoCliente.PERSONA_FISICA, nome=primo.nome, cognome=primo.cognome,
                           codice_fiscale="MSCMRC81A01H501D")
    fatture = GestioneFatturazione(db_path=percorsi["FATTURAZIONE_DB"], studio_db=db)

    def fattura(cliente, stato, importo):
        voce = fatture.crea(id_cliente=cliente.id, voci=[VoceParcella(descrizione="Collaudo crediti", prezzo_unitario=importo)])
        fatture.cambia_stato(voce.id, stato)
        return voce.id

    emesse = {fattura(primo, StatoParcella.EMESSA, 100 + i) for i in range(9)}
    scaduta = fattura(primo, StatoParcella.SCADUTA, 400)
    pagata = fattura(primo, StatoParcella.EMESSA, 300)
    estranea = fattura(omonimo, StatoParcella.EMESSA, 800)
    crediti = emesse | {scaduta}

    sorgente_cassa = tmp_path / "cassa-pre-adozione.json"
    sorgente_cassa.write_text("{}", encoding="utf-8")
    cassa = PrimaNotaRepository(db, studio.slug, actor_key=str(admin.id))
    cassa.ensure_schema()
    cassa.initialize({}, source_sha256=sha256(sorgente_cassa.read_bytes()).hexdigest(), backup_reference=str(sorgente_cassa))
    incassi = ParcellaIncassiRepository(db, studio.slug, actor_key=str(admin.id))
    incassi.ensure_schema()
    saldo = incassi.summary(pagata)["residual_cents"]
    registrata = incassi.register(invoice_id=pagata, amount_cents=saldo, paid_on=date.today().isoformat(),
                                   method="banca", note="Incasso annuale di collaudo", command_key=str(uuid4()),
                                   expected_revision=parcella_revision(fatture.get(pagata)))
    assert registrata["status"] == "PAID"

    with app.test_client() as client:
        _login(client, studio, admin)
        def lex(domanda):
            esito = client.post("/api/assistente/context", json={"question": domanda})
            assert esito.status_code == 200
            return esito.get_json()

        def renderer(payload):
            return payload["lex_unified_chat"]["renderer_blocks"]

        def azioni(payload):
            return renderer(payload)[-1]["items"]

        def documenti(payload):
            return {parse_qs(urlsplit(voce.get("href", "")).query)["id_documento"][0]
                    for voce in azioni(payload) if voce["label"].startswith("Apri gli incassi di")}

        comando = f"Mostra i crediti aperti del cliente codice fiscale {primo.codice_fiscale}"
        assert "Indica un solo cliente" in lex("Mostra i crediti aperti del cliente Marco Moscato")["answer"]
        prima = lex(comando)
        assert "Documenti visibili 10. Pagina 1 di 2." in prima["answer"]
        avanti = next(azione["prompt"] for azione in azioni(prima) if azione["label"] == "Pagina successiva")
        assert avanti.endswith(f"del cliente ID {primo.id} pagina 2")
        seconda = lex(avanti)
        assert "Pagina 2 di 2" in seconda["answer"]
        assert documenti(prima).isdisjoint(documenti(seconda))
        assert documenti(prima) | documenti(seconda) == crediti
        indietro = next(azione["prompt"] for azione in azioni(seconda) if azione["label"] == "Pagina precedente")
        assert documenti(lex(indietro)) == documenti(prima)
        assert "disponibili in 2 pagine" in lex(comando + " pagina 3")["answer"]
        assert documenti(lex(f"Mostra gli insoluti del cliente ID {primo.id}")) == {scaduta}
        incassato = lex(f"Mostra gli incassi dell’anno del cliente ID {primo.id}")
        assert documenti(incassato) == {pagata}
        assert any(campo["label"] == "Incassato nell’anno" for campo in renderer(incassato)[1]["fields"])
        assert "Non risultano documenti visibili" in lex(f"Esporta gli insoluti del cliente ID {omonimo.id} in CSV")["answer"]

        righe_native = client.get("/api/v1/ui/incassi-pagamenti").get_json()["cardRecords"]
        esportazione = lex(f"Esporta i crediti aperti del cliente ID {primo.id} in CSV")
        indirizzo = azioni(esportazione)[0]["href"]
        assert parse_qs(urlsplit(indirizzo).query) == {"riepilogo": ["crediti"], "id_cliente": [primo.id]}
        risposta = client.get(indirizzo)
        assert risposta.status_code == 200
        csv_lex = list(csv.DictReader(StringIO(risposta.data.decode("utf-8-sig")), delimiter=";"))
        attese = [riga["label"] for riga in righe_native if riga["id"].partition(":")[2] in crediti]
        assert [riga["Documento"] for riga in csv_lex] == attese
        assert estranea not in documenti(prima) | documenti(seconda)


def test_lex_conversione_pdfa_conserva_originale_e_blocca_documenti_firmati(tmp_path, monkeypatch):
    from hashlib import sha256
    from shutil import which

    import pymupdf

    from pct import validazione
    from pct.fascicoli import GestioneFascicoli, TipoDocumento, TipoFascicolo
    from pct.tenant import GestioneTenant
    from tests.test_pat_formweb import pdf_pades

    app, studio, admin = _seed_studio_con_moscato(tmp_path, multi_tenant=True)
    percorsi = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)

    def archivio():
        return GestioneFascicoli(db_path=percorsi["FASCICOLI_DB"], documents_dir=percorsi["FASCICOLI_DOCS"],
                                studio_db=StudioDB.get(percorsi["STUDIO_DB"]))

    def pdf(testo):
        with pymupdf.open() as documento:
            documento.new_page().insert_text((50, 50), testo)
            return documento.tobytes()

    originale = pdf("Originale di collaudo per la conversione")
    aggiornato = pdf("Versione aggiornata da conservare nello storico")
    gestore = archivio()
    fascicolo = gestore.nuovo("Conversione PDF/A di collaudo", TipoFascicolo.CIVILE)

    def aggiungi(nome, dati, **kwargs):
        return gestore.aggiungi_documento(fascicolo.id, nome, TipoDocumento.ALLEGATO, dati, **kwargs)

    documento = aggiungi("Originale.pdf", originale)
    telematico = aggiungi("Da PolisWeb.pdf", originale, fonte_documento="PORTALE_TELEMATICO")
    firmato = aggiungi("Firmato.pdf", pdf_pades(originale))
    testo = aggiungi("Testo.txt", b"Documento di testo.")
    illeggibile = aggiungi("Illeggibile.pdf", b"Byte che non sono PDF.")
    gia_pdfa = aggiungi("Gia convertito.pdf", originale, tags=["PDF/A-2B"])
    da_ruotare = aggiungi("Mappa del fascicolo.pdf", originale)

    with app.test_client() as client:
        _login(client, studio, admin)

        def lex(domanda):
            esito = client.post("/api/assistente/context", json={"question": domanda})
            assert esito.status_code == 200
            return esito.get_json()

        def comando(voce):
            return f"Converti il documento ID {voce.id} in PDF/A-2B nel fascicolo ID {fascicolo.id}"

        def proponi():
            scheda, = lex(comando(documento))["lex_unified_chat"]["renderer_blocks"]
            azione, = scheda["actions"]
            assert azione["requires_confirmation"]
            return azione["prompt"]

        assert "Indica un solo documento" in lex(comando(documento).replace(documento.id, "inesistente"))["answer"]
        assert "Indica un solo fascicolo" in lex(comando(documento).replace(fascicolo.id, "inesistente"))["answer"]
        for voce, messaggio in ((telematico, "forma ricevuta"), (firmato, "già firmato"), (testo, "seleziona un PDF"),
                                (illeggibile, "non è disponibile o non è leggibile"), (gia_pdfa, "già registrato")):
            assert messaggio in lex(comando(voce))["answer"]

        vecchia = proponi()
        archivio().sostituisci_documento(fascicolo.id, documento.id, documento.nome, aggiornato)
        assert "Il PDF è cambiato" in lex(vecchia)["answer"]
        nuova = proponi()
        assert "non è più valida" in lex(vecchia)["answer"]

        if not any(which(binario) for binario in ("gs", "gswin64c", "gswin32c")):
            # Sostituisce solo il convertitore esterno. Verifica, salvataggio e storico restano quelli nativi.
            def convertitore_di_prova(percorso):
                with pymupdf.open(percorso) as lettore:
                    lettore.set_xml_metadata(
                        '<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
                        '<rdf:Description xmlns:pdfaid="http://www.aiim.org/pdfa/ns/id/">'
                        '<pdfaid:part>2</pdfaid:part><pdfaid:conformance>B</pdfaid:conformance></rdf:Description></rdf:RDF></x:xmpmeta>'
                    )
                    contenuto = lettore.tobytes()
                Path(percorso).write_bytes(contenuto)
                return {"ok": True}

            monkeypatch.setattr(validazione, "converti_pdfa", convertitore_di_prova)

        salvato_nel_frattempo = pdf("Versione salvata durante la conversione")
        sostituisci = GestioneFascicoli.sostituisci_documento

        def sostituisci_dopo_scrittura_nativa(gestore, id_fasc, id_doc, **kwargs):
            sostituisci(archivio(), id_fasc, id_doc, documento.nome, salvato_nel_frattempo)
            return sostituisci(gestore, id_fasc, id_doc, **kwargs)

        with monkeypatch.context() as concorrente:
            concorrente.setattr(GestioneFascicoli, "sostituisci_documento", sostituisci_dopo_scrittura_nativa)
            assert "non è più sostituibile" in lex(nuova)["answer"]
        percorso = archivio().percorso_documento_lettura(fascicolo.id, documento.id)
        assert percorso.read_bytes() == salvato_nel_frattempo

        convertita = lex(proponi())
        assert "Documento convertito in PDF/A-2B" in convertita["answer"]
        scheda, = convertita["lex_unified_chat"]["renderer_blocks"]
        visualizza = scheda["actions"][0]["href"]
        corrente = client.get(visualizza).data
        assert corrente.startswith(b"%PDF-")
        assert {"label": "Impronta SHA-256", "value": sha256(corrente).hexdigest()} in scheda["fields"]
        [versioni, _, *storico] = lex(
            f"Mostra le versioni del documento ID {documento.id} nel fascicolo ID {fascicolo.id}"
        )["lex_unified_chat"]["renderer_blocks"]
        assert versioni["title"] == documento.nome
        assert {client.get(riga["actions"][0]["href"]).data for riga in storico} == {originale, aggiornato, salvato_nel_frattempo}
        assert "già registrato" in lex(comando(documento))["answer"]

        def ruota(voce, gradi=90):
            return f"Ruota il documento ID {voce.id} di {gradi} gradi nel fascicolo ID {fascicolo.id}"

        def proponi_rotazione():
            scheda, = lex(ruota(da_ruotare))["lex_unified_chat"]["renderer_blocks"]
            assert {"label": "Rotazione oraria", "value": "90°"} in scheda["fields"]
            [azione] = scheda["actions"]
            assert azione["requires_confirmation"]
            return azione["prompt"]

        assert "90, 180 o 270" in lex(ruota(da_ruotare, 33))["answer"]
        assert "firmato" in lex(ruota(firmato))["answer"]
        assert "PDF non firmati" in lex(ruota(testo))["answer"]
        assert "un solo documento" in lex(ruota(da_ruotare).replace(da_ruotare.id, "inesistente"))["answer"]
        obsoleta = proponi_rotazione()
        archivio().sostituisci_documento(fascicolo.id, da_ruotare.id, da_ruotare.nome, aggiornato)
        assert "Il PDF è cambiato" in lex(obsoleta)["answer"]
        prima = {voce.id for voce in archivio().get(fascicolo.id).documenti}
        conferma = proponi_rotazione()
        assert {voce.id for voce in archivio().get(fascicolo.id).documenti} == prima
        ruotata = lex(conferma)
        scheda, = ruotata["lex_unified_chat"]["renderer_blocks"]
        copia = next(azione["href"] for azione in scheda["actions"] if azione["label"] == "Scarica la copia ruotata")
        risposta = client.get(copia)
        assert risposta.status_code == 200 and risposta.data != aggiornato
        with pymupdf.open(stream=risposta.data, filetype="pdf") as pdf_ruotato:
            assert pdf_ruotato[0].rotation == 90
            assert "Versione aggiornata" in pdf_ruotato[0].get_text()
        assert archivio().percorso_documento_lettura(fascicolo.id, da_ruotare.id).read_bytes() == aggiornato
        assert len({voce.id for voce in archivio().get(fascicolo.id).documenti} - prima) == 1
        assert "non è più valida" in lex(conferma)["answer"]


def test_lex_salva_solo_la_bozza_fattura_confermata_per_il_fascicolo_esatto(tmp_path):
    from urllib.parse import parse_qs, urlsplit

    from pct.clienti import GestioneClienti, TipoCliente
    from pct.fascicoli import GestioneFascicoli, TipoFascicolo
    from pct.fatturazione import GestioneFatturazione, StatoParcella
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path, multi_tenant=True)
    percorsi = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    db = StudioDB.get(percorsi["STUDIO_DB"])

    def anagrafica():
        return GestioneClienti(db_path=percorsi["CLIENTI_DB"], studio_db=db)

    def archivio_fatture():
        return GestioneFatturazione(db_path=percorsi["FATTURAZIONE_DB"], studio_db=db)

    cliente, = anagrafica().tutti()
    omonimo = anagrafica().nuovo(TipoCliente.PERSONA_FISICA, nome=cliente.nome, cognome=cliente.cognome,
                                codice_fiscale="MSCMRC81A01H501D")
    fascicoli = GestioneFascicoli(db_path=percorsi["FASCICOLI_DB"], documents_dir=percorsi["FASCICOLI_DOCS"], studio_db=db)
    milano = fascicoli.nuovo("Fascicolo Milano", TipoFascicolo.CIVILE, id_cliente=cliente.id,
                             numero_rg="454", anno_rg=2026, tribunale="Tribunale di Milano")
    roma = fascicoli.nuovo("Fascicolo Roma", TipoFascicolo.CIVILE, id_cliente=omonimo.id,
                           numero_rg="454", anno_rg=2026, tribunale="Tribunale di Roma")
    with app.test_client() as client:
        _login(client, studio, admin)

        def lex(domanda):
            esito = client.post("/api/assistente/context", json={"question": domanda})
            assert esito.status_code == 200
            return esito.get_json()

        modello = f"Prepara una proforma per il cliente codice fiscale {cliente.codice_fiscale} nel fascicolo ID {milano.id}"
        voci = ' con voce "Studio atti" da 125,50 euro quantità 2 e voce "Visura" da 20 euro tipo spese'
        assert "appartengono a schede diverse" in lex(modello.replace(milano.id, roma.id) + voci)["answer"]
        assert "un importo positivo" in lex(modello + ' con voce "Studio atti" da 0 euro')["answer"]
        assert "Conferma salvataggio" not in repr(lex(modello))
        assert "Indica un solo cliente" in lex(f"Prepara una proforma per il cliente Marco Moscato{voci}")["answer"]
        assert "un solo fascicolo" in lex(modello.replace(milano.id, "inesistente") + voci)["answer"]
        assert "fino a cinque voci" in lex(modello + ' con voce "Studio" da 10 euro' + ' e voce "Studio" da 10 euro' * 5)["answer"]

        def proponi():
            scheda, azioni = lex(modello + voci)["lex_unified_chat"]["renderer_blocks"]
            assert {"label": "Fascicolo", "value": milano.titolo} in scheda["fields"]
            indirizzo = urlsplit(azioni["items"][0]["href"])
            assert parse_qs(indirizzo.query) == {
                "id_cliente": [cliente.id], "documento_operativo": ["PROFORMA"], "id_fascicolo": [milano.id],
            }
            assert {"label": "Studio atti", "value": "2 × € 125,50"} in scheda["fields"]
            conferma = azioni["items"][1]
            assert conferma["requires_confirmation"]
            return conferma["prompt"]

        incompleta = lex(proponi())
        assert "dello studio nelle impostazioni" in incompleta["answer"] and not archivio_fatture().tutte()
        impostazioni = "/api/v1/ui/impostazioni"
        dati_studio = client.get(impostazioni).get_json()["studio"]
        configurato = client.post(impostazioni + "/studio", json={
            **dati_studio, "cf": "RSSMRA80A01H501U", "iban": "IT60X0542811101000000123456",
        })
        assert configurato.get_json()["ok"]

        sospesa = proponi()
        assert not archivio_fatture().tutte()
        anagrafica().aggiorna(cliente.id, nome="Marco Carlo")
        assert "sono cambiati" in lex(sospesa)["answer"]
        assert not archivio_fatture().tutte()
        conferma = proponi()
        esito = lex(conferma)
        assert "creata" in esito["answer"], esito["answer"]
        [bozza] = archivio_fatture().tutte()
        assert bozza.stato == StatoParcella.BOZZA and not bozza.sdi_data_invio
        assert bozza.id_cliente == cliente.id and bozza.id_fascicolo == milano.id
        assert bozza.dati_personalizzati["document"]["documento_operativo"] == "PROFORMA"
        assert [(r.descrizione, r.quantita, r.prezzo_unitario, r.tipo) for r in bozza.voci] == [
            ("Studio atti", 2, 125.50, "ONORARIO"), ("Visura", 1, 20, "SPESE"),
        ]
        [azione] = esito["lex_unified_chat"]["renderer_blocks"][0]["items"]
        assert parse_qs(urlsplit(azione["href"]).query) == {"id_documento": [bozza.id]}
        assert "non è più valida" in lex(conferma)["answer"]
        assert [p.id for p in archivio_fatture().tutte()] == [bozza.id]


def test_lex_conferma_numerazione_fatture_con_la_revisione_del_solo_anno(tmp_path):
    app, studio, admin = _seed_studio_con_moscato(tmp_path, multi_tenant=True)
    with app.test_client() as client:
        _login(client, studio, admin)
        endpoint = "/api/v1/ui/fatturazione"
        anno = 2032

        def lex(domanda):
            esito = client.post("/api/assistente/context", json={"question": domanda})
            assert esito.status_code == 200
            return esito.get_json()

        def nativo(periodo=anno):
            ritorno = client.get(endpoint, query_string={"anno": periodo})
            assert ritorno.status_code == 200
            return ritorno.get_json()["numbering"]

        comando = f"Imposta la numerazione delle fatture del {anno} con ultimo numero 44"

        def proponi():
            scheda, azioni = lex(comando)["lex_unified_chat"]["renderer_blocks"]
            assert {"label": "Prossimo numero fiscale con la proposta", "value": f"{anno}/045"} in scheda["fields"]
            conferma = azioni["items"][1]
            assert conferma["requires_confirmation"]
            return conferma["prompt"]

        assert "dal 2000 al 2100" in lex("Mostra la numerazione delle fatture del 1800")["answer"]
        prima, altra = nativo(), nativo(anno + 1)
        superata = proponi()
        assert nativo() == prima
        scritta = client.post(endpoint + "/numerazione", json={
            "anno": anno, "ultimoNumeroUsato": 33, "expected_revision": prima["revision"],
        })
        assert scritta.status_code == 200 and nativo()["ultimoNumeroConfigurato"] == 33
        assert "numerazione è cambiata" in lex(superata)["answer"]
        conferma = proponi()
        esito = lex(conferma)
        assert "Numerazione fatture aggiornata" in esito["answer"]
        azione = esito["lex_unified_chat"]["renderer_blocks"][0]["items"][0]
        scheda = lex(azione["prompt"])["lex_unified_chat"]["renderer_blocks"][0]
        assert {"label": "Prossimo numero fiscale", "value": f"{anno}/045"} in scheda["fields"]
        assert nativo()["ultimoNumeroConfigurato"] == 44
        assert nativo(anno + 1) == altra
        assert "non è più disponibile" in lex(conferma)["answer"]


def test_lex_comunicazioni_fascicolo_pagina_e_apre_eml_esatto(tmp_path, monkeypatch):
    from email.message import EmailMessage

    from pct.fascicoli import GestioneFascicoli, TipoDocumento, TipoFascicolo
    from pct.pec_pipeline import PecAuditRepository
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path, multi_tenant=True)
    percorsi = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    fascicoli = GestioneFascicoli(
        db_path=percorsi["FASCICOLI_DB"], documents_dir=percorsi["FASCICOLI_DOCS"], studio_db=StudioDB.get(percorsi["STUDIO_DB"]),
    )
    pratica = fascicoli.nuovo("Comunicazioni della pratica", TipoFascicolo.CIVILE)
    altra = fascicoli.nuovo("Comunicazioni di altra pratica", TipoFascicolo.CIVILE)

    def archivia(fascicolo, numero, testo):
        eml = EmailMessage()
        eml["From"], eml["To"] = "mittente@example.test", "studio@example.test"
        eml["Subject"] = f"Comunicazione {numero}"
        eml.set_content(testo)
        originale = eml.as_bytes()
        doc = fascicoli.aggiungi_documento(fascicolo.id, f"messaggio-{numero}.eml", TipoDocumento.ALLEGATO, originale)
        return doc, originale

    for numero in range(8):
        archivia(pratica, numero, f"Testo intermedio {numero}.")
    ultimo, originale = archivia(pratica, 8, "Contenuto dell'ultimo EML della pratica.")
    archivia(altra, 8, "Contenuto di un'altra pratica.")

    audit = PecAuditRepository(Path(percorsi["EMAIL_CASELLA_DB"]).parent / "pec_audit.sqlite", tenant_id=studio.slug)
    riferimenti = []
    for riferimento, titolo in ((pratica.id, "PEC della pratica"), (altra.id, "PEC di altra pratica")):
        eml = EmailMessage()
        eml["From"], eml["To"] = "mittente@example.test", "studio@example.test"
        eml["Subject"] = titolo
        eml.set_content(f"Corpo di collaudo: {titolo}.")
        messaggio = audit.ingest_mime(
            eml.as_bytes(), account_email="studio@example.test", folder="INBOX", imap_uid=riferimento,
        )
        riferimenti.append((riferimento, studio.slug, messaggio["id"]))
    audit.run_pending_jobs(limit=12, actor="qa")
    with audit.connect() as conn:
        conn.executemany("UPDATE pec_messages SET linked_fascicolo_id=? WHERE tenant_id=? AND id=?", riferimenti)

    with app.test_client() as client:
        _login(client, studio, admin)

        def lex(domanda):
            esito = client.post("/api/assistente/context", json={"question": domanda})
            assert esito.status_code == 200
            return esito.get_json()

        comando = f"Mostra i messaggi archiviati del fascicolo ID {pratica.id}"
        assert "Pagina 1 di 2" in lex(comando)["answer"]
        seconda = lex(comando + " pagina 2")
        assert "Pagina 2 di 2" in seconda["answer"]
        [azioni] = seconda["lex_unified_chat"]["renderer_blocks"]
        [apri, leggi] = [voce for voce in azioni["items"] if ultimo.nome in voce["label"]]
        assert apri["href"] == f"/fascicoli/{pratica.id}/documenti/{ultimo.id}/visualizza"
        assert client.get(apri["href"]).status_code == 200
        assert client.get(f"/fascicoli/{pratica.id}/documenti/{ultimo.id}/scarica").data == originale
        lettura = lex(leggi["prompt"])
        assert "dell'ultimo EML della pratica" in str(lettura["lex_unified_chat"]["renderer_blocks"])
        assert "un'altra pratica" not in str(lettura)
        assert "Sono disponibili 2 pagine" in lex(comando + " pagina 3")["answer"]
        assert "Non ho trovato un fascicolo visibile" in lex(comando.replace(pratica.id, "inesistente"))["answer"]

        pec = lex(f"Mostra le PEC collegate del fascicolo ID {pratica.id}")
        assert "1 PEC in casella e 0 messaggi EML" in pec["answer"], pec["answer"]
        scheda, azioni_pec = pec["lex_unified_chat"]["renderer_blocks"]
        assert scheda["title"] == "PEC della pratica"
        assert "PEC di altra pratica" not in str(pec)
        [leggi_pec] = [voce for voce in azioni_pec["items"] if voce.get("prompt")]
        assert leggi_pec["prompt"].startswith("Leggi la PEC da audit ID ")
        risposta_pec = lex(leggi_pec["prompt"])
        assert "Corpo di collaudo: PEC della pratica." in str(risposta_pec["lex_unified_chat"]["renderer_blocks"])

        from pct.email_mailbox_repository import MailboxNotInitialized

        def casella_assente(**_):
            raise MailboxNotInitialized("Casella di prova assente")

        monkeypatch.setattr("web.services.react_email_bridge.build_react_email_payload", casella_assente)
        disponibili = lex(f"Mostra le comunicazioni del fascicolo ID {pratica.id} pagina 2")
        assert "La casella PEC dello studio non è disponibile" in disponibili["answer"]
        assert "Pagina 2 di 2" in disponibili["answer"]
        [fonti] = disponibili["lex_unified_chat"]["renderer_blocks"]
        assert any(voce.get("prompt") == leggi["prompt"] for voce in fonti["items"])


def test_lex_firma_archiviata_distingue_busta_firmata_e_certificato_qualificato(tmp_path, monkeypatch):
    from hashlib import sha256
    from urllib.parse import parse_qs, urlsplit

    from pct import eidas_document_validation
    from pct.fascicoli import GestioneFascicoli, TipoDocumento, TipoFascicolo
    from pct.tenant import GestioneTenant
    from tests.buste_firma_fixtures import PDF_PROVA
    from tests.test_pec_allegati_firmati import _busta_cades

    app, studio, admin = _seed_studio_con_moscato(tmp_path, multi_tenant=True)
    percorsi = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    fascicoli = GestioneFascicoli(
        db_path=percorsi["FASCICOLI_DB"], documents_dir=percorsi["FASCICOLI_DOCS"], studio_db=StudioDB.get(percorsi["STUDIO_DB"]),
    )
    pratica = fascicoli.nuovo("Verifica delle firme dei documenti", TipoFascicolo.CIVILE)
    unsigned = fascicoli.aggiungi_documento(pratica.id, "atto-non-firmato.pdf", TipoDocumento.ALLEGATO, PDF_PROVA)
    firmato = _busta_cades(PDF_PROVA)
    busta = fascicoli.aggiungi_documento(pratica.id, "atto-firmato.pdf.p7m", TipoDocumento.ALLEGATO, firmato)
    monkeypatch.setattr(eidas_document_validation, "_trusted_registry", lambda: (
        eidas_document_validation.TSPRegistry(), {"paesi_verificati": [], "paesi_non_disponibili": ["IT"]},
    ))

    with app.test_client() as client:
        _login(client, studio, admin)

        def lex(domanda):
            esito = client.post("/api/assistente/context", json={"question": domanda})
            assert esito.status_code == 200
            return esito.get_json()

        riferimento = f"nel fascicolo ID {pratica.id}"
        assert "Indica un solo fascicolo" in lex("Verifica la firma del documento ID inesistente")["answer"]
        assert "Indica un solo documento" in lex(f"Verifica la firma del documento ID inesistente {riferimento}")["answer"]
        assert "non ha rilevato firme" in lex(f"Verifica la firma del documento ID {unsigned.id} {riferimento}")["answer"]
        risposta = lex(f"Verifica la firma del documento «atto-firmato.pdf.p7m» {riferimento}")
        assert "Firme rilevate 1" in risposta["answer"]
        scheda, firmatario = risposta["lex_unified_chat"]["renderer_blocks"]
        base = f"/fascicoli/{pratica.id}/documenti/{busta.id}"
        nativa = client.get(f"/api{base}/info-firma").get_json()
        impronta = sha256(firmato).hexdigest()
        assert {"label": "Impronta SHA-256", "value": impronta} in scheda["fields"]
        assert scheda["actions"][1]["href"] == f"{base}/visualizza"
        assert firmatario["title"] == nativa["firme"][0]["intestatario"] == "Prova firma"

        apri_firma = lex(f"Firma il documento ID {unsigned.id} con firma esterna {riferimento}")
        link = apri_firma["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["href"]
        destinazione = urlsplit(link)
        assert destinazione.path == f"/fascicoli/{pratica.id}/documenti/{unsigned.id}/firma"
        assert parse_qs(destinazione.query)["impronta"] == [sha256(PDF_PROVA).hexdigest()]
        assert destinazione.fragment == "firma-esterna"
        assert "contiene già firme" in lex(f"Firma il documento ID {busta.id} {riferimento}")["answer"]

        esito_eidas = lex(f"Verifica eIDAS del documento ID {busta.id} {riferimento}")
        assert "Firme rilevate 1" in esito_eidas["answer"]
        scheda_eidas, esito_firma = esito_eidas["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "Liste non disponibili", "value": "IT"} in scheda_eidas["fields"]
        assert {"label": "Certificato qualificato", "value": "Non accertato"} in esito_firma["fields"]
        assert {"label": "Dispositivo qualificato", "value": "Non accertato"} in esito_firma["fields"]

        rinomina = f'Rinomina il documento ID {busta.id} in "Busta verificata" {riferimento}'
        assert "Indica un solo documento" in lex(rinomina.replace(busta.id, "inesistente"))["answer"]
        assert "estensione del documento" in lex(rinomina.replace("Busta verificata", "Busta verificata.txt"))["answer"]
        assert "ha già questo nome" in lex(rinomina.replace("Busta verificata", busta.nome))["answer"]

        def anteprima_rinomina():
            [scheda_rinomina] = lex(rinomina)["lex_unified_chat"]["renderer_blocks"]
            assert {"label": "Nuovo nome", "value": "Busta verificata.pdf.p7m"} in scheda_rinomina["fields"]
            return scheda_rinomina["actions"][0]["prompt"]

        precedente = anteprima_rinomina()
        aggiorna = client.post(f"{base}/rinomina", json={"nome_file": "Verifica parallela"},
                               headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"})
        assert aggiorna.status_code == 200 and aggiorna.get_json()["ok"]
        assert "documento è cambiato" in lex(precedente)["answer"]
        conferma = anteprima_rinomina()
        assert "Nome documento aggiornato" in lex(conferma)["answer"]
        assert "non è più valida" in lex(conferma)["answer"]
        dopo = client.get(f"/api{base}/info-firma").get_json()
        assert dopo["nome"] == "Busta verificata.pdf.p7m" and dopo["sha256"] == impronta
        assert dopo["firme"] == nativa["firme"]
        assert client.get(f"/api/fascicoli/{pratica.id}/documenti/{unsigned.id}/info-firma").get_json()["nome"] == unsigned.nome


def test_lex_attestazione_confermata_salva_il_pdf_esatto_e_apre_la_firma(tmp_path):
    import io
    from hashlib import sha256
    from urllib.parse import parse_qs, urlsplit

    from pypdf import PdfReader

    from pct.fascicoli import GestioneFascicoli, TipoDocumento, TipoFascicolo
    from pct.tenant import GestioneTenant
    from tests.test_penale_pdp import pdf_testo

    app, studio, admin = _seed_studio_con_moscato(tmp_path, multi_tenant=True)
    percorsi = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    fascicoli = GestioneFascicoli(
        db_path=percorsi["FASCICOLI_DB"], documents_dir=percorsi["FASCICOLI_DOCS"], studio_db=StudioDB.get(percorsi["STUDIO_DB"]),
    )
    pratica = fascicoli.nuovo("Rilascio attestazione", TipoFascicolo.CIVILE)
    originale = pdf_testo("Originale di collaudo")
    documento = fascicoli.aggiungi_documento(pratica.id, "Atto.pdf", TipoDocumento.ALLEGATO, originale)
    firmato = fascicoli.aggiungi_documento(
        pratica.id, "Altra copia.pdf", TipoDocumento.ALLEGATO, pdf_testo("Copia con stato firmato"), firmato=True,
    )
    base = f"/fascicoli/{pratica.id}/documenti/{documento.id}"

    with app.test_client() as client:
        _login(client, studio, admin)

        def lex(domanda):
            risposta = client.post("/api/assistente/context", json={"question": domanda})
            assert risposta.status_code == 200
            return risposta.get_json()

        comando = f"Prepara l’attestazione di conformità del documento ID {documento.id} nel fascicolo ID {pratica.id}"
        assert "Indica un solo documento" in lex(comando.replace(documento.id, "inesistente"))["answer"]
        assert "già firmato" in lex(comando.replace(documento.id, firmato.id))["answer"]
        [modulo] = lex(comando)["lex_unified_chat"]["renderer_blocks"]
        parametri = parse_qs(urlsplit(modulo["actions"][0]["href"]).query)
        assert parametri["attesta_documento"] == [documento.id]
        assert parametri["impronta_attestazione"] == [sha256(originale).hexdigest()]
        assert "oggetto JSON valido" in lex(comando + ' con dati {"luogo":}')["answer"]
        assert "opzioni del modulo" in lex(comando + ' con dati {"anteprima":false}')["answer"]

        dati = ' con dati {"avvocato":"Ada Collaudo","luogo":"Taurianova","data":"2026-10-19","posizione":"pagina"}'

        def prepara():
            [scheda] = lex(comando + dati)["lex_unified_chat"]["renderer_blocks"]
            [formula] = [campo["value"] for campo in scheda["fields"] if campo["label"] == "Testo da apporre"]
            assert "Avv. Ada Collaudo" in formula and "Taurianova, 19.10.2026" in formula
            return scheda["actions"][-1]["prompt"]

        precedente = prepara()
        assert client.get(f"{base}/scarica").data == originale
        revisione = pdf_testo("Atto aggiornato nel fascicolo")
        fascicoli.sostituisci_documento(pratica.id, documento.id, documento.nome, revisione)
        assert "Il PDF è cambiato" in lex(precedente)["answer"]
        assert client.get(f"{base}/scarica").data == revisione

        conferma = prepara()
        esito = lex(conferma)
        assert "Ora firma digitalmente" in esito["answer"]
        [salvata] = esito["lex_unified_chat"]["renderer_blocks"]
        link = urlsplit(salvata["actions"][0]["href"])
        assert link.path == f"{base}/firma"
        finale = client.get(f"{base}/scarica").data
        assert parse_qs(link.query)["impronta"] == [sha256(finale).hexdigest()]
        testo_pdf = " ".join(" ".join((p.extract_text() or "").split()) for p in PdfReader(io.BytesIO(finale)).pages)
        assert "Atto aggiornato nel fascicolo" in testo_pdf and "Ada Collaudo" in testo_pdf
        riferimento = f"documento ID {documento.id} nel fascicolo ID {pratica.id}"
        _, _, *storico = lex(f"Mostra le versioni del {riferimento}")["lex_unified_chat"]["renderer_blocks"]
        assert {client.get(riga["actions"][0]["href"]).data for riga in storico} == {originale, revisione}
        assert "non è più valida" in lex(conferma)["answer"]


def test_lex_local_signer_usa_catalogo_e_diagnosi_native_dello_studio(tmp_path):
    app, studio, admin = _seed_studio_con_moscato(tmp_path, multi_tenant=True)
    with app.test_client() as client:
        _login(client, studio, admin)

        def lex(domanda):
            risposta = client.post("/api/assistente/context", json={"question": domanda})
            assert risposta.status_code == 200
            return risposta.get_json()

        diagnostica = "Mostra la diagnosi del Local Signer"
        assert "non riporta diagnosi" in lex(diagnostica)["answer"]
        for numero, esito in enumerate((True, False)):
            response = client.post("/api/v1/ui/local-signer/diagnostics", json={
                "source": "browser-local-signer",
                "context": {"event": f"collaudo-{numero}", "codice_fiscale": "Valore da non mostrare"},
                "local_signer": {"ok": esito, "versione": f"1.0.{numero}"},
            })
            assert response.status_code == 200 and response.get_json()["ok"]

        [ultima, precedente] = lex(diagnostica + " ultime 2")["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "Versione rilevata", "value": "1.0.1"} in ultima["fields"]
        assert {"label": "Esito", "value": "Negativo"} in ultima["fields"]
        assert {"label": "Esito", "value": "Positivo"} in precedente["fields"]
        assert "Valore da non mostrare" not in repr([ultima, precedente])
        latest = client.get("/api/v1/ui/local-signer/diagnostics/latest?limit=1").get_json()["items"][0]
        assert {"label": "Evento", "value": latest["context"]["event"]} in ultima["fields"]

        [installer] = lex("Scarica il pacchetto Local Signer per Windows")["lex_unified_chat"]["renderer_blocks"]
        assert installer["actions"] == [{"label": "Scarica installer Windows", "href": "/polisWeb/local-signer/setup/windows"}]
        [controllo] = lex("Verifica il Local Signer")["lex_unified_chat"]["renderer_blocks"]
        assert controllo["actions"][0]["href"] == "/portali/pst/acquisizione?passo=accesso"
        guida = lex("Consulta il Local Signer")["lex_unified_chat"]["renderer_blocks"]
        critici = lex("Mostra i controlli critici della firma digitale")["lex_unified_chat"]["renderer_blocks"]
        assert len(guida[0]["actions"]) == 4 and len(guida) >= len(critici) > 1
        assert all(campo["label"].endswith("(critico)") for scheda in critici[1:] for campo in scheda["fields"])


def test_lex_sincronizza_il_repertorio_uffici_e_rilegge_il_report_nativo(tmp_path, monkeypatch):
    from pct import sync_uffici

    cache = tmp_path / "repertorio-collaudo" / "uffici_giudiziari.json"
    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    app.config["UFFICI_GIUDIZIARI_DB"] = str(cache)
    monkeypatch.setenv("PCT_UFFICI_DB", str(cache))
    monkeypatch.setattr(sync_uffici, "sync_da_pst", lambda: [])
    monkeypatch.setattr(sync_uffici, "sync_da_giustizia_amm", lambda: [])
    monkeypatch.setattr(sync_uffici, "sync_da_giustizia_tributaria", lambda: [])
    monkeypatch.setattr(sync_uffici, "arricchisci_pec_da_ipa", lambda uffici: (uffici, 0, {"ok": True}))

    with app.test_client() as client:
        _login(client, studio, admin)

        def chat(domanda):
            response = client.post("/api/assistente/context", json={"question": domanda})
            assert response.status_code == 200
            return response.get_json()

        storico = "Mostra il report di sincronizzazione degli uffici giudiziari"
        assert "Nessun sync eseguito" in chat(storico)["answer"]
        proposta = chat("Sincronizza gli uffici giudiziari")
        [scheda] = proposta["lex_unified_chat"]["renderer_blocks"]
        [azione] = scheda["actions"]
        assert azione["requires_confirmation"]
        conferma = azione["prompt"]
        assert sync_uffici.carica_ultimo_report(str(cache)) is None
        assert "non è più valida" in chat(conferma.replace("uffici sync ", "uffici variazioni "))["answer"]
        assert sync_uffici.carica_ultimo_report(str(cache)) is None

        assert "Operazione completata dal gestionale" in chat(conferma)["answer"]
        assert "non è più valida" in chat(conferma)["answer"]
        nativo = client.get("/api/uffici/sync/report").get_json()
        assert nativo["ok"] and nativo["resolver_pst"]["ok"]
        esito = chat(storico)
        [scheda] = esito["lex_unified_chat"]["renderer_blocks"]
        assert esito["answer"] == "Report di sincronizzazione registrato."
        assert {"label": "Uffici nell’elenco", "value": str(nativo["n_totale_post"])} in scheda["fields"]
        assert {"label": "PEC aggiornate", "value": str(nativo["n_pec_aggiornate"])} in scheda["fields"]
        assert scheda["actions"][0]["href"] == "/api/uffici/sync/report"
        assert sync_uffici.carica_ultimo_report(str(cache))["sync_il"] == nativo["sync_il"]

        permesso = type(admin).ha_permesso
        with monkeypatch.context() as limitato:
            limitato.setattr(type(admin), "ha_permesso", lambda utente, chiave: chiave != "utenti.leggi" and permesso(utente, chiave))
            assert "non consente" in chat(storico)["answer"]
            assert "non consente" in chat("Sincronizza gli uffici giudiziari")["answer"]
            assert client.get("/api/uffici/sync/report").status_code == 403


def test_lex_apre_i_pdf_nativi_di_fascicolo_e_faldone_per_ufficio_e_cliente(tmp_path):
    import fitz

    from pct.clienti import GestioneClienti, TipoCliente
    from pct.fascicoli import GestioneFascicoli, TipoFascicolo
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    db = StudioDB.get(paths["STUDIO_DB"])
    clienti = GestioneClienti(db_path=paths["CLIENTI_DB"], studio_db=db)
    cliente, = clienti.tutti()
    omonimo = clienti.nuovo(TipoCliente.PERSONA_FISICA, nome=cliente.nome, cognome=cliente.cognome)
    fascicoli = GestioneFascicoli(db_path=paths["FASCICOLI_DB"], documents_dir=paths["FASCICOLI_DOCS"], studio_db=db)
    palmi = fascicoli.nuovo(
        "Pratica Palmi di collaudo", TipoFascicolo.CIVILE, id_cliente=cliente.id,
        numero_rg="345", anno_rg=2026, tribunale="Tribunale di Palmi",
    )
    reggio = fascicoli.nuovo(
        "Pratica Reggio dell’omonimo", TipoFascicolo.CIVILE, id_cliente=omonimo.id,
        numero_rg="345", anno_rg=2026, tribunale="Tribunale di Reggio Calabria",
    )

    with app.test_client() as client:
        _login(client, studio, admin)

        def chat(domanda):
            response = client.post("/api/assistente/context", json={"question": domanda})
            assert response.status_code == 200
            return response.get_json()

        def pdf(domanda, url):
            esito = chat(domanda)
            assert esito["query_type"] == "pdf_fascicolo_cliente"
            [scheda] = esito["lex_unified_chat"]["renderer_blocks"]
            [azione] = scheda["actions"]
            assert azione["href"] == url
            risposta = client.get(url)
            assert risposta.status_code == 200 and risposta.mimetype == "application/pdf"
            with fitz.open(stream=risposta.data, filetype="pdf") as documento:
                return "\n".join(pagina.get_text() for pagina in documento)

        assert "Indica un solo fascicolo" in chat("Scarica il PDF del fascicolo RG 345/2026")["answer"]
        copertina = pdf(
            "Apri la copertina PDF del fascicolo RG 345/2026 presso il Tribunale di Palmi",
            f"/fascicoli/{palmi.id}/copertina",
        )
        assert palmi.titolo in copertina and "Tribunale di Palmi" in copertina
        ubicazione = pdf(f"Scarica il PDF del fascicolo ID {reggio.id}", f"/fascicoli/{reggio.id}/pdf")
        assert reggio.numero in ubicazione and "Reggio" in ubicazione and palmi.titolo not in ubicazione
        assert "Più schede cliente visibili" in chat("Scarica il PDF del faldone del cliente Marco Moscato")["answer"]
        assert "Non ho trovato una cartella" in chat("Apri la copertina del faldone cliente persona inesistente")["answer"]
        for estratto, destinazione in (("la copertina", "copertina"), ("il PDF", "pdf")):
            testo = pdf(
                f"Apri {estratto} del faldone del cliente CF {cliente.codice_fiscale}",
                f"/clienti/{cliente.id}/faldone/{destinazione}",
            )
            assert palmi.titolo in testo and "Tribunale di Reggio Calabria" not in testo
            if destinazione == "pdf":
                assert testo.count(palmi.titolo) == 1


def test_assistente_scarica_zip_della_sola_cartella_cliente_richiesta(tmp_path: Path):
    from io import BytesIO
    from zipfile import ZipFile

    from pct.clienti import GestioneClienti, TipoCliente
    from pct.fascicoli import GestioneFascicoli, TipoDocumento, TipoFascicolo
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    db = StudioDB.get(paths["STUDIO_DB"])
    clienti = GestioneClienti(db_path=paths["CLIENTI_DB"], studio_db=db)
    cliente, = clienti.tutti()
    omonimo = clienti.nuovo(TipoCliente.PERSONA_FISICA, nome="Marco", cognome="Moscato")
    fascicoli = GestioneFascicoli(
        db_path=paths["FASCICOLI_DB"], documents_dir=paths["FASCICOLI_DOCS"], studio_db=db,
    )
    attivo = fascicoli.nuovo("Pratica attiva", TipoFascicolo.CIVILE, id_cliente=cliente.id)
    archiviato = fascicoli.nuovo("Pratica archiviata", TipoFascicolo.CIVILE, id_cliente=cliente.id)
    fascicoli.nuovo("Pratica omonimo", TipoFascicolo.CIVILE, id_cliente=omonimo.id)
    originale = b"Documento della pratica attiva"
    documento = fascicoli.aggiungi_documento(attivo.id, "Documento.txt", TipoDocumento.ALTRO, originale)
    fascicoli.archivia(archiviato.id, crea_zip=False)

    with app.test_client() as client:
        _login(client, studio, admin)

        def chat(testo):
            response = client.post("/api/assistente/context", json={"question": testo})
            assert response.status_code == 200
            return response.get_json()

        domanda = "Scarica lo ZIP della cartella del cliente"
        ambigua = chat(f"{domanda} Marco Moscato")
        assert "Indica una sola scheda cliente" in ambigua["answer"]
        for suffisso, id_attesi in (("", {attivo.id}), (" inclusi i fascicoli archiviati", {attivo.id, archiviato.id})):
            risposta = chat(f"{domanda} ID {cliente.id}{suffisso}")
            scheda, = risposta["lex_unified_chat"]["renderer_blocks"]
            href = scheda["actions"][0]["href"]
            assert href == f"/clienti/{cliente.id}/esporta" + ("?archiviati=1" if suffisso else "")
            scaricata = client.get(href)
            assert scaricata.status_code == 200 and scaricata.mimetype == "application/zip"
            with ZipFile(BytesIO(scaricata.data)) as contenuto:
                anagrafica = json.loads(contenuto.read("anagrafica.json"))
                assert anagrafica["id"] == cliente.id
                indice = json.loads(contenuto.read("indice.json"))
                assert {riga["id"] for riga in indice["fascicoli"]} == id_attesi
                assert indice["inclusi_fascicoli_archiviati"] == bool(suffisso)
                riga_attiva = next(riga for riga in indice["fascicoli"] if riga["id"] == attivo.id)
                voce, = riga_attiva["documenti"]
                assert voce["id"] == documento.id and contenuto.read(voce["percorso"]) == originale


def test_lex_legge_e_sintetizza_docx_del_cliente_identificato(tmp_path, monkeypatch):
    from io import BytesIO

    from docx import Document
    from pct.clienti import GestioneClienti, TipoCliente
    from pct.fascicoli import GestioneFascicoli, TipoDocumento, TipoFascicolo
    from pct.tenant import GestioneTenant

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    db = StudioDB.get(paths["STUDIO_DB"])
    clienti = GestioneClienti(db_path=paths["CLIENTI_DB"], studio_db=db)
    cliente, = clienti.tutti()
    omonimo = clienti.nuovo(TipoCliente.PERSONA_FISICA, nome=cliente.nome, cognome=cliente.cognome)
    fascicoli = GestioneFascicoli(
        db_path=paths["FASCICOLI_DB"], documents_dir=paths["FASCICOLI_DOCS"], studio_db=db,
    )
    titolo = "Relazione.docx"
    contenuto = "Il cliente ha consegnato la documentazione richiesta per il fascicolo."
    for persona, testo in ((cliente, contenuto), (omonimo, "Documento riservato dell’omonimo.")):
        pratica = fascicoli.nuovo(f"Fascicolo {persona.id}", TipoFascicolo.CIVILE, id_cliente=persona.id)
        word = Document()
        word.add_paragraph(testo)
        memoria = BytesIO()
        word.save(memoria)
        fascicoli.aggiungi_documento(pratica.id, titolo, TipoDocumento.ALTRO, memoria.getvalue())

    with app.test_client() as client:
        _login(client, studio, admin)

        def chat(testo):
            risposta = client.post("/api/assistente/context", json={"question": testo})
            assert risposta.status_code == 200
            return risposta.get_json()

        domanda = f"Sintetizza il documento «{titolo}» del cliente"
        assert "Più schede cliente" in chat(f"{domanda} {cliente.nome_completo}")["answer"]
        assert "cartella cliente visibile" in chat(f"{domanda} Persona inesistente")["answer"]
        risposta = chat(f"{domanda} {cliente.codice_fiscale}")
        estratto, fonte = risposta["lex_unified_chat"]["renderer_blocks"]
        assert contenuto in estratto["text"] and "dell’omonimo" not in estratto["text"]
        assert fonte["items"][0]["href"].startswith("/fascicoli/")
        precisa = chat(f"{domanda} {cliente.codice_fiscale} da pagina 2 a pagina 2")
        assert "prima pagina richiesta non è disponibile" in precisa["answer"]
        testuale = chat(f"Leggi il documento «{titolo}» del cliente {cliente.codice_fiscale}")
        assert contenuto in testuale["lex_unified_chat"]["renderer_blocks"][0]["text"]
        anteprima = chat(f"Visualizza il documento «{titolo}» del cliente {cliente.codice_fiscale}")
        assert anteprima["query_type"] == "documento_cliente"
        assert anteprima["lex_unified_chat"]["renderer_blocks"] == [fonte]
        download = chat(f"Scarica il documento «{titolo}» del cliente {cliente.codice_fiscale}")
        [blocco] = download["lex_unified_chat"]["renderer_blocks"]
        [azione] = blocco["items"]
        assert azione["href"] == fonte["items"][0]["href"].removesuffix("/visualizza") + "/scarica"
        assert azione["kind"] == "download"
        originale = client.get(azione["href"])
        assert originale.status_code == 200 and originale.headers["Content-Disposition"].startswith("attachment;")
        assert Document(BytesIO(originale.data)).paragraphs[0].text == contenuto
        with monkeypatch.context() as visibilita:
            visibilita.setattr("web.services.clienti_visibilita.cliente_visibile", lambda _: False)
            assert client.get(azione["href"]).status_code == 404

        assert "senza pagina" in chat(f"Scarica il documento «{titolo}» del cliente {cliente.codice_fiscale} pagina 2")["answer"]

        assert "Più schede cliente" in chat(f"Apri il documento «{titolo}» del cliente {cliente.nome_completo}")["answer"]
        assert "cartella cliente visibile" in chat(f"Apri il documento «{titolo}» del cliente Persona inesistente")["answer"]


        originali = {}
        for numero in range(1, 10):
            pratica = fascicoli.nuovo(f"Fascicolo omonimi {numero}", TipoFascicolo.CIVILE, id_cliente=cliente.id)
            testo = f"Relazione controllata del fascicolo {numero}."
            word = Document()
            word.add_paragraph(testo)
            memoria = BytesIO()
            word.save(memoria)
            documento = fascicoli.aggiungi_documento(pratica.id, titolo, TipoDocumento.ALTRO, memoria.getvalue())
            originali[f"/fascicoli/{pratica.id}/documenti/{documento.id}/visualizza"] = (pratica.id, documento.id, testo)

        richiesta = f"{domanda} {cliente.codice_fiscale} da pagina 1 a pagina 1"
        prima = chat(richiesta)
        assert "Documenti corrispondenti 10. Pagina 1 di 2" in prima["answer"]
        azioni_prima = prima["lex_unified_chat"]["renderer_blocks"][0]["items"]
        avanti = azioni_prima[-1]["prompt"]
        assert avanti == richiesta + " corrispondenze pagina 2"
        seconda = chat(avanti)
        assert "Documenti corrispondenti 10. Pagina 2 di 2" in seconda["answer"]
        azioni_seconda = seconda["lex_unified_chat"]["renderer_blocks"][0]["items"]
        href_prima = {voce["href"] for voce in azioni_prima[:-1]}
        href_seconda = {voce["href"] for voce in azioni_seconda[:-1]}
        assert len(href_prima) == 8 and len(href_seconda) == 2 and not href_prima & href_seconda
        assert href_prima | href_seconda == set(originali) | {fonte["items"][0]["href"]}
        assert azioni_seconda[-1]["prompt"] == richiesta + " corrispondenze pagina 1"
        assert "disponibili in 2 pagine" in chat(richiesta + " corrispondenze pagina 3")["answer"]
        scelto = next(href for href in href_seconda if href in originali)
        fid, did, testo = originali[scelto]
        assert client.get(scelto).status_code == 200
        estratto = chat(f"Sintetizza il documento ID {did} nel fascicolo ID {fid}")["lex_unified_chat"]["renderer_blocks"][0]
        assert testo in estratto["text"]
