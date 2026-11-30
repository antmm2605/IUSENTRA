"""Fonti a evento: Agenda nativa e PEC incidono soltanto sulle pratiche coinvolte."""
from __future__ import annotations

import json
import sqlite3
from dataclasses import replace

import pytest

from lex.normativa.materie import MATERIE
from pct.agenda import Agenda, Appuntamento, TipoAppuntamento
from pct.agenda_sql_writer import COLUMNS, encode_model, write_changes
from pct.pannelli_pronti import revisioni


@pytest.fixture
def studio():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE fascicoli(id TEXT PRIMARY KEY,numero TEXT,numero_rg TEXT,anno_rg TEXT,id_cliente TEXT)")
    conn.executemany("INSERT INTO fascicoli VALUES (?,?,?,?,?)", [
        ("F1", "1", "123", "2026", "C1"), ("F2", "2", "456", "2026", "C1"), ("F3", "3", "789", "2026", "C2")])
    conn.execute("CREATE TABLE appuntamenti (" + ",".join(key + (" TEXT PRIMARY KEY" if key == "id" else " TEXT") for key in COLUMNS) + ")")
    revisioni.installa(conn, ("appuntamenti",))
    yield conn
    conn.close()


def impronte(conn):
    return {fid: revisioni.leggi(conn, fid) for fid in ("F1", "F2", "F3")}


def appuntamento(**extra):
    return Appuntamento(id="A1", titolo="Udienza sintetica per il test di instradamento", tipo=TipoAppuntamento.UDIENZA,
                        data_ora="2026-12-10T09:00:00", durata_minuti=30, luogo="", procedimento="RG 123/2026", **extra)


def test_agenda_storica_rg_invalida_solo_il_fascicolo_corrispondente(studio):
    before = impronte(studio)
    a = appuntamento()
    write_changes(studio, original_rows={}, original_models={}, current={a.id: a})
    after = impronte(studio)
    assert before["F1"] != after["F1"]
    assert before["F2"] == after["F2"]  # stesso cliente, diverso procedimento
    assert before["F3"] == after["F3"]
    assert studio.execute("SELECT count(*) FROM pannelli_revisioni_scritture").fetchone()[0] == 0
    assert dict(after["F1"][2]).get("appuntamenti", 0) == 0


@pytest.mark.parametrize("materia", MATERIE)
def test_tutte_le_materie_consegna_agenda_solo_a_pratica_interessata(studio, materia):
    # Etichetta infrastrutturale: nessuna conclusione giuridica inventata.
    before = impronte(studio)
    a = appuntamento(id_fascicolo="F1", note=str(materia))
    write_changes(studio, original_rows={}, original_models={}, current={a.id: a})
    after = impronte(studio)
    assert after["F1"] != before["F1"]
    assert after["F2"] == before["F2"]
    assert after["F3"] == before["F3"]


def test_agenda_cliente_senza_ruolo_conserva_il_matcher_nativo(studio):
    before = impronte(studio)
    a = replace(appuntamento(id_cliente="C1"), tipo=TipoAppuntamento.CONSULTAZIONE, procedimento="")
    write_changes(studio, original_rows={}, original_models={}, current={a.id: a})
    after = impronte(studio)
    assert after["F1"] != before["F1"] and after["F2"] != before["F2"]
    assert after["F3"] == before["F3"]


def test_agenda_cambio_ruolo_e_cancellazione_aggiornano_vecchia_e_nuova_pratica(studio):
    a = appuntamento()
    write_changes(studio, original_rows={}, original_models={}, current={a.id: a})
    before = impronte(studio)
    row = dict(studio.execute("SELECT * FROM appuntamenti WHERE id='A1'").fetchone())
    b = replace(a, procedimento="RG 456/2026")
    write_changes(studio, original_rows={a.id:row}, original_models={a.id:encode_model(a)}, current={b.id:b})
    after = impronte(studio)
    assert after["F1"] != before["F1"] and after["F2"] != before["F2"]
    assert after["F3"] == before["F3"]
    row = dict(studio.execute("SELECT * FROM appuntamenti WHERE id='A1'").fetchone())
    write_changes(studio, original_rows={b.id:row}, original_models={b.id:encode_model(b)}, current={})
    end = impronte(studio)
    assert end["F1"] == after["F1"] and end["F2"] != after["F2"] and end["F3"] == after["F3"]


@pytest.mark.parametrize("fascicolo", ["", "F1"])
def test_agenda_solo_timestamp_non_rilancia_i_presidi(studio, fascicolo):
    a = appuntamento(id_fascicolo=fascicolo)
    write_changes(studio, original_rows={}, original_models={}, current={a.id:a})
    before = impronte(studio)
    row = dict(studio.execute("SELECT * FROM appuntamenti WHERE id='A1'").fetchone())
    b = replace(a, modificato_il="2030-01-01", external_last_sync="2030-01-01")
    write_changes(studio, original_rows={a.id:row}, original_models={a.id:encode_model(a)}, current={b.id:b})
    assert impronte(studio) == before


def test_agenda_modifica_identica_non_riscrive_il_record(tmp_path, monkeypatch):
    from pct.storage import StudioDB
    agenda = Agenda(tmp_path / "agenda.json", studio_db=StudioDB.get(str(tmp_path / "studio.db")))
    a = agenda.aggiungi("Test", TipoAppuntamento.CONSULTAZIONE, "2026-12-10T09:00:00")
    original = a.modificato_il
    def forbidden():
        pytest.fail("Salvataggio senza variazioni")
    monkeypatch.setattr(agenda, "_salva", forbidden)
    assert agenda.modifica(a.id, titolo="Test").modificato_il == original


@pytest.fixture
def pec():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE pec_messages(id TEXT PRIMARY KEY,linked_fascicolo_id TEXT,metadata_json TEXT,updated_at TEXT)")
    conn.execute("CREATE TABLE pec_fascicolo_links(id TEXT PRIMARY KEY,message_id TEXT,fascicolo_id TEXT,candidates_json TEXT,seeds_json TEXT,score REAL,status TEXT,created_at TEXT)")
    conn.execute("CREATE TABLE pec_legal_events(id TEXT PRIMARY KEY,message_id TEXT,event_json TEXT,created_at TEXT)")
    conn.execute("CREATE TABLE pec_legal_hearings(id TEXT PRIMARY KEY,legal_event_id TEXT,hearing_date TEXT,updated_at TEXT)")
    revisioni.installa(conn, ("pec_messages","pec_fascicolo_links","pec_legal_events","pec_legal_hearings"), sole_tabelle_condivise=True)
    yield conn
    conn.close()


def collega(conn, id="L1", ids=("F1",), selected="F1", created="2026-11-30T10:00:00Z"):
    conn.execute("INSERT INTO pec_fascicolo_links VALUES (?,?,?,?,?,?,?,?)",
                 (id,"M1",selected,json.dumps([{"id":fid} for fid in ids]),"{}",0.8,"candidate",created))


def test_pec_classificazione_prima_dei_presidi_e_solo_fascicolo_interessato(pec):
    before = impronte(pec)
    pec.execute("INSERT INTO pec_messages VALUES ('M1','','{}','1')")
    pec.execute("INSERT INTO pec_legal_events VALUES ('E1','M1','{}','1')")
    assert impronte(pec) == before  # fonte ancora non attribuita: resta nel presidio PEC dello studio
    collega(pec)
    after = impronte(pec)
    assert after["F1"] != before["F1"] and after["F2"] == before["F2"] and after["F3"] == before["F3"]
    pec.execute("UPDATE pec_messages SET linked_fascicolo_id='F1' WHERE id='M1'")
    pec.execute("INSERT INTO pec_legal_hearings VALUES ('H1','E1','2026-12-10','1')")
    end = impronte(pec)
    assert end["F1"] != after["F1"] and end["F2"] == after["F2"] and end["F3"] == after["F3"]


def test_pec_tutti_i_candidati_e_rimozione_della_corrispondenza(pec):
    pec.execute("INSERT INTO pec_messages VALUES ('M1','','{}','1')")
    before = impronte(pec)
    collega(pec, ids=("F1","F2"), selected="")
    after = impronte(pec)
    assert after["F1"] != before["F1"] and after["F2"] != before["F2"] and after["F3"] == before["F3"]
    pec.execute("UPDATE pec_fascicolo_links SET candidates_json=? WHERE id='L1'", (json.dumps([{"id":"F1"}]),))
    end = impronte(pec)
    assert end["F1"] != after["F1"] and end["F2"] != after["F2"] and end["F3"] == after["F3"]


def test_pec_esito_linker_identico_non_e_una_nuova_fonte(pec):
    pec.execute("INSERT INTO pec_messages VALUES ('M1','F1','{}','1')")
    collega(pec)
    before = impronte(pec)
    collega(pec, id="L2", created="2026-11-30T11:00:00Z")
    assert impronte(pec) == before
    assert pec.execute("SELECT count(*) FROM pec_fascicolo_links").fetchone()[0] == 2


def test_nuovo_piano_agenda_conserva_identita_fonti_esistenti(studio):
    current = revisioni.piano_trigger(studio, ("appuntamenti",))
    old = {name:sql for name,sql in current.items() if name not in revisioni._piano_agenda_storica()}
    old.update(revisioni._piano_agenda_storica_pre_ambiti())
    for (name,) in studio.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE 'pannelli_rev_%'").fetchall():
        studio.execute('DROP TRIGGER '+name)
    for sql in old.values():
        studio.execute(sql)
    signature = revisioni.firma_piano(old)
    studio.execute("UPDATE pannelli_revisioni_schema SET firma=?,firma_fonti=?", (signature,signature))
    assert revisioni.installa(studio, ("appuntamenti",))["cambiato"]
    assert revisioni.stato(studio) == signature
    assert revisioni.stato_piano(studio) != signature
    assert not revisioni.installa(studio, ("appuntamenti",))["cambiato"]


def test_agenda_personale_senza_corrispondenze_non_rilancia_le_pratiche(studio):
    before = impronte(studio)
    a = replace(appuntamento(), tipo=TipoAppuntamento.RIUNIONE, procedimento="")
    write_changes(studio, original_rows={}, original_models={}, current={a.id:a})
    assert impronte(studio) == before


def test_conflitto_di_scrittura_non_lascia_flag_o_revisioni(studio):
    from pct.agenda_sql_writer import AgendaConflict
    a = appuntamento()
    write_changes(studio, original_rows={}, original_models={}, current={a.id:a})
    before = impronte(studio)
    with pytest.raises(AgendaConflict):
        write_changes(studio, original_rows={}, original_models={}, current={a.id:a})
    assert impronte(studio) == before
    assert studio.execute("SELECT count(*) FROM pannelli_revisioni_scritture").fetchone()[0] == 0


def test_importazione_pec_pubblica_subito_il_collegamento(tmp_path, monkeypatch):
    from pct.ical_import import EventoImportato
    agenda = Agenda(tmp_path / "agenda.json")
    snapshots = []
    save = agenda._salva
    def observe():
        snapshots.append([value.id_fascicolo for value in agenda._appuntamenti.values()])
        save()
    monkeypatch.setattr(agenda, "_salva", observe)
    event = EventoImportato(uid="PEC_TEST", titolo="Evento di test", data_ora="2026-12-10T09:00:00",
                            durata_minuti=30, tutto_giorno=False, luogo="", descrizione="",
                            stato_ical="CONFIRMED", organizzatore="")
    result = agenda.upsert_da_evento_importato(event, provider="pec_audit", id_fascicolo="F1", allow_overlap=True)
    assert result["outcome"] == "created"
    assert snapshots == [["F1"]]
    assert agenda.upsert_da_evento_importato(event, provider="pec_audit", id_fascicolo="F1", allow_overlap=True)["outcome"] == "skipped"
    assert snapshots == [["F1"]]


def test_nuovo_piano_pec_conserva_identita_ma_non_ammette_cambi_estranei(pec):
    tables = ("pec_messages","pec_fascicolo_links","pec_legal_events","pec_legal_hearings")
    old = {}
    for table in tables:
        old.update(revisioni._piano_pec_pre_ambiti(pec, table))
    for (name,) in pec.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE 'pannelli_rev_%'").fetchall():
        pec.execute('DROP TRIGGER '+name)
    for sql in old.values():
        pec.execute(sql)
    signature = revisioni.firma_piano(old)
    pec.execute("UPDATE pannelli_revisioni_schema SET firma=?,firma_fonti=?", (signature,signature))
    assert revisioni.installa(pec, tables, sole_tabelle_condivise=True)["cambiato"]
    assert revisioni.stato(pec) == signature
    assert not revisioni.installa(pec, tables, sole_tabelle_condivise=True)["cambiato"]
    pec.execute("CREATE TABLE pec_altre_fonti(id TEXT,message_id TEXT,testo TEXT)")
    revisioni.installa(pec, tables+("pec_altre_fonti",), sole_tabelle_condivise=True)
    assert revisioni.stato(pec) != signature


def test_migrazione_non_conserva_identita_per_ulteriori_regole_agenda(studio, monkeypatch):
    old = revisioni.piano_trigger(studio, ("appuntamenti",))
    for name in revisioni._piano_agenda_storica():
        old.pop(name, None)
    old.update(revisioni._piano_agenda_storica_pre_ambiti())
    for (name,) in studio.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE 'pannelli_rev_%'").fetchall():
        studio.execute('DROP TRIGGER '+name)
    for sql in old.values():
        studio.execute(sql)
    signature = revisioni.firma_piano(old)
    studio.execute("UPDATE pannelli_revisioni_schema SET firma=?,firma_fonti=?", (signature,signature))
    original = revisioni.piano_trigger
    def changed(*args, **kwargs):
        plan = original(*args, **kwargs)
        key = "pannelli_rev_appuntamenti_ti"
        plan[key] = plan[key].replace(" BEGIN ", " AND NEW.id IS NOT NULL BEGIN ")
        return plan
    monkeypatch.setattr(revisioni, "piano_trigger", changed)
    revisioni.installa(studio, ("appuntamenti",))
    assert revisioni.stato(studio) != signature


def test_agenda_scheda_senza_rg_conserva_le_condizioni_del_matcher(studio):
    studio.execute("INSERT INTO fascicoli VALUES ('F4','4','','','C1')")
    before = revisioni.leggi(studio, "F4")
    a = replace(appuntamento(id_cliente="C1"), procedimento="RG 999/2026")
    write_changes(studio, original_rows={}, original_models={}, current={a.id:a})
    assert revisioni.leggi(studio, "F4") != before
    assert revisioni.leggi(studio, "F1")[1] == 0
    assert revisioni.leggi(studio, "F2")[1] == 0


def test_candidature_malformate_non_impediscono_la_consegna_al_fascicolo_certo(pec):
    pec.execute("INSERT INTO pec_messages VALUES ('M1','F1','{}','1')")
    before = impronte(pec)
    pec.execute("INSERT INTO pec_fascicolo_links VALUES ('L1','M1','F1','non JSON','{}',1,'confirmed','1')")
    after = impronte(pec)
    assert after["F1"] != before["F1"] and after["F2"] == before["F2"] and after["F3"] == before["F3"]


def test_riunione_verificata_non_invalida_fascicoli_estranei(studio, monkeypatch):
    from types import SimpleNamespace

    from pct import riunione_udienze as modulo
    # Il test riguarda la consegna delle revisioni nella transazione composta.
    # Il verificatore della prova giuridica resta una precondizione separata.
    monkeypatch.setattr(modulo, "verifica_piano_archivio", lambda *args: None)
    for field in ("documenti_json", "attivita_json", "nome_cliente", "tribunale"):
        studio.execute("ALTER TABLE fascicoli ADD COLUMN " + field + " TEXT")
    studio.execute("UPDATE fascicoli SET documenti_json=?,attivita_json='[]',nome_cliente='Cliente sintetico',tribunale='Ufficio di test' WHERE id='F1'",
                   (json.dumps([{"id":"D1","hash_sha256":"a"*64}]),))
    studio.execute("CREATE TABLE scadenze(id TEXT PRIMARY KEY,id_fascicolo TEXT,id_appuntamento TEXT,stato TEXT,note TEXT,dati_json TEXT)")
    primary = replace(appuntamento(id_fascicolo="F1"), id="P1", cliente="Cliente sintetico", tribunale="Ufficio di test", note="ARCHIVIO_FATTO:CF1")
    duplicate = replace(appuntamento(), cliente="Cliente sintetico", tribunale="Ufficio di test", external_provider="pec_audit",
                        external_profile_id="pec_scadenziario", external_uid="PEC_AUDIT:docpresidio:F1:D1:udienza:2026-12-10:deadline")
    write_changes(studio, original_rows={}, original_models={}, current={primary.id:primary,duplicate.id:duplicate})
    def save(table, rows, inserter, delete_all=False):
        with studio:
            for row in rows:
                inserter(studio,row)
    database = SimpleNamespace(conn=studio,backend_kind="sqlite",salva_tabella=save)
    plan = {"fascicolo_id":"F1","documento_id":"D1","prova_sha256":"a"*64,"fatto_id":"FAT1","estratto":"Test tecnico di instradamento",
            "data_ora":primary.data_ora,"canonico_id":primary.id,"canonico_fatto_id":"CF1","duplicato_id":duplicate.id,
            "canonico_impronta":modulo.impronta_riga(primary.to_dict()),"duplicato_impronta":modulo.impronta_riga(duplicate.to_dict())}
    before = impronte(studio)
    result = modulo.riunisci_udienza(database,"studio-prova",plan,attore="collaudo",registro=object())
    after = impronte(studio)
    assert result["duplicato_id"] == duplicate.id
    assert studio.execute("SELECT stato FROM appuntamenti WHERE id=?",(duplicate.id,)).fetchone()[0] == "ANNULLATO"
    assert after["F1"] != before["F1"] and after["F2"] == before["F2"] and after["F3"] == before["F3"]
    assert studio.execute("SELECT count(*) FROM pannelli_revisioni_scritture").fetchone()[0] == 0


def test_casella_di_studio_non_rilancia_pratiche_senza_nuove_fonti_collegate(studio):
    from web.services.pannelli_pronti_fonti import TABELLE_STUDIO
    assert "email_mailbox_records" not in TABELLE_STUDIO
    studio.execute("CREATE TABLE email_mailbox_records(message_key TEXT PRIMARY KEY,read_state TEXT,payload_json TEXT,updated_at TEXT)")
    old = revisioni.piano_trigger(studio, TABELLE_STUDIO)
    for name in revisioni._piano_agenda_storica():
        old.pop(name,None)
    old.update(revisioni._piano_agenda_storica_pre_ambiti())
    old.update(revisioni._piano_casella_pre_ambiti(studio))
    for (name,) in studio.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE 'pannelli_rev_%'").fetchall():
        studio.execute('DROP TRIGGER '+name)
    for sql in old.values():
        studio.execute(sql)
    signature = revisioni.firma_piano(old)
    studio.execute("UPDATE pannelli_revisioni_schema SET firma=?,firma_fonti=?", (signature,signature))
    studio.execute("INSERT INTO pannelli_revisioni_tabelle VALUES ('email_mailbox_records',5)")
    before = impronte(studio)
    revisioni.installa(studio,TABELLE_STUDIO)
    assert revisioni.stato(studio) == signature
    assert impronte(studio) == before  # la migrazione non rende superati i pannelli validi
    studio.execute("INSERT INTO email_mailbox_records VALUES ('M1','unread','{}','1')")
    studio.execute("UPDATE email_mailbox_records SET read_state='read',payload_json='{}',updated_at='2'")
    assert impronte(studio) == before
    studio.execute("UPDATE fascicoli SET numero='nuovo' WHERE id='F1'")
    after = impronte(studio)
    assert after["F1"] != before["F1"] and after["F2"] == before["F2"] and after["F3"] == before["F3"]


@pytest.mark.parametrize("expected", [False, True])
def test_noop_agenda_non_nasconde_uno_snapshot_sql_superato(tmp_path, expected):
    from pct.agenda_sql_writer import AgendaConflict
    from pct.storage import StudioDB
    database = StudioDB.get(str(tmp_path / "studio.db"))
    first = Agenda(tmp_path / "agenda.json", studio_db=database)
    a = first.aggiungi("Originale", TipoAppuntamento.ALTRO, "2026-12-10T09:00:00")
    stale = Agenda(tmp_path / "agenda.json", studio_db=database)
    token = stale.revision_token(a.id)
    first.modifica(a.id, titolo="Confermato da altro processo")
    with pytest.raises(AgendaConflict):
        stale.modifica(a.id, titolo="Originale", **({"expected_version":token} if expected else {}))
    assert Agenda(tmp_path / "agenda.json", studio_db=database).get(a.id).titolo == "Confermato da altro processo"


@pytest.mark.parametrize("sql", [False, True])
def test_modello_agenda_modificato_direttamente_viene_salvato(tmp_path, sql):
    from pct.storage import StudioDB
    database = StudioDB.get(str(tmp_path / "studio.db")) if sql else None
    agenda = Agenda(tmp_path / "agenda.json", studio_db=database)
    a = agenda.aggiungi("Originale", TipoAppuntamento.ALTRO, "2026-12-10T09:00:00")
    a.titolo = "Nuovo valore"
    agenda.modifica(a.id, titolo="Nuovo valore")
    assert Agenda(tmp_path / "agenda.json", studio_db=database).get(a.id).titolo == "Nuovo valore"
