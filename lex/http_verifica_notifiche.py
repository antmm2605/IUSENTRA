"""Verifica documentale delle notifiche catalogate in un fascicolo."""
from __future__ import annotations

import re
from urllib.parse import quote

from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload

_RICHIESTA = re.compile(
    r"(?:verifica|mostra(?:mi)?|controlla) (?:gli obblighi di notifica|la verifica (?:documentale )?delle notifiche)"
    r" del fascicolo(?:\s+(.+?))?(?:\s*;\s*atto id ([a-z0-9][a-z0-9_-]{0,127}))?[.?!]?", re.I,
)


_CATALOGO = re.compile(
    r"(?:consulta|mostra(?:mi)?|cerca nel) (?:il )?catalogo (?:documentale )?delle notifiche"
    r"(?: cerca (.+?))?(?: pagina ([1-9]\d{0,4}))?[.?!]?", re.I,
)


def _azioni_fonti(fonti):
    return [{"label": fonte["titolo"], "href": fonte["reader_url"]}
            for fonte in fonti
            if re.fullmatch(r"/api/v1/ui/controllo-studio/conoscenza-notifiche/fonti/[a-zA-Z0-9_-]+",
                            fonte.get("reader_url", ""))]


def catalogo_notifiche_http_payload(question: str) -> dict | None:
    match = _CATALOGO.fullmatch(question.strip())
    if not match:
        return None

    from flask import g
    from pct.notifiche_conoscenza import consulta

    def risposta(testo, blocchi=()):
        payload = direct_answer_payload(question, testo, query_type="catalogo_notifiche")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Catalogo notifiche IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("fascicoli.leggi", "messaggi.leggi")):
        return risposta("Il profilo attivo non consente di consultare il catalogo delle notifiche.")
    ricerca = (match[1] or "").strip(' “„”«»"')[:240]
    dati = consulta(ricerca, pagina=int(match[2] or 1))
    blocchi = []
    azioni = [{"label": "Apri Priorità dello studio", "href": "/workspace-intelligente"}]
    for scheda in dati["schede"]:
        for correzione in scheda["correzioni"]:
            blocchi.append({
                "type": "client_card", "title": scheda["title"], "subtitle": "Correzione del catalogo",
                "fields": [{"label": "Indicazione verificata", "value": correzione["testo"]}],
                "actions": _azioni_fonti([correzione["fonte"]]),
            })
        blocchi.append({"type": "document_text", "title": scheda["title"],
                       "subtitle": dati["origine"], "text": scheda["research_text"]})
    base = "Consulta il catalogo delle notifiche" + (f" cerca «{ricerca}»" if ricerca else "")
    for etichetta, pagina in (("Pagina precedente", dati["pagina"] - 1), ("Pagina successiva", dati["pagina"] + 1)):
        if 1 <= pagina <= dati["pagine"]:
            azioni.append({"label": etichetta, "prompt": f"{base} pagina {pagina}"})
    blocchi.append({"type": "actions", "title": "Catalogo delle notifiche", "items": azioni})
    return risposta(f"{dati['totale']} schede. Pagina {dati['pagina']} di {dati['pagine']}. {dati['avvertenza']}", blocchi)


def verifica_notifiche_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    match = _RICHIESTA.fullmatch(question.strip())
    if not match:
        return None

    from flask import current_app, g
    from web.helpers import get_fascicoli
    from web.services.verifica_notifiche_runtime import verifica_fascicolo

    def risposta(testo, blocchi=()):
        payload = direct_answer_payload(question, testo, query_type="verifica_notifiche")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Verifica notifiche IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("fascicoli.leggi", "messaggi.leggi")):
        return risposta("Il profilo attivo non consente di consultare la verifica documentale delle notifiche.")
    riferimento = (match[1] or "").strip(' “„”«»"')
    if not riferimento and not fascicolo_id:
        return risposta("Indica il fascicolo, per esempio con l’ID o il R.G. e l’ufficio giudiziario.")
    candidati = fascicoli_per_riferimento(get_fascicoli(), riferimento, fascicolo_id)
    if len(candidati) != 1:
        return risposta("Indica un solo fascicolo visibile, usando l’ID o il R.G. con l’ufficio giudiziario.")
    fascicolo = candidati[0]
    documento_id = match[2]
    if documento_id and all(str(doc.id) != documento_id for doc in fascicolo.documenti):
        return risposta("L’atto indicato non è disponibile nel fascicolo.")
    try:
        verifica = verifica_fascicolo(fascicolo)
    except Exception:
        current_app.logger.exception("Verifica documentale delle notifiche da Lex non disponibile")
        return risposta("La verifica documentale non è disponibile. Riprova.")
    href_fascicolo = f"/fascicoli/{quote(str(fascicolo.id), safe='')}"
    documenti = {doc["id"]: doc["nome"] for doc in verifica["documenti"]}
    blocchi = []
    for obbligo in verifica["obblighi"]:
        if documento_id and str(obbligo["documentoId"]) != documento_id:
            continue
        mancanti = dict.fromkeys(dato["descrizione"] for dato in obbligo.get("dati_mancanti", [])
                                if dato.get("descrizione"))
        calcoli = [
            " · ".join(testo for testo in (
                calcolo.get("formula"), calcolo.get("explanation"),
                "Verifica la destinazione Italia o estero" if calcolo.get("destinazione_da_verificare") else "",
            ) if testo)
            for calcolo in obbligo.get("calcoli", [])
        ]
        campi = [
            ("Stato", obbligo.get("stato")), ("Motivo", obbligo.get("motivo")),
            ("Data atto", obbligo.get("dataAtto")), ("Termine proposto", obbligo.get("scadenza")),
            ("Regola", obbligo.get("formula")), ("Natura", obbligo.get("natura")),
            ("Destinatari", " | ".join(" · ".join(d[k] for k in ("nome", "presso", "fonte") if d.get(k))
                                       for d in obbligo.get("destinatari", []))),
            ("Dati da verificare", " | ".join(mancanti)),
            ("Computo", " | ".join(calcoli)),
            ("Fonti indicate", " · ".join(obbligo.get("fonti") or [])),
            ("Avvertenze", obbligo.get("avvertenze")),
            ("Dopo la notifica", obbligo.get("dopo")),
            ("Verifiche", " ".join(obbligo.get("verifiche") or [])),
        ]
        href = f"{href_fascicolo}/documenti/{quote(str(obbligo['documentoId']), safe='')}/visualizza"
        fonti = _azioni_fonti(obbligo.get("fonti_verificate", []))
        for prova in dict.fromkeys(obbligo.get("prove_documenti") or []):
            if prova in documenti:
                fonti.append({"label": f"Apri prova · {documenti[prova]}",
                              "href": f"{href_fascicolo}/documenti/{quote(prova, safe='')}/visualizza"})
        blocchi.append({
            "type": "client_card", "title": obbligo.get("documento") or obbligo["documentoId"],
            "subtitle": obbligo.get("etichetta", ""), "url": href, "actions": fonti,
            "fields": [{"label": label, "value": valore} for label, valore in campi if valore],
        })
    messaggio = verifica["message"]
    if documento_id and not blocchi:
        messaggio = "La verifica documentale non ha rilevato obblighi per l’atto indicato. Controlla l’originale e il provvedimento."
    azioni = [{"label": "Apri il fascicolo", "href": href_fascicolo}]
    if documento_id:
        azioni.append({"label": "Leggi i dati verificati salvati per l’atto",
                       "prompt": f"Leggi i dati verificati delle notifiche del fascicolo id {fascicolo.id} atto id {documento_id}"})
    blocchi.append({"type": "actions", "title": fascicolo.titolo, "items": azioni})
    return risposta(messaggio, blocchi)
