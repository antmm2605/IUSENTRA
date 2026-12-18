"""Le tabelle delle notifiche hanno i contatori dei pannelli pronti, preparati da soli anche su un database esistente."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from pct.pannelli_pronti import revisioni
from pct.legal_coverage_sqlite_repository import CoverageSqliteConfig
from pct.procedure_lifecycle_repository import ProcedureLifecycleRepository
from web.services import pannelli_pronti_contatori as contatori
from web.services.pannelli_pronti_fonti import TABELLE_STUDIO


def _studio(tmp_path: Path) -> Path:
    cartella = tmp_path / "tenants" / "studio-prova"
    cartella.mkdir(parents=True)
    studio_db = cartella / "studio.db"
    conn = sqlite3.connect(studio_db)
    conn.execute("CREATE TABLE scadenze (id TEXT PRIMARY KEY, id_fascicolo TEXT, titolo TEXT)")
    conn.commit()
    conn.close()
    return studio_db


def _schema_notifiche(studio_db: Path) -> None:
    """Lo schema reale delle notifiche, come lo crea il repository della pipeline procedurale al primo uso."""
    ProcedureLifecycleRepository(CoverageSqliteConfig(str(studio_db))).ensure_extended_schema()


def _revisione(studio_db: Path, fascicolo: str) -> int:
    conn = sqlite3.connect(studio_db)
    try:
        return revisioni.leggi(conn, fascicolo)[1]
    finally:
        conn.close()


def test_notifica_nuova_aggiorna_il_contatore_del_fascicolo_su_database_gia_preparato(tmp_path, monkeypatch):
    monkeypatch.setattr(contatori, "MARGINE_DISCO_BYTE", 0)
    studio_db = _studio(tmp_path)
    percorsi = {"STUDIO_DB": str(studio_db), "FASCICOLI_DB": str(studio_db.parent / "fascicoli" / "fascicoli.json")}

    # Primo avvio: i trigger esistono solo per le tabelle presenti (come sugli studi preparati al rilascio).
    (primo,) = [e for e in contatori.prepara_contatori(percorsi, slug="studio-prova", forza=True)
                if e["database"] == str(studio_db)]
    assert primo["cambiato"] is True

    # Le tabelle delle notifiche nascono dopo il rilascio, al primo uso della matrice probatoria.
    _schema_notifiche(studio_db)
    prima = _revisione(studio_db, "FASC1")

    # Al giro successivo la preparazione automatica le vede e installa i contatori, con backup verificato.
    esiti = [e for e in contatori.prepara_contatori(percorsi, slug="studio-prova", forza=True)
             if e["database"] == str(studio_db)]
    assert esiti and esiti[0]["cambiato"] is True, esiti
    conn = sqlite3.connect(studio_db)
    trigger = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE 'pannelli_rev_notification_%'")}
    assert {"pannelli_rev_notification_cases_i", "pannelli_rev_notification_receipts_i",
            "pannelli_rev_notification_relata_i", "pannelli_rev_notification_dati_atto_receipt_refs_i"} <= trigger
    conn.execute("INSERT INTO notification_cases(tenant_id, fascicolo_id, case_uid, case_type, status) "
                 "VALUES ('t', 'FASC1', 'C1', 'PEC', 'OPEN')")
    caso = conn.execute("SELECT id FROM notification_cases").fetchone()[0]
    conn.commit()
    dopo_caso = revisioni.leggi(conn, "FASC1")[1]
    # La ricevuta legata al fascicolo solo attraverso il caso aggiorna lo stesso fascicolo.
    conn.execute("INSERT INTO notification_dati_atto_receipt_refs(tenant_id, notification_case_id, recipient_id, receipt_id, "
                 "receipt_type) VALUES ('t', ?, 1, 1, 'CONSEGNA')", (caso,))
    conn.commit()
    dopo_ricevuta = revisioni.leggi(conn, "FASC1")[1]
    conn.close()
    assert dopo_caso > prima and dopo_ricevuta > dopo_caso

    # Backup verificato nella cartella persistente del rilascio, solo l'ultimo piano conservato.
    backup = tmp_path / "backup" / "pannelli-pronti" / "studio-prova"
    copie = sorted(p.name for p in backup.iterdir() if p.name.startswith("studio-"))
    assert len(copie) == 1 and (backup / copie[0] / "manifest.json").is_file(), copie

    # A piano invariato non si scrive nulla.
    assert all(not e.get("cambiato") for e in contatori.prepara_contatori(percorsi, slug="studio-prova", forza=True))


def test_senza_spazio_per_il_backup_si_rinvia_senza_toccare_il_database(tmp_path, monkeypatch):
    monkeypatch.setattr(contatori, "MARGINE_DISCO_BYTE", 1 << 62)
    studio_db = _studio(tmp_path)
    esiti = contatori.prepara_contatori({"STUDIO_DB": str(studio_db)}, slug="studio-prova", forza=True)
    assert [e for e in esiti if e["database"] == str(studio_db)][0]["rinviato"].startswith("spazio")
    conn = sqlite3.connect(studio_db)
    assert revisioni.stato(conn) == ""
    conn.close()


def test_il_piano_del_rilascio_comprende_le_tabelle_delle_notifiche(tmp_path):
    _schema_notifiche(tmp_path / "studio.db")
    conn = sqlite3.connect(tmp_path / "studio.db")
    piano = revisioni.piano_trigger(conn, TABELLE_STUDIO)
    conn.close()
    tabelle = {nome[len("pannelli_rev_"):].rsplit("_", 1)[0] for nome in piano}
    attese = {"notification_cases", "notification_events", "notification_recipients", "notification_receipts",
              "notification_relata", "notification_proof_bundles", "notification_evidence_links",
              "notification_dati_atto_receipt_refs"}
    assert attese <= tabelle, sorted(tabelle)


def test_il_lavoro_dello_scheduler_prepara_i_contatori_prima_di_tutto():
    sorgente = Path("web/services/pannelli_pronti_calcolatore.py").read_text(encoding="utf-8")
    corpo = sorgente[sorgente.index("def avvia_se_serve"):]
    assert corpo.index("prepara_tutti(studi(app))") < corpo.index("if in_esecuzione()")


def test_cli_preparation_keeps_only_last_plan_backup(tmp_path):
    from pct.pannelli_pronti.preparazione import prepara_database

    studio_db = _studio(tmp_path)
    backup = tmp_path / "backup-cli"
    first = prepara_database(str(studio_db), backup_dir=backup, applica=True)
    _schema_notifiche(studio_db)
    second = prepara_database(str(studio_db), backup_dir=backup, applica=True)
    assert first["firma"] != second["firma"]
    assert [p.name for p in backup.iterdir()] == [f"studio-{second['firma'][:16]}"]


def test_failed_plan_install_preserves_previous_backup(tmp_path, monkeypatch):
    import pytest
    from pct.pannelli_pronti.preparazione import prepara_database

    studio_db = _studio(tmp_path)
    backup = tmp_path / "backup-cli"
    first = prepara_database(str(studio_db), backup_dir=backup, applica=True)
    _schema_notifiche(studio_db)
    def fail(*args, **kwargs):
        raise RuntimeError("installazione interrotta")
    monkeypatch.setattr(revisioni, "installa", fail)
    with pytest.raises(RuntimeError, match="installazione interrotta"):
        prepara_database(str(studio_db), backup_dir=backup, applica=True)
    assert (backup / f"studio-{first['firma'][:16]}" / "studio.db").is_file()


def test_retention_rejects_corrupt_current_copy_and_preserves_foreign_database(tmp_path):
    import json
    import shutil
    import pytest
    from pct.pannelli_pronti.preparazione import prepara_database, tieni_ultimo_backup

    studio_db = _studio(tmp_path)
    backup = tmp_path / "backup-cli"
    first = prepara_database(str(studio_db), backup_dir=backup, applica=True)
    current = backup / f"studio-{first['firma'][:16]}"
    previous = backup / ("studio-" + "0" * 16)
    shutil.copytree(current, previous)
    foreign = backup / ("studio-" + "1" * 16)
    shutil.copytree(current, foreign)
    manifest = json.loads((foreign / "manifest.json").read_text())
    manifest["source"] = str(tmp_path / "other-studio.db")
    (foreign / "manifest.json").write_text(json.dumps(manifest))
    (current / "studio.db").write_bytes(b"corrupt")
    with pytest.raises(RuntimeError, match="non riscontrato"):
        tieni_ultimo_backup(backup, str(studio_db), first["firma"])
    assert previous.is_dir() and foreign.is_dir()


def test_two_preparations_of_same_database_share_one_verified_backup(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from pct.pannelli_pronti.preparazione import prepara_database
    from scripts import query_index_backup

    studio_db = _studio(tmp_path)
    entered, release, second_started, duplicate = Event(), Event(), Event(), Event()
    native = query_index_backup.verified_backup
    calls = []
    def backup(*args):
        calls.append(True)
        if len(calls) > 1:
            duplicate.set()
        entered.set()
        assert release.wait(5)
        return native(*args)
    monkeypatch.setattr(query_index_backup, "verified_backup", backup)
    def prepare(second=False):
        if second:
            second_started.set()
        return prepara_database(str(studio_db), backup_dir=tmp_path / "backup", applica=True)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(prepare)
        try:
            assert entered.wait(5)
            second = pool.submit(prepare, True)
            assert second_started.wait(5)
            assert not duplicate.wait(0.2)
        finally:
            release.set()
        results = [first.result(), second.result()]
    assert sum(result["cambiato"] for result in results) == 1
    assert len(calls) == 1
