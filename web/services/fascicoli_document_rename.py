"""Route support for fascicolo document rename operations."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from flask import Flask, flash, g, jsonify, redirect, request, url_for

from pct.fascicoli import DocumentoRinominatoNelFrattempo
from web.services.clienti_visibilita import cliente_visibile


def rinomina_documento_response(
    *,
    app: Flask,
    get_fascicoli: Callable[[], Any],
    audit: Callable[..., None],
    wants_json: Callable[[], bool],
    id_fasc: str,
    id_doc: str,
    proposta: dict | None = None,
):
    """Rename a fascicolo document and return the expected HTML or JSON response."""

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fascicoli.scrivi"):
        return jsonify(ok=False, messaggio="Accesso non consentito."), 403
    gestore_fascicoli = get_fascicoli()
    fascicolo = gestore_fascicoli.get(id_fasc)
    if not fascicolo or (fascicolo.id_cliente and not cliente_visibile(fascicolo.id_cliente)):
        return jsonify(ok=False, messaggio="Documento non trovato."), 404
    payload = proposta if proposta is not None else request.get_json(silent=True)
    payload = payload if isinstance(payload, dict) else {}
    nome_file = str(
        payload.get("nome_file")
        or payload.get("nome")
        or request.form.get("nome_file")
        or request.form.get("nome")
        or ""
    )
    try:
        vincoli = {"revisione_attesa": tuple(proposta["revisione"])} if proposta is not None else {}
        documento = gestore_fascicoli.rinomina_documento(id_fasc, id_doc, nome_file, **vincoli)
        # Il registro delle letture aggiorna il nome dell'oggetto e invalida la lettura in cache.
        from web.services.registro_letture_runtime import documento_aggiornato

        documento_aggiornato(id_fasc, documento, solo_nome=True)
        audit(
            "fascicoli.documento.rinomina",
            "fascicolo",
            id_fasc,
            dettagli=f"doc {id_doc} - {documento.nome}",
        )
        messaggio = "Nome documento aggiornato."
        if wants_json():
            return jsonify(
                {
                    "ok": True,
                    "messaggio": messaggio,
                    "message": messaggio,
                    "documento_id": id_doc,
                    "nome_file": documento.nome,
                    "redirect_url": url_for("dettaglio_fascicolo", id_fasc=id_fasc) + "#documenti",
                }
            )
        flash(messaggio, "success")
    except DocumentoRinominatoNelFrattempo as exc:
        return jsonify(ok=False, messaggio=str(exc)), 409
    except (ValueError, KeyError) as exc:
        app.logger.warning("Rinomina documento non valida id_fasc=%s id_doc=%s: %s", id_fasc, id_doc, exc)
        msg = "Nome documento non aggiornato. Verifica il fascicolo e il nome file."
        if wants_json():
            return jsonify({"ok": False, "messaggio": msg, "message": msg}), 400
        flash(msg, "danger")
    except Exception as exc:
        app.logger.exception("Errore rinomina_documento id_fasc=%s id_doc=%s: %s", id_fasc, id_doc, exc)
        msg = "Rinomina documento non completata."
        if wants_json():
            return jsonify({"ok": False, "messaggio": msg, "message": msg}), 500
        flash(msg, "danger")
    return redirect(url_for("dettaglio_fascicolo", id_fasc=id_fasc, focus="documenti"))
