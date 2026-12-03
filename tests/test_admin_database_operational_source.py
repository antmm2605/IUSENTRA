"""Guardrail: a mirror or backup must never attest active SQL availability."""
from __future__ import annotations

import pytest

from tests.test_database import client_admin as client_admin

from web.services.react_admin_database_bridge import DIRECT_JSON_MODULES, _date_label, build_react_admin_database_payload


class DatabaseSnapshot:
    MODULI_SQLITE_TABELLE = {"clienti": ("clienti", "id")}

    def __init__(self, *, operational: bool, table_error: bool = False):
        self.operational = operational
        self.table_error = table_error

    def statistiche(self):
        return {"moduli": [{"nome": "clienti", "record_totali": 265, "stato": "OK"}]}

    def analisi_uso(self):
        return {}

    def statistiche_sqlite(self, path):
        if path == "active.db" and not self.operational:
            return None
        return {"esiste": True, "tabelle": {"clienti": 267}, "errori_tabelle": {"clienti": "lettura fallita"} if self.table_error else {}}


@pytest.mark.parametrize("operational,table_error,verified", [(True, False, True), (False, False, False), (True, True, False)])
def test_active_sql_proof_cannot_come_from_mirror_snapshot_or_failed_count(operational, table_error, verified):
    database = DatabaseSnapshot(operational=operational, table_error=table_error)
    payload = build_react_admin_database_payload(
        lambda: database, lambda _: "backup.db", backup_dir="backups", studio_db_path="active.db",
        storage_runtime={"effective_mode": "SQLITE"},
    )
    module = payload["modules"][0]
    assert module["records"] == 265
    assert module["status"]["code"] == "OK"
    assert module["operational"]["verified"] is verified
    assert module["operational"]["records"] == (267 if verified else None)
    assert payload["sqlite"]["role"] == ("operativo" if operational else "snapshot")


@pytest.mark.parametrize("name", sorted(DIRECT_JSON_MODULES))
def test_sql_studio_does_not_hide_file_backed_operational_modules(name):
    database = DatabaseSnapshot(operational=True)
    database.statistiche = lambda: {"moduli": [{"nome": name, "record_totali": 7, "stato": "OK"}]}
    payload = build_react_admin_database_payload(
        lambda: database, lambda _: "backup.db", backup_dir="backups", studio_db_path="active.db",
        storage_runtime={"effective_mode": "SQLITE"},
    )
    module = payload["modules"][0]
    assert module["mirror"] is False
    assert module["kind"]["label"] == "File operativo"
    assert module["records"] == 7
    assert module["operational"]["verified"] is False
    assert "da adeguare" in module["operational"]["message"]


def test_visible_timestamp_uses_rome_and_never_exposes_invalid_raw_input():
    assert _date_label("2026-10-08T17:15:00Z") == "08/10/2026 19:15"
    assert _date_label("2026-01-08T17:15:00Z") == "08/01/2026 18:15"
    assert _date_label("2026-10-08") == "08/10/2026"
    assert _date_label("unparseable-timestamp") == "n.d."


def test_lex_consulta_stato_moduli_e_integrita_nativi(tmp_path):
    from tests.test_lex_assistente_context_real_requests import _login, _seed_studio_con_moscato

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    with app.test_client() as client:
        _login(client, studio, admin)

        def lex(domanda):
            response = client.post("/api/assistente/context", json={"question": domanda})
            assert response.status_code == 200
            return response.get_json()

        nativo = client.get("/api/v1/ui/admin/database").get_json()
        stato = lex("Mostra lo stato del database tecnico")["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "Fonte primaria", "value": str(nativo["sourceTruth"]["authoritative"])} in stato[0]["fields"]
        assert {"label": "Moduli monitorati", "value": str(nativo["summary"]["modulesMonitored"])} in stato[0]["fields"]
        azioni = {voce["label"]: voce["prompt"] for voce in stato[-1]["items"] if "prompt" in voce}
        assert "path" not in repr(stato[0]["fields"]).lower()
        moduli = lex(azioni["Mostra i moduli"])["lex_unified_chat"]["renderer_blocks"]
        assert moduli[0]["title"] == nativo["modules"][0]["label"]
        verifica_nativa = client.get("/admin/database/verifica").get_json()
        risposta = lex(azioni["Verifica l’integrità"])["answer"]
        assert verifica_nativa["ok"]
        if verifica_nativa["n_problemi"]:
            assert risposta == f'Problemi rilevati dalla verifica: {verifica_nativa["n_problemi"]}.'
        else:
            assert "non ha rilevato problemi" in risposta

        precheck_nativo = client.post("/admin/database/preverifica-sqlite").get_json()
        precheck_lex = lex(azioni["Esegui pre-verifica SQLite"])
        assert precheck_lex["answer"] == precheck_nativo["messaggio"]
        scheda, *moduli_precheck, fonte = precheck_lex["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "Stato", "value": precheck_nativo["stato"]} in scheda["fields"]
        assert [blocco["title"] for blocco in moduli_precheck] == list(
            precheck_nativo["audit_migrazione"]["precheck"].get("modules") or {}
        )
        uso_nativo = client.get("/api/v1/ui/admin/database").get_json()["usage"]
        uso_lex = lex(azioni["Mostra statistiche d’uso"])
        if uso_nativo["available"]:
            scheda_uso = uso_lex["lex_unified_chat"]["renderer_blocks"][0]
            assert any(campo["label"] == "Eventi rilevati" for campo in scheda_uso["fields"])
        else:
            assert "non sono disponibili" in uso_lex["answer"]

        proposta = lex(azioni["Prepara ottimizzazione"])["lex_unified_chat"]["renderer_blocks"][0]
        conferma = proposta["actions"][0]["prompt"]
        ottimizzazione = lex(conferma)
        assert "completata" in ottimizzazione["answer"].lower()
        assert "non è più valida" in lex(conferma)["answer"]

        from io import BytesIO
        from zipfile import ZipFile

        anteprima_zip = lex(azioni["Esporta ZIP"])["lex_unified_chat"]["renderer_blocks"][0]
        download = client.get(anteprima_zip["actions"][0]["href"])
        assert download.mimetype == "application/zip"
        with ZipFile(BytesIO(download.data)) as zip_file:
            assert "manifest.json" in zip_file.namelist()
        download.close()


def test_lex_ripara_solo_il_piano_database_confermato_e_conserva_la_copia(client_admin):
    import json
    from pathlib import Path

    config = client_admin.application.config
    scadenze = Path(config["SCADENZIARIO_DB"])
    fascicoli = Path(config["FASCICOLI_DB"])
    for percorso in (scadenze, fascicoli):
        percorso.parent.mkdir(parents=True, exist_ok=True)
    fascicoli.write_text("[]", encoding="utf-8")

    def lex(domanda):
        risposta = client_admin.post("/api/assistente/context", json={"question": domanda})
        assert risposta.status_code == 200
        return risposta.get_json()

    def prepara():
        proposta = lex("Prepara la riparazione del database")
        scheda = proposta["lex_unified_chat"]["renderer_blocks"][0]
        return scheda["actions"][0]["prompt"]

    fonti = [{
        "id": f"orfana-{n:02d}", "titolo": f"Termine di prova {n:02d}", "data_scadenza": "2027-01-15",
        "id_fascicolo": f"F-MANCANTE-{n:02d}",
    } for n in range(13)]
    scadenze.write_text(json.dumps(fonti), encoding="utf-8")
    vecchia = prepara()
    assert json.loads(scadenze.read_text(encoding="utf-8")) == fonti
    pagina_2 = lex("Prepara la riparazione del database pagina 2")
    assert len(pagina_2["lex_unified_chat"]["renderer_blocks"][0]["items"]) == 1
    assert "occupano 2 pagine" in lex("Prepara la riparazione del database pagina 3")["answer"]

    fonti[0]["id_fascicolo"] = "DIVERSO"
    scadenze.write_text(json.dumps(fonti), encoding="utf-8")
    assert "dati del database sono cambiati" in lex(vecchia)["answer"]
    assert json.loads(scadenze.read_text(encoding="utf-8")) == fonti
    conferma = prepara()
    esito = lex(conferma)
    assert "Riparazione completata" in esito["answer"]
    campi = esito["lex_unified_chat"]["renderer_blocks"][0]["fields"]
    assert {"label": "Riparazioni applicate", "value": "13"} in campi
    copie = next(campo["value"] for campo in campi if campo["label"] == "Copie di sicurezza")
    assert int(copie) >= 1
    nuovi = json.loads(scadenze.read_text(encoding="utf-8"))
    assert [voce["id"] for voce in nuovi] == [voce["id"] for voce in fonti]
    assert all(not voce["id_fascicolo"] for voce in nuovi)
    assert "DIVERSO" in nuovi[0]["note"]
    assert "non è più valida" in lex(conferma)["answer"]
