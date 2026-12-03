"""Riscontro anagrafico dell'epigrafe della sentenza archiviata."""
from __future__ import annotations

import re


def riscontro_parte_sentenza(testo, fascicolo, cliente=None):
    from pct.archivio_letture.estrazione_parti import estrai_parti
    from pct.pec_case_identity import _tokens

    epigrafe = re.split(
        r"\b(?:motivazione|motivi della decisione|ragioni della decisione|svolgimento del processo)\b|\bP\.\s*Q\.\s*M\.(?=\s|$)",
        str(testo or "")[:6000], maxsplit=1, flags=re.I,
    )[0]
    nomi = {_tokens(n) for n in (getattr(fascicolo, "nome_cliente", ""), getattr(cliente, "nome_completo", "")) if n}
    if not nomi:
        return {"stato": "non_evidenziato", "conflitto": ""}
    parti = [p for p in estrai_parti(epigrafe) if p.lato_atto in {"agisce", "resiste"}]
    riconosciute = [p for p in parti if _tokens(p.nome) in nomi]
    identificativi = {
        str(codice).replace(" ", "").upper()
        for codice in (getattr(cliente, "codice_fiscale", ""), getattr(cliente, "partita_iva", ""))
        if codice
    }
    letti = {str(p.codice_fiscale).replace(" ", "").upper() for p in riconosciute if p.codice_fiscale}
    if riconosciute and identificativi and letti - identificativi:
        return {"stato": "discordante", "conflitto": "Codice fiscale o partita IVA della parte discordante dall’anagrafica"}
    if riconosciute and letti & identificativi:
        return {"stato": "identificativo", "conflitto": ""}
    if riconosciute:
        return {"stato": "nominativo", "conflitto": ""}
    if {p.lato_atto for p in parti} == {"agisce", "resiste"}:
        return {"stato": "discordante", "conflitto": "Il cliente del fascicolo non compare tra le parti identificate nell’epigrafe"}
    return {"stato": "non_evidenziato", "conflitto": ""}
