"""Fonti SQL native -> decisione persistita -> calcolo/compilazione, senza originali."""
from contextlib import contextmanager
from datetime import date
from types import SimpleNamespace

import pytest
from flask import Flask, g

from pct.decorrenze_notifica import CAMPO
from tests.pec_ricevute_ca_di_prova import STUDIO
from tests.test_notifiche_pec_storiche_registro import A
from tests.test_notifiche_pec_storiche_registro import spedizione as spedizione
from tests.test_notifiche_pec_storiche_incrementali import _azzerati
from tests.test_notifiche_pec_storiche_incrementali import scenario as scenario
from tests.test_notifiche_pec_storiche_sql import core as core
from tests.test_registro_letture_controller41 import registry as registry


@pytest.fixture
def percorso(core, registry, scenario, tmp_path, monkeypatch):
    from web.services import archivio_letture_runtime as archivio
    from web.services import notifiche_pec_storiche_fonti as fonti
    from web.services import registro_letture_runtime as letture

    s = scenario
    old_conn, old_registry = s.conn, s.registro
    s.conn, s.registro = core.conn, registry[0]
    try:
        s.inventario()
        assert s.esamina()["provate"] == 1
        facts = s.registro.fatti(s.tenant, s.fid, campo=CAMPO)
        selected = next(f for f in facts if f.prove[0]["destinatario_pec"] == A)
        s.registro.decidi_fatto(s.tenant, selected.id, verifica="verificata",
                               utente_id="avvocato-sintetico", fascicolo_id=s.fid)
        app = Flask(__name__)
        app.config.update(TESTING=True, MULTI_TENANT=False,
                          EMAIL_CASELLA_DB=str(tmp_path / "casella.json"))
        (tmp_path / "casella.json").write_text("[]", encoding="utf-8")
        app.extensions["core_runtime"] = {"get_config_studio": lambda: SimpleNamespace(
            config=SimpleNamespace(pec=SimpleNamespace(indirizzo=STUDIO)))}

        @contextmanager
        def connection():
            yield core.conn, core.postgres

        monkeypatch.setattr(fonti, "connessione_prove_storiche", connection)
        monkeypatch.setattr(letture, "registro_corrente", lambda **_kw: s.registro)
        monkeypatch.setattr(letture, "tenant_corrente", lambda: g.tenant.id)
        monkeypatch.setattr(archivio, "registro_corrente", lambda **_kw: s.registro)
        monkeypatch.setattr(archivio, "tenant_corrente", lambda: g.tenant.id)

        def forbidden(*_args, **_kwargs):
            raise AssertionError("Un consumatore della decorrenza ha riaperto EML/PDF")

        monkeypatch.setattr(s.runtime.IndiceCasella, "raw", forbidden)
        _azzerati(s)
        with app.test_request_context("/fascicoli/F1", method="GET"):
            g.tenant = SimpleNamespace(id=s.tenant, slug=s.tenant)
            g.data_paths = {"EMAIL_CASELLA_DB": app.config["EMAIL_CASELLA_DB"],
                            "_TENANT_PRESIDIO_ID": s.tenant}
            yield SimpleNamespace(s=s, app=app, selected=selected, core=core, fonti=fonti)
    finally:
        # Il core fixture possiede e chiude il suo backend. Lo scenario possiede
        # solo la connessione SQLite originaria, anche se il setup fallisce.
        s.conn, s.registro = old_conn, old_registry


def test_stessa_prova_qualificata_arriva_a_calcolo_guida_e_lex(percorso):
    from pct.schede_termini import calcola, data_base
    from pct.template_atti_lex_deadlines import completa_scadenze
    from web.services.decorrenze_notifica_runtime import decorrenze_fascicolo
    from web.services.schede_compilazione_runtime import compilazione_per_modello

    p, s = percorso, percorso.s
    events = decorrenze_fascicolo(s.fascicolo)
    selected = [e for e in events if e.qualificata]
    assert len(selected) == 1 and selected[0].fatto_id == p.selected.id
    rule = {"base": "notifica", "giorni": 40, "direzione": "avanti", "feriale": True}
    day = data_base(rule, [], decorrenze=events)
    assert day == date(2026, 4, 20)
    assert calcola(rule, day)["scadenza"] == "2026-06-01"

    # Il modello è selezionato esplicitamente: questa prova controlla il raccordo
    # della stessa fonte SQL, non attribuisce un rito o un rimedio al PDF sintetico.
    guide = compilazione_per_modello("MON_011", {}, s.fascicolo)
    field = next(c for c in guide["campi"] if c["campo"] == "scadenza_opposizione")
    assert field["valore"] == "01/06/2026" and field["data_base"] == "2026-04-20"
    assert field["fonti_decorrenza"][0]["fatto_id"] == p.selected.id
    assert field["fonti_decorrenza"][0]["atto_documento_id"] == "SEN"

    answer, metadata = completa_scadenze("Proposta da verificare.", "MON_011", {}, s.fascicolo)
    assert metadata["stato"] == "calcolato"
    assert metadata["fonti_decorrenza"][0]["revisione_sql"] == selected[0].revisione_sql
    assert metadata["fonti_decorrenza"][0]["fatto_id"] == p.selected.id
    assert "01/06/2026" in answer
    assert not s.aperture and not s.verifiche and not s.relate


def test_cambio_ancora_o_studio_non_riusa_la_decisione_vecchia(percorso):
    from web.services.decorrenze_notifica_runtime import decorrenze_fascicolo
    from web.services.schede_compilazione_runtime import compilazione_per_modello
    s = percorso.s
    changed = SimpleNamespace(id=s.fid, documenti=[
        SimpleNamespace(**{**vars(d), "hash_sha256": "f" * 64}) if d.id == "RAC" else d
        for d in s.fascicolo.documenti])
    stale = decorrenze_fascicolo(changed)
    assert stale and not any(e.qualificata for e in stale)
    guide = compilazione_per_modello("MON_011", {}, changed)
    field = next(c for c in guide["campi"] if c["campo"] == "scadenza_opposizione")
    assert "valore" not in field and "fonti_non_correnti" in field["motivi_decorrenza"]
    g.tenant = SimpleNamespace(id="altro-studio", slug="altro-studio")
    g.data_paths["_TENANT_PRESIDIO_ID"] = "altro-studio"
    assert decorrenze_fascicolo(s.fascicolo) == []
    assert not s.aperture and not s.verifiche and not s.relate


def test_guasto_sql_e_flag_cliente_non_creano_una_data(percorso, monkeypatch):
    from pct.template_atti_lex_deadlines import completa_scadenze
    from web.services.schede_compilazione_runtime import compilazione_per_modello
    p, s = percorso, percorso.s
    forged = {"decorrenza_notifica": {
        "fatto_id": "inesistente", "qualificata": True, "data": "2027-01-01", "revisione_sql": "f" * 64}}
    guide = compilazione_per_modello("MON_011", forged, s.fascicolo)
    field = next(c for c in guide["campi"] if c["campo"] == "scadenza_opposizione")
    assert "valore" not in field and field["verifica_avvocato"]

    class Broken:
        def execute(self, *_args):
            raise RuntimeError("connessione prove SQL non disponibile")

    @contextmanager
    def unavailable():
        yield Broken(), p.core.postgres

    monkeypatch.setattr(p.fonti, "connessione_prove_storiche", unavailable)
    with pytest.raises(RuntimeError, match="prove SQL"):
        compilazione_per_modello("MON_011", {}, s.fascicolo)
    answer, metadata = completa_scadenze("Bozza.", "MON_011", {}, s.fascicolo)
    assert metadata["stato"] == "non_disponibile"
    assert "Non è stato possibile verificare" in answer
    assert not s.aperture and not s.verifiche and not s.relate
