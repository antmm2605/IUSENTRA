"""Consultazione della coda di lavoro ordinata da Priorità dello studio."""
from __future__ import annotations

import logging
import re
import unicodedata
from urllib.parse import urlencode
from datetime import date
from functools import cache

from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload

_LOG = logging.getLogger(__name__)
_RICHIESTA = re.compile(
    r"\s*(?:(?:mostra(?:mi)?|elenca(?:mi)?|quali sono)\s+(?:le\s+)?priorit[àa] dello studio"
    r"|(?:cosa|che cosa)\s+(?:devo |dobbiamo )?(?:lavorare|fare)\s+per primo nello studio)"
    r"(?:\s+per\s+(scadenze|agenda|notifiche|comunicazioni|incassi))?"
    r"(?:\s+(oggi|domani|scadute|questa settimana|entro 30 giorni|da leggere|senza data|esito da registrare))?"
    r"(?:\s+del fascicolo ([^;]+?))?(?:\s+cerca(?:ndo)?\s+([^;]+?))?"
    r"(?P<avanzati>(?:\s*;[^;\n]+?(?:;[^;\n]+?)*?)?)"
    r"(?:\s+pagina ([1-9]\d{0,4}))?\s*[.?!]?\s*$",
    re.I,
)
_PERMESSI = ("fascicoli.leggi", "scadenziario.leggi", "agenda.leggi", "messaggi.leggi", "fatturazione.leggi")
_FASCE = {
    "oggi": "oggi", "domani": "domani", "scadute": "scaduto", "questa settimana": "settimana",
    "entro 30 giorni": "prossimi", "da leggere": "da_leggere", "senza data": "senza_data",
    "esito da registrare": "esito_udienza",
}
_DETTAGLIO = re.compile(r"(?:mostra(?:mi)?|apri|leggi) (?:la )?priorit[àa] id ([a-z0-9_-]+)[.?!]?", re.I)
_LETTA = re.compile(r"segna (?:come )?letta (?:la )?priorit[àa] id (pec-[a-z0-9_-]+)[.?!]?", re.I)
_LETTE = re.compile(r"segna (?:come )?lette (?:le )?priorit[àa] pec id (.+?)\s*[.?!]?", re.I)
_PREPARA_TUTTE = "Prepara il completamento delle scadenze scadute della ricerca: "
_PER_PAGINA = 8


def _testo_ricerca(testo: str) -> str:
    return re.sub(r"[\u0300-\u036f]", "", unicodedata.normalize("NFD", testo)).lower().strip()


def _filtri_avanzati(testo: str) -> dict[str, str]:
    condizioni = {
        "priorità": ("priorita", {"critica", "alta", "normale"}),
        "priorita": ("priorita", {"critica", "alta", "normale"}),
        "stato": ("stato", None),
        "data": ("data", {"fonte", "termine"}),
        "dal": ("da", None),
        "al": ("a", None),
        "ordina": ("ordine", {"urgenza", "recenti", "vecchie", "titolo"}),
    }
    filtri = {}
    for segmento in testo.split(";")[1:]:
        campo, separatore, valore = segmento.strip().partition(" ")
        valore = valore.strip(' “„”«»"')
        if campo.casefold() == "senza" and valore.casefold() == "fascicolo":
            chiave, valore = "fascicolo", "non_collegato"
        elif separatore and valore and campo.casefold() in condizioni:
            chiave, ammessi = condizioni[campo.casefold()]
            if ammessi is not None:
                valore = valore.casefold()
                if valore not in ammessi:
                    raise ValueError(f"Valori disponibili per {campo}: {', '.join(sorted(ammessi))}.")
            if chiave in {"da", "a"}:
                try:
                    valore = date.fromisoformat(valore).isoformat()
                except ValueError:
                    raise ValueError("Indica le date nel formato AAAA-MM-GG.") from None
        else:
            raise ValueError("Dopo il punto e virgola indica priorità, stato, dal, al, data, ordina o senza fascicolo.")
        if chiave in filtri:
            raise ValueError("Indica ciascun filtro avanzato una sola volta.")
        filtri[chiave] = valore
    if filtri.get("da") and filtri.get("a") and filtri["da"] > filtri["a"]:
        raise ValueError("La data iniziale deve precedere o coincidere con quella finale.")
    return filtri


def _giorno_voce(voce: dict, data_fonte: bool) -> str:
    valore = (voce.get("data_riferimento") if data_fonte else "") or voce.get("data") or ""
    return str(valore)[:10]


def priorita_studio_http_payload(question: str) -> dict | None:
    prepara_tutte = question.casefold().startswith(_PREPARA_TUTTE.casefold())
    richiesta = question[len(_PREPARA_TUTTE):] if prepara_tutte else question
    match = _RICHIESTA.fullmatch(richiesta)
    dettaglio = _DETTAGLIO.fullmatch(question.strip())
    letta = _LETTA.fullmatch(question.strip())
    lette = _LETTE.fullmatch(question.strip())
    if not (match or dettaglio or letta or lette):
        return None

    from flask import current_app, g
    from pct.formatting import format_date_it
    from web import helpers
    from web.services.clienti_visibilita import accesso_globale_clienti, clienti_condivisi_con_utente
    from web.services.controllo_studio_runtime import costruisci_per_richiesta

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="priorita_studio")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Priorità dello studio IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not any(utente.ha_permesso(permesso) for permesso in _PERMESSI):
        return risposta("Il profilo attivo non consente di consultare le priorità dello studio.")
    ids_lette = set()
    if lette:
        if not utente.ha_permesso("messaggi.leggi"):
            return risposta("Il profilo attivo non consente di segnare le PEC come lette.")
        ids = re.split(r"\s*,\s*", lette[1].casefold())
        if not 2 <= len(ids) <= 2000 or any(not re.fullmatch(r"pec-[a-z0-9_-]+", fid) for fid in ids):
            return risposta("Indica almeno due ID di priorità PEC separati da virgole.")
        ids_lette = set(ids)
        if len(ids_lette) != len(ids):
            return risposta("Indica ogni ID di priorità PEC una sola volta.")
    area, quando, riferimento, ricerca, avanzati_raw, pagina_raw = match.groups() if match else (None,) * 6
    try:
        avanzati = _filtri_avanzati(avanzati_raw or "")
    except ValueError as exc:
        return risposta(str(exc))
    if riferimento and avanzati.get("fascicolo"):
        return risposta("Scegli un fascicolo oppure il filtro senza fascicolo.")
    area = (area or "").lower()
    periodo = _FASCE.get((quando or "").lower(), "")
    puo_completare = all(utente.ha_permesso(p) for p in ("scadenziario.leggi", "scadenziario.scrivi"))
    if prepara_tutte and (not puo_completare or area != "scadenze" or periodo != "scaduto"):
        return risposta("Per il completamento collettivo seleziona le scadenze scadute con un profilo autorizzato.")
    ricerca = (ricerca or "").strip(' “„”«»"')[:240]
    parole = _testo_ricerca(ricerca).split()
    selezione = dettaglio or letta
    identificativo = selezione[1].casefold() if selezione else ""
    fascicolo_id = ""
    if riferimento:
        if not utente.ha_permesso("fascicoli.leggi"):
            return risposta("Il profilo attivo non consente di consultare il fascicolo.")
        candidati = fascicoli_per_riferimento(helpers.get_fascicoli(), riferimento.strip(' “„”«»"'))
        if len(candidati) != 1:
            return risposta("Indica un solo fascicolo visibile, usando l’ID o il R.G. con l’ufficio giudiziario.")
        fascicolo_id = str(candidati[0].id)
    pagina = int(pagina_raw or 1)
    filtri = urlencode({chiave: valore for chiave, valore in {
        "area": area, "periodo": periodo, "q": ricerca, "fascicolo": fascicolo_id, **avanzati,
    }.items() if valore})
    fonte = {"type": "actions", "title": "Fonte", "items": [{
        "label": "Apri Priorità dello studio", "href": "/workspace-intelligente" + (f"?{filtri}" if filtri else ""),
    }]}
    if match and all(utente.ha_permesso(p) for p in ("fascicoli.leggi", "clienti.leggi")):
        fonte["items"].append({"label": "Mostra le discordanze dello studio",
                               "prompt": "Mostra le discordanze dello studio"})
    try:
        quadro = costruisci_per_richiesta(puo=utente.ha_permesso)
    except Exception:
        _LOG.exception("Priorità dello studio non disponibile")
        return risposta("Il quadro delle priorità non ha restituito i dati.", [fonte])

    globale = accesso_globale_clienti()
    condivisi = set() if globale else clienti_condivisi_con_utente()
    caricatori = {"scadenza": helpers.get_scadenziario, "agenda": helpers.get_agenda, "incasso": helpers.get_fatturazione}

    @cache
    def fascicolo_visibile(fid: str) -> bool:
        if not utente.ha_permesso("fascicoli.leggi"):
            return False
        fascicolo = helpers.get_fascicoli().get(fid)
        return bool(fascicolo and (not fascicolo.id_cliente or globale or fascicolo.id_cliente in condivisi))

    risultati = []
    try:
        for voce in quadro["voci"]:
            if ids_lette and voce["id"].casefold() not in ids_lette:
                continue
            if identificativo and voce["id"].casefold() != identificativo:
                continue
            if area and voce["area"] != area:
                continue
            if periodo and voce["fascia"] != periodo:
                continue
            fid = str(voce["fascicolo"].get("id") or "")
            prefisso, _, id_voce = voce["id"].partition("-")
            if prefisso in caricatori:
                record = caricatori[prefisso]().get(id_voce)
                if not record:
                    continue
                cid = str(getattr(record, "id_cliente", "") or "")
                if cid and not globale and cid not in condivisi:
                    continue
                fid = str(getattr(record, "id_fascicolo", "") or fid)
            if fascicolo_id and fid != fascicolo_id:
                continue
            if fid and not fascicolo_visibile(fid):
                continue
            if avanzati.get("fascicolo") == "non_collegato" and fid:
                continue
            if avanzati.get("priorita") and voce["gravita"] != avanzati["priorita"]:
                continue
            if avanzati.get("stato") and _testo_ricerca(voce["etichetta"]) != _testo_ricerca(avanzati["stato"]):
                continue
            giorno = _giorno_voce(voce, avanzati.get("data") == "fonte")
            if avanzati.get("da") and (not giorno or giorno < avanzati["da"]):
                continue
            if avanzati.get("a") and (not giorno or giorno > avanzati["a"]):
                continue
            if parole:
                indice = _testo_ricerca(" ".join(str(campo or "") for campo in (
                    voce["titolo"], voce["dettaglio"], voce["fascicolo"].get("etichetta"),
                    voce["area_etichetta"], format_date_it(voce["data"]) if voce["data"] else "", voce["ora"],
                )))
                if not all(parola in indice for parola in parole):
                    continue
            risultati.append(voce)
    except Exception:
        _LOG.exception("Visibilità delle priorità non verificata")
        return risposta("La visibilità delle voci non è stata verificata. Apri Priorità dello studio per riprovare.", [fonte])

    ordine = avanzati.get("ordine")
    if ordine in {"recenti", "vecchie"}:
        risultati.sort(key=lambda voce: _giorno_voce(voce, avanzati.get("data") == "fonte"), reverse=ordine == "recenti")
    elif ordine == "titolo":
        risultati.sort(key=lambda voce: _testo_ricerca(voce["titolo"]))

    if ordine and ordine != "urgenza":
        posizione_fasce = {fascia["fascia"]: indice for indice, fascia in enumerate(quadro.get("fasce", []))}
        risultati.sort(key=lambda voce: posizione_fasce.get(voce["fascia"], len(posizione_fasce)))

    if puo_completare and area == "scadenze" and periodo == "scaduto":
        ids = [voce["id"].removeprefix("scadenza-") for voce in risultati if voce["id"].startswith("scadenza-")]
        if prepara_tutte:
            from .http_completa_scadenze import completa_scadenze_http_payload

            if not ids:
                return risposta("La ricerca non contiene scadenze scadute da completare.", [fonte])
            return completa_scadenze_http_payload(
                "Completa le scadenze scadute ID " + ", ".join(ids),
                domanda_originale=question,
            )
        if ids:
            senza_pagina = re.sub(r"\s+pagina [1-9]\d{0,4}\s*[.?!]?\s*$", "", richiesta, flags=re.I)
            fonte["items"].append({
                "label": f"Verifica tutte le scadenze scadute della ricerca ({len(ids)})",
                "prompt": _PREPARA_TUTTE + senza_pagina,
            })

    mancanti = quadro.get("fonti_non_disponibili", [])
    disponibilita = f" Fonti non disponibili: {', '.join(mancanti)}." if mancanti else ""
    if lette:
        from pct.email_mailbox_repository import MailboxConflict
        from web.services.controllo_studio_letture import marca_pec

        if {voce["id"].casefold() for voce in risultati} != ids_lette:
            return risposta("Una o più priorità PEC selezionate non sono più visibili." + disponibilita, [fonte])
        try:
            ids, messaggio = marca_pec([voce["id"].removeprefix("pec-") for voce in risultati])
        except (ValueError, MailboxConflict) as exc:
            return risposta(str(exc), [fonte])
        audit = (current_app.extensions.get("core_runtime") or {}).get("audit")
        if audit:
            import json

            audit("controllo_studio.pec_lette", "email", "", dettagli=json.dumps(ids))
        return risposta(messaggio, [fonte])
    if not risultati:
        return risposta("Nessuna voce di priorità visibile per questi filtri." + disponibilita, [fonte])
    if selezione and len(risultati) != 1:
        return risposta("La priorità richiesta non è univoca.", [fonte])
    if letta:
        from web.services.controllo_studio_azioni import marca_pec_letta

        if not utente.ha_permesso("messaggi.leggi"):
            return risposta("Il profilo attivo non consente di segnare la PEC come letta.")
        try:
            marca_pec_letta(
                risultati[0]["id"].removeprefix("pec-"), helpers.get_email_pec(),
                audit=(current_app.extensions.get("core_runtime") or {}).get("audit"),
            )
        except KeyError:
            return risposta("La PEC non è più disponibile.", [fonte])
        except Exception:
            _LOG.exception("Aggiornamento lettura PEC da Priorità dello studio non riuscito")
            return risposta("La modifica non è stata confermata. Controlla la casella PEC.", [fonte])
        return risposta("PEC segnata come letta.", [fonte])
    totale = (len(risultati) + _PER_PAGINA - 1) // _PER_PAGINA
    if pagina > totale:
        return risposta(f"Le voci visibili sono disponibili in {totale} pagine." + disponibilita, [fonte])
    primo = (pagina - 1) * _PER_PAGINA
    blocchi = []
    voci_pagina = risultati[primo:primo + _PER_PAGINA]
    for voce in voci_pagina:
        azioni = [azione for azione in voce["azioni"] if re.match(r"^/(?!/)[^\\\r\n]*$", azione.get("href", ""))]
        principale = next((azione for azione in azioni if azione["principale"]), azioni[0] if azioni else {})
        blocchi.append({
            "type": "client_card", "title": voce["titolo"], "subtitle": voce["area_etichetta"],
            "url": principale.get("href", ""), "fields": [{"label": label, "value": valore} for label, valore in (
                ("ID priorità", voce["id"]), ("Indicazione", voce["etichetta"]),
                ("Priorità", voce["gravita"].capitalize()),
                ("Fascicolo", voce["fascicolo"].get("etichetta")),
                ("Data di riferimento", format_date_it(voce["data_riferimento"]) if voce["data_riferimento"] else ""),
                ("Riferimento", voce["tipo_data_riferimento"]),
                ("Data", format_date_it(voce["data"]) if voce["data"] else ""),
                ("Ora", voce["ora"]), ("Dettaglio", voce["dettaglio"]),
            ) if valore],
        })
        comandi = [{"label": azione["etichetta"], "href": azione["href"]} for azione in azioni]
        if dettaglio:
            if voce["area"] == "scadenze" and voce["fascia"] == "esito_udienza":
                if all(utente.ha_permesso(p) for p in ("agenda.leggi", "fascicoli.leggi")):
                    termine = helpers.get_scadenziario().get(voce["id"].removeprefix("scadenza-"))
                    appuntamento = getattr(termine, "id_appuntamento", "")
                    fid = getattr(termine, "id_fascicolo", "")
                    if appuntamento and fid:
                        schede = [
                            scheda for scheda in helpers.get_wizard_pro().lista()
                            if scheda.id_appuntamento == appuntamento and scheda.id_fascicolo == fid
                            and scheda.stato != "archiviato"
                        ]
                        if len(schede) == 1:
                            comandi.append({"label": "Consulta l’esito dell’udienza",
                                            "prompt": f"Mostra esito udienza ID {schede[0].id} del fascicolo ID {fid}"})
            elif voce["area"] == "scadenze" and utente.ha_permesso("scadenziario.scrivi"):
                comandi.append({"label": "Verifica il completamento",
                                "prompt": f"Completa la scadenza id {voce['id'].removeprefix('scadenza-')}"})
            if voce["id"].startswith("pec-") and utente.ha_permesso("messaggi.leggi"):
                comandi.append({"label": "Segna letta", "prompt": f"Segna letta la priorità id {voce['id']}"})
        else:
            comandi.append({"label": "Dettaglio della priorità", "prompt": f"Mostra la priorità id {voce['id']}"})
        blocchi.append({"type": "actions", "title": voce["titolo"], "items": comandi})
    if dettaglio:
        return risposta("Ecco la priorità selezionata." + disponibilita, [*blocchi, fonte])
    if utente.ha_permesso("messaggi.leggi"):
        pec_da_leggere = [voce["id"] for voce in voci_pagina
                          if voce["id"].startswith("pec-") and voce["fascia"] == "da_leggere"]
        if len(pec_da_leggere) >= 2:
            fonte["items"].append({
                "label": "Segna come lette le PEC di questa pagina",
                "prompt": "Segna lette le priorità PEC id " + ", ".join(pec_da_leggere),
            })
    if all(utente.ha_permesso(p) for p in ("scadenziario.leggi", "scadenziario.scrivi")):
        scadute = [voce["id"].removeprefix("scadenza-") for voce in voci_pagina
                   if voce["id"].startswith("scadenza-") and voce["fascia"] == "scaduto"]
        if len(scadute) >= 2:
            fonte["items"].append({
                "label": "Verifica le scadenze arretrate di questa pagina",
                "prompt": "Completa le scadenze scadute id " + ", ".join(scadute),
            })
    testo = f"Il quadro contiene {len(risultati)} voci di priorità visibili. Pagina {pagina} di {totale}."
    if pagina < totale:
        testo += f" Per continuare, ripeti la richiesta con «pagina {pagina + 1}»."
    return risposta(testo + disponibilita, [*blocchi, fonte])
