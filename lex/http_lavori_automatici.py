"""Consultazione dei lavori automatici e delle loro esecuzioni."""

import re
from urllib.parse import quote

from .formatting.ui_payloads import direct_answer_payload


_RICHIESTA = re.compile(
    r"(?:elenca|mostra(?:mi)?) (?:(i lavori automatici di Lex)|(le ultime esecuzioni di Lex)|"
    r"(la coda di approvazione dei lavori automatici di Lex)|(le statistiche dei lavori automatici di Lex)|"
    r"(?:l['’])?esecuzione automatica di Lex ID ([a-z0-9_-]+))[.!?]?",
    re.I,
)

_ANTEPRIMA = re.compile(
    r"(?:prepara|avvia) (?:l['’])?anteprima del lavoro automatico di Lex ID ([a-z0-9_-]+)"
    r" (?:nel|del) fascicolo ID ([a-z0-9_-]+)[.!?]?",
    re.I,
)


def anteprima_lavoro_automatico_http_payload(question: str) -> dict | None:
    match = _ANTEPRIMA.fullmatch(question.strip())
    if not match:
        return None

    from flask import g, make_response
    from web.blueprints.api_v1_react import workflow_agents_preview
    from web.helpers import get_fascicoli

    from .fascicolo_accesso import fascicoli_per_riferimento

    def risposta(testo: str) -> dict:
        return direct_answer_payload(question, testo, query_type="anteprima_lavoro_automatico")

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fascicoli.leggi"):
        return risposta("Il profilo attivo non consente di consultare il fascicolo.")
    codice, fascicolo_id = match.groups()
    fascicoli = fascicoli_per_riferimento(get_fascicoli(), "", fascicolo_id)
    if len(fascicoli) != 1:
        return risposta("Il fascicolo indicato non è disponibile con il profilo attivo.")

    esito = make_response(workflow_agents_preview(payload={
        "workflow_code": codice.casefold(), "fascicolo_id": fascicoli[0].id,
    })).get_json(silent=True) or {}
    if not esito.get("ok"):
        return risposta(esito.get("message") or "L’anteprima del lavoro automatico non è disponibile.")
    run = esito["run"]
    identita = run["id"]
    payload = risposta(
        f"Anteprima salvata per «{fascicoli[0].titolo}». Proposte da rivedere: {len(run.get('proposals') or [])}."
    )
    payload["lex_unified_chat"] = {"engine": "Lavori automatici di Lex", "renderer_blocks": [{
        "type": "actions", "title": run["plan"]["title"], "items": [
            {"label": "Mostra il dettaglio dell’anteprima", "prompt": f"Mostra l’esecuzione automatica di Lex ID {identita}"},
            {"label": "Apri l’anteprima in IUSENTRA", "href": f"/workflow-agents/runs/{quote(identita, safe='')}"},
        ],
    }]}
    return payload


def lavori_automatici_http_payload(question: str) -> dict | None:
    match = _RICHIESTA.fullmatch(question.strip())
    if not match:
        return None

    from flask import make_response
    from web.blueprints.api_v1_react import (
        workflow_agents_approvals, workflow_agents_home, workflow_agents_metrics, workflow_agents_run_detail,
    )

    def risposta(testo: str) -> dict:
        return direct_answer_payload(question, testo, query_type="lavori_automatici")

    lavori, ultime, approvazioni, statistiche, run_id = match.groups()
    if approvazioni:
        backend = workflow_agents_approvals()
    elif statistiche:
        backend = workflow_agents_metrics()
    elif run_id:
        backend = workflow_agents_run_detail(run_id)
    else:
        backend = workflow_agents_home(chiudi_proposte=False)
    dati = make_response(backend).get_json(silent=True) or {}
    if not dati.get("ok"):
        return risposta(dati.get("message") or "I lavori automatici di Lex non sono disponibili per il profilo attivo.")
    if (lavori or ultime) and not dati["feature_flags"]["enabled"]:
        return risposta("I lavori automatici di Lex sono disattivati per lo studio.")

    base = "/workflow-agents"
    blocchi = []
    destinazione = base
    if approvazioni:
        proposte = dati["approvals"]
        intestazione = f"Proposte in attesa di approvazione: {len(proposte)}"
        destinazione = f"{base}/approvals"
        for proposta in proposte:
            esecuzione_id = proposta["run_id"]
            blocchi.append({
                "type": "client_card", "title": proposta["title"], "subtitle": proposta.get("impact") or "",
                "url": f"{base}/runs/{quote(esecuzione_id, safe='')}",
                "fields": [{"label": label, "value": str(proposta[key])} for label, key in (
                    ("ID proposta", "id"), ("Stato", "status"), ("Rischio", "risk_level"), ("ID fascicolo", "fascicolo_id"),
                ) if proposta.get(key)],
                "actions": [{
                    "label": "Mostra il dettaglio dell’esecuzione",
                    "prompt": f"Mostra l’esecuzione automatica di Lex ID {esecuzione_id}",
                }, {
                    "label": "Approva la proposta",
                    "prompt": f"Approva la proposta automatica di Lex ID {proposta['id']}",
                }, {
                    "label": "Rifiuta la proposta",
                    "prompt": f"Rifiuta la proposta automatica di Lex ID {proposta['id']}",
                }],
            })
    elif statistiche:
        intestazione = "Statistiche dei lavori automatici di Lex"
        metriche = dati["metrics"]
        blocchi.append({
            "type": "client_card", "title": "Statistiche dello studio",
            "fields": [{"label": label, "value": str(metriche[key])} for label, key in (
                ("Esecuzioni", "run_count"), ("Minuti risparmiati", "saved_minutes"),
                ("Risparmio medio (%)", "average_saving_percentage"),
                ("Azioni accettate", "accepted_actions"), ("Azioni rifiutate", "rejected_actions"),
            ) if key in metriche],
        })
        for lavoro in metriche.get("top_workflows") or []:
            blocchi.append({
                "type": "client_card", "title": lavoro["workflow_code"],
                "fields": [
                    {"label": "Esecuzioni", "value": str(lavoro["run_count"])},
                    {"label": "Minuti risparmiati", "value": str(lavoro["saved_minutes"])},
                    {"label": "Risparmio medio (%)", "value": str(lavoro["average_saving_percentage"])},
                ],
            })
    elif lavori:
        intestazione = "Lavori automatici di Lex"
        for lavoro in dati["workflows"]:
            blocchi.append({
                "type": "client_card", "title": lavoro["title"], "subtitle": lavoro["description"],
                "fields": [{"label": "Codice", "value": lavoro["code"]}, {"label": "Rischio", "value": lavoro["risk_level"]}],
            })
        blocchi.append({"type": "actions", "title": "Esecuzioni", "items": [
            {"label": "Mostra le ultime esecuzioni", "prompt": "Mostra le ultime esecuzioni di Lex"},
        ]})
    else:
        esecuzioni = dati["latest_runs"] if ultime else [dati["run"]]
        intestazione = f"Ultime esecuzioni di Lex: {len(esecuzioni)}" if ultime else "Dettaglio dell’esecuzione di Lex"
        for esecuzione in esecuzioni:
            identita = esecuzione["id"]
            piano = esecuzione.get("plan") or {}
            campi = [{"label": label, "value": str(esecuzione[key])} for label, key in (
                ("ID esecuzione", "id"), ("Stato", "status"), ("Avviata il", "created_at"), ("ID fascicolo", "fascicolo_id"),
            ) if esecuzione.get(key)]
            scheda = {
                "type": "client_card", "title": piano.get("title") or esecuzione["workflow_code"],
                "subtitle": piano.get("description", ""), "fields": campi,
                "url": f"{base}/runs/{quote(identita, safe='')}",
            }
            if ultime:
                scheda["actions"] = [{
                    "label": "Mostra il dettaglio", "prompt": f"Mostra l’esecuzione automatica di Lex ID {identita}",
                }]
            else:
                campi.append({"label": "Proposte", "value": str(len(esecuzione.get("proposals") or []))})
                if esecuzione.get("audit_hash"):
                    campi.append({"label": "Impronta audit", "value": esecuzione["audit_hash"]})
            blocchi.append(scheda)
        if run_id:
            for passo in piano.get("steps") or []:
                campi_passo = [
                    {"label": "ID passo", "value": passo["id"]},
                    {"label": "Stato", "value": passo["status"]},
                    {"label": "Azione da revisionare", "value": "Sì" if passo.get("mutates_state") else "No"},
                ]
                if passo.get("error_message"):
                    campi_passo.append({"label": "Errore", "value": passo["error_message"]})
                blocchi.append({
                    "type": "client_card", "title": passo["title"], "subtitle": "Piano e letture", "fields": campi_passo,
                })
            for proposta in esecuzione.get("proposals") or []:
                campi_proposta = [{"label": label, "value": str(proposta[key])} for label, key in (
                    ("ID proposta", "id"), ("ID passo", "step_id"), ("Stato", "status"),
                    ("Impatto", "impact"), ("Rischio", "risk_level"),
                ) if proposta.get(key)]
                blocchi.append({
                    "type": "client_card", "title": proposta["title"],
                    "subtitle": "Proposta da revisione", "fields": campi_proposta,
                })
            if avvisi := piano.get("warnings"):
                blocchi.append({"type": "document_text", "title": "Avvisi dell’esecuzione", "text": "\n".join(avvisi)})
    blocchi.append({"type": "actions", "title": "Lavori automatici", "items": [
        {"label": "Apri Lavori automatici in IUSENTRA", "href": destinazione},
    ]})
    payload = risposta(f"{intestazione}.")
    payload["lex_unified_chat"] = {"engine": "Lavori automatici di Lex", "renderer_blocks": blocchi}
    return payload


_DECISIONE = re.compile(r"(rifiuta|approva) la proposta automatica di Lex ID ([a-z0-9_-]+)[.!?]?", re.I)
_CONFERMA_DECISIONE = re.compile(r"conferma (rifiuto|approvazione) proposta automatica ([a-f0-9]{24})", re.I)


def decisione_proposta_automatica_http_payload(question: str) -> dict | None:
    richiesta = _DECISIONE.fullmatch(question.strip())
    conferma = _CONFERMA_DECISIONE.fullmatch(question.strip())
    if not (richiesta or conferma):
        return None

    import json
    import secrets
    import time

    from flask import g, make_response
    from web.blueprints.api_v1_react import workflow_agents_approvals, workflow_agents_approve, workflow_agents_reject

    from .agents.storage import current_tenant_scope
    from .conferme_operazioni import TTL, crea_conferma, percorso_conferma

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="decisione_proposta_automatica")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Lavori automatici di Lex", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("legal_skills.approva"):
        return risposta("Il profilo attivo non consente di decidere sulle proposte dei lavori automatici.")
    contesto = [str(utente.id), current_tenant_scope()]
    ambito = "decisione_proposta_automatica"
    if conferma:
        file = percorso_conferma(ambito, conferma[2].casefold())
        try:
            proposta = json.loads(file.read_text(encoding="utf-8"))
            if (proposta["contesto"] != contesto or proposta["decisione"] != conferma[1].casefold()
                    or time.time() - proposta["creato"] > TTL):
                return risposta("La conferma non è più valida. Riapri la proposta.")
            file.unlink()
        except FileNotFoundError:
            return risposta("La conferma non è più valida. Riapri la proposta.")
        approva = proposta["decisione"] == "approvazione"
        if approva:
            backend = workflow_agents_approve(proposta["run"], payload={"approved_step_ids": [proposta["passo"]]})
        else:
            backend = workflow_agents_reject(proposta["run"], payload={
                "rejected_step_ids": [proposta["id"]], "reason": "Rifiutata durante la revisione in Lex.",
            })
        esito = make_response(backend).get_json(silent=True) or {}
        if not esito.get("ok"):
            return risposta(esito.get("message") or "La decisione non è stata salvata.")
        stato = next((voce["status"] for voce in esito["run"]["proposals"] if voce["id"] == proposta["id"]), "")
        if stato == "rejected" and not approva:
            return risposta("Proposta rifiutata.")
        if stato == "executed" and approva:
            return risposta("Proposta approvata ed eseguita.")
        return risposta(f"Stato della proposta dopo la richiesta: {stato or 'non disponibile'}.")

    coda = make_response(workflow_agents_approvals()).get_json(silent=True) or {}
    if not coda.get("ok"):
        return risposta(coda.get("message") or "La coda di approvazione non è disponibile.")
    voce = next((p for p in coda["approvals"] if p["id"] == richiesta[2] and p["status"] == "pending"), None)
    if voce is None:
        return risposta("La proposta non è in attesa di revisione o non è disponibile.")
    decisione = "approvazione" if richiesta[1].casefold() == "approva" else "rifiuto"
    nonce = secrets.token_hex(12)
    crea_conferma(ambito, nonce, {
        "contesto": contesto, "creato": time.time(), "run": voce["run_id"], "id": voce["id"],
        "passo": voce["step_id"], "decisione": decisione,
    })
    return risposta(f"Conferma la decisione di {decisione} per «{voce['title']}». {voce.get('impact') or ''}".strip(), [{
        "type": "actions", "title": "Coda di approvazione", "items": [{
            "label": f"Conferma {decisione}", "kind": "mutation", "requires_confirmation": True,
            "prompt": f"Conferma {decisione} proposta automatica {nonce}",
        }],
    }])
