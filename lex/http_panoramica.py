"""Indicatori della schermata iniziale dal quadro nativo di IUSENTRA."""
from __future__ import annotations

import logging
import re

from .fascicolo_accesso import fascicolo_accessibile
from .formatting.ui_payloads import direct_answer_payload

_LOG = logging.getLogger(__name__)
_RICHIESTA = re.compile(
    r"\s*(?:mostra(?:mi)?|leggi|riepiloga|consulta)\s+(?:la\s+|il\s+)?"
    r"(?:panoramica(?: dello studio)?|quadro generale dello studio)\s*[.!?]?\s*$",
    re.I,
)
_CODA = re.compile(
    r"\s*(?:mostra(?:mi)?|elenca|leggi|consulta)\s+(?:cosa lavorare adesso in panoramica|"
    r"la coda della panoramica|la voce della panoramica id (?P<id>[\w-]+))\s*[.!?]?\s*$", re.I,
)
_SUGGERIMENTI = re.compile(
    r"\s*(?:mostra(?:mi)?|leggi|consulta)\s+(?:i\s+)?suggerimenti(?:\s+(?:di\s+)?lex)?"
    r"\s+(?:della|in)\s+panoramica\s*[.!?]?\s*$", re.I,
)
_ANAGRAFICHE = re.compile(
    r"\s*(?:mostra(?:mi)?|leggi|consulta)\s+(?:le\s+|la scheda\s+)?"
    r"anagrafiche (?:ancora )?da completare\s+(?:della|in)\s+panoramica\s*[.!?]?\s*$", re.I,
)
_ECONOMICO = re.compile(
    r"\s*(?:mostra(?:mi)?|leggi|consulta)\s+(?:il\s+)?"
    r"(?:riepilogo|quadro)\s+economico\s+(?:della|in)\s+panoramica\s*[.!?]?\s*$", re.I,
)
_ECONOMICO_FONTI = {
    "Fatturato mese": ("fatturazione.leggi", "Fatturazione", "/fatturazione"),
    "Incassi mese": ("fatturazione.leggi", "Fatturazione", "/incassi-pagamenti"),
    "Da incassare": ("fatturazione.leggi", "Fatturazione", "/incassi-pagamenti"),
    "Ore lavorate": ("agenda.leggi", "Timesheet", "/timesheet"),
}
_DISTRIBUZIONE = re.compile(
    r"\s*(?:mostra(?:mi)?|leggi|consulta)\s+(?:la\s+)?(?:scheda\s+)?"
    r"(?:distribuzione delle scadenze|scadenze per priorità)\s+(?:della|in)\s+panoramica\s*[.!?]?\s*$",
    re.I,
)
_SCHEDE = {
    "azioni urgenti di oggi": ("today_operations", "Azioni urgenti di oggi", None),
    "operazioni di oggi": ("today_operations", "Azioni urgenti di oggi", None),
    "agenda": ("agenda", "Agenda", "agenda.leggi"),
    "pec": ("pec", "PEC", "messaggi.leggi"),
    "messaggi dei clienti": ("client_messages", "Messaggi dei clienti", "messaggi.leggi"),
    "email ordinarie": ("emails", "Email ordinarie", "messaggi.leggi"),
    "presidi di notifica": ("notification_presidia", "Presìdi di notifica", "messaggi.leggi"),
    "presìdi di notifica": ("notification_presidia", "Presìdi di notifica", "messaggi.leggi"),
    "incassi da seguire": ("billing_work", "Incassi da seguire", "fatturazione.leggi"),
    "parcelle da incassare": ("billing_work", "Incassi da seguire", "fatturazione.leggi"),
    "conferimenti mancanti": ("missing_engagements", "Conferimenti mancanti", "fatturazione.leggi"),
    "fascicoli prioritari": ("high_priority_matters", "Fascicoli prioritari", "fascicoli.leggi"),
}
_SCHEDA = re.compile(
    r"\s*(?:mostra(?:mi)?|elenca|leggi|consulta)\s+(?:(?:la scheda|il|i|gli|la|le)\s+)?(?P<scheda>"
    + "|".join(map(re.escape, _SCHEDE))
    + r")\s+(?:della|in)\s+panoramica(?:\s+id\s+(?P<id>[\w-]+))?\s*[.!?]?\s*$", re.I,
)
_FONTI_CODA = (
    (r"/scadenziario/([\w-]+)", "scadenziario.leggi", "get_scadenziario", "get"),
    (r"/agenda/([\w-]+)", "agenda.leggi", "get_agenda", "get"),
    (r"/email/messaggio/([\w-]+)", "messaggi.leggi", "get_email_pec", "get"),
    (r"/email-ordinaria/messaggio/([\w-]+)", "messaggi.leggi", "get_email_ordinaria", "get"),
    (r"/fascicoli/([\w-]+)", "fascicoli.leggi", "get_fascicoli", "get"),
    (r"/incassi-pagamenti\?id_parcella=([\w-]+)#registra-incasso", "fatturazione.leggi", "get_fatturazione", "get"),
    (r"/preventivi\?preventivo=([\w-]+)", "fatturazione.leggi", "get_preventivi_readonly", "get_preventivo"),
)


def _verifica_voce(href: str, utente) -> tuple[str, str] | None:
    from web import helpers
    from web.services.clienti_visibilita import cliente_visibile

    for percorso, permesso, gestore, lettura in _FONTI_CODA:
        corrispondenza = re.fullmatch(percorso, href, re.ASCII)
        if not corrispondenza:
            continue
        if not utente.ha_permesso(permesso):
            return None
        id_record = corrispondenza[1]
        record = getattr(getattr(helpers, gestore)(), lettura)(id_record)
        if record is None:
            return None
        if gestore == "get_fatturazione":
            from pct.fatturazione import StatoParcella

            if record.stato not in {StatoParcella.EMESSA, StatoParcella.SCADUTA}:
                return None
        cliente = getattr(record, "id_cliente", "")
        fascicolo = getattr(record, "id_fascicolo", "")
        if cliente and not cliente_visibile(cliente):
            return None
        if fascicolo and not (utente.ha_permesso("fascicoli.leggi") and fascicolo_accessibile(fascicolo)):
            return None
        return permesso, id_record
    return None


def _verifica_operazione(href: str, utente) -> tuple[str, str] | None:
    from web.services.clienti_visibilita import accesso_globale_clienti

    if not accesso_globale_clienti():
        return None
    gruppi = {
        "/scadenziario": ("scadenziario.leggi", "fascicoli.leggi"),
        "/agenda": ("agenda.leggi", "fascicoli.leggi"),
        "/fascicoli": ("fascicoli.leggi", "agenda.leggi", "scadenziario.leggi"),
        "/impostazioni/calendario": ("agenda.leggi", "agenda.scrivi"),
    }
    if re.fullmatch(r"/fascicoli\?rg=[0-9]+(?:\s*/\s*[0-9]{4})?", href, re.ASCII):
        return ("fascicoli.leggi", "") if utente.ha_permesso("fascicoli.leggi") else None
    if re.fullmatch(r"/fascicoli/[\w-]+", href, re.ASCII):
        if utente.ha_permesso("agenda.leggi") and utente.ha_permesso("scadenziario.leggi"):
            return _verifica_voce(href, utente)
        return None
    permessi = gruppi.get(href)
    return (permessi[0], "") if permessi and all(utente.ha_permesso(p) for p in permessi) else None


def _verifica_messaggi(href: str, messaggi: set[str]) -> tuple[str, str] | None:
    corrispondenza = re.fullmatch(r"/messaggi/([\w-]+)", href, re.ASCII)
    if corrispondenza and corrispondenza[1] in messaggi:
        return "messaggi.leggi", corrispondenza[1]
    return None


def _voci_panoramica(risposta, utente, identificativo, carica, scheda=None):
    fonte = {"type": "actions", "title": "Fonte", "items": [{"label": "Apri Panoramica", "href": "/"}]}
    chiave, titolo, permesso_scheda = scheda or ("worklist", "Da lavorare adesso", None)
    permessi = (permesso_scheda,) if permesso_scheda else tuple(fonte[1] for fonte in _FONTI_CODA)
    if not utente or not any(utente.ha_permesso(permesso) for permesso in permessi):
        return risposta("Il profilo attivo non consente di consultare le voci della Panoramica.")

    if chiave == "notification_presidia" and not utente.ha_permesso("fascicoli.leggi"):
        return risposta("Il profilo attivo non consente di consultare i presìdi di notifica.")

    from web.services.storico_messaggi import leggi_storico_messaggi_visibili

    voci = []
    try:
        quadro, _ = carica(refresh=True, allow_stale=False)
        if quadro.get("status") == "errore":
            return risposta(f"{titolo} in Panoramica è temporaneamente indisponibile.", [fonte])
        righe = quadro.get(chiave) or ()
        messaggi = set()
        if chiave == "client_messages" and righe:
            messaggi = {record.id for record in leggi_storico_messaggi_visibili()}
        repo_presidi = None
        fascicoli_presidi = {}
        if chiave == "notification_presidia":
            from web.services.notification_presidia_runtime import (
                build_notification_presidio_repository, legal_notification_presidia_rollout,
            )

            if not legal_notification_presidia_rollout(
                repository_factory=lambda: build_notification_presidio_repository(read_only=True),
            )["enabled"]:
                return risposta("Il registro dei presìdi di notifica non è disponibile per questo studio.", [fonte])
            if righe:
                repo_presidi = build_notification_presidio_repository(read_only=True)
        for voce in righe:
            id_voce = str(voce.get("id") or "")
            if not id_voce or (identificativo and id_voce.casefold() != identificativo):
                continue
            href = str(voce.get("href") or "")
            if repo_presidi is not None:
                percorso = re.fullmatch(r"/notifiche-legali\?section=presidi&coda=da-lavorare&presidio=([A-Za-z0-9_-]+)", href)
                if not percorso or id_voce != f"presidio-{percorso[1]}":
                    continue
                try:
                    record = repo_presidi.get_presidio(percorso[1])
                except KeyError:
                    continue
                fid = fascicolo_accessibile(record.get("fascicolo_id"))
                if not fid:
                    continue
                fascicoli_presidi[id_voce] = fid
                verifica = ("messaggi.leggi", percorso[1])
            elif id_voce.startswith("action-") and chiave in {"today_operations", "worklist"}:
                verifica = _verifica_operazione(href, utente)
            elif chiave == "client_messages":
                verifica = _verifica_messaggi(href, messaggi)
            else:
                verifica = _verifica_voce(href, utente)
            if verifica:
                voci.append((voce, href, verifica))
    except Exception:
        _LOG.exception("Verifica della coda Panoramica non riuscita")
        return risposta(f"{titolo} in Panoramica è temporaneamente indisponibile.", [fonte])

    if not voci:
        return risposta("Nessuna voce verificabile per questa richiesta.", [fonte])
    if identificativo and len(voci) != 1:
        return risposta("L’identificativo corrisponde a più voci della scheda. Consulta la Panoramica.", [fonte])

    blocchi = []
    for voce, href, (permesso, id_record) in voci:
        blocchi.append({
            "type": "client_card",
            "title": voce["title"],
            "fields": [
                {"label": etichetta, "value": valore}
                for etichetta, valore in (
                    ("ID voce", voce["id"]), ("Dettaglio", voce.get("subtitle")),
                    ("Priorità", voce.get("badge")), ("Quando", voce.get("time")),
                )
                if valore
            ],
            "url": href,
        })
        if identificativo and id_record and permesso == "scadenziario.leggi" and utente.ha_permesso("scadenziario.scrivi"):
            blocchi.append({
                "type": "actions", "title": "Scadenza",
                "items": [{"label": "Completa la scadenza", "prompt": f"Completa la scadenza id {id_record}"}],
            })
        if identificativo and voce["id"] in fascicoli_presidi:
            fid = fascicoli_presidi[voce["id"]]
            blocchi.append({
                "type": "actions", "title": "Registro notifiche", "items": [{
                    "label": "Leggi il presidio",
                    "prompt": f"Mostra il presidio id {id_record} del fascicolo id {fid}",
                }],
            })
        if identificativo and chiave == "missing_engagements":
            elementi = [{"label": "Leggi il preventivo", "prompt": f"Mostra il preventivo id {id_record}"}]
            if utente.ha_permesso("fatturazione.scrivi"):
                elementi.append({
                    "label": "Prepara il conferimento",
                    "prompt": f"Prepara il conferimento dal preventivo id {id_record}",
                })
            blocchi.append({"type": "actions", "title": "Preventivo e conferimento", "items": elementi})
        if identificativo and chiave == "billing_work":
            blocchi.append({
                "type": "actions", "title": "Registro incassi", "items": [{
                    "label": "Consulta saldo e movimenti",
                    "prompt": f"Mostra gli incassi della parcella id {id_record}",
                }],
            })
        if identificativo and chiave == "client_messages":
            blocchi.append({
                "type": "actions", "title": "Messaggio",
                "items": [{"label": "Leggi il messaggio", "prompt": f"Leggi il messaggio dello storico id {id_record}"}],
            })
    testo = f"{titolo} in Panoramica. Voci con accesso verificato."
    if quadro.get("degraded_sources"):
        testo += " Alcune fonti del quadro sono temporaneamente indisponibili."
    return risposta(testo, [*blocchi, fonte])


def _suggerimenti_panoramica(risposta, utente, carica):
    if not utente or not utente.ha_permesso("clienti.leggi"):
        return risposta("I suggerimenti del cruscotto richiedono accesso alle anagrafiche dello studio.")
    try:
        quadro, _ = carica(refresh=True, allow_stale=False)
    except Exception:
        _LOG.exception("Suggerimenti Panoramica non disponibili")
        return risposta("I suggerimenti della Panoramica sono temporaneamente indisponibili.")
    if quadro.get("status") == "errore":
        return risposta("I suggerimenti della Panoramica sono temporaneamente indisponibili.")
    azioni = {
        "Verifica le azioni urgenti prima di aggiornare agenda e fascicoli.": (
            ("agenda.leggi", "scadenziario.leggi", "fascicoli.leggi"),
            "Mostra la scheda Azioni urgenti di oggi della Panoramica",
        ),
        "Completa le anagrafiche mancanti per evitare blocchi in preventivi, incarichi e atti.": (
            (), "Mostra le anagrafiche da completare in Panoramica",
        ),
        "Genera o firma i conferimenti incarico collegati ai preventivi pronti.": (
            ("fatturazione.leggi",), "Mostra la scheda Conferimenti mancanti in Panoramica",
        ),
        "Apri i fascicoli con priorità alta e controlla scadenze, udienze e documenti recenti.": (
            ("fascicoli.leggi", "scadenziario.leggi", "agenda.leggi"),
            "Mostra la scheda Fascicoli prioritari in Panoramica",
        ),
    }
    elementi = []
    for testo in quadro.get("lex_suggestions") or ():
        azione = azioni.get(testo)
        if azione and all(utente.ha_permesso(permesso) for permesso in azione[0]):
            elementi.append({"label": testo, "prompt": azione[1]})
    if not elementi:
        return risposta("Nessun suggerimento della Panoramica disponibile per il tuo profilo.")
    return risposta("Suggerimenti Lex della Panoramica.", [
        {"type": "actions", "title": "Suggerimenti dal cruscotto", "items": elementi},
    ])


def _anagrafiche_panoramica(risposta, utente, carica):
    if not utente or not utente.ha_permesso("clienti.leggi"):
        return risposta("Il profilo attivo non consente di consultare il riepilogo delle anagrafiche.")
    try:
        quadro, _ = carica(refresh=True, allow_stale=False)
    except Exception:
        _LOG.exception("Riepilogo anagrafiche non disponibile")
        return risposta("Il riepilogo delle anagrafiche è temporaneamente indisponibile.")
    riepilogo = quadro.get("incomplete_registry") or {}
    degradate = set(quadro.get("degraded_sources") or ())
    if quadro.get("status") == "errore" or not riepilogo:
        return risposta("Il riepilogo delle anagrafiche è temporaneamente indisponibile.")
    fonti = {"Clienti": "Anagrafica clienti", "Soggetti": "Soggetti"}
    parziale = degradate.intersection(fonti.values())
    campi = [
        {"label": riga["label"], "value": "Dato non disponibile" if fonti.get(riga["label"]) in degradate else str(riga["count"])}
        for riga in riepilogo["items"] if riga["label"] in fonti
    ]
    if not parziale:
        campi[:0] = [
            {"label": "Completate", "value": f"{riepilogo['percent']}%"},
            {"label": "Da completare", "value": str(riepilogo["totalMissing"])},
        ]
    return risposta(
        "Anagrafiche da completare in Panoramica." if not parziale else
        "Il riepilogo delle anagrafiche è parziale. I totali richiedono entrambe le fonti.",
        [{"type": "client_card", "title": "Anagrafiche ancora da completare", "fields": campi}, {
            "type": "actions", "title": "Registri", "items": [
                {"label": "Apri Clienti", "href": "/clienti"}, {"label": "Apri Soggetti", "href": "/soggetti"},
            ],
        }],
    )


def _economico_panoramica(risposta, utente, carica):
    from web.services.clienti_visibilita import accesso_globale_clienti

    if not utente or not accesso_globale_clienti():
        return risposta("Il riepilogo economico del cruscotto richiede accesso ai dati dell’intero studio.")
    ammessi = {
        etichetta: (sorgente, href)
        for etichetta, (permesso, sorgente, href) in _ECONOMICO_FONTI.items()
        if utente.ha_permesso(permesso)
        and (sorgente != "Timesheet" or utente.ha_permesso("fascicoli.leggi"))
    }
    if not ammessi:
        return risposta("Il profilo attivo non consente di consultare gli indicatori economici.")
    try:
        quadro, _ = carica(refresh=True, allow_stale=False)
    except Exception:
        _LOG.exception("Riepilogo economico non disponibile")
        return risposta("Il riepilogo economico è temporaneamente indisponibile.")
    if quadro.get("status") == "errore":
        return risposta("Il riepilogo economico è temporaneamente indisponibile.")

    degradate = set(quadro.get("degraded_sources") or ())
    blocchi = []
    for riga in quadro.get("economic") or ():
        etichetta = riga.get("label")
        if etichetta not in ammessi:
            continue
        sorgente, href = ammessi[etichetta]
        valore = riga.get("value") if sorgente not in degradate else None
        campi = [{"label": "Valore", "value": valore or "Dato non disponibile"}]
        if valore and riga.get("note"):
            campi.append({"label": "Dettaglio", "value": riga["note"]})
        blocchi.append({"type": "client_card", "title": etichetta, "fields": campi, "url": href})
    if not blocchi:
        return risposta("Il riepilogo economico non ha restituito indicatori consultabili.")
    return risposta("Riepilogo economico di Panoramica.", blocchi)


def _distribuzione_panoramica(risposta, utente, carica):
    from web.services.clienti_visibilita import accesso_globale_clienti

    if not utente or not all(utente.ha_permesso(p) for p in ("scadenziario.leggi", "fascicoli.leggi")):
        return risposta("Il profilo attivo non consente di consultare la distribuzione delle scadenze.")
    if not accesso_globale_clienti():
        return risposta("La distribuzione del cruscotto richiede accesso alle scadenze di tutto lo studio.")
    fonte = {"type": "actions", "title": "Fonte", "items": [
        {"label": "Apri Panoramica", "href": "/"},
        {"label": "Apri Scadenziario", "href": "/scadenziario"},
    ]}
    try:
        quadro, _ = carica(refresh=True, allow_stale=False)
    except Exception:
        _LOG.exception("Distribuzione delle scadenze non disponibile")
        return risposta("La distribuzione delle scadenze è temporaneamente indisponibile.", [fonte])
    righe = quadro.get("deadline_distribution") or []
    degradate = {str(fonte).casefold() for fonte in quadro.get("degraded_sources") or ()}
    if not righe or quadro.get("status") == "errore" or "scadenziario" in degradate:
        return risposta("La distribuzione delle scadenze è temporaneamente indisponibile.", [fonte])

    blocco = {
        "type": "client_card",
        "title": "Distribuzione delle scadenze",
        "fields": [{"label": riga["label"], "value": f"{riga['percent']}%"} for riga in righe],
    }
    totale = sum(riga["count"] for riga in righe)
    return risposta(f"Scadenze aperte in Panoramica: {totale}.", [blocco, fonte])


_INDICATORI = (
    ("todayAppointments", "Appuntamenti di oggi", ("agenda.leggi", "clienti.leggi"), ("Agenda",), "/agenda"),
    ("urgentDeadlines", "Scadenze urgenti", ("scadenziario.leggi", "clienti.leggi"), ("Scadenziario",), "/scadenziario?vista=imminenti"),
    ("openMatters", "Fascicoli attivi", ("fascicoli.leggi", "clienti.leggi"), ("Fascicoli",), "/fascicoli"),
    ("pecUnread", "PEC da esaminare", ("messaggi.leggi",), ("Casella PEC", "Pec presidio"), "/email/"),
    ("clientMessages", "Messaggi dei clienti", ("messaggi.leggi",), ("Messaggi",), "/messaggi"),
    ("unpaidAmount", "Parcelle da incassare", ("fatturazione.leggi", "clienti.leggi"), ("Fatturazione",), "/incassi-pagamenti"),
    ("expiringQuotes", "Preventivi in scadenza", ("fatturazione.leggi", "clienti.leggi"), ("Preventivi",), "/preventivi"),
    ("missingAssignments", "Conferimenti mancanti", ("fascicoli.leggi", "clienti.leggi", "fatturazione.leggi"),
     ("Anagrafica clienti", "Preventivi", "Fascicoli"), "/preventivi"),
)


def panoramica_http_payload(question: str) -> dict | None:
    coda = _CODA.fullmatch(question)
    scheda = _SCHEDA.fullmatch(question)
    distribuzione = _DISTRIBUZIONE.fullmatch(question)
    economico = _ECONOMICO.fullmatch(question)
    anagrafiche = _ANAGRAFICHE.fullmatch(question)
    suggerimenti = _SUGGERIMENTI.fullmatch(question)
    if not (coda or scheda or distribuzione or economico or anagrafiche or suggerimenti or _RICHIESTA.fullmatch(question)):
        return None

    from flask import g
    from pct.formatting import format_datetime_it
    from web.blueprints.api_v1_react import dashboard_payload_for_request

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="panoramica_studio")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Panoramica IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if suggerimenti:
        return _suggerimenti_panoramica(risposta, utente, dashboard_payload_for_request)
    if anagrafiche:
        return _anagrafiche_panoramica(risposta, utente, dashboard_payload_for_request)
    if economico:
        return _economico_panoramica(risposta, utente, dashboard_payload_for_request)
    if distribuzione:
        return _distribuzione_panoramica(risposta, utente, dashboard_payload_for_request)
    richiesta = coda or scheda
    if richiesta:
        sezione = _SCHEDE[scheda["scheda"].casefold()] if scheda else None
        return _voci_panoramica(risposta, utente, (richiesta["id"] or "").casefold(), dashboard_payload_for_request, sezione)
    ammessi = [indicatore for indicatore in _INDICATORI if utente and all(utente.ha_permesso(p) for p in indicatore[2])]
    if not ammessi:
        return risposta("Il profilo attivo non consente di consultare gli indicatori complessivi della Panoramica.")
    try:
        quadro, _ = dashboard_payload_for_request()
    except Exception:
        _LOG.exception("Panoramica non disponibile")
        return risposta("La Panoramica non ha restituito i suoi indicatori.")
    if quadro.get("status") == "errore":
        return risposta("La Panoramica non ha restituito i suoi indicatori.")

    statistiche = quadro.get("stats") or {}
    degradate = set(quadro.get("degraded_sources") or ())
    blocchi = []
    mancanti = set()
    for chiave, etichetta, _, sorgenti, href in ammessi:
        indisponibili = degradate.intersection(sorgenti)
        mancanti.update(indisponibili)
        valore = statistiche.get(chiave)
        stato = "Dato non disponibile" if indisponibili or valore is None else str(valore)
        blocchi.append({
            "type": "client_card", "title": etichetta, "fields": [{"label": "Valore", "value": stato}], "url": href,
        })
    testo = "Indicatori della Panoramica disponibili per il tuo profilo."
    generato = format_datetime_it(quadro.get("generated_at_rome"))
    if generato:
        testo += f" Aggiornamento del quadro {generato}."
    if quadro.get("cache", {}).get("stale"):
        testo += " Questi valori provengono dall’ultimo quadro disponibile, in attesa di aggiornamento."
    if mancanti:
        testo += f" Fonti non disponibili: {', '.join(sorted(mancanti))}."
    fonte = {"type": "actions", "title": "Fonte", "items": [{"label": "Apri Panoramica", "href": "/"}]}
    return risposta(testo, [*blocchi, fonte])
