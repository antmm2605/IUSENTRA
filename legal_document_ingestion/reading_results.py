"""Risultati OCR attribuiti alla fonte corrente, senza leggere originali."""
import hashlib
import uuid

from .ocr_compute import complete


def run_id(document):
    value = "\0".join(str(document[key]) for key in ("tenant_id", "id", "sha256"))
    return "forensic-ocr-" + hashlib.sha256(value.encode()).hexdigest()


def overlay(repository, document):
    if not document:
        return {"document_id": "", "ocr_run": None, "tokens": []}
    tenant, identifier = document["tenant_id"], document["id"]
    with repository.connect() as conn:
        row = conn.execute("SELECT * FROM document_ocr_runs WHERE tenant_id=? AND document_id=? AND id LIKE ? "
                           "ORDER BY completed_at DESC,rowid DESC LIMIT 1",
                           (tenant, identifier, run_id(document) + "%")).fetchone()
        if row is None:
            # Un risultato storico privo di SHA proprio si adotta soltanto
            # quando la fonte coincide ancora con l'unico originale acquisito.
            versions = conn.execute("SELECT DISTINCT sha256 FROM document_versions WHERE "
                                    "tenant_id=? AND document_id=? AND version_type='originale'",
                                    (tenant, identifier)).fetchall()
            if versions and {str(value[0]) for value in versions} == {str(document["sha256"])}:
                row = conn.execute("SELECT * FROM document_ocr_runs WHERE tenant_id=? AND document_id=? "
                                   "AND id NOT LIKE 'forensic-ocr-%' ORDER BY completed_at DESC,rowid DESC LIMIT 1",
                                   (tenant, identifier)).fetchone()
        if row is None:
            return {"document_id": identifier, "ocr_run": None, "tokens": []}
        tokens = conn.execute("SELECT * FROM document_ocr_tokens WHERE tenant_id=? AND ocr_run_id=? "
                              "ORDER BY page_number,rowid", (tenant, row["id"])).fetchall()
        return {"document_id": identifier, "ocr_run": repository._row(row),
                "tokens": [repository._row(token) for token in tokens]}


def processed(repository, document, ocr):
    tenant, identifier = document["tenant_id"], document["id"]
    return dict(document=repository.get_document(tenant, identifier), ocr=ocr,
                classification=repository.latest_classification(tenant, identifier) or {},
                entities=repository.list_entities(tenant, identifier),
                validation=repository.latest_validation(tenant, identifier) or {},
                case_match=repository.latest_case_match(tenant, identifier) or {},
                events=repository.list_events(tenant, identifier),
                lex=repository.latest_lex_job(tenant, identifier) or {})


def persist(repository, document, computed, *, actor):
    """Il chiamante detiene i lock di fonte e prenotazione."""
    current = overlay(repository, document)
    if current.get("ocr_run") and complete(current["ocr_run"]):
        return current
    run = dict(computed["run"], id=run_id(document) + "-" + uuid.uuid4().hex[:12])
    # Ogni tentativo resta immutabile. Il prefisso lega il risultato a tenant,
    # acquisizione e SHA; un crash dopo il commit ritrova il successo corrente.
    return repository.insert_ocr_run(document["tenant_id"], document["id"],
                                     run, computed["tokens"], actor=actor)


KINDS = {"document_classifications": "classification", "document_validations": "validation",
         "document_case_matches": "case-match", "legal_entities": "entity",
         "document_events": "event", "lex_index_jobs": "lex-job", "lex_document_chunks": "lex-chunk"}


def source_id(document, kind, *, key=None):
    prefix = run_id(document).replace("forensic-ocr-", "forensic-" + kind + "-", 1)
    suffix = uuid.uuid4().hex if key is None else hashlib.sha256(str(key).encode()).hexdigest()
    return prefix + "-" + suffix


def current_rows(repository, tenant, identifier, table, *, one=False):
    """Vista operativa della revisione; i precedenti restano nell'archivio SQL."""
    kind = KINDS[table]
    document = repository.get_document(tenant, identifier)
    if not document:
        return None if one else []
    prefix = source_id(document, kind, key="").rsplit("-", 1)[0] + "-%"
    order = {"legal_entities": "entity_type,value", "document_events": "created_at,rowid",
             "lex_document_chunks": "chunk_index,rowid"}.get(table, "created_at DESC,rowid DESC")
    suffix = " ORDER BY " + order + (" LIMIT 1" if one else "")
    with repository.connect() as conn:
        rows = conn.execute("SELECT * FROM " + table + " WHERE tenant_id=? AND document_id=? AND id LIKE ?"
                            + suffix, (tenant, identifier, prefix)).fetchall()
        if not rows:
            versions = conn.execute("SELECT DISTINCT sha256 FROM document_versions WHERE tenant_id=? "
                                    "AND document_id=? AND version_type='originale'", (tenant, identifier)).fetchall()
            if versions and {str(row[0]) for row in versions} == {str(document["sha256"])}:
                rows = conn.execute("SELECT * FROM " + table + " WHERE tenant_id=? AND document_id=? "
                                    "AND id NOT LIKE 'forensic-%'" + suffix, (tenant, identifier)).fetchall()
    values = [repository._row(row) for row in rows]
    return (values[0] if values else None) if one else values
