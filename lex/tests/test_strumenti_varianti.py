"""Validatore delle chiamate del modello e varianti della scelta dello strumento, con un server finto.

Il server finto parla come llama.cpp (``POST /v1/chat/completions``) e risponde con la chiamata preparata dal test, o
tace oltre il tempo massimo. Si prova: chiamata valida usata, chiamata non valida scartata (e Lex propone le
categorie), server lento o spento (restano le regole), regole che vincono sul calcolatore (il modello non si interroga).
"""
from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from lex.strumenti import modello as mod
from lex.strumenti import varianti
from lex.strumenti.scelta import scegli_ibrida
from lex.strumenti.validatore import valida, valida_tutte

DOMANDA_MUTA = "Ho un dubbio su una questione del mio assistito"  # le regole non scelgono nulla
DOMANDA_CALCOLO = "Calcola gli interessi legali su 10.000 euro dal 01/01/2024 al 01/01/2025"


class _Server:
    def __init__(self):
        self.risposta: object = {"strumenti": []}
        self.attesa = 0.0
        self.attese: list[float] = []  # attese delle prime richieste, una per richiesta; poi vale ``attesa``
        self.richieste: list[dict] = []
        server = self

        class Gestore(BaseHTTPRequestHandler):
            def do_POST(self):
                corpo = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                server.richieste.append(corpo)
                time.sleep(server.attese.pop(0) if server.attese else server.attesa)
                testo = server.risposta if isinstance(server.risposta, str) else json.dumps(server.risposta)
                dati = json.dumps({"choices": [{"message": {"content": testo}}]}).encode()
                try:
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(dati)
                except OSError:
                    pass

            def log_message(self, *a):
                pass

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Gestore)
        self.http.daemon_threads = True
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.http.server_address[1]}/v1"

    def config(self, timeout=4.0, riscaldamento=0.0):
        return varianti.Config(modello=mod.ConfigModello(url=self.url, nome="finto", timeout=timeout, riscaldamento=riscaldamento))


@pytest.fixture
def server():
    s = _Server()
    yield s
    s.http.shutdown()


# ------------------------------------------------------------------------------------------------ validatore
def test_chiamata_valida_resta_com_e():
    e = valida({"nome": "norma_per_argomento", "parametri": {"argomento": "caparra confirmatoria"}})
    assert e.valida and e.chiamata["parametri"] == {"argomento": "caparra confirmatoria"} and not e.correzioni


@pytest.mark.parametrize("chiamata, motivo", [
    ({"nome": "strumento_inventato", "parametri": {}}, "inesistente"),
    ({"nome": "calcolo", "parametri": {"strumento": "calcolatore_inventato"}}, "non è fra le scelte"),
    ({"nome": "calcolo", "parametri": {"strumento": "interessi", "campi": {"int_inventato": 3}}}, "non dichiarato"),
    ({"nome": "norma_per_argomento", "parametri": {"argomento": "caparra", "fonte": "web"}}, "non previsto"),
    ({"nome": "norma_testo_vigente", "parametri": {"atto": "c.c."}}, "obbligatorio"),
    ({"nome": "giustizia_amministrativa", "parametri": {"organo": "corte dei conti"}}, "scelte ammesse"),
    ({"nome": "calcolo", "parametri": {"strumento": "interessi", "campi": {"int_capitale": "2.400"}}}, "non è un numero"),
    ({"nome": "agenda_udienze", "parametri": {"dal": "31/02/2026"}}, "gg/mm/aaaa"),
    ({"nome": "scadenziario", "parametri": {"fascicolo": "corrente"}}, "senza un fascicolo aperto"),
    (["calcolo"], "non è un oggetto"),
    ({"parametri": {}}, "manca il nome"),
])
def test_chiamata_non_valida_si_scarta_con_il_motivo(chiamata, motivo):
    e = valida(chiamata)
    assert not e.valida and any(motivo in m for m in e.errori), e.errori


def test_si_correggono_solo_le_forme_certe_e_si_scrive_il_motivo():
    e = valida({"nome": "calcolo", "parametri": {"strumento": "interessi", "campi": {
        "int_data_inizio": "2024-01-01", "int_data_fine": "2025-01-01T00:00:00", "int_capitale": "10000", "int_tipo": "Legali"}}})
    assert e.valida, e.errori
    assert e.chiamata["parametri"]["campi"] == {"int_data_inizio": "01/01/2024", "int_data_fine": "01/01/2025",
                                                "int_capitale": 10000, "int_tipo": "legali"}
    assert len(e.correzioni) == 4 and all("→" in c for c in e.correzioni)


def test_converte_solo_i_limiti_interi_e_le_opzioni_di_ricerca_esplicite():
    avvisi = valida({"nome": "avvisi_utente", "parametri": {"limite": " 12 "}})
    assert avvisi.valida and avvisi.chiamata["parametri"]["limite"] == 12
    assert not valida({"nome": "avvisi_utente", "parametri": {"limite": "12,5"}}).valida
    ricerca = valida({"nome": "web_ufficiale", "parametri": {"cerca": "test", "solo_ufficiali": "TRUE"}})
    assert ricerca.valida and ricerca.chiamata["parametri"]["solo_ufficiali"] is True
    assert not valida({"nome": "web_ufficiale", "parametri": {"cerca": "test", "solo_ufficiali": "forse"}}).valida


def test_data_iso_inesistente_non_si_corregge():
    assert not valida({"nome": "agenda_udienze", "parametri": {"dal": "2026-02-31"}}).valida


def test_fascicolo_corrente_ammesso_con_il_fascicolo_aperto():
    assert valida({"nome": "scadenziario", "parametri": {"fascicolo": "corrente"}}, fascicolo_aperto=True).valida


def test_valida_tutte_toglie_i_doppioni_e_scarta_le_non_valide():
    c = {"nome": "avvisi_utente", "parametri": {}}
    valide, esiti = valida_tutte([c, c, {"nome": "x"}])
    assert valide == [c] and sum(not e.valida for e in esiti) == 1
    assert valida_tutte("testo")[0] == []


def test_istruzioni_del_modello_uguali_a_quelle_dell_addestramento():
    assert mod.istruzioni().startswith("Strumenti di IUSENTRA") and mod.istruzioni().endswith(mod.REGOLE)


# ------------------------------------------------------------------------------------------------ variante C (ibrida)
def test_c_usa_la_chiamata_valida_del_modello_quando_le_regole_tacciono(server):
    server.risposta = {"strumenti": [{"nome": "clienti_soggetti", "parametri": {"dato": "anagrafica"}}]}
    e = scegli_ibrida(DOMANDA_MUTA, config=server.config())
    assert e.origine == "modello" and e.chiamate == [{"nome": "clienti_soggetti", "parametri": {"dato": "anagrafica"}}]
    assert len(server.richieste) == 1 and server.richieste[0]["messages"][1]["content"] == DOMANDA_MUTA


def test_c_corregge_la_data_iso_e_lo_scrive(server):
    server.risposta = {"strumenti": [{"nome": "agenda_udienze", "parametri": {"dal": "2026-12-01"}}]}
    e = scegli_ibrida(DOMANDA_MUTA, config=server.config())
    assert e.chiamate == [{"nome": "agenda_udienze", "parametri": {"dal": "01/12/2026"}}] and e.correzioni


def test_c_scarta_la_chiamata_non_valida_e_propone_le_categorie(server):
    server.risposta = {"strumenti": [{"nome": "calcolo", "parametri": {"strumento": "interessi_inventati"}},
                                     {"nome": "ricerca_globale", "parametri": {"cerca": "x"}}]}
    e = scegli_ibrida(DOMANDA_MUTA, config=server.config())
    assert e.chiamate == [] and e.origine == "nessuna"
    assert len(e.scartate) == 2 and all(s["errori"] for s in e.scartate)
    # Nessun calcolatore e non è un calcolo: la risposta ordinaria (ricerca unica e strumenti legali), senza categorie.
    assert e.dettagli["senza_calcolatore"] == "ordinaria" and not e.scelte


def test_c_risposta_non_json_scartata(server):
    server.risposta = "non so"
    e = scegli_ibrida(DOMANDA_MUTA, config=server.config())
    assert e.chiamate == [] and e.scartate and e.dettagli["senza_calcolatore"]


def test_c_timeout_restano_le_regole(server):
    server.attesa = 2.0
    inizio = time.perf_counter()
    e = scegli_ibrida(DOMANDA_MUTA, config=server.config(timeout=0.3))
    assert time.perf_counter() - inizio < 1.5
    assert e.modello_disponibile is False and e.chiamate == [] and e.dettagli["senza_calcolatore"]
    calcolo = scegli_ibrida(DOMANDA_CALCOLO, config=server.config(timeout=0.3))
    assert calcolo.origine == "regole" and calcolo.chiamate[0]["parametri"]["strumento"] == "interessi"


def test_c_un_solo_ritardo_non_spegne_il_modello(server):
    """Un ritardo: la domanda seguente si ritenta subito (niente attesa in secondi), e la risposta buona lo riaccende."""
    server.risposta = {"strumenti": [{"nome": "clienti_soggetti", "parametri": {"dato": "anagrafica"}}]}
    server.attese = [1.0]  # solo la prima richiesta è lenta
    config = server.config(timeout=0.3)
    lenta = scegli_ibrida(DOMANDA_MUTA, config=config)
    assert lenta.modello_disponibile is False and not mod.in_pausa(config.modello)
    ripresa = scegli_ibrida(DOMANDA_MUTA, config=config)
    assert ripresa.modello_disponibile is True and ripresa.origine == "modello" and len(server.richieste) == 2
    assert scegli_ibrida(DOMANDA_MUTA, config=config).origine == "modello"  # e resta acceso


def test_c_server_appena_avviato_lento_solo_alla_prima_chiamata(server):
    """A freddo la prima risposta supera il limite normale: il riscaldamento ha un limite più largo e la misura intera
    ha il modello (prima: 31 domande su 31 senza risposta)."""
    server.risposta = {"strumenti": [{"nome": "clienti_soggetti", "parametri": {"dato": "anagrafica"}}]}
    server.attese = [0.8]  # la prima chiamata è lenta, poi il server è caldo
    config = server.config(timeout=0.3, riscaldamento=2.0)
    esiti = [scegli_ibrida(DOMANDA_MUTA, config=config) for _ in range(5)]
    assert all(e.origine == "modello" for e in esiti) and len(server.richieste) == 5
    assert mod._limite(config.modello) == 0.3  # dopo la prima risposta vale il limite normale


def test_riscaldamento_all_avvio_poi_limite_normale(server, monkeypatch):
    server.risposta = {"strumenti": []}
    server.attese = [0.8]
    config = server.config(timeout=0.3, riscaldamento=2.0)
    timeout_inviati = []
    urlopen = mod.urllib.request.urlopen

    def registra_timeout(req, *, timeout):
        timeout_inviati.append(timeout)
        return urlopen(req, timeout=timeout)

    monkeypatch.setattr(mod.urllib.request, "urlopen", registra_timeout)
    assert mod.riscalda(config.modello) is True and len(server.richieste) == 1
    e = scegli_ibrida(DOMANDA_MUTA, config=config)
    assert e.modello_disponibile is True
    assert len(server.richieste) == 2
    assert timeout_inviati == [2.0, 0.3]


def test_riscaldamento_troppo_lento_si_ritenta_alla_domanda_seguente(server):
    """Anche se il riscaldamento non basta, l'esclusione dura una domanda, non 10 secondi: la seguente si ritenta."""
    server.risposta = {"strumenti": [{"nome": "clienti_soggetti", "parametri": {"dato": "anagrafica"}}]}
    server.attese = [1.0]
    config = server.config(timeout=0.2, riscaldamento=0.4)
    assert scegli_ibrida(DOMANDA_MUTA, config=config).modello_disponibile is False
    assert not mod.in_pausa(config.modello)
    time.sleep(0.7)  # il server finisce la richiesta abbandonata
    assert scegli_ibrida(DOMANDA_MUTA, config=config).origine == "modello"


def test_ritardi_ripetuti_danno_l_attesa_in_secondi(server, monkeypatch):
    monkeypatch.setenv("LEX_STRUMENTI_MODELLO_PAUSA", "5")
    server.attesa = 0.5
    config = server.config(timeout=0.1)
    for _ in range(mod.RITARDI_PRIMA_DELLA_PAUSA):
        assert not mod.in_pausa(config.modello)
        scegli_ibrida(DOMANDA_MUTA, config=config)
    assert mod.in_pausa(config.modello) and len(server.richieste) == mod.RITARDI_PRIMA_DELLA_PAUSA


def test_pausa_breve_che_cresce_solo_se_le_mancate_risposte_si_ripetono(monkeypatch):
    monkeypatch.delenv("LEX_STRUMENTI_MODELLO_PAUSA", raising=False)
    assert mod._pausa(1) == mod.PAUSA_PREDEFINITA <= 10
    assert mod._pausa(2) == 2 * mod.PAUSA_PREDEFINITA and mod._pausa(10) == mod.PAUSA_MASSIMA == 60
    config = mod.ConfigModello(url="http://127.0.0.1:9/v1", timeout=0.2)
    mod.riapri(config)
    for _ in range(2):
        mod._mancata_risposta(config)
    assert mod._MANCATE[config.url] == 2
    mod._risposta_ricevuta(config)
    assert config.url not in mod._MANCATE and not mod.in_pausa(config)


def test_la_richiesta_al_modello_chiede_di_non_ragionare(server):
    server.risposta = {"strumenti": []}
    scegli_ibrida(DOMANDA_MUTA, config=server.config())
    assert server.richieste[0]["chat_template_kwargs"] == {"enable_thinking": False}


def test_c_server_spento_restano_le_regole():
    config = varianti.Config(modello=mod.ConfigModello(url="http://127.0.0.1:9/v1", timeout=0.5))
    assert scegli_ibrida(DOMANDA_MUTA, config=config).modello_disponibile is False
    assert scegli_ibrida(DOMANDA_CALCOLO, config=config).origine == "regole"


def test_c_le_regole_vincono_sul_calcolatore_e_il_modello_non_si_interroga(server):
    server.risposta = {"strumenti": [{"nome": "calcolo", "parametri": {"strumento": "rivalutazione_istat"}}]}
    e = scegli_ibrida(DOMANDA_CALCOLO, config=server.config())
    assert e.origine == "regole" and not e.modello_interrogato and server.richieste == []
    assert [c["parametri"]["strumento"] for c in e.chiamate if c["nome"] == "calcolo"] == ["interessi"]


def test_c_senza_modello_configurato_e_come_r():
    config = varianti.Config(modello=mod.ConfigModello())
    assert varianti.scegli(DOMANDA_CALCOLO, variante="C", config=config).chiamate == \
        varianti.scegli(DOMANDA_CALCOLO, variante="R", config=config).chiamate
    assert varianti.scegli(DOMANDA_MUTA, variante="C", config=config).dettagli["senza_calcolatore"] == "ordinaria"


def test_variante_sconosciuta():
    with pytest.raises(ValueError):
        varianti.scegli("x", variante="Z")


# ------------------------------------------------------------------------------------------------ variante D (vincolata)
def test_schema_vincolato_ammette_le_chiamate_valide_e_rifiuta_le_inventate():
    from lex.strumenti.mappa import mappa
    from lex.strumenti.schema_vincolato import conforme, schema

    tutto = schema()
    from lex.strumenti.scelta import scegli as regole

    for voce in mappa()["strumenti"]:  # le chiamate delle regole sugli esempi delle schede stanno nello schema
        for c in regole(voce["esempio"], fascicolo_aperto=True):
            assert conforme({"strumenti": [c.to_dict()]}, tutto), c
    buone = [{"nome": "norma_testo_vigente", "parametri": {"atto": "c.c.", "articolo": "2043"}},
             {"nome": "norma_testo_vigente", "parametri": {"atto": "d.lgs. 28/2010", "articolo": "5"}},
             {"nome": "calcolo", "parametri": {"strumento": "interessi", "campi": {"int_capitale": 10000, "int_data_inizio": "01/01/2024"}}},
             {"nome": "agenda_udienze", "parametri": {"dal": "01/12/2026"}}]
    for c in buone:
        assert conforme({"strumenti": [c]}, tutto), c
    cattive = [{"nome": "inventato", "parametri": {}},
               {"nome": "calcolo", "parametri": {"strumento": "interessi_inventati"}},
               {"nome": "calcolo", "parametri": {"strumento": "interessi", "campi": {"int_capitale": "10000"}}},
               {"nome": "calcolo", "parametri": {"strumento": "interessi", "campi": {"campo_inventato": 1}}},
               {"nome": "agenda_udienze", "parametri": {"dal": "2026-12-01"}},
               {"nome": "norma_testo_vigente", "parametri": {"atto": "codice dei consumatori", "articolo": "33"}},
               {"nome": "norma_per_argomento", "parametri": {}}]
    for c in cattive:
        assert not conforme({"strumenti": [c]}, tutto), c


def test_schema_limitato_ai_candidati():
    from lex.strumenti.schema_vincolato import conforme, schema

    sch = schema(["avvisi_utente", "calcolo:interessi"], almeno=1)
    assert conforme({"strumenti": [{"nome": "avvisi_utente", "parametri": {}}]}, sch)
    assert not conforme({"strumenti": [{"nome": "ricerca_studio", "parametri": {"cerca": "x"}}]}, sch)
    assert not conforme({"strumenti": [{"nome": "calcolo", "parametri": {"strumento": "tfr"}}]}, sch)
    assert not conforme({"strumenti": []}, sch)


def test_d_manda_lo_schema_al_server_e_usa_la_chiamata(server):
    server.risposta = {"strumenti": [{"nome": "avvisi_utente", "parametri": {}}]}
    e = varianti.scegli(DOMANDA_CALCOLO, variante="D", config=server.config())
    assert e.origine == "modello" and e.chiamate == [{"nome": "avvisi_utente", "parametri": {}}]
    formato = server.richieste[0]["response_format"]
    assert formato["type"] == "json_schema" and "anyOf" in json.dumps(formato["json_schema"]["schema"])


def test_d_validatore_dopo_lo_schema_e_regole_a_server_spento(server):
    server.risposta = {"strumenti": [{"nome": "agenda_udienze", "parametri": {"dal": "31/02/2026"}}]}
    e = varianti.scegli(DOMANDA_MUTA, variante="D", config=server.config())
    assert e.chiamate == [] and e.scartate and e.dettagli["senza_calcolatore"]
    spento = varianti.Config(modello=mod.ConfigModello(url="http://127.0.0.1:9/v1", timeout=0.5))
    assert varianti.scegli(DOMANDA_CALCOLO, variante="D", config=spento).origine == "regole"


# ------------------------------------------------------------------------------------------------ varianti E, F, G
class _VicinoFinto:
    """Indice dei vicini finto: restituisce il voto preparato dal test (niente ollama)."""

    def __init__(self, classifica, sequenza=None, somiglianza=0.9):
        self.risultato = {"classifica": classifica, "sequenza": tuple(sequenza or [classifica[0][0]] if classifica else ()),
                          "somiglianza_migliore": somiglianza, "vicini": []}

    def voto(self, domanda, fascicolo_aperto, k=10):
        return self.risultato


def _config(server=None, vicini=None, timeout=4.0):
    modello = mod.ConfigModello(url=server.url, nome="finto", timeout=timeout) if server else mod.ConfigModello()
    return varianti.Config(modello=modello, vicini=vicini)


def test_f_sceglie_per_vicini_e_prende_i_parametri_dal_codice():
    vicini = _VicinoFinto([("calcolo:conta_giorni", 0.8), ("scadenziario", 0.2)])
    e = varianti.scegli("quanti giorni passano tra il 15/01/2026 e il 30/06/2026", variante="F", config=_config(vicini=vicini))
    assert e.origine == "vicini"
    assert e.chiamate == [{"nome": "calcolo", "parametri": {"strumento": "conta_giorni", "campi": {
        "giorni_data_inizio": "15/01/2026", "giorni_data_fine": "30/06/2026"}}}]


def test_f_non_sceglie_con_somiglianza_bassa_o_voto_diviso_o_parametri_mancanti():
    for vicini in (_VicinoFinto([("avvisi_utente", 0.9)], somiglianza=0.3), _VicinoFinto([("avvisi_utente", 0.3), ("scadenziario", 0.3)]),
                   _VicinoFinto([("norma_testo_vigente", 0.9)])):  # nessun articolo citato: parametri certi insufficienti
        e = varianti.scegli(DOMANDA_MUTA, variante="F", config=_config(vicini=vicini))
        assert e.chiamate == [] and e.dettagli["senza_calcolatore"]


def test_f_senza_indice_restano_le_regole():
    e = varianti.scegli(DOMANDA_CALCOLO, variante="F", config=_config())
    assert e.origine == "regole" and e.chiamate[0]["parametri"]["strumento"] == "interessi"


def test_e_il_modello_sceglie_solo_fra_i_candidati(server):
    vicini = _VicinoFinto([("calcolo:rivalutazione_istat", 0.6), ("economia_conto", 0.4)])
    server.risposta = {"strumenti": [{"nome": "calcolo", "parametri": {"strumento": "rivalutazione_istat"}}]}
    e = varianti.scegli(DOMANDA_CALCOLO, variante="E", config=_config(server, vicini))
    assert e.dettagli["candidati"][:3] == ["calcolo:interessi", "calcolo:rivalutazione_istat", "economia_conto"]
    assert e.origine == "modello" and e.chiamate[0]["parametri"]["strumento"] == "rivalutazione_istat"
    sch = json.dumps(server.richieste[0]["response_format"]["json_schema"]["schema"])
    assert '"const": "avvisi_utente"' not in sch and '"const": "rivalutazione_istat"' in sch


def test_e_scelta_fuori_dai_candidati_scartata_e_restano_le_regole(server):
    server.risposta = {"strumenti": [{"nome": "avvisi_utente", "parametri": {}}]}  # server che ignora lo schema
    e = varianti.scegli(DOMANDA_CALCOLO, variante="E", config=_config(server, _VicinoFinto([("economia_conto", 1.0)])))
    assert e.origine == "regole" and e.chiamate[0]["parametri"]["strumento"] == "interessi"


def test_g_se_concordano_usa_il_risultato_con_i_parametri_delle_regole(server):
    server.risposta = {"strumenti": [{"nome": "calcolo", "parametri": {"strumento": "interessi"}}]}
    e = varianti.scegli(DOMANDA_CALCOLO, variante="G", config=_config(server, _VicinoFinto([("calcolo:interessi", 1.0)])))
    assert e.origine == "voto" and e.chiamate[0]["parametri"]["campi"]["int_capitale"] == 10000.0 and not e.scelte


def test_g_se_discordano_sul_calcolatore_chiede_all_avvocato(server):
    server.risposta = {"strumenti": [{"nome": "calcolo", "parametri": {"strumento": "rivalutazione_istat"}}]}
    vicini = _VicinoFinto([("calcolo:rivalutazione_istat", 0.9), ("calcolo:interessi", 0.1)])
    e = varianti.scegli(DOMANDA_CALCOLO, variante="G", config=_config(server, vicini))
    assert e.chiamate == [] and e.messaggio == varianti.DOMANDA_DI_SCELTA
    assert {s["etichetta"] for s in e.scelte} == {"calcolo:interessi", "calcolo:rivalutazione_istat"}
    assert 2 <= len(e.scelte) <= 3


def test_g_su_strumenti_non_delicati_decide_la_maggioranza(server):
    domanda = "Trovami un modello di atto di precetto"
    server.risposta = {"strumenti": [{"nome": "procedura_guidata", "parametri": {"procedura": "precetto"}}]}
    vicini = _VicinoFinto([("modelli_atto", 0.9), ("procedura_guidata", 0.1)])
    e = varianti.scegli(domanda, variante="G", config=_config(server, vicini))
    assert varianti.scegli(domanda, variante="R").chiamate[0]["nome"] == "modelli_atto"
    assert e.chiamate[0]["nome"] == "modelli_atto" and not e.scelte


def test_g_server_spento_vota_con_regole_e_vicini():
    spento = varianti.Config(modello=mod.ConfigModello(url="http://127.0.0.1:9/v1", timeout=0.5),
                             vicini=_VicinoFinto([("calcolo:interessi", 1.0)]))
    e = varianti.scegli(DOMANDA_CALCOLO, variante="G", config=spento)
    assert e.chiamate[0]["parametri"]["strumento"] == "interessi" and e.modello_disponibile is False


def test_indice_vicini_riusa_cache_e_contesto_senza_voti_dai_vettori_opposti(tmp_path, monkeypatch):
    from lex.strumenti.vicini import Indice, esempi_da_file

    file = tmp_path / "esempi.jsonl"
    modelli = [{"nome": "modelli_atto", "parametri": {}}]
    scadenze = [{"nome": "scadenziario", "parametri": {}}]
    agenda = [{"nome": "agenda_udienze", "parametri": {}}]
    righe = [
        {"messages": [
            {"role": "user", "content": "[fascicolo aperto] Termine della pratica"},
            {"role": "assistant", "content": json.dumps({"strumenti": scadenze})},
        ]},
        {"domanda": "Prossime udienze dello studio", "strumenti": agenda},
        {"domanda": "Scrivere una locazione", "contesto": {"fascicolo_aperto": True}, "strumenti": modelli},
    ]
    file.write_text("\n\n".join(json.dumps(riga) for riga in righe), encoding="utf-8")
    chiamate = []
    vettori = {
        "Termine della pratica": [0.8, 0.6],
        "Prossime udienze dello studio": [1.0, 0.0],
        "Scrivere una locazione": [-1.0, 0.0],
        "Quali sono le prossime scadenze?": [1.0, 0.0],
    }

    def embedding(testi, url, modello, timeout=60):
        chiamate.append((tuple(testi), modello))
        return [vettori[testo] for testo in testi]

    monkeypatch.setattr("lex.strumenti.vicini._embed", embedding)
    cache = tmp_path / "indice"
    esempi = esempi_da_file(file)
    assert [e["fascicolo_aperto"] for e in esempi] == [True, False, True]
    reale = Indice.da_esempi(file, cartella_cache=cache, modello="vettori-collaudo")
    assert len(chiamate) == 1
    ricaricato = Indice.da_esempi(file, cartella_cache=cache, modello="vettori-collaudo")
    assert len(chiamate) == 1
    domanda = "Quali sono le prossime scadenze?"
    assert reale.voto(domanda, True)["sequenza"] == ("scadenziario",)
    assert ricaricato.voto(domanda, False)["sequenza"] == ("agenda_udienze",)
    assert len(chiamate) == 3
    assert reale.voto(domanda, True)["classifica"][0][0] == "scadenziario"
    assert len(chiamate) == 3
    Indice.da_esempi(file, cartella_cache=cache, modello="vettori-aggiornati")
    assert len(chiamate) == 4 and len(list(cache.glob("*.npy"))) == 2
