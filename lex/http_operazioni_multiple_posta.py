"""Azioni native confermate su una selezione esplicita di messaggi."""
from __future__ import annotations

import json
import re
import secrets
import time
from hashlib import sha256
from urllib.parse import urlencode

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda
from .http_ricerca_email import _RICHIESTA as _RICERCA_EMAIL, filtri_ricerca_email

_AMBITO = "operazioni_multiple_posta"
_RICHIESTA = re.compile(
    r"(segna come (?:non )?lett[aeio]|ripristina dal cestino|sposta nel cestino|elimina definitivamente) (?:(?:i|il) )?"
    r"messaggio? (?:della |dell[’'])?(PEC|e-?mail ordinaria|posta ordinaria) id "
    r"([a-z0-9_-]+(?:\s*,\s*[a-z0-9_-]+)*)[.!?]?", re.I,
)
_LETTURA_FILTRATA = re.compile(
    r'(?:segna come lett[ei]) tutt[ei] (?:(?:i messaggi (?:della |dell[’\'])?)|le )'
    r'(?P<casella>PEC|e-?mail ordinari[ae]|posta ordinaria)\b(?P<criteri>[^\r\n]*)', re.I,
)
_CONFERMA = re.compile(r"conferma operazione multipla posta ([a-f0-9]{24})[.!?]?", re.I)
_ETICHETTE = {
    "read": "Segna come letti",
    "trash": "Sposta nel cestino",
    "delete": "Elimina definitivamente dal cestino",
    "restore": "Ripristina dal cestino",
    "unread": "Segna come non letto",
}


def operazioni_multiple_posta_http_payload(question: str) -> dict | None:
    proposta = _RICHIESTA.fullmatch(question.strip())
    conferma = _CONFERMA.fullmatch(question.strip())
    filtrata = _LETTURA_FILTRATA.fullmatch(question.strip())
    if not (proposta or conferma or filtrata):
        return None

    from flask import current_app, g, session
    from pct.sync import FileLock
    from web.blueprints import email_client, email_ordinaria
    from web.blueprints.api_v1_react import _email_bulk_action, _tenant_cfg_value, _tenant_runtime_label
    from web.services.email_selection import select_mailbox_ids
    from web.services.permessi_route import utente_ha_permesso

    caselle = {
        "pec": ("PEC", "/email/", "EMAIL_CASELLA_DB", "./email/casella.json", "email", email_client._get_gestore),
        "ordinaria": ("Email ordinaria", "/email-ordinaria/", "EMAIL_ORDINARIA_DB", "./email/ordinaria.json",
                      "email_ordinaria", email_ordinaria._get_gestore),
    }

    def risposta(testo, schede=(), azioni=()):
        payload = direct_answer_payload(question, testo, query_type=_AMBITO)
        blocchi = list(schede)
        if azioni:
            blocchi.append({"type": "actions", "items": list(azioni)})
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Comunicazioni IUSENTRA", "renderer_blocks": blocchi}
        return payload

    def selezione(carica, ids, azione):
        gestore = carica()
        leggi = getattr(gestore, "get_readonly", gestore.get)
        righe = [leggi(ident) for ident in ids]
        if any(messaggio is None for messaggio in righe):
            return None, "Almeno un messaggio selezionato non è disponibile nella casella indicata."
        if azione in {"read", "unread", "delete", "restore"}:
            attesa = "INBOX" if azione in {"read", "unread"} else "CESTINO"
            if any(messaggio.cartella != attesa for messaggio in righe):
                return None, "La selezione comprende messaggi fuori dalla cartella prevista per l’operazione."
        elif any(messaggio.cartella == "CESTINO" for messaggio in righe):
            return None, "Almeno un messaggio è già nel cestino. Correggi la selezione."
        return righe, ""

    def revisione(righe):
        dati = [messaggio.to_dict() for messaggio in righe]
        return sha256(json.dumps(dati, sort_keys=True, default=str).encode("utf-8")).hexdigest()

    if not utente_ha_permesso("messaggi.leggi"):
        return risposta("Il profilo attivo non consente di consultare la casella.")
    contesto = [str(g.utente_corrente.id), session.get("tenant_slug")]
    filtri = {}
    try:
        if conferma:
            percorso = percorso_conferma(_AMBITO, conferma[1].casefold())
            try:
                dati = json.loads(percorso.read_text(encoding="utf-8"))
            except FileNotFoundError:
                return risposta("La conferma non è più disponibile.")
            if dati["contesto"] != contesto or time.time() - dati["creato"] > TTL:
                return risposta("La conferma non è valida per la sessione attiva.")
            canale, azione, ids = dati["canale"], dati["azione"], dati["ids"]
            filtri = dati.get("filtri", {})
        elif filtrata:
            casella = filtrata["casella"]
            if casella.casefold() == "posta ordinaria":
                casella = "email ordinaria"
            criteri_utente = filtrata["criteri"].strip().rstrip(".!?").strip()
            if criteri_utente.casefold() == "nella posta in arrivo":
                criteri_utente = "cartella inbox"
            ricerca = _RICERCA_EMAIL.fullmatch(f"Cerca {casella} {criteri_utente}")
            if not ricerca:
                return risposta("Indica i filtri della ricerca nella posta in arrivo.")
            try:
                ordinaria, _, criteri = filtri_ricerca_email(ricerca, lettura_multipla=True)
            except ValueError as exc:
                return risposta(str(exc))
            canale = "ordinaria" if ordinaria else "pec"
            azione, ids = "read", []
            filtri = {chiave: valore for chiave, valore in criteri.items() if valore}
        else:
            verbo, casella, lista = proposta.groups()
            verbo = verbo.casefold()
            if verbo.startswith("segna"):
                azione = "unread" if " non " in verbo else "read"
            elif verbo.startswith("ripristina"):
                azione = "restore"
            else:
                azione = "trash" if verbo.startswith("sposta") else "delete"
            canale = "pec" if casella.casefold() == "pec" else "ordinaria"
            ids = list(dict.fromkeys(ident.strip() for ident in lista.split(",")))
            if len(ids) > 50 or any(len(ident) > 200 for ident in ids):
                return risposta("Indica fino a 50 ID di messaggio separati da virgole.")
        if azione in {"unread", "restore"} and len(ids) != 1:
            return risposta("Indica un solo ID per ripristinare il messaggio o segnarlo come non letto.")
        if not (utente_ha_permesso("admin.configura") or (azione != "delete" and utente_ha_permesso("messaggi.scrivi"))):
            return risposta("Il profilo attivo non consente questa operazione sulla posta.")
        nome, href, db_key, db_path, prefix, carica = caselle[canale]
        link = {"label": f"Apri {nome}", "href": href}
        if filtri:
            link = {"label": "Apri i risultati filtrati", "href": f"{href}?{urlencode(filtri)}"}

        def ids_filtrati():
            return sorted(set(select_mailbox_ids(
                _tenant_cfg_value(db_key, db_path), filtri,
                ordinary=canale == "ordinaria", tenant_id=_tenant_runtime_label(),
            )["ids"]))

        if conferma:
            lock = percorso_conferma("svuota_cestino_posta", canale)
            with FileLock(str(lock)):
                if not percorso.exists():
                    return risposta("La conferma non è più disponibile.")
                if filtri and ids_filtrati() != ids:
                    percorso.unlink(missing_ok=True)
                    return risposta("La selezione è cambiata. Riapri la proposta.")
                righe, errore = selezione(carica, ids, azione)
                if errore or revisione(righe) != dati["revisione"]:
                    return risposta("La selezione è cambiata. Riapri la proposta.")
                if azione in {"unread", "restore"}:
                    gestore = carica()
                    messaggio = gestore.get(ids[0])
                    if messaggio is None or revisione([messaggio]) != dati["revisione"]:
                        return risposta("Il messaggio è cambiato. Riapri la proposta.")
                    if azione == "unread":
                        gestore.marca_non_letta(ids[0])
                        testo = "Messaggio segnato come non letto."
                    else:
                        gestore.ripristina(ids[0])
                        testo = "Messaggio ripristinato dal cestino nella posta in arrivo."
                    current_app.extensions["core_runtime"]["audit"](
                        f"{prefix}.{azione}", "email", ids[0], dettagli="Operazione confermata in Lex.",
                    )
                else:
                    esito = current_app.make_response(_email_bulk_action(
                        db_key=db_key, default_db_path=db_path, resource_prefix=prefix,
                        dati_operazione={"action": azione, "ids": ids},
                    ))
                    risultato = esito.get_json(silent=True) or {}
                    if esito.status_code >= 300 or not risultato.get("ok"):
                        return risposta(risultato.get("message") or "Il gestionale non ha confermato l’operazione.")
                    testo = risultato.get("message") or f"Messaggi aggiornati: {len(risultato.get('updated') or [])}."
                percorso.unlink(missing_ok=True)
            return risposta(testo, azioni=[link])

        if filtri:
            ids = ids_filtrati()
            if not ids:
                return risposta("Nessun messaggio corrisponde al filtro nella posta in arrivo.", azioni=[link])
        righe, errore = selezione(carica, ids, azione)
        if errore:
            return risposta(errore)
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {
            "contesto": contesto, "creato": time.time(), "canale": canale, "azione": azione,
            "ids": ids, "revisione": revisione(righe), "filtri": filtri,
        })
        campi = [("Operazione", _ETICHETTE[azione]), ("Messaggi selezionati", str(len(ids)))]
        if filtri:
            etichette = {
                "cartella": "Cartella", "oggetto": "Oggetto", "mittente": "Mittente", "q": "Testo", "stato": "Lettura",
                "con_allegati": "Con allegati", "data_da": "Dal", "data_a": "Al", "pst": "Solo PEC/PST",
                "collegate": "Con auto-esiti registrati", "da_presidiare": "Da presidiare", "stato_pct": "Esito PCT",
            }
            flag = {"con_allegati", "pst", "collegate", "da_presidiare"}
            valori_lettura = {"LETTA": "Letta", "NON_LETTA": "Non letta"}
            for chiave, valore in filtri.items():
                if chiave == "cartella":
                    valore = "Posta in arrivo"
                elif chiave in flag:
                    valore = "Sì"
                elif chiave == "stato":
                    valore = valori_lettura[valore]
                campi.append((etichette[chiave], valore))
            if len(ids) > 8:
                campi.append(("Anteprima", "Primi 8 messaggi della selezione"))
        schede = [_scheda(nome, campi)]
        anteprima = zip(ids[:8], righe[:8]) if filtri else zip(ids, righe)
        schede.extend(_scheda(messaggio.oggetto or "Senza oggetto", [("ID messaggio", ident)])
                      for ident, messaggio in anteprima)
        conferma_azione = {
            "label": "Conferma operazione sui messaggi", "prompt": f"Conferma operazione multipla posta {nonce}",
        }
        azioni = [conferma_azione, link] if filtri else [conferma_azione]
        return risposta("Verifica la selezione prima di confermare l’operazione.", schede, azioni)
    except Exception:
        current_app.logger.exception("Operazione multipla Lex sulla posta non riuscita")
        return risposta("Operazione interrotta. Verifica la cartella della posta prima di riprovare.")
