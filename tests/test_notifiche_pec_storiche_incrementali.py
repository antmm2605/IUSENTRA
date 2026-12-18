"""Notifiche storiche: revisioni puntuali, prova corrente e recupero esplicito su soli dati sintetici."""

import json
import sqlite3
from collections import Counter
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from pct.registro_letture import Oggetto, RegistroLetture
from pct.ricevute_pec_gestore import EsitoRicevuta, verifica_ricevuta_gestore
from tests.pec_ricevute_ca_di_prova import STUDIO, daticert, ricevuta
from tests.test_notifiche_pec_storiche_registro import (
    A, B, MSGID, SENTENZA, _lettore, _prova, _sha,
)
from tests.test_notifiche_pec_storiche_registro import spedizione as spedizione


@pytest.fixture
def scenario(spedizione, tmp_path, monkeypatch):
    from web.services import notifiche_pec_storiche_runtime as runtime

    monkeypatch.setattr(runtime, "_ricalcola", lambda _f: None)
    s = SimpleNamespace(
        fonte=spedizione, runtime=runtime, tenant="studio", fid="F1",
        conn=sqlite3.connect(":memory:"), registro=RegistroLetture(tmp_path / "letture.sqlite"),
        contenuti={"INV": spedizione.invio, "SEN": SENTENZA, **spedizione.ricevute},
        aperture=Counter(), verifiche=Counter(), relate=Counter(), verifica_override=None,
    )

    def inventario():
        s.fascicolo = SimpleNamespace(id=s.fid, documenti=[
            SimpleNamespace(id=k, percorso=f"{s.fid}/{k}.{'pdf' if k.startswith('SEN') else 'eml'}",
                            nome=k, hash_sha256=_sha(v)) for k, v in s.contenuti.items()
        ])
        s.registro.registra_inventario(s.tenant, s.fid, [
            Oggetto("documento", k, sha256=_sha(v)) for k, v in s.contenuti.items()
        ])

    def leggi(_f, d):
        s.aperture[d.id] += 1
        return s.contenuti[d.id]

    def verifica(raw, **kw):
        s.verifiche[kw["riferimento"]] += 1
        if s.verifica_override:
            esito = s.verifica_override(raw, **kw)
            if esito is not None:
                return esito
        return verifica_ricevuta_gestore(raw, fiducia=spedizione.p.fiducia,
                                         revoche=spedizione.p.revoche(), **kw)

    def relata(raw, nome):
        s.relate[_sha(raw)] += 1
        return _lettore()(raw, nome)

    def esamina():
        return runtime.esamina_fascicolo(
            s.fascicolo, conn=s.conn, tenant=s.tenant, casella=STUDIO, registro=s.registro,
            indice=runtime.IndiceCasella(), leggi_bytes=leggi, verifica=verifica, lettore_relata=relata)

    s.inventario, s.esamina = inventario, esamina
    inventario()
    yield s
    s.conn.close()


def _azzerati(s):
    s.aperture.clear()
    s.verifiche.clear()
    s.relate.clear()


def _nuova_consegna(s, destinatario=B, ora="10:19:30", giorno="20/04/2026"):
    return ricevuta(s.fonte.p, "avvenuta-consegna",
                    daticert("avvenuta-consegna", destinatari=[A, B], msgid=MSGID,
                             consegna=destinatario, ora=ora).replace(b"<giorno>20/04/2026</giorno>",
                             f"<giorno>{giorno}</giorno>".encode()), originale=s.fonte.invio)


def test_un_documento_non_pertinente_non_fa_rileggere_invii_e_relate(scenario):
    s = scenario
    assert s.esamina()["provate"] == 1
    prima = s.conn.execute(
        "SELECT riferimento, dettagli_json, verificato_il FROM notification_historic_checks "
        "WHERE ambito='ricevuta' ORDER BY riferimento").fetchall()
    _azzerati(s)
    s.contenuti["SEN_NUOVO"] = b"%PDF-1.7 documento sintetico non pertinente"
    s.inventario()
    assert s.esamina()["invariati"] == 1
    assert s.aperture == {} and s.verifiche == {} and s.relate == {}
    assert s.conn.execute(
        "SELECT riferimento, dettagli_json, verificato_il FROM notification_historic_checks "
        "WHERE ambito='ricevuta' ORDER BY riferimento").fetchall() == prima


@pytest.mark.parametrize("senza_invio", [False, True])
def test_modifica_una_ricevuta_legge_solo_quella_fonte(scenario, senza_invio):
    s = scenario
    if senza_invio:
        s.contenuti.pop("INV")
        s.inventario()
    assert s.esamina()["provate"] == 1
    _azzerati(s)
    s.contenuti["RDB"] = _nuova_consegna(s)
    s.inventario()
    assert s.esamina()["provate"] == 1
    assert s.aperture == {"RDB": 1}
    assert s.verifiche == {"RDB": 1}
    assert s.relate == {}
    _azzerati(s)
    assert s.esamina() == {"esaminato": False, "invariato": True}
    assert not s.aperture


def test_sola_versione_non_riapre_fonti_gia_lette(scenario, monkeypatch):
    s = scenario
    s.esamina()
    _azzerati(s)
    monkeypatch.setattr(s.runtime, "VERSIONE", "solo-metadato-versione-successiva")
    assert s.esamina() == {"esaminato": False, "invariato": True}
    assert not s.aperture and not s.verifiche and not s.relate


def test_rimozione_e_ripristino_non_rilegge_ricevute_immutate(scenario):
    s = scenario
    s.esamina()
    rdac = s.contenuti.pop("RDB")
    s.inventario()
    _azzerati(s)
    parziale = s.esamina()
    assert parziale["provate"] == 0 and parziale["dubbi"] == 1
    assert not s.aperture and not s.relate
    s.contenuti["RDB"] = rdac
    s.inventario()
    assert s.esamina()["provate"] == 1
    assert not s.aperture and not s.verifiche and not s.relate


@pytest.mark.parametrize("tenant,fid", [("altro-studio", "F1"), ("studio", "F2")])
def test_cache_e_casi_formali_sono_isolati_per_studio_e_fascicolo(scenario, tenant, fid):
    s = scenario
    assert s.esamina()["creati"] == 1
    _azzerati(s)
    s.tenant, s.fid = tenant, fid
    s.inventario()
    assert s.esamina()["creati"] == 1
    assert s.aperture == {"INV": 1, "RAC": 1, "RDA": 1, "RDB": 1}
    casi = s.conn.execute("SELECT tenant_id, fascicolo_id, status FROM notification_cases ORDER BY id").fetchall()
    assert casi == [("studio", "F1", "PROOF_COMPLETE"), (tenant, fid, "PROOF_COMPLETE")]


def test_consegne_in_giorni_diversi_restano_provate_senza_inventare_data_comune(spedizione):
    s = spedizione
    nuova = ricevuta(s.p, "avvenuta-consegna",
                     daticert("avvenuta-consegna", destinatari=[A, B], msgid=MSGID,
                              consegna=B, ora="10:17:24").replace(b"<giorno>20/04/2026</giorno>",
                              b"<giorno>21/04/2026</giorno>"), originale=s.invio)
    esiti = [e for e in s.esiti if e.riferimento != "RDB"] + [
        verifica_ricevuta_gestore(nuova, riferimento="RDB", casella_studio=STUDIO,
                                  fiducia=s.p.fiducia, revoche=s.p.revoche())]
    [prova] = _prova(s, esiti=esiti)
    assert prova.provata, prova.motivo
    assert prova.data_consegna == ""
    assert {c["destinatario"]: c["data_perfezionamento"] for c in prova.consegne} == {
        A: "2026-04-20", B: "2026-04-21"}


def test_api_sql_prova_corrente_richiede_tutte_le_fonti_senza_scrivere(scenario):
    from pct.registro_notifiche_storiche import spedizioni_salvate

    s = scenario
    s.esamina()
    fonti = {k: _sha(v) for k, v in s.contenuti.items()}
    sql = []
    s.conn.set_trace_callback(sql.append)
    [prova] = spedizioni_salvate(s.conn, tenant=s.tenant, fascicolo_id=s.fid,
                                 impronte_correnti=fonti, casella=STUDIO)
    assert prova["provata"] and prova["corrente"] and prova["verifica_crittografica"]
    assert {c["destinatario"] for c in prova["consegne"]} == {A, B}
    for nuove in ({**fonti, "SEN": "f" * 64}, {**fonti, "RDX": "a" * 64},
                  {k: v for k, v in fonti.items() if k != "RDB"}):
        [stale] = spedizioni_salvate(s.conn, tenant=s.tenant, fascicolo_id=s.fid,
                                     impronte_correnti=nuove, casella=STUDIO)
        assert not stale["corrente"] and stale["motivi_non_corrente"] == ["fonti_cambiate"]
    assert spedizioni_salvate(s.conn, tenant="estraneo", fascicolo_id=s.fid,
                              impronte_correnti=fonti, casella=STUDIO) == []
    assert all(q.lstrip().upper().startswith("SELECT") for q in sql)


def test_api_sql_non_maschera_guasto_backend():
    from pct.registro_notifiche_storiche import esiti_salvati, spedizioni_salvate

    class Guasta:
        def execute(self, *_args):
            raise sqlite3.OperationalError("synthetic disk I/O error")

    for funzione, kwargs in ((esiti_salvati, {}), (spedizioni_salvate, {"impronte_correnti": {}, "casella": STUDIO})):
        with pytest.raises(sqlite3.OperationalError, match="I/O"):
            funzione(Guasta(), tenant="studio", fascicolo_id="F1", **kwargs)


def test_cas_non_pubblica_un_giro_partito_da_riscontri_superati(scenario):
    from pct.registro_notifiche_storiche import assicura_schema, pubblicazione_esiti, revisione_esiti

    s = scenario
    assicura_schema(s.conn)
    with pubblicazione_esiti(s.conn, tenant=s.tenant, fascicolo_id=s.fid, revisione_attesa=None):
        pass
    revisione = revisione_esiti(s.conn, tenant=s.tenant, fascicolo_id=s.fid)
    with pytest.raises(RuntimeError, match="altro lettore"):
        with pubblicazione_esiti(s.conn, tenant=s.tenant, fascicolo_id=s.fid, revisione_attesa=None):
            pytest.fail("Un produttore superato non deve entrare nella pubblicazione.")
    assert revisione_esiti(s.conn, tenant=s.tenant, fascicolo_id=s.fid) == revisione


def test_hash_cambiato_durante_apertura_non_produce_cache_o_ricevuta(scenario):
    from pct.registro_letture.controller_modello import FonteSuperata

    s = scenario
    s.contenuti["INV"] = b"source changed after the inventory"
    with pytest.raises(FonteSuperata):
        s.esamina()
    assert s.registro.letture(s.tenant, s.fid, lettore=s.runtime.LETTORE) == []
    assert s.conn.execute("SELECT COUNT(*) FROM notification_historic_checks").fetchone()[0] == 0


def test_perdita_prenotazione_non_pubblica_esito_o_successo(scenario, monkeypatch):
    from pct.registro_letture.controller_modello import PrenotazionePersa

    s = scenario

    @contextmanager
    def persa(_prenotazione):
        raise PrenotazionePersa("synthetic lost claim")
        yield

    monkeypatch.setattr(s.registro, "pubblicazione_lettura", persa)
    with pytest.raises(PrenotazionePersa):
        s.esamina()
    assert s.registro.letture(s.tenant, s.fid, lettore=s.runtime.LETTORE) == []
    assert s.conn.execute("SELECT COUNT(*) FROM notification_historic_checks").fetchone()[0] == 0


def test_errore_rimane_visibile_e_recupero_rilegge_solo_il_target(scenario):
    s = scenario
    s.verifica_override = lambda raw, **kw: (
        EsitoRicevuta("RDB", _sha(raw), "revoche_non_verificabili") if kw["riferimento"] == "RDB" else None)
    esito = s.esamina()
    assert esito["provate"] == 0 and esito["errori"] == 1
    checkpoint = s.registro.impronta_fascicolo(s.tenant, s.fid, s.runtime.LETTORE)
    assert checkpoint["stato"] == "errore" and checkpoint["oggetti_letti"] == 3
    _azzerati(s)
    assert s.esamina() == {"esaminato": False, "invariato": True}
    assert not s.aperture
    s.verifica_override = None
    # La richiesta esplicita usa la generazione corrente, dopo l'esito terminale
    # dell'evento: una generazione arbitraria deve restare rifiutata dal CAS.
    job = s.registro.reclama_evento(s.tenant, s.fid, "collaudo-esito")
    assert job is not None
    s.registro.concludi_evento(s.tenant, s.fid, "collaudo-esito", job["generation"],
                              riuscito=False, errore="Fonte PEC non verificabile", terminale=True)
    generation = s.registro.esito_evento(s.tenant, s.fid)["generation"]
    request = s.registro.richiedi_recupero(s.tenant, s.fid, generation=generation)
    assert request["stato"] == "pending" and request["generation"] > generation
    assert s.esamina()["provate"] == 1
    assert s.aperture == {"RDB": 1} and s.verifiche == {"RDB": 1} and not s.relate


def test_cache_legacy_non_autorizza_rilettura_degli_invii_immutati(scenario):
    s = scenario
    s.esamina()
    for riferimento, testo in s.conn.execute(
            "SELECT riferimento, dettagli_json FROM notification_historic_checks WHERE ambito='ricevuta'").fetchall():
        legacy = json.loads(testo)
        legacy.pop("analisi_invio", None)
        legacy.pop("analisi_originale", None)
        s.conn.execute("UPDATE notification_historic_checks SET dettagli_json=? WHERE ambito='ricevuta' AND riferimento=?",
                       (json.dumps(legacy), riferimento))
    s.conn.commit()
    # Il formato storico aveva solo il checkpoint del fascicolo, senza ricevute per documento.
    with s.registro.connection() as conn:
        conn.execute("DELETE FROM letture_lavori WHERE tenant_id=? AND fascicolo_id=? AND lettore=?",
                     (s.tenant, s.fid, s.runtime.LETTORE))
        conn.execute("DELETE FROM letture WHERE tenant_id=? AND fascicolo_id=? AND lettore=?",
                     (s.tenant, s.fid, s.runtime.LETTORE))
    s.contenuti["SEN_NUOVO"] = b"%PDF-1.7 unrelated synthetic metadata change"
    s.inventario()
    _azzerati(s)
    esito = s.esamina()
    assert esito["derivazioni_mancanti"]["INV"] == "cache_estrazione_assente"
    assert not s.aperture and not s.verifiche and not s.relate
    assert s.conn.execute("SELECT status FROM notification_cases").fetchone()[0] == "PROOF_COMPLETE"


def test_indice_casella_riusa_intestazioni_sql_anche_dopo_riavvio(tmp_path, monkeypatch):
    from web.services import notifiche_pec_storiche_runtime as runtime

    contenuti = {k: f"X-Riferimento-Message-ID: <m-{k}@test>\r\n\r\nx".encode() for k in ("A", "B", "C")}
    aperture = []
    monkeypatch.setattr(runtime.IndiceCasella, "raw", lambda _self, v: (aperture.append(v["id"]), contenuti[v["id"]])[1])
    percorso = tmp_path / "casella.json"

    def salva(ids):
        percorso.write_text(json.dumps([{"id": k, "eml_file": f"{k}.eml", "eml_sha256": _sha(contenuti[k]),
                                         "oggetto": "CONSEGNA: Notificazione ai sensi della legge n. 53 del 1994"}
                                        for k in ids]), encoding="utf-8")
        runtime._CACHE_CASELLA.clear()

    with sqlite3.connect(":memory:") as conn:
        salva(["A", "B"])
        assert len(runtime.indice_casella(percorso, conn=conn, tenant="studio").ricevute) == 2
        assert aperture == ["A", "B"]
        aperture.clear()
        salva(["A", "B", "C"])
        assert len(runtime.indice_casella(percorso, conn=conn, tenant="studio").ricevute) == 3
        assert aperture == ["C"]


def test_impronta_solo_archivio_attende_indice_senza_riaprire_la_fonte(scenario):
    from dataclasses import replace

    s = scenario
    oggetti = [replace(o, sha256="", sha256_archivio=o.sha256) if o.oggetto_id == "INV" else o
               for o in s.registro.oggetti(s.tenant, s.fid)]
    s.registro.registra_inventario(s.tenant, s.fid, oggetti)
    esito = s.esamina()
    assert esito["derivazioni_mancanti"]["INV"] == "impronta_chiara_non_disponibile"
    assert "INV" not in s.aperture
    assert not any(r.oggetto_id == "INV" for r in s.registro.letture(s.tenant, s.fid, lettore=s.runtime.LETTORE))
    assert s.registro.impronta_fascicolo(s.tenant, s.fid, s.runtime.LETTORE)["stato"] == "parziale"
