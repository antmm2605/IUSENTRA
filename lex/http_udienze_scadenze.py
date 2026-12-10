"""Consultazione di udienze, appuntamenti e scadenze del singolo fascicolo."""
from __future__ import annotations

import re
import unicodedata
from datetime import date
from urllib.parse import quote

from .fascicolo_accesso import agenda_visibile_del_fascicolo, fascicoli_per_riferimento

_RICHIESTA = re.compile(
    r"\s*(?:elenca(?:mi)?|mostra(?:mi)?|leggi|quali sono)\s+(?:(?:le|gli|i)\s+|l['’])?"
    r"(udienze e scadenze|udienze|appuntamenti|scadenze|termini)\s+(?:del fascicolo|della pratica)"
    r"(?:\s+(?!pagina\s+[1-9]\d{0,4}\s*[.!?]?\s*$)(.+?))?"
    r"(?:\s+pagina ([1-9]\d{0,4}))?\s*[.!?]?\s*$",
    re.I,
)
_PER_PAGINA = 8


def _giorno(voce: dict) -> str:
    if iso := voce.get("dateIso"):
        return iso[:10]
    parti = re.match(r"(\d{2})/(\d{2})/(\d{4})", voce.get("date", ""))
    return f"{parti[3]}-{parti[2]}-{parti[1]}" if parti else ""


def _titolo_normalizzato(titolo: str) -> str:
    testo = unicodedata.normalize("NFD", titolo.lower())
    testo = "".join(carattere for carattere in testo if not unicodedata.combining(carattere))
    return re.sub(r"[^a-z0-9]+", " ", testo).strip()


def _voci_agenda_fascicolo(scadenze: list[dict], appuntamenti: list[dict], oggi: str) -> list[tuple[str, dict]]:
    """Stesse precedenze e ordine della vista Agenda del fascicolo."""
    id_scadenze = {voce["id"] for voce in scadenze}
    sostituiti = {voce.get("replacesAppointmentId") for voce in scadenze}
    scadenze = [voce for voce in scadenze if voce.get("representedByDeadlineId") not in id_scadenze]
    appuntamenti = [voce for voce in appuntamenti if voce["id"] not in sostituiti]

    def chiave(voce: dict) -> tuple[str, str]:
        return _giorno(voce), _titolo_normalizzato(voce["title"])

    def udienza(voce: dict, campo: str) -> bool:
        return "udienz" in _titolo_normalizzato(f"{voce['title']} {voce.get(campo) or voce.get('type', '')}")

    perentorie = {chiave(voce) for voce in scadenze if voce["peremptory"] and _giorno(voce)}
    date_udienze = {_giorno(voce) for voce in appuntamenti if udienza(voce, "type")}
    agenda = {chiave(voce) for voce in appuntamenti}
    voci = [("Scadenza", voce) for voce in scadenze if (
        voce["peremptory"] or not _giorno(voce)
        or (chiave(voce) not in agenda and not (udienza(voce, "priority") and _giorno(voce) in date_udienze))
    )]
    voci.extend(
        ("Udienza" if udienza(voce, "type") else "Appuntamento", voce)
        for voce in appuntamenti if chiave(voce) not in perentorie
    )
    prossime = [coppia for coppia in voci if not _giorno(coppia[1]) or _giorno(coppia[1]) >= oggi]
    passate = [coppia for coppia in voci if _giorno(coppia[1]) and _giorno(coppia[1]) < oggi]
    return [
        *sorted(prossime, key=lambda coppia: _giorno(coppia[1]) or date.max.isoformat()),
        *sorted(passate, key=lambda coppia: _giorno(coppia[1]), reverse=True),
    ]


def udienze_scadenze_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    match = _RICHIESTA.fullmatch(question)
    if not match:
        return None

    from flask import current_app, g
    from pct.ora_italiana import oggi_roma
    from web.helpers import get_fascicoli, get_scadenziario
    from web.services.react_fascicoli_bridge import _appointments, _deadlines, _enum_value

    richiesta, riferimento, pagina_raw = match.groups()
    richiesta = richiesta.lower()
    if richiesta == "scadenze" and riferimento:
        from .periodo_consultazione import estrai_periodo_con_limiti

        try:
            if estrai_periodo_con_limiti(riferimento, oggi_roma()):
                return None
        except ValueError:
            return None

    from .formatting.ui_payloads import direct_answer_payload

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="udienze_scadenze_fascicolo")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Fascicoli IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fascicoli.leggi"):
        return risposta("Il profilo attivo non consente di consultare il fascicolo.")
    vuole_agenda = richiesta in {"udienze", "appuntamenti", "udienze e scadenze"}
    vuole_termini = richiesta in {"scadenze", "termini", "udienze e scadenze"}
    puo_agenda = utente.ha_permesso("agenda.leggi")
    puo_termini = utente.ha_permesso("scadenziario.leggi")
    if not ((vuole_agenda and puo_agenda) or (vuole_termini and puo_termini)):
        return risposta("Il profilo attivo non consente di consultare le fonti richieste.")
    riferimento = (riferimento or "").strip(' “„”«»"')
    if not riferimento and not fascicolo_id:
        return risposta("Indica il titolo, il numero interno o l’ID del fascicolo.")
    fascicoli = fascicoli_per_riferimento(get_fascicoli(), riferimento, fascicolo_id)
    if not fascicoli:
        return risposta("Non ho trovato un fascicolo visibile con questo riferimento.")
    if len(fascicoli) != 1:
        return risposta("Più fascicoli corrispondono. Indica il numero interno o l’ID del fascicolo.")

    fascicolo = fascicoli[0]
    apps = agenda_visibile_del_fascicolo(fascicolo, utente) if vuole_agenda else None
    scadenze = []
    avvisi = []
    if vuole_agenda and apps is None:
        avvisi.append("Agenda non disponibile con il profilo attivo o in questa richiesta.")
    if vuole_termini and puo_termini:
        try:
            runtime = current_app.extensions.get("core_runtime") or {}
            carica = runtime.get("get_scadenze_del_fascicolo")
            termini = carica(fascicolo.id) if callable(carica) else get_scadenziario().tutte(id_fascicolo=fascicolo.id, solo_aperte=False)
            attivi = [
                termine for termine in termini
                if _enum_value(getattr(termine, "stato", "")).upper() not in {"ANNULLATO", "COMPLETATO"}
            ]
            scadenze = _deadlines(attivi, appuntamenti=apps or (), documenti=fascicolo.documenti or ())
        except Exception:
            current_app.logger.exception("Lettura delle scadenze del fascicolo tramite Lex non riuscita")
            avvisi.append("Scadenziario non disponibile in questa richiesta.")
    elif vuole_termini:
        avvisi.append("Il profilo attivo non consente di consultare lo Scadenziario.")

    voci = _voci_agenda_fascicolo(scadenze, _appointments(apps or ()), oggi_roma().isoformat())
    if richiesta == "udienze":
        voci = [coppia for coppia in voci if coppia[0] == "Udienza"]

    fonte = {"type": "actions", "title": "Fonte", "items": [{
        "label": "Apri Udienze e scadenze del fascicolo",
        "href": f"/fascicoli/{quote(str(fascicolo.id), safe='')}#udienze",
    }]}
    avviso = " " + " ".join(avvisi) if avvisi else ""
    if not voci:
        return risposta("Nessuna voce trovata nelle fonti consultabili." + avviso, [fonte])
    pagina = int(pagina_raw or 1)
    totale = (len(voci) + _PER_PAGINA - 1) // _PER_PAGINA
    if pagina > totale:
        disponibilita = "una sola pagina" if totale == 1 else f"{totale} pagine"
        return risposta(f"Le voci sono disponibili in {disponibilita}." + avviso, [fonte])
    primo = (pagina - 1) * _PER_PAGINA
    blocchi = []
    collegamenti = []
    for categoria, voce in voci[primo:primo + _PER_PAGINA]:
        campi = [{"label": label, "value": voce[key]} for key, label in (
            ("date", "Data"), ("time", "Ora"), ("writtenHearingTime", "Ora del termine scritto"),
            ("type", "Tipo"), ("status", "Stato"), ("priority", "Priorità"), ("court", "Ufficio"),
            ("place", "Luogo"), ("notes", "Note"),
        ) if voce.get(key)]
        if voce.get("peremptory"):
            campi.append({"label": "Termine", "value": "Perentorio"})
        blocchi.append({"type": "client_card", "title": voce["title"], "subtitle": categoria, "fields": campi})
        if voce.get("href"):
            collegamenti.append({"label": f"Apri · {voce['title']}", "href": voce["href"]})
    if collegamenti:
        blocchi.append({"type": "actions", "title": "Voci del fascicolo", "items": collegamenti})
    testo = f"Voci trovate {len(voci)} per «{fascicolo.titolo}». Pagina {pagina} di {totale}."
    if pagina < totale:
        testo += f" Per continuare, ripeti la richiesta con «pagina {pagina + 1}»."
    return risposta(testo + avviso, [*blocchi, fonte])
