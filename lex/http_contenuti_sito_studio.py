"""Consultazione delle raccolte editoriali del Sito Studio attivo."""
from __future__ import annotations

import json
import re
from pathlib import PurePath

from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_SEZIONI = {
    "pagine": ("pagine", "pagina", "list_pages", "get_page", "/sito-studio/builder"),
    "articoli": ("articoli", "articolo", "list_articles", "get_article", "/sito-studio/"),
    "servizi": ("servizi", "servizio", "", "", "/sito-studio/servizi"),
    "professionisti": ("professionisti", "professionista", "", "", "/sito-studio/professionisti"),
    "sedi": ("sedi", "sede", "", "", "/sito-studio/sedi"),
    "regole-agenda": ("orari prenotabili", "orario prenotabile", "", "", "/sito-studio/regole-agenda"),
    "asset": ("immagini", "immagine", "list_assets", "get_asset", "/sito-studio/builder"),
    "impostazioni": ("impostazioni", "impostazioni", "", "", "/sito-studio/impostazioni"),
}
_ALIAS = {nome: chiave for chiave, voce in _SEZIONI.items() for nome in voce[:2]}
_RICHIESTA = re.compile(
    r"(?:mostra(?:mi)?|leggi|elenca|consulta) (?:(?:il|la|le|i|gli|l['’])\s*)?"
    r"(?:(?P<sezione>" + "|".join(map(re.escape, _ALIAS)) + r"|contenuti) (?:del|nel) )?"
    r"sito (?:dello studio|studio)"
    r"(?: (?:id (?P<id>[1-9][0-9]{0,17})|pagina (?P<pagina>[1-9][0-9]{0,8})))?[.!?]?",
    re.I,
)
_DIMENSIONE_PAGINA = 12

_CAMPI_EDITORIALI = (
    ("slug", "Indirizzo"), ("excerpt", "Estratto"), ("author_name", "Autore"),
    ("category", "Categoria"), ("tags_csv", "Tag"), ("published_at", "Pubblicato il"),
    ("cover_url", "Copertina"), ("seo_title", "Titolo SEO"), ("seo_description", "Descrizione SEO"),
    ("show_in_menu", "Nel menu"), ("is_home", "Pagina iniziale"), ("sort_order", "Ordine"),
)
_CAMPI_IMMAGINE = (
    ("original_filename", "Nome originale"), ("url", "Indirizzo"), ("alt_text", "Testo alternativo"),
    ("caption", "Didascalia"), ("category", "Categoria"), ("mime_type", "Formato"),
    ("size_bytes", "Dimensione in byte"), ("width", "Larghezza"), ("height", "Altezza"), ("created_at", "Caricata il"),
)


def _campi_nativi(dati):
    valori = dati["values"]
    for campo in dati["fields"]:
        valore = valori.get(campo["name"])
        if campo["kind"] == "checkbox":
            valore = "Sì" if valore else "No"
        elif valore and campo.get("options"):
            valore = next((voce["label"] for voce in campo["options"] if voce["value"] == valore), valore)
        yield campo["label"], valore


def contenuti_sito_studio_http_payload(question: str) -> dict | None:
    richiesta = _RICHIESTA.fullmatch(question.strip())
    if not richiesta:
        return None

    from flask import current_app, url_for
    from werkzeug.exceptions import Forbidden
    from web.services.react_sito_studio_bridge import _article_status_label, _body_plain_text
    from web.services.react_sito_studio_contenuti_bridge import elenco, impostazioni
    from web.services.studio_site_runtime import find_site_for_current_tenant, studio_site_repository

    def risposta(testo, schede=(), azioni=()):
        payload = direct_answer_payload(question, testo, query_type="contenuti_sito_studio")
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
        chiave = _ALIAS.get((richiesta["sezione"] or "").casefold())
        if not chiave:
            return risposta("Scegli una sezione del Sito Studio.", azioni=[
                {"label": plurale.capitalize(), "prompt": f"Mostra {plurale} del sito dello studio"}
                for plurale, _, _, _, _ in _SEZIONI.values()
            ])

        plurale, singolare, metodo_elenco, metodo_dettaglio, url = _SEZIONI[chiave]
        azioni = [{"label": f"Apri {plurale}", "href": url}]
        if chiave == "impostazioni":
            return risposta("Impostazioni del sito dello studio attivo.", [
                _scheda("Impostazioni", list(_campi_nativi(impostazioni(sito)))),
            ], azioni)

        repo = studio_site_repository()
        site_id = int(sito["id"])
        identificativo = richiesta["id"]
        if not metodo_elenco:
            dati, _ = elenco(repo, site_id, chiave)
            righe = dati["items"]
        elif identificativo:
            riga = getattr(repo, metodo_dettaglio)(site_id, int(identificativo))
            righe = [riga] if riga else []
        else:
            kwargs = {"limit": None} if chiave == "asset" else {}
            righe = getattr(repo, metodo_elenco)(site_id, **kwargs)

        def titolo(riga):
            return riga.get("title") or riga.get("original_filename") or f"ID {riga['id']}"

        def stato(riga):
            if "visible" in riga:
                return "Sì" if riga["visible"] else "No"
            if "status" in riga:
                return _article_status_label(riga["status"] or "draft")
            return ""

        if identificativo:
            riga = next((voce for voce in righe if int(voce["id"]) == int(identificativo)), None)
            if riga is None:
                return risposta(f"ID {identificativo} assente nella sezione {plurale} del sito attivo.", azioni=azioni)
            campi = [("ID", riga["id"])]
            if not metodo_elenco:
                campi.extend(_campi_nativi({"fields": dati["fields"], "values": riga["values"]}))
                azioni.append({"label": "Apri scheda nel gestionale", "href": riga["editHref"]})
            elif chiave == "asset":
                campi.extend((label, riga.get(campo)) for campo, label in _CAMPI_IMMAGINE)
                file_url = url_for("studio_site_builder.get_asset_file", asset_id=int(riga["id"]))
                estensione = PurePath(riga.get("filename") or "").suffix.casefold()
                if estensione in {".png", ".jpg", ".jpeg", ".webp", ".ico"}:
                    azioni.append({"label": "Apri immagine", "href": file_url})
                azioni.append({"label": "Scarica immagine", "href": f"{file_url}?download=1"})
                azioni.append({
                    "label": "Prepara rimozione",
                    "prompt": f"Elimina l’immagine del sito dello studio id {riga['id']}",
                })
            else:
                campi.append(("Stato", stato(riga)))
                for campo, label in _CAMPI_EDITORIALI:
                    if campo in riga:
                        valore = riga[campo]
                        if campo in {"show_in_menu", "is_home"}:
                            valore = "Sì" if valore else "No"
                        campi.append((label, valore))
                corpo = riga.get("body_json") or []
                if corpo:
                    campi.append(("Testo", _body_plain_text(corpo)))
                    campi.append(("Blocchi salvati", json.dumps(corpo, ensure_ascii=False)))
            return risposta(f"Scheda {singolare} del sito dello studio attivo.", [_scheda(titolo(riga), campi)], azioni)

        if not righe:
            return risposta(f"La sezione {plurale} è vuota.", azioni=azioni)
        pagina = int(richiesta["pagina"] or 1)
        pagine = (len(righe) + _DIMENSIONE_PAGINA - 1) // _DIMENSIONE_PAGINA
        if pagina > pagine:
            return risposta(f"La sezione {plurale} ha {pagine} pagine.", azioni=azioni)
        base = f"Mostra {plurale} del sito dello studio"
        azioni.extend({"label": label, "prompt": f"{base} pagina {numero}"}
                      for label, numero in (("Pagina precedente", pagina - 1), ("Pagina successiva", pagina + 1))
                      if 1 <= numero <= pagine)
        inizio = (pagina - 1) * _DIMENSIONE_PAGINA
        schede = []
        for riga in righe[inizio:inizio + _DIMENSIONE_PAGINA]:
            scheda = _scheda(titolo(riga), [("ID", riga["id"]), ("Visibilità" if "visible" in riga else "Stato", stato(riga))])
            scheda["actions"] = [{"label": "Mostra dettaglio", "prompt": f"Mostra {singolare} del sito dello studio id {riga['id']}"}]
            schede.append(scheda)
        return risposta(f"{plurale.capitalize()} del sito dello studio. Pagina {pagina} di {pagine}.", schede, azioni)

    except Forbidden:
        return risposta("Il profilo attivo non consente di consultare i contenuti del Sito Studio.")
    except Exception:
        current_app.logger.exception("Lettura Lex dei contenuti Sito Studio non riuscita")
        return risposta("I contenuti del Sito Studio sono temporaneamente indisponibili.")
