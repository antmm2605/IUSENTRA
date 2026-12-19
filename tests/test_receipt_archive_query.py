import sqlite3
from contextlib import contextmanager
from datetime import date

import pytest

from pct.registro_letture import Fatto, Oggetto
from pct.registro_letture.lettori import versione_lettore
from pct.registro_letture.ricevute_query import AGGREGATE, ReceiptArchiveQuery, install
from tests.test_receipt_sources_consultation import registry as registry
from web.services.receipt_archive_runtime import resume_archive_owner
from web.services.registro_letture_runtime import connessione_registro


def put(registry, key, *, day='2026-10-14T09:30', sha='a' * 64, case='case-a'):
    source = Oggetto(tipo='documento', oggetto_id=key, nome='Ricevuta controllata', sha256=sha)
    inventory = [row for row in registry.oggetti('study-a', case) if row.oggetto_id != key]
    registry.registra_inventario('study-a', case, [*inventory, source], tipi=['documento'])
    registry.registra_fatti('study-a', case, source, 'documenti', [
        Fatto(categoria='prova_notifica', campo='rac', valore='rac', verifica='verificata'),
        Fatto(categoria='data', campo='accettazione', valore=day, verifica='verificata'),
    ], versione=versione_lettore('motore_documenti'))


def backup_controllato(database, destination):
    # Stesso percorso che darebbe il backup vero: la ripresa confronta il riferimento con la destinazione.
    from pathlib import Path

    nome = 'studio.dump' if database.backend_kind == 'postgresql' else 'studio.db'
    return Path(destination).resolve() / nome, 'a' * 64


def prepare(registry):
    with connessione_registro(registry) as conn:
        install(conn, 'study-a', postgres=registry.backend_kind == 'postgres')
        ReceiptArchiveQuery(conn, 'study-a').project_case(registry, 'case-a')
        conn.execute("UPDATE receipt_archive_query_owner SET ready=1 WHERE tenant_id='study-a'")
        conn.commit()


def test_catalogo_date_e_copie_identiche_non_confermano_notifica(registry):
    put(registry, 'one')
    put(registry, 'copy')
    prepare(registry)
    with connessione_registro(registry) as conn:
        page = ReceiptArchiveQuery(conn, 'study-a').list_page(
            kind='rac', ranges=((date(2026, 10, 14), date(2026, 10, 14)),))
        assert len(page['rows']) == 1
        row = page['rows'][0]
        assert len(row['sources']) == 2
        assert row['event_at'] == '2026-10-14T07:30:00.000000+00:00'
        assert not row['legal_notification_confirmed']
        assert not ReceiptArchiveQuery(conn, 'study-a').list_page(
            ranges=((date(2026, 10, 13), date(2026, 10, 13)),))['rows']
        with pytest.raises(RuntimeError):
            ReceiptArchiveQuery(conn, 'other-study').list_page()


def test_cambio_fonte_blocca_stato_vecchio_e_worker_riprende_solo_evento(registry):
    put(registry, 'one')
    prepare(registry)
    replacement = Oggetto(tipo='documento', oggetto_id='one', nome='Fonte modificata', sha256='b' * 64)
    registry.registra_inventario('study-a', 'case-a', [replacement], tipi=['documento'])
    with connessione_registro(registry) as conn:
        with pytest.raises(RuntimeError):
            ReceiptArchiveQuery(conn, 'study-a').list_page()
    result = resume_archive_owner(registry, 'study-a')
    assert result['delivered'] and result['failed'] == 0
    with connessione_registro(registry) as conn:
        page = ReceiptArchiveQuery(conn, 'study-a').list_page()
        assert page['rows'][0]['issue'] == 'source_revision_changed'
        assert not page['rows'][0]['verified']
    assert resume_archive_owner(registry, 'study-a')['delivered'] == 0


def test_eventi_estranei_e_aggiornamenti_identici_non_creano_lavoro(registry):
    put(registry, 'one')
    prepare(registry)
    with connessione_registro(registry) as conn:
        before = conn.execute('SELECT COUNT(*) FROM transactional_outbox WHERE aggregate_type=?', (AGGREGATE,)).fetchone()[0]
        conn.execute("UPDATE letture_fatti SET valore=valore WHERE tenant_id='study-a'")
        conn.commit()
        after = conn.execute('SELECT COUNT(*) FROM transactional_outbox WHERE aggregate_type=?', (AGGREGATE,)).fetchone()[0]
        assert after == before


def test_pagine_stabili_e_date_non_determinate_restano_esplicite(registry):
    put(registry, 'one', sha='a' * 64)
    put(registry, 'two', day='2026-10-15', sha='b' * 64)
    prepare(registry)
    with connessione_registro(registry) as conn:
        first = ReceiptArchiveQuery(conn, 'study-a').list_page(limit=1)
        assert first['has_more']
        second = ReceiptArchiveQuery(conn, 'study-a').list_page(limit=1, cursor=first['cursor'])
        assert not second['has_more'] and second['rows'][0]['id'] != first['rows'][0]['id']


def test_preparazione_conferma_anche_con_piu_lotti_di_consegne(registry, monkeypatch, tmp_path):
    from web.services.receipt_archive_runtime import prepare_archive_receipts

    put(registry, 'one')
    prepare(registry)
    # Qui si verifica la consegna, non la procedura di backup già collaudata.
    monkeypatch.setattr('scripts.query_index_backup.verified_backup',
                        backup_controllato)
    with connessione_registro(registry) as conn:
        for number in range(51):
            conn.execute("UPDATE letture_oggetti SET nome=? WHERE tenant_id='study-a'",
                         (f'Ricevuta controllata {number}',))
        conn.commit()
    result = prepare_archive_receipts(registry, 'study-a', tmp_path / 'backup', max_batches=3)
    assert result['phase'] == 'COMPLETED'
    with connessione_registro(registry) as conn:
        page = ReceiptArchiveQuery(conn, 'study-a').list_page()
        assert page['rows'][0]['title'] == 'Ricevuta controllata 50'
    assert resume_archive_owner(registry, 'study-a')['delivered'] == 0


def test_budget_consegne_esaurito_non_dichiara_preparazione_conclusa(registry, monkeypatch, tmp_path):
    from web.services.receipt_archive_runtime import prepare_archive_receipts

    put(registry, 'one')
    prepare(registry)
    monkeypatch.setattr('scripts.query_index_backup.verified_backup',
                        backup_controllato)
    with connessione_registro(registry) as conn:
        for number in range(51):
            conn.execute("UPDATE letture_oggetti SET nome=? WHERE tenant_id='study-a'",
                         (f'Ricevuta controllata {number}',))
        conn.commit()
    with pytest.raises(RuntimeError, match='Budget delle consegne'):
        prepare_archive_receipts(registry, 'study-a', tmp_path / 'backup', max_batches=1)
    result = prepare_archive_receipts(registry, 'study-a', tmp_path / 'backup', max_batches=3)
    assert result['phase'] == 'COMPLETED'


def test_cambio_compatibilita_lettore_richiede_riproiezione_esplicita(registry, monkeypatch):
    put(registry, 'one')
    prepare(registry)
    monkeypatch.setattr('pct.registro_letture.ricevute_query.reader_signature', lambda: 'new-reader-contract')
    with connessione_registro(registry) as conn:
        with pytest.raises(RuntimeError, match='non ancora confermato'):
            ReceiptArchiveQuery(conn, 'study-a').list_page()
        install(conn, 'study-a', postgres=registry.backend_kind == 'postgres')
        owner = conn.execute("SELECT ready,after_case FROM receipt_archive_query_owner WHERE tenant_id='study-a'").fetchone()
        assert (owner[0], owner[1]) == (0, '')
        conn.commit()


def test_studio_vuoto_preparato_con_backup_reale_e_riapertura(tmp_path):
    import hashlib
    import json

    from pct.registro_letture import RegistroLetture
    from web.services.receipt_archive_runtime import prepare_archive_receipts

    path = tmp_path / 'readings.db'
    registry = RegistroLetture(path)
    try:
        result = prepare_archive_receipts(registry, 'new-study', tmp_path / 'backup')
        assert result['phase'] == 'COMPLETED'
        manifest = json.loads((tmp_path / 'backup' / 'manifest.json').read_text())
        snapshot = tmp_path / 'backup' / 'studio.db'
        assert hashlib.sha256(snapshot.read_bytes()).hexdigest() == manifest['backup']['sha256']
    finally:
        registry.close()
    registry = RegistroLetture(path, read_only=True)
    try:
        with connessione_registro(registry) as conn:
            assert ReceiptArchiveQuery(conn, 'new-study').list_page()['rows'] == []
    finally:
        registry.close()


def test_proiezione_riusa_transazione_sotto_spill_sqlite(tmp_path):
    """Un lotto ampio può detenere EXCLUSIVE: una seconda connessione si blocca da sola."""
    import json

    from pct.registro_letture import RegistroLetture
    from web.services.fascicoli_list_events_runtime import registry_outbox_writer

    registry = RegistroLetture(tmp_path / 'spill.db')
    try:
        put(registry, 'one', case='case-a')
        put(registry, 'two', case='case-b')
        with registry.connection() as source:
            source.execute('UPDATE letture_fatti SET prove_json=? WHERE fascicolo_id=?',
                           (json.dumps([{'text': 'evidenza sintetica ' * 8000}]), 'case-a'))
        with registry_outbox_writer(registry) as writer:
            install(writer, 'study-a')
            writer.commit()
            writer.execute('PRAGMA cache_size=1')
            writer.execute('PRAGMA cache_spill=ON')
            projection = ReceiptArchiveQuery(writer, 'study-a')
            projection.project_case(registry, 'case-a')
            projection.project_case(registry, 'case-b')
            assert writer.execute('SELECT COUNT(*) FROM receipt_archive_query_rows').fetchone()[0] == 2
            writer.rollback()
            assert writer.execute('SELECT COUNT(*) FROM receipt_archive_query_rows').fetchone()[0] == 0
    finally:
        registry.close()


def test_consegne_fallite_per_blocco_temporaneo_si_riarmano_nella_preparazione(registry, monkeypatch, tmp_path):
    # Deploy del 01/11/2026: consegne FAILED per «database is locked» fermavano ogni preparazione.
    from web.services.receipt_archive_runtime import prepare_archive_receipts

    put(registry, 'one')
    prepare(registry)
    monkeypatch.setattr('scripts.query_index_backup.verified_backup',
                        backup_controllato)
    with connessione_registro(registry) as conn:
        conn.execute("UPDATE letture_oggetti SET nome='Ricevuta aggiornata' WHERE tenant_id='study-a'")
        conn.execute("UPDATE transactional_outbox SET status='FAILED',attempts=5,"
                     "available_at='2999-01-01T00:00:00+00:00' WHERE tenant_id='study-a' AND aggregate_type=?",
                     (AGGREGATE,))
        conn.commit()
        assert conn.execute("SELECT COUNT(*) FROM transactional_outbox WHERE tenant_id='study-a' "
                            "AND aggregate_type=? AND status='FAILED'", (AGGREGATE,)).fetchone()[0] >= 1
    result = prepare_archive_receipts(registry, 'study-a', tmp_path / 'backup', max_batches=3)
    assert result['phase'] == 'COMPLETED'
    with connessione_registro(registry) as conn:
        assert conn.execute("SELECT COUNT(*) FROM transactional_outbox WHERE tenant_id='study-a' "
                            "AND aggregate_type=? AND status IN ('PENDING','FAILED')", (AGGREGATE,)).fetchone()[0] == 0
        assert ReceiptArchiveQuery(conn, 'study-a').list_page()['rows'][0]['title'] == 'Ricevuta aggiornata'


def test_backup_interrotto_senza_manifest_si_elimina_e_si_rifa(tmp_path):
    import sqlite3
    from types import SimpleNamespace

    from scripts.query_index_backup import verified_backup

    db = tmp_path / 'registro.db'
    conn = sqlite3.connect(db)
    conn.execute('CREATE TABLE t (x)')
    conn.commit()
    destinazione = tmp_path / 'backup' / 'letture'
    destinazione.mkdir(parents=True)
    (destinazione / 'studio.db').write_bytes(b'parziale')
    snapshot, _ = verified_backup(SimpleNamespace(conn=conn, db_path=str(db), backend_kind='sqlite', dsn=''), destinazione)
    assert (destinazione / 'manifest.json').is_file() and snapshot.stat().st_size > len(b'parziale')
    assert [p.name for p in (tmp_path / 'backup').iterdir()] == ['letture']
    conn.close()

def test_backup_segnala_lo_spazio_necessario_prima_di_scrivere(tmp_path, monkeypatch):
    from contextlib import closing
    import sqlite3
    from types import SimpleNamespace

    from scripts import query_index_backup

    db = tmp_path / "registro.db"
    destinazione = tmp_path / "source-events-guard"
    disponibile = 1024
    monkeypatch.setattr(query_index_backup.shutil, "disk_usage", lambda _: SimpleNamespace(free=disponibile))
    with closing(sqlite3.connect(db)) as conn:
        conn.execute("CREATE TABLE t (x)")
        richiesto = 1024 ** 3 + db.stat().st_size
        database = SimpleNamespace(conn=conn, db_path=db, backend_kind="sqlite")
        with pytest.raises(RuntimeError, match=f"libero={disponibile}, richiesto={richiesto}"):
            query_index_backup.verified_backup(database, destinazione)
    assert not (destinazione / "studio.db").exists()
    assert not (destinazione / "manifest.json").exists()


def test_consegna_non_consuma_tentativi_se_il_registro_sqlite_e_occupato(registry, monkeypatch):
    if registry.backend_kind != 'sqlite':
        pytest.skip('Contesa del registro SQLite.')
    put(registry, 'one')
    prepare(registry)
    assert resume_archive_owner(registry, 'study-a')['failed'] == 0
    put(registry, 'one', day='2026-10-15T09:30')

    @contextmanager
    def writer_with_short_timeout(registry):
        with connessione_registro(registry) as writer:
            writer.execute('PRAGMA busy_timeout=1')
            yield writer

    monkeypatch.setattr('web.services.receipt_archive_runtime.registry_outbox_writer', writer_with_short_timeout)
    with connessione_registro(registry) as other:
        other.execute('BEGIN IMMEDIATE')
        pending = "SELECT id, attempts, available_at FROM transactional_outbox WHERE status='PENDING' AND aggregate_type=?"
        before = [tuple(row) for row in other.execute(pending, (AGGREGATE,))]
        assert before
        assert resume_archive_owner(registry, 'study-a')['failed'] == 1
        assert [tuple(row) for row in other.execute(pending, (AGGREGATE,))] == before
        other.rollback()

    result = resume_archive_owner(registry, 'study-a')
    assert result['delivered'] and result['failed'] == 0
    with connessione_registro(registry) as conn:
        page = ReceiptArchiveQuery(conn, 'study-a').list_page()
        assert page['rows'][0]['event_at'] == '2026-10-15T07:30:00.000000+00:00'


def _studio_creato(tmp_path, slug='studio-nuovo'):
    """Come pct/tenant.py alla creazione: backup nella cartella dello studio."""
    from pct.registro_letture import RegistroLetture
    from web.services.receipt_archive_runtime import prepare_archive_receipts

    base = tmp_path / 'tenants' / slug
    (base / 'intelligence').mkdir(parents=True)
    registry = RegistroLetture(base / 'intelligence' / 'registro_letture.db')
    creazione = base / 'backup' / 'receipt-query-index' / 'letture'
    prepare_archive_receipts(registry, slug, creazione)
    return registry, creazione


def _riferimento(registry, slug):
    with connessione_registro(registry) as conn:
        return conn.execute('SELECT ready,backup_reference FROM receipt_archive_query_owner WHERE tenant_id=?',
                            (slug,)).fetchone()


def test_studio_creato_poi_deploy_conserva_il_riferimento_della_creazione(tmp_path):
    # Preparazione del 19/12/2026: lo studio creato (studio-prova) fermava il deploy con
    # «Backup di ripresa delle ricevute discordante» perché creazione e deploy usano cartelle diverse.
    from web.services.receipt_archive_runtime import prepare_archive_receipts

    registry, creazione = _studio_creato(tmp_path)
    try:
        deploy = tmp_path / 'backup' / 'receipt-query-index-20261017' / 'studio-nuovo' / 'letture'
        prima = (creazione / 'studio.db').read_bytes()
        for _ in range(2):  # anche il deploy successivo
            result = prepare_archive_receipts(registry, 'studio-nuovo', deploy)
            assert result['phase'] == 'COMPLETED' and result['backup'] == str((creazione / 'studio.db').resolve())
        assert tuple(_riferimento(registry, 'studio-nuovo')) == (1, str((creazione / 'studio.db').resolve()))
        assert (creazione / 'studio.db').read_bytes() == prima and (creazione / 'manifest.json').is_file()
        assert not deploy.exists()  # nessun secondo backup inutile
    finally:
        registry.close()


def test_studio_vecchio_poi_deploy_riusa_il_backup_del_deploy(tmp_path):
    from pct.registro_letture import RegistroLetture
    from web.services.receipt_archive_runtime import prepare_archive_receipts

    registry = RegistroLetture(tmp_path / 'readings.db')
    try:
        put(registry, 'one')
        deploy = tmp_path / 'backup' / 'receipt-query-index-20261017' / 'study-a' / 'letture'
        first = prepare_archive_receipts(registry, 'study-a', deploy)
        impronta = (deploy / 'manifest.json').read_text()
        second = prepare_archive_receipts(registry, 'study-a', deploy)
        assert first['backup'] == second['backup'] == str((deploy / 'studio.db').resolve())
        assert (deploy / 'manifest.json').read_text() == impronta
        assert tuple(_riferimento(registry, 'study-a')) == (1, str((deploy / 'studio.db').resolve()))
    finally:
        registry.close()


@pytest.mark.parametrize('manomissione', ['contenuto', 'manifesto_assente', 'backup_assente', 'altro_archivio', 'collegamento'])
def test_backup_della_creazione_manomesso_continua_a_bloccare(tmp_path, manomissione):
    import json

    from web.services.receipt_archive_runtime import prepare_archive_receipts

    registry, creazione = _studio_creato(tmp_path)
    try:
        snapshot, manifest = creazione / 'studio.db', creazione / 'manifest.json'
        registrato = str(snapshot.resolve())
        if manomissione == 'contenuto':
            data = bytearray(snapshot.read_bytes())
            data[-1] ^= 0xFF
            snapshot.write_bytes(bytes(data))  # stessa dimensione, impronta diversa
        elif manomissione == 'manifesto_assente':
            manifest.rename(creazione / 'manifest.tolto')
        elif manomissione == 'backup_assente':
            snapshot.rename(creazione / 'studio.tolto')
        elif manomissione == 'altro_archivio':
            value = json.loads(manifest.read_text())
            value['source'] = str(tmp_path / 'altro' / 'registro_letture.db')
            manifest.write_text(json.dumps(value))
        else:
            copia = creazione / 'copia.db'
            snapshot.rename(copia)
            snapshot.symlink_to(copia)
        deploy = tmp_path / 'backup' / 'receipt-query-index-20261017' / 'studio-nuovo' / 'letture'
        with pytest.raises(ValueError, match='Backup di ripresa delle ricevute discordante'):
            prepare_archive_receipts(registry, 'studio-nuovo', deploy)
        # Nulla è stato creato, sostituito o cancellato, e il riferimento resta quello registrato.
        assert not deploy.exists()
        assert _riferimento(registry, 'studio-nuovo')[1] == registrato
    finally:
        registry.close()


def test_catalogo_da_riprendere_con_riferimento_integro_non_resta_bloccato(tmp_path):
    from web.services.fascicoli_list_events_runtime import registry_outbox_writer
    from web.services.receipt_archive_runtime import prepare_archive_receipts

    registry, creazione = _studio_creato(tmp_path)
    try:
        with registry_outbox_writer(registry) as conn:
            conn.execute("UPDATE receipt_archive_query_owner SET ready=0,after_case='' WHERE tenant_id='studio-nuovo'")
            conn.commit()
        result = prepare_archive_receipts(registry, 'studio-nuovo', tmp_path / 'backup' / 'studio-nuovo' / 'letture')
        assert result['phase'] == 'COMPLETED'
        assert tuple(_riferimento(registry, 'studio-nuovo')) == (1, str((creazione / 'studio.db').resolve()))
    finally:
        registry.close()
