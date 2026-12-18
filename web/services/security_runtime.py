"""Browser security bootstrap for Flask sessions, headers, and CSRF."""

from __future__ import annotations

import secrets
from collections.abc import Mapping
from datetime import timedelta
from urllib.parse import urlparse

from flask import Flask, abort, request, session

from core.security.headers import apply_security_headers as apply_core_security_headers
from core.security.headers import csp_nonce


_INSECURE_SECRET_MARKERS = (
    "dev-secret-pct-2024",
    "changeme",
    "change-me",
    "example",
    "inserisci",
    "placeholder",
)

_CSRF_PROTECTED_ENDPOINTS = {
    "api_v1_react.fascicolo_regia_carica_ricevuta",
    "api_editor_rtf",
    "api_editor_lingua",
    "login",
    "login_2fa",
    # Pagina React di accesso: stessi controlli CSRF di /login e /login/2fa.
    "api_v1_accesso_pubblico.accesso_login",
    "api_v1_accesso_pubblico.accesso_login_2fa",
    # «logout» non è qui: un token scaduto o una shell ripristinata dalla cache (frequente su
    # mobile) facevano rispondere 400 e l'utente non riusciva a uscire. Il logout resta protetto
    # dal controllo d'origine generale qui sotto (richieste da altri siti respinte).
    "profilo",
    "nuovo_utente",
    "modifica_utente",
    "elimina_utente",
    "permessi_utente",
    "admin.esci_impersonazione",
    "api_v1_piattaforma.azione",
    "api_v1_documenti_ai.upload_documento_ai",
    "api_v1_documenti_ai.cerca_documento_ai",
    "api_v1_documenti_ai.aggiorna_indice_lex",
    "api_v1_documenti_ai.riprova_errori_indice_lex",
    "api_v1_documenti_ai.aggiorna_catalogazione_documentale_fascicolo",
    "api_v1_documenti_ai.revisione_catalogazione_documentale",
    "api_v1_editor_ai.editor_ai_genera",
    "api_v1_editor_ai.editor_ai_proponi_modifiche",
    "api_v1_editor_ai.editor_ai_accetta_modifica",
    "api_v1_editor_ai.editor_ai_rifiuta_modifica",
    "api_v1_editor_ai.editor_ai_export",
    "api_v1_react.utenti_nuovo_crea",
    "api_v1_react.utenti_aggiorna_stato",
    "api_v1_react.utenti_aggiorna_ruolo",
    "api_v1_react.utenti_reset_password",
    "api_v1_react.utenti_aggiorna_profilo",
    "api_v1_react.profili_page_update",
    "api_v1_react.backup_crea",
    "api_v1_react.backup_verifica",
    "api_v1_react.fatturazione_nuova_crea",
    "api_v1_react.fatturazione_aggiorna_stato",
    "api_v1_react.fatturazione_annulla",
    "api_v1_react.fatturazione_segna_pagata",
    "api_v1_react.preventivi_nuovo_crea",
    "api_v1_react.preventivi_conferimento_nuovo_crea",
    "api_v1_react.preventivi_aggiorna_stato",
    "api_v1_react.preventivi_conferimento_aggiorna_stato",
    "api_v1_react.incassi_pagamenti_registra_incasso",
    "api_v1_react.incassi_pagamenti_aggiorna_stato",
    "api_v1_react.incassi_pagamenti_collega",
    "api_v1_react.incassi_pagamenti_link_pagamento",
    "api_v1_react.compensi_forensi_calcola",
    "api_v1_react.tariffario_calcola_page",
    "api_v1_react.sito_studio_articolo_modifica_salva",
    "api_v1_react.sito_studio_contatto_collega",
    "api_v1_react.sito_studio_prenotazione_stato",
    "api_v1_react.impostazioni_page_update",
    "api_v1_react.impostazioni_page_test",
    "api_v1_react.impostazioni_page_ai_bootstrap",
    "api_v1_react.impostazioni_notifiche_link",
    "api_v1_react.impostazioni_notifiche_invia",
    "api_v1_react.impostazioni_notifiche_promemoria_domani",
    "api_v1_react.impostazioni_calendari_crea_profilo",
    "api_v1_react.impostazioni_calendari_sincronizza",
    "api_v1_react.impostazioni_calendari_stato",
    "api_v1_react.impostazioni_calendari_elimina",
    "api_v1_react.impostazioni_calendari_rigenera_link",
    "api_v1_react.calendari_demo_connect",
    "api_v1_react.calendari_google_connect",
    "api_v1_react.calendari_microsoft_connect",
    "api_v1_react.calendari_apple_connect",
    "api_v1_react.calendari_webcal_connect",
    "api_v1_react.calendari_account_sync",
    "api_v1_react.calendari_account_disconnect",
    "api_v1_react.calendari_calendar_toggle",
    "api_v1_react.calendari_conflict_resolve",
    "api_v1_client_portal.studio_settings_update",
    "api_v1_client_portal.studio_invite_create",
    "api_v1_client_portal.studio_invite_revoke",
    "api_v1_client_portal.studio_message_create",
    "api_v1_client_portal.studio_document_request_create",
    "api_v1_client_portal.studio_signature_request_create",
    "api_v1_client_portal.studio_appointment_create",
    "api_v1_client_portal.studio_evidence_pack_create",
    "api_v1_client_portal.public_invite_accept",
    "api_v1_client_portal.public_profile_update",
    "api_v1_client_portal.public_preferences_update",
    "api_v1_client_portal.public_consent_update",
    "api_v1_client_portal.public_message_create",
    "api_v1_client_portal.public_document_upload",
    "api_v1_client_portal.public_signature_complete",
    "api_v1_client_portal.public_appointment_update",
    "api_v1_client_portal.public_notification_read",
    "api_v1_client_portal.public_questionnaire_submit",
    "api_v1_client_portal.public_survey_submit",
    "api_v1_portale_token.portale_privacy_consenso",
    "api_v1_portale_token.portale_lex_audio",
    "api_topbar.api_studio_lex_audio",
    "api_topbar.api_studio_lex_colloquio",
    "api_v1_portale_token.portale_documenti_upload",
    "api_v1_portale_token.portale_preventivo_accetta",
    "api_v1_portale_token.portale_conferimento_firma",
    "api_v1_portale_token.portale_anagrafica_aggiorna",
    "api_v1_portale_token.pagamento_avvia",
    "api_push_notifications.subscribe",
    "api_push_notifications.unsubscribe",
    "api_push_notifications.test_push",
    }

_UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}

_DOCUMENT_PREVIEW_ENDPOINTS = frozenset(
    {
        "api_v1_react.email_source_attachment",
        "email_client.allegato",
        "email_ordinaria.allegato",
        "visualizza_documento",
    }
)

# Le anteprime possono contenere dati provenienti da PEC e documenti di terzi.
# Il solo script ammesso e' il visualizzatore PDF statico, necessario per zoom e
# navigazione su mobile; nessun inline script/event handler puo' essere eseguito.
DOCUMENT_PREVIEW_CSP = "; ".join(
    (
        "default-src 'none'",
        "script-src 'self'",
        "style-src 'unsafe-inline'",
        "img-src 'self' data: blob:",
        "font-src 'none'",
        "connect-src 'none'",
        "media-src 'none'",
        "object-src 'none'",
        "frame-src 'none'",
        "frame-ancestors 'self'",
        "base-uri 'none'",
        "form-action 'none'",
    )
)


def _as_bool(value: object, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def _looks_like_placeholder(secret: str, *, testing: bool) -> bool:
    if not secret:
        return True
    lowered = secret.strip().lower()
    if testing:
        return False
    if len(secret.strip()) < 32:
        return True
    return any(marker in lowered for marker in _INSECURE_SECRET_MARKERS)


def _csrf_token_value() -> str:
    token = session.get("_csrf_token", "")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


def csrf_token_sessione() -> str:
    """Token CSRF della sessione corrente (creato se manca), come nei template."""
    return _csrf_token_value()


def _chiave_persistente() -> str:
    import os
    from pathlib import Path

    radice = str(os.getenv("PCT_DATA_DIR") or "").strip()
    if not radice:
        # Senza cartella dati dichiarata non si scrive nulla (Path("") sarebbe la
        # cartella corrente, cioè la copia di lavoro del codice).
        return ""
    cartella = Path(radice).expanduser()
    if not cartella.is_dir():
        return ""
    percorso = cartella / ".chiave_sessioni"
    try:
        if percorso.exists():
            valore = percorso.read_text(encoding="utf-8").strip()
            if len(valore) >= 64:
                return valore
        valore = secrets.token_hex(32)
        descrittore = os.open(str(percorso), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descrittore, "w", encoding="utf-8") as file:
            file.write(valore)
        return valore
    except FileExistsError:
        # Un altro worker l'ha appena creata: si legge la sua.
        try:
            return percorso.read_text(encoding="utf-8").strip()
        except OSError:
            return ""
    except OSError:
        return ""


def apply_security_defaults(app: Flask, config: Mapping[str, object] | None = None) -> None:
    """Apply cookie/session defaults and resolve a safe secret key."""

    cfg = dict(config or {})
    testing = _as_bool(cfg.get("TESTING"), default=False)
    configured_secret = str(
        cfg.get("SECRET_KEY")
        or cfg.get("PCT_SECRET_KEY")
        or ""
    ).strip()
    if _looks_like_placeholder(configured_secret, testing=testing):
        # Senza PCT_SECRET_KEY ogni worker generava una chiave diversa: sessioni,
        # token di reset e credenziali cifrate non valevano da un worker all'altro
        # né dopo un riavvio. Si usa una chiave generata una volta e conservata
        # nella cartella dati (permessi 0600), condivisa da tutti i worker.
        persistente = "" if testing else _chiave_persistente()
        configured_secret = persistente or secrets.token_hex(32)
        app.config["SECRET_KEY_EPHEMERAL"] = not persistente
        app.config["SECRET_KEY_PERSISTED"] = bool(persistente)
    else:
        app.config["SECRET_KEY_EPHEMERAL"] = False

    app.secret_key = configured_secret
    app.config["SECRET_KEY"] = configured_secret
    app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(hours=8)
    app.config["SESSION_COOKIE_NAME"] = str(
        cfg.get("SESSION_COOKIE_NAME") or "iusentra_session"
    )
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["SESSION_COOKIE_SECURE"] = _as_bool(
        cfg.get("PCT_HTTPS"), default=False
    )
    app.config["SESSION_REFRESH_EACH_REQUEST"] = True
    app.config["ENABLE_BROWSER_CSRF"] = _as_bool(
        cfg.get("ENABLE_BROWSER_CSRF"),
        default=not testing,
    )
    app.config["ENABLE_SECURITY_HEADERS"] = _as_bool(
        cfg.get("ENABLE_SECURITY_HEADERS"),
        default=True,
    )


def register_security_runtime(app: Flask) -> None:
    """Register CSRF protection for sensitive routes and security headers."""

    # Nonce CSP dei blocchi <script> in linea: funzione globale, così è
    # disponibile anche nelle macro e nei template inclusi senza contesto.
    app.jinja_env.globals["csp_nonce"] = csp_nonce

    @app.context_processor
    def inject_security_template_context():
        return {"csrf_token": _csrf_token_value()}

    @app.before_request
    def protect_sensitive_post_routes():
        if request.method not in _UNSAFE_METHODS:
            return None
        if not app.config.get("ENABLE_BROWSER_CSRF", True):
            return None
        if not request.endpoint or request.endpoint not in _CSRF_PROTECTED_ENDPOINTS:
            # Tutte le altre scritture con la sessione dello studio: se il browser
            # dichiara da dove arriva la richiesta, deve essere questa applicazione.
            if session.get("user_id") and _origine_dichiarata_estranea():
                abort(400, "Richiesta non valida: proviene da un sito diverso da IUSENTRA.")
            return None

        expected = session.get("_csrf_token", "")
        provided = (
            request.form.get("_csrf_token")
            or request.headers.get("X-CSRF-Token")
            or ""
        )
        if expected and provided and secrets.compare_digest(expected, provided):
            return None
        if _same_origin_request():
            return None
        abort(400, "Richiesta non valida: conferma di sicurezza mancante o non valida.")

    @app.after_request
    def apply_security_headers(response):
        if not app.config.get("ENABLE_SECURITY_HEADERS", True):
            return response
        response = apply_core_security_headers(response, app)
        pdf_reader = response.headers.pop("X-Iusentra-Pdf-Reader", None) == "1"
        if request.endpoint in _DOCUMENT_PREVIEW_ENDPOINTS or pdf_reader:
            csp = DOCUMENT_PREVIEW_CSP
            if pdf_reader:
                # Solo il nostro HTML PDF interno può chiamare endpoint autenticati
                # same-origin: OCR pagina, salvataggio rotazione e futuri comandi
                # del lettore. Le anteprime di terzi restano isolate.
                source = request.host_url.rstrip("/")
                csp = csp.replace("connect-src 'none'", "connect-src " + source)
            response.headers["Content-Security-Policy"] = csp
            response.headers["Referrer-Policy"] = "no-referrer"
        return response


def _same_origin_request() -> bool:
    expected = urlparse(request.host_url)
    for header in ("Origin", "Referer"):
        raw = request.headers.get(header, "").strip()
        if not raw:
            continue
        parsed = urlparse(raw)
        if parsed.scheme == expected.scheme and parsed.netloc == expected.netloc:
            return True
    return False


def _origine_dichiarata_estranea() -> bool:
    """Vero se Origin o Referer sono presenti e indicano un sito diverso da questo.

    Si confronta solo il nome host: porta e schema possono differire dietro il
    proxy (Caddy, Nginx) senza che la richiesta arrivi da un altro sito.
    """
    atteso = (urlparse(request.host_url).hostname or "").lower()
    for header in ("Origin", "Referer"):
        raw = request.headers.get(header, "").strip()
        if not raw or raw == "null":
            continue
        host = (urlparse(raw).hostname or "").lower()
        return bool(host) and host != atteso
    return False
