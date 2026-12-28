"""Due pareri sullo stesso fatto raccontato: la regola delle parole e il modello di decisione (26/12/2026)."""
from __future__ import annotations

import pytest

from lex.harness import conferma, decisione, rispondi, vicini
from lex.harness.decisione import Decisione

ALBERO = "Un albero del vicino rischia di cadere su casa mia"          # scheda di base: prop_alberi_confine
SERRATURA = "Hanno cambiato la serratura proprio mentre io cercavo di rientrare"  # strumento: pos_reintegrazione


@pytest.fixture(autouse=True)
def _pulito():
    vicini.azzera()
    decisione._ultime.clear()
    yield
    decisione._ultime.clear()


def _decide(monkeypatch, *quote, fuori=0.0, due=False):
    esito = Decisione(quote[0][0], quote[0][1], tuple(quote[1:]), fuori, due) if quote else None
    monkeypatch.setattr(decisione, "decidi", lambda domanda: esito)


def test_se_sono_d_accordo_la_scheda_risponde_e_basta(monkeypatch):
    _decide(monkeypatch, ("prop_alberi_confine", 0.6))
    r = rispondi(ALBERO)
    assert r.regola == "prop_alberi_confine" and "Ho preparato la risposta per" not in r.testo


def test_in_disaccordo_la_scheda_dice_che_cosa_ha_capito_e_tiene_l_altra(monkeypatch):
    _decide(monkeypatch, ("vw_edificio_pericolante", 0.6))
    r = rispondi(ALBERO)
    assert r.regola == "prop_alberi_confine" and r.testo.startswith("**Ho preparato la risposta per: ")
    assert [a["regola"] for a in r.registro["alternative"]] == ["vw_edificio_pericolante"]
    assert r.affidabilita <= 0.7


def test_se_il_modello_e_certo_risponde_la_sua_voce(monkeypatch):
    _decide(monkeypatch, ("vw_edificio_pericolante", 0.95), due=True)
    r = rispondi(ALBERO)
    assert r.regola == "vw_edificio_pericolante"
    assert [a["regola"] for a in r.registro["alternative"]] == ["prop_alberi_confine"]


def test_uno_strumento_nato_per_i_casi_scritti_cede_alla_voce_piu_certa(monkeypatch):
    _decide(monkeypatch, ("ar_inquilino_serratura", 0.8), due=True)
    r = rispondi(SERRATURA)
    assert r.regola == "ar_inquilino_serratura" and r.registro["scelta"] == "proposta"
    assert [a["regola"] for a in r.registro["alternative"]] == ["pos_reintegrazione"]


def test_se_nessuno_e_abbastanza_certo_lex_chiede(monkeypatch):
    _decide(monkeypatch, ("ar_inquilino_serratura", 0.4), ("ar_proprietario_stacca", 0.2), due=True)
    r = rispondi(SERRATURA)
    assert r.regola == "chiarimento_strumento" and len(r.registro["scelte"]) >= 2
    assert not r.norme_verificate


@pytest.mark.parametrize("quote, fuori", [
    ((), 0.0),                                        # servizio spento
    ((("vb_possessorie", 0.05),), 0.0),               # parere troppo debole anche per dubitare
    ((("vb_possessorie", 0.9),), 0.4),                # forse non è nemmeno una questione di diritto
    ((("_studio", 0.9),), 0.9),
])
def test_senza_un_parere_convinto_resta_la_regola(monkeypatch, quote, fuori):
    _decide(monkeypatch, *quote, fuori=fuori)
    assert conferma.strumento(SERRATURA, "pos_reintegrazione") is None
    assert conferma.scheda_di_base(ALBERO, "prop_alberi_confine") is None


def test_un_racconto_con_un_altra_lettura_vicina_fa_chiedere(monkeypatch):
    _decide(monkeypatch, ("vj_casa_occupata", 0.2))
    r = conferma.strumento(SERRATURA, "pos_reintegrazione")
    assert r.regola == "chiarimento_strumento" and len(r.registro["scelte"]) == 2


@pytest.mark.parametrize("domanda", [
    "Il 10/11/2026 hanno cambiato la serratura di casa mentre ero fuori",      # caso con la data: lo legge lo strumento
    "Hanno cambiato la serratura mentre ero fuori: quale azione propongo?",     # domanda tecnica, non un racconto
    "Hanno cambiato la serratura " + "e poi un altro fatto " * 8,               # caso lungo
])
def test_i_casi_scritti_e_le_domande_tecniche_restano_agli_strumenti(monkeypatch, domanda):
    _decide(monkeypatch, ("vb_possessorie", 0.95))
    assert conferma.strumento(domanda, "pos_reintegrazione") is None


def test_gli_argomenti_gemelli_sono_d_accordo(monkeypatch):
    _decide(monkeypatch, ("vl_ferie", 0.9))
    assert conferma.scheda_di_base("Il capo non mi dà le ferie", "lav_ferie") is None


def test_d_accordo_ma_non_certi_l_altra_lettura_resta_a_un_clic(monkeypatch):
    _decide(monkeypatch, ("prop_alberi_confine", 0.6), ("vw_edificio_pericolante", 0.3))
    r = rispondi(ALBERO)
    assert r.regola == "prop_alberi_confine"
    assert [a["regola"] for a in r.registro["alternative"]] == ["vw_edificio_pericolante"]


def test_un_importo_non_fa_ignorare_il_modello_quando_nessuno_strumento_e_sicuro(monkeypatch):
    _decide(monkeypatch, ("ar_bolletta_prescritta", 0.95), due=True)
    r = rispondi("Mi chiedono una bolletta del 2019 da duemila euro")
    assert r.regola == "ar_bolletta_prescritta"


def test_strumenti_incerti_su_un_racconto_chiede_con_le_voci_del_modello(monkeypatch):
    _decide(monkeypatch, ("ar_percosse", 0.2), ("ar_resistenza", 0.1))
    r = conferma.strumenti_incerti("Un gruppo mi ha preso per le braccia", ("pen_querela", "termine_querela"))
    assert r is not None and r.regola == "chiarimento_strumento"
    assert any("schiaffo o spinta" in s for s in r.registro["scelte"])


def test_strumenti_incerti_senza_un_parere_restano_gli_strumenti(monkeypatch):
    _decide(monkeypatch)
    assert conferma.strumenti_incerti("Un gruppo mi ha preso per le braccia", ("pen_querela",)) is None
    _decide(monkeypatch, ("ar_percosse", 0.5))
    assert conferma.strumenti_incerti("Un gruppo mi ha preso per le braccia", ()) is None


@pytest.fixture
def _indice_finto(tmp_path, monkeypatch):
    """Un indice con un solo esempio di «separazione_giudiziale», che parla dell'addebito."""
    import json

    import numpy as np

    from lex.harness import affini

    pesi, nomi, _ = decisione._modello()
    vettore = pesi[0][list(nomi).index("vf_addebito")]
    np.save(tmp_path / "vettori.npy", (vettore / np.linalg.norm(vettore))[None, :].astype("float32"))
    (tmp_path / "etichette.json").write_text(json.dumps({"regole": ["separazione_giudiziale"], "lati": {}}), encoding="utf-8")
    monkeypatch.setenv("LEX_VICINI_INDICE", str(tmp_path))
    affini._dagli_esempi.cache_clear()
    yield affini
    affini._dagli_esempi.cache_clear()


def test_uno_strumento_estraneo_a_quello_che_si_e_capito_non_risponde_da_solo(monkeypatch, _indice_finto):
    domanda = "Ho divorziato in Germania, vale anche qui?"
    _decide(monkeypatch, ("ar_divorzio_estero", 0.45), ("fam_separazione_o_divorzio", 0.06))
    r = conferma.strumento(domanda, "separazione_giudiziale")
    assert r is not None and r.regola == "chiarimento_strumento"
    assert any("divorzio fatto all'estero" in s for s in r.registro["scelte"])


def test_uno_strumento_affine_o_sconosciuto_non_e_estraneo(_indice_finto):
    assert not _indice_finto.estraneo("separazione_giudiziale", Decisione("vf_addebito", 0.3, (), 0.0, False))
    assert _indice_finto.estraneo("separazione_giudiziale", Decisione("ar_divorzio_estero", 0.3, (), 0.0, False))
    assert not _indice_finto.estraneo("strumento_mai_visto", Decisione("ar_divorzio_estero", 0.3, (), 0.0, False))


# ------------------------------------------------------------------ la domanda nomina lo strumento, il racconto no
RECLAMO = "Entro quanti giorni si propone il reclamo contro il sequestro?"          # strumento: cau_reclamo


def test_su_una_domanda_risponde_lo_strumento_anche_se_il_modello_legge_altro(monkeypatch):
    _decide(monkeypatch, ("vg_acquiescenza", 0.7), due=True)
    r = rispondi(RECLAMO)
    assert r.regola == "cau_reclamo" and "Ho preparato la risposta per" not in r.testo


def test_su_una_domanda_la_lettura_certa_del_modello_resta_a_un_clic(monkeypatch):
    _decide(monkeypatch, ("vg_acquiescenza", 0.97), due=True)
    r = rispondi(RECLAMO)
    assert r.regola == "cau_reclamo"
    assert [a["regola"] for a in r.registro["alternative"]] == ["vg_acquiescenza"]


def test_su_un_racconto_restano_a_un_clic_la_seconda_lettura_e_lo_strumento(monkeypatch):
    _decide(monkeypatch, ("ar_inquilino_serratura", 0.7), ("ar_proprietario_stacca", 0.2), due=True)
    r = rispondi(SERRATURA)
    assert r.regola == "ar_inquilino_serratura"
    assert [a["regola"] for a in r.registro["alternative"]] == ["ar_proprietario_stacca", "pos_reintegrazione"]


@pytest.mark.parametrize("racconto,regola", [
    ("Lavoro in banca, mia madre è morta e voglio rinunciare all'eredità", "suc_rinuncia_eredita"),
    ("Mi stanno pignorando la casa, voglio pagare per evitare la vendita all'asta", "es_conversione_pignoramento"),
    ("Mi hanno revocato l'assegno sociale, come contesto il provvedimento dell'INPS?", "prev_ricorso_amministrativo"),
])
def test_un_racconto_che_nomina_lo_strumento_riceve_lo_strumento(monkeypatch, racconto, regola):
    _decide(monkeypatch, ("vb_possessorie", 0.7), due=True)
    assert rispondi(racconto).regola == regola


@pytest.mark.parametrize("racconto,strumento,letta,certezza", [
    ("Il proprietario non vuole restituirmi la caparra", "caparra_confirmatoria", "va_cauzione", 0.93),
    ("Mia sorella ha rinunciato all'eredità e adesso si è pentita", "suc_rinuncia_eredita", "ar_revoca_rinuncia_eredita", 0.63),
])
def test_un_racconto_con_una_lettura_migliore_non_si_ferma_al_nome_dello_strumento(monkeypatch, racconto, strumento, letta, certezza):
    """Prova 31 del 27/12/2026: la parola «caparra» portava al contratto di vendita chi parlava dell'affitto."""
    _decide(monkeypatch, (letta, certezza), ("vb_possessorie", 0.02))
    r = rispondi(racconto)
    assert r.regola == letta
    assert strumento in [a["regola"] for a in r.registro["alternative"]]


# ------------------------------------------------------------------ la richiesta d'aiuto che non dice ancora niente
@pytest.mark.parametrize("domanda", ["Ho un problema con un contratto, cosa posso fare?", "Mi serve un consiglio su una sentenza.",
                                     "Ho un problema con una sentenza, cosa posso fare?", "Ho un problema con il vicino"])
def test_una_domanda_generica_fa_chiedere_anche_se_il_modello_e_certo(monkeypatch, domanda):
    _decide(monkeypatch, ("vt_risoluzione", 0.97), ("con_nullo_o_annullabile", 0.01), ("con_annullamento", 0.01), due=True)
    r = rispondi(domanda)
    assert r.regola == "chiarimento_strumento" and len(r.registro["scelte"]) == 3


def test_una_richiesta_senza_oggetto_chiede_i_fatti(monkeypatch):
    _decide(monkeypatch, ("proc_urgenza", 0.97), due=True)
    assert rispondi("Mi serve un consiglio legale urgente.").regola == "chiedi_fatti"


@pytest.mark.parametrize("domanda", ["Ho un problema con il vicino che fa rumore di notte", "Mi serve il decreto ingiuntivo",
                                     "Ho bisogno di aiuto perché mia madre è diventata cieca", "Ho un contratto di affitto da disdire"])
def test_una_domanda_con_un_fatto_non_e_generica(domanda):
    from lex.harness import generica

    assert not generica.generica(domanda)


REDDITI = "Nel ricorso per separazione vanno depositate le dichiarazioni dei redditi?"  # strumento: separazione_giudiziale


@pytest.mark.parametrize("certezza, prima, seconda", [
    (0.99, "ar_documenti_separazione", "separazione_giudiziale"),
    (0.90, "separazione_giudiziale", "ar_documenti_separazione"),
])
def test_su_una_domanda_l_argomento_nato_per_quel_punto_passa_davanti_solo_se_letto_senza_dubbi(monkeypatch, certezza, prima, seconda):
    _decide(monkeypatch, ("ar_documenti_separazione", certezza), due=True)
    r = rispondi(REDDITI)
    assert r.regola == prima and [a["regola"] for a in r.registro["alternative"]] == [seconda]


def test_su_una_domanda_una_scheda_breve_non_scavalca_lo_strumento(monkeypatch):
    _decide(monkeypatch, ("fam_separarsi", 0.98), due=True)
    assert rispondi(REDDITI).regola == "separazione_giudiziale"


def test_la_scheda_breve_risponde_solo_alla_domanda_in_generale_letta_senza_dubbi():
    from lex.harness import conferma

    assert conferma._in_generale("Il licenziamento collettivo quali criteri di scelta deve seguire?")
    for caso in ("Assisto il convenuto in un'azione di risoluzione: come eccepisco l'inadempimento?",
                 "La controparte ha disdetto il contratto: quale rimedio?", "Il cliente vuole recedere: come si fa?",
                 "Difendo il datore di lavoro in un licenziamento collettivo: quali criteri?"):
        assert not conferma._in_generale(caso), caso


@pytest.mark.parametrize("frase, certezza, prima", [
    ("Un albero del vicino rischia di cadere su casa mia", 0.79, "prop_alberi_confine"),   # racconto: sotto 0,80 resta la scheda
    ("Un albero del vicino rischia di cadere su casa mia", 0.81, "vw_edificio_pericolante"),
    ("L'albero del vicino che rischia di cadere si può far tagliare?", 0.59, "prop_alberi_confine"),  # domanda: basta 0,60
    ("L'albero del vicino che rischia di cadere si può far tagliare?", 0.61, "vw_edificio_pericolante"),
])
def test_quanto_basta_al_modello_per_passare_davanti_alla_scheda_breve(monkeypatch, frase, certezza, prima):
    _decide(monkeypatch, ("vw_edificio_pericolante", certezza))
    assert rispondi(frase).regola == prima


def test_la_domanda_dell_avvocato_con_uno_strumento_cede_solo_al_punto_letto_senza_dubbi(monkeypatch):
    contumace = "Il convenuto contumace può costituirsi tardivamente?"
    _decide(monkeypatch, ("ar_contumace_si_costituisce", 0.98))
    assert rispondi(contumace).regola == "ar_contumace_si_costituisce"
    _decide(monkeypatch, ("ar_contumace_si_costituisce", 0.90))
    assert rispondi(contumace).regola == "comparsa_risposta"


# ------------------------------------------- in chiamata, con un'altra lettura possibile, prima si chiede (27/12/2026)
@pytest.fixture
def _al_telefono(monkeypatch):
    from lex.harness import in_chiamata

    monkeypatch.setattr(in_chiamata, "in_corso", lambda: True)


def test_al_telefono_con_un_dubbio_vero_lex_chiede_invece_di_rispondere(monkeypatch, _al_telefono):
    _decide(monkeypatch, ("vw_edificio_pericolante", 0.6))
    r = rispondi(ALBERO)
    assert r.regola == "chiarimento_strumento" and len(r.registro["scelte"]) == 2
    assert r.registro["riconoscimento"]["certezza"] == 0.6


def test_al_telefono_con_una_certezza_alta_risponde(monkeypatch, _al_telefono):
    _decide(monkeypatch, ("vw_edificio_pericolante", 0.95), due=True)
    assert rispondi(ALBERO).regola == "vw_edificio_pericolante"


def test_al_telefono_senza_altre_letture_risponde(monkeypatch, _al_telefono):
    from lex.harness import voci_vicine

    r = voci_vicine.con_il_dubbio(ALBERO, "prop_alberi_confine", [], 0.6)
    assert r.regola == "prop_alberi_confine" and not r.registro["alternative"]


@pytest.mark.parametrize("seconda, chiede", [(0.05, False), (0.11, False), (0.13, True), (0.30, True)])
def test_al_telefono_si_chiede_solo_se_l_altra_lettura_vale_un_quinto(monkeypatch, _al_telefono, seconda, chiede):
    from lex.harness import voci_vicine

    _decide(monkeypatch, ("prop_alberi_confine", 0.6), ("vw_edificio_pericolante", seconda))
    r = voci_vicine.con_il_dubbio(ALBERO, "prop_alberi_confine", ["vw_edificio_pericolante"], 0.6)
    assert (r.regola == "chiarimento_strumento") is chiede
    if not chiede:  # la risposta dice che cosa ha capito e tiene l'altra lettura per «no, non è questo»
        assert [a["regola"] for a in r.registro["alternative"]] == ["vw_edificio_pericolante"]


@pytest.mark.parametrize("certezza, chiede", [(0.84, True), (0.86, False)])
def test_al_telefono_senza_il_modello_decide_la_certezza(monkeypatch, _al_telefono, certezza, chiede):
    from lex.harness import voci_vicine

    _decide(monkeypatch)
    r = voci_vicine.con_il_dubbio(ALBERO, "prop_alberi_confine", ["vw_edificio_pericolante"], certezza)
    assert (r.regola == "chiarimento_strumento") is chiede


def test_al_telefono_una_voce_con_la_stessa_risposta_non_e_un_dubbio(monkeypatch, _al_telefono):
    from lex.harness import voci_vicine

    monkeypatch.setattr(decisione, "gemelli", lambda: {"prop_alberi_confine": frozenset({"prop_alberi_confine", "ar_gemella"})})
    _decide(monkeypatch, ("prop_alberi_confine", 0.6), ("ar_gemella", 0.3), ("vw_edificio_pericolante", 0.05))
    assert voci_vicine._altra_lettura_vicina(ALBERO, "prop_alberi_confine", 0.6) is False


def test_il_servizio_che_risponde_a_scatti_non_interrompe_lex(monkeypatch):
    """27/12/2026: il modello di decisione tace alla prima richiesta e risponde alla seconda; Lex dava «errore interno»."""
    from types import SimpleNamespace

    from lex.harness import decisione, voci_vicine

    risposte = iter([None])
    dopo = SimpleNamespace(probabile=True, sicura=False, di_diritto=True, tolta="", regola="va_subaffitto", certezza=0.7,
                           voci=[("va_subaffitto", 0.7)], altre=[])
    monkeypatch.setattr(decisione, "decidi", lambda _: next(risposte, dopo))
    monkeypatch.setattr(voci_vicine, "vicine", lambda _: [("va_subaffitto", 0.7)])
    assert voci_vicine.pronta("Il subaffitto è permesso?") is None
