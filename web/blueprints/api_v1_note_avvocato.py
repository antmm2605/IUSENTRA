"""API React della pagina «Le mie note» (raccolta personale dell'avvocato).

Montato sotto ``/api/v1/ui/note-avvocato``. Ogni utente legge e modifica soltanto le proprie note
(``pct/note_avvocato/archivio.py``); lettura con «agenda.leggi», scrittura con «agenda.scrivi»
(``web/services/note_avvocato_runtime.py``). L'eliminazione è logica e viene registrata nel registro attività.
"""
from __future__ import annotations

import sqlite3

from flask import Blueprint, current_app, jsonify, request

from web.blueprints.api_v1_react import _audit_event, _request_json_object, _richiedi_auth
from web.services import note_avvocato_runtime as note

api_v1_note_avvocato = Blueprint("api_v1_note_avvocato", __name__)


def _non_disponibile():
    current_app.logger.exception("Note dell'avvocato non disponibili")
    return jsonify(ok=False, message="Le note non sono disponibili in questo momento. Riprova tra poco."), 503


@api_v1_note_avvocato.get("")
@_richiedi_auth
def elenco():
    if not note.consentito(note.LETTURA):
        return jsonify(ok=False, message="Non hai il permesso per consultare le note."), 403
    try:
        voci = [note.voce(n) for n in note.note_dell_utente(limite=500, cerca=str(request.args.get("cerca", "") or "")[:200])]
    except (OSError, sqlite3.Error, note.NoteNonDisponibili):
        return _non_disponibile()
    risposta = jsonify(ok=True, note=voci, puo_scrivere=note.consentito(note.SCRITTURA))
    risposta.headers["Cache-Control"] = "private, no-store"
    return risposta


@api_v1_note_avvocato.post("")
@_richiedi_auth
def aggiungi():
    if not note.consentito(note.SCRITTURA):
        return jsonify(ok=False, message="Non hai il permesso per scrivere note."), 403
    corpo, errore = _request_json_object()
    if errore is not None:
        return errore
    try:
        nuova = note.aggiungi_nota(str(corpo.get("testo") or ""), origine="pagina")
    except ValueError as exc:
        return jsonify(ok=False, message=str(exc)), 400
    except (OSError, sqlite3.Error, note.NoteNonDisponibili):
        return _non_disponibile()
    _audit_event("note_avvocato.nuova", "note_avvocato", nuova.id, "Nota personale aggiunta.")
    return jsonify(ok=True, message="Nota salvata.", nota=note.voce(nuova))


@api_v1_note_avvocato.post("/<nota_id>/elimina")
@_richiedi_auth
def elimina(nota_id: str):
    if not note.consentito(note.SCRITTURA):
        return jsonify(ok=False, message="Non hai il permesso per eliminare note."), 403
    try:
        eliminata = note.elimina_nota(nota_id)
    except (OSError, sqlite3.Error, note.NoteNonDisponibili):
        return _non_disponibile()
    if not eliminata:
        return jsonify(ok=False, message="Nota non trovata."), 404
    _audit_event("note_avvocato.eliminata", "note_avvocato", nota_id, "Nota personale eliminata.")
    return jsonify(ok=True, message="Nota eliminata.")
