"""Eliminazione confermata di più schede soggetto selezionate per ID."""
from __future__ import annotations

import json
import re
import secrets
import time
from urllib.parse import quote

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .formatting.ui_payloads import direct_answer_payload

_AMBITO = "eliminazione_multipla_soggetti"
_ELIMINA = re.compile(r"(?:elimina|cancella) (?:i )?soggetti\s+(.+)", re.I | re.S)
_CONFERMA = re.compile(r"conferma eliminazione multipla soggetti ([a-f0-9]{24})", re.I)


def elimina_soggetti_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".!?")
    comando = _ELIMINA.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo)
    if not (comando or conferma):
        return None

    from flask import current_app, g, session
    from pct.soggetti import SoggettoConcurrentUpdate, soggetto_revision
    from web.helpers import get_soggetti
    from web.services.clienti_visibilita import cliente_visibile

    def risposta(messaggio: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type=_AMBITO)
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Soggetti e Parti IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("clienti.leggi", "clienti.elimina")):
        return risposta("Il profilo attivo non consente di eliminare soggetti.")

    studio = session.get("tenant_slug")
    archivio = get_soggetti()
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
        revisioni = proposta["revisioni"]
        ids = list(revisioni)
    else:
        ids = list(dict.fromkeys(
            re.sub(r"^id\s+", "", valore.strip(), flags=re.I)
            for valore in re.split(r"[,;\n]+", comando[1])
        ))
        if len(ids) < 2 or any(not re.fullmatch(r"[a-z0-9_-]{1,80}", sid, re.I) for sid in ids):
            return risposta("Indica almeno due ID soggetto distinti, separati da virgole.")

    soggetti = [archivio.get(sid) for sid in ids]
    if any(not voce or (voce.id_cliente and not cliente_visibile(voce.id_cliente)) for voce in soggetti):
        return risposta("Almeno una scheda della selezione non è accessibile. Verifica gli ID.")
    if any(archivio.fascicoli_con_soggetto(voce.id) for voce in soggetti):
        return risposta("La selezione contiene un soggetto collegato a un fascicolo. Rimuovi prima il collegamento.")

    if conferma:
        try:
            archivio.elimina_schede(ids, revisioni=revisioni)
        except SoggettoConcurrentUpdate:
            return risposta("Una scheda è cambiata. Riapri la proposta.")
        except ValueError as exc:
            return risposta(str(exc))
        audit = current_app.extensions["core_runtime"]["audit"]
        for voce in soggetti:
            audit("soggetti.elimina", "soggetto", voce.id, dettagli=voce.nome_completo)
        return risposta(f"{len(ids)} schede soggetto eliminate.")

    nonce = secrets.token_hex(12)
    crea_conferma(_AMBITO, nonce, {
        "utente": str(utente.id), "studio": studio, "creato": time.time(),
        "revisioni": {voce.id: soggetto_revision(voce) for voce in soggetti},
    })
    blocchi = [{
        "type": "client_card", "title": voce.nome_completo, "url": f"/soggetti/{quote(str(voce.id), safe='')}",
        "fields": [{"label": "ID soggetto", "value": voce.id}],
    } for voce in soggetti]
    blocchi.append({
        "type": "actions", "title": "Eliminazione multipla", "items": [{
            "label": "Conferma eliminazione multipla soggetti", "kind": "mutation", "requires_confirmation": True,
            "prompt": f"Conferma eliminazione multipla soggetti {nonce}",
        }],
    })
    return risposta(f"Verifica le {len(ids)} schede selezionate. La conferma le elimina definitivamente.", blocchi)
