"""GitHub-hosted Linux role fixture; never takes production inputs."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import struct
import tempfile

from prepare_normattiva_generation import prepare


def fixture():
    if os.getuid() != 0:
        raise RuntimeError("root fixture required")
    with tempfile.TemporaryDirectory(prefix="lex-stage-fixture-") as dirname:
        root=Path(dirname); root.chmod(0o711)
        source=root/"normattiva.sqlite"; v=root/"vettori_normattiva"; v.mkdir()
        staging=root/"private"; staging.mkdir(mode=0o700)
        prior=root/"untouched"; prior.write_text("unchanged")
        with closing(sqlite3.connect(source)) as writer:
            writer.execute("PRAGMA journal_mode=WAL")
            writer.execute("PRAGMA wal_autocheckpoint=0")
            for table in ("normative_documents","normative_articles","normative_chunks","normative_fts_info"):
                writer.execute(f"CREATE TABLE {table}(id INTEGER PRIMARY KEY,stamp INTEGER NOT NULL)")
                writer.execute(f"INSERT INTO {table} VALUES(?,?)",(1,132))
            writer.commit()
            if Path(str(source)+"-wal").stat().st_size<=0:
                raise RuntimeError("fixture requires committed WAL content")
            (v/"meta.json").write_text(json.dumps({
                "formato":"iusentra-vettori-int8-v1","righe":1,"dimensioni":3,"modello":"demo","modello_versione":"demo-sha"}))
            for name,data in {"vettori.i8":b"xyz","scale.f32":b"aaaa",
                              "ids.i64":struct.pack("<q",1),"impronte.u64":struct.pack("<Q",132)}.items():
                (v/name).write_bytes(data)
            def verify(conn,pairs):
                return set(pairs) & set(conn.execute("SELECT id,stamp FROM normative_chunks"))
            stage=prepare(source,v,staging,verify=verify,disk_reserve=0)
        if prior.read_text()!="unchanged" or (root/"current").exists():
            raise RuntimeError("unexpected serving state change")
        staged_db=stage/"normattiva.sqlite"
        child=os.fork()
        if child==0:
            try:
                os.setgroups([]); os.setgid(101); os.setuid(100)
                if os.access(staged_db,os.R_OK|os.W_OK): os._exit(10)
                try:
                    staged_db.open("rb")
                except PermissionError:
                    os._exit(0)
            except Exception:
                os._exit(11)
            os._exit(12)
        _,result=os.waitpid(child,0)
        if result!=0:
            raise RuntimeError("unactivated stage was exposed to app identity")
        if sqlite3.connect(staged_db.as_uri()+"?mode=ro",uri=True).execute("PRAGMA journal_mode").fetchone()[0]!="delete":
            raise RuntimeError("not a standalone staging copy")
        print("LEX_STAGE_UID100_CANNOT_READ_UNPUBLISHED_ROOT",flush=True)


if __name__=="__main__":
    fixture()
