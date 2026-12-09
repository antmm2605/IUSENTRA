"""Una decisione conserva la lettura e riprende soltanto le consegne fallite."""
from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

from flask import Flask
import pytest

from tests.test_sentenza_consegne41 import CASE, TENANT, context, forbid, source, stores  # noqa: F401


def seed(stores, *, outcome=None, version="versione-storica"):
    from web.services.sentenza_proposte_runtime import LETTORE
    item, fascicolo = source()
    registry = stores.registry
    registry.registra_inventario(TENANT, CASE, [item])
    receipt = registry.segna_letto(
        TENANT, CASE, item, LETTORE, versione=version,
        esito=outcome or {"pertinente": True, "proposta": True,
                         "decisione": {"esito": "respingi", "da": "avvocato",
                                       "il": "2026-12-09T10:00:00+01:00"}})
    return item, fascicolo, receipt


def setup_projection(monkeypatch, stores, fascicolo):
    import web.helpers
    from web.services import archivio_letture_runtime as archive
    from web.services import react_dashboard_cache, react_fascicoli_cache
    from web.services import sentenza_proposte_runtime as runtime
    context(monkeypatch, stores, fascicolo)
    monkeypatch.setattr(web.helpers, "get_fascicoli",
                        lambda: SimpleNamespace(get=lambda fid: fascicolo if fid == CASE else None))
    monkeypatch.setattr(react_dashboard_cache, "clear_dashboard_payload_cache", lambda: None)
    monkeypatch.setattr(react_fascicoli_cache, "clear_react_fascicoli_list_cache", lambda: None)
    monkeypatch.setattr(archive, "_aggiorna_sintesi", lambda *_a, **_kw: None)
    monkeypatch.setattr(runtime, "esamina_oggetto", forbid)
    return runtime


def test_decisione_positiva_riprende_consegna_senza_rilettura(stores, monkeypatch):
    from web.services import archivio_letture_runtime as archive
    from web.services.sentenza_proposte_delivery import ACK, decisioni_pendenti
    item, fascicolo, before = seed(stores)
    runtime = setup_projection(monkeypatch, stores, fascicolo)
    calls = []

    def projection(*_a, **_kw):
        calls.append("sintesi")
        if len(calls) == 1:
            raise RuntimeError("SQL sintesi temporaneamente indisponibile")

    monkeypatch.setattr(archive, "_aggiorna_sintesi", projection)
    with Flask(__name__).app_context():
        failed = runtime.aggiorna_proposte_definizione(fascicolo, stores.registry, TENANT)
    after_failure = stores.registry.letture(TENANT, CASE, lettore=runtime.LETTORE)[0]
    assert failed["errori"] == 1 and failed["esaminati"] == 0
    assert after_failure == before
    assert decisioni_pendenti(stores.registry, TENANT, CASE)
    assert stores.registry.impronta_fascicolo(TENANT, CASE, runtime.LETTORE)["stato"] == "errore"
    signed = stores.repo.list_decisions(tenant_id=TENANT)
    assert len(signed) == 1
    with Flask(__name__).app_context():
        recovered = runtime.aggiorna_proposte_definizione(fascicolo, stores.registry, TENANT)
    after = stores.registry.letture(TENANT, CASE, lettore=runtime.LETTORE)[0]
    assert recovered["esaminati"] == recovered["errori"] == 0 and recovered["consegne_riprese"] == 1
    assert after.stato == before.stato == "letto"
    assert (after.letto_il, after.versione_lettore, after.sha256) == (
        before.letto_il, before.versione_lettore, before.sha256)
    assert {k: v for k, v in after.esito.items() if k != ACK} == before.esito
    assert not decisioni_pendenti(stores.registry, TENANT, CASE)
    assert stores.repo.list_decisions(tenant_id=TENANT) == signed and stores.repo.verify_decisions()
    with Flask(__name__).app_context():
        third = runtime.aggiorna_proposte_definizione(fascicolo, stores.registry, TENANT)
    assert third["esaminati"] == third["consegne_riprese"] == third["errori"] == 0
    assert calls == ["sintesi", "sintesi"]


def test_cas_decisione_non_riscrive_ricevuta_e_persiste_intento(stores):
    from web.services.sentenza_proposte_delivery import aggiorna_decisione, decisione_in_corso
    item, fascicolo, before = seed(stores, outcome={"pertinente": True, "proposta": True})
    desired = {**before.esito, "decisione": {"esito": "respingi", "da": "avvocato",
                                            "il": "2026-12-09T11:00:00+01:00"}}
    registry = stores.registry
    with decisione_in_corso(registry, TENANT, CASE, before):
        aggiorna_decisione(registry, TENANT, CASE, before, desired)
    after = registry.letture(TENANT, CASE, lettore=before.lettore)[0]
    assert after.esito == desired and after.letto_il == before.letto_il
    assert after.stato == "letto" and after.versione_lettore == before.versione_lettore
    assert registry.esito_evento(TENANT, CASE)["stato"] == "pending"
    with pytest.raises(ValueError, match="nel frattempo"):
        aggiorna_decisione(registry, TENANT, CASE, before, {**desired, "decisione": {"esito": "altro"}})
    assert registry.letture(TENANT, CASE, lettore=before.lettore)[0] == after


@pytest.mark.parametrize("different", ["tenant", "case", "revision"])
def test_decisione_obsoleta_o_altro_ambito_non_pubblica(stores, different):
    from pct.registro_letture.controller_modello import FonteSuperata
    from web.services.sentenza_proposte_delivery import aggiorna_decisione
    item, _fascicolo, before = seed(stores, outcome={"pertinente": True, "proposta": True})
    tenant, fid = TENANT, CASE
    if different == "tenant":
        tenant = "altro-studio"
    elif different == "case":
        fid = "altro-fascicolo"
    else:
        stores.registry.registra_inventario(TENANT, CASE, [replace(item, sha256="b" * 64)])
    with pytest.raises(FonteSuperata):
        aggiorna_decisione(stores.registry, tenant, fid, before, {"decisione": {"esito": "respingi"}})
    assert stores.registry.letture(TENANT, CASE, lettore=before.lettore)[0] == before


def test_fence_evento_perso_blocca_la_consegna_prima_del_callback(stores):
    from pct.registro_letture.controller_modello import PrenotazionePersa
    from web.services.sentenza_proposte_delivery import consegna_decisioni
    _item, _fascicolo, before = seed(stores)
    registry = stores.registry
    registry.accoda_evento(TENANT, CASE, presidi=True)
    event = registry.reclama_evento(TENANT, CASE, "worker-scaduto")
    with registry.connection() as conn:
        conn.execute("UPDATE letture_eventi SET lease_until=? WHERE tenant_id=? AND fascicolo_id=?",
                     ("2000-01-01T00:00:00Z", TENANT, CASE))
    assert registry.reclama_evento(TENANT, CASE, "worker-corrente")
    with registry.evento_in_corso(TENANT, CASE, "worker-scaduto", event["generation"]):
        with pytest.raises(PrenotazionePersa):
            consegna_decisioni(registry, TENANT, CASE, forbid)
    assert registry.letture(TENANT, CASE, lettore=before.lettore)[0] == before


def test_versione_non_rilegge_e_una_sola_modifica_esamina_solo_quel_documento(stores, monkeypatch):
    from web.services import archivio_letture_runtime as archive
    from web.services import sentenza_proposte_runtime as runtime
    item, fascicolo, before = seed(stores, outcome={"pertinente": False, "proposta": False})
    other = replace(item, oggetto_id="D2", sha256="c" * 64)
    registry = stores.registry
    registry.registra_inventario(TENANT, CASE, [item, other])
    registry.segna_letto(TENANT, CASE, other, runtime.LETTORE, versione="altra-versione",
                        esito={"pertinente": False, "proposta": False})
    unchanged = next(r for r in registry.letture(TENANT, CASE, lettore=runtime.LETTORE) if r.oggetto_id == "D2")
    monkeypatch.setattr(runtime, "VERSIONE_PROPOSTA", "versione-nuova")
    monkeypatch.setattr(archive, "testi_indice_archivio", forbid)
    assert runtime.aggiorna_proposte_definizione(fascicolo, registry, TENANT)["esaminati"] == 0
    changed = replace(item, sha256="d" * 64)
    registry.registra_inventario(TENANT, CASE, [changed, other])
    examined = []
    monkeypatch.setattr(archive, "testi_indice_archivio", lambda *_a, **_kw: {"D1": "testo SQL aggiornato"})
    monkeypatch.setattr(runtime, "_catalogo", lambda *_a: {})
    monkeypatch.setattr(runtime, "_cliente", lambda *_a: {})
    monkeypatch.setattr(runtime, "esamina_oggetto", lambda **kw: examined.append(kw["oggetto"].oggetto_id)
                        or {"pertinente": False, "proposta": False})
    report = runtime.aggiorna_proposte_definizione(fascicolo, registry, TENANT)
    assert report["esaminati"] == 1 and examined == ["D1"]
    rows = registry.letture(TENANT, CASE, lettore=runtime.LETTORE)
    assert next(r for r in rows if r.oggetto_id == "D2") == unchanged
    assert next(r for r in rows if r.oggetto_id == "D1" and r.sha256 == before.sha256) == before


def test_backlog_distingue_checkpoint_da_ricevute_e_negativi(stores):
    from web.services.archivio_letture_runtime import LETTORE_DOCUMENTI
    from web.services.proposte_storico_runtime import fascicoli_da_esaminare
    from web.services.sentenza_proposte_runtime import LETTORE
    registry = stores.registry
    item, _fascicolo = source()
    for fid in ("mancante", "positivo", "negativo", "consegna"):
        registry.registra_inventario(TENANT, fid, [item])
        registry.segna_fascicolo(TENANT, fid, LETTORE_DOCUMENTI, impronta="documenti",
                                 oggetti_totali=1, oggetti_letti=1)
        registry.segna_fascicolo(TENANT, fid, LETTORE, impronta="vecchia",
                                 oggetti_totali=1, oggetti_letti=1, versione="vecchia")
        if fid != "mancante":
            registry.segna_letto(
                TENANT, fid, item, LETTORE, versione="vecchia",
                stato="non_leggibile" if fid == "negativo" else "letto",
                esito={"decisione": {"esito": "respingi", "il": "2026-12-09", "da": "avv"}}
                if fid == "consegna" else {"proposta": False})
    assert set(fascicoli_da_esaminare(registry, TENANT, limite=50)) == {"mancante", "consegna"}
    assert fascicoli_da_esaminare(registry, "altro-studio", limite=50) == []


def test_errore_economico_non_viene_certificato_come_controllo_riuscito(monkeypatch):
    from pct.registro_letture.controller_modello import PresidiNonDisponibili
    from web.services import sentenza_economic_runtime as runtime
    from web.services.proposte_storico_runtime import _controllo_economico
    monkeypatch.setattr(runtime, "ensure_fascicolo_sentenza_economic_analysis",
                        lambda _fid: {"ok": True, "errors": 1})
    with pytest.raises(PresidiNonDisponibili):
        _controllo_economico(CASE)
    monkeypatch.setattr(runtime, "ensure_fascicolo_sentenza_economic_analysis",
                        lambda _fid: {"ok": False, "code": "feature_disabled"})
    _controllo_economico(CASE)
