"""Le note personali dell'avvocato in chat e a voce: leggere, aggiungere ed eliminare con conferma.

* «Mostra le mie note» (anche «leggi», «elenca», con «pagina N») legge la raccolta dell'utente.
* «Aggiungi alle mie note “testo”» prepara la nota; si salva solo con «Conferma nuova nota <codice>».
* «Elimina la mia nota id <id>» prepara l'eliminazione; parte solo con «Conferma eliminazione nota <codice>».

Il codice è monouso e scade (``lex/conferme_operazioni.py``). Ogni utente vede soltanto le proprie note
(``pct/note_avvocato/archivio.py``). Permessi: «agenda.leggi» per leggere, «agenda.scrivi» per scrivere.
"""
from __future__ import annotations

import json
import re
import secrets
import time

from flask import current_app, g, session

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .formatting.ui_payloads import direct_answer_payload

_ELENCO = re.compile(r"(?:mostra(?:mi)?|leggi(?:mi)?|elenca(?:mi)?|apri) (?:le )?mie note(?: pagina ([1-9]\d{0,3}))?", re.I)
_AGGIUNGI = re.compile(r'(?:aggiungi|annota|scrivi|segna) (?:alle|nelle|tra le|fra le) mie note (?:"([^"\r\n]{1,2000})"|“([^”\r\n]{1,2000})”|«([^»\r\n]{1,2000})»)',
                       re.I)
_ELIMINA = re.compile(r"(?:elimina|cancella) la mia nota id ([a-f0-9]{12})", re.I)
_CONFERMA = re.compile(r"conferma (nuova nota|eliminazione nota) ([a-f0-9]{24})", re.I)
_AMBITO = "nota_avvocato"
PER_PAGINA = 10
PAGINA = "/agenda/note"


def note_avvocato_http_payload(question: str, origine: str = "chat") -> dict | None:
    testo = question.strip().rstrip(".?!")
    elenco, aggiunta, eliminazione, conferma = (r.fullmatch(testo) for r in (_ELENCO, _AGGIUNGI, _ELIMINA, _CONFERMA))
    if not (elenco or aggiunta or eliminazione or conferma):
        return None

    from web.services import note_avvocato_runtime as note

    def risposta(messaggio: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type=_AMBITO)
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Note dell'avvocato", "renderer_blocks": blocchi}
        return payload

    apri = {"type": "actions", "items": [{"label": "Apri le mie note", "href": PAGINA}]}
    utente = g.get("utente_corrente")
    if not utente or not note.consentito(note.LETTURA):
        return risposta("Il profilo attivo non consente di consultare le note.")
    try:
        if elenco:
            tutte = note.note_dell_utente(limite=500)
            if not tutte:
                return risposta("Non hai ancora note. Puoi dirmi «aggiungi alle mie note» seguito dal testo.", [apri])
            pagine = (len(tutte) + PER_PAGINA - 1) // PER_PAGINA
            pagina = min(int(elenco[1] or 1), pagine)
            mostrate = tutte[(pagina - 1) * PER_PAGINA:pagina * PER_PAGINA]
            righe = [f"{i}. {n.testo} ({note.data_it(n.creata_il)})" for i, n in enumerate(mostrate, (pagina - 1) * PER_PAGINA + 1)]
            scheda = {"type": "client_card", "title": "Le mie note",
                      "fields": [{"label": note.data_it(n.creata_il), "value": n.testo} for n in mostrate]}
            return risposta(f"Le tue note: {len(tutte)}. Pagina {pagina} di {pagine}.\n" + "\n".join(righe), [scheda, apri])

        if not note.consentito(note.SCRITTURA):
            return risposta("Il profilo attivo non consente di modificare le note.")
        identita = [str(utente.id), session.get("tenant_slug")]
        if conferma:
            percorso = percorso_conferma(_AMBITO, conferma[2].lower())
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            operazione = "nuova nota" if proposta.get("testo") is not None else "eliminazione nota"
            if (proposta.get("identita") != identita or time.time() - proposta.get("creato", 0) > TTL
                    or operazione != conferma[1].lower()):
                return risposta("La conferma non è più valida. Riapri la proposta.")
            percorso.unlink()
            if operazione == "nuova nota":
                nota = note.aggiungi_nota(proposta["testo"], origine=proposta.get("origine", "chat"))
                return risposta(f"Nota salvata nelle tue note: «{nota.testo}».", [apri])
            if not note.elimina_nota(proposta["nota"]):
                return risposta("La nota non c’è più: non ho eliminato nulla.")
            return risposta("Nota eliminata dalle tue note.", [apri])

        if aggiunta:
            testo_nota = " ".join(next(t for t in aggiunta.groups() if t is not None).split())
            if not testo_nota:
                return risposta("Indica il testo della nota tra virgolette.")
            nonce = secrets.token_hex(12)
            crea_conferma(_AMBITO, nonce, {"creato": time.time(), "identita": identita, "testo": testo_nota, "origine": origine})
            return risposta("Verifica la nota prima di salvarla.", [
                {"type": "client_card", "title": "Le mie note", "fields": [{"label": "Nota da aggiungere", "value": testo_nota}]},
                {"type": "actions", "items": [{"label": "Conferma nuova nota", "kind": "mutation", "requires_confirmation": True,
                                               "prompt": f"Conferma nuova nota {nonce}"}]}])

        nota = note.nota_dell_utente(eliminazione[1].lower())
        if nota is None:
            return risposta("Non trovo questa nota fra le tue.")
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {"creato": time.time(), "identita": identita, "nota": nota.id})
        return risposta("Conferma l’eliminazione della nota.", [
            {"type": "client_card", "title": "Le mie note", "fields": [{"label": "Nota da eliminare", "value": nota.testo}]},
            {"type": "actions", "items": [{"label": "Conferma eliminazione nota", "kind": "mutation", "requires_confirmation": True,
                                           "prompt": f"Conferma eliminazione nota {nonce}"}]}])
    except FileNotFoundError:
        return risposta("La conferma non è più valida. Riapri la proposta.")
    except PermissionError:
        return risposta("Il profilo attivo non consente questa operazione sulle note.")
    except ValueError as errore:
        return risposta(str(errore))
    except Exception:
        current_app.logger.exception("Note dell'avvocato da Lex non riuscite")
        return risposta("Le note non sono disponibili in questa richiesta. Non ho modificato nulla.")
