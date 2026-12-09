"""Risoluzione del proprietario e dell'inventario per l'indice documentale."""
from __future__ import annotations

from flask import has_request_context

from pct.document_intelligence.reading_controller import DocumentReadingController
from pct.fascicoli import GestioneFascicoli
from pct.registro_letture.controller_modello import FonteSuperata
from pct.registro_letture.inventario import oggetto_da_documento


def controller_for_sources(tenant_id, fascicolo_id, sources):
    from web.helpers import get_fascicoli
    from web.services.document_intelligence_runtime import document_ai_tenant_id, fascicoli_db_path
    from web.services.registro_letture_runtime import (
        aggiorna_inventario, cifratura_attiva, registro_corrente, tenant_corrente,
    )
    from web.services.studio_readonly import request_studio_reader

    tenant = tenant_corrente()
    if str(tenant_id) != tenant or tenant != document_ai_tenant_id():
        raise FonteSuperata("Studio dell'indice diverso dal proprietario corrente.")
    manager = get_fascicoli()
    fascicolo = manager.get(str(fascicolo_id))
    if fascicolo is None:
        raise FonteSuperata("Fascicolo corrente non disponibile.")
    registry = registro_corrente()
    aggiorna_inventario(fascicolo, registro=registry, con_pec=False)
    encrypted = cifratura_attiva()

    def validate_current(expected):
        # La factory può avere una copia in RAM: per i worker HTTP sintetici e
        # i comandi reali si ricontrolla il catalogo SQL proprietario.
        if has_request_context():
            with request_studio_reader(fascicoli_db_path()) as backend:
                rows = backend.fetchall_readonly(
                    "SELECT * FROM fascicoli WHERE id=?", (str(fascicolo_id),))
            current_case = GestioneFascicoli._row_to_fascicolo(dict(rows[0])) if rows else None
        else:
            current_case = manager.get(str(fascicolo_id))
        document = next((item for item in getattr(current_case, "documenti", ())
                         if str(item.id) == expected.oggetto_id), None)
        if document is None:
            raise FonteSuperata("Documento eliminato durante l'indicizzazione.")
        current = oggetto_da_documento(document, current_case, cifratura_attiva=encrypted)
        if (current is None or current.sha256_archivio != expected.sha256_archivio
                or (current.sha256 and expected.sha256 and current.sha256 != expected.sha256)):
            raise FonteSuperata("Documento sostituito durante l'indicizzazione.")

    return DocumentReadingController(
        registry, tenant, fascicolo_id, registry.oggetti(tenant, fascicolo_id), validate_current)


def record_index_summary(fascicolo_id, summary):
    from pct.registro_letture import impronta_inventario
    from web.services.registro_letture_runtime import registro_corrente, tenant_corrente

    registry, tenant = registro_corrente(), tenant_corrente()
    objects = [item for item in registry.oggetti(tenant, fascicolo_id) if item.tipo == "documento"]
    state = registry.stato_fascicolo(tenant, fascicolo_id, lettori=("indice_documentale",))
    reader = next(item for item in state.lettori if item.lettore == "indice_documentale")
    with registry.pubblicazione_evento():
        registry.segna_fascicolo(
            tenant, fascicolo_id, "indice_documentale", impronta=impronta_inventario(objects),
            oggetti_totali=len(objects), oggetti_letti=reader.letti,
            stato="completa" if reader.completa else ("errore" if reader.errori else "parziale"),
            esito={"pronti": int(summary.ready or 0), "errori": int(summary.errors or 0)})
