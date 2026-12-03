"""Consultazione del registro dei trattamenti tramite la proiezione nativa."""
from __future__ import annotations

import json
import re
import secrets
import time

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma

from .formatting.ui_payloads import direct_answer_payload

_LISTA = re.compile(
    r"(?:mostra(?:mi)?|leggi|consulta|elenca) (?:il )?registro (?:dei )?trattamenti"
    r"(?: (?P<filtro>attivi|inattivi|extra ue|da completare|senza misure di sicurezza))?"
    r"(?: pagina (?P<pagina>[1-9][0-9]{0,4}))?[.!?]?", re.I,
)
_RIEPILOGO = re.compile(
    r"(?:mostra(?:mi)?|leggi|consulta) (?:il )?riepilogo del registro (?:dei )?trattamenti[.!?]?", re.I,
)
_CONTEGGI = {
    "total": "Totale", "active": "Attivi", "inactive": "Inattivi", "extraEu": "Trasferimenti extra UE",
    "missingSecurity": "Senza misure di sicurezza", "missingRetention": "Senza conservazione",
    "missingLegalBasis": "Senza base giuridica", "missingRecipients": "Senza destinatari",
    "missingSubjects": "Senza interessati", "missingCategories": "Senza categorie di dati",
    "missingTransferSafeguards": "Senza garanzie di trasferimento", "warnings": "Segnalazioni",
}
_FILTRI = {
    "attivi": lambda voce: voce["active"],
    "inattivi": lambda voce: not voce["active"],
    "extra ue": lambda voce: voce["extraEuTransfer"],
    "da completare": lambda voce: bool(voce["riskFlags"]),
    "senza misure di sicurezza": lambda voce: not voce["securityMeasures"],
}
_DETTAGLIO = re.compile(
    r"(?:mostra(?:mi)?|leggi|consulta|apri) (?:il )?trattamento (?:privacy )?id ([a-z0-9_-]{1,100})[.!?]?",
    re.I | re.ASCII,
)
_NUOVO = re.compile(r"(?:crea|registra) (?:un )?(?:nuovo )?trattamento privacy(?:\s*;\s*(.+))?", re.I | re.S)
_ELIMINA = re.compile(r"elimina (?:il )?trattamento (?:privacy )?id ([a-z0-9_-]{1,100})[.!?]?", re.I | re.ASCII)
_MODIFICA = re.compile(r"modifica (?:il )?trattamento (?:privacy )?id ([a-z0-9_-]{1,100})\s*;\s*(.+)", re.I | re.S)
_CONFERMA_MODIFICA = re.compile(r"conferma modifica trattamento ([a-f0-9]{24})[.!?]?", re.I)
_CONFERMA_ELIMINA = re.compile(r"conferma eliminazione trattamento ([a-f0-9]{24})[.!?]?", re.I)
_CONFERMA = re.compile(r"conferma nuovo trattamento ([a-f0-9]{24})[.!?]?", re.I)
_CAMPI = {
    "nome": "nome", "finalità": "finalita", "categorie di dati": "categoria_dati",
    "base giuridica": "base_giuridica", "interessati": "soggetti_interessati", "destinatari": "destinatari",
    "trasferimento extra ue": "trasferimento_extra_ue", "paese": "paese_destinazione",
    "garanzie": "garanzie_trasferimento_extra_ue", "conservazione": "termine_conservazione",
    "misure di sicurezza": "misure_sicurezza", "responsabile": "responsabile",
    "registro del responsabile": "registro_responsabile", "note": "note",
}
_AMBITO = "registro_trattamenti"
_PER_PAGINA = 8


def registro_trattamenti_http_payload(question: str) -> dict | None:
    lista = _LISTA.fullmatch(question.strip())
    riepilogo = _RIEPILOGO.fullmatch(question.strip())
    dettaglio = _DETTAGLIO.fullmatch(question.strip())
    nuovo = _NUOVO.fullmatch(question.strip())
    conferma = _CONFERMA.fullmatch(question.strip())
    elimina = _ELIMINA.fullmatch(question.strip())
    conferma_elimina = _CONFERMA_ELIMINA.fullmatch(question.strip())
    modifica = _MODIFICA.fullmatch(question.strip())
    conferma_modifica = _CONFERMA_MODIFICA.fullmatch(question.strip())
    if not (lista or riepilogo or dettaglio or nuovo or conferma or elimina or conferma_elimina or modifica or conferma_modifica):
        return None

    from flask import current_app, g
    from web.services.react_privacy_bridge import build_react_privacy_registro_payload

    def risposta(testo, blocchi=None):
        payload = direct_answer_payload(question, testo, query_type="registro_trattamenti")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Registro trattamenti IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("utenti.leggi"):
        return risposta("Il profilo attivo non consente di consultare il registro dei trattamenti.")
    runtime = current_app.extensions.get("core_runtime", {})
    carica = runtime.get("get_trattamenti")
    if not callable(carica):
        return risposta("Il registro dei trattamenti è temporaneamente indisponibile.")
    if nuovo or conferma or elimina or conferma_elimina or modifica or conferma_modifica:
        if not utente.ha_permesso("admin.configura"):
            return risposta("Solo il titolare dello studio può modificare il registro dei trattamenti.")
        if modifica or conferma_modifica:
            return _modifica_trattamento(risposta, runtime, utente, modifica, conferma_modifica)
        if elimina or conferma_elimina:
            return _elimina_trattamento(risposta, runtime, utente, elimina, conferma_elimina)
        return _crea_trattamento(risposta, runtime, utente, nuovo, conferma)
    try:
        quadro = build_react_privacy_registro_payload(carica)
    except Exception:
        current_app.logger.exception("Lettura del registro dei trattamenti tramite Lex non riuscita")
        return risposta("Il registro dei trattamenti è temporaneamente indisponibile.")

    fonte = {"type": "actions", "title": "Registro dei trattamenti", "items": [
        {"label": "Apri il registro", "href": "/privacy/registro"},
    ]}
    if riepilogo:
        campi = [{"label": label, "value": str(quadro["summary"][key])} for key, label in _CONTEGGI.items()]
        fonte["items"].extend([
            {"label": "Trattamenti da completare", "prompt": "Mostra il registro dei trattamenti da completare"},
            {"label": "Trasferimenti extra UE", "prompt": "Mostra il registro dei trattamenti extra UE"},
        ])
        return risposta("Riepilogo del Registro dei trattamenti.", [
            {"type": "client_card", "title": "Riepilogo del registro", "fields": campi}, fonte,
        ])
    trattamenti = quadro["treatments"]
    if dettaglio:
        esatti = [riga for riga in trattamenti if riga["id"].casefold() == dettaglio[1].casefold()]
        if len(esatti) != 1:
            return risposta("Il trattamento indicato non è disponibile.", [fonte])
        voce = esatti[0]
        campi = [(label, voce[key]) for key, label in (
            ("id", "ID"), ("purpose", "Finalità"), ("dataCategory", "Categorie di dati"),
            ("legalBasis", "Base giuridica"), ("subjects", "Interessati"), ("recipients", "Destinatari"),
            ("destinationCountry", "Paese di destinazione"), ("transferSafeguards", "Garanzie del trasferimento"),
            ("retention", "Conservazione"), ("securityMeasures", "Misure di sicurezza"),
            ("processor", "Responsabile"), ("processorRegister", "Registro del responsabile"),
            ("sourceReference", "Fonte"), ("notes", "Note"), ("createdLabel", "Creato"), ("updatedLabel", "Aggiornato"),
        ) if voce[key]]
        campi.extend([
            ("Stato", "Attivo" if voce["active"] else "Inattivo"),
            ("Trasferimento extra UE", "Sì" if voce["extraEuTransfer"] else "No"),
        ])
        campi.extend((flag["label"], flag["message"]) for flag in voce["riskFlags"])
        return risposta("Dettaglio del trattamento registrato.", [{
            "type": "client_card", "title": voce["name"] or "Trattamento",
            "fields": [{"label": label, "value": valore} for label, valore in campi],
        }, fonte])

    filtro = (lista["filtro"] or "").casefold()
    if filtro:
        trattamenti = [voce for voce in trattamenti if _FILTRI[filtro](voce)]
    if not trattamenti:
        return risposta("Il registro non contiene trattamenti per questa richiesta.", [fonte])
    pagina = int(lista["pagina"] or "1")
    pagine = (len(trattamenti) + _PER_PAGINA - 1) // _PER_PAGINA
    if pagina > pagine:
        return risposta(f"Il registro è disponibile in {pagine} pagine.", [fonte])
    inizio = (pagina - 1) * _PER_PAGINA
    schede = [{
        "type": "client_card", "title": voce["name"] or "Trattamento", "fields": [
            {"label": "ID", "value": voce["id"]},
            {"label": "Stato", "value": "Attivo" if voce["active"] else "Inattivo"},
            {"label": "Segnalazioni", "value": str(len(voce["riskFlags"]))},
        ], "actions": [{"label": "Leggi il trattamento", "prompt": f"Mostra il trattamento privacy id {voce['id']}"}],
    } for voce in trattamenti[inizio:inizio + _PER_PAGINA]]
    if pagina < pagine:
        ambito = f" {filtro}" if filtro else ""
        fonte["items"].append({"label": "Pagina successiva", "prompt": f"Mostra il registro dei trattamenti{ambito} pagina {pagina + 1}"})
    return risposta(f"Trattamenti registrati {len(trattamenti)}. Pagina {pagina} di {pagine}.", [*schede, fonte])

def _crea_trattamento(risposta, runtime, utente, nuovo, conferma):
    from flask import current_app, session
    from pct.sync import FileLock

    contesto = [str(utente.id), session.get("tenant_slug")]
    if conferma:
        nonce = conferma[1].casefold()
        percorso = percorso_conferma(_AMBITO, nonce)
        try:
            if not percorso.parent.is_dir():
                return risposta("La conferma non è più disponibile.")
            with FileLock(str(percorso.with_name("scrittura"))):
                try:
                    proposta = json.loads(percorso.read_text(encoding="utf-8"))
                except FileNotFoundError:
                    return risposta("La conferma non è più disponibile.")
                if proposta["contesto"] != contesto or time.time() - proposta["creato"] > TTL:
                    return risposta("La conferma non è più valida. Riapri la proposta.")
                registro = runtime["get_trattamenti"]()
                esistente = registro.get(nonce)
                if esistente is None and proposta.get("registrato"):
                    return risposta("Il trattamento era già stato registrato e ora non è più nel registro.")
                voce = esistente or registro.nuovo(id=nonce, **proposta["campi"])
                if not proposta.get("registrato"):
                    from pct.cache import save

                    save(percorso, {"creato": proposta["creato"], "contesto": contesto, "registrato": True})
                if esistente is None:
                    audit = runtime.get("audit")
                    if callable(audit):
                        audit("privacy.registro.nuovo", "trattamento", voce.id)
            return risposta("Trattamento già registrato." if esistente else "Trattamento aggiunto al registro.", [{
                "type": "actions", "items": [{
                    "label": "Apri il trattamento", "prompt": f"Mostra il trattamento privacy id {voce.id}",
                }],
            }])
        except Exception:
            current_app.logger.exception("Esito del salvataggio del trattamento da verificare")
            return risposta("Esito da verificare. Ripeti la stessa conferma per recuperare la voce.")

    try:
        campi, riepilogo = _leggi_campi(nuovo[1] or "")
    except ValueError as exc:
        return risposta(str(exc))
    if not campi.get("nome") or not campi.get("finalita"):
        return risposta("Indica almeno nome e finalità. Esempio «Crea un trattamento privacy; nome: Gestione richieste; finalità: Rispondere ai contatti».")
    nonce = secrets.token_hex(12)
    crea_conferma(_AMBITO, nonce, {"creato": time.time(), "contesto": contesto, "campi": campi})
    return risposta("Verifica i dati e conferma l’aggiunta al registro.", [
        {"type": "client_card", "title": campi["nome"], "fields": riepilogo},
        {"type": "actions", "items": [{
            "label": "Conferma nuovo trattamento", "prompt": f"Conferma nuovo trattamento {nonce}",
        }]},
    ])

def _elimina_trattamento(risposta, runtime, utente, elimina, conferma):
    from flask import current_app, session
    from pct.privacy import TrattamentoModificato
    from pct.sync import FileLock

    ambito = "eliminazione_trattamento"
    contesto = [str(utente.id), session.get("tenant_slug")]
    try:
        if conferma:
            percorso = percorso_conferma(ambito, conferma[1].casefold())
            try:
                proposta = json.loads(percorso.read_text(encoding="utf-8"))
            except FileNotFoundError:
                return risposta("La conferma non è più disponibile.")
            if proposta["contesto"] != contesto or time.time() - proposta["creato"] > TTL:
                return risposta("La conferma non è più valida. Riapri la proposta.")
            id_voce = proposta["id"]
            scrittura = percorso_conferma(_AMBITO, "scrittura")
            scrittura.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            with FileLock(str(scrittura)):
                voce = runtime["get_trattamenti"]().elimina(id_voce, revisione_attesa=proposta["revisione"])
                if re.fullmatch(r"[a-f0-9]{24}", id_voce):
                    percorso_conferma(_AMBITO, id_voce).unlink(missing_ok=True)
                audit = runtime.get("audit")
                if callable(audit):
                    audit("privacy.registro.elimina.voce", "trattamento", id_voce,
                          dettagli=json.dumps(voce.to_dict(), ensure_ascii=False)[:2000])
                    audit("privacy.registro.elimina", risorsa_id=id_voce)
            return risposta("Trattamento eliminato dal registro.")

        richiesto = elimina[1].casefold()
        esatti = [voce for voce in runtime["get_trattamenti"]().tutti() if voce.id.casefold() == richiesto]
        if len(esatti) != 1:
            return risposta("Il trattamento indicato non è disponibile.")
        voce = esatti[0]
        nonce = secrets.token_hex(12)
        crea_conferma(ambito, nonce, {
            "contesto": contesto, "creato": time.time(), "id": voce.id, "revisione": voce.revisione,
        })
        return risposta("Conferma l’eliminazione della voce selezionata dal Registro dei trattamenti.", [{
            "type": "client_card", "title": voce.nome or "Trattamento",
            "fields": [{"label": "ID", "value": voce.id}, {"label": "Finalità", "value": voce.finalita}],
        }, {
            "type": "actions", "items": [{
                "label": "Conferma eliminazione trattamento", "prompt": f"Conferma eliminazione trattamento {nonce}",
            }],
        }])
    except TrattamentoModificato as exc:
        return risposta(str(exc))
    except KeyError:
        return risposta("Il trattamento indicato non è più disponibile.")
    except Exception:
        current_app.logger.exception("Eliminazione del trattamento non confermata")
        return risposta("Esito da verificare nel Registro dei trattamenti.")


def _leggi_campi(testo, *, modifica=False):
    campi = {}
    riepilogo = []
    for parte in testo.split(";"):
        if not parte.strip():
            continue
        etichetta, separatore, valore = parte.partition(":")
        etichetta, valore = etichetta.strip().casefold(), valore.strip()
        chiave = "attivo" if modifica and etichetta == "attivo" else _CAMPI.get(etichetta)
        if not separatore or not chiave or chiave in campi or not valore or len(valore) > 2000:
            raise ValueError("Usa campi distinti nel formato «nome: valore», separati da punto e virgola.")
        if chiave in {"trasferimento_extra_ue", "attivo"}:
            if valore.casefold() not in {"sì", "si", "no"}:
                raise ValueError("Per i campi booleani indica sì oppure no.")
            campi[chiave] = valore.casefold() != "no"
        else:
            campi[chiave] = valore
        riepilogo.append({"label": etichetta.capitalize(), "value": valore})
    return campi, riepilogo


def _modifica_trattamento(risposta, runtime, utente, modifica, conferma):
    from flask import current_app, session
    from pct.privacy import TrattamentoModificato

    ambito = "modifica_trattamento"
    contesto = [str(utente.id), session.get("tenant_slug")]
    try:
        if conferma:
            percorso = percorso_conferma(ambito, conferma[1].casefold())
            try:
                proposta = json.loads(percorso.read_text(encoding="utf-8"))
            except FileNotFoundError:
                return risposta("La conferma non è più disponibile.")
            if proposta["contesto"] != contesto or time.time() - proposta["creato"] > TTL:
                return risposta("La conferma non è più valida. Riapri la proposta.")
            voce = runtime["get_trattamenti"]().aggiorna(
                proposta["id"], revisione_attesa=proposta["revisione"], **proposta["campi"],
            )
            audit = runtime.get("audit")
            if callable(audit):
                audit("privacy.registro.modifica", "trattamento", voce.id)
            return risposta("Trattamento aggiornato.", [{"type": "actions", "items": [{
                "label": "Apri il trattamento", "prompt": f"Mostra il trattamento privacy id {voce.id}",
            }]}])

        campi, riepilogo = _leggi_campi(modifica[2], modifica=True)
        if not campi:
            return risposta("Indica almeno un campo da modificare.")
        id_richiesto = modifica[1].casefold()
        esatti = [voce for voce in runtime["get_trattamenti"]().tutti() if voce.id.casefold() == id_richiesto]
        if len(esatti) != 1:
            return risposta("Il trattamento indicato non è disponibile.")
        voce = esatti[0]
        nonce = secrets.token_hex(12)
        crea_conferma(ambito, nonce, {
            "contesto": contesto, "creato": time.time(), "id": voce.id,
            "revisione": voce.revisione, "campi": campi,
        })
        return risposta("Verifica i campi e conferma la modifica.", [
            {"type": "client_card", "title": voce.nome, "fields": [{"label": "ID", "value": voce.id}, *riepilogo]},
            {"type": "actions", "items": [{
                "label": "Conferma modifica trattamento", "prompt": f"Conferma modifica trattamento {nonce}",
            }]},
        ])
    except (ValueError, TrattamentoModificato) as exc:
        return risposta(str(exc))
    except KeyError:
        return risposta("Il trattamento indicato non è più disponibile.")
    except Exception:
        current_app.logger.exception("Modifica del trattamento non confermata")
        return risposta("Esito da verificare nel Registro dei trattamenti.")
