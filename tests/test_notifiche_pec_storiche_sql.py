"""Registro PEC storico sul collegamento nativo SQLite/PostgreSQL, con prove sintetiche."""

import hashlib
import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from pct.registro_notifiche_storiche import (
    assicura_schema, concludi_transazione, pubblicazione_esiti, registra_esiti,
    registra_spedizioni, revisione_esiti, spedizioni_salvate,
)
from tests.pec_ricevute_ca_di_prova import STUDIO
from tests.test_notifiche_pec_storiche_registro import A, B, _prova, _sha
from tests.test_notifiche_pec_storiche_registro import spedizione as spedizione
from tests.test_notifiche_pec_storiche_incrementali import scenario as scenario


@pytest.fixture(params=["sqlite", "postgres"])
def core(tmp_path, request):
    if request.param == "sqlite":
        conn = sqlite3.connect(tmp_path / "studio.db")
        conn.row_factory = sqlite3.Row
        try:
            yield SimpleNamespace(conn=conn, postgres=False, path=tmp_path / "studio.db")
        finally:
            conn.close()
        return
    dsn = os.environ.get("IUSENTRA_TEST_PG_DSN", "")
    if not dsn:
        pytest.skip("IUSENTRA_TEST_PG_DSN necessario per PostgreSQL reale")
    import psycopg2
    from psycopg2.extensions import make_dsn
    from pct.storage_postgres import PostgresStudioDB

    schema = "notifiche_test_" + uuid.uuid4().hex
    admin = psycopg2.connect(dsn)
    admin.autocommit = True
    with admin.cursor() as cursor:
        cursor.execute('CREATE SCHEMA "' + schema + '"')
    backend = PostgresStudioDB(make_dsn(dsn, options="-c search_path=" + schema), initialize_schema=False)
    try:
        yield SimpleNamespace(conn=backend.conn, postgres=True, backend=backend)
    finally:
        backend.chiudi()
        with admin.cursor() as cursor:
            cursor.execute('DROP SCHEMA "' + schema + '" CASCADE')
        admin.close()


def test_scrittura_nativa_lettura_solo_select_e_revisione_esatta(core, spedizione):
    conn = core.conn
    esiti = _prova(spedizione)
    fonti = {**spedizione.documenti, "INV": _sha(spedizione.invio),
             **{k: _sha(v) for k, v in spedizione.ricevute.items()}}
    assert registra_spedizioni(conn, tenant="studio", fascicolo_id="F1", casella=STUDIO, spedizioni=esiti)["creati"] == 1
    registra_esiti(conn, tenant="studio", fascicolo_id="F1", versione="versione-iniziale",
                   ricevute=[], spedizioni=esiti, fonti=fonti, casella=STUDIO)
    concludi_transazione(conn)
    assert registra_spedizioni(conn, tenant="studio", fascicolo_id="F1", casella=STUDIO,
                               spedizioni=_prova(spedizione))["invariati"] == 1
    destinatari = {r[0]: r[1] for r in conn.execute(
        "SELECT recipient_address,recipient_tax_code FROM notification_recipients").fetchall()}
    assert destinatari == {A: "92006980806", B: "80185250588"}
    scritto = conn.execute("SELECT dettagli_json,verificato_il FROM notification_historic_checks "
                           "WHERE tenant_id='studio' AND fascicolo_id='F1' AND ambito='spedizione'").fetchone()

    class SolaLettura:
        def execute(self, sql, args=()):
            assert sql.lstrip().upper().startswith("SELECT")
            return conn.execute(sql, args)

    [dto] = spedizioni_salvate(SolaLettura(), tenant="studio", fascicolo_id="F1", impronte_correnti=fonti, casella=STUDIO)
    assert dto["corrente"] and dto["provata"] and len(dto["consegne"]) == 2
    assert (dto["tenant"], dto["fascicolo_id"], dto["riferimento"]) == ("studio", "F1", esiti[0].msgid)
    assert dto["revisione_sql"] == hashlib.sha256(scritto[0].encode("utf-8")).hexdigest()
    registra_esiti(conn, tenant="studio", fascicolo_id="F1", versione="versione-successiva",
                   ricevute=[], spedizioni=esiti, fonti=fonti, casella=STUDIO)
    assert tuple(conn.execute("SELECT dettagli_json,verificato_il FROM notification_historic_checks "
                              "WHERE ambito='spedizione'").fetchone()[i] for i in (0, 1)) == tuple(scritto[i] for i in (0, 1))
    assert spedizioni_salvate(conn, tenant="altro", fascicolo_id="F1", impronte_correnti=fonti, casella=STUDIO) == []
    [stale] = spedizioni_salvate(conn, tenant="studio", fascicolo_id="F1", impronte_correnti={**fonti, "nuovo": "a" * 64}, casella=STUDIO)
    assert not stale["corrente"] and stale["motivi_non_corrente"] == ["fonti_cambiate"]


def test_cas_nativo_rifiuta_produttore_superato(core):
    conn = core.conn
    assicura_schema(conn)
    assert revisione_esiti(conn, tenant="studio", fascicolo_id="F1") is None
    with pubblicazione_esiti(conn, tenant="studio", fascicolo_id="F1", revisione_attesa=None) as prima:
        pass
    concludi_transazione(conn)
    with pubblicazione_esiti(conn, tenant="studio", fascicolo_id="F1", revisione_attesa=prima) as seconda:
        pass
    with pytest.raises(RuntimeError, match="altro lettore"):
        with pubblicazione_esiti(conn, tenant="studio", fascicolo_id="F1", revisione_attesa=prima):
            pytest.fail("CAS superato autorizzato")
    assert revisione_esiti(conn, tenant="studio", fascicolo_id="F1") == seconda


def test_runtime_sul_core_nativo_ripete_senza_riaprire_originali(core, scenario):
    s = scenario
    precedente = s.conn
    try:
        s.conn = core.conn
        assert s.esamina()["provate"] == 1
        aperture, verifiche, relate = s.aperture.copy(), s.verifiche.copy(), s.relate.copy()
        assert s.esamina() == {"esaminato": False, "invariato": True}
        assert (s.aperture, s.verifiche, s.relate) == (aperture, verifiche, relate)
        [dto] = spedizioni_salvate(core.conn, tenant=s.tenant, fascicolo_id=s.fid,
                                   impronte_correnti={k: _sha(v) for k, v in s.contenuti.items()}, casella=STUDIO)
        assert dto["corrente"] and dto["provata"]
    finally:
        s.conn = precedente


def test_facade_nativa_single_studio_senza_bootstrap_o_originali(tmp_path, spedizione, monkeypatch):
    from flask import Flask
    from pct.registro_letture import Oggetto, RegistroLetture
    from web.services import storage_runtime, notifiche_pec_storiche_runtime
    from web.services.notifiche_pec_storiche_fonti import spedizioni_fascicolo_salvate

    app = Flask(__name__)
    app.config.update(SQLITE_MODE=True, STORAGE_MODE_DEFAULT="SQLITE", MULTI_TENANT=False,
                      FASCICOLI_DB=str(tmp_path / "fascicoli" / "fascicoli.json"),
                      EMAIL_CASELLA_DB=str(tmp_path / "casella.json"),
                      REGISTRO_LETTURE_DB=str(tmp_path / "letture.db"))
    app.extensions["core_runtime"] = {"get_config_studio": lambda: SimpleNamespace(
        config=SimpleNamespace(pec=SimpleNamespace(indirizzo=STUDIO)))}
    (tmp_path / "casella.json").write_text("[]", encoding="utf-8")
    registro = RegistroLetture(tmp_path / "letture.db")
    fonti = {**spedizione.documenti, "INV": _sha(spedizione.invio),
             **{k: _sha(v) for k, v in spedizione.ricevute.items()}}
    registro.registra_inventario("single-studio", "F1", [Oggetto("documento", k, sha256=v) for k, v in fonti.items()])
    fascicolo = SimpleNamespace(id="F1", documenti=[SimpleNamespace(id=k, hash_sha256=v) for k, v in fonti.items()])
    with sqlite3.connect(tmp_path / "studio.db") as conn:
        registra_esiti(conn, tenant="default", fascicolo_id="F1", versione="sintetica",
                       ricevute=[], spedizioni=_prova(spedizione), fonti=fonti, casella=STUDIO)

    def vietato(*_args, **_kwargs):
        raise AssertionError("consultazione ha inizializzato archivi o letto originali")

    monkeypatch.setattr(storage_runtime, "get_request_studio_db", vietato)
    monkeypatch.setattr(notifiche_pec_storiche_runtime.IndiceCasella, "raw", vietato)
    with app.test_request_context("/fascicoli/F1"):
        [dto] = spedizioni_fascicolo_salvate(fascicolo)
        assert dto["tenant"] == "default" and dto["corrente"] and dto["provata"]
        aggiunta = SimpleNamespace(id="F1", documenti=[*fascicolo.documenti, SimpleNamespace(id="non-censito")])
        assert not spedizioni_fascicolo_salvate(aggiunta)[0]["corrente"]
        cambiato = SimpleNamespace(id="F1", documenti=[
            SimpleNamespace(id=d.id, hash_sha256="f" * 64 if d.id == "SEN" else d.hash_sha256)
            for d in fascicolo.documenti])
        assert not spedizioni_fascicolo_salvate(cambiato)[0]["corrente"]
        (tmp_path / "casella.json").write_text("{indice corrotto", encoding="utf-8")
        with pytest.raises(json.JSONDecodeError):
            spedizioni_fascicolo_salvate(fascicolo)
    registro.close()


def test_schema_assente_e_guasto_sql_non_diventano_elenco_vuoto(core, monkeypatch):
    from flask import Flask
    from web.services import notifiche_pec_storiche_fonti as fonti

    @contextmanager
    def connessione():
        yield core.conn, core.postgres

    monkeypatch.setattr(fonti, "connessione_prove_storiche", connessione)
    app = Flask(__name__)
    with app.test_request_context("/fascicoli/sintetico"):
        with pytest.raises(fonti.RegistroNotificheStoricheNonPreparato):
            fonti.spedizioni_fascicolo_salvate(SimpleNamespace(id="sintetico", documenti=[]))

    class Guasta:
        def execute(self, *_args):
            raise RuntimeError("backend SQL non disponibile")

    @contextmanager
    def guasta():
        yield Guasta(), core.postgres

    monkeypatch.setattr(fonti, "connessione_prove_storiche", guasta)
    with app.test_request_context("/fascicoli/sintetico"):
        with pytest.raises(RuntimeError, match="backend SQL non disponibile"):
            fonti.spedizioni_fascicolo_salvate(SimpleNamespace(id="sintetico", documenti=[]))
