"""Contesto OCR autorizzato dal server e fonte corrente del catalogo SQL."""
from contextlib import contextmanager
from functools import lru_cache
import json
from pathlib import Path

from flask import current_app, g, has_request_context

from pct.fascicoli import GestioneFascicoli
from pct.registro_letture.controller_modello import FonteSuperata
from pct.registro_letture.inventario import oggetto_da_documento
from web.services.studio_readonly import request_studio_reader, worker_studio_writer


@lru_cache(maxsize=1)
def worker_app():
    from pct.scheduler_worker import create_scheduler_app
    return create_scheduler_app({"DISABLE_SCHEDULER": True})


def _canonical_owner(job):
    from web.services.registro_letture_runtime import percorso_registro, tenant_corrente
    from web.services.tenant_paths import tenant_data_path
    if str(job.tenant_id or "") != tenant_corrente():
        raise FonteSuperata("ocr_studio_discordante")
    if not job.registro_path or Path(job.registro_path).resolve() != Path(percorso_registro()).resolve():
        raise FonteSuperata("ocr_registro_discordante")
    expected = tenant_data_path("SEARCH_INDEX", require_tenant=True)
    if not expected or Path(job.index_path).resolve() != Path(expected).resolve():
        raise FonteSuperata("ocr_indice_discordante")


@contextmanager
def job_context(job, app=None):
    if not job.tenant_id or not job.registro_path:
        raise FonteSuperata("ocr_contesto_assente")
    if has_request_context():
        _canonical_owner(job)
        yield OCRSource(job)
        return
    app = app or worker_app()
    with app.app_context(), app.test_request_context("/__worker/ocr"):
        if app.config.get("MULTI_TENANT"):
            from pct.tenant import GestioneTenant, StatoTenant
            from web.services.fascicoli_presidi_runtime import _attach_tenant_context
            manager = GestioneTenant(registry_path=app.config["TENANTS_REGISTRY"])
            candidates = [studio for studio in manager.lista()
                          if str(studio.slug) == str(job.tenant_id) and studio.stato != StatoTenant.SOSPESO]
            if len(candidates) != 1:
                raise FonteSuperata("ocr_studio_non_autorizzato")
            _attach_tenant_context(manager, candidates[0])
        else:
            g.multi_tenant_enabled = False
            g.tenant_context_missing = False
            g.tenant_context_slug = ""
        _canonical_owner(job)
        yield OCRSource(job)


class OCRSource:
    def __init__(self, job):
        from web.services.document_intelligence_runtime import fascicoli_db_path
        from web.services.registro_letture_runtime import (
            cifratura_attiva, connessione_registro, registro_corrente,
        )
        from pct.registro_letture.controller_schema import require_prepared
        self.job, self.anchor = job, fascicoli_db_path()
        # L'esecuzione non prepara né inventa un registro non provisionato.
        readonly = registro_corrente(sola_lettura=True)
        with connessione_registro(readonly) as conn:
            require_prepared(conn, postgres=readonly.backend_kind == "postgres")
        self.registry = registro_corrente()
        self.encrypted = cifratura_attiva()
        self.object = self.registry.oggetto(job.tenant_id, job.id_fasc, "documento", job.id_doc)
        if self.object is None:
            raise FonteSuperata("ocr_fonte_non_inventariata")
        from pct.document_intelligence.reading_controller import valid_digest
        digest = str(job.hash_sha256 or "").lower()
        if not valid_digest(digest) or digest not in {
                self.object.sha256.lower(), self.object.sha256_archivio.lower()}:
            raise FonteSuperata("ocr_impronta_non_corrente")
        self.validate()

    def _document(self, row):
        case = GestioneFascicoli._row_to_fascicolo(dict(row)) if row else None
        document = next((doc for doc in getattr(case, "documenti", ())
                         if str(doc.id) == self.job.id_doc), None)
        if document is None:
            raise FonteSuperata("ocr_documento_rimosso")
        current = oggetto_da_documento(document, case, cifratura_attiva=self.encrypted)
        expected = self.object
        if (current is None or current.sha256_archivio != expected.sha256_archivio
                or (current.sha256 and expected.sha256 and current.sha256 != expected.sha256)):
            raise FonteSuperata("ocr_documento_sostituito")
        from web.services.tenant_paths import tenant_data_path
        root = Path(tenant_data_path("FASCICOLI_DOCS", require_tenant=True)).resolve()
        path = (root / str(document.percorso).replace("\\", "/")).resolve()
        if not path.is_relative_to(root) or path != Path(self.job.percorso).resolve():
            raise FonteSuperata("ocr_percorso_non_corrente")
        return document, path

    def validate(self):
        with request_studio_reader(self.anchor) as backend:
            rows = backend.fetchall_readonly("SELECT * FROM fascicoli WHERE id=?", (self.job.id_fasc,))
        document, path = self._document(rows[0] if rows else None)
        self.path, self.name = path, document.nome
        return document

    @contextmanager
    def publication(self, *, mark=False):
        # Lock breve del catalogo: nessun originale né motore dentro la transazione.
        with worker_studio_writer(self.anchor) as backend:
            conn = backend.conn
            postgres = getattr(backend, "backend_kind", "") == "postgresql"
            try:
                if not postgres and not conn.in_transaction:
                    conn.execute("BEGIN IMMEDIATE")
                row = conn.execute("SELECT * FROM fascicoli WHERE id=?" +
                                   (" FOR UPDATE" if postgres else ""), (self.job.id_fasc,)).fetchone()
                self._document(row)
                yield
                if mark:
                    documents = json.loads(row["documenti_json"] or "[]")
                    target = next(doc for doc in documents if str(doc.get("id")) == self.job.id_doc)
                    if not target.get("ocr_estratto"):
                        target["ocr_estratto"] = True
                        conn.execute("UPDATE fascicoli SET documenti_json=? WHERE id=?",
                                     (json.dumps(documents, ensure_ascii=False), self.job.id_fasc))
                conn.execute("COMMIT")
            except BaseException:
                conn.execute("ROLLBACK")
                raise
