"""Date e fonti PEC reali nel registro: dati sintetici, nessun invio."""

import json

import pytest

from pct.registro_letture import Oggetto
from pct.ricevute_pec_gestore import verifica_ricevuta_gestore
from tests.pec_ricevute_ca_di_prova import STUDIO, daticert, ricevuta
from tests.test_notifiche_pec_storiche_registro import A, B, MSGID, _lettore, _sha
from tests.test_notifiche_pec_storiche_incrementali import _azzerati, _nuova_consegna
from tests.test_notifiche_pec_storiche_incrementali import scenario as scenario
from tests.test_notifiche_pec_storiche_registro import spedizione as spedizione
from tests.test_registro_letture_controller41 import registry as registry
from web.services.notifiche_pec_storiche_fatti import CAMPO_PERFEZIONAMENTO, ORIGINE


def _fatti(s, campo):
    return s.registro.fatti(s.tenant, s.fid, campo=campo, motore="pec", verifiche=None)


def test_date_osservate_e_giorno_giuridico_distinti_per_destinatario(registry, scenario):
    s, (registro, _) = scenario, registry
    precedente = s.registro
    try:
        s.registro = registro
        s.contenuti["RDB"] = _nuova_consegna(s, ora="21:17:24")
        s.inventario()
        assert s.esamina()["provate"] == 1
        osservate = _fatti(s, "consegna_pec_gestore")
        assert {f.valore for f in osservate} == {"2026-04-20"}
        assert len(_fatti(s, "accettazione_pec_gestore")) == 2
        per_destinatario = {f.prove[0]["destinatario_pec"]: f for f in _fatti(s, CAMPO_PERFEZIONAMENTO)}
        assert {p: f.valore for p, f in per_destinatario.items()} == {A: "2026-04-20", B: "2026-04-21"}
        for pec, fatto in per_destinatario.items():
            prova = fatto.prove[0]
            assert fatto.origine == ORIGINE and prova["prova_completa"] and prova["verifica_crittografica"]
            assert prova["atto_documento_id"] == "SEN" and prova["message_id"] == MSGID.strip("<>")
            assert prova["destinatario_pec"] == pec and prova["sha256_ricevuta"] == _sha(s.contenuti[fatto.oggetto_id])
            assert prova["fonti"] and prova["impronta_fonti"] and prova["istante_osservato"]
        snapshot = {f.id: f.to_dict() for f in _fatti(s, CAMPO_PERFEZIONAMENTO)}
        _azzerati(s)
        assert s.esamina() == {"esaminato": False, "invariato": True}
        assert not s.aperture and not s.verifiche and not s.relate
        assert {f.id: f.to_dict() for f in _fatti(s, CAMPO_PERFEZIONAMENTO)} == snapshot
        assert s.registro.fatti("altro-studio", s.fid) == []
    finally:
        s.registro = precedente


def test_negativa_forte_concorrente_non_diventa_data_di_notifica(registry, scenario):
    s, (registro, _) = scenario, registry
    precedente = s.registro
    try:
        s.registro = registro
        s.inventario()
        s.esamina()
        xml = daticert("errore-consegna", destinatari=[A, B], msgid=MSGID, ora="10:19:00")
        xml = xml.replace(b'errore="nessuno"', b'errore="altro"').replace(
            b"</dati>", f"<consegna>{B}</consegna></dati>".encode())
        s.contenuti["NEG"] = ricevuta(s.fonte.p, "errore-consegna", xml, msgid=MSGID)
        s.inventario()
        _azzerati(s)
        esito = s.esamina()
        assert esito["provate"] == 0 and esito["dubbi"] == 1
        assert s.aperture == {"NEG": 1} and s.verifiche == {"NEG": 1} and not s.relate
        assert [f.prove[0]["destinatario_pec"] for f in _fatti(s, CAMPO_PERFEZIONAMENTO)] == [A]
        [negativa] = _fatti(s, "mancata_consegna_pec_gestore")
        assert negativa.prove[0]["destinatario_pec"] == B and not negativa.prove[0]["esito_positivo"]
        # Lettura tecnicamente riuscita; l'esito giuridico rimane negativo.
        assert next(r for r in registro.letture(s.tenant, s.fid) if r.oggetto_id == "NEG").stato == "letto"
        assert registro.impronta_fascicolo(s.tenant, s.fid, s.runtime.LETTORE)["stato"] == "parziale"
    finally:
        s.registro = precedente


@pytest.mark.parametrize("identita", ["esatta", "hash-univoco", "ambigua"])
def test_casella_prenota_solo_oggetto_pec_reale_e_univoco(scenario, monkeypatch, identita):
    s = scenario
    raw = s.contenuti.pop("RDB")
    s.inventario()
    id_pec = "mail-b" if identita == "esatta" else "presidio-b"
    oggetti = s.registro.oggetti(s.tenant, s.fid) + [Oggetto("pec", id_pec, sha256=_sha(raw))]
    if identita == "ambigua":
        oggetti.append(Oggetto("pec", "presidio-copia", sha256=_sha(raw)))
    s.registro.registra_inventario(s.tenant, s.fid, oggetti)
    voce = {"id": "mail-b", "eml_sha256": _sha(raw), "eml_file": "mail-b.eml"}
    indice = s.runtime.IndiceCasella(ricevute={MSGID.strip("<>"): [voce]})
    aperture = []
    monkeypatch.setattr(indice, "raw", lambda _v: (aperture.append("mail-b"), raw)[1])
    # Fixture SQL/crypto reali; il callback della fonte usa solo bytes sintetici.
    kwargs = dict(conn=s.conn, tenant=s.tenant, casella=STUDIO, registro=s.registro, indice=indice,
                  leggi_bytes=lambda _fid, d: s.contenuti[d.id],
                  verifica=lambda raw, **kw: verifica_ricevuta_gestore(
                      raw, fiducia=s.fonte.p.fiducia, revoche=s.fonte.p.revoche(), **kw),
                  lettore_relata=_lettore())
    esito = s.runtime.esamina_fascicolo(s.fascicolo, **kwargs)
    assert esito["provate"] == 1 and aperture == ["mail-b"]
    ricevute_pec = [r for r in s.registro.letture(s.tenant, s.fid, lettore=s.runtime.LETTORE) if r.tipo == "pec"]
    if identita == "ambigua":
        assert ricevute_pec == [] and esito["fonti_casella_senza_prenotazione"] == ["casella:mail-b"]
        assert s.registro.impronta_fascicolo(s.tenant, s.fid, s.runtime.LETTORE)["stato"] == "parziale"
    else:
        assert len(ricevute_pec) == 1 and ricevute_pec[0].oggetto_id == id_pec and ricevute_pec[0].stato == "letto"
        assert esito["fonti_casella_senza_prenotazione"] == []
        [fatto] = [f for f in _fatti(s, CAMPO_PERFEZIONAMENTO) if f.tipo == "pec"]
        assert fatto.oggetto_id == id_pec and fatto.prove[0]["riferimento"] == "casella:mail-b"
    s.runtime.esamina_fascicolo(s.fascicolo, **kwargs)
    assert aperture == ["mail-b"]


def test_indice_negativa_usa_daticert_come_indizio_e_non_header_esterno(tmp_path, monkeypatch, spedizione):
    from web.services import notifiche_pec_storiche_runtime as runtime

    xml = daticert("errore-consegna", destinatari=[A, B], msgid=MSGID, ora="10:19:00")
    xml = xml.replace(b'errore="nessuno"', b'errore="altro"').replace(
        b"</dati>", f"<consegna>{B}</consegna></dati>".encode())
    raw = ricevuta(spedizione.p, "errore-consegna", xml, msgid=MSGID)
    raw = raw.replace(b"X-Riferimento-Message-ID: " + MSGID.encode(),
                      b"X-Riferimento-Message-ID: <header-non-pertinente@test>")
    percorso = tmp_path / "casella.json"
    percorso.write_text(json.dumps([{"id": "NEG", "eml_file": "neg.eml", "eml_sha256": _sha(raw),
        "oggetto": "AVVISO DI MANCATA CONSEGNA: Notificazione ai sensi della legge n. 53 del 1994"}]), encoding="utf-8")
    monkeypatch.setattr(runtime.IndiceCasella, "raw", lambda *_: raw)
    indice = runtime.indice_casella(percorso, tenant="studio")
    assert list(indice.ricevute) == [MSGID.strip("<>")]
    esito = runtime.verifica_ricevuta_gestore(raw, riferimento="NEG", casella_studio=STUDIO,
                                             fiducia=spedizione.p.fiducia, revoche=spedizione.p.revoche())
    assert esito.verificata and not esito.esito_positivo


def test_nuova_prova_accoda_solo_presidi_e_ripetizione_non_riapre_fonti(scenario, monkeypatch):
    s = scenario
    eventi = []
    originale = s.registro.accoda_evento

    def accoda(*args, **kwargs):
        eventi.append((args, kwargs))
        return originale(*args, **kwargs)

    monkeypatch.setattr(s.registro, "accoda_evento", accoda)
    assert s.esamina()["provate"] == 1
    assert eventi == [((s.tenant, s.fid), {"presidi": True})]
    _azzerati(s)
    s.esamina()
    assert len(eventi) == 1 and not s.aperture
    s.contenuti["RDB"] = _nuova_consegna(s)
    s.inventario()
    s.esamina()
    assert len(eventi) == 2 and s.aperture == {"RDB": 1}


def test_accodamento_fallito_non_certifica_checkpoint_e_riprova_senza_originali(scenario, monkeypatch):
    s = scenario
    accoda = s.registro.accoda_evento

    def fallita(*_args, **_kwargs):
        raise RuntimeError("coda temporaneamente non disponibile")

    monkeypatch.setattr(s.registro, "accoda_evento", fallita)
    with pytest.raises(RuntimeError, match="coda"):
        s.esamina()
    assert s.registro.impronta_fascicolo(s.tenant, s.fid, s.runtime.LETTORE) == {}
    with s.registro.connection() as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM letture_fascicoli WHERE tenant_id=? AND fascicolo_id=? AND lettore=?",
            (s.tenant, s.fid, s.runtime.LETTORE)).fetchone()[0] == 0
    monkeypatch.setattr(s.registro, "accoda_evento", accoda)
    _azzerati(s)
    assert s.esamina()["provate"] == 1
    assert not s.aperture and not s.verifiche and not s.relate
    with s.registro.connection() as conn:
        stato = conn.execute("SELECT stato FROM letture_eventi WHERE tenant_id=? AND fascicolo_id=?",
                              (s.tenant, s.fid)).fetchone()
    assert stato["stato"] == "pending"
