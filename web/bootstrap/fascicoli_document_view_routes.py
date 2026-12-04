"""Rotte di consultazione dei documenti del fascicolo.

Scaricare, visualizzare in anteprima e leggere le firme di un documento sono
una responsabilita' sola — mostrare all'avvocato cio' che il fascicolo gia'
contiene — e stanno qui, separate dal caricamento e dall'import di portale.
Ogni consultazione lascia il suo riscontro nel registro operativo.
"""

from __future__ import annotations

import hashlib
import io
import re
from collections.abc import Callable
from typing import Any

from flask import Flask, abort, flash, g, jsonify, redirect, request, send_file, url_for
from werkzeug.exceptions import HTTPException

from pct.document_crypto import ChiaveDocumentiMancante
from pct.firme_cades import is_signed_container
from web.bootstrap.fascicoli_document_helpers import (
    DOCUMENTO_CIFRATO_SENZA_CHIAVE,
    estrai_pdf_da_raw,
    mobile_pdf_preview_response,
    mobile_rich_preview_response,
    nome_documento_operativo,
    payload_bool,
    percorso_documento_lettura,
    preview_cifrato_senza_chiave_html,
    preview_error_html,
    preview_unavailable_html,
)
from web.services.signed_document_runtime import (
    build_document_signed_snapshot_from_bytes,
    build_document_version_candidates,
)


def register_fascicoli_document_view_routes(
    app: Flask,
    *,
    get_fascicoli: Callable[[], Any],
    get_studio_db: Callable[[str], Any],
    get_practice_engine: Callable[[], Any],
    audit: Callable[..., None],
    decrypt_doc: Callable[[bytes], bytes],
    firma_payload_corrente_o_sibling: Callable[[Any, str, bytes], bytes],
    estrai_contenuto_p7m_per_preview: Callable[[bytes], bytes | None],
    nome_preview_documento: Callable[[str], str],
    mime_preview_documento: Callable[[str, bytes], tuple[str, str] | None],
    payload_preview_da_versioni_documento: Callable[[Any, Any], bytes | None],
    applica_timbro_firma_visibile: Callable[[bytes, list[dict[str, Any]], Any], bytes],
) -> None:
    """Registra scarico, anteprima e informazioni di firma di un documento."""
    def _record_document_operational_audit(
        *,
        fascicolo_id: str,
        document_id: str,
        documento: Any,
        event_type: str,
    ) -> None:
        """Registra un riscontro SQL di consultazione senza fingere prova WORM."""
        try:
            utente = getattr(g, "utente_corrente", None)
            actor = str(
                getattr(utente, "username", "")
                or getattr(utente, "id", "")
                or ""
            ).strip()
            nome = str(getattr(documento, "nome", "") or "Documento del fascicolo").strip()
            action = (
                "download" if event_type == "DOC_DOWNLOADED"
                else "verify_eidas" if event_type == "DOC_EIDAS_CHECKED"
                else "view"
            )
            label = {
                "download": "Documento scaricato",
                "verify_eidas": "Verifica eIDAS richiesta",
                "view": "Documento consultato",
            }[action]
            from pct.practice_engine.inserimento import registra_consultazione_documento

            studio_db = get_studio_db("FASCICOLI_DB")
            if studio_db is None:
                studio_db = get_practice_engine().studio_db
            registra_consultazione_documento(
                studio_db,
                str(fascicolo_id or ""),
                event_type,
                actor=actor,
                message=f"{label}: {nome}",
                payload={
                    "document_id": str(document_id or ""),
                    "document_name": nome,
                    "source_action": action,
                },
            )
        except Exception as exc:
            # Il documento già autorizzato deve restare fruibile anche se il
            # solo registro operativo è temporaneamente indisponibile.
            app.logger.warning(
                "Audit operativo documento non registrato %s/%s: %s",
                fascicolo_id,
                document_id,
                exc,
            )

    def _leggi_documento_con_impronta(percorso, fascicolo, documento, impronta):
        if impronta is None:
            return decrypt_doc(percorso.read_bytes())

        from web.services.clienti_visibilita import cliente_visibile
        from web.services.document_ocr_documento import MAX_DOCUMENTO_BYTES

        if not re.fullmatch(r"[a-f0-9]{64}", impronta):
            abort(400)
        if documento.eliminato_il or (fascicolo.id_cliente and not cliente_visibile(fascicolo.id_cliente)):
            abort(404)
        with percorso.open("rb") as file:
            archiviato = file.read(MAX_DOCUMENTO_BYTES + 1)
        if len(archiviato) > MAX_DOCUMENTO_BYTES:
            abort(413, "Il file supera il limite del lettore interattivo di IUSENTRA.")
        dati = decrypt_doc(archiviato)
        if hashlib.sha256(dati).hexdigest() != impronta:
            abort(409, "La sentenza è cambiata. Riapri la richiesta in Lex.")
        return dati

    @app.post("/fascicoli/<id_fasc>/documenti/<id_doc>/confronta-p7m")
    def confronta_documento_p7m(id_fasc, id_doc):
        from asn1crypto import cms
        from pct.firme_cades import inspect_signed_document_bytes
        from web.services.document_ocr_documento import MAX_DOCUMENTO_BYTES

        utente = getattr(g, "utente_corrente", None)
        if utente is None or not utente.ha_permesso("fascicoli.leggi"):
            abort(403)
        impronta = request.args.get("impronta", "")
        ministeriale = request.args.get("id_documento_portale", "").strip()
        gestore = get_fascicoli()
        fascicolo = gestore.get(id_fasc)
        documento = next((doc for doc in fascicolo.documenti if doc.id == id_doc), None) if fascicolo else None
        if not documento or not ministeriale or documento.id_documento_portale != ministeriale:
            abort(404)
        try:
            percorso = percorso_documento_lettura(gestore, id_fasc, id_doc)
        except (KeyError, FileNotFoundError):
            abort(404)
        pdf = _leggi_documento_con_impronta(percorso, fascicolo, documento, impronta)
        if request.mimetype != "application/pkcs7-mime" or not pdf.startswith(b"%PDF-"):
            abort(415)
        if request.content_length is not None and request.content_length > MAX_DOCUMENTO_BYTES:
            abort(413)
        busta = request.stream.read(MAX_DOCUMENTO_BYTES + 1)
        if len(busta) > MAX_DOCUMENTO_BYTES:
            abort(413)
        try:
            cms_busta = cms.ContentInfo.load(busta, strict=True)
            if cms_busta["content_type"].native != "signed_data":
                abort(422)
            firmatari = len(cms_busta["content"]["signer_infos"])
            esame = inspect_signed_document_bytes(source_name="originale-ministeriale.pdf.p7m", data=busta)
            contenuto = esame.payload_bytes
        except (ValueError, TypeError):
            abort(422)
        if not contenuto or not contenuto.startswith(b"%PDF-"):
            abort(422)
        if not firmatari:
            firma = "assente"
        elif esame.status.signature_verified:
            firma = "integrita_verificata"
        else:
            firma = "non_confermata"
        risposta = jsonify({"ok": True, "identici": pdf == contenuto, "firma_busta": firma})
        risposta.cache_control.no_store = True
        return risposta

    @app.route("/fascicoli/<id_fasc>/documenti/<id_doc>/scarica")
    def scarica_documento(id_fasc, id_doc):
        from web.services.clienti_visibilita import cliente_visibile

        utente = getattr(g, "utente_corrente", None)
        if utente is None or not utente.ha_permesso("fascicoli.leggi"):
            abort(403)
        impronta = request.args.get("impronta")
        gestore_fascicoli = get_fascicoli()
        try:
            fascicolo = gestore_fascicoli.get(id_fasc)
            if fascicolo is None or (fascicolo.id_cliente and not cliente_visibile(fascicolo.id_cliente)):
                abort(404)
            documento = next((doc for doc in fascicolo.documenti if doc.id == id_doc), None)
            if documento is None or documento.eliminato_il:
                abort(404)
            percorso = percorso_documento_lettura(gestore_fascicoli, id_fasc, id_doc)
            data = _leggi_documento_con_impronta(percorso, fascicolo, documento, impronta)
            download_name = nome_documento_operativo(documento, percorso, data)
            _record_document_operational_audit(
                fascicolo_id=id_fasc,
                document_id=id_doc,
                documento=documento,
                event_type="DOC_DOWNLOADED",
            )
            audit("fascicoli.documento.scarica", "fascicolo", id_fasc, dettagli=f"doc {id_doc} — {documento.nome}")
            risposta = send_file(io.BytesIO(data), as_attachment=True, download_name=download_name)
            if impronta is not None:
                risposta.cache_control.no_store = True
            return risposta
        except HTTPException:
            raise
        except ChiaveDocumentiMancante:
            app.logger.error("Documento cifrato senza PCT_DOC_KEY id_fasc=%s id_doc=%s", id_fasc, id_doc)
            flash(f"{DOCUMENTO_CIFRATO_SENZA_CHIAVE}: impossibile scaricare il documento.", "danger")
            return redirect(url_for("dettaglio_fascicolo", id_fasc=id_fasc))
        except Exception as exc:
            app.logger.exception("Errore scarica_documento id_fasc=%s id_doc=%s: %s", id_fasc, id_doc, exc)
            flash("Impossibile scaricare il documento. Verifica il fascicolo e riprova.", "danger")
            return redirect(url_for("dettaglio_fascicolo", id_fasc=id_fasc))

    @app.route("/fascicoli/<id_fasc>/documenti/<id_doc>/versioni/<numero>/scarica")
    def scarica_versione_documento(id_fasc, id_doc, numero):
        from web.services.clienti_visibilita import cliente_visibile
        from web.services.documento_versioni import leggi_versione_documento

        utente = g.get("utente_corrente")
        if not utente or not utente.ha_permesso("fascicoli.leggi"):
            return jsonify(errore="Accesso non consentito."), 403
        gestore = get_fascicoli()
        fascicolo = gestore.get(id_fasc)
        if not fascicolo or (fascicolo.id_cliente and not cliente_visibile(fascicolo.id_cliente)):
            return jsonify(errore="Documento non trovato."), 404
        documento = next((doc for doc in fascicolo.documenti if doc.id == id_doc), None)
        if documento is None:
            return jsonify(errore="Documento non trovato."), 404

        try:
            nome, dati = leggi_versione_documento(gestore, documento, numero, request.args.get("impronta", ""), decrypt_doc)
        except (FileNotFoundError, LookupError) as exc:
            return jsonify(errore=str(exc)), 404
        except ChiaveDocumentiMancante:
            return jsonify(errore="La chiave dell’archivio cifrato non è disponibile."), 503
        except ValueError as exc:
            return jsonify(errore=str(exc)), 409
        except OSError:
            return jsonify(errore="Il file della versione non è leggibile."), 503
        audit("fascicoli.documento.scarica_versione", "fascicolo", id_fasc, dettagli=f"doc {id_doc}, versione {numero}")
        risposta = send_file(io.BytesIO(dati), as_attachment=True, download_name=nome)
        risposta.cache_control.no_store = True
        return risposta

    @app.get("/fascicoli/<id_fasc>/documenti/<id_doc>/allegati-eml/<int:indice>")
    def allegato_eml_fascicolo(id_fasc, id_doc, indice):
        import re

        from pct.email_client import GestioneEmailRicevute
        from web.services.clienti_visibilita import cliente_visibile
        from web.services.document_ocr_documento import MAX_DOCUMENTO_BYTES
        from web.services.react_email_bridge import fascicolo_email_archiviate
        from web.services.signed_attachment_preview import pdf_allegato_email

        utente = g.get("utente_corrente")
        if not utente or not all(utente.ha_permesso(p) for p in ("fascicoli.leggi", "messaggi.leggi")):
            abort(403)
        impronta = request.args.get("impronta", "")
        if not re.fullmatch(r"[a-f0-9]{64}", impronta):
            abort(404)
        gestore = get_fascicoli()
        fascicolo = gestore.get(id_fasc)
        if not fascicolo or (fascicolo.id_cliente and not cliente_visibile(fascicolo.id_cliente)):
            abort(404)
        if not any(str(doc["id"]) == id_doc for doc in fascicolo_email_archiviate(fascicolo)):
            abort(404)
        try:
            percorso = percorso_documento_lettura(gestore, id_fasc, id_doc)
            if percorso.stat().st_size > MAX_DOCUMENTO_BYTES:
                abort(413)
            dati = decrypt_doc(percorso.read_bytes())
        except ChiaveDocumentiMancante:
            abort(503)
        except (ValueError, KeyError, OSError):
            abort(404)
        if len(dati) > MAX_DOCUMENTO_BYTES:
            abort(413)
        allegati = GestioneEmailRicevute._iter_allegati_da_eml(dati)
        if indice >= len(allegati):
            abort(404)
        allegato = allegati[indice]
        if allegato["sha256"] != impronta:
            abort(409)
        nome = re.split(r"[/\\]", allegato["nome"])[-1]
        nome = re.sub(r"[\x00-\x1f\x7f]", "", nome).strip() or f"allegato-{indice + 1}.bin"
        anteprima = pdf_allegato_email(nome, allegato["data"]) if request.args.get("download") != "1" else None
        nome_file, byte_file = anteprima or (nome, allegato["data"])
        risposta = send_file(
            io.BytesIO(byte_file), download_name=nome_file,
            mimetype="application/pdf" if anteprima else "application/octet-stream",
            as_attachment=anteprima is None,
        )
        risposta.cache_control.no_store = True
        risposta.headers["X-Content-Type-Options"] = "nosniff"
        audit("fascicoli.documento.allegato_eml", "fascicolo", id_fasc, dettagli=f"doc {id_doc}, allegato {indice}")
        return risposta

    @app.route("/fascicoli/<id_fasc>/documenti/<id_doc>/visualizza")
    def visualizza_documento(id_fasc, id_doc):
        utente = getattr(g, "utente_corrente", None)
        if utente is None or not utente.ha_permesso("fascicoli.leggi"):
            abort(403)
        gestore_fascicoli = get_fascicoli()
        documento = None
        impronta = request.args.get("impronta")
        try:
            percorso = percorso_documento_lettura(gestore_fascicoli, id_fasc, id_doc)
            fascicolo = gestore_fascicoli.get(id_fasc)
            documento = next(doc for doc in fascicolo.documenti if doc.id == id_doc)
            data = _leggi_documento_con_impronta(percorso, fascicolo, documento, impronta)
            operational_name = nome_documento_operativo(documento, percorso, data)
            if payload_bool(request.args.get("download"), False):
                _record_document_operational_audit(
                    fascicolo_id=id_fasc,
                    document_id=id_doc,
                    documento=documento,
                    event_type="DOC_DOWNLOADED",
                )
                audit(
                    "fascicoli.documento.scarica",
                    "fascicolo",
                    id_fasc,
                    dettagli=f"doc {id_doc} — {documento.nome}",
                )
                return send_file(io.BytesIO(data), as_attachment=True, download_name=operational_name)
            firma_payload = data if impronta is not None else firma_payload_corrente_o_sibling(percorso, operational_name, data)
            preview_payload = data
            preview_name = operational_name
            lower_name = operational_name.casefold()

            if lower_name.endswith((".xml", ".xml.p7m", ".eml", ".eml.p7m", ".txt", ".txt.p7m")) and request.args.get("viewer") != "mobile":
                from web.services.signed_attachment_preview import build_attachment_preview_payload

                signed_payload = firma_payload if lower_name.endswith(".p7m") else data
                preview_document = build_attachment_preview_payload(
                    nome_file=operational_name,
                    data=signed_payload,
                    mime_salvato="",
                )
                scarica_url = url_for("scarica_documento", id_fasc=id_fasc, id_doc=id_doc, impronta=impronta)
                if preview_document.unavailable_reason:
                    return preview_unavailable_html(
                        operational_name, scarica_url, elenco_file=preview_document.archive_entries
                    )
                _record_document_operational_audit(
                    fascicolo_id=id_fasc,
                    document_id=id_doc,
                    documento=documento,
                    event_type="DOC_VIEWED",
                )
                audit("fascicoli.documento.visualizza", "fascicolo", id_fasc, dettagli=f"doc {id_doc} - {documento.nome}")
                return send_file(
                    io.BytesIO(preview_document.data),
                    mimetype=preview_document.mimetype,
                    as_attachment=False,
                    download_name=preview_document.download_name,
                )

            if is_signed_container(lower_name) and not lower_name.endswith(".p7s"):
                contenuto_estratto = estrai_contenuto_p7m_per_preview(firma_payload)
                if contenuto_estratto:
                    preview_payload = contenuto_estratto
                    preview_name = nome_preview_documento(documento.nome)
                else:
                    nome_preview = nome_preview_documento(documento.nome)
                    if mime_preview_documento(nome_preview, data):
                        preview_payload = data
                        preview_name = nome_preview
                    else:
                        pdf_raw = estrai_pdf_da_raw(firma_payload)
                        if pdf_raw and pdf_raw.startswith(b"%PDF"):
                            preview_payload = pdf_raw
                            preview_name = nome_preview
                        elif impronta is None:
                            contenuto_versione = payload_preview_da_versioni_documento(gestore_fascicoli, documento)
                            if contenuto_versione:
                                preview_payload = contenuto_versione
                                preview_name = nome_preview

            mobile_response, preview_payload, preview_name = mobile_rich_preview_response(
                preview_payload=preview_payload,
                preview_name=preview_name,
                mime_salvato=(mime_preview_documento(preview_name, preview_payload) or ("", ""))[0],
                id_fasc=id_fasc,
                id_doc=id_doc,
                documento=documento,
                audit=audit,
            )
            if mobile_response is not None:
                if not request.args.get("page"):
                    _record_document_operational_audit(
                        fascicolo_id=id_fasc,
                        document_id=id_doc,
                        documento=documento,
                        event_type="DOC_VIEWED",
                    )
                return mobile_response

            preview = mime_preview_documento(preview_name, preview_payload)
            if not preview:
                pdf_raw = estrai_pdf_da_raw(data) or estrai_pdf_da_raw(firma_payload)
                if pdf_raw:
                    preview_payload = pdf_raw
                    preview_name = nome_preview_documento(documento.nome) or "documento.pdf"
                    preview = ("application/pdf", preview_name)

            if not preview:
                scarica_url = url_for("scarica_documento", id_fasc=id_fasc, id_doc=id_doc, impronta=impronta)
                return preview_unavailable_html(documento.nome, scarica_url)

            if operational_name.casefold().endswith(".p7m") and preview_payload.startswith(b"%PDF"):
                try:
                    from pct.firma import analizza_firma_documento

                    firme = analizza_firma_documento(firma_payload, documento.nome)
                except Exception:
                    firme = []
                preview_payload = applica_timbro_firma_visibile(preview_payload, firme, documento)

            mime, nome_download = preview
            if mime == "application/pdf" and request.args.get("viewer") == "mobile":
                mobile_response = mobile_pdf_preview_response(
                    preview_payload=preview_payload,
                    id_fasc=id_fasc,
                    id_doc=id_doc,
                    documento=documento,
                    nome_download=nome_download,
                    audit=audit,
                )
                if mobile_response is not None:
                    if not request.args.get("page"):
                        _record_document_operational_audit(
                            fascicolo_id=id_fasc,
                            document_id=id_doc,
                            documento=documento,
                            event_type="DOC_VIEWED",
                        )
                    return mobile_response
            _record_document_operational_audit(
                fascicolo_id=id_fasc,
                document_id=id_doc,
                documento=documento,
                event_type="DOC_VIEWED",
            )
            audit("fascicoli.documento.visualizza", "fascicolo", id_fasc, dettagli=f"doc {id_doc} — {documento.nome}")
            return send_file(
                io.BytesIO(preview_payload),
                mimetype=mime,
                as_attachment=False,
                download_name=nome_download,
            )
        except HTTPException:
            raise
        except ChiaveDocumentiMancante:
            app.logger.error("Documento cifrato senza PCT_DOC_KEY id_fasc=%s id_doc=%s", id_fasc, id_doc)
            return preview_cifrato_senza_chiave_html(str(getattr(documento, "nome", "") or "Documento"))
        except Exception as exc:
            app.logger.exception("Errore visualizza_documento id_fasc=%s id_doc=%s: %s", id_fasc, id_doc, exc)
            try:
                scarica_url = url_for("scarica_documento", id_fasc=id_fasc, id_doc=id_doc, impronta=impronta)
            except Exception:
                scarica_url = "#"
            return preview_error_html(scarica_url)

    @app.route("/api/fascicoli/<id_fasc>/documenti/<id_doc>/info-firma")
    def api_info_firma_documento(id_fasc, id_doc, *, impronta_attesa: str = ""):
        from web.services.clienti_visibilita import cliente_visibile

        utente = g.get("utente_corrente")
        if utente is None:
            return jsonify({"firme": [], "errore": "Non autenticato"}), 401
        if not utente.ha_permesso("fascicoli.leggi"):
            return jsonify({"firme": [], "errore": "Accesso non consentito"}), 403
        try:
            gestore_fascicoli = get_fascicoli()
            fascicolo = gestore_fascicoli.get(id_fasc)
            if not fascicolo or (fascicolo.id_cliente and not cliente_visibile(fascicolo.id_cliente)):
                return jsonify({"firme": [], "errore": "Fascicolo non trovato"}), 404
            documento = next((doc for doc in fascicolo.documenti if doc.id == id_doc), None)
            if not documento:
                return jsonify({"firme": [], "errore": "Documento non trovato"}), 404
            percorso = percorso_documento_lettura(gestore_fascicoli, id_fasc, id_doc)
            data = decrypt_doc(percorso.read_bytes())
            impronta = hashlib.sha256(data).hexdigest()
            if impronta_attesa and impronta != impronta_attesa.casefold():
                return jsonify({"errore": "L’impronta del file non coincide con quella dell’archivio."}), 409
            from pct.firma import analizza_firma_documento

            firme = analizza_firma_documento(data, documento.nome)
            signed_snapshot = build_document_signed_snapshot_from_bytes(
                source_name=documento.nome,
                source_path=str(percorso),
                data=data,
                version_candidates=build_document_version_candidates(
                    gestore_fascicoli,
                    documento,
                    decrypt_doc=decrypt_doc,
                ),
            )
            return jsonify(
                {
                    "firme": firme,
                    "nome": documento.nome,
                    "sha256": impronta,
                    "signed_status": (signed_snapshot or {}).get("signed_status"),
                    "signed_ui": (signed_snapshot or {}).get("ui_status"),
                }
            )
        except Exception as exc:
            app.logger.exception("Errore api_info_firma_documento: %s", exc)
            return jsonify({"firme": [], "errore": "Lettura firme non completata. Verifica il documento e riprova."})

    @app.route("/api/fascicoli/<id_fasc>/documenti/<id_doc>/verifica-eidas")
    def api_verifica_eidas_documento(id_fasc, id_doc, *, impronta_attesa: str = ""):
        from web.services.clienti_visibilita import cliente_visibile

        utente = getattr(g, "utente_corrente", None)
        if utente is None:
            return jsonify({"errore": "Non autenticato"}), 401
        if not utente.ha_permesso("fascicoli.leggi"):
            return jsonify({"errore": "Accesso non consentito"}), 403
        try:
            gestore_fascicoli = get_fascicoli()
            fascicolo = gestore_fascicoli.get(id_fasc)
            if not fascicolo or (fascicolo.id_cliente and not cliente_visibile(fascicolo.id_cliente)):
                return jsonify({"errore": "Fascicolo non trovato"}), 404
            documento = next((doc for doc in fascicolo.documenti if doc.id == id_doc), None)
            if not documento:
                return jsonify({"errore": "Documento non trovato"}), 404
            percorso = percorso_documento_lettura(gestore_fascicoli, id_fasc, id_doc)
            data = decrypt_doc(percorso.read_bytes())
            impronta = hashlib.sha256(data).hexdigest()
            if impronta_attesa and impronta != impronta_attesa.casefold():
                return jsonify({"errore": "L’impronta del file non coincide con quella dell’archivio."}), 409
            from pct.eidas_document_validation import verifica_documento_eidas

            result = verifica_documento_eidas(data, documento.nome)
            _record_document_operational_audit(
                fascicolo_id=id_fasc,
                document_id=id_doc,
                documento=documento,
                event_type="DOC_EIDAS_CHECKED",
            )
            return jsonify({**result, "sha256": impronta})
        except ValueError as exc:
            return jsonify({"errore": str(exc)}), 422
        except Exception as exc:
            app.logger.exception("Errore api_verifica_eidas_documento: %s", exc)
            return jsonify({"errore": "Trusted List o dati di revoca non disponibili. Riprova la verifica."}), 503


__all__ = ["register_fascicoli_document_view_routes"]
