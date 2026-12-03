"""Richiesta e conferma della sincronizzazione del calendario selezionato."""
from __future__ import annotations

import json
import re
import secrets
import time

from flask import current_app, g, session, url_for

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_RICHIESTA = re.compile(
    r'(?:sincronizza|allinea) (?:il |l[’\'])?(?P<tipo>account calendario|profilo calendario|calendario)'
    r' (?P<nome>"[^"\r\n]+"|“[^”\r\n]+”|«[^»\r\n]+»|id [a-z0-9_-]+)', re.I,
)
_CONFERMA = re.compile(r"conferma sincronizzazione calendario ([a-f0-9]{24})", re.I)
_AMBITO = "sincronizza_calendario"


def sincronizza_calendario_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".?!")
    richiesta = _RICHIESTA.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo)
    if not (richiesta or conferma):
        return None

    from pct.template_atti_lex_service import normalize_text
    from web.helpers import get_agenda, get_calendar_sync
    from web.services.react_impostazioni_calendar import (
        destinazioni_sincronizzazione_calendario, sync_calendar_account, sync_calendar_profile,
    )

    def risposta(messaggio: str, scheda: dict | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type=_AMBITO)
        if scheda is not None:
            payload["lex_unified_chat"] = {"engine": "Calendari IUSENTRA", "renderer_blocks": [scheda]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("admin.configura"):
        return risposta("Il profilo attivo non consente di sincronizzare i calendari dello studio.")

    try:
        if conferma:
            percorso = percorso_conferma(_AMBITO, conferma[1].lower())
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta.get("utente") != str(utente.id) or proposta.get("studio") != session.get("tenant_slug")
                    or time.time() - proposta.get("creato", 0) > TTL):
                return risposta("La conferma non è più valida. Riapri la proposta.")
            percorso.unlink()
            if proposta["tipo"] == "ics":
                esito = sync_calendar_profile(
                    profile_id=proposta["id"], get_calendar_sync=get_calendar_sync, get_agenda=get_agenda,
                    revisione_attesa=proposta["revisione"],
                )
                campi = (("Creati", "created"), ("Aggiornati", "updated"), ("Saltati", "skipped"), ("Conflitti", "conflicts"))
            else:
                esito = sync_calendar_account(
                    proposta["account_id"], calendar_id=proposta["id"] if proposta["tipo"] == "collegato" else None,
                    revisione_attesa=proposta["revisione"],
                )
                campi = (("Ricevuti", "pulled"), ("Pubblicati", "pushed"), ("Saltati", "skipped"),
                         ("Errori", "failed"), ("Conflitti", "conflicts"))
            report = esito.get("report")
            if not isinstance(report, dict):
                return risposta(esito["message"])
            scheda = _scheda(proposta["nome"], [(label, report.get(campo, 0)) for label, campo in campi])
            scheda["actions"] = [{"label": "Apri impostazioni calendario", "href": url_for("impostazioni_calendario")}]
            return risposta(esito["message"], scheda)

        tipo = richiesta["tipo"].casefold()
        ammessi = {"account calendario": {"account"}, "profilo calendario": {"ics"}}.get(tipo, {"ics", "collegato"})
        riferimento = richiesta["nome"]
        per_id = riferimento.lower().startswith("id ")
        valore = riferimento[3:].strip().casefold() if per_id else normalize_text(riferimento[1:-1])
        candidati = [voce for voce in destinazioni_sincronizzazione_calendario(get_calendar_sync)
                     if voce["tipo"] in ammessi and valore == (
                         voce["id"].casefold() if per_id else normalize_text(voce["nome"])
                     )]
        if len(candidati) > 1:
            return risposta("Più calendari hanno questo nome. Consulta l’elenco e indica l’ID del calendario.")
        if not candidati:
            return risposta("Il calendario o l’account richiesto non è presente nelle impostazioni dello studio.")
        voce = candidati[0]
        if not voce["attivo"]:
            return risposta("Il calendario è in pausa oppure l’account non ha calendari attivi.")
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {"creato": time.time(), "utente": str(utente.id), "studio": session.get("tenant_slug"),
                       "id": voce["id"], "tipo": voce["tipo"], "nome": voce["nome"],
                       "account_id": voce.get("account_id", ""), "revisione": voce["revisione"]})
        scheda = _scheda(voce["nome"], [
            ("ID", voce["id"]), ("Fornitore", voce.get("fornitore")),
            ("Calendari e direzione" if voce["tipo"] == "account" else "Direzione", " · ".join(voce["direzioni"])),
        ])
        scheda["actions"] = [{"label": "Conferma sincronizzazione calendario", "kind": "mutation", "requires_confirmation": True,
                             "prompt": f"Conferma sincronizzazione calendario {nonce}"}]
        return risposta("Verifica quali calendari saranno sincronizzati e in quale direzione prima di confermare.", scheda)
    except FileNotFoundError:
        return risposta("La conferma non è più valida. Riapri la proposta.")
    except Exception:
        current_app.logger.exception("Sincronizzazione calendario da Lex non riuscita")
        return risposta("Il gestionale non ha completato la sincronizzazione.")
