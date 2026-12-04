"""Lettura delle lavorazioni della redazione del Sito Studio."""
from __future__ import annotations

import json
import re
import secrets
import time

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda
from .http_modifica_contenuti_sito import _AMBITO as AMBITO_CONTENUTI, _revisione

_RICHIESTA = re.compile(
    r"(?:mostra(?:mi)?|leggi|elenca|consulta) (?:la |le )?"
    r"(?:lavorazion[ei] redazional[ei]|redazione(?: ai)?) del sito (?:dello studio|studio)"
    r"(?: (?:id (?P<id>[1-9][0-9]{0,17})|pagina (?P<pagina>[1-9][0-9]{0,8})))?[.!?]?", re.I,
)
_AMBITO_BOZZA = "bozza_da_redazione_sito"
_BOZZA = re.compile(
    r"crea (?:una )?bozza(?: articolo)? dalla lavorazione redazionale del sito (?:dello studio|studio)"
    r" id ([1-9][0-9]{0,17})[.!?]?", re.I,
)
_GENERA = re.compile(
    r'(?:avvia|genera|prepara) (?:una )?lavorazione redazionale del sito (?:dello studio|studio)'
    r' (?:su|per) (?:"([^"\r\n]+)"|“([^”\r\n]+)”|«([^»\r\n]+)»)'
    r'(?:\s+(\{[\s\S]*\}))?[.!?]?', re.I,
)
_CAMPI_GENERAZIONE = {
    "area_diritto": "Area di diritto", "pubblico_destinatario": "Destinatari",
    "tono": "Tono", "lunghezza": "Lunghezza", "servizio_collegato": "Servizio collegato",
    "parole_chiave_seo": "Parole chiave SEO", "call_to_action": "Invito al contatto",
    "fonte_manual": "Fonte indicata", "note_interne": "Note interne",
}
_PUBBLICA = re.compile(
    r"pubblica (?:l[’'])?articolo redazionale del sito (?:dello studio|studio)"
    r" id ([1-9][0-9]{0,17})[.!?]?", re.I,
)
_COPERTINA = re.compile(
    r"genera (?:la )?copertina (?:dell[’']articolo|per l[’']articolo) redazionale del sito (?:dello studio|studio)"
    r" id ([1-9][0-9]{0,17})[.!?]?", re.I,
)
_CONFERMA = re.compile(
    r"conferma (?P<azione>bozza|generazione|pubblicazione|copertina) redazione sito "
    r"(?P<nonce>[a-f0-9]{24})[.!?]?", re.I,
)
_DIMENSIONE = 12


def redazione_sito_studio_http_payload(question: str) -> dict | None:
    richiesta = _RICHIESTA.fullmatch(question.strip())
    bozza = _BOZZA.fullmatch(question.strip())
    genera = _GENERA.fullmatch(question.strip())
    pubblica = _PUBBLICA.fullmatch(question.strip())
    copertina = _COPERTINA.fullmatch(question.strip())
    conferma = _CONFERMA.fullmatch(question.strip())
    if not (richiesta or bozza or genera or pubblica or copertina or conferma):
        return None

    from flask import current_app, g
    from werkzeug.exceptions import Forbidden
    from pct.sync import FileLock
    from web.services.react_sito_studio_ai_bridge import _severity_label, _status_label
    from web.services.react_sito_studio_bridge import _article_public_href, _body_plain_text
    from web.services.studio_site_ai_runtime import (
        create_article_draft_from_job, generate_ai_article_job, generate_article_cover, publish_ai_article,
    )
    from web.services.studio_site_runtime import (
        _tenant_context_from_request, find_site_for_current_tenant, studio_site_repository,
    )

    def risposta(testo, schede=(), azioni=()):
        payload = direct_answer_payload(question, testo, query_type="redazione_sito_studio")
        blocchi = list(schede)
        if azioni:
            blocchi.append({"type": "actions", "items": list(azioni)})
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Sito Studio IUSENTRA", "renderer_blocks": blocchi}
        return payload

    def scheda_lavorazione(riga, campi=()):
        esito = riga.get("result_json") or {}
        return _scheda(esito.get("title") or riga.get("topic") or "Lavorazione redazionale", [
            ("ID", riga["id"]), ("Argomento", riga.get("topic")), ("Stato", _status_label(riga.get("status"))),
            ("Creata il", riga.get("created_at")), ("Creata da", riga.get("created_by")),
            *campi,
        ])

    try:
        sito = find_site_for_current_tenant()
        if not sito and not (genera or conferma):
            return risposta("Lo studio attivo non ha ancora un sito configurato.")
        site_id = int(sito["id"]) if sito else None
        repo = studio_site_repository()
        azioni = [{"label": "Apri redazione del sito", "href": "/sito-studio/redazione-ai"}]
        if bozza or genera or pubblica or copertina or conferma:
            utente_id = str(g.utente_corrente.id)
            contesto = [utente_id, site_id]
            contesto_generazione = [utente_id, _tenant_context_from_request(require_tenant=True)["tenant_slug"]]
            if conferma:
                percorso = percorso_conferma(_AMBITO_BOZZA, conferma["nonce"].casefold())
                try:
                    dati = json.loads(percorso.read_text(encoding="utf-8"))
                except FileNotFoundError:
                    return risposta("La conferma non è più disponibile.")
                operazioni = {"generazione": "generazione", "pubblica": "pubblicazione", "copertina": "copertina"}
                azione = next((nome for chiave, nome in operazioni.items() if chiave in dati), "bozza")
                if conferma["azione"].casefold() != azione:
                    return risposta("La conferma non corrisponde all’operazione proposta.")
                atteso = contesto_generazione if "generazione" in dati else contesto
                if dati["contesto"] != atteso or time.time() - dati["creato"] > TTL:
                    return risposta("La conferma non è valida per la sessione attiva.")
                if not sito and "generazione" not in dati:
                    return risposta("Lo studio attivo non ha ancora un sito configurato.")
                if "pubblica" in dati or "copertina" in dati:
                    lock = percorso_conferma(AMBITO_CONTENUTI, f"studio-{site_id}")
                    with FileLock(str(lock)):
                        if not percorso.exists():
                            return risposta("La conferma non è più disponibile.")
                        articolo_id = dati.get("pubblica") or dati["copertina"]
                        articolo = repo.get_article(site_id, articolo_id)
                        sito_corrente = repo.get_site_by_id(site_id)
                        if (
                            _revisione(articolo) != dati["revisione"]
                            or _revisione(sito_corrente) != dati["sito"]
                        ):
                            return risposta("L’articolo o le impostazioni del sito sono cambiati. Riapri la proposta.")
                        try:
                            if "copertina" in dati:
                                esito = generate_article_cover(articolo_id)
                            else:
                                aggiornato = publish_ai_article(articolo_id)
                        except ValueError as exc:
                            return risposta(str(exc))
                        percorso.unlink(missing_ok=True)
                    if "copertina" in dati:
                        immagine = esito.get("asset") or {}
                        if not immagine.get("id") or not (esito.get("article") or {}).get("cover_url"):
                            return risposta("Il gestionale non ha confermato il collegamento della copertina.")
                        azioni.append({
                            "label": "Mostra copertina nella libreria",
                            "prompt": f"Mostra l’immagine del sito dello studio id {immagine['id']}",
                        })
                        return risposta("Copertina SVG associata all’articolo.", [_scheda("Copertina redazionale", [
                            ("ID immagine", immagine["id"]), ("Testo alternativo", immagine.get("alt_text")),
                            ("Avviso", esito.get("warning")),
                        ])], azioni)
                    if aggiornato.get("status") != "published":
                        return risposta("Il gestionale non ha confermato la pubblicazione.")
                    azioni.append({"label": "Apri articolo", "href": f"/sito-studio/articoli/{articolo_id}/modifica"})
                    url_pubblico = _article_public_href(sito_corrente, aggiornato)
                    visibile = bool(sito_corrente.get("is_published") and sito_corrente.get("is_active") and url_pubblico)
                    if visibile:
                        azioni.append({"label": "Apri articolo pubblico", "href": url_pubblico})
                    return risposta(
                        "Articolo pubblicato." if visibile else "Articolo segnato come pubblicato. Il sito pubblico è inattivo.",
                        azioni=azioni,
                    )
                if "generazione" in dati:
                    with FileLock(str(percorso)):
                        if not percorso.exists():
                            return risposta("La conferma non è più disponibile.")
                        try:
                            riga = generate_ai_article_job(dati["generazione"])
                        except ValueError as exc:
                            return risposta(str(exc))
                        percorso.unlink(missing_ok=True)
                    return risposta("Lavorazione redazionale generata e pronta per la revisione.", [
                        scheda_lavorazione(riga),
                    ], [{
                        "label": "Mostra la lavorazione generata",
                        "prompt": f"Mostra la lavorazione redazionale del sito dello studio id {riga['id']}",
                    }])
                riga = repo.get_ai_article_job(site_id, dati["id"])
                if _revisione(riga) != dati["revisione"]:
                    return risposta("La lavorazione è cambiata. Riapri la proposta.")
                try:
                    articolo = create_article_draft_from_job(dati["id"], expected_job=riga)
                except ValueError as exc:
                    return risposta(str(exc))
                percorso.unlink(missing_ok=True)
                return risposta("Articolo creato in bozza.", azioni=[
                    {"label": "Apri la bozza dell’articolo", "href": f"/sito-studio/articoli/{articolo['id']}/modifica"},
                ])

            if copertina:
                articolo_id = int(copertina[1])
                articolo = repo.get_article(site_id, articolo_id)
                if articolo is None:
                    return risposta("L’articolo non è disponibile nel sito dello studio attivo.")
                nonce = secrets.token_hex(12)
                crea_conferma(_AMBITO_BOZZA, nonce, {
                    "contesto": contesto, "creato": time.time(), "copertina": articolo_id,
                    "revisione": _revisione(articolo), "sito": _revisione(sito),
                })
                return risposta("Conferma per generare e associare la copertina SVG del gestionale.", [
                    _scheda(articolo["title"], [
                        ("ID articolo", articolo_id), ("Stato", _status_label(articolo.get("status"))),
                        ("Copertina esistente", "Verrà sostituita" if articolo.get("cover_url") else "Assente"),
                    ]),
                ], [{"label": "Conferma generazione copertina", "prompt": f"Conferma copertina redazione sito {nonce}"}])

            if pubblica:
                articolo_id = int(pubblica[1])
                articolo = repo.get_article(site_id, articolo_id)
                if articolo is None:
                    return risposta("L’articolo non è disponibile nel sito dello studio attivo.")
                if articolo.get("status") == "published":
                    return risposta("L’articolo risulta già pubblicato.")
                nonce = secrets.token_hex(12)
                crea_conferma(_AMBITO_BOZZA, nonce, {
                    "contesto": contesto, "creato": time.time(), "pubblica": articolo_id,
                    "revisione": _revisione(articolo), "sito": _revisione(sito),
                })
                visibile = sito.get("is_published") and sito.get("is_active")
                return risposta(
                    "Conferma la pubblicazione dopo aver verificato il testo e le fonti.",
                    [_scheda(articolo["title"], [
                        ("ID articolo", articolo_id), ("Stato", _status_label(articolo.get("status"))),
                        ("Sito pubblico", "Attivo" if visibile else "Inattivo"),
                    ])],
                    [{"label": "Conferma pubblicazione articolo", "prompt": f"Conferma pubblicazione redazione sito {nonce}"}],
                )

            if genera:
                argomento = next(valore for valore in genera.groups()[:3] if valore is not None).strip()
                if not argomento or len(argomento) > 200:
                    return risposta("Indica un argomento da 1 a 200 caratteri.")
                try:
                    dati = json.loads(genera[4]) if genera[4] else {}
                except ValueError:
                    return risposta("I parametri non formano un oggetto JSON valido.")
                if not isinstance(dati, dict) or set(dati) - _CAMPI_GENERAZIONE.keys():
                    return risposta("Usa solo i parametri previsti dalla redazione.", [
                        _scheda("Campi disponibili", [(label, campo) for campo, label in _CAMPI_GENERAZIONE.items()]),
                    ])
                if any(not isinstance(valore, str) or len(valore) > 1000 for valore in dati.values()):
                    return risposta("Indica valori di testo fino a 1000 caratteri per i parametri.")
                nonce = secrets.token_hex(12)
                crea_conferma(_AMBITO_BOZZA, nonce, {
                    "contesto": contesto_generazione, "creato": time.time(), "generazione": {"argomento": argomento, **dati},
                })
                return risposta("Conferma per generare il testo da rivedere nella redazione del Sito Studio.", [
                    _scheda("Nuova lavorazione redazionale", [
                        ("Argomento", argomento), *((_CAMPI_GENERAZIONE[campo], valore) for campo, valore in dati.items()),
                    ]),
                ], [{"label": "Conferma generazione redazionale", "prompt": f"Conferma generazione redazione sito {nonce}"}])

            ident = int(bozza[1])
            riga = repo.get_ai_article_job(site_id, ident)
            if riga is None:
                return risposta("La lavorazione non è disponibile nel sito dello studio attivo.")
            articolo_id = int(riga.get("article_id") or 0)
            if articolo_id:
                if repo.get_article(site_id, articolo_id):
                    azioni.append({"label": "Apri articolo collegato", "href": f"/sito-studio/articoli/{articolo_id}/modifica"})
                return risposta("La lavorazione è già associata a un articolo.", azioni=azioni)
            esito = riga.get("result_json") or {}
            if not esito.get("title"):
                return risposta("La lavorazione non contiene un titolo da trasferire alla bozza.")
            nonce = secrets.token_hex(12)
            crea_conferma(_AMBITO_BOZZA, nonce, {
                "contesto": contesto, "creato": time.time(), "id": ident, "revisione": _revisione(riga),
            })
            return risposta("Conferma per creare l’articolo in bozza.", [scheda_lavorazione(riga)], [{
                "label": "Conferma creazione bozza", "prompt": f"Conferma bozza redazione sito {nonce}",
            }])

        if richiesta["id"]:
            riga = repo.get_ai_article_job(site_id, int(richiesta["id"]))
            if riga is None:
                return risposta("La lavorazione non è disponibile nel sito dello studio attivo.")
            esito = riga.get("result_json") or {}
            campi = [(label, esito.get(campo)) for campo, label in (
                ("excerpt", "Estratto"), ("category", "Categoria"), ("tags_csv", "Tag"),
                ("seo_title", "Titolo SEO"), ("seo_description", "Descrizione SEO"),
                ("image_prompt", "Descrizione della copertina"), ("image_alt", "Testo alternativo"),
            )]
            richiesta_salvata = riga.get("payload_json") or {}
            campi.extend((label, richiesta_salvata.get(campo)) for campo, label in _CAMPI_GENERAZIONE.items())
            if esito.get("body_json"):
                campi.append(("Testo della bozza", _body_plain_text(esito["body_json"])))
                campi.append(("Blocchi salvati", json.dumps(esito["body_json"], ensure_ascii=False)))
            articolo = int(riga.get("article_id") or 0)
            collegato = repo.get_article(site_id, articolo) if articolo else None
            if collegato:
                azioni.append({"label": "Apri articolo collegato", "href": f"/sito-studio/articoli/{articolo}/modifica"})
                azioni.append({
                    "label": "Prepara copertina articolo",
                    "prompt": f"Genera la copertina dell’articolo redazionale del sito dello studio id {articolo}",
                })
                if collegato.get("status") != "published":
                    azioni.append({
                        "label": "Prepara pubblicazione articolo",
                        "prompt": f"Pubblica l’articolo redazionale del sito dello studio id {articolo}",
                    })
            if not articolo and esito.get("title"):
                azioni.append({
                    "label": "Prepara creazione bozza",
                    "prompt": f"Crea una bozza dalla lavorazione redazionale del sito dello studio id {riga['id']}",
                })
            schede = [scheda_lavorazione(riga, campi)]
            for controllo in riga.get("risk_checklist_json") or []:
                if isinstance(controllo, dict):
                    schede.append(_scheda(str(controllo.get("area") or "Controllo redazionale").replace("_", " ").capitalize(), [
                        ("Livello", _severity_label(controllo.get("severity"))),
                        ("Segnalazione", controllo.get("message")), ("Suggerimento", controllo.get("suggestion")),
                    ]))
            return risposta("Dettaglio della lavorazione redazionale.", schede, azioni)

        pagina = int(richiesta["pagina"] or 1)
        righe = repo.list_ai_article_jobs(site_id, limit=_DIMENSIONE + 1, offset=(pagina - 1) * _DIMENSIONE)
        base = "Mostra le lavorazioni redazionali del sito dello studio"
        if pagina > 1:
            azioni.append({"label": "Pagina precedente", "prompt": f"{base} pagina {pagina - 1}"})
        if len(righe) > _DIMENSIONE:
            azioni.append({"label": "Pagina successiva", "prompt": f"{base} pagina {pagina + 1}"})
        schede = []
        for riga in righe[:_DIMENSIONE]:
            scheda = scheda_lavorazione(riga)
            scheda["actions"] = [{
                "label": "Mostra lavorazione",
                "prompt": f"Mostra la lavorazione redazionale del sito dello studio id {riga['id']}",
            }]
            schede.append(scheda)
        testo = f"Lavorazioni della redazione del Sito Studio. Pagina {pagina}." if schede else "Nessuna lavorazione in questa pagina."
        return risposta(testo, schede, azioni)
    except Forbidden:
        return risposta("Il profilo attivo non consente di consultare la redazione del Sito Studio.")
    except Exception:
        current_app.logger.exception("Lettura Lex della redazione del Sito Studio non riuscita")
        return risposta("La redazione del Sito Studio è temporaneamente indisponibile.")
