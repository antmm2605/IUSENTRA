"""Anteprima delle scadenze lette nei PDF di un fascicolo visibile."""
from __future__ import annotations

import json
import re
import secrets
import time
from urllib.parse import quote

from flask import current_app, g

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicoli_per_riferimento, fascicolo_accessibile
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_RICHIESTA = re.compile(
    r"(?:mostra|elenca|consulta) (?:le )?scadenze (?:lette |estratte )?dai pdf"
    r"(?: (?:del|nel) fascicolo (?P<fascicolo>.+?)| (?P<studio>dello studio))?(?: pagina (?P<pagina>[1-9][0-9]{0,3}))?",
    re.I,
)
_IMPORTA = re.compile(
    r"importa (?:(?:la )?proposta scadenza|(?:le )?proposte scadenze) pdf "
    r"(?P<ids>[a-z0-9_-]+(?:\s*,\s*[a-z0-9_-]+)*) (?:del|nel) fascicolo (?P<fascicolo>.+)",
    re.I,
)
_CONFERMA = re.compile(r"conferma importazione scadenza pdf ([a-f0-9]{24})", re.I)
_AMBITO = "scadenza_pdf"
_PER_PAGINA = 8


def _scheda_proposta(voce: dict, fascicolo_id: str, *, importa: bool = False) -> dict:
    scheda = _scheda(voce["title"], [
        ("Fascicolo", voce["fascicolo_label"]), ("Data proposta", voce["due_date"]), ("Ora", voce["event_time"]), ("Tipo", voce["type_label"]),
        ("Documento", voce["document_name"]), ("Pagina PDF", voce["page"]),
        ("ID proposta", voce["id"]), ("Presente nello scadenziario", "Sì" if voce["duplicate"] else "No"),
    ])
    azioni = []
    if importa:
        azioni.append({
            "label": "Seleziona per importare",
            "prompt": f"Importa proposta scadenza PDF {voce['id']} del fascicolo id {fascicolo_id}",
        })
    documento_id = voce["document_id"]
    if documento_id:
        fascicolo_url = quote(fascicolo_id, safe="")
        documento_url = quote(documento_id, safe="")
        href = f"/fascicoli/{fascicolo_url}/documenti/{documento_url}/visualizza"
        pagina = voce["page"]
        if isinstance(pagina, int) and pagina > 0:
            href += f"#page={pagina}"
        azioni.append({"label": "Apri PDF di origine", "href": href})
    if azioni:
        scheda["actions"] = azioni
    return scheda


def scadenze_pdf_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    testo = question.strip().rstrip(".?!")
    match = _RICHIESTA.fullmatch(testo)
    importa = _IMPORTA.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo)
    if not (match or importa or conferma):
        return None

    def risposta(messaggio: str, schede: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="scadenze_pdf")
        if schede:
            payload["lex_unified_chat"] = {"engine": "Scadenze dai PDF", "renderer_blocks": schede}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("fascicoli.leggi", "scadenziario.leggi")):
        return risposta("Il profilo attivo non consente di consultare le scadenze dai PDF dei fascicoli.")

    if (importa or conferma) and not utente.ha_permesso("scadenziario.scrivi"):
        return risposta("Il profilo attivo non consente di importare scadenze dai PDF.")

    from web.helpers import get_fascicoli, get_scadenziario
    from web.services.registro_letture_runtime import tenant_corrente
    from web.services.scadenze_pdf_lettura import anteprima

    if conferma:
        percorso = percorso_conferma(_AMBITO, conferma[1].lower())
        try:
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta["utente"] != str(utente.id) or proposta["studio"] != tenant_corrente()
                    or time.time() - proposta["creato"] > TTL):
                return risposta("La conferma non è più valida. Riapri la proposta.")
            percorso.unlink()
        except FileNotFoundError:
            return risposta("La conferma non è più valida. Riapri la proposta.")
        riferimento = f"id {proposta['fascicolo']}"
    else:
        riferimento = ((match or importa)["fascicolo"] or "").strip(' "“”«»')
    tutti_visibili = bool(match and match["studio"])
    if not tutti_visibili and not riferimento and not fascicolo_id:
        return risposta("Indica il fascicolo con l’ID oppure con RG, anno e ufficio giudiziario.")
    gestione = get_fascicoli()
    fascicolo = None
    if not tutti_visibili:
        fascicoli = fascicoli_per_riferimento(gestione, riferimento, fascicolo_id)
        if len(fascicoli) != 1:
            return risposta("Indica un solo fascicolo visibile, usando l’ID oppure RG, anno e ufficio giudiziario.")
        fascicolo = fascicoli[0]

    esito = anteprima(
        gestione_fascicoli=gestione,
        gestione_scadenziario=get_scadenziario(),
        id_fascicolo=fascicolo.id if fascicolo else "",
        avvia_lettura=not conferma,
        fascicolo_visibile=lambda voce: bool(fascicolo_accessibile(voce.id, carica=lambda _: voce)),
    )
    candidati = esito["candidates"]
    if importa or conferma:
        if conferma:
            identificativi = proposta.get("ids") or [proposta["id"]]
        else:
            identificativi = list(dict.fromkeys(valore.strip().lower() for valore in importa["ids"].split(",")))
        per_id = {riga["id"]: riga for riga in candidati}
        if any(identificativo not in per_id for identificativo in identificativi):
            return risposta("Almeno una proposta non è disponibile per questo fascicolo. Aggiorna l’anteprima.")
        if conferma:
            vista = current_app.view_functions["api_v1_react.scadenziario_pdf_scadenze_importa"]
            esito_import = current_app.make_response(vista(import_payload={
                "selectedIds": identificativi, "fascicoloId": fascicolo.id,
            })).get_json()
            return risposta(esito_import["message"], [_scheda("Esito importazione", [
                ("Create", esito_import.get("created")), ("Aggiornate", esito_import.get("updated")),
                ("Già presenti", esito_import.get("skipped")),
            ])] if esito_import.get("ok") else None)
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {
            "creato": time.time(), "utente": str(utente.id), "studio": tenant_corrente(),
            "ids": identificativi, "fascicolo": fascicolo.id,
        })
        schede = [_scheda_proposta(per_id[identificativo], fascicolo.id) for identificativo in identificativi]
        azione = {
            "label": "Conferma importazione", "kind": "mutation", "requires_confirmation": True,
            "prompt": f"Conferma importazione scadenza PDF {nonce}",
        }
        schede.append({"type": "actions", "title": "Importazione scadenze PDF", "items": [azione]})
        return risposta("Verifica date e documenti prima di importare le proposte selezionate.", schede)

    pagina = int(match["pagina"] or 1)
    inizio = (pagina - 1) * _PER_PAGINA
    riepilogo = _scheda(fascicolo.titolo if fascicolo else "Fascicoli visibili dello studio", [
        ("Proposte registrate", len(candidati)), ("PDF da leggere", esito["summary"]["pending"]), ("Pagina", pagina),
    ])
    puo_importare = utente.ha_permesso("scadenziario.scrivi")
    pagina_candidati = candidati[inizio:inizio + _PER_PAGINA]
    schede = [_scheda_proposta(voce, voce["fascicolo_id"], importa=puo_importare) for voce in pagina_candidati]
    nuove = [voce["id"] for voce in pagina_candidati if not voce["duplicate"]]
    if fascicolo and puo_importare and len(nuove) > 1:
        riepilogo["actions"] = [{
            "label": "Seleziona le nuove proposte di questa pagina",
            "prompt": f"Importa proposte scadenze PDF {', '.join(nuove)} del fascicolo id {fascicolo.id}",
        }]
    messaggio = " ".join(esito.get("warnings", [])) or "Anteprima delle scadenze dai PDF."
    if inizio + _PER_PAGINA < len(candidati):
        messaggio += " Altre proposte nella pagina successiva."
    return risposta(messaggio, [riepilogo, *schede])
