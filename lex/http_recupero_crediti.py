"""Consultazione dell'archivio Recupero crediti in serie."""
from __future__ import annotations

import json
import re
import secrets
import time
from datetime import date
from urllib.parse import quote

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicolo_accessibile
from .formatting.ui_payloads import direct_answer_payload

_LISTA = re.compile(
    r"(?:mostra(?:mi)?|elenca|riepiloga) (?:il )?recupero crediti in serie"
    r"(?: lotto (?P<lotto>.+?))?(?: stato (?P<stato>.+?))?(?: pagina (?P<pagina>[1-9]\d{0,4}))?", re.I,
)
_PAGINA = re.compile(r" pagina [1-9]\d{0,4}$", re.I)
_DETTAGLIO = re.compile(r"(?:mostra(?:mi)?|leggi) (?:la )?posizione (?:del|di) recupero crediti id ([a-z0-9_-]+)", re.I)
_CONTEGGIO = re.compile(
    r"calcola il conteggio della posizione (?:del|di) recupero crediti id ([a-z0-9_-]+)"
    r"(?: al (\d{4}-\d{2}-\d{2}))?", re.I,
)
_APRI = re.compile(r"apri (?:il fascicolo|i fascicoli) (?:della posizione|delle posizioni) di recupero crediti id (.+)", re.I)
_AVANZA = re.compile(
    r"avanza (?:la posizione|le posizioni) di recupero crediti id (.+?) a stato ([a-z_]+)"
    r" il (\d{4}-\d{2}-\d{2})(?:; nota (.+))?", re.I,
)
_BOZZE = re.compile(
    r"prepara (?:le )?bozze di (diffida|ricorso|precetto) per (?:la posizione|le posizioni) di recupero crediti id (.+)",
    re.I,
)
_CONFERMA = re.compile(
    r"conferma (?P<azione>apertura fascicoli|avanzamento posizioni|generazione bozze|fascicoli)"
    r" recupero crediti (?P<nonce>[a-f0-9]{24})", re.I,
)
_AMBITO = "fascicoli_recupero_crediti"
_PER_PAGINA = 8


def recupero_crediti_http_payload(question: str) -> dict | None:
    domanda = question.strip().rstrip(".!?")
    lista = _LISTA.fullmatch(domanda)
    dettaglio = _DETTAGLIO.fullmatch(domanda)
    conteggio = _CONTEGGIO.fullmatch(domanda)
    apri = _APRI.fullmatch(domanda)
    avanzamento = _AVANZA.fullmatch(domanda)
    bozze = _BOZZE.fullmatch(domanda)
    conferma = _CONFERMA.fullmatch(domanda)
    if not (lista or dettaglio or conteggio or apri or avanzamento or bozze or conferma):
        return None

    from flask import current_app, g, session, url_for
    from pct.formatting import format_euro_it
    from pct.recupero_crediti.archivio import ArchivioRecupero
    from pct.recupero_crediti.modello import STATI
    from pct.template_atti_lex_service import normalize_text
    from web.services.clienti_visibilita import cliente_visibile
    from web.services.recupero_crediti_runtime import riepilogo

    def risposta(testo, blocchi=()):
        payload = direct_answer_payload(question, testo, query_type="recupero_crediti")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Recupero crediti in serie IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fascicoli.leggi"):
        return risposta("Il profilo attivo non consente di consultare il recupero crediti in serie.")
    config = current_app.extensions["core_runtime"]["get_config_studio"]()
    archivio = ArchivioRecupero.accanto_a(config.percorso)
    visibili = [
        posizione for posizione in archivio.tutte()
        if (not posizione.creditore_id or cliente_visibile(posizione.creditore_id))
        and (not posizione.fascicolo_id or fascicolo_accessibile(posizione.fascicolo_id))
    ]
    fonte = {"type": "actions", "title": "Recupero crediti in serie", "items": [
        {"label": "Apri Recupero crediti in serie", "href": "/recupero-crediti"},
    ]}
    if apri or avanzamento or bozze or conferma:
        from pct.ora_italiana import oggi_roma
        from pct.recupero_crediti.stati import ammesso, termini_da_evento
        from web.helpers import get_clienti, get_fascicoli, get_scadenziario
        from web.services.recupero_crediti_runtime import (
            MODELLI_ATTO, STATI_PER_ATTO, apri_fascicoli, avanza, conteggio_posizione,
            crea_scadenza_recupero, nuovo_fascicolo_recupero, prepara_bozze_recupero,
        )

        if not utente.ha_permesso("fascicoli.scrivi"):
            return risposta("Il profilo attivo non consente di aprire fascicoli di recupero crediti.")
        studio = session.get("tenant_slug")
        if conferma:
            percorso = percorso_conferma(_AMBITO, conferma["nonce"].casefold())
            try:
                proposta = json.loads(percorso.read_text(encoding="utf-8"))
                if (proposta["utente"] != str(utente.id) or proposta["studio"] != studio
                        or time.time() - proposta["creato"] > TTL):
                    return risposta("La conferma non è più valida. Riapri la selezione.")
            except FileNotFoundError:
                return risposta("La conferma non è più valida. Riapri la selezione.")
            if conferma["azione"].casefold() != proposta.get("azione", "fascicoli"):
                return risposta("La conferma non corrisponde all’azione proposta.")
            ids = proposta["ids"]
            evento = proposta.get("evento")
            tipo_atto = proposta.get("tipo_atto")
        else:
            riferimenti = bozze[2] if bozze else (apri or avanzamento)[1]
            ids = [fid.strip().casefold() for fid in riferimenti.split(",")]
            tipo_atto = bozze[1].casefold() if bozze else None
            evento = list(avanzamento.groups()[1:]) if avanzamento else None
            if not 1 <= len(ids) <= 500 or len(set(ids)) != len(ids) or any(
                not re.fullmatch(r"[a-z0-9_-]{1,128}", fid) for fid in ids
            ):
                return risposta("Indica gli ID distinti delle posizioni, separati da virgola.")
        visibili_per_id = {posizione.id.casefold(): posizione for posizione in visibili}
        selezionate = [visibili_per_id.get(fid) for fid in ids]
        if any(posizione is None for posizione in selezionate):
            return risposta("Una o più posizioni non sono disponibili.")
        if evento:
            stato, giorno, nota = evento
            stato = stato.casefold()
            try:
                data_evento = date.fromisoformat(giorno)
            except ValueError:
                return risposta("Indica una data valida per l’evento.")
            if data_evento > oggi_roma():
                return risposta("La data dell’evento non può essere futura.")
            if stato not in STATI or not all(ammesso(posizione.stato, stato) for posizione in selezionate):
                return risposta("Il passaggio di stato non è ammesso per tutte le posizioni selezionate.")
            genera_scadenze = any(posizione.fascicolo_id for posizione in selezionate) and termini_da_evento(stato, data_evento)
            if genera_scadenze and not utente.ha_permesso("scadenziario.scrivi"):
                return risposta("Il profilo attivo non consente di registrare le scadenze dell’evento.")
        if tipo_atto and not all(posizione.fascicolo_id and posizione.stato in STATI_PER_ATTO[tipo_atto]
                                 for posizione in selezionate):
            return risposta("Ogni posizione deve avere un fascicolo e uno stato compatibile con la bozza richiesta.")
        aperte = [posizione for posizione in selezionate if not posizione.fascicolo_id]
        if not evento and not tipo_atto and not aperte:
            return risposta("Le posizioni selezionate hanno già un fascicolo.", [fonte])
        snapshot = [posizione.to_dict() for posizione in selezionate]
        if conferma:
            with archivio.operazione():
                attuali = [archivio.get(posizione.id) for posizione in selezionate]
                if any(posizione is None for posizione in attuali) or [
                    posizione.to_dict() for posizione in attuali
                ] != proposta["posizioni"]:
                    return risposta("La selezione è cambiata. Riapri la proposta.")
                try:
                    percorso.unlink()
                except FileNotFoundError:
                    return risposta("La conferma non è più valida. Riapri la selezione.")
                if evento:
                    esito = avanza(archivio, [posizione.id for posizione in selezionate], stato, data_evento,
                                   nota=(nota or "")[:300], utente=utente.username,
                                   crea_scadenza=lambda posizione, termine: crea_scadenza_recupero(
                                       get_scadenziario(), posizione, termine, data_evento, str(utente.id),
                                   ))
                    audit = (current_app.extensions.get("core_runtime") or {}).get("audit")
                    if audit:
                        audit("recupero_crediti.avanzamento", "recupero_crediti", stato, dettagli=f"aggiornate={esito['aggiornate']}")
                    return risposta(f"Posizioni aggiornate: {esito['aggiornate']}. Scadenze registrate: {esito['scadenze']}.", [fonte])
                if tipo_atto:
                    oggi = oggi_roma()
                    tabelle = current_app.config.get("NORMATIVE_TABLES_DB", "./intelligence/tabelle_normative.json")
                    try:
                        esito = prepara_bozze_recupero(
                            archivio, [posizione.id for posizione in selezionate], tipo_atto, oggi=oggi,
                            conta=lambda posizione: conteggio_posizione(posizione, oggi, tabelle),
                            get_fascicoli=get_fascicoli, get_clienti=get_clienti, utente=utente,
                        )
                    except ValueError as exc:
                        return risposta(str(exc), [fonte])
                    audit = (current_app.extensions.get("core_runtime") or {}).get("audit")
                    if audit:
                        audit("recupero_crediti.atti", "recupero_crediti", tipo_atto, dettagli=f"create={esito['create']}")
                    messaggio = f"Bozze create nei fascicoli: {esito['create']}."
                    fonte["items"].extend({
                        "label": f"Apri la bozza · {bozza['debitore']}",
                        "href": url_for("editor_documento", id_fasc=bozza["fascicolo_id"], id_doc=bozza["documento_id"]),
                    } for bozza in esito["bozze"])
                    if esito["saltate"]:
                        messaggio += " " + " · ".join(esito["saltate"])
                    return risposta(messaggio, [fonte])
                gestore = get_fascicoli()
                totale = apri_fascicoli(archivio, [posizione.id for posizione in aperte],
                                        nuovo_fascicolo=lambda posizione: nuovo_fascicolo_recupero(gestore, posizione))
                audit = (current_app.extensions.get("core_runtime") or {}).get("audit")
                if audit:
                    audit("recupero_crediti.fascicoli", "recupero_crediti", "lotto", dettagli=f"aperti={totale}")
                return risposta(f"Fascicoli aperti: {totale}.", [fonte])

        nonce = secrets.token_hex(12)
        azione = "generazione bozze" if tipo_atto else "avanzamento posizioni" if evento else "apertura fascicoli"
        crea_conferma(_AMBITO, nonce, {
            "ids": ids, "posizioni": snapshot, "studio": studio, "utente": str(utente.id),
            "creato": time.time(), "evento": evento, "tipo_atto": tipo_atto, "azione": azione,
        })
        fonte["items"].append({"label": f"Conferma {azione}", "kind": "mutation", "requires_confirmation": True,
                                "prompt": f"Conferma {azione} recupero crediti {nonce}"})
        if evento:
            dettagli = [{"label": "Stato proposto", "value": STATI[stato]}, {"label": "Data evento", "value": giorno}]
            if nota:
                dettagli.append({"label": "Nota", "value": nota[:300]})
            if genera_scadenze:
                dettagli.extend({"label": termine["titolo"], "value": termine["data"]} for termine in genera_scadenze)
            return risposta(f"Controlla l’evento prima di aggiornare {len(selezionate)} posizioni.", [
                {"type": "client_card", "title": ", ".join(posizione.debitore for posizione in selezionate[:20]),
                 "fields": dettagli}, fonte,
            ])
        if tipo_atto:
            schede = [{"type": "client_card", "title": posizione.debitore, "fields": [
                {"label": "Modello", "value": MODELLI_ATTO[tipo_atto][1]},
                {"label": "ID posizione", "value": posizione.id},
            ]} for posizione in selezionate[:20]]
            return risposta(f"Controlla le posizioni prima di generare {len(selezionate)} bozze.", [*schede, fonte])
        riepilogo_apertura = [{"type": "client_card", "title": posizione.debitore, "fields": [
            {"label": "ID posizione", "value": posizione.id},
            {"label": "Creditore", "value": posizione.creditore},
        ]} for posizione in aperte[:20]]
        messaggio = f"Fascicoli da aprire per le posizioni selezionate: {len(aperte)}."
        if len(aperte) > 20:
            messaggio += " Sono mostrate le prime 20 posizioni."
        return risposta(messaggio, [*riepilogo_apertura, fonte])

    selezione = dettaglio or conteggio
    if selezione:
        candidati = [posizione for posizione in visibili if posizione.id.casefold() == selezione[1].casefold()]
        if len(candidati) != 1:
            return risposta("La posizione indicata non è disponibile.", [fonte])
        posizioni = candidati
        if conteggio:
            from pct.ora_italiana import oggi_roma
            from web.services.recupero_crediti_runtime import conteggio_posizione

            posizione = posizioni[0]
            try:
                al = date.fromisoformat(conteggio[2]) if conteggio[2] else oggi_roma()
                totale = conteggio_posizione(posizione, al, current_app.config.get(
                    "NORMATIVE_TABLES_DB", "./intelligence/tabelle_normative.json",
                ))
            except ValueError as exc:
                return risposta(str(exc), [fonte])
            campi = [{"label": "Data di conteggio", "value": totale["al"]},
                     {"label": "Tipo interessi", "value": totale["tipo_interessi"]}]
            campi.extend({"label": label, "value": format_euro_it(totale[chiave])} for label, chiave in (
                ("Capitale", "capitale"), ("Interessi", "interessi"), ("Indennizzo forfettario", "indennizzo_forfettario"),
                ("Totale", "totale"),
            ))
            for riga in totale["righe"]:
                campi.append({"label": riga["documento"] or "Documento del credito", "value": " · ".join(filter(None, (
                    format_euro_it(riga["capitale"]), riga["dal"], format_euro_it(riga["interessi"]),
                )))})
            return risposta("Ho calcolato il conteggio della posizione.", [
                {"type": "client_card", "title": posizione.debitore, "fields": campi}, fonte,
            ])
        blocchi = []
    else:
        pagina = int(lista["pagina"] or 1)
        if lista["lotto"]:
            lotto = normalize_text(lista["lotto"])
            visibili = [posizione for posizione in visibili if normalize_text(posizione.lotto) == lotto]
        if lista["stato"]:
            stato = normalize_text(lista["stato"])
            candidati_stato = [codice for codice, etichetta in STATI.items() if stato in {
                normalize_text(codice), normalize_text(etichetta), normalize_text(etichetta.split(" (")[0]),
            }]
            if len(candidati_stato) != 1:
                return risposta("Indica uno stato del modulo, per esempio «da diffidare» o «chiusa pagata».", [fonte])
            visibili = [posizione for posizione in visibili if posizione.stato == candidati_stato[0]]
        totali = riepilogo(visibili)
        pagine = max(1, (len(visibili) + _PER_PAGINA - 1) // _PER_PAGINA)
        if pagina > pagine:
            return risposta(f"Le posizioni visibili sono disponibili in {pagine} pagine.", [fonte])
        inizio = (pagina - 1) * _PER_PAGINA
        posizioni = visibili[inizio:inizio + _PER_PAGINA]
        blocchi = [{"type": "client_card", "title": "Riepilogo delle posizioni visibili", "fields": [
            {"label": "Posizioni", "value": str(totali["posizioni"])},
            {"label": "Capitale delle posizioni aperte", "value": format_euro_it(totali["capitale"])},
            *[{"label": stato["etichetta"], "value": str(stato["posizioni"])} for stato in totali["per_stato"]],
        ]}]
        richiesta = _PAGINA.sub("", domanda)
        for etichetta, numero in (("Pagina precedente", pagina - 1), ("Pagina successiva", pagina + 1)):
            if 1 <= numero <= pagine:
                fonte["items"].append({"label": etichetta, "prompt": f"{richiesta} pagina {numero}"})

    for posizione in posizioni:
        campi = [("ID posizione", posizione.id), ("Lotto", posizione.lotto), ("Creditore", posizione.creditore),
                 ("Stato", STATI.get(posizione.stato, posizione.stato)), ("Capitale", format_euro_it(posizione.capitale))]
        azioni = []
        if dettaglio:
            azioni.append({"label": "Calcola il conteggio", "prompt": f"Calcola il conteggio della posizione di recupero crediti id {posizione.id}"})
            campi.extend([("Identificativo debitore", posizione.debitore_codice), ("Indirizzo", posizione.debitore_indirizzo),
                          ("PEC", posizione.debitore_pec), ("Acconti", format_euro_it(posizione.acconti)),
                          ("Note", posizione.note)])
            campi.extend(("Documento del credito", " · ".join(filter(None, (doc.numero, doc.data, doc.scadenza,
                                                                           format_euro_it(doc.importo)))))
                         for doc in posizione.documenti)
            campi.extend(("Evento", " · ".join(filter(None, (evento.data, STATI.get(evento.stato, evento.stato),
                                                             evento.nota, evento.utente))))
                         for evento in posizione.eventi)
        else:
            azioni.append({"label": "Leggi la posizione", "prompt": f"Leggi la posizione di recupero crediti id {posizione.id}"})
        if dettaglio and not posizione.fascicolo_id and utente.ha_permesso("fascicoli.scrivi"):
            azioni.append({"label": "Prepara apertura fascicolo",
                           "prompt": f"Apri il fascicolo della posizione di recupero crediti id {posizione.id}"})
        if posizione.fascicolo_id:
            azioni.append({"label": "Apri il fascicolo", "href": f"/fascicoli/{quote(posizione.fascicolo_id, safe='')}"})
        blocchi.append({"type": "client_card", "title": posizione.debitore or posizione.id, "actions": azioni,
                       "fields": [{"label": label, "value": valore} for label, valore in campi if valore]})
    messaggio = "Ho consultato la posizione di recupero crediti." if dettaglio else f"Pagina {pagina} di {pagine}."
    return risposta(messaggio, [*blocchi, fonte])
