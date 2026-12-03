"""Lettura dei dati studio usati da atti, parcelle e depositi."""
from __future__ import annotations

import json
import re
import secrets
import time

from flask import current_app, g, session

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_RICHIESTA = re.compile(
    r"(?:mostra(?:mi)?|leggi|consulta|quali sono|qual [èe]) "
    r"(?:(?:i|le|l[ao]|il) |l[’'])?"
    r"(?P<tipo>dati(?: anagrafici)?|anagrafica|recapiti|dati fiscali|"
    r"coordinate bancarie|titolare|avvocato titolare|pec|iban|partita iva|codice fiscale|sede)"
    r" (?:dello |di )?studio", re.I,
)
_PANORAMICA_IMPOSTAZIONI = re.compile(
    r"(?:mostra(?:mi)?|consulta|leggi) (?:(?:il )?riepilogo delle |lo stato delle |le )"
    r"impostazioni (?:dello )?studio(?: (da completare))?", re.I,
)
_SEZIONI_IMPOSTAZIONI = {
    "Dati Studio": "studio", "Fatturazione": "fatturazione", "PEC": "pec", "Firma Digitale": "firma",
    "Email SMTP": "smtp", "WhatsApp": "whatsapp", "Automazioni": "scheduler", "AI Locale": "ai",
    "Canali SdI": "sdi", "Pagamenti": "pagamenti", "Notifiche": "notifiche",
    "Backup": "backup", "Calendari": "calendari",
}
_CAMPI = {
    "Anagrafica": (
        ("Nome studio", "nome"), ("Avvocato titolare", "avvocato"),
        ("Qualifica professionale", "qualifica_professionale"),
        ("Ordine degli Avvocati", "ordine_avvocati"), ("Numero iscrizione Albo", "numero_iscrizione_albo"),
        ("C.F. avvocato per PCT", "codice_fiscale_avvocato"), ("Ruolo per deposito", "deposito_telematico_role"),
    ),
    "Sede": (
        ("Indirizzo", "indirizzo"), ("CAP", "cap"), ("Città", "city"), ("Provincia", "province"),
        ("Santo patrono", "patron_name"), ("Giorno", "patron_day"), ("Mese", "patron_month"),
    ),
    "Recapiti": (("Telefono", "telefono"), ("Email studio", "email"), ("PEC", "pec"), ("Sito web", "sito_web")),
    "Dati fiscali": (("Partita IVA", "piva"), ("Codice fiscale studio", "cf")),
    "Coordinate bancarie": (("IBAN", "iban"), ("Banca", "banca"), ("BIC o SWIFT", "bic_swift")),
}
_GRUPPI = {
    "recapiti": "Recapiti", "sede": "Sede", "coordinate bancarie": "Coordinate bancarie",
    "dati fiscali": "Dati fiscali", "titolare": "Anagrafica", "avvocato titolare": "Anagrafica",
}
_SINGOLI = {"pec": "pec", "iban": "iban", "partita iva": "piva", "codice fiscale": "cf"}


def dati_studio_http_payload(question: str) -> dict | None:
    richiesta = _RICHIESTA.fullmatch(question.strip().rstrip(".?!"))
    panoramica = _PANORAMICA_IMPOSTAZIONI.fullmatch(question.strip().rstrip(".?!"))
    if not (richiesta or panoramica):
        return None

    def risposta(messaggio: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="dati_studio")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Impostazioni IUSENTRA", "renderer_blocks": blocchi}
        return payload

    if not g.get("utente_corrente"):
        return risposta("Accedi allo studio per consultare i suoi dati.")

    if panoramica:
        from web.services.react_impostazioni_bridge import build_react_impostazioni_payload

        try:
            sezioni = build_react_impostazioni_payload()["sections"]
        except Exception:
            current_app.logger.exception("Lettura riepilogo delle impostazioni da Lex")
            return risposta("Le impostazioni dello studio non sono disponibili in questo momento.")
        blocchi = []
        for voce in sezioni:
            if panoramica[1] and voce["status"] != "da completare":
                continue
            scheda = _scheda(voce["label"], [("Stato configurazione", voce["status"]), ("Funzione", voce["note"])])
            if tab := _SEZIONI_IMPOSTAZIONI.get(voce["label"]):
                scheda["actions"] = [{"label": f"Apri {voce['label']}", "href": f"/impostazioni?tab={tab}"}]
            blocchi.append(scheda)
        return risposta(f"{len(blocchi)} sezioni nelle impostazioni dello studio.", blocchi)
    from web.services.react_impostazioni_bridge import leggi_dati_studio

    try:
        dati = leggi_dati_studio()
    except Exception:
        current_app.logger.exception("Lettura dei dati studio da Lex non riuscita")
        return risposta("Non riesco a leggere i dati dello studio in questa richiesta.")

    tipo = richiesta["tipo"].casefold()
    gruppo = _GRUPPI.get(tipo)
    campo = _SINGOLI.get(tipo)
    blocchi = []
    for titolo, etichette in _CAMPI.items():
        if gruppo and titolo != gruppo:
            continue
        valori = [(etichetta, dati[chiave]) for etichetta, chiave in etichette
                  if (not campo or campo == chiave) and dati.get(chiave)]
        if valori:
            blocchi.append(_scheda(titolo, valori))
    testo = "Dati registrati nelle impostazioni dello studio." if blocchi else "Il dato richiesto non è impostato."
    blocchi.append({"type": "actions", "title": "Impostazioni", "items": [
        {"label": "Apri Dati Studio", "href": "/impostazioni"},
    ]})
    return risposta(testo, blocchi)


_MODIFICA = re.compile(
    r"""(?:modifica|aggiorna|imposta) (?:il |la |l[’'])?(?P<campo>[^"=]+?)"""
    r' (?:dello |di )?studio (?:a |in |come )?(?P<valore>"[^"\r\n]+"|“[^”\r\n]+”)', re.I,
)
_CONFERMA = re.compile(r"conferma modifica dati studio ([a-f0-9]{24})", re.I)
_AMBITO = "aggiorna_dati_studio"
_MODIFICABILI = {etichetta.casefold(): chiave for campi in _CAMPI.values() for etichetta, chiave in campi
                 if chiave not in {"pec", "deposito_telematico_role"}}
_MODIFICABILI.update({
    "nome": "nome", "email": "email", "codice fiscale": "cf", "città": "city", "bic": "bic_swift",
    "numero iscrizione albo": "numero_iscrizione_albo", "codice fiscale avvocato": "codice_fiscale_avvocato",
    "giorno patrono": "patron_day", "mese patrono": "patron_month",
})


def modifica_dati_studio_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".?!")
    modifica = _MODIFICA.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo)
    if not (modifica or conferma):
        return None

    def risposta(messaggio: str, scheda: dict | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type=_AMBITO)
        if scheda is not None:
            payload["lex_unified_chat"] = {"engine": "Impostazioni IUSENTRA", "renderer_blocks": [scheda]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("admin.configura"):
        return risposta("Il profilo attivo non consente di modificare i dati dello studio.")

    from web.services.react_impostazioni_bridge import dati_studio_per_modifica, update_react_impostazioni_section

    try:
        if conferma:
            percorso = percorso_conferma(_AMBITO, conferma[1].lower())
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta.get("utente") != str(utente.id) or proposta.get("studio") != session.get("tenant_slug")
                    or time.time() - proposta.get("creato", 0) > TTL):
                return risposta("La conferma non è più valida. Riapri la proposta.")
            percorso.unlink()
            campo = proposta["campo"]
            esito = update_react_impostazioni_section(
                "studio", {campo: proposta["valore"]}, revisione_attesa=proposta["revisione"],
            )
            if not esito["ok"]:
                errore = next(iter(esito.get("errors", {}).values()), "")
                return risposta(" ".join(filter(None, (esito["message"], errore))))
            configurato = esito["studio"].get(campo)
            return risposta(esito["message"], _scheda("Dati dello studio", [(proposta["etichetta"], configurato)]))

        etichetta = modifica["campo"].strip()
        campo = _MODIFICABILI.get(etichetta.casefold())
        if not campo:
            return risposta("Indica un campo presente in Dati Studio, per esempio telefono, indirizzo o partita IVA.")
        valore = modifica["valore"][1:-1].strip()
        if not valore or len(valore) > 400:
            return risposta("Indica un valore da uno a 400 caratteri.")
        if campo in {"patron_day", "patron_month"}:
            limite = 31 if campo == "patron_day" else 12
            if not re.fullmatch(r"[0-9]{1,2}", valore) or not 0 <= int(valore) <= limite:
                return risposta(f"Indica un numero tra 0 e {limite}.")
            valore = int(valore)

        attuali, revisione = dati_studio_per_modifica()
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {
            "creato": time.time(), "utente": str(utente.id), "studio": session.get("tenant_slug"),
            "etichetta": etichetta, "campo": campo, "valore": valore, "revisione": revisione,
        })
        scheda = _scheda(etichetta, [("Valore attuale", attuali[campo] or "Non impostato"), ("Nuovo valore", valore)])
        scheda["actions"] = [
            {"label": "Conferma modifica dati studio", "kind": "mutation", "requires_confirmation": True,
             "prompt": f"Conferma modifica dati studio {nonce}"},
        ]
        return risposta("Verifica il nuovo valore prima di salvare.", scheda)
    except FileNotFoundError:
        return risposta("La conferma non è più valida. Riapri la proposta.")
    except Exception:
        current_app.logger.exception("Modifica dei dati studio da Lex non riuscita")
        return risposta("Il gestionale non ha completato la modifica dei dati dello studio.")


_ORGANIZZAZIONE = re.compile(
    r"(?:mostra(?:mi)?|consulta|leggi) (?:(?:il|gli|i) )?(quadro organizzativo|indicatori|presidi) dello studio"
    r"(?: per (clienti|fascicoli|utenti|scadenze|backup|economico|documentale|registro|sito))?[.!?]?", re.I,
)


def organizzazione_studio_http_payload(question: str) -> dict | None:
    match = _ORGANIZZAZIONE.fullmatch(question.strip())
    if not match:
        return None

    from web.blueprints.api_v1_react import studio_page

    def risposta(testo, blocchi=None):
        payload = direct_answer_payload(question, testo, query_type="organizzazione_studio")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Dati e organizzazione IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not any(utente.ha_permesso(p) for p in ("admin.leggi", "fascicoli.leggi")):
        return risposta("Il profilo attivo non consente di consultare il quadro organizzativo dello studio.")
    dati = studio_page().get_json()
    if not dati or not dati.get("ok"):
        return risposta("Il quadro organizzativo dello studio non è disponibile.")

    permessi = {
        "clienti": ("clienti.leggi",), "fascicoli": ("fascicoli.leggi", "clienti.leggi"),
        "utenti": ("utenti.leggi",), "scadenze": ("scadenziario.leggi", "clienti.leggi"),
        "backup": ("backup.leggi",), "economico": ("fatturazione.leggi",),
        "documentale": ("fascicoli.leggi", "scadenziario.leggi", "clienti.leggi"),
        "registro": ("audit.leggi",), "sito": ("admin.configura",),
    }

    categoria = (match[2] or "").casefold()

    def visibile(voce):
        ident = voce["id"]
        return (not categoria or ident == categoria) and ident in permessi and all(
            utente.ha_permesso(p) for p in permessi[ident]
        )

    blocchi = []
    vista = match[1].casefold()
    if vista != "presidi":
        for voce in filter(visibile, dati["metrics"]):
            scheda = _scheda(voce["label"], [("Valore", str(voce["value"])), ("Descrizione", voce["note"])])
            dettagli = dati.get("metricContexts", {}).get(voce["id"], [])
            if dettagli and not categoria:
                scheda["actions"] = [{
                    "label": "Mostra il dettaglio",
                    "prompt": f"Mostra gli indicatori dello studio per {voce['id']}",
                }]
            blocchi.append(scheda)
            if categoria:
                for dettaglio in dettagli:
                    scheda_dettaglio = _scheda(dettaglio["label"], [
                        ("Valore", str(dettaglio["value"])), ("Descrizione", dettaglio["note"]),
                    ])
                    scheda_dettaglio["actions"] = [{"label": "Apri nel gestionale", "href": dettaglio["href"]}]
                    blocchi.append(scheda_dettaglio)
    if vista != "indicatori":
        for voce in filter(visibile, dati["health"]):
            blocchi.append(_scheda(voce["label"], [
                ("Stato", voce["status"]), ("Valore", str(voce["value"])), ("Descrizione", voce["note"]),
            ]))
    if not blocchi:
        return risposta("Nessun indicatore organizzativo è disponibile al profilo attivo.")
    blocchi.append({"type": "actions", "items": [{"label": "Apri Dati e organizzazione dello studio", "href": "/studio"}]})
    return risposta(f"Quadro organizzativo di {dati['studio']['name']}.", blocchi)
