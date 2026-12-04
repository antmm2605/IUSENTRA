"""Eliminazione confermata di schede anagrafiche cliente."""
from __future__ import annotations

import json
import re
import secrets
import time
from urllib.parse import quote

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .formatting.ui_payloads import direct_answer_payload
from .http_modifica_cliente import revisione_cliente

_AMBITO = "eliminazione_anagrafica_cliente"
_SINGOLO = re.compile(r"(?:elimina|cancella) (?:la scheda del |il )?cliente\s+(.+)", re.I)
_MULTIPLO = re.compile(r"(?:elimina|cancella) (?:i )?clienti\s+(.+)", re.I | re.S)
_CONFERMA = re.compile(r"conferma eliminazione anagrafica (?P<ambito>client[ei]) (?P<nonce>[a-f0-9]{24})", re.I)


def elimina_cliente_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".!?")
    singolo = _SINGOLO.fullmatch(testo)
    multiplo = _MULTIPLO.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo)
    if not (singolo or multiplo or conferma):
        return None

    from flask import current_app, g, session
    from pct.clienti import ClienteConFascicoli
    from pct.condivisione import RuoloCondivisione
    from pct.template_atti_lex_service import clienti_per_riferimento, normalize_text
    from web.helpers import get_clienti, get_fascicoli
    from web.services.clienti_eliminazione import (
        MESSAGGIO_VERIFICA_NON_RIUSCITA,
        VerificaFascicoliNonRiuscita, clienti_con_fascicoli,
    )
    from web.services.clienti_visibilita import loader_clienti_visibili

    def risposta(messaggio: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type=_AMBITO)
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Clienti e Anagrafiche IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("clienti.leggi", "clienti.elimina")):
        return risposta("Il profilo attivo non consente di eliminare anagrafiche clienti.")
    studio = session.get("tenant_slug")
    archivio = get_clienti()
    runtime = current_app.extensions.get("core_runtime") or {}
    scrivibile = runtime.get("cliente_accessibile")

    if conferma:
        percorso = percorso_conferma(_AMBITO, conferma["nonce"].casefold())
        scaduta = "La conferma non è più valida. Riapri la proposta."
        try:
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta["utente"] != str(utente.id) or proposta["studio"] != studio
                    or time.time() - proposta["creato"] > TTL):
                return risposta(scaduta)
            revisioni = proposta["revisioni"]
            etichetta = "cliente" if len(revisioni) == 1 else "clienti"
            if conferma["ambito"].casefold() != etichetta:
                return risposta("La conferma non corrisponde al numero di schede della proposta.")
            percorso.unlink()
        except FileNotFoundError:
            return risposta(scaduta)
        ids = list(revisioni)
    elif multiplo:
        richiesti = [
            re.sub(r"^id\s+", "", valore.strip(), flags=re.I)
            for valore in re.split(r"[,;\n]+", multiplo[1])
        ]
        if len(richiesti) < 2 or any(not re.fullmatch(r"[a-z0-9_-]{1,80}", sid, re.I) for sid in richiesti):
            return risposta("Indica almeno due ID cliente distinti, separati da virgole.")
        presenti = archivio.tutti()
        ids = []
        for sid in richiesti:
            esatto = archivio.get(sid)
            candidati = [esatto] if esatto else [voce for voce in presenti if voce.id.casefold() == sid.casefold()]
            if len(candidati) != 1:
                return risposta("Almeno una scheda cliente non è accessibile in scrittura.")
            ids.append(candidati[0].id)
        ids = list(dict.fromkeys(ids))
        if len(ids) < 2:
            return risposta("Indica almeno due ID cliente distinti, separati da virgole.")
    else:
        visibili = loader_clienti_visibili(lambda: archivio)().tutti(stato=None)
        candidati = clienti_per_riferimento(visibili, normalize_text(singolo[1]))
        if len(candidati) != 1:
            return risposta("Indica una sola scheda cliente per ID, codice fiscale o denominazione e partita IVA.")
        ids = [candidati[0].id]

    clienti = [archivio.get(sid) for sid in ids]
    if not callable(scrivibile) or any(
        not cliente or not scrivibile(cliente.id, RuoloCondivisione.SCRITTURA) for cliente in clienti
    ):
        return risposta("Almeno una scheda cliente non è accessibile in scrittura.")
    revisioni_correnti = {cliente.id: revisione_cliente(cliente) for cliente in clienti}
    if conferma and revisioni_correnti != revisioni:
        return risposta("Una scheda cliente è cambiata. Riapri la proposta.")
    try:
        if set(ids) & clienti_con_fascicoli(get_fascicoli):
            return risposta("Almeno un cliente selezionato ha fascicoli collegati, anche archiviati.")
    except VerificaFascicoliNonRiuscita:
        return risposta(MESSAGGIO_VERIFICA_NON_RIUSCITA)

    if conferma:
        try:
            archivio.elimina_schede(ids, verifica_fascicoli=True)
        except ClienteConFascicoli:
            return risposta("Almeno un cliente selezionato ha fascicoli collegati, anche archiviati.")
        except (ValueError, KeyError) as exc:
            return risposta(str(exc))
        for sid in ids:
            runtime["audit"]("clienti.elimina", "cliente", sid, "")
            runtime["sync_pubblica"]("elimina", "clienti", sid)
        return risposta("Scheda cliente eliminata." if len(ids) == 1 else f"{len(ids)} schede cliente eliminate.")

    nonce = secrets.token_hex(12)
    crea_conferma(_AMBITO, nonce, {
        "utente": str(utente.id), "studio": studio, "creato": time.time(), "revisioni": revisioni_correnti,
    })
    blocchi = [{
        "type": "client_card", "title": cliente.nome_completo,
        "url": f"/clienti/{quote(str(cliente.id), safe='')}",
        "fields": [{"label": label, "value": valore} for label, valore in (
            ("ID cliente", cliente.id), ("Codice fiscale", cliente.codice_fiscale), ("Partita IVA", cliente.partita_iva),
        ) if valore],
    } for cliente in clienti]
    etichetta = "cliente" if len(ids) == 1 else "clienti"
    blocchi.append({
        "type": "actions", "title": "Eliminazione anagrafica", "items": [{
            "label": f"Conferma eliminazione anagrafica {etichetta}", "kind": "mutation", "requires_confirmation": True,
            "prompt": f"Conferma eliminazione anagrafica {etichetta} {nonce}",
        }],
    })
    testo = "Verifica la scheda da eliminare definitivamente." if len(ids) == 1 else (
        f"Verifica le {len(ids)} schede da eliminare definitivamente."
    )
    return risposta(testo, blocchi)
