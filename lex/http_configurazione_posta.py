"""Lettura e apertura delle impostazioni native PEC e SMTP."""
from __future__ import annotations

import json
import re
import secrets
import time

from flask import current_app, g, session

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_CANALI = r"(?P<canale>pec|smtp|posta elettronica ordinaria|email ordinaria)"
_LEGGI = re.compile(
    r"(?:mostra(?:mi)?|leggi|consulta) (?:la |le |i )?"
    r"(?:configurazione|impostazioni|parametri(?: di connessione)?|stato configurazione)"
    r" (?:della |delle )?" + _CANALI + r"(?: dello studio)?", re.I,
)
_APRI = re.compile(
    r"(?:apri (?:le )?impostazioni|configura) (?:la |della )?(?:password (?:della )?)?" + _CANALI + r"(?: dello studio)?", re.I,
)
_TEST = re.compile(
    r"(?:verifica|prova|testa) (?:la )?(?:(?P<direzione>connessione|invio|ricezione) (?:della )?)?"
    + _CANALI + r"(?: (?P<protocollo>imap|smtp))?(?: dello studio)?", re.I,
)
_TEST_NATIVE = {("pec", "invio"): "pec-smtp", ("pec", "ricezione"): "pec-imap",
                ("smtp", "invio"): "smtp", ("smtp", "ricezione"): "smtp-imap"}

_CAMPI = {
    "pec": (
        ("Indirizzo PEC", "indirizzo"), ("Nome utente", "username"),
        ("Server invio SMTP", "smtp_host"), ("Porta SMTP", "smtp_port"),
        ("Server ricezione IMAP", "imap_host"), ("Porta IMAP", "imap_port"),
        ("SSL", "use_ssl"),
    ),
    "smtp": (
        ("Mittente", "from_name"), ("Indirizzo mittente", "from_address"), ("Nome utente", "username"),
        ("Server invio SMTP", "host"), ("Porta SMTP", "port"), ("TLS per SMTP", "use_tls"),
        ("Server ricezione IMAP", "imap_host"), ("Porta IMAP", "imap_port"), ("SSL per IMAP", "imap_use_ssl"),
    ),
}


def configurazione_posta_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".?!")
    lettura = _LEGGI.fullmatch(testo)
    test = _TEST.fullmatch(testo)
    richiesta = lettura or test or _APRI.fullmatch(testo)
    if not richiesta:
        return None

    def risposta(messaggio: str, scheda: dict | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="configurazione_posta")
        if scheda is not None:
            payload["lex_unified_chat"] = {"engine": "Impostazioni IUSENTRA", "renderer_blocks": [scheda]}
        return payload

    utente = g.get("utente_corrente")
    if not utente:
        return risposta("Accedi allo studio per consultare le impostazioni di posta.")
    if not lettura and not utente.ha_permesso("admin.configura"):
        return risposta("Il profilo attivo non consente di configurare o verificare i canali di posta.")

    canale = "pec" if richiesta["canale"].casefold() == "pec" else "smtp"
    titolo = "PEC" if canale == "pec" else "Email ordinaria"
    dettagli = []
    testo_risposta = "Apri il modulo IUSENTRA per modificare la configurazione."
    if lettura:
        from web.services.react_impostazioni_bridge import leggi_configurazione_posta

        try:
            dati = leggi_configurazione_posta(canale)
        except Exception:
            current_app.logger.exception("Lettura configurazione posta da Lex non riuscita")
            return risposta("Non riesco a leggere la configurazione del canale di posta.")
        for etichetta, chiave in _CAMPI[canale]:
            valore = dati[chiave]
            dettagli.append((etichetta, ("Sì" if valore else "No") if isinstance(valore, bool) else valore))
        dettagli.append(("Password", "Salvata" if dati["password"]["present"] else "Non salvata"))
        testo_risposta = f"Parametri registrati per {titolo}."
    elif test:
        direzione = (test["direzione"] or "").casefold()
        protocollo = (test["protocollo"] or "").casefold()
        da_protocollo = {"imap": "ricezione", "smtp": "invio"}.get(protocollo, "")
        if direzione in {"invio", "ricezione"} and da_protocollo and direzione != da_protocollo:
            return risposta("Indica invio SMTP oppure ricezione IMAP.")
        operazione = da_protocollo or direzione
        if operazione not in {"invio", "ricezione"} and canale == "smtp" and test["canale"].casefold() == "smtp":
            operazione = "invio"
        if operazione in {"invio", "ricezione"}:
            from web.services.react_impostazioni_bridge import run_react_impostazioni_test

            prova = f"Verifica {operazione} {'PEC' if canale == 'pec' else 'email'}"
            try:
                esito = run_react_impostazioni_test(_TEST_NATIVE[canale, operazione], {})
            except Exception:
                current_app.logger.exception("Verifica connessione posta da Lex non riuscita")
                esito = {}
            dettagli.append(("Operazione", prova))
            if esito.get("local_signer_required"):
                dettagli.append(("Esito", "Richiede Local Signer"))
                testo_risposta = f"Apri il modulo sul PC con IUSENTRA Local Signer e usa «{prova}»."
            elif esito.get("ok"):
                dettagli.append(("Esito", "Connessione riuscita"))
                testo_risposta = "IUSENTRA ha verificato la connessione con i parametri salvati."
            else:
                dettagli.append(("Esito", "Connessione non riuscita"))
                testo_risposta = f"Il controllo della connessione non è riuscito. Usa «{prova}» nel modulo per i dettagli."
        else:
            testo_risposta = f"Per {titolo} puoi chiedere a Lex la verifica di invio SMTP o di ricezione IMAP."
    scheda = _scheda(titolo, dettagli)
    scheda["actions"] = [{"label": f"Apri impostazioni {titolo}", "href": f"/impostazioni?tab={canale}"}]
    return risposta(testo_risposta, scheda)


_MODIFICA = re.compile(
    r"""(?:modifica|aggiorna|imposta) (?:(?:il|la) |l[’'])?(?P<campo>[^"=]+?) (?:della |dell[’']|di )?"""
    + _CANALI + r' (?:a|in|su) (?P<valore>"[^"\r\n]+"|“[^”\r\n]+”)', re.I,
)
_CONFERMA = re.compile(r"conferma modifica parametri posta ([a-f0-9]{24})", re.I)
_AMBITO = "modifica_configurazione_posta"
_ALIAS_COMUNI = {"username": "username", "server imap": "imap_host", "porta ricezione": "imap_port"}
_ALIAS = {
    "pec": {**_ALIAS_COMUNI, "indirizzo": "indirizzo", "server smtp": "smtp_host", "porta invio": "smtp_port"},
    "smtp": {**_ALIAS_COMUNI, "server smtp": "host", "porta invio": "port", "email mittente": "from_address",
             "nome mittente": "from_name", "tls": "use_tls", "ssl": "imap_use_ssl"},
}


def modifica_configurazione_posta_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".?!")
    richiesta = _MODIFICA.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo)
    if not richiesta and not conferma:
        return None

    def risposta(messaggio: str, scheda: dict | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type=_AMBITO)
        if scheda is not None:
            payload["lex_unified_chat"] = {"engine": "Impostazioni IUSENTRA", "renderer_blocks": [scheda]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("admin.configura"):
        return risposta("Il profilo attivo non consente di modificare i parametri di posta.")

    from web.services.react_impostazioni_bridge import posta_per_modifica, update_react_impostazioni_section

    try:
        if conferma:
            percorso = percorso_conferma(_AMBITO, conferma[1].lower())
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta.get("utente") != str(utente.id) or proposta.get("studio") != session.get("tenant_slug")
                    or time.time() - proposta.get("creato", 0) > TTL):
                return risposta("La conferma non è più valida. Riapri la proposta.")
            percorso.unlink()
            canale, campo = proposta["canale"], proposta["campo"]
            esito = update_react_impostazioni_section(
                canale, {campo: proposta["valore"]}, revisione_attesa=proposta["revisione"],
            )
            if not esito["ok"]:
                return risposta(esito["message"])
            salvato = esito[canale][campo]
            if isinstance(salvato, bool):
                salvato = "Sì" if salvato else "No"
            return risposta(esito["message"], _scheda("Parametri salvati", [(proposta["etichetta"], salvato)]))

        canale = "pec" if richiesta["canale"].casefold() == "pec" else "smtp"
        testo_campo = richiesta["campo"].strip().casefold()
        campi = {etichetta.casefold(): chiave for etichetta, chiave in _CAMPI[canale]}
        campo = {**campi, **_ALIAS[canale]}.get(testo_campo)
        if campo is None:
            scheda = _scheda("Parametri di posta", [])
            scheda["actions"] = [{"label": "Apri il modulo di IUSENTRA", "href": f"/impostazioni?tab={canale}"}]
            return risposta("Per questo campo usa il modulo riservato di IUSENTRA.", scheda)

        valore = richiesta["valore"][1:-1].strip()
        if not valore or len(valore) > 254:
            return risposta("Indica un valore da uno a 254 caratteri.")
        if campo in {"port", "smtp_port", "imap_port"}:
            if not re.fullmatch(r"[0-9]{1,5}", valore) or not 1 <= int(valore) <= 65535:
                return risposta("Indica una porta intera tra 1 e 65535.")
            valore = int(valore)
        elif campo in {"use_tls", "use_ssl", "imap_use_ssl"}:
            scelte = {"sì": True, "si": True, "no": False}
            if valore.casefold() not in scelte:
                return risposta("Indica «sì» o «no».")
            valore = scelte[valore.casefold()]
        elif campo in {"indirizzo", "from_address"} and not re.fullmatch(r"[^\s@]+@[^\s@]+", valore):
            return risposta("Indica un indirizzo email valido.")
        elif campo in {"host", "smtp_host", "imap_host"} and not re.fullmatch(r"[A-Za-z0-9._:-]+", valore):
            return risposta("Indica il nome del server senza indirizzo web o percorso.")

        attuali, revisione = posta_per_modifica(canale)
        etichetta = next(nome for nome, chiave in _CAMPI[canale] if chiave == campo)
        precedente = attuali[campo]
        nuovo = valore
        if isinstance(valore, bool):
            precedente, nuovo = ("Sì" if precedente else "No"), ("Sì" if nuovo else "No")
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {
            "creato": time.time(), "utente": str(utente.id), "studio": session.get("tenant_slug"),
            "canale": canale, "campo": campo, "etichetta": etichetta, "valore": valore, "revisione": revisione,
        })
        scheda = _scheda(etichetta, [("Valore attuale", precedente or "Non impostato"), ("Nuovo valore", nuovo)])
        scheda["actions"] = [
            {"label": "Conferma modifica parametri posta", "kind": "mutation", "requires_confirmation": True,
             "prompt": f"Conferma modifica parametri posta {nonce}"},
        ]
        return risposta("Verifica il nuovo parametro di posta prima del salvataggio.", scheda)
    except FileNotFoundError:
        return risposta("La conferma non è più valida. Riapri la proposta.")
    except Exception:
        current_app.logger.exception("Modifica dei parametri di posta da Lex non riuscita")
        return risposta("Il gestionale non ha completato la modifica dei parametri.")
