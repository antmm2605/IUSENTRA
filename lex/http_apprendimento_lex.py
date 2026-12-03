"""Consultazione della pagina Cosa sta imparando Lex."""

import re
from urllib.parse import urlsplit

from .formatting.ui_payloads import direct_answer_payload


_RICHIESTA = re.compile(
    r"(?:cosa sta imparando Lex|(?:mostra(?:mi)?|elenca) "
    r"(?:(le proposte di apprendimento di Lex)|(le fonti lette da Lex)|(lo stato dell['’]apprendimento di Lex)))[.!?]?",
    re.I,
)


def apprendimento_lex_http_payload(question: str) -> dict | None:
    match = _RICHIESTA.fullmatch(question.strip())
    if not match:
        return None

    from flask import make_response
    from web.blueprints.api_v1_lex_learning import lex_learning_payload

    def risposta(testo: str) -> dict:
        return direct_answer_payload(question, testo, query_type="apprendimento_lex")

    dati = make_response(lex_learning_payload()).get_json(silent=True) or {}
    if not dati.get("ok"):
        return risposta(dati.get("message") or "L’apprendimento di Lex non è disponibile per il profilo attivo.")
    proposte, fonti, stato = match.groups()
    blocchi = []
    azioni = [{"label": "Apri Cosa sta imparando Lex", "href": "/lex-apprendimento"}]
    if proposte:
        voci = dati["proposte"]
        intestazione = f"Proposte di apprendimento mostrate: {len(voci)}"
        for voce in voci:
            blocchi.append({
                "type": "client_card", "title": voce["titolo"], "subtitle": voce["descrizione"],
                "fields": [
                    {"label": "Tipo", "value": voce["tipo"]},
                    {"label": "Revisione umana", "value": "Sì" if voce["revisione_umana"] else "No"},
                ],
            })
    elif fonti:
        letture = dati["letture"]
        intestazione = f"Letture recenti mostrate: {len(letture)}"
        for voce in letture:
            scheda = {
                "type": "client_card", "title": voce["titolo"], "fields": [
                    {"label": label, "value": str(voce[key])} for label, key in (
                        ("Fonte", "fonte"), ("Materia", "area"), ("Stato", "stato"),
                        ("Citazioni rilevate", "citazioni"), ("Letta il", "letto_il"),
                    ) if key in voce and voce[key] is not None and voce[key] != ""
                ],
            }
            url = voce.get("url") or ""
            try:
                fonte = urlsplit(url)
                if fonte.scheme in {"http", "https"} and fonte.hostname and not fonte.username and not fonte.password:
                    scheda["url"] = url
            except ValueError:
                pass
            blocchi.append(scheda)
    else:
        job = dati["job_notturno"]
        ultimo = job.get("ultimo_giro") or {}
        intestazione = "Stato dell’apprendimento di Lex" if stato else "Cosa sta imparando Lex"
        blocchi.append({
            "type": "client_card", "title": "Ciclo di apprendimento", "fields": [
                {"label": label, "value": valore} for label, valore in (
                    ("Archivio presente", "Sì" if dati["memoria_presente"] else "No"),
                    ("Stato", job.get("stato")), ("Pianificazione", job.get("pianificazione")),
                    ("Ultimo esito", ultimo.get("esito")), ("Ultimo ciclo", ultimo.get("data")),
                    ("Messaggio", ultimo.get("messaggio")),
                ) if valore
            ],
        })
        azioni.extend([
            {"label": "Proposte di apprendimento", "prompt": "Mostra le proposte di apprendimento di Lex"},
            {"label": "Fonti lette", "prompt": "Mostra le fonti lette da Lex"},
        ])
        if job.get("console_visibile") and job.get("console"):
            azioni.append({"label": "Apri Pianificazioni", "href": job["console"]})
    blocchi.append({"type": "actions", "title": "Apprendimento Lex", "items": azioni})
    payload = risposta(f"{intestazione}.")
    payload["lex_unified_chat"] = {"engine": "Apprendimento Lex", "renderer_blocks": blocchi}
    return payload
