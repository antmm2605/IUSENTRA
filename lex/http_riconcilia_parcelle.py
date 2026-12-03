"""Anteprima e conferma nativa della riconciliazione delle parcelle pagate."""
from __future__ import annotations

import json
import re
import secrets
import time
from decimal import Decimal

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicolo_accessibile
from .formatting.ui_payloads import direct_answer_payload

_RICHIESTA = re.compile(
    r"(?:(riconcilia|importa|prepara (?:la )?riconciliazione (?:delle )?)\s+(?:le\s+|gli incassi delle\s+)?"
    r"|(?:mostra(?:mi)?|elenca(?:mi)?)\s+(?:le\s+)?)parcelle(?:\s+pagate)?"
    r"(?:\s+da riconciliare)?\s+in prima nota(?:\s+pagina ([1-9]\d{0,4}))?",
    re.I,
)

_CONFERMA = re.compile(r"conferma riconciliazione parcelle ([a-f0-9]{24})", re.I)
_AMBITO = "riconciliazione_parcelle"


def riconcilia_parcelle_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".!?").rstrip()
    richiesta = _RICHIESTA.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo)
    if not (richiesta or conferma):
        return None

    from flask import current_app, g, session
    from pct.formatting import format_date_it, format_euro_it
    from pct.prima_nota import impronta_incassi_da_parcelle
    from web.services.clienti_visibilita import cliente_visibile

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="riconcilia_parcelle_prima_nota")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Prima nota IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fatturazione.leggi"):
        return risposta("Il profilo attivo non consente di consultare le parcelle da riconciliare.")
    scrittura = utente.ha_permesso("fatturazione.scrivi")
    if (conferma or richiesta[1]) and not scrittura:
        return risposta("Il profilo attivo non consente di riconciliare le parcelle.")
    try:
        core = current_app.extensions["core_runtime"]
        registro = core["get_prima_nota"]()
        fatturazione = core["get_fatturazione"]()
        movimenti = registro.proponi_incassi_da_parcelle(fatturazione)
    except ValueError as exc:
        return risposta(str(exc))
    except Exception:
        current_app.logger.exception("Lettura delle parcelle da riconciliare da Lex non riuscita")
        return risposta("Le parcelle da riconciliare non sono disponibili.")

    candidati = movimenti
    movimenti = [
        movimento for movimento in candidati
        if (not movimento.cliente_id or cliente_visibile(movimento.cliente_id))
        and (not movimento.fascicolo_id or (
            utente.ha_permesso("fascicoli.leggi") and fascicolo_accessibile(movimento.fascicolo_id)
        ))
    ]
    lotto_visibile = len(movimenti) == len(candidati)
    if conferma:
        percorso = percorso_conferma(_AMBITO, conferma[1].casefold())
        try:
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta["utente"] != str(utente.id) or proposta["studio"] != session.get("tenant_slug")
                    or time.time() - proposta["creato"] > TTL):
                return risposta("La conferma non è più valida. Riapri la riconciliazione.")
            if not lotto_visibile or proposta["impronta"] != impronta_incassi_da_parcelle(movimenti):
                return risposta("Il lotto è cambiato o non è più disponibile. Riapri l’anteprima.")
            percorso.unlink()
            creati = registro.incassi_da_parcelle(fatturazione, attore=utente.username, anteprima=proposta["impronta"])
        except FileNotFoundError:
            return risposta("La conferma non è più valida. Riapri la riconciliazione.")
        except ValueError as exc:
            return risposta(str(exc))
        if registro.write_protocol["persistentCommands"]:
            for movimento in creati:
                registro.confirm_audit(movimento.id)
        elif audit := core.get("audit"):
            audit("prima_nota.riconciliazione", "prima_nota", "parcelle", dettagli=f"{len(creati)} incassi")
        return risposta(f"Incassi importati dalle parcelle pagate: {len(creati)}.", [{
            "type": "actions", "title": "Prima nota", "items": [{"label": "Apri Prima nota", "href": "/prima-nota"}],
        }])

    if not movimenti:
        return risposta("Non risultano parcelle pagate da importare in Prima nota.")
    totale = sum(Decimal(str(m.importo)) for m in movimenti)
    blocchi = [{"type": "client_card", "title": "Parcelle da riconciliare", "fields": [
        {"label": "Parcelle", "value": str(len(movimenti))},
        {"label": "Totale degli incassi", "value": format_euro_it(totale)},
    ]}]
    pagina = int(richiesta[2] or 1)
    per_pagina = 8
    pagine = (len(movimenti) + per_pagina - 1) // per_pagina
    if pagina > pagine:
        return risposta(f"Le parcelle da riconciliare sono disponibili in {pagine} pagine.")
    offset = (pagina - 1) * per_pagina
    movimenti.sort(key=lambda movimento: (movimento.data, movimento.causale, movimento.parcella_id))
    for movimento in movimenti[offset:offset + per_pagina]:
        blocchi.append({"type": "client_card", "title": movimento.causale, "fields": [
            {"label": "Data di pagamento", "value": format_date_it(movimento.data)},
            {"label": "Importo", "value": format_euro_it(movimento.importo)},
        ]})
    testo = f"Parcelle da riconciliare {len(movimenti)}."
    if pagine > 1:
        testo += f" Pagina {pagina} di {pagine}."
        if pagina < pagine:
            testo += f" Per continuare, ripeti la richiesta con «pagina {pagina + 1}»."
    if scrittura and lotto_visibile:
        impronta = impronta_incassi_da_parcelle(movimenti)
        azioni = [{"label": "Apri la riconciliazione",
                   "href": f"/prima-nota#riconcilia-parcelle?anteprima={impronta}&numero={len(movimenti)}"}]
        if richiesta[1]:
            nonce = secrets.token_hex(12)
            crea_conferma(_AMBITO, nonce, {"impronta": impronta, "utente": str(utente.id),
                                           "studio": session.get("tenant_slug"), "creato": time.time()})
            azioni.append({"label": "Conferma importazione degli incassi", "kind": "mutation",
                           "requires_confirmation": True, "prompt": f"Conferma riconciliazione parcelle {nonce}"})
        blocchi.append({"type": "actions", "title": "Prima nota", "items": azioni})
    return risposta(testo, blocchi)
