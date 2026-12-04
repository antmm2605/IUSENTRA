"""Aggiornamenti confermati delle raccolte editoriali del Sito Studio."""
from __future__ import annotations

import json
import re
import secrets
import time
from hashlib import file_digest, sha256

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_AMBITO = "aggiornamento_contenuti_sito"
_NOMI = {
    "servizio": "servizi", "professionista": "professionisti", "sede": "sedi",
    "orario prenotabile": "regole-agenda", "impostazioni": "impostazioni",
    "bozza articolo": "bozza_articolo", "articolo": "articolo", "pagina": "pagina", "immagine": "immagine",
}
_RICHIESTA = re.compile(
    r"(crea|modifica|elimina|duplica|salva|pubblica) (?:(?:un|una|il|la|le) |l[’'])?("
    + "|".join(_NOMI)
    + r") del sito (?:dello studio|studio)(?: id ([1-9][0-9]{0,17}))?"
    r"(?:\s+(\{[\s\S]*\}))?[.!?]?",
    re.I,
)
_COLLEGA_IMMAGINE = re.compile(
    r"collega (?:l[’'])?immagine(?: del sito (?:dello studio|studio))? id ([1-9][0-9]{0,17})"
    r" al blocco ([1-9][0-9]{0,7}) della pagina(?: del sito (?:dello studio|studio))? id ([1-9][0-9]{0,17})[.!?]?",
    re.I,
)
_CONFERMA = re.compile(r"conferma aggiornamento sito ([a-f0-9]{24})[.!?]?", re.I)

_CAMPI_ARTICOLO = {
    "title": "Titolo", "slug": "Indirizzo", "excerpt": "Estratto", "cover_url": "Copertina",
    "category": "Categoria", "tags_csv": "Tag", "author_name": "Autore",
    "body_json": "Blocchi del testo", "status": "Stato", "published_at": "Data di pubblicazione",
    "seo_title": "Titolo SEO", "seo_description": "Descrizione SEO",
}

_CAMPI_PAGINA = {
    "title": "Titolo", "slug": "Indirizzo", "excerpt": "Estratto", "showInMenu": "Nel menu",
    "sortOrder": "Ordine", "home": "Pagina iniziale", "seoTitle": "Titolo SEO",
    "seoDescription": "Descrizione SEO",
}


def _revisione(record) -> str:
    return sha256(json.dumps(record, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def modifica_contenuti_sito_http_payload(question: str) -> dict | None:
    proposta = _RICHIESTA.fullmatch(question.strip())
    collega = _COLLEGA_IMMAGINE.fullmatch(question.strip())
    conferma = _CONFERMA.fullmatch(question.strip())
    if not (proposta or collega or conferma):
        return None

    from flask import current_app, g, url_for
    from werkzeug.exceptions import Forbidden
    from pct.studio_site_blocks import normalize_blocks
    from pct.sync import FileLock
    from web.services.studio_site_assets import builder_asset_file, delete_builder_asset
    from web.services.react_sito_studio_bridge import _article_form_payload
    from web.services.react_sito_studio_builder_bridge import (
        create_react_builder_page, delete_react_builder_page, duplicate_react_builder_page,
        publish_react_builder_blocks, save_react_builder_blocks, update_react_builder_page,
    )
    from web.services.react_sito_studio_contenuti_bridge import (
        IMPOSTAZIONI, _valida, _valori, crea_bozza_articolo, elimina, impostazioni, raccolta, salva, salva_impostazioni,
    )
    from web.services.studio_site_runtime import (
        audit_studio_site_action, find_site_for_current_tenant, studio_site_repository,
    )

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
        if sito is None:
            return risposta("Lo studio attivo non ha ancora un sito configurato.")
        site_id = int(sito["id"])
        contesto = [str(g.utente_corrente.id), site_id]
        repo = studio_site_repository()

        def corrente(chiave, voce_id):
            if chiave == "impostazioni":
                return repo.get_site_by_id(site_id)
            if chiave == "articolo":
                return repo.get_article(site_id, int(voce_id))
            if chiave == "immagine":
                return repo.get_asset(site_id, int(voce_id))
            if chiave == "pagina" and voce_id:
                return repo.get_page(site_id, int(voce_id))
            return getattr(repo, raccolta(chiave).get_method)(site_id, int(voce_id)) if voce_id else None

        if conferma:
            percorso = percorso_conferma(_AMBITO, conferma[1].casefold())
            with FileLock(str(percorso.with_name(f"studio-{site_id}"))):
                try:
                    dati = json.loads(percorso.read_text(encoding="utf-8"))
                except FileNotFoundError:
                    return risposta("La conferma non è più disponibile.")
                if dati["contesto"] != contesto or time.time() - dati["creato"] > TTL:
                    return risposta("La conferma non è valida per la sessione attiva.")
                chiave, voce_id, valori = dati["chiave"], dati["id"], dati["valori"]
                record = corrente(chiave, voce_id)
                if _revisione(record) != dati["revisione"]:
                    return risposta("I dati sono cambiati. Riapri la proposta.")
                if "immagine" in dati:
                    immagine = repo.get_asset(site_id, dati["immagine"])
                    sito_corrente = repo.get_site_by_id(site_id) or {}
                    if _revisione(immagine) != dati["revisione_immagine"] or sito_corrente.get("public_slug") != dati["slug_sito"]:
                        return risposta("L’immagine o l’indirizzo del sito è cambiato. Riapri la proposta.")
                    file_immagine = builder_asset_file(sito_corrente, immagine)
                    if file_immagine is None or not file_immagine.is_file():
                        return risposta("Il file dell’immagine non è più disponibile.")
                    with file_immagine.open("rb") as fonte_immagine:
                        if file_digest(fonte_immagine, "sha256").hexdigest() != dati.get("impronta_immagine"):
                            return risposta("Il file dell’immagine è cambiato. Riapri la proposta.")
                cancellazione = dati.get("elimina", False)
                if chiave == "pagina":
                    operazione = dati["operazione"]
                    funzioni = {
                        "crea": lambda: create_react_builder_page(valori),
                        "modifica": lambda: update_react_builder_page(int(voce_id), valori),
                        "duplica": lambda: duplicate_react_builder_page(int(voce_id)),
                        "elimina": lambda: delete_react_builder_page(int(voce_id)),
                        "salva": lambda: save_react_builder_blocks(int(voce_id), valori),
                        "pubblica": lambda: publish_react_builder_blocks(int(voce_id), valori),
                    }
                    esito = funzioni[operazione]()
                    nuova_pagina = (esito.get("page") or {}).get("id") or voce_id
                    esito["item"] = {"id": nuova_pagina}
                    esito["redirect_href"] = (
                        f"/sito-studio/builder?page_id={nuova_pagina}"
                        if nuova_pagina and operazione != "elimina" else "/sito-studio/builder"
                    )
                elif chiave == "immagine" and cancellazione:
                    try:
                        delete_builder_asset(sito, int(voce_id))
                    except ValueError as exc:
                        return risposta(str(exc))
                    esito = {"ok": True, "message": "Immagine rimossa.", "redirect_href": "/sito-studio/builder"}
                elif cancellazione:
                    esito, _ = elimina(repo, site_id, chiave, voce_id)
                elif chiave == "bozza_articolo":
                    esito, _ = crea_bozza_articolo(repo, site_id, valori)
                elif chiave == "articolo":
                    articolo = repo.save_article(site_id, valori, article_id=int(voce_id))
                    esito = {
                        "ok": bool(articolo), "message": "Articolo aggiornato." if articolo else "Salvataggio non confermato.",
                        "item": {"id": voce_id}, "redirect_href": f"/sito-studio/articoli/{voce_id}/modifica",
                    }
                elif chiave == "impostazioni":
                    esito, _ = salva_impostazioni(repo, record, valori)
                else:
                    esito, _ = salva(repo, site_id, chiave, valori, item_id=voce_id)
                if not esito["ok"]:
                    errori = esito.get("errors", {})
                    return risposta(esito["message"], [_scheda("Campi da verificare", list(errori.items()))] if errori else [])
                percorso.unlink(missing_ok=True)
                risorsa = (esito.get("item") or {}).get("id") or voce_id or str(site_id)
                azione = "elimina_contenuto" if cancellazione else "salva_contenuto"
                audit_studio_site_action(f"sito_studio.lex.{azione}", resource_id=risorsa, details=chiave)
                destinazione = esito.get("redirect_href") or "/sito-studio/impostazioni"
                messaggio = "Immagine collegata al blocco della pagina." if "immagine" in dati else esito["message"]
                return risposta(messaggio, azioni=[{"label": "Apri nel gestionale", "href": destinazione}])

        if collega:
            id_immagine, posizione, id_pagina = map(int, collega.groups())
            pagina = repo.get_page(site_id, id_pagina)
            immagine = repo.get_asset(site_id, id_immagine)
            if pagina is None or immagine is None:
                return risposta("Pagina o immagine non disponibile nel sito dello studio attivo.")
            file_immagine = builder_asset_file(sito, immagine)
            if file_immagine is None or not file_immagine.is_file():
                return risposta("Il file dell’immagine non è disponibile.")
            with file_immagine.open("rb") as fonte_immagine:
                impronta_immagine = file_digest(fonte_immagine, "sha256").hexdigest()
            blocchi = normalize_blocks(pagina.get("body_json") or [])
            if posizione > len(blocchi):
                return risposta(f"La pagina contiene {len(blocchi)} blocchi.")
            blocco = blocchi[posizione - 1]
            blocco["image_url"] = url_for("studio_site_public.asset", public_slug=sito["public_slug"], filename=file_immagine.name)
            blocco["image_alt"] = immagine.get("alt_text") or ""
            nonce = secrets.token_hex(12)
            crea_conferma(_AMBITO, nonce, {
                "contesto": contesto, "creato": time.time(), "chiave": "pagina", "id": str(id_pagina),
                "valori": {"blocks": blocchi}, "revisione": _revisione(pagina), "operazione": "salva",
                "immagine": id_immagine, "revisione_immagine": _revisione(immagine), "slug_sito": sito["public_slug"],
                "impronta_immagine": impronta_immagine,
            })
            messaggio = (
                "La pagina è pubblicata. Conferma per aggiornare l’immagine sulla pagina pubblicata."
                if pagina.get("status") == "published" else "Verifica l’immagine e il blocco prima di confermare il collegamento."
            )
            return risposta(messaggio, [
                _scheda(pagina.get("title") or "Pagina del Sito Studio", [
                    ("ID pagina", id_pagina), ("Blocco", posizione), ("Titolo del blocco", blocco.get("title")),
                    ("Immagine", immagine.get("title") or file_immagine.name), ("Testo alternativo", blocco["image_alt"]),
                ]),
            ], [{"label": "Conferma collegamento immagine", "kind": "mutation", "requires_confirmation": True, "prompt": f"Conferma aggiornamento sito {nonce}"}])

        verbo, nome, voce_id, testo = proposta.groups()
        chiave = _NOMI[nome.casefold()]
        voce_id = voce_id or ""
        operazione = verbo.casefold()
        if chiave == "pagina":
            if (operazione == "crea") == bool(voce_id):
                return risposta("Per creare una pagina indica il titolo. Per operare su una pagina esistente indica l’ID.")
            record = corrente(chiave, voce_id)
            if voce_id and not record:
                return risposta("La pagina non è disponibile nel sito dello studio attivo.")
            if operazione == "elimina" and record.get("is_home"):
                return risposta("La pagina principale non può essere eliminata.")
            if operazione in {"duplica", "elimina"} and testo:
                return risposta("Per questa operazione indica solo l’ID della pagina.")
            try:
                valori = json.loads(testo) if testo else {}
            except ValueError:
                return risposta("I campi non formano un oggetto JSON valido.")
            campi = _CAMPI_PAGINA
            if operazione == "crea":
                campi = {campo: campi[campo] for campo in ("title", "slug", "excerpt", "showInMenu")}
            elif operazione in {"salva", "pubblica"}:
                campi = {"blocks": "Blocchi della pagina"}
            if not isinstance(valori, dict) or set(valori) - set(campi):
                return risposta("Usa i campi previsti: " + ", ".join(campi) + ".")
            if operazione == "crea" and (not isinstance(valori.get("title"), str) or not valori["title"].strip()):
                return risposta("Indica il titolo nel campo «title».")
            if operazione == "modifica" and not valori:
                return risposta("Indica i campi da modificare.", [_scheda("Campi pagina", [(label, campo) for campo, label in campi.items()])])
            if operazione in {"salva", "pubblica"}:
                if operazione == "salva" and "blocks" not in valori:
                    return risposta("Indica i blocchi della pagina nel campo «blocks».")
                blocchi = valori.get("blocks", record.get("body_json") or [])
                if not isinstance(blocchi, list) or any(not isinstance(blocco, dict) for blocco in blocchi):
                    return risposta("I blocchi della pagina devono essere una lista di oggetti.")
                valori = {"blocks": blocchi}
            elif any(valore is None or isinstance(valore, (dict, list)) for valore in valori.values()):
                return risposta("Indica un valore di testo, numerico o booleano per ciascun campo.")
            nonce = secrets.token_hex(12)
            crea_conferma(_AMBITO, nonce, {
                "contesto": contesto, "creato": time.time(), "chiave": chiave, "id": voce_id,
                "valori": valori, "revisione": _revisione(record), "operazione": operazione,
                "elimina": operazione == "elimina",
            })
            dettagli = [("ID", voce_id), ("Pagina", (record or {}).get("title"))]
            dettagli.extend((campi[campo], json.dumps(valore, ensure_ascii=False) if isinstance(valore, list) else valore)
                            for campo, valore in valori.items())
            messaggio = (
                "Conferma la pubblicazione della pagina e l’attivazione del sito pubblico."
                if operazione == "pubblica" else f"Verifica la pagina prima di confermare l’operazione «{operazione}»."
            )
            return risposta(messaggio, [_scheda("Pagina del Sito Studio", dettagli)], [
                {"label": "Conferma operazione pagina", "kind": "mutation", "requires_confirmation": True, "prompt": f"Conferma aggiornamento sito {nonce}"},
            ])
        if operazione not in {"crea", "modifica", "elimina"} or (chiave == "immagine" and operazione != "elimina"):
            return None
        if operazione == "elimina":
            r = raccolta(chiave)
            if (r is None and chiave != "immagine") or not voce_id or testo:
                return risposta("Indica il tipo di voce e l’ID per eliminare un servizio, professionista, sede, orario prenotabile o immagine.")
            record = corrente(chiave, voce_id)
            if record is None:
                return risposta("La voce non è disponibile nel sito dello studio attivo.")
            nonce = secrets.token_hex(12)
            crea_conferma(_AMBITO, nonce, {
                "contesto": contesto, "creato": time.time(), "chiave": chiave, "id": voce_id,
                "valori": {}, "revisione": _revisione(record), "elimina": True,
            })
            campi = [("ID", voce_id), ("Nome", record.get(r.title_field if r else "title"))]
            if chiave == "immagine":
                campi.extend([("File", record.get("original_filename")), ("Testo alternativo", record.get("alt_text"))])
            if chiave == "regole-agenda":
                sede = repo.get_office(site_id, int(record.get("office_id") or 0)) or {}
                campi = [
                    ("ID", voce_id), ("Sede", sede.get("name")), ("Dalle", record.get("start_time")),
                    ("Alle", record.get("end_time")),
                ]
            return risposta(
                "Verifica la voce prima di confermare l’eliminazione.",
                [_scheda(nome.capitalize(), campi)],
                [{"label": "Conferma eliminazione", "kind": "mutation", "requires_confirmation": True, "prompt": f"Conferma aggiornamento sito {nonce}"}],
            )

        modifica = verbo.casefold() == "modifica"
        if chiave == "impostazioni":
            comando_valido = modifica and not voce_id
        elif chiave == "bozza_articolo":
            comando_valido = not modifica and not voce_id
        elif chiave == "articolo":
            comando_valido = modifica and bool(voce_id)
        else:
            comando_valido = modifica == bool(voce_id)
        if not comando_valido:
            return risposta("Per modificare una voce indica l’ID. Usa «crea» per una nuova voce o una bozza articolo.")
        r = raccolta(chiave)
        if chiave == "bozza_articolo":
            campi = {"title": "Titolo", "author_name": "Autore"}
        elif chiave == "articolo":
            campi = _CAMPI_ARTICOLO
        else:
            schema = IMPOSTAZIONI if chiave == "impostazioni" else r.fields
            campi = {campo.name: campo.label for campo in schema}
        if not testo:
            return risposta(
                "Indica i campi da impostare in un oggetto JSON.",
                [_scheda("Campi disponibili", [(label, campo) for campo, label in campi.items()])],
            )
        try:
            valori = json.loads(testo)
        except ValueError:
            return risposta("I campi non formano un oggetto JSON valido.")
        if not isinstance(valori, dict) or not valori:
            return risposta("Indica almeno un campo con un valore.")
        for campo, valore in valori.items():
            if chiave == "articolo" and campo == "body_json" and isinstance(valore, list):
                if any(not isinstance(blocco, dict) for blocco in valore):
                    return risposta("Il contenuto articolo deve essere una lista di blocchi.")
            elif valore is None or isinstance(valore, (dict, list)):
                return risposta("Indica un valore di testo, numerico o booleano per ciascun campo.")
        sconosciuti = set(valori) - set(campi)
        if sconosciuti:
            return risposta("Campi non previsti: " + ", ".join(sorted(sconosciuti)) + ".")
        record = corrente(chiave, voce_id)
        if voce_id and record is None:
            return risposta("La voce non è disponibile nel sito dello studio attivo.")
        if chiave == "bozza_articolo":
            uniti = valori
            if not str(valori.get("title", "")).strip() or len(str(valori["title"])) > 200:
                return risposta("Indica un titolo da 1 a 200 caratteri.")
        elif chiave == "articolo":
            try:
                uniti = _article_form_payload({"title": record["title"], **valori}, record)
            except ValueError as exc:
                return risposta(str(exc))
        elif chiave == "impostazioni":
            uniti = {**impostazioni(record)["values"], **valori}
        else:
            uniti = {**_valori(r, record), **valori}
            _, errori = _valida(r, uniti, repo.list_offices(site_id))
            if errori:
                return risposta("Controlla i campi indicati.", [_scheda("Campi da verificare", [
                    (campi.get(campo, campo), errore) for campo, errore in errori.items()
                ])])
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {
            "contesto": contesto, "creato": time.time(), "chiave": chiave, "id": voce_id,
            "valori": uniti, "revisione": _revisione(record),
        })
        scheda = _scheda(f"{nome.capitalize()}" + (f" ID {voce_id}" if voce_id else ""), [
            (campi[campo], ("Sì" if valore else "No") if isinstance(valore, bool) else str(valore) or "Campo da svuotare")
            for campo, valore in valori.items()
        ])
        messaggio = "Verifica i dati e conferma il salvataggio."
        if chiave == "articolo" and uniti["status"] == "published":
            messaggio = "Conferma il salvataggio dell’articolo con stato Pubblicato."
        return risposta(messaggio, [scheda], [
            {"label": "Conferma salvataggio", "kind": "mutation", "requires_confirmation": True, "prompt": f"Conferma aggiornamento sito {nonce}"},
        ])
    except Forbidden:
        return risposta("Il profilo attivo non consente di modificare i contenuti del Sito Studio.")
    except Exception:
        current_app.logger.exception("Modifica Lex dei contenuti Sito Studio non riuscita")
        return risposta("Operazione interrotta. Consulta il contenuto prima di riprovare.")
