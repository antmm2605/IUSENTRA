"""Identità e backend del registro: configurazione nativa, nessun ripiego su errori."""
from pathlib import Path
import os

from flask import current_app, g, has_app_context, has_request_context
from pct.postgres_runtime_support import database_config_to_dsn
from web.services.tenant_paths import TenantDataPathError, CROSS_STUDIO_DATA_MESSAGE

PATH_KEY = "REGISTRO_LETTURE_DB"
DSN_KEY = "IUSENTRA_REGISTRO_LETTURE_DSN"


class RegistroLettureContextError(RuntimeError):
    """Configurazione del proprietario assente o incoerente; nessun archivio alternativo."""


def _multi():
    return bool(has_app_context() and (
        current_app.config.get("MULTI_TENANT") or getattr(g, "multi_tenant_enabled", False)))


def _tenant():
    tenant = getattr(g, "tenant", None) if has_app_context() else None
    if has_app_context() and getattr(g, "tenant_context_missing", False):
        raise TenantDataPathError(CROSS_STUDIO_DATA_MESSAGE)
    if _multi() and (not has_request_context() or tenant is None):
        raise TenantDataPathError(CROSS_STUDIO_DATA_MESSAGE)
    if tenant is not None:
        slug = str(getattr(tenant, "slug", "") or "").strip()
        declared = str(getattr(g, "tenant_context_slug", "") or "").strip()
        if not slug or (declared and declared != slug):
            raise TenantDataPathError(CROSS_STUDIO_DATA_MESSAGE)
    return tenant


def tenant_corrente():
    """Il tenant risolto dal server; lo studio singolo non dipende da sessione o utente."""
    tenant = _tenant()
    return str(tenant.slug).strip() if tenant is not None else "single-studio"


def _paths(paths):
    explicit = dict(paths or {})
    if explicit:
        # I job interni passano la mappa ottenuta dal gestore studi. In una
        # richiesta rimane obbligatorio il contesto e il confine della root.
        if has_request_context():
            tenant = _tenant()
            owner = str(explicit.get("_TENANT_LETTURE_ID") or "").strip()
            if tenant is not None and owner and owner != str(tenant.slug).strip():
                raise TenantDataPathError(CROSS_STUDIO_DATA_MESSAGE)
        elif _multi() and explicit.get("_TENANT_DATABASE_CONFIG") is None:
            raise RegistroLettureContextError("Configurazione del backend dello studio non disponibile.")
        return explicit
    _tenant()
    if not has_app_context():
        raise RegistroLettureContextError("Percorso del registro non configurato.")
    configured = dict(getattr(g, "data_paths", {}) or {})
    if configured:
        return configured
    if _multi():
        raise TenantDataPathError(CROSS_STUDIO_DATA_MESSAGE)
    return {key: current_app.config.get(key) for key in
            (PATH_KEY, "FASCICOLI_DB", "FASCICOLI_DB_PATH", "STUDIO_DB", DSN_KEY)
            if current_app.config.get(key)}


def percorso_registro(paths=None):
    values = _paths(paths)
    path = str(values.get(PATH_KEY) or "").strip()
    if not path:
        anchor = str(values.get("FASCICOLI_DB") or values.get("FASCICOLI_DB_PATH") or "").strip()
        studio = str(values.get("STUDIO_DB") or "").strip()
        if studio:
            path = str(Path(studio).expanduser().resolve().parent / "intelligence" / "registro_letture.db")
        elif anchor:
            path = str(Path(anchor).expanduser().resolve().parent.parent / "intelligence" / "registro_letture.db")
        else:
            raise RegistroLettureContextError("Percorso del registro non configurato.")
    if has_request_context() and _multi():
        from web.services.tenant_isolation_runtime import assert_tenant_data_path
        return assert_tenant_data_path(path, key=PATH_KEY)
    if values.get("STUDIO_DB") and values.get("_TENANT_DATABASE_CONFIG") is not None:
        root = Path(values["STUDIO_DB"]).expanduser().resolve().parent
        if not Path(path).expanduser().resolve().is_relative_to(root):
            raise TenantDataPathError(CROSS_STUDIO_DATA_MESSAGE)
    return str(Path(path).expanduser().resolve())


def _mode(database):
    raw = str(getattr(database, "mode", "") or "").strip().upper()
    aliases = {"LOCAL": "JSON", "FILESYSTEM": "JSON", "SQLITE3": "SQLITE", "POSTGRES": "POSTGRESQL"}
    value = aliases.get(raw, raw)
    if value not in {"JSON", "SQLITE", "POSTGRESQL"}:
        raise RegistroLettureContextError("Backend del registro non configurato o non supportato.")
    return value


def database_del_tenant(tenant):
    """Valida il dato nativo prima della property storica con ripiego SQLite."""
    from pct.tenant import DatabaseConfig

    missing = object()
    raw = getattr(tenant, "db_config", missing)
    captured = getattr(tenant, "_registro_db_config_grezzo", None)
    if captured is not None and raw is captured[0] and raw == captured[1]:
        raw = captured[2]
    if raw is missing:
        database = getattr(tenant, "database", None)
    elif isinstance(raw, DatabaseConfig):
        database = raw
    elif raw is None:
        database = DatabaseConfig()
    elif isinstance(raw, (str, dict)):
        data = {"mode": raw} if isinstance(raw, str) else dict(raw)
        mode = data.get("mode")
        def empty(value):
            return value is None or (isinstance(value, str) and not value.strip())
        if empty(mode):
            for key in ("db_mode", "database_mode", "tipo", "engine"):
                if key in data and not empty(data[key]):
                    mode = data[key]
                    break
        data["mode"] = "SQLITE" if empty(mode) else mode
        database = DatabaseConfig(**{
            key: value for key, value in data.items()
            if key in DatabaseConfig.__dataclass_fields__
        })
    else:
        raise RegistroLettureContextError("Configurazione del backend dello studio non valida.")
    if database is None:
        raise RegistroLettureContextError("Configurazione del backend dello studio non disponibile.")
    if _mode(database) == "POSTGRESQL":
        try:
            dsn = database_config_to_dsn(database)
        except (TypeError, ValueError) as exc:
            raise RegistroLettureContextError("Configurazione PostgreSQL del registro non valida.") from exc
        if not dsn:
            raise RegistroLettureContextError("Configurazione PostgreSQL del registro incompleta.")
    return database


def postgres_dsn(paths=None):
    values = _paths(paths)
    native = values.get("_TENANT_DATABASE_CONFIG")
    tenant = _tenant() if has_request_context() else None
    request_database = database_del_tenant(tenant) if tenant is not None else None
    if native is not None and request_database is not None:
        # La configurazione dei percorsi non può selezionare un altro backend
        # rispetto al tenant già risolto dal middleware.
        if _mode(native) != _mode(request_database):
            raise RegistroLettureContextError("Backend del registro discordante con lo studio.")
        if _mode(native) == "POSTGRESQL":
            if database_config_to_dsn(native) != database_config_to_dsn(request_database):
                raise RegistroLettureContextError("Backend del registro discordante con lo studio.")
    database = native if native is not None else request_database
    owner_selected = database is not None
    if database is None and has_app_context() and not _multi():
        database = current_app.config.get("TENANT_DATABASE_CONFIG")
    if tenant is not None and database is None:
        raise RegistroLettureContextError("Configurazione del backend dello studio non disponibile.")
    if database is not None:
        mode = _mode(database)
        if mode == "POSTGRESQL":
            dsn = database_config_to_dsn(database)
            if not dsn:
                raise RegistroLettureContextError("Configurazione PostgreSQL del registro incompleta.")
            return dsn
        if owner_selected:
            return ""
    # Override documentato per installazioni singole o chiamate server senza
    # proprietario SQL esplicito. Non sostituisce mai il database di un tenant.
    configured = values.get(DSN_KEY)
    if not configured and has_app_context() and not _multi():
        configured = current_app.config.get(DSN_KEY)
    if not configured and not _multi():
        configured = os.environ.get(DSN_KEY)
    if configured:
        return str(configured).strip()
    if has_app_context() and str(current_app.config.get("STORAGE_MODE_DEFAULT") or "").upper() in {"POSTGRES", "POSTGRESQL"}:
        raise RegistroLettureContextError("Configurazione PostgreSQL del registro non disponibile.")
    return ""


def risolvi_registro(paths=None):
    return percorso_registro(paths), postgres_dsn(paths)


def sola_lettura_richiesta(requested=False):
    return bool(requested or (has_request_context() and getattr(g, "_registro_letture_consultivo", False)))


def configura_proprieta_legacy(registro, paths=None):
    """La guardia legge la configurazione solo quando trova una coincidenza."""
    registry_path = dict(paths or {}).get("_TENANTS_REGISTRY")
    if not registry_path and has_app_context():
        registry_path = current_app.config.get("TENANTS_REGISTRY")
    from pct.registro_letture.proprieta_legacy_config import proprietario_legacy_esplicito

    registro._proprietario_legacy_esplicito = lambda: proprietario_legacy_esplicito(
        registry_path=registry_path, db_path=registro.db_path,
        postgres_dsn=registro.postgres_dsn)
    return registro
