"""Gestione confermata dello stato e del cestino del fascicolo in Lex."""
from __future__ import annotations

import json
import re
import secrets
import time
from hashlib import sha256
from urllib.parse import quote

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload
from .http_archivio_fascicolo import _DEFINIZIONE
from .http_depositi_portale import _scheda

_AMBITO = "archiviazione_fascicolo_confermata"
_RICHIESTA = re.compile(
    r"(?:(archivia|ripristina|sospendi|riprendi|definisci) in chat|(elimina)(?: in chat)?) (?:il )?fascicolo (.+?)[.!?]?", re.I,
)

_OPERAZIONI = {
    "archivia": ("fascicoli.archivia", "archiviazione", "Fascicolo archiviato con ZIP."),
    "ripristina": ("fascicoli.archivia", "ripristino", "Fascicolo ripristinato nello stato Aperto."),
    "sospendi": ("fascicoli.scrivi", "sospensione", "Fascicolo sospeso."),
    "riprendi": ("fascicoli.scrivi", "ripresa", "Fascicolo riportato nello stato In corso."),
    "definisci": ("fascicoli.scrivi", "definizione", "Fascicolo definito con ZIP."),
    "elimina": ("fascicoli.elimina", "eliminazione", "Fascicolo rimosso dall’elenco."),
}

_CONFERME = "|".join(["gestione archivio", *(operazione[1] for operazione in _OPERAZIONI.values())])
_CONFERMA = re.compile(
    r"conferma (?P<azione>" + _CONFERME + r") fascicolo (?P<nonce>[a-f0-9]{24})[.!?]?", re.I,
)


def _revisione(fascicolo) -> str:
    return sha256(json.dumps(fascicolo.to_dict(), sort_keys=True, default=str).encode("utf-8")).hexdigest()


def archivio_fascicolo_confermato_http_payload(question: str) -> dict | None:
    proposta = _RICHIESTA.fullmatch(question.strip())
    conferma = _CONFERMA.fullmatch(question.strip())
    if not (proposta or conferma):
        return None

    from flask import current_app, g, session
    from pct.fascicoli import StatoFascicolo
    from pct.sync import FileLock
    from web.helpers import get_fascicoli
    from web.services.permessi_route import utente_ha_permesso
    from web.services.react_fascicoli_cache import clear_react_fascicoli_list_cache

    def risposta(testo, schede=(), azioni=()):
        payload = direct_answer_payload(question, testo, query_type=_AMBITO)
        blocchi = list(schede)
        if azioni:
            blocchi.append({"type": "actions", "items": list(azioni)})
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Fascicoli IUSENTRA", "renderer_blocks": blocchi}
        return payload

    if not utente_ha_permesso("fascicoli.leggi"):
        return risposta("Il profilo attivo non consente di consultare il fascicolo.")
    utente = g.utente_corrente
    contesto = [str(utente.id), session.get("tenant_slug")]
    try:
        if conferma:
            percorso = percorso_conferma(_AMBITO, conferma["nonce"].casefold())
            try:
                dati = json.loads(percorso.read_text(encoding="utf-8"))
            except FileNotFoundError:
                return risposta("La conferma non è più disponibile.")
            if dati["contesto"] != contesto or time.time() - dati["creato"] > TTL:
                return risposta("La conferma non è valida per la sessione attiva.")
            if conferma["azione"].casefold() != dati.get("conferma", "gestione archivio"):
                return risposta("La conferma non corrisponde all’azione proposta.")
            azione = dati.get("azione") or ("archivia" if dati.get("archivia") else "ripristina")
            permesso, _, messaggio = _OPERAZIONI[azione]
            if not utente_ha_permesso(permesso):
                return risposta("Il profilo attivo non consente questa modifica di stato del fascicolo.")
            fid = dati["id"]
            lock = percorso_conferma(_AMBITO, f"fascicolo-{fid}")
            with FileLock(str(lock)):
                if not percorso.exists():
                    return risposta("La conferma non è più disponibile.")
                gestore = get_fascicoli()
                pratiche = fascicoli_per_riferimento(gestore, f"id {fid}")
                if len(pratiche) != 1 or _revisione(pratiche[0]) != dati["revisione"]:
                    return risposta("Il fascicolo è cambiato o non è più visibile. Riapri la proposta.")
                if azione == "elimina":
                    esito = current_app.make_response(
                        current_app.view_functions["elimina_fascicolo"](fid, risposta_json=True),
                    )
                    campi_esito = esito.get_json(silent=True) or {}
                    if esito.status_code != 200 or not campi_esito.get("ok"):
                        return risposta("Il gestionale non ha confermato l’eliminazione del fascicolo.")
                    percorso.unlink(missing_ok=True)
                    return risposta(messaggio, azioni=[{"label": "Apri elenco fascicoli", "href": "/fascicoli"}])
                autore = utente.nome_completo or utente.username
                try:
                    if azione == "archivia":
                        aggiornato = gestore.archivia(fid, crea_zip=True, avvocato=autore)
                    elif azione == "ripristina":
                        aggiornato = gestore.ripristina_da_archivio(fid, avvocato=autore)
                    elif azione == "definisci":
                        aggiornato = gestore.definisci(fid, avvocato=autore, **dati["definizione"])
                    else:
                        stato = StatoFascicolo.SOSPESO if azione == "sospendi" else StatoFascicolo.IN_CORSO
                        aggiornato = gestore.cambia_stato(fid, stato, avvocato=autore)
                except (KeyError, ValueError):
                    return risposta("Il gestionale non ha applicato il cambio di stato.")
                percorso.unlink(missing_ok=True)
                clear_react_fascicoli_list_cache()
                current_app.extensions["core_runtime"]["audit"](
                    f"fascicoli.{azione}", "fascicolo", fid, dettagli="Azione confermata in Lex.",
                )
            url_fascicolo = f"/fascicoli/{quote(fid, safe='')}"
            azioni = [{"label": "Apri fascicolo", "href": url_fascicolo}]
            if azione in {"archivia", "definisci"} and aggiornato.archivio and aggiornato.archivio.percorso_zip:
                azioni.extend([
                    {"label": "Scarica ZIP fascicolo", "href": f"{url_fascicolo}/archivio/scarica"},
                    {"label": "Mostra indice ZIP", "prompt": f"Mostra il contenuto dello ZIP del fascicolo id {fid}"},
                ])
            return risposta(
                messaggio,
                [_scheda(aggiornato.titolo, [("Numero interno", aggiornato.numero), ("Stato", aggiornato.stato.value)])],
                azioni,
            )

        stato_proposto, eliminazione, riferimento = proposta.groups()
        azione = (stato_proposto or eliminazione).casefold()
        permesso, etichetta, _ = _OPERAZIONI[azione]
        if not utente_ha_permesso(permesso):
            return risposta("Il profilo attivo non consente questa modifica di stato del fascicolo.")
        definizione = {}
        if azione == "definisci":
            esito = _DEFINIZIONE.fullmatch(riferimento)
            if esito is None:
                return risposta("Indica l’esito finale tra virgolette. Motivo e note sono facoltativi.")
            riferimento = esito["riferimento"]
            definizione = {campo: esito[campo][1:-1].strip() for campo in ("esito_finale", "motivo", "note") if esito[campo]}
            if not definizione.get("esito_finale") or any(len(valore) > 500 for valore in definizione.values()):
                return risposta("Indica un esito finale e usa al massimo 500 caratteri per campo.")
        pratiche = fascicoli_per_riferimento(get_fascicoli(), riferimento.strip(' “„”«»"'))
        if len(pratiche) != 1:
            return risposta("Indica un solo fascicolo visibile. Puoi usare l’ID o il numero di RG con anno e ufficio giudiziario.")
        fascicolo = pratiche[0]
        stato = fascicolo.stato
        if azione == "ripristina" and stato != StatoFascicolo.ARCHIVIATO:
            return risposta("Il fascicolo non è archiviato.")
        if azione not in {"ripristina", "elimina"} and stato == StatoFascicolo.ARCHIVIATO:
            return risposta("Il fascicolo è già archiviato.")
        if (
            azione == "sospendi" and stato not in {StatoFascicolo.APERTO, StatoFascicolo.IN_CORSO}
            or azione == "riprendi" and stato != StatoFascicolo.SOSPESO
        ):
            return risposta("Lo stato attuale del fascicolo non consente l’operazione richiesta.")
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {
            "contesto": contesto, "creato": time.time(), "id": str(fascicolo.id),
            "revisione": _revisione(fascicolo), "azione": azione, "definizione": definizione, "conferma": etichetta,
        })
        messaggio = {
            "archivia": "Conferma per archiviare il fascicolo con lo ZIP del gestionale.",
            "ripristina": "Conferma per ripristinare il fascicolo nello stato Aperto.",
            "definisci": "Conferma per definire il fascicolo e creare lo ZIP del gestionale.",
            "elimina": "Conferma per rimuovere il fascicolo dall’elenco. Il gestionale conserva scheda e documenti per il recupero manuale.",
        }.get(azione, f"Verifica i dati prima di confermare la {etichetta}.")
        campi = [
            ("ID fascicolo", fascicolo.id), ("Numero interno", fascicolo.numero),
            ("RG", fascicolo.rg_completo), ("Ufficio giudiziario", fascicolo.tribunale), ("Stato", fascicolo.stato.value),
        ]
        campi.extend((label, definizione.get(campo)) for campo, label in (
            ("esito_finale", "Esito finale"), ("motivo", "Motivo"), ("note", "Note"),
        ))
        return risposta(messaggio, [_scheda(fascicolo.titolo, campi)], [{
            "label": f"Conferma {etichetta}", "prompt": f"Conferma {etichetta} fascicolo {nonce}",
            "kind": "mutation", "requires_confirmation": True,
        }])
    except Exception:
        current_app.logger.exception("Operazione Lex sull’archivio fascicoli non riuscita")
        return risposta("Operazione interrotta. Verifica lo stato del fascicolo prima di riprovare.")
