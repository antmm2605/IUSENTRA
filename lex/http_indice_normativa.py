"""Indice degli articoli dalla biblioteca normativa di IUSENTRA."""

import re
from urllib.parse import urlencode

from .formatting.ui_payloads import direct_answer_payload


_INDICE = re.compile(
    r'(?:sfoglia|mostra(?:mi)?|elenca) (?:gli articoli|l[’\']indice degli articoli) dell[’\']atto ID ([1-9]\d{0,14})'
    r'(?: con filtro ("[^"\r\n]{1,120}"|“[^”\r\n]{1,120}”))?(?: pagina ([1-9]\d{0,4}))?[.!?]?',
    re.I,
)
_CERCA_ATTO = re.compile(
    r"""(?:cerca|trova) (?:un |l[’'])?atto in Codici e leggi (?:"([^"\r\n]{1,300})"|“([^”\r\n]{1,300})”)[.!?]?""",
    re.I,
)
_ARTICOLO = re.compile(
    r"(?:leggi|mostra(?:mi)?) (?:l[’'])?articolo normativo ID ([1-9]\d{0,14})"
    r"(?: (testo stampato|note di aggiornamento))?[.!?]?",
    re.I,
)
_SENTENZE = re.compile(
    r"(?:cerca|mostra(?:mi)?|elenca) (?:le )?sentenze sull[’']articolo normativo ID ([1-9]\d{0,14})[.!?]?",
    re.I,
)
_PER_PAGINA = 12


def indice_normativa_http_payload(question: str) -> dict | None:
    match = _INDICE.fullmatch(question.strip())
    if not match:
        return None

    from flask import make_response
    from web.blueprints.api_v1_ricerca_legale import normativa_indice_atto

    def risposta(testo: str) -> dict:
        return direct_answer_payload(question, testo, query_type="indice_normativa")

    act_id, filtro, numero = match.groups()
    pagina = int(numero or 1)
    backend = normativa_indice_atto(int(act_id), filtro=filtro[1:-1] if filtro else "")
    dati = make_response(backend).get_json(silent=True) or {}
    if not dati.get("ok"):
        return risposta(dati.get("message") or "L’indice degli articoli non è disponibile.")
    base = "/ricerca-legale/codici"
    inizio = (pagina - 1) * _PER_PAGINA
    articoli = dati["articoli"]
    blocchi = []
    for voce in articoli[inizio:inizio + _PER_PAGINA]:
        numero_articolo = voce["numero"]
        blocchi.append({
            "type": "client_card", "title": f"Art. {numero_articolo}", "subtitle": voce.get("rubrica", ""),
            "url": base + "?" + urlencode({"act": act_id, "article": numero_articolo}),
            "actions": [{"label": "Leggi il testo in Lex", "prompt": f"Leggi l’articolo normativo ID {voce['id']}"}],
        })
    azioni = [{"label": "Apri l’atto in Codici e leggi", "href": base + "?" + urlencode({"act": act_id})}]
    comando = f"Mostra gli articoli dell’atto ID {act_id}"
    if filtro:
        comando += f" con filtro {filtro}"
    if pagina > 1:
        azioni.append({"label": "Pagina precedente", "prompt": f"{comando} pagina {pagina - 1}"})
    if len(articoli) > inizio + _PER_PAGINA:
        azioni.append({"label": "Pagina successiva", "prompt": f"{comando} pagina {pagina + 1}"})
    blocchi.append({"type": "actions", "title": "Codici e leggi", "items": azioni})
    messaggio = f"Articoli trovati: {dati['trovati']} su {dati['totale']}. Pagina {pagina}."
    if inizio >= len(articoli):
        messaggio += " Nessun articolo da mostrare in questa pagina."
    payload = risposta(messaggio)
    payload["lex_unified_chat"] = {"engine": "Codici e leggi IUSENTRA", "renderer_blocks": blocchi}
    return payload


def articolo_normativo_http_payload(question: str) -> dict | None:
    match = _ARTICOLO.fullmatch(question.strip())
    if not match:
        return None

    from flask import make_response
    from web.blueprints.api_v1_ricerca_legale import normativa_articolo

    def risposta(testo: str) -> dict:
        return direct_answer_payload(question, testo, query_type="articolo_archivio_normativo")

    identita = int(match[1])
    dati = make_response(normativa_articolo(identita)).get_json(silent=True) or {}
    if not dati.get("ok"):
        return risposta(dati.get("message") or "L’articolo non è disponibile nell’archivio.")
    voce = dati["item"]
    titolo = f"Art. {voce['number']}"
    if voce.get("title"):
        titolo += f" · {voce['title']}"
    atto = voce.get("act_label") or voce.get("act_title") or ""
    avvisi = []
    for label, valore in (
        ("Testo richiesto alla fonte per il", voce.get("source_requested_at")),
        ("Data dichiarata nel contenitore XML" if voce.get("version_date_scope") == "contenitore_akn"
         else "Data della versione archiviata", voce.get("consolidated_at")),
        ("Testo verificato al", voce.get("verified_as_of")),
    ):
        if valore:
            avvisi.append(f"{label} {valore}")
    if riscontro := voce.get("temporal_evidence"):
        avvisi.append(f"Effetti nel tempo · {riscontro.get('data', '')} · {riscontro.get('nota', '')}")
    if vigenza := voce.get("vigenza_nel_tempo"):
        avvisi.append(vigenza["testo"])
    if voce.get("text_quality") == "avviso_abrogazione":
        avvisi.append("Questa edizione contiene un avviso di abrogazione della fonte.")
    elif voce.get("only_heading"):
        avvisi.append("Nell’archivio è disponibile soltanto l’intestazione.")
    originale = voce.get("text_lettura_stampato")
    note_elenco = voce.get("note_elenco") or []
    note = voce.get("note_aggiornamento") or ""
    if note_elenco:
        note = "\n\n".join(f"Nota {riga['numero']} · {riga['testo']}" for riga in note_elenco)
    vista = (match[2] or "").casefold()
    subtitle = atto or "Archivio Codici e leggi"
    if vista == "testo stampato":
        if not originale:
            return risposta("L’archivio non ha una versione stampata distinta per questo articolo.")
        testo = originale
        subtitle += " · Versione stampata dalla fonte"
    elif vista == "note di aggiornamento":
        if not note:
            return risposta("L’archivio non riporta note di aggiornamento per questo articolo.")
        testo = note
        subtitle += " · Note di aggiornamento"
    else:
        testo = voce.get("text_lettura") or voce.get("text") or ""
        aggiornamento = voce.get("aggiornamento_note") or {}
        if aggiornamento.get("etichetta"):
            avvisi.append(aggiornamento["etichetta"])
        avvisi.extend(v["testo"] for v in aggiornamento.get("avvisi", []) if v.get("testo"))
    blocchi = [{"type": "document_text", "title": titolo, "subtitle": subtitle, "text": testo, "items": avvisi}]
    comando = f"Leggi l’articolo normativo ID {identita}"
    azioni = [{
        "label": "Apri l’articolo e la provenienza",
        "href": f"/api/v1/ui/ricerca-legale/normativa/visualizza?id={identita}",
    }]
    azioni.append({
        "label": "Mostra le sentenze sull’articolo",
        "prompt": f"Mostra le sentenze sull’articolo normativo ID {identita}",
    })
    if vista:
        azioni.append({"label": "Mostra il testo di lettura", "prompt": comando})
    if originale and vista != "testo stampato":
        azioni.append({"label": "Mostra il testo stampato", "prompt": f"{comando} testo stampato"})
    if note and vista != "note di aggiornamento":
        azioni.append({"label": "Mostra le note di aggiornamento", "prompt": f"{comando} note di aggiornamento"})
    blocchi.append({"type": "actions", "title": "Articolo e provenienza", "items": azioni})
    payload = risposta(f"{titolo} · {atto or 'Archivio Codici e leggi'}")
    payload["lex_unified_chat"] = {"engine": "Codici e leggi IUSENTRA", "renderer_blocks": blocchi}
    return payload


def cerca_atto_normativo_http_payload(question: str) -> dict | None:
    match = _CERCA_ATTO.fullmatch(question.strip())
    if not match:
        return None

    from flask import make_response
    from web.blueprints.api_v1_ricerca_legale import ricerca_unica

    def risposta(testo: str) -> dict:
        return direct_answer_payload(question, testo, query_type="cerca_atto_normativo")

    nome = (match[1] or match[2]).strip()
    if not nome:
        return risposta("Indica il nome o la sigla dell’atto da cercare.")
    dati = make_response(ricerca_unica(query_norme=nome)).get_json(silent=True) or {}
    if not dati.get("ok"):
        return risposta(dati.get("message") or "La ricerca in Codici e leggi non è disponibile.")
    gruppo = (dati.get("gruppi") or {}).get("norme") or {}
    if gruppo.get("stato") != "ok":
        return risposta(gruppo.get("messaggio") or "La ricerca nell’archivio normativo non ha restituito risultati consultabili.")
    schede = []
    visti = set()
    for voce in gruppo.get("risultati") or []:
        dettagli = voce.get("dettagli") or {}
        identita = dettagli.get("act_id")
        if dettagli.get("genere") != "atto" or not identita or identita in visti:
            continue
        visti.add(identita)
        scheda = {
            "type": "client_card", "title": voce["titolo"], "url": f"/ricerca-legale/codici?act={identita}",
            "fields": [{"label": "ID atto", "value": str(identita)}],
        }
        if dettagli.get("sfogliabile"):
            scheda["actions"] = [{
                "label": "Mostra l’indice degli articoli", "prompt": f"Mostra gli articoli dell’atto ID {identita}",
            }]
        schede.append(scheda)
    if not schede:
        return risposta("Nessun atto corrispondente in Codici e leggi.")
    payload = risposta(f"Atti trovati in Codici e leggi: {len(schede)}.")
    payload["lex_unified_chat"] = {"engine": "Codici e leggi IUSENTRA", "renderer_blocks": schede}
    return payload


def sentenze_articolo_normativo_http_payload(question: str) -> dict | None:
    match = _SENTENZE.fullmatch(question.strip())
    if not match:
        return None

    from urllib.parse import urlsplit

    from flask import make_response
    from web.blueprints.api_v1_ricerca_legale import normativa_articolo_sentenze

    def risposta(testo: str) -> dict:
        return direct_answer_payload(question, testo, query_type="sentenze_articolo_normativo")

    identita = int(match[1])
    dati = make_response(normativa_articolo_sentenze(identita)).get_json(silent=True) or {}
    if not dati.get("ok"):
        return risposta(dati.get("message") or "Le sentenze sull’articolo non sono disponibili.")
    pronunce = dati.get("pronunce") or []
    intestazione = f"Pronunce per {dati.get('citazione') or 'l’articolo selezionato'}: {len(pronunce)}."
    blocchi = []
    for pronuncia in pronunce:
        scheda = {
            "type": "client_card", "title": pronuncia.get("estremi") or "Pronuncia",
            "subtitle": pronuncia.get("archivio") or "",
        }
        if massima := pronuncia.get("massima"):
            scheda["fields"] = [{"label": "Massima", "value": massima}]
        url = pronuncia.get("url") or ""
        try:
            destinazione = urlsplit(url)
            if destinazione.scheme in {"http", "https"} and destinazione.hostname and not destinazione.username and not destinazione.password:
                scheda["url"] = url
        except ValueError:
            pass
        blocchi.append(scheda)
    note = [*(dati.get("errori") or []), dati.get("avvertenza")]
    if testo := "\n".join(str(nota) for nota in note if nota):
        blocchi.append({"type": "document_text", "title": "Indicazioni della ricerca", "text": testo})
    blocchi.append({"type": "actions", "title": "Codici e leggi", "items": [{
        "label": "Torna al testo dell’articolo", "prompt": f"Leggi l’articolo normativo ID {identita}",
    }]})
    payload = risposta(intestazione)
    payload["lex_unified_chat"] = {"engine": "Codici e leggi IUSENTRA", "renderer_blocks": blocchi}
    return payload
