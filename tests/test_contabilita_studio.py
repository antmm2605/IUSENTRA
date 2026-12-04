"""Contabilità di studio: riepilogo annuale per cassa (art. 54 TUIR, L. 190/2014) e registro fatture emesse (art. 23 D.P.R. 633/1972)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from flask import Flask, g

from pct.contabilita.registro_iva import csv_registro, registro_fatture_emesse
from pct.contabilita.riepilogo import riepilogo_annuale
from pct.prima_nota import GestionePrimaNota
from web.bootstrap.contabilita_routes import register_contabilita_routes


def _client_riepilogo(config, registro, *, permesso=True):
    app = Flask(__name__)
    app.config["TESTING"] = True

    @app.before_request
    def utente():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda p: permesso and p == "fatturazione.leggi")

    def fatturazione():
        raise AssertionError("La fonte fatture non va letta senza regime ordinario verificato")

    register_contabilita_routes(app, {
        "get_prima_nota": registro, "get_config_studio": config,
        "get_fatturazione": fatturazione, "audit": lambda *args, **kwargs: None,
    })
    return app.test_client()


@pytest.mark.parametrize("regime", [None, "", "RF99"])
def test_riepilogo_non_inventa_regime_in_assenza_di_configurazione(regime):
    def registro():
        raise AssertionError("Non leggere importi con regime indeterminato")

    client = _client_riepilogo(
        lambda: SimpleNamespace(config=SimpleNamespace(fatturazione=SimpleNamespace(regime_fiscale=regime))), registro,
    )
    response = client.get("/api/v1/ui/prima-nota/riepilogo?anno=2026")
    assert response.status_code == 503
    assert response.json["ok"] is False
    assert "compensi_incassati" not in response.json


def test_riepilogo_errore_configurazione_non_diventa_ordinario():
    def fonte():
        raise OSError("Fonte indisponibile")

    client = _client_riepilogo(fonte, lambda: pytest.fail("Non leggere il registro"))
    assert client.get("/api/v1/ui/prima-nota/riepilogo?anno=2026").status_code == 503


def test_riepilogo_forfettario_route_e_permessi(tmp_path):
    def config():
        return SimpleNamespace(config=SimpleNamespace(fatturazione=SimpleNamespace(regime_fiscale="RF19")))
    registro = _registro(tmp_path)
    client = _client_riepilogo(config, lambda: registro)
    response = client.get("/api/v1/ui/prima-nota/riepilogo?anno=2026")
    assert response.status_code == 200
    assert response.json["regime"] == "forfettario"
    assert response.json["compensi_incassati"] == 12000
    denied = _client_riepilogo(lambda: pytest.fail("Non leggere config senza permesso"), lambda: registro, permesso=False)
    assert denied.get("/api/v1/ui/prima-nota/riepilogo").status_code == 403


def _registro(tmp_path):
    registro = GestionePrimaNota(str(tmp_path / "prima_nota.json"))
    registro.registra(data="2026-02-10", tipo="INCASSO", importo=10000, categoria="onorari")
    registro.registra(data="2026-03-10", tipo="INCASSO", importo=2000, categoria="onorari")
    registro.registra(data="2026-03-11", tipo="INCASSO", importo=300, categoria="anticipazioni_rimborsate")
    registro.registra(data="2026-04-01", tipo="PAGAMENTO", importo=1500, categoria="spese_studio")
    registro.registra(data="2026-04-02", tipo="PAGAMENTO", importo=300, categoria="anticipazioni_clienti")
    registro.registra(data="2026-06-30", tipo="PAGAMENTO", importo=1200, categoria="contributi_previdenziali")
    registro.registra(data="2025-12-30", tipo="INCASSO", importo=999, categoria="onorari")
    return registro


def test_riepilogo_ordinario_per_cassa_con_storno(tmp_path):
    registro = _registro(tmp_path)
    secondo = [m for m in registro.registro() if m.importo == 2000][0]
    registro.storna(secondo.id, motivo="Incasso registrato due volte")
    esito = riepilogo_annuale(registro, 2026, regime="RF01")
    assert esito["compensi_incassati"] == 10000.0  # lo storno si toglie dagli onorari
    assert esito["spese_deducibili"] == 1500.0 and esito["anticipazioni_per_clienti"] == 300.0
    assert esito["stima"]["reddito_lavoro_autonomo"] == 8500.0
    assert esito["mesi"][1] == {"mese": "feb", "incassi": 10000.0, "pagamenti": 0.0}


def test_riepilogo_forfettario_usa_il_coefficiente_del_78(tmp_path):
    esito = riepilogo_annuale(_registro(tmp_path), 2026, regime="RF19")
    stima = esito["stima"]
    assert stima["reddito_forfettario"] == 9360.0  # 12.000 × 78%
    assert stima["imponibile"] == 8160.0 and stima["aliquota"] == 15.0
    assert stima["imposta_sostitutiva"] == 1224.0
    assert riepilogo_annuale(_registro(tmp_path / "b"), 2026, regime="RF19", startup=True)["stima"]["aliquota"] == 5.0


def _parcella(numero, data, *, trasmessa=True, iva=220.0, imponibile=1000.0, stato="EMESSA", split=False):
    return SimpleNamespace(
        numero=numero, data_emissione=data, id_cliente="C1", stato=SimpleNamespace(value=stato),
        sdi_identificativo="123" if trasmessa else "", sdi_data_invio="", iva=iva, imponibile=imponibile,
        cassa_forense=imponibile * 0.04, aliquota_iva=22.0, iva_applicabile=True, totale_documento=imponibile + iva,
        dati_personalizzati={"document": {"esigibilita_iva": "S" if split else "I"}},
    )


def test_registro_fatture_emesse_e_iva_a_debito():
    fatturazione = SimpleNamespace(tutte=lambda: [
        _parcella("2026/1", "2026-01-15"), _parcella("2026/2", "2026-05-20", iva=110.0, imponibile=500.0),
        _parcella("2026/3", "2026-05-21", trasmessa=False), _parcella("2026/4", "2026-06-01", stato="BOZZA"),
        _parcella("2026/5", "2026-11-03", split=True), _parcella("2025/9", "2025-12-30"),
    ])
    registro = registro_fatture_emesse(fatturazione, 2026)
    assert [f["numero"] for f in registro["fatture"]] == ["2026/1", "2026/2", "2026/5"]
    assert registro["proforma_escluse"] == 1
    liquidazioni = {r["periodo"]: r for r in registro["liquidazioni"]}
    assert liquidazioni["1° trimestre"]["iva_a_debito"] == 220.0 and liquidazioni["1° trimestre"]["interessi_1_per_cento"] == 2.2
    assert liquidazioni["2° trimestre"]["iva_a_debito"] == 110.0
    assert "4° trimestre" not in liquidazioni  # scissione dei pagamenti: IVA versata dall'ente
    assert "2026/5;2026-11-03" in csv_registro(registro)


def test_lex_periodicita_iva_mensile_nel_riepilogo_e_nel_csv(tmp_path):
    from lex.http_riepilogo_prima_nota import riepilogo_prima_nota_http_payload

    registro = _registro(tmp_path)
    fatture = SimpleNamespace(tutte=lambda: [_parcella("2026/1", "2026-01-15")])
    core = {
        "get_prima_nota": lambda: registro,
        "get_config_studio": lambda: SimpleNamespace(config=SimpleNamespace(
            fatturazione=SimpleNamespace(regime_fiscale="RF01"),
        )),
        "get_fatturazione": lambda: fatture,
        "audit": lambda *args, **kwargs: None,
    }
    app = Flask(__name__)
    app.extensions["core_runtime"] = core
    register_contabilita_routes(app, core)

    @app.before_request
    def utente():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda _: True)

    with app.test_request_context():
        utente()
        esito = riepilogo_prima_nota_http_payload("Mostra il riepilogo annuale della Prima nota 2026 IVA mensile")
    blocchi = esito["lex_unified_chat"]["renderer_blocks"]
    iva = next(scheda for scheda in blocchi if scheda["title"] == "Registro fatture emesse")
    nativo = app.test_client().get("/api/v1/ui/prima-nota/riepilogo?anno=2026&periodicita=mensile").get_json()
    periodo, = [voce["periodo"] for voce in nativo["registro_iva"]["liquidazioni"]]
    assert any(campo["label"] == periodo for campo in iva["fields"])
    assert all("periodicita=mensile" in azione["href"] for azione in blocchi[-1]["items"])
    assert app.test_client().get(blocchi[-1]["items"][-1]["href"]).status_code == 200


def test_lex_pagina_le_fatture_visibili_e_riusa_le_liquidazioni_native(tmp_path, monkeypatch):
    from lex.http_riepilogo_prima_nota import riepilogo_prima_nota_http_payload
    from pct.formatting import format_euro_it

    fatture = []
    for numero in range(1, 11):
        fattura = _parcella(f"2026/{numero}", f"2026-01-{numero:02d}", split=numero == 9)
        fattura.id = f"fattura-{numero}"
        if numero == 10:
            fattura.id_cliente = "CLIENTE-RISERVATO"
        fatture.append(fattura)
    fatture.append(_parcella("Proforma da escludere", "2026-01-19", trasmessa=False))
    fatturazione = SimpleNamespace(tutte=lambda: fatture)
    core = {
        "get_prima_nota": lambda: _registro(tmp_path),
        "get_config_studio": lambda: SimpleNamespace(config=SimpleNamespace(
            fatturazione=SimpleNamespace(regime_fiscale="RF01"),
        )),
        "get_fatturazione": lambda: fatturazione,
        "audit": lambda *args, **kwargs: None,
    }
    app = Flask(__name__)
    app.extensions["core_runtime"] = core
    register_contabilita_routes(app, core)
    monkeypatch.setattr("web.services.clienti_visibilita.cliente_visibile", lambda cliente_id: cliente_id == "C1")

    @app.before_request
    def utente():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda _: True)

    with app.test_request_context():
        utente()
        comando = "Consulta il registro delle fatture emesse 2026"
        prima = riepilogo_prima_nota_http_payload(comando)
        seconda = riepilogo_prima_nota_http_payload(comando + " pagina 2")
        fuori_pagina = riepilogo_prima_nota_http_payload(comando + " pagina 3")
        liquidazioni = riepilogo_prima_nota_http_payload("Mostra le liquidazioni IVA 2026 mensile")
        csv = riepilogo_prima_nota_http_payload("Esporta il registro delle fatture emesse in CSV per il 2026 mensile")
        fuori_intervallo = riepilogo_prima_nota_http_payload("Consulta il registro IVA 1900")
    assert "Fatture visibili 9. Pagina 1 di 2" in prima["answer"]
    assert "Fatture visibili 9. Pagina 2 di 2" in seconda["answer"]
    assert "disponibili in 2 pagine" in fuori_pagina["answer"]
    assert "anno dal 2000 al 2100" in fuori_intervallo["answer"]
    _, _, nona, azioni = seconda["lex_unified_chat"]["renderer_blocks"]
    assert nona["title"] == "Fattura 2026/9"
    assert {"label": "Esigibilità", "value": "scissione dei pagamenti"} in nona["fields"]
    assert azioni["items"][-1]["href"] == "/fatturazione?id_documento=fattura-9"
    assert "fattura-10" not in str(prima) and "fattura-10" not in str(seconda)
    assert "Proforma da escludere" not in str(prima) and "Proforma da escludere" not in str(seconda)

    riepilogo, mensili, azioni_mensili = liquidazioni["lex_unified_chat"]["renderer_blocks"]
    assert {"label": "Proforma escluse", "value": "1"} in riepilogo["fields"]
    native = app.test_client().get("/api/v1/ui/prima-nota/riepilogo?anno=2026&periodicita=mensile").get_json()
    assert mensili["fields"] == [
        {"label": voce["periodo"], "value": format_euro_it(voce["iva_a_debito"])}
        for voce in native["registro_iva"]["liquidazioni"]
    ]
    href = csv["lex_unified_chat"]["renderer_blocks"][0]["items"][0]["href"]
    assert href == azioni_mensili["items"][0]["href"]
    atteso = csv_registro(registro_fatture_emesse(fatturazione, 2026, periodicita="mensile"))
    assert app.test_client().get(href).get_data(as_text=True) == atteso
