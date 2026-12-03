"""Registra una ricevuta originale del fascicolo nella sessione della Regia."""
from __future__ import annotations

import json
import re
import secrets
import time
from urllib.parse import quote

from flask import current_app, g, session

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_RICHIESTA = re.compile(
    r'(?:importa|registra) (?:la )?ricevuta (?:del deposito )?regia '
    r'(?P<documento>"[^"\r\n]+"|“[^”\r\n]+”|«[^»\r\n]+»|id [a-z0-9_-]+) '
    r'(?:per la|nella) sessione (?P<deposito>dep_[a-z0-9_-]+) '
    r'(?:come|tipo) (?P<tipo>[a-z_]+) esito (?P<esito>positivo|negativo)'
    r'(?: (?:del|nel) fascicolo (?P<fascicolo>.+?))?', re.I,
)
_CONFERMA = re.compile(r"conferma ricevuta regia ([a-f0-9]{24})", re.I)
_AMBITO = "ricevuta_regia"


def importa_ricevuta_regia_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    testo = question.strip().rstrip(".?!")
    richiesta = _RICHIESTA.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo)
    if not (richiesta or conferma):
        return None

    from pct.practice_engine.models import ReceiptType
    from web.blueprints.api_v1_react import _importa_ricevuta_regia_da_archivio, _revisione_ricevuta_regia
    from web.helpers import get_fascicoli, get_practice_engine

    def risposta(messaggio: str, blocco: dict | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="ricevuta_regia")
        if blocco:
            payload["lex_unified_chat"] = {"engine": "Regia Operativa", "renderer_blocks": [blocco]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("fascicoli.leggi", "fascicoli.scrivi")):
        return risposta("Il profilo attivo non consente di registrare ricevute di deposito.")

    try:
        if conferma:
            percorso = percorso_conferma(_AMBITO, conferma[1].lower())
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta.get("utente") != str(utente.id) or proposta.get("studio") != session.get("tenant_slug")
                    or time.time() - proposta.get("creato", 0) > TTL):
                return risposta("La conferma non è più valida. Riapri la proposta.")
            percorso.unlink()
            fid = proposta["fascicolo"]
            did = proposta["deposito"]
            esito = current_app.make_response(_importa_ricevuta_regia_da_archivio(fid, did, proposta))
            dati = esito.get_json() or {}
            if not dati.get("ok"):
                return risposta(dati.get("errore") or "Il gestionale non ha registrato la ricevuta.")
            ricevuta = dati["receipt"]
            scheda = _scheda(ricevuta["original_name"], [
                ("Sessione", did), ("Tipo", ricevuta["receipt_type"]), ("Stato ricevuta", ricevuta["status"]),
                ("Stato sessione", dati["session"]["status"]), ("Impronta SHA-256", ricevuta["original_hash_sha256"]),
            ])
            base = f"/api/v1/ui/fascicoli/{quote(fid, safe='')}/depositi/{quote(did, safe='')}"
            scheda["actions"] = [{"label": "Scarica la ricevuta originale",
                                  "href": f"{base}/ricevute/{quote(ricevuta['id'], safe='')}/originale"}]
            return risposta("La ricevuta era già registrata." if dati.get("giaRegistrata") else "Ricevuta registrata nella sessione.", scheda)

        tipo = richiesta["tipo"].upper()
        if tipo not in {voce.value for voce in ReceiptType}:
            return risposta("Il tipo di ricevuta indicato non è previsto dalla Regia.")
        fascicoli = fascicoli_per_riferimento(get_fascicoli(), (richiesta["fascicolo"] or "").strip(' “„”«»"'), fascicolo_id)
        if len(fascicoli) != 1:
            return risposta("Indica un solo fascicolo visibile. Puoi usare l’ID oppure il RG con l’ufficio giudiziario.")
        fascicolo = fascicoli[0]
        fid = str(fascicolo.id)
        repo = get_practice_engine()
        deposito = next((s for s in repo.list_deposit_sessions(fid) if s.id.casefold() == richiesta["deposito"].casefold()), None)
        if deposito is None:
            return risposta("La sessione indicata non appartiene al fascicolo.")
        nome = richiesta["documento"].strip(' “„”«»"').casefold()
        if nome.startswith("id "):
            candidati = [doc for doc in fascicolo.documenti if doc.id.casefold() == nome[3:].strip()]
        else:
            candidati = [doc for doc in fascicolo.documenti if nome in {
                doc.nome.casefold(), str(getattr(doc, "nome_originale", "") or "").casefold(),
            }]
        if len(candidati) != 1:
            return risposta("Indica un solo documento del fascicolo. Se il nome è ambiguo, usa l’ID.")
        documento = candidati[0]
        nonce = secrets.token_hex(12)
        positivo = richiesta["esito"].casefold() == "positivo"
        crea_conferma(_AMBITO, nonce, {"creato": time.time(), "utente": str(utente.id), "studio": session.get("tenant_slug"),
                       "fascicolo": fid, "deposito": deposito.id, "documento": documento.id, "tipo": tipo,
                       "positivo": positivo, "revisione": _revisione_ricevuta_regia(deposito, documento)})
        scheda = _scheda(documento.nome, [("Fascicolo", fascicolo.titolo), ("Ufficio giudiziario", fascicolo.tribunale),
                                         ("Registro", fascicolo.rg_completo), ("Sessione", deposito.id), ("Canale", deposito.channel),
                                         ("Tipo dichiarato", tipo), ("Esito dichiarato", "Positivo" if positivo else "Negativo")])
        scheda["actions"] = [{"label": "Conferma registrazione ricevuta", "kind": "mutation", "requires_confirmation": True,
                             "prompt": f"Conferma ricevuta regia {nonce}"}]
        return risposta("Verifica sessione, tipo ed esito riportati sull’originale prima di confermare.", scheda)
    except FileNotFoundError:
        return risposta("La conferma non è più valida. Riapri la proposta.")
    except Exception:
        current_app.logger.exception("Importazione della ricevuta di deposito da Lex non riuscita")
        return risposta("Il gestionale non ha completato la registrazione. Riprova.")
