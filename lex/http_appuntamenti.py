"""Lettura degli impegni operativi e storici dell’Agenda dello studio."""
from __future__ import annotations

import re
from datetime import date, datetime
from urllib.parse import quote, urlencode

from .formatting.ui_payloads import direct_answer_payload
from .periodo_consultazione import PERIODO, leggi_periodo

_RICHIESTA = re.compile(
    r"\s*(?:mostra(?:mi)?|elenca(?:mi)?|quali sono|quali (?:ho|abbiamo)|che)\s+"
    r"(?:(?:gli|le)\s+)?(appuntamenti|impegni|udienze)\b",
    re.I,
)
_PER_PAGINA = 8


def _appuntamenti_domanda(question: str, oggi: date) -> tuple[str, str, date, date, int, dict[str, str]] | str | None:
    match = _RICHIESTA.match(question)
    if not match:
        return None
    testo = question[match.end():].strip(" ?.!")
    testo = re.sub(r"^(?:(?:ho|abbiamo)\b\s*|in agenda\b\s*)+", "", testo, flags=re.I)
    pagina = re.search(r"(?:^|\s)pagina ([1-9]\d{0,4})$", testo, re.I)
    if pagina:
        testo = testo[:pagina.start()].strip()
    testo, *opzioni = testo.split(";")
    testo = testo.strip()
    avanzati = {}
    for segmento in opzioni:
        campo, separatore, valore = segmento.strip().partition(" ")
        chiave = {"cerca": "q", "stato": "stato", "responsabile": "responsabile",
                  "fascicolo": "fascicolo", "priorità": "priorita", "priorita": "priorita"}.get(campo.casefold())
        valore = valore.strip(' “„”«»"')
        if not (separatore and chiave and valore) or chiave in avanzati:
            return "Indica una sola volta ciascun filtro: cerca, stato, responsabile, fascicolo o priorità."
        avanzati[chiave] = valore
    if "stato" in avanzati:
        stato = avanzati["stato"].upper()
        if stato not in {"PROGRAMMATO", "CONFERMATO", "RINVIATO", "APERTI", "COMPLETATO", "ANNULLATO"}:
            return "Per consultare l’Agenda scegli stato programmato, confermato, rinviato, aperti, completato o annullato."
        avanzati["stato"] = "aperti" if stato == "APERTI" else f"stato:{stato}"
    if "priorita" in avanzati:
        avanzati["priorita"] = avanzati["priorita"].lower()
        if avanzati["priorita"] not in {"critica", "alta", "media", "bassa"}:
            return "Scegli una priorità tra critica, alta, media e bassa."
    inizio = fine = oggi
    periodo = PERIODO.search(testo)
    if periodo:
        testo = testo[:periodo.start()].strip()
        try:
            inizio, fine = leggi_periodo(periodo, oggi)
        except ValueError:
            return "Indica una data valida per consultare l’Agenda."
        if inizio > fine:
            return "La data iniziale deve precedere o coincidere con quella finale."
    cliente = re.fullmatch(r"(?:per\s+(?:il\s+)?|del\s+)cliente\s+(.+)", testo, re.I)
    if testo and not cliente:
        return "Indica una data o un intervallo. Per esempio «Mostrami gli appuntamenti del cliente Mario Rossi di domani»."
    riferimento = cliente[1].strip(' “„”«»"') if cliente else ""
    return match[1].lower(), riferimento, inizio, fine, int(pagina[1]) if pagina else 1, avanzati


def appuntamenti_http_payload(question: str) -> dict | None:
    from pct.formatting import DISPLAY_TIMEZONE

    filtri = _appuntamenti_domanda(question, datetime.now(DISPLAY_TIMEZONE).date())
    if filtri is None:
        return None

    from flask import g
    from pct.template_atti_lex_service import clienti_per_riferimento, normalize_text
    from web.helpers import get_agenda, get_clienti, get_fascicoli
    from web.services.clienti_visibilita import accesso_globale_clienti, clienti_condivisi_con_utente, loader_clienti_visibili
    from web.services.react_agenda_bridge import _agenda_event

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="appuntamenti_agenda")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Agenda IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("agenda.leggi"):
        return risposta("Il profilo attivo non consente di consultare l’Agenda.")
    if isinstance(filtri, str):
        return risposta(filtri)
    tipo, riferimento, inizio, fine, pagina, avanzati = filtri
    id_cliente = ""
    if riferimento:
        clienti = loader_clienti_visibili(get_clienti)().tutti(stato=None)
        candidati = clienti_per_riferimento(list(clienti), normalize_text(riferimento))
        if not candidati:
            return risposta("Non ho trovato una scheda cliente visibile con questo riferimento.")
        if len(candidati) > 1:
            return risposta("Più schede cliente visibili corrispondono. Indica il codice fiscale o l’ID della scheda.")
        id_cliente = candidati[0].id

    fascicolo_filtro = ""
    if avanzati.get("fascicolo"):
        from .fascicolo_accesso import fascicoli_per_riferimento

        if not utente.ha_permesso("fascicoli.leggi"):
            return risposta("Il profilo attivo non consente di consultare il fascicolo.")
        candidati = fascicoli_per_riferimento(get_fascicoli(), avanzati["fascicolo"])
        if len(candidati) != 1:
            return risposta("Indica un solo fascicolo visibile, usando l’ID oppure il RG con l’ufficio giudiziario.")
        fascicolo_filtro = candidati[0].id

    globale = accesso_globale_clienti()
    condivisi = set() if globale else clienti_condivisi_con_utente()
    fascicoli = {}
    risultati = []
    stato = avanzati.get("stato", "")
    storico = stato in {"stato:COMPLETATO", "stato:ANNULLATO"}
    for voce in get_agenda().cerca(da=inizio, a=fine):
        if voce.id_cliente and not globale and voce.id_cliente not in condivisi:
            continue
        proprietario_fascicolo = ""
        if voce.id_fascicolo:
            if not utente.ha_permesso("fascicoli.leggi"):
                continue
            if voce.id_fascicolo not in fascicoli:
                fascicoli[voce.id_fascicolo] = get_fascicoli().get(voce.id_fascicolo)
            fascicolo = fascicoli[voce.id_fascicolo]
            if not fascicolo:
                continue
            proprietario_fascicolo = fascicolo.id_cliente
            if proprietario_fascicolo and not globale and proprietario_fascicolo not in condivisi:
                continue
        if id_cliente and id_cliente != (voce.id_cliente or proprietario_fascicolo):
            continue
        evento = _agenda_event(voce, includi_storici=storico)
        if not evento or (tipo == "udienze" and evento["kind"] != "UDIENZA"):
            continue
        if fascicolo_filtro and evento["matterId"] != fascicolo_filtro:
            continue
        if avanzati.get("responsabile") and evento["owner"] != avanzati["responsabile"]:
            continue
        if avanzati.get("priorita") and evento["priority"].lower() != avanzati["priorita"]:
            continue
        if stato == "aperti" and evento["status"] in {"ANNULLATO", "COMPLETATO", "RINVIATO"}:
            continue
        if stato.startswith("stato:") and evento["status"] != stato[6:]:
            continue
        if q := avanzati.get("q"):
            indice = " ".join(str(evento.get(campo) or "") for campo in (
                "title", "displayTitle", "legalLabel", "subtitle", "client", "court", "matter", "location", "owner", "notes",
            ))
            if q.lower() not in indice.lower():
                continue
        risultati.append(evento)

    periodo = inizio.strftime("%d/%m/%Y") if inizio == fine else f"dal {inizio:%d/%m/%Y} al {fine:%d/%m/%Y}"
    parametri = {
        "data": inizio.isoformat(), "dal": inizio.isoformat(), "al": fine.isoformat(),
        "vista": "day" if inizio == fine else "timeline",
        **({"id_cliente": id_cliente} if id_cliente else {}),
        **({"tipo": "udienza"} if tipo == "udienze" else {}),
        **{chiave: valore for chiave, valore in avanzati.items() if chiave != "fascicolo"},
        **({"fascicolo": fascicolo_filtro} if fascicolo_filtro else {}),
    }
    fonte = {"type": "actions", "title": "Fonte", "items": []}
    if not storico:
        fonte["items"].append({"label": "Apri Agenda", "href": "/agenda?" + urlencode(parametri)})
    if not risultati:
        ambito = "storico" if storico else "operativo"
        return risposta(f"Nessun impegno {ambito} visibile per il periodo {periodo}.", [fonte] if fonte["items"] else None)
    totale = (len(risultati) + _PER_PAGINA - 1) // _PER_PAGINA
    if pagina > totale:
        return risposta(f"Gli impegni sono disponibili in {totale} pagine.", [fonte] if fonte["items"] else None)
    risultati.sort(key=lambda evento: evento["start"])
    primo = (pagina - 1) * _PER_PAGINA
    blocchi = []
    for evento in risultati[primo:primo + _PER_PAGINA]:
        data = datetime.fromisoformat(evento["start"])
        scheda = {
            "type": "client_card", "title": evento["title"], "subtitle": f"{data:%d/%m/%Y} · {evento['timeLabel']}",
            "fields": [{"label": label, "value": evento[key]} for key, label in (
                ("durationLabel", "Durata"), ("location", "Luogo"), ("court", "Ufficio giudiziario"),
                ("matter", "Procedimento"), ("client", "Cliente"), ("owner", "Responsabile"), ("notes", "Note"),
            ) if evento.get(key)],
        }
        if storico:
            scheda["fields"].append({"label": "Stato", "value": evento["status"].capitalize()})
            scheda["actions"] = [{"label": "Leggi appuntamento", "prompt": f"Leggi appuntamento ID {evento['id']}"}]
        else:
            scheda["url"] = f"/agenda/{quote(evento['id'], safe='')}"
        blocchi.append(scheda)
    richiesta_base = re.sub(r"\s+pagina [1-9]\d{0,4}$", "", question.strip().rstrip(".!?"), flags=re.I)
    for titolo, numero in (("Pagina precedente", pagina - 1), ("Pagina successiva", pagina + 1)):
        if 1 <= numero <= totale:
            fonte["items"].append({"label": titolo, "prompt": f"{richiesta_base} pagina {numero}"})
    testo = f"Gli impegni visibili per il periodo {periodo} sono {len(risultati)}. Pagina {pagina} di {totale}."
    if fonte["items"]:
        blocchi.append(fonte)
    return risposta(testo, blocchi)


_DETTAGLIO_APPUNTAMENTO = re.compile(
    r"(?:mostra(?:mi)?|leggi|apri)\s+(?:(?:il dettaglio|i dettagli) (?:dell['’]|del )|l['’]|il )?"
    r"(appuntamento|udienza)\s+(.+?)(?:\s+(?:del fascicolo|della pratica)\s+(.+?))?[.!?]?",
    re.I,
)


def dettaglio_appuntamento_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    match = _DETTAGLIO_APPUNTAMENTO.fullmatch(question.strip())
    if not match:
        return None

    from flask import g
    from pct.agenda import TipoAppuntamento
    from pct.template_atti_lex_service import normalize_text
    from web.helpers import get_agenda, get_fascicoli
    from web.services.agenda_accesso import appuntamento_visibile
    from web.services.react_agenda_bridge import _agenda_event

    from .fascicolo_accesso import fascicoli_per_riferimento

    def risposta(testo: str, blocchi=()) -> dict:
        payload = direct_answer_payload(question, testo, query_type="dettaglio_appuntamento")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Agenda IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("agenda.leggi"):
        return risposta("Il profilo attivo non consente di consultare l’Agenda.")
    tipo, titolo, riferimento = match.groups()
    pratica = None
    if riferimento or fascicolo_id:
        if not utente.ha_permesso("fascicoli.leggi"):
            return risposta("Il profilo attivo non consente di consultare il fascicolo.")
        candidati = fascicoli_per_riferimento(get_fascicoli(), (riferimento or "").strip(' «»“”"'), fascicolo_id)
        if len(candidati) != 1:
            return risposta("Indica un solo fascicolo visibile, usando l’ID o il R.G. con l’ufficio giudiziario.")
        pratica = candidati[0]
    agenda = get_agenda()
    titolo = titolo.strip(' «»“”"')
    id_esatto = titolo[3:].strip() if titolo.casefold().startswith("id ") else ""
    chiave = normalize_text(titolo)
    diretta = agenda.get(id_esatto) if id_esatto else None
    voci = ([diretta] if diretta else []) if id_esatto else [
        voce for voce in agenda.tutti() if chiave and normalize_text(voce.titolo) == chiave
    ]
    visibili = [voce for voce in voci if (
        (tipo.casefold() != "udienza" or voce.tipo == TipoAppuntamento.UDIENZA)
        and (not pratica or voce.id_fascicolo == pratica.id) and appuntamento_visibile(voce)
    )]
    if not visibili:
        return risposta("Non ho trovato un appuntamento visibile con questo riferimento.")
    if len(visibili) != 1:
        return risposta("Più appuntamenti corrispondono. Usa l’ID o specifica il fascicolo con l’ufficio giudiziario.")
    voce = visibili[0]
    if voce.id_fascicolo and pratica is None:
        pratica = get_fascicoli().get(voce.id_fascicolo)
    evento = _agenda_event(voce)
    if evento is None:
        evento = {
            "start": voce.data_ora, "end": voce.fine_dt.isoformat(timespec="minutes"),
            "durationLabel": f"{voce.durata_minuti} min", "notes": voce.note,
            "remoteHearingDetected": voce.remote_hearing_detected,
            "remoteHearingVerified": voce.remote_hearing_verified,
        }
    base = f"/agenda/{quote(str(voce.id), safe='')}"
    azioni = [{"label": "Apri appuntamento", "href": base}]
    if utente.ha_permesso("agenda.scrivi"):
        azioni.append({"label": "Apri modifica appuntamento", "href": base + "/modifica"})
    if pratica:
        azioni.append({"label": "Apri il fascicolo", "href": f"/fascicoli/{quote(str(pratica.id), safe='')}"})
    if evento.get("remoteHearingVerified") and evento.get("remoteHearingUrl", "").startswith("https://"):
        azioni.append({"label": "Apri il collegamento d’udienza verificato", "href": evento["remoteHearingUrl"]})
    if evento.get("sourceVerified"):
        fonte = str(evento.get("sourceHref") or "")
        if fonte.startswith(("/api/v1/ui/email/source/", "/email/?audit_id=")):
            azioni.append({"label": "Apri il documento sorgente", "href": fonte})

    campi = [("ID", voce.id), ("Inizio", evento.get("start")), ("Fine", evento.get("end")),
             ("Durata", evento.get("durationLabel")), ("Tipo", evento.get("legalLabel") or voce.tipo.value),
             ("Stato", voce.stato.value.capitalize()), ("Luogo", voce.luogo),
             ("Ufficio giudiziario", voce.tribunale or getattr(pratica, "tribunale", "")),
             ("R.G.", getattr(pratica, "rg_completo", "") or voce.procedimento),
             ("Fascicolo", getattr(pratica, "titolo", "")), ("Cliente", voce.cliente),
             ("Responsabile", voce.avvocato), ("Promemoria", f"{voce.reminder_minuti} min"),
             ("Sincronizzazione", evento.get("syncStatus")), ("Calendario esterno", voce.external_provider),
             ("Ultima sincronizzazione", voce.external_last_sync), ("Note", evento.get("notes")),
             ("Modalità udienza", evento.get("remoteHearingMode") or evento.get("hearingMode")),
             ("Fonte registrata", evento.get("sourceLabel"))]
    if evento.get("remoteHearingDetected"):
        campi.append(("Collegamento", "Verificato" if evento.get("remoteHearingVerified") else "Da verificare"))
    return risposta("Dettaglio dell’appuntamento registrato in Agenda.", [
        {"type": "client_card", "title": voce.titolo, "fields": [
            {"label": label, "value": valore} for label, valore in campi if valore]},
        {"type": "actions", "title": "Agenda", "items": azioni},
    ])
