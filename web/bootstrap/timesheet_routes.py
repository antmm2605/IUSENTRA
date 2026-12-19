"""Route dedicate al timesheet operativo."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from flask import Flask, flash, g, jsonify, redirect, request, url_for

from pct.economic_pipeline import genera_parcella_da_timesheet
from pct.timesheet import StatoTimesheet
from pct.timesheet_sql_writer import TimesheetConflict
from web.blueprints.react_shell import render_react_shell_response


def register_timesheet_routes(
    app: Flask,
    *,
    get_timesheet: Callable[[], Any],
    get_clienti: Callable[[], Any],
    get_fascicoli: Callable[[], Any],
    get_fatturazione: Callable[[], Any],
    audit: Callable[..., None],
) -> None:
    """Registra la superficie timesheet in modo indipendente dal resto del core."""


    def _richiede_json() -> bool:
        return (
            request.accept_mimetypes.best == "application/json"
            or request.headers.get("X-Requested-With") == "XMLHttpRequest"
        )

    def _errore_json(exc: Exception):
        status = 409 if isinstance(exc, TimesheetConflict) else 404 if isinstance(exc, KeyError) else 400 if isinstance(exc, ValueError) else 500
        if status == 500:
            app.logger.exception("Comando timesheet non riuscito")
        message = str(exc) if status != 500 else "Operazione non riuscita. Verifica l’elenco prima di ripetere il comando."
        return jsonify({"ok": False, "message": message}), status

    @app.route("/timesheet")
    def timesheet_lista():
        return render_react_shell_response("timesheet")

    @app.route("/timesheet/nuovo", methods=["POST"])
    def timesheet_nuovo():
        from web.services.permessi_route import cliente_non_visibile, fascicolo_non_visibile
        from web.services.timesheet_accesso import puo_modificare_stato_timesheet

        id_fascicolo = str(request.form.get("id_fascicolo", "") or "").strip()
        id_cliente = str(request.form.get("id_cliente", "") or "").strip()
        # Stessa regola delle altre scritture di Ore lavorate (``agenda.leggi`` con
        # ``agenda.scrivi`` o ``fatturazione.scrivi``); cliente e fascicolo devono essere visibili.
        if not puo_modificare_stato_timesheet(g.get("utente_corrente")):
            return jsonify({"ok": False, "message": "Permesso insufficiente."}), 403
        negato = cliente_non_visibile(id_cliente, "Cliente non disponibile.", url_for("timesheet_lista"))
        if negato is None:
            negato = fascicolo_non_visibile(id_fascicolo, url_for("timesheet_lista"))
        if negato is not None:
            return negato
        gestore = get_timesheet()
        from_page = str(request.form.get("from_page", "") or "").strip()
        focus = str(request.form.get("focus", "") or "").strip()
        utente = g.utente_corrente
        fascicolo = get_fascicoli().get(id_fascicolo) if id_fascicolo else None
        if fascicolo and not id_cliente:
            id_cliente = fascicolo.id_cliente or ""
        try:
            voce = gestore.crea(
                descrizione=request.form.get("descrizione", ""),
                minuti=int(request.form.get("minuti", 0) or 0),
                id_fascicolo=id_fascicolo,
                id_cliente=id_cliente,
                id_utente=getattr(utente, "id", ""),
                username=getattr(utente, "username", ""),
                data_attivita=request.form.get("data_attivita", ""),
                valore_unitario=float(request.form.get("valore_unitario", 0.0) or 0.0),
                fatturabile=request.form.get("fatturabile", "1") == "1",
                origine="manuale-ui",
                note=request.form.get("note", ""),
                dati_json={"contesto": request.form.get("contesto", "")},
            )
            audit(
                "timesheet.crea",
                "timesheet",
                voce.id,
                dettagli=f"fascicolo={id_fascicolo or '-'} cliente={id_cliente or '-'}",
            )
            if _richiede_json():
                return jsonify({"ok": True, "message": "Tempo registrato correttamente.", "id": voce.id})
            flash("Tempo registrato correttamente.", "success")
        except Exception as exc:
            if _richiede_json():
                return _errore_json(exc)
            flash(str(exc), "danger")

        if from_page == "cliente" and id_cliente:
            return redirect(url_for("cartella_cliente", id_cliente=id_cliente, _anchor=focus or "sezione-workflow-cliente"))
        if from_page == "fascicolo" and id_fascicolo:
            return redirect(url_for("dettaglio_fascicolo", id_fasc=id_fascicolo, focus=focus or "workflow"))
        return redirect(url_for("timesheet_lista", id_cliente=id_cliente, id_fascicolo=id_fascicolo))

    @app.route("/timesheet/proposte/<id_proposta>/conferma", methods=["POST"])
    def timesheet_proposta_conferma(id_proposta: str):
        from werkzeug.exceptions import HTTPException
        from web.services.timesheet_proposte import definisci_proposta_timesheet

        try:
            esito = definisci_proposta_timesheet(
                id_proposta, "conferma", request.get_json(silent=True) or request.form,
                get_timesheet(), get_fascicoli, audit=audit,
            )
        except HTTPException:
            raise
        except Exception as exc:
            return _errore_json(exc)
        message = "Voce timesheet già presente." if esito.get("gia_presente") else f"Voce timesheet creata: {esito.get('minuti')} minuti sul fascicolo."
        return jsonify({"ok": True, "message": message, "messaggio": message, "proposta": esito})

    @app.route("/timesheet/proposte/<id_proposta>/scarta", methods=["POST"])
    def timesheet_proposta_scarta(id_proposta: str):
        from werkzeug.exceptions import HTTPException
        from web.services.timesheet_proposte import definisci_proposta_timesheet

        try:
            definisci_proposta_timesheet(
                id_proposta, "scarta", request.get_json(silent=True) or request.form,
                get_timesheet(), get_fascicoli, audit=audit,
            )
        except HTTPException:
            raise
        except Exception as exc:
            return _errore_json(exc)
        message = "Proposta scartata: non verra' riproposta."
        return jsonify({"ok": True, "message": message, "messaggio": message})

    @app.route("/timesheet/<id_entry>/stato", methods=["POST"])
    def timesheet_cambia_stato(id_entry: str):
        from web.services.timesheet_accesso import puo_modificare_stato_timesheet, voce_timesheet_visibile

        if not puo_modificare_stato_timesheet(g.get("utente_corrente")):
            return jsonify({"ok": False, "message": "Permesso insufficiente."}), 403
        gestore = get_timesheet()
        from_page = str(request.form.get("from_page", "") or "").strip()
        id_cliente = str(request.form.get("id_cliente", "") or "").strip()
        id_fascicolo = str(request.form.get("id_fascicolo", "") or "").strip()
        try:
            entry = gestore.get(id_entry)
            if entry is None or not voce_timesheet_visibile(entry, get_fascicoli):
                raise KeyError(id_entry)
            if request.form.get("revision") != entry.revisione:
                raise TimesheetConflict("Voce Timesheet modificata o versione non disponibile: ricarica l’elenco prima di confermare; nessuno stato è stato cambiato.")
            nuovo_stato = StatoTimesheet(request.form.get("stato", StatoTimesheet.VALIDATO.value))
            gestore.cambia_stato(id_entry, nuovo_stato)
            audit("timesheet.stato", "timesheet", id_entry, dettagli=nuovo_stato.value)
            if _richiede_json():
                return jsonify({"ok": True, "message": "Stato timesheet aggiornato.", "id": id_entry, "stato": nuovo_stato.value})
            flash("Stato timesheet aggiornato.", "success")
        except Exception as exc:
            if _richiede_json():
                return _errore_json(exc)
            flash(str(exc), "danger")

        if from_page == "cliente" and id_cliente:
            return redirect(url_for("cartella_cliente", id_cliente=id_cliente, _anchor="sezione-workflow-cliente"))
        if from_page == "fascicolo" and id_fascicolo:
            return redirect(url_for("dettaglio_fascicolo", id_fasc=id_fascicolo, focus="workflow"))
        return redirect(url_for("timesheet_lista", id_cliente=id_cliente, id_fascicolo=id_fascicolo))

    def genera_parcella_timesheet(ids, *, revisioni=None, data_scadenza=None):
        from web.services.timesheet_accesso import voce_timesheet_visibile

        utente = g.get("utente_corrente")
        if not utente or not utente.ha_permesso("fatturazione.scrivi"):
            raise PermissionError("Permesso insufficiente.")
        if not ids or not all(ids):
            raise ValueError("Seleziona almeno una voce timesheet.")
        gestore = get_timesheet()
        voci = [gestore.get(identificativo) for identificativo in ids]
        if any(voce is None or not voce_timesheet_visibile(voce, get_fascicoli) for voce in voci):
            raise KeyError("Una voce selezionata non è disponibile.")
        if revisioni is not None and (not isinstance(revisioni, dict) or set(revisioni) != set(ids) or any(
            voce.revisione != revisioni[voce.id] or voce.stato != StatoTimesheet.VALIDATO or not voce.fatturabile
            for voce in voci
        )):
            raise TimesheetConflict("Le voci selezionate sono cambiate. Riapri la proposta da Lex.")
        payload = genera_parcella_da_timesheet(
            timesheet=gestore,
            fatturazione=get_fatturazione(),
            creato_da=getattr(utente, "username", ""),
            entry_ids=ids,
            entry_revisions=revisioni,
            data_scadenza=data_scadenza,
        )
        parcella = payload["parcella"]
        audit("timesheet.parcella", "parcella", parcella.id, dettagli=f"origine=timesheet voci={len(payload['entries'])}")
        return {
            "ok": True,
            "message": f"Parcella {parcella.numero} generata da {len(payload['entries'])} voci timesheet validate.",
            "id": parcella.id,
            "redirect": url_for("fatturazione.dettaglio", id_parcella=parcella.id),
        }

    app.extensions["genera_parcella_timesheet"] = genera_parcella_timesheet

    @app.route("/timesheet/genera-parcella", methods=["POST"])
    def timesheet_genera_parcella():
        import json

        utente = g.get("utente_corrente")
        if not utente or not utente.ha_permesso("fatturazione.scrivi"):
            return jsonify({"ok": False, "message": "Permesso insufficiente."}), 403
        id_cliente = str(request.form.get("id_cliente", "") or "").strip()
        id_fascicolo = str(request.form.get("id_fascicolo", "") or "").strip()
        try:
            revisioni = json.loads(request.form["entry_revisions"]) if "entry_revisions" in request.form else None
            if "entry_revisions" in request.form and revisioni is None:
                raise TimesheetConflict("Le voci selezionate sono cambiate. Riapri la proposta da Lex.")
            payload = genera_parcella_timesheet(
                list(dict.fromkeys(request.form.getlist("entry_ids"))),
                revisioni=revisioni,
                data_scadenza=str(request.form.get("data_scadenza", "") or "").strip() or None,
            )
            if _richiede_json():
                return jsonify(payload)
            flash(payload["message"], "success")
            return redirect(payload["redirect"])
        except Exception as exc:
            if _richiede_json():
                return _errore_json(exc)
            flash(str(exc), "danger")
            return redirect(url_for("timesheet_lista", id_cliente=id_cliente, id_fascicolo=id_fascicolo))
