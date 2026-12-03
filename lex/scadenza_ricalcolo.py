"""Ricostruisce il calcolo di una scadenza già registrata."""
from __future__ import annotations

from .scadenza_ufficio import dati_ufficio_calcolo


def ricalcola_scadenza(voce, origine, destinazione, opzioni):
    from flask import current_app
    from pct.scadenziario import GestioneScadenziario, StatoTermine, profili_termine_builtin
    from pct.pec_case_identity import ufficio_giudiziario_corrisponde
    from web.services.scadenza_calcolata import dati_scadenza_calcolata

    if voce.stato not in {StatoTermine.APERTO, StatoTermine.SCADUTO}:
        raise ValueError("Il ricalcolo dalla chat è disponibile per scadenze aperte o scadute.")
    if not voce.source_event_at or voce.deadline_profile_code not in profili_termine_builtin():
        raise ValueError("Per il ricalcolo servono evento origine e profilo registrati nel modulo.")
    if origine and not destinazione:
        raise ValueError("Per ricalcolare un termine collegato indica un fascicolo di destinazione.")
    cambia_fascicolo = getattr(origine, "id", "") != getattr(destinazione, "id", "")
    if cambia_fascicolo and (
        voce.id_appuntamento or voce.source_message_id or voce.source_document_name
        or voce.source_snippet or GestioneScadenziario._is_pec_automatica(voce)
    ):
        raise ValueError("Il termine è legato a un evento o a un documento del fascicolo. Verifica prima la fonte nel modulo.")

    repertorio = current_app.extensions["core_runtime"]["judicial_offices"]()
    if not destinazione and voce.judicial_office_id and "ufficio" not in opzioni:
        opzioni = {**opzioni, "ufficio": f"codice {voce.judicial_office_id}"}
    impostazioni = dati_ufficio_calcolo(opzioni, destinazione, repertorio)
    codice = impostazioni["judicial_office_id"]
    if cambia_fascicolo and (not codice or not any(u.get("codice") == codice for u in repertorio)):
        raise ValueError("Per ricalcolare su un altro fascicolo serve l’ufficio di destinazione identificato nel repertorio.")
    stesso_ufficio = (
        codice == voce.judicial_office_id if voce.judicial_office_id else
        not cambia_fascicolo or ufficio_giudiziario_corrisponde(
            getattr(origine, "tribunale", ""), getattr(destinazione, "tribunale", ""),
        )
    )
    if stesso_ufficio and not {"patrono", "data patrono", "modalità ufficio",
                              "fonte ufficio", "ultima verifica"} & opzioni.keys():
        for campo in ("patron_name", "patron_day", "patron_month", "operating_mode", "source_url", "verified_at"):
            impostazioni[f"office_{campo}"] = getattr(voce, f"judicial_office_{campo}")
    if "osservanza ottobre" not in opzioni:
        impostazioni["october_observance_blocks"] = voce.october_observance_blocks
    richiesta = {
        **impostazioni, "id_fascicolo": getattr(destinazione, "id", ""),
        "source_event_at": voce.source_event_at, "deadline_profile_code": voce.deadline_profile_code,
        "operational_lead_business_days": voce.operational_lead_business_days,
    }
    calcolo = current_app.extensions["calcola_scadenza_form"](richiesta)
    dati = dati_scadenza_calcolata(calcolo, "")
    dati.pop("descrizione")
    dati["source_event_type"] = voce.source_event_type
    return dati
