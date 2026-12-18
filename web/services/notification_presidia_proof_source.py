"""Prove già verificate nel core SQL corrente: nessuna apertura di EML/PDF."""
from __future__ import annotations

from flask import has_request_context

from pct.fascicoli import GestioneFascicoli
from pct.pec_notification_presidio.fascicolo_proof_source import (
    FonteNotificaNonDisponibile, contenuti_fascicolo, fascicolo_sql,
)


def saved_proof_source(audit, fascicolo_id: str):
    from pct.registro_notifiche_storiche import spedizioni_salvate
    from web.services.notifiche_pec_storiche_fonti import impronte_correnti_fascicolo
    from web.services.notifiche_pec_storiche_runtime import _casella_studio
    from web.services.registro_letture_runtime import registro_corrente, tenant_corrente
    from web.services.tenant_paths import tenant_data_path

    if not has_request_context():
        raise FonteNotificaNonDisponibile("contesto_studio_assente")
    with fascicolo_sql(audit, fascicolo_id) as (conn, row):
        if row is None:
            raise FonteNotificaNonDisponibile("fascicolo_non_corrente")
        fascicolo = GestioneFascicoli._row_to_fascicolo(row)
        if fascicolo is None:
            raise FonteNotificaNonDisponibile("catalogo_fascicolo_non_valido")
        registro = registro_corrente(sola_lettura=True)
        current = impronte_correnti_fascicolo(
            fascicolo, registro=registro, tenant=audit.tenant_id, tenant_letture=tenant_corrente(), conn=conn,
            percorso_casella=tenant_data_path("EMAIL_CASELLA_DB", require_tenant=True))
        shipments = spedizioni_salvate(
            conn, tenant=audit.tenant_id, fascicolo_id=fascicolo_id,
            impronte_correnti=current, casella=_casella_studio())
        documents, activities = contenuti_fascicolo(row)
        return {"shipments": shipments, "documents": documents, "activities": activities}
