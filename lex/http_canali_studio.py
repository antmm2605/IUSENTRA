"""Lettura dei canali SdI e dei provider di pagamento configurati nello studio."""
from __future__ import annotations

import re

from flask import g

from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_SDI = re.compile(
    r"(?:mostra|leggi|consulta|verifica) (?:le impostazioni (?:del|dei) |lo stato del |il |i |la )?"
    r"(?:canal[ei] sdi|sistema di interscambio|fatturazione elettronica|lo stato (?:dello|del) sdi|le impostazioni sdi)", re.I,
)
_FONTI_SDI = re.compile(r"(?:mostra|leggi|consulta) (?:le )?fonti (?:del |dello )?sdi", re.I)
_PAGAMENTI = re.compile(
    r"(?:mostra|leggi|consulta|verifica) (?:le impostazioni dei pagamenti|"
    r"(?:i )?canali di pagamento(?: dello studio)?|lo stato dei provider di pagamento)", re.I,
)
_MODALITA_SDI = {
    "manuale": "Manuale tramite portale o intermediario",
    "intermediario": "Intermediario", "canale_accreditato": "Canale accreditato",
}
_PROVIDER = {"stripe": "Stripe", "paypal": "PayPal", "satispay": "Satispay", "sumup": "SumUp", "bonifico": "Bonifico"}


def canali_studio_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".?!")
    sdi = _SDI.fullmatch(testo)
    pagamenti = _PAGAMENTI.fullmatch(testo)
    fonti = _FONTI_SDI.fullmatch(testo)
    if not (sdi or pagamenti or fonti):
        return None

    def risposta(messaggio: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="canali_studio")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Impostazioni IUSENTRA", "renderer_blocks": blocchi}
        return payload

    if not g.get("utente_corrente"):
        return risposta("Accedi allo studio per consultare i canali configurati.")

    from web.services.react_impostazioni_bridge import build_react_impostazioni_payload

    impostazioni = build_react_impostazioni_payload()
    if fonti:
        fonti_sdi = (impostazioni.get("sdi") or {}).get("fonti", [])
        blocchi = [{"type": "client_card", "title": fonte["label"], "items": [fonte["scope"]]} for fonte in fonti_sdi]
        blocchi.append({"type": "actions", "items": [
            {"label": "Apri Fatture elettroniche (SdI)", "href": "/impostazioni/sdi"},
            *[{"label": fonte["label"], "href": fonte["url"]} for fonte in fonti_sdi if fonte["url"].startswith("https://")],
        ]})
        return risposta("Fonti SdI elencate nelle impostazioni di IUSENTRA.", blocchi)
    if sdi:
        dati = impostazioni.get("sdi") or {}
        if not dati:
            return risposta("Le impostazioni SdI non sono disponibili.")
        modalita = dati.get("modalita")
        scheda = _scheda("Sistema di Interscambio", [
            ("Servizio abilitato", "Sì" if dati["abilitato"] else "No"),
            ("Modalità", _MODALITA_SDI.get(modalita, modalita)),
            ("Canale configurato", "Sì" if dati["canale_configurato"] else "No"),
            ("Invio automatico impostato", "Sì" if dati["auto_invio_abilitato"] else "No"),
            ("Intermediario", dati.get("nome_intermediario")),
            ("Codice canale", dati.get("codice_canale")),
            ("PEC notifiche", dati.get("pec_notifiche")),
        ])
        scheda["items"] = [avviso["message"] for avviso in impostazioni.get("warnings") or []
                           if avviso.get("message") and str(avviso.get("code") or "").startswith("sdi_")]
        scheda["actions"] = [{"label": "Apri Canali SdI", "href": "/impostazioni/sdi"}]
        return risposta(dati.get("presidio") or "Ho recuperato le impostazioni del canale SdI.", [scheda])

    dati = impostazioni.get("pagamenti") or {}
    if not dati.get("available"):
        return risposta("Le impostazioni dei pagamenti non sono disponibili.")
    attivi = set(dati.get("provider_attivi") or [])
    blocchi = []
    for chiave, nome in _PROVIDER.items():
        abilitato = dati.get(f"{chiave}_abilitato")
        stato = "Configurato e attivo" if chiave in attivi else "Configurazione da completare" if abilitato else "Disabilitato"
        blocchi.append(_scheda(nome, [("Stato", stato), ("Modalità", dati.get(f"{chiave}_modo") if abilitato else None)]))
    statistiche = dati.get("statistiche") or {}
    riepilogo = _scheda("Link di pagamento", [
        ("Totale", statistiche.get("totale_link")), ("In attesa", statistiche.get("attesi")),
        ("Pagati", statistiche.get("pagati")), ("Falliti", statistiche.get("falliti")), ("Scaduti", statistiche.get("scaduti")),
    ])
    riepilogo["actions"] = [{"label": "Apri Impostazioni pagamenti", "href": "/impostazioni?tab=pagamenti"}]
    return risposta("Ho recuperato lo stato dei canali nelle impostazioni dello studio.", [*blocchi, riepilogo])


_CAMBIO_PROVIDER = re.compile(r"(abilita|disabilita) (stripe|paypal|satispay|sumup|(?:il )?bonifico)(?: nei pagamenti)?", re.I)
_MODO_PROVIDER = re.compile(r"imposta (stripe|paypal|satispay) in modalit[àa] (test|sandbox|live|production)", re.I)
_CAMBIO_SDI = re.compile(r"(abilita|disabilita) (?:il canale sdi|l[’']invio automatico sdi)", re.I)
_MODO_SDI = re.compile(r"imposta (?:il canale )?sdi in modalit[àa] (manuale|intermediario|canale accreditato)", re.I)
_CAMPO_SDI = re.compile(
    r"imposta (?:il |la )?(nome intermediario|codice canale|pec notifiche) sdi a (.+)", re.I,
)
_CAMPI_SDI = {
    "nome intermediario": ("nome_intermediario", "Nome intermediario"),
    "codice canale": ("codice_canale", "Codice canale"),
    "pec notifiche": ("pec_notifiche", "PEC notifiche"),
}
_CONFERMA = re.compile(r"conferma impostazione canale ([a-f0-9]{24})", re.I)
_MODALITA_PROVIDER = {"stripe": {"test", "live"}, "paypal": {"sandbox", "live"}, "satispay": {"sandbox", "production"}}
_AMBITO = "impostazioni_canale"


def modifica_canali_studio_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".?!")
    provider = _CAMBIO_PROVIDER.fullmatch(testo)
    modo_provider = _MODO_PROVIDER.fullmatch(testo)
    sdi = _CAMBIO_SDI.fullmatch(testo)
    modo_sdi = _MODO_SDI.fullmatch(testo)
    campo_sdi = _CAMPO_SDI.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo)
    if not (provider or modo_provider or sdi or modo_sdi or campo_sdi or conferma):
        return None

    import json
    import secrets
    import time

    from web.blueprints.api_v1_react import _tenant_runtime_label
    from web.services.react_impostazioni_bridge import (
        build_react_impostazioni_payload, revisione_canale_studio, update_react_impostazioni_section,
    )

    from .conferme_operazioni import TTL, crea_conferma, percorso_conferma

    def risposta(messaggio: str, scheda: dict | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type=_AMBITO)
        if scheda:
            payload["lex_unified_chat"] = {"engine": "Impostazioni IUSENTRA", "renderer_blocks": [scheda]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("admin.configura"):
        return risposta("Il profilo attivo non consente di modificare i canali dello studio.")
    identita = {"utente": str(utente.id), "studio": _tenant_runtime_label()}

    if conferma:
        percorso = percorso_conferma(_AMBITO, conferma[1].lower())
        try:
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if any(proposta.get(k) != v for k, v in identita.items()) or time.time() - proposta["creato"] > TTL:
                return risposta("La conferma non è più valida. Riapri la proposta.")
            percorso.unlink()
        except FileNotFoundError:
            return risposta("La conferma non è più valida. Riapri la proposta.")
        esito = update_react_impostazioni_section(
            proposta["sezione"], {proposta["campo"]: proposta["valore"]}, revisione_attesa=proposta["revisione"],
        )
        esito_predefinito = "Configurazione aggiornata." if esito.get("ok") else "Impostazione non salvata."
        return risposta(esito.get("message") or esito_predefinito)

    sezione = "pagamenti" if provider or modo_provider else "sdi"
    if provider:
        chiave = provider[2].casefold().removeprefix("il ")
        campo, valore, nome = f"{chiave}_abilitato", provider[1].casefold() == "abilita", _PROVIDER[chiave]
    elif modo_provider:
        chiave, valore = (parte.casefold() for parte in modo_provider.groups())
        if valore not in _MODALITA_PROVIDER[chiave]:
            return risposta(f"Modalità disponibili per {_PROVIDER[chiave]}: {', '.join(sorted(_MODALITA_PROVIDER[chiave]))}.")
        campo, nome = f"{chiave}_modo", _PROVIDER[chiave]
    elif sdi:
        campo = "auto_invio_abilitato" if "automatico" in testo.casefold() else "abilitato"
        valore, nome = sdi[1].casefold() == "abilita", "Invio automatico SdI" if campo == "auto_invio_abilitato" else "Canale SdI"
    elif campo_sdi:
        campo, nome = _CAMPI_SDI[campo_sdi[1].casefold()]
        valore = campo_sdi[2].strip().strip('«»“”"').strip()
        if not valore or len(valore) > 160:
            return risposta(f"Indica un valore valido per {nome}.")
        if campo == "pec_notifiche" and not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", valore):
            return risposta("Indica un indirizzo PEC valido.")
        if campo == "codice_canale" and not re.fullmatch(r"[a-zA-Z0-9_-]+", valore):
            return risposta("Il codice canale può contenere lettere, numeri, trattini e trattini bassi.")
    else:
        campo, valore, nome = "modalita", modo_sdi[1].casefold().replace(" ", "_"), "Canale SdI"

    revisione = revisione_canale_studio(sezione)
    impostazioni = build_react_impostazioni_payload().get(sezione) or {}
    attuale = impostazioni.get(campo)
    if valore == attuale:
        return risposta("L’impostazione richiesta è già registrata.")
    if campo == "auto_invio_abilitato" and valore and not impostazioni.get("canale_configurato"):
        return risposta("Per abilitare l’invio automatico occorre configurare un canale SdI o un intermediario.")

    nonce = secrets.token_hex(12)
    crea_conferma(_AMBITO, nonce, {
        **identita, "creato": time.time(), "sezione": sezione, "campo": campo, "valore": valore, "revisione": revisione,
    })

    def etichetta(v):
        return ("Abilitato" if v else "Disabilitato") if isinstance(v, bool) else str(v or "").replace("_", " ")

    scheda = _scheda(nome, [("Valore attuale", etichetta(attuale)), ("Valore proposto", etichetta(valore))])
    scheda["actions"] = [{
        "label": "Conferma modifica", "kind": "mutation", "requires_confirmation": True,
        "prompt": f"Conferma impostazione canale {nonce}",
    }]
    return risposta("Controlla il valore proposto prima di salvarlo nelle impostazioni dello studio.", scheda)
