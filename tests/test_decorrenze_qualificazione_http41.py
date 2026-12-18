"""Percorso nativo lista Letture -> POST decisione -> calcolo/atto/Lex.

SQL e autenticazione reali su dati sintetici; il registro è parametrizzato
SQLite/PostgreSQL. La prova del trasporto non basta da sola a qualificare la data.
"""
from contextlib import contextmanager
from dataclasses import replace
from datetime import date
import builtins
import hashlib
import io
import os
from pathlib import Path

import pytest
from flask import g

from pct.decorrenze_notifica import CAMPO
from tests.test_archivio_letture_runtime import _app
from tests.test_global_search_api import _login_ricerca
from tests.test_notifiche_pec_storiche_registro import spedizione as spedizione
from tests.test_registro_letture_controller41 import registry as registry
from tools.testing.reading_qualification_fixture import (
    crea_utente_qualificazione, seed_qualification_case,
)


@pytest.fixture
def percorso_http(registry, spedizione, tmp_path, monkeypatch):
    from web.services import archivio_letture_runtime as archivio
    from web.services import registro_letture_runtime as letture
    from web.services.notifiche_pec_storiche_runtime import IndiceCasella

    app = _app(tmp_path)
    r = registry[0]
    monkeypatch.setattr(letture, "registro_corrente", lambda **_kwargs: r)
    monkeypatch.setattr(archivio, "registro_corrente", lambda **_kwargs: r)
    actor = crea_utente_qualificazione(app, username="avvocato-qualificazione")
    p = seed_qualification_case(app, tmp_path, label="http", actor=actor,
                                registry=r, shipment=spedizione)
    p.client = app.test_client()
    _login_ricerca(p.client, actor)
    p.original_hashes = {str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in p.files}
    p.original_attempts = []

    def forbidden(*_args, **_kwargs):
        p.original_attempts.append("apertura del lettore")
        raise AssertionError("Una proiezione o decisione ha avviato una nuova lettura")

    def guard(original):
        def wrapped(path, *args, **kwargs):
            if isinstance(path, (str, bytes, os.PathLike)) and str(Path(os.fsdecode(path)).resolve()) in p.original_hashes:
                p.original_attempts.append(str(path))
                raise AssertionError("Originale aperto durante consultazione/decisione")
            return original(path, *args, **kwargs)
        return wrapped

    with monkeypatch.context() as no_io:
        no_io.setattr(archivio, "_bytes_documento", forbidden)
        no_io.setattr(IndiceCasella, "raw", forbidden)
        no_io.setattr(builtins, "open", guard(builtins.open))
        no_io.setattr(io, "open", guard(io.open))
        yield p
    assert p.original_attempts == []
    assert p.original_hashes == {str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in p.files}


def lista(p, client=None):
    response = (client or p.client).get(f"/api/v1/ui/fascicoli/{p.fid}/letture?visto=0")
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["ok"], payload
    assert "archivio delle letture" not in {e["passo"] for e in payload["letture"]["degradato"]}, payload
    return payload["letture"]["archivio"]["decorrenze_notifica"]


def selezionata(p):
    return next(item for item in lista(p)["items"] if item["id"] == p.selected.id)


def comando(item, *, esito="confermata", valore=""):
    return {"esito": esito, "valore": valore, "qualificazione": {"revisione": item["revisione"]}}


def decidi(p, item, *, client=None, fid=None, payload=None):
    return (client or p.client).post(
        f"/api/v1/ui/fascicoli/{fid or p.fid}/letture/fatti/{item['id']}",
        json=payload if payload is not None else comando(item))


def fatti_salvati(p):
    with p.registry.connection() as conn:
        return [tuple(row[k] for k in ("id", "valore", "verifica", "prove_json", "risolta_da"))
                for row in conn.execute(
                    "SELECT id,valore,verifica,prove_json,risolta_da FROM letture_fatti "
                    "WHERE tenant_id=? AND fascicolo_id=? ORDER BY id", (p.tenant, p.fid)).fetchall()]


def anteprima(p):
    response = p.client.get("/api/v1/ui/redazione-atti/anteprima/MON_011",
                            query_string={"id_fascicolo": p.fid})
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["ok"], payload
    return next(c for c in payload["compilazione"]["campi"] if c["campo"] == "scadenza_opposizione")


@contextmanager
def contesto(p):
    with p.app.test_request_context("/", method="GET"):
        g.utente_corrente = p.actor
        yield


def test_lista_ui_post_qualificazione_alimenta_scheda_compilazione_e_lex(percorso_http):
    from pct.schede_termini import calcola, data_base
    from pct.template_atti_lex_deadlines import completa_scadenze
    from web.helpers import get_fascicoli
    from web.services.decorrenze_notifica_runtime import decorrenze_fascicolo

    p = percorso_http
    data = lista(p)
    assert data["puo_decidere"] and len(data["items"]) == 2
    item = selezionata(p)
    assert item["stato"] == "da_qualificare" and item["atto_id"] == "SEN"
    assert item["destinatario_pec"] == p.recipient and item["data"] == "2026-04-20"
    assert item["atto_url"] and item["fonte_url"] and item["istante_it"]
    field = anteprima(p)
    assert "valore" not in field and "qualificazione_professionale_mancante" in field["motivi_decorrenza"]
    with contesto(p):
        case = get_fascicoli().get(p.fid)
        answer, metadata = completa_scadenze("Bozza sintetica.", "MON_011", {}, case)
    assert metadata["stato"] == "dati_insufficienti"
    assert "qualificazione_professionale_mancante" in metadata["motivi_decorrenza"]
    assert "Letture e verifiche" in answer and "decorrenza" in answer

    readings = [r.to_dict() for r in p.registry.letture(p.tenant, p.fid)]
    response = decidi(p, item)
    assert response.status_code == 200 and response.get_json()["ok"], response.get_json()
    selected = selezionata(p)
    assert selected["stato"] == "qualificata" and selected["revisione"] != item["revisione"]
    assert sum(i["stato"] == "qualificata" for i in lista(p)["items"]) == 1
    assert [r.to_dict() for r in p.registry.letture(p.tenant, p.fid)] == readings

    # Il modello viene selezionato dall'operatore: questo test non attribuisce
    # un rito o un rimedio al contenuto del documento sintetico.
    field = anteprima(p)
    assert field["valore"] == "01/06/2026" and field["data_base"] == "2026-04-20"
    assert field["fonti_decorrenza"][0]["fatto_id"] == p.selected.id
    with contesto(p):
        case = get_fascicoli().get(p.fid)
        events = decorrenze_fascicolo(case)
        rule = {"base": "notifica", "giorni": 40, "direzione": "avanti", "feriale": True}
        start = data_base(rule, [], decorrenze=events)
        assert start == date(2026, 4, 20) and calcola(rule, start)["scadenza"] == "2026-06-01"
        answer, metadata = completa_scadenze("Bozza sintetica.", "MON_011", {}, case)
    assert metadata["stato"] == "calcolato" and "01/06/2026" in answer
    assert metadata["fonti_decorrenza"][0]["fatto_id"] == p.selected.id
    assert metadata["fonti_decorrenza"][0]["revisione_sql"] == field["fonti_decorrenza"][0]["revisione_sql"]
    assert p.registry.esito_evento(p.tenant, p.fid)["stato"] == "pending"


def test_replay_idempotente_e_vecchia_revisione_non_sovrascrive_decisione(percorso_http):
    p = percorso_http
    item = selezionata(p)
    assert decidi(p, item).get_json()["ok"]
    before = fatti_salvati(p)
    assert decidi(p, item).get_json()["ok"]
    assert fatti_salvati(p) == before
    stale = decidi(p, item, payload=comando(item, esito="ignorata"))
    assert not stale.get_json()["ok"] and "cambiate" in stale.get_json()["errore"]
    assert fatti_salvati(p) == before
    current = selezionata(p)
    assert decidi(p, current, payload=comando(current, esito="corretta", valore="21/04/2026")).get_json()["ok"]
    corrected = selezionata(p)
    assert corrected["stato"] == "qualificata" and corrected["data"] == "2026-04-21"
    # La data osservata della prova resta il giorno originario.
    facts = p.registry.fatti(p.tenant, p.fid, campo=CAMPO, verifiche=None)
    selected = next(f for f in facts if f.id == p.selected.id)
    proof = next(x for x in selected.prove if x.get("codice") == "notifica_pec_prova_completa")
    assert proof["giorno_efficace"] == "2026-04-20"


def test_http_non_accetta_fiducia_client_o_decisione_senza_revisione(percorso_http):
    p = percorso_http
    item, before = selezionata(p), fatti_salvati(p)
    forged = [
        {"esito": "confermata"},
        {**comando(item), "qualificazione": {"revisione": "0" * 64}},
        {**comando(item), "qualificazione": {"revisione": item["revisione"], "qualificata": True,
                                            "prova_completa": True, "data": "2027-01-01"}},
    ]
    for payload in forged:
        response = decidi(p, item, payload=payload)
        assert not response.get_json()["ok"], response.get_json()
        assert fatti_salvati(p) == before
    response = decidi(p, item, fid="fascicolo-estraneo")
    assert not response.get_json()["ok"] and fatti_salvati(p) == before


def test_profilo_in_sola_lettura_non_qualifica_e_cliente_negato_non_espone_righe(percorso_http):
    p = percorso_http
    item, before = selezionata(p), fatti_salvati(p)
    reader = crea_utente_qualificazione(
        p.app, username="solo-consultazione", permessi={"fascicoli.leggi", "clienti.leggi"})
    reader_client = p.app.test_client()
    _login_ricerca(reader_client, reader)
    assert lista(p, reader_client)["puo_decidere"] is False
    assert decidi(p, item, client=reader_client).status_code == 403
    denied = crea_utente_qualificazione(
        p.app, username="altra-cartella", permessi={"fascicoli.leggi", "fascicoli.scrivi"})
    denied_client = p.app.test_client()
    _login_ricerca(denied_client, denied)
    assert lista(p, denied_client)["items"] == []
    assert decidi(p, item, client=denied_client).status_code == 403
    assert fatti_salvati(p) == before


def test_fonte_cambiata_dopo_lista_impedisce_decisione_e_calcolo(percorso_http):
    from web.helpers import get_fascicoli
    p = percorso_http
    item, before = selezionata(p), fatti_salvati(p)
    with p.app.app_context():
        cases = get_fascicoli()
        case = cases.get(p.fid)
        cases.aggiorna(p.fid, documenti=[
            replace(d, hash_sha256="f" * 64) if d.id == "RAC" else d for d in case.documenti])
    p.registry.registra_inventario(p.tenant, p.fid, [
        replace(o, sha256="f" * 64) if o.oggetto_id == "RAC" else o for o in p.inventory])
    assert lista(p)["items"] == []
    response = decidi(p, item)
    assert not response.get_json()["ok"] and "corrente" in response.get_json()["errore"]
    assert fatti_salvati(p) == before
    field = anteprima(p)
    assert "valore" not in field and "fonti_non_correnti" in field["motivi_decorrenza"]


def test_mancata_consegna_evento_annulla_decisione_senza_rileggere(percorso_http, monkeypatch):
    p = percorso_http
    item, before = selezionata(p), fatti_salvati(p)
    with monkeypatch.context() as failed:
        def unavailable(*_args, **_kwargs):
            raise RuntimeError("coda sintetica non disponibile")
        failed.setattr(p.registry, "accoda_evento", unavailable)
        response = decidi(p, item)
        assert not response.get_json()["ok"]
    assert fatti_salvati(p) == before
    assert selezionata(p)["stato"] == "da_qualificare"
    assert decidi(p, item).get_json()["ok"]
