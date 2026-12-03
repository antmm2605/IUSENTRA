from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from pct.storage import StudioDB
from pct.time_tracking import GestioneTimeTracking
from pct.timesheet import GestioneTimesheet


def test_arresti_concorrenti_restituiscono_la_stessa_voce(tmp_path):
    percorso = str(tmp_path / "studio.db")
    primo_db = StudioDB(percorso)
    secondo_db = StudioDB(percorso)
    timer = GestioneTimeTracking(studio_db=primo_db).start(user_id="operatore")
    partenza = Barrier(2)

    def chiudi(database):
        timers = GestioneTimeTracking(studio_db=database)
        timesheet = GestioneTimesheet(studio_db=database)
        partenza.wait(timeout=10)
        _, voce = timers.chiudi_con_timesheet(
            timer.id, "operatore", timesheet,
            lambda _: timesheet.crea(descrizione="Esame atti", minuti=2, id_utente="operatore"),
        )
        return voce.id

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            esiti = list(pool.map(chiudi, (primo_db, secondo_db)))
        assert esiti[0] == esiti[1]
        assert [voce.id for voce in GestioneTimesheet(studio_db=primo_db).tutte()] == esiti[:1]
        letto = GestioneTimeTracking(studio_db=primo_db).get(timer.id)
        assert letto.status == "stopped"
        assert letto.timesheet_entry_id == esiti[0]
    finally:
        primo_db.chiudi()
        secondo_db.chiudi()


def test_arresto_fallito_ripristina_timer_e_voce_e_conserva_lo_scarto(tmp_path):
    db = StudioDB(str(tmp_path / "studio.db"))
    try:
        timers = GestioneTimeTracking(studio_db=db)
        timesheet = GestioneTimesheet(studio_db=db)
        timer = timers.start(user_id="operatore")

        def errore_dopo_la_scrittura(_):
            timesheet.crea(descrizione="Esame atti", minuti=2)
            raise RuntimeError("interruzione simulata")

        with pytest.raises(RuntimeError, match="interruzione simulata"):
            timers.chiudi_con_timesheet(timer.id, "operatore", timesheet, errore_dopo_la_scrittura)
        assert GestioneTimeTracking(studio_db=db).get(timer.id).status == "running"
        assert GestioneTimesheet(studio_db=db).tutte() == []

        scartato, voce = timers.chiudi_con_timesheet(
            timer.id, "operatore", timesheet, errore_dopo_la_scrittura, scarta=True,
        )
        assert scartato.discarded and voce is None
        with pytest.raises(RuntimeError, match="già stato scartato"):
            timers.chiudi_con_timesheet(timer.id, "operatore", timesheet, errore_dopo_la_scrittura)
        assert GestioneTimesheet(studio_db=db).tutte() == []
    finally:
        db.chiudi()


@pytest.mark.parametrize("sql", [True, False], ids=["sqlite", "json"])
def test_archivi_distinti_recuperano_un_collegamento_interrotto(tmp_path, monkeypatch, sql):
    from types import SimpleNamespace
    from web.services import topbar_timer

    timer_db = StudioDB(str(tmp_path / "timer.db")) if sql else None
    ore_db = StudioDB(str(tmp_path / "ore.db")) if sql else None
    carica_timer = lambda: GestioneTimeTracking(str(tmp_path / "timer.json"), studio_db=timer_db)
    carica_ore = lambda: GestioneTimesheet(str(tmp_path / "ore.json"), studio_db=ore_db)
    monkeypatch.setattr(topbar_timer, "get_time_tracking", carica_timer)
    monkeypatch.setattr(topbar_timer, "get_timesheet", carica_ore)
    utente = SimpleNamespace(id="op", username="op")
    try:
        timers = carica_timer()
        timer = timers.start(user_id=utente.id, description="Esame atti")

        def non_collegato(*_args):
            raise RuntimeError("interruzione simulata")

        monkeypatch.setattr(timers, "collega_timesheet", non_collegato)
        with pytest.raises(RuntimeError, match="interruzione simulata"):
            topbar_timer._chiudi_su_archivi_distinti(utente, timer.id, timers, carica_ore(), False, None)
        assert [riga.id for riga in carica_timer().da_registrare_per_utente("op")] == [timer.id]
        [esistente] = carica_ore().tutte()
        collegato, voce = topbar_timer._chiudi_su_archivi_distinti(
            utente, timer.id, carica_timer(), carica_ore(), False, None,
        )
        assert voce.id == esistente.id == collegato.timesheet_entry_id
        assert carica_timer().da_registrare_per_utente("op") == []
        assert len(carica_ore().tutte()) == 1
    finally:
        if sql:
            timer_db.chiudi()
            ore_db.chiudi()



def test_arresti_json_concorrenti_preservano_anche_le_altre_voci(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from web.services import topbar_timer

    carica_timer = lambda: GestioneTimeTracking(str(tmp_path / "timer.json"))
    carica_ore = lambda: GestioneTimesheet(str(tmp_path / "ore.json"))
    monkeypatch.setattr(topbar_timer, "get_time_tracking", carica_timer)
    monkeypatch.setattr(topbar_timer, "get_timesheet", carica_ore)
    utente = SimpleNamespace(id="op", username="op")
    timer = carica_timer().start(user_id=utente.id, description="Esame atti")
    riserva = carica_ore()
    partenza = Barrier(2)

    def chiudi(_):
        timers, ore = carica_timer(), carica_ore()
        partenza.wait(timeout=10)
        _, voce = topbar_timer._chiudi_su_archivi_distinti(utente, timer.id, timers, ore, False, None)
        return voce.id

    with ThreadPoolExecutor(max_workers=2) as pool:
        esiti = list(pool.map(chiudi, range(2)))
    assert esiti[0] == esiti[1]
    manuale = riserva.crea(descrizione="Voce manuale", minuti=3, id_utente=utente.id)
    assert {voce.id for voce in carica_ore().tutte()} == {esiti[0], manuale.id}
    assert carica_timer().get(timer.id).timesheet_entry_id == esiti[0]
