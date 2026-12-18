from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from lex.normativa.materie import MATERIE
from pct.pannelli_pronti import impronta, revisioni
from pct.registro_letture import Oggetto, RegistroLetture
from pct.registro_letture import repository as registro_module


@pytest.fixture
def sources(tmp_path):
    studio = tmp_path / "studio.db"
    with sqlite3.connect(studio) as conn:
        conn.execute("CREATE TABLE fascicoli(id TEXT PRIMARY KEY, dati_json TEXT)")
        conn.executemany("INSERT INTO fascicoli VALUES (?, '{}')", [("F1",),("F2",)])
        revisioni.installa(conn)
    registro = RegistroLetture(tmp_path / "registro.db")
    with registro.connection() as conn:
        revisioni.installa(conn)
    return registro, impronta.FontiTenant(studio_db=str(studio), registro_db=str(registro.db_path))

def fingerprint(sources, fid="F1"):
    return impronta.impronta(sources[1], fid, generazione=0, versione="v45",
                            adesso=datetime(2026,11,30,tzinfo=ZoneInfo("Europe/Rome")))

def test_identical_reader_outcome_does_not_invalidate_or_rewrite(sources, monkeypatch):
    registro, _ = sources
    monkeypatch.setattr(registro_module, "_adesso", lambda: "2026-11-30T08:00:00Z")
    arguments = {"impronta": "original-source", "oggetti_totali": 1, "oggetti_letti": 1,
                 "versione": "reader-v1", "esito": {"complete": True}}
    registro.segna_fascicolo("studio-prova","F1","proposta_definizione", **arguments)
    initial = fingerprint(sources)
    old = registro.impronta_fascicolo("studio-prova","F1","proposta_definizione")
    monkeypatch.setattr(registro_module, "_adesso", lambda: "2026-11-30T09:00:00Z")
    registro.segna_fascicolo("studio-prova","F1","proposta_definizione", **arguments)
    assert fingerprint(sources) == initial
    assert registro.impronta_fascicolo("studio-prova","F1","proposta_definizione")["aggiornato_il"] == old["aggiornato_il"]
    registro.segna_fascicolo("studio-prova","F1","proposta_definizione", **(arguments | {"esito":{"complete":False}}))
    assert fingerprint(sources) != initial

def test_queue_and_attempt_status_do_not_become_new_case_sources(sources):
    registro, _ = sources
    initial = fingerprint(sources)
    registro.accoda_evento("studio-prova","F1")
    assert fingerprint(sources) == initial
    claimed = registro.reclama_evento("studio-prova","F1","worker")
    assert claimed is not None
    assert fingerprint(sources) == initial
    assert registro.concludi_evento("studio-prova","F1","worker",claimed["generation"]) is False
    assert registro.stato_evento("studio-prova","F1") == "idle"
    assert fingerprint(sources) == initial

def test_rebuilding_derived_summary_does_not_invalidate_case(sources):
    registro, _ = sources
    initial = fingerprint(sources)
    registro.aggiorna_sintesi("studio-prova","F1",{"cliente":"Cliente sintetico"})
    assert fingerprint(sources) == initial

def test_new_document_invalidates_only_its_case(sources):
    registro, _ = sources
    first, second = fingerprint(sources), fingerprint(sources,"F2")
    registro.registra_inventario("studio-prova","F1",[Oggetto(tipo="documento",oggetto_id="D1",nome="atto.pdf",sha256="a"*64)])
    assert fingerprint(sources) != first
    assert fingerprint(sources,"F2") == second


def test_metadata_only_trigger_migration_keeps_valid_source_identity(tmp_path):
    from pct.pannelli_pronti.preparazione import da_preparare
    database = tmp_path / "legacy.db"
    with sqlite3.connect(database) as conn:
        conn.execute("CREATE TABLE documenti(id TEXT, fascicolo_id TEXT, testo TEXT)")
        conn.execute("CREATE TABLE letture_eventi(fascicolo_id TEXT, stato TEXT)")
        old_plan = revisioni.piano_trigger(conn) | revisioni._piano_per_fascicolo(
            "letture_eventi", "NEW.fascicolo_id", "OLD.fascicolo_id")
        old_signature = revisioni.firma_piano(old_plan)
        conn.execute("CREATE TABLE pannelli_revisioni(fascicolo_id TEXT PRIMARY KEY,revisione INTEGER NOT NULL DEFAULT 0)")
        conn.execute("CREATE TABLE pannelli_revisioni_tabelle(tabella TEXT PRIMARY KEY,revisione INTEGER NOT NULL DEFAULT 0)")
        conn.execute("CREATE TABLE pannelli_revisioni_schema(singleton INTEGER PRIMARY KEY,firma TEXT NOT NULL,installato_il TEXT NOT NULL)")
        conn.execute("INSERT INTO pannelli_revisioni_schema VALUES(1,?,'before')",(old_signature,))
        for sql in old_plan.values():
            conn.execute(sql)
        assert revisioni.stato(conn) == old_signature
        assert revisioni.installa(conn)["cambiato"] is True
        assert revisioni.stato(conn) == old_signature
        assert revisioni.stato_piano(conn) != old_signature
        assert revisioni.installa(conn)["cambiato"] is False
    assert da_preparare(str(database)) is False
    with sqlite3.connect(database) as conn:
        conn.execute("CREATE TABLE atti_nuovi(id TEXT, fascicolo_id TEXT)")
        revisioni.installa(conn)
        assert revisioni.stato(conn) != old_signature


def test_trigger_change_to_a_real_source_changes_its_identity(tmp_path, monkeypatch):
    with sqlite3.connect(tmp_path / "source.db") as conn:
        conn.execute("CREATE TABLE documenti(id TEXT,fascicolo_id TEXT)")
        revisioni.installa(conn)
        old = revisioni.stato(conn)
        original = revisioni.piano_trigger
        def changed(*args, **kwargs):
            plan = original(*args, **kwargs)
            plan["pannelli_rev_documenti_i"] = plan["pannelli_rev_documenti_i"].replace(
                "WHEN NEW.fascicolo_id IS NOT NULL", "WHEN NEW.fascicolo_id IS NOT NULL AND NEW.id IS NOT NULL")
            return plan
        monkeypatch.setattr(revisioni, "piano_trigger", changed)
        assert revisioni.installa(conn)["cambiato"] is True
        assert revisioni.stato(conn) != old
        assert revisioni.stato(conn) == revisioni.firma_piano(revisioni.piano_trigger(conn))


@pytest.mark.parametrize("materia", MATERIE)
def test_each_matter_keeps_unchanged_cases_and_invalidates_only_a_new_document(sources, materia):
    # Infra test: matter tags, no invented legal conclusion or deadline.
    registro, fonti = sources
    with sqlite3.connect(fonti.studio_db) as conn:
        conn.execute("UPDATE fascicoli SET dati_json=? WHERE id='F1'", (json.dumps({'materia':materia}),))
    first, other = fingerprint(sources), fingerprint(sources,"F2")
    registro.accoda_evento("studio-prova","F1")
    claimed = registro.reclama_evento("studio-prova","F1","worker")
    registro.concludi_evento("studio-prova","F1","worker",claimed["generation"])
    assert fingerprint(sources) == first
    assert fingerprint(sources,"F2") == other
    registro.registra_inventario("studio-prova","F1",[Oggetto(tipo="documento",oggetto_id="D1",nome="nuovo.pdf",sha256="b"*64)])
    assert fingerprint(sources) != first
    assert fingerprint(sources,"F2") == other


def test_completed_proposal_reader_with_no_new_objects_keeps_its_previous_outcome(sources, monkeypatch):
    from contextlib import closing
    from hashlib import sha256
    from types import SimpleNamespace

    from pct.registro_letture.controller_modello import StatoPrenotazione
    from web.services.sentenza_proposte_runtime import LETTORE, VERSIONE_PROPOSTA, aggiorna_proposte_definizione

    registro, _ = sources
    oggetti = [
        Oggetto(tipo="documento", oggetto_id=f"D{indice}", nome=f"documento-{indice}.pdf",
                sha256=sha256(f"Fonte sintetica {indice}".encode()).hexdigest())
        for indice in range(17)
    ]
    registro.registra_inventario("studio-prova", "F1", oggetti, tipi=("documento",))
    # Esiti precedenti su fonti effettivamente inventariate: nessun riepilogo
    # positivo costruito senza le ricevute e la loro identità corrente.
    for oggetto in registro.oggetti("studio-prova", "F1"):
        acquisita = registro.prenota_lettura("studio-prova", "F1", oggetto, LETTORE)
        assert acquisita.stato == StatoPrenotazione.ACQUISITA
        with registro.lettura_in_corso(acquisita.prenotazione):
            registro.segna_letto(
                "studio-prova", "F1", oggetto, LETTORE, versione=VERSIONE_PROPOSTA,
                esito={"pertinente": False, "proposta": False},
            )
    assert len(registro.letture("studio-prova", "F1", lettore=LETTORE)) == 17
    assert registro.da_leggere("studio-prova", "F1", LETTORE) == []
    fascicolo = SimpleNamespace(
        id="F1", documenti=[SimpleNamespace(id=oggetto.oggetto_id, nome=oggetto.nome) for oggetto in oggetti],
    )
    monkeypatch.setattr(registro_module, "_adesso", lambda: "2026-11-30T08:00:00Z")
    assert not any(aggiorna_proposte_definizione(fascicolo, registro, "studio-prova").values())
    before = registro.impronta_fascicolo("studio-prova", "F1", LETTORE)
    assert before["oggetti_totali"] == before["oggetti_letti"] == 17
    assert before["stato"] == "completa"
    assert before["aggiornato_il"] == "2026-11-30T08:00:00Z"
    old_fingerprint = fingerprint(sources)

    def vieta_nuova_lettura(*args, **kwargs):
        pytest.fail("Le fonti già lette e invariate non devono essere riacquisite o rianalizzate.")

    monkeypatch.setattr(registro, "prenota_lettura", vieta_nuova_lettura)
    monkeypatch.setattr("web.services.archivio_letture_runtime.testi_indice_archivio", vieta_nuova_lettura)
    with closing(sqlite3.connect(registro.db_path)) as osservatore:
        versione_sql = osservatore.execute("PRAGMA data_version").fetchone()[0]
        for ora in ("2026-11-30T09:00:00Z", "2026-11-30T10:00:00Z"):
            monkeypatch.setattr(registro_module, "_adesso", lambda ora=ora: ora)
            result = aggiorna_proposte_definizione(fascicolo, registro, "studio-prova")
            assert not any(result.values())
            assert registro.impronta_fascicolo("studio-prova", "F1", LETTORE) == before
            assert fingerprint(sources) == old_fingerprint
            assert osservatore.execute("PRAGMA data_version").fetchone()[0] == versione_sql
