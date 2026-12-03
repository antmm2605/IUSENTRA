"""Apre l’acquisizione telematica con i riferimenti del fascicolo."""
from __future__ import annotations

import re
from urllib.parse import urlencode

from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload

_RICHIESTA = re.compile(
    r"\s*(?:apri|avvia)\s+(?:l['’])?acquisizione guidata\s+(PST|PDP|PAT|PTT|SIGIT)"
    r"\s+(?:del|nel) fascicolo(?:\s+(.+?))?\s*[?!]?\s*$",
    re.I,
)


def acquisizione_assistita_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    match = _RICHIESTA.fullmatch(question)
    if not match:
        return None

    from flask import g
    from web.helpers import get_fascicoli
    from web.services.tenant_paths import TenantDataPathError

    canale, riferimento = match.groups()
    portale = canale.casefold().replace("sigit", "ptt")
    nome = "PTT / SIGIT" if portale == "ptt" else portale.upper()

    def risposta(testo: str, scheda: dict | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type=f"acquisizione_assistita_{portale}")
        if scheda is not None:
            payload["lex_unified_chat"] = {"engine": "IUSENTRA", "renderer_blocks": [scheda]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fascicoli.leggi") or not utente.ha_permesso("telematico.leggi"):
        return risposta("Il profilo attivo non consente di aprire l’acquisizione telematica.")
    riferimento = (riferimento or "").strip(' “„”«»"')
    if not riferimento and not fascicolo_id:
        return risposta("Indica il titolo, l’ID oppure il RG con l’ufficio giudiziario.")
    fascicoli = fascicoli_per_riferimento(get_fascicoli(), riferimento, fascicolo_id)
    if len(fascicoli) != 1:
        return risposta("Indica un solo fascicolo visibile, usando l’ID oppure il RG con l’ufficio giudiziario.")

    fascicolo = fascicoli[0]
    query = {"fascicolo_id": fascicolo.id, "mode": "update_existing"}
    if portale in {"pst", "pdp"}:
        from pct.pec_case_identity import _case_role
        from pct.polisWeb import chiave_registro_polisweb

        tipi = {"PENALE"} if portale == "pdp" else {"CIVILE", "LAVORO", "FAMIGLIA", "ALTRO"}
        if fascicolo.tipo.value not in tipi:
            return risposta(f"Il tipo del fascicolo non è compatibile con l’acquisizione {nome}.")
        numero, anno = _case_role(fascicolo) or ("", "")
        rg = f"{numero}/{anno}" if numero and numero != "0" else ""
        codice = fascicolo.codice_ufficio_portale
        query["ufficio"] = fascicolo.tribunale
        if portale == "pst":
            query.update(
                registro_portale=chiave_registro_polisweb(fascicolo.registro_portale or fascicolo.tipo_registro),
                sub_procedimento=fascicolo.sub_procedimento,
                id_dfa=fascicolo.id_dfa,
                id_fascicolo_portale=fascicolo.id_fascicolo_portale,
                servizio_pst=fascicolo.servizio_pst,
            )
        messaggio = "Apri l’acquisizione guidata e accedi al portale ufficiale per consultare i documenti."
    else:
        try:
            codice, rg, numero, anno = _riferimenti_pat_ptt(portale, fascicolo.id)
        except ValueError:
            tipo = "amministrativo" if portale == "pat" else "tributario"
            return risposta(f"Per l’acquisizione {nome} serve un fascicolo {tipo}.")
        except (LookupError, TenantDataPathError):
            return risposta("I riferimenti di acquisizione del fascicolo non sono disponibili.")
        if codice:
            query["ufficio"] = codice
        messaggio = (
            "Apri il percorso SIGA per la consegna assistita e il rientro delle ricevute nel fascicolo."
            if portale == "pat" else "Apri l’acquisizione guidata e accedi al portale ufficiale per consultare i documenti."
        )

    if codice:
        query["ufficio_codice"] = codice
    if numero and numero != "0":
        query.update(numero=numero, anno=anno)
    etichetta = f"Apri l’acquisizione guidata {nome}"
    if portale == "pdp":
        from web.services.penale_pdp_panoramica import accesso_atti_href

        href = accesso_atti_href(fascicolo.id)
        etichetta = "Apri Accesso agli atti PDP"
        messaggio = "Apri Accesso agli atti nel fascicolo penale per seguire la richiesta e acquisire i documenti."
    else:
        href = f"/portali/{portale}/acquisizione?{urlencode({k: v for k, v in query.items() if v})}#wizard-acquisizione"
    scheda = {
        "type": "client_card",
        "title": fascicolo.titolo,
        "fields": [
            {"label": "Ufficio giudiziario", "value": fascicolo.tribunale or codice or "Da indicare"},
            {"label": "Codice sede", "value": codice or "Da indicare"},
            {"label": "Registro", "value": rg or "Da indicare"},
        ],
        "actions": [{"label": etichetta, "href": href}],
    }
    return risposta(messaggio, scheda)


def _riferimenti_pat_ptt(portale: str, fascicolo_id: str) -> tuple[str, str, str, str]:
    from web.services import pat_formweb_contesto, ptt_sigit_contesto

    pat = portale == "pat"
    servizio = pat_formweb_contesto if pat else ptt_sigit_contesto
    procedimento = servizio.contesto(fascicolo_id)["procedimento"]
    codice = str(procedimento.get("sede" if pat else "corte") or "").strip()
    rg = str(procedimento.get("nrg" if pat else "rg") or "").strip()
    if pat:
        registro = re.fullmatch(r"([0-9]{4})([0-9]{5})", rg)
        anno, numero = registro.groups() if registro else ("", "")
    else:
        registro = re.fullmatch(r"([0-9]+)\s*/\s*([0-9]{4})", rg)
        numero, anno = registro.groups() if registro else ("", "")
    if numero:
        numero = str(int(numero))

    return codice, rg, numero, anno
