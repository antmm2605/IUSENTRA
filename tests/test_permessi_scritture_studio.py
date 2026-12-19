"""Scritture dello studio fuori dall'area economica: ogni azione richiede il suo permesso (difetto n. 37).

Un profilo senza il permesso dell'azione riceve 403 e i dati restano come erano; chi ha il
permesso supera il controllo. Dove il controllo c'era già a un livello più basso (sito dello
studio, codice della firma remota) il test lo dimostra. Base: art. 32 GDPR,
art. 2-quaterdecies D.Lgs. 196/2003, art. 13 L. 247/2012.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from pct.auth import RuoloUtente
from pct.calendar_sync import GestioneCalendarSync
from pct.clienti import GestioneClienti, TipoCliente
from pct.fascicoli import GestioneFascicoli, TipoAttivita, TipoFascicolo
from pct.scadenziario import GestioneScadenziario, TipoTermine
from pct.soggetti import GestioneSoggetti, TipoSoggetto
from pct.template_atti import GestioneTemplateAtti
from tests.test_topbar_operational_api import _cfg_web, _create_user, _login
from web.app import create_app

JSON = {"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"}


def _fascicoli(app) -> GestioneFascicoli:
    return GestioneFascicoli(
        app.config["FASCICOLI_DB"], documents_dir=app.config["FASCICOLI_DOCS"], archive_dir=app.config["FASCICOLI_ARCH"],
    )


def _scadenze(app) -> GestioneScadenziario:
    return GestioneScadenziario(db_path=app.config["SCADENZIARIO_DB"])


def _modelli(app) -> GestioneTemplateAtti:
    return GestioneTemplateAtti(app.config["TEMPLATE_ATTI_DB"])


def _soggetti(app) -> GestioneSoggetti:
    return GestioneSoggetti(soggetti_path=app.config["SOGGETTI_DB"], parti_path=app.config["SOGGETTI_PARTI_DB"])


def _calendari(app) -> GestioneCalendarSync:
    return GestioneCalendarSync(app.config["CALENDAR_SYNC_DB"])


def _studio(app) -> dict:
    return json.loads(Path(app.config["STUDIO_CONFIG"]).read_text(encoding="utf-8"))


@pytest.fixture()
def studio(tmp_path):
    app = create_app(_cfg_web(tmp_path))
    _create_user(app, "admin2", "Admin12345!")
    _create_user(app, "avvocato", "Avvocato123!", ruolo=RuoloUtente.AVVOCATO)
    _create_user(app, "collaboratore", "Collabora123!", ruolo=RuoloUtente.COLLABORATORE)
    _create_user(app, "praticante", "Pratica123!", ruolo=RuoloUtente.PRATICANTE)
    _create_user(app, "contabile", "Contabile123!", ruolo=RuoloUtente.CONTABILE)
    cliente = GestioneClienti(app.config["CLIENTI_DB"]).nuovo(TipoCliente.PERSONA_FISICA, nome="Maria", cognome="Verdi")
    fascicoli = _fascicoli(app)
    civile = fascicoli.nuovo("Recupero credito Alfa", TipoFascicolo.CIVILE, id_cliente=cliente.id, nome_cliente=cliente.nome_completo)
    penale = fascicoli.nuovo("Difesa Beta", TipoFascicolo.PENALE, id_cliente=cliente.id, nome_cliente=cliente.nome_completo)
    attivita = fascicoli.aggiungi_attivita(civile.id, TipoAttivita.UDIENZA, "2027-03-10", "Prima udienza")
    scadenza = _scadenze(app).nuova("Memoria", TipoTermine.DEPOSITO_MEMORIA, "2027-02-01", id_fascicolo=civile.id)
    modello = _modelli(app).crea(titolo="Diffida", categoria="Civile ordinario", corpo="Testo della diffida")
    soggetto = _soggetti(app).crea(TipoSoggetto.PERSONA_FISICA, nome="Luca", cognome="Neri")
    profilo = _calendari(app).create_profile(nome="Esterno", provider="webcal", source_url="https://example.it/cal.ics")
    return app, {
        "cliente": cliente.id, "civile": civile.id, "penale": penale.id, "attivita": attivita.id, "scadenza": scadenza.id,
        "modello": modello.id, "soggetto": soggetto.id, "profilo": profilo["id"],
    }


def _scritture_negate_al_praticante(ids: dict) -> list[tuple[str, str, dict]]:
    """(percorso, modo, dati): modo ``form`` invia un modulo, ``json`` un corpo JSON."""
    civile, penale = ids["civile"], ids["penale"]
    return [
        # scadenze, soggetti, attività del fascicolo
        (f"/scadenziario/{ids['scadenza']}/elimina", "form", {}),
        ("/scadenziario/nuova", "form", {"titolo": "Nuova", "tipo": "DEPOSITO_ATTO", "data_scadenza": "2027-05-05"}),
        (f"/soggetti/{ids['soggetto']}/modifica", "form", {"nome": "Cambiato", "cognome": "Neri", "expected_revision": "x"}),
        ("/soggetti/nuovo", "form", {"tipo": "PERSONA_FISICA", "nome": "Altro", "cognome": "Soggetto"}),
        (f"/fascicoli/{civile}/attivita/{ids['attivita']}/esito", "form", {"esito": "FAVOREVOLE"}),
        (f"/fascicoli/{civile}/attivita/{ids['attivita']}/elimina", "form", {}),
        (f"/fascicoli/{civile}/attivita/aggiungi", "form", {"tipo": "UDIENZA", "data": "2027-04-01", "titolo": "Altra"}),
        # calendari esterni e impostazioni
        ("/impostazioni/calendario/profili", "form", {"nome": "Nuovo", "source_url": "https://example.it/x.ics"}),
        (f"/impostazioni/calendario/profili/{ids['profilo']}/elimina", "form", {}),
        (f"/impostazioni/calendario/profili/{ids['profilo']}/sync", "form", {}),
        ("/impostazioni/calendario/rigenera", "form", {}),
        ("/impostazioni", "form", {"_tab": "studio", "nome": "Studio Cambiato"}),
        ("/email/impostazioni", "form", {"smtp_host": "smtp.estraneo.example", "username": "x"}),
        ("/email/impostazioni/reset-smtp", "form", {}),
        # posta dello studio (il praticante la legge soltanto)
        ("/email/abc/cestino", "form", {}), ("/email/abc/ripristina", "form", {}), ("/email/abc/elimina", "form", {}),
        ("/email/scrivi", "form", {"a": "x@example.it", "oggetto": "Prova", "corpo": "Testo"}),
        ("/email/scrivi/conferma-locale", "form", {"a": "x@example.it", "oggetto": "Prova"}),
        ("/email-ordinaria/abc/cestino", "form", {}), ("/email-ordinaria/abc/ripristina", "form", {}),
        ("/email-ordinaria/abc/elimina", "form", {}),
        ("/email-ordinaria/scrivi", "form", {"a": "x@example.it", "oggetto": "Prova", "corpo": "Testo"}),
        ("/messaggi/nuovo", "form", {"canale": "EMAIL", "destinatario": "x@example.it", "testo": "Testo", "oggetto": "Prova"}),
        ("/messaggi/abc/elimina", "form", {}),
        # modelli dello studio e schede delle sentenze
        ("/api/v1/ui/template-atti/studio/nuovo", "json", {"titolo": "Nuovo", "corpo": "Testo", "categoria": "Altro"}),
        (f"/api/v1/ui/template-atti/studio/{ids['modello']}/modifica", "json", {"titolo": "Cambiato", "corpo": "Altro"}),
        (f"/api/v1/ui/template-atti/studio/{ids['modello']}/clona", "json", {}),
        (f"/api/v1/ui/template-atti/studio/{ids['modello']}/elimina", "json", {}),
        (f"/template-atti/{ids['modello']}/clona", "form", {}),
        (f"/template-atti/{ids['modello']}/elimina", "form", {}),
        ("/template-atti/api/editor-layout", "json", {"layout": {"margini": "stretti"}}),
        ("/template-atti/api/editor-layout/reset", "json", {}),
        ("/giurisprudenza/nuova", "form", {"titolo": "Cass. 1/2026", "massima": "Principio"}),
        ("/giurisprudenza/abc/modifica", "form", {"titolo": "Cambiata"}),
        ("/api/v1/ui/giurisprudenza/nuova", "json", {"titolo": "Cass. 1/2026"}),
        ("/api/v1/ui/giurisprudenza/abc/modifica", "json", {"titolo": "Cambiata"}),
        # firma, deposito telematico, notifiche
        ("/api/firma/pkcs11/firma-documenti-batch", "json", {"fascicolo_id": civile, "documento_ids": ["d1"], "pin": "1234"}),
        ("/api/firma/pkcs11/firma-documento", "json", {"fascicolo_id": civile, "documento_id": "d1", "pin": "1234"}),
        ("/api/firma/remota/otp", "json", {}),
        (f"/api/v1/ui/fascicoli/{civile}/deposito/classifica-documenti", "json", {"documents": [{"id": "d1"}]}),
        (f"/fascicoli/{civile}/deposito/genera-busta", "form", {"tipo_atto": "ATTO"}),
        (f"/fascicoli/{civile}/deposito/indice-documenti", "form", {"tipo_atto": "ATTO"}),
        (f"/fascicoli/{civile}/deposito/invia", "form", {"tipo_atto": "ATTO"}),
        (f"/fascicoli/{civile}/deposito/invia-pec", "form", {"tipo_atto": "ATTO"}),
        ("/api/v1/ui/notifiche-legali/verifica-pec-consultata", "json", {"fascicolo_id": civile, "pec": "x@pec.example.it"}),
        # procedimento penale: accesso agli atti e deposito
        (f"/fascicoli/{penale}/penale/pdp/case", "form", {"office_name": "Procura di Roma"}),
        (f"/fascicoli/{penale}/penale/pdp/case/c1/document-link", "form", {}),
        (f"/fascicoli/{penale}/penale/pdp/case/c1/generate-request", "form", {}),
        (f"/fascicoli/{penale}/penale/pdp/case/c1/pec", "form", {}),
        (f"/fascicoli/{penale}/penale/pdp/case/c1/task", "form", {}),
        (f"/fascicoli/{penale}/penale/pdp/case/c1/access-request", "form", {}),
        (f"/fascicoli/{penale}/penale/pdp/case/c1/deposit", "form", {"confirm_lawyer_review": "1"}),
    ]


def _invia(client, percorso: str, modo: str, dati: dict):
    if modo == "json":
        return client.post(percorso, json=dati, headers=JSON)
    return client.post(percorso, data=dati, headers=JSON)


def _fotografia(app, ids: dict) -> dict:
    """Lo stato dei dati che le scritture negate non devono cambiare."""
    fascicoli = _fascicoli(app)
    civile = fascicoli.get(ids["civile"])
    soggetto = _soggetti(app).get(ids["soggetto"])
    return {
        "scadenze": sorted(s.id for s in _scadenze(app).tutte(solo_aperte=False)),
        "modelli": sorted((t.id, t.titolo) for t in _modelli(app).tutti()),
        "soggetti": sorted(s.id for s in _soggetti(app).tutti()),
        "soggetto": (soggetto.nome, soggetto.cognome),
        "attivita": [(a.id, a.titolo, str(a.esito)) for a in civile.attivita],
        "snapshot": dict(getattr(civile, "source_snapshot", {}) or {}),
        "depositi": len(getattr(civile, "depositi_pct", []) or []),
        "profili": sorted(p["id"] for p in _calendari(app).list_profiles()),
        "studio": _studio(app),
    }


def test_praticante_riceve_403_e_i_dati_restano(studio):
    app, ids = studio
    prima = _fotografia(app, ids)
    with app.test_client() as client:
        _login(client, "praticante", "Pratica123!")
        for percorso, modo, dati in _scritture_negate_al_praticante(ids):
            risposta = _invia(client, percorso, modo, dati)
            assert risposta.status_code == 403, (percorso, risposta.status_code, risposta.get_data(as_text=True)[:200])
    assert _fotografia(app, ids) == prima


def test_contabile_non_registra_ore_il_praticante_si(studio):
    """Ore lavorate: vale la regola dell'area (agenda in lettura più agenda o fatturazione in scrittura)."""
    app, ids = studio
    dati = {"descrizione": "Studio atti", "minuti": "30", "id_fascicolo": ids["civile"]}
    with app.test_client() as client:
        _login(client, "contabile", "Contabile123!")
        assert client.post("/timesheet/nuovo", data=dati, headers=JSON).status_code == 403
    with app.test_client() as client:
        _login(client, "praticante", "Pratica123!")
        risposta = client.post("/timesheet/nuovo", data=dati, headers=JSON)
        assert risposta.status_code == 200 and risposta.get_json()["ok"] is True


def test_collaboratore_prepara_ma_non_invia_il_deposito(studio):
    """Il predeposito è consentito con ``telematico.valida``; l'invio richiede ``telematico.deposita``."""
    app, ids = studio
    civile, penale = ids["civile"], ids["penale"]
    with app.test_client() as client:
        _login(client, "collaboratore", "Collabora123!")
        for percorso in (f"/fascicoli/{civile}/deposito/invia", f"/fascicoli/{civile}/deposito/invia-pec",
                         f"/fascicoli/{penale}/penale/pdp/case/c1/deposit"):
            assert client.post(percorso, data={"tipo_atto": "ATTO"}, headers=JSON).status_code == 403, percorso
        for percorso in (f"/fascicoli/{civile}/deposito/genera-busta", f"/fascicoli/{civile}/deposito/indice-documenti"):
            assert client.post(percorso, data={"tipo_atto": "ATTO"}, headers=JSON).status_code != 403, percorso
    assert len(getattr(_fascicoli(app).get(civile), "depositi_pct", []) or []) == 0


def test_avvocato_supera_il_controllo_e_scrive(studio):
    app, ids = studio
    civile, penale = ids["civile"], ids["penale"]
    with app.test_client() as client:
        _login(client, "avvocato", "Avvocato123!")
        # Scritture complete: l'effetto si vede nei dati.
        esito = client.post(f"/fascicoli/{civile}/attivita/{ids['attivita']}/esito", data={"esito": "FAVOREVOLE"})
        assert esito.status_code == 302
        modifica = client.post(f"/api/v1/ui/template-atti/studio/{ids['modello']}/modifica",
                               json={"titolo": "Diffida aggiornata", "corpo": "Nuovo testo", "categoria": "Civile ordinario"})
        assert modifica.status_code == 200, modifica.get_json()
        clone = client.post(f"/api/v1/ui/template-atti/studio/{ids['modello']}/clona", json={})
        assert clone.status_code == 201
        assert client.post(f"/api/v1/ui/template-atti/studio/{clone.get_json()['item']['id']}/elimina", json={}).status_code == 200
        assert client.post("/template-atti/api/editor-layout", json={"layout": {}}, headers=JSON).status_code == 200
        assert client.post(f"/scadenziario/{ids['scadenza']}/elimina", headers=JSON).status_code == 200
        ore = client.post("/timesheet/nuovo", data={"descrizione": "Udienza", "minuti": "60", "id_fascicolo": civile}, headers=JSON)
        assert ore.status_code == 200
        # Azioni che richiedono certificati, caselle o portali veri: qui si prova che il
        # permesso basta a superare il controllo (la risposta non è più un rifiuto 403).
        oltre_il_controllo = [
            (f"/fascicoli/{civile}/deposito/genera-busta", "form", {"tipo_atto": "ATTO"}),
            (f"/fascicoli/{civile}/deposito/indice-documenti", "form", {"tipo_atto": "ATTO"}),
            (f"/fascicoli/{civile}/deposito/invia-pec", "form", {"tipo_atto": "ATTO"}),
            (f"/api/v1/ui/fascicoli/{civile}/deposito/classifica-documenti", "json", {"documents": []}),
            ("/api/firma/pkcs11/firma-documenti-batch", "json", {"fascicolo_id": civile, "documento_ids": [], "pin": ""}),
            ("/api/firma/remota/otp", "json", {}),
            ("/api/v1/ui/notifiche-legali/verifica-pec-consultata", "json", {"fascicolo_id": civile}),
            (f"/fascicoli/{penale}/penale/pdp/case/c1/task", "form", {}),
            (f"/fascicoli/{penale}/penale/pdp/case/c1/deposit", "form", {}),
            ("/email/abc/cestino", "form", {}),
            ("/email-ordinaria/abc/cestino", "form", {}),
            ("/giurisprudenza/abc/modifica", "form", {"titolo": "x"}),
        ]
        for percorso, modo, dati in oltre_il_controllo:
            risposta = _invia(client, percorso, modo, dati)
            assert risposta.status_code != 403, (percorso, risposta.get_data(as_text=True)[:200])
        # Le impostazioni restano riservate a chi configura lo studio.
        assert client.post("/impostazioni", data={"_tab": "studio", "nome": "Altro"}, headers=JSON).status_code == 403
        assert client.post("/api/v1/ui/sito-studio/contenuti/servizi", json={"titolo": "x"}).status_code == 403
    civile_dopo = _fascicoli(app).get(civile)
    assert "FAVOREVOLE" in str(civile_dopo.attivita[0].esito)
    assert [t.titolo for t in _modelli(app).tutti() if t.id == ids["modello"]] == ["Diffida aggiornata"]
    assert _scadenze(app).get(ids["scadenza"]) is None


def test_amministratore_configura_lo_studio_e_i_calendari(studio):
    app, ids = studio
    with app.test_client() as client:
        _login(client, "admin2", "Admin12345!")
        salva = client.post("/impostazioni", data={"_tab": "studio", "nome": "Studio Legale Prova", "avvocato": "Avv. Rossi"})
        assert salva.status_code in (200, 302)
        assert client.post(f"/impostazioni/calendario/profili/{ids['profilo']}/elimina").status_code == 302
        assert client.post(f"/soggetti/{ids['soggetto']}/elimina", headers=JSON).status_code != 403
    assert _studio(app)["studio"]["nome"] == "Studio Legale Prova"
    assert _calendari(app).list_profiles() == []


def test_sito_dello_studio_era_gia_protetto(studio):
    """Falso positivo del censimento: ``get_site_for_current_tenant`` esige ``admin.configura``."""
    app, _ = studio
    with app.test_client() as client:
        _login(client, "praticante", "Pratica123!")
        for percorso in ("/api/v1/ui/sito-studio/contenuti/servizi", "/api/v1/ui/sito-studio/contenuti/servizi/1",
                         "/api/v1/ui/sito-studio/contenuti/servizi/1/elimina", "/api/v1/ui/sito-studio/contenuti/articoli/bozza"):
            assert client.post(percorso, json={"titolo": "x"}).status_code == 403, percorso


def test_fascicolo_di_cliente_non_condiviso_non_si_scrive(studio):
    """Con il permesso ma senza vedere il cliente il fascicolo non è disponibile (404), e resta com'era."""
    app, ids = studio
    _create_user(app, "esterno", "Esterno123!", ruolo=RuoloUtente.AVVOCATO, permessi_negati=["clienti.leggi"])
    civile = ids["civile"]
    with app.test_client() as client:
        _login(client, "esterno", "Esterno123!")
        for percorso, modo, dati in [
            (f"/fascicoli/{civile}/attivita/{ids['attivita']}/esito", "form", {"esito": "FAVOREVOLE"}),
            (f"/fascicoli/{civile}/deposito/invia-pec", "form", {"tipo_atto": "ATTO"}),
            ("/api/v1/ui/notifiche-legali/verifica-pec-consultata", "json", {"fascicolo_id": civile}),
            (f"/scadenziario/{ids['scadenza']}/elimina", "form", {}),
            ("/timesheet/nuovo", "form", {"descrizione": "x", "minuti": "10", "id_fascicolo": civile}),
        ]:
            assert _invia(client, percorso, modo, dati).status_code == 404, percorso
    assert "FAVOREVOLE" not in str(_fascicoli(app).get(civile).attivita[0].esito)
    assert _scadenze(app).get(ids["scadenza"]) is not None


def test_rotte_duplicate_risolte(studio):
    """Difetti n. 34 e n. 35: ogni metodo e percorso ha una sola funzione che risponde."""
    app, _ = studio
    adattatore = app.url_map.bind("localhost")
    assert adattatore.match("/api/agenda", method="GET")[0] == "api_agenda"
    assert adattatore.match("/api/pec/agenda", method="GET")[0] == "pec_control_tower_api.pec_control_agenda"
    # /api/v1/ ha due funzioni per due metodi diversi: non è un doppione.
    assert adattatore.match("/api/v1/", method="GET")[0] == "api_v1.info"
    assert adattatore.match("/api/v1/", method="OPTIONS")[0] == "api_v1._preflight"
    doppioni: dict[tuple[str, str], set[str]] = {}
    for regola in app.url_map.iter_rules():
        if regola.rule in {"/api/agenda", "/api/pec/agenda", "/api/v1/"}:
            for metodo in regola.methods - {"HEAD", "OPTIONS"}:
                doppioni.setdefault((regola.rule, metodo), set()).add(regola.endpoint)
    assert all(len(funzioni) == 1 for funzioni in doppioni.values()), doppioni
    with app.test_client() as client:
        _login(client, "avvocato", "Avvocato123!")
        assert isinstance(client.get("/api/agenda").get_json(), list)
        torre = client.get("/api/pec/agenda")
        assert torre.status_code == 200 and "data" in torre.get_json()
