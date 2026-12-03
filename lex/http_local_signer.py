"""Guida del gestionale, installer e rilevazioni registrate del Local Signer."""
from __future__ import annotations

import re

from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_GUIDA = re.compile(
    r"\s*(?:mostra(?:mi)?|consulta|leggi|apri)\s+(?:(?:la|il)\s+)?"
    r"(?:guida (?:alla )?firma digitale|guida (?:del )?local signer|local signer)\s*[?!]?\s*$", re.I,
)
_CRITICI = re.compile(
    r"\s*(?:mostra(?:mi)?|consulta|elenca) (?:i )?controlli critici (?:della |per la )?firma digitale\s*[?!]?\s*$",
    re.I,
)
_CONTROLLO = re.compile(r"\s*(?:verifica|controlla|prova)\s+(?:il )?local signer\s*[?!]?\s*$", re.I)
_DOWNLOAD = re.compile(
    r"\s*(?:scarica|mostra(?:mi)?|trova)\s+(?:(?:il|l['’])\s*)?"
    r"(?:(?:pacchetto|installer)\s+)?local signer"
    r"(?:\s+(?:per\s+)?(?P<os>windows|macos|linux))?\s*[?!]?\s*$", re.I,
)
_DIAGNOSI = re.compile(
    r"\s*(?:mostra(?:mi)?|consulta|leggi)\s+(?:(?:la|le|l['’]ultima)\s*)?"
    r"(?:diagnosi|diagnostica)\s+(?:del\s+)?local signer(?:\s+ultime\s+(?P<n>[1-9]\d?))?\s*[?!]?\s*$", re.I,
)


def local_signer_http_payload(question: str) -> dict | None:
    guida = _GUIDA.fullmatch(question)
    critici = _CRITICI.fullmatch(question)
    controllo = _CONTROLLO.fullmatch(question)
    scarica = _DOWNLOAD.fullmatch(question)
    diagnosi = _DIAGNOSI.fullmatch(question)
    if not (guida or critici or controllo or scarica or diagnosi):
        return None

    from flask import current_app, g
    from pct.formatting import format_datetime_it
    from web.blueprints.api_v1_react import _read_local_signer_diagnostics
    from web.services.react_telematico_bridge import _local_signer_release_payload, _surface_checklist

    def risposta(messaggio: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="local_signer")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Firma digitale IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not any(utente.ha_permesso(p) for p in ("telematico.leggi", "fascicoli.leggi", "utenti.leggi")):
        return risposta("Il profilo attivo non consente questa consultazione.")

    if diagnosi:
        if not utente.ha_permesso("utenti.leggi"):
            return risposta("Il profilo attivo non consente di consultare le diagnosi dello studio.")
        limite = min(int(diagnosi["n"] or 1), 8)
        try:
            righe = _read_local_signer_diagnostics(limite)
        except Exception:
            current_app.logger.exception("Lettura della diagnostica Local Signer da Lex non riuscita")
            return risposta("Le diagnosi dello studio non sono disponibili. Riprova.")
        blocchi = []
        for riga in reversed(righe):
            dati = riga.get("local_signer")
            dati = dati if isinstance(dati, dict) else {}
            stato = dati.get("ok")
            contesto = riga.get("context")
            contesto = contesto if isinstance(contesto, dict) else {}
            blocchi.append(_scheda("Diagnosi registrata", [
                ("Data", format_datetime_it(riga.get("created_at"))), ("Fonte", riga.get("source")),
                ("Evento", contesto.get("event")), ("Versione rilevata", dati.get("versione") or dati.get("version")),
                ("Esito", "Positivo" if stato is True else "Negativo" if stato is False else "Non registrato"),
            ]))
        if not blocchi:
            return risposta("Il gestionale non riporta diagnosi Local Signer per lo studio.")
        return risposta(f"Diagnosi Local Signer registrate nello studio. Risultati {len(blocchi)}.", blocchi)

    release = _local_signer_release_payload()
    scheda = _scheda("Local Signer", [
        ("Ultima versione disponibile", release["latestVersion"] or "Non indicata nel catalogo"),
    ])
    if controllo:
        scheda["actions"] = [{"label": "Apri il controllo sul PC", "href": "/portali/pst/acquisizione?passo=accesso"}]
        return risposta("Apri l’acquisizione e usa «Verifica Local Signer» per controllare il servizio dal browser del PC in uso.", [scheda])
    sistemi = {"windows": ("Windows", "windowsUrl"), "macos": ("macOS", "macosUrl"), "linux": ("Linux", "linuxUrl")}
    scelto = (scarica["os"] or "").casefold() if scarica else ""
    scheda["actions"] = [{"label": f"Scarica installer {nome}", "href": release[chiave]}
                         for sistema, (nome, chiave) in sistemi.items() if not scelto or scelto == sistema]
    if scarica:
        return risposta("Pacchetti pubblicati dal gestionale.", [scheda])
    scheda["actions"].append({"label": "Apri la guida alla firma digitale", "href": "/guida/firma-digitale"})
    blocchi = [scheda]
    for gruppo in _surface_checklist("firma"):
        controlli = [
            (f"{voce['label']} (critico)" if voce["critical"] else voce["label"], voce["description"])
            for voce in gruppo["items"] if not critici or voce["critical"]
        ]
        if controlli:
            blocchi.append(_scheda(gruppo["title"], controlli))
    titolo = "Controlli critici della firma digitale." if critici else "Guida alla firma digitale di IUSENTRA."
    return risposta(titolo, blocchi)
