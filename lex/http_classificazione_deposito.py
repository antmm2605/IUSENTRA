"""Preparazione della classe di un documento nelle schede PAT e PTT."""
from __future__ import annotations

import re
from urllib.parse import quote, urlencode

from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload

_RICHIESTA = re.compile(
    r"\s*(?:classifica|imposta|segna)\s+(?:il )?documento\s+"
    r'("[^"\r\n]+"|“[^”\r\n]+”|«[^»\r\n]+»|id [a-z0-9_-]+)\s+'
    r"(?:come|con ruolo)\s+(.+?)\s+(?:per (?:il )?|nel )?(pat|formweb|ptt|sigit)"
    r"\s+(?:nel|del) fascicolo\s+(.+?)\s*[?!]?\s*$",
    re.I,
)


def classificazione_deposito_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    match = _RICHIESTA.fullmatch(question)
    if not match:
        return None

    from flask import g
    from pct.fascicoli import TipoFascicolo
    from pct.pat_formweb.archivio import RUOLI_DOCUMENTO as RUOLI_PAT
    from pct.ptt_sigit.archivio import RUOLI_DOCUMENTO as RUOLI_PTT
    from web.helpers import get_fascicoli
    from web.services import pat_formweb_contesto, ptt_sigit_contesto
    from web.services.deposito_route_helpers import revisione_pacchetto
    from web.services.tenant_paths import TenantDataPathError

    nome, ruolo, canale, riferimento = match.groups()
    pat = canale.casefold() in {"pat", "formweb"}
    sigla = "PAT" if pat else "PTT"

    def risposta(testo: str, href: str = "") -> dict:
        payload = direct_answer_payload(question, testo, query_type=f"classificazione_{sigla.lower()}")
        if href:
            payload["lex_unified_chat"] = {"engine": f"{sigla} IUSENTRA", "renderer_blocks": [
                {"type": "actions", "items": [{"label": f"Verifica la classificazione {sigla}", "href": href}]},
            ]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("fascicoli.leggi", "fascicoli.scrivi")):
        return risposta("Il profilo attivo non consente di classificare i documenti del fascicolo.")
    ruolo = " ".join(ruolo.casefold().split())
    ruolo = {"atto principale": "atto", "non depositare": "escludi", "escluso": "escludi"}.get(ruolo, ruolo)
    if ruolo not in (RUOLI_PAT if pat else RUOLI_PTT):
        return risposta(f"Il ruolo indicato non è previsto nel modulo {sigla}.")
    fascicoli = fascicoli_per_riferimento(get_fascicoli(), riferimento.strip(' “„”«»"'), fascicolo_id)
    if len(fascicoli) != 1:
        return risposta("Indica un solo fascicolo visibile, usando l’ID oppure il RG con l’ufficio giudiziario.")
    fascicolo = fascicoli[0]
    if fascicolo.tipo != (TipoFascicolo.AMMINISTRATIVO if pat else TipoFascicolo.TRIBUTARIO):
        return risposta(f"Il modulo {sigla} non è disponibile per questo tipo di fascicolo.")

    contesto = pat_formweb_contesto if pat else ptt_sigit_contesto
    try:
        scelte = contesto.archivio().fascicolo(fascicolo.id)["documenti"]
        documenti = contesto.documenti(fascicolo, scelte)
    except (LookupError, ValueError, TenantDataPathError):
        return risposta(f"I documenti del modulo {sigla} non sono disponibili.")
    if nome.casefold().startswith("id "):
        candidati = [doc for doc in documenti if doc["id"].casefold() == nome[3:].strip().casefold()]
    else:
        cercato = nome.strip(' “„”«»"').casefold()
        candidati = [doc for doc in documenti if cercato in (
            doc["nome"].casefold(), str(doc.get("nomeProposto") or "").casefold(),
        )]
    if len(candidati) != 1:
        return risposta("Indica un solo documento presente nel fascicolo, usando il suo ID se il nome è ambiguo.")
    doc = candidati[0]
    query = {
        "pat" if pat else "scheda_ptt": "documenti",
        "lex_documento": doc["id"], "lex_ruolo": ruolo, "lex_revisione": revisione_pacchetto([doc]),
    }
    sezione = "pat-formweb" if pat else "ptt-sigit"
    href = f"/fascicoli/{quote(str(fascicolo.id), safe='')}?{urlencode(query)}#{sezione}"
    return risposta(f"Documento «{doc['nome']}» nel fascicolo «{fascicolo.titolo}». Ruolo proposto {ruolo}.", href)
