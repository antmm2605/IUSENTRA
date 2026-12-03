"""Consultazione del conto economico nativo del fascicolo."""
from __future__ import annotations

import re
from urllib.parse import quote

from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload

_RICHIESTA = re.compile(
    r"\s*(?:mostra(?:mi)?|leggi|consulta)\s+(?:(?:il|le|lo)\s+)?"
    r"(?:conto economico|situazione economica|voci del conto economico)\s+(?:del fascicolo|della pratica)"
    r"(?:\s+(.+?))?\s*[.!?]?\s*$",
    re.I,
)


def conto_economico_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    match = _RICHIESTA.fullmatch(question)
    if not match:
        return None

    from flask import current_app, g
    from web.helpers import get_fascicoli
    from web.services.fascicolo_conto_economico_runtime import conto_economico_con_riscontri
    from web.services.riscontri_processuali_runtime import lettura_materializzata
    from web.services.security_redaction import redact_exception_details

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="conto_economico_fascicolo")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Conto economico IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    puo_leggere_fascicolo = bool(utente and utente.ha_permesso("fascicoli.leggi"))
    if not utente or not (puo_leggere_fascicolo or utente.ha_permesso("fatturazione.leggi")):
        return risposta("Il profilo attivo non consente di consultare il conto economico del fascicolo.")
    riferimento = (match[1] or "").strip(' “„”«»"')
    if not riferimento and not fascicolo_id:
        return risposta("Indica il titolo, il numero interno o l’ID del fascicolo.")
    fascicoli = fascicoli_per_riferimento(get_fascicoli(), riferimento, fascicolo_id)
    if not fascicoli:
        return risposta("Non ho trovato un fascicolo visibile con questo riferimento.")
    if len(fascicoli) != 1:
        return risposta("Più fascicoli corrispondono. Indica il numero interno o l’ID del fascicolo.")
    fascicolo = fascicoli[0]
    fonte = {"type": "actions", "title": "Fonte", "items": [{
        "label": "Apri Conto economico", "href": f"/fascicoli/{quote(str(fascicolo.id), safe='')}#conto-economico",
    }]}
    try:
        lettura = lettura_materializzata(fascicolo.id) if puo_leggere_fascicolo else None
        conto = redact_exception_details(conto_economico_con_riscontri(
            fascicolo.id, lettura=lettura, puo_leggere_fascicolo=puo_leggere_fascicolo,
        ))
    except Exception:
        current_app.logger.exception("Lettura del conto economico tramite Lex non riuscita")
        return risposta("Il conto economico non è disponibile in questa richiesta.", [fonte])
    if not conto.get("ok"):
        return risposta("Il conto economico non è disponibile in questa richiesta.", [fonte])

    blocchi = []
    for riga in conto.get("righe") or []:
        campi = [{"label": label, "value": riga[key]} for key, label in (
            ("importoLabel", "Importo"), ("stato", "Stato"), ("dettaglio", "Dettagli"), ("norma", "Riferimento riportato"),
        ) if riga.get(key)]
        fonti = riga.get("fonti") or []
        senza_link = [voce["label"] for voce in fonti if voce.get("label") and not voce.get("href")]
        if senza_link:
            campi.append({"label": "Fonti", "value": ", ".join(senza_link)})
        azioni = [{"label": voce["label"], "href": voce["href"]} for voce in fonti
                  if voce.get("label") and re.match(r"^/(?![/\\])", str(voce.get("href") or ""))]
        blocchi.append({"type": "client_card", "title": riga["etichetta"], "fields": campi, "actions": azioni})
    percorso = conto.get("percorso") or {}
    passi = [{"label": passo["etichetta"], "value": "Completato" if passo.get("fatto") else "Da completare"}
             for passo in percorso.get("passi") or [] if passo.get("etichetta")]
    if passi:
        blocchi.append({"type": "client_card", "title": "Percorso contabile", "fields": passi})
    testo = f"Conto economico registrato per «{fascicolo.titolo}»."
    if conto.get("aggiornamentoPendente"):
        testo += " Le fonti sono in aggiornamento. Mostro l’ultimo conto disponibile."
    elif prossimo := percorso.get("prossimoPasso"):
        testo += f" Prossimo passo indicato da IUSENTRA. {prossimo}"
    return risposta(testo, [*blocchi, fonte])
