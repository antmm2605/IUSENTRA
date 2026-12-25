from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pct.clienti import GestioneClienti
from pct.fascicoli import (
    EsitoAttivita,
    GestioneFascicoli,
    StatoFascicolo,
    TipoAttivita,
    TipoDocumento,
    TipoFascicolo,
)
from pct.config_studio import ConfigPEC, GestioneConfigStudio
from pct.polisWeb import (
    ClientPolisWeb,
    ClientPolisWebDemo,
    FascicoloPolisWeb,
    _matches_parte_filters,
    _pst_namespace_qbuilder,
    chiave_esterna_fascicolo_polisweb,
)
from pct.pec_pipeline import PecAuditRepository
from pct.scadenziario import GestioneScadenziario
from pct.soggetti import GestioneSoggetti
from pct.telematico_workflow import TelematicoWorkflowRepository


def _client() -> ClientPolisWeb:
    return ClientPolisWeb(
        cert_pem_path="cert.pem",
        key_pem_path="key.pem",
        codice_fiscale_avvocato="MNTRRT64L01L063H",
    )


def _cfg_web(tmp_path: Path) -> dict:
    os.makedirs(str(tmp_path / "backup"), exist_ok=True)
    return {
        "TESTING": True,
        "MULTI_TENANT": False,
        "STORAGE_MODE_DEFAULT": "json",
        "AUTH_DB": str(tmp_path / "utenti.json"),
        "AUDIT_DB": str(tmp_path / "audit.json"),
        "CLIENTI_DB": str(tmp_path / "clienti.json"),
        "CONDIVISIONI_DB": str(tmp_path / "condivisioni.json"),
        "FASCICOLI_DB": str(tmp_path / "fascicoli.json"),
        "FASCICOLI_DOCS": str(tmp_path / "docs"),
        "FASCICOLI_ARCH": str(tmp_path / "arch"),
        "AGENDA_DB": str(tmp_path / "agenda.json"),
        "SCADENZIARIO_DB": str(tmp_path / "scadenze.json"),
        "MESSAGGI_DB": str(tmp_path / "messaggi.json"),
        "BACKUP_DIR": str(tmp_path / "backup"),
        "SEARCH_INDEX": str(tmp_path / "search.db"),
        "SOGGETTI_DB": str(tmp_path / "soggetti.json"),
        "SOGGETTI_PARTI_DB": str(tmp_path / "parti.json"),
        "PST_IMPORT_DIR": str(tmp_path / "pst_import"),
        "TELEMATICO_DB": str(tmp_path / "telematico" / "workflow.db"),
    }


def _assert_react_shell(response) -> str:
    body = response.data.decode("utf-8")
    assert response.status_code == 200
    assert '<html lang="it" class="react-shell-document">' in body
    assert 'id="root"' in body
    return body


def test_polisweb_qbuilder_namespace_sicid():
    base = "https://ext.processotelematico.giustizia.it/pda/pycons/GLRC/JPW_SICID"
    assert _pst_namespace_qbuilder(base) == "urn:CONS-SICC-BE"


def test_polisweb_qbuilder_namespace_cassazione_alias_e_catalogo():
    assert _pst_namespace_qbuilder("https://ext.processotelematico.giustizia.it/pda/pycons/GLCC/JPW_CASS") == "urn:CONS-CASSCI"
    assert _pst_namespace_qbuilder("https://ext.processotelematico.giustizia.it/pda/pycons/GLCC/JPW_CASSCI") == "urn:CONS-CASSCI"
    assert _pst_namespace_qbuilder("https://ext.processotelematico.giustizia.it/pda/pycons/GLCC/JPW_CASSPE") == "urn:CONS-CASSPE"
    assert _pst_namespace_qbuilder("https://ext.processotelematico.giustizia.it/pda/pycons/UNMI/JPW_UNEP") == "urn:CONS-UNEP"


def test_polisweb_costruisce_body_qbuilder_ricerca_per_tipo():
    client = _client()
    base = "https://ext.processotelematico.giustizia.it/pda/pycons/GLRC/JPW_SICID"

    xml = client._soap_ricerca_fascicoli_qbuilder(
        base,
        "0800570094",
        "1025",
        2024,
        None,
        None,
    )

    assert 'InvocationDomain name="JPW" role="AVV" group="0800570094"' in xml
    assert '<execute xmlns="urn:CONS-SICC-BE">' in xml
    assert "<name>RicercaInformazioniFascicoloPerTipo</name>" in xml
    assert '<value name="tipo" type="string">RGN</value>' in xml
    assert '<value name="anno" type="string">2024</value>' in xml
    assert '<value name="numero" type="integer">1025</value>' in xml
    assert 'name="subProc"' not in xml
    assert 'name="annoRuolo"' not in xml
    assert 'name="numeroRuolo"' not in xml
    assert 'name="subpro"' not in xml


def test_polisweb_qbuilder_documenti_e_profilo_usano_parametri_pst_live():
    client = _client()
    base = "https://ext.processotelematico.giustizia.it/pda/pycons/GLRC/JPW_SICID"
    fascicolo = FascicoloPolisWeb(
        numero_rg="1025",
        anno_rg=2024,
        ruolo="CIVILE_COGNIZIONE",
        stato="PENDENTE",
        oggetto="Vendita di cose immobili",
    )

    documenti_xml = client._soap_documenti_qbuilder(base, "0800570094", "1025", 2024)
    profilo_xml = client._soap_profilo_fascicolo_qbuilder(base, "0800570094", fascicolo)

    for xml in (documenti_xml, profilo_xml):
        assert '<value name="anno" type="string">2024</value>' in xml
        assert '<value name="numero" type="integer">1025</value>' in xml
        assert '<value name="idRuoloJPW" type="string">AVV</value>' in xml
        assert '<value name="registro" type="string">CC</value>' in xml
        assert 'name="subProc"' not in xml
        assert 'name="annoRuolo"' not in xml
        assert 'name="numeroRuolo"' not in xml
        assert 'name="subpro"' not in xml
    assert '<value name="fascPrecedente" type="boolean">0</value>' in profilo_xml
    # ProfiloFascicolo deve richiedere anche le scadenze: il presidio non può
    # dichiarare assenza di termini se il PST non è stato interrogato per essi.
    assert '<value name="scadTermini" type="boolean">1</value>' in profilo_xml


def test_api_portale_acquisizione_analyze_usa_alias_fascicolo_locale_per_update(tmp_path: Path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    utenti = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    utenti.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )
    fascicoli = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo = fascicoli.nuovo(
        titolo="RG 1025/2024",
        tipo=TipoFascicolo.CIVILE,
        tribunale="Tribunale di Palmi",
        numero_rg="1025",
        anno_rg=2024,
        oggetto="Vendita di cose immobili",
    )

    app = create_app(cfg)
    with app.test_client() as client:
        client.post("/login", data={"username": "avvocato", "password": "Avv12345!"})
        response = client.post(
            "/api/portali/pst/acquisizione/analyze",
            json={
                "fascicolo_locale_id": fascicolo.id,
                "selection": {
                    "numero": "1025",
                    "anno": 2024,
                    "ufficio_codice": "0800570094",
                    "ufficio_nome": "Tribunale di Palmi",
                    "parti": ["Montagnese"],
                    "payload": {
                        "numero_rg": "1025",
                        "anno_rg": 2024,
                        "codice_ufficio": "0800570094",
                        "nome_ufficio": "Tribunale di Palmi",
                    },
                },
                "preview": {
                    "identity": {
                        "numero": "1025",
                        "anno": 2024,
                        "ufficio_nome": "Tribunale di Palmi",
                    },
                    "parti": ["Montagnese"],
                    "documenti": [],
                    "counts": {"parti": 1, "documenti": 0, "depositi": 0},
                },
                "options": {
                    "importa_parti": False,
                    "importa_documenti": False,
                    "importa_eventi": False,
                    "importa_udienze": False,
                    "importa_scadenze": False,
                },
                "mapping": {"mode": "create_new"},
            },
        )

    data = response.get_json()
    assert response.status_code == 200
    assert data["ok"] is True
    assert data["analysis"]["resolved_mode"] == "update_existing"
    assert data["analysis"]["auto_target_fascicolo_id"] == fascicolo.id
    assert all(
        item.get("label") != "Pratica locale non selezionata"
        for item in data["analysis"]["blockers"]
    )


def test_api_portale_acquisizione_analyze_usa_documento_fonte_se_udienza_non_esposta(tmp_path: Path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    utenti = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    utenti.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    documento_fonte = {
        "id_documento": "32899061",
        "nome": "FissazioneTermineNoteSostituzioneUdienza_32899061.pdf",
        "tipo": "FissazioneTermineNoteSostituzioneUdienza",
        "tipo_atto": "FissazioneTermineNoteSostituzioneUdienza",
        "data_deposito": "2025-11-05",
        "disponibile": True,
    }

    app = create_app(cfg)
    with app.test_client() as client:
        client.post("/login", data={"username": "avvocato", "password": "Avv12345!"})
        response = client.post(
            "/api/portali/pst/acquisizione/analyze",
            json={
                "selection": {
                    "numero": "3441",
                    "anno": 2025,
                    "ufficio_codice": "0800570094",
                    "ufficio_nome": "Tribunale di Palmi",
                    "procedimento": "RITO LAVORO 1 GRADO",
                    "oggetto": "Retribuzione",
                    "parti": ["Montagnese"],
                    "payload": {
                        "numero_rg": "3441",
                        "anno_rg": 2025,
                        "codice_ufficio": "0800570094",
                        "nome_ufficio": "Tribunale di Palmi",
                    },
                },
                "preview": {
                    "identity": {
                        "numero": "3441",
                        "anno": 2025,
                        "ufficio_nome": "Tribunale di Palmi",
                        "procedimento": "RITO LAVORO 1 GRADO",
                        "data_udienza": "",
                    },
                    "parti": ["Montagnese"],
                    "documenti": [documento_fonte],
                    "counts": {"parti": 1, "documenti": 1, "depositi": 1, "udienze": 0},
                },
                "options": {
                    "importa_parti": True,
                    "importa_documenti": True,
                    "importa_eventi": True,
                    "importa_udienze": True,
                    "importa_scadenze": True,
                },
                "mapping": {"mode": "create_new"},
            },
        )

    data = response.get_json()
    assert response.status_code == 200
    assert data["ok"] is True
    warnings = data["analysis"]["warnings"]
    warning = next(item for item in warnings if item["label"] == "Scadenza da documento fonte")
    assert "FissazioneTermineNoteSostituzioneUdienza_32899061.pdf" in warning["detail"]
    assert warning["documenti"][0]["id_documento"] == "32899061"
    assert all(item.get("label") != "Nessuna udienza importabile" for item in warnings)


def test_api_portale_acquisizione_analyze_preferisce_udienza_strutturata_al_documento_fonte(tmp_path: Path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    utenti = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    utenti.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    app = create_app(cfg)
    with app.test_client() as client:
        client.post("/login", data={"username": "avvocato", "password": "Avv12345!"})
        response = client.post(
            "/api/portali/pst/acquisizione/analyze",
            json={
                "selection": {
                    "numero": "3441",
                    "anno": 2025,
                    "ufficio_codice": "0800570094",
                    "ufficio_nome": "Tribunale di Palmi",
                    "parti": ["Montagnese"],
                    "payload": {"numero_rg": "3441", "anno_rg": 2025},
                },
                "preview": {
                    "identity": {
                        "numero": "3441",
                        "anno": 2025,
                        "ufficio_nome": "Tribunale di Palmi",
                        "data_udienza": "2026-06-20",
                    },
                    "parti": ["Montagnese"],
                    "documenti": [
                        {
                            "id_documento": "32899061",
                            "nome": "FissazioneTermineNoteSostituzioneUdienza_32899061.pdf",
                            "tipo_atto": "FissazioneTermineNoteSostituzioneUdienza",
                        }
                    ],
                    "counts": {"parti": 1, "documenti": 1, "depositi": 1, "udienze": 1},
                },
                "options": {
                    "importa_parti": True,
                    "importa_documenti": True,
                    "importa_eventi": True,
                    "importa_udienze": True,
                    "importa_scadenze": True,
                },
                "mapping": {"mode": "create_new"},
            },
        )

    data = response.get_json()
    assert response.status_code == 200
    assert data["ok"] is True
    warnings = data["analysis"]["warnings"]
    assert all(item.get("label") != "Scadenza da documento fonte" for item in warnings)
    assert all(item.get("label") != "Nessuna udienza importabile" for item in warnings)


def test_polisweb_qbuilder_sigp_usa_registro_gdp_senza_subpro_implicito():
    client = _client()
    base = "https://ext.processotelematico.giustizia.it/pda/pycons/GLRC/JPW_SIGP"
    fascicolo = FascicoloPolisWeb(
        numero_rg="466",
        anno_rg=2023,
        ruolo="GDP",
        stato="DEFINITO",
        oggetto="Responsabilita extracontrattuale",
    )

    ricerca_xml = client._soap_ricerca_fascicoli_qbuilder(base, "0800570152", "466", 2023, None, None)
    documenti_xml = client._soap_documenti_qbuilder(base, "0800570152", "466", 2023)
    profilo_xml = client._soap_profilo_fascicolo_qbuilder(base, "0800570152", fascicolo)

    assert '<value name="tipo" type="string">GDP</value>' in ricerca_xml
    for xml in (ricerca_xml, documenti_xml, profilo_xml):
        assert 'name="subpro"' not in xml
        assert 'name="subProc"' not in xml
    for xml in (documenti_xml, profilo_xml):
        assert '<value name="idRuoloJPW" type="string">AVV</value>' in xml
        assert '<value name="registro" type="string">GP</value>' in xml


def test_polisweb_qbuilder_siecic_esim_usa_metodo_numero_registro_e_iddfa():
    client = _client()
    base = "https://ext.processotelematico.giustizia.it/pda/pycons/GLRC/JPW_SIECIC"
    fascicolo = FascicoloPolisWeb(
        numero_rg="3441",
        anno_rg=2025,
        ruolo="ESECUZIONE_IMMOBILIARE",
        stato="PENDENTE",
        oggetto="Pignoramento immobiliare",
        tipo_registro="ESIM",
        id_dfa="DFA-ESIM-3441",
    )

    ricerca_xml = client._soap_ricerca_fascicoli_qbuilder(
        base,
        "0800570094",
        "3441",
        2025,
        None,
        None,
        registro="ESIM",
        ruolo_polisweb="CUS",
        id_dfa="DFA-ESIM-3441",
    )
    documenti_xml = client._soap_documenti_qbuilder(
        base,
        "0800570094",
        "3441",
        2025,
        registro="ESIM",
        ruolo_polisweb="CUS",
        id_dfa="DFA-ESIM-3441",
    )
    profilo_xml = client._soap_profilo_fascicolo_qbuilder(
        base,
        "0800570094",
        fascicolo,
        registro="ESIM",
        ruolo_polisweb="CUS",
        id_dfa="DFA-ESIM-3441",
    )

    assert "<name>RicercaInformazioniFascicoloPerNumero</name>" in ricerca_xml
    assert "<name>RicercaInformazioniFascicoloPerTipo</name>" not in ricerca_xml
    assert '<value name="idRuoloJPW" type="string">CUS</value>' in ricerca_xml
    assert '<value name="registro" type="string">ESIM</value>' in ricerca_xml
    assert '<value name="tipo" type="string">RNG</value>' in ricerca_xml
    assert '<value name="numero" type="integer">3441</value>' in ricerca_xml
    for xml in (documenti_xml, profilo_xml):
        assert '<value name="idRuoloJPW" type="string">CUS</value>' in xml
        assert '<value name="registro" type="string">ESIM</value>' in xml
        assert '<value name="idDfa" type="string">DFA-ESIM-3441</value>' in xml


def test_polisweb_qbuilder_sigp_ricerca_per_anno_usa_rmo():
    client = _client()
    base = "https://ext.processotelematico.giustizia.it/pda/pycons/GLRC/JPW_SIGP"

    xml = client._soap_ricerca_fascicoli_qbuilder(
        base,
        "0800570152",
        "",
        2025,
        None,
        None,
        registro="GDP",
    )

    assert "<name>RicercaInformazioniFascicoloPerRMO</name>" in xml
    assert '<value name="idUfficio" type="string">0800570152</value>' in xml
    assert 'name="numero"' not in xml


def test_polisweb_qbuilder_cassazione_penale_usa_ricorsi_penali_senza_group():
    client = _client()
    base = "https://ext.processotelematico.giustizia.it/pda/pycons/GLCC/JPW_CASSPE"

    xml = client._soap_ricerca_fascicoli_qbuilder(
        base,
        "80417740588",
        "123",
        2024,
        None,
        None,
        registro="CASSPE",
    )

    assert '<execute xmlns="urn:CONS-CASSPE">' in xml
    assert 'InvocationDomain name="JPW" role="AVV" group=""' in xml
    assert "<name>QP_Ricorsi</name>" in xml
    assert '<value name="NRGREALE" type="string">202400012300</value>' in xml


def test_polisweb_parse_qbuilder_fascicoli_xml():
    client = _client()

    xml = """<?xml version='1.0' encoding='UTF-8'?>
<SOAP-ENV:Envelope xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns:SOAP-ENV="http://schemas.xmlsoap.org/soap/envelope/" xmlns:xsd="http://www.w3.org/2001/XMLSchema">
<SOAP-ENV:Body>
<ns1:executeResponse xmlns:ns1="urn:CONS-SICC-BE"><return available="1" time="2026-03-29 18:51:21" xmlns:ns2="urn:qbuilder-types" xsi:type="ns2:rowListType"><ns2:row class="InfoFascicoloExt"><ns2:property name="IDFASCICOLO" type="string">172944</ns2:property><ns2:property name="IDUFFICIO" type="string">0800570094</ns2:property><ns2:property name="ANNORUOLO" type="long">2024</ns2:property><ns2:property name="NUMERORUOLO" type="string">00001025</ns2:property><ns2:property name="GIUDICE" type="string">GIOVANNELLA MARIA ELENA</ns2:property><ns2:property name="RUOLODESCRIZIONE" type="string">GENERALE DEGLI AFFARI CIVILI CONTENZIOSI</ns2:property><ns2:property name="STATOFASCICOLODESCRIZIONE" type="string">PROCEDIMENTO DEFINITO</ns2:property><ns2:property name="OGGETTOFASCICOLO" type="string">Vendita di cose immobili</ns2:property><ns2:subRows class="InfoParte"><ns2:row><ns2:property name="COGNOME" type="string">STILLITANO</ns2:property><ns2:property name="NOME" type="string">FRANCESCO</ns2:property><ns2:property name="CODICEFISCALEPARTE" type="string">STLFNC45E26L063X</ns2:property></ns2:row></ns2:subRows></ns2:row></return></ns1:executeResponse>
</SOAP-ENV:Body>
</SOAP-ENV:Envelope>"""

    fascicoli = client._parse_fascicoli_qbuilder_xml(xml)

    assert len(fascicoli) == 1
    assert fascicoli[0].numero_rg == "1025"
    assert fascicoli[0].anno_rg == 2024
    assert fascicoli[0].codice_ufficio == "0800570094"
    assert fascicoli[0].ruolo == "GENERALE DEGLI AFFARI CIVILI CONTENZIOSI"
    assert fascicoli[0].stato == "PROCEDIMENTO DEFINITO"
    assert fascicoli[0].parti == ["STILLITANO FRANCESCO"]
    assert getattr(fascicoli[0], "parti_dettaglio")[0]["codice_fiscale"] == "STLFNC45E26L063X"


def test_polisweb_parse_qbuilder_fascicoli_normalizza_date_e_codiceufficio():
    client = _client()

    xml = """<?xml version='1.0' encoding='UTF-8'?>
<SOAP-ENV:Envelope xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns:SOAP-ENV="http://schemas.xmlsoap.org/soap/envelope/" xmlns:xsd="http://www.w3.org/2001/XMLSchema">
<SOAP-ENV:Body>
<ns1:executeResponse xmlns:ns1="urn:CONS-SICC-BE"><return available="1" time="2026-03-29 18:51:21" xmlns:ns2="urn:qbuilder-types" xsi:type="ns2:rowListType"><ns2:row class="InfoFascicoloExt"><ns2:property name="IDFASCICOLO" type="string">172944</ns2:property><ns2:property name="CODICEUFFICIO" type="string">0800570094</ns2:property><ns2:property name="ANNORUOLO" type="long">2024</ns2:property><ns2:property name="NUMERORUOLO" type="string">00001025</ns2:property><ns2:property name="DATAISCRIZIONERUOLO" type="date">05/09/2024 00:00:00.000</ns2:property><ns2:property name="DATAPROSSIMAUDIENZA" type="date">12/12/2024 00:00:00.000</ns2:property><ns2:property name="DESCRIZIONESEZIONE" type="string">CIVILE</ns2:property></ns2:row></return></ns1:executeResponse>
</SOAP-ENV:Body>
</SOAP-ENV:Envelope>"""

    fascicoli = client._parse_fascicoli_qbuilder_xml(xml)

    assert len(fascicoli) == 1
    assert fascicoli[0].codice_ufficio == "0800570094"
    assert fascicoli[0].nome_ufficio == "Tribunale di Palmi"
    assert fascicoli[0].data_iscrizione == "2024-09-05"
    assert fascicoli[0].data_udienza == "2024-12-12"
    assert fascicoli[0].sezione == "CIVILE"


def test_polisweb_parse_qbuilder_fascicolo_preserva_registro_siecic_iddfa_e_rito():
    client = _client()

    xml = """<?xml version='1.0' encoding='UTF-8'?>
<SOAP-ENV:Envelope xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns:SOAP-ENV="http://schemas.xmlsoap.org/soap/envelope/" xmlns:xsd="http://www.w3.org/2001/XMLSchema">
<SOAP-ENV:Body>
<ns1:executeResponse xmlns:ns1="urn:CONS-SIECIC-BE"><return available="1" time="2026-03-29 18:51:21" xmlns:ns2="urn:qbuilder-types" xsi:type="ns2:rowListType"><ns2:row class="InfoFascicoloExt"><ns2:property name="IDFASCICOLO" type="string">SIECIC-172944</ns2:property><ns2:property name="IDUFFICIO" type="string">0800570094</ns2:property><ns2:property name="ANNORUOLO" type="long">2025</ns2:property><ns2:property name="NUMERORUOLO" type="string">00003441</ns2:property><ns2:property name="REGISTRO" type="string">ESIM</ns2:property><ns2:property name="REGISTODECODE" type="string">Esecuzioni immobiliari</ns2:property><ns2:property name="IDDFA" type="string">DFA-ESIM-3441</ns2:property><ns2:property name="CODRITO" type="string">ESIM</ns2:property><ns2:property name="DESCRRITO" type="string">Esecuzione immobiliare</ns2:property><ns2:property name="MATERIA" type="string">Pignoramento immobiliare</ns2:property><ns2:property name="DATAULTIMAMODIFICA" type="date">02/07/2026 09:30:00.000</ns2:property></ns2:row></return></ns1:executeResponse>
</SOAP-ENV:Body>
</SOAP-ENV:Envelope>"""

    fascicolo = client._parse_fascicoli_qbuilder_xml(
        xml,
        base_url="https://ext.processotelematico.giustizia.it/pda/pycons/GLRC/JPW_SIECIC",
    )[0]

    assert fascicolo.numero_rg == "3441"
    assert fascicolo.tipo_registro == "ESIM"
    assert fascicolo.registro_portale == "ESIM"
    assert fascicolo.id_dfa == "DFA-ESIM-3441"
    assert fascicolo.id_fascicolo == "SIECIC-172944"
    assert fascicolo.registro_decode == "Esecuzioni immobiliari"
    assert fascicolo.codice_rito == "ESIM"
    assert fascicolo.descrizione_rito == "Esecuzione immobiliare"
    assert fascicolo.materia == "Pignoramento immobiliare"
    assert fascicolo.data_ultima_modifica == "2026-07-02"


def test_polisweb_parse_qbuilder_documenti_xml():
    client = _client()

    xml = """<?xml version='1.0' encoding='UTF-8'?>
<SOAP-ENV:Envelope xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns:SOAP-ENV="http://schemas.xmlsoap.org/soap/envelope/" xmlns:xsd="http://www.w3.org/2001/XMLSchema">
<SOAP-ENV:Body>
<ns1:executeResponse xmlns:ns1="urn:CONS-SICC-BE"><return available="1" time="2026-03-29 18:52:17" xmlns:ns2="urn:qbuilder-types" xsi:type="ns2:rowListType"><ns2:row class="DocumentoFascicolo"><ns2:property name="IDUFFICIO" type="string">0800570094</ns2:property><ns2:property name="IDDOCUMENTO" type="string">33581101</ns2:property><ns2:property name="IDCAT" type="string">CAT-33581101</ns2:property><ns2:property name="IDSUBITEM" type="string">SUB-33581101</ns2:property><ns2:property name="TIPO" type="string">{http://schemi.processotelematico.giustizia.it/sicid/magistrato/Sentenza/v3}:SentenzaDefinitiva</ns2:property><ns2:property name="STATO" type="string">depositato</ns2:property><ns2:property name="AUTORE" type="string">GIOVANNELLA MARIA ELENA</ns2:property><ns2:property name="NUMERODOCUMENTO" type="string">33581101</ns2:property><ns2:property name="DATADEPOSITO" type="date">08/01/2026 18:55:28.000</ns2:property></ns2:row></return></ns1:executeResponse>
</SOAP-ENV:Body>
</SOAP-ENV:Envelope>"""

    documenti = client._parse_documenti_qbuilder_xml(xml)

    assert len(documenti) == 1
    assert documenti[0].id_documento == "33581101"
    assert documenti[0].id_cat == "CAT-33581101"
    assert documenti[0].id_sub_item == "SUB-33581101"
    assert documenti[0].tipo == "SentenzaDefinitiva"
    assert documenti[0].nome == "Documento_33581101.pdf"


def test_polisweb_parse_documenti_supporta_container_soap_annidato():
    client = _client()

    risposta = SimpleNamespace(
        return_value="ignored",
        return_=None,
        returnData=None,
        result=None,
        returnContainer=SimpleNamespace(
            documenti=SimpleNamespace(
                documento=[
                    SimpleNamespace(
                        idDocumento="DOC-001",
                        nomeFile="ricorso.pdf.p7m",
                        tipoDocumento="ATTO",
                        dataDeposito="2026-03-29",
                        mittente="avv.demo@pec.it",
                        dimensione="12000",
                        disponibile="true",
                        idDeposito="BUSTA-PST-001",
                        tipoAtto="Ricorso introduttivo",
                    ),
                    SimpleNamespace(
                        idDocumento="DOC-002",
                        nomeFile="procura.pdf.p7m",
                        tipoDocumento="ALLEGATO",
                        dataDeposito="2026-03-29",
                        mittente="avv.demo@pec.it",
                        dimensione="8000",
                        disponibile="true",
                        idDeposito="BUSTA-PST-001",
                        tipoAtto="Ricorso introduttivo",
                    ),
                ]
            )
        ),
    )
    setattr(risposta, "return", risposta.returnContainer)

    documenti = client._parse_documenti(risposta)

    assert len(documenti) == 2
    assert documenti[0].id_documento == "DOC-001"
    assert documenti[1].id_documento == "DOC-002"
    assert {doc.id_deposito for doc in documenti} == {"BUSTA-PST-001"}
    assert {doc.tipo_atto for doc in documenti} == {"Ricorso introduttivo"}


def test_polisweb_filtro_parti_qbuilder_per_cf():
    client = _client()

    xml = """<?xml version='1.0' encoding='UTF-8'?>
<SOAP-ENV:Envelope xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns:SOAP-ENV="http://schemas.xmlsoap.org/soap/envelope/" xmlns:xsd="http://www.w3.org/2001/XMLSchema">
<SOAP-ENV:Body>
<ns1:executeResponse xmlns:ns1="urn:CONS-SICC-BE"><return available="1" time="2026-03-29 18:51:21" xmlns:ns2="urn:qbuilder-types" xsi:type="ns2:rowListType"><ns2:row class="InfoFascicoloExt"><ns2:property name="IDUFFICIO" type="string">0800570094</ns2:property><ns2:property name="ANNORUOLO" type="long">2024</ns2:property><ns2:property name="NUMERORUOLO" type="string">00001025</ns2:property><ns2:subRows class="InfoParte"><ns2:row><ns2:property name="COGNOME" type="string">STILLITANO</ns2:property><ns2:property name="NOME" type="string">FRANCESCO</ns2:property><ns2:property name="CODICEFISCALEPARTE" type="string">STLFNC45E26L063X</ns2:property></ns2:row></ns2:subRows></ns2:row></return></ns1:executeResponse>
</SOAP-ENV:Body>
</SOAP-ENV:Envelope>"""

    fascicolo = client._parse_fascicoli_qbuilder_xml(xml)[0]

    assert _matches_parte_filters(fascicolo, None, "STLFNC45E26L063X")
    assert not _matches_parte_filters(fascicolo, None, "AAAAAA00A00A000A")


def test_importa_fascicolo_popola_cliente_parti_e_attivita(tmp_path):
    gestione_clienti = GestioneClienti(str(tmp_path / "clienti.json"))
    gestione_fascicoli = GestioneFascicoli(
        db_path=str(tmp_path / "fascicoli.json"),
        documents_dir=str(tmp_path / "documenti"),
        archive_dir=str(tmp_path / "archivio"),
    )
    gestione_soggetti = GestioneSoggetti(
        soggetti_path=str(tmp_path / "soggetti.json"),
        parti_path=str(tmp_path / "parti.json"),
    )

    fascicolo_pw = FascicoloPolisWeb(
        numero_rg="1025",
        anno_rg=2024,
        ruolo="CIVILE_COGNIZIONE",
        stato="PENDENTE",
        oggetto="Vendita di cose immobili",
        sezione="CIVILE",
        giudice="GIOVANNELLA MARIA ELENA",
        data_iscrizione="2026-03-29",
        data_udienza="2099-05-10",
        parti=["STILLITANO FRANCESCO", "BANCA ALFA S.P.A."],
        parti_dettaglio=[
            {
                "nome": "STILLITANO FRANCESCO",
                "tipo": "ATTORE",
                "codice_fiscale": "STLFNC45E26L063X",
                "avvocato": "",
                "cf_avvocato": "",
            },
            {
                "nome": "BANCA ALFA S.P.A.",
                "tipo": "CONVENUTO",
                "codice_fiscale": "12345678901",
                "avvocato": "",
                "cf_avvocato": "",
            },
        ],
        codice_ufficio="0800570094",
        nome_ufficio="Tribunale di Palmi",
        tipo_registro="ESIM",
        registro_portale="ESIM",
        servizio_pst="JPW_SIECIC",
        sub_procedimento="CONTENZIOSO",
        id_dfa="DFA-ESIM-3441",
        id_fascicolo="SIECIC-172944",
        ruolo_polisweb="CUS",
    )

    client = ClientPolisWebDemo()
    risultato = client.importa_fascicolo(
        fascicolo_pw=fascicolo_pw,
        gestione_fascicoli=gestione_fascicoli,
        gestione_clienti=gestione_clienti,
        gestione_soggetti=gestione_soggetti,
        avvocato_referente="admin",
    )

    assert risultato.successo is True
    fascicolo = gestione_fascicoli.get(risultato.id_fascicolo_locale)
    assert fascicolo is not None
    assert fascicolo.id_cliente
    assert fascicolo.nome_cliente == "Stillitano Francesco"
    assert fascicolo.controparte == "BANCA ALFA S.P.A."
    assert fascicolo.cf_controparte == "12345678901"
    assert fascicolo.stato == StatoFascicolo.IN_CORSO
    assert fascicolo.source == "PST"
    assert fascicolo.source_external_id == chiave_esterna_fascicolo_polisweb(fascicolo_pw)
    assert fascicolo.codice_ufficio_portale == "0800570094"
    assert fascicolo.id_fascicolo_portale == "SIECIC-172944"
    assert fascicolo.tipo_registro == "ESIM"
    assert fascicolo.registro_portale == "ESIM"
    assert fascicolo.servizio_pst == "JPW_SIECIC"
    assert fascicolo.sub_procedimento == "CONTENZIOSO"
    assert fascicolo.id_dfa == "DFA-ESIM-3441"
    assert fascicolo.ruolo_polisweb == "CUS"
    assert fascicolo.data_prima_udienza == "2099-05-10"
    assert fascicolo.data_prossima_udienza == "2099-05-10"
    assert len(fascicolo.attivita) >= 2
    assert risultato.depositi_importati >= 1
    assert risultato.documenti_importati >= 1
    assert len(fascicolo.depositi_pct) >= 1
    assert fascicolo.depositi_pct[0].stato == "IMPORTATO_DA_PST"
    assert fascicolo.depositi_pct[0].documenti_portale
    assert all(
        row["codice_ufficio_portale"] == fascicolo_pw.codice_ufficio
        for deposito in fascicolo.depositi_pct for row in deposito.documenti_portale
    )

    cliente = gestione_clienti.get(fascicolo.id_cliente)
    assert cliente is not None
    assert cliente.codice_fiscale == "STLFNC45E26L063X"
    assert any(p.numero_rg == "1025" and p.anno == 2024 for p in cliente.procedimenti)

    parti = gestione_soggetti.parti_fascicolo(fascicolo.id)
    ruoli = {parte.ruolo.value for parte, _ in parti}
    nomi = {soggetto.nome_completo for _, soggetto in parti}

    assert "ASSISTITO" not in ruoli
    assert "CONTROPARTE" in ruoli
    assert "Stillitano Francesco" not in nomi
    assert "BANCA ALFA S.P.A." in nomi


def test_importa_fascicolo_esistente_sincronizza_cliente_parti_e_attivita(tmp_path):
    gestione_clienti = GestioneClienti(str(tmp_path / "clienti.json"))
    gestione_fascicoli = GestioneFascicoli(
        db_path=str(tmp_path / "fascicoli.json"),
        documents_dir=str(tmp_path / "documenti"),
        archive_dir=str(tmp_path / "archivio"),
    )
    gestione_soggetti = GestioneSoggetti(
        soggetti_path=str(tmp_path / "soggetti.json"),
        parti_path=str(tmp_path / "parti.json"),
    )

    fascicolo_locale = gestione_fascicoli.nuovo(
        titolo="RG 1025/2024 —",
        tipo=TipoFascicolo.CIVILE,
        numero_rg="1025",
        anno_rg=2024,
        data_apertura="2026-03-29",
        note="Importato da PolisWeb il 2026-03-29",
    )

    fascicolo_pw = FascicoloPolisWeb(
        numero_rg="1025",
        anno_rg=2024,
        ruolo="CIVILE_COGNIZIONE",
        stato="PENDENTE",
        oggetto="Vendita di cose immobili",
        sezione="CIVILE",
        giudice="GIOVANNELLA MARIA ELENA",
        data_iscrizione="05/09/2024 00:00:00.000",
        data_udienza="12/12/2024 00:00:00.000",
        parti=["STILLITANO FRANCESCO", "BANCA ALFA S.P.A."],
        parti_dettaglio=[
            {
                "nome": "STILLITANO FRANCESCO",
                "tipo": "ATTORE",
                "codice_fiscale": "STLFNC45E26L063X",
            },
            {
                "nome": "BANCA ALFA S.P.A.",
                "tipo": "CONVENUTO",
                "codice_fiscale": "12345678901",
            },
        ],
        codice_ufficio="0800570094",
        nome_ufficio="Tribunale di Palmi",
        tipo_registro="ESIM",
        registro_portale="ESIM",
        servizio_pst="JPW_SIECIC",
        sub_procedimento="CONTENZIOSO",
        id_dfa="DFA-ESIM-3441",
        id_fascicolo="SIECIC-172944",
        ruolo_polisweb="CUS",
    )

    client = ClientPolisWebDemo()
    risultato = client.sincronizza_fascicolo_esistente(
        fascicolo_pw=fascicolo_pw,
        fascicolo_locale=fascicolo_locale,
        gestione_fascicoli=gestione_fascicoli,
        gestione_clienti=gestione_clienti,
        gestione_soggetti=gestione_soggetti,
        avvocato_referente="admin",
    )

    assert risultato.successo is True
    fascicolo = gestione_fascicoli.get(fascicolo_locale.id)
    assert fascicolo is not None
    assert fascicolo.id_cliente
    assert fascicolo.nome_cliente == "Stillitano Francesco"
    assert fascicolo.tribunale == "Tribunale di Palmi"
    assert len(gestione_fascicoli.tutti()) == 1
    assert fascicolo.source == "PST"
    assert fascicolo.source_external_id == chiave_esterna_fascicolo_polisweb(fascicolo_pw)
    assert fascicolo.codice_ufficio_portale == "0800570094"
    assert fascicolo.id_fascicolo_portale == "SIECIC-172944"
    assert fascicolo.tipo_registro == "ESIM"
    assert fascicolo.registro_portale == "ESIM"
    assert fascicolo.servizio_pst == "JPW_SIECIC"
    assert fascicolo.sub_procedimento == "CONTENZIOSO"
    assert fascicolo.id_dfa == "DFA-ESIM-3441"
    assert fascicolo.ruolo_polisweb == "CUS"
    assert fascicolo.data_apertura == "2024-09-05"
    assert fascicolo.data_prima_udienza == "2024-12-12"
    assert fascicolo.data_prossima_udienza == ""
    assert fascicolo.oggetto == "Vendita di cose immobili"
    assert fascicolo.controparte == "BANCA ALFA S.P.A."
    assert len(fascicolo.attivita) >= 2
    assert risultato.depositi_importati >= 1
    assert risultato.documenti_importati >= 1
    assert len(fascicolo.depositi_pct) >= 1
    assert fascicolo.depositi_pct[0].stato == "IMPORTATO_DA_PST"
    assert fascicolo.depositi_pct[0].documenti_portale
    assert all(
        row["codice_ufficio_portale"] == fascicolo_pw.codice_ufficio
        for deposito in fascicolo.depositi_pct for row in deposito.documenti_portale
    )

    soggetti = gestione_soggetti.tutti()
    nomi_soggetti = {s.nome_completo for s in soggetti}
    assert "Stillitano Francesco" not in nomi_soggetti
    assert "BANCA ALFA S.P.A." in nomi_soggetti


def test_importa_fascicolo_esistente_crea_parti_da_cliente_locale_se_pst_non_espone_parti(tmp_path):
    from pct.clienti import TipoCliente

    gestione_clienti = GestioneClienti(str(tmp_path / "clienti.json"))
    gestione_fascicoli = GestioneFascicoli(
        db_path=str(tmp_path / "fascicoli.json"),
        documents_dir=str(tmp_path / "documenti"),
        archive_dir=str(tmp_path / "archivio"),
    )
    gestione_soggetti = GestioneSoggetti(
        soggetti_path=str(tmp_path / "soggetti.json"),
        parti_path=str(tmp_path / "parti.json"),
    )

    cliente = gestione_clienti.nuovo(
        tipo=TipoCliente.PERSONA_FISICA,
        cognome="Loprete",
        nome="Domenico",
    )
    fascicolo_locale = gestione_fascicoli.nuovo(
        titolo="RG 274/2026 - Usucapione",
        tipo=TipoFascicolo.CIVILE,
        id_cliente=cliente.id,
        nome_cliente=cliente.nome_completo,
        controparte="Princi Concetta",
        cf_controparte="PRNCTT45C44L063Q",
        numero_rg="274",
        anno_rg=2026,
        tribunale="Tribunale di Palmi",
    )

    fascicolo_pw = FascicoloPolisWeb(
        numero_rg="274",
        anno_rg=2026,
        ruolo="CIVILE_COGNIZIONE",
        stato="PENDENTE",
        oggetto="Usucapione",
        data_iscrizione="2026-03-06",
        parti=[],
        parti_dettaglio=[],
        codice_ufficio="0910011",
        nome_ufficio="Tribunale di Palmi",
    )

    risultato = ClientPolisWebDemo().sincronizza_fascicolo_esistente(
        fascicolo_pw=fascicolo_pw,
        fascicolo_locale=fascicolo_locale,
        gestione_fascicoli=gestione_fascicoli,
        gestione_clienti=gestione_clienti,
        gestione_soggetti=gestione_soggetti,
        avvocato_referente="admin",
        documenti_pw=[],
    )

    assert risultato.successo is True
    parti = gestione_soggetti.parti_fascicolo(fascicolo_locale.id)
    by_name = {soggetto.nome_completo: parte.ruolo.value for parte, soggetto in parti}
    assert "Loprete Domenico" not in by_name
    assert by_name["Princi Concetta"] == "CONTROPARTE"


def test_importa_fascicolo_portale_definito_mantiene_stato_definito(tmp_path):
    gestione_clienti = GestioneClienti(str(tmp_path / "clienti.json"))
    gestione_fascicoli = GestioneFascicoli(
        db_path=str(tmp_path / "fascicoli.json"),
        documents_dir=str(tmp_path / "documenti"),
        archive_dir=str(tmp_path / "archivio"),
    )
    gestione_soggetti = GestioneSoggetti(
        soggetti_path=str(tmp_path / "soggetti.json"),
        parti_path=str(tmp_path / "parti.json"),
    )

    fascicolo_pw = FascicoloPolisWeb(
        numero_rg="1025",
        anno_rg=2024,
        ruolo="CIVILE_COGNIZIONE",
        stato="PROCEDIMENTO DEFINITO",
        oggetto="Vendita di cose immobili",
        sezione="CIVILE",
        giudice="GIOVANNELLA MARIA ELENA",
        data_iscrizione="2024-09-05",
        data_udienza="2024-12-12",
        parti=["MONTAGNESE ELISABETTA", "STILLITANO FRANCESCO"],
        parti_dettaglio=[
            {"nome": "MONTAGNESE ELISABETTA", "tipo": "ATTORE", "codice_fiscale": "MNTLBT80A41G273K"},
            {"nome": "STILLITANO FRANCESCO", "tipo": "CONVENUTO", "codice_fiscale": "STLFNC45E26L063X"},
        ],
        codice_ufficio="0800570094",
        nome_ufficio="Tribunale di Palmi",
    )

    client = ClientPolisWebDemo()
    risultato = client.importa_fascicolo(
        fascicolo_pw=fascicolo_pw,
        gestione_fascicoli=gestione_fascicoli,
        gestione_clienti=gestione_clienti,
        gestione_soggetti=gestione_soggetti,
        avvocato_referente="admin",
    )

    assert risultato.successo is True
    fascicolo = gestione_fascicoli.get(risultato.id_fascicolo_locale)
    assert fascicolo is not None
    assert fascicolo.stato == StatoFascicolo.DEFINITO


def test_importa_fascicolo_esistente_promuove_rg_ufficiale_su_fascicolo_locale(tmp_path):
    gestione_clienti = GestioneClienti(str(tmp_path / "clienti.json"))
    gestione_fascicoli = GestioneFascicoli(
        db_path=str(tmp_path / "fascicoli.json"),
        documents_dir=str(tmp_path / "documenti"),
        archive_dir=str(tmp_path / "archivio"),
    )
    gestione_soggetti = GestioneSoggetti(
        soggetti_path=str(tmp_path / "soggetti.json"),
        parti_path=str(tmp_path / "parti.json"),
    )

    fascicolo_locale = gestione_fascicoli.nuovo(
        titolo="Pratica interna da completare",
        tipo=TipoFascicolo.CIVILE,
    )
    numero_interno = fascicolo_locale.numero

    fascicolo_pw = FascicoloPolisWeb(
        numero_rg="2048",
        anno_rg=2026,
        ruolo="CIVILE_COGNIZIONE",
        stato="PENDENTE",
        oggetto="Opposizione a decreto ingiuntivo",
        sezione="CIVILE",
        giudice="GIUDICE DEMO",
        data_iscrizione="2026-03-15",
        parti=["ROSSI MARIO", "BETA S.R.L."],
        parti_dettaglio=[
            {
                "nome": "ROSSI MARIO",
                "tipo": "ATTORE",
                "codice_fiscale": "RSSMRA80A01H501U",
            },
            {
                "nome": "BETA S.R.L.",
                "tipo": "CONVENUTO",
                "codice_fiscale": "12345678901",
            },
        ],
        codice_ufficio="0800570094",
        nome_ufficio="Tribunale di Palmi",
    )

    client = ClientPolisWebDemo()
    risultato = client.sincronizza_fascicolo_esistente(
        fascicolo_pw=fascicolo_pw,
        fascicolo_locale=fascicolo_locale,
        gestione_fascicoli=gestione_fascicoli,
        gestione_clienti=gestione_clienti,
        gestione_soggetti=gestione_soggetti,
        avvocato_referente="admin",
        documenti_pw=[],
    )

    assert risultato.successo is True
    fascicolo = gestione_fascicoli.get(fascicolo_locale.id)
    assert fascicolo is not None
    assert fascicolo.numero == numero_interno
    assert fascicolo.numero_rg == "2048"
    assert fascicolo.anno_rg == 2026
    assert fascicolo.rg_completo == "RG 2048/2026"
    assert fascicolo.id_cliente
    assert fascicolo.nome_cliente == "Rossi Mario"


def test_create_app_default_soggetti_paths_follow_clienti_root(tmp_path):
    from web.app import create_app

    cfg = {
        "CLIENTI_DB": str(tmp_path / "data" / "clienti" / "anagrafica.json"),
        "FASCICOLI_DB": str(tmp_path / "data" / "fascicoli" / "fascicoli.json"),
        "FASCICOLI_DOCS": str(tmp_path / "data" / "fascicoli" / "documenti"),
        "FASCICOLI_ARCH": str(tmp_path / "data" / "fascicoli" / "archivio"),
    }
    app = create_app(cfg)

    assert app.config["SOGGETTI_DB"] == str(tmp_path / "data" / "soggetti" / "anagrafica.json")
    assert app.config["SOGGETTI_PARTI_DB"] == str(tmp_path / "data" / "soggetti" / "parti.json")


def test_route_importa_documenti_portale_salva_documenti_e_deposito(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    gestione_fascicoli = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo = gestione_fascicoli.nuovo(
        titolo="RG 1025/2024",
        tipo=TipoFascicolo.CIVILE,
        tribunale="Tribunale di Palmi",
        numero_rg="1025",
        anno_rg=2024,
    )

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.post(
            f"/fascicoli/{fascicolo.id}/documenti/importa-portale",
            data={
                "note_importazione": "fascicolo completo scaricato dal portale",
                "files": [
                    (io.BytesIO(b"sentenza definitiva"), "Sentenza definitiva.txt"),
                    (io.BytesIO(b"verbale udienza"), "Verbale udienza.txt"),
                ],
            },
            content_type="multipart/form-data",
            follow_redirects=True,
        )

    assert response.status_code == 200

    gestione_fascicoli_reload = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo_reload = gestione_fascicoli_reload.get(fascicolo.id)

    assert fascicolo_reload is not None
    assert len(fascicolo_reload.documenti) == 2
    assert len(fascicolo_reload.depositi_pct) == 1
    assert fascicolo_reload.depositi_pct[0].stato == "IMPORTATO_DA_PORTALE"
    assert fascicolo_reload.depositi_pct[0].tipo_atto == "Acquisizione documenti PolisWeb"
    assert len(fascicolo_reload.depositi_pct[0].documenti_ids) == 2
    assert not any(att.tipo.value == "CONSULTAZIONE" for att in fascicolo_reload.attivita)


def test_route_importa_documenti_portale_usa_inbox_temporanea(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    gestione_fascicoli = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo = gestione_fascicoli.nuovo(
        titolo="RG 204/2025",
        tipo=TipoFascicolo.CIVILE,
        tribunale="Tribunale di Palmi",
        numero_rg="204",
        anno_rg=2025,
    )

    staging_dir = Path(cfg["PST_IMPORT_DIR"]) / fascicolo.id
    staging_dir.mkdir(parents=True, exist_ok=True)
    (staging_dir / "Memoria 183.txt").write_bytes(b"memoria 183")

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.post(
            f"/fascicoli/{fascicolo.id}/documenti/importa-portale",
            data={"note_importazione": "import da inbox"},
            follow_redirects=True,
        )

    assert response.status_code == 200

    gestione_fascicoli_reload = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo_reload = gestione_fascicoli_reload.get(fascicolo.id)
    archivio_inbox = Path(cfg["PST_IMPORT_DIR"]) / "_importati"

    assert fascicolo_reload is not None
    assert len(fascicolo_reload.documenti) == 1
    assert fascicolo_reload.depositi_pct[0].stato == "IMPORTATO_DA_PORTALE"
    assert archivio_inbox.exists()
    assert any(path.name.startswith(fascicolo.id + "_") for path in archivio_inbox.iterdir())


def test_api_importa_documenti_portale_aggancia_file_al_deposito_ufficiale(tmp_path, monkeypatch):
    from pct.auth import GestioneUtenti, RuoloUtente
    from pct import validazione
    from web.app import create_app
    from web.services.document_crypto import decrypt_doc

    conversion_calls = {"count": 0}

    def conversion_not_allowed(*_args, **_kwargs):
        conversion_calls["count"] += 1
        raise AssertionError("Il documento ricevuto dal portale non deve essere riconvertito")

    monkeypatch.setattr(validazione, "verifica_pdfa", conversion_not_allowed)
    monkeypatch.setattr(validazione, "converti_pdfa", conversion_not_allowed)

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    gestione_fascicoli = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo = gestione_fascicoli.nuovo(
        titolo="RG 303/2025",
        tipo=TipoFascicolo.CIVILE,
        tribunale="Tribunale di Palmi",
        numero_rg="303",
        anno_rg=2025,
    )
    deposito = gestione_fascicoli.sincronizza_deposito_portale(
        fascicolo.id,
        fonte="PolisWeb / PST",
        id_deposito_esterno="BUSTA-PST-002",
        tipo_atto="Sentenza",
        data_deposito="2026-03-29",
        mittente="cancelleria@tribunale.giustiziapec.it",
        documenti_portale=[
            {
                "id_documento": "DOC-900",
                "nome": "Sentenza definitiva.pdf.p7m",
                "tipo": "PROVVEDIMENTO",
                "data_deposito": "2026-03-29",
                "mittente": "cancelleria@tribunale.giustiziapec.it",
                "dimensione_bytes": 12000,
                "disponibile": True,
                "id_deposito": "BUSTA-PST-002",
                "tipo_atto": "Sentenza",
                "id_repeatto": "ATTO-SIGP-900",
                "msg_id": "PEC-MSG-900",
            }
        ],
        registrato_da="admin",
        servizio_portale="DocumentiFascicolo",
    )

    portal_bytes = b"sentenza definitiva"
    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.post(
            f"/api/fascicoli/{fascicolo.id}/documenti/importa-portale",
            json={
                "note_importazione": "raccolta assistita",
                "files": [
                    {
                        "nome": "Sentenza definitiva.pdf",
                        "contenuto_b64": base64.b64encode(portal_bytes).decode("ascii"),
                        "origine": "C:/Users/test/Downloads/Sentenza definitiva.pdf",
                        "data_documento": "2026-03-29",
                        "id_deposito_esterno": "BUSTA-PST-002",
                        "id_deposito_pct": deposito.id,
                        "id_documento_portale": "DOC-900",
                        "id_repeatto": "ATTO-SIGP-900",
                        "msg_id": "PEC-MSG-900",
                        "tipo_atto": "Sentenza",
                    }
                ],
            },
            follow_redirects=True,
        )

    data = response.get_json()
    assert response.status_code == 200
    assert data["ok"] is True
    assert data["documenti_importati"] == 1
    assert data["depositi_agganciati"] == 1
    assert not data["lotto_generico"]

    gestione_fascicoli_reload = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo_reload = gestione_fascicoli_reload.get(fascicolo.id)
    assert fascicolo_reload is not None
    assert len(fascicolo_reload.documenti) == 1
    assert len(fascicolo_reload.depositi_pct) == 1
    assert fascicolo_reload.depositi_pct[0].documenti_ids == [fascicolo_reload.documenti[0].id]
    assert fascicolo_reload.documenti[0].id_deposito_pct == deposito.id
    assert fascicolo_reload.depositi_pct[0].servizio_portale == "DocumentiFascicolo"
    assert len(fascicolo_reload.attivita) == 0
    assert fascicolo_reload.depositi_pct[0].documenti_portale[0]["id_repeatto"] == "ATTO-SIGP-900"
    assert fascicolo_reload.depositi_pct[0].documenti_portale[0]["msg_id"] == "PEC-MSG-900"
    imported_doc = fascicolo_reload.documenti[0]
    stored_path = gestione_fascicoli_reload.percorso_documento(fascicolo.id, imported_doc.id)
    assert decrypt_doc(stored_path.read_bytes()) == portal_bytes
    assert imported_doc.hash_contenuto_sha256 == hashlib.sha256(portal_bytes).hexdigest()
    assert conversion_calls["count"] == 0


def test_api_importa_documenti_portale_puo_archiviare_albero_tecnico_originale(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    gestione_fascicoli = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo = gestione_fascicoli.nuovo(
        titolo="RG 404/2025",
        tipo=TipoFascicolo.CIVILE,
        tribunale="Tribunale di Palmi",
        numero_rg="404",
        anno_rg=2025,
    )
    deposito = gestione_fascicoli.sincronizza_deposito_portale(
        fascicolo.id,
        fonte="PolisWeb / PST",
        id_deposito_esterno="BUSTA-PST-404",
        tipo_atto="VerbaleUdienza",
        data_deposito="2026-03-29",
        mittente="cancelleria@tribunale.giustiziapec.it",
        documenti_portale=[
            {
                "id_documento": "DOC-404",
                "nome": "VerbaleUdienza_404.pdf",
                "tipo": "VERBALE",
                "data_deposito": "2026-03-29",
                "mittente": "cancelleria@tribunale.giustiziapec.it",
                "dimensione_bytes": 12000,
                "disponibile": True,
                "id_deposito": "BUSTA-PST-404",
                "tipo_atto": "VerbaleUdienza",
            }
        ],
        registrato_da="admin",
        servizio_portale="DocumentiFascicolo",
    )

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.post(
            f"/api/fascicoli/{fascicolo.id}/documenti/importa-portale",
            json={
                "note_importazione": "acquisizione completa",
                "mantieni_albero_originale": True,
                "files": [
                    {
                        "nome": "VerbaleUdienza_404.pdf",
                        "contenuto_b64": base64.b64encode(b"verbale udienza").decode("ascii"),
                        "origine": "pst:JPW_SICID:DOC-404",
                        "data_documento": "2026-03-29",
                        "id_deposito_esterno": "BUSTA-PST-404",
                        "id_deposito_pct": deposito.id,
                        "id_documento_portale": "DOC-404",
                        "tipo_atto": "VerbaleUdienza",
                    }
                ],
            },
            follow_redirects=True,
        )

    data = response.get_json()
    assert response.status_code == 200
    assert data["ok"] is True
    assert data["albero_originale_salvato"] is True

    archivio = Path(cfg["PST_IMPORT_DIR"]) / "_alberi_originali" / fascicolo.id
    assert archivio.exists()
    assert any(path.is_file() and path.name == "VerbaleUdienza_404.pdf" for path in archivio.rglob("*"))


def test_route_importa_documenti_portale_aggancia_upload_al_deposito_ufficiale(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    gestione_fascicoli = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo = gestione_fascicoli.nuovo(
        titolo="RG 404/2025",
        tipo=TipoFascicolo.CIVILE,
        tribunale="Tribunale di Palmi",
        numero_rg="404",
        anno_rg=2025,
    )
    deposito = gestione_fascicoli.sincronizza_deposito_portale(
        fascicolo.id,
        fonte="PolisWeb / PST",
        id_deposito_esterno="BUSTA-PST-404",
        tipo_atto="Sentenza",
        data_deposito="2026-03-30",
        mittente="cancelleria@tribunale.giustiziapec.it",
        documenti_portale=[
            {
                "id_documento": "DOC-404",
                "nome": "Sentenza definitiva.pdf.p7m",
                "tipo": "PROVVEDIMENTO",
                "data_deposito": "2026-03-30",
                "mittente": "cancelleria@tribunale.giustiziapec.it",
                "dimensione_bytes": 16000,
                "disponibile": True,
                "id_deposito": "BUSTA-PST-404",
                "tipo_atto": "Sentenza",
            }
        ],
        registrato_da="admin",
        servizio_portale="DocumentiFascicolo",
    )

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.post(
            f"/fascicoli/{fascicolo.id}/documenti/importa-portale",
            data={
                "note_importazione": "upload manuale dal browser ufficiale",
                "files": (io.BytesIO(b"sentenza definitiva"), "Sentenza definitiva.pdf"),
            },
            content_type="multipart/form-data",
            follow_redirects=True,
        )

    assert response.status_code == 200

    gestione_fascicoli_reload = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo_reload = gestione_fascicoli_reload.get(fascicolo.id)

    assert fascicolo_reload is not None
    assert len(fascicolo_reload.documenti) == 1
    assert len(fascicolo_reload.depositi_pct) == 1
    assert fascicolo_reload.depositi_pct[0].id == deposito.id
    assert fascicolo_reload.depositi_pct[0].documenti_ids == [fascicolo_reload.documenti[0].id]
    assert fascicolo_reload.documenti[0].id_deposito_pct == deposito.id
    assert fascicolo_reload.depositi_pct[0].servizio_portale == "DocumentiFascicolo"
    assert len(fascicolo_reload.attivita) == 0


def test_route_documenti_polisweb_consente_vista_completa_delle_buste(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.get(
            "/polisWeb/documenti?codice_ufficio=0580010&numero_rg=1025&anno_rg=2026",
            follow_redirects=True,
        )
        # La pagina Jinja delle buste non esiste più: la consultazione passa dall'acquisizione guidata React,
        # che riceve i documenti dalla sessione ufficiale (Local Signer) e li fa raggruppare dall'anteprima.
        import dataclasses

        from pct.polisWeb import crea_client

        documenti = [dataclasses.asdict(doc) for doc in crea_client(demo=True).consulta_documenti("0580010", "1025", 2026)]
        anteprima = client.post(
            "/api/portali/pst/acquisizione/preview",
            json={"selection": {"ufficio_codice": "0580010", "numero": "1025", "anno": "2026"}, "documenti": documenti},
        )

    _assert_react_shell(response)
    destinazione = urlsplit(response.history[0].headers["Location"])
    assert destinazione.path == "/portali/pst/acquisizione"
    assert parse_qs(destinazione.query) == {"ufficio_codice": ["0580010"], "numero": ["1025"], "anno": ["2026"]}
    preview = anteprima.get_json()["preview"]
    buste = {busta["id_deposito"]: len(busta["documenti"]) for busta in preview["depositi"]}
    # Vista a buste del Portale Servizi Telematici: ogni busta tiene tutti i suoi file, la più recente in testa.
    assert buste["BUSTA-DI-001"] == 5 and buste["BUSTA-MEM-004"] == 2
    assert preview["depositi"][0]["id_deposito"] == "BUSTA-MEM-004"
    assert sum(buste.values()) == len(documenti) == preview["counts"]["documenti"]


def test_route_documenti_pdp_raggruppa_buste_e_fallback_senza_id(tmp_path, monkeypatch):
    from pct.auth import GestioneUtenti, RuoloUtente
    from pct.pdp import DocumentoPDP
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    class _FakePDPClient:
        def consulta_documenti(self, codice_ufficio, numero_rg, anno_rg):
            return [
                DocumentoPDP(
                    "PDP-001",
                    "richiesta_rinvio_giudizio.pdf.p7m",
                    "RICHIESTA",
                    "2026-03-10",
                    "pm.demo@pec.it",
                    189440,
                    True,
                    "",
                    "Richiesta di rinvio a giudizio",
                ),
                DocumentoPDP(
                    "PDP-002",
                    "allegato_richiesta.pdf.p7m",
                    "ALLEGATO",
                    "2026-03-10",
                    "pm.demo@pec.it",
                    65432,
                    True,
                    "",
                    "Richiesta di rinvio a giudizio",
                ),
                DocumentoPDP(
                    "PDP-003",
                    "decreto_che_dispone_giudizio.pdf.p7m",
                    "DECRETO",
                    "2026-04-22",
                    "cancelleria.penale@pec.it",
                    95000,
                    True,
                    "BUSTA-PDP-002",
                    "Decreto che dispone il giudizio",
                ),
            ]

    import dataclasses

    # Il PDP non espone servizi ai gestionali (art. 111-bis c.p.p., D.M. 217/2023): i documenti arrivano dalla
    # sessione dell'avvocato e l'anteprima li raggruppa con la stessa regola delle buste PST.
    documenti = [
        dataclasses.asdict(doc) for doc in _FakePDPClient().consulta_documenti("0580010", "4521", 2026)
    ]

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.get(
            "/pdp/documenti?codice_ufficio=0580010&numero_rg=4521&anno_rg=2026&demo_mode=1",
            follow_redirects=True,
        )
        anteprima = client.post(
            "/api/portali/pdp/acquisizione/preview",
            json={"selection": {"ufficio_codice": "0580010", "numero": "4521", "anno": "2026"}, "documenti": documenti},
        )

    _assert_react_shell(response)
    destinazione = urlsplit(response.history[0].headers["Location"])
    assert destinazione.path == "/portali/pdp/acquisizione"
    assert parse_qs(destinazione.query) == {"ufficio_codice": ["0580010"], "numero": ["4521"], "anno": ["2026"]}
    preview = anteprima.get_json()["preview"]
    buste = {busta["id_deposito"]: [doc["nome"] for doc in busta["documenti"]] for busta in preview["depositi"]}
    # Due atti, tre file: senza identificativo di deposito la chiave è data e mittente.
    assert preview["counts"] == {**preview["counts"], "depositi": 2, "documenti": 3}
    assert buste["BUSTA-PDP-002"] == ["decreto_che_dispone_giudizio.pdf.p7m"]
    assert sorted(buste["__2026-03-10__pm.demo@pec.it"]) == ["allegato_richiesta.pdf.p7m", "richiesta_rinvio_giudizio.pdf.p7m"]


def test_route_documenti_pat_reindirizza_a_home_con_portale_ufficiale(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.get(
            "/pat/documenti?codice_ufficio=T0001&numero_ricorso=1876&anno=2026&demo_mode=1",
            follow_redirects=True,
        )
        status_response = client.get("/api/portali/pat/acquisizione/status")

    _assert_react_shell(response)
    destinazione = urlsplit(response.history[0].headers["Location"])
    assert destinazione.path == "/portali/pat/acquisizione"
    assert parse_qs(destinazione.query) == {
        "ufficio": ["T0001"],
        "ufficio_codice": ["T0001"],
        "numero": ["1876"],
        "anno": ["2026"],
    }
    status = status_response.get_json()["status"]
    assert status["portale"] == "pat"
    assert status["assistant_required"] is True
    assert status["direct_allowed"] is False


def test_dettaglio_fascicolo_mostra_cartella_import_portale(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    gestione_fascicoli = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo = gestione_fascicoli.nuovo(
        titolo="RG 1025/2024",
        tipo=TipoFascicolo.CIVILE,
        tribunale="Tribunale di Palmi",
        numero_rg="1025",
        anno_rg=2024,
    )

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        # La pagina Jinja che mostrava il percorso della cartella non esiste più: resta la inbox tecnica
        # del fascicolo (PST_IMPORT_DIR/<id>), da cui l'import porta i file ufficiali nel fascicolo.
        inbox = Path(cfg["PST_IMPORT_DIR"]) / fascicolo.id
        inbox.mkdir(parents=True)
        (inbox / "Sentenza_1025_2024.pdf").write_bytes(b"%PDF-1.4\nsentenza 1025/2024\n%%EOF")
        response = client.post(
            f"/fascicoli/{fascicolo.id}/documenti/importa-portale",
            headers={"Accept": "application/json"},
        )
        documenti = client.get(f"/api/v1/ui/fascicoli/{fascicolo.id}/documenti").get_json()["documents"]

    esito = response.get_json()
    assert response.status_code == 200 and esito["ok"] is True
    assert esito["documenti_importati"] == 1
    assert esito["redirect_url"].endswith(f"/fascicoli/{fascicolo.id}#documenti")
    importato = [doc for doc in documenti if doc["fromPortal"]]
    assert [doc["portalName"] or doc["name"] for doc in importato] == ["Sentenza_1025_2024.pdf"]
    assert not any(path.is_file() for path in inbox.rglob("*"))


def test_dettaglio_fascicolo_mostra_download_ufficiale_portale(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    gestione_fascicoli = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo = gestione_fascicoli.nuovo(
        titolo="RG 1025/2024",
        tipo=TipoFascicolo.CIVILE,
        tribunale="Tribunale di Palmi",
        numero_rg="1025",
        anno_rg=2024,
    )
    gestione_fascicoli.sincronizza_deposito_portale(
        fascicolo.id,
        fonte="PolisWeb / PST",
        id_deposito_esterno="BUSTA-PST-1025",
        tipo_atto="Sentenza",
        data_deposito="2026-03-29",
        mittente="cancelleria@tribunale.giustiziapec.it",
        documenti_portale=[
            {
                "id_documento": "DOC-1025",
                "nome": "SentenzaDefinitiva_33581101.pdf",
                "tipo": "PROVVEDIMENTO",
                "data_deposito": "2026-03-29",
                "mittente": "cancelleria@tribunale.giustiziapec.it",
                "dimensione_bytes": 12000,
                "disponibile": True,
                "id_deposito": "BUSTA-PST-1025",
                "tipo_atto": "Sentenza",
            }
        ],
        registrato_da="admin",
        servizio_portale="DocumentiFascicolo",
    )

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.get(f"/fascicoli/{fascicolo.id}", follow_redirects=True)
        react_response = client.get(f"/api/v1/ui/fascicoli/{fascicolo.id}/depositi")

    _assert_react_shell(response)
    assert react_response.status_code == 200
    react_payload = react_response.get_json()
    assert react_payload["deposits"][0]["externalId"] == "BUSTA-PST-1025"
    assert react_payload["deposits"][0]["portalDocuments"][0]["name"] == "SentenzaDefinitiva_33581101.pdf"
    assert react_payload["deposits"][0]["portalDocuments"][0]["imported"] is False
    # Lo scaricamento ufficiale è il pannello «Documenti d'ufficio» del fascicolo React: il Local Signer
    # scarica in un lotto unico la copia o l'originale scelto per ogni atto, l'import conserva l'albero tecnico.
    componenti = Path(__file__).resolve().parents[1] / "frontend" / "src" / "components"
    pagina = (componenti / "FascicoliPage.tsx").read_text(encoding="utf-8")
    pannello = (componenti / "OfficeDocumentsPanel.tsx").read_text(encoding="utf-8")
    assert "<OfficeDocumentsPanel data={data} onDone={refreshDocuments}" in pagina
    assert "localSignerJson('/pst/download-documenti-batch-job', {" in pannello
    assert "downloadableDocument(doc.raw, modes[doc.key] || 'copia')" in pannello
    assert "original_documento_portale: original," in pannello
    assert "mantieni_albero_originale: true," in pannello
    assert "serverJson('/api/portali/pst/acquisizione/import', {" in pannello
    assert "<option value=\"originale\">Originale</option>" in pannello


def test_dettaglio_fascicolo_segna_documento_portale_gia_importato(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    gestione_fascicoli = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo = gestione_fascicoli.nuovo(
        titolo="RG 606/2025",
        tipo=TipoFascicolo.CIVILE,
        tribunale="Tribunale di Palmi",
        numero_rg="606",
        anno_rg=2025,
    )
    deposito = gestione_fascicoli.sincronizza_deposito_portale(
        fascicolo.id,
        fonte="PolisWeb / PST",
        id_deposito_esterno="BUSTA-PST-606",
        tipo_atto="Sentenza",
        data_deposito="2026-03-30",
        mittente="cancelleria@tribunale.giustiziapec.it",
        documenti_portale=[
            {
                "id_documento": "DOC-606",
                "nome": "Sentenza definitiva.pdf",
                "tipo": "PROVVEDIMENTO",
                "data_deposito": "2026-03-30",
                "mittente": "cancelleria@tribunale.giustiziapec.it",
                "dimensione_bytes": 16000,
                "disponibile": True,
                "id_deposito": "BUSTA-PST-606",
                "tipo_atto": "Sentenza",
            }
        ],
        registrato_da="admin",
        servizio_portale="DocumentiFascicolo",
    )
    doc = gestione_fascicoli.aggiungi_documento(
        fascicolo.id,
        "Sentenza definitiva.pdf",
        TipoDocumento.SENTENZA,
        b"sentenza definitiva",
        id_deposito_pct=deposito.id,
        caricato_da="avvocato",
    )
    assert doc.id_deposito_pct == deposito.id

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        scheda = client.get(f"/api/v1/ui/fascicoli/{fascicolo.id}").get_json()["fascicolo"]
        depositi = client.get(f"/api/v1/ui/fascicoli/{fascicolo.id}/depositi").get_json()["deposits"]

    # Stessa busta, stesso nome: è lo stesso file (nomi univoci nella busta, D.M. 44/2011 art. 14).
    atto = depositi[0]["portalDocuments"][0]
    assert atto["imported"] is True and atto["localDocumentId"] == doc.id
    assert scheda["rg"] == "RG 606/2025"
    assert scheda["internalRef"] == fascicolo.numero


def test_lista_fascicoli_mostra_rg_come_riferimento_principale(tmp_path):
    from tests.fascicoli_list_test_support import prepare_list_catalog
    from tests.test_react_shell import _app

    app = _app(tmp_path, sql_fascicoli_list=True)
    with app.app_context():
        fascicolo = app.extensions["core_runtime"]["get_fascicoli"]().nuovo(
            titolo="RG 909/2026",
            tipo=TipoFascicolo.CIVILE,
            tribunale="Tribunale di Palmi",
            numero_rg="909",
            anno_rg=2026,
        )
    prepare_list_catalog(app)
    with app.test_client() as client:
        response = client.get("/api/v1/ui/fascicoli", headers={"X-API-Key": "react-test-key"})

    # L'elenco React (catalogo SQL) mostra il ruolo generale come riferimento e il numero interno a parte;
    # un titolo senza parti non diventa il nome del cliente.
    assert response.status_code == 200
    riga = next(item for item in response.get_json()["items"] if item["id"] == fascicolo.id)
    assert (riga["ref"], riga["rg"], riga["rgNumber"], riga["rgYear"]) == ("RG 909/2026", "RG 909/2026", 909, 2026)
    assert riga["internalRef"] == fascicolo.numero
    assert riga["client"] == "Cliente da collegare"


def test_dettaglio_fascicolo_non_mescola_documenti_portale_con_comunicazioni(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    gestione_fascicoli = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo = gestione_fascicoli.nuovo(
        titolo="RG 505/2025",
        tipo=TipoFascicolo.CIVILE,
        tribunale="Tribunale di Palmi",
        numero_rg="505",
        anno_rg=2025,
    )
    gestione_fascicoli.sincronizza_deposito_portale(
        fascicolo.id,
        fonte="PolisWeb / PST",
        id_deposito_esterno="BUSTA-PST-505",
        tipo_atto="Memoria conclusionale",
        data_deposito="2026-03-30",
        mittente="avv.rossi@pec.it",
        documenti_portale=[
            {
                "id_documento": "DOC-505",
                "nome": "memoria conclusionale.pdf.p7m",
                "tipo": "ATTO",
                "data_deposito": "2026-03-30",
                "mittente": "avv.rossi@pec.it",
                "dimensione_bytes": 18000,
                "disponibile": True,
                "id_deposito": "BUSTA-PST-505",
                "tipo_atto": "Memoria conclusionale",
            }
        ],
        registrato_da="admin",
        servizio_portale="DocumentiFascicolo",
    )

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        documenti = client.get(f"/api/v1/ui/fascicoli/{fascicolo.id}/documenti").get_json()["documents"]
        depositi = client.get(f"/api/v1/ui/fascicoli/{fascicolo.id}/depositi").get_json()["deposits"]
        attivita = client.get(f"/api/v1/ui/fascicoli/{fascicolo.id}/attivita").get_json()["activities"]

    # L'atto censito dal portale resta «da acquisire»: non è un documento del fascicolo, non è
    # un'attività processuale e non è una comunicazione di cancelleria.
    assert [(doc["name"], doc["statusLabel"], doc["fromPortal"]) for doc in documenti] == [
        ("memoria conclusionale.pdf.p7m", "Da acquisire", False),
    ]
    assert [atto["name"] for deposito in depositi for atto in deposito["portalDocuments"]] == ["memoria conclusionale.pdf.p7m"]
    assert attivita == []


def test_dettaglio_fascicolo_sezioni_collassabili(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    gestione_fascicoli = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo = gestione_fascicoli.nuovo(
        titolo="RG 606/2025",
        tipo=TipoFascicolo.CIVILE,
        tribunale="Tribunale di Palmi",
        numero_rg="606",
        anno_rg=2025,
    )
    gestione_fascicoli.sincronizza_deposito_portale(
        fascicolo.id,
        fonte="PolisWeb / PST",
        id_deposito_esterno="BUSTA-PST-606",
        tipo_atto="Comparsa conclusionale",
        data_deposito="2026-03-30",
        mittente="avv.rossi@pec.it",
        documenti_portale=[
            {
                "id_documento": "DOC-606",
                "nome": "comparsa conclusionale.pdf.p7m",
                "tipo": "ATTO",
                "data_deposito": "2026-03-30",
                "mittente": "avv.rossi@pec.it",
                "dimensione_bytes": 18000,
                "disponibile": True,
                "id_deposito": "BUSTA-PST-606",
                "tipo_atto": "Comparsa conclusionale",
            }
        ],
        registrato_da="admin",
        servizio_portale="DocumentiFascicolo",
    )

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.get(f"/fascicoli/{fascicolo.id}", follow_redirects=True)

    # Le sezioni del dettaglio React sono <details> chiusi: si aprono al clic o quando il link porta lì (#sezione).
    _assert_react_shell(response)
    pagina = (Path(__file__).resolve().parents[1] / "frontend" / "src" / "components" / "FascicoliPage.tsx").read_text(encoding="utf-8")
    assert "  defaultOpen = false,\n" in pagina
    assert "<details ref={detailsRef} id={id} open={actualOpen} className=\"iu-fas-detail-section\"" in pagina
    for sezione, apertura in (
        ("profilo", ""),
        ("documenti", "defaultOpen={activeHashSection === 'documenti'}"),
        ("attivita", "defaultOpen={activeHashSection === 'attivita' || activeHashSection === 'avanzamento'}"),
        ("udienze", "defaultOpen={activeHashSection === 'udienze'}"),
        ("comunicazioni-notifica", "defaultOpen={shouldAutoOpenCommunications}"),
        ("ricevute-cancelleria-depositi", "defaultOpen={activeHashSection === 'sezione-deposito'}"),
        ("telematico", ""),
    ):
        riga = next(line for line in pagina.splitlines() if f'<DetailSection id="{sezione}"' in line)
        assert ("defaultOpen" not in riga) if not apertura else (apertura in riga), sezione


def test_dettaglio_fascicolo_mostra_ricevute_pec_in_cancelleria(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    gestione_fascicoli = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo = gestione_fascicoli.nuovo(
        titolo="RG 707/2025",
        tipo=TipoFascicolo.CIVILE,
        tribunale="Tribunale di Palmi",
        numero_rg="707",
        anno_rg=2025,
    )
    gestione_fascicoli.aggiungi_esito_deposito(
        fascicolo.id,
        tipo_atto="Comparsa conclusionale",
        pec_destinatario="tribunale.palmi@giustiziapec.it",
        stato="ACCETTATO_CANCELLERIA",
        ricevuta_accettazione="ACC MSG 001",
        ricevuta_consegna="CONS MSG 002",
        ricevuta_controlli_automatici="CTRL OK 003",
        esito_controlli="OK",
        ricevuta_cancelleria="CANC OK 004",
        registrato_da="admin",
    )

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        depositi = client.get(f"/api/v1/ui/fascicoli/{fascicolo.id}/depositi").get_json()["deposits"]

    # Nel fascicolo React le quattro ricevute del deposito (D.M. 44/2011 art. 13; Specifiche DGSIA) sono i
    # passaggi della sezione «Accettazioni della cancelleria», senza azioni di redazione.
    deposito = depositi[0]
    assert deposito["status"] == "ACCETTATO CANCELLERIA" and deposito["tone"] == "success"
    assert deposito["actType"] == "Comparsa conclusionale"
    assert [(passo["label"], passo["done"]) for passo in deposito["receiptSteps"]] == [
        ("Accettazione PEC", True),
        ("Avvenuta consegna", True),
        ("Controlli automatici", True),
        ("Conferma deposito", True),
    ]
    assert "Prepara atto" not in json.dumps(deposito, ensure_ascii=False)


def test_dettaglio_fascicolo_mostra_email_comunicazione_cancelleria(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    gestione_fascicoli = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo = gestione_fascicoli.nuovo(
        titolo="RG 808/2025",
        tipo=TipoFascicolo.CIVILE,
        tribunale="Tribunale di Palmi",
        numero_rg="808",
        anno_rg=2025,
    )
    gestione_fascicoli.aggiungi_attivita(
        fascicolo.id,
        tipo=TipoAttivita.COMUNICAZIONE_CANCELLERIA,
        data="2026-04-09",
        titolo="PEC: ACCETTAZIONE DEPOSITO RG 808/2025",
        descrizione="Da: posta-certificata@legalmail.it",
        esito=EsitoAttivita.NON_APPLICABILE,
        email_mittente="posta-certificata@legalmail.it",
        email_oggetto="ACCETTAZIONE DEPOSITO RG 808/2025",
        email_uid_imap="IMAP-808",
        email_testo="Questo è il corpo completo della PEC di ricevuta.",
    )

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        depositi = client.get(f"/api/v1/ui/fascicoli/{fascicolo.id}/depositi").get_json()

    # La PEC di cancelleria letta dalla casella compare nel pannello «Comunicazioni» con oggetto, mittente,
    # identificativo IMAP e testo completo (web/services/fascicolo_pec_cancelleria.py).
    [pec] = depositi["cancelleriaMessages"]
    assert (pec["date"], pec["subject"], pec["sender"], pec["uid"]) == (
        "09/04/2026", "ACCETTAZIONE DEPOSITO RG 808/2025", "posta-certificata@legalmail.it", "IMAP-808",
    )
    assert pec["text"] == "Questo è il corpo completo della PEC di ricevuta."


def test_dettaglio_fascicolo_firma_usa_conversione_base64_sicura(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    gestione_fascicoli = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo = gestione_fascicoli.nuovo(
        titolo="RG 909/2025",
        tipo=TipoFascicolo.CIVILE,
        tribunale="Tribunale di Palmi",
        numero_rg="909",
        anno_rg=2025,
    )
    gestione_fascicoli.aggiungi_documento(
        fascicolo.id,
        "comparsa.pdf",
        TipoDocumento.ATTO_GIUDIZIARIO,
        b"%PDF-1.4\n%%EOF",
    )

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.get(f"/fascicoli/{fascicolo.id}", follow_redirects=True)

    # La firma dal dettaglio React converte il file a blocchi da 32 KB: con lo spread dell'intero buffer
    # un PDF di qualche MB supera la pila del browser.
    _assert_react_shell(response)
    pagina = (Path(__file__).resolve().parents[1] / "frontend" / "src" / "components" / "FascicoliPage.tsx").read_text(encoding="utf-8")
    assert "binary += String.fromCharCode(...bytes.subarray(index, index + chunkSize))" in pagina
    assert "documento: arrayBufferToBase64(sourceBuffer)," in pagina
    assert "const signedBytes = base64ToUint8Array(String(signedPayload.firmato_b64 || ''))" in pagina
    assert "String.fromCharCode(...new Uint8Array(buf))" not in pagina


def test_route_importa_polisweb_sincronizza_fascicolo_esistente(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    gestione_fascicoli = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo = gestione_fascicoli.nuovo(
        titolo="RG 1025/2024 —",
        tipo=TipoFascicolo.CIVILE,
        numero_rg="1025",
        anno_rg=2024,
        data_apertura="2026-03-29",
        note="Importato da PolisWeb il 2026-03-29",
    )

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.post(
            "/polisWeb/importa",
            data={
                "id_fasc": fascicolo.id,
                "demo_mode": "1",
                "numero_rg": "1025",
                "anno_rg": "2024",
                "ruolo": "CIVILE_COGNIZIONE",
                "stato": "PENDENTE",
                "oggetto": "Vendita di cose immobili",
                "sezione": "CIVILE",
                "giudice": "GIOVANNELLA MARIA ELENA",
                "data_iscrizione": "05/09/2024 00:00:00.000",
                "data_udienza": "12/12/2024 00:00:00.000",
                "parti_json": json.dumps(["STILLITANO FRANCESCO", "BANCA ALFA S.P.A."]),
                "parti_dettaglio_json": json.dumps(
                    [
                        {"nome": "STILLITANO FRANCESCO", "tipo": "ATTORE", "codice_fiscale": "STLFNC45E26L063X"},
                        {"nome": "BANCA ALFA S.P.A.", "tipo": "CONVENUTO", "codice_fiscale": "12345678901"},
                    ]
                ),
                "codice_ufficio": "0800570094",
                "nome_ufficio": "",
            },
            follow_redirects=True,
        )

    assert response.status_code == 200

    gestione_fascicoli_reload = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    gestione_clienti_reload = GestioneClienti(cfg["CLIENTI_DB"])
    gestione_soggetti_reload = GestioneSoggetti(
        soggetti_path=cfg["SOGGETTI_DB"],
        parti_path=cfg["SOGGETTI_PARTI_DB"],
    )

    fascicolo_reload = gestione_fascicoli_reload.get(fascicolo.id)
    assert fascicolo_reload is not None
    assert fascicolo_reload.id_cliente
    assert fascicolo_reload.nome_cliente == "Stillitano Francesco"
    assert fascicolo_reload.tribunale == "Tribunale di Palmi"
    assert fascicolo_reload.data_apertura == "2024-09-05"
    assert fascicolo_reload.data_prima_udienza == "2024-12-12"
    assert fascicolo_reload.controparte == "BANCA ALFA S.P.A."
    assert len(fascicolo_reload.attivita) >= 2
    assert len(fascicolo_reload.depositi_pct) >= 1
    assert fascicolo_reload.depositi_pct[0].stato == "IMPORTATO_DA_PST"
    assert fascicolo_reload.depositi_pct[0].documenti_portale
    assert gestione_clienti_reload.get(fascicolo_reload.id_cliente) is not None
    nomi_soggetti = {s.nome_completo for s in gestione_soggetti_reload.tutti()}
    assert "Stillitano Francesco" not in nomi_soggetti
    assert "BANCA ALFA S.P.A." in nomi_soggetti


def test_route_importa_polisweb_via_local_signer_non_richiede_certificato_server(tmp_path, monkeypatch):
    from pct.auth import GestioneUtenti, RuoloUtente
    import pct.polisWeb as polisweb_module
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    def _crea_client_non_atteso(*args, **kwargs):
        raise AssertionError("crea_client non deve essere usato quando l'import arriva dal Local Signer.")

    monkeypatch.setattr(polisweb_module, "crea_client", _crea_client_non_atteso)

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.post(
            "/polisWeb/importa",
            data={
                "demo_mode": "0",
                "canale_accesso_pst": "local_signer",
                "numero_rg": "1025",
                "anno_rg": "2024",
                "ruolo": "CIVILE_COGNIZIONE",
                "stato": "PENDENTE",
                "oggetto": "Vendita di cose immobili",
                "sezione": "CIVILE",
                "giudice": "GIOVANNELLA MARIA ELENA",
                "data_iscrizione": "05/09/2024 00:00:00.000",
                "data_udienza": "12/12/2024 00:00:00.000",
                "parti_json": json.dumps(["MONTAGNESE ELISABETTA", "STILLITANO FRANCESCO"]),
                "parti_dettaglio_json": json.dumps(
                    [
                        {"nome": "MONTAGNESE ELISABETTA", "tipo": "AP", "codice_fiscale": "MNTLBT49E47H558L"},
                        {"nome": "STILLITANO FRANCESCO", "tipo": "AS", "codice_fiscale": "STLFNC45E26L063X"},
                    ]
                ),
                "codice_ufficio": "0800570094",
                "nome_ufficio": "",
                "documenti_json": json.dumps(
                    [
                        {
                            "id_documento": "DOC-1",
                            "nome": "SentenzaDefinitiva_33581101.pdf",
                            "tipo": "SentenzaDefinitiva",
                            "data_deposito": "2026-01-08",
                            "mittente": "GIOVANNELLA MARIA ELENA",
                            "dimensione_bytes": 12345,
                            "disponibile": True,
                            "id_deposito": "DEP-1",
                            "tipo_atto": "SentenzaDefinitiva",
                        }
                    ]
                ),
            },
            follow_redirects=False,
        )

    assert response.status_code == 302
    assert "/fascicoli/" in response.headers["Location"]
    assert "preserve_pst_tree=1" not in response.headers["Location"]
    assert "auto_pst_acquire=1" not in response.headers["Location"]

    gestione_fascicoli = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicoli = gestione_fascicoli.tutti()
    assert len(fascicoli) == 1

    fascicolo = fascicoli[0]
    assert fascicolo.numero_rg == "1025"
    assert fascicolo.anno_rg == 2024
    assert fascicolo.tribunale == "Tribunale di Palmi"
    assert fascicolo.nome_cliente == "Montagnese Elisabetta"
    assert len(fascicolo.depositi_pct) == 1
    assert fascicolo.depositi_pct[0].documenti_portale


def test_route_importa_polisweb_puo_aprire_subito_naviga_pst(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.post(
            "/polisWeb/importa",
            data={
                "demo_mode": "1",
                "apri_portale": "1",
                "numero_rg": "1025",
                "anno_rg": "2024",
                "ruolo": "CIVILE_COGNIZIONE",
                "stato": "PENDENTE",
                "oggetto": "Vendita di cose immobili",
                "sezione": "CIVILE",
                "giudice": "GIOVANNELLA MARIA ELENA",
                "data_iscrizione": "05/09/2024 00:00:00.000",
                "data_udienza": "12/12/2024 00:00:00.000",
                "parti_json": json.dumps(["STILLITANO FRANCESCO", "BANCA ALFA S.P.A."]),
                "parti_dettaglio_json": json.dumps(
                    [
                        {"nome": "STILLITANO FRANCESCO", "tipo": "ATTORE", "codice_fiscale": "STLFNC45E26L063X"},
                        {"nome": "BANCA ALFA S.P.A.", "tipo": "CONVENUTO", "codice_fiscale": "12345678901"},
                    ]
                ),
                "codice_ufficio": "0800570094",
                "nome_ufficio": "",
            },
            follow_redirects=False,
        )

    assert response.status_code == 302
    assert "open_pst_nav=1" in response.headers["Location"]


def test_route_importa_polisweb_puo_avviare_subito_acquisizione_completa(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.post(
            "/polisWeb/importa",
            data={
                "demo_mode": "1",
                "apri_portale": "1",
                "acquisisci_portale": "1",
                "mantieni_albero_originale": "1",
                "numero_rg": "2048",
                "anno_rg": "2025",
                "ruolo": "CIVILE_COGNIZIONE",
                "stato": "PENDENTE",
                "oggetto": "Opposizione a decreto",
                "sezione": "CIVILE",
                "giudice": "GIUDICE TEST",
                "data_iscrizione": "04/03/2025 00:00:00.000",
                "data_udienza": "17/09/2025 00:00:00.000",
                "parti_json": json.dumps(["ROSSI MARIO", "BANCA BETA S.P.A."]),
                "parti_dettaglio_json": json.dumps(
                    [
                        {"nome": "ROSSI MARIO", "tipo": "ATTORE", "codice_fiscale": "RSSMRA80A01H501U"},
                        {"nome": "BANCA BETA S.P.A.", "tipo": "CONVENUTO", "codice_fiscale": "12345678901"},
                    ]
                ),
                "codice_ufficio": "0580910094",
                "nome_ufficio": "",
            },
            follow_redirects=False,
        )

    assert response.status_code == 302
    assert "open_pst_nav=1" in response.headers["Location"]
    assert "auto_pst_acquire=1" in response.headers["Location"]
    assert "preserve_pst_tree=1" in response.headers["Location"]


def test_route_importa_polisweb_riaggancia_fascicolo_target_ripulito(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    gestione_fascicoli = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo = gestione_fascicoli.nuovo(
        titolo="Fascicolo da sincronizzare (prova PST)",
        tipo=TipoFascicolo.CIVILE,
        tribunale="Tribunale di Palmi",
    )

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.post(
            "/polisWeb/importa",
            data={
                "id_fasc": fascicolo.id,
                "demo_mode": "1",
                "numero_rg": "1025",
                "anno_rg": "2024",
                "ruolo": "CIVILE_COGNIZIONE",
                "stato": "PENDENTE",
                "oggetto": "Vendita di cose immobili",
                "sezione": "CIVILE",
                "giudice": "GIOVANNELLA MARIA ELENA",
                "data_iscrizione": "05/09/2024 00:00:00.000",
                "data_udienza": "12/12/2024 00:00:00.000",
                "parti_json": json.dumps(["MONTAGNESE ELISABETTA", "STILLITANO FRANCESCO"]),
                "parti_dettaglio_json": json.dumps(
                    [
                        {"nome": "MONTAGNESE ELISABETTA", "tipo": "AP", "codice_fiscale": "MNTLBT49E47H558L"},
                        {"nome": "STILLITANO FRANCESCO", "tipo": "AS", "codice_fiscale": "STLFNC45E26L063X"},
                    ]
                ),
                "codice_ufficio": "0800570094",
                "nome_ufficio": "",
                "documenti_json": json.dumps(
                    [
                        {
                            "id_documento": "DOC-1",
                            "nome": "SentenzaDefinitiva_33581101.pdf",
                            "tipo": "SentenzaDefinitiva",
                            "data_deposito": "2026-01-08",
                            "mittente": "GIOVANNELLA MARIA ELENA",
                            "dimensione_bytes": 12345,
                            "disponibile": True,
                            "id_deposito": "DEP-1",
                            "tipo_atto": "SentenzaDefinitiva",
                        }
                    ]
                ),
            },
            follow_redirects=True,
        )

    assert response.status_code == 200

    gestione_fascicoli_reload = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicoli = gestione_fascicoli_reload.tutti()
    assert len(fascicoli) == 1

    fascicolo_reload = gestione_fascicoli_reload.get(fascicolo.id)
    assert fascicolo_reload is not None
    assert fascicolo_reload.numero_rg == "1025"
    assert fascicolo_reload.anno_rg == 2024
    assert fascicolo_reload.tribunale == "Tribunale di Palmi"
    assert fascicolo_reload.nome_cliente == "Montagnese Elisabetta"
    assert fascicolo_reload.controparte == "Stillitano Francesco"
    assert len(fascicolo_reload.depositi_pct) == 1
    assert fascicolo_reload.depositi_pct[0].documenti_portale


def test_route_importa_polisweb_sceglie_fascicolo_esistente_da_iddfa(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    gestione_fascicoli = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo_a = gestione_fascicoli.nuovo(
        titolo="Esecuzione A",
        tipo=TipoFascicolo.CIVILE,
        tribunale="Tribunale di Palmi",
        numero_rg="3441",
        anno_rg=2025,
        source="PST",
        source_external_id="0800570094:3441:2025:ESIM:dfa=DFA-ESIM-A:id=SIECIC-A",
        codice_ufficio_portale="0800570094",
        id_fascicolo_portale="SIECIC-A",
        tipo_registro="ESIM",
        registro_portale="ESIM",
        servizio_pst="JPW_SIECIC",
        id_dfa="DFA-ESIM-A",
    )
    fascicolo_b = gestione_fascicoli.nuovo(
        titolo="Esecuzione B",
        tipo=TipoFascicolo.CIVILE,
        tribunale="Tribunale di Palmi",
        numero_rg="3441",
        anno_rg=2025,
        source="PST",
        source_external_id="0800570094:3441:2025:ESIM:dfa=DFA-ESIM-B:id=SIECIC-B",
        codice_ufficio_portale="0800570094",
        id_fascicolo_portale="SIECIC-B",
        tipo_registro="ESIM",
        registro_portale="ESIM",
        servizio_pst="JPW_SIECIC",
        id_dfa="DFA-ESIM-B",
    )

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.post(
            "/polisWeb/importa",
            data={
                "demo_mode": "1",
                "numero_rg": "3441",
                "anno_rg": "2025",
                "ruolo": "ESECUZIONE_IMMOBILIARE",
                "stato": "PENDENTE",
                "oggetto": "Pignoramento immobiliare",
                "codice_ufficio": "0800570094",
                "nome_ufficio": "",
                "tipo_registro": "ESIM",
                "registro_portale": "ESIM",
                "servizio_pst": "JPW_SIECIC",
                "id_dfa": "DFA-ESIM-B",
                "id_fascicolo_portale": "SIECIC-B",
            },
            follow_redirects=False,
        )

    assert response.status_code == 302
    assert response.headers["Location"].endswith(f"/fascicoli/{fascicolo_b.id}")

    gestione_fascicoli_reload = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicoli = gestione_fascicoli_reload.tutti()
    assert len(fascicoli) == 2
    assert gestione_fascicoli_reload.get(fascicolo_a.id).titolo == "Esecuzione A"
    fascicolo_b_reload = gestione_fascicoli_reload.get(fascicolo_b.id)
    assert fascicolo_b_reload is not None
    assert fascicolo_b_reload.source_external_id == "0800570094:3441:2025:ESIM:dfa=DFA-ESIM-B:id=SIECIC-B"
    assert fascicolo_b_reload.oggetto == "Pignoramento immobiliare"


def test_dettaglio_fascicolo_mostra_metadati_documentali_importati_da_polisweb(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    gestione_fascicoli = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo = gestione_fascicoli.nuovo(
        titolo="RG 1025/2024",
        tipo=TipoFascicolo.CIVILE,
        tribunale="Tribunale di Palmi",
        numero_rg="1025",
        anno_rg=2024,
        note="Importato da PolisWeb il 2026-03-29",
    )
    gestione_fascicoli.sincronizza_deposito_portale(
        fascicolo.id,
        fonte="PolisWeb / PST",
        id_deposito_esterno="BUSTA-PST-001",
        tipo_atto="Memoria conclusionale",
        data_deposito="2026-03-29",
        mittente="avv.demo@pec.it",
        documenti_portale=[
            {
                "id_documento": "DOC-001",
                "nome": "memoria_conclusionale.pdf.p7m",
                "tipo": "ATTO",
                "data_deposito": "2026-03-29",
                "mittente": "avv.demo@pec.it",
                "dimensione_bytes": 12000,
                "disponibile": True,
                "id_deposito": "BUSTA-PST-001",
                "tipo_atto": "Memoria conclusionale",
            }
        ],
        registrato_da="admin",
        nome_atto_principale="memoria_conclusionale.pdf.p7m",
        servizio_portale="DocumentiFascicolo",
    )

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        documenti = client.get(f"/api/v1/ui/fascicoli/{fascicolo.id}/documenti").get_json()["documents"]
        depositi = client.get(f"/api/v1/ui/fascicoli/{fascicolo.id}/depositi").get_json()["deposits"]

    # I metadati del portale (classe, data, mittente, busta) accompagnano l'atto da acquisire.
    atto = next(doc for doc in documenti if doc["name"] == "memoria_conclusionale.pdf.p7m")
    assert (atto["statusLabel"], atto["portalClass"], atto["portalDate"], atto["portalSender"], atto["portalDepositId"]) == (
        "Da acquisire", "Memoria conclusionale", "29/03/2026", "avv.demo@pec.it", "BUSTA-PST-001",
    )
    assert depositi[0]["externalId"] == "BUSTA-PST-001" and depositi[0]["mainFile"] == "memoria_conclusionale.pdf.p7m"


def test_dettaglio_fascicolo_backfilla_metadati_documentali_dal_core_telematico(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    gestione_fascicoli = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo = gestione_fascicoli.nuovo(
        titolo="RG 1025/2024",
        tipo=TipoFascicolo.CIVILE,
        tribunale="Tribunale di Palmi",
        numero_rg="1025",
        anno_rg=2024,
        source="PST",
        note="Importato da PolisWeb il 2026-03-29",
    )
    doc = gestione_fascicoli.aggiungi_documento(
        fascicolo.id,
        "SentenzaDefinitiva_33581101.pdf",
        TipoDocumento.SENTENZA,
        b"sentenza",
    )
    gestione_fascicoli.registra_import_documenti_portale(
        id_fasc=fascicolo.id,
        fonte="PolisWeb / PST",
        documenti_ids=[doc.id],
        tipo_atto="Documenti ufficiali PolisWeb",
        note="Lotto locale in attesa di catalogo ufficiale",
        registrato_da="admin",
    )

    repo = TelematicoWorkflowRepository(cfg["TELEMATICO_DB"])
    case = repo.upsert_case(
        practice_id=fascicolo.id,
        channel_family="ministero",
        service_code="polisweb_consultazione",
        office_name="Tribunale di Palmi",
        register_type="RGN",
        register_number="1025",
        register_year=2024,
        subject_name="Montagnese Elisabetta",
        counsel_name="Avv. Demo",
        counsel_cf="MNTRRT64L01L063H",
        portal_case_ref="PALMI-1025-2024",
        internal_status="download_available",
    )
    repo.upsert_document(
        str(case["id"]),
        document_role="judgment",
        document_category="SentenzaDefinitiva",
        title="SentenzaDefinitiva_33581101.pdf",
        original_filename="SentenzaDefinitiva_33581101.pdf",
        source_type="portal",
        portal_document_ref="DOC-001",
        id_deposito="DEP-PORTALE-001",
        tipo_atto="Sentenza definitiva",
        data_deposito="2026-01-08",
        mittente="GIOVANNELLA MARIA ELENA",
    )

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        # La vecchia pagina riallineava il catalogo del core telematico a ogni apertura; nessun flusso attuale
        # scrive cataloghi solo nel core, la funzione resta per i dati storici e il React mostra il risultato.
        from web.services.telematico_document_catalog import sync_official_catalog_on_fascicolo

        esito = sync_official_catalog_on_fascicolo(gestore_fascicoli=gestione_fascicoli, repo_telematico=repo, id_fasc=fascicolo.id)
        documenti = client.get(f"/api/v1/ui/fascicoli/{fascicolo.id}/documenti").get_json()["documents"]

    assert esito == {"depositi_allineati": 1, "documenti_catalogati": 1}
    sentenza = next(item for item in documenti if item["id"] == doc.id)
    assert sentenza["portalClass"] == "SentenzaDefinitiva"
    assert sentenza["portalDocumentId"] == "DOC-001" and sentenza["fromPortal"] is True
    assert not any(item["id"].startswith("portale-") for item in documenti)

    gestione_fascicoli_reload = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo_reload = gestione_fascicoli_reload.get(fascicolo.id)
    assert fascicolo_reload is not None
    assert len(fascicolo_reload.depositi_pct) == 1
    assert fascicolo_reload.depositi_pct[0].id_deposito_esterno == "DEP-PORTALE-001"
    doc_reload = fascicolo_reload.documenti[0]
    assert doc_reload.classificazione_portale == "SentenzaDefinitiva"
    assert doc_reload.tipo_atto_portale == "Sentenza definitiva"
    assert doc_reload.id_documento_portale == "DOC-001"


def test_sync_polisweb_riallinea_anagrafiche_persona_fisica_con_nome_misto(tmp_path):
    from pct.clienti import TipoCliente
    from pct.soggetti import TipoSoggetto

    gestione_clienti = GestioneClienti(str(tmp_path / "clienti.json"))
    gestione_fascicoli = GestioneFascicoli(
        db_path=str(tmp_path / "fascicoli.json"),
        documents_dir=str(tmp_path / "documenti"),
        archive_dir=str(tmp_path / "archivio"),
    )
    gestione_soggetti = GestioneSoggetti(
        soggetti_path=str(tmp_path / "soggetti.json"),
        parti_path=str(tmp_path / "parti.json"),
    )

    cliente_invertito = gestione_clienti.nuovo(
        tipo=TipoCliente.PERSONA_FISICA,
        nome="Montagnese",
        cognome="Elisabetta",
        codice_fiscale="MNTLBT49E47H558L",
    )
    soggetto_invertito = gestione_soggetti.crea(
        TipoSoggetto.PERSONA_FISICA,
        nome="Montagnese",
        cognome="Elisabetta",
        codice_fiscale="MNTLBT49E47H558L",
        id_cliente=cliente_invertito.id,
    )

    fascicolo_locale = gestione_fascicoli.nuovo(
        titolo="Fascicolo da sincronizzare",
        tipo=TipoFascicolo.CIVILE,
        tribunale="Tribunale di Palmi",
    )

    fascicolo_pw = FascicoloPolisWeb(
        numero_rg="1025",
        anno_rg=2024,
        ruolo="CIVILE_COGNIZIONE",
        stato="PENDENTE",
        oggetto="Vendita di cose immobili",
        sezione="CIVILE",
        giudice="GIOVANNELLA MARIA ELENA",
        data_iscrizione="2024-09-05",
        data_udienza="2024-12-12",
        parti=["Elisabetta Montagnese", "Francesco Stillitano"],
        parti_dettaglio=[
            {
                "nome": "Elisabetta Montagnese",
                "nome_proprio": "Elisabetta",
                "cognome": "Montagnese",
                "tipo": "ATTORE",
                "codice_fiscale": "MNTLBT49E47H558L",
            },
            {
                "nome": "Francesco Stillitano",
                "nome_proprio": "Francesco",
                "cognome": "Stillitano",
                "tipo": "CONVENUTO",
                "codice_fiscale": "STLFNC45E26L063X",
            },
        ],
        codice_ufficio="0800570094",
        nome_ufficio="Tribunale di Palmi",
    )

    esito = ClientPolisWebDemo().sincronizza_fascicolo_esistente(
        fascicolo_pw=fascicolo_pw,
        fascicolo_locale=fascicolo_locale,
        gestione_fascicoli=gestione_fascicoli,
        gestione_clienti=gestione_clienti,
        gestione_soggetti=gestione_soggetti,
        avvocato_referente="admin",
        documenti_pw=[],
    )

    assert esito.successo is True
    cliente_reload = gestione_clienti.get(cliente_invertito.id)
    soggetto_reload = next(s for s in gestione_soggetti.tutti() if s.id == soggetto_invertito.id)
    fascicolo_reload = gestione_fascicoli.get(fascicolo_locale.id)

    assert cliente_reload is not None
    assert cliente_reload.nome == "Elisabetta"
    assert cliente_reload.cognome == "Montagnese"
    assert cliente_reload.nome_completo == "Montagnese Elisabetta"
    assert soggetto_reload.nome == "Elisabetta"
    assert soggetto_reload.cognome == "Montagnese"
    assert fascicolo_reload.nome_cliente == "Montagnese Elisabetta"
    assert fascicolo_reload.controparte == "Stillitano Francesco"


def test_dettaglio_fascicolo_mostra_azioni_per_documento_ufficiale_acquisito(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    gestione_fascicoli = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo = gestione_fascicoli.nuovo(
        titolo="RG 707/2025",
        tipo=TipoFascicolo.CIVILE,
        tribunale="Tribunale di Palmi",
        numero_rg="707",
        anno_rg=2025,
    )
    deposito = gestione_fascicoli.sincronizza_deposito_portale(
        fascicolo.id,
        fonte="PolisWeb / PST",
        id_deposito_esterno="BUSTA-PST-707",
        tipo_atto="Sentenza",
        data_deposito="2026-03-30",
        mittente="cancelleria@tribunale.giustiziapec.it",
        documenti_portale=[
            {
                "id_documento": "DOC-707",
                "nome": "Sentenza definitiva.pdf.p7m",
                "tipo": "PROVVEDIMENTO",
                "data_deposito": "2026-03-30",
                "mittente": "cancelleria@tribunale.giustiziapec.it",
                "dimensione_bytes": 16000,
                "disponibile": True,
                "id_deposito": "BUSTA-PST-707",
                "tipo_atto": "Sentenza",
            }
        ],
        registrato_da="admin",
        servizio_portale="DocumentiFascicolo",
    )
    doc = gestione_fascicoli.aggiungi_documento(
        fascicolo.id,
        "Sentenza definitiva.pdf.p7m",
        TipoDocumento.SENTENZA,
        b"sentenza firmata",
        id_deposito_pct=deposito.id,
        firmato=True,
        caricato_da="avvocato",
    )

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        depositi = client.get(f"/api/v1/ui/fascicoli/{fascicolo.id}/depositi").get_json()["deposits"]
        documenti = client.get(f"/api/v1/ui/fascicoli/{fascicolo.id}/documenti").get_json()["documents"]
        editor = client.get(f"/api/v1/ui/fascicoli/{fascicolo.id}/documenti/{doc.id}/editor").get_json()

    # L'atto della busta è acquisito: una sola riga, con lettura e scaricamento. «Modifica» lavora su una
    # copia PDF: l'atto firmato resta intatto (web/services/react_document_editor_bridge.py).
    atto = depositi[0]["portalDocuments"][0]
    assert atto["imported"] is True and atto["localDocumentId"] == doc.id
    assert [item["id"] for item in documenti] == [doc.id]
    azioni = documenti[0]["actions"]
    assert azioni["download"] == f"/fascicoli/{fascicolo.id}/documenti/{doc.id}/scarica"
    assert azioni["preview"] == f"/fascicoli/{fascicolo.id}/documenti/{doc.id}/visualizza"
    assert azioni["edit"] == f"/fascicoli/{fascicolo.id}/documenti/{doc.id}/editor"
    assert editor["document"]["editable"] is False
    assert editor["document"]["lockedReason"]


def test_dettaglio_fascicolo_visualizzatore_prefetch_blob_per_pdf(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    gestione_fascicoli = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo = gestione_fascicoli.nuovo(
        titolo="RG 708/2025",
        tipo=TipoFascicolo.CIVILE,
    )
    gestione_fascicoli.aggiungi_documento(
        fascicolo.id,
        "memoria.pdf",
        TipoDocumento.ATTO_GIUDIZIARIO,
        b"%PDF-1.4\n% test\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF",
        caricato_da="avvocato",
    )

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        documenti = client.get(f"/api/v1/ui/fascicoli/{fascicolo.id}/documenti").get_json()["documents"]
        anteprima = documenti[0]["actions"]["preview"]
        lettore = client.get(f"{anteprima}?viewer=mobile")

    # Il dettaglio React apre il PDF nel lettore interno (iframe su ?viewer=mobile); se il file non si legge
    # l'avvocato vede il motivo in italiano e può scaricarlo.
    assert anteprima == f"/fascicoli/{fascicolo.id}/documenti/{documenti[0]['id']}/visualizza"
    pagina = (Path(__file__).resolve().parents[1] / "frontend" / "src" / "components" / "FascicoliPage.tsx").read_text(encoding="utf-8")
    assert "parsed.searchParams.set('viewer', 'mobile')" in pagina
    assert "<PdfPreviewModal preview={previewDoc}" in pagina
    html = lettore.get_data(as_text=True)
    assert lettore.status_code == 200 and lettore.mimetype == "text/html"
    assert "Impossibile visualizzare il documento" in html
    assert "Scarica documento" in html


def test_editor_documento_firmato_si_apre_in_modifica_su_copia(tmp_path):
    from asn1crypto import cms, algos
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    gestione_fascicoli = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo = gestione_fascicoli.nuovo(
        titolo="RG 807/2025",
        tipo=TipoFascicolo.CIVILE,
    )
    pdf_bytes = b"%PDF-1.4\n% demo\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF"
    signed = cms.SignedData(
        {
            "version": "v1",
            "digest_algorithms": [algos.DigestAlgorithm({"algorithm": "sha256"})],
            "encap_content_info": {"content_type": "data", "content": pdf_bytes},
            "signer_infos": [],
        }
    )
    p7m_bytes = cms.ContentInfo({"content_type": "signed_data", "content": signed}).dump()
    doc = gestione_fascicoli.aggiungi_documento(
        fascicolo.id,
        "attoACQ.pdf.p7m",
        TipoDocumento.ATTO_GIUDIZIARIO,
        p7m_bytes,
        firmato=True,
        caricato_da="avvocato",
    )

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.get(
            f"/fascicoli/{fascicolo.id}/documenti/{doc.id}/editor",
            follow_redirects=False,
        )

    # L'editor React si apre: il firmato si lavora solo su una copia PDF.
    assert response.status_code == 200


def test_visualizza_documento_estrae_pdf_da_p7m(tmp_path):
    from asn1crypto import cms, algos
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    gestione_fascicoli = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo = gestione_fascicoli.nuovo(
        titolo="RG 808/2025",
        tipo=TipoFascicolo.CIVILE,
    )
    pdf_bytes = b"%PDF-1.4\n% demo\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF"
    signed = cms.SignedData(
        {
            "version": "v1",
            "digest_algorithms": [algos.DigestAlgorithm({"algorithm": "sha256"})],
            "encap_content_info": {"content_type": "data", "content": pdf_bytes},
            "signer_infos": [],
        }
    )
    p7m_bytes = cms.ContentInfo({"content_type": "signed_data", "content": signed}).dump()
    doc = gestione_fascicoli.aggiungi_documento(
        fascicolo.id,
        "attoACQ.pdf.p7m",
        TipoDocumento.ATTO_GIUDIZIARIO,
        p7m_bytes,
        firmato=True,
        caricato_da="avvocato",
    )

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.get(f"/fascicoli/{fascicolo.id}/documenti/{doc.id}/visualizza")

    assert response.status_code == 200
    assert response.mimetype == "application/pdf"
    assert response.data.startswith(b"%PDF-")
    assert "attoACQ.pdf" in response.headers.get("Content-Disposition", "")


def test_visualizza_documento_pdf_mobile_renderizza_pagine_png(tmp_path):
    fitz = pytest.importorskip("fitz")
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    gestione_fascicoli = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo = gestione_fascicoli.nuovo(
        titolo="RG 3950/2026",
        tipo=TipoFascicolo.CIVILE,
    )
    pdf = fitz.open()
    try:
        page = pdf.new_page(width=595, height=842)
        page.insert_text((72, 92), "Ricorso test mobile IUSENTRA")
        pdf_bytes = bytes(pdf.tobytes())
    finally:
        pdf.close()
    doc = gestione_fascicoli.aggiungi_documento(
        fascicolo.id,
        "Ricorso.PDF",
        TipoDocumento.RICORSO,
        pdf_bytes,
        caricato_da="avvocato",
    )

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        html_response = client.get(f"/fascicoli/{fascicolo.id}/documenti/{doc.id}/visualizza?viewer=mobile")
        page_response = client.get(f"/fascicoli/{fascicolo.id}/documenti/{doc.id}/visualizza?viewer=mobile&page=1")
        download_response = client.get(f"/fascicoli/{fascicolo.id}/documenti/{doc.id}/visualizza?download=1")

    assert html_response.status_code == 200
    assert html_response.mimetype == "text/html"
    html = html_response.get_data(as_text=True)
    assert "Pagina 1" in html
    assert "viewer=mobile&amp;page=1" in html
    assert 'loading="eager"' in html
    assert 'fetchpriority="high"' in html
    assert "aspect-ratio:1/1.414" in html
    assert "maximum-scale=5,user-scalable=yes" in html
    assert 'data-zoom-out' in html
    assert 'data-zoom-reset' in html
    assert 'data-zoom-in' in html
    assert 'data-document-download' in html
    assert 'data-download-status' in html
    assert 'data-document-pages' in html
    assert "touch-action:pan-x pan-y" in html
    assert "overflow:auto" in html
    assert '<script type="module" src="/static/react/assets/pdfReader-' in html
    assert 'href="/static/react/assets/activity-' in html
    assert "Ricorso.PDF" in html
    assert page_response.status_code == 200
    assert page_response.mimetype == "image/png"
    assert page_response.data.startswith(b"\x89PNG")
    assert download_response.status_code == 200
    assert download_response.mimetype == "application/pdf"
    assert download_response.data.startswith(b"%PDF-")
    assert "attachment" in download_response.headers.get("Content-Disposition", "")
    assert "Ricorso.PDF" in download_response.headers.get("Content-Disposition", "")


def test_visualizza_documento_reader_interno_supporta_formati_professionali(tmp_path):
    Image = pytest.importorskip("PIL.Image")
    docx_module = pytest.importorskip("docx")
    Document = docx_module.Document
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    gestione_fascicoli = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo = gestione_fascicoli.nuovo(
        titolo="RG 1428/2026",
        tipo=TipoFascicolo.CIVILE,
    )

    word_stream = io.BytesIO()
    word = Document()
    word.add_paragraph("Memoria difensiva caricata nel reader IUSENTRA.")
    word.save(word_stream)

    image_stream = io.BytesIO()
    Image.new("RGB", (8, 8), color=(20, 88, 212)).save(image_stream, format="PNG")

    tiff_stream = io.BytesIO()
    Image.new("RGB", (8, 8), color=(255, 255, 255)).save(tiff_stream, format="TIFF")

    samples = [
        ("testo.txt", b"Documento testuale leggibile dal reader.", "Documento testuale leggibile"),
        ("indice.xml", b"<?xml version='1.0'?><atto><oggetto>Sentenza</oggetto></atto>", "&lt;oggetto&gt;"),
        (
            "messaggio.eml",
            b"Subject: Comunicazione di cancelleria\r\nFrom: cancelleria@example.test\r\nTo: studio@example.test\r\n\r\nCorpo PEC da presidiare.",
            "Corpo PEC da presidiare",
        ),
        ("memoria.docx", word_stream.getvalue(), "Memoria difensiva caricata"),
        ("immagine.png", image_stream.getvalue(), "Immagine"),
        ("scansione.tiff", tiff_stream.getvalue(), "Immagine TIFF"),
    ]

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        for filename, payload, expected in samples:
            doc = gestione_fascicoli.aggiungi_documento(
                fascicolo.id,
                filename,
                TipoDocumento.ALLEGATO,
                payload,
                caricato_da="avvocato",
            )
            response = client.get(f"/fascicoli/{fascicolo.id}/documenti/{doc.id}/visualizza?viewer=mobile")
            body = response.get_data(as_text=True)

            assert response.status_code == 200, filename
            assert response.mimetype == "text/html", filename
            assert expected in body, filename


def test_lettore_mobile_pdf_presidia_zoom_pinch_e_limiti():
    script = Path("web/static/js/mobile-pdf-viewer.js").read_text(encoding="utf-8")

    assert "const MIN_ZOOM = 0.75" in script
    assert "const MAX_ZOOM = 3" in script
    assert "const STEP = 0.25" in script
    assert "touchstart" in script
    assert "touchmove" in script
    assert "event.preventDefault()" in script
    assert "pages.scrollLeft" in script
    assert "pages.scrollTop" in script
    assert "data-reader-controls" in Path("web/bootstrap/fascicoli_document_helpers.py").read_text(encoding="utf-8")
    assert "Chiudi comandi" in script
    assert "Download avviato dal lettore IUSENTRA" in script
    assert "downloadLink?.addEventListener('click'" in script
    assert 'target="_top" data-document-download' in Path("web/bootstrap/fascicoli_document_helpers.py").read_text(encoding="utf-8")
    # Native page tools already notify the same-origin parent; downloads do not.
    assert "window.parent.postMessage({type:'iusentra.document.openPageTools',page:selectedPage},window.location.origin)" in script
    download_handler = script.split("downloadLink?.addEventListener('click'", 1)[1].split("pages.addEventListener", 1)[0]
    assert "postMessage" not in download_handler
    assert "iusentra.document.download" not in script


def test_visualizza_documento_p7m_detached_usa_pdf_originale_da_storico(tmp_path):
    from asn1crypto import cms, algos
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    gestione_fascicoli = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo = gestione_fascicoli.nuovo(
        titolo="RG 909/2025",
        tipo=TipoFascicolo.CIVILE,
    )
    pdf_bytes = b"%PDF-1.4\n% originale\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF"
    doc = gestione_fascicoli.aggiungi_documento(
        fascicolo.id,
        "citazione.pdf",
        TipoDocumento.ATTO_GIUDIZIARIO,
        pdf_bytes,
        caricato_da="avvocato",
    )

    signed = cms.SignedData(
        {
            "version": "v1",
            "digest_algorithms": [algos.DigestAlgorithm({"algorithm": "sha256"})],
            "encap_content_info": {"content_type": "data"},
            "signer_infos": [],
        }
    )
    p7m_detached = cms.ContentInfo({"content_type": "signed_data", "content": signed}).dump()
    gestione_fascicoli.sostituisci_documento(
        fascicolo.id,
        doc.id,
        nome_file="citazione.pdf.p7m",
        contenuto=p7m_detached,
        caricato_da="avvocato",
        note="Versione firmata per deposito",
    )
    gestione_fascicoli.segna_firmato(fascicolo.id, doc.id)

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.get(f"/fascicoli/{fascicolo.id}/documenti/{doc.id}/visualizza")

    assert response.status_code == 200
    assert response.mimetype == "application/pdf"
    assert response.data.startswith(b"%PDF-")


def test_visualizza_documento_p7m_mostra_timbro_firma_visibile(tmp_path, monkeypatch):
    from asn1crypto import cms, algos
    from pct.auth import GestioneUtenti, RuoloUtente
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    from visible_signature import has_visible_signature_stamp
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
        nome_completo="Roberto Montagnese",
    )

    gestione_fascicoli = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo = gestione_fascicoli.nuovo(
        titolo="RG 910/2025",
        tipo=TipoFascicolo.CIVILE,
    )
    buf_pdf = io.BytesIO()
    c = canvas.Canvas(buf_pdf, pagesize=A4)
    c.drawString(90, 760, "Citazione di prova")
    c.save()
    pdf_bytes = buf_pdf.getvalue()
    doc = gestione_fascicoli.aggiungi_documento(
        fascicolo.id,
        "citazione.pdf",
        TipoDocumento.ATTO_GIUDIZIARIO,
        pdf_bytes,
        caricato_da="avvocato",
    )

    signed = cms.SignedData(
        {
            "version": "v1",
            "digest_algorithms": [algos.DigestAlgorithm({"algorithm": "sha256"})],
            "encap_content_info": {"content_type": "data"},
            "signer_infos": [],
        }
    )
    p7m_detached = cms.ContentInfo({"content_type": "signed_data", "content": signed}).dump()
    gestione_fascicoli.sostituisci_documento(
        fascicolo.id,
        doc.id,
        nome_file="citazione.pdf.p7m",
        contenuto=p7m_detached,
        caricato_da="avvocato",
        note="Versione firmata per deposito",
    )
    gestione_fascicoli.segna_firmato(fascicolo.id, doc.id)

    monkeypatch.setattr(
        "pct.firma.analizza_firma_documento",
        lambda data, nome_file="": [
            {
                "intestatario": "ROBERTO MONTAGNESE",
                "data_firma": "2024-12-11T17:46:00",
                "formato": "CAdES",
                "scaduto": False,
                "avviso_imminente": False,
            }
        ],
    )

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.get(f"/fascicoli/{fascicolo.id}/documenti/{doc.id}/visualizza")

    assert response.status_code == 200
    assert response.mimetype == "application/pdf"
    assert response.data.startswith(b"%PDF-")
    assert has_visible_signature_stamp(response.data) is True
    assert b"ROBERTO MONTAGNESE" in response.data


@pytest.mark.parametrize(
    ("mode", "label"),
    [
        ("laterale", "Laterale verticale"),
        ("basso_sinistra", "In basso a sinistra"),
        ("basso_destra", "In basso a destra"),
    ],
)


def test_visualizza_documento_p7m_usa_posizione_firma_visibile_salvata_nel_pdf(tmp_path, monkeypatch, mode, label):
    fitz = pytest.importorskip("fitz")
    from asn1crypto import algos, cms
    from pct.auth import GestioneUtenti, RuoloUtente
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    ).crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
        nome_completo="Roberto Montagnese",
    )
    gestione_fascicoli = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo = gestione_fascicoli.nuovo(titolo="RG 910/2025", tipo=TipoFascicolo.CIVILE)
    buf_pdf = io.BytesIO()
    c = canvas.Canvas(buf_pdf, pagesize=A4)
    c.drawString(90, 760, "Citazione di prova senza timbri in basso")
    c.save()
    doc = gestione_fascicoli.aggiungi_documento(
        fascicolo.id,
        "citazione.pdf",
        TipoDocumento.ATTO_GIUDIZIARIO,
        buf_pdf.getvalue(),
        caricato_da="avvocato",
    )
    signed = cms.SignedData(
        {
            "version": "v1",
            "digest_algorithms": [algos.DigestAlgorithm({"algorithm": "sha256"})],
            "encap_content_info": {"content_type": "data"},
            "signer_infos": [],
        }
    )
    gestione_fascicoli.sostituisci_documento(
        fascicolo.id,
        doc.id,
        nome_file="citazione.pdf.p7m",
        contenuto=cms.ContentInfo({"content_type": "signed_data", "content": signed}).dump(),
        caricato_da="avvocato",
        note=f"Versione firmata per deposito. Posizione firma visibile: {label}.",
    )
    gestione_fascicoli.segna_firmato(fascicolo.id, doc.id)
    monkeypatch.setattr(
        "pct.firma.analizza_firma_documento",
        lambda data, nome_file="": [
            {
                "intestatario": "ROBERTO MONTAGNESE",
                "data_firma": "2024-12-11T17:46:00",
                "formato": "CAdES",
                "scaduto": False,
                "avviso_imminente": False,
            }
        ],
    )

    app = create_app(cfg)
    with app.test_client() as client:
        client.post("/login", data={"username": "avvocato", "password": "Avv12345!"}, follow_redirects=True)
        response = client.get(f"/fascicoli/{fascicolo.id}/documenti/{doc.id}/visualizza")

    assert response.status_code == 200
    assert response.mimetype == "application/pdf"
    pdf_doc = fitz.open(stream=response.data, filetype="pdf")
    page = pdf_doc[0]
    width, height = page.rect.width, page.rect.height

    def dark_ratio(rect):
        pix = page.get_pixmap(matrix=fitz.Matrix(2, 2), clip=fitz.Rect(*rect), alpha=False)
        channels = pix.n
        samples = pix.samples
        dark = 0
        for index in range(0, len(samples), channels):
            if min(samples[index], samples[index + 1], samples[index + 2]) < 245:
                dark += 1
        return dark / max(pix.width * pix.height, 1)

    left_bottom = dark_ratio((18, height - 124, width / 2, height - 18))
    right_bottom = dark_ratio((width / 2, height - 124, width - 18, height - 18))
    right_side = dark_ratio((width - 96, 132, width - 2, height - 140))

    if mode == "basso_sinistra":
        assert left_bottom > 0.004
        assert left_bottom > right_bottom * 1.7
    elif mode == "basso_destra":
        assert right_bottom > 0.004
        assert right_bottom > left_bottom * 1.7
    else:
        assert right_side > 0.002
        assert right_side > max(left_bottom, right_bottom) * 1.2


def test_api_info_firma_documento_espone_stato_payload_p7m_detached(tmp_path, monkeypatch):
    from asn1crypto import algos, cms
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    gestione_fascicoli = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo = gestione_fascicoli.nuovo(
        titolo="RG 911/2025",
        tipo=TipoFascicolo.CIVILE,
    )
    pdf_bytes = b"%PDF-1.4\n% detached\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF"
    documento = gestione_fascicoli.aggiungi_documento(
        fascicolo.id,
        "comparsa.pdf",
        TipoDocumento.ATTO_GIUDIZIARIO,
        pdf_bytes,
        caricato_da="avvocato",
    )
    signed = cms.SignedData(
        {
            "version": "v1",
            "digest_algorithms": [algos.DigestAlgorithm({"algorithm": "sha256"})],
            "encap_content_info": {"content_type": "data"},
            "signer_infos": [],
        }
    )
    gestione_fascicoli.sostituisci_documento(
        fascicolo.id,
        documento.id,
        nome_file="comparsa.pdf.p7m",
        contenuto=cms.ContentInfo({"content_type": "signed_data", "content": signed}).dump(),
        caricato_da="avvocato",
        note="Versione firmata",
    )
    gestione_fascicoli.segna_firmato(fascicolo.id, documento.id)

    app = create_app(cfg)
    from pct import eidas_document_validation

    received = []
    def verifica_controllata(data, filename):
        received.append((data, filename))
        return {"firme": [], "copertura": {"paesi_verificati": ["IT"], "paesi_non_disponibili": []}}

    monkeypatch.setattr(eidas_document_validation, "verifica_documento_eidas", verifica_controllata)
    with app.test_client() as client:
        unauthenticated = client.get(
            f"/api/fascicoli/{fascicolo.id}/documenti/{documento.id}/verifica-eidas"
        )
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.get(f"/api/fascicoli/{fascicolo.id}/documenti/{documento.id}/info-firma")
        eidas_response = client.get(
            f"/api/fascicoli/{fascicolo.id}/documenti/{documento.id}/verifica-eidas"
        )

    payload = response.get_json()
    assert response.status_code == 200
    assert payload["signed_status"]["payload_available"] is True
    assert payload["signed_status"]["detached_signature"] is True
    assert payload["signed_ui"]["content_label"] == "Contenuto estratto"
    assert payload["signed_ui"]["signature_label"] in {"Firma verificata", "Firma da verificare"}
    assert unauthenticated.status_code == 401
    assert eidas_response.status_code == 200
    assert eidas_response.get_json()["copertura"]["paesi_verificati"] == ["IT"]
    assert len(received) == 1 and received[0][1] == "comparsa.pdf.p7m"


def test_route_home_sigit_mostra_hub_ptt_guidato(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.get("/sigit", follow_redirects=True)
        superficie = client.get("/api/v1/ui/telematico/surface/sigit").get_json()

    # La pagina tributaria React apre il portale ufficiale SIGIT e importa nel fascicolo tributario interno;
    # nessuna ricerca diretta nel SIGIT (il portale non ha servizi per i gestionali).
    _assert_react_shell(response)
    from web.blueprints.react_shell import _ROUTE_COMPONENTS

    assert dict(_ROUTE_COMPONENTS)["/sigit"] == "src/components/TelematicoSurfacePage.tsx"
    assert superficie["surface"]["officialHref"] == "https://sigit.giustiziatributaria.gov.it/Sigit/index.do"
    collegamenti = {link["label"]: link["href"] for link in superficie["links"]}
    assert collegamenti["Importa pratica da PTT"] == "/portali/ptt/acquisizione"
    assert "Cerca nel SIGIT" not in json.dumps(superficie, ensure_ascii=False)
    pagina = (Path(__file__).resolve().parents[1] / "frontend" / "src" / "components" / "TelematicoSurfacePage.tsx").read_text(encoding="utf-8")
    assert '<a href={data.surface.officialHref} target="_blank" rel="noreferrer"><ExternalLink size={15}/> Portale ufficiale</a>' in pagina


def test_route_documenti_sigit_reindirizza_al_wizard_guidato(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.get(
            "/sigit/documenti?codice_commissione=CPT030000&numero_rgt=1234&anno_rgt=2026&demo_mode=1",
            follow_redirects=True,
        )
        status_response = client.get("/api/portali/ptt/acquisizione/status")

    _assert_react_shell(response)
    destinazione = urlsplit(response.history[0].headers["Location"])
    assert destinazione.path == "/portali/ptt/acquisizione"
    assert parse_qs(destinazione.query) == {
        "ufficio": ["CPT030000"],
        "ufficio_codice": ["CPT030000"],
        "numero": ["1234"],
        "anno": ["2026"],
    }
    status = status_response.get_json()["status"]
    assert status["portale"] == "ptt"
    assert status["assistant_required"] is True
    assert status["direct_allowed"] is False


def test_route_wizard_acquisizione_portali_renderizza_step_guida(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        for portale in ("pst", "pdp", "pat", "ptt"):
            _assert_react_shell(client.get(f"/portali/{portale}/acquisizione", follow_redirects=True))

    from web.blueprints.react_shell import _ROUTE_COMPONENTS

    componenti = dict(_ROUTE_COMPONENTS)
    assert componenti["/portali/pdp/acquisizione"] == "src/components/penalePdp/PdpPenalePage.tsx"
    for portale in ("pst", "pat", "ptt"):
        assert componenti[f"/portali/{portale}/acquisizione"] == "src/components/TelematicoSurfacePage.tsx"
    pagina = (Path(__file__).resolve().parents[1] / "frontend" / "src" / "components" / "TelematicoSurfacePage.tsx").read_text(encoding="utf-8")
    # Sette passi, dall'accesso al portale all'importazione nel fascicolo, con il riepilogo sempre visibile.
    for passo in (
        "{ id: 1, label: 'Accesso', help: 'Sorgente e connessione' }",
        "{ id: 4, label: 'Scarico', help: 'Documenti e dati' }",
        "{ id: 7, label: 'Registra', help: 'Import nel fascicolo' }",
    ):
        assert passo in pagina
    assert 'title="Riepilogo sempre visibile"' in pagina
    assert "`Importa pratica da ${portalLabel(portal)}`" in pagina
    # File già scaricati: singoli file o l'intera cartella, con gli stessi formati.
    assert "<input type=\"file\" multiple accept={ESTENSIONI_FILE_PORTALE} onChange={onFiles}/>" in pagina
    assert "<input type=\"file\" multiple {...{ webkitdirectory: '' }} onChange={onFiles}/>" in pagina
    assert "separaFileCartella(Array.from(event.currentTarget.files || [])" in pagina
    # PST: per impostazione la copia di consultazione con le annotazioni ministeriali; il duplicato si sceglie.
    assert "scarica_originale_portale: portal !== 'pst' || targetDocument.singleDocument," in pagina
    assert "Default PST: copia di consultazione con annotazioni ministeriali." in pagina
    assert '<option value="originale">Duplicato informatico</option>' in pagina


def test_route_wizard_acquisizione_portali_espone_fallback_manuale(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.get("/portali/pdp/acquisizione", follow_redirects=True)

    # Il PDP non ha servizi per i gestionali (art. 111-bis c.p.p., D.M. 217/2023): si apre dal browser
    # dell'avvocato con CNS o CIE e nel fascicolo si importano gli elenchi esportati dal PDP.
    _assert_react_shell(response)
    cartella = Path(__file__).resolve().parents[1] / "frontend" / "src" / "components" / "penalePdp"
    pagina = (cartella / "PdpPenalePage.tsx").read_text(encoding="utf-8")
    importa = (cartella / "ImportaPdp.tsx").read_text(encoding="utf-8")
    assert "href={dati?.link.pdp || 'https://servizipst.giustizia.it/PST/PAVVP/'} target=\"_blank\"" in pagina
    assert "Apri il PDP" in pagina
    assert '<input type="file" accept=".xlsx,.csv"' in importa
    assert "Servizio remoto non disponibile" not in pagina + importa


def test_api_acquisizione_status_pst_p12_non_forza_browser_only(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    studio_cfg = tmp_path / "config" / "studio.json"
    p12_path = tmp_path / "firma-test.p12"
    p12_path.write_bytes(b"fake-p12")

    gs = GestioneConfigStudio(str(studio_cfg))
    studio = gs.config
    studio.firma.p12_path = str(p12_path)
    studio.firma.backend_preferito = "p12"
    studio.firma.cf_avvocato = "RSSMRA80A01H501Z"
    gs.aggiorna(studio)

    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    app = create_app({**cfg, "STUDIO_CONFIG": str(studio_cfg)})
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.get("/api/portali/pst/acquisizione/status", follow_redirects=True)

    data = response.get_json()
    assert response.status_code == 200
    assert data["ok"] is True
    assert data["status"]["browser_channel_required"] is False
    assert data["status"]["status_text"] == "Connessione pronta"
    assert data["status"]["environment_label"] == "Produzione guidata"


def test_api_acquisizione_status_pst_usa_local_signer_anche_senza_libreria_server(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    studio_cfg = tmp_path / "config" / "studio.json"

    gs = GestioneConfigStudio(str(studio_cfg))
    studio = gs.config
    studio.firma.backend_preferito = "pkcs11"
    studio.firma.cf_avvocato = "RSSMRA80A01H501Z"
    gs.aggiorna(studio)

    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    app = create_app({**cfg, "STUDIO_CONFIG": str(studio_cfg)})
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.get("/api/portali/pst/acquisizione/status", follow_redirects=True)

    data = response.get_json()
    assert response.status_code == 200
    assert data["ok"] is True
    assert data["status"]["auth_mode"] == "pkcs11"
    assert data["status"]["pkcs11_mode"] is True
    assert data["status"]["demo_mode"] is False
    assert data["status"]["status_text"] == "Accesso via Local Signer / Aruba Key"
    assert data["status"]["environment_label"] == "Produzione guidata via browser locale"


def test_api_acquisizione_preview_pst_local_signer_non_apre_circuito_preview(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from pct.runtime_resilience import clear_runtime_circuit_breakers
    from web.app import create_app
    from web.services.telematico_resilience import get_portale_circuit_breaker

    cfg = _cfg_web(tmp_path)
    studio_cfg = tmp_path / "config" / "studio.json"

    gs = GestioneConfigStudio(str(studio_cfg))
    studio = gs.config
    studio.firma.backend_preferito = "pkcs11"
    studio.firma.cf_avvocato = "RSSMRA80A01H501Z"
    gs.aggiorna(studio)

    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    clear_runtime_circuit_breakers("portale:pst:preview")
    app = create_app({**cfg, "STUDIO_CONFIG": str(studio_cfg)})
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.post(
            "/api/portali/pst/acquisizione/preview",
            json={
                "selection": {
                    "external_id": "0800570152:466:2023:GDP",
                    "numero": "466",
                    "anno": 2023,
                    "ufficio_codice": "0800570152",
                    "ufficio_nome": "Ufficio del Giudice di Pace di Palmi",
                    "procedimento": "GDP",
                    "parti": ["ALESSI ROBERTINO"],
                    "controparti": ["ZURICH ASS.NI"],
                    "payload": {
                        "numero_rg": "466",
                        "anno_rg": 2023,
                        "ruolo": "GDP",
                        "registro_portale": "GDP",
                    },
                }
            },
            follow_redirects=True,
        )

    data = response.get_json()
    snapshot = get_portale_circuit_breaker("pst", operation="preview").snapshot()
    assert response.status_code == 200
    assert data["ok"] is False
    assert "Local Signer del browser" in data["errore"]
    assert "temporaneamente sospeso" not in data["errore"]
    assert snapshot["open"] is False
    assert snapshot["failure_count"] == 0


def test_api_acquisizione_preview_pst_accetta_documenti_da_browser_locale(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    studio_cfg = tmp_path / "config" / "studio.json"

    gs = GestioneConfigStudio(str(studio_cfg))
    studio = gs.config
    studio.firma.backend_preferito = "pkcs11"
    studio.firma.cf_avvocato = "RSSMRA80A01H501Z"
    gs.aggiorna(studio)

    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    app = create_app({**cfg, "STUDIO_CONFIG": str(studio_cfg)})
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.post(
            "/api/portali/pst/acquisizione/preview",
            json={
                "selection": {
                    "external_id": "0800570152:466:2023:GDP",
                    "numero": "466",
                    "anno": 2023,
                    "ufficio_codice": "0800570152",
                    "ufficio_nome": "Ufficio del Giudice di Pace di Palmi",
                    "procedimento": "GDP",
                    "manual_mode": True,
                    "parti": ["ALESSI ROBERTINO"],
                    "controparti": ["ZURICH ASS.NI"],
                    "payload": {
                        "numero_rg": "466",
                        "anno_rg": 2023,
                        "ruolo": "GDP",
                        "registro_portale": "GDP",
                        "data_iscrizione": "2023-02-23",
                        "data_udienza": "2023-03-01",
                    },
                },
                "documenti": [
                    {
                        "id_documento": "DOC-001",
                        "id_deposito": "DEP-001",
                        "nome": "atto introduttivo.pdf",
                        "tipo_atto": "Atto introduttivo",
                        "data_deposito": "2023-02-23",
                        "mittente": "MONTAGNESE ROBERTO",
                    },
                    {
                        "id_documento": "DOC-002",
                        "id_deposito": "DEP-002",
                        "nome": "verbale udienza.pdf",
                        "tipo_atto": "Verbale",
                        "data_deposito": "2023-03-01",
                        "mittente": "Cancelleria GDP",
                    },
                ],
            },
            follow_redirects=True,
        )

    data = response.get_json()
    assert response.status_code == 200
    assert data["ok"] is True
    assert data["preview"]["counts"]["documenti"] == 2
    assert data["preview"]["counts"]["depositi"] == 2
    assert data["preview"]["identity"]["data_iscrizione"] == "2023-02-23"
    assert data["preview"]["documenti"][0]["nome"] in {"atto introduttivo.pdf", "verbale udienza.pdf"}


def test_acquisizione_wizard_pst_preview_error_usa_fallback_assistito():
    # Se l'anteprima PST non riesce (portale sospeso, Local Signer non raggiungibile) l'avvocato legge il motivo
    # e la strada che resta aperta; con la sessione scaduta basta rientrare nel portale.
    pagina = (Path(__file__).resolve().parents[1] / "frontend" / "src" / "components" / "TelematicoSurfacePage.tsx").read_text(encoding="utf-8")
    assert "const sessioneScaduta = portal === 'pst' && isPstSessionExpiredError(error)" in pagina
    assert "setMessage(portal === 'pst' && !sessioneScaduta ? `${errorMessage} ${PST_ANTEPRIMA_ALTERNATIVA}` : errorMessage)" in pagina
    assert "apri il fascicolo in IUSENTRA e carica nella sezione Documenti i file già scaricati." in pagina
    rotte = (Path(__file__).resolve().parents[1] / "web" / "bootstrap" / "portali_acquisizione_routes.py").read_text(encoding="utf-8")
    assert "Anteprima non completata tramite Local Signer del browser. Verifica selezione e sessione ufficiale." in rotte


def test_acquisizione_wizard_pst_carica_documenti_local_signer_anche_in_modalita_assistita():
    # Il PST si legge dal browser dell'avvocato con il Local Signer: catalogo dei documenti dalla ricerca,
    # scarico a lotti con avanzamento, pratica già presente nello studio e dati iniziali dalla notifica.
    pagina = (Path(__file__).resolve().parents[1] / "frontend" / "src" / "components" / "TelematicoSurfacePage.tsx").read_text(encoding="utf-8")
    assert "localSignerJson('/pst/ricerca-snapshot', {" in pagina
    assert "localSignerJson('/pst/download-documenti-batch-job', body, LOCAL_SIGNER_PST_STATUS_TIMEOUT_MS)" in pagina
    assert "portalJson('pst', 'local-matches', {" in pagina
    assert "Fascicolo già presente: <strong>" in pagina
    assert "ufficioCodice: asText(params.get('ufficio_codice'))," in pagina
    assert "numero: asText(params.get('numero'))," in pagina
    assert '@app.route("/api/portali/<portale>/acquisizione/local-matches", methods=["POST"])' in (Path(__file__).resolve().parents[1] / "web" / "bootstrap" / "portali_acquisizione_routes.py").read_text(encoding="utf-8")


def test_runtime_pst_react_non_usa_client_demo_per_ricerca_import_e_preview():
    source = (Path(__file__).resolve().parents[1] / "web" / "services" / "telematico_runtime.py").read_text(encoding="utf-8")

    assert "return crea_client(demo=False).ricerca_fascicoli(" in source
    assert "return crea_client(demo=False).consulta_documenti(" in source
    assert "client = crea_client(demo=False)" in source
    assert "crea_client(demo=_portale_demo_mode(portale)).ricerca_fascicoli" not in source
    assert "crea_client(demo=_portale_demo_mode(portale)).consulta_documenti" not in source


def test_polisweb_classico_non_chiede_preflight_pin_prima_delle_operazioni_reali():
    # Il PIN della smart card lo chiede il Local Signer solo quando serve davvero: nessuna verifica preliminare,
    # e la sessione PST già aperta si riusa nella stessa scheda del browser.
    pagina = (Path(__file__).resolve().parents[1] / "frontend" / "src" / "components" / "TelematicoSurfacePage.tsx").read_text(encoding="utf-8")
    assert "preflight_auth: false," in pagina
    for vietato in ("/pst/preflight-auth", "Apri PIN Windows", "Richiesta PIN"):
        assert vietato not in pagina
    assert "function loadPstSession(): PstSession | null {" in pagina
    assert "function storePstSession(session: PstSession | null) {" in pagina


def test_api_acquisizione_status_pat_forza_browser_ufficiale(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    studio_cfg = tmp_path / "config" / "studio.json"
    p12_path = tmp_path / "firma-test.p12"
    p12_path.write_bytes(b"fake-p12")

    gs = GestioneConfigStudio(str(studio_cfg))
    studio = gs.config
    studio.firma.p12_path = str(p12_path)
    studio.firma.backend_preferito = "p12"
    studio.firma.cf_avvocato = "RSSMRA80A01H501Z"
    gs.aggiorna(studio)

    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    app = create_app({**cfg, "STUDIO_CONFIG": str(studio_cfg)})
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.get("/api/portali/pat/acquisizione/status", follow_redirects=True)

    data = response.get_json()
    assert response.status_code == 200
    assert data["ok"] is True
    assert data["status"]["browser_channel_required"] is True
    assert data["status"]["status_text"] == "Portale ufficiale assistito PAT"
    assert data["status"]["environment_label"] == "Sessione assistita locale"


def test_api_acquisizione_status_ptt_forza_browser_ufficiale(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    studio_cfg = tmp_path / "config" / "studio.json"
    p12_path = tmp_path / "firma-test.p12"
    p12_path.write_bytes(b"fake-p12")

    gs = GestioneConfigStudio(str(studio_cfg))
    studio = gs.config
    studio.firma.p12_path = str(p12_path)
    studio.firma.backend_preferito = "p12"
    studio.firma.cf_avvocato = "RSSMRA80A01H501Z"
    gs.aggiorna(studio)

    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    app = create_app({**cfg, "STUDIO_CONFIG": str(studio_cfg)})
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.get("/api/portali/ptt/acquisizione/status", follow_redirects=True)

    data = response.get_json()
    assert response.status_code == 200
    assert data["ok"] is True
    assert data["status"]["browser_channel_required"] is True
    assert data["status"]["status_text"] == "Portale ufficiale assistito PTT / SIGIT"
    assert data["status"]["environment_label"] == "Sessione assistita locale"


def test_api_acquisizione_status_portali_browser_guided_restano_fuori_demo_senza_certificato(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        for portale, expected_status in (
            ("pdp", "Portale ufficiale assistito PDP"),
            ("pat", "Portale ufficiale assistito PAT"),
            ("ptt", "Portale ufficiale assistito PTT / SIGIT"),
        ):
            response = client.get(f"/api/portali/{portale}/acquisizione/status", follow_redirects=True)
            data = response.get_json()
            assert response.status_code == 200
            assert data["ok"] is True
            assert data["status"]["demo_mode"] is False
            assert data["status"]["browser_channel_required"] is True
            assert data["status"]["status_text"] == expected_status


def test_route_home_portali_mostra_link_acquisizione_guidata(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        for route in ("/polisWeb", "/pdp", "/pat", "/sigit"):
            _assert_react_shell(client.get(route, follow_redirects=True))
        superfici = {nome: client.get(f"/api/v1/ui/telematico/surface/{nome}").get_json() for nome in ("polisweb", "pat", "sigit")}

    # Ogni cabina porta all'acquisizione guidata del suo portale; il penale si lavora nella pagina PDP,
    # perché il PDP non ha servizi per i gestionali.
    for nome, attesa in (("polisweb", "/portali/pst/acquisizione"), ("pat", "/portali/pat/acquisizione"), ("sigit", "/portali/ptt/acquisizione")):
        assert attesa in {link["href"] for link in superfici[nome]["links"]}
    from web.blueprints.react_shell import _ROUTE_COMPONENTS

    componenti = dict(_ROUTE_COMPONENTS)
    assert componenti["/pdp"] == componenti["/portali/pdp/acquisizione"] == "src/components/penalePdp/PdpPenalePage.tsx"
    assert superfici["polisweb"]["surface"]["officialHref"] == "https://pst.giustizia.it/PST/it/services.page"
    assert {"Prepara deposito Formweb", "Moduli e allegati PAT"} <= {card["title"] for card in superfici["pat"]["operationCards"]}
    # Senza firma o Local Signer configurati la cabina PST lo dice in italiano, senza etichette tecniche.
    stati = {nome: superficie["channel"]["statusText"] for nome, superficie in superfici.items()}
    assert stati["polisweb"] == "Modalità dimostrativa: nessun accesso PST configurato"
    assert not any("fallback" in stato.lower() or "MODALITA DEMO" in stato for stato in stati.values())
    sorgenti = Path(__file__).resolve().parents[1] / "frontend" / "src" / "components"
    pat = (sorgenti / "patFormweb" / "PatPagina.tsx").read_text(encoding="utf-8")
    ptt = (sorgenti / "pttSigit" / "PttPagina.tsx").read_text(encoding="utf-8")
    assert "Portale dell’Avvocato</a>" in pat
    for voce in ("Area riservata PTT</a>", "Nuovo fascicolo tributario</a>", "Telecontenzioso</a>", "Consultazione pubblica e udienze</a>"):
        assert voce in ptt


def test_portale_acquisizione_wizard_renderizza_javascript_valido(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    if shutil.which("node") is None:
        pytest.skip("node non disponibile nel runner di test")

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    app = create_app(cfg)
    radice = Path(__file__).resolve().parents[1] / "web" / "static" / "react"
    manifest = json.loads((radice / ".vite" / "manifest.json").read_text(encoding="utf-8"))
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        pagine = [
            client.get(route, follow_redirects=True).data.decode("utf-8")
            for route in (
                "/portali/pst/acquisizione",
                "/portali/pdp/acquisizione",
                "/portali/pat/acquisizione",
                "/portali/ptt/acquisizione",
            )
        ]

    # Ogni pagina carica l'applicazione pubblicata e i pacchetti delle procedure sono JavaScript valido.
    pacchetti = {manifest["index.html"]["file"]}
    for body in pagine:
        trovato = re.search(r'data-iusentra-react-entry="/static/react/(assets/app-[^"?]+\.js)', body)
        assert trovato and trovato.group(1) == manifest["index.html"]["file"]
    for componente in ("src/components/TelematicoSurfacePage.tsx", "src/components/penalePdp/PdpPenalePage.tsx"):
        pacchetti.add(manifest[componente]["file"])
    for pacchetto in sorted(pacchetti):
        result = subprocess.run(["node", "--check", str(radice / pacchetto)], capture_output=True, text=True, timeout=60)
        assert result.returncode == 0, f"{pacchetto}: {result.stderr[:300]}"


def test_portale_wizard_mappa_fallback_sigp_come_manuale_assistita():
    # Giudice di Pace: il React cerca nel SIGP attraverso il PST (servizio JPW_SIGP) e dai risultati ricava parti
    # e controparti secondo il ruolo; se il registro non le indica restano quelle scritte dall'avvocato.
    pagina = (Path(__file__).resolve().parents[1] / "frontend" / "src" / "components" / "TelematicoSurfacePage.tsx").read_text(encoding="utf-8")
    assert "tabella_ministeriale: 'SIGP_GIUDICE_DI_PACE'," in pagina
    assert "servizio_pst_preferito: 'JPW_SIGP'," in pagina
    assert "const partiDettaglio = asList(row.parti_dettaglio).map(asRecord)" in pagina
    assert ".filter((item) => /convenuto|resistente|controparte/i.test(asText(item.tipo)))" in pagina
    assert "controparti: controparti.length ? controparti : (contropartiDaRuolo.length ? contropartiDaRuolo : query.controparte.split(/[;,]/)" in pagina


def test_route_pat_ricerca_reindirizza_al_wizard_guidato(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.post(
            "/pat/ricerca",
            data={"ufficio": "TARLZ", "numero_ricorso": "1876", "anno": "2026"},
            follow_redirects=True,
        )
        status_response = client.get("/api/portali/pat/acquisizione/status")

    _assert_react_shell(response)
    destinazione = urlsplit(response.history[0].headers["Location"])
    assert destinazione.path == "/portali/pat/acquisizione"
    assert parse_qs(destinazione.query) == {
        "ufficio": ["TARLZ"],
        "ufficio_codice": ["TARLZ"],
        "numero": ["1876"],
        "anno": ["2026"],
    }
    status = status_response.get_json()["status"]
    assert status["portale"] == "pat"
    assert status["assistant_required"] is True
    assert status["direct_allowed"] is False


def test_route_ptt_ricerca_reindirizza_al_wizard_guidato(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.post(
            "/sigit/ricerca",
            data={"commissione": "CPT030000", "numero_rgt": "1234", "anno_rgt": "2026"},
            follow_redirects=True,
        )
        status_response = client.get("/api/portali/ptt/acquisizione/status")

    _assert_react_shell(response)
    destinazione = urlsplit(response.history[0].headers["Location"])
    assert destinazione.path == "/portali/ptt/acquisizione"
    assert parse_qs(destinazione.query) == {
        "ufficio": ["CPT030000"],
        "ufficio_codice": ["CPT030000"],
        "numero": ["1234"],
        "anno": ["2026"],
    }
    status = status_response.get_json()["status"]
    assert status["portale"] == "ptt"
    assert status["assistant_required"] is True
    assert status["direct_allowed"] is False


def test_api_acquisizione_search_pst_p12_usa_backend_server_e_portali_assistiti_no(tmp_path, monkeypatch):
    from pct.auth import GestioneUtenti, RuoloUtente
    import pct.pdp as pdp_module
    import pct.pat as pat_module
    import pct.polisWeb as polisweb_module
    import pct.sigit as sigit_module
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    studio_cfg = tmp_path / "config" / "studio.json"
    p12_path = tmp_path / "firma-test.p12"
    p12_path.write_bytes(b"fake-p12")

    gs = GestioneConfigStudio(str(studio_cfg))
    studio = gs.config
    studio.firma.p12_path = str(p12_path)
    studio.firma.backend_preferito = "p12"
    studio.firma.cf_avvocato = "RSSMRA80A01H501Z"
    gs.aggiorna(studio)

    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    class _FakePstClient:
        def ricerca_fascicoli(self, **kwargs):
            return [
                FascicoloPolisWeb(
                    numero_rg="4521",
                    anno_rg=2026,
                    ruolo="CIVILE_COGNIZIONE",
                    stato="PENDENTE",
                    oggetto="Truffa contrattuale",
                    sezione="CIVILE",
                    giudice="Dott. Verdi",
                    data_iscrizione="2026-01-10",
                    data_udienza="2026-05-12",
                    parti=["Mario Rossi"],
                    note="",
                    codice_ufficio="0580010",
                    nome_ufficio="Tribunale di Palmi",
                )
            ]

    monkeypatch.setattr(polisweb_module, "crea_client", lambda demo=False: _FakePstClient())
    monkeypatch.setattr(
        pdp_module,
        "crea_client_pdp",
        lambda demo=False: (_ for _ in ()).throw(AssertionError("PDP resta assistito salvo manifest diretto verificato.")),
    )
    monkeypatch.setattr(
        pat_module,
        "crea_client_pat",
        lambda demo=False: (_ for _ in ()).throw(AssertionError("PAT non deve usare una ricerca live lato backend.")),
    )
    monkeypatch.setattr(
        sigit_module,
        "crea_client_sigit",
        lambda demo=False: (_ for _ in ()).throw(AssertionError("PTT non deve usare una ricerca live lato backend.")),
    )

    app = create_app({**cfg, "STUDIO_CONFIG": str(studio_cfg)})
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        ok_checks = [
            ("pst", {"ufficio_codice": "0580010", "numero": "4521", "anno": "2026"}),
        ]
        for portale, payload in ok_checks:
            response = client.post(
                f"/api/portali/{portale}/acquisizione/search",
                json=payload,
                follow_redirects=True,
            )
            data = response.get_json()
            assert response.status_code == 200
            assert data["ok"] is True
            assert len(data["results"]) == 1

        assisted_responses = {
            "pdp": client.post(
                "/api/portali/pdp/acquisizione/search",
                json={"ufficio_codice": "0580010", "numero": "4521", "anno": "2026"},
                follow_redirects=True,
            ),
            "pat": client.post(
                "/api/portali/pat/acquisizione/search",
                json={"ufficio_codice": "TARLZ", "numero": "1876", "anno": "2026"},
                follow_redirects=True,
            ),
            "ptt": client.post(
                "/api/portali/ptt/acquisizione/search",
                json={"ufficio_codice": "CPT030000", "numero": "1234", "anno": "2026"},
                follow_redirects=True,
            ),
        }

    for portale, response in assisted_responses.items():
        data = response.get_json()
        assert response.status_code == 200
        assert data["ok"] is False
        assert "ufficiale assistito" in data["errore"] or "Portale dell'Avvocato" in data["errore"] or "PTT / SIGIT" in data["errore"]


def test_api_acquisizione_search_pst_subpro_restituisce_messaggio_operativo(tmp_path, monkeypatch):
    from pct.auth import GestioneUtenti, RuoloUtente
    import pct.polisWeb as polisweb_module
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    studio_cfg = tmp_path / "config" / "studio.json"
    p12_path = tmp_path / "firma-test.p12"
    p12_path.write_bytes(b"fake-p12")

    gs = GestioneConfigStudio(str(studio_cfg))
    studio = gs.config
    studio.firma.p12_path = str(p12_path)
    studio.firma.backend_preferito = "p12"
    studio.firma.cf_avvocato = "RSSMRA80A01H501Z"
    gs.aggiorna(studio)

    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    class _FakePstClient:
        def ricerca_fascicoli(self, **kwargs):
            raise ConnectionError("Il PST ha restituito una SOAP Fault: SUBPRO | SOAP-ENV:Client")

    monkeypatch.setattr(polisweb_module, "crea_client", lambda demo=False: _FakePstClient())

    app = create_app({**cfg, "STUDIO_CONFIG": str(studio_cfg)})
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.post(
            "/api/portali/pst/acquisizione/search",
            json={"ufficio_codice": "0910401", "numero": "466", "anno": "2023"},
            follow_redirects=True,
        )

    data = response.get_json()
    assert response.status_code == 200
    assert data["ok"] is False
    assert "sotto-procedimento" in data["errore"]
    assert "SOAP-ENV" not in data["errore"]


def test_api_acquisizione_search_pst_marca_fascicolo_locale_da_aggiornare(tmp_path, monkeypatch):
    from pct.auth import GestioneUtenti, RuoloUtente
    import pct.polisWeb as polisweb_module
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    studio_cfg = tmp_path / "config" / "studio.json"
    p12_path = tmp_path / "firma-test.p12"
    p12_path.write_bytes(b"fake-p12")

    gs = GestioneConfigStudio(str(studio_cfg))
    studio = gs.config
    studio.firma.p12_path = str(p12_path)
    studio.firma.backend_preferito = "p12"
    studio.firma.cf_avvocato = "RSSMRA80A01H501Z"
    gs.aggiorna(studio)

    gestione_fascicoli = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo = gestione_fascicoli.nuovo(
        titolo="Montagnese c. Stillitano",
        tipo=TipoFascicolo.CIVILE,
        tribunale="Tribunale di Palmi",
        numero_rg="1025",
        anno_rg=2024,
        oggetto="Vendita di cose immobili",
        source="PST",
    )

    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    class _FakePstClient:
        def ricerca_fascicoli(self, **kwargs):
            return [
                FascicoloPolisWeb(
                    numero_rg="1025",
                    anno_rg=2024,
                    ruolo="CIVILE_COGNIZIONE",
                    stato="PENDENTE",
                    oggetto="Vendita di cose immobili",
                    codice_ufficio="0580010",
                    nome_ufficio="Tribunale di Palmi",
                    parti=["MONTAGNESE ELISABETTA"],
                )
            ]

    monkeypatch.setattr(polisweb_module, "crea_client", lambda demo=False: _FakePstClient())

    app = create_app({**cfg, "STUDIO_CONFIG": str(studio_cfg)})
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.post(
            "/api/portali/pst/acquisizione/search",
            json={"ufficio_codice": "0580010", "numero": "1025", "anno": "2024"},
            follow_redirects=True,
        )

    data = response.get_json()
    assert response.status_code == 200
    assert data["ok"] is True
    assert len(data["results"]) == 1
    row = data["results"][0]
    assert row["fascicolo_locale_id"] == fascicolo.id
    assert row["already_present"] is True
    assert row["suggested_mode"] == "update_existing"
    assert row["local_match"]["id"] == fascicolo.id
    assert row["local_match"]["titolo"] == "Montagnese c. Stillitano"


def test_api_acquisizione_local_matches_pst_arricchisce_risultati_local_signer(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gestione_fascicoli = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo = gestione_fascicoli.nuovo(
        titolo="Ricerca locale già acquisita",
        tipo=TipoFascicolo.CIVILE,
        tribunale="Tribunale di Palmi",
        numero_rg="1025",
        anno_rg=2024,
        source="PST",
    )

    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.post(
            "/api/portali/pst/acquisizione/local-matches",
            json={
                "results": [
                    {
                        "external_id": "0580010:1025:2024:CIVILE_COGNIZIONE",
                        "numero": "1025",
                        "anno": 2024,
                        "ufficio_codice": "0580010",
                        "ufficio_nome": "Tribunale di Palmi",
                        "procedimento": "CIVILE_COGNIZIONE",
                        "oggetto": "Vendita di cose immobili",
                    }
                ]
            },
            follow_redirects=True,
        )

    data = response.get_json()
    assert response.status_code == 200
    assert data["ok"] is True
    row = data["results"][0]
    assert row["fascicolo_locale_id"] == fascicolo.id
    assert row["already_present"] is True
    assert row["mapping_mode"] == "update_existing"
    assert row["local_match"]["titolo"] == "Ricerca locale già acquisita"


def test_acquisizione_pst_collega_fascicolo_esistente_con_iddfa_specifico(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gestione_fascicoli = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo_esim = gestione_fascicoli.nuovo(
        titolo="Esecuzione immobiliare A",
        tipo=TipoFascicolo.CIVILE,
        tribunale="Tribunale di Palmi",
        numero_rg="3441",
        anno_rg=2025,
        source="PST",
        source_external_id="0800570094:3441:2025:ESIM:dfa=DFA-ESIM-A:id=SIECIC-A",
        codice_ufficio_portale="0800570094",
        id_fascicolo_portale="SIECIC-A",
        tipo_registro="ESIM",
        registro_portale="ESIM",
        servizio_pst="JPW_SIECIC",
        id_dfa="DFA-ESIM-A",
    )
    fascicolo_altro = gestione_fascicoli.nuovo(
        titolo="Esecuzione immobiliare B",
        tipo=TipoFascicolo.CIVILE,
        tribunale="Tribunale di Palmi",
        numero_rg="3441",
        anno_rg=2025,
        source="PST",
        source_external_id="0800570094:3441:2025:ESIM:dfa=DFA-ESIM-B:id=SIECIC-B",
        codice_ufficio_portale="0800570094",
        id_fascicolo_portale="SIECIC-B",
        tipo_registro="ESIM",
        registro_portale="ESIM",
        servizio_pst="JPW_SIECIC",
        id_dfa="DFA-ESIM-B",
    )

    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    app = create_app(cfg)
    runtime = app.extensions["application_runtime_bundle"].telematico
    selection = runtime["serialize_portale_search_item"](
        "pst",
        FascicoloPolisWeb(
            numero_rg="3441",
            anno_rg=2025,
            ruolo="ESECUZIONE_IMMOBILIARE",
            stato="PENDENTE",
            oggetto="Pignoramento immobiliare",
            codice_ufficio="0800570094",
            nome_ufficio="Tribunale di Palmi",
            tipo_registro="ESIM",
            registro_portale="ESIM",
            servizio_pst="JPW_SIECIC",
            id_dfa="DFA-ESIM-B",
            id_fascicolo="SIECIC-B",
            ruolo_polisweb="CUS",
        ),
    )

    assert selection["external_id"] == "0800570094:3441:2025:ESIM:dfa=DFA-ESIM-B:id=SIECIC-B"
    with app.app_context():
        match = runtime["find_exact_fascicolo_locale_portale"]("pst", selection)

    assert match is not None
    assert match.id == fascicolo_altro.id
    assert match.id != fascicolo_esim.id


def test_api_portale_acquisizione_analyze_manual_mode_non_blocca_parti_mancanti(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.post(
            "/api/portali/pdp/acquisizione/analyze",
            json={
                "selection": {
                    "external_id": "manual:pdp:0580010:4521:2026:RGNR",
                    "numero": "4521",
                    "anno": 2026,
                    "ufficio_codice": "0580010",
                    "ufficio_nome": "Procura di Reggio Calabria",
                    "procedimento": "RGNR",
                    "oggetto": "Truffa",
                    "parti": [],
                    "controparti": [],
                    "manual_mode": True,
                    "payload": {
                        "numero_rg": "4521",
                        "anno_rg": 2026,
                        "tipo_registro": "RGNR",
                        "codice_ufficio": "0580010",
                        "nome_ufficio": "Procura di Reggio Calabria",
                        "manual_mode": True,
                    },
                },
                "preview": {
                    "identity": {
                        "numero": "4521",
                        "anno": 2026,
                        "ufficio_nome": "Procura di Reggio Calabria",
                        "ufficio_codice": "0580010",
                        "procedimento": "RGNR",
                        "stato": "",
                    },
                    "parti": [],
                    "controparti": [],
                    "eventi": [],
                    "documenti": [],
                    "depositi": [],
                    "counts": {
                        "parti": 0,
                        "documenti": 0,
                        "depositi": 0,
                        "eventi": 0,
                        "udienze": 0,
                        "provvedimenti": 0,
                    },
                },
                "mapping": {"mode": "create_new"},
                "options": {
                    "importa_parti": True,
                    "importa_documenti": False,
                    "importa_scadenze": False,
                    "importa_eventi": False,
                },
            },
            follow_redirects=True,
        )

    data = response.get_json()
    assert response.status_code == 200
    assert data["ok"] is True
    assert not any(item["label"] == "Parti non disponibili" for item in data["analysis"]["blockers"])
    assert any(item["label"] == "Parti da completare manualmente" for item in data["analysis"]["warnings"])


def test_api_portale_acquisizione_analyze_pst_pratica_esistente_non_blocca_parti_mancanti(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )
    gestione_fascicoli = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo = gestione_fascicoli.nuovo(
        titolo="RG 3173/2025",
        tipo=TipoFascicolo.CIVILE,
        tribunale="Ufficio del Giudice di Pace di Palmi",
        numero_rg="3173",
        anno_rg=2025,
        oggetto="Importazione PST",
    )

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.post(
            "/api/portali/pst/acquisizione/analyze",
            json={
                "selection": {
                    "external_id": "SIGP:3173:2025",
                    "numero": "3173",
                    "anno": 2025,
                    "ufficio_codice": "0800570152",
                    "ufficio_nome": "Ufficio del Giudice di Pace di Palmi",
                    "procedimento": "GDP",
                    "parti": [],
                    "controparti": [],
                    "payload": {
                        "numero_rg": "3173",
                        "anno_rg": 2025,
                        "ruolo": "GDP",
                        "codice_ufficio": "0800570152",
                        "nome_ufficio": "Ufficio del Giudice di Pace di Palmi",
                    },
                },
                "preview": {
                    "identity": {
                        "numero": "3173",
                        "anno": 2025,
                        "ufficio_nome": "Ufficio del Giudice di Pace di Palmi",
                        "ufficio_codice": "0800570152",
                    },
                    "parti": [],
                    "controparti": [],
                    "documenti": [
                        {"id_documento": "DOC-3173", "nome": "Atto_2767510.pdf", "id_cat": "2767510"}
                    ],
                    "depositi": [],
                    "counts": {"parti": 0, "documenti": 1, "depositi": 0, "eventi": 0, "udienze": 0},
                },
                "options": {
                    "importa_parti": True,
                    "importa_documenti": True,
                    "importa_eventi": False,
                    "importa_scadenze": False,
                },
                "mapping": {"mode": "update_existing", "target_fascicolo_id": fascicolo.id},
            },
            follow_redirects=True,
        )

    data = response.get_json()
    assert response.status_code == 200
    assert data["ok"] is True
    assert not any(item["label"] == "Parti non disponibili" for item in data["analysis"]["blockers"])
    assert any(item["label"] == "Parti non esposte dal portale" for item in data["analysis"]["warnings"])


def test_api_portale_acquisizione_import_pdp_via_local_signer_non_richiede_certificato_server(tmp_path, monkeypatch):
    from pct.auth import GestioneUtenti, RuoloUtente
    import pct.pdp as pdp_module
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    studio_cfg = tmp_path / "config" / "studio.json"
    dll_path = tmp_path / "bit4xpki.dll"
    dll_path.write_bytes(b"fake-dll")

    gs = GestioneConfigStudio(str(studio_cfg))
    studio = gs.config
    studio.firma.pkcs11_library = str(dll_path)
    studio.firma.backend_preferito = "pkcs11"
    studio.firma.cf_avvocato = "RSSMRA80A01H501Z"
    gs.aggiorna(studio)

    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    def _crea_client_non_atteso(*args, **kwargs):
        raise AssertionError("crea_client_pdp non deve essere usato in modalità Local Signer.")

    monkeypatch.setattr(pdp_module, "crea_client_pdp", _crea_client_non_atteso)

    app = create_app({**cfg, "STUDIO_CONFIG": str(studio_cfg)})
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.post(
            "/api/portali/pdp/acquisizione/import",
            json={
                "selection": {
                    "external_id": "0580010:4521:2026:RGNR",
                    "numero": "4521",
                    "anno": 2026,
                    "ufficio_codice": "0580010",
                    "ufficio_nome": "Procura di Reggio Calabria",
                    "procedimento": "RGNR",
                    "stato": "PENDENTE",
                    "oggetto": "Truffa",
                    "parti": ["Mario Rossi"],
                    "controparti": ["Parte Offesa"],
                    "payload": {
                        "numero_rg": "4521",
                        "anno_rg": 2026,
                        "tipo_registro": "RGNR",
                        "fase": "INDAGINI",
                        "stato": "PENDENTE",
                        "reato": "Truffa",
                        "sezione": "GIP",
                        "giudice": "Giudice Penale",
                        "data_iscrizione": "2026-03-01",
                        "data_udienza": "2026-06-20",
                        "imputati": ["Mario Rossi"],
                        "parti_offese": ["Parte Offesa"],
                        "codice_ufficio": "0580010",
                        "nome_ufficio": "Procura di Reggio Calabria",
                    },
                },
                "preview": {
                    "identity": {
                        "numero": "4521",
                        "anno": 2026,
                        "ufficio_nome": "Procura di Reggio Calabria",
                        "ufficio_codice": "0580010",
                        "procedimento": "RGNR",
                        "stato": "PENDENTE",
                        "data_udienza": "2026-06-20",
                    },
                    "parti": ["Mario Rossi"],
                    "controparti": ["Parte Offesa"],
                    "eventi": [],
                    "documenti": [],
                    "depositi": [],
                    "counts": {
                        "parti": 2,
                        "documenti": 0,
                        "depositi": 0,
                        "eventi": 0,
                        "udienze": 0,
                        "provvedimenti": 0,
                    },
                },
                "mapping": {"mode": "create_new"},
                "options": {
                    "importa_parti": True,
                    "importa_documenti": False,
                    "importa_scadenze": False,
                    "importa_eventi": False,
                },
            },
            follow_redirects=True,
        )

    data = response.get_json()
    assert response.status_code == 200
    assert data["ok"] is True
    assert data["result"]["created"] is True
    assert data["result"]["id_fascicolo"]
    assert data["result"]["workflow_url"]


def test_api_portale_acquisizione_import_pdp_importa_file_raccolti_dal_browser(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.post(
            "/api/portali/pdp/acquisizione/import",
            json={
                "selection": {
                    "external_id": "0580010:4521:2026:RGNR",
                    "numero": "4521",
                    "anno": 2026,
                    "ufficio_codice": "0580010",
                    "ufficio_nome": "Procura di Reggio Calabria",
                    "procedimento": "RGNR",
                    "stato": "PENDENTE",
                    "oggetto": "Truffa",
                    "parti": ["Mario Rossi"],
                    "controparti": ["Parte Offesa"],
                    "payload": {
                        "numero_rg": "4521",
                        "anno_rg": 2026,
                        "tipo_registro": "RGNR",
                        "fase": "INDAGINI",
                        "stato": "PENDENTE",
                        "reato": "Truffa",
                        "sezione": "GIP",
                        "giudice": "Giudice Penale",
                        "data_iscrizione": "2026-03-01",
                        "data_udienza": "2026-06-20",
                        "imputati": ["Mario Rossi"],
                        "parti_offese": ["Parte Offesa"],
                        "codice_ufficio": "0580010",
                        "nome_ufficio": "Procura di Reggio Calabria",
                    },
                },
                "preview": {
                    "identity": {
                        "numero": "4521",
                        "anno": 2026,
                        "ufficio_nome": "Procura di Reggio Calabria",
                        "ufficio_codice": "0580010",
                        "procedimento": "RGNR",
                        "stato": "PENDENTE",
                        "oggetto": "Truffa",
                    },
                    "parti": ["Mario Rossi"],
                    "controparti": ["Parte Offesa"],
                    "difensori": [],
                    "eventi": [],
                    "documenti": [
                        {
                            "id_documento": "PDP-DOC-001",
                            "nome": "MemoriaDifensiva.pdf",
                            "tipo": "MEMORIA",
                            "tipo_atto": "MEMORIA",
                            "data_deposito": "2026-04-11",
                            "mittente": "Studio Rossi",
                            "dimensione_bytes": 128,
                            "disponibile": True,
                            "id_deposito": "BUSTA-PDP-001",
                            "id_deposito_esterno": "BUSTA-PDP-001",
                        }
                    ],
                    "depositi": [
                        {
                            "id_deposito": "BUSTA-PDP-001",
                            "id_deposito_esterno": "BUSTA-PDP-001",
                            "tipo_atto": "MEMORIA",
                            "data_deposito": "2026-04-11",
                            "mittente": "Studio Rossi",
                            "documenti": [
                                {
                                    "id_documento": "PDP-DOC-001",
                                    "nome": "MemoriaDifensiva.pdf",
                                    "tipo": "MEMORIA",
                                    "tipo_atto": "MEMORIA",
                                    "data_deposito": "2026-04-11",
                                    "mittente": "Studio Rossi",
                                    "dimensione_bytes": 128,
                                    "disponibile": True,
                                    "id_deposito": "BUSTA-PDP-001",
                                    "id_deposito_esterno": "BUSTA-PDP-001",
                                }
                            ],
                        }
                    ],
                    "counts": {
                        "parti": 2,
                        "documenti": 1,
                        "depositi": 1,
                        "eventi": 0,
                        "udienze": 0,
                        "provvedimenti": 0,
                    },
                },
                "mapping": {"mode": "create_new"},
                "options": {
                    "importa_parti": True,
                    "importa_documenti": True,
                    "importa_provvedimenti": False,
                    "importa_scadenze": False,
                    "importa_eventi": False,
                    "importa_udienze": False,
                    "mantieni_albero_originale": False,
                    "scarica_originale_portale": True,
                },
                "downloaded_files": [
                    {
                        "nome": "MemoriaDifensiva.pdf",
                        "contenuto_b64": base64.b64encode(b"%PDF-1.4 PDP browser download").decode("ascii"),
                        "origine": r"C:\\Users\\HelpdeskCSC4\\Downloads\\MemoriaDifensiva.pdf",
                        "data_documento": "2026-04-11",
                        "dimensione_bytes": 28,
                        "id_deposito_esterno": "BUSTA-PDP-001",
                        "id_documento_portale": "PDP-DOC-001",
                        "tipo_atto": "MEMORIA",
                    }
                ],
            },
            follow_redirects=True,
        )

    data = response.get_json()
    assert response.status_code == 200
    assert data["ok"] is True
    assert data["result"]["summary"]["documenti"] == 1
    assert data["result"]["summary"]["depositi"] == 1
    assert data["result"]["workflow_url"]

    gestione_fascicoli = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo = gestione_fascicoli.get(data["result"]["id_fascicolo"])
    assert fascicolo is not None
    assert fascicolo.source == "PDP"
    assert len(fascicolo.documenti) == 1
    assert fascicolo.documenti[0].nome == "MemoriaDifensiva.pdf"

    deposito = next((dep for dep in fascicolo.depositi_pct if dep.id_deposito_esterno == "BUSTA-PDP-001"), None)
    assert deposito is not None
    assert deposito.stato == "IMPORTATO_DA_PORTALE"
    assert deposito.fonte_portale == "PDP"
    assert deposito.documenti_portale
    assert deposito.documenti_portale[0]["id_documento"] == "PDP-DOC-001"
    assert deposito.documenti_ids
    assert fascicolo.documenti[0].id_deposito_pct == deposito.id


def test_route_importa_pdp_via_local_signer_non_richiede_certificato_server(tmp_path, monkeypatch):
    from pct.auth import GestioneUtenti, RuoloUtente
    import pct.pdp as pdp_module
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    studio_cfg = tmp_path / "config" / "studio.json"
    dll_path = tmp_path / "bit4xpki.dll"
    dll_path.write_bytes(b"fake-dll")

    gs = GestioneConfigStudio(str(studio_cfg))
    studio = gs.config
    studio.firma.pkcs11_library = str(dll_path)
    studio.firma.backend_preferito = "pkcs11"
    studio.firma.cf_avvocato = "RSSMRA80A01H501Z"
    gs.aggiorna(studio)

    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    def _crea_client_non_atteso(*args, **kwargs):
        raise AssertionError("crea_client_pdp non deve essere usato in modalita Local Signer.")

    def _importa_fascicolo_stub(self, fascicolo, gestione_fascicoli, gestione_clienti, avvocato):
        return SimpleNamespace(
            successo=True,
            id_fascicolo_locale="FASC-PDP-1",
            messaggio="Importazione PDP completata.",
            avvisi=[],
        )

    monkeypatch.setattr(pdp_module, "crea_client_pdp", _crea_client_non_atteso)
    monkeypatch.setattr(pdp_module.ClientPDP, "importa_fascicolo", _importa_fascicolo_stub)

    app = create_app({**cfg, "STUDIO_CONFIG": str(studio_cfg)})
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.post(
            "/pdp/importa",
            data={
                "demo_mode": "0",
                "numero_rg": "4521",
                "anno_rg": "2026",
                "tipo_registro": "RGNR",
                "fase": "INDAGINI_PRELIMINARI",
                "stato": "PENDENTE",
                "reato": "Truffa",
                "sezione": "GIP",
                "giudice": "GIUDICE TEST",
                "data_iscrizione": "2026-01-10",
                "data_udienza": "2026-06-20",
                "imputati_json": json.dumps(["Mario Rossi"]),
                "parti_offese_json": json.dumps(["Parte Offesa"]),
                "codice_ufficio": "0580010",
                "nome_ufficio": "Procura di Reggio Calabria",
            },
            follow_redirects=False,
        )

    assert response.status_code == 302
    assert "/fascicoli/FASC-PDP-1" in response.headers["Location"]


def test_route_importa_pat_via_local_signer_non_richiede_certificato_server(tmp_path, monkeypatch):
    from pct.auth import GestioneUtenti, RuoloUtente
    import pct.pat as pat_module
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    studio_cfg = tmp_path / "config" / "studio.json"
    dll_path = tmp_path / "bit4xpki.dll"
    dll_path.write_bytes(b"fake-dll")

    gs = GestioneConfigStudio(str(studio_cfg))
    studio = gs.config
    studio.firma.pkcs11_library = str(dll_path)
    studio.firma.backend_preferito = "pkcs11"
    studio.firma.cf_avvocato = "RSSMRA80A01H501Z"
    gs.aggiorna(studio)

    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    def _crea_client_non_atteso(*args, **kwargs):
        raise AssertionError("crea_client_pat non deve essere usato in modalita Local Signer.")

    def _importa_fascicolo_stub(self, fascicolo, gestione_fascicoli, gestione_clienti, avvocato):
        return SimpleNamespace(
            successo=True,
            id_fascicolo_locale="FASC-PAT-1",
            messaggio="Importazione PAT completata.",
            avvisi=[],
        )

    monkeypatch.setattr(pat_module, "crea_client_pat", _crea_client_non_atteso)
    monkeypatch.setattr(pat_module.ClientPAT, "importa_fascicolo", _importa_fascicolo_stub)

    app = create_app({**cfg, "STUDIO_CONFIG": str(studio_cfg)})
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.post(
            "/pat/importa",
            data={
                "demo_mode": "0",
                "numero_ricorso": "1876",
                "anno": "2026",
                "tipo": "RICORSO",
                "stato": "PENDENTE",
                "materia": "APPALTI",
                "sezione": "TAR LAZIO",
                "giudice_relatore": "RELATORE TEST",
                "data_deposito": "2026-02-10",
                "data_udienza": "2026-09-15",
                "oggetto": "Revoca aggiudicazione",
                "ricorrenti_json": json.dumps(["Alfa S.r.l."]),
                "resistenti_json": json.dumps(["Comune di Roma"]),
                "codice_ufficio": "TARLZ",
                "nome_ufficio": "TAR Lazio",
            },
            follow_redirects=False,
        )

    assert response.status_code == 302
    assert "/fascicoli/FASC-PAT-1" in response.headers["Location"]


def test_route_importa_sigit_via_local_signer_non_richiede_certificato_server(tmp_path, monkeypatch):
    from pct.auth import GestioneUtenti, RuoloUtente
    import pct.sigit as sigit_module
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    studio_cfg = tmp_path / "config" / "studio.json"
    dll_path = tmp_path / "bit4xpki.dll"
    dll_path.write_bytes(b"fake-dll")

    gs = GestioneConfigStudio(str(studio_cfg))
    studio = gs.config
    studio.firma.pkcs11_library = str(dll_path)
    studio.firma.backend_preferito = "pkcs11"
    studio.firma.cf_avvocato = "RSSMRA80A01H501Z"
    gs.aggiorna(studio)

    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    def _crea_client_non_atteso(*args, **kwargs):
        raise AssertionError("crea_client_sigit non deve essere usato in modalita Local Signer.")

    def _importa_fascicolo_stub(self, fascicolo, gestione_fascicoli, gestione_clienti, avvocato):
        return SimpleNamespace(
            successo=True,
            id_fascicolo_locale="FASC-PTT-1",
            messaggio="Importazione PTT completata.",
            avvisi=[],
        )

    monkeypatch.setattr(sigit_module, "crea_client_sigit", _crea_client_non_atteso)
    monkeypatch.setattr(sigit_module.ClientSIGIT, "importa_fascicolo", _importa_fascicolo_stub)

    app = create_app({**cfg, "STUDIO_CONFIG": str(studio_cfg)})
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.post(
            "/sigit/importa",
            data={
                "demo_mode": "0",
                "numero_rgt": "1234",
                "anno_rgt": "2026",
                "tipo": "RICORSO",
                "stato": "PENDENTE",
                "materia": "IVA",
                "sezione": "CGT I grado",
                "giudice_relatore": "RELATORE TEST",
                "data_deposito": "2026-03-12",
                "data_udienza": "2026-10-01",
                "oggetto_controversia": "Accertamento IVA",
                "valore_controversia": "15000",
                "ricorrenti_json": json.dumps(["Mario Rossi"]),
                "resistenti_json": json.dumps(["Agenzia delle Entrate"]),
                "codice_commissione": "CPT030000",
                "nome_commissione": "Corte di Giustizia Tributaria di primo grado di Catanzaro",
            },
            follow_redirects=False,
        )

    assert response.status_code == 302
    assert "/fascicoli/FASC-PTT-1" in response.headers["Location"]


def test_api_portale_acquisizione_import_pst_importa_file_reali_e_salva_albero(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    gestione_fascicoli = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo = gestione_fascicoli.nuovo(
        titolo="RG 1025/2024",
        tipo=TipoFascicolo.CIVILE,
        tribunale="Tribunale di Palmi",
        numero_rg="1025",
        anno_rg=2024,
        oggetto="Vendita di cose immobili",
    )

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.post(
            "/api/portali/pst/acquisizione/import",
            json={
                "selection": {
                    "external_id": "0580010:1025:2024:RG",
                    "numero": "1025",
                    "anno": 2024,
                    "ufficio_codice": "0580010",
                    "ufficio_nome": "Tribunale di Palmi",
                    "procedimento": "GENERALE DEGLI AFFARI CIVILI CONTENZIOSI",
                    "stato": "PROCEDIMENTO DEFINITO",
                    "oggetto": "Vendita di cose immobili",
                    "parti": ["MONTAGNESE ELISABETTA", "STILLITANO FRANCESCO"],
                    "controparti": [],
                    "payload": {
                        "numero_rg": "1025",
                        "anno_rg": 2024,
                        "ruolo": "GENERALE DEGLI AFFARI CIVILI CONTENZIOSI",
                        "stato": "PROCEDIMENTO DEFINITO",
                        "oggetto": "Vendita di cose immobili",
                        "sezione": "CIVILE",
                        "data_iscrizione": "2024-09-05",
                        "parti": ["MONTAGNESE ELISABETTA", "STILLITANO FRANCESCO"],
                        "codice_ufficio": "0580010",
                        "nome_ufficio": "Tribunale di Palmi",
                    },
                },
                "preview": {
                    "identity": {
                        "numero": "1025",
                        "anno": 2024,
                        "ufficio_nome": "Tribunale di Palmi",
                        "ufficio_codice": "0580010",
                        "procedimento": "GENERALE DEGLI AFFARI CIVILI CONTENZIOSI",
                        "stato": "PROCEDIMENTO DEFINITO",
                    },
                    "parti": ["MONTAGNESE ELISABETTA", "STILLITANO FRANCESCO"],
                    "controparti": [],
                    "difensori": [],
                    "eventi": [],
                    "documenti": [
                        {
                            "id_documento": "DOC-VERBALE-1",
                            "nome": "VerbaleUdienza_29740536.pdf.p7m",
                            "tipo": "VERBALE",
                            "tipo_atto": "VerbaleUdienza",
                            "data_deposito": "2025-01-21",
                            "mittente": "cancelleria@tribunale.giustiziapec.it",
                            "id_deposito": "BUSTA-PST-001",
                            "id_cat": "CAT-001",
                            "modalita_documento_portale": "copia",
                            "original_documento_portale": False,
                        },
                        {
                            "id_documento": "DOC-ORDINANZA-2",
                            "nome": "Ordinanza_29740537.pdf",
                            "tipo": "ORDINANZA",
                            "tipo_atto": "Ordinanza",
                            "data_deposito": "2025-01-22",
                            "mittente": "cancelleria@tribunale.giustiziapec.it",
                            "id_deposito": "BUSTA-PST-002",
                            "id_cat": "CAT-002",
                            "modalita_documento_portale": "originale",
                            "original_documento_portale": True,
                        },
                    ],
                    "depositi": [
                        {
                            "id_deposito": "BUSTA-PST-001",
                            "tipo_atto": "VerbaleUdienza",
                            "data_deposito": "2025-01-21",
                            "mittente": "cancelleria@tribunale.giustiziapec.it",
                            "documenti": [
                                {
                                    "id_documento": "DOC-VERBALE-1",
                                    "nome": "VerbaleUdienza_29740536.pdf.p7m",
                                    "tipo": "VERBALE",
                                    "tipo_atto": "VerbaleUdienza",
                                    "data_deposito": "2025-01-21",
                                    "mittente": "cancelleria@tribunale.giustiziapec.it",
                                    "id_deposito": "BUSTA-PST-001",
                                    "id_cat": "CAT-001",
                                }
                            ],
                        },
                        {
                            "id_deposito": "BUSTA-PST-002",
                            "tipo_atto": "Ordinanza",
                            "data_deposito": "2025-01-22",
                            "mittente": "cancelleria@tribunale.giustiziapec.it",
                            "documenti": [
                                {
                                    "id_documento": "DOC-ORDINANZA-2",
                                    "nome": "Ordinanza_29740537.pdf",
                                    "tipo": "ORDINANZA",
                                    "tipo_atto": "Ordinanza",
                                    "data_deposito": "2025-01-22",
                                    "mittente": "cancelleria@tribunale.giustiziapec.it",
                                    "id_deposito": "BUSTA-PST-002",
                                    "id_cat": "CAT-002",
                                    "modalita_documento_portale": "originale",
                                    "original_documento_portale": True,
                                }
                            ],
                        },
                    ],
                    "counts": {
                        "parti": 2,
                        "difensori": 0,
                        "eventi": 0,
                        "udienze": 0,
                        "documenti": 2,
                        "provvedimenti": 0,
                        "depositi": 2,
                        "esiti": 0,
                    },
                },
                "options": {
                    "importa_dati_pratica": True,
                    "importa_parti": True,
                    "importa_difensori": False,
                    "importa_eventi": False,
                    "importa_udienze": False,
                    "importa_scadenze": False,
                    "importa_documenti": True,
                    "importa_provvedimenti": True,
                    "importa_cronologia_depositi": True,
                    "importa_esiti_telematici": False,
                    "solo_nuovi": True,
                    "aggiorna_pratica_esistente": True,
                    "sovrascrivi_solo_vuoti": True,
                    "non_toccare_note_interne": True,
                    "non_duplicare_documenti": True,
                    "conserva_log_origine_pst": True,
                    "mantieni_albero_originale": True,
                },
                "mapping": {
                    "mode": "attach_existing",
                    "target_fascicolo_id": fascicolo.id,
                    "procedimento": "GENERALE DEGLI AFFARI CIVILI CONTENZIOSI",
                    "materia": "Civile",
                    "grado": "Primo grado",
                },
                "downloaded_files": [
                    {
                        "nome": "VerbaleUdienza_29740536.pdf.p7m",
                        "contenuto_b64": base64.b64encode(b"fake-signed-verbale").decode("ascii"),
                        "content_type": "application/pkcs7-mime",
                        "data_documento": "2025-01-21",
                        "origine": "pst:JPW_SICID:DOC-VERBALE-1",
                        "id_deposito_esterno": "BUSTA-PST-001",
                        "id_documento_portale": "DOC-VERBALE-1",
                        "tipo_atto": "VerbaleUdienza",
                        "tipo": "VERBALE",
                        "id_cat": "CAT-001",
                        "modalita_documento_portale": "originale",
                        "original_documento_portale": True,
                    },
                    {
                        "nome": "Ordinanza_29740537.pdf",
                        "contenuto_b64": base64.b64encode(b"fake-ordinanza").decode("ascii"),
                        "content_type": "application/pdf",
                        "data_documento": "2025-01-22",
                        "origine": "pst:JPW_SICID:DOC-ORDINANZA-2",
                        "id_deposito_esterno": "BUSTA-PST-002",
                        "id_documento_portale": "DOC-ORDINANZA-2",
                        "tipo_atto": "Ordinanza",
                        "tipo": "ORDINANZA",
                        "id_cat": "CAT-002",
                        "modalita_documento_portale": "copia",
                        "original_documento_portale": False,
                    }
                ],
            },
            follow_redirects=True,
        )

    data = response.get_json()
    assert response.status_code == 200
    assert data["ok"] is True
    assert data["redirect_url"] == f"/fascicoli/{fascicolo.id}#sezione-documenti-fascicolo"
    assert data["fascicolo_url"] == f"/fascicoli/{fascicolo.id}"
    assert data["documenti_url"] == f"/fascicoli/{fascicolo.id}#sezione-documenti-fascicolo"
    assert data["result"]["redirect_url"] == f"/fascicoli/{fascicolo.id}#sezione-documenti-fascicolo"
    assert data["result"]["summary"]["documenti"] == 2
    assert data["result"]["summary"]["redirect_url"] == f"/fascicoli/{fascicolo.id}#sezione-documenti-fascicolo"
    assert data["result"]["summary"]["fascicolo_url"] == f"/fascicoli/{fascicolo.id}"
    assert data["result"]["summary"]["albero_originale_salvato"] is True
    assert data["result"]["summary"]["modalita_documento_portale"] == "mista"

    gestione_fascicoli_reload = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo_reload = gestione_fascicoli_reload.get(fascicolo.id)
    assert fascicolo_reload is not None
    assert fascicolo_reload.stato == StatoFascicolo.DEFINITO
    assert fascicolo_reload.source_snapshot["portale"] == "PST"
    assert fascicolo_reload.source_snapshot["counts"]["documenti"] == 2
    assert fascicolo_reload.source_snapshot["parti"] == ["MONTAGNESE ELISABETTA", "STILLITANO FRANCESCO"]
    assert len(fascicolo_reload.documenti) == 2
    assert len(fascicolo_reload.depositi_pct) == 2
    doc = next(item for item in fascicolo_reload.documenti if item.id_documento_portale == "DOC-VERBALE-1")
    ordinanza = next(item for item in fascicolo_reload.documenti if item.id_documento_portale == "DOC-ORDINANZA-2")
    assert doc.nome.endswith(".p7m")
    #  Il contenuto di prova non e' una vera busta CAdES: IUSENTRA verifica la
    #  firma sui byte e non si fida dell'estensione, quindi il documento non
    #  deve risultare firmato. Marcarlo firmato per il solo nome del file
    #  significherebbe dichiarare valida una firma inesistente.
    assert doc.firmato is False
    assert doc.tipo == TipoDocumento.VERBALE
    assert doc.data_documento == "2025-01-21"
    assert doc.data_deposito_portale == "2025-01-21"
    assert "Copia di consultazione" in doc.tags
    assert "Documenti fascicolo" in doc.tags
    assert "VerbaleUdienza" in doc.tags
    assert "VerbaleUdienza" in doc.tags
    assert re.search(r"Importato da PolisWeb / PST il \d{2}/\d{2}/\d{4}", doc.note or "")
    assert "Originale firmato" in ordinanza.tags
    assert "Copia di consultazione" not in ordinanza.tags
    depositi_by_external_id = {item.id_deposito_esterno: item for item in fascicolo_reload.depositi_pct}
    assert depositi_by_external_id["BUSTA-PST-001"].documenti_ids == [doc.id]
    assert depositi_by_external_id["BUSTA-PST-002"].documenti_ids == [ordinanza.id]

    albero_root = Path(cfg["PST_IMPORT_DIR"]) / "_alberi_originali" / fascicolo.id
    assert albero_root.exists()
    assert any(path.is_file() for path in albero_root.rglob("*"))

    import_log_path = tmp_path / "portale" / "import_log.json"
    assert import_log_path.exists()
    import_rows = json.loads(import_log_path.read_text(encoding="utf-8"))
    assert any(
        str(row.get("id") or "").strip() == data["result"]["import_log_id"]
        and str(row.get("portale") or "").strip() == "PST"
        for row in import_rows
    )


def test_api_portale_acquisizione_import_pst_rispetta_classificazione_per_singola_riga(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    ).crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )
    app = create_app(cfg)
    with app.test_client() as client:
        client.post("/login", data={"username": "avvocato", "password": "Avv12345!"})
        response = client.post(
            "/api/portali/pst/acquisizione/import",
            json={
                "selection": {
                    "external_id": "024116:1084:2026:RG",
                    "numero": "1084",
                    "anno": 2026,
                    "ufficio_codice": "024116",
                    "ufficio_nome": "Tribunale di Vicenza",
                    "procedimento": "CIVILE",
                    "parti": ["MARCHETTI LUCIA"],
                    "payload": {
                        "numero_rg": "1084",
                        "anno_rg": 2026,
                        "codice_ufficio": "024116",
                        "nome_ufficio": "Tribunale di Vicenza",
                        "parti_dettaglio": [{"nome": "MARCHETTI LUCIA", "tipo": "Assistito"}],
                    },
                },
                "preview": {
                    "identity": {
                        "numero": "1084",
                        "anno": 2026,
                        "ufficio_nome": "Tribunale di Vicenza",
                        "ufficio_codice": "024116",
                        "procedimento": "CIVILE",
                        "data_udienza": "",
                    },
                    "parti": ["MARCHETTI LUCIA"],
                    "parti_dettaglio": [{"nome": "MARCHETTI LUCIA", "tipo": "Assistito"}],
                    "eventi": [
                        {
                            "label": "Provvedimento selezionato",
                            "data": "2026-10-10",
                            "tipo": "evento",
                            "classificazione_importazione": "Provvedimento",
                        }
                    ],
                    "udienze": [
                        {
                            "label": "Rinvio selezionato",
                            "data": "2026-10-11",
                            "tipo": "udienza",
                            "classificazione_importazione": "Rinvio",
                        }
                    ],
                    "comunicazioni": [
                        {
                            "id": "COM-1084",
                            "oggetto": "Termine selezionato",
                            "data": "2026-10-12",
                            "classificazione_importazione": "Termine/scadenza",
                        }
                    ],
                    "istanze": [
                        {
                            "id": "IST-1084",
                            "oggetto": "Comunicazione selezionata",
                            "data": "2026-10-13",
                            "classificazione_importazione": "Comunicazione",
                        }
                    ],
                    "depositi_telematici": [
                        {
                            "id": "DEP-1084",
                            "tipo_atto": "Deposito selezionato",
                            "data": "2026-10-14",
                            "classificazione_importazione": "Evento",
                        }
                    ],
                    "documenti": [],
                    "depositi": [],
                    "counts": {"parti": 1, "eventi": 1, "udienze": 1, "comunicazioni": 1, "istanze": 1, "esiti": 1, "documenti": 0, "depositi": 0},
                },
                "options": {
                    "importa_dati_pratica": True,
                    "importa_parti": True,
                    "importa_documenti": False,
                    "importa_provvedimenti": False,
                    "importa_eventi": True,
                    "importa_udienze": True,
                    "importa_scadenze": False,
                    "importa_esiti_telematici": True,
                    "importa_cronologia_depositi": True,
                },
                "mapping": {"mode": "create_new", "procedimento": "CIVILE", "materia": "Civile", "grado": "Primo grado"},
                # Un file locale non viene importato perché l'opzione documenti è disattivata;
                # segnala però al runtime che il canale PST è quello locale, mai il client remoto.
                "downloaded_files": [
                    {
                        "nome": "traccia-canale-locale.txt",
                        "contenuto_b64": base64.b64encode(b"canale locale di test").decode("ascii"),
                    }
                ],
            },
        )

    data = response.get_json()
    assert response.status_code == 200
    assert data["ok"] is True
    fascicolo = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    ).get(data["id_fascicolo"])
    assert fascicolo is not None
    activities = {activity.titolo: activity.tipo for activity in fascicolo.attivita}
    assert activities["Provvedimento selezionato"] == TipoAttivita.PROVVEDIMENTO
    assert activities["Rinvio selezionato"] == TipoAttivita.RINVIO
    assert activities["Termine selezionato"] == TipoAttivita.TERMINE_SCADENZA
    assert activities["Comunicazione selezionata"] == TipoAttivita.COMUNICAZIONE_CANCELLERIA
    assert activities["Deposito selezionato"] == TipoAttivita.ALTRO
    assert all(activity.tipo != TipoAttivita.UDIENZA for activity in fascicolo.attivita)


def test_api_portale_acquisizione_import_pst_blocca_catalogo_senza_file(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)

    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    gestione_fascicoli = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo = gestione_fascicoli.nuovo(
        titolo="RG 1025/2024",
        tipo=TipoFascicolo.CIVILE,
        tribunale="Tribunale di Palmi",
        numero_rg="1025",
        anno_rg=2024,
        oggetto="Vendita di cose immobili",
    )

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.post(
            "/api/portali/pst/acquisizione/import",
            json={
                "selection": {
                    "external_id": "0580010:1025:2024:RG",
                    "numero": "1025",
                    "anno": 2024,
                    "ufficio_codice": "0580010",
                    "ufficio_nome": "Tribunale di Palmi",
                    "procedimento": "GENERALE DEGLI AFFARI CIVILI CONTENZIOSI",
                    "stato": "PROCEDIMENTO DEFINITO",
                    "oggetto": "Vendita di cose immobili",
                    "parti": ["MONTAGNESE ELISABETTA", "STILLITANO FRANCESCO"],
                    "controparti": [],
                    "payload": {
                        "numero_rg": "1025",
                        "anno_rg": 2024,
                        "ruolo": "GENERALE DEGLI AFFARI CIVILI CONTENZIOSI",
                        "stato": "PROCEDIMENTO DEFINITO",
                        "oggetto": "Vendita di cose immobili",
                        "sezione": "CIVILE",
                        "data_iscrizione": "2024-09-05",
                        "parti": ["MONTAGNESE ELISABETTA", "STILLITANO FRANCESCO"],
                        "codice_ufficio": "0580010",
                        "nome_ufficio": "Tribunale di Palmi",
                    },
                },
                "preview": {
                    "identity": {
                        "numero": "1025",
                        "anno": 2024,
                        "ufficio_nome": "Tribunale di Palmi",
                        "ufficio_codice": "0580010",
                        "procedimento": "GENERALE DEGLI AFFARI CIVILI CONTENZIOSI",
                        "stato": "PROCEDIMENTO DEFINITO",
                    },
                    "parti": ["MONTAGNESE ELISABETTA", "STILLITANO FRANCESCO"],
                    "controparti": [],
                    "difensori": [],
                    "eventi": [],
                    "documenti": [
                        {
                            "id_documento": "DOC-VERBALE-1",
                            "nome": "VerbaleUdienza_29740536.pdf.p7m",
                            "tipo": "VERBALE",
                            "tipo_atto": "VerbaleUdienza",
                            "data_deposito": "2025-01-21",
                            "mittente": "cancelleria@tribunale.giustiziapec.it",
                            "id_deposito": "BUSTA-PST-001",
                            "id_cat": "CAT-001",
                        }
                    ],
                    "depositi": [
                        {
                            "id_deposito": "BUSTA-PST-001",
                            "tipo_atto": "VerbaleUdienza",
                            "data_deposito": "2025-01-21",
                            "mittente": "cancelleria@tribunale.giustiziapec.it",
                            "documenti": [
                                {
                                    "id_documento": "DOC-VERBALE-1",
                                    "nome": "VerbaleUdienza_29740536.pdf.p7m",
                                    "tipo": "VERBALE",
                                    "tipo_atto": "VerbaleUdienza",
                                    "data_deposito": "2025-01-21",
                                    "mittente": "cancelleria@tribunale.giustiziapec.it",
                                    "id_deposito": "BUSTA-PST-001",
                                    "id_cat": "CAT-001",
                                }
                            ],
                        }
                    ],
                    "counts": {
                        "parti": 2,
                        "difensori": 0,
                        "eventi": 0,
                        "udienze": 0,
                        "documenti": 1,
                        "provvedimenti": 0,
                        "depositi": 1,
                        "esiti": 0,
                    },
                },
                "options": {
                    "importa_dati_pratica": True,
                    "importa_parti": True,
                    "importa_difensori": False,
                    "importa_eventi": False,
                    "importa_udienze": False,
                    "importa_scadenze": False,
                    "importa_documenti": True,
                    "importa_provvedimenti": True,
                    "importa_cronologia_depositi": True,
                    "importa_esiti_telematici": False,
                    "solo_nuovi": True,
                    "aggiorna_pratica_esistente": True,
                    "sovrascrivi_solo_vuoti": True,
                    "non_toccare_note_interne": True,
                    "non_duplicare_documenti": True,
                    "conserva_log_origine_pst": True,
                    "mantieni_albero_originale": False,
                },
                "mapping": {
                    "mode": "attach_existing",
                    "target_fascicolo_id": fascicolo.id,
                    "procedimento": "GENERALE DEGLI AFFARI CIVILI CONTENZIOSI",
                    "materia": "Civile",
                    "grado": "Primo grado",
                },
                "downloaded_files": [],
            },
            follow_redirects=True,
        )

    data = response.get_json()
    assert response.status_code == 200
    assert data["ok"] is False
    assert "non sono arrivati file reali" in data["errore"]
    assert "solo catalogo o metadati" in data["errore"]

    gestione_fascicoli_reload = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo_reload = gestione_fascicoli_reload.get(fascicolo.id)
    assert fascicolo_reload is not None
    assert len(fascicolo_reload.documenti) == 0
    assert len(fascicolo_reload.depositi_pct) == 0


def test_api_portale_acquisizione_import_pst_prima_pratica_non_crea_vuoto_senza_file(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.post(
            "/api/portali/pst/acquisizione/import",
            json={
                "selection": {
                    "external_id": "0580010:63:2025:RG",
                    "numero": "63",
                    "anno": 2025,
                    "ufficio_codice": "0580010",
                    "ufficio_nome": "Tribunale di Roma",
                    "procedimento": "GENERALE DEGLI AFFARI CIVILI CONTENZIOSI",
                    "oggetto": "Test prima importazione",
                    "parti": ["ROSSI MARIO"],
                    "controparti": [],
                    "payload": {
                        "numero_rg": "63",
                        "anno_rg": 2025,
                        "ruolo": "GENERALE DEGLI AFFARI CIVILI CONTENZIOSI",
                        "oggetto": "Test prima importazione",
                        "parti": ["ROSSI MARIO"],
                        "codice_ufficio": "0580010",
                        "nome_ufficio": "Tribunale di Roma",
                    },
                },
                "preview": {
                    "identity": {
                        "numero": "63",
                        "anno": 2025,
                        "ufficio_nome": "Tribunale di Roma",
                        "ufficio_codice": "0580010",
                    },
                    "parti": ["ROSSI MARIO"],
                    "controparti": [],
                    "documenti": [
                        {
                            "id_documento": "DOC-ROMA-63",
                            "nome": "Atto_63_2025.pdf",
                            "tipo": "ATTO PRINCIPALE",
                            "tipo_atto": "Atto",
                            "data_deposito": "2025-01-15",
                            "id_deposito": "BUSTA-ROMA-63",
                            "id_cat": "CAT-ROMA-63",
                        }
                    ],
                    "depositi": [],
                    "counts": {
                        "parti": 1,
                        "documenti": 1,
                        "depositi": 0,
                        "eventi": 0,
                        "udienze": 0,
                    },
                },
                "options": {
                    "importa_dati_pratica": True,
                    "importa_parti": True,
                    "importa_eventi": False,
                    "importa_scadenze": False,
                    "importa_documenti": True,
                    "importa_cronologia_depositi": True,
                    "mantieni_albero_originale": False,
                },
                "mapping": {"mode": "create_new"},
                "downloaded_files": [],
            },
            follow_redirects=True,
        )

    data = response.get_json()
    assert response.status_code == 200
    assert data["ok"] is False
    assert "non sono arrivati file reali" in data["errore"]

    gestione_fascicoli_reload = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    assert gestione_fascicoli_reload.tutti() == []


def test_api_portale_acquisizione_import_pst_parziale_aggiorna_pratica_esistente(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    gestione_fascicoli = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo = gestione_fascicoli.nuovo(
        titolo="RG 274/2026 - Usucapione",
        tipo=TipoFascicolo.CIVILE,
        tribunale="Tribunale di Palmi",
        numero_rg="274",
        anno_rg=2026,
        oggetto="Usucapione",
    )
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    hearing_day = date.today() + timedelta(days=40)
    pdf_buffer = io.BytesIO()
    pdf = canvas.Canvas(pdf_buffer, pagesize=A4)
    pdf.drawString(72, 790, "Tribunale di Palmi")
    pdf.drawString(72, 770, "Decreto di fissazione udienza")
    pdf.drawString(
        72,
        750,
        f"Il giudice fissa l'udienza in presenza per il {hearing_day.strftime('%d/%m/%Y')} alle ore 10:15.",
    )
    pdf.save()
    decreto_pdf = pdf_buffer.getvalue()

    preview_documenti = [
        {
            "id_documento": "DOC-DECRETO-35052610",
            "nome": "Decreto_35052610.pdf",
            "tipo": "Decreto",
            "tipo_atto": "Decreto",
            "data_deposito": "2026-05-07",
            "mittente": "RUSCIO EMANUELA",
            "id_deposito": "BUSTA-PST-274",
            "id_cat": "35052610",
        },
        {
            "id_documento": "DOC-ATTO-34341272",
            "nome": "AttoNonCodificato_34341272.pdf",
            "tipo": "AttoNonCodificato",
            "tipo_atto": "AttoNonCodificato",
            "data_deposito": "2026-03-09",
            "mittente": "MONTAGNESE ROBERTO",
            "id_deposito": "BUSTA-PST-274",
            "id_cat": "34341272",
        },
    ]

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.post(
            "/api/portali/pst/acquisizione/import",
            json={
                "selection": {
                    "external_id": "0580010:274:2026:RG",
                    "numero": "274",
                    "anno": 2026,
                    "ufficio_codice": "0580010",
                    "ufficio_nome": "Tribunale di Palmi",
                    "procedimento": "GENERALE DEGLI AFFARI CIVILI CONTENZIOSI",
                    "stato": "Attesa Esito Udienza Prima Comp. / Trattazione (art. 183)",
                    "oggetto": "Usucapione",
                    "parti": ["MONTAGNESE ROBERTO"],
                    "controparti": [],
                    "payload": {
                        "numero_rg": "274",
                        "anno_rg": 2026,
                        "ruolo": "GENERALE DEGLI AFFARI CIVILI CONTENZIOSI",
                        "stato": "Attesa Esito Udienza Prima Comp. / Trattazione (art. 183)",
                        "oggetto": "Usucapione",
                        "data_iscrizione": "2026-03-07",
                        "codice_ufficio": "0580010",
                        "nome_ufficio": "Tribunale di Palmi",
                    },
                },
                "preview": {
                    "identity": {
                        "numero": "274",
                        "anno": 2026,
                        "ufficio_nome": "Tribunale di Palmi",
                        "ufficio_codice": "0580010",
                        "procedimento": "GENERALE DEGLI AFFARI CIVILI CONTENZIOSI",
                        "stato": "Attesa Esito Udienza Prima Comp. / Trattazione (art. 183)",
                        "oggetto": "Usucapione",
                        "data_iscrizione": "2026-03-07",
                    },
                    "parti": ["MONTAGNESE ROBERTO"],
                    "controparti": [],
                    "difensori": [],
                    "eventi": [],
                    "documenti": preview_documenti,
                    "depositi": [
                        {
                            "id_deposito": "BUSTA-PST-274",
                            "tipo_atto": "DocumentiFascicolo",
                            "data_deposito": "2026-05-07",
                            "mittente": "PST",
                            "documenti": preview_documenti,
                        }
                    ],
                    "counts": {
                        "parti": 1,
                        "difensori": 0,
                        "eventi": 0,
                        "udienze": 0,
                        "documenti": 2,
                        "provvedimenti": 1,
                        "depositi": 1,
                        "esiti": 0,
                    },
                },
                "options": {
                    "importa_dati_pratica": True,
                    "importa_parti": True,
                    "importa_difensori": False,
                    "importa_eventi": False,
                    "importa_udienze": False,
                    "importa_scadenze": False,
                    "importa_documenti": True,
                    "importa_provvedimenti": True,
                    "importa_cronologia_depositi": True,
                    "importa_esiti_telematici": False,
                    "solo_nuovi": True,
                    "aggiorna_pratica_esistente": True,
                    "sovrascrivi_solo_vuoti": True,
                    "non_toccare_note_interne": True,
                    "non_duplicare_documenti": True,
                    "conserva_log_origine_pst": True,
                    "mantieni_albero_originale": False,
                },
                "mapping": {
                    "mode": "update_existing",
                    "target_fascicolo_id": fascicolo.id,
                    "procedimento": "GENERALE DEGLI AFFARI CIVILI CONTENZIOSI",
                    "materia": "Civile",
                    "grado": "Primo grado",
                },
                "downloaded_files": [
                    {
                        "nome": "Decreto_35052610.pdf",
                        "contenuto_b64": base64.b64encode(decreto_pdf).decode("ascii"),
                        "content_type": "application/pdf",
                        "origine": "pst:JPW_SICID:35052610",
                        "data_documento": "2026-05-07",
                        "id_deposito_esterno": "BUSTA-PST-274",
                        "id_documento_portale": "DOC-DECRETO-35052610",
                        "id_cat": "35052610",
                        "tipo_atto": "Decreto",
                        "tipo": "Decreto",
                        "mittente": "RUSCIO EMANUELA",
                    }
                ],
            },
            follow_redirects=True,
        )

    data = response.get_json()
    assert response.status_code == 200
    assert data["ok"] is True
    assert data["result"]["created"] is False
    assert data["result"]["summary"]["documenti"] == 1
    assert data["result"]["summary"]["documenti_catalogo"] == 2
    assert data["result"]["summary"]["documenti_da_acquisire"] == 1
    assert data["result"]["summary"]["download_parziale_portale"] is True

    gestione_fascicoli_reload = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo_reload = gestione_fascicoli_reload.get(fascicolo.id)
    assert fascicolo_reload is not None
    assert len(fascicolo_reload.documenti) == 1
    assert len(fascicolo_reload.depositi_pct) == 1
    deposito = fascicolo_reload.depositi_pct[0]
    assert len(deposito.documenti_portale) == 2
    assert {row["id_cat"] for row in deposito.documenti_portale} == {"35052610", "34341272"}
    assert {row["codice_ufficio_portale"] for row in deposito.documenti_portale} == {"0580010"}
    assert len(deposito.documenti_ids) == 1
    assert any(row["id_cat"] == "34341272" for row in deposito.documenti_portale)
    assert fascicolo_reload.documenti[0].id_cat_portale == "35052610"
    marker = fascicolo_reload.pagamenti["_presidio_documentale"]
    assert marker["status"] == "stale"
    assert marker["reason"] == "nuovo_documento_fascicolo"
    assert marker["document_id"] == fascicolo_reload.documenti[0].id

    document_repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="default",
        fascicoli_db_path=cfg["FASCICOLI_DB"],
        fascicoli_docs_path=cfg["FASCICOLI_DOCS"],
        scadenziario_db_path=cfg["SCADENZIARIO_DB"],
        agenda_db_path=cfg["AGENDA_DB"],
    )
    first = document_repo.recover_missing_hearings_from_fascicolo_documents(limit=5, actor="scheduler")
    second = document_repo.recover_missing_hearings_from_fascicolo_documents(limit=5, actor="scheduler")

    assert first["processed_new_documents"] == 1
    assert first["indexed_documents"] == 1
    assert first["scheduled"] == 1
    assert first["errors"] == []
    assert second["processed_new_documents"] == 0
    assert second["indexed_documents"] == 0
    assert second["skipped_unchanged_fascicoli"] == 1
    assert second["skipped_unchanged_documents"] == 1

    scadenze = GestioneScadenziario(cfg["SCADENZIARIO_DB"]).tutte(solo_aperte=False)
    created = next(item for item in scadenze if item.id_fascicolo == fascicolo.id)
    assert created.data_scadenza == hearing_day.isoformat()
    assert created.hearing_mode == "presenza"
    assert created.hearing_time == "10:15"


def test_api_portale_acquisizione_import_pst_arricchisce_file_locali_con_metadati_preview(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    gestione_fascicoli = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo = gestione_fascicoli.nuovo(
        titolo="RG 1025/2024",
        tipo=TipoFascicolo.CIVILE,
        tribunale="Tribunale di Palmi",
        numero_rg="1025",
        anno_rg=2024,
        oggetto="Vendita di cose immobili",
    )

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.post(
            "/api/portali/pst/acquisizione/import",
            json={
                "selection": {
                    "external_id": "0580010:1025:2024:RG",
                    "numero": "1025",
                    "anno": 2024,
                    "ufficio_codice": "0580010",
                    "ufficio_nome": "Tribunale di Palmi",
                    "procedimento": "GENERALE DEGLI AFFARI CIVILI CONTENZIOSI",
                    "stato": "PROCEDIMENTO DEFINITO",
                    "oggetto": "Vendita di cose immobili",
                    "parti": ["MONTAGNESE ELISABETTA", "STILLITANO FRANCESCO"],
                    "controparti": [],
                    "payload": {
                        "numero_rg": "1025",
                        "anno_rg": 2024,
                        "ruolo": "GENERALE DEGLI AFFARI CIVILI CONTENZIOSI",
                        "stato": "PROCEDIMENTO DEFINITO",
                        "oggetto": "Vendita di cose immobili",
                        "sezione": "CIVILE",
                        "data_iscrizione": "2024-09-05",
                        "parti": ["MONTAGNESE ELISABETTA", "STILLITANO FRANCESCO"],
                        "codice_ufficio": "0580010",
                        "nome_ufficio": "Tribunale di Palmi",
                    },
                },
                "preview": {
                    "identity": {
                        "numero": "1025",
                        "anno": 2024,
                        "ufficio_nome": "Tribunale di Palmi",
                        "ufficio_codice": "0580010",
                        "procedimento": "GENERALE DEGLI AFFARI CIVILI CONTENZIOSI",
                        "stato": "PROCEDIMENTO DEFINITO",
                    },
                    "parti": ["MONTAGNESE ELISABETTA", "STILLITANO FRANCESCO"],
                    "controparti": [],
                    "difensori": [],
                    "eventi": [],
                    "documenti": [
                        {
                            "id_documento": "DOC-CITAZIONE-1",
                            "nome": "CitazioneStillitanoMontagnese.PDF",
                            "tipo": "ATTO PRINCIPALE",
                            "tipo_atto": "Citazione",
                            "data_deposito": "2024-09-05",
                            "mittente": "avv.montagnese@pec.it",
                            "id_deposito": "BUSTA-PST-001",
                            "id_cat": "CAT-CIT-001",
                        }
                    ],
                    "depositi": [
                        {
                            "id_deposito": "BUSTA-PST-001",
                            "tipo_atto": "Citazione",
                            "data_deposito": "2024-09-05",
                            "mittente": "avv.montagnese@pec.it",
                            "documenti": [
                                {
                                    "id_documento": "DOC-CITAZIONE-1",
                                    "nome": "CitazioneStillitanoMontagnese.PDF",
                                    "tipo": "ATTO PRINCIPALE",
                                    "tipo_atto": "Citazione",
                                    "data_deposito": "2024-09-05",
                                    "mittente": "avv.montagnese@pec.it",
                                    "id_deposito": "BUSTA-PST-001",
                                    "id_cat": "CAT-CIT-001",
                                }
                            ],
                        }
                    ],
                    "counts": {
                        "parti": 2,
                        "difensori": 0,
                        "eventi": 0,
                        "udienze": 0,
                        "documenti": 1,
                        "provvedimenti": 0,
                        "depositi": 1,
                        "esiti": 0,
                    },
                },
                "options": {
                    "importa_dati_pratica": True,
                    "importa_parti": True,
                    "importa_difensori": False,
                    "importa_eventi": False,
                    "importa_udienze": False,
                    "importa_scadenze": False,
                    "importa_documenti": True,
                    "importa_provvedimenti": False,
                    "importa_cronologia_depositi": True,
                    "importa_esiti_telematici": False,
                    "solo_nuovi": True,
                    "aggiorna_pratica_esistente": True,
                    "sovrascrivi_solo_vuoti": True,
                    "non_toccare_note_interne": True,
                    "non_duplicare_documenti": True,
                    "conserva_log_origine_pst": True,
                    "mantieni_albero_originale": False,
                },
                "mapping": {
                    "mode": "attach_existing",
                    "target_fascicolo_id": fascicolo.id,
                    "procedimento": "GENERALE DEGLI AFFARI CIVILI CONTENZIOSI",
                    "materia": "Civile",
                    "grado": "Primo grado",
                },
                "downloaded_files": [
                    {
                        "filename": "CitazioneStillitanoMontagnese.PDF",
                        "content_base64": base64.b64encode(b"%PDF-1.4 manual upload").decode("ascii"),
                        "content_type": "application/pdf",
                        "source": r"C:\\QuickOrganizer\\ATTI\\CitazioneStillitanoMontagnese.PDF",
                        "data_deposito": "",
                        "id_documento": "DOC-CITAZIONE-1",
                        "id_deposito": "BUSTA-PST-001",
                    }
                ],
            },
            follow_redirects=True,
        )

    data = response.get_json()
    assert response.status_code == 200
    assert data["ok"] is True
    assert data["result"]["summary"]["documenti"] == 1

    gestione_fascicoli_reload = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo_reload = gestione_fascicoli_reload.get(fascicolo.id)
    assert fascicolo_reload is not None
    assert len(fascicolo_reload.documenti) == 1
    doc = fascicolo_reload.documenti[0]
    assert doc.nome == "CitazioneStillitanoMontagnese.PDF"
    assert doc.tipo == TipoDocumento.CITAZIONE
    assert doc.data_documento == "2024-09-05"
    assert doc.id_documento_portale == "DOC-CITAZIONE-1"
    assert doc.id_cat_portale == "CAT-CIT-001"
    assert doc.classificazione_portale == "ATTO PRINCIPALE"
    assert "Documenti fascicolo" in doc.tags
    assert "Attivita processuali" not in doc.tags
    assert "Citazione" in doc.tags
    assert "Atto Principale" in doc.tags
    assert "Copia di consultazione" in doc.tags

    with app.test_client() as detail_client:
        detail_client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        detail_response = detail_client.get(f"/api/v1/ui/fascicoli/{fascicolo.id}?include=documenti")

    assert detail_response.status_code == 200
    documento_ui = next(row for row in detail_response.get_json()["documents"] if row["id"] == doc.id)
    assert documento_ui["documentDate"] == "05/09/2024"
    assert documento_ui["portalClass"] == "ATTO PRINCIPALE"
    assert "Copia di consultazione" in documento_ui["tags"]
    assert documento_ui["source"] == "Portale Servizi"
    assert documento_ui["portalDocumentId"] == "DOC-CITAZIONE-1"
    assert documento_ui["portalIdCat"] == "CAT-CIT-001"


def test_api_portale_acquisizione_import_pst_salva_lotto_sette_documenti_nel_fascicolo(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )
    gestione_fascicoli = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo = gestione_fascicoli.nuovo(
        titolo="GdP Palmi R.G. 3173/2025",
        tipo=TipoFascicolo.CIVILE,
        tribunale="Ufficio del Giudice di Pace di Palmi",
        numero_rg="3173",
        anno_rg=2025,
        oggetto="Importazione documenti PST",
    )
    preview_documenti = [
        {
            "id_documento": f"DOC-3173-{index}",
            "nome": nome,
            "tipo": "Atto" if index == 0 else "Documento",
            "tipo_atto": "Atto" if index == 0 else "Documento",
            "data_deposito": "2025-11-07",
            "mittente": "Cancelleria",
            "id_deposito": "BUSTA-3173-2025",
            "id_cat": id_cat,
            "id_repeatto": id_cat,
        }
        for index, (nome, id_cat) in enumerate(
            [
                ("Atto_2767510.pdf", "2767510"),
                ("Verbale_2767511.pdf", "2767511"),
                ("Comunicazione_2767512.pdf", "2767512"),
                ("Nota_2767513.pdf", "2767513"),
                ("Allegato_2767514.pdf", "2767514"),
                ("Provvedimento_2767515.pdf", "2767515"),
                ("Ricevuta_2767516.pdf", "2767516"),
            ]
        )
    ]
    downloaded_files = [
        {
            "filename": row["nome"],
            "content_base64": base64.b64encode(f"%PDF-1.4 {row['nome']}".encode("ascii")).decode("ascii"),
            "content_type": "application/pdf",
            "source": f"pst:JPW_SIGP:{row['id_cat']}",
            "data_deposito": row["data_deposito"],
            "id_documento": row["id_documento"],
            "id_deposito": row["id_deposito"],
            "id_cat": row["id_cat"],
            "id_repeatto": row["id_repeatto"],
            "tipo_atto": row["tipo_atto"],
        }
        for row in preview_documenti
    ]

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.post(
            "/api/portali/pst/acquisizione/import",
            json={
                "selection": {
                    "external_id": "SIGP:3173:2025",
                    "numero": "3173",
                    "anno": 2025,
                    "ufficio_codice": "0800570152",
                    "ufficio_nome": "Ufficio del Giudice di Pace di Palmi",
                    "procedimento": "GDP",
                    "oggetto": "Importazione documenti PST",
                    "parti": [],
                    "controparti": [],
                    "payload": {
                        "numero_rg": "3173",
                        "anno_rg": 2025,
                        "ruolo": "GDP",
                        "oggetto": "Importazione documenti PST",
                        "codice_ufficio": "0800570152",
                        "nome_ufficio": "Ufficio del Giudice di Pace di Palmi",
                    },
                },
                "preview": {
                    "identity": {
                        "numero": "3173",
                        "anno": 2025,
                        "ufficio_nome": "Ufficio del Giudice di Pace di Palmi",
                        "ufficio_codice": "0800570152",
                        "procedimento": "GDP",
                    },
                    "parti": [],
                    "controparti": [],
                    "documenti": preview_documenti,
                    "depositi": [
                        {
                            "id_deposito": "BUSTA-3173-2025",
                            "tipo_atto": "Documenti fascicolo",
                            "data_deposito": "2025-11-07",
                            "mittente": "Cancelleria",
                            "documenti": preview_documenti,
                        }
                    ],
                    "counts": {
                        "parti": 0,
                        "documenti": 7,
                        "depositi": 1,
                        "eventi": 0,
                        "udienze": 0,
                    },
                },
                "options": {
                    "importa_dati_pratica": True,
                    "importa_parti": True,
                    "importa_eventi": False,
                    "importa_scadenze": False,
                    "importa_documenti": True,
                    "importa_cronologia_depositi": True,
                    "mantieni_albero_originale": False,
                },
                "mapping": {"mode": "update_existing", "target_fascicolo_id": fascicolo.id},
                "downloaded_files": downloaded_files,
            },
            follow_redirects=True,
        )

    data = response.get_json()
    assert response.status_code == 200
    assert data["ok"] is True
    assert data["result"]["summary"]["documenti"] == 7
    assert data["result"]["summary"]["documenti_da_acquisire"] == 0

    fascicolo_reload = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    ).get(fascicolo.id)
    assert fascicolo_reload is not None
    nomi = {doc.nome for doc in fascicolo_reload.documenti}
    assert "Atto_2767510.pdf" in nomi
    assert len(nomi) == 7
    assert {doc.id_cat_portale for doc in fascicolo_reload.documenti} >= {"2767510", "2767516"}
    assert len(fascicolo_reload.depositi_pct) == 1
    assert len(fascicolo_reload.depositi_pct[0].documenti_ids) == 7


def test_api_portale_acquisizione_import_pst_non_collassa_allegati_con_stesso_nome(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )
    gestione_fascicoli = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo = gestione_fascicoli.nuovo(
        titolo="RG 1025/2024",
        tipo=TipoFascicolo.CIVILE,
        tribunale="Tribunale di Palmi",
        numero_rg="1025",
        anno_rg=2024,
        oggetto="Vendita di cose immobili",
    )
    preview_documenti = [
        {
            "id_documento": "DOC-ATTO-1",
            "nome": "AttoNonCodificato_1.pdf",
            "tipo": "AttoNonCodificato",
            "tipo_atto": "AttoNonCodificato",
            "data_deposito": "2025-12-05",
            "mittente": "Avvocato",
            "id_deposito": "BUSTA-1",
            "id_cat": "CAT-ATTO-1",
        },
        {
            "id_documento": "DOC-DATI-1",
            "nome": "DatiAtto.xml.p7m",
            "tipo": "Ambiente Fascicolo Informatico",
            "tipo_atto": "Ambiente Fascicolo Informatico",
            "data_deposito": "2025-12-05",
            "mittente": "Avvocato",
            "id_deposito": "BUSTA-1",
            "id_cat": "CAT-DATI-1",
            "id_documento_padre": "DOC-ATTO-1",
            "is_allegato": True,
        },
        {
            "id_documento": "DOC-ATTO-2",
            "nome": "ProduzioneDocumentiRichiesti_2.pdf",
            "tipo": "ProduzioneDocumentiRichiesti",
            "tipo_atto": "ProduzioneDocumentiRichiesti",
            "data_deposito": "2025-11-11",
            "mittente": "Avvocato",
            "id_deposito": "BUSTA-2",
            "id_cat": "CAT-ATTO-2",
        },
        {
            "id_documento": "DOC-DATI-2",
            "nome": "DatiAtto.xml.p7m",
            "tipo": "Ambiente Fascicolo Informatico",
            "tipo_atto": "Ambiente Fascicolo Informatico",
            "data_deposito": "2025-11-11",
            "mittente": "Avvocato",
            "id_deposito": "BUSTA-2",
            "id_cat": "CAT-DATI-2",
            "id_documento_padre": "DOC-ATTO-2",
            "is_allegato": True,
        },
    ]
    downloaded_files = [
        {
            "filename": row["nome"],
            "content_base64": base64.b64encode(f"contenuto {row['id_cat']}".encode("utf-8")).decode("ascii"),
            "content_type": "application/pkcs7-mime" if row["nome"].endswith(".p7m") else "application/pdf",
            "id_documento": row["id_documento"],
            "id_cat": row["id_cat"],
            "id_deposito": row["id_deposito"],
            "data_deposito": row["data_deposito"],
            "tipo_atto": row["tipo_atto"],
            "mittente": row["mittente"],
        }
        for row in preview_documenti
    ]

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.post(
            "/api/portali/pst/acquisizione/import",
            json={
                "selection": {
                    "external_id": "0580010:1025:2024:RG",
                    "numero": "1025",
                    "anno": 2024,
                    "ufficio_codice": "0580010",
                    "ufficio_nome": "Tribunale di Palmi",
                    "procedimento": "CC",
                    "oggetto": "Vendita di cose immobili",
                    "parti": ["MONTAGNESE ELISABETTA"],
                    "controparti": [],
                    "payload": {"numero_rg": "1025", "anno_rg": 2024, "ruolo": "CC"},
                },
                "preview": {
                    "identity": {
                        "numero": "1025",
                        "anno": 2024,
                        "ufficio_nome": "Tribunale di Palmi",
                        "ufficio_codice": "0580010",
                        "procedimento": "CC",
                    },
                    "parti": ["MONTAGNESE ELISABETTA"],
                    "controparti": [],
                    "documenti": preview_documenti,
                    "depositi": [
                        {
                            "id_deposito": "BUSTA-1",
                            "tipo_atto": "AttoNonCodificato",
                            "data_deposito": "2025-12-05",
                            "mittente": "Avvocato",
                            "documenti": preview_documenti[:2],
                        },
                        {
                            "id_deposito": "BUSTA-2",
                            "tipo_atto": "ProduzioneDocumentiRichiesti",
                            "data_deposito": "2025-11-11",
                            "mittente": "Avvocato",
                            "documenti": preview_documenti[2:],
                        },
                    ],
                    "counts": {"parti": 1, "documenti": 4, "depositi": 2, "eventi": 0, "udienze": 0},
                },
                "options": {
                    "importa_dati_pratica": True,
                    "importa_parti": True,
                    "importa_eventi": False,
                    "importa_scadenze": False,
                    "importa_documenti": True,
                    "importa_cronologia_depositi": True,
                    "mantieni_albero_originale": False,
                },
                "mapping": {"mode": "update_existing", "target_fascicolo_id": fascicolo.id},
                "downloaded_files": downloaded_files,
            },
            follow_redirects=True,
        )

    data = response.get_json()
    assert response.status_code == 200
    assert data["ok"] is True
    assert data["result"]["summary"]["documenti"] == 4
    assert data["result"]["summary"]["documenti_da_acquisire"] == 0
    assert data["result"]["summary"]["report_documentale"]["documenti_catalogo"] == 0

    fascicolo_reload = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    ).get(fascicolo.id)
    assert fascicolo_reload is not None
    assert len(fascicolo_reload.documenti) == 4
    dati_atto = [doc for doc in fascicolo_reload.documenti if doc.nome == "DatiAtto.xml.p7m"]
    assert len(dati_atto) == 2
    assert {doc.id_cat_portale for doc in dati_atto} == {"CAT-DATI-1", "CAT-DATI-2"}
    assert len({doc.percorso for doc in dati_atto}) == 2
    for doc in dati_atto:
        assert (Path(cfg["FASCICOLI_DOCS"]) / doc.percorso).exists()


def test_api_portale_acquisizione_import_pst_salva_lotto_otto_documenti_con_alias_local_signer(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )
    gestione_fascicoli = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo = gestione_fascicoli.nuovo(
        titolo="Divorzio consensuale R.G. 1025/2026",
        tipo=TipoFascicolo.CIVILE,
        tribunale="Tribunale di Palmi",
        numero_rg="1025",
        anno_rg=2026,
        oggetto="Divorzio",
    )
    nomi = [
        "RicorsoDivorzio_243923088.pdf",
        "Procura_243923089.pdf",
        "EstrattoMatrimonio_243923090.pdf",
        "StatoFamiglia_243923091.pdf",
        "CertificatoResidenza_243923092.pdf",
        "DichiarazioneRedditi_243923093.pdf",
        "DocumentoIdentita_243923094.pdf",
        "RicevutaContributo_243923095.pdf",
    ]
    preview_documenti = [
        {
            "id_documento": f"DOC-DIV-{index}",
            "nome": nome,
            "tipo": "Ricorso" if index == 1 else "Documento",
            "tipo_atto": "Ricorso" if index == 1 else "Documento",
            "data_deposito": "2026-05-20",
            "mittente": "Local Signer",
            "id_deposito": "BUSTA-DIV-1025",
            "id_cat": f"CAT-DIV-{index}",
            "id_repeatto": f"REP-DIV-{index}",
        }
        for index, nome in enumerate(nomi, start=1)
    ]
    downloaded_files = [
        {
            "nome_file": row["nome"],
            "contenuto_base64": base64.b64encode(f"%PDF-1.4 {row['nome']}".encode("ascii")).decode("ascii"),
            "content_type": "application/pdf",
            "source": f"pst:JPW_SICID:{row['id_cat']}",
            "data_deposito": row["data_deposito"],
            "idDocumento": row["id_documento"],
            "idDeposito": row["id_deposito"],
            "idCat": row["id_cat"],
            "idRepeatTo": row["id_repeatto"],
            "tipo_atto": row["tipo_atto"],
        }
        for row in preview_documenti
    ]

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.post(
            "/api/portali/pst/acquisizione/import",
            json={
                "selection": {
                    "external_id": "0580010:1025:2026:RG",
                    "numero": "1025",
                    "anno": 2026,
                    "ufficio_codice": "0580010",
                    "ufficio_nome": "Tribunale di Palmi",
                    "procedimento": "CC",
                    "oggetto": "Divorzio",
                    "parti": ["ROSSI MARIA"],
                    "controparti": ["BIANCHI LUCA"],
                    "payload": {
                        "numero_rg": "1025",
                        "anno_rg": 2026,
                        "ruolo": "CC",
                        "oggetto": "Divorzio",
                        "codice_ufficio": "0580010",
                        "nome_ufficio": "Tribunale di Palmi",
                    },
                },
                "preview": {
                    "identity": {
                        "numero": "1025",
                        "anno": 2026,
                        "ufficio_nome": "Tribunale di Palmi",
                        "ufficio_codice": "0580010",
                        "procedimento": "CC",
                    },
                    "parti": ["ROSSI MARIA"],
                    "controparti": ["BIANCHI LUCA"],
                    "documenti": preview_documenti,
                    "depositi": [
                        {
                            "id_deposito": "BUSTA-DIV-1025",
                            "tipo_atto": "Documenti fascicolo",
                            "data_deposito": "2026-05-20",
                            "mittente": "Local Signer",
                            "documenti": preview_documenti,
                        }
                    ],
                    "counts": {"parti": 1, "documenti": 8, "depositi": 1, "eventi": 0, "udienze": 0},
                },
                "options": {
                    "importa_dati_pratica": True,
                    "importa_parti": True,
                    "importa_eventi": False,
                    "importa_scadenze": False,
                    "importa_documenti": True,
                    "importa_cronologia_depositi": True,
                    "mantieni_albero_originale": False,
                },
                "mapping": {"mode": "update_existing", "target_fascicolo_id": fascicolo.id},
                "downloaded_files": downloaded_files,
            },
            follow_redirects=True,
        )

    data = response.get_json()
    assert response.status_code == 200
    assert data["ok"] is True
    summary = data["result"]["summary"]
    assert summary["documenti"] == 8
    assert summary["documenti_reali"] == 8
    assert summary["documenti_da_acquisire"] == 0
    assert summary["report_documentale"]["documenti_senza_contenuto"] == 0

    fascicolo_reload = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    ).get(fascicolo.id)
    assert fascicolo_reload is not None
    assert len(fascicolo_reload.documenti) == 8
    assert "RicorsoDivorzio_243923088.pdf" in {doc.nome for doc in fascicolo_reload.documenti}

    import_rows = json.loads((tmp_path / "portale" / "import_log.json").read_text(encoding="utf-8"))
    row = next(item for item in import_rows if item["id"] == data["result"]["import_log_id"])
    assert "Importazione PST avviata" in row["audit_studio"]
    assert any("Documento reale riconosciuto" in item for item in row["audit_studio"])
    assert "Importazione completata" in row["audit_studio"]


def test_api_portale_acquisizione_import_pst_blocca_file_senza_contenuto_con_report(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )
    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.post(
            "/api/portali/pst/acquisizione/import",
            json={
                "selection": {
                    "external_id": "0580010:1025:2026:RG",
                    "numero": "1025",
                    "anno": 2026,
                    "ufficio_codice": "0580010",
                    "ufficio_nome": "Tribunale di Palmi",
                    "procedimento": "CC",
                    "oggetto": "Divorzio",
                    "parti": ["ROSSI MARIA"],
                    "controparti": [],
                    "payload": {"numero_rg": "1025", "anno_rg": 2026, "ruolo": "CC"},
                },
                "preview": {
                    "identity": {"numero": "1025", "anno": 2026, "ufficio_nome": "Tribunale di Palmi"},
                    "documenti": [
                        {
                            "id_documento": "DOC-DIV-1",
                            "nome": "RicorsoDivorzio_243923088.pdf",
                            "tipo": "Ricorso",
                            "tipo_atto": "Ricorso",
                            "data_deposito": "2026-05-20",
                            "id_deposito": "BUSTA-DIV-1025",
                            "id_cat": "CAT-DIV-1",
                        }
                    ],
                    "depositi": [],
                    "counts": {"documenti": 1, "depositi": 0, "eventi": 0, "udienze": 0},
                },
                "options": {
                    "importa_dati_pratica": True,
                    "importa_parti": False,
                    "importa_eventi": False,
                    "importa_scadenze": False,
                    "importa_documenti": True,
                },
                "mapping": {"mode": "create_new"},
                "downloaded_files": [{"nome_file": "RicorsoDivorzio_243923088.pdf", "contenuto_base64": ""}],
            },
            follow_redirects=True,
        )

    data = response.get_json()
    assert response.status_code == 200
    assert data["ok"] is False
    assert "documenti reali presenti 0" in data["errore"]
    assert "senza contenuto 1" in data["errore"]
    assert "RicorsoDivorzio_243923088.pdf" in data["errore"]


def test_api_portale_acquisizione_preview_pst_usa_fallback_payload_e_id_fascicolo(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.post(
            "/api/portali/pst/acquisizione/preview",
            json={
                "selection": {
                    "external_id": "0580010:1025:2024:",
                    "id_fascicolo": "FASC-1025",
                    "numero": "1025",
                    "anno": 2024,
                    "ufficio_codice": "0580010",
                    "ufficio_nome": "Tribunale di Palmi",
                    "procedimento": "",
                    "sub_procedimento": "CONTENZIOSO",
                    "sezione": "",
                    "stato": "",
                    "oggetto": "",
                    "parti": ["MONTAGNESE ELISABETTA"],
                    "controparti": ["STILLITANO FRANCESCO"],
                    "ultima_attivita": "",
                    "payload": {
                        "id_fascicolo": "FASC-1025",
                        "numero_rg": "1025",
                        "anno_rg": 2024,
                        "ruolo": "GENERALE DEGLI AFFARI CIVILI CONTENZIOSI",
                        "sub_procedimento": "CONTENZIOSO",
                        "stato": "PROCEDIMENTO DEFINITO",
                        "oggetto": "Vendita di cose immobili",
                        "sezione": "CIVILE",
                        "data_iscrizione": "2024-09-05",
                        "codice_ufficio": "0580010",
                        "nome_ufficio": "Tribunale di Palmi",
                    },
                },
                "documenti": [
                    {
                        "id_documento": "DOC-1",
                        "nome": "Documento_33584995.pdf",
                        "tipo": "DOCUMENTO",
                        "tipo_atto": "Documento",
                        "data_deposito": "2026-01-09 09:39:19.000",
                        "mittente": "cancelleria@tribunale.giustiziapec.it",
                        "id_deposito": "BUSTA-PST-001",
                        "id_cat": "CAT-001",
                    }
                ],
            },
            follow_redirects=True,
        )

    data = response.get_json()
    assert response.status_code == 200
    assert data["ok"] is True
    identity = data["preview"]["identity"]
    assert identity["id_fascicolo"] == "FASC-1025"
    assert identity["procedimento"] == "GENERALE DEGLI AFFARI CIVILI CONTENZIOSI"
    assert identity["sub_procedimento"] == "CONTENZIOSO"
    assert identity["stato"] == "PROCEDIMENTO DEFINITO"
    assert identity["oggetto"] == "Vendita di cose immobili"
    assert identity["data_iscrizione"] == "2024-09-05"
    assert identity["ultima_attivita"] == "2026-01-09 09:39:19.000"


def test_api_portale_acquisizione_preview_pst_preserva_iscrizione_da_snapshot(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.post(
            "/api/portali/pst/acquisizione/preview",
            json={
                "selection": {
                    "external_id": "0580910:63:2025:RG",
                    "numero": "63",
                    "anno": 2025,
                    "ufficio_codice": "0580910",
                    "ufficio_nome": "Tribunale di Roma",
                    "procedimento": "",
                    "payload": {
                        "numero_rg": "63",
                        "anno_rg": 2025,
                        "ruolo": "GENERALE DEGLI AFFARI CIVILI CONTENZIOSI",
                    },
                    "snapshot": {
                        "fascicolo": {
                            "data_iscrizione": "2025-01-14",
                            "data_udienza": "2025-06-20",
                            "stato": "In trattazione",
                            "oggetto": "Responsabilita contrattuale",
                        }
                    },
                },
                "documenti": [
                    {
                        "id_documento": "DOC-ROMA-63-1",
                        "nome": "Atto_roma_63.pdf",
                        "tipo_atto": "Atto",
                        "data_deposito": "2025-01-15",
                        "id_deposito": "DEP-ROMA-63",
                        "id_cat": "ROMA63",
                    }
                ],
            },
            follow_redirects=True,
        )

    data = response.get_json()
    assert response.status_code == 200
    assert data["ok"] is True
    identity = data["preview"]["identity"]
    assert identity["numero"] == "63"
    assert identity["anno"] == 2025
    assert identity["ufficio_nome"] == "Tribunale di Roma"
    assert identity["data_iscrizione"] == "2025-01-14"
    assert identity["data_udienza"] == "2025-06-20"
    assert identity["stato"] == "In trattazione"
    assert identity["oggetto"] == "Responsabilita contrattuale"


def test_api_portale_acquisizione_preview_pst_arricchisce_catalogo_da_fascicolo_locale(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )
    gestione_fascicoli = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo = gestione_fascicoli.nuovo(
        titolo="Spagnolo Sara c. MIM",
        tipo=TipoFascicolo.LAVORO,
        tribunale="Tribunale di Torino",
        numero_rg="3950",
        anno_rg=2026,
        oggetto="Retribuzione",
        source="PST",
        source_external_id="0012720095:3950:2026:LAV",
    )
    catalogo_completo = [
        {
            "id_documento": f"DOC-LAV-3950-{index:02d}",
            "id_cat": f"CAT-LAV-3950-{index:02d}",
            "nome": f"Documento_lavoro_{index:02d}.pdf",
            "tipo": "Documento",
            "tipo_atto": "Ricorso" if index == 1 else "Documento",
            "data_deposito": "2026-05-12" if index <= 14 else "2026-05-13",
            "mittente": "MONTAGNESE GIUSEPPE",
            "dimensione_bytes": 1000 + index,
            "disponibile": True,
            "id_deposito": "DEP-LAV-3950-1" if index <= 14 else "DEP-LAV-3950-2",
            "is_allegato": index > 1,
            "id_documento_padre": "DOC-LAV-3950-01" if index > 1 else "",
        }
        for index in range(1, 30)
    ]
    catalogo_completo[-1]["id_documento"] = ""
    catalogo_completo[-1]["id_cat"] = ""
    catalogo_completo[-1]["nome"] = "Allegato_senza_id_ma_reale.pdf"
    gestione_fascicoli.sincronizza_deposito_portale(
        fascicolo.id,
        fonte="PST",
        id_deposito_esterno="DEP-LAV-3950",
        tipo_atto="Ricorso",
        data_deposito="2026-05-12",
        mittente="MONTAGNESE GIUSEPPE",
        documenti_portale=catalogo_completo,
        servizio_portale="DocumentiFascicolo",
    )

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.post(
            "/api/portali/pst/acquisizione/preview",
            json={
                "selection": {
                    "external_id": "0012720095:3950:2026:LAV",
                    "numero": "3950",
                    "anno": 2026,
                    "ufficio_codice": "0012720095",
                    "ufficio_nome": "Tribunale di Torino",
                    "procedimento": "LAVORO",
                    "snapshot": {
                        "fascicolo": {
                            "numero": "3950",
                            "anno": 2026,
                            "ufficio_nome": "Tribunale di Torino",
                            "oggetto": "Retribuzione",
                        },
                        "documenti": [catalogo_completo[0]],
                    },
                },
                "documenti": [catalogo_completo[0]],
            },
            follow_redirects=True,
        )

    data = response.get_json()
    assert response.status_code == 200
    assert data["ok"] is True
    preview = data["preview"]
    assert preview["counts"]["documenti"] == 29
    assert len(preview["documenti"]) == 29
    assert "Allegato_senza_id_ma_reale.pdf" in {doc["nome"] for doc in preview["documenti"]}


def test_api_portale_acquisizione_import_pst_filtra_i_file_secondo_step4(tmp_path):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="avvocato",
        password="Avv12345!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.com",
    )

    gestione_fascicoli = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo = gestione_fascicoli.nuovo(
        titolo="RG 1025/2024",
        tipo=TipoFascicolo.CIVILE,
        tribunale="Tribunale di Palmi",
        numero_rg="1025",
        anno_rg=2024,
        oggetto="Vendita di cose immobili",
    )

    app = create_app(cfg)
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.post(
            "/api/portali/pst/acquisizione/import",
            json={
                "selection": {
                    "external_id": "0580010:1025:2024:RG",
                    "numero": "1025",
                    "anno": 2024,
                    "ufficio_codice": "0580010",
                    "ufficio_nome": "Tribunale di Palmi",
                    "procedimento": "GENERALE DEGLI AFFARI CIVILI CONTENZIOSI",
                    "stato": "PROCEDIMENTO DEFINITO",
                    "oggetto": "Vendita di cose immobili",
                    "parti": ["MONTAGNESE ELISABETTA", "STILLITANO FRANCESCO"],
                    "controparti": [],
                    "payload": {
                        "numero_rg": "1025",
                        "anno_rg": 2024,
                        "ruolo": "GENERALE DEGLI AFFARI CIVILI CONTENZIOSI",
                        "stato": "PROCEDIMENTO DEFINITO",
                        "oggetto": "Vendita di cose immobili",
                        "sezione": "CIVILE",
                        "data_iscrizione": "2024-09-05",
                        "parti": ["MONTAGNESE ELISABETTA", "STILLITANO FRANCESCO"],
                        "codice_ufficio": "0580010",
                        "nome_ufficio": "Tribunale di Palmi",
                    },
                },
                "preview": {
                    "identity": {
                        "numero": "1025",
                        "anno": 2024,
                        "ufficio_nome": "Tribunale di Palmi",
                        "ufficio_codice": "0580010",
                        "procedimento": "GENERALE DEGLI AFFARI CIVILI CONTENZIOSI",
                        "stato": "PROCEDIMENTO DEFINITO",
                    },
                    "parti": ["MONTAGNESE ELISABETTA", "STILLITANO FRANCESCO"],
                    "controparti": [],
                    "difensori": [],
                    "eventi": [],
                    "documenti": [
                        {
                            "id_documento": "DOC-DECRETO-1",
                            "nome": "Decreto_29033905.pdf.p7m",
                            "tipo": "DECRETO",
                            "tipo_atto": "Decreto",
                            "data_deposito": "2025-01-21",
                            "mittente": "cancelleria@tribunale.giustiziapec.it",
                            "id_deposito": "BUSTA-PST-001",
                            "id_cat": "CAT-001",
                        },
                        {
                            "id_documento": "DOC-ALLEGATO-1",
                            "nome": "Documento_33584995.pdf.p7m",
                            "tipo": "DOCUMENTO",
                            "tipo_atto": "Documento",
                            "data_deposito": "2025-01-21",
                            "mittente": "cancelleria@tribunale.giustiziapec.it",
                            "id_deposito": "BUSTA-PST-001",
                            "id_cat": "CAT-002",
                        },
                    ],
                    "depositi": [
                        {
                            "id_deposito": "BUSTA-PST-001",
                            "tipo_atto": "Decreto",
                            "data_deposito": "2025-01-21",
                            "mittente": "cancelleria@tribunale.giustiziapec.it",
                            "documenti": [
                                {
                                    "id_documento": "DOC-DECRETO-1",
                                    "nome": "Decreto_29033905.pdf.p7m",
                                    "tipo": "DECRETO",
                                    "tipo_atto": "Decreto",
                                    "data_deposito": "2025-01-21",
                                    "mittente": "cancelleria@tribunale.giustiziapec.it",
                                    "id_deposito": "BUSTA-PST-001",
                                    "id_cat": "CAT-001",
                                },
                                {
                                    "id_documento": "DOC-ALLEGATO-1",
                                    "nome": "Documento_33584995.pdf.p7m",
                                    "tipo": "DOCUMENTO",
                                    "tipo_atto": "Documento",
                                    "data_deposito": "2025-01-21",
                                    "mittente": "cancelleria@tribunale.giustiziapec.it",
                                    "id_deposito": "BUSTA-PST-001",
                                    "id_cat": "CAT-002",
                                },
                            ],
                        }
                    ],
                    "counts": {
                        "parti": 2,
                        "difensori": 0,
                        "eventi": 0,
                        "udienze": 0,
                        "documenti": 2,
                        "provvedimenti": 1,
                        "depositi": 1,
                        "esiti": 0,
                    },
                },
                "options": {
                    "importa_dati_pratica": True,
                    "importa_parti": True,
                    "importa_difensori": False,
                    "importa_eventi": False,
                    "importa_udienze": False,
                    "importa_scadenze": False,
                    "importa_documenti": False,
                    "importa_provvedimenti": True,
                    "importa_cronologia_depositi": True,
                    "importa_esiti_telematici": False,
                    "solo_nuovi": True,
                    "aggiorna_pratica_esistente": True,
                    "sovrascrivi_solo_vuoti": True,
                    "non_toccare_note_interne": True,
                    "non_duplicare_documenti": True,
                    "conserva_log_origine_pst": True,
                    "mantieni_albero_originale": False,
                },
                "mapping": {
                    "mode": "attach_existing",
                    "target_fascicolo_id": fascicolo.id,
                    "procedimento": "GENERALE DEGLI AFFARI CIVILI CONTENZIOSI",
                    "materia": "Civile",
                    "grado": "Primo grado",
                },
                "downloaded_files": [
                    {
                        "nome": "Decreto_29033905.pdf.p7m",
                        "contenuto_b64": base64.b64encode(b"fake-signed-decreto").decode("ascii"),
                        "content_type": "application/pkcs7-mime",
                        "data_documento": "2025-01-21",
                        "origine": "pst:JPW_SICID:DOC-DECRETO-1",
                        "id_deposito_esterno": "BUSTA-PST-001",
                        "id_documento_portale": "DOC-DECRETO-1",
                        "tipo_atto": "Decreto",
                        "tipo": "DECRETO",
                        "id_cat": "CAT-001",
                    },
                    {
                        "nome": "Documento_33584995.pdf.p7m",
                        "contenuto_b64": base64.b64encode(b"fake-signed-documento").decode("ascii"),
                        "content_type": "application/pkcs7-mime",
                        "data_documento": "2025-01-21",
                        "origine": "pst:JPW_SICID:DOC-ALLEGATO-1",
                        "id_deposito_esterno": "BUSTA-PST-001",
                        "id_documento_portale": "DOC-ALLEGATO-1",
                        "tipo_atto": "Documento",
                        "tipo": "DOCUMENTO",
                        "id_cat": "CAT-002",
                    },
                ],
            },
            follow_redirects=True,
        )

    data = response.get_json()
    assert response.status_code == 200
    assert data["ok"] is True
    assert data["result"]["summary"]["documenti"] == 1

    gestione_fascicoli_reload = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo_reload = gestione_fascicoli_reload.get(fascicolo.id)
    assert fascicolo_reload is not None
    assert fascicolo_reload.stato == StatoFascicolo.DEFINITO
    assert len(fascicolo_reload.documenti) == 1
    assert fascicolo_reload.documenti[0].nome == "Decreto_29033905.pdf.p7m"
    assert fascicolo_reload.documenti[0].tipo == TipoDocumento.DECRETO
    albero_root = Path(cfg["PST_IMPORT_DIR"]) / "_alberi_originali" / fascicolo.id
    assert not albero_root.exists()


def test_api_pec_poll_cancelleria_legge_la_config_pec_da_studio_config(tmp_path, monkeypatch):
    from pct.auth import GestioneUtenti, RuoloUtente
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    studio_cfg = tmp_path / "config" / "studio.json"
    cfg["STUDIO_CONFIG"] = str(studio_cfg)
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="adminpec",
        password="Admin1234!",
        ruolo=RuoloUtente.AMMINISTRATORE,
        email="adminpec@example.com",
        must_change_password=False,
    )

    gf = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    gf.nuovo(
        titolo="RG 1025/2024",
        tipo=TipoFascicolo.CIVILE,
        tribunale="Tribunale di Palmi",
        numero_rg="1025",
        anno_rg=2024,
        oggetto="Vendita di cose immobili",
    )

    gs = GestioneConfigStudio(str(studio_cfg))
    config = gs.config
    config.pec = ConfigPEC(
        indirizzo="studio@example.pec.it",
        password="segreta",
        smtp_host="smtp.pec.aruba.it",
        smtp_port=465,
        imap_host="imaps.pec.aruba.it",
        imap_port=993,
        use_ssl=True,
    )
    gs.aggiorna(config)

    osservato = {}

    def _fake_sincronizza_pec_e_fascicoli(
        *,
        gestione_email,
        gestione_fascicoli,
        config_pec,
        state_path,
        limite=100,
        incremental_only=True,
    ):
        osservato["indirizzo"] = config_pec.indirizzo
        osservato["imap_host"] = config_pec.imap_host
        osservato["state_path"] = state_path
        osservato["limite"] = limite
        osservato["incremental_only"] = incremental_only
        osservato["documents_dir"] = str(gestione_fascicoli.documents_dir)
        osservato["archive_dir"] = str(gestione_fascicoli.archive_dir)
        return {
            "sync": {"errore": ""},
            "auto_esiti": [],
            "poll": {"trovati": 0, "associati": 0, "duplicati": 0, "errori": 0},
        }

    monkeypatch.setattr("pct.email_client.sincronizza_pec_e_fascicoli", _fake_sincronizza_pec_e_fascicoli)

    app = create_app(cfg)
    with app.test_client() as client:
        login = client.post(
            "/login",
            data={"username": "adminpec", "password": "Admin1234!"},
            follow_redirects=True,
        )
        assert login.status_code == 200

        response = client.post(
            "/api/pec/poll-cancelleria",
            json={},
            follow_redirects=True,
        )

    data = response.get_json()
    assert response.status_code == 200
    assert data["ok"] is True
    assert osservato["indirizzo"] == "studio@example.pec.it"
    assert osservato["imap_host"] == "imaps.pec.aruba.it"
    assert osservato["state_path"].endswith("pec_cancelleria_state.json")
    assert osservato["limite"] == 100
    assert osservato["incremental_only"] is True
    assert osservato["documents_dir"] == cfg["FASCICOLI_DOCS"]
    assert osservato["archive_dir"] == cfg["FASCICOLI_ARCH"]


def test_catalogo_polisweb_vuoto_distinto_da_risposta_illeggibile(monkeypatch):
    client = ClientPolisWeb.__new__(ClientPolisWeb)
    monkeypatch.setattr(client, "_risolvi_base_pst", lambda *_args, **_kwargs: "https://pst.example.test")
    monkeypatch.setattr(client, "_risolvi_codice_ufficio", lambda codice: codice)
    monkeypatch.setattr("pct.polisWeb._pst_usa_qbuilder", lambda _url: True)
    monkeypatch.setattr(client, "_soap_documenti_qbuilder", lambda **_kwargs: "<richiesta/>")

    def consulta(xml, *, rigoroso=True):
        monkeypatch.setattr(client, "_execute_qbuilder", lambda *_args: xml)
        return client.consulta_documenti("0151460099", "1234", 2026, richiedi_catalogo=rigoroso)

    assert consulta("<Envelope><Body><response><return/></response></Body></Envelope>") == []
    with pytest.raises(ConnectionError, match="illeggibile"):
        consulta("<Envelope>")
    with pytest.raises(ConnectionError, match="priva del risultato"):
        consulta("<Envelope><Body/></Envelope>")
    assert consulta("<Envelope>", rigoroso=False) == []
