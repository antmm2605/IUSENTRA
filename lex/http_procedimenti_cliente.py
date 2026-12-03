"""Consultazione e aggiunta confermata dei riferimenti di procedimento del cliente."""
from __future__ import annotations

import json
import re
import secrets
import time
from datetime import date
from urllib.parse import quote

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .formatting.ui_payloads import direct_answer_payload
from .http_modifica_cliente import revisione_cliente

_AMBITO = "procedimento_cliente"
_LEGGI = re.compile(r"(?:elenca(?:mi)?|mostra(?:mi)?|leggi(?:mi)?) (?:i )?procedimenti del cliente\s+(.+)", re.I)
_AGGIUNGI = re.compile(
    r'(?:aggiungi|registra|annota) (?:un |il )?procedimento (?:per il|del|al) cliente\s+([^;\n]+)'
    r'\s*[;\n]\s*R\.?\s*G\.?\s*(\d{1,9})\s*/\s*(\d{4})'
    r'\s+(?:presso\s+(?:(?:il|la)\s+|l[\'’])?|ufficio(?: giudiziario)?\s+)([^;\n]+)'
    r'(?:\s*[;\n]\s*data apertura\s+(\d{4}-\d{2}-\d{2}))?'
    r'(?:\s*[;\n]\s*descrizione\s+(.+))?',
    re.I | re.S,
)
_INTENTO_AGGIUNGI = re.compile(r"(?:aggiungi|registra|annota) (?:un |il )?procedimento (?:per il|del|al) cliente\b", re.I)
_CONFERMA = re.compile(r"conferma aggiunta procedimento cliente ([a-f0-9]{24})", re.I)


def procedimenti_cliente_http_payload(question: str) -> dict | None:
    testo = question.strip()
    lettura = _LEGGI.fullmatch(testo.rstrip(".!?"))
    aggiunta = _AGGIUNGI.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo.rstrip(".!?"))
    if not (lettura or aggiunta or conferma or _INTENTO_AGGIUNGI.match(testo)):
        return None

    from flask import current_app, g, session
    from pct.clienti import RiferimentoProcedimento
    from pct.condivisione import RuoloCondivisione
    from pct.ora_italiana import oggi_roma
    from pct.pec_case_identity import ufficio_giudiziario_corrisponde
    from pct.template_atti_lex_service import clienti_per_riferimento, normalize_text
    from web.helpers import get_clienti, get_fascicoli
    from web.services.clienti_visibilita import loader_clienti_visibili

    def risposta(messaggio: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type=_AMBITO)
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Clienti e Anagrafiche IUSENTRA", "renderer_blocks": blocchi}
        return payload

    def scheda(titolo: str, sottotitolo: str, url: str, campi: tuple) -> dict:
        return {
            "type": "client_card", "title": titolo, "subtitle": sottotitolo, "url": url,
            "fields": [{"label": label, "value": valore} for label, valore in campi if valore],
        }

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("clienti.leggi"):
        return risposta("Il profilo attivo non consente di consultare i clienti.")
    if not lettura and not utente.ha_permesso("clienti.scrivi"):
        return risposta("Il profilo attivo non consente di aggiornare la scheda cliente.")
    if not (lettura or aggiunta or conferma):
        return risposta("Indica il cliente, poi gli estremi nel formato “RG 123/2026 presso il Tribunale di Milano” separati da un punto e virgola. Puoi aggiungere la data di apertura e una descrizione.")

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
        riferimento = (lettura or aggiunta)[1]
        visibili = loader_clienti_visibili(lambda: archivio)().tutti(stato=None)
        candidati = clienti_per_riferimento(visibili, normalize_text(riferimento))
        if len(candidati) != 1:
            return risposta("Indica una sola scheda cliente per ID, codice fiscale o denominazione e partita IVA.")
        cliente = candidati[0]

    if not cliente:
        return risposta("La scheda cliente non è più accessibile.")
    url = f"/clienti/{quote(str(cliente.id), safe='')}"
    if lettura:
        blocchi = [scheda(
            f"RG {voce.numero_rg}/{voce.anno}", "Annotazione nella scheda cliente", url, (
                ("Ufficio giudiziario", voce.tribunale), ("Descrizione", voce.descrizione),
                ("Data apertura", voce.data_apertura), ("Data chiusura", voce.data_chiusura),
                ("Stato", "Attivo" if voce.attivo else "Chiuso"),
            ),
        ) for voce in cliente.procedimenti]
        if utente.ha_permesso("fascicoli.leggi"):
            blocchi.extend(scheda(
                fascicolo.titolo, "Fascicolo collegato",
                f"/fascicoli/{quote(str(fascicolo.id), safe='')}", (
                    ("Registro generale", fascicolo.rg_completo),
                    ("Ufficio giudiziario", fascicolo.tribunale), ("Stato", fascicolo.stato.value),
                ),
            ) for fascicolo in get_fascicoli().tutti(archiviati=True) if fascicolo.id_cliente == cliente.id)
        return risposta(
            f"Procedimenti di «{cliente.nome_completo}»." if blocchi else "Nessun procedimento visibile per questo cliente.",
            blocchi,
        )

    scrivibile = runtime.get("cliente_accessibile")
    if not callable(scrivibile) or not scrivibile(cliente.id, RuoloCondivisione.SCRITTURA):
        return risposta("La scheda cliente non è accessibile in scrittura.")
    revisione = revisione_cliente(cliente)
    if conferma:
        if revisione != proposta["revisione"]:
            return risposta("La scheda cliente è cambiata. Riapri la proposta.")
        dati = proposta["procedimento"]
    else:
        _, numero, anno, ufficio, apertura, descrizione = aggiunta.groups()
        try:
            data_apertura = date.fromisoformat(apertura) if apertura else oggi_roma()
        except ValueError:
            return risposta("Indica una data di apertura valida nel formato AAAA-MM-GG.")
        ufficio = ufficio.strip().strip('«»“”"')
        if not int(numero) or not int(anno) or len(normalize_text(ufficio).split()) < 2:
            return risposta("Indica numero di ruolo, anno e denominazione completa dell’ufficio giudiziario.")
        dati = {
            "numero_rg": str(int(numero)), "anno": int(anno), "tribunale": ufficio,
            "descrizione": (descrizione or "").strip(), "data_apertura": data_apertura.isoformat(),
        }

    oggetto = RiferimentoProcedimento(**dati)
    if any(
        str(voce.numero_rg).strip().lstrip("0") == oggetto.numero_rg and str(voce.anno) == str(oggetto.anno)
        and (normalize_text(voce.tribunale) == normalize_text(oggetto.tribunale)
             or ufficio_giudiziario_corrisponde(voce.tribunale, oggetto.tribunale))
        for voce in cliente.procedimenti
    ):
        return risposta("Un procedimento con questi estremi e ufficio giudiziario è già annotato per il cliente.")

    rg = f"RG {oggetto.numero_rg}/{oggetto.anno}"
    blocco = scheda(rg, cliente.nome_completo, url, (
        ("ID cliente", cliente.id), ("Ufficio giudiziario", oggetto.tribunale),
        ("Data apertura", oggetto.data_apertura), ("Descrizione", oggetto.descrizione),
    ))
    if conferma:
        try:
            archivio.aggiungi_procedimento(cliente.id, oggetto)
        except (ValueError, KeyError) as exc:
            return risposta(str(exc))
        runtime["audit"]("clienti.procedimento.aggiungi", "cliente", cliente.id, dettagli=rg)
        runtime["sync_pubblica"]("modifica", "clienti", cliente.id)
        return risposta(f"{rg} annotato nella scheda di «{cliente.nome_completo}».", [blocco])

    nonce = secrets.token_hex(12)
    crea_conferma(_AMBITO, nonce, {
        "utente": str(utente.id), "studio": studio, "creato": time.time(),
        "cliente": cliente.id, "revisione": revisione, "procedimento": dati,
    })
    blocco["actions"] = [{
        "label": "Conferma aggiunta procedimento cliente", "kind": "mutation", "requires_confirmation": True,
        "prompt": f"Conferma aggiunta procedimento cliente {nonce}",
    }]
    return risposta("Verifica il cliente, il registro generale e l’ufficio giudiziario prima di confermare.", [blocco])
