"""«Riprova errori» dell'indice documentale: recupero mirato secondo il registro delle letture.

Collaudo del 19/12/2026 sul fascicolo 9B9DF2A1: 28 documenti restavano in errore («Lettura precedente non
completata») perché con il controller la richiesta di riprovare non registrava i bersagli del recupero, e
``richiedi_recupero`` li registra solo con l'evento del fascicolo fermo, mentre l'evento era in attesa.
"""
from pct.registro_letture.controller_modello import StatoPrenotazione
from tests.test_document_ai_controller41 import indexed, run, source, trace_reads  # noqa: F401
from tests.test_registro_letture_controller41 import CASE, TENANT, registry  # noqa: F401

READER = "indice_documentale"


def _lavori(r):
    with r.connection() as conn:
        rows = conn.execute(
            "SELECT oggetto_id,lettore,stato,recovery_generation,tentativi FROM letture_lavori "
            "WHERE tenant_id=? AND fascicolo_id=? ORDER BY lettore,oggetto_id", (TENANT, CASE)).fetchall()
    return {(row["lettore"], row["oggetto_id"]): (row["stato"], int(row["recovery_generation"]), int(row["tentativi"]))
            for row in rows}


def _fascicolo_con_un_errore(indexed, tmp_path):
    """d1 letto bene, d2 con la ricevuta «errore» di una lettura interrotta, evento del fascicolo in attesa."""
    r, _, _, service = indexed
    one, first = source(tmp_path)
    two, second = source(tmp_path, "d2", b"Secondo documento, lettura interrotta.")
    r.registra_inventario(TENANT, CASE, [one, two])
    assert run(service, [first]).summary.ready == 1
    r.segna_letto(TENANT, CASE, two, READER, stato="errore",
                  esito={"motivo": "Lettura precedente non completata.", "error_code": "source_processing_failed"})
    r.accoda_evento(TENANT, CASE)
    assert r.esito_evento(TENANT, CASE)["stato"] == "pending"
    return r, service, (one, first), (two, second)


def test_recupero_mirato_con_evento_in_attesa_legge_solo_i_documenti_in_errore(indexed, tmp_path, monkeypatch):
    r, service, (_, _), (two, _) = _fascicolo_con_un_errore(indexed, tmp_path)
    evento = r.esito_evento(TENANT, CASE)
    calls = trace_reads(monkeypatch, [tmp_path / "d1.txt", tmp_path / "d2.txt"])

    # Prima della correzione: riprovare senza bersaglio non rilegge niente, l'errore resta.
    _, first = source(tmp_path)
    _, second = source(tmp_path, "d2", b"Secondo documento, lettura interrotta.")
    senza = run(service, [first, second], retry_errors=True)
    assert senza.indexed == 0 and senza.summary.errors == 1 and calls == []
    # Il recupero dell'evento non parte con l'evento in attesa: nessun bersaglio registrato.
    assert r.richiedi_recupero(TENANT, CASE, generation=evento["generation"])["generation"] == evento["generation"]
    assert (READER, "d2") not in {key for key, value in _lavori(r).items() if value[1] > 0}

    # «Riprova errori»: bersaglio del solo documento in errore, senza toccare l'evento in attesa.
    esito = r.richiedi_recupero_lettore(TENANT, CASE, READER)
    assert esito == {"in_errore": 1, "richiesti": 1, "gia_richiesti": 0}
    dopo = r.esito_evento(TENANT, CASE)
    assert (dopo["stato"], dopo["generation"]) == ("pending", evento["generation"])
    assert _lavori(r)[(READER, "d2")][:2] == ("pending", 1)

    _, first = source(tmp_path)
    _, second = source(tmp_path, "d2", b"Secondo documento, lettura interrotta.")
    result = run(service, [first, second], retry_errors=True)
    assert result.indexed == 1 and result.indexed_source_ids == ["d2"]
    assert result.summary.ready == 2 and result.summary.errors == 0
    assert calls == ["d2.txt"]                                    # il documento già letto non si rilegge
    stati = {item.oggetto_id: item.stato for item in r.letture(TENANT, CASE, lettore=READER)}
    assert stati == {"d1": "letto", "d2": "letto"}
    assert r.prenota_lettura(TENANT, CASE, two, READER).stato == StatoPrenotazione.GIA_LETTO


def test_recupero_mirato_senza_doppioni_e_senza_toccare_successi_o_altri_lettori(indexed, tmp_path):
    r, _, (one, _), (two, _) = _fascicolo_con_un_errore(indexed, tmp_path)
    r.segna_letto(TENANT, CASE, two, "catalogo", stato="errore", esito={"motivo": "altro lettore"})
    prima = {(item.lettore, item.oggetto_id): item.to_dict() for item in r.letture(TENANT, CASE)}

    assert r.richiedi_recupero_lettore(TENANT, CASE, READER)["richiesti"] == 1
    # Secondo clic prima che qualcuno legga: nessun doppione, la generazione del bersaglio non cambia.
    assert r.richiedi_recupero_lettore(TENANT, CASE, READER) == {"in_errore": 1, "richiesti": 0, "gia_richiesti": 1}
    lavori = _lavori(r)
    assert lavori[(READER, "d2")] == ("pending", 1, 0)
    assert ("catalogo", "d2") not in lavori                      # l'errore di un altro lettore non diventa bersaglio
    assert lavori.get((READER, "d1"), ("completed", 0, 0))[1] == 0  # il successo non è mai un bersaglio
    assert {(item.lettore, item.oggetto_id): item.to_dict() for item in r.letture(TENANT, CASE)} == prima

    # Una lettura in corso non si riapre: resta del lavoratore che la sta facendo.
    presa = r.prenota_lettura(TENANT, CASE, two, READER)
    assert presa.stato == StatoPrenotazione.ACQUISITA and presa.prenotazione.recupero_generazione == 1
    assert r.richiedi_recupero_lettore(TENANT, CASE, READER)["richiesti"] == 0
    assert _lavori(r)[(READER, "d2")][:2] == ("running", 1)
    assert r.prenota_lettura(TENANT, CASE, two, READER).stato == StatoPrenotazione.OCCUPATA


def test_documento_che_fallisce_ancora_resta_in_errore_con_la_causa_e_si_puo_richiedere_di_nuovo(indexed, tmp_path):
    r, service, (_, _), (two, second) = _fascicolo_con_un_errore(indexed, tmp_path)
    assert r.richiedi_recupero_lettore(TENANT, CASE, READER)["richiesti"] == 1
    second.content_path.unlink()                                  # l'originale non c'è più: causa vera
    result = run(service, [second], retry_errors=True)
    assert result.indexed == 0 and result.summary.errors == 1
    lettura = next(item for item in r.letture(TENANT, CASE, lettore=READER) if item.oggetto_id == "d2")
    assert lettura.stato == "errore"
    # Senza una nuova richiesta l'errore non si ritenta da solo; con la richiesta sì, una volta.
    assert r.prenota_lettura(TENANT, CASE, two, READER).stato == StatoPrenotazione.NON_RICHIESTA
    assert r.richiedi_recupero_lettore(TENANT, CASE, READER) == {"in_errore": 1, "richiesti": 1, "gia_richiesti": 0}
    assert _lavori(r)[(READER, "d2")][:2] == ("pending", 2)


def test_catalogo_solo_sui_documenti_riletti_e_mai_a_vuoto(indexed, tmp_path, monkeypatch):
    """Con 0 documenti riletti il catalogo non parte; con N riletti riceve solo quelli."""
    import pct.document_intelligence.catalog_pipeline as pipeline

    r, service, (_, _), (_, _) = _fascicolo_con_un_errore(indexed, tmp_path)
    viste = []

    class Catalogo:
        def __init__(self, *args, **kwargs):
            pass

        def run(self, *, sources, **kwargs):
            viste.append([str(item.source_id) for item in sources])
            return type("Esito", (), {"errors": []})()

    monkeypatch.setattr(pipeline, "FascicoloDocumentCatalogPipeline", Catalogo)
    service.fascicoli_repository = type("Archivio", (), {"get": staticmethod(lambda fid: type("F", (), {"id": fid})())})()

    def giro():
        _, first = source(tmp_path)
        _, second = source(tmp_path, "d2", b"Secondo documento, lettura interrotta.")
        return service.process_lex_indexing_sources(
            TENANT, CASE, [first, second], {"user_id": "controller-sintetico", "skip_permission_check": True},
            retry_errors=True, catalogo_solo_letti=True)

    assert giro().indexed == 0 and viste == []                   # niente da rileggere: nessun catalogo
    r.richiedi_recupero_lettore(TENANT, CASE, READER)
    assert giro().indexed == 1 and viste == [["d2"]]             # solo il documento riletto
    assert giro().indexed == 0 and viste == [["d2"]]
