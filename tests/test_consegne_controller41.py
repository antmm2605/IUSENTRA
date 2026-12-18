"""Consegne concorrenti, correzioni e ripresa dopo un arresto: backend SQL reali."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import threading

import pytest

from pct.archivio_letture.deduplica import fatti_canonici
from pct.registro_letture.consegne_prenotazioni import (
    impronta_fatto, prenota, pubblicazione, rilascia,
)
from pct.registro_letture.controller_modello import PrenotazionePersa
from tests.test_registro_letture_controller41 import CASE, TENANT, doc, fact, registry


def semina(registro, *, tenant=TENANT, case=CASE):
    source = doc()
    registro.registra_inventario(tenant, case, [source])
    registro.registra_fatti(tenant, case, source, "documenti", [fact()])
    return source, registro.fatti(tenant, case)[0]


def test_due_lavoratori_un_solo_proprietario_consegna(registry):
    r, reopen = registry
    semina(r)
    start = threading.Barrier(2)

    def worker():
        other = reopen()
        start.wait(timeout=10)
        return prenota(other, TENANT, CASE)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: worker(), range(2)))
    assert sum(result is not None for result in results) == 1


def test_vecchio_proprietario_non_conferma_e_non_cancella_il_nuovo(registry):
    r, reopen = registry
    _, dato = semina(r)
    old = prenota(r, TENANT, CASE)
    with r.connection() as conn:
        conn.execute("UPDATE letture_consegne_lavori SET lease_until='2000-01-01T00:00:00Z'")
    other = reopen()
    new = prenota(other, TENANT, CASE)
    assert new and new.token != old.token
    with pytest.raises(PrenotazionePersa), pubblicazione(r, old, [dato]):
        r.segna_consegna(TENANT, CASE, dato.id, "agenda", fatto=dato)
    rilascia(r, old)
    assert prenota(r, TENANT, CASE) is None
    assert r.consegne(TENANT, CASE) == []


def test_cambio_fonte_o_correzione_prima_della_consegna_non_pubblica_snapshot_vecchio(registry):
    r, _ = registry
    source, previous = semina(r)
    r.decidi_fatto(TENANT, previous.id, verifica="corretta", valore="2027-02-01", fascicolo_id=CASE)
    claim = prenota(r, TENANT, CASE)
    with pytest.raises(PrenotazionePersa), pubblicazione(r, claim, [previous]):
        pytest.fail("Il destinatario non deve ricevere il dato precedente")
    rilascia(r, claim)
    current = r.fatti(TENANT, CASE)[0]
    r.registra_inventario(TENANT, CASE, [doc(content=b"nuova revisione")])
    claim = prenota(r, TENANT, CASE)
    with pytest.raises(PrenotazionePersa), pubblicazione(r, claim, [current]):
        pytest.fail("La fonte precedente non è più corrente")
    assert r.consegne(TENANT, CASE) == []


def test_canonical_id_viene_verificato_con_tutte_le_fonti_persistite(registry):
    r, _ = registry
    source, first = semina(r)
    second = replace(source, tipo="pec", oggetto_id="pec-cancelleria")
    r.registra_inventario(TENANT, CASE, [source, second])
    r.registra_fatti(TENANT, CASE, second, "pec", [fact()])
    canonical = fatti_canonici(r.fatti(TENANT, CASE))
    assert len(canonical) == 1 and canonical[0].id.startswith("canon-")
    claim = prenota(r, TENANT, CASE)
    with pubblicazione(r, claim, canonical) as delivered:
        assert delivered == canonical
        r.segna_consegna(TENANT, CASE, canonical[0].id, "agenda",
                        fatto=canonical[0], riferimento="udienza-sintetica")
    assert r.da_consegnare(TENANT, CASE, "agenda", canonical) == []


def test_conferma_e_revisione_annullate_insieme_se_il_lotto_fallisce(registry):
    r, _ = registry
    _, dato = semina(r)
    claim = prenota(r, TENANT, CASE)
    with pytest.raises(RuntimeError, match="interruzione"), pubblicazione(r, claim):
        r.segna_consegna(TENANT, CASE, dato.id, "agenda", fatto=dato, riferimento="riga-1")
        raise RuntimeError("interruzione dopo la conferma")
    assert r.consegne(TENANT, CASE) == []
    with r.connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM letture_consegne_versioni").fetchone()[0] == 0
    rilascia(r, claim)
    claim = prenota(r, TENANT, CASE)
    with pubblicazione(r, claim):
        r.segna_consegna(TENANT, CASE, dato.id, "agenda", fatto=dato, riferimento="riga-1")
    assert len(r.consegne(TENANT, CASE)) == 1


def test_scadenza_lease_durante_lotto_non_chiude_consegna(registry, monkeypatch):
    r, _ = registry
    now = ["2026-12-09T10:00:00Z"]
    monkeypatch.setattr("pct.registro_letture.repository._adesso", lambda: now[0])
    _, dato = semina(r)
    claim = prenota(r, TENANT, CASE, secondi=10)
    with pytest.raises(PrenotazionePersa), pubblicazione(r, claim):
        r.segna_consegna(TENANT, CASE, dato.id, "agenda", fatto=dato)
        now[0] = "2026-12-09T10:00:11Z"
    assert not r.consegne(TENANT, CASE)


def test_ripetizione_identica_non_riscrive_timestamp_e_correzione_resta_pendente(registry, monkeypatch):
    r, _ = registry
    _, dato = semina(r)
    first = r.segna_consegna(TENANT, CASE, dato.id, "agenda", fatto=dato, riferimento="riga")
    monkeypatch.setattr("pct.registro_letture.repository._adesso", lambda: "2030-01-01T00:00:00Z")
    second = r.segna_consegna(TENANT, CASE, dato.id, "agenda", fatto=dato, riferimento="riga")
    assert second.aggiornato_il == first.aggiornato_il
    assert r.da_consegnare(TENANT, CASE, "agenda", [dato]) == []
    r.decidi_fatto(TENANT, dato.id, verifica="corretta", valore="2027-03-01", fascicolo_id=CASE)
    corrected = r.fatti(TENANT, CASE)[0]
    assert r.da_consegnare(TENANT, CASE, "agenda", [corrected]) == [corrected]
    assert impronta_fatto(corrected) != impronta_fatto(dato)


def test_conferma_non_puo_cambiare_studio_o_fascicolo_nel_lotto(registry):
    r, _ = registry
    _, dato = semina(r)
    claim = prenota(r, TENANT, CASE)
    with pytest.raises(PrenotazionePersa), pubblicazione(r, claim):
        r.segna_consegna("altro-studio", CASE, dato.id, "agenda")
    rilascia(r, claim)
    claim = prenota(r, TENANT, CASE)
    with pytest.raises(PrenotazionePersa), pubblicazione(r, claim):
        r.segna_consegna(TENANT, "altro-fascicolo", dato.id, "agenda")
    assert not r.consegne(TENANT, CASE)


def test_id_destinazione_stabile_e_separato_per_studio_fascicolo_presidio():
    from web.services.consegna_destinatari_sql import identita_destinazione

    first = identita_destinazione("studio", "causa", "agenda", "fatto")
    assert first == identita_destinazione("studio", "causa", "agenda", "fatto")
    assert len({first,
                identita_destinazione("altro", "causa", "agenda", "fatto"),
                identita_destinazione("studio", "altra", "agenda", "fatto"),
                identita_destinazione("studio", "causa", "scadenziario", "fatto")}) == 4
