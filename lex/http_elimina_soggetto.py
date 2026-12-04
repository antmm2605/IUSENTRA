"""Eliminazione confermata di una scheda soggetto priva di collegamenti."""
from __future__ import annotations

import json
import re
import secrets
import time
from urllib.parse import quote

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .formatting.ui_payloads import direct_answer_payload

_AMBITO = "eliminazione_soggetto"
_ELIMINA = re.compile(r"(?:elimina|cancella) (?:la scheda del |il )?soggetto\s+(.+?)\s*[.!?]?", re.I)
_CONFERMA = re.compile(r"conferma eliminazione soggetto ([a-f0-9]{24})", re.I)


def elimina_soggetto_http_payload(question: str) -> dict | None:
    testo = question.strip()
    comando = _ELIMINA.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo.rstrip(".!?"))
    if not (comando or conferma):
        return None

    from flask import current_app, g, session
    from pct.soggetti import SoggettoConcurrentUpdate, soggetto_revision
    from pct.template_atti_lex_service import normalize_text
    from web.helpers import get_soggetti
    from web.services.clienti_visibilita import cliente_visibile

    def risposta(messaggio: str, blocco: dict | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type=_AMBITO)
        if blocco:
            payload["lex_unified_chat"] = {"engine": "Soggetti e Parti IUSENTRA", "renderer_blocks": [blocco]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("clienti.leggi", "clienti.elimina")):
        return risposta("Il profilo attivo non consente di eliminare soggetti.")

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
        if soggetto_revision(soggetto) != proposta["revisione"]:
            return risposta("La scheda soggetto è cambiata. Riapri la proposta.")
    else:
        chiave = normalize_text(comando[1])
        id_esplicito = chiave.startswith("id ")
        if id_esplicito:
            chiave = chiave.removeprefix("id ")
        candidati = []
        for voce in archivio.tutti():
            valori = (voce.id,) if id_esplicito else (
                voce.id, voce.nome_completo, f"{voce.nome} {voce.cognome}", voce.codice_fiscale, voce.partita_iva,
            )
            riferimenti = {normalize_text(valore) for valore in valori if valore.strip()}
            if chiave and chiave in riferimenti and (not voce.id_cliente or cliente_visibile(voce.id_cliente)):
                candidati.append(voce)
        if len(candidati) != 1:
            return risposta("Indica una sola scheda soggetto tramite nome completo, codice fiscale, partita IVA o ID.")
        soggetto = candidati[0]

    if archivio.fascicoli_con_soggetto(soggetto.id):
        return risposta("Il soggetto è collegato a un fascicolo. Rimuovi prima i collegamenti.")

    if conferma:
        try:
            archivio.elimina_schede([soggetto.id], revisioni={soggetto.id: proposta["revisione"]})
        except SoggettoConcurrentUpdate:
            return risposta("La scheda soggetto è cambiata. Riapri la proposta.")
        except ValueError as exc:
            return risposta(str(exc))
        current_app.extensions["core_runtime"]["audit"](
            "soggetti.elimina", "soggetto", soggetto.id, dettagli=soggetto.nome_completo,
        )
        return risposta(f"Soggetto «{soggetto.nome_completo}» eliminato.")

    nonce = secrets.token_hex(12)
    crea_conferma(_AMBITO, nonce, {
        "utente": str(utente.id), "studio": studio, "creato": time.time(),
        "soggetto": soggetto.id, "revisione": soggetto_revision(soggetto),
    })
    return risposta("Verifica la scheda. La conferma la elimina definitivamente dall’anagrafica.", {
        "type": "client_card", "title": soggetto.nome_completo,
        "fields": [{"label": label, "value": valore} for label, valore in (
            ("ID soggetto", soggetto.id), ("Codice fiscale", soggetto.codice_fiscale),
            ("Partita IVA", soggetto.partita_iva),
        ) if valore],
        "url": f"/soggetti/{quote(str(soggetto.id), safe='')}",
        "actions": [{"label": "Conferma eliminazione soggetto", "kind": "mutation", "requires_confirmation": True,
                     "prompt": f"Conferma eliminazione soggetto {nonce}"}],
    })
