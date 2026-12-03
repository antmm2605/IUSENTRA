"""Comandi condivisi per le proposte del tracking passivo."""
from __future__ import annotations

from pathlib import Path

from flask import abort, g

from pct.time_tracking_passivo import GestioneTrackingPassivo
from pct.timesheet_sql_writer import TimesheetConflict
from web.services.timesheet_accesso import proposta_tracking_visibile


def definisci_proposta_timesheet(id_proposta, verbo, dati, gestore, get_fascicoli, *, audit=None, attesa=None):
    utente = g.get("utente_corrente")
    if utente is None or not utente.ha_permesso("fatturazione.scrivi"):
        abort(403)
    database = getattr(gestore, "_studio_db", None)
    if database is None:
        raise RuntimeError("Repository SQL delle proposte Timesheet non disponibile.")
    base = Path(str(getattr(gestore, "db_path", "./timesheet/entries.json")))
    tracking = GestioneTrackingPassivo(db_path=str(base.parent / "tracking_passivo.json"), studio_db=database)
    proposta = tracking.get(id_proposta)
    if proposta is None or not proposta.get("utente_id") or not proposta_tracking_visibile(
        proposta.get("fascicolo_id", ""), get_fascicoli,
    ):
        abort(404)
    if attesa is not None and (
        proposta["stato"] != "BOZZA" or any(proposta.get(campo) != valore for campo, valore in attesa.items())
    ):
        raise TimesheetConflict("La proposta è cambiata. Riaprila prima di confermare.")
    identita = {"actor_id": str(utente.id), "owner_id": str(proposta["utente_id"])}
    if verbo == "scarta":
        esito = tracking.scarta(id_proposta, motivo=str(dati.get("motivo") or ""), **identita)
        if audit and not esito.get("gia_presente"):
            audit("timesheet.proposta_scartata", "timesheet", id_proposta, dettagli=esito.get("motivo_scarto") or "")
        return esito
    if verbo != "conferma":
        raise ValueError("Azione sulla proposta non riconosciuta.")

    def crea_voce(dati_voce):
        fascicolo = get_fascicoli().get(dati_voce.get("id_fascicolo") or "")
        return gestore.crea(
            descrizione=dati_voce.get("descrizione") or "",
            minuti=int(dati_voce.get("minuti") or 0),
            id_fascicolo=dati_voce.get("id_fascicolo") or "",
            id_cliente=getattr(fascicolo, "id_cliente", "") or "",
            id_utente=dati_voce.get("id_utente") or utente.id,
            username=dati_voce.get("username") or utente.username,
            data_attivita=dati_voce.get("data_attivita") or "",
            fatturabile=True,
            origine=dati_voce.get("origine") or "tracking_passivo",
            note=dati_voce.get("note") or "",
        )

    minuti = str(dati.get("minuti") or "").strip()
    esito = tracking.conferma(
        id_proposta, crea_voce_timesheet=crea_voce, minuti=int(minuti) if minuti else None,
        descrizione=str(dati.get("descrizione") or ""), timesheet=gestore, **identita,
    )
    if audit and not esito.get("gia_presente"):
        audit(
            "timesheet.proposta_confermata", "timesheet", esito.get("voce_timesheet_id") or id_proposta,
            dettagli=f"proposta={id_proposta} minuti={esito.get('minuti')}",
        )
    return esito
