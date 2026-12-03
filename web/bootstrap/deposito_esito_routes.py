"""Manual deposito outcome route registration."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from flask import Flask, flash, g, jsonify, redirect, request, url_for

from pct.fascicoli_sql_writer import FascicoloConcurrentUpdate
from web.services.correlazioni_ricevute_archivio import depositi_da_archivio
from web.services.deposito_route_helpers import deposito_modificabile_manualmente, manual_deposito_payload as _manual_deposito_payload


def register_deposito_esito_routes(
    app: Flask,
    *,
    get_fascicoli: Callable[[], object],
    audit: Callable[..., None],
    sync_pubblica: Callable[..., None],
) -> None:
    """Register manual deposito outcome insert/update routes."""

    @app.route("/fascicoli/<id_fasc>/depositi/aggiungi", methods=["POST"])
    def aggiungi_esito_deposito(id_fasc):
        """Registra manualmente un esito di deposito telematico nel fascicolo."""
        utente = g.utente_corrente
        form = request.form
        risposta_json = form.get("risposta_json") == "1"
        if not utente or not utente.ha_permesso("fascicoli.scrivi"):
            if risposta_json:
                return jsonify(ok=False, message="Permesso di scrittura sul fascicolo richiesto."), 403
            flash("Non hai il permesso di registrare un esito di deposito.", "warning")
            return redirect(url_for("dettaglio_fascicolo", id_fasc=id_fasc))
        gestore_fascicoli = get_fascicoli()
        try:
            actor = utente.username if utente else ""
            esito = gestore_fascicoli.aggiungi_esito_deposito(
                id_fasc=id_fasc,
                **_manual_deposito_payload(form, actor, actor_key="registrato_da"),
            )
            flash("Esito deposito registrato nel fascicolo.", "success")
            audit("fascicoli.deposito.aggiungi", "fascicolo", id_fasc)
            sync_pubblica("modifica", "fascicoli", id_fasc, utente=actor)
            if risposta_json:
                return jsonify(ok=True, message="Esito deposito registrato nel fascicolo.", id=esito.id)
        except (ValueError, KeyError) as exc:
            app.logger.warning("Deposito manuale non valido %s: %s", id_fasc, exc)
            if risposta_json:
                return jsonify(ok=False, message="Esito deposito non registrato. Verifica i dati e riprova."), 400
            flash("Esito deposito non registrato. Verifica i dati e riprova.", "danger")
        return redirect(url_for("dettaglio_fascicolo", id_fasc=id_fasc))

    @app.route("/fascicoli/<id_fasc>/depositi/<id_dep>/modifica", methods=["POST"])
    def modifica_esito_deposito(id_fasc, id_dep):
        """Modifica manualmente un esito di deposito telematico nel fascicolo."""
        utente = g.utente_corrente
        form = request.form
        risposta_json = form.get("risposta_json") == "1"
        if not utente or not utente.ha_permesso("fascicoli.scrivi"):
            if risposta_json:
                return jsonify(ok=False, message="Permesso di scrittura sul fascicolo richiesto."), 403
            flash("Non hai il permesso di modificare un esito di deposito.", "warning")
            return redirect(url_for("dettaglio_fascicolo", id_fasc=id_fasc))
        gestore_fascicoli = get_fascicoli()
        try:
            actor = utente.username
            if risposta_json:
                fascicolo = gestore_fascicoli.get(id_fasc)
                originale = next((d for d in fascicolo.depositi_pct if d.id == id_dep), None) if fascicolo else None
                if not originale:
                    return jsonify(ok=False, message="Esito di deposito non trovato."), 404
                proiezione = next((d for d in depositi_da_archivio(fascicolo) if d.id == id_dep), None)
                if (form.get("revision") != originale.revisione
                        or not deposito_modificabile_manualmente(originale, proiezione)):
                    return jsonify(ok=False, message="Il deposito è cambiato o ha fonti ufficiali. Ricarica la scheda."), 409
                note = form.get("note", originale.note)
                if len(note) > 500 and note != originale.note:
                    return jsonify(ok=False, message="La nota può contenere al massimo 500 caratteri."), 400
                dati = _manual_deposito_payload(originale.to_dict(), actor, actor_key="modificato_da")
                dati.update(stato=form.get("stato") or originale.stato, note=note)
            else:
                dati = _manual_deposito_payload(form, actor, actor_key="modificato_da")
            esito = gestore_fascicoli.modifica_esito_deposito(id_fasc=id_fasc, id_dep=id_dep, **dati)
            audit("fascicoli.deposito.modifica", "fascicolo", id_fasc)
            sync_pubblica("modifica", "fascicoli", id_fasc, utente=actor)
            if risposta_json:
                return jsonify(ok=True, message="Esito deposito aggiornato.", id=esito.id)
            flash("Deposito aggiornato.", "success")
        except FascicoloConcurrentUpdate:
            if risposta_json:
                return jsonify(ok=False, message="Il fascicolo è cambiato. Ricarica la scheda."), 409
            flash("Il fascicolo è cambiato. Ricarica la scheda.", "warning")
        except (ValueError, KeyError) as exc:
            app.logger.warning("Modifica deposito non valida %s/%s: %s", id_fasc, id_dep, exc)
            if risposta_json:
                return jsonify(ok=False, message="Esito deposito non aggiornato. Verifica i dati."), 400
            flash("Deposito non aggiornato. Verifica i dati e riprova.", "danger")
        return redirect(url_for("dettaglio_fascicolo", id_fasc=id_fasc))
