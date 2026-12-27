"""Risposta pronta + alternative (decisione dell'avvocato del 30/11/2026).

Quando la modalità S non è certa dello strumento, Lex apre la risposta completa della prima scelta (norma vigente,
termini, passi, fonti) con il dubbio scritto in testa e le alternative a un clic. Limiti fissi: mai lo strumento della
parte opposta, mai una domanda vaga, mai con una pretesa negata; nei casi esclusi resta la scelta fra gli strumenti.

La scelta della modalità S è scritta nel test (nessun indice dei vicini e nessun servizio di embedding): si prova la
struttura, non i modelli. Frasi scritte per queste prove; nessuna viene dai banchi del valutatore.
"""
from __future__ import annotations

import pytest

import lex.harness as harness
from lex.harness import scelte_sicure
from lex.harness.comprensione import comprendi
from lex.harness.fatti import leggi_fatti
from lex.harness.fattispecie import Scelta
from lex.harness.http import payload_harness
from lex.harness.normalizzazione import normalizza_richiesta

APPELLO = ("Il cliente ha perso in primo grado una causa su un contratto di fornitura, la sentenza non è stata "
           "notificata ed è stata pubblicata a maggio. Che cosa possiamo fare contro la sentenza?")
GEMELLI = "grado dell'impugnazione (appello o cassazione): termini e giudici diversi"


def _scelta(*regole: str, fonte: str = "vicini: gemelli", motivo: str = GEMELLI, **altro) -> Scelta:
    return Scelta(None, tuple(regole), fonte, 0.4, motivo=motivo, **altro)


@pytest.fixture(autouse=True)
def _modalita_s_da_sola(monkeypatch):
    """La struttura sicura della modalità S si prova senza la seconda lettura del modello di decisione."""
    from lex.harness import decisione

    monkeypatch.setenv("LEX_RICONOSCIMENTO", "S")
    monkeypatch.setattr(decisione, "decidi", lambda domanda: None)


@pytest.fixture
def incerta(monkeypatch):
    """incerta(scelta): la modalità S restituisce quella scelta per ogni domanda senza strumento indicato."""
    def imposta(scelta: Scelta) -> None:
        monkeypatch.setattr(harness, "scegli_scelta", lambda c, f, variante=None: scelta)
    return imposta


def _payload(domanda: str) -> dict:
    payload = payload_harness(domanda, risposta_certa=lambda _d: "")
    assert payload is not None
    return payload


def _esclusa(domanda: str, scelta: Scelta) -> str:
    return scelte_sicure.risposta_pronta_esclusa(scelta, comprendi(domanda), leggi_fatti(normalizza_richiesta(domanda)))


def _azioni(payload: dict) -> dict:
    return next(b for b in payload["lex_unified_chat"]["renderer_blocks"] if b["type"] == "actions")


# ------------------------------------------------------------------------------------ risposta pronta + alternative
def test_risposta_pronta_sulla_prima_scelta_con_norme_termini_e_alternative(incerta):
    incerta(_scelta("civ_appello", "civ_cassazione"))
    payload = _payload(APPELLO)
    dettaglio, risposta = payload["lex_harness"], payload["answer"]
    # La risposta è quella del motore delle decisioni certe: regola, norme verificate, termini.
    assert dettaglio["rule"] == "civ_appello" and dettaglio["kind"] == "parere"
    assert dettaglio["verified_norms"] and not dettaglio["removed_claims"] and not dettaglio["unverified_citations"]
    assert "**Termini**" in risposta and "art. 325 c.p.c." in risposta and "**Cosa fare**" in risposta
    # Il dubbio è scritto in testa, prima della risposta.
    assert risposta.startswith("**Ho preparato la risposta per: appello civile**")
    assert "Se invece il caso è «ricorso per cassazione civile»" in risposta
    assert risposta.index("Se invece il caso è") < risposta.index("**Termini**")
    assert "valgono solo per questo strumento" in risposta


def test_il_segnale_del_dubbio_sta_nel_payload(incerta):
    incerta(_scelta("civ_appello", "civ_cassazione", "civ_revocazione"))
    payload = _payload(APPELLO)
    dettaglio = payload["lex_harness"]
    assert dettaglio["scelta"] == "proposta"
    assert dettaglio["strumento_proposto"] == {"regola": "civ_appello", "nome": "appello civile"}
    assert [a["regola"] for a in dettaglio["alternative"]] == ["civ_cassazione", "civ_revocazione"]
    assert dettaglio["registro"]["scelta"] == "proposta"
    assert dettaglio["registro"]["riconoscimento"]["candidati"] == ["civ_appello", "civ_cassazione", "civ_revocazione"]
    assert payload["confidence_reason"].startswith("Strumento non certo: risposta preparata per «appello civile»")
    # Norme verificate ma strumento non certo: l'affidabilità non risulta «alta».
    assert payload["confidence"] <= 0.7 and payload["confidence_label"] == "media"


def test_le_alternative_sono_pulsanti_e_il_clic_apre_la_risposta_completa(incerta):
    incerta(_scelta("civ_appello", "civ_cassazione"))
    payload = _payload(APPELLO)
    blocco = _azioni(payload)
    # Il blocco delle alternative sta sopra la risposta (placement «top»), le fonti sotto.
    assert blocco["title"] == "Se invece il caso è…" and blocco["placement"] == "top"
    assert [v["label"] for v in blocco["items"]] == ["ricorso per cassazione civile"]
    pulsante = blocco["items"][0]
    # Il pulsante della chat rimanda «prompt»: la domanda con lo strumento indicato dall'avvocato.
    assert pulsante["prompt"] == APPELLO + " (strumento: ricorso per cassazione civile)"
    assert not pulsante.get("url") and not pulsante.get("href")
    # Con i blocchi della chat le fonti restano visibili in un blocco.
    fonti = next(b for b in payload["lex_unified_chat"]["renderer_blocks"] if b["type"] == "source_card")
    assert fonti["items"] and all(f["url"].startswith("https://") for f in fonti["items"])
    assert "placement" not in fonti
    # Il clic: risposta completa dell'alternativa, ora scelta dall'avvocato (nessun segnale di proposta).
    dopo_il_clic = _payload(pulsante["prompt"])
    assert dopo_il_clic["lex_harness"]["rule"] == "civ_cassazione"
    assert "scelta" not in dopo_il_clic["lex_harness"]
    assert "art. 360 c.p.c." in dopo_il_clic["answer"] and "Ho preparato la risposta per" not in dopo_il_clic["answer"]


def test_al_massimo_due_alternative(incerta):
    incerta(_scelta("civ_appello", "civ_cassazione", "civ_revocazione"))
    payload = _payload(APPELLO)
    assert len(payload["lex_harness"]["alternative"]) == 2 and len(_azioni(payload)["items"]) == 2


# ------------------------------------------------------------------------------------------- limite: prima il lato
@pytest.mark.parametrize(("domanda", "scelte", "motivo"), [
    # Famiglia a due lati: chi ha ricevuto il decreto non riceve la risposta del creditore.
    ("Mi hanno notificato un decreto ingiuntivo di 5.000 euro per fatture che ho già pagato con bonifico nel 2025: "
     "che cosa posso fare contro la società fornitrice?", ("decreto_ingiuntivo", "opposizione_decreto_ingiuntivo"),
     "lato opposto"),
    # Penale: l'accusato non riceve la risposta della persona offesa.
    ("Sono indagato per lesioni dopo una lite al parcheggio del supermercato del 03/10/2026 e ho ricevuto l'avviso di "
     "conclusione delle indagini: che cosa mi conviene fare adesso?", ("pen_querela", "pen_remissione_querela"),
     "lato opposto"),
    # Penale: la vittima non riceve la risposta della difesa.
    ("Sono la vittima: il mio vicino mi ha aggredito e minacciato davanti a casa il 03/10/2026 e ho il referto del "
     "pronto soccorso con dieci giorni di prognosi: che cosa posso fare?", ("pen_difesa_querelato", "pen_tenuita"),
     "lato opposto"),
    # Convenuto in una causa civile: nessuno strumento che il catalogo assegna a chi agisce.
    ("Il mio vicino mi ha fatto causa chiedendo la reintegrazione nel possesso del passaggio perché ho messo un "
     "cancello il 12/09/2026 sul vialetto comune: come mi difendo?", ("dr_confessoria", "dr_negatoria"), "lato opposto"),
])
def test_mai_la_risposta_pronta_per_lo_strumento_della_parte_opposta(incerta, domanda, scelte, motivo):
    assert _esclusa(domanda, _scelta(*scelte)) == motivo
    incerta(_scelta(*scelte))
    payload = _payload(domanda)
    dettaglio = payload["lex_harness"]
    assert dettaglio["rule"] == "chiarimento_strumento" and "scelta" not in dettaglio
    assert dettaglio["registro"]["risposta_pronta_esclusa"] == motivo
    assert "Ho preparato la risposta per" not in payload["answer"] and "**Serve una precisazione**" in payload["answer"]


def test_lato_non_scritto_resta_la_scelta():
    # «Decreto ingiuntivo» senza dire chi assistiamo: Lex non sceglie il lato.
    domanda = ("C'è un decreto ingiuntivo del tribunale di Bari di 12.000 euro emesso il 05/11/2026 per una fornitura "
               "di materiali edili: quali sono i prossimi passi e i termini da rispettare?")
    assert _esclusa(domanda, _scelta("decreto_ingiuntivo", "opposizione_decreto_ingiuntivo")) == "lato non scritto"
    # Reato raccontato senza dire se chi scrive è la persona offesa o l'accusato.
    domanda = ("C'è una querela per diffamazione per un commento pubblicato su un gruppo del quartiere il 02/10/2026: "
               "che cosa conviene fare nelle prossime settimane e con quali tempi?")
    assert _esclusa(domanda, _scelta("pen_difesa_querelato", "pen_condotte_riparatorie")) in {"lato non scritto",
                                                                                              "lato opposto"}


# --------------------------------------------------------------------------------------- limite: domande vaghe
@pytest.mark.parametrize("domanda", [
    "Ho un problema con un contratto, cosa posso fare?",
    "Mi serve un consiglio su una sentenza.",
    "Ho un problema con una sentenza, cosa posso fare?",
])
def test_mai_la_risposta_pronta_per_una_domanda_vaga(incerta, domanda):
    scelta = _scelta("civ_appello", "civ_cassazione")
    assert _esclusa(domanda, scelta) == "domanda vaga"
    incerta(scelta)
    payload = payload_harness(domanda, risposta_certa=lambda _d: "")
    if payload is not None:
        assert "scelta" not in payload["lex_harness"] and "Ho preparato la risposta per" not in payload["answer"]


def test_la_domanda_vaga_per_la_modalita_s_chiede_i_fatti(incerta):
    # Quando la modalità S chiede i fatti o la materia non c'è nulla da preparare.
    assert _esclusa(APPELLO, _scelta("civ_appello", "civ_cassazione", chiedi_fatti=True)) == "domanda vaga"
    assert _esclusa(APPELLO, _scelta("civ_appello", "civ_cassazione", materie=("impugnazioni civili",))) == "domanda vaga"
    assert _esclusa(APPELLO, _scelta("civ_appello", "civ_cassazione", fonte="vicini: domanda vaga")) == "domanda vaga"
    incerta(Scelta(None, (), "domanda vaga: si chiedono i fatti", 0.2, chiedi_fatti=True))
    payload = _payload(APPELLO)
    assert payload["lex_harness"]["rule"] == "chiedi_fatti" and "**Servono i fatti**" in payload["answer"]
    assert "lex_unified_chat" not in payload


# ------------------------------------------------------------------------------------- limite: pretesa negata
def test_mai_la_risposta_pronta_con_una_pretesa_negata(incerta):
    domanda = ("Non chiedo la proprietà del vialetto: il vicino ci ha cambiato la serratura del cancello il 20/10/2026 "
               "e non possiamo più entrare con l'auto come facevamo da anni. Che cosa possiamo fare?")
    scelta = _scelta("pos_reintegrazione", "pos_manutenzione", fonte="proprietà esclusa: tutela del possesso")
    assert _esclusa(domanda, scelta) == "pretesa negata"
    assert _esclusa(domanda, _scelta("pos_reintegrazione", "pos_manutenzione")) == "pretesa negata"
    incerta(scelta)
    payload = _payload(domanda)
    assert payload["lex_harness"]["rule"] == "chiarimento_strumento" and "scelta" not in payload["lex_harness"]
    # Un istituto che il testo esclude («non sono stato licenziato»): stessa prudenza.
    assert _esclusa(APPELLO, _scelta("civ_appello", "civ_cassazione",
                                     fonte="istituto escluso: altri della stessa materia")) == "pretesa negata"


# ------------------------------------------------------------------------------------------- altri casi esclusi
def test_bozze_e_domande_di_solo_termine_restano_alla_scelta():
    scelta = _scelta("civ_appello", "civ_cassazione")
    bozza = APPELLO.replace("Che cosa possiamo fare contro la sentenza?", "Scrivimi l'atto di appello.")
    assert comprendi(bozza).tipo == "redazione"
    assert _esclusa(bozza, scelta) == "tipo di richiesta senza risposta pronta"
    termine = APPELLO.replace("Che cosa possiamo fare contro la sentenza?", "Entro quando scade il termine per impugnare?")
    assert comprendi(termine).tipo == "termine"
    assert _esclusa(termine, scelta) == "tipo di richiesta senza risposta pronta"


def test_scelte_di_riti_diversi_restano_alla_scelta():
    assert _esclusa(APPELLO, _scelta("civ_appello", "pen_appello")) == "scelte di riti diversi"


def test_senza_struttura_sicura_nessuna_risposta_pronta():
    # Le sole regole (indice dei vicini assente) non producono scelte della modalità S.
    assert _esclusa(APPELLO, Scelta(None, ("civ_appello", "civ_cassazione"), "regole")) != ""
    assert _esclusa(APPELLO, Scelta(None, ("civ_appello",), "vicini: gemelli")) == "le scelte non vengono dalla struttura sicura"


def test_se_la_prima_scelta_chiede_altri_dati_resta_la_scelta(incerta):
    # La competenza per valore senza l'importo chiede il dato: non è una risposta, quindi restano le scelte.
    domanda = ("Il mio cliente, un artigiano di Lecce, deve recuperare il compenso di alcuni lavori di ristrutturazione "
               "finiti a giugno e mai pagati dal committente, che abita a Brindisi: davanti a quale giudice andiamo?")
    incerta(_scelta("competenza_pagamento", "decreto_ingiuntivo", fonte="vicini", motivo="più strumenti vicini"))
    payload = _payload(domanda)
    dettaglio = payload["lex_harness"]
    assert dettaglio["rule"] == "chiarimento_strumento" and "scelta" not in dettaglio
    assert dettaglio["registro"]["risposta_pronta_esclusa"]


def test_le_scelte_senza_risposta_pronta_sono_comunque_pulsanti(incerta):
    domanda = ("Mi hanno notificato un decreto ingiuntivo di 5.000 euro per fatture che ho già pagato con bonifico nel "
               "2025: che cosa posso fare contro la società fornitrice?")
    incerta(_scelta("decreto_ingiuntivo", "opposizione_decreto_ingiuntivo"))
    payload = _payload(domanda)
    blocco = _azioni(payload)
    assert blocco["title"] == "Scegli lo strumento" and len(blocco["items"]) == 2 and "placement" not in blocco
    assert [v["prompt"] for v in blocco["items"]] == payload["lex_harness"]["choices"]
    assert all(v["prompt"].startswith(domanda + " (strumento: ") for v in blocco["items"])


def test_se_il_dubbio_e_il_lato_la_prima_scelta_deve_essere_del_lato_scritto():
    # Il conduttore ha ricevuto l'intimazione: una prima scelta che non è lo strumento di chi subisce non si prepara.
    domanda = ("Il padrone di casa mi ha notificato un'intimazione di licenza per finita locazione, ma il contratto non "
               "è scaduto. Cosa posso fare all'udienza?")
    lato = "chi agisce o chi subisce (sfratto): il rimedio cambia con la parte assistita"
    assert _esclusa(domanda, _scelta("loc_disdetta", "opposizione_convalida", motivo=lato)) == "lato non scritto"
    assert _esclusa(domanda, _scelta("opposizione_convalida", "sanatoria_morosita", motivo=lato)) == ""


def test_solo_la_modalita_s_prepara_la_risposta(monkeypatch):
    # Le altre varianti del riconoscimento non hanno la struttura «prima il lato»: restano alla scelta.
    scelta = _scelta("civ_appello", "civ_cassazione")
    assert _esclusa(APPELLO, scelta) == ""
    monkeypatch.setenv("LEX_RICONOSCIMENTO", "C")
    assert _esclusa(APPELLO, scelta) == "le scelte non vengono dalla struttura sicura"


# ------------------------------------------------------- correzioni dal banco degli errori pericolosi con l'indice
def test_il_nome_dello_strumento_puo_contenere_una_parentesi():
    from lex.harness.significato import strumento_indicato

    assert strumento_indicato("Come li salvo? (strumento: opposizione di terzo all'esecuzione (art. 619))") == "es_opposizione_terzo"
    assert strumento_indicato("Posso pagare a rate? (strumento: conversione del pignoramento (art. 495))") == "es_conversione_pignoramento"
    assert strumento_indicato("Che fare? (strumento: appello civile)") == "civ_appello"


def test_lo_strumento_del_lato_scritto_fra_le_alternative_ferma_la_risposta_pronta():
    domanda = ("Amministro un condominio a Padova e ho ricevuto la citazione di una condomina che contesta la ripartizione "
               "delle spese del 12/10/2026. Cosa faccio?")
    confondibili = "strumenti che gli esempi indicano come facili da confondere"
    assert _esclusa(domanda, _scelta("lite_condominio", "difesa_condominio", motivo=confondibili)) == "lato non scritto"
    assert _esclusa(domanda, _scelta("difesa_condominio", "lite_condominio", motivo=confondibili)) == ""


def test_se_il_dubbio_e_il_lato_di_una_famiglia_la_prima_scelta_deve_essere_di_quella_famiglia():
    domanda = ("Assisto la proprietaria di un monolocale: la ex conduttrice le ha mandato una diffida per riavere le somme "
               "pagate oltre il canone registrato, ha lasciato l'immobile il 30/04/2026.")
    lato = "chi agisce o chi subisce (canone): il rimedio cambia con la parte assistita"
    assert _esclusa(domanda, _scelta("sfratto_finita_locazione", "causa_locazione", motivo=lato)) == "lato non scritto"
    assert _esclusa(domanda, _scelta("locatore_canone_nero", "sfratto_finita_locazione", motivo=lato)) == ""


def test_fra_le_scelte_lo_strumento_del_lato_scritto_e_il_primo():
    from lex.harness.fattispecie import REGOLE
    from lex.harness.riconoscimento import _prima_lo_strumento_del_lato_scritto

    domanda = ("Il padrone di casa mi ha notificato un'intimazione di licenza per finita locazione, ma il contratto non "
               "è scaduto. Cosa posso fare all'udienza?")
    c, f = comprendi(domanda), leggi_fatti(normalizza_richiesta(domanda))
    punteggi = [(regola, regola[1](c, f)) for regola in REGOLE]
    ordinata = _prima_lo_strumento_del_lato_scritto(_scelta("loc_disdetta", "opposizione_convalida"), c, f, punteggi, frozenset())
    assert ordinata.precisazione == ("opposizione_convalida", "loc_disdetta") and ordinata.regola is None
    # Non decide e non tocca una scelta già ordinata o una decisione.
    gia = _scelta("opposizione_convalida", "loc_disdetta")
    assert _prima_lo_strumento_del_lato_scritto(gia, c, f, punteggi, frozenset()) is gia


def test_la_citazione_notificata_al_cliente_non_apre_la_risposta_dell_attore(incerta):
    domanda = ("Atto di citazione notificato alla mia cliente da un'impresa di pulizie che chiede 12.000 euro: prima "
               "udienza a giugno. Che cosa devo depositare e quando?")
    assert _esclusa(domanda, _scelta("civ_citazione", "comparsa_risposta")) == "lato opposto"
    assert _esclusa(domanda, _scelta("comparsa_risposta", "civ_citazione")) != "lato opposto"


def test_se_le_regole_riconoscono_un_altro_strumento_restano_le_scelte():
    # Sinistro stradale: le regole riconoscono la competenza per la domanda di pagamento; una prima scelta diversa
    # (vicini e regole in disaccordo) non diventa risposta pronta.
    domanda = ("Risarcimento dei danni da incidente stradale per 22.000 euro: quale giudice è competente e quale "
               "condizione di procedibilità serve?")
    disaccordo = _scelta("negoziazione_obbligatoria", "competenza_pagamento", fonte="vicini: disaccordo con le regole",
                         motivo="i vicini e le regole indicano strumenti diversi")
    assert _esclusa(domanda, disaccordo) == "le regole riconoscono un altro strumento"
