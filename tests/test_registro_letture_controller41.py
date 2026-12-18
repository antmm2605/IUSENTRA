"""Contratto del controller su SQLite e PostgreSQL: nessun archivio reale."""
from dataclasses import replace
import hashlib
import os
import uuid

import pytest

from pct.registro_letture import Fatto, Oggetto, RegistroLetture
from pct.registro_letture.controller_modello import FonteSuperata, PrenotazionePersa, StatoPrenotazione

TENANT, CASE, READER = "studio-sintetico", "fascicolo-sintetico", "motore_documenti"


def doc(name="d1", content=b"testo sintetico"):
    digest = hashlib.sha256(content).hexdigest()
    return Oggetto(tipo="documento", oggetto_id=name, nome=name + ".pdf",
                   sha256=digest, sha256_archivio=digest, dimensione=len(content))


@pytest.fixture(params=["sqlite", "postgres"])
def registry(tmp_path, request):
    instances = []
    admin = None
    if request.param == "postgres":
        dsn = os.environ.get("IUSENTRA_TEST_PG_DSN", "")
        if not dsn:
            pytest.skip("IUSENTRA_TEST_PG_DSN necessario per il backend PostgreSQL reale")
        import psycopg2
        from psycopg2.extensions import make_dsn
        schema = "letture_test_" + uuid.uuid4().hex
        admin = psycopg2.connect(dsn)
        admin.autocommit = True
        with admin.cursor() as cursor:
            cursor.execute('CREATE SCHEMA "' + schema + '"')
        parameters = {"postgres_dsn": make_dsn(dsn, options="-c search_path=" + schema)}
    else:
        parameters = {"db_path": tmp_path / "registro.db"}

    def open_registry():
        value = RegistroLetture(**parameters)
        instances.append(value)
        return value

    try:
        yield open_registry(), open_registry
    finally:
        for value in instances:
            value.close()
        if admin:
            with admin.cursor() as cursor:
                cursor.execute('DROP SCHEMA "' + schema + '" CASCADE')
            admin.close()


def fact(value="2027-01-20"):
    return Fatto(categoria="data", campo="udienza", valore=value, valore_letto=value,
                 etichetta="Udienza sintetica", verifica="verificata", confidenza=1)


def complete(registry, item, *, tenant=TENANT, case=CASE, reader=READER):
    acquired = registry.prenota_lettura(tenant, case, item, reader)
    assert acquired.stato == StatoPrenotazione.ACQUISITA
    with registry.lettura_in_corso(acquired.prenotazione):
        with registry.pubblicazione_lettura(acquired.prenotazione):
            registry.registra_fatti(tenant, case, item, "pec" if reader == "motore_pec" else "documenti", [fact()])
            registry.segna_letto(tenant, case, item, reader, versione="storica")
    return acquired.prenotazione


def test_successo_immutato_versione_nuova_e_modifica_solo_un_documento(registry):
    r, _ = registry
    one, two = doc("1"), doc("2", b"secondo")
    r.registra_inventario(TENANT, CASE, [one, two])
    assert len(r.da_leggere(TENANT, CASE, READER)) == 2
    complete(r, one)
    complete(r, two)
    assert r.da_leggere(TENANT, CASE, READER, versione="nuova") == []
    assert r.prenota_lettura(TENANT, CASE, one, READER).stato == StatoPrenotazione.GIA_LETTO
    changed = doc("1", b"revisione modificata")
    r.registra_inventario(TENANT, CASE, [changed, two])
    assert r.da_leggere(TENANT, CASE, READER) == [changed]
    complete(r, changed)
    assert r.da_leggere(TENANT, CASE, READER) == []
    old = next(l for l in r.letture(TENANT, CASE) if l.oggetto_id == "2")
    assert old.versione_lettore == "storica"


@pytest.mark.parametrize("recupero", ["fonte", "fascicolo"])
def test_errore_storico_scadenze_pdf_visibile_e_recuperabile_senza_riaprire_successi(registry, recupero):
    from pct.registro_letture.recuperi import richiedi_fonte

    r, _ = registry
    reader = "scadenze_pdf"
    failed, valid = doc("errore-storico"), doc("positivo", b"positivo senza scadenze")
    legacy_error = {"candidati": [], "errore": "documento non leggibile"}
    for tenant, case in [(TENANT, CASE), ("altro-studio", CASE), (TENANT, "altro-fascicolo")]:
        r.registra_inventario(tenant, case, [failed, valid])
        # Esatto esito prodotto dal vecchio catch del worker, senza mock del registro.
        r.segna_letto(tenant, case, failed, reader, versione="scadenze-pdf.v1", esito=legacy_error)
        r.segna_letto(tenant, case, valid, reader, versione="storica", esito={"candidati": []})
    r.segna_letto(TENANT, CASE, failed, READER, esito=legacy_error)

    def saved():
        with r.connection() as conn:
            return [dict(row) for row in conn.execute(
                "SELECT * FROM letture ORDER BY tenant_id,fascicolo_id,oggetto_id,lettore"
            ).fetchall()]

    before = saved()
    for _ in range(2):
        state = r.stato_fascicolo(TENANT, CASE, lettori=(reader,))
        status, = state.lettori
        assert (status.letti, status.errori, status.da_leggere) == (1, 1, 0)
        assert not status.completa and not state.tutto_letto
        assert r.conteggi_letture(TENANT, lettore=reader)[CASE] == {"errore": 1, "letto": 1}
        assert r.da_leggere(TENANT, CASE, reader) == []
    assert saved() == before  # Classificazione consultiva: non riscrive la ricevuta storica.
    assert r.letture(TENANT, CASE, lettore=READER)[0].stato == "letto"
    assert richiedi_fonte(r, TENANT, CASE, valid, reader) == 0

    def request():
        if recupero == "fonte":
            return richiedi_fonte(r, TENANT, CASE, failed, reader)
        return r.prepara_recupero(TENANT, CASE, 1)

    # Ricevuta corretta e lavoro sono nella stessa transazione anche in caso di rollback.
    with pytest.raises(RuntimeError, match="prima del commit"):
        with r.transazione_pubblicazione():
            assert request() == 1
            raise RuntimeError("interruzione prima del commit")
    assert saved() == before
    assert r.da_leggere(TENANT, CASE, reader) == []

    assert request() == 1
    assert r.da_leggere(TENANT, CASE, reader) == [failed]
    acquired = r.prenota_lettura(TENANT, CASE, failed, reader)
    assert acquired.stato == StatoPrenotazione.ACQUISITA
    with r.lettura_in_corso(acquired.prenotazione):
        r.segna_letto(TENANT, CASE, failed, reader, esito={"candidati": []})
    assert r.da_leggere(TENANT, CASE, reader) == []
    assert r.prenota_lettura(TENANT, CASE, failed, reader).stato == StatoPrenotazione.GIA_LETTO
    assert richiedi_fonte(r, TENANT, CASE, failed, reader) == 0
    assert r.prepara_recupero(TENANT, CASE, 2) == 0
    assert r.stato_fascicolo(TENANT, CASE, lettori=(reader,)).tutto_letto

    def preserved(row):
        return not (row["tenant_id"] == TENANT and row["fascicolo_id"] == CASE
                    and row["oggetto_id"] == failed.oggetto_id and row["lettore"] == reader)

    assert [row for row in saved() if preserved(row)] == [row for row in before if preserved(row)]


@pytest.mark.parametrize("commit", [False, True])
def test_costruttore_discordanze_e_consumer_non_confermano_la_pubblicazione(registry, tmp_path, commit):
    import json
    from concurrent.futures import ThreadPoolExecutor
    from contextlib import nullcontext
    from flask import Flask
    from pct.discordanze_letture_repository import RegistroDiscordanze
    from pct.registro_letture.pubblicazione import completa_presidi_evento
    from web.services.fascicolo_lettura_verifiche import leggi_registro

    r, reopen = registry
    tenant = "single-studio"
    old, new = {"esiti": {"prova": "precedente"}}, {"esiti": {"prova": "corrente"}}
    RegistroDiscordanze(r).pubblica_esito(tenant, CASE, old)
    r.accoda_evento(tenant, CASE, presidi=True)
    event = r.reclama_evento(tenant, CASE, "writer-discordanze")
    app = Flask("esiti-transazionali", instance_path=str(tmp_path))
    app.config.update(MULTI_TENANT=False, REGISTRO_LETTURE_DB=str(r.db_path),
                      IUSENTRA_REGISTRO_LETTURE_DSN=r.postgres_dsn)

    def external():
        other = reopen()
        try:
            with other.connection() as conn:
                payload = conn.execute(
                    "SELECT payload_json FROM letture_verifiche_esiti WHERE tenant_id=? AND fascicolo_id=?",
                    (tenant, CASE),
                ).fetchone()[0]
            return json.loads(payload), other.presidi_in_corso(tenant, CASE)
        finally:
            other.close()

    expected = nullcontext() if commit else pytest.raises(RuntimeError, match="prima del commit")
    with ThreadPoolExecutor(max_workers=1) as pool, app.test_request_context("/lettura", method="GET"):
        with expected, r.evento_in_corso(tenant, CASE, "writer-discordanze", event["generation"]):
            with r.pubblicazione_evento():
                completa_presidi_evento(r)
                # Anche un costruttore writer normale deve conservare la transazione proprietaria.
                RegistroDiscordanze(r).pubblica_esito(tenant, CASE, new)
                assert leggi_registro(CASE)["esiti"] == new["esiti"]
                assert pool.submit(external).result(timeout=10) == (old, True)
                if not commit:
                    raise RuntimeError("interruzione prima del commit")
        assert pool.submit(external).result(timeout=10) == (new if commit else old, not commit)
        assert leggi_registro(CASE)["esiti"] == (new if commit else old)["esiti"]


def test_schema_discordanze_assente_richiede_prepare_con_backup_e_conserva_decisioni(registry, tmp_path):
    import hashlib
    import json
    from pct.discordanze_letture_repository import RegistroDiscordanze
    from pct.registro_letture import controller_schema
    from tools.prepare_reading_runtime import prepare_queue

    r, _ = registry
    source = doc()
    r.registra_inventario(TENANT, CASE, [source])
    r.registra_fatti(TENANT, CASE, source, "documenti", [fact()])
    first = r.fatti(TENANT, CASE)[0]
    r.decidi_fatto(TENANT, first.id, verifica="corretta", valore="2027-01-21", utente_id="avvocato")
    repo = RegistroDiscordanze(r)
    repo.riconcilia(TENANT, CASE, "controllo-sintetico", [{"chiave": "prova", "motivo": "riscontro conservato"}])
    with r.connection() as conn:
        preserved = {table: [tuple(row[i] for i in range(len(row))) for row in conn.execute("SELECT * FROM " + table)]
                     for table in ("letture_fatti", "letture_discordanze", "letture_discordanze_audit")}
        conn.execute("DROP TABLE letture_verifiche_esiti")
    with r.connection() as conn, pytest.raises(controller_schema.ControllerSchemaNonPreparato):
        controller_schema.require_prepared(conn, postgres=r.backend_kind == "postgres")
    with pytest.raises(controller_schema.ControllerSchemaNonPreparato):
        RegistroDiscordanze(r)

    destination = tmp_path / "backup-schema-accessorio"
    assert prepare_queue(r, TENANT, destination)
    backup_dir, = [path for path in (destination / controller_schema.VERSIONE).iterdir() if path.is_dir()]
    assert uuid.UUID(backup_dir.name).hex == backup_dir.name
    manifest = json.loads((backup_dir / "manifest.json").read_text())
    snapshot, = [path for path in backup_dir.iterdir() if path.name != "manifest.json"]
    assert hashlib.sha256(snapshot.read_bytes()).hexdigest() == manifest["backup"]["sha256"]
    with r.connection() as conn:
        controller_schema.require_prepared(conn, postgres=r.backend_kind == "postgres")
        for table, rows in preserved.items():
            assert [tuple(row[i] for i in range(len(row))) for row in conn.execute("SELECT * FROM " + table)] == rows
    assert RegistroDiscordanze(r).esito(TENANT, CASE) == ({}, "")
    assert not prepare_queue(r, TENANT, destination)


def test_claim_tra_istanze_ed_esito_perso_non_pubblicano_fatti_o_ricevute(registry):
    r, reopen = registry
    source = doc()
    r.registra_inventario(TENANT, CASE, [source])
    first = r.prenota_lettura(TENANT, CASE, source, READER).prenotazione
    other = reopen()
    assert other.prenota_lettura(TENANT, CASE, source, READER).stato == StatoPrenotazione.OCCUPATA
    with other.connection() as conn:
        conn.execute("UPDATE letture_lavori SET lease_until='2000-01-01T00:00:00Z'")
    newer = other.prenota_lettura(TENANT, CASE, source, READER).prenotazione
    assert newer and newer.token != first.token
    with r.lettura_in_corso(first), pytest.raises(PrenotazionePersa):
        with r.pubblicazione_lettura(first):
            r.registra_fatti(TENANT, CASE, source, "documenti", [fact()])
            r.segna_letto(TENANT, CASE, source, READER)
    assert r.fatti(TENANT, CASE) == []
    assert r.letture(TENANT, CASE) == []
    with r.lettura_in_corso(first), pytest.raises(PrenotazionePersa):
        r.segna_letto(TENANT, CASE, source, READER, stato="errore", esito={"errore": "vecchio"})
    assert r.letture(TENANT, CASE) == []


def test_transazione_fatti_ricevuta_rollback_e_seconda_istanza(registry):
    r, reopen = registry
    source = doc()
    r.registra_inventario(TENANT, CASE, [source])
    claim = r.prenota_lettura(TENANT, CASE, source, READER).prenotazione
    other = reopen()
    with pytest.raises(ValueError, match="interruzione"):
        with r.lettura_in_corso(claim), r.pubblicazione_lettura(claim):
            other.registra_fatti(TENANT, CASE, source, "documenti", [fact()])
            other.segna_letto(TENANT, CASE, source, READER)
            raise ValueError("interruzione prima del commit")
    assert r.fatti(TENANT, CASE) == [] and r.letture(TENANT, CASE) == []
    with r.lettura_in_corso(claim), r.pubblicazione_lettura(claim):
        other.registra_fatti(TENANT, CASE, source, "documenti", [fact()])
        other.segna_letto(TENANT, CASE, source, READER)
    assert len(r.fatti(TENANT, CASE)) == len(r.letture(TENANT, CASE)) == 1


def test_fonte_cambiata_fence_anche_senza_evento_e_senza_claim(registry):
    r, _ = registry
    old, new = doc(), doc(content=b"nuovo")
    r.registra_inventario(TENANT, CASE, [old])
    claim = r.prenota_lettura(TENANT, CASE, old, READER).prenotazione
    r.registra_inventario(TENANT, CASE, [new])
    with r.lettura_in_corso(claim), pytest.raises(FonteSuperata):
        r.registra_fatti(TENANT, CASE, old, "documenti", [fact()])
    with pytest.raises(FonteSuperata):
        r.segna_letto(TENANT, CASE, old, READER)
    assert r.letture(TENANT, CASE) == [] and r.fatti(TENANT, CASE) == []


def test_apprendimento_digest_cas_del_file_conservato(registry):
    r, _ = registry
    archive = hashlib.sha256(b"cifrato").hexdigest()
    clear = hashlib.sha256(b"chiaro").hexdigest()
    source = Oggetto(tipo="documento", oggetto_id="d1", sha256_archivio=archive)
    r.registra_inventario(TENANT, CASE, [source])
    claim = r.prenota_lettura(TENANT, CASE, source, READER).prenotazione
    with r.lettura_in_corso(claim):
        r.registra_impronta_contenuto(TENANT, CASE, "documento", "d1", sha256=clear, sha256_archivio=archive)
        current = r.oggetto(TENANT, CASE, "documento", "d1")
        assert r.lettura_corrente().impronta == current.impronta == clear
        r.segna_letto(TENANT, CASE, current, READER)
    r.registra_inventario(TENANT, CASE, [doc(content=b"sostituzione")])
    with pytest.raises(FonteSuperata):
        r.registra_impronta_contenuto(TENANT, CASE, "documento", "d1", sha256=clear, sha256_archivio=archive)
    assert r.oggetto(TENANT, CASE, "documento", "d1").sha256 != clear


def test_fatti_stessa_pec_in_due_fascicoli_e_due_studi_restano_distinti(registry):
    r, _ = registry
    source = replace(doc(), tipo="pec")
    for tenant, case in [(TENANT, "A"), (TENANT, "B"), ("altro-studio", "A")]:
        r.registra_inventario(tenant, case, [source])
        complete(r, source, tenant=tenant, case=case, reader="motore_pec")
    assert len({r.fatti(t, f)[0].id for t, f in [(TENANT, "A"), (TENANT, "B"), ("altro-studio", "A")]}) == 3
    first = r.fatti(TENANT, "A")[0]
    r.decidi_fatto(TENANT, first.id, verifica="corretta", valore="2027-02-20", fascicolo_id="A")
    assert r.fatti(TENANT, "B")[0].valore == "2027-01-20"
    with pytest.raises(ValueError, match="più fascicoli"):
        r.fatti_oggetto(TENANT, "pec", source.oggetto_id)


def test_recupero_persistente_supera_il_primo_lotto_senza_ripetere_i_guasti(registry):
    r, reopen = registry
    sources = [doc(str(i), str(i).encode()) for i in range(13)]
    r.registra_inventario(TENANT, CASE, sources)
    for item in sources:
        r.segna_letto(TENANT, CASE, item, READER, stato="non_leggibile")
    assert not r.da_leggere(TENANT, CASE, READER)
    r.accoda_evento(TENANT, CASE, forza=True)
    attempted = []
    for start in range(0, 13, 4):
        current = reopen()
        job = current.reclama_evento(TENANT, CASE, "worker-" + str(start))
        assert job
        with current.evento_in_corso(TENANT, CASE, "worker-" + str(start), job["generation"]):
            pending = current.da_leggere(TENANT, CASE, READER)
            for item in pending[:4]:
                acquired = current.prenota_lettura(TENANT, CASE, item, READER).prenotazione
                assert acquired and acquired.recupero_generazione == job["generation"]
                attempted.append(item.oggetto_id)
                with current.lettura_in_corso(acquired):
                    current.segna_letto(TENANT, CASE, item, READER,
                                       stato="letto" if item.oggetto_id == "12" else "non_leggibile")
        assert current.sospendi_evento(TENANT, CASE, "worker-" + str(start), job["generation"])
    assert sorted(attempted) == sorted(s.oggetto_id for s in sources)
    assert r.da_leggere(TENANT, CASE, READER) == []
    assert sum(l.stato == "letto" for l in r.letture(TENANT, CASE)) == 1


def test_lease_evento_scaduta_non_si_rinnova_e_non_chiude_successo(registry):
    r, _ = registry
    r.accoda_evento(TENANT, CASE)
    event = r.reclama_evento(TENANT, CASE, "vecchio")
    with r.connection() as conn:
        conn.execute("UPDATE letture_eventi SET lease_until='2000-01-01T00:00:00Z'")
    assert not r.rinnova_evento(TENANT, CASE, "vecchio", event["generation"])
    with pytest.raises(PrenotazionePersa):
        r.concludi_evento(TENANT, CASE, "vecchio", event["generation"])
    assert r.esito_evento(TENANT, CASE)["stato"] != "idle"


def test_due_thread_competono_per_un_solo_token(registry):
    from concurrent.futures import ThreadPoolExecutor
    import threading
    r, reopen = registry
    source = doc()
    r.registra_inventario(TENANT, CASE, [source])
    start = threading.Barrier(2)

    def acquire():
        worker = reopen()
        try:
            start.wait(timeout=10)
            return worker.prenota_lettura(TENANT, CASE, source, READER).stato
        finally:
            worker.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: acquire(), range(2)))
    assert results.count(StatoPrenotazione.ACQUISITA) == 1
    assert results.count(StatoPrenotazione.OCCUPATA) == 1


def test_su_richiesta_documento_modificato_non_scompare_dallo_stato(registry):
    r, _ = registry
    source, changed = doc(), doc(content=b"modificato")
    reader = "ocr"
    r.registra_inventario(TENANT, CASE, [source])
    r.segna_letto(TENANT, CASE, source, reader)
    r.registra_inventario(TENANT, CASE, [changed])
    state = r.stato_fascicolo(TENANT, CASE, lettori=(reader,))
    assert state.lettori[0].da_leggere == 1 and not state.tutto_letto


def test_scadenza_durante_pubblicazione_annulla_fatti_e_ricevuta(registry, monkeypatch):
    r, _ = registry
    source = doc()
    now = ["2026-12-09T10:00:00Z"]
    monkeypatch.setattr("pct.registro_letture.repository._adesso", lambda: now[0])
    r.registra_inventario(TENANT, CASE, [source])
    claim = r.prenota_lettura(TENANT, CASE, source, READER).prenotazione
    with pytest.raises(PrenotazionePersa):
        with r.lettura_in_corso(claim), r.pubblicazione_lettura(claim):
            r.registra_fatti(TENANT, CASE, source, "documenti", [fact()])
            r.segna_letto(TENANT, CASE, source, READER)
            now[0] = "2026-12-09T11:00:00Z"
    assert r.fatti(TENANT, CASE) == [] and r.letture(TENANT, CASE) == []


def test_revisione_storica_preservata_ma_non_consegnata_come_corrente(registry):
    r, _ = registry
    old, new = doc(), doc(content=b"modifica")
    r.registra_inventario(TENANT, CASE, [old])
    complete(r, old)
    first = r.fatti(TENANT, CASE)[0]
    r.decidi_fatto(TENANT, first.id, verifica="corretta", valore="2027-01-21")
    r.registra_inventario(TENANT, CASE, [new])
    assert r.fatti(TENANT, CASE) == []
    complete(r, new)
    assert r.fatti(TENANT, CASE)[0].sha256 == new.impronta
    history = r.fatti_oggetto(TENANT, "documento", old.oggetto_id, fascicolo_id=CASE)
    assert len(history) == 2
    assert next(f for f in history if f.id == first.id).verifica == "corretta"


def test_identita_postgres_stabile_nel_processo_ma_non_riutilizzabile_tra_processi():
    import json
    import subprocess
    import sys

    script = """
import json
from types import SimpleNamespace
from pct.registro_letture.pubblicazione import identita
dsn = 'host=localhost dbname=sintetico user=lettore password=synthetic-only-A'
def registro():
    return SimpleNamespace(backend_kind='postgres', postgres_dsn=dsn)
print(json.dumps([identita(registro())[1], identita(registro())[1]]))
"""
    first, second = [json.loads(subprocess.check_output(
        [sys.executable, "-c", script], text=True, timeout=15,
    )) for _ in range(2)]
    assert first[0] == first[1]
    assert second[0] == second[1]
    assert first[0] != second[0]
    assert "synthetic-only-A" not in repr((first, second))


def test_identita_postgres_isola_credenziali_opzioni_thread_e_contesti():
    from concurrent.futures import ThreadPoolExecutor
    from contextvars import copy_context
    from types import SimpleNamespace

    from pct.registro_letture import pubblicazione
    from pct.registro_letture.controller_modello import Prenotazione

    dsn = "host=localhost dbname=sintetico user=lettore password=synthetic-only-A"
    def registro(value):
        return SimpleNamespace(backend_kind="postgres", postgres_dsn=value)
    owner, same = registro(dsn), registro(dsn)
    others = [registro(dsn.replace("synthetic-only-A", "synthetic-only-B")),
              registro(dsn.replace("user=lettore", "user=collaboratore")),
              registro(dsn + " options='-c search_path=altro_studio'")]
    claim = Prenotazione(TENANT, CASE, "documento", "d1", "a" * 64, READER, "token")
    with pubblicazione.evento_in_corso(owner, TENANT, CASE, "worker", 1) as event:
        with pubblicazione.lettura_in_corso(owner, claim):
            assert pubblicazione.evento_corrente(same) == event
            assert pubblicazione.fonte_corrente(same) == claim
            for other in others:
                assert pubblicazione.evento_corrente(other) is None
                assert pubblicazione.fonte_corrente(other) is None
            copied = copy_context()
            def other_thread():
                return (pubblicazione.evento_corrente(same), pubblicazione.fonte_corrente(same))
            with ThreadPoolExecutor(max_workers=1) as pool:
                assert pool.submit(copied.run, other_thread).result(timeout=10) == (None, None)
    assert pubblicazione.evento_corrente(owner) is None
    assert pubblicazione.fonte_corrente(owner) is None
