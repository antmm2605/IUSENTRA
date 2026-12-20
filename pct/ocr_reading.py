"""OCR per fonte corrente: riuso, prenotazione e pubblicazione controllata."""
import hashlib
from pathlib import Path
import sqlite3

from pct.document_intelligence.publication import extraction_complete
from pct.ocr_job_lease import defer, finish, owned
from pct.registro_letture.controller_modello import FonteSuperata, PrenotazionePersa, StatoPrenotazione
from pct.search_index import IndiceRicerca


def extract_complete(content, name):
    from pct.document_intelligence.extraction import extract_text_from_document
    result = extract_text_from_document(content, name, Path(name).suffix.lstrip("."))
    if not result.ok:
        raise ValueError("ocr_estrazione_fallita")
    if result.text and not extraction_complete(result):
        raise ValueError("ocr_estrazione_parziale")
    return str(result.text or "").strip()


def _cached(path, keys):
    path = Path(path)
    if not path.is_file():
        return None
    conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ocr_cache'").fetchone():
            return None
        for key in dict.fromkeys(keys):
            if not key:
                continue
            row = conn.execute("SELECT testo FROM ocr_cache WHERE hash_sha256=?", (key,)).fetchone()
            if row is not None:
                if not isinstance(row[0], str):
                    raise ValueError("ocr_cache_non_valida")
                return row[0]
        return None
    finally:
        conn.close()


def _stamp(path):
    stat = path.stat()
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def _receipt(registry, job, text, state, *, error="", guasto=None):
    from pct.registro_letture.verifica_date import date_nel_testo
    source = registry.oggetto(job.tenant_id, job.id_fasc, "documento", job.id_doc)
    outcome = {"caratteri": len(text), "causa": error}
    if guasto is not None:
        outcome.update(guasto.esito())
    if state == "letto":
        outcome["date"] = date_nel_testo(text)[:40]
    registry.segna_letto(job.tenant_id, job.id_fasc, source, "ocr", stato=state, esito=outcome)
    if state == "letto":
        registry.accoda_testo_ocr(job.tenant_id, job.id_fasc, source)


def process(store, job, source, *, extract, decrypt):
    registry, obj = source.registry, source.object
    acquired = registry.prenota_lettura(job.tenant_id, job.id_fasc, obj, "ocr")
    if acquired.stato == StatoPrenotazione.GIA_LETTO:
        with owned(store, job) as conn:
            source.validate()
            finish(conn, job, "completed")
        return
    if acquired.stato == StatoPrenotazione.OCCUPATA:
        defer(store, job)
        return
    if acquired.stato != StatoPrenotazione.ACQUISITA:
        with owned(store, job) as conn:
            finish(conn, job, "failed", "ocr_recupero_mirato_necessario")
        return

    with registry.lettura_in_corso(acquired.prenotazione):
        try:
            with owned(store, job), registry.pubblicazione_lettura(registry.lettura_corrente()):
                source.validate()
            text = _cached(job.index_path, (job.hash_sha256, obj.sha256, obj.sha256_archivio))
            if not text and acquired.prenotazione.recupero_generazione:
                text = None
            stamp = None
            if text is None:
                stamp = _stamp(source.path)
                raw = source.path.read_bytes()
                if _stamp(source.path) != stamp:
                    raise FonteSuperata("ocr_file_cambiato_durante_lettura")
                raw_digest = hashlib.sha256(raw).hexdigest()
                expected = obj.sha256_archivio or obj.sha256
                if raw_digest != expected:
                    # L'inventario è corrente (source.validate): sono i byte sul disco a non corrispondere più.
                    # Errore del solo documento con il suo motivo, non fonte superata (art. 20 CAD).
                    from pct.document_intelligence.reading_controller import OriginaleAlterato
                    raise OriginaleAlterato()
                content = decrypt(raw)
                digest = hashlib.sha256(content).hexdigest()
                if obj.sha256 and digest != obj.sha256:
                    raise FonteSuperata("ocr_contenuto_non_corrente")
                with owned(store, job), registry.pubblicazione_lettura(registry.lettura_corrente()):
                    with source.publication():
                        if obj.sha256_archivio:
                            registry.registra_impronta_contenuto(
                                job.tenant_id, job.id_fasc, "documento", job.id_doc, sha256=digest,
                                sha256_archivio=obj.sha256_archivio, dimensione=len(content))
                text = extract(content, source.name)
                if not isinstance(text, str):
                    raise ValueError("ocr_esito_non_valido")
            text = text.strip()
            # La coda resta posseduta fino al commit del registro; una ripresa
            # ritrova la stessa cache per SHA e non riapre l'originale.
            with owned(store, job) as queue, registry.pubblicazione_lettura(registry.lettura_corrente()):
                with source.publication(mark=bool(text)):
                    if stamp is not None and _stamp(source.path) != stamp:
                        raise FonteSuperata("ocr_file_cambiato_prima_della_pubblicazione")
                    index = IndiceRicerca(index_path=job.index_path)
                    try:
                        if text:
                            index.set_ocr_cache(job.hash_sha256, text)
                            index.indicizza_documento(job.id_fasc, job.id_doc, source.name, text, job.tipo_doc)
                        _receipt(registry, job, text, "letto" if text else "non_leggibile")
                    finally:
                        index._conn.close()
                finish(queue, job, "completed" if text else "failed", "" if text else "ocr_testo_assente")
        except PrenotazionePersa:
            registry.rilascia_lettura(registry.lettura_corrente())
            raise
        except Exception as exc:
            from pct.document_intelligence.guasti import registra_nel_log

            guasto = registra_nel_log(exc, fascicolo=job.id_fasc, documento=job.id_doc, lettore="ocr")
            if guasto.sistema:
                registry.rilascia_lettura(registry.lettura_corrente(), incolpevole=not isinstance(exc, MemoryError))
                raise
            try:
                with owned(store, job) as queue, registry.pubblicazione_lettura(registry.lettura_corrente()):
                    source.validate()
                    _receipt(registry, job, "", "errore", error=type(exc).__name__, guasto=guasto)
                    finish(queue, job, "failed", guasto.codice)
            except PrenotazionePersa:
                # La ricevuta negativa non è pubblicabile (fonte o coda non più nostre): niente token appeso.
                registry.rilascia_lettura(registry.lettura_corrente())
                raise
