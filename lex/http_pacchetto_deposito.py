"""Predispone lo ZIP nativo di un deposito PAT o PTT."""
from __future__ import annotations

import re
from urllib.parse import quote

from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload

_RICHIESTA = re.compile(
    r"\s*(?:prepara(?:mi)?|scarica|mostra(?:mi)?)\s+(?:(?:il|lo) )?(?:pacchetto|zip)"
    r"(?:\s+(?:di|del) deposito)?\s+(pat|formweb|ptt|sigit)\s+del fascicolo"
    r"(?:\s+(.+?))?\s*[?!]?\s*$",
    re.I,
)


def pacchetto_deposito_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    match = _RICHIESTA.fullmatch(question)
    if not match:
        return None

    from flask import g
    from pct.fascicoli import TipoFascicolo
    from web.helpers import get_fascicoli
    from web.services import pat_formweb_azioni, ptt_sigit_azioni
    from web.services.deposito_route_helpers import revisione_pacchetto
    from web.services.tenant_paths import TenantDataPathError

    canale, riferimento = match.groups()
    pat = canale.casefold() in {"pat", "formweb"}
    if not pat:
        from .http_ptt import ptt_http_payload

        if controllo := ptt_http_payload(question, fascicolo_id):
            return controllo
    sigla = "PAT" if pat else "PTT"

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type=f"pacchetto_{sigla.lower()}")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": f"{sigla} IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fascicoli.leggi"):
        return risposta(f"Il profilo attivo non consente di consultare il pacchetto {sigla}.")
    riferimento = (riferimento or "").strip(' “„”«»"')
    if not riferimento and not fascicolo_id:
        return risposta("Indica il titolo, l’ID oppure il RG con l’ufficio giudiziario.")
    fascicoli = fascicoli_per_riferimento(get_fascicoli(), riferimento, fascicolo_id)
    if len(fascicoli) != 1:
        return risposta("Indica un solo fascicolo visibile, usando l’ID oppure il RG con l’ufficio giudiziario.")
    fascicolo = fascicoli[0]
    if fascicolo.tipo != (TipoFascicolo.AMMINISTRATIVO if pat else TipoFascicolo.TRIBUTARIO):
        return risposta(f"Il pacchetto {sigla} richiede un fascicolo {'amministrativo' if pat else 'tributario'}.")

    azioni = pat_formweb_azioni if pat else ptt_sigit_azioni
    fid = quote(str(fascicolo.id), safe="")
    scheda = "?pat=documenti#pat-formweb" if pat else "?scheda_ptt=documenti#ptt-sigit"
    fonte = {"type": "actions", "items": [{"label": "Apri i documenti del deposito", "href": f"/fascicoli/{fid}{scheda}"}]}
    try:
        documenti = azioni.documenti_pacchetto(azioni.contesto.contesto(fascicolo.id))
    except (LookupError, ValueError, TenantDataPathError):
        return risposta(f"Il pacchetto {sigla} non è disponibile per questo fascicolo.", [fonte])
    if not documenti:
        return risposta(f"Nessun documento è selezionato per il pacchetto {sigla}.", [fonte])
    api = "amministrativo" if pat else "tributario"
    href = f"/api/v1/ui/{api}/fascicoli/{fid}/pacchetto?revisione={revisione_pacchetto(documenti)}"
    fonte["items"].insert(0, {"label": f"Scarica ZIP {sigla}", "href": href})
    blocchi = []
    for doc in documenti[:8]:
        campi = [{"label": "Ruolo", "value": doc["ruolo"]}]
        campi.extend({"label": "Controllo", "value": esito["messaggio"]} for esito in doc["esiti"])
        blocchi.append({"type": "client_card", "title": doc.get("nomeProposto") or doc["nome"], "fields": campi})
    testo = f"Pacchetto {sigla} del fascicolo «{fascicolo.titolo}», {len(documenti)} documenti selezionati."
    if len(documenti) > len(blocchi):
        testo += " L’elenco completo è nella scheda Documenti e nell’indice dello ZIP."
    return risposta(testo, [*blocchi, fonte])
