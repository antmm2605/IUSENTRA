"""Controllo notturno dell'integrità dei documenti, studio per studio, e consultazione dei difetti.

Il controllo è in sola lettura sui documenti (``pct/integrita_documenti.py``): non cambia contenuti, permessi
né proprietari. I file che l'app non riesce ad aprire li segnala con proprietario e permessi trovati.

Base normativa: art. 20 CAD e art. 3 D.M. 44/2011.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Mapping

logger = logging.getLogger(__name__)
JOB_ID = "integrita_documenti_nightly"


def radice_studio(percorsi: Mapping[str, Any]) -> Path:
    """La cartella dello studio, ricavata dalla cartella dei documenti dei fascicoli."""
    return Path(str(percorsi["FASCICOLI_DOCS"])).resolve().parent.parent


def impronte_inventario(fascicoli: Any) -> dict[str, str]:
    """Percorso relativo allo studio → impronta SHA-256 registrata nel fascicolo (documenti, cestino, versioni)."""
    impronte: dict[str, str] = {}

    def registra(percorso: Any, impronta: Any) -> None:
        relativo = str(percorso or "").replace("\\", "/").strip("/")
        valore = str(impronta or "").strip().lower()
        if relativo and len(valore) == 64 and ".." not in relativo.split("/"):
            impronte.setdefault(f"fascicoli/documenti/{relativo}", valore)

    for fascicolo in fascicoli.tutti():
        for documento in [*(fascicolo.documenti or []), *(getattr(fascicolo, "documenti_cestino", None) or [])]:
            registra(getattr(documento, "percorso", ""), getattr(documento, "hash_sha256", ""))
            for versione in getattr(documento, "versioni", None) or []:
                registra(getattr(versione, "percorso", ""), getattr(versione, "hash_sha256", ""))
    return impronte


def _inizia_il_giorno() -> bool:
    """Vero se è cominciata la finestra diurna (08:00-20:00): di giorno solo PEC, il controllo si ferma."""
    from pct.scheduler_notturno import finestra_diurna

    return finestra_diurna.in_finestra()


def controlla_studio_corrente(*, durata_massima_s: float | None = None) -> dict[str, Any]:
    """Controlla lo studio del contesto corrente (richiede il contesto dello studio già attaccato)."""
    from flask import current_app, g

    from pct.integrita_documenti import DURATA_MASSIMA_S, controlla_studio
    from web import helpers

    percorsi = getattr(g, "data_paths", None) or current_app.config
    radice = radice_studio(percorsi)
    try:
        impronte = impronte_inventario(helpers.get_fascicoli())
    except Exception as exc:  # senza inventario restano i controlli su leggibilità e cifratura
        logger.warning("Integrità documenti: inventario dei fascicoli non disponibile (%s)", exc)
        impronte = {}
    esito = controlla_studio(radice, impronte=impronte, fermati=_inizia_il_giorno,
                             durata_massima_s=DURATA_MASSIMA_S if durata_massima_s is None else durata_massima_s)
    return esito


def esegui_controllo_notturno(app: Any) -> dict[str, Any]:
    """Il lavoro notturno: un giro per ogni studio attivo, con il riepilogo per la console delle pianificazioni."""
    from web.services.fascicoli_presidi_runtime import _active_tenants, _attach_tenant_context

    studi: list[dict[str, Any]] = []
    rinviati: list[str] = []
    attivi = _active_tenants(app)
    if attivi:
        from pct.tenant import GestioneTenant

        gestore = GestioneTenant(registry_path=app.config["TENANTS_REGISTRY"])
        for studio in attivi:
            slug = str(getattr(studio, "slug", "") or "").strip().lower()
            if _inizia_il_giorno():
                rinviati.append(slug)  # cominciata la finestra diurna: gli studi restanti alla prossima notte
                continue
            try:
                with app.app_context(), app.test_request_context(f"/__scheduler/integrita-documenti/{slug}"):
                    _attach_tenant_context(gestore, studio)
                    esito = controlla_studio_corrente()
            except Exception as exc:  # uno studio che non si controlla non ferma gli altri
                logger.exception("Integrità documenti non controllata per lo studio %s: %s", slug, exc)
                studi.append({"studio": slug, "errore": str(exc)})
                continue
            studi.append({"studio": slug, **{k: v for k, v in esito.items() if k != "difetti"}})
    elif not app.config.get("MULTI_TENANT") and _inizia_il_giorno():
        rinviati.append("")
    elif not app.config.get("MULTI_TENANT"):
        with app.app_context(), app.test_request_context("/__scheduler/integrita-documenti"):
            esito = controlla_studio_corrente()
        studi.append({"studio": "", **{k: v for k, v in esito.items() if k != "difetti"}})
    nuovi = sum(int(s.get("nuovi") or 0) for s in studi)
    aperti = sum(int(s.get("difetti_aperti") or 0) for s in studi)
    controllati = sum(int(s.get("controllati") or 0) for s in studi)
    errori = [s for s in studi if s.get("errore")]
    incompleti = [s for s in studi if not s.get("errore") and not s.get("completo", True)]
    for studio in studi:
        for difetto in studio.get("nuovi_difetti") or []:
            logger.warning("[integrità documenti] %s: NUOVO difetto %s in %s (file del %s): %s",
                           studio.get("studio") or "studio", difetto.get("codice"), difetto.get("percorso"),
                           difetto.get("modificato_il"), difetto.get("causa"))
    return {
        "ok": not errori,
        "status": "parziale" if nuovi or incompleti or rinviati else "",
        "message": (f"File controllati: {controllati}. Nuovi documenti difettosi: {nuovi}. Difetti aperti: {aperti}."
                    + (" Controllo interrotto (tempo massimo o inizio della giornata): riprende al prossimo giro."
                       if incompleti else "")
                    + (f" Studi rinviati alla prossima notte (finestra diurna): {len(rinviati)}." if rinviati else "")),
        "rinviati": rinviati,
        "totals": {"controllati": controllati, "nuovi_difetti": nuovi, "difetti_aperti": aperti},
        "studi": [{k: v for k, v in s.items() if k != "nuovi_difetti"} for s in studi],
    }


def _data_italiana(valore: Any) -> str:
    from datetime import datetime

    try:
        return datetime.fromisoformat(str(valore or "")).strftime("%d/%m/%Y %H:%M")
    except ValueError:
        return ""


def _voce_pubblica(voce: Mapping[str, Any]) -> dict[str, Any]:
    percorso = str(voce.get("percorso") or "")
    parti = percorso.split("/")
    return {
        "nome": parti[-1] if parti else percorso,
        "fascicoloId": parti[2] if len(parti) > 3 and parti[0] == "fascicoli" else "",
        "percorso": percorso,
        "codice": str(voce.get("codice") or ""),
        "descrizione": str(voce.get("descrizione") or ""),
        "causa": str(voce.get("causa") or ""),
        "recuperabile": bool(voce.get("recuperabile")),
        "dataFile": _data_italiana(voce.get("modificato_il")),
        "rilevatoIl": _data_italiana(voce.get("rilevato_il")),
        "dettaglio": str(voce.get("dettaglio") or ""),
    }


def integrita_fascicolo_payload(fascicolo_id: str) -> dict[str, Any]:
    """Per il pannello «Letture e verifiche»: i documenti difettosi del fascicolo, dal registro del controllo."""
    from flask import current_app, g

    from pct.integrita_documenti import difetti_fascicolo, leggi_registro

    radice = radice_studio(getattr(g, "data_paths", None) or current_app.config)
    return {
        "ultimoControllo": _data_italiana((leggi_registro(radice).get("ultimo_giro") or {}).get("eseguito_il")),
        "difetti": [_voce_pubblica(voce) for voce in difetti_fascicolo(radice, fascicolo_id)],
    }


def integrita_studio_payload() -> dict[str, Any]:
    """Tutti i documenti difettosi dello studio e l'ultimo giro del controllo."""
    from flask import current_app, g

    from pct.integrita_documenti import difetti_studio

    stato = difetti_studio(radice_studio(getattr(g, "data_paths", None) or current_app.config))
    giro = stato.get("ultimo_giro") or {}
    return {
        "ultimoControllo": _data_italiana(giro.get("eseguito_il")),
        "completo": bool(giro.get("completo", False)),
        "difetti": [_voce_pubblica(voce) for voce in stato["difetti"]],
    }


__all__ = [
    "JOB_ID", "controlla_studio_corrente", "esegui_controllo_notturno", "impronte_inventario",
    "integrita_fascicolo_payload", "integrita_studio_payload", "radice_studio",
]
