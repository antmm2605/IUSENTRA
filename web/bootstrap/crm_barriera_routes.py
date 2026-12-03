"""Route di gestione della barriera di riservatezza CRM."""

from flask import Flask, jsonify, request


def register_crm_barriera_routes(
    app: Flask, *, get_crm, audit, _permesso, _operatore, _accesso_lead, _normalizza_utenti_autorizzati,
) -> None:
    @app.route("/crm/lead/<lead_id>/barriera-riservatezza", methods=["POST"])
    def crm_lead_barriera_riservatezza_crea(lead_id: str, *, dati_lex=None, stato_atteso=None):
        if not _permesso(scrittura=True):
            return jsonify({"ok": False, "message": "Permesso insufficiente."}), 403
        from pathlib import Path

        from pct.sync import FileLock
        from web.services.registro_letture_runtime import percorso_registro

        with FileLock(str(Path(percorso_registro()).resolve().parent / "crm_stato")):
            denied = _accesso_lead(lead_id, azione="istituzione_barriera_informativa")
            if denied:
                return denied
            dati = dati_lex if dati_lex is not None else (request.get_json(silent=True) or request.form)
            crm = get_crm()
            if stato_atteso is not None:
                prima = crm.stato_barriera_riservatezza(lead_id, operatore=_operatore())
                corrente = [
                    prima.get("id", ""), prima["attiva"], prima.get("motivazione", ""),
                    sorted(prima["utenti_autorizzati"]),
                ]
                if corrente != stato_atteso:
                    return jsonify({"ok": False, "message": "La barriera è cambiata. Riapri la proposta."}), 409
            try:
                stato = crm.crea_barriera_riservatezza(
                    lead_id,
                    motivazione=str(dati.get("motivazione") or ""),
                    utenti_autorizzati=_normalizza_utenti_autorizzati(dati),
                    operatore=_operatore(),
                    titolo=str(dati.get("titolo") or "Barriera informativa del fascicolo"),
                )
            except KeyError as exc:
                return jsonify({"ok": False, "message": str(exc)}), 404
            except PermissionError as exc:
                return jsonify({"ok": False, "message": str(exc)}), 403
            except ValueError as exc:
                return jsonify({"ok": False, "message": str(exc)}), 400
            except Exception as exc:
                app.logger.exception("Errore istituzione barriera lead %s: %s", lead_id, exc)
                return jsonify({"ok": False, "message": f"Barriera informativa non istituita: {exc}"}), 200
            audit("crm.barriera_informativa_istituita", "crm_lead", lead_id, dettagli=f"barriera={stato.get('id')}")
            message = "Barriera informativa istituita: il contatto è visibile solo ai professionisti autorizzati."
            return jsonify({"ok": True, "message": message, "messaggio": message, "stato": stato})

    @app.route("/crm/lead/<lead_id>/barriera-riservatezza/aggiorna", methods=["POST"])
    def crm_lead_barriera_riservatezza_aggiorna(lead_id: str, *, dati_lex=None, stato_atteso=None):
        if not _permesso(scrittura=True):
            return jsonify({"ok": False, "message": "Permesso insufficiente."}), 403
        from pathlib import Path

        from pct.sync import FileLock
        from web.services.registro_letture_runtime import percorso_registro

        with FileLock(str(Path(percorso_registro()).resolve().parent / "crm_stato")):
            denied = _accesso_lead(lead_id, azione="aggiornamento_barriera_informativa")
            if denied:
                return denied
            dati = dati_lex if dati_lex is not None else (request.get_json(silent=True) or request.form)
            crm = get_crm()
            if stato_atteso is not None:
                prima = crm.stato_barriera_riservatezza(lead_id, operatore=_operatore())
                corrente = [
                    prima.get("id", ""), prima["attiva"], prima.get("motivazione", ""),
                    sorted(prima["utenti_autorizzati"]),
                ]
                if corrente != stato_atteso:
                    return jsonify({"ok": False, "message": "La barriera è cambiata. Riapri la proposta."}), 409
            try:
                stato = crm.aggiorna_barriera_riservatezza(
                    lead_id,
                    motivazione=str(dati.get("motivazione") or ""),
                    utenti_autorizzati=_normalizza_utenti_autorizzati(dati),
                    operatore=_operatore(),
                )
            except KeyError as exc:
                return jsonify({"ok": False, "message": str(exc)}), 404
            except PermissionError as exc:
                return jsonify({"ok": False, "message": str(exc)}), 403
            except ValueError as exc:
                return jsonify({"ok": False, "message": str(exc)}), 400
            except Exception as exc:
                app.logger.exception("Errore aggiornamento barriera lead %s: %s", lead_id, exc)
                return jsonify({"ok": False, "message": f"Barriera informativa non aggiornata: {exc}"}), 200
            audit("crm.barriera_informativa_aggiornata", "crm_lead", lead_id, dettagli=f"barriera={stato.get('id')}")
            return jsonify({"ok": True, "message": "Autorizzazioni della barriera aggiornate.", "messaggio": "Autorizzazioni della barriera aggiornate.", "stato": stato})

    @app.route("/crm/lead/<lead_id>/barriera-riservatezza/revoca", methods=["POST"])
    def crm_lead_barriera_riservatezza_revoca(lead_id: str, *, dati_lex=None, stato_atteso=None):
        if not _permesso(scrittura=True):
            return jsonify({"ok": False, "message": "Permesso insufficiente."}), 403
        from pathlib import Path

        from pct.sync import FileLock
        from web.services.registro_letture_runtime import percorso_registro

        with FileLock(str(Path(percorso_registro()).resolve().parent / "crm_stato")):
            denied = _accesso_lead(lead_id, azione="revoca_barriera_informativa")
            if denied:
                return denied
            dati = dati_lex if dati_lex is not None else (request.get_json(silent=True) or request.form)
            crm = get_crm()
            if stato_atteso is not None:
                prima = crm.stato_barriera_riservatezza(lead_id, operatore=_operatore())
                corrente = [
                    prima.get("id", ""), prima["attiva"], prima.get("motivazione", ""),
                    sorted(prima["utenti_autorizzati"]),
                ]
                if corrente != stato_atteso:
                    return jsonify({"ok": False, "message": "La barriera è cambiata. Riapri la proposta."}), 409
            try:
                stato = crm.revoca_barriera_riservatezza(
                    lead_id,
                    motivazione=str(dati.get("motivazione") or ""),
                    operatore=_operatore(),
                )
            except KeyError as exc:
                return jsonify({"ok": False, "message": str(exc)}), 404
            except PermissionError as exc:
                return jsonify({"ok": False, "message": str(exc)}), 403
            except ValueError as exc:
                return jsonify({"ok": False, "message": str(exc)}), 400
            except Exception as exc:
                app.logger.exception("Errore revoca barriera lead %s: %s", lead_id, exc)
                return jsonify({"ok": False, "message": f"Barriera informativa non revocata: {exc}"}), 200
            audit("crm.barriera_informativa_revocata", "crm_lead", lead_id, dettagli=f"barriera={stato.get('id')}")
            return jsonify({"ok": True, "message": "Barriera informativa revocata con motivazione.", "messaggio": "Barriera informativa revocata con motivazione.", "stato": stato})
