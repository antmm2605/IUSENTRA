"""Identità e impostazioni dell'ufficio per un termine calcolato da Lex."""
from __future__ import annotations

import re
from datetime import date
from urllib.parse import urlsplit

OPZIONI_UFFICIO = (
    "ufficio", "patrono", "data patrono", "modalità ufficio",
    "fonte ufficio", "ultima verifica", "osservanza ottobre",
)


def dati_ufficio_calcolo(opzioni, fascicolo, uffici):
    from pct.pec_case_identity import ufficio_giudiziario_corrisponde
    from pct.scadenziario import ModalitaOperativa
    from pct.template_atti_lex_service import normalize_text

    codice_fascicolo = getattr(fascicolo, "codice_ufficio_portale", "") or ""
    nome_fascicolo = getattr(fascicolo, "tribunale", "") or ""
    riferimento = opzioni.get("ufficio", "").strip('«»“”"')
    codice = codice_fascicolo
    registrato = next((u for u in uffici if u.get("codice") == codice_fascicolo), None) if codice_fascicolo else None
    if registrato and nome_fascicolo and not ufficio_giudiziario_corrisponde(nome_fascicolo, registrato.get("nome")):
        raise ValueError("Il nome e il codice dell’ufficio registrato nel fascicolo non coincidono con il repertorio.")
    if riferimento or (nome_fascicolo and not codice):
        chiave = normalize_text(re.sub(r"^codice\s+", "", riferimento, flags=re.I))
        candidati = [u for u in uffici if u.get("codice") and (
            (chiave and chiave == normalize_text(u["codice"])) or
            ufficio_giudiziario_corrisponde(riferimento or nome_fascicolo, u.get("nome", ""))
        )]
        esatti = [u for u in candidati if chiave and chiave == normalize_text(u["codice"])]
        candidati = esatti or candidati
        if riferimento and len(candidati) != 1:
            raise ValueError("Indica un ufficio univoco presente nel repertorio, con nome esatto o codice.")
        if len(candidati) == 1:
            ufficio = candidati[0]
            corrisponde = (ufficio["codice"] == codice_fascicolo if codice_fascicolo else
                           not nome_fascicolo or ufficio_giudiziario_corrisponde(nome_fascicolo, ufficio.get("nome", "")))
            if not corrisponde:
                raise ValueError("L’ufficio indicato non corrisponde all’ufficio registrato nel fascicolo.")
            codice = ufficio["codice"]

    modalita = {normalize_text(v.value): v.value for v in ModalitaOperativa}
    modalita.update({"aperto": "open", "chiuso": "closed", "solo urgenti": "urgent_only", "orari limitati": "limited_hours"})
    modo = modalita.get(normalize_text(opzioni.get("modalità ufficio", "aperto")))
    if not modo:
        raise ValueError("Indica la modalità ufficio tra aperto, chiuso, solo urgenti e orari limitati.")
    giorno = mese = 0
    if data_patrono := opzioni.get("data patrono"):
        if not (match := re.fullmatch(r"(\d{1,2})/(\d{1,2})", data_patrono)):
            raise ValueError("Indica la data del patrono come giorno/mese.")
        giorno, mese = map(int, match.groups())
        try:
            date(2000, mese, giorno)
        except ValueError:
            raise ValueError("La data indicata per il patrono non è valida.") from None
    if (opzioni.get("patrono") or "modalità ufficio" in opzioni) and not giorno:
        raise ValueError("Per applicare la regola del patrono indica anche il giorno e il mese.")
    if giorno and not (codice or nome_fascicolo):
        raise ValueError("Associa la regola del patrono a un ufficio o a un fascicolo.")
    fonte = opzioni.get("fonte ufficio", "")
    if fonte:
        url = urlsplit(fonte)
        if url.scheme not in {"https", "http"} or not url.hostname or url.username or url.password or any(ch.isspace() for ch in fonte):
            raise ValueError("Indica la fonte dell’ufficio come indirizzo HTTP o HTTPS.")
    verifica = opzioni.get("ultima verifica", "")
    if verifica:
        try:
            verifica = date.fromisoformat(verifica).isoformat()
        except ValueError:
            raise ValueError("Indica la data dell’ultima verifica come AAAA-MM-GG.") from None
    osservanza = normalize_text(opzioni.get("osservanza ottobre", "no"))
    if osservanza not in {"si", "no"}:
        raise ValueError("Indica «sì» o «no» per l’osservanza di ottobre.")
    return {
        "judicial_office_id": codice,
        "office_patron_name": opzioni.get("patrono", ""),
        "office_patron_day": giorno, "office_patron_month": mese,
        "office_operating_mode": modo, "office_source_url": fonte, "office_verified_at": verifica,
        "october_observance_blocks": osservanza == "si",
    }
