"""Rinomina il documento esatto tramite il comando nativo del fascicolo."""
from __future__ import annotations

import json
import re
import secrets
import time

from flask import current_app, g, session

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_QUOTATO = r'(?:"[^"\r\n]+"|“[^”\r\n]+”|«[^»\r\n]+»)'
_RICHIESTA = re.compile(
    rf'rinomina (?:il )?documento (?P<nome>{_QUOTATO}|id [a-z0-9_-]+) '
    rf'(?:in|come) (?P<nuovo>{_QUOTATO})(?: (?:del|nel) fascicolo (?P<fascicolo>.+?))?', re.I,
)
_CONFERMA = re.compile(r"conferma rinomina documento ([a-f0-9]{24})", re.I)
_AMBITO = "rinomina_documento"


def rinomina_documento_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    testo = question.strip().rstrip(".?!")
    richiesta = _RICHIESTA.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo)
    if not (richiesta or conferma):
        return None

    from pct.fascicoli import _normalizza_nome_documento, revisione_rinomina_documento
    from web.helpers import get_fascicoli

    def risposta(messaggio: str, scheda: dict | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="rinomina_documento")
        if scheda:
            payload["lex_unified_chat"] = {"engine": "Documenti e atti", "renderer_blocks": [scheda]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("fascicoli.leggi", "fascicoli.scrivi")):
        return risposta("Il profilo attivo non consente di rinominare i documenti del fascicolo.")

    try:
        if conferma:
            percorso = percorso_conferma(_AMBITO, conferma[1].lower())
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta.get("utente") != str(utente.id) or proposta.get("studio") != session.get("tenant_slug")
                    or time.time() - proposta.get("creato", 0) > TTL):
                return risposta("La conferma non è più valida. Riapri la proposta.")
            percorso.unlink()
            esito = current_app.make_response(current_app.view_functions["rinomina_documento"](
                proposta["fascicolo"], proposta["documento"], proposta=proposta,
            ))
            dati = esito.get_json() or {}
            if not dati.get("ok"):
                return risposta(dati.get("messaggio") or "Il gestionale non ha rinominato il documento.")
            scheda = _scheda(dati["nome_file"], [("Nome precedente", proposta["revisione"][0])])
            scheda["actions"] = [{"label": "Apri Documenti e atti", "href": dati["redirect_url"]}]
            return risposta(dati["messaggio"], scheda)

        fascicoli = fascicoli_per_riferimento(get_fascicoli(), (richiesta["fascicolo"] or "").strip(' “„”«»"'), fascicolo_id)
        if len(fascicoli) != 1:
            return risposta("Indica un solo fascicolo visibile. Puoi usare l’ID oppure il RG con l’ufficio giudiziario.")
        fascicolo = fascicoli[0]
        nome = richiesta["nome"].strip(' “„”«»"').casefold()
        if nome.startswith("id "):
            candidati = [d for d in fascicolo.documenti if d.id.casefold() == nome[3:].strip()]
        else:
            candidati = [d for d in fascicolo.documenti if nome in {
                d.nome.casefold(), str(d.nome_originale or "").casefold(), str(getattr(d, "nome_portale", "") or "").casefold(),
            }]
        if len(candidati) != 1:
            return risposta("Indica un solo documento presente nel fascicolo. Se il nome è ambiguo, usa l’ID.")
        doc = candidati[0]
        nuovo = _normalizza_nome_documento(richiesta["nuovo"].strip(' “„”«»"'), doc.nome)
        if nuovo == doc.nome:
            return risposta("Il documento ha già questo nome.")
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {"creato": time.time(), "utente": str(utente.id), "studio": session.get("tenant_slug"),
                       "fascicolo": str(fascicolo.id), "documento": str(doc.id), "nome_file": nuovo,
                       "revisione": revisione_rinomina_documento(doc)})
        scheda = _scheda("Rinomina documento", [("Fascicolo", fascicolo.titolo), ("Nome attuale", doc.nome), ("Nuovo nome", nuovo)])
        scheda["actions"] = [{"label": "Conferma rinomina", "kind": "mutation", "requires_confirmation": True,
                             "prompt": f"Conferma rinomina documento {nonce}"}]
        return risposta("Verifica il nuovo nome e conferma la rinomina.", scheda)
    except FileNotFoundError:
        return risposta("La conferma non è più valida. Riapri la proposta.")
    except ValueError as exc:
        return risposta(str(exc))
    except Exception:
        current_app.logger.exception("Rinomina documento da Lex non riuscita")
        return risposta("Il gestionale non ha completato la rinomina. Riprova.")
