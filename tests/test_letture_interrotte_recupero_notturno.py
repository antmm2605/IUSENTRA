"""Recupero notturno delle letture interrotte dell'indice documentale.

Collaudo del 20/12/2026 sui dati dello studio: 1.598 ricevute «errore» dell'indice, 1.563 con il solo motivo
«Lettura precedente non completata.» (92 fascicoli). Per 1.475 di queste il testo era già salvato e pronto: non
erano errori del documento, ma nessuno le riprendeva. Di notte si riprendono da sole, poche per giro, senza
riaprire i documenti già letti; gli errori veri restano errori con il loro motivo.
"""
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from pct.registro_letture.recuperi import lettura_interrotta
from tests.test_document_ai_controller41 import indexed, legacy_ready, run, source, trace_reads  # noqa: F401
from tests.test_registro_letture_controller41 import CASE, TENANT, registry  # noqa: F401

READER = "indice_documentale"
INTERROTTA = {"stato": "error", "motivo": "Lettura precedente non completata.", "error_code": "source_processing_failed"}
TROPPO_GRANDE = {"stato": "error", "error_code": "source_validation_failed",
                 "motivo": "File superiore al limite configurato per i documenti AI."}
PAGINE = {"stato": "error", "error_code": "pdf_pages_unreadable", "motivo": "Lettura da completare nelle pagine: 2"}
NOTTE = datetime(2026, 12, 21, 23, 15, tzinfo=ZoneInfo("Europe/Rome"))
GIORNO = datetime(2026, 12, 21, 10, 15, tzinfo=ZoneInfo("Europe/Rome"))


@pytest.fixture
def di_notte(monkeypatch):
    from pct.scheduler_notturno import finestra_diurna

    monkeypatch.delenv("IUSENTRA_FINESTRA_DIURNA", raising=False)
    monkeypatch.setattr(finestra_diurna, "adesso", lambda: NOTTE)


def _lavori(r, fascicolo=CASE):
    with r.connection() as conn:
        rows = conn.execute("SELECT oggetto_id,stato,recovery_generation FROM letture_lavori WHERE tenant_id=? "
                            "AND fascicolo_id=? AND lettore=?", (TENANT, fascicolo, READER)).fetchall()
    return {row["oggetto_id"]: (row["stato"], int(row["recovery_generation"])) for row in rows}


def test_motivi_interrotta_e_motivi_del_documento():
    assert lettura_interrotta(INTERROTTA)
    assert lettura_interrotta({"motivo": "recupero_mirato_necessario", "error_code": "recupero_mirato_necessario"})
    assert lettura_interrotta('{"motivo": "Lettura precedente non completata."}')
    for esito in (TROPPO_GRANDE, PAGINE, {"error_code": "stored_file_altered", "motivo": "x"}, {}, "non json",
                  {"motivo": "Lettura precedente non completata.", "error_code": "pdf_pages_unreadable"}):
        assert not lettura_interrotta(esito)


def test_bersagli_solo_per_le_letture_interrotte(indexed, tmp_path):
    r, _, _, _ = indexed
    pairs = [source(tmp_path, "d" + str(i), ("Documento " + str(i)).encode()) for i in range(3)]
    r.registra_inventario(TENANT, CASE, [obj for obj, _ in pairs])
    for (obj, _), esito in zip(pairs, (INTERROTTA, TROPPO_GRANDE, PAGINE)):
        r.segna_letto(TENANT, CASE, obj, READER, stato="errore", esito=esito)

    assert r.fascicoli_con_letture_interrotte(TENANT, READER, limite=10) == [CASE]
    esito = r.richiedi_recupero_lettore(TENANT, CASE, READER, solo_interrotte=True)

    assert esito == {"in_errore": 1, "richiesti": 1, "gia_richiesti": 0}
    assert _lavori(r) == {"d0": ("pending", 1)}
    # Già richiesto e non ancora tentato: il fascicolo non torna nell'elenco, nessun doppione.
    assert r.fascicoli_con_letture_interrotte(TENANT, READER, limite=10) == []
    assert r.richiedi_recupero_lettore(TENANT, CASE, READER, solo_interrotte=True)["richiesti"] == 0


def test_poche_per_giro_i_piu_vecchi_per_primi_e_mai_di_giorno(indexed, tmp_path, monkeypatch, di_notte):
    from pct.scheduler_notturno import finestra_diurna
    from web.services import archivio_letture_runtime as runtime

    r, _, _, _ = indexed
    obj, _ = source(tmp_path)
    fascicoli = ["fascicolo-" + str(i) for i in range(6)]
    for fid in fascicoli:
        r.registra_inventario(TENANT, fid, [obj])
        r.segna_letto(TENANT, fid, obj, READER, stato="errore", esito=INTERROTTA)

    monkeypatch.setattr(finestra_diurna, "adesso", lambda: GIORNO)
    assert runtime.riprendi_letture_interrotte(r, TENANT, ora=10) == 0
    assert runtime.riprendi_letture_interrotte(r, TENANT, ora=23) == 0      # finestra diurna: mai, qualunque ora dica chi chiama
    monkeypatch.setattr(finestra_diurna, "adesso", lambda: NOTTE)
    assert runtime.riprendi_letture_interrotte(r, TENANT, ora=7) == 0       # fuori dalle ore delle riletture
    assert r.eventi_aperti(TENANT) == 0

    assert runtime.riprendi_letture_interrotte(r, TENANT, ora=23) == runtime.INTERROTTE_PER_GIRO == 4
    accodati = {e["fascicolo_id"] for e in r.eventi_da_riprendere(TENANT, limite=20)}
    assert accodati == set(fascicoli[:4])
    assert runtime.riprendi_letture_interrotte(r, TENANT, ora=23) == 2      # i due rimasti, senza doppioni
    assert runtime.riprendi_letture_interrotte(r, TENANT, ora=23) == 0
    assert r.eventi_aperti(TENANT) == 6


def test_coda_gia_piena_non_si_allunga(indexed, tmp_path, di_notte):
    from web.services import archivio_letture_runtime as runtime

    r, _, _, _ = indexed
    obj, _ = source(tmp_path)
    r.registra_inventario(TENANT, CASE, [obj])
    r.segna_letto(TENANT, CASE, obj, READER, stato="errore", esito=INTERROTTA)
    for i in range(runtime.INTERROTTE_PER_GIRO * runtime.CODA_PIENA_GIRI):
        r.accoda_evento(TENANT, "altro-" + str(i))
    assert runtime.riprendi_letture_interrotte(r, TENANT, ora=23) == 0
    assert _lavori(r) == {}


def test_ripresa_chiude_senza_rileggere_i_testi_gia_pronti_e_rilegge_solo_cio_che_manca(indexed, tmp_path, monkeypatch, di_notte):
    from web.services import archivio_letture_runtime as runtime

    r, _, repo, service = indexed
    pronto, f_pronto = source(tmp_path, "pronto", b"Documento gia' letto, testo salvato.")
    f_pronto.filename = f_pronto.safe_filename = "pronto.pdf"
    mancante, f_mancante = source(tmp_path, "mancante", b"Documento la cui lettura si era interrotta.")
    grande, f_grande = source(tmp_path, "grande", b"Documento con un errore vero.")
    letto, f_letto = source(tmp_path, "letto", b"Documento letto bene.")
    r.registra_inventario(TENANT, CASE, [pronto, mancante, grande, letto])
    assert run(service, [f_letto]).summary.ready == 1
    legacy_ready(repo, pronto)
    r.segna_letto(TENANT, CASE, pronto, READER, stato="errore", esito=INTERROTTA)
    r.segna_letto(TENANT, CASE, mancante, READER, stato="errore", esito=INTERROTTA)
    r.segna_letto(TENANT, CASE, grande, READER, stato="errore", esito=TROPPO_GRANDE)
    _, f_letto = source(tmp_path, "letto", b"Documento letto bene.")      # sorgente pigra nuova, come nel giro vero
    calls = trace_reads(monkeypatch, [tmp_path / (nome + ".txt") for nome in ("pronto", "mancante", "grande", "letto")])

    assert runtime.riprendi_letture_interrotte(r, TENANT, ora=23) == 1
    assert r.esito_evento(TENANT, CASE)["stato"] == "pending"
    # La coda legge il fascicolo con la porta dell'indice di sempre (nessun forza, nessun retry globale).
    result = run(service, [f_pronto, f_mancante, f_grande, f_letto])

    stati = {item.oggetto_id: item for item in r.letture(TENANT, CASE, lettore=READER)}
    assert {k: v.stato for k, v in stati.items()} == {
        "pronto": "letto", "mancante": "letto", "grande": "errore", "letto": "letto"}
    assert stati["grande"].esito["motivo"] == TROPPO_GRANDE["motivo"]      # l'errore vero resta, con il motivo
    assert calls == ["mancante.txt"]                                       # un solo file riaperto
    assert result.summary.ready == 3 and result.summary.errors == 1
    assert r.fascicoli_con_letture_interrotte(TENANT, READER, limite=10) == []
    assert runtime.riprendi_letture_interrotte(r, TENANT, ora=23) == 0


def test_lettura_che_fallisce_ancora_diventa_errore_con_la_causa_e_non_si_ritenta_ogni_notte(indexed, tmp_path, di_notte):
    from web.services import archivio_letture_runtime as runtime

    r, _, _, service = indexed
    obj, item = source(tmp_path)
    r.registra_inventario(TENANT, CASE, [obj])
    r.segna_letto(TENANT, CASE, obj, READER, stato="errore", esito=INTERROTTA)
    item.content_path.unlink()                                             # il file non c'è più: errore vero

    assert runtime.riprendi_letture_interrotte(r, TENANT, ora=23) == 1
    assert run(service, [item]).summary.errors == 1
    lettura = r.letture(TENANT, CASE, lettore=READER)[0]
    assert lettura.stato == "errore" and not lettura_interrotta(lettura.esito)
    assert r.fascicoli_con_letture_interrotte(TENANT, READER, limite=10) == []
    assert runtime.riprendi_letture_interrotte(r, TENANT, ora=23) == 0
