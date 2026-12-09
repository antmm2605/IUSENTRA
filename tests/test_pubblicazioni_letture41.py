"""Una consegna fallita riprende da SQL, senza riaprire documenti già letti."""
from pathlib import Path

import pytest

from pct.registro_letture.controller_modello import PresidiNonDisponibili
from tests.test_archivio_letture_runtime import _app, _seed, _fascicolo
from tests.test_archivio_letture_turni import _registro, _turno
from tests.test_document_ai_controller41 import trace_reads
from tests.test_document_ai_worker41 import _solo_consumer_isolati
from tests.test_rag_controller41 import native_rag
from tests.test_registro_letture_controller41 import registry as registry  # noqa: F401


def _snapshot_presa_visione(registro):
    with registro.connection() as conn:
        return {
            table: [tuple(row[index] for index in range(len(row))) for row in
                    conn.execute("SELECT * FROM " + table + " ORDER BY 1,2,3").fetchall()]
            for table in (
                "controllo_discordanze_viste", "controllo_pec_letture", "controllo_scadenze_viste",
            )
        }


def test_riepilogo_discordanze_consulta_senza_ddl_o_scritture_sui_backend_nativi(registry, monkeypatch):
    from flask import Flask
    from pct.controllo_studio.letture import LettureControllo
    from pct.discordanze_letture_repository import RegistroDiscordanze
    from pct.registro_letture import RegistroLetture
    from web.services import controllo_studio_letture, discordanze_letture_runtime, registro_letture_runtime

    r, _ = registry
    repo = RegistroDiscordanze(r)
    for tenant in ("studio-a", "studio-b"):
        repo.riconcilia(tenant, "fascicolo", "confronto", [{
            "chiave": "cliente", "titolo": tenant, "valoriAtto": ["Dato sintetico"],
        }])
    letture = LettureControllo(r, "studio-a")
    revision = repo.aperte("studio-a")["voci"][0]["revisione"]
    letture.conferma("utente-a", [{
        "fascicoloId": "fascicolo", "codice": "confronto", "chiave": "cliente", "revisione": revision,
    }])
    before = _snapshot_presa_visione(r)
    readonly = RegistroLetture(r.db_path, postgres_dsn=r.postgres_dsn, read_only=True)
    open_connection = readonly.connection
    statements, modes = [], []

    class Consultazione:
        def __init__(self):
            self.connection = open_connection()

        def __enter__(self):
            self.connection.__enter__()
            return self

        def __exit__(self, *exception):
            return self.connection.__exit__(*exception)

        def execute(self, sql, parameters=()):
            statements.append(sql)
            assert sql.lstrip().upper().startswith("SELECT "), sql
            return self.connection.execute(sql, parameters)

        def executescript(self, _sql):
            pytest.fail("DDL eseguito durante il riepilogo consultivo")

    def resolve(*, sola_lettura=False):
        modes.append(sola_lettura)
        return readonly

    monkeypatch.setattr(readonly, "connection", Consultazione)
    monkeypatch.setattr(discordanze_letture_runtime, "registro_corrente", resolve)
    monkeypatch.setattr(discordanze_letture_runtime, "tenant_corrente", lambda: "studio-a")
    monkeypatch.setattr(controllo_studio_letture, "registro_corrente", resolve)
    monkeypatch.setattr(controllo_studio_letture, "tenant_corrente", lambda: "studio-a")
    monkeypatch.setattr(registro_letture_runtime, "utente_corrente_id", lambda: "utente-a")
    app = Flask(__name__)
    app.config["MULTI_TENANT"] = True
    try:
        with app.test_request_context("/"):
            for _ in range(2):
                result = discordanze_letture_runtime.riepilogo_discordanze()
                assert result["ok"] and result["totale"] == 1 and result["nonLette"] == 0
                assert [v["titolo"] for v in result["voci"]] == ["studio-a"]
                assert result["voci"][0]["giaLetta"] is True
    finally:
        readonly.close()
    assert statements and modes == [True, True, True, True]
    assert _snapshot_presa_visione(r) == before
    assert LettureControllo(r, "studio-b").viste("utente-a") == {}
    assert letture.viste("utente-b") == {}


def test_presa_visione_non_conferma_la_pubblicazione_prestata_sui_backend_nativi(registry):
    from pct.controllo_studio.letture import LettureControllo
    from pct.registro_letture import RegistroLetture
    from pct.registro_letture.pubblicazione import completa_presidi_evento

    r, _ = registry
    tenant, fid, worker = "studio-sintetico", "fascicolo-sintetico", "worker-sintetico"
    initial = LettureControllo(r, tenant)
    initial.segna_pec("utente-a", ["pec-precedente"])
    before = _snapshot_presa_visione(r)
    r.accoda_evento(tenant, fid, presidi=True)
    event = r.reclama_evento(tenant, fid, worker)
    external = RegistroLetture(r.db_path, postgres_dsn=r.postgres_dsn, read_only=True)

    def claimed():
        with external.connection() as conn:
            return conn.execute(
                "SELECT claimed_presidi FROM letture_eventi WHERE tenant_id=? AND fascicolo_id=?", (tenant, fid)
            ).fetchone()[0]

    try:
        with r.evento_in_corso(tenant, fid, worker, event["generation"]):
            with pytest.raises(RuntimeError, match="pubblicazione interrotta"):
                with r.pubblicazione_evento():
                    completa_presidi_evento(r)
                    assert claimed() == 1
                    consumer = LettureControllo(r, tenant)
                    assert claimed() == 1  # Nessun commit implicito del costruttore.
                    consumer.segna_pec("utente-a", ["pec-nuova"])
                    assert consumer.pec_lette() == {"pec-precedente", "pec-nuova"}
                    raise RuntimeError("pubblicazione interrotta")
        assert claimed() == 1
    finally:
        external.close()
    assert _snapshot_presa_visione(r) == before


def test_presa_visione_writer_preparato_preserva_isolamento_e_dati_sui_backend_nativi(registry):
    from pct.controllo_studio.letture import LettureControllo, install_schema
    from pct.discordanze_letture_repository import RegistroDiscordanze

    r, _ = registry
    discordances = RegistroDiscordanze(r)
    for tenant in ("studio-a", "studio-b"):
        discordances.riconcilia(tenant, "fascicolo", "confronto", [{"chiave": "cliente", "titolo": tenant}])
    a, b = LettureControllo(r, "studio-a"), LettureControllo(r, "studio-b")
    revision = discordances.aperte("studio-a")["voci"][0]["revisione"]
    a.conferma("utente-a", [{
        "fascicoloId": "fascicolo", "codice": "confronto", "chiave": "cliente", "revisione": revision,
    }])
    a.segna_pec("utente-a", ["messaggio"])
    b.pec_non_letta("utente-b", "messaggio")
    a.segna_scadenze("utente-a", [{"id": "termine", "revisione": "revisione-a"}])
    a.segna_scadenze("utente-b", [{"id": "termine", "revisione": "revisione-b"}])
    b.segna_scadenze("utente-a", [{"id": "termine", "revisione": "altro-studio"}])
    assert a.pec_lette() == {"messaggio"} and b.pec_lette() == set()
    assert a.scadenze_viste("utente-a") == {"termine": "revisione-a"}
    assert a.scadenze_viste("utente-b") == {"termine": "revisione-b"}
    assert b.scadenze_viste("utente-a") == {"termine": "altro-studio"}
    assert a.non_viste("utente-a") == 0 and a.non_viste("utente-b") == b.non_viste("utente-a") == 1
    before = _snapshot_presa_visione(r)
    with r.transazione_pubblicazione() as conn:
        install_schema(conn, postgres=r.backend_kind == "postgres")
    assert _snapshot_presa_visione(r) == before


def test_presa_visione_schema_mancante_non_si_ripara_nel_consumer_sui_backend_nativi(registry):
    from pct.controllo_studio.letture import (
        ControlloLettureSchemaNonPreparato, LettureControllo, install_schema, schema_preparato,
    )

    r, _ = registry
    LettureControllo(r, "studio-a").segna_pec("utente-a", ["ricevuta-preesistente"])
    before = _snapshot_presa_visione(r)
    with r.connection() as conn:
        conn.execute("DROP TABLE controllo_scadenze_viste")
    with pytest.raises(ControlloLettureSchemaNonPreparato, match="dopo backup"):
        LettureControllo(r, "studio-a")
    with r.connection() as conn:
        assert not schema_preparato(conn, postgres=r.backend_kind == "postgres")
    with pytest.raises(RuntimeError, match="preparazione interrotta"):
        with r.transazione_pubblicazione() as conn:
            install_schema(conn, postgres=r.backend_kind == "postgres")
            assert schema_preparato(conn, postgres=r.backend_kind == "postgres")
            raise RuntimeError("preparazione interrotta")
    with r.connection() as conn:
        assert not schema_preparato(conn, postgres=r.backend_kind == "postgres")
    with r.transazione_pubblicazione() as conn:
        install_schema(conn, postgres=r.backend_kind == "postgres")
    assert LettureControllo(r, "studio-a").pec_lette() == {"ricevuta-preesistente"}
    assert _snapshot_presa_visione(r) == before


def test_errore_rag_riprende_solo_destinatario_dopo_lettura_nativa(tmp_path, monkeypatch):
    from lex.providers import local_ai_service
    from web.services import archivio_letture_runtime as runtime

    app = _app(tmp_path)
    fid, _, _ = _seed(app)
    actual_catalog = runtime._aggiorna_catalogo_sql
    _solo_consumer_isolati(monkeypatch)
    monkeypatch.setattr(runtime, "_aggiorna_catalogo_sql", actual_catalog)
    rag = native_rag(tmp_path)
    monkeypatch.setattr(local_ai_service, "get_local_ai_service", lambda: rag)
    index = rag.index_text_document
    failed = []

    def unavailable(**kwargs):
        failed.append(kwargs["source_id"])
        raise RuntimeError("Destinatario SQL temporaneamente indisponibile")

    monkeypatch.setattr(rag, "index_text_document", unavailable)
    registry, tenant = _registro(app)
    with app.app_context():
        manager = app.extensions["core_runtime"]["get_fascicoli"]()
        paths = [Path(manager.documents_dir) / doc.percorso for doc in _fascicolo(app, fid).documenti]
    reads = trace_reads(monkeypatch, paths)
    registry.accoda_evento(tenant, fid, presidi=True)
    _turno(app, fid)
    state = registry.esito_evento(tenant, fid)
    assert state["stato"] == "pending" and state["last_error_code"] == "PresidiNonDisponibili", state
    assert len(reads) == 2 and len(failed) == 1
    assert len(registry.letture(tenant, fid, lettore="indice_documentale")) == 2
    assert all(item.stato == "letto" for item in registry.letture(tenant, fid, lettore="indice_documentale"))
    reads.clear()
    with registry.connection() as conn:
        conn.execute("UPDATE letture_eventi SET available_at='' WHERE tenant_id=? AND fascicolo_id=?", (tenant, fid))
    monkeypatch.setattr(rag, "index_text_document", index)
    monkeypatch.setattr(runtime, "_indicizza_fonti_pendenti",
                        lambda *args, **kwargs: pytest.fail("Il retry dei destinatari non deve preindicizzare."))
    _turno(app, fid)
    assert registry.esito_evento(tenant, fid)["stato"] == "idle"
    assert reads == []
    assert len(registry.letture(tenant, fid, lettore="rag_locale")) == 2
    with rag._connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM rag_documents").fetchone()[0] == 2


def test_cache_presente_e_fascicolo_aperto_significano_scheda_pronta(monkeypatch):
    from types import SimpleNamespace
    from web.blueprints import api_v1_react as api
    from web.services import ragionamento_raccolta

    monkeypatch.setattr(api, "_lettura_cache_key", lambda fid: "chiave-sintetica")
    monkeypatch.setattr(api, "_LETTURA_CACHE", SimpleNamespace(
        get=lambda key: '{"lettura":{"stato":"in_corso"}}'))
    monkeypatch.setattr(ragionamento_raccolta, "salva_percorso_concluso", lambda *args: False)
    assert api.prepara_lettura_in_cache("fascicolo-sintetico") is True


def test_cache_non_preparata_non_diventa_consegna_riuscita(monkeypatch):
    from web.blueprints import api_v1_react as api
    from web.services import archivio_letture_runtime as runtime, obblighi_notifica_sintesi

    monkeypatch.setattr(obblighi_notifica_sintesi, "leggi_completi", lambda *args: [])
    monkeypatch.setattr(api, "prepara_lettura_in_cache", lambda *args: False)
    with pytest.raises(PresidiNonDisponibili, match="ancora da preparare"):
        runtime._prepara_lettura("fascicolo-sintetico")


def test_conferma_presidi_commit_rollback_e_nuova_richiesta_sui_backend_nativi(registry):
    from pct.registro_letture.pubblicazione import completa_presidi_evento

    r, reopen = registry
    tenant, fid, worker = "studio-sintetico", "fascicolo-sintetico", "worker-sintetico"
    r.accoda_evento(tenant, fid, presidi=True)
    evento = r.reclama_evento(tenant, fid, worker)
    with r.evento_in_corso(tenant, fid, worker, evento["generation"]):
        with pytest.raises(PresidiNonDisponibili), r.pubblicazione_evento():
            completa_presidi_evento(r)
            assert not r.presidi_in_corso(tenant, fid)
            raise PresidiNonDisponibili("Cache non confermata")
    assert reopen().presidi_in_corso(tenant, fid)
    with r.evento_in_corso(tenant, fid, worker, evento["generation"]), r.pubblicazione_evento():
        completa_presidi_evento(r)
    assert not reopen().presidi_in_corso(tenant, fid)
    r.accoda_evento(tenant, fid, presidi=True)
    with r.evento_in_corso(tenant, fid, worker, evento["generation"]), r.pubblicazione_evento():
        completa_presidi_evento(r)
        assert r.presidi_in_corso(tenant, fid)


def test_scheda_finale_richiede_la_transazione_del_claim_e_ripristina_il_contesto(registry):
    from pct.registro_letture import RegistroLetture
    from pct.registro_letture.controller_modello import PrenotazionePersa
    from pct.registro_letture.pubblicazione import evento_scheda_corrente, preparazione_scheda_evento

    r, reopen = registry
    tenant, fid, worker = "studio-sintetico", "fascicolo-sintetico", "worker-sintetico"
    r.accoda_evento(tenant, fid)
    evento = r.reclama_evento(tenant, fid, worker)
    with pytest.raises(PrenotazionePersa), preparazione_scheda_evento(r):
        pytest.fail("Una scheda finale richiede un claim nativo")
    with r.evento_in_corso(tenant, fid, worker, evento["generation"]):
        with pytest.raises(PrenotazionePersa), preparazione_scheda_evento(r):
            pytest.fail("Una scheda finale richiede la transazione proprietaria")
        with r.pubblicazione_evento():
            assert evento_scheda_corrente(r) is None
            with pytest.raises(ValueError, match="preparazione interrotta"):
                with preparazione_scheda_evento(r) as claim:
                    assert evento_scheda_corrente(reopen()) == claim
                    consultivo = RegistroLetture(r.db_path, postgres_dsn=r.postgres_dsn, read_only=True)
                    try:
                        assert evento_scheda_corrente(consultivo) is None
                    finally:
                        consultivo.close()
                    with r.evento_in_corso("altro-studio", fid, worker, evento["generation"]):
                        assert evento_scheda_corrente(r) is None
                    assert evento_scheda_corrente(r) == claim
                    raise ValueError("preparazione interrotta")
            assert evento_scheda_corrente(r) is None
    assert evento_scheda_corrente(r) is None
    assert r.esito_evento(tenant, fid)["stato"] == "running"


@pytest.mark.parametrize("esito", ["successo", "rollback", "richiesta_prima", "richiesta_dopo"])
def test_cache_finale_visibile_solo_dopo_idle_senza_perdere_richieste_concorrenti(registry, tmp_path, esito):
    from concurrent.futures import ThreadPoolExecutor
    from contextlib import nullcontext
    from flask import Flask
    from types import SimpleNamespace

    from pct.discordanze_letture_repository import RegistroDiscordanze
    from pct.registro_letture.pubblicazione import (
        completa_presidi_evento, evento_scheda_corrente, preparazione_scheda_evento,
    )
    from web.services.lettura_cache import LetturaPayloadCache, chiave_lettura
    from web.services.archivio_letture_runtime import stato_archivio_payload
    from web.services.registro_letture_runtime import registro_corrente

    r, _reopen = registry
    app = Flask("pubblicazione-scheda-nativa")
    app.config.update(MULTI_TENANT=False, REGISTRO_LETTURE_DB=str(r.db_path),
                      IUSENTRA_REGISTRO_LETTURE_DSN=r.postgres_dsn,
                      LETTURA_FASCICOLO_CACHE_DIR=str(tmp_path / "cache"))
    tenant, fid, worker = "single-studio", "fascicolo-sintetico", "worker-sintetico"
    RegistroDiscordanze(r)
    cache = LetturaPayloadCache()
    r.accoda_evento(tenant, fid, presidi=True)
    evento = r.reclama_evento(tenant, fid, worker)
    if esito == "richiesta_prima":
        r.accoda_evento(tenant, fid, presidi=True)

    def consultazione():
        with app.test_request_context("/consultazione"):
            registro = registro_corrente()
            key = chiave_lettura(tenant, fid)
            return key, cache.get(key), registro.presidi_in_corso(tenant, fid)

    with app.test_request_context("/preparazione"):
        prima = chiave_lettura(tenant, fid)
        outcome = pytest.raises(ValueError, match="rollback scheda") if esito == "rollback" else nullcontext()
        with outcome:
            with r.evento_in_corso(tenant, fid, worker, evento["generation"]), r.pubblicazione_evento():
                completa_presidi_evento(r)
                with preparazione_scheda_evento(r):
                    stato = stato_archivio_payload(SimpleNamespace(id=fid), registro=r, fatti=[])["lettura_automatica"]
                    assert stato["in_corso"] is (esito == "richiesta_prima")
                    assert stato["completa"] is (esito != "richiesta_prima")
                    futura = chiave_lettura(tenant, fid)
                    assert futura != prima
                    assert f"@coda-sql-v2@idle@{evento['generation']}@" in futura[1]
                    cache.set(futura, b'{"pronta":true}')
                    assert cache.get(futura) == b'{"pronta":true}'
                    # Nessun COMMIT implicito nella chiave, neppure con schema
                    # già preparato: il lettore esterno vede ancora i presidi.
                    with ThreadPoolExecutor(max_workers=1) as pool:
                        esterna, payload, presidi = pool.submit(consultazione).result(timeout=15)
                    assert esterna == prima and payload is None and presidi is True
                    assert r.esito_evento(tenant, fid)["stato"] == "running"
                    if esito == "rollback":
                        raise ValueError("rollback scheda")
        assert evento_scheda_corrente(r) is None
        assert chiave_lettura(tenant, fid) == prima
        assert cache.get(prima) is None
        if esito == "richiesta_dopo":
            r.accoda_evento(tenant, fid, presidi=True)
        r.concludi_evento(tenant, fid, worker, evento["generation"], riuscito=esito != "rollback",
                          errore="Preparazione non confermata" if esito == "rollback" else "")
        corrente = chiave_lettura(tenant, fid)
        if esito == "successo":
            assert corrente == futura and cache.get(corrente) == b'{"pronta":true}'
            assert not r.presidi_in_corso(tenant, fid)
        else:
            assert corrente != futura and cache.get(corrente) is None
            assert r.esito_evento(tenant, fid)["stato"] == "pending" and r.presidi_in_corso(tenant, fid)
            if esito == "rollback":
                assert cache.get(futura) is None
            else:
                assert r.esito_evento(tenant, fid)["generation"] > evento["generation"]
        # Stesso identificativo di fascicolo, altro studio: nessun riuso.
        assert cache.get(chiave_lettura("altro-studio", fid)) is None
        assert not list((tmp_path / "cache").glob("*.json"))


@pytest.mark.parametrize("stato_fonte", ["da_leggere", "prenotata", "errore"])
def test_scheda_finale_non_nasconde_fonti_pendenti_prenotate_o_in_errore(registry, stato_fonte):
    from flask import Flask
    from types import SimpleNamespace

    from pct.registro_letture.pubblicazione import preparazione_scheda_evento
    from tests.test_registro_letture_controller41 import doc
    from web.services.archivio_letture_runtime import stato_archivio_payload

    r, _reopen = registry
    tenant, fid, worker = "single-studio", "fascicolo-sintetico", "worker-sintetico"
    fonte = doc()
    r.registra_inventario(tenant, fid, [fonte])
    if stato_fonte == "prenotata":
        assert r.prenota_lettura(tenant, fid, fonte, "motore_documenti").prenotazione is not None
    elif stato_fonte == "errore":
        r.segna_letto(tenant, fid, fonte, "motore_documenti", stato="errore", esito={"errore": "Fonte illeggibile"})
    r.accoda_evento(tenant, fid)
    evento = r.reclama_evento(tenant, fid, worker)
    app = Flask("scheda-con-fonte-incompleta")
    with app.test_request_context("/preparazione"):
        with r.evento_in_corso(tenant, fid, worker, evento["generation"]), r.pubblicazione_evento():
            with preparazione_scheda_evento(r):
                stato = stato_archivio_payload(SimpleNamespace(id=fid), registro=r, fatti=[])["lettura_automatica"]
                assert stato["completa"] is False
                if stato_fonte == "errore":
                    assert stato["errori"] == 1
                else:
                    assert stato["da_leggere"] == 1
                assert r.esito_evento(tenant, fid)["stato"] == "running"
