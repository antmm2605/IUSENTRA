"""Esegue le copie pianificate per i singoli studi nel worker."""
from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path

from pct.backup import GestioneBackup, StatoBackup, TipoBackup, backup_operations_disabled
from pct.config_studio import GestioneConfigStudio
from pct.daily_plan.clock import ROME_TZ
from pct.sync import FileLock
from pct.tenant import GestioneTenant, StatoTenant

logger = logging.getLogger(__name__)
_COMPONENTI = {
    "agenda": "AGENDA_DB",
    "clienti": "CLIENTI_DB",
    "fascicoli": "FASCICOLI_DB",
    "messaggi": "MESSAGGI_DB",
    "documenti": "FASCICOLI_DOCS",
}


def esegui_backup_studi(app, *, adesso: datetime | None = None) -> dict:
    if not app.config.get("MULTI_TENANT") or backup_operations_disabled(app.config):
        return {"ok": True, "skipped": True}

    adesso = (adesso or datetime.now(ROME_TZ)).astimezone(ROME_TZ)
    ora = adesso.strftime("%H:%M")
    giorno = adesso.date().isoformat()
    manager = GestioneTenant(registry_path=app.config["TENANTS_REGISTRY"])
    copie = {}
    errori = []
    for studio in manager.lista():
        if studio.stato not in {StatoTenant.ATTIVO, StatoTenant.TRIAL}:
            continue
        try:
            percorsi = manager.percorsi_dati(studio.slug, reconcile_aliases=False, ensure_baseline=False)
            config_path = Path(percorsi["CONFIG_STUDIO_DB"])
            if not config_path.is_file():
                continue
            preferenze = GestioneConfigStudio(config_path=str(config_path)).config.scheduler
            if not preferenze.backup_abilitato or preferenze.backup_ora != ora:
                continue

            directory = Path(percorsi["BACKUP_DIR"])
            directory.mkdir(parents=True, exist_ok=True)
            with FileLock(str(directory / "backup_automatico")):
                archivio = GestioneBackup(
                    directory_backup=str(directory),
                    percorsi_dati={nome: percorsi[chiave] for nome, chiave in _COMPONENTI.items()},
                )
                if any(record.giorno_pianificato == giorno for record in archivio.tutti(stato=StatoBackup.OK)):
                    continue
                record = archivio.esegui_backup(
                    tipo=TipoBackup.COMPLETO, nota="Backup automatico dello studio", giorno_pianificato=giorno,
                )
                if record.stato == StatoBackup.OK:
                    copie[studio.slug] = record.id
                else:
                    errori.append(studio.slug)
                    logger.error("Backup pianificato fallito per %s: %s", studio.slug, record.errore)
        except Exception:
            logger.exception("Backup pianificato non completato per %s", studio.slug)
            errori.append(studio.slug)
    return {"ok": not errori, "backups": copie, "errori": errori}
