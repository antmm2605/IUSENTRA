"""Lettura e applicazione dei modelli grafici nativi del Sito Studio."""
from __future__ import annotations

import json
import re
import secrets
import time

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda
from .http_modifica_contenuti_sito import _AMBITO as AMBITO_CONTENUTI, _revisione

_AMBITO = "tema_sito_studio"
_SITO = r" del sito (?:dello studio|studio)"
_LEGGI = re.compile(
    r"(?:mostra(?:mi)?|leggi|elenca|consulta) (?:il |i )?(tema|modelli grafici)" + _SITO + r"[.!?]?", re.I,
)
_APPLICA = re.compile(
    r"applica (?:il )?(?:tema|modello grafico)" + _SITO + r" (?:codice )?([a-z0-9_-]{1,60})[.!?]?", re.I,
)
_GENERA = re.compile(
    r"(?:genera|predisponi) (?:automaticamente )?(?:il )?sito (?:dello studio|studio)"
    r"(?: con (?:il )?modello ([a-z0-9_-]{1,60}))?"
    r"(?: (?:in|con) stile (sobrio|istituzionale|moderno|empatico|corporate))?[.!?]?", re.I,
)
_MODIFICA = re.compile(
    r"modifica (?:il )?design" + _SITO + r"(?:\s+(\{[\s\S]*\}))?[.!?]?", re.I,
)
_COLORI = ("primary", "secondary", "accent", "bg", "surface", "text", "muted", "border")
_TIPOGRAFIA = ("font_preset", "font_size_base", "heading_size", "section_title_size", "line_height")
_LAYOUT = {"container_width": "container", "density": "density", "section_spacing": "section_spacing",
           "card_padding": "card_padding", "button_radius": "button_radius"}
_EFFETTI = {"animation": "animation", "animation_speed": "speed", "card_shadow": "card_shadow",
            "fixed_header": "fixed_header", "button_hover": "button_hover", "section_divider": "section_divider",
            "image_treatment": "image_treatment", "focus_ring": "focus_ring"}
_CAMPI_DESIGN = {*_COLORI, *_TIPOGRAFIA, *_LAYOUT, *_EFFETTI, "custom_css"}
_PRIVACY = (
    "cookie_banner_enabled", "analytics_enabled", "analytics_provider", "analytics_id", "privacy_url",
    "cookie_policy_url", "accessibility_statement_url", "legal_disclaimer",
)


def _valori_design(sito, design):
    token = design["tokens"]
    valori = {campo: token.get(campo) for campo in _COLORI}
    valori.update((campo, design["typography"].get(campo) or token.get(campo)) for campo in _TIPOGRAFIA)
    valori["font_preset"] = valori["font_preset"] or design["template"].get("font_preset")
    valori.update((campo, design["layout"].get(chiave)) for campo, chiave in _LAYOUT.items())
    valori.update((campo, design["effects"].get(chiave)) for campo, chiave in _EFFETTI.items())
    valori["container_width"] = valori["container_width"] or token.get("container_width")
    valori.update((campo, sito.get(campo)) for campo in _PRIVACY)
    valori.update(theme_template=design["template_code"], theme_variant=sito.get("theme_variant"),
                  custom_css=sito.get("custom_css"))
    return valori


_CONFERMA = re.compile(r"conferma tema sito ([a-f0-9]{24})[.!?]?", re.I)


def tema_sito_studio_http_payload(question: str) -> dict | None:
    lettura = _LEGGI.fullmatch(question.strip())
    proposta = _APPLICA.fullmatch(question.strip())
    modifica = _MODIFICA.fullmatch(question.strip())
    genera = _GENERA.fullmatch(question.strip())
    conferma = _CONFERMA.fullmatch(question.strip())
    if not (lettura or proposta or modifica or genera or conferma):
        return None

    from flask import current_app, g
    from werkzeug.exceptions import Forbidden
    from pct.studio_site_theme import list_theme_templates, theme_snapshot
    from pct.sync import FileLock
    from web.services.studio_site_builder_runtime import (
        apply_theme_template, generate_automatic_site, save_design_settings,
    )
    from web.services.studio_site_runtime import find_site_for_current_tenant, studio_site_repository

    def risposta(testo, schede=(), azioni=()):
        payload = direct_answer_payload(question, testo, query_type=_AMBITO)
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
        site_id = int(sito["id"])
        modelli = {tema["code"]: tema for tema in list_theme_templates()}
        repo = studio_site_repository()
        link = {"label": "Apri il builder", "href": "/sito-studio/builder"}
        if lettura:
            design = theme_snapshot(sito)
            if lettura[1].casefold() == "tema":
                campi = [("Modello", design["template"].get("name")), ("Codice", design["template_code"]),
                         ("Variante", sito.get("theme_variant")), ("CSS personalizzato", design.get("custom_css"))]
                campi.extend(
                    (label, json.dumps(design[campo], ensure_ascii=False))
                    for campo, label in (("tokens", "Valori grafici"), ("typography", "Tipografia"),
                                         ("layout", "Layout"), ("effects", "Effetti"))
                )
                return risposta("Tema del sito dello studio attivo.", [_scheda("Tema attivo", campi)], [
                    link, {"label": "Mostra modelli", "prompt": "Mostra i modelli grafici del sito dello studio"},
                ])
            schede = []
            for codice, tema in modelli.items():
                scheda = _scheda(tema["name"], [("Codice", codice), ("Descrizione", tema.get("description")),
                                                ("Attivo", "Sì" if codice == design["template_code"] else "No")])
                scheda["actions"] = [{
                    "label": "Prepara applicazione",
                    "prompt": f"Applica il tema del sito dello studio codice {codice}",
                }]
                schede.append(scheda)
            return risposta("Modelli grafici disponibili nel builder.", schede, [link])

        contesto = [str(g.utente_corrente.id), site_id]
        if conferma:
            percorso = percorso_conferma(_AMBITO, conferma[1].casefold())
            with FileLock(str(percorso_conferma(AMBITO_CONTENUTI, f"studio-{site_id}"))):
                try:
                    dati = json.loads(percorso.read_text(encoding="utf-8"))
                except FileNotFoundError:
                    return risposta("La conferma non è più disponibile.")
                if dati["contesto"] != contesto or time.time() - dati["creato"] > TTL:
                    return risposta("La conferma non è valida per la sessione attiva.")
                corrente = repo.get_site_by_id(site_id)
                if _revisione(corrente) != dati["revisione"]:
                    return risposta("Lo stato del sito è cambiato. Riapri la proposta.")
                if "generazione" in dati:
                    if _revisione(repo.snapshot_site_design(site_id)) != dati["pagine"]:
                        return risposta("Le pagine o il design sono cambiati. Riapri la proposta.")
                    parametri = dati["generazione"]
                    if parametri["template"] not in modelli:
                        return risposta("Il catalogo dei modelli è cambiato. Riapri la proposta.")
                    percorso.unlink(missing_ok=True)
                    generate_automatic_site(parametri)
                    return risposta("Generazione del sito completata. Le nuove pagine sono in bozza.", azioni=[link])
                if "design" in dati:
                    save_design_settings({**_valori_design(corrente, theme_snapshot(corrente)), **dati["design"]})
                    percorso.unlink(missing_ok=True)
                    return risposta("Parametri grafici salvati.", azioni=[link])
                if dati["codice"] not in modelli:
                    return risposta("Il catalogo dei modelli è cambiato. Riapri la proposta.")
                aggiornato = apply_theme_template(dati["codice"])
                if aggiornato.get("theme_template") != dati["codice"]:
                    return risposta("Il gestionale non ha confermato il nuovo modello.")
                percorso.unlink(missing_ok=True)
                return risposta(f"Modello «{modelli[dati['codice']]['name']}» applicato.", azioni=[link])

        if genera:
            codice = (genera[1] or theme_snapshot(sito)["template_code"]).casefold()
            if codice not in modelli:
                return risposta("Il codice non corrisponde a un modello grafico del builder.")
            stile = (genera[2] or "sobrio").casefold()
            snapshot = repo.snapshot_site_design(site_id)
            pagine = snapshot["pages"]
            home = next((pagina for pagina in pagine if pagina.get("is_home")), None) or next(
                (pagina for pagina in pagine if pagina.get("slug") == "home"), None,
            )
            nonce = secrets.token_hex(12)
            crea_conferma(_AMBITO, nonce, {
                "contesto": contesto, "creato": time.time(), "revisione": _revisione(sito),
                "pagine": _revisione(snapshot), "generazione": {
                    "template": codice, "style": stile, "site_type": "studio legale",
                },
            })
            effetto_home = (
                f"Sostituisce i blocchi di «{home['title']}» ({home.get('status')})."
                if home else "Crea la pagina iniziale in bozza."
            )
            messaggio = (
                "La pagina iniziale è pubblicata. Conferma per aggiornare i blocchi della pagina pubblicata."
                if home and home.get("status") == "published" and sito.get("is_published") else
                "Verifica il modello e le pagine coinvolte prima di confermare la generazione."
            )
            return risposta(messaggio, [_scheda("Generazione guidata del Sito Studio", [
                ("Modello", modelli[codice]["name"]), ("Stile", stile), ("Pagina iniziale", effetto_home),
                ("Altre pagine", "Crea in bozza le sezioni mancanti di presentazione, attività, FAQ e contatti."),
                ("Revisione", "Il builder conserva una copia prima di generare."),
            ])], [{"label": "Conferma generazione sito", "prompt": f"Conferma tema sito {nonce}"}])

        if modifica:
            if not modifica[1]:
                return risposta("Indica i parametri grafici in un oggetto JSON.", [
                    _scheda("Campi del design", [("Campi accettati", ", ".join(sorted(_CAMPI_DESIGN)))]),
                ])
            try:
                valori = json.loads(modifica[1])
            except ValueError:
                return risposta("I parametri non formano un oggetto JSON valido.")
            if not isinstance(valori, dict) or not valori or set(valori) - _CAMPI_DESIGN:
                return risposta("Indica almeno un parametro grafico previsto dal builder.")
            for campo, valore in valori.items():
                if not isinstance(valore, str) or (campo != "custom_css" and not valore.strip()):
                    return risposta("Usa valori di testo per i parametri grafici. Solo il CSS può essere vuoto.")
                if campo in _COLORI and not re.fullmatch(r"#[a-fA-F0-9]{6}", valore):
                    return risposta(f"Indica il colore {campo} nel formato #rrggbb.")
            nonce = secrets.token_hex(12)
            crea_conferma(_AMBITO, nonce, {
                "contesto": contesto, "creato": time.time(), "design": valori, "revisione": _revisione(sito),
            })
            return risposta("Verifica i parametri e conferma il salvataggio del design.", [
                _scheda("Modifiche del design", [(campo, valore or "Campo da svuotare") for campo, valore in valori.items()]),
            ], [{"label": "Conferma design", "prompt": f"Conferma tema sito {nonce}"}])

        codice = proposta[1].casefold()
        if codice not in modelli:
            return risposta("Il codice non corrisponde a un modello grafico del builder.", azioni=[
                {"label": "Mostra modelli", "prompt": "Mostra i modelli grafici del sito dello studio"},
            ])
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {
            "contesto": contesto, "creato": time.time(), "codice": codice, "revisione": _revisione(sito),
        })
        return risposta("Conferma per applicare il nuovo modello. Il builder salverà prima una revisione del design.", [
            _scheda("Modello grafico", [
                ("Attuale", theme_snapshot(sito)["template"].get("name")), ("Nuovo", modelli[codice]["name"]),
                ("Codice", codice),
            ]),
        ], [{"label": "Conferma applicazione tema", "prompt": f"Conferma tema sito {nonce}"}])
    except Forbidden:
        return risposta("Il profilo attivo non consente di accedere al tema del Sito Studio.")
    except Exception:
        current_app.logger.exception("Operazione Lex sul tema Sito Studio non riuscita")
        return risposta("Operazione interrotta. Consulta il tema prima di riprovare.")
