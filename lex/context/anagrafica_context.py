"""Contesto anagrafico cliente/parti per Lex."""

from __future__ import annotations

import re
from typing import Any

from web.helpers import get_clienti, get_fascicoli, get_soggetti


def _clean_spaces(value: Any) -> str:
    return " ".join(str(value or "").split()).strip()


def _enum_value(value: Any) -> str:
    return str(getattr(value, "value", value) or "").strip()


def _serialize_cliente(row: Any) -> dict[str, Any]:
    recapiti = getattr(row, "recapiti", None)
    return {
        "id": getattr(row, "id", ""),
        "nome": getattr(row, "nome", "") or getattr(row, "nome_completo", ""),
        "cognome": getattr(row, "cognome", ""),
        "nome_completo": getattr(row, "nome_completo", "") or _clean_spaces(
            f"{getattr(row, 'cognome', '')} {getattr(row, 'nome', '')}"
        ),
        "cf": getattr(row, "codice_fiscale", "") or getattr(row, "identificativo_fiscale", ""),
        "partita_iva": getattr(row, "partita_iva", ""),
        "email": getattr(recapiti, "email", "") if recapiti is not None else getattr(row, "email", ""),
        "pec": getattr(recapiti, "pec", "") if recapiti is not None else getattr(row, "pec", ""),
    }


def _serialize_soggetto(row: Any, *, ruolo: str = "", note: str = "") -> dict[str, Any]:
    recapiti = getattr(row, "recapiti", None)
    return {
        "id": getattr(row, "id", ""),
        "nome": getattr(row, "nome", "") or getattr(row, "ragione_sociale", "") or getattr(row, "nome_completo", ""),
        "cognome": getattr(row, "cognome", ""),
        "nome_completo": getattr(row, "nome_completo", "") or _clean_spaces(
            f"{getattr(row, 'cognome', '')} {getattr(row, 'nome', '')}"
        ),
        "cf": getattr(row, "codice_fiscale", "") or getattr(row, "partita_iva", "") or getattr(row, "identificativo", ""),
        "email": getattr(recapiti, "email", "") if recapiti is not None else "",
        "pec": getattr(recapiti, "pec", "") if recapiti is not None else "",
        "ruolo": ruolo,
        "note": note,
    }


_SOCIETARIE = frozenset({"srl", "spa", "snc", "sas", "srls", "societa", "società", "studio", "ditta", "di", "e", "del", "della", "dei"})


def _clienti_scritti_nella_domanda(question: str, limit: int) -> list[dict[str, Any]]:
    """I clienti che la domanda nomina per intero: cognome e nome, ragione sociale, codice fiscale o partita IVA.

    Riservatezza: il solo cognome o una parola comune non bastano; nessun ripiego sui primi dell'anagrafica.
    Accesso (art. 32 GDPR, art. 13 L. 247/2012): si cercano solo i clienti che l'utente della richiesta può vedere
    (permesso ``clienti.leggi`` o cartella condivisa con lui); senza un utente nella richiesta non si carica nulla."""
    parole = set(re.findall(r"[a-zà-ÿ0-9']+", _clean_spaces(question).lower()))
    if not parole:
        return []
    from flask import g, has_request_context

    if not has_request_context() or g.get("utente_corrente") is None:
        return []
    from web.services.clienti_visibilita import loader_clienti_visibili

    trovati: list[dict[str, Any]] = []
    for row in loader_clienti_visibili(get_clienti)().tutti():
        codici = {str(getattr(row, c, "") or "").lower() for c in ("codice_fiscale", "partita_iva")} - {""}
        cognome = re.findall(r"[a-zà-ÿ0-9']+", str(getattr(row, "cognome", "") or "").lower())
        nome = re.findall(r"[a-zà-ÿ0-9']+", str(getattr(row, "nome", "") or "").lower())
        ragione = [w for w in re.findall(r"[a-zà-ÿ0-9']+", str(getattr(row, "ragione_sociale", "") or "").lower())
                   if w not in _SOCIETARIE and len(w) >= 3]
        if (codici & parole or (cognome and nome and all(w in parole for w in cognome + nome))
                or (not cognome and ragione and all(w in parole for w in ragione))):
            trovati.append(_serialize_cliente(row))
            if len(trovati) >= max(int(limit or 0), 1):
                break
    return trovati


def load_anagrafica_context(*, pratica_id: str = "", limit: int = 5, question: str = "") -> dict[str, list[dict[str, Any]]]:
    target = _clean_spaces(pratica_id).lower()
    clienti_rows: list[dict[str, Any]] = []
    soggetti_rows: list[dict[str, Any]] = []
    fascicolo = None

    if target:
        try:
            fascicolo = get_fascicoli().get(pratica_id)
        except Exception:
            fascicolo = None
    if fascicolo is not None:
        if getattr(fascicolo, "id_cliente", ""):
            cliente = get_clienti().get(getattr(fascicolo, "id_cliente", ""))
            if cliente is not None:
                clienti_rows.append(_serialize_cliente(cliente))
        try:
            for parte, soggetto in get_soggetti().parti_fascicolo(fascicolo.id):
                ruolo = getattr(getattr(parte, "ruolo", None), "value", getattr(parte, "ruolo", ""))
                soggetti_rows.append(
                    _serialize_soggetto(
                        soggetto,
                        ruolo=str(ruolo or ""),
                        note=str(getattr(parte, "note", "") or ""),
                    )
                )
                if len(soggetti_rows) >= max(int(limit or 0), 1):
                    break
        except Exception:
            soggetti_rows = []
        return {
            "clienti": clienti_rows[: max(int(limit or 0), 1)],
            "soggetti": soggetti_rows[: max(int(limit or 0), 1)],
        }

    if not target:
        # Riservatezza: senza un fascicolo si carica solo il cliente che la
        # domanda nomina per intero. Mai i «primi clienti» come contesto generico.
        return {"clienti": _clienti_scritti_nella_domanda(question, limit), "soggetti": []}

    for row in get_clienti().tutti()[:100]:
        haystack = " ".join(
            _clean_spaces(part).lower()
            for part in [
                getattr(row, "nome_completo", ""),
                getattr(row, "nome", ""),
                getattr(row, "cognome", ""),
                getattr(row, "codice_fiscale", ""),
                getattr(row, "partita_iva", ""),
            ]
        )
        if target and target not in haystack:
            continue
        clienti_rows.append(_serialize_cliente(row))
        if len(clienti_rows) >= max(int(limit or 0), 1):
            break

    try:
        for row in get_soggetti().tutti()[:100]:
            haystack = " ".join(
                _clean_spaces(part).lower()
                for part in [
                    getattr(row, "nome_completo", ""),
                    getattr(row, "nome", ""),
                    getattr(row, "cognome", ""),
                    getattr(row, "ragione_sociale", ""),
                    getattr(row, "codice_fiscale", ""),
                    getattr(row, "partita_iva", ""),
                ]
            )
            if target and target not in haystack:
                continue
            soggetti_rows.append(_serialize_soggetto(row, ruolo=_enum_value(getattr(row, "tipo", ""))))
            if len(soggetti_rows) >= max(int(limit or 0), 1):
                break
    except Exception:
        soggetti_rows = []

    return {"clienti": clienti_rows, "soggetti": soggetti_rows}
