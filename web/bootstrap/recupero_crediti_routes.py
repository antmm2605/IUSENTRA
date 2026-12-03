"""Rotte del recupero crediti in serie (pagina /recupero-crediti).

Lettura con ``fascicoli.leggi``, scrittura con ``fascicoli.scrivi``. Logica in
``web.services.recupero_crediti_runtime`` e nel dominio ``pct.recupero_crediti``.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from flask import Flask, g, jsonify, request

from web.blueprints.react_shell import render_react_shell_response


def _oggi() -> date:
    return datetime.now(ZoneInfo("Europe/Rome")).date()


def register_recupero_crediti_routes(app: Flask, core: dict[str, Any]) -> None:
    get_config_studio = core["get_config_studio"]
    get_fascicoli = core["get_fascicoli"]
    get_clienti = core["get_clienti"]
    get_scadenziario = core["get_scadenziario"]
    audit = core["audit"]

    def _puo(permesso: str) -> bool:
        utente = g.get("utente_corrente")
        try:
            return bool(utente and utente.ha_permesso(permesso))
        except Exception:
            return False

    def _archivio():
        from pct.recupero_crediti.archivio import ArchivioRecupero

        return ArchivioRecupero.accanto_a(get_config_studio().percorso)

    def _conta(posizione):
        from web.services.recupero_crediti_runtime import conteggio_posizione

        return conteggio_posizione(posizione, _oggi(),
                                   app.config.get("NORMATIVE_TABLES_DB", "./intelligence/tabelle_normative.json"))

    def _ids() -> list[str]:
        dati = request.get_json(silent=True) or {}
        ids = dati.get("ids") if isinstance(dati.get("ids"), list) else []
        return [str(i) for i in ids][:500]

    @app.route("/recupero-crediti")
    def recupero_crediti_pagina():
        return render_react_shell_response("recupero-crediti")

    @app.route("/api/v1/ui/recupero-crediti")
    def recupero_crediti_payload():
        from pct.recupero_crediti.modello import STATI
        from pct.recupero_crediti.stati import PASSAGGI
        from web.services.recupero_crediti_runtime import MODELLI_ATTO, riepilogo

        if not _puo("fascicoli.leggi"):
            return jsonify({"ok": False, "message": "Permesso insufficiente."}), 403
        posizioni = _archivio().tutte()
        return jsonify({
            "ok": True, "puoModificare": _puo("fascicoli.scrivi"), "riepilogo": riepilogo(posizioni),
            "posizioni": [p.to_dict() for p in posizioni],
            "stati": [{"value": k, "label": v} for k, v in STATI.items()], "passaggi": PASSAGGI,
            "atti": [{"value": k, "label": v[1]} for k, v in MODELLI_ATTO.items()],
            "creditori": [{"value": c.id, "label": c.nome_completo} for c in get_clienti().tutti()[:2000]],
        })

    @app.route("/api/v1/ui/recupero-crediti/<pid>/conteggio")
    def recupero_crediti_conteggio(pid: str):
        if not _puo("fascicoli.leggi"):
            return jsonify({"ok": False, "message": "Permesso insufficiente."}), 403
        posizione = _archivio().get(pid)
        if posizione is None:
            return jsonify({"ok": False, "message": "Posizione non trovata."}), 404
        try:
            return jsonify({"ok": True, **_conta(posizione)})
        except ValueError as exc:
            return jsonify({"ok": False, "message": str(exc)}), 400

    @app.route("/recupero-crediti/importa", methods=["POST"])
    def recupero_crediti_importa():
        from pct.recupero_crediti.importazione import leggi_csv
        from web.services.recupero_crediti_runtime import importa

        if not _puo("fascicoli.scrivi"):
            return jsonify({"ok": False, "message": "Permesso insufficiente."}), 403
        creditore_id = str(request.form.get("creditore_id") or "").strip()
        cliente = get_clienti().get(creditore_id) if creditore_id else None
        if cliente is None:
            return jsonify({"ok": False, "message": "Scegli il creditore fra i clienti dello studio."}), 400
        upload = request.files.get("file")
        if upload is None:
            return jsonify({"ok": False, "message": "Carica il file CSV con l'elenco dei debitori."}), 400
        contenuto = upload.read(5 * 1024 * 1024 + 1)
        if len(contenuto) > 5 * 1024 * 1024:
            return jsonify({"ok": False, "message": "Il file supera 5 MB: dividilo in più lotti."}), 400
        lotto = str(request.form.get("lotto") or "").strip()[:80] or f"Lotto del {_oggi().strftime('%d/%m/%Y')}"
        posizioni, errori = leggi_csv(contenuto, creditore_id=cliente.id, creditore=cliente.nome_completo, lotto=lotto)
        esito = importa(_archivio(), posizioni) if posizioni else {"importate": 0, "gia_presenti": 0, "ids": []}
        audit("recupero_crediti.importato", "recupero_crediti", lotto, dettagli=f"importate={esito['importate']} errori={len(errori)}")
        messaggio = f"{esito['importate']} posizioni importate" + (f", {esito['gia_presenti']} già presenti" if esito["gia_presenti"] else "") \
            + (f", {len(errori)} righe da correggere" if errori else "") + "."
        return jsonify({"ok": bool(posizioni), "message": messaggio, "errori": errori[:50], **esito}), 200 if posizioni else 400

    @app.route("/recupero-crediti/fascicoli", methods=["POST"])
    def recupero_crediti_fascicoli():
        from web.services.recupero_crediti_runtime import apri_fascicoli, nuovo_fascicolo_recupero

        if not _puo("fascicoli.scrivi"):
            return jsonify({"ok": False, "message": "Permesso insufficiente."}), 403

        aperti = apri_fascicoli(_archivio(), _ids(), nuovo_fascicolo=lambda posizione: nuovo_fascicolo_recupero(
            get_fascicoli(), posizione,
        ))
        audit("recupero_crediti.fascicoli", "recupero_crediti", "lotto", dettagli=f"aperti={aperti}")
        return jsonify({"ok": True, "message": f"{aperti} fascicoli aperti." if aperti else "Nessun fascicolo da aprire.", "aperti": aperti})

    @app.route("/recupero-crediti/atti", methods=["POST"])
    def recupero_crediti_atti():
        from web.services.recupero_crediti_runtime import prepara_bozze_recupero

        if not _puo("fascicoli.scrivi"):
            return jsonify({"ok": False, "message": "Permesso insufficiente."}), 403
        tipo = str((request.get_json(silent=True) or {}).get("tipo") or "")

        try:
            esito = prepara_bozze_recupero(_archivio(), _ids(), tipo, oggi=_oggi(), conta=_conta,
                                          get_fascicoli=get_fascicoli, get_clienti=get_clienti,
                                          utente=g.get("utente_corrente"))
        except ValueError as exc:
            return jsonify({"ok": False, "message": str(exc)}), 400
        audit("recupero_crediti.atti", "recupero_crediti", tipo, dettagli=f"create={esito['create']}")
        messaggio = f"{esito['create']} bozze create nei fascicoli: rileggile nell'editor prima di firmarle." + (
            f" {len(esito['saltate'])} posizioni saltate." if esito["saltate"] else "")
        return jsonify({"ok": True, "message": messaggio, **esito})

    @app.route("/recupero-crediti/avanza", methods=["POST"])
    def recupero_crediti_avanza():
        from web.services.recupero_crediti_runtime import avanza, crea_scadenza_recupero

        if not _puo("fascicoli.scrivi"):
            return jsonify({"ok": False, "message": "Permesso insufficiente."}), 403
        dati = request.get_json(silent=True) or {}
        try:
            data_evento = date.fromisoformat(str(dati.get("data") or ""))
        except ValueError:
            return jsonify({"ok": False, "message": "Indica la data dell'evento."}), 400
        if data_evento > _oggi():
            return jsonify({"ok": False, "message": "La data dell'evento non può essere futura."}), 400
        utente = g.get("utente_corrente")

        try:
            esito = avanza(_archivio(), _ids(), str(dati.get("stato") or ""), data_evento, nota=str(dati.get("nota") or "")[:300],
                           utente=str(getattr(utente, "username", "") or ""), crea_scadenza=lambda posizione, termine: crea_scadenza_recupero(
                               get_scadenziario(), posizione, termine, data_evento, str(getattr(utente, "id", "") or ""),
                           ))
        except ValueError as exc:
            return jsonify({"ok": False, "message": str(exc)}), 400
        audit("recupero_crediti.avanzamento", "recupero_crediti", str(dati.get("stato") or ""), dettagli=f"aggiornate={esito['aggiornate']}")
        messaggio = f"{esito['aggiornate']} posizioni aggiornate, {esito['scadenze']} scadenze create." + (
            f" {len(esito['rifiutate'])} non spostate." if esito["rifiutate"] else "")
        return jsonify({"ok": True, "message": messaggio, **esito})
