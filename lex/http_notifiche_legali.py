"""Consultazione e operazioni sui presìdi di notifica del fascicolo."""
from __future__ import annotations

import json
import logging
import re
import secrets
import time
from functools import cache
from urllib.parse import urlencode

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload

_LOG = logging.getLogger(__name__)
_RICHIESTA = re.compile(
    r"\s*(?:mostra(?:mi)?|elenca(?:mi)?|leggi|quali sono|qual [èe])\s+"
    r"(?:(?:lo\s+)?stato\s+delle\s+|(?:i|le|il)\s+)?"
    r"(?:notifiche(?:\s+legali)?|presidio?(?:\s+di notifica|\s+notifiche)?)"
    r"(?:\s+id\s+([^\s]+))?\s+del fascicolo"
    r"(?:\s+(.+?))?(?:\s+pagina ([1-9]\d{0,3}))?\s*[?!]?\s*$",
    re.I,
)
_STORIA = re.compile(
    r"\s*(?:mostra(?:mi)?|consulta|elenca) (?:le |lo |i )?(evidenze|storico|documenti) del presidio id ([a-z0-9_-]+)"
    r" del fascicolo id ([a-z0-9_-]+)(?: pagina ([1-9]\d{0,3}))?[.!?]?\s*$", re.I,
)
_STATO_CODA = re.compile(
    r"mostra (?:lo )?stato dell['’]elaborazione id ([a-f0-9-]{36}) del presidio id ([a-z0-9_-]+)"
    r" del fascicolo id ([a-z0-9_-]+)[.!?]?", re.I,
)
_PRENDI = re.compile(
    r"prendi in carico il presidio id ([a-z0-9_-]+) del fascicolo id ([a-z0-9_-]+)[.!?]?", re.I,
)
_ASSEGNA = re.compile(
    r"assegna il presidio id ([a-z0-9_-]+) del fascicolo id ([a-z0-9_-]+) all['’]utente ([a-z0-9_.@-]+?)[.!?]?", re.I,
)
_NON_NECESSARIA = re.compile(
    r"segna (?:la )?notifica non necessaria per il presidio id ([a-z0-9_-]+) del fascicolo id "
    r"([a-z0-9_-]+)\s*;\s*motivazione:\s*(.+)", re.I | re.S,
)
_NECESSARIA = re.compile(_NON_NECESSARIA.pattern.replace("notifica non necessaria", "notifica necessaria"), re.I | re.S)
_RETTIFICA = re.compile(
    r"rettifica la decisione del presidio id ([a-z0-9_-]+) del fascicolo id ([a-z0-9_-]+) "
    r"a (NOT_REQUIRED|NEEDS_REVIEW)\s*;\s*motivazione:\s*(.+)", re.I | re.S,
)
_CODA = re.compile(
    r"(?:riconcilia le ricevute del|riprova l['’]elaborazione del) presidio id ([a-z0-9_-]+)"
    r" del fascicolo id ([a-z0-9_-]+)[.!?]?", re.I,
)
_AZIONI_CONFERMA = {
    "revise-decision": "rettifica decisione",
    "reconcile": "riconciliazione",
    "retry": "nuovo tentativo",
    "confirm": "notifica necessaria",
    "not-required": "notifica non necessaria",
    "claim": "presa in carico",
    "assign": "assegnazione",
}
_CONFERMA_PRENDI = re.compile(
    r"conferma (?P<azione>" + "|".join(_AZIONI_CONFERMA.values()) + r") presidio (?P<nonce>[a-f0-9]{24})[.!?]?",
    re.I,
)
_AMBITO_PRENDI = "presidio_presa_in_carico"
_COLLEGA = re.compile(
    r"collega il documento id ([a-z0-9_-]+) al presidio id ([a-z0-9_-]+) del fascicolo id ([a-z0-9_-]+)[.!?]?", re.I,
)
_CONFERMA_COLLEGA = re.compile(r"conferma collegamento documento al presidio ([a-f0-9]{24})[.!?]?", re.I)
_AMBITO_COLLEGA = "presidio_collega_documento"
_PER_PAGINA = 8


def notifiche_legali_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    match = _RICHIESTA.fullmatch(question)
    storia = _STORIA.fullmatch(question)
    stato_coda = _STATO_CODA.fullmatch(question.strip())
    prendi = _PRENDI.fullmatch(question.strip())
    assegna = _ASSEGNA.fullmatch(question.strip())
    non_necessaria = _NON_NECESSARIA.fullmatch(question.strip())
    necessaria = _NECESSARIA.fullmatch(question.strip())
    rettifica = _RETTIFICA.fullmatch(question.strip())
    coda = _CODA.fullmatch(question.strip())
    conferma_prendi = _CONFERMA_PRENDI.fullmatch(question.strip())
    collega = _COLLEGA.fullmatch(question.strip())
    conferma_collega = _CONFERMA_COLLEGA.fullmatch(question.strip())
    if not (match or storia or stato_coda or prendi or assegna or non_necessaria or necessaria or rettifica or coda or conferma_prendi or collega or conferma_collega):
        return None

    from flask import g
    from web.helpers import get_fascicoli
    from web.services.notification_presidia_payloads import (
        _detail_rows, _public_recipient, _summary, _summary_projection, build_presidia_list_payload,
        build_evidence_payload, build_transitions_payload,
    )
    from web.services.notification_presidia_runtime import build_notification_presidio_repository, legal_notification_presidia_rollout

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="notifiche_legali")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Notifiche legali IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(permesso) for permesso in ("messaggi.leggi", "fascicoli.leggi")):
        return risposta("Il profilo attivo non consente di consultare i presìdi di notifica del fascicolo.")
    if collega or conferma_collega:
        if not all(utente.ha_permesso(p) for p in ("messaggi.scrivi", "fascicoli.scrivi")):
            return risposta("Il profilo attivo non consente di collegare documenti al presidio.")
        return _collega_documento(risposta, utente, collega, conferma_collega)
    if prendi or assegna or non_necessaria or necessaria or rettifica or coda or conferma_prendi:
        if not utente.ha_permesso("messaggi.scrivi"):
            return risposta("Il profilo attivo non consente di modificare il presidio.")
        decisione = ""
        if coda:
            decisione = "reconcile" if coda[0].casefold().startswith("riconcilia") else "retry"
        elif rettifica or necessaria or non_necessaria:
            decisione = "revise-decision" if rettifica else "confirm" if necessaria else "not-required"
        return _azione_presidio(risposta, utente, prendi or assegna or non_necessaria or necessaria or rettifica or coda,
                                conferma_prendi, decisione=decisione)
    if stato_coda:
        job_id, presidio_id, fid = stato_coda.groups()
        riferimento, pagina_raw = f"id {fid}", None
    elif storia:
        ambito, presidio_id, fid, pagina_raw = storia.groups()
        riferimento = f"id {fid}"
    else:
        presidio_id, riferimento, pagina_raw = match.groups()
    riferimento = (riferimento or "").strip(' “„”«»"')
    if not riferimento and not fascicolo_id:
        return risposta("Indica il titolo, il numero interno o l’ID del fascicolo.")
    fascicoli = fascicoli_per_riferimento(get_fascicoli(), riferimento, fascicolo_id)
    if not fascicoli:
        return risposta("Non ho trovato un fascicolo visibile con questo riferimento.")
    if len(fascicoli) > 1:
        return risposta("Più fascicoli corrispondono. Indica il numero interno o l’ID del fascicolo.")

    fascicolo = fascicoli[0]
    pagina = int(pagina_raw or 1)
    altro = False
    try:
        # Il dettaglio interattivo può agganciare documenti all'apertura.
        # La risposta Lex usa esclusivamente la proiezione già registrata.
        @cache
        def repository():
            return build_notification_presidio_repository(read_only=True)

        if not legal_notification_presidia_rollout(repository_factory=repository)["enabled"]:
            return risposta("Il registro dei presìdi di notifica non è attivo per questo studio.")
        repo = repository()
        if stato_coda:
            row = repo.get_presidio(presidio_id)
            if not row or row.get("fascicolo_id") != fascicolo.id:
                return risposta("L’elaborazione non è disponibile per il presidio indicato.")
            return _mostra_coda(risposta, repo, presidio_id, job_id.casefold())
        if storia:
            row = repo.get_presidio(presidio_id)
            if not row or row.get("fascicolo_id") != fascicolo.id:
                return risposta("Non ho trovato il presidio nel fascicolo indicato.")
            if ambito.casefold() == "documenti":
                _, documenti, _ = _detail_rows(repo, presidio_id)
                return _mostra_documenti(risposta, row, documenti, pagina)
            evidenze = ambito.casefold() == "evidenze"
            dati = (build_evidence_payload if evidenze else build_transitions_payload)(repo, presidio_id)
            base = f"Mostra {ambito.casefold()} del presidio ID {presidio_id} del fascicolo ID {fascicolo.id}"
            return _mostra_storia(risposta, dati["items"], evidenze, pagina, base)
        if presidio_id:
            if pagina != 1:
                return risposta("Il presidio selezionato ha una sola pagina.")
            try:
                row, docs, destinatari = _detail_rows(repo, presidio_id)
            except KeyError:
                return risposta("Non ho trovato il presidio nel fascicolo indicato.")
            if row.get("fascicolo_id") != fascicolo.id:
                return risposta("Non ho trovato il presidio nel fascicolo indicato.")
            dettaglio = _summary(_summary_projection(row), row, destinatari, docs, [])
            dettaglio["recipients"] = [_public_recipient(riga) for riga in destinatari]
            risultati = [dettaglio]
        else:
            filtri = {"fascicolo": fascicolo.id, "limit": _PER_PAGINA}
            for numero in range(1, pagina + 1):
                esito = build_presidia_list_payload(repo, filtri, include_controls=False)
                cursore = esito["pagination"]["next_cursor"]
                if numero < pagina and not cursore:
                    if numero == 1:
                        return risposta("I presìdi del fascicolo sono disponibili in una sola pagina.")
                    return risposta(f"I presìdi del fascicolo sono disponibili in {numero} pagine.")
                filtri["cursor"] = cursore
            risultati = esito["items"]
            altro = esito["pagination"]["has_more"]
    except KeyError:
        return risposta("Non ho trovato il presidio nel fascicolo indicato.")
    except Exception:
        _LOG.exception("Lettura dei presìdi di notifica non disponibile")
        return risposta("Il registro dei presìdi di notifica non ha restituito i dati del fascicolo.")
    if not risultati:
        return risposta("Non risultano presìdi di notifica registrati per il fascicolo.")

    blocchi = []
    for voce in risultati:
        prove = voce["consegne_pec"]
        documento = voce.get("document") or {}
        campi = [{"label": label, "value": voce[key]} for key, label in (
            ("status_label", "Stato del presidio"), ("channel_label", "Canale"), ("source_effective_at", "Data della fonte"),
            ("next_action", "Indicazione registrata"),
        ) if voce.get(key)]
        if nome := documento.get("name"):
            campi.append({"label": "Documento", "value": nome})
        if voce["channel"] == "pec":
            campi.append({"label": "Consegne PEC collegate", "value": f"{prove['collegate']} di {prove['richieste']} richieste"})
        campi.extend({"label": riga["name"], "value": riga["status_label"]} for riga in voce["recipients"])
        blocchi.append({
            "type": "client_card", "title": voce["notification_case_label"], "subtitle": f"ID {voce['id']}",
            "fields": campi, "url": "/notifiche-legali?" + urlencode({"section": "presidi", "presidio": voce["id"]}),
        })
    if presidio_id:
        blocchi.append({"type": "actions", "items": [
            {"label": label, "prompt": f"Mostra {ambito} del presidio ID {presidio_id} del fascicolo ID {fascicolo.id}"}
            for label, ambito in (("Mostra evidenze", "evidenze"), ("Mostra storico", "storico"), ("Mostra documenti", "documenti"))
        ]})
    testo = f"Presìdi di notifica registrati per «{fascicolo.titolo}». Pagina {pagina}."
    if altro:
        testo += f" Per continuare, ripeti la richiesta con «pagina {pagina + 1}»."
    return risposta(testo, blocchi)


def _mostra_documenti(risposta, presidio, documenti, pagina):
    from web.services.notification_presidia_payloads import _public_document

    if not documenti:
        return risposta("Al presidio non risultano collegati documenti.")
    pagine = (len(documenti) + _PER_PAGINA - 1) // _PER_PAGINA
    if pagina > pagine:
        return risposta(f"Ultima pagina disponibile {pagine}.")
    primo = (pagina - 1) * _PER_PAGINA
    fascicolo_id = presidio["fascicolo_id"]
    blocchi = []
    for riga in documenti[primo:primo + _PER_PAGINA]:
        documento = _public_document(riga, fascicolo_id=fascicolo_id)
        azioni = []
        if documento["viewer_url"]:
            azioni.append({"label": "Apri documento", "href": documento["viewer_url"]})
        if documento["download_url"]:
            azioni.append({"label": "Scarica originale", "kind": "download", "href": documento["download_url"]})
        blocchi.append({
            "type": "client_card", "title": documento["name"],
            "subtitle": f"ID {documento['id']}",
            "fields": [
                {"label": "Ruolo", "value": documento["role_label"]},
                {"label": "Versione", "value": documento["version_label"]},
            ],
            "actions": azioni,
        })
    base = f"Mostra documenti del presidio ID {presidio['id']} del fascicolo ID {fascicolo_id}"
    _aggiungi_paginazione(blocchi, base, pagina, pagine)
    return risposta(f"Documenti del presidio. Pagina {pagina} di {pagine}.", blocchi)


def _mostra_storia(risposta, righe, evidenze, pagina, base):
    from .http_depositi_portale import _scheda

    if not righe:
        return risposta("Il presidio non ha registrazioni per questa sezione.")
    pagine = (len(righe) + _PER_PAGINA - 1) // _PER_PAGINA
    if pagina > pagine:
        return risposta(f"Ultima pagina disponibile {pagine}.")
    primo = (pagina - 1) * _PER_PAGINA
    blocchi = []
    for voce in righe[primo:primo + _PER_PAGINA]:
        if evidenze:
            scheda = _scheda(voce["type_label"], [
                ("ID", voce["id"]), ("Fonte", voce["source_label"]), ("Registrata il", voce["created_at"]),
                ("Riferimento", voce["locator_label"]),
            ])
            if voce["can_view_content"] and voce["content_url"]:
                scheda["actions"] = [{"label": "Apri estratto registrato", "href": voce["content_url"]}]
        else:
            scheda = _scheda("Cambio di stato", [
                ("ID", voce["id"]), ("Da", voce["previous_status"]), ("A", voce["next_status"]),
                ("Operatore", voce["actor_label"]), ("Motivo", voce["reason"]), ("Data", voce["occurred_at"]),
            ])
        blocchi.append(scheda)
    _aggiungi_paginazione(blocchi, base, pagina, pagine)
    titolo = "Evidenze del presidio" if evidenze else "Storico del presidio"
    return risposta(f"{titolo}. Pagina {pagina} di {pagine}.", blocchi)


def _aggiungi_paginazione(blocchi, base, pagina, pagine):
    azioni = [
        {"label": etichetta, "prompt": f"{base} pagina {numero}"}
        for etichetta, numero in (("Pagina precedente", pagina - 1), ("Pagina successiva", pagina + 1))
        if 1 <= numero <= pagine
    ]
    if azioni:
        blocchi.append({"type": "actions", "items": azioni})


def _azione_presidio(risposta, utente, richiesta, conferma, *, decisione):
    from flask import session
    from .fascicolo_accesso import fascicolo_accessibile
    from .http_depositi_portale import _scheda
    from web.services.notification_presidia_runtime import (
        assert_notification_presidia_enabled, build_notification_presidio_repository, current_actor_id, mutate_presidio,
    )

    contesto = [str(utente.id), session.get("tenant_slug")]
    try:
        if conferma:
            nonce = conferma["nonce"].casefold()
            percorso = percorso_conferma(_AMBITO_PRENDI, nonce)
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if proposta["contesto"] != contesto or time.time() - proposta["creato"] > TTL:
                return risposta("La conferma non è più valida.")
            presidio, fid = proposta["presidio"], proposta["fascicolo"]
            richiesto = proposta.get("destinatario")
            decisione = proposta.get("operazione", "")
            azione = decisione or ("claim" if richiesto == current_actor_id() else "assign")
            if conferma["azione"].casefold() != _AZIONI_CONFERMA[azione]:
                return risposta("La conferma non corrisponde all’azione proposta.")
        else:
            presidio, fid = richiesta.groups()[:2]
            richiesto = richiesta[3] if richiesta.lastindex == 3 and not decisione else None
        if not fascicolo_accessibile(fid):
            return risposta("Il fascicolo indicato non è disponibile.")
        assert_notification_presidia_enabled()
        repo = build_notification_presidio_repository(read_only=not bool(conferma))
        voce = repo.get_presidio(presidio)
        if voce.get("fascicolo_id") != fid:
            return risposta("Non ho trovato il presidio nel fascicolo indicato.")
        if decisione in {"reconcile", "retry"}:
            nome = "Riconciliazione" if decisione == "reconcile" else "Nuovo tentativo"
            if conferma:
                percorso.unlink()
                esito = mutate_presidio(repo, presidio, decisione, {}, idempotency_key=f"lex:{decisione}:{nonce}")
                if job_id := esito.get("queued_job_id"):
                    scheda = _scheda(nome, [("ID elaborazione", job_id), ("ID presidio", presidio)])
                    scheda["actions"] = [{
                        "label": "Mostra stato elaborazione",
                        "prompt": f"Mostra lo stato dell’elaborazione ID {job_id} del presidio ID {presidio} del fascicolo ID {fid}",
                    }]
                    return risposta("Operazione registrata nella coda di elaborazione.", [scheda])
                if esito["presidio"]["status"] == "PROOF_DEPOSITED":
                    return risposta("IUSENTRA ha riscontrato una prova di notifica già depositata nel fascicolo.")
                return risposta("Operazione completata dal registro notifiche.")
            nonce = secrets.token_hex(12)
            crea_conferma(_AMBITO_PRENDI, nonce, {
                "contesto": contesto, "creato": time.time(), "presidio": presidio, "fascicolo": fid,
                "operazione": decisione,
            })
            scheda = _scheda(nome, [("ID presidio", presidio), ("ID fascicolo", fid)])
            scheda["actions"] = [{
                "label": f"Conferma {nome.lower()}",
                "kind": "mutation", "requires_confirmation": True,
                "prompt": f"Conferma {nome.lower()} presidio {nonce}",
            }]
            return risposta("Verifica il presidio prima di confermare l’operazione.", [scheda])
        if decisione == "revise-decision":
            if conferma:
                percorso.unlink()
                mutate_presidio(repo, presidio, decisione, {"reason": proposta["motivo"], "target_status": proposta["destinazione"]},
                                idempotency_key=f"lex:revise-decision:{nonce}")
                return risposta("Decisione del presidio rettificata.")
            if voce["status"] != "NOTIFICATION_CONFIRMED":
                return risposta("La rettifica richiede una decisione di notifica già confermata.")
            destinazione, motivo = richiesta[3].upper(), richiesta[4].strip()
            if not 12 <= len(motivo) <= 4000:
                return risposta("Indica una motivazione da 12 a 4000 caratteri.")
            nonce = secrets.token_hex(12)
            crea_conferma(_AMBITO_PRENDI, nonce, {
                "contesto": contesto, "creato": time.time(), "presidio": presidio, "fascicolo": fid,
                "operazione": decisione, "destinazione": destinazione, "motivo": motivo,
            })
            scheda = _scheda("Rettifica della decisione", [
                ("ID presidio", presidio), ("ID fascicolo", fid), ("Nuovo stato", destinazione), ("Motivazione", motivo),
            ])
            scheda["actions"] = [{
                "label": "Conferma rettifica decisione",
                "kind": "mutation", "requires_confirmation": True,
                "prompt": f"Conferma rettifica decisione presidio {nonce}",
            }]
            return risposta("Verifica il nuovo stato e la motivazione prima di confermare.", [scheda])
        if decisione:
            conferma_necessaria = decisione == "confirm"
            nome = "Notifica necessaria" if conferma_necessaria else "Notifica non necessaria"
            if conferma:
                percorso.unlink()
                esito = mutate_presidio(repo, presidio, decisione, {"reason": proposta["motivo"]},
                                        idempotency_key=f"lex:{decisione}:{nonce}", expected_status=proposta["stato"])
                if esito["presidio"]["status"] == "PROOF_DEPOSITED":
                    return risposta("IUSENTRA ha riscontrato una prova di notifica già depositata nel fascicolo.")
                return risposta(f"Notifica registrata come {'necessaria' if conferma_necessaria else 'non necessaria'}.")
            motivo = richiesta[3].strip()
            if not 8 <= len(motivo) <= 4000:
                return risposta("Indica una motivazione da 8 a 4000 caratteri.")
            if not conferma_necessaria and voce["status"] == "NOTIFICATION_CONFIRMED":
                return risposta("Per cambiare una notifica già confermata usa la rettifica della decisione.")
            if voce["status"] in {"CLOSED", "NOT_REQUIRED", "CANCELLED"}:
                return risposta("Lo stato attuale del presidio non consente questa decisione.")
            if conferma_necessaria and (
                voce["status"] not in {"DETECTED", "NEEDS_REVIEW", "ORIGINAL_ACQUIRED"}
                or voce.get("resolution_code") == "SOURCE_CONTENT_REVIEW"
            ):
                return risposta("Lo stato o la fonte del presidio richiede una verifica nel gestionale.")
            nonce = secrets.token_hex(12)
            crea_conferma(_AMBITO_PRENDI, nonce, {
                "contesto": contesto, "creato": time.time(), "presidio": presidio, "fascicolo": fid,
                "operazione": decisione, "stato": voce["status"], "motivo": motivo,
            })
            scheda = _scheda(nome, [
                ("ID presidio", presidio), ("ID fascicolo", fid), ("Stato", voce["status"]), ("Motivazione", motivo),
            ])
            scheda["actions"] = [{
                "label": f"Conferma {nome.lower()}",
                "kind": "mutation", "requires_confirmation": True,
                "prompt": f"Conferma {nome.lower()} presidio {nonce}",
            }]
            return risposta("Verifica il presidio e la motivazione prima di confermare.", [scheda])
        operatore = current_actor_id()
        destinatario = operatore
        if richiesto and richiesto.casefold() != operatore.casefold():
            from web.helpers import get_utenti

            candidati = [riga for riga in get_utenti().tutti(solo_attivi=True)
                         if riga.username.casefold() == richiesto.casefold()
                         and riga.ha_permesso("messaggi.leggi") and riga.ha_permesso("fascicoli.leggi")]
            if len(candidati) != 1:
                return risposta("L’operatore indicato non è disponibile per l’assegnazione.")
            destinatario = candidati[0].username
        autore_assegnatario = destinatario == operatore
        if conferma:
            percorso.unlink()
            mutate_presidio(
                repo, presidio, "assign", {"assigned_user_id": destinatario, "reason": "Assegnazione confermata da Lex."},
                idempotency_key=f"lex:assign:{nonce}", expected_assigned_user_id=proposta["assegnato"],
            )
            return risposta("Presidio preso in carico." if autore_assegnatario else f"Presidio assegnato a {destinatario}.")
        assegnato = str(voce.get("assigned_user_id") or "")
        if assegnato == destinatario:
            return risposta("Il presidio è già assegnato all’operatore indicato.")
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO_PRENDI, nonce, {
            "contesto": contesto, "creato": time.time(), "presidio": presidio, "fascicolo": fid, "assegnato": assegnato,
            "destinatario": destinatario,
        })
        scheda = _scheda("Assegnazione del presidio", [
            ("ID presidio", presidio), ("ID fascicolo", fid),
            ("Assegnazione attuale", assegnato or "Nessuna"), ("Assegna a", destinatario),
        ])
        operazione = "presa in carico" if autore_assegnatario else "assegnazione"
        scheda["actions"] = [{
            "label": f"Conferma {operazione}",
            "kind": "mutation", "requires_confirmation": True,
            "prompt": f"Conferma {operazione} presidio {nonce}",
        }]
        return risposta("Verifica l’assegnazione prima di confermare.", [scheda])
    except FileNotFoundError:
        return risposta("La conferma non è più disponibile.")
    except (ValueError, PermissionError) as exc:
        return risposta(str(exc))
    except KeyError:
        return risposta("Non ho trovato il presidio nel fascicolo indicato.")
    except Exception:
        _LOG.exception("Presa in carico del presidio tramite Lex non riuscita")
        return risposta("La presa in carico non è disponibile.")


def _collega_documento(risposta, utente, richiesta, conferma):
    from flask import session
    from web.helpers import get_fascicoli
    from web.services.notification_presidia_runtime import (
        assert_notification_presidia_enabled, build_notification_presidio_repository, mutate_presidio,
    )
    from .http_depositi_portale import _scheda

    contesto = [str(utente.id), session.get("tenant_slug")]
    try:
        if conferma:
            nonce = conferma[1].casefold()
            percorso = percorso_conferma(_AMBITO_COLLEGA, nonce)
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if proposta["contesto"] != contesto or time.time() - proposta["creato"] > TTL:
                return risposta("La conferma non è più valida.")
            doc_id, presidio, fid = proposta["riferimenti"]
        else:
            doc_id, presidio, fid = richiesta.groups()
        fascicoli = fascicoli_per_riferimento(get_fascicoli(), f"id {fid}")
        if len(fascicoli) != 1:
            return risposta("Il fascicolo indicato non è disponibile.")
        fascicolo = fascicoli[0]
        documenti = [doc for doc in fascicolo.documenti if str(doc.id).casefold() == doc_id.casefold()]
        if len(documenti) != 1:
            return risposta("Il documento non è presente nel fascicolo indicato.")
        documento = documenti[0]
        impronta = str(getattr(documento, "hash_sha256", "") or "")
        assert_notification_presidia_enabled()
        repo = build_notification_presidio_repository(read_only=not bool(conferma))
        voce = repo.get_presidio(presidio)
        if voce.get("fascicolo_id") != fascicolo.id:
            return risposta("Non ho trovato il presidio nel fascicolo indicato.")
        if conferma:
            if [documento.nome, impronta] != proposta["versione"]:
                return risposta("Il documento è cambiato. Riapri la proposta.")
            percorso.unlink()
            mutate_presidio(repo, presidio, "link-document", {
                "document_id": documento.id, "document_name": documento.nome, "content_sha256": impronta,
            }, idempotency_key=f"lex:link-document:{nonce}")
            return risposta("Documento collegato al presidio di notifica.")
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO_COLLEGA, nonce, {
            "contesto": contesto, "creato": time.time(),
            "riferimenti": [documento.id, presidio, fascicolo.id], "versione": [documento.nome, impronta],
        })
        scheda = _scheda("Documento da collegare", [
            ("ID presidio", presidio), ("Fascicolo", fascicolo.titolo), ("Documento", documento.nome),
        ])
        scheda["actions"] = [{
            "label": "Conferma collegamento",
            "kind": "mutation", "requires_confirmation": True,
            "prompt": f"Conferma collegamento documento al presidio {nonce}",
        }]
        return risposta("Verifica il documento prima di confermare il collegamento.", [scheda])
    except FileNotFoundError:
        return risposta("La conferma non è più disponibile.")
    except (ValueError, PermissionError) as exc:
        return risposta(str(exc))
    except KeyError:
        return risposta("Non ho trovato il presidio nel fascicolo indicato.")
    except Exception:
        _LOG.exception("Collegamento documento tramite Lex non riuscito")
        return risposta("Il collegamento del documento non è disponibile.")


def _mostra_coda(risposta, repo, presidio, identificativo):
    from pct.pec_notification_presidio import NotificationPresidioWorkQueue
    from .http_depositi_portale import _scheda

    job = NotificationPresidioWorkQueue(repo).get(identificativo)
    if not job or (job.get("payload") or {}).get("presidio_id") != presidio:
        return risposta("L’elaborazione non è disponibile per il presidio indicato.")
    stati = {"queued": "In coda", "running": "In corso", "completed": "Completata", "dead": "Non riuscita"}
    tipi = {"reconcile_unmatched": "Riconciliazione ricevute", "retry": "Nuovo tentativo"}
    scheda = _scheda(tipi.get(job["job_type"], job["job_type"]), [
        ("ID elaborazione", job["id"]), ("ID presidio", presidio), ("Stato", stati.get(job["status"], job["status"])),
        ("Tentativi", f"{job['attempts']} di {job['max_attempts']}"), ("Accodata il", job["created_at"]),
        ("Avviata il", job.get("started_at")), ("Conclusa il", job.get("completed_at")),
    ])
    return risposta("Stato dell’elaborazione nel registro notifiche.", [scheda])
