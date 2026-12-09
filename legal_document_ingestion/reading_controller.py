"""Controller del ramo forense: una fonte, due lettori, stesso registro nativo."""
import hashlib
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from pct.document_intelligence.publication import system_failure
from pct.registro_letture import Oggetto
from pct.registro_letture.controller_modello import (
    FonteSuperata, LettureIncomplete, PrenotazionePersa, StatoPrenotazione,
)
from pct.registro_letture.pubblicazione import verifica_prenotazione

from . import reading_results as results
from .ocr_compute import complete, compute
from .reading_publication import publication, publish_evidence, validate
from .repository import safe_join, safe_tenant


def scope(service, tenant, document):
    registry = service.reading_registry
    if registry is None:
        raise RuntimeError("Registro nativo delle letture non configurato per l'acquisizione")
    if service.source_tenant_id and tenant != service.source_tenant_id:
        raise FonteSuperata("Studio dell'acquisizione discordante")
    digest = str(document.get("sha256") or "").lower()
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise FonteSuperata("Impronta dell'acquisizione assente o non valida")
    reading_tenant = service.reading_tenant_id or tenant
    fid = "acquisizione-forense:" + str(document["id"])
    obj = Oggetto("documento", str(document["id"]), nome=str(document["original_filename"]),
                  sha256=digest, dimensione=int(document.get("file_size") or 0),
                  origine="legal_document_ingestion")
    registry.registra_inventario(reading_tenant, fid, [obj], tipi=())
    return registry, reading_tenant, fid, obj


def _receipt(registry, tenant, fid, obj, reader, run, *, result_id=""):
    state = "letto" if complete(run) else "errore" if run.get("errors") else "non_leggibile"
    registry.segna_letto(tenant, fid, obj, reader, stato=state,
                         esito={"risultato": result_id, "sha256": obj.sha256,
                                "causa": "" if state == "letto" else "estrazione_forense_incompleta"})
    return state


def _path(repository, document):
    path = safe_join(repository.storage_root, str(document["stored_uri"]))
    owner = safe_join(repository.storage_root, Path("files") / safe_tenant(document["tenant_id"]))
    if not path.is_relative_to(owner):
        raise FonteSuperata("Originale forense fuori dallo studio proprietario")
    return path


def _stamp(path):
    s = path.stat()
    return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns


def run_ocr(service, tenant, document_id, *, actor, retry=False):
    document = service._require_document(tenant, document_id)
    registry, reading_tenant, fid, obj = scope(service, tenant, document)
    current = results.overlay(service.repository, document)
    if retry:
        from pct.registro_letture.recuperi import richiedi_fonte
        richiedi_fonte(registry, reading_tenant, fid, obj, "ocr_forense")
    acquired = registry.prenota_lettura(reading_tenant, fid, obj, "ocr_forense")
    if acquired.stato == StatoPrenotazione.GIA_LETTO:
        if not complete(current.get("ocr_run") or {}):
            raise LettureIncomplete("Esito forense già letto ma risultato persistito non disponibile")
        return current
    if acquired.stato == StatoPrenotazione.OCCUPATA:
        raise LettureIncomplete("Acquisizione forense già in lettura")
    if acquired.stato != StatoPrenotazione.ACQUISITA:
        return current if current.get("ocr_run") else {
            "document_id": document_id, "ocr_run": {"errors": ["Recupero mirato della lettura necessario"]},
            "tokens": []}
    claim = acquired.prenotazione
    with registry.lettura_in_corso(claim):
        try:
            if current.get("ocr_run") and (complete(current["ocr_run"]) or not claim.recupero_generazione):
                with registry.pubblicazione_lettura(claim) as conn:
                    with publication(service.repository, document,
                                     verify=lambda: verifica_prenotazione(registry, conn, claim)):
                        pass
                    _receipt(registry, reading_tenant, fid, obj, "ocr_forense",
                             current["ocr_run"], result_id=current["ocr_run"]["id"])
                return current
            with registry.pubblicazione_lettura(claim) as conn:
                with service.repository.connect() as owner:
                    validate(service.repository, owner, document)
            path = _path(service.repository, document)
            before = _stamp(path)
            data = service.repository.read_file(str(document["stored_uri"]))
            if _stamp(path) != before or hashlib.sha256(data).hexdigest() != obj.sha256:
                raise FonteSuperata("Originale forense modificato o impronta discordante")
            with TemporaryDirectory(prefix="pending-ocr-", dir=service.repository.storage_root) as staging:
                calculated = compute(service, document, data, staging)
                with registry.pubblicazione_lettura(claim) as conn:
                    with publication(service.repository, document,
                                     verify=lambda: verifica_prenotazione(registry, conn, claim)):
                        if _stamp(path) != before:
                            raise FonteSuperata("Originale forense modificato durante la lettura")
                        publish_evidence(service.repository, document, calculated, staging)
                        overlay = results.persist(service.repository, document, calculated, actor=actor)
                        run = overlay["ocr_run"]
                        if not complete(run) or (calculated.get("evidence") or {}).get("qc", {}).get("hil_required"):
                            service.repository.create_review_task(
                                tenant, document_id, task_type="ocr",
                                reason="Lettura forense da verificare: il testo non è certificato completo.",
                                fields={"errors": run.get("errors") or [], "warnings": run.get("warnings") or []},
                                actor=actor)
                        if not complete(run):
                            service.repository.update_document_status(
                                tenant, document_id, status="needs_review", processing_status="ocr_incomplete")
                    _receipt(registry, reading_tenant, fid, obj, "ocr_forense", run, result_id=run["id"])
                return overlay
        except PrenotazionePersa:
            registry.rilascia_lettura(claim)
            raise
        except Exception as exc:
            if system_failure(exc):
                registry.rilascia_lettura(claim)
                raise
            with registry.pubblicazione_lettura(claim):
                with service.repository.connect() as owner:
                    validate(service.repository, owner, document)
                _receipt(registry, reading_tenant, fid, obj, "ocr_forense",
                         {"errors": [type(exc).__name__]})
            raise


def process_document(service, tenant, document_id, *, actor):
    document = service._require_document(tenant, document_id)
    ocr = (run_ocr(service, tenant, document_id, actor=actor) if service.config.enable_forensic_ocr
           else results.overlay(service.repository, document))
    if not complete(ocr.get("ocr_run") or {}):
        return dict(document=service.repository.get_document(tenant, document_id), ocr=ocr,
                    classification={}, entities=[], validation={"result": "needs_review", "valid": False,
                    "summary": "Lettura forense incompleta: recupero della sola fonte necessario."},
                    case_match={}, events=[], lex={"status": "blocked"})
    registry, reading_tenant, fid, obj = scope(service, tenant, document)
    acquired = registry.prenota_lettura(reading_tenant, fid, obj, "analisi_forense")
    if acquired.stato == StatoPrenotazione.GIA_LETTO:
        return results.processed(service.repository, document, ocr)
    if acquired.stato != StatoPrenotazione.ACQUISITA:
        raise LettureIncomplete("Analisi forense in attesa o da recuperare")
    claim = acquired.prenotazione
    with registry.lettura_in_corso(claim):
        try:
            with registry.pubblicazione_lettura(claim) as conn:
                with publication(service.repository, document,
                                 verify=lambda: verifica_prenotazione(registry, conn, claim)):
                    previous = service.repository.latest_lex_job(tenant, document_id) or {}
                    if (previous.get("metadata") or {}).get("reading_source_sha256") == obj.sha256:
                        report = results.processed(service.repository, document, ocr)
                    else:
                        report = service._process_saved_document(tenant, document_id, ocr=ocr, actor=actor)
                registry.segna_letto(reading_tenant, fid, obj, "analisi_forense",
                                     esito={"sha256": obj.sha256, "lettura_testo": "salvato",
                                            "risultato": (report.get("lex") or {}).get("id", "")})
            return report
        except PrenotazionePersa:
            registry.rilascia_lettura(claim)
            raise
        except Exception:
            # Gli originali restano letti; una transazione derivata fallita
            # riparte dai testi salvati senza avviare nuovamente l'OCR.
            registry.rilascia_lettura(claim)
            raise
