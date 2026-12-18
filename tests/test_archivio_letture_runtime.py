"""La catena di alimentazione dentro l'app: documento → motore → archivio → presìdi; PEC → motore → archivio.

Il primo giro legge, il secondo non rilegge nulla; il presidio documentale e
il presidio notifiche attingono all'archivio senza rileggere i documenti; il
pannello «Letture e verifiche» espone l'archivio e la decisione sui fatti.
"""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path

import pytest

from pct.fascicoli import TipoDocumento, TipoFascicolo
from tests.test_react_shell import _app as _base_app, _prepara_schema_documentale


@pytest.fixture(autouse=True)
def _oggi_fisso(monkeypatch):
    """I documenti di prova fissano udienze e termini nell'autunno 2026: «oggi» resta prima di quelle date.

    Senza questo, dal 01/11/2026 il termine del 31/10/2026 era già passato e il test cambiava esito da solo.
    """
    from datetime import date

    import pct.archivio_letture.presidi as presidi

    monkeypatch.setattr(presidi, "oggi_roma", lambda: date(2026, 10, 1))


def _app(tmp_path):
    app = _base_app(tmp_path)
    app.config["SENTENZA_ECONOMIC_DB"] = str(tmp_path / "economico" / "sentenza_economic.db")
    _prepara_schema_documentale(app)
    # Le nuove viste sono consultive: anche la fixture deve preparare i veri
    # proprietari SQL, dopo backup, prima di avviare lettori e presidi.
    from pct.registro_notifiche_storiche import assicura_schema
    from pct.scadenziario_sql_adoption import adopt
    from scripts.query_index_backup import verified_backup
    from web.services.registro_letture_runtime import tenant_corrente
    from web.services.storage_runtime import get_request_studio_db
    with app.test_request_context("/__fixture/preparazione", method="POST"):
        database = get_request_studio_db(app.config["FASCICOLI_DB"])
        verified_backup(database, tmp_path / "backup" / "prove-storiche")
        assicura_schema(database.conn)
        database.conn.commit()
        for domain, key in (("agenda", "AGENDA_DB"), ("scadenziario", "SCADENZIARIO_DB")):
            source = app.config[key]
            adopt(database, source, tenant=tenant_corrente(),
                  destination=tmp_path / "backup" / domain, data_root=tmp_path,
                  writers_drained=True, domain=domain)
        mailbox = Path(app.config["EMAIL_CASELLA_DB"])
        if not mailbox.exists():
            mailbox.parent.mkdir(parents=True, exist_ok=True)
            mailbox.write_text("{}", encoding="utf-8")
    return app

HEADERS = {"X-API-Key": "react-test-key"}


def _pdf(righe: list[str]) -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    buffer = io.BytesIO()
    pagina = canvas.Canvas(buffer, pagesize=A4)
    y = 780
    for riga in righe:
        pagina.drawString(60, y, riga)
        y -= 22
    pagina.save()
    return buffer.getvalue()


DECRETO = _pdf([
    "TRIBUNALE DI TORINO - Sezione Prima Civile - R.G. n. 777/2026",
    "Il Giudice fissa l'udienza di comparizione delle parti per il giorno 10/11/2026 alle ore 9.30",
    "e assegna termine perentorio fino al 31/10/2026 per il deposito delle memorie ex art. 171-ter c.p.c.",
    "Il sig. Rossi, nato a Roma il 12/03/1980, carta d'identita' rilasciata il 03/02/2020.",
    "Storico depositi: 01/01/2020 02/02/2021 03/03/2022",
])
RELATA = _pdf([
    "RELATA DI NOTIFICA ai sensi dell'art. 3-bis della legge 21 gennaio 1994 n. 53",
    "Io sottoscritto avv. Mario Rossi notifico il presente atto a mezzo PEC.",
    "Ricevuta di accettazione del 05/09/2026 ore 10:15 e ricevuta di avvenuta consegna del 05/09/2026 ore 10:16.",
])


def _seed(app) -> tuple[str, str, str]:
    """Documenti già presenti prima della lettura: senza l'evento in coda che l'archivio emetterebbe."""
    from pct.fascicoli_osservatori import registra_osservatore, rimuovi_osservatore
    from web.services.registro_letture_osservatore import osservatore_documenti

    rimuovi_osservatore(osservatore_documenti)
    try:
        with app.app_context():
            fascicoli = app.extensions["core_runtime"]["get_fascicoli"]()
            fascicolo = fascicoli.nuovo("Bianchi / Delta S.r.l.", TipoFascicolo.CIVILE, nome_cliente="Anna Bianchi", tribunale="Tribunale di Torino", numero_rg="777", anno_rg=2026)
            decreto = fascicoli.aggiungi_documento(fascicolo.id, nome_file="decreto.pdf", tipo=TipoDocumento.ALTRO, contenuto=DECRETO)
            relata = fascicoli.aggiungi_documento(fascicolo.id, nome_file="atto.pdf", tipo=TipoDocumento.ALTRO, contenuto=RELATA)
            return fascicolo.id, decreto.id, relata.id
    finally:
        registra_osservatore(osservatore_documenti)


def _fascicolo(app, fascicolo_id: str):
    return app.extensions["core_runtime"]["get_fascicoli"]().get(fascicolo_id)


def test_existing_metadata_is_delivered_before_new_document_reading(tmp_path, monkeypatch):
    app = _app(tmp_path)
    fid, _, _ = _seed(app)
    from web.services import archivio_letture_runtime as runtime, giudice_archivio_recovery as recovery
    steps = []
    monkeypatch.setattr(recovery, 'recupera_giudice', lambda *args, **kwargs:
                        steps.append('metadati') or {'fatti': 1})
    monkeypatch.setattr(runtime, '_consegna_ai_presidi', lambda *args:
                        steps.append('consegna') or {})
    monkeypatch.setattr(runtime, 'invalida_lettura', lambda *args: steps.append('aggiornamento'))

    def failed_document(*args, **kwargs):
        steps.append('documento')
        raise RuntimeError('Documento ancora indisponibile')

    monkeypatch.setattr(runtime, '_leggi_documenti', failed_document)
    with app.app_context(), pytest.raises(RuntimeError, match='Documento ancora indisponibile'):
        runtime.leggi_fascicolo(_fascicolo(app, fid), recupera_metadati=True)
    assert steps == ['metadati', 'consegna', 'aggiornamento', 'documento']


def test_il_motore_documenti_alimenta_l_archivio_una_volta_sola_e_i_presidi_attingono(tmp_path: Path):
    app = _app(tmp_path)
    fascicolo_id, decreto_id, relata_id = _seed(app)
    with app.app_context():
        from web.services.archivio_letture_runtime import fatti_fascicolo, leggi_fascicolo, stato_archivio_payload
        from web.services.registro_letture_runtime import registro_corrente, tenant_corrente

        fascicolo = _fascicolo(app, fascicolo_id)
        primo = leggi_fascicolo(fascicolo)
        assert primo["documenti"]["da_leggere"] == 2 and primo["documenti"]["letti"] == 2 and primo["documenti"]["senza_testo"] == 0
        fatti = fatti_fascicolo(fascicolo)
        per = {(f.oggetto_id, f.campo, f.valore.split("T")[0]): f for f in fatti}
        assert per[(decreto_id, "udienza", "2026-11-10")].verifica == "verificata" and per[(decreto_id, "udienza", "2026-11-10")].origine == "nativo"
        assert per[(decreto_id, "termine", "2026-10-31")].verifica == "verificata"
        assert per[(decreto_id, "numero_ruolo", "777/2026")].verifica == "verificata"
        assert per[(relata_id, "relata", "relata")].verifica == "verificata"
        assert per[(relata_id, "accettazione", "2026-09-05")].valore == "2026-09-05T10:15"
        valori = {f.valore.split("T")[0] for f in fatti if f.categoria == "data"}
        assert not valori & {"1980-03-12", "2020-02-03", "2020-01-01", "2021-02-02", "2022-03-03", "1994-01-21"}
        # Secondo giro: nulla da leggere, nulla riletto.
        secondo = leggi_fascicolo(fascicolo)
        assert secondo["documenti"]["da_leggere"] == 0 and secondo["documenti"]["letti"] == 0
        assert secondo["documenti"]["senza_testo"] == 0 and secondo["documenti"]["assenti"] == 0
        assert secondo["pec"]["assenti"] == 0 and secondo["pec"]["fatti"] == 0
        stato = registro_corrente().stato_fascicolo(tenant_corrente(), fascicolo_id, lettori=("motore_documenti",))
        assert stato.lettori[0].letti == 2 and stato.lettori[0].completa
        # Il presidio documentale legge dall'archivio, senza testi indicizzati.
        from web.services.react_fascicoli_bridge import _document_presidio_for_fascicolo, _notification_relata, _prove_notifica_archivio

        presidio = _document_presidio_for_fascicolo(fascicolo)
        azioni = {(a["type"], a["dateIso"]): a for a in presidio["actions"]}
        assert azioni[("udienza_documento", "2026-11-10")]["fromArchivio"] and azioni[("udienza_documento", "2026-11-10")]["time"] == "09:30"
        assert azioni[("termine_documento", "2026-10-31")]["verifica"] == "verificata"
        assert presidio["dateAnomalie"] == []
        # Il presidio notifiche riconosce la relata dal contenuto: il nome del file non lo diceva.
        assert _prove_notifica_archivio(fascicolo) == {relata_id: "relata"}
        relata = _notification_relata(fascicolo, [])
        assert any(voce.get("kind") == "relata" for voce in relata.get("documents") or []), relata.get("documents")
        archivio = stato_archivio_payload(fascicolo)
        assert archivio["udienze"] == 1 and archivio["termini"] == 1 and archivio["prove_notifica"] >= 1 and archivio["lettura_automatica"]["completa"]


def test_pannello_letture_consulta_stato_senza_accodare_o_avviare_job(tmp_path: Path, monkeypatch):
    app = _app(tmp_path)
    fascicolo_id, _decreto_id, _relata_id = _seed(app)
    chiamate: list[dict[str, object]] = []

    def _fake_avvia(app_obj, fid: str, **kwargs):
        chiamate.append({"fid": fid, **kwargs})
        return True

    monkeypatch.setattr("web.services.archivio_letture_runtime.avvia_lettura_in_background", _fake_avvia)

    response = app.test_client().get(f"/api/v1/ui/fascicoli/{fascicolo_id}/letture?visto=0", headers=HEADERS)

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["ok"] is True
    assert chiamate == []
    with app.app_context():
        from web.services.registro_letture_runtime import registro_corrente

        assert registro_corrente().eventi_da_riprendere() == []
    automatica = payload["letture"]["archivio"]["lettura_automatica"]
    assert automatica["in_corso"] is False


def test_il_motore_pec_alimenta_l_archivio_dal_presidio_pec(tmp_path: Path):
    app = _app(tmp_path)
    fascicolo_id, _decreto_id, _relata_id = _seed(app)
    with app.app_context():
        from web.services.archivio_letture_runtime import fatti_fascicolo, leggi_fascicolo
        from web.services.pec_pipeline_runtime import repository_for_current_request

        repository = repository_for_current_request()
        repository.ensure_schema()
        metadata = {"headers": {"subject": "Comunicazione di cancelleria: fissazione udienza", "from": "tribunale.torino@civile.ptel.giustiziacert.it", "to": "studio@pec.it"}}
        with repository.connect() as conn:
            conn.execute(
                "INSERT INTO pec_messages (id, tenant_id, account_email, folder, mime_sha256, mime_size, original_mime, received_at, ingested_at, status, quality_status, signature_status, linked_fascicolo_id, metadata_json) "
                "VALUES ('M1', 'default', 'studio@pec.it', 'INBOX', ?, 1, X'00', '2026-09-02T09:00:00', '2026-09-02T09:00:00', 'linked', 'verde', 'valida', ?, ?)",
                # Impronta SHA-256 reale del MIME originale: il registro conferma
                # una lettura solo con un digest valido.
                (hashlib.sha256(b"\x00").hexdigest(), fascicolo_id, json.dumps(metadata)),
            )
            conn.execute("INSERT INTO pec_parsed_versions (id, message_id, version, parser_version, parsed_json, parsed_sha256, created_at) VALUES ('v1','M1',1,'1','{}','p1','2026-09-02T09:05:00')")
            conn.execute("INSERT INTO pec_legal_events (id, tenant_id, message_id, parsed_version_id, rulepack_version, family, primary_event, priority, confidence, human_review_required, event_json, event_sha256, created_at) VALUES ('E1','default','M1','v1','1','cancelleria','fissazione_udienza','alta',0.9,0,'{}','h1','2026-09-02T09:05:00')")
            conn.execute("INSERT INTO pec_legal_hearings (id, tenant_id, legal_event_id, hearing_date, hearing_time, mode, human_review_required, evidence_json, created_at) VALUES ('H1','default','E1','2026-11-10','09:30','presenza',0,'[]','2026-09-02T09:05:00')")
            conn.commit()
        fascicolo = _fascicolo(app, fascicolo_id)
        esito = leggi_fascicolo(fascicolo)
        assert esito["pec"]["letti"] == 1
        pec = [f for f in fatti_fascicolo(fascicolo, motore="pec")]
        per = {(f.categoria, f.campo): f for f in pec}
        assert per[("data", "udienza")].valore == "2026-11-10T09:30" and per[("data", "udienza")].verifica == "verificata"
        assert per[("evento", "fissazione_udienza")].verifica == "verificata"
        # La stessa udienza letta dal decreto (nativo) e dalla PEC: concordanza fra i due motori.
        documenti = {f.valore.split("T")[0]: f for f in fatti_fascicolo(fascicolo, motore="documenti", campo="udienza")}
        assert any(p["codice"] == "concordanza" and "presidio PEC" in p["dettaglio"] for p in documenti["2026-11-10"].prove)
        canoniche = [f for f in fatti_fascicolo(fascicolo, campo="udienza") if f.valore.startswith("2026-11-10")]
        assert len(canoniche) == 1
        assert canoniche[0].motore == "documenti+pec"
        assert any(p.get("codice") == "fonti_unite" for p in canoniche[0].prove)
        assert leggi_fascicolo(fascicolo)["pec"]["letti"] == 0


def test_endpoint_letture_espone_l_archivio_e_decide_un_fatto(tmp_path: Path):
    app = _app(tmp_path)
    fascicolo_id, decreto_id, _relata_id = _seed(app)
    with app.app_context():
        from web.services.archivio_letture_runtime import leggi_fascicolo
        from web.services.registro_letture_runtime import registro_corrente, tenant_corrente

        fascicolo = _fascicolo(app, fascicolo_id)
        leggi_fascicolo(fascicolo)
        registro = registro_corrente()
        tenant = tenant_corrente()
        # Un fatto reso plausibile a mano: il pannello lo chiede in conferma.
        termine = next(f for f in registro.fatti(tenant, fascicolo_id) if f.campo == "termine")
        with registro.connection() as conn:
            conn.execute('UPDATE "letture_fatti" SET "verifica" = ? WHERE "id" = ?', ("plausibile", termine.id))
    with app.test_client() as client:
        letture = client.get(f"/api/v1/ui/fascicoli/{fascicolo_id}/letture", headers=HEADERS).get_json()["letture"]
        archivio = letture["archivio"]
        assert archivio["totale"] >= 5 and archivio["udienze"] == 1 and archivio["per_motore"]["documenti"] >= 5
        assert [voce["campo"] for voce in archivio["da_confermare"]] == ["termine"]
        assert archivio["lettura_automatica"]["completa"] is True and archivio["collaudo_lettore"] == {"eseguito": False}
        per_lettore = {voce["lettore"]: voce for voce in letture["lettori"]}
        assert per_lettore["motore_documenti"]["letti"] == 2 and per_lettore["motore_documenti"]["da_leggere"] == 0
        fatto_id = archivio["da_confermare"][0]["id"]
        risposta = client.post(f"/api/v1/ui/fascicoli/{fascicolo_id}/letture/fatti/{fatto_id}", headers=HEADERS, json={"esito": "corretta", "valore": "02/11/2026"}).get_json()
        assert risposta["ok"] and risposta["fatto"]["verifica"] == "corretta" and risposta["fatto"]["valore"] == "2026-11-02"
        assert client.post(f"/api/v1/ui/fascicoli/{fascicolo_id}/letture/fatti/{fatto_id}", headers=HEADERS, json={"esito": "corretta", "valore": "non una data"}).get_json()["ok"] is False
        dopo = client.get(f"/api/v1/ui/fascicoli/{fascicolo_id}/letture", headers=HEADERS).get_json()["letture"]["archivio"]
        assert dopo["da_confermare"] == [] and dopo["per_verifica"]["corretta"] == 1
        lettura = client.get(f"/api/v1/ui/fascicoli/{fascicolo_id}/lettura?aggiorna=1", headers=HEADERS).get_json()["lettura"]
        assert lettura["archivio"]["disponibile"] and lettura["archivio"]["udienze"][0]["data"] == "10/11/2026" and lettura["archivio"]["udienze"][0]["ora"] == "09:30"
        assert lettura["archivio"]["termini"][0]["data"] == "02/11/2026" and lettura["archivio"]["termini"][0]["verifica"] == "corretta"


def test_il_caricamento_di_un_documento_fa_leggere_solo_quello(tmp_path: Path):
    app = _app(tmp_path)
    fascicolo_id, _decreto_id, _relata_id = _seed(app)
    with app.app_context():
        from web.services.archivio_letture_runtime import leggi_fascicolo

        fascicolo = _fascicolo(app, fascicolo_id)
        leggi_fascicolo(fascicolo)
        fascicoli = app.extensions["core_runtime"]["get_fascicoli"]()
        nuovo = fascicoli.aggiungi_documento(fascicolo_id, nome_file="ordinanza.pdf", tipo=TipoDocumento.ALTRO, contenuto=_pdf(["TRIBUNALE DI TORINO - Ordinanza nel procedimento R.G. 777/2026", "Il Giudice, sentite le parti, dispone: udienza rinviata al 20/01/2027 ore 10.00 per la discussione."]))
        esito = leggi_fascicolo(_fascicolo(app, fascicolo_id))
        assert esito["documenti"]["da_leggere"] == 1 and esito["documenti"]["letti"] == 1
        from web.services.archivio_letture_runtime import fatti_fascicolo

        assert {(f.oggetto_id, f.valore) for f in fatti_fascicolo(_fascicolo(app, fascicolo_id), campo="udienza")} >= {(nuovo.id, "2027-01-20T10:00")}


# Il ciclo chiuso: legge tutto, si ferma, riparte solo sugli eventi

def test_il_ciclo_si_ferma_a_lettura_confermata_e_non_riapre_nulla(tmp_path: Path):
    """Secondo giro a fascicolo invariato: nessun inventario, nessun file aperto."""
    app = _app(tmp_path)
    fascicolo_id, _decreto_id, _relata_id = _seed(app)
    with app.app_context():
        from web.services import archivio_letture_runtime as runtime

        primo = runtime.leggi_fascicolo(_fascicolo(app, fascicolo_id))
        assert primo["documenti"]["letti"] >= 1
        assert primo["restano"] == 0
        assert primo["ciclo"]["stato"] == "fermo"

        # Il ciclo è fermo: il secondo giro non deve nemmeno toccare l'inventario.
        chiamate: list[str] = []
        originale = runtime.aggiorna_inventario
        runtime.aggiorna_inventario = lambda *a, **k: chiamate.append("inventario") or originale(*a, **k)
        try:
            secondo = runtime.leggi_fascicolo(_fascicolo(app, fascicolo_id))
        finally:
            runtime.aggiorna_inventario = originale
        assert secondo["fermo"] is True
        assert secondo["ciclo"]["stato"] == "fermo"
        assert secondo["documenti"]["letti"] == 0
        assert chiamate == [], "a ciclo fermo non si allinea nemmeno l'inventario"


def test_il_ciclo_fermo_ma_con_oggetti_mancanti_si_riapre(tmp_path: Path):
    """Una riga fascicolo completa non deve bloccare motori mai arrivati sugli oggetti."""
    app = _app(tmp_path)
    fascicolo_id, _decreto_id, _relata_id = _seed(app)
    with app.app_context():
        from web.services import archivio_letture_runtime as runtime
        from web.services.registro_letture_runtime import aggiorna_inventario, registro_corrente, tenant_corrente

        fascicolo = _fascicolo(app, fascicolo_id)
        registro = registro_corrente()
        tenant = tenant_corrente()
        aggiorna_inventario(fascicolo, registro=registro, con_pec=True)
        registro.segna_fascicolo(
            tenant,
            fascicolo_id,
            runtime.LETTORE_DOCUMENTI,
            impronta=runtime._impronta_viva(fascicolo),
            oggetti_totali=2,
            oggetti_letti=2,
            stato="completa",
        )

        esito = runtime.leggi_fascicolo(fascicolo)

        assert esito["fermo"] is True
        assert esito["documenti"]["da_leggere"] == 2
        assert esito["documenti"]["letti"] == 2
        assert registro.stato_fascicolo(tenant, fascicolo_id, lettori=(runtime.LETTORE_DOCUMENTI,)).lettori[0].da_leggere == 0


def test_un_documento_nuovo_riattiva_il_ciclo_e_lo_richiude(tmp_path: Path):
    app = _app(tmp_path)
    fascicolo_id, _decreto_id, _relata_id = _seed(app)
    with app.app_context():
        from web.services.archivio_letture_runtime import leggi_fascicolo

        leggi_fascicolo(_fascicolo(app, fascicolo_id))
        assert leggi_fascicolo(_fascicolo(app, fascicolo_id))["fermo"] is True

        app.extensions["core_runtime"]["get_fascicoli"]().aggiungi_documento(
            fascicolo_id, nome_file="ordinanza.pdf", tipo=TipoDocumento.ALTRO,
            contenuto=_pdf(["TRIBUNALE DI TORINO - R.G. 777/2026", "Il Giudice rinvia l'udienza al 20/01/2027 ore 10.00."]),
        )
        risveglio = leggi_fascicolo(_fascicolo(app, fascicolo_id))
        assert risveglio["documenti"]["letti"] == 1, "il documento nuovo deve risvegliare il ciclo"
        assert risveglio["ciclo"]["stato"] == "fermo", "letto il documento nuovo, il ciclo si richiude"
        assert leggi_fascicolo(_fascicolo(app, fascicolo_id))["fermo"] is True


def test_archivio_pec_indisponibile_riapre_il_ciclo_senza_chiuderlo(tmp_path, monkeypatch):
    from web.services import archivio_letture_runtime as runtime
    from web.services import registro_letture_runtime as inventario

    app = _app(tmp_path)
    fid, _, _ = _seed(app)
    with app.app_context():
        fascicolo = _fascicolo(app, fid)
        assert runtime.leggi_fascicolo(fascicolo)["fermo"]

        def non_consultabile(*args, **kwargs):
            raise RuntimeError("database is locked")

        with monkeypatch.context() as guasto:
            guasto.setattr(inventario, "_righe_pec_collegate", non_consultabile)
            guasto.setattr(runtime, "_messaggi_pec", lambda *args: None)
            guasto.setattr(runtime, "_consegna_ai_presidi", non_consultabile)
            esito = runtime.leggi_fascicolo(fascicolo)
            assert esito["restano"] == 1
            assert esito["fermo"] is False
            assert "Archivio PEC non consultabile" in esito["ciclo"]["motivo"]

        assert runtime.leggi_fascicolo(fascicolo)["fermo"]


def test_scheduler_salta_studio_fermo_ma_evento_legge_solo_il_fascicolo_cambiato(tmp_path: Path, monkeypatch):
    app = _app(tmp_path)
    fascicolo_a, _decreto_a, _relata_a = _seed(app)
    with app.app_context():
        from web.services import archivio_letture_runtime as runtime

        primo = runtime.lettura_automatica_corrente(limite_oggetti=50, usa_marker_scheduler=True)
        assert primo["esaminati"] == 1 and primo["documenti_letti"] >= 2

        quieto = runtime.lettura_automatica_corrente(limite_oggetti=50, usa_marker_scheduler=True)
        assert quieto["esaminati"] == 1
        assert quieto["documenti_letti"] == 0 and quieto["pec_lette"] == 0 and quieto["restano"] == 0

        chiamati: list[str] = []
        originale = runtime.leggi_fascicolo

        def conta(fascicolo, *args, **kwargs):
            chiamati.append(str(getattr(fascicolo, "id", "")))
            return originale(fascicolo, *args, **kwargs)

        monkeypatch.setattr(runtime, "leggi_fascicolo", conta)
        saltato = runtime.lettura_automatica_corrente(limite_oggetti=50, usa_marker_scheduler=True)
        assert saltato["esaminati"] == 0 and saltato["saltati"] == 1
        assert chiamati == [], "il cron non deve richiamare i fascicoli quando lo studio è fermo"

        app.extensions["core_runtime"]["get_fascicoli"]().aggiungi_documento(
            fascicolo_a,
            nome_file="nuova-pec-o-documento.pdf",
            tipo=TipoDocumento.ALTRO,
            contenuto=_pdf(["TRIBUNALE DI TORINO - R.G. 777/2026", "Comunicazione nuova del 21/01/2027 ore 10.00."]),
        )
        evento = runtime.leggi_fascicolo(_fascicolo(app, fascicolo_a))
        assert evento["documenti"]["letti"] == 1
        assert chiamati == [fascicolo_a], "l'evento deve leggere solo il fascicolo cambiato"

        chiamati.clear()
        dopo_evento = runtime.lettura_automatica_corrente(limite_oggetti=50, usa_marker_scheduler=True)
        assert dopo_evento["esaminati"] == 0 and dopo_evento["saltati"] == 1
        assert chiamati == [], "una lettura puntuale riuscita non deve svegliare il giro globale"


def test_un_giro_fallito_lascia_il_fascicolo_nel_ciclo_dichiarato_in_errore(tmp_path: Path):
    """Il ciclo non si spezza: un guasto si registra e si riprova, non sparisce."""
    app = _app(tmp_path)
    fascicolo_id, _decreto_id, _relata_id = _seed(app)
    with app.app_context():
        from web.services import archivio_letture_runtime as runtime
        from web.services.registro_letture_runtime import registro_corrente, tenant_corrente

        originale = runtime._leggi_documenti
        runtime._leggi_documenti = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("PDF illeggibile"))
        try:
            with pytest.raises(RuntimeError):
                runtime.leggi_fascicolo(_fascicolo(app, fascicolo_id))
        finally:
            runtime._leggi_documenti = originale

        stato = runtime.stato_ciclo_fascicolo(fascicolo_id, registro_corrente(), tenant_corrente())
        assert stato.stato == "in_errore"
        assert "PDF illeggibile" in stato.motivo
        assert stato.da_leggere is True, "un fascicolo in errore resta nel ciclo e si riprova"

        # Il giro successivo riprende e richiude il ciclo.
        ripreso = runtime.leggi_fascicolo(_fascicolo(app, fascicolo_id))
        assert ripreso["ciclo"]["stato"] == "fermo"


def test_coda_evento_stesso_fascicolo_serializza_e_non_perde_eventi(tmp_path: Path):
    from pct.registro_letture import RegistroLetture

    percorso = tmp_path / "registro-coda.db"
    primo_processo = RegistroLetture(percorso)
    secondo_processo = RegistroLetture(percorso)

    assert primo_processo.accoda_evento("studio", "09131014") == 1
    primo = primo_processo.reclama_evento("studio", "09131014", "worker-1")
    assert primo == {"generation": 1, "forza": False}
    assert secondo_processo.reclama_evento("studio", "09131014", "worker-2") is None

    # L'evento arrivato mentre il primo è in lavoro resta nella generazione 2.
    assert secondo_processo.accoda_evento("studio", "09131014", forza=True) == 2
    assert primo_processo.concludi_evento("studio", "09131014", "worker-1", 1) is True
    secondo = secondo_processo.reclama_evento("studio", "09131014", "worker-2")
    assert secondo == {"generation": 2, "forza": True}
    assert secondo_processo.concludi_evento("studio", "09131014", "worker-2", 2) is False

    # Un altro fascicolo conserva una coda indipendente e non viene scansionato.
    assert primo_processo.accoda_evento("studio", "ALTRO-FASCICOLO") == 1
    altro = primo_processo.reclama_evento("studio", "ALTRO-FASCICOLO", "worker-3")
    assert altro == {"generation": 1, "forza": False}


def test_coda_evento_non_consuma_la_generazione_se_la_lettura_fallisce(tmp_path: Path, monkeypatch):
    from pct.registro_letture import RegistroLetture

    registro = RegistroLetture(tmp_path / "registro-coda-errore.db")
    registro.accoda_evento("studio", "09131014", forza=True)
    evento = registro.reclama_evento("studio", "09131014", "worker-1")
    assert evento is not None
    assert registro.concludi_evento("studio", "09131014", "worker-1", evento["generation"], riuscito=False) is True
    assert registro.reclama_evento("studio", "09131014", "worker-2") is None
    deadline = registro.esito_evento("studio", "09131014")["available_at"]
    monkeypatch.setattr("pct.registro_letture.repository._adesso", lambda: deadline)
    assert registro.reclama_evento("studio", "09131014", "worker-2") == {"generation": 1, "forza": True}


def test_rilettura_periodica_conserva_generazione_e_retry_e_salta_i_worker_attivi(tmp_path):
    from pct.registro_letture import RegistroLetture

    registro = RegistroLetture(tmp_path / "registro.db")
    assert registro.accoda_evento("studio", "attivo") == 1
    assert registro.accoda_evento("studio", "altro") == 1
    assert registro.accoda_evento("studio", "attivo", solo_se_fermo=True) == 0
    assert registro.eventi_da_riprendere("studio", limite=1, escludi=("attivo",))[0]["fascicolo_id"] == "altro"
    assert registro.reclama_evento("studio", "attivo", "worker")["generation"] == 1
    assert registro.accoda_evento("studio", "attivo", solo_se_fermo=True) == 0
    registro.concludi_evento("studio", "attivo", "worker", 1, riuscito=False)
    assert registro.accoda_evento("studio", "attivo", solo_se_fermo=True) == 0
    assert registro.reclama_evento("studio", "attivo", "worker") is None
    assert registro.accoda_evento("studio", "attivo", prioritario=True) == 2


def test_tick_riprende_solo_eventi_pending_o_con_lease_scaduta_dopo_riavvio(monkeypatch, tmp_path: Path):
    from web.services import archivio_letture_runtime as runtime
    from web.services.registro_letture_runtime import registro_corrente

    app = _app(tmp_path)
    with app.app_context():
        registro = registro_corrente()
        registro.accoda_evento("single-studio", "09131014")
        registro.accoda_evento("single-studio", "LEASE-SCADUTA")
        reclamato = registro.reclama_evento("single-studio", "LEASE-SCADUTA", "worker-morto")
        assert reclamato is not None
        with registro.connection() as conn:
            conn.execute(
                'UPDATE "letture_eventi" SET lease_until = ? WHERE tenant_id = ? AND fascicolo_id = ?',
                ("2000-01-01T00:00:00Z", "single-studio", "LEASE-SCADUTA"),
            )
        registro.accoda_evento("single-studio", "GIA-FINITO")
        finito = registro.reclama_evento("single-studio", "GIA-FINITO", "worker-finito")
        assert finito is not None
        assert registro.concludi_evento("single-studio", "GIA-FINITO", "worker-finito", finito["generation"]) is False

        avviati: list[tuple[str, str, bool]] = []

        def avvia(_app, fascicolo_id, **kwargs):
            avviati.append((fascicolo_id, kwargs.get("tenant_slug", ""), kwargs.get("_accoda_evento", True)))
            return True

        monkeypatch.setattr(runtime, "avvia_lettura_in_background", avvia)
        report = runtime.riprendi_eventi_lettura(app, limite_per_tenant=10)

    assert {k: report[k] for k in ("tenant", "trovati", "avviati")} == {"tenant": 1, "trovati": 2, "avviati": 2}
    assert avviati == [
        ("09131014", "single-studio", False),
        ("LEASE-SCADUTA", "single-studio", False),
    ]


def test_giro_notturno_non_chiude_la_coda_se_sqlite_e_occupato(tmp_path, monkeypatch):
    import sqlite3
    from web.services import archivio_letture_runtime as runtime

    app = _app(tmp_path)

    def occupato(*args, **kwargs):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(runtime, "accoda_riletture_notturne", occupato)
    with app.app_context():
        esito = runtime.lettura_automatica_per_tutti(app, usa_marker_scheduler=True)

    assert esito["totals"]["rinvii_archivio"] == 1
    assert esito["totals"]["restano"] >= 1
    assert "controlli da ripetere" in esito["message"]


def test_evento_web_accoda_generazioni_senza_thread_nel_worker_gevent(monkeypatch, tmp_path: Path):
    from web.services import archivio_letture_runtime as runtime
    from web.services.registro_letture_runtime import CHIAVE_PERCORSO, registro_per_percorsi

    app = _app(tmp_path)
    paths = {CHIAVE_PERCORSO: str(tmp_path / "registro-eventi-web.db")}

    def thread_vietato(*args, **kwargs):
        raise AssertionError("un evento web non deve avviare thread nel worker gevent")

    monkeypatch.setattr(runtime.threading, "Thread", thread_vietato)
    with app.app_context():
        assert runtime.avvia_lettura_in_background(app, "09131014", paths=paths, tenant_slug="studio", forza=False)
        assert runtime.avvia_lettura_in_background(app, "09131014", paths=paths, tenant_slug="studio", forza=True)

    registro = registro_per_percorsi(paths)
    with registro.connection() as conn:
        riga = dict(conn.execute(
            'SELECT generation, stato, pending_force FROM "letture_eventi" WHERE tenant_id = ? AND fascicolo_id = ?',
            ("studio", "09131014"),
        ).fetchone())
    assert riga == {"generation": 2, "stato": "pending", "pending_force": 1}


def test_forza_rilegge_solo_i_due_documenti_presenti_del_fascicolo_da_testi_sql(monkeypatch, tmp_path: Path):
    from types import SimpleNamespace

    from pct.archivio_letture.collaudo import Contesto
    from pct.registro_letture import Oggetto, RegistroLetture
    from web.services import archivio_letture_runtime as runtime

    app = _app(tmp_path)
    registro = RegistroLetture(tmp_path / "registro-force-target.db")
    target_docs = [
        SimpleNamespace(id="DOC-1", nome="decreto.pdf", tipo="DECRETO", hash_sha256="a" * 64, classificazione_portale=""),
        SimpleNamespace(id="DOC-2", nome="relata.pdf", tipo="ALTRO", hash_sha256="b" * 64, classificazione_portale=""),
    ]
    letto_doc = SimpleNamespace(id="DOC-3", nome="comparsa.pdf", tipo="ALTRO", hash_sha256="d" * 64, classificazione_portale="")
    altro_doc = SimpleNamespace(id="DOC-ALTRO", nome="altro.pdf", tipo="ALTRO", hash_sha256="c" * 64, classificazione_portale="")
    target = SimpleNamespace(id="09131014", documenti=[*target_docs, letto_doc])
    altro = SimpleNamespace(id="ALTRO-FASCICOLO", documenti=[altro_doc])

    # Il recupero esplicito (forza) riprova solo le letture in errore della
    # fonte corrente: una lettura riuscita resta valida finche' il contenuto
    # non cambia, e i documenti di altri fascicoli non si toccano.
    for fascicolo, documenti in ((target, [*target_docs, letto_doc]), (altro, [altro_doc])):
        oggetti = [Oggetto(tipo="documento", oggetto_id=doc.id, nome=doc.nome, sha256=doc.hash_sha256) for doc in documenti]
        registro.registra_inventario("studio", fascicolo.id, oggetti)
        for oggetto in oggetti:
            stato = "letto" if oggetto.oggetto_id == letto_doc.id else "errore"
            registro.segna_letto("studio", fascicolo.id, oggetto, runtime.LETTORE_DOCUMENTI, stato=stato, esito={"origine": "indice"})

    letti: list[tuple[str, str]] = []

    def testi_sql(fascicolo, documento):
        letti.append((fascicolo.id, documento.id))
        return [("indice", "Udienza del 6 ottobre 2026 alle ore 14:00 sostituita da note scritte.")]

    chiamate_cu = []
    monkeypatch.setattr(runtime, "testi_documento", testi_sql)
    monkeypatch.setattr(
        "web.services.sentenza_economic_runtime._cu_tiers",
        lambda: chiamate_cu.append("cu") or [],
    )
    with app.app_context():
        report = runtime._leggi_documenti(target, registro, "studio", Contesto(), forza=True, limite=200)

    assert report["da_leggere"] == 2
    assert report["letti"] == 2
    assert chiamate_cu == ["cu"]
    assert letti == [("09131014", "DOC-1"), ("09131014", "DOC-2")]
    assert all(fid != altro.id for fid, _doc_id in letti)


def test_failed_queue_is_not_a_completed_or_unreadable_document(tmp_path, monkeypatch):
    app = _app(tmp_path)
    fid, _, _ = _seed(app)
    from web.services.registro_letture_runtime import registro_corrente, tenant_corrente
    from web.services.archivio_letture_runtime import stato_archivio_payload
    now = ['2026-10-20T00:00:00Z']
    monkeypatch.setattr('pct.registro_letture.repository._adesso',lambda: now[0])
    with app.app_context():
        registry = registro_corrente()
        tenant = tenant_corrente()
        registry.accoda_evento(tenant,fid)
        for _attempt in range(1,4):
            event = registry.reclama_evento(tenant,fid,'worker')
            registry.concludi_evento(tenant,fid,'worker',event['generation'],riuscito=False,
                errore='Schema documentale non preparato',codice_errore='DocumentAISchemaNotPrepared')
            now[0] = registry.esito_evento(tenant,fid)['available_at'] or now[0]
        result = stato_archivio_payload(_fascicolo(app,fid),registro=registry)['lettura_automatica']
        assert result['stato_coda'] == 'failed'
        assert not result['completa'] and not result['in_corso']
        assert result['tentativi'] == 3 and result['errori'] == 0
        assert result['errore_evento'] == 'Schema documentale non preparato'


def test_unavailable_queue_schema_cannot_confirm_saved_readings(tmp_path, monkeypatch):
    app = _app(tmp_path)
    from web.services.registro_letture_runtime import stato_letture_payload
    from pct.registro_letture.event_retry import ReadingEventSchemaNotPrepared
    from pct.fascicoli import TipoFascicolo
    with app.app_context():
        matter = app.extensions['core_runtime']['get_fascicoli']().nuovo('Collaudo schema letture',TipoFascicolo.CIVILE)
        def unavailable(*args, **kwargs):
            raise ReadingEventSchemaNotPrepared('Coda letture non preparata')
        monkeypatch.setattr('web.services.archivio_letture_runtime.stato_archivio_payload',unavailable)
        payload = stato_letture_payload(matter,segna_visto=False)
        assert not payload['tutto_letto']
        assert any(row['passo'] == 'archivio delle letture' and 'Coda letture non preparata' in row['motivo'] for row in payload['degradato'])


def test_rilettura_superati_dai_testi_salvati_senza_riaprire_file(monkeypatch, tmp_path: Path):
    """Il cambio di versione conserva la ricevuta e non rilegge neppure il testo SQL."""
    from types import SimpleNamespace

    from pct.archivio_letture.collaudo import Contesto
    from pct.registro_letture import Oggetto, RegistroLetture
    from web.services import archivio_letture_runtime as runtime

    app = _app(tmp_path)
    registro = RegistroLetture(tmp_path / "registro-riletture.db")
    con_testo = SimpleNamespace(id="DOC-T", nome="decreto.pdf", tipo="DECRETO", hash_sha256="e" * 64, classificazione_portale="")
    senza_testo = SimpleNamespace(id="DOC-S", nome="scansione.pdf", tipo="ALTRO", hash_sha256="f" * 64, classificazione_portale="")
    fascicolo = SimpleNamespace(id="F-RIL", documenti=[con_testo, senza_testo])
    oggetti = [Oggetto(tipo="documento", oggetto_id=d.id, nome=d.nome, sha256=d.hash_sha256) for d in fascicolo.documenti]
    registro.registra_inventario("studio", fascicolo.id, oggetti)
    for oggetto in oggetti:
        registro.segna_letto("studio", fascicolo.id, oggetto, runtime.LETTORE_DOCUMENTI, versione="2026.09.16.motore-documenti.v7")

    chiamate = []

    def testi(fascicolo_, documento, *, preferisci_salvati=False):
        chiamate.append((documento.id, preferisci_salvati))
        return [("indice", "Udienza del 6 ottobre 2027 alle ore 14:00.")] if documento.id == "DOC-T" else []

    monkeypatch.setattr(runtime, "testi_documento", testi)
    monkeypatch.setattr(runtime, "_bytes_documento", lambda *a: (_ for _ in ()).throw(AssertionError("file riaperto")))
    monkeypatch.setattr("web.services.sentenza_economic_runtime._cu_tiers", lambda: [])
    with app.app_context():
        senza = runtime._leggi_documenti(fascicolo, registro, "studio", Contesto(), forza=False, limite=200)
        scaduto = runtime._leggi_documenti(fascicolo, registro, "studio", Contesto(), forza=False, limite=200,
                                          rileggi_superati=True, fine_turno=0)
        assert scaduto["da_leggere"] == 0 and scaduto["letti"] == 0 and not chiamate
        report = runtime._leggi_documenti(fascicolo, registro, "studio", Contesto(), forza=False, limite=200,
                                          rileggi_superati=True)
    assert senza["da_leggere"] == 0
    assert report["da_leggere"] == report["riletti"] == 0
    assert chiamate == []
    letture = {l.oggetto_id: l for l in registro.letture("studio", fascicolo.id, lettore=runtime.LETTORE_DOCUMENTI)}
    assert all(l.versione_lettore == "2026.09.16.motore-documenti.v7" for l in letture.values())
    with app.app_context():
        ancora = runtime._leggi_documenti(fascicolo, registro, "studio", Contesto(), forza=False, limite=200, rileggi_superati=True)
    assert ancora["da_leggere"] == 0
    assert len(registro.superati("studio", fascicolo.id, runtime.LETTORE_DOCUMENTI, versione=runtime.VERSIONE_MOTORE_DOCUMENTI)) == 2


def test_il_giro_automatico_conserva_i_documenti_della_versione_precedente(tmp_path: Path, monkeypatch):
    """Verifica del 01/11/2026: un fascicolo chiuso restava «da leggere» dopo il cambio di versione del motore."""
    app = _app(tmp_path)
    fid, _, _ = _seed(app)
    with app.app_context():
        from web.services import archivio_letture_runtime as runtime

        primo = runtime.lettura_automatica_corrente(limite_oggetti=50)
        assert primo["documenti_letti"] >= 2
        nuova = runtime.VERSIONE_MOTORE_DOCUMENTI + "-nuova"
        monkeypatch.setattr(runtime, "VERSIONE_MOTORE_DOCUMENTI", nuova)
        # La versione nuova non rende di nuovo eleggibili le fonti già lette.
        monkeypatch.setattr("pct.archivio_letture.motore_documenti.VERSIONI_MOTORE_DOCUMENTI_COMPATIBILI", (nuova,))
        # Testo già salvato nell'indice: la rilettura non riapre il PDF.
        monkeypatch.setattr(runtime, "_testo_indice", lambda f, d: "Udienza del 6 ottobre 2027 alle ore 14:00.")
        monkeypatch.setattr(runtime, "_testo_nativo", lambda *a, **k: (_ for _ in ()).throw(AssertionError("PDF riaperto nella rilettura")))
        runtime.lettura_automatica_corrente(limite_oggetti=50)
        # Le ricevute mantengono la versione che ha realmente eseguito la lettura.
        registro, tenant = runtime.registro_corrente(), runtime.tenant_corrente()
        assert len(registro.superati(tenant, fid, runtime.LETTORE_DOCUMENTI, versione=nuova)) == 2
        letture = registro.letture(tenant, fid, lettore=runtime.LETTORE_DOCUMENTI)
        assert letture and all(l.versione_lettore != nuova for l in letture if l.stato == "letto")
        fermo = runtime.lettura_automatica_corrente(limite_oggetti=50)
        assert fermo["documenti_letti"] == 0


def test_la_riga_del_motore_pec_conta_pec_e_allegati_letti(tmp_path: Path):
    from pct.registro_letture import Oggetto, RegistroLetture
    from web.services import archivio_letture_runtime as runtime

    registro = RegistroLetture(tmp_path / "registro-pec.db")
    oggetti = [Oggetto(tipo="pec", oggetto_id="M1", nome="pec.eml", sha256="a" * 64),
               Oggetto(tipo="allegato_pec", oggetto_id="A1", nome="atto.pdf", sha256="b" * 64)]
    registro.registra_inventario("studio", "F-PEC", oggetti)
    registro.segna_letto("studio", "F-PEC", oggetti[0], runtime.LETTORE_PEC, versione=runtime.VERSIONE_MOTORE_PEC)
    runtime._segna_riga_pec(registro, "studio", "F-PEC", impronta="x")
    riga = next(r for r in registro.righe_fascicoli("studio", lettore=runtime.LETTORE_PEC) if r["fascicolo_id"] == "F-PEC")
    assert (riga["oggetti_totali"], riga["oggetti_letti"], riga["stato"]) == (2, 1, "parziale")


def test_il_giro_automatico_parte_dai_fascicoli_esaminati_da_piu_tempo(tmp_path: Path, monkeypatch):
    """01/11/2026: con l'ordine fisso per codice il tetto si esauriva sui primi fascicoli e gli altri restavano fermi."""
    from types import SimpleNamespace

    from pct.registro_letture import RegistroLetture
    from web.services import archivio_letture_runtime as runtime

    app = _app(tmp_path)
    registro = RegistroLetture(tmp_path / "registro-rotazione.db")
    for fid in ("A1", "B2"):
        registro.segna_fascicolo("studio", fid, runtime.LETTORE_DOCUMENTI, impronta="x", oggetti_totali=1, oggetti_letti=1)
    with registro.connection() as conn:  # A1 esaminato più di recente di B2
        conn.execute("UPDATE letture_fascicoli SET aggiornato_il = '2026-11-01T10:00:00' WHERE fascicolo_id = 'A1'")
        conn.execute("UPDATE letture_fascicoli SET aggiornato_il = '2026-09-17T15:03:00' WHERE fascicolo_id = 'B2'")
    fascicoli = [SimpleNamespace(id=fid, stato="DEFINITO") for fid in ("A1", "B2", "C3")]
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: SimpleNamespace(tutti=lambda archiviati=True: list(fascicoli)))
    monkeypatch.setattr(runtime, "registro_corrente", lambda: registro)
    monkeypatch.setattr(runtime, "tenant_corrente", lambda: "studio")
    ordine = []

    def leggi(fascicolo, **_k):
        ordine.append(fascicolo.id)
        return {"documenti": {"letti": 1}, "pec": {}, "promossi": 0, "restano": 0}

    monkeypatch.setattr(runtime, "leggi_fascicolo", leggi)
    monkeypatch.setattr(runtime, "_sveglia_lettura_sentenze", lambda report: None)
    with app.app_context():
        runtime.lettura_automatica_corrente(limite_oggetti=2)
    assert ordine == ["C3", "B2"]  # prima il mai letto, poi il più vecchio; A1 aspetta il giro dopo


def test_un_giro_completo_chiude_l_errore_di_un_tentativo_precedente(tmp_path: Path):
    """01/11/2026: 99 fascicoli restavano «in errore» per un «database is locked» notturno già superato."""
    app = _app(tmp_path)
    fid, _, _ = _seed(app)
    with app.app_context():
        from web.services import archivio_letture_runtime as runtime
        from web.services.registro_letture_runtime import registro_corrente, tenant_corrente

        registro, tenant = registro_corrente(), tenant_corrente()
        registro.accoda_evento(tenant, fid)
        with registro.connection() as conn:
            conn.execute("UPDATE letture_eventi SET stato='idle', attempts=3, last_error='database is locked', "
                         "last_error_code='OperationalError' WHERE fascicolo_id=?", (fid,))
        assert registro.esito_evento(tenant, fid)["stato"] == "failed"
        esito = runtime.leggi_fascicolo(_fascicolo(app, fid))
        assert esito["restano"] == 0
        assert registro.esito_evento(tenant, fid)["stato"] != "failed"
        with registro.connection() as conn:
            conn.execute("UPDATE letture_eventi SET last_error='database is locked' WHERE fascicolo_id=?", (fid,))
        runtime.leggi_fascicolo(_fascicolo(app, fid))  # fascicolo fermo: anche qui l'errore superato si chiude
        assert registro.esito_evento(tenant, fid)["stato"] != "failed"


def test_la_ripresa_della_coda_non_supera_le_letture_contemporanee(monkeypatch, tmp_path: Path):
    """02/11/2026: con 241 fascicoli in coda il tick avviava 20 letture al minuto e il worker finiva la memoria."""
    from web.services import archivio_letture_runtime as runtime
    from web.services.registro_letture_runtime import registro_corrente

    app = _app(tmp_path)
    avviati: list[str] = []

    def avvia(_app, fascicolo_id, **kwargs):
        avviati.append(fascicolo_id)
        runtime._ATTIVE.add(fascicolo_id)
        return True

    monkeypatch.setattr(runtime, "avvia_lettura_in_background", avvia)
    monkeypatch.setattr(runtime, "_ATTIVE", set())
    with app.app_context():
        registro = registro_corrente()
        for indice in range(30):
            registro.accoda_evento("single-studio", f"F{indice:03d}")
        primo = runtime.riprendi_eventi_lettura(app, limite_per_tenant=20)
        secondo = runtime.riprendi_eventi_lettura(app, limite_per_tenant=20)
        runtime._ATTIVE.clear()
        terzo = runtime.riprendi_eventi_lettura(app, limite_per_tenant=20)

    assert primo["avviati"] == runtime.LETTURE_CONCORRENTI
    assert secondo["eventi_aperti"] == 30
    assert secondo["avviati"] == 0
    assert terzo["avviati"] == runtime.LETTURE_CONCORRENTI
    assert len(avviati) == 2 * runtime.LETTURE_CONCORRENTI


def test_errore_obblighi_impedisce_la_chiusura_del_giro(tmp_path, monkeypatch):
    from web.services import archivio_letture_runtime as runtime
    from web.services.registro_letture_runtime import registro_corrente, tenant_corrente

    app = _app(tmp_path)
    fascicolo_id, _, _ = _seed(app)
    with app.app_context():
        with monkeypatch.context() as guasto:
            guasto.setattr(runtime, "_allinea_obblighi_notifica", lambda *_: ({"errore": "Scadenziario indisponibile"}, None))
            with pytest.raises(RuntimeError, match="Obblighi di notifica non allineati"):
                runtime.leggi_fascicolo(_fascicolo(app, fascicolo_id))
        stato = runtime.stato_ciclo_fascicolo(fascicolo_id, registro_corrente(), tenant_corrente())
        assert stato.stato == "in_errore" and "Scadenziario indisponibile" in stato.motivo
        assert runtime.leggi_fascicolo(_fascicolo(app, fascicolo_id))["ciclo"]["stato"] == "fermo"
