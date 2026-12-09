"""Verifica puntuale del proprietario dichiarato, senza autoriparare il registry."""
import json
from pathlib import Path

from pct.postgres_runtime_support import database_config_to_dsn
from pct.tenant import DatabaseConfig, StudioLegale

from .proprieta_legacy import OWNER_LEGACY


def proprietario_legacy_esplicito(*, registry_path, db_path, postgres_dsn=""):
    """La configurazione server deve dichiarare identità e stesso backend.

    Non cerca alias e non istanzia GestioneTenant, il cui caricamento può
    autoriparare file. Si consultano soltanto i metadati configurati dal server.
    Nessun errore di lettura/configurazione viene convertito in assenza.
    """
    if not registry_path:
        return False
    path = Path(registry_path)
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("Registro studi non valido per la verifica della proprietà.")
    declaration = raw.get(OWNER_LEGACY)
    if declaration is None:
        return False
    if not isinstance(declaration, dict):
        raise ValueError("Dichiarazione del proprietario del registro non valida.")
    studio = StudioLegale.from_dict(declaration)
    if studio.slug != OWNER_LEGACY or not str(declaration.get("id") or "").strip():
        raise ValueError("Identità dichiarata del proprietario discordante.")
    configured = declaration.get("db_config", declaration.get("database"))
    if not isinstance(configured, dict) or not configured.get("mode"):
        return False  # Una configurazione implicita non prova un proprietario distinto.
    mode = str(configured["mode"]).strip().upper()
    if mode not in {"POSTGRES", "POSTGRESQL", "SQLITE", "SQLITE3", "JSON", "LOCAL", "FILESYSTEM"}:
        raise ValueError("Backend dichiarato del proprietario non supportato.")
    database = DatabaseConfig(**{key: value for key, value in configured.items()
                                 if key in DatabaseConfig.__dataclass_fields__})
    if mode in {"POSTGRES", "POSTGRESQL"}:
        declared = database_config_to_dsn(database)
        if not declared:
            raise ValueError("Backend dichiarato del proprietario incompleto.")
        return bool(postgres_dsn and declared == str(postgres_dsn))
    if mode not in {"SQLITE", "SQLITE3", "JSON", "LOCAL", "FILESYSTEM"}:
        raise ValueError("Backend dichiarato del proprietario non supportato.")
    if postgres_dsn:
        return False
    # Stessa risoluzione dichiarativa di GestioneTenant._data_dir; niente
    # data_dir()/reconcile_storage_aliases(), che effettuano copie sul disco.
    key = str(studio.storage_key or "").strip()
    directory = str((studio.db_config or {}).get("directory_dati", "") or "").strip()
    if key:
        root = Path(key) if Path(key).is_absolute() else path.parent / "tenants" / key
    elif directory:
        root = Path(directory)
    else:
        root = path.parent / "tenants" / OWNER_LEGACY
    expected = root / "intelligence" / "registro_letture.db"
    return expected.resolve() == Path(db_path).resolve()
