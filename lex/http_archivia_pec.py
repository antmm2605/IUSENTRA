"""Archiviazione confermata del MIME PEC con il flusso nativo del gestionale."""
from __future__ import annotations

import json
import re
import secrets
import time
from hashlib import sha256

from flask import current_app, g, session

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_AMBITO = "archivia_pec_fascicolo"
_RICHIESTA = re.compile(r"(?:archivia|salva) (?:la )?pec audit id ([a-z0-9_-]+)(?: nel fascicolo (.+))?", re.I)
_DESTINAZIONE = re.compile(r"(?:nel fascicolo|fascicolo) (.+)", re.I)
_CONFERMA = re.compile(r"conferma archiviazione pec ([a-f0-9]{24})", re.I)


def archivia_pec_http_payload(question: str, *, precedente: str = "") -> dict | None:
    testo = question.strip().rstrip(".?!")
    richiesta = _RICHIESTA.fullmatch(testo)
    riferimento = richiesta[2] if richiesta else None
    if not richiesta and (destinazione := _DESTINAZIONE.fullmatch(testo)):
        richiesta_precedente = _RICHIESTA.fullmatch(precedente.strip().rstrip(".?!"))
        if richiesta_precedente and not richiesta_precedente[2]:
            richiesta = richiesta_precedente
            riferimento = destinazione[1]
    conferma = _CONFERMA.fullmatch(testo)
    if not (richiesta or conferma):
        return None

    from web.blueprints.pec_pipeline_api import _actor, _repo, _tenant_id
    from web.helpers import get_fascicoli

    def risposta(messaggio: str, scheda: dict | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type=_AMBITO)
        if scheda:
            payload["lex_unified_chat"] = {"engine": "Comunicazioni", "renderer_blocks": [scheda]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("messaggi.leggi", "fascicoli.leggi", "fascicoli.scrivi")):
        return risposta("Il profilo attivo non consente di archiviare PEC nei fascicoli.")

    identita = {"utente": str(utente.id), "studio": _tenant_id(), "sessione_studio": session.get("tenant_slug")}
    try:
        if conferma:
            percorso = percorso_conferma(_AMBITO, conferma[1].lower())
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (any(proposta.get(k) != v for k, v in identita.items())
                    or time.time() - proposta["creato"] > TTL):
                return risposta("La conferma non è più valida. Riapri la proposta.")
            fascicoli = fascicoli_per_riferimento(get_fascicoli(), "", proposta["fascicolo"])
            if len(fascicoli) != 1 or _destinazione(fascicoli[0]) != proposta["destinazione"]:
                return risposta("I dati del fascicolo sono cambiati. Riapri la proposta.")
            repo = _repo()
            verifica = _riscontro_fascicolo_pec(repo.get_message_detail(proposta["pec"]), fascicoli[0])
            if verifica.pop("conflitti") or verifica != proposta.get("riscontro"):
                return risposta("I dati del controllo PEC sono cambiati. Riapri la proposta.")
            percorso.unlink()
            esito = repo.save_to_fascicolo(
                proposta["pec"], fascicolo_id=proposta["fascicolo"], actor=_actor(),
                expected_mime_sha256=proposta["impronta"],
            )
            if not esito.get("ok"):
                return risposta("Il gestionale non ha completato l’archiviazione. Verifica il messaggio e il fascicolo.")
            scheda = _scheda("PEC archiviata", [(k, v) for k, v in proposta["destinazione"].items() if v])
            scheda["actions"] = [
                {"label": "Apri il documento archiviato", "href": esito["document_href"]},
                {"label": "Apri il fascicolo", "href": esito["fascicolo_href"]},
            ]
            messaggio = esito["message"]
            if (esito.get("documenti_fascicolo") or {}).get("ok") is False:
                messaggio += " Il gestionale segnala un problema nell’archiviazione degli allegati."
            return risposta(messaggio, scheda)

        if not riferimento:
            return risposta("Per questa PEC, rispondi con «nel fascicolo ID …» oppure con «nel fascicolo RG …» seguito dall’ufficio giudiziario.")
        fascicoli = fascicoli_per_riferimento(get_fascicoli(), riferimento.strip(' “”«»"'))
        if len(fascicoli) != 1:
            return risposta("Indica un solo fascicolo visibile. Puoi usare l’ID oppure il RG con l’ufficio giudiziario.")
        fascicolo = fascicoli[0]
        destinazione = _destinazione(fascicolo)
        repo = _repo()
        verifica = _riscontro_fascicolo_pec(repo.get_message_detail(richiesta[1]), fascicolo)
        raw, messaggio = repo.original_mime(richiesta[1])
        intestazioni = json.loads(messaggio["metadata_json"] or "{}").get("headers") or {}
        scheda = _scheda(str(intestazioni.get("subject") or "PEC"), [
            *destinazione.items(),
            ("RG rilevato nella PEC", verifica["rg"]),
            ("Ufficio rilevato nella PEC", verifica["ufficio"]),
            ("Riscontro PEC e fascicolo", verifica["esito"]),
        ])
        if verifica.pop("conflitti"):
            scheda["actions"] = [{"label": "Apri il controllo PEC", "href": f"/email/?audit_id={richiesta[1]}"}]
            if azione_pst := _azione_verifica_pst(fascicolo):
                scheda["actions"].append(azione_pst)
            return risposta("I dati della PEC e del fascicolo sono discordanti. Verificali nel controllo PEC prima di archiviare.", scheda)
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {
            **identita, "creato": time.time(), "pec": richiesta[1], "fascicolo": str(fascicolo.id),
            "impronta": sha256(raw).hexdigest(), "destinazione": destinazione, "riscontro": verifica,
        })
        scheda["actions"] = [{"label": "Conferma archiviazione PEC", "kind": "mutation",
                              "requires_confirmation": True, "prompt": f"Conferma archiviazione PEC {nonce}"}]
        if azione_pst := _azione_verifica_pst(fascicolo):
            scheda["actions"].insert(0, azione_pst)
        return risposta("Verifica l’oggetto della PEC e il fascicolo prima di archiviare il MIME originale con gli allegati disponibili.", scheda)
    except FileNotFoundError:
        return risposta("La conferma non è più valida. Riapri la proposta.")
    except KeyError:
        return risposta("La PEC o la conferma non è più disponibile nello studio attivo.")
    except Exception:
        current_app.logger.exception("Archiviazione PEC tramite Lex non completata")
        return risposta("Verifica il messaggio e il fascicolo nel gestionale prima di ripetere l’operazione.")


def _destinazione(fascicolo) -> dict[str, str]:
    return {
        "Fascicolo": fascicolo.titolo,
        "ID fascicolo": str(fascicolo.id),
        "RG": fascicolo.rg_completo,
        "Ufficio giudiziario": fascicolo.tribunale,
        "Cliente": fascicolo.nome_cliente,
    }


def _azione_verifica_pst(fascicolo) -> dict | None:
    identificativo = str(fascicolo.id)
    if (fascicolo.numero_rg and fascicolo.anno_rg and (fascicolo.tribunale or fascicolo.codice_ufficio_portale)
            and re.fullmatch(r"[a-zA-Z0-9_-]+", identificativo)):
        return {"label": "Verifica il fascicolo con PolisWeb",
                "prompt": f"Verifica il fascicolo id {identificativo} con PolisWeb"}
    return None


def _riscontro_fascicolo_pec(dettaglio: dict, fascicolo) -> dict:
    from pct.pec_case_identity import case_identity_evidence

    dati_letti = (dettaglio.get("parsed") or {}).get("procedural_profile") or {}
    profilo_salvato = (dettaglio.get("validation_report") or {}).get("procedural_profile") or {}
    profilo = {**dati_letti, **{k: v for k, v in profilo_salvato.items() if v}}
    evidenza = case_identity_evidence(profilo, fascicolo)
    conflitti = list(evidenza["conflicts"])
    collegato = str((dettaglio.get("message") or {}).get("linked_fascicolo_id") or "")
    if collegato and collegato != str(fascicolo.id):
        conflitti.append("La PEC risulta già collegata a un altro fascicolo")
    if conflitti:
        esito = " · ".join(conflitti)
    elif evidenza["rg_match"] and evidenza["office_match"]:
        esito = "RG e ufficio giudiziario coincidono con i dati del gestionale"
    elif evidenza["rg_match"]:
        esito = "RG coincidente. Ufficio giudiziario da verificare"
    elif evidenza["office_match"]:
        esito = "Ufficio giudiziario coincidente. RG da verificare"
    else:
        esito = "Dati della PEC insufficienti per confrontare RG e ufficio giudiziario"
    return {
        "rg": str(profilo.get("numero_ruolo_certificato") or profilo.get("numero_rg") or ""),
        "ufficio": str(profilo.get("ufficio") or ""),
        "esito": esito,
        "conflitti": conflitti,
    }


_ALLEGATI_MANCANTI = re.compile(
    r"(?:prepara la richiesta per gli allegati mancanti|richiedi (?:gli allegati mancanti|l[’']allegato mancante))"
    r" (?:della |per la )?pec audit id ([a-z0-9_-]+)", re.I,
)


def allegati_mancanti_pec_http_payload(question: str) -> dict | None:
    richiesta = _ALLEGATI_MANCANTI.fullmatch(question.strip().rstrip(".?!"))
    if not richiesta:
        return None

    from web.blueprints.pec_pipeline_api import _actor, _repo
    from web.services.tenant_paths import TenantDataPathError

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("messaggi.leggi", "messaggi.scrivi")):
        messaggio = "Il profilo attivo non consente di preparare richieste dalla casella PEC."
    else:
        try:
            esito = _repo().request_missing_attachment(richiesta[1], actor=_actor())
            messaggio = esito["message"]
            if esito.get("missing"):
                messaggio += " La richiesta è stata registrata nel controllo PEC. Nessun messaggio è stato inviato."
        except (KeyError, TenantDataPathError):
            messaggio = "La PEC non è disponibile nello studio attivo."
    return direct_answer_payload(question, messaggio, query_type="pec_allegati_mancanti")


_SCADENZE = re.compile(
    r"(?:mostra|leggi|verifica) (?:le scadenze|la proposta di scadenza) della pec audit id ([a-z0-9_-]+)", re.I,
)


_CONFERMA_SCADENZA = re.compile(r"conferma registrazione scadenza pec ([a-f0-9]{24})", re.I)


def scadenze_pec_http_payload(question: str) -> dict | None:
    richiesta = _SCADENZE.fullmatch(question.strip().rstrip(".?!"))
    conferma = _CONFERMA_SCADENZA.fullmatch(question.strip().rstrip(".?!"))
    if not (richiesta or conferma):
        return None

    from web.blueprints.pec_pipeline_api import _actor, _notify_pec_deadline, _repo, _tenant_id
    from web.services.tenant_paths import TenantDataPathError

    def risposta(messaggio: str, schede: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="pec_scadenze")
        if schede:
            payload["lex_unified_chat"] = {"engine": "Comunicazioni", "renderer_blocks": schede}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("messaggi.leggi", "scadenziario.leggi")):
        return risposta("Il profilo attivo non consente di consultare le proposte di scadenza della PEC.")

    puo_registrare = all(utente.ha_permesso(p) for p in ("scadenziario.scrivi", "agenda.scrivi"))
    identita = {"utente": str(getattr(utente, "id", "")), "studio": _tenant_id()}
    try:
        if conferma:
            if not puo_registrare:
                return risposta("Servono i permessi di scrittura su Scadenziario e Agenda.")
            percorso = percorso_conferma("scadenza_pec", conferma[1].lower())
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if any(proposta.get(k) != v for k, v in identita.items()) or time.time() - proposta["creato"] > TTL:
                return risposta("La conferma non è più valida. Riapri la proposta.")
            pec_id = proposta["pec"]
        else:
            pec_id = richiesta[1]

        repo = _repo(read_only=not conferma)
        dettaglio = repo.get_message_detail(pec_id)
        report = dettaglio.get("validation_report") or {}
        parsed = dettaglio.get("parsed") or {}
        messaggio_pec = dettaglio.get("message") or {}
        fascicolo_id = str(messaggio_pec.get("linked_fascicolo_id") or "")
        if fascicolo_id:
            from web.helpers import get_fascicoli

            if not utente.ha_permesso("fascicoli.leggi") or not fascicoli_per_riferimento(get_fascicoli(), "", fascicolo_id):
                return risposta("Il fascicolo collegato alla PEC non è accessibile con il profilo attivo.")
        impronta = sha256(json.dumps(
            [parsed, report, fascicolo_id], sort_keys=True, ensure_ascii=False,
        ).encode("utf-8")).hexdigest()
        if conferma:
            if impronta != proposta["impronta"]:
                return risposta("Il controllo PEC o il fascicolo collegato è cambiato. Riapri la proposta.")
            percorso.unlink()
            esito = _notify_pec_deadline(pec_id, repo.schedule_deadline_from_payload(
                pec_id, parsed=parsed, report=report, message=messaggio_pec, actor=_actor(),
            ))
            return risposta(esito.get("message") or (
                "Operazione completata dal gestionale." if esito.get("ok") else "Il gestionale non ha registrato la scadenza."
            ))
    except FileNotFoundError:
        return risposta("La conferma non è più valida. Riapri la proposta.")
    except (KeyError, TenantDataPathError):
        return risposta("La PEC non è disponibile nello studio attivo.")

    proposte = [report.get("deadline_proposal"), *(report.get("hearing_proposals") or [])]
    schede = []
    for proposta in proposte:
        if not isinstance(proposta, dict) or not any(proposta.get(k) for k in ("due_date", "reason")):
            continue
        scheda = _scheda(proposta.get("title") or "Proposta dal controllo PEC", [
            ("Data proposta", proposta.get("due_date")),
            ("Ora", proposta.get("event_time")),
            ("Tipo", proposta.get("deadline_kind")),
            ("Evento di origine", proposta.get("source_event_type")),
            ("Data dell’evento", proposta.get("source_event_at")),
            ("Motivazione del controllo", proposta.get("reason")),
        ])
        if scheda not in schede:
            schede.append(scheda)

    fonte = {"type": "actions", "title": "Fonte", "items": [
        {"label": "Apri il MIME PEC originale", "href": f"/api/pec/messages/{pec_id}/mime"},
    ]}
    if not schede:
        return risposta("Il controllo PEC disponibile non contiene una proposta di scadenza o di udienza.", [fonte])
    primaria = report.get("deadline_proposal") or {}
    testo_proposta = "Queste date provengono dal controllo PEC. Per verificare la decorrenza e la data, consulta il documento originale."
    if puo_registrare and isinstance(primaria, dict) and primaria.get("auto_create") and primaria.get("due_date"):
        testo_proposta += " La conferma applica il flusso del gestionale alle date operative individuate nella PEC, comprese le eventuali udienze."
        nonce = secrets.token_hex(12)
        crea_conferma("scadenza_pec", nonce, {
            **identita, "creato": time.time(), "pec": pec_id, "impronta": impronta,
        })
        schede[0]["actions"] = [{
            "label": "Conferma registrazione da PEC", "prompt": f"Conferma registrazione scadenza PEC {nonce}",
            "kind": "mutation", "requires_confirmation": True,
        }]
    return risposta(testo_proposta, [*schede, fonte])


_RIESAME = re.compile(r"(?:riesegui il controllo|aggiorna il controllo) della pec audit id ([a-z0-9_-]+)", re.I)
_CONFERMA_RIESAME = re.compile(r"conferma riesame pec ([a-f0-9]{24})", re.I)


def riesame_pec_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".?!")
    richiesta = _RIESAME.fullmatch(testo)
    conferma = _CONFERMA_RIESAME.fullmatch(testo)
    if not (richiesta or conferma):
        return None

    from web.blueprints.pec_pipeline_api import _actor, _repo, _tenant_id
    from web.services.tenant_paths import TenantDataPathError

    ambito = "riesame_pec"

    def risposta(messaggio: str, scheda: dict | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type=ambito)
        if scheda:
            payload["lex_unified_chat"] = {"engine": "Comunicazioni", "renderer_blocks": [scheda]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("messaggi.leggi", "messaggi.scrivi")):
        return risposta("Il profilo attivo non consente di aggiornare il controllo PEC.")
    identita = {"utente": str(utente.id), "studio": _tenant_id()}

    try:
        if conferma:
            percorso = percorso_conferma(ambito, conferma[1].lower())
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if any(proposta.get(k) != v for k, v in identita.items()) or time.time() - proposta["creato"] > TTL:
                return risposta("La conferma non è più valida. Riapri la proposta.")
            pec_id = proposta["pec"]
        else:
            pec_id = richiesta[1]

        repo = _repo(read_only=not conferma)
        messaggio = repo.get_message_detail(pec_id)["message"]
        impronta = messaggio.get("mime_sha256")
        if not impronta:
            return risposta("Il MIME originale della PEC non è disponibile.")

        if conferma:
            if impronta != proposta["impronta"]:
                return risposta("Il MIME originale è cambiato. Riapri la proposta.")
            percorso.unlink()
            esito = repo.refresh_message_analysis(pec_id, actor=_actor())
            if not esito.get("ok"):
                return risposta("Controllo PEC non aggiornato. Verifica il messaggio originale nel gestionale.")
            scheda = {"type": "actions", "title": "Controllo PEC aggiornato", "items": [
                {"label": "Apri il MIME PEC originale", "href": f"/api/pec/messages/{pec_id}/mime"},
            ]}
            if utente.ha_permesso("scadenziario.leggi"):
                scheda["items"].append({
                    "label": "Mostra proposta di scadenza",
                    "prompt": f"Mostra la proposta di scadenza della PEC audit ID {pec_id}",
                })
            return risposta("Controllo PEC aggiornato sul messaggio e sugli allegati originali.", scheda)

        intestazioni = (messaggio.get("metadata") or {}).get("headers") or {}
        scheda = _scheda(intestazioni.get("subject") or "PEC", [("ID audit", pec_id)])
        nonce = secrets.token_hex(12)
        crea_conferma(ambito, nonce, {
            **identita, "creato": time.time(), "pec": pec_id, "impronta": impronta,
        })
        scheda["actions"] = [{
            "label": "Conferma riesame PEC", "prompt": f"Conferma riesame PEC {nonce}",
            "kind": "mutation", "requires_confirmation": True,
        }]
        return risposta("Il controllo rilegge il MIME e gli allegati e aggiorna gli esiti e i collegamenti del gestionale.", scheda)
    except FileNotFoundError:
        return risposta("La conferma non è più valida. Riapri la proposta.")
    except (KeyError, TenantDataPathError):
        return risposta("La PEC non è disponibile nello studio attivo.")


_RAPPORTO = re.compile(r"(?:mostra|leggi|apri) (?:il )?(?:rapporto|esito) (?:di |del )?controllo della pec audit id ([a-z0-9_-]+)", re.I)
_GRAVITA = {"ok": "Regolare", "info": "Informazione", "warning": "Attenzione", "danger": "Criticità"}


def rapporto_pec_http_payload(question: str) -> dict | None:
    richiesta = _RAPPORTO.fullmatch(question.strip().rstrip(".?!"))
    if not richiesta:
        return None

    from web.blueprints.pec_pipeline_api import _repo
    from web.services.tenant_paths import TenantDataPathError

    def risposta(messaggio: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="pec_rapporto")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Comunicazioni", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("messaggi.leggi"):
        return risposta("Il profilo attivo non consente di consultare il controllo PEC.")

    pec_id = richiesta[1]
    try:
        dettaglio = _repo(read_only=True).get_message_detail(pec_id)
    except (KeyError, TenantDataPathError):
        return risposta("La PEC non è disponibile nello studio attivo.")

    fonte = {"type": "actions", "title": "Fonte", "items": [
        {"label": "Apri il MIME PEC originale", "href": f"/api/pec/messages/{pec_id}/mime"},
    ]}
    if utente.ha_permesso("messaggi.scrivi"):
        fonte["items"].append({
            "label": "Riesegui il controllo PEC", "prompt": f"Riesegui il controllo della PEC audit ID {pec_id}",
        })
    if utente.ha_permesso("fascicoli.leggi"):
        fonte["items"].append({
            "label": "Mostra i fascicoli collegati o candidati",
            "prompt": f"Mostra i fascicoli candidati della PEC audit ID {pec_id}",
        })
    report = dettaglio.get("validation_report") or {}
    if not report:
        return risposta("Il gestionale non ha ancora un rapporto di controllo per questa PEC.", [fonte])

    messaggio = dettaglio.get("message") or {}
    headers = (messaggio.get("metadata") or {}).get("headers") or {}
    gravita = report.get("severity")
    scheda = _scheda(headers.get("subject") or "Rapporto di controllo PEC", [
        ("Esito", _GRAVITA.get(gravita, gravita)),
        ("Evento rilevato", report.get("event_type")),
        ("Data controllo", report.get("generated_at")),
        ("Stato delle firme", messaggio.get("signature_status")),
    ])
    blocchi = [scheda]
    for rilievo in report.get("issues") or []:
        if not isinstance(rilievo, dict):
            continue
        livello = rilievo.get("severity")
        blocchi.append(_scheda(rilievo.get("title") or rilievo.get("code") or "Rilievo", [
            ("Gravità", _GRAVITA.get(livello, livello)),
            ("Dettaglio", rilievo.get("detail")),
            ("Priorità", rilievo.get("priority")),
            ("Bloccante", "Sì" if rilievo.get("blocking") else None),
        ]))
    for allegato in dettaglio.get("attachments") or []:
        if isinstance(allegato, dict) and allegato.get("filename"):
            blocchi.append(_scheda(allegato["filename"], [
                ("Classificazione", allegato.get("classification")),
                ("Stato della firma", allegato.get("signature_status")),
            ]))
    return risposta("Ho recuperato il rapporto del controllo PEC registrato nel gestionale.", [*blocchi, fonte])


_ACQUISIZIONE = re.compile(r"(?:acquisisci|esegui il controllo della) (?:la )?pec(?: locale)? id ([a-z0-9_-]+)", re.I)
_CONFERMA_ACQUISIZIONE = re.compile(r"conferma acquisizione pec ([a-f0-9]{24})", re.I)


def acquisizione_pec_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".?!")
    richiesta = _ACQUISIZIONE.fullmatch(testo)
    conferma = _CONFERMA_ACQUISIZIONE.fullmatch(testo)
    if not (richiesta or conferma):
        return None

    from web.blueprints.pec_pipeline_api import _local_email_for_acquisition, _tenant_id, pec_acquire_legacy_email
    from web.services.tenant_paths import TenantDataPathError

    ambito = "acquisizione_pec"

    def risposta(messaggio: str, scheda: dict | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type=ambito)
        if scheda:
            payload["lex_unified_chat"] = {"engine": "Comunicazioni", "renderer_blocks": [scheda]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("messaggi.leggi", "messaggi.scrivi")):
        return risposta("Il profilo attivo non consente di acquisire PEC.")
    identita = {"utente": str(utente.id), "studio": _tenant_id()}
    try:
        if conferma:
            percorso = percorso_conferma(ambito, conferma[1].lower())
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if any(proposta.get(k) != v for k, v in identita.items()) or time.time() - proposta["creato"] > TTL:
                return risposta("La conferma non è più valida. Riapri la proposta.")
            percorso.unlink()
            esito = current_app.make_response(pec_acquire_legacy_email(
                proposta["email"], expected_mime_sha256=proposta["impronta"],
            )).get_json() or {}
            if not esito.get("ok"):
                return risposta(esito.get("message") or "Il gestionale non ha acquisito la PEC.")
            pec_id = str(esito.get("pec_message_id") or "")
            if not re.fullmatch(r"[a-zA-Z0-9_-]+", pec_id):
                return risposta("Il gestionale ha elaborato la PEC. Il rapporto di controllo non è disponibile.")
            scheda = {"type": "actions", "title": "PEC acquisita", "items": [
                {"label": "Leggi il rapporto di controllo",
                 "prompt": f"Leggi il rapporto di controllo della PEC audit ID {pec_id}"},
            ]}
            return risposta(esito["message"], scheda)

        email_id = richiesta[1]
        email_obj, raw_mime, fonte = _local_email_for_acquisition(email_id)
        if not email_obj or not raw_mime:
            return risposta("Il MIME locale non è disponibile. Verifica la PEC nella casella.")
        scheda = _scheda(email_obj.oggetto or "PEC locale", [
            ("Mittente", email_obj.mittente), ("Provenienza MIME", fonte),
        ])
        nonce = secrets.token_hex(12)
        crea_conferma(ambito, nonce, {
            **identita, "creato": time.time(), "email": email_id, "impronta": sha256(raw_mime).hexdigest(),
        })
        scheda["actions"] = [{
            "label": "Conferma acquisizione PEC", "prompt": f"Conferma acquisizione PEC {nonce}",
            "kind": "mutation", "requires_confirmation": True,
        }]
        return risposta("L’acquisizione avvia il controllo PEC e può aggiornare Agenda e Scadenziario.", scheda)
    except FileNotFoundError:
        return risposta("La conferma non è più valida. Riapri la proposta.")
    except TenantDataPathError:
        return risposta("La PEC non è disponibile nello studio attivo.")


_FASCICOLI_PEC = re.compile(r"(?:mostra|cerca|leggi) (?:i )?fascicoli (?:candidati|collegati) (?:alla|della) pec audit id ([a-z0-9_-]+)", re.I)


def fascicoli_pec_http_payload(question: str) -> dict | None:
    richiesta = _FASCICOLI_PEC.fullmatch(question.strip().rstrip(".?!"))
    if not richiesta:
        return None

    from urllib.parse import quote

    from web.blueprints.pec_pipeline_api import _repo
    from web.helpers import get_fascicoli
    from web.services.tenant_paths import TenantDataPathError

    def risposta(messaggio: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="pec_fascicoli")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Comunicazioni", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("messaggi.leggi", "fascicoli.leggi")):
        return risposta("Il profilo attivo non consente di consultare i fascicoli della PEC.")
    pec_id = richiesta[1]
    try:
        dettaglio = _repo(read_only=True).get_message_detail(pec_id)
    except (KeyError, TenantDataPathError):
        return risposta("La PEC non è disponibile nello studio attivo.")

    collegamento = dettaglio.get("fascicolo_link") or {}
    collegato = str((dettaglio.get("message") or {}).get("linked_fascicolo_id") or "")
    candidati = {str(c["id"]): c for c in collegamento.get("candidates") or [] if isinstance(c, dict) and c.get("id")}
    gestore = get_fascicoli()
    schede = []
    for identificativo in dict.fromkeys([collegato, *candidati]):
        if not identificativo:
            continue
        fascicoli = fascicoli_per_riferimento(gestore, "", identificativo)
        if len(fascicoli) != 1:
            continue
        fascicolo = fascicoli[0]
        stato = "Collegato alla PEC" if identificativo == collegato else "Candidato dal controllo PEC"
        evidenza = candidati.get(identificativo) or {}
        scheda = _scheda(fascicolo.titolo, [
            ("Stato", stato), ("RG", fascicolo.rg_completo),
            ("Ufficio giudiziario", fascicolo.tribunale), ("Cliente", fascicolo.nome_cliente),
            ("Motivi della proposta", ", ".join(str(motivo) for motivo in evidenza.get("reasons") or [])),
            ("Difformità rilevate", "Sì" if evidenza.get("identity_conflicts") else None),
        ])
        scheda["actions"] = [{"label": "Apri il fascicolo", "href": f"/fascicoli/{quote(identificativo, safe='')}"}]
        if azione_pst := _azione_verifica_pst(fascicolo):
            scheda["actions"].append(azione_pst)
        if utente.ha_permesso("fascicoli.scrivi") and re.fullmatch(r"[a-zA-Z0-9_-]+", identificativo):
            scheda["actions"].append({
                "label": "Proponi archiviazione nel fascicolo",
                "prompt": f"Archivia la PEC audit ID {pec_id} nel fascicolo ID {identificativo}",
            })
        schede.append(scheda)
    if not schede:
        return risposta("Il controllo PEC non mostra fascicoli collegati o candidati visibili con il profilo attivo.")
    return risposta("Ho recuperato i fascicoli visibili segnalati dal controllo PEC. Verifica cliente, RG e ufficio giudiziario.", schede)
