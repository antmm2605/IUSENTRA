"""Ripristino confermato di una revisione del builder del Sito Studio."""
from __future__ import annotations

import json
import re
import secrets
import time

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda
from .http_modifica_contenuti_sito import _AMBITO as AMBITO_CONTENUTI, _revisione

_AMBITO = "ripristino_revisione_sito"
_RICHIESTA = re.compile(
    r"ripristina (?:la )?revisione del sito (?:dello studio|studio) id ([1-9][0-9]{0,17})[.!?]?", re.I,
)
_CONFERMA = re.compile(r"conferma ripristino revisione sito ([a-f0-9]{24})[.!?]?", re.I)


def ripristina_revisione_sito_http_payload(question: str) -> dict | None:
    proposta = _RICHIESTA.fullmatch(question.strip())
    conferma = _CONFERMA.fullmatch(question.strip())
    if not (proposta or conferma):
        return None

    from flask import current_app, g
    from werkzeug.exceptions import Forbidden
    from pct.sync import FileLock
    from web.services.studio_site_builder_runtime import restore_design_revision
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
        utente = g.utente_corrente
        contesto = [str(utente.id), site_id]
        repo = studio_site_repository()

        if conferma:
            percorso = percorso_conferma(_AMBITO, conferma[1].casefold())
            lock = percorso_conferma(AMBITO_CONTENUTI, f"studio-{site_id}")
            with FileLock(str(lock)):
                try:
                    dati = json.loads(percorso.read_text(encoding="utf-8"))
                except FileNotFoundError:
                    return risposta("La conferma non è più disponibile.")
                if dati["contesto"] != contesto or time.time() - dati["creato"] > TTL:
                    return risposta("La conferma non è valida per la sessione attiva.")
                revisione = repo.get_design_revision(site_id, dati["id"])
                attuale = repo.snapshot_site_design(site_id)
                if _revisione(revisione) != dati["revisione"] or _revisione(attuale) != dati["attuale"]:
                    return risposta("La revisione o lo stato del sito è cambiato. Riapri la proposta.")
                copia = repo.save_design_revision(
                    site_id, label=f"Prima del ripristino Lex della revisione {dati['id']}",
                    snapshot=attuale, created_by=str(utente.id),
                )
                copia_id = copia.get("id")
                if not copia_id:
                    return risposta("Il gestionale non ha confermato il salvataggio della copia. Ripristino interrotto.")
                percorso.unlink(missing_ok=True)
                azioni = [{
                    "label": "Mostra la copia precedente al ripristino",
                    "prompt": f"Mostra la revisione del sito dello studio id {copia_id}",
                }]
                try:
                    restore_design_revision(dati["id"])
                except Exception:
                    current_app.logger.exception("Ripristino Lex della revisione Sito Studio interrotto")
                    return risposta(f"Ripristino interrotto. Verifica lo stato del sito. La copia precedente è la revisione ID {copia_id}.", azioni=azioni)
                return risposta(f"Revisione ID {dati['id']} ripristinata. Copia precedente salvata come revisione ID {copia_id}.", azioni=azioni)

        revision_id = int(proposta[1])
        revisione = repo.get_design_revision(site_id, revision_id)
        if revisione is None:
            return risposta("La revisione non è disponibile nel sito dello studio attivo.")
        snapshot = revisione.get("snapshot_json")
        if not isinstance(snapshot, dict) or not (snapshot.get("site") or snapshot.get("pages")):
            return risposta("La revisione non contiene impostazioni o pagine da ripristinare.")
        attuale = repo.snapshot_site_design(site_id)
        ids_attuali = {pagina["id"] for pagina in attuale["pages"]}
        pagine = [pagina for pagina in snapshot.get("pages", []) if isinstance(pagina, dict) and pagina.get("id")]
        presenti = [pagina for pagina in pagine if pagina["id"] in ids_attuali]
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {
            "contesto": contesto, "creato": time.time(), "id": revision_id,
            "revisione": _revisione(revisione), "attuale": _revisione(attuale),
        })
        schede = [_scheda(revisione.get("label") or "Revisione", [
            ("ID revisione", revision_id), ("Salvata il", revisione.get("created_at")),
            ("Pagine esistenti da ripristinare", len(presenti)),
            ("Pagine della revisione assenti dal sito attivo", len(pagine) - len(presenti)),
            ("Impostazioni del design", "Incluse" if snapshot.get("site") else "Assenti"),
        ])]
        schede.extend(_scheda(pagina.get("title") or "Pagina", [
            ("ID pagina", pagina["id"]), ("Stato salvato", pagina.get("status")),
        ]) for pagina in presenti)
        return risposta("Conferma per salvare lo stato corrente e applicare la revisione.", schede, [
            {"label": "Conferma ripristino", "kind": "mutation", "requires_confirmation": True, "prompt": f"Conferma ripristino revisione sito {nonce}"},
        ])
    except Forbidden:
        return risposta("Il profilo attivo non consente di ripristinare revisioni del Sito Studio.")
    except Exception:
        current_app.logger.exception("Preparazione Lex del ripristino Sito Studio non riuscita")
        return risposta("Operazione interrotta. Consulta le revisioni prima di riprovare.")
