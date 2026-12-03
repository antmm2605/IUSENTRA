"""Archivio copie di sicurezza, download e verifica integrità confermata."""
from __future__ import annotations

import json
import re
import secrets
import time
from pathlib import Path

from flask import current_app, g, request, session

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_LISTA = re.compile(
    r'(?:mostra(?:mi)?|elenca|consulta|leggi) (?:l[’\']archivio (?:dei |di )?|i |le )?'
    r'(?:backup|copie di sicurezza)(?: (?:dello studio|registrat[ie]))?'
    r'(?: tipo (?P<tipo>completo|incrementale))?(?: stato (?P<stato>completato|fallito|corrotto))?'
    r'(?: pagina (?P<pagina>[1-9]\d{0,3}))?', re.I,
)
_STATO = re.compile(r"(?:mostra(?:mi)?|consulta|leggi) (?:lo )?stato (?:dei |del )?backup", re.I)
_PROGRAMMAZIONE = re.compile(
    r"(?:mostra|consulta|leggi) (?:la )?(?:programmazione|pianificazione) (?:dei |del )?backup"
    r"(?: (?:automatici|automatico|dello studio))?", re.I,
)

_ULTIMO_AUTOMATICO = re.compile(
    r"""(?:mostra(?:mi)?|consulta|leggi|come è andato) (?:l[’']esito (?:dell[’']ultimo |del )?|l[’']ultimo |il )?"""
    r"backup automatico(?: dello studio)?", re.I,
)

_RICHIESTA = re.compile(
    r'(?:mostra(?:mi)?|leggi|scarica|verifica|controlla) (?:l[’\']integrità (?:del |di )?|il )?backup '
    r'(?P<rif>id [a-z0-9_-]+|"[^"\r\n]+"|“[^”\r\n]+”)', re.I,
)
_CONFERMA = re.compile(r"conferma verifica backup ([a-f0-9]{24})", re.I)
_AMBITO = "backup_studio"
_PER_PAGINA = 8
_LINK_ARCHIVIO = {"label": "Apri Backup", "href": "/backup"}


def _scheda_backup(voce: dict) -> dict:
    scheda = _scheda(voce["fileName"] or voce["id"], [
        ("ID backup", voce["id"]), ("Data creazione", voce["createdAt"]), ("Tipo", voce["type"]),
        ("Stato", voce["stateLabel"]), ("Dimensione (MB)", voce["sizeMb"]), ("File", voce["filesCount"]),
        ("Componenti", ", ".join(voce["components"])), ("Cifrato", "Sì" if voce["encrypted"] else "No"),
    ])
    if voce["downloadHref"]:
        scheda["actions"] = [{"label": "Scarica copia", "href": voce["downloadHref"]}]
    return scheda


def backup_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".?!")
    richiesta = _RICHIESTA.fullmatch(testo)
    lista = _LISTA.fullmatch(testo)
    stato = _STATO.fullmatch(testo)
    programmazione = _PROGRAMMAZIONE.fullmatch(testo)
    ultimo_automatico = _ULTIMO_AUTOMATICO.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo)
    if not (richiesta or lista or stato or programmazione or ultimo_automatico or conferma):
        return None

    def risposta(messaggio: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type=_AMBITO)
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Backup IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("backup.leggi"):
        return risposta("Il profilo attivo non consente di consultare le copie di sicurezza.")
    verifica = bool(conferma or richiesta and testo.casefold().startswith(("verifica ", "controlla ")))
    if verifica and not utente.ha_permesso("backup.esegui"):
        return risposta("Il profilo attivo non consente di verificare le copie di sicurezza.")

    from web.helpers import get_utenti
    from web.services.react_backup_bridge import build_react_backup_payload, revisione_backup, verify_react_backup_integrity

    fonte = {"type": "actions", "title": "Archivio copie di sicurezza", "items": [_LINK_ARCHIVIO]}
    try:
        manager = current_app.extensions["core_runtime"]["get_backup"]()
        if conferma:
            percorso = percorso_conferma(_AMBITO, conferma[1].lower())
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta.get("utente") != str(utente.id) or proposta.get("studio") != session.get("tenant_slug")
                    or time.time() - proposta.get("creato", 0) > TTL):
                return risposta("La conferma non è più valida. Riapri la proposta.")
            percorso.unlink()
            esito = verify_react_backup_integrity(
                get_backup=lambda: manager, get_utenti=get_utenti, current_user=utente,
                payload={"backupId": proposta["id"], "confirm": True}, ip=request.remote_addr or "",
                revisione_attesa=proposta["revisione"],
            )
            if not esito["integrity"]:
                return risposta(esito["message"], [fonte])
            controllo = esito["integrity"]
            scheda = _scheda("Verifica integrità backup", [
                ("ID backup", controllo["checkedBackupId"]), ("Esito", controllo["label"]),
                ("Verificato il", controllo["lastCheckedAt"]),
            ])
            return risposta(esito["message"], [scheda, fonte])

        dati = build_react_backup_payload(get_backup=lambda: manager, current_user=utente)
        copie = dati["backups"]
        if ultimo_automatico:
            ultima = next((voce for voce in copie if voce["scheduledDay"]), None)
            if ultima is None:
                return risposta("Nessuna esecuzione pianificata registrata per lo studio.", [fonte])
            scheda = _scheda_backup(ultima)
            scheda["fields"].append({"label": "Giorno pianificato", "value": ultima["scheduledDay"]})
            return risposta(f"Ultimo backup automatico dello studio: {ultima['stateLabel']}.", [scheda, fonte])
        if programmazione:
            riepilogo = dati["status"]
            scheda = _scheda("Programmazione backup", [
                ("Backup automatico", "Attivo" if riepilogo["automaticEnabled"] else "Disattivato"),
                ("Frequenza configurata", riepilogo["frequency"]),
                ("Ora configurata", riepilogo["scheduledTime"]),
                ("Massimo copie", riepilogo["maxBackups"]),
            ])
            componenti = _scheda("Componenti", [
                (voce["label"], "Incluso" if voce["enabled"] else "Escluso" if voce["available"] else "Non disponibile")
                for voce in riepilogo["configuredComponents"]
            ])
            return risposta("Programmazione configurata nello studio.", [scheda, componenti, fonte])
        if stato:
            riepilogo = dati["status"]
            scheda = _scheda("Stato dell’archivio backup", [
                ("Copie", riepilogo["total"]), ("Completate", riepilogo["completed"]),
                ("Con errori", riepilogo["failed"]), ("Corrotte", riepilogo["corrupted"]),
                ("Ultimo backup", riepilogo["lastBackupAt"]),
                ("Dimensione totale (MB)", riepilogo["totalSizeMb"]),
                ("Integrità registrata", dati["integrity"]["label"]),
                ("Creazione copie dall’applicazione", "Disabilitata" if dati["actions"]["backupDisabled"] else "Consentita"),
            ])
            return risposta("Stato registrato nell’archivio copie di sicurezza.", [scheda, fonte])

        if richiesta:
            riferimento = richiesta["rif"]
            per_id = riferimento.lower().startswith("id ")
            cercato = (riferimento[3:] if per_id else riferimento[1:-1]).casefold()
            corrispondenti = [voce for voce in copie if voce["id" if per_id else "fileName"].casefold() == cercato]
            if not corrispondenti:
                return risposta("Nessuna copia corrisponde al riferimento indicato.", [fonte])
            if len(corrispondenti) > 1:
                return risposta("Più copie hanno questo nome. Indica l’ID del backup.", [*map(_scheda_backup, corrispondenti), fonte])
            voce = corrispondenti[0]
            scheda = _scheda_backup(voce)
            if verifica:
                record = manager.get(voce["id"])
                nonce = secrets.token_hex(12)
                crea_conferma(_AMBITO, nonce, {
                    "creato": time.time(), "utente": str(utente.id), "studio": session.get("tenant_slug"),
                    "id": voce["id"], "revisione": revisione_backup(record),
                })
                scheda["actions"] = [
                    {"label": "Conferma verifica backup", "kind": "mutation", "requires_confirmation": True,
                     "prompt": f"Conferma verifica backup {nonce}"},
                ]
                return risposta("Verifica la copia selezionata prima di confermare il controllo di integrità.", [scheda, fonte])
            testo_risposta = "Copia trovata nell’archivio." if voce["downloadHref"] else "Copia registrata senza un download disponibile."
            return risposta(testo_risposta, [scheda, fonte])

        tipo = (lista["tipo"] or "").upper()
        stato_filtro = {"completato": "OK", "fallito": "FALLITO", "corrotto": "CORROTTO"}.get(
            (lista["stato"] or "").casefold(), "",
        )
        copie = [voce for voce in copie if (not tipo or voce["type"] == tipo)
                 and (not stato_filtro or voce["state"] == stato_filtro)]
        if not copie:
            return risposta("Nessuna copia di sicurezza corrisponde alla richiesta.", [fonte])
        pagina = int(lista["pagina"] or 1)
        pagine = (len(copie) + _PER_PAGINA - 1) // _PER_PAGINA
        if pagina > pagine:
            return risposta(f"L’archivio contiene {pagine} pagine.", [fonte])
        inizio = (pagina - 1) * _PER_PAGINA
        schede = []
        for voce in copie[inizio:inizio + _PER_PAGINA]:
            scheda = _scheda_backup(voce)
            if dati["actions"]["canVerify"] and voce["downloadHref"]:
                scheda.setdefault("actions", []).append({
                    "label": "Verifica integrità",
                    "prompt": f"Verifica l’integrità del backup ID {voce['id']}",
                })
            schede.append(scheda)
        base = re.sub(r" pagina [1-9]\d{0,3}$", "", testo, flags=re.I)
        for label, numero in (("Pagina precedente", pagina - 1), ("Pagina successiva", pagina + 1)):
            if 1 <= numero <= pagine:
                fonte["items"].append({"label": label, "prompt": f"{base} pagina {numero}"})
        return risposta(f"Copie di sicurezza trovate {len(copie)}. Pagina {pagina} di {pagine}.", [*schede, fonte])
    except FileNotFoundError:
        return risposta("La conferma non è più valida. Riapri la proposta.", [fonte])
    except Exception:
        current_app.logger.exception("Operazione sulle copie di sicurezza da Lex non riuscita")
        return risposta("Il gestionale non ha completato la richiesta sulle copie di sicurezza.", [fonte])


_CREAZIONE = re.compile(
    r'(?:crea|genera|esegui) (?:un |una |il )?(?:backup|copia di sicurezza)'
    r'(?: (?P<tipo>completo|completa|incrementale))?'
    r'(?: (?:per|di|solo|con) (?P<componenti>[a-zA-Z_, ]+?))?'
    r'(?: con nota (?P<nota>"[^"\r\n]+"|“[^”\r\n]+”))?', re.I,
)
_CONFERMA_CREAZIONE = re.compile(r"conferma creazione backup ([a-f0-9]{24})", re.I)
_AMBITO_CREAZIONE = "crea_backup"


def crea_backup_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".?!")
    richiesta = _CREAZIONE.fullmatch(testo)
    conferma = _CONFERMA_CREAZIONE.fullmatch(testo)
    if not richiesta and not conferma:
        return None

    def risposta(messaggio: str, blocco: dict | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type=_AMBITO_CREAZIONE)
        if blocco:
            payload["lex_unified_chat"] = {"engine": "Backup IUSENTRA", "renderer_blocks": [blocco]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("backup.esegui"):
        return risposta("Il profilo attivo non consente di creare copie di sicurezza.")

    from web.helpers import get_utenti
    from web.services.react_backup_bridge import _backup_creation_disabled, anteprima_creazione_backup, create_react_backup

    if _backup_creation_disabled():
        return risposta("Creazione copie disattivata dalla politica operativa dello studio.")

    try:
        loader = current_app.extensions["core_runtime"]["get_backup"]
        if conferma:
            percorso = percorso_conferma(_AMBITO_CREAZIONE, conferma[1].lower())
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta.get("utente") != str(utente.id) or proposta.get("studio") != session.get("tenant_slug")
                    or time.time() - proposta.get("creato", 0) > TTL):
                return risposta("La conferma non è più valida. Riapri la proposta.")
            percorso.unlink()
            esito = create_react_backup(
                get_backup=loader, get_utenti=get_utenti, current_user=utente,
                payload={**proposta["parametri"], "confirm": True}, ip=request.remote_addr or "",
                revisione_attesa=proposta["revisione"],
            )
            copia = _scheda_backup(esito["backup"]) if esito["backup"] and utente.ha_permesso("backup.leggi") else None
            return risposta(esito["message"], copia)

        from pct.backup import TipoBackup

        tipo = TipoBackup.INCREMENTALE if (richiesta["tipo"] or "").casefold() == "incrementale" else TipoBackup.COMPLETO
        manager = loader()
        anteprima = anteprima_creazione_backup(manager)
        opzioni = anteprima["opzioni"]
        disponibili = {voce["id"]: voce["label"] for voce in opzioni if voce["available"]}
        elenco = richiesta["componenti"]
        if elenco and elenco.casefold() != "tutti i componenti":
            componenti = list(dict.fromkeys(re.split(r"\s*,\s*|\s+e\s+", elenco.strip().casefold())))
        elif elenco:
            componenti = list(disponibili)
        else:
            componenti = [voce["id"] for voce in opzioni if voce["enabled"]]
        if not componenti or any(voce not in disponibili for voce in componenti):
            elenco_disponibili = ", ".join(disponibili)
            return risposta(f"Indica almeno un componente disponibile. Componenti registrati: {elenco_disponibili}.")
        anteprima = anteprima_creazione_backup(manager, tipo, componenti)
        nota = (richiesta["nota"] or "")[1:-1].strip()
        if len(nota) > 240 or any(segno in nota for segno in "<>"):
            return risposta("Inserisci una nota di massimo 240 caratteri senza markup.")
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO_CREAZIONE, nonce, {
            "creato": time.time(), "utente": str(utente.id), "studio": session.get("tenant_slug"),
            "revisione": anteprima["revisione"], "parametri": {"type": tipo.value, "components": componenti, "note": nota},
        })
        scheda = _scheda("Nuova copia di sicurezza", [
            ("Tipo", tipo.value), ("Componenti", ", ".join(disponibili[voce] for voce in componenti)), ("Nota", nota),
            ("Copie precedenti rimosse dalla rotazione", anteprima["da_ruotare"]),
        ])
        scheda["actions"] = [
            {"label": "Conferma creazione backup", "kind": "mutation", "requires_confirmation": True,
             "prompt": f"Conferma creazione backup {nonce}"},
        ]
        return risposta("Verifica i componenti e la rotazione prima di creare la copia.", scheda)
    except FileNotFoundError:
        return risposta("La conferma non è più valida. Riapri la proposta.")
    except Exception:
        current_app.logger.exception("Creazione backup da Lex non riuscita")
        return risposta("Il gestionale non ha completato la creazione della copia.")


_RIPRISTINO = re.compile(
    r'(?P<azione>ripristina|estrai|ricostruisci) (?:il )?backup (?P<rif>id [a-z0-9_-]+|"[^"\r\n]+"|“[^”\r\n]+”)'
    r'(?: (?:per|solo|componenti) (?P<componenti>[a-zA-Z_, ]+?))?'
    r'(?: (?P<base>con la base|con la copia completa|con base))?'
    r'(?: nella cartella (?P<cartella>[a-z0-9_-]+))?'
    r'(?: (?P<sovrascrivi>sovrascrivi i file esistenti))?', re.I,
)
_CONFERMA_RIPRISTINO = re.compile(r"conferma ripristino backup ([a-f0-9]{24})", re.I)
_AMBITO_RIPRISTINO = "ripristino_backup"


def ripristina_backup_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".?!")
    richiesta = _RIPRISTINO.fullmatch(testo)
    conferma = _CONFERMA_RIPRISTINO.fullmatch(testo)
    if not richiesta and not conferma:
        return None

    def risposta(messaggio: str, blocco: dict | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type=_AMBITO_RIPRISTINO)
        if blocco:
            payload["lex_unified_chat"] = {"engine": "Backup IUSENTRA", "renderer_blocks": [blocco]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("backup.leggi", "backup.esegui")):
        return risposta("Il profilo attivo non consente di ripristinare copie di sicurezza.")

    from web.helpers import get_utenti
    from web.services.react_backup_bridge import restore_react_backup, revisione_ripristino_backup

    try:
        loader = current_app.extensions["core_runtime"]["get_backup"]
        if conferma:
            percorso = percorso_conferma(_AMBITO_RIPRISTINO, conferma[1].lower())
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta.get("utente") != str(utente.id) or proposta.get("studio") != session.get("tenant_slug")
                    or time.time() - proposta.get("creato", 0) > TTL):
                return risposta("La conferma non è più valida. Riapri la proposta.")
            percorso.unlink()
            esito = restore_react_backup(
                get_backup=loader, get_utenti=get_utenti, current_user=utente,
                payload={**proposta["parametri"], "confirm": True}, ip=request.remote_addr or "",
                revisione_attesa=proposta["revisione"],
            )
            ripristino = esito.get("restore")
            if ripristino is None:
                return risposta(esito["message"])
            scheda = _scheda("Ripristino backup", [
                ("ID backup", proposta["parametri"]["backupId"]), ("Cartella", ripristino["folder"]),
                ("File ripristinati", ripristino["restored"]), ("File saltati", ripristino["skipped"]),
                ("Anomalie riportate", len(ripristino["errors"])),
            ])
            scheda["actions"] = [_LINK_ARCHIVIO]
            messaggio = esito["message"] if esito["ok"] else "Il ripristino si è concluso con anomalie."
            return risposta(messaggio, scheda)

        manager = loader()
        riferimento = richiesta["rif"]
        per_id = riferimento.lower().startswith("id ")
        cercato = (riferimento[3:] if per_id else riferimento[1:-1]).casefold()
        esatti = [record for record in manager.tutti()
                  if (record.id if per_id else Path(record.percorso_file).name).casefold() == cercato]
        if len(esatti) > 1:
            return risposta("Più copie hanno questo nome. Indica l’ID del backup.")
        if not esatti:
            return risposta("Nessuna copia corrisponde al riferimento indicato.")
        record = esatti[0]
        if record.stato.value != "OK":
            return risposta("La copia selezionata non risulta integra. Verifica prima il suo stato.")
        disponibili = record.componenti
        elenco = richiesta["componenti"]
        componenti = list(dict.fromkeys(re.split(r"\s*,\s*|\s+e\s+", elenco.casefold()))) if elenco else list(disponibili)
        if not componenti or set(componenti) - set(disponibili):
            return risposta("Indica i componenti registrati nella copia. " + ", ".join(disponibili) + ".")
        includi_base = bool(richiesta["base"] or richiesta["azione"].casefold() == "ricostruisci")
        if includi_base:
            try:
                base = manager.base_per_ripristino(record)
            except ValueError as exc:
                return risposta(str(exc))
            if set(componenti) - set(base.componenti):
                return risposta("La copia completa di base non copre tutti i componenti richiesti.")
        else:
            base = None
        nonce = secrets.token_hex(12)
        cartella = richiesta["cartella"] or f"ripristino-{nonce[:12]}"
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", cartella):
            return risposta("Usa un nome di cartella di massimo 64 lettere, cifre, trattini o trattini bassi.")
        sovrascrivi = bool(richiesta["sovrascrivi"])
        crea_conferma(_AMBITO_RIPRISTINO, nonce, {
            "creato": time.time(), "utente": str(utente.id), "studio": session.get("tenant_slug"),
            "revisione": revisione_ripristino_backup(manager, record, cartella, includi_base=includi_base),
            "parametri": {"backupId": record.id, "folder": cartella, "components": componenti, "overwrite": sovrascrivi,
                          "includeBase": includi_base},
        })
        scheda = _scheda("Proposta di ripristino", [
            ("ID backup", record.id), ("Cartella", f"ripristini/{cartella}"),
            ("Componenti", ", ".join(componenti)), ("Sovrascrittura", "Sì" if sovrascrivi else "No"),
            ("Tipo copia", record.tipo.value),
            ("ID copia completa di base", base.id if base else ""),
            ("Contenuto", "File della base e modifiche dell’incrementale" if base else
             "File inclusi nella copia incrementale" if record.tipo.value == "INCREMENTALE" else ""),
        ])
        scheda["actions"] = [
            {"label": "Conferma ripristino backup", "kind": "mutation", "requires_confirmation": True,
             "prompt": f"Conferma ripristino backup {nonce}"},
        ]
        return risposta("Verifica la cartella, i componenti e la sovrascrittura prima di ripristinare la copia.", scheda)
    except FileNotFoundError:
        return risposta("La conferma non è più valida. Riapri la proposta.")
    except ValueError:
        return risposta("La cartella scelta non è disponibile per il ripristino.")
    except Exception:
        current_app.logger.exception("Ripristino backup da Lex non riuscito")
        return risposta("Il gestionale non ha completato il ripristino.")


_ELIMINA = re.compile(
    r'(?:elimina|rimuovi|cancella) (?:il )?backup (?P<rif>id [a-z0-9_-]+|"[^"\r\n]+"|“[^”\r\n]+”)', re.I,
)
_CONFERMA_ELIMINA = re.compile(r"conferma eliminazione backup ([a-f0-9]{24})", re.I)
_AMBITO_ELIMINA = "elimina_backup"


def elimina_backup_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".?!")
    richiesta = _ELIMINA.fullmatch(testo)
    conferma = _CONFERMA_ELIMINA.fullmatch(testo)
    if not richiesta and not conferma:
        return None

    def risposta(messaggio: str, scheda: dict | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type=_AMBITO_ELIMINA)
        if scheda is not None:
            payload["lex_unified_chat"] = {"engine": "Backup IUSENTRA", "renderer_blocks": [scheda]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("backup.leggi", "backup.esegui")):
        return risposta("Il profilo attivo non consente di eliminare copie di sicurezza.")

    from web.helpers import get_utenti
    from web.services.react_backup_bridge import _audit, _record, elimina_backup_registrato, revisione_backup

    try:
        loader = current_app.extensions["core_runtime"]["get_backup"]
        if conferma:
            percorso = percorso_conferma(_AMBITO_ELIMINA, conferma[1].lower())
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta.get("utente") != str(utente.id) or proposta.get("studio") != session.get("tenant_slug")
                    or time.time() - proposta.get("creato", 0) > TTL):
                return risposta("La conferma non è più valida. Riapri la proposta.")
            percorso.unlink()
            esito = elimina_backup_registrato(
                get_backup=loader, backup_id=proposta["id"], revisione_attesa=proposta["revisione"],
            )
            if esito["ok"]:
                _audit(
                    get_utenti=get_utenti, current_user=utente, action="backup.elimina", resource_id=proposta["id"],
                    details="copia eliminata", ip=request.remote_addr or "",
                )
            return risposta(esito["message"])

        manager = loader()
        riferimento = richiesta["rif"]
        per_id = riferimento.lower().startswith("id ")
        cercato = (riferimento[3:] if per_id else riferimento[1:-1]).casefold()
        esatti = [record for record in manager.tutti()
                  if (record.id if per_id else Path(record.percorso_file).name).casefold() == cercato]
        if len(esatti) > 1:
            return risposta("Più copie hanno questo nome. Indica l’ID del backup.")
        if not esatti:
            return risposta("Nessuna copia corrisponde al riferimento indicato.")
        record = esatti[0]
        dipendenti = manager.copie_dipendenti(record.id)
        if dipendenti:
            scheda = _scheda("Backup incrementali dipendenti", [("ID backup", voce.id) for voce in dipendenti])
            return risposta("La copia è la base di un backup incrementale ancora registrato.", scheda)
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO_ELIMINA, nonce, {
            "creato": time.time(), "utente": str(utente.id), "studio": session.get("tenant_slug"),
            "id": record.id, "revisione": revisione_backup(record),
        })
        scheda = _scheda_backup(_record(record))
        scheda["actions"] = [
            {"label": "Conferma eliminazione backup", "kind": "mutation", "requires_confirmation": True,
             "prompt": f"Conferma eliminazione backup {nonce}"},
        ]
        return risposta("Controlla l’ID della copia. La conferma elimina definitivamente il file e la voce di registro.", scheda)
    except FileNotFoundError:
        return risposta("La conferma non è più valida. Riapri la proposta.")
    except Exception:
        current_app.logger.exception("Eliminazione backup da Lex non riuscita")
        return risposta("Il gestionale non ha completato l’eliminazione della copia.")
