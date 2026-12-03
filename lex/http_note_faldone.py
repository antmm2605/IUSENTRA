"""Lettura e aggiornamento confermato delle note del faldone cliente."""
from __future__ import annotations

import json
import re
import secrets
import time
from urllib.parse import quote

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .formatting.ui_payloads import direct_answer_payload

_AMBITO = "nota_faldone_cliente"
_LEGGI = re.compile(
    r"(?:elenca(?:mi)?|mostra(?:mi)?|leggi(?:mi)?) (?:le )?note del faldone del cliente\s+(.+)", re.I,
)
_SCRIVI = re.compile(
    r'(?:aggiorna|imposta|sostituisci) (?:la )?nota (?:della sezione (.+?) )?del faldone del cliente'
    r'\s+(.+?)\s+a\s+[«“"](.*)[»”"]\s*[.!?]?', re.I | re.S,
)
_CONFERMA = re.compile(r"conferma aggiornamento nota faldone ([a-f0-9]{24})", re.I)


def note_faldone_http_payload(question: str) -> dict | None:
    testo = question.strip()
    lettura = _LEGGI.fullmatch(testo.rstrip(".!?"))
    scrittura = _SCRIVI.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo.rstrip(".!?"))
    if not (lettura or scrittura or conferma):
        return None

    from flask import current_app, g, session
    from pct.condivisione import RuoloCondivisione
    from pct.template_atti_lex_service import clienti_per_riferimento, normalize_text
    from web.helpers import get_clienti
    from web.services.clienti_faldone_runtime import (
        NoteFaldoneConcorrenti, aggiorna_nota_faldone, carica_note_faldone, percorso_note_faldone, revisione_note_faldone,
    )
    from web.services.clienti_visibilita import loader_clienti_visibili
    from web.services.tenant_paths import TenantDataPathError

    def risposta(messaggio: str, blocco: dict | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type=_AMBITO)
        if blocco:
            payload["lex_unified_chat"] = {"engine": "Faldone cliente IUSENTRA", "renderer_blocks": [blocco]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("clienti.leggi"):
        return risposta("Il profilo attivo non consente di consultare il faldone.")
    if not lettura and not utente.ha_permesso("clienti.scrivi"):
        return risposta("Il profilo attivo non consente di aggiornare le note del faldone.")

    archivio = get_clienti()
    studio = session.get("tenant_slug")
    runtime = current_app.extensions.get("core_runtime") or {}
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
        cliente = archivio.get(proposta["cliente"])
    else:
        riferimento = lettura[1] if lettura else scrittura[2]
        visibili = loader_clienti_visibili(lambda: archivio)().tutti(stato=None)
        candidati = clienti_per_riferimento(visibili, normalize_text(riferimento))
        if len(candidati) != 1:
            return risposta("Indica una sola scheda cliente per ID, codice fiscale o denominazione e partita IVA.")
        cliente = candidati[0]
    if not cliente:
        return risposta("La scheda cliente non è più accessibile.")
    accessibile = runtime.get("cliente_accessibile")
    permesso = RuoloCondivisione.LETTURA if lettura else RuoloCondivisione.SCRITTURA
    if not callable(accessibile) or not accessibile(cliente.id, permesso):
        return risposta("Il profilo attivo non consente questa operazione sul faldone indicato.")

    try:
        percorso_note = percorso_note_faldone()
        note = carica_note_faldone(percorso_note, cliente.id)
    except (OSError, ValueError, TenantDataPathError):
        return risposta("Le note del faldone non sono disponibili. Riprova tra poco.")

    url = f"/clienti/{quote(str(cliente.id), safe='')}/faldone"
    if lettura:
        campi = [{"label": sezione, "value": valore} for sezione, valore in note.items()
                 if not sezione.startswith("_") and isinstance(valore, str) and valore]
        if not campi:
            return risposta("Il faldone del cliente non contiene note.")
        campi.extend({"label": label, "value": note[chiave]} for chiave, label in (
            ("_modificato_il", "Ultimo aggiornamento"), ("_modificato_da", "Autore aggiornamento"),
        ) if note.get(chiave))
        return risposta(f"Note del faldone di «{cliente.nome_completo}».", {
            "type": "client_card", "title": cliente.nome_completo, "url": url, "fields": campi,
        })

    revisione = revisione_note_faldone(note)
    if conferma:
        if revisione != proposta["revisione"]:
            return risposta("Le note del faldone sono cambiate. Riapri la proposta.")
        sezione, nuova_nota = proposta["sezione"], proposta["testo"]
        try:
            aggiorna_nota_faldone(percorso_note, cliente.id, sezione, nuova_nota, utente.username, revisione=revisione)
        except NoteFaldoneConcorrenti as exc:
            return risposta(str(exc))
        except (OSError, ValueError):
            return risposta("La nota non è stata salvata. Riapri la proposta.")
        runtime["audit"]("faldone.note", "cliente", cliente.id, dettagli=f"sezione={sezione}")
        return risposta(f"Nota della sezione «{sezione}» aggiornata nel faldone di «{cliente.nome_completo}».")

    sezione = (scrittura[1] or "generale").strip()
    if not re.fullmatch(r"[\w][\w .-]{0,79}", sezione) or sezione.startswith("_"):
        return risposta("Indica una sezione valida del faldone.")
    sezioni = [chiave for chiave in note if not chiave.startswith("_") and normalize_text(chiave) == normalize_text(sezione)]
    if len(sezioni) > 1:
        return risposta("Più sezioni corrispondono. Apri il faldone per verificare il nome esatto.")
    sezione = sezioni[0] if sezioni else sezione
    nuova_nota = scrittura[3].strip()
    if note.get(sezione, "") == nuova_nota:
        return risposta("Il testo indicato è già registrato nella sezione.")
    nonce = secrets.token_hex(12)
    crea_conferma(_AMBITO, nonce, {
        "utente": str(utente.id), "studio": studio, "creato": time.time(),
        "cliente": cliente.id, "revisione": revisione, "sezione": sezione, "testo": nuova_nota,
    })
    return risposta("Verifica il testo prima di salvare la nota nel faldone.", {
        "type": "client_card", "title": cliente.nome_completo, "subtitle": sezione, "url": url,
        "fields": [{"label": "Nuova nota", "value": nuova_nota or "Nota vuota"}],
        "actions": [{"label": "Conferma aggiornamento nota faldone", "kind": "mutation", "requires_confirmation": True,
                     "prompt": f"Conferma aggiornamento nota faldone {nonce}"}],
    })
