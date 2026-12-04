"""Consultazione di utenti, profili e permessi dello studio."""
from __future__ import annotations

import re
from urllib.parse import quote

from .formatting.ui_payloads import direct_answer_payload

_LISTA = re.compile(
    r"\s*(?:elenca(?:mi)?|mostra(?:mi)?|quali sono)\s+(?:(?:gli|i)\s+)?"
    r"(utenti(?: attivi| disabilitati| con secondo fattore| con permessi personalizzati)?|ruoli|profili)\s+dello studio"
    r"(?:\s+con ruolo\s+(.+?))?(?:\s+pagina ([1-9]\d{0,4}))?\s*[.!?]?\s*$",
    re.I,
)
_RIEPILOGO_UTENTI = re.compile(r"(?:mostra|leggi|consulta) (?:il )?riepilogo (?:degli )?utenti dello studio", re.I)
_SCHEDA = re.compile(
    r"\s*(?:mostra(?:mi)?|leggi|quali sono)\s+(?:(?:la|i)\s+)?"
    r"(scheda|permessi(?: effettivi| personalizzati)?)\s+dell['’]utente\s+(.+?)\s*[.!?]?\s*$",
    re.I,
)
_RESET_PASSWORD = re.compile(
    r"\s*(?:apri|prepara) (?:la )?reimpostazione (?:della )?password dell['’]utente (?:id )?([^\s]+?)\s*[.!?]?\s*$",
    re.I,
)
_PERMESSI_RUOLO = re.compile(
    r"\s*(?:mostra(?:mi)?|elenca(?:mi)?|quali sono)\s+(?:i\s+)?permessi del ruolo\s+(.+?)\s*[.!?]?\s*$",
    re.I,
)
_RUOLI_PERMESSO = re.compile(
    r"\s*(?:quali ruoli (?:hanno|includono)|mostra(?:mi)? i ruoli con) (?:il )?permesso "
    r"([a-z0-9_]+(?:\.[a-z0-9_]+)+)\s*[.!?]?\s*$",
    re.I,
)
_UTENTI_RUOLO = re.compile(
    r"\s*(?:chi ha il ruolo|quali utenti hanno il ruolo) (.+?)"
    r"(?:\s+pagina ([1-9]\d{0,4}))?\s*[.!?]?\s*$",
    re.I,
)
_PER_PAGINA = 8


def _chiave(testo: str) -> str:
    return " ".join(testo.strip(' “„”«»"').casefold().replace("_", " ").split())


def utenti_studio_http_payload(question: str) -> dict | None:
    riepilogo = _RIEPILOGO_UTENTI.fullmatch(question.strip().rstrip(".?!"))
    lista = _LISTA.fullmatch(question)
    reset_password = _RESET_PASSWORD.fullmatch(question)
    scheda = _SCHEDA.fullmatch(question)
    permessi_ruolo = _PERMESSI_RUOLO.fullmatch(question)
    ruoli_permesso = _RUOLI_PERMESSO.fullmatch(question)
    utenti_ruolo = _UTENTI_RUOLO.fullmatch(question)
    if not (riepilogo or lista or scheda or reset_password or permessi_ruolo or ruoli_permesso or utenti_ruolo):
        return None

    from flask import current_app, g
    from web.helpers import get_utenti
    from web.services.react_profili_bridge import build_react_profili_payload
    from web.services.react_utenti_bridge import build_react_utenti_payload

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="utenti_studio")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Utenti e profili IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("utenti.leggi"):
        return risposta("Il profilo attivo non consente di consultare gli utenti dello studio.")
    if reset_password and not utente.ha_permesso("utenti.scrivi"):
        return risposta("Il profilo attivo non consente di reimpostare le password degli utenti.")
    categoria, filtro, pagina_raw = lista.groups() if lista else ("", "", "")
    if utenti_ruolo:
        filtro, pagina_raw = utenti_ruolo.groups()
        categoria = "utenti"
    categoria = categoria.casefold()
    profili = bool(permessi_ruolo or ruoli_permesso) or categoria in {"ruoli", "profili"}
    fonte = {"type": "actions", "title": "Fonte", "items": [{
        "label": "Apri Profili" if profili else "Apri Gestione utenti", "href": "/profili" if profili else "/utenti",
    }]}
    try:
        gestore = get_utenti()
        if profili:
            dati = build_react_profili_payload(get_utenti=lambda: gestore, current_user=utente)
            righe = dati["roles"]
        else:
            dati = build_react_utenti_payload(get_utenti=lambda: gestore, current_user=utente)
            righe = dati["users"]
    except Exception:
        current_app.logger.exception("Lettura di utenti e profili tramite Lex non riuscita")
        return risposta("La gestione degli utenti non è disponibile in questa richiesta.", [fonte])

    if riepilogo:
        campi = [{"label": metrica["label"], "value": str(metrica["value"])} for metrica in dati["metrics"]]
        campi.append({"label": "Secondo fattore attivo", "value": str(sum(bool(voce["twoFactorEnabled"]) for voce in righe))})
        return risposta("Indicatori del pannello Utenti dello studio.", [
            {"type": "client_card", "title": "Riepilogo utenti", "fields": campi}, fonte,
        ])

    if ruoli_permesso:
        codice = ruoli_permesso[1].casefold()
        permesso = next((riga for riga in dati["matrix"] if riga["permission"] == codice), None)
        if permesso is None:
            return risposta("Il codice del permesso non è riconosciuto.", [fonte])
        concessioni = {voce["role"]: voce["granted"] for voce in permesso["grants"]}
        blocco = {
            "type": "client_card",
            "title": f"{permesso['category']} · {permesso['label']}",
            "fields": [
                {"label": ruolo["label"], "value": "Concesso" if concessioni[ruolo["role"]] else "Non concesso"}
                for ruolo in righe
            ],
        }
        return risposta(f"Permesso di base {codice} per ruolo dello studio.", [blocco, fonte])

    if permessi_ruolo:
        chiave = _chiave(permessi_ruolo[1])
        corrispondenti = [voce for voce in righe if chiave in {_chiave(voce["role"]), _chiave(voce["label"])}]
        if len(corrispondenti) != 1:
            return risposta("Non ho trovato un ruolo di studio con questo riferimento.", [fonte])
        ruolo = corrispondenti[0]
        blocco = {"type": "client_card", "title": ruolo["label"], "items": ruolo["permissions"]}
        return risposta(f"Permessi di base del ruolo «{ruolo['label']}».", [blocco, fonte])

    if scheda or reset_password:
        chiave = _chiave(reset_password[1] if reset_password else scheda[2])
        corrispondenti = [
            voce for voce in righe if chiave in {_chiave(voce["id"]), _chiave(voce["username"]), _chiave(voce["name"])}
        ]
        if len(corrispondenti) != 1:
            return risposta("Indica lo username o l’ID di un solo utente visibile dello studio.", [fonte])
        voce = corrispondenti[0]
        if reset_password:
            return risposta("Apri la scheda selezionata e inserisci la nuova password temporanea nel modulo IUSENTRA.", [{
                "type": "actions", "items": [{
                    "label": f"Apri reimpostazione password · {voce['username']}",
                    "href": f"/utenti/{quote(voce['id'], safe='')}/modifica#reimpostazione-credenziale",
                }],
            }])
        mostra_permessi = scheda[1].casefold().startswith("permessi")
        personalizzati = scheda[1].casefold() == "permessi personalizzati"
        fonte["items"].insert(0, {
            "label": "Apri Permessi utente" if mostra_permessi else "Apri scheda utente",
            "href": f"/utenti/{quote(voce['id'], safe='')}/{'permessi' if mostra_permessi else 'modifica'}",
        })
        blocco = _scheda_utente(voce)
        if mostra_permessi:
            record = gestore.get(voce["id"])
            if record is None:
                return risposta("La scheda utente non è più disponibile.", [fonte])
            if personalizzati:
                dati_permessi = build_react_profili_payload(get_utenti=lambda: gestore, current_user=utente)
                override = next((riga for riga in dati_permessi["overrides"] if riga["id"] == voce["id"]), None)
                if override is None:
                    return risposta("L’utente usa i permessi di base del ruolo.", [blocco, fonte])
                def sezione(titolo, chiave):
                    return {"type": "client_card", "title": titolo, "items": override[chiave] or ["Nessuno"]}
                return risposta("Permessi personalizzati dell’utente.", [
                    blocco, sezione("Permessi aggiunti", "extraPermissions"),
                    sezione("Permessi negati", "deniedPermissions"),
                    sezione("Permessi effettivi", "effectivePermissions"), fonte,
                ])
            blocco["items"] = record.permessi_effettivi
        return risposta("Scheda dei permessi dell’utente." if mostra_permessi else "Scheda utente dello studio.", [blocco, fonte])

    if filtro:
        chiave = _chiave(filtro)
        righe = [voce for voce in righe if chiave in {_chiave(voce["role"]), _chiave(voce.get("roleLabel") or voce.get("label") or "")}]
    stati = {
        "utenti attivi": ("active", True), "utenti disabilitati": ("active", False),
        "utenti con secondo fattore": ("twoFactorEnabled", True),
        "utenti con permessi personalizzati": ("hasOverride", True),
    }
    if categoria in stati:
        chiave_stato, valore = stati[categoria]
        righe = [voce for voce in righe if bool(voce[chiave_stato]) == valore]
        parametri = {
            "utenti attivi": "attivi", "utenti disabilitati": "disabilitati",
            "utenti con secondo fattore": "secondo-fattore",
            "utenti con permessi personalizzati": "override",
        }
        fonte["items"][0]["href"] += f"?stato={parametri[categoria]}"
    if not righe:
        return risposta("Nessuna voce corrisponde al filtro richiesto.", [fonte])
    pagina = int(pagina_raw or 1)
    totale = (len(righe) + _PER_PAGINA - 1) // _PER_PAGINA
    if pagina > totale:
        return risposta(f"Le voci sono disponibili in {totale} pagine.", [fonte])
    primo = (pagina - 1) * _PER_PAGINA
    selezione = righe[primo:primo + _PER_PAGINA]
    if profili:
        blocchi = [{"type": "client_card", "title": voce["label"], "fields": [
            {"label": "Utenti associati", "value": str(voce["usersCount"])},
            {"label": "Permessi di base", "value": str(voce["permissionsCount"])},
            {"label": "Descrizione", "value": voce["description"]},
        ]} for voce in selezione]
    else:
        blocchi = [_scheda_utente(voce) for voce in selezione]
    testo = f"Voci trovate {len(righe)}. Pagina {pagina} di {totale}."
    if pagina < totale:
        testo += f" Per continuare, ripeti la richiesta con «pagina {pagina + 1}»."
    return risposta(testo, [*blocchi, fonte])


def _scheda_utente(voce: dict) -> dict:
    campi = [{"label": label, "value": voce[key]} for key, label in (
        ("username", "Username"), ("roleLabel", "Ruolo"), ("email", "Email"), ("lastAccess", "Ultimo accesso"),
    ) if voce.get(key)]
    campi.append({"label": "Account", "value": "Attivo" if voce["active"] else "Disabilitato"})
    if voce["hasOverride"]:
        campi.append({"label": "Permessi", "value": "Personalizzati"})
    return {"type": "client_card", "title": voce["name"] or voce["username"], "fields": campi}


def modifica_account_utente_http_payload(question: str) -> dict | None:
    richiesta = re.fullmatch(
        r"(attiva|riattiva|disabilita) (?:l['’]utente|l['’]account di) (?:id )?([\w.@-]{1,160})",
        question.strip().rstrip(".?!"), re.I,
    )
    richiesta_ruolo = re.fullmatch(
        r"(?:cambia|imposta) (?:il )?ruolo dell['’]utente (?:id )?([\w.@-]{1,160}) (?:a|in) (.+)",
        question.strip().rstrip(".?!"), re.I,
    )
    richiesta_profilo = re.fullmatch(
        r"(?:modifica|aggiorna) (?:il )?profilo dell['’]utente (?:id )?([\w.@-]{1,160})"
        r"\s*[;\n]\s*(.+)", question.strip(), re.I | re.S,
    )
    conferma = re.fullmatch(r"conferma (stato account|ruolo utente|profilo utente) studio ([a-f0-9]{24})", question.strip(), re.I)
    if not (richiesta or richiesta_ruolo or richiesta_profilo or conferma):
        return None

    import json
    import secrets
    import time

    from flask import g, request, session
    from pct.auth import RuoloUtente
    from web.helpers import get_utenti
    from web.services.react_utenti_bridge import (
        _role_assignable, update_react_utente_profile, update_react_utente_role, update_react_utente_status,
    )

    from .conferme_operazioni import TTL, crea_conferma, percorso_conferma

    ambito = "stato_account_studio"

    def risposta(testo, blocco=None):
        payload = direct_answer_payload(question, testo, query_type=ambito)
        if blocco:
            payload["lex_unified_chat"] = {"engine": "Utenti IUSENTRA", "renderer_blocks": [blocco]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("utenti.leggi", "utenti.scrivi")):
        return risposta("Il profilo attivo non consente di modificare gli account dello studio.")
    contesto = [str(utente.id), session.get("tenant_slug")]
    gestore = get_utenti()
    def revisione(voce):
        return [voce.ruolo.value, bool(voce.attivo), voce.nome_completo, voce.email]

    if conferma:
        percorso = percorso_conferma(ambito, conferma[2].casefold())
        try:
            dati = json.loads(percorso.read_text(encoding="utf-8"))
            if (dati["contesto"] != contesto or time.time() - dati["creato"] > TTL
                    or dati.get("oggetto") != conferma[1].casefold()):
                return risposta("La conferma non è più valida.")
            percorso.unlink()
        except FileNotFoundError:
            return risposta("La conferma non è più valida.")
        target = gestore.get(dati["id"])
        if target is None or revisione(target) != dati["prima"]:
            return risposta("L’account è cambiato. Riapri la proposta.")
        if "payload" not in dati:
            return risposta("La conferma non è più valida.")
        operazioni = {
            "stato account": update_react_utente_status,
            "ruolo utente": update_react_utente_role,
            "profilo utente": update_react_utente_profile,
        }
        operazione = operazioni.get(dati.get("oggetto"))
        if operazione is None:
            return risposta("La conferma non è più valida.")
        esito = operazione(
            get_utenti=lambda: gestore, current_user=utente, user_id=dati["id"],
            payload=dati["payload"], ip=request.remote_addr or "",
        )
        return risposta(esito["message"])

    modifica = richiesta_ruolo or richiesta_profilo
    riferimento = (modifica[1] if modifica else richiesta[2]).casefold()
    candidati = [
        voce for voce in gestore.tutti() if voce.ruolo != RuoloUtente.SUPERADMIN
        and riferimento in {str(voce.id).casefold(), voce.username.casefold()}
    ]
    if len(candidati) != 1:
        return risposta("Indica lo username o l’ID di un solo utente dello studio.")
    target = candidati[0]
    if richiesta_ruolo:
        ruolo = next((r for r in RuoloUtente if _chiave(r.value) == _chiave(richiesta_ruolo[2])), None)
        if ruolo is None or ruolo == RuoloUtente.SUPERADMIN:
            return risposta("Seleziona un ruolo di studio disponibile nel pannello Utenti.")
        if not _role_assignable(utente, ruolo):
            return risposta("Il ruolo richiede permessi superiori a quelli disponibili.")
        if ruolo == target.ruolo:
            return risposta("L’account ha già il ruolo richiesto.")
        payload = {"role": ruolo.value}
        oggetto = "ruolo utente"
        campi = [{"label": "Ruolo attuale", "value": target.ruolo.value}, {"label": "Ruolo proposto", "value": ruolo.value}]
    elif richiesta_profilo:
        payload = {"name": target.nome_completo, "email": target.email}
        campi = []
        modificati = set()
        for campo in re.split(r"[;\n]+", richiesta_profilo[2]):
            voce = re.fullmatch(r"\s*(nome completo|email)\s*=\s*(.*?)\s*", campo, re.I)
            if not voce:
                return risposta("Indica «nome completo = valore» o «email = valore».")
            nome, valore = voce[1].casefold(), voce[2]
            if nome in modificati:
                return risposta(f"Indica una sola volta il campo {nome}.")
            if nome == "email" and valore and not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", valore):
                return risposta("Indica un indirizzo email valido.")
            chiave = "name" if nome == "nome completo" else "email"
            campi.append({"label": f"{nome.capitalize()} attuale", "value": payload[chiave] or "Assente"})
            campi.append({"label": f"{nome.capitalize()} proposto", "value": valore or "Da svuotare"})
            modificati.add(nome)
            payload[chiave] = valore
        if payload == {"name": target.nome_completo, "email": target.email}:
            return risposta("Il profilo contiene già i valori richiesti.")
        oggetto = "profilo utente"
    else:
        attivo = richiesta[1].casefold() != "disabilita"
        if bool(target.attivo) == attivo:
            return risposta("L’account è già nello stato richiesto.")
        if not attivo and str(target.id) == str(utente.id):
            return risposta("Non puoi disabilitare la sessione corrente.")
        payload = {"active": attivo}
        oggetto = "stato account"
        campi = [{"label": "Ruolo attuale", "value": target.ruolo.value},
                 {"label": "Stato proposto", "value": "Attivo" if attivo else "Disabilitato"}]
    nonce = secrets.token_hex(12)
    crea_conferma(ambito, nonce, {
        "contesto": contesto, "creato": time.time(), "id": target.id,
        "prima": revisione(target), "oggetto": oggetto, "payload": payload,
    })
    return risposta("Controlla l’account e la modifica proposta prima di salvare.", {
        "type": "client_card", "title": target.username,
        "fields": campi,
        "actions": [{
            "label": f"Conferma {oggetto}", "kind": "mutation", "requires_confirmation": True,
            "prompt": f"Conferma {oggetto} studio {nonce}",
        }],
    })


def prepara_nuovo_utente_http_payload(question: str) -> dict | None:
    match = re.fullmatch(
        r"prepara (?:un |il )?nuovo utente(?: username)? ([a-z0-9][a-z0-9_.@-]{0,159})"
        r"\s*[;\n]\s*ruolo\s+([^;\n]+)(?:[;\n](.*))?",
        question.strip(), re.I | re.S,
    )
    if not match:
        return None

    from urllib.parse import urlencode

    from flask import g
    from pct.auth import RuoloUtente
    from web.helpers import get_utenti
    from web.services.react_utenti_bridge import _role_assignable

    def risposta(testo, blocchi=None):
        payload = direct_answer_payload(question, testo, query_type="prepara_nuovo_utente")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Utenti IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("utenti.leggi", "utenti.scrivi")):
        return risposta("Il profilo attivo non consente di preparare nuovi utenti dello studio.")
    username = match[1].casefold()
    ruolo = next((r for r in RuoloUtente if _chiave(r.value) == _chiave(match[2])), None)
    if ruolo is None or ruolo == RuoloUtente.SUPERADMIN or not _role_assignable(utente, ruolo):
        return risposta("Indica un ruolo di studio assegnabile dalla sessione corrente.")
    if get_utenti().get_by_username(username):
        return risposta("Lo username è già presente nello studio.")
    parametri = {"username": username, "ruolo": ruolo.value}
    etichette = {"nome completo": "nome_completo", "email": "email"}
    for riga in re.split(r"[;\n]+", (match[3] or "").strip()):
        if not riga:
            continue
        campo = re.fullmatch(r"\s*(nome completo|email)\s*=\s*([^;\n]{1,250})", riga, re.I)
        if not campo:
            return risposta("Puoi aggiungere «nome completo = valore» o «email = valore». Inserisci la password nel modulo Utenti.")
        chiave = etichette[campo[1].casefold()]
        if chiave in parametri:
            return risposta(f"Indica una sola volta il campo {campo[1]}.")
        valore = campo[2].strip()
        if chiave == "email" and not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", valore):
            return risposta("Indica un indirizzo email valido.")
        parametri[chiave] = valore
    return risposta("Modulo predisposto. Inserisci la password temporanea nel pannello Utenti per creare l’account.", [{
        "type": "actions", "items": [{
            "label": "Apri il modulo del nuovo utente",
            "href": "/utenti/nuovo#precompila-utente?" + urlencode(parametri),
        }],
    }])
