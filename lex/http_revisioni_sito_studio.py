"""Consultazione delle versioni salvate dal builder del Sito Studio."""
from __future__ import annotations

import json
import re

from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_RICHIESTA = re.compile(
    r"(?:mostra(?:mi)?|leggi|elenca|consulta) (?:la |le )?revision[ei] del sito (?:dello studio|studio)"
    r"(?: (?:pagina (?P<pagina>[1-9][0-9]{0,8})|id (?P<id>[1-9][0-9]{0,17})"
    r"(?: pagina id (?P<id_pagina>[1-9][0-9]{0,17}))?))?[.!?]?",
    re.I,
)
_DIMENSIONE = 12


def revisioni_sito_studio_http_payload(question: str) -> dict | None:
    richiesta = _RICHIESTA.fullmatch(question.strip())
    if not richiesta:
        return None

    from flask import current_app
    from werkzeug.exceptions import Forbidden
    from web.services.studio_site_runtime import find_site_for_current_tenant, studio_site_repository

    def risposta(testo, schede=(), azioni=()):
        payload = direct_answer_payload(question, testo, query_type="revisioni_sito_studio")
        blocchi = list(schede)
        if azioni:
            blocchi.append({"type": "actions", "items": list(azioni)})
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Sito Studio IUSENTRA", "renderer_blocks": blocchi}
        return payload

    def scheda_revisione(revisione):
        return _scheda(revisione.get("label") or "Revisione", [
            ("ID", revisione["id"]), ("Salvata il", revisione.get("created_at")),
            ("Salvata da", revisione.get("created_by")),
        ])

    try:
        sito = find_site_for_current_tenant()
        if not sito:
            return risposta("Lo studio attivo non ha ancora un sito configurato.")
        site_id = int(sito["id"])
        repo = studio_site_repository()
        azioni = [{"label": "Apri il builder", "href": "/sito-studio/builder"}]
        identificativo = richiesta["id"]
        if not identificativo:
            pagina = int(richiesta["pagina"] or 1)
            righe = repo.list_design_revision_headers(
                site_id, limit=_DIMENSIONE + 1, offset=(pagina - 1) * _DIMENSIONE,
            )
            if pagina > 1:
                azioni.append({"label": "Pagina precedente", "prompt": f"Mostra le revisioni del sito dello studio pagina {pagina - 1}"})
            if len(righe) > _DIMENSIONE:
                azioni.append({"label": "Pagina successiva", "prompt": f"Mostra le revisioni del sito dello studio pagina {pagina + 1}"})
            schede = []
            for riga in righe[:_DIMENSIONE]:
                scheda = scheda_revisione(riga)
                scheda["actions"] = [
                    {"label": "Mostra revisione", "prompt": f"Mostra la revisione del sito dello studio id {riga['id']}"},
                ]
                schede.append(scheda)
            testo = f"Revisioni del Sito Studio. Pagina {pagina}." if schede else "Nessuna revisione in questa pagina."
            return risposta(testo, schede, azioni)

        revisione = repo.get_design_revision(site_id, int(identificativo))
        if not revisione:
            return risposta("La revisione non è disponibile nel sito dello studio attivo.")
        snapshot = revisione.get("snapshot_json") or {}
        pagine = [pagina for pagina in snapshot.get("pages", []) if isinstance(pagina, dict) and pagina.get("id")]
        schede = [scheda_revisione(revisione)]
        id_pagina = richiesta["id_pagina"]
        if id_pagina:
            pagina = next((voce for voce in pagine if str(voce["id"]) == str(int(id_pagina))), None)
            if pagina is None:
                return risposta("La pagina non è presente nella revisione selezionata.")
            schede.append(_scheda(pagina.get("title") or "Pagina", [
                ("ID pagina", pagina["id"]), ("Stato salvato", pagina.get("status")),
                ("Estratto", pagina.get("excerpt")), ("Titolo SEO", pagina.get("seo_title")),
                ("Descrizione SEO", pagina.get("seo_description")),
                ("Blocchi salvati", json.dumps(pagina.get("body_json") or [], ensure_ascii=False)),
            ]))
        else:
            azioni.append({
                "label": "Prepara ripristino",
                "prompt": f"Ripristina la revisione del sito dello studio id {revisione['id']}",
            })
            design = snapshot.get("site") or {}
            schede.append(_scheda("Design salvato", [
                ("Tema", design.get("theme_template")), ("Variante", design.get("theme_variant")),
                ("Pagine conservate", len(pagine)),
                ("Impostazioni del design", json.dumps(design, ensure_ascii=False, default=str)),
            ]))
            for pagina in pagine:
                scheda = _scheda(pagina.get("title") or "Pagina", [("ID pagina", pagina["id"]), ("Stato salvato", pagina.get("status"))])
                scheda["actions"] = [{
                    "label": "Mostra pagina della revisione",
                    "prompt": f"Mostra la revisione del sito dello studio id {revisione['id']} pagina id {pagina['id']}",
                }]
                schede.append(scheda)
        return risposta("Contenuto della revisione salvata.", schede, azioni)
    except Forbidden:
        return risposta("Il profilo attivo non consente di consultare le revisioni del Sito Studio.")
    except Exception:
        current_app.logger.exception("Lettura Lex delle revisioni Sito Studio non riuscita")
        return risposta("Le revisioni del Sito Studio sono temporaneamente indisponibili.")
