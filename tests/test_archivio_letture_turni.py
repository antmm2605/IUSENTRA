"""Lettura del fascicolo a più riprese: progresso salvato, riavvii non contati, documento guasto chiuso.

Verifica del 02/11/2026: in produzione (2.476.0) più fascicoli da ~40 documenti
restavano fermi con «Tempo disponibile per la lettura esaurito dopo tre
tentativi»: tre riavvii dello scheduler (memoria esaurita, deploy) facevano
scadere la prenotazione e ogni scadenza contava come tentativo fallito.
"""

from __future__ import annotations

import threading

import pytest

from pct.fascicoli import TipoDocumento
from tests.test_archivio_letture_runtime import _app, _fascicolo, _pdf, _seed


@pytest.fixture
def lettura(tmp_path, monkeypatch):
    """App con tre documenti, letture contate per documento e indicizzazione esterna neutralizzata."""
    from tests.test_catena_notturna_fascicolo_completo import _ai_sintetica
    from web.services import archivio_letture_runtime as runtime

    _ai_sintetica(monkeypatch)
    monkeypatch.setenv("PCT_SEMAFORO_DB", str(tmp_path / "semaforo_motori.sqlite"))
    app = _app(tmp_path)
    fid, decreto, relata = _seed(app)
    with app.app_context():
        terzo = app.extensions["core_runtime"]["get_fascicoli"]().aggiungi_documento(
            fid, nome_file="ordinanza.pdf", tipo=TipoDocumento.ALTRO,
            contenuto=_pdf([
                "TRIBUNALE DI TORINO - Sezione Prima Civile - R.G. n. 777/2026",
                "Il Giudice, sentite le parti, rinvia la causa all'udienza del 20/01/2027 alle ore 10.00",
                "per la precisazione delle conclusioni e assegna alle parti i termini di legge.",
                "Si comunichi alle parti costituite a cura della cancelleria.",
            ]),
        )
    letti: list[str] = []
    originale = runtime._leggi_un_documento

    def conta(fascicolo, registro, tenant, fascicolo_id, contesto, oggetto, **kwargs):
        letti.append(oggetto.oggetto_id)
        return originale(fascicolo, registro, tenant, fascicolo_id, contesto, oggetto, **kwargs)

    monkeypatch.setattr(runtime, "_leggi_un_documento", conta)
    monkeypatch.setattr(runtime, "_indicizza_fonti_pendenti", lambda *a, **k: {})
    monkeypatch.setattr(runtime, "OGGETTI_PER_GIRO", 1)
    # Le verifiche finali del fascicolo hanno i loro test: qui conta la coda.
    monkeypatch.setattr("web.services.discordanze_letture_runtime.verifica_discordanze_fascicolo", lambda *a, **k: {})
    return app, fid, [decreto, relata, terzo.id], letti


def _turno(app, fid, *, paths=None):
    """Un turno della coda, come lo avvia il tick dello scheduler, atteso fino alla fine."""
    from web.services import archivio_letture_runtime as runtime

    with app.app_context():
        assert runtime.avvia_lettura_in_background(app, fid, paths=paths, _accoda_evento=False)
    for thread in threading.enumerate():
        if thread.name == f"archivio-letture-{fid}":
            thread.join(timeout=120)


def _registro(app):
    from web.services.registro_letture_runtime import registro_corrente, tenant_corrente

    with app.app_context():
        return registro_corrente(), tenant_corrente()


@pytest.mark.parametrize("fonti_preparate", [False, True])
def test_scheda_preparata_dal_worker_e_riusata_dalla_get_senza_riletture(lettura, tmp_path, monkeypatch, fonti_preparate):
    from concurrent.futures import ThreadPoolExecutor
    from pathlib import Path
    from flask import g

    from pct.registro_letture import RegistroLetture
    from tests.test_archivio_letture_runtime import HEADERS
    from tests.test_document_ai_controller41 import trace_reads
    from web.blueprints import api_v1_react as api

    app, fid, documenti, letti = lettura
    registro, tenant = _registro(app)
    paths = {}
    if fonti_preparate:
        from pct.pannelli_pronti.preparazione import prepara_database
        from web.services.pannelli_pronti_fonti import CHIAVI_FILE, TABELLE_PEC, TABELLE_STUDIO, percorso_pec
        from web.services.pec_pipeline_runtime import repository_from_paths
        from web.services.storage_runtime import get_request_studio_db

        with app.test_request_context("/preparazione-fonti"):
            studio = get_request_studio_db(app.config["FASCICOLI_DB"])
            paths = {key: app.config[key] for key in (*CHIAVI_FILE, "FASCICOLI_DB", "EMAIL_CASELLA_DB") if app.config.get(key)}
            paths.update(STUDIO_DB=str(studio.db_path), REGISTRO_LETTURE_DB=str(registro.db_path))
            repository_from_paths(paths)
            for path, tabelle in ((paths["STUDIO_DB"], TABELLE_STUDIO), (str(registro.db_path), ())):
                prepara_database(path, tabelle_senza_fascicolo=tabelle, backup_dir=tmp_path / "backup-fonti", applica=True)
            prepara_database(percorso_pec(paths), tabelle_senza_fascicolo=TABELLE_PEC,
                             backup_dir=tmp_path / "backup-fonti", applica=True, sole_tabelle_condivise=True)

        @app.before_request
        def fonti_della_richiesta():
            g.data_paths = dict(paths)

    with app.app_context():
        gestore = app.extensions["core_runtime"]["get_fascicoli"]()
        originali = [Path(gestore.documents_dir) / doc.percorso for doc in gestore.get(fid).documenti]
    aperture = trace_reads(monkeypatch, originali)
    prima_della_conclusione = []
    concludi = RegistroLetture.concludi_evento

    def consulta_durante_running():
        with app.test_request_context(f"/api/v1/ui/fascicoli/{fid}/lettura", headers=HEADERS):
            g.data_paths = dict(paths)
            preparata = api.lettura_preparata(fid)
        risposta = app.test_client().get(f"/api/v1/ui/fascicoli/{fid}/lettura", headers=HEADERS)
        return preparata, risposta.status_code, risposta.get_json()

    def concludi_dopo_consultazione(self, tenant_id, fascicolo_id, *args, **kwargs):
        if (tenant_id, fascicolo_id) == (tenant, fid) and kwargs.get("riuscito"):
            # Il payload finale è già stato confermato, ma la coda è ancora
            # running. Un altro thread web deve vedere quel lavoro in corso.
            aperti = len(aperture)
            with ThreadPoolExecutor(max_workers=1) as pool:
                risultato = pool.submit(consulta_durante_running).result(timeout=15)
            prima_della_conclusione.append((self.esito_evento(tenant, fid)["stato"], risultato, len(aperture) - aperti))
        return concludi(self, tenant_id, fascicolo_id, *args, **kwargs)

    monkeypatch.setattr(RegistroLetture, "concludi_evento", concludi_dopo_consultazione)
    registro.accoda_evento(tenant, fid)
    _turno(app, fid, paths=paths)
    assert len(prima_della_conclusione) == 1
    stato_reale, (prematura, status, in_lavorazione), aperture_get = prima_della_conclusione[0]
    assert stato_reale == "running" and prematura is None and status == 200 and aperture_get == 0
    assert in_lavorazione["lettura"]["archivio"]["lettura_automatica"]["in_corso"] is True
    assert in_lavorazione["lettura"]["archivio"]["lettura_automatica"]["completa"] is False
    assert registro.esito_evento(tenant, fid)["stato"] == "idle"
    assert sorted(letti) == sorted(documenti)
    aperture.clear()
    with app.test_request_context(f"/api/v1/ui/fascicoli/{fid}/lettura", headers=HEADERS):
        g.data_paths = dict(paths)
        chiave = api._lettura_cache_key(fid)
        assert ("@impronta:" in chiave[1]) is fonti_preparate
        assert api._LETTURA_CACHE._db_parts(chiave)[:2] == (tenant, fid)
        preparata = api.lettura_preparata(fid)
        assert preparata is not None, "La GET deve trovare la pubblicazione completata dal worker"
    risposta = app.test_client().get(f"/api/v1/ui/fascicoli/{fid}/lettura", headers=HEADERS)
    assert risposta.status_code == 200 and risposta.data == preparata
    payload = risposta.get_json()["lettura"]
    assert payload["archivio"]["lettura_automatica"]["in_corso"] is False
    assert payload["archivio"]["lettura_automatica"]["completa"] is True
    assert payload["letture_in_corso"]["totale"] == 0 and not payload["verifiche"]["in_corso"]
    assert aperture == [] and sorted(letti) == sorted(documenti)
    if fonti_preparate:
        from dataclasses import replace
        from pct.registro_letture import Fatto

        with app.test_request_context("/variazione-sintetica", headers=HEADERS):
            g.data_paths = dict(paths)
            altra = api._lettura_cache_key("altro-fascicolo")
            fonte = registro.oggetti(tenant, fid)[0]
            registro.registra_fatti(tenant, fid, fonte, "documenti", [Fatto(
                categoria="data", campo="udienza", valore="2027-02-15", valore_letto="15/02/2027",
                etichetta="Udienza sintetica aggiornata", verifica="verificata", confidenza=1,
            )])
            dopo_fatti = api._lettura_cache_key(fid)
            assert dopo_fatti != chiave and api.lettura_preparata(fid) is None
            oggetti = registro.oggetti(tenant, fid)
            registro.registra_inventario(tenant, fid, [
                replace(oggetto, sha256="b" * 64, sha256_archivio="b" * 64)
                if oggetto.oggetto_id == fonte.oggetto_id else oggetto for oggetto in oggetti
            ])
            assert api._lettura_cache_key(fid) != dopo_fatti
            assert api._lettura_cache_key("altro-fascicolo") == altra
        assert aperture == [] and sorted(letti) == sorted(documenti)


def test_fascicolo_grande_si_completa_in_piu_turni_senza_rileggere(lettura, monkeypatch):
    from web.services import archivio_letture_runtime as runtime

    app, fid, documenti, letti = lettura
    from types import SimpleNamespace

    tempo = 0
    leggi_fascicolo = runtime.leggi_fascicolo

    def leggi_un_giro(*args, **kwargs):
        nonlocal tempo
        report = leggi_fascicolo(*args, **kwargs)
        tempo += runtime.SECONDI_PER_TURNO
        return report

    monkeypatch.setattr(runtime, "time", SimpleNamespace(monotonic=lambda: tempo))
    monkeypatch.setattr(runtime, "leggi_fascicolo", leggi_un_giro)
    registro, tenant = _registro(app)
    registro.accoda_evento(tenant, fid)

    _turno(app, fid)
    stato = registro.esito_evento(tenant, fid)
    assert stato["stato"] == "pending" and stato["attempts"] == 0 and not stato["last_error"]
    assert len(letti) == 1

    _turno(app, fid)
    assert len(letti) == 2 and registro.esito_evento(tenant, fid)["stato"] == "pending"

    _turno(app, fid)
    stato = registro.esito_evento(tenant, fid)
    assert stato["stato"] == "idle" and not stato["last_error"]
    assert sorted(letti) == sorted(documenti), "ogni documento letto una sola volta in tutti i turni"
    assert not registro.da_leggere(tenant, fid, runtime.LETTORE_DOCUMENTI, tipi=("documento",))
    with registro.connection() as conn:
        esiti = [r[0] for r in conn.execute(
            "SELECT stato FROM letture_eventi_esiti WHERE fascicolo_id=? ORDER BY attempt", (fid,)).fetchall()]
    assert esiti == ["partial", "partial", "succeeded"]


def test_prenotazione_scaduta_per_riavvio_non_conta_e_riprende_dal_salvato(lettura):
    from web.services import archivio_letture_runtime as runtime

    app, fid, documenti, letti = lettura
    registro, tenant = _registro(app)
    with app.app_context():
        runtime.leggi_fascicolo(_fascicolo(app, fid), limite=1)  # un documento letto prima del riavvio
    assert len(letti) == 1
    registro.accoda_evento(tenant, fid)
    for morto in range(3):  # tre riavvii dello scheduler a metà lavoro
        assert registro.reclama_evento(tenant, fid, f"worker-morto-{morto}")
        with registro.connection() as conn:
            conn.execute("UPDATE letture_eventi SET lease_until='2000-01-01T00:00:00Z' WHERE fascicolo_id=?", (fid,))

    _turno(app, fid)
    stato = registro.esito_evento(tenant, fid)
    assert stato["stato"] == "idle" and not stato["last_error"], stato
    assert sorted(letti) == sorted(documenti), "il turno dopo il riavvio legge solo i documenti mancanti"


def test_documento_sempre_in_errore_si_chiude_e_non_blocca_il_fascicolo(lettura, monkeypatch, caplog):
    import logging

    from web.services import archivio_letture_runtime as runtime

    app, fid, documenti, letti = lettura
    guasto = documenti[0]
    originale = runtime.leggi_testo

    def rotto(testo, **kwargs):
        if (kwargs.get("metadata") or {}).get("documento_id") == guasto:
            raise ValueError("struttura del testo non interpretabile")
        return originale(testo, **kwargs)

    monkeypatch.setattr(runtime, "leggi_testo", rotto)
    registro, tenant = _registro(app)
    registro.accoda_evento(tenant, fid)
    with caplog.at_level(logging.WARNING, logger=runtime.logger.name):
        _turno(app, fid)

    stato = registro.esito_evento(tenant, fid)
    assert stato["stato"] == "failed" and stato["last_error_code"] == "LettureIncomplete", stato
    # Esito governato (fonti da recuperare), non un guasto: un avviso senza traccia, mai «interrotta» (19/12/2026).
    finali = [r for r in caplog.records if "Lettura in sfondo del fascicolo" in r.getMessage()]
    assert [(r.levelno, r.exc_info) for r in finali] == [(logging.WARNING, None)], [r.getMessage() for r in finali]
    assert "fonti da recuperare" in finali[0].getMessage() and "interrotta" not in finali[0].getMessage()
    letture = {lt.oggetto_id: lt for lt in registro.letture(tenant, fid, lettore=runtime.LETTORE_DOCUMENTI)}
    assert letture[guasto].stato == "non_leggibile"
    # All'avvocato il motivo in italiano; l'eccezione del motore resta nel campo «causa» per l'audit.
    assert "3 volte" in letture[guasto].esito["motivo"] and "ValueError" not in letture[guasto].esito["motivo"]
    assert "struttura del testo" in letture[guasto].esito["causa"]
    assert all(letture[d].stato == "letto" for d in documenti[1:])
    assert not registro.da_leggere(tenant, fid, runtime.LETTORE_DOCUMENTI, tipi=("documento",))


def test_guasto_del_registro_non_si_attribuisce_al_documento(lettura, monkeypatch):
    import sqlite3

    from web.services import archivio_letture_runtime as runtime

    app, fid, documenti, _letti = lettura
    monkeypatch.setattr(runtime, "leggi_testo", lambda *a, **k: (_ for _ in ()).throw(sqlite3.OperationalError("database is locked")))
    registro, tenant = _registro(app)
    with app.app_context(), pytest.raises(sqlite3.OperationalError):
        runtime.leggi_fascicolo(_fascicolo(app, fid))
    assert {lt.stato for lt in registro.letture(tenant, fid, lettore=runtime.LETTORE_DOCUMENTI)} <= {"letto"}


def test_riconvalida_riprende_i_fermi_storici_senza_rileggere_il_gia_letto(lettura):
    from pct.registro_letture.event_retry import ERRORE_TEMPO_STORICO
    from web.services import archivio_letture_runtime as runtime

    app, fid, documenti, letti = lettura
    registro, tenant = _registro(app)
    with app.app_context():
        runtime.leggi_fascicolo(_fascicolo(app, fid), limite=2)
    gia_letti = list(letti)
    registro.accoda_evento(tenant, fid)
    registro.accoda_evento(tenant, "ALTRO-FERMO")
    with registro.connection() as conn:
        conn.execute("UPDATE letture_eventi SET stato='idle',attempts=3,last_error=?,last_error_code='LeaseExpired'",
                     (ERRORE_TEMPO_STORICO,))
    assert registro.esito_evento(tenant, fid)["stato"] == "failed"

    # Di giorno: si riprendono subito i soli fermi del vecchio conteggio, a lotti.
    assert runtime.riprendi_letture_ferme(registro, tenant, ora=11, limite=1) == 1
    assert runtime.riprendi_letture_ferme(registro, tenant, ora=11, limite=1) == 1
    assert runtime.riprendi_letture_ferme(registro, tenant, ora=11, limite=1) == 0  # idempotente
    assert registro.esito_evento(tenant, fid)["stato"] == "pending"

    _turno(app, fid)
    assert registro.esito_evento(tenant, fid)["stato"] == "idle"
    assert letti[:len(gia_letti)] == gia_letti and len(letti) == len(documenti)
    assert sorted(letti) == sorted(documenti), "i documenti già letti non si rileggono"


def test_il_tick_riprende_i_fermi_e_rispetta_le_letture_contemporanee(tmp_path, monkeypatch):
    from pct.registro_letture.event_retry import ERRORE_TEMPO_STORICO
    from web.services import archivio_letture_runtime as runtime

    app = _app(tmp_path)
    avviati: list[str] = []

    def avvia(_app, fascicolo_id, **kwargs):
        avviati.append(fascicolo_id)
        runtime._ATTIVE.add(fascicolo_id)
        return True

    monkeypatch.setattr(runtime, "avvia_lettura_in_background", avvia)
    monkeypatch.setattr(runtime, "_ATTIVE", set())
    registro, tenant = _registro(app)
    for indice in range(5):
        registro.accoda_evento(tenant, f"FERMO-{indice}")
    with registro.connection() as conn:
        conn.execute("UPDATE letture_eventi SET stato='idle',attempts=3,last_error=?,last_error_code='LeaseExpired'",
                     (ERRORE_TEMPO_STORICO,))
    with app.app_context():
        report = runtime.riprendi_eventi_lettura(app, limite_per_tenant=20)
        assert report["ferme_riprese"] == 5
        assert report["avviati"] == runtime.LETTURE_CONCORRENTI
        assert runtime.riprendi_eventi_lettura(app, limite_per_tenant=20)["ferme_riprese"] == 0


def test_il_tick_prioritario_riprende_solo_il_fascicolo_con_fonte_nuova(tmp_path, monkeypatch):
    from web.services import archivio_letture_runtime as runtime

    app = _app(tmp_path)
    registro, tenant = _registro(app)
    registro.accoda_evento(tenant, "STORICO")
    registro.accoda_evento(tenant, "DOCUMENTO-NUOVO", prioritario=True)
    avviati = []

    def avvia(_app, fascicolo_id, **_kwargs):
        avviati.append(fascicolo_id)
        return True

    def manutenzione_non_ammessa(*_args):
        pytest.fail("La corsia prioritaria non avvia manutenzione degli altri fascicoli")

    monkeypatch.setattr(runtime, "avvia_lettura_in_background", avvia)
    monkeypatch.setattr(runtime, "letture_attive", lambda: 0)
    monkeypatch.setattr(runtime, "accoda_riletture_notturne", manutenzione_non_ammessa)
    monkeypatch.setattr(runtime, "aggiorna_esperienza_conclusi", manutenzione_non_ammessa)
    with app.app_context():
        report = runtime.riprendi_eventi_lettura(app, solo_prioritari=True)

    assert report["trovati"] == report["avviati"] == 1
    assert avviati == ["DOCUMENTO-NUOVO"]
    assert registro.esito_evento(tenant, "STORICO")["stato"] == "pending"


def test_indice_rinviato_libera_il_turno_e_non_chiude_il_fascicolo(lettura, monkeypatch):
    from web.services import archivio_letture_runtime as runtime

    app, fid, documenti, letti = lettura
    esiti_indice = iter(({"rinviato": True}, {}))
    monkeypatch.setattr(runtime, "_indicizza_fonti_pendenti", lambda *a, **k: next(esiti_indice))
    registro, tenant = _registro(app)
    registro.accoda_evento(tenant, fid)

    _turno(app, fid)
    stato = registro.esito_evento(tenant, fid)
    assert stato["stato"] == "pending" and stato["attempts"] == 0
    assert not letti

    _turno(app, fid)
    assert registro.esito_evento(tenant, fid)["stato"] == "idle"
    assert sorted(letti) == sorted(documenti)


def test_blocco_sql_sui_fatti_rimette_in_coda_senza_contare_un_errore(lettura, monkeypatch):
    import sqlite3

    from web.services import archivio_letture_runtime as runtime

    app, fid, documenti, letti = lettura
    originale = runtime.leggi_fascicolo

    def archivio_occupato(*args, **kwargs):
        raise sqlite3.OperationalError("database is locked")

    registro, tenant = _registro(app)
    registro.accoda_evento(tenant, fid)
    monkeypatch.setattr(runtime, "leggi_fascicolo", archivio_occupato)
    _turno(app, fid)
    stato = registro.esito_evento(tenant, fid)
    assert stato["stato"] == "pending" and stato["attempts"] == 0
    assert not stato["last_error"]

    monkeypatch.setattr(runtime, "leggi_fascicolo", originale)
    _turno(app, fid)
    assert registro.esito_evento(tenant, fid)["stato"] == "idle"
    assert sorted(letti) == sorted(documenti)
