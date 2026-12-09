"""Pubblicazione breve sul proprietario SQLite delle acquisizioni forensi."""
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
import os

from pct.registro_letture.controller_modello import FonteSuperata

_ACTIVE = ContextVar("legal_document_publication", default=None)


class BorrowedConnection:
    def __init__(self, conn):
        self.conn = conn

    def __getattr__(self, name):
        if name in {"commit", "close"}:
            return lambda: None
        if name == "rollback":
            raise RuntimeError("Rollback riservato alla pubblicazione forense")
        return getattr(self.conn, name)


def active_connection(repository):
    current = _ACTIVE.get()
    if current and current[0] == str(repository.db_path.resolve()):
        return BorrowedConnection(current[1])
    return None


def validate(repository, conn, document):
    row = conn.execute("SELECT sha256,stored_uri,security_status FROM documents WHERE tenant_id=? AND id=?",
                       (document["tenant_id"], document["id"])).fetchone()
    if (row is None or row["sha256"] != document["sha256"]
            or row["stored_uri"] != document["stored_uri"]
            or row["security_status"] != document["security_status"]):
        raise FonteSuperata("Acquisizione forense sostituita: esito non pubblicato")


@contextmanager
def publication(repository, document, *, verify):
    """Nessun originale o motore dentro il lock; i commit interni sono differiti."""
    if active_connection(repository) is not None:
        raise RuntimeError("Pubblicazione forense già attiva")
    with repository.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        validate(repository, conn, document)
        token = _ACTIVE.set((str(repository.db_path.resolve()), conn))
        try:
            verify()
            yield conn
            validate(repository, conn, document)
            verify()
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            _ACTIVE.reset(token)


def publish_evidence(repository, document, computed, staging_root):
    evidence = computed.get("evidence")
    if not evidence:
        return
    from legal_ocr import LegalOcrEvidenceStore
    source = LegalOcrEvidenceStore(Path(staging_root) / "legal_ocr", document["tenant_id"])
    target = LegalOcrEvidenceStore(repository.storage_root / "legal_ocr", document["tenant_id"])
    run_id = str(evidence["run_id"])
    origin, destination = source.run_dir(run_id), target.run_dir(run_id)
    if destination.exists():
        raise FileExistsError("Evidenza forense già pubblicata")
    destination.parent.mkdir(parents=True, exist_ok=True)
    # Staging e archivio appartengono allo stesso filesystem: spostamento
    # atomico, senza copiare nuovamente gli originali durante la pubblicazione.
    os.rename(origin, destination)
    persisted = dict(evidence)
    persisted["input_sha256"] = document["sha256"]
    persisted.pop("evidence_path", None)
    target.write_evidence(persisted)
