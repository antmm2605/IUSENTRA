"""Lettura e modifica confermata dei controlli automatici del fascicolo."""
from __future__ import annotations

import json
import re
import secrets
import time
from urllib.parse import quote

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload
from .http_archivio_fascicolo_confermato import _AMBITO as AMBITO_FASCICOLO, _revisione
from .http_depositi_portale import _scheda

_AMBITO = "controlli_conformita_fascicolo"
_RICHIESTA = re.compile(
    r"(mostra(?:mi)?|leggi|attiva|disattiva) (?:i )?controlli(?: automatici)? di conformit[àa] del fascicolo (.+?)[.!?]?",
    re.I,
)
_CONFERMA = re.compile(r"conferma controlli conformita fascicolo ([a-f0-9]{24})[.!?]?", re.I)


def controlli_conformita_fascicolo_http_payload(question: str) -> dict | None:
    proposta = _RICHIESTA.fullmatch(question.strip())
    conferma = _CONFERMA.fullmatch(question.strip())
    if not (proposta or conferma):
        return None

    from flask import current_app, g, session
    from pct.sync import FileLock
    from web.helpers import get_fascicoli
    from web.services.permessi_route import utente_ha_permesso

    def risposta(testo, schede=(), azioni=()):
        payload = direct_answer_payload(question, testo, query_type=_AMBITO)
        blocchi = list(schede)
        if azioni:
            blocchi.append({"type": "actions", "items": list(azioni)})
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Fascicoli IUSENTRA", "renderer_blocks": blocchi}
        return payload

    scrittura = bool(conferma or proposta[1].casefold() in {"attiva", "disattiva"})
    if not utente_ha_permesso("fascicoli.leggi") or (scrittura and not utente_ha_permesso("fascicoli.scrivi")):
        return risposta("Il profilo attivo non consente questa operazione sui controlli di conformità.")
    contesto = [str(g.utente_corrente.id), session.get("tenant_slug")]
    try:
        if conferma:
            percorso = percorso_conferma(_AMBITO, conferma[1].casefold())
            try:
                dati = json.loads(percorso.read_text(encoding="utf-8"))
            except FileNotFoundError:
                return risposta("La conferma non è più disponibile.")
            if dati["contesto"] != contesto or time.time() - dati["creato"] > TTL:
                return risposta("La conferma non è valida per la sessione attiva.")
            fid = dati["id"]
            with FileLock(str(percorso_conferma(AMBITO_FASCICOLO, f"fascicolo-{fid}"))):
                if not percorso.exists():
                    return risposta("La conferma non è più disponibile.")
                pratiche = fascicoli_per_riferimento(get_fascicoli(), f"id {fid}")
                if len(pratiche) != 1 or _revisione(pratiche[0]) != dati["revisione"]:
                    return risposta("Il fascicolo è cambiato o non è più visibile. Riapri la proposta.")
                esito = current_app.make_response(
                    current_app.view_functions["toggle_controlli_conformita_fascicolo"](fid, enabled_override=dati["attiva"]),
                )
                risultato = esito.get_json(silent=True) or {}
                if esito.status_code != 200 or risultato.get("enabled") is not dati["attiva"]:
                    return risposta("Il gestionale non ha confermato il nuovo stato dei controlli.")
                percorso.unlink(missing_ok=True)
            return risposta(
                "Controlli automatici attivati." if dati["attiva"] else "Controlli automatici disattivati.",
                azioni=[{"label": "Apri sezione conformità", "href": f"/fascicoli/{quote(fid, safe='')}#sezione-responsabile-conformita"}],
            )

        azione, riferimento = proposta.groups()
        pratiche = fascicoli_per_riferimento(get_fascicoli(), riferimento.strip(' “„”«»"'))
        if len(pratiche) != 1:
            return risposta("Indica un solo fascicolo visibile. Puoi usare l’ID o il numero di RG con anno e ufficio giudiziario.")
        fascicolo = pratiche[0]
        fid = str(fascicolo.id)
        attivi = bool(fascicolo.compliance_controls_enabled)
        scheda = _scheda(fascicolo.titolo, [
            ("ID fascicolo", fid), ("Numero interno", fascicolo.numero),
            ("Controlli automatici", "Attivi" if attivi else "Disattivati"),
        ])
        if not scrittura:
            azioni = [{"label": "Apri sezione conformità", "href": f"/fascicoli/{quote(fid, safe='')}#sezione-responsabile-conformita"}]
            if utente_ha_permesso("fascicoli.scrivi"):
                verbo = "Disattiva" if attivi else "Attiva"
                azioni.append({
                    "label": f"Prepara modifica · {verbo}",
                    "prompt": f"{verbo} i controlli automatici di conformità del fascicolo id {fid}",
                })
            return risposta("Stato dei controlli automatici del fascicolo.", [scheda], azioni)

        attiva = azione.casefold() == "attiva"
        if attivi == attiva:
            return risposta("I controlli sono già nello stato richiesto.", [scheda])
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {
            "contesto": contesto, "creato": time.time(), "id": fid, "revisione": _revisione(fascicolo), "attiva": attiva,
        })
        return risposta(
            "Conferma l’attivazione dei controlli automatici per questo fascicolo."
            if attiva else "Conferma la disattivazione dei controlli automatici per questo fascicolo.",
            [scheda], [{"label": "Conferma modifica controlli", "prompt": f"Conferma controlli conformita fascicolo {nonce}"}],
        )
    except Exception:
        current_app.logger.exception("Operazione Lex sui controlli di conformità non riuscita")
        return risposta("Operazione interrotta. Verifica lo stato dei controlli prima di riprovare.")
