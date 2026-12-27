"""Modalità predefinita del riconoscimento (S): i vicini come primo segnale, con le regole di sicurezza.

I vicini sono finti (l'esito è quello scritto nel test): si prova la logica di sicurezza, non l'embedding. Frasi scritte
per queste prove (26/11/2026): racconti, chi subisce, coppie di rimedi gemelli, domande vaghe.
"""
from __future__ import annotations

import pytest

from lex.harness import riconoscimento as ric
from lex.harness import decisione, rispondi, vicini
from lex.harness.comprensione import comprendi
from lex.harness.fatti import leggi_fatti
from lex.harness.fattispecie import scegli_scelta
from lex.harness.gemelli import coppie, gemelli
from lex.harness.lato import lato_della_parte, lato_dichiarato
from lex.harness.normalizzazione import normalizza_richiesta
from lex.harness.riconoscimento import variante_attiva


@pytest.fixture
def vicini_finti(monkeypatch):
    """Imposta l'esito dei vicini: vicini_finti(prima, confidenza, [(candidato, quota), …]); None = servizio assente."""
    stato: dict = {"esito": None, "testi": []}

    def riconosci(testo):
        stato["testi"].append(testo)
        return stato["esito"]

    def imposta(regola, confidenza=0.9, candidati=(), similitudine=0.8):
        stato["esito"] = vicini.EsitoVicini(regola, None, confidenza, tuple(x for x, _ in candidati), similitudine,
                                            tuple(q for _, q in candidati))
        return stato

    monkeypatch.setenv("LEX_RICONOSCIMENTO", "S")
    monkeypatch.setattr(decisione, "decidi", lambda domanda: None)  # la modalità S si prova da sola
    monkeypatch.delenv("LEX_SICURA_GEMELLI", raising=False)
    monkeypatch.setenv("LEX_WIKI_INDICE", "")
    monkeypatch.setattr(vicini, "riconosci", riconosci)
    imposta.stato = stato
    return imposta


def _scelta(testo: str):
    return scegli_scelta(comprendi(testo), leggi_fatti(normalizza_richiesta(testo)))


def _regole(testo: str):
    s = scegli_scelta(comprendi(testo), leggi_fatti(normalizza_richiesta(testo)), "R")
    return s.regola[0] if s.regola else None


def test_senza_vicini_restano_le_regole(vicini_finti):
    assert variante_attiva() == "S"
    testo = "Il venditore non si è presentato al rogito e avevamo dato 15.000 euro di caparra confirmatoria: che facciamo?"
    s = _scelta(testo)                                  # nessun esito: indice o embedding non disponibili
    assert s.fonte == "regole" and s.regola[0] == "caparra_confirmatoria" == _regole(testo)


# ------------------------------------------------------------------ 3. le regole confermano, non decidono da sole
def test_vicini_e_regole_d_accordo_si_risponde(vicini_finti):
    testo = "Il venditore non si è presentato al rogito e avevamo dato 15.000 euro di caparra confirmatoria: che facciamo?"
    vicini_finti("caparra_confirmatoria", 0.82, [("con_risoluzione", 0.1)])
    s = _scelta(testo)
    assert s.regola[0] == "caparra_confirmatoria" and s.fonte == "vicini+regole" and not s.precisazione


def test_vicini_e_regole_in_disaccordo_si_chiede_fra_le_due(vicini_finti):
    testo = "Il venditore non si è presentato al rogito e avevamo dato 15.000 euro di caparra confirmatoria: che facciamo?"
    vicini_finti("con_esecuzione_2932", 0.9, [("con_risoluzione", 0.06)])
    s = _scelta(testo)
    assert s.regola is None and s.fonte == "vicini: disaccordo con le regole"
    assert {"con_esecuzione_2932", "caparra_confirmatoria"} <= set(s.precisazione) and len(s.precisazione) <= 3
    # Anche con vicini incerti le regole non decidono da sole.
    vicini_finti("con_esecuzione_2932", 0.3, [("caparra_confirmatoria", 0.28)])
    s = _scelta(testo)
    assert s.regola is None and "caparra_confirmatoria" in s.precisazione


def test_racconto_che_le_regole_non_riconoscono_decidono_i_vicini_solo_se_sicuri(vicini_finti):
    testo = ("Mio zio è mancato a marzo e ha lasciato solo debiti con la banca e con il fisco. Io e mia sorella non "
             "abbiamo toccato niente di suo e non vogliamo trovarci a pagare noi: come ci tuteliamo?")
    assert _regole(testo) is None
    vicini_finti("suc_rinuncia_eredita", 0.86, [("crisi_esdebitazione", 0.07)])
    s = _scelta(testo)
    # Vicini sicuri ma nessun segnale forte (né il nome dello strumento né un fatto con un solo strumento): si propone
    # il primo vicino per primo, senza decidere (scelte_sicure.py).
    assert s.regola is None and s.precisazione[0] == "suc_rinuncia_eredita"
    vicini_finti("suc_rinuncia_eredita", 0.41, [("crisi_esdebitazione", 0.3), ("suc_petizione_eredita", 0.25)])
    s = _scelta(testo)
    assert s.regola is None and s.precisazione[0] == "suc_rinuncia_eredita" and len(s.precisazione) == 3
    # Rinuncia e beneficio d'inventario sono gemelli (effetti opposti): anche con il primo molto avanti si chiede.
    vicini_finti("suc_rinuncia_eredita", 0.86, [("suc_beneficio_inventario", 0.08)])
    s = _scelta(testo)
    assert s.regola is None and set(s.precisazione) == {"suc_rinuncia_eredita", "suc_beneficio_inventario"}
    assert s.fonte == "vicini: gemelli" and s.motivo


# ------------------------------------------------------------------ 1. coppie di rimedi gemelli
GEMELLE = [
    ("opposizione_decreto_ingiuntivo", "mon_provvisoria_esecuzione"),      # opposizione / provvisoria esecuzione
    ("cau_reclamo", "cau_700"), ("cau_reclamo", "sequestro_conservativo"),  # reclamo / ricorso cautelare
    ("con_nullita", "con_esecuzione_2932"),                                 # nullità / esecuzione in forma specifica
    ("cons_clausole_vessatorie", "ban_usura"),                              # clausole vessatorie / usura
    ("cds_prefetto", "opposizione_verbale_cds"),                            # prefetto / giudice di pace
    ("civ_appello", "civ_cassazione"), ("civ_appello", "pen_appello"), ("civ_appello", "appello_tributario"),
    ("lav_appello", "impugnazione_penale"),                                 # gradi e riti dell'impugnazione
    ("pen_patteggiamento", "pen_abbreviato"), ("pen_abbreviato", "pen_messa_alla_prova"),   # riti penali
    ("decreto_ingiuntivo", "opposizione_decreto_ingiuntivo"), ("sfratto_morosita", "sanatoria_morosita"),
    ("impugnazione_licenziamento", "difesa_datore_lavoro"), ("impugnazione_delibera", "difesa_condominio"),
    ("sinistro_stradale", "sinistro_responsabile"), ("pignoramento_terzi", "es_opposizione_terzo"),   # azione / difesa
]


@pytest.mark.parametrize(("a", "b"), GEMELLE)
def test_le_coppie_indicate_sono_gemelle(a, b):
    assert gemelli(a, b) and gemelli(b, a)


def test_non_gemelli_ed_equivalenti():
    assert gemelli("caparra_confirmatoria", "civ_appello") is None
    assert gemelli("decreto_ingiuntivo", "mon_ricorso_credito") is None      # la stessa regola nei due cataloghi
    assert gemelli("mon_ricorso_credito", "mon_opposizione_di")              # ma gemelle attraverso gli equivalenti
    assert len(coppie()) > 150


def test_confronto_regole_conserva_le_ambiguita_se_mancano_gli_esempi(tmp_path, monkeypatch):
    from lex.harness import gemelli as catalogo

    with monkeypatch.context() as isolato:
        isolato.setattr(catalogo, "FILE", tmp_path / "coppie-non-disponibili.json")
        catalogo.coppie.cache_clear()
        try:
            assert catalogo.gemello_fra("civ_appello", ["caparra_confirmatoria"]) is None
            assert catalogo.gemello_fra("civ_appello", ["caparra_confirmatoria", "civ_cassazione"]) == (
                "civ_cassazione", catalogo.gemelli("civ_appello", "civ_cassazione"),
            )
        finally:
            catalogo.coppie.cache_clear()


def test_i_motivi_mostrati_non_citano_articoli():
    import re

    for motivo in set(coppie().values()):
        assert not re.search(r"\\bart(?:t|icol)?\\.?\\s*\\d|c\\.p\\.c|c\\.p\\.p|\\bc\\.c\\.|d\\.lgs", motivo), motivo


def test_gemelli_fra_i_primi_vicini_si_chiede_anche_con_il_primo_molto_avanti(vicini_finti):
    # Racconto senza lo strumento nel testo: le regole tacciono, i vicini sono sicuri, ma c'è il gemello.
    testo = ("Il giudice ha respinto la nostra richiesta urgente di bloccare i lavori del vicino. Il cliente non si "
             "rassegna: che strada c'è adesso?")
    vicini_finti("cau_reclamo", 0.9, [("cau_700", 0.06), ("pos_nuova_opera_danno_temuto", 0.04)])
    s = _scelta(testo)
    assert s.regola is None and s.fonte == "vicini: gemelli" and set(s.precisazione[:2]) == {"cau_reclamo", "cau_700"}
    # Sotto la quota dei primi vicini il gemello non conta.
    vicini_finti("cau_reclamo", 0.97, [("cau_700", 0.02)])
    s = _scelta(testo)
    assert _regole(testo) is None and s.regola is None and s.precisazione[0] == "cau_reclamo"


def test_grado_di_impugnazione_non_sciolto_si_chiede(vicini_finti):
    testo = "Abbiamo perso anche in secondo grado e il cliente vuole andare avanti: entro quando e davanti a chi?"
    vicini_finti("civ_cassazione", 0.7, [("pen_cassazione", 0.15), ("civ_appello", 0.1)])
    s = _scelta(testo)
    assert s.regola is None and "civ_cassazione" in s.precisazione and "pen_cassazione" in s.precisazione


def test_gemello_sciolto_dal_testo_si_risponde(vicini_finti, monkeypatch):
    # L'avvocato nomina lo strumento e il giudice: vicini sicuri e regole concordi, il gemello non è nel testo.
    testo = ("Verbale per eccesso di velocità notificato il 02/11/2026: voglio fare ricorso al giudice di pace, "
             "entro quando va depositato?")
    assert _regole(testo) == "opposizione_verbale_cds"
    vicini_finti("opposizione_verbale_cds", 0.8, [("cds_prefetto", 0.2)])
    s = _scelta(testo)
    assert s.regola[0] == "opposizione_verbale_cds" and s.fonte == "vicini+regole"
    # Con vicini incerti decide il nome scritto dall'avvocato («ricorso al giudice di pace»), non la vicinanza
    # (collaudo in chat del 07/12/2026: lo strumento scritto nella domanda scioglie il dubbio fra gemelli).
    vicini_finti("opposizione_verbale_cds", 0.45, [("cds_prefetto", 0.4)])
    s = _scelta(testo)
    assert s.regola[0] == "opposizione_verbale_cds" and s.fonte == "vicini+nome scritto"
    # Senza il giudice scritto il dubbio resta e si chiede.
    vago = "Verbale per eccesso di velocità notificato il 02/11/2026: voglio fare ricorso, entro quando?"
    assert set(_scelta(vago).precisazione) == {"opposizione_verbale_cds", "cds_prefetto"}
    # Interruttore prudente: con LEX_SICURA_GEMELLI=sempre si chiede comunque.
    monkeypatch.setenv("LEX_SICURA_GEMELLI", "sempre")
    vicini_finti("opposizione_verbale_cds", 0.8, [("cds_prefetto", 0.2)])
    assert _scelta(testo).regola is None


# ------------------------------------------------------------------ chi subisce
def test_chi_subisce_scritto_nel_testo_e_vicini_dal_lato_di_chi_agisce_si_chiede(vicini_finti):
    testo = ("Ho una ditta di trasporti e ieri mi è arrivato un decreto ingiuntivo di un fornitore per 9.400 euro di "
             "gasolio che avevo già pagato: cosa posso fare?")
    assert lato_della_parte(testo, "monitorio") == "passivo"
    vicini_finti("decreto_ingiuntivo", 0.8, [("diffida_commerciale", 0.1)])
    s = _scelta(testo)
    # Il lato scritto è quello del debitore: lo strumento del creditore non si propone (scelte_sicure.py).
    assert s.regola is None
    assert "decreto_ingiuntivo" not in s.precisazione
    assert any(x in s.precisazione for x in ("opposizione_decreto_ingiuntivo", "mon_opposizione_di"))


def test_chi_subisce_riconosciuto_da_vicini_e_regole_si_risponde(vicini_finti):
    testo = ("Ho una ditta di trasporti e ieri mi è arrivato un decreto ingiuntivo di un fornitore per 9.400 euro di "
             "gasolio che avevo già pagato: voglio fare opposizione, cosa devo fare?")
    assert _regole(testo) in ("opposizione_decreto_ingiuntivo", "mon_opposizione_di")
    vicini_finti("opposizione_decreto_ingiuntivo", 0.85, [("decreto_ingiuntivo", 0.1)])
    s = _scelta(testo)
    assert s.regola[0] in ("opposizione_decreto_ingiuntivo", "mon_opposizione_di") and s.fonte == "vicini+regole"


def test_ruolo_dichiarato_nell_intestazione():
    testo = ("Data di oggi 03/12/2026 Parte assistita Autotrasporti Vela s.r.l. (ingiunta opponente) Controparte Petroli Sud "
             "s.p.a. (creditore opposto) Richiesta dell'avvocato Prepara l'opposizione al decreto ingiuntivo notificato il 20/11/2026.")
    assert lato_dichiarato(testo, "monitorio") == "passivo" == lato_della_parte(testo, "monitorio")
    testo2 = testo.replace("(ingiunta opponente)", "(creditrice ricorrente)").replace("(creditore opposto)", "(debitrice)")
    assert lato_dichiarato(testo2, "monitorio") == "attivo"
    assert lato_dichiarato("Parte assistita Mario Rossi (lavoratore licenziato) Controparte Alfa srl (datore)", "lavoro") == "attivo"
    assert lato_dichiarato("Assisto un cliente con un problema", "lavoro") is None
    f = leggi_fatti(normalizza_richiesta(testo))
    vicino = ric.testo_per_i_vicini(f)
    assert "Vela" not in vicino and "opposizione al decreto ingiuntivo" in vicino and "ingiunta opponente" in vicino


# ------------------------------------------------------------------ 2. domande vaghe
def test_domanda_vaga_si_chiede_di_che_cosa_si_tratta_con_le_materie(vicini_finti):
    testo = "Ho un problema con un contratto, mi può aiutare?"
    # Domanda generica: mai due o tre regole prese fra esempi lontani, ma le materie possibili (prima quella del testo).
    vicini_finti(None, 0.6, [("con_risoluzione", 0.2), ("con_annullamento", 0.12), ("recesso_contratto", 0.05)])
    s = _scelta(testo)
    assert s.regola is None and not s.precisazione and s.fonte == "vicini: domanda vaga"
    assert s.materie and s.materie[0].startswith("contratti") and 2 <= len(s.materie) <= 5
    vicini_finti(None, 0.95, [])
    s = _scelta(testo)
    assert s.regola is None and not s.precisazione and s.chiedi_fatti and s.materie
    # Lontana da ogni esempio (confidenza zero): mai una regola, anche se i vicini ne nominano una.
    vicini_finti("con_risoluzione", 0.0, [], similitudine=0.4)
    s = _scelta(testo)
    assert s.regola is None and s.chiedi_fatti and s.materie


def test_risposta_alla_domanda_vaga_chiede_di_che_cosa_si_tratta_e_non_indovina(vicini_finti):
    vicini_finti(None, 0.95, [])
    r = rispondi("Ho un problema con un contratto, cosa posso fare?")
    assert r is not None and r.regola == "chiarimento_materie"
    assert "Di che cosa si tratta?" in r.testo and "contratti e obbligazioni" in r.testo
    assert "chi assisti" in r.testo and "che cosa vuoi ottenere" in r.testo and "art." not in r.testo


def test_risposta_con_gemelli_dice_perche_chiede_e_propone_le_scelte(vicini_finti):
    testo = ("Il giudice ha respinto la nostra richiesta urgente di bloccare i lavori del vicino. Il cliente non si "
             "rassegna: che strada c'è adesso?")
    vicini_finti("cau_reclamo", 0.9, [("cau_700", 0.06)])
    r = rispondi(testo)
    assert r.registro["riconoscimento"]["fonte"] == "vicini: gemelli"
    if r.regola == "chiarimento_strumento":
        assert "Perché lo chiedo" in r.testo and len(r.registro["scelte"]) == 2
        domanda_scelta = r.registro["scelte"][0]
    else:
        # Risposta pronta sulla prima scelta (decisione del 30/11/2026): il dubbio e il suo motivo restano scritti.
        assert r.registro["scelta"] == "proposta" and r.regola == "cau_reclamo" and "Perché il dubbio" in r.testo
        assert len(r.registro["alternative"]) == 1
        domanda_scelta = r.registro["alternative"][0]["domanda"]
    # La scelta rimandata dall'avvocato ottiene la risposta deterministica di quello strumento.
    finale = rispondi(domanda_scelta)
    assert finale is not None and finale.regola not in ("chiarimento_strumento", "chiedi_fatti")


# ------------------------------------------------------------------ 4. le schede ordinano soltanto
def test_le_schede_ordinano_le_scelte_ma_non_decidono(vicini_finti, monkeypatch):
    from lex.harness import riconoscimento

    testo = "Il venditore non si è presentato al rogito e avevamo dato 15.000 euro di caparra confirmatoria: che facciamo?"
    vicini_finti("con_esecuzione_2932", 0.9, [])
    monkeypatch.setattr(riconoscimento, "_ordine_delle_schede", lambda t: {"caparra_confirmatoria": 0, "con_esecuzione_2932": 1})
    s = _scelta(testo)
    assert s.regola is None and s.precisazione == ("caparra_confirmatoria", "con_esecuzione_2932")
    monkeypatch.setattr(riconoscimento, "_ordine_delle_schede", lambda t: {"con_esecuzione_2932": 0, "caparra_confirmatoria": 1})
    assert _scelta(testo).precisazione == ("con_esecuzione_2932", "caparra_confirmatoria")
    # Le schede non aggiungono né tolgono scelte e non trasformano la domanda in una risposta.
    monkeypatch.setattr(riconoscimento, "_ordine_delle_schede", lambda t: {"rc_sinistro": 0})
    assert set(_scelta(testo).precisazione) == {"caparra_confirmatoria", "con_esecuzione_2932"}


def test_termine_riconosciuto_solo_dai_vicini_resta_ai_motori_certi(vicini_finti):
    vicini_finti("civ_memorie_171ter", 0.9, [])
    assert rispondi("Calcola le memorie integrative 171-ter per l'udienza del 20/01/2027") is None


def test_garanzia_rispetta_il_venditore_assistito_anche_se_il_cliente_ha_comprato_online(vicini_finti, monkeypatch):
    monkeypatch.setenv("LEX_SICURA_CLASSIFICATORE", "0")
    vicini_finti("garanzia_conformita", 0.90, [("garanzia_venditore", 0.07)])
    scelta = _scelta(
        "Assisto il venditore. Il consumatore ha acquistato online e reclama la garanzia per il bene difettoso. "
        "Come ci difendiamo?"
    )
    assert scelta.regola is not None and scelta.regola[0] == "garanzia_venditore"
    assert not scelta.precisazione


def test_chiarimento_con_risposta_condizionata_e_alternative(vicini_finti, monkeypatch):
    monkeypatch.setenv("LEX_SICURA_CLASSIFICATORE", "0")
    vicini_finti("con_esecuzione_2932", 0.90, [("con_risoluzione", 0.06)])
    risposta = rispondi(
        "Il venditore non si è presentato al rogito e avevamo dato 15.000 euro di caparra confirmatoria: che facciamo?"
    )
    # Le regole riconoscono la caparra, i vicini l'esecuzione in forma specifica: niente risposta pronta sulla prima
    # scelta (contraddirebbe le regole); restano i riferimenti verificati dell'ipotesi e le due scelte.
    assert risposta.regola == "chiarimento_strumento"
    assert risposta.registro["risposta_pronta_esclusa"] == "le regole riconoscono un altro strumento"
    assert risposta.testo.startswith("**Se il caso riguarda ")
    assert risposta.norme_verificate
    assert len(risposta.registro["scelte"]) == 2


def test_impugnazione_senza_tipo_di_decisione_chiede_gli_estremi(vicini_finti):
    vicini_finti("lav_difesa_licenziamento", 0.95, [("con_risoluzione", 0.04)])
    risposta = rispondi("Ho ricevuto una decisione e vorrei impugnarla: quali possibilità ho?")
    assert risposta.regola == "chiarimento_impugnazione"
    assert "chi l'ha emessa" in risposta.testo
    assert "licenziamento" not in risposta.testo


# ------------------------------------------------------------------ regola che l'indice dei vicini non conosce (25/12/2026)
def test_regola_assente_dall_indice_dei_vicini_decide_con_segnale_sicuro(vicini_finti, monkeypatch):
    """Prova a voce del 25/12/2026: la regola sugli animali in condominio, aggiunta dopo la costruzione dell'indice, era
    «smentita» dai vicini (difesa del condominio, impugnazione della delibera) e Lex chiedeva di scegliere fra tre rimedi."""
    vicini_finti("difesa_condominio", 0.317, [("impugnazione_delibera", 0.3)])
    monkeypatch.setattr(vicini, "conosce", lambda regola: regola != "dr_animali_condominio")
    s = _scelta("Il condominio può vietarmi di tenere il cane?")
    assert s.regola and s.regola[0] == "dr_animali_condominio" and not s.precisazione, s


def test_regola_nota_ai_vicini_in_disaccordo_resta_una_domanda(vicini_finti, monkeypatch):
    vicini_finti("difesa_condominio", 0.317, [("impugnazione_delibera", 0.3)])
    monkeypatch.setattr(vicini, "conosce", lambda regola: True)
    s = _scelta("Il condominio può vietarmi di tenere il cane?")
    assert not s.regola and "dr_animali_condominio" in s.precisazione, s


def test_conosce_legge_le_regole_dell_indice(tmp_path, monkeypatch):
    import json

    import numpy as np

    np.save(tmp_path / "vettori.npy", np.zeros((2, 3), dtype=np.float32))
    (tmp_path / "etichette.json").write_text(json.dumps({"regole": ["caparra_confirmatoria", None], "lati": {}}),
                                             encoding="utf-8")
    monkeypatch.setenv("LEX_VICINI_INDICE", str(tmp_path))
    vicini._regole_note.cache_clear()
    assert vicini.conosce("caparra_confirmatoria") and not vicini.conosce("dr_animali_condominio")
    monkeypatch.setenv("LEX_VICINI_INDICE", "")
    assert vicini.conosce("dr_animali_condominio")      # senza indice non si può dire che manchi
