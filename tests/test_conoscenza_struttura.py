"""Istituti dalla struttura dei testi vigenti, frasi esatte delle norme, norme generali della materia, disciplina futura
del testo unico tributario, giustizia amministrativa e prassi (lex/conoscenza/struttura.py, testo_norme.py)."""
from __future__ import annotations

import json
import re

import pytest

from lex.conoscenza import struttura, testo_norme
from lex.conoscenza.istituti import TASSONOMIA, carica


@pytest.fixture(autouse=True)
def _senza_archivio_vivo(monkeypatch):
    monkeypatch.setenv("LEX_HARNESS_ARCHIVIO_VIVO", "0")
    monkeypatch.setenv("LEX_HARNESS_GIURISPRUDENZA", "0")


_ALBERO = """
<a class="" data-toggle="collapse" data-target="#coll_1" aria-expanded="true">LIBRO QUARTO</a></div><span class="snippets"><div id="coll_1" class="collapse show">DELLE OBBLIGAZIONI<br/>TITOLO II<br/>DEI CONTRATTI IN GENERALE<br/>CAPO XIV<br/>Della
risoluzione del contratto<br/>Sezione I<br/>Della risoluzione per inadempimento</div>
<a href="" onclick="return showArticle('/atto/caricaArticolo?art.idGruppo=1&art.flagTipoArticolo=2&art.idArticolo=1453&', this);" class="numero_articolo">art. 1453</a>
<a class="" data-toggle="collapse" data-target="#coll_2" aria-expanded="true"><em><strong>((Sezione I-bis</a></div><span class="snippets"><div id="coll_2" class="collapse show">Della prova))</strong></em></div>
<a href="" onclick="return showArticle('/atto/caricaArticolo?art.idGruppo=2&art.flagTipoArticolo=2&art.idArticolo=1462&', this);" class="numero_articolo">art. 1462-bis</a>
"""


def test_albero_partizioni_rubriche_e_articoli():
    p = struttura.analizza_albero(_ALBERO)
    assert [a["numero"] for a in p[0]["articoli"]] == ["1453"]
    percorso = [(c["livello"], c["numero"], c["rubrica"]) for c in p[0]["percorso"]]
    assert percorso[0] == ("libro", "LIBRO QUARTO", "DELLE OBBLIGAZIONI")
    assert percorso[-1] == ("sezione", "Sezione I", "Della risoluzione per inadempimento")
    # La rubrica spezzata su due righe resta una; «((…))» delle modifiche non entra nel numero né nella rubrica.
    assert ("capo", "CAPO XIV", "Della risoluzione del contratto") in percorso
    assert p[1]["percorso"][-1] == {"livello": "sezione", "numero": "Sezione I-bis", "rubrica": "Della prova"}
    assert p[1]["articoli"][0]["numero"] == "1462bis"


def test_accenti_senza_cambiare_le_parole():
    assert struttura.accenti("puo' chiedere, perche' e' tenuto; la liberta'.") == "può chiedere, perché è tenuto; la libertà."
    assert struttura.accenti("dell'art. 2043") == "dell'art. 2043"


def test_struttura_ufficiale_di_tutti_gli_atti_richiesti():
    atti = struttura.carica()["atti"]
    attesi = {"cc", "cpc", "cp", "cpp", "cpa", "dlgs206", "ccii", "tub", "tuf", "privacy", "dlgs285", "dlgs286", "dlgs165",
              "dlgs546", "tu175", "dlgs28", "l392", "l431"}
    assert attesi <= set(atti)
    for chiave in attesi:
        a = atti[chiave]
        assert a["url"].startswith("https://www.normattiva.it/") and re.fullmatch(r"\d{2}/\d{2}/\d{4}", a["vigente_al"])
        assert len(a["sha256_pagina"]) == 64 and a["partizioni"] and len(a["articoli_fuori_biblioteca"]) <= 1


def test_istituti_dalla_struttura_con_norme_lette_e_descrizioni():
    from lex.harness.norme import NORME, testo_norma

    _, istituti = carica()
    assert 600 <= len(istituti) <= 800
    dati = json.loads(TASSONOMIA.read_text(encoding="utf-8"))
    struttura_ist = [i for i in dati["istituti"] if i.get("origine") == "struttura"]
    assert len(struttura_ist) >= 500
    for i in struttura_ist:
        assert i["norme"] and all(n["chiave"] in NORME and testo_norma(n["chiave"]) for n in i["norme"])
        f = i["fonte_struttura"]
        assert f["url"].startswith("https://www.normattiva.it/") and f["percorso"]
    for i in istituti:
        d = i.extra
        assert d.get("sinonimi") and d.get("situazioni"), i.id
        assert all(len(x) <= 160 for x in d["situazioni"]), i.id
        assert not any(re.search(r"\bart\.\s*\d", x) for x in d["sinonimi"]), i.id


def test_frasi_esatte_con_ancora_nel_testo_vigente():
    from lex.harness.norme import contiene

    frasi = testo_norme.frasi("cc:1453")
    assert frasi and frasi[0].leggibile.startswith("Nei contratti con prestazioni corrispettive")
    assert all(contiene("cc:1453", testo_norme.ancora(f)) for f in frasi)
    sezioni = {testo_norme.classifica(f) for f in testo_norme.frasi("dlgs546:21")}
    assert "termini" in sezioni


@pytest.mark.parametrize("materia", ["contratti", "penale", "procedura penale", "amministrativo", "tributario", "lavoro",
                                     "pubblico impiego", "famiglia e minori", "locazioni", "esecuzione", "privacy",
                                     "crisi d'impresa e sovraindebitamento", "violazioni amministrative", "immigrazione",
                                     "società e impresa", "bancario e finanziario", "responsabilità civile", "prove"])
def test_norme_generali_della_materia_tutte_nel_testo_vigente(materia):
    from lex.harness.norme import contiene

    for _sezione, chiave, frase in testo_norme.generali(materia, ["cp:624"]):
        assert contiene(chiave, frase), (materia, chiave, frase)


def test_testo_unico_tributario_disciplina_futura():
    from lex.harness.norme import contiene

    m = testo_norme.corrispondenze_tu175()
    assert m["dlgs546:18"].endswith(":64") and m["dlgs546:21"].endswith(":67")
    decorrenza = next(k for k in ("tu175:131", "dlgs175:131") if contiene(k, testo_norme.ANCORA_DECORRENZA_TU))
    assert decorrenza
    voci = testo_norme.punti_testo_unico(["dlgs546:18"])
    assert voci and "1° gennaio 2027" in voci[0][1].testo


def test_passaggi_giustizia_amministrativa_e_prassi_citano_la_norma():
    from lex.conoscenza.citazioni import modello_citazione
    from lex.conoscenza.generatore import _altre_fonti
    from lex.harness.norme import NORME

    dati = _altre_fonti()
    assert dati.get("giustizia_amministrativa") and dati.get("prassi")
    for gruppo in ("giustizia_amministrativa", "prassi"):
        for chiave, elenco in list(dati[gruppo].items())[:40]:
            rx = modello_citazione(NORME[chiave].citazione)
            assert all(re.search(rx, p["passaggio"], re.I) and p["url"] for p in elenco), chiave


def test_stato_dice_la_verita_sulle_norme_generali():
    """Verificata solo se ogni sezione essenziale ha una norma propria; con le sole norme generali è «completa con
    norme generali»; i presupposti presi dalla prima frase di una norma che non dà la nozione lo dichiarano."""
    from lex.conoscenza import generatore
    from lex.conoscenza.generatore import ESSENZIALI, ETICHETTA_GENERALE

    for i in carica()[1]:
        if i.id not in ("cc_comodato", "cp_furto", "cc_passaggio_coattivo"):
            continue
        s = generatore.genera_scheda(i)
        generali = [k for k in ESSENZIALI if all(v.get("etichetta") == ETICHETTA_GENERALE for v in s["sezioni"][k]["voci"])]
        aperti = any(e["stato"] != "ricontrollato" for e in generatore.errori_segnalati().get(s["id"], []))
        attese = "lacune" if aperti or s["sezioni_mancanti"] and any(t in s["sezioni_mancanti"] for t in ("Presupposti", "Termini",
                                                                                                "Rimedi e forme", "Giudice e rito")) \
            else ("completa_norme_generali" if generali else "verificata")
        assert s["stato_verifica"] == attese, i.id
    sez = {"presupposti": {"stato": "compilata", "voci": [{"etichetta": "Testo della norma"}]},
           "termini": {"stato": "compilata", "voci": [{"etichetta": ETICHETTA_GENERALE}]},
           "rimedi": {"stato": "compilata", "voci": [{"etichetta": "Rimedio nel testo della norma"}]},
           "giudice_rito": {"stato": "compilata", "voci": [{"etichetta": ETICHETTA_GENERALE}, {"etichetta": "x"}]}}
    assert generatore.stato_verifica(sez, []) == "completa_norme_generali"
    sez["termini"]["voci"].append({"etichetta": "Termine nel testo della norma"})
    assert generatore.stato_verifica(sez, []) == "verificata"
    voci = testo_norme.voci_dal_testo(["cpc:78"])
    assert any(e == testo_norme.ETICHETTA_NON_SINTESI for sezione, _, e, _ in voci if sezione == "presupposti")
    assert all(e != testo_norme.ETICHETTA_NON_SINTESI for sezione, _, e, _ in testo_norme.voci_dal_testo(["cc:1803"])
               if sezione == "presupposti")


@pytest.mark.parametrize("ident,sezione,deve,non_deve", [
    ("cc_mediazione", "termini", "art. 2950 c.c.", "art. 2946 c.c."),
    ("opposizione_di", "giudice_rito", "art. 645 c.p.c.", "art. 9 c.p.c."),
    ("cpc_sequestro", "rimedi", "art. 669-terdecies c.p.c.", "art. 323 c.p.c."),
    ("cpa_procedimento_di_ingiunzione", "termini", "art. 641 c.p.c.", "art. 29 c.p.a."),
    ("reclamo_garante", "rimedi", "art. 10 d.lgs. 150/2011", ""),
    ("dlgs286_controllo_delle_frontiere_respingimento_ed_espulsione", "giudice_rito", "art. 18 d.lgs. 150/2011", ""),
])
def test_correzioni_della_revisione_giuridica(ident, sezione, deve, non_deve):
    from lex.conoscenza import generatore

    ist = next(i for i in carica()[1] if i.id == ident)
    s = generatore.genera_scheda(ist)
    citate = {f["citazione"] for v in s["sezioni"][sezione]["voci"] for f in v["fonti"]}
    assert deve in citate
    assert not non_deve or non_deve not in citate


def test_blocchi_norma_generale_incostituzionale_caso_concreto():
    from lex.conoscenza import correzioni, generatore

    # Art. 274 c.c. dichiarato illegittimo per intero: nessuna sua frase entra nelle voci, la sentenza sì.
    assert correzioni.illegittimo_per_intero("cc:274").startswith("Corte cost. n. 50")
    assert testo_norme.frasi("cc:274") == []
    assert len(correzioni.pronunce_costituzionali("cc:2941")) >= 4
    for i in carica()[1]:
        if i.id == "foro_consumatore":
            s = generatore.genera_scheda(i)
            assert not any(re.search(r"€\s?\d", v["testo"]) for sez in s["sezioni"].values() for v in sez["voci"])
    # Mai «verificata» con giudice o termini coperti solo dalla norma generale della materia.
    for i in carica()[1][:120]:
        s = generatore.genera_scheda(i)
        if s["stato_verifica"] == "verificata":
            for k in ("termini", "giudice_rito"):
                assert any(v.get("etichetta") != generatore.ETICHETTA_GENERALE for v in s["sezioni"][k]["voci"]), (i.id, k)


def test_pagine_di_norma_non_vanno_a_lex_e_doppioni_fusi():
    from lex.conoscenza import consultazione, generatore

    ids = {i.id for i in carica()[1]}
    assert not {"privacy_tutela_dinanzi_al_garante", "cpc_procedimento_per_convalida_di_sfratto",
                "dlgs206_vendita_di_beni", "cpc_procedimenti_possessori"} & ids
    nomi = [i.nome for i in carica()[1] if i.origine == "struttura"]
    assert not any(re.search(r"\be (?:della|delle|degli|dei|del|dell')\b", n) for n in nomi if "(" not in n[:3])
    ist = next(i for i in carica()[1] if i.id == "cc_comodato")
    assert generatore.genera_scheda(ist)["tipo"] == "pagina_di_norma"
    s = consultazione.scheda_per_regola("ricorso_tributario")
    assert s is None or s.get("tipo") != "pagina_di_norma"


_ALBERO_ALLEGATO = """
<a class="" data-toggle="collapse" data-target="#coll_1" aria-expanded="true">DISPOSIZIONI SULLA LEGGE IN GENERALE</a></div><span class="snippets"><div id="coll_1" class="collapse show"></div>
<a href="" onclick="return showArticle('/atto/caricaArticolo?art.idGruppo=1&art.flagTipoArticolo=1&art.idArticolo=1&', this);" class="numero_articolo">art. 1</a>
"""


def test_intestazione_senza_numero_e_una_partizione_radice():
    # Le preleggi del codice civile («Disposizioni sulla legge in generale») non hanno numero né livello: restano una
    # partizione radice con la sua intestazione come rubrica, e i loro articoli non finiscono sotto un libro.
    p = struttura.analizza_albero(_ALBERO_ALLEGATO)
    assert p == [{"percorso": [{"livello": "allegato", "numero": "", "rubrica": "DISPOSIZIONI SULLA LEGGE IN GENERALE"}],
                  "articoli": [{"numero": "1", "gruppo": "1", "tipo": "1"}]}]


def test_rubrica_leggibile_cambia_solo_le_maiuscole():
    assert struttura.rubrica_leggibile("  DELLA RISOLUZIONE   DEL CONTRATTO. ") == "Della risoluzione del contratto"
    assert struttura.rubrica_leggibile("Della prova") == "Della prova"


def test_struttura_illeggibile_non_inventa_atti(monkeypatch, tmp_path):
    rotto = tmp_path / "struttura_atti.json"
    rotto.write_text("{non json", encoding="utf-8")
    monkeypatch.setattr(struttura, "STRUTTURA", rotto)
    struttura.carica.cache_clear()
    try:
        assert struttura.carica() == {"atti": {}}
        monkeypatch.setattr(struttura, "STRUTTURA", tmp_path / "assente.json")
        struttura.carica.cache_clear()
        assert struttura.carica() == {"atti": {}}
    finally:
        monkeypatch.undo()
        struttura.carica.cache_clear()
