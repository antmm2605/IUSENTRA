"""Il termine lungo (art. 327 c.p.c.) nel job dello scheduler legge l'archivio nel contesto dello studio.

20/12/2026: senza richiesta il registro delle letture rifiutava l'accesso («letture cross-studio») per ogni
fascicolo, così la data di deposito della sentenza non arrivava al calcolo del termine lungo.
"""
from __future__ import annotations

from flask import Flask, g, has_request_context


def test_nel_job_senza_richiesta_si_apre_il_contesto_dello_studio(tmp_path, monkeypatch):
    from web.services import notifications_runtime as nr

    app = Flask(__name__)
    app.config.update(MULTI_TENANT=False, TENANTS_REGISTRY=str(tmp_path / "tenants.json"))
    # Come i target dello scheduler: slug in _TENANT_PRESIDIO_ID, id interno nelle notifiche.
    paths = {"AGENDA_DB": str(tmp_path / "agenda.json"), "_TENANT_PRESIDIO_ID": "studio-prova",
             "_TENANT_NOTIFICATION_ID": "5adafa47-id-interno"}
    visto: dict[str, object] = {}
    with app.app_context():
        assert not has_request_context()
        with nr._contesto_dello_studio(paths, "etichetta"):
            visto.update(richiesta=has_request_context(), percorsi=dict(g.data_paths),
                         studio=g.tenant_context_slug, mancante=g.tenant_context_missing)
    assert visto == {"richiesta": True, "percorsi": paths, "studio": "studio-prova", "mancante": False}


def test_in_una_richiesta_il_contesto_resta_quello_della_richiesta(tmp_path):
    from web.services import notifications_runtime as nr

    app = Flask(__name__)
    with app.test_request_context("/api/notifications"):
        g.data_paths = {"proprio": "della richiesta"}
        with nr._contesto_dello_studio({"altro": "studio"}, "altro"):
            assert g.data_paths == {"proprio": "della richiesta"}


def test_il_registro_delle_letture_risolve_lo_studio_nel_job(tmp_path, monkeypatch):
    """Con il contesto aperto il registro non rifiuta più l'accesso nel job multi-studio."""
    from types import SimpleNamespace

    from web.services import notifications_runtime as nr

    monkeypatch.setattr("pct.tenant.GestioneTenant.get", lambda self, slug: SimpleNamespace(slug=slug))
    from web.services.registro_letture_context import _paths

    app = Flask(__name__)
    app.config.update(MULTI_TENANT=True, TENANTS_REGISTRY=str(tmp_path / "tenants.json"))
    paths = {"AGENDA_DB": str(tmp_path / "agenda.json"), "_TENANT_LETTURE_ID": "studio-prova",
             "_TENANT_DATABASE_CONFIG": {"mode": "SQLITE"}}
    with app.app_context():
        with nr._contesto_dello_studio(paths, "studio-prova"):
            assert _paths(None) == paths
