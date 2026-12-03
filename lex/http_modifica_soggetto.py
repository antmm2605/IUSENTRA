"""Correzione confermata dei campi anagrafici di un soggetto."""
from __future__ import annotations

import json
import re
import secrets
import time
from types import SimpleNamespace
from urllib.parse import quote

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .formatting.ui_payloads import direct_answer_payload
from .http_crea_soggetto import campi_soggetto_da_testo

_AMBITO = "modifica_soggetto"
_MODIFICA = re.compile(
    r"(?:modifica|aggiorna) (?:la scheda del |l['’]anagrafica del )soggetto\s+([^;\n]+)(?:[;\n](.*))?",
    re.I | re.S,
)
_CONFERMA = re.compile(r"conferma modifica scheda soggetto ([a-f0-9]{24})", re.I)
_IDENTITA = ("nome", "cognome", "ragione_sociale", "codice_fiscale", "partita_iva")
_CAMPI_MODIFICABILI = {*_IDENTITA, "data_nascita", "luogo_nascita", "provincia_nascita", "sesso",
                      "forma_giuridica", "rappresentante_legale", "qualifica", "ordine", "numero_iscrizione", "note", "tag"}


def modifica_soggetto_http_payload(question: str) -> dict | None:
    testo = question.strip()
    comando = _MODIFICA.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo.rstrip(".!?"))
    if not (comando or conferma):
        return None

    from flask import current_app, g, session
    from pct.condivisione import RuoloCondivisione
    from pct.soggetti import SoggettoConcurrentUpdate, TipoSoggetto, soggetto_coincide_con_cliente, soggetto_revision
    from pct.template_atti_lex_service import clienti_per_riferimento, normalize_text
    from web.helpers import get_clienti, get_soggetti
    from web.services.clienti_visibilita import cliente_visibile

    def risposta(messaggio: str, blocco: dict | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type=_AMBITO)
        if blocco:
            payload["lex_unified_chat"] = {"engine": "Soggetti e Parti IUSENTRA", "renderer_blocks": [blocco]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("clienti.leggi", "clienti.scrivi")):
        return risposta("Il profilo attivo non consente di modificare soggetti.")

    archivio = get_soggetti()
    studio = session.get("tenant_slug")
    if conferma:
        percorso = percorso_conferma(_AMBITO, conferma[1].casefold())
        scaduta = "La conferma non è più valida. Riapri la proposta."
        try:
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta["utente"] != str(utente.id) or proposta["studio"] != studio
                    or time.time() - proposta["creato"] > TTL):
                return risposta(scaduta)
            percorso.unlink()
        except FileNotFoundError:
            return risposta(scaduta)
        soggetto = archivio.get(proposta["soggetto"])
        if not soggetto or (soggetto.id_cliente and not cliente_visibile(soggetto.id_cliente)):
            return risposta("La scheda soggetto non è più accessibile.")
        revisione = proposta["revisione"]
        if soggetto_revision(soggetto) != revisione:
            return risposta("La scheda soggetto è cambiata. Riapri la proposta.")
        campi = proposta["campi"]
    else:
        formato = "Indica la scheda e separa ogni campo dal precedente con un punto e virgola, ad esempio “Modifica la scheda del soggetto ID ABC123” seguito da “Qualifica Consulente”."
        try:
            campi = campi_soggetto_da_testo(comando[2] or "")
        except ValueError:
            return risposta(formato)
        if not campi or campi.keys() - _CAMPI_MODIFICABILI:
            return risposta(formato + " Puoi modificare dati identificativi, professionali, note o tag.")
        candidati = clienti_per_riferimento(
            [voce for voce in archivio.tutti() if not voce.id_cliente or cliente_visibile(voce.id_cliente)],
            normalize_text(comando[1]),
        )
        if len(candidati) != 1:
            return risposta("Indica una sola scheda soggetto tramite nome completo, codice fiscale, partita IVA o ID.")
        soggetto = candidati[0]
        revisione = soggetto_revision(soggetto)
        if "tag" in campi:
            campi["tag"] = [tag.strip() for tag in campi["tag"].split(",") if tag.strip()]
        campi = {nome: valore for nome, valore in campi.items() if getattr(soggetto, nome) != valore}
        if not campi:
            return risposta("I valori indicati sono già registrati nella scheda.")

    runtime = current_app.extensions.get("core_runtime") or {}
    scrivibile = runtime.get("cliente_accessibile")
    if soggetto.id_cliente and (not callable(scrivibile)
                                or not scrivibile(soggetto.id_cliente, RuoloCondivisione.SCRITTURA)):
        return risposta("Il profilo attivo non consente di modificare questa scheda.")

    if set(campi).intersection(_IDENTITA):
        identita = SimpleNamespace(
            **{nome: campi.get(nome, getattr(soggetto, nome)) for nome in _IDENTITA},
            id_cliente=soggetto.id_cliente,
        )
        individuale = soggetto.tipo in {TipoSoggetto.PERSONA_FISICA, TipoSoggetto.PROFESSIONISTA}
        if (individuale and (not identita.nome or not identita.cognome or identita.ragione_sociale)
                or not individuale and (not identita.ragione_sociale or identita.nome or identita.cognome)):
            return risposta("I dati identificativi non corrispondono al tipo di soggetto registrato.")
        if (soggetto_coincide_con_cliente(identita, get_clienti().tutti())
                or soggetto_coincide_con_cliente(identita, [voce for voce in archivio.tutti() if voce.id != soggetto.id])):
            return risposta("Esiste già una scheda anagrafica compatibile con i nuovi dati. Verifica il nominativo.")

    url = f"/soggetti/{quote(str(soggetto.id), safe='')}"
    if conferma:
        try:
            aggiornata = archivio.aggiorna(soggetto.id, expected_revision=revisione, **campi)
        except (KeyError, SoggettoConcurrentUpdate):
            return risposta("La scheda soggetto è cambiata. Riapri la proposta.")
        current_app.extensions["core_runtime"]["audit"](
            "soggetti.modifica", "soggetto", soggetto.id, dettagli=aggiornata.nome_completo,
        )
        return risposta(f"Scheda soggetto «{aggiornata.nome_completo}» aggiornata.", {
            "type": "client_card", "title": aggiornata.nome_completo, "url": url,
            "fields": [{"label": "ID soggetto", "value": aggiornata.id}],
        })

    nonce = secrets.token_hex(12)
    crea_conferma(_AMBITO, nonce, {
        "utente": str(utente.id), "studio": studio, "creato": time.time(),
        "soggetto": soggetto.id, "revisione": revisione, "campi": campi,
    })
    campi_scheda = [{"label": "ID soggetto", "value": soggetto.id}]
    for nome, valore in campi.items():
        campi_scheda.append({
            "label": nome.replace("_", " ").capitalize(),
            "value": ", ".join(valore) if isinstance(valore, list) else valore,
        })
    return risposta("Verifica i nuovi valori prima di aggiornare la scheda.", {
        "type": "client_card", "title": soggetto.nome_completo, "fields": campi_scheda, "url": url,
        "actions": [{"label": "Conferma modifica scheda soggetto", "kind": "mutation", "requires_confirmation": True,
                     "prompt": f"Conferma modifica scheda soggetto {nonce}"}],
    })
