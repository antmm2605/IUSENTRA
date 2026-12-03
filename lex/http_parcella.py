"""Lettura di una parcella o fattura registrata e del saldo risultante dagli incassi."""
from __future__ import annotations

import re
from decimal import Decimal
from urllib.parse import quote, urlencode

from .formatting.ui_payloads import direct_answer_payload

_RICHIESTA = re.compile(
    r"\s*(?:leggi(?:mi)?|mostra(?:mi)?|consulta|apri)\s+(?:(?:il )?dettaglio\s+(?:della\s+|del\s+)|la\s+)?"
    r"(parcella|fattura|proforma)\s+(?:(?:con\s+)?(?:numero|n\.?|id)\s+)?"
    r"([a-z0-9][a-z0-9/_.-]{0,100})(?:\s+(?:del|per il) cliente\s+(.+?))?"
    r"(?:\s+pagina ([1-9]\d{0,4}))?\s*[?!]?\s*$",
    re.I,
)
_INCASSI = re.compile(
    r"\s*(?:leggi(?:mi)?|mostra(?:mi)?|elenca(?:mi)?|consulta|quali sono)\s+(?:(?:gli|i)\s+)?"
    r"(?:incassi|pagamenti registrati|movimenti di cassa)\s+della\s+(parcella|fattura|proforma)\s+"
    r"(?:(?:numero|n\.?|id)\s+)?([a-z0-9][a-z0-9/_.-]{0,100})"
    r"(?:\s+(?:del|per il) cliente\s+(.+?))?(?:\s+pagina ([1-9]\d{0,4}))?\s*[?!]?\s*$",
    re.I,
)
_PREPARA_INCASSO = re.compile(
    r"\s*(?:prepara|registra|annota)\s+(?:(?:un|l['’])\s*)?incasso\s+di\s+"
    r"(\d{1,12}(?:[.,]\d{1,2})?)\s*(?:euro|€)?\s+(?:per la|della)\s+(parcella|fattura|proforma)\s+"
    r"(?:(?:numero|n\.?|id)\s+)?([a-z0-9][a-z0-9/_.-]{0,100})"
    r"(?:\s+(?:del|per il) cliente\s+(.+?))?\s+il\s+(\d{4}-\d{2}-\d{2}|\d{2}/\d{2}/\d{4})"
    r"\s+(?:tramite|con|via)\s+(bonifico|contanti|pos|altro)\s*[.!?]?\s*$",
    re.I,
)
_STORNO_INCASSO = re.compile(
    r"\s*(?:storna\s+(?:(?:un|l['’])\s*)?|prepara\s+(?:lo\s+)?storno\s+dell['’])incasso\s+"
    r"(?:id\s+([a-z0-9_-]{1,100})|di\s+(\d{1,12}(?:[.,]\d{1,2})?)\s*(?:euro|€)?"
    r"\s+del\s+(\d{4}-\d{2}-\d{2}|\d{2}/\d{2}/\d{4}))"
    r"\s+(?:della|per la)\s+(parcella|fattura|proforma)\s+"
    r"(?:(?:numero|n\.?|id)\s+)?([a-z0-9][a-z0-9/_.-]{0,100})"
    r"(?:\s+(?:del|per il) cliente\s+(.+?))?\s*[.!?]?\s*$",
    re.I,
)
_RIF_DOCUMENTO = (
    r"(?P<tipo>parcella|fattura|proforma)\s+(?:(?:numero|n\.?|id)\s+)?(?P<rif>[a-z0-9][a-z0-9/_.-]{0,100})"
    r"(?:\s+(?:del|per il) cliente\s+(?P<cliente>.+?))?"
)
_ESITO_SDI = re.compile(
    r"(?:registra|prepara)\s+(?:l['’])?esito sdi\s+della\s+" + _RIF_DOCUMENTO
    + r"\s+come\s+(?P<esito>consegnata|mancata consegna|scartata|decorrenza termini|inviata)"
    r"(?:\s+identificativo\s+(?P<identificativo>[a-z0-9._-]{1,120}))?"
    r'(?:\s+(?:protocollo|ricevuta)\s+(?:"([^"\r\n]+)"|“([^”\r\n]+)”|«([^»\r\n]+)»))?',
    re.I,
)
_AGGIUNGI_VOCE = re.compile(
    r"aggiungi alla\s+" + _RIF_DOCUMENTO + r"(?P<nuova>\s+(?:(?:la|una)\s+)?voce\s+.+)", re.I,
)
_SOSTITUISCI_VOCE = re.compile(
    r"sostituisci (?:la )?voce (?P<riga>[1-9]\d{0,3}) della\s+" + _RIF_DOCUMENTO
    + r"(?P<nuova>\s+con (?:una )?voce\s+.+)", re.I,
)
_RIMUOVI_VOCE = re.compile(
    r"rimuovi (?:la )?voce (?P<riga>[1-9]\d{0,3}) della\s+" + _RIF_DOCUMENTO, re.I,
)
_MODIFICA_BOZZA = re.compile(
    r"(?:modifica|aggiorna|correggi)\s+(?:la (?:bozza di )?)?" + _RIF_DOCUMENTO
    + r"(?P<modifiche>\s+(?:con\s+)?(?:nota|scadenza)\s+.+)",
    re.I,
)
_CAMPO_BOZZA = re.compile(
    r'\s+(?:(?:con|e)\s+)?(?:nota\s+(?:"([^"\r\n]*)"|“([^”\r\n]*)”|«([^»\r\n]*)»)'
    r'|scadenza\s+(?:al\s+|il\s+)?(\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4}))',
    re.I,
)
_NOTA_CREDITO = re.compile(
    r"(?:prepara(?:mi)?|crea|genera(?:mi)?)\s+(?:una\s+|la\s+)?nota di credito"
    r"\s+(?:per la|della)\s+" + _RIF_DOCUMENTO + r"(?P<voci>\s+(?:con\s+)?voce\s+.+)?", re.I,
)
_PREPARA_LINK = re.compile(
    r"(?:crea|genera(?:mi)?|prepara(?:mi)?|rinnova)\s+(?:(?:un|il)\s+)?link di pagamento"
    r"\s+(?:per la|della)\s+" + _RIF_DOCUMENTO + r"(?:\s+(?:valido\s+)?(?:per|da)\s+(?P<giorni>\d{1,3})\s+giorni)?",
    re.I,
)
_STATO_SDI = re.compile(
    r"(?:mostra(?:mi)?|consulta|apri|leggi|elenca)\s+(?:(?:lo\s+)?stato|(?:le\s+)?ricevute|(?:gli\s+)?esiti)"
    r"\s+sdi\s+della\s+" + _RIF_DOCUMENTO + r"(?:\s+pagina (?P<pagina>[1-9]\d{0,4}))?",
    re.I,
)
_FORMATO_ANTERIORE = re.compile(
    r"(?P<verbo>mostra(?:mi)?|apri|scarica(?:mi)?)\s+(?:il\s+|l['’]\s*)?(?P<formato>pdf|xml)"
    r"\s+della\s+" + _RIF_DOCUMENTO, re.I,
)
_FORMATO_FINALE = re.compile(
    r"(?P<verbo>mostra(?:mi)?|apri|scarica(?:mi)?)\s+(?:la\s+)?" + _RIF_DOCUMENTO
    + r"\s+in\s+(?P<formato>pdf|xml)", re.I,
)
_CAMBIA_STATO = re.compile(
    r"\s*(?P<azione>emetti|annulla|riapri|segna)\s+(?:la\s+)?(?P<tipo>parcella|fattura|proforma)\s+"
    r"(?:(?:numero|n\.?|id)\s+)?(?P<rif>[a-z0-9][a-z0-9/_.-]{0,100})"
    r"(?:\s+(?:del|per il) cliente\s+(?P<cliente>.+?))?"
    r"(?:\s+come\s+(?P<stato>emessa|annullata|scaduta|pagata|bozza))?",
    re.I,
)
_STATI_DOCUMENTO = {
    "emessa": "EMESSA", "annullata": "ANNULLATA", "scaduta": "SCADUTA", "pagata": "PAGATA", "bozza": "BOZZA",
}
_AZIONI_STATO = {"emetti": "EMESSA", "annulla": "ANNULLATA", "riapri": "BOZZA"}
_METODI_INCASSO = {"bonifico": "banca", "contanti": "cassa", "pos": "pos", "altro": "altro"}
_PER_PAGINA = 8


def _azioni_pagine(comando: str, pagina: int, totale: int) -> list[dict]:
    return [
        {"label": label, "prompt": f"{comando} pagina {numero}"}
        for label, numero in (("Pagina precedente", pagina - 1), ("Pagina successiva", pagina + 1))
        if 1 <= numero <= totale
    ]


def parcella_http_payload(question: str) -> dict | None:
    incassi = _INCASSI.fullmatch(question)
    prepara = _PREPARA_INCASSO.fullmatch(question)
    storno = _STORNO_INCASSO.fullmatch(question)
    domanda = question.strip().rstrip(".!?").rstrip()
    aggiungi_voce = _AGGIUNGI_VOCE.fullmatch(domanda)
    sostituisci_voce = _SOSTITUISCI_VOCE.fullmatch(domanda)
    rimuovi_voce = _RIMUOVI_VOCE.fullmatch(domanda)
    modifica_voce = aggiungi_voce or sostituisci_voce or rimuovi_voce
    prepara_link = _PREPARA_LINK.fullmatch(domanda)
    nota_credito = _NOTA_CREDITO.fullmatch(domanda)
    modifica_bozza = _MODIFICA_BOZZA.fullmatch(domanda)
    esito_sdi = _ESITO_SDI.fullmatch(domanda)
    stato_sdi = _STATO_SDI.fullmatch(domanda)
    cambia_stato = _CAMBIA_STATO.fullmatch(domanda)
    scarica_documento = _FORMATO_ANTERIORE.fullmatch(domanda) or _FORMATO_FINALE.fullmatch(domanda)
    match = storno or prepara or incassi or cambia_stato or scarica_documento or prepara_link or nota_credito or modifica_bozza or modifica_voce or esito_sdi or stato_sdi or _RICHIESTA.fullmatch(question)
    if not match:
        return None

    from flask import g
    from pct.fatturazione import ParcellaConcurrentUpdate
    from pct.formatting import format_euro_it
    from pct.parcella_incassi_views import balances_for_invoices
    from pct.template_atti_lex_service import clienti_per_riferimento, normalize_text
    from web.helpers import get_clienti, get_fascicoli, get_fatturazione
    from web.services.clienti_visibilita import cliente_visibile, loader_clienti_visibili
    from web.services.react_fatturazione_archive_actions import fatturazione_detail_item
    from web.services.react_fatturazione_bridge import _is_proforma

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="stato_parcella" if cambia_stato else "incassi_parcella" if incassi or prepara or storno else "parcella_registrata")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Parcelle e Fatture IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fatturazione.leggi"):
        return risposta("Il profilo attivo non consente di consultare parcelle e fatture.")
    if (prepara or storno) and not utente.ha_permesso("fatturazione.scrivi"):
        return risposta("Il profilo attivo non consente di predisporre modifiche agli incassi.")
    if cambia_stato and not utente.ha_permesso("fatturazione.scrivi"):
        return risposta("Il profilo attivo non consente di aggiornare lo stato del documento.")
    if prepara_link:
        if not utente.ha_permesso("fatturazione.scrivi"):
            return risposta("Il profilo attivo non consente di creare i link di pagamento.")
        tipo, riferimento, nome_cliente = prepara_link["tipo"], prepara_link["rif"], prepara_link["cliente"]
        pagina_raw = None
    elif modifica_bozza or modifica_voce or nota_credito:
        richiesta_bozza = modifica_bozza or modifica_voce or nota_credito
        if not utente.ha_permesso("fatturazione.scrivi"):
            return risposta("Il profilo attivo non consente di modificare le bozze.")
        tipo, riferimento, nome_cliente = richiesta_bozza["tipo"], richiesta_bozza["rif"], richiesta_bozza["cliente"]
        pagina_raw = None
    elif esito_sdi:
        if not utente.ha_permesso("fatturazione.scrivi"):
            return risposta("Il profilo attivo non consente di registrare esiti SdI.")
        tipo, riferimento, nome_cliente = esito_sdi["tipo"], esito_sdi["rif"], esito_sdi["cliente"]
        pagina_raw = None
    elif stato_sdi:
        tipo, riferimento, nome_cliente = stato_sdi["tipo"], stato_sdi["rif"], stato_sdi["cliente"]
        pagina_raw = stato_sdi["pagina"]
    elif scarica_documento:
        tipo, riferimento, nome_cliente = scarica_documento["tipo"], scarica_documento["rif"], scarica_documento["cliente"]
        pagina_raw = None
    elif cambia_stato:
        azione = cambia_stato["azione"].casefold()
        indicato = _STATI_DOCUMENTO.get((cambia_stato["stato"] or "").casefold())
        nuovo_stato = _AZIONI_STATO.get(azione, indicato)
        if not nuovo_stato or (indicato and nuovo_stato != indicato):
            return risposta("Indica lo stato desiderato. Per esempio «Segna la fattura 2026/001 come scaduta».")
        tipo, riferimento, nome_cliente = cambia_stato["tipo"], cambia_stato["rif"], cambia_stato["cliente"]
        pagina_raw = None
    elif storno:
        movimento_id, importo_originale, data_originale, tipo, riferimento, nome_cliente = storno.groups()
        pagina_raw = None
    elif prepara:
        importo, tipo, riferimento, nome_cliente, data_raw, metodo = prepara.groups()
        pagina_raw = None
    else:
        tipo, riferimento, nome_cliente, pagina_raw = match.groups()
    tipo = tipo.lower()
    chiave = riferimento.casefold().rstrip(".")
    if chiave in {"del", "per"}:
        return None
    pagina = int(pagina_raw or 1)
    clienti = loader_clienti_visibili(get_clienti)()
    id_cliente = ""
    if nome_cliente:
        candidati = clienti_per_riferimento(list(clienti.tutti(stato=None)), normalize_text(nome_cliente.strip(' “„”«»"')))
        if not candidati:
            return risposta("Non ho trovato una scheda cliente visibile con questo riferimento.")
        if len(candidati) > 1:
            return risposta("Più schede cliente visibili corrispondono. Indica il codice fiscale o l’ID della scheda.")
        id_cliente = candidati[0].id
    gestore = get_fatturazione()
    diretto = gestore.get(riferimento)
    disponibili = [diretto] if diretto else gestore.per_cliente(id_cliente) if id_cliente else gestore.tutte()
    risultati = []
    for voce in disponibili:
        if chiave not in {str(v or "").casefold() for v in (voce.id, voce.numero, voce.numero_visibile)}:
            continue
        if id_cliente and id_cliente != voce.id_cliente:
            continue
        if tipo != "parcella" and (tipo == "proforma") != _is_proforma(voce):
            continue
        if voce.id_cliente and not cliente_visibile(voce.id_cliente):
            continue
        fascicolo = None
        if voce.id_fascicolo:
            if not utente.ha_permesso("fascicoli.leggi"):
                continue
            fascicolo = get_fascicoli().get(voce.id_fascicolo)
            if not fascicolo or (fascicolo.id_cliente and fascicolo.id_cliente != voce.id_cliente):
                continue
        risultati.append((voce, fascicolo))
    if not risultati:
        return risposta(f"Non ho trovato una {tipo} visibile con questo numero o ID.")
    scheda = "&tab=incassi" if incassi or prepara or storno else ""
    fonte = {"type": "actions", "title": "Fonte", "items": [{
        "label": f"Apri {voce.numero_visibile or voce.numero or voce.id}",
        "href": f"/fatturazione?id_documento={quote(str(voce.id), safe='')}{scheda}",
    } for voce, _ in risultati[:8]]}
    if len(risultati) > 1:
        return risposta("Più documenti corrispondono. Indica il cliente o l’ID del documento.", [fonte])
    voce, fascicolo = risultati[0]
    if prepara_link:
        from pct.fatturazione import parcella_revision
        from web.helpers import get_pagamenti
        from web.services.payment_confirmations_runtime import payment_link_amount
        from web.services.react_fatturazione_scheda_azioni import STATI_SENZA_LINK

        giorni = int(prepara_link["giorni"] or 30)
        if not 1 <= giorni <= 90:
            return risposta("Indica una validità da 1 a 90 giorni.")
        if voce.stato.value in STATI_SENZA_LINK:
            return risposta("La fattura risulta pagata o annullata. Verifica lo stato nella scheda.", [fonte])
        try:
            residuo = payment_link_amount(get_pagamenti(), voce)
        except ValueError as exc:
            return risposta(str(exc), [fonte])
        if residuo <= 0:
            return risposta("Non risulta un importo residuo da pagare.", [fonte])
        centesimi = int(Decimal(str(residuo)) * 100)
        params = urlencode({"id": voce.id, "giorni": giorni, "revisione": parcella_revision(voce), "centesimi": centesimi})
        href = "/fatturazione?" + urlencode({"id_documento": voce.id}) + "#link-pagamento?" + params
        return risposta("Verifica il residuo e genera il link nel pannello Pagamento online.", [
            {"type": "client_card", "title": f"Link di pagamento · {voce.numero_visibile or voce.numero}", "fields": [
                {"label": "Residuo da pagare", "value": format_euro_it(residuo)},
                {"label": "Validità", "value": f"{giorni} giorni"},
            ]},
            {"type": "actions", "title": "Pagamento online", "items": [
                {"label": "Apri il pannello del link", "href": href},
            ]},
        ])

    if nota_credito:
        import json
        from pct.fatturazione import parcella_revision
        from web.services.react_fatturazione_bridge import fattura_collegabile
        from .http_nuova_parcella import VOCE_PARCELLA, dati_voce_parcella

        if not fattura_collegabile(voce):
            return risposta("Seleziona una fattura originaria emessa per predisporre la nota di credito.", [fonte])
        righe = []
        coda = nota_credito["voci"] or ""
        while coda:
            match_voce = VOCE_PARCELLA.match(coda)
            riga = dati_voce_parcella(match_voce) if match_voce else None
            if riga is None or len(righe) == 5:
                return risposta("Indica fino a cinque voci con descrizione tra virgolette e importo unitario positivo.")
            righe.append(riga)
            coda = coda[match_voce.end():]
        params = urlencode({
            "documento_operativo": "NOTA_CREDITO", "id_fattura_collegata": voce.id,
            "revisione_fattura_collegata": parcella_revision(voce),
        })
        href = "/fatturazione/nuova?" + params
        if righe:
            href += "#voci-lex?" + urlencode({"voci": json.dumps(righe, ensure_ascii=False, separators=(",", ":"))})
        return risposta("Ho preparato il modulo con la fattura originaria. Verifica le voci della nota di credito prima di salvarla.", [{
            "type": "actions", "title": f"Fattura originaria {voce.numero_visibile or voce.numero}",
            "items": [{"label": "Apri la nota di credito", "href": href}],
        }, fonte])

    if modifica_voce:
        import json
        from pct.fatturazione import parcella_revision
        from .http_nuova_parcella import VOCE_PARCELLA, dati_voce_parcella

        if voce.stato.value != "BOZZA" or voce.sdi_data_invio:
            return risposta("La modifica è disponibile per una bozza non ancora inviata a SdI.", [fonte])
        campi = {}
        if aggiungi_voce:
            campi["azione"] = "aggiungi"
        else:
            numero_riga = int(modifica_voce["riga"])
            if numero_riga > len(voce.voci):
                return risposta(f"La bozza contiene {len(voce.voci)} voci. Indica una posizione presente nel dettaglio.", [fonte])
            if rimuovi_voce and len(voce.voci) == 1:
                return risposta("La bozza deve conservare almeno una voce.", [fonte])
            campi.update(azione="rimuovi" if rimuovi_voce else "sostituisci", posizione=numero_riga)
        if not rimuovi_voce:
            descrizione = re.sub(r"^\s+(?:(?:con|la|una)\s+)*voce\s+", " voce ", modifica_voce["nuova"], flags=re.I)
            candidata = VOCE_PARCELLA.fullmatch(descrizione)
            riga = dati_voce_parcella(candidata, consenti_zero=True) if candidata else None
            if riga is None:
                return risposta("Indica la descrizione tra virgolette, l’importo unitario e una quantità positiva. Per esempio «voce “Visura” da 15 euro».")
            campi["voce"] = json.dumps(riga, ensure_ascii=False, separators=(",", ":"))
        params = urlencode({"id": voce.id, "revisione": parcella_revision(voce), **campi})
        scheda = "/fatturazione?" + urlencode({"id_documento": voce.id})
        return risposta("Verifica la voce proposta nella bozza e premi Salva nel dettaglio del documento.", [{
            "type": "actions", "title": f"Modifica voci · {voce.numero_visibile or voce.numero}", "items": [{
                "label": "Apri la modifica delle voci", "href": scheda + "#modifica-bozza?" + params,
            }],
        }])

    if modifica_bozza:
        from datetime import date, datetime
        from pct.fatturazione import parcella_revision

        if voce.stato.value != "BOZZA" or voce.sdi_data_invio:
            return risposta("La modifica è disponibile per una bozza non ancora inviata a SdI.", [fonte])
        campi = {}
        coda = modifica_bozza["modifiche"]
        while coda:
            campo = _CAMPO_BOZZA.match(coda)
            if not campo:
                return risposta("Indica la nota tra virgolette oppure una scadenza come 31/01/2027.")
            chiave = "scadenza" if campo[4] else "nota"
            if chiave in campi:
                return risposta("Indica una sola nota e una sola scadenza.")
            if chiave == "scadenza":
                try:
                    giorno = datetime.strptime(campo[4], "%d/%m/%Y").date() if "/" in campo[4] else date.fromisoformat(campo[4])
                except ValueError:
                    return risposta("La data di scadenza non è valida.")
                if giorno.isoformat() < voce.data_emissione[:10]:
                    return risposta("La scadenza non può precedere la data del documento.")
                campi[chiave] = giorno.isoformat()
            else:
                nota = next(valore.strip() for valore in campo.groups()[:3] if valore is not None)
                if len(nota) > 2000:
                    return risposta("La nota può contenere al massimo 2000 caratteri.")
                campi[chiave] = nota
            coda = coda[campo.end():]
        parametri = urlencode({"id": voce.id, "revisione": parcella_revision(voce), **campi})
        scheda = "/fatturazione?" + urlencode({"id_documento": voce.id})
        return risposta("Verifica le modifiche nella bozza e premi Salva nel dettaglio del documento.", [{
            "type": "actions", "title": f"Modifica · {voce.numero_visibile or voce.numero}", "items": [{
                "label": "Apri la modifica della bozza", "href": scheda + "#modifica-bozza?" + parametri,
            }],
        }])

    if esito_sdi:
        from pct.fatturazione import parcella_revision

        if _is_proforma(voce):
            return risposta("Lo stato SdI sarà disponibile dopo la conferma della proforma.", [fonte])
        esito = esito_sdi["esito"].upper().replace(" ", "_")
        identificativo = esito_sdi["identificativo"] or voce.sdi_identificativo or ""
        if voce.sdi_identificativo and identificativo != voce.sdi_identificativo:
            return risposta("L’identificativo SdI indicato non coincide con quello della fattura.", [fonte])
        protocollo = next((valore.strip() for valore in esito_sdi.groups()[-3:] if valore), "")
        if len(protocollo) > 240:
            return risposta("Indica un protocollo di massimo 240 caratteri.")
        frag = urlencode({
            "id": voce.id, "revisione": parcella_revision(voce), "esito": esito,
            "identificativo": identificativo, "protocollo": protocollo,
        })
        scheda_esito = "/fatturazione?" + urlencode({"id_documento": voce.id, "tab": "xml"})
        return risposta("Verifica l’esito manuale nella scheda della fattura, poi premi Registra esito.", [{
            "type": "actions", "title": f"Esito SdI · {voce.numero_visibile or voce.numero}",
            "items": [{"label": "Apri la registrazione dell’esito", "href": scheda_esito + "#esito-sdi?" + frag}],
        }])

    if stato_sdi:
        from .sdi_fatturazione import riscontro_sdi

        if _is_proforma(voce):
            return risposta("Lo stato SdI sarà disponibile dopo la conferma della proforma.", [fonte])
        testo, blocchi = riscontro_sdi(voce, pagina, fonti_pec=utente.ha_permesso("messaggi.leggi"))
        return risposta(testo, blocchi)

    if scarica_documento:
        formato = scarica_documento["formato"].upper()
        numero = voce.numero_visibile or voce.numero or voce.id
        if formato == "XML" and _is_proforma(voce):
            return risposta("Per la proforma è disponibile il PDF. L’XML FatturaPA è disponibile dopo la conferma della proforma.", [fonte])
        base = f"/fatturazione/{quote(str(voce.id), safe='')}"
        blocchi = []
        if formato == "PDF" and not scarica_documento["verbo"].casefold().startswith("scarica"):
            blocchi.append({"type": "fatturazione_pdf", "title": f"PDF {tipo} {numero}", "href": base + "/pdf?viewer=mobile"})
        download = base + ("/pdf?download=1" if formato == "PDF" else "/xml")
        blocchi.extend([{"type": "actions", "title": f"{tipo.capitalize()} {numero}", "items": [{
            "label": f"Scarica {formato}", "href": download,
        }]}, fonte])
        return risposta(f"{formato} del documento {numero}.", blocchi)

    if cambia_stato:
        from pct.fatturazione import parcella_revision
        from web.services.react_fatturazione_bridge import _status_label

        attuale = voce.stato.value
        numero = voce.numero_visibile or voce.numero or voce.id
        if nuovo_stato == attuale:
            return risposta(f"Il documento {numero} è già nello stato {_status_label(attuale).lower()}.", [fonte])
        if nuovo_stato == "PAGATA":
            return risposta("Apri la scheda Incassi per registrare il pagamento. Lo stato segue il saldo registrato.", [{
                "type": "actions", "title": f"Incassi · {numero}", "items": [{
                    "label": "Apri gli incassi", "href": "/fatturazione?" + urlencode({"id_documento": voce.id, "tab": "incassi"}),
                }],
            }])
        query = urlencode({"id_documento": voce.id, "lex_stato": nuovo_stato, "revisione": parcella_revision(voce)})
        return risposta("Verifica lo stato proposto e conferma l’aggiornamento nell’archivio fatturazione.", [
            {"type": "client_card", "title": f"Documento {numero}", "fields": [
                {"label": "Stato attuale", "value": _status_label(attuale)},
                {"label": "Stato proposto", "value": _status_label(nuovo_stato)},
            ]},
            {"type": "actions", "title": "Parcelle e Fatture", "items": [{
                "label": "Apri la conferma dello stato", "href": "/fatturazione?" + query,
            }]},
        ])
    if incassi or prepara or storno:
        from flask import current_app
        from pct.fatturazione import parcella_revision
        from pct.formatting import format_date_it
        from web.services.invoice_receipts_runtime import RECEIPT_METHOD_LABELS, current_invoice_receipts

        try:
            saldo = current_invoice_receipts(readonly=True).summary(voce.id)
            if saldo["revision"] != parcella_revision(voce):
                return risposta("Il documento è cambiato durante la consultazione. Riapri la scheda Incassi.", [fonte])
        except KeyError:
            return risposta("Il documento non è disponibile nell’archivio degli incassi.", [fonte])
        except Exception:
            current_app.logger.exception("Lettura dei movimenti della parcella tramite Lex non riuscita")
            return risposta("Gli incassi del documento non sono disponibili in questa richiesta.", [fonte])

        if storno:
            from web.services.fascicolo_bonifico_ricevuto import _data_iso

            if saldo["status"] == "REVIEW":
                return risposta("Il saldo del documento è da riscontrare. Verifica la scheda Incassi.", [fonte])
            registrati = [riga for riga in saldo["receipts"] if riga["direction"] == 1]
            if movimento_id:
                candidati = [riga for riga in registrati if riga["movement_id"].casefold() == movimento_id.casefold()]
            else:
                giorno_originale, errore = _data_iso(data_originale)
                if errore:
                    return risposta("Indica la data effettiva dell’incasso da stornare.", [fonte])
                centesimi_originali = int(Decimal(importo_originale.replace(",", ".")) * 100)
                candidati = [riga for riga in registrati
                             if riga["paid_on"] == giorno_originale and riga["amount_cents"] == centesimi_originali]
            if not candidati:
                return risposta("Non ho trovato un incasso registrato con questo riferimento.", [fonte])
            if len(candidati) > 1:
                return risposta("Più incassi corrispondono. Consulta i movimenti e indica l’ID dell’incasso.", [fonte])
            movimento = candidati[0]
            if movimento.get("reversed"):
                return risposta("L’incasso selezionato risulta già stornato.", [fonte])
            if movimento.get("provider_confirmed"):
                return risposta("L’incasso è confermato dal gestore. Per il rimborso serve il relativo riscontro.", [fonte])
            query = urlencode({
                "id_documento": voce.id, "tab": "incassi",
                "lex_storno": movimento["movement_id"], "lex_revisione_incasso": saldo["revision"],
            })
            return risposta("Verifica l’incasso selezionato, indica il motivo e conferma lo storno nella scheda Incassi.", [
                {"type": "client_card", "title": f"Storno proposto · {voce.numero_visibile or voce.numero}", "fields": [
                    {"label": "Importo originale", "value": format_euro_it(movimento["amount_cents"] / 100)},
                    {"label": "Data dell’incasso", "value": format_date_it(movimento["paid_on"])},
                    {"label": "ID movimento", "value": movimento["movement_id"]},
                ]},
                {"type": "actions", "title": "Incassi", "items": [
                    {"label": "Verifica lo storno nel pannello", "href": "/fatturazione?" + query},
                ]},
            ])

        if prepara:
            from web.services.fascicolo_bonifico_ricevuto import _data_iso

            giorno, errore = _data_iso(data_raw)
            if errore:
                return risposta("Indica una data effettiva valida, uguale o precedente a oggi.", [fonte])
            centesimi = int(Decimal(importo.replace(",", ".")) * 100)
            if centesimi <= 0:
                return risposta("Indica un importo positivo per l’incasso.", [fonte])
            residuo = saldo.get("residual_cents")
            if saldo["status"] not in {"DRAFT", "OPEN", "PARTIAL"} or residuo is None or centesimi > residuo:
                return risposta("L’importo non è registrabile sul saldo riscontrato. Verifica la scheda Incassi.", [fonte])
            canale = _METODI_INCASSO[metodo.casefold()]
            query = urlencode({
                "id_documento": voce.id, "tab": "incassi", "lex_incasso": centesimi,
                "lex_data_incasso": giorno, "lex_metodo_incasso": canale, "lex_revisione_incasso": saldo["revision"],
            })
            return risposta("Verifica l’incasso proposto e confermalo dalla scheda Incassi.", [
                {"type": "client_card", "title": f"Incasso proposto · {voce.numero_visibile or voce.numero}", "fields": [
                    {"label": "Importo", "value": format_euro_it(centesimi / 100)},
                    {"label": "Data effettiva", "value": format_date_it(giorno)},
                    {"label": "Metodo", "value": RECEIPT_METHOD_LABELS[canale]},
                    {"label": "Residuo registrato", "value": format_euro_it(residuo / 100)},
                ]},
                {"type": "actions", "title": "Incassi", "items": [
                    {"label": "Verifica l’incasso nel pannello", "href": "/fatturazione?" + query},
                ]},
            ])

        numero = voce.numero_visibile or voce.numero or voce.id
        campi = []
        for chiave_saldo, label in (("due_cents", "Netto documento"), ("paid_cents", "Incassi netti"), ("residual_cents", "Residuo")):
            valore = saldo.get(chiave_saldo)
            campi.append({"label": label, "value": format_euro_it(valore / 100) if valore is not None else "Da riscontrare"})
        if motivo := saldo.get("reason"):
            campi.append({"label": "Riscontro", "value": motivo})
        campi.insert(0, {"label": "ID documento", "value": voce.id})
        blocchi = [{"type": "client_card", "title": f"Incassi · {numero}", "fields": campi}]
        movimenti = saldo["receipts"]
        if not movimenti:
            testo = ("Non risultano movimenti verificati per questo documento." if saldo["status"] == "REVIEW"
                     else "Non risultano incassi registrati per questo documento.")
            return risposta(testo, [*blocchi, fonte])
        pagine = (len(movimenti) + _PER_PAGINA - 1) // _PER_PAGINA
        if pagina > pagine:
            return risposta(f"I movimenti registrati sono disponibili in {pagine} pagine.", [*blocchi, fonte])
        offset = (pagina - 1) * _PER_PAGINA
        for movimento in movimenti[offset:offset + _PER_PAGINA]:
            tipo_movimento = "Storno" if movimento["direction"] < 0 else (
                "Incasso stornato" if movimento.get("reversed") else "Incasso"
            )
            campi = [
                {"label": "Data", "value": format_date_it(movimento["paid_on"])},
                {"label": "Metodo", "value": RECEIPT_METHOD_LABELS.get(movimento["method"], movimento["method"])},
                {"label": "ID movimento", "value": movimento["movement_id"]},
            ]
            if nota := movimento.get("note"):
                campi.append({"label": "Nota", "value": nota})
            if movimento.get("provider_confirmed"):
                campi.append({"label": "Riscontro", "value": "Confermato dal gestore del pagamento"})
            blocchi.append({
                "type": "client_card", "title": f"{tipo_movimento} · {format_euro_it(movimento['amount_cents'] / 100)}",
                "fields": campi,
            })
        testo = f"Movimenti registrati {len(movimenti)}. Pagina {pagina} di {pagine}."
        fonte["items"].extend(_azioni_pagine(f"Mostra gli incassi della {tipo} ID {voce.id}", pagina, pagine))
        return risposta(testo, [*blocchi, fonte])

    dati = fatturazione_detail_item(
        voce, {voce.id_cliente: clienti.get(voce.id_cliente)} if voce.id_cliente else {},
        {voce.id_fascicolo: fascicolo} if fascicolo else {},
    )
    righe = dati["voci"]
    totale = max(1, (len(righe) + _PER_PAGINA - 1) // _PER_PAGINA)
    if pagina > totale:
        return risposta(f"Il documento è disponibile in {totale} pagine.", [fonte])
    campi = [{"label": label, "value": dati[key]} for key, label in (
        ("id", "ID documento"), ("customerName", "Cliente"), ("caseTitle", "Fascicolo"), ("stateLabel", "Stato"),
        ("issuedAt", "Emissione"), ("dueAt", "Scadenza"), ("paidAt", "Data pagamento"),
        ("amountDisplay", "Totale documento"), ("note", "Note"),
    ) if dati[key]]
    try:
        saldo = balances_for_invoices(getattr(gestore, "_studio_db", None), {voce.id: voce}).get(voce.id)
    except (ValueError, KeyError, ParcellaConcurrentUpdate):
        saldo = {"paid_cents": None, "residual_cents": None}
    if saldo:
        for chiave_saldo, label in (("paid_cents", "Incassi registrati"), ("residual_cents", "Residuo")):
            valore = saldo[chiave_saldo]
            campi.append({"label": label, "value": format_euro_it(valore / 100) if valore is not None else "Da riscontrare"})
    else:
        campi.append({"label": "Residuo", "value": "Saldo contabile non presente per questo documento"})
    blocchi = [{"type": "client_card", "title": f"{dati['documentKindLabel']} {dati['number']}", "fields": campi}]
    primo = (pagina - 1) * _PER_PAGINA
    blocchi.extend({
        "type": "client_card", "title": riga["descrizione"] or "Voce", "subtitle": riga["tipo"],
        "fields": [{"label": "Posizione", "value": str(posizione)}, *[
            {"label": label, "value": riga[key]} for key, label in (
                ("quantita", "Quantità"), ("prezzoDisplay", "Prezzo unitario"), ("importoDisplay", "Importo"),
            ) if riga[key]
        ]],
    } for posizione, riga in enumerate(righe[primo:primo + _PER_PAGINA], start=primo + 1))
    testo = f"Dettaglio del documento {dati['number']}. Pagina {pagina} di {totale}."
    fonte["items"].extend(_azioni_pagine(f"Mostra la {tipo} ID {voce.id}", pagina, totale))
    return risposta(testo, [*blocchi, fonte])
