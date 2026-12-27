"""Le domande di diritto più comuni trovano la loro voce, con le parole della norma in vigore (26/12/2026).

``lex/harness/dati/domande_comuni.jsonl`` raccoglie le domande dette come al telefono, con la voce giusta: lo stesso file
serve all'indice delle proposte per significato, così ciò che Lex propone è ciò che qui è verificato.
"""
from __future__ import annotations

import collections

import pytest

from lex.harness import rispondi, voce_istituto, voci_vicine
from lex.harness.fattispecie.materia_base import NOMI, SCHEDE, scheda_di_base
from lex.harness.fattispecie.materia_domande_frequenti import domanda_frequente
from lex.harness import norme
from lex.harness.norme import NORME, contiene
from tests.lex_materie_casi import equivale

COMUNI = voci_vicine.domande_comuni()


def _regola(domanda: str) -> str | None:
    return scheda_di_base(domanda) or voce_istituto.regola_chiesta(domanda)


def test_tante_domande_e_nessuna_ripetuta():
    assert len(COMUNI) >= 700
    assert max(collections.Counter(d for d, _ in COMUNI).values()) == 1


def test_ogni_domanda_comune_trova_la_sua_voce():
    sbagliate = [(d, r, trovata) for d, r in COMUNI if (trovata := _regola(d)) and not equivale(trovata, r)]
    assert not sbagliate, sbagliate[:10]
    senza = [d for d, _ in COMUNI if _regola(d) is None]
    # Le altre le riconoscono gli strumenti specifici, con i loro segnali: devono restare poche.
    assert len(senza) <= 0.2 * len(COMUNI), len(senza)


def test_ogni_domanda_con_una_voce_va_alla_legge_e_non_allo_studio():
    allo_studio = [d for d, _ in COMUNI if _regola(d) and not domanda_frequente(d)]
    assert not allo_studio, allo_studio[:10]


def test_identificativi_e_nomi_senza_doppioni():
    assert max(collections.Counter(s.regola for s in SCHEDE).values()) == 1
    nomi = collections.Counter(n.lower() for n in NOMI.values())
    assert not [n for n, quante in nomi.items() if quante > 1]


def test_ogni_frase_delle_voci_poggia_su_una_norma_in_vigore():
    errori = []
    for scheda in SCHEDE:
        for punto in (*scheda.conclusione, *scheda.inquadramento):
            if not punto.rif:
                errori.append((scheda.regola, "senza norma", punto.testo[:60]))
            errori += [(scheda.regola, r.chiave, r.ancora[:60]) for r in punto.rif
                       if r.chiave not in NORME or not contiene(r.chiave, r.ancora) or not norme.testo_norma(r.chiave).vigente]
    assert not errori, errori[:10]


@pytest.mark.parametrize("frase", [
    "Apri la pratica di successione", "Mostrami le sentenze sulla caparra", "Trova il fascicolo dello sfratto",
    "Mandami la PEC del tribunale", "Quali udienze ho domani?",
])
def test_i_lavori_dello_studio_non_sono_domande_di_diritto(frase):
    assert scheda_di_base(frase) is None


@pytest.mark.parametrize("frase", [
    "Mi hanno notificato la citazione il 10/11/2026 per l'udienza del 20/03/2027",
    "Il mio cliente deve avere 12.000 euro da un fornitore che non paga",
])
def test_un_caso_con_date_e_importi_resta_agli_strumenti_specifici(frase):
    trovata = scheda_di_base(frase)
    assert trovata is None or not trovata.startswith("v"), trovata


@pytest.mark.parametrize("domanda,parole", [
    ("Quanto tempo ha l'ospedale per darmi la cartella clinica?", ("sette giorni", "trenta")),
    ("Ho ricevuto una citazione, entro quando devo costituirmi?", ("settanta giorni", "comparsa")),
    ("Cosa succede se non pago una multa penale?", ("semilibertà", "detenzione domiciliare")),
    ("Quando si può andare in pensione anticipata?", ("quarantadue anni e dieci mesi", "tre mesi")),
    ("Il corriere ha perso il mio pacco", ("negozio", "otto giorni")),
    ("Che cos'è un contratto a progetto?", ("2015",)),
    ("Mi hanno sospeso il reddito di cittadinanza", ("assegno di inclusione",)),
    ("Mia moglie è scappata con i bambini in Germania", ("Aja", "autorità centrale")),
    ("Che cos'è l'invalidità civile?", ("settantaquattro per cento",)),
])
def test_la_risposta_dice_la_sostanza(domanda, parole):
    r = rispondi(domanda)
    assert r is not None and r.norme_verificate and not r.citazioni_non_verificate
    for parola in parole:
        assert parola in r.testo, (parola, r.testo[:900])


@pytest.mark.parametrize("domanda, attesa", [
    # Il Fisco segue regole sue: la risposta non è quella dei creditori privati.
    ("L'Agenzia della riscossione può pignorare la prima casa?", "ese_prima_casa"),
    ("Agenzia delle Entrate Riscossione può pignorarmi la casa?", "ese_prima_casa"),
    ("Equitalia può prendermi la casa?", "ese_prima_casa"),
    # Il segnale vale solo dall'inizio di una parola («vas» in «evasione», «oppo» in «troppo», «garanzia» da sola).
    ("Quando scatta il carcere per evasione fiscale?", "vr_reati_tributari"),
    ("La multa è arrivata troppo tardi", "cds_verbale_tardivo"),
    ("Mi è arrivata un'informazione di garanzia", "pen_avviso_garanzia"),
    ("Il debitore ha intestato tutto alla moglie", "obb_revocatoria"),
])
def test_domande_che_prendevano_la_voce_sbagliata(domanda, attesa):
    assert scheda_di_base(domanda) == attesa


def test_il_creditore_che_chiede_come_pignorare_un_ente_resta_all_esecuzione_contro_la_pa():
    assert rispondi("Il Comune non paga la sentenza: posso pignorare il conto?").regola == "esecuzione_contro_pa"
