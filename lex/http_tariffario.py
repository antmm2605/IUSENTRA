"""Consultazione e calcolo tramite il tariffario nativo dello studio."""
from __future__ import annotations

import re
from urllib.parse import parse_qsl, urlencode, urlsplit

from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload

_VOCE = re.compile(
    r"\s*(?:leggi|mostra(?:mi)?|consulta|apri)\s+(?:la )?(?:voce|regola|profilo)\s+"
    r"(?:del )?tariffari[oa]\s+(?:codice\s+)?([a-z0-9_.-]+)\s*[?!]?\s*$",
    re.I,
)
_CALCOLO = re.compile(
    r"\s*calcola(?:mi)?\s+(?:il )?(?:tariffario|compenso(?: forense)?)\s+"
    r"(?:per (?:la )?materia |per )?(.+?)\s+(?:grado|presso)\s+(.+?)"
    r"\s+(?:con )?valore(?: della pratica)?\s+(?:di )?(?:€\s*)?"
    r"([0-9]{1,9}(?:[.,][0-9]{1,2})?|[0-9]{1,3}(?:\.[0-9]{3}){1,2}(?:,[0-9]{1,2})?|indeterminabile)"
    r"\s*(?:euro|€)?(?:\s+per il cliente (.+?)(?:\s+nel fascicolo (.+?))?)?\s*[?!]?\s*$",
    re.I,
)


def tariffario_http_payload(question: str) -> dict | None:
    voce = _VOCE.fullmatch(question)
    calcolo = _CALCOLO.fullmatch(question)
    if not voce and not calcolo:
        return None

    from flask import g
    from pct.tariffario import parse_numero_locale
    from pct.tariffario_catalogo import grade_catalog_by_materia
    from pct.template_atti_lex_service import clienti_per_riferimento, normalize_text
    from web.helpers import get_clienti, get_fascicoli, get_normative_tables
    from web.services.clienti_visibilita import loader_clienti_visibili
    from web.services.react_tariffario_bridge import build_react_tariffario_detail_payload, calculate_react_tariffario

    def risposta(testo: str, blocchi: list[dict] | None = None, href: str = "/tariffario") -> dict:
        payload = direct_answer_payload(question, testo, query_type="tariffario_voce" if voce else "tariffario_calcolo")
        if blocchi is not None:
            payload["lex_unified_chat"] = {"engine": "Tariffario IUSENTRA", "renderer_blocks": [
                *blocchi, {"type": "actions", "items": [{"label": "Apri il Tariffario", "href": href}]},
            ]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fatturazione.leggi"):
        return risposta("Il profilo attivo non consente di consultare il Tariffario.")

    if voce:
        dati, status = build_react_tariffario_detail_payload(get_normative_tables=get_normative_tables, id_voce=voce[1])
        if status != 200:
            return risposta(dati["message"], [])
        item = dati["item"]
        meta = item["metadata"]
        params = {chiave: meta[campo] for chiave, campo in (("materia", "matter"), ("grado", "grade")) if meta[campo]}
        href = "/tariffario?" + urlencode(params) if params else "/tariffario"
        return risposta(f"Voce tariffaria {item['id']}.", [{
            "type": "client_card", "title": item["title"], "subtitle": item["id"],
            "fields": [{"label": label, "value": meta[key]} for key, label in (
                ("table", "Tabella"), ("matter", "Materia"), ("grade", "Grado"), ("status", "Stato"),
            ) if meta[key]],
        }], href)

    catalogo = grade_catalog_by_materia()
    materie = {normalize_text(label): label for label in catalogo}
    materia = materie.get(normalize_text(calcolo[1]))
    if not materia:
        return risposta("Indica una materia del catalogo, per esempio «Civile di cognizione».", [])
    gradi = {normalize_text(label): label for label in catalogo[materia]}
    grado = gradi.get(normalize_text(calcolo[2]))
    if not grado:
        return risposta(f"Indica un grado di {materia}. " + ", ".join(gradi.values()) + ".", [])
    cliente = None
    fascicolo = None
    if calcolo[4]:
        repository = loader_clienti_visibili(get_clienti)()
        riferimento = normalize_text(calcolo[4].strip(' “„”«»"'))
        candidati = clienti_per_riferimento(repository.tutti(stato=None), riferimento)
        if len(candidati) != 1:
            return risposta("Indica un solo cliente visibile, usando il nome completo, il codice fiscale o l’ID.", [])
        cliente = candidati[0]
    if calcolo[5]:
        if not utente.ha_permesso("fascicoli.leggi"):
            return risposta("Il profilo attivo non consente di consultare il fascicolo.")
        candidati = fascicoli_per_riferimento(get_fascicoli(), calcolo[5].strip(' “„”«»"'))
        candidati = [f for f in candidati if cliente and f.id_cliente == cliente.id]
        if len(candidati) != 1:
            return risposta("Indica un solo fascicolo del cliente, usando l’ID o il RG con l’ufficio giudiziario.", [])
        fascicolo = candidati[0]
    valore = 0.0 if calcolo[3].casefold() == "indeterminabile" else parse_numero_locale(calcolo[3])
    parametri = {"materia": materia, "grado": grado, "valore": str(valore)}
    dati, status = calculate_react_tariffario(get_normative_tables=get_normative_tables, payload=parametri)
    href = "/tariffario?" + urlencode(parametri)
    if status != 200 or not dati.get("result"):
        return risposta("Il motore tariffario non ha completato il calcolo.", [], href)
    risultato = dati["result"]
    livelli = (("minimo", "Minimo"), ("base", "Base"), ("massimo", "Massimo"))
    blocchi = [{
        "type": "client_card", "title": "Compensi calcolati dal Tariffario",
        "subtitle": risultato["tableLabel"] or risultato["ruleLabel"],
        "fields": [
            {"label": "Materia", "value": materia}, {"label": "Grado", "value": grado},
            {"label": "Copertura", "value": risultato["complianceStatus"]},
            *[{"label": label, "value": risultato["rangeTotals"].get(key, "")} for key, label in livelli],
        ],
    }]
    for riga in risultato["table"]["rows"]:
        if riga["kind"] == "total":
            continue
        blocchi.append({
            "type": "client_card", "title": riga["label"],
            "fields": [{"label": label, "value": riga["values"].get(key, "")} for key, label in livelli],
        })
    if utente.ha_permesso("fatturazione.scrivi"):
        azioni = []
        for chiave, percorso, label in (
            ("preventivo", "/preventivi/wizard", "Prepara il preventivo"),
            ("parcella", "/fatturazione/nuova", "Prepara la parcella"),
        ):
            destinazione = urlsplit(risultato["actions"].get(chiave, ""))
            if destinazione.scheme or destinazione.netloc or destinazione.path != percorso or not destinazione.query:
                continue
            query = dict(parse_qsl(destinazione.query, keep_blank_values=True))
            if cliente:
                query["id_cliente"] = cliente.id
            if fascicolo:
                query["id_fascicolo"] = fascicolo.id
            azioni.append({"label": label, "href": percorso + "?" + urlencode(query)})
        if azioni:
            blocchi.append({"type": "actions", "title": "Documenti dal calcolo", "items": azioni})
    avvisi = [*risultato["warnings"], *(row["message"] for row in dati["warnings"])]
    risposta_testo = f"Calcolo del Tariffario per {materia}, grado {grado}."
    if avvisi:
        risposta_testo += " " + " ".join(dict.fromkeys(avvisi))
    return risposta(risposta_testo, blocchi, href)
