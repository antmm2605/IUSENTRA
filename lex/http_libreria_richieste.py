"""Ricerca e consultazione delle richieste pronte per Lex."""

import re
from urllib.parse import urlencode

from .formatting.ui_payloads import direct_answer_payload


_CERCA = re.compile(
    r'(?:cerca nella libreria delle richieste ("[^"\r\n]+"|“[^”\r\n]+”)|elenca le richieste della libreria)'
    r'(?: area ID ([a-z0-9_-]+))?(?: forma ID ([a-z0-9_-]+))?(?: pagina ([1-9]\d{0,3}))?[.!?]?',
    re.I,
)
_MOSTRA = re.compile(
    r"mostra (?:la )?richiesta pronta ID ([a-z0-9_.:-]+)(?: del fascicolo ID ([a-z0-9_-]+))?[.!?]?",
    re.I,
)
_FILTRI = re.compile(r"(?:mostra|elenca) (?:le )?(aree|forme) della libreria delle richieste[.!?]?", re.I)
_LIMITE = 12


def libreria_richieste_http_payload(question: str) -> dict | None:
    testo = question.strip()
    ricerca = _CERCA.fullmatch(testo)
    dettaglio = _MOSTRA.fullmatch(testo)
    filtri = _FILTRI.fullmatch(testo)
    if not (ricerca or dettaglio or filtri):
        return None

    from flask import make_response
    from web.blueprints.api_v1_prompt_library import get_prompt, list_aree, search_prompts

    from .legal_skills.exceptions import LegalSkillsError

    def risposta(messaggio: str) -> dict:
        return direct_answer_payload(question, messaggio, query_type="libreria_richieste")

    try:
        if filtri:
            esito = list_aree()
        elif dettaglio:
            esito = get_prompt(dettaglio[1], fascicolo_id=dettaglio[2] or "")
        else:
            testo_quotato, area, forma, numero = ricerca.groups()
            pagina = int(numero or 1)
            query = testo_quotato[1:-1].strip() if testo_quotato else ""
            if testo_quotato and not query:
                return risposta("Indica il testo da cercare nella libreria delle richieste.")
            esito = search_prompts(
                query=query, area=area or "", forma=forma or "", limit=_LIMITE + 1, offset=(pagina - 1) * _LIMITE,
            )
    except LegalSkillsError as exc:
        return risposta(str(exc))
    dati = make_response(esito).get_json(silent=True) or {}
    if not dati.get("ok"):
        return risposta(dati.get("message") or "La libreria delle richieste non è disponibile per il profilo attivo.")

    base = "/legal-skills/prompt"
    blocchi = []
    if filtri:
        aree = filtri[1].casefold() == "aree"
        chiave, identita, nome, filtro = (
            ("aree", "area_id", "nome", "area") if aree else ("forme", "forma_id", "label", "forma")
        )
        titolo = f"{chiave.capitalize()} della libreria"
        for voce in dati[chiave]:
            codice = voce[identita]
            campi = [{"label": "ID", "value": codice}]
            if aree:
                campi.append({"label": "Richieste", "value": str(voce["numero_prompt"])})
                if voce.get("preferita"):
                    campi.append({"label": "Preferita dello studio", "value": "Sì"})
            blocchi.append({
                "type": "client_card", "title": voce[nome], "subtitle": voce["descrizione"], "fields": campi,
                "actions": [{
                    "label": "Mostra le richieste",
                    "prompt": f"Elenca le richieste della libreria {filtro} ID {codice}",
                }],
            })
    elif dettaglio:
        voce = dati["prompt"]
        base += "?" + urlencode({"prompt": voce["prompt_id"], **({"fascicolo": dettaglio[2]} if dettaglio[2] else {})})
        titolo = voce["titolo"]
        parametri = [voce.get("forma_descrizione", ""), *(voce.get("riferimenti") or [])]
        if voce.get("da_rivedere"):
            parametri.append("Voce segnalata per revisione nel catalogo.")
        blocchi.append({
            "type": "document_text", "title": titolo, "text": voce["testo"],
            "items": [str(valore) for valore in parametri if valore],
        })
    else:
        risultati = dati["prompts"]
        titolo = f"Richieste mostrate: {min(len(risultati), _LIMITE)} · Pagina {pagina}"
        if not risultati:
            titolo = "Nessuna richiesta nella pagina richiesta" if pagina > 1 else "Nessuna richiesta trovata"
        for voce in risultati[:_LIMITE]:
            blocchi.append({
                "type": "client_card", "title": voce["titolo"], "subtitle": voce.get("descrizione", ""),
                "fields": [{"label": "Area", "value": voce["area_nome"]}, {"label": "Forma", "value": voce["forma_label"]}],
                "actions": [{"label": "Mostra la richiesta", "prompt": f"Mostra la richiesta pronta ID {voce['prompt_id']}"}],
            })
        comando = f"Cerca nella libreria delle richieste {testo_quotato}" if testo_quotato else "Elenca le richieste della libreria"
        if area:
            comando += f" area ID {area}"
        if forma:
            comando += f" forma ID {forma}"
        azioni = []
        if pagina > 1:
            azioni.append({"label": "Pagina precedente", "prompt": f"{comando} pagina {pagina - 1}"})
        if len(risultati) > _LIMITE:
            azioni.append({"label": "Pagina successiva", "prompt": f"{comando} pagina {pagina + 1}"})
        if azioni:
            blocchi.append({"type": "actions", "title": "Pagine della libreria", "items": azioni})
    blocchi.append({"type": "actions", "title": "Libreria delle richieste", "items": [
        {"label": "Apri in IUSENTRA", "href": base},
    ]})
    payload = risposta(f"{titolo}.")
    payload["lex_unified_chat"] = {"engine": "Richieste pronte per Lex", "renderer_blocks": blocchi}
    return payload
