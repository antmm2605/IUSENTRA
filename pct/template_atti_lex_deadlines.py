"""Scadenze delle schede nella risposta Lex, senza modificare bozze o fonti."""
from __future__ import annotations

import logging
from contextlib import nullcontext
from typing import Any

from pct.schede_compilazione import risolvi_scheda, scheda_per_modello
from pct.schede_lex import blocco_scadenze, ripara_risposta, scadenze_calcolate

logger = logging.getLogger(__name__)


def completa_scadenze(
    risposta: str, model_code: str, valori: dict[str, Any], fascicolo: Any, *, messaggio: str = "",
) -> tuple[str, dict[str, Any]]:
    """Legge soltanto i fatti SQL del fascicolo già autorizzato dal chiamante.

    Il modello e i valori provengono dal compilatore; la richiesta della chat
    non può fornire una scheda risolta o sostituire una data nell'archivio.
    """
    scheda = scheda_per_modello(model_code)
    if not scheda or not any(c.get("fonte", {}).get("termine") for c in scheda["campi"]):
        return risposta, {}
    try:
        from flask import has_request_context

        from web.services.archivio_letture_runtime import fatti_fascicolo
        from web.services.registro_letture_runtime import registro_consultivo
        from web.services.decorrenze_notifica_runtime import decorrenze_fascicolo

        with registro_consultivo() if has_request_context() else nullcontext():
            fatti = fatti_fascicolo(fascicolo)
            decorrenze = decorrenze_fascicolo(fascicolo, fatti=fatti)
        risolta = risolvi_scheda(scheda, valori, fatti=fatti, decorrenze_notifica=decorrenze)
    except Exception:
        logger.exception("Scadenze Lex non disponibili per il modello %s", model_code)
        return (risposta + "\n\nNon è stato possibile verificare le scadenze nell'archivio delle letture.",
                {"stato": "non_disponibile", "scheda": scheda["id"], "scadenze": []})
    scadenze = scadenze_calcolate(risolta)
    incompleti = [c for c in risolta["campi"] if c.get("motivi_decorrenza")]
    motivi = list(dict.fromkeys(m for c in incompleti for m in c["motivi_decorrenza"]))
    osservate = [fonte for c in incompleti for fonte in c.get("basi_da_confermare") or []]
    spiegazioni = list(dict.fromkeys(str(c.get("spiegazione") or "") for c in incompleti))
    avviso = " ".join(t for t in spiegazioni if t)
    if "qualificazione_professionale_mancante" in motivi:
        avviso += " Apri «Letture e verifiche» del fascicolo e qualifica la decorrenza dell’atto e del destinatario pertinenti."
    if not scadenze:
        messaggio = avviso or "Manca una data di partenza univoca nei fatti già letti."
        return (risposta + "\n\nScadenza non calcolata: " + messaggio,
                {"stato": "dati_insufficienti", "scheda": scheda["id"], "scadenze": [],
                 "motivi_decorrenza": motivi, "basi_da_confermare": osservate})
    if avviso:
        risposta += "\n\nAlcune scadenze restano da verificare: " + avviso
    # Anche le date di partenza dimostrate dal calcolatore sono dati noti.
    dati_noti = [str(getattr(fascicolo, "titolo", "") or "")]
    dati_noti.extend(str(v) for v in valori.values() if isinstance(v, (str, int, float)))
    note = "\n".join([messaggio, *dati_noti, *(s["spiegazione"] for s in scadenze)])
    risposta = ripara_risposta(risposta, risolta, note)
    # Se le date erano già presenti, resta comunque visibile l'incertezza della fonte.
    if any(s["verifica_avvocato"] for s in scadenze) and "non presentarlo come confermato" not in risposta:
        risposta += "\n\n" + blocco_scadenze(risolta)
    from pct.schede_termini import fatti_base

    fonti = {}
    id_qualificati = {proof["fatto_id"] for campo in risolta["campi"]
                     for proof in campo.get("fonti_decorrenza") or []}
    for campo in scheda["campi"]:
        termine = campo.get("fonte", {}).get("termine")
        if termine:
            for fatto in fatti_base(termine, fatti):
                if termine["base"] == "notifica" and fatto.id not in id_qualificati:
                    continue
                key = (fatto.id, fatto.oggetto_id, fatto.sha256)
                fonti[key] = {k: getattr(fatto, k) for k in ("id", "tipo", "oggetto_id", "sha256", "verifica")}
    return risposta, {"stato": "parziale" if motivi else "calcolato", "scheda": scheda["id"], "scadenze": scadenze,
                      "motivi_decorrenza": motivi, "basi_da_confermare": osservate,
                      "fonti": list(fonti.values()),
                      "fonti_decorrenza": [proof for campo in risolta["campi"]
                                          for proof in campo.get("fonti_decorrenza") or []]}
