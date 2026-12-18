"""Migrazione React 2.413.0: contenuti e impostazioni del sito dello studio.

Servizi, professionisti, sedi e orari prenotabili, impostazioni del sito e
nuovo articolo passano dalla pagina React; pagine, prenotazioni e anteprima
portano al builder e ai contatti React che già li gestiscono.
"""

from __future__ import annotations

from tests.test_revisione_2410_sicurezza import _app as _app_sessione
from tests.test_topbar_operational_api import _login

HTML = {"Accept": "text/html"}
BASE = "/api/v1/ui/sito-studio/contenuti"


def _seleziona_studio(app, tmp_path, slug, nome):
    """Anche le conferme Lex usano il proprietario e i percorsi nativi."""
    from flask import g

    from pct.tenant import GestioneTenant

    registry = app.config.setdefault("TENANTS_REGISTRY", str(tmp_path / "tenants.json"))
    manager = GestioneTenant(registry)
    studio = manager.get(slug) or manager.crea(nome=nome, slug=slug, db_config={"mode": "SQLITE"})
    g.tenant = studio
    g.tenant_context_slug = studio.slug
    g.data_paths = manager.percorsi_dati(studio.slug, reconcile_aliases=False)


def test_pagine_del_sito_nella_shell_react():
    from web.blueprints import react_shell
    from web.bootstrap.react_route_gate import _excluded, _is_react_route, _sito_studio_react_allowed

    for percorso in (
        "/sito-studio/servizi",
        "/sito-studio/servizi/nuovo",
        "/sito-studio/professionisti/3/modifica",
        "/sito-studio/sedi/nuova",
        "/sito-studio/regole-agenda/2/modifica",
        "/sito-studio/impostazioni",
        "/sito-studio/articoli/nuovo",
    ):
        assert _sito_studio_react_allowed(percorso) and _is_react_route(percorso) and not _excluded(percorso), percorso
        assert react_shell._route_component_key(percorso) == "src/components/SitoStudioContenutiPage.tsx", percorso


def test_pagine_prenotazioni_e_anteprima_portano_a_builder_e_contatti(tmp_path):
    app = _app_sessione(tmp_path)
    with app.test_client() as client:
        _login(client)
        casi = {
            "/sito-studio/pagine/nuova": "/sito-studio/builder",
            "/sito-studio/pagine/7/modifica": "/sito-studio/builder?page_id=7",
            "/sito-studio/prenotazioni": "/sito-studio/contatti",
            "/sito-studio/preview": "/sito-studio/builder",
        }
        for origine, destinazione in casi.items():
            risposta = client.get(origine, headers=HTML)
            assert risposta.status_code == 302, origine
            assert risposta.headers["Location"].endswith(destinazione), (origine, risposta.headers["Location"])


def test_raccolte_del_sito_crea_modifica_elimina(tmp_path):
    app = _app_sessione(tmp_path)
    with app.test_client() as client:
        _login(client)
        servizi = client.get(f"{BASE}/servizi").get_json()
        assert servizi["ok"] is True and {c["key"] for c in servizi["collections"]} == {"servizi", "professionisti", "sedi", "regole-agenda"}
        assert client.post(f"{BASE}/servizi", json={"title": ""}).get_json()["errors"]["title"] == "Campo obbligatorio."
        creato = client.post(f"{BASE}/servizi", json={"title": "Diritto di famiglia", "short_description": "Separazioni", "is_visible": True}).get_json()
        assert creato["ok"] is True
        ident = creato["item"]["id"]
        # Un campo svuotato si svuota davvero (prima restava il valore precedente).
        client.post(f"{BASE}/servizi/{ident}", json={"title": "Diritto di famiglia", "short_description": "", "is_visible": False})
        voce = next(i for i in client.get(f"{BASE}/servizi").get_json()["items"] if i["id"] == ident)
        assert voce["values"]["short_description"] == "" and voce["visible"] is False
        assert client.post(f"{BASE}/servizi/{ident}/elimina", json={}).get_json()["ok"] is True
        assert client.post(f"{BASE}/servizi/{ident}/elimina", json={}).status_code == 404
        assert client.get(f"{BASE}/sconosciuta").status_code == 404
        assert client.post(f"{BASE}/professionisti", json={"full_name": "Avv. Rossi", "email": "non-valida"}).status_code == 400


def test_orari_prenotabili_controllati_e_sede_protetta(tmp_path):
    app = _app_sessione(tmp_path)
    with app.test_client() as client:
        _login(client)
        # Il sito nasce con la sede principale dello studio: gli orari si legano a una sede.
        assert client.get(f"{BASE}/regole-agenda").get_json()["needsOffice"] is False
        sede = client.post(f"{BASE}/sedi", json={"name": "Sede di Palmi", "city": "Palmi", "is_visible": True}).get_json()["item"]["id"]
        invertito = client.post(f"{BASE}/regole-agenda", json={"office_id": sede, "weekday": "0", "start_time": "13:00", "end_time": "09:00", "slot_minutes": "30", "max_requests_per_slot": "1"})
        assert invertito.status_code == 400 and "end_time" in invertito.get_json()["errors"]
        lunedi = client.post(f"{BASE}/regole-agenda", json={"office_id": sede, "weekday": "0", "start_time": "09:00", "end_time": "13:00", "slot_minutes": "30", "max_requests_per_slot": "1", "is_active": True})
        assert lunedi.get_json()["ok"] is True
        elenco = client.get(f"{BASE}/regole-agenda").get_json()
        assert any(item["title"] == "Lunedi 09:00-13:00 · Sede di Palmi" for item in elenco["items"])
        # Una sede con orari prenotabili non si elimina.
        assert client.post(f"{BASE}/sedi/{sede}/elimina", json={}).status_code == 409


def test_impostazioni_del_sito_e_cookie(tmp_path):
    app = _app_sessione(tmp_path)
    with app.test_client() as client:
        _login(client)
        impostazioni = client.get(f"{BASE}/impostazioni").get_json()
        assert impostazioni["ok"] is True and any(c["name"] == "primary_color" and c["kind"] == "color" for c in impostazioni["fields"])
        valori = dict(impostazioni["values"])
        valori.update(studio_nome="Studio Legale Prova", analytics_enabled=True, cookie_banner_enabled=False)
        rifiuto = client.post(f"{BASE}/impostazioni", json=valori)
        assert rifiuto.status_code == 400 and "Garante" in rifiuto.get_json()["errors"]["analytics_enabled"]
        valori.update(cookie_banner_enabled=True, primary_color="#123456")
        salvate = client.post(f"{BASE}/impostazioni", json=valori).get_json()
        assert salvate["ok"] is True and salvate["values"]["primary_color"] == "#123456"
        bozza = client.post(f"{BASE}/articoli/bozza", json={"title": "Le novità del processo civile"}).get_json()
        assert bozza["ok"] is True and bozza["redirect_href"].endswith("/modifica")


def test_lex_legge_richieste_sito_senza_bootstrap_e_solo_dello_studio_attivo(tmp_path):
    import json
    from types import SimpleNamespace
    from flask import Flask, g
    from lex.http_richieste_sito_studio import richieste_sito_studio_http_payload
    from web.services.studio_site_runtime import ensure_current_studio_site, studio_site_repository

    app = Flask(__name__)
    app.config.update(SECRET_KEY="test", MULTI_TENANT=True, SITE_STUDIO_DB=str(tmp_path / "sito.db"))
    domanda = "Mostra le richieste di contatto del sito dello studio"
    with app.test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda permesso: permesso == "admin.configura")
        assert "non consente" in json.dumps(richieste_sito_studio_http_payload(domanda))
        _seleziona_studio(app, tmp_path, "studio-a", "Studio A")
        assert "non ha ancora" in json.dumps(richieste_sito_studio_http_payload(domanda))
        repo = studio_site_repository()
        assert repo.get_site_by_tenant_slug("studio-a") is None
        sito_a = ensure_current_studio_site()
        _seleziona_studio(app, tmp_path, "studio-b", "Studio B")
        sito_b = ensure_current_studio_site()
        esterna = repo.create_contact_submission(sito_b["id"], {"full_name": "ESTERNA-RISERVATA"})
        _seleziona_studio(app, tmp_path, "studio-a", "Studio A")
        messaggio = "a" * 800 + " TESTO-INTEGRALE"
        locale = repo.create_contact_submission(sito_a["id"], {"full_name": "Contatto A", "message": messaggio})
        for i in range(20):
            repo.create_contact_submission(sito_a["id"], {"full_name": f"Contatto {i}"})
        elenco = json.dumps(richieste_sito_studio_http_payload(domanda))
        assert "Pagina successiva" in elenco and "ESTERNA-RISERVATA" not in elenco
        assert "Contatto A" in json.dumps(richieste_sito_studio_http_payload(domanda + " pagina 2"))
        dettaglio = json.dumps(richieste_sito_studio_http_payload(domanda + f" id {locale['id']}"))
        assert messaggio in dettaglio
        assert "Nessun record" in json.dumps(richieste_sito_studio_http_payload(domanda + f" id {esterna['id']}"))
        assert "Non risultano prenotazioni" in json.dumps(
            richieste_sito_studio_http_payload("Mostra le prenotazioni del sito dello studio")
        )
        prenotazione = repo.create_booking_request(sito_a["id"], {
            "customer_name": "Richiedente A", "notes": "NOTE-PRENOTAZIONE", "status": "approved",
        })
        dettaglio = json.dumps(richieste_sito_studio_http_payload(
            f"Mostra la prenotazione del sito dello studio id {prenotazione['id']}"
        ))
        assert "NOTE-PRENOTAZIONE" in dettaglio and "Approvata" in dettaglio
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda _: False)
        negato = json.dumps(richieste_sito_studio_http_payload(domanda))
        assert "non consente" in negato and "Contatto" not in negato


def test_lex_prenotazione_rifiuta_conferma_di_altro_utente_o_su_dati_cambiati(tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace
    from flask import Flask, g

    from pct.agenda import Agenda
    from lex.http_gestione_prenotazioni_sito import gestione_prenotazioni_sito_http_payload as gestione
    from web.services.studio_site_runtime import ensure_current_studio_site, studio_site_repository

    app = Flask(__name__)
    app.config.update(
        SECRET_KEY="test", MULTI_TENANT=True, SITE_STUDIO_DB=str(tmp_path / "sito.db"),
        FASCICOLI_DB=str(tmp_path / "fascicoli" / "fascicoli.json"),
    )
    with app.test_request_context():
        utente = SimpleNamespace(id="admin-1", ha_permesso=lambda permesso: permesso == "admin.configura")
        g.utente_corrente = utente
        _seleziona_studio(app, tmp_path, "studio-a", "Studio A")
        sito = ensure_current_studio_site()
        repo = studio_site_repository()
        prenotazione = repo.create_booking_request(sito["id"], {"customer_name": "Richiedente A"})
        ident = prenotazione["id"]
        payload = gestione(f"Rifiuta la prenotazione del sito dello studio id {ident}")
        comando = payload["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]["prompt"]
        assert repo.get_booking_request(sito["id"], ident)["status"] == "pending"
        g.utente_corrente = SimpleNamespace(id="admin-2", ha_permesso=utente.ha_permesso)
        assert "non è valida" in json.dumps(gestione(comando), ensure_ascii=False)
        g.utente_corrente = utente
        repo.update_booking_request(sito["id"], ident, notes="Richiesta modificata")
        assert "è cambiata" in json.dumps(gestione(comando), ensure_ascii=False)
        assert repo.get_booking_request(sito["id"], ident)["status"] == "pending"

        assert "La sede collegata" in gestione(f"Approva la prenotazione del sito dello studio id {ident}")["answer"]
        proposta = gestione(f"Rifiuta la prenotazione del sito dello studio id {ident}")
        conferma = proposta["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]["prompt"]
        assert gestione(conferma)["answer"] == "Prenotazione rifiutata."
        assert repo.get_booking_request(sito["id"], ident)["status"] == "rejected"
        assert "non è più disponibile" in gestione(conferma)["answer"]
        assert "non risulta una prenotazione in attesa" in gestione(f"Rifiuta la prenotazione del sito id {ident}")["answer"]

        agenda = Agenda(db_path=str(tmp_path / "agenda.json"))
        monkeypatch.setattr("web.services.studio_site_runtime.get_agenda", lambda: agenda)
        sede = repo.save_office(sito["id"], {"name": "Sede di collaudo", "city": "Palmi"})
        prenotazione = repo.create_booking_request(sito["id"], {
            "customer_name": "Richiedente B", "customer_email": "b@example.test", "office_id": sede["id"],
            "requested_date": "2027-01-20", "requested_time": "11:00",
        })
        proposta = gestione(f"Approva la prenotazione del sito dello studio id {prenotazione['id']}")
        conferma = proposta["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]["prompt"]
        assert agenda.tutti() == []
        g.utente_corrente.ha_permesso = lambda scope: scope in {"admin.configura", "agenda.leggi"}
        esito = gestione(conferma)
        assert "L’appuntamento è presente in agenda" in esito["answer"]
        appuntamento, = agenda.tutti()
        assert appuntamento.cliente == "Richiedente B" and "Palmi" in appuntamento.luogo
        registrata = repo.get_booking_request(sito["id"], prenotazione["id"])
        assert registrata["agenda_event_id"] == appuntamento.id and registrata["status"] == "approved"
        azioni = esito["lex_unified_chat"]["renderer_blocks"][0]["items"]
        assert {"label": "Apri appuntamento", "href": f"/agenda/{appuntamento.id}"} in azioni
        assert "non è più disponibile" in gestione(conferma)["answer"]
        assert len(agenda.tutti()) == 1


def test_lex_contenuti_sito_include_bozze_e_non_legge_altri_studi(tmp_path):
    import json
    from types import SimpleNamespace
    from flask import Flask, g
    from lex.http_contenuti_sito_studio import contenuti_sito_studio_http_payload as consulta
    from web.services.studio_site_runtime import ensure_current_studio_site, studio_site_repository

    app = Flask(__name__)
    app.config.update(SECRET_KEY="test", MULTI_TENANT=True, SITE_STUDIO_DB=str(tmp_path / "sito.db"))
    with app.test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda permesso: permesso == "admin.configura")
        _seleziona_studio(app, tmp_path, "studio-a", "Studio A")
        sito = ensure_current_studio_site()
        repo = studio_site_repository()
        pagina = repo.save_page(sito["id"], {
            "title": "Bozza locale", "status": "draft", "body_json": [{"text": "Testo riservato della bozza"}],
        })
        domanda = "Mostra la pagina del sito dello studio id "
        dettaglio = json.dumps(consulta(domanda + str(pagina["id"])))
        assert "Bozza locale" in dettaglio and "Testo riservato della bozza" in dettaglio

        _seleziona_studio(app, tmp_path, "studio-b", "Studio B")
        ensure_current_studio_site()
        dettaglio = json.dumps(consulta(domanda + str(pagina["id"])))
        assert "assente" in dettaglio and "Testo riservato della bozza" not in dettaglio
        _seleziona_studio(app, tmp_path, "studio-a", "Studio A")
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda _: False)
        dettaglio = json.dumps(consulta(domanda + str(pagina["id"])))
        assert "non consente" in dettaglio and "Testo riservato della bozza" not in dettaglio


def test_lex_modifica_contenuti_chiede_conferma_e_controlla_la_revisione(tmp_path):
    import json
    from types import SimpleNamespace
    from flask import Flask, g
    from lex.http_modifica_contenuti_sito import modifica_contenuti_sito_http_payload as modifica
    from web.blueprints.studio_site_builder import studio_site_builder
    from web.blueprints.studio_site_public import studio_site_public
    from web.services.studio_site_runtime import ensure_current_studio_site, studio_site_repository

    app = Flask(__name__)
    app.register_blueprint(studio_site_builder)
    app.register_blueprint(studio_site_public)
    app.config.update(
        SECRET_KEY="test", MULTI_TENANT=True, SITE_STUDIO_DB=str(tmp_path / "sito.db"),
        FASCICOLI_DB=str(tmp_path / "fascicoli" / "fascicoli.json"),
    )
    with app.test_request_context():
        g.utente_corrente = SimpleNamespace(id="admin", ha_permesso=lambda permesso: permesso == "admin.configura")
        _seleziona_studio(app, tmp_path, "studio-a", "Studio A")
        sito = ensure_current_studio_site()
        repo = studio_site_repository()
        voce = repo.save_service(sito["id"], {"title": "Originale", "long_description": "Testo da mantenere"})
        base = f"Modifica il servizio del sito dello studio id {voce['id']} "
        proposta = modifica(base + '{"title": "Titolo da Lex"}')
        conferma = proposta["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]["prompt"]
        assert repo.get_service(sito["id"], voce["id"])["title"] == "Originale"
        g.utente_corrente.id = "altro-amministratore"
        assert modifica(conferma)["answer"] == "La conferma non è valida per la sessione attiva."
        assert repo.get_service(sito["id"], voce["id"])["title"] == "Originale"
        g.utente_corrente.id = "admin"
        repo.save_service(sito["id"], {"title": "Titolo dal gestionale"}, service_id=voce["id"])
        assert "I dati sono cambiati" in json.dumps(modifica(conferma))
        assert repo.get_service(sito["id"], voce["id"])["title"] == "Titolo dal gestionale"
        assert "Campi non previsti" in json.dumps(modifica(base + '{"id": "altra-voce"}'))
        domanda = f"Elimina il servizio del sito dello studio id {voce['id']}"
        proposta = modifica(domanda)
        azione = proposta["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]
        assert azione["kind"] == "mutation" and azione["requires_confirmation"]
        conferma = azione["prompt"]
        assert repo.get_service(sito["id"], voce["id"]) is not None
        assert "Servizio eliminato" in json.dumps(modifica(conferma))
        assert repo.get_service(sito["id"], voce["id"]) is None
        assert "non è più disponibile" in json.dumps(modifica(conferma), ensure_ascii=False)

        articolo = repo.save_article(sito["id"], {
            "title": "Bozza", "status": "draft", "seo_title": "Titolo SEO",
        })
        domanda_articolo = f"Modifica l’articolo del sito dello studio id {articolo['id']}"
        assert "Stato articolo non ammesso" in json.dumps(modifica(domanda_articolo + ' {"status":"ignoto"}'))
        proposta = modifica(domanda_articolo + ' {"status":"published","body_json":[{"type":"text","text":"Contenuto"}]}')
        conferma = proposta["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]["prompt"]
        assert repo.get_article(sito["id"], articolo["id"])["status"] == "draft"
        assert "Articolo aggiornato" in json.dumps(modifica(conferma))
        pubblicato = repo.get_article(sito["id"], articolo["id"])
        assert pubblicato["status"] == "published"
        assert pubblicato["body_json"][0]["text"] == "Contenuto"
        assert pubblicato["seo_title"] == "Titolo SEO"

        principale = next(pagina for pagina in repo.list_pages(sito["id"]) if pagina["is_home"])
        domanda = f"Elimina la pagina del sito dello studio id {principale['id']}"
        assert "La pagina principale non può essere eliminata" in json.dumps(modifica(domanda), ensure_ascii=False)
        assert repo.get_page(sito["id"], principale["id"]) is not None

        def conferma_pagina(domanda):
            blocco = modifica(domanda)["lex_unified_chat"]["renderer_blocks"][-1]
            return blocco["items"][0]["prompt"]

        titolo = "Pagina Lex di collaudo"
        prima = {pagina["id"] for pagina in repo.list_pages(sito["id"])}
        base = "Crea una pagina del sito dello studio"
        assert "Indica il titolo" in modifica(base)["answer"]
        comando = conferma_pagina(base + " " + json.dumps({"title": titolo, "showInMenu": False}))
        assert {pagina["id"] for pagina in repo.list_pages(sito["id"])} == prima
        confermata = modifica(comando)
        assert "/sito-studio/builder?page_id=" in json.dumps(confermata), confermata["answer"]
        [pagina] = [p for p in repo.list_pages(sito["id"]) if p["id"] not in prima]
        assert pagina["title"] == titolo
        riferimento = f"la pagina del sito dello studio id {pagina['id']}"
        assert "lista di oggetti" in modifica("Salva " + riferimento + ' {"blocks":"invalido"}')["answer"]
        blocchi = {"blocks": [{"type": "rich_text", "title": "Informazioni", "text": "Testo di prova Lex"}]}
        salva = conferma_pagina("Salva " + riferimento + " " + json.dumps(blocchi))
        assert not repo.get_page(sito["id"], pagina["id"])["body_json"]
        assert "/sito-studio/builder?page_id=" in json.dumps(modifica(salva))
        salvata = repo.get_page(sito["id"], pagina["id"])
        assert salvata["status"] == "draft" and salvata["body_json"][0]["text"] == "Testo di prova Lex"
        assert repo.get_page(sito["id"], pagina["id"]) is not None
        duplica = conferma_pagina("Duplica " + riferimento)
        _seleziona_studio(app, tmp_path, "studio-b", "Studio B")
        secondo_sito = ensure_current_studio_site()
        # Le conferme sono conservate nella root dello studio: l'altro non le trova.
        assert modifica(duplica)["answer"] == "La conferma non è più disponibile."
        assert repo.get_page(secondo_sito["id"], pagina["id"]) is None
        _seleziona_studio(app, tmp_path, "studio-a", "Studio A")
        pagine_prima = {p["id"] for p in repo.list_pages(sito["id"])}
        assert "duplicata" in modifica(duplica)["answer"].lower()
        assert "non è più disponibile" in modifica(duplica)["answer"]
        [copia] = [p for p in repo.list_pages(sito["id"]) if p["id"] not in pagine_prima]
        assert copia["title"] == f"Copia di {titolo}"
        assert copia["status"] == "draft" and copia["body_json"] == salvata["body_json"]

        from web.services.studio_site_assets import builder_asset_file, create_generated_svg_asset

        immagine = create_generated_svg_asset(sito, title="Sede di collaudo", alt_text="Ingresso dello studio")
        file_immagine = builder_asset_file(sito, immagine)
        assert file_immagine.is_file()
        collega = f"Collega immagine ID {immagine['id']} al blocco 1 della pagina ID {copia['id']}"
        assert "contiene 1 blocchi" in modifica(collega.replace("blocco 1", "blocco 2"))["answer"]
        collega_senza_file = conferma_pagina(collega)
        contenuto_immagine = file_immagine.read_bytes()
        file_immagine.unlink()
        assert "file dell’immagine non è più disponibile" in modifica(collega_senza_file)["answer"]
        file_immagine.write_bytes(contenuto_immagine + b"\n")
        assert "file dell’immagine è cambiato" in modifica(collega_senza_file)["answer"]
        assert not repo.get_page(sito["id"], copia["id"])["body_json"][0].get("image_url")
        file_immagine.write_bytes(contenuto_immagine)
        assert "Immagine collegata" in modifica(conferma_pagina(collega))["answer"]
        [blocco_copia] = repo.get_page(sito["id"], copia["id"])["body_json"]
        assert blocco_copia["image_alt"] == "Ingresso dello studio"
        assert blocco_copia["image_url"].endswith(file_immagine.name)
        assert blocco_copia["text"] == salvata["body_json"][0]["text"]

        destinazione = f"la pagina del sito dello studio id {copia['id']}"
        modifica_titolo = conferma_pagina("Modifica " + destinazione + ' {"title":"Copia per il pubblico"}')
        assert modifica(modifica_titolo)["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]["href"].endswith(str(copia["id"]))
        pubblica = conferma_pagina("Pubblica " + destinazione)
        assert repo.get_page(sito["id"], copia["id"])["status"] == "draft"
        assert "Modifiche pubblicate" in modifica(pubblica)["answer"]
        pubblicata = repo.get_page(sito["id"], copia["id"])
        assert pubblicata["title"] == "Copia per il pubblico" and pubblicata["status"] == "published"
        assert pubblicata["body_json"] == [blocco_copia]
        altra_immagine = create_generated_svg_asset(sito, title="Immagine da rimuovere", alt_text="Segnaposto di collaudo")
        altro_file = builder_asset_file(sito, altra_immagine)
        assert altro_file.is_file()
        rimuovi = conferma_pagina(f"Elimina l’immagine del sito dello studio ID {altra_immagine['id']}")
        assert altro_file.is_file() and repo.get_asset(sito["id"], altra_immagine["id"])
        assert "Immagine rimossa" in modifica(rimuovi)["answer"]
        assert not altro_file.exists() and not repo.get_asset(sito["id"], altra_immagine["id"])
        assert file_immagine.is_file() and repo.get_asset(sito["id"], immagine["id"])
        assert repo.get_page(sito["id"], pagina["id"])["status"] == "draft"

        elimina = conferma_pagina("Elimina " + riferimento)
        assert repo.get_page(sito["id"], pagina["id"]) is not None
        assert "/sito-studio/builder" in json.dumps(modifica(elimina))
        assert repo.get_page(sito["id"], pagina["id"]) is None
        impostazioni = 'Modifica le impostazioni del sito dello studio {"site_description":"Descrizione sintetica Lex"}'
        modifica_impostazioni = conferma_pagina(impostazioni)
        g.utente_corrente.ha_permesso = lambda _: False
        assert "non consente di modificare" in modifica(modifica_impostazioni)["answer"]
        g.utente_corrente.ha_permesso = lambda permesso: permesso == "admin.configura"
        assert repo.get_site_by_id(sito["id"]).get("site_description") != "Descrizione sintetica Lex"
        modifica(modifica_impostazioni)
        impostate = repo.get_site_by_id(sito["id"])
        assert impostate["site_description"] == "Descrizione sintetica Lex"
        assert impostate["public_slug"] == sito["public_slug"]


        prima_articoli = {a["id"] for a in repo.list_articles(sito["id"])}
        bozza = "Crea una bozza articolo del sito dello studio"
        assert "Campi disponibili" in json.dumps(modifica(bozza))
        assert "oggetto JSON valido" in modifica(bozza + ' {"title":}')["answer"]
        assert "Indica almeno un campo" in modifica(bozza + " {}")["answer"]
        assert "titolo da 1 a 200" in modifica(bozza + ' {"author_name":"Avv. Collaudo"}')["answer"]
        conferma_bozza = conferma_pagina(bozza + ' {"title":"Bozza da Lex","author_name":"Avv. Collaudo"}')
        assert {a["id"] for a in repo.list_articles(sito["id"])} == prima_articoli
        modifica(conferma_bozza)
        [creata] = [a for a in repo.list_articles(sito["id"]) if a["id"] not in prima_articoli]
        assert creata["title"] == "Bozza da Lex" and creata["status"] == "draft"
        assert creata["author_name"] == "Avv. Collaudo"

        assert "Per modificare una voce indica l’ID" in modifica("Modifica il servizio del sito dello studio")["answer"]
        assert "Controlla i campi" in modifica('Crea un servizio del sito dello studio {"title":""}')["answer"]
        assert "lista di blocchi" in modifica(domanda_articolo + ' {"body_json":[1]}')["answer"]
        assert "testo, numerico o booleano" in modifica(domanda_articolo + ' {"title":null}')["answer"]


def test_lex_revisioni_sito_legge_la_fotografia_storica_e_rispetta_lo_studio(tmp_path):
    import json
    from types import SimpleNamespace
    from flask import Flask, g

    from lex.http_revisioni_sito_studio import revisioni_sito_studio_http_payload as leggi
    from web.services.studio_site_runtime import ensure_current_studio_site, studio_site_repository

    app = Flask(__name__)
    app.config.update(SECRET_KEY="test", MULTI_TENANT=True, SITE_STUDIO_DB=str(tmp_path / "sito.db"))
    with app.test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda permesso: permesso == "admin.configura")
        _seleziona_studio(app, tmp_path, "studio-a", "Studio A")
        site_id = ensure_current_studio_site()["id"]
        repo = studio_site_repository()
        pagina = repo.save_page(site_id, {"title": "Pagina storica", "body_json": [{"text": "Testo storico"}]})
        revisione = repo.save_design_revision(site_id, label="Prima modifica", snapshot=repo.snapshot_site_design(site_id))
        repo.save_page(site_id, {"body_json": [{"text": "Testo attuale"}]}, page_id=pagina["id"])
        for i in range(12):
            repo.save_design_revision(site_id, label=f"Successiva {i}", snapshot={})
        assert "Pagina successiva" in json.dumps(leggi("Mostra le revisioni del sito dello studio"))
        assert "Prima modifica" in json.dumps(leggi("Mostra le revisioni del sito dello studio pagina 2"))
        versione = f"Mostra la revisione del sito dello studio id {revisione['id']}"
        storia = leggi(versione)["lex_unified_chat"]["renderer_blocks"]
        design = next(voce for voce in storia if voce.get("title") == "Design salvato")
        assert any(campo["label"] == "Pagine conservate" for campo in design["fields"])
        pagina_storica = next(voce for voce in storia if voce.get("title") == "Pagina storica")
        domanda = pagina_storica["actions"][0]["prompt"]
        assert domanda == versione + f" pagina id {pagina['id']}"
        assert "La pagina non è presente" in leggi(versione + " pagina id 99999")["answer"]
        dettaglio = json.dumps(leggi(domanda))
        assert "Testo storico" in dettaglio and "Testo attuale" not in dettaglio
        _seleziona_studio(app, tmp_path, "studio-b", "Studio B")
        ensure_current_studio_site()
        dettaglio = json.dumps(leggi(domanda))
        assert "non è disponibile" in json.dumps(leggi(domanda), ensure_ascii=False)
        assert "Testo storico" not in dettaglio

        from lex.http_ripristina_revisione_sito import ripristina_revisione_sito_http_payload as ripristina
        g.utente_corrente.id = "admin-a"
        comando = f"Ripristina la revisione del sito dello studio id {revisione['id']}"
        assert "non è disponibile" in json.dumps(ripristina(comando), ensure_ascii=False)
        _seleziona_studio(app, tmp_path, "studio-a", "Studio A")
        proposta = ripristina(comando)
        conferma = proposta["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]["prompt"]
        assert repo.get_page(site_id, pagina["id"])["body_json"][0]["text"] == "Testo attuale"
        repo.save_page(site_id, {"body_json": [{"text": "Modifica successiva"}]}, page_id=pagina["id"])
        assert "stato del sito è cambiato" in json.dumps(ripristina(conferma), ensure_ascii=False)
        assert repo.get_page(site_id, pagina["id"])["body_json"][0]["text"] == "Modifica successiva"

        vuota = repo.save_design_revision(site_id, label="Revisione vuota", snapshot={})
        assert "non contiene impostazioni o pagine" in ripristina(
            f"Ripristina la revisione del sito dello studio id {vuota['id']}",
        )["answer"]
        proposta = ripristina(comando)
        conferma = proposta["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]["prompt"]
        g.utente_corrente.id = "altro-operatore"
        assert "non è valida per la sessione" in ripristina(conferma)["answer"]
        g.utente_corrente.id = "admin-a"
        g.utente_corrente.ha_permesso = lambda _: False
        assert "non consente di ripristinare" in ripristina(conferma)["answer"]
        g.utente_corrente.ha_permesso = lambda permesso: permesso == "admin.configura"
        assert proposta["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]["requires_confirmation"]
        completa = ripristina(conferma)
        assert f"Revisione ID {revisione['id']} ripristinata" in completa["answer"]
        assert repo.get_page(site_id, pagina["id"])["body_json"][0]["text"] == "Testo storico"
        azione = completa["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]
        copia = leggi(azione["prompt"] + f" pagina id {pagina['id']}")
        assert "Modifica successiva" in json.dumps(copia, ensure_ascii=False)
        assert "non è più disponibile" in ripristina(conferma)["answer"]


def test_lex_controlli_sito_mostra_gli_errori_nativi_e_rispetta_i_permessi(tmp_path):
    import json
    from types import SimpleNamespace
    from flask import Flask, g

    from lex.http_controlli_sito_studio import controlli_sito_studio_http_payload as controlla
    from web.services.studio_site_runtime import ensure_current_studio_site, studio_site_repository

    app = Flask(__name__)
    app.config.update(SECRET_KEY="test", MULTI_TENANT=True, SITE_STUDIO_DB=str(tmp_path / "sito.db"))
    with app.test_request_context():
        _seleziona_studio(app, tmp_path, "studio-a", "Studio A")
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda permesso: permesso == "admin.configura")
        repo = studio_site_repository()
        assert "non ha ancora un sito configurato" in controlla("Controlla il sito dello studio")["answer"]
        assert repo.get_site_by_tenant_slug("studio-a") is None
        sito = ensure_current_studio_site()
        repo.save_site(sito["id"], {"analytics_enabled": True, "cookie_banner_enabled": False})
        repo.save_page(sito["id"], {"title": "Pagina di prova", "body_json": [{"type": "hero", "image_url": "/foto.png"}]})
        assert "immagine senza testo alternativo" in json.dumps(controlla("Controlla il sito dello studio"))
        domanda = "Mostra i controlli privacy del sito dello studio"
        risultato = json.dumps(controlla(domanda))
        assert "Analytics attivo senza banner cookie/consenso" in risultato
        assert "immagine senza testo alternativo" not in risultato
        assert "disponibili in 1 pagine" in controlla(domanda + " pagina 2")["answer"]
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda _: False)
        negato = json.dumps(controlla(domanda))
        assert "non consente" in negato and "Analytics" not in negato


def test_lex_tema_sito_rifiuta_codici_inesistenti_e_proposte_superate(tmp_path):
    import json
    from types import SimpleNamespace
    from flask import Flask, g
    from lex.http_tema_sito_studio import tema_sito_studio_http_payload as tema
    from pct.studio_site_theme import list_theme_templates
    from web.services.studio_site_runtime import ensure_current_studio_site, studio_site_repository

    from web.blueprints.studio_site_builder import studio_site_builder
    from web.blueprints.studio_site_public import studio_site_public

    app = Flask(__name__)
    app.register_blueprint(studio_site_builder)
    app.register_blueprint(studio_site_public)
    app.config.update(
        SECRET_KEY="test", MULTI_TENANT=True, SITE_STUDIO_DB=str(tmp_path / "sito.db"),
        FASCICOLI_DB=str(tmp_path / "fascicoli" / "fascicoli.json"),
    )
    with app.test_request_context():
        _seleziona_studio(app, tmp_path, "studio-a", "Studio A")
        g.utente_corrente = SimpleNamespace(id="admin", ha_permesso=lambda permesso: permesso == "admin.configura")
        sito = ensure_current_studio_site()
        repo = studio_site_repository()
        base = "Applica il tema del sito dello studio codice "
        assert "non corrisponde" in json.dumps(tema(base + "codice-inesistente"))
        modello = next(modello for modello in list_theme_templates() if modello["code"] != sito["theme_template"])
        proposta = tema(base + modello["code"])
        comando = proposta["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]["prompt"]
        repo.save_site(sito["id"], {"hero_claim": "Modifica successiva"})
        assert "cambiato" in json.dumps(tema(comando))
        assert repo.get_site_by_id(sito["id"])["theme_template"] == sito["theme_template"]

        assert "formato #rrggbb" in json.dumps(tema('Modifica il design del sito dello studio {"primary":"rosso"}'))
        assert "parametro grafico previsto" in json.dumps(tema(
            'Modifica il design del sito dello studio {"analytics_enabled":"sì"}'
        ))
        proposta = tema('Modifica il design del sito dello studio {"font_size_base":"19px"}')
        comando = proposta["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]["prompt"]
        assert repo.get_site_by_id(sito["id"])["typography_json"].get("font_size_base") != "19px"
        assert "Parametri grafici salvati" in json.dumps(tema(comando))
        assert repo.get_site_by_id(sito["id"])["typography_json"]["font_size_base"] == "19px"

        proposta = tema("Genera il sito dello studio in stile istituzionale")
        comando = proposta["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]["prompt"]
        repo.save_page(sito["id"], {"title": "Pagina aggiunta dopo la proposta", "status": "draft"})
        assert "Le pagine o il design sono cambiati" in json.dumps(tema(comando))

        attivo = tema("Mostra il tema del sito dello studio")["lex_unified_chat"]["renderer_blocks"][0]
        assert {"label": "Codice", "value": sito["theme_template"]} in attivo["fields"]
        proposta = tema(base + modello["code"])
        applica = proposta["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]["prompt"]
        assert "applicato" in tema(applica)["answer"]
        assert repo.get_site_by_id(sito["id"])["theme_template"] == modello["code"]
        assert "non è più disponibile" in tema(applica)["answer"]

        prima = {pagina["id"] for pagina in repo.list_pages(sito["id"])}
        proposta = tema("Genera il sito dello studio in stile istituzionale")
        genera = proposta["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]["prompt"]
        assert {pagina["id"] for pagina in repo.list_pages(sito["id"])} == prima
        assert "Generazione del sito completata" in tema(genera)["answer"]
        nuove = [pagina for pagina in repo.list_pages(sito["id"]) if pagina["id"] not in prima]
        assert nuove and all(pagina["status"] == "draft" for pagina in nuove)


def test_lex_redazione_sito_legge_solo_le_lavorazioni_dello_studio_attivo(tmp_path):
    import json
    from types import SimpleNamespace
    from flask import Flask, g
    from lex.http_redazione_sito_studio import redazione_sito_studio_http_payload as leggi
    from web.services.studio_site_runtime import ensure_current_studio_site, studio_site_repository

    app = Flask(__name__)
    app.config.update(SECRET_KEY="test", MULTI_TENANT=True, SITE_STUDIO_DB=str(tmp_path / "sito.db"))
    with app.test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda permesso: permesso == "admin.configura")
        _seleziona_studio(app, tmp_path, "studio-a", "Studio A")
        sito = ensure_current_studio_site()
        repo = studio_site_repository()
        lavoro = repo.create_ai_article_job(sito["id"], {
            "topic": "Argomento storico", "result_json": {"body_json": [{"text": "Testo riservato"}]},
            "risk_checklist_json": [{"severity": "warning", "message": "Fonte da verificare"}],
        })
        domanda = f"Mostra la lavorazione redazionale del sito dello studio id {lavoro['id']}"
        dettaglio = json.dumps(leggi(domanda))
        assert "Testo riservato" in dettaglio and "Fonte da verificare" in dettaglio
        for i in range(12):
            repo.create_ai_article_job(sito["id"], {"topic": f"Successiva {i}"})
        elenco = "Mostra le lavorazioni redazionali del sito dello studio"
        assert "Pagina successiva" in json.dumps(leggi(elenco))
        assert "Argomento storico" in json.dumps(leggi(elenco + " pagina 2"))
        _seleziona_studio(app, tmp_path, "studio-b", "Studio B")
        ensure_current_studio_site()
        assert "non è disponibile" in json.dumps(leggi(domanda), ensure_ascii=False)
        assert "Testo riservato" not in json.dumps(leggi(domanda))

        from web.services.studio_site_ai_runtime import create_article_draft_from_job

        _seleziona_studio(app, tmp_path, "studio-a", "Studio A")
        g.utente_corrente.id = "admin-a"
        lavoro = repo.update_ai_article_job(sito["id"], lavoro["id"], {
            "result_json": {"title": "Articolo", "body_json": [{"text": "Testo riservato"}]},
        })
        domanda = f"Crea una bozza dalla lavorazione redazionale del sito dello studio id {lavoro['id']}"
        proposta = leggi(domanda)
        comando = proposta["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]["prompt"]
        articolo = create_article_draft_from_job(lavoro["id"])
        assert "La lavorazione" in json.dumps(leggi(comando))
        assert create_article_draft_from_job(lavoro["id"])["id"] == articolo["id"]
        assert sum(voce["title"] == "Articolo" for voce in repo.list_articles(sito["id"])) == 1


def test_lex_esegue_gli_esempi_del_menu_sito_studio(tmp_path):
    from types import SimpleNamespace

    from flask import Flask, g

    from lex.orchestrator_http import _harness_http_payload
    from web.services.studio_site_runtime import ensure_current_studio_site

    app = Flask(__name__)
    app.config.update(SECRET_KEY="test", MULTI_TENANT=True, SITE_STUDIO_DB=str(tmp_path / "sito.db"))
    domande = {
        "Mostra i contenuti del sito dello studio": "contenuti_sito_studio",
        "Mostra gli articoli del sito dello studio": "contenuti_sito_studio",
        "Mostra le impostazioni del sito dello studio": "contenuti_sito_studio",
        "Mostra le pagine del sito dello studio": "contenuti_sito_studio",
        "Mostra i controlli accessibilità del sito dello studio": "controlli_sito_studio",
        "Mostra le revisioni del sito dello studio": "revisioni_sito_studio",
        "Mostra i modelli grafici del sito dello studio": "tema_sito_studio",
        "Mostra le lavorazioni redazionali del sito dello studio": "redazione_sito_studio",
        "Mostra le richieste arrivate dal sito dello studio": "richieste_sito_studio",
        "Mostra la richiesta di contatto dal sito dello studio ID 1": "richieste_sito_studio",
        "Mostra le prenotazioni del sito dello studio": "richieste_sito_studio",
    }
    with app.test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda permesso: permesso == "admin.configura")
        _seleziona_studio(app, tmp_path, "studio-menu", "Studio Menu")
        ensure_current_studio_site()
        for domanda, tipo in domande.items():
            esito = _harness_http_payload(domanda, attachments=[], data={})
            assert esito["query_type"] == tipo, domanda
            assert "non consente" not in esito["answer"], domanda
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda _: False)
        for domanda in domande:
            esito = _harness_http_payload(domanda, attachments=[], data={})
            assert "non consente" in esito["answer"], domanda


def test_lex_crea_e_collega_la_bozza_redazionale_in_una_transazione(tmp_path):
    import sqlite3
    from types import SimpleNamespace

    from flask import Flask, g

    from lex.orchestrator_http import _harness_http_payload
    from web.services.studio_site_runtime import ensure_current_studio_site, studio_site_repository

    db = tmp_path / "sito.db"
    app = Flask(__name__)
    app.config.update(SECRET_KEY="test", MULTI_TENANT=True, SITE_STUDIO_DB=str(db))
    with app.test_request_context():
        g.utente_corrente = SimpleNamespace(id="admin", ha_permesso=lambda permesso: permesso == "admin.configura")
        _seleziona_studio(app, tmp_path, "studio-menu", "Studio Menu")
        sito = ensure_current_studio_site()
        repo = studio_site_repository()
        articoli_precedenti = {riga["id"] for riga in repo.list_articles(sito["id"])}
        lavoro = repo.create_ai_article_job(sito["id"], {
            "topic": "Bozza di collaudo", "result_json": {
                "title": "Bozza di collaudo", "body_json": [{"text": "Testo della lavorazione"}],
            },
        })

        def chiedi(domanda):
            return _harness_http_payload(domanda, attachments=[], data={})

        proposta = chiedi(f"Crea una bozza articolo dalla lavorazione redazionale del sito dello studio ID {lavoro['id']}")
        conferma = proposta["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]["prompt"]
        assert {riga["id"] for riga in repo.list_articles(sito["id"])} == articoli_precedenti
        with sqlite3.connect(db) as conn:
            conn.execute(
                """CREATE TRIGGER collaudo_collegamento BEFORE UPDATE OF article_id ON site_ai_article_job
                   BEGIN SELECT RAISE(ABORT, 'errore simulato'); END"""
            )

        assert "Articolo creato in bozza" not in chiedi(conferma)["answer"]
        assert {riga["id"] for riga in repo.list_articles(sito["id"])} == articoli_precedenti
        assert not repo.get_ai_article_job(sito["id"], lavoro["id"])["article_id"]
        with sqlite3.connect(db) as conn:
            conn.execute("DROP TRIGGER collaudo_collegamento")

        esito = chiedi(conferma)
        assert "Articolo creato in bozza" in esito["answer"]
        [articolo] = [riga for riga in repo.list_articles(sito["id"]) if riga["id"] not in articoli_precedenti]
        assert articolo["status"] == "draft" and articolo["title"] == "Bozza di collaudo"
        assert repo.get_ai_article_job(sito["id"], lavoro["id"])["article_id"] == articolo["id"]
        assert esito["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]["href"] == (
            f"/sito-studio/articoli/{articolo['id']}/modifica"
        )
        assert "non è più disponibile" in chiedi(conferma)["answer"]


def test_lex_genera_e_rilegge_lavorazione_redazionale_con_note_interne(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from flask import Flask, g

    from lex.orchestrator_http import _harness_http_payload
    from web.services.studio_site_runtime import studio_site_repository

    monkeypatch.setenv("IUSENTRA_AI_ARTICLE_ENABLED", "1")
    app = Flask(__name__)
    app.config.update(SECRET_KEY="test", MULTI_TENANT=True, SITE_STUDIO_DB=str(tmp_path / "sito.db"))
    with app.test_request_context():
        g.utente_corrente = SimpleNamespace(id="admin", ha_permesso=lambda permesso: permesso == "admin.configura")
        _seleziona_studio(app, tmp_path, "studio-redazione", "Studio Redazione")
        repo = studio_site_repository()

        def chiedi(domanda):
            return _harness_http_payload(domanda, attachments=[], data={})

        proposta = chiedi(
            'Avvia una lavorazione redazionale del sito dello studio su “Come preparare il primo incontro” '
            '{"pubblico_destinatario":"Famiglie","tono":"istituzionale","note_interne":"Nota di collaudo privata"}'
        )
        blocchi = proposta["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "Note interne", "value": "Nota di collaudo privata"} in blocchi[0]["fields"]
        conferma = blocchi[-1]["items"][0]["prompt"]
        assert repo.get_site_by_tenant_slug("studio-redazione") is None
        _seleziona_studio(app, tmp_path, "altro-studio", "Altro Studio")
        assert chiedi(conferma)["answer"] == "La conferma non è più disponibile."
        assert repo.get_site_by_tenant_slug("altro-studio") is None
        _seleziona_studio(app, tmp_path, "studio-redazione", "Studio Redazione")
        g.utente_corrente.id = "altro-amministratore"
        assert chiedi(conferma)["answer"] == "La conferma non è valida per la sessione attiva."
        assert repo.get_site_by_tenant_slug("studio-redazione") is None
        g.utente_corrente.id = "admin"
        esito = chiedi(conferma)
        sito = repo.get_site_by_tenant_slug("studio-redazione")
        [lavorazione] = repo.list_ai_article_jobs(sito["id"])
        assert lavorazione["payload_json"]["pubblico_destinatario"] == "Famiglie"
        assert lavorazione["payload_json"]["note_interne"] == "Nota di collaudo privata"
        assert "Nota di collaudo privata" not in str(lavorazione["result_json"])
        dettaglio = esito["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]["prompt"]
        scheda = chiedi(dettaglio)["lex_unified_chat"]["renderer_blocks"][0]
        assert {"label": "Note interne", "value": "Nota di collaudo privata"} in scheda["fields"]
        assert {"label": "Destinatari", "value": "Famiglie"} in scheda["fields"]
        assert "non è più disponibile" in chiedi(conferma)["answer"]
        comando_bozza = next(
            voce["prompt"]
            for voce in chiedi(dettaglio)["lex_unified_chat"]["renderer_blocks"][-1]["items"]
            if voce["label"] == "Prepara creazione bozza"
        )
        conferma_bozza = chiedi(comando_bozza)["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]["prompt"]
        assert "Articolo creato in bozza" in chiedi(conferma_bozza)["answer"]
        azioni = chiedi(dettaglio)["lex_unified_chat"]["renderer_blocks"][-1]["items"]
        assert {"Apri articolo collegato", "Prepara copertina articolo", "Prepara pubblicazione articolo"} <= {
            voce["label"] for voce in azioni
        }
        assert "già associata" in chiedi(comando_bozza)["answer"]

        comando = 'Avvia una lavorazione redazionale del sito dello studio su "Argomento"'
        assert "oggetto JSON valido" in chiedi(comando + ' {invalido}')["answer"]
        assert "parametri previsti" in chiedi(comando + ' {"parametro_sconosciuto":"valore"}')["answer"]
        assert "valori di testo" in chiedi(comando + ' {"tono":42}')["answer"]
        assert len(repo.list_ai_article_jobs(sito["id"])) == 1


def test_lex_carica_nella_libreria_sito_solo_l_immagine_originale_confermata(tmp_path):
    import base64
    import io
    import json
    from hashlib import sha256

    from flask import g
    from PIL import Image

    from tests.test_lex_assistente_context_real_requests import _login, _seed_studio_con_moscato
    from web.services.studio_site_runtime import ensure_current_studio_site

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    app.config.update(SITE_STUDIO_DB=str(tmp_path / "sito-collaudo.db"), SITE_STUDIO_ASSETS_DIR=str(tmp_path / "immagini-collaudo"))
    with app.test_request_context():
        g.tenant = studio
        g.utente_corrente = admin
        ensure_current_studio_site()

    buffer = io.BytesIO()
    Image.new("RGB", (24, 24), color=(60, 120, 180)).save(buffer, format="PNG")
    originale = buffer.getvalue()
    allegato = {"id": "a" * 32, "name": "collaudo.png", "archive_sha256": sha256(originale).hexdigest()}
    comando = 'Carica l’immagine allegata "collaudo.png" nel sito dello studio'
    allegati = [allegato]
    alt = "Quadrato blu di collaudo"

    with app.test_client() as client:
        _login(client, studio, admin)

        def chat(testo, *, file=None, attachments=None):
            risposta = client.post("/api/assistente/chat", json={
                "messages": [{"role": "user", "content": testo}],
                "archive_attachments": attachments if attachments is not None else allegati,
                "archive_file": base64.b64encode(file).decode("ascii") if isinstance(file, bytes) else file,
            })
            assert risposta.status_code == 200
            evento = next(riga for riga in risposta.get_data(as_text=True).splitlines() if riga.startswith("data: {"))
            return json.loads(evento[6:])["payload"]

        def libreria():
            return client.get("/sito-studio/api/assets").get_json()["assets"]

        elenco = "Mostra le immagini del sito dello studio"
        assert "è vuota" in chat(elenco)["answer"]
        assert "testo alternativo" in chat(comando)["answer"]
        comando += f' con testo alternativo "{alt}"'
        assert "Allega un solo" in chat(comando, attachments=[])["answer"]
        assert "originale non è disponibile" in chat(comando, attachments=[{**allegato, "archive_sha256": ""}])["answer"]
        nome_non_valido = comando.replace('"collaudo.png"', '"../collaudo.png"')
        assert "nome del file allegato non è valido" in chat(
            nome_non_valido, attachments=[{**allegato, "name": "../collaudo.png"}],
        )["answer"]
        malformata = b"Contenuto che non e una immagine"
        proposta_malformata = chat(comando, attachments=[{**allegato, "archive_sha256": sha256(malformata).hexdigest()}])
        conferma_malformata = proposta_malformata["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]
        assert "non è un’immagine raster leggibile" in chat(conferma_malformata, file=malformata)["answer"]

        proposta = chat(comando)
        scheda, = proposta["lex_unified_chat"]["renderer_blocks"]
        conferma = scheda["actions"][0]["prompt"]
        assert not libreria()
        assert "non è valida per la sessione" in chat(conferma.replace("a" * 32, "b" * 32), file=originale)["answer"]
        assert "originale non è disponibile" in chat(conferma)["answer"]
        assert "originale non è leggibile" in chat(conferma, file="@@@")["answer"]
        assert "non coincide" in chat(conferma, file=originale + b"manomesso")["answer"]
        assert not libreria()

        caricata = chat(conferma, file=originale)
        assert "Immagine caricata" in caricata["answer"]
        asset, = libreria()
        assert asset["alt_text"] == alt
        azione, = caricata["lex_unified_chat"]["renderer_blocks"][0]["actions"]
        download = client.get(azione["href"])
        assert download.status_code == 200 and download.mimetype == "image/png"
        assert download.data == originale
        assert "non è più disponibile" in chat(conferma, file=originale)["answer"]
        assert len(libreria()) == 1
        elenco_immagini = chat(elenco)["lex_unified_chat"]["renderer_blocks"]
        assert elenco_immagini[0]["title"] == "collaudo"
        dettaglio = chat(elenco_immagini[0]["actions"][0]["prompt"])["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "Testo alternativo", "value": alt} in dettaglio[0]["fields"]
        assert {"label": "Nome originale", "value": "collaudo.png"} in dettaglio[0]["fields"]
        azioni_immagine = {voce["label"]: voce for voce in dettaglio[-1]["items"]}
        assert client.get(azioni_immagine["Apri immagine"]["href"]).data == originale
        assert client.get(azioni_immagine["Scarica immagine"]["href"]).data == originale
        assert "Prepara rimozione" in azioni_immagine and len(libreria()) == 1
        assert "assente nella sezione" in chat("Mostra l’immagine del sito dello studio ID 99999")["answer"]
        assert "ha 1 pagine" in chat(elenco + " pagina 2")["answer"]

        jpeg = io.BytesIO()
        Image.new("RGB", (18, 18), color=(150, 100, 50)).save(jpeg, format="JPEG")
        dati_jpeg = jpeg.getvalue()
        comando_jpeg = comando.replace("collaudo.png", "collaudo.jpeg")
        come_jpeg = {**allegato, "name": "collaudo.jpeg"}
        proposta_errata = chat(comando_jpeg, attachments=[come_jpeg])
        conferma_errata = proposta_errata["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]
        assert "non corrisponde all’estensione" in chat(conferma_errata, file=originale)["answer"]

        proposta_jpeg = chat(comando_jpeg, attachments=[{**come_jpeg, "archive_sha256": sha256(dati_jpeg).hexdigest()}])
        conferma_jpeg = proposta_jpeg["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]
        caricata_jpeg = chat(conferma_jpeg, file=dati_jpeg)
        azione_jpeg, = caricata_jpeg["lex_unified_chat"]["renderer_blocks"][0]["actions"]
        download_jpeg = client.get(azione_jpeg["href"])
        assert download_jpeg.status_code == 200 and download_jpeg.mimetype == "image/jpeg"
        assert download_jpeg.data == dati_jpeg
        assert len(libreria()) == 2


def test_lex_collega_contatto_e_crea_cliente_potenziale_nello_studio_attivo(tmp_path, monkeypatch):
    import json

    from flask import g

    from pct.clienti import GestioneClienti, StatoCliente
    from pct.storage import StudioDB
    from pct.tenant import GestioneTenant
    from tests.test_lex_assistente_context_real_requests import _login, _seed_studio_con_moscato
    from web.services.studio_site_runtime import ensure_current_studio_site, studio_site_repository

    app, studio, admin = _seed_studio_con_moscato(tmp_path, multi_tenant=True)
    app.config["SITE_STUDIO_DB"] = str(tmp_path / "sito-collaudo.db")
    percorsi = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)

    def anagrafica():
        return GestioneClienti(db_path=percorsi["CLIENTI_DB"], studio_db=StudioDB.get(percorsi["STUDIO_DB"]))

    with app.test_request_context():
        g.tenant, g.utente_corrente = studio, admin
        sito = ensure_current_studio_site()["id"]
        repo = studio_site_repository()
        cliente, = anagrafica().tutti()
        base = {"full_name": "Elena Verdi", "email": "elena@example.invalid", "phone": "3330000000",
                "subject": "Richiesta di collaudo", "message": "Testo integrale prova contatto"}
        da_collegare, da_creare, concorrente = (repo.create_contact_submission(sito, base)["id"] for _ in range(3))
        _seleziona_studio(app, tmp_path, "secondo-studio", "Secondo Studio")
        altro_sito = ensure_current_studio_site()["id"]
        esterno = repo.create_contact_submission(altro_sito, {**base, "subject": "RISERVATO ALTRO STUDIO"})["id"]

    with app.test_client() as client:
        _login(client, studio, admin)

        def chat(testo):
            risposta = client.post("/api/assistente/chat", json={"messages": [{"role": "user", "content": testo}]})
            assert risposta.status_code == 200
            evento = next(riga for riga in risposta.get_data(as_text=True).splitlines() if riga.startswith("data: {"))
            return json.loads(evento[6:])["payload"]

        def proponi(domanda):
            scheda, azioni = chat(domanda)["lex_unified_chat"]["renderer_blocks"]
            assert {"label": "Richiedente", "value": "Elena Verdi"} in scheda["fields"]
            return azioni["items"][0]["prompt"]

        comando = "Collega la richiesta di contatto del sito dello studio ID {} al cliente ID {}"
        assert "non è disponibile nel sito" in chat(comando.format(esterno, cliente.id))["answer"]
        assert "non è accessibile" in chat(comando.format(da_collegare, "inesistente"))["answer"]
        superata_cliente = proponi(comando.format(da_collegare, cliente.id))
        anagrafica().aggiorna(cliente.id, nome="Marco aggiornato")
        assert "I dati del cliente sono cambiati" in chat(superata_cliente)["answer"]
        assert not repo.get_contact_submission(sito, da_collegare)["lead_cliente_id"]
        conferma = proponi(comando.format(da_collegare, cliente.id))
        assert not repo.get_contact_submission(sito, da_collegare)["lead_cliente_id"]
        esito = chat(conferma)
        assert "Cliente collegato alla richiesta" in esito["answer"]
        assert any(azione["href"] == f"/clienti/{cliente.id}" for azione in esito["lex_unified_chat"]["renderer_blocks"][0]["items"])
        assert "non è più disponibile" in chat(conferma)["answer"]
        assert "già collegata" in chat(comando.format(da_collegare, cliente.id))["answer"]

        crea = "Crea un cliente potenziale dalla richiesta di contatto del sito dello studio ID {}"
        permesso = type(admin).ha_permesso
        with monkeypatch.context() as limitato:
            limitato.setattr(type(admin), "ha_permesso", lambda utente, chiave: chiave != "clienti.scrivi" and permesso(utente, chiave))
            assert "non consente di creare clienti" in chat(crea.format(da_creare))["answer"]
            assert not repo.get_contact_submission(sito, da_creare)["lead_cliente_id"]
        superata = proponi(crea.format(concorrente))
        nativo = client.post(f"/api/v1/ui/sito-studio/contatti/{concorrente}/collega", json={"cliente_id": cliente.id})
        assert nativo.status_code == 200
        assert "La richiesta è cambiata" in chat(superata)["answer"]
        assert "Cliente potenziale creato e collegato" in chat(proponi(crea.format(da_creare)))["answer"]
        assert not repo.get_contact_submission(altro_sito, esterno)["lead_cliente_id"]

    with app.test_request_context():
        g.tenant, g.utente_corrente = studio, admin
        ident = repo.get_contact_submission(sito, da_creare)["lead_cliente_id"]
        lead = anagrafica().get(ident)
        assert lead.stato == StatoCliente.POTENZIALE
        assert (lead.nome, lead.cognome, lead.recapiti.email, lead.recapiti.cellulare) == (
            "Elena", "Verdi", base["email"], base["phone"],
        )
        assert base["subject"] in lead.note and base["message"] in lead.note
        assert repo.get_contact_submission(sito, da_collegare)["lead_cliente_id"] == cliente.id
        assert len(anagrafica().tutti()) == 2


def test_lex_redazione_vincola_copertina_e_pubblicazione_a_conferme_distinte(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from flask import Flask, g

    from lex.orchestrator_http import _harness_http_payload
    from web.blueprints.studio_site_public import studio_site_public
    from web.services.studio_site_runtime import ensure_current_studio_site, studio_site_repository

    monkeypatch.setenv("IUSENTRA_AI_IMAGE_ENABLED", "1")
    monkeypatch.setenv("IUSENTRA_AI_IMAGE_PROVIDER", "local_stub")
    app = Flask(__name__)
    app.register_blueprint(studio_site_public)
    app.config.update(
        SECRET_KEY="test",
        MULTI_TENANT=True,
        SITE_STUDIO_DB=str(tmp_path / "sito.db"),
        SITE_STUDIO_ASSETS_DIR=str(tmp_path / "immagini"),
    )
    with app.test_request_context():
        g.utente_corrente = SimpleNamespace(id="admin", ha_permesso=lambda permesso: permesso == "admin.configura")
        _seleziona_studio(app, tmp_path, "studio-redazione", "Studio Redazione")
        sito = ensure_current_studio_site()
        repo = studio_site_repository()
        articolo = repo.save_article(sito["id"], {"title": "Articolo di collaudo", "status": "draft"})
        altro = repo.save_article(sito["id"], {"title": "Altro articolo", "status": "draft"})

        def chiedi(domanda):
            return _harness_http_payload(domanda, attachments=[], data={})

        def conferma_per(domanda):
            proposta = chiedi(domanda)
            return proposta["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]["prompt"]

        ident = articolo["id"]
        copertina = f"Genera la copertina dell’articolo redazionale del sito dello studio ID {ident}"
        pubblica = f"Pubblica l’articolo redazionale del sito dello studio ID {ident}"
        prima_pubblicazione = conferma_per(pubblica)
        comando_copertina = conferma_per(copertina)
        comando_errato = prima_pubblicazione.replace("pubblicazione", "copertina", 1)
        assert "non corrisponde" in chiedi(comando_errato)["answer"]
        assert repo.get_article(sito["id"], ident)["status"] == "draft"
        assert not repo.get_article(sito["id"], ident)["cover_url"]

        assert "Copertina SVG associata" in chiedi(comando_copertina)["answer"]
        risultato = repo.get_article(sito["id"], ident)
        assert risultato["cover_url"] and risultato["status"] == "draft"
        [immagine] = repo.list_assets(sito["id"])
        assert immagine["url"] == risultato["cover_url"] and immagine["mime_type"] == "image/svg+xml"
        file_svg = tmp_path / "immagini" / sito["public_slug"] / immagine["filename"]
        assert "<svg" in file_svg.read_text(encoding="utf-8")
        assert "non è più disponibile" in chiedi(comando_copertina)["answer"]
        assert "sono cambiati" in chiedi(prima_pubblicazione)["answer"]
        assert repo.get_article(sito["id"], ident)["status"] == "draft"

        conferma_pubblicazione = conferma_per(pubblica)
        assert "segnato come pubblicato" in chiedi(conferma_pubblicazione)["answer"]
        pubblicato = repo.get_article(sito["id"], ident)
        assert pubblicato["status"] == "published" and pubblicato["published_at"]
        assert pubblicato["cover_url"] == risultato["cover_url"]
        assert "non è più disponibile" in chiedi(conferma_pubblicazione)["answer"]
        assert repo.get_article(sito["id"], altro["id"]) == altro

        assert "già pubblicato" in chiedi(pubblica)["answer"]
        assert "non è disponibile" in chiedi(copertina.replace(str(ident), "999999"))["answer"]
        assert "non è disponibile" in chiedi(pubblica.replace(str(ident), "999999"))["answer"]

        repo.save_site(sito["id"], {"is_published": True, "is_active": True})
        conferma_altro = conferma_per(f"Pubblica l’articolo redazionale del sito dello studio ID {altro['id']}")
        esito = chiedi(conferma_altro)
        assert esito["answer"] == "Articolo pubblicato."
        link = esito["lex_unified_chat"]["renderer_blocks"][-1]["items"][-1]
        assert link["href"] == f"/web/{sito['public_slug']}/articoli/{altro['slug']}"
