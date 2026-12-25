"""Colonna «Cliente» dei fascicoli senza anagrafica collegata (25/12/2026).

Il nome si ricava dal titolo solo quando il titolo ha la forma delle parti («Rossi c. Bianchi»):
un titolo con ufficio, ruolo o descrizione non è il nome del cliente.
"""
from types import SimpleNamespace

import pytest

from web.services.react_fascicoli_bridge import _fascicolo_client_label


def _fascicolo(titolo: str, nome_cliente: str = "", pratica: str = "") -> SimpleNamespace:
    snapshot = {"pratica": pratica} if pratica else None
    return SimpleNamespace(titolo=titolo, nome_cliente=nome_cliente, source_snapshot=snapshot)


@pytest.mark.parametrize("titolo", [
    "Tribunale di Palmi · RG 1234/2024",
    "RG 909/2026",
    "Recupero crediti - incarico del 03/03/2024",
    "DECRETO INGIUNTIVO 20240001",
])
def test_titolo_senza_parti_non_diventa_il_cliente(titolo):
    assert _fascicolo_client_label(_fascicolo(titolo)) == "Cliente da collegare"


@pytest.mark.parametrize("titolo", ["Rossi Mario c. Bianchi Srl", "Rossi Mario contro Bianchi Srl", "Rossi Mario C Bianchi Srl"])
def test_titolo_con_le_parti_indica_il_cliente_da_collegare(titolo):
    assert _fascicolo_client_label(_fascicolo(titolo)) == "Rossi Mario (da collegare in anagrafica)"


def test_pratica_del_gestionale_precedente_prevale_sul_titolo():
    fascicolo = _fascicolo("RG 306/2024", pratica="Spagnolo Sara c. MIM")
    assert _fascicolo_client_label(fascicolo) == "Spagnolo Sara (da collegare in anagrafica)"


def test_cliente_collegato_resta_quello_dell_anagrafica():
    assert _fascicolo_client_label(_fascicolo("Rossi c. Bianchi", nome_cliente="Verdi Anna")) == "Verdi Anna"


def test_righe_dell_elenco_salvate_con_la_regola_precedente_si_ricalcolano(tmp_path):
    """Le righe già proiettate (prima del 25/12/2026 il titolo diventava il cliente) si ricalcolano al rilascio.

    La preparazione governata (`scripts.fascicoli_list_query_index`, lanciata da deploy/hetzner/deploy.sh)
    riproietta tutte le righe solo se la versione delle regole salvata è inferiore a quella del codice.
    """
    import hashlib
    import json

    from pct.fascicoli import TipoFascicolo
    from tests.fascicoli_list_test_support import prepare_list_catalog
    from tests.test_react_shell import _app
    from web.services.storage_runtime import get_request_studio_db
    from web.services.studio_readonly import worker_studio_writer
    from web.services.tenant_paths import tenant_data_path

    app = _app(tmp_path, sql_fascicoli_list=True)
    with app.app_context():
        fascicolo = app.extensions["core_runtime"]["get_fascicoli"]().nuovo(
            titolo="Tribunale di Palmi · RG 1234/2024", tipo=TipoFascicolo.CIVILE, tribunale="Tribunale di Palmi",
        )
    prepare_list_catalog(app)

    # Stato lasciato dalla 2.502.25: riga con il titolo come cliente, regole della riga alla versione 3.
    vecchio = "Tribunale di Palmi · RG 1234/2024 (da collegare in anagrafica)"
    with app.test_request_context("/__riga-precedente"):
        anchor = tenant_data_path("FASCICOLI_DB", app.config["FASCICOLI_DB"], require_tenant=True)
        get_request_studio_db(anchor)
        with worker_studio_writer(anchor) as database:
            conn = database.conn
            payload_json, = conn.execute(
                "SELECT payload_json FROM fascicoli_list_rows WHERE record_key=?", (fascicolo.id,)).fetchone()
            payload = json.loads(payload_json)
            assert payload["client"] == "Cliente da collegare"
            payload["client"] = vecchio
            # L'impronta della riga è quella del contenuto calcolato allora (web/services/fascicoli_list_writer.py).
            impronta = hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
            conn.execute("UPDATE fascicoli_list_rows SET payload_json=?, client_text=?, source_revision=? WHERE record_key=?",
                         (json.dumps(payload), vecchio.casefold(), impronta, fascicolo.id))
            conn.execute("UPDATE fascicoli_list_rules SET rules_version=3")
            (getattr(database, "raw_conn", None) or conn).commit()

    prepare_list_catalog(app)
    with app.test_client() as client:
        righe = client.get("/api/v1/ui/fascicoli", headers={"X-API-Key": "react-test-key"}).get_json()["items"]

    assert next(riga for riga in righe if riga["id"] == fascicolo.id)["client"] == "Cliente da collegare"


def test_il_controllo_del_rilascio_dice_quando_ricalcolare_tutte_le_righe(tmp_path):
    """Sola lettura: con le regole della riga indietro il rilascio deve ricalcolare a produttori fermi."""
    from pct.fascicoli import TipoFascicolo
    from tests.fascicoli_list_test_support import prepare_list_catalog
    from tests.test_react_shell import _app
    from web.services.fascicoli_list_preparation import riproiezione_necessaria
    from web.services.storage_runtime import get_request_studio_db
    from web.services.studio_readonly import request_studio_reader, worker_studio_writer
    from web.services.tenant_paths import tenant_data_path

    app = _app(tmp_path, sql_fascicoli_list=True)
    with app.app_context():
        app.extensions["core_runtime"]["get_fascicoli"]().nuovo(titolo="RG 1/2026", tipo=TipoFascicolo.CIVILE)
    prepare_list_catalog(app)

    def controllo():
        with app.test_request_context("/__controllo-rilascio"):
            anchor = tenant_data_path("FASCICOLI_DB", app.config["FASCICOLI_DB"], require_tenant=True)
            get_request_studio_db(anchor)
            with request_studio_reader(anchor) as database:
                return riproiezione_necessaria(database)

    assert controllo() is False
    with app.test_request_context("/__regole-precedenti"):
        anchor = tenant_data_path("FASCICOLI_DB", app.config["FASCICOLI_DB"], require_tenant=True)
        get_request_studio_db(anchor)
        with worker_studio_writer(anchor) as database:
            database.conn.execute("UPDATE fascicoli_list_rules SET rules_version=3")
            (getattr(database, "raw_conn", None) or database.conn).commit()
    assert controllo() is True


@pytest.mark.parametrize("pronto,attivo,atteso", [(0, "", 0), (2, "", 0), (2, "attivo", 1), (5, "", 5)])
def test_il_rilascio_ricalcola_l_elenco_a_produttori_fermi(tmp_path, pronto, attivo, atteso):
    """Lo scheduler della versione in uso non deve consumare gli aggiornamenti delle regole nuove."""
    import os
    import subprocess
    from pathlib import Path

    script = (Path(__file__).parents[1] / "deploy/hetzner/deploy.sh").read_text(encoding="utf-8")
    funzione = script[script.index("prepare_client_case_index_before_start() {"):
                      script.index("\nprepare_template_catalog_before_start()")]
    esecutore = script[script.index("preparation_python() {"):script.index("\nprepare_release_registry()")]
    finto = r'''
docker() {
  printf '%s\n' "$*" >> "$TRACE"
  case "$1" in
    ps) [ -z "$RUNNING" ] || printf 'attivo\n' ;;
    compose)
      case " $* " in
        *"print(os.geteuid())"*) printf '0\n' ;;
        *" scripts.fascicoli_list_query_index --tenant all --check "*) return "$READY" ;;
      esac ;;
  esac
  return 0
}
ENV_FILE=/controlled/environment
COMPOSE_FILE=deploy/hetzner/docker-compose.hetzner.yml
PROFILE_ARGS=()
PREPARATION_REGISTRY=/data/.tenants-preflight-controlled.json
'''
    traccia = tmp_path / "traccia.txt"
    bash = "C:/Program Files/Git/bin/bash.exe" if os.name == "nt" else "bash"
    esito = subprocess.run([bash, "-euo", "pipefail", "-c", finto + esecutore + funzione + "\nprepare_client_case_index_before_start"],
                           capture_output=True, text=True,
                           env={**os.environ, "TRACE": traccia.as_posix(), "READY": str(pronto), "RUNNING": attivo})
    assert esito.returncode == atteso, esito.stderr
    righe = traccia.read_text(encoding="utf-8").splitlines()
    controllo = next(i for i, riga in enumerate(righe) if "scripts.fascicoli_list_query_index --tenant all --check" in riga)
    applica = [i for i, riga in enumerate(righe) if "scripts.fascicoli_list_query_index --tenant all --apply" in riga]
    fermata = [i for i, riga in enumerate(righe) if "stop app scheduler-worker ocr-worker" in riga]
    if pronto == 0:
        assert not fermata and applica and applica[0] > controllo
    elif pronto == 2 and not attivo:
        assert fermata and controllo < fermata[0] < applica[0]
    else:
        assert not applica
