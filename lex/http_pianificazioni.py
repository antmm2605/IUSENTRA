"""Lettura della console Pianificazioni con lo stesso accesso di piattaforma."""
from __future__ import annotations

import json
import re
import secrets
import time

from flask import current_app, g, session, url_for

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_RICHIESTA = re.compile(
    r'(?:mostra(?:mi)?|elenca|leggi|consulta) (?:le |la |lo )?'
    r'(?P<tipo>pianificazioni|pianificazione|stato (?:delle )?pianificazioni|cronologia (?:delle )?pianificazioni'
    r'|esecuzioni (?:delle )?pianificazioni)'
    r'(?: (?P<riferimento>id [a-z0-9_-]+|"[^"\r\n]+"|“[^”\r\n]+”))?'
    r'(?: (?P<attive>attive|in pausa))?'
    r'(?: con stato registrato (?P<esito>completed|failed|cancelled|missed|running|requested|dispatched))?'
    r'(?: pagina (?P<pagina>[1-9]\d{0,3}))?', re.I,
)
_LIMITE = 8


def pianificazioni_http_payload(question: str) -> dict | None:
    richiesta = _RICHIESTA.fullmatch(question.strip().rstrip(".?!"))
    if not richiesta:
        return None

    def risposta(messaggio: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="pianificazioni")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Pianificazioni IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.is_superadmin:
        return risposta("La console Pianificazioni richiede un account amministratore di piattaforma.")

    from web.services.scheduler_admin_surface import leggi_esecuzioni_pianificate, leggi_pianificazioni

    try:
        job = leggi_pianificazioni()
        riferimento = richiesta["riferimento"]
        tipo = richiesta["tipo"].casefold()
        storico = tipo.startswith(("esecuzioni", "cronologia"))
        if riferimento:
            per_id = riferimento.lower().startswith("id ")
            cercato = (riferimento[3:] if per_id else riferimento[1:-1]).strip().casefold()
            job = [voce for voce in job if str(voce["job_id" if per_id else "name"]).strip().casefold() == cercato]
            if not job:
                return risposta("Non ho trovato una pianificazione con questo riferimento.")
            if len(job) != 1:
                return risposta("Più pianificazioni hanno lo stesso nome. Indica l’ID.", [
                    _scheda("Pianificazioni omonime", [("ID pianificazione", voce["job_id"]) for voce in job]),
                ])
        id_riferimento = job[0]["job_id"] if riferimento else ""
        fonte = {"type": "actions", "title": "Console Pianificazioni", "items": [
            {"label": "Apri Pianificazioni", "href": url_for("scheduler_admin.dashboard")},
        ]}
        pagina = int(richiesta["pagina"] or 1)
        inizio = (pagina - 1) * _LIMITE
        filtro = richiesta["attive"]
        esito = (richiesta["esito"] or "").casefold()
        if esito and not storico:
            return risposta("Applica il filtro per stato registrato alla cronologia delle pianificazioni.", [fonte])
        if storico:
            if filtro:
                return risposta("Per lo storico puoi indicare una pianificazione per nome o ID.", [fonte])
            righe = leggi_esecuzioni_pianificate(
                job_id=id_riferimento, limite=_LIMITE + 1, offset=inizio, stato_registrato=esito,
            )
            schede = []
            for voce in righe[:_LIMITE]:
                scheda = _scheda(voce.get("job_name") or voce["job_id"], [
                    ("ID pianificazione", voce["job_id"]), ("ID esecuzione", voce["run_id"]),
                    ("Esito", voce["status_label"]), ("Ora prevista", voce.get("scheduled_at")),
                    ("Inizio", voce.get("started_at")), ("Fine", voce.get("finished_at")),
                    ("Durata (ms)", voce["duration_ms"]),
                ])
                scheda["actions"] = [{
                    "label": "Mostra il dettaglio dell’esecuzione", "prompt": f"Mostra l’esecuzione ID {voce['run_id']}",
                }]
                schede.append(scheda)
            altra_pagina = len(righe) > _LIMITE
            titolo = "Esecuzioni delle pianificazioni"
            if esito:
                titolo += f" · Stato registrato: {esito}"
        else:
            if filtro:
                attive = filtro.casefold() == "attive"
                job = [voce for voce in job if bool(voce["enabled"]) == attive]
            schede = []
            for voce in job[inizio:inizio + _LIMITE]:
                ultimo = voce["latest_run"] or {}
                scheda = _scheda(voce["name"], [
                    ("ID pianificazione", voce["job_id"]), ("Famiglia", voce["family"]),
                    ("Pianificazione", voce["schedule_label"]), ("Stato", voce["status"]["label"]),
                    ("Ultimo esito", ultimo.get("status_label")), ("Ultima esecuzione", ultimo.get("scheduled_at")),
                ])
                scheda["actions"] = [{
                    "label": "Mostra la cronologia", "prompt": f"Mostra la cronologia delle pianificazioni ID {voce['job_id']}",
                }]
                schede.append(scheda)
            altra_pagina = len(job) > inizio + _LIMITE
            titolo = "Pianificazioni"
        comando = "Mostra la cronologia delle pianificazioni" if storico else "Mostra le pianificazioni"
        if riferimento:
            comando += f" ID {id_riferimento}"
        if filtro:
            comando += f" {filtro}"
        if esito:
            comando += f" con stato registrato {esito}"
        for etichetta, numero, presente in (
            ("Pagina precedente", pagina - 1, pagina > 1),
            ("Pagina successiva", pagina + 1, altra_pagina),
        ):
            if presente:
                fonte["items"].append({"label": etichetta, "prompt": f"{comando} pagina {numero}"})
        if not schede:
            return risposta(f"{titolo}. Nessun risultato per questa richiesta.", [fonte])
        seguito = " Altri risultati nella pagina successiva." if altra_pagina else ""
        return risposta(f"{titolo}. Pagina {pagina}.{seguito}", [*schede, fonte])
    except Exception:
        current_app.logger.exception("Lettura pianificazioni da Lex non riuscita")
        return risposta("La console Pianificazioni non è leggibile in questa richiesta.")


_RIF = r'(?P<rif>id [a-z0-9_-]+|"[^"\r\n]+"|“[^”\r\n]+”)'
_STATO = re.compile(
    r"(?P<azione>metti in pausa|sospendi|riattiva|attiva) (?:la )?pianificazione " + _RIF, re.I,
)
_ORARIO = re.compile(
    r"(?:imposta|sposta|modifica) (?:la )?pianificazione " + _RIF
    + r" (?:alle (?P<ora>[0-9]{1,2}:[0-9]{2})|ogni (?P<intervallo>[0-9]{1,4}) minuti|(?P<manuale>solo manuale))", re.I,
)
_CONFERMA = re.compile(r"conferma modifica pianificazione ([a-f0-9]{24})", re.I)
_AMBITO_MODIFICA = "modifica_pianificazione"
_CAMPI_MODIFICA = ("name", "description", "trigger_kind", "hour", "minute", "interval_minutes", "day_of_week", "enabled")


def modifica_pianificazioni_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".?!")
    stato = _STATO.fullmatch(testo)
    orario = _ORARIO.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo)
    richiesta = stato or orario
    if not richiesta and not conferma:
        return None

    def risposta(messaggio: str, scheda: dict | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type=_AMBITO_MODIFICA)
        if scheda is not None:
            payload["lex_unified_chat"] = {"engine": "Pianificazioni IUSENTRA", "renderer_blocks": [scheda]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.is_superadmin:
        return risposta("La modifica delle pianificazioni richiede un account amministratore di piattaforma.")

    from pct.scheduler_registry import revisione_pianificazione, schedule_label
    from web.services.scheduler_admin_surface import leggi_pianificazioni, save_scheduler_job_from_payload

    try:
        if conferma:
            percorso = percorso_conferma(_AMBITO_MODIFICA, conferma[1].lower())
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta.get("utente") != str(utente.id) or proposta.get("studio") != session.get("tenant_slug")
                    or time.time() - proposta.get("creato", 0) > TTL):
                return risposta("La conferma non è più valida. Riapri la proposta.")
            percorso.unlink()
            aggiornato = save_scheduler_job_from_payload(
                proposta["id"], proposta["campi"], username=utente.username, revisione_attesa=proposta["revisione"],
            )
            scheda = _scheda(aggiornato["name"], [
                ("ID pianificazione", aggiornato["job_id"]), ("Pianificazione", aggiornato["schedule_label"]),
                ("Stato", "Attiva" if aggiornato["enabled"] else "Pausata"),
            ])
            scheda["actions"] = [{"label": "Apri Pianificazioni", "href": url_for("scheduler_admin.dashboard")}]
            return risposta("Pianificazione salvata.", scheda)

        riferimento = richiesta["rif"]
        per_id = riferimento.lower().startswith("id ")
        cercato = (riferimento[3:] if per_id else riferimento[1:-1]).strip().casefold()
        esatti = [job for job in leggi_pianificazioni() if job["job_id" if per_id else "name"].strip().casefold() == cercato]
        if len(esatti) > 1:
            return risposta("Più pianificazioni hanno lo stesso nome. Indica l’ID.")
        if not esatti:
            return risposta("Non ho trovato una pianificazione con questo riferimento.")
        job = esatti[0]
        if not job["editable"]:
            return risposta("Questa pianificazione è protetta da IUSENTRA.")

        campi = {nome: job[nome] for nome in _CAMPI_MODIFICA}
        if stato:
            campi["enabled"] = stato["azione"].casefold() in {"attiva", "riattiva"}
            if campi["enabled"] == job["enabled"]:
                return risposta("La pianificazione è già attiva." if job["enabled"] else "La pianificazione è già in pausa.")
        elif orario["ora"]:
            ore, minuti = (int(numero) for numero in orario["ora"].split(":"))
            if ore > 23 or minuti > 59:
                return risposta("Indica un orario valido tra 00:00 e 23:59.")
            campi.update(trigger_kind="cron", hour=f"{ore:02d}", minute=f"{minuti:02d}")
        elif orario["intervallo"]:
            intervallo = int(orario["intervallo"])
            if intervallo < 1:
                return risposta("Indica un intervallo di almeno un minuto.")
            campi.update(trigger_kind="interval", interval_minutes=intervallo)
        else:
            campi["trigger_kind"] = "manual"

        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO_MODIFICA, nonce, {
            "creato": time.time(), "utente": str(utente.id), "studio": session.get("tenant_slug"),
            "id": job["job_id"], "campi": campi, "revisione": revisione_pianificazione(job),
        })
        scheda = _scheda(job["name"], [
            ("ID pianificazione", job["job_id"]), ("Pianificazione attuale", job["schedule_label"]),
            ("Nuova pianificazione", schedule_label(campi)), ("Stato dopo il salvataggio", "Attiva" if campi["enabled"] else "Pausata"),
        ])
        scheda["actions"] = [
            {"label": "Conferma modifica pianificazione", "kind": "mutation", "requires_confirmation": True,
             "prompt": f"Conferma modifica pianificazione {nonce}"},
        ]
        return risposta("Controlla la pianificazione prima di salvare la modifica.", scheda)
    except FileNotFoundError:
        return risposta("La conferma non è più valida. Riapri la proposta.")
    except ValueError as exc:
        return risposta(str(exc))
    except Exception:
        current_app.logger.exception("Modifica pianificazione da Lex non riuscita")
        return risposta("IUSENTRA non ha completato la modifica della pianificazione.")


_AVVIA = re.compile(r"(?:avvia|esegui|lancia) (?:ora )?(?:la )?pianificazione " + _RIF, re.I)
_CONFERMA_AVVIO = re.compile(r"conferma esecuzione pianificazione ([a-f0-9]{24})", re.I)
_LEGGI_ESECUZIONE = re.compile(
    r"""(?:mostra(?:mi)?|leggi|consulta) (?:lo stato di |l[’'])?esecuzione id (?P<run>[a-z0-9_-]+)""", re.I,
)
_AMBITO_AVVIO = "avvio_pianificazione"


def esecuzione_pianificata_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".?!")
    richiesta = _AVVIA.fullmatch(testo)
    conferma = _CONFERMA_AVVIO.fullmatch(testo)
    lettura = _LEGGI_ESECUZIONE.fullmatch(testo)
    if not (richiesta or conferma or lettura):
        return None

    def risposta(messaggio: str, scheda: dict | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type=_AMBITO_AVVIO)
        if scheda is not None:
            payload["lex_unified_chat"] = {"engine": "Pianificazioni IUSENTRA", "renderer_blocks": [scheda]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.is_superadmin:
        return risposta("L’avvio manuale e la consultazione delle esecuzioni richiedono un account amministratore di piattaforma.")

    from pct.scheduler_registry import revisione_pianificazione, run_status_label
    from web.services.scheduler_admin_surface import leggi_esecuzione_pianificata, leggi_pianificazioni, request_scheduler_run

    def scheda_esecuzione(voce: dict) -> dict:
        scheda = _scheda(voce.get("job_name") or voce["job_id"], [
            ("ID pianificazione", voce["job_id"]), ("ID esecuzione", voce["run_id"]),
            ("Stato", voce.get("status_label") or run_status_label(voce["status"])),
            ("Ora prevista", voce.get("scheduled_at")), ("Inizio", voce.get("started_at")),
            ("Fine", voce.get("finished_at")),
        ])
        scheda["actions"] = [{"label": "Apri Pianificazioni", "href": url_for("scheduler_admin.dashboard")}]
        return scheda

    try:
        if lettura:
            esecuzione = leggi_esecuzione_pianificata(lettura["run"].lower())
            if not esecuzione:
                return risposta("Non ho trovato un’esecuzione con questo ID.")
            return risposta("Stato dell’esecuzione registrato da IUSENTRA.", scheda_esecuzione(esecuzione))
        if conferma:
            percorso = percorso_conferma(_AMBITO_AVVIO, conferma[1].lower())
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta.get("utente") != str(utente.id) or proposta.get("studio") != session.get("tenant_slug")
                    or time.time() - proposta.get("creato", 0) > TTL):
                return risposta("La conferma non è più valida. Riapri la proposta.")
            percorso.unlink()
            esito = request_scheduler_run(
                proposta["id"], username=utente.username, dedupe_open=True, revisione_attesa=proposta["revisione"],
            )
            esecuzione = leggi_esecuzione_pianificata(esito["run_id"]) or esito
            if esito.get("replayed"):
                messaggio = "La pianificazione ha già una richiesta manuale aperta."
            else:
                messaggio = esito.get("message") or "Richiesta manuale registrata. Consulta l’ID per seguirne lo stato."
            return risposta(messaggio, scheda_esecuzione(esecuzione))

        riferimento = richiesta["rif"]
        per_id = riferimento.lower().startswith("id ")
        cercato = (riferimento[3:] if per_id else riferimento[1:-1]).strip().casefold()
        esatti = [job for job in leggi_pianificazioni() if job["job_id" if per_id else "name"].strip().casefold() == cercato]
        if len(esatti) > 1:
            return risposta("Più pianificazioni hanno lo stesso nome. Indica l’ID.")
        if not esatti:
            return risposta("Non ho trovato una pianificazione con questo riferimento.")
        job = esatti[0]
        if not job["enabled"]:
            return risposta("La pianificazione è disattivata. Riattivala prima di richiedere un avvio.")
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO_AVVIO, nonce, {
            "creato": time.time(), "utente": str(utente.id), "studio": session.get("tenant_slug"),
            "id": job["job_id"], "revisione": revisione_pianificazione(job),
        })
        scheda = _scheda(job["name"], [
            ("ID pianificazione", job["job_id"]), ("Famiglia", job["family"]), ("Pianificazione", job["schedule_label"]),
        ])
        scheda["actions"] = [
            {"label": "Conferma esecuzione pianificazione", "kind": "mutation", "requires_confirmation": True,
             "prompt": f"Conferma esecuzione pianificazione {nonce}"},
        ]
        return risposta("Verifica il job prima di inviare al worker la richiesta di esecuzione manuale.", scheda)
    except FileNotFoundError:
        return risposta("La conferma non è più valida. Riapri la proposta.")
    except ValueError as exc:
        return risposta(str(exc))
    except Exception:
        current_app.logger.exception("Avvio o lettura di un’esecuzione da Lex non riusciti")
        return risposta("IUSENTRA non ha completato la richiesta di esecuzione.")


_MODELLI = re.compile(
    r'(?:mostra(?:mi)?|elenca|leggi|consulta) (?:i |il )?modell[io] (?:delle |di )?pianificazion[ei]'
    r'(?: id (?P<id>[a-z0-9_-]+)| pagina (?P<pagina>[1-9]\d{0,3}))?', re.I,
)


def modelli_pianificazioni_http_payload(question: str) -> dict | None:
    richiesta = _MODELLI.fullmatch(question.strip().rstrip(".?!"))
    if not richiesta:
        return None

    def risposta(messaggio: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="modelli_pianificazioni")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Pianificazioni IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.is_superadmin:
        return risposta("La console Pianificazioni richiede un account amministratore di piattaforma.")

    from web.services.scheduler_admin_surface import leggi_modelli_pianificazioni

    modelli = leggi_modelli_pianificazioni()
    if richiesta["id"]:
        modelli = [modello for modello in modelli if modello["key"] == richiesta["id"].casefold()]
    pagina = int(richiesta["pagina"] or 1)
    inizio = (pagina - 1) * _LIMITE
    schede = [_scheda(modello["name"], [
        ("ID modello", modello["key"]), ("Famiglia", modello["family"]),
        ("Descrizione", modello["description"]), ("Criteri", "\n".join(modello["criteria"])),
    ]) for modello in modelli[inizio:inizio + _LIMITE]]
    azioni = [{"label": "Apri Pianificazioni", "href": url_for("scheduler_admin.dashboard")}]
    if len(modelli) > inizio + _LIMITE:
        azioni.append({"label": "Pagina successiva", "prompt": f"Mostra i modelli di pianificazione pagina {pagina + 1}"})
    blocchi = schede + [{"type": "actions", "title": "Console Pianificazioni", "items": azioni}]
    if not schede:
        return risposta("Nessun modello disponibile per questa richiesta.", blocchi)
    return risposta(f"Modelli disponibili per creare una pianificazione • pagina {pagina}", blocchi)


_CREA_DA_MODELLO = re.compile(
    r'(?:crea|aggiungi) (?:una )?pianificazione da(?:l)? modello id (?P<modello>[a-z0-9_-]+)'
    r' con nome "(?P<nome>[^"\r\n]{1,160})"'
    r' (?:alle (?P<ora>\d{1,2}:\d{2})|ogni (?P<intervallo>\d{1,4}) minuti|(?P<manuale>solo manuale))'
    r'(?: (?P<stato>attiva|in pausa))?', re.I,
)
_CONFERMA_CREAZIONE = re.compile(r"conferma creazione pianificazione ([a-f0-9]{24})", re.I)
_AMBITO_CREAZIONE = "creazione_pianificazione"


def crea_pianificazione_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".?!")
    richiesta = _CREA_DA_MODELLO.fullmatch(testo)
    conferma = _CONFERMA_CREAZIONE.fullmatch(testo)
    if not richiesta and not conferma:
        return None

    def risposta(messaggio: str, scheda: dict | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="creazione_pianificazione")
        if scheda:
            payload["lex_unified_chat"] = {"engine": "Pianificazioni IUSENTRA", "renderer_blocks": [scheda]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.is_superadmin:
        return risposta("La console Pianificazioni richiede un account amministratore di piattaforma.")

    from web.services.scheduler_admin_surface import create_scheduler_job_from_payload, leggi_modelli_pianificazioni

    try:
        if conferma:
            percorso = percorso_conferma(_AMBITO_CREAZIONE, conferma[1].casefold())
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta["utente"] != str(utente.id) or proposta["studio"] != session.get("tenant_slug")
                    or time.time() - proposta["creato"] > TTL):
                return risposta("La conferma non è più valida. Riapri la proposta.")
            percorso.unlink()
            creato = create_scheduler_job_from_payload(proposta["valori"], username=utente.username)
            return risposta("Pianificazione creata.", _scheda(creato["name"], [
                ("ID pianificazione", creato["job_id"]), ("ID modello", creato["template_key"]),
                ("Stato", "Attiva" if creato["enabled"] else "In pausa"),
            ]))

        modelli = {modello["key"]: modello for modello in leggi_modelli_pianificazioni()}
        modello = modelli.get(richiesta["modello"].casefold())
        if not modello:
            return risposta("Il modello richiesto non è disponibile per creare una pianificazione.")
        nome = " ".join(richiesta["nome"].split())
        if not nome:
            return risposta("Indica il nome della nuova pianificazione tra virgolette.")
        attiva = (richiesta["stato"] or "").casefold() == "attiva"
        valori = {"template_key": modello["key"], "name": nome, "enabled": attiva, "trigger_kind": "manual"}
        descrizione = "Solo manuale"
        if richiesta["ora"]:
            ora, minuto = map(int, richiesta["ora"].split(":"))
            if ora > 23 or minuto > 59:
                return risposta("Indica un orario valido tra 00:00 e 23:59.")
            valori.update(trigger_kind="cron", hour=str(ora), minute=str(minuto))
            descrizione = f"Ogni giorno alle {ora:02}:{minuto:02}"
        elif richiesta["intervallo"]:
            intervallo = int(richiesta["intervallo"])
            if intervallo < 1:
                return risposta("Indica un intervallo di almeno un minuto.")
            valori.update(trigger_kind="interval", interval_minutes=intervallo)
            descrizione = f"Ogni {intervallo} minuti"
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO_CREAZIONE, nonce, {
            "creato": time.time(), "utente": str(utente.id), "studio": session.get("tenant_slug"), "valori": valori,
        })
        scheda = _scheda(nome, [
            ("Modello", modello["name"]), ("ID modello", modello["key"]),
            ("Pianificazione", descrizione), ("Stato iniziale", "Attiva" if attiva else "In pausa"),
        ])
        scheda["actions"] = [
            {"label": "Conferma creazione pianificazione", "kind": "mutation", "requires_confirmation": True,
             "prompt": f"Conferma creazione pianificazione {nonce}"},
        ]
        return risposta("Verifica modello, frequenza e stato prima di creare la pianificazione.", scheda)
    except FileNotFoundError:
        return risposta("La conferma non è più valida. Riapri la proposta.")
    except ValueError as exc:
        return risposta(str(exc))
    except Exception:
        current_app.logger.exception("Creazione della pianificazione da Lex non riuscita")
        return risposta("IUSENTRA non ha completato la creazione della pianificazione.")


_STATO_OPERATIVO = re.compile(
    r'(?:mostra(?:mi)?|elenca|leggi|consulta) (?:la |il |lo |i )?'
    r'(?P<tipo>sequenza notturna|semaforo (?:dei )?motori|(?:stato (?:dei )?)?presidi (?:delle )?pianificazioni'
    r'|stato dell[’\x27]archivio legale)'
    r'(?: pagina (?P<pagina>[1-9]\d{0,3}))?', re.I,
)


def stato_operativo_pianificazioni_http_payload(question: str) -> dict | None:
    richiesta = _STATO_OPERATIVO.fullmatch(question.strip().rstrip(".?!"))
    if not richiesta:
        return None

    def risposta(messaggio: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="stato_operativo_pianificazioni")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Pianificazioni IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.is_superadmin:
        return risposta("La console Pianificazioni richiede un account amministratore di piattaforma.")

    from web.services.scheduler_admin_surface import (
        leggi_semaforo_motori, leggi_sequenza_notturna, leggi_stato_archivio_legale, leggi_stato_presidi,
        stato_passo_notturno,
    )

    from web.services.security_redaction import redact_exception_details

    tipo = richiesta["tipo"].casefold()
    pagina = int(richiesta["pagina"] or 1)
    righe: list[dict] = []
    azioni = [{"label": "Apri Pianificazioni", "href": url_for("scheduler_admin.dashboard")}]
    if tipo == "sequenza notturna":
        stato = leggi_sequenza_notturna()
        if stato.get("errore"):
            return risposta("La sequenza notturna non è leggibile in questa richiesta.")
        titolo = stato["stato"]
        riepilogo = _scheda("Sequenza notturna", [
            ("Stato", titolo), ("Notte registrata", stato["notte"]), ("Avanzamento", stato["avanzamento"]),
            ("Finestra", f'{stato["inizio"]}–{stato["fine"]}'), ("Prossimo passo", stato["prossimo"]),
            ("Stato del passo", stato_passo_notturno(stato, leggi_semaforo_motori())),
            ("Primo tentativo", stato["passo_avviato_alle"]), ("Aggiornamento", stato["aggiornata"]),
            ("Ripresa", stato["ripresa_da"]), ("Passi falliti", ", ".join(stato["falliti"])),
        ])
        righe = [_scheda(passo["lavoro"], [
            ("Esito", passo["esito_italiano"]), ("Ultimo riscontro", passo.get("fine") or passo.get("avvio")),
            ("Dettaglio", redact_exception_details(passo.get("messaggio") or "")),
        ]) for passo in stato["passi"]]
        righe.extend(_scheda(f'Fase {fase["numero"]} — {fase["nome"]}', [
            ("Scopo", fase["motivo"]), ("Lavori", ", ".join(fase["lavori"])),
            ("Durata media (min)", fase["durata_media_minuti"]),
        ]) for fase in stato["fasi"])
    elif "presidi" in tipo:
        stato = leggi_stato_presidi()
        if stato.get("error"):
            return risposta("Il registro dei presidi non è leggibile in questa richiesta.")
        titolo = "Stato dei presidi delle pianificazioni"
        riepilogo = _scheda(titolo, [
            ("Presidi controllati", stato["checked"]), ("Da verificare", stato["degraded"]),
            ("Guasti rilevati", stato["hard_failures"]), ("Fonte", stato["source"]),
        ])
        righe = [_scheda(presidio["label"], [
            ("ID pianificazione", presidio["job"]), ("Stato", _ETICHETTE_PRESIDI.get(presidio["status"], presidio["status"])),
            ("Ultimo riscontro", presidio["last_run"]), ("Verifica", presidio["problem"] or presidio["pause_reason"]),
            ("Fonte", presidio["source"]),
        ]) for presidio in stato["presidi"]]
    elif tipo.startswith("semaforo"):
        stato = leggi_semaforo_motori()
        titolo = "Semaforo dei motori"
        riepilogo = _scheda(titolo, [
            ("Stato", stato["testo"] if "in_corso" not in stato else "Disponibile"),
            ("In corso", stato.get("in_corso") or ("Nessun motore" if "in_corso" in stato else "")),
            ("Durata del turno (s)", stato.get("da_secondi") if stato.get("in_corso") else None),
            ("In coda", (", ".join(stato["in_coda"]) or "Nessuno") if "in_coda" in stato else ""),
        ])
    else:
        stato = leggi_stato_archivio_legale()
        titolo = stato["status_label"]
        campi = [("Stato", titolo), ("Dettaglio", stato["message"])]
        if stato["available"]:
            campi.extend([
                ("Documenti letti", stato["raw_documents"]), ("Analisi", stato["analyses"]),
                ("Schede pubblicate", stato["published_cards"]), ("Revisioni in attesa", stato["pending_reviews"]),
                ("Revisioni approvate", stato["approved_reviews"]), ("Evidenze web", stato["web_evidence"]),
                ("Allegati alle evidenze web", stato["web_evidence_attachments"]),
                ("Documenti con allegati", stato["documents_with_attachments"]),
            ])
        riepilogo = _scheda("Archivio legale", campi)

    inizio = (pagina - 1) * _LIMITE
    if len(righe) > inizio + _LIMITE:
        azioni.append({"label": "Pagina successiva", "prompt": f'Mostra {richiesta["tipo"]} pagina {pagina + 1}'})
    if pagina > 1 and not righe[inizio:inizio + _LIMITE]:
        titolo = "Nessuna altra voce disponibile."
    return risposta(titolo, [
        riepilogo, *righe[inizio:inizio + _LIMITE], {"type": "actions", "title": "Console Pianificazioni", "items": azioni},
    ])


_ETICHETTE_PRESIDI = {
    "paused": "In pausa", "completed": "Completata", "running": "In corso", "failed": "Fallita",
    "missed": "Saltata", "requested": "Richiesta", "dispatched": "Inviata al worker",
}
