"""Lettura dello storico e del dettaglio di preventivi e incarichi registrati."""
from __future__ import annotations

import re
from urllib.parse import quote, urlencode

from .fascicolo_accesso import fascicoli_per_riferimento

from .formatting.ui_payloads import direct_answer_payload
from .http_nuova_parcella import VOCE_PARCELLA, dati_voce_parcella

_RICHIESTA = re.compile(
    r"\s*(?:leggi(?:mi)?|mostra(?:mi)?|consulta|apri)\s+(?:(?:il )?dettaglio\s+del\s+|il\s+)?preventivo\s+"
    r"(?:(?:con\s+)?(?:numero|n\.?|id|oggetto)\s+)?(.+?)"
    r"(?:\s+(?:del|per il) cliente\s+(.+?))?(?:\s+pagina ([1-9]\d{0,4}))?\s*[?!]?\s*$",
    re.I,
)
_PARCELLA = re.compile(
    r"\s*(?:prepara(?:mi)?|crea|genera(?:mi)?)\s+(?:(?:una|la) )?(parcella|fattura|proforma)"
    r"\s+(?:dal|da) preventivo\s+(?:(?:con )?(?:numero|n\.?|id|oggetto)\s+)?(.+?)"
    r"(?:\s+(?:del|per il) cliente\s+(.+?))?\s*[?!]?\s*$",
    re.I,
)
_CONVERSIONE = re.compile(
    r"\s*(?:(?:converti|trasforma)\s+(?:il )?preventivo|"
    r"(?:prepara(?:mi)?|crea|genera(?:mi)?)\s+(?:un |il )?conferimento(?: d['’]incarico)?"
    r"\s+(?:dal|da) preventivo)\s+"
    r"(?:(?:con )?(?:numero|n\.?|id|oggetto)\s+)?(.+?)"
    r"(?:\s+(?:del|per il) cliente\s+(.+?))?"
    r"(?:\s+(?:in|nel) (?:un )?conferimento(?: d['’]incarico)?)?\s*[?!]?\s*$",
    re.I,
)
_ACCETTAZIONE_STUDIO = re.compile(
    r"\s*(?:(?:registra|annota)\s+l['’]accettazione(?:\s+in studio)?\s+del|accetta(?:\s+in studio)?(?:\s+il)?)"
    r"\s+preventivo\s+(?:(?:con )?(?:numero|n\.?|id|oggetto)\s+)?(.+?)"
    r"(?:\s+(?:del|per il) cliente\s+(.+?))?(?:\s+in studio)?\s*[?!]?\s*$",
    re.I,
)
_FIRMA_STUDIO = re.compile(
    r"\s*(?:registra|annota)\s+(?:la )?firma(?:\s+(?:del )?cliente)?(?:\s+in studio)?"
    r"\s+(?:del|dell['’])\s*(?:conferimento(?: d['’]incarico)?|incarico)\s+"
    r"(?:(?:con )?(?:numero|n\.?|id|oggetto)\s+)?(.+?)"
    r"(?:\s+(?:del|per il) cliente\s+(.+?))?(?:\s+in studio)?\s*[?!]?\s*$",
    re.I,
)
_VERSIONI = re.compile(
    r"\s*(?P<azione>(?:leggi|mostra(?:mi)?|consulta|elenca)\s+(?:le )?(?:versioni|revisioni)"
    r"|(?:crea|prepara|genera)\s+(?:una )?(?:nuova )?(?:versione|revisione))"
    r"\s+(?:del|di) preventivo\s+(?:(?:con )?(?:numero|n\.?|id|oggetto)\s+)?(.+?)"
    r"(?:\s+(?:del|per il) cliente\s+(.+?))?(?:\s+pagina ([1-9]\d{0,4}))?\s*[?!]?\s*$",
    re.I,
)
_CRONOLOGIA = re.compile(
    r"\s*(?:leggi|mostra(?:mi)?|consulta|elenca)\s+(?:(?:la|lo) )?(?:cronologia|storico commerciale)"
    r"\s+(?:del|dell['’])\s*(preventivo|conferimento(?: d['’]incarico)?|incarico)\s+"
    r"(?:(?:con )?(?:numero|n\.?|id|oggetto)\s+)?(.+?)"
    r"(?:\s+(?:del|per il) cliente\s+(.+?))?(?:\s+pagina ([1-9]\d{0,4}))?\s*[?!]?\s*$",
    re.I,
)
_PIANO_RATE = re.compile(
    r"\s*(?:leggi|mostra(?:mi)?|consulta|elenca)\s+(?:il piano (?:dei |di )?pagamenti|le rate)"
    r"\s+del preventivo\s+(?:(?:con )?(?:numero|n\.?|id|oggetto)\s+)?(.+?)"
    r"(?:\s+(?:del|per il) cliente\s+(.+?))?(?:\s+pagina ([1-9]\d{0,4}))?\s*[?!]?\s*$",
    re.I,
)
_NUOVA_RATA = re.compile(
    r"\s*(?:aggiungi|prepara|inserisci)\s+(?:una )?rata\s+"
    r'(?P<descrizione>"[^"\r\n]+"|“[^”\r\n]+”|«[^»\r\n]+»)\s+'
    r"(?:da|di)\s+(?:€\s*)?(?P<importo>[0-9]{1,8}(?:[.,][0-9]{1,2})?)\s*(?:euro|€)?"
    r"\s+(?:con )?scadenza\s+(?P<data>[0-9]{4}-[0-9]{2}-[0-9]{2}|[0-9]{1,2}/[0-9]{1,2}/[0-9]{4})"
    r"\s+(?:al|nel|del) preventivo\s+(?:(?:con )?(?:numero|n\.?|id|oggetto)\s+)?(?P<riferimento>.+?)"
    r"(?:\s+(?:del|per il) cliente\s+(?P<cliente>.+?))?\s*[?!]?\s*$",
    re.I,
)
_STATO = re.compile(
    r"\s*(?:imposta|cambia|aggiorna)\s+(?:lo )?stato\s+(?:del|dell['’])\s*"
    r"(preventivo|conferimento(?: d['’]incarico)?|incarico)\s+"
    r"(?:(?:con )?(?:numero|n\.?|id|oggetto)\s+)?(.+?)"
    r"(?:\s+(?:del|per il) cliente\s+(.+?))?\s+(?:a|in|su)\s+([\w ]{1,32})\s*[?!]?\s*$",
    re.I,
)
_PDF = re.compile(
    r"\s*(?:apri(?:mi)?|mostra(?:mi)?|visualizza|scarica)\s+(?:il )?pdf\s+"
    r"(?:del|dell['’])\s*(preventivo|conferimento(?: d['’]incarico)?|incarico)\s+"
    r"(?:(?:con )?(?:numero|n\.?|id|oggetto)\s+)?(.+?)"
    r"(?:\s+(?:del|per il) cliente\s+(.+?))?\s*[?!]?\s*$",
    re.I,
)
_CONFERIMENTO = re.compile(
    r"\s*(?:leggi(?:mi)?|mostra(?:mi)?|consulta|apri)\s+(?:(?:il )?dettaglio\s+(?:del|dell['’])\s*|il\s+|l['’])?"
    r"(?:conferimento(?:\s+d['’]incarico)?|incarico)\s+"
    r"(?:(?:con\s+)?(?:numero|n\.?|id|oggetto)\s+)?(.+?)"
    r"(?:\s+(?:del|per il) cliente\s+(.+?))?\s*[?!]?\s*$",
    re.I,
)
_ARCHIVIO = re.compile(
    r"\s*(?:elenca(?:mi)?|mostra(?:mi)?|consulta|apri)\s+(?:(?:lo storico|l['’]archivio) (?:dei|degli) |i |gli )?"
    r"(preventivi|conferimenti(?: d['’]incarico)?|incarichi)"
    r"(?:\s+(?:del|per il) cliente (.+?))?(?:\s+(?:nel|del) fascicolo (.+?))?"
    r"(?:\s+(?:con )?stato ([\w-]+))?(?:\s+(?:anno|dell['’]anno) (\d{4}))?"
    r"(?:\s+pagina ([1-9]\d{0,4}))?\s*[?!]?\s*$",
    re.I,
)
_NUOVO = re.compile(
    r"\s*(?:prepara(?:mi)?|crea|genera(?:mi)?)\s+(?:(?:un|il)\s+)?(?:nuovo\s+)?"
    r"(?P<tipo>preventivo|conferimento(?: d['’]incarico)?)"
    r"\s+(?:(?:per (?:il )?|del )?cliente\s+(?P<cliente>.+?)"
    r"(?:\s+(?:nel|del) fascicolo\s+(?P<fascicolo>.+?))?"
    r"|(?:per (?:il )?|nel |del )fascicolo\s+(?P<solo_fascicolo>.+?))"
    r'(?:\s+(?:con )?oggetto\s+(?P<oggetto>"[^"\r\n]+"|“[^”\r\n]+”|«[^»\r\n]+»))?'
    r"(?:\s+(?:con )?compenso\s+(?P<compenso>\d{1,8}(?:[.,]\d{1,2})?)\s*(?:euro|€)?)?"
    r"(?P<voci>\s+(?:con )?voc[ei]\s+.+)?\s*[?!]?\s*$",
    re.I,
)
_PER_PAGINA = 8


def _riferimento_preventivo(question: str) -> tuple[str, str, int] | None:
    match = _RICHIESTA.fullmatch(question)
    if not match:
        return None
    riferimento, cliente, pagina = match.groups()
    if re.match(r"(?:del|per il)\s+cliente\b", riferimento, re.I):
        return None
    nome = riferimento.strip(' “„”«»"')
    return (nome, (cliente or "").strip(' “„”«»"'), int(pagina or 1)) if nome else None


def _eventi_commerciali(preventivo, incarichi: list, href_fascicolo) -> list[dict]:
    from pct.formatting import format_datetime_it, parse_datetime_rome

    eventi = []

    def aggiungi(data, voce, titolo: str, url: str, modo: str = "") -> None:
        istante = parse_datetime_rome(data)
        if istante is None:
            return
        fonte = voce.numero or voce.id
        eventi.append((istante, {
            "date": format_datetime_it(istante), "title": titolo,
            "source": f"{fonte} · {modo}" if modo else fonte, "url": url,
        }))

    if preventivo:
        url = f"/preventivi/p/{quote(str(preventivo.id), safe='')}"
        aggiungi(preventivo.creato_il, preventivo, "Preventivo creato", url)
        aggiungi(preventivo.inviato_cliente_il, preventivo, "Invio registrato", url)
        aggiungi(preventivo.portale_aperto_il, preventivo, "Prima apertura sul portale", url)
        aggiungi(preventivo.accettato_il, preventivo, "Accettazione registrata", url, preventivo.accettato_via)
    for incarico in incarichi:
        url = f"/preventivi/conferimento/{quote(str(incarico.id), safe='')}"
        aggiungi(incarico.creato_il, incarico, "Conferimento creato", url)
        if incarico.firma_cliente_eseguita:
            aggiungi(incarico.firma_cliente_il, incarico, "Firma del cliente registrata", url, incarico.firma_cliente_via)
        url_fascicolo = href_fascicolo(incarico)
        if url_fascicolo:
            aggiungi(incarico.fascicolo_aperto_il, incarico, "Fascicolo aperto e collegato", url_fascicolo)
    return [evento for _, evento in sorted(eventi, key=lambda evento: evento[0])]


def preventivo_http_payload(question: str) -> dict | None:
    richiesta = _riferimento_preventivo(question)
    archivio = _ARCHIVIO.fullmatch(question)
    conferimento = bool(archivio and archivio[1].lower() != "preventivi")
    pdf = _PDF.fullmatch(question)
    cambio_stato = _STATO.fullmatch(question)
    operazione = pdf or cambio_stato
    if operazione:
        conferimento = operazione[1].casefold() != "preventivo"
        richiesta = operazione[2].strip(' “„”«»"'), (operazione[3] or "").strip(' “„”«»"'), 1
    conversione = _CONVERSIONE.fullmatch(question)
    parcella = _PARCELLA.fullmatch(question)
    if parcella:
        richiesta = parcella[2].strip(' “„”«»"'), (parcella[3] or "").strip(' “„”«»"'), 1
    if conversione:
        richiesta = conversione[1].strip(' “„”«»"'), (conversione[2] or "").strip(' “„”«»"'), 1
    accettazione = _ACCETTAZIONE_STUDIO.fullmatch(question)
    if accettazione:
        richiesta = accettazione[1].strip(' “„”«»"'), (accettazione[2] or "").strip(' “„”«»"'), 1
    firma = _FIRMA_STUDIO.fullmatch(question)
    if firma:
        conferimento = True
        richiesta = firma[1].strip(' “„”«»"'), (firma[2] or "").strip(' “„”«»"'), 1
    cronologia = _CRONOLOGIA.fullmatch(question)
    if cronologia:
        conferimento = cronologia[1].casefold() != "preventivo"
        richiesta = cronologia[2].strip(' “„”«»"'), (cronologia[3] or "").strip(' “„”«»"'), int(cronologia[4] or 1)
    versioni = _VERSIONI.fullmatch(question)
    nuova_versione = bool(versioni and versioni["azione"].split()[0].casefold() in {"crea", "prepara", "genera"})
    if versioni:
        richiesta = versioni[2].strip(' “„”«»"'), (versioni[3] or "").strip(' “„”«»"'), int(versioni[4] or 1)
    piano_rate = _PIANO_RATE.fullmatch(question)
    nuova_rata = _NUOVA_RATA.fullmatch(question)
    if piano_rate:
        richiesta = piano_rate[1].strip(' “„”«»"'), (piano_rate[2] or "").strip(' “„”«»"'), int(piano_rate[3] or 1)
    if nuova_rata:
        richiesta = nuova_rata["riferimento"].strip(' “„”«»"'), (nuova_rata["cliente"] or "").strip(' “„”«»"'), 1
    if not richiesta and not archivio:
        match = _CONFERIMENTO.fullmatch(question)
        if not match or re.match(r"(?:del|per il)\s+cliente\b", match[1], re.I):
            return None
        richiesta = match[1].strip(' “„”«»"'), (match[2] or "").strip(' “„”«»"'), 1
        conferimento = True
    tipo = "conferimento" if conferimento else "preventivo"

    from flask import g
    from pct.formatting import format_euro_it
    from pct.template_atti_lex_service import clienti_per_riferimento, fascicolo_nominato_corrisponde, normalize_text
    from web.helpers import get_clienti, get_fascicoli, get_preventivi_readonly
    from web.services.clienti_visibilita import cliente_visibile, loader_clienti_visibili
    from web.services.react_preventivi_bridge import (
        conferimento_archive_item, conferimento_detail_item, preventivo_archive_item, preventivo_detail_item,
    )

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type=f"{tipo}_archivio" if archivio else f"{tipo}_registrato")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Preventivi IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fatturazione.leggi"):
        return risposta(f"Il profilo attivo non consente di consultare questo {tipo}.")
    if (conversione or parcella or accettazione or firma or nuova_versione or nuova_rata) and not utente.ha_permesso("fatturazione.scrivi"):
        return risposta("Il profilo attivo non consente questa operazione.")
    if cambio_stato:
        from pct.preventivi import StatoConferimento, StatoPreventivo

        if not utente.ha_permesso("fatturazione.scrivi"):
            return risposta(f"Il profilo attivo non consente di aggiornare questo {tipo}.")
        classe_stato = StatoConferimento if conferimento else StatoPreventivo
        stati = {normalize_text(s.value): s.value for s in classe_stato}
        destinazione = stati.get(normalize_text(cambio_stato[4]))
        if not destinazione:
            return risposta("Indica uno stato disponibile. " + ", ".join(stati) + ".")
    if archivio:
        _, nome_cliente, riferimento_fascicolo, stato, anno, pagina_archivio = archivio.groups()
        riferimento = ""
        nome_cliente = (nome_cliente or "").strip(' “„”«»"')
        riferimento_fascicolo = normalize_text(riferimento_fascicolo or "")
        pagina = int(pagina_archivio or 1)
    else:
        riferimento, nome_cliente, pagina = richiesta
    chiave = normalize_text(riferimento)
    if not archivio and not chiave:
        return risposta(f"Indica il numero o l’ID del {tipo}.")
    clienti = loader_clienti_visibili(get_clienti)()
    id_cliente = ""
    if nome_cliente:
        candidati = clienti_per_riferimento(list(clienti.tutti(stato=None)), normalize_text(nome_cliente))
        if not candidati:
            return risposta("Non ho trovato una scheda cliente visibile con questo riferimento.")
        if len(candidati) > 1:
            return risposta("Più schede cliente visibili corrispondono. Indica il codice fiscale o l’ID della scheda.")
        id_cliente = candidati[0].id
    gestore = get_preventivi_readonly()
    if conferimento:
        disponibili = gestore.conferimenti_per_cliente(id_cliente) if id_cliente else gestore.tutti_conferimenti()
    else:
        disponibili = gestore.preventivi_per_cliente(id_cliente) if id_cliente else gestore.tutti_preventivi()
    def leggi_fascicolo(voce):
        if not voce.id_fascicolo or not utente.ha_permesso("fascicoli.leggi"):
            return None
        fascicolo = get_fascicoli().get(voce.id_fascicolo)
        if fascicolo and (not fascicolo.id_cliente or fascicolo.id_cliente == voce.id_cliente):
            return fascicolo
        return None

    risultati = []
    for voce in disponibili:
        riferimenti = [voce.id, voce.numero]
        if id_cliente:
            riferimenti.append(voce.oggetto)
        if not archivio and chiave not in {normalize_text(v) for v in riferimenti}:
            continue
        if id_cliente and id_cliente != voce.id_cliente:
            continue
        if voce.id_cliente and not cliente_visibile(voce.id_cliente):
            continue
        fascicolo = leggi_fascicolo(voce)
        if voce.id_fascicolo and fascicolo is None:
            continue
        if archivio:
            data = voce.data_incarico if conferimento else voce.data_emissione
            if anno and str(data or "")[:4] != anno:
                continue
            if stato and normalize_text(getattr(voce.stato, "value", voce.stato)) != normalize_text(stato):
                continue
            if riferimento_fascicolo and (
                not fascicolo or not fascicolo_nominato_corrisponde(fascicolo, riferimento_fascicolo)
            ):
                continue
        risultati.append((voce, fascicolo))
    if archivio:
        if not risultati:
            return risposta("Nessuna registrazione visibile corrisponde ai filtri.")
        if riferimento_fascicolo and len({voce.id_fascicolo for voce, _ in risultati}) > 1:
            return risposta("Più fascicoli corrispondono. Indica il cliente e l’ufficio giudiziario oppure l’ID del fascicolo.")
        primo = (pagina - 1) * _PER_PAGINA
        totale = (len(risultati) + _PER_PAGINA - 1) // _PER_PAGINA
        if pagina > totale:
            return risposta(f"Lo storico è disponibile in {totale} pagine.")
        percorso = "conferimento" if conferimento else "p"
        proietta = conferimento_archive_item if conferimento else preventivo_archive_item
        blocchi = []
        azioni = []
        for voce, fascicolo in risultati[primo:primo + _PER_PAGINA]:
            cliente = clienti.get(voce.id_cliente) if voce.id_cliente else None
            dati = proietta(voce, {voce.id_cliente: cliente} if cliente else {},
                            {voce.id_fascicolo: fascicolo} if fascicolo else {})
            blocchi.append({
                "type": "client_card", "title": dati["subject"], "subtitle": dati["number"],
                "fields": [{"label": label, "value": dati[key]} for key, label in (
                    ("customerName", "Cliente"), ("caseTitle", "Fascicolo"), ("stateLabel", "Stato"),
                    ("engagementAt" if conferimento else "issuedAt", "Data"), ("amountDisplay", "Importo"),
                ) if dati[key]],
            })
            azioni.append({"label": f"Apri {dati['number']}",
                           "href": f"/preventivi/{percorso}/{quote(str(voce.id), safe='')}"})
        azioni.append({"label": "Apri lo storico", "href": "/preventivi"})
        return risposta(f"{len(risultati)} registrazioni visibili. Pagina {pagina} di {totale}.",
                        [*blocchi, {"type": "actions", "title": "Registrazioni", "items": azioni}])
    if not risultati:
        return risposta(f"Non ho trovato un {tipo} visibile con questo riferimento. Per cercare per oggetto indica anche il cliente.")
    percorso = "conferimento" if conferimento else "p"
    fonte = {"type": "actions", "title": "Fonte", "items": [{
        "label": f"Apri il {tipo} {voce.numero or voce.id}", "href": f"/preventivi/{percorso}/{quote(str(voce.id), safe='')}",
    } for voce, _ in risultati[:8]]}
    if len(risultati) > 1:
        return risposta("Ci sono più risultati. Indica il numero o l’ID di quello corretto.", [fonte])
    voce, fascicolo = risultati[0]
    if nuova_rata:
        from datetime import date, datetime

        descrizione = nuova_rata["descrizione"].strip(' “„”«»"')
        importo = nuova_rata["importo"].replace(",", ".")
        try:
            testo_data = nuova_rata["data"]
            scadenza = datetime.strptime(testo_data, "%d/%m/%Y").date() if "/" in testo_data else date.fromisoformat(testo_data)
        except ValueError:
            return risposta("Indica una data di scadenza valida.")
        if not descrizione or len(descrizione) > 160 or float(importo) <= 0:
            return risposta("Indica una descrizione fino a 160 caratteri e un importo positivo.")
        href = fonte["items"][0]["href"] + "#rata-preventivo-lex?" + urlencode({
            "revision": voce.revisione, "descrizione": descrizione, "importo": importo, "scadenza": scadenza.isoformat(),
        })
        fonte["items"].insert(0, {"label": "Verifica la nuova rata", "href": href})
        return risposta(f"Rata di {format_euro_it(float(importo))} proposta per il preventivo {voce.numero or voce.id}. Conferma dalla scheda.", [fonte])
    if piano_rate:
        from pct.formatting import format_date_it

        rate = voce.piano_pagamenti
        if not rate:
            return risposta("Il preventivo non ha rate registrate.", [fonte])
        pagine = (len(rate) + _PER_PAGINA - 1) // _PER_PAGINA
        if pagina > pagine:
            return risposta(f"Il piano di pagamento è disponibile in {pagine} pagine.", [fonte])
        inizio = (pagina - 1) * _PER_PAGINA
        blocchi = []
        for rata in rate[inizio:inizio + _PER_PAGINA]:
            campi = [{"label": "Importo", "value": format_euro_it(rata.importo)},
                     {"label": "Scadenza", "value": format_date_it(rata.scadenza)},
                     {"label": "Stato", "value": "Pagata" if rata.pagato else "Da pagare"}]
            if rata.pagato and rata.data_pagamento:
                campi.append({"label": "Data pagamento", "value": format_date_it(rata.data_pagamento)})
            blocchi.append({"type": "client_card", "title": rata.descrizione or "Rata", "fields": campi})
        return risposta(f"{len(rate)} rate registrate. Pagina {pagina} di {pagine}.", [*blocchi, fonte])
    if versioni:
        if not voce.id_cliente:
            return risposta("Il preventivo deve avere un cliente visibile collegato.", [fonte])
        disponibili_versioni = {p.id: p for p in gestore.preventivi_per_cliente(voce.id_cliente)}
        figli = {}
        for record in disponibili_versioni.values():
            if record.id_preventivo_precedente:
                figli.setdefault(record.id_preventivo_precedente, []).append(record.id)
        if nuova_versione:
            if figli.get(voce.id) or voce.stato.value == "REVISIONATO":
                return risposta("Esiste già una revisione a partire da questo preventivo. Consulta le versioni per scegliere quella più recente.", [fonte])
            href = fonte["items"][0]["href"] + "#revisione-preventivo-lex?" + urlencode({"revision": voce.revisione})
            fonte["items"].insert(0, {"label": "Verifica la nuova revisione", "href": href})
            return risposta(f"Preventivo {voce.numero or voce.id}. La conferma crea una nuova bozza e aggiorna la versione precedente.", [fonte])
        visitati = set()
        catena = []
        da_visitare = [voce.id]
        while da_visitare:
            identificativo = da_visitare.pop()
            if identificativo in visitati:
                continue
            visitati.add(identificativo)
            record = disponibili_versioni.get(identificativo)
            if not record or (record.id_fascicolo and not leggi_fascicolo(record)):
                continue
            catena.append(record)
            da_visitare.extend(figli.get(record.id, []))
            if record.id_preventivo_precedente:
                da_visitare.append(record.id_preventivo_precedente)
        catena.sort(key=lambda p: (p.versione, p.creato_il, p.id))
        pagine = max(1, (len(catena) + _PER_PAGINA - 1) // _PER_PAGINA)
        if pagina > pagine:
            return risposta(f"Le versioni sono disponibili in {pagine} pagine.", [fonte])
        inizio = (pagina - 1) * _PER_PAGINA
        blocchi = []
        for record in catena[inizio:inizio + _PER_PAGINA]:
            numero = record.numero or record.id
            blocchi.append({
                "type": "client_card", "title": f"Versione {record.versione} · {numero}", "subtitle": record.oggetto,
                "fields": [{"label": "Stato", "value": record.stato.value},
                           {"label": "Totale registrato", "value": format_euro_it(record.totale)}],
                "actions": [{"label": f"Apri {numero}", "href": f"/preventivi/p/{quote(str(record.id), safe='')}"}],
            })
        return risposta(f"{len(catena)} versioni visibili. Pagina {pagina} di {pagine}.", [*blocchi, fonte])
    if cronologia:
        def collegamento_visibile(collegato) -> bool:
            return bool(collegato and voce.id_cliente and collegato.id_cliente == voce.id_cliente
                        and (not collegato.id_fascicolo or leggi_fascicolo(collegato)))

        def href_fascicolo(collegato) -> str:
            return f"/fascicoli/{quote(str(collegato.id_fascicolo), safe='')}" if collegato.id_fascicolo else ""

        if conferimento:
            preventivo = gestore.get_preventivo(voce.id_preventivo) if voce.id_preventivo else None
            if not collegamento_visibile(preventivo):
                preventivo = None
            incarichi = [voce]
        else:
            preventivo = voce
            incarichi = [c for c in gestore.conferimenti_per_preventivo(voce.id) if collegamento_visibile(c)]
        eventi = _eventi_commerciali(preventivo, incarichi, href_fascicolo)
        if not eventi:
            return risposta("Nessun evento commerciale con data è visibile per questa registrazione.", [fonte])
        pagine = (len(eventi) + _PER_PAGINA - 1) // _PER_PAGINA
        if pagina > pagine:
            return risposta(f"La cronologia è disponibile in {pagine} pagine.", [fonte])
        inizio = (pagina - 1) * _PER_PAGINA
        stato = f"Stato corrente {voce.stato.value}."
        if preventivo and not preventivo.accettato_il and preventivo.stato.value in {"ACCETTATO", "CONVERTITO"}:
            stato += " La data dell’accettazione non risulta registrata."
        return risposta(f"Cronologia del {tipo} {voce.numero or voce.id}. {stato} Pagina {pagina} di {pagine}.", [
            {"type": "timeline", "title": "Eventi commerciali registrati", "items": eventi[inizio:inizio + _PER_PAGINA]},
            fonte,
        ])
    if firma:
        if voce.firma_cliente_eseguita:
            return risposta("La firma del cliente risulta già registrata.", [fonte])
        cliente = clienti.get(voce.id_cliente) if voce.id_cliente else None
        if not cliente:
            return risposta("Il conferimento deve avere un cliente visibile collegato.", [fonte])
        href = fonte["items"][0]["href"] + "#firma-studio-lex?" + urlencode({"revision": voce.revisione})
        fonte["items"].insert(0, {"label": "Verifica la firma in studio", "href": href})
        return risposta(f"Conferimento {voce.numero or voce.id} di {cliente.nome_completo}. Conferma nella scheda solo se il cliente ha già firmato.", [fonte])
    if accettazione:
        if voce.stato.value in {"ACCETTATO", "CONVERTITO"}:
            return risposta("L’accettazione del preventivo risulta già registrata.", [fonte])
        cliente = clienti.get(voce.id_cliente) if voce.id_cliente else None
        if not cliente:
            return risposta("Il preventivo deve avere un cliente visibile collegato.", [fonte])
        href = fonte["items"][0]["href"] + "#accettazione-studio-lex?" + urlencode({"revision": voce.revisione})
        fonte["items"].insert(0, {"label": "Verifica l’accettazione in studio", "href": href})
        return risposta(f"Preventivo {voce.numero or voce.id} di {cliente.nome_completo}. Conferma nella scheda solo se il cliente ha già accettato in studio.", [fonte])
    if parcella:
        if not voce.id_cliente or not clienti.get(voce.id_cliente):
            return risposta("Il preventivo deve avere un cliente visibile collegato.", [fonte])
        documento = parcella[1].casefold()
        parametri = {
            "id_preventivo": voce.id,
            "documento_operativo": "PROFORMA" if documento == "proforma" else "FATTURA",
        }
        fonte["items"].insert(0, {
            "label": f"Apri la {documento} precompilata",
            "href": "/fatturazione/nuova?" + urlencode(parametri),
        })
        return risposta(f"Ho predisposto la {documento} dal preventivo {voce.numero or voce.id}. Verifica le voci e il calcolo nel modulo prima di salvare.", [fonte])
    if conversione:
        from web.services.react_preventivi_bridge import STATI_PREVENTIVO_COLLEGABILE

        cliente = clienti.get(voce.id_cliente) if voce.id_cliente else None
        if not cliente:
            return risposta("Il preventivo deve avere un cliente visibile collegato.", [fonte])
        esistenti = gestore.conferimenti_per_preventivo(voce.id)
        if esistenti:
            for incarico in esistenti[:8]:
                if incarico.id_cliente != voce.id_cliente or incarico.id_fascicolo != voce.id_fascicolo:
                    continue
                fonte["items"].insert(0, {
                    "label": f"Apri il conferimento {incarico.numero or incarico.id}",
                    "href": f"/preventivi/conferimento/{quote(str(incarico.id), safe='')}",
                })
            return risposta("Il preventivo ha già un conferimento collegato. Verifica la scheda prima di crearne un altro.", [fonte])
        if voce.stato.value not in STATI_PREVENTIVO_COLLEGABILE:
            return risposta("Lo stato attuale del preventivo non è disponibile per il collegamento nel modulo di conferimento.", [fonte])
        parametri = {"id_preventivo": voce.id, "id_cliente": cliente.id}
        if fascicolo:
            parametri["id_fascicolo"] = fascicolo.id
        fonte["items"].insert(0, {
            "label": "Apri il conferimento precompilato",
            "href": "/preventivi/conferimento/nuovo?" + urlencode(parametri),
        })
        return risposta(f"Conferimento predisposto dal preventivo {voce.numero or voce.id} di {cliente.nome_completo}. Verifica i dati e salva dal modulo.", [fonte])
    if cambio_stato:
        numero = voce.numero or voce.id
        if voce.stato.value == destinazione:
            return risposta(f"Lo stato del {tipo} {numero} è già {destinazione}.", [fonte])
        href = fonte["items"][0]["href"] + "#stato-preventivi-lex?" + urlencode({
            "stato": destinazione, "revision": voce.revisione,
        })
        fonte["items"].insert(0, {"label": "Verifica e conferma lo stato", "href": href})
        return risposta(f"{tipo.capitalize()} {numero}. Passaggio da {voce.stato.value} a {destinazione} da confermare.", [fonte])
    if pdf:
        numero = voce.numero or voce.id
        href = f"/preventivi/{percorso}/{quote(str(voce.id), safe='')}/pdf"
        fonte["items"].insert(0, {"label": f"Scarica PDF {numero}", "href": href + "?download=1"})
        if question.lstrip().casefold().startswith("scarica"):
            return risposta(f"Il PDF del {tipo} {numero} è disponibile per il download.", [fonte])
        return risposta(f"PDF del {tipo} {numero}.", [
            {"type": "preventivi_pdf", "title": f"PDF {tipo} {numero}", "href": href + "?viewer=mobile"}, fonte,
        ])
    cliente = clienti.get(voce.id_cliente) if voce.id_cliente else None
    if conferimento:
        origine = gestore.get_preventivo(voce.id_preventivo) if voce.id_preventivo else None
        if origine and (not voce.id_cliente or origine.id_cliente != voce.id_cliente):
            origine = None
        dati = conferimento_detail_item(voce, cliente, fascicolo, origine)
        if origine:
            fonte["items"].append({
                "label": f"Apri il preventivo di origine {dati['preventivoNumber']}",
                "href": f"/preventivi/p/{quote(str(origine.id), safe='')}",
            })
        blocco = {"type": "client_card", "title": dati["subject"], "subtitle": dati["number"],
            "fields": [{"label": label, "value": dati[key]} for key, label in (
                ("customerName", "Cliente"), ("caseTitle", "Fascicolo"), ("stateLabel", "Stato"),
                ("engagementAt", "Data incarico"), ("lawyer", "Avvocato referente"), ("barCouncil", "Ordine"),
                ("barNumber", "Iscrizione all’albo"), ("compensationType", "Tipo di compenso"),
                ("amountDisplay", "Compenso pattuito"), ("signatureMethod", "Firma cliente"),
                ("signedAt", "Data firma"), ("preventivoNumber", "Preventivo di origine"), ("notes", "Note"),
            ) if dati[key]]}
        blocco["fields"].append({"label": "Firma registrata", "value": "Sì" if dati["signed"] else "No"})
        return risposta(f"Dettaglio del conferimento {dati['number']}.", [blocco, fonte])
    dati = preventivo_detail_item(
        voce, {voce.id_cliente: cliente} if cliente else {},
        {voce.id_fascicolo: fascicolo} if fascicolo else {},
    )
    righe = [{"title": r["descrizione"], "subtitle": r["tipo"], "amount": r["importoDisplay"]} for r in dati["voci"]]
    righe.extend({
        "title": rata.descrizione or "Rata", "subtitle": " · ".join(filter(None, (
            "Piano pagamenti", rata.scadenza, "Pagata" if rata.pagato else "Da pagare",
        ))), "amount": format_euro_it(rata.importo),
    } for rata in voce.piano_pagamenti)
    totale = max(1, (len(righe) + _PER_PAGINA - 1) // _PER_PAGINA)
    if pagina > totale:
        return risposta(f"Il preventivo è disponibile in {totale} pagine.", [fonte])
    blocchi = [{"type": "client_card", "title": dati["subject"], "subtitle": dati["number"],
        "fields": [{"label": label, "value": dati[key]} for key, label in (
            ("customerName", "Cliente"), ("caseTitle", "Fascicolo"), ("stateLabel", "Stato"),
            ("issuedAt", "Emissione"), ("dueAt", "Validità"), ("amountDisplay", "Totale registrato"),
        ) if dati[key]]}]
    primo = (pagina - 1) * _PER_PAGINA
    blocchi.extend({
        "type": "client_card", "title": riga["title"] or "Voce", "subtitle": riga["subtitle"],
        "fields": [{"label": "Importo", "value": riga["amount"]}],
    } for riga in righe[primo:primo + _PER_PAGINA])
    risposta_testo = f"Dettaglio del preventivo {dati['number']}. Pagina {pagina} di {totale}."
    if pagina < totale:
        risposta_testo += f" Per continuare, ripeti la richiesta con «pagina {pagina + 1}»."
    return risposta(risposta_testo, [*blocchi, fonte])


def nuovo_preventivo_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    richiesta = _NUOVO.fullmatch(question)
    if not richiesta:
        return None

    from flask import g
    from pct.template_atti_lex_service import clienti_per_riferimento, normalize_text
    from web.helpers import get_clienti, get_fascicoli
    from web.services.clienti_visibilita import loader_clienti_visibili

    def risposta(testo: str) -> dict:
        return direct_answer_payload(question, testo, query_type="nuovo_preventivo_conferimento")

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(f"fatturazione.{azione}") for azione in ("leggi", "scrivi")):
        return risposta("Il profilo attivo non consente la preparazione del modulo.")
    conferimento = richiesta["tipo"].casefold().startswith("conferimento")
    oggetto = (richiesta["oggetto"] or "").strip(' “„”«»"')
    compenso = (richiesta["compenso"] or "").replace(",", ".")
    testo_voci = (richiesta["voci"] or "").rstrip("!? ")
    if len(oggetto) > 240 or (conferimento and testo_voci) or (not conferimento and compenso):
        return risposta("Indica un oggetto fino a 240 caratteri, le voci per il preventivo o il compenso per il conferimento.")
    frammento = {}
    if oggetto:
        frammento["oggetto"] = oggetto
    if compenso:
        frammento["compenso"] = compenso
    tipi = {"ONORARIO": "ONORARIO", "SPESE": "SPESE", "ANTICIPO": "ANTICIPAZIONE"}
    numero = 0
    while testo_voci:
        voce = VOCE_PARCELLA.match(testo_voci)
        riga = dati_voce_parcella(voce, consenti_zero=True) if voce else None
        if not riga or riga["tipo"] not in tipi or voce[5] or numero >= 5:
            return risposta("Indica fino a cinque voci con descrizione tra virgolette e importo, per esempio «voce “Colloquio” da 150 euro».")
        numero += 1
        frammento[f"descrizione{numero}"] = riga["descrizione"]
        frammento[f"tipo{numero}"] = tipi[riga["tipo"]]
        frammento[f"importo{numero}"] = riga["prezzo_unitario"]
        testo_voci = testo_voci[voce.end():]

    riferimento_fascicolo = richiesta["fascicolo"] or richiesta["solo_fascicolo"]
    fascicolo = None
    if riferimento_fascicolo or fascicolo_id:
        if not utente.ha_permesso("fascicoli.leggi"):
            return risposta("Il profilo attivo non consente di consultare il fascicolo.")
        candidati = fascicoli_per_riferimento(
            get_fascicoli(), (riferimento_fascicolo or "").strip(' “„”«»"'), fascicolo_id,
        )
        if len(candidati) != 1:
            return risposta("Indica un solo fascicolo visibile, usando l’ID oppure il RG con l’ufficio giudiziario.")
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

    tipo = "conferimento" if conferimento else "preventivo"
    pagina = "/preventivi/conferimento/nuovo" if conferimento else "/preventivi/nuovo"
    parametri = {"id_cliente": cliente.id}
    campi = [{"label": "Cliente", "value": cliente.nome_completo}]
    if fascicolo:
        parametri["id_fascicolo"] = fascicolo.id
        campi.append({"label": "Fascicolo", "value": fascicolo.titolo})
    href = pagina + "?" + urlencode(parametri)
    if frammento:
        href += "#bozza-preventivi-lex?" + urlencode(frammento)
    payload = risposta(f"Ho predisposto il modulo per il {tipo}. Verifica e completa i dati prima di salvare.")
    payload["lex_unified_chat"] = {"engine": "Preventivi IUSENTRA", "renderer_blocks": [
        {"type": "client_card", "title": f"Nuovo {tipo}", "fields": campi},
        {"type": "actions", "items": [{"label": f"Apri il modulo {tipo}", "href": href}]},
    ]}
    return payload
