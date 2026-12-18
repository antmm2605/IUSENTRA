"""La cache degli obblighi segue la revisione esatta della prova del solo fascicolo."""
from contextlib import contextmanager
import json
from types import SimpleNamespace

from flask import Flask

from pct.registro_notifiche_storiche import assicura_schema, concludi_transazione
from tests.test_notifiche_pec_storiche_sql import core  # noqa: F401
from web.services import obblighi_notifica_fonti as sources


def _save(conn, tenant, fid, key, details):
    conn.execute(
        "INSERT INTO notification_historic_checks "
        "(tenant_id,fascicolo_id,ambito,riferimento,impronta,esito,codice,motivo,dettagli_json,versione,verificato_il)"
        "VALUES (?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(tenant_id,fascicolo_id,ambito,riferimento) "
        "DO UPDATE SET dettagli_json=excluded.dettagli_json",
        (tenant,fid,"spedizione",key,"same-sha","provata","","",json.dumps(details),"1","2026-12-08"))
    concludi_transazione(conn)


def test_correzione_stessa_riga_invalida_solo_la_pratica_e_lo_studio(core):
    assicura_schema(core.conn)
    for tenant, fid in (("studio","F1"),("studio","F2"),("altro-studio","F1")):
        _save(core.conn,tenant,fid,"same-message",{"provata":True,"destinatari":["a@pec.test"]})
    before = sources._hash(sources._prove(core.conn,"F1","studio"))
    other_case = sources._hash(sources._prove(core.conn,"F2","studio"))
    other_tenant = sources._hash(sources._prove(core.conn,"F1","altro-studio"))
    _save(core.conn,"studio","F1","same-message",{"provata":False,"destinatari":["a@pec.test"]})
    assert sources._hash(sources._prove(core.conn,"F1","studio")) != before
    assert sources._hash(sources._prove(core.conn,"F2","studio")) == other_case
    assert sources._hash(sources._prove(core.conn,"F1","altro-studio")) == other_tenant
    assert core.conn.execute("SELECT COUNT(*) FROM notification_historic_checks").fetchone()[0] == 3


def test_riferimento_consultivo_include_revoca_prova_anche_con_contatori_invariati(core, monkeypatch):
    assicura_schema(core.conn)
    _save(core.conn,"studio","F1","same-message",{"provata":True})
    @contextmanager
    def owner():
        yield core.conn, core.postgres
    @contextmanager
    def registry_connection(_):
        yield core.conn
    monkeypatch.setattr(sources,"connessione_prove_storiche",owner)
    monkeypatch.setattr(sources,"connessione_registro",registry_connection)
    monkeypatch.setattr(sources,"registro_corrente",lambda **kw: SimpleNamespace(backend_kind="postgres" if core.postgres else "sqlite"))
    monkeypatch.setattr(sources,"_revisioni",lambda *args,**kwargs: ("prepared",7))
    monkeypatch.setattr(sources,"_tenant_prove",lambda:"studio")
    with Flask(__name__).test_request_context():
        first=sources.riferimento_corrente("F1")
        assert first and sources.riferimento_corrente("F1")==first
        _save(core.conn,"studio","F1","same-message",{"provata":False})
        assert sources.riferimento_corrente("F1")!=first


def test_contatori_solo_select_stesso_contratto_sqlite_postgres(core):
    conn=core.conn
    conn.execute("CREATE TABLE pannelli_revisioni_schema (singleton INTEGER PRIMARY KEY,firma_fonti TEXT)")
    conn.execute("CREATE TABLE pannelli_revisioni (fascicolo_id TEXT PRIMARY KEY,revisione INTEGER)")
    conn.execute("INSERT INTO pannelli_revisioni_schema VALUES (1,'signature')")
    conn.execute("INSERT INTO pannelli_revisioni VALUES ('F1',4)")
    concludi_transazione(conn)
    class Reader:
        def execute(self,sql,args=()):
            assert sql.lstrip().upper().startswith("SELECT")
            return conn.execute(sql,args)
    assert sources._revisioni(Reader(),"F1",postgres=core.postgres)==("signature",4)
    assert sources._revisioni(Reader(),"other",postgres=core.postgres)==("signature",0)
