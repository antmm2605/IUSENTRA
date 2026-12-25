"""Atti del portale già acquisiti nel fascicolo React (25/12/2026).

Difetto trovato nel collaudo: nella pagina «Deposito» del fascicolo lo stesso atto del portale compariva
due volte, una come «acquisisci il file» anche dopo l'acquisizione e una come «File acquisito» anche
quando non era stato acquisito. Una busta telematica è un archivio con nomi di file univoci
(D.M. 44/2011 art. 14, Specifiche tecniche DGSIA): nello stesso deposito lo stesso nome è lo stesso file.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from pct.auth import GestioneUtenti, RuoloUtente
from pct.fascicoli import GestioneFascicoli, TipoDocumento, TipoFascicolo
from tests.test_polisweb import _cfg_web
from web.app import create_app

RADICE = Path(__file__).resolve().parents[1]
PEC_CANCELLERIA = "cancelleria@tribunale.giustiziapec.it"


def _riga_portale(id_documento: str, nome: str) -> dict:
    return {
        "id_documento": id_documento,
        "nome": nome,
        "tipo": "PROVVEDIMENTO",
        "data_deposito": "2026-03-30",
        "mittente": PEC_CANCELLERIA,
        "dimensione_bytes": 16000,
        "disponibile": True,
        "id_deposito": "BUSTA-PST-606",
        "tipo_atto": "Sentenza",
    }


@pytest.fixture()
def studio(tmp_path):
    cfg = _cfg_web(tmp_path)
    GestioneUtenti(db_path=cfg["AUTH_DB"], audit_path=cfg["AUDIT_DB"], secret_key="test").crea(
        username="avvocato", password="Avv12345!", ruolo=RuoloUtente.AVVOCATO, email="avvocato@example.com",
    )
    fascicoli = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"], documents_dir=cfg["FASCICOLI_DOCS"], archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo = fascicoli.nuovo(
        titolo="RG 606/2025", tipo=TipoFascicolo.CIVILE, tribunale="Tribunale di Palmi", numero_rg="606", anno_rg=2025,
    )
    deposito = fascicoli.sincronizza_deposito_portale(
        fascicolo.id,
        fonte="PolisWeb / PST",
        id_deposito_esterno="BUSTA-PST-606",
        tipo_atto="Sentenza",
        data_deposito="2026-03-30",
        mittente=PEC_CANCELLERIA,
        documenti_portale=[_riga_portale("DOC-606", "Sentenza definitiva.pdf")],
        registrato_da="admin",
        servizio_portale="DocumentiFascicolo",
    )
    return cfg, fascicoli, fascicolo, deposito


def _leggi(cfg, fascicolo_id: str) -> tuple[list[dict], list[dict]]:
    app = create_app(cfg)
    with app.test_client() as client:
        client.post("/login", data={"username": "avvocato", "password": "Avv12345!"}, follow_redirects=True)
        depositi = client.get(f"/api/v1/ui/fascicoli/{fascicolo_id}/depositi").get_json()["deposits"]
        documenti = client.get(f"/api/v1/ui/fascicoli/{fascicolo_id}/documenti").get_json()["documents"]
    return depositi, documenti


def _da_acquisire(documenti: list[dict]) -> list[str]:
    return [doc["name"] for doc in documenti if doc["id"].startswith("portale-")]


def test_atto_acquisito_con_identificativo_risulta_acquisito(studio):
    cfg, fascicoli, fascicolo, deposito = studio
    locale = fascicoli.aggiungi_documento(
        fascicolo.id, "Sentenza definitiva.pdf", TipoDocumento.SENTENZA, b"sentenza", id_deposito_pct=deposito.id,
        caricato_da="avvocato", id_documento_portale="DOC-606",
    )

    depositi, documenti = _leggi(cfg, fascicolo.id)

    atto = depositi[0]["portalDocuments"][0]
    assert atto["imported"] is True and atto["localDocumentId"] == locale.id
    assert _da_acquisire(documenti) == []
    assert [doc["fromPortal"] for doc in documenti] == [True]


def test_stesso_nome_nella_stessa_busta_e_lo_stesso_file(studio):
    cfg, fascicoli, fascicolo, deposito = studio
    locale = fascicoli.aggiungi_documento(
        fascicolo.id, "Sentenza definitiva.pdf", TipoDocumento.SENTENZA, b"sentenza", id_deposito_pct=deposito.id,
        caricato_da="avvocato",
    )

    depositi, documenti = _leggi(cfg, fascicolo.id)

    atto = depositi[0]["portalDocuments"][0]
    assert atto["imported"] is True and atto["localDocumentId"] == locale.id
    assert _da_acquisire(documenti) == []


def test_atto_identificato_con_il_nome_di_un_altro_resta_da_acquisire(studio):
    """Regola del 03/12/2026: fuori dalla busta il nome da solo non basta per un atto identificato."""
    cfg, fascicoli, fascicolo, _deposito = studio
    fascicoli.aggiungi_documento(
        fascicolo.id, "Sentenza definitiva.pdf", TipoDocumento.SENTENZA, b"altra sentenza", caricato_da="avvocato",
        id_documento_portale="DOC-ALTRO",
    )

    depositi, documenti = _leggi(cfg, fascicolo.id)

    atto = depositi[0]["portalDocuments"][0]
    assert atto["imported"] is False and atto["localDocumentId"] == ""
    assert _da_acquisire(documenti) == ["Sentenza definitiva.pdf"]


def test_atto_non_acquisito_resta_solo_da_acquisire(studio):
    cfg, _fascicoli, fascicolo, _deposito = studio

    depositi, documenti = _leggi(cfg, fascicolo.id)

    assert depositi[0]["portalDocuments"][0]["imported"] is False
    assert _da_acquisire(documenti) == ["Sentenza definitiva.pdf"]
    # La riga «da acquisire» non è un documento del fascicolo arrivato dal portale.
    assert [doc["fromPortal"] for doc in documenti] == [False]


def test_documento_caricato_dallo_studio_non_e_del_portale(studio):
    cfg, fascicoli, fascicolo, _deposito = studio
    fascicoli.aggiungi_documento(
        fascicolo.id, "Comparsa di costituzione.pdf", TipoDocumento.ATTO_GIUDIZIARIO, b"comparsa", caricato_da="avvocato",
    )

    _depositi, documenti = _leggi(cfg, fascicolo.id)

    comparsa = next(doc for doc in documenti if doc["name"] == "Comparsa di costituzione.pdf")
    assert comparsa["fromPortal"] is False


def test_pagina_deposito_mostra_ogni_atto_del_portale_una_volta():
    sorgente = (RADICE / "frontend" / "src" / "components" / "FascicoloDepositoPage.tsx").read_text(encoding="utf-8")
    inizio = sorgente.index("function buildPortalCatalogRows(")
    funzione = sorgente[inizio:sorgente.index("\n}\n", inizio)]
    assert "doc.localDocumentId" in funzione
    assert "data.documents.filter((doc) => doc.fromPortal && !acquisiti.has(doc.id))" in funzione
    assert "isPortalAcquiredDocument" not in funzione


def test_archivio_sql_dello_studio_riconosce_l_atto_acquisito(tmp_path):
    """Come in produzione: archivio SQL dello studio e sezione dei depositi caricata a parte."""
    from tests.test_react_shell import _app, _prepara_schema_documentale
    from web.helpers import get_fascicoli

    app = _app(tmp_path)
    _prepara_schema_documentale(app)
    with app.app_context():
        fascicoli = get_fascicoli()
        fascicolo = fascicoli.nuovo(
            titolo="RG 606/2025", tipo=TipoFascicolo.CIVILE, tribunale="Tribunale di Palmi", numero_rg="606", anno_rg=2025,
        )
        deposito = fascicoli.sincronizza_deposito_portale(
            fascicolo.id, fonte="PolisWeb / PST", id_deposito_esterno="BUSTA-PST-606", tipo_atto="Sentenza",
            data_deposito="2026-03-30", mittente=PEC_CANCELLERIA,
            documenti_portale=[_riga_portale("DOC-606", "Sentenza definitiva.pdf")],
            registrato_da="admin", servizio_portale="DocumentiFascicolo",
        )
        locale = fascicoli.aggiungi_documento(
            fascicolo.id, "Sentenza definitiva.pdf", TipoDocumento.SENTENZA, b"sentenza", id_deposito_pct=deposito.id,
            caricato_da="avvocato", id_documento_portale="DOC-606", fonte_documento="PORTALE_TELEMATICO",
        )

    with app.test_client() as client:
        intestazioni = {"X-API-Key": "react-test-key"}
        depositi = client.get(f"/api/v1/ui/fascicoli/{fascicolo.id}/depositi", headers=intestazioni).get_json()["deposits"]
        documenti = client.get(f"/api/v1/ui/fascicoli/{fascicolo.id}/documenti", headers=intestazioni).get_json()["documents"]

    atto = depositi[0]["portalDocuments"][0]
    assert atto["imported"] is True and atto["localDocumentId"] == locale.id
    assert _da_acquisire(documenti) == []
    assert [doc["fromPortal"] for doc in documenti] == [True]
