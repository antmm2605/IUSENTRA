"""
web/blueprints/email_client.py — Client email completo per IUSENTRA.

Routes:
  GET       /email/                    → casella (inbox / inviati / cestino)
  GET       /email/messaggio/<id>      → dettaglio email
  GET/POST  /email/scrivi              → componi nuova email
  POST      /email/<id>/cestino        → sposta nel cestino
  POST      /email/<id>/ripristina     → ripristina dal cestino
  POST      /email/<id>/elimina        → elimina definitivamente
  POST      /email/svuota-cestino      → svuota cestino
  POST      /email/sincronizza         → AJAX: sync IMAP
  POST      /email/auto-esiti          → AJAX: aggiorna esiti PCT da email PST
  GET/POST  /email/impostazioni        → configurazione account email/IMAP
  GET       /api/email/stats           → AJAX: statistiche casella
"""
from __future__ import annotations

import os
import re
from io import BytesIO
from functools import wraps
from pathlib import Path
from uuid import uuid4

from flask import (
    Blueprint, abort, current_app, flash, g, jsonify,
    redirect, request, send_file, url_for, Response,
)
from pct.config_studio import _SMTPv4, _SMTP_SSLv4
from pct.notifiche_legali import is_legal_notification_subject as _is_legal_notification_subject
from web.bootstrap.fascicoli_document_helpers import (
    pdf_mobile_preview_html,
    pdf_page_count,
    preview_error_html,
    preview_unavailable_html,
    render_pdf_page_png,
)
from web.blueprints.react_shell import render_react_shell_response
from web.services.mailbox_sync_runtime import run_pec_mailbox_sync
from web.services.signed_attachment_preview import attachment_mimetype, build_attachment_preview_payload
from web.services.tenant_paths import TenantDataPathError, tenant_data_path
from werkzeug.utils import secure_filename
from web.services.email_storage_runtime import contenuto_allegato_con_impronta, create_email_mailbox
from web.services.email_storage_errors import MAILBOX_STORAGE_ERRORS, register_mailbox_errors

email_client = Blueprint("email_client", __name__, url_prefix="/email")
register_mailbox_errors(email_client)


# ─────────────────────────────────────────────────────────── Helpers

def _login_required(f):
    @wraps(f)
    def w(*a, **kw):
        if not g.get("utente_corrente"):
            return redirect(url_for("login"))
        return f(*a, **kw)
    return w


_PERMESSI_POSTA = ("messaggi.scrivi", "admin.configura")


def _scrittura_negata():
    """Rifiuto delle azioni che cambiano la casella dello studio (invio, cestino, eliminazione, stato di lettura).

    Stessa regola delle azioni sulla posta dell'interfaccia React (``api_v1_react``):
    ``messaggi.scrivi`` oppure ``admin.configura``. Base: art. 32 GDPR,
    art. 2-quaterdecies D.Lgs. 196/2003.
    """
    from web.services.permessi_route import rimando_home, uno_dei_permessi_negato

    return uno_dei_permessi_negato(_PERMESSI_POSTA, "Non hai il permesso per modificare la posta dello studio.", rimando_home)


def _configurazione_negata():
    """Rifiuto delle modifiche ai parametri della casella (server, utente, password): serve ``admin.configura``."""
    from web.services.permessi_route import permesso_negato, rimando_home

    return permesso_negato("admin.configura", "Non hai il permesso per modificare le impostazioni della posta.", rimando_home)


def _wants_json_response() -> bool:
    return (
        request.headers.get("X-Requested-With") == "XMLHttpRequest"
        or "application/json" in (request.headers.get("Accept") or "")
    )


def _cfg_path(key: str, default: str = "", *aliases: str) -> str:
    return tenant_data_path(key, default, *aliases, require_tenant=True)


def _studio_config_path() -> str:
    return _cfg_path("STUDIO_CONFIG", "./config/studio.json", "CONFIG_STUDIO_DB")


def _compose_attachment_root() -> Path:
    return Path(_cfg_path("MESSAGGI_DB", "./messaggi/storico.json")).parent / "allegati_invio"


def _save_compose_attachments() -> list[str]:
    uploads = [upload for upload in request.files.getlist("allegati") if upload and upload.filename]
    if not uploads:
        return []
    base = _compose_attachment_root() / uuid4().hex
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


def _get_gestore():
    """Ritorna GestioneEmailRicevute con path configurato."""
    db_path = _cfg_path(
        "EMAIL_CASELLA_DB",
        os.environ.get("PCT_EMAIL_DB", "./email/casella.json"),
    )
    return create_email_mailbox(db_path=db_path)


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
            if request.args.get("reader_text") == "1":
                from web.services.pdf_reader_text import page_text_response
                return page_text_response(preview_data, page_number)
            png_payload = render_pdf_page_png(preview_data, page_number)
        except Exception as exc:
            current_app.logger.warning(
                "Anteprima pagina allegato PEC non disponibile email=%s allegato=%s page=%s: %s",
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
                "email_client.allegato",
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
            "Lettore PDF allegato PEC non disponibile email=%s allegato=%s: %s",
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


def _get_config_email():
    """Ritorna ConfigSMTP (campo smtp) dallo studio config."""
    try:
        from pct.config_studio import GestioneConfigStudio
        cfg_path = _studio_config_path()
        cfg = GestioneConfigStudio(config_path=cfg_path).config
        return cfg.smtp if cfg and hasattr(cfg, "smtp") else None
    except Exception:
        return None


def _get_config_pec():
    """Ritorna ConfigPEC dallo studio config."""
    try:
        from pct.config_studio import GestioneConfigStudio
        cfg_path = _studio_config_path()
        cfg = GestioneConfigStudio(config_path=cfg_path).config
        return cfg.pec if cfg and hasattr(cfg, "pec") else None
    except Exception:
        return None


def _messaggi_config_da_pec():
    from pct.messaggi import ConfigEmail, ConfigMessaggistica

    pec = _get_config_pec()
    indirizzo = str(getattr(pec, "indirizzo", "") or "").strip()
    smtp_port = int(getattr(pec, "smtp_port", 465) or 465) if pec else 465
    use_ssl = bool(getattr(pec, "use_ssl", smtp_port == 465)) if pec else smtp_port == 465
    return ConfigMessaggistica(
        email=ConfigEmail(
            smtp_host=str(getattr(pec, "smtp_host", "") or "").strip() if pec else "",
            smtp_port=smtp_port,
            username=indirizzo,
            password=str(getattr(pec, "password", "") or "") if pec else "",
            use_tls=not use_ssl,
            mittente_email=indirizzo,
            mittente_nome="Studio Legale",
        ),
        studio_nome="Studio Legale",
    )


def _pec_state_path() -> str:
    fascicoli_db = _cfg_path("FASCICOLI_DB", "./fascicoli/fascicoli.json")
    return os.path.join(
        os.path.dirname(os.path.abspath(fascicoli_db)),
        "pec_cancelleria_state.json",
    )


def _get_fascicoli():
    """Ritorna il repository fascicoli tenant-aware con tutti i path runtime."""
    from web.helpers import get_fascicoli

    return get_fascicoli()


def _audit(azione: str, dettagli: str = ""):
    try:
        from pct.auth import GestioneUtenti
        u = g.get("utente_corrente")
        if not u:
            return
        gu = GestioneUtenti(
            db_path=_cfg_path("AUTH_DB", "./auth/utenti.json"),
            audit_path=_cfg_path("AUDIT_DB", "./auth/audit.json"),
        )
        gu.registra_audit(u.id, azione, dettagli=dettagli)
    except Exception:
        pass


# ─────────────────────────────────────────────────────────── Route principali

@email_client.route("/")
@_login_required
def casella():
    """Vista principale della casella email."""
    return render_react_shell_response("email")


@email_client.route("/messaggio/<id_email>")
@_login_required
def dettaglio(id_email: str):
    """Vista dettaglio email (mobile o link diretto)."""
    return render_react_shell_response(f"email/messaggio/{id_email}")


def _nome_allegato_http(nome: str) -> str:
    """Normalizza le pieghe MIME solo per il nome presentato al browser."""
    nome = str(nome or "").replace("\\", "/").rsplit("/", 1)[-1]
    nome = re.sub(r"[ \t]*[\x00-\x1f\x7f]+[ \t]*", " ", nome).strip()
    return nome if nome not in {"", ".", ".."} else "allegato"


@email_client.route("/messaggio/<id_email>/allegato/<int:indice_allegato>")
@_login_required
def allegato(id_email: str, indice_allegato: int):
    ge = _get_gestore()
    em = ge.get(id_email)
    if not em:
        abort(404)
    percorso = ge.percorso_allegato(em, indice_allegato)
    contenuto_archivio = None if percorso else ge.leggi_allegato(em, indice_allegato)
    if not percorso:
        if contenuto_archivio is None:
            allegati = list(em.allegati or [])
            if 0 <= indice_allegato < len(allegati):
                info = allegati[indice_allegato] or {}
                nome = info.get("nome") or info.get("nome_file") or "allegato"
                return Response(
                    (
                        f"L'allegato {nome} non e' disponibile nello storico locale. "
                        "Esegui Sincronizza PEC; se resta assente, verifica che il messaggio "
                        "sia ancora presente nella casella PEC."
                    ),
                    status=409,
                    mimetype="text/plain; charset=utf-8",
                )
            abort(404)
    impronta = request.args.get("impronta")
    contenuto_archivio = contenuto_allegato_con_impronta(percorso, contenuto_archivio, impronta)
    info = (em.allegati or [])[indice_allegato]
    nome_download = info.get("nome") or info.get("nome_file") or (percorso.name if percorso else "allegato")
    nome_download = _nome_allegato_http(nome_download)
    download_requested = request.args.get("download") == "1"
    mime_salvato = str(info.get("mime") or "").strip()
    mimetype = attachment_mimetype(nome_download, mime_salvato)
    if not download_requested:
        raw_data = contenuto_archivio if contenuto_archivio is not None else Path(percorso).read_bytes()
        preview = build_attachment_preview_payload(
            nome_file=nome_download,
            data=raw_data,
            mime_salvato=mime_salvato,
        )
        scarica_url = url_for(
            "email_client.allegato",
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
            preview_name=_nome_allegato_http(preview.download_name or nome_download),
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
            download_name=_nome_allegato_http(preview.download_name or nome_download),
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


def _redirect_email_next(default_cartella: str):
    if request.accept_mimetypes.best == "application/json" or request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return jsonify({"ok": True, "messaggio": "Operazione eseguita.", "cartella": default_cartella})
    return redirect(url_for("email_client.casella", cartella=default_cartella))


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
    tempi = payload.get("tempi")
    if isinstance(tempi, dict):
        result["tempi"] = {
            str(nome): float(secondi)
            for nome, secondi in tempi.items()
            if isinstance(secondi, (int, float))
        }
    if errore:
        result["errore"] = fallback_message
    return result


@email_client.route("/<id_email>/segna-letta", methods=["POST"])
@_login_required
def segna_letta(id_email: str):
    if (negato := _scrittura_negata()) is not None:
        return negato
    ge = _get_gestore()
    ge.marca_letta(id_email)
    return _redirect_email_next(request.form.get("cartella", "INBOX"))


@email_client.route("/<id_email>/segna-non-letta", methods=["POST"])
@_login_required
def segna_non_letta(id_email: str):
    if (negato := _scrittura_negata()) is not None:
        return negato
    ge = _get_gestore()
    ge.marca_non_letta(id_email)
    return _redirect_email_next(request.form.get("cartella", "INBOX"))


@email_client.route("/scrivi", methods=["GET", "POST"])
@_login_required
def scrivi(*, dati_operazione: dict | None = None):
    """Componi nuova email."""
    if request.method != "GET" and (negato := _scrittura_negata()) is not None:
        return negato
    if request.method == "GET":
        # Pre-compila se passato in querystring (es. risposta)
        return render_react_shell_response("email/scrivi")

    # POST — invio
    f = request.form if dati_operazione is None else dati_operazione
    destinatario = f.get("a", "").strip()
    oggetto      = f.get("oggetto", "").strip()
    corpo_testo  = f.get("corpo", "").strip()
    id_cliente   = f.get("id_cliente", "").strip()

    if not destinatario or not oggetto:
        if dati_operazione is not None or _wants_json_response():
            return jsonify({"ok": False, "message": "Compila destinatario e oggetto."}), 400
        flash("Compilare almeno destinatario e oggetto.", "danger")
        return redirect(url_for("email_client.scrivi"))
    if (f.get("tipo_invio", "").strip() == "notifica_l53") or _is_legal_notification_subject(oggetto):
        message = (
            "Per notifiche ex L. 53/1994 usa il percorso guidato Notifica ex L. 53/1994: "
            "servono relata separata, firma digitale, PEC da pubblico elenco e ricevuta completa."
        )
        if dati_operazione is not None or _wants_json_response():
            return jsonify({"ok": False, "message": message, "redirect": "/notifiche-legali"}), 400
        flash(message, "warning")
        return redirect("/notifiche-legali")

    try:
        from pct.messaggi import GestioneMessaggi, StatoMessaggio

        db_path = _cfg_path("MESSAGGI_DB", "./messaggi/storico.json")
        gm = GestioneMessaggi(
            config=_messaggi_config_da_pec(),
            db_path=db_path,
        )
        allegati = _save_compose_attachments() if dati_operazione is None else []
        msg = gm.invia_email(
            destinatario=destinatario,
            oggetto=oggetto,
            corpo_testo=corpo_testo,
            id_cliente=id_cliente,
            allegati=allegati,
            allegati_root=_compose_attachment_root(),
        )
        if getattr(msg, "stato", None) == StatoMessaggio.FALLITO:
            raise RuntimeError(getattr(msg, "errore", "") or "invio non completato")
        # Aggiorna subito la casella inviati
        ge = _get_gestore()
        ge.sincronizza_inviati([msg])
        _sync_inviati(ge)
        flash("Email inviata con successo.", "success")
        _audit("email.inviata", f"A: {destinatario} | Ogg: {oggetto[:60]}")
        if dati_operazione is not None or _wants_json_response():
            return jsonify({"ok": True, "message": "PEC inviata dal server dello studio.", "redirect": url_for("email_client.casella", cartella="INVIATI")})
        return redirect(url_for("email_client.casella", cartella="INVIATI"))
    except Exception:
        if dati_operazione is not None or _wants_json_response():
            return jsonify({"ok": False, "message": "Invio PEC non riuscito. Verifica destinatario, allegati e configurazione."}), 400
        flash("Invio PEC non riuscito. Verifica destinatario, allegati e configurazione.", "danger")
        return redirect(url_for("email_client.scrivi",
                                a=destinatario, oggetto=oggetto))


# ─────────────────────────────────────────────────────────── Azioni email

@email_client.route("/scrivi/conferma-locale", methods=["POST"])
@_login_required
def conferma_invio_locale():
    """Registra l'invio PEC solo dopo conferma positiva del Local Signer."""
    if (negato := _scrittura_negata()) is not None:
        return negato
    form = request.form
    destinatario = form.get("a", "").strip()
    oggetto = form.get("oggetto", "").strip()
    corpo_testo = form.get("corpo", "").strip()
    id_cliente = form.get("id_cliente", "").strip()
    message_id = form.get("message_id", "").strip()

    if not destinatario or not oggetto or not message_id:
        return jsonify(
            {
                "ok": False,
                "message": "Conferma invio PEC incompleta: destinatario, oggetto e Message-ID sono obbligatori.",
            }
        ), 400
    if _is_legal_notification_subject(oggetto):
        return jsonify(
            {
                "ok": False,
                "message": (
                    "Per notifiche ex L. 53/1994 usa il percorso guidato Notifica ex L. 53/1994: "
                    "servono relata separata, firma digitale, PEC da pubblico elenco e ricevuta completa."
                ),
            }
        ), 400

    try:
        from pct.messaggi import GestioneMessaggi

        db_path = _cfg_path("MESSAGGI_DB", "./messaggi/storico.json")
        gm = GestioneMessaggi(config=None, db_path=db_path)
        msg = gm.registra_email_inviata(
            destinatario=destinatario,
            oggetto=oggetto,
            corpo_testo=corpo_testo,
            id_cliente=id_cliente,
            message_id=message_id,
            note="Invio confermato dal Local Signer del PC dello studio.",
        )
        ge = _get_gestore()
        ge.sincronizza_inviati([msg])
        _audit("email.pec_locale_inviata", f"A: {destinatario} | Ogg: {oggetto[:60]}")
        return jsonify(
            {
                "ok": True,
                "message": "PEC inviata dal PC locale e registrata nello studio.",
                "redirect": url_for("email_client.casella", cartella="INVIATI"),
                "id": msg.id,
            }
        )
    except Exception:
        return jsonify(
            {
                "ok": False,
                "message": "PEC inviata dal PC locale, ma registrazione nello studio non completata. Sincronizza la casella PEC.",
            }
        ), 500


@email_client.route("/<id_email>/cestino", methods=["POST"])
@_login_required
def cestino(id_email: str):
    if (negato := _scrittura_negata()) is not None:
        return negato
    ge = _get_gestore()
    ge.sposta_cestino(id_email)
    cartella = request.form.get("cartella", "INBOX")
    return redirect(url_for("email_client.casella", cartella=cartella))


@email_client.route("/<id_email>/ripristina", methods=["POST"])
@_login_required
def ripristina(id_email: str):
    if (negato := _scrittura_negata()) is not None:
        return negato
    ge = _get_gestore()
    ge.ripristina(id_email)
    return redirect(url_for("email_client.casella", cartella="INBOX"))


@email_client.route("/<id_email>/elimina", methods=["POST"])
@_login_required
def elimina(id_email: str):
    if (negato := _scrittura_negata()) is not None:
        return negato
    ge = _get_gestore()
    ge.elimina_definitivamente(id_email)
    flash("Email eliminata definitivamente.", "success")
    return redirect(url_for("email_client.casella", cartella="CESTINO"))


@email_client.route("/svuota-cestino", methods=["POST"])
@_login_required
def svuota_cestino():
    if (negato := _scrittura_negata()) is not None:
        return negato
    ge = _get_gestore()
    n = ge.svuota_cestino()
    flash(f"Cestino svuotato ({n} email eliminate).", "success")
    return redirect(url_for("email_client.casella", cartella="CESTINO"))


# ─────────────────────────────────────────────────────────── Sync / IMAP

@email_client.route("/api/stats")
@_login_required
def stats_json():
    ge = _get_gestore()
    return jsonify(ge.statistiche())


@email_client.route("/sincronizza", methods=["POST"])
@_login_required
def sincronizza():
    """AJAX — sincronizza la casella IMAP e aggiorna gli esiti PCT."""
    if (negato := _scrittura_negata()) is not None:
        return negato
    try:
        return jsonify(
            _public_sync_payload(
                run_pec_mailbox_sync() or {},
                fallback_message="Sincronizzazione PEC non completata. Verifica la configurazione e riprova.",
                success_message="Sincronizzazione PEC completata.",
            )
        )
    except TenantDataPathError:
        return jsonify({"ok": False, "errore": "Archivio PEC non disponibile per questo studio."}), 409


@email_client.route("/auto-esiti", methods=["POST"])
@_login_required
def auto_esiti():
    """AJAX — aggiorna esiti PCT da email PST già ricevute."""
    if (negato := _scrittura_negata()) is not None:
        return negato
    ge   = _get_gestore()
    log  = _auto_esiti(ge)
    auto_summary = _riassunto_auto_esiti_route(ge, log)
    comm_report = {"trovati": 0, "associati": 0, "duplicati": 0, "errori": 0}
    try:
        from pct.email_client import aggiorna_comunicazioni_cancelleria_da_email

        gf = _get_fascicoli()
        comm_report = aggiorna_comunicazioni_cancelleria_da_email(ge, gf)
    except Exception:
        current_app.logger.exception("Errore comunicazioni cancelleria durante auto-esiti.")
        comm_report["errori"] = 1
    comm_report = {
        "trovati": int(comm_report.get("trovati") or 0),
        "associati": int(comm_report.get("associati") or 0),
        "duplicati": int(comm_report.get("duplicati") or 0),
        "errori": int(comm_report.get("errori") or 0),
    }
    warning = bool(comm_report.get("errori", 0) or auto_summary["errori"])
    if auto_summary["aggiornati"]:
        messaggio = f"{auto_summary['aggiornati']} esiti deposito aggiornati automaticamente."
    else:
        messaggio = "Nessun esito deposito nuovo da collegare ai fascicoli."
    if auto_summary["non_abbinati"]:
        messaggio += f" {auto_summary['non_abbinati']} PEC PST restano in attesa di abbinamento."
    if auto_summary["pst_in_attesa"] and not auto_summary["non_abbinati"]:
        messaggio += f" {auto_summary['pst_in_attesa']} PEC PST restano ancora da verificare."
    if comm_report.get("associati", 0):
        messaggio += f" Comunicazioni di cancelleria collegate: {comm_report.get('associati', 0)}."
    if warning:
        messaggio += " Alcune comunicazioni non sono state elaborate completamente."
    return jsonify({
        "ok": True,
        "warning": warning,
        "messaggio": messaggio,
        "aggiornati": auto_summary["aggiornati"],
        "esiti_aggiornati": auto_summary["aggiornati"],
        "non_abbinati": auto_summary["non_abbinati"],
        "pst_in_attesa": auto_summary["pst_in_attesa"],
        "comunicazioni_aggiornate": comm_report.get("associati", 0),
        "report": comm_report,
        "log": [],
    })


# ─────────────────────────────────────────────────────────── Impostazioni email

@email_client.route("/impostazioni", methods=["GET", "POST"])
@_login_required
def impostazioni():
    """Configurazione account email e IMAP."""
    if request.method != "GET" and (negato := _configurazione_negata()) is not None:
        return negato
    from pct.config_studio import GestioneConfigStudio
    cfg_path = _studio_config_path()
    gs = GestioneConfigStudio(config_path=cfg_path)

    if request.method == "POST":
        f = request.form
        azione = f.get("azione", "salva")

        if azione == "test_smtp":
            return _test_smtp(gs)
        if azione == "test_imap":
            return _test_imap(gs, f)

        # Salva configurazione email (campo smtp in ConfigStudio)
        cfg = gs.config
        smtp = cfg.smtp  # ConfigSMTP

        smtp.host      = f.get("smtp_host", "").strip()
        smtp.port      = int(f.get("smtp_port") or 587)
        smtp.username  = f.get("username", "").strip()
        smtp.from_address = f.get("mittente_email", "").strip()
        smtp.from_name = f.get("mittente_nome", "").strip()
        smtp.use_tls   = f.get("use_tls") == "1"

        # IMAP — salvato nella configurazione PEC se non esiste campo dedicato
        # (usiamo il campo PEC imap per semplicità, oppure annotiamo come attr dinamico)
        imap_host = f.get("imap_host", "").strip()
        imap_port = int(f.get("imap_port") or 993)
        if imap_host and hasattr(cfg.pec, "imap_host"):
            cfg.pec.imap_host = imap_host
            cfg.pec.imap_port = imap_port

        pwd = f.get("password", "").strip()
        if pwd:
            smtp.password = pwd

        try:
            gs.salva(cfg)
            _audit("email.impostazioni_salvate")
            flash("Impostazioni email salvate.", "success")
        except Exception:
            flash("Salvataggio impostazioni PEC non riuscito. Verifica i dati e riprova.", "danger")

        return redirect(url_for("email_client.impostazioni"))

    # Parametri della casella: sezione React di EmailPecPage.
    return render_react_shell_response("email/impostazioni")


# ─────────────────────────────────────────────────────────── API stats

@email_client.route("/impostazioni/reset-smtp", methods=["POST"])
@_login_required
def reset_smtp():
    """Azzera la configurazione SMTP e salva i valori di default."""
    if (negato := _configurazione_negata()) is not None:
        return negato
    from pct.config_studio import GestioneConfigStudio, ConfigSMTP
    cfg_path = _studio_config_path()
    gs = GestioneConfigStudio(config_path=cfg_path)
    cfg = gs.config

    # Recupera il nome dello studio per usarlo come from_name di default
    studio_nome = getattr(getattr(cfg, "studio", None), "nome", "Studio Legale")

    cfg.smtp = ConfigSMTP(
        host="",
        port=587,
        username="",
        password="",
        from_address="",
        from_name=studio_nome,
        use_tls=True,
    )

    try:
        gs.aggiorna(cfg)
        _audit("email.smtp_reset", "Configurazione SMTP azzerata dall'interfaccia web")
        return jsonify({"ok": True, "messaggio": "Configurazione SMTP azzerata. Inserisci le nuove credenziali e salva."})
    except Exception:
        return jsonify({"ok": False, "errore": "Reset non completato. Verifica la configurazione e riprova."})


# ─────────────────────────────────────────────────────────── Privati

def _sync_inviati(ge) -> None:
    """Importa le email inviate da messaggi.py nella casella inviati."""
    try:
        from pct.messaggi import GestioneMessaggi, CanaleMsggio
        db_path = _cfg_path("MESSAGGI_DB", "./messaggi/storico.json")
        gm = GestioneMessaggi(config=None, db_path=db_path)
        inviati = [
            m for m in gm.tutti(canale=CanaleMsggio.EMAIL)
            if m.stato.value in ("INVIATO", "CONSEGNATO", "LETTO")
        ]
        ge.sincronizza_inviati(inviati)
    except MAILBOX_STORAGE_ERRORS:
        raise
    except Exception:
        pass


def _auto_esiti(ge) -> list:
    """Aggiorna gli EsitoDepositoPCT nei fascicoli dalle email PST."""
    try:
        from pct.email_client import aggiorna_esiti_da_email
        gf = _get_fascicoli()
        return aggiorna_esiti_da_email(ge, gf)
    except Exception:
        return ["Auto-esiti non completati. Verifica la casella PEC e riprova."]


def _riassunto_auto_esiti_route(ge, log: list[str]) -> dict:
    from pct.email_client import riassunto_auto_esiti

    summary = riassunto_auto_esiti(log)
    summary["pst_in_attesa"] = sum(
        1 for em in ge._carica().values()
        if em.e_pst and not em.auto_registrata
    )
    return summary


def _test_smtp(gs) -> "Response":
    """Test connessione SMTP (AJAX)."""
    import ssl as _ssl
    f = request.form
    host  = f.get("smtp_host", "").strip()
    port  = int(f.get("smtp_port") or 587)
    user  = f.get("username", "").strip()
    pwd   = f.get("password", "").strip()
    tls   = f.get("use_tls") == "1"
    if not host or not user or not pwd:
        return jsonify({"ok": False, "errore": "Compilare host, username e password."})
    try:
        ctx = _ssl.create_default_context()
        if port == 465:
            s = _SMTP_SSLv4(host, port, context=ctx, timeout=10)
        else:
            s = _SMTPv4(host, port, timeout=10)
            if tls:
                s.starttls(context=ctx)
        s.login(user, pwd)
        s.quit()
        return jsonify({"ok": True, "messaggio": f"Connessione SMTP a {host}:{port} OK."})
    except Exception:
        return jsonify({"ok": False, "errore": "Connessione SMTP non riuscita. Verifica host, porta, TLS e credenziali."})


def _test_imap(gs, f) -> "Response":
    """Test connessione IMAP (AJAX)."""
    import imaplib as _imap
    host  = f.get("imap_host", "").strip()
    port  = int(f.get("imap_port") or 993)
    user  = f.get("username", "").strip()
    pwd   = f.get("password", "").strip()
    ssl_  = f.get("imap_ssl") == "1"
    if not host or not user or not pwd:
        return jsonify({"ok": False, "errore": "Compilare host IMAP, username e password."})
    try:
        if ssl_:
            m = _imap.IMAP4_SSL(host, port)
        else:
            m = _imap.IMAP4(host, port)
        m.login(user, pwd)
        m.logout()
        return jsonify({"ok": True, "messaggio": f"Connessione IMAP a {host}:{port} OK."})
    except Exception:
        return jsonify({"ok": False, "errore": "Connessione IMAP non riuscita. Verifica host, porta, SSL e credenziali."})
