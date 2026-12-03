"""Lettura di contatti e prenotazioni del sito dello studio attivo."""
from __future__ import annotations

import re

from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_RICHIESTA = re.compile(
    r"(?:mostra(?:mi)?|leggi|elenca|consulta) (?:la |le |i )?"
    r"(?P<tipo>richiest[ae](?: di contatto| arrivate)?|prenotazion[ei]) "
    r"(?:del|dal) sito(?: dello studio| studio)?"
    r"(?: (?:id (?P<id>[0-9]{1,18})|pagina (?P<pagina>[1-9][0-9]{0,8})))?[.!?]?",
    re.I,
)
_DIMENSIONE_PAGINA = 20


def richieste_sito_studio_http_payload(question: str) -> dict | None:
    richiesta = _RICHIESTA.fullmatch(question.strip())
    if not richiesta:
        return None

    from flask import current_app
    from werkzeug.exceptions import Forbidden
    from web.services.studio_site_runtime import find_site_for_current_tenant, studio_site_repository

    azioni = [{"label": "Apri richieste dal sito", "href": "/sito-studio/contatti"}]

    def risposta(testo, schede=()):
        payload = direct_answer_payload(question, testo, query_type="richieste_sito_studio")
        payload["lex_unified_chat"] = {
            "engine": "Sito Studio IUSENTRA",
            "renderer_blocks": [*schede, {"type": "actions", "items": azioni}],
        }
        return payload

    prenotazioni = richiesta["tipo"].casefold().startswith("prenotazion")
    tipo = "prenotazioni" if prenotazioni else "richieste di contatto"
    try:
        sito = find_site_for_current_tenant()
        if not sito:
            return risposta("Lo studio attivo non ha ancora un sito configurato.")
        repo = studio_site_repository()
        site_id = int(sito["id"])
        leggi = repo.list_booking_requests if prenotazioni else repo.list_contact_submissions
        righe = leggi(site_id, limit=None)
        sedi = {sede["id"]: sede["name"] for sede in repo.list_offices(site_id)} if prenotazioni else {}
    except Forbidden:
        azioni.clear()
        return risposta("Il profilo attivo non consente di consultare le richieste del Sito Studio.")
    except Exception:
        current_app.logger.exception("Lettura Lex delle richieste Sito Studio non riuscita")
        return risposta("Le richieste del Sito Studio sono temporaneamente indisponibili.")

    identificativo = richiesta["id"]
    if identificativo:
        righe = [riga for riga in righe if riga["id"] == int(identificativo)]
        if not righe:
            return risposta(f"Nessun record con ID {identificativo} tra le {tipo} del sito dello studio attivo.")
        riga = righe[0]
        campi = [("ID", riga["id"]), ("Ricevuta il", riga.get("created_at")), ("Oggetto", riga.get("subject"))]
        if prenotazioni:
            campi.extend([
                ("Nome", riga.get("customer_name")), ("Email", riga.get("customer_email")),
                ("Telefono", riga.get("customer_phone")), ("Data richiesta", riga.get("requested_date")),
                ("Orario richiesto", riga.get("requested_time")), ("Sede", sedi.get(riga.get("office_id"))),
                ("Stato", {"pending": "In attesa", "approved": "Approvata", "rejected": "Rifiutata"}.get(riga.get("status"), riga.get("status"))),
                ("Note", riga.get("notes")), ("ID appuntamento", riga.get("agenda_event_id")),
            ])
        else:
            campi.extend([
                ("Nome", riga.get("full_name")), ("Email", riga.get("email")), ("Telefono", riga.get("phone")),
                ("Messaggio", riga.get("message")), ("ID cliente collegato", riga.get("lead_cliente_id")),
            ])
        if prenotazioni and riga.get("status") == "pending":
            azioni.extend(
                {"label": f"{verbo} prenotazione", "prompt": f"{verbo} la prenotazione del sito dello studio id {riga['id']}"}
                for verbo in ("Approva", "Rifiuta")
            )
        return risposta("Record del sito dello studio attivo.", [_scheda("Prenotazione" if prenotazioni else "Richiesta di contatto", campi)])

    if not righe:
        return risposta(f"Non risultano {tipo} dal sito dello studio attivo.")
    pagina = int(richiesta["pagina"] or 1)
    inizio = (pagina - 1) * _DIMENSIONE_PAGINA
    fine = min(inizio + _DIMENSIONE_PAGINA, len(righe))
    base = f"Mostra le {tipo} del sito dello studio"
    if inizio:
        azioni.append({"label": "Pagina precedente", "prompt": f"{base} pagina {pagina - 1}"})
    if fine < len(righe):
        azioni.append({"label": "Pagina successiva", "prompt": f"{base} pagina {pagina + 1}"})
    if inizio >= len(righe):
        return risposta(f"Pagina {pagina} non disponibile. Il sito ha {len(righe)} {tipo}.")
    campo_nome = "customer_name" if prenotazioni else "full_name"
    schede = [
        _scheda(f"ID {riga['id']}", [
            ("Nome", riga.get(campo_nome)), ("Oggetto", riga.get("subject")),
            ("Ricevuta il", riga.get("created_at")),
        ])
        for riga in righe[inizio:fine]
    ]
    azioni.extend({"label": f"Dettaglio ID {riga['id']}", "prompt": f"{base} id {riga['id']}"}
                  for riga in righe[inizio:fine])
    return risposta(f"{tipo.capitalize()} dal sito dello studio. Record da {inizio + 1} a {fine} di {len(righe)}.", schede)
