from __future__ import annotations

import pytest

from pct.uffici_competenti import GIUSTIZIA_MAP_VIEW_URL, _find_comune_option, ricerca_uffici_competenti


_SOURCE_I_GRAVE = "\u0117"

GIUSTIZIA_MAP_HTML = f"""
<html><body>
<span class="testo_xml" id="blocco_xml">
&lt;uffici&gt;
  &lt;ufficio nomeufficio="Tribunale di PALMI"&gt;
    &lt;indirizzo&gt;Via Roma&lt;/indirizzo&gt;
    &lt;comune&gt;PALMI&lt;/comune&gt;
    &lt;cap&gt;89015&lt;/cap&gt;
    &lt;telefono&gt;0966 - 4169&lt;/telefono&gt;
    &lt;email&gt;tribunale.palmi@giustizia.it&lt;/email&gt;
    &lt;pec&gt;tribunale.palmi@giustiziacert.it&lt;/pec&gt;
    &lt;assistenza_pct&gt;
      &lt;telefono&gt;0966/416238&lt;/telefono&gt;
      &lt;orari&gt;dal luned{_SOURCE_I_GRAVE} al venerd{_SOURCE_I_GRAVE} dalle 12.30 alle 14.00&lt;/orari&gt;
    &lt;/assistenza_pct&gt;
  &lt;/ufficio&gt;
  &lt;ufficio&gt;
    &lt;nome&gt;Giudice di Pace di PALMI&lt;/nome&gt;
    &lt;indirizzo&gt;Via Oberdan, 26&lt;/indirizzo&gt;
    &lt;comune&gt;PALMI&lt;/comune&gt;
    &lt;telefono&gt;0966 - 248557&lt;/telefono&gt;
    &lt;email&gt;gdp.palmi@giustizia.it&lt;/email&gt;
    &lt;pec&gt;gdp.palmi@giustiziacert.it&lt;/pec&gt;
  &lt;/ufficio&gt;
  &lt;ufficio&gt;
    &lt;nome&gt;Unep presso il Tribunale di PALMI&lt;/nome&gt;
    &lt;indirizzo&gt;Via Sauro, snc&lt;/indirizzo&gt;
    &lt;comune&gt;PALMI&lt;/comune&gt;
    &lt;pec&gt;unep.tribunale.palmi@giustiziacert.it&lt;/pec&gt;
  &lt;/ufficio&gt;
  &lt;ufficio&gt;
    &lt;nome&gt;Procura della Repubblica presso il Tribunale per i Minorenni di REGGIO CALABRIA&lt;/nome&gt;
    &lt;indirizzo&gt;Via minorenni&lt;/indirizzo&gt;
    &lt;comune&gt;REGGIO CALABRIA&lt;/comune&gt;
    &lt;pec&gt;procmin.reggiocalabria@giustiziacert.it&lt;/pec&gt;
  &lt;/ufficio&gt;
  &lt;ufficio&gt;
    &lt;nome&gt;Corte Suprema di Cassazione di ROMA&lt;/nome&gt;
    &lt;indirizzo&gt;Piazza Cavour&lt;/indirizzo&gt;
    &lt;comune&gt;ROMA&lt;/comune&gt;
  &lt;/ufficio&gt;
&lt;/uffici&gt;
</span>
</body></html>
"""


def test_ricerca_uffici_competenti_parse_ministero_senza_cache():
    payload = ricerca_uffici_competenti(
        "Taurianova",
        fetcher=lambda _comune, _timeout: GIUSTIZIA_MAP_HTML,
    )

    assert payload["comune"] == "Taurianova"
    assert payload["source"]["url"] == GIUSTIZIA_MAP_VIEW_URL
    assert payload["totalOfficial"] == 5
    assert payload["totalVisible"] == 4
    assert [office["name"] for office in payload["offices"]] == [
        "Giudice di Pace di PALMI",
        "Tribunale di PALMI",
        "Unep presso il Tribunale di PALMI",
        "Procura della Repubblica presso il Tribunale per i Minorenni di REGGIO CALABRIA",
    ]
    tribunale = next(office for office in payload["offices"] if office["kind"] == "tribunale")
    assert tribunale["assistenzaPct"]["orari"] == "dal lunedì al venerdì dalle 12.30 alle 14.00"
    assert any(action["label"] == "Usa nel fascicolo" for action in tribunale["actions"])
    assert payload["warnings"]
    assert "fonte ministeriale" in payload["notes"][0]


def test_ricerca_uffici_competenti_visualizza_uffici_speciali_su_richiesta():
    payload = ricerca_uffici_competenti(
        "Taurianova",
        includi_speciali=True,
        fetcher=lambda _comune, _timeout: GIUSTIZIA_MAP_HTML,
    )

    assert payload["totalVisible"] == 5
    assert payload["offices"][-1]["name"] == "Corte Suprema di Cassazione di ROMA"


def test_ricerca_uffici_competenti_filtra_tipologia_e_solo_pec():
    payload = ricerca_uffici_competenti(
        "Taurianova",
        includi_speciali=True,
        tipi_ufficio=["procura_minorenni"],
        solo_pec=True,
        fetcher=lambda _comune, _timeout: GIUSTIZIA_MAP_HTML,
    )

    assert payload["totalVisible"] == 1
    assert payload["offices"][0]["kind"] == "procura_minorenni"
    assert payload["offices"][0]["pec"] == "procmin.reggiocalabria@giustiziacert.it"


def test_ricerca_uffici_competenti_arricchisce_pec_da_catalogo_ministeriale():
    html = """
    <root>
      <ufficio nomeufficio="Tribunale di PALMI">
        <indirizzo>Via Roma</indirizzo>
        <comune>PALMI</comune>
        <pec/>
      </ufficio>
      <ufficio>
        <nome>Giudice di Pace di PALMI</nome>
        <comune>PALMI</comune>
        <pec/>
      </ufficio>
    </root>
    """

    payload = ricerca_uffici_competenti(
        "Palmi",
        includi_speciali=True,
        tipi_ufficio=["tribunale", "giudice_pace"],
        solo_pec=True,
        fetcher=lambda _comune, _timeout: html,
    )

    assert [office["kind"] for office in payload["offices"]] == ["giudice_pace", "tribunale"]
    assert payload["offices"][0]["pec"] == "gdp.palmi@civile.ptel.giustiziacert.it"
    assert payload["offices"][1]["pec"] == "tribunale.palmi@civile.ptel.giustiziacert.it"


def test_ricerca_uffici_competenti_seleziona_comune_esatto_da_lista_ministeriale():
    html = """
    <select name="comune" class="cerca_for" id="comune">
      <option value="">Scegli...</option>
      <option value="18080057#Palmi">Palmi (RC)</option>
      <option value="11044056#Palmiano">Palmiano (AP)</option>
    </select>
    """

    assert _find_comune_option(html, "Palmi") == "18080057#Palmi"


@pytest.mark.parametrize("comune", ["", "A", "\x01Palmi"])
def test_ricerca_uffici_competenti_valida_comune(comune: str):
    with pytest.raises(ValueError):
        ricerca_uffici_competenti(comune, fetcher=lambda _comune, _timeout: GIUSTIZIA_MAP_HTML)


def test_lex_distingue_codice_e_pec_esatti_dalla_ricerca_testuale():
    from lex.http_uffici_giudiziari import _CAMPI_RICERCA, _ufficio_corrisponde

    ufficio = dict.fromkeys(_CAMPI_RICERCA, "")
    ufficio.update({
        "nome": "Tribunale di esempio",
        "tipo": "TRIBUNALE",
        "codice": "U1234",
        "codiceMinistero": "M1234",
        "pec": "esempio@pec.test",
        "indirizziTelematici": [{"pec": "protocollo@pec.test"}],
        "certificatoCifratura": {"codiceUfficio": "", "stato": "", "nomeCertificatoCifra": ""},
    })
    assert _ufficio_corrisponde(ufficio, "codice u1234", "TRIBUNALE")
    assert _ufficio_corrisponde(ufficio, "codice ministeriale m1234", "")
    assert _ufficio_corrisponde(ufficio, "pec esempio@pec.test", "")
    assert _ufficio_corrisponde(ufficio, "pec protocollo@pec.test", "")
    assert _ufficio_corrisponde(ufficio, "u123", "")
    assert not _ufficio_corrisponde(ufficio, "codice u123", "")
    assert not _ufficio_corrisponde(ufficio, "codice ministeriale u1234", "")
    assert not _ufficio_corrisponde(ufficio, "pec esempio@pec", "")
    assert not _ufficio_corrisponde(ufficio, "codice u1234", "PROCURA")


def test_lex_pagina_uffici_con_e_senza_filtro():
    from lex.http_uffici_giudiziari import _RICERCA

    assert _RICERCA.fullmatch("Cerca uffici giudiziari pagina 2").groupdict() == {
        "query": None, "tipo": None, "pagina": "2",
    }
    assert _RICERCA.fullmatch("Cerca uffici giudiziari tipo TRIBUNALE Roma pagina 3").groupdict() == {
        "query": "Roma", "tipo": "TRIBUNALE", "pagina": "3",
    }


def test_lex_pagina_report_variazioni_uffici_dall_azione():
    from types import SimpleNamespace

    from flask import Flask, g, jsonify

    from lex.http_uffici_giudiziari import uffici_giudiziari_http_payload

    app = Flask(__name__)
    app.view_functions["api_uffici_variazioni"] = lambda: jsonify(
        verificato_il="2026-12-01",
        aggiunti=[{"nome": f"Ufficio {indice}"} for indice in range(10)],
    )
    with app.test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda permesso: permesso == "utenti.leggi")
        prima = uffici_giudiziari_http_payload("Mostra il report variazioni degli uffici giudiziari")
        blocchi = prima["lex_unified_chat"]["renderer_blocks"]
        assert [blocco["title"] for blocco in blocchi[1:-1]] == [f"Ufficio {i}" for i in range(8)]
        avanti, = blocchi[-1]["items"]
        assert avanti["label"] == "Pagina successiva"
        seconda = uffici_giudiziari_http_payload(avanti["prompt"])
        blocchi = seconda["lex_unified_chat"]["renderer_blocks"]
        assert [blocco["title"] for blocco in blocchi[1:-1]] == ["Ufficio 8", "Ufficio 9"]
        indietro, = blocchi[-1]["items"]
        assert indietro["label"] == "Pagina precedente"
        assert indietro["prompt"].endswith("pagina 1")


def test_lex_repertorio_apre_il_codice_esatto_e_pagina_i_risultati(monkeypatch):
    from types import SimpleNamespace
    from urllib.parse import parse_qs, urlsplit

    from flask import Flask, g
    from lex.http_uffici_giudiziari import uffici_giudiziari_http_payload as lex
    from pct import uffici_giudiziari
    from web.services.react_telematico_bridge import build_react_tribunali_payload

    uffici = [
        {"nome": f"Tribunale di Prova {i}", "codice": f"U{i}", "tipo": "TRIBUNALE", "pec": f"ufficio{i}@pec.test"}
        for i in range(10)
    ]
    uffici.append({"nome": "Procura di Prova", "codice": "P1", "tipo": "PROCURA"})
    gestore = SimpleNamespace(
        carica=lambda: uffici, stato=lambda: {"sorgente": "Collaudo", "aggiornato_il": "2026-12-01", "scaduta": False},
    )
    monkeypatch.setattr(uffici_giudiziari, "get_gestore", lambda: gestore)

    domanda = "Cerca uffici giudiziari tipo tribunale Prova"
    report = "Mostra lo stato dell’elenco degli uffici giudiziari"
    with Flask(__name__).test_request_context():
        assert "non consente" in lex(domanda)["answer"]
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda _: False)
        assert "non consente" in lex(report)["answer"]
        nativo = build_react_tribunali_payload()
        prima = lex(domanda)["lex_unified_chat"]["renderer_blocks"]
        assert [blocco["title"] for blocco in prima[1:-1]] == [ufficio["nome"] for ufficio in nativo["offices"][:8]]
        avanti, = prima[-1]["items"]
        seconda = lex(avanti["prompt"])["lex_unified_chat"]["renderer_blocks"]
        assert [blocco["title"] for blocco in seconda[1:-1]] == ["Tribunale di Prova 8", "Tribunale di Prova 9"]
        assert "in 2 pagine" in lex(domanda + " pagina 3")["answer"]

        esatta = lex("Cerca ufficio giudiziario PEC ufficio1@pec.test")
        riepilogo, scheda = esatta["lex_unified_chat"]["renderer_blocks"]
        assert scheda["title"] == "Tribunale di Prova 1"
        assert {"label": "Codice ufficio", "value": "U1"} in scheda["fields"]
        assert parse_qs(urlsplit(riepilogo["actions"][0]["href"]).query) == {"q": ["ufficio1@pec.test"]}
        assert "Nessun ufficio corrisponde" in lex("Cerca ufficio giudiziario codice U")["answer"]

        g.utente_corrente = SimpleNamespace(ha_permesso=lambda scope: scope == "utenti.leggi")
        stato, = lex(report)["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "Uffici censiti", "value": str(nativo["summary"]["total"])} in stato["fields"]
