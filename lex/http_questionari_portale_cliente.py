"""Consultazione di questionari, risposte e valutazioni del Portale Clienti."""
from __future__ import annotations

import re

from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload
from .portale_cliente_link import url_portale_cliente

_LEGGI = r"(?:elenca(?:mi)?|mostra(?:mi)?|leggi(?:mi)?)"
_LISTA = re.compile(
    rf"{_LEGGI} (?:i |le )?(questionari|sondaggi|valutazioni) (?:del|nel) Portale Clienti del fascicolo"
    r"\s+(.+?)(?: pagina ([1-9]\d{0,3}))?",
    re.I,
)
_QUESTIONARIO = re.compile(
    rf"{_LEGGI} (?:il )?questionario ID ([a-z0-9_-]+) (?:del|nel) Portale Clienti del fascicolo\s+(.+)",
    re.I,
)
_PER_PAGINA = 12


def questionari_portale_cliente_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".!?")
    elenco = _LISTA.fullmatch(testo)
    dettaglio = _QUESTIONARIO.fullmatch(testo)
    if not (elenco or dettaglio):
        return None

    from flask import current_app, g
    from pct.client_portal import json_loads
    from pct.condivisione import RuoloCondivisione
    from web.helpers import get_fascicoli
    from web.services.react_client_portal_bridge import _current_tenant_id, _iso_to_rome_label, repository_for_current_request

    def risposta(messaggio: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="questionari_portale_cliente")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Portale Clienti IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("clienti.leggi", "fascicoli.leggi")):
        return risposta("Il profilo attivo non consente di consultare questionari e sondaggi del portale.")
    candidati = fascicoli_per_riferimento(get_fascicoli(), (elenco or dettaglio)[2])
    if len(candidati) != 1:
        return risposta("Indica un solo fascicolo visibile. Se il RG è condiviso, specifica l’ufficio giudiziario.")
    fascicolo = candidati[0]
    accessibile = (current_app.extensions.get("core_runtime") or {}).get("cliente_accessibile")
    if not fascicolo.id_cliente or not callable(accessibile) or not accessibile(fascicolo.id_cliente, RuoloCondivisione.LETTURA):
        return risposta("La cartella del cliente collegato non è accessibile.")

    repo = repository_for_current_request()
    tenant_id = _current_tenant_id()
    pratica = repo.pratica_del_fascicolo(tenant_id, fascicolo.id)
    if not pratica or pratica["client_id"] != fascicolo.id_cliente:
        return risposta("Per questo fascicolo non risulta una pratica nel Portale Clienti.")
    url = url_portale_cliente(fascicolo.id_cliente, pratica["id"])
    questionari = bool(dettaglio or elenco[1].casefold() == "questionari")
    righe = (repo.questionari_della_pratica(tenant_id, pratica["id"]) if questionari
             else repo.sondaggi_della_pratica(tenant_id, pratica["id"]))

    def scheda(voce: dict) -> dict:
        dati = [("ID questionario" if questionari else "ID sondaggio", voce["id"]),
                ("Inviato il", _iso_to_rome_label(voce["submitted_at"]))]
        titolo = voce["title"] if questionari else "Valutazione del cliente"
        if questionari:
            dati.append(("Stato", str(voce["status"]).capitalize()))
        else:
            dati.extend([("Valutazione", f"{voce['rating']} su 5"), ("Commento", voce["comment"])])
        return {
            "type": "client_card", "title": titolo, "subtitle": fascicolo.titolo, "url": url,
            "fields": [{"label": label, "value": valore} for label, valore in dati if valore],
        }

    if dettaglio:
        voce = next((riga for riga in righe if riga["id"] == dettaglio[1]), None)
        if not voce:
            return risposta("Il questionario indicato non appartiene alla pratica.")
        domande = json_loads(voce["questions_json"], [])
        risposte = json_loads(voce["responses_json"], {})
        if not isinstance(domande, list) or not isinstance(risposte, dict):
            return risposta("Le risposte registrate non sono leggibili.", [scheda(voce)])
        blocchi = [scheda(voce)]
        chiavi = set()
        for domanda in domande:
            if not isinstance(domanda, dict) or not domanda.get("id"):
                continue
            chiave = str(domanda["id"])
            chiavi.add(chiave)
            valore = risposte.get(chiave)
            blocchi.append({
                "type": "document_text", "title": domanda.get("label") or chiave,
                "text": "Risposta assente." if valore is None or valore == "" else str(valore),
            })
        blocchi.extend({"type": "document_text", "title": chiave, "text": str(valore)}
                       for chiave, valore in risposte.items() if chiave not in chiavi)
        return risposta(f"Questionario «{voce['title']}».", blocchi)

    categoria = "Questionari" if questionari else "Sondaggi"
    if not righe:
        return risposta(f"Nessun {('questionario' if questionari else 'sondaggio')} nella pratica del portale.")
    pagina = int(elenco[3] or 1)
    pagine = (len(righe) + _PER_PAGINA - 1) // _PER_PAGINA
    if pagina > pagine:
        return risposta(f"La pagina richiesta non è disponibile. Le pagine sono {pagine}.")
    blocchi = []
    inizio = (pagina - 1) * _PER_PAGINA
    for voce in righe[inizio:inizio + _PER_PAGINA]:
        blocco = scheda(voce)
        if questionari:
            blocco["actions"] = [{
                "label": "Leggi il questionario", "prompt": (
                    f"Leggi il questionario ID {voce['id']} nel Portale Clienti del fascicolo ID {fascicolo.id}"
                ),
            }]
        blocchi.append(blocco)
    pulsanti = [{"label": label, "prompt": f"Mostra i {categoria.lower()} del Portale Clienti del fascicolo ID {fascicolo.id} pagina {numero}"}
                for label, numero in (("Pagina precedente", pagina - 1), ("Pagina successiva", pagina + 1))
                if 1 <= numero <= pagine]
    if pulsanti:
        blocchi.append({"type": "actions", "title": categoria, "items": pulsanti})
    return risposta(f"{categoria} per «{fascicolo.titolo}». Pagina {pagina} di {pagine}.", blocchi)
