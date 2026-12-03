"""Accesso guidato alle operazioni native del repertorio giudiziario."""
from __future__ import annotations

import json
import re
import secrets
import time

from flask import current_app, g, session

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_COMANDI = (
    (re.compile(r"aggiorna (?:l['’]elenco (?:degli )?)?uffici giudiziari", re.I),
     "aggiornamento", "Aggiorna elenco uffici"),
    (re.compile(r"(?:verifica|esegui (?:la )?verifica(?: delle)?) (?:le )?variazioni (?:degli )?uffici giudiziari", re.I),
     "variazioni", "Avvia la verifica delle variazioni"),
    (re.compile(r"(?:sincronizza|esegui (?:il )?sync(?: degli)?) (?:gli )?uffici giudiziari", re.I),
     "sync", "Avvia la sincronizzazione multi-sorgente"),
)
_CONFERMA = re.compile(r"conferma operazione uffici (aggiornamento|variazioni|sync) ([a-f0-9]{24})", re.I)
_STORICO_SYNC = re.compile(
    r"(?:mostra(?:mi)?|leggi|consulta) (?:il |l['’]ultimo )?report (?:di )?"
    r"(?:sync|sincronizzazione) (?:degli )?uffici giudiziari", re.I,
)
def _stato_operazione(dati: dict) -> list:
    stato = dati.get("stato") or {}
    return [
        ("Esito", "Completata" if dati.get("ok") else "Non completata"),
        ("Dettaglio", dati.get("messaggio") or dati.get("errore")),
        ("Fonte", dati.get("sorgente") or stato.get("sorgente")), ("Modalità di verifica", dati.get("modalita")),
        ("Ultimo aggiornamento", stato.get("aggiornato_il")), ("Verifica del", dati.get("verificato_il")),
        ("Sincronizzazione del", dati.get("sync_il")), ("Variazioni", dati.get("n_variazioni")),
        ("Uffici nell’elenco", dati.get("n_totale_post", stato.get("n_uffici"))),
        ("Nuovi uffici", dati.get("n_nuovi")), ("PEC aggiornate", dati.get("n_pec_aggiornate")),
    ]


def operazioni_uffici_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".?!")
    richiesta = next(((codice, titolo) for regex, codice, titolo in _COMANDI if regex.fullmatch(testo)), None)
    conferma = _CONFERMA.fullmatch(testo)
    storico = _STORICO_SYNC.fullmatch(testo)
    if not (richiesta or conferma or storico):
        return None

    def risposta(messaggio: str, blocco: dict | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="operazioni_uffici")
        if blocco:
            payload["lex_unified_chat"] = {"engine": "Tribunali / PEC", "renderer_blocks": [blocco]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("utenti.leggi"):
        return risposta("Il profilo attivo non consente questa operazione sul repertorio.")

    if richiesta:
        codice, titolo = richiesta
        nonce = secrets.token_hex(12)
        try:
            crea_conferma("operazioni_uffici", nonce, {"codice": codice, "creato": time.time(),
                                   "utente": str(utente.id), "studio": session.get("tenant_slug")})
        except OSError:
            current_app.logger.exception("Conferma operazione uffici non registrata")
            return risposta("Il gestionale non ha potuto preparare la conferma.")
        scheda = _scheda(titolo, [("Sorgenti", "Fonti configurate nel gestionale")])
        scheda["actions"] = [{"kind": "mutation", "label": "Conferma e avvia",
                             "requires_confirmation": True, "prompt": f"Conferma operazione uffici {codice} {nonce}"}]
        return risposta("Conferma per avviare l’operazione del gestionale.", scheda)

    if storico:
        codice = "sync"
        handler = current_app.view_functions["api_uffici_sync_report"]
        titolo = "Ultimo report di sincronizzazione uffici"
    else:
        codice, nonce = conferma.groups()
        percorso = percorso_conferma("operazioni_uffici", nonce.lower())
        try:
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta.get("codice") != codice.lower() or proposta.get("utente") != str(utente.id)
                    or proposta.get("studio") != session.get("tenant_slug")
                    or time.time() - proposta.get("creato", 0) > TTL):
                return risposta("La conferma non è più valida. Richiedi di nuovo l’operazione.")
            percorso.unlink()
        except FileNotFoundError:
            return risposta("La conferma non è più valida. Richiedi di nuovo l’operazione.")
        except (OSError, ValueError):
            current_app.logger.exception("Conferma operazione uffici non acquisita")
            return risposta("Il gestionale non ha potuto acquisire la conferma.")
        codice = codice.lower()
        titolo = next(titolo for _, chiave, titolo in _COMANDI if chiave == codice)
        handler = {
            "aggiornamento": current_app.extensions["uffici_aggiorna_repertorio"],
            "variazioni": current_app.view_functions["api_uffici_variazioni_esegui"],
            "sync": current_app.view_functions["api_uffici_sync_esegui"],
        }[codice]

    risposta_nativa = current_app.make_response(handler())
    dati = risposta_nativa.get_json() or {}
    scheda = _scheda(titolo, _stato_operazione(dati))
    href = {"sync": "/api/uffici/sync/report", "variazioni": "/api/uffici/variazioni", "aggiornamento": "/tribunali"}
    scheda["actions"] = [{"label": "Apri il risultato nel gestionale", "href": href[codice]}]
    if dati.get("ok"):
        messaggio = "Report di sincronizzazione registrato." if storico else "Operazione completata dal gestionale."
    else:
        messaggio = dati.get("messaggio") or dati.get("errore") or "Il gestionale non ha completato l’operazione."
    return risposta(messaggio, scheda)
