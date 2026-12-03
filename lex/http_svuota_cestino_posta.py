"""Anteprima e conferma dello svuotamento di una singola casella dello studio."""
from __future__ import annotations

import json
import re
import secrets
import time

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_AMBITO = "svuota_cestino_posta"
_RICHIESTA = re.compile(
    r"svuota (?:il )?cestino (?:della |dell[’']|di )?(PEC|e-?mail ordinaria|posta ordinaria)[.!?]?", re.I,
)
_CONFERMA = re.compile(r"conferma svuotamento cestino posta ([a-f0-9]{24})[.!?]?", re.I)


def svuota_cestino_posta_http_payload(question: str) -> dict | None:
    proposta = _RICHIESTA.fullmatch(question.strip())
    conferma = _CONFERMA.fullmatch(question.strip())
    if not (proposta or conferma):
        return None

    from flask import current_app, g, session
    from pct.sync import FileLock
    from web.blueprints import email_client, email_ordinaria
    from web.services.permessi_route import utente_ha_permesso

    caselle = {
        "pec": ("PEC", "/email/?cartella=CESTINO", email_client._get_gestore),
        "ordinaria": ("Email ordinaria", "/email-ordinaria/?cartella=CESTINO", email_ordinaria._get_gestore),
    }

    def risposta(testo, schede=(), azioni=()):
        payload = direct_answer_payload(question, testo, query_type=_AMBITO)
        blocchi = list(schede)
        if azioni:
            blocchi.append({"type": "actions", "items": list(azioni)})
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Comunicazioni IUSENTRA", "renderer_blocks": blocchi}
        return payload

    if not all(utente_ha_permesso(permesso) for permesso in ("messaggi.leggi", "admin.configura")):
        return risposta("Il profilo attivo non consente di svuotare il cestino della posta.")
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
            canale = dati["canale"]
            nome, href, carica = caselle[canale]
            with FileLock(str(percorso.with_name(canale))):
                if not percorso.exists():
                    return risposta("La conferma non è più disponibile.")
                try:
                    rimossi = carica().svuota_cestino(ids_attesi=dati["messaggi"])
                except ValueError as exc:
                    return risposta(str(exc))
                percorso.unlink(missing_ok=True)
                current_app.extensions["core_runtime"]["audit"](
                    "posta.svuota_cestino", "casella", canale, dettagli=f"Messaggi rimossi: {rimossi}",
                )
            return risposta(f"Cestino {nome} svuotato. Messaggi eliminati: {rimossi}.", azioni=[
                {"label": f"Apri cestino {nome}", "href": href},
            ])

        canale = "pec" if proposta[1].casefold() == "pec" else "ordinaria"
        nome, href, carica = caselle[canale]
        messaggi = carica().ids_nel_cestino()
        if not messaggi:
            return risposta(f"Il cestino {nome} è vuoto.")
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {
            "contesto": contesto, "creato": time.time(), "canale": canale, "messaggi": messaggi,
        })
        quantita = f"{len(messaggi)} messaggi" if len(messaggi) != 1 else "1 messaggio"
        return risposta(f"Conferma l’eliminazione definitiva di {quantita} dal cestino {nome}.", [
            _scheda(f"Cestino {nome}", [("Messaggi nel cestino", str(len(messaggi)))]),
        ], [
            {"label": f"Apri cestino {nome}", "href": href},
            {"label": "Conferma eliminazione definitiva", "prompt": f"Conferma svuotamento cestino posta {nonce}"},
        ])
    except Exception:
        current_app.logger.exception("Operazione Lex sul cestino della posta non riuscita")
        return risposta("Operazione interrotta. Verifica lo stato del cestino prima di riprovare.")
