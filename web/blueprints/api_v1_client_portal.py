"""API JSON App V2 per Portale Cliente."""

from __future__ import annotations

import json
from functools import wraps
from io import BytesIO
from pathlib import Path
from typing import Any, Callable

from flask import Blueprint, current_app, jsonify, request, send_file

from web.bootstrap.fascicoli_document_helpers import render_pdf_page_png
from web.services.backend_security import (
    backend_control_violations_for_request,
    backend_security_error_response,
    violations_without_portal_download_token,
)
from web.services.client_portal_moduli import (
    campi_del_modulo,
    compila_il_modulo,
)
from web.services.client_portal_conversazione import (
    conversazione_cliente,
    conversazione_studio,
)
from web.services.react_client_portal_bridge import (
    accept_invite_token,
    build_studio_dashboard_payload,
    client_complete_signature,
    client_dashboard_payload,
    client_document_download,
    client_mark_notification,
    client_send_message,
    client_set_consent,
    client_submit_questionnaire,
    client_submit_survey,
    client_update_appointment,
    client_update_preferences,
    client_update_profile,
    client_upload_document,
    create_invite_from_payload,
    export_conversation,
    invite_preview_payload,
    revoke_invite,
    studio_add_appointment,
    studio_add_document_request,
    studio_add_message,
    studio_invite_link,
    studio_add_signature_request,
    studio_create_evidence_pack,
    studio_document_download,
    studio_upload_signature_document,
    update_settings_from_payload,
)
from web.services.client_portal_signing_bridge import (
    client_accept_preventivo,
    client_decline_preventivo,
    client_sign_conferimento,
    client_signing_otp_start,
    client_signing_otp_verify,
    client_signing_overview,
    client_signing_receipt,
    client_upload_identity_document,
    client_upload_signed_conferimento,
    studio_review_document,
)
from web.services.tenant_api_auth import api_key_valid_for_request


api_v1_client_portal = Blueprint("api_v1_client_portal", __name__)


def _json_body() -> dict[str, Any]:
    payload = request.get_json(silent=True)
    return dict(payload) if isinstance(payload, dict) else {}


def _status_for(payload: dict[str, Any]) -> int:
    if payload.get("ok", False):
        return 200
    code = str(payload.get("code") or "")
    return {
        "unauthorized": 401,
        "forbidden": 403,
        "feature_disabled": 403,
        "invalid_invite": 404,
        "validation_error": 422,
    }.get(code, 400)


def _json(payload: dict[str, Any]):
    return jsonify(payload), _status_for(payload)


def _studio_auth_required(func: Callable[..., Any]) -> Callable[..., Any]:
    @wraps(func)
    def wrapper(*args: Any, **kwargs: Any):
        from flask import g

        if g.get("utente_corrente") or api_key_valid_for_request():
            return func(*args, **kwargs)
        return jsonify({"ok": False, "code": "unauthorized", "message": "Autenticazione richiesta."}), 401

    return wrapper


@api_v1_client_portal.before_request
def _backend_security_guard():
    violations = backend_control_violations_for_request(request)
    if not violations:
        return None
    # Il token in query dello scarico pubblico e' autenticazione del portale,
    # non un controllo server: la regola sta in backend_security, cosi' il
    # guard globale di tenant_isolation_runtime e questo non possono divergere.
    violations = violations_without_portal_download_token(request, violations)
    if not violations:
        return None
    return backend_security_error_response(violations)


@api_v1_client_portal.get("/dashboard")
@api_v1_client_portal.get("/studio/dashboard")
@_studio_auth_required
def studio_dashboard():
    return _json(build_studio_dashboard_payload())


@api_v1_client_portal.get("/studio/settings")
@_studio_auth_required
def studio_settings():
    payload = build_studio_dashboard_payload()
    return _json({"ok": True, "settings": payload.get("settings", {}), "featureFlags": payload.get("featureFlags", {})})


@api_v1_client_portal.post("/studio/settings")
@_studio_auth_required
def studio_settings_update():
    return _json(update_settings_from_payload(_json_body()))


@api_v1_client_portal.post("/studio/invites")
@_studio_auth_required
def studio_invite_create():
    return _json(create_invite_from_payload(_json_body()))


@api_v1_client_portal.post("/studio/invites/<invite_id>/revoke")
@_studio_auth_required
def studio_invite_revoke(invite_id: str):
    return _json(revoke_invite(invite_id))


@api_v1_client_portal.post("/studio/messages")
@_studio_auth_required
def studio_message_create():
    return _json(studio_add_message(_json_body()))


@api_v1_client_portal.get("/studio/invites/<invite_id>/link")
@_studio_auth_required
def studio_invite_link_read(invite_id: str):
    """Il link riservato di un invito, decifrato per l'avvocato autenticato."""
    return _json(studio_invite_link({"inviteId": invite_id}))


@api_v1_client_portal.get("/studio/conversation")
@_studio_auth_required
def studio_conversation():
    """Solo i messaggi nuovi: tiene viva la chat senza rispedire lo storico."""
    return _json(
        conversazione_studio(
            {
                "matterId": request.args.get("matterId"),
                "since": request.args.get("since"),
            }
        )
    )


@api_v1_client_portal.post("/studio/document-requests")
@_studio_auth_required
def studio_document_request_create():
    return _json(studio_add_document_request(_json_body()))


@api_v1_client_portal.post("/studio/signature-requests")
@_studio_auth_required
def studio_signature_request_create():
    return _json(studio_add_signature_request(_json_body()))


@api_v1_client_portal.post("/studio/signature-requests/upload")
@_studio_auth_required
def studio_signature_request_upload():
    file = request.files.get("file")
    payload = {
        "matterId": str(request.form.get("matterId") or ""),
        "title": str(request.form.get("title") or ""),
        "description": str(request.form.get("description") or ""),
        "dueAt": str(request.form.get("dueAt") or ""),
    }
    return _json(studio_upload_signature_document(file, payload))


@api_v1_client_portal.get("/studio/documents/<document_id>/download")
@_studio_auth_required
def studio_document_file(document_id: str):
    result = studio_document_download(document_id, sha_atteso=request.args.get("sha256", "").strip())
    if isinstance(result, dict):
        return _json(result)
    path, filename, content_type = result
    inline = request.args.get("inline") == "1" and content_type == "application/pdf"
    if inline:
        try:
            with path.open("rb") as file:
                inline = file.read(5) == b"%PDF-"
        except OSError:
            return _json({"ok": False, "code": "not_found", "message": "Documento non disponibile."})
    response = send_file(path, mimetype=content_type, as_attachment=not inline, download_name=filename)
    response.headers["Cache-Control"] = "private, no-store"
    return response


@api_v1_client_portal.post("/studio/appointments")
@_studio_auth_required
def studio_appointment_create():
    return _json(studio_add_appointment(_json_body()))


@api_v1_client_portal.post("/studio/evidence-packs")
@_studio_auth_required
def studio_evidence_pack_create():
    return _json(studio_create_evidence_pack(_json_body()))


@api_v1_client_portal.get("/studio/conversation-export")
@_studio_auth_required
def studio_conversation_export():
    payload = export_conversation(str(request.args.get("matterId") or ""))
    if not payload.get("ok") or request.args.get("scarica") != "1":
        return _json(payload)
    contenuto = BytesIO(json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8"))
    response = send_file(contenuto, mimetype="application/json", as_attachment=True,
                         download_name="conversazione-portale-cliente.json")
    response.headers["Cache-Control"] = "private, no-store"
    return response


@api_v1_client_portal.get("/public/invites/<path:token>")
def public_invite_preview(token: str):
    return _json(invite_preview_payload(token))


@api_v1_client_portal.post("/public/invites/<path:token>/accept")
def public_invite_accept(token: str):
    return _json(accept_invite_token(token))


@api_v1_client_portal.get("/public/dashboard")
def public_dashboard():
    return _json(client_dashboard_payload())


@api_v1_client_portal.post("/public/profile")
def public_profile_update():
    return _json(client_update_profile(_json_body()))


@api_v1_client_portal.post("/public/preferences")
def public_preferences_update():
    return _json(client_update_preferences(_json_body()))


@api_v1_client_portal.post("/public/consents")
def public_consent_update():
    return _json(client_set_consent(_json_body()))


@api_v1_client_portal.post("/public/messages")
def public_message_create():
    return _json(client_send_message(_json_body()))


def _righe_richieste() -> int:
    """Le righe del nucleo familiare chieste da chi compila (0 = quelle del modulo)."""
    try:
        return max(int(str(request.args.get("righe") or "0").strip()), 0)
    except ValueError:
        return 0


@api_v1_client_portal.get("/public/documents/<document_id>/modulo")
def public_document_form_read(document_id: str):
    """I campi predisposti di un modulo mandato dallo studio."""
    return _json(campi_del_modulo(document_id, _righe_richieste()))


@api_v1_client_portal.post("/public/documents/<document_id>/modulo")
def public_document_form_fill(document_id: str):
    """Salva una copia compilata del modulo, senza toccare l'originale."""
    return _json(compila_il_modulo(document_id, _json_body()))


@api_v1_client_portal.get("/public/conversation")
def public_conversation():
    """Solo i messaggi nuovi della propria pratica, autenticati dal token."""
    return _json(conversazione_cliente({"since": request.args.get("since")}))


@api_v1_client_portal.post("/public/documents")
def public_document_upload():
    file = request.files.get("file")
    if file is None:
        return _json({"ok": False, "code": "validation_error", "message": "File richiesto."})
    return _json(client_upload_document(file, request_id=str(request.form.get("requestId") or "")))


def _pagina_richiesta() -> int:
    """Il numero di pagina chiesto per l'anteprima, 0 se non e' un'anteprima.

    Stessa convenzione gia' in uso per gli allegati PEC e i documenti del
    fascicolo (`?viewer=mobile&page=N`): il compilatore dei moduli mostra la
    pagina come immagine, perche' un `<img>` non sa disegnare un PDF.
    """
    if str(request.args.get("viewer") or "").strip().casefold() not in {"mobile", "pages", "reader"}:
        return 0
    try:
        return max(int(str(request.args.get("page") or "1").strip()), 1)
    except ValueError:
        return 0


@api_v1_client_portal.get("/public/documents/<document_id>/download")
def public_document_file(document_id: str):
    result = client_document_download(document_id, token=str(request.args.get("token") or ""))
    if isinstance(result, dict):
        return _json(result)
    path, filename, content_type = result

    pagina = _pagina_richiesta()
    if pagina and str(content_type or "").split(";", 1)[0].strip().lower() == "application/pdf":
        try:
            grezzo = path.read_bytes()
            # L'anteprima mostra il foglio con le righe che chi compila ha chiesto.
            righe = _righe_richieste()
            if righe:
                from pct.mediazione_documenti import imposta_righe

                grezzo = imposta_righe(grezzo, righe)
            png = render_pdf_page_png(grezzo, pagina)
        except Exception as errore:
            current_app.logger.warning(
                "Anteprima pagina non disponibile per il documento %s (pagina %s): %s",
                document_id,
                pagina,
                errore,
            )
            return _json({"ok": False, "code": "preview_unavailable", "message": "Anteprima della pagina non disponibile."})
        risposta = send_file(
            BytesIO(png),
            mimetype="image/png",
            as_attachment=False,
            download_name=f"{Path(filename).stem}-pagina-{pagina}.png",
            conditional=False,
        )
        risposta.headers["Cache-Control"] = "private, max-age=3600"
        return risposta

    # `inline=1`: il portale dice «leggi il documento», e leggerlo vuol dire
    # aprirlo nel browser, non trovarselo nella cartella degli scaricati.
    inline = str(request.args.get("inline") or "").strip() in {"1", "true", "si"}
    return send_file(path, mimetype=content_type, as_attachment=not inline, download_name=filename)


@api_v1_client_portal.post("/public/signatures/<signature_id>/complete")
def public_signature_complete(signature_id: str):
    return _json(client_complete_signature(signature_id, _json_body()))


@api_v1_client_portal.post("/public/appointments/<appointment_id>")
def public_appointment_update(appointment_id: str):
    return _json(client_update_appointment(appointment_id, _json_body()))


@api_v1_client_portal.post("/public/notifications/<notification_id>/read")
def public_notification_read(notification_id: str):
    return _json(client_mark_notification(notification_id))


@api_v1_client_portal.post("/public/questionnaires/<questionnaire_id>")
def public_questionnaire_submit(questionnaire_id: str):
    return _json(client_submit_questionnaire(questionnaire_id, _json_body()))


@api_v1_client_portal.post("/public/surveys")
def public_survey_submit():
    return _json(client_submit_survey(_json_body()))


@api_v1_client_portal.get("/public/conversation-export")
def public_conversation_export():
    token = str(request.headers.get("X-Client-Portal-Token") or "")
    return _json(export_conversation(str(request.args.get("matterId") or ""), token=token))


# ---------------------------------------------------------------- workflow firma
# Flusso professionale preventivo → conferimento → firma, governato dal flag
# default-off routes.appV2.clientPortal.signingWorkflow (fail-closed).


@api_v1_client_portal.get("/public/signing/overview")
def public_signing_overview():
    return _json(client_signing_overview())


@api_v1_client_portal.post("/public/signing/preventivi/<preventivo_id>/accept")
def public_signing_preventivo_accept(preventivo_id: str):
    return _json(client_accept_preventivo(preventivo_id, _json_body()))


@api_v1_client_portal.post("/public/signing/preventivi/<preventivo_id>/decline")
def public_signing_preventivo_decline(preventivo_id: str):
    return _json(client_decline_preventivo(preventivo_id, _json_body()))


@api_v1_client_portal.post("/public/signing/conferimento/<conferimento_id>/sign")
def public_signing_conferimento_sign(conferimento_id: str):
    return _json(client_sign_conferimento(conferimento_id, _json_body()))


@api_v1_client_portal.post("/public/signing/conferimento/<conferimento_id>/upload-signed")
def public_signing_conferimento_upload_signed(conferimento_id: str):
    form = {key: request.form.get(key) for key in request.form}
    consents = {
        key: str(request.form.get(f"consents[{key}]") or request.form.get(key) or "").lower() in {"1", "true", "on"}
        for key in (
            "firma_lettura_documento",
            "firma_accettazione_contenuto",
            "firma_autorizzazione_applicazione",
            "firma_conferma_dati",
        )
    }
    form["consents"] = consents
    return _json(client_upload_signed_conferimento(conferimento_id, request.files.get("file"), form))


@api_v1_client_portal.post("/public/signing/identity-document")
def public_signing_identity_document():
    return _json(client_upload_identity_document(request.files.get("file")))


@api_v1_client_portal.post("/public/signing/otp/start")
def public_signing_otp_start():
    return _json(client_signing_otp_start())


@api_v1_client_portal.post("/public/signing/otp/verify")
def public_signing_otp_verify():
    return _json(client_signing_otp_verify(_json_body()))


@api_v1_client_portal.get("/public/signing/receipt")
def public_signing_receipt():
    return _json(client_signing_receipt())


@api_v1_client_portal.post("/studio/documents/<document_id>/review")
@_studio_auth_required
def studio_document_review(document_id: str):
    return _json(studio_review_document(document_id, _json_body()))


@api_v1_client_portal.route("/studio/windows", methods=["GET", "POST"])
@_studio_auth_required
def studio_windows():
    from web.services.portal_windows_sync import sync_selection
    return _json(sync_selection(None if request.method == "GET" else _json_body()))
