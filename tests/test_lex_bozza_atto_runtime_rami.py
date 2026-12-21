"""La bozza dell'atto in chat (lex/bozza_atto_runtime.py): caricamento dei dati, stesura in sfondo, conferme.

Si verifica che:
- un archivio, un'anagrafica o un servizio non disponibili non blocchino la bozza: i dati restano da completare;
- entrino nell'atto solo i fatti verificati o corretti, mai i plausibili, i futuri, i precedenti allegati o le PEC;
- le parti narrative si scrivano in sfondo solo su richiesta dello stesso utente e dello stesso studio;
- il salvataggio parta solo con la conferma valida, per un fascicolo accessibile.
"""
from __future__ import annotations

import json
import time
from types import SimpleNamespace

import pytest

from lex import bozza_atto_runtime as rt
from tests.test_lex_bozza_atto import CASI, _componi, _Utente, app_lex  # noqa: F401 - fixture condivisa


def _fatto(**campi):
    dati = {"verifica": "verificata", "oggetto_id": "D1", "campo": "", "categoria": "", "etichetta": "", "valore": "",
            "valore_letto": "", "prove": []}
    dati.update(campi)
    return SimpleNamespace(**dati)


@pytest.fixture()
def richiesta(app_lex):  # noqa: F811
    from flask import g, session

    with app_lex.test_request_context("/"):
        g.utente_corrente = _Utente(permessi=("fascicoli.leggi", "fascicoli.scrivi", "ai.usa"))
        session["tenant_slug"] = "studio-a"
        yield g


# --- servizi dello studio non disponibili -------------------------------------------------------------------------------

def test_anagrafica_studio_e_timbro_con_e_senza_servizi(monkeypatch, richiesta):
    clienti = [SimpleNamespace(id="C1"), SimpleNamespace(id="C2")]
    monkeypatch.setattr("web.helpers.get_clienti", lambda: SimpleNamespace(tutti=lambda: clienti), raising=False)
    monkeypatch.setattr("web.services.clienti_visibilita.cliente_visibile", lambda cid: cid == "C1")
    assert [c.id for c in rt._clienti_visibili()] == ["C1"]
    monkeypatch.setattr("web.helpers.get_clienti", lambda: (_ for _ in ()).throw(RuntimeError("giù")), raising=False)
    assert rt._clienti_visibili() == []

    monkeypatch.setattr("web.blueprints.template_atti._studio_config_for_prefill", lambda: {"STUDIO_CF": "X"})
    monkeypatch.setattr("web.blueprints.api_v1_react._studio_prefill_config",
                        lambda: {"STUDIO_AVVOCATO": "Avv. Verdi", "ALTRO": "no"})
    assert rt._config_studio() == {"STUDIO_CF": "X", "STUDIO_AVVOCATO": "Avv. Verdi"}
    monkeypatch.setattr("web.blueprints.template_atti._studio_config_for_prefill", lambda: 1 / 0)
    assert rt._config_studio() == {}

    monkeypatch.setattr("web.blueprints.template_atti._get_studio_timbro", lambda: "timbro")
    assert rt._timbro() == "timbro"
    monkeypatch.setattr("web.blueprints.template_atti._get_studio_timbro", lambda: 1 / 0)
    assert rt._timbro() is None


# --- dati dal fascicolo ------------------------------------------------------------------------------------------------

SCHEDA = {"campi": [{"campo": "documenti", "compilatore": ["documents_offered"]},
                    {"campo": "data_contratto", "compilatore": ["contract_date"], "fatti": [{"categoria": "data"}]},
                    {"campo": "data_diffida", "compilatore": ["notice_date"], "fatti": [{"categoria": "data"}]},
                    {"campo": "fatti", "compilatore": ["facts"]}]}


def _compilazione(monkeypatch, campi, fatti=()):
    monkeypatch.setattr("pct.compilatore_atti.prefill_payload", lambda code, fascicolo=None: {})
    monkeypatch.setattr("web.services.schede_compilazione_runtime.compilazione_per_modello",
                        lambda code, payload, fascicolo: {"campi": campi} if campi is not None else None)
    monkeypatch.setattr("pct.schede_compilazione.scheda_per_modello", lambda code: SCHEDA)
    monkeypatch.setattr("web.services.archivio_letture_runtime.fatti_fascicolo", lambda fascicolo: list(fatti))


def test_dati_dal_fascicolo_solo_documenti_di_merito_e_fatti_verificati(monkeypatch):
    letti = [_fatto(categoria="data", valore="2026-02-01"), _fatto(categoria="data", valore="abc123def" * 5),
             _fatto(categoria="data", valore="2026-03-01", verifica="plausibile")]
    _compilazione(monkeypatch, [
        {"campo": "documenti", "stato": "documento_presente", "valore": "Contratto di fornitura.pdf; accettazione.eml"},
        {"campo": "data_contratto", "stato": "da_confermare", "etichetta": "Data del contratto", "valore": "01/02/2026"},
        {"campo": "data_diffida", "stato": "da_confermare", "etichetta": "Data della diffida", "valore": "01/03/2026"},
        {"campo": "fatti", "stato": "da_confermare", "etichetta": "Fatti", "valore": "x"},
        {"campo": "assente", "stato": "da_confermare", "etichetta": "Altro", "valore": "y"},
    ], letti)
    monkeypatch.setattr("pct.schede_compilazione._fatti_del_campo",
                        lambda campo, fatti: fatti if campo["campo"] == "data_contratto" else [fatti[2]])
    valori, da_confermare = rt._dati_dal_fascicolo("CIV_CIT_001", object())
    assert valori["documents_offered"][0] == ["Contratto di fornitura.pdf"]
    assert valori["contract_date"] == ("2026-02-01", "fatti letti dai documenti e verificati")
    assert any(v.startswith("Data della diffida: 01/03/2026 (letto dai documenti, da confermare") for v in da_confermare)


def test_dati_dal_fascicolo_senza_scheda_o_con_errore(monkeypatch):
    _compilazione(monkeypatch, None)
    assert rt._dati_dal_fascicolo("CIV_CIT_001", object()) == ({}, [])
    monkeypatch.setattr("web.services.schede_compilazione_runtime.compilazione_per_modello",
                        lambda *a: (_ for _ in ()).throw(RuntimeError("scheda")))
    assert rt._dati_dal_fascicolo("CIV_CIT_001", object()) == ({}, [])
    _compilazione(monkeypatch, [])
    monkeypatch.setattr("web.services.archivio_letture_runtime.fatti_fascicolo", lambda f: 1 / 0)
    assert rt._dati_dal_fascicolo("CIV_CIT_001", object()) == ({}, [])


def test_data_di_notifica_senza_il_suo_atto_non_entra():
    valori = {"injunction_service_date": ("2026-11-10", "fatti"), "court_name": ("Tribunale", "fascicolo")}
    avvisi = rt.scarta_date_senza_atto("CIV_OPPDI_001", valori)
    assert "injunction_service_date" not in valori and len(avvisi) == 1 and "non è stata inserita" in avvisi[0]


# --- fatti per la stesura ---------------------------------------------------------------------------------------------

def _fascicolo(**campi):
    dati = {"tribunale": "Tribunale di Torino", "sezione": "Sezione I", "rg_completo": "R.G. 1234/2026",
            "giudice": "Dott. Bianchi", "oggetto": "Pagamento di forniture", "valore_causa": "15000",
            "data_prossima_udienza": "2027-03-15", "documenti": [SimpleNamespace(id="D1", nome="Contratto.pdf"),
                                                                SimpleNamespace(id="D2", nome="accettazione.eml")]}
    dati.update(campi)
    return SimpleNamespace(**dati)


def test_fatti_per_stesura_dal_fascicolo_e_dall_archivio(monkeypatch):
    letti = [
        _fatto(etichetta="Contratto di fornitura del 01/02/2026", valore="2026-02-01", categoria="data"),
        _fatto(etichetta="Diffida inviata", valore="2026-03-01", categoria="data"),
        _fatto(etichetta="Udienza", valore="2099-01-01", categoria="data"),
        _fatto(etichetta="Termine del deposito", valore="2026-04-01"),
        _fatto(etichetta="Ipotesi", valore="2026-04-02", verifica="plausibile"),
        _fatto(etichetta="Sentenza", campo="esito_sentenza", valore="accolta"),
        _fatto(etichetta="Racconto", campo="merito_fatto", valore="x"),
        _fatto(etichetta="Parte", categoria="parte", valore="Rossi"),
        _fatto(etichetta="Natura", campo="natura_documentale", valore="atto", oggetto_id="D9"),
        _fatto(etichetta="Codice", valore="impronta_interna"),
        _fatto(etichetta="Data del precedente", valore="2020-01-01", oggetto_id="P1"),
        _fatto(campo="natura_documentale", valore="precedente_giurisprudenziale", oggetto_id="P1"),
    ]
    monkeypatch.setattr("web.services.archivio_letture_runtime.fatti_fascicolo", lambda f: letti)
    fatti = rt.fatti_per_stesura(_fascicolo(), None, {"client_or_sender": "Alfa S.r.l.", "counterparty_or_recipient": "Beta"})
    assert fatti[:8] == ["Parte assistita: Alfa S.r.l.", "Controparte: Beta", "Ufficio giudiziario: Tribunale di Torino, Sezione I",
                         "Ruolo generale: R.G. n. 1234/2026", "Giudice: Dott. Bianchi", "Oggetto della causa: Pagamento di forniture",
                         "Valore della causa: € 15.000,00", "Prossima udienza: 15/03/2027"]
    assert "Contratto di fornitura del 01/02/2026" in fatti and "Diffida inviata: 01/03/2026" in fatti
    assert "Documento nel fascicolo: Contratto.pdf" in fatti
    testo = " ".join(fatti)
    for escluso in ("Udienza", "Termine del deposito", "Ipotesi", "Sentenza", "Racconto", "Rossi", "precedente", "eml"):
        assert escluso not in testo

    monkeypatch.setattr("web.services.archivio_letture_runtime.fatti_fascicolo", lambda f: 1 / 0)
    vuoto = rt.fatti_per_stesura(_fascicolo(valore_causa="non numero", tribunale="", sezione="", rg_completo="",
                                            giudice="", oggetto="", data_prossima_udienza="", documenti=[]), None, {})
    assert vuoto == ["Parte assistita:", "Controparte:"] or all(f.startswith(("Parte", "Controparte")) for f in vuoto)


def test_molti_documenti_si_fermano_a_sessanta_fatti(monkeypatch):
    monkeypatch.setattr("web.services.archivio_letture_runtime.fatti_fascicolo", lambda f: [])
    documenti = [SimpleNamespace(id=f"D{n}", nome=f"Contratto {n}.pdf") for n in range(100)]
    assert len(rt.fatti_per_stesura(_fascicolo(documenti=documenti), None, {})) == 60


def test_fatti_di_merito_dai_documenti_senza_pec_e_senza_doppioni(monkeypatch):
    letti = [
        _fatto(campo="merito_diffida", valore_letto="La diffida è stata inviata.", oggetto_id="D1",
               prove=[{"codice": "data_fatto", "dettaglio": "2026-03-01"}]),
        _fatto(campo="merito_diffida", valore_letto="La diffida è stata inviata.", oggetto_id="D1", verifica="plausibile",
               prove=[{"codice": "data_fatto", "dettaglio": "2026-03-01"}, {"codice": "pagina", "dettaglio": "2"}]),
        _fatto(campo="merito_pec", valore_letto="Consegna.", oggetto_id="D2"),
        _fatto(campo="merito_tronco", valore_letto="frase tronca", oggetto_id="D1"),
    ]
    monkeypatch.setattr("web.services.archivio_letture_runtime.fatti_fascicolo", lambda f: letti)
    merito = rt.fatti_di_merito(_fascicolo())
    assert merito == [{"data": "2026-03-01", "frase": "La diffida è stata inviata.", "documento": "Contratto.pdf",
                       "pagina": "", "campo": "merito_diffida", "da_controllare": False}]
    monkeypatch.setattr("web.services.archivio_letture_runtime.fatti_fascicolo", lambda f: 1 / 0)
    assert rt.fatti_di_merito(_fascicolo()) == []


# --- norme, principi e modello locale --------------------------------------------------------------------------------

def test_norme_per_stesura_dalla_biblioteca(monkeypatch, tmp_path):
    monkeypatch.setattr("pct.schede_compilazione.scheda_per_modello", lambda code: {"id": "S1"} if code == "CIV_CIT_001" else None)
    monkeypatch.setattr("web.blueprints.api_v1_ricerca_legale._normativa_db", lambda: str(tmp_path / "n.sqlite"))
    monkeypatch.setattr("web.blueprints.api_v1_schede_fonti._studio_db", lambda: str(tmp_path / "s.sqlite"))
    monkeypatch.setattr("web.services.schede_fonti_runtime.RepositoryFontiStudio", lambda *a: None)
    fonti = SimpleNamespace(fonti_ref=[{"n": 1, "articolo": "1453", "sigla": "c.c."}, {"n": 2, "articolo": "9", "atto": "l. 1/2000"}],
                            fonti={1: "Testo dell'articolo 1453."})
    monkeypatch.setattr("lex.procedura_atti.fonti_scheda.fonti_per_scheda", lambda *a, **k: fonti)
    assert rt.norme_per_stesura("CIV_CIT_001") == [{"citazione": "art. 1453 c.c.", "testo": "Testo dell'articolo 1453."}]
    assert rt.norme_per_stesura("ALTRO") == []


def test_principi_dall_harness_con_scelta_decisa_dal_fascicolo(monkeypatch):
    import lex.harness as harness

    registro = {"6_rimedio": {"conclusione": [{"testo": "Principio", "fonti": [{"norma": "art. 1 l. 107/2015"}]}],
                              "rimedio": "ricorso"}, "11_inquadramento": [{"testo": "senza fonti"}],
                "13_dati_mancanti": ["data della domanda"]}
    chiamate = []

    def rispondi(testo):
        chiamate.append(testo)
        if len(chiamate) == 1:
            return SimpleNamespace(registro={"scelte": ["Ricorso per la carta del docente (strumento: carta docente)",
                                                        "Ricorso per differenze retributive (strumento: retribuzione)"]})
        return SimpleNamespace(registro=registro)

    monkeypatch.setattr(harness, "rispondi", rispondi)
    fatti = ["Oggetto della causa: carta del docente", "Documento nel fascicolo: Diffida carta docente.pdf"]
    punti, rimedio, mancanti = rt.principi_dall_harness("Prepara il ricorso", fatti)
    assert [p["testo"] for p in punti] == ["Principio"] and rimedio == "ricorso" and mancanti == ["data della domanda"]
    assert "Oggetto: carta del docente" in chiamate[0] and chiamate[1].endswith("(strumento: carta docente)")

    monkeypatch.setattr(harness, "rispondi", lambda testo: (_ for _ in ()).throw(RuntimeError("harness")))
    assert rt.principi_dall_harness("Prepara", []) == ([], "", [])
    monkeypatch.setattr(harness, "rispondi", lambda testo: None)
    assert rt.principi_dall_harness("Prepara", []) == ([], "", [])

    def scelta_poi_guasto(testo):
        if "strumento" in testo:
            raise RuntimeError("seconda analisi")
        return SimpleNamespace(registro={"scelte": ["Ricorso (strumento: carta docente)"]})

    monkeypatch.setattr(harness, "rispondi", scelta_poi_guasto)
    assert rt.principi_dall_harness("Prepara", fatti) == ([], "", [])


def test_chiamata_breve_al_modello_locale():
    domande = []
    gateway = SimpleNamespace(ask=lambda **k: domande.append(k) or SimpleNamespace(content="testo", provider="ollama", model="gemma"))
    assert rt._chiamata_breve(gateway, "u1", "ollama")("sistema", "messaggio") == ("testo", "ollama:gemma")
    assert domande[0]["allow_external"] is False and domande[0]["system_prompt"] == "sistema"


def test_stesura_narrativa_spenta_senza_modello_o_completa(monkeypatch, richiesta):
    import dataclasses

    monkeypatch.setenv("LEX_BOZZA_NARRATIVA", "off")
    assert rt._narrativa(None, None, "d") is None
    monkeypatch.setenv("LEX_BOZZA_NARRATIVA", "1")

    @dataclasses.dataclass
    class Config:
        timeout_seconds: int = 30

    motore = SimpleNamespace(config=Config())

    class Gateway:
        providers = {"ollama": motore}

        def ask(self, **k):
            return SimpleNamespace(content="", provider="ollama", model="gemma")

    from web.services import redazione_lex_runtime

    monkeypatch.setattr("lex.gateway.service.LexGateway", Gateway)
    monkeypatch.setattr(redazione_lex_runtime, "provider_locale", lambda gateway: "")
    scrivi = rt._narrativa(_fascicolo(), None, "Prepara la citazione")
    assert scrivi("CIV_CIT_001", {})["avvertenze"][0].startswith("Nessun modello di linguaggio locale")

    monkeypatch.setattr(redazione_lex_runtime, "provider_locale", lambda gateway: "ollama")
    monkeypatch.setattr(rt, "fatti_per_stesura", lambda f, c, p: ["Oggetto della causa: forniture"])
    monkeypatch.setattr(rt, "fatti_di_merito", lambda f: [{"frase": "Fornitura eseguita."}])
    monkeypatch.setattr(rt, "norme_per_stesura", lambda code: [{"citazione": "art. 1453 c.c.", "testo": "Testo."}])
    monkeypatch.setattr(rt, "principi_dall_harness", lambda d, f: ([{"testo": "P", "fonti": [{"ancora": "a"}]}], "", []))
    monkeypatch.setattr("pct.compilatore_atti.campi_modello", lambda code: [{"name": "facts"}])
    monkeypatch.setattr("pct.compilatore_atti.get_modello", lambda code: {"name": "Atto di citazione"})
    monkeypatch.setattr("lex.bozza_narrativa.scrivi_blocchi_brevi", lambda **k: SimpleNamespace(
        campi={"facts": "Fatto."}, avvertenze=["rileggere"], modello="ollama:gemma", secondi=3, dettaglio=[], documenti=[]))
    esito = scrivi("CIV_CIT_001", {"requests_or_conclusions": ""})
    assert motore.config.timeout_seconds == 420
    assert esito["campi"] == {"facts": "Fatto."} and esito["avvertenze"][0].startswith("Parti narrative scritte da Lex")
    assert "Fornitura eseguita." in esito["fonti"] and "a" in esito["fonti"]


def test_verifica_della_norma_citata(monkeypatch, tmp_path):
    monkeypatch.setattr("web.services.ricerca_legale_norma_citata.estremi", lambda testo: {"art": "1"} if testo else None)
    monkeypatch.setattr("lex.retrieval.normativa_catalog.runtime_general_path", lambda: tmp_path / "a.sqlite")
    monkeypatch.setattr("lex.retrieval.normativa_catalog.consultation_path", lambda: tmp_path / "b.sqlite")
    schede = {}
    monkeypatch.setattr("web.services.ricerca_legale_norma_citata.norma_citata", lambda archivio, e: schede.get(archivio.name))
    assert rt.verifica_norma("") == {"stato": "non verificata"}
    assert rt.verifica_norma("art. 1 c.c.") == {"stato": "non trovata"}
    schede["b.sqlite"] = {"normaCitata": True, "officialContext": "Articolo ABROGATO dal 2020", "sourceHref": "u", "title": "t"}
    assert rt.verifica_norma("art. 1 c.c.") == {"stato": "abrogata", "url": "u", "titolo": "t"}
    schede["a.sqlite"] = {"normaCitata": True, "approvalTone": "success", "sourceHref": "v", "title": "w"}
    assert rt.verifica_norma("art. 1 c.c.")["stato"] == "vigente"


# --- preparazione della bozza ------------------------------------------------------------------------------------------

def test_prepara_bozza_dal_fascicolo_o_dal_cliente_nominato(monkeypatch, richiesta):
    composte = []
    monkeypatch.setattr(rt, "componi_bozza", lambda domanda, code, **k: composte.append((code, k)) or SimpleNamespace(avvertenze=["a"]))
    monkeypatch.setattr(rt, "_config_studio", lambda: {})
    monkeypatch.setattr(rt, "_timbro", lambda: None)
    monkeypatch.setattr(rt, "_clienti_visibili", lambda: ["noti"])
    assert rt.prepara_bozza("Che tempo fa?") is None

    fascicolo = SimpleNamespace(id="F1")
    monkeypatch.setattr("web.blueprints.api_v1_react._redazione_carica_fascicolo_cliente",
                        lambda fid, cid: (fascicolo, "cliente", None) if fid == "F1" else (None, None, "errore"))
    monkeypatch.setattr("web.blueprints.template_atti._build_parti_template_context", lambda fid: 1 / 0)
    monkeypatch.setattr(rt, "_dati_dal_fascicolo", lambda code, f: ({"x": (1, "y")}, ["da confermare"]))
    bozza = rt.prepara_bozza("Prepara la procura", fascicolo_id="F1", model_code="CIV_PROC_001")
    assert bozza.avvertenze == ["a", "da confermare"] and composte[-1][1]["parti"] is None
    assert rt.prepara_bozza("Prepara la procura", fascicolo_id="F9", model_code="CIV_PROC_001") is None

    import pct.template_atti_lex_service as servizio

    monkeypatch.setattr(servizio, "riferimenti_anagrafici_atto", lambda d: (["Rossi"], []))
    contesto = SimpleNamespace(forbidden=False, client_options=[], cliente=SimpleNamespace(id="C1"), fascicolo=fascicolo,
                               case_options=[])
    monkeypatch.setattr(servizio, "resolve_act_context", lambda *a: contesto)
    rt.prepara_bozza("Prepara la procura per Rossi", model_code="CIV_PROC_001")
    assert composte[-1][1]["fascicolo"] is fascicolo
    contesto.forbidden = True
    assert rt.prepara_bozza("Prepara la procura per Rossi", model_code="CIV_PROC_001") is None


# --- parti narrative in sfondo -----------------------------------------------------------------------------------------

class _Sincrono:
    def submit(self, lavoro):
        lavoro()


def test_esecutore_unico_della_stesura(monkeypatch):
    monkeypatch.setattr(rt, "_ESECUTORE_NARRATIVA", None)
    primo = rt._esecutore()
    assert primo is rt._esecutore()
    primo.shutdown(wait=False)


def test_parti_narrative_scritte_in_sfondo_e_poi_mostrate(monkeypatch, richiesta):
    domanda, dati = CASI["CIV_RDI_001"]
    bozza = _componi("CIV_RDI_001", domanda, dati)
    monkeypatch.setattr(rt, "_esecutore", lambda: _Sincrono())
    monkeypatch.setattr(rt, "_LAVORI", {})
    monkeypatch.setattr(rt, "prepara_bozza", lambda *a, **k: bozza)
    nonce = "d" * 24
    rt.crea_conferma(rt.AMBITO_NARRATIVA, nonce, {"utente": "u1", "studio": "studio-a", "creato": time.time(),
                                                  "fascicolo": "F1", "modello": "CIV_RDI_001", "domanda": domanda})
    assert "ancora scrivendo" in rt.narrativa_http_payload(f"Mostra la bozza con le parti narrative {nonce}")["answer"]
    avvio = rt.narrativa_http_payload(f"Scrivi le parti narrative della bozza {nonce}")
    assert "Ci vogliono alcuni minuti" in avvio["answer"]
    mostrata = rt.narrativa_http_payload(f"Mostra la bozza con le parti narrative {nonce}")
    assert mostrata["lex_bozza_atto"]["model_code"] == "CIV_RDI_001"
    etichette = [a["label"] for a in mostrata["lex_unified_chat"]["renderer_blocks"][-1]["items"]]
    assert etichette[0] == "Salva la bozza nel fascicolo"

    guasto = "e" * 24
    rt.crea_conferma(rt.AMBITO_NARRATIVA, guasto, {"utente": "u1", "studio": "studio-a", "creato": time.time(),
                                                   "fascicolo": "F1", "modello": "CIV_RDI_001", "domanda": domanda})
    monkeypatch.setattr(rt, "prepara_bozza", lambda *a, **k: 1 / 0)
    rt.narrativa_http_payload(f"Scrivi le parti narrative della bozza {guasto}")
    esito = rt.narrativa_http_payload(f"Mostra la bozza con le parti narrative {guasto}")
    assert esito["answer"] == "Le parti narrative non sono state scritte (ZeroDivisionError): la bozza resta quella compilata."


def test_parti_narrative_senza_permesso_o_di_un_altro_utente(monkeypatch, richiesta):
    nonce = "f" * 24
    rt.crea_conferma(rt.AMBITO_NARRATIVA, nonce, {"utente": "altro", "studio": "studio-a", "creato": time.time()})
    assert "non è più valida" in rt.narrativa_http_payload(f"Scrivi le parti narrative della bozza {nonce}")["answer"]
    richiesta.utente_corrente = _Utente(permessi=("fascicoli.leggi",))
    assert "non consente" in rt.narrativa_http_payload(f"Scrivi le parti narrative della bozza {nonce}")["answer"]


def test_ricostruzione_della_bozza_dal_dizionario():
    domanda, dati = CASI["CIV_RDI_001"]
    bozza = _componi("CIV_RDI_001", domanda, dati)
    copia = rt._da_dizionario(json.loads(json.dumps(bozza.to_dict())))
    assert copia.testo == bozza.testo and [m.etichetta for m in copia.mancanti] == [m.etichetta for m in bozza.mancanti]


# --- risposta in chat e conferma del salvataggio ----------------------------------------------------------------------

def test_bozza_in_chat_con_atto_nominato_e_parti_da_far_scrivere(monkeypatch, richiesta):
    domanda, dati = CASI["CIV_RDI_001"]
    bozza = _componi("CIV_RDI_001", domanda, dati)
    bozza.narrativi_vuoti = ["facts"]
    monkeypatch.setattr(rt, "prepara_bozza", lambda d, fascicolo_id="": bozza)
    monkeypatch.setattr(rt, "modello_per_frase", lambda d: "CIV_RDI_001")
    monkeypatch.setattr(rt, "_scheda_con_parti_di_lex", lambda code: True)
    risposta = {"answer": "Analisi.", "choices": ["a"], "lex_unified_chat": {"renderer_blocks": [
        {"title": "Scegli lo strumento"}, {"title": "Dati mancanti"},
        {"title": "Compilatore", "items": [{"id": "save_template_in_case"}]}]}}
    payload = rt.aggiungi_bozza(risposta, domanda, fascicolo_id="F1")
    blocchi = payload["lex_unified_chat"]["renderer_blocks"]
    assert [b.get("title") for b in blocchi[:1]] == ["Compilatore"] and "choices" not in payload
    etichette = [a["label"] for a in blocchi[-1]["items"]]
    assert "Salva la bozza nel fascicolo" not in etichette                         # resta il salvataggio del compilatore
    assert "Fai scrivere a Lex le parti narrative" in etichette


def test_bozza_in_chat_non_disponibile_lascia_la_risposta(monkeypatch, richiesta):
    assert rt.aggiungi_bozza(None, "d") is None
    monkeypatch.setattr(rt, "prepara_bozza", lambda d, fascicolo_id="": 1 / 0)
    assert rt.aggiungi_bozza({"answer": "x"}, "Preparami la procura alle liti") == {"answer": "x"}
    monkeypatch.setattr(rt, "prepara_bozza", lambda d, fascicolo_id="": None)
    assert rt.aggiungi_bozza({"answer": "x"}, "Preparami la procura alle liti") == {"answer": "x"}


def test_scheda_che_fa_scrivere_lex(monkeypatch):
    monkeypatch.setattr("pct.schede_compilazione.scheda_per_modello", lambda code: {"scrive_lex": code == "A"})
    assert rt._scheda_con_parti_di_lex("A") is True and rt._scheda_con_parti_di_lex("B") is False


def test_conferma_del_salvataggio_senza_permesso_assente_o_su_fascicolo_non_accessibile(monkeypatch, richiesta):
    assert rt.conferma_salvataggio_http_payload("Salva tutto") is None
    assert "non è più valida" in rt.conferma_salvataggio_http_payload("Conferma salvataggio bozza " + "1" * 24)["answer"]
    nonce = "2" * 24
    rt.crea_conferma(rt.AMBITO, nonce, {"utente": "u1", "studio": "studio-a", "creato": time.time(), "fascicolo": "F1",
                                        "modello": "CIV_RDI_001", "titolo": "Ricorso", "testo": "Testo"})
    monkeypatch.setattr("lex.fascicolo_accesso.fascicolo_accessibile", lambda fid: False)
    assert "non è accessibile" in rt.conferma_salvataggio_http_payload(f"Conferma salvataggio bozza {nonce}")["answer"]
    richiesta.utente_corrente = _Utente(permessi=("fascicoli.leggi",))
    assert "non consente" in rt.conferma_salvataggio_http_payload(f"Conferma salvataggio bozza {nonce}")["answer"]
