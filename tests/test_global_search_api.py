from contextlib import closing
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest

from pct.auth import GestioneUtenti, RuoloUtente, TUTTI_PERMESSI
from pct.clienti import TipoCliente
from pct.condivisione import RuoloCondivisione
from pct.fascicoli import Documento, TipoDocumento, TipoFascicolo
from pct.global_search.adapters import DocumentiSearchAdapter, FattureSearchAdapter
from pct.global_search.models import GlobalSearchDocument
from pct.global_search.repository import GlobalSearchRepository
from pct.global_search.service import default_global_search_db_path
from web.app import create_app


def _cfg_web(tmp_path: Path) -> dict:
    return {
        "TESTING": True,
        "SECRET_KEY": "test",
        "PCT_DATA_ROOT": str(tmp_path),
        "TENANTS_REGISTRY": str(tmp_path / "tenants.json"),
        "BOOTSTRAP_ADMIN_PASSWORD": "admin",
        "BOOTSTRAP_ADMIN_CREDENTIALS_PATH": str(tmp_path / "bootstrap_admin.json"),
        "AUTH_DB": str(tmp_path / "utenti.json"),
        "AUDIT_DB": str(tmp_path / "audit.json"),
        "CLIENTI_DB": str(tmp_path / "clienti.json"),
        "CONDIVISIONI_DB": str(tmp_path / "condivisioni.json"),
        "FASCICOLI_DB": str(tmp_path / "fascicoli.json"),
        "FASCICOLI_DOCS": str(tmp_path / "docs"),
        "FASCICOLI_ARCH": str(tmp_path / "arch"),
        "AGENDA_DB": str(tmp_path / "agenda.json"),
        "SCADENZIARIO_DB": str(tmp_path / "scadenze.json"),
        "TIMESHEET_DB": str(tmp_path / "timesheet.json"),
        "PREVENTIVI_DB": str(tmp_path / "preventivi.json"),
        "FATTURAZIONE_DB": str(tmp_path / "fatturazione.json"),
        "PAGAMENTI_DIR": str(tmp_path / "pagamenti"),
        "MESSAGGI_DB": str(tmp_path / "messaggi.json"),
        "EMAIL_CASELLA_DB": str(tmp_path / "email" / "casella.json"),
        "SEARCH_INDEX": str(tmp_path / "search" / "index.db"),
        "SOGGETTI_DB": str(tmp_path / "soggetti.json"),
        "SOGGETTI_PARTI_DB": str(tmp_path / "parti.json"),
        "PST_IMPORT_DIR": str(tmp_path / "pst_import"),
        "VALIDATION_RUNS_DB": str(tmp_path / "validation_runs.json"),
        "LEGAL_INTELLIGENCE_DB": str(tmp_path / "intelligence" / "motori.json"),
        "NORMATIVE_TABLES_DB": str(tmp_path / "intelligence" / "tabelle_normative.json"),
        "GIURISPRUDENZA_DB": str(tmp_path / "giurisprudenza.json"),
        "TEMPLATE_ATTI_DB": str(tmp_path / "template_atti" / "templates.json"),
        "STUDIO_CONFIG": str(tmp_path / "config" / "studio.json"),
        "CALENDAR_SYNC_DB": str(tmp_path / "calendar_sync.json"),
        "WIZARD_PRO_DB": str(tmp_path / "wizard_pro.json"),
        "PDP_PENALE_DB": str(tmp_path / "penale" / "pdp_penale.db"),
        "TELEMATICO_DB": str(tmp_path / "telematico" / "workflow.db"),
        "PORTALE_DB": str(tmp_path / "portale" / "portali.json"),
        "PORTALE_UPLOADS": str(tmp_path / "portale" / "uploads"),
        "UFFICI_GIUDIZIARI_DB": str(tmp_path / "uffici.json"),
        "REGINDE_DB": str(tmp_path / "reginde.json"),
    }


def _crea_utente(app, *, username="operatore", permessi=None):
    with app.app_context():
        gestore = GestioneUtenti(
            db_path=app.config["AUTH_DB"],
            audit_path=app.config["AUDIT_DB"],
            secret_key=app.secret_key,
            bootstrap_admin_password=app.config["BOOTSTRAP_ADMIN_PASSWORD"],
            bootstrap_admin_credentials_path=app.config["BOOTSTRAP_ADMIN_CREDENTIALS_PATH"],
        )
        return gestore.crea(
            username=username,
            password="Operatore123!",
            ruolo=RuoloUtente.AMMINISTRATORE if permessi is None else RuoloUtente.SEGRETERIA,
            permessi_extra=list(permessi or []),
            permessi_negati=[] if permessi is None else [
                key for _, key, _ in TUTTI_PERMESSI if key not in permessi
            ],
            must_change_password=False,
        )


def test_api_global_search_restituisce_json_e_pagina_renderizza(tmp_path, monkeypatch):
    app = create_app(_cfg_web(tmp_path))
    _crea_utente(app)
    from web.helpers import get_clienti

    with app.app_context():
        cliente = get_clienti().nuovo(TipoCliente.PERSONA_FISICA, nome="Mario", cognome="Rossi")
    repo = GlobalSearchRepository(default_global_search_db_path(app.config["SEARCH_INDEX"]))
    try:
        repo.upsert_document(
            GlobalSearchDocument(
                tenant_id="default",
                entity_type="cliente",
                entity_id=cliente.id,
                title="Mario Rossi",
                body="Codice fiscale RSSMRA80A01H501U",
                source_module="clienti",
                source_url=f"/clienti/{cliente.id}",
                metadata={"codice_fiscale": "RSSMRA80A01H501U"},
            )
        )
    finally:
        repo.close()

    original_stats = GlobalSearchRepository.stats
    tenants_read = []

    def count_stats(repository, tenant_id):
        tenants_read.append(tenant_id)
        return original_stats(repository, tenant_id)

    monkeypatch.setattr(GlobalSearchRepository, "stats", count_stats)
    with app.test_client() as client:
        client.post("/login", data={"username": "operatore", "password": "Operatore123!"}, follow_redirects=True)
        tenants_read.clear()
        response = client.get("/api/global-search?q=RSSMRA80A01H501U")
        assert response.status_code == 200
        payload = response.get_json()
        assert payload["ok"] is True
        assert payload["results"][0]["entity_type"] == "cliente"
        assert payload["stats"]["fts_enabled"] is True
        assert payload["stats"]["last_indexed_at"]
        assert tenants_read == ["default"]

        page = client.get("/global-search?q=Rossi")
        assert page.status_code == 200
        html = page.get_data(as_text=True)
        assert '<html lang="it" class="react-shell-document">' in html
        assert 'id="root"' in html

        classic_page = client.get("/global-search?q=Rossi&_legacy=1")
        assert classic_page.status_code == 200
        assert "Ricerca Studio" in classic_page.get_data(as_text=True)



def test_tipi_ricerca_raggruppa_agenda_e_comunicazioni():
    from web.blueprints.global_search import tipi_ricerca

    assert tipi_ricerca("agenda") == ["appuntamento", "udienza"]
    assert tipi_ricerca("comunicazioni") == ["comunicazione", "pec", "email"]
    assert tipi_ricerca("scadenze") == ["scadenza"]


def _login_ricerca(client, utente):
    response = client.post(
        "/login", data={"username": utente.username, "password": "Operatore123!"},
        follow_redirects=False,
    )
    assert response.status_code == 302
    with client.session_transaction() as session:
        assert session["user_id"] == utente.id


def _indice_documenti_vivi(app, utente, *, negati=0, visibili=3):
    """Dominio e condivisione persistiti; nessun documento o archivio reale."""
    from web.helpers import get_clienti, get_fascicoli

    path = default_global_search_db_path(app.config["SEARCH_INDEX"])
    app.config["GLOBAL_SEARCH_INDEX"] = str(path)
    with app.app_context():
        clienti = get_clienti()
        condiviso = clienti.nuovo(TipoCliente.PERSONA_FISICA, nome="Cliente", cognome="Condiviso")
        escluso = clienti.nuovo(TipoCliente.PERSONA_FISICA, nome="Cliente", cognome="Escluso")
        fascicoli = get_fascicoli()
        ammesso = fascicoli.nuovo("Fonte ammessa", TipoFascicolo.CIVILE, id_cliente=condiviso.id)
        negato = fascicoli.nuovo("Fonte negata", TipoFascicolo.CIVILE, id_cliente=escluso.id)
        condivisioni = app.extensions["core_runtime"]["get_condivisioni"]()
        condivisioni.condividi(
            condiviso.id, utente.id, utente.username, "Utente sintetico",
            RuoloCondivisione.LETTURA, "fixture",
        )

        def documento(fid, ident, titolo, *, eliminato=False):
            relativo = f"{fid}/{ident}.txt"
            originale = Path(app.config["FASCICOLI_DOCS"]) / relativo
            originale.parent.mkdir(parents=True, exist_ok=True)
            contenuto = b"Contenuto sintetico ricercasintetica"
            originale.write_bytes(contenuto)
            return Documento(
                id=ident, nome=titolo + ".txt", tipo=TipoDocumento.ALTRO, percorso=relativo,
                dimensione_bytes=len(contenuto), hash_sha256=sha256(contenuto).hexdigest(),
                eliminato_il="2026-12-08T10:00:00" if eliminato else "",
            )

        documenti_ammessi = [
            documento(ammesso.id, f"visibile-{n:03}", f"ricercasintetica Visibile{n:03}")
            for n in range(visibili)
        ]
        documenti_ammessi += [
            documento(ammesso.id, "proprio", "ricercasintetica Proprietario proprio"),
            documento(ammesso.id, "altrui", "ricercasintetica Proprietario altrui"),
            documento(ammesso.id, "eliminato", "ricercasintetica Eliminato", eliminato=True),
        ]
        fascicoli.aggiorna(ammesso.id, documenti=documenti_ammessi)
        fascicoli.aggiorna(negato.id, documenti=[
            documento(negato.id, f"negato-{n:03}", f"ricercasintetica Negato{n:03}")
            for n in range(negati)
        ])
        righe = DocumentiSearchAdapter().collect({"tenant_id": "default", "fascicoli": fascicoli})

    with closing(GlobalSearchRepository(path)) as repository:
        assert repository.fts_enabled, "Questi test devono esercitare davvero SQLite FTS5."
        # L'ordine di inserimento governa anche il tie-break FTS a parità di rango.
        for riga in sorted(righe, key=lambda item: (item.fascicolo_id != negato.id, item.entity_id)):
            riga.body = "Contenuto sintetico ricercasintetica"
            riga.updated_at = "2026-12-09" if riga.fascicolo_id == negato.id else "2026-12-08"
            if riga.entity_id.endswith(":proprio"):
                riga.visibility = "privato"
                riga.metadata["owner_id"] = utente.id
            if riga.entity_id.endswith(":altrui"):
                riga.visibility = "privato"
                riga.metadata["owner_id"] = "altro-utente"
            repository.upsert_document(riga)
        base = next(riga for riga in righe if riga.entity_id == f"{ammesso.id}:visibile-000")
        for extra in [
            replace(base, tenant_id="studio-estraneo", title="ricercasintetica Altrostudio"),
            replace(base, entity_id="assente:documento", fascicolo_id="assente",
                    title="ricercasintetica Fascicoloscomparso"),
            replace(base, entity_id=f"{negato.id}:visibile-000",
                    title="ricercasintetica Collegamentodiscordante"),
        ]:
            repository.upsert_document(extra)
    ammessi = {f"{ammesso.id}:visibile-{n:03}" for n in range(visibili)} | {f"{ammesso.id}:proprio"}
    urls = {
        ident: f"/fascicoli/{ammesso.id}/documenti/{ident.partition(':')[2]}/visualizza"
        for ident in ammessi
    }
    return SimpleNamespace(
        path=path, fascicolo=ammesso.id, cliente=condiviso.id, negato=negato.id,
        ammessi=ammessi, urls=urls, proprio=f"{ammesso.id}:proprio",
    )


def _motore_http(monkeypatch, motore):
    original_init = GlobalSearchRepository.__init__

    def apri(repository, *args, **kwargs):
        original_init(repository, *args, **kwargs)
        assert repository.fts_enabled, "SQLite FTS5 deve essere disponibile anche in lettura."
        repository.fts_enabled = motore == "fts"

    monkeypatch.setattr(GlobalSearchRepository, "__init__", apri)


def _vietate_elaborazioni_get(monkeypatch, app):
    from pct.global_search.service import GlobalSearchService
    from web.blueprints import global_search
    from web.services import topbar_operational

    def vietato(*args, **kwargs):
        raise AssertionError("Una GET di ricerca non deve inizializzare o reindicizzare le sorgenti.")

    monkeypatch.setattr(global_search, "_context", vietato)
    monkeypatch.setattr(topbar_operational, "_global_search_context", vietato)
    monkeypatch.setattr(GlobalSearchService, "reindex", vietato)
    monkeypatch.setattr(GlobalSearchRepository, "_ensure_schema", vietato)
    documents_root = Path(app.config["FASCICOLI_DOCS"]).resolve()
    for method in ("read_text", "read_bytes"):
        original = getattr(Path, method)

        def leggi(path, *args, _original=original, **kwargs):
            assert not path.resolve().is_relative_to(documents_root), "Rilettura inattesa dell'originale"
            return _original(path, *args, **kwargs)

        monkeypatch.setattr(Path, method, leggi)


@pytest.mark.parametrize("motore", ["fts", "like"])
def test_http_ricerca_e_suggerimenti_filtrano_prima_della_quota(tmp_path, monkeypatch, motore):
    app = create_app(_cfg_web(tmp_path))
    utente = _crea_utente(app, permessi={"fascicoli.leggi"})
    dati = _indice_documenti_vivi(app, utente, negati=310, visibili=105)
    prima = dati.path.read_bytes()
    _motore_http(monkeypatch, motore)

    with app.test_client() as client:
        _login_ricerca(client, utente)
        for limit in (1, 20, 100):
            response = client.get("/api/global-search", query_string={"q": "ricercasintetica", "limit": limit})
            assert response.status_code == 200
            payload = response.get_json()
            assert payload["ok"] is True
            assert payload["total"] == limit == len(payload["results"])
            assert {row["entity_id"] for row in payload["results"]} <= dati.ammessi
            assert "stats" not in payload
            assert all(row["tenant_id"] == "default" for row in payload["results"])
            assert all(row["url"] == dati.urls[row["entity_id"]] for row in payload["results"])
            if limit == 1:
                _vietate_elaborazioni_get(monkeypatch, app)
            ripetuta = client.get("/api/global-search", query_string={"q": "ricercasintetica", "limit": limit})
            assert [row["entity_id"] for row in ripetuta.get_json()["results"]] == [
                row["entity_id"] for row in payload["results"]
            ]
        for limit in (1, 8):
            response = client.get("/api/global-search/suggest", query_string={"q": "ricercasintetica", "limit": limit})
            assert response.status_code == 200
            payload = response.get_json()
            assert payload["ok"] is True
            assert len(payload["suggestions"]) == limit
            assert all(row["url"] in dati.urls.values() for row in payload["suggestions"])

        proprio = client.get("/api/global-search/suggest?q=Proprietario").get_json()
        assert [row["url"] for row in proprio["suggestions"]] == [dati.urls[dati.proprio]]
        topbar = client.get("/api/search/global?q=ricercasintetica&limit=8")
        assert topbar.status_code == 200
        assert topbar.get_json()["total"] == 8
        assert all(row["href"] in dati.urls.values() for row in topbar.get_json()["results"])
        assert client.get(f"/api/global-search?q=ricercasintetica&fascicolo={dati.negato}").status_code == 404
        filtrata = client.get(
            "/api/global-search", query_string={"q": "ricercasintetica", "type": "documenti", "fascicolo": dati.fascicolo},
        ).get_json()
        assert filtrata["ok"] is True and filtrata["results"]
        assert {row["entity_id"] for row in filtrata["results"]} <= dati.ammessi
        for endpoint, key in (
            ("/api/global-search", "results"), ("/api/global-search/suggest", "suggestions"),
            ("/api/search/global", "results"),
        ):
            nessuna = client.get(endpoint, query_string={"q": "nessunarispostanelcampione"}).get_json()
            assert nessuna["ok"] is True and nessuna[key] == []
            assert not nessuna.get("indexing_required", False)
    assert dati.path.read_bytes() == prima


def test_http_ricerca_dominio_economico_non_permesso_non_compare(tmp_path):
    app = create_app(_cfg_web(tmp_path))
    limitato = _crea_utente(app, username="agenda", permessi={"agenda.leggi"})
    amministratore = _crea_utente(app)
    path = default_global_search_db_path(app.config["SEARCH_INDEX"])
    righe = FattureSearchAdapter().collect({
        "tenant_id": "default",
        "fatturazione": SimpleNamespace(tutte=lambda: [{
            "id": "fattura-sintetica", "numero": "ECONOMIARISERVATA",
            "totale": "987654.32", "note": "Informazione economica sintetica riservata",
        }]),
    })
    assert len(righe) == 1 and righe[0].visibility == "studio"
    with closing(GlobalSearchRepository(path)) as repository:
        repository.upsert_document(righe[0])

    for utente, ammesso in ((limitato, False), (amministratore, True)):
        with app.test_client() as client:
            _login_ricerca(client, utente)
            for endpoint, key in (
                ("/api/global-search", "results"), ("/api/global-search/suggest", "suggestions"),
                ("/api/search/global", "results"),
            ):
                response = client.get(endpoint, query_string={"q": "ECONOMIARISERVATA"})
                assert response.status_code == 200
                payload = response.get_json()
                assert payload["ok"] is True
                assert bool(payload[key]) is ammesso
                if not ammesso:
                    assert "ECONOMIARISERVATA" not in str(payload[key])
                    assert "987654.32" not in str(payload)
            negato = client.get("/api/global-search?q=ECONOMIARISERVATA&type=economia").get_json()
            assert bool(negato["results"]) is ammesso


def test_http_ricerca_rispetta_documento_corrente_senza_reindicizzare(tmp_path):
    from web.helpers import get_fascicoli

    app = create_app(_cfg_web(tmp_path))
    utente = _crea_utente(app, permessi={"fascicoli.leggi"})
    dati = _indice_documenti_vivi(app, utente)
    prima = dati.path.read_bytes()
    with app.test_client() as client:
        _login_ricerca(client, utente)
        ricerca = client.get("/api/global-search?q=Visibile000")
        assert ricerca.status_code == 200
        risultati = ricerca.get_json()["results"]
        assert len(risultati) == 1
        url = risultati[0]["url"]
        # Apertura reale con lo stesso lettore; qui la lettura dell'originale è richiesta.
        aperto = client.get(url)
        assert aperto.status_code == 200
        scaricato = client.get(url, query_string={"download": "1"})
        assert scaricato.status_code == 200
        assert scaricato.data == b"Contenuto sintetico ricercasintetica"
        assert "attachment" in scaricato.headers["Content-Disposition"]
        with app.app_context():
            gestore = get_fascicoli()
            fascicolo = gestore.get(dati.fascicolo)
            documento = next(doc for doc in fascicolo.documenti if doc.id == "visibile-000")
            documento.eliminato_il = "2026-12-09T10:00:00"
            gestore.aggiorna(fascicolo.id, documenti=fascicolo.documenti)
        for endpoint, key in (
            ("/api/global-search", "results"), ("/api/global-search/suggest", "suggestions"),
            ("/api/search/global", "results"),
        ):
            response = client.get(endpoint, query_string={"q": "Visibile000"})
            assert response.status_code == 200
            assert response.get_json()["ok"] is True
            assert response.get_json()[key] == []
        assert client.get("/api/global-search?q=Visibile001").get_json()["results"]
    assert dati.path.read_bytes() == prima


def test_http_ricerca_resolver_guasto_non_restituisce_risultati_non_filtrati(tmp_path, monkeypatch):
    app = create_app(_cfg_web(tmp_path))
    utente = _crea_utente(app, permessi={"fascicoli.leggi"})
    _indice_documenti_vivi(app, utente)

    def guasto():
        raise OSError("Resolver sintetico indisponibile")

    with app.test_client() as client:
        _login_ricerca(client, utente)
        monkeypatch.setattr("web.helpers.get_fascicoli", guasto)
        for endpoint, key, status in (
            ("/api/global-search", "results", 200),
            ("/api/global-search/suggest", "suggestions", 200),
            ("/api/search/global", "results", 503),
        ):
            response = client.get(endpoint, query_string={"q": "Visibile000"})
            assert response.status_code == status
            payload = response.get_json()
            assert payload["ok"] is False
            assert not payload.get(key)
            assert "Visibile000" not in str(payload)
            assert "Resolver sintetico" not in str(payload)


def test_http_ricerca_indice_assente_non_crea_file_ne_elabora_sorgenti(tmp_path, monkeypatch):
    app = create_app(_cfg_web(tmp_path))
    utente = _crea_utente(app)
    path = tmp_path / "indice-assente" / "global_search.db"
    app.config["GLOBAL_SEARCH_INDEX"] = str(path)
    with app.test_client() as client:
        _login_ricerca(client, utente)
        _vietate_elaborazioni_get(monkeypatch, app)
        for endpoint, key in (
            ("/api/global-search", "results"), ("/api/global-search/suggest", "suggestions"),
            ("/api/search/global", "results"),
        ):
            response = client.get(endpoint, query_string={"q": "ricercasintetica"})
            assert response.status_code == 200
            payload = response.get_json()
            assert payload["ok"] is True
            assert payload["indexing_required"] is True
            assert payload[key] == []
            assert not path.exists()
    assert not path.parent.exists()


def test_http_ricerca_lettore_non_puo_avviare_reindicizzazione(tmp_path, monkeypatch):
    from pct.global_search.service import GlobalSearchService

    app = create_app(_cfg_web(tmp_path))
    utente = _crea_utente(app, permessi={"fascicoli.leggi"})
    chiamate = []

    def vietato(*args, **kwargs):
        chiamate.append(True)
        raise AssertionError("Reindicizzazione non autorizzata")

    monkeypatch.setattr(GlobalSearchService, "reindex", vietato)
    monkeypatch.setattr(GlobalSearchService, "reindex_entity", vietato)
    with app.test_client() as client:
        _login_ricerca(client, utente)
        assert client.post("/api/global-search/reindex").status_code == 403
        assert client.post("/api/global-search/reindex/entity", json={
            "entity_type": "documento", "entity_id": "fascicolo:documento",
        }).status_code == 403
    assert chiamate == []


def test_http_ricerca_indice_pronto_ma_vuoto_nel_tenant_richiede_aggiornamento(tmp_path, monkeypatch):
    app = create_app(_cfg_web(tmp_path))
    utente = _crea_utente(app, permessi={"fascicoli.leggi"})
    path = default_global_search_db_path(app.config["SEARCH_INDEX"])
    with closing(GlobalSearchRepository(path)) as repository:
        repository.upsert_document(GlobalSearchDocument(
            tenant_id="studio-estraneo", entity_type="fascicolo", entity_id="altro",
            title="ricercasintetica Altrostudio", source_url="/fascicoli/altro",
        ))
    prima = path.read_bytes()
    with app.test_client() as client:
        _login_ricerca(client, utente)
        _vietate_elaborazioni_get(monkeypatch, app)
        for endpoint, key in (
            ("/api/global-search", "results"), ("/api/global-search/suggest", "suggestions"),
            ("/api/search/global", "results"),
        ):
            response = client.get(endpoint, query_string={"q": "ricercasintetica"})
            assert response.status_code == 200
            payload = response.get_json()
            assert payload["ok"] is True and payload[key] == []
            assert payload["indexing_required"] is True
    assert path.read_bytes() == prima
