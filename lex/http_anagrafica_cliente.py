"""Consultazione diretta dei campi della scheda cliente già disponibili in IUSENTRA."""
from __future__ import annotations

import re
from urllib.parse import quote, urlencode

from .formatting.ui_payloads import direct_answer_payload


def riferimento_anagrafica_cliente(question: str) -> str:
    from pct.template_atti_lex_service import normalize_text

    testo = normalize_text(question)
    match = re.fullmatch(
        r"(?:mostra(?:mi)?|leggi(?:mi)?|consulta|dammi|mi dai|mi dati|quali sono) "
        r"(?:(?:tutt[ai] )?(?:la |l |i )?)?"
        r"(?:scheda(?: anagrafica)?|anagrafica|dati(?: anagrafici)?) "
        r"(?:(?:del |della |di )?cliente |di )(.+)", testo,
    )
    if not match:
        return ""
    return re.sub(r"^(?:codice fiscale|c f|cf|partita iva|p iva)\s+", "", match[1])


_GRUPPI = {
    "Anagrafica": ("tipo", "stato", "nome", "cognome", "ragione_sociale", "codice_fiscale", "partita_iva",
                   "forma_giuridica", "data_nascita", "luogo_nascita", "provincia_nascita", "sesso",
                   "nazionalita", "codice_ateco", "data_costituzione", "rappresentante_legale", "cf_rappresentante"),
    "Recapiti": ("telefono", "cellulare", "email", "pec", "fax", "sito_web"),
    "Documento d’identità": ("doc_tipo", "doc_numero", "doc_rilasciato_da", "doc_data_rilascio", "doc_data_scadenza"),
    "Dati dello studio": ("avvocato_referente", "data_prima_acquisizione", "provenienza", "tag", "note"),
    "Consenso al trattamento": ("consenso_trattamento", "data_consenso", "modalita_consenso"),
}
_INDIRIZZI = {"residenza": ("Residenza", ""), "domicilio": ("Domicilio", "dom_"), "sede legale": ("Sede legale", "sl_")}
_SEZIONI_MIRATE = {
    "dati del documento d identita": ("Documento d’identità", _GRUPPI["Documento d’identità"]),
    "dati del documento di identita": ("Documento d’identità", _GRUPPI["Documento d’identità"]),
    "indirizzi": ("Indirizzi", ()),
    **{chiave: (titolo, ()) for chiave, (titolo, _) in _INDIRIZZI.items()},
    "consenso": ("Consenso al trattamento", _GRUPPI["Consenso al trattamento"]),
    "consenso al trattamento": ("Consenso al trattamento", _GRUPPI["Consenso al trattamento"]),
    "consenso privacy": ("Consenso al trattamento", _GRUPPI["Consenso al trattamento"]),
    "dati societari": ("Dati societari", (
        "ragione_sociale", "codice_fiscale", "partita_iva", "forma_giuridica", "codice_ateco",
        "data_costituzione", "rappresentante_legale", "cf_rappresentante",
    )),
    "recapiti": ("Recapiti", _GRUPPI["Recapiti"]),
    "email": ("Email", ("email",)),
    "e mail": ("Email", ("email",)),
    "indirizzo email": ("Email", ("email",)),
    "pec": ("PEC", ("pec",)),
    "indirizzo pec": ("PEC", ("pec",)),
    "telefono": ("Telefono", ("telefono",)),
    "numero di telefono": ("Telefono", ("telefono",)),
    "cellulare": ("Cellulare", ("cellulare",)),
    "codice fiscale": ("Codice fiscale", ("codice_fiscale",)),
    "partita iva": ("Partita IVA", ("partita_iva",)),
    "tag": ("Tag cliente", ("tag",)),
    "note": ("Note della scheda cliente", ("note",)),
    "dati dello studio": ("Dati dello studio", _GRUPPI["Dati dello studio"]),
}


def riferimento_sezione_anagrafica(question: str) -> tuple[str, str] | None:
    from pct.template_atti_lex_service import normalize_text

    testo = normalize_text(question)
    match = re.fullmatch(
        r"(?:mostra(?:mi)?|leggi|consulta|dammi|mi dai|qual e|quali sono) (?:il |i |la |gli |le |l )?"
        r"(.+?) (?:del|della) cliente (.+)",
        testo,
    )
    return (match[2], match[1]) if match and match[1] in _SEZIONI_MIRATE else None

_ETICHETTE = {
    "codice_ateco": "Codice ATECO", "data_costituzione": "Data di costituzione",
    "data_prima_acquisizione": "Prima acquisizione", "tag": "Tag",
    "consenso_trattamento": "Consenso registrato", "data_consenso": "Data del consenso",
    "modalita_consenso": "Modalità del consenso",
    "email": "Email", "pec": "PEC", "partita_iva": "Partita IVA", "nazionalita": "Nazionalità",
    "cf_rappresentante": "Codice fiscale del rappresentante", "doc_tipo": "Tipo documento",
    "doc_numero": "Numero", "doc_rilasciato_da": "Rilasciato da", "doc_data_rilascio": "Data rilascio",
    "doc_data_scadenza": "Data scadenza",
}


def anagrafica_cliente_http_payload(question: str, riferimento: str, sezione: str = "") -> dict:
    from flask import g

    from pct.template_atti_lex_service import clienti_per_riferimento
    from web.helpers import get_clienti
    from web.services.clienti_visibilita import loader_clienti_visibili
    from web.services.react_clienti_bridge import _cliente_form_values

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="cliente_anagrafica")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Anagrafiche IUSENTRA", "renderer_blocks": blocchi}
        return payload

    try:
        clients = loader_clienti_visibili(get_clienti)().tutti()
    except Exception:
        import logging

        logging.getLogger(__name__).exception("Schede cliente non leggibili")
        return risposta("L’anagrafica non è disponibile in questo momento. Riprova tra poco.")
    matches = clienti_per_riferimento(list(clients), riferimento)
    if not matches:
        return risposta("Non ho trovato una scheda cliente visibile con questo riferimento.")
    if len(matches) > 1:
        return risposta("Più schede visibili corrispondono. Apri quella corretta o ripeti la richiesta con il codice fiscale.", [{
            "type": "actions",
            "title": "Schede corrispondenti",
            "items": [{"label": cliente.nome_completo, "href": f"/clienti/{quote(cliente.id, safe='')}/cartella"}
                      for cliente in matches[:8]],
        }])

    cliente = matches[0]
    valori = _cliente_form_values(cliente)
    valori.update(
        codice_ateco=cliente.codice_ateco,
        data_costituzione=cliente.data_costituzione,
        data_prima_acquisizione=cliente.data_prima_acquisizione,
        tag=", ".join(cliente.tag or []),
        consenso_trattamento="Sì" if cliente.consenso_trattamento else "No",
        data_consenso=cliente.data_consenso,
        modalita_consenso=cliente.modalita_consenso,
    )
    if not valori.get("doc_numero") and not any(valori.get(c) for c in _GRUPPI["Documento d’identità"][2:]):
        valori.pop("doc_tipo", None)
    if not getattr(cliente, "nazionalita", ""):
        valori.pop("nazionalita", None)
    scheda = f"/clienti/{quote(cliente.id, safe='')}/cartella"
    blocchi = [{"type": "client_card", "title": cliente.nome_completo}]
    gruppi = (_SEZIONI_MIRATE[sezione],) if sezione else _GRUPPI.items()
    for titolo, chiavi in gruppi:
        campi = []
        for chiave in chiavi:
            valore = valori.get(chiave)
            if valore:
                if chiave in {"tipo", "stato", "doc_tipo"}:
                    valore = str(valore).replace("_", " ").capitalize()
                campi.append({"label": _ETICHETTE.get(chiave, chiave.replace("_", " ").capitalize()), "value": valore})
        if campi:
            blocchi.append({"type": "client_card", "title": titolo, "fields": campi})
    indirizzi = []
    for chiave, (titolo, prefisso) in _INDIRIZZI.items():
        if sezione and sezione not in {"indirizzi", chiave}:
            continue
        parti = [valori.get(prefisso + campo) for campo in ("via", "civico", "cap", "comune", "provincia")]
        if any(parti):
            indirizzi.append({"label": titolo, "value": " ".join(str(x) for x in [*parti, valori.get(prefisso + "nazione")] if x)})
    if indirizzi:
        blocchi.append({"type": "client_card", "title": "Indirizzi", "fields": indirizzi})
    if sezione and len(blocchi) == 1:
        titolo = _SEZIONI_MIRATE[sezione][0]
        blocchi.append({"type": "client_card", "title": titolo, "items": ["Nessun dato registrato."]})
    azioni = [
        {"label": "Apri la cartella cliente", "href": scheda},
        {"label": "Mostra gli incarichi in arrivo collegati",
         "prompt": f"Mostra gli incarichi in arrivo del cliente ID {cliente.id}"},
    ]
    utente = g.get("utente_corrente")
    if not sezione and utente and utente.ha_permesso("fascicoli.leggi"):
        azioni.append({
            "label": "Prepara una procura alle liti",
            "prompt": f"Genera l’atto modello CIV_PROC_001 per il cliente ID {cliente.id}",
        })
    blocchi.append({"type": "actions", "title": "Fonte", "items": azioni})
    return risposta("Scheda cliente letta dall’anagrafica di IUSENTRA.", blocchi)


_SEZIONI_CARTELLA = {
    "fascicoli": ("Fascicoli", "fascicoli.leggi", "matters"),
    "documenti": ("Documenti nei fascicoli", "fascicoli.leggi", "documentItems"),
    "documenti identita": ("Documenti d’identità", "fascicoli.leggi", "identityDocuments"),
    "scadenze": ("Scadenze", "scadenziario.leggi", "deadlines"),
    "appuntamenti": ("Appuntamenti", "agenda.leggi", "appointments"),
    "comunicazioni": ("Comunicazioni", "messaggi.leggi", "messages"),
    "preventivi": ("Preventivi", "fatturazione.leggi", "quotes"),
    "incarichi": ("Conferimenti", "fatturazione.leggi", "engagements"),
    "parcelle": ("Parcelle", "fatturazione.leggi", "invoices"),
    "cronologia": ("Cronologia dei fascicoli", "fascicoli.leggi", "timeline"),
}


def riferimento_cartella_cliente(question: str) -> tuple[str, str, int] | None:
    from pct.template_atti_lex_service import normalize_text

    testo = normalize_text(question)
    match = re.fullmatch(
        r"(?:mostra(?:mi)?|leggi(?:mi)?|consulta|elenca|dammi) "
        r"(?:(?:tutt[aie] )?(?:la |l |i |gli |le )?)?"
        r"(cartella(?: completa)?|fascicoli|documenti(?: (?:d )?identita)?|scadenze|appuntamenti|"
        r"comunicazioni|preventivi|incarichi|conferimenti|parcelle|fatture|cronologia) "
        r"(?:(?:del |della |di )?cliente |di )(.+?)(?: pagina ([1-9]\d{0,3}))?",
        testo,
    )
    if not match:
        return None
    sezione, cliente, pagina = match.groups()
    aliases = {"cartella completa": "cartella", "documenti d identita": "documenti identita",
               "conferimenti": "incarichi", "fatture": "parcelle"}
    cliente = re.sub(r"^(?:codice fiscale|c f|cf|partita iva|p iva)\s+", "", cliente)
    return cliente, aliases.get(sezione, sezione), int(pagina or 1)


def _carica_cartella_cliente(cliente_id: str, sezioni: frozenset[str]) -> dict:
    from web.blueprints.api_v1_react import _messaggi_manager
    from web.helpers import get_agenda, get_clienti, get_fascicoli, get_fatturazione, get_preventivi_readonly, get_scadenziario
    from web.services.react_clienti_bridge import build_react_cliente_cartella_payload

    return build_react_cliente_cartella_payload(
        get_clienti=get_clienti,
        get_fascicoli=get_fascicoli,
        get_agenda=get_agenda,
        get_messaggi=_messaggi_manager,
        get_scadenziario=get_scadenziario,
        get_preventivi=get_preventivi_readonly,
        get_fatturazione=get_fatturazione,
        id_cliente=cliente_id,
        include_catalogs=True,
        read_sections=frozenset("documenti_identita" if voce == "documenti identita" else voce for voce in sezioni),
    )


def cartella_cliente_http_payload(question: str, riferimento: str, sezione: str, pagina: int) -> dict:
    import logging

    from flask import g
    from pct.template_atti_lex_service import clienti_per_riferimento
    from web.helpers import get_clienti
    from web.services.clienti_visibilita import loader_clienti_visibili

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="cartella_cliente")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Cartella cliente IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    richieste = list(_SEZIONI_CARTELLA) if sezione == "cartella" else [sezione]
    visibili = [voce for voce in richieste if utente and utente.ha_permesso(_SEZIONI_CARTELLA[voce][1])]
    if not visibili:
        return risposta("Il profilo attivo non consente di consultare le sezioni richieste della cartella.")
    try:
        clienti = loader_clienti_visibili(get_clienti)().tutti()
        matches = clienti_per_riferimento(list(clienti), riferimento)
        if not matches:
            return risposta("Non ho trovato una cartella cliente visibile con questo riferimento.")
        if len(matches) > 1:
            return risposta("Più schede visibili corrispondono. Apri quella corretta o ripeti la richiesta con il codice fiscale.", [{
                "type": "actions", "title": "Schede corrispondenti",
                "items": [{"label": cliente.nome_completo, "href": f"/clienti/{quote(cliente.id, safe='')}/cartella"}
                          for cliente in matches[:8]],
            }])
        cliente = matches[0]
        dati = _carica_cartella_cliente(cliente.id, frozenset(visibili))
    except Exception:
        logging.getLogger(__name__).exception("Cartella cliente non leggibile")
        return risposta("Non è stato possibile leggere la cartella cliente. Riprova tra poco.")

    dimensione = 6 if sezione == "cartella" else 20
    inizio = (pagina - 1) * dimensione
    blocchi = [{"type": "client_card", "title": cliente.nome_completo}]
    riepilogo = []
    for voce in visibili:
        titolo, _, chiave = _SEZIONI_CARTELLA[voce]
        righe = dati.get(chiave, [])
        if voce == "fascicoli":
            righe = [*righe.get("active", []), *righe.get("archived", [])]
        riepilogo.append({"label": titolo, "value": str(len(righe))})
        for riga in righe[inizio:inizio + dimensione]:
            indirizzo = str(riga.get("href") or "")
            link = indirizzo if indirizzo.startswith("/") and not indirizzo.startswith("//") and "\\" not in indirizzo else ""
            dettagli = [{"label": nome, "value": riga[campo]} for campo, nome in (
                ("date", "Data"), ("time", "Ora"), ("status", "Stato"),
                ("amount", "Importo"), ("channel", "Canale"), ("counterparty", "Controparte"),
            ) if riga.get(campo)]
            identita = voce == "documenti identita"
            if identita and riga.get("sourceCount"):
                dettagli.append({"label": "Occorrenze nei fascicoli", "value": str(riga["sourceCount"])})
            blocchi.append({
                "type": "client_card", "title": riga.get("title") or titolo,
                "subtitle": riga.get("subtitle") or titolo, "fields": dettagli, "url": "" if identita else link,
            })
            if identita and link:
                blocchi.append({"type": "actions", "items": [
                    {"label": "Visualizza documento originale", "href": link},
                ]})
    if any(int(riga["value"]) > inizio + dimensione for riga in riepilogo):
        nota = f"Pagina {pagina}. Per continuare, ripeti la richiesta aggiungendo «pagina {pagina + 1}»."
    else:
        nota = f"Pagina {pagina}." if pagina > 1 else ""
    if len(visibili) != len(richieste):
        nota += " Alcune sezioni della cartella richiedono permessi ulteriori."
    blocchi.insert(1, {"type": "client_card", "title": "Sezioni consultate", "fields": riepilogo})
    blocchi.append({"type": "actions", "title": "Fonte", "items": [{
        "label": "Apri la cartella cliente", "href": f"/clienti/{quote(cliente.id, safe='')}/cartella",
    }]})
    return risposta(f"Ho consultato la cartella cliente in IUSENTRA. {nota}".strip(), blocchi)


_ELENCO = re.compile(
    r"(?:elenca(?:mi)?|mostra(?:mi)?|cerca(?:mi)?|consulta) (?:l['’]elenco dei |i )?clienti"
    r"(?: (attivi|inattivi|potenziali|archiviati|senza recapiti|da completare|con campi mancanti|con procedimenti|senza consenso privacy|con documenti scaduti))?"
    r"(?: (?:di tipo )?(persone fisiche|persone giuridiche))?"
    r"(?: (?:cerca|per) ([^;]+?))?(?: ordina per (nome|aggiornamento|procedimenti|completezza))?"
    r'(?:; referente [“"]([^”"]+)[”"])?(; solo da verificare)?(; solo senza recapiti)?'
    r"(?: pagina ([1-9][0-9]{0,4}))?[.!?]?",
    re.I,
)


_CONTROLLO_SELEZIONE = re.compile(
    r"controlla le anagrafiche dei clienti id ([a-z0-9_-]+(?:\s*,\s*[a-z0-9_-]+)*)(?: pagina ([1-9][0-9]{0,4}))?[.!?]?",
    re.I,
)


def elenco_clienti_http_payload(question: str) -> dict | None:
    match = _ELENCO.fullmatch(question.strip())
    selezione = _CONTROLLO_SELEZIONE.fullmatch(question.strip()) if not match else None
    if not match and not selezione:
        return None

    from flask import current_app, g
    from pct.template_atti_lex_service import normalize_text
    from web.helpers import get_clienti, get_fascicoli
    from web.services.clienti_visibilita import accesso_globale_clienti, loader_clienti_visibili
    from web.services.react_clienti_bridge import build_react_clienti_payload

    def risposta(testo, blocchi=()):
        payload = direct_answer_payload(question, testo, query_type="elenco_clienti")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Anagrafica IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente:
        return risposta("Accedi allo studio per consultare i clienti.")

    ids = set()
    referente = solo_verifica = solo_senza_recapiti = ""
    if selezione:
        ids = {valore.strip() for valore in selezione[1].split(",")}
        filtro = tipo = ricerca = ordinamento = ""
        pagina_raw = selezione[2]
    else:
        filtro, tipo, ricerca, ordinamento, referente, solo_verifica, solo_senza_recapiti, pagina_raw = match.groups()
    ordinamento = (ordinamento or "nome").casefold()
    if ordinamento == "procedimenti" and not utente.ha_permesso("fascicoli.leggi"):
        return risposta("Il profilo attivo non consente di ordinare i clienti per procedimenti.")
    tipo = (tipo or "").casefold()
    filtro = (filtro or "").casefold()
    query = normalize_text(ricerca or "")
    cerca_referente = normalize_text(referente or "")
    stati = {"attivi": "attivo", "inattivi": "inattivo", "potenziali": "potenziale", "archiviati": "archiviato"}
    if filtro == "con procedimenti" and not utente.ha_permesso("fascicoli.leggi"):
        return risposta("Il profilo attivo non consente di filtrare i clienti per procedimenti.")
    tipi = {"persone fisiche": "pf", "persone giuridiche": "pg"}
    try:
        dati = build_react_clienti_payload(get_clienti=loader_clienti_visibili(get_clienti), get_fascicoli=get_fascicoli)
    except Exception:
        current_app.logger.exception("Lettura elenco clienti tramite Lex non riuscita")
        return risposta("L’elenco clienti non è disponibile in questa richiesta.")

    def senza_recapiti(voce):
        return not any(voce[campo] for campo in ("phone", "email", "pec"))

    def incompleta(voce):
        return bool(voce["missingFields"] or not voce["privacyOk"] or voce["documentExpired"] or senza_recapiti(voce))

    def corrisponde(voce):
        if ids and voce["id"] not in ids:
            return False
        if tipo and voce["type"] != tipi[tipo]:
            return False
        if cerca_referente and cerca_referente not in normalize_text(voce["attorney"]):
            return False
        if solo_verifica and not incompleta(voce) or solo_senza_recapiti and not senza_recapiti(voce):
            return False
        qualita = {
            "senza recapiti": senza_recapiti(voce),
            "da completare": incompleta(voce),
            "con campi mancanti": bool(voce["missingFields"]),
            "con procedimenti": voce["matters"] > 0 or voce["activeMatters"] > 0,
            "senza consenso privacy": not voce["privacyOk"],
            "con documenti scaduti": voce["documentExpired"],
        }
        if filtro in stati and voce["status"] != stati[filtro] or filtro in qualita and not qualita[filtro]:
            return False
        testo = normalize_text(" ".join([*(voce[campo] for campo in (
            "name", "subtitle", "fiscalId", "email", "phone", "pec", "attorney",
        )), *voce["tags"], "Persona giuridica" if voce["type"] == "pg" else "Persona fisica", voce["status"]]))
        return all(parola in testo for parola in query.split())

    voci = [voce for voce in dati["items"] if corrisponde(voce)]
    if not voci:
        return risposta("Nessuna anagrafica cliente visibile corrisponde alla richiesta.")
    voci.sort(key=lambda voce: normalize_text(voce["name"]))
    if ordinamento == "aggiornamento":
        voci.sort(key=lambda voce: voce["lastUpdated"], reverse=True)
    elif ordinamento == "procedimenti":
        voci.sort(key=lambda voce: voce["matters"], reverse=True)
    elif ordinamento == "completezza":
        voci.sort(key=lambda voce: (incompleta(voce), len(voce["missingFields"])), reverse=True)
    da_pagina = 8
    pagina = int(pagina_raw or 1)
    pagine = (len(voci) + da_pagina - 1) // da_pagina
    if pagina > pagine:
        return risposta(f"Le anagrafiche corrispondenti sono disponibili in {pagine} pagine.")
    primo = (pagina - 1) * da_pagina
    blocchi = []
    voci_pagina = voci[primo:primo + da_pagina]
    for voce in voci_pagina:
        campi = [{"label": label, "value": voce[campo]} for campo, label in (
            ("fiscalId", "Codice fiscale / Partita IVA"), ("status", "Stato"),
            ("email", "Email"), ("pec", "PEC"), ("phone", "Telefono"), ("attorney", "Referente"),
        ) if voce[campo] and voce[campo] != "-"]
        if selezione:
            elementi = []
            if senza_recapiti(voce):
                elementi.append("recapiti assenti")
            if not voce["privacyOk"]:
                elementi.append("consenso privacy da verificare")
            if voce["documentExpired"]:
                elementi.append("documento di identità scaduto")
            campi.append({"label": "Controllo anagrafica", "value": ", ".join(elementi) or "Recapiti, privacy e scadenza senza anomalie rilevate"})
        if voce["missingFields"]:
            campi.append({"label": "Campi mancanti", "value": ", ".join(voce["missingFields"])})
        blocchi.append({
            "type": "client_card", "title": voce["name"], "fields": campi,
            "actions": [{"label": "Apri anagrafica", "href": voce["href"]}],
        })
    base = " ".join(parte for parte in ("Mostra i clienti", filtro, tipo, f"cerca {ricerca}" if ricerca else "") if parte)
    if selezione:
        base = "Controlla le anagrafiche dei clienti ID " + ", ".join(sorted(ids))
    if ordinamento != "nome":
        base += f" ordina per {ordinamento}"
    if referente:
        base += f"; referente “{referente}”"
    if solo_verifica:
        base += "; solo da verificare"
    if solo_senza_recapiti:
        base += "; solo senza recapiti"
    metriche = {
        "con campi mancanti": "incompleti", "con procedimenti": "procedimenti",
        "senza consenso privacy": "privacy", "con documenti scaduti": "documenti",
    }
    parametri = {
        "q": ricerca or "", "tipo": tipi.get(tipo, ""), "stato": stati.get(filtro, "").upper(),
        "metrica": metriche.get(filtro, ""), "referente": referente or "",
        "verifica": "1" if solo_verifica or filtro == "da completare" else "",
        "senza_recapiti": "1" if solo_senza_recapiti or filtro == "senza recapiti" else "",
        "ordine": {"aggiornamento": "recenti", "procedimenti": "pratiche", "completezza": "completezza"}.get(ordinamento, ""),
    }
    filtri = urlencode({chiave: valore for chiave, valore in parametri.items() if valore})
    azioni = [{"label": "Apri Elenco clienti", "href": f"/clienti?{filtri}" if filtri else "/clienti"}]
    if accesso_globale_clienti():
        ids = ",".join(voce["id"] for voce in voci_pagina)
        azioni.append({
            "label": "Esporta questa pagina in CSV",
            "href": "/clienti/export.csv?" + urlencode({"ids": ids}),
        })
    azioni.extend({"label": label, "prompt": f"{base} pagina {numero}"}
                 for label, numero in (("Pagina precedente", pagina - 1), ("Pagina successiva", pagina + 1))
                 if 1 <= numero <= pagine)
    return risposta(f"Clienti visibili trovati {len(voci)}. Pagina {pagina} di {pagine}.", [
        *blocchi, {"type": "actions", "items": azioni},
    ])


_ESPORTA_CLIENTI = re.compile(
    r"(?:esporta|scarica) (?:l['’]elenco dei |tutti i |i )?clienti"
    r"(?: (attivi|inattivi|potenziali|archiviati)| id ((?:[a-z0-9_-]+\s*,\s*)*[a-z0-9_-]+))?"
    r" in (csv|pdf)[.!?]?",
    re.I,
)


def esporta_clienti_http_payload(question: str) -> dict | None:
    match = _ESPORTA_CLIENTI.fullmatch(question.strip())
    if not match:
        return None

    from web.services.clienti_visibilita import accesso_globale_clienti

    def risposta(testo):
        return direct_answer_payload(question, testo, query_type="esporta_clienti")

    if not accesso_globale_clienti():
        return risposta("Il profilo attivo non consente l’esportazione dell’elenco clienti.")
    stato, selezione, formato = match.groups()
    formato = formato.casefold()
    if selezione and formato != "csv":
        return risposta("Per esportare una selezione di clienti usa il formato CSV.")
    stati = {"attivi": "ATTIVO", "inattivi": "INATTIVO", "potenziali": "POTENZIALE", "archiviati": "ARCHIVIATO"}
    parametri = {"stato": stati.get((stato or "").casefold(), "")}
    if selezione:
        ids = list(dict.fromkeys(valore.strip() for valore in selezione.split(",")))
        if len(ids) > 100 or any(len(valore) > 100 for valore in ids):
            return risposta("Indica fino a 100 ID cliente per esportazione.")
        parametri["ids"] = ",".join(ids)

    payload = risposta(f"Scarica l’elenco clienti in {formato.upper()} dal gestionale.")
    payload["lex_unified_chat"] = {"engine": "Anagrafica IUSENTRA", "renderer_blocks": [{
        "type": "actions", "items": [{
            "label": f"Scarica {formato.upper()} clienti",
            "href": f"/clienti/export.{formato}?{urlencode(parametri)}",
        }],
    }]}
    return payload
