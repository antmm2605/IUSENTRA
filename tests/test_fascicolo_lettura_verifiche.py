"""Le verifiche automatiche dei presìdi: registro, necessità, collegamento PEC per ruolo, orchestrazione."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from pct.pec_pipeline import PecAuditRepository
from tests.test_fascicolo_pec_presidio import _inserisci, _repository
from tests.test_react_shell import _app
from web.services import fascicolo_lettura_verifiche as servizio


def test_payload_presidi_conserva_esiti_sql_e_distingue_archivio_da_indice(monkeypatch):
    from lex.context.fascicolo_lettura_context import _verifiche
    from web.services import registro_letture_runtime, correlazioni_ricevute_archivio

    lettore = SimpleNamespace(lettore="motore_documenti", completa=True, letti=77,
                             da_leggere=0, errori=0, ultima_lettura="2026-10-12T05:51:00Z")
    stato = SimpleNamespace(lettori=[lettore], per_oggetto=[])
    monkeypatch.setattr(registro_letture_runtime, "registro_corrente", lambda: SimpleNamespace(stato_fascicolo=lambda *a, **k: stato))
    monkeypatch.setattr(registro_letture_runtime, "tenant_corrente", lambda: "studio-controllato")
    monkeypatch.setattr(correlazioni_ricevute_archivio, "depositi_da_archivio", lambda f: [SimpleNamespace(stato="CONSEGNATO") for _ in range(2)])
    monkeypatch.setattr(servizio, "leggi_registro", lambda fid: {
        "completata_il": "2026-10-12T09:58:00+02:00", "in_corso": False,
        "esiti": {"depositi": {"esito": "controllate", "controllati": 9, "pendenti": 2},
                  "notifiche": {"esaminati": 3, "riallineati": 1},
                  "documenti": {"documenti": 77, "letti": 73, "errori": 0},
                  "pec": {"esaminate": 1, "collegate": 0, "da_confermare": [{"id": "M1", "motivo": "Ufficio discordante"}]}},
    })
    esiti = _verifiche(SimpleNamespace(id="F001"))["esiti"]
    assert esiti["depositi"]["controllati"] == 2
    assert esiti["depositi"]["polling"]["controllati"] == 9
    assert esiti["documenti"]["letti"] == 77
    assert esiti["documenti"]["indice_pronti"] == 73
    assert esiti["notifiche"] == {"esaminati": 3, "riallineati": 1}
    assert esiti["pec"]["esaminate"] == 1
    assert esiti["pec"]["da_confermare"][0]["motivo"] == "Ufficio discordante"

ROME = ZoneInfo("Europe/Rome")
HEADERS = {"X-API-Key": "react-test-key"}


@pytest.mark.parametrize("changes", [
    {"cliente": ""}, {"ufficio": "Tribunale di Milano"},
    {"numero_rg": "777"}, {"numero_rg": "777/2025"},
    {"codice_fiscale_cliente": "RSSMRA80A01H501A"},
])
def test_verifica_pec_non_certifica_identita_incompleta_o_discordante(tmp_path, changes):
    repository = _repository(tmp_path)
    _inserisci(repository, "M-incompleta", "Comunicazione R.G. 777/2026")
    profile = {"numero_rg": "777/2026", "cliente": "Anna Bianchi", "ufficio": "Tribunale di Torino", **changes}
    with repository.connect() as conn:
        conn.execute("INSERT INTO pec_parsed_versions (id,message_id,version,parser_version,parsed_json,parsed_sha256,created_at) VALUES ('v-incompleta','M-incompleta',1,'1',?,'sha','2026-09-01')", (json.dumps({"procedural_profile": profile}),))
    case = SimpleNamespace(id="F1", numero_rg="777", anno_rg=2026, nome_cliente="Anna Bianchi", tribunale="Tribunale di Torino", depositi_pct=[])
    result = servizio.verifica_pec(case, repository=repository)
    assert result["collegate"] == 0
    assert [item["id"] for item in result["da_confermare"]] == ["M-incompleta"]
    with repository.connect() as conn:
        assert conn.execute("SELECT linked_fascicolo_id FROM pec_messages WHERE id='M-incompleta'").fetchone()[0] == ""
        assert conn.execute("SELECT count(*) FROM pec_fascicolo_links").fetchone()[0] == 0


def test_collegamento_identita_congiunta_preserva_tenant_decisione_manuale_e_replay(tmp_path):
    repository = _repository(tmp_path)
    _inserisci(repository, "M-congiunta", "Comunicazione R.G. 777/2026")
    _inserisci(repository, "M-manuale", "Comunicazione R.G. 777/2026", linked="F-MANUALE")
    profile = {"numero_rg": "777/2026", "cliente": "Anna Bianchi", "ufficio": "Tribunale di Torino"}
    with repository.connect() as conn:
        for identifier in ("M-congiunta", "M-manuale"):
            conn.execute("INSERT INTO pec_parsed_versions (id,message_id,version,parser_version,parsed_json,parsed_sha256,created_at) VALUES (?,?,1,'1',?,'sha','2026-09-01')", ("v-" + identifier, identifier, json.dumps({"procedural_profile": profile})))
    case = SimpleNamespace(id="F1", numero_rg="777", anno_rg=2026, nome_cliente="Anna Bianchi", tribunale="Tribunale di Torino")
    repository.tenant_id = "altro-studio"
    assert not servizio._collega_per_ruolo(repository, "M-congiunta", "F1", fascicolo=case)
    repository.tenant_id = "default"
    assert not servizio._collega_per_ruolo(repository, "M-manuale", "F1", fascicolo=case)
    assert servizio._collega_per_ruolo(repository, "M-congiunta", "F1", fascicolo=case)
    assert servizio._collega_per_ruolo(repository, "M-congiunta", "F1", fascicolo=case)
    with repository.connect() as conn:
        assert conn.execute("SELECT count(*) FROM pec_fascicolo_links WHERE message_id='M-congiunta'").fetchone()[0] == 1
        assert conn.execute("SELECT linked_fascicolo_id FROM pec_messages WHERE id='M-manuale'").fetchone()[0] == "F-MANUALE"
        evidence = json.loads(conn.execute("SELECT seeds_json FROM pec_fascicolo_links WHERE message_id='M-congiunta'").fetchone()[0])["identity_evidence"]
        assert evidence["complete_match"]


def test_leggi_registro_get_solo_sql_senza_ddl(tmp_path, monkeypatch):
    import sqlite3
    from flask import Flask
    from pct.discordanze_letture_repository import RegistroDiscordanze
    from web.services.registro_letture_runtime import registro_per_percorsi

    paths = {"REGISTRO_LETTURE_DB": str(tmp_path / "registro.db")}
    registro = registro_per_percorsi(paths)
    saved = {"esiti": {"pec": {"esaminate": 2}}, "in_corso": False}
    RegistroDiscordanze(registro).pubblica_esito("single-studio", "F1", saved)
    statements = []
    connect = sqlite3.connect

    def traced(*args, **kwargs):
        conn = connect(*args, **kwargs)
        conn.set_trace_callback(statements.append)
        return conn

    monkeypatch.setattr(sqlite3, "connect", traced)
    with Flask("registro-consultivo").test_request_context("/lettura", method="GET"):
        for _ in range(2):
            assert servizio.leggi_registro("F1", paths=paths)["esiti"] == saved["esiti"]
    assert statements
    assert not any(word in sql.upper() for sql in statements
                   for word in ("CREATE ", "ALTER ", "DROP ", "INSERT ", "UPDATE ", "DELETE "))


def test_leggi_registro_get_non_crea_archivio_assente(tmp_path):
    import sqlite3
    from flask import Flask

    path = tmp_path / "non-preparato" / "registro.db"
    with Flask("registro-assente").test_request_context("/lettura", method="GET"):
        with pytest.raises((FileNotFoundError, sqlite3.OperationalError)):
            servizio.leggi_registro("F1", paths={"REGISTRO_LETTURE_DB": str(path)})
    assert not path.exists()


def test_registro_per_fascicolo_e_necessita_delle_verifiche(tmp_path: Path):
    from web.services.registro_letture_runtime import registro_per_percorsi

    paths = {"FASCICOLI_DB": str(tmp_path / "dati" / "fascicoli" / "fascicoli.json")}
    registro_per_percorsi(paths)
    assert servizio.leggi_registro("F1", paths=paths) == {"in_corso": False}
    assert servizio.verifiche_necessarie(servizio.leggi_registro("F1", paths=paths)) is True
    adesso = datetime.now(ROME)
    servizio.scrivi_registro("F1", {"eseguita_il": adesso.isoformat(timespec="seconds"), "esiti": {"pec": {"esaminate": 2}}, "in_corso": True}, paths=paths)
    record = servizio.leggi_registro("F1", paths=paths)
    assert record["esiti"]["pec"]["esaminate"] == 2 and record["in_corso"] is True
    assert record["eseguita_il_it"].startswith(adesso.strftime("%d/%m/%Y"))
    assert servizio.verifiche_necessarie(record) is False
    assert servizio.verifiche_necessarie(record, forza=True) is True
    servizio.scrivi_registro("F1", {**record, "in_corso": False}, paths=paths)
    assert servizio.leggi_registro("F1", paths=paths)["in_corso"] is False
    vecchio = (adesso - timedelta(minutes=servizio.INTERVALLO_MINUTI + 1)).isoformat(timespec="seconds")
    servizio.scrivi_registro("F1", {"eseguita_il": vecchio, "esiti": {}}, paths=paths)
    assert servizio.verifiche_necessarie(servizio.leggi_registro("F1", paths=paths)) is True
    assert (tmp_path / "dati" / "intelligence" / "registro_letture.db").exists()
    mirror = tmp_path / "dati" / "intelligence" / "lettura_verifiche.json"
    mirror.write_text(json.dumps({"F1": {"eseguita_il": adesso.isoformat()}}), encoding="utf-8")
    assert servizio.leggi_registro("F1", paths=paths)["eseguita_il"] == vecchio


def test_verifica_pec_collega_il_ruolo_citato_da_un_ufficio_e_lascia_da_confermare_il_resto(tmp_path: Path):
    repository: PecAuditRepository = _repository(tmp_path)
    _inserisci(repository, "M1", "Comunicazione di cancelleria n. 777/2026 - udienza", received="2026-09-01T09:00:00")
    _inserisci(repository, "M2", "Documenti per Anna Bianchi", received="2026-09-02T09:00:00")
    _inserisci(repository, "M3", "Già collegata", linked="F1", received="2026-09-03T09:00:00")
    with repository.connect() as conn:
        profile = {"procedural_profile": {"numero_rg": "777/2026", "cliente": "Anna Bianchi", "ufficio": "Tribunale di Torino"}}
        conn.execute("INSERT INTO pec_parsed_versions (id, message_id, version, parser_version, parsed_json, parsed_sha256, created_at) VALUES ('v1','M1',1,'1',?,'p1','2026-09-01T09:05:00')", (json.dumps(profile),))
        conn.commit()
    fascicolo = SimpleNamespace(id="F1", numero_rg="777", anno_rg=2026, nome_cliente="Anna Bianchi", tribunale="Tribunale di Torino", depositi_pct=[])

    esito = servizio.verifica_pec(fascicolo, repository=repository)

    assert esito["esaminate"] == 3 and esito["collegate"] == 1
    assert [voce["id"] for voce in esito["da_confermare"]] == ["M2"]
    with repository.connect() as conn:
        riga = conn.execute("SELECT linked_fascicolo_id, status FROM pec_messages WHERE id='M1'").fetchone()
        assert riga["linked_fascicolo_id"] == "F1" and riga["status"] == "linked"
        link = conn.execute("SELECT fascicolo_id, status, score FROM pec_fascicolo_links WHERE message_id='M1'").fetchone()
        assert link["fascicolo_id"] == "F1" and link["status"] == "ruolo_certificato_ufficio" and link["score"] == 1.0
        # Il presidio riparte sul messaggio (validate → link) e il linker automatico non sovrascrive il collegamento certificato.
        job_types = {str(row["job_type"]) for row in conn.execute("SELECT job_type FROM pec_jobs WHERE message_id='M1'").fetchall()}
        assert job_types <= {"validate", "link"}
        assert conn.execute("SELECT linked_fascicolo_id FROM pec_messages WHERE id='M2'").fetchone()["linked_fascicolo_id"] == ""


def test_verifica_pec_non_collega_il_ruolo_se_il_mittente_non_e_un_ufficio(tmp_path: Path):
    repository = _repository(tmp_path)
    with repository.connect() as conn:
        conn.execute(
            "INSERT INTO pec_messages (id, tenant_id, account_email, folder, mime_sha256, mime_size, original_mime, received_at, ingested_at, status, quality_status, signature_status, linked_fascicolo_id, metadata_json) "
            "VALUES ('M9','default','studio@pec.it','INBOX','sha9',10,X'00','2026-09-01T09:00:00','2026-09-01T09:00:00','parsed','verde','valida','',?)",
            (json.dumps({"headers": {"subject": "Vi scrivo per il ruolo 777/2026", "from": "controparte@pec.privato.it"}}),),
        )
        conn.commit()
    esito = servizio.verifica_pec(SimpleNamespace(id="F1", numero_rg="777", anno_rg=2026, nome_cliente="Anna Bianchi", depositi_pct=[]), repository=repository)
    assert esito["collegate"] == 0 and [voce["corrispondenza"] for voce in esito["da_confermare"]] == ["rg"]


def test_verifica_pec_collega_rg_da_profilo_ufficio_anche_con_mittente_legalmail(tmp_path: Path):
    repository = _repository(tmp_path)
    with repository.connect() as conn:
        metadata = {"headers": {"subject": "POSTA CERTIFICATA: COMUNICAZIONE 777/2026/LAV", "from": "posta-certificata@legalmail.it"}}
        conn.execute(
            "INSERT INTO pec_messages (id, tenant_id, account_email, folder, mime_sha256, mime_size, original_mime, received_at, ingested_at, status, quality_status, signature_status, linked_fascicolo_id, metadata_json) "
            "VALUES ('M10','default','studio@pec.it','INBOX','sha10',10,X'00','2026-09-01T09:00:00','2026-09-01T09:00:00','link_candidates','giallo','non_applicabile','',?)",
            (json.dumps(metadata),),
        )
        parsed = {
            "procedural_profile": {
                "numero_rg": "777/2026",
                "codice_ufficio": "001",
                "ufficio": "Tribunale di Torino",
                "cliente": "Anna Bianchi",
                "giudice": "GIUDICE TEST",
                "cancelleria": "CANCELLERIA TEST",
                "oggetto_evento": "COMUNICAZIONE DI CANCELLERIA",
            }
        }
        conn.execute(
            "INSERT INTO pec_parsed_versions (id, message_id, version, parser_version, parsed_json, parsed_sha256, created_at) VALUES ('v10','M10',1,'1',?,'p10','2026-09-01T09:05:00')",
            (json.dumps(parsed),),
        )
        repository._insert_validation_report(
            conn,
            message_id="M10",
            parsed_version_id="v10",
            report={
                "event_type": "pct_deposito",
                "severity": "warning",
                "issues": [],
            },
            actor="test",
        )
        conn.commit()

    esito = servizio.verifica_pec(SimpleNamespace(id="F1", numero_rg="777", anno_rg=2026, nome_cliente="Anna Bianchi", tribunale="Tribunale di Torino", depositi_pct=[]), repository=repository)

    assert esito["esaminate"] == 1 and esito["collegate"] == 1 and esito["da_confermare"] == []
    with repository.connect() as conn:
        riga = conn.execute("SELECT linked_fascicolo_id, status FROM pec_messages WHERE id='M10'").fetchone()
        assert riga["linked_fascicolo_id"] == "F1" and riga["status"] == "linked"


def test_esegui_verifiche_registra_gli_esiti_e_le_lacune(tmp_path: Path, monkeypatch):
    from pct.fascicoli import TipoFascicolo
    from tests.test_archivio_letture_runtime import _app as app_con_archivi_nativi
    from tests.test_catena_notturna_fascicolo_completo import _ai_sintetica

    _ai_sintetica(monkeypatch)
    app = app_con_archivi_nativi(tmp_path)
    with app.app_context():
        fascicoli = app.extensions["core_runtime"]["get_fascicoli"]()
        fascicolo = fascicoli.nuovo("Rossi / Verdi", TipoFascicolo.ALTRO, nome_cliente="Mario Rossi", tipo_procedimento="Arbitrato rituale", numero_rg="1", anno_rg=2026)
    monkeypatch.setattr(servizio, "verifica_pec", lambda fascicolo, repository=None: {"esaminate": 1, "collegate": 1, "job_eseguiti": 1, "da_confermare": []})
    monkeypatch.setattr(servizio, "verifica_notifiche", lambda fascicolo_id: {"esaminati": 0, "riallineati": 0})
    monkeypatch.setattr(servizio, "verifica_documenti", lambda fascicolo_id, tenant_slug="": (_ for _ in ()).throw(RuntimeError("OCR non disponibile")))
    monkeypatch.setattr(servizio, "verifica_depositi", lambda app_, fascicolo, paths: {"pendenti": 0, "esito": "nessun_deposito_in_corso"})

    record = servizio.esegui_verifiche(app, fascicolo.id, paths={"FASCICOLI_DB": app.config["FASCICOLI_DB"]})

    assert record["esiti"]["pec"]["collegate"] == 1
    assert record["esiti"]["depositi"]["esito"] == "nessun_deposito_in_corso"
    assert record["errori"]["documenti"] == "OCR non disponibile"
    assert [voce["tipo"] for voce in record["lacune_conoscenza"]] == ["rito"]
    letto = servizio.leggi_registro(fascicolo.id, paths={"FASCICOLI_DB": app.config["FASCICOLI_DB"]})
    assert letto["esiti"]["pec"]["collegate"] == 1 and letto["completata_il"]

    # La lettura del fascicolo non deve più fondarsi sui checkpoint JSON storici:
    # gli esiti visibili arrivano dal nuovo archivio SQL dei motori.
    with app.app_context():
        from lex.context.fascicolo_lettura_context import load_fascicolo_lettura_context

        lettura = load_fascicolo_lettura_context(fascicolo_id=fascicolo.id)
    assert lettura["verifiche"]["source_of_truth"] == "archivio_letture_sql"
    assert lettura["verifiche"]["esiti"].get("pec", {}).get("collegate", 0) == 0
    assert "1 messaggi esaminati, 1 collegati automaticamente" not in lettura["narrativa"]


def test_endpoint_lettura_avvia_le_verifiche_in_sfondo(tmp_path: Path, monkeypatch):
    from pct.fascicoli import TipoFascicolo
    from web.blueprints import api_v1_react

    avvii: list[tuple] = []
    monkeypatch.setattr(servizio, "avvia_verifiche_in_background", lambda app, fascicolo_id, **kwargs: avvii.append((fascicolo_id, kwargs.get("forza"))) or True)
    api_v1_react._LETTURA_CACHE.clear()
    app = _app(tmp_path)
    with app.app_context():
        fascicolo = app.extensions["core_runtime"]["get_fascicoli"]().nuovo("Neri / Blu", TipoFascicolo.CIVILE, nome_cliente="Anna Neri")
    with app.test_client() as client:
        risposta = client.get(f"/api/v1/ui/fascicoli/{fascicolo.id}/lettura?aggiorna=1", headers=HEADERS)
    assert risposta.status_code == 200
    assert risposta.get_json()["lettura"]["verifiche"]["in_corso"] is True
    assert avvii == [(fascicolo.id, True)]
    api_v1_react._LETTURA_CACHE.clear()


def test_endpoint_lettura_apertura_normale_non_avvia_verifiche_pesanti(tmp_path: Path, monkeypatch):
    from pct.fascicoli import TipoFascicolo
    from web.blueprints import api_v1_react

    avvii: list[str] = []
    monkeypatch.setattr(servizio, "avvia_verifiche_in_background", lambda _app, fascicolo_id, **_kwargs: avvii.append(fascicolo_id) or True)
    api_v1_react._LETTURA_CACHE.clear()
    app = _app(tmp_path)
    with app.app_context():
        fascicolo = app.extensions["core_runtime"]["get_fascicoli"]().nuovo("Gialli / Rossi", TipoFascicolo.CIVILE, nome_cliente="Studio Test")
    with app.test_client() as client:
        risposta = client.get(f"/api/v1/ui/fascicoli/{fascicolo.id}/lettura", headers=HEADERS)
    assert risposta.status_code == 200
    assert risposta.get_json()["ok"] is True
    assert avvii == []
    api_v1_react._LETTURA_CACHE.clear()


def test_lettura_riusa_valore_e_fonte_della_nota_di_iscrizione(tmp_path, monkeypatch):
    from lex.context import fascicolo_lettura_context as contesto
    from pct.registro_letture import Oggetto, RegistroLetture
    from pct.registro_letture.fatti_repository import Fatto
    from web.services import archivio_letture_runtime, correlazioni_ricevute_archivio, registro_letture_runtime
    from web.services.valore_causa_archivio import CAMPO_VALORE, valore_iscrizione

    documento = SimpleNamespace(id="NOTA01", nome="Nota di iscrizione a ruolo.pdf")
    fascicolo = SimpleNamespace(id="F1", documenti=[documento], depositi_pct=[], valore_causa=0)
    oggetto = Oggetto(tipo="documento", oggetto_id=documento.id, nome=documento.nome, sha256="a" * 64)
    registro = RegistroLetture(tmp_path / "nota-letture.db")
    tenant = "studio-prova"
    registro.registra_inventario(tenant, fascicolo.id, [oggetto])
    esito = registro.registra_fatti(tenant, fascicolo.id, oggetto, "documenti", [
        Fatto(categoria="importo", campo=CAMPO_VALORE, valore="1500.00",
              etichetta="Valore dichiarato all'iscrizione", verifica="verificata",
              origine="nota_iscrizione_ruolo", prove=[{"impronte_documenti": {documento.id: oggetto.impronta}}]),
    ])
    assert esito["nuovi"] == 1

    for runtime in (archivio_letture_runtime, registro_letture_runtime):
        monkeypatch.setattr(runtime, "registro_corrente", lambda: registro)
        monkeypatch.setattr(runtime, "tenant_corrente", lambda: tenant)
    monkeypatch.setattr(contesto, "get_fascicoli", lambda: SimpleNamespace(get=lambda _: fascicolo))
    monkeypatch.setattr(contesto, "_catalogo_da_archivio", lambda *args: [])
    monkeypatch.setattr(contesto, "_presidi_notifiche", lambda _: [])
    monkeypatch.setattr(correlazioni_ricevute_archivio, "depositi_da_archivio", lambda _: [])

    fonte = valore_iscrizione(fascicolo, registro.fatti(tenant, fascicolo.id), registro.oggetti(tenant, fascicolo.id))
    assert fonte["importo"] == 1500
    assert fonte["documento"]["href"].endswith(f"/documenti/{documento.id}/visualizza")
    lettura = contesto.raccogli_dati_lettura(fascicolo.id, solo_cronologia=True)
    assert lettura.fascicolo["valore_causa"] == 1500
    assert lettura.fascicolo["fonte_valore_causa"] == fonte
    assert "_valore_iscrizione" not in lettura.archivio


def test_pec_ricevuta_in_utc_usa_ora_e_giorno_italiani():
    from pct.fascicolo_lettura.pec import leggi_messaggio

    voce = leggi_messaggio({"received_at": "2026-10-08T23:19:00Z"})
    assert voce["data"] == "09/10/2026"
    assert voce["data_ora"] == "09/10/2026 ore 01:19"
    assert voce["ordine"] == "2026-10-09"
