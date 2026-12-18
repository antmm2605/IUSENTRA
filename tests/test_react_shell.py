from __future__ import annotations

from tests.mailbox_test_support import sql_mailbox

import hashlib
import io
import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING
from xml.etree import ElementTree as ET

import pytest
from pypdf import PdfReader

if TYPE_CHECKING:  # solo per le annotazioni: i motori si importano dove servono
    from pct.registro_letture import Fatto

from pct.agenda import Agenda, StatoAppuntamento, TipoAppuntamento
from pct.auth import GestioneUtenti, RuoloUtente
from pct.clienti import GestioneClienti, TipoCliente
from pct.email_client import CartellaEmail, EmailRicevuta, StatoEmail
from pct.fascicoli import Fascicolo, GestioneFascicoli, StatoFascicolo, TipoAttivita, TipoDocumento, TipoFascicolo
from pct.messaggi import CanaleMsggio, ConfigMessaggistica, GestioneMessaggi, Messaggio, StatoMessaggio
from pct.privacy import GestioneTrattamenti
from pct.preventivi import GestionePreventivi, StatoPreventivo, VocePreventivo
from pct.scadenziario import GestioneScadenziario, PrioritaTermine, StatoTermine, TipoTermine
from pct.soggetti import GestioneSoggetti, RuoloSoggetto, TipoSoggetto
from pct.storage import StudioDB
from pct.telematico_workflow import TelematicoWorkflowRepository
from tests.test_applicazioni import _crea_operatore, _login
from web.app import create_app
from web.bootstrap.blueprint_registry import BLUEPRINT_REGISTRY

from tests.test_web_bootstrap import _cfg_web, _write_studio_config


def _app(tmp_path: Path, *, sql_fascicoli_list: bool = False):
    _write_studio_config(tmp_path / "config" / "studio.json")
    app = create_app({**_cfg_web(tmp_path), "MULTI_TENANT": False})
    app.config["API_KEY"] = "react-test-key"
    app.config["PRIVACY_DB"] = str(tmp_path / "privacy" / "registro.json")
    # La cache su disco della Lettura del fascicolo sta nell'istanza Flask, che
    # nei test e' la cartella `instance/` della repository: senza questa riga un
    # test lascerebbe il proprio payload agli altri e alla copia di lavoro.
    app.config["LETTURA_FASCICOLO_CACHE_DIR"] = str(tmp_path / "cache" / "lettura-fascicolo")
    # Lo stesso per la base dell'elenco dei fascicoli condivisa fra i worker (instance/cache/fascicoli-elenco).
    app.config["FASCICOLI_ELENCO_CACHE_DIR"] = str(tmp_path / "cache" / "fascicoli-elenco")
    # Questi casi verificano il contratto storico indipendentemente dal nuovo
    # catalogo: i test SQL della pagina usano invece il provider primario reale.
    def reference_list(**params):
        from web.blueprints import api_v1_react as api
        return api.build_react_fascicoli_payload(
            get_fascicoli=api._fascicoli_elenco_loader(),
            get_scadenziario=api.get_scadenziario,
            get_fatturazione=api.get_fatturazione,
            **params,
        )
    reference_list.cacheable = True
    if not sql_fascicoli_list:
        app.extensions["core_runtime"]["build_fascicoli_list_payload"] = reference_list
    return app


def _prepara_schema_documentale(app) -> None:
    """Predispone DocumentAI e prove PEC prima del ciclo reale delle letture."""
    from tools.prepare_core_reading_schemas import prepare_core_reading_schemas
    from web.services.storage_runtime import get_request_studio_db

    with app.app_context():
        backend = get_request_studio_db(app.config["FASCICOLI_DB"])
        assert backend is not None
        result = prepare_core_reading_schemas(
            backend, app.config["FASCICOLI_DB"],
            Path(app.config["FASCICOLI_DB"]).parent / "backup" / "core-letture",
        )
        assert result["prepared"] is True


def _fascicoli_repository(app) -> GestioneFascicoli:
    with app.app_context():
        return app.extensions["core_runtime"]["get_fascicoli"]()


def _fascicolo_edit_revision(client, case_id):
    response = client.get(f"/api/v1/ui/fascicoli/{case_id}/modifica",
                          headers={"X-API-Key": "react-test-key"})
    assert response.status_code == 200
    return response.get_json()["fascicolo"]["editRevision"]


def _email_repository(app, key="EMAIL_CASELLA_DB"):
    """Prepara il catalogo SQL vuoto dello studio controllato e vi semina i dati.

    Le API non importano più i messaggi dal mirror storico durante una lettura.
    Il test deve quindi scrivere nella stessa fonte primaria del runtime.
    """
    from web.services.email_storage_runtime import create_email_mailbox
    from web.services.storage_runtime import get_request_studio_db

    path = Path(app.config[key])
    with app.app_context():
        # Completare prima il bootstrap core: un DB creato soltanto con il DDL
        # verrebbe riconosciuto come non inizializzato alla prima richiesta.
        get_request_studio_db(str(path))
        return create_email_mailbox(path, actor_key="controlled-test")


def _semina_archivio(app, fascicolo_id: str, documento, fatti) -> None:
    """Mette nell'archivio delle letture i fatti che i due motori avrebbero letto.

    Il presidio economico non apre piu' i PDF dentro la richiesta dell'avvocato:
    consulta l'archivio, che la lettura automatica alimenta in sfondo. Un test
    che gli mette davanti il testo del documento sta provando un contratto che
    non esiste piu'; per provare quello vero si semina l'archivio.
    """
    from pct.registro_letture import Oggetto

    with app.app_context():
        from web.services.registro_letture_runtime import registro_corrente, tenant_corrente

        registro, tenant = registro_corrente(), tenant_corrente()
        # L'inventario è una fotografia completa: il secondo documento non
        # deve far risultare rimossa la fonte del fatto seminato in precedenza.
        fascicolo = _fascicoli_repository(app).get(fascicolo_id)
        oggetto = Oggetto(
            tipo="documento", oggetto_id=str(getattr(documento, "id", documento)),
            nome=str(getattr(documento, "nome", "documento.pdf")),
            sha256=str(getattr(documento, "hash_sha256", "") or "a" * 64),
        )
        oggetti = [Oggetto(
            tipo="documento", oggetto_id=str(doc.id), nome=str(doc.nome),
            sha256=str(doc.hash_sha256 or "a" * 64),
        ) for doc in fascicolo.documenti if str(doc.id) != oggetto.oggetto_id]
        oggetti.append(oggetto)  # La fonte esplicita può appartenere soltanto al catalogo DocumentAI.
        registro.registra_inventario(tenant, fascicolo_id, oggetti, tipi=("documento",))
        registro.registra_fatti(tenant, fascicolo_id, oggetto, "documenti", fatti)


def _semina_leggendo_il_documento(app, fascicolo, documento, contenuto: bytes) -> list:
    """Fa leggere ai motori il documento vero e mette in archivio quello che hanno letto.

    Non e' una semina di comodo: il testo passa dal motore documenti, con le sue
    regole e il suo collaudo. Serve per i documenti a struttura dichiarata — la
    RT pagoPA su tutti — dove la lettura non e' OCR ma parsing dello schema
    ministeriale, e va provata per quello che produce davvero.
    """
    from pct.archivio_letture.collaudo import Contesto
    from pct.archivio_letture.motore_documenti import leggi_testo

    fatti = leggi_testo(
        contenuto.decode("utf-8", "ignore"),
        origine="nativo",
        contesto=Contesto(
            numero_rg=str(getattr(fascicolo, "numero_rg", "") or ""),
            anno_rg=str(getattr(fascicolo, "anno_rg", "") or ""),
        ),
        nome=str(getattr(documento, "nome", "")),
        metadata={"filename": str(getattr(documento, "nome", "")), "fascicolo": fascicolo},
    )
    _semina_archivio(app, str(getattr(fascicolo, "id", "")), documento, fatti)
    return fatti


def _fatto_importo(campo: str, importo: float, *, etichetta: str = "", norma: str = "",
                   stato: str = "", data: str = "", fascicolo=None) -> "Fatto":
    """Un importo letto dai motori.

    `stato` e' la prova di che cosa quell'importo dimostri: una ricevuta pagoPA
    prova un pagamento («pagato»), una sentenza che liquida un compenso no.
    Leggere un importo non e' provare un pagamento.
    """
    from pct.registro_letture import Fatto

    prove = []
    if norma:
        prove.append({"codice": "norma", "esito": "ok", "dettaglio": norma})
    if stato:
        prove.append({"codice": "stato", "esito": "ok", "dettaglio": stato})
    if data:
        prove.append({"codice": "data", "esito": "ok", "dettaglio": data})
    if fascicolo is not None:
        from pct.archivio_letture.verifica_economica import identita

        # Fonte controllata con intestazione esplicita: non si deduce
        # l'identità dal nome del file o dal semplice collegamento al fascicolo.
        testo = f"{fascicolo.tribunale}\n{fascicolo.nome_cliente}\nRG {fascicolo.numero_rg}/{fascicolo.anno_rg}\n{etichetta}"
        prove.extend(identita(testo, {"fascicolo": fascicolo}))
    return Fatto(
        categoria="importo", campo=campo, valore=f"{importo:.2f}", valore_letto=etichetta or campo,
        etichetta=etichetta or campo, verifica="verificata", origine="documento", confidenza=1.0,
        prove=prove,
    )


def _xfa_template_text(pdf_bytes: bytes) -> str:
    """Il modello del modulo con i dati del pacchetto «datasets» uniti, come lo vede Adobe Reader."""
    from pct.pat_pdf_templates import read_compiled_template

    root = read_compiled_template(pdf_bytes)
    if root.tag.startswith("{"):
        ET.register_namespace("", root.tag[1:].split("}", 1)[0])
    return ET.tostring(root, encoding="unicode")


def _xfa_template_root(pdf_bytes: bytes) -> ET.Element:
    return ET.fromstring(_xfa_template_text(pdf_bytes))


def _xfa_node_value(root: ET.Element, path: str) -> str:
    from pct.pat_pdf_templates import _find_xfa_element, _local_name

    element = _find_xfa_element(root, path)
    if element is None:
        return ""
    for node in list(element):
        if _local_name(node.tag) != "value":
            continue
        for child in node.iter():
            if child is not node and child.text and child.text.strip():
                return child.text.strip()
    return ""


def _xfa_radio_selected_values(root: ET.Element, path: str) -> list[str]:
    from pct.pat_pdf_templates import _find_xfa_element, _local_name

    element = _find_xfa_element(root, path)
    if element is None:
        return []
    values: list[str] = []
    for field in list(element):
        if _local_name(field.tag) != "field":
            continue
        value = _xfa_node_value(root, f"{path}/{field.attrib.get('name')}")
        if value:
            values.append(value)
    return values


def _xfa_template_has_text(pdf_bytes: bytes, value: str) -> bool:
    return value in _xfa_template_text(pdf_bytes)


def _embedded_file_names(pdf_bytes: bytes) -> list[str]:
    reader = PdfReader(io.BytesIO(pdf_bytes))
    names = reader.trailer["/Root"].get("/Names")
    if not names:
        return []
    embedded = names.get_object().get("/EmbeddedFiles")
    if not embedded:
        return []
    raw = embedded.get_object().get("/Names") or []
    return [str(raw[index]) for index in range(0, len(raw), 2)]


def test_react_blueprints_registered(tmp_path: Path):
    app = _app(tmp_path)

    assert "react_shell" in app.blueprints
    assert "api_v1_react" in app.blueprints
    assert "api_v1_guida_pratica" in app.blueprints
    assert any(entry.name == "react_shell" for entry in BLUEPRINT_REGISTRY)
    assert any(entry.name == "api_v1_react" for entry in BLUEPRINT_REGISTRY)
    assert any(entry.name == "api_v1_guida_pratica" for entry in BLUEPRINT_REGISTRY)


def test_react_shell_primo_blocco_richiede_login(tmp_path: Path):
    app = _app(tmp_path)
    client = app.test_client()

    response = client.get("/app-v2")

    assert response.status_code in {302, 303}
    assert "/login" in response.headers["Location"]


def test_acquisizione_telematica_senza_sessione_non_mostra_ui_mista(tmp_path: Path):
    app = _app(tmp_path)
    client = app.test_client()

    response = client.get("/portali/pst/acquisizione?numero=1025&anno=2024")

    assert response.status_code in {302, 303}
    assert "/login" in response.headers["Location"]
    assert "next=/portali/pst/acquisizione" in response.headers["Location"]


def test_react_shell_app_v2_route_operativa_e_spegnibile_da_feature_flag(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)

    with app.test_client() as client:
        _login(client)
        assert client.get("/app-v2").status_code == 200
        assert client.get("/app-v2/documenti").status_code == 200

    app.config["FEATURE_FLAGS"] = {
        "routes.appV2.dashboard.home": False,
        "routes.appV2.documents.list": False,
    }
    with app.test_client() as client:
        _login(client)
        assert client.get("/app-v2").status_code == 403
        assert client.get("/app-v2/documenti").status_code == 403


def test_react_shell_sidebar_usa_profilo_reale_sessione(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)

    with app.test_client() as client:
        _login(client)
        response = client.get("/admin/database")
        api = client.get("/api/v1/ui/bootstrap")

    html = response.get_data(as_text=True)
    match = re.search(
        r'<script id="iusentra-react-bootstrap" type="application/json">(.*?)</script>',
        html,
        flags=re.S,
    )
    assert response.status_code == 200
    assert match
    payload = json.loads(match.group(1))
    assert payload["user"]["displayName"] == "Operatore Test"
    assert payload["user"]["username"] == "operatore"
    assert payload["user"]["email"] == "operatore@example.it"
    assert payload["user"]["role"] == "AMMINISTRATORE"
    assert payload["user"]["initials"] == "O"
    assert payload["tenant"] is None
    assert payload["actions"]["profile"] == "/profilo"
    assert payload["actions"]["logout"] == "/logout"
    assert "Avv. Roberto Rossi" not in html
    assert "<span>8</span>" not in Path("frontend/src/App.tsx").read_text(encoding="utf-8")

    api_payload = api.get_json()
    assert api.status_code == 200
    assert api_payload["user"]["displayName"] == "Operatore Test"
    assert api_payload["user"]["username"] == "operatore"
    assert api_payload["user"]["role"] == "AMMINISTRATORE"


def test_profilo_e_import_agenda_sono_route_react_operativa(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)

    with app.test_client() as client:
        _login(client)
        profilo = client.get("/profilo")
        profilo_api = client.get("/api/v1/ui/profilo")
        import_agenda = client.get("/agenda/importa")

    assert profilo.status_code == 200
    assert '<html lang="it" class="react-shell-document">' in profilo.get_data(as_text=True)
    assert profilo_api.status_code == 200
    assert profilo_api.get_json()["user"]["username"] == "operatore"
    assert import_agenda.status_code == 200
    assert '<html lang="it" class="react-shell-document">' in import_agenda.get_data(as_text=True)
    app_source = Path("frontend/src/App.tsx").read_text(encoding="utf-8")
    assert "ProfiloPage" in app_source
    assert "AgendaImportPage" in app_source


def test_crm_e_montato_nella_shell_react_e_offre_correzione_contatto(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)

    with app.test_client() as client:
        _login(client)
        page = client.get("/crm")
        payload = client.get("/api/v1/ui/crm")

    assert page.status_code == 200
    assert '<html lang="it" class="react-shell-document">' in page.get_data(as_text=True)
    assert payload.status_code == 200
    assert payload.get_json()["sourceOfTruth"] == "sqlite"
    app_source = Path("frontend/src/App.tsx").read_text(encoding="utf-8")
    crm_source = Path("frontend/src/components/CrmPage.tsx").read_text(encoding="utf-8")
    assert "const CrmPage" in app_source and "isCrmPage?<CrmPage/>" in app_source
    assert "Acquisizione e apertura incarichi" in crm_source
    assert "Acquisizione dello studio" in crm_source
    assert "Correggi dati" in crm_source and "aggiorna" in crm_source


def test_react_inline_entry_riscrive_import_dinamico_con_template_literal(tmp_path: Path, monkeypatch):
    from web.blueprints import react_shell as react_shell_module

    react_root = tmp_path / "react"
    asset_path = react_root / "assets" / "index.js"
    asset_path.parent.mkdir(parents=True)
    asset_path.write_text(
        "const voice = () => import(`./StudioVoiceAssistant-BbtyoJW0.js`)",
        encoding="utf-8",
    )
    monkeypatch.setattr(react_shell_module, "_react_static_dir", lambda: react_root)
    react_shell_module._INLINE_ENTRY_CACHE.clear()

    rewritten = react_shell_module._inline_react_entry_code("assets/index.js")

    assert "import(`/static/react/assets/StudioVoiceAssistant-BbtyoJW0.js`)" in rewritten


def test_react_shell_mobile_sblocca_scroll_e_compatta_card():
    template = Path("web/templates/react_shell.html").read_text(encoding="utf-8")
    css = Path("frontend/src/index.css").read_text(encoding="utf-8")
    shell_source = Path("web/blueprints/react_shell.py").read_text(encoding="utf-8")
    app_source = Path("frontend/src/App.tsx").read_text(encoding="utf-8")

    assert '<html lang="it" class="react-shell-document">' in template
    assert "window.__IUSENTRA_INLINE_REACT_ENTRY__ = true;" in template
    assert 'data-iusentra-react-entry="{{ react_assets.entry_file }}?v={{ app_version }}"' in template
    assert "{{ react_assets.inline_entry_code | safe }}" in template
    assert '<script type="module" src="{{ js_file }}?v={{ app_version }}"' in template
    assert "iusentraEntryScript = 'loaded'" in template
    assert "iusentraEntryScript = 'error'" in template
    assert "onload=" not in template and "onerror=" not in template
    assert "window.__IUSENTRA_REACT_BOOTSTRAP_STATE__" in template
    assert "entrySource()" in template
    assert "retryEntryUrl()" in template
    assert "iu_boot_retry" in template
    assert "data-last-error" in template
    assert "Interfaccia non avviata" in template
    assert "Failed to fetch dynamically imported module" not in template
    assert "def _inline_react_entry_code" in shell_source
    assert 'from"./' in shell_source
    assert 'import("./' in shell_source
    assert 'import(`./' in shell_source
    assert "def _global_manifest_css" in shell_source
    assert 'manifest.get("style.css")' in shell_source
    assert "body.react-shell-page .iu-shell" in css
    assert "overflow-y:auto!important" in css
    assert ".iu-metrics{\n    grid-template-columns:repeat(2,minmax(0,1fr));" in css
    assert ".iu-metric{\n    min-height:74px;" in css
    assert "document.querySelector('#iu-mobile-links a.active')?.scrollIntoView({ behavior: 'smooth', block: 'nearest', inline: 'center' })" in app_source
    assert "},[embeddedViewer,mobileNavCollapsed,routeKey])" in app_source


def test_react_sidebar_contiene_navigazione_enterprise_completa():
    source = Path("frontend/src/App.tsx").read_text(encoding="utf-8")
    css = Path("frontend/src/index.css").read_text(encoding="utf-8")

    for label in (
        "Recenti",
        "Calendario",
        "Nuovo Appuntamento",
        "Ore lavorate",
        "Tutti i Fascicoli",
        "Nuovo Fascicolo",
        "Cartelle Condivise",
        "Nuovo SMS o WhatsApp",
        "Prepara l’udienza",
        "Tutti i depositi telematici",
        "Guida firma digitale",
        "Parcelle e Fatture",
        "Preventivi e Incarichi",
        "Cerca norme, sentenze e prassi",
        "Sfoglia codici e leggi",
        "Chiedi a Lex",
        "Collega Google o Outlook",
        "Profili e Permessi",
        "Importa pratiche",
        "Registro attività degli utenti",
        "Privacy: registro dei trattamenti",
    ):
        assert label in source

    assert ".iu-nav-section__head" in css
    assert ".iu-sidebar__nav{min-height:0;overflow-x:hidden;scrollbar-width:thin" in css
    assert "overflow-x:hidden;" in css
    assert ".iu-sidebar{\n  overflow-x:hidden;" in css
    assert ".iu-nav-link:hover{\n  transform:none;" in css
    assert "overflow-wrap:anywhere;" in css
    legacy_css = Path("web/static/scss/app.scss").read_text(encoding="utf-8")
    assert "#sidebar .sb-scroll {\n  overflow-x: hidden;" in legacy_css
    assert "#sidebar .sb-link,\n#sidebar .sb-link:hover {\n  transform: none;" in legacy_css
    assert "useState<string | null>(activeSectionId)" in source
    assert "openSectionId === section.id" in source
    assert "setOpenSectionId(current=>current===id?null:id)" in source
    assert "onCloseMobile" in source
    assert "onNavigate={onCloseMobile}" in source
    assert "mobileOpen ? 'Chiudi menu'" in source
    assert "{ label: 'Priorità dello studio', icon: Sparkles, href: '/workspace-intelligente' }" in source
    assert "{ label: 'Nuovo Appuntamento', icon: CirclePlus, href: '/agenda/nuovo' }" in source
    assert "{ label: 'Prepara l’udienza', icon: Building2, href: '/wizard-pro/' }" in source
    assert ".iu-sidebar.iu-sidebar--mobile-open .iu-sidebar__toggle" in css
    assert "@media(min-width:821px) and (max-width:1180px)" in css
    assert ".iu-sidebar:not(.iu-sidebar--mobile-open){display:flex}" in css
    assert "@media(max-width:820px)" in css
    assert "AppErrorBoundary" in source
    assert ".iu-react-error" in css


def test_nav_legacy_allineata_react_senza_nascondere_sidebar():
    base = Path("web/templates/base.html").read_text(encoding="utf-8")
    settings_scss = Path("web/static/scss/pages/_settings.scss").read_text(encoding="utf-8")
    compiled_css = Path("web/static/css/app.css").read_text(encoding="utf-8")

    assert 'data-nav-surface="react-aligned-legacy"' in base
    for label in (
        "Servizi Telematici",
        "Tutti i depositi telematici",
        "Civile: PolisWeb e PST",
        "Penale: portale PDP",
        "Amministrativo: PAT (TAR)",
        "Tributario: PTT",
        "Uffici giudiziari e loro PEC",
        "Controlli prima del deposito",
        "Guida firma digitale",
        "Studio",
        "Parcelle e Fatture",
        "Preventivi e Incarichi",
        "Calcolo compensi forensi",
        "Editor di atti e documenti",
        "Scrivi su foglio bianco",
        "Atti da modello",
        "Statistiche",
        "Cerca norme, sentenze e prassi",
        "Archivio sentenze per corte",
        "Strumenti Forensi",
        "Strumenti Operativi",
        "Sito Web Studio",
        "Notifiche",
        "Pagamenti",
        "Backup",
        "Impostazioni Studio",
        "Collega Google o Outlook",
        "Amministrazione",
        "Utenti",
        "Profili e Permessi",
        "Registro attività degli utenti",
        "Database",
        "Privacy: registro dei trattamenti",
    ):
        assert label in base

    assert "request.blueprint in ('fatturazione'" in base
    assert "'impostazioni')" in base
    assert "'impostazioni_calendario')" in base
    for css_source in (settings_scss, compiled_css):
        assert "settings-modern-page) #sidebar" not in css_source
        assert "--sidebar-w: 0px" not in css_source
        assert "settings-modern-page) #app-body" not in css_source


def test_editor_professionale_resta_route_autonoma_distinta_da_redazione_atti():
    app_source = Path("frontend/src/App.tsx").read_text(encoding="utf-8")
    page_source = Path("frontend/src/components/EditorProfessionalePage.tsx").read_text(encoding="utf-8")
    route_gate = Path("web/bootstrap/react_route_gate.py").read_text(encoding="utf-8")
    shell_source = Path("web/blueprints/react_shell.py").read_text(encoding="utf-8")
    manifest = json.loads(Path("tools/react-migration/route-manifest.json").read_text(encoding="utf-8"))

    assert re.search(r"\{[^{}]*group: 'documenti'[^{}]*label: 'Editor di atti e documenti', icon: FilePenLine, href: '/editor-professionale\?modalita=editor'[^{}]*\}", app_source)
    assert re.search(r"\{[^{}]*group: 'documenti'[^{}]*label: 'Atti da modello', icon: FilePenLine, href: '/redazione-atti'[^{}]*\}", app_source)
    assert "const isEditorProfessionalePage = (routeKey === '/documenti' || routeKey === '/editor-professionale') && !isNewDocumentEditorPage" in app_source
    assert "const isDocumentEditorPage = isNewDocumentEditorPage ||" in app_source
    assert "isEditorProfessionalePage?<EditorProfessionalePage/>" in app_source
    assert re.search(r"\{[^{}]*group: 'documenti'[^{}]*label: 'Scrivi su foglio bianco', icon: FilePenLine, href: '/template-atti/editor'[^{}]*\}", app_source)
    assert 'href="/editor-professionale?modalita=editor" tone="primary"' in page_source
    assert 'href="/redazione-atti" tone="neutral"' in page_source
    assert 'title="Documenti"' in page_source
    assert '"/editor-professionale"' in route_gate
    assert '("/editor-professionale", "src/components/EditorProfessionalePage.tsx")' in shell_source
    editor_entry = next((entry for entry in manifest["routes"] if entry.get("route") == "/editor-professionale"), None)
    assert editor_entry is not None
    assert editor_entry["status"] == "react_operational_full"
    assert editor_entry["targetComponent"] == "frontend/src/components/EditorProfessionalePage.tsx"


def test_react_blocco_finale_studio_admin_completo():
    app_source = Path("frontend/src/App.tsx").read_text(encoding="utf-8")
    module_source = Path("frontend/src/studioModuleData.ts").read_text(encoding="utf-8")
    page_source = Path("frontend/src/components/StudioModulePage.tsx").read_text(encoding="utf-8")
    page_css = Path("frontend/src/components/StudioModulePage.css").read_text(encoding="utf-8")
    contracts = Path("frontend/scripts/check-react-contracts.mjs").read_text(encoding="utf-8")
    final_routes = Path("web/bootstrap/react_final_block_routes.py").read_text(encoding="utf-8")

    expected_routes = (
        "/studio",
        "/fatturazione",
        "/fatturazione/nuova",
        "/preventivi",
        "/preventivi/nuovo",
        "/preventivi/wizard",
        "/preventivi/conferimento/nuovo",
        "/compensi-forensi",
        "/documenti",
        "/editor-professionale",
        "/redazione-atti",
        "/template-atti/catalogo",
        "/template-atti/nuovo",
        "/portali/pst/acquisizione",
        "/statistiche",
        "/ricerca-legale",
        "/legal-intelligence/news",
        "/legal-intelligence/mediazione",
        "/giurisprudenza",
        "/giurisprudenza/nuova",
        "/strumenti-legali",
        "/strumenti-operativi",
        "/timesheet",
        "/cartelle-condivise",
        "/sito-studio",
        "/sito-studio/builder",
        "/sito-studio/contatti",
        "/notifiche-whatsapp",
        "/incassi-pagamenti",
        "/backup",
        "/impostazioni-studio",
        "/sincronizzazione-calendari",
        "/amministrazione",
        "/importa-pratiche",
        "/importa-pratiche-studio-telematico",
        "/utenti",
        "/utenti/nuovo",
        "/profili",
        "/registro-attivita",
        "/audit",
        "/admin/osservabilita",
        "/admin/database",
        "/registro-gdpr",
        "/privacy/registro/nuovo",
    )
    for route in expected_routes:
        assert route in module_source

    for label in (
        "Studio",
        "Parcelle e Fatture",
        "Preventivi e Incarichi",
        "Calcolo compensi forensi",
        "Documenti",
        "Editor di atti e documenti",
        "Atti da modello",
        "Importa pratica da PST",
        "Statistiche",
        "Cerca norme, sentenze e prassi",
        "Archivio sentenze per corte",
        "Strumenti Forensi",
        "Strumenti Operativi",
        "Ore lavorate",
        "Cartelle Condivise",
        "Sito Studio",
        "Notifiche",
        "Incassi e Pagamenti",
        "Backup",
        "Impostazioni Studio",
        "Collega Google o Outlook",
        "Amministrazione",
        "Importa pratiche",
        "Utenti",
        "Profili e Permessi",
        "Registro attività degli utenti",
        "Database",
        "Privacy: registro dei trattamenti",
    ):
        assert label in module_source

    assert "StudioModulePage" in app_source
    assert "isStudioModulePage?<StudioModulePage/>" in app_source
    assert "findStudioModule(route)" in app_source
    assert "render_react_shell_response" not in final_routes
    assert "Nessuna rotta finale viene registrata qui" in final_routes
    assert "iusentra:open-floating-lex" in page_source
    assert "iusentra:lex-context" in page_source
    assert "_legacy=1" not in module_source
    assert "clean.length > best.length" in module_source
    assert "href: legacy('/fatturazione" not in module_source
    assert "href: legacy('/preventivi" not in module_source
    assert "href: legacy('/utenti" not in module_source
    assert "legacy(" not in module_source
    assert "/lex-operativo" not in module_source
    assert "href: '/portali/pst/acquisizione'" in module_source
    assert "href: '/portali/pst/acquisizione#checklist-operativa'" in module_source
    assert "href: '/impostazioni#dati-studio'" in module_source
    assert "href: '/impostazioni?tab=pec'" in module_source
    assert "href: '/impostazioni?tab=firma'" in module_source
    assert "href: '/impostazioni?tab=ai'" in module_source
    assert "anchorForCard" in page_source
    assert "handleActivateCard" in page_source
    assert "isSameModuleHref" in page_source
    assert 'id="funzione-operativa"' in page_source
    assert 'className="iu-content iu-tools-module"' in page_source
    assert 'className="iu-content iu-studio-module"' not in page_source
    assert "window.history.pushState" in page_source
    assert "scrollIntoView({ behavior: 'smooth', block: 'center' })" in page_source
    assert "data-pct-ai-drag-handle" in Path("web/templates/components/pct_ai_widget.html").read_text(encoding="utf-8")
    assert "iusentra:open-floating-lex" in Path("web/static/js/pct-lex-assistant.js").read_text(encoding="utf-8")
    assert ".iu-sm-cards" in page_css
    assert ".iu-tools-module{" in page_css
    assert ".iu-studio-module{" not in page_css
    assert ".iu-sm-card.is-selected" in page_css
    assert ".iu-sm-focus" in page_css
    assert ".iu-sm-hero aside{\n    display:none;" in page_css
    assert "clamp(" not in page_css
    assert "letter-spacing:-" not in page_css
    assert "studioModuleData" in contracts


def test_react_firma_documento_profonda_non_degrada_a_dettaglio_generico():
    source = Path("frontend/src/components/FascicoliPage.tsx").read_text(encoding="utf-8")
    css = Path("frontend/src/components/FascicoliPage.css").read_text(encoding="utf-8")
    signature_routes = Path("web/bootstrap/fascicoli_signature_routes.py").read_text(encoding="utf-8")
    gate_source = Path("web/bootstrap/react_route_gate.py").read_text(encoding="utf-8")

    assert 'kind: \'signature\'' in source
    assert "parts[1] === 'documenti' && parts[3] === 'firma'" in source
    assert "return <SignaturePage id={route.id} documentId={route.documentId}/>" in source
    assert "window.__IUSENTRA_LOCAL_SIGNER_URL__" in source
    assert "http://127.0.0.1:27272" in source
    assert "http://localhost:27272" in source
    assert "localSignerCandidateBaseUrls" in source
    assert "localSignerEndpoint('/ping')" in source
    assert "localSignerEndpointForStatus('/firma', localSigner)" in source
    assert "token_probe_fresh" in source
    assert "riavvio_signer_consigliato" in source
    assert "Dispositivo di firma rilevato, riallineamento automatico" in source
    assert "localSignerCanSign" in source
    assert "localSignerOutdated" in source
    assert "Il PIN comparirà solo quando il dispositivo sarà pronto." in source
    assert "LOCAL_SIGNER_RESTART_URI = 'iusentra-local-signer://restart'" in source
    assert "LOCAL_SIGNER_UPDATE_URI = 'iusentra-local-signer://update'" in source
    assert "href={LOCAL_SIGNER_RESTART_URI}" in source
    assert "Riallinea automaticamente" in source
    assert "Se il browser chiede conferma" not in source
    assert "localSignerEndpoint('/diagnosi')" in source
    assert "visible_signature_mode: visibleSignatureMode" in source
    assert "visible_signature_place: visibleSignaturePlace" in source
    assert "visible_signature_datetime_mode: visibleSignatureDatetimeMode" in source
    assert "form.append('visible_signature_mode', visibleSignatureMode)" in source
    assert "form.append('visible_signature_place', visibleSignaturePlace)" in source
    assert "form.append('visible_signature_datetime_mode', visibleSignatureDatetimeMode)" in source
    assert 'name="visible_signature_mode" value={visibleSignatureMode}' in source
    assert 'name="visible_signature_place" value={visibleSignaturePlace}' in source
    assert 'name="visible_signature_datetime_mode" value={visibleSignatureDatetimeMode}' in source
    assert "Data e orario nel timbro" in source
    assert "Luogo firma" in source
    assert "basso_sinistra" in source
    assert "basso_destra" in source
    assert "Attenzione: documento già firmato." in source
    assert "confirm_resign" in source
    assert "alreadySigned && !confirmResign" in source
    assert '<JsonPostForm className="iu-fas-signature-form" action={firmaUrl} encType="multipart/form-data">' in source
    assert "/api/fascicoli/${encodedId}/documenti/${encodedDocId}/info-firma" in source
    assert 'methods=["GET", "POST"]' in signature_routes
    assert "requires_confirm_resign" in signature_routes
    assert 'render_react_shell_response(f"fascicoli/{id_fasc}/documenti/{id_doc}/firma")' in signature_routes
    assert 'lower.startswith("/fascicoli/") and "/wizard/" in lower' in gate_source
    assert ".iu-fascicolo-signature-page" in css
    assert ".iu-fas-signature-grid" in css
    assert ".iu-fas-signer-actions" in css
    assert ".iu-fas-resign-confirm" in css


def test_react_blocco_finale_route_reali_e_alias_storici(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)

    with app.test_client() as client:
        _login(client)
        operational_routes = (
            ("/studio", "Accesso ai portali", True),
            ("/fatturazione/", "Fatturazione", False),
            ("/fatturazione/nuova", "Nuova parcella", False),
            ("/preventivi/", "Preventivi e Incarichi", False),
            ("/preventivi/nuovo", "Nuovo Preventivo", False),
            ("/preventivi/conferimento/nuovo", "Conferimento", False),
            ("/tariffario", "Tariffario Forense", False),
            ("/compensi-forensi", "Tariffario Forense", True),
            ("/documenti", "Documenti", True),
            ("/editor-professionale", "Editor professionale", True),
            ("/template-atti/editor", "Documento libero", True),
            ("/redazione-atti", "Redazione Atti", True),
            ("/template-atti/catalogo", "Catalogo Atti", False),
            ("/portali/pst/acquisizione", "Importa pratica da PST", False),
            ("/statistiche/", "Statistiche Studio", False),
            ("/giurisprudenza/", "Archivio Giurisprudenza", False),
            ("/strumenti-legali/", "Strumenti Forensi", False),
            ("/strumenti-operativi", "Strumenti Operativi", True),
            ("/sito-studio/", "Sito Studio", False),
            ("/sito-studio/builder", "Sito Studio", False),
            ("/sito-studio/redazione-ai", "Sito Studio", False),
            ("/notifiche-whatsapp", "WhatsApp", True),
            ("/incassi-pagamenti", "Incassi", True),
            ("/impostazioni-studio", "Impostazioni", True),
            ("/sincronizzazione-calendari", "Sincronizzazione", True),
            ("/utenti", "Utenti", False),
            ("/profili", "Profili", False),
            ("/registro-attivita", "Registro", True),
        )
        for route, marker, follow_redirects in operational_routes:
            response = client.get(route, follow_redirects=True)
            assert response.status_code == 200, route
            html = response.get_data(as_text=True)
            if "IUSENTRA - React Shell" in html:
                assert 'id="root"' in html
            else:
                assert marker in html

        wizard_react = client.get("/preventivi/wizard?id_cliente=&from_page=")
        assert wizard_react.status_code == 200
        wizard_html = wizard_react.get_data(as_text=True)
        assert "IUSENTRA - React Shell" in wizard_html
        assert 'id="root"' in wizard_html

        for route in ("/privacy/registro", "/privacy/registro/nuovo", "/registro-gdpr", "/admin/database"):
            response = client.get(route, follow_redirects=True)
            assert response.status_code == 200, route
            html = response.get_data(as_text=True)
            assert "IUSENTRA - React Shell" in html
            assert 'id="root"' in html

        for route in (
            "/fatturazione/?_legacy=1",
            "/fatturazione/nuova?_legacy=1",
            "/preventivi/?_legacy=1",
            "/preventivi/nuovo?_legacy=1",
            "/preventivi/wizard?_legacy=1",
            "/preventivi/conferimento/nuovo?_legacy=1",
            "/tariffario?_legacy=1",
            "/timesheet?_legacy=1",
            "/portali/pst/acquisizione?_legacy=1",
            "/statistiche/?_legacy=1",
            "/ricerca-legale/news?_legacy=1",
            "/ricerca-legale/mediazione?_legacy=1",
            "/giurisprudenza/nuova?_legacy=1",
            "/sito-studio/builder?_legacy=1",
            "/sito-studio/contatti?_legacy=1",
            "/sito-studio/redazione-ai?_legacy=1",
            "/template-atti/catalogo?_legacy=1",
            "/template-atti/nuovo?_legacy=1",
            "/notifiche/?_legacy=1",
            "/utenti/nuovo?_legacy=1",
            "/audit?_legacy=1",
            "/privacy/registro/nuovo?_legacy=1",
            "/backup?_legacy=1",
            "/admin/database?_legacy=1",
        ):
            response = client.get(route)
            assert response.status_code == 200, route
            assert 'id="root"' in response.get_data(as_text=True), route

        for route in ("/strumenti-legali/?tool=contributo_unificato&_legacy=1", "/strumenti-legali/?tool=onorari_forensi&_legacy=1"):
            solo_react = client.get(route)
            assert solo_react.status_code == 200, route
            assert "IUSENTRA - React Shell" in solo_react.get_data(as_text=True), route

        condivisioni_react = client.get("/cartelle-condivise?_legacy=1")
        assert condivisioni_react.status_code == 200
        assert "IUSENTRA - React Shell" in condivisioni_react.get_data(as_text=True)

        legacy_alias = client.get("/legal-intelligence/news?_legacy=1")
        assert legacy_alias.status_code == 301
        assert legacy_alias.headers["Location"].endswith("/ricerca-legale/news?_legacy=1")

        shortcut = client.get("/polisWeb/acquisizione?_legacy=1")
        assert shortcut.status_code in {302, 303}
        assert shortcut.headers["Location"].endswith("/portali/pst/acquisizione?_legacy=1")

        for route in (
            "/statistiche/api/produttivita?_legacy=1",
            "/statistiche/api/depositi-trend?_legacy=1",
        ):
            response = client.get(route)
            assert response.status_code == 200, route
            assert response.is_json
            assert "IUSENTRA - React Shell" not in response.get_data(as_text=True)


def test_statistiche_react_full_non_espone_fallback_legacy(tmp_path: Path):
    app = _app(tmp_path)
    client = app.test_client()

    response = client.get("/api/v1/ui/statistiche", headers={"X-API-Key": "react-test-key"})
    payload = response.get_json()
    manifest = json.loads(Path("tools/react-migration/route-manifest.json").read_text(encoding="utf-8"))
    entry = next(item for item in manifest["routes"] if item["route"] == "/statistiche")
    route_sources = "\n".join(
        Path(path).read_text(encoding="utf-8")
        for path in (
            "frontend/src/components/StatistichePage.tsx",
            "frontend/src/statisticheData.ts",
            "web/services/react_statistiche_bridge.py",
        )
    )

    assert response.status_code == 200
    assert payload["contracts"]["mock_fallback"] is False
    assert payload["contracts"]["writes"] == "none"
    assert entry["status"] == "react_operational_full"
    assert entry["unlockFromGate"] is True
    assert "/statistiche?_legacy=1" not in route_sources
    assert all("_legacy=1" not in action.get("href", "") for action in payload["actions"])


def test_blocco_telematico_separa_le_rotte_tecniche_dalle_pagine_react():
    from web.bootstrap.react_route_gate import _PORTALI_SOTTOPERCORSI_FLASK, _REACT_TELEMATICO_ACQUISITION_PATHS

    assert {"/applicazioni", "/checklist", "/polisweb", "/portali"} <= set(_PORTALI_SOTTOPERCORSI_FLASK)
    assert _REACT_TELEMATICO_ACQUISITION_PATHS == {
        "/portali/pst/acquisizione", "/portali/pdp/acquisizione",
        "/portali/pat/acquisizione", "/portali/ptt/acquisizione", "/portali/sigit/acquisizione",
    }


def test_react_ui_pack_componenti_token_e_array_operativi():
    app_source = Path("frontend/src/App.tsx").read_text(encoding="utf-8")
    data_source = Path("frontend/src/data.ts").read_text(encoding="utf-8")
    component_source = Path("frontend/src/components/dashboard.tsx").read_text(encoding="utf-8")
    css = Path("frontend/src/index.css").read_text(encoding="utf-8")
    tokens = Path("frontend/src/design-system/tokens.ts").read_text(encoding="utf-8")

    for component in ("Panel", "KpiCard", "DossierCard", "SourceCard", "Badge", "Button"):
        assert f"function {component}" in component_source
        assert component in app_source or component in component_source

    assert "export type Dossier" in data_source
    assert "export type Source" in data_source
    assert "dossiers: asDossiers(payload)" in data_source
    assert "sources: asSources(payload, dashboard)" in data_source
    assert "@media(max-width:980px)" in css
    assert "--iu-space-4" in css
    assert "--iu-radius-md" in css
    assert "--iu-shadow-drawer" in css
    assert "spacing:" in tokens
    assert "typography:" in tokens


def test_react_ricerca_studio_e_pagina_separata_senza_mock():
    app_source = Path("frontend/src/App.tsx").read_text(encoding="utf-8")
    search_component = Path("frontend/src/components/RicercaStudioPage.tsx").read_text(encoding="utf-8")
    search_data = Path("frontend/src/searchData.ts").read_text(encoding="utf-8")
    css = Path("frontend/src/index.css").read_text(encoding="utf-8")

    assert "/global-search" in app_source
    assert "isSearchPage?<RicercaStudioPage" in app_source
    assert "Centro operativo di oggi" not in app_source
    assert "mockResults" not in search_component
    assert "searchStudio(" in search_data
    assert "/api/global-search" in search_data
    assert "reindexStudioSearch" in search_data
    assert "Frecce, Invio ed Esc" in search_component
    assert "ArrowDown" in search_component
    assert ".iu-search-page" in css
    assert "@media(max-width:720px)" in css


def test_react_agenda_pagina_separata_collegata_nav_e_api():
    app_source = Path("frontend/src/App.tsx").read_text(encoding="utf-8")
    agenda_page = Path("frontend/src/components/AgendaPage.tsx").read_text(encoding="utf-8")
    # Agenda come ruolo dello studio (05/11/2026, approvata dall'avvocato): viste e scheda di lavorazione in features/agenda/ruolo.
    agenda_ruolo = Path("frontend/src/features/agenda/ruolo/AgendaRuolo.tsx").read_text(encoding="utf-8")
    agenda_ruolo_model = Path("frontend/src/features/agenda/ruolo/agendaRuoloModel.ts").read_text(encoding="utf-8")
    agenda_scheda = Path("frontend/src/features/agenda/ruolo/AgendaScheda.tsx").read_text(encoding="utf-8")
    agenda_data = Path("frontend/src/agendaData.ts").read_text(encoding="utf-8")
    email_data = Path("frontend/src/emailData.ts").read_text(encoding="utf-8")
    floating_lex = Path("frontend/src/components/FloatingLex.tsx").read_text(encoding="utf-8")
    css = Path("frontend/src/index.css").read_text(encoding="utf-8")
    design_css = Path("frontend/src/styles/iusentra-design-system.css").read_text(encoding="utf-8")

    assert "/agenda" in app_source
    assert "isAgendaPage?<AgendaPage/>" in app_source
    assert "{ label: 'Calendario', icon: CalendarDays, href: '/agenda' }" in app_source
    assert "AgendaPage" in agenda_page
    assert "getAgendaPage" in agenda_data
    assert "/api/v1/ui/agenda" in agenda_data
    # La superficie React usa soltanto l'API governata: un errore non deve
    # riaprire la lettura legacy o trasformarsi in un elenco vuoto riuscito.
    assert "/api/v1/agenda" not in agenda_data
    assert "if (!response.ok) throw new Error" in agenda_data
    assert "payload.ok === false" in agenda_data
    assert "fetchAgendaEndpoint('/api/v1/ui/agenda'" in agenda_data
    assert "moveEventToDay" in agenda_data
    assert "moveEventToDateTime" in agenda_data
    assert "agendaRange" in agenda_data
    assert "createAppointmentHref" in agenda_page
    assert "onCreateSlot" in agenda_page
    assert "iu-ag-slot" in agenda_ruolo
    assert "iu-ruolo-mese" in agenda_ruolo
    assert "document.body.classList.toggle('iu-agenda-planner-expanded', plannerExpanded)" in agenda_page
    assert "timeline: 'Elenco'" in agenda_page
    assert "giorniConImpegni(days)" in agenda_ruolo
    assert "function NewAgendaMenu" in agenda_page
    assert "function AgendaDeleteAction" in agenda_page
    assert "Confermi l'eliminazione?" in agenda_page
    assert "<CalendarClock size={15}/>Rinvia" in agenda_page
    assert "giornoEsteso(day.iso)" in agenda_ruolo
    assert "<span>{event.date} - {event.timeLabel}</span>" not in agenda_page
    assert ".iu-ag-event.is-late .iu-ag-event__tooltip" in css
    assert "function agendaSubjectLine(event: AgendaEvent)" in agenda_page
    assert "const contextParts = [event.client, event.matter]" in agenda_page
    assert "function initialAgendaView(): AgendaView" in agenda_page
    assert "function initialAgendaKind(): AgendaKind" in agenda_page
    assert "window.history.replaceState(window.history.state, '', nextHref)" in agenda_page
    assert "params.set('vista', view)" in agenda_page
    assert "params.set('data', toDateKey(anchorDate))" in agenda_page
    assert "renderClusterEventList('inline')" not in agenda_page
    assert "Visualizza fonte" in agenda_page
    assert "agendaSourceLabel(event.source, event)" in agenda_page
    assert "event?.sourceKind === 'pec' || event?.sourceHref?.includes('/email/')" in agenda_page
    assert "title={`Apri origine: ${event.sourceLabel || 'fonte originaria'}`}" in agenda_page
    assert "onClick={() => onOpenSource(event)}" in agenda_page
    source_modal = Path("frontend/src/components/SourceDocumentModal.tsx").read_text(encoding="utf-8")
    operational_modal = Path("frontend/src/components/OperationalModal.tsx").read_text(encoding="utf-8")
    assert "SourceDocumentModal" in source_modal
    assert "parsed.pathname.startsWith('/api/v1/ui/email/source/')" in source_modal
    assert "parsed.searchParams.set('viewer', 'mobile')" in source_modal
    # I comandi finestra sono condivisi dal lettore con tutti i pannelli.
    window_state = Path("frontend/src/components/ManagedWindowState.tsx").read_text(encoding="utf-8")
    assert "<OperationalModal" in source_modal
    assert "<WindowControls" in operational_modal
    assert "managed.toggleExpanded" in operational_modal
    assert "'Ripristina' : 'Ingrandisci'" in window_state
    assert "Caricamento documento…" in source_modal
    assert "Documento non visualizzabile nel lettore." in source_modal
    assert "parsed.pathname.includes('/documenti/')" in source_modal
    assert "parsed.pathname.startsWith('/email/messaggio/')" in source_modal
    assert "parsed.pathname.startsWith('/email-ordinaria/messaggio/')" in source_modal
    assert "parsed.pathname.includes('/allegato/')" in source_modal
    assert "preview && mobile" not in source_modal
    assert "source.kind === 'documento'" not in source_modal
    assert "matchMedia('(max-width: 900px)')" not in source_modal
    assert "prewarmSourceDocument" not in source_modal
    assert "await response.text()" not in source_modal
    assert "parsed.pathname.startsWith('/email')" in source_modal
    assert "source.kind === 'pec' || parsed.pathname.startsWith('/email')" not in source_modal
    assert "sourceIframeSandbox" in source_modal
    assert "normalizedPath === '/email'" in source_modal
    assert "normalizedPath === '/email-ordinaria'" in source_modal
    assert "normalizedPath.startsWith('/email/messaggio/')" in source_modal
    assert "normalizedPath.startsWith('/email-ordinaria/messaggio/')" in source_modal
    assert "normalizedPath.startsWith('/api/v1/ui/email/source/')" in source_modal
    assert "normalizedPath.includes('/documenti/') && normalizedPath.includes('/visualizza')" in source_modal
    assert "Usa “Apri originale” o “Scarica”" in source_modal
    assert "'allow-downloads allow-same-origin allow-scripts allow-top-navigation-by-user-activation allow-popups allow-popups-to-escape-sandbox'" in source_modal
    assert "'allow-downloads allow-scripts'" in source_modal
    assert "sandbox={sourceIframeSandbox(viewerHref)}" in source_modal
    assert 'referrerPolicy="no-referrer"' in source_modal
    assert "role=\"dialog\"" in operational_modal
    # Finestre simultanee: il pannello non rende inaccessibili gli altri.
    assert "aria-modal=\"false\"" in operational_modal
    assert "onPointerDownCapture={() => { managed.activate();" in operational_modal
    assert "closeOnEscape" in operational_modal
    assert "modalStack.at(-1)" in operational_modal
    assert "openAgendaDetail" in agenda_page
    assert "onOpen={openAgendaDetail}" in agenda_page and "<AgendaScheda" in agenda_page
    assert "sourceHref" in agenda_data
    assert ".iu-ag-event__cluster-list" in css
    assert ".iu-ag-event__cluster-list--inline" in css
    email_page = Path("frontend/src/components/EmailPecPage.tsx").read_text(encoding="utf-8")
    assert "currentPecAuditSelectionId" in email_page
    assert "item.pecAudit?.id === auditId" in email_page
    assert "function EmailSourceView" in email_page
    assert "SourceDocumentModal" in email_page
    assert "setAttachmentSource(viewerSource)" in email_page
    assert 'target="_blank" rel="noreferrer">Visualizza' not in email_page
    detail_request = Path("frontend/src/emailDetailRequest.ts").read_text(encoding="utf-8")
    assert "import { fetchMailboxDetailJson } from './emailDetailRequest'" in email_data
    assert "fetchMailboxDetailJson(`/api/pec/messages/${encodeURIComponent(pecId)}/source`, true)" in email_data
    assert "new Set([423, 429, 500, 503])" in detail_request
    assert "sourceRetryStatuses.has(response.status)" in detail_request
    assert "const attempts = sourceRetry ? 3 : 1" in detail_request
    assert "if (response.status === 404) return null" in detail_request
    assert "throw new Error(failure)" in detail_request
    assert ".find(Boolean) || ''" in email_data
    assert "[parsed.body_text, parsedBody.text, parsedBody.html_text]" in email_data
    assert "pec-audit:${auditId}" in email_page
    assert "get('embed') === 'source'" in email_page
    assert "n === 1 ? '1 impegno'" in agenda_ruolo_model
    assert ".iu-ag-event__content{display:grid;grid-template-columns:minmax(0,1fr);grid-auto-flow:row" in css
    assert ".iu-ag-highlight{" in css
    assert ".iu-source-document-reader__state" in css
    assert ".iu-ag-source-modal__box--fullscreen" in css
    # Una sola scheda: a lato dopo il calendario, oppure nella finestra su schermo stretto.
    assert agenda_page.count("<AgendaScheda ") == 1
    assert agenda_page.index('className="iu-ruolo-vista"') < agenda_page.index("{!schedaSovrapposta ? scheda : null}")
    assert "{schedaSovrapposta && detailPreview ? (" in agenda_page
    assert 'boxClassName="iu-agenda-scheda-sovrapposta" onClose={chiudiSchedaAgenda}>\n          {scheda}' in agenda_page
    assert ".iu-agenda-page>.iu-ag-kpis{order:2}" in css
    assert ".iu-agenda-page>.iu-ag-planner{order:3}" in css
    assert ".iu-agenda-page>.iu-ag-lower-grid{order:4}" in css
    assert ".iu-agenda-page.iusentra-route-sequence>.iu-ag-lower-grid[data-iusentra-sequence-slot]" in css
    assert ".iu-agenda-page.iusentra-route-sequence>.iu-ag-kpis[data-iusentra-sequence-slot]" in css
    assert ".iu-agenda-page.iusentra-route-sequence>.iu-ag-kpis[data-iusentra-sequence-slot]{\n  order:60!important" in css
    assert ".iu-agenda-page.iusentra-route-sequence>.iu-ag-planner[data-iusentra-sequence-slot]{\n  order:70!important" in css
    assert ".iu-agenda-page.iusentra-route-sequence>.iu-ag-lower-grid[data-iusentra-sequence-slot]{\n  order:80!important" in css
    assert "iu-ruolo-segno--remoto" in agenda_ruolo and "Collegamento all’udienza" in agenda_scheda
    assert ".iu-ag-event__remote-note" in css
    assert "/api/agenda/${encodeURIComponent(event.id)}/sposta" in agenda_page
    assert "messageReminderHref" in agenda_page
    assert "linkedDeadlineHref" in agenda_page
    assert "slice(0, 12)" in agenda_page
    assert 'action="/timesheet/nuovo"' in agenda_page
    assert "iusentra:open-floating-lex" in agenda_page
    assert 'href="/timesheet"' not in agenda_page
    assert ('href="/le' + 'x?context=agenda"') not in agenda_page
    assert "IUSENTRA_LEX_CONTEXT" in floating_lex
    assert "iusentra:lex-context" in floating_lex
    assert "return null" in floating_lex
    assert "const openMobileLex = () => {" in app_source
    assert "mobileFullscreen: true" in app_source
    assert 'className="iu-mobile__lex"' in app_source
    assert ".iu-agenda-page" in css
    assert ".iu-ag-slot" in css
    assert ".iu-ag-week--month" in css
    assert ".iu-ag-planner:fullscreen" in css
    assert ".iu-ag-planner.is-expanded:not(:fullscreen)" in css
    assert ".iu-ag-planner{display:grid;grid-template-columns:minmax(0,1fr);gap:12px;width:100%;min-width:0}" in css
    assert "body.iu-agenda-planner-expanded .iu-topbar" in css
    assert "body.iu-agenda-planner-expanded .iu-ag-planner.is-expanded .iu-ag-inspector.iusentra-route-rail" in css
    assert "display:none!important" in css
    assert "@media(max-height:850px) and (min-width:921px)" in css
    assert ".iu-ag-layout{grid-template-columns:1fr}" in css
    assert ".iu-mobile__lex" in css
    assert ".iu-lex-float{display:none!important}" not in css
    assert "bottom:calc(84px + env(safe-area-inset-bottom,0px))!important" in css
    assert ".iusentra-preset-active .iu-ag-kpis" in design_css
    assert ".iusentra-preset-active .iu-ag-slot" in design_css
    assert "height: 44px;" in design_css
    assert ".iusentra-preset-active .iu-ag-day__body" in design_css
    assert "height: 1056px;" in design_css
    assert "max-width: 100%;" in design_css
    assert "grid-template-columns: repeat(3, minmax(0, 1fr));" in design_css
    assert "@media(max-width:760px)" in css
    assert "prefers-reduced-motion" in css

def test_react_telematico_due_colonne_e_testi_visibili_in_italiano():
    page_source = Path("frontend/src/components/TelematicoPage.tsx").read_text(encoding="utf-8")
    data_source = Path("frontend/src/telematicoData.ts").read_text(encoding="utf-8")
    css = Path("frontend/src/components/TelematicoPage.css").read_text(encoding="utf-8")

    assert "grid-template-columns:repeat(2,minmax(0,1fr));" in css
    assert "grid-row:span 2" not in css
    assert "grid-column:span 2;grid-row:auto" not in css
    assert "<small>attività</small>" in page_source
    assert "item.documentsCount === 1 ? 'documento' : 'documenti'" in page_source
    assert "no scraping" not in page_source.lower()
    assert "warning predeposito" not in page_source.lower()
    assert "formatDateTimeIt" in page_source
    assert "formatItalianDateTime" not in page_source
    assert "displayTelematicLabel" in data_source
    assert "'Import completato'" in data_source
    assert "'Verifica manuale richiesta'" in data_source


def test_react_fascicolo_non_mostra_un_falso_not_found_durante_il_caricamento():
    source = Path("frontend/src/components/FascicoliPage.tsx").read_text(encoding="utf-8")

    inizio = source.index("function DetailPage(")
    source = source[inizio:source.index("function moneyFrom(", inizio)]
    loading_guard = 'if (loading && data.fascicolo.id !== id) return'
    not_found_guard = 'if (!loading && data.notFound) return'
    assert loading_guard in source
    assert 'title="Caricamento fascicolo"' in source
    assert source.index(loading_guard) < source.index(not_found_guard)


def test_react_form_fascicolo_mancante_non_renderizza_form_vuoto():
    page_source = Path("frontend/src/components/FascicoliPage.tsx").read_text(encoding="utf-8")
    data_source = Path("frontend/src/fascicoliData.ts").read_text(encoding="utf-8")

    form_start = page_source.index("function FascicoloFormPage")
    form_source = page_source[form_start: page_source.index("function KvGrid", form_start)]

    assert "if (!loading && data.notFound)" in form_source
    assert "Fascicolo non trovato" in form_source
    assert "Il fascicolo non è disponibile o non hai i permessi per modificarlo." in form_source
    assert form_source.index("if (!loading && data.notFound)") < form_source.index("<JsonPostForm")
    assert "notFound?: boolean" in data_source
    assert "requestError?: string" in data_source
    assert "payload.message" in data_source
    assert "serverMessage || 'Fascicolo non disponibile nella fonte dati corrente.'" in data_source


def test_react_nuovo_appuntamento_pagina_separata_con_backend_operativo():
    app_source = Path("frontend/src/App.tsx").read_text(encoding="utf-8")
    appointment_page = Path("frontend/src/components/NuovoAppuntamentoPage.tsx").read_text(encoding="utf-8")
    appointment_css = Path("frontend/src/components/NuovoAppuntamentoPage.css").read_text(encoding="utf-8")

    assert "/agenda/nuovo" in app_source
    assert "isNewAppointmentPage||isAppointmentEditPage?<NuovoAppuntamentoPage" in app_source
    assert "{ label: 'Nuovo Appuntamento', icon: CirclePlus, href: '/agenda/nuovo' }" in app_source
    assert "const isEditMode = Boolean(editId)" in appointment_page
    assert "const formAction = isEditMode ? `/agenda/${encodeURIComponent(editId)}/modifica` : '/agenda/nuovo'" in appointment_page
    assert "submitFormJson(formAction" in appointment_page
    assert "Salva modifiche" in appointment_page
    assert "params.get('ora')" in appointment_page
    assert "/api/clienti" in appointment_page
    assert "safeJson" in appointment_page
    assert "autocomplete: '1'" in appointment_page
    assert "normaliseClientSuggestion" in appointment_page
    assert "clientSuggestionsFromPayload" in appointment_page
    assert "firstText" in appointment_page
    assert "safeClientMatches" in appointment_page
    assert "Array.isArray(payload)" in appointment_page
    assert "Array.isArray(payload.data)" in appointment_page
    assert "agendaItemsFromPayload" in appointment_page
    assert "romeInstant(asText(item.data_ora))" in appointment_page
    assert "if (itemStart === null) return false" in appointment_page
    assert ".catch(() =>" in appointment_page
    assert "Cliente senza nome" in appointment_page
    assert "/api/agenda?da=" in appointment_page
    assert "toUpperCase" in appointment_page
    assert "Completa titolo" in appointment_page
    assert "Contesto appuntamento pronto per Lex" in appointment_page
    assert ".iu-appointment-page" in appointment_css
    assert ".iu-appt-lex-float" not in appointment_css
    assert "@media(max-width:760px)" in appointment_css


def test_react_clienti_page_collegata_nav_api_e_lex():
    app_source = Path("frontend/src/App.tsx").read_text(encoding="utf-8")
    page_source = Path("frontend/src/components/AnagraficaClientiPage.tsx").read_text(encoding="utf-8")
    data_source = Path("frontend/src/clientiData.ts").read_text(encoding="utf-8")
    cartella_data_source = Path("frontend/src/clientiCartellaData.ts").read_text(encoding="utf-8")
    portal_source = Path("frontend/src/components/ClientPortalPage.tsx").read_text(encoding="utf-8")
    css = Path("frontend/src/components/AnagraficaClientiPage.css").read_text(encoding="utf-8")
    floating_lex = Path("frontend/src/components/FloatingLex.tsx").read_text(encoding="utf-8")
    api_source = Path("web/blueprints/api_v1_react.py").read_text(encoding="utf-8")

    assert "/clienti" in app_source
    assert "isClientiPage?<AnagraficaClientiPage" in app_source
    assert "{ label: 'Elenco clienti', icon: UsersRound, href: '/clienti' }" in app_source
    assert "getClientiPage" in data_source
    assert "/api/v1/ui/clienti" in data_source
    assert '@api_v1_react.get("/clienti")' in api_source
    assert "AnagraficaClientiPage" in page_source
    assert "FloatingLex" in page_source
    assert 'context="clienti"' in page_source
    assert "Senza recapiti" in page_source
    assert "Privacy" in page_source
    assert "Documenti scaduti" in page_source
    assert "ClienteQuickPanel" in page_source
    assert "onContextMenu={(event) => onOpenQuickPanel(event, item)}" in page_source
    assert "getCartellaClientePage(item.id)" in page_source
    assert "Fascicoli cliente" in page_source
    assert "Visualizza fascicoli cliente" in page_source
    assert "Portale clienti" in page_source
    assert "/app/portale-clienti?id_cliente=" in page_source
    assert "/preventivi/nuovo?id_cliente=" in page_source
    assert "navigator.clipboard.writeText" in page_source
    assert "/api/v1/ui/clienti/${encodeURIComponent(idCliente)}/cartella" in cartella_data_source
    assert "data.clientOptions.find((item) => text(item.id) === requestedClientId)" in portal_source
    assert "id_cliente" in portal_source
    assert "IUSENTRA_LEX_CONTEXT" in floating_lex
    assert "iusentra:lex-context" in floating_lex
    assert "return null" in floating_lex
    assert ".iu-clienti-page" in css
    assert ".iu-cli-table" in css
    assert ".iu-cli-quick-panel" in css
    assert ".iu-cli-quick-panel__matters" in css
    assert "width:min(430px, calc(100vw - 24px))" in css
    assert "max-height:min(660px, calc(100dvh - 24px))" in css
    assert "overflow:hidden" in css
    assert "-webkit-line-clamp:2" in css
    assert "grid-template-columns:repeat(2, minmax(170px, 1fr))" in css
    assert "grid-column:1 / -1" in css
    assert "@media(max-width:760px)" in css


def test_react_clienti_cartella_profonda_collegata_route_api_e_card_operative():
    app_source = Path("frontend/src/App.tsx").read_text(encoding="utf-8")
    page_source = Path("frontend/src/components/CartellaClientePage.tsx").read_text(encoding="utf-8")
    data_source = Path("frontend/src/clientiCartellaData.ts").read_text(encoding="utf-8")
    css = Path("frontend/src/components/CartellaClientePage.css").read_text(encoding="utf-8")
    api_source = Path("web/blueprints/api_v1_react.py").read_text(encoding="utf-8")
    route_source = Path("web/bootstrap/clienti_workspace_routes.py").read_text(encoding="utf-8")
    clienti_routes = Path("web/bootstrap/clienti_routes.py").read_text(encoding="utf-8")

    assert "CartellaClientePage" in app_source
    assert "isClientFolderPage?<CartellaClientePage/>" in app_source
    assert "isNewClientPage||isNewSubjectPage||isClientEditPage||isSubjectEditPage?<NuovoClientePage/>" in app_source
    assert '@api_v1_react.get("/clienti/<id_cliente>/cartella")' in api_source
    assert '@api_v1_react.get("/clienti/<id_cliente>/modifica")' in api_source
    assert 'render_react_shell_response(f"clienti/{id_cliente}/cartella")' in route_source
    # Vista classica tolta: nessun rinvio con `_legacy` nelle rotte della cartella.
    assert "_legacy" not in route_source
    assert "redirect(target" not in route_source
    assert 'render_react_shell_response(f"clienti/{id_cliente}")' in clienti_routes
    assert 'render_react_shell_response(f"clienti/{id_cliente}/modifica")' in clienti_routes
    assert "data.actions.newDeadline" in page_source
    assert "data.actions.newMatter" in page_source
    assert "data.actions.newMessage" in page_source
    assert "Faldone cliente (PDF)" in page_source
    assert "?_legacy=1" not in page_source
    assert "FloatingLex" in page_source
    assert "/api/v1/ui/clienti/${encodeURIComponent(idCliente)}/cartella" in data_source
    assert ".iu-cartella-cliente-page" in css
    assert ".iu-cart-actions" in css


def test_react_clienti_bridge_usa_repository_reali(tmp_path: Path):
    app = _app(tmp_path)
    client = app.test_client()
    cliente_repo = GestioneClienti(db_path=app.config["CLIENTI_DB"])
    cliente = cliente_repo.nuovo(
        TipoCliente.PERSONA_FISICA,
        nome="Marco",
        cognome="Moscato",
        codice_fiscale="MSCMRC75E26L063G",
    )
    cliente_repo.aggiorna_recapiti(cliente.id, email="antmm2605@gmail.com", cellulare="+393474940097")

    response = client.get("/api/v1/ui/clienti", headers={"X-API-Key": "react-test-key"})
    payload = response.get_json()

    assert response.status_code == 200
    assert payload["source"] == "repository_reali"
    assert payload["contracts"]["mock_fallback"] is False
    assert payload["contracts"]["read_only"] is False
    assert payload["contracts"]["writes"] == "operational_routes"
    assert payload["contracts"]["route_owner"] == "react_shell"
    assert payload["summary"]["total"] >= 1
    assert payload["items"][0]["name"] == "Moscato Marco"
    assert payload["items"][0]["type"] == "pf"
    assert payload["items"][0]["email"] == "antmm2605@gmail.com"
    assert payload["items"][0]["phone"] == "+393474940097"
    assert payload["items"][0]["href"] == f"/clienti/{cliente.id}"


def test_route_ufficiali_clienti_e_soggetti_servono_solo_react(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)

    with app.test_client() as client:
        _login(client)

        for path in ("/clienti", "/clienti/nuovo", "/soggetti", "/soggetti/nuovo"):
            response = client.get(path)
            html = response.get_data(as_text=True)
            assert response.status_code == 200, path
            assert '<html lang="it" class="react-shell-document">' in html
            assert 'id="root"' in html

        classic_clienti = client.get("/clienti?_legacy=1")
        classic_cliente_form = client.get("/clienti/nuovo?_legacy=1")
        classic_soggetti = client.get("/soggetti?_legacy=1")
        classic_soggetto_form = client.get("/soggetti/nuovo?_legacy=1")

    # Le viste Jinja sono state tolte (10/11/2026): anche il vecchio parametro apre React.
    for classica in (classic_clienti, classic_cliente_form, classic_soggetti, classic_soggetto_form):
        assert classica.status_code == 200
        assert 'id="root"' in classica.get_data(as_text=True)
        assert 'id="modalScanner"' not in classica.get_data(as_text=True)


def test_route_post_clienti_e_soggetti_restano_su_backend_operativo(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)

    with app.test_client() as client:
        _login(client)

        created_client = client.post(
            "/clienti/nuovo",
            data={
                "tipo": "PERSONA_FISICA",
                "nome": "Giulia",
                "cognome": "Bianchi",
                "codice_fiscale": "BNCGLI80A41H501C",
                "telefono": "+390600000000",
            },
            follow_redirects=False,
        )
        created_subject = client.post(
            "/soggetti/nuovo",
            data={
                "tipo": "PERSONA_FISICA",
                "nome": "Luca",
                "cognome": "Verdi",
                "codice_fiscale": "VRDLCU80A01H501M",
                "qualifica": "CONTROPARTE",
            },
            follow_redirects=False,
        )

    assert created_client.status_code == 302
    assert created_subject.status_code == 302
    assert created_client.headers["Location"].startswith("/clienti/")
    assert created_subject.headers["Location"].startswith("/soggetti/")


def test_react_autocomplete_clienti_usa_payload_minimale_sicuro(tmp_path: Path):
    app = _app(tmp_path)
    client = app.test_client()
    # Le API rispondono solo con sessione o chiave API (2.410.0): prima l'elenco
    # clienti era leggibile senza accesso.
    client.environ_base["HTTP_X_API_KEY"] = "react-test-key"
    cliente = GestioneClienti(db_path=app.config["CLIENTI_DB"]).nuovo(
        TipoCliente.PERSONA_FISICA,
        nome="Mario",
        cognome="Rossi",
        codice_fiscale="RSSMRA80A01H501Z",
    )

    response = client.get("/api/clienti", query_string={"q": "rossi", "autocomplete": "1", "limit": "8"})
    payload = response.get_json()

    assert response.status_code == 200
    assert payload == [
        {
            "id": cliente.id,
            "nome": "Mario",
            "cognome": "Rossi",
            "ragione_sociale": "",
            "nome_completo": "Rossi Mario",
            "codice_fiscale": "RSSMRA80A01H501Z",
            "email": "",
            "pec": "",
            "procedimento": "",
            "numero_procedimento": "",
            "tribunale": "",
            "avvocato": "",
        }
    ]


def test_react_regia_operativa_e_pagina_separata_non_in_panorama():
    app_source = Path("frontend/src/App.tsx").read_text(encoding="utf-8")

    assert "/workspace-intelligente" in app_source
    assert "isRegiaPage?<ControlloStudioPage/>" in app_source
    assert "import('./components/ControlloStudioPage')" in app_source
    assert "{ label: 'Priorità dello studio', icon: Sparkles, href: '/workspace-intelligente' }" in app_source
    assert "Centro operativo di oggi" not in app_source


def test_react_api_bridge_richiede_autenticazione(tmp_path: Path):
    app = _app(tmp_path)
    client = app.test_client()

    response = client.get("/api/v1/ui/bootstrap")

    assert response.status_code == 401
    assert response.get_json()["errore"] == "Autenticazione richiesta."


def test_react_api_utenti_nuovo_crea_utente_json_senza_password(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)

    with app.test_client() as client:
        _login(client)
        response = client.post(
            "/api/v1/ui/utenti/nuovo",
            json={
                "username": "nuovo.reactive",
                "password": "Temporanea123!",
                "ruolo": "SEGRETERIA",
                "nome_completo": "Nuovo Utente React",
                "email": "nuovo.reactive@example.it",
            },
        )
        lista_response = client.get("/api/v1/ui/utenti")
        audit_response = client.get("/api/v1/ui/audit")

    payload = response.get_json()
    assert response.status_code == 200
    assert payload["ok"] is True
    assert payload["item"]["username"] == "nuovo.reactive"
    assert payload["item"]["role"] == "SEGRETERIA"
    assert "password" not in json.dumps(payload).lower()
    lista_payload = lista_response.get_json()
    audit_text = audit_response.get_data(as_text=True)
    assert any(record["username"] == "nuovo.reactive" for record in lista_payload["records"])
    assert "utenti.crea" in audit_text
    assert "Temporanea123!" not in audit_text


def test_react_api_utenti_nuovo_valida_campi_e_permesso(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)
    with app.app_context():
        gestore = GestioneUtenti(
            db_path=app.config["AUTH_DB"],
            audit_path=app.config["AUDIT_DB"],
            secret_key=app.secret_key,
        )
        gestore.crea(
            username="lettore",
            password="Lettore123!",
            ruolo=RuoloUtente.PRATICANTE,
            must_change_password=False,
        )

    with app.test_client() as client:
        _login(client)
        invalid = client.post(
            "/api/v1/ui/utenti/nuovo",
            json={"username": "", "password": "breve", "ruolo": "SUPERADMIN"},
        )
        client.post("/logout")
        client.post("/login", data={"username": "lettore", "password": "Lettore123!"})
        forbidden = client.post(
            "/api/v1/ui/utenti/nuovo",
            json={"username": "vietato", "password": "Temporanea123!", "ruolo": "SEGRETERIA"},
        )
    payload = invalid.get_json()
    forbidden_payload = forbidden.get_json()

    assert invalid.status_code == 200
    assert payload["ok"] is False
    assert "username" in payload["errors"]
    assert "password" in payload["errors"]
    assert "ruolo" in payload["errors"]
    assert "password" not in json.dumps(payload["item"] if "item" in payload else {}).lower()
    assert forbidden.status_code == 403
    assert forbidden_payload["ok"] is False
    assert "utenti.scrivi" in forbidden_payload["message"]


def test_react_api_bootstrap_espone_flag_primo_blocco_ufficiale(tmp_path: Path):
    app = _app(tmp_path)
    client = app.test_client()

    response = client.get("/api/v1/ui/bootstrap", headers={"X-API-Key": "react-test-key"})
    payload = response.get_json()

    assert response.status_code == 200
    assert payload["product"] == "IUSENTRA"
    assert payload["shell"] == "react"
    assert payload["mounted_at"] == "/app-v2"
    assert payload["route_flags"]["replace_dashboard"] is True
    assert payload["route_flags"]["replace_regia_operativa"] is True
    assert payload["route_flags"]["replace_global_search"] is True
    assert payload["route_flags"]["replace_agenda"] is True
    assert payload["route_flags"]["replace_fascicoli"] is True
    assert payload["route_flags"]["replace_clienti"] is True
    assert payload["route_flags"]["replace_soggetti"] is True
    assert payload["route_flags"]["replace_email"] is True
    assert payload["route_flags"]["replace_messaggi"] is True
    assert payload["route_flags"]["replace_telematico"] is True
    assert payload["route_flags"]["replace_telematico_surfaces"] is True
    assert payload["route_flags"]["replace_tribunali_pec"] is True
    assert payload["route_flags"]["replace_checklist_deposito"] is True
    assert payload["route_flags"]["replace_guida_firma_digitale"] is True


def test_react_comunicazioni_email_messaggi_collegate_nav_e_shell():
    app_source = Path("frontend/src/App.tsx").read_text(encoding="utf-8")
    email_page = Path("frontend/src/components/EmailPecPage.tsx").read_text(encoding="utf-8")
    email_css = Path("frontend/src/components/EmailPecPage.css").read_text(encoding="utf-8")
    email_data = Path("frontend/src/emailData.ts").read_text(encoding="utf-8")
    messaggi_page = Path("frontend/src/components/MessaggiPage.tsx").read_text(encoding="utf-8")
    messaggi_data = Path("frontend/src/messaggiData.ts").read_text(encoding="utf-8")
    api_source = Path("web/blueprints/api_v1_react.py").read_text(encoding="utf-8")

    assert "{ label: 'Email PEC', icon: Mail, href: '/email/', badge: 'PEC' }" in app_source
    assert "{ label: 'Email ordinaria', icon: Mail, href: '/email-ordinaria/', badge: 'SMTP' }" in app_source
    assert "{ label: 'Notifiche legali', icon: ShieldCheck, href: '/notifiche-legali', badge: 'L.53' }" in app_source
    assert "{ label: 'SMS e WhatsApp', icon: MessageCircle, href: '/messaggi' }" in app_source
    assert "{ label: 'Nuovo SMS o WhatsApp', icon: Send, href: '/messaggi/nuovo' }" in app_source
    assert "isEmailOrdinariaPage?<EmailOrdinariaPage/>" in app_source
    assert "isNotificheLegaliPage?<NotificheLegaliPage/>" in app_source
    assert "isEmailPage?<EmailPecPage/>" in app_source
    assert "isNewMessagePage?<NuovoMessaggioPage/>" in app_source
    assert "isMessagesPage?<MessaggiPage/>" in app_source
    assert "Casella PEC dello studio" in email_page
    assert "heroTitle: 'Email ordinaria'" in email_page
    assert "Ricevute, inviate e allegati dello studio nella stessa pagina." in email_page
    assert "includeTelematic: false" in email_page
    assert "Cartelle PEC" in email_page
    assert "Cartelle email ordinaria" in email_page
    assert "mobileReaderOpen" in email_page
    assert "Lettura email" in email_page
    assert "iu-mail-reader-pane" in email_page
    assert "iu-mail-selected-pec-panel" in email_page
    assert "PecAuditSidebarPanel audit={selectedAudit}" in email_page
    assert ".iu-mail-reader-pane.is-open" in email_css
    assert ".iu-mail-selected-pec-panel" in email_css
    assert ".iu-pec-profile-facts span.is-wide" in email_css
    assert "grid-template-columns:repeat(auto-fit,minmax(240px,1fr))" in email_css
    assert "align-items:start" in email_css
    assert "height:var(--iu-mail-pane-height)" in email_css
    preset_source = Path("frontend/src/components/iusentra/IusentraPreset.tsx").read_text(encoding="utf-8")
    assert ".iu-mail-layout.iusentra-route-grid > .iu-mail-reader-pane" in preset_source
    assert "@media(max-width:1120px)" in email_css
    assert "getEmailPecPage" in email_data
    assert "getEmailOrdinariaPage" in email_data
    assert "/api/v1/ui/email" in email_data
    assert "/api/v1/ui/email-ordinaria" in email_data
    assert "/notifiche-legali" in email_data
    assert ("/lex" + "?context=email-pec") not in email_page
    assert ("/lex" + "?context=email-ordinaria") not in email_page
    assert ("/lex" + "?context=email-pec") not in email_data
    assert ("/lex" + "?context=email-ordinaria") not in email_data
    assert "Chiedi a Lex" not in email_page
    assert "cache: 'no-store'" in email_data
    assert "query.set('_ts', String(Date.now()))" in email_data
    dashboard_data = Path("frontend/src/data.ts").read_text(encoding="utf-8")
    #  Dalla 2.284.0 la Panoramica accetta anche il quadro scaduto (allowStale),
    #  riallineato subito dopo dal client.
    assert (
        "getDashboard(options: { refresh?: boolean; allowStale?: boolean } = {})"
        in dashboard_data
    )
    assert "query.set('refresh', '1')" in dashboard_data
    assert "/api/v1/ui/dashboard${suffix}" in dashboard_data
    assert "syncDashboardMailboxes" in dashboard_data
    assert "query.set('_ts', String(Date.now()))" not in dashboard_data
    assert "cache:'no-store'" not in dashboard_data
    assert "cache: 'no-store'" not in dashboard_data
    assert "Nuovo messaggio" in messaggi_page
    assert "getMessaggiData" in messaggi_data
    assert "sendEndpoint" in messaggi_data
    assert "/api/v1/ui/messaggi" in messaggi_data
    assert '@api_v1_react.get("/email")' in api_source
    assert '@api_v1_react.get("/email-ordinaria")' in api_source
    assert '@api_v1_react.get("/notifiche-legali")' in api_source
    assert 'response.headers["Cache-Control"] = "no-store, max-age=0"' in api_source
    assert '@api_v1_react.get("/messaggi")' in api_source
    assert '@api_v1_react.get("/messaggi/nuovo")' in api_source


def test_route_ufficiali_email_messaggi_servono_react_anche_con_parametro_storico(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)

    with app.test_client() as client:
        _login(client)

        for path in ("/email/", "/email-ordinaria/", "/notifiche-legali", "/messaggi", "/messaggi/nuovo"):
            response = client.get(path)
            html = response.get_data(as_text=True)
            assert response.status_code == 200, path
            assert '<html lang="it" class="react-shell-document">' in html
            assert 'id="root"' in html

        classic_email = client.get("/email/?_legacy=1")
        classic_ordinary = client.get("/email-ordinaria/?_legacy=1")
        classic_messages = client.get("/messaggi?_legacy=1")
        classic_new_message = client.get("/messaggi/nuovo?_legacy=1")

    assert classic_email.status_code == 200
    assert classic_ordinary.status_code in {200, 302}
    assert classic_messages.status_code == 200
    assert classic_new_message.status_code == 200
    assert 'id="root"' in classic_email.get_data(as_text=True)
    assert 'id="root"' in classic_messages.get_data(as_text=True)


def test_react_telematico_collegato_nav_api_e_lex():
    app_source = Path("frontend/src/App.tsx").read_text(encoding="utf-8")
    page_source = Path("frontend/src/components/TelematicoPage.tsx").read_text(encoding="utf-8")
    data_source = Path("frontend/src/telematicoData.ts").read_text(encoding="utf-8")
    css = Path("frontend/src/components/TelematicoPage.css").read_text(encoding="utf-8")
    api_source = Path("web/blueprints/api_v1_react.py").read_text(encoding="utf-8")

    assert "const TelematicoPage" in app_source
    assert "isTelematicoPage" in app_source
    assert "legacyOperationalRedirectHref(activePath)" in app_source
    assert "window.location.replace(forcedLegacyHref)" in app_source
    assert "Tutti i depositi telematici" in app_source
    assert "getTelematicoPage" in data_source
    assert "/api/v1/ui/telematico" in data_source
    assert '@api_v1_react.get("/telematico")' in api_source
    assert "FloatingLex" in page_source
    assert 'context="telematico"' in page_source
    assert ".iu-telematico-page" in css
    assert "@media(max-width:760px)" in css


def test_route_telematico_ufficiale_serve_shell_react_anche_con_parametro_storico(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)

    with app.test_client() as client:
        _login(client)
        response = client.get("/telematico", follow_redirects=True)
        html = response.get_data(as_text=True)
        classic = client.get("/telematico?_legacy=1")

    assert response.status_code == 200
    assert '<html lang="it" class="react-shell-document">' in html
    assert 'id="root"' in html
    assert classic.status_code == 200
    assert 'id="root"' in classic.get_data(as_text=True)


def test_react_telematico_bridge_payload_minimo(tmp_path: Path):
    app = _app(tmp_path)
    client = app.test_client()

    response = client.get("/api/v1/ui/telematico", headers={"X-API-Key": "react-test-key"})
    payload = response.get_json()

    assert response.status_code == 200
    assert payload["source"] == "repository_reali"
    assert payload["contracts"]["mock_fallback"] is False
    assert payload["contracts"]["route_owner"] == "react_shell"
    assert {card["id"] for card in payload["channels"]} == {"pst", "pdp", "pat", "ptt"}
    assert "summary" in payload
    assert "controlTower" in payload
    assert payload["truthRegistry"]["entries"]
    assert "sentinel" in payload
    notice_text = " ".join(
        f"{item.get('title', '')} {item.get('body', '')}"
        for item in payload.get("notices", [])
    )
    assert "Regia telematica da presidiare" not in notice_text
    assert "Canale assistito" not in notice_text
    assert "non usare scraping HTML" not in notice_text


def test_react_superfici_telematiche_collegate_nav_api_css():
    app_source = Path("frontend/src/App.tsx").read_text(encoding="utf-8")
    page_source = Path("frontend/src/components/TelematicoSurfacePage.tsx").read_text(encoding="utf-8")
    pst_parity_source = Path("frontend/src/features/telematico/pstImportParity.ts").read_text(encoding="utf-8")
    data_source = Path("frontend/src/telematicoSurfacesData.ts").read_text(encoding="utf-8")
    css = Path("frontend/src/components/TelematicoSurfacePage.css").read_text(encoding="utf-8")
    api_source = Path("web/blueprints/api_v1_react.py").read_text(encoding="utf-8")
    bridge_source = Path("web/services/react_telematico_bridge.py").read_text(encoding="utf-8")
    polisweb_routes = Path("web/bootstrap/polisweb_routes.py").read_text(encoding="utf-8")
    portali_routes = Path("web/bootstrap/telematico_portali_routes.py").read_text(encoding="utf-8")
    deposito_routes = Path("web/bootstrap/deposito_routes.py").read_text(encoding="utf-8")
    lookup_routes = Path("web/bootstrap/reference_lookup_routes.py").read_text(encoding="utf-8")
    dashboard_routes = Path("web/bootstrap/telematico_dashboard_routes.py").read_text(encoding="utf-8")

    assert "const TelematicoSurfacePage" in app_source
    assert "isTelematicoSurfacePage" in app_source
    # /pdp è la pagina dei depositi penali (il PDP non ha API per i gestionali); le altre superfici restano generiche.
    assert "isTelematicoSurfacePage?(isPdpPenaleRoute(routeKey)?<PdpPenalePage/>:<TelematicoSurfacePage/>)" in app_source
    assert "function isTelematicoSurfaceRoute" in app_source
    assert "route.startsWith('/portali/pst')" in app_source
    assert "route.startsWith('/portali/pdp')" in app_source
    assert "{ label: 'Tutti i depositi telematici', icon: BriefcaseBusiness, href: '/telematico' }" in app_source
    assert "{ label: 'Civile: PolisWeb e PST', icon: CloudUpload, href: '/polisWeb' }" in app_source
    assert "Panoramica PST" not in app_source
    assert "SIGP - Giudice di Pace" not in app_source
    assert "href: '/sigp/'" not in app_source
    assert "{ label: 'Penale: portale PDP', icon: ShieldCheck, href: '/pdp' }" in app_source
    assert "{ label: 'Amministrativo: PAT (TAR)', icon: FileText, href: '/pat' }" in app_source
    assert "{ label: 'Tributario: PTT', icon: FileText, href: '/sigit' }" in app_source
    assert "getTelematicoSurfacePage" in data_source
    assert "/api/v1/ui/telematico/surface/" in data_source
    assert "function initialSurfaceData" in page_source
    assert "useState<TelematicoSurfaceData>(() => initialSurfaceData(surfaceId))" in page_source
    assert "payload.surface.id === surfaceId ? payload : initialSurfaceData(surfaceId)" in page_source
    assert "route.startsWith('/portali/pdp')" in page_source
    assert "route.startsWith('/portali/pst')" in page_source
    assert "OfficeDirectory" in page_source
    assert "SurfaceSidePanels" in page_source
    assert "iu-tel-tribunali-workspace" in page_source
    assert 'id="acquisizione-portale"' in page_source
    assert "function AcquisitionWizard" in page_source
    assert "portalJson(portal, 'search'" in page_source
    assert "portalJson(portal, 'preview'" in page_source
    assert "portalJson(portal, 'analyze'" in page_source
    assert "portalJson(portal, 'import'" in page_source
    assert "portalJson(portal, 'importa-payload'" in page_source
    assert "portalJson(portal, 'importa-file'" in page_source
    assert "Sessione IUSENTRA" in page_source
    assert "Consegna finale PAT / SIGA e rientro ricevute" in page_source
    assert "Apri SIGA per consegna finale" in page_source
    assert "Step 3 - Rientro ricevute SIGA" in page_source
    assert "Step 4 - File ufficiali da registrare" in page_source
    assert "Il portale SIGA non viene incastrato in iframe" in page_source
    assert "Vai alla consegna SIGA" in page_source
    assert "create new" not in page_source
    assert "item.practiceId || item.id" in page_source
    assert "Endpoint browser:" not in page_source
    assert "collectAcquisitionFiles" in page_source
    assert "downloaded_files" in page_source
    assert "Local Signer" in page_source
    assert "Default PST: copia di consultazione" in page_source
    assert "selectedPstOfficeCodes" in page_source
    assert "selectedPstSearchSchemas" in page_source
    assert "ruoloPolisweb" in page_source
    assert "isAcquisitionFullscreen" in page_source
    assert "Schermo intero" in page_source
    assert "Mostra riepilogo" in page_source
    assert "iu-tel-acquisition__grid.is-fullscreen" in css
    assert "updatePreviewDocumentMode" in page_source
    assert "selectedPreviewDocumentsForImport" in page_source
    assert "il file verrà scaricato nuovamente" in page_source
    assert "updatePreviewPartyClassification" in page_source
    assert "updatePreviewEventClassification" in page_source
    assert "Copia informatica" in page_source
    assert "Duplicato informatico" in page_source
    assert "PST_REGISTRY_OPTIONS" in pst_parity_source
    assert "PST_ROLE_OPTIONS" in pst_parity_source
    assert "pstRegistryOptionForSchema" in pst_parity_source
    assert "pstAutomaticSchemasForOffice" in pst_parity_source
    assert "automaticPstSchemas" in page_source
    assert "PST_REGISTRY_OPTIONS.map" not in page_source
    assert "Tabelle selezionate automaticamente" not in page_source
    assert "Ripristina selezione automatica" not in page_source
    assert "Tabella ministeriale applicata automaticamente" not in page_source
    assert "portal !== 'pst' ? <label className=\"iu-tel-acq-form__wide\"><span>Oggetto / materia</span>" in page_source
    assert "numeroLabel" in pst_parity_source
    assert "annoLabel" in pst_parity_source
    for registry in ("civile", "lavoro", "volontaria", "minori", "esecuzioni mobiliari", "esecuzioni immobiliari", "procedure concorsuali", "giudice di pace", "cassazione civile", "cassazione penale"):
        assert registry in pst_parity_source
    assert 'id="checklist-operativa"' in page_source
    assert 'id="operazione-attiva"' in page_source
    assert "navigateAction" in page_source
    assert "isSameSurfaceAction" in page_source
    assert "window.history.pushState" in page_source
    assert "window.scrollTo({ top, behavior: reducedMotion ? 'auto' : 'smooth' })" in page_source
    assert "Checklist operativa" in page_source
    assert "iu-tel-surface-hero__meta" in page_source
    assert "iu-tel-surface-hero__eyebrow" in page_source
    assert '"pst": "Importa pratica da PST"' in bridge_source
    assert '"practiceId": practice_id' in bridge_source
    assert '"importa-pratica"' in bridge_source
    assert '@api_v1_react.get("/telematico/surface/<surface>")' in api_source
    assert "build_react_telematico_surface_payload" in api_source
    assert "build_react_tribunali_payload" in api_source
    assert 'render_react_shell_response("polisWeb")' in polisweb_routes
    for path in ("pdp", "pat", "sigit"):
        assert f'render_react_shell_response("{path}")' in portali_routes
    deposito_prepara_routes = Path("web/bootstrap/deposito_prepara_routes.py").read_text(encoding="utf-8")
    assert deposito_prepara_routes.count("render_react_shell_response") == 2
    assert 'render_react_shell_response(f"fascicoli/{id_fasc}/deposito/prepara")' in deposito_prepara_routes
    assert 'render_react_shell_response("tribunali")' in lookup_routes
    assert 'render_react_shell_response("telematico")' in dashboard_routes
    assert 'render_template("deposito_checklist.html")' not in deposito_routes
    assert 'render_template("guida_firma_digitale.html")' not in deposito_routes
    assert ".iu-tel-surface-page" in css
    assert ".iu-tel-op-card.is-selected" in css
    assert ".iu-tel-active-op" in css
    assert ".iu-tel-acquisition" in css
    assert ".iu-tel-acq-form" in css
    assert ".iu-tel-acq-results" in css
    assert ".iu-tel-acq-import-result" in css
    assert ".iu-tel-surface-hero__meta a" in css
    assert "background:rgba(255,255,255,.16)" in css
    assert ".iu-tel-offices" in css
    assert ".iu-tel-tribunali-workspace" in css
    assert "grid-template-columns:minmax(0,1fr) 360px" in css
    assert "@media(max-width:860px)" in css


def test_route_ufficiali_superfici_telematiche_esatte_servono_react_anche_con_parametro_storico(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)

    with app.test_client() as client:
        _login(client)
        for path in (
            "/telematico",
            "/servizi-telematici",
            "/polisWeb",
            "/portali/pst/acquisizione",
            "/pdp",
            "/pat",
            "/sigit",
            "/tribunali",
            "/guida/firma-digitale",
        ):
            response = client.get(path, follow_redirects=True)
            html = response.get_data(as_text=True)
            assert response.status_code == 200, path
            assert '<html lang="it" class="react-shell-document">' in html
            assert 'id="root"' in html

        for path in (
            "/portali/pdp/acquisizione",
            "/portali/pat/acquisizione",
            "/portali/ptt/acquisizione",
            "/portali/sigit/acquisizione",
        ):
            response = client.get(path, follow_redirects=True)
            html = response.get_data(as_text=True)
            assert response.status_code == 200, path
            assert '<html lang="it" class="react-shell-document">' in html
            assert 'id="root"' in html
            assert "Portale ufficiale assistito" not in html
            assert "Local Connector non raggiungibile" not in html

        for path in ("/sigp/", "/sigp-sync/"):
            response = client.get(path)
            assert response.status_code in {302, 303}, path
            assert response.headers["Location"].endswith("/portali/pst/acquisizione")

        checklist = client.get("/deposito/checklist", follow_redirects=True)
        checklist_html = checklist.get_data(as_text=True)
        assert checklist.status_code == 200
        assert '<html lang="it" class="react-shell-document">' in checklist_html
        assert 'id="root"' in checklist_html

        for path in ("/polisWeb?_legacy=1", "/pdp?_legacy=1", "/pat?_legacy=1", "/sigit?_legacy=1", "/tribunali?_legacy=1", "/deposito/checklist?_legacy=1", "/guida/firma-digitale?_legacy=1"):
            response = client.get(path)
            assert response.status_code == 200, path
            assert 'id="root"' in response.get_data(as_text=True)


def test_react_superfici_telematiche_api_payload_reale(tmp_path: Path):
    app = _app(tmp_path)
    client = app.test_client()

    def collect_hrefs(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if key == "href" and isinstance(item, str):
                    yield item
                else:
                    yield from collect_hrefs(item)
        elif isinstance(value, list):
            for item in value:
                yield from collect_hrefs(item)

    checklist = client.get("/api/v1/ui/telematico/surface/checklist", headers={"X-API-Key": "react-test-key"})
    firma = client.get("/api/v1/ui/telematico/surface/firma", headers={"X-API-Key": "react-test-key"})
    polisweb = client.get("/api/v1/ui/telematico/surface/polisweb", headers={"X-API-Key": "react-test-key"})
    tribunali = client.get("/api/v1/ui/telematico/surface/tribunali", headers={"X-API-Key": "react-test-key"})

    checklist_payload = checklist.get_json()
    firma_payload = firma.get_json()
    polisweb_payload = polisweb.get_json()
    tribunali_payload = tribunali.get_json()

    assert checklist.status_code == 200
    assert checklist_payload["source"] == "repository_reali"
    assert checklist_payload["contracts"]["mock_fallback"] is False
    assert checklist_payload["surface"]["id"] == "checklist"
    assert checklist_payload["checklistGroups"]
    assert firma.status_code == 200
    assert firma_payload["surface"]["id"] == "firma"
    assert any("Local Signer" in group["title"] for group in firma_payload["checklistGroups"])
    assert polisweb.status_code == 200
    assert polisweb_payload["surface"]["id"] == "polisweb"
    assert polisweb_payload["surface"]["portal"] == "pst"
    assert polisweb_payload["operationCards"][0]["id"] == "importa-pratica"
    assert polisweb_payload["operationCards"][0]["title"] == "Importa pratica da PST"
    assert polisweb_payload["operationCards"][0]["actions"][0]["href"] == "/portali/pst/acquisizione"
    assert polisweb_payload["links"][1]["label"] == "Importa pratica da PST"
    assert polisweb_payload["links"][1]["href"] == "/portali/pst/acquisizione"
    assert polisweb_payload["channel"]["quickActions"][0]["label"] == "Importa pratica da PST"
    assert polisweb_payload["channel"]["quickActions"][0]["href"] == "/portali/pst/acquisizione"
    assert polisweb_payload["channel"]["quickActions"][1]["label"] == "Apri pagina"
    assert polisweb_payload["channel"]["quickActions"][1]["href"] == "/polisWeb"
    assert polisweb_payload["operationCards"][1]["actions"][0]["href"] == "/polisWeb"
    assert polisweb_payload["localSigner"]["browserUrl"] == "http://127.0.0.1:27272"
    assert polisweb_payload["localSigner"]["latestVersion"]
    assert polisweb_payload["localSigner"]["windowsUrl"].endswith("/setup/windows")
    for surface, expected_href, expected_home in (
        ("pdp", "/pdp", "https://servizipst.giustizia.it/PST/PAVVP/"),
        ("pat", "/portali/pat/acquisizione", "/pat"),
        ("ptt", "/portali/ptt/acquisizione", "/sigit"),
    ):
        payload = client.get(
            f"/api/v1/ui/telematico/surface/{surface}",
            headers={"X-API-Key": "react-test-key"},
        ).get_json()
        assert payload["operationCards"][0]["actions"][0]["href"] == expected_href
        assert payload["channel"]["quickActions"][0]["href"] == expected_href
        assert payload["channel"]["quickActions"][1]["href"] == expected_home
        assert not any(href.startswith("/app-v2/") for href in collect_hrefs(payload)), surface
        if surface == "pat":
            pat_procedure = payload["patProcedure"]
            module_ids = {module["id"] for module in pat_procedure["modules"]}
            assert pat_procedure["portal"]["officialUrl"] == "https://pe.prod.cloud.giustizia-amministrativa.it"
            assert pat_procedure["regime"]["formwebPriorityFrom"] == "2026-02-01"
            assert pat_procedure["regime"]["portalUploadLegacyRemoved"] is True
            assert pat_procedure["limits"]["formweb"]["maxFiles"] == 50
            assert pat_procedure["limits"]["formweb"]["maxTotalSizeMb"] == 300
            assert pat_procedure["limits"]["formweb"]["signature"] == "PADES"
            assert payload["surface"]["officialHref"] == ""
            assert {"deposito_ricorso", "deposito_atto", "richieste_segreteria", "foglio_excel_parti"} <= module_ids
            assert any(card["id"] == "pat-formweb" for card in payload["operationCards"])
            assert any(
                action["label"] == "Sessione SIGA"
                for card in payload["operationCards"]
                for action in card["actions"]
            )
            assert any(item["id"] == "pades" for group in payload["checklistGroups"] for item in group["items"])
            assert not any(".cer PST" in item["description"] and item["critical"] is False for group in payload["checklistGroups"] for item in group["items"])
    assert not any(href.startswith("/app-v2/") for href in collect_hrefs(polisweb_payload))
    telematico_payload = client.get("/api/v1/ui/telematico", headers={"X-API-Key": "react-test-key"}).get_json()
    assert not any(href.startswith("/app-v2/") for href in collect_hrefs(telematico_payload))
    assert tribunali.status_code == 200
    assert tribunali_payload["surface"]["id"] == "tribunali"
    assert not any(href.startswith("/app-v2/") for href in collect_hrefs(tribunali_payload))
    assert tribunali_payload["officeSummary"]["perType"] is not None
    assert tribunali_payload["officeSummary"]["sources"]
    assert "PEC di deposito" in tribunali_payload["officeSummary"]["policy"]
    assert any(row["indirizziTelematici"] for row in tribunali_payload["offices"] if row["pec"])

    component_source = Path("frontend/src/components/TelematicoSurfacePage.tsx").read_text(encoding="utf-8")
    assert "function PatProcedureWorkspace" in component_source
    pat_workspace_source = component_source.split("function PatProcedureWorkspace", 1)[1].split("function portalLabel", 1)[0]
    assert 'id="pat-step-5"' in pat_workspace_source
    assert "iu-pat-session-board" in pat_workspace_source
    assert "iu-pat-session-launch" in pat_workspace_source
    assert "/api/portali/pat/assistant" in pat_workspace_source
    assert "data.localSigner.browserUrl" in pat_workspace_source
    assert "patLocalConnectorJson('/portal-assistant/session/start'" in pat_workspace_source
    assert "local_session_id" in pat_workspace_source
    assert "Raccogli ricevute" in pat_workspace_source
    assert "window.open" not in pat_workspace_source
    assert "Avvia SIGA" in pat_workspace_source
    assert "Documenti del fascicolo" in pat_workspace_source
    assert "Genera modulo ufficiale" in pat_workspace_source
    assert "buildCurrentXfaValues" in pat_workspace_source
    assert "activeModule?.xfaSchema.sections" in pat_workspace_source
    assert "Aggiungi riga" in pat_workspace_source
    assert "Rimuovi riga" in pat_workspace_source
    assert "xfaValues: buildCurrentXfaValues()" in pat_workspace_source
    assert "documentSelectionLimit" in pat_workspace_source
    assert "docs.slice(0, documentSelectionLimit)" in pat_workspace_source
    assert "Limite Formweb raggiunto" in pat_workspace_source
    assert "Formweb accetta massimo" in pat_workspace_source
    assert "/api/v1/ui/pat/moduli/compila" in pat_workspace_source
    assert "/api/v1/ui/pat/moduli/prefill" in pat_workspace_source
    assert "X-IUSENTRA-PAT-Preview" in pat_workspace_source
    assert "pdfDownloadUrl" in pat_workspace_source
    assert "iu-pat-pdf-ready__actions" in pat_workspace_source
    # Il modulo XFA non si vede nel browser: si scarica per Adobe Reader e l'anteprima si rilegge dal PDF.
    assert "href={pdfPreviewUrl}" not in pat_workspace_source
    assert "pdfDownloadUrl || pdfPreviewUrl" not in pat_workspace_source
    assert "Scarica il modulo (da aprire in Adobe Reader)" in pat_workspace_source
    css_source = Path("frontend/src/components/TelematicoSurfacePage.css").read_text(encoding="utf-8")
    assert "iu-pat-op-grid" in css_source
    assert "iu-pat-doc-row" in css_source
    assert "iu-pat-preview-panel" in css_source
    assert "iu-pat-generated-pdf-viewer" in css_source
    assert ".iu-pat-session-toolbar button.iu-pat-session-launch:hover:not(:disabled)" in css_source
    assert ".iu-pat-session-toolbar button.iu-pat-session-launch:focus-visible" in css_source
    assert "color:#ffffff" in css_source
    assert "<iframe" not in pat_workspace_source
    assert "setPreviewDocument(doc)" in pat_workspace_source
    assert "Anteprima documento" in pat_workspace_source
    assert "Anteprima del modulo compilato" in pat_workspace_source
    assert "Dati riletti dal PDF generato" in pat_workspace_source
    assert "Allegati pronti per Formweb" in pat_workspace_source
    assert "modello ministeriale XFA" in pat_workspace_source
    assert "Allegati inclusi nel PDF" not in pat_workspace_source
    assert "Anteprima PDF non disponibile nel browser" not in pat_workspace_source
    assert "Apri fuori" not in pat_workspace_source
    assert "sandbox=" not in pat_workspace_source
    assert "Scarica modulo ufficiale" not in pat_workspace_source


def test_react_pat_modulo_compilabile_produce_pdf(tmp_path: Path):
    app = _app(tmp_path)
    client = app.test_client()

    response = client.post(
        "/api/v1/ui/pat/moduli/compila",
        headers={"X-API-Key": "react-test-key"},
        json={
            "module_id": "deposito_ricorso",
            "fields": {
                "sede": "TAR Lazio - Roma",
                "parte_depositante": "Mario Rossi",
                "codice_fiscale": "RSSMRA80A01H501U",
                "oggetto": "Impugnazione provvedimento amministrativo",
                "tipo_ricorso": "Ordinario",
                "ricorrente": "Mario Rossi",
                "amministrazione": "Zurich Ass.Ni",
                "contributo_unificato": "Pagato",
            },
        },
    )

    assert response.status_code == 200
    assert response.mimetype == "application/pdf"
    assert response.data.startswith(b"%PDF")
    assert len(response.data) > 1_000_000
    assert "ModuloDepositoRicorso_4.03_compilato_iusentra.pdf" in response.headers["Content-Disposition"]
    reader = PdfReader(io.BytesIO(response.data))
    assert len(reader.pages) == 1
    extracted_text = "\n".join(page.extract_text() or "" for page in reader.pages)
    assert "requires Adobe Reader" in extracted_text
    assert _xfa_template_has_text(response.data, "Mario")
    assert _xfa_template_has_text(response.data, "Rossi")
    assert _xfa_template_has_text(response.data, "Impugnazione provvedimento amministrativo")
    assert _xfa_template_has_text(response.data, "Zurich Ass.Ni")
    assert _xfa_template_has_text(response.data, "RSSMRA80A01H501U")
    assert not _embedded_file_names(response.data)


def test_react_pat_modulo_compilato_come_adobe_reader_senza_toccare_il_modello():
    """Dati nel pacchetto «datasets», salvataggio incrementale: modello e firma UR3 dei diritti d'uso intatti."""
    from pct.pat_pdf_templates import PAT_PDF_TEMPLATES, _xfa_packets, build_pat_official_pdf

    for module_id, template in PAT_PDF_TEMPLATES.items():
        originale = template.path.read_bytes()
        pdf, _nome = build_pat_official_pdf(module_id, {"sede": "TAR Lazio - Roma", "oggetto": "Oggetto di prova"}, [])
        compilato = pdf.getvalue()
        assert compilato[: len(originale)] == originale, module_id  # aggiornamento incrementale
        firma = PdfReader(io.BytesIO(compilato)).trailer["/Root"]["/Perms"]["/UR3"].get_object()
        inizio, primo, secondo, lunghezza = (int(valore) for valore in firma["/ByteRange"])
        assert secondo + lunghezza <= len(originale), module_id  # la firma UR3 copre il file ministeriale
        nuovi = _xfa_packets(PdfReader(io.BytesIO(compilato)).trailer["/Root"]["/AcroForm"].get_object()["/XFA"])
        vecchi = _xfa_packets(PdfReader(io.BytesIO(originale)).trailer["/Root"]["/AcroForm"].get_object()["/XFA"])
        assert nuovi["template"].get_object().get_data() == vecchi["template"].get_object().get_data(), module_id
        dati = nuovi["datasets"].get_object().get_data().decode("utf-8")
        assert dati.startswith("<xfa:datasets") and "<xfa:data>" in dati, module_id
        assert "Oggetto di prova" in dati or module_id == "rimborso_contributo_unificato", module_id
        assert "tar_rm" in dati, module_id


def test_react_pat_modulo_atto_compila_path_xfa_e_righe_aggiunte(tmp_path: Path):
    app = _app(tmp_path)
    client = app.test_client()

    response = client.post(
        "/api/v1/ui/pat/moduli/compila",
        headers={"X-API-Key": "react-test-key"},
        json={
            "moduleId": "deposito_atto",
            "fields": {
                "sede": "TAR LAZIO ROMA",
                "parte_depositante": "Speranza Carmelina",
                "codice_fiscale": "SPRCML74D66E041U",
                "oggetto": "222050 - Retribuzione",
                "nrg": "1480",
                "anno_rg": "2026",
                "tipologia_atto": "Istanza cautelare",
                "descrizione_allegati": "primo.pdf; secondo.pdf",
            },
            "xfaValues": {
                "template/ricorso/subform/selectSede": "TAR LAZIO ROMA",
                "template/ricorso/subform/subFormRicorso/annoRicorso": "2026",
                "template/ricorso/subform/subFormRicorso/numeroRicorso": "1480",
                "template/ricorso/subform/tableAtti/rigaAtto[0]/tipoAtto": "Istanza cautelare",
                "template/ricorso/subform/tableIndiceDocumenti/rigaDocumenti[0]/descrizione": "Documento prova 1",
                "template/ricorso/subform/tableIndiceDocumenti/rigaDocumenti[0]/txtAllegatoIndice": "primo.pdf",
                "template/ricorso/subform/tableIndiceDocumenti/rigaDocumenti[1]/descrizione": "Documento prova 2",
                "template/ricorso/subform/tableIndiceDocumenti/rigaDocumenti[1]/txtAllegatoIndice": "secondo.pdf",
                "template/ricorso/subform/checkBoxTutteLePartiDifese": "S",
                "template/ricorso/subform/subFormRicorrente/rbTipoRicorrente": "fisica",
                "template/ricorso/subform/tableRelazione/rigaRelazione[0]/subRelazione02/dateNotifica": "2026-06-20",
                "template/ricorso/subform/tableRelazione/rigaRelazione[0]/subRelazione04/txtModalita": "PEC",
                "template/ricorso/subform/tableRelazione/rigaRelazione[1]/subRelazione02/dateNotifica": "2026-06-21",
                "template/ricorso/subform/tableRelazione/rigaRelazione[1]/subRelazione04/txtModalita": "UNEP",
            },
        },
    )

    assert response.status_code == 200
    assert response.mimetype == "application/pdf"
    assert "ModuloDepositoAtto_4.03_compilato_iusentra.pdf" in response.headers["Content-Disposition"]
    xfa_xml = _xfa_template_text(response.data)
    assert re.search(r'name="selectSede"[\s\S]{0,900}<value><text>tar_rm</text></value>', xfa_xml)
    assert "Speranza" in xfa_xml
    assert "Carmelina" in xfa_xml
    assert "SPRCML74D66E041U" in xfa_xml
    assert "222050 - Retribuzione" in xfa_xml
    assert "1480" in xfa_xml
    assert "2026" in xfa_xml
    assert "Istanza cautelare" in xfa_xml
    assert "Documento prova 1" in xfa_xml
    assert "Documento prova 2" in xfa_xml
    # I nomi degli allegati li scrive il modulo quando «Carica documento» incorpora il file in Adobe Reader.
    assert "primo.pdf" not in xfa_xml
    assert "secondo.pdf" not in xfa_xml
    assert "2026-06-20" in xfa_xml
    assert "2026-06-21" in xfa_xml
    assert "UNEP" in xfa_xml
    assert xfa_xml.count('name="rigaDocumenti"') >= 2
    assert xfa_xml.count('name="rigaRelazione"') >= 2


def test_react_pat_moduli_ufficiali_scrivono_tutti_i_campi_xfa_operativi():
    from pct.pat_moduli import build_pat_siga_payload
    from pct.pat_pdf_templates import build_pat_official_pdf

    def indexed_path(field: dict[str, object], row_index: int = 0) -> str:
        path = str(field["path"])
        group = str(field.get("repeatableGroup") or "")
        if not group:
            return path
        return path.replace(group, f"{group}[{row_index}]", 1)

    def sample_value(field: dict[str, object], index: int) -> str:
        options = [
            option for option in field.get("options", [])
            if isinstance(option, dict) and str(option.get("value") or "").strip()
        ]
        if field["type"] in {"select", "checkbox"} and options:
            if field.get("name") == "selectSede":
                roma = next((option for option in options if option.get("value") == "tar_rm"), None)
                return str((roma or options[-1])["value"])
            return str(options[-1]["value"])
        if field["type"] == "radio" and options:
            return str(options[0]["value"])
        if field["type"] == "date":
            return f"2026-06-{(index % 20) + 1:02d}"
        if field["type"] == "document":
            return f"documento_pat_{index:03d}.pdf"
        return f"VALORE_PAT_{index:03d}"

    payload = build_pat_siga_payload()
    modules = [module for module in payload["modules"] if module.get("xfa_schema", {}).get("templateFile")]

    assert modules
    for module in modules:
        schema = module["xfa_schema"]
        fields = [
            field
            for section in schema["sections"]
            for field in section["fields"]
            if not field.get("technical")
        ]
        xfa_values: dict[str, str] = {}
        expected_values: dict[str, str] = {}
        expected_radios: dict[str, set[str]] = {}
        first_field_by_group: dict[str, dict[str, object]] = {}

        for index, field in enumerate(fields, start=1):
            path = indexed_path(field)
            value = sample_value(field, index)
            xfa_values[path] = value
            if field["type"] == "radio":
                option = next(option for option in field["options"] if option["value"] == value)
                expected_radios[path] = {str(option.get("export") or value), value}
            else:
                expected_values[path] = value
            if field.get("repeatableGroup") and field["repeatableGroup"] not in first_field_by_group:
                first_field_by_group[str(field["repeatableGroup"])] = field

        for clone_index, field in enumerate(first_field_by_group.values(), start=1):
            path = indexed_path(field, 1)
            value = sample_value(field, 500 + clone_index)
            xfa_values[path] = value
            if field["type"] == "radio":
                option = next(option for option in field["options"] if option["value"] == value)
                expected_radios[path] = {str(option.get("export") or value), value}
            else:
                expected_values[path] = value

        pdf_buffer, output_name = build_pat_official_pdf(module["id"], {"xfaValues": xfa_values}, [])
        root = _xfa_template_root(pdf_buffer.getvalue())

        assert output_name.endswith("_compilato_iusentra.pdf")
        assert len(fields) == schema["operationalFieldCount"], module["id"]
        assert schema["fieldCount"] == schema["operationalFieldCount"] + schema["technicalFieldCount"], module["id"]

        for path, expected in expected_values.items():
            assert _xfa_node_value(root, path) == expected, (module["id"], path, expected)

        for path, expected_set in expected_radios.items():
            selected = _xfa_radio_selected_values(root, path)
            assert len(selected) == 1, (module["id"], path, selected)
            assert selected[0] in expected_set, (module["id"], path, selected, expected_set)


def test_react_pat_modulo_compilabile_allega_documenti_del_fascicolo(tmp_path: Path):
    app = _app(tmp_path)
    clienti = GestioneClienti(db_path=app.config["CLIENTI_DB"])
    cliente = clienti.nuovo(
        TipoCliente.PERSONA_FISICA,
        nome="Mario",
        cognome="Rossi",
        codice_fiscale="RSSMRA80A01H501U",
    )
    fascicoli = GestioneFascicoli(
        db_path=app.config["FASCICOLI_DB"],
        documents_dir=app.config["FASCICOLI_DOCS"],
        archive_dir=app.config["FASCICOLI_ARCH"],
    )
    fascicolo = fascicoli.nuovo(
        "Ricorso appalti PNRR",
        TipoFascicolo.AMMINISTRATIVO,
        id_cliente=cliente.id,
        nome_cliente=cliente.nome_completo,
        tribunale="TAR Lazio - Roma",
        numero_rg="1234",
        anno_rg=2026,
        controparte="Comune di Roma",
        oggetto="Impugnazione gara appalti PNRR",
    )
    documento = fascicoli.aggiungi_documento(
        fascicolo.id,
        "Ricorso principale.pdf",
        TipoDocumento.RICORSO,
        b"%PDF-1.4\n%ricorso allegato\n",
        note="Atto principale PAT",
    )

    client = app.test_client()
    response = client.post(
        "/api/v1/ui/pat/moduli/compila",
        headers={"X-API-Key": "react-test-key"},
        json={
            "moduleId": "deposito_ricorso",
            "fascicoloId": fascicolo.id,
            "fields": {
                "sede": "TAR Lazio - Roma",
                "parte_depositante": "Mario Rossi",
                "codice_fiscale": "RSSMRA80A01H501U",
                "oggetto": "Impugnazione gara appalti PNRR",
                "tipo_ricorso": "Ordinario",
                "ricorrente": "Mario Rossi",
                "resistente": "Comune di Roma",
                "contributo_unificato": "Pagato",
            },
            "documents": [{"id": documento.id, "role": "atto_principale", "requiresSignature": True}],
        },
    )

    assert response.status_code == 200
    reader = PdfReader(io.BytesIO(response.data))
    extracted_text = "\n".join(page.extract_text() or "" for page in reader.pages)
    assert "requires Adobe Reader" in extracted_text
    assert _xfa_template_has_text(response.data, "Impugnazione gara appalti PNRR")
    # Il ricorso si incorpora con «Carica ricorso» in Adobe Reader: dichiararne il nome senza il file
    # renderebbe il modulo incoerente.
    assert not _xfa_template_has_text(response.data, "Ricorso principale.pdf")
    assert not _embedded_file_names(response.data)


def test_react_pat_modulo_compilabile_espone_anteprima_sessione(tmp_path: Path):
    app = _app(tmp_path)
    client = app.test_client()

    response = client.post(
        "/api/v1/ui/pat/moduli/compila",
        headers={"X-API-Key": "react-test-key", "X-IUSENTRA-PAT-Preview": "1"},
        json={
            "moduleId": "deposito_ricorso",
            "fields": {
                "sede": "TAR Lazio - Roma",
                "parte_depositante": "Mario Rossi",
                "codice_fiscale": "RSSMRA80A01H501U",
                "oggetto": "Impugnazione provvedimento amministrativo",
                "tipo_ricorso": "Ordinario",
                "ricorrente": "Mario Rossi",
                "resistente": "Comune di Roma",
                "contributo_unificato": "Pagato",
            },
        },
    )

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["ok"] is True
    assert payload["filename"] == "ModuloDepositoRicorso_4.03_compilato_iusentra.pdf"
    # Anteprima riletta dal PDF generato: versione del modello, modello intatto e dati scritti.
    anteprima = payload["anteprima"]
    assert anteprima["versione"] == "4.03" and anteprima["modelloIntatto"] is True
    righe = {r["etichetta"]: r["valore"] for s in anteprima["sezioni"] for r in s["righe"]}
    assert righe["Tipologia di ricorso"] == "ORDINARIO" and righe["Contributo unificato"] == "Non esente"
    assert righe["Resistente · Denominazione"] == "Comune di Roma"
    assert payload["previewUrl"].startswith("/api/v1/ui/pat/moduli/preview/")
    assert payload["downloadUrl"].endswith("?download=1")

    preview = client.get(payload["previewUrl"], headers={"X-API-Key": "react-test-key"})
    assert preview.status_code == 200
    assert preview.mimetype == "application/pdf"
    assert preview.data.startswith(b"%PDF")
    assert preview.headers["Cache-Control"] == "no-store"

    download = client.get(payload["downloadUrl"], headers={"X-API-Key": "react-test-key"})
    assert download.status_code == 200
    assert "attachment" in download.headers["Content-Disposition"]


def test_react_pat_modulo_compilabile_valida_campi_obbligatori(tmp_path: Path):
    app = _app(tmp_path)
    client = app.test_client()

    response = client.post(
        "/api/v1/ui/pat/moduli/compila",
        headers={"X-API-Key": "react-test-key"},
        json={"moduleId": "deposito_ricorso", "fields": {}},
    )

    assert response.status_code == 422
    payload = response.get_json()
    assert payload["ok"] is False
    assert "Compilare i campi obbligatori" in payload["errore"]
    assert "Sede TAR / CDS / CGARS" in payload["missing"]


def test_react_pat_prefill_usa_fascicoli_clienti_reali(tmp_path: Path):
    app = _app(tmp_path)
    clienti = GestioneClienti(db_path=app.config["CLIENTI_DB"])
    cliente = clienti.nuovo(
        TipoCliente.PERSONA_FISICA,
        nome="Mario",
        cognome="Rossi",
        codice_fiscale="RSSMRA80A01H501U",
    )
    fascicoli = GestioneFascicoli(
        db_path=app.config["FASCICOLI_DB"],
        documents_dir=app.config["FASCICOLI_DOCS"],
        archive_dir=app.config["FASCICOLI_ARCH"],
    )
    fascicolo = fascicoli.nuovo(
        "Ricorso appalti PNRR",
        TipoFascicolo.AMMINISTRATIVO,
        id_cliente=cliente.id,
        nome_cliente=cliente.nome_completo,
        tribunale="TAR Lazio - Roma",
        numero_rg="1234",
        anno_rg=2026,
        controparte="Comune di Roma",
        oggetto="Impugnazione gara appalti PNRR CIG 123",
    )
    documento = fascicoli.aggiungi_documento(
        fascicolo.id,
        "Ricorso principale.pdf",
        TipoDocumento.RICORSO,
        b"%PDF-1.4\n%ricorso\n",
        note="Atto principale PAT",
        fonte_documento="CARICAMENTO_STUDIO",
    )
    decreto = fascicoli.aggiungi_documento(
        fascicolo.id,
        "decretoGenerico.pdf",
        TipoDocumento.DECRETO,
        b"%PDF-1.4\n%decreto\n",
        note="Provvedimento storico da allegare",
        fonte_documento="CARICAMENTO_STUDIO",
    )
    ricevuta = fascicoli.aggiungi_documento(
        fascicolo.id,
        "ricevuta_pagopa_contributo.pdf",
        TipoDocumento.ALLEGATO,
        b"%PDF-1.4\n%ricevuta\n",
        note="Ricevuta contributo unificato",
        fonte_documento="CARICAMENTO_STUDIO",
    )

    client = app.test_client()
    response = client.get("/api/v1/ui/pat/moduli/prefill", headers={"X-API-Key": "react-test-key"})

    assert response.status_code == 200
    payload = response.get_json()
    matter = next(item for item in payload["matters"] if item["id"] == fascicolo.id)
    assert matter["source"] == "repository_fascicoli_clienti_soggetti"
    assert matter["fields"]["sede"] == "TAR Lazio - Roma"
    assert matter["fields"]["ricorrente"] == "Rossi Mario"
    assert matter["fields"]["resistente"] == "Comune di Roma"
    assert matter["fields"]["tipo_ricorso"] == "Appalti"
    assert matter["documentsSummary"] == "3 documenti disponibili nel fascicolo"
    assert matter["fields"]["descrizione_allegati"] == "Ricorso principale.pdf, decretoGenerico.pdf, ricevuta_pagopa_contributo.pdf"
    documents_by_name = {item["name"]: item for item in matter["documents"]}
    assert documents_by_name["Ricorso principale.pdf"]["id"] == documento.id
    assert documents_by_name["Ricorso principale.pdf"]["suggestedRole"] == "atto_principale"
    assert documents_by_name["Ricorso principale.pdf"]["previewUrl"].endswith(f"/fascicoli/{fascicolo.id}/documenti/{documento.id}/visualizza")
    assert documents_by_name["Ricorso principale.pdf"]["downloadUrl"].endswith(f"/fascicoli/{fascicolo.id}/documenti/{documento.id}/scarica")
    assert documents_by_name["decretoGenerico.pdf"]["id"] == decreto.id
    assert documents_by_name["decretoGenerico.pdf"]["suggestedRole"] == "allegato"
    assert documents_by_name["ricevuta_pagopa_contributo.pdf"]["id"] == ricevuta.id
    assert documents_by_name["ricevuta_pagopa_contributo.pdf"]["suggestedRole"] == "ricevuta_pagamento"


def test_react_user_facing_links_non_espongono_app_v2_prefix():
    pattern = re.compile(
        r"""(?:href|homeHref|importHref|presideHref|appHref|primaryHref|secondaryHref)\s*[:=]\s*["']\/app-v2(?:\/|["'])"""
    )
    roots = [Path("frontend/src"), Path("web/services")]
    allowed = {
        Path("web/services/app_v2_routing.py"),
        Path("web/services/feature_flags.py"),
        Path("frontend/src/app/router.tsx"),
        Path("frontend/src/lib/featureFlags.ts"),
        Path("frontend/src/wizardProData.ts"),
        Path("frontend/src/studioModuleData.ts"),
    }
    offenders = []
    for root in roots:
        for path in root.rglob("*"):
            if path.suffix not in {".py", ".ts", ".tsx"} or path in allowed:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            if pattern.search(text):
                offenders.append(str(path))
    assert offenders == []


def test_react_telematico_scroll_usa_offset_topbar_non_scroll_into_view():
    source = Path("frontend/src/components/TelematicoPage.tsx").read_text(encoding="utf-8")
    assert "function scrollToActiveChannel()" in source
    assert "window.scrollTo({ top, behavior: reducedMotion ? 'auto' : 'smooth' })" in source
    assert "document.querySelector<HTMLElement>('.iu-topbar')" in source
    assert "scrollIntoView" not in source
    assert "focusedChannelFromLocation()" in source

    surface_source = Path("frontend/src/components/TelematicoSurfacePage.tsx").read_text(encoding="utf-8")
    assert "function scrollToSurfaceTarget(targetId: string)" in surface_source
    assert "document.querySelector<HTMLElement>('.iu-topbar')" in surface_source
    assert "window.scrollTo({ top, behavior: reducedMotion ? 'auto' : 'smooth' })" in surface_source
    assert "scrollIntoView" not in surface_source


def test_react_wizard_pst_ricerca_ufficio_non_usa_evento_react_pooled():
    """Regressione reale: scrivere nel campo ufficio non deve rompere la shell.

    React azzera currentTarget prima degli updater funzionali di stato. Il
    wizard deve catturare il valore dell'input prima di chiamare setQuery,
    altrimenti digitando nell'ufficio giudiziario la pagina finisce nella
    error boundary.
    """

    source = Path("frontend/src/components/TelematicoSurfacePage.tsx").read_text(encoding="utf-8")
    broken_pattern = "setQuery((current) => ({\n                        ...current,\n                        ufficio: event.currentTarget.value"
    assert broken_pattern not in source
    assert "const nextOffice = event.currentTarget.value" in source
    assert "ufficio: nextOffice" in source


def test_react_wizard_pst_verifica_local_signer_dal_browser():
    source = Path("frontend/src/components/TelematicoSurfacePage.tsx").read_text(encoding="utf-8")
    css_source = Path("frontend/src/components/TelematicoSurfacePage.css").read_text(encoding="utf-8")
    assert "data.localSigner.browserUrl" in source
    assert "/ping?light=1" in source
    assert 'verifyPstDevice: true' in source
    ricerca = source[source.index("{step === 2 ? ("):source.index('className="iu-tel-acq-form">')]
    assert "Verifica smart card" in ricerca
    assert "checkLocalSigner(false, { verifyPstDevice: true })" in ricerca
    assert 'Local Signer raggiungibile. Nessun token o certificato PST compatibile rilevato.' in source
    assert "iusentra-local-signer://restart" in source
    assert "iframe.src = uri" in source
    assert "link.click()" in source
    assert "window.setTimeout(() => iframe.remove(), 3000)" in source
    assert "isDesktopLocalSignerHost" in source
    assert "portalNeedsLocalSigner && !localSignerDesktopSupported" in source
    assert "Da mobile o tablet il controllo non viene eseguito" in source
    assert "Local Signer non raggiungibile dal browser" in source
    assert "Endpoint provati" not in source
    assert "Dettaglio browser" not in source
    assert "disabled={localSigner.checking || localSigner.unsupported}" in source
    assert "Local Signer non pronto sul PC" not in source
    assert "Local Signer rilevato: certificato PST già confermato sul PC. Proseguo senza riavviare il servizio locale." in source
    assert "if (!checkedSigner && precheckedPstCert)" in source
    assert "checkedSigner = await checkLocalSigner(true)" in source
    assert "let checkedSigner = localSigner.ok ? localSigner : await checkLocalSigner(true)" not in source
    assert "dopo il tentativo di avvio automatico" in source
    assert "ok: reachable" in source
    assert "disabled={busy === 'search' || portalUsesOfficialAssistant || (portalNeedsLocalSigner && !localSignerDesktopSupported) || (portal === 'pst' && pstSchemaHintPending)}" in source
    assert "REACT_PST_SESSION_KEY" in source
    assert "localSignerJson('/pst/preflight-auth'" not in source
    assert "localSignerJson('/pst/ricerca-snapshot'" in source
    assert "localSignerJson('/pst/ricerca'" in source
    assert "localSignerPstFascicoloSnapshotJob" in source
    assert "localSignerJson('/pst/fascicolo-snapshot-job'" in source
    assert "localSignerJson(`/pst/jobs/${encodeURIComponent(jobId)}`" in source
    assert "localSignerPstDownloadBatchJob" in source
    assert "localSignerJson('/pst/download-documenti-batch-job'" in source
    assert "localSignerJson('/portal-assistant/session/start'" in source
    assert "{official && !portalUsesOfficialAssistant ?" in source
    assert "'/pst/download-documento'" not in source
    assert "const prepared = await ensurePstPortalSession(tribunale)" not in source
    assert "ensurePstPortalSession" not in source
    assert ".iu-tel-local-signer-card .iu-tel-acq-actions button:not(:disabled)" in css_source
    assert ".iu-tel-acq-actions button:not(:disabled)" in css_source
    assert ".iu-tel-acq-actions button:focus-visible:not(:disabled)" in css_source
    assert ".iu-tel-acq-actions button:hover:not(:disabled) *" in css_source
    assert "background:#1d4ed8 !important;" in css_source
    assert "mix-blend-mode:normal !important;" in css_source
    assert ".iu-tel-acq-status button:hover:not(:disabled)" in css_source
    assert ".iu-tel-local-signer-card .iu-tel-acq-actions button:disabled" in css_source
    assert ".iu-tel-local-signer-inline button:focus-visible:not(:disabled)" in css_source
    assert "const exactPstSearch = Boolean(asText(searchQuery.numero) && asText(searchQuery.anno))" in source
    assert "nome_parte: exactPstSearch ? '' : (searchQuery.assistito || searchQuery.controparte)" in source
    assert "cf_parte: exactPstSearch ? '' : searchQuery.cf" in source
    assert "codiceFiscale: extractItalianFiscalCode(" in source
    assert "function coercePstCertificate(value: unknown): PstCertificate | null" in source
    assert "function certificateMatchesPstPreferences" in source
    assert "const LOCAL_SIGNER_PST_SEARCH_TIMEOUT_MS = 360_000" in source
    assert "const LOCAL_SIGNER_PST_DOWNLOAD_TIMEOUT_MS = 480_000" in source
    assert "const LOCAL_SIGNER_PST_STATUS_TIMEOUT_MS = 60_000" in source
    assert "function statusHasPstCertificatePreference" in source
    assert "const statusForPstCertificate = async (): Promise<JsonRecord>" in source
    assert "const certificateStatus = await statusForPstCertificate()" in source
    assert "beginLocalSignerForegroundGrant()" in source
    assert "waitLocalSignerForegroundGrant(localSignerJson, foregroundGrant)" in source
    assert "foreground_nonce: foregroundNonce" in source
    run_search = source[source.index("const runSearch = async"):source.index("useEffect(() =>", source.index("const runSearch = async"))]
    assert run_search.index("beginLocalSignerForegroundGrant()") < run_search.index("const operation = executeSearch(")


def test_office_documents_portale_pst_consulta_nell_app_con_catalogo_completo():
    source = Path("frontend/src/components/OfficeDocumentsPanel.tsx").read_text(encoding="utf-8")
    assert "Visualizza direttamente nell’app i documenti disponibili presso l’ufficio" in source
    assert "localSignerJson('/pst/ricerca-snapshot'" in source
    assert "localSignerJson('/pst/fascicolo-snapshot-job'" not in source
    assert "localSignerJson('/pst/ricerca-snapshot-job'" not in source
    assert "search_only: false" in source
    assert "include_full_snapshot: true" in source
    assert "single_interactive_batch: true" in source
    assert "const rows = completeCatalogRows(nextSnapshot, result)" in source
    assert "servizio_pst_preferito: text(hint.servizio_pst_preferito" in source
    search_block = source[source.index("const runSearchOperation"):source.index("const runImportOperation")]
    assert "localSignerJson(`/pst/jobs/${encodeURIComponent(jobId)}`" not in search_block
    assert "id_fascicolo: source.idFascicoloPortale || source.externalId" not in search_block
    assert "officialPstAccessUrl" not in source
    assert "Seleziona tutto</button>" in source
    assert "Seleziona non acquisiti</button>" in source
    assert "Deseleziona tutto</button>" in source
    assert 'aria-label="Formato per i documenti selezionati"' in source
    assert "<option value=\"copia\">Copia</option>" in source
    assert "<option value=\"originale\">Originale</option>" in source
    assert "const cert = await ensureCertificate(localSignerJson)" in source
    assert "const schemaPayload = await serverJson(`/api/v1/ui/telematico/pst/schema-hint?${params.toString()}`)" in source
    assert "localSignerJson('/pst/download-documenti-batch-job'" in source
    assert "localSignerJson('/pst/download-documenti-batch'," not in source
    assert "window.setTimeout(resolve, 1_000)" in source
    assert "setDownloadProgress" in source
    assert "documenti elaborati" in source
    assert "const selectedDocuments = useMemo(() => documents.filter((doc) => selection.includes(doc.key))" in source
    assert "setSelection(documents.map((doc) => doc.key))" in source
    assert "disabled={doc.acquired || Boolean(busy)}" not in source
    assert "non_duplicare_documenti: true" in source
    assert "solo_nuovi: false" in source
    assert "report.integrita_verificata !== true" in source
    assert "function formatWait(seconds: number): string" in source
    assert "function searchWaitHint(seconds: number): string" in source


def test_local_signer_foreground_react_usa_un_solo_protocollo_e_preserva_click_contestuale():
    helper = Path("frontend/src/features/telematico/localSignerForeground.ts").read_text(encoding="utf-8")
    fascicoli = Path("frontend/src/components/FascicoliPage.tsx").read_text(encoding="utf-8")

    assert helper.count("link.click()") == 1
    assert "iframe" not in helper
    assert "navigator.userActivation.isActive" in helper
    assert "iusentra-local-signer://foreground?nonce=" in helper
    assert "'/foreground/status'" in helper
    context = fascicoli[
        fascicoli.index("const openOfficeDocumentsFromContext"):
        fascicoli.index("const openContributoUnificatoFromContext")
    ]
    assert context.index("beginLocalSignerForegroundGrant()") < context.index("setContextMenu(null)")
    assert "foregroundGrant," in context
    assert "useState<OfficeDocumentsOpenRequest | null>(null)" in fascicoli


def test_local_signer_verifica_avvia_autoaggiornamento_se_versione_vecchia():
    source = Path("frontend/src/components/TelematicoSurfacePage.tsx").read_text(encoding="utf-8")

    unsupported_block = source[
        source.index("if (!localSignerDesktopSupported)"):
        source.index("if (tryStart) requestLocalSignerStart()")
    ]
    ping_start = source.index("const endpoint = localSignerEndpoint('/ping?light=1', baseUrl)")
    set_status = source.index("if (!options.silent) setLocalSigner(next)", ping_start)
    auto_update = source.index("if (outdated && reachable && !options.silent)", ping_start)
    return_next = source.index("return next", set_status)

    assert "updateLocalSignerAutomatically" not in unsupported_block
    assert "LOCAL_SIGNER_DEFAULT_BASE_URLS" in source
    assert "http://127.0.0.1:27272" in source
    assert "http://localhost:27272" in source
    assert "localSignerBrowserJson(endpoint, undefined, options.timeoutMs || 3500)" in source[ping_start:set_status]
    assert "localSignerFetchJson" in source
    assert "localSignerXhrJson" in source
    assert "XMLHttpRequest bloccato dal browser" not in source
    assert "Canale locale non raggiungibile dal browser" in source
    assert "Local Signer non raggiungibile dal browser" in source
    assert set_status < auto_update < return_next
    assert "const updated = await updateLocalSignerAutomatically()" in source[auto_update:return_next]
    assert "return updated || next" in source[auto_update:return_next]


def test_local_signer_cors_permette_accept_per_preflight_browser():
    for path in ("tools/local_signer.py", "tools/dist/local_signer.py"):
        source = Path(path).read_text(encoding="utf-8")
        assert "Accept, Content-Type, X-Signer-Token, X-Requested-With" in source


def test_react_wizard_pst_anteprima_riusa_snapshot_ricerca_rg():
    source = Path("frontend/src/components/TelematicoSurfacePage.tsx").read_text(encoding="utf-8")
    assert "function pstCatalogRows(...sources: JsonRecord[]): JsonRecord[]" in source
    assert "function pstCatalogDocuments(preview: JsonRecord): JsonRecord[]" in source
    assert "source.documenti_catalogo" in source
    assert "sections.allegati" in source
    assert "const signerDocumenti = pstCatalogRows(signerPayload)" in source
    assert "...(searchDocumenti.length ? { documenti: searchDocumenti } : {})" in source
    assert "const rawDocumenti = pstCatalogRows(activeSelection.raw)" in source
    assert "snapshot = { fascicolo: activeSelection.raw, documenti, catalogo: documenti }" in source
    assert "function pstDocumentHasDirectPortalDownload(row: JsonRecord): boolean" in source
    assert "downloadDocumentoSemplice.action" in source
    assert "const hasSearchSnapshotPayload = Object.keys(snapshot).length > 0" in source
    assert "const hasSearchSnapshotDocuments = hasSearchSnapshotPayload" in source
    assert "const hasCompleteSearchSnapshotDocuments = hasSearchSnapshotDocuments" in source
    assert "const previewCatalogDocuments = useMemo(() => pstCatalogDocuments(preview), [preview])" in source
    assert "previewCatalogDocuments.map((doc, index)" in source
    assert "previewDocuments.slice(0, 24)" not in source

    assert "Uso il catalogo documenti completo" in source
    assert "Uso i documenti gi" in source
    cached_branch = source.split("if (hasSearchSnapshotPayload)", 1)[1].split("} else {", 1)[0]
    fallback_branch = source.split("if (hasSearchSnapshotPayload)", 1)[1].split("} else {", 1)[1].split("payload = await portalJson(portal, 'preview'", 1)[0]
    assert "localSignerPstFascicoloSnapshotJob" not in cached_branch
    assert "localSignerPstFascicoloSnapshotJob" in fallback_branch
    assert "if (!documenti.length && !Object.keys(snapshot).length) throw refreshError" in fallback_branch
    assert "Apro l\\'anteprima con i documenti" in fallback_branch
    assert "localSignerJson(`/ping${signerCertPreferenceQuery(certificateStatus)}`" in source
    assert "const payload = await localSignerJson(`/seleziona-certificato${signerCertPreferenceQuery(certificateStatus)}`" in source
    assert "const pstAttorneyFiscalCode = (cert?: PstCertificate | null)" in source
    assert "cert?.codiceFiscale || status.codice_fiscale_avvocato || ''" in source
    assert "status.codice_fiscale_avvocato || cert?.codiceFiscale" not in source
    assert "cf_avvocato_fonte: pstCfSourceForDiagnostic" in source
    assert "cf_avvocato: pstCfForDiagnostic" in source
    assert "cf_avvocato: exactPstSearch ? ''" not in source
    assert "function ministerialHintsFromQuery(query: AcquisitionQuery): JsonRecord" in source
    assert "Tabella ministeriale" in source
    assert "Lavoro e previdenza" in source
    assert "Cassazione penale" in source
    assert "...ministerialHintsFromQuery(query)" in source
    assert "const pstHasPartySearch = () => Boolean(" in source
    assert "const pstHasYearSearch = () => portal === 'pst' && Boolean(asText(query.anno) && !asText(query.numero) && !pstHasPartySearch())" in source
    assert "const pstHasSearchCriteria = () => pstHasExactOrPartySearch() || pstHasYearSearch()" in source
    assert "un anno per vedere l'elenco fascicoli" in source
    assert "pstHasYearSearch() ? 'Cerca fascicoli' : 'Cerca fascicolo'" in source
    assert "const runPreview = async (activeSelection: AcquisitionResult | null = selection)" in source
    assert "if (portal === 'pst' && pstHasYearSearch()) void runPreview(result)" in source
    assert "const signerRows = asList(signerPayload.fascicoli || signerPayload.results)" in source
    assert "const snapshotFascicolo = asRecord(snapshot.fascicolo)" in source
    assert "const sourceRows = signerRows.length" in source
    assert "pst_session_id: session?.sessionId || ''" in source
    assert "function coercePstSessionFromPayload" in source
    assert "const session = activePstSessionFor(tribunale, cert)" in source
    assert "coercePstSessionFromPayload(selection?.raw?.pst_session, tribunale, cert)" in source
    assert "coercePstSessionFromPayload(preview.pst_session, tribunale, cert)" in source
    assert "function acquisitionInitialMappingMode" in source
    assert "mode: acquisitionInitialMappingMode(initialTargetFascicoloId)" in source
    assert "target_fascicolo_id: initialTargetFascicoloId" in source
    assert "const mappingTargetOptions = useMemo(() => {" in source
    assert "add(initialTargetFascicoloId, 'Pratica locale selezionata')" in source
    assert "params.get('mode')" in source
    assert "params.get('fascicolo_id')" in source
    assert "Step 4 - Cosa scaricare" in source
    assert "Step 4 - File ufficiali da registrare" in source
    assert "Scarico separato dall'importazione finale" in source
    assert "Registrazione separata dalla consegna ufficiale" in source
    assert "Documenti da scaricare:" in source
    assert "Vai alla destinazione" in source
    assert "Step 4 - Selezione" not in source
    assert "Scarica selezionati" in source
    assert "Scarica tutti" in source
    assert "Scarica selezionati dal PST" not in source
    assert "Scarica tutti dal PST" not in source
    assert "selectedDocumentKeys" in source
    assert "targetedPreviewDocumentKeys.length === 1" in source
    assert "Acquisizione mirata: seleziona un solo provvedimento originale del portale." in source
    assert "Verifica bloccata: seleziona un solo provvedimento originale del portale." in source
    assert "Importazione bloccata: il presidio richiede un solo provvedimento originale del portale." in source
    assert "disabled={targetDocument.singleDocument}" in source
    assert "downloadSelectedPstDocuments" in source
    assert "coercePstSessionFromPayload(payload.pst_session, tribunale, cert)" in source
    assert "full_snapshot: completeSearchSnapshot" in source
    assert "await runImport(merged)" in source
    download_handler = source.split("const downloadSelectedPstDocuments = async", 1)[1].split("async function runImport", 1)[0]
    assert "invalidateImportCheck()" not in download_handler
    assert "filterPreviewForSelectedDocuments" in source
    assert "filterDownloadedFilesForSelectedPstDocuments" in source
    assert "missingPstDocumentsForDownload" in source
    assert "downloadedPstDocumentKeySet" in source
    assert "pstDocumentsMatch(file, doc)" in source
    assert "downloaded ? 'Scaricato' : selected ? 'Da scaricare' : 'Escluso'" in source
    assert "Usa pratica esistente" in source
    assert "Importa nel fascicolo" in source
    assert "Step 7 - Importa nel fascicolo" in source
    assert "Riepilogo importazione finale" in source
    assert "Importa nel fascicolo selezionato" in source
    assert "Crea pratica e importa" in source
    assert "function importResultRedirectHref(result: JsonRecord): string" in source
    assert "payload.documenti_url" in source
    assert "nested.documenti_url" in source
    assert "summary.documenti_url" in source
    assert "#sezione-documenti-fascicolo" in source
    assert "const importRedirectHref = importResultRedirectHref(payload)" in source
    assert "window.location.assign(importRedirectHref)" in source
    assert "Importazione completata. Apro il fascicolo importato." in source
    assert "Fascicolo importato" in source
    assert "Importazione completata. Fascicolo registrato nel gestionale." not in source
    assert "il collegamento al fascicolo non è stato restituito" in source
    assert "Importazione completata o presa in carico dal gestionale operativo" not in source
    assert "Importa nel gestionale" not in source
    assert "Import completato" not in source
    assert "Vai alla destinazione" in source
    assert "Scegli destinazione" not in source
    assert "Aggiorna pratica esistente" not in source
    assert "Collega a pratica esistente" not in source
    assert "Fascicolo locale da aggiornare" not in source
    assert "Fascicolo locale target" not in source
    assert "Dati fascicolo" in source
    assert "Documenti nel fascicolo" in source
    assert "function AcquisitionProgressView" in source
    assert "iu-tel-acq-progress" in source
    assert source.count("<AcquisitionProgressView progress={importProgress} />") == 1
    assert "Visualizzazione fascicolo PST" in source
    assert "Consultazione PST ancora in attesa" in source
    assert "Scaricamento documenti dal PST" in source
    assert "function pstPreviewDocumentIsDownloadable" in source
    assert "rawPreviewDocumentTitle" in source
    assert "function pstPreviewDocumentContentKey" in source
    assert "seenContent" in source
    assert "Aggiorno scheda ministeriale, allegati e comunicazioni disponibili" in source
    run_preview_source = source.split("const runPreview = async", 1)[1].split("const runAnalysis = async", 1)[0]
    assert "localSignerPstFascicoloSnapshotJob({" in run_preview_source
    assert "localSignerJson('/pst/fascicolo-snapshot'" not in run_preview_source
    assert "if (!documenti.length && !Object.keys(snapshot).length) throw refreshError" in run_preview_source


def test_react_documenti_ufficio_fonde_tutti_i_rami_catalogo_e_allegati():
    source = Path("frontend/src/components/OfficeDocumentsPanel.tsx").read_text(encoding="utf-8")

    assert "snapshot.documenti_catalogo" in source
    assert "result.documenti_catalogo" in source
    assert "sections.allegati" in source
    assert "resultSections.allegati" in source
    assert "row.documenti_extra" in source
    assert "row.docsSecondari" in source
    assert "const rows = completeCatalogRows(nextSnapshot, result)" in source
    assert "Catalogo ricevuto nel lotto PST unico" in source


def test_react_fascicolo_distingue_mancanza_di_audit_da_mancanza_di_documenti():
    source = Path("frontend/src/components/FascicoliPage.tsx").read_text(encoding="utf-8")

    assert "Non è disponibile una registrazione dell'acquisizione." in source
    assert "Questo non significa che il fascicolo sia privo di documenti" in source
    assert "Nessuna acquisizione o sincronizzazione tecnica registrata." not in source


def test_import_studio_telematico_react_pubblica_exe_e_barra_avanzamento():
    data_source = Path("frontend/src/quickOrganizerImportData.ts").read_text(encoding="utf-8")
    page_source = Path("frontend/src/components/QuickOrganizerImportPage.tsx").read_text(encoding="utf-8")
    css_source = Path("frontend/src/components/QuickOrganizerImportPage.css").read_text(encoding="utf-8")
    api_source = Path("web/blueprints/api_v1_react.py").read_text(encoding="utf-8")

    assert "/static/tools/PreparaPacchettoPratiche.exe" in data_source
    assert "/static/tools/PreparaPacchettoPratiche.exe" in api_source
    assert "/static/tools/PreparaPacchettoStudioTelematico.exe" not in data_source
    assert "/static/tools/PreparaPacchettoStudioTelematico.exe" not in api_source
    assert "/static/tools/prepara_import_studio_telematico.ps1" not in data_source
    assert "/static/tools/prepara_import_studio_telematico.ps1" not in api_source
    assert "type WorkProgress" in page_source
    assert "function WorkProgressBar" in page_source
    assert "sourcePath" in page_source
    assert "Pacchetto grande sul PC" in page_source
    assert "localPathEnabled" in data_source
    assert "Controllo con avvisi" in page_source
    assert "ZIP preparato dalla postazione autorizzata completa" in page_source
    assert "stage_referenced_package" in api_source
    assert "<WorkProgressBar progress={workProgress} />" in page_source
    assert "Caricamento e controllo del pacchetto in corso" in page_source
    assert "Importazione in corso" in page_source
    assert 'label="ATTI"' not in page_source
    assert 'label="EMAILS"' not in page_source
    assert "cartelle ATTI" not in page_source
    assert "documenti da ATTI" not in page_source
    assert "EMAILS risultano" not in page_source
    assert "Acquisizione guidata di pratiche, clienti, parti, documenti da ATTI" not in api_source
    assert ".iu-st-import-progress" in css_source
    assert ".iu-st-import-local-path" in css_source


def test_portale_acquisizione_accetta_alias_fascicolo_id_per_mapping():
    page = Path("frontend/src/components/TelematicoSurfacePage.tsx").read_text(encoding="utf-8")

    for alias in ("id_fasc", "fascicolo_id", "target_fascicolo_id"):
        assert f"params.get('{alias}')" in page
    assert "params.get('mode')" in page
    assert "targetFascicoloId ? 'update_existing' : 'create_new'" in page
    assert "<span>Fascicolo locale</span>" in page
    assert "updateMapping('target_fascicolo_id'" in page


def test_portale_acquisizione_legacy_step4_preseleziona_aggiorna_pratica(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)

    cliente_repo = GestioneClienti(db_path=app.config["CLIENTI_DB"])
    cliente = cliente_repo.nuovo(TipoCliente.PERSONA_FISICA, nome="Mario", cognome="Rossi")
    fascicoli = GestioneFascicoli(
        db_path=app.config["FASCICOLI_DB"],
        documents_dir=app.config["FASCICOLI_DOCS"],
        archive_dir=app.config["FASCICOLI_ARCH"],
    )
    fascicolo = fascicoli.nuovo(
        "Pratica PST da aggiornare",
        TipoFascicolo.CIVILE,
        id_cliente=cliente.id,
        nome_cliente=cliente.nome_completo,
        tribunale="Tribunale di Milano",
        numero_rg="466",
        anno_rg=date.today().year,
    )

    with app.test_client() as client:
        _login(client)
        response = client.get(
            f"/polisWeb/acquisizione?fascicolo_id={fascicolo.id}&mode=update_existing&portale=pdp&_external=1",
            follow_redirects=True,
        )

    html = response.get_data(as_text=True)
    assert response.status_code == 200
    assert 'id="root"' in html
    assert response.request.path == "/portali/pst/acquisizione"
    assert "_external" not in response.request.args
    assert "portale" not in response.request.args
    assert response.request.args["fascicolo_id"] == fascicolo.id
    assert response.request.args["mode"] == "update_existing"


def test_react_wizard_acquisizione_portale_usa_endpoint_operativi_reali(tmp_path: Path):
    """Il wizard React deve poter chiamare la stessa filiera del vecchio wizard.

    Il test non finge il download dal portale: verifica invece che ogni endpoint
    operativo resti raggiungibile e risponda JSON controllato, anche quando il
    canale non ha una sessione Local Signer o una selezione valida.
    """

    app = _app(tmp_path)
    _crea_operatore(app)

    with app.test_client() as client:
        _login(client)
        status = client.get("/api/portali/pst/acquisizione/status")
        search = client.post(
            "/api/portali/pst/acquisizione/search",
            json={"ufficio": "Tribunale di Milano", "numero": "139", "anno": "2023"},
        )
        preview = client.post("/api/portali/pst/acquisizione/preview", json={})
        analyze = client.post("/api/portali/pst/acquisizione/analyze", json={})
        import_response = client.post("/api/portali/pst/acquisizione/import", json={})
        import_payload = client.post(
            "/api/portali/pst/acquisizione/importa-payload",
            json={"payload": {"selection": {}, "preview": {}}},
        )

    for response in (status, search, preview, analyze, import_response, import_payload):
        assert response.status_code == 200
        assert response.is_json

    assert status.get_json()["ok"] is True
    assert "status" in status.get_json()
    assert "results" in search.get_json()
    assert "preview" in preview.get_json()
    assert "analysis" in analyze.get_json()
    assert "errore" in import_response.get_json()
    assert "errore" in import_payload.get_json()


def test_route_importa_pratica_pst_resta_raggiungibile_dalla_nav(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)

    with app.test_client() as client:
        _login(client)
        response = client.get("/portali/pst/acquisizione")
        legacy = client.get("/portali/pst/acquisizione?_legacy=1")
        shortcut = client.get("/polisWeb/acquisizione")
        _, search_route = app.url_map.bind("").match(
            "/api/portali/pst/acquisizione/search", method="POST",
        )
        legacy_shortcut = client.get("/polisWeb/acquisizione?_legacy=1")

    html = response.get_data(as_text=True)
    assert response.status_code == 200
    assert "IUSENTRA - React Shell" in html
    assert '<html lang="it" class="react-shell-document">' in html
    assert 'id="root"' in html
    assert "Importa pratica da PST" in Path("frontend/src/studioModuleData.ts").read_text(encoding="utf-8")
    legacy_html = legacy.get_data(as_text=True)
    assert legacy.status_code == 200
    assert search_route["portale"] == "pst"
    assert "IUSENTRA - React Shell" in legacy_html
    assert shortcut.status_code in {302, 303}
    assert shortcut.headers["Location"].endswith("/portali/pst/acquisizione")
    assert legacy_shortcut.status_code in {302, 303}
    assert legacy_shortcut.headers["Location"].endswith("/portali/pst/acquisizione?_legacy=1")


def test_route_ufficiali_primo_blocco_servono_react_anche_con_parametro_storico(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)

    cliente_repo = GestioneClienti(db_path=app.config["CLIENTI_DB"])
    cliente = cliente_repo.nuovo(TipoCliente.PERSONA_FISICA, nome="Mario", cognome="Rossi")
    fascicoli = GestioneFascicoli(
        db_path=app.config["FASCICOLI_DB"],
        documents_dir=app.config["FASCICOLI_DOCS"],
        archive_dir=app.config["FASCICOLI_ARCH"],
    )
    fascicolo = fascicoli.nuovo(
        "Primo blocco React",
        TipoFascicolo.CIVILE,
        id_cliente=cliente.id,
        nome_cliente=cliente.nome_completo,
        tribunale="Tribunale di Milano",
        numero_rg="123",
        anno_rg=date.today().year,
    )

    with app.test_client() as client:
        _login(client)

        for path in (
            "/",
            "/workspace-intelligente",
            "/global-search",
            "/agenda",
            "/agenda/nuovo",
            "/fascicoli",
            "/fascicoli/archivio",
            "/fascicoli/esporta",
            "/fascicoli/nuovo",
            f"/fascicoli/{fascicolo.id}",
            f"/fascicoli/{fascicolo.id}/deposito/prepara",
            f"/fascicoli/{fascicolo.id}/modifica",
            f"/fascicoli/{fascicolo.id}/quadro",
        ):
            response = client.get(path)
            html = response.get_data(as_text=True)
            assert response.status_code == 200, path
            assert '<html lang="it" class="react-shell-document">' in html
            assert 'id="root"' in html

        classic_dashboard = client.get("/?_legacy=1")
        classic_workspace = client.get("/workspace-intelligente?_legacy=1")
        classic_search = client.get("/global-search?_legacy=1")
        classic_agenda = client.get("/agenda?_legacy=1")
        classic_fascicoli = client.get("/fascicoli?_legacy=1")

    assert classic_dashboard.status_code == 200
    assert classic_workspace.status_code == 200
    assert classic_search.status_code == 200
    assert classic_agenda.status_code == 200
    assert classic_fascicoli.status_code == 200
    # Panoramica e agenda: viste Jinja tolte, anche il vecchio parametro apre React.
    assert 'id="root"' in classic_dashboard.get_data(as_text=True)
    assert 'id="root"' in classic_agenda.get_data(as_text=True)
    assert 'id="root"' in classic_fascicoli.get_data(as_text=True)


def test_react_route_gate_copre_rotte_profonde_e_preserva_contratti_operativi(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)

    cliente_repo = GestioneClienti(db_path=app.config["CLIENTI_DB"])
    cliente = cliente_repo.nuovo(TipoCliente.PERSONA_FISICA, nome="Giulia", cognome="Bianchi")
    soggetti = GestioneSoggetti(app.config["SOGGETTI_DB"], app.config["SOGGETTI_PARTI_DB"])
    soggetto = soggetti.crea(TipoSoggetto.PERSONA_FISICA, nome="Mario", cognome="Verdi")
    fascicoli = GestioneFascicoli(
        db_path=app.config["FASCICOLI_DB"],
        documents_dir=app.config["FASCICOLI_DOCS"],
        archive_dir=app.config["FASCICOLI_ARCH"],
    )
    fascicolo = fascicoli.nuovo(
        "Rotta profonda React",
        TipoFascicolo.CIVILE,
        id_cliente=cliente.id,
        nome_cliente=cliente.nome_completo,
        tribunale="Tribunale di Milano",
    )
    fascicolo_penale = fascicoli.nuovo(
        "Rotta penale legacy",
        TipoFascicolo.PENALE,
        id_cliente=cliente.id,
        nome_cliente=cliente.nome_completo,
        tribunale="Tribunale di Milano",
    )
    scadenza = GestioneScadenziario(db_path=app.config["SCADENZIARIO_DB"]).nuova(
        "Deposito nota",
        TipoTermine.DEPOSITO_MEMORIA,
        date.today().isoformat(),
        id_fascicolo=fascicolo.id,
    )

    with app.test_client() as client:
        _login(client)
        for path in (
            f"/clienti/{cliente.id}",
            f"/clienti/{cliente.id}/cartella",
            f"/clienti/{cliente.id}/faldone",
            f"/clienti/{cliente.id}/portale",
            f"/fascicoli/{fascicolo.id}/quadro",
            f"/scadenziario/{scadenza.id}",
            f"/scadenziario/{scadenza.id}/modifica",
            f"/soggetti/{soggetto.id}",
            "/impostazioni",
            "/impostazioni-studio",
            "/impostazioni?tab=pec",
            "/impostazioni?tab=firma",
            "/impostazioni?tab=ai",
            "/impostazioni?tab=pagamenti",
            "/impostazioni?tab=notifiche",
            "/impostazioni?tab=backup",
            "/impostazioni?tab=calendario",
            "/impostazioni/calendario",
            "/impostazioni/pagamenti",
            "/impostazioni/sdi",
            "/notifiche",
            "/notifiche-whatsapp",
            "/backup",
            "/sincronizzazione-calendari",
            "/sito-studio/articoli/1/modifica",
        ):
            response = client.get(path)
            html = response.get_data(as_text=True)
            assert response.status_code == 200, path
            assert '<html lang="it" class="react-shell-document">' in html, path
            assert 'id="root"' in html, path

        legacy_cartella_redirect = client.get(f"/clienti/{cliente.id}/cartella?_legacy=1&tab=timeline", follow_redirects=False)
        legacy_cartella = client.get(f"/clienti/{cliente.id}/cartella?_legacy=1&tab=timeline", follow_redirects=True)

        for path in (
            f"/fascicoli/{fascicolo.id}/copertina",
            "/scadenziario/export.ics",
            f"/scadenziario/{scadenza.id}/completa",
        ):
            response = client.get(path, follow_redirects=True)
            html = response.get_data()
            assert b"IUSENTRA - React Shell" not in html, path
            assert b'<html lang="it" class="react-shell-document">' not in html, path

        pdp = client.get(f"/fascicoli/{fascicolo_penale.id}/penale/pdp?_legacy=1")
        assert pdp.status_code == 302
        assert pdp.headers["Location"] == f"/fascicoli/{fascicolo_penale.id}#penale-pdp"

        for path in (
            f"/fascicoli/{fascicolo.id}/deposito/prepara?_legacy=1",
            "/portali/pdp/acquisizione",
            "/portali/pat/acquisizione",
            "/portali/ptt/acquisizione",
            "/portali/sigit/acquisizione",
        ):
            response = client.get(path, follow_redirects=True)
            html = response.get_data(as_text=True)
            assert "IUSENTRA - React Shell" in html, path
            assert '<html lang="it" class="react-shell-document">' in html, path

        articolo_non_valido = client.get("/sito-studio/articoli/art-1/modifica")
        assert articolo_non_valido.status_code == 404

        legacy = client.get("/impostazioni?tab=pec&_legacy=1")
        firma_operativa = client.get("/impostazioni?tab=firma")
        api = client.get("/api/v1/ui/dashboard", headers={"X-API-Key": "react-test-key"})
        csv = client.get("/fascicoli/export.csv")
        ics = client.get("/agenda/export.ics")
        visualizza = client.get(f"/fascicoli/{fascicolo.id}/documenti/documento-assente/visualizza")
        post = client.post(
            f"/fascicoli/{fascicolo.id}/stato",
            data={"stato": StatoFascicolo.ARCHIVIATO.value},
            follow_redirects=False,
        )

    # Nessun rinvio alla vista classica: la cartella è solo React anche col vecchio parametro.
    assert legacy_cartella_redirect.status_code == 200
    assert 'id="root"' in legacy_cartella_redirect.get_data(as_text=True)
    legacy_cartella_html = legacy_cartella.get_data(as_text=True)
    assert legacy_cartella.status_code == 200
    assert '<html lang="it" class="react-shell-document">' in legacy_cartella_html
    assert 'id="root"' in legacy_cartella_html
    assert "clienti/cartella.html" not in legacy_cartella_html
    assert legacy.status_code == 200
    assert 'id="root"' in legacy.get_data(as_text=True)
    assert firma_operativa.status_code == 200
    assert 'id="root"' in firma_operativa.get_data(as_text=True)
    assert api.status_code == 200
    assert api.is_json
    assert "IUSENTRA - React Shell" not in api.get_data(as_text=True)
    assert csv.status_code == 200
    assert "IUSENTRA - React Shell" not in csv.get_data(as_text=True)
    assert ics.status_code == 200
    assert "IUSENTRA - React Shell" not in ics.get_data(as_text=True)
    assert "IUSENTRA - React Shell" not in visualizza.get_data(as_text=True)
    assert post.status_code in {302, 303}


def test_route_gate_non_promuove_moduli_studio_telematico_admin_incompleti():
    from web.bootstrap.react_route_gate import _excluded, _normalise_path

    assert _excluded("/admin/osservabilita")
    # Checklist degli atti e percorso guidato: migrati in React nella 2.413.0.
    assert not _excluded("/checklist") and not _excluded("/checklist/decreto_ingiuntivo")
    # Catalogo e funzioni della ex cabina applicazioni: ApplicazionePage React (2.419.0).
    assert not _excluded("/applicazioni") and not _excluded("/applicazioni/verifica_iban")
    assert _excluded("/applicazioni/verifica_iban/altro")

    for raw in (
        "/portali/pdp/acquisizione",
        "/portali/pat/acquisizione",
        "/portali/ptt/acquisizione",
        "/portali/sigit/acquisizione",
        "/portali/pst/acquisizione",
        "/guida/firma-digitale",
        "/pat",
        "/pdp",
        "/polisWeb",
        "/servizi-telematici",
        "/sigit",
        "/telematico",
        "/tribunali",
    ):
        path = _normalise_path(raw)
        assert not _excluded(path), path

    for raw in (
        "/studio",
        "/amministrazione",
        "/utenti",
        "/profili",
        "/registro-attivita",
        "/admin/database",
        "/audit",
        "/backup",
        "/incassi-pagamenti",
        "/privacy/registro",
        "/privacy/registro/nuovo",
        "/sito-studio",
        "/sito-studio/builder",
        "/sito-studio/redazione-ai",
        "/sito-studio/articoli/2/modifica",
        "/scadenziario",
        "/scadenziario/nuova",
        "/scadenziario/scad-react",
        "/scadenziario/scad-react/modifica",
        "/statistiche",
        "/impostazioni",
        "/impostazioni-studio",
        "/impostazioni/pagamenti",
        "/impostazioni/calendario",
        "/impostazioni/sdi",
        "/notifiche",
        "/notifiche-whatsapp",
        "/sincronizzazione-calendari",
        "/fatturazione",
        "/preventivi",
        "/compensi-forensi",
        "/tariffario",
        "/documenti",
        "/redazione-atti",
        "/template-atti",
        "/template-atti/catalogo",
        "/ricerca-legale",
        "/legal-intelligence",
        "/legal-intelligence/news",
        "/legal-intelligence/mediazione",
        "/giurisprudenza",
        "/giurisprudenza/nuova",
        "/deposito/checklist",
        "/strumenti-legali",
        "/strumenti-operativi",
    ):
        assert not _excluded(_normalise_path(raw)), raw
    assert _excluded(_normalise_path("/deposito/checklist/download"))
    assert _excluded(_normalise_path("/privacy/registro/ABC123/elimina"))
    assert _excluded(_normalise_path("/scadenziario/export.ics"))
    assert _excluded(_normalise_path("/scadenziario/bulk-completa"))
    assert _excluded(_normalise_path("/scadenziario/scad-react/completa"))
    assert not _excluded(_normalise_path("/sito-studio/articoli/2/modifica"))
    assert _excluded(_normalise_path("/sito-studio/articoli/art-1/modifica"))


def test_impostazioni_react_api_redige_segreti_e_salva_configurazioni(tmp_path: Path):
    from pct.config_studio import GestioneConfigStudio

    config_path = tmp_path / "config" / "studio.json"
    app = _app(tmp_path)
    manager = GestioneConfigStudio(str(config_path))
    cfg = manager.config
    cfg.pec.password = "pec-super-segreta"
    cfg.smtp.password = "smtp-super-segreta"
    cfg.firma.password = "firma-super-segreta"
    cfg.whatsapp.twilio_token = "twilio-super-segreto"
    cfg.whatsapp.callmebot_key = "callmebot-super-segreta"
    manager.aggiorna(cfg)

    with app.test_client() as client:
        response = client.get("/api/v1/ui/impostazioni", headers={"X-API-Key": "react-test-key"})
        save_pec = client.post(
            "/api/v1/ui/impostazioni/pec",
            json={
                "indirizzo": "studio.nuovo@pec.example.it",
                "password": "",
                "smtp_host": "smtp.pec.example.it",
                "smtp_port": 465,
                "imap_host": "imap.pec.example.it",
                "imap_port": 993,
                "use_ssl": True,
            },
            headers={"X-API-Key": "react-test-key"},
        )
        save_firma = client.post(
            "/api/v1/ui/impostazioni/firma",
            json={
                "backend_preferito": "pkcs11",
                "cf_avvocato": "RSSMRA80A01H501Z",
                "visible_signature_mode": "basso_sinistra",
            },
            headers={"X-API-Key": "react-test-key"},
        )
        save_studio = client.post(
            "/api/v1/ui/impostazioni/studio",
            json={
                "nome": "Studio Legale Test",
                "avvocato": "Avv. Test",
                "qualifica_professionale": "Patrocinante in Cassazione",
                "numero_iscrizione_albo": "123",
                "ordine_avvocati": "Palmi",
                "piva": "",
                "cf": "",
                "indirizzo": "Via del Foro 1",
                "city": "Palmi",
                "province": "RC",
                "patron_name": "",
                "patron_day": 0,
                "patron_month": 0,
                "telefono": "",
                "email": "",
                "sito_web": "",
                "iban": "",
                "banca": "",
                "codice_fiscale_avvocato": "RSSMRA80A01H501Z",
            },
            headers={"X-API-Key": "react-test-key"},
        )
        save_pagamenti = client.post(
            "/api/v1/ui/impostazioni/pagamenti",
            json={
                "stripe_abilitato": True,
                "stripe_modo": "test",
                "stripe_pk_test": "pk_test_pubblica",
                "stripe_sk_test": "stripe-segreta",
                "paypal_abilitato": True,
                "paypal_modo": "sandbox",
                "paypal_client_id": "paypal-client",
                "paypal_client_secret": "paypal-segreta",
                "bonifico_abilitato": True,
                "bonifico_iban": "IT60X0542811101000000123456",
                "bonifico_intestazione": "Studio Legale",
            },
            headers={"X-API-Key": "react-test-key"},
        )
        link_notifica = client.post(
            "/api/v1/ui/impostazioni/notifiche/link",
            json={"numero": "+393331112233", "testo": "Messaggio di prova"},
            headers={"X-API-Key": "react-test-key"},
        )

    payload = response.get_json()
    serialized = json.dumps(payload, ensure_ascii=False)
    assert response.status_code == 200
    assert payload["ok"] is True
    assert payload["contracts"]["writes"] == "json_api"
    assert payload["contracts"]["secrets_exposed"] is False
    assert payload["warnings"] == []
    assert {section["label"] for section in payload["sections"]} >= {
        "Dati Studio",
        "PEC",
        "Firma Digitale",
        "Email SMTP",
        "WhatsApp",
        "Automazioni",
            "AI Locale",
            "Pagamenti",
            "Notifiche",
            "Backup",
            "Calendari",
        }
    assert payload["pec"]["password"]["present"] is True
    assert payload["smtp"]["password"]["present"] is True
    assert payload["firma"]["password"]["present"] is True
    assert payload["whatsapp"]["twilio_token"]["present"] is True
    assert payload["whatsapp"]["callmebot_key"]["present"] is True
    assert payload["pagamenti"]["provider_attivi"] == ["bonifico"]
    assert "notifiche" in payload
    assert "backup" in payload
    assert "calendari" in payload
    for secret in (
        "pec-super-segreta",
        "smtp-super-segreta",
        "firma-super-segreta",
        "twilio-super-segreto",
        "callmebot-super-segreta",
    ):
        assert secret not in serialized

    assert save_pec.status_code == 200
    assert save_pec.get_json()["ok"] is True
    assert save_firma.status_code == 200
    assert save_firma.get_json()["ok"] is True
    assert save_studio.status_code == 200
    assert save_studio.get_json()["ok"] is True
    assert save_studio.get_json()["studio"]["qualifica_professionale"] == "Patrocinante in Cassazione"
    assert save_pagamenti.status_code == 200
    assert save_pagamenti.get_json()["ok"] is True
    assert save_pagamenti.get_json()["pagamenti"]["stripe_sk_test"]["present"] is True
    assert "stripe-segreta" not in json.dumps(save_pagamenti.get_json(), ensure_ascii=False)
    assert "paypal-segreta" not in json.dumps(save_pagamenti.get_json(), ensure_ascii=False)
    assert link_notifica.status_code == 200
    assert link_notifica.get_json()["ok"] is True
    from urllib.parse import urlparse

    link_whatsapp = urlparse(link_notifica.get_json()["link"])
    assert link_whatsapp.scheme == "https"
    assert link_whatsapp.netloc == "wa.me"
    assert link_whatsapp.path == "/393331112233"
    saved = GestioneConfigStudio(str(config_path)).config
    assert saved.pec.indirizzo == "studio.nuovo@pec.example.it"
    assert saved.pec.password == "pec-super-segreta"
    assert saved.firma.backend_preferito == "pkcs11"
    assert saved.firma.visible_signature_mode == "basso_sinistra"
    assert saved.studio.qualifica_professionale == "Patrocinante in Cassazione"
    from pct.studio_timbro import default_timbro_payload

    timbro = default_timbro_payload(config_studio=saved)
    assert timbro["qualifiche_professionali"] == "Patrocinante in Cassazione"


def test_impostazioni_firma_salva_scadenza_certificato_local_signer(tmp_path: Path):
    from pct.config_studio import GestioneConfigStudio

    config_path = tmp_path / "config" / "studio.json"
    app = _app(tmp_path)
    expiry = date.today() + timedelta(days=15)

    with app.test_client() as client:
        response = client.post(
            "/api/v1/ui/impostazioni/firma/certificato",
            json={
                "thumbprint": "AUTH-CF",
                "soggetto": "MNTRRT64L01L063H / Roberto Montagnese",
                "codice_fiscale": "MNTRRT64L01L063H",
                "emittente": "ArubaPEC EU Authentication Certificates CA G1",
                "scadenza": expiry.isoformat(),
            },
            headers={"X-API-Key": "react-test-key"},
        )

    payload = response.get_json()
    saved = GestioneConfigStudio(str(config_path)).config

    assert response.status_code == 200
    assert payload["ok"] is True
    assert payload["firma"]["certificato_scadenza"] == expiry.isoformat()
    assert payload["firma"]["certificato_scadenza_it"] == expiry.strftime("%d/%m/%Y")
    assert payload["firma"]["certificato_giorni_scadenza"] == 15
    assert payload["firma"]["certificato_avviso_login"] is True
    assert saved.firma.certificato_codice_fiscale == "MNTRRT64L01L063H"
    assert saved.firma.certificato_scadenza_it == expiry.strftime("%d/%m/%Y")


def test_avviso_login_certificato_firma_a_venti_giorni():
    from pct.config_studio import ConfigStudio
    from web.services.signature_certificate_alerts import build_signature_certificate_login_warning

    cfg = ConfigStudio()
    cfg.firma.certificato_scadenza = "2026-07-01"
    cfg.firma.certificato_scadenza_it = "01/07/2026"
    alert = build_signature_certificate_login_warning(cfg, today=date(2026, 6, 16))

    assert alert is not None
    assert alert.category == "warning"
    assert alert.days == 15
    assert "mancano 15 giorni" in alert.message
    assert "01/07/2026" in alert.message


def test_impostazioni_notifiche_mostra_avvisi_operativi_persistenti(tmp_path: Path):
    from pct.notifications import NotificationRepository, NotificationRecord

    app = _app(tmp_path)
    _crea_operatore(app)
    with app.app_context():
        users = GestioneUtenti(
            db_path=app.config["AUTH_DB"],
            audit_path=app.config["AUDIT_DB"],
            secret_key=app.secret_key,
        ).tutti(solo_attivi=True)
        user_id = next(user.id for user in users if user.username == "operatore")
        NotificationRepository(app.config["NOTIFICATIONS_DB"]).upsert_notification(
            NotificationRecord(
                tenant_id="default",
                user_id=user_id,
                type="pec_deadline",
                priority="important",
                title="Scadenza PEC registrata",
                body="Presidio PEC collegato allo scadenziario e all'agenda per il 2030-01-15.",
                href="/scadenziario?vista=pec",
                source_type="pec_deadline",
                source_id="pec-test",
                dedupe_key="PEC_AUDIT:pec-test:deadline",
            )
        )

    with app.test_client() as client:
        _login(client)
        response = client.get("/api/v1/ui/impostazioni?tab=notifiche")

    payload = response.get_json()
    avvisi = payload["notifiche"]["avvisi_operativi"]

    assert response.status_code == 200
    assert payload["notifiche"]["avvisi_operativi_non_letti"] == 1
    assert avvisi[0]["titolo"] == "Scadenza PEC registrata"
    assert avvisi[0]["href"] == "/scadenziario?vista=pec"


def test_impostazioni_react_frontend_copre_local_signer_occhio_e_ai_locale():
    page = Path("frontend/src/features/impostazioni/ImpostazioniPage.tsx").read_text(encoding="utf-8")
    form = Path("frontend/src/features/impostazioni/components/SettingsSectionForm.tsx").read_text(encoding="utf-8")
    actions = Path("frontend/src/features/impostazioni/components/SettingsActions.tsx").read_text(encoding="utf-8")
    payments = Path("frontend/src/features/impostazioni/components/PaymentsSettingsPanel.tsx").read_text(encoding="utf-8")
    notifications = Path("frontend/src/features/impostazioni/components/NotificationsSettingsPanel.tsx").read_text(encoding="utf-8")
    backup = Path("frontend/src/features/impostazioni/components/BackupSettingsPanel.tsx").read_text(encoding="utf-8")
    calendari = Path("frontend/src/features/impostazioni/components/CalendarSettingsPanel.tsx").read_text(encoding="utf-8")
    summary = Path("frontend/src/features/impostazioni/components/SettingsSummary.tsx").read_text(encoding="utf-8")
    styles = Path("frontend/src/features/impostazioni/ImpostazioniPage.css").read_text(encoding="utf-8")
    signer = Path("frontend/src/features/impostazioni/localSigner.ts").read_text(encoding="utf-8")
    api = Path("frontend/src/features/impostazioni/api.ts").read_text(encoding="utf-8")
    bridge = Path("web/services/react_impostazioni_bridge.py").read_text(encoding="utf-8")

    constants = Path("frontend/src/features/impostazioni/constants.ts").read_text(encoding="utf-8")
    assert "Dati Studio" in constants
    assert "Canali SdI" in constants
    assert "fatturapa_specifiche_formato" in bridge or "fatturapa_specifiche_formato" in constants
    assert "Qualifica professionale" in constants
    assert "Patrocinante in Cassazione" in constants
    assert "Eye, EyeOff" in form
    assert "Mostra valore inserito" in form
    assert "SettingsSummary" in page
    assert "const [summaryVisible, setSummaryVisible] = useState(true)" in page
    assert "Schermo intero" in page
    assert "Mostra riepilogo" in page
    assert "aria-controls=\"settings-summary\"" in page
    assert "summaryVisible ? <SettingsSummary data={settings.data} /> : null" in page
    assert "iu-settings-layout--wide" in page
    assert "requestFullscreen" not in page
    assert 'id="settings-summary"' in summary
    assert ".iu-settings-layout--wide" in styles
    assert ".iu-settings-page__actions" in styles
    assert "checkLocalSigner" in actions
    assert "Certificato memorizzato" in actions
    assert "saveSignatureCertificateStatus" in actions
    assert "/api/v1/ui/impostazioni/firma/certificato" in api
    assert "certificato_scadenza_it" in bridge
    assert ".iu-settings-certificate" in styles
    assert "token_probe_fresh" in signer
    assert "certificato_windows_selezionato" in signer
    assert "iusentra-local-signer://restart" in api
    assert "/api/v1/ui/impostazioni/ai/bootstrap" in api
    assert "/api/v1/ui/impostazioni/notifiche/invia" in api
    assert "/api/v1/ui/impostazioni/calendari/profili" in api
    assert "/api/v1/ui/impostazioni/calendari/rigenera-link" in api
    assert "PaymentsSettingsPanel" in page
    assert "NotificationsSettingsPanel" in page
    assert "BackupSettingsPanel" in page
    assert "CalendarSettingsPanel" in page
    assert "sequence={false}" in Path("frontend/src/components/iusentra/IusFormSection.tsx").read_text(encoding="utf-8")
    assert "const headerSequenceProps = sequence ? { 'data-iusentra-sequence-slot': 'page-header' } : {}" in Path("frontend/src/components/iusentra/IusSectionHeader.tsx").read_text(encoding="utf-8")
    assert "Mostra valore inserito" in payments
    assert "Prepara link WhatsApp" in notifications
    assert "Invia promemoria" in notifications
    assert "Avvisi operativi" in notifications
    assert "avvisi_operativi" in notifications
    assert "createBackup" in backup
    assert "verifyBackupIntegrity" in backup
    assert "createCalendarProfile" in calendari
    assert "Rigenera link" in calendari
    assert "_legacy=1" not in api
    assert "Fonte:" not in summary
    assert "config_studio" not in summary
    assert "json_api" not in summary
    assert "React operativo" not in page
    assert "bridge impostazioni" not in page
    assert "segreti_redatti" not in page
    assert "Segreti protetti" not in page
    assert "Password e token sono indicati" not in page
    assert "Modello conversazione" not in constants
    assert "Modello ricerca documenti" not in constants
    assert "Automatico (consigliato)" in constants
    assert "Risposte dell'assistente" in constants
    assert "Genera password per le app Google" in constants
    assert "https://myaccount.google.com/apppasswords" in constants
    assert "helpLink.href" in form
    assert ".iu-settings-tabs {\n  display: flex;" in styles
    assert "flex-direction: column;" in styles
    assert ".iu-settings-tabs__list {\n  display: flex;" in styles
    assert "hidden={!isActiveSection}" in page
    assert "aria-hidden={!isActiveSection}" in page
    assert ".iu-settings-tabs [data-slot=\"tabs-content\"][hidden]" in styles


def test_impostazioni_react_ai_status_e_bootstrap_usano_runtime_locale(tmp_path: Path, monkeypatch):
    app = _app(tmp_path)
    calls = {"bootstrap": 0, "refresh": 0}

    class FakeService:
        def health_snapshot(self):
            return {"runtime": {"status": "ready"}, "models": [{"name": "gemma3:1b"}]}

        def bootstrap_runtime(self, force=False):
            calls["bootstrap"] += 1
            return {"status": "ready", "force": force}

    monkeypatch.setattr("lex.providers.local_ai_service.get_local_ai_service", lambda: FakeService())
    monkeypatch.setattr(
        "lex.providers.ollama_runtime.refresh_live_ollama_runtime",
        lambda: calls.__setitem__("refresh", calls["refresh"] + 1),
    )

    with app.test_client() as client:
        status = client.get("/api/v1/ui/impostazioni/ai/status", headers={"X-API-Key": "react-test-key"})
        bootstrap = client.post(
            "/api/v1/ui/impostazioni/ai/bootstrap",
            json={"force": True},
            headers={"X-API-Key": "react-test-key"},
        )

    assert status.status_code == 200
    assert status.get_json()["ok"] is True
    assert status.get_json()["status_payload"]["runtime"]["status"] == "ready"
    assert bootstrap.status_code == 200
    assert bootstrap.get_json()["ok"] is True
    assert bootstrap.get_json()["result"]["force"] is True
    assert calls == {"bootstrap": 1, "refresh": 1}


def test_react_privacy_registro_operativo_secondo_pattern_oss(tmp_path: Path):
    """La pagina GDPR puo' essere React solo se il flusso e' completo.

    Il test riflette il protocollo in REACT_MIGRATION_PATTERNS_FROM_OSS:
    API tipizzata, form reali, POST legacy auditati, card non decorative e
    accesso React anche dagli indirizzi storici con `_legacy=1`.
    """

    app = _app(tmp_path)
    _crea_operatore(app)
    registro = GestioneTrattamenti(app.config["PRIVACY_DB"])
    extra = registro.nuovo(
        nome="Test trasferimento extra UE",
        finalita="Verifica migrazione React",
        categoria_dati="Dati identificativi",
        base_giuridica="Contratto (art. 6.1.b GDPR)",
        soggetti_interessati="Clienti",
        destinatari="Provider cloud",
        trasferimento_extra_ue=True,
        paese_destinazione="Stati Uniti",
    )

    app_source = Path("frontend/src/App.tsx").read_text(encoding="utf-8")
    data_source = Path("frontend/src/privacyRegistroData.ts").read_text(encoding="utf-8")
    page_source = Path("frontend/src/components/PrivacyRegistroPage.tsx").read_text(encoding="utf-8")
    css_source = Path("frontend/src/components/PrivacyRegistroPage.css").read_text(encoding="utf-8")
    bridge_source = Path("web/services/react_privacy_bridge.py").read_text(encoding="utf-8")
    patterns = Path("docs/REACT_MIGRATION_PATTERNS_FROM_OSS.md").read_text(encoding="utf-8")
    plan = Path("docs/REACT_MIGRATION_MASTER_PLAN.md").read_text(encoding="utf-8")

    assert "const PrivacyRegistroPage" in app_source
    assert "isPrivacyRegistroPage?<PrivacyRegistroPage/>" in app_source
    assert "/api/v1/ui/privacy/registro" in data_source
    assert "mock_fallback" in data_source
    assert "submitFormJson(data.actions.create" in page_source
    assert "submitFormJson(item.deleteAction" in page_source
    assert "window.confirm" in page_source
    assert "_legacy=1" not in page_source
    assert ".iu-privacy-page" in css_source
    assert "@media(max-width:860px)" in css_source
    assert "BASE_GIURIDICA_OPTIONS" in bridge_source
    assert "Solo `react_operational_complete`" in plan
    assert "Protocollo obbligatorio pagina-per-pagina" in patterns

    with app.test_client() as client:
        _login(client)
        shell = client.get("/privacy/registro")
        new_shell = client.get("/privacy/registro/nuovo")
        legacy = client.get("/privacy/registro?_legacy=1")
        payload_response = client.get("/api/v1/ui/privacy/registro", headers={"X-API-Key": "react-test-key"})
        post_response = client.post(
            "/privacy/registro/nuovo",
            data={
                "nome": "Registro React POST",
                "finalita": "Controllo scrittura auditata",
                "categoria_dati": "Dati anagrafici",
                "base_giuridica": "Obbligo legale (art. 6.1.c GDPR)",
                "soggetti_interessati": "Clienti",
                "destinatari": "Studio",
                "termine_conservazione": "10 anni",
                "misure_sicurezza": "Backup e accesso profilato",
            },
            follow_redirects=False,
        )

    payload = payload_response.get_json()
    assert shell.status_code == 200
    assert "IUSENTRA - React Shell" in shell.get_data(as_text=True)
    assert new_shell.status_code == 200
    assert "IUSENTRA - React Shell" in new_shell.get_data(as_text=True)
    assert legacy.status_code == 200
    assert "IUSENTRA - React Shell" in legacy.get_data(as_text=True)
    assert payload_response.status_code == 200
    assert payload["source"] == "repository_reali"
    assert payload["contracts"]["mock_fallback"] is False
    assert payload["contracts"]["writes"] == "operational_routes"
    assert payload["actions"]["create"] == "/privacy/registro/nuovo"
    assert payload["actions"]["exportAuditCsv"] == "/audit/esporta.csv"
    assert any(item["id"] == extra.id and item["extraEuTransfer"] for item in payload["treatments"])
    assert payload["summary"]["extraEu"] >= 1
    assert payload["summary"]["warnings"] >= 1
    assert post_response.status_code in {302, 303}
    assert post_response.headers["Location"].endswith("/privacy/registro")


def test_react_admin_database_operativo_secondo_pattern_oss(tmp_path: Path):
    """La pagina database e' React solo con dati reali e azioni amministrative esistenti."""

    app = _app(tmp_path)
    _crea_operatore(app)

    app_source = Path("frontend/src/App.tsx").read_text(encoding="utf-8")
    data_source = Path("frontend/src/adminDatabaseData.ts").read_text(encoding="utf-8")
    page_source = Path("frontend/src/components/AdminDatabasePage.tsx").read_text(encoding="utf-8")
    css_source = Path("frontend/src/components/AdminDatabasePage.css").read_text(encoding="utf-8")
    bridge_source = Path("web/services/react_admin_database_bridge.py").read_text(encoding="utf-8")
    template_source = Path("web/templates/react_shell.html").read_text(encoding="utf-8")
    agents_source = Path("AGENTS.md").read_text(encoding="utf-8")

    assert "const AdminDatabasePage" in app_source
    assert "isAdminDatabasePage?<AdminDatabasePage/>" in app_source
    assert "readShellBootstrap" in app_source
    assert "Avv. Roberto Rossi" not in app_source
    assert "<span>8</span>" not in app_source
    assert "2026/004 - N.RG" not in app_source
    assert "/api/v1/ui/admin/database" in data_source
    assert "mock_fallback" in data_source
    assert "data.actions.verify" in page_source
    assert "data.actions.repair" in page_source
    assert "data.actions.optimize" in page_source
    assert "data.actions.migrate" in page_source
    assert "data.actions.precheckSqlite" in page_source
    assert "data.actions.reconcileSqlite" in page_source
    assert "data.actions.activateSqlite" in page_source
    assert "data.actions.exportZip" in page_source
    assert "data.actions.governance" not in page_source
    assert "data.actions.systemHealth" not in page_source
    assert "Governance" not in page_source
    assert "Salute sistema" not in page_source
    assert "'X-CSRF-Token': csrfToken()" in page_source
    assert 'className="iu-sidebar__logout-form" method="post" action={logoutAction}' in app_source
    assert "<JsonPostForm action={logoutAction}>" not in app_source
    assert ".iu-db-page" in css_source
    assert "@media(max-width:900px)" in css_source
    assert "build_react_admin_database_payload" in bridge_source
    assert '"writes": "operational_routes"' in bridge_source
    assert "iusentra-react-bootstrap" in template_source
    assert "non mostrare mai dati inventati" in agents_source

    with app.test_client() as client:
        _login(client)
        shell = client.get("/admin/database")
        legacy = client.get("/admin/database?_legacy=1")
        payload_response = client.get("/api/v1/ui/admin/database")
        verify_response = client.get("/admin/database/verifica")
        repair_response = client.post("/admin/database/verifica-ripara")

    payload = payload_response.get_json()
    verify_payload = verify_response.get_json()
    repair_payload = repair_response.get_json()
    assert shell.status_code == 200
    assert "IUSENTRA - React Shell" in shell.get_data(as_text=True)
    assert "Operatore Test" in shell.get_data(as_text=True)
    assert legacy.status_code == 200
    assert "IUSENTRA - React Shell" in legacy.get_data(as_text=True)
    assert payload_response.status_code == 200
    assert payload["source"] == "repository_reali"
    assert payload["contracts"]["mock_fallback"] is False
    assert payload["contracts"]["writes"] == "operational_routes"
    assert payload["actions"]["verify"] == "/admin/database/verifica"
    assert payload["actions"]["repair"] == "/admin/database/verifica-ripara"
    assert payload["actions"]["optimize"] == "/admin/database/ottimizza"
    assert payload["actions"]["migrate"] == "/admin/database/migra"
    assert payload["actions"]["precheckSqlite"] == "/admin/database/preverifica-sqlite"
    assert payload["actions"]["reconcileSqlite"] == "/admin/database/riconcilia-sqlite"
    assert payload["actions"]["activateSqlite"] == "/admin/database/attiva-sqlite"
    assert payload["actions"]["exportZip"] == "/admin/database/export"
    assert "governance" not in payload["actions"]
    assert "systemHealth" not in payload["actions"]
    assert payload["summary"]["modulesMonitored"] >= 1
    assert payload["modules"]
    assert verify_response.status_code == 200
    assert verify_payload["ok"] is True
    assert "problemi" in verify_payload
    assert repair_response.status_code == 200
    assert "riparazioni" in repair_payload


def test_pst_acquisizione_usa_lookup_uffici_reali_importati(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)

    with app.test_client() as client:
        _login(client)
        response = client.get("/api/v1/ui/telematico/surface/polisweb", headers={"X-API-Key": "react-test-key"})

    payload = response.get_json()
    offices = payload["offices"]
    assert response.status_code == 200
    assert len(offices) >= 1
    assert any(
        "Vibo Valentia" in office["nome"]
        and office["codice"]
        and office["codiceMinistero"] == "1020470090"
        and office["servizioPst"] == "JPW_SICID"
        for office in offices
    )
    assert any(
        office["nome"] == "Tribunale di Palmi"
        and office["codice"] == "0910011"
        and office["codiceMinistero"] == "0800570094"
        and office["servizioPst"] == "JPW_SICID"
        for office in offices
    )

    page_source = Path("frontend/src/components/TelematicoSurfacePage.tsx").read_text(encoding="utf-8")
    assert "Cerca mentre scrivi: es. Tribunale di Vibo Valentia" in page_source
    assert "officeMatches" in page_source
    assert "officeTypeFilter" in page_source


def test_pst_acquisizione_deduce_tabella_ministeriale_da_fascicolo_locale(tmp_path: Path):
    app = _app(tmp_path)
    client = app.test_client()
    fascicoli = GestioneFascicoli(
        db_path=app.config["FASCICOLI_DB"],
        documents_dir=app.config["FASCICOLI_DOCS"],
        archive_dir=app.config["FASCICOLI_ARCH"],
    )
    fascicoli.nuovo(
        "Carta docente - RG 806/2026",
        TipoFascicolo.LAVORO,
        tribunale="Tribunale di Vicenza",
        numero_rg="806",
        anno_rg=2026,
        oggetto="222050 - Retribuzione",
        codice_oggetto_pst="222050",
    )

    response = client.get(
        "/api/v1/ui/telematico/pst/schema-hint"
        "?ufficio=Tribunale+di+Vicenza&ufficio_codice=0640011&numero=806&anno=2026",
        headers={"X-API-Key": "react-test-key"},
    )

    payload = response.get_json()
    assert response.status_code == 200
    assert payload["ok"] is True
    assert payload["matched"] is True
    assert payload["hint"]["schema"] == "lavoro"
    assert payload["hint"]["registro"] == "LAV"
    assert payload["hint"]["tabella_ministeriale"] == "SICID_LAVORO"
    assert payload["hint"]["servizio_pst_preferito"] == "JPW_SIL_DISTR"


def test_pst_acquisizione_deduce_registri_ministeriali_non_lavoro(tmp_path: Path):
    app = _app(tmp_path)
    client = app.test_client()
    fascicoli = GestioneFascicoli(
        db_path=app.config["FASCICOLI_DB"],
        documents_dir=app.config["FASCICOLI_DOCS"],
        archive_dir=app.config["FASCICOLI_ARCH"],
    )
    fascicoli.nuovo(
        "Esecuzione immobiliare RG 3441/2025",
        TipoFascicolo.CIVILE,
        tribunale="Tribunale di Palmi",
        numero_rg="3441",
        anno_rg=2025,
        registro_operativo="SIECIC",
        tipo_procedimento="Esecuzione immobiliare",
    )
    fascicoli.nuovo(
        "Autorizzazione minore RG 22/2026",
        TipoFascicolo.FAMIGLIA,
        tribunale="Tribunale per i Minorenni di Venezia",
        numero_rg="22",
        anno_rg=2026,
        tipo_procedimento="Minori",
    )

    siecic_response = client.get(
        "/api/v1/ui/telematico/pst/schema-hint?ufficio=Tribunale+di+Palmi&numero=3441&anno=2025",
        headers={"X-API-Key": "react-test-key"},
    )
    minori_response = client.get(
        "/api/v1/ui/telematico/pst/schema-hint?ufficio=Tribunale+per+i+Minorenni+di+Venezia&numero=22&anno=2026",
        headers={"X-API-Key": "react-test-key"},
    )

    siecic = siecic_response.get_json()
    minori = minori_response.get_json()
    assert siecic_response.status_code == 200
    assert minori_response.status_code == 200
    assert siecic["hint"]["schema"] == "esecuzioni immobiliari"
    assert siecic["hint"]["registro"] == "ESIM"
    assert siecic["hint"]["tipo_registro"] == "ESIM"
    assert siecic["hint"]["servizio_pst_preferito"] == "JPW_SIECIC"
    assert siecic["hint"]["tabella_ministeriale"] == "SIECIC_ESECUZIONI_IMMOBILIARI"
    assert minori["hint"]["schema"] == "minori"
    assert minori["hint"]["servizio_pst_preferito"] == "JPW_MIN"
    assert minori["hint"]["tabella_ministeriale"] == "SICID_MINORI"


def test_pst_acquisizione_copre_tutte_le_dieci_tabelle_silenziose():
    from web.blueprints.api_v1_react import (
        _PST_REACT_SCHEMA_BY_SERVICE,
        _pst_react_apply_siecic_schema,
    )

    # La scelta automatica parte dal fascicolo locale e deve coprire tutte le
    # tabelle del wizard senza esporre un selettore all'avvocato.
    expected = {
        "JPW_SICID": ("civile", "SICID_CONTENZIOSO_CIVILE"),
        "JPW_SIL_DISTR": ("lavoro", "SICID_LAVORO"),
        "JPW_SIVG": ("volontaria", "SICID_VOLONTARIA_GIURISDIZIONE"),
        "JPW_MIN": ("minori", "SICID_MINORI"),
        "JPW_SIGP": ("giudice di pace", "SIGP_GIUDICE_DI_PACE"),
        "JPW_CASSCI": ("cassazione civile", "JPW_CASSCI"),
        "JPW_CASSPE": ("cassazione penale", "JPW_CASSPE"),
    }
    for service, (schema, tabella) in expected.items():
        hint = _PST_REACT_SCHEMA_BY_SERVICE[service]
        assert hint["schema"] == schema
        assert hint["tabella_ministeriale"] == tabella

    siecic = _PST_REACT_SCHEMA_BY_SERVICE["JPW_SIECIC"]
    assert _pst_react_apply_siecic_schema(dict(siecic), "esecuzione mobiliare")["tabella_ministeriale"] == "SIECIC_ESECUZIONI_MOBILIARI"
    assert _pst_react_apply_siecic_schema(dict(siecic), "esecuzione immobiliare")["tabella_ministeriale"] == "SIECIC_ESECUZIONI_IMMOBILIARI"
    assert _pst_react_apply_siecic_schema(dict(siecic), "procedura concorsuale")["tabella_ministeriale"] == "SIECIC_PROCEDURE_CONCORSUALI"


def test_pst_acquisizione_ricerca_non_parte_senza_certificato_preesistente():
    source = Path("frontend/src/components/TelematicoSurfacePage.tsx").read_text(encoding="utf-8")
    page_source = source
    assert "requirePstCertificateBeforeSearch" in source
    assert "checkLocalSigner(false, { silent: true" in source
    assert "REACT_PST_MINISTERIAL_PROFILE_KEY" in source
    assert "LOCAL_SIGNER_PST_CERT_PREFLIGHT_TIMEOUT_MS = 3_500" in source
    assert "readCachedPstMinisterialProfile" not in source
    assert "rememberPstMinisterialProfile(next, 'fascicolo-locale')" not in source
    assert "rememberPstMinisterialProfile(next, 'manual')" in source
    initial_query_block = source[source.index("function acquisitionInitialQuery"):source.index("function acquisitionTargetDocument")]
    assert "cached.servizio_pst_preferito" not in initial_query_block
    schema_hint_block = source[source.index("fetch(`/api/v1/ui/telematico/pst/schema-hint?"):source.index("const canUsePstSearchSnapshot")]
    assert "setQuery((current)" not in schema_hint_block
    selected_schema_block = source[source.index("const selectedPstSearchSchemas"):source.index("const removePstOffice")]
    assert "const resolvedHint" in selected_schema_block
    assert "return resolvedHint ? [resolvedHint] : ['']" in selected_schema_block
    assert "Non usiamo cache generiche" in selected_schema_block
    retry_block = source[source.index("function acquisitionRetryHref"):source.index("function pstMinisterialProfileCacheKey")]
    assert "if (portal === 'pst')" in retry_block
    assert "add('ruolo_polisweb', query.ruoloPolisweb)" in retry_block
    assert "add('assistito', query.assistito)" in retry_block
    assert "add('cf', query.cf)" in retry_block
    assert "params.set('auto_pst_test'" not in retry_block
    assert "value={ministerialSchemaFromQuery(query)}" in source
    run_search_block = source[source.index("const executeSearch = async"):source.index("const runSearch = async")]
    assert "requirePstCertificateBeforeSearch()" in run_search_block
    assert "ensurePstCertificate()" not in run_search_block
    assert run_search_block.index("precheckedPstCert = await requirePstCertificateBeforeSearch()") < run_search_block.index("updateLocalSignerAutomatically()")
    assert "let cert = precheckedPstCert || await requirePstCertificateBeforeSearch()" in run_search_block
    assert "search_only: false" in run_search_block
    assert "include_full_snapshot: true" in run_search_block
    assert "single_interactive_batch: true" in run_search_block
    assert "if (pstSchemaHintPending)" in run_search_block
    assert "Attendo la selezione automatica della tabella ministeriale" in run_search_block
    assert "portal === 'pst' && selectedPstOffices.length ? null" in source
    assert "if (!checkedSigner && precheckedPstCert)" in run_search_block
    assert "checkLocalSigner(true)" in run_search_block
    assert "let checkedSigner = localSigner.ok ? localSigner : await checkLocalSigner(true)" not in run_search_block
    assert "Ricerca PST non avviata" in source
    controllo_cert = source[source.index("const requirePstCertificateBeforeSearch"):source.index("const pstAttorneyFiscalCode")]
    assert "undefined, LOCAL_SIGNER_PST_CERT_PREFLIGHT_TIMEOUT_MS)" in controllo_cert
    assert "la verifica di Local Signer non è riuscita" in controllo_cert
    assert "Local Signer risponde, ma su questo PC non risulta un certificato CNS/CIE valido" in controllo_cert
    assert controllo_cert.index("la verifica di Local Signer non è riuscita") < controllo_cert.index("coercePstCertificate(signerStatus)")
    assert "Nessun passaggio avviato" in page_source
    assert "progress.active ? <progress" in page_source
    assert "documenti elaborati" in page_source
    assert "localSignerPstDownloadBatchJob" in page_source
    assert "localSignerJson('/pst/download-documenti-batch-job'" in page_source
    assert "ufficio_codice: resolvedOfficeCode()" in page_source
    assert "const officeCode = office.codice || office.codiceMinistero" in page_source
    assert "fromExistingCode?.codice || explicitOfficeCode" in page_source
    assert "Il catalogo uffici non è disponibile" in page_source
    assert "if ((query.ufficio || query.ufficioCodice) && !data.offices.length) return" in page_source
    assert "selectedOfficeMatches(office)" in page_source
    assert "/api/v1/ui/local-signer/diagnostics" in page_source
    assert "iusentra-local-signer://update" in page_source
    assert "Aggiorna automaticamente" in page_source
    assert "updatePayload.versione_destinazione" in page_source
    assert "const updateDeadline = Date.now() + 360000" in page_source
    assert "requestLocalSignerInstallerDownload" not in page_source
    assert "portalJson('pst', 'local-matches'" in page_source
    assert "Già presente - verrà aggiornato" in page_source
    assert "PST_SILENT_RETRY_QUERY_PARAMS" in page_source
    assert "function silentPstRetryHref" in page_source
    assert "exact?.codice || exact?.codiceMinistero || query.ufficio" in page_source
    assert "office.codiceMinistero || office.codice" not in page_source
    assert "Step 5 - Fascicolo IUSENTRA" in page_source
    assert "Riepilogo sempre visibile" in page_source
    assert "acquisitionVisible" in page_source
    assert "AcquisitionWizardLegacy" not in page_source
    assert "Step {step}/7" in page_source
    assert "Riprova scarico" in page_source
    assert "REACT_ACQUISITION_HISTORY_KEY" in page_source
    assert "Fascicolo non scaricato dal portale" in page_source
    assert "previewPartyCountLabel" in page_source
    assert "nominativi unici" in page_source
    assert "previewParties.slice(0, 8)" not in page_source
    assert "recordAcquisitionHistory('empty'" in page_source
    assert "recordAcquisitionHistory('failed'" in page_source
    assert "silentPstRetryHref(href)" in page_source


def test_pst_acquisizione_deduce_le_tabelle_senza_mostrarle_nella_ui():
    source = Path("frontend/src/components/TelematicoSurfacePage.tsx").read_text(encoding="utf-8")

    assert "selectedPstSearchSchemas" in source
    assert "pstAutomaticSchemasForOffice" in source
    assert "PST_REGISTRY_OPTIONS.map" not in source
    assert "Tabelle selezionate automaticamente" not in source
    assert "Tabella ministeriale applicata automaticamente:" not in source
    assert "officeSuggestionDetails(office)" in source
    assert "officeTypeLabel(type)" in source
    assert "office.codiceMinistero, office.servizioPst" not in source
    selected_schema_block = source[source.index("const selectedPstSearchSchemas"):source.index("const removePstOffice")]
    assert "pstSchemaHint.servizio_pst_preferito" in selected_schema_block
    assert "return resolvedHint ? [resolvedHint] : ['']" in selected_schema_block


def test_pst_acquisizione_pulisce_i_link_storici_e_non_chiede_materia():
    source = Path("frontend/src/components/TelematicoSurfacePage.tsx").read_text(encoding="utf-8")

    assert "PST_SILENT_RETRY_QUERY_PARAMS.forEach((key) => url.searchParams.delete(key))" in source
    assert "portal !== 'pst' ? <label className=\"iu-tel-acq-form__wide\"><span>Oggetto / materia</span>" in source


def test_pst_ripresa_mantiene_identificativo_del_solo_documento_fallito():
    source = Path("frontend/src/components/TelematicoSurfacePage.tsx").read_text(encoding="utf-8")

    assert "retryDocuments?: JsonRecord[]" in source
    assert "retryScope?: 'search' | 'documents'" in source
    assert "function acquisitionRetryContextFromLocation" in source
    assert "function acquisitionRetryHrefWithId" in source
    assert "add('retry_id', retryId)" in source
    assert "const retryPreviewDocumentKeys" in source
    assert "function pstDocumentsShareIdentifier" in source
    assert "return matches.length === 1 ? matches : []" in source
    assert "if (isDocumentRetry) return retryPreviewDocumentKeys" in source
    assert "Ripresa mirata: sono selezionati soltanto i ${retryPreviewDocumentKeys.length} documenti" in source
    assert "Non verrà sostituito automaticamente" in source
    assert "failedDocuments: JsonRecord[]" in source
    assert "pendingPstFailedDocumentsRef.current = downloaded.failedDocuments" in source
    assert "const exactPreviewDocumentKeysFor = (documents: JsonRecord[]): string[] =>" in source
    assert "const failedDocumentKeys = exactPreviewDocumentKeysFor(downloaded.failedDocuments)" in source
    assert "retryScope === 'documents' ? id : ''" in source
    assert "if (!downloaded.files.length)" in source
    assert "Scaricamento non completato: sono selezionati soltanto i ${failedDocumentKeys.length} documenti da riprendere." in source
    assert "${current} · ${failedDocuments} con avviso" in source
    assert "Importazione parziale registrata: riprendi soltanto i documenti non ricevuti dal PST prima di aprire il fascicolo." in source


def test_pst_catalogo_acquisizione_non_apre_i_certificati_del_deposito(monkeypatch):
    from pct import uffici_giudiziari
    from web.services import react_telematico_bridge as bridge

    class FakeGestore:
        def carica(self):
            return [
                {
                    "codice": "0530010",
                    "codice_ministero": "0012720095",
                    "nome": "Tribunale di Torino",
                    "tipo": "TRIBUNALE",
                    "distretto": "Torino",
                    "servizi_ministero": ["JPW_SICID"],
                    "servizio_pst_predefinito": "JPW_SICID",
                    "nome_certificato_cifra": "0012720095.cer",
                }
            ]

        def stato(self):
            return {"sorgente": "test", "aggiornato_il": "2026-07-12", "cache_path": "", "scaduta": False}

    monkeypatch.setattr(uffici_giudiziari, "get_gestore", lambda: FakeGestore())
    monkeypatch.setattr(
        bridge,
        "_office_certificate_payload",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("Il wizard PST non deve aprire certificati")),
    )

    offices, summary = bridge._portal_office_rows("pst")

    assert len(offices) == 1
    assert offices[0]["nome"] == "Tribunale di Torino"
    assert offices[0]["servizioPst"] == "JPW_SICID"
    assert "certificatoCifratura" not in offices[0]
    assert "certificates" not in summary


def test_pst_acquisizione_registri_e_cronologia_restano_visibili_professionali():
    source = Path("frontend/src/components/TelematicoSurfacePage.tsx").read_text(encoding="utf-8")
    formatting_source = Path("frontend/src/formatting.ts").read_text(encoding="utf-8")
    events_block = source[source.index("function EventsPanel"):source.index("function AcquisitionProgressView")]
    retry_start = source.index("title=\"Riprova scarico\"")
    retry_block = source[retry_start:source.index("</aside>", retry_start)]

    assert "materia: 'Civile ordinario'" in source
    assert "materia: 'Minorenni'" in source
    assert "materia: 'Giudice di Pace'" in source
    assert '<option value="civile">Civile ordinario</option>' in source
    assert '<option value="minori">Minorenni</option>' in source
    assert '<option value="giudice di pace">Giudice di Pace</option>' in source
    assert "Civile contenzioso" not in source
    assert "materia: 'Minori'" not in source
    assert ">Minori<" not in source
    assert "materia: 'Giudice di pace'" not in source
    assert ">Giudice di pace<" not in source

    assert "function userFacingTelematicoText" in source
    assert "connessione non riuscita" in source
    assert "function acquisitionEventTimestampLabel" in source
    assert "formatDateTimeIt(value, value)" in source
    assert ".format(parsed).replace(/,\\s*/, ' ')" in formatting_source
    generated_at_block = source[source.index("function formatGeneratedAt"):source.index("function linkKindLabel")]
    assert "formatDateTimeIt(value, fallback)" in generated_at_block
    assert "new Intl.DateTimeFormat" not in generated_at_block
    assert "return asText(profile.schema || query.schema)" in source
    assert "if (!schemaValue)" in source
    assert "servizioPstPreferito: ''," in source
    assert "registroPortale: ''," in source
    assert "userFacingTelematicoText(item.subtitle)" in events_block
    assert "<time>{acquisitionEventTimestampLabel(item.timestamp)}</time>" in events_block
    assert "userFacingTelematicoText(item.subtitle)" in retry_block
    assert "<small>{acquisitionEventTimestampLabel(item.timestamp)}</small>" in retry_block
    assert "<time>{item.timestamp}</time>" not in source
    assert "italianDate(item.timestamp)" not in source


def test_local_signer_diagnostics_salva_server_studio(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)

    with app.test_client() as client:
        _login(client)
        response = client.post(
            "/api/v1/ui/local-signer/diagnostics",
            json={
                "source": "browser-local-signer",
                "context": {
                    "event": "pst_search_empty",
                    "ufficio": "Tribunale di Palmi",
                    "ufficio_codice": "0910011",
                    "numero": "3441",
                    "anno": "2025",
                },
                "local_signer": {
                    "ok": True,
                    "versione": "1.6.41",
                    "dispositivi": [{"label": "CNS"}],
                },
                "local_logs": {
                    "ok": True,
                    "logs": [{"name": "local_signer.err.log", "tail": "PIN=123456\nPST ricerca-snapshot"}],
                },
            },
        )
        payload = response.get_json()
        latest_response = client.get("/api/v1/ui/local-signer/diagnostics/latest?limit=1")

    latest = latest_response.get_json()
    stored_path = tmp_path / "telematico" / "diagnostica-local-signer" / "eventi.jsonl"
    stored_text = stored_path.read_text(encoding="utf-8")

    assert response.status_code == 200
    assert payload["ok"] is True
    assert latest_response.status_code == 200
    assert latest["items"][0]["context"]["ufficio_codice"] == "0910011"
    assert "PIN=[omesso]" in stored_text
    assert "123456" not in stored_text


def test_react_studio_module_card_e_runtime_non_sono_decorativi(tmp_path: Path):
    import re
    from urllib.parse import urlparse

    from web.bootstrap.react_route_gate import _excluded, _is_react_route, _normalise_path

    source = Path("frontend/src/studioModuleData.ts").read_text(encoding="utf-8")
    app = _app(tmp_path)
    _crea_operatore(app)

    assert "legacy(" not in source
    assert "_legacy=1" not in source
    assert "/lex-operativo" not in source

    hrefs = re.findall(r"href:\s*'([^']+)'", source)
    module_ids = sorted(set(re.findall(r"id:\s*'([^']+)'", source)))
    assert hrefs
    assert module_ids

    for href in hrefs:
        assert href.strip(), href
        assert href != "#", href
        if href.startswith(("http://", "https://")):
            continue
        path = _normalise_path(urlparse(href).path or "/")
        if path.startswith("/app-v2"):
            continue
        if _excluded(path):
            continue
        assert _is_react_route(path), href

    with app.test_client() as client:
        _login(client)
        osservabilita = client.get("/admin/osservabilita")
        assert osservabilita.status_code == 302
        assert osservabilita.headers["Location"] == "/audit"
        for module_id in module_ids:
            response = client.get(f"/api/v1/ui/studio-modules/{module_id}", headers={"X-API-Key": "react-test-key"})
            assert response.status_code == 200, module_id
            payload = response.get_json()
            assert payload["source"] == "repository_reali"
            assert payload["contracts"]["mock_fallback"] is False
            assert payload["contracts"]["writes"] == "operational_routes"
            assert payload["operations"], module_id
            for operation in payload["operations"]:
                actions = operation.get("actions") or []
                records = operation.get("records") or []
                form = operation.get("form") or {}
                has_action = any((action.get("href") or "").strip() and action.get("href") != "#" for action in actions)
                has_record = any((record.get("href") or "").strip() and record.get("href") != "#" for record in records)
                has_form = bool((form.get("action") or "").strip() and form.get("action") != "#")
                assert has_action or has_record or has_form, f"{module_id}:{operation.get('id')}"
                for action in actions:
                    href = (action.get("href") or "").strip()
                    assert href and href != "#", f"{module_id}:{operation.get('id')}"
                    method = (action.get("method") or "GET").upper()
                    if method != "GET" or href.startswith(("http://", "https://")):
                        continue
                    path = _normalise_path(urlparse(href).path or "/")
                    if path.startswith("/app-v2") or path.startswith("/api"):
                        continue
                    if _excluded(path):
                        continue
                    assert _is_react_route(path), href


def test_react_studio_module_card_href_interni_raggiungibili(tmp_path: Path):
    """Ogni href dichiarato nelle card Studio deve aprire una route reale.

    Il controllo evita la regressione piu' pericolosa della migrazione React:
    card apparentemente operative che portano a 404, 500 o superfici non montate.
    Download, API e link esterni restano esclusi perche' hanno contratti diversi.
    """

    import re
    from urllib.parse import urlparse

    source = Path("frontend/src/studioModuleData.ts").read_text(encoding="utf-8")
    hrefs = sorted(set(re.findall(r"href:\s*'([^']+)'", source)))
    app = _app(tmp_path)
    _crea_operatore(app)

    checked: list[str] = []
    failures: list[tuple[str, int]] = []
    with app.test_client() as client:
        _login(client)
        for href in hrefs:
            if not href or href == "#" or href.startswith(("http://", "https://", "mailto:", "tel:")):
                continue
            path = urlparse(href).path or "/"
            if path.startswith("/api"):
                continue
            if any(token in path for token in ("<", ">", "${")):
                continue
            if path.endswith((".csv", ".pdf", ".zip", ".ics", ".xlsx")):
                continue
            checked.append(href)
            response = client.get(href, follow_redirects=False)
            if response.status_code == 404 or response.status_code >= 500:
                failures.append((href, response.status_code))

    assert len(checked) >= 60
    assert failures == []


def test_react_studio_module_deep_runtime_preventivi_conferimento_e_timesheet(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)
    cliente_repo = GestioneClienti(db_path=app.config["CLIENTI_DB"])
    cliente = cliente_repo.nuovo(TipoCliente.PERSONA_FISICA, nome="Roberto", cognome="Alessi")
    fascicoli = GestioneFascicoli(
        db_path=app.config["FASCICOLI_DB"],
        documents_dir=app.config["FASCICOLI_DOCS"],
        archive_dir=app.config["FASCICOLI_ARCH"],
    )
    fascicolo = fascicoli.nuovo(
        "Danno da sinistro",
        TipoFascicolo.CIVILE,
        id_cliente=cliente.id,
        nome_cliente=cliente.nome_completo,
        tribunale="Giudice di Pace - Palmi",
    )
    preventivi = GestionePreventivi(app.config["PREVENTIVI_DB"])
    preventivo = preventivi.crea_preventivo(
        id_cliente=cliente.id,
        id_fascicolo=fascicolo.id,
        oggetto="Azione risarcitoria",
        voci=[VocePreventivo("Compenso professionale", 1200.0)],
    )
    preventivi.cambia_stato_preventivo(preventivo.id, StatoPreventivo.ACCETTATO)

    with app.test_client() as client:
        _login(client)
        preventivi_response = client.get(
            "/api/v1/ui/studio-modules/preventivi",
            query_string={
                "path": f"/preventivi/conferimento/nuovo/{cliente.id}",
                "id_preventivo": preventivo.id,
                "from_page": "preventivo",
            },
            headers={"X-API-Key": "react-test-key"},
        )
        timesheet_response = client.get(
            "/api/v1/ui/studio-modules/timesheet",
            query_string={"path": "/timesheet"},
            headers={"X-API-Key": "react-test-key"},
        )

    preventivi_payload = preventivi_response.get_json()
    timesheet_payload = timesheet_response.get_json()
    conferimento = next(item for item in preventivi_payload["operations"] if item["id"] == "conferimento-incarico")
    nuovo_preventivo = next(item for item in preventivi_payload["operations"] if item["id"] == "nuovo-preventivo")
    timesheet_form = next(item for item in timesheet_payload["operations"] if item["id"] == "nuova-attivita")["form"]

    assert preventivi_response.status_code == 200
    assert preventivi_payload["source"] == "repository_reali"
    assert conferimento["form"]["action"] == "/preventivi/conferimento/nuovo"
    fields = {field["name"]: field for field in conferimento["form"]["fields"]}
    assert fields["id_cliente"]["value"] == cliente.id
    assert fields["id_fascicolo"]["value"] == fascicolo.id
    assert fields["id_preventivo"]["value"] == preventivo.id
    assert fields["avvocato_referente"]["required"] is True
    assert "numero_iscrizione_albo" in fields
    assert "ordine_avvocati" in fields
    new_fields = {field["name"]: field for field in nuovo_preventivo["form"]["fields"]}
    assert "voce_descr[]" in new_fields
    assert "voce_importo[]" in new_fields
    assert new_fields["applica_cassa"]["type"] == "checkbox"
    assert new_fields["applica_iva"]["type"] == "checkbox"
    assert timesheet_response.status_code == 200
    assert timesheet_form["action"] == "/timesheet/nuovo"
    assert any(field["name"] == "id_fascicolo" for field in timesheet_form["fields"])


def test_react_strumenti_legali_catalogo_form_e_calcolo_json(tmp_path: Path, monkeypatch):
    from web.blueprints import api_v1_react as react_api

    app = _app(tmp_path)
    _crea_operatore(app)

    def fake_uffici_competenti(
        comune: str,
        *,
        includi_speciali: bool = False,
        tipi_ufficio=None,
        solo_pec: bool = False,
    ):
        assert comune == "Taurianova"
        assert includi_speciali is False
        assert tipi_ufficio == []
        assert solo_pec is False
        return {
            "comune": comune,
            "totalVisible": 2,
            "totalOfficial": 3,
            "notes": ["Ricerca eseguita in tempo reale sulla fonte ministeriale, senza salvare copie locali."],
            "warnings": ["Verifica materia, rito, valore, foro applicabile e norme speciali prima dell'uso."],
            "source": {"title": "Ministero della Giustizia - Giustizia Map", "url": "https://www.giustizia.it/"},
            "offices": [
                {
                    "id": "ufficio-palmi",
                    "name": "Tribunale di PALMI",
                    "kind": "tribunale",
                    "typeLabel": "Tribunale",
                    "primary": True,
                    "address": "Via Roma",
                    "city": "PALMI",
                    "cap": "89015",
                    "phone": "0966 - 4169",
                    "email": "tribunale.palmi@giustizia.it",
                    "pec": "",
                    "site": "",
                    "assistenzaPct": {"orari": "dal lunedì al venerdì"},
                    "casellario": {},
                    "actions": [{"label": "Usa nel fascicolo", "href": "/fascicoli/nuovo", "method": "GET", "tone": "primary"}],
                }
            ],
        }

    monkeypatch.setattr(react_api, "ricerca_uffici_competenti", fake_uffici_competenti)

    with app.test_client() as client:
        _login(client)
        runtime_response = client.get(
            "/api/v1/ui/studio-modules/strumenti-forensi",
            query_string={"tool": "interessi", "app": "calcolo_interessi_di_mora"},
            headers={"X-API-Key": "react-test-key"},
        )
        calc_response = client.post(
            "/api/v1/ui/strumenti-legali/interessi",
            data={
                "int_tipo": "legali",
                "int_capitale": "1000",
                "int_data_inizio": "2024-01-01",
                "int_data_fine": "2024-12-31",
            },
            headers={"X-API-Key": "react-test-key"},
        )
        uffici_response = client.post(
            "/api/v1/ui/strumenti-legali/uffici_competenti",
            data={"comune": "Taurianova"},
            headers={"X-API-Key": "react-test-key"},
        )

    runtime_payload = runtime_response.get_json()
    calc_payload = calc_response.get_json()
    uffici_payload = uffici_response.get_json()
    suite = next(item for item in runtime_payload["operations"] if item["id"] == "suite-strumenti")
    uffici = next(item for item in runtime_payload["operations"] if (item.get("tool") or {}).get("toolId") == "uffici_competenti")
    interessi = next(item for item in runtime_payload["operations"] if (item.get("tool") or {}).get("toolId") == "interessi")
    onorari = next(item for item in runtime_payload["operations"] if (item.get("tool") or {}).get("toolId") == "onorari_forensi")
    uffici_fields = {field["name"]: field for field in uffici["form"]["fields"]}
    interessi_fields = {field["name"]: field for field in interessi["form"]["fields"]}
    onorari_fields = {field["name"]: field for field in onorari["form"]["fields"]}

    assert runtime_response.status_code == 200
    assert runtime_payload["source"] == "repository_reali"
    assert len(suite["records"]) >= 30
    assert any(record["id"] == "calcolo_interessi_di_mora" for record in suite["records"])
    assert uffici["title"] == "Uffici competenti per Comune"
    assert uffici["form"]["action"] == "/api/v1/ui/strumenti-legali/uffici_competenti"
    assert uffici_fields["comune"]["required"] is True
    assert uffici_fields["includi_speciali"]["type"] == "checkbox"
    assert interessi["title"] == "Calcolo Interessi di Mora"
    assert interessi["form"]["action"] == "/api/v1/ui/strumenti-legali/interessi"
    assert interessi_fields["int_capitale"]["type"] == "number"
    assert interessi_fields["int_tipo"]["value"] == "mora_commerciale"
    assert onorari_fields["onorari_fasi"]["type"] == "multiselect"
    assert len(onorari_fields["onorari_fasi"]["options"]) >= 4
    assert onorari_fields["onorari_cliente_qualificato"]["type"] == "select"
    assert onorari_fields["onorari_convenzione_predisposta_avvocato"]["type"] == "select"
    assert onorari_fields["onorari_equo_compenso_verificato"]["type"] == "select"
    assert onorari_fields["onorari_informativa_scritta"]["type"] == "select"

    assert calc_response.status_code == 200
    assert calc_payload["ok"] is True
    assert calc_payload["toolId"] == "interessi"
    assert any(metric["label"] == "Interessi maturati" for metric in calc_payload["metrics"])
    assert calc_payload["tables"][0]["title"] == "Segmenti di calcolo"
    assert uffici_response.status_code == 200
    assert uffici_payload["ok"] is True
    assert uffici_payload["toolId"] == "uffici_competenti"
    assert uffici_payload["offices"][0]["name"] == "Tribunale di PALMI"
    assert uffici_payload["tables"][0]["title"] == "Riepilogo uffici"


def test_endpoint_uffici_competenti_accetta_filtro_tipologia_per_nuovo_fascicolo(tmp_path: Path, monkeypatch):
    from web.blueprints import api_v1_react as react_api

    app = _app(tmp_path)
    _crea_operatore(app)
    calls: list[dict[str, object]] = []

    def fake_uffici_competenti(
        comune: str,
        *,
        includi_speciali: bool = False,
        tipi_ufficio=None,
        solo_pec: bool = False,
    ):
        calls.append({
            "comune": comune,
            "includi_speciali": includi_speciali,
            "tipi_ufficio": list(tipi_ufficio or []),
            "solo_pec": solo_pec,
        })
        return {
            "comune": comune,
            "totalVisible": 1,
            "totalOfficial": 3,
            "notes": ["Ricerca eseguita sulla fonte ministeriale."],
            "warnings": ["Verifica materia, rito, valore e foro applicabile prima dell'uso."],
            "source": {"title": "Ministero della Giustizia - Giustizia Map", "url": "https://www.giustizia.it/"},
            "offices": [
                {
                    "id": "unep-palmi",
                    "name": "Unep presso il Tribunale di PALMI",
                    "kind": "unep",
                    "typeLabel": "UNEP",
                    "primary": True,
                    "codiceMinistero": "0800570094",
                    "codiceGiustiziaLocale": "GLRC",
                    "address": "Via Sauro",
                    "city": "PALMI",
                    "cap": "89015",
                    "phone": "",
                    "email": "",
                    "pec": "unep.tribunale.palmi@giustiziacert.it",
                    "site": "",
                    "assistenzaPct": {},
                    "casellario": {},
                    "actions": [{"label": "Usa nel fascicolo", "href": "/fascicoli/nuovo", "method": "GET", "tone": "primary"}],
                }
            ],
        }

    monkeypatch.setattr(react_api, "ricerca_uffici_competenti", fake_uffici_competenti)

    with app.test_client() as client:
        _login(client)
        response = client.post(
            "/api/v1/ui/strumenti-legali/uffici_competenti",
            data={
                "comune": "Taurianova",
                "includi_speciali": "1",
                "tipo_ufficio": "unep",
            },
            headers={"X-API-Key": "react-test-key"},
        )

    payload = response.get_json()

    assert response.status_code == 200
    assert calls == [{
        "comune": "Taurianova",
        "includi_speciali": True,
        "tipi_ufficio": ["unep"],
        "solo_pec": False,
    }]
    assert payload["ok"] is True
    assert payload["offices"][0]["kind"] == "unep"
    assert payload["offices"][0]["codiceMinistero"] == "0800570094"
    assert payload["offices"][0]["pec"] == "unep.tribunale.palmi@giustiziacert.it"


def test_react_studio_module_frontend_supporta_rotte_profonde_e_form_reali():
    page_source = Path("frontend/src/components/StudioModulePage.tsx").read_text(encoding="utf-8")
    runtime_source = Path("frontend/src/studioModuleRuntime.ts").read_text(encoding="utf-8")

    assert "currentPath.startsWith(`${cardPath}/`)" in page_source
    assert "field.type === 'hidden'" in page_source
    assert "field.type === 'checkbox'" in page_source
    assert "field.type === 'file'" in page_source
    assert "field.type === 'multiselect'" in page_source
    assert "normaliseStudioRuntimeResult" in page_source
    assert "OfficeResultCards" in page_source
    assert "Assistenza depositi telematici" in page_source
    assert "onSubmitOperation(event, operation)" in page_source
    assert "fetch(operation.form.action" in page_source
    assert "toolId: text(tool.toolId)" in runtime_source
    assert "offices: list(item.offices).map(normaliseOffice)" in runtime_source
    assert "encType={operation.form.enctype || undefined}" in page_source
    assert "params.set('path', window.location.pathname)" in runtime_source
    assert "current.forEach((value, key) => params.append(key, value))" in runtime_source


def test_react_migration_matrice_completa_route_api_e_card_operative(tmp_path: Path):
    """Gate finale: ogni voce richiesta deve servire React e avere azioni reali.

    Questo test copre il primo blocco, i servizi telematici, studio e
    amministrazione. Le route di scrittura, download e API restano fuori dal
    gate HTML, ma le card React devono puntare a href/form/endpoint effettivi.
    """

    def _collect_links(value):
        links = []
        if isinstance(value, dict):
            for key, item in value.items():
                key_norm = str(key).lower()
                if isinstance(item, str) and (
                    key_norm == "action"
                    or key_norm == "href"
                    or key_norm.endswith("href")
                    or key_norm.endswith("endpoint")
                    or key_norm in {"list", "detail", "sync", "settings", "compose"}
                    or item.startswith("/")
                    or item.startswith("http://")
                    or item.startswith("https://")
                ):
                    links.append(item)
                else:
                    links.extend(_collect_links(item))
        elif isinstance(value, list):
            for item in value:
                links.extend(_collect_links(item))
        return links

    def _assert_react_shell(client, label: str, path: str):
        response = client.get(path)
        html = response.get_data(as_text=True)
        assert response.status_code == 200, f"{label}: {path}"
        assert '<html lang="it" class="react-shell-document">' in html, f"{label}: {path}"
        assert 'id="root"' in html, f"{label}: {path}"

    def _assert_payload_operativo(client, label: str, path: str, *, require_links: bool = True):
        response = client.get(path, headers={"X-API-Key": "react-test-key"})
        assert response.status_code == 200, f"{label}: {path}"
        assert response.is_json, f"{label}: {path}"
        payload = response.get_json()
        assert isinstance(payload, dict), label
        if "source" in payload:
            assert payload["source"] in {"repository_reali", "errore_controllato"}, label
        contracts = payload.get("contracts") or {}
        if contracts:
            assert contracts.get("mock_fallback") is False, label
        links = [
            link
            for link in _collect_links(payload)
            if isinstance(link, str)
            and link.strip()
            and link.strip() != "#"
            and not link.strip().startswith("javascript:")
        ]
        assert all("_legacy=1" not in link for link in links), label
        if require_links:
            assert links, label
        return payload

    app_source = Path("frontend/src/App.tsx").read_text(encoding="utf-8")
    studio_source = Path("frontend/src/studioModuleData.ts").read_text(encoding="utf-8")
    assert "_legacy=1" not in studio_source
    assert "legacy(" not in studio_source

    expected_visible_labels = (
        "Panoramica",
        "Priorità dello studio",
        "Cerca nello studio",
        "Recenti",
        "Calendario",
        "Nuovo Appuntamento",
        "Ore lavorate",
        "Tutti i Fascicoli",
        "Nuovo Fascicolo",
        "Archivio",
        "Clienti e Anagrafiche",
        "Nuovo Cliente",
        "Cartelle Condivise",
        "Soggetti e Parti",
        "Nuovo Soggetto",
        "Email PEC",
        "Email ordinaria",
        "PEC",
        "Messaggi",
        "Nuovo SMS o WhatsApp",
        "Scadenziario",
        "Nuova Scadenza",
        "Prepara l’udienza",
        "Controlli prima del deposito",
        "Tutti i depositi telematici",
        "Civile: PolisWeb e PST",
        "Penale: portale PDP",
        "Amministrativo: PAT (TAR)",
        "Tributario: PTT",
        "Uffici giudiziari e loro PEC",
        "Controlli prima del deposito",
        "Guida firma digitale",
        "Parcelle e Fatture",
        "Preventivi e Incarichi",
        "Calcolo compensi forensi",
        "Editor di atti e documenti",
        "Atti da modello",
        "Statistiche",
        "Cerca norme, sentenze e prassi",
        "Archivio sentenze per corte",
        "Strumenti Forensi",
        "Strumenti Operativi",
        "Sito Studio",
        "Notifiche",
        "Pagamenti",
        "Backup",
        "Impostazioni Studio",
        "Collega Google o Outlook",
        "Amministrazione",
        "Importa pratiche",
        "Utenti",
        "Profili e Permessi",
        "Registro attività degli utenti",
        "Database",
        "Privacy: registro dei trattamenti",
    )
    for label in expected_visible_labels:
        assert label in app_source or label in studio_source, label
    assert "2026/004 - N.RG" not in app_source

    app = _app(tmp_path)
    _crea_operatore(app)
    cliente_repo = GestioneClienti(db_path=app.config["CLIENTI_DB"])
    cliente = cliente_repo.nuovo(TipoCliente.PERSONA_FISICA, nome="Matrice", cognome="React")
    soggetto = GestioneSoggetti(app.config["SOGGETTI_DB"], app.config["SOGGETTI_PARTI_DB"]).crea(
        TipoSoggetto.PERSONA_FISICA,
        nome="Parte",
        cognome="Verificata",
    )
    fascicoli = GestioneFascicoli(
        db_path=app.config["FASCICOLI_DB"],
        documents_dir=app.config["FASCICOLI_DOCS"],
        archive_dir=app.config["FASCICOLI_ARCH"],
    )
    fascicolo = fascicoli.nuovo(
        "Matrice React completa",
        TipoFascicolo.CIVILE,
        id_cliente=cliente.id,
        nome_cliente=cliente.nome_completo,
        tribunale="Tribunale di Milano",
        numero_rg="139",
        anno_rg=2023,
    )
    # Il database sintetico deve attraversare la preparazione di rilascio:
    # la GET della cartella non installa cataloghi e non migra dati.
    from pct.fascicoli_clienti_index import prepare_sqlite_client_index

    runtime_fascicoli = _fascicoli_repository(app)
    prepare_sqlite_client_index(
        runtime_fascicoli._studio_db.db_path, backup_dir=tmp_path / "backup-indice-clienti",
    )
    scadenza = GestioneScadenziario(db_path=app.config["SCADENZIARIO_DB"]).nuova(
        "Deposito memoria",
        TipoTermine.DEPOSITO_MEMORIA,
        date.today().isoformat(),
        id_fascicolo=fascicolo.id,
    )

    first_block_routes = {
        "Panoramica": "/",
        "Priorità dello studio": "/workspace-intelligente",
        "Cerca nello studio": "/global-search",
        "Recenti": f"/fascicoli/{fascicolo.id}",
        "Calendario": "/agenda",
        "Nuovo Appuntamento": "/agenda/nuovo",
        "Ore lavorate": "/timesheet",
        "Tutti i Fascicoli": "/fascicoli",
        "Nuovo Fascicolo": "/fascicoli/nuovo",
        "Archivio": "/fascicoli/archivio",
        "Clienti e Anagrafiche": "/clienti",
        "Nuovo Cliente": "/clienti/nuovo",
        "Cartelle Condivise": "/cartelle-condivise",
        "Soggetti e Parti": "/soggetti",
        "Nuovo Soggetto": "/soggetti/nuovo",
        "Email PEC": "/email/",
        "Email ordinaria": "/email-ordinaria/",
        "Messaggi": "/messaggi",
        "Nuovo SMS o WhatsApp": "/messaggi/nuovo",
        "Scadenziario": "/scadenziario",
        "Nuova Scadenza": "/scadenziario/nuova",
        "Prepara l’udienza": "/wizard-pro/",
        "Dettaglio Cliente": f"/clienti/{cliente.id}/cartella",
        "Dettaglio Soggetto": f"/soggetti/{soggetto.id}",
        "Dettaglio Scadenza": f"/scadenziario/{scadenza.id}",
        "Modifica Scadenza": f"/scadenziario/{scadenza.id}/modifica",
    }
    telematico_routes = {
        "Servizi Telematici": "/telematico",
        "Tutti i depositi telematici": "/telematico",
        "Civile: PolisWeb e PST": "/polisWeb",
        "Penale: portale PDP": "/pdp",
        "Amministrativo: PAT (TAR)": "/pat",
        "Tributario: PTT": "/sigit",
        "Uffici giudiziari e loro PEC": "/tribunali",
        "Guida firma digitale": "/guida/firma-digitale",
    }
    react_studio_routes = {
        "Studio": "/studio",
        "Parcelle e Fatture": "/fatturazione",
        "Preventivi e Incarichi": "/preventivi",
        "Calcolo compensi forensi": "/compensi-forensi",
        "Documenti": "/documenti",
        "Editor di atti e documenti": "/editor-professionale",
        "Scrivi su foglio bianco": "/template-atti/editor",
        "Atti da modello": "/redazione-atti",
        "Template Atti": "/template-atti",
        "Catalogo Template": "/template-atti/catalogo",
        "Statistiche": "/statistiche",
        "Cerca norme, sentenze e prassi": "/ricerca-legale",
        "Archivio sentenze per corte": "/giurisprudenza",
        "Legal Intelligence": "/ricerca-legale",
        "Controlli prima del deposito": "/deposito/checklist",
        "Strumenti Forensi": "/strumenti-legali/",
        "Strumenti Operativi": "/strumenti-operativi",
        "Amministrazione": "/amministrazione",
        "Importa pratiche": "/importa-pratiche",
        "Incassi e Pagamenti": "/incassi-pagamenti",
        "Pagamenti": "/impostazioni?tab=pagamenti",
        "Fatture elettroniche (SdI)": "/impostazioni/sdi",
        "Notifiche": "/impostazioni?tab=notifiche",
        "Backup": "/backup",
        "Collega Google o Outlook": "/impostazioni/calendario",
        "Sito Studio": "/sito-studio/",
        "Builder Sito Studio": "/sito-studio/builder",
        "Redazione AI Sito Studio": "/sito-studio/redazione-ai",
        "Impostazioni Studio": "/impostazioni-studio",
        "Utenti": "/utenti",
        "Profili e Permessi": "/profili",
        "Registro attività degli utenti": "/registro-attivita",
    }
    with app.test_client() as client:
        _login(client)
        for label, path in first_block_routes.items():
            _assert_react_shell(client, label, path)

        _assert_react_shell(client, "Registro GDPR", "/privacy/registro")
        _assert_react_shell(client, "Nuovo trattamento GDPR", "/privacy/registro/nuovo")
        _assert_react_shell(client, "Alias Registro GDPR", "/registro-gdpr")
        _assert_react_shell(client, "Database", "/admin/database")

        for label, path in react_studio_routes.items():
            _assert_react_shell(client, label, path)

        for label, path in telematico_routes.items():
            _assert_react_shell(client, label, path)

        response = client.get("/sigp/")
        assert response.status_code in {302, 303}, "SIGP redirect"
        assert response.headers["Location"].endswith("/portali/pst/acquisizione")

        for label, path in {
            "Panoramica": "/api/v1/ui/dashboard",
            "Priorità dello studio": "/api/v1/ui/dashboard?refresh=1",
            "Agenda": "/api/v1/ui/agenda",
            "Fascicoli": "/api/v1/ui/fascicoli",
            "Nuovo Fascicolo": "/api/v1/ui/fascicoli/nuovo",
            "Archivio Fascicoli": "/api/v1/ui/fascicoli/archivio",
            "Clienti": "/api/v1/ui/clienti",
            "Nuovo Cliente": "/api/v1/ui/clienti/nuovo",
            "Cartella Cliente": f"/api/v1/ui/clienti/{cliente.id}/cartella",
            "Soggetti": "/api/v1/ui/soggetti",
            "Email PEC": "/api/v1/ui/email",
            "Email ordinaria": "/api/v1/ui/email-ordinaria",
            "Messaggi": "/api/v1/ui/messaggi",
            "Nuovo SMS o WhatsApp": "/api/v1/ui/messaggi/nuovo",
            "Scadenziario": "/api/v1/ui/scadenziario",
            "Nuova Scadenza": "/api/v1/ui/scadenziario/nuova",
            "Builder Sito Studio": "/api/v1/ui/sito-studio/builder",
            "Redazione AI Sito Studio": "/api/v1/ui/sito-studio/redazione-ai",
            "Prepara l’udienza": "/api/v1/ui/wizard-pro",
            "Controlli prima del deposito": "/api/v1/ui/telematico/surface/checklist",
            "Tutti i depositi telematici": "/api/v1/ui/telematico",
            "Civile: PolisWeb e PST": "/api/v1/ui/telematico/surface/polisweb",
            "Penale: portale PDP": "/api/v1/ui/telematico/surface/pdp",
            "Amministrativo: PAT (TAR)": "/api/v1/ui/telematico/surface/pat",
            "Tributario: PTT": "/api/v1/ui/telematico/surface/ptt",
            "Uffici giudiziari e loro PEC": "/api/v1/ui/telematico/surface/tribunali",
            "Guida firma digitale": "/api/v1/ui/telematico/surface/firma",
            "Privacy: registro dei trattamenti": "/api/v1/ui/privacy/registro",
            "Database": "/api/v1/ui/admin/database",
            "Importa pratiche": "/api/v1/ui/import/quickorganizer",
            "Cerca nello studio": "/api/global-search?q=matrice&limit=5",
        }.items():
            _assert_payload_operativo(client, label, path, require_links=label != "Cerca nello studio")

        for module_id in (
            "studio",
            "fatturazione",
            "preventivi",
            "compensi-forensi",
            "documenti",
            "redazione-atti",
            "statistiche",
            "ricerca-legale",
            "giurisprudenza",
            "strumenti-forensi",
            "strumenti-operativi",
            "sito-studio",
            "notifiche-whatsapp",
            "incassi-pagamenti",
            "backup",
            "impostazioni-studio",
            "sincronizzazione-calendari",
            "amministrazione",
            "utenti",
            "profili",
            "registro-attivita",
            "database",
            "gdpr",
        ):
            payload = _assert_payload_operativo(client, module_id, f"/api/v1/ui/studio-modules/{module_id}")
            assert payload.get("operations"), module_id


def test_react_messaggi_bridge_usa_repository_reali(tmp_path: Path):
    app = _app(tmp_path)
    client = app.test_client()
    cliente_repo = GestioneClienti(db_path=app.config["CLIENTI_DB"])
    cliente = cliente_repo.nuovo(
        TipoCliente.PERSONA_FISICA,
        nome="Marco",
        cognome="Moscato",
        codice_fiscale="MSCMRC75E26L063G",
    )
    cliente_repo.aggiorna_recapiti(cliente.id, email="marco@example.it", cellulare="+393331234567")
    msg = Messaggio(
        id="msg-react-1",
        id_cliente=cliente.id,
        canale=CanaleMsggio.WHATSAPP,
        stato=StatoMessaggio.IN_CODA,
        nome_destinatario=cliente.nome_completo,
        telefono_destinatario="+393331234567",
        corpo="Promemoria documenti",
        sid_esterno="https://wa.me/393331234567?text=Promemoria",
        creato_il=datetime.now().isoformat(timespec="seconds"),
    )
    messaggi = GestioneMessaggi(ConfigMessaggistica(), db_path=app.config["MESSAGGI_DB"])
    messaggi._messaggi[msg.id] = msg
    messaggi._salva()
    _crea_operatore(app)
    _login(client)

    list_response = client.get("/api/v1/ui/messaggi")
    new_response = client.get(
        "/api/v1/ui/messaggi/nuovo",
        query_string={"id_cliente": cliente.id, "canale": "WHATSAPP"},
    )
    list_payload = list_response.get_json()
    new_payload = new_response.get_json()

    assert list_response.status_code == 200
    assert new_response.status_code == 200
    assert list_payload["source"] == "repository_reali"
    assert list_payload["contracts"]["writes"] == "operational_routes"
    assert list_payload["summary"]["total"] == 1
    assert list_payload["summary"]["manualWhatsapp"] == 1
    assert list_payload["items"][0]["channel"] == "WHATSAPP"
    assert list_payload["items"][0]["clientLabel"] == "Moscato Marco"
    from urllib.parse import urlparse

    whatsapp_link = urlparse(list_payload["items"][0]["whatsappLink"])
    assert whatsapp_link.scheme == "https"
    assert whatsapp_link.netloc == "wa.me"
    assert whatsapp_link.path == "/393331234567"
    assert new_payload["contracts"]["writes"] == "operational_routes"
    assert new_payload["query"]["channel"] == "WHATSAPP"
    assert new_payload["clientOptions"][0]["phone"] == "+393331234567"
    assert new_payload["actions"]["sendEndpoint"] == "/messaggi/nuovo"


def test_react_dashboard_usa_bridge_reale_senza_mock(tmp_path: Path):
    app = _app(tmp_path)
    client = app.test_client()

    response = client.get("/api/v1/ui/dashboard", headers={"X-API-Key": "react-test-key"})
    payload = response.get_json()

    assert response.status_code == 200
    assert payload["source"] in {"repository_reali", "errore_controllato"}
    assert "stats" in payload
    assert set(payload["stats"]) == {
        "todayAppointments",
        "urgentDeadlines",
        "openMatters",
        "unpaidAmount",
        "documentsToReview",
        "urgentActions",
        "pecUnread",
        "clientMessages",
        "expiringQuotes",
        "missingAssignments",
    }
    assert "fascicoli" in payload
    assert payload["contracts"]["mock_fallback"] is False
    for key in (
        "pec",
        "emails",
        "client_messages",
        "agenda",
        "today_operations",
        "incomplete_registry",
        "missing_engagements",
        "high_priority_matters",
        "deadline_distribution",
        "economic",
        "lex_suggestions",
    ):
        assert key in payload


def test_react_dashboard_cache_breve_e_email_recenti_ordinarie_separate_da_pec(tmp_path: Path):
    app = _app(tmp_path)
    client = app.test_client()

    _email_repository(app).aggiungi(
        EmailRicevuta(
            id="pec-dashboard",
            cartella=CartellaEmail.INBOX,
            stato=StatoEmail.NON_LETTA,
            mittente="cancelleria@giustiziapec.it",
            mittente_nome="Cancelleria PEC",
            oggetto="PEC da mostrare solo nella card PEC",
            data=datetime.now().isoformat(timespec="seconds"),
            stato_pct="ACCETTATO_PEC",
        )
    )
    _email_repository(app, "EMAIL_ORDINARIA_DB").aggiungi(
        EmailRicevuta(
            id="mail-ordinaria-dashboard",
            cartella=CartellaEmail.INBOX,
            stato=StatoEmail.NON_LETTA,
            mittente="cliente@example.it",
            mittente_nome="Cliente ordinario",
            oggetto="Email ordinaria da mostrare in Panoramica",
            data=datetime.now().isoformat(timespec="seconds"),
        )
    )

    first = client.get(
        "/api/v1/ui/dashboard",
        query_string={"refresh": "1"},
        headers={"X-API-Key": "react-test-key"},
    )
    second = client.get("/api/v1/ui/dashboard", headers={"X-API-Key": "react-test-key"})
    refreshed = client.get(
        "/api/v1/ui/dashboard",
        query_string={"refresh": "1"},
        headers={"X-API-Key": "react-test-key"},
    )

    payload = first.get_json()
    assert first.status_code == 200
    assert second.status_code == 200
    assert refreshed.status_code == 200
    assert first.headers["X-IUSENTRA-Cache"] == "MISS"
    assert second.headers["X-IUSENTRA-Cache"] == "HIT"
    assert refreshed.headers["X-IUSENTRA-Cache"] == "MISS"
    #  Dalla 2.284.0 il quadro Panoramica dichiara anche eta, condivisione tra
    #  worker e scadenza del quadro riusato (cache condivisa Redis).
    assert payload["cache"] == {
        "hit": False,
        "ttl_seconds": 60,
        "age_seconds": 0,
        "shared": False,
        "stale": False,
    }
    assert payload["pec"][0]["id"] == "pec-dashboard"
    assert payload["emails"][0]["id"] == "mail-ordinaria-dashboard"
    assert payload["emails"][0]["href"] == "/email-ordinaria/messaggio/mail-ordinaria-dashboard"
    assert payload["contracts"]["ordinary_email_recent_enabled"] is True
    assert payload["contracts"]["pec_and_ordinary_email_separated"] is True


def test_react_agenda_bridge_usa_agenda_e_scadenziario_reali(tmp_path: Path):
    app = _app(tmp_path)
    client = app.test_client()
    today = date.today()

    cliente = GestioneClienti(db_path=app.config["CLIENTI_DB"]).nuovo(
        TipoCliente.PERSONA_FISICA,
        nome="Mario",
        cognome="Rossi",
    )
    fascicolo = GestioneFascicoli(
        db_path=app.config["FASCICOLI_DB"],
        documents_dir=app.config["FASCICOLI_DOCS"],
        archive_dir=app.config["FASCICOLI_ARCH"],
    ).nuovo(
        "Rossi c. Alfa",
        TipoFascicolo.CIVILE,
        id_cliente=cliente.id,
        nome_cliente=cliente.nome_completo,
        numero_rg="123",
        anno_rg=today.year,
        tribunale="Tribunale di Milano",
    )
    Agenda(db_path=app.config["AGENDA_DB"]).aggiungi(
        "Udienza civile",
        TipoAppuntamento.UDIENZA,
        datetime.combine(today, datetime.min.time()).replace(hour=10).isoformat(timespec="minutes"),
        luogo="Aula 1",
        cliente="Mario Rossi",
        procedimento=f"RG 123/{today.year}",
        tribunale="Tribunale di Milano",
    )
    scadenziario = GestioneScadenziario(db_path=app.config["SCADENZIARIO_DB"])
    scadenziario.nuova(
        "Deposito memoria",
        TipoTermine.DEPOSITO_MEMORIA,
        today.isoformat(),
        id_fascicolo=fascicolo.id,
    )
    remote_hearing_url = "https://teams.microsoft.com/l/meetup-join/19%3ameeting_test"
    scadenziario.nuova(
        "Udienza audiovisiva",
        TipoTermine.UDIENZA,
        today.isoformat(),
        id_fascicolo=fascicolo.id,
        note=(
            "Orario udienza: 16:45\n"
            "Modalità udienza: Da remoto\n"
            f"Link udienza audiovisiva: {remote_hearing_url}"
        ),
        hearing_time="16:45",
        remote_hearing_mode="audiovisiva",
        remote_hearing_url=remote_hearing_url,
        remote_hearing_time="16/07/2026 ore 16:45",
        remote_hearing_verified=True,
    )
    linked_deadline = scadenziario.nuova(
        "Classifica PEC e conferma adempimenti",
        TipoTermine.DEPOSITO_MEMORIA,
        today.isoformat(),
        id_fascicolo="fasc-pec",
    )
    Agenda(db_path=app.config["AGENDA_DB"]).aggiungi(
        "Presidio PEC - Presidio anomalie PEC: POSTA CERTIFICATA: COMUNICAZIONE 3950/2026/LAV",
        TipoAppuntamento.UDIENZA,
        datetime.combine(today, datetime.min.time()).replace(hour=11).isoformat(timespec="minutes"),
        durata_minuti=30,
        cliente="Mario Rossi",
        procedimento=f"RG 3950/{today.year}",
        tribunale="Tribunale di Milano",
        note=(
            f"Scadenza: {linked_deadline.id}\n"
            "Oggetto: FISSAZIONE UDIENZA DI DISCUSSIONE. "
            "Descrizione: FISSATA UDIENZA DI DISCUSSIONE con strumenti audiovisivi."
        ),
    )

    response = client.get(
        "/api/v1/ui/agenda",
        query_string={"from": today.isoformat(), "to": today.isoformat()},
        headers={"X-API-Key": "react-test-key"},
    )
    payload = response.get_json()

    assert response.status_code == 200
    assert payload["source"] == "repository_reali"
    assert payload["contracts"]["mock_fallback"] is False
    assert payload["contracts"]["read_only"] is True
    assert {item["source"] for item in payload["events"]} == {"agenda", "scadenziario"}
    assert any(item["title"] == "Udienza civile" for item in payload["events"])
    assert any(item["title"] == "Deposito memoria" for item in payload["events"])
    deadline_event = next(item for item in payload["events"] if item["title"] == "Deposito memoria")
    assert deadline_event["matter"] == f"RG 123/{today.year}"
    assert deadline_event["client"] == cliente.nome_completo
    hearing_event = next(item for item in payload["events"] if item["title"] == "Udienza audiovisiva")
    assert hearing_event["start"].endswith("T16:45")
    assert hearing_event["timeLabel"] == "16:45"
    assert hearing_event["remoteHearingUrl"] == remote_hearing_url
    assert hearing_event["remoteHearingMode"] == "audiovisiva"
    assert deadline_event["displayTitle"] == f"{cliente.nome_completo} · RG 123/{today.year}"
    assert fascicolo.id not in deadline_event["displayTitle"]
    pec_event = next(item for item in payload["events"] if str(item["title"]).startswith("Presidio PEC"))
    assert pec_event["legalLabel"] == "Fissazione udienza"
    assert pec_event["displayTitle"] == f"Mario Rossi · RG 3950/{today.year}"
    assert "Presidio PEC" not in pec_event["displayTitle"]
    assert any(line.startswith("Oggetto:") for line in pec_event["detailLines"])
    visible = " ".join(
        str(pec_event.get(key) or "")
        for key in ("displayTitle", "subtitle", "notes", "originTitle", "detailTitle")
    )
    visible = " ".join([visible, *pec_event["detailLines"]])
    for token in ("Presidio PEC", "PEC_AUDIT", "pipeline", "audit-grade", "payload", "runtime", "backend", "frontend", "legacy", "json_api"):
        assert token.lower() not in visible.lower()
    assert not any(item["id"] == f"scadenza-{linked_deadline.id}" for item in payload["events"])


def test_react_agenda_bridge_espone_istruzioni_pdf_senza_piattaforma_generica(tmp_path: Path):
    app = _app(tmp_path)
    client = app.test_client()
    hearing_day = date(2026, 11, 23)
    access_info = (
        "Istruzioni per acquisire il link udienza: depositare o comunicare una nota "
        "nel fascicolo telematico entro il 05/11/2026 con indirizzo e-mail per ricevere "
        "il link e numero di telefono mobile per eventuali difficoltà di collegamento."
    )
    appointment = Agenda(db_path=app.config["AGENDA_DB"]).aggiungi(
        "Fissazione udienza - 23/11/2026 - RG 393/2026",
        TipoAppuntamento.UDIENZA,
        datetime.combine(hearing_day, datetime.min.time()).replace(hour=15).isoformat(timespec="minutes"),
        durata_minuti=60,
        luogo="Udienza mista: in presenza e da remoto",
        procedimento="RG 393/2026",
        tribunale="Tribunale di Palmi",
        note=(
            "Link udienza audiovisiva: da acquisire dal PDF allegato.\n"
            f"Istruzioni accesso udienza: {access_info}"
        ),
        remote_hearing_detected=True,
        remote_hearing_mode="mista",
        remote_hearing_platform="altra",
        remote_hearing_access_info=access_info,
        remote_hearing_pdf_required=True,
    )

    response = client.get(
        "/api/v1/ui/agenda",
        query_string={"from": hearing_day.isoformat(), "to": hearing_day.isoformat(), "selected_id": appointment.id},
        headers={"X-API-Key": "react-test-key"},
    )
    payload = response.get_json()
    event = next(item for item in payload["events"] if item["id"] == appointment.id)

    assert response.status_code == 200
    assert event["remoteHearingPdfRequired"] is True
    assert event["remoteHearingAccessInfo"] == access_info
    assert event["remoteHearingPlatform"] == ""


def test_react_agenda_bridge_esclude_azioni_annullate_dal_planner_operativo(tmp_path: Path):
    app = _app(tmp_path)
    client = app.test_client()
    due_day = date(2026, 7, 21)

    agenda = Agenda(db_path=app.config["AGENDA_DB"])
    appuntamento = agenda.aggiungi(
        "Opposizione alla trattazione scritta ex art. 127-ter c.p.c.",
        TipoAppuntamento.UDIENZA,
        datetime.combine(due_day, datetime.min.time()).replace(hour=13, minute=46).isoformat(timespec="minutes"),
    )
    agenda.cambia_stato(appuntamento.id, StatoAppuntamento.ANNULLATO)

    scadenziario = GestioneScadenziario(db_path=app.config["SCADENZIARIO_DB"])
    scadenza = scadenziario.nuova(
        "Opposizione alla trattazione scritta ex art. 127-ter c.p.c.",
        TipoTermine.UDIENZA,
        due_day.isoformat(),
    )
    scadenziario.aggiorna(scadenza.id, stato=StatoTermine.ANNULLATO)

    response = client.get(
        "/api/v1/ui/agenda",
        query_string={"from": due_day.isoformat(), "to": due_day.isoformat()},
        headers={"X-API-Key": "react-test-key"},
    )

    assert response.status_code == 200
    assert response.get_json()["events"] == []


def test_react_agenda_presidio_documentale_annullato_non_mostra_adempimento_operativo(tmp_path: Path):
    app = _app(tmp_path)
    client = app.test_client()
    due_day = date(2026, 8, 31)

    Agenda(db_path=app.config["AGENDA_DB"]).aggiungi(
        "Attività processuale da presidiare - 31/08/2026 - RG 143/2026",
        TipoAppuntamento.SCADENZA,
        datetime.combine(due_day, datetime.min.time()).replace(hour=9).isoformat(timespec="minutes"),
        durata_minuti=45,
        cliente="Zagari Giovanna",
        procedimento="RG 143/2026",
        tribunale="TRIBUNALE DI REGGIO EMILIA",
        note=(
            "PEC_AUDIT:docpresidio:7950985A:5193379A:termine:2026-08-31\n"
            "Tipo evento: fascicolo_documenti_audit\n"
            "Fonte documentale: Ricorso Zagari (originale notificato).pdf\n"
            "Presidio documentale automatico annullato: la fonte non contiene un adempimento dell'ufficio. "
            "Motivo: atto_di_parte_non_genera_adempimento_automatico"
        ),
    )

    response = client.get(
        "/api/v1/ui/agenda",
        query_string={"from": due_day.isoformat(), "to": due_day.isoformat()},
        headers={"X-API-Key": "react-test-key"},
    )
    event = response.get_json()["events"][0]
    visible = " ".join(
        str(event.get(key) or "")
        for key in ("legalLabel", "displayTitle", "originTitle", "notes", "detailTitle")
    )
    visible = " ".join([visible, *event["detailLines"]])

    assert response.status_code == 200
    assert event["legalLabel"] == "Presidio documentale annullato"
    assert event["displayTitle"] == "Zagari Giovanna · RG 143/2026"
    assert any("atto di parte" in line for line in event["detailLines"])
    assert "Attività processuale da presidiare" not in visible
    assert "Adempimento" not in visible


def test_react_agenda_bridge_mostra_subito_la_valutazione_notifica_sentenza() -> None:
    from web.services.react_agenda_bridge import _legal_label

    assert _legal_label(
        "Sentenza da valutare per la notifica - Romeo Maria · RG 1428/2026",
        "SCADENZA",
        "Esamina la sentenza e conferma se procedere con la notifica.",
    ) == "Sentenza da valutare per la notifica"


def test_react_agenda_bridge_non_usa_termine_giuridico_per_sentenza_da_cancelleria() -> None:
    from web.services.react_agenda_bridge import _legal_label

    label = _legal_label(
        "Termine giuridico - Monea Mariano - RG 1394/2026",
        "SCADENZA",
        (
            "POSTA CERTIFICATA: COMUNICAZIONE 1394/2026/LAV. "
            "Oggetto: SENTENZA A VERBALE (art. 127-ter c.p.c.) con comunicazione di cancelleria. "
            "La comunicazione non prova la notifica dell'avvocato."
        ),
    )

    assert label == "Sentenza da valutare per la notifica"
    assert label != "Termine giuridico"


def test_react_agenda_bridge_comunicazione_cancelleria_non_diventa_termine_generico() -> None:
    from web.services.react_agenda_bridge import _legal_label

    label = _legal_label(
        "Termine giuridico - Comunicazione di cancelleria",
        "SCADENZA",
        "POSTA CERTIFICATA: COMUNICAZIONE 2780/2024/LAV. Verificare il provvedimento collegato.",
    )

    assert label == "Comunicazione di cancelleria da esaminare"
    assert label != "Termine giuridico"


def test_react_agenda_presidio_notifica_senza_marker_pec_non_apre_documenti_fascicolo() -> None:
    from web.services.react_agenda_bridge import _source_evidence

    source = _source_evidence(
        "IUSENTRA_LEGAL_NOTIFICATION:legal-notification-presidio:presidio-alfano:da_preparare\n"
        "Fonte documentale: 19040620s.pdf",
        matter_id="C3565650",
        source_name="19040620s.pdf",
    )

    assert source == {
        "sourceHref": "",
        "sourceLabel": "PEC sorgente da riallineare",
        "sourceKind": "pec",
        "sourceVerified": False,
    }


def test_react_agenda_fonte_corpo_pec_apre_pec_originale_non_allegato_vuoto() -> None:
    from web.services.react_agenda_bridge import _source_evidence

    source = _source_evidence(
        "PEC_AUDIT:pec_rinvio\nFonte documentale: corpo PEC",
        matter_id="FASC-RINVIO",
        source_name="corpo PEC",
    )

    assert source == {
        "sourceHref": "/email/?audit_id=pec_rinvio",
        "sourceLabel": "PEC originale",
        "sourceKind": "pec",
        "sourceVerified": True,
    }


def test_react_agenda_marker_strutturale_preserva_id_legacy_con_due_punti() -> None:
    from web.services.react_agenda_bridge import _source_evidence

    source = _source_evidence(
        "Fonte documentale: corpo PEC",
        external_uid="PEC_AUDIT:email:03c7d9aef123:hearing:udienza-1:deadline",
        source_name="corpo PEC",
    )

    assert source["sourceHref"] == "/email/?audit_id=email%3A03c7d9aef123"
    assert source["sourceKind"] == "pec"
    assert source["sourceVerified"] is True


def test_react_agenda_fonte_testo_href_apre_pec_originale_non_allegato_vuoto() -> None:
    from web.services.react_agenda_bridge import _source_evidence

    source = _source_evidence(
        "PEC_AUDIT:pec_link\nFonte documentale: testo/href",
        matter_id="FASC-LINK",
        source_name="testo/href",
    )

    assert source == {
        "sourceHref": "/email/?audit_id=pec_link",
        "sourceLabel": "PEC originale",
        "sourceKind": "pec",
        "sourceVerified": True,
    }


def test_react_agenda_fonte_link_udienza_apre_zip_pdf_della_pec() -> None:
    from web.services.react_agenda_bridge import _source_evidence

    source = _source_evidence(
        "PEC_AUDIT:pec_udienza_2780\nFonte link udienza: Decreto fissazione udienza 8960334s.pdf.zip",
        matter_id="FASC-2780",
        source_name="",
    )

    assert source == {
        "sourceHref": "/api/v1/ui/email/source/pec_udienza_2780?name=Decreto%20fissazione%20udienza%208960334s.pdf.zip",
        "sourceLabel": "PEC originale - Decreto fissazione udienza 8960334s.pdf.zip",
        "sourceKind": "pec",
        "sourceVerified": True,
    }


def test_react_agenda_label_generica_non_blocca_zip_nelle_note() -> None:
    from web.services.react_agenda_bridge import _source_evidence

    source = _source_evidence(
        "PEC_AUDIT:pec_udienza_generica\nFonte documentale: Decreto fissazione udienza 2780s.pdf.zip",
        matter_id="FASC-2780",
        source_name="corpo PEC",
    )

    assert source["sourceHref"] == "/api/v1/ui/email/source/pec_udienza_generica?name=Decreto%20fissazione%20udienza%202780s.pdf.zip"
    assert source["sourceLabel"] == "PEC originale - Decreto fissazione udienza 2780s.pdf.zip"


def test_react_agenda_profilo_pec_indicizzato_vince_su_fonte_generica() -> None:
    from web.services.react_agenda_bridge import _source_evidence

    source = _source_evidence(
        "PEC_AUDIT:pec_udienza_indicizzata\nFonte documentale: corpo PEC",
        matter_id="FASC-393",
        source_name="corpo PEC",
        indexed_source_name="4548015s.pdf.zip",
    )

    assert source == {
        "sourceHref": "/api/v1/ui/email/source/pec_udienza_indicizzata?name=4548015s.pdf.zip",
        "sourceLabel": "PEC originale - 4548015s.pdf.zip",
        "sourceKind": "pec",
        "sourceVerified": True,
    }


def test_react_agenda_fonte_evento_esatta_vince_su_altro_zip_indicizzato() -> None:
    from web.services.react_agenda_bridge import _source_evidence

    source = _source_evidence(
        "PEC_AUDIT:pec_sentenza\nFonte documentale: sentenza.pdf",
        matter_id="FASC-SENTENZA",
        source_name="sentenza.pdf",
        indexed_source_name="ricorso.pdf.zip",
    )

    assert source["sourceHref"] == "/api/v1/ui/email/source/pec_sentenza?name=sentenza.pdf"
    assert source["sourceLabel"] == "PEC originale - sentenza.pdf"


def test_link_pec_del_fascicolo_apre_il_messaggio_esatto_senza_lista(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from web.blueprints import pec_pipeline_api

    app = _app(tmp_path)
    _crea_operatore(app)
    aperti = []

    def repo(*, read_only=False):
        assert read_only

        def fonte(audit_id):
            aperti.append(audit_id)
            return {"message": {"id": audit_id, "subject": "Comunicazione di cancelleria"}}

        return SimpleNamespace(get_message_source_detail=fonte)

    monkeypatch.setattr(pec_pipeline_api, "_repo", repo)
    with app.test_client() as client:
        _login(client)
        risposta = client.get("/email/?audit_id=pec_fuori_pagina", follow_redirects=True)
        casella = client.get("/email/?audit_id=pec_fuori_pagina&view=mailbox")

    assert risposta.status_code == 200
    assert risposta.history[0].status_code == 302
    assert risposta.request.args["embed"] == "source"
    assert risposta.request.args["audit_id"] == "pec_fuori_pagina"
    assert "pec-audit:pec_fuori_pagina" in risposta.get_data(as_text=True)
    assert casella.status_code == 200
    assert aperti == ["pec_fuori_pagina"]


def test_email_source_attachment_legge_pec_read_only_senza_audit_sincrono() -> None:
    source = Path("web/blueprints/api_v1_react.py").read_text(encoding="utf-8")
    route = source[
        source.index("def email_source_attachment")
        : source.index('@api_v1_react.get("/agenda/importa")')
    ]

    assert "mode=ro" in source
    assert "PRAGMA query_only=ON" in source
    assert "repository.connect()" not in route
    assert "append_audit" not in route
    assert "pec_repository_from_paths" not in route


def test_react_agenda_limita_lookup_pec_al_periodo_e_contesti_necessari(monkeypatch) -> None:
    import web.services.react_agenda_bridge as agenda_bridge

    def appuntamento(item_id: str, when: str, procedimento: str = "") -> SimpleNamespace:
        return SimpleNamespace(
            id=item_id,
            data_ora=when,
            data_ora_dt=datetime.fromisoformat(when),
            durata_minuti=60,
            titolo="Appuntamento di prova",
            tipo=TipoAppuntamento.ALTRO,
            stato=StatoAppuntamento.PROGRAMMATO,
            procedimento=procedimento,
            descrizione="",
            note="",
        )

    def scadenza(item_id: str, due: str, note: str = "") -> SimpleNamespace:
        return SimpleNamespace(
            id=item_id,
            data_scadenza=due,
            data_calendario_obj=date.fromisoformat(due),
            titolo="Scadenza di prova",
            tipo=TipoTermine.ADEMPIMENTO,
            stato=StatoTermine.APERTO,
            descrizione="",
            note=note,
        )

    visible_appointment = appuntamento("agenda-visibile", "2026-07-21T09:00:00")
    context_appointment = appuntamento("agenda-contesto", "2026-06-01T09:00:00", "RG 123/2026")
    selected_appointment = appuntamento("agenda-selezionata", "2026-05-01T09:00:00")
    irrelevant_appointment = appuntamento("agenda-storica", "2025-01-01T09:00:00", "RG 999/2025")
    visible_deadline = scadenza("scadenza-visibile", "2026-07-22", "RG 123/2026")
    irrelevant_deadline = scadenza("scadenza-storica", "2025-01-02", "RG 999/2025")

    agenda_repo = SimpleNamespace(
        tutti=lambda: [visible_appointment, context_appointment, selected_appointment, irrelevant_appointment],
        get=lambda item_id: selected_appointment if item_id == selected_appointment.id else None,
    )
    deadline_repo = SimpleNamespace(tutte=lambda solo_aperte=False: [visible_deadline, irrelevant_deadline])
    captured: dict[str, list[str]] = {}

    def capture_profiles(items, **_kwargs):
        captured["profiles"] = [str(getattr(item, "id", "")) for item in items]
        return {}

    def capture_control(items, **_kwargs):
        captured["control"] = [str(getattr(item, "id", "")) for item in items]
        return {}

    monkeypatch.setattr(agenda_bridge, "latest_pec_profiles", capture_profiles)
    monkeypatch.setattr(agenda_bridge, "latest_control_tower_sources", capture_control)

    agenda_bridge.build_react_agenda_payload(
        lambda: agenda_repo,
        lambda: deadline_repo,
        from_value="2026-07-20",
        to_value="2026-07-26",
        selected_id=selected_appointment.id,
        pec_audit_db="pec-audit-non-usato.sqlite",
        tenant_id="studio-test",
    )

    assert set(captured["profiles"]) == {
        "agenda-visibile",
        "agenda-contesto",
        "agenda-selezionata",
        "scadenza-visibile",
    }
    assert captured["control"] == ["scadenza-visibile"]
    assert "agenda-storica" not in captured["profiles"]
    assert "scadenza-storica" not in captured["profiles"]


def test_react_agenda_presidio_notifica_sentenza_allineato_a_scadenziario(tmp_path: Path):
    app = _app(tmp_path)
    from pct.ora_italiana import oggi_roma
    from web.services.react_agenda_bridge import build_react_agenda_payload

    # Il giorno dell'agenda è quello italiano: fra le 23 e la mezzanotte UTC date.today() è il giorno prima.
    due_day = oggi_roma()
    agenda = Agenda(db_path=app.config["AGENDA_DB"])
    fascicoli = GestioneFascicoli(
        db_path=app.config["FASCICOLI_DB"],
        documents_dir=app.config["FASCICOLI_DOCS"],
        archive_dir=app.config["FASCICOLI_ARCH"],
    )
    scadenziario = GestioneScadenziario(db_path=app.config["SCADENZIARIO_DB"])
    cliente = GestioneClienti(db_path=app.config["CLIENTI_DB"]).nuovo(
        TipoCliente.PERSONA_FISICA,
        nome="Maria",
        cognome="Romeo",
    )
    fascicolo = fascicoli.nuovo(
        "Romeo Maria c. MIM",
        TipoFascicolo.LAVORO,
        id_cliente=cliente.id,
        nome_cliente=cliente.nome_completo,
        numero_rg="1428",
        anno_rg=2026,
        tribunale="TRIBUNALE DI PALMI",
    )
    scadenza = scadenziario.nuova(
        "ROMEO MARIA - SENTENZA A VERBALE (art. 127 ter cpc) Comunicazione di cancelleria - RG 1428/2026",
        TipoTermine.NOTIFICA,
        due_day.isoformat(),
        id_fascicolo=fascicolo.id,
        descrizione="Sentenza già resa: la comunicazione di cancelleria non prova la notifica.",
        note=(
            "IUSENTRA_LEGAL_NOTIFICATION:legal-notification-presidio:presidio-romeo:da_preparare\n"
            "PEC_AUDIT:pec_romeo\n"
            "Fonte documentale: 9732730s.pdf.zip"
        ),
        source_event_type="legal_notification_presidio",
    )

    payload = build_react_agenda_payload(
        lambda: agenda,
        lambda: scadenziario,
        lambda: fascicoli,
        from_value=due_day.isoformat(),
        to_value=due_day.isoformat(),
    )
    event = next(item for item in payload["events"] if item["id"] == f"scadenza-{scadenza.id}")

    assert event["legalLabel"] == "Sentenza da valutare per la notifica"
    assert event["displayTitle"] == "Romeo Maria · RG 1428/2026"
    assert event["client"] == "Romeo Maria"
    assert event["matter"] == "RG 1428/2026"
    assert event["sourceKind"] == "pec"
    # Un riferimento storico privo di profilo SQL non deve produrre un link non verificato.
    assert event["sourceHref"] == ""
    assert event["sourceVerified"] is False
    assert "collegamento da verificare" in event["sourceLabel"]
    assert "/fascicoli/" not in event["sourceHref"]


def test_react_presidio_documento_pst_scarica_dalla_rotta_viewer_download() -> None:
    drawer = Path("frontend/src/features/notifiche-legali/components/PresidioDetailDrawer.tsx").read_text(encoding="utf-8")

    presentation = Path("frontend/src/features/notifiche-legali/presentation.ts").read_text(encoding="utf-8")
    assert "downloadHrefForPresidioDocument" in drawer
    assert "function downloadHrefForPresidioDocument" in presentation
    assert "viewerHref.includes('/documenti/') && viewerHref.includes('/visualizza')" in presentation
    assert "parsed.searchParams.set('download', '1')" in presentation
    assert "href={download} download" in drawer


def test_react_agenda_scadenza_sentenza_da_cancelleria_mostra_etichetta_specifica(tmp_path: Path):
    app = _app(tmp_path)
    from web.services.react_agenda_bridge import build_react_agenda_payload

    due_day = date(2026, 7, 15)
    agenda = Agenda(db_path=app.config["AGENDA_DB"])
    fascicoli = GestioneFascicoli(
        db_path=app.config["FASCICOLI_DB"],
        documents_dir=app.config["FASCICOLI_DOCS"],
        archive_dir=app.config["FASCICOLI_ARCH"],
    )
    scadenziario = GestioneScadenziario(db_path=app.config["SCADENZIARIO_DB"])
    cliente = GestioneClienti(db_path=app.config["CLIENTI_DB"]).nuovo(
        TipoCliente.PERSONA_FISICA,
        nome="Mariano",
        cognome="Monea",
    )
    fascicolo = fascicoli.nuovo(
        "Monea Mariano c. MIM",
        TipoFascicolo.LAVORO,
        id_cliente=cliente.id,
        nome_cliente=cliente.nome_completo,
        numero_rg="1394",
        anno_rg=2026,
        tribunale="TRIBUNALE DI PALMI",
    )
    scadenza = scadenziario.nuova(
        "Termine giuridico - Monea Mariano - RG 1394/2026",
        TipoTermine.ADEMPIMENTO,
        due_day.isoformat(),
        id_fascicolo=fascicolo.id,
        descrizione="Comunicazione di cancelleria relativa a sentenza a verbale.",
        note=(
            "PEC_AUDIT:pec_monea\n"
            "Fonte documentale: 24262990s.pdf.zip\n"
            "Evento: SENTENZA A VERBALE (art. 127-ter c.p.c.). "
            "Attività per l'avvocato: esaminare la sentenza e valutare la notifica."
        ),
        source_event_type="cancelleria_comunicazione",
    )

    payload = build_react_agenda_payload(
        lambda: agenda,
        lambda: scadenziario,
        lambda: fascicoli,
        from_value=due_day.isoformat(),
        to_value=due_day.isoformat(),
    )
    event = next(item for item in payload["events"] if item["id"] == f"scadenza-{scadenza.id}")

    assert event["legalLabel"] == "Sentenza da valutare per la notifica"
    assert event["displayTitle"] == "Monea Mariano · RG 1394/2026"
    assert event["client"] == "Monea Mariano"
    assert event["matter"] == "RG 1394/2026"
    assert "Termine giuridico" not in " ".join(
        str(event.get(key) or "") for key in ("legalLabel", "displayTitle", "originTitle", "notes")
    )


def test_react_agenda_ricevuta_accettazione_apre_pec_specifica_senza_cancelleria_generica(tmp_path: Path):
    app = _app(tmp_path)
    from tests.test_react_scadenziario_additions import _write_control_tower_receipt
    from web.services.react_agenda_bridge import build_react_agenda_payload

    pec_db = _write_control_tower_receipt(tmp_path / "email")
    agenda = Agenda(db_path=app.config["AGENDA_DB"])
    fascicoli = GestioneFascicoli(
        db_path=app.config["FASCICOLI_DB"],
        documents_dir=app.config["FASCICOLI_DOCS"],
        archive_dir=app.config["FASCICOLI_ARCH"],
    )
    scadenziario = GestioneScadenziario(db_path=app.config["SCADENZIARIO_DB"])
    scadenza = scadenziario.nuova(
        "Presidio ricevute PEC da completare",
        TipoTermine.ADEMPIMENTO,
        "2026-07-17",
        descrizione="Bozza da confermare generata da presidio PEC Control Tower.",
        note="Termine operativo non definitivo: conferma professionale obbligatoria.",
        source_event_type="ricevuta_accettazione_da_presidiare",
        source_event_at="2026-07-16T14:37:00+00:00",
    )

    payload = build_react_agenda_payload(
        lambda: agenda,
        lambda: scadenziario,
        lambda: fascicoli,
        from_value="2026-07-14",
        to_value="2026-07-19",
        pec_audit_db=str(pec_db),
        tenant_id="studio-test",
    )

    event = next(item for item in payload["events"] if item["id"] == f"scadenza-{scadenza.id}")
    assert event["legalLabel"] == "Ricevuta di accettazione PEC da presidiare"
    assert event["sourceHref"] == "/email/?audit_id=pec_f205aa7f34c13b363f94af81"
    assert event["sourceLabel"] == "PEC di accettazione"
    assert event["sourceKind"] == "pec"
    assert "Comunicazione di cancelleria" not in event["legalLabel"]
    assert "usp.vv@istruzione.it" in " ".join(event["detailLines"])
    assert "Contarese c. MIM" in " ".join(event["detailLines"])
    assert "ricevuta di consegna" in event["notes"]
    assert "collegare il cliente solo quando il match è certo" in event["notes"]
    assert "valutare/preparare notifica" not in event["notes"]


def test_react_agenda_collega_contesto_univoco_e_mostra_la_vera_attivita_legale(tmp_path: Path):
    app = _app(tmp_path)
    client = app.test_client()
    hearing_day = date(2026, 7, 9)
    due_day = date(2026, 7, 13)

    Agenda(db_path=app.config["AGENDA_DB"]).aggiungi(
        "Conferma udienza ex art. 171-bis c.p.c. - RG 274/2026",
        TipoAppuntamento.UDIENZA,
        datetime.combine(hearing_day, datetime.min.time()).replace(hour=9, minute=30).isoformat(timespec="minutes"),
        durata_minuti=60,
        cliente="LOPRETE DOMENICO",
        procedimento="RG 274/2026",
        tribunale="Tribunale di Palmi",
    )
    scadenziario = GestioneScadenziario(db_path=app.config["SCADENZIARIO_DB"])
    generic_hearing = scadenziario.nuova(
        "Udienza da portale",
        TipoTermine.UDIENZA,
        hearing_day.isoformat(),
        id_fascicolo="FASCICOLO-ORFANO",
        descrizione="Scadenza generata da sincronizzazione portale",
    )
    opposition = scadenziario.nuova(
        "Opposizione alla trattazione scritta ex art. 127-ter c.p.c.",
        TipoTermine.ADEMPIMENTO,
        due_day.isoformat(),
        descrizione=(
            "Ufficio: Tribunale di Palmi RG: 274/2026 "
            "Evento: POSTA CERTIFICATA: ESITO CONTROLLI AUTOMATICI DEPOSITO TELEMATICO"
        ),
        note="PEC_AUDIT:verifica-tecnica",
    )

    response = client.get(
        "/api/v1/ui/agenda",
        query_string={"from": hearing_day.isoformat(), "to": due_day.isoformat()},
        headers={"X-API-Key": "react-test-key"},
    )
    payload = response.get_json()
    opposition_event = next(item for item in payload["events"] if item["id"] == f"scadenza-{opposition.id}")
    visible = " ".join(
        str(opposition_event.get(key) or "")
        for key in ("displayTitle", "subtitle", "notes", "originTitle", "detailTitle")
    )
    visible = " ".join([visible, *opposition_event["detailLines"]])

    assert response.status_code == 200
    assert f"scadenza-{generic_hearing.id}" not in {item["id"] for item in payload["events"]}
    assert opposition_event["legalLabel"] == "Opposizione alla trattazione scritta"
    assert opposition_event["client"] == "LOPRETE DOMENICO"
    assert opposition_event["matter"] == "RG 274/2026"
    assert opposition_event["court"] == "Tribunale di Palmi"
    assert "LOPRETE DOMENICO" in opposition_event["displayTitle"]
    assert "RG 274/2026" in opposition_event["displayTitle"]
    for token in ("POSTA CERTIFICATA", "PEC_AUDIT", "ESITO CONTROLLI AUTOMATICI"):
        assert token.lower() not in visible.lower()


def test_react_agenda_bridge_traduce_pec_udienza_in_linguaggio_professionale(tmp_path: Path):
    app = _app(tmp_path)
    client = app.test_client()
    hearing_day = date(2026, 7, 9)

    legacy = Agenda(db_path=app.config["AGENDA_DB"]).aggiungi(
        "Presidio PEC - Udienza da PEC: POSTA CERTIFICATA: COMUNICAZIONE 274/2026/CC",
        TipoAppuntamento.UDIENZA,
        datetime.combine(hearing_day, datetime.min.time()).replace(hour=9).isoformat(timespec="minutes"),
        durata_minuti=30,
        tribunale="Tribunale di Palmi",
        note=(
            "Data processuale futura letta da corpo PEC: AZZARO FILIPPO "
            "Oggetto: CONFERMA UDIENZA EX ART. 171 BIS 3 c. CPC "
            "Descrizione: CONFERMATA UDIENZA EX ART. 171 BIS 3 c. CPC AL 09/07/2026 09:30 "
            "Note: Notificato alla PEC / in cancelleria."
        ),
    )
    appointment = Agenda(db_path=app.config["AGENDA_DB"]).aggiungi(
        "AZZARO FILIPPO - CONFERMA UDIENZA EX ART. 171 BIS 3 c. CPC - RG 274/2026",
        TipoAppuntamento.UDIENZA,
        datetime.combine(hearing_day, datetime.min.time()).replace(hour=9, minute=30).isoformat(timespec="minutes"),
        durata_minuti=30,
        cliente="AZZARO FILIPPO",
        procedimento="RG 274/2026",
        tribunale="Tribunale di Palmi",
        note=(
            "Cliente: AZZARO FILIPPO\n"
            "Parte/soggetto: Ricorrente principale: AZZARO FILIPPO\n"
            "Ufficio: Tribunale di Palmi\n"
            "Giudice: RUSCIO EMANUELA\n"
            "Evento: CONFERMA UDIENZA EX ART. 171 BIS 3 c. CPC\n"
            "Udienza: 09/07/2026 09:30\n"
            "notifica/comunicazione che può generare termini\n"
            "Attività per l'avvocato: verificare il provvedimento, preparare l'udienza e controllare eventuale collegamento remoto."
        ),
    )

    response = client.get(
        "/api/v1/ui/agenda",
        query_string={"from": hearing_day.isoformat(), "to": hearing_day.isoformat(), "selected_id": appointment.id},
        headers={"X-API-Key": "react-test-key"},
    )
    payload = response.get_json()
    event = next(item for item in payload["events"] if item["id"] == appointment.id)
    ids = {item["id"] for item in payload["events"]}
    visible = " ".join(
        str(event.get(key) or "")
        for key in ("displayTitle", "subtitle", "notes", "originTitle", "detailTitle", "timeLabel")
    )
    visible = " ".join([visible, *event["detailLines"]])

    assert response.status_code == 200
    assert legacy.id not in ids
    assert event["matter"] == "RG 274/2026"
    assert event["client"] == "AZZARO FILIPPO"
    assert event["displayTitle"] == "AZZARO FILIPPO · RG 274/2026"
    assert event["originTitle"] == "AZZARO FILIPPO - CONFERMA UDIENZA EX ART. 171 BIS 3 c. CPC - RG 274/2026"
    assert event["timeLabel"] == "09:30"
    assert event["start"].startswith("2026-07-09T09:30")
    assert any("Parte/soggetto: Ricorrente principale: AZZARO FILIPPO" in line for line in event["detailLines"])
    assert any("Giudice: RUSCIO EMANUELA" in line for line in event["detailLines"])
    assert any("Udienza: 09/07/2026 09:30" in line for line in event["detailLines"])
    assert any("Attività per l'avvocato" in line for line in event["detailLines"])
    assert "notifica/comunicazione" not in visible
    for token in ("POSTA CERTIFICATA", "Data processuale futura", "Presidio PEC", "PEC_AUDIT", "pipeline", "payload", "runtime", "backend", "frontend", "legacy", "json_api"):
        assert token.lower() not in visible.lower()


def test_react_agenda_bridge_presidio_documentale_lex_non_confonde_deposito_note_con_udienza(tmp_path: Path):
    app = _app(tmp_path)
    client = app.test_client()
    due_day = date(2026, 7, 9)

    appointment = Agenda(db_path=app.config["AGENDA_DB"]).aggiungi(
        "Deposito note scritte ex art. 127-ter c.p.c. - 09/07/2026 - RG 1754/2026",
        TipoAppuntamento.SCADENZA,
        datetime.combine(due_day, datetime.min.time()).replace(hour=9).isoformat(timespec="minutes"),
        durata_minuti=45,
        cliente="Mario Rossi Codex",
        procedimento="RG 1754/2026",
        tribunale="Tribunale di Palmi",
        note=(
            "PEC_AUDIT:docpresidio:FASC:DOC:termine:2026-07-09\n"
            "Presidio documentale Lex AI: verificare il provvedimento e predisporre l'attività processuale rilevata.\n"
            "Ufficio: Tribunale di Palmi\n"
            "Giudice: TOSONI CLAUDIA\n"
            "RG: 1754/2026\n"
            "Cliente: Mario Rossi Codex\n"
            "Parte/soggetto: INPS - Istituto Nazionale Previdenza Sociale\n"
            "Evento: Decreto fissazione udienza\n"
            "Attività per l'avvocato: Deposito note scritte ex art. 127-ter c.p.c.. "
            "Contesto letto: FISSA termine del 09/07/2026 per il deposito di note scritte. "
            "Fissa inoltre udienza da remoto del 21/07/2026 ore 09:30."
        ),
    )

    response = client.get(
        "/api/v1/ui/agenda",
        query_string={"from": due_day.isoformat(), "to": due_day.isoformat(), "selected_id": appointment.id},
        headers={"X-API-Key": "react-test-key"},
    )
    payload = response.get_json()
    event = next(item for item in payload["events"] if item["id"] == appointment.id)

    assert response.status_code == 200
    assert event["legalLabel"] == "Deposito note scritte"
    assert event["originTitle"].startswith("Deposito note scritte ex art. 127-ter c.p.c.")
    assert "Mario Rossi Codex" in event["displayTitle"]
    assert "RG 1754/2026" in event["displayTitle"]
    assert any("Parte/soggetto: INPS - Istituto Nazionale Previdenza Sociale" in line for line in event["detailLines"])
    assert "Fissazione udienza" not in event["legalLabel"]
    assert event["sourceHref"] == "/fascicoli/FASC/documenti/DOC/visualizza"
    assert event["sourceKind"] == "documento"
    # The reference in the notes is navigable, not proof of the document's contents.
    assert event["sourceLabel"] == "Documento del fascicolo · confrontare RG e orario con l’originale"
    assert event["sourceVerified"] is False


def test_react_agenda_presidio_documentale_generico_mostra_azione_non_titolo_grezzo(tmp_path: Path):
    app = _app(tmp_path)
    client = app.test_client()
    due_day = date(2026, 8, 31)

    appointment = Agenda(db_path=app.config["AGENDA_DB"]).aggiungi(
        "Attività processuale da presidiare - 31/08/2026 - RG 143/2026",
        TipoAppuntamento.SCADENZA,
        datetime.combine(due_day, datetime.min.time()).replace(hour=9).isoformat(timespec="minutes"),
        durata_minuti=45,
        cliente="Zagari Giovanna",
        procedimento="RG 143/2026",
        tribunale="TRIBUNALE DI REGGIO EMILIA",
        note=(
            "PEC_AUDIT:docpresidio:7950985A:5193379A:termine:2026-08-31\n"
            "Presidio documentale Lex AI: verificare il provvedimento e predisporre l'attività processuale rilevata.\n"
            "Ufficio: TRIBUNALE DI REGGIO EMILIA\n"
            "RG: 143/2026\n"
            "Cliente: Zagari Giovanna\n"
            "Parte/soggetto: Zagari Giovanna\n"
            "Fonte documentale: Provvedimento giudiziario.pdf"
        ),
    )

    response = client.get(
        "/api/v1/ui/agenda",
        query_string={"from": due_day.isoformat(), "to": due_day.isoformat(), "selected_id": appointment.id},
        headers={"X-API-Key": "react-test-key"},
    )
    event = next(item for item in response.get_json()["events"] if item["id"] == appointment.id)
    visible = " ".join(
        str(event.get(key) or "")
        for key in ("legalLabel", "displayTitle", "originTitle", "notes", "detailTitle")
    )
    visible = " ".join([visible, *event["detailLines"]])

    assert response.status_code == 200
    assert event["legalLabel"] == "Provvedimento giudiziario da esaminare"
    assert event["originTitle"] == "Provvedimento giudiziario da esaminare - RG 143/2026"
    assert event["displayTitle"] == "Zagari Giovanna · RG 143/2026"
    assert any("Attività per l'avvocato: leggere la fonte collegata" in line for line in event["detailLines"])
    assert "Attività processuale da presidiare" not in visible


def test_react_agenda_bridge_presidio_documentale_lex_mostra_link_udienza_da_remoto(tmp_path: Path):
    app = _app(tmp_path)
    client = app.test_client()
    hearing_day = date(2026, 7, 21)
    link = "https://teams.microsoft.com/l/meetup-join/19%3acodex-presidio-lex-palmi"
    long_context = "Contesto letto: " + ("estratto documentale " * 95) + "\n"

    appointment = Agenda(db_path=app.config["AGENDA_DB"]).aggiungi(
        "Fissazione udienza - 21/07/2026 - RG 1754/2026",
        TipoAppuntamento.UDIENZA,
        datetime.combine(hearing_day, datetime.min.time()).replace(hour=9, minute=30).isoformat(timespec="minutes"),
        durata_minuti=30,
        cliente="Mario Rossi Codex",
        procedimento="RG 1754/2026",
        tribunale="Tribunale di Palmi",
        luogo="Udienza da remoto",
        note=(
            "PEC_AUDIT:docpresidio:FASC:DOC:udienza:2026-07-21\n"
            "Presidio documentale Lex AI: verificare il provvedimento e predisporre l'attività processuale rilevata.\n"
            "Ufficio: Tribunale di Palmi\n"
            "Giudice: TOSONI CLAUDIA\n"
            "RG: 1754/2026\n"
            "Cliente: Mario Rossi Codex\n"
            "Parte/soggetto: INPS - Istituto Nazionale Previdenza Sociale\n"
            f"{long_context}"
            f"Link udienza audiovisiva: {link}\n"
            "Fonte link udienza: Decreto fissazione udienza 8960334s.pdf.zip\n"
            "Verifica link udienza: identico al testo estratto dall'allegato"
        ),
    )

    response = client.get(
        "/api/v1/ui/agenda",
        query_string={"from": hearing_day.isoformat(), "to": hearing_day.isoformat(), "selected_id": appointment.id},
        headers={"X-API-Key": "react-test-key"},
    )
    payload = response.get_json()
    event = next(item for item in payload["events"] if item["id"] == appointment.id)

    assert response.status_code == 200
    assert event["legalLabel"] == "Udienza"
    assert "Mario Rossi Codex" in event["displayTitle"]
    assert "RG 1754/2026" in event["displayTitle"]
    assert any(f"Link udienza audiovisiva: {link}" in line for line in event["detailLines"])
    assert any("Allegato udienza: Decreto fissazione udienza 8960334s.pdf.zip" in line for line in event["detailLines"])
    assert any("Link udienza verificato sull'allegato." in line for line in event["detailLines"])
    assert event["sourceHref"] == "/fascicoli/FASC/documenti/DOC/visualizza"
    # Matching an extracted videoconference link does not verify the hearing itself.
    assert event["sourceKind"] == "documento"
    assert event["sourceLabel"] == "Documento del fascicolo · confrontare RG e orario con l’originale"
    assert event["sourceVerified"] is False


def test_react_agenda_bridge_presidio_documentale_lex_link_storico_da_controllare(tmp_path: Path):
    app = _app(tmp_path)
    client = app.test_client()
    hearing_day = date(2026, 7, 21)
    link = "https://teams.microsoft.com/l/meetup-join/19%3acodex-presidio-lex-palmi"

    appointment = Agenda(db_path=app.config["AGENDA_DB"]).aggiungi(
        "Fissazione udienza - 21/07/2026 - RG 1754/2026",
        TipoAppuntamento.UDIENZA,
        datetime.combine(hearing_day, datetime.min.time()).replace(hour=9, minute=30).isoformat(timespec="minutes"),
        cliente="Mario Rossi Codex",
        procedimento="RG 1754/2026",
        tribunale="Tribunale di Palmi",
        luogo="Udienza da remoto",
        note=(
            "PEC_AUDIT:docpresidio:FASC:DOC:udienza:2026-07-21\n"
            "Cliente: Mario Rossi Codex\n"
            "Parte/soggetto: INPS - Istituto Nazionale Previdenza Sociale\n"
            f"Link udienza audiovisiva: {link}\n"
            "Fonte link udienza: Decreto fissazione udienza 8960334s.pdf.zip"
        ),
    )

    response = client.get(
        "/api/v1/ui/agenda",
        query_string={"from": hearing_day.isoformat(), "to": hearing_day.isoformat(), "selected_id": appointment.id},
        headers={"X-API-Key": "react-test-key"},
    )
    event = next(item for item in response.get_json()["events"] if item["id"] == appointment.id)

    assert response.status_code == 200
    assert any("Link udienza audiovisiva: https://teams.microsoft.com" in line for line in event["detailLines"])
    assert any(
        "Allegato udienza: Decreto fissazione udienza 8960334s.pdf.zip - link da controllare sull'allegato" in line
        for line in event["detailLines"]
    )


def test_react_dashboard_legge_repository_operativi(tmp_path: Path, monkeypatch):
    from web.services.react_dashboard_time import oggi_rome

    app = _app(tmp_path)
    client = app.test_client()
    #  La Panoramica ragiona sul giorno italiano, non su quello del server:
    #  con ``date.today()`` il test falliva ogni notte fra mezzanotte e le due
    #  ora italiana, quando il server in UTC e' ancora al giorno prima.
    today = oggi_rome()

    from pct.storage import StudioDB
    studio_db = StudioDB.get(str(tmp_path / "studio.db"))
    cliente_repo = GestioneClienti(db_path=app.config["CLIENTI_DB"], studio_db=studio_db)
    cliente = cliente_repo.nuovo(TipoCliente.PERSONA_FISICA, nome="Mario", cognome="Rossi")

    fascicoli = GestioneFascicoli(
        db_path=app.config["FASCICOLI_DB"],
        documents_dir=app.config["FASCICOLI_DOCS"],
        archive_dir=app.config["FASCICOLI_ARCH"],
        studio_db=studio_db,
    )
    fascicolo = fascicoli.nuovo(
        "Recupero crediti",
        TipoFascicolo.CIVILE,
        id_cliente=cliente.id,
        nome_cliente=cliente.nome_completo,
        tribunale="Tribunale di Milano",
        numero_rg="123",
        anno_rg=today.year,
    )

    scadenziario = GestioneScadenziario(db_path=app.config["SCADENZIARIO_DB"], studio_db=studio_db)
    scadenza = scadenziario.nuova(
        "Deposito memoria",
        TipoTermine.DEPOSITO_MEMORIA,
        today.isoformat(),
        id_fascicolo=fascicolo.id,
    )
    scadenziario.aggiorna(scadenza.id, priorita=PrioritaTermine.ALTA)

    Agenda(db_path=app.config["AGENDA_DB"], studio_db=studio_db).aggiungi(
        "Udienza civile",
        TipoAppuntamento.UDIENZA,
        datetime.combine(today, datetime.min.time()).replace(hour=10).isoformat(timespec="minutes"),
        luogo="Aula 1",
        cliente=cliente.nome_completo,
        procedimento=f"RG 123/{today.year}",
        tribunale="Tribunale di Milano",
    )

    sql_mailbox(app.config["EMAIL_CASELLA_DB"]).aggiungi(
        EmailRicevuta(
            id="pec-test",
            cartella=CartellaEmail.INBOX,
            stato=StatoEmail.NON_LETTA,
            mittente="cancelleria@pec.giustizia.it",
            mittente_nome="Tribunale di Milano",
            oggetto="Esito deposito telematico",
            data=datetime.now().isoformat(timespec="seconds"),
            stato_pct="ACCETTATO_PEC",
        )
    )

    messaggi = GestioneMessaggi(ConfigMessaggistica(), db_path=app.config["MESSAGGI_DB"])
    msg = Messaggio(
        id="sms-test",
        canale=CanaleMsggio.SMS,
        stato=StatoMessaggio.IN_CODA,
        nome_destinatario=cliente.nome_completo,
        telefono_destinatario="+3900000000",
        corpo="Promemoria udienza",
        creato_il=datetime.now().isoformat(timespec="seconds"),
    )
    messaggi._messaggi[msg.id] = msg
    messaggi._salva()

    preventivi = GestionePreventivi(app.config["PREVENTIVI_DB"], studio_db=StudioDB.get(str(tmp_path / "studio.db")))
    preventivo = preventivi.crea_preventivo(
        id_cliente=cliente.id,
        oggetto="Recupero crediti",
        voci=[VocePreventivo("Compenso", 1000.0)],
        data_scadenza=(today + timedelta(days=2)).isoformat(),
    )
    preventivi.cambia_stato_preventivo(preventivo.id, StatoPreventivo.ACCETTATO)

    # Terminare la semina core prima del bootstrap SQL e scrivere la posta
    # nel catalogo primario, senza dipendere dall'import del mirror email.
    _email_repository(app).aggiungi(
        EmailRicevuta(
            id="pec-test",
            cartella=CartellaEmail.INBOX,
            stato=StatoEmail.NON_LETTA,
            mittente="cancelleria@pec.giustizia.it",
            mittente_nome="Tribunale di Milano",
            oggetto="Esito deposito telematico",
            data=datetime.now().isoformat(timespec="seconds"),
            stato_pct="ACCETTATO_PEC",
        )
    )

    # La Panoramica legge l'indice dei fascicoli salvato in sfondo (workspace_intelligente.save_snapshot),
    # non ricarica i fascicoli nella richiesta: il test prepara lo stesso indice dai repository reali.
    import web.blueprints.api_v1_react as api_react
    from pct.workspace_intelligente import _local_now as _adesso
    campi = ("id", "numero", "titolo", "nome_cliente", "id_cliente", "numero_rg", "anno_rg", "rg_completo", "stato",
             "tipo", "oggetto", "tribunale", "controparte", "area_pratica", "codice_oggetto_pst",
             "data_prossima_udienza", "has_conflicts")
    indice = []
    for voce in fascicoli.tutti(archiviati=False):
        riga = {nome: getattr(voce, nome, "") for nome in campi}
        riga["stato"] = getattr(riga["stato"], "value", riga["stato"])
        riga["tipo"] = getattr(riga["tipo"], "value", riga["tipo"])
        indice.append(riga)
    monkeypatch.setattr(api_react, "_workspace_snapshot", lambda: {"generated_at": _adesso().isoformat(), "overview": {}, "case_index": indice})
    response = client.get("/api/v1/ui/dashboard", headers={"X-API-Key": "react-test-key"})
    payload = response.get_json()

    assert response.status_code == 200
    assert payload["source"] == "repository_reali"
    assert payload["stats"]["todayAppointments"] == 1
    assert payload["stats"]["pecUnread"] == 1
    assert payload["stats"]["clientMessages"] == 1
    assert payload["stats"]["missingAssignments"] == 1
    assert payload["pec"][0]["title"] == "Tribunale di Milano"
    assert payload["client_messages"][0]["title"] == "Rossi Mario"
    assert payload["agenda"][0]["title"] == "Udienza civile"
    assert payload["missing_engagements"][0]["title"] == "Rossi Mario"
    assert payload["high_priority_matters"][0]["title"].startswith(f"RG 123/{today.year}")
def test_react_fascicoli_page_collegata_nav_api_e_lex():
    app_source = Path("frontend/src/App.tsx").read_text(encoding="utf-8")
    page_source = Path("frontend/src/components/FascicoliPage.tsx").read_text(encoding="utf-8")
    data_source = Path("frontend/src/fascicoliData.ts").read_text(encoding="utf-8")
    css = Path("frontend/src/components/FascicoliPage.css").read_text(encoding="utf-8")
    floating_lex = Path("frontend/src/components/FloatingLex.tsx").read_text(encoding="utf-8")

    assert "/fascicoli" in app_source
    assert "isFascicoliPage?<FascicoliPage" in app_source
    assert 'href="/fascicoli"><BriefcaseBusiness size={18}/><span>Fascicoli</span>' in app_source
    assert "getFascicoliPage" in data_source
    assert "/api/v1/ui/fascicoli" in data_source
    assert "FascicoliPage" in page_source
    assert "rawPath.startsWith('/app-v2/fascicoli')" in page_source
    assert "FloatingLex" in page_source
    assert "context=\"fascicoli\"" in page_source
    assert ("/lex" + "?context=fascicolo") not in page_source
    assert ("/lex" + "?context=fascicoli") not in page_source
    assert "IUSENTRA_LEX_CONTEXT" in floating_lex
    assert "iusentra:lex-context" in floating_lex
    assert "return null" in floating_lex
    assert ".iu-fascicoli-page" in css
    assert "@media(max-width:760px)" in css


def test_react_fascicoli_mobile_mostra_lista_senza_spingere_le_card_fuori_viewport():
    css = Path("frontend/src/components/FascicoliPage.css").read_text(encoding="utf-8")

    mobile_block = css[
        css.index("@media(max-width:760px){"):
        css.index(".iu-fas-hero--archive", css.index("@media(max-width:760px){"))
    ]
    card_breakpoint_block = css[
        css.index("@media(max-width:1100px){"):
        css.index("@media(max-width:760px){", css.index("@media(max-width:1100px){"))
    ]
    route_body = ".iusentra-route-preset--active .iu-fascicoli-page .iusentra-page-shell__body.iusentra-route-sequence>"

    assert ".iu-fas-hero p{display:none}" in mobile_block
    assert ".iu-fas-hero__actions{width:100%;display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px}" in mobile_block
    assert f"{route_body}.iu-fas-hero{{order:1!important}}" in card_breakpoint_block
    assert f"{route_body}.iu-fas-stats{{order:2!important}}" in card_breakpoint_block
    assert f"{route_body}.iu-fas-layout{{order:3!important}}" in card_breakpoint_block
    assert f"{route_body}.iu-fas-deadline-alert{{order:4!important}}" in card_breakpoint_block
    # V27 (31/10/2026): le prime 3 scadenze per intero, senza scorrimento interno tagliato sotto il pulsante.
    assert ".iu-fas-deadline-alert>div>div{display:grid;gap:6px}" in card_breakpoint_block
    assert ".iu-fas-deadline-alert>div>div>a:nth-child(n+4){display:none}" in card_breakpoint_block
    assert f"{route_body}.iu-fas-hero{{order:1!important;display:grid!important;grid-template-columns:1fr!important}}" in mobile_block
    assert ".iusentra-preset-active .iu-fascicoli-page .iu-fas-stats" in mobile_block
    # Su mobile gli indicatori stanno su due colonne, non su una striscia che
    # scorre in orizzontale: le card restano dentro il viewport e si leggono
    # tutte senza trascinare.
    assert "display:grid;grid-template-columns:repeat(2,minmax(0,1fr))" in mobile_block
    assert "overflow:visible" in mobile_block
    assert "scroll-snap-type:none" in mobile_block
    assert f"{route_body}.iu-fas-stats{{order:2!important}}" in mobile_block
    assert f"{route_body}.iu-fas-layout{{order:3!important}}" in mobile_block
    assert f"{route_body}.iu-fas-deadline-alert{{order:4!important}}" in mobile_block
    # V27 (31/10/2026): le prime 3 scadenze per intero, senza scorrimento interno tagliato sotto il pulsante.
    assert ".iu-fas-deadline-alert>div>div{display:grid;gap:6px}" in mobile_block
    assert ".iu-fas-deadline-alert>div>div>a:nth-child(n+4){display:none}" in mobile_block
    assert ".iusentra-preset-active .iu-fascicoli-page .iu-fas-stat" in mobile_block
    # Nella griglia a due colonne la card non ha piu' una larghezza fissa da
    # striscia: prende la sua colonna e non scende sotto l'altezza leggibile.
    assert "min-width:0;min-height:66px;" in mobile_block
    assert "scroll-snap-align:none" in mobile_block
    assert ".iu-fas-mobile-list{display:grid;gap:10px;padding:10px}" in css
    assert ".iu-fas-table-wrap{display:none}" in css


def test_react_fascicoli_usa_preset_grafico_globale():
    app_source = Path("frontend/src/App.tsx").read_text(encoding="utf-8")
    main_source = Path("frontend/src/main.tsx").read_text(encoding="utf-8")
    page_source = Path("frontend/src/components/FascicoliPage.tsx").read_text(encoding="utf-8")
    css = Path("frontend/src/components/FascicoliPage.css").read_text(encoding="utf-8")
    preset = Path("frontend/src/components/iusentra/IusentraPreset.tsx").read_text(encoding="utf-8")
    design_css = Path("frontend/src/styles/iusentra-design-system.css").read_text(encoding="utf-8")
    docs = Path("docs/UI_PRESET_IUSENTRA.md").read_text(encoding="utf-8")
    section_header = Path("frontend/src/components/iusentra/IusSectionHeader.tsx").read_text(encoding="utf-8")
    visual_audit = Path("scripts/react-migration/visual-load-audit.mjs").read_text(encoding="utf-8")

    for token in (
        "IusentraPageShell",
        "IusentraMainArea",
        "IusentraMainSurface",
        "IusentraSupportRail",
        "IusentraPanelCard",
        "IusentraDataSurface",
        "IusentraFiltersBar",
        "IusentraContextFilters",
        "IusentraPaginationBar",
        "IusentraActionCard",
        "IusentraEmptyState",
        "IusentraRoutePresetFrame",
    ):
        assert token in preset
        assert token in docs

    assert "ResizeObserver" in preset
    assert "PRESET_ROUTE_LAYOUT_SELECTORS" in preset
    assert "IUSENTRA_PAGE_SEQUENCE" in preset
    assert "IUSENTRA_PAGE_SEQUENCE_VERSION" in preset
    assert "IUSENTRA_SEQUENCE_ROOT_SELECTORS" in preset
    assert "IUSENTRA_ROUTE_PRESET_RUNTIME_CSS" in preset
    assert "data-iusentra-runtime-preset" in preset
    assert "'main[class*=\"-page\"]'" in preset
    assert "'.iusentra-main-area'" in preset
    assert "classifySequenceSlot" in preset
    assert "applyRouteSequencePreset" in preset
    assert "iusentraSequenceManaged" in preset
    assert "applySequencePart" in preset
    assert "classifySequenceSlot(child) ?? 'main-content'" in preset
    assert "/(?:tabs|tablist|switcher)$/" in preset
    assert "/(?:note|summary)$/" in preset
    assert "applyRouteSequencePreset(root)" in preset
    for sequence_slot, sequence_label in (
        ("page-header", "Header pagina"),
        ("operational-subtitle", "Sottotitolo operativo"),
        ("primary-actions", "Azioni principali"),
        ("filters", "Filtri"),
        ("context-filters", "Contesto filtri / riepilogo"),
        ("main-content", "Contenuto principale"),
        ("pagination-footer", "Paginazione / footer"),
        ("support-sidebar", "Sidebar di supporto"),
    ):
        assert f"'{sequence_slot}'" in preset
        assert f'data-iusentra-sequence-slot="{sequence_slot}"' in design_css
        assert sequence_label in docs
    assert "'data-iusentra-sequence-slot': 'page-header'" in section_header
    assert "'data-iusentra-sequence-part': 'page-header'" in section_header
    assert "'data-iusentra-sequence-slot': 'operational-subtitle'" in section_header
    assert "'data-iusentra-sequence-part': 'operational-subtitle'" in section_header
    assert "'data-iusentra-sequence-slot': 'primary-actions'" in section_header
    assert "'data-iusentra-sequence-part': 'primary-actions'" in section_header
    assert "{...headerSequenceProps}" in section_header
    assert "{...descriptionSequenceProps}" in section_header
    assert "{...actionsSequenceProps}" in section_header
    for route_layout in (
        ".iu-ag-layout",
        ".iu-cli-layout",
        ".iu-sogg-layout",
        ".iu-mail-layout",
        ".iu-msg-layout",
        ".iu-scad-layout",
        ".iu-sm-layout",
        ".iu-tel-surface-grid",
        ".iu-tel-tribunali-workspace",
        ".iu-template-compiler-layout",
        ".iu-pwiz-layout",
        ".iu-db-layout",
    ):
        assert route_layout in preset
    assert "--iusentra-support-rail-min-height" in preset
    assert "--iusentra-route-rail-height" in preset
    assert "--iusentra-support-rail-width: 420px" in design_css
    assert "grid-template-columns: minmax(0, 1fr) minmax(380px, var(--iusentra-support-rail-width))" in design_css
    assert "max-height: none;" in design_css
    assert "overflow: visible;" in design_css
    assert ".iusentra-route-preset--active .iusentra-route-grid" in design_css
    assert ".iusentra-route-preset--active .iu-content.iusentra-route-sequence" in design_css
    assert ".iusentra-route-grid > .iusentra-route-rail" in design_css
    assert ".iusentra-route-preset--active .iusentra-route-sequence > :not([data-iusentra-sequence-slot])" in design_css
    assert 'section[class*="-hero"][data-iusentra-sequence-slot="page-header"]' in design_css
    assert "sequenza_header_non_primo" in visual_audit
    assert "builder_preset_attivo" in visual_audit
    assert "dettaglio_fascicolo_preset_attivo" in visual_audit
    assert "support_rail_card_troppo_stretta" in visual_audit
    assert "agenda_settimana_incompleta" in visual_audit
    assert "agenda_supporto_non_verticale" in visual_audit
    assert "email_preview_troppo_stretta" in visual_audit
    assert "header_preset_scuro" in visual_audit
    assert "['Documenti', '/documenti']" in visual_audit
    assert "['Tribunali / PEC', '/tribunali']" in visual_audit
    assert "['Sito Studio Builder', '/sito-studio/builder']" in visual_audit
    assert "['Dettaglio Fascicolo DC5BF1DB', '/fascicoli/DC5BF1DB']" in visual_audit
    assert "name: 'tablet', width: 1024" in visual_audit
    for order in ("order: 10", "order: 20", "order: 30", "order: 40", "order: 50", "order: 60", "order: 70", "order: 80"):
        assert order in design_css
    assert "margin-top: auto" in design_css
    assert "const isFascicoloDetailViewPage = /^\\/fascicoli\\/(?!nuovo$|archivio$|importa$)[^/]+$/.test(routeKey)" in app_source
    assert "const isPresetExcludedPage = isSitoStudioBuilderPage || isFascicoloDetailViewPage" in app_source
    assert "isPresetExcludedPage?'excluded':'active'" in app_source
    assert "IusentraRoutePresetFrame routeKey={routeKey} enabled={!isPresetExcludedPage}" in app_source
    assert "import './index.css'\nimport './styles/iusentra-design-system.css'" in main_source
    assert "iusentra-preset-active" in app_source
    assert "iusentra-preset-excluded" in app_source

    for token in (
        "IusentraPageShell",
        "IusentraMainArea",
        "IusentraMainSurface",
        "IusentraSupportRail",
        "IusentraDataSurface",
        "IusentraFiltersBar",
        "IusentraContextFilters",
    ):
        assert token in page_source
    assert "footer={paginationControls}" in page_source
    assert "className=\"iu-fas-page-size\"" in page_source
    assert "iu-fas-context-summary" in page_source
    assert ".iu-fas-layout.iusentra-main-area" in css
    assert ".iu-fas-insights.iusentra-support-rail" in css
    assert ".iu-fas-table-card.iusentra-data-surface" in css
    assert ".iu-fas-advanced.is-compact" in css
    assert "grid-template-columns:minmax(0,1fr) minmax(340px,360px)" in css


def test_react_fascicoli_bridge_usa_repository_reali(tmp_path: Path):
    app = _app(tmp_path)
    client = app.test_client()
    today = date.today()

    cliente = GestioneClienti(db_path=app.config["CLIENTI_DB"]).nuovo(
        TipoCliente.PERSONA_FISICA,
        nome="Marco",
        cognome="Moscato",
    )
    fascicoli = GestioneFascicoli(
        db_path=app.config["FASCICOLI_DB"],
        documents_dir=app.config["FASCICOLI_DOCS"],
        archive_dir=app.config["FASCICOLI_ARCH"],
    )
    fascicolo = fascicoli.nuovo(
        "Appello civile",
        TipoFascicolo.CIVILE,
        id_cliente=cliente.id,
        nome_cliente=cliente.nome_completo,
        controparte="Zurich Ass.ni",
        tribunale="Corte d'Appello di Milano",
        numero_rg="001",
        anno_rg=today.year,
    )
    fascicolo = fascicoli.aggiorna(
        fascicolo.id,
        source="PST",
        source_external_id=f"0580010:001:{today.year}:RG",
        sync_status="SINCRONIZZATO",
        source_snapshot={
            "portale": "PST",
            "external_id": f"0580010:001:{today.year}:RG",
            "numero": "001",
            "anno": today.year,
            "ufficio_nome": "Corte d'Appello di Milano",
            "ufficio_codice": "0580010",
            "procedimento": "Contenzioso civile",
            "stato": "Pendente",
            "oggetto": "Appello civile",
            "parti": ["Moscato Marco"],
            "controparti": ["Zurich Ass.ni"],
            "counts": {"parti": 2, "documenti": 3, "depositi": 1, "eventi": 2},
        },
    )
    soggetti = GestioneSoggetti(app.config["SOGGETTI_DB"], app.config["SOGGETTI_PARTI_DB"])
    controparte = soggetti.crea(
        TipoSoggetto.PERSONA_GIURIDICA,
        ragione_sociale="Zurich Ass.ni",
        partita_iva="12345678901",
    )
    soggetti.aggiungi_parte(fascicolo.id, controparte.id, RuoloSoggetto.CONTROPARTE)
    GestioneScadenziario(db_path=app.config["SCADENZIARIO_DB"]).nuova(
        "Deposito comparsa conclusionale",
        TipoTermine.DEPOSITO_MEMORIA,
        (today + timedelta(days=10)).isoformat(),
        id_fascicolo=fascicolo.id,
    )

    response = client.get("/api/v1/ui/fascicoli", headers={"X-API-Key": "react-test-key"})
    payload = response.get_json()

    assert response.status_code == 200
    assert payload["source"] == "repository_reali"
    assert payload["contracts"]["mock_fallback"] is False
    assert payload["contracts"]["read_only"] is True
    assert payload["summary"]["total"] >= 1
    assert payload["items"][0]["title"] == "Appello civile"
    assert payload["items"][0]["type"] == "civile"
    assert payload["items"][0]["client"] == "Moscato Marco"
    assert payload["items"][0]["nextDeadline"] != "n.d."
    assert payload["items"][0]["href"] == f"/fascicoli/{fascicolo.id}"
    assert payload["items"][0]["editHref"] == f"/fascicoli/{fascicolo.id}/modifica"
    assert not payload["items"][0]["href"].startswith("/app-v2/")


def test_react_fascicoli_lista_mostra_data_sentenza_senza_scadenza_aperta(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)
    client = app.test_client()
    fascicoli = GestioneFascicoli(
        db_path=app.config["FASCICOLI_DB"],
        documents_dir=app.config["FASCICOLI_DOCS"],
        archive_dir=app.config["FASCICOLI_ARCH"],
    )
    fascicolo = fascicoli.nuovo(
        "Dalla Valle nuovo ricorso c. MIM",
        TipoFascicolo.CIVILE,
        nome_cliente="Dalla Valle Stefania",
        tribunale="Tribunale di Vicenza",
        numero_rg="1548",
        anno_rg=2023,
        oggetto="222050 - Retribuzione",
    )
    fascicoli.aggiorna(
        fascicolo.id,
        stato=StatoFascicolo.DEFINITO,
        data_prossima_udienza="2024-05-07",
        data_chiusura="2024-05-07",
    )

    response = client.get("/api/v1/ui/fascicoli?page_size=20", headers={"X-API-Key": "react-test-key"})
    payload = response.get_json()
    item = next(row for row in payload["items"] if row["id"] == fascicolo.id)

    assert response.status_code == 200
    assert item["status"] == "da_archiviare"
    assert item["nextDeadlineIso"] == "2024-05-07"
    assert item["nextDeadline"] == "07/05/2024"
    assert payload["summary"]["deadlines7"] == 0


def test_react_fascicoli_prossima_scadenza_da_rg_univoco_presidiato(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)
    client = app.test_client()
    today = date.today()
    fascicoli = GestioneFascicoli(
        db_path=app.config["FASCICOLI_DB"],
        documents_dir=app.config["FASCICOLI_DOCS"],
        archive_dir=app.config["FASCICOLI_ARCH"],
    )
    fascicolo = fascicoli.nuovo(
        "Vinci Rosa Maria c. MIM",
        TipoFascicolo.CIVILE,
        nome_cliente="Vinci Rosa Maria",
        tribunale="Tribunale di Milano",
        numero_rg="1754",
        anno_rg=2026,
        oggetto="222050 - Retribuzione",
    )
    due = today + timedelta(days=19)
    GestioneScadenziario(db_path=app.config["SCADENZIARIO_DB"]).nuova(
        "Deposito note scritte ex art. 127 ter c.p.c.",
        TipoTermine.UDIENZA,
        due.isoformat(),
        id_fascicolo="RG 1754/2026",
        descrizione=(
            "Profilo processuale. Cliente: VINCI ROSA MARIA. Parte/soggetto: "
            "Ricorr. principale VINCI ROSA MARIA. Ufficio: Tribunale di Milano. "
            "Evento: decreto fissazione udienza da PDF del fascicolo."
        ),
    )

    response = client.get("/api/v1/ui/fascicoli?page_size=20", headers={"X-API-Key": "react-test-key"})
    payload = response.get_json()
    item = next(row for row in payload["items"] if row["id"] == fascicolo.id)

    assert response.status_code == 200
    assert item["nextDeadlineIso"] == due.isoformat()
    assert item["nextDeadline"] != "n.d."


def test_react_fascicoli_lista_popola_economia_e_scadenza_da_documenti(monkeypatch, tmp_path: Path):

    app = _app(tmp_path)
    _crea_operatore(app)
    client = app.test_client()
    fascicoli = _fascicoli_repository(app)
    fascicolo = fascicoli.nuovo(
        "Spagnolo Sara c. MIM",
        TipoFascicolo.CIVILE,
        nome_cliente="Spagnolo Sara",
        tribunale="Tribunale di Torino",
        numero_rg="3950",
        anno_rg=2026,
        oggetto="Retribuzione",
    )
    ricevuta = fascicoli.aggiungi_documento(
        fascicolo.id,
        "ricevuta_pagopa_contributo_unificato.pdf",
        TipoDocumento.DEPOSITO_PCT,
        b"%PDF-1.4\nricevuta\n%%EOF",
        note="Ricevuta contributo unificato",
    )
    decreto = fascicoli.aggiungi_documento(
        fascicolo.id,
        "Decreto fissazione udienza.PDF",
        TipoDocumento.DECRETO,
        b"%PDF-1.4\ndecreto\n%%EOF",
        note="Decreto fissazione udienza",
    )
    # La ricevuta e il decreto li hanno gia' letti e collaudati i due motori:
    # la lista consulta l'archivio, senza riaprire i PDF a ogni richiesta.
    from pct.registro_letture import Fatto

    _semina_archivio(app, fascicolo.id, ricevuta, [_fatto_importo(
        "contributo_unificato", 21.5,
        etichetta="Contributo unificato versato con pagoPA",
        norma="D.P.R. 115/2002 art. 13", stato="pagato", fascicolo=fascicolo, data="17/03/2026",
    )])
    _semina_archivio(app, fascicolo.id, decreto, [Fatto(
        categoria="data", campo="udienza", valore="2027-01-13", valore_letto="13/01/2027",
        etichetta="Udienza del 13/01/2027", verifica="verificata", confidenza=1.0,
        contesto="Decreto di fissazione dell'udienza",
    )])

    response = client.get("/api/v1/ui/fascicoli?page_size=20&view=economica", headers={"X-API-Key": "react-test-key"})
    payload = response.get_json()
    item = next(row for row in payload["items"] if row["id"] == fascicolo.id)
    contributo = item["paymentSummary"]["items"]["contributo_unificato"]

    assert response.status_code == 200
    assert item["nextDeadlineIso"] == "2027-01-13"
    assert item["nextDeadline"] == "13/01/2027"
    assert contributo["status"] == "pagato"
    assert contributo["importo"] == 21.5
    assert contributo["importoLabel"] == "€ 21,50"
    assert contributo["documentoFonte"] == "ricevuta_pagopa_contributo_unificato.pdf"


def test_react_fascicoli_economia_riconosce_cu_esente_da_autocertificazione_generica(monkeypatch, tmp_path: Path):

    app = _app(tmp_path)
    _crea_operatore(app)
    client = app.test_client()
    fascicoli = _fascicoli_repository(app)
    fascicolo = fascicoli.nuovo(
        "Tescione II c. MIM",
        TipoFascicolo.CIVILE,
        nome_cliente="Tescione Ada Giulia",
        tribunale="Tribunale di Torino",
        numero_rg="1477",
        anno_rg=2026,
        oggetto="222050 - Retribuzione",
    )
    documento = fascicoli.aggiungi_documento(
        fascicolo.id,
        "documento_001.pdf",
        TipoDocumento.ALLEGATO,
        b"%PDF-1.4\nautocertificazione\n%%EOF",
        note="Documento importato dal fascicolo",
    )
    fascicoli.aggiorna(
        fascicolo.id,
        pagamenti={"contributo_unificato": {"status": "da_registrare", "importo": 0, "updated_at": "2026-07-05"}},
    )
    # Il presidio economico non apre piu' i PDF dentro la richiesta: consulta
    # l'archivio, che la lettura automatica alimenta in sfondo.
    from pct.registro_letture import Fatto

    _semina_archivio(app, fascicolo.id, documento, [Fatto(
        categoria="evento", campo="esenzione_cu_dichiarata", valore="esenzione_contributo_unificato",
        valore_letto="ESENZIONE DAL CONTRIBUTO UNIFICATO", verifica="verificata", confidenza=1.0,
        etichetta="Dichiarazione di esenzione dal contributo unificato",
        contesto="art. 9 comma 1 bis e art. 76 D.P.R. 115/2002",
    )])

    response = client.get("/api/v1/ui/fascicoli?page_size=20&view=economica", headers={"X-API-Key": "react-test-key"})
    payload = response.get_json()
    item = next(row for row in payload["items"] if row["id"] == fascicolo.id)
    contributo = item["paymentSummary"]["items"]["contributo_unificato"]

    assert response.status_code == 200
    # Una dichiarazione riconosciuta non prova ancora tutti i requisiti.
    assert contributo["status"] == "da_registrare"
    assert contributo["richiedeConferma"] is True
    assert contributo["verificheMancanti"], "la fonte sintetica non dimostra la riferibilità dell'autocertificazione"
    assert not any("Data del pagamento" in v for v in contributo["verificheMancanti"]), "l'esenzione non è una ricevuta"
    assert contributo["fontiVerifica"]
    assert contributo["previsto"] is True
    assert contributo["importo"] is None
    assert contributo["natura"] == "contributo_da_fonti_verificate"
    assert contributo["documentoFonte"] == "documento_001.pdf"
    assert "esenzione" in contributo["note"].casefold()


def test_react_fascicoli_economia_sostituisce_zero_storico_con_pagopa_generico(monkeypatch, tmp_path: Path):

    app = _app(tmp_path)
    _crea_operatore(app)
    client = app.test_client()
    fascicoli = _fascicoli_repository(app)
    fascicolo = fascicoli.nuovo(
        "Romeo Maria c. MIM",
        TipoFascicolo.CIVILE,
        nome_cliente="Romeo Maria",
        tribunale="Tribunale di Torino",
        numero_rg="1428",
        anno_rg=2026,
        oggetto="222050 - Retribuzione",
    )
    documento = fascicoli.aggiungi_documento(
        fascicolo.id,
        "allegato_portale.pdf",
        TipoDocumento.ALLEGATO,
        b"%PDF-1.4\npagopa\n%%EOF",
        note="Documento importato dal fascicolo",
    )
    fascicoli.aggiorna(
        fascicolo.id,
        pagamenti={"contributo_unificato": {"status": "da_registrare", "importo": 0, "updated_at": "2026-07-05"}},
    )
    # La ricevuta pagoPA e' gia' stata letta e collaudata dai due motori: il
    # presidio la trova nell'archivio, non riaprendo il PDF a ogni richiesta.
    _semina_archivio(app, fascicolo.id, documento, [_fatto_importo(
        "contributo_unificato", 21.5,
        etichetta="Contributo unificato versato con pagoPA",
        norma="D.P.R. 115/2002 art. 13",
        stato="pagato", fascicolo=fascicolo, data="17/03/2026",
    )])

    response = client.get("/api/v1/ui/fascicoli?page_size=20&view=economica", headers={"X-API-Key": "react-test-key"})
    payload = response.get_json()
    item = next(row for row in payload["items"] if row["id"] == fascicolo.id)
    contributo = item["paymentSummary"]["items"]["contributo_unificato"]

    assert response.status_code == 200
    assert contributo["status"] == "pagato"
    assert contributo["importo"] == 21.5
    assert contributo["importoLabel"] == "€ 21,50"
    assert contributo["documentoFonte"] == "allegato_portale.pdf"


def test_react_fascicoli_economia_pagamento_cu_classificato_resta_da_registrare_senza_importo(
    monkeypatch, tmp_path: Path
):
    import web.services.react_fascicoli_bridge as bridge

    app = _app(tmp_path)
    _crea_operatore(app)
    client = app.test_client()
    fascicoli = GestioneFascicoli(
        db_path=app.config["FASCICOLI_DB"],
        documents_dir=app.config["FASCICOLI_DOCS"],
        archive_dir=app.config["FASCICOLI_ARCH"],
    )
    fascicolo = fascicoli.nuovo(
        "Betti C. MIM",
        TipoFascicolo.CIVILE,
        nome_cliente="Betti Alice",
        tribunale="Tribunale di Palmi",
        numero_rg="3685",
        anno_rg=2026,
        oggetto="222050 - Retribuzione",
    )
    documento = fascicoli.aggiungi_documento(
        fascicolo.id,
        "Pagamento cu.PDF",
        TipoDocumento.ALLEGATO,
        b"%PDF-1.4\n%%EOF",
        data_documento="2026-05-31",
        classificazione_portale="Contributo unificato / pagamento",
        note="Import QuickOrganizer.",
    )
    fascicoli.aggiorna(
        fascicolo.id,
        pagamenti={"contributo_unificato": {"status": "da_registrare", "importo": 0, "updated_at": "2026-07-05"}},
    )
    monkeypatch.setattr(
        bridge,
        "_document_ai_texts_for_fascicolo",
        lambda item, documents=None: {documento.id: ""}
        if getattr(item, "id", "") == fascicolo.id
        else {},
    )
    monkeypatch.setattr(bridge, "_ensure_economic_document_ai_texts_for_fascicolo", lambda item, documents=None: {})

    response = client.get("/api/v1/ui/fascicoli?page_size=20&view=economica", headers={"X-API-Key": "react-test-key"})
    payload = response.get_json()
    item = next(row for row in payload["items"] if row["id"] == fascicolo.id)
    contributo = item["paymentSummary"]["items"]["contributo_unificato"]

    assert response.status_code == 200
    assert contributo["status"] == "da_registrare"
    assert contributo["statusLabel"] == "Da verificare"
    assert contributo["importo"] is None
    assert contributo["importoLabel"] == ""
    assert contributo["dataPagamento"] == ""
    assert contributo["documentoFonte"] == ""


def test_react_fascicoli_economia_cu_classificato_avvia_ocr_mirato_e_popola_importo(monkeypatch, tmp_path: Path):
    import web.services.react_fascicoli_bridge as bridge

    app = _app(tmp_path)
    _crea_operatore(app)
    client = app.test_client()
    fascicoli = _fascicoli_repository(app)
    fascicolo = fascicoli.nuovo(
        "Betti C. MIM",
        TipoFascicolo.CIVILE,
        nome_cliente="Betti Alice",
        tribunale="Tribunale di Palmi",
        numero_rg="3685",
        anno_rg=2026,
        oggetto="222050 - Retribuzione",
    )
    documento = fascicoli.aggiungi_documento(
        fascicolo.id,
        "Pagamento cu.PDF",
        TipoDocumento.ALLEGATO,
        b"%PDF-1.4\n%%EOF",
        data_documento="2026-05-31",
        classificazione_portale="Contributo unificato / pagamento",
        note="Import QuickOrganizer.",
    )
    fascicoli.aggiorna(
        fascicolo.id,
        pagamenti={"contributo_unificato": {"status": "da_registrare", "importo": 0, "updated_at": "2026-07-05"}},
    )
    calls: list[list[str]] = []

    monkeypatch.setattr(bridge, "_document_ai_texts_for_fascicolo", lambda item, documents=None: {})

    def fake_ocr(item, documents=None):
        calls.append([getattr(doc, "nome", "") for doc in list(documents or [])])
        return {
            documento.id: (
                "RICEVUTA TELEMATICA DI PAGAMENTO. DATI PAGAMENTO. "
                "Importo totale versato: 49.00. Identificativo versamento: 30003628285360064. "
                "Importo: 49.00. Commissioni applicate: 0.00. Data: 17/03/2026. "
                "Causale: Contributo Ricorso carta docente Betti. "
                "Tipo pagamento: Contributo unificato. Esito: 0."
            )
        }

    monkeypatch.setattr(bridge, "_ensure_economic_document_ai_texts_for_fascicolo", fake_ocr)
    # Aprire la lista non avvia letture: la ricevuta l'hanno gia' letta i
    # motori e il presidio la proietta dall'archivio. La lettura mirata la
    # chiede il presidio su richiesta, che e' un'azione voluta dall'avvocato.
    _semina_archivio(app, fascicolo.id, documento, [_fatto_importo(
        "contributo_unificato", 49.0,
        etichetta="Contributo unificato versato con pagoPA",
        norma="D.P.R. 115/2002 art. 13", stato="pagato", fascicolo=fascicolo, data="17/03/2026",
    )])

    response = client.get("/api/v1/ui/fascicoli?page_size=20&view=economica", headers={"X-API-Key": "react-test-key"})
    payload = response.get_json()
    item = next(row for row in payload["items"] if row["id"] == fascicolo.id)
    contributo = item["paymentSummary"]["items"]["contributo_unificato"]

    assert response.status_code == 200
    assert calls == [], "la lista non deve avviare letture"
    assert contributo["status"] == "pagato"
    assert contributo["importo"] == 49.0
    assert contributo["importoLabel"] == "€ 49,00"
    assert contributo["dataPagamento"] == "17/03/2026"
    assert contributo["documentoFonte"] == "Pagamento cu.PDF"


@pytest.mark.parametrize("with_court", [True, False])
def test_react_fascicoli_economia_legge_rt_xml_pagopa_fisico_senza_document_ai(monkeypatch, tmp_path: Path, with_court):
    import web.services.react_fascicoli_bridge as bridge

    app = _app(tmp_path)
    _crea_operatore(app)
    client = app.test_client()
    fascicoli = _fascicoli_repository(app)
    fascicolo = fascicoli.nuovo(
        "Alfano Giuseppe c. MIM",
        TipoFascicolo.CIVILE,
        nome_cliente="Alfano Giuseppe",
        tribunale="Tribunale di Padova",
        numero_rg="1100",
        anno_rg=2026,
        oggetto="222050 - Retribuzione",
    )
    xml = b"""<?xml version=\"1.0\" encoding=\"UTF-8\"?>
<pay_j:RT xmlns:pay_j=\"http://www.digitpa.gov.it/schemas/2011/Pagamenti/\">
  <pay_j:identificativoMessaggioRicevuta>30003967997109978</pay_j:identificativoMessaggioRicevuta>
  <pay_j:dataOraMessaggioRicevuta>2026-05-12T12:20:29</pay_j:dataOraMessaggioRicevuta>
  <pay_j:datiPagamento>
    <pay_j:identificativoUnivocoVersamento>30003967997109978</pay_j:identificativoUnivocoVersamento>
    <pay_j:codiceEsitoPagamento>0</pay_j:codiceEsitoPagamento>
    <pay_j:importoTotalePagato>49.00</pay_j:importoTotalePagato>
    <pay_j:datiSingoloPagamento>
      <pay_j:singoloImportoPagato>49.00</pay_j:singoloImportoPagato>
      <pay_j:dataEsitoSingoloPagamento>2026-05-12</pay_j:dataEsitoSingoloPagamento>
      <pay_j:causaleVersamento>/RFB/30003967997109978//49.00/TXT/Contributo unificato Ricorso carta docente Alfano Giuseppe RG 1100/2026</pay_j:causaleVersamento>
      <pay_j:datiSpecificiRiscossione>9/0702100TS/CONTRIB</pay_j:datiSpecificiRiscossione>
      <pay_j:commissioniApplicatePSP>0.00</pay_j:commissioniApplicatePSP>
    </pay_j:datiSingoloPagamento>
  </pay_j:datiPagamento>
</pay_j:RT>"""
    if with_court:
        xml = xml.replace(b"/TXT/Contributo", b"/TXT/Tribunale di Padova - Contributo")
    documento = fascicoli.aggiungi_documento(
        fascicolo.id,
        "Pagamento cu.xml",
        TipoDocumento.ALLEGATO,
        xml,
        data_documento="2026-05-12",
        classificazione_portale="Contributo unificato / pagamento",
        note="Import QuickOrganizer.",
    )
    fascicoli.aggiorna(
        fascicolo.id,
        pagamenti={"contributo_unificato": {"status": "da_registrare", "importo": 0, "updated_at": "2026-07-05"}},
    )
    monkeypatch.setattr(bridge, "_document_ai_texts_for_fascicolo", lambda item, documents=None: {})
    monkeypatch.setattr(bridge, "_ensure_economic_document_ai_texts_for_fascicolo", lambda item, documents=None: {})
    # La RT non ha prosa: il motore la legge dallo schema ministeriale, non da
    # Document AI. Qui legge il file vero, poi il presidio proietta l'archivio.
    fatti = _semina_leggendo_il_documento(app, fascicolo, documento, xml)

    response = client.get("/api/v1/ui/fascicoli?page_size=20&view=economica", headers={"X-API-Key": "react-test-key"})
    payload = response.get_json()
    item = next(row for row in payload["items"] if row["id"] == fascicolo.id)
    contributo = item["paymentSummary"]["items"]["contributo_unificato"]

    assert response.status_code == 200
    assert documento.id
    assert [fatto.valore for fatto in fatti if fatto.campo == "contributo_unificato"] == ["49.00"]
    if with_court:
        assert contributo["status"] == "pagato"
        assert contributo["importo"] == 49.0
        assert contributo["importoLabel"] == "€ 49,00"
        assert contributo["dataPagamento"] == "12/05/2026"
    else:
        assert contributo["status"] == "da_registrare"
        assert contributo["importo"] is None
        assert contributo["richiedeConferma"]
        assert any("Ufficio" in issue for issue in contributo["verificheMancanti"])
    assert contributo["documentoFonte"] == "Pagamento cu.xml"


def test_react_fascicoli_economia_legge_rt_xml_importato_come_atto_giudiziario(monkeypatch, tmp_path: Path):
    import web.services.react_fascicoli_bridge as bridge

    app = _app(tmp_path)
    _crea_operatore(app)
    client = app.test_client()
    fascicoli = _fascicoli_repository(app)
    fascicolo = fascicoli.nuovo(
        "Alfano Giuseppe c. MIM",
        TipoFascicolo.CIVILE,
        nome_cliente="Alfano Giuseppe",
        tribunale="Tribunale di Padova",
        numero_rg="1100",
        anno_rg=2026,
        oggetto="222050 - Retribuzione",
    )
    fascicoli.aggiungi_documento(
        fascicolo.id,
        "17_03_2026 ore_10_05 ACCETTAZIONE_Richiesta pagamento annualita_CARTA DEL DOCENTE_.eml",
        TipoDocumento.COMUNICAZIONE,
        b"Richiesta pagamento annualita carta docente: messaggio PEC non riferito al contributo unificato.",
        data_documento="2026-03-17",
        note="Import QuickOrganizer.",
        tags=["quickorganizer", "import-pratiche"],
    )
    xml = b"""<?xml version=\"1.0\" encoding=\"UTF-8\"?>
<pay_j:RT xmlns:pay_j=\"http://www.digitpa.gov.it/schemas/2011/Pagamenti/\">
  <pay_j:identificativoMessaggioRicevuta>30003967997109978</pay_j:identificativoMessaggioRicevuta>
  <pay_j:dataOraMessaggioRicevuta>2026-05-12T12:20:29</pay_j:dataOraMessaggioRicevuta>
  <pay_j:datiPagamento>
    <pay_j:codiceEsitoPagamento>0</pay_j:codiceEsitoPagamento>
    <pay_j:importoTotalePagato>49.00</pay_j:importoTotalePagato>
    <pay_j:datiSingoloPagamento>
      <pay_j:singoloImportoPagato>49.00</pay_j:singoloImportoPagato>
      <pay_j:dataEsitoSingoloPagamento>2026-05-12</pay_j:dataEsitoSingoloPagamento>
      <pay_j:causaleVersamento>/RFB/30003967997109978//49.00/TXT/Contributo Ricorso carta docente Alfano Giuseppe</pay_j:causaleVersamento>
      <pay_j:datiSpecificiRiscossione>9/0702100TS/CONTRIB</pay_j:datiSpecificiRiscossione>
    </pay_j:datiSingoloPagamento>
  </pay_j:datiPagamento>
</pay_j:RT>"""
    documento = fascicoli.aggiungi_documento(
        fascicolo.id,
        "rt_33E000GLVE6L4BIFLARMYPA0VKIRL7DIRYT.xml",
        TipoDocumento.ATTO_GIUDIZIARIO,
        xml,
        data_documento="2026-05-12",
        nome_originale="20260512122523100.xml",
        nome_portale="rt_33E000GLVE6L4BIFLARMYPA0VKIRL7DIRYT.xml",
        classificazione_portale="Gestionale precedente",
        note="Import QuickOrganizer.",
        tags=["quickorganizer", "import-pratiche"],
    )
    fascicoli.aggiorna(
        fascicolo.id,
        pagamenti={"contributo_unificato": {"status": "da_registrare", "importo": 0, "updated_at": "2026-07-05"}},
    )
    monkeypatch.setattr(bridge, "_document_ai_texts_for_fascicolo", lambda item, documents=None: {})
    monkeypatch.setattr(bridge, "_ensure_economic_document_ai_texts_for_fascicolo", lambda item, documents=None: {})
    # La ricevuta telematica l'ha gia' letta il motore documenti, anche se il
    # documento e' stato importato come atto giudiziario: la lista consulta
    # l'archivio, non riapre l'XML a ogni richiesta.
    _semina_archivio(app, fascicolo.id, documento, [_fatto_importo(
        "contributo_unificato", 49.0,
        etichetta="Contributo unificato versato (ricevuta telematica)",
        norma="D.P.R. 115/2002 art. 13", stato="pagato", fascicolo=fascicolo, data="17/03/2026",
    )])

    response = client.get("/api/v1/ui/fascicoli?page_size=20&view=economica", headers={"X-API-Key": "react-test-key"})
    payload = response.get_json()
    item = next(row for row in payload["items"] if row["id"] == fascicolo.id)
    contributo = item["paymentSummary"]["items"]["contributo_unificato"]

    assert response.status_code == 200
    assert documento.tipo == TipoDocumento.ATTO_GIUDIZIARIO
    assert contributo["status"] == "pagato"
    assert contributo["importo"] == 49.0
    assert contributo["importoLabel"] == "€ 49,00"
    assert contributo["documentoFonte"] == "rt_33E000GLVE6L4BIFLARMYPA0VKIRL7DIRYT.xml"


def test_react_fascicoli_economia_non_riapre_documenti_invariati(monkeypatch, tmp_path: Path):
    import web.services.react_fascicoli_bridge as bridge

    bridge._clear_economic_auto_sources_cache_for_tests()
    app = _app(tmp_path)
    _crea_operatore(app)
    client = app.test_client()
    fascicoli = _fascicoli_repository(app)
    fascicolo = fascicoli.nuovo(
        "Betti C. MIM",
        TipoFascicolo.CIVILE,
        nome_cliente="Betti Alice",
        tribunale="Tribunale di Palmi",
        numero_rg="3685",
        anno_rg=2026,
        oggetto="222050 - Retribuzione",
    )
    documento = fascicoli.aggiungi_documento(
        fascicolo.id,
        "Pagamento cu.PDF",
        TipoDocumento.ALLEGATO,
        b"%PDF-1.4\n%%EOF",
        data_documento="2026-05-31",
        classificazione_portale="Contributo unificato / pagamento",
        note="Import QuickOrganizer.",
    )
    fascicoli.aggiorna(
        fascicolo.id,
        pagamenti={"contributo_unificato": {"status": "da_registrare", "importo": 0, "updated_at": "2026-07-05"}},
    )
    calls: list[str] = []

    monkeypatch.setattr(bridge, "_document_ai_texts_for_fascicolo", lambda item, documents=None: {})
    monkeypatch.setattr(bridge, "_ensure_economic_document_ai_texts_for_fascicolo", lambda item, documents=None: {})

    def fake_extract(item, doc):
        calls.append(getattr(doc, "nome", ""))
        return (
            "RICEVUTA TELEMATICA DI PAGAMENTO PagoPA. "
            "Tipo pagamento: Contributo unificato. "
            "Importo totale versato: euro 49,00. Data pagamento: 17/03/2026. Esito pagamento: 0."
        )

    monkeypatch.setattr(bridge, "_extract_presidio_text_from_physical_document", fake_extract)
    # La ricevuta e' gia' nell'archivio: la lista la proietta e basta.
    _semina_archivio(app, fascicolo.id, documento, [_fatto_importo(
        "contributo_unificato", 49.0,
        etichetta="Contributo unificato versato con pagoPA",
        norma="D.P.R. 115/2002 art. 13", stato="pagato", fascicolo=fascicolo, data="17/03/2026",
    )])

    for _ in range(2):
        response = client.get("/api/v1/ui/fascicoli?page_size=20&view=economica", headers={"X-API-Key": "react-test-key"})
        payload = response.get_json()
        item = next(row for row in payload["items"] if row["id"] == fascicolo.id)
        contributo = item["paymentSummary"]["items"]["contributo_unificato"]
        assert response.status_code == 200
        assert contributo["status"] == "pagato"
        assert contributo["importo"] == 49.0
        assert contributo["importoLabel"] == "€ 49,00"

    # Non «una volta sola», ma **mai**: aprire la lista non riapre alcun
    # documento, nemmeno il primo giro. Chi legge sono i due motori, in sfondo.
    assert calls == []
    bridge._clear_economic_auto_sources_cache_for_tests()


def test_react_fascicoli_economia_cache_cambia_quando_arriva_nuovo_documento(tmp_path: Path):
    import web.services.react_fascicoli_bridge as bridge

    bridge._clear_economic_auto_sources_cache_for_tests()
    app = _app(tmp_path)
    _crea_operatore(app)
    fascicoli = GestioneFascicoli(
        db_path=app.config["FASCICOLI_DB"],
        documents_dir=app.config["FASCICOLI_DOCS"],
        archive_dir=app.config["FASCICOLI_ARCH"],
    )
    fascicolo = fascicoli.nuovo(
        "Controllo cache c. MIM",
        TipoFascicolo.CIVILE,
        nome_cliente="Cliente Cache",
        tribunale="Tribunale di Palmi",
        numero_rg="4102",
        anno_rg=2026,
        oggetto="222050 - Retribuzione",
    )
    fascicoli.aggiorna(
        fascicolo.id,
        pagamenti={"contributo_unificato": {"status": "da_registrare", "importo": 0, "updated_at": "2026-07-05"}},
    )
    fascicoli.aggiungi_documento(
        fascicolo.id,
        "Pagamento cu.PDF",
        TipoDocumento.ALLEGATO,
        b"%PDF-1.4\n%%EOF",
        classificazione_portale="Contributo unificato / pagamento",
    )
    with app.app_context():
        before = fascicoli.get(fascicolo.id)
        before_key = bridge._economic_auto_cache_key(before, before.pagamenti)
    fascicoli.aggiungi_documento(
        fascicolo.id,
        "Autocertificazione reddituale.PDF",
        TipoDocumento.ALLEGATO,
        b"%PDF-1.4\nautocertificazione\n%%EOF",
        classificazione_portale="Autocertificazione esenzione contributo unificato",
    )
    with app.app_context():
        after = fascicoli.get(fascicolo.id)
        after_key = bridge._economic_auto_cache_key(after, after.pagamenti)

    assert before_key != after_key
    bridge._clear_economic_auto_sources_cache_for_tests()


def test_react_fascicoli_economia_autocertificazione_generica_avvia_lettura_mirata(monkeypatch, tmp_path: Path):
    import web.services.react_fascicoli_bridge as bridge

    app = _app(tmp_path)
    _crea_operatore(app)
    client = app.test_client()
    fascicoli = _fascicoli_repository(app)
    fascicolo = fascicoli.nuovo(
        "Autocertificazione reddito c. MIM",
        TipoFascicolo.CIVILE,
        nome_cliente="Cliente Reddituale",
        tribunale="Tribunale di Palmi",
        numero_rg="4101",
        anno_rg=2026,
        oggetto="222050 - Retribuzione",
    )
    documento = fascicoli.aggiungi_documento(
        fascicolo.id,
        "Autocertificazione reddituale.PDF",
        TipoDocumento.ALLEGATO,
        b"%PDF-1.4\n%%EOF",
        note="Import pratiche.",
    )
    fascicoli.aggiorna(
        fascicolo.id,
        pagamenti={"contributo_unificato": {"status": "da_registrare", "importo": 0, "updated_at": "2026-07-05"}},
    )
    calls: list[list[str]] = []

    monkeypatch.setattr(bridge, "_document_ai_texts_for_fascicolo", lambda item, documents=None: {})

    def fake_ocr(item, documents=None):
        calls.append([getattr(doc, "nome", "") for doc in list(documents or [])])
        return {
            documento.id: (
                "DICHIARAZIONE SOSTITUTIVA - AUTOCERTIFICAZIONE DELLA SITUAZIONE REDDITUALE. "
                "Il reddito imponibile non superiore alla soglia di cui all'art. 9 comma 1-bis "
                "D.P.R. 115/2002 e art. 76 D.P.R. 115/2002 consente l'esenzione dal contributo unificato."
            )
        }

    monkeypatch.setattr(bridge, "_ensure_economic_document_ai_texts_for_fascicolo", fake_ocr)

    # Aprire la lista dei fascicoli non avvia nessuna lettura: nella richiesta
    # dell'avvocato si usa solo cio' che i motori hanno gia' letto e collaudato.
    # La lettura mirata la chiede il presidio, che e' un'azione voluta.
    from pct.registro_letture import Fatto

    _semina_archivio(app, fascicolo.id, documento, [Fatto(
        categoria="evento", campo="esenzione_cu_dichiarata", valore="esenzione_contributo_unificato",
        valore_letto="AUTOCERTIFICAZIONE DELLA SITUAZIONE REDDITUALE", verifica="verificata", confidenza=1.0,
        etichetta="Dichiarazione di esenzione dal contributo unificato",
        contesto="art. 9 comma 1-bis e art. 76 D.P.R. 115/2002",
    )])

    response = client.get("/api/v1/ui/fascicoli?page_size=20&view=economica", headers={"X-API-Key": "react-test-key"})
    payload = response.get_json()
    item = next(row for row in payload["items"] if row["id"] == fascicolo.id)
    contributo = item["paymentSummary"]["items"]["contributo_unificato"]

    assert response.status_code == 200
    assert calls == [], "la lista non deve avviare letture: le fa il presidio, su richiesta"
    assert contributo["status"] == "da_registrare"
    assert contributo["richiedeConferma"] is True
    assert contributo["verificheMancanti"], "la fonte sintetica non dimostra la riferibilità dell'autocertificazione"
    assert not any("Data del pagamento" in v for v in contributo["verificheMancanti"]), "l'esenzione non è una ricevuta"
    assert contributo["fontiVerifica"]
    assert contributo["previsto"] is True
    assert contributo["importo"] is None
    assert contributo["natura"] == "contributo_da_fonti_verificate"
    assert contributo["documentoFonte"] == "Autocertificazione reddituale.PDF"


def test_react_fascicoli_economia_sostituisce_zero_storico_con_sentenza(monkeypatch, tmp_path: Path):

    app = _app(tmp_path)
    _crea_operatore(app)
    client = app.test_client()
    fascicoli = _fascicoli_repository(app)
    fascicolo = fascicoli.nuovo(
        "Romeo Maria c. MIM",
        TipoFascicolo.CIVILE,
        nome_cliente="Romeo Maria",
        tribunale="Tribunale di Torino",
        numero_rg="1428",
        anno_rg=2026,
        oggetto="222050 - Retribuzione",
    )
    sentenza = fascicoli.aggiungi_documento(
        fascicolo.id,
        "provvedimento.pdf",
        TipoDocumento.ALLEGATO,
        b"%PDF-1.4\nsentenza\n%%EOF",
        note="Provvedimento importato dal fascicolo",
    )
    fascicoli.aggiorna(
        fascicolo.id,
        pagamenti={
            "liquidazione_giudice": {"status": "non_previsto", "importo": 0, "updated_at": "2026-07-05"},
            "parcella": {"status": "da_emettere", "importo": 0, "updated_at": "2026-07-05"},
        },
    )
    # Il compenso liquidato dal giudice e' un importo che i motori hanno gia'
    # letto nel provvedimento: il presidio lo consulta nell'archivio. Nessuna
    # prova di pagamento — una sentenza liquida, non paga — quindi resta «da
    # registrare».
    _semina_archivio(app, fascicolo.id, sentenza, [_fatto_importo(
        "liquidazione_giudice", 321.5,
        etichetta="Compenso liquidato dal giudice",
        norma="D.M. 55/2014; art. 91 c.p.c.",
    )])

    response = client.get("/api/v1/ui/fascicoli?page_size=20&view=economica", headers={"X-API-Key": "react-test-key"})
    payload = response.get_json()
    item = next(row for row in payload["items"] if row["id"] == fascicolo.id)
    liquidazione = item["paymentSummary"]["items"]["liquidazione_giudice"]
    parcella = item["paymentSummary"]["items"]["parcella"]

    assert response.status_code == 200
    assert liquidazione["status"] == "da_registrare"
    assert liquidazione["importo"] == 321.5
    assert liquidazione["importoLabel"] == "€ 321,50"
    assert parcella["status"] == "da_emettere"
    # La parcella non eredita l'importo liquidato: quanto si chiede al cliente
    # non coincide per forza con quanto il giudice pone a carico della
    # controparte. L'archivio porta il compenso liquidato; la parcella resta
    # una decisione dell'avvocato.
    assert parcella["importo"] is None


def test_react_fascicoli_economia_usa_nome_documento_per_cu_esente_senza_ocr(monkeypatch, tmp_path: Path):
    import web.services.react_fascicoli_bridge as bridge

    app = _app(tmp_path)
    _crea_operatore(app)
    client = app.test_client()
    fascicoli = GestioneFascicoli(
        db_path=app.config["FASCICOLI_DB"],
        documents_dir=app.config["FASCICOLI_DOCS"],
        archive_dir=app.config["FASCICOLI_ARCH"],
    )
    fascicolo = fascicoli.nuovo(
        "Romeo Letizia c. MIM",
        TipoFascicolo.CIVILE,
        nome_cliente="Romeo Letizia",
        tribunale="Tribunale di Palmi",
        numero_rg="1428",
        anno_rg=2026,
        oggetto="222050 - Retribuzione",
    )
    documento = fascicoli.aggiungi_documento(
        fascicolo.id,
        "Autocertificazione esenzione cu diritto lavoro.PDF",
        TipoDocumento.ATTO_GIUDIZIARIO,
        b"%PDF-1.4\n%%EOF",
        note="Import pratiche. Autocertificazione esenzione cu diritto lavoro.PDF",
    )
    fascicoli.aggiorna(
        fascicolo.id,
        pagamenti={"contributo_unificato": {"status": "da_registrare", "importo": 0, "updated_at": "2026-07-05"}},
    )
    monkeypatch.setattr(bridge, "_document_ai_texts_for_fascicolo", lambda item, documents=None: {})
    # Il nome può suggerire una dichiarazione, ma non conferma l’esenzione.
    # Il presidio conserva il riscontro e le verifiche mancanti.
    from pct.registro_letture import Fatto

    _semina_archivio(app, fascicolo.id, documento, [Fatto(
        categoria="evento", campo="esenzione_cu_dichiarata", valore="esenzione_contributo_unificato",
        valore_letto=documento.nome, verifica="verificata", confidenza=1.0,
        etichetta="Dichiarazione di esenzione dal contributo unificato",
        contesto="riconosciuta dal nome del documento, senza riconoscimento ottico",
    )])

    presidio = client.post(
        "/api/v1/ui/fascicoli/presidio-economico/proforme",
        json={"limit": 100, "fascicolo_ids": [fascicolo.id]},
        headers={"X-API-Key": "react-test-key"},
    )
    repeat = client.post(
        "/api/v1/ui/fascicoli/presidio-economico/proforme",
        json={"limit": 100, "fascicolo_ids": [fascicolo.id]},
        headers={"X-API-Key": "react-test-key"},
    )
    response = client.get("/api/v1/ui/fascicoli?page_size=20&view=economica", headers={"X-API-Key": "react-test-key"})
    payload = response.get_json()
    item = next(row for row in payload["items"] if row["id"] == fascicolo.id)
    contributo = item["paymentSummary"]["items"]["contributo_unificato"]

    assert presidio.status_code == 200
    assert presidio.get_json()["contributiUpdatedCount"] == 1
    assert repeat.get_json()["contributiUpdatedCount"] == 0
    assert repeat.get_json()["documentAnalysisUpdatedCount"] == 0
    assert response.status_code == 200
    assert contributo["status"] == "da_registrare"
    assert contributo["richiedeConferma"] is True
    assert contributo["verificheMancanti"], "la fonte sintetica non dimostra la riferibilità dell'autocertificazione"
    assert not any("Data del pagamento" in v for v in contributo["verificheMancanti"]), "l'esenzione non è una ricevuta"
    assert contributo["fontiVerifica"]
    assert contributo["importo"] is None
    assert contributo["importoLabel"] == ""
    assert contributo["documentoFonte"] == "Autocertificazione esenzione cu diritto lavoro.PDF"
    assert "esenzione" in contributo["note"].lower()
    assert item["paymentSummary"]["analysis"]["status"] == "aggiornato"


def test_react_fascicoli_economia_legge_esenzione_da_documenti_ai_server_senza_documenti_locali(tmp_path: Path):
    from pct.document_intelligence.models import DocumentAIRecord, DocumentAIText, DocumentAIVersion
    from web.services.document_intelligence_runtime import (
        build_document_ai_service,
        document_ai_tenant_id,
    )

    app = _app(tmp_path)
    _crea_operatore(app)
    client = app.test_client()
    fascicoli = GestioneFascicoli(
        db_path=app.config["FASCICOLI_DB"],
        documents_dir=app.config["FASCICOLI_DOCS"],
        archive_dir=app.config["FASCICOLI_ARCH"],
    )
    fascicolo = fascicoli.nuovo(
        "Server docs c. MIM",
        TipoFascicolo.CIVILE,
        nome_cliente="Cliente Server",
        tribunale="Tribunale di Palmi",
        numero_rg="4104",
        anno_rg=2026,
        oggetto="222050 - Retribuzione",
    )
    fascicoli.aggiorna(
        fascicolo.id,
        pagamenti={"contributo_unificato": {"status": "da_registrare", "importo": 0, "updated_at": "2026-07-05"}},
    )
    digest = hashlib.sha256(b"autocertificazione-server").hexdigest()
    _prepara_schema_documentale(app)
    with app.app_context():
        tenant_id = document_ai_tenant_id()
        repo = build_document_ai_service().repository
        repo.create_document(
            DocumentAIRecord(
                id="docai-esenzione-server",
                tenant_id=tenant_id,
                fascicolo_id=fascicolo.id,
                original_filename="Autocertificazione esenzione contributo server.pdf",
                safe_filename="Autocertificazione_esenzione_contributo_server.pdf",
                file_type="pdf",
                mime_type="application/pdf",
                size_bytes=123,
                sha256=digest,
                status="ready",
                current_version_id="v1",
                page_count=1,
                created_by="test",
                created_at="2026-07-05T10:00:00Z",
                updated_at="2026-07-05T10:00:00Z",
            )
        )
        repo.create_version(
            DocumentAIVersion(
                id="v1",
                tenant_id=tenant_id,
                fascicolo_id=fascicolo.id,
                document_id="docai-esenzione-server",
                version_number=1,
                source="import",
                storage_path=f"{tenant_id}/fascicoli/{fascicolo.id}/documenti_ai/docai-esenzione-server/v1/source.pdf",
                extracted_text_path=None,
                pdf_preview_path=None,
                sha256=digest,
                created_by="test",
                created_at="2026-07-05T10:00:00Z",
            )
        )
        repo.save_extracted_text(
            DocumentAIText(
                document_id="docai-esenzione-server",
                version_id="v1",
                tenant_id=tenant_id,
                fascicolo_id=fascicolo.id,
                text=(
                    "DICHIARAZIONE SOSTITUTIVA DI CERTIFICAZIONE. "
                    "AUTOCERTIFICAZIONE DELLA SITUAZIONE REDDITUALE. "
                    "La parte dichiara l'esenzione dal contributo unificato ai sensi del D.P.R. 115/2002."
                ),
                pages=[],
                extraction_engine="test",
                created_at="2026-07-05T10:00:00Z",
            )
        )

    # Il documento vive solo sul server (Document AI), non fra i documenti
    # locali del fascicolo: il motore documenti lo legge comunque e il fatto
    # finisce nell'archivio con l'identificativo del documento sul server.
    from pct.registro_letture import Fatto

    _semina_archivio(
        app, fascicolo.id,
        SimpleNamespace(id="docai-esenzione-server",
                        nome="Autocertificazione esenzione contributo server.pdf",
                        hash_sha256=digest),
        [Fatto(
            categoria="evento", campo="esenzione_cu_dichiarata", valore="esenzione_contributo_unificato",
            valore_letto="AUTOCERTIFICAZIONE DELLA SITUAZIONE REDDITUALE", verifica="verificata", confidenza=1.0,
            etichetta="Dichiarazione di esenzione dal contributo unificato",
            contesto="D.P.R. 115/2002",
        )],
    )

    presidio = client.post(
        "/api/v1/ui/fascicoli/presidio-economico/proforme",
        json={"limit": 100, "fascicolo_ids": [fascicolo.id]},
        headers={"X-API-Key": "react-test-key"},
    )
    response = client.get("/api/v1/ui/fascicoli?page_size=20&view=economica", headers={"X-API-Key": "react-test-key"})
    payload = response.get_json()
    item = next(row for row in payload["items"] if row["id"] == fascicolo.id)
    contributo = item["paymentSummary"]["items"]["contributo_unificato"]

    assert fascicoli.get(fascicolo.id).documenti == []
    assert presidio.status_code == 200
    assert presidio.get_json()["contributiUpdatedCount"] == 1
    assert response.status_code == 200
    assert contributo["status"] == "da_registrare"
    assert contributo["richiedeConferma"] is True
    assert contributo["verificheMancanti"], "la fonte sintetica non dimostra la riferibilità dell'autocertificazione"
    assert not any("Data del pagamento" in v for v in contributo["verificheMancanti"]), "l'esenzione non è una ricevuta"
    assert contributo["fontiVerifica"]
    assert contributo["previsto"] is True
    assert contributo["importo"] is None
    assert contributo["documentoFonte"] == "Autocertificazione esenzione contributo server.pdf"
    assert item["paymentSummary"]["analysis"]["status"] == "aggiornato"


def test_react_fascicoli_economia_sostituisce_nota_storica_documenti_correnti() -> None:
    import web.services.react_fascicoli_bridge as bridge

    items = {
        "contributo_unificato": {
            "status": "da_registrare",
            "importo": None,
            "note": (
                "Presidio documentale eseguito: nei documenti correnti non risulta una ricevuta, "
                "un'autocertificazione di esenzione o un invito al pagamento del contributo unificato leggibile."
            ),
        }
    }

    bridge._apply_document_analysis_to_payment_items(
        items,
        {
            "unresolvedKinds": ["contributo_unificato"],
            "reason": (
                "Presidio documentale eseguito: nei documenti del fascicolo e nei documenti indicizzati in archivio centrale "
                "non risulta una ricevuta leggibile."
            ),
        },
    )

    assert "documenti indicizzati in archivio centrale" in items["contributo_unificato"]["note"]
    assert "documenti correnti" not in items["contributo_unificato"]["note"]


def test_react_fascicoli_economia_non_conferma_esenzione_da_sola_nota_importata(monkeypatch, tmp_path: Path):
    import web.services.react_fascicoli_bridge as bridge

    app = _app(tmp_path)
    _crea_operatore(app)
    client = app.test_client()
    fascicoli = GestioneFascicoli(
        db_path=app.config["FASCICOLI_DB"],
        documents_dir=app.config["FASCICOLI_DOCS"],
        archive_dir=app.config["FASCICOLI_ARCH"],
    )
    fascicolo = fascicoli.nuovo(
        "Merdini C. MIM",
        TipoFascicolo.CIVILE,
        nome_cliente="Merdini Manjola",
        tribunale="Tribunale di Palmi",
        numero_rg="2848",
        anno_rg=2026,
        oggetto="222050 - Retribuzione",
    )
    fascicoli.aggiorna(
        fascicolo.id,
        pagamenti={
            "contributo_unificato": {
                "status": "da_registrare",
                "importo": 0,
                "documento_fonte": "Import pratiche",
                "updated_at": "2026-07-05",
            },
            "spese_esborsi": {
                "status": "da_registrare",
                "importo": 0,
                "documento_fonte": "Autocertificazione esenzione cu diritto lavoro.PDF",
                "origine": "Import pratiche",
                "updated_at": "2026-07-05",
            },
        },
    )
    monkeypatch.setattr(bridge, "_document_ai_texts_for_fascicolo", lambda item, documents=None: {})

    presidio = client.post(
        "/api/v1/ui/fascicoli/presidio-economico/proforme",
        json={"limit": 100, "fascicolo_ids": [fascicolo.id]},
        headers={"X-API-Key": "react-test-key"},
    )
    response = client.get("/api/v1/ui/fascicoli?page_size=20&view=economica", headers={"X-API-Key": "react-test-key"})
    payload = response.get_json()
    item = next(row for row in payload["items"] if row["id"] == fascicolo.id)
    contributo = item["paymentSummary"]["items"]["contributo_unificato"]
    spese = item["paymentSummary"]["items"]["spese_esborsi"]

    assert presidio.status_code == 200
    assert presidio.get_json()["contributiUpdatedCount"] == 0
    assert response.status_code == 200
    assert contributo["status"] == "da_registrare"
    assert contributo["previsto"] is True
    assert contributo["documentoFonte"] == "Import pratiche"
    assert spese["status"] == "da_registrare"
    assert spese["documentoFonte"] == "Autocertificazione esenzione cu diritto lavoro.PDF"
    assert fascicoli.get(fascicolo.id).pagamenti["spese_esborsi"]["importo"] == 0


def test_react_fascicoli_lista_operativa_non_avvia_document_ai_automatico(monkeypatch, tmp_path: Path):
    import web.services.react_fascicoli_bridge as bridge

    app = _app(tmp_path)
    _crea_operatore(app)
    client = app.test_client()
    fascicoli = GestioneFascicoli(
        db_path=app.config["FASCICOLI_DB"],
        documents_dir=app.config["FASCICOLI_DOCS"],
        archive_dir=app.config["FASCICOLI_ARCH"],
    )
    fascicoli.nuovo(
        "Lista veloce c. MIM",
        TipoFascicolo.CIVILE,
        nome_cliente="Lista Veloce",
        tribunale="Tribunale di Torino",
        numero_rg="4001",
        anno_rg=2026,
        oggetto="Retribuzione",
    )

    def fail_document_ai(item):
        raise AssertionError(f"Document AI non deve partire nella vista operativa: {getattr(item, 'id', '')}")

    monkeypatch.setattr(bridge, "_document_ai_texts_for_fascicolo", fail_document_ai)

    response = client.get("/api/v1/ui/fascicoli?page_size=20", headers={"X-API-Key": "react-test-key"})
    payload = response.get_json()

    assert response.status_code == 200
    assert any(row["title"] == "Lista veloce c. MIM" for row in payload["items"])


def test_react_fascicoli_lista_operativa_segnala_doppioni_senza_document_ai(monkeypatch, tmp_path: Path):
    import web.services.react_fascicoli_bridge as bridge

    app = _app(tmp_path)
    _crea_operatore(app)
    client = app.test_client()
    fascicoli = GestioneFascicoli(
        db_path=app.config["FASCICOLI_DB"],
        documents_dir=app.config["FASCICOLI_DOCS"],
        archive_dir=app.config["FASCICOLI_ARCH"],
    )
    primo = fascicoli.nuovo(
        "Spagnolo Sara c. MIM",
        TipoFascicolo.CIVILE,
        nome_cliente="Spagnolo Sara",
        tribunale="Tribunale di Torino",
        numero_rg="3950",
        anno_rg=2026,
        oggetto="Retribuzione",
    )
    fascicoli._fascicoli["DUP3950"] = Fascicolo(
        id="DUP3950",
        numero="2026/998",
        titolo="Spagnolo Sara - import portale",
        tipo=TipoFascicolo.CIVILE,
        nome_cliente="spagnolo sara",
        tribunale=primo.tribunale,
        numero_rg=primo.numero_rg,
        anno_rg=primo.anno_rg,
        oggetto="222050 - Retribuzione",
    )
    fascicoli._salva()

    def fail_document_ai(item, documents=None):
        raise AssertionError(f"Document AI non deve partire nella vista operativa: {getattr(item, 'id', '')}")

    monkeypatch.setattr(bridge, "_document_ai_texts_for_fascicolo", fail_document_ai)

    response = client.get("/api/v1/ui/fascicoli?page_size=20", headers={"X-API-Key": "react-test-key"})
    payload = response.get_json()
    duplicates = [row for row in payload["items"] if row.get("duplicateCount") == 2]

    assert response.status_code == 200
    assert payload["summary"]["duplicatePractices"] == 1
    assert payload["summary"]["duplicatePracticeRows"] == 2
    assert len(duplicates) == 2
    assert all(row["duplicateHref"].startswith("/fascicoli?rg=") for row in duplicates)


def test_react_fascicoli_lista_segnala_rg_da_acquisire_senza_usare_numero_interno(monkeypatch, tmp_path: Path):
    import web.services.react_fascicoli_bridge as bridge

    app = _app(tmp_path)
    _crea_operatore(app)
    client = app.test_client()
    fascicoli = GestioneFascicoli(
        db_path=app.config["FASCICOLI_DB"],
        documents_dir=app.config["FASCICOLI_DOCS"],
        archive_dir=app.config["FASCICOLI_ARCH"],
    )
    fascicolo = fascicoli.nuovo(
        "Contarese c. MIM",
        TipoFascicolo.CIVILE,
        nome_cliente="Contarese Cristina",
        tribunale="Tribunale di Vibo Valentia",
        numero_rg="",
        anno_rg=0,
        oggetto="222050 - Retribuzione",
        source="IMPORT_PRATICHE",
        source_external_id="quickorganizer:328",
        source_snapshot={
            "portale": "Import pratiche",
            "external_id": "quickorganizer:328",
            "rg_missing": True,
            "rg_status": "da_acquisire",
            "rg_action": "Acquisire il numero di ruolo dal portale o da un provvedimento del fascicolo.",
            "counts": {"documenti": 14},
        },
    )
    fascicolo.numero = "2026/337"
    fascicoli._salva()

    def fail_document_ai(item, documents=None):
        raise AssertionError(f"Document AI non deve partire nella vista operativa: {getattr(item, 'id', '')}")

    monkeypatch.setattr(bridge, "_document_ai_texts_for_fascicolo", fail_document_ai)

    response = client.get("/api/v1/ui/fascicoli?page_size=20", headers={"X-API-Key": "react-test-key"})
    payload = response.get_json()
    row = next(item for item in payload["items"] if item["id"] == fascicolo.id)

    assert response.status_code == 200
    assert payload["summary"]["missingRg"] == 1
    assert payload["summary"]["duplicatePractices"] == 0
    assert row["ref"] == "RG da acquisire"
    assert row["internalRef"] == "2026/337"
    assert row["rg"] == "Da acquisire"
    assert row["rgMissing"] is True
    assert "numero di ruolo" in row["rgStatusLabel"]
    assert row["alerts"] >= 1


def test_react_fascicolo_dettaglio_espone_presidio_documenti_udienza(monkeypatch, tmp_path: Path):
    import web.services.react_fascicoli_bridge as bridge

    app = _app(tmp_path)
    _crea_operatore(app)
    client = app.test_client()
    fascicoli = GestioneFascicoli(
        db_path=app.config["FASCICOLI_DB"],
        documents_dir=app.config["FASCICOLI_DOCS"],
        archive_dir=app.config["FASCICOLI_ARCH"],
    )
    fascicolo = fascicoli.nuovo(
        "Punturiero Rosa c. MIM",
        TipoFascicolo.CIVILE,
        nome_cliente="Punturiero Rosa",
        tribunale="Tribunale di Palmi",
        numero_rg="1733",
        anno_rg=2026,
        oggetto="Retribuzione",
    )
    decreto = fascicoli.aggiungi_documento(
        fascicolo.id,
        "Decreto fissazione udienza (1).PDF",
        TipoDocumento.DECRETO,
        b"%PDF-1.4\ndecreto\n%%EOF",
        note="Decreto fissazione udienza",
    )
    # Il decreto l'hanno gia' letto i motori: dalla data hanno riconosciuto
    # l'istituto (deposito di note ex art. 127-ter c.p.c.) e ne hanno fatto
    # discendere i termini che il decreto impone senza scriverne la data.
    from datetime import date as _date

    from pct.archivio_letture.collaudo import Contesto
    from pct.archivio_letture.motore_documenti import leggi_testo

    testo_decreto = (
        "TRIBUNALE DI PALMI N. R.G. 1733/2026 Punturiero Rosa c. MIM. "
        "Ai sensi dell'art. 127 ter c.p.c. in sostituzione dell'udienza "
        "FISSA termine del 10/09/2026 per il deposito di note scritte. "
        "ONERA parte ricorrente della notificazione entro e non oltre 30 giorni prima dell'udienza fissata. "
        "ASSEGNA al resistente termine sino a 10 giorni prima della scadenza per la costituzione."
    )
    monkeypatch.setattr(bridge, "_document_ai_texts_for_fascicolo", lambda item, documents=None: {})
    _semina_archivio(app, fascicolo.id, decreto, leggi_testo(
        testo_decreto, origine="indice",
        contesto=Contesto(oggi=_date(2026, 7, 12), numero_rg="1733", anno_rg="2026"),
    ))

    response = client.get(f"/api/v1/ui/fascicoli/{fascicolo.id}?include=all", headers={"X-API-Key": "react-test-key"})
    payload = response.get_json()
    presidio = payload["documentPresidio"]
    by_type = {item["type"]: item for item in presidio["actions"]}

    assert response.status_code == 200
    assert payload["quickCounts"]["presidio_documenti"] >= 3
    assert by_type["note_127_ter"]["dateIso"] == "2026-09-10"
    assert by_type["notifica_ricorso_decreto"]["dateIso"] == "2026-08-11"
    assert by_type["costituzione_resistente"]["dateIso"] == "2026-08-31"


def test_react_fascicolo_lazy_scadenze_unisce_presidio_documenti():
    source = Path("frontend/src/components/FascicoliPage.tsx").read_text(encoding="utf-8")
    css = Path("frontend/src/components/FascicoliPage.css").read_text(encoding="utf-8")

    assert "quickCounts: { ...current.quickCounts, ...payload.quickCounts }" in source
    assert (
        "documentPresidio: section === 'scadenze' ? "
        "payload.documentPresidio : current.documentPresidio"
    ) in source
    assert "function documentPresidioDeadlineHref" in source
    assert "Apri fonte" in source
    assert "Prepara scadenza" in source
    assert "La data di comunicazione non è stata letta" in source
    assert "fascicoloId={f.id}" in source
    assert "if (section === 'scadenze') return ['scadenze', 'documenti']" in source
    assert "loadLazySection('scadenze'); loadLazySection('documenti')" in source
    # 2.490.0: l'intestazione del presidio dà il conteggio e il titolo; le date stanno nelle righe delle azioni.
    assert "'Udienze e termini storici' : 'Date rilevate nei documenti'" in source
    assert "<span>{next?.date || presidio.summary}</span>" not in source
    assert ".iu-fas-card-grid .iu-fas-row-actions{grid-template-columns:repeat(3,minmax(0,1fr))}" in css


def test_react_cartelle_condivise_usa_italiano_e_alert_privacy_leggibile_su_mobile():
    source = Path("frontend/src/components/CartelleCondivisePage.tsx").read_text(encoding="utf-8")
    css = Path("frontend/src/components/CartelleCondivisePage.css").read_text(encoding="utf-8")

    assert "'Modalità gestore'" in source
    assert "'Modalità collaboratore'" in source
    assert ".iu-share-warnings.ok{align-items:start}" in css


def test_react_fascicolo_lex_indexing_non_mostra_status_tecnici_o_date_brevi():
    source = Path("frontend/src/components/FascicoliPage.tsx").read_text(encoding="utf-8")

    assert "rawStatus === 'stale' || rawStatus === 'not_indexed'" in source
    assert "statusLabel[effectiveStatus]" in source
    assert "statusLabel[summary.status] || summary.status" not in source
    assert "formatDateTimeIt(summary.last_indexed_at, 'mai')" in source
    assert "dateStyle: 'short', timeStyle: 'short'" not in source


def test_react_fascicoli_fonti_documentali_visibili_senza_id_tecnici():
    source = Path("frontend/src/components/FascicoliPage.tsx").read_text(encoding="utf-8")

    assert "function visibleDocumentSource" in source
    assert "Documento indicizzato del fascicolo" in source
    assert "normalised.startsWith('pst:')" in source
    assert "visibleDocumentSource(payment.documentoFonte)" in source
    assert "visibleDocumentSource(payment.documentoFonte || payment.origine)" in source
    assert "visibleDocumentSource(action.source)" in source


def test_react_fascicoli_economia_usa_candidati_documentali_senza_fallback_totale(tmp_path: Path):
    import web.services.react_fascicoli_bridge as bridge

    app = _app(tmp_path)
    fascicoli = GestioneFascicoli(
        db_path=app.config["FASCICOLI_DB"],
        documents_dir=app.config["FASCICOLI_DOCS"],
        archive_dir=app.config["FASCICOLI_ARCH"],
    )
    fascicolo = fascicoli.nuovo(
        "Candidati mirati c. MIM",
        TipoFascicolo.CIVILE,
        nome_cliente="Candidati Mirati",
        tribunale="Tribunale di Torino",
        numero_rg="4100",
        anno_rg=2026,
    )
    for index in range(15):
        fascicoli.aggiungi_documento(
            fascicolo.id,
            f"allegato_generico_{index:02d}.pdf",
            TipoDocumento.ALLEGATO,
            b"%PDF-1.4\nallegato\n%%EOF",
        )
    deposito = fascicoli.aggiungi_documento(
        fascicolo.id,
        "Ricevuta deposito PCT.pdf",
        TipoDocumento.DEPOSITO_PCT,
        b"%PDF-1.4\ndeposito\n%%EOF",
    )
    sentenza = fascicoli.aggiungi_documento(
        fascicolo.id,
        "SentenzaDefinitiva_33581101.pdf.p7m",
        TipoDocumento.SENTENZA,
        b"%PDF-1.4\nsentenza\n%%EOF",
    )
    decreto = fascicoli.aggiungi_documento(
        fascicolo.id,
        "Decreto fissazione udienza.pdf",
        TipoDocumento.DECRETO,
        b"%PDF-1.4\ndecreto\n%%EOF",
    )

    payment_candidates = bridge._document_candidates_for_hints(
        fascicolo,
        lambda text, metadata: bridge._document_may_contain_contributo_unificato(text, metadata)
        or bridge._document_may_contain_sentenza_economica(text, metadata),
        metadata_matcher=lambda metadata: bridge._document_metadata_may_contain_contributo_unificato(metadata)
        or bridge._document_metadata_may_contain_sentenza_economica(metadata),
    )
    deadline_candidates = bridge._document_candidates_for_hints(
        fascicolo,
        bridge._document_may_contain_procedural_deadline,
        metadata_matcher=bridge._document_metadata_may_contain_procedural_deadline,
    )

    assert {doc.id for doc in payment_candidates} == {deposito.id, sentenza.id}
    assert {doc.id for doc in deadline_candidates} == {decreto.id}


def test_presidio_scadenze_non_avvia_lettura_sincrona_fuori_dalla_sezione_documenti(monkeypatch, tmp_path):
    from web.services import react_fascicoli_bridge as bridge

    app = _app(tmp_path)
    document = SimpleNamespace(
        id="DOC-DECRETO",
        nome="Decreto fissazione udienza.pdf",
        nome_originale="Decreto fissazione udienza.pdf",
        nome_portale="Decreto fissazione udienza.pdf",
        tipo=SimpleNamespace(value="DECRETO"),
        percorso="FASCICOLO/decreto.pdf",
        hash_sha256="a" * 64,
        hash_contenuto_sha256="",
        data_caricamento="2026-07-12T10:00:00",
        data_documento="2026-07-12",
        note="",
        tags=[],
    )
    fascicolo = SimpleNamespace(id="FASCICOLO", documenti=[document])
    ensure_calls: list[list[str]] = []

    monkeypatch.setattr(bridge, "_document_ai_texts_for_fascicolo", lambda item, documents=None: {})

    def fake_ensure(item, documents):
        ensure_calls.append([doc.id for doc in documents])
        return {}

    monkeypatch.setattr(bridge, "_ensure_deadline_document_ai_texts_for_fascicolo", fake_ensure)

    with app.test_request_context("/"):
        base = bridge._document_presidio_for_fascicolo(fascicolo)
        automatic = bridge._automatic_next_deadline_from_documents(fascicolo)
        detailed = bridge._document_presidio_for_fascicolo(fascicolo, ensure_missing=True)

    assert base["actions"] == []
    assert automatic is None
    assert detailed["actions"] == []
    assert ensure_calls == [["DOC-DECRETO"]]


def test_prossima_scadenza_documentale_non_espone_un_termine_gia_trascorso(tmp_path):
    from pct.archivio_letture.presidi import udienze_e_termini
    from web.services import react_fascicoli_bridge as bridge

    app = _app(tmp_path)
    repository = _fascicoli_repository(app)
    fascicolo = repository.nuovo(
        "Termine documentale trascorso", TipoFascicolo.CIVILE,
        numero_rg="1394", anno_rg=2026,
    )
    content = b"N. R.G. 1394/2026\nFISSA il termine del 02/07/2026 per il deposito di note scritte."
    documento = repository.aggiungi_documento(
        fascicolo.id, "Decreto fissazione udienza.txt", TipoDocumento.DECRETO, content,
    )
    fascicolo = repository.get(fascicolo.id)
    _semina_leggendo_il_documento(app, fascicolo, documento, content)
    with app.test_request_context("/"):
        fatti = bridge._fatti_archivio(fascicolo, categoria="data")
        assert any(a["dateIso"] == "2026-07-02" and a["historical"] for a in udienze_e_termini(fatti))
        assert bridge._automatic_next_deadline_from_documents(fascicolo) is None


def test_fascicolo_e_notifiche_mostrano_data_rilascio_portale_in_formato_italiano():
    fascicoli_source = Path("frontend/src/components/FascicoliPage.tsx").read_text(encoding="utf-8")
    notifiche_source = Path("frontend/src/components/NotificheLegaliPage.tsx").read_text(encoding="utf-8")

    expected = "formatDateIt(doc.dataDeposito, doc.dataDeposito)"
    assert expected in fascicoli_source
    assert "formatDateIt(release.dataRilascio, release.dataRilascio)" in notifiche_source
    assert "doc.dataDeposito].filter(Boolean)" not in fascicoli_source
    assert "release.dataRilascio].filter(Boolean)" not in notifiche_source


def test_react_fascicoli_non_collega_rg_ambiguo_senza_cliente_o_parte(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)
    client = app.test_client()
    today = date.today()
    fascicoli = GestioneFascicoli(
        db_path=app.config["FASCICOLI_DB"],
        documents_dir=app.config["FASCICOLI_DOCS"],
        archive_dir=app.config["FASCICOLI_ARCH"],
    )
    vinci = fascicoli.nuovo(
        "Vinci Rosa Maria c. MIM",
        TipoFascicolo.CIVILE,
        nome_cliente="Vinci Rosa Maria",
        tribunale="Tribunale di Milano",
        numero_rg="1754",
        anno_rg=2026,
    )
    betti = fascicoli.nuovo(
        "Betti Alice c. MIM",
        TipoFascicolo.CIVILE,
        nome_cliente="Betti Alice",
        tribunale="Tribunale di Milano",
        numero_rg="1754",
        anno_rg=2026,
    )
    scadenziario = GestioneScadenziario(db_path=app.config["SCADENZIARIO_DB"])
    scadenziario.nuova(
        "Udienza da PDF non ancora attribuita",
        TipoTermine.UDIENZA,
        (today + timedelta(days=12)).isoformat(),
        id_fascicolo="RG 1754/2026",
        descrizione="Il PDF richiama RG 1754/2026 ma non riporta cliente, parte o soggetto processuale.",
    )
    vinci_due = today + timedelta(days=9)
    scadenziario.nuova(
        "Udienza da remoto da Comunicazione.xml",
        TipoTermine.UDIENZA,
        vinci_due.isoformat(),
        id_fascicolo="RG 1754/2026",
        descrizione=(
            "Profilo processuale. Cliente: VINCI ROSA MARIA. Parte/soggetto: "
            "Ricorr. principale VINCI ROSA MARIA. Ufficio: Tribunale di Milano."
        ),
    )

    response = client.get("/api/v1/ui/fascicoli?page_size=20", headers={"X-API-Key": "react-test-key"})
    payload = response.get_json()
    by_id = {row["id"]: row for row in payload["items"]}

    assert response.status_code == 200
    assert by_id[vinci.id]["nextDeadlineIso"] == vinci_due.isoformat()
    assert by_id[betti.id]["nextDeadline"] == "n.d."


def test_react_pst_pagopa_proxy_incorpora_portale_e_salva_ricevuta_pdf(tmp_path: Path, monkeypatch):
    import web.blueprints.api_v1_react as react_api_module
    from requests import Response as RequestsResponse
    from requests.cookies import RequestsCookieJar

    app = _app(tmp_path)
    _crea_operatore(app)
    fascicoli = GestioneFascicoli(
        db_path=app.config["FASCICOLI_DB"],
        documents_dir=app.config["FASCICOLI_DOCS"],
        archive_dir=app.config["FASCICOLI_ARCH"],
    )
    fascicolo = fascicoli.nuovo("Pagamento contributo unificato", TipoFascicolo.CIVILE)
    calls: list[tuple[str, str, dict]] = []

    def fake_request(method: str, url: str, **kwargs):
        calls.append((method, url, kwargs))
        response = RequestsResponse()
        response.status_code = 200
        response.url = url
        response.cookies = RequestsCookieJar()
        response.cookies.set("JSESSIONID", "pst-test")
        if url.endswith("/PST/dwr/interface/PagamentiTelematiciAjaxServices.js"):
            response.headers["Content-Type"] = "text/javascript;charset=utf-8"
            response._content = b"PagamentiTelematiciAjaxServices._path = '/PST/dwr';"
            return response
        if url.endswith("/PST/resources/static/js/pst.js"):
            response.headers["Content-Type"] = "application/javascript"
            response._content = b'window.dwr = { engine: { _execute: function(){ return "/PST/dwr/call"; } } };'
            return response
        if url.endswith("/PST/resources/ricevuta.pdf"):
            response.headers["Content-Type"] = "application/pdf"
            response.headers["Content-Disposition"] = 'inline; filename="ricevuta-pagopa.pdf"'
            response._content = b"%PDF-1.4\nricevuta pagoPA\n%%EOF"
            return response
        if url.endswith("/PST/it/pagopa_nuovarich.wp"):
            response.headers["Content-Type"] = "application/xhtml+xml; charset=utf-8"
        else:
            response.headers["Content-Type"] = "text/html; charset=utf-8"
        response._content = (
            b'<html><head><link href="/PST/resources/static/css/pst.css"></head>'
            b'<body><form method="post" action="/PST/it/pagopa_altripag.wp?action=conferma">'
            b'<input name="codice"></form>'
            b'<a href=/PST/it/pagopa_nuovarich.wp>+ Nuovo pagamento</a>'
            b'<img src=/PST/resources/cms/images/pagoPA_d0.jpg>'
            b'<a href="/PST/resources/ricevuta.pdf">Richiedi ricevuta PDF</a>'
            b'</body></html>'
        )
        return response

    monkeypatch.setattr(react_api_module.requests, "request", fake_request)

    with app.test_client() as client:
        _login(client)
        html_response = client.get(
            f"/api/v1/ui/pst/pagopa-proxy/it/pagopa_altripag.wp?iusentra_fascicolo={fascicolo.id}"
        )
        pdf_response = client.get(
            f"/api/v1/ui/pst/pagopa-proxy/resources/ricevuta.pdf?iusentra_fascicolo={fascicolo.id}"
        )
        xhtml_response = client.get(
            f"/api/v1/ui/pst/pagopa-proxy/it/pagopa_nuovarich.wp?iusentra_fascicolo={fascicolo.id}"
        )
        javascript_response = client.get(
            f"/api/v1/ui/pst/pagopa-proxy/resources/static/js/pst.js?iusentra_fascicolo={fascicolo.id}"
        )
        print_css_response = client.get(
            f"/api/v1/ui/pst/pagopa-proxy/resources/static/css/print.css?iusentra_fascicolo={fascicolo.id}"
        )
        dwr_interface_response = client.get(
            f"/api/v1/ui/pst/pagopa-proxy/dwr/interface/PagamentiTelematiciAjaxServices.js?iusentra_fascicolo={fascicolo.id}"
        )
        dwr_response = client.post(
            f"/api/v1/ui/pst/pagopa-proxy/dwr/call/plaincall/PagamentiTelematiciAjaxServices.getUfficiGiudiziari.dwr?iusentra_fascicolo={fascicolo.id}",
            data=(
                "callCount=1\n"
                f"page=%2Fapi%2Fv1%2Fui%2Fpst%2Fpagopa-proxy%2Fit%2Fpagopa_nuovarich.wp%3Fiusentra_fascicolo%3D{fascicolo.id}\n"
                "httpSessionId=\n"
            ),
            headers={
                "Content-Type": "text/plain; charset=UTF-8",
                "Referer": (
                    "http://localhost/api/v1/ui/pst/pagopa-proxy/it/pagopa_nuovarich.wp"
                    f"?iusentra_fascicolo={fascicolo.id}"
                ),
            },
        )
        dwr_response_without_content_type = client.post(
            f"/api/v1/ui/pst/pagopa-proxy/dwr/call/plaincall/__System.pageLoaded.dwr?iusentra_fascicolo={fascicolo.id}",
            data=(
                "callCount=1\n"
                f"page=%2Fapi%2Fv1%2Fui%2Fpst%2Fpagopa-proxy%2Fit%2Fpagopa_altripag.wp%3Fiusentra_fascicolo%3D{fascicolo.id}\n"
                "httpSessionId=\n"
            ),
            headers={
                "Referer": (
                    "http://localhost/api/v1/ui/pst/pagopa-proxy/it/pagopa_nuovarich.wp"
                    f"?iusentra_fascicolo={fascicolo.id}"
                )
            },
        )
        absolute_escape_response = client.get(
            f"/PST/it/pagopa_nuovarich.wp?iusentra_fascicolo={fascicolo.id}",
            follow_redirects=False,
        )

    html = html_response.get_data(as_text=True)
    assert html_response.status_code == 200
    assert html_response.headers.get("X-Frame-Options", "").upper() != "DENY"
    assert f"/api/v1/ui/pst/pagopa-proxy/resources/static/css/pst.css?iusentra_fascicolo={fascicolo.id}" in html
    assert (
        f"/api/v1/ui/pst/pagopa-proxy/it/pagopa_altripag.wp?action=conferma&amp;iusentra_fascicolo={fascicolo.id}"
        in html
    )
    assert f"/api/v1/ui/pst/pagopa-proxy/resources/ricevuta.pdf?iusentra_fascicolo={fascicolo.id}" in html
    assert f"/api/v1/ui/pst/pagopa-proxy/it/pagopa_nuovarich.wp?iusentra_fascicolo={fascicolo.id}" in html
    assert f"/api/v1/ui/pst/pagopa-proxy/resources/cms/images/pagoPA_d0.jpg?iusentra_fascicolo={fascicolo.id}" in html
    assert "function proxiedUrl(raw)" in html
    assert "attributeFilter: ['href', 'src', 'action']" in html
    assert "proxyPrefix + proxyPath + absolute.search" in html
    assert "'unsafe-eval'" in html_response.headers["Content-Security-Policy"]
    assert pdf_response.status_code == 200
    assert pdf_response.content_type == "application/pdf"
    assert pdf_response.headers["X-IUSENTRA-Fascicolo"] == fascicolo.id
    assert pdf_response.headers["X-IUSENTRA-Fascicolo-Documento"]
    assert xhtml_response.status_code == 200
    assert xhtml_response.content_type.startswith("text/html")
    assert 'src="/static/js/pagopa-prefill.js"' in xhtml_response.get_data(as_text=True)
    assert f'data-fascicolo="{fascicolo.id}"' in xhtml_response.get_data(as_text=True)
    assert (
        f"/api/v1/ui/pst/pagopa-proxy/resources/static/css/pst.css?iusentra_fascicolo={fascicolo.id}"
        in xhtml_response.get_data(as_text=True)
    )
    assert javascript_response.status_code == 200
    assert javascript_response.content_type == "application/javascript"
    assert 'return "/PST/dwr/call"' in javascript_response.get_data(as_text=True)
    assert "/api/v1/ui/pst/pagopa-proxy/dwr/call" not in javascript_response.get_data(as_text=True)
    assert print_css_response.status_code == 200
    assert print_css_response.content_type == "text/css; charset=utf-8"
    assert "Foglio di stampa PST" in print_css_response.get_data(as_text=True)
    assert "<html" not in print_css_response.get_data(as_text=True).lower()
    assert dwr_interface_response.status_code == 200
    assert (
        "PagamentiTelematiciAjaxServices._path = '/api/v1/ui/pst/pagopa-proxy/dwr';"
        in dwr_interface_response.get_data(as_text=True)
    )
    assert dwr_response.status_code == 200
    assert dwr_response_without_content_type.status_code == 200
    assert absolute_escape_response.status_code == 302
    assert absolute_escape_response.headers["Location"].endswith(
        f"/api/v1/ui/pst/pagopa-proxy/it/pagopa_nuovarich.wp?iusentra_fascicolo={fascicolo.id}"
    )
    assert calls[0][1] == "https://servizipst.giustizia.it/PST/it/pagopa_altripag.wp"
    assert calls[1][1] == "https://servizipst.giustizia.it/PST/resources/ricevuta.pdf"
    dwr_call = next(call for call in calls if call[1].endswith("PagamentiTelematiciAjaxServices.getUfficiGiudiziari.dwr"))
    assert dwr_call[1] == (
        "https://servizipst.giustizia.it/PST/dwr/call/plaincall/"
        "PagamentiTelematiciAjaxServices.getUfficiGiudiziari.dwr"
    )
    assert dwr_call[2]["headers"]["Referer"] == "https://servizipst.giustizia.it/PST/it/pagopa_nuovarich.wp"
    assert dwr_call[2]["headers"]["Origin"] == "https://servizipst.giustizia.it"
    assert dwr_call[2]["headers"]["Content-Type"] == "text/plain; charset=UTF-8"
    assert "page=%2FPST%2Fit%2Fpagopa_nuovarich.wp" in dwr_call[2]["data"].decode("utf-8")
    assert "httpSessionId=pst-test" in dwr_call[2]["data"].decode("utf-8")
    page_loaded_call = next(call for call in calls if call[1].endswith("__System.pageLoaded.dwr"))
    assert page_loaded_call[2]["headers"]["Content-Type"] == "text/plain"
    assert "page=%2FPST%2Fit%2Fpagopa_altripag.wp" in page_loaded_call[2]["data"].decode("utf-8")
    assert "httpSessionId=pst-test" in page_loaded_call[2]["data"].decode("utf-8")
    assert calls[0][2]["verify"] is not False
    assert react_api_module.PST_PAGOPA_EXTRA_CA_PATH.read_bytes() in Path(calls[0][2]["verify"]).read_bytes()
    fascicolo_aggiornato = GestioneFascicoli(
        db_path=app.config["FASCICOLI_DB"],
        documents_dir=app.config["FASCICOLI_DOCS"],
        archive_dir=app.config["FASCICOLI_ARCH"],
    ).get(fascicolo.id)
    assert fascicolo_aggiornato is not None
    ricevuta = next(doc for doc in fascicolo_aggiornato.documenti if doc.nome == "ricevuta-pagopa.pdf")
    assert ricevuta.fonte_documento == "PORTALE_TELEMATICO"
    assert ricevuta.classificazione_portale == "RICEVUTA_PAGOPA"
    assert "PagoPA" in ricevuta.tags



def test_react_fascicoli_suite_completa_route_componenti_e_lex():
    app_source = Path("frontend/src/App.tsx").read_text(encoding="utf-8")
    page_source = Path("frontend/src/components/FascicoliPage.tsx").read_text(encoding="utf-8")
    data_source = Path("frontend/src/fascicoliData.ts").read_text(encoding="utf-8")
    css = Path("frontend/src/components/FascicoliPage.css").read_text(encoding="utf-8")
    floating_lex = Path("frontend/src/components/FloatingLex.tsx").read_text(encoding="utf-8")
    bridge = Path("web/services/react_fascicoli_bridge.py").read_text(encoding="utf-8")

    assert "/fascicoli" in app_source
    assert "/fascicoli/nuovo" in app_source
    assert "/fascicoli/archivio" in app_source
    assert "isFascicoliPage?<FascicoliPage" in app_source
    for name in ("FascicoliListPage", "ArchivePage", "FascicoloFormPage", "DetailPage", "QuadroPage", "ExportPage"):
        assert name in page_source
    for endpoint in ("/api/v1/ui/fascicoli", "/api/v1/ui/fascicoli/archivio", "/api/v1/ui/fascicoli/export"):
        assert endpoint in data_source
    assert "/api/v1/ui/fascicoli/${encodeURIComponent(id)}/pagamenti/${kind}" in data_source
    assert "updateFascicoloPayment" in data_source
    assert "EconomicPaymentCell" in page_source
    assert "EconomicEditorPanel row={f}" in page_source
    assert "Riepilogo controllo" in page_source
    assert "Proforma da preparare" in page_source
    assert "Importo o fonte economica letta dal fascicolo: verifica se emettere la proforma." in page_source
    assert "remainingActions.slice(0, 5)" in page_source
    assert "Presidio del deposito" in page_source
    assert "Controlli prioritari" in page_source
    assert "prossimaAzione" not in page_source
    assert "EconomicTotalSummary" not in page_source
    assert "Totale registrato" not in page_source
    assert "Stato fascicolo" in page_source
    assert "Solo controllo economico da completare" in page_source
    assert ".iu-fas-table--economic" in css
    assert ".iu-fas-table--economic td.iu-fas-economic-matrix{display:table-cell;overflow:visible}" in css
    assert ".iu-fas-economic-matrix{display:grid" not in css
    assert ".iu-fas-economic-editor{display:grid;gap:10px;width:min(100%,calc(100vw - 400px));max-width:100%" in css
    assert ".iu-fas-economic-edit-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr))" in css
    assert ".iu-fas-economic-control-modal__editor{min-height:0;overflow:auto" in css
    assert ".iu-fas-economic-cell__details" in css
    for service_action in ("/documenti/carica", "/documenti/importa-portale", "/attivita/aggiungi", "/definisci", "/archivia", "/ripristina"):
        assert service_action in bridge
    assert "Vista classica" not in page_source
    assert "kind: 'quadro'" in page_source
    assert "rawPath.startsWith('/app-v2/fascicoli')" in page_source
    assert "parts[1] === 'quadro'" in page_source
    assert "quadroHref" in page_source
    assert "fascicolo-quadro" in page_source
    assert "operationalHref}/copertina" in page_source
    assert "<details ref={detailsRef} id={id} open={actualOpen}" in page_source
    assert "onToggle={(event) =>" in page_source
    assert 'className="iu-fas-detail-section" open' not in page_source
    assert "Quadro fascicolo" in page_source
    # Dal 10/11/2026 il presidio si raggiunge dalla sezione «7. Deposito» della barra, non da un pulsante in testata.
    assert '<Button href="#presidio-fascicolo">' not in page_source
    assert "<SezioneFascicolo id=\"sezione-deposito\"" in page_source
    assert 'secondaryHref={quadroHref}' in page_source
    assert 'id="uffici-competenti" title="Uffici giudiziari per Comune"' in page_source
    assert "FascicoloUfficiCompetentiPanel" in page_source
    assert "splitOfficeComuneQuery" in page_source
    assert "normaliseStudioRuntimeResult" in page_source
    assert "/api/v1/ui/strumenti-legali/uffici_competenti" in page_source
    assert "{SEZIONI_FASCICOLO.map((sezione) => <a key={sezione.id} href={`#${sezione.id}`}" in page_source
    assert 'id="documenti" title="Documenti e atti"' in page_source
    assert 'id="editor-professionale" title="Editor professionale e compilatore atti"' not in page_source
    assert "_fatturapa_item" in bridge
    assert "FatturaPA / SDI" in bridge
    assert "Agenzia Entrate" in bridge
    assert '<DetailSection id="documenti" title="Documenti e atti"' in page_source
    assert 'label="Compilatore atti"' in page_source
    assert "LexIndexingPanel" in page_source
    assert "editorWorkspaceHref" not in page_source
    assert "<a href={editorWorkspaceHref}><PencilLine size={15}/> Editor professionale</a>" not in page_source
    assert "<span>Analisi Lex AI</span>" not in page_source
    assert "Compilatore atti" in page_source
    assert "Editor professionale e compilatore atti" not in page_source
    assert "PdfPreviewModal" in page_source
    assert "DocumentUploadWorkspace" in page_source
    assert "classificazione_modalita" in page_source
    assert 'name="files"' in page_source
    assert "PortalImportForm" not in page_source
    assert "Importa dal portale" not in page_source
    assert "iu-fas-doc-workspace__portal" not in css
    assert "iu-fas-confirm-modal" in page_source
    assert "window.confirm" not in page_source
    assert "deleteHref" in data_source
    assert '"deleteHref": f"/fascicoli/{fid}/elimina"' in bridge
    assert 'title="Elimina fascicolo"' in page_source
    assert "handleFascicoloDeleted" in page_source
    assert "onDeleted={handleFascicoloDeleted}" in page_source
    assert "Apri nel lettore interno" in page_source
    assert 'title="Apri la firma digitale del documento"' in page_source
    assert 'title="Apri l’editor del documento"' in page_source
    assert "onPreview={setPreviewDoc}" in page_source
    assert "onDone={refreshDetail}" in page_source
    assert "'X-Requested-With': 'XMLHttpRequest'" in page_source
    assert "/template-atti/catalogo?id_fascicolo=" in page_source
    assert "Dati aggiornati - ${data.source}" not in page_source
    assert 'title="Soggetti e parti"' in page_source
    assert 'title="Comunicazioni, PEC e notifica"' in page_source
    assert 'title="Servizi telematici"' in page_source
    assert "FascicoloGuardrailsPanel" in page_source
    assert "data.guardrails" in page_source
    assert "Presidio apertura fascicolo" in page_source
    assert "FascicoloFormGuardrails" in data_source
    assert "guardrails: guardrails ?" in data_source
    assert "_new_fascicolo_guardrails" in bridge
    assert "_deposit_channel_for_type" in bridge
    assert "PDP_PENALE" in bridge
    assert "PAT_AMMINISTRATIVO" in bridge
    assert "PTT_TRIBUTARIO" in bridge
    # Cronologia unica dal 10/11/2026: attività processuali e avanzamento nello stesso pannello.
    assert 'title="Cronologia della pratica"' in page_source
    assert '<span id="avanzamento" className="iu-fas-anchor-alias" aria-hidden="true"/>' in page_source
    assert "Conformità" in page_source
    assert "fascicolo-top" in page_source
    assert "iu-fas-compliance-toggle" in page_source
    assert 'name="next"' in page_source
    assert "context=\"fascicoli\"" in page_source
    assert ("/lex" + "?context=fascicolo") not in page_source
    assert ("/lex" + "?context=fascicoli") not in page_source
    assert "IUSENTRA_LEX_CONTEXT" in floating_lex
    assert "iusentra:lex-context" in floating_lex
    assert "return null" in floating_lex
    assert ".iu-fascicoli-page" in css
    assert ".iu-fascicolo-detail-page" in css
    assert ".iu-fascicolo-form-page" in css
    assert ".iu-fas-export-page" in css
    assert ".iu-fas-back-top" in css
    assert ".iu-fas-detail-section__summary" in css
    assert ".iu-fas-smart-board" in css
    assert ".iu-fas-ai-board" in css
    assert ".iu-fas-office-lookup" in css
    assert ".iu-fas-office-window" in css
    assert ".iu-fas-office-card__contacts" in css
    assert ".iu-fas-command-bar" in css
    assert ".iu-fas-preview-modal" in css
    assert "Lettore documento" in page_source
    assert "function mobilePreviewUrl" in page_source
    assert "parsed.searchParams.set('viewer', 'mobile')" in page_source
    # Il lettore mostra il documento attivo, che dopo un cambio di versione o di
    # allegato non e' piu' quello aperto all'inizio: l'anteprima mobile si
    # calcola su quello, non su `preview.url`.
    assert "const mobileUrl = preview.mobileUrl || mobilePreviewUrl(activeUrl)" in page_source
    assert "const viewerUrl = mobileUrl || activeUrl" in page_source
    assert ".iu-fas-preview-modal__title" in css
    assert ".iu-fas-preview-modal__box nav a,.iu-fas-preview-modal__box nav button" in css
    assert "const PAGOPA_PST_URL = 'https://servizipst.giustizia.it/PST/it/pagopa_altripag.wp'" in page_source
    assert "const PAGOPA_PST_NEW_PAYMENT_URL = 'https://servizipst.giustizia.it/PST/it/pagopa_nuovarich.wp'" in page_source
    assert "const PAGOPA_PROXY_URL = '/api/v1/ui/pst/pagopa-proxy/it/pagopa_altripag.wp'" in page_source
    assert "const PAGOPA_PROXY_NEW_PAYMENT_URL = '/api/v1/ui/pst/pagopa-proxy/it/pagopa_nuovarich.wp'" in page_source
    assert "const PAGOPA_LOGO_URL = '/static/react/pagopa-removebg-preview.png'" in page_source
    assert "PAGOPA_GIUSTIZIA_URL" not in page_source
    assert "function quickPanelRegistroPortaleHref" in page_source
    assert "function quickPanelPstProfile" in page_source
    assert "query.set('fascicolo_id', item.id)" in page_source
    assert "query.set('mode', 'update_existing')" in page_source
    assert "query.set('numero', String(item.rgNumber))" in page_source
    assert "query.set('ufficio', item.court)" in page_source
    assert "query.set('schema', profile.schema)" in page_source
    assert "query.set('tabella_ministeriale', profile.tabellaMinisteriale)" in page_source
    assert "query.set('servizio_pst_preferito', profile.servizioPstPreferito)" in page_source
    assert "query.set('registro_portale', profile.registroPortale)" in page_source
    assert "query.set('auto_pst_test', '1')" in page_source
    assert "return `/portali/pst/acquisizione${suffix ? `?${suffix}` : ''}#wizard-acquisizione`" in page_source
    assert "const registroPortaleHref = quickPanelRegistroPortaleHref(item)" in page_source
    assert "const pagoPaHref = quickPanelFascicoloActionHref(item, 'pagopa', 'nuovo')" in page_source
    assert "const depositoSelectionHref = quickPanelFascicoloActionHref(item, 'selezione_documenti', 'deposito')" in page_source
    assert "const notificationSelectionHref = quickPanelFascicoloActionHref(item, 'selezione_documenti', 'notifica')" in page_source
    assert "href={registroPortaleHref}" in page_source
    assert "href={pagoPaHref}" in page_source
    assert "href={depositoSelectionHref}" in page_source
    assert "href={notificationSelectionHref}" in page_source
    assert "quickPanelPoliswebHref" not in page_source
    assert "href={poliswebHref}" not in page_source
    assert "params.get('selezione_documenti')" in page_source
    assert "setDocumentFlowMode(requested)" in page_source
    assert "window.history.replaceState(null, '', nextUrl)" in page_source
    assert "selezione_documenti=deposito" not in page_source
    assert "notifiche-legali?id_fascicolo=${encodeURIComponent(item.id)}&fase=notifica#notifica" not in page_source
    assert "function EmbeddedRecordModal" in page_source
    assert "function RecordOverlayButton" in page_source
    assert "function PagoPaActionButton" in page_source
    assert "pagoPaEmbeddedHref" in page_source
    assert "externalHref: PAGOPA_PST_NEW_PAYMENT_URL" in page_source
    assert "src={record.href}" in page_source
    assert "onLoad={isPagoPa ? runPagoPaPrefill : undefined}" in page_source
    assert "sandbox={isPagoPa ?" in page_source
    assert "allow-same-origin allow-forms allow-scripts allow-popups" in page_source
    assert "referrerPolicy={isPagoPa ? 'same-origin' : undefined}" in page_source
    assert "Visualizza cliente nel fascicolo" in page_source
    assert "Visualizza soggetti e parti nel fascicolo" in page_source
    assert "Nuovo pagamento PagoPA PST" in page_source
    assert "senza inviare nulla" in page_source
    assert "Apri fuori" in page_source
    assert Path("frontend/public/pagopa-removebg-preview.png").exists()
    assert ".iu-fas-pagopa-button" in css
    assert ".iu-fas-quick-panel{position:fixed" in css
    assert "max-height:calc(100vh - 16px)" in css
    assert "overscroll-behavior:contain" in css
    assert ".iu-fas-embedded-modal" in css
    assert ".iu-fas-embedded-modal--fullscreen" in css
    assert ".iu-fas-pagopa-prefill" in css
    assert ".iu-fas-pagopa-proxy-note" in css
    assert ".iu-fas-editor-board" in css
    assert ".iu-fas-action-stack .iu-fas-post" in css
    assert ".iu-fas-compliance-toggle" in css
    assert ".iu-fascicolo-quadro-page" in css
    assert ".iu-fas-quadro-axis" in css
    assert ".iu-fas-quadro-kpis" in css
    assert ".iu-fas-quadro-grid .iu-fas-quadro-axis#economico{order:2}" in css
    assert ".iu-fas-quadro-grid .iu-fas-quadro-axis#documenti{order:4}" in css
    assert ".iu-fas-quadro-grid .iu-fas-quadro-axis#soggetti{order:5}" in css
    assert ".iu-fas-quadro-grid .iu-fas-quadro-axis#conformita{order:8}" in css
    assert "@media(max-width:760px)" in css


def test_react_fascicoli_detail_nav_lessico_e_referente_studio_presidiati():
    app_source = Path("frontend/src/App.tsx").read_text(encoding="utf-8")
    page_source = Path("frontend/src/components/FascicoliPage.tsx").read_text(encoding="utf-8")
    css = Path("frontend/src/components/FascicoliPage.css").read_text(encoding="utf-8")
    base = Path("web/templates/base.html").read_text(encoding="utf-8")
    bridge = Path("web/services/react_fascicoli_bridge.py").read_text(encoding="utf-8")

    assert "Lex - Assistente Legale" not in app_source
    assert "Lex – Assistente Legale" not in base
    assert "false and g.utente_corrente" not in base
    assert "_lead_lawyer_label" in bridge
    assert "_next_hearing_value" in bridge
    assert "_closure_date_value" in bridge
    assert 'className="iu-fas-detail-section" open' not in page_source
    assert "Presidio del deposito" in page_source
    assert ".iu-fas-action-stack .iu-fas-post" in css
    assert ".iu-fas-smart-board" in css


def test_react_fascicoli_api_suite_richiede_auth(tmp_path: Path):
    app = _app(tmp_path)
    client = app.test_client()

    assert client.get("/api/v1/ui/fascicoli").status_code == 401
    assert client.get("/api/v1/ui/fascicoli/archivio").status_code == 401
    assert client.get("/api/v1/ui/fascicoli/nuovo").status_code == 401
    assert client.get("/api/v1/ui/fascicoli/export").status_code == 401
    assert client.post(
        "/api/v1/ui/fascicoli/fascicolo-demo/pagamenti/contributo_unificato",
        json={"status": "pagato"},
    ).status_code == 401


def test_react_fascicolo_documenti_ajax_non_ricarica_e_cancella_senza_confirm_nativo(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)
    fascicoli = GestioneFascicoli(
        db_path=app.config["FASCICOLI_DB"],
        documents_dir=app.config["FASCICOLI_DOCS"],
        archive_dir=app.config["FASCICOLI_ARCH"],
    )
    fascicolo = fascicoli.nuovo("Opposizione decreto", TipoFascicolo.CIVILE)
    documento = fascicoli.aggiungi_documento(
        fascicolo.id,
        "bozza.txt",
        TipoDocumento.ATTO_GIUDIZIARIO,
        b"bozza documento",
    )
    telematico = TelematicoWorkflowRepository(app.config["TELEMATICO_DB"])
    try:
        telematico.upsert_case(
            practice_id=fascicolo.id,
            channel_family="ministero",
            service_code="polisweb_consultazione",
            office_name="Tribunale di Torino",
            register_type="CC",
            register_number="3950",
            register_year=2026,
            subject_name="Parte",
            counsel_name="Avv. Demo",
            counsel_cf="DMEAVV00A00H501Z",
        )
    finally:
        telematico.close()
    headers = {"X-Requested-With": "XMLHttpRequest", "Accept": "application/json"}
    with app.test_client() as client:
        _login(client)
        upload = client.post(
            f"/fascicoli/{fascicolo.id}/documenti/carica",
            data={
                "file": (io.BytesIO(b"nuovo documento"), "nuovo-documento.txt"),
                "tipo_doc": TipoDocumento.ATTO_GIUDIZIARIO.value,
                "note": "caricamento ajax",
            },
            content_type="multipart/form-data",
            headers=headers,
        )
        reloaded_after_upload = GestioneFascicoli(
            db_path=app.config["FASCICOLI_DB"],
            documents_dir=app.config["FASCICOLI_DOCS"],
            archive_dir=app.config["FASCICOLI_ARCH"],
        ).get(fascicolo.id)
        upload_marker = reloaded_after_upload.pagamenti["_presidio_documentale"]
        assert upload_marker["status"] == "stale"
        assert upload_marker["reason"] == "nuovo_documento_fascicolo"
        multi_auto = client.post(
            f"/fascicoli/{fascicolo.id}/documenti/carica",
            data={
                "files": [
                    (io.BytesIO(b"procura alle liti"), "procura-speciale.pdf"),
                    (io.BytesIO(b"sentenza tribunale"), "sentenza-tribunale.pdf"),
                ],
                "classificazione_modalita": "auto",
            },
            content_type="multipart/form-data",
            headers=headers,
        )
        multi_manuale = client.post(
            f"/fascicoli/{fascicolo.id}/documenti/carica",
            data={
                "files": [
                    (io.BytesIO(b"contenuto generico"), "file-generico-1.bin"),
                    (io.BytesIO(b"contenuto generico"), "file-generico-2.bin"),
                ],
                "classificazione_modalita": "manuale",
                "tipo_doc_0": TipoDocumento.MEMORIA.value,
                "tipo_doc_1": TipoDocumento.CONTRATTO.value,
            },
            content_type="multipart/form-data",
            headers=headers,
        )
        delete_doc = client.post(
            f"/fascicoli/{fascicolo.id}/documenti/{documento.id}/elimina",
            headers=headers,
        )

    assert upload.status_code == 200
    assert upload.is_json
    assert upload.get_json()["ok"] is True
    assert upload.get_json()["redirect_url"].endswith("#documenti")
    assert multi_auto.status_code == 200
    assert multi_auto.is_json
    assert len(multi_auto.get_json()["documenti_id"]) == 2
    assert multi_manuale.status_code == 200
    assert multi_manuale.is_json
    assert len(multi_manuale.get_json()["documenti_id"]) == 2
    fascicolo_aggiornato = GestioneFascicoli(
        db_path=app.config["FASCICOLI_DB"],
        documents_dir=app.config["FASCICOLI_DOCS"],
        archive_dir=app.config["FASCICOLI_ARCH"],
    ).get(fascicolo.id)
    assert fascicolo_aggiornato is not None
    docs_by_name = {doc.nome: doc for doc in fascicolo_aggiornato.documenti}
    assert docs_by_name["nuovo-documento.txt"].tipo == TipoDocumento.ATTO_GIUDIZIARIO
    assert docs_by_name["procura-speciale.pdf"].tipo == TipoDocumento.PROCURA
    assert docs_by_name["sentenza-tribunale.pdf"].tipo == TipoDocumento.SENTENZA
    assert docs_by_name["file-generico-1.bin"].tipo == TipoDocumento.MEMORIA
    assert docs_by_name["file-generico-2.bin"].tipo == TipoDocumento.CONTRATTO
    assert delete_doc.status_code == 200
    assert delete_doc.is_json
    assert delete_doc.get_json()["ok"] is True
    with app.test_client() as client:
        _login(client)
        delete_fascicolo = client.post(
            f"/fascicoli/{fascicolo.id}/elimina",
            headers=headers,
        )
    assert delete_fascicolo.status_code == 200
    assert delete_fascicolo.is_json
    assert delete_fascicolo.get_json()["ok"] is True
    assert delete_fascicolo.get_json()["redirect_url"] == "/fascicoli"
    telematico = TelematicoWorkflowRepository(app.config["TELEMATICO_DB"])
    try:
        assert telematico.list_cases(practice_id=fascicolo.id) == []
    finally:
        telematico.close()


def test_conversione_pdfa_preserva_documenti_portale_e_riallinea_metadati(tmp_path: Path, monkeypatch):
    from pct import validazione

    app = _app(tmp_path)
    _crea_operatore(app)
    fascicoli = GestioneFascicoli(
        db_path=app.config["FASCICOLI_DB"],
        documents_dir=app.config["FASCICOLI_DOCS"],
        archive_dir=app.config["FASCICOLI_ARCH"],
    )
    fascicolo = fascicoli.nuovo("Conversione controllata", TipoFascicolo.CIVILE)
    portal_bytes = b"%PDF-1.4 documento portale"
    editable_bytes = b"%PDF-1.4 documento studio"
    # La conversione si accetta solo se il risultato dichiara PDF/A nei metadati XMP (pdfaid).
    converted_bytes = b"%PDF-1.7 documento <pdfaid:part>2</pdfaid:part><pdfaid:conformance>B</pdfaid:conformance>"
    portal_doc = fascicoli.aggiungi_documento(
        fascicolo.id,
        "provvedimento.pdf",
        TipoDocumento.SENTENZA,
        portal_bytes,
        fonte_documento="PORTALE_TELEMATICO",
    )
    editable_doc = fascicoli.aggiungi_documento(
        fascicolo.id,
        "memoria.pdf",
        TipoDocumento.MEMORIA,
        editable_bytes,
        fonte_documento="CARICAMENTO_STUDIO",
    )
    calls = {"count": 0}

    def fake_convert(path: str):
        calls["count"] += 1
        Path(path).write_bytes(converted_bytes)
        return {"ok": True, "percorso": path, "messaggio": "Conversione completata."}

    monkeypatch.setattr(validazione, "converti_pdfa", fake_convert)
    headers = {"X-Requested-With": "XMLHttpRequest", "Accept": "application/json"}
    with app.test_client() as client:
        _login(client)
        blocked = client.post(
            f"/fascicoli/{fascicolo.id}/documenti/{portal_doc.id}/converti-pdfa",
            headers=headers,
        )
        converted = client.post(
            f"/fascicoli/{fascicolo.id}/documenti/{editable_doc.id}/converti-pdfa",
            headers=headers,
        )

    assert blocked.status_code == 400
    assert "conservato nella forma ricevuta" in blocked.get_json()["messaggio"]
    assert converted.status_code == 200
    assert calls["count"] == 1
    reloaded = GestioneFascicoli(
        db_path=app.config["FASCICOLI_DB"],
        documents_dir=app.config["FASCICOLI_DOCS"],
        archive_dir=app.config["FASCICOLI_ARCH"],
    )
    current = reloaded.get(fascicolo.id)
    portal_after = next(doc for doc in current.documenti if doc.id == portal_doc.id)
    editable_after = next(doc for doc in current.documenti if doc.id == editable_doc.id)
    assert reloaded.percorso_documento(fascicolo.id, portal_after.id).read_bytes() == portal_bytes
    assert reloaded.percorso_documento(fascicolo.id, editable_after.id).read_bytes() == converted_bytes
    assert editable_after.hash_sha256 == hashlib.sha256(converted_bytes).hexdigest()
    assert editable_after.hash_contenuto_sha256 == hashlib.sha256(converted_bytes).hexdigest()
    assert editable_after.dimensione_bytes == len(converted_bytes)
    assert editable_after.versioni[-1].hash_sha256 == hashlib.sha256(editable_bytes).hexdigest()
    assert (reloaded.documents_dir / editable_after.versioni[-1].percorso).read_bytes() == editable_bytes
    assert "PDF/A-2B" in editable_after.tags


def test_react_fascicoli_api_suite_usa_repository_reali(tmp_path: Path):
    app = _app(tmp_path)
    client = app.test_client()
    today = date.today()

    cliente = GestioneClienti(db_path=app.config["CLIENTI_DB"]).nuovo(
        TipoCliente.PERSONA_FISICA,
        nome="Marco",
        cognome="Moscato",
    )
    fascicoli = GestioneFascicoli(
        db_path=app.config["FASCICOLI_DB"],
        documents_dir=app.config["FASCICOLI_DOCS"],
        archive_dir=app.config["FASCICOLI_ARCH"],
    )
    fascicolo = fascicoli.nuovo(
        "Appello civile",
        TipoFascicolo.CIVILE,
        id_cliente=cliente.id,
        nome_cliente=cliente.nome_completo,
        controparte="Zurich Ass.ni",
        tribunale="Corte d'Appello di Milano",
        numero_rg="001",
        anno_rg=today.year,
    )
    fascicolo = fascicoli.aggiorna(
        fascicolo.id,
        source="PST",
        source_external_id=f"0580010:001:{today.year}:RG",
        sync_status="SINCRONIZZATO",
        source_snapshot={
            "portale": "PST",
            "external_id": f"0580010:001:{today.year}:RG",
            "numero": "001",
            "anno": today.year,
            "ufficio_nome": "Corte d'Appello di Milano",
            "ufficio_codice": "0580010",
            "procedimento": "Contenzioso civile",
            "stato": "Pendente",
            "oggetto": "Appello civile",
            "parti": ["Moscato Marco"],
            "controparti": ["Zurich Ass.ni"],
            "counts": {"parti": 2, "documenti": 3, "depositi": 1, "eventi": 2},
        },
    )
    soggetti = GestioneSoggetti(app.config["SOGGETTI_DB"], app.config["SOGGETTI_PARTI_DB"])
    controparte = soggetti.crea(
        TipoSoggetto.PERSONA_GIURIDICA,
        ragione_sociale="Zurich Ass.ni",
        partita_iva="12345678901",
    )
    soggetti.aggiungi_parte(fascicolo.id, controparte.id, RuoloSoggetto.CONTROPARTE)
    GestioneScadenziario(db_path=app.config["SCADENZIARIO_DB"]).nuova(
        "Deposito comparsa conclusionale",
        TipoTermine.DEPOSITO_MEMORIA,
        (today + timedelta(days=10)).isoformat(),
        id_fascicolo=fascicolo.id,
    )
    preventivo = GestionePreventivi(app.config["PREVENTIVI_DB"]).crea_preventivo(
        cliente.id,
        "Istanza sospensione esecuzione",
        [VocePreventivo(descrizione="Studio e deposito", importo=1000.0)],
        tipo_procedimento="Istanza di sospensione dell'esecuzione ex art. 373 c.p.c.",
        id_pratica="sospensione_esecuzione_appello",
        area_pratica="procedimenti_speciali_sommari",
        codice_oggetto_pst="014001",
    )

    list_response = client.get("/api/v1/ui/fascicoli", headers={"X-API-Key": "react-test-key"})
    detail_response = client.get(f"/api/v1/ui/fascicoli/{fascicolo.id}", headers={"X-API-Key": "react-test-key"})
    missing_response = client.get("/api/v1/ui/fascicoli/fascicolo-non-presente", headers={"X-API-Key": "react-test-key"})
    missing_include_all_response = client.get(
        "/api/v1/ui/fascicoli/fascicolo-non-presente?include=all",
        headers={"X-API-Key": "react-test-key"},
    )
    alias_detail_response = client.get("/api/v1/ui/fascicoli/001", headers={"X-API-Key": "react-test-key"})
    form_response = client.get(f"/api/v1/ui/fascicoli/{fascicolo.id}/modifica", headers={"X-API-Key": "react-test-key"})
    new_form_response = client.get(
        "/api/v1/ui/fascicoli/nuovo",
        query_string={"tipo": "PENALE"},
        headers={"X-API-Key": "react-test-key"},
    )
    source_form_response = client.get(
        "/api/v1/ui/fascicoli/nuovo",
        query_string={"source_preventivo": preventivo.id},
        headers={"X-API-Key": "react-test-key"},
    )
    export_response = client.get("/api/v1/ui/fascicoli/export", headers={"X-API-Key": "react-test-key"})
    payments_only_response = client.get(
        "/api/v1/ui/fascicoli",
        query_string={"payments_only": "1"},
        headers={"X-API-Key": "react-test-key"},
    )
    payment_blank_response = client.post(
        f"/api/v1/ui/fascicoli/{fascicolo.id}/pagamenti/contributo_unificato",
        json={
            "status": "pagato",
            "importo": "",
            "dataPagamento": "2026-06-09",
            "metodo": "F24",
            "note": "Versamento senza importo ancora indicato",
        },
        headers={"X-API-Key": "react-test-key"},
    )
    payment_negative_response = client.post(
        f"/api/v1/ui/fascicoli/{fascicolo.id}/pagamenti/fondo_spese",
        json={"status": "pagato", "importo": "-1"},
        headers={"X-API-Key": "react-test-key"},
    )
    updated_list_response = client.get("/api/v1/ui/fascicoli", headers={"X-API-Key": "react-test-key"})

    payload = list_response.get_json()
    detail = detail_response.get_json()
    alias_detail = alias_detail_response.get_json()
    form = form_response.get_json()
    new_form = new_form_response.get_json()
    source_form = source_form_response.get_json()
    export_payload = export_response.get_json()
    payments_only_payload = payments_only_response.get_json()
    payment_blank_payload = payment_blank_response.get_json()
    payment_negative_payload = payment_negative_response.get_json()
    updated_payload = updated_list_response.get_json()

    assert list_response.status_code == 200
    assert missing_response.status_code == 404
    assert missing_response.get_json()["notFound"] is True
    assert missing_include_all_response.status_code == 200
    assert missing_include_all_response.get_json()["notFound"] is True
    assert detail_response.status_code == 200
    assert alias_detail_response.status_code == 200
    assert form_response.status_code == 200
    assert new_form_response.status_code == 200
    assert source_form_response.status_code == 200
    assert export_response.status_code == 200
    assert payments_only_response.status_code == 200
    assert payment_blank_response.status_code == 200
    assert payment_negative_response.status_code == 400
    assert updated_list_response.status_code == 200
    assert payload["source"] == "repository_reali"
    assert payload["contracts"]["mock_fallback"] is False
    assert payload["contracts"]["read_only"] is True
    assert payload["summary"]["total"] >= 1
    assert any(item["title"] == "Appello civile" for item in payload["items"])
    row = next(item for item in payload["items"] if item["title"] == "Appello civile")
    assert row["href"] == f"/fascicoli/{fascicolo.id}"
    assert row["editHref"] == f"/fascicoli/{fascicolo.id}/modifica"
    assert row["deleteHref"] == f"/fascicoli/{fascicolo.id}/elimina"
    assert not row["href"].startswith("/app-v2/")
    assert row["paymentSummary"]["stato"] == "da_presidiare"
    assert row["paymentSummary"]["items"]["contributo_unificato"]["status"] == "da_registrare"
    assert row["paymentSummary"]["items"]["contributo_unificato"]["importo"] is None
    assert row["paymentSummary"]["items"]["spese_esborsi"]["status"] == "non_previsto"
    assert row["paymentSummary"]["items"]["fondo_spese"]["status"] == "non_previsto"
    assert row["paymentSummary"]["items"]["fondo_spese"]["label"] == "Fondo spese"
    assert row["paymentSummary"]["items"]["spese_esborsi"]["label"] == "Spese/esborsi"
    assert row["paymentSummary"]["items"]["liquidazione_giudice"]["status"] == "non_previsto"
    assert row["paymentSummary"]["items"]["parcella"]["status"] == "da_emettere"
    assert any(item["id"] == fascicolo.id for item in payments_only_payload["items"])
    assert payment_blank_payload["ok"] is True
    assert payment_blank_payload["payment"]["status"] == "pagato"
    assert payment_blank_payload["payment"]["importo"] is None
    assert payment_blank_payload["payment"]["dataPagamento"] == "09/06/2026"
    assert payment_blank_payload["paymentSummary"]["items"]["contributo_unificato"]["status"] == "pagato"
    assert payment_negative_payload["errors"]["importo"] == "L'importo non può essere negativo."
    updated_row = next(item for item in updated_payload["items"] if item["id"] == fascicolo.id)
    assert updated_row["paymentSummary"]["items"]["contributo_unificato"]["status"] == "pagato"
    assert updated_row["paymentSummary"]["items"]["contributo_unificato"]["importo"] is None
    fascicolo_salvato = GestioneFascicoli(
        db_path=app.config["FASCICOLI_DB"],
        documents_dir=app.config["FASCICOLI_DOCS"],
        archive_dir=app.config["FASCICOLI_ARCH"],
    ).get(fascicolo.id)
    assert fascicolo_salvato is not None
    assert fascicolo_salvato.pagamenti["contributo_unificato"]["importo"] is None
    assert fascicolo_salvato.pagamenti["contributo_unificato"]["status"] == "pagato"
    assert detail["fascicolo"]["title"] == "Appello civile"
    assert detail["fascicolo"]["sourceSnapshot"]["portale"] == "PST"
    assert detail["fascicolo"]["sourceSnapshot"]["counts"]["documenti"] == 3
    assert any(item["label"] == "Dati letti dal portale" and "documenti 3" in item["value"] for item in detail["profile"])
    assert alias_detail["fascicolo"]["id"] == fascicolo.id
    assert detail["signature"]["visibleSignatureMode"] == "laterale"
    assert "visibleSignaturePlace" in detail["signature"]
    assert detail["signature"]["visibleSignatureDatetimeMode"] == "data_ora"
    assert any(party["name"] == "Zurich Ass.ni" and party["role"] == "Controparte" for party in detail["parties"])
    assert not any(party["name"] == "Moscato Marco" for party in detail["parties"])
    assert any(item["label"] == "Parti" and item["value"] == f"{len(detail['parties'])} soggetti" for item in detail["quality"])
    fatturapa = next(item for item in detail["economics"] if item["id"] == "fatturapa")
    assert fatturapa["value"] == "Da creare"
    assert fatturapa["href"] == f"/fatturazione/nuova?id_fascicolo={fascicolo.id}"
    assert "Agenzia Entrate" in fatturapa["note"]
    assert detail["actions"]["uploadDocument"].endswith("/documenti/carica")
    assert form["mode"] == "edit"
    assert form["detailHref"] == f"/fascicoli/{fascicolo.id}"
    assert form["backHref"] == f"/fascicoli/{fascicolo.id}"
    assert form["studio"]["leadLawyer"] == "Avv. Refactor"
    assert form["fascicolo"]["leadLawyer"] == "Avv. Refactor"
    assert form["guardrails"]["channel"] == "PCT_TELEMATICO"
    assert form["guardrails"]["requiredOpeningFields"] == ["titolo", "tipo", "oggetto", "autorità giudiziaria", "controparte"]
    # FAS-13: il form non porta l'intero registro uffici, solo il collegamento alla ricerca.
    assert new_form["judicialOffices"] == []
    assert new_form["judicialOfficesSearch"] == "/api/v1/ui/uffici-giudiziari/opzioni"
    assert "subjects" in new_form
    assert new_form["guardrails"]["channel"] == "PDP_PENALE"
    assert new_form["guardrails"]["channelLabel"] == "PDP Penale"
    assert new_form["guardrails"]["warnings"][0]["code"] == "DOCUMENTI_PREDEPOSITO_DOPO_CREAZIONE"
    assert source_form["fascicolo"]["practiceId"] == "sospensione_esecuzione_appello"
    assert source_form["fascicolo"]["codiceOggettoPst"] == "014001"
    assert source_form["fascicolo"]["fonteCodiceOggetto"] == "PST_XSD"
    assert export_payload["formats"][0]["href"] == "/fascicoli/export.pdf"
    # I campi dichiarati sono le colonne reali dell'export; le voci economiche hanno il loro CSV (verifica visiva 02/11/2026).
    assert not any(field["key"] == "contributo_unificato_stato" for field in export_payload["fields"])
    assert any(preset["href"] == "/export/fascicoli.csv" for preset in export_payload["presets"])
    assert not any(field["key"] == "totale_registrato" for field in export_payload["fields"])
    assert export_payload["presets"][-1]["href"] == "/fascicoli/archivio"


def test_react_fascicoli_presidio_economico_non_impone_proforma_definito(tmp_path: Path):
    app = _app(tmp_path)
    client = app.test_client()
    cliente = GestioneClienti(db_path=app.config["CLIENTI_DB"]).nuovo(
        TipoCliente.PERSONA_FISICA,
        nome="Ada",
        cognome="Tescione",
    )
    fascicoli = GestioneFascicoli(
        db_path=app.config["FASCICOLI_DB"],
        documents_dir=app.config["FASCICOLI_DOCS"],
        archive_dir=app.config["FASCICOLI_ARCH"],
    )
    fascicolo = fascicoli.nuovo(
        "Tescione II c. MIM",
        TipoFascicolo.LAVORO,
        id_cliente=cliente.id,
        nome_cliente=cliente.nome_completo,
        numero_rg="1477",
        anno_rg=2026,
        oggetto="222050 - Retribuzione",
        compenso_pattuito=376.46,
    )
    fascicoli.aggiorna(
        fascicolo.id,
        stato=StatoFascicolo.DEFINITO,
        data_chiusura="2026-06-15",
    )

    response = client.post(
        "/api/v1/ui/fascicoli/presidio-economico/proforme",
        json={"limit": 100, "fascicolo_ids": [fascicolo.id]},
        headers={"X-API-Key": "react-test-key"},
    )
    duplicate_response = client.post(
        "/api/v1/ui/fascicoli/presidio-economico/proforme",
        json={"limit": 100, "fascicolo_ids": [fascicolo.id]},
        headers={"X-API-Key": "react-test-key"},
    )
    list_response = client.get(
        "/api/v1/ui/fascicoli",
        query_string={"view": "economica", "page_size": 25},
        headers={"X-API-Key": "react-test-key"},
    )

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["createdCount"] == 0
    assert payload["contributiCheckedCount"] == 1
    assert duplicate_response.get_json()["createdCount"] == 0
    list_payload = list_response.get_json()
    assert list_payload["summary"]["invoicesToIssue"] == 0
    assert list_payload["summary"]["invoiceDraftsToReview"] == 0
    assert list_payload["summary"]["invoiceWorkTotal"] == 0
    row = next(item for item in list_payload["items"] if item["id"] == fascicolo.id)
    presidio = row["paymentSummary"]["proformaPresidio"]
    assert presidio["status"] == "facoltativa"
    assert presidio["existingDraftCount"] == 0
    assert "scelta distinta" in presidio["message"]


def test_react_fascicoli_presidio_economico_legge_sentenza_fisica_non_indicizzata(tmp_path: Path, monkeypatch):
    from lex.providers.local_ai_service import get_local_ai_service
    from pct.local_ai import LocalAIService

    # Solo il servizio esterno è controllato: lettura, catalogo, chunk e
    # persistenza degli embedding percorrono il codice reale anche senza Ollama.
    class EmbeddingClient:
        def embed_texts(self, model_name, inputs):
            assert inputs
            return {"embeddings": [[1.0, 0.0] for _ in inputs]}

    monkeypatch.setattr(LocalAIService, "bootstrap_runtime", lambda self, **kwargs: {
        "status": "ready", "embed_model": "embeddinggemma:300m",
    })
    monkeypatch.setattr(LocalAIService, "_embedding_client", lambda self, settings=None: EmbeddingClient())
    app = _app(tmp_path)
    client = app.test_client()
    cliente = GestioneClienti(db_path=app.config["CLIENTI_DB"]).nuovo(
        TipoCliente.PERSONA_FISICA,
        nome="Ada",
        cognome="Tescione",
    )
    fascicoli = GestioneFascicoli(
        db_path=app.config["FASCICOLI_DB"],
        documents_dir=app.config["FASCICOLI_DOCS"],
        archive_dir=app.config["FASCICOLI_ARCH"],
    )
    fascicolo = fascicoli.nuovo(
        "Tescione II c. MIM",
        TipoFascicolo.LAVORO,
        id_cliente=cliente.id,
        nome_cliente=cliente.nome_completo,
        numero_rg="1477",
        anno_rg=2026,
        oggetto="222050 - Retribuzione",
        compenso_pattuito=0,
        tribunale="Tribunale di Palmi",
    )
    sentenza = """
    N. R.G. 1477/2026
    REPUBBLICA ITALIANA
    IN NOME DEL POPOLO ITALIANO
    TRIBUNALE DI PALMI
    Il Tribunale ha pronunciato la seguente sentenza nella causa iscritta al RG n. 1477/2026.
    Sentenza n. 199/2026 pubbl. il 15/06/2026 RG n. 1477/2026.
    P.Q.M.
    Definitivamente pronunciando, accoglie il ricorso di Ada Tescione e liquida in favore
    del procuratore antistatario compensi professionali in complessivi euro 258,00,
    oltre accessori di legge.
    """
    fascicoli.aggiungi_documento(
        fascicolo.id,
        "Sentenza.txt",
        TipoDocumento.SENTENZA,
        sentenza.encode("utf-8"),
        classificazione_portale="Gestionale precedente",
        nome_portale="Sentenza.txt",
    )
    fascicoli.aggiorna(
        fascicolo.id,
        stato=StatoFascicolo.DEFINITO,
        data_chiusura="2026-06-15",
    )

    # Il server legge i documenti nel motore centrale, fuori dalla richiesta
    # HTTP. Eseguire il vero ciclo sul file fisico prima della proiezione.
    from flask import g
    from web.services.archivio_letture_runtime import leggi_fascicolo
    from web.services.document_intelligence_runtime import build_lex_indexing_summary_payload

    _prepara_schema_documentale(app)
    with app.test_request_context("/"):
        indexed = build_lex_indexing_summary_payload(
            fascicolo.id, process=True, apply_automations=False,
            user_context={"skip_permission_check": True, "user_id": "test"},
        )
        assert indexed["ready"] == 1
    with app.test_request_context("/"):
        g.data_paths = {key: app.config[key] for key in ("FASCICOLI_DB", "REGISTRO_LETTURE_DB", "CLIENTI_DB", "STUDIO_DB") if app.config.get(key)}
        g.data_paths["LOCAL_AI_DB"] = str(tmp_path / "rag.db")
        reading = leggi_fascicolo(_fascicoli_repository(app).get(fascicolo.id))
        assert reading["documenti"]["letti"] == 1
        assert reading["catalogo"].get("status") != "error"
        assert reading["catalogo"]["rag"]["embeddings"]["status"] == "pending"
        assert reading["catalogo"]["rag"]["embeddings"]["pending_remaining"] > 0
        embeddings = get_local_ai_service().embed_all_pending_chunks(practice_id=fascicolo.id)
        assert embeddings["embedded_total"] > 0
        assert embeddings["pending_remaining"] == 0

    response = client.post(
        "/api/v1/ui/fascicoli/presidio-economico/proforme",
        json={"limit": 100, "fascicolo_ids": [fascicolo.id]},
        headers={"X-API-Key": "react-test-key"},
    )
    duplicate_response = client.post(
        "/api/v1/ui/fascicoli/presidio-economico/proforme",
        json={"limit": 100, "fascicolo_ids": [fascicolo.id]},
        headers={"X-API-Key": "react-test-key"},
    )
    list_response = client.get(
        "/api/v1/ui/fascicoli",
        query_string={"view": "economica", "page_size": 25},
        headers={"X-API-Key": "react-test-key"},
    )

    payload = response.get_json()
    assert response.status_code == 200
    assert payload["createdCount"] == 0, payload
    assert duplicate_response.get_json()["createdCount"] == 0
    row = next(item for item in list_response.get_json()["items"] if item["id"] == fascicolo.id)
    assert row["paymentSummary"]["items"]["liquidazione_giudice"]["importo"] == 258.0
    assert row["paymentSummary"]["items"]["parcella"]["importo"] is None
    presidio = row["paymentSummary"]["proformaPresidio"]
    assert presidio["status"] == "facoltativa"
    assert presidio["existingDraftCount"] == 0


def test_react_fascicolo_import_quickorganizer_compila_dati_deposito(tmp_path: Path):
    app = _app(tmp_path)
    client = app.test_client()
    fascicoli = _fascicoli_repository(app)
    fascicolo = fascicoli.nuovo(
        "Spagnolo Sara c. MIM",
        TipoFascicolo.LAVORO,
        tribunale="TRIBUNALE DI TORINO",
        numero_rg="3950",
        anno_rg=2026,
        oggetto="222050 - Retribuzione",
        source="QUICKORGANIZER",
        source_external_id="quickorganizer:306",
        source_snapshot={
            "numero_pratica": 306,
            "pratica": "Spagnolo Sara c. MIM",
            "oggetto": "222050 - Retribuzione",
        },
    )
    fascicoli.aggiungi_documento(
        fascicolo.id,
        "20260328104059747.PDF",
        TipoDocumento.ATTO_GIUDIZIARIO,
        b"%PDF-atto",
        fonte_documento="IMPORT_ESTERNO",
        nome_originale="20260328104059747.PDF",
        classificazione_portale="Gestionale precedente",
        note="Import pratiche. ",
    )
    fascicoli.aggiungi_documento(
        fascicolo.id,
        "20260328104100604.PDF",
        TipoDocumento.SENTENZA,
        b"%PDF-provvedimento",
        fonte_documento="IMPORT_ESTERNO",
        nome_originale="20260328104100604.PDF",
        classificazione_portale="Gestionale precedente",
        note="Import pratiche. ",
    )

    response = client.get(
        f"/api/v1/ui/fascicoli/{fascicolo.id}?include=all",
        headers={"X-API-Key": "react-test-key"},
    )
    payload = response.get_json()
    profile = {item["label"]: item["value"] for item in payload["profile"]}
    documents = payload["documents"]

    assert response.status_code == 200
    assert payload["fascicolo"]["client"] == "Spagnolo Sara (da collegare in anagrafica)"
    assert profile["Cliente"] == "Spagnolo Sara (da collegare in anagrafica)"
    assert payload["fascicolo"]["codiceOggettoPst"] == "222050 - Retribuzione"
    assert profile["Codice oggetto"] == "222050 - Retribuzione"
    # Codice oggetto PST ufficiale 222050 concorde con tipo Lavoro e Tribunale: il profilo si imposta da solo.
    assert payload["regia"]["page_state"] == "operativa"
    assert payload["regia"]["header"]["channel"] == "PCT lavoro / SICID"
    assert payload["regia"]["header"]["channelCode"] == "PCT_LAVORO"
    assert payload["regia"]["profile"]["code"] == "PROC_LAV_RETRIB_001"
    assert payload["regia"]["profile"]["needsManualConfirmation"] is False
    assert payload["regia"]["profile"]["automatic"] is True
    assert "codice oggetto PST ufficiale 222050" in payload["regia"]["profile"]["reason"]
    assert [doc["name"] for doc in documents[:2]] == ["Provvedimento - sentenza", "Atto giudiziario"]
    imported_documents = [doc for doc in documents if doc["id"] in {documents[0]["id"], documents[1]["id"]}]
    assert all(not doc["name"].startswith("202603") for doc in imported_documents)
    assert all(doc["source"] == "Importazione fascicolo" for doc in imported_documents)
    assert documents[0]["portalClass"] == "Provvedimento - sentenza"
    assert documents[1]["portalClass"] == "Atto giudiziario"
    assert any("Nome file originale: 20260328104059747.PDF" in tag for tag in documents[1]["tags"])


def test_react_fascicolo_dettaglio_normalizza_referente_udienza_e_chiusura(tmp_path: Path):
    app = _app(tmp_path)
    client = app.test_client()
    imported_at = "2026-04-25"
    imported_at_it = "25/04/2026"
    with app.app_context():
        fascicoli = app.extensions["core_runtime"]["get_fascicoli"]()
        udienza_passata = (date.today() - timedelta(days=21)).isoformat()
        fascicolo = fascicoli.nuovo(
            "RG 466/2023 - Azioni di competenza GdP",
            TipoFascicolo.CIVILE,
            avvocato_referente="roberto.montagnese",
            data_prima_udienza=(date.today() - timedelta(days=60)).isoformat(),
            last_sync_at=imported_at,
            note=f"Importato da PolisWeb il {imported_at}",
        )
        fascicoli.aggiungi_attivita(
            fascicolo.id,
            TipoAttivita.UDIENZA,
            udienza_passata,
            "Udienza importata da PolisWeb",
            note=f"Evento acquisito il {imported_at}",
        )
        fascicoli.cambia_stato(fascicolo.id, StatoFascicolo.DEFINITO, avvocato="roberto.montagnese")
        from pct.agenda import TipoAppuntamento
        agenda = app.extensions["core_runtime"]["get_agenda"]()
        appuntamento = agenda.aggiungi(
            "Colloquio sulla decisione",
            TipoAppuntamento.CONSULTAZIONE,
            (datetime.now() + timedelta(days=2)).isoformat(timespec="minutes"),
            id_fascicolo=fascicolo.id,
        )

    response = client.get(
        f"/api/v1/ui/fascicoli/{fascicolo.id}?include=attivita",
        headers={"X-API-Key": "react-test-key"},
    )
    attivita_response = client.get(
        f"/api/v1/ui/fascicoli/{fascicolo.id}/attivita",
        headers={"X-API-Key": "react-test-key"},
    )
    iniziale = client.get(f"/api/v1/ui/fascicoli/{fascicolo.id}", headers={"X-API-Key": "react-test-key"})
    payload_iniziale = iniziale.get_json()
    assert iniziale.status_code == 200 and payload_iniziale["agendaLoaded"] is True
    assert any(voce["id"] == appuntamento.id for voce in payload_iniziale["appointments"])
    payload = response.get_json()
    assert payload["agendaLoaded"] is False and not payload["appointments"]
    attivita_payload = attivita_response.get_json()
    profile = {item["label"]: item["value"] for item in payload["profile"]}

    assert response.status_code == 200
    assert attivita_response.status_code == 200
    assert payload["fascicolo"]["leadLawyer"] == "Avv. Refactor"
    assert profile["Avv. referente"] == "Avv. Refactor"
    # Udienza di 21 giorni fa: non è «prossima», si mostra come ultima udienza (verifica del 01/11/2026).
    assert "Prossima udienza" not in profile
    assert profile["Ultima udienza"] == (date.today() - timedelta(days=21)).strftime("%d/%m/%Y")
    assert profile["Chiusura"] != "n.d."
    assert profile["Ultimo allineamento"] == imported_at_it
    assert payload["fascicolo"]["notes"] == f"Importato da PolisWeb il {imported_at_it}"
    assert any(
        item.get("notes") == f"Evento acquisito il {imported_at_it}"
        for item in payload["activities"]
    )
    assert attivita_payload["activities"][0]["notes"] == f"Evento acquisito il {imported_at_it}"
    assert imported_at not in str(payload)


def test_react_fascicolo_dettaglio_pulisce_righe_portale_duplicate(tmp_path: Path):
    app = _app(tmp_path)
    client = app.test_client()
    with app.app_context():
        fascicoli = app.extensions["core_runtime"]["get_fascicoli"]()
        fascicolo = fascicoli.nuovo("RG 466/2023 - Usucapione", TipoFascicolo.CIVILE)
        fascicoli.aggiungi_attivita(
            fascicolo.id,
            TipoAttivita.UDIENZA,
            "2026-07-09",
            "Udienza importata da PolisWeb",
            descrizione="Udienza RG 466/2023",
        )
        fascicoli.aggiungi_attivita(
            fascicolo.id,
            TipoAttivita.UDIENZA,
            "2026-07-09",
            "Udienza rilevata",
            descrizione="Duplicato portale meno completo",
        )
        documento_portale = {
            "nome": "deposito_note.pdf",
            "tipo": "Documento",
            "data_deposito": "2026-03-10",
            "mittente": "FOTI ALFREDO",
        }
        for external_id in ("DEP-1", "DEP-2"):
            fascicoli.sincronizza_deposito_portale(
                fascicolo.id,
                fonte="PolisWeb / PST",
                id_deposito_esterno=external_id,
                tipo_atto="DepositoNoteConclusionali",
                data_deposito="2026-03-10",
                mittente="FOTI ALFREDO",
                documenti_portale=[documento_portale],
                registrato_da="antmm26051975",
                stato="IMPORTATO_DA_PORTALE",
                servizio_portale="DettaglioIstanze",
            )

    response = client.get(
        f"/api/v1/ui/fascicoli/{fascicolo.id}?include=attivita,depositi",
        headers={"X-API-Key": "react-test-key"},
    )
    payload = response.get_json()
    activities_text = json.dumps(payload["activities"], ensure_ascii=False)

    assert response.status_code == 200
    assert payload["quickCounts"]["attivita"] == 2
    assert len(payload["activities"]) == 2
    assert {item["title"] for item in payload["activities"]} == {
        "Udienza importata da PolisWeb",
        "Udienza rilevata",
    }
    assert "Deposito da portale" not in activities_text
    assert payload["quickCounts"]["comunicazioni"] == 1
    assert len(payload["deposits"]) == 1
    assert payload["deposits"][0]["actType"] == "Deposito note conclusionali"
    assert payload["deposits"][0]["message"] == "Deposito: Deposito note conclusionali - 1 documento"
    assert "Metadati importati" not in payload["deposits"][0]["message"]


def test_react_fascicoli_bridge_formatta_date_e_referenti_visibili():
    from web.services.react_fascicoli_bridge import (
        _date_label,
        _italian_dates_in_text,
        _lead_lawyer_label,
    )

    assert _date_label("2026-04-25") == "25/04/2026"
    assert _date_label("25/04/2026") == "25/04/2026"
    assert _italian_dates_in_text("Importato da PolisWeb il 2026-04-25") == "Importato da PolisWeb il 25/04/2026"
    assert _italian_dates_in_text("Errore 2026-99-99 non valido") == "Errore 2026-99-99 non valido"
    assert _lead_lawyer_label("roberto.montagnese", "Avv. Roberto Montagnese") == "Avv. Roberto Montagnese"
    assert _lead_lawyer_label("roberto.montagnese") == "Roberto Montagnese"


def test_react_fascicoli_attivita_udienza_remota_preserva_link_cliccabile():
    from web.services.react_fascicoli_bridge import _activities

    link = "https://teams.microsoft.com/meet/38858779158973?p=Js9ShyCOEg7O19o"
    long_description = (
        "Contesto letto dal documento di fissazione udienza. "
        + ("testo verificato " * 30)
        + f"Link udienza audiovisiva: {link}"
    )
    payload = _activities(
        SimpleNamespace(
            id="FASC-1",
            attivita=[
                SimpleNamespace(
                    id="ATT-1",
                    tipo="UDIENZA",
                    esito="IN_ATTESA",
                    titolo="Udienza da remoto",
                    data="2026-05-20",
                    descrizione=long_description,
                    note="PEC_DOCUMENT_PRESIDIO:test",
                    luogo="",
                    avvocato="",
                    id_documento="DOC-1",
                    id_deposito_pct="",
                )
            ],
        )
    )

    assert link in payload[0]["description"]
    page_source = Path("frontend/src/components/FascicoliPage.tsx").read_text(encoding="utf-8")
    css = Path("frontend/src/components/FascicoliPage.css").read_text(encoding="utf-8")
    assert "renderActivityText(displayDescription)" in page_source
    assert 'target="_blank"' in page_source
    assert 'rel="noopener noreferrer"' in page_source
    assert ".iu-fas-activity-main .iu-fas-inline-link" in css
    assert ".iu-fas-activity-main .iu-fas-inline-link:hover" in css
    assert ".iu-fas-activity-main .iu-fas-inline-link:focus-visible" in css


def test_fascicolo_form_react_preserva_referente_salvato_su_titolare_studio(tmp_path: Path):
    app = _app(tmp_path)
    client = app.test_client()
    with app.app_context():
        fascicoli = app.extensions["core_runtime"]["get_fascicoli"]()
        fascicolo = fascicoli.nuovo(
            "Opposizione a decreto",
            TipoFascicolo.CIVILE,
            avvocato_referente="Avv. Referente Salvato",
        )

    response = client.get(
        f"/api/v1/ui/fascicoli/{fascicolo.id}/modifica",
        headers={"X-API-Key": "react-test-key"},
    )
    payload = response.get_json()

    assert response.status_code == 200
    assert payload["studio"]["leadLawyer"] == "Avv. Refactor"
    assert payload["fascicolo"]["leadLawyer"] == "Avv. Referente Salvato"


def test_post_modifica_fascicolo_salva_avvocato_titolare_se_referente_vuoto(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)
    fascicoli = GestioneFascicoli(
        db_path=app.config["FASCICOLI_DB"],
        documents_dir=app.config["FASCICOLI_DOCS"],
        archive_dir=app.config["FASCICOLI_ARCH"],
    )
    fascicolo = fascicoli.nuovo("Monitorio", TipoFascicolo.CIVILE)

    with app.test_client() as client:
        _login(client)
        response = client.post(
            f"/fascicoli/{fascicolo.id}/modifica",
            data={"base_revision": _fascicolo_edit_revision(client, fascicolo.id),
                "titolo": "Monitorio aggiornato",
                "tipo": TipoFascicolo.CIVILE.value,
                "id_cliente": "",
                "controparte": "",
                "tribunale": "",
                "numero_rg": "",
                "anno_rg": "",
                "giudice": "",
                "sezione": "",
                "data_prima_udienza": "",
                "data_notifica_citazione": "",
                "avvocato_referente": "",
                "avvocato_dominus": "",
                "oggetto": "",
                "valore_causa": "",
                "note": "",
            },
            follow_redirects=False,
        )

    aggiornato = GestioneFascicoli(
        db_path=app.config["FASCICOLI_DB"],
        documents_dir=app.config["FASCICOLI_DOCS"],
        archive_dir=app.config["FASCICOLI_ARCH"],
    ).get(fascicolo.id)

    assert response.status_code in {302, 303}
    assert aggiornato is not None
    assert aggiornato.avvocato_referente == "Avv. Refactor"


def test_react_fascicolo_nuovo_form_collassabile_e_fascicolo_veloce():
    source = Path("frontend/src/components/FascicoliPage.tsx").read_text(encoding="utf-8")
    css = Path("frontend/src/components/FascicoliPage.css").read_text(encoding="utf-8")
    codice_search = Path("frontend/src/components/CodiceOggettoPstSearch.tsx").read_text(encoding="utf-8")

    dati_generali = source[
        source.index("CollapsibleFormPanel title={labels.sections.datiGenerali}") :
        source.index('CollapsibleFormPanel title="Parti"')
    ]
    identificazione = source[
        source.index("CollapsibleFormPanel title={labels.sections.identificazioneGiudiziale}") :
        source.index("CollapsibleFormPanel title={labels.sections.annotazioni}")
    ]

    assert "CollapsibleFormPanel" in source
    assert ".iu-fas-form-panel__summary" in css
    assert dati_generali.index("personalizzabile") < dati_generali.index("PraticheCollegateField data={data}") < dati_generali.index("Fascicolo Veloce")
    assert "PraticheCollegateField data={data}" not in identificazione
    assert "ClientChoiceField data={data}" in source
    assert "<CounterpartyFields" in source
    controparti = Path("frontend/src/features/fascicoli/ContropartiRegistriField.tsx").read_text(encoding="utf-8")
    assert "<ContropartiRegistriField" in source
    assert "onUsePrincipal={usePrincipalCounterparty}" in source
    assert "required={principalRequired}" in source
    assert 'name="controparti_aggiuntive_json"' in controparti
    assert "Aggiungi controparte" in controparti
    assert "searchPublicSubjectRegisters(text, 12, source)" in controparti
    for fonte in ("'soggetti'", "'registro_ppaa'", "'reginde'", "'inipec'"):
        assert f"id: {fonte}" in controparti
    assert "DIFENSORE_CONTROPARTE" in controparti
    assert ".iu-fas-controparti__row" in css
    assert "required={fascicoloVeloce}" in source
    assert "JudicialOfficeField data={data} required={fascicoloVeloce}" in source
    assert "id_soggetto_controparte" in source
    assert "cf_controparte" in source
    assert "fascicolo-uffici-giudiziari" in source
    assert "data.query.ufficio_competente" in source
    assert "Uffici giudiziari per Comune" in source
    assert "FASCICOLO_OFFICE_KIND_FILTERS" in source
    assert "{ value: 'giudice_pace', label: 'GDP' }" in source
    assert "{ value: 'unep', label: 'UNEP' }" in source
    assert "/api/v1/ui/territorio/comuni" in source
    assert "/api/v1/ui/strumenti-legali/uffici_competenti" in source
    assert "body.append('tipo_ufficio', officeKind)" in source
    assert 'name="codice_ministero_autorita"' in source
    assert 'name="codice_ufficio_autorita" value={selectedOfficeCode}' in source
    assert 'name="codice_ministero_autorita" value={selectedPstCode}' in source
    assert 'name="codice_gl_autorita"' in source
    assert 'name="codice_istat_sede_autorita"' in source
    assert "officeDepositoCode" in source
    assert "codice ufficio" not in source.lower()
    assert "codice PST" not in source
    assert "ISTAT sede" not in source
    assert "deposito telematico verificato" in source
    assert "sede verificata" in source
    assert "Fonte territoriale verificata; prima del deposito conferma il canale sul portale ufficiale." in source
    assert "office.codiceMinistero || office.codice || office.codiceGiustiziaLocale" not in source
    assert "Usa nel fascicolo" in source
    assert ".iu-fas-office-competence" in css
    assert ".iu-fas-office-kind-filter" in css
    assert 'name="documenti_fascicolo"' in source
    assert 'name="email_fascicolo"' in source
    assert 'accept=".eml,message/rfc822"' in source
    assert "findCodiceOggettoPst(nextQuery.trim())" in codice_search
    assert "Classificazione" in codice_search
    assert "AREA_OPTIONS" in codice_search
    assert "registerOptions" in codice_search
    assert "groupOptions" in codice_search
    assert "Tutte le aree" in codice_search
    assert "Tutti i gruppi" in codice_search
    assert "Tutti i registri" in codice_search
    assert "MAX_VISIBLE_RESULTS = 40" in codice_search
    assert "matchesFilter(item, filter)" in codice_search
    assert "Apri classificazione a schermo intero" in codice_search
    assert "Mostra altri" in codice_search
    assert "Mostra tutti" in codice_search
    assert "setVisibleLimit(outcome.total)" in codice_search
    codice_search_css = Path("frontend/src/components/CodiceOggettoPstSearch.css").read_text(encoding="utf-8")
    assert "height: fit-content" in codice_search_css
    assert "flex-direction: column" in codice_search_css
    assert "flex: 0 0 auto" in codice_search_css
    assert 'grid-template-areas:\n    "code text"\n    "code registers"' in codice_search_css
    assert "max-height: calc(100dvh - 340px)" in codice_search_css


def test_strumenti_legali_mostra_gli_uffici_senza_campi_tecnici():
    source = Path("frontend/src/components/StrumentiLegaliPage.tsx").read_text(encoding="utf-8")
    css = Path("frontend/src/components/StrumentiLegaliPage.css").read_text(encoding="utf-8")

    assert "function RisultatoUffici" in source
    assert "Uffici competenti" in source
    assert "PEC" in source
    assert "Telefono" in source
    assert "GeneratedAt" not in source
    assert ".iu-office-results" in css
    assert "border-radius: 8px" in css


def test_post_nuovo_fascicolo_con_cliente_apre_il_fascicolo(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)
    gestore_clienti = GestioneClienti(db_path=app.config["CLIENTI_DB"])
    cliente = gestore_clienti.nuovo(
        TipoCliente.PERSONA_FISICA,
        nome="Mario",
        cognome="Fascicolo",
        codice_fiscale="FSRMRA80A01H501U",
    )

    with app.test_client() as client:
        _login(client)
        response = client.post(
            "/fascicoli/nuovo",
            data={
                "id_cliente": cliente.id,
                "titolo": "Nuovo fascicolo da cliente",
                "tipo": TipoFascicolo.CIVILE.value,
                "oggetto": "Apertura ordinaria da scheda cliente",
                "tribunale": "Tribunale di Milano",
            },
            follow_redirects=False,
        )
        location = response.headers["Location"]

    assert response.status_code in {302, 303}
    assert "/clienti/" not in location
    assert re.search(r"/fascicoli/[^/]+$", location)


def test_post_nuovo_fascicolo_veloce_carica_documenti_ed_email_eml(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)

    with app.test_client() as client:
        _login(client)
        response = client.post(
            "/fascicoli/nuovo",
            data={
                "titolo": "Apertura veloce deposito assistito",
                "tipo": TipoFascicolo.CIVILE.value,
                "oggetto": "Apertura con caricamenti iniziali",
                "tribunale": "Tribunale di Milano",
                "controparte": "Beta Costruzioni Srl",
                "cf_controparte": "12345678901",
                "fascicolo_veloce": "1",
                "personalizzabile": "1",
                "documenti_fascicolo": [
                    (io.BytesIO(b"%PDF-1.4\natto principale"), "atto_principale.pdf"),
                    (io.BytesIO(b"contratto allegato"), "contratto.txt"),
                ],
                "email_fascicolo": [
                    (io.BytesIO(b"From: cancelleria@example.test\nSubject: Ricevuta\n\nOK"), "ricevuta_accettazione.eml"),
                    (io.BytesIO(b"non importare come email"), "nota.txt"),
                ],
            },
            follow_redirects=False,
        )
        location = response.headers["Location"]
        id_fascicolo = location.split("/fascicoli/", 1)[1].split("/", 1)[0]
        detail_response = client.get(
            f"/api/v1/ui/fascicoli/{id_fascicolo}?include=documenti",
            headers={"X-API-Key": "react-test-key"},
        )

    payload = detail_response.get_json()
    fascicolo = payload["fascicolo"]
    documents = payload["documents"]
    nomi_documenti = {doc["name"] for doc in documents}
    email_docs = [doc for doc in documents if "email-iniziali" in doc["tags"]]

    assert response.status_code in {302, 303}
    assert location.endswith(f"/fascicoli/{id_fascicolo}/deposito/prepara")
    assert detail_response.status_code == 200
    assert fascicolo["fascicoloVeloce"] is True
    assert fascicolo["court"] == "Tribunale di Milano"
    assert fascicolo["counterparty"] == "Beta Costruzioni Srl"
    assert fascicolo["counterpartyTaxCode"] == "12345678901"
    assert fascicolo["documentiInizialiCount"] == 2
    assert fascicolo["emailInizialiCount"] == 1
    assert len(documents) == 3
    assert {"atto_principale.pdf", "contratto.txt", "ricevuta_accettazione.eml"} <= nomi_documenti
    assert "nota.txt" not in nomi_documenti
    assert len(email_docs) == 1
    assert email_docs[0]["type"] == "Comunicazione / ricevuta"


def test_post_nuovo_fascicolo_veloce_risolve_codice_oggetto_pst_digitato(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)

    with app.test_client() as client:
        _login(client)
        response = client.post(
            "/fascicoli/nuovo",
            data={
                "titolo": "Apertura veloce con codice PST",
                "tipo": TipoFascicolo.CIVILE.value,
                "oggetto": "014001",
                "tribunale": "Tribunale di Milano",
                "controparte": "Delta Recuperi Srl",
                "cf_controparte": "12345678901",
                "fascicolo_veloce": "1",
            },
            follow_redirects=False,
        )
        location = response.headers["Location"]
        id_fascicolo = location.split("/fascicoli/", 1)[1].split("/", 1)[0]
        detail_response = client.get(
            f"/api/v1/ui/fascicoli/{id_fascicolo}",
            headers={"X-API-Key": "react-test-key"},
        )

    payload = detail_response.get_json()
    fascicolo = payload["fascicolo"]

    assert response.status_code in {302, 303}
    assert location.endswith(f"/fascicoli/{id_fascicolo}/deposito/prepara")
    assert detail_response.status_code == 200
    assert fascicolo["codiceOggettoPst"] == "014001"
    assert fascicolo["fonteCodiceOggetto"] == "PST_XSD"
    assert fascicolo["fileFonteCodiceOggetto"].endswith(".xsd")
    assert "Istanza sospensione" in fascicolo["object"]


def test_post_nuovo_fascicolo_da_preventivo_preserva_codice_oggetto_fino_a_deposito(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)
    clienti = GestioneClienti(db_path=app.config["CLIENTI_DB"])
    cliente = clienti.nuovo(
        TipoCliente.PERSONA_FISICA,
        nome="Paola",
        cognome="Preventivo",
        codice_fiscale="PRVPLA80A41H501X",
    )
    gestore_preventivi = GestionePreventivi(app.config["PREVENTIVI_DB"])
    preventivo = gestore_preventivi.crea_preventivo(
        cliente.id,
        "Istanza sospensione esecuzione",
        [VocePreventivo(descrizione="Studio e deposito", importo=900.0)],
        codice_oggetto_pst="014001",
        fonte_codice_oggetto="PST_XSD",
        file_fonte_codice_oggetto="tipi-base.xsd",
    )
    conferimento = gestore_preventivi.crea_conferimento(
        cliente.id,
        "Istanza sospensione esecuzione",
        avvocato_referente="Avv. Refactor",
        compenso_pattuito=900.0,
        id_preventivo=preventivo.id,
    )

    with app.test_client() as client:
        _login(client)
        response = client.post(
            "/fascicoli/nuovo",
            data={
                "source_preventivo": preventivo.id,
                "source_conferimento": conferimento.id,
                "id_cliente": cliente.id,
                "titolo": "Fascicolo da preventivo accettato",
                "tipo": TipoFascicolo.CIVILE.value,
                "oggetto": "Apertura da preventivo accettato",
                "tribunale": "Tribunale di Milano",
                "controparte": "Omega Debitrice Srl",
                "cf_controparte": "12345678901",
                "fascicolo_veloce": "1",
            },
            follow_redirects=False,
        )
        location = response.headers["Location"]
        id_fascicolo = location.split("/fascicoli/", 1)[1].split("/", 1)[0]
        detail_response = client.get(
            f"/api/v1/ui/fascicoli/{id_fascicolo}",
            headers={"X-API-Key": "react-test-key"},
        )

    payload = detail_response.get_json()
    fascicolo = payload["fascicolo"]
    with app.app_context():
        gestore_preventivi_aggiornato = app.extensions["core_runtime"]["get_preventivi"]()
    preventivo_collegato = gestore_preventivi_aggiornato.get_preventivo(preventivo.id)
    conferimento_collegato = gestore_preventivi_aggiornato.get_conferimento(conferimento.id)

    assert response.status_code in {302, 303}
    assert location.endswith(f"/fascicoli/{id_fascicolo}/deposito/prepara")
    assert detail_response.status_code == 200
    assert fascicolo["codiceOggettoPst"] == "014001"
    assert fascicolo["fonteCodiceOggetto"] == "PST_XSD"
    assert preventivo_collegato.id_fascicolo == id_fascicolo
    assert conferimento_collegato.id_fascicolo == id_fascicolo


def test_post_nuovo_fascicolo_veloce_crea_e_collega_soggetto_controparte(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)

    with app.test_client() as client:
        _login(client)
        response = client.post(
            "/fascicoli/nuovo",
            data={
                "titolo": "Fascicolo veloce con nuova controparte",
                "tipo": TipoFascicolo.CIVILE.value,
                "oggetto": "Apertura con controparte da censire",
                "tribunale": "Tribunale di Milano",
                "controparte": "Gamma Costruzioni Srl",
                "cf_controparte": "11122233344",
                "fascicolo_veloce": "1",
                "crea_soggetto_controparte": "1",
                "nuovo_soggetto_tipo": TipoSoggetto.PERSONA_GIURIDICA.value,
                "nuovo_soggetto_nome_completo": "Gamma Costruzioni Srl",
                "nuovo_soggetto_identificativo": "11122233344",
                "nuovo_soggetto_email": "amministrazione@gamma.test",
                "nuovo_soggetto_pec": "gamma@pec.test",
            },
            follow_redirects=False,
        )
        location = response.headers["Location"]
        id_fascicolo = location.split("/fascicoli/", 1)[1].split("/", 1)[0]
        detail_response = client.get(
            f"/api/v1/ui/fascicoli/{id_fascicolo}",
            headers={"X-API-Key": "react-test-key"},
        )

    with app.app_context():
        soggetti = app.extensions["core_runtime"]["get_soggetti"]()
    controparte = next(
        soggetto for soggetto in soggetti.tutti()
        if soggetto.nome_completo == "Gamma Costruzioni Srl"
    )
    parti = soggetti.parti_fascicolo(id_fascicolo)
    payload = detail_response.get_json()

    assert response.status_code in {302, 303}
    assert location.endswith(f"/fascicoli/{id_fascicolo}/deposito/prepara")
    assert controparte.partita_iva == "11122233344"
    assert controparte.recapiti.pec == "gamma@pec.test"
    assert any(
        parte.id_soggetto == controparte.id and parte.ruolo == RuoloSoggetto.CONTROPARTE
        for parte, _soggetto in parti
    )
    assert payload["fascicolo"]["counterparty"] == "Gamma Costruzioni Srl"
    assert payload["fascicolo"]["counterpartyTaxCode"] == "11122233344"


def test_post_nuovo_fascicolo_veloce_restituisce_errori_chiari_json(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)

    with app.test_client() as client:
        _login(client)
        response = client.post(
            "/fascicoli/nuovo",
            data={
                "titolo": "Apertura incompleta",
                "tipo": TipoFascicolo.CIVILE.value,
                "fascicolo_veloce": "1",
            },
            headers={"X-Requested-With": "XMLHttpRequest", "Accept": "application/json"},
        )

    payload = response.get_json()
    assert response.status_code == 400
    assert payload["ok"] is False
    assert "Per creare il fascicolo veloce mancano" in payload["message"]
    assert "autorità giudiziaria" in payload["message"]
    assert "controparte" in payload["message"]
    assert "Operazione non riuscita" not in payload["message"]


def test_react_clienti_nuovo_e_soggetti_collegati_nav_api_lex_cf():
    app_source = Path("frontend/src/App.tsx").read_text(encoding="utf-8")
    new_page = Path("frontend/src/components/NuovoClientePage.tsx").read_text(encoding="utf-8")
    new_data = Path("frontend/src/clientiNuovoData.ts").read_text(encoding="utf-8")
    new_css = Path("frontend/src/components/NuovoClientePage.css").read_text(encoding="utf-8")
    soggetti_page = Path("frontend/src/components/SoggettiPage.tsx").read_text(encoding="utf-8")
    soggetti_data = Path("frontend/src/soggettiData.ts").read_text(encoding="utf-8")
    soggetti_css = Path("frontend/src/components/SoggettiPage.css").read_text(encoding="utf-8")
    fascicoli_data = Path("frontend/src/fascicoliData.ts").read_text(encoding="utf-8")
    fascicoli_page = Path("frontend/src/components/FascicoliPage.tsx").read_text(encoding="utf-8")
    fascicoli_css = Path("frontend/src/components/FascicoliPage.css").read_text(encoding="utf-8")
    api_source = Path("web/blueprints/api_v1_react.py").read_text(encoding="utf-8")
    clienti_routes = Path("web/bootstrap/clienti_routes.py").read_text(encoding="utf-8")
    soggetti_model = Path("pct/soggetti.py").read_text(encoding="utf-8")

    assert "/clienti/nuovo" in app_source
    assert "/soggetti" in app_source
    assert "/soggetti/nuovo" in app_source
    assert "isNewClientPage||isNewSubjectPage||isClientEditPage||isSubjectEditPage?<NuovoClientePage/>" in app_source
    assert "isSubjectEditPage" in app_source
    assert "isSoggettiPage?<SoggettiPage/>" in app_source
    assert "{ label: 'Nuovo Cliente', icon: UserPlus, href: '/clienti/nuovo' }" in app_source
    assert "{ label: 'Elenco soggetti e parti', icon: UsersRound, href: '/soggetti' }" in app_source
    assert "{ label: 'Nuovo Soggetto', icon: UserPlus, href: '/soggetti/nuovo' }" in app_source
    assert "/api/v1/ui/clienti/nuovo" in new_data
    assert "/api/v1/ui/clienti/${encodeURIComponent(decodeURIComponent(editMatch[1]))}/modifica" in new_data
    assert "/api/v1/ui/soggetti/${encodeURIComponent(decodeURIComponent(subjectEditMatch[1]))}/modifica" in new_data
    assert "edit_subject" in new_data
    assert "idFascicolo" in new_data
    assert "ruoloSoggetto" in new_data
    assert "params.set('registro', registry)" in new_data
    assert "/api/v1/ui/soggetti" in soggetti_data
    assert "matterIds.includes(matterFilter)" in soggetti_page
    assert "matterIds:" in soggetti_data
    assert "clientRecordHref" in fascicoli_page
    assert "partiesRecordHref" in fascicoli_page
    assert "RecordOverlayButton" in fascicoli_page
    assert "Visualizza cliente nel fascicolo" in fascicoli_page
    assert "Visualizza soggetti e parti nel fascicolo" in fascicoli_page
    assert "subjectContextParams.set('id_fascicolo', id)" in fascicoli_page
    assert "Scheda soggetto completa" in fascicoli_page
    assert "linkedSubjects" in fascicoli_data
    assert "Parti già collegate al fascicolo" in fascicoli_page
    assert "Aggiungi controparte al fascicolo" in fascicoli_page
    assert "setCreateSubject(false)" in fascicoli_page
    assert "Già in anagrafica: salvi il fascicolo o usi il pulsante per collegarla qui come controparte" in fascicoli_page
    assert "submitFormJson(`/fascicoli/${encodeURIComponent(fascicoloId)}/parti/aggiungi`, body)" in fascicoli_page
    assert "Crea una nuova scheda soggetto della controparte" in fascicoli_page
    assert "resta riutilizzabile negli altri fascicoli" in fascicoli_page
    assert ".iu-fas-choice-card{min-height:42px;display:grid;grid-template-columns:30px minmax(0,1fr)" in fascicoli_css
    assert ".iu-fas-choice-card__actions{grid-column:2;display:flex;align-items:center;justify-content:flex-start" in fascicoli_css
    assert ".iu-fas-choice-card strong{display:block;font-size:12px;font-weight:950;line-height:1.25;overflow-wrap:anywhere}" in fascicoli_css
    assert "/api/cf/calcola" in new_page
    assert "/api/cf/decodifica" in new_page
    assert "Genera CF" in new_page
    assert "Lettore documento" in new_page
    assert "Carica documento" in new_page
    assert "Leggi documento / MRZ" in new_page
    assert "Dati letti dal documento" in new_page
    assert "selectedDocumentFile" in new_page
    assert "IUSENTRA_CLIENTE_NUOVO" in new_page
    assert "applicaDatiDocumento" in new_page
    assert "iusentra:cliente-documento-rilevato" in new_page
    assert "normalizeClientDocumentScan" in new_page
    assert "data.actions.documentReader" in new_page
    assert "target === 'data_nascita'" in new_page
    assert "doc_data_scadenza" in new_page
    assert "ComuneAutocompleteField" in new_page
    assert "/api/v1/ui/territorio/comuni" in new_page
    assert 'name="dom_cap"' in new_page
    assert ".iu-cln-comune-suggestions" in new_css
    assert 'name="provincia_nascita"' in new_page
    assert 'name="crea_preventivo_iniziale"' in new_page
    assert 'name="qualifica"' in new_page
    assert "Tipo soggetto processuale" in new_page
    assert "PublicRegistryKind" in new_page
    assert "publicRegistryChoices" in new_page
    assert "Cerca in {selectedRegistry.label}" in new_page
    assert "searchPublicSubjectRegisters(query, 12, registryKind)" in new_page
    assert 'name="id_fascicolo" value={data.query.idFascicolo}' in new_page
    assert "Parte collegata al fascicolo" in new_page
    assert "subjectCancelHref" in new_page
    assert "FloatingLex" in new_page
    assert "context={tab === 'cliente' ? 'nuovo-cliente' : 'nuovo-soggetto'}" in new_page
    assert "SoggettiPage" in soggetti_page
    assert 'context="soggetti"' in soggetti_page
    assert '@api_v1_react.get("/clienti/nuovo")' in api_source
    assert '@api_v1_react.post("/clienti/nuovo/documento/leggi")' in api_source
    assert "read_client_document_upload" in api_source
    assert '@api_v1_react.get("/clienti/<id_cliente>/modifica")' in api_source
    assert '@api_v1_react.get("/soggetti/<id_soggetto>/modifica")' in api_source
    assert '@api_v1_react.get("/soggetti")' in api_source
    assert 'selected_registry = str(request.args.get("registro")' in api_source
    assert '"1" in form.getlist("crea_preventivo_iniziale")' in clienti_routes
    assert "provincia_nascita: str = \"\"" in soggetti_model
    assert ".iu-clienti-new-page" in new_css
    assert ".iu-cln-process-grid" in new_css
    assert ".iu-cln-doc-reader" in new_css
    assert ".iu-cln-registry__switch" in new_css
    assert ".iu-soggetti-page" in soggetti_css
    assert ".iu-sogg-table" in soggetti_css
    assert "@media(max-width:760px)" in new_css
    assert "@media(max-width:760px)" in soggetti_css


def test_submit_form_json_non_accetta_html_come_successo():
    source = Path("frontend/src/formSubmit.ts").read_text(encoding="utf-8")

    assert "if (!contentType.includes('application/json'))" in source
    assert "Sessione scaduta" in source
    assert "Il server non ha confermato il salvataggio in formato JSON" in source


def test_manifest_react_full_blocca_post_html_primari_nei_salvataggi():
    manifest = json.loads(Path("tools/react-migration/route-manifest.json").read_text(encoding="utf-8"))
    keywords = (
        "azioni principali JSON",
        "nessun POST HTML",
        "salvataggio JSON",
        "salvataggi JSON",
    )
    post_form_pattern = re.compile(
        r"<form\b[^>]*\bmethod\s*=\s*([\"']post[\"']|\{\s*[\"']POST[\"']\s*\})",
        re.IGNORECASE,
    )
    checked: list[str] = []

    for entry in manifest["routes"]:
        must_preserve = " ".join(entry.get("mustPreserve") or [])
        if entry.get("status") != "react_operational_full":
            continue
        if not any(keyword.lower() in must_preserve.lower() for keyword in keywords):
            continue

        route = entry["route"]
        component_path = Path(entry["targetComponent"])
        assert entry.get("unlockFromGate") is True, route
        assert component_path.exists(), route
        component_source = component_path.read_text(encoding="utf-8")
        assert "LegacyPostForm" not in component_source, route
        assert not post_form_pattern.search(component_source), route
        checked.append(route)

    assert checked == [
        "/agenda/nuovo",
        "/clienti/:id/collaboratori",
        "/clienti/nuovo",
        "/giurisprudenza/nuova",
        "/messaggi/nuovo",
        "/preventivi/conferimento/nuovo",
        "/preventivi/nuovo",
        "/privacy/registro",
        "/privacy/registro/nuovo",
        "/profili",
        "/scadenziario/:id/modifica",
        "/scadenziario/nuova",
        "/sito-studio/articoli/:id/modifica",
        "/sito-studio/builder",
        "/soggetti/nuovo",
        "/utenti",
    ]


def test_route_map_salvataggi_principali_studio_restano_react_json(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)
    headers = {"X-Requested-With": "XMLHttpRequest", "Accept": "application/json"}

    route_methods = {
        rule.rule: sorted((rule.methods or set()) & {"GET", "POST"})
        for rule in app.url_map.iter_rules()
    }
    assert route_methods["/clienti/nuovo"] == ["GET", "POST"]
    assert route_methods["/soggetti/nuovo"] == ["GET", "POST"]
    assert route_methods["/fascicoli/nuovo"] == ["GET", "POST"]

    with app.test_client() as client:
        _login(client)

        for route in ("/clienti/nuovo", "/soggetti/nuovo", "/fascicoli/nuovo"):
            response = client.get(route)
            html = response.get_data(as_text=True)
            assert response.status_code == 200, route
            assert '<html lang="it" class="react-shell-document">' in html, route
            assert 'id="root"' in html, route
            assert "_legacy=1" not in html, route

        clienti_api = client.get("/api/v1/ui/clienti/nuovo", headers=headers)
        soggetti_api = client.get("/api/v1/ui/soggetti", headers=headers)
        fascicoli_api = client.get("/api/v1/ui/fascicoli/nuovo", headers=headers)

        assert clienti_api.status_code == 200
        assert clienti_api.get_json()["contracts"]["writes"] == "operational_routes"
        assert soggetti_api.status_code == 200
        assert soggetti_api.get_json()["contracts"]["route_owner"] == "react_shell"
        assert fascicoli_api.status_code == 200
        fascicoli_payload = fascicoli_api.get_json()
        assert fascicoli_payload["source"] == "repository_reali"
        assert fascicoli_payload["action"] == "/fascicoli/nuovo"

        cliente_response = client.post(
            "/clienti/nuovo",
            data={
                "tipo": TipoCliente.PERSONA_FISICA.value,
                "nome": "Route",
                "cognome": "React",
                "codice_fiscale": "RTERCT80A01H501N",
            },
            headers=headers,
        )
        soggetto_response = client.post(
            "/soggetti/nuovo",
            data={
                "tipo": TipoSoggetto.PERSONA_FISICA.value,
                "nome": "Parte",
                "cognome": "JSON",
                "codice_fiscale": "PRTJSN80A01H501E",
                "qualifica": RuoloSoggetto.CONTROPARTE.value,
            },
            headers=headers,
        )
        fascicolo_response = client.post(
            "/fascicoli/nuovo",
            data={
                "titolo": "Apertura incompleta",
                "tipo": TipoFascicolo.CIVILE.value,
                "fascicolo_veloce": "1",
            },
            headers=headers,
        )

    for response in (cliente_response, soggetto_response, fascicolo_response):
        assert response.content_type.startswith("application/json")
        assert "<html" not in response.get_data(as_text=True).lower()
    assert cliente_response.status_code == 200
    assert cliente_response.get_json()["ok"] is True
    assert soggetto_response.status_code == 200
    assert soggetto_response.get_json()["ok"] is True
    assert fascicolo_response.status_code == 400
    assert fascicolo_response.get_json()["ok"] is False


def test_post_modifica_cliente_json_normalizza_comune_e_persiste(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)
    cliente = GestioneClienti(db_path=app.config["CLIENTI_DB"]).nuovo(
        TipoCliente.PERSONA_FISICA,
        nome="Mario",
        cognome="Rossi",
        codice_fiscale="RSSMRA80A01H501U",
    )

    headers = {"X-Requested-With": "XMLHttpRequest", "Accept": "application/json"}
    with app.test_client() as client:
        _login(client)
        response = client.post(
            f"/clienti/{cliente.id}/modifica",
            data={
                "nome": "Mario",
                "cognome": "Rossi",
                "codice_fiscale": "RSSMRA80A01H501U",
                "comune": "Maddaloni",
                "cap": "",
                "provincia": "",
                "nazione": "Italia",
            },
            headers=headers,
        )
        detail_response = client.get(
            f"/api/v1/ui/clienti/{cliente.id}/modifica",
            headers=headers,
        )

    payload = response.get_json()
    assert response.status_code == 200
    assert payload["ok"] is True
    detail_payload = detail_response.get_json()
    assert detail_response.status_code == 200
    assert detail_payload["initialClient"]["comune"] == "Maddaloni"
    assert detail_payload["initialClient"]["provincia"] == "CE"
    assert detail_payload["initialClient"]["cap"] == "81024"
    repo = GestioneClienti(db_path=app.config["CLIENTI_DB"], studio_db=StudioDB.get(str(tmp_path / "studio.db")))
    salvato = repo.get(cliente.id)
    assert salvato is not None
    assert salvato.indirizzo_residenza.comune == "Maddaloni"
    assert salvato.indirizzo_residenza.provincia == "CE"
    assert salvato.indirizzo_residenza.cap == "81024"


def test_post_modifica_soggetto_json_normalizza_comune_e_persiste(tmp_path: Path):
    from pct.soggetti import soggetto_revision
    app = _app(tmp_path)
    _crea_operatore(app)
    repo = GestioneSoggetti(app.config["SOGGETTI_DB"], app.config["SOGGETTI_PARTI_DB"])
    soggetto = repo.crea(
        TipoSoggetto.PERSONA_FISICA,
        nome="Luigi",
        cognome="Bianchi",
        codice_fiscale="BNCLGU80A01H501B",
        qualifica="CONTROPARTE",
    )

    headers = {"X-Requested-With": "XMLHttpRequest", "Accept": "application/json"}
    with app.test_client() as client:
        _login(client)
        response = client.post(
            f"/soggetti/{soggetto.id}/modifica",
            data={
                "expected_revision": soggetto_revision(soggetto),
                "tipo": TipoSoggetto.PERSONA_FISICA.value,
                "nome": "Luigi",
                "cognome": "Bianchi",
                "codice_fiscale": "BNCLGU80A01H501B",
                "qualifica": "CONTROPARTE",
                "comune": "Maddaloni",
                "cap": "",
                "provincia": "",
                "nazione": "Italia",
            },
            headers=headers,
        )

    payload = response.get_json()
    assert response.status_code == 200
    assert payload["ok"] is True
    saved_repo = GestioneSoggetti(
        app.config["SOGGETTI_DB"],
        app.config["SOGGETTI_PARTI_DB"],
        studio_db=StudioDB.get(str(tmp_path / "studio.db")),
    )
    salvato = saved_repo.get(soggetto.id)
    assert salvato is not None
    assert salvato.indirizzo.comune == "Maddaloni"
    assert salvato.indirizzo.provincia == "CE"
    assert salvato.indirizzo.cap == "81024"


def test_react_clienti_nuovo_e_soggetti_api_usa_repository_reali(tmp_path: Path):
    app = _app(tmp_path)
    client = app.test_client()
    cliente = GestioneClienti(db_path=app.config["CLIENTI_DB"]).nuovo(
        TipoCliente.PERSONA_FISICA,
        nome="Mario",
        cognome="Rossi",
        codice_fiscale="RSSMRA80A01H501U",
    )
    soggetti = GestioneSoggetti(app.config["SOGGETTI_DB"], app.config["SOGGETTI_PARTI_DB"])
    soggetto = soggetti.crea(
        TipoSoggetto.PERSONA_FISICA,
        nome="Luigi",
        cognome="Bianchi",
        codice_fiscale="BNCLGU80A01H501B",
        provincia_nascita="RM",
        qualifica="CONTROPARTE",
    )
    soggetto_cliente = soggetti.crea(
        TipoSoggetto.PERSONA_FISICA,
        nome="Mario",
        cognome="Rossi",
        codice_fiscale="RSSMRA80A01H501U",
        qualifica="ASSISTITO",
        id_cliente=cliente.id,
    )
    soggetti.aggiungi_parte("fas-test", soggetto.id, RuoloSoggetto.CONTROPARTE)

    new_response = client.get("/api/v1/ui/clienti/nuovo", headers={"X-API-Key": "react-test-key"})
    subjects_response = client.get("/api/v1/ui/soggetti", headers={"X-API-Key": "react-test-key"})
    new_payload = new_response.get_json()
    subjects_payload = subjects_response.get_json()

    assert new_response.status_code == 200
    assert subjects_response.status_code == 200
    assert new_payload["source"] == "repository_reali"
    assert new_payload["contracts"]["mock_fallback"] is False
    assert new_payload["contracts"]["writes"] == "operational_routes"
    assert new_payload["stats"]["totalClients"] == 1
    assert new_payload["stats"]["totalSubjects"] == 1
    assert new_payload["clientOptions"][0]["id"] == cliente.id
    assert any(item["value"] == "GARANTE" for item in new_payload["options"]["subjectRoles"])
    assert subjects_payload["source"] == "repository_reali"
    assert subjects_payload["contracts"]["read_only"] is False
    assert subjects_payload["contracts"]["writes"] == "operational_routes"
    assert subjects_payload["contracts"]["route_owner"] == "react_shell"
    assert subjects_payload["contracts"]["clients_excluded_from_subjects"] == 1
    assert subjects_payload["summary"]["total"] == 1
    assert subjects_payload["summary"]["clientsExcluded"] == 1
    assert subjects_payload["items"][0]["id"] == soggetto.id
    assert subjects_payload["items"][0]["matterIds"] == ["fas-test"]
    assert all(item["id"] != soggetto_cliente.id for item in subjects_payload["items"])


def test_soggetti_post_blocca_identita_cliente_esistente(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)
    GestioneClienti(db_path=app.config["CLIENTI_DB"]).nuovo(
        TipoCliente.PERSONA_FISICA,
        nome="Mario",
        cognome="Rossi",
        codice_fiscale="RSSMRA80A01H501U",
    )

    with app.test_client() as client:
        _login(client)
        response = client.post(
            "/soggetti/nuovo",
            data={
                "tipo": "PERSONA_FISICA",
                "nome": "Mario",
                "cognome": "Rossi",
                "codice_fiscale": "RSSMRA80A01H501U",
                "qualifica": "CONTROPARTE",
            },
            headers={"X-Requested-With": "XMLHttpRequest", "Accept": "application/json"},
        )

    assert response.status_code == 409
    payload = response.get_json()
    assert payload["ok"] is False
    assert payload["code"] == "subject_is_existing_client"
    assert "anagrafica clienti" in payload["message"]
    assert GestioneSoggetti(app.config["SOGGETTI_DB"], app.config["SOGGETTI_PARTI_DB"]).tutti() == []


def test_soggetti_nuovo_da_fascicolo_collega_controparte(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)
    fascicolo = _fascicoli_repository(app).nuovo(
        "Bianchi c/ Alfa",
        TipoFascicolo.CIVILE,
        nome_cliente="Bianchi Mario",
    )
    next_url = f"/fascicoli/{fascicolo.id}/modifica"

    with app.test_client() as client:
        _login(client)
        response = client.post(
            "/soggetti/nuovo",
            data={
                "tipo": "PERSONA_GIURIDICA",
                "ragione_sociale": "ALFA S.P.A.",
                "codice_fiscale": "12345678901",
                "partita_iva": "12345678901",
                "qualifica": "CONTROPARTE",
                "id_fascicolo": fascicolo.id,
                "next_url": next_url,
            },
            headers={"X-Requested-With": "XMLHttpRequest", "Accept": "application/json"},
        )

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["ok"] is True
    assert payload["redirect"] == next_url
    assert "collegato come Controparte" in payload["message"]
    with app.app_context():
        parties = app.extensions["core_runtime"]["get_soggetti"]().parti_fascicolo(fascicolo.id)
    assert len(parties) == 1
    parte, soggetto = parties[0]
    assert parte.ruolo == RuoloSoggetto.CONTROPARTE
    assert soggetto.ragione_sociale == "ALFA S.P.A."


def test_fascicolo_parti_aggiungi_json_collega_soggetto_censito(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)
    fascicolo = _fascicoli_repository(app).nuovo(
        "Bianchi c/ Agenzia Entrate",
        TipoFascicolo.CIVILE,
        nome_cliente="Bianchi Mario",
    )
    with app.app_context():
        soggetti = app.extensions["core_runtime"]["get_soggetti"]()
        soggetto = soggetti.crea(
            TipoSoggetto.ENTE,
            ragione_sociale="Agenzia delle Entrate - Riscossione",
            partita_iva="13756881002",
        )

    with app.test_client() as client:
        _login(client)
        response = client.post(
            f"/fascicoli/{fascicolo.id}/parti/aggiungi",
            data={
                "id_soggetto": soggetto.id,
                "ruolo": RuoloSoggetto.CONTROPARTE.value,
                "next_url": f"/fascicoli/{fascicolo.id}/modifica",
            },
            headers={"X-Requested-With": "XMLHttpRequest", "Accept": "application/json"},
        )
        form_payload = client.get(f"/api/v1/ui/fascicoli/{fascicolo.id}/modifica").get_json()

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["ok"] is True
    assert payload["redirect"] == f"/fascicoli/{fascicolo.id}/modifica"
    with app.app_context():
        parties = app.extensions["core_runtime"]["get_soggetti"]().parti_fascicolo(fascicolo.id)
    assert any(parte.ruolo == RuoloSoggetto.CONTROPARTE and item.id == soggetto.id for parte, item in parties)
    assert any(item["name"] == "Agenzia delle Entrate - Riscossione" for item in form_payload["linkedSubjects"])


def test_fascicolo_parti_aggiungi_json_fascicolo_mancante_resta_json(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)
    with app.app_context():
        soggetto = app.extensions["core_runtime"]["get_soggetti"]().crea(
            TipoSoggetto.ENTE,
            ragione_sociale="Agenzia delle Entrate - Riscossione",
            partita_iva="13756881002",
        )

    with app.test_client() as client:
        _login(client)
        response = client.post(
            "/fascicoli/fascicolo-mancante/parti/aggiungi",
            data={"id_soggetto": soggetto.id, "ruolo": RuoloSoggetto.CONTROPARTE.value},
            headers={"X-Requested-With": "XMLHttpRequest", "Accept": "application/json"},
        )

    assert response.status_code == 404
    assert response.content_type.startswith("application/json")
    assert response.get_json() == {"ok": False, "message": "Fascicolo non trovato."}


def test_fascicolo_react_modifica_fascicolo_mancante_resta_json_404(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)

    with app.test_client() as client:
        _login(client)
        response = client.get(
            "/api/v1/ui/fascicoli/fascicolo-mancante/modifica",
            headers={"Accept": "application/json"},
        )

    assert response.status_code == 404
    assert response.content_type.startswith("application/json")
    assert response.get_json() == {"ok": False, "message": "Fascicolo non trovato."}


def test_modifica_fascicolo_crea_controparte_inline_e_la_collega(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)
    fascicolo = _fascicoli_repository(app).nuovo(
        "Bianchi c/ Beta",
        TipoFascicolo.CIVILE,
        nome_cliente="Bianchi Mario",
    )

    with app.test_client() as client:
        _login(client)
        response = client.post(
            f"/fascicoli/{fascicolo.id}/modifica",
            data={"base_revision": _fascicolo_edit_revision(client, fascicolo.id),
                "titolo": "Bianchi c/ Beta",
                "tipo": TipoFascicolo.CIVILE.value,
                "controparte": "Beta Recuperi Srl",
                "cf_controparte": "11122233344",
                "crea_soggetto_controparte": "1",
                "nuovo_soggetto_tipo": TipoSoggetto.PERSONA_GIURIDICA.value,
                "nuovo_soggetto_nome_completo": "Beta Recuperi Srl",
                "nuovo_soggetto_identificativo": "11122233344",
                "nuovo_soggetto_pec": "beta@pec.test",
            },
            headers={"X-Requested-With": "XMLHttpRequest", "Accept": "application/json"},
        )

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["ok"] is True
    assert "Controparte salvata in Soggetti e Parti" in payload["message"]
    with app.app_context():
        saved = _fascicoli_repository(app).get(fascicolo.id)
        parties = app.extensions["core_runtime"]["get_soggetti"]().parti_fascicolo(fascicolo.id)
    assert saved.controparte == "Beta Recuperi Srl"
    assert saved.cf_controparte == "11122233344"
    assert len(parties) == 1
    parte, soggetto = parties[0]
    assert parte.ruolo == RuoloSoggetto.CONTROPARTE
    assert soggetto.ragione_sociale == "Beta Recuperi Srl"
    assert soggetto.partita_iva == "11122233344"


def test_soggetti_registri_pubblici_riusa_cache_reginde_e_ppaa(tmp_path: Path):
    def create_cache(path: Path, *, source: str) -> None:
        import sqlite3

        conn = sqlite3.connect(str(path))
        conn.execute(
            """
            CREATE TABLE records (
                record_key TEXT PRIMARY KEY,
                denominazione TEXT,
                nome_completo TEXT,
                codici_fiscali_json TEXT NOT NULL,
                partite_iva_json TEXT NOT NULL,
                pec_json TEXT NOT NULL,
                ruolo TEXT,
                stato TEXT,
                visibile INTEGER NOT NULL,
                first_seen_at TEXT NOT NULL,
                last_seen_at TEXT NOT NULL,
                first_page_start INTEGER NOT NULL,
                last_page_start INTEGER NOT NULL,
                response_sha256 TEXT NOT NULL,
                record_json TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            INSERT INTO records (
                record_key, denominazione, nome_completo, codici_fiscali_json,
                partite_iva_json, pec_json, ruolo, stato, visibile,
                first_seen_at, last_seen_at, first_page_start, last_page_start,
                response_sha256, record_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                f"{source}-avvocatura-milano",
                "AVVOCATURA DELLO STATO DI MILANO",
                "",
                json.dumps(["97021490152"]),
                json.dumps([]),
                json.dumps(["ads.mi@mailcert.avvocaturastato.it"]),
                "ente",
                "attivo",
                1,
                "2026-07-25T22:29:27+02:00",
                "2026-07-25T22:29:27+02:00",
                1,
                1,
                "hash",
                json.dumps({"source": source}, ensure_ascii=False),
            ),
        )
        conn.commit()
        conn.close()

    app = _app(tmp_path)
    _crea_operatore(app)
    reginde_db = tmp_path / "reginde_cache.sqlite"
    ppaa_db = tmp_path / "registro_ppaa_cache.sqlite"
    create_cache(reginde_db, source="reginde")
    create_cache(ppaa_db, source="registro_ppaa")
    app.config["REGINDE_CACHE_DB"] = str(reginde_db)
    app.config["REGISTRO_PPAA_CACHE_DB"] = str(ppaa_db)
    app.config["INIPEC_CACHE_DB"] = str(tmp_path / "inipec_assente.sqlite")

    with app.test_client() as client:
        _login(client)
        response = client.get("/api/v1/ui/soggetti/registri-pubblici?q=Avvocatura%20Milano")
        reginde_response = client.get("/api/v1/ui/soggetti/registri-pubblici?q=Avvocatura%20Milano&registro=reginde")
        ppaa_response = client.get("/api/v1/ui/soggetti/registri-pubblici?q=Avvocatura%20Milano&registro=registro_ppaa")

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["ok"] is True
    assert payload["selectedRegistry"] == "tutti"
    assert payload["available"] is True
    registries = {item["id"]: item for item in payload["registries"]}
    assert registries["reginde"]["records"] == 1
    assert registries["registro_ppaa"]["records"] == 1
    assert {item["registry"] for item in payload["results"]} == {"reginde", "registro_ppaa"}
    ppaa = next(item for item in payload["results"] if item["registry"] == "registro_ppaa")
    assert ppaa["subjectPatch"]["tipo"] == "PUBBLICA_AMMINISTRAZIONE"
    assert ppaa["subjectPatch"]["qualifica"] == "CONTROPARTE"
    assert ppaa["subjectPatch"]["pec"] == "ads.mi@mailcert.avvocaturastato.it"
    assert reginde_response.status_code == 200
    reginde_payload = reginde_response.get_json()
    assert reginde_payload["selectedRegistry"] == "reginde"
    assert {item["registry"] for item in reginde_payload["results"]} == {"reginde"}
    assert ppaa_response.status_code == 200
    ppaa_payload = ppaa_response.get_json()
    assert ppaa_payload["selectedRegistry"] == "registro_ppaa"
    assert {item["registry"] for item in ppaa_payload["results"]} == {"registro_ppaa"}


def _crea_cache_registro_pubblico_test(path: Path, righe: list[dict[str, object]]) -> None:
    import sqlite3

    conn = sqlite3.connect(str(path))
    conn.execute(
        """
        CREATE TABLE records (
            record_key TEXT PRIMARY KEY,
            denominazione TEXT,
            nome_completo TEXT,
            codici_fiscali_json TEXT NOT NULL,
            partite_iva_json TEXT NOT NULL,
            pec_json TEXT NOT NULL,
            ruolo TEXT,
            stato TEXT,
            visibile INTEGER NOT NULL,
            first_seen_at TEXT NOT NULL,
            last_seen_at TEXT NOT NULL,
            first_page_start INTEGER NOT NULL,
            last_page_start INTEGER NOT NULL,
            response_sha256 TEXT NOT NULL,
            record_json TEXT NOT NULL
        )
        """
    )
    for riga in righe:
        conn.execute(
            """
            INSERT INTO records (
                record_key, denominazione, nome_completo, codici_fiscali_json,
                partite_iva_json, pec_json, ruolo, stato, visibile,
                first_seen_at, last_seen_at, first_page_start, last_page_start,
                response_sha256, record_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, 1, 1, 'hash', ?)
            """,
            (
                riga["record_key"],
                riga.get("denominazione", ""),
                riga.get("nome_completo", ""),
                json.dumps(riga.get("codici_fiscali", [])),
                json.dumps(riga.get("partite_iva", [])),
                json.dumps(riga.get("pec", [])),
                riga.get("ruolo", ""),
                "attivo",
                "2026-09-10T10:00:00+02:00",
                "2026-09-10T10:00:00+02:00",
                json.dumps(riga.get("record_json", {}), ensure_ascii=False),
            ),
        )
    conn.commit()
    conn.close()


def test_soggetti_registri_pubblici_include_inipec_quando_la_cache_esiste(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)
    inipec_db = tmp_path / "inipec_cache.sqlite"
    _crea_cache_registro_pubblico_test(inipec_db, [
        {
            "record_key": "inipec-beta",
            "denominazione": "BETA SERVIZI SRL",
            "partite_iva": ["01234567890"],
            "pec": ["beta.servizi@pec.test"],
        },
        {
            "record_key": "inipec-bianchi",
            "nome_completo": "BIANCHI LAURA",
            "codici_fiscali": ["BNCLRA80A41F205X"],
            "pec": ["laura.bianchi@pec.test"],
            "record_json": {"nome": "Laura", "cognome": "Bianchi"},
        },
    ])
    app.config["REGINDE_CACHE_DB"] = str(tmp_path / "reginde_assente.sqlite")
    app.config["REGISTRO_PPAA_CACHE_DB"] = str(tmp_path / "ppaa_assente.sqlite")
    app.config["INIPEC_CACHE_DB"] = str(inipec_db)

    with app.test_client() as client:
        _login(client)
        impresa_response = client.get("/api/v1/ui/soggetti/registri-pubblici?q=Beta%20Servizi&registro=unipec")
        tutti_response = client.get("/api/v1/ui/soggetti/registri-pubblici?q=Bianchi%20Laura")

    impresa_payload = impresa_response.get_json()
    assert impresa_response.status_code == 200
    assert impresa_payload["selectedRegistry"] == "inipec"
    assert impresa_payload["available"] is True
    registries = {item["id"]: item for item in impresa_payload["registries"]}
    assert registries["inipec"] == {
        "id": "inipec",
        "label": "INI-PEC",
        "available": True,
        "complete": False,
        "records": 2,
        "updatedAt": "",
    }
    impresa = impresa_payload["results"][0]
    assert impresa["registry"] == "inipec"
    assert impresa["registryLabel"] == "INI-PEC"
    assert impresa["subjectPatch"]["tipo"] == "PERSONA_GIURIDICA"
    assert impresa["subjectPatch"]["ragione_sociale"] == "BETA SERVIZI SRL"
    assert impresa["subjectPatch"]["partita_iva"] == "01234567890"
    assert impresa["subjectPatch"]["qualifica"] == "CONTROPARTE"
    assert impresa["subjectPatch"]["pec"] == "beta.servizi@pec.test"

    tutti_payload = tutti_response.get_json()
    assert tutti_payload["selectedRegistry"] == "tutti"
    professionista = next(item for item in tutti_payload["results"] if item["registry"] == "inipec")
    assert professionista["subjectPatch"]["tipo"] == "PROFESSIONISTA"
    assert professionista["subjectPatch"]["nome"] == "Laura"
    assert professionista["subjectPatch"]["cognome"] == "Bianchi"
    assert professionista["subjectPatch"]["qualifica"] == "CONTROPARTE"


def test_post_nuovo_fascicolo_collega_piu_controparti_da_registri_pubblici(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)
    controparti = [
        {
            "nome": "Comune di Milano",
            "identificativo": "01199250158",
            "tipo": TipoSoggetto.PUBBLICA_AMMINISTRAZIONE.value,
            "ruolo": "CONTROPARTE",
            "fonte": "registro_ppaa",
            "pec": "protocollo@postacert.comune.milano.it",
        },
        {
            "nome": "Beta Servizi Srl",
            "identificativo": "01234567890",
            "tipo": TipoSoggetto.PERSONA_GIURIDICA.value,
            "ruolo": "CONTROPARTE",
            "fonte": "inipec",
            "pec": "beta.servizi@pec.test",
        },
        {
            "nome": "Mario Rossi",
            "identificativo": "RSSMRA80A01F205X",
            "tipo": TipoSoggetto.PROFESSIONISTA.value,
            "ruolo": "DIFENSORE_CONTROPARTE",
            "fonte": "reginde",
            "pec": "mario.rossi@pec.ordineavvocatimilano.it",
            "persona_nome": "Mario",
            "persona_cognome": "Rossi",
        },
    ]

    with app.test_client() as client:
        _login(client)
        response = client.post(
            "/fascicoli/nuovo",
            data={
                "titolo": "Fascicolo con piu controparti",
                "tipo": TipoFascicolo.CIVILE.value,
                "oggetto": "Opposizione a ingiunzione",
                "tribunale": "Tribunale di Milano",
                "fascicolo_veloce": "1",
                "controparti_aggiuntive_json": json.dumps(controparti),
            },
            follow_redirects=False,
        )
        location = response.headers["Location"]
        id_fascicolo = location.split("/fascicoli/", 1)[1].split("/", 1)[0]
        detail_response = client.get(
            f"/api/v1/ui/fascicoli/{id_fascicolo}",
            headers={"X-API-Key": "react-test-key"},
        )

    with app.app_context():
        soggetti = app.extensions["core_runtime"]["get_soggetti"]()
    parti = soggetti.parti_fascicolo(id_fascicolo)
    per_ruolo = {
        (soggetto.nome_completo, parte.ruolo)
        for parte, soggetto in parti
    }
    payload = detail_response.get_json()

    assert response.status_code in {302, 303}
    assert ("Comune di Milano", RuoloSoggetto.CONTROPARTE) in per_ruolo
    assert ("Beta Servizi Srl", RuoloSoggetto.CONTROPARTE) in per_ruolo
    assert any(
        ruolo == RuoloSoggetto.DIFENSORE_CONTROPARTE and "Rossi" in nome
        for nome, ruolo in per_ruolo
    )
    comune = next(soggetto for _parte, soggetto in parti if soggetto.nome_completo == "Comune di Milano")
    assert comune.recapiti.pec == "protocollo@postacert.comune.milano.it"
    assert payload["fascicolo"]["counterparty"] == "Comune di Milano"
    assert payload["fascicolo"]["counterpartyTaxCode"] == "01199250158"


def test_post_modifica_fascicolo_aggiunge_altre_controparti_senza_duplicare(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)
    fascicoli = GestioneFascicoli(
        db_path=app.config["FASCICOLI_DB"],
        documents_dir=app.config["FASCICOLI_DOCS"],
        archive_dir=app.config["FASCICOLI_ARCH"],
    )
    fascicolo = fascicoli.nuovo("Opposizione sanzione", TipoFascicolo.CIVILE)
    comune = {
        "nome": "Comune di Milano",
        "identificativo": "01199250158",
        "tipo": TipoSoggetto.PUBBLICA_AMMINISTRAZIONE.value,
        "ruolo": "CONTROPARTE",
        "fonte": "registro_ppaa",
        "pec": "protocollo@postacert.comune.milano.it",
    }
    base_form = {
        "titolo": "Opposizione sanzione",
        "tipo": TipoFascicolo.CIVILE.value,
        "id_cliente": "",
        "controparte": "",
        "tribunale": "",
        "oggetto": "",
        "valore_causa": "",
        "note": "",
    }

    with app.test_client() as client:
        _login(client)
        first = client.post(
            f"/fascicoli/{fascicolo.id}/modifica",
            data={"base_revision": _fascicolo_edit_revision(client, fascicolo.id), **base_form, "controparti_aggiuntive_json": json.dumps([comune])},
            headers={"X-Requested-With": "XMLHttpRequest", "Accept": "application/json"},
        )
        second = client.post(
            f"/fascicoli/{fascicolo.id}/modifica",
            data={"base_revision": _fascicolo_edit_revision(client, fascicolo.id),
                **base_form,
                "controparte": "Comune di Milano",
                "cf_controparte": "01199250158",
                "controparti_aggiuntive_json": json.dumps([
                    comune,
                    {
                        "nome": "Delta Srl",
                        "identificativo": "09876543210",
                        "tipo": TipoSoggetto.PERSONA_GIURIDICA.value,
                        "ruolo": "CONTROPARTE",
                        "fonte": "manuale",
                    },
                ]),
            },
            headers={"X-Requested-With": "XMLHttpRequest", "Accept": "application/json"},
        )

    with app.app_context():
        soggetti = app.extensions["core_runtime"]["get_soggetti"]()
    parti = soggetti.parti_fascicolo(fascicolo.id)
    nomi = [soggetto.nome_completo for _parte, soggetto in parti]
    aggiornato = GestioneFascicoli(
        db_path=app.config["FASCICOLI_DB"],
        documents_dir=app.config["FASCICOLI_DOCS"],
        archive_dir=app.config["FASCICOLI_ARCH"],
    ).get(fascicolo.id)

    assert first.status_code == 200, first.get_data(as_text=True)
    assert "Collegate altre" in json.dumps(first.get_json(), ensure_ascii=False)
    assert second.status_code == 200, second.get_data(as_text=True)
    assert nomi.count("Comune di Milano") == 1
    assert "Delta Srl" in nomi
    assert len([s for s in soggetti.tutti() if s.identificativo == "01199250158"]) == 1
    assert aggiornato is not None
    assert aggiornato.controparte == "Comune di Milano"


def test_post_nuovo_fascicolo_controparti_aggiuntive_non_valide_json(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)

    with app.test_client() as client:
        _login(client)
        response = client.post(
            "/fascicoli/nuovo",
            data={
                "titolo": "Controparte senza codice",
                "tipo": TipoFascicolo.CIVILE.value,
                "oggetto": "Recupero credito",
                "tribunale": "Tribunale di Milano",
                "fascicolo_veloce": "1",
                "controparti_aggiuntive_json": json.dumps([
                    {"nome": "Gamma Srl", "identificativo": "", "ruolo": "CONTROPARTE", "fonte": "manuale"},
                ]),
            },
            headers={"X-Requested-With": "XMLHttpRequest", "Accept": "application/json"},
        )

    payload = response.get_json()
    assert response.status_code == 400
    assert "Gamma Srl" in json.dumps(payload, ensure_ascii=False)


def test_react_anagrafica_nuova_accetta_spazi_e_salva_bozza_al_cambio_campo():
    page = Path("frontend/src/components/NuovoClientePage.tsx").read_text(encoding="utf-8")
    css = Path("frontend/src/components/NuovoClientePage.css").read_text(encoding="utf-8")
    hook = Path("frontend/src/features/anagrafiche/useAnagraficaDraft.ts").read_text(encoding="utf-8")

    as_input = page[page.index("function asInputValue"):page.index("type ClientDocumentField")]
    # Il valore dei campi controllati non va ripulito durante la digitazione: lo spazio finale deve restare.
    assert "String(value ?? '')" in as_input
    assert "text(value)" not in as_input
    assert page.count("onBlur={draft.handleBlur}") == 2
    assert page.count("<DraftAutosaveBar") == 2
    assert page.count("draft.clearAfterSave()") == 2
    assert "autoRestore: data.mode !== 'edit'," in page
    assert "autoRestore: data.mode !== 'edit_subject'," in page
    assert "excludedFields: ['next_url']" in page
    assert "Ripristina bozza" in page and "Scarta bozza" in page
    assert "{ id: 'inipec', label: 'INI-PEC'" in page
    assert ".iu-cln-draft--success" in css
    assert "ANAGRAFICA_DRAFT_TTL_MS = 7 * 24 * 60 * 60 * 1000" in hook
    assert "window.addEventListener('pagehide', flush)" in hook
    assert "SKIPPED_INPUT_TYPES = new Set(['file', 'hidden', 'password', 'submit', 'button', 'search'])" in hook
    assert "window.localStorage.setItem" in hook and "catch" in hook


def test_react_agenda_in_evidenza_scorre_tutti_gli_impegni_e_dettaglio_mostra_fonte_e_attivita():
    agenda_page = Path("frontend/src/components/AgendaPage.tsx").read_text(encoding="utf-8")
    actions = Path("frontend/src/features/agenda/agendaDetailActions.ts").read_text(encoding="utf-8")
    css = Path("frontend/src/index.css").read_text(encoding="utf-8")

    # "In evidenza" non mostra piu un solo impegno: stesso spazio, frecce e contatore su tutti gli eventi filtrati.
    assert "[...filteredEvents].sort((left, right) => new Date(left.start).getTime() - new Date(right.start).getTime())" in agenda_page
    assert "highlightedEvent" not in agenda_page
    # Dal dettaglio si scorrono gli impegni senza chiudere la maschera.
    # Fonte visibile nel dettaglio: il click apre la fonte completa sopra la maschera.
    assert "function AgendaSourceCard" in agenda_page
    assert "<AgendaSourceCard event={event} onOpenSource={onOpenSource}/>" in agenda_page
    assert "Visualizza fonte" in agenda_page
    assert "Nessun documento sorgente collegato a questo impegno." in agenda_page
    # Il lettore viene definito nel frammento condiviso anche dalla vista
    # incorporata. Conta il punto di rendering, non l'ordine delle definizioni.
    panels = agenda_page[agenda_page.index("const contextualPanels ="):agenda_page.index("if (new URLSearchParams", agenda_page.index("const contextualPanels ="))]
    assert "<SourceDocumentModal" in panels
    main_view = agenda_page[agenda_page.index('<main className="iu-content iu-agenda-page'):]
    assert main_view.rindex("</OperationalModal>") < main_view.rindex("{contextualPanels}")
    # Attivita proposte eseguibili.
    assert "function AgendaProposedActions" in agenda_page
    assert "agendaProposedSteps(event, activity, { editHref, isDeadline, clientReminderHref: messageReminderHref(event) })" in agenda_page
    assert "export const AGENDA_ACTIVITY_PREFIX" in actions
    assert "/deposito/prepara" in actions
    assert "actionLabel: 'Visualizza fonte'" in actions
    assert "actionLabel: 'Apri fascicolo'" in actions
    assert "actionLabel: 'Avvisa cliente'" in actions
    for selector in (".iu-ag-highlight-carousel{", ".iu-ag-highlight-carousel__nav{", ".iu-ag-focus__source{", ".iu-ag-focus__proposed li{"):
        assert selector in css


def test_codice_fiscale_calcolo_e_decodifica_api_react(tmp_path: Path):
    app = _app(tmp_path)
    client = app.test_client()
    # Le API rispondono solo con sessione o chiave API (2.410.0): prima l'elenco
    # clienti era leggibile senza accesso.
    client.environ_base["HTTP_X_API_KEY"] = "react-test-key"

    calculated = client.get(
        "/api/cf/calcola",
        query_string={
            "cognome": "Rossi",
            "nome": "Mario",
            "sesso": "M",
            "data_nascita": "1980-01-01",
            "luogo_nascita": "Roma",
            "provincia_nascita": "RM",
        },
    )
    payload = calculated.get_json()
    decoded = client.get("/api/cf/decodifica", query_string={"cf": payload["codice_fiscale"]}).get_json()

    assert calculated.status_code == 200
    assert payload["codice_fiscale"] == "RSSMRA80A01H501U"
    assert payload["belfiore"] == "H501"
    assert decoded["data_nascita"] == "1980-01-01"
    assert decoded["luogo_nascita"] == "Roma"
    assert decoded["provincia_nascita"] == "RM"


def test_react_wizard_pro_nav_route_api_e_card_operative(tmp_path: Path):
    app_source = Path("frontend/src/App.tsx").read_text(encoding="utf-8")
    page_source = Path("frontend/src/components/WizardProPage.tsx").read_text(encoding="utf-8")
    step_source = Path("frontend/src/components/WizardProStepPage.tsx").read_text(encoding="utf-8")
    passi_source = Path("frontend/src/components/PreparazioneUdienzaPassi.tsx").read_text(encoding="utf-8")
    css = Path("frontend/src/components/WizardProPage.css").read_text(encoding="utf-8")
    api_source = Path("web/blueprints/api_v1_react.py").read_text(encoding="utf-8")
    route_source = Path("web/blueprints/wizard_pro.py").read_text(encoding="utf-8")

    assert "{ label: 'Prepara l’udienza', icon: Building2, href: '/wizard-pro/' }" in app_source
    assert "isWizardProDashboard?<WizardProPage/>" in app_source
    assert "isWizardProStep?<WizardProStepPage/>" in app_source
    assert "isWizardProComplete?<WizardProCompletePage/>" in app_source
    assert "/api/v1/ui/preparazione-udienza" in page_source
    assert "/api/v1/ui/preparazione-udienza/avvia" in page_source
    assert "/api/v1/ui/preparazione-udienza/${encodeURIComponent(id)}" in step_source
    for passo in ("PassoQuadro", "PassoDocumenti", "PassoStrategia", "PassoPartenza", "PassoEsito"):
        assert passo in passi_source
    assert "Registra l'esito" in passi_source
    assert "Vista classica" not in page_source
    assert "_legacy=1" not in page_source
    assert '@api_v1_react.get("/wizard-pro")' in api_source
    assert "build_react_wizard_pro_payload" in api_source
    assert "render_react_shell_response(\"wizard-pro\")" in route_source
    assert ".iu-pu-udienza" in css
    assert "@media (max-width: 720px)" in css

    app = _app(tmp_path)
    _crea_operatore(app)
    with app.test_client() as client:
        _login(client)
        response = client.get("/wizard-pro/")
        legacy = client.get("/wizard-pro/?_legacy=1")
        api_response = client.get("/api/v1/ui/wizard-pro", headers={"X-API-Key": "react-test-key"})

    assert response.status_code == 200
    assert '<html lang="it" class="react-shell-document">' in response.get_data(as_text=True)
    assert legacy.status_code == 200
    assert 'id="root"' in legacy.get_data(as_text=True)
    assert api_response.status_code == 200
    payload = api_response.get_json()
    assert payload["source"] == "repository_reali"
    assert payload["contracts"]["writes"] == "operational_routes"


def test_react_clienti_delete_actions_presenti_e_endpoint_json_elimina(tmp_path: Path):
    source = Path("frontend/src/components/AnagraficaClientiPage.tsx").read_text(encoding="utf-8")
    data_source = Path("frontend/src/clientiData.ts").read_text(encoding="utf-8")

    assert "Elimina selezione" in source
    assert "deleteCliente" in source
    assert "/api/v1/ui/clienti/delete" in data_source

    app = _app(tmp_path)
    _crea_operatore(app)
    cliente_repo = GestioneClienti(db_path=app.config["CLIENTI_DB"])
    cliente_1 = cliente_repo.nuovo(TipoCliente.PERSONA_FISICA, nome="Anna", cognome="Rossi")
    cliente_2 = cliente_repo.nuovo(TipoCliente.PERSONA_FISICA, nome="Luca", cognome="Bianchi")

    with app.test_client() as client:
        _login(client)
        payload = client.get("/api/v1/ui/clienti").get_json()
        rows = {item["id"]: item for item in payload["items"]}
        assert rows[cliente_1.id]["deleteHref"].endswith(f"/clienti/{cliente_1.id}/elimina")
        response = client.post("/api/v1/ui/clienti/delete", json={"ids": [cliente_1.id, cliente_2.id]})
        payload_after = client.get("/api/v1/ui/clienti").get_json()

    assert response.status_code == 200
    result = response.get_json()
    assert result["ok"] is True
    assert set(result["deleted"]) == {cliente_1.id, cliente_2.id}
    cliente_ids_after = {item["id"] for item in payload_after["items"]}
    assert cliente_1.id not in cliente_ids_after
    assert cliente_2.id not in cliente_ids_after


def test_react_soggetti_delete_actions_presenti_e_endpoint_json_elimina(tmp_path: Path):
    source = Path("frontend/src/components/SoggettiPage.tsx").read_text(encoding="utf-8")
    data_source = Path("frontend/src/soggettiData.ts").read_text(encoding="utf-8")

    assert "Elimina selezione" in source
    assert "deleteSoggetto" in source
    assert "/api/v1/ui/soggetti/delete" in data_source

    app = _app(tmp_path)
    _crea_operatore(app)
    soggetti = GestioneSoggetti(app.config["SOGGETTI_DB"], app.config["SOGGETTI_PARTI_DB"])
    soggetto_1 = soggetti.crea(TipoSoggetto.PERSONA_FISICA, nome="Mario", cognome="Verdi")
    soggetto_2 = soggetti.crea(TipoSoggetto.PERSONA_FISICA, nome="Giulia", cognome="Neri")

    with app.test_client() as client:
        _login(client)
        payload = client.get("/api/v1/ui/soggetti").get_json()
        rows = {item["id"]: item for item in payload["items"]}
        assert rows[soggetto_1.id]["deleteHref"].endswith(f"/soggetti/{soggetto_1.id}/elimina")
        response = client.post("/api/v1/ui/soggetti/delete", json={"ids": [soggetto_1.id, soggetto_2.id]})
        payload_after = client.get("/api/v1/ui/soggetti").get_json()

    assert response.status_code == 200
    result = response.get_json()
    assert result["ok"] is True
    assert set(result["deleted"]) == {soggetto_1.id, soggetto_2.id}
    soggetti_ids_after = {item["id"] for item in payload_after["items"]}
    assert soggetto_1.id not in soggetti_ids_after
    assert soggetto_2.id not in soggetti_ids_after


def test_react_fascicolo_relata_notifica_monitorata_in_ui_e_payload():
    page_source = Path("frontend/src/components/FascicoliPage.tsx").read_text(encoding="utf-8")
    data_source = Path("frontend/src/fascicoliData.ts").read_text(encoding="utf-8")
    bridge_source = Path("web/services/react_fascicoli_bridge.py").read_text(encoding="utf-8")

    assert "Relata notifica" in page_source
    assert "NotificationRelataMonitor" in page_source
    assert "relataListHref" in page_source
    assert "openDetailSectionById(sectionId)" in page_source
    assert "openQualityDestination" in page_source
    assert "summary.focus({ preventScroll: true })" in page_source
    assert "if (normalized === 'cliente') return data.client?.href || '#cliente'" in page_source
    assert "Modifica dati fascicolo" in page_source
    assert "Collega un cliente al fascicolo" in page_source
    assert "notificationRelata" in data_source
    assert "relataStatusLabel" in data_source
    assert '"notificationRelata": notification_relata' in bridge_source
    assert '"relataStatusLabel": "Provvedimento da scaricare dal portale"' in bridge_source
    assert '"relata_notifica": relata_count' in bridge_source


def test_react_fascicolo_documenti_non_duplica_chiamata_lex_lazy():
    page_source = Path("frontend/src/components/FascicoliPage.tsx").read_text(encoding="utf-8")

    assert "function initialDetailIncludesFromHash()" in page_source
    assert "lazySectionForDetailHash(currentDetailHashSectionId())" in page_source
    assert "case 'documenti':" in page_source
    assert "return 'documenti'" in page_source
    assert "for (const section of initialIncludes) loadLazySection(section)" in page_source
    assert "getFascicoloDetail(id, { confirmRevision: true })" in page_source
    assert "onOpen={() => { loadLazySection('documenti'); loadLazySection('lex') }}" in page_source
    assert "defaultOpen={activeHashSection === 'documenti'}" in page_source
    assert "window.addEventListener('hashchange', openHashSection)" in page_source
    assert "if (pending.has(section) || lazyLoadedSections.current.has(section)) return" in page_source
    assert "lexIndexing: section === 'lex' ? payload.lexIndexing : current.lexIndexing" in page_source


def test_manifest_vite_riletto_solo_quando_cambia_la_build(tmp_path: Path, monkeypatch):
    """Il manifest React resta in cache tra i render e si ricarica al cambio build."""

    from web.blueprints import react_shell as shell

    app = _app(tmp_path)
    manifest_path = Path(app.static_folder) / "react" / ".vite" / "manifest.json"
    if not manifest_path.exists():
        import pytest

        pytest.skip("Build React non presente: manifest Vite non disponibile.")

    shell._MANIFEST_CACHE.clear()
    shell._ROUTE_ASSETS_CACHE.clear()

    letture: list[str] = []
    read_text_originale = Path.read_text

    def _conta_letture(self, *args, **kwargs):
        if self == manifest_path:
            letture.append(str(self))
        return read_text_originale(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", _conta_letture)

    with app.test_request_context("/fascicoli"):
        primo = shell._vite_entry("/fascicoli")
        for _ in range(4):
            shell._vite_entry("/fascicoli")

    assert primo["ready"] is True
    assert len(letture) == 1

    # Nuova build: la firma (mtime, size) cambia e il manifest viene riletto.
    stat = manifest_path.stat()
    import os

    os.utime(manifest_path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
    with app.test_request_context("/fascicoli"):
        dopo = shell._vite_entry("/fascicoli")

    assert dopo["ready"] is True
    assert dopo["entry_file"] == primo["entry_file"]
    assert len(letture) == 2


def test_asset_route_react_non_condividono_liste_mutabili(tmp_path: Path):
    """La cache degli asset per route non deve esporre le liste interne ai chiamanti."""

    from web.blueprints import react_shell as shell

    app = _app(tmp_path)
    manifest_path = Path(app.static_folder) / "react" / ".vite" / "manifest.json"
    if not manifest_path.exists():
        import pytest

        pytest.skip("Build React non presente: manifest Vite non disponibile.")

    with app.test_request_context("/fascicoli"):
        primo = shell._vite_entry("/fascicoli")
        attesi = list(primo["preload_js"])
        primo["preload_js"].append("/static/react/assets/finto.js")
        secondo = shell._vite_entry("/fascicoli")

    assert secondo["preload_js"] == attesi


def _url_react_effettivamente_richiesti(html: str, assets_dir: Path) -> set[str]:
    """URL che il browser richiede davvero: import dinamici dell'entry e import statici dei chunk."""

    # Vite 8 emette alcuni import differiti con template literal: entrambi i
    # formati producono una richiesta reale del browser e devono concorrere
    # al controllo dei modulepreload.
    visti = set(re.findall(r'import\((?:"|`)(/static/react/assets/[^"`]+)(?:"|`)', html))
    frontiera = list(visti)
    while frontiera:
        corrente = frontiera.pop()
        file_chunk = assets_dir / corrente.split("/")[-1]
        if not file_chunk.exists():
            continue
        codice = file_chunk.read_text(encoding="utf-8", errors="replace")
        riferimenti = set(re.findall(r'from(?:"|`)\./([^"`]+)(?:"|`)', codice))
        riferimenti |= set(re.findall(r'import\((?:"|`)\./([^"`]+)(?:"|`)', codice))
        # Import per soli effetti collaterali (`import"./chunk.js"`): anche questi il browser li scarica.
        riferimenti |= set(re.findall(r'import(?:"|`)\./([^"`]+)(?:"|`)', codice))
        for rel in riferimenti:
            nuovo = "/static/react/assets/" + rel
            if nuovo not in visti:
                visti.add(nuovo)
                frontiera.append(nuovo)
    return visti


def test_modulepreload_react_combacia_con_gli_url_realmente_richiesti(tmp_path: Path):
    """Il `modulepreload` deve puntare esattamente all'URL che il browser scaricherà.

    Gli asset Vite hanno il contenuto nell'hash del nome, quindi non vogliono
    `?v=`: aggiungerlo faceva puntare il preload a un URL diverso da quello degli
    import, così il preload non veniva mai riusato e ogni chunk di rotta finiva
    scaricato due volte al primo caricamento (195 kB gzip solo su `/fascicoli`).
    """

    import pytest

    app = _app(tmp_path)
    assets_dir = Path(app.static_folder) / "react" / "assets"
    if not (Path(app.static_folder) / "react" / ".vite" / "manifest.json").exists():
        pytest.skip("Build React non presente: manifest Vite non disponibile.")

    _crea_operatore(app)
    with app.test_client() as client:
        _login(client)
        for route in ("/fascicoli", "/agenda", "/clienti"):
            html = client.get(route).get_data(as_text=True)
            preload = set(re.findall(r'rel="modulepreload" href="([^"]+)"', html))
            assert preload, f"nessun modulepreload su {route}"
            assert not [href for href in preload if "?" in href], (
                f"modulepreload con query su {route}: l'hash nel nome file basta a invalidare"
            )
            richiesti = _url_react_effettivamente_richiesti(html, assets_dir)
            sprecati = sorted(preload - richiesti)
            assert not sprecati, f"preload non riusati su {route}: {sprecati}"


def test_css_react_hashed_usano_solo_identita_della_release(tmp_path: Path):
    """Un precedente 404 non sopravvive al rilascio; nessun cache bust casuale."""

    import pytest

    app = _app(tmp_path)
    if not (Path(app.static_folder) / "react" / ".vite" / "manifest.json").exists():
        pytest.skip("Build React non presente: manifest Vite non disponibile.")

    _crea_operatore(app)
    with app.test_client() as client:
        _login(client)
        html = client.get("/fascicoli").get_data(as_text=True)

    hashed = re.findall(r'<link rel="stylesheet" href="(/static/react/[^"]+)"', html)
    assert hashed, "nessun CSS React nella shell"
    from urllib.parse import parse_qs, urlsplit

    manifest = json.loads((Path(app.static_folder) / "react" / ".vite" / "manifest.json").read_text(encoding="utf-8"))
    # I lettori nativi sono entry indipendenti: solo la entry React identifica
    # la release della shell, a prescindere dall'ordine del manifest.
    entry = manifest.get("index.html") or manifest.get("src/main.tsx")
    assert entry and entry.get("isEntry"), "entry principale React assente"
    release = entry["file"]
    assert all(parse_qs(urlsplit(href).query) == {"release": [release]} for href in hashed)
    # `app.css` non è versionato nel nome: lì il `?v=` serve e deve restare.
    assert re.search(r'/static/css/app\.css\?v=', html)


def test_shell_react_risponde_304_quando_il_browser_ha_gia_il_documento(tmp_path: Path):
    """Navigazione ripetuta sulla stessa rotta: 304 invece dell'intero documento."""

    app = _app(tmp_path)
    _crea_operatore(app)
    with app.test_client() as client:
        _login(client)
        prima = client.get("/fascicoli")
        etag = prima.headers.get("ETag")
        assert prima.status_code == 200
        assert etag

        ripetuta = client.get("/fascicoli", headers={"If-None-Match": etag})
        assert ripetuta.status_code == 304
        assert ripetuta.get_data() == b""

        # Un ETag non corrispondente deve sempre riportare il corpo completo.
        diverso = client.get("/fascicoli", headers={"If-None-Match": '"non-corrispondente"'})
        assert diverso.status_code == 200
        assert len(diverso.get_data()) == len(prima.get_data())

        # L'ETag di una rotta non deve valere per un'altra.
        altra = client.get("/agenda", headers={"If-None-Match": etag})
        assert altra.status_code == 200
        assert altra.get_data()


def test_shell_react_non_puo_essere_mostrata_senza_rivalidare(tmp_path: Path):
    """La cache è ammessa solo con rivalidazione: mai contenuto servito al buio."""

    app = _app(tmp_path)
    _crea_operatore(app)
    with app.test_client() as client:
        _login(client)
        response = client.get("/fascicoli")

    cache_control = response.headers.get("Cache-Control", "")
    assert "no-cache" in cache_control, cache_control
    assert "private" in cache_control, cache_control
    assert "max-age=0" in cache_control, cache_control
    # Nessuna finestra di riuso senza contattare il server.
    assert not re.search(r"max-age=(?!0\b)\d+", cache_control), cache_control
    assert "public" not in cache_control, cache_control
    # La voce di cache deve dipendere dalla sessione, mai riusata per altri.
    assert "Cookie" in response.headers.get("Vary", "")


def test_logout_ripulisce_la_cache_del_browser(tmp_path: Path):
    """Su postazione condivisa il documento con dati utente non deve sopravvivere al logout."""

    app = _app(tmp_path)
    _crea_operatore(app)
    with app.test_client() as client:
        _login(client)
        client.get("/fascicoli")
        uscita = client.post("/logout")

    assert uscita.status_code in {301, 302}
    assert uscita.headers.get("Clear-Site-Data") == '"cache"'


@pytest.mark.parametrize("template_name", ["base.html", "react_shell.html"])
def test_lex_script_cache_key_tracks_published_content(template_name):
    """Le correzioni Lex arrivano anche a browser con lo script in cache."""
    root = Path(__file__).resolve().parents[1]
    script = root / "web/static/js/pct-lex-assistant.js"
    digest = hashlib.sha256(script.read_bytes()).hexdigest()[:16]
    template = (root / "web/templates" / template_name).read_text(encoding="utf-8")
    reference = re.search(r'<script src="/static/js/pct-lex-assistant\.js\?([^"]+)"', template)
    assert reference is not None
    assert f"lex_status={digest}" in reference.group(1)
