"""Predispone parcella, fattura o proforma nel modulo nativo."""
from __future__ import annotations

import json
import re
from urllib.parse import urlencode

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
    richiesta = _RICHIESTA.fullmatch(question.strip().rstrip(".!?").rstrip())
    if not richiesta:
        return None

    from flask import g
    from pct.template_atti_lex_service import clienti_per_riferimento, normalize_text
    from web.helpers import get_clienti, get_fascicoli
    from web.services.clienti_visibilita import loader_clienti_visibili

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="nuova_parcella")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Parcelle e Fatture IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(f"fatturazione.{azione}") for azione in ("leggi", "scrivi")):
        return risposta("Il profilo attivo non consente di predisporre documenti di fatturazione.")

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

    repository = loader_clienti_visibili(get_clienti)()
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
    if righe:
        campi.append({"label": "Voci da verificare", "value": str(len(righe))})
    return risposta(f"Ho preparato la {tipo}. Verifica i dati del cliente e le voci nel modulo, poi conferma la creazione.", [
        {"type": "client_card", "title": f"Nuova {tipo}", "fields": campi},
        {"type": "actions", "title": "Parcelle e Fatture", "items": [{
            "label": "Apri il modulo di fatturazione", "href": href,
        }]},
    ])
