"""Collaudo a click della Ricerca legale (29/11/2026): istituti per nome, nomi delle leggi speciali, numeri degli
articoli, brani delle sentenze, testi leggibili, modelli senza doppioni.

Le fixture vengono dal catalogo della biblioteca (testi vigenti Normattiva) letto il 29/11/2026:
``tests/fixtures/ricerca_unica/istituti_articoli.json`` (numero e rubrica di ogni articolo del lessico).
"""
import json
import shutil
import time
from pathlib import Path

import pytest

from lex.ricerca_unica import altre_fonti
from lex.ricerca_unica.domanda import Domanda, leggi_domanda
from lex.ricerca_unica.istituti import ISTITUTI, articoli_citati, istituti_nominati
from lex.ricerca_unica.nomi_atti import PER_CHIAVE
from lex.ricerca_unica.norme import varianti_numero
from lex.ricerca_unica.risultato import Risultato, leggibile
from lex.ricerca_unica.sentenze import _brano_testo, _passo_con_le_parole, _vicine

FIXTURE = Path(__file__).parent / "fixtures" / "ricerca_unica" / "istituti_articoli.json"


def test_cedolare_secca_dal_pacchetto_normattiva(tmp_path, monkeypatch):
    from lex.normativa.consultazione import importa_fonti
    from lex.retrieval import normativa_catalog
    from lex.ricerca_unica import norme

    pacchetto = Path(__file__).resolve().parents[1] / "lex/normativa/integrazioni/biblioteca_20261130"
    fonte = tmp_path / "fonti"
    (fonte / "atti").mkdir(parents=True)
    (fonte / "prove").mkdir()
    atto = pacchetto / "atti" / "dlgs_23_2011.jsonl"
    shutil.copy(atto, fonte / "atti")
    prova = json.loads(atto.read_text(encoding="utf-8").splitlines()[0])["provenienza_integrazione"]["sha256_akn"]
    shutil.copy(pacchetto / "prove" / f"{prova}.xml", fonte / "prove")

    db = tmp_path / "codici_leggi.sqlite"
    assert importa_fonti(fonte, db, "2026-11-30")["new_articles"] == 14
    monkeypatch.setattr(normativa_catalog, "consultation_path", lambda: db)
    monkeypatch.setattr(norme, "_catalogo_vigenti", lambda config: [])
    monkeypatch.setattr(norme, "_articoli_per_parole", lambda parole, scadenza: [])
    risultati, avviso = norme.cerca_norme(leggi_domanda("cedolare secca"), config={}, scadenza=time.monotonic() + 5)
    assert not avviso
    primo = risultati[0]
    assert primo.titolo == "Art. 3 — Cedolare secca sugli affitti"
    assert primo.link_ufficiale.endswith("2011-03-14;23~art3")
    articolo = norme.testo_vigente(primo.dettagli["article_id"])
    assert "tassazione del reddito fondiario" in articolo["text"]


def test_ogni_articolo_del_lessico_esiste_nel_testo_vigente():
    riscontri = {(v["atto"], v["articolo"]): v for v in json.loads(FIXTURE.read_text(encoding="utf-8"))["articoli"]}
    for chiave, numero in articoli_citati():
        assert chiave in PER_CHIAVE, chiave
        voce = riscontri.get((chiave, numero))
        assert voce is not None, (chiave, numero)
        assert voce["rubrica"], f"art. {numero} ({chiave}) non trovato nel testo vigente"


@pytest.mark.parametrize("rubrica_attesa", [
    (("cpc", "633"), "ammissibilita"), (("cpc", "645"), "Opposizione"), (("cpc", "543"), "pignoramento"),
    (("cc", "2051"), "custodia"), (("cpp", "444"), "pena su richiesta"), (("cds", "186"), "alcool"),
    (("procedimento", "21-novies"), "Annullamento d'ufficio"), (("contribuente", "11"), "Interpello"),
    (("tue", "31"), "assenza di permesso"), (("tui", "29"), "Ricongiungimento"), (("cdf", "24"), "Conflitto"),
])
def test_rubriche_coerenti_con_l_istituto(rubrica_attesa):
    (chiave, numero), parola = rubrica_attesa
    riscontri = {(v["atto"], v["articolo"]): v for v in json.loads(FIXTURE.read_text(encoding="utf-8"))["articoli"]}
    assert parola.lower() in riscontri[(chiave, numero)]["rubrica"].lower()


@pytest.mark.parametrize("domanda, primo", [
    ("decreto ingiuntivo", ("cpc", "633")),
    ("opposizione a decreto ingiuntivo", ("cpc", "645")),
    ("pignoramento presso terzi", ("cpc", "543")),
    ("sfratti per morosità", ("cpc", "658")),
    ("guida in stato di ebbrezza", ("cds", "186")),
    ("Consiglio di Stato accesso agli atti", ("procedimento", "22")),
    ("risoluzione per inadempimento", ("cc", "1453")),
    ("Cassazione patteggiamento", ("cpp", "444")),
    ("applicazione della pena su richiesta delle parti", ("cpp", "444")),
    ("rinuncia all'eredità", ("cc", "519")),
    ("assegno divorzile", ("divorzio", "5")),
    ("tribunale del riesame", ("cpp", "309")),
    ("interpello", ("contribuente", "11")),
    ("Cassazione prescrizione", ("cc", "2934")),
    ("conflitto di interessi avvocato", ("cdf", "24")),
])
def test_istituto_nominato_porta_all_articolo_che_lo_disciplina(domanda, primo):
    trovati = istituti_nominati(leggi_domanda(domanda).normalizzata)
    assert trovati and trovati[0].articoli[0] == primo, [i.nomi[0] for i in trovati]


@pytest.mark.parametrize("domanda", ["decreto", "codice", "interessi", "Cassazione", "sentenza 2024"])
def test_parole_generiche_non_sono_istituti(domanda):
    assert istituti_nominati(leggi_domanda(domanda).normalizzata) == []


def test_interpello_non_e_interdizione_e_le_flessioni_valgono():
    nomi = [i.nomi[0] for i in istituti_nominati("interpello")]
    assert all("interdizione" not in n for n in nomi)
    assert istituti_nominati("abusi edilizi") == istituti_nominati("abuso edilizio")


def test_ogni_istituto_ha_nomi_e_articoli():
    for istituto in ISTITUTI:
        assert istituto.nomi and all(istituto.nomi) and istituto.articoli


@pytest.mark.parametrize("domanda, chiave", [
    ("sicurezza su lavoro", "tusl"), ("sicurezza nei luoghi di lavoro", "tusl"), ("legge sul divorzio", "divorzio"),
    ("statuto del contribuente", "contribuente"), ("disposizioni di attuazione del codice civile", "disp_att_cc"),
    ("legge professionale forense", "forense"), ("codice dell'ordinamento militare", "militare"),
    ("parametri forensi", "parametri_forensi"), ("l. 247/2012", "forense"), ("d.lgs. 66/2010", "militare"),
])
def test_nomi_delle_leggi_speciali(domanda, chiave):
    assert leggi_domanda(domanda).atto is PER_CHIAVE[chiave]


def test_urn_del_decreto_ministeriale_dei_parametri():
    assert PER_CHIAVE["parametri_forensi"].urn == "urn:nir:ministero.giustizia:decreto:2014-03-10;55"


def test_parola_che_e_anche_nome_della_fonte_resta_da_cercare():
    assert leggi_domanda("interpello").parole == ["interpello"]
    d = leggi_domanda("circolare INPS congedo parentale")
    assert d.parole == ["congedo", "parentale"] and d.ente == "INPS"
    assert leggi_domanda("sentenze").parole == []


def test_varianti_del_numero_dell_articolo():
    assert "21-novies" in varianti_numero("21-nonies") and "21 nonies" in varianti_numero("21-nonies")
    assert "10bis" in varianti_numero("10-bis") and varianti_numero("186") == ["186"]
    assert "648 ter.1" in varianti_numero("648-ter.1")


def test_testo_leggibile_accenti_e_parole_attaccate():
    assert leggibile("Condizioni di ammissibilita'") == "Condizioni di ammissibilità"
    assert leggibile("nonche' in materia") == "nonché in materia"
    assert leggibile("dalConsigliere Alessandro Farolfi.Numero") == "dal Consigliere Alessandro Farolfi. Numero"
    assert leggibile("un po' di") == "un po' di" and leggibile("dell'atto") == "dell'atto"
    r = Risultato(tipo="gazzetta", chiave="x", titolo="Legge 184/1983 — ((Diritto del minore ad una famiglia))",
                  estremi="", data="", anno="", corte="", brano="modalita' di stipula")
    dati = r.come_dizionario()
    assert dati["titolo"] == "Legge 184/1983 — Diritto del minore ad una famiglia"
    assert dati["brano"] == "modalità di stipula"
    # Il testo degli articoli resta quello della lettura preparata (uguale a Lex).
    norma = Risultato(tipo="norme", chiave="y", titolo="Art. 186", estremi="", data="", anno="", corte="", brano="E' vietato")
    assert norma.come_dizionario()["brano"] == "E' vietato"


def test_brano_della_sentenza_dal_passo_con_le_parole_non_dall_intestazione():
    intestazione = "ha pronunciato la seguente ORDINANZA sul ricorso proposto da Mario Rossi, difeso dall'avvocato "
    testo = intestazione + "Anatocismo Srl " + "x " * 300 + "RAGIONI DELLA DECISIONE. " + "y " * 200 + \
        "La Corte osserva che il divieto di anatocismo opera anche per gli interessi passivi. " + "z " * 50
    brano = _brano_testo(testo, ["anatocismo"])
    assert "divieto di anatocismo" in brano and "Mario Rossi" not in brano
    assert _passo_con_le_parole(testo.lower(), ["anatocismo"], testo.find("RAGIONI")) > testo.find("RAGIONI")
    senza = intestazione + "w " * 50 + "RAGIONI DELLA DECISIONE. Il ricorso è infondato."
    assert _brano_testo(senza, ["usucapione"]).startswith("…RAGIONI DELLA DECISIONE")


def test_parole_vicine_nell_indice():
    assert _vicine(["trattamento", "dati", "personali"]) == 'NEAR("trattamento" "dati" "personali", 4)'


def test_modelli_uguali_con_due_codici_compaiono_una_volta(monkeypatch):
    modello = {"codice": "STR_1", "titolo": "Opposizione a decreto ingiuntivo", "materia": "Diritto civile",
               "tipo": "Modello documentale"}
    doppio = dict(modello, codice="CAT_9")
    parole = ["opposizione", "decreto", "ingiuntivo"]
    monkeypatch.setattr(altre_fonti, "_MODELLI", [(modello, parole), (doppio, parole)])
    uscita = altre_fonti.cerca_modelli(Domanda(testo="", normalizzata="", parole=["opposizione", "decreto"]))
    assert [r.titolo for r in uscita] == ["Opposizione a decreto ingiuntivo"]


def test_rubrica_con_le_parti_modificate_da_normattiva():
    from lex.ricerca_unica.norme import _rubrica

    inizio = ("Art. 624-bis. (Furto in abitazione ((,)) furto con strappo ((e furto con destrezza in casi "
              "particolari)) ). Chiunque si impossessa della cosa mobile altrui")
    assert _rubrica("", inizio) == "Furto in abitazione, furto con strappo e furto con destrezza in casi particolari"
    assert _rubrica("", "Art. 213. (Stabilimenti destinati alla esecuzione) Le misure") == "Stabilimenti destinati alla esecuzione"
    assert _rubrica("", "Art. 1. Il testo definitivo del codice penale è approvato") == ""


def test_elenco_di_codici_e_leggi_con_rubrica_e_nome_d_uso(monkeypatch):
    from lex.ricerca_unica import norme

    voce = {"id": 3000000001289, "numero": "1398", "data_atto": "1930-10-19", "tipo": "Regio decreto"}
    monkeypatch.setattr(norme, "indice_catalogo", lambda config: {"voci": [voce]})
    voci = [{"id": 1, "number": "213", "title": None, "act_title": "Approvazione del testo definitivo del Codice Penale.",
             "text": "Art. 213. (Stabilimenti destinati alla esecuzione delle misure di sicurezza detentive) Le misure"},
            {"id": 2, "number": "214", "title": "Esecuzione", "act_title": "x", "text": ""}]
    norme.completa_elenco_articoli(voci, 3000000001289, {})
    assert voci[0]["title"] == "Stabilimenti destinati alla esecuzione delle misure di sicurezza detentive"
    assert voci[1]["title"] == "Esecuzione" and {v["act_title"] for v in voci} == {"Codice penale"}


def test_decisione_amministrativa_fuori_tema_va_dietro():
    from lex.ricerca_unica.sentenze import risultato_ga

    voce = {"numero": "202601456", "anno": "2026", "nome_sede": "TAR TOSCANA - FIRENZE", "oggetto": "Permesso di soggiorno"}
    assert risultato_ga(voce, ["cedolare", "secca"]).punteggio < 1
    assert risultato_ga(dict(voce, oggetto="Cedolare secca e IMU"), ["cedolare", "secca"]).punteggio == 3.0
    assert risultato_ga(voce).punteggio == 3.0


def test_sentenza_della_corte_di_giustizia_con_il_numero_di_causa():
    from lex.ricerca_unica.sentenze import _estremi

    voce = {"organo_giudicante": "Corte di giustizia dell'Unione europea", "numero_sentenza": "C-143/23",
            "anno_sentenza": 2025, "tipo_provvedimento": "sentenza"}
    assert _estremi(voce, "merito") == "Corte di giustizia dell'Unione europea, sentenza 2025, causa C-143/23"
    assert _estremi({"organo_giudicante": "Corte di Cassazione", "numero_sentenza": "00080", "anno_sentenza": 2024,
                     "sezione": "3", "tipo_provvedimento": "ordinanza"}, "cassazione") == "Cass., sez. 3, ordinanza n. 80/2024"



def test_prassi_per_estremi_solo_se_cita_la_legge(monkeypatch):
    from lex.retrieval import archivi_pubblici

    righe = [{"id": "a", "ente": "Agenzia delle Entrate", "tipo": "Risoluzione", "numero": "149", "data": "2009-06-09",
              "oggetto": "Codici tributo per l'addizionale IRES di cui all'articolo 81 del decreto-legge 25 giugno 2008"},
             {"id": "b", "ente": "INPS", "tipo": "Circolare", "numero": "12", "data": "2010-01-20",
              "oggetto": "Sicurezza nei luoghi di lavoro: d.lgs. 81/2008 e obblighi del datore"},
             {"id": "c", "ente": "INPS", "tipo": "Messaggio", "numero": "3", "data": "2011-01-20",
              "oggetto": "Decreto legislativo n. 81 del 9 aprile 2008"}]
    monkeypatch.setattr(archivi_pubblici, "cerca_prassi", lambda testo, ente="", limite=24: righe)
    uscita = altre_fonti.cerca_prassi(leggi_domanda("sicurezza sul lavoro"))
    assert [r.dettagli["id_archivio"] for r in uscita] == ["b", "c"]
    assert len(altre_fonti.cerca_prassi(leggi_domanda("cedolare secca"))) == 3  # con le parole non si filtra
