"""Lettura dell'archivio Parcelle e Fatture con i filtri della richiesta."""
from __future__ import annotations

import re
from datetime import date
from urllib.parse import urlencode

from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload
from .periodo_consultazione import LIMITI_DATE, estrai_periodo_con_limiti

_LISTA = re.compile(
    r"(?P<verbo>elenca(?:mi)?|mostra(?:mi)?|consulta|quali sono|esporta|scarica(?:mi)?)\s+"
    r"(?:(?:le|i|il)\s+|l['’])?"
    r"(?P<tipo>parcelle(?: e fatture)?|fatture|proforma|documenti di fatturazione|archivio fatturazione|bozze (?:di fatturazione|di proforma|di fatture))(?!\w)"
    r"(?:\s+(?P<stato>in bozza|bozze|emesse|pagate|incassate|scadute|annullate))?"
    r"(?:\s+(?:del cliente|per il cliente)\s+(?P<cliente>.+?))?"
    r"(?:\s+(?:del fascicolo|della pratica)\s+(?P<fascicolo>.+?))?"
    r"(?:\s+(?:del|dell['’]anno|per il)\s*(?P<anno>\d{4}))?"
    rf"(?P<periodo>\s+{LIMITI_DATE})?"
    r"(?:\s+pagina (?P<pagina>[1-9]\d{0,4}))?(?:\s+in csv)?",
    re.I,
)
_STATI = {
    "in bozza": "BOZZA", "bozze": "BOZZA", "emesse": "EMESSA", "pagate": "PAGATA",
    "incassate": "PAGATA", "scadute": "SCADUTA", "annullate": "ANNULLATA",
}
_PER_PAGINA = 8


def elenco_fatture_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    richiesta = _LISTA.fullmatch(question.strip().rstrip(".!?").rstrip())
    if not richiesta:
        return None

    from flask import current_app, g
    from pct.template_atti_lex_service import clienti_per_riferimento, normalize_text
    from web.helpers import get_clienti, get_fascicoli, get_fatturazione
    from web.services.clienti_visibilita import loader_clienti_visibili
    from web.services.react_fatturazione_bridge import (
        _invoice_record, documenti_archivio_visibili, href_export_fatturazione,
    )

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="elenco_fatture")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Parcelle e Fatture IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fatturazione.leggi"):
        return risposta("Il profilo attivo non consente di consultare parcelle e fatture.")

    tipo_richiesto = richiesta["tipo"].casefold()
    filtri = {}
    if richiesta["stato"]:
        filtri["stato"] = _STATI[richiesta["stato"].casefold()]
    if tipo_richiesto.startswith("bozze "):
        if filtri.get("stato") not in {None, "BOZZA"}:
            return risposta("Scegli le bozze oppure uno stato diverso per i documenti.")
        filtri["stato"] = "BOZZA"
    if richiesta["anno"]:
        filtri["anno_documenti"] = richiesta["anno"]
    if richiesta["periodo"]:
        try:
            periodo = estrai_periodo_con_limiti(richiesta["periodo"], date.today())
        except ValueError:
            return risposta("Indica date valide per consultare i documenti.")
        if periodo is None or periodo[0] != 0:
            return risposta("Indica una data iniziale, finale o entrambe.")
        _, dal, al = periodo
        if dal and al and al < dal:
            return risposta("La data iniziale deve precedere o coincidere con quella finale.")
        if dal:
            filtri["data_da"] = dal.isoformat()
        if al:
            filtri["data_a"] = al.isoformat()
    tipo = {
        "fatture": "fattura", "proforma": "proforma",
        "bozze di fatture": "fattura", "bozze di proforma": "proforma",
    }.get(tipo_richiesto)
    if tipo:
        filtri["tipo_documento"] = tipo

    try:
        clienti_ammessi = loader_clienti_visibili(get_clienti)().tutti(stato=None)
        clienti = {cliente.id: cliente for cliente in clienti_ammessi}
        if richiesta["cliente"]:
            riferimento = normalize_text(richiesta["cliente"].strip(' “„”«»"'))
            corrispondenti = clienti_per_riferimento(clienti_ammessi, riferimento)
            if len(corrispondenti) != 1:
                return risposta("Indica un solo cliente visibile, usando il nome completo, il codice fiscale o l’ID.")
            filtri["id_cliente"] = corrispondenti[0].id
        puo_leggere_fascicoli = utente.ha_permesso("fascicoli.leggi")
        gestore_fascicoli = get_fascicoli() if puo_leggere_fascicoli else None
        if richiesta["fascicolo"] or fascicolo_id:
            if not puo_leggere_fascicoli:
                return risposta("Il profilo attivo non consente di consultare i fascicoli.")
            candidati = fascicoli_per_riferimento(
                gestore_fascicoli, (richiesta["fascicolo"] or "").strip(' “„”«»"'), fascicolo_id,
            )
            if len(candidati) != 1:
                return risposta("Indica un solo fascicolo visibile, usando ID, titolo o RG con ufficio giudiziario.")
            filtri["id_fascicolo"] = candidati[0].id

        records, fascicoli = documenti_archivio_visibili(
            get_fatturazione().tutte(), filtri, clienti=clienti,
            carica_fascicolo=gestore_fascicoli.get if gestore_fascicoli is not None else None,
        )
    except Exception:
        current_app.logger.exception("Lettura dell’archivio fatturazione da Lex non riuscita")
        return risposta("L’archivio delle fatture non è disponibile. Riprova il caricamento.")

    if richiesta["verbo"].casefold().startswith(("esporta", "scarica")):
        return risposta(f"Documenti di fatturazione nel CSV {len(records)}.", [{
            "type": "actions", "title": "Parcelle e Fatture",
            "items": [{"label": "Scarica il CSV di fatturazione", "href": href_export_fatturazione(filtri)}],
        }])

    if not records:
        return risposta("Non risultano documenti di fatturazione visibili con questi filtri.")
    pagina = int(richiesta["pagina"] or 1)
    pagine = (len(records) + _PER_PAGINA - 1) // _PER_PAGINA
    if pagina > pagine:
        return risposta(f"I documenti corrispondenti sono disponibili in {pagine} pagine.")
    offset = (pagina - 1) * _PER_PAGINA
    blocchi = []
    links = []
    for documento in records[offset:offset + _PER_PAGINA]:
        voce = _invoice_record(documento, clienti, fascicoli)
        campi = (
            ("Cliente", "customerName"), ("Fascicolo", "caseReference"), ("Stato", "stateLabel"),
            ("Emissione", "issuedAt"), ("Scadenza", "dueAt"), ("Pagamento", "paidAt"),
            ("Importo", "amountDisplay"), ("Incassato", "receivedDisplay"), ("Residuo", "residualDisplay"),
        )
        scheda = {"type": "client_card", "title": f"{voce['documentKindLabel']} · {voce['number']}", "fields": [
            {"label": nome, "value": voce[chiave]} for nome, chiave in campi if voce.get(chiave)
        ]}
        if voce["id"]:
            genere = "proforma" if voce["isProforma"] else "fattura"
            scheda["actions"] = [
                {"label": "Leggi il dettaglio", "prompt": f"Mostra la {genere} ID {voce['id']}"},
                {"label": "Scarica PDF", "href": voce["pdfHref"]},
            ]
        blocchi.append(scheda)
        if voce["detailHref"]:
            dettaglio = "/fatturazione?" + urlencode({**filtri, "id_documento": voce["id"]})
            links.append({"label": f"Apri {voce['number']}", "href": dettaglio})
    href = f"/fatturazione?{urlencode(filtri)}" if filtri else "/fatturazione"
    if fascicolo_id and not richiesta["fascicolo"]:
        verbo_paginazione = richiesta.group(0)
        pos = richiesta.end("cliente") if richiesta["cliente"] else richiesta.end("stato") if richiesta["stato"] else richiesta.end("tipo")
        base = verbo_paginazione[:pos] + f" del fascicolo ID {filtri['id_fascicolo']}" + verbo_paginazione[pos:]
    else:
        base = richiesta.group(0)
    base = re.sub(r"\s+pagina [1-9]\d{0,4}(?=\s|$)", "", base, flags=re.I)
    base = re.sub(r"\s+in csv$", "", base, flags=re.I)
    pagine_azioni = [
        {"label": label, "prompt": f"{base} pagina {numero}"}
        for label, numero in (("Pagina precedente", pagina - 1), ("Pagina successiva", pagina + 1))
        if 1 <= numero <= pagine
    ]
    blocchi.append({"type": "actions", "title": "Parcelle e Fatture", "items": [
        {"label": "Apri l’archivio fatturazione", "href": href},
        {"label": "Esporta tutti i risultati in CSV", "href": href_export_fatturazione(filtri)},
        *pagine_azioni, *links,
    ]})
    return risposta(f"Documenti di fatturazione visibili {len(records)}. Pagina {pagina} di {pagine}.", blocchi)
