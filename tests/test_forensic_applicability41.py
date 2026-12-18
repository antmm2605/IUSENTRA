"""Applicabilità forense nel registro e nella coda reale, SQLite/PostgreSQL."""
from dataclasses import replace

import pytest

from pct.registro_letture.controller_modello import FonteSuperata
from pct.registro_letture.lettori import LETTORI, applicabile_lettore
from tests.test_registro_letture_controller41 import TENANT, registry
from tests.test_legal_document_controller41 import acquired, source, replace_source


def forensic_object(s, document):
    from legal_document_ingestion.reading_controller import scope
    _, _, fid, obj = scope(s.service, TENANT, s.repository.get_document(TENANT, document["id"]))
    return fid, obj


def test_applicability_counts_and_pending_dispatcher_do_not_invent_cases(acquired, monkeypatch):
    from web.services.archivio_letture_runtime import accoda_letture_pendenti, LETTORI_DI_BASE
    from web.services import archivio_letture_runtime as worker
    s = acquired
    document = source(s)
    s.service.process_document(TENANT, document["id"])
    fid, obj = forensic_object(s, document)
    state = s.registry.stato_fascicolo(TENANT, fid)
    by_reader = {row.lettore: row for row in state.lettori}
    assert state.tutto_letto and state.oggetti == 1
    assert by_reader["ocr_forense"].letti == by_reader["analisi_forense"].letti == 1
    for reader in LETTORI:
        if reader in {"ocr_forense", "analisi_forense"}:
            continue
        assert s.registry.da_leggere(TENANT, fid, reader) == []
        row = by_reader[reader]
        assert (row.letti, row.da_leggere, row.errori) == (0, 0, 0)
    summary = s.registry.aggiorna_sintesi(TENANT, fid, {})
    assert all(summary["lettori"][reader]["da_leggere"] == 0 for reader in LETTORI_DI_BASE)
    monkeypatch.setattr(worker, "_ACCODATI_PENDENTI", {})
    assert accoda_letture_pendenti(s.registry, TENANT) == 0
    assert s.registry.eventi_aperti(TENANT) == 0

    replace_source(s, document, "Nuova acquisizione sintetica. Tribunale di Milano R.G. 1234/2026")
    fid, current = forensic_object(s, document)
    changed = s.registry.stato_fascicolo(TENANT, fid)
    rows = {row.lettore: row for row in changed.lettori}
    assert not changed.tutto_letto
    assert rows["ocr_forense"].da_leggere == rows["analisi_forense"].da_leggere == 1
    assert all(rows[reader].da_leggere == 0 for reader in LETTORI_DI_BASE)
    s.registry.aggiorna_sintesi(TENANT, fid, {})
    assert accoda_letture_pendenti(s.registry, TENANT) == 0
    assert s.registry.eventi_da_riprendere(TENANT, limite=10) == []
    assert s.registry.da_leggere(TENANT, fid, "ocr_forense") == [current]


def test_scope_blocks_wrong_reader_claim_and_receipt(acquired):
    s = acquired
    document = source(s)
    fid, obj = forensic_object(s, document)
    with pytest.raises(FonteSuperata, match="applicabile"):
        s.registry.prenota_lettura(TENANT, fid, obj, "indice_documentale")
    with pytest.raises(FonteSuperata, match="applicabile"):
        s.registry.segna_letto(TENANT, fid, obj, "motore_documenti")
    assert s.registry.letture(TENANT, fid) == []
    ordinary = replace(obj, origine="documento_caricato")
    s.registry.registra_inventario(TENANT, "caso-ordinario", [ordinary])
    with pytest.raises(FonteSuperata, match="applicabile"):
        s.registry.prenota_lettura(TENANT, "caso-ordinario", ordinary, "ocr_forense")
    assert s.registry.da_leggere(TENANT, "caso-ordinario", "ocr_forense") == []
    assert s.registry.da_leggere(TENANT, "caso-ordinario", "motore_documenti") == [ordinary]
    with s.registry.connection() as conn:
        assert conn.execute("SELECT count(*) FROM letture_lavori").fetchone()[0] == 0


@pytest.mark.parametrize("positive", [False, True])
def test_changed_origin_fences_old_claim_and_historic_positive(acquired, positive):
    s = acquired
    document = source(s)
    fid, obj = forensic_object(s, document)
    claim = s.registry.prenota_lettura(TENANT, fid, obj, "ocr_forense").prenotazione
    if positive:
        with s.registry.lettura_in_corso(claim), s.registry.pubblicazione_lettura(claim):
            s.registry.segna_letto(TENANT, fid, obj, "ocr_forense")
    other = s.open_registry()
    other.registra_inventario(TENANT, fid, [replace(obj, origine="documento_caricato")])
    with pytest.raises(FonteSuperata, match="applicabile"):
        if positive:
            # La ricevuta storica non può autorizzare un ambito diverso.
            s.registry.prenota_lettura(TENANT, fid, obj, "ocr_forense")
        else:
            with s.registry.lettura_in_corso(claim):
                s.registry.segna_letto(TENANT, fid, obj, "ocr_forense")
    assert len(s.registry.letture(TENANT, fid)) == int(positive)
    assert s.registry.eventi_aperti(TENANT) == 0


def test_public_scope_policy_preserves_existing_readers():
    assert applicabile_lettore("motore_documenti", "")
    assert applicabile_lettore("motore_documenti", "portale_telematico")
    assert applicabile_lettore("ricevute_pec_gestore", "presidio_pec")
    assert not applicabile_lettore("motore_documenti", "legal_document_ingestion")
    assert applicabile_lettore("ocr_forense", "legal_document_ingestion")
    assert not applicabile_lettore("ocr_forense", "")
    assert not applicabile_lettore("lettore-inesistente", "")


@pytest.mark.parametrize("motore", ["documenti", "pec"])
@pytest.mark.parametrize("claimed", [False, True])
def test_fact_writer_uses_the_registered_reader_scope(registry, motore, claimed):
    from contextlib import nullcontext
    from pct.registro_letture import Fatto, Oggetto
    r, _ = registry
    item = Oggetto("documento" if motore == "documenti" else "pec",
                   "fonte-ordinaria", sha256="a" * 64, origine="documento_caricato")
    reader = "motore_documenti" if motore == "documenti" else "motore_pec"
    r.registra_inventario(TENANT, "caso", [item])
    claim = r.prenota_lettura(TENANT, "caso", item, reader).prenotazione if claimed else None
    with r.lettura_in_corso(claim) if claim else nullcontext():
        with r.pubblicazione_lettura(claim) if claim else r.pubblicazione_evento():
            r.registra_fatti(TENANT, "caso", item, motore, [
                Fatto(categoria="data", campo="udienza", valore="2027-01-20",
                      valore_letto="2027-01-20", verifica="verificata")])
            if claim:
                r.segna_letto(TENANT, "caso", item, reader)
    assert len(r.fatti(TENANT, "caso")) == 1
    assert len(r.letture(TENANT, "caso")) == int(claimed)


@pytest.mark.parametrize("motore", ["documenti", "pec"])
def test_ordinary_fact_writer_cannot_publish_forensic_source(registry, motore):
    from pct.registro_letture import Fatto, Oggetto
    r, _ = registry
    item = Oggetto("documento", "fonte-forense", sha256="b" * 64,
                   origine="legal_document_ingestion")
    r.registra_inventario(TENANT, "acquisizione", [item])
    with pytest.raises(FonteSuperata, match="applicabile"):
        r.registra_fatti(TENANT, "acquisizione", item, motore, [
            Fatto(categoria="data", campo="udienza", valore="2027-01-20",
                  valore_letto="2027-01-20", verifica="verificata")])
    assert r.fatti(TENANT, "acquisizione") == []
    with pytest.raises(ValueError, match="Motore non censito"):
        r.registra_fatti(TENANT, "acquisizione", item, "motore-inesistente", [])
