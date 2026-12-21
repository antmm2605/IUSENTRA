"""Casella email ordinaria per IUSENTRA.

La PEC resta sul repository ``EMAIL_CASELLA_DB``. Questa blueprint gestisce
solo posta ordinaria su ``EMAIL_ORDINARIA_DB`` e usa i parametri del tab
``Impostazioni -> Email SMTP`` per ricezione IMAP e invio SMTP.
"""

from __future__ import annotations

import os
from functools import wraps
from io import BytesIO
from pathlib import Path
from uuid import uuid4

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    g,
    jsonify,
    redirect,
    request,
    Response,
    send_file,
    url_for,
)

from pct.notifiche_legali import is_legal_notification_subject as _is_legal_notification_subject
from web.bootstrap.fascicoli_document_helpers import (
    pdf_mobile_preview_html,
    pdf_page_count,
    preview_error_html,
    preview_unavailable_html,
    render_pdf_page_png,
)
from web.blueprints.react_shell import render_react_shell_response
from web.services.mailbox_sync_runtime import run_ordinary_mailbox_sync
from web.services.signed_attachment_preview import attachment_mimetype, build_attachment_preview_payload
from web.services.tenant_paths import TenantDataPathError, tenant_data_path
from werkzeug.utils import secure_filename
from web.services.email_storage_runtime import contenuto_allegato_con_impronta, create_email_mailbox
from web.services.email_storage_errors import MAILBOX_STORAGE_ERRORS, register_mailbox_errors

email_ordinaria = Blueprint("email_ordinaria", __name__, url_prefix="/email-ordinaria")
register_mailbox_errors(email_ordinaria)


def _login_required(func):
    @wraps(func)
    def wrapper(*args, **kwargs):
        if not g.get("utente_corrente"):
            return redirect(url_for("login"))
        return func(*args, **kwargs)

    return wrapper


_PERMESSI_POSTA = ("messaggi.scrivi", "admin.configura")


def _scrittura_negata():
    """Rifiuto delle azioni che cambiano la casella dello studio (invio, cestino, eliminazione, stato di lettura).

    Stessa regola delle azioni sulla posta dell'interfaccia React (``api_v1_react``):
    ``messaggi.scrivi`` oppure ``admin.configura``. Base: art. 32 GDPR,
    art. 2-quaterdecies D.Lgs. 196/2003.
    """
    from web.services.permessi_route import rimando_home, uno_dei_permessi_negato

    return uno_dei_permessi_negato(_PERMESSI_POSTA, "Non hai il permesso per modificare la posta dello studio.", rimando_home)


def _wants_json_response() -> bool:
    return (
        request.headers.get("X-Requested-With") == "XMLHttpRequest"
        or "application/json" in (request.headers.get("Accept") or "")
    )


def _cfg_path(key: str, default: str = "", *aliases: str) -> str:
    return tenant_data_path(key, default, *aliases, require_tenant=True)


def _studio_config_path() -> str:
    return _cfg_path("STUDIO_CONFIG", "./config/studio.json", "CONFIG_STUDIO_DB")


def _save_compose_attachments() -> list[str]:
    uploads = [upload for upload in request.files.getlist("allegati") if upload and upload.filename]
    if not uploads:
        return []
    base = Path(_cfg_path("MESSAGGI_DB", "./messaggi/storico.json")).parent / "allegati_invio" / uuid4().hex
    base.mkdir(parents=True, exist_ok=True)
    saved: list[str] = []
    for index, upload in enumerate(uploads, start=1):
        filename = secure_filename(upload.filename or "") or f"allegato-{index}"
        target = base / filename
        stem = target.stem
        suffix = target.suffix
        counter = 2
        while target.exists():
            target = base / f"{stem}-{counter}{suffix}"
            counter += 1
        upload.save(target)
        saved.append(str(target))
    return saved


def _get_gestore(*, load_catalog=True):
    return create_email_mailbox(
        db_path=_cfg_path(
            "EMAIL_ORDINARIA_DB",
            os.environ.get("PCT_EMAIL_ORDINARIA_DB", "./email/ordinaria.json"),
        ), load_catalog=load_catalog
    )


def _attachment_pdf_viewer_requested() -> bool:
    return str(request.args.get("viewer") or "").strip().casefold() in {"mobile", "pages", "reader"}


def _serve_attachment_pdf_reader(
    *,
    preview_data: bytes,
    preview_mimetype: str,
    preview_name: str,
    download_url: str,
    id_email: str,
    indice_allegato: int,
):
    mime = str(preview_mimetype or "").split(";", 1)[0].strip().lower()
    if mime != "application/pdf" or not _attachment_pdf_viewer_requested():
        return None
    page_value = str(request.args.get("page") or "").strip()
    if page_value:
        try:
            page_number = int(page_value)
            png_payload = render_pdf_page_png(preview_data, page_number)
        except Exception as exc:
            current_app.logger.warning(
                "Anteprima pagina allegato email ordinaria non disponibile email=%s allegato=%s page=%s: %s",
                id_email,
                indice_allegato,
                page_value,
                exc,
            )
            return preview_error_html(download_url)
        response = send_file(
            BytesIO(png_payload),
            mimetype="image/png",
            as_attachment=False,
            download_name=f"{Path(preview_name).stem}-pagina-{page_number}.png",
            conditional=False,
        )
        response.headers["Cache-Control"] = "private, max-age=3600"
        return response
    try:
        total_pages = pdf_page_count(preview_data)
        page_urls = [
            url_for(
                "email_ordinaria.allegato",
                id_email=id_email,
                indice_allegato=indice_allegato,
                viewer="mobile",
                page=page,
                impronta=request.args.get("impronta"),
            )
            for page in range(1, total_pages + 1)
        ]
    except Exception as exc:
        current_app.logger.warning(
            "Lettore PDF allegato email ordinaria non disponibile email=%s allegato=%s: %s",
            id_email,
            indice_allegato,
            exc,
        )
        return preview_error_html(download_url)
    return pdf_mobile_preview_html(
        pdf_payload=preview_data,
        nome_documento=preview_name,
        page_urls=page_urls,
        scarica_url=download_url,
    )


def _get_config_smtp():
    try:
        from pct.config_studio import GestioneConfigStudio

        cfg = GestioneConfigStudio(config_path=_studio_config_path()).config
        return cfg.smtp if cfg and hasattr(cfg, "smtp") else None
    except Exception:
        return None


def _messaggi_config_da_smtp():
    from pct.messaggi import ConfigEmail, ConfigMessaggistica

    smtp = _get_config_smtp()
    studio_nome = "Studio Legale"
    try:
        from pct.config_studio import GestioneConfigStudio

        cfg = GestioneConfigStudio(config_path=_studio_config_path()).config
        studio_nome = getattr(getattr(cfg, "studio", None), "nome", "") or studio_nome
    except Exception:
        pass
    return ConfigMessaggistica(
        email=ConfigEmail(
            smtp_host=getattr(smtp, "host", "") if smtp else "",
            smtp_port=int(getattr(smtp, "port", 587) or 587) if smtp else 587,
            username=getattr(smtp, "username", "") if smtp else "",
            password=getattr(smtp, "password", "") if smtp else "",
            use_tls=bool(getattr(smtp, "use_tls", True)) if smtp else True,
            mittente_email=getattr(smtp, "from_address", "") if smtp else "",
            mittente_nome=getattr(smtp, "from_name", "") or studio_nome if smtp else studio_nome,
        ),
        studio_nome=studio_nome,
    )


def _audit(azione: str, dettagli: str = "") -> None:
    try:
        from pct.auth import GestioneUtenti

        utente = g.get("utente_corrente")
        if not utente:
            return
        GestioneUtenti(
            db_path=_cfg_path("AUTH_DB", "./auth/utenti.json"),
            audit_path=_cfg_path("AUDIT_DB", "./auth/audit.json"),
            secret_key=current_app.secret_key,
        ).registra_audit(utente.id, azione, dettagli=dettagli)
    except Exception:
        return


def _sync_inviati(gestore) -> None:
    """Allinea la cartella inviati ordinaria con lo storico messaggi EMAIL."""
    try:
        from pct.messaggi import CanaleMsggio, GestioneMessaggi

        db_path = _cfg_path("MESSAGGI_DB", "./messaggi/storico.json")
        manager = GestioneMessaggi(config=None, db_path=db_path)
        inviati = [
            msg
            for msg in manager.tutti(canale=CanaleMsggio.EMAIL)
            if getattr(getattr(msg, "stato", ""), "value", getattr(msg, "stato", ""))
            in {"INVIATO", "CONSEGNATO", "LETTO"}
        ]
        if inviati:
            gestore.sincronizza_inviati(inviati)
    except MAILBOX_STORAGE_ERRORS:
        raise
    except Exception:
        return


def _json_or_redirect(default_cartella: str):
    if request.headers.get("X-Requested-With") == "XMLHttpRequest" or "application/json" in (request.headers.get("Accept") or ""):
        return jsonify({"ok": True, "messaggio": "Operazione eseguita.", "cartella": default_cartella})
    return redirect(url_for("email_ordinaria.casella", cartella=default_cartella))


def _public_sync_payload(raw_payload, *, fallback_message: str, success_message: str) -> dict:
    payload = dict(raw_payload or {})
    errore = bool(payload.get("errore") or payload.get("error"))
    result = {
        "ok": bool(payload.get("ok", True)),
        "messaggio": fallback_message if errore else success_message,
        "warning": errore,
        "sync_errore": fallback_message if errore else "",
    }
    for key in ("nuove", "trovate", "totale", "pst_trovate", "esiti_aggiornati"):
        try:
            result[key] = int(payload.get(key) or 0)
        except (TypeError, ValueError):
            result[key] = 0
    if errore:
        result["errore"] = fallback_message
    return result


@email_ordinaria.route("/")
@_login_required
def casella():
    return render_react_shell_response("email-ordinaria")


@email_ordinaria.route("/scrivi", methods=["GET", "POST"])
@_login_required
def scrivi(*, dati_operazione: dict | None = None):
    """Composizione email ordinaria separata dalla casella PEC."""
    if request.method != "GET" and (negato := _scrittura_negata()) is not None:
        return negato
    if request.method == "GET":
        return render_react_shell_response("email-ordinaria/scrivi")

    form = request.form if dati_operazione is None else dati_operazione
    destinatario = form.get("a", "").strip()
    oggetto = form.get("oggetto", "").strip()
    corpo_testo = form.get("corpo", "").strip()
    id_cliente = form.get("id_cliente", "").strip()

    if not destinatario or not oggetto:
        if dati_operazione is not None or _wants_json_response():
            return jsonify({"ok": False, "message": "Compila destinatario e oggetto."}), 400
        flash("Compilare almeno destinatario e oggetto.", "danger")
        return redirect(url_for("email_ordinaria.scrivi", a=destinatario, oggetto=oggetto))
    if _is_legal_notification_subject(oggetto):
        message = (
            "Questo e' un oggetto riservato alla notifica ex L. 53/1994. "
            "Per il cliente usa Comunicazione al cliente, senza relata e senza oggetto di notifica."
        )
        if dati_operazione is not None or _wants_json_response():
            return jsonify({"ok": False, "message": message, "redirect": "/notifiche-legali"}), 400
        flash(message, "warning")
        return redirect("/notifiche-legali")

    try:
        from pct.messaggi import StatoMessaggio, GestioneMessaggi
        from web.services.ordinary_smtp_transport import ordinary_smtp_uses_local_signer, ordinary_smtp_tls_options

        smtp_config = _messaggi_config_da_smtp()
        if ordinary_smtp_uses_local_signer(smtp_config.email.smtp_host):
            if dati_operazione is not None:
                return jsonify({"ok": False, "local_signer_required": True}), 409
            from pct.ordinary_local_smtp import LocalSmtpCommands, LocalSmtpConflict
            from itsdangerous import URLSafeTimedSerializer
            from hashlib import sha256
            mailbox = _get_gestore(load_catalog=False)
            actor = str(g.utente_corrente.id)
            commands = LocalSmtpCommands(mailbox, actor)
            command = form.get('local_command_id', '')
            cfg = smtp_config.email
            if not cfg.smtp_host or not cfg.username or not cfg.password:
                raise ValueError('Configurazione SMTP incompleta.')
            try:
                payload = commands.prepare(command, sender=cfg.mittente_email or cfg.username,
                    recipients=destinatario, subject=oggetto, body=corpo_testo,
                    uploads=[u for u in request.files.getlist('allegati') if u and u.filename])
            except LocalSmtpConflict as exc:
                return jsonify({'ok': False, 'message': str(exc)}), 409
            token = URLSafeTimedSerializer(current_app.secret_key, salt='ordinary-local-smtp').dumps({
                'command': command, 'actor': actor,
                'scope': sha256(str(mailbox.attachments_dir.resolve()).encode()).hexdigest()})
            payload.update(ordinary_email=True,smtp_host=cfg.smtp_host,smtp_port=cfg.smtp_port,username=cfg.username,
                           password=cfg.password,**ordinary_smtp_tls_options(cfg.smtp_port,cfg.use_tls))
            response = jsonify({'ok': True, 'local_signer_required': True,
                                'local_payload': payload, 'confirmation_token': token})
            response.headers['Cache-Control'] = 'private, no-store'
            return response

        messaggi = GestioneMessaggi(
            config=_messaggi_config_da_smtp(),
            db_path=_cfg_path("MESSAGGI_DB", "./messaggi/storico.json"),
        )
        allegati = _save_compose_attachments() if dati_operazione is None else []
        msg = messaggi.invia_email(
            destinatario=destinatario,
            oggetto=oggetto,
            corpo_testo=corpo_testo,
            id_cliente=id_cliente,
            allegati=allegati,
        )
        if getattr(msg, "stato", None) == StatoMessaggio.FALLITO:
            raise RuntimeError(getattr(msg, "errore", "") or "invio non completato")
        gestore = _get_gestore()
        _sync_inviati(gestore)
        flash("Email ordinaria inviata con successo.", "success")
        _audit("email_ordinaria.inviata", f"A: {destinatario} | Ogg: {oggetto[:60]}")
        if dati_operazione is not None or _wants_json_response():
            return jsonify({"ok": True, "message": "Email ordinaria inviata con successo.", "redirect": url_for("email_ordinaria.casella", cartella="INVIATI")})
        return redirect(url_for("email_ordinaria.casella", cartella="INVIATI"))
    except Exception:
        if dati_operazione is not None or _wants_json_response():
            return jsonify({"ok": False, "message": "Invio email ordinaria non riuscito. Verifica destinatario, allegati e configurazione."}), 400
        flash("Invio email ordinaria non riuscito. Verifica destinatario, allegati e configurazione.", "danger")
        return redirect(url_for("email_ordinaria.scrivi", a=destinatario, oggetto=oggetto))


@email_ordinaria.route('/trasporto')
@_login_required
def trasporto():
    from web.services.ordinary_smtp_transport import ordinary_smtp_uses_local_signer, ordinary_smtp_tls_options
    from hashlib import sha256
    config = _get_config_smtp()
    scope = sha256(_cfg_path('EMAIL_ORDINARIA_DB', './email/ordinaria.json').encode()).hexdigest()
    response = jsonify({'ok': True, 'scope': scope, 'local_signer_required': ordinary_smtp_uses_local_signer(getattr(config, 'host', ''))})
    response.headers['Cache-Control'] = 'private, no-store'
    return response


@email_ordinaria.route('/scrivi/conferma-locale', methods=['POST'])
@_login_required
def conferma_locale():
    if (negato := _scrittura_negata()) is not None:
        return negato
    from hashlib import sha256
    from itsdangerous import URLSafeTimedSerializer, BadSignature
    from pct.ordinary_local_smtp import LocalSmtpCommands, LocalSmtpConflict
    data = request.get_json(silent=True) or {}
    if data.get('ok') is not True or data.get('inviato') is not True or data.get('canale') != 'locale':
        return jsonify({'ok': False, 'message': 'Manca la conferma di invio SMTP dal PC.'}), 400
    try:
        signed = URLSafeTimedSerializer(current_app.secret_key, salt='ordinary-local-smtp').loads(
            data.get('confirmation_token', ''), max_age=7*24*3600)
        mailbox = _get_gestore(load_catalog=False)
        actor = str(g.utente_corrente.id)
        scope = sha256(str(mailbox.attachments_dir.resolve()).encode()).hexdigest()
        if signed.get('actor') != actor or signed.get('scope') != scope:
            raise BadSignature('Contesto discordante')
        LocalSmtpCommands(mailbox, actor).confirm(signed['command'], message_id=str(data.get('message_id') or ''))
    except (BadSignature, KeyError, ValueError, LocalSmtpConflict):
        return jsonify({'ok': False, 'message': 'Conferma non valida per questo invio, utente o studio. Non rispedire il messaggio.'}), 409
    response = jsonify({'ok': True, 'message': 'Email inviata dal PC e registrata negli Inviati.',
                        'redirect': url_for('email_ordinaria.casella', cartella='INVIATI')})
    response.headers['Cache-Control'] = 'private, no-store'
    return response


@email_ordinaria.route("/messaggio/<id_email>")
@_login_required
def dettaglio(id_email: str):
    return render_react_shell_response(f"email-ordinaria/messaggio/{id_email}")


@email_ordinaria.route("/messaggio/<id_email>/allegato/<int:indice_allegato>")
@_login_required
def allegato(id_email: str, indice_allegato: int):
    gestore = _get_gestore()
    email_obj = gestore.get(id_email)
    if not email_obj:
        abort(404)
    percorso = gestore.percorso_allegato(email_obj, indice_allegato)
    contenuto_archivio = None if percorso else gestore.leggi_allegato(email_obj, indice_allegato)
    if not percorso:
        if contenuto_archivio is None:
            allegati = list(email_obj.allegati or [])
            if 0 <= indice_allegato < len(allegati):
                info = allegati[indice_allegato] or {}
                nome = info.get("nome") or info.get("nome_file") or "allegato"
                return Response(
                    (
                        f"L'allegato {nome} non e' disponibile nello storico locale. "
                        "Esegui Sincronizza email; se resta assente, verifica che il messaggio "
                        "sia ancora presente nella casella."
                    ),
                    status=409,
                    mimetype="text/plain; charset=utf-8",
                )
            abort(404)
    impronta = request.args.get("impronta")
    contenuto_archivio = contenuto_allegato_con_impronta(percorso, contenuto_archivio, impronta)
    info = (email_obj.allegati or [])[indice_allegato]
    nome_download = info.get("nome") or info.get("nome_file") or (Path(percorso).name if percorso else "allegato")
    mime_salvato = str(info.get("mime") or "").strip()
    mimetype = attachment_mimetype(nome_download, mime_salvato)
    download_requested = request.args.get("download") == "1"
    if not download_requested:
        raw_data = contenuto_archivio if contenuto_archivio is not None else Path(percorso).read_bytes()
        preview = build_attachment_preview_payload(
            nome_file=nome_download,
            data=raw_data,
            mime_salvato=mime_salvato,
        )
        scarica_url = url_for(
            "email_ordinaria.allegato",
            id_email=id_email,
            indice_allegato=indice_allegato,
            download=1,
            impronta=impronta,
        )
        if preview.unavailable_reason:
            return preview_unavailable_html(nome_download, scarica_url, elenco_file=preview.archive_entries)
        pdf_reader_response = _serve_attachment_pdf_reader(
            preview_data=preview.data,
            preview_mimetype=preview.mimetype,
            preview_name=preview.download_name or nome_download,
            download_url=scarica_url,
            id_email=id_email,
            indice_allegato=indice_allegato,
        )
        if pdf_reader_response is not None:
            return pdf_reader_response
        return send_file(
            BytesIO(preview.data),
            mimetype=preview.mimetype,
            as_attachment=False,
            download_name=preview.download_name,
            conditional=False,
        )
    if contenuto_archivio is not None:
        return send_file(
            BytesIO(contenuto_archivio),
            mimetype=mimetype,
            as_attachment=download_requested,
            download_name=nome_download,
            conditional=False,
        )
    return send_file(
        percorso,
        mimetype=mimetype,
        as_attachment=download_requested,
        download_name=nome_download,
        conditional=True,
    )


@email_ordinaria.route("/<id_email>/segna-letta", methods=["POST"])
@_login_required
def segna_letta(id_email: str):
    if (negato := _scrittura_negata()) is not None:
        return negato
    _get_gestore().marca_letta(id_email)
    return _json_or_redirect(request.form.get("cartella", "INBOX"))


@email_ordinaria.route("/<id_email>/segna-non-letta", methods=["POST"])
@_login_required
def segna_non_letta(id_email: str):
    if (negato := _scrittura_negata()) is not None:
        return negato
    _get_gestore().marca_non_letta(id_email)
    return _json_or_redirect(request.form.get("cartella", "INBOX"))


@email_ordinaria.route("/<id_email>/cestino", methods=["POST"])
@_login_required
def cestino(id_email: str):
    if (negato := _scrittura_negata()) is not None:
        return negato
    _get_gestore().sposta_cestino(id_email)
    return _json_or_redirect(request.form.get("cartella", "INBOX"))


@email_ordinaria.route("/<id_email>/ripristina", methods=["POST"])
@_login_required
def ripristina(id_email: str):
    if (negato := _scrittura_negata()) is not None:
        return negato
    _get_gestore().ripristina(id_email)
    return _json_or_redirect("INBOX")


@email_ordinaria.route("/<id_email>/elimina", methods=["POST"])
@_login_required
def elimina(id_email: str):
    if (negato := _scrittura_negata()) is not None:
        return negato
    _get_gestore().elimina_definitivamente(id_email)
    return _json_or_redirect("CESTINO")


@email_ordinaria.route("/svuota-cestino", methods=["POST"])
@_login_required
def svuota_cestino():
    if (negato := _scrittura_negata()) is not None:
        return negato
    totale = _get_gestore().svuota_cestino()
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return jsonify({"ok": True, "messaggio": f"Cestino svuotato: {totale} email eliminate."})
    flash(f"Cestino svuotato ({totale} email eliminate).", "success")
    return redirect(url_for("email_ordinaria.casella", cartella="CESTINO"))


@email_ordinaria.route("/api/stats")
@_login_required
def stats_json():
    gestore = _get_gestore()
    return jsonify(gestore.statistiche())


@email_ordinaria.route("/sincronizza", methods=["POST"])
@_login_required
def sincronizza():
    """Sincronizza la casella ordinaria usando i parametri IMAP del tab SMTP."""
    if (negato := _scrittura_negata()) is not None:
        return negato
    try:
        return jsonify(
            _public_sync_payload(
                run_ordinary_mailbox_sync() or {},
                fallback_message="Sincronizzazione email ordinaria non completata. Verifica la configurazione e riprova.",
                success_message="Sincronizzazione email ordinaria completata.",
            )
        )
    except TenantDataPathError:
        return jsonify({"ok": False, "errore": "Archivio email non disponibile per questo studio."}), 409
