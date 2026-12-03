"""Risoluzione confermata di un conflitto fra IUSENTRA e il calendario esterno."""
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
    r'(?:risolvi|gestisci) (?:il )?conflitto (?:del )?calendario (?:id )?(?P<id>calconf_[a-f0-9]{16})'
    r'(?: (?:con )?(?P<scelta>usa iusentra|usa (?:il )?calendario esterno|ignora|verifica manuale))?', re.I,
)
_CONFERMA = re.compile(r"conferma conflitto calendario ([a-f0-9]{24})", re.I)
_AMBITO = "risolvi_conflitto_calendario"
_SCELTE = {
    "usa iusentra": ("use_local", "Usa IUSENTRA", "Mantieni la voce dello studio e pubblicala sui calendari associati abilitati."),
    "usa calendario esterno": ("use_remote", "Usa calendario esterno", "Applica i dati esterni alla voce registrata in IUSENTRA."),
    "ignora": ("ignore", "Ignora", "Chiudi il conflitto lasciando le voci come sono."),
    "verifica manuale": ("merge_manual", "Segna come verificato", "Chiudi il conflitto dopo aver verificato le due voci."),
}


def risolvi_conflitto_calendario_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".?!")
    richiesta = _RICHIESTA.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo)
    if not (richiesta or conferma):
        return None

    from web.services.react_impostazioni_calendar import proposta_conflitto_calendario, resolve_calendar_conflict

    def risposta(messaggio: str, scheda: dict | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type=_AMBITO)
        if scheda is not None:
            payload["lex_unified_chat"] = {"engine": "Calendari IUSENTRA", "renderer_blocks": [scheda]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("admin.configura"):
        return risposta("Il profilo attivo non consente di risolvere i conflitti del calendario.")

    try:
        if conferma:
            percorso = percorso_conferma(_AMBITO, conferma[1].lower())
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta.get("utente") != str(utente.id) or proposta.get("studio") != session.get("tenant_slug")
                    or time.time() - proposta.get("creato", 0) > TTL):
                return risposta("La conferma non è più valida. Riapri la proposta.")
            percorso.unlink()
            esito = resolve_calendar_conflict(
                proposta["id"], proposta["strategia"], revisione_attesa=proposta["revisione"],
            )
            if not esito.get("ok"):
                return risposta(esito["message"])
            stato = "Ignorato" if proposta["strategia"] == "ignore" else "Risolto"
            scheda = _scheda(proposta["titolo"], [("Stato", stato), ("Scelta", proposta["scelta"])])
            scheda["actions"] = [{"label": "Apri impostazioni calendario", "href": url_for("impostazioni_calendario")}]
            return risposta(f"Conflitto calendario aggiornato. Stato: {stato}.", scheda)

        scelta = (richiesta["scelta"] or "").casefold().replace("usa il ", "usa ")
        strategia, etichetta, effetto = _SCELTE.get(scelta, ("", "", ""))
        identificativo = richiesta["id"].lower()
        conflitto = proposta_conflitto_calendario(identificativo, strategia)
        if not conflitto:
            return risposta("Il conflitto indicato non è aperto nello studio.")
        if strategia == "use_remote" and not conflitto["remoto_applicabile"]:
            return risposta("Il calendario esterno non contiene una voce con data da applicare.")
        if strategia in {"use_local", "use_remote"} and not conflitto["locale_disponibile"]:
            return risposta("La voce in IUSENTRA non è più disponibile. Rivedi il conflitto nelle impostazioni.")
        campi = [
            ("ID conflitto", identificativo), ("Fornitore", conflitto["provider_label"]),
            ("Voce in IUSENTRA", conflitto["local_summary"]["title"]),
            ("Data in IUSENTRA", conflitto["local_summary"]["when"]),
            ("Voce sul calendario", conflitto["remote_summary"]["title"]),
            ("Data sul calendario", conflitto["remote_summary"]["when"]),
        ]
        if not strategia:
            scheda = _scheda(conflitto["conflict_label"], campi)
            scheda["actions"] = [
                {"label": label, "prompt": f"Risolvi il conflitto calendario {identificativo} {comando}"}
                for comando, (opzione, label, _) in _SCELTE.items()
                if opzione != "use_remote" or conflitto["remoto_applicabile"]
            ]
            return risposta("Confronta le due voci e scegli come risolvere il conflitto.", scheda)

        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {"creato": time.time(), "utente": str(utente.id), "studio": session.get("tenant_slug"),
                       "id": identificativo, "titolo": conflitto["conflict_label"], "strategia": strategia,
                       "scelta": etichetta, "revisione": conflitto["revisione"]})
        scheda = _scheda(conflitto["conflict_label"], [*campi, ("Scelta", etichetta), ("Effetto", effetto)])
        scheda["actions"] = [{"label": "Conferma risoluzione conflitto", "kind": "mutation", "requires_confirmation": True,
                             "prompt": f"Conferma conflitto calendario {nonce}"}]
        return risposta("Verifica la scelta prima di confermare la risoluzione.", scheda)
    except FileNotFoundError:
        return risposta("La conferma non è più valida. Riapri la proposta.")
    except Exception:
        current_app.logger.exception("Risoluzione conflitto calendario da Lex non riuscita")
        return risposta("Il gestionale non ha risolto il conflitto del calendario.")
