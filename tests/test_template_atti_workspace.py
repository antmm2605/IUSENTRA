
from pct.auth import GestioneUtenti, RuoloUtente
from pct.compilatore_atti import MODEL_INDEX
from pct.template_atti import GestioneTemplateAtti
from pct.template_atti_preparation import prepare_catalog
from web.app import create_app


def _cfg_web(tmp_path):
    return {
        "TESTING": True,
        "AUTH_DB": str(tmp_path / "utenti.json"),
        "AUDIT_DB": str(tmp_path / "audit.json"),
        "CLIENTI_DB": str(tmp_path / "clienti.json"),
        "CONDIVISIONI_DB": str(tmp_path / "condivisioni.json"),
        "FASCICOLI_DB": str(tmp_path / "fascicoli.json"),
        "FASCICOLI_DOCS": str(tmp_path / "docs"),
        "FASCICOLI_ARCH": str(tmp_path / "arch"),
        "AGENDA_DB": str(tmp_path / "agenda.json"),
        "SCADENZIARIO_DB": str(tmp_path / "scadenze.json"),
        "MESSAGGI_DB": str(tmp_path / "messaggi.json"),
        "SEARCH_INDEX": str(tmp_path / "search.db"),
        "SOGGETTI_DB": str(tmp_path / "soggetti.json"),
        "SOGGETTI_PARTI_DB": str(tmp_path / "parti.json"),
        "PST_IMPORT_DIR": str(tmp_path / "pst_import"),
        "VALIDATION_RUNS_DB": str(tmp_path / "validation_runs.json"),
        "REDACTION_ASSISTANT_DB": str(tmp_path / "assistente_redazionale.json"),
        "TEMPLATE_ATTI_DB": str(tmp_path / "template_atti" / "templates.json"),
        "TEMPLATE_ATTI_PREFS_DB": str(tmp_path / "template_atti" / "editor_layout.json"),
    }


def _login_client(client):
    client.post(
        "/login",
        data={"username": "avvocato", "password": "Avv12345!"},
        follow_redirects=True,
    )


def _bootstrap_app(tmp_path):
    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )
    # Come per un nuovo studio (GestioneTenant.crea): il catalogo SQL dei
    # modelli si predispone prima dell'avvio, mai nella prima consultazione.
    prepare_catalog(
        cfg["TEMPLATE_ATTI_DB"],
        backup_dir=tmp_path / "backup" / "template-catalog",
        postgres_dsn="",
        writers_drained=True,
    )
    return cfg, create_app(cfg)


def test_catalogo_builtin_supera_cento_modelli_e_contiene_atti_richiesti(tmp_path):
    cfg, _ = _bootstrap_app(tmp_path)
    gt = GestioneTemplateAtti(db_path=cfg["TEMPLATE_ATTI_DB"])
    builtins = [t for t in gt.tutti() if t.builtin]
    compiler_codes = {code for code in MODEL_INDEX}
    covered_codes = {t.link_compilatore_code for t in builtins if t.link_compilatore_code}
    collections = {t.collezione for t in builtins if t.collezione}

    assert len(builtins) >= len(compiler_codes)
    assert all(t.link_compilatore_code for t in builtins)
    assert all(t.link_compilatore_code in MODEL_INDEX for t in builtins)
    assert covered_codes == compiler_codes
    assert "Societario" in collections
    assert "Immigrazione e cittadinanza" in collections

    by_title = {t.titolo: t for t in builtins}
    assert "Procura speciale per ricorso monitorio" in by_title
    assert "Nomina domiciliatario" in by_title
    assert "Atto di citazione" in by_title
    assert "Ricorso per separazione giudiziale" in by_title
    assert "Ricorso lavoro" in by_title
    assert "Reclamo" in by_title
    assert "Ricorso ex legge Pinto" in by_title
    assert "Diffida stragiudiziale collegata al fascicolo" in by_title
    assert "Nomina del difensore di fiducia" in by_title
    assert "Parere Societario" in by_title
    assert "Ricorso Protezione Internazionale" in by_title
    assert by_title["Atto di citazione"].link_compilatore_code == "CIV_CIT_001"
    assert by_title["Atto di citazione"].campi_guidati
    assert by_title["Atto di citazione"].branca == "Civile ordinario"


def test_template_personale_senza_binding_resta_a_redazione_guidata(tmp_path):
    cfg, app = _bootstrap_app(tmp_path)
    gt = GestioneTemplateAtti(db_path=cfg["TEMPLATE_ATTI_DB"])
    custom = gt.crea(
        "Memoria personalizzata dello studio",
        "Civile ordinario",
        "Ill.mo Giudice, {{ contenuto_istanza }}",
        area="Civile",
    )

    assert custom.link_compilatore_code == "CIV_MEM_001"
    assert custom.link_compilatore_code in MODEL_INDEX

    with app.test_client() as client:
        _login_client(client)
        response = client.get("/api/v1/ui/template-atti")
        dettaglio = client.get(f"/api/v1/ui/template-atti/studio/{custom.id}")

    assert response.status_code == dettaglio.status_code == 200
    scheda = next(record for record in response.get_json()["records"] if record["id"] == custom.id)
    assert scheda["title"] == "Memoria personalizzata dello studio"
    assert scheda["kind"] == "studio"
    assert scheda["href"] == f"/template-atti/{custom.id}/usa"
    assert dettaglio.get_json()["item"]["compilerHref"] == f"/template-atti/compila/{custom.link_compilatore_code}"
    assert "{{ contenuto_istanza }}" in dettaglio.get_json()["item"]["body"]


def test_workspace_template_atti_espone_filtri_e_card_principali(tmp_path):
    _, app = _bootstrap_app(tmp_path)
    with app.test_client() as client:
        _login_client(client)
        pagina = client.get("/template-atti/")
        response = client.get("/api/v1/ui/template-atti")

    assert pagina.status_code == response.status_code == 200
    assert "IUSENTRA - React Shell" in pagina.get_data(as_text=True)
    dati = response.get_json()
    assert dati["contracts"]["route_owner"] == "react_shell"
    filtri = {sezione["id"]: sezione["items"] for sezione in dati["sections"]}
    assert all(filtri[chiave] for chiave in ("categorie", "materie", "canali"))
    assert any(azione["href"] == "/redazione-atti" for azione in dati["actions"])
    modelli = {record["title"]: record for record in dati["records"]}
    attesi = {
        "Atto di citazione", "Ricorso per decreto ingiuntivo", "Nomina del difensore di fiducia",
        "Parere Societario", "Ricorso Protezione Internazionale",
    }
    assert attesi <= modelli.keys()
    assert all(modelli[titolo]["href"] for titolo in attesi)
    assert modelli["Atto di citazione"]["requiredVariables"]
    assert any(record["category"] == "Societario" or record["matter"] == "Societario" for record in dati["records"])
    assert any("immigrazione" in (record["category"] + " " + record["matter"]).casefold() for record in dati["records"])


def test_scheda_modello_builtin_espone_metadati_e_campi_guidati(tmp_path):
    cfg, app = _bootstrap_app(tmp_path)
    gt = GestioneTemplateAtti(db_path=cfg["TEMPLATE_ATTI_DB"])
    modello = next(t for t in gt.tutti() if t.titolo == "Atto di precetto")

    with app.test_client() as client:
        _login_client(client)
        pagina = client.get(f"/template-atti/scheda/{modello.id}")
        response = client.get(f"/api/v1/ui/template-atti/studio/{modello.id}")

    assert pagina.status_code == response.status_code == 200
    assert "IUSENTRA - React Shell" in pagina.get_data(as_text=True)
    scheda = response.get_json()["item"]
    assert scheda["title"] == "Atto di precetto"
    assert scheda["compilerCode"] == "CIV_PREC_001"
    assert scheda["compilerHref"] == "/template-atti/compila/CIV_PREC_001"
    campi = [campo["label"] for sezione in scheda["sections"] for campo in sezione["fields"]]
    assert any("titolo esecutivo" in campo.casefold() for campo in campi)


def test_generazione_builtin_con_campi_guidati_restituisce_anteprima(tmp_path):
    cfg, app = _bootstrap_app(tmp_path)
    gt = GestioneTemplateAtti(db_path=cfg["TEMPLATE_ATTI_DB"])
    modello = next(t for t in gt.tutti() if t.titolo == "Atto di citazione")
    campi = {
        "autorita_competente": "Tribunale di Milano",
        "oggetto_atto": "Risarcimento danni da inadempimento",
        "controparte_nome": "Beta S.r.l.",
        "fatti_rilevanti": "In data 12/04/2026 la controparte non ha adempiuto.",
        "motivi_in_diritto": "Violazione degli articoli 1218 e 1453 c.c.",
        "domande_conclusioni": "Accertare l'inadempimento e condannare al risarcimento.",
    }

    with app.test_client() as client:
        _login_client(client)
        response = client.post(
            f"/api/v1/ui/template-atti/studio/{modello.id}/genera",
            json={"fields": campi},
        )

    assert response.status_code == 200
    anteprima = response.get_json()
    assert anteprima["ok"]
    non_renderizzati = [chiave for chiave, valore in campi.items() if valore.casefold() not in anteprima["text"].casefold()]
    assert not non_renderizzati, anteprima["text"][:500]
    assert campi["oggetto_atto"] in anteprima["html"]
    assert anteprima["pdfAction"] == f"/template-atti/{modello.id}/pdf"


def test_compilatore_alias_builtin_apre_wizard_specifico(tmp_path):
    _, app = _bootstrap_app(tmp_path)
    with app.test_client() as client:
        _login_client(client)
        response_procura = client.get("/template-atti/compila/CIV_PROC_001")
        response_querela = client.get("/template-atti/compila/PEN_BLT_001")
        payload_procura = client.get("/api/v1/ui/template-atti/compila/CIV_PROC_001")
        payload_querela = client.get("/api/v1/ui/template-atti/compila/PEN_BLT_001")

    assert response_procura.status_code == 200
    assert response_querela.status_code == 200
    assert "IUSENTRA - React Shell" in response_procura.get_data(as_text=True)
    assert "IUSENTRA - React Shell" in response_querela.get_data(as_text=True)
    assert payload_procura.status_code == 200
    assert payload_querela.status_code == 200
    assert "Procura alle liti" in payload_procura.get_json()["model"]["name"]
    assert "Querela" in payload_querela.get_json()["model"]["name"]


def test_procura_con_anagrafica_esporta_i_dati_del_cliente_selezionato(tmp_path):
    _, app = _bootstrap_app(tmp_path)
    with app.test_client() as client:
        _login_client(client)
        creato = client.post(
            "/clienti/nuovo",
            headers={"X-Requested-With": "XMLHttpRequest", "Accept": "application/json"},
            data={
                "tipo": "PERSONA_FISICA", "nome": "Mario", "cognome": "Rossi", "sesso": "M",
                "codice_fiscale": "RSSMRA80A01H501U", "via": "Via Collaudo", "civico": "42",
                "comune": "Roma", "provincia": "RM", "cap": "00100",
            },
        ).get_json()
        assert creato["ok"]
        response = client.post("/template-atti/compila/CIV_PROC_001/rtf", data={"id_cliente": creato["id"]})
    assert response.status_code == 200
    assert response.mimetype == "application/rtf"
    rtf = response.get_data(as_text=True)
    assert rtf.startswith(r"{\rtf")
    assert "Rossi Mario" in rtf
    assert "RSSMRA80A01H501U" in rtf
    assert "Via Collaudo" in rtf


def test_procura_con_fascicolo_verifica_coerenza_e_visibilita_anche_in_export(tmp_path, monkeypatch):
    _, app = _bootstrap_app(tmp_path)
    api = "/api/v1/ui/template-atti/compila/CIV_PROC_001"
    exporter = "/template-atti/compila/CIV_PROC_001/rtf"
    scarica_bozza = "/template-atti/compila/CIV_PROC_001/bozza-rtf"
    ajax = {"X-Requested-With": "XMLHttpRequest", "Accept": "application/json"}
    with app.test_client() as client:
        _login_client(client)
        mario = client.post("/clienti/nuovo", headers=ajax, data={
            "tipo": "PERSONA_FISICA", "nome": "Mario", "cognome": "Rossi", "sesso": "M",
            "codice_fiscale": "RSSMRA80A01H501U", "via": "Via Collaudo", "civico": "42",
        }).get_json()
        anna = client.post("/clienti/nuovo", headers=ajax, data={
            "tipo": "PERSONA_FISICA", "nome": "Anna", "cognome": "Verdi", "sesso": "F", "via": "Via Estranea",
        }).get_json()
        fascicolo = client.post("/fascicoli/nuovo", headers=ajax, data={
            "titolo": "Pratica procura collaudo", "tipo": "CIVILE", "id_cliente": mario["id"],
            "numero_rg": "102", "anno_rg": "2026", "tribunale": "Tribunale di Milano",
        }).get_json()
        fid = fascicolo.get("id") or fascicolo["redirect"].rstrip("/").rsplit("/", 1)[-1]
        contesto = {"id_fascicolo": fid}
        scheda = client.get(api, query_string=contesto)
        assert scheda.status_code == 200
        assert scheda.get_json()["selectors"]["selectedClienteId"] == mario["id"]
        assert "RSSMRA80A01H501U" in client.post(exporter, data=contesto).get_data(as_text=True)
        bozza = client.get(scarica_bozza, query_string=contesto)
        assert bozza.status_code == 200 and bozza.mimetype == "application/rtf"
        assert "RSSMRA80A01H501U" in bozza.get_data(as_text=True)
        assert "Via Collaudo" in bozza.get_data(as_text=True)
        assert bozza.headers["Cache-Control"] == "private, no-store"
        assert client.get(scarica_bozza).status_code == 400
        citazione_rtf = "/template-atti/compila/CIV_CIT_001/bozza-rtf"
        citazione = client.get(citazione_rtf, query_string=contesto)
        assert citazione.status_code == 200 and citazione.mimetype == "application/rtf"
        assert "Citazione" in citazione.headers["Content-Disposition"] or "citazione" in citazione.headers["Content-Disposition"]
        assert client.get("/template-atti/compila/INESISTENTE/bozza-rtf", query_string=contesto).status_code == 404

        incoerente = {**contesto, "id_cliente": anna["id"]}
        assert client.get(api, query_string=incoerente).status_code == 400
        assert client.get(scarica_bozza, query_string=incoerente).status_code == 400
        assert client.get(citazione_rtf, query_string=incoerente).status_code == 400
        assert client.post(exporter, data=incoerente).status_code == 400
        assert client.post(exporter, data={**incoerente, "testo_generato": "Testo già composto"}).status_code == 400
        assert client.post(exporter, data={**contesto, "case_id": "ALTRO"}).status_code == 400

        monkeypatch.setattr("web.services.clienti_visibilita.cliente_visibile", lambda cid: cid != mario["id"])
        assert client.get(api, query_string=contesto).status_code == 403
        assert client.get(scarica_bozza, query_string=contesto).status_code == 403
        assert client.post(exporter, data=contesto).status_code == 403
