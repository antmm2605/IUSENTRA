"""Consulta il riepilogo contabile annuale con le impostazioni dello studio."""
from __future__ import annotations

import re
from datetime import datetime
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from .fascicolo_accesso import fascicolo_accessibile
from .formatting.ui_payloads import direct_answer_payload

_RIEPILOGO = re.compile(
    r"(?:mostra(?:mi)?|consulta|apri)\s+(?:il\s+)?riepilogo\s+(?:annuale|dell['’]anno)"
    r"\s+(?:della\s+|di\s+)?prima nota(?:\s+(?:(?:per il|del|anno)\s+)?(\d{4}))?"
    r"(?:\s+(?:con |per i )?(primi cinque anni))?(?:\s+(?:iva )?(mensile|trimestrale))?",
    re.I,
)
_CSV = re.compile(
    r"(?:esporta|scarica(?:mi)?)\s+(?:il\s+)?registro\s+(?:iva|(?:delle\s+)?fatture emesse)"
    r"(?:\s+in csv)?(?:\s+(?:(?:per il|del|anno)\s+)?(\d{4}))?(?:\s+(mensile|trimestrale))?",
    re.I,
)
_REGISTRO = re.compile(
    r"(?:mostra(?:mi)?|consulta|elenca(?:mi)?)\s+(?:il\s+)?"
    r"(?P<oggetto>registro\s+(?:iva|(?:delle\s+)?fatture emesse)|(?:le\s+)?liquidazioni iva)"
    r"(?:\s+(?:(?:per il|del|anno)\s+)?(?P<anno>\d{4}))?"
    r"(?:\s+(?P<periodicita>mensile|trimestrale))?(?:\s+pagina (?P<pagina>[1-9]\d{0,4}))?",
    re.I,
)
_IMPORTI = {
    "compensi_incassati": "Compensi incassati",
    "spese_deducibili": "Spese deducibili",
    "contributi_previdenziali_versati": "Contributi Cassa Forense versati",
    "anticipazioni_per_clienti": "Anticipazioni per i clienti",
    "anticipazioni_rimborsate": "Anticipazioni rimborsate",
    "imposte_versate": "Imposte versate",
}
_STIMA = {
    "reddito_lavoro_autonomo": "Reddito di lavoro autonomo stimato",
    "reddito_forfettario": "Reddito forfettario",
    "contributi_dedotti": "Contributi dedotti",
    "imponibile": "Imponibile",
    "aliquota": "Aliquota imposta sostitutiva",
    "imposta_sostitutiva": "Imposta sostitutiva stimata",
}


def riepilogo_prima_nota_http_payload(question: str) -> dict | None:
    domanda = question.strip().rstrip(".!?").rstrip()
    csv = _CSV.fullmatch(domanda)
    annuale = _RIEPILOGO.fullmatch(domanda)
    registro = _REGISTRO.fullmatch(domanda)
    richiesta = annuale or csv or registro
    if not richiesta:
        return None

    from flask import current_app, g
    from pct.formatting import format_euro_it
    from web.services.contabilita_studio import riepilogo_studio

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="riepilogo_annuale_prima_nota")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Prima nota IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fatturazione.leggi"):
        return risposta("Il profilo attivo non consente di consultare il riepilogo contabile.")
    anno_indicato = registro["anno"] if registro else richiesta[1]
    anno = int(anno_indicato) if anno_indicato else datetime.now(ZoneInfo("Europe/Rome")).year
    if not 2000 <= anno <= 2100:
        return risposta("Indica un anno dal 2000 al 2100.")
    periodicita = (registro["periodicita"] if registro else csv[2] if csv else annuale[3]) or "trimestrale"
    periodicita = periodicita.casefold()
    parametri = urlencode({"anno": anno, **({"periodicita": periodicita} if periodicita == "mensile" else {})})
    export = {"label": "Scarica il registro fatture emesse", "href": f"/prima-nota/registro-iva.csv?{parametri}"}
    if csv:
        return risposta(f"Registro delle fatture emesse per il {anno}.", [{
            "type": "actions", "title": "Registro fatture emesse", "items": [export],
        }])

    if registro:
        try:
            return _consulta_registro(registro, current_app.extensions["core_runtime"], anno, periodicita, export, risposta)
        except Exception:
            current_app.logger.exception("Lettura del registro fatture emesse da Lex non riuscita")
            return risposta("Il registro delle fatture emesse non è disponibile. Riprova il caricamento.")

    startup = bool(annuale[2])
    try:
        esito = riepilogo_studio(current_app.extensions["core_runtime"], anno, startup=startup, periodicita=periodicita)
    except Exception:
        current_app.logger.exception("Lettura del riepilogo contabile da Lex non riuscita")
        return risposta("Il riepilogo contabile non è disponibile. Riprova il caricamento.")

    campi = [{"label": label, "value": format_euro_it(esito[key])} for key, label in _IMPORTI.items()]
    blocchi = [{"type": "client_card", "title": f"Riepilogo annuale {anno}", "fields": campi}]
    stima = esito.get("stima") or {}
    regime = "Forfettario" if esito["regime"] == "forfettario" else "Ordinario o semplificato"
    if stima:
        campi_stima = [{"label": "Regime", "value": regime}]
        campi_stima.extend(
            {"label": label, "value": f"{stima[key]:g}%" if key == "aliquota" else format_euro_it(stima[key])}
            for key, label in _STIMA.items() if key in stima
        )
        blocchi.append({"type": "client_card", "title": "Stima del registro", "fields": campi_stima})
    query = parametri + ("&startup=1" if startup else "")
    links = [{"label": "Apri il riepilogo in Prima nota", "href": f"/prima-nota?{query}#riepilogo-annuale"}]
    iva = esito.get("registro_iva")
    if iva is not None:
        campi_iva = [
            {"label": "Fatture trasmesse", "value": str(iva["fatture"])},
            {"label": "Imponibile", "value": format_euro_it(iva["totale_imponibile"])},
            {"label": "IVA a debito", "value": format_euro_it(iva["totale_iva"])},
        ]
        for liquidazione in iva["liquidazioni"]:
            importo = format_euro_it(liquidazione["iva_a_debito"])
            if liquidazione.get("interessi_1_per_cento"):
                importo += f" + {format_euro_it(liquidazione['interessi_1_per_cento'])} di interessi"
            campi_iva.append({"label": str(liquidazione["periodo"]), "value": importo})
        if iva["proforma_escluse"]:
            campi_iva.append({"label": "Proforma escluse", "value": str(iva["proforma_escluse"])})
        blocchi.append({"type": "client_card", "title": "Registro fatture emesse", "fields": campi_iva})
        links.append(export)
    blocchi.append({"type": "actions", "title": "Prima nota", "items": links})
    avvisi = " ".join(esito["avvisi"])
    return risposta(f"Riepilogo per cassa del {anno}. Regime {regime.lower()}." + (f" {avvisi}" if avvisi else ""), blocchi)


def _consulta_registro(richiesta, core, anno, periodicita, export, risposta):
    from flask import g
    from pct.contabilita.registro_iva import registro_fatture_emesse
    from pct.formatting import format_date_it, format_euro_it
    from web.services.clienti_visibilita import cliente_visibile

    registro = registro_fatture_emesse(core["get_fatturazione"](), anno, periodicita=periodicita)
    sole_liquidazioni = "liquidazioni" in richiesta["oggetto"].casefold()
    blocchi = [{"type": "client_card", "title": f"Registro fatture emesse {anno}", "fields": [
        {"label": "Fatture trasmesse", "value": str(len(registro["fatture"]))},
        {"label": "Proforma escluse", "value": str(registro["proforma_escluse"])},
        {"label": "Imponibile", "value": format_euro_it(registro["totale_imponibile"])},
        {"label": "IVA a debito", "value": format_euro_it(registro["totale_iva"])},
    ]}]
    if registro["liquidazioni"]:
        campi = []
        for voce in registro["liquidazioni"]:
            campi.append({"label": voce["periodo"], "value": format_euro_it(voce["iva_a_debito"])})
            if voce.get("interessi_1_per_cento"):
                campi.append({"label": f"Interessi · {voce['periodo']}", "value": format_euro_it(voce["interessi_1_per_cento"])})
        blocchi.append({"type": "client_card", "title": f"Liquidazione {periodicita}", "fields": campi})
    testo = f"Registro delle fatture emesse per il {anno}. Periodicità {periodicita}."
    query = urlencode({"anno": anno, **({"periodicita": periodicita} if periodicita == "mensile" else {})})
    links = [{"label": "Apri il riepilogo in Prima nota", "href": f"/prima-nota?{query}#riepilogo-annuale"}]
    if not sole_liquidazioni:
        puo_leggere_fascicoli = g.utente_corrente.ha_permesso("fascicoli.leggi")
        righe = [r for r in registro["fatture"] if (not r["cliente"] or cliente_visibile(r["cliente"]))
                 and (not r["fascicolo"] or (puo_leggere_fascicoli and fascicolo_accessibile(r["fascicolo"])))]
        per_pagina = 8
        pagina = int(richiesta["pagina"] or 1)
        pagine = max(1, (len(righe) + per_pagina - 1) // per_pagina)
        if pagina > pagine:
            return risposta(f"Le fatture visibili sono disponibili in {pagine} pagine.")
        testo += f" Fatture visibili {len(righe)}. Pagina {pagina} di {pagine}."
        if pagina < pagine:
            testo += f" Per continuare, ripeti la richiesta con «pagina {pagina + 1}»."
        offset = (pagina - 1) * per_pagina
        for riga in righe[offset:offset + per_pagina]:
            blocchi.append({"type": "client_card", "title": f"Fattura {riga['numero']}", "fields": [
                {"label": "Data", "value": format_date_it(riga["data"])},
                {"label": "Imponibile", "value": format_euro_it(riga["imponibile"])},
                {"label": "Cassa Forense", "value": format_euro_it(riga["cassa_forense"])},
                {"label": "Aliquota IVA", "value": f"{riga['aliquota_iva']:g}%"},
                {"label": "IVA", "value": format_euro_it(riga["iva"])},
                {"label": "Esigibilità", "value": riga["esigibilita"]},
                {"label": "Totale documento", "value": format_euro_it(riga["totale_documento"])},
                {"label": "Periodo", "value": riga["periodo"]},
            ]})
            if riga["id"]:
                links.append({"label": f"Apri {riga['numero']}", "href": "/fatturazione?" + urlencode({"id_documento": riga["id"]})})
    blocchi.append({"type": "actions", "title": "Registro fatture emesse", "items": [export, *links]})
    return risposta(testo, blocchi)
