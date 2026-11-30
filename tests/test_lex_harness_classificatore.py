"""Client del classificatore di Lex (lex/harness/classificatore.py) e variante M, con un server llama.cpp finto."""
from __future__ import annotations

import json
import time


from lex.harness import classificatore
from tests.lex_riconoscimento_finto import (CAPARRA, OPPOSIZIONE, risposta_finta as _risposta, scelta as _scelta,  # noqa: F401
                                            server, solo_regole as _solo_regole)


def test_spento_decidono_le_sole_regole(monkeypatch):
    monkeypatch.delenv("LEX_CLASSIFICATORE_URL", raising=False)
    classificatore.azzera()
    assert classificatore.classifica(CAPARRA) is None
    s = _scelta(CAPARRA, "M")
    assert s.fonte == "regole" and s.regola[0] == "caparra_confirmatoria" and not s.precisazione


def test_server_che_non_risponde_torna_alle_regole(monkeypatch):
    monkeypatch.setenv("LEX_CLASSIFICATORE_URL", "http://127.0.0.1:9/v1")   # porta chiusa
    classificatore.azzera()
    inizio = time.monotonic()
    s = _scelta(CAPARRA, "M")
    assert s.fonte == "regole" and s.regola[0] == "caparra_confirmatoria"
    assert time.monotonic() - inizio < 3
    # dopo l'errore resta spento per un po': nessuna nuova attesa
    assert classificatore.classifica(OPPOSIZIONE) is None
    classificatore.azzera()


def test_timeout_breve_torna_alle_regole(server):
    server.risposta = _risposta('{"regola": "caparra_confirmatoria", "lato": "attivo", "confidenza": "alta"}')
    # Il limite corto vale a servizio caldo: la prima chiamata (avvio a freddo) ha il limite largo di attesa.py.
    assert classificatore.classifica(OPPOSIZIONE) is not None
    server.attesa = 2.5
    inizio = time.monotonic()
    s = _scelta(CAPARRA, "M")
    assert time.monotonic() - inizio < 2.4
    assert s.fonte == "regole" and s.regola[0] == "caparra_confirmatoria"


def test_richiesta_al_server_senza_ragionamento_e_con_logprobs(server):
    server.risposta = _risposta('{"regola": "caparra_confirmatoria", "lato": "attivo", "confidenza": "alta"}')
    classificatore.classifica(CAPARRA)
    corpo = server.richieste[-1]
    assert corpo["temperature"] == 0 and corpo["logprobs"] is True
    assert corpo["chat_template_kwargs"] == {"enable_thinking": False}
    assert corpo["messages"][1]["content"] == CAPARRA


def test_confidenza_dai_logprobs_e_id_inesistente_scartato(server):
    server.risposta = _risposta('{"regola": "caparra_confirmatoria", "lato": "attivo", "confidenza": "alta"}', prob=0.64)
    e = classificatore.classifica(CAPARRA)
    assert e.regola == "caparra_confirmatoria" and abs(e.confidenza - 0.64) < 0.01 and not e.alta
    classificatore.azzera()
    server.risposta = _risposta('{"regola": "regola_inventata", "lato": "attivo", "confidenza": "alta"}')
    assert classificatore.classifica(CAPARRA) is None
    classificatore.azzera()
    server.risposta = {"choices": [{"message": {"content": "non è JSON"}}]}
    assert classificatore.classifica(CAPARRA) is None


def test_lato_non_ammesso_per_la_regola_scartato(server):
    server.risposta = _risposta('{"regola": "caparra_confirmatoria", "lato": "passivo", "confidenza": "alta"}')
    assert classificatore.classifica(CAPARRA) is None
    assert _scelta(CAPARRA, "M").fonte == "regole"




def test_decodifica_vincolata_con_gli_id_e_i_lati_del_catalogo(server):
    server.risposta = _risposta('{"regola": "caparra_confirmatoria", "lato": "attivo", "confidenza": "alta"}')
    classificatore.classifica(CAPARRA)
    g = server.richieste[-1]["grammar"]
    assert '"caparra_confirmatoria\\", \\"lato\\": \\"attivo\\""' in g
    assert '"separazione_consensuale\\", \\"lato\\": null"' in g
    assert "regola_inventata" not in g and g.startswith("root ::= pos | neg")
    # con i candidati ammessi la grammatica contiene solo quelli
    classificatore.classifica(CAPARRA, ammessi=("caparra_confirmatoria", "recesso_contratto"))
    g = server.richieste[-1]["grammar"]
    assert "recesso_contratto" in g and "separazione_consensuale" not in g


def test_fuori_dai_candidati_ammessi_scartato(server):
    server.risposta = _risposta('{"regola": "caparra_confirmatoria", "lato": "attivo", "confidenza": "alta"}')
    assert classificatore.classifica(CAPARRA, ammessi=("recesso_contratto", "con_recesso")) is None


def test_m_confidenza_alta_decide_il_modello_anche_contro_le_regole(server):
    server.risposta = _risposta('{"regola": "recesso_contratto", "lato": "attivo", "confidenza": "alta"}')
    s = _scelta(CAPARRA, "M")
    assert s.regola[0] == "recesso_contratto" and s.fonte == "classificatore"


def test_m_confidenza_bassa_chiede_fra_le_scelte_del_modello(server):
    server.risposta = _risposta('{"regola": "recesso_contratto", "lato": "attivo", "confidenza": "alta"}', prob=0.4,
                                alternative=[("caparra_conf", 0.35)])
    s = _scelta(CAPARRA, "M")
    assert s.regola is None and s.precisazione == ("recesso_contratto", "caparra_confirmatoria")


def test_m_nessuna_regola(server):
    server.risposta = _risposta(json.dumps({"regola": None, "precisazione": "Che cosa è successo?", "candidati": []}))
    s = _scelta("mi può aiutare?", "M")
    assert s.regola is None and not s.precisazione and s.fonte == "classificatore"
