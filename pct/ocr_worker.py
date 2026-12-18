"""Worker dedicato alla pipeline OCR con pool di worker thread."""

from __future__ import annotations

import logging
import os
import signal
import threading
from pathlib import Path
from time import sleep
from typing import Any

from pct.ocr_reading import extract_complete as ocr_estrai_testo
from pct.ocr_jobs import OCRJobStore, default_ocr_queue_db
from web.services.document_crypto import decrypt_doc


logger = logging.getLogger("pct.ocr_worker")


def _queue_db_path(explicit: str = "") -> str:
    explicit = str(explicit or os.getenv("PCT_OCR_QUEUE_DB", "")).strip()
    if explicit:
        return explicit
    search_index = str(os.getenv("PCT_SEARCH_INDEX", "./search/index.db")).strip()
    return default_ocr_queue_db(search_index)


def _alimenta_archivio(job, testo: str) -> None:
    """A testo pronto il motore documenti legge il documento e alimenta l'archivio: nessuna rilettura a valle."""
    if not testo:
        return
    try:
        from web.services.archivio_letture_runtime import registra_lettura_ocr_nell_archivio

        registra_lettura_ocr_nell_archivio(job, testo)
    except Exception as exc:
        logger.warning("Consegna archivio non confermata per il job OCR %s: %s", getattr(job, "id", ""), exc)
        raise


def _process_job(store: OCRJobStore, worker_id: str, stop_event: threading.Event) -> None:
    from pct.semaforo_motori import PRIORITA_URGENTE, SemaforoOccupato, motore_pesante

    while not stop_event.is_set():
        if store.pending_count() == 0:
            sleep(1.0)
            continue
        # Un solo motore pesante alla volta sul server: l'OCR di un documento appena caricato ha priorità alta.
        try:
            with motore_pesante("OCR dei documenti", priorita=PRIORITA_URGENTE, attesa_massima=30):
                _lavora_un_job(store, worker_id)
        except SemaforoOccupato:
            stop_event.wait(1.0)


def _lavora_un_job(store: OCRJobStore, worker_id: str, *, app=None) -> None:
    from pct.ocr_job_lease import fail_owned
    from pct.ocr_reading import process
    from web.services.ocr_job_context import job_context

    job = store.claim_next(worker_id=worker_id)
    if job is None:
        return
    try:
        with job_context(job, app=app) as source:
            process(store, job, source, extract=ocr_estrai_testo, decrypt=decrypt_doc)
    except Exception as exc:
        # La coda registra l'errore soltanto se il tentativo è ancora suo.
        # Nessuna ricevuta negativa o cache viene pubblicata dopo un token perso.
        logger.warning("OCR non concluso per job %s: %s", job.id, type(exc).__name__)
        fail_owned(store, job, str(exc))


def serve_ocr_worker(*, stop_event: threading.Event | None = None, queue_db_path: str | None = None) -> int:
    queue_db_path = _queue_db_path(queue_db_path or "")
    workers = max(1, int(os.getenv("PCT_OCR_WORKERS", "2") or "2"))
    shutdown_event = stop_event or threading.Event()
    store = OCRJobStore(queue_db_path)

    def _handle_signal(signum: int, _frame: Any) -> None:
        logger.info("OCR worker: ricevuto segnale %s, arresto in corso.", signum)
        shutdown_event.set()

    if threading.current_thread() is threading.main_thread():
        for signal_name in ("SIGTERM", "SIGINT"):
            signum = getattr(signal, signal_name, None)
            if signum is not None:
                signal.signal(signum, _handle_signal)

    threads = [
        threading.Thread(
            target=_process_job,
            name=f"ocr-worker-{index + 1}",
            args=(store, f"ocr-worker-{index + 1}", shutdown_event),
            daemon=True,
        )
        for index in range(workers)
    ]
    for thread in threads:
        thread.start()

    logger.info("OCR worker pool avviato: %s thread, queue=%s", workers, queue_db_path)
    try:
        while not shutdown_event.wait(60):
            continue
    finally:
        shutdown_event.set()
        for thread in threads:
            thread.join(timeout=2)
    return 0


def main() -> int:
    return serve_ocr_worker()


if __name__ == "__main__":
    raise SystemExit(main())
