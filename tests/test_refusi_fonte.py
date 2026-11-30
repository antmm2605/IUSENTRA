"""Refusi del testo ufficiale: nota sulla scheda dell'articolo, testo della fonte mai modificato.

Caso verificato il 29/11/2026: d.lgs. 81/2008, art. 63, comma 3, «i posi di lavoro» (Normattiva, testo vigente e
art. 39 del d.lgs. 106/2009 che ha sostituito il comma).
"""
from lex.normativa.presentazione_articolo import arricchisci
from lex.normativa.refusi_fonte import REFUSI, refusi_articolo

URN_TUSL = "urn:nir:stato:decreto.legislativo:2008-04-09;81"
COMMA_3 = ("Art. 63. (Requisiti di salute e di sicurezza) 1. I luoghi di lavoro devono essere conformi ai requisiti "
           "indicati nell'ALLEGATO IV. 2. I luoghi di lavoro devono essere strutturati tenendo conto, se del caso, "
           "dei lavoratori disabili. (( 3. L'obbligo di cui al comma 2 vige in particolare per le porte, le vie di "
           "circolazione, gli ascensori e le relative pulsantiere, le scale e gli accessi alle medesime, le docce, "
           "i gabinetti ed i posi di lavoro utilizzati da lavoratori disabili. ))")


def test_art_63_tusl_ha_la_nota_sul_refuso_e_il_testo_resta_quello_della_fonte():
    item = arricchisci({"urn": URN_TUSL, "number": "63", "text": COMMA_3})
    assert len(item["refusi_fonte"]) == 1
    nota = item["refusi_fonte"][0]
    assert nota["comma"] == "3" and nota["stampato"] == "i posi di lavoro" and nota["lettura"] == "i posti di lavoro"
    assert "d.lgs. 3 agosto 2009, n. 106" in nota["nota"] and "29/11/2026" in nota["nota"]
    # Il testo della fonte non si tocca: «posi» resta nel testo e nella lettura preparata.
    assert "posi di lavoro" in item["text"] and "posi di lavoro" in item["text_lettura"]


def test_nessuna_nota_se_la_fonte_corregge_il_refuso_o_su_altri_articoli():
    corretto = COMMA_3.replace("posi di", "posti di")
    assert refusi_articolo({"urn": URN_TUSL, "number": "63", "text": corretto}) == []
    assert refusi_articolo({"urn": URN_TUSL, "number": "64", "text": COMMA_3}) == []
    assert refusi_articolo({"urn": "urn:nir:stato:regio.decreto:1942-03-16;262", "number": "63", "text": COMMA_3}) == []


def test_numero_e_urn_con_varianti_dell_archivio():
    assert refusi_articolo({"urn": URN_TUSL + "~art63", "number": "Art. 63", "text": COMMA_3})


def test_ogni_voce_del_registro_e_completa():
    for voce in REFUSI:
        assert voce.urn.startswith("urn:nir:stato:") and voce.articolo and voce.comma
        assert voce.stampato != voce.lettura and voce.origine and len(voce.verificato_il) == 10


def test_parola_ripetuta_nell_art_347_cpp():
    testo = ("Art. 347. 3. ... e, in ogni caso, quando sussistono ragioni di urgenza, la comunicazione della notizia di "
             "reato e' data immediatamente anche anche in forma orale.")
    note = refusi_articolo({"urn": "urn:nir:stato:decreto.del.presidente.della.repubblica:1988-09-22;447",
                            "number": "347", "text": testo})
    assert len(note) == 1 and note[0]["lettura"] == "immediatamente anche in forma orale"
