"""Portali telematici acquisition routes extracted from web.app."""

from __future__ import annotations

from collections.abc import Callable
import re
from typing import Any

from flask import Flask, flash, jsonify, redirect, request, url_for
from web.blueprints.react_shell import render_react_shell_response


def register_portali_acquisizione_routes(
    app: Flask,
    *,
    get_fascicoli: Callable[[], object],
    _spec_portale_acquisizione: Callable[[str], dict[str, Any]],
    _pdp_penale_workspace_url_for_fascicolo: Callable[[str], str],
    _build_access_status_payload: Callable[[str], dict[str, Any]],
    _search_fascicoli_portale_server: Callable[[str, dict[str, Any]], Any],
    _annotate_portale_search_rows: Callable[[str, list[dict[str, Any]]], list[dict[str, Any]]],
    _preview_documenti_portale_server: Callable[[str, dict[str, Any]], list[dict[str, Any]]],
    _build_portale_preview: Callable[[str, dict[str, Any], list[dict[str, Any]]], dict[str, Any]],
    _coerce_import_options: Callable[[dict[str, Any]], dict[str, Any]],
    _coerce_mapping: Callable[[dict[str, Any]], dict[str, Any]],
    _analyze_portale_import: Callable[[str, dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]], dict[str, Any]],
    _normalize_authorized_portale_payload: Callable[[str, dict[str, Any]], dict[str, Any]],
    _importa_o_collega_fascicolo_portale: Callable[..., dict[str, Any]],
    _importa_file_assistiti_portale: Callable[[str, dict[str, Any]], dict[str, Any]],
    _portal_assistant_start: Callable[[str, dict[str, Any]], dict[str, Any]],
    _portal_assistant_open: Callable[[str, str], dict[str, Any]],
    _portal_assistant_watch_downloads: Callable[[str, str], dict[str, Any]],
    _portal_assistant_status: Callable[[str, str], dict[str, Any]],
    _portal_assistant_collect: Callable[[str, str, dict[str, Any]], dict[str, Any]],
    _portal_assistant_close: Callable[..., dict[str, Any]],
    _deposito_precheck_assistito: Callable[[str, dict[str, Any]], dict[str, Any]],
    _deposito_prepara_assistito: Callable[[str, dict[str, Any]], dict[str, Any]],
    _deposito_assistant_start: Callable[[str, dict[str, Any]], dict[str, Any]],
    _deposito_importa_ricevute_assistito: Callable[[str, dict[str, Any]], dict[str, Any]],
    _deposito_finalizza_assistito: Callable[[str, dict[str, Any]], dict[str, Any]],
) -> None:
    """Register guided acquisition routes for PST, PDP, PAT, and PTT."""


    def _portale_public_error(portale: str, operation: str) -> str:
        key = str(portale or "").strip().lower()
        if operation == "search" and key == "pat":
            return "Portale dell'Avvocato non disponibile. Verifica l'accesso ufficiale e riprova."
        if operation == "search" and key == "ptt":
            return "PTT / SIGIT non disponibile tramite Telecontenzioso. Verifica l'accesso ufficiale e riprova."
        if operation == "search" and key == "pst":
            return "Ricerca PST non completata: verifica il sotto-procedimento o riprova dal Local Signer del browser."
        if operation == "preview":
            return "Anteprima non completata tramite Local Signer del browser. Verifica selezione e sessione ufficiale."
        if operation in {"import", "import_payload", "import_file"}:
            return "Importazione non completata: non sono arrivati file reali, oppure sono presenti solo catalogo o metadati."
        if operation == "assistant_start" and key == "pst":
            return "PST usa il canale diretto interno: apri la ricerca guidata PST dallo stesso fascicolo."
        if operation.startswith("assistant"):
            return "Sessione assistita del portale non completata. Verifica l'accesso ufficiale e riprova."
        if operation.startswith("deposito"):
            return "Deposito assistito non completato. Verifica ricevute, documenti e sessione ufficiale."
        if operation == "status":
            return "Stato del portale non disponibile. Riprova tra poco."
        if operation == "analyze":
            return "Analisi importazione non completata. Verifica selezione e anteprima."
        return "Operazione non completata. Verifica i dati e riprova."


    def _normalise_document_match(value: Any) -> str:
        raw = str(value or "").strip().lower()
        if raw.endswith(".pdf.p7m"):
            raw = raw[:-4]
        elif raw.endswith(".p7m") and ".pdf" not in raw:
            raw = raw[:-4]
        return re.sub(r"[^a-z0-9]+", "", raw)

    def _target_document_from_payload(payload: dict[str, Any] | None) -> dict[str, Any]:
        body = payload if isinstance(payload, dict) else {}
        target = body.get("target_document") if isinstance(body.get("target_document"), dict) else {}
        return {
            "singleDocument": bool(target.get("singleDocument") or target.get("single_document")),
            "documento": str(target.get("documento") or target.get("nome") or target.get("documento_portale") or "").strip(),
            "idDocumento": str(target.get("idDocumento") or target.get("id_documento") or "").strip(),
            "hash": str(target.get("hash") or target.get("sha256") or "").strip().lower(),
            "pecId": str(target.get("pecId") or target.get("pec_id") or "").strip(),
            "tipoDocumento": str(target.get("tipoDocumento") or target.get("tipo_documento") or "").strip(),
        }

    def _coerce_request_mapping(data: dict[str, Any]) -> dict[str, str]:
        mapping_raw = dict(data.get("mapping") or {})
        fallback_target = str(
            data.get("target_fascicolo_id")
            or data.get("fascicolo_locale_id")
            or data.get("fascicolo_id")
            or data.get("id_fasc")
            or ""
        ).strip()
        if fallback_target and not str(mapping_raw.get("target_fascicolo_id") or "").strip():
            mapping_raw["target_fascicolo_id"] = fallback_target
        if str(mapping_raw.get("target_fascicolo_id") or "").strip():
            requested_mode = str(mapping_raw.get("mode") or "").strip()
            if not requested_mode or requested_mode == "create_new":
                mapping_raw["mode"] = "update_existing"
        return _coerce_mapping(mapping_raw)

    def _filter_target_document_rows(documenti: list[dict[str, Any]], target: dict[str, Any]) -> list[dict[str, Any]]:
        if not target.get("singleDocument"):
            return documenti
        name_key = _normalise_document_match(target.get("documento"))
        id_key = str(target.get("idDocumento") or "").strip()
        sha_key = str(target.get("hash") or "").strip().lower()
        type_key = _normalise_document_match(target.get("tipoDocumento"))
        # Prima della consultazione la PEC non conosce ancora l'ID ministeriale.
        # Senza un locator concreto il catalogo PST deve restare disponibile.
        if not any((name_key, id_key, sha_key, type_key)):
            return documenti
        filtered = []
        for row in documenti:
            if not isinstance(row, dict):
                continue
            row_names = {
                _normalise_document_match(row.get("nome")),
                _normalise_document_match(row.get("nome_documento")),
                _normalise_document_match(row.get("filename")),
                _normalise_document_match(row.get("name")),
            }
            row_ids = {
                str(row.get("id_documento") or "").strip(),
                str(row.get("id_documento_portale") or "").strip(),
                str(row.get("id_cat") or "").strip(),
                str(row.get("id_repeatto") or "").strip(),
                str(row.get("msg_id") or "").strip(),
            }
            row_hash = str(row.get("sha256") or row.get("hash_sha256") or "").strip().lower()
            row_type = _normalise_document_match(
                " ".join(
                    str(row.get(key) or "")
                    for key in ("tipo_atto", "tipo", "descrizione", "oggetto", "nome", "nome_documento")
                )
            )
            if id_key:
                if id_key in row_ids:
                    filtered.append(row)
                continue
            if (
                (name_key and name_key in row_names)
                or (sha_key and sha_key == row_hash)
                or (type_key and type_key in row_type)
            ):
                filtered.append(row)
        # Un hint semantico non deve rendere vuota la consultazione se il PST usa
        # una descrizione diversa. La UI imporrà comunque un solo documento.
        return filtered if id_key else filtered or documenti

    def _coerce_targeted_import_options(data: dict[str, Any], *, portale: str) -> dict[str, bool]:
        options = _coerce_import_options(dict(data.get("options") or {}), portale=portale)
        target = _target_document_from_payload(data)
        if portale == "pst" and target.get("singleDocument"):
            options.update(
                {
                    "scarica_originale_portale": True,
                    "mantieni_albero_originale": False,
                    "importa_documenti": True,
                    "importa_eventi": False,
                    "importa_scadenze": False,
                    "importa_parti": False,
                }
            )
        return options

    @app.route("/portali/<portale>/acquisizione", methods=["GET"])
    def portale_acquisizione_wizard(portale: str):
        try:
            _spec_portale_acquisizione(portale)
        except KeyError:
            flash("Portale non supportato.", "warning")
            return redirect(url_for("dashboard"))
        # Acquisizione guidata: pagina React (TelematicoSurfacePage / PdpPenalePage); dati da /api/portali/<portale>/acquisizione.
        return render_react_shell_response(f"portali/{portale}/acquisizione")

    def _apri_acquisizione(portale: str):
        query = request.args.to_dict(flat=False)
        for riservato in ("portale", "_anchor", "_external", "_method", "_scheme"):
            query.pop(riservato, None)
        return redirect(url_for("portale_acquisizione_wizard", portale=portale, **query))

    @app.route("/polisWeb/acquisizione", methods=["GET"])
    def polisweb_acquisizione_redirect():
        return _apri_acquisizione("pst")

    @app.route("/pdp/acquisizione", methods=["GET"])
    def pdp_acquisizione_redirect():
        return _apri_acquisizione("pdp")

    @app.route("/pat/acquisizione", methods=["GET"])
    def pat_acquisizione_redirect():
        return _apri_acquisizione("pat")

    @app.route("/sigit/acquisizione", methods=["GET"])
    def sigit_acquisizione_redirect():
        return _apri_acquisizione("ptt")

    @app.route("/api/portali/<portale>/acquisizione/status", methods=["GET"])
    def api_portale_acquisizione_status(portale: str):
        try:
            return jsonify({"ok": True, "status": _build_access_status_payload(portale)})
        except Exception as e:
            app.logger.exception("Errore api_portale_acquisizione_status(%s): %s", portale, e)
            return jsonify({"ok": False, "errore": _portale_public_error(portale, "status"), "status": {}}), 200

    @app.route("/api/portali/<portale>/acquisizione/search", methods=["POST"])
    def api_portale_acquisizione_search(portale: str):
        try:
            _spec_portale_acquisizione(portale)
            data = request.get_json(silent=True) or {}
            search_result = _search_fascicoli_portale_server(portale, data)
            if isinstance(search_result, dict):
                risultati = search_result.get("results") or search_result.get("fascicoli") or []
                pst_session = search_result.get("pst_session") or data.get("pst_session") or {}
            else:
                risultati = search_result
                pst_session = data.get("pst_session") or {}
            return jsonify({"ok": True, "results": risultati, "pst_session": pst_session})
        except Exception as e:
            app.logger.exception("Errore api_portale_acquisizione_search(%s): %s", portale, e)
            detail = str(e).strip()
            public_error = (
                detail
                if "portale ufficiale assistito" in detail.lower()
                else _portale_public_error(portale, "search")
            )
            return jsonify({"ok": False, "errore": public_error, "results": []}), 200

    @app.route("/api/portali/<portale>/acquisizione/local-matches", methods=["POST"])
    def api_portale_acquisizione_local_matches(portale: str):
        try:
            _spec_portale_acquisizione(portale)
            data = request.get_json(silent=True) or {}
            raw_results = data.get("results")
            if not isinstance(raw_results, list):
                selection = data.get("selection")
                raw_results = [selection] if isinstance(selection, dict) else []
            rows = [dict(item) for item in raw_results if isinstance(item, dict)]
            return jsonify({"ok": True, "results": _annotate_portale_search_rows(portale, rows)})
        except Exception as e:
            app.logger.exception("Errore api_portale_acquisizione_local_matches(%s): %s", portale, e)
            return jsonify({"ok": False, "errore": _portale_public_error(portale, "search"), "results": []}), 200

    def _riscontro_pst_assistito(data: dict, selection: dict, documenti: list) -> dict:
        from types import SimpleNamespace
        from flask import g
        from lex.fascicolo_accesso import fascicoli_per_riferimento
        from pct.pec_case_identity import _case_role, chiave_ufficio_giudiziario, ufficio_giudiziario_corrisponde
        from pct.polisWeb import chiave_registro_polisweb
        from web.helpers import get_clienti
        from web.services.clienti_visibilita import loader_clienti_visibili
        from web.services.polisweb_fascicolo_sync import (
            _riscontro_cliente_registro, deposito_documento_pst_discordante, metadati_documento_pst_discordanti,
        )

        utente = g.get("utente_corrente")
        if not utente or not utente.ha_permesso("fascicoli.leggi"):
            return {}
        fid = str(data.get("verifica_fascicolo_id") or "").strip()
        fascicoli = fascicoli_per_riferimento(get_fascicoli(), "", fid)
        if len(fascicoli) != 1:
            return {}
        fascicolo = fascicoli[0]
        risposta = selection.get("payload")
        if not isinstance(risposta, dict):
            return {}
        ruolo = _case_role(SimpleNamespace(
            numero_rg=risposta.get("numero_rg") or risposta.get("numero"),
            anno_rg=risposta.get("anno_rg") or risposta.get("anno"),
        ))
        codice = str(risposta.get("codice_ufficio") or risposta.get("ufficio_codice") or "").strip()
        nome = risposta.get("nome_ufficio") or risposta.get("ufficio_nome")
        codice_locale = str(fascicolo.codice_ufficio_portale or "").strip()
        nome_locale = chiave_ufficio_giudiziario(fascicolo.tribunale)
        nome_remoto = chiave_ufficio_giudiziario(nome)
        tipi_ufficio = {"tribunale", "corte", "giudice", "procura", "tar"}
        discordanza_ufficio = (
            tipi_ufficio.intersection(nome_locale) and tipi_ufficio.intersection(nome_remoto)
            and nome_locale != nome_remoto
        )
        stesso_ufficio = (
            codice == codice_locale and not discordanza_ufficio if codice_locale
            else ufficio_giudiziario_corrisponde(fascicolo.tribunale, nome)
        )
        registro = chiave_registro_polisweb(fascicolo.registro_portale or fascicolo.tipo_registro)
        registro_risposta = chiave_registro_polisweb(
            risposta.get("registro_risposta") or risposta.get("registro_portale") or risposta.get("tipo_registro")
        )
        identificativi = (
            ("id_fascicolo", fascicolo.id_fascicolo_portale), ("id_dfa", fascicolo.id_dfa),
            ("sub_procedimento", fascicolo.sub_procedimento),
        )
        if (not ruolo or ruolo != _case_role(fascicolo) or not stesso_ufficio
                or (registro and registro != registro_risposta)
                or any(valore and str(risposta.get(campo) or "").strip() != valore for campo, valore in identificativi)):
            return {}
        dettaglio = risposta.get("parti_dettaglio")
        nomi = risposta.get("parti")
        cliente = None
        if fascicolo.id_cliente and utente.ha_permesso("clienti.leggi"):
            cliente = loader_clienti_visibili(get_clienti)().get(fascicolo.id_cliente)
        parte = _riscontro_cliente_registro(SimpleNamespace(
            parti_dettaglio=[row for row in dettaglio if isinstance(row, dict)] if isinstance(dettaglio, list) else [],
            parti=[row for row in nomi if isinstance(row, str)] if isinstance(nomi, list) else [],
        ), fascicolo, cliente)
        id_doc = _target_document_from_payload(data)["idDocumento"]
        id_archivio = str(data.get("verifica_documento_archiviato") or "").strip()
        impronta = str(data.get("verifica_impronta_documento") or "").strip().lower()
        if impronta:
            if not id_archivio or not re.fullmatch(r"[a-f0-9]{64}", impronta):
                return {}
        archivio = next((
            doc for doc in fascicolo.documenti if id_archivio and str(doc.id) == id_archivio
            and not doc.eliminato_il and id_doc and str(doc.id_documento_portale or "").strip() == id_doc
        ), None)
        campi = (
            "id_documento_portale", "id_documento", "nome", "nome_documento", "filename",
            "tipo_atto", "tipo", "data_deposito", "dataDeposito",
            "numero_fascicolo", "numeroFascicolo", "anno_fascicolo", "annoFascicolo",
            "id_cat", "id_repeatto", "id_reperto", "msg_id", "numero_documento",
            "id_doc_mittente", "id_deposito_esterno", "id_deposito", "id_deposito_pct",
            "id_documento_padre", "parent_id_documento", "parent_nome", "is_allegato",
        )
        # L’anteprima normale unisce le righe locali: qui contano solo
        # quelle ricevute dal catalogo consultato con Local Signer.
        righe = [
            row for row in documenti if parte != "discordante" and isinstance(row, dict) and id_doc
            and str(row.get("id_documento_portale") or row.get("id_documento") or "").strip() == id_doc
        ]
        deposito_discordante = len(righe) == 1 and deposito_documento_pst_discordante(fascicolo, id_doc, righe[0])
        discordanza = deposito_discordante or (len(righe) == 1 and metadati_documento_pst_discordanti(
            righe[0], numero=ruolo[0], anno=ruolo[1], registro=registro_risposta,
            sub_procedimento=risposta.get("sub_procedimento"),
        ))
        return {
            "procedimento": {
                "numero": ruolo[0],
                "anno": ruolo[1],
                "ufficio": str(nome or "").strip(),
                "codice_ufficio": codice,
                "registro": str(risposta.get("registro_risposta") or risposta.get("registro_portale")
                                or risposta.get("tipo_registro") or "").strip(),
                "sub_procedimento": str(risposta.get("sub_procedimento") or "").strip(),
            },
            "cliente": parte,
            "metadati_documento_discordanti": discordanza,
            "deposito_documento_discordante": deposito_discordante,
            **({"download_archivio": url_for(
                "visualizza_documento", id_fasc=fascicolo.id, id_doc=archivio.id, download="1",
                **({"impronta": impronta} if impronta else {}),
            )} if archivio is not None and len(righe) == 1 and not discordanza else {}),
            **({"confronta_p7m": url_for(
                "confronta_documento_p7m", id_fasc=fascicolo.id, id_doc=archivio.id,
                impronta=impronta, id_documento_portale=id_doc,
            )} if archivio is not None and len(righe) == 1 and not discordanza and impronta else {}),
            "documenti": [{campo: row[campo] for campo in campi if campo in row} for row in righe],
        }


    @app.route("/api/portali/<portale>/acquisizione/preview", methods=["POST"])
    def api_portale_acquisizione_preview(portale: str):
        try:
            _spec_portale_acquisizione(portale)
            data = request.get_json(silent=True) or {}
            selection = dict(data.get("selection") or {})
            if not selection:
                raise ValueError("Fascicolo non selezionato.")
            if isinstance(data.get("pst_session"), dict):
                selection["pst_session"] = data.get("pst_session")
            if isinstance(data.get("snapshot"), dict):
                selection["snapshot"] = data.get("snapshot")
            documenti = data.get("documenti")
            if not isinstance(documenti, list):
                documenti = _preview_documenti_portale_server(portale, selection)
            riscontro = (
                _riscontro_pst_assistito(data, selection, documenti)
                if portale == "pst" and data.get("verifica_fascicolo_id") and isinstance(data.get("documenti"), list)
                else None
            )
            documenti = _filter_target_document_rows(documenti, _target_document_from_payload(data))
            preview = _build_portale_preview(portale, selection, documenti)
            if riscontro is not None:
                preview["riscontro_pst"] = riscontro
            return jsonify({"ok": True, "preview": preview, "pst_session": data.get("pst_session") or {}})
        except Exception as e:
            app.logger.exception("Errore api_portale_acquisizione_preview(%s): %s", portale, e)
            return jsonify({"ok": False, "errore": _portale_public_error(portale, "preview"), "preview": {}}), 200

    @app.route("/api/portali/<portale>/acquisizione/analyze", methods=["POST"])
    def api_portale_acquisizione_analyze(portale: str):
        try:
            _spec_portale_acquisizione(portale)
            data = request.get_json(silent=True) or {}
            selection = dict(data.get("selection") or {})
            preview = dict(data.get("preview") or {})
            if not selection or not preview:
                raise ValueError("Selezione o anteprima mancanti.")
            options = _coerce_targeted_import_options(data, portale=portale)
            mapping = _coerce_request_mapping(data)
            analysis = _analyze_portale_import(portale, selection, preview, options, mapping)
            return jsonify({"ok": True, "analysis": analysis})
        except Exception as e:
            app.logger.exception("Errore api_portale_acquisizione_analyze(%s): %s", portale, e)
            return jsonify({"ok": False, "errore": _portale_public_error(portale, "analyze"), "analysis": {}}), 200

    @app.route("/api/portali/<portale>/acquisizione/import", methods=["POST"])
    def api_portale_acquisizione_import(portale: str):
        try:
            _spec_portale_acquisizione(portale)
            data = request.get_json(silent=True) or {}
            selection = dict(data.get("selection") or {})
            preview = dict(data.get("preview") or {})
            if not selection or not preview:
                raise ValueError("Selezione o anteprima mancanti.")
            options = _coerce_targeted_import_options(data, portale=portale)
            mapping = _coerce_request_mapping(data)
            downloaded_files_raw = data.get("downloaded_files")
            downloaded_files = downloaded_files_raw if isinstance(downloaded_files_raw, list) else []
            result = _importa_o_collega_fascicolo_portale(
                portale,
                selection,
                preview,
                options,
                mapping,
                downloaded_files=downloaded_files,
                target_document=_target_document_from_payload(data),
            )
            return jsonify({"ok": True, "result": result, "pst_session": data.get("pst_session") or {}, **result})
        except Exception as e:
            app.logger.exception("Errore api_portale_acquisizione_import(%s): %s", portale, e)
            detail = str(e).strip()
            public_error = (
                detail
                if detail.startswith("Importazione ") and " bloccata" in detail
                else _portale_public_error(portale, "import")
            )
            return jsonify({"ok": False, "errore": public_error}), 200

    @app.route("/api/portali/<portale>/acquisizione/importa-payload", methods=["POST"])
    def api_portale_acquisizione_importa_payload(portale: str):
        try:
            _spec_portale_acquisizione(portale)
            data = request.get_json(silent=True) or {}
            raw_payload = data.get("payload") or data.get("raw_payload") or data
            normalized = _normalize_authorized_portale_payload(portale, dict(raw_payload or {}))
            selection = dict(normalized.get("selection") or {})
            preview = dict(normalized.get("preview") or {})
            if not selection or not preview:
                raise ValueError("Payload autorizzato non riconoscibile.")
            options = _coerce_targeted_import_options(data, portale=portale)
            mapping = _coerce_request_mapping(data)
            downloaded_files_raw = data.get("downloaded_files")
            downloaded_files = downloaded_files_raw if isinstance(downloaded_files_raw, list) else []
            result = _importa_o_collega_fascicolo_portale(
                portale,
                selection,
                preview,
                options,
                mapping,
                downloaded_files=downloaded_files,
                target_document=_target_document_from_payload(data),
            )
            return jsonify({"ok": True, "normalized": normalized, "result": result, **result})
        except Exception as e:
            app.logger.exception("Errore api_portale_acquisizione_importa_payload(%s): %s", portale, e)
            return jsonify({"ok": False, "errore": _portale_public_error(portale, "import_payload")}), 200

    @app.route("/api/portali/<portale>/acquisizione/importa-file", methods=["POST"])
    def api_portale_acquisizione_importa_file(portale: str):
        try:
            _spec_portale_acquisizione(portale)
            data = request.get_json(silent=True) or {}
            data["options"] = _coerce_targeted_import_options(data, portale=portale)
            result = _importa_file_assistiti_portale(portale, data)
            return jsonify({"ok": True, "result": result, **result})
        except Exception as e:
            app.logger.exception("Errore api_portale_acquisizione_importa_file(%s): %s", portale, e)
            return jsonify({"ok": False, "errore": _portale_public_error(portale, "import_file")}), 200

    @app.route("/api/portali/<portale>/assistant/start", methods=["POST"])
    def api_portale_assistant_start(portale: str):
        try:
            data = request.get_json(silent=True) or {}
            result = _portal_assistant_start(portale, data)
            return jsonify({"ok": True, **result})
        except Exception as e:
            app.logger.exception("Errore api_portale_assistant_start(%s): %s", portale, e)
            return jsonify({"ok": False, "errore": _portale_public_error(portale, "assistant_start")}), 400

    @app.route("/api/portali/<portale>/assistant/<session_id>/status", methods=["GET"])
    def api_portale_assistant_status(portale: str, session_id: str):
        try:
            result = _portal_assistant_status(portale, session_id)
            return jsonify({"ok": True, **result})
        except Exception as e:
            app.logger.exception("Errore api_portale_assistant_status(%s): %s", portale, e)
            return jsonify({"ok": False, "errore": _portale_public_error(portale, "assistant_status")}), 404

    @app.route("/api/portali/<portale>/assistant/<session_id>/open", methods=["POST"])
    def api_portale_assistant_open(portale: str, session_id: str):
        try:
            result = _portal_assistant_open(portale, session_id)
            return jsonify({"ok": True, **result})
        except Exception as e:
            app.logger.exception("Errore api_portale_assistant_open(%s): %s", portale, e)
            return jsonify({"ok": False, "errore": _portale_public_error(portale, "assistant_open")}), 400

    @app.route("/api/portali/<portale>/assistant/<session_id>/watch-downloads", methods=["POST"])
    def api_portale_assistant_watch_downloads(portale: str, session_id: str):
        try:
            result = _portal_assistant_watch_downloads(portale, session_id)
            return jsonify({"ok": True, **result})
        except Exception as e:
            app.logger.exception("Errore api_portale_assistant_watch_downloads(%s): %s", portale, e)
            return jsonify({"ok": False, "errore": _portale_public_error(portale, "assistant_watch")}), 400

    @app.route("/api/portali/<portale>/assistant/<session_id>/collect", methods=["POST"])
    def api_portale_assistant_collect(portale: str, session_id: str):
        try:
            data = request.get_json(silent=True) or {}
            result = _portal_assistant_collect(portale, session_id, data)
            return jsonify({"ok": True, **result})
        except Exception as e:
            app.logger.exception("Errore api_portale_assistant_collect(%s): %s", portale, e)
            return jsonify({"ok": False, "errore": _portale_public_error(portale, "assistant_collect")}), 400

    @app.route("/api/portali/<portale>/assistant/<session_id>/close", methods=["POST"])
    def api_portale_assistant_close(portale: str, session_id: str):
        try:
            result = _portal_assistant_close(portale, session_id, cancel=False)
            return jsonify({"ok": True, **result})
        except Exception as e:
            app.logger.exception("Errore api_portale_assistant_close(%s): %s", portale, e)
            return jsonify({"ok": False, "errore": _portale_public_error(portale, "assistant_close")}), 400

    @app.route("/api/portali/<portale>/assistant/<session_id>/cancel", methods=["POST"])
    def api_portale_assistant_cancel(portale: str, session_id: str):
        try:
            result = _portal_assistant_close(portale, session_id, cancel=True)
            return jsonify({"ok": True, **result})
        except Exception as e:
            app.logger.exception("Errore api_portale_assistant_cancel(%s): %s", portale, e)
            return jsonify({"ok": False, "errore": _portale_public_error(portale, "assistant_cancel")}), 400

    @app.route("/api/portali/<portale>/deposito/precheck", methods=["POST"])
    def api_portale_deposito_precheck(portale: str):
        try:
            data = request.get_json(silent=True) or {}
            result = _deposito_precheck_assistito(portale, data)
            return jsonify(result)
        except Exception as e:
            app.logger.exception("Errore api_portale_deposito_precheck(%s): %s", portale, e)
            return jsonify({"ok": False, "errore": _portale_public_error(portale, "deposito_precheck")}), 400

    @app.route("/api/portali/<portale>/deposito/prepara", methods=["POST"])
    def api_portale_deposito_prepara(portale: str):
        try:
            data = request.get_json(silent=True) or {}
            result = _deposito_prepara_assistito(portale, data)
            return jsonify(result)
        except Exception as e:
            app.logger.exception("Errore api_portale_deposito_prepara(%s): %s", portale, e)
            return jsonify({"ok": False, "errore": _portale_public_error(portale, "deposito_prepara")}), 400

    @app.route("/api/portali/<portale>/deposito/assistant/start", methods=["POST"])
    def api_portale_deposito_assistant_start(portale: str):
        try:
            data = request.get_json(silent=True) or {}
            result = _deposito_assistant_start(portale, data)
            return jsonify({"ok": True, **result})
        except Exception as e:
            app.logger.exception("Errore api_portale_deposito_assistant_start(%s): %s", portale, e)
            return jsonify({"ok": False, "errore": _portale_public_error(portale, "deposito_assistant_start")}), 400

    @app.route("/api/portali/<portale>/deposito/importa-ricevute", methods=["POST"])
    def api_portale_deposito_importa_ricevute(portale: str):
        try:
            data = request.get_json(silent=True) or {}
            result = _deposito_importa_ricevute_assistito(portale, data)
            return jsonify(result)
        except Exception as e:
            app.logger.exception("Errore api_portale_deposito_importa_ricevute(%s): %s", portale, e)
            return jsonify({"ok": False, "errore": _portale_public_error(portale, "deposito_importa_ricevute")}), 400

    @app.route("/api/portali/<portale>/deposito/finalizza", methods=["POST"])
    def api_portale_deposito_finalizza(portale: str):
        try:
            data = request.get_json(silent=True) or {}
            result = _deposito_finalizza_assistito(portale, data)
            return jsonify(result)
        except Exception as e:
            app.logger.exception("Errore api_portale_deposito_finalizza(%s): %s", portale, e)
            return jsonify({"ok": False, "errore": _portale_public_error(portale, "deposito_finalizza")}), 400
