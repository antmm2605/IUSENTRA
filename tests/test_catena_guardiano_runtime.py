"""Il guardiano della catena in esercizio su uno studio temporaneo: riparazioni vere, registro, API, idempotenza."""

from __future__ import annotations

from datetime import date

import pytest

from pct.fascicoli import TipoFascicolo
from tests.test_archivio_letture_runtime import _app

OGGI = date(2026, 11, 19)
DECRETO = {"documento_id": "DEC", "documento": "Decreto di fissazione udienza.pdf", "brano": "FISSA", "data": "09/10/2026"}


def _conclusione(codice, cosa, scadenza, onerato="noi"):
    return {"codice": codice, "cosa": cosa, "stato": "da_fare", "onerato_codice": onerato, "letto": DECRETO,
            "norme": [{"norma": "art. 415, commi 4–6, c.p.c."}],
            "termine": {"scadenza_iso": scadenza, "natura": "ordinatorio", "scaduto": False}, "dubbi": []}


LETTURA = {"ragionamento": {
    "impronta": "impronta-modello",
    "fase": {"codice": "udienza_fissata"},
    "conclusioni": [
        _conclusione("notifica_ricorso_decreto_415", "Notificare alla controparte il ricorso con il decreto", "2027-01-08"),
        _conclusione("costituzione_convenuto", "Costituzione del convenuto", "2027-01-29", onerato="controparte"),
    ],
    "udienze": [{"data": "09/02/2027", "ora": "", "modalita": "sostituita da note scritte (art. 127-ter c.p.c.)",
                 "documento": "Decreto di fissazione udienza.pdf", "documento_id": "DEC"}],
}, "prossimi_passi": [{"azione": "Notificare alla controparte il ricorso con il decreto"}]}


@pytest.fixture()
def studio(tmp_path):
    app = _app(tmp_path)
    app.config["STUDIO_AVVOCATO"] = "Mario Rossi"
    with app.app_context():
        fascicolo = app.extensions["core_runtime"]["get_fascicoli"]().nuovo(
            "Gialli / Ministero", TipoFascicolo.CIVILE, nome_cliente="Anna Gialli", tribunale="Tribunale di Vicenza",
            numero_rg="1571", anno_rg=2026, controparte="Ministero dell'Istruzione e del Merito")
    return app, fascicolo.id


def test_ripara_scadenziario_e_agenda_e_registra_il_motivo(studio):
    from pct.scadenziario import StatoTermine, TipoTermine

    app, fid = studio
    with app.test_request_context("/"):
        from web.helpers import get_agenda, get_scadenziario
        from web.services.catena_guardiano_runtime import controlla_fascicolo, payload_fascicolo

        scadenziario = get_scadenziario()
        proposta = scadenziario.nuova("Costituzione del convenuto con memoria difensiva", TipoTermine.ADEMPIMENTO,
                                      "2027-01-29", id_fascicolo=fid, note="PEC_TERMINE_PROPOSTO:x:LAV_416_COSTITUZIONE")
        scadenziario.aggiorna(proposta.id, stato=StatoTermine.BOZZA)
        esito = controlla_fascicolo(fid, origine="collaudo", lettura=LETTURA, oggi=OGGI)
        codici = sorted(v["codice"] for v in esito["incoerenze"])
        assert codici == ["termine_certo_senza_scadenza", "termine_della_controparte", "udienza_non_in_agenda"], esito
        assert all(v["esito_riparazione"].startswith("riparata") for v in esito["incoerenze"]), esito

        righe = {s.titolo: s for s in get_scadenziario().tutte(id_fascicolo=fid, solo_aperte=False)}
        assert "Notificare alla controparte il ricorso con il decreto" in righe, (list(righe), esito)
        nuova = righe["Notificare alla controparte il ricorso con il decreto"]
        assert str(nuova.data_scadenza)[:10] == "2027-01-08" and nuova.stato == StatoTermine.APERTO
        assert "RAGIONAMENTO:notifica_ricorso_decreto_415" in nuova.note and "art. 415" in nuova.note
        assert righe["Costituzione del convenuto con memoria difensiva"].stato == StatoTermine.ANNULLATO
        (udienza,) = [a for a in get_agenda().tutti() if a.id_fascicolo == fid]
        assert udienza.data_ora.startswith("2027-02-09") and udienza.hearing_mode == "note_scritte"
        assert "Ora da confermare" in udienza.note

        # Secondo giro: nulla da riparare, le incoerenze riparate si chiudono; nessun doppione.
        secondo = controlla_fascicolo(fid, origine="collaudo", lettura=LETTURA, oggi=OGGI)
        assert secondo["incoerenze"] == []
        assert len([s for s in get_scadenziario().tutte(id_fascicolo=fid) if "RAGIONAMENTO:" in (s.note or "")]) == 1
        assert len([a for a in get_agenda().tutti() if a.id_fascicolo == fid]) == 1
        payload = payload_fascicolo(fid)
        assert payload["avvisi"] == [] and len(payload["giri"]) == 2
        # Il pannello «Controllo della catena» mostra l'esito di ogni anello, anche quando tutto torna.
        assert [a["codice"] for a in payload["anelli"]] == ["letture", "termini", "passi", "economia", "quadro"]


def test_la_scadenza_dell_avvocato_non_si_tocca_e_diventa_un_avviso(studio):
    from pct.scadenziario import StatoTermine, TipoTermine

    app, fid = studio
    with app.test_request_context("/"):
        from web.helpers import get_scadenziario
        from web.services.catena_guardiano_runtime import controlla_fascicolo, payload_fascicolo

        scadenziario = get_scadenziario()
        mia = scadenziario.nuova("Costituzione del convenuto", TipoTermine.ADEMPIMENTO, "2027-01-29", id_fascicolo=fid,
                                 note="la tengo io", id_utente_responsabile="avv1")
        lettura = {**LETTURA, "ragionamento": {**LETTURA["ragionamento"], "udienze": [],
                                               "conclusioni": LETTURA["ragionamento"]["conclusioni"][1:]}, "prossimi_passi": []}
        esito = controlla_fascicolo(fid, origine="collaudo", lettura=lettura, oggi=OGGI)
        assert [(v["codice"], v["riparazione"]) for v in esito["incoerenze"]] == [("termine_della_controparte", "")]
        riletta = get_scadenziario().get(mia.id)
        assert riletta.stato == StatoTermine.APERTO and riletta.note == "la tengo io"
        payload = payload_fascicolo(fid)
        (avviso,) = payload["avvisi"]
        assert "termine della controparte" in avviso["descrizione"] and "resta com'è" in avviso["perche"]
        assert avviso["anello"] == "termini"
        esiti = {a["codice"]: a["esito"] for a in payload["anelli"]}
        assert esiti["termini"] == "da_verificare" and esiti["passi"] != "da_verificare", esiti


def test_api_del_guardiano(studio):
    app, fid = studio
    client = app.test_client()
    risposta = client.get(f"/api/v1/ui/fascicoli/{fid}/guardiano-catena", headers={"X-API-Key": "react-test-key"})
    assert risposta.status_code == 200 and risposta.get_json()["stato"] == "mai_controllato"
    assert {a["esito"] for a in risposta.get_json()["anelli"]} == {"non_controllato"}
    assert client.get("/api/v1/ui/fascicoli/NONCE/guardiano-catena", headers={"X-API-Key": "react-test-key"}).status_code == 404
    studio_intero = client.get("/api/v1/ui/guardiano-catena", headers={"X-API-Key": "react-test-key"}).get_json()
    assert studio_intero["ok"] and any(r["codice"] == "allineamento_scadenziario" for r in studio_intero["mappa"])
    assert client.get(f"/api/v1/ui/fascicoli/{fid}/guardiano-catena").status_code == 401


def test_proposta_certa_confermata_e_doppione_scartato(studio):
    """Due proposte dello stesso termine (PEC e obbligo di notifica): una diventa la scadenza, l'altra si scarta."""
    from pct.scadenziario import StatoTermine, TipoTermine

    app, fid = studio
    with app.test_request_context("/"):
        from web.helpers import get_scadenziario
        from web.services.catena_guardiano_runtime import controlla_fascicolo

        ids = []
        for nota in ("PEC_TERMINE_PROPOSTO:x:LAV_415_NOTIFICA_TRENTA_GIORNI", "Obbligo di notifica letto dal documento"):
            proposta = get_scadenziario().nuova("Notificare ricorso e decreto di fissazione dell'udienza", TipoTermine.NOTIFICA,
                                                "2027-01-08", id_fascicolo=fid, note=nota)
            get_scadenziario().aggiorna(proposta.id, stato=StatoTermine.BOZZA)
            ids.append(proposta.id)
        lettura = {**LETTURA, "ragionamento": {**LETTURA["ragionamento"], "udienze": [],
                                               "conclusioni": LETTURA["ragionamento"]["conclusioni"][:1]}}
        esito = controlla_fascicolo(fid, origine="collaudo", lettura=lettura, oggi=OGGI)
        assert [(v["codice"], v["esito_riparazione"][:8]) for v in esito["incoerenze"]] == [("termine_certo_in_bozza", "riparata")]
        stati = sorted(str(get_scadenziario().get(i).stato.value) for i in ids)
        assert stati == ["ANNULLATO", "APERTO"], stati
        assert controlla_fascicolo(fid, origine="collaudo", lettura=lettura, oggi=OGGI)["incoerenze"] == []


def test_catalogo_aggiornato_rinfresca_il_ciclo_senza_rileggere_fonti_valide(tmp_path, monkeypatch):
    """Una decisione di catalogo successiva alla lettura chiude l'avviso attraverso la coda reale."""
    from datetime import UTC, datetime, timedelta

    import pct.registro_letture.repository as archivio
    from tests.test_archivio_letture_runtime import _fascicolo, _seed
    from web.services.archivio_letture_runtime import leggi_fascicolo
    from web.services.catena_guardiano_raccolta import catalogo_dopo_letture
    from web.services.catena_guardiano_runtime import _riconvalida_ciclo
    from web.services.document_intelligence_runtime import (
        build_document_ai_service, document_ai_tenant_id, override_document_catalog_assignment,
    )
    from web.services.registro_letture_runtime import registro_corrente, tenant_corrente

    app = _app(tmp_path)
    fid, did, _ = _seed(app)
    adesso = datetime.now(UTC)
    monkeypatch.setattr(archivio, "_adesso", lambda: (adesso - timedelta(days=1)).isoformat())
    with app.test_request_context("/"):
        registro, tenant = registro_corrente(), tenant_corrente()
        leggi_fascicolo(_fascicolo(app, fid), registro=registro)
        from pct.document_intelligence.models import DocumentCatalogAssignment

        repository = build_document_ai_service().repository
        repository.save_catalog_assignment(DocumentCatalogAssignment(
            id="catalogo-collaudo", tenant_id=document_ai_tenant_id(), fascicolo_id=fid, document_id=did,
            document_ai_id=None, document_version_id=None, document_sha256="", profile_id=None,
            legal_area="civile", legal_branch=None, legal_subfamily=None, jurisdiction="ordinaria", rite=None,
            proceeding_phase=None, document_nature="provvedimento", document_label="Decreto di fissazione udienza",
            document_section="provvedimenti", deposit_role="fuori_busta", deposit_candidate=False, status="confirmed",
            confidence=100, source_state="manual_override", resolver_version="collaudo", rule_set_id=None,
            reason="Provvedimento del fascicolo", metadata={"filename": "decreto.pdf"},
            created_at=adesso.isoformat(), updated_at=adesso.isoformat(),
        ))
        voce = repository.get_catalog_assignment(document_ai_tenant_id(), fid, did)
        assert voce is not None
        override_document_catalog_assignment(
            fid, did, document_label=voce.document_label, document_section=voce.document_section,
            document_nature=voce.document_nature, deposit_role=voce.deposit_role,
            deposit_candidate=voce.deposit_candidate, note="Classificazione confermata dopo la lettura",
            user_context={"user_id": "collaudo"},
        )
        assert catalogo_dopo_letture(fid)
        monkeypatch.setattr(archivio, "_adesso", lambda: (adesso + timedelta(days=1)).isoformat())
        _riconvalida_ciclo({"fascicolo_id": fid}, None)
        evento = registro.reclama_evento(tenant, fid, "collaudo-catalogo")
        assert evento is not None
        esito = leggi_fascicolo(_fascicolo(app, fid), registro=registro, forza=bool(evento.get("forza")))
        assert esito["documenti"]["letti"] == 0
        assert catalogo_dopo_letture(fid) == []
        assert leggi_fascicolo(_fascicolo(app, fid), registro=registro)["fermo"]
