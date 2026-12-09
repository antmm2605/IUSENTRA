"""Fence della coda OCR: il tentativo reclamato è un token persistente."""
from contextlib import contextmanager
from datetime import datetime, timedelta

from pct.registro_letture.controller_modello import PrenotazionePersa


@contextmanager
def owned(store, job):
    conn = store.conn
    with conn:
        if not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT status,worker_id,attempts,updated_at FROM ocr_jobs WHERE id=?",
                           (job.id,)).fetchone()
        cutoff = (datetime.now() - timedelta(seconds=600)).isoformat()
        if (not row or row["status"] != "processing"
                or row["worker_id"] != job.worker_id or int(row["attempts"]) != job.attempts
                or row["updated_at"] < cutoff):
            raise PrenotazionePersa("ocr_tentativo_non_corrente")
        yield conn


def finish(conn, job, status, error=""):
    conn.execute("UPDATE ocr_jobs SET status=?,last_error=?,updated_at=? "
                 "WHERE id=? AND status='processing' AND worker_id=? AND attempts=?",
                 (status, str(error or "")[:1000], datetime.now().isoformat(),
                  job.id, job.worker_id, job.attempts))


def defer(store, job):
    with owned(store, job) as conn:
        conn.execute("UPDATE ocr_jobs SET status='pending',worker_id='',updated_at=? WHERE id=?",
                     ((datetime.now() + timedelta(seconds=60)).isoformat(), job.id))


def fail_owned(store, job, error):
    try:
        with owned(store, job) as conn:
            finish(conn, job, "failed", error)
    except PrenotazionePersa:
        pass  # Un altro tentativo possiede ormai la riga: il vecchio non la modifica.
