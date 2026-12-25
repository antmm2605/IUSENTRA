"""Preparazione esplicita con backup nativi, prova delle fonti e lotti finiti."""
import hashlib
import json
import time
from pathlib import Path
from types import SimpleNamespace

from pct.fascicoli_list_migration import begin, rebuild_batch, install_migration_schema
from pct.fascicoli_list_query import install_schema, install_source_events, install_registry_events
from scripts.query_index_backup import verified_backup
from web.services.fascicoli_list_runtime import catalog_exists, native_list_repository
from web.services.fascicoli_list_events_runtime import registry_outbox_writer, resume_owner_events
from web.services.fascicoli_list_writer import FascicoliListWriter
from web.services.registro_letture_runtime import registro_corrente, connessione_registro


TENTATIVI_SE_OCCUPATO = 8


def consegna_aggiornamenti(database, tenant, anchor, *, limit, max_batches, attesa=time.sleep):
    """Consegna gli aggiornamenti dell'elenco in attesa, a lotti, entro il budget.

    Il rilascio prepara l'elenco con app e scheduler ancora accesi: una loro scrittura può trovare SQLite
    occupato e la consegna del lotto si ferma con zero consegne e un errore di occupazione
    (`pct/query_projection_worker.deliver_pending`). Non vuol dire coda vuota: si attende (2, 4, 8 … fino a
    30 secondi) e si riprova, al più `TENTATIVI_SE_OCCUPATO` volte di fila. Il 25/12/2026, sul PC, il ricalcolo
    di tutte le righe si fermava così a 69 aggiornamenti su 348 e la preparazione falliva.
    """
    occupato = 0
    for _ in range(max_batches):
        result = resume_owner_events(database, tenant, anchor, limit=limit)
        if result['delivered']:
            occupato = 0
            continue
        if not result.get('failed') or occupato >= TENTATIVI_SE_OCCUPATO:
            return
        occupato += 1
        attesa(min(2 ** occupato, 30))


def riproiezione_necessaria(database):
    """Sola lettura: il catalogo già preparato deve ricalcolare tutte le righe (regole o fonti cambiate).

    Il rilascio lo chiede prima di applicare e, se serve, ferma app, scheduler e OCR: lo scheduler della versione
    in uso consumerebbe gli stessi aggiornamenti con le regole vecchie (25/12/2026: sul PC 3 delle 4 righe da
    correggere sono rimaste col titolo al posto del cliente). Un catalogo mai preparato si costruisce a lotti
    con il codice nuovo e non richiede la fermata.
    """
    from pct.fascicoli_list_query import missing_source_events
    from pct.fascicoli_list_rules import RULES_VERSION, rules_version_letta
    postgres = getattr(database, 'backend_kind', '') == 'postgresql'
    conn = database.conn
    if not catalog_exists(conn, 'fascicoli_list_owner', postgres=postgres):
        return False
    owner = conn.execute('SELECT tenant_key,version FROM fascicoli_list_owner WHERE singleton=1').fetchone()
    if owner is None or owner[1] != 1:
        return False
    return bool(missing_source_events(conn, postgres=postgres)) or (
        rules_version_letta(conn, owner[0], postgres=postgres) < RULES_VERSION)


def _digest(rows):
    digest = hashlib.sha256()
    for value in sorted(json.dumps(dict(row), sort_keys=True, ensure_ascii=False, default=str) for row in rows):
        digest.update(value.encode('utf-8'))
        digest.update(b'\n')
    return digest.hexdigest()


def source_fingerprints(database, registry, native, tenant):
    result = {'fascicoli': _digest(database.fetchall_readonly(native._select_elenco_sql()))}
    for table in ('parcelle', 'scadenze'):
        result[table] = _digest(database.conn.execute('SELECT * FROM ' + table).fetchall())
    with connessione_registro(registry) as conn:
        result['letture_fatti'] = _digest(conn.execute('SELECT * FROM letture_fatti WHERE tenant_id=?', (tenant,)).fetchall())
        result['letture_oggetti'] = _digest(conn.execute('SELECT * FROM letture_oggetti WHERE tenant_id=?', (tenant,)).fetchall())
    return result


def _backup_pair(database, registry, native, tenant, destination):
    destination = Path(destination)
    marker = destination / 'catalog-source-proof.json'
    if marker.is_file():
        proof = json.loads(marker.read_text(encoding='utf-8'))
        if proof.get('tenant') != tenant or proof.get('before') != proof.get('after'):
            raise ValueError('Prova della coppia di backup non confermata.')
    else:
        proof = {'tenant': tenant, 'before': source_fingerprints(database, registry, native, tenant)}
    core_path, core_digest = verified_backup(database, destination / 'core')
    with connessione_registro(registry) as conn:
        adapter = SimpleNamespace(backend_kind='postgresql' if registry.backend_kind == 'postgres' else 'sqlite',
            dsn=registry.postgres_dsn, db_path=registry.db_path, conn=conn)
        registry_path, registry_digest = verified_backup(adapter, destination / 'registro')
    if not marker.is_file():
        proof['after'] = source_fingerprints(database, registry, native, tenant)
        proof.update(core_backup=str(core_path), core_sha256=core_digest,
                     registry_backup=str(registry_path), registry_sha256=registry_digest,
                     scope='SQL proprietario e fonti del catalogo, nessuna lettura dei file documentali')
        marker.write_text(json.dumps(proof, ensure_ascii=False, indent=2), encoding='utf-8')
        marker.chmod(0o600)
    if proof['before'] != proof['after']:
        raise RuntimeError('Fonti cambiate durante il backup: copie preservate, preparazione non applicata.')
    if proof['core_sha256'] != core_digest or proof['registry_sha256'] != registry_digest:
        raise ValueError('Impronte dei backup non concordanti con il registro della preparazione.')
    return marker, hashlib.sha256(marker.read_bytes()).hexdigest()


def prepare_catalog(database, *, tenant, anchor, destination, limit=100, max_batches=100):
    if not tenant or type(max_batches) is not int or not 1 <= max_batches <= 1000:
        raise ValueError('Studio e budget finito della preparazione sono obbligatori.')
    try:
        registry = registro_corrente(sola_lettura=True)
    except FileNotFoundError:
        # Solo la preparazione esplicita può creare il registro vuoto di uno
        # studio nuovo; la GET e il worker consultivo non inizializzano fonti.
        registry = registro_corrente()
    native = native_list_repository(database, anchor)
    postgres = getattr(database, 'backend_kind', '') == 'postgresql'
    conn = database.conn
    target = getattr(database, 'raw_conn', None) or conn
    if catalog_exists(conn, 'fascicoli_list_owner', postgres=postgres):
        owner = conn.execute('SELECT tenant_key,version FROM fascicoli_list_owner WHERE singleton=1').fetchone()
        if owner is not None and owner[0] != tenant:
            raise ValueError('Catalogo attribuito a un altro studio.')
        if owner is not None and owner[1] == 1:
            from datetime import datetime
            from zoneinfo import ZoneInfo
            from pct.fascicoli_list_clock import install_clock_schema, initialize_clock
            has_clock = catalog_exists(conn, 'fascicoli_list_clock', postgres=postgres)
            clock = conn.execute('SELECT event_day FROM fascicoli_list_clock WHERE tenant_key=?', (tenant,)).fetchone() if has_clock else None
            if clock is None:
                verified_backup(database, Path(destination) / 'clock-guard')
                install_clock_schema(conn)
                previous = conn.execute("SELECT MAX(updated_at) FROM fascicoli_list_migrations WHERE tenant_key=? AND phase='COMPLETED'", (tenant,)).fetchone()
                day = datetime.fromisoformat(previous[0]).astimezone(ZoneInfo('Europe/Rome')).date().isoformat() if previous and previous[0] else '1970-01-01'
                initialize_clock(conn, tenant, day)
                target.commit()
            from pct.fascicoli_list_query import missing_source_events
            from pct.fascicoli_list_rules import RULES_VERSION, reproject_for_rules, rules_version
            if missing_source_events(conn, postgres=postgres) or rules_version(conn, tenant) < RULES_VERSION:
                # Fonti o regole della riga aggiunte dopo la prima preparazione: backup verificato, trigger
                # mancanti, riproiezione puntuale di tutte le righe con le regole correnti.
                verified_backup(database, Path(destination) / 'source-events-guard')
                install_source_events(conn, postgres=postgres)
                reproject_for_rules(conn, tenant)
                target.commit()
            consegna_aggiornamenti(database, tenant, anchor, limit=limit, max_batches=max_batches)
            from web.services.fascicoli_list_runtime import registry_ready
            from pct.fascicoli_list_query import FascicoliListQuery
            FascicoliListQuery(database, tenant)._ready()
            registry_ready(tenant, in_corso_ammessi=True)
            return dict(phase='COMPLETED', prepared=False)
    proof_path, proof_digest = _backup_pair(database, registry, native, tenant, destination)
    try:
        install_schema(conn, postgres=postgres)
        install_migration_schema(conn)
        state = begin(conn, tenant=tenant, backup_reference=str(proof_path), backup_sha256=proof_digest,
                      actor='fascicoli-list-migration')
        install_source_events(conn, postgres=postgres)
        target.commit()
        with registry_outbox_writer(registry) as source:
            install_registry_events(source, tenant=tenant, postgres=registry.backend_kind == 'postgres')
        if state['phase'] == 'ROWS':
            # Una ripresa deve applicare anche cancellazioni o inserimenti
            # avvenuti dopo il cursore, prima del controllo finale delle chiavi.
            consegna_aggiornamenti(database, tenant, anchor, limit=limit, max_batches=max_batches)
        from pct.fascicoli_list_rules import RULES_VERSION, install_rules_schema
        install_rules_schema(conn)
        conn.execute('INSERT INTO fascicoli_list_rules(tenant_key,rules_version) VALUES (?,?) '
                     'ON CONFLICT(tenant_key) DO UPDATE SET rules_version=excluded.rules_version', (tenant, RULES_VERSION))
        writer = FascicoliListWriter(database, tenant, native)
        processed = 0
        for _ in range(max_batches):
            if state['phase'] == 'COMPLETED':
                break
            state = rebuild_batch(conn, tenant=tenant, migration_id=state['id'], actor='fascicoli-list-migration',
                phase=state['phase'], after_key=state['after_key'], project=writer.project_batch, limit=limit)
            target.commit()
            processed += state['processed']
        if state['phase'] == 'COMPLETED':
            consegna_aggiornamenti(database, tenant, anchor, limit=limit, max_batches=max_batches)
            writer.repository._ready()
            from web.services.fascicoli_list_runtime import registry_ready
            registry_ready(tenant, in_corso_ammessi=True)
        return dict(migration_id=state['id'], phase=state['phase'], prepared=True,
                    processed_this_run=processed, backup_sha256=proof_digest)
    except Exception:
        target.rollback()
        raise
