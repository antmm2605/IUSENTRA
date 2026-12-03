"""Preparazione guidata delle sessioni di deposito della Regia Operativa."""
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
    r"(?:prepara|crea|avvia) (?:(?:una|la|il) )?"
    r"(?:sessione (?:di )?deposito|predeposito|deposito) (?:regia|della regia)"
    r"(?: (?:del|nel|per il) fascicolo (.+?))?", re.I,
)
_CONFERMA = re.compile(r"conferma preparazione regia ([a-f0-9]{24})", re.I)
_AMBITO = "preparazione_deposito_regia"


def prepara_deposito_regia_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    testo = question.strip().rstrip(".?!")
    richiesta = _RICHIESTA.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo)
    if not (richiesta or conferma):
        return None

    from web.blueprints.api_v1_react import _prepara_sessione_regia, _revisione_preparazione_regia
    from web.helpers import get_fascicoli, get_practice_engine

    def risposta(messaggio: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="preparazione_deposito_regia")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Regia Operativa", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("fascicoli.leggi", "fascicoli.scrivi")):
        return risposta("Il profilo attivo non consente di preparare sessioni di deposito.")

    try:
        if conferma:
            percorso = percorso_conferma(_AMBITO, conferma[1].lower())
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta.get("utente") != str(utente.id) or proposta.get("studio") != session.get("tenant_slug")
                    or time.time() - proposta.get("creato", 0) > TTL):
                return risposta("La conferma non è più valida. Riapri la preparazione.")
            percorso.unlink()
            fid = proposta["fascicolo"]
            esito = current_app.make_response(_prepara_sessione_regia(fid, {"revisione_preparazione": proposta["revisione"]}))
            dati = esito.get_json() or {}
            if not dati.get("ok"):
                return risposta(dati.get("errore") or "Il gestionale non ha preparato la sessione.")
            nuova = dati["session"]
            riepilogo = _scheda(proposta["titolo"], [
                ("Sessione di deposito", nuova["id"]), ("Stato", nuova["status"]), ("Predeposito", dati["status"]),
                ("Canale", nuova["channel"]), ("Messaggi del gestionale", " · ".join(nuova["messages"])),
            ])
            base = f"/fascicoli/{quote(fid, safe='')}"
            riepilogo["actions"] = [{"label": "Apri il presidio del fascicolo", "href": f"{base}#presidio-fascicolo"}]
            dettagli = [_scheda(riga["key"], [("Esito", riga.get("status")), ("Dettaglio", riga.get("message")),
                                               ("Prossima azione", riga.get("suggested_action"))])
                        for riga in [*dati["blockers"], *dati["warnings"]]]
            return risposta("Sessione pronta alla verifica finale." if dati["ready"] else "Sessione creata in preparazione.",
                            [riepilogo, *dettagli])

        fascicoli = fascicoli_per_riferimento(get_fascicoli(), (richiesta[1] or "").strip(' “„”«»"'), fascicolo_id)
        if len(fascicoli) != 1:
            return risposta("Indica un solo fascicolo visibile. Puoi usare l’ID oppure il RG con l’ufficio giudiziario.")
        fascicolo = fascicoli[0]
        fid = str(fascicolo.id)
        repo = get_practice_engine()
        profilo = repo.get_profile_snapshot(fid)
        if not profilo:
            return risposta("Conferma prima il profilo procedurale nel presidio del fascicolo.")
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {"creato": time.time(), "utente": str(utente.id), "studio": session.get("tenant_slug"),
                       "fascicolo": fid, "titolo": fascicolo.titolo, "revisione": _revisione_preparazione_regia(repo, fascicolo)})
        scheda = _scheda(fascicolo.titolo, [
            ("Fascicolo", fascicolo.numero), ("Ufficio giudiziario", fascicolo.tribunale), ("Registro", fascicolo.rg_completo),
            ("Profilo", profilo.get("name")), ("Canale", profilo.get("channel")),
            ("Operazione", "Esegue i controlli e crea una sessione di preparazione nel gestionale."),
        ])
        scheda["actions"] = [{"label": "Conferma preparazione", "kind": "mutation", "requires_confirmation": True,
                             "prompt": f"Conferma preparazione regia {nonce}"}]
        return risposta("Verifica il fascicolo e conferma la preparazione.", [scheda])
    except FileNotFoundError:
        return risposta("La conferma non è più valida. Riapri la preparazione.")
    except Exception:
        current_app.logger.exception("Preparazione della sessione di deposito da Lex non riuscita")
        return risposta("Il gestionale non ha completato la preparazione. Riprova.")
