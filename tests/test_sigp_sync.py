from __future__ import annotations

import sqlite3
from pathlib import Path

from integrations.sigp.sync_mapper import normalize_sigp_sync_payload
from integrations.sigp.sync_policy import get_sigp_sync_policy
from integrations.sigp.sync_repository import SigpSyncRepository
from integrations.sigp.sync_service import import_authorized_sigp_payload
from integrations.sigp_sync.local_connector_client import _case_to_pst_payload


def _payload_reale_gdp_palmi(documenti: int = 16) -> dict:
    return {
        "fascicolo": {
            "ufficio_codice": "0800570152",
            "ufficio": "Ufficio del Giudice di Pace di Palmi",
            "registro": "GDP",
            "numero_rg": "466",
            "anno_rg": "2023",
            "atto_introduttivo": "Citazione",
            "rito": "RITO ORDINARIO",
            "ruolo": "GENERALE DEGLI AFFARI CIVILI CONTENZIOSI",
            "materia": "Responsabilita extracontrattuale",
            "oggetto": "Azioni di competenza del Giudice di Pace in materia di risarcimento danno",
            "giudice": "CARUSO GIUSEPPE",
            "sezione": "SEZIONE UNICA PALMI",
            "data_iscrizione": "23/02/2023",
            "data_prima_comparizione": "01/03/2023",
            "data_ultima_udienza": "19/04/2023 12:00",
            "stato": "PROCEDIMENTO DEFINITO",
        },
        "parti": [
            {
                "ruolo": "Attore principale",
                "denominazione": "ROBERTINO ALESSI",
                "difensore": "MONTAGNESE ROBERTO",
            },
            {
                "ruolo": "Convenuto principale",
                "denominazione": "ZURICH ASS.NI",
                "difensore": "FOTI ALFREDO",
            },
        ],
        "eventi": [
            {"id": f"EVT-{idx}", "tipo": "Evento di cancelleria", "data": f"{idx:02d}/03/2023"}
            for idx in range(1, 6)
        ],
        "udienze": [
            {"id": f"UD-{idx}", "data": f"{idx:02d}/04/2023", "ora": "12:00", "tipo": "Udienza"}
            for idx in range(1, 5)
        ],
        "documenti": [
            {
                "id_documento": f"DOC-{idx:03d}",
                "idDeposito": f"DEP-{idx:03d}",
                "nomeFile": f"atto_reale_{idx:03d}.pdf",
                "tipoAtto": "Citazione" if idx == 1 else "Allegato",
                "classificazione": "Atto principale" if idx == 1 else "Allegato",
                "sezione": "DocumentiFascicolo",
                "dataDeposito": "23/02/2023",
                "depositante": "MONTAGNESE ROBERTO",
                "mimeType": "application/pdf",
                "dimensioneBytes": 1024 + idx,
            }
            for idx in range(1, documenti + 1)
        ],
        "provvedimenti": [
            {
                "id_documento": "PROV-001",
                "nomeFile": "sentenza.pdf",
                "tipoAtto": "Sentenza",
                "dataDeposito": "19/04/2023",
            }
        ],
        "comunicazioni": [
            {
                "msg_id": "COM-001",
                "tipo": "Comunicazione di cancelleria",
                "oggetto": "Avviso deposito provvedimento",
                "data": "19/04/2023",
                "mittente": "Cancelleria GDP Palmi",
            }
        ],
    }


def test_local_connector_payload_riusa_sessione_pst_salvata_nel_raw_fascicolo():
    payload = _case_to_pst_payload(
        {
            "ufficio_codice": "0800570152",
            "numero_rg": "466",
            "anno_rg": "2023",
            "raw_json": {
                "fascicolo": {
                    "cf_avvocato": "MNTRRT64L01L063H",
                    "cert_thumbprint": "5667CF777E982420635AC6D0499D42C04C20C4EE",
                    "pst_session_id": "SESSIONE-PST-REALE",
                }
            },
        }
    )

    assert payload["cf_avvocato"] == "MNTRRT64L01L063H"
    assert payload["cert_thumbprint"] == "5667CF777E982420635AC6D0499D42C04C20C4EE"
    assert payload["pst_session_id"] == "SESSIONE-PST-REALE"


def test_sigp_rotte_storiche_rimosse_restano_solo_i_rimandi():
    """Le vecchie pagine /sigp e /sigp-sync non esistono più: restano solo i rimandi al percorso PST."""
    root = Path(__file__).resolve().parents[1]
    base = (root / "web" / "templates" / "base.html").read_text(encoding="utf-8")
    registry = (root / "web" / "bootstrap" / "blueprint_registry.py").read_text(encoding="utf-8")

    assert "url_for('sigp_sync.index')" not in base
    assert "SIGP - Giudice di Pace" not in base
    assert "Servizi Telematici" in base
    assert "url_for('polisWeb_home')" in base
    assert "integrations.sigp.routes" not in registry
    assert "integrations.sigp_sync.routes" not in registry
    assert "web.blueprints.sigp_redirects" in registry
    assert not (root / "integrations" / "sigp" / "routes.py").exists()
    assert not (root / "integrations" / "sigp_sync" / "routes.py").exists()
    assert not (root / "integrations" / "sigp_sync" / "templates").exists()
    assert not (root / "integrations" / "sigp_sync" / "static").exists()


def test_sigp_sync_policy_vieta_scraping_e_pin_salvato():
    policy = get_sigp_sync_policy()

    assert policy["sicurezza"]["scraping_html"] is False
    assert policy["sicurezza"]["pin_salvato"] is False
    assert policy["sicurezza"]["certificato_sul_pc_studio"] is True
    assert {c["id"] for c in policy["canali"]} == {
        "pst_pubblico",
        "punto_accesso_autorizzato",
        "model_office_sigp",
    }


def test_sigp_sync_mapper_non_taglia_documenti_reali_gdp():
    normalized = normalize_sigp_sync_payload(_payload_reale_gdp_palmi(documenti=31))

    assert normalized["fascicolo"]["numero_rg"] == "466"
    assert normalized["fascicolo"]["anno_rg"] == "2023"
    assert normalized["fascicolo"]["registro"] == "GDP"
    assert len(normalized["documenti"]) == 32
    assert len(normalized["eventi"]) == 5
    assert len(normalized["udienze"]) == 4
    assert normalized["documenti"][0]["tags"] == ["DocumentiFascicolo", "Atto principale", "Citazione"]
    assert normalized["documenti"][-1]["sezione"] == "Provvedimenti"


def test_sigp_sync_repository_persistenza_snapshot_completo(tmp_path):
    db_path = tmp_path / "sigp_sync.db"
    result = import_authorized_sigp_payload(
        _payload_reale_gdp_palmi(documenti=20),
        db_path=db_path,
        fascicolo_locale_id="FASC-466-2023",
    )

    assert result["ok"] is True
    assert result["conteggi"]["documenti"] == 21
    snapshot = SigpSyncRepository(db_path).get_snapshot(result["sigp_fascicolo_id"])
    assert snapshot is not None
    assert snapshot["fascicolo"]["fascicolo_locale_id"] == "FASC-466-2023"
    assert len(snapshot["documenti"]) == 21
    assert len(snapshot["eventi"]) == 5
    assert len(snapshot["udienze"]) == 4

    with sqlite3.connect(db_path) as conn:
        log_count = conn.execute("SELECT COUNT(*) FROM sigp_sync_log").fetchone()[0]
    assert log_count == 1
