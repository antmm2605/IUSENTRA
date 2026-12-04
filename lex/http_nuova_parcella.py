"""Predispone parcella, fattura o proforma nel modulo nativo."""
from __future__ import annotations

import json
import re
import secrets
import time
from urllib.parse import urlencode

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload

_RICHIESTA = re.compile(
    r"(?:prepara(?:mi)?|crea|genera(?:mi)?)\s+(?:(?:la|una)\s+)?(?P<tipo>parcella|fattura|proforma)"
    r"\s+(?:(?:(?:per (?:il )?|del )?cliente\s+|per\s+(?!(?:il\s+)?fascicolo\b))(?P<cliente>.+?)"
    r"(?:\s+(?:nel|del) fascicolo\s+(?P<fascicolo>.+?))?"
    r"|(?:per (?:il )?|nel |del )fascicolo\s+(?P<solo_fascicolo>.+?))"
    r"(?P<voci>\s+(?:con\s+)?voc[ei]\s+.+)?",
    re.I,
)
_AMBITO = "nuova_parcella"
_CONFERMA = re.compile(r"conferma salvataggio bozza di fatturazione ([a-f0-9]{24})", re.I)

_TESTO = r'(?:"([^"\r\n]+)"|“([^”\r\n]+)”|«([^»\r\n]+)»)'
VOCE_PARCELLA = re.compile(
    r"\s+(?:(?:con|e)\s+)?voc[ei]\s+" + _TESTO
    + r"\s+(?:da|di|importo)\s+(?:€\s*)?(\d{1,8}(?:[.,]\d{1,2})?)\s*(?:euro|€)?"
    r"(?:\s+quantit[àa]\s+(\d{1,5}(?:[.,]\d{1,2})?))?"
    r"(?:\s+tipo\s+(onorario|spese|anticipo|altro))?(?=\s+|$)",
    re.I,
)
_ESEMPIO = (
    "Indica le voci con descrizione tra virgolette e importo unitario. "
    "Per esempio «Prepara una proforma per il cliente Mario Rossi con voce “Colloquio” da 150 euro»."
)


def dati_voce_parcella(voce: re.Match[str], *, consenti_zero: bool = False) -> dict[str, str] | None:
    descrizione = next(valore.strip() for valore in voce.groups()[:3] if valore is not None)
    importo = voce[4].replace(",", ".")
    quantita = (voce[5] or "1").replace(",", ".")
    if not descrizione or len(descrizione) > 160 or (not consenti_zero and float(importo) <= 0) or float(quantita) <= 0:
        return None
    return {
        "descrizione": descrizione, "quantita": quantita, "prezzo_unitario": importo,
        "tipo": (voce[6] or "onorario").upper(),
    }


def nuova_parcella_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    testo = question.strip().rstrip(".!?").rstrip()
    richiesta = _RICHIESTA.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo)
    if not (richiesta or conferma):
        return None

    from flask import g, session
    from pct.template_atti_lex_service import clienti_per_riferimento, normalize_text
    from web.helpers import get_clienti, get_fascicoli
    from web.services.clienti_visibilita import loader_clienti_visibili

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type=_AMBITO)
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Parcelle e Fatture IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(f"fatturazione.{azione}") for azione in ("leggi", "scrivi")):
        return risposta("Il profilo attivo non consente di predisporre documenti di fatturazione.")

    clienti_visibili = loader_clienti_visibili(get_clienti)
    if conferma:
        return _conferma_bozza(risposta, conferma[1].casefold(), utente, clienti_visibili())

    righe = []
    testo_voci = richiesta["voci"] or ""
    if not testo_voci and re.search(r"\b(?:con )?voc[ei]\b", richiesta["cliente"] or richiesta["fascicolo"] or richiesta["solo_fascicolo"] or "", re.I):
        return risposta(_ESEMPIO)
    while testo_voci:
        voce = VOCE_PARCELLA.match(testo_voci)
        if not voce or len(righe) == 5:
            return risposta(_ESEMPIO + " Puoi predisporre fino a cinque voci.")
        riga = dati_voce_parcella(voce)
        if riga is None:
            return risposta("Usa una descrizione da 1 a 160 caratteri, un importo positivo e una quantità positiva.")
        righe.append(riga)
        testo_voci = testo_voci[voce.end():]

    fascicolo = None
    riferimento_fascicolo = richiesta["fascicolo"] or richiesta["solo_fascicolo"]
    if riferimento_fascicolo or fascicolo_id:
        if not utente.ha_permesso("fascicoli.leggi"):
            return risposta("Il profilo attivo non consente di consultare il fascicolo.")
        candidati = fascicoli_per_riferimento(
            get_fascicoli(), (riferimento_fascicolo or "").strip(' “„”«»"'), fascicolo_id,
        )
        if len(candidati) != 1:
            return risposta("Indica un solo fascicolo visibile, usando il titolo, l’ID o il RG con l’ufficio giudiziario.")
        fascicolo = candidati[0]

    repository = clienti_visibili()
    if richiesta["cliente"]:
        nome = normalize_text(richiesta["cliente"].strip(' “„”«»"'))
        candidati = clienti_per_riferimento(repository.tutti(stato=None), nome)
        if len(candidati) != 1:
            return risposta("Indica un solo cliente visibile, usando il nome completo, il codice fiscale o l’ID.")
        cliente = candidati[0]
    else:
        cliente = repository.get(fascicolo.id_cliente) if fascicolo and fascicolo.id_cliente else None
        if not cliente:
            return risposta("Il fascicolo deve essere collegato a un cliente visibile.")
    if fascicolo and fascicolo.id_cliente != cliente.id:
        return risposta("Il fascicolo selezionato e il cliente indicato appartengono a schede diverse.")

    tipo = richiesta["tipo"].casefold()
    query = {"id_cliente": cliente.id, "documento_operativo": "PROFORMA" if tipo == "proforma" else "FATTURA"}
    if fascicolo:
        query["id_fascicolo"] = fascicolo.id
    href = "/fatturazione/nuova?" + urlencode(query)
    if righe:
        href += "#voci-lex?" + urlencode({"voci": json.dumps(righe, ensure_ascii=False, separators=(",", ":"))})
    campi = [{"label": "Cliente", "value": cliente.nome_completo}]
    if fascicolo:
        campi.append({"label": "Fascicolo", "value": fascicolo.titolo})
    azioni = [{"label": "Apri il modulo di fatturazione", "href": href}]
    if righe:
        from pct.formatting import format_date_it, format_euro_it

        dati, revisione = _dati_bozza(utente, cliente, fascicolo, query, righe)
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {
            "utente": str(utente.id), "studio": session.get("tenant_slug"), "creato": time.time(),
            "query": query, "voci": righe, "revisione": revisione,
        })
        campi.extend({"label": riga["descrizione"], "value": f"{riga['quantita'].replace('.', ',')} × {format_euro_it(riga['prezzo_unitario'])}"}
                     for riga in righe)
        campi.extend([
            {"label": "Regime fiscale", "value": dati["dati_personalizzati"]["document"]["regime_fiscale"]},
            {"label": "Data documento", "value": format_date_it(dati["data_emissione"])},
            {"label": "Scadenza pagamento", "value": format_date_it(dati["data_scadenza"])},
        ])
        campi.extend({"label": label, "value": "Sì" if dati["opzioni_fiscali"].get(chiave) else "No"}
                     for chiave, label in (("applica_iva", "IVA"), ("applica_cassa", "Cassa"),
                                           ("applica_ritenuta", "Ritenuta"), ("applica_bollo", "Bollo")))
        campi.append({"label": "Spese generali", "value": f"{dati['percentuale_spese_generali']}%"})
        azioni.append({"label": "Conferma salvataggio in bozza", "kind": "mutation", "requires_confirmation": True,
                       "prompt": f"Conferma salvataggio bozza di fatturazione {nonce}"})
    return risposta(f"Ho preparato la {tipo}. Verifica i dati del cliente e le voci prima di salvare la bozza.", [
        {"type": "client_card", "title": f"Nuova {tipo}", "fields": campi},
        {"type": "actions", "title": "Parcelle e Fatture", "items": azioni},
    ])


def _dati_bozza(utente, cliente, fascicolo, query, righe):
    from web.blueprints.api_v1_react import _fatturazione_runtime_config
    from web.services.deposito_route_helpers import revisione_pacchetto
    from web.services.react_fatturazione_bridge import _TOP_LEVEL_FIELDS, _new_form_payload, _regime_blocks_vat

    config = _fatturazione_runtime_config()
    defaults = _new_form_payload(
        clienti=[cliente], fascicoli=[fascicolo] if fascicolo else [], query=query, preventivo=None,
        current_user=utente, config=config, next_number="",
    )["defaults"]
    dati = {chiave: valore for chiave, valore in defaults.items() if chiave in _TOP_LEVEL_FIELDS}
    personalizzati = defaults["dati_personalizzati"]
    dati["dati_personalizzati"] = {chiave: personalizzati[chiave] for chiave in ("transmission", "recipient", "document", "payment")}
    if _regime_blocks_vat(dati["dati_personalizzati"]):
        dati["opzioni_fiscali"]["applica_iva"] = False
    dati["voci"] = righe
    return dati, revisione_pacchetto([dati, personalizzati["studio"], config["FATTURAZIONE_DEFAULTS"]])


def _conferma_bozza(risposta, nonce, utente, clienti):
    from flask import current_app, session

    from web.blueprints.api_v1_react import fatturazione_nuova_crea
    from web.helpers import get_fascicoli

    percorso = percorso_conferma(_AMBITO, nonce)
    try:
        proposta = json.loads(percorso.read_text(encoding="utf-8"))
        if (proposta["utente"] != str(utente.id) or proposta["studio"] != session.get("tenant_slug")
                or time.time() - proposta["creato"] > TTL):
            return risposta("La conferma non è più valida. Riapri la bozza.")
        query = proposta["query"]
        cliente = clienti.get(query["id_cliente"])
        if not cliente:
            return risposta("Il cliente non è più accessibile.")
        fascicolo = None
        if id_fascicolo := query.get("id_fascicolo"):
            candidati = fascicoli_per_riferimento(get_fascicoli(), f"ID {id_fascicolo}") if utente.ha_permesso("fascicoli.leggi") else []
            if len(candidati) != 1 or candidati[0].id_cliente != cliente.id:
                return risposta("Il fascicolo non è più accessibile o è collegato a un altro cliente.")
            fascicolo = candidati[0]
        dati, revisione = _dati_bozza(utente, cliente, fascicolo, query, proposta["voci"])
        if revisione != proposta["revisione"]:
            return risposta("I dati cliente o le impostazioni di fatturazione sono cambiati. Riapri la bozza.")
        percorso.unlink()
    except FileNotFoundError:
        return risposta("La conferma non è più valida. Riapri la bozza.")

    esito = current_app.make_response(fatturazione_nuova_crea(dati_lex=dati)).get_json() or {}
    if not esito.get("ok"):
        errori = list((esito.get("errors") or {}).values())
        return risposta(" ".join(filter(None, [esito.get("message"), *errori])) or "Il gestionale non ha salvato la bozza.")
    return risposta(esito["message"], [{"type": "actions", "title": "Bozza di fatturazione", "items": [
        {"label": "Apri la bozza in IUSENTRA", "href": esito["redirect_href"]},
    ]}])
