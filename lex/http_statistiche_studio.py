"""Consultazione delle statistiche native dello studio."""
from __future__ import annotations

import re

from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_RICHIESTA = re.compile(
    r"(?:mostra(?:mi)?|consulta|leggi) (?:le )?statistiche dello studio(?: (.+?))?[.!?]?", re.I,
)
_SEZIONI = {
    "fascicoli per tipo": ("fascicoli_tipo", ("fascicoli.leggi",)),
    "fascicoli per stato": ("fascicoli_stato", ("fascicoli.leggi",)),
    "scadenze per priorità": ("scadenze_priorita", ("scadenziario.leggi",)),
    "appuntamenti per tipo": ("agenda_tipo", ("agenda.leggi",)),
    "comunicazioni per canale": ("comunicazioni", ("messaggi.leggi",)),
    "preventivi per stato": ("preventivi_stato", ("fatturazione.leggi",)),
    "incarichi per stato": ("incarichi_stato", ("fatturazione.leggi",)),
    "timesheet per stato": ("timesheet_stato", ("agenda.leggi",)),
    "fatturato mensile": ("fatturato_mensile", ("fatturazione.leggi",)),
    "trend depositi": ("depositi_trend", ("telematico.leggi", "fascicoli.leggi")),
}

_TOTALI = {
    "clienti.leggi": ("Clienti", {"clienti"}),
    "fascicoli.leggi": ("Fascicoli", {
        "fascicoli", "fascicoli_archivio", "fascicoli_attivi", "fascicoli_aperti",
        "fascicoli_sospesi", "durata_media", "tasso_chiusura",
    }),
    "scadenziario.leggi": ("Scadenze", {"scadenze", "scadenze_aperte", "scadenze_completate"}),
    "messaggi.leggi": ("Comunicazioni", {"pec", "email", "messaggi"}),
    "fatturazione.leggi": ("Fatturazione e incarichi", {"parcelle", "preventivi", "conferimenti"}),
    "agenda.leggi": ("Ore lavorate", {"timesheet"}),
}

_INDICATORI = {
    "clienti": "clienti.leggi",
    "fascicoli": "fascicoli.leggi",
    "scadenze": "scadenziario.leggi",
    "agenda": "agenda.leggi",
    "incassi": "fatturazione.leggi",
    "produttivita": "scadenziario.leggi",
}

_RECORD_INDICATORE = {
    "fascicoli": {"fascicoli_attivi", "fascicoli_aperti", "fascicoli_sospesi"},
    "scadenze": {"scadenze_aperte"},
    "produttivita": {"scadenze_completate"},
}

_ESPORTAZIONI = {
    "clienti_csv": ("clienti.leggi",),
    "fascicoli_csv": ("fascicoli.leggi", "clienti.leggi", "fatturazione.leggi"),
    "agenda_ics": ("agenda.leggi",),
    "scadenziario_ics": ("scadenziario.leggi",),
}


def statistiche_studio_http_payload(question: str) -> dict | None:
    richiesta = _RICHIESTA.fullmatch(question.strip())
    if not richiesta:
        return None

    from flask import current_app, g
    from pct.template_atti_lex_service import normalize_text
    from web.blueprints.api_v1_react import statistiche_page

    def risposta(testo, blocchi=None):
        payload = direct_answer_payload(question, testo, query_type="statistiche_studio")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Statistiche IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("admin.leggi"):
        return risposta("Il profilo attivo non consente di consultare le statistiche dello studio.")
    consentite = {nome: codice for nome, (codice, permessi) in _SEZIONI.items()
                 if all(utente.ha_permesso(permesso) for permesso in permessi)}
    fonte = {"type": "actions", "items": [{"label": "Apri Statistiche", "href": "/statistiche/"}]}
    nome = (richiesta[1] or "").casefold()
    ricerca = nome.removeprefix("cerca ").strip(' “„”«»"') if nome.startswith("cerca ") else ""
    indicatore = normalize_text(nome.removeprefix("indicatore ")) if nome.startswith("indicatore ") else ""
    if indicatore and (indicatore not in _INDICATORI or not utente.ha_permesso(_INDICATORI[indicatore])):
        return risposta("L’indicatore richiesto non è disponibile per il profilo attivo.", [fonte])
    if not nome:
        fonte["items"].extend([
            {"label": "Riepilogo", "prompt": "Mostra le statistiche dello studio riepilogo"},
            {"label": "Indicatori", "prompt": "Mostra le statistiche dello studio indicatori"},
            {"label": "Esportazioni", "prompt": "Mostra le statistiche dello studio esportazioni"},
        ])
        fonte["items"].extend({"label": sezione.capitalize(), "prompt": f"Mostra le statistiche dello studio {sezione}"}
                              for sezione in consentite)
        return risposta("Scegli una statistica dello studio.", [fonte])
    if nome not in {"riepilogo", "indicatori", "esportazioni"} and nome not in consentite and not ricerca and not indicatore:
        return risposta("La sezione richiesta non è disponibile per il profilo attivo.", [fonte])
    esito = current_app.make_response(statistiche_page())
    dati = esito.get_json() or {}
    if esito.status_code != 200 or dati.get("source") != "repository_reali":
        return risposta("Le statistiche richieste sono temporaneamente indisponibili.", [fonte])
    avviso = " Alcune fonti del pannello non sono disponibili." if dati.get("warnings") else ""
    if ricerca:
        schede = _cerca_riepiloghi(dati, utente, set(consentite.values()), ricerca)
        testo = f"Riepiloghi corrispondenti: {len(schede)}." if schede else "Nessun riepilogo corrisponde alla ricerca."
        return risposta(testo + avviso, [*schede, fonte])
    if nome == "indicatori" or indicatore:
        schede = _schede_indicatori(dati, utente, indicatore)
        if indicatore and schede:
            ids = _RECORD_INDICATORE.get(indicatore, set())
            campi = [(voce["label"], voce["value"]) for voce in dati.get("records", []) if voce["id"] in ids]
            if campi:
                schede.append(_scheda("Dati dell’indicatore", campi))
        testo = "Indicatori del pannello Statistiche." if schede else "Nessun indicatore disponibile per il profilo attivo."
        return risposta(testo + avviso, [*schede, fonte])
    if nome == "esportazioni":
        azioni = []
        for voce in dati["actions"]:
            permessi = _ESPORTAZIONI.get(voce["id"])
            if permessi and all(utente.ha_permesso(permesso) for permesso in permessi):
                azioni.append({"label": voce["label"], "href": voce["href"]})
        if not azioni:
            return risposta("Nessuna esportazione disponibile per il profilo attivo.", [fonte])
        return risposta("Esportazioni disponibili nel pannello Statistiche.", [{"type": "actions", "items": azioni}, fonte])
    if nome == "riepilogo":
        schede = []
        for permesso, (titolo, codici) in _TOTALI.items():
            if utente.ha_permesso(permesso):
                campi = [(voce["label"], voce["value"]) for voce in dati["records"] if voce["id"] in codici]
                if campi:
                    schede.append(_scheda(titolo, campi))
        testo = "Riepilogo delle statistiche dello studio." if schede else "Nessun indicatore disponibile per il profilo attivo."
        return risposta(testo + avviso, [*schede, fonte])
    sezioni = dati.get("sections", [])
    sezione = next((voce for voce in sezioni if voce["id"] == consentite[nome]), None)
    if sezione is None:
        return risposta("Le statistiche richieste sono temporaneamente indisponibili.", [fonte])
    scheda = _scheda(sezione["title"], [(voce["label"], _valore_voce(sezione["id"], voce)) for voce in sezione["items"]])
    testo = sezione["title"] if sezione["items"] else sezione["emptyMessage"]
    return risposta(testo + avviso, [scheda, fonte])

def _valore_voce(sezione: str, voce: dict) -> int | str:
    if sezione == "fatturato_mensile":
        from pct.formatting import format_euro_it

        return f"Fatturato {format_euro_it(voce['value'])} · Incassato {format_euro_it(voce['secondaryValue'])}"
    if sezione == "depositi_trend":
        return f"Depositi {voce['value']} · Accettati {voce['secondaryValue']} · {voce['note']}"
    return voce["value"]


def _schede_indicatori(dati: dict, utente, selezione: str = "") -> list[dict]:
    from pct.formatting import format_euro_it

    schede = []
    for voce in dati["metrics"]:
        codice = voce["id"]
        permesso = _INDICATORI.get(codice)
        if not permesso or not utente.ha_permesso(permesso) or (selezione and codice != selezione):
            continue
        valore = voce["value"]
        if codice == "incassi" and isinstance(valore, (int, float)):
            valore = format_euro_it(valore)
        scheda = _scheda(voce["label"], [("Valore", valore), ("Dettaglio", voce["note"])])
        if not selezione:
            scheda["actions"] = [{"label": "Dettaglio indicatore",
                                 "prompt": f"Mostra le statistiche dello studio indicatore {codice}"}]
        schede.append(scheda)
        for sezione in dati.get("metricSections", {}).get(codice, []):
            campi = [(riga["label"], riga["value"]) for riga in sezione["items"]]
            schede.append(_scheda(sezione["title"], campi or [("Stato", sezione["emptyMessage"])]))
    return schede


def _cerca_riepiloghi(dati: dict, utente, sezioni_consentite: set[str], ricerca: str) -> list[dict]:
    schede = []
    for sezione in dati.get("sections", []):
        if sezione["id"] not in sezioni_consentite:
            continue
        campi = [(voce["label"], _valore_voce(sezione["id"], voce)) for voce in sezione["items"]
                 if ricerca in f"{sezione['title']} {voce['label']} {voce.get('note', '')}".casefold()]
        if campi:
            schede.append(_scheda(sezione["title"], campi))
    ids = {codice for permesso, (_, codici) in _TOTALI.items() if utente.ha_permesso(permesso) for codice in codici}
    campi = [(voce["label"], voce["value"]) for voce in dati.get("records", [])
             if voce["id"] in ids and ricerca in f"{voce['label']} {voce.get('note', '')}".casefold()]
    if campi:
        schede.append(_scheda("Indicatori del registro", campi))
    return schede
