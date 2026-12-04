"""Lettura del timesheet in Lex con filtri del modulo e visibilità dei fascicoli."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from urllib.parse import urlencode

from pct.timesheet import StatoTimesheet

from .formatting.ui_payloads import direct_answer_payload

_INIZIO = re.compile(
    r"\s*(?:quante ore (?:sono state lavorate|ho lavorato|abbiamo lavorato)"
    r"|(?:mostra(?:mi)?|leggi(?:mi)?)\s+la voce timesheet(?=\s+id\s)"
    r"|(?:mostra(?:mi)?|elenca(?:mi)?|riepiloga|calcola)\s+(?:le\s+|il\s+)?(?:ore lavorate|timesheet))\b",
    re.I,
)
_DATA = r"\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4}"
_PERIODO = re.compile(
    rf"\s+(?:(?P<relativo>oggi|ieri|questa settimana|questo mese)"
    rf"|dal\s+(?P<dal>{_DATA})(?:\s+al\s+(?P<al>{_DATA}))?"
    rf"|(?:fino\s+)?al\s+(?P<fino_al>{_DATA})|il\s+(?P<giorno>{_DATA}))$",
    re.I,
)
_PER_PAGINA = 8
_PAGINA = re.compile(r"\s+pagina ([1-9]\d{0,4})$", re.I)


def _data_timesheet(testo: str) -> date:
    return datetime.strptime(testo, "%d/%m/%Y").date() if "/" in testo else date.fromisoformat(testo)


def _filtri_domanda(question: str, oggi: date) -> tuple[str, str, str, str, dict[str, str], int] | str | None:
    inizio = _INIZIO.match(question)
    if not inizio:
        return None
    testo = " " + question[inizio.end():].strip(" ?.!")
    pagina = _PAGINA.search(testo)
    if pagina:
        testo = testo[:pagina.start()]
    testo, *segmenti = testo.split(";")
    opzioni = {"utente": "", "q": "", "fatturabile": "", "stato": "", "ordina": "", "cliente": "", "fascicolo": ""}
    for segmento in segmenti:
        parametro = re.fullmatch(r"(operatore|utente|cerca|fatturabile|stato|cliente|fascicolo|ordina(?: per)?)\s+(.+)", segmento.strip(), re.I)
        if not parametro:
            return "Dopo il punto e virgola indica operatore, cerca, fatturabile, stato, cliente, fascicolo oppure ordina per."
        chiave = {"operatore": "utente", "cerca": "q", "ordina per": "ordina"}.get(parametro[1].casefold(), parametro[1].casefold())
        valore = parametro[2].strip(' “„”«»"')
        if not valore or opzioni[chiave]:
            return "Indica ciascun filtro una sola volta e specificane il valore."
        opzioni[chiave] = valore
    opzioni["ordina"] = opzioni["ordina"].casefold()
    if opzioni["ordina"] and opzioni["ordina"] not in {"tempo", "valore"}:
        return "Puoi ordinare le voci per tempo o valore."
    fatturabile = opzioni["fatturabile"].casefold()
    if fatturabile and fatturabile not in {"sì", "si", "no", "1", "0"}:
        return "Per il filtro fatturabile indica sì o no."
    if fatturabile:
        opzioni["fatturabile"] = "0" if fatturabile in {"no", "0"} else "1"
    if filtro_stato := re.search(r"(?:^|\s|;)stato\s+(\w+)$", testo, re.I):
        if opzioni["stato"]:
            return "Indica lo stato una sola volta."
        opzioni["stato"] = filtro_stato[1]
        testo = testo[:filtro_stato.start()].rstrip()
    opzioni["stato"] = opzioni["stato"].upper()
    if opzioni["stato"] and opzioni["stato"] not in {voce.value for voce in StatoTimesheet}:
        return "Gli stati disponibili sono aperto, validato, fatturato e annullato."
    dal = al = None
    periodo = _PERIODO.search(testo)
    if periodo:
        testo = testo[:periodo.start()]
        relativo = periodo["relativo"]
        if not relativo:
            data_da = periodo["dal"] or periodo["giorno"]
            data_a = periodo["al"] or periodo["fino_al"] or periodo["giorno"]
            try:
                dal, al = (_data_timesheet(d) if d else None for d in (data_da, data_a))
            except ValueError:
                if periodo["dal"] and periodo["al"]:
                    return "Indica due date valide, per esempio «dal 01/11/2026 al 30/11/2026»."
                return "Indica una data valida, per esempio «il 01/11/2026»."
            if dal and al and dal > al:
                return "La data iniziale deve precedere o coincidere con quella finale."
        else:
            al = oggi
            dal = {
                "oggi": oggi, "ieri": oggi - timedelta(days=1),
                "questa settimana": oggi - timedelta(days=oggi.weekday()), "questo mese": oggi.replace(day=1),
            }[relativo.lower()]
            if relativo.lower() == "ieri":
                al = dal
    testo = testo.strip()
    filtro = re.fullmatch(r"(?:per\s+(?:il\s+)?|del\s+|nel\s+)(cliente|fascicolo)\s+(.+)", testo, re.I)
    if voce := re.fullmatch(r"id\s+([a-z0-9][a-z0-9_-]{0,127})", testo, re.I):
        return "voce", voce[1], dal.isoformat() if dal else "", al.isoformat() if al else "", opzioni, 1
    if testo and not filtro:
        return "Per filtrare, indica un cliente o un fascicolo, seguito dal periodo."
    tipo = filtro[1].casefold() if filtro else ""
    riferimento = filtro[2].strip(' “„”«»"') if filtro else ""
    return tipo, riferimento, dal.isoformat() if dal else "", al.isoformat() if al else "", opzioni, int(pagina[1]) if pagina else 1



def ore_lavorate_http_payload(question: str) -> dict | None:
    from pct.formatting import DISPLAY_TIMEZONE

    filtri = _filtri_domanda(question, datetime.now(DISPLAY_TIMEZONE).date())
    if filtri is None:
        return None

    from flask import g
    from pct.economic_pipeline import build_timesheet_billing_summary
    from pct.formatting import format_euro_it
    from pct.template_atti_lex_service import clienti_per_riferimento, normalize_text
    from web.helpers import get_clienti, get_fascicoli, get_timesheet
    from web.services.clienti_visibilita import accesso_globale_clienti, clienti_condivisi_con_utente, loader_clienti_visibili
    from web.services.react_timesheet_bridge import _entry_payload, _filter_entries, _hours_label, _ordina_voci
    from web.services.timesheet_accesso import puo_modificare_stato_timesheet

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="ore_lavorate")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Timesheet IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("agenda.leggi"):
        return risposta("Il profilo attivo non consente di consultare le ore lavorate.")
    if isinstance(filtri, str):
        return risposta(filtri)
    tipo, riferimento, dal, al, opzioni, pagina = filtri
    clienti = loader_clienti_visibili(get_clienti)()
    riferimenti = {chiave: opzioni.pop(chiave) for chiave in ("cliente", "fascicolo")}
    if tipo in riferimenti:
        if riferimenti[tipo]:
            return risposta(f"Indica il filtro {tipo} una sola volta.")
        riferimenti[tipo] = riferimento
    id_cliente = ""
    if riferimenti["cliente"]:
        if not utente.ha_permesso("clienti.leggi"):
            return risposta("Il profilo attivo non consente di consultare l’anagrafica clienti.")
        candidati = clienti_per_riferimento(list(clienti.tutti(stato=None)), normalize_text(riferimenti["cliente"]))
        if not candidati:
            return risposta("Non ho trovato una scheda cliente visibile con questo riferimento.")
        if len(candidati) > 1:
            return risposta("Più schede cliente visibili corrispondono. Indica il codice fiscale o l’ID della scheda.")
        id_cliente = candidati[0].id
    id_fascicolo = ""
    if riferimenti["fascicolo"]:
        from .fascicolo_accesso import fascicoli_per_riferimento

        if not utente.ha_permesso("fascicoli.leggi"):
            return risposta("Il profilo attivo non consente di consultare i fascicoli.")
        pratiche = fascicoli_per_riferimento(get_fascicoli(), riferimenti["fascicolo"])
        if len(pratiche) != 1:
            return risposta("Indica un solo fascicolo visibile, usando l’ID o il R.G. con l’ufficio giudiziario.")
        id_fascicolo = pratiche[0].id
    gestore = get_timesheet()
    opzioni.update(id_cliente=id_cliente, data_da=dal, data_a=al, id_fascicolo=id_fascicolo)
    personali = bool(re.match(r"\s*quante ore ho lavorato\b", question, re.I))
    if tipo == "voce":
        id_voce = riferimento
        voce = gestore.get(id_voce)
        candidate = [voce] if voce else []
    elif id_fascicolo:
        candidate = gestore.per_fascicolo(id_fascicolo)
    elif id_cliente:
        candidate = gestore.per_cliente(id_cliente)
    else:
        candidate = gestore.tutte()
    if personali and opzioni["utente"] and opzioni["utente"] != utente.username:
        return risposta("Togli il filtro operatore per consultare le tue ore.")
    if personali:
        candidate = [voce for voce in candidate if voce.id_utente == utente.id]
    righe = _filter_entries(candidate, opzioni)
    if personali:
        opzioni["utente"] = utente.username
    globale = accesso_globale_clienti()
    condivisi = set() if globale else clienti_condivisi_con_utente()
    fascicoli = {}
    visibili = []
    for riga in righe:
        if riga.id_cliente and not globale and riga.id_cliente not in condivisi:
            continue
        if riga.id_fascicolo:
            if not utente.ha_permesso("fascicoli.leggi"):
                continue
            if riga.id_fascicolo not in fascicoli:
                fascicoli[riga.id_fascicolo] = get_fascicoli().get(riga.id_fascicolo)
            fascicolo = fascicoli[riga.id_fascicolo]
            if not fascicolo or (fascicolo.id_cliente and not globale and fascicolo.id_cliente not in condivisi):
                continue
        visibili.append(riga)
    _ordina_voci(visibili, opzioni["ordina"])

    if tipo == "voce" and visibili:
        opzioni["id_voce"] = riferimento
    query = urlencode({chiave: valore for chiave, valore in opzioni.items() if valore})
    fonti = {"type": "actions", "title": "Fonte", "items": [{
        "label": "Apri Ore lavorate", "href": "/timesheet" + ("?" + query if query else "") + ("#voce-timesheet" if "id_voce" in opzioni else ""),
    }]}
    if not visibili:
        return risposta("Non risultano voci di timesheet visibili per questi filtri.", [fonti])
    statistiche = gestore.statistiche(visibili)
    totale_pagine = (len(visibili) + _PER_PAGINA - 1) // _PER_PAGINA
    if pagina > totale_pagine:
        return risposta(f"Le registrazioni sono disponibili in {totale_pagine} pagine.", [fonti])
    conteggio = statistiche["totale_voci"]
    ore = _hours_label(statistiche["totale_minuti"])
    totale = format_euro_it(statistiche["valore_totale"])
    parcella = build_timesheet_billing_summary(visibili)
    if parcella["ready"] and parcella["id_cliente"] and utente.ha_permesso("fatturazione.scrivi"):
        from web.services.timesheet_accesso import revisione_voci_parcella

        ids_eleggibili = set(parcella["entry_ids"])
        revisione = revisione_voci_parcella([voce for voce in visibili if voce.id in ids_eleggibili])
        filtri_parcella = {**opzioni, "stato": "VALIDATO", "fatturabile": "1", "lex_parcella": revisione}
        query_parcella = urlencode({chiave: valore for chiave, valore in filtri_parcella.items() if valore})
        fonti["items"].append({
            "label": "Verifica le voci per la parcella",
            "href": "/timesheet?" + query_parcella + "#parcella-timesheet",
        })
    blocchi = [{"type": "client_card", "title": "Totali del timesheet", "fields": [
        {"label": "Tempo registrato", "value": ore},
        {"label": "Voci conteggiate", "value": str(conteggio)},
        {"label": "Valore fatturabile", "value": totale},
        {"label": "Voci validate e fatturabili", "value": str(parcella["count"])},
        {"label": "Valore delle voci validate e fatturabili", "value": format_euro_it(parcella["valore_totale"])},
        {"label": "Parcella", "value": parcella["next_action"]},
        *[
            {"label": etichetta, "value": str(statistiche[chiave])}
            for etichetta, chiave in (
                ("Voci aperte", "aperte"), ("Voci validate", "validate"), ("Voci fatturate", "fatturate"),
                ("Voci annullate", "annullate"), ("Voci fatturabili", "fatturabili"),
                ("Voci interne", "non_fatturabili"),
            )
        ],
    ]}]
    inizio = (pagina - 1) * _PER_PAGINA
    modifica_stato = puo_modificare_stato_timesheet(utente)
    for voce in visibili[inizio:inizio + _PER_PAGINA]:
        azioni = []
        if modifica_stato and voce.stato != StatoTimesheet.FATTURATO:
            azioni = [
                {"label": verbo, "prompt": f"{verbo} la voce timesheet ID {voce.id}"}
                for stato, verbo in ((StatoTimesheet.VALIDATO, "Valida"),
                                     (StatoTimesheet.ANNULLATO, "Annulla"), (StatoTimesheet.APERTO, "Riapri"))
                if voce.stato != stato
            ]
        dati = _entry_payload(voce, {voce.id_cliente: clienti.get(voce.id_cliente)} if voce.id_cliente else {}, fascicoli)
        blocchi.append({
            "type": "client_card", "title": dati["description"], "subtitle": dati["dateLabel"],
            "fields": [{"label": label, "value": dati[key]} for key, label in (
                ("hoursLabel", "Tempo"), ("statusLabel", "Stato"), ("user", "Operatore"), ("clientName", "Cliente"),
                ("fascicoloLabel", "Fascicolo"), ("billableLabel", "Fatturabilità"), ("origin", "Origine"),
                ("hourlyRateLabel", "Tariffa oraria"), ("totalValueLabel", "Valore totale"),
                ("notes", "Note"), ("context", "Contesto"), ("id", "ID voce"),
            ) if dati[key]],
            "url": "/timesheet?" + urlencode({"id_voce": dati["id"]}) + "#voce-timesheet",
            "actions": azioni,
        })
    testo = f"Risultano {ore} su {conteggio} voci conteggiate. Pagina {pagina} di {totale_pagine}."
    richiesta = _PAGINA.sub("", question.strip(" ?.!"))
    for etichetta, numero in (("Pagina precedente", pagina - 1), ("Pagina successiva", pagina + 1)):
        if 1 <= numero <= totale_pagine:
            fonti["items"].append({"label": etichetta, "prompt": f"{richiesta} pagina {numero}"})
    return risposta(testo, [*blocchi, fonti])


_REGISTRA = re.compile(
    r'(?:registra|aggiungi)\s+(\d{1,6})\s+(minuti|ore)\s+(?:di lavoro\s+)?per\s+'
    r'(?:"([^"\n]+)"|«([^»\n]+)»|“([^”\n]+)”)'
    rf'(?:\s+(oggi|ieri|il\s+(?:{_DATA})))?'
    r'(?:\s+(non fatturabile))?(?:\s+(?:nel|per il)\s+fascicolo\s+([^;]+?))?[.!?]?(\s*;[^\n]*)?',
    re.I,
)


def registra_ore_lavorate_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    match = _REGISTRA.fullmatch(question.strip())
    if not match:
        return None

    from flask import current_app, g, url_for
    from pct.formatting import format_date_it, format_euro_it
    from pct.ora_italiana import oggi_roma
    from pct.template_atti_lex_service import clienti_per_riferimento, normalize_text
    from web.helpers import get_clienti, get_fascicoli, get_timesheet
    from web.services.clienti_visibilita import loader_clienti_visibili
    from web.services.react_timesheet_bridge import _hours_label
    from web.services.timesheet_accesso import puo_modificare_stato_timesheet
    from .fascicolo_accesso import fascicoli_per_riferimento

    def risposta(messaggio: str) -> dict:
        return direct_answer_payload(question, messaggio, query_type="registra_ore_lavorate")

    utente = g.get("utente_corrente")
    if not puo_modificare_stato_timesheet(utente):
        return risposta("Il profilo attivo non consente di registrare ore lavorate.")
    quantita, unita, titolo, titolo_it, titolo_curvo, giorno, non_fatturabile, riferimento, opzioni = match.groups()
    minuti = int(quantita) * (60 if unita.casefold() == "ore" else 1)
    descrizione = (titolo or titolo_it or titolo_curvo).strip()
    if not descrizione or not minuti:
        return risposta("Indica una descrizione e un tempo maggiore di zero.")

    dettagli = {}
    if opzioni:
        for segmento in opzioni.strip()[1:].split(";"):
            parametro = re.fullmatch(r"(tariffa oraria|note?|contesto|cliente)\s+(.+)", segmento.strip(), re.I)
            if not parametro:
                return risposta("Dopo il punto e virgola indica tariffa oraria, note, contesto o cliente.")
            chiave = "note" if parametro[1].casefold() == "nota" else parametro[1].casefold()
            if chiave in dettagli:
                return risposta("Indica ciascun campo una sola volta.")
            dettagli[chiave] = parametro[2].strip()
    tariffa = dettagli.get("tariffa oraria", "0")
    importo = re.fullmatch(r"(?:€\s*)?(\d{1,9}(?:[.,]\d{1,2})?)(?:\s*(?:€|euro))?", tariffa, re.I)
    if not importo:
        return risposta("Indica una tariffa oraria non negativa in euro, per esempio 125,50.")
    valore_unitario = float(importo[1].replace(",", "."))

    oggi = oggi_roma()
    try:
        testo_giorno = (giorno or "oggi").casefold()
        if testo_giorno.startswith("il "):
            data = testo_giorno.split(maxsplit=1)[1]
            data_attivita = _data_timesheet(data)
        else:
            data_attivita = oggi - timedelta(days=int(testo_giorno == "ieri"))
    except ValueError:
        return risposta("La data indicata non è valida.")
    cliente = None
    if "cliente" in dettagli:
        if not utente.ha_permesso("clienti.leggi"):
            return risposta("Il profilo attivo non consente di consultare l’anagrafica clienti.")
        clienti = loader_clienti_visibili(get_clienti)()
        candidati = clienti_per_riferimento(list(clienti.tutti(stato=None)), normalize_text(dettagli["cliente"]))
        if len(candidati) != 1:
            return risposta("Indica un solo cliente visibile, usando il codice fiscale o l’ID della scheda.")
        cliente = candidati[0]

    pratica = None
    if riferimento or (fascicolo_id and cliente is None):
        if not utente.ha_permesso("fascicoli.leggi"):
            return risposta("Il profilo attivo non consente di consultare il fascicolo.")
        candidati = fascicoli_per_riferimento(
            get_fascicoli(), (riferimento or "").strip(' «»"'), fascicolo_id,
        )
        if len(candidati) != 1:
            return risposta("Indica un solo fascicolo visibile, usando l’ID o il R.G. con l’ufficio giudiziario.")
        pratica = candidati[0]
        if cliente and not pratica.id_cliente:
            return risposta("Il fascicolo indicato è privo di un cliente associato. Verifica prima di registrare le ore.")
        if cliente and pratica.id_cliente != cliente.id:
            return risposta("Il fascicolo indicato è associato a un altro cliente. Verifica prima di registrare le ore.")
    id_cliente = cliente.id if cliente else (pratica.id_cliente if pratica else "")

    try:
        voce = get_timesheet().crea(
            descrizione=descrizione, minuti=minuti, id_fascicolo=pratica.id if pratica else "",
            id_cliente=id_cliente, id_utente=utente.id, username=utente.username,
            data_attivita=data_attivita.isoformat(), fatturabile=not non_fatturabile, origine="manuale-lex",
            valore_unitario=valore_unitario, note=dettagli.get("note", ""),
            dati_json={"contesto": dettagli["contesto"]} if "contesto" in dettagli else {},
        )
    except Exception:
        current_app.logger.exception("Registrazione ore lavorate tramite Lex non riuscita")
        return risposta("La registrazione non è stata confermata. Controlla Ore lavorate prima di ripetere il comando.")

    audit = (current_app.extensions.get("core_runtime") or {}).get("audit")
    if audit:
        audit("timesheet.crea", "timesheet", voce.id, dettagli=f"fascicolo={voce.id_fascicolo or '-'} cliente={voce.id_cliente or '-'}")
    payload = risposta(f"Ho registrato {_hours_label(voce.minuti)} in Ore lavorate.")
    campi = [
        {"label": "Data", "value": format_date_it(voce.data_attivita)},
        {"label": "Fatturabile", "value": "Sì" if voce.fatturabile else "No"},
    ]
    if "tariffa oraria" in dettagli:
        campi.append({"label": "Tariffa oraria", "value": format_euro_it(voce.valore_unitario)})
    for chiave in ("note", "contesto"):
        if chiave in dettagli:
            campi.append({"label": chiave.capitalize(), "value": dettagli[chiave]})
    if cliente:
        campi.append({"label": "Cliente", "value": cliente.nome_completo})
    if pratica:
        campi.append({"label": "Fascicolo", "value": pratica.titolo})
    payload["lex_unified_chat"] = {"engine": "Timesheet IUSENTRA", "renderer_blocks": [
        {"type": "client_card", "title": voce.descrizione, "fields": campi},
        {"type": "actions", "title": "Ore lavorate", "items": [{
            "label": "Apri la voce registrata",
            "href": url_for("timesheet_lista", id_voce=voce.id, _anchor="voce-timesheet"),
        }]},
    ]}
    return payload
