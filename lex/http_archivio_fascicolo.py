"""Apre il comando nativo per modificare lo stato di un fascicolo identificato."""
from __future__ import annotations

import re
from urllib.parse import quote, urlencode

from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload

_RICHIESTA = re.compile(
    r"\s*(archivia|ripristina|riapri|sospendi|riprendi|definisci)\s+(?:il\s+)?fascicolo(?:\s+(.+?))?\s*[.!?]?\s*$",
    re.I,
)


_TESTO_DEFINIZIONE = r'(?:"[^"\r\n]+"|“[^”\r\n]+”|«[^»\r\n]+»)'
_DEFINIZIONE = re.compile(
    rf"(?P<riferimento>.*?)\s*\b(?:con\s+)?esito(?:\s+finale)?\s+(?P<esito_finale>{_TESTO_DEFINIZIONE})"
    rf"(?:\s+motivo\s+(?P<motivo>{_TESTO_DEFINIZIONE}))?(?:\s+note\s+(?P<note>{_TESTO_DEFINIZIONE}))?",
    re.I,
)

def archivio_fascicolo_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    match = _RICHIESTA.fullmatch(question)
    if not match:
        return None

    from pct.fascicoli import StatoFascicolo
    from web.helpers import get_fascicoli
    from web.services.permessi_route import utente_ha_permesso

    def risposta(testo: str, blocco: dict | None = None, azioni: tuple = ()) -> dict:
        payload = direct_answer_payload(question, testo, query_type="archivio_fascicolo")
        if blocco:
            blocchi = [blocco]
            if azioni:
                blocchi.append({"type": "actions", "items": list(azioni)})
            payload["lex_unified_chat"] = {"engine": "Fascicoli IUSENTRA", "renderer_blocks": blocchi}
        return payload

    azione, riferimento = match.groups()
    azione = azione.casefold()
    nuovo_stato = {"sospendi": StatoFascicolo.SOSPESO, "riprendi": StatoFascicolo.IN_CORSO}.get(azione)
    definisci = azione == "definisci"
    permesso = "fascicoli.scrivi" if nuovo_stato or definisci else "fascicoli.archivia"
    if not all(utente_ha_permesso(chiave) for chiave in ("fascicoli.leggi", permesso)):
        return risposta("Il profilo attivo non consente questa modifica di stato del fascicolo.")
    dati_definizione = {}
    if definisci:
        richiesta_definizione = _DEFINIZIONE.fullmatch(riferimento or "")
        if richiesta_definizione is None:
            return risposta("Indica l’esito finale tra virgolette. Puoi aggiungere motivo e note, ciascuno tra virgolette.")
        riferimento = richiesta_definizione["riferimento"]
        dati_definizione = {
            chiave: testo[1:-1].strip()
            for chiave in ("esito_finale", "motivo", "note")
            if (testo := richiesta_definizione[chiave])
        }
        if not dati_definizione.get("esito_finale") or any(len(v) > 500 for v in dati_definizione.values()):
            return risposta("Indica un esito finale e usa al massimo 500 caratteri per ciascun campo della definizione.")
    riferimento = (riferimento or "").strip(' “„”«»"')
    if not riferimento and not fascicolo_id:
        return risposta("Indica il titolo, il numero interno o il numero di RG con anno e ufficio giudiziario.")
    try:
        pratiche = fascicoli_per_riferimento(get_fascicoli(), riferimento, fascicolo_id)
    except Exception:
        from flask import current_app

        current_app.logger.exception("Lex non ha potuto risolvere il fascicolo per il cambio di stato")
        return risposta("La ricerca del fascicolo non è disponibile in questa richiesta.")
    if not pratiche:
        return risposta("Non ho trovato un fascicolo visibile corrispondente a tutti gli estremi indicati.")
    if len(pratiche) > 1:
        return risposta("Più fascicoli corrispondono. Aggiungi l’ufficio giudiziario dopo il numero e l’anno di RG oppure indica il numero interno.")

    fascicolo = pratiche[0]
    stato = StatoFascicolo(fascicolo.stato)
    fid = quote(str(fascicolo.id), safe="")
    href = f"/fascicoli/{fid}#gestione"
    azioni = ()
    if definisci:
        if stato == StatoFascicolo.ARCHIVIATO:
            return risposta("Il fascicolo risulta già archiviato.")
        href += "?" + urlencode({"id": fascicolo.id, "stato_attuale": stato.value, **dati_definizione})
        comando = "Definisci"
        istruzione = "Verifica esito, motivo e note nel modulo Gestione fascicolo e conferma con «Definisci»."
    elif nuovo_stato:
        if stato == nuovo_stato:
            return risposta(f"Il fascicolo risulta già {stato.value.replace('_', ' ').lower()}.")
        consentiti = {StatoFascicolo.APERTO, StatoFascicolo.IN_CORSO} if azione == "sospendi" else {StatoFascicolo.SOSPESO}
        if stato not in consentiti:
            return risposta("Lo stato attuale del fascicolo non consente l’operazione richiesta.")
        href += "?" + urlencode({"id": fascicolo.id, "stato_attuale": stato.value, "stato": nuovo_stato.value})
        comando = "Aggiorna stato"
        istruzione = f"Verifica la proposta «{nuovo_stato.value.replace('_', ' ').capitalize()}» e conferma con «{comando}»."
    else:
        archivia = azione == "archivia"
        if archivia and stato == StatoFascicolo.ARCHIVIATO:
            return risposta("Il fascicolo risulta già archiviato.")
        if not archivia and stato != StatoFascicolo.ARCHIVIATO:
            return risposta("Il comando Ripristina è disponibile per i fascicoli archiviati.")
        comando = "Archivia con ZIP" if archivia else "Ripristina"
        istruzione = "Apri Gestione fascicolo oppure prepara la conferma in chat."
        azioni = ({
            "label": "Prepara archiviazione in chat" if archivia else "Prepara ripristino in chat",
            "prompt": f"{'Archivia' if archivia else 'Ripristina'} in chat il fascicolo id {fascicolo.id}",
        },)

    if definisci or nuovo_stato:
        comando_chat = f"{azione.capitalize()} in chat il fascicolo id {fascicolo.id}"
        if definisci:
            comando_chat += f' con esito «{dati_definizione["esito_finale"]}»'
            for campo in ("motivo", "note"):
                if campo in dati_definizione:
                    comando_chat += f' {campo} «{dati_definizione[campo]}»'
        azioni = ({"label": "Prepara cambio di stato in chat", "prompt": comando_chat},)

    identificativi = [
        {"label": label, "value": valore}
        for label, valore in (
            ("Numero interno", fascicolo.numero),
            ("RG", fascicolo.rg_completo),
            ("Ufficio giudiziario", fascicolo.tribunale),
            ("Stato", stato.value.replace("_", " ").capitalize()),
        )
        if valore
    ]
    etichette = {"esito_finale": "Esito finale", "motivo": "Motivo", "note": "Note"}
    identificativi.extend({"label": etichette[chiave], "value": valore} for chiave, valore in dati_definizione.items())
    return risposta(istruzione, {
        "type": "client_card",
        "title": fascicolo.titolo,
        "fields": identificativi,
        "actions": [{"label": f"Vai a {comando}", "href": href}],
    }, azioni)
