"""Bridge operativo per la pagina React dei backup."""

from __future__ import annotations

import json
from hashlib import sha256
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from pct.backup import StatoBackup, TipoBackup, backup_operations_disabled


_COMPONENT_LABELS = {
    "agenda": "Agenda",
    "clienti": "Clienti",
    "fascicoli": "Fascicoli",
    "messaggi": "Messaggi",
    "documenti": "Documenti",
}
_CREATE_KEYS = {"type", "components", "note", "confirm"}
_VERIFY_KEYS = {"backupId", "confirm"}
_RESTORE_KEYS = {"backupId", "folder", "components", "overwrite", "confirm", "includeBase"}


def _iso_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _text(value: Any) -> str:
    return str(value or "").strip()


def _enum(value: Any) -> str:
    return _text(getattr(value, "value", value))


def _can(user: Any, permission: str) -> bool:
    checker = getattr(user, "ha_permesso", None)
    return bool(callable(checker) and checker(permission))


def _backup_creation_disabled() -> bool:
    try:
        from flask import current_app, has_app_context

        if has_app_context():
            return backup_operations_disabled(current_app.config)
    except Exception:
        pass
    return backup_operations_disabled()


def _safe_number(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _size_mb(bytes_value: Any) -> float:
    return round(_safe_number(bytes_value) / 1024 / 1024, 2)


def _tone_for_state(state: str) -> str:
    if state == StatoBackup.OK.value:
        return "success"
    if state == StatoBackup.FALLITO.value:
        return "danger"
    if state == StatoBackup.CORROTTO.value:
        return "warning"
    return "neutral"


def _state_label(state: str) -> str:
    return {
        StatoBackup.OK.value: "Completato",
        StatoBackup.FALLITO.value: "Fallito",
        StatoBackup.CORROTTO.value: "Da verificare",
    }.get(state, state or "Stato non indicato")


def _record(row: Any) -> dict[str, Any]:
    record_id = _text(getattr(row, "id", ""))
    file_name = Path(_text(getattr(row, "percorso_file", ""))).name
    state = _enum(getattr(row, "stato", ""))
    can_download = bool(record_id and state == StatoBackup.OK.value)
    return {
        "id": record_id,
        "createdAt": _text(getattr(row, "timestamp", "")),
        "scheduledDay": _text(getattr(row, "giorno_pianificato", "")),
        "type": _enum(getattr(row, "tipo", "")),
        "state": state,
        "stateLabel": _state_label(state),
        "stateTone": _tone_for_state(state),
        "fileName": file_name,
        "sizeMb": _size_mb(getattr(row, "dimensione_bytes", 0)),
        "filesCount": _safe_number(getattr(row, "num_file", 0)),
        "components": [_text(item) for item in list(getattr(row, "componenti", []) or []) if _text(item)],
        "encrypted": bool(getattr(row, "cifrato", False)),
        "note": _text(getattr(row, "nota", "")),
        "error": _text(getattr(row, "errore", "")),
        "downloadHref": f"/backup/{record_id}/scarica" if can_download else "",
        "restoreHref": f"/backup/{record_id}/ripristina" if can_download else "",
    }


def _available_components(manager: Any) -> list[str]:
    configured = getattr(manager, "_percorsi", {}) or {}
    if isinstance(configured, dict) and configured:
        return [str(key) for key in configured.keys() if _text(key)]
    return list(_COMPONENT_LABELS.keys())


def _component_options(manager: Any) -> list[dict[str, Any]]:
    configured = set(_available_components(manager))
    config = getattr(manager, "config", None)
    options: list[dict[str, Any]] = []
    for key in _COMPONENT_LABELS:
        enabled = bool(getattr(config, f"includi_{key}", True))
        options.append(
            {
                "id": key,
                "label": _COMPONENT_LABELS[key],
                "available": key in configured,
                "enabled": enabled and key in configured,
            }
        )
    for key in configured - set(_COMPONENT_LABELS):
        options.append({"id": key, "label": key.replace("_", " ").title(), "available": True, "enabled": True})
    return options


def _status(manager: Any, records: list[dict[str, Any]]) -> dict[str, Any]:
    stats = manager.statistiche() if hasattr(manager, "statistiche") else {}
    config = getattr(manager, "config", None)
    return {
        "total": int(stats.get("totale", len(records)) or 0),
        "completed": int(stats.get("ok", 0) or 0),
        "failed": int(stats.get("falliti", 0) or 0),
        "corrupted": int(stats.get("corrotti", 0) or 0),
        "totalSizeMb": float(stats.get("dimensione_totale_mb", 0) or 0),
        "lastBackupAt": _text(stats.get("ultimo", "")),
        "automaticEnabled": bool(getattr(config, "backup_abilitato", False)),
        "frequency": _enum(getattr(config, "frequenza", "")),
        "scheduledTime": _text(getattr(config, "ora_esecuzione", "")),
        "maxBackups": _safe_number(getattr(config, "max_backup", 0)),
        "configuredComponents": _component_options(manager),
    }


def _integrity(records: list[dict[str, Any]]) -> dict[str, Any]:
    corrupted = [record for record in records if record["state"] == StatoBackup.CORROTTO.value]
    latest = records[0] if records else {}
    return {
        "available": bool(records),
        "state": "attention" if corrupted else "ok" if records else "empty",
        "label": "Verifiche con anomalie" if corrupted else "Nessuna anomalia registrata" if records else "Nessun backup verificabile",
        "lastCheckedAt": "",
        "checkedBackupId": _text(latest.get("id", "")),
        "corruptedCount": len(corrupted),
    }


def _contracts() -> dict[str, Any]:
    return {
        "mock_fallback": False,
        "writes": "json_api",
        "route_owner": "react_shell",
        "operational": True,
        "restore_migrated": False,
    }


def _actions(current_user: Any) -> dict[str, Any]:
    backups_disabled = _backup_creation_disabled()
    can_execute = _can(current_user, "backup.esegui") and not backups_disabled
    can_read = _can(current_user, "backup.leggi")
    return {
        "canCreate": can_execute,
        "canVerify": can_execute,
        "canDownload": can_read,
        "canRestore": False,
        "backupDisabled": backups_disabled,
        "createEndpoint": "/api/v1/ui/backup/crea",
        "verifyEndpoint": "/api/v1/ui/backup/verifica",
        "legacyHref": "/backup",
    }


def build_react_backup_payload(
    *,
    get_backup: Callable[[], Any],
    current_user: Any,
) -> dict[str, Any]:
    manager = get_backup()
    records = [_record(row) for row in manager.tutti()]
    return {
        "ok": True,
        "source": "repository_reali",
        "generated_at": _iso_now(),
        "contracts": _contracts(),
        "status": _status(manager, records),
        "backups": records,
        "integrity": _integrity(records),
        "actions": _actions(current_user),
        "warnings": [
            {
                "code": "restore_non_migrato",
                "message": "Il ripristino richiede una procedura protetta di assistenza.",
            },
            {
                "code": "delete_non_migrato",
                "message": "La cancellazione delle copie non e' disponibile da questa scheda.",
            },
        ],
    }


def build_react_backup_error_payload(message: str = "Backup non disponibile.") -> dict[str, Any]:
    return {
        "ok": False,
        "source": "errore_controllato",
        "generated_at": _iso_now(),
        "contracts": _contracts(),
        "status": {},
        "backups": [],
        "integrity": {"available": False, "state": "error", "label": "Verifica non disponibile"},
        "actions": {
            "canCreate": False,
            "canVerify": False,
            "canDownload": False,
            "canRestore": False,
            "createEndpoint": "/api/v1/ui/backup/crea",
            "verifyEndpoint": "/api/v1/ui/backup/verifica",
            "legacyHref": "/backup",
        },
        "warnings": [{"code": "backup_errore_controllato", "message": message}],
    }


def _result(
    *,
    ok: bool,
    message: str,
    errors: dict[str, str] | None = None,
    backup: dict[str, Any] | None = None,
    integrity: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "ok": ok,
        "message": message,
        "errors": errors or {},
        "backup": backup,
        "integrity": integrity,
    }


def _forbidden_fields(payload: dict[str, Any], allowed: set[str]) -> dict[str, str]:
    unknown = sorted(set(payload) - allowed)
    return {key: "Campo non accettato in questa richiesta." for key in unknown}


def _audit(
    *,
    get_utenti: Callable[[], Any],
    current_user: Any,
    action: str,
    resource_id: str,
    details: str,
    ip: str,
) -> None:
    try:
        get_utenti().registra_evento(
            action,
            id_utente=_text(getattr(current_user, "id", "")),
            username=_text(getattr(current_user, "username", "")),
            risorsa_tipo="backup",
            risorsa_id=resource_id,
            dettagli=details,
            ip=ip,
        )
    except Exception:
        return


def anteprima_creazione_backup(manager: Any, tipo: TipoBackup | None = None, componenti: list[str] | None = None) -> dict[str, Any]:
    opzioni = _component_options(manager)
    configurazione = manager.config
    records = manager.tutti()
    snapshot = [configurazione.to_dict(), getattr(manager, "_percorsi", {}), [record.to_dict() for record in records]]
    return {
        "opzioni": opzioni,
        "max_backup": configurazione.max_backup,
        "da_ruotare": len(manager.copie_da_ruotare(tipo, componenti)) if tipo is not None else 0,
        "revisione": sha256(json.dumps(snapshot, ensure_ascii=False, sort_keys=True).encode()).hexdigest(),
    }


def create_react_backup(
    *,
    get_backup: Callable[[], Any],
    get_utenti: Callable[[], Any],
    current_user: Any,
    payload: dict[str, Any],
    ip: str = "",
    revisione_attesa: str | None = None,
) -> dict[str, Any]:
    if _backup_creation_disabled():
        return _result(
            ok=False,
            message="Creazione copie disattivata dalla politica operativa dello studio.",
            errors={"_form": "Gli archivi restano disattivati finché lo studio non li autorizza espressamente."},
        )
    errors = _forbidden_fields(payload, _CREATE_KEYS)
    if payload.get("confirm") is not True:
        errors["confirm"] = "Conferma esplicitamente la creazione della copia."

    type_raw = _text(payload.get("type") or TipoBackup.COMPLETO.value).upper()
    try:
        backup_type = TipoBackup(type_raw)
    except ValueError:
        backup_type = TipoBackup.COMPLETO
        errors["type"] = "Seleziona un tipo backup valido."

    note = _text(payload.get("note", ""))
    if len(note) > 240:
        errors["note"] = "La nota può contenere al massimo 240 caratteri."
    if "<" in note or ">" in note:
        errors["note"] = "La nota non accetta markup."

    manager = get_backup()
    allowed_components = set(_available_components(manager))
    raw_components = payload.get("components", [])
    if raw_components in (None, ""):
        components: list[str] | None = None
    elif isinstance(raw_components, list):
        components = [_text(item) for item in raw_components if _text(item)]
        unknown = sorted(set(components) - allowed_components)
        if unknown:
            errors["components"] = "Alcune parti non sono disponibili per la copia."
    else:
        components = None
        errors["components"] = "Invia una lista di componenti valida."

    if errors:
        return _result(ok=False, message="Controlla i campi evidenziati.", errors=errors)

    from pct.prima_nota_transition import prima_nota_source_lock

    with prima_nota_source_lock(manager.dir / manager.REGISTRO):
        manager = get_backup()
        if revisione_attesa is not None and anteprima_creazione_backup(manager)["revisione"] != revisione_attesa:
            return _result(
                ok=False, message="L’archivio o la configurazione backup sono cambiati. Riapri la proposta.",
                errors={"revision": "Anteprima superata."},
            )
        record = manager.esegui_backup(tipo=backup_type, componenti=components, nota=note)
    backup_payload = _record(record)
    _audit(
        get_utenti=get_utenti,
        current_user=current_user,
        action="backup.crea",
        resource_id=backup_payload["id"],
        details=f"tipo={backup_payload['type']}; stato={backup_payload['state']}",
        ip=ip,
    )
    if backup_payload["state"] == StatoBackup.OK.value:
        return _result(
            ok=True,
            message="Backup creato correttamente.",
            backup=backup_payload,
            integrity=_integrity([backup_payload]),
        )
    return _result(
        ok=False,
        message="Backup avviato ma concluso con errore.",
        errors={"_form": backup_payload["error"] or "Il backup non e' stato completato."},
        backup=backup_payload,
        integrity=_integrity([backup_payload]),
    )


def elimina_backup_registrato(
    *, get_backup: Callable[[], Any], backup_id: str, revisione_attesa: str | None = None,
) -> dict[str, Any]:
    from pct.prima_nota_transition import prima_nota_source_lock

    manager = get_backup()
    with prima_nota_source_lock(manager.dir / manager.REGISTRO):
        manager = get_backup()
        record = manager.get(backup_id)
        if record is None:
            return _result(ok=False, message="Backup non trovato.")
        if revisione_attesa is not None and revisione_backup(record) != revisione_attesa:
            return _result(ok=False, message="La copia backup è cambiata. Riapri la proposta.")
        try:
            manager.elimina(backup_id)
        except ValueError as exc:
            return _result(ok=False, message=_text(exc))
    return _result(ok=True, message="Backup eliminato.")


def revisione_backup(record: Any) -> str:
    """Lega la conferma al registro e alla versione del file senza leggere l’archivio."""
    percorso = Path(record.percorso_file)
    try:
        info = percorso.stat()
        file_revision = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
    except FileNotFoundError:
        file_revision = None
    dati = [record.to_dict(), file_revision]
    return sha256(json.dumps(dati, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def verify_react_backup_integrity(
    *,
    get_backup: Callable[[], Any],
    get_utenti: Callable[[], Any],
    current_user: Any,
    payload: dict[str, Any],
    ip: str = "",
    revisione_attesa: str | None = None,
) -> dict[str, Any]:
    errors = _forbidden_fields(payload, _VERIFY_KEYS)
    backup_id = _text(payload.get("backupId", ""))
    if not backup_id:
        errors["backupId"] = "Seleziona una copia backup da verificare."
    if payload.get("confirm") is not True:
        errors["confirm"] = "Conferma esplicitamente la verifica integrita'."
    if errors:
        return _result(ok=False, message="Controlla i campi evidenziati.", errors=errors)

    manager = get_backup()
    record = manager.get(backup_id)
    if record is None:
        return _result(
            ok=False,
            message="Backup non trovato.",
            errors={"backupId": "La copia indicata non esiste nel registro backup."},
        )

    if revisione_attesa is not None and revisione_backup(record) != revisione_attesa:
        return _result(
            ok=False, message="La copia backup è cambiata. Riapri la proposta.",
            errors={"backupId": "Copia cambiata dopo la proposta."},
        )

    try:
        check = manager.verifica_integrita(backup_id)
    except ValueError:
        return _result(
            ok=False,
            message="Backup non verificabile.",
            errors={"backupId": "La copia indicata non può essere verificata."},
        )

    updated = manager.get(backup_id) or record
    backup_payload = _record(updated)
    ok = bool(check.get("ok"))
    integrity = {
        "available": True,
        "state": "ok" if ok else "attention",
        "label": "Backup integro" if ok else "Anomalia rilevata nella verifica",
        "lastCheckedAt": _iso_now(),
        "checkedBackupId": backup_id,
        "corruptedCount": 0 if ok else 1,
    }
    _audit(
        get_utenti=get_utenti,
        current_user=current_user,
        action="backup.verifica",
        resource_id=backup_id,
        details=f"esito={'ok' if ok else 'anomalia'}",
        ip=ip,
    )
    return _result(
        ok=ok,
        message="Verifica completata: backup integro." if ok else "Verifica completata con anomalia.",
        errors={} if ok else {"integrity": "La copia non coincide con il registro di integrita'."},
        backup=backup_payload,
        integrity=integrity,
    )


def _restore_root(manager: Any) -> Path:
    """Cartella dei ripristini: accanto a quella dei backup, mai un percorso scelto a mano."""
    base = Path(_text(getattr(manager, "dir", "")) or _text(getattr(getattr(manager, "_config", None), "directory_backup", "")) or "./backup")
    return base.parent / "ripristini"


cartella_ripristini = _restore_root


def _destinazione_ripristino(manager: Any, folder: str) -> Path:
    radice = _restore_root(manager)
    destinazione = radice / folder
    if (
        radice.is_symlink() or destinazione.is_symlink()
        or destinazione.resolve().parent != radice.resolve()
        or destinazione.exists() and not destinazione.is_dir()
    ):
        raise ValueError("La destinazione del ripristino non è una cartella dedicata valida.")
    return destinazione


def revisione_ripristino_backup(manager: Any, record: Any, folder: str, *, includi_base: bool = False) -> str:
    destinazione = _destinazione_ripristino(manager, folder)
    elementi = []
    if destinazione.is_dir():
        for voce in sorted(destinazione.rglob("*")):
            dati = voce.lstat()
            elementi.append((voce.relative_to(destinazione).as_posix(), dati.st_mode, dati.st_size, dati.st_ctime_ns))
    fonte_base = revisione_backup(manager.base_per_ripristino(record)) if includi_base else ""
    snapshot = [revisione_backup(record), fonte_base, destinazione.exists(), elementi]
    return sha256(json.dumps(snapshot, ensure_ascii=False).encode()).hexdigest()


def restore_react_backup(
    *,
    get_backup: Callable[[], Any],
    get_utenti: Callable[[], Any],
    current_user: Any,
    payload: dict[str, Any],
    ip: str = "",
    revisione_attesa: str | None = None,
) -> dict[str, Any]:
    """Ripristino di un backup in una cartella dedicata, per il controllo prima dell'uso.

    La vista storica accettava un percorso qualsiasi del server: qui la
    destinazione è sempre una sottocartella di «ripristini» accanto ai backup,
    con un nome fatto di lettere, cifre, trattini e trattini bassi. Una copia
    cifrata si apre con la chiave configurata per i backup dello studio: la
    schermata non chiede né trasmette segreti.
    """
    import re

    errors = _forbidden_fields(payload, _RESTORE_KEYS)
    backup_id = _text(payload.get("backupId", ""))
    if not backup_id:
        errors["backupId"] = "Seleziona la copia da ripristinare."
    if payload.get("confirm") is not True:
        errors["confirm"] = "Conferma esplicitamente il ripristino."
    folder = _text(payload.get("folder", "")) or datetime.now().strftime("ripristino-%Y%m%d-%H%M%S")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", folder):
        errors["folder"] = "Usa solo lettere, cifre, trattini e trattini bassi (massimo 64 caratteri)."
    raw_components = payload.get("components", [])
    manager = get_backup()
    allowed_components = set(_available_components(manager))
    if raw_components in (None, "", []):
        components: list[str] | None = None
    elif isinstance(raw_components, list):
        components = [_text(item) for item in raw_components if _text(item)]
        if set(components) - allowed_components:
            errors["components"] = "Alcune parti indicate non esistono nel backup."
    else:
        components = None
        errors["components"] = "Invia una lista di componenti valida."
    if errors:
        return _result(ok=False, message="Controlla i campi evidenziati.", errors=errors)
    from pct.prima_nota_transition import prima_nota_source_lock

    record = None
    try:
        with prima_nota_source_lock(manager.dir / manager.REGISTRO):
            manager = get_backup()
            record = manager.get(backup_id)
            if record is None:
                return _result(ok=False, message="Backup non trovato.", errors={"backupId": "La copia indicata non esiste nel registro backup."})
            if components and set(components) - set(record.componenti):
                return _result(
                    ok=False, message="Alcune parti indicate non esistono nella copia.",
                    errors={"components": "Seleziona componenti presenti nel backup."},
                )
            destinazione = _destinazione_ripristino(manager, folder)
            includi_base = payload.get("includeBase") is True
            if revisione_attesa is not None and revisione_ripristino_backup(
                manager, record, folder, includi_base=includi_base,
            ) != revisione_attesa:
                return _result(
                    ok=False, message="La copia o la cartella di ripristino è cambiata. Riapri la proposta.",
                    errors={"revision": "Anteprima superata."},
                )
            esito = manager.ripristina(
                backup_id,
                str(destinazione),
                componenti=components,
                sovrascrivi=payload.get("overwrite") is True,
                includi_base=includi_base,
            )
    except (ValueError, FileNotFoundError) as exc:
        return _result(ok=False, message="Ripristino non eseguito.", errors={"_form": _text(exc) or "Ripristino non riuscito."}, backup=_record(record) if record is not None else None)
    _audit(
        get_utenti=get_utenti,
        current_user=current_user,
        action="backup.ripristina",
        resource_id=backup_id,
        details=f"cartella={folder}; file={esito.get('file_ripristinati', 0)}; saltati={esito.get('file_saltati', 0)}",
        ip=ip,
    )
    errori = [str(item) for item in list(esito.get("errori") or [])][:10]
    return {
        **_result(
            ok=not errori,
            message=(
                f"Ripristino completato: {esito.get('file_ripristinati', 0)} file ripristinati, "
                f"{esito.get('file_saltati', 0)} saltati, nella cartella «ripristini/{folder}»."
            ),
            errors={"_form": "; ".join(errori)} if errori else {},
            backup=_record(record),
        ),
        "restore": {
            "folder": f"ripristini/{folder}",
            "restored": int(esito.get("file_ripristinati", 0) or 0),
            "skipped": int(esito.get("file_saltati", 0) or 0),
            "errors": errori,
        },
    }
