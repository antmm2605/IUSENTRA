"""Risultati dei controlli nativi del builder del Sito Studio."""
from __future__ import annotations

import re

from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_SEZIONI = {
    "seo": ("seo", "SEO"),
    "accessibilità": ("accessibility", "Accessibilità"),
    "privacy": ("privacy", "Privacy"),
    "deontologia": ("deontology", "Deontologia"),
}
_RICHIESTA = re.compile(
    r"(?:(?:mostra(?:mi)?|leggi|esegui) (?:i )?controlli(?: (?P<sezione>seo|accessibilit[àa]|privacy|deontologia))?"
    r" (?:del|sul) |controlla (?:il )?)sito (?:dello studio|studio)"
    r"(?: pagina (?P<pagina>[1-9][0-9]{0,8}))?[.!?]?",
    re.I,
)
_LIVELLI = {"error": "Errore", "warning": "Avviso", "info": "Informazione"}
_DIMENSIONE = 20


def controlli_sito_studio_http_payload(question: str) -> dict | None:
    richiesta = _RICHIESTA.fullmatch(question.strip())
    if not richiesta:
        return None

    from flask import current_app
    from werkzeug.exceptions import Forbidden
    from web.services.studio_site_builder_runtime import validate_site_builder
    from web.services.studio_site_runtime import find_site_for_current_tenant

    def risposta(testo, schede=(), azioni=()):
        payload = direct_answer_payload(question, testo, query_type="controlli_sito_studio")
        blocchi = list(schede)
        if azioni:
            blocchi.append({"type": "actions", "items": list(azioni)})
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Sito Studio IUSENTRA", "renderer_blocks": blocchi}
        return payload

    try:
        sito = find_site_for_current_tenant()
        if not sito:
            return risposta("Lo studio attivo non ha ancora un sito configurato.")
        risultati = validate_site_builder(site=sito)
    except Forbidden:
        return risposta("Il profilo attivo non consente di consultare i controlli del Sito Studio.")
    except Exception:
        current_app.logger.exception("Controlli Lex del Sito Studio non riusciti")
        return risposta("I controlli del Sito Studio sono temporaneamente indisponibili.")

    sezione = (richiesta["sezione"] or "").casefold().replace("accessibilita", "accessibilità")
    selezionate = [_SEZIONI[sezione]] if sezione else list(_SEZIONI.values())
    azioni = [{"label": "Apri il builder", "href": "/sito-studio/builder"}]
    azioni.extend(
        {"label": titolo, "prompt": f"Mostra i controlli {nome} del sito dello studio"}
        for nome, (_, titolo) in _SEZIONI.items() if nome != sezione
    )
    righe = [(titolo, riga) for codice, titolo in selezionate for riga in risultati.get(codice, [])]
    scheda = _scheda("Controlli del Sito Studio", [
        ("Eseguiti il", risultati.get("generated_at")),
        *((titolo, len(risultati.get(codice, []))) for codice, titolo in selezionate),
        ("Errori", sum(riga.get("severity") == "error" for _, riga in righe)),
    ])
    if not righe:
        return risposta("I controlli selezionati del builder non hanno rilevato segnalazioni.", [scheda], azioni)

    pagina = int(richiesta["pagina"] or 1)
    pagine = (len(righe) + _DIMENSIONE - 1) // _DIMENSIONE
    if pagina > pagine:
        return risposta(f"Le segnalazioni sono disponibili in {pagine} pagine.", [scheda], azioni)
    base = "Mostra i controlli" + (f" {sezione}" if sezione else "") + " del sito dello studio"
    azioni.extend({"label": label, "prompt": f"{base} pagina {numero}"}
                  for label, numero in (("Pagina precedente", pagina - 1), ("Pagina successiva", pagina + 1))
                  if 1 <= numero <= pagine)
    inizio = (pagina - 1) * _DIMENSIONE
    schede = [scheda, *(
        _scheda(titolo, [
            ("Livello", _LIVELLI.get(riga.get("severity"), "Informazione")),
            ("Segnalazione", riga.get("message")),
            ("Espressione rilevata", riga.get("phrase")), ("Suggerimento", riga.get("suggestion")),
        ]) for titolo, riga in righe[inizio:inizio + _DIMENSIONE]
    )]
    return risposta(f"Segnalazioni dei controlli del builder. Pagina {pagina} di {pagine}.", schede, azioni)
