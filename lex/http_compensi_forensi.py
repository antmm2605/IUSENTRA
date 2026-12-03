"""Accesso al calcolo nativo dei compensi per procedimento e fase."""
from __future__ import annotations

import re

from .formatting.ui_payloads import direct_answer_payload

_RICHIESTA = re.compile(r"calcola(?:mi)? i compensi forensi\s*;\s*(.+)", re.I)
_CATALOGO = re.compile(
    r"(?:mostra(?:mi)?|elenca|consulta) (?:il )?catalogo (?:dei )?compensi forensi(?: area (.+?))?[.?!]?", re.I,
)
_CAMPI = {"area": "area", "procedimento": "procedimento", "fasi": "fasi",
          "valore": "valore_controversia", "complessità": "complessita", "complessita": "complessita"}


def compensi_forensi_http_payload(question: str) -> dict | None:
    match = _RICHIESTA.fullmatch(question.strip())
    catalogo = _CATALOGO.fullmatch(question.strip())
    if not (match or catalogo):
        return None

    from flask import g, request
    from web.helpers import get_normative_tables, get_utenti
    from web.services.react_compensi_forensi_bridge import (
        build_react_compensi_forensi_payload, calculate_react_compensi_forensi,
    )

    fonte = {"type": "actions", "title": "Compensi forensi", "items": [
        {"label": "Apri il calcolatore dei compensi", "href": "/compensi-forensi"},
    ]}

    def risposta(testo, blocchi=()):
        payload = direct_answer_payload(question, testo, query_type="compensi_forensi")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Compensi forensi IUSENTRA", "renderer_blocks": [*blocchi, fonte]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fatturazione.leggi"):
        return risposta("Il profilo attivo non consente di consultare i compensi forensi.")
    from pct.template_atti_lex_service import normalize_text

    parametri = build_react_compensi_forensi_payload(
        get_normative_tables=get_normative_tables, current_user=utente,
    )["parameters"]
    aree = {normalize_text(area["value"]): area["value"] for area in parametri["areas"]}
    if catalogo:
        from pct.tariffario_catalogo import phase_catalog_by_materia

        riferimento = normalize_text(catalogo[1] or "")
        if riferimento:
            area = aree.get(riferimento)
            if not area:
                return risposta("L’area indicata non è presente nel catalogo dei compensi.")
            procedimenti = [voce for voce in parametri["proceedings"] if voce["area"] == area]
            fasi = phase_catalog_by_materia().get(area, [])
            campi = [{"label": voce["label"], "value": voce["value"]} for voce in procedimenti]
            campi.extend([
                {"label": "Fasi", "value": ", ".join(fase["label"] for fase in fasi)},
                {"label": "Complessità", "value": ", ".join(voce["label"] for voce in parametri["complexities"])},
            ])
            return risposta(f"Procedimenti disponibili per {area}: {len(procedimenti)}.", [{
                "type": "client_card", "title": area, "fields": [campo for campo in campi if campo["value"]],
            }])
        return risposta(f"Aree di calcolo disponibili: {len(aree)}.", [{
            "type": "actions", "title": "Aree di calcolo", "items": [
                {"label": area, "prompt": f"Mostra il catalogo dei compensi forensi area «{area}»"} for area in aree.values()
            ],
        }])
    dati = {}
    for segmento in match[1].split(";"):
        nome, separatore, valore = segmento.partition("=")
        chiave = _CAMPI.get(nome.strip().casefold())
        valore = valore.strip(' “„”«»"')
        if not separatore or not chiave or not valore or chiave in dati:
            return risposta("Indica area, procedimento, valore, fasi e complessità nel formato campo=valore, una sola volta.")
        dati[chiave] = [fase.strip() for fase in valore.split(",") if fase.strip()] if chiave == "fasi" else valore
    if not {"area", "valore_controversia"} <= dati.keys():
        return risposta("Indica almeno area e valore della controversia.")
    area = aree.get(normalize_text(dati["area"]))
    if not area:
        return risposta("L’area indicata non è presente nel catalogo dei compensi.")
    dati["area"] = area
    if "procedimento" in dati:
        riferimento = normalize_text(dati["procedimento"])
        procedimenti = [voce for voce in parametri["proceedings"] if voce["area"] == area]
        codici = [voce["value"] for voce in procedimenti if normalize_text(voce["value"]) == riferimento]
        etichette = [voce["value"] for voce in procedimenti if normalize_text(voce["label"]) == riferimento]
        candidati = codici or etichette
        if len(candidati) != 1:
            return risposta("Indica un solo procedimento del catalogo per l’area scelta.")
        dati["procedimento"] = candidati[0]
    if "complessita" in dati:
        riferimento = normalize_text(dati["complessita"])
        complessita = next((voce["value"] for voce in parametri["complexities"]
                           if riferimento in {normalize_text(voce["value"]), normalize_text(voce["label"])}), None)
        if not complessita:
            return risposta("Indica una complessità del catalogo, come bassa, media, alta o molto alta.")
        dati["complessita"] = complessita
    esito, status = calculate_react_compensi_forensi(
        get_normative_tables=get_normative_tables, get_utenti=get_utenti, current_user=utente,
        payload=dati, ip_address=request.remote_addr or "",
    )
    if status != 200:
        return risposta(" ".join([esito["message"], *dict.fromkeys(esito["errors"].values())]))
    risultato = esito["result"]
    campi = [*risultato.get("metadata", []), *risultato.get("economic", {}).get("rows", [])]
    blocchi = [{"type": "client_card", "title": "Calcolo dei compensi forensi",
                "fields": [{"label": riga["label"], "value": riga["value"]} for riga in campi]}]
    tabella = risultato.get("table") or {}
    colonne = tabella.get("columns", [])
    righe = tabella.get("rows", [])
    if righe:
        blocchi.append({
            "type": "client_card", "title": "Dettaglio per fase e livello",
            "fields": [{"label": riga["label"], "value": " · ".join(
                f"{colonna['label']} {riga['values'][colonna['id']]}"
                for colonna in colonne if colonna["id"] in riga["values"]
            )} for riga in righe],
        })
    avvisi = [avviso.get("message") or avviso.get("text") or avviso.get("title")
              for avviso in esito.get("warnings", [])]
    avvisi.extend(risultato.get("warnings", []))
    avvisi.append(risultato.get("note"))
    testi = [testo for testo in dict.fromkeys(avvisi) if testo]
    if testi:
        blocchi.append({"type": "document_text", "title": "Avvertenze del calcolatore", "text": "\n\n".join(testi)})
    return risposta(esito["message"], blocchi)
