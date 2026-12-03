"""Rotte della contabilità di studio: riepilogo annuale per cassa e registro delle fatture emesse.

Solo lettura (permesso ``fatturazione.leggi``). Logica in ``pct.contabilita``; base normativa nei moduli.
"""

from __future__ import annotations

from typing import Any

from flask import Flask, Response, g, jsonify, request


def _anno(valore: Any) -> int:
    from datetime import datetime
    from zoneinfo import ZoneInfo

    try:
        return int(str(valore or "").strip())
    except ValueError:
        return datetime.now(ZoneInfo("Europe/Rome")).year


def register_contabilita_routes(app: Flask, core: dict[str, Any]) -> None:
    get_fatturazione = core["get_fatturazione"]
    audit = core["audit"]

    def _puo_leggere() -> bool:
        utente = g.get("utente_corrente")
        try:
            return bool(utente and utente.ha_permesso("fatturazione.leggi"))
        except Exception:
            return False

    @app.route("/api/v1/ui/prima-nota/riepilogo")
    def contabilita_riepilogo():
        from web.services.contabilita_studio import riepilogo_studio

        if not _puo_leggere():
            return jsonify({"ok": False, "message": "Permesso insufficiente."}), 403
        anno = _anno(request.args.get("anno"))
        try:
            esito = riepilogo_studio(core, anno,
                                     startup=str(request.args.get("startup") or "") == "1",
                                     periodicita=str(request.args.get("periodicita") or "trimestrale"))
            return jsonify({"ok": True, **esito})
        except ValueError as exc:
            return jsonify({"ok": False, "message": str(exc)}), 400
        except Exception as exc:
            app.logger.exception("Errore riepilogo contabile: %s", exc)
            return jsonify({"ok": False, "message": "Riepilogo non disponibile. Riprova il caricamento."}), 503

    @app.route("/prima-nota/registro-iva.csv")
    def contabilita_registro_iva_csv():
        from pct.contabilita.registro_iva import csv_registro, registro_fatture_emesse

        if not _puo_leggere():
            return jsonify({"ok": False, "message": "Permesso insufficiente."}), 403
        anno = _anno(request.args.get("anno"))
        registro = registro_fatture_emesse(get_fatturazione(), anno,
                                           periodicita=str(request.args.get("periodicita") or "trimestrale"))
        audit("contabilita.registro_iva_export", "prima_nota", str(anno), dettagli="registro fatture emesse")
        return Response(csv_registro(registro), mimetype="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f"attachment; filename=registro-fatture-emesse-{anno}.csv"})
