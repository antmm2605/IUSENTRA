"""Accesso ai download nativi di clienti, fascicoli e scadenziario."""
from __future__ import annotations

import re

from flask import g, url_for

from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_QUOTATO = r'(?:"[^"\r\n]+"|“[^”\r\n]+”|«[^»\r\n]+»)'
_RICHIESTA = re.compile(
    r'(?:esporta|scarica) (?:l[’\']elenco (?:dei |delle )?|i |le |lo )?'
    r'(?P<elenco>clienti|fascicoli|scadenze|scadenziario) (?:in )?(?P<formato>CSV|PDF)(?: (?P<filtri>.+))?', re.I,
)
_FILTRO = re.compile(
    rf'\s*(?P<chiave>cerca|stato|tipo|priorità|priorita|cliente|fascicolo)\s+(?P<valore>{_QUOTATO}|[\w-]+)(?=\s|$)', re.I,
)
_QUOTE = ' “„”«»"'


def export_elenchi_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    richiesta = _RICHIESTA.fullmatch(question.strip().rstrip(".?!"))
    if not richiesta:
        return None

    from pct.clienti import StatoCliente, TipoCliente
    from pct.fascicoli import StatoFascicolo, TipoFascicolo
    from pct.scadenziario import PrioritaTermine, TipoTermine
    from pct.template_atti_lex_service import clienti_per_riferimento, normalize_text
    from web.helpers import get_clienti, get_fascicoli
    from web.services.clienti_visibilita import loader_clienti_visibili

    def risposta(messaggio: str, scheda: dict | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="export_elenchi")
        if scheda is not None:
            payload["lex_unified_chat"] = {"engine": "Esportazioni IUSENTRA", "renderer_blocks": [scheda]}
        return payload

    elenco = richiesta["elenco"].lower()
    formato = richiesta["formato"].lower()
    if elenco == "scadenze":
        elenco = "scadenziario"
    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso(elenco + ".leggi"):
        return risposta("Il profilo attivo non consente di esportare l’elenco richiesto.")

    filtri = richiesta["filtri"] or ""
    opzioni = {}
    while filtri:
        match = _FILTRO.match(filtri)
        if not match:
            return risposta("Specifica i filtri con nome e valore. Usa le virgolette per valori di più parole.")
        chiave = match["chiave"].lower().replace("à", "a")
        if chiave in opzioni:
            return risposta("Indica un solo valore per ogni filtro.")
        opzioni[chiave] = match["valore"].strip(_QUOTE)
        filtri = filtri[match.end():].strip()

    tipi = {"clienti": TipoCliente, "fascicoli": TipoFascicolo, "scadenziario": TipoTermine}
    stati = {
        "clienti": {stato.value for stato in StatoCliente} | {"TUTTI"},
        "fascicoli": {stato.value for stato in StatoFascicolo} | {"TUTTI", "DA_ARCHIVIARE"},
        "scadenziario": {"APERTE", "TUTTE"},
    }
    api = {}
    campi = []
    for chiave, valore in opzioni.items():
        normalizzato = normalize_text(valore).upper().replace(" ", "_")
        if chiave == "stato" and normalizzato in stati[elenco]:
            if elenco == "scadenziario":
                api["stato"] = normalizzato.lower()
            elif normalizzato == "TUTTI" and elenco == "fascicoli":
                api.update(stato="TUTTI", archiviati="1")
            else:
                api["stato"] = "" if normalizzato == "TUTTI" else normalizzato
        elif chiave == "tipo" and normalizzato in {tipo.value for tipo in tipi[elenco]}:
            api["tipo"] = normalizzato
        elif chiave == "priorita" and elenco == "scadenziario" and normalizzato in {p.value for p in PrioritaTermine}:
            api["priorita"] = normalizzato
        elif chiave == "cerca" and elenco != "scadenziario":
            api["q"] = valore
        elif chiave == "cliente" and elenco == "clienti" and formato == "csv":
            visibili = loader_clienti_visibili(get_clienti)().tutti(stato=None)
            candidati = clienti_per_riferimento(list(visibili), normalize_text(valore))
            if len(candidati) != 1:
                return risposta("Indica un solo cliente visibile, usando anche codice fiscale o ID se necessario.")
            api["ids"] = candidati[0].id
            valore = candidati[0].nome_completo
        elif chiave == "fascicolo" and elenco == "scadenziario" and utente.ha_permesso("fascicoli.leggi"):
            fascicoli = fascicoli_per_riferimento(get_fascicoli(), valore, fascicolo_id)
            if len(fascicoli) != 1:
                return risposta("Indica un solo fascicolo visibile. Puoi usare l’ID oppure il RG con l’ufficio giudiziario.")
            api["id_fascicolo"] = fascicoli[0].id
            valore = fascicoli[0].titolo
        else:
            return risposta(f"Il filtro «{chiave} {valore}» non è disponibile per questa esportazione.")
        campi.append((chiave.capitalize(), valore))

    endpoint = "scadenziario_pdf_export" if elenco == "scadenziario" and formato == "pdf" else f"export_{elenco}_{formato}"
    scheda = _scheda(elenco.capitalize(), [("Formato", formato.upper()), *campi])
    scheda["actions"] = [{"label": f"Scarica {formato.upper()}", "href": url_for(endpoint, **api)}]
    return risposta(f"IUSENTRA genera l’esportazione {formato.upper()} quando apri il collegamento.", scheda)
