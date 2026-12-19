"""Backup SQL coerente e verificato, condiviso dalle migrazioni consultive."""
import hashlib
import json
import os
import shutil
from pathlib import Path

from deploy.hetzner.backup_structured import _backup_sqlite, _sha256
from scripts.postgres_backup import backup_postgres


def _source_identity(database):
    postgres = getattr(database, 'backend_kind', '') == 'postgresql'
    if postgres:
        from psycopg2.extensions import parse_dsn

        parameters = parse_dsn(database.dsn)
        identity = {key: parameters.get(key, '') for key in ('host', 'hostaddr', 'port', 'dbname', 'user', 'options')}
        return postgres, 'postgresql:' + hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    return postgres, str(Path(database.db_path).resolve())


def existing_backup_verified(database, snapshot):
    """Sola lettura: il backup già registrato è di questo archivio ed è integro (manifesto, dimensione, impronta).

    Non crea, non sostituisce e non cancella nulla: serve a riconoscere un riferimento di ripresa scritto in
    un'altra cartella (per esempio dalla creazione dello studio) senza fidarsi del solo percorso.
    """
    snapshot = Path(snapshot)
    postgres, source = _source_identity(database)
    manifest_path = snapshot.parent / 'manifest.json'
    try:
        if snapshot.name != ('studio.dump' if postgres else 'studio.db') or snapshot.is_symlink():
            return False
        if not snapshot.is_file() or not manifest_path.is_file():
            return False
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        backup = manifest['backup']
        return (manifest['source'] == source and manifest['postgres'] == postgres
                and snapshot.stat().st_size == backup['backup_bytes'] and _sha256(snapshot) == backup['sha256'])
    except (OSError, ValueError, KeyError, TypeError):
        return False


def verified_backup(database, destination):
    destination = Path(destination).resolve()
    manifest_path = destination / 'manifest.json'
    postgres, source = _source_identity(database)
    filename = 'studio.dump' if postgres else 'studio.db'
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        if manifest['source'] != source or manifest['postgres'] != postgres:
            raise RuntimeError('Backup riferito a un archivio diverso: nessuna migrazione eseguita.')
        snapshot = destination / filename
        if snapshot.stat().st_size != manifest['backup']['backup_bytes'] or _sha256(snapshot) != manifest['backup']['sha256']:
            raise RuntimeError('Backup non riscontrato: nessuna migrazione eseguita.')
        return snapshot, manifest['backup']['sha256']
    if destination.exists():
        # Backup interrotto prima del manifest (deploy fermato a metà): non è verificabile né utilizzabile e
        # occupa spazio. Si elimina e il backup si rifà da capo (decisione dell'avvocato del 05/11/2026).
        shutil.rmtree(destination)
    destination.mkdir(parents=True, exist_ok=False)
    snapshot = destination / filename
    if postgres:
        source_bytes = int(database.conn.execute('SELECT pg_database_size(current_database())').fetchone()[0])
    else:
        page_count = int(database.conn.execute('PRAGMA page_count').fetchone()[0])
        page_size = int(database.conn.execute('PRAGMA page_size').fetchone()[0])
        source_bytes = max(Path(database.db_path).stat().st_size, page_count * page_size)
    required = 1024 ** 3 + source_bytes
    free = shutil.disk_usage(destination).free
    if free < required:
        raise RuntimeError(
            f'Spazio insufficiente per il backup SQL coerente in {destination}: '
            f'libero={free}, richiesto={required}, mancante={required - free} byte.'
        )
    result = backup_postgres(database.dsn, snapshot) if postgres else _backup_sqlite(Path(database.db_path), snapshot)
    manifest = {'source': source, 'postgres': postgres, 'backup': result}
    with manifest_path.open('x', encoding='utf-8') as output:
        json.dump(manifest, output, ensure_ascii=False, sort_keys=True)
        output.flush()
        os.fsync(output.fileno())
    return snapshot, result['sha256']
