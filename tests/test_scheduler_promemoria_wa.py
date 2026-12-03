from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from pct.agenda import Agenda, TipoAppuntamento
from pct.clienti import GestioneClienti, Recapiti, TipoCliente
from pct.config_studio import GestioneConfigStudio
from pct.scheduler_promemoria_wa import esegui_promemoria_studio
from pct.registro_notifiche_whatsapp import leggi_registro_whatsapp
from pct.scheduler_worker import start_scheduler_worker
from tests.test_web_bootstrap import _cfg_web


def _studio(root: Path, *, abilitato: bool, orario: str, numero: str = "") -> dict:
    paths = {
        "STUDIO_CONFIG": str(root / "config" / "studio.json"),
        "CLIENTI_DB": str(root / "clienti.json"),
        "AGENDA_DB": str(root / "agenda.json"),
        "NOTIFICHE_LOG": str(root / "notifiche" / "log.json"),
    }
    config = GestioneConfigStudio(paths["STUDIO_CONFIG"])
    dati = config.config
    dati.scheduler.wa_reminder_abilitato = abilitato
    dati.scheduler.wa_reminder_ora = orario
    dati.whatsapp.callmebot_key = "chiave-simulata"
    config.aggiorna(dati)
    if numero:
        clienti = GestioneClienti(paths["CLIENTI_DB"])
        cliente = clienti.nuovo(TipoCliente.PERSONA_FISICA, nome="Cliente", cognome="Prova",
                                recapiti=Recapiti(cellulare=numero))
        Agenda(paths["AGENDA_DB"]).aggiungi(
            "Consultazione simulata", TipoAppuntamento.CONSULTAZIONE, "2027-01-21T11:00:00",
            id_cliente=cliente.id,
        )
    return paths


def test_promemoria_rispetta_preferenza_orario_e_separazione_studi(tmp_path, monkeypatch):
    conto = []

    def trasporto_finto(numero, _msg, _config):
        conto.append(numero)
        return {"ok": True}

    monkeypatch.setattr("pct.notifiche_wa.invia_messaggio", trasporto_finto)
    primo = _studio(tmp_path / "uno", abilitato=True, orario="18:25", numero="+390000000001")
    secondo = _studio(tmp_path / "due", abilitato=False, orario="18:25", numero="+390000000002")
    terzo = _studio(tmp_path / "tre", abilitato=True, orario="19:10", numero="+390000000003")
    ora = datetime(2027, 1, 20, 18, 25, tzinfo=ZoneInfo("Europe/Rome"))

    def esegui(paths, istante):
        return esegui_promemoria_studio(paths, istante, backend=lambda: None,
                                        mirror=lambda valori, chiave, _default: valori[chiave])

    assert esegui(primo, ora) == {"inviati": 1, "errori": 0}
    assert esegui(primo, ora) is None
    assert esegui(secondo, ora) is None
    assert esegui(terzo, ora) is None
    assert esegui(terzo, ora.replace(hour=19, minute=10)) == {"inviati": 1, "errori": 0}
    assert conto == ["+390000000001", "+390000000003"]
    assert leggi_registro_whatsapp(Path(secondo["NOTIFICHE_LOG"])) == []
    for paths, numero in ((primo, conto[0]), (terzo, conto[1])):
        [voce] = leggi_registro_whatsapp(Path(paths["NOTIFICHE_LOG"]))
        assert voce["numero"] == numero
        assert voce["origine"] == "scheduler" and voce["esito"] == {"ok": True}


def test_worker_usa_preferenza_salvata_senza_riavvio(tmp_path, monkeypatch):
    monkeypatch.delenv("PCT_DISABLE_SCHEDULER", raising=False)
    monkeypatch.delenv("PCT_SCHEDULER_RUNNING", raising=False)
    monkeypatch.setattr(
        "web.services.archivio_letture_runtime.riprendi_eventi_lettura",
        lambda app: {"tenant": 1, "trovati": 0, "avviati": 0},
    )
    conto = []

    def trasporto_finto(numero, _msg, _config):
        conto.append(numero)
        return {"ok": True}

    monkeypatch.setattr("pct.notifiche_wa.invia_messaggio", trasporto_finto)
    paths = _studio(tmp_path, abilitato=False, orario="17:15")
    paths["STUDIO_DB"] = str(tmp_path / "studio.db")
    app = start_scheduler_worker({**_cfg_web(tmp_path), **paths, "MULTI_TENANT": False})
    app.config.update(paths)
    app.config["PCT_SCHEDULER_NOW_FOR_TESTS"] = datetime(2027, 1, 20, 17, 15, tzinfo=ZoneInfo("Europe/Rome"))
    scheduler = app.config["PCT_SCHEDULER"]
    try:
        from pct.storage import StudioDB

        db = StudioDB.get(app.config["STUDIO_DB"])
        cliente = GestioneClienti(paths["CLIENTI_DB"], studio_db=db).nuovo(
            TipoCliente.PERSONA_FISICA, nome="Cliente SQL", recapiti=Recapiti(cellulare="+390000000004"),
        )
        Agenda(paths["AGENDA_DB"], studio_db=db).aggiungi(
            "Consultazione SQL", TipoAppuntamento.CONSULTAZIONE, "2027-01-21T11:00:00", id_cliente=cliente.id,
        )
        job = scheduler.get_job("wa_reminder")
        assert "minute='*'" in str(job.trigger)
        assert job.func()["skipped"] is True
        config = GestioneConfigStudio(paths["STUDIO_CONFIG"])
        dati = config.config
        dati.scheduler.wa_reminder_abilitato = True
        config.aggiorna(dati)
        assert job.func()["inviati"] == 1
        assert job.func()["skipped"] is True
        assert conto == ["+390000000004"]
        [voce] = leggi_registro_whatsapp(Path(paths["NOTIFICHE_LOG"]))
        assert voce["cliente"] == "Cliente SQL" and voce["numero"] == conto[0]
        assert voce["origine"] == "scheduler" and voce["esito"] == {"ok": True}
    finally:
        scheduler.shutdown(wait=False)


def test_promemoria_esclude_appuntamenti_chiusi_e_rinviati(tmp_path, monkeypatch):
    from datetime import date, timedelta
    from pct.agenda import StatoAppuntamento
    from pct.notifiche_wa import pianifica_promemoria_domani
    from web.services.react_impostazioni_notifications import _domani_payload

    paths = _studio(tmp_path, abilitato=True, orario="18:25")
    agenda = Agenda(paths["AGENDA_DB"])
    clienti = GestioneClienti(paths["CLIENTI_DB"])
    cliente = clienti.nuovo(TipoCliente.PERSONA_FISICA, nome="Cliente", cognome="Prova",
                            recapiti=Recapiti(cellulare="+390000000001"))
    domani = date.today() + timedelta(days=1)
    attesi = []
    for indice, stato in enumerate(StatoAppuntamento):
        evento = agenda.aggiungi(
            f"Appuntamento {stato.value}", TipoAppuntamento.CONSULTAZIONE,
            f"{domani.isoformat()}T{9 + indice:02}:00:00", id_cliente=cliente.id,
        )
        agenda.cambia_stato(evento.id, stato)
        if stato in {StatoAppuntamento.PROGRAMMATO, StatoAppuntamento.CONFERMATO}:
            attesi.append(evento.id)
    monkeypatch.setattr("web.services.react_impostazioni_notifications._agenda", lambda: agenda)
    piano = pianifica_promemoria_domani(agenda, clienti.get, "Studio collaudo")
    assert [riga["id_appuntamento"] for riga in piano] == attesi
    assert [riga["id"] for riga in _domani_payload({cliente.id: cliente})] == attesi
