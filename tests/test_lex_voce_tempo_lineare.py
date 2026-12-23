"""CodeQL 21/12/2026: le trasformazioni della voce di Lex non rallentano su testi pieni di spazi, cifre o parentesi."""
from __future__ import annotations

import time

from web.services import lex_voce_naturale as voce
from web.services.lex_segretaria_documenti import voce_documenti


def _veloce(funzione, testo: str) -> str:
    # Prima un testo breve: la preparazione delle espressioni alla prima chiamata è un costo fisso, non un rallentamento
    # dovuto al testo (sotto la misura della copertura su GitHub pesava da sola centinaia di millisecondi).
    funzione("x")
    inizio = time.monotonic()
    risultato = funzione(testo)
    assert time.monotonic() - inizio < 1.0, funzione.__name__
    return risultato


def test_i_risultati_restano_quelli_di_prima():
    assert voce._segno_tra_spazi("civile / penale e 1/2", "/", " o ") == "civile o penale e 1/2"
    assert voce._segno_tra_spazi("Rossi - Bianchi e 2025-12", "-", ", ") == "Rossi, Bianchi e 2025-12"
    assert voce.importi_parlati("pagati 118,50 euro e 10.000,00 euro") == "pagati 118 euro e 50 centesimi e 10.000 euro"
    assert voce._un_solo_elemento("Domani ha una scadenza aperta. Domenica 20 dicembre, deposito.") == \
        "Domani ha una scadenza aperta: domenica 20 dicembre, deposito."
    assert voce._un_solo_elemento("Domani ha una scadenza. Poi. Altro.") == "Domani ha una scadenza. Poi. Altro."
    assert voce.testo_pulito("vedi [la sentenza](https://example.org/a)").strip() == "vedi la sentenza"
    assert voce_documenti("Ricorso.pdf  caricamento: 12/12/2026") == "Ricorso, caricato 12/12/2026"


def test_testi_patologici_non_rallentano():
    molti_spazi = "a" + "\t" * 30000 + "b"
    _veloce(voce.senza_ripetizioni, "Fine." + "\t" * 30000 + "x")
    _veloce(lambda t: voce._segno_tra_spazi(t, "/", " o "), molti_spazi)
    _veloce(voce.importi_parlati, "0" * 30000)
    _veloce(voce.testo_pulito, "[" * 30000)
    _veloce(voce.testo_pulito, "[](" * 10000)
    _veloce(voce._un_solo_elemento, " ha un " * 10000 + ".")
    _veloce(voce_documenti, "atto.pdf" + "\t" * 30000 + "caricamento:")


def test_intestazioni_codici_e_percentuali_non_rallentano():
    from lex.voce_giuridica.pronuncia import pronuncia as pronuncia_parlata

    _veloce(voce.lex_parlato, "\n\t" * 15000 + "x")
    _veloce(voce.lex_parlato, "Testo (" + "(art." * 8000 + ")")
    _veloce(pronuncia_parlata, "iban" + "\t" * 30000)
    _veloce(pronuncia_parlata, "p.i." + "\t" * 30000)
    _veloce(pronuncia_parlata, "0" * 30000)
    assert "per cento" in pronuncia_parlata("tasso del 12,5%")


def test_numeri_lunghissimi_email_e_serie_senza_spazi():
    from lex.voce_giuridica.pronuncia import pronuncia as pronuncia_parlata

    # Un numero di migliaia di cifre si legge cifra per cifra, senza errore (int() rifiuta oltre 4300 cifre).
    assert pronuncia_parlata("€ " + "1" * 5000)
    assert pronuncia_parlata("1" * 5000 + "%")
    assert "chiocciola" in pronuncia_parlata("Scrivere a mario.rossi@studio-legale.it entro oggi.")
    assert "trattino basso" in voce.dettagli_parlati("Mail: avv_bianchi@pec.it.")
    for unita in ("1-", "c.", "1.", "p.i.", "aaaaa@"):
        _veloce(pronuncia_parlata, "Il " + unita * (40000 // len(unita)))
        _veloce(voce.lex_parlato, "Il " + unita * (40000 // len(unita)))


def test_codici_dopo_molti_spazi_restano_lineari():
    # 23/12/2026: «\s*\[» ripartiva da ogni spazio di una lunga serie (30.000 spazi: 0,8 s sul PC, oltre 1 s su GitHub;
    # 120.000: 13 s). Con l'inizio solo sul primo spazio della serie il tempo cresce in modo lineare.
    _veloce(voce_documenti, "atto.pdf" + "\t" * 120000 + "caricamento:")
    _veloce(voce_documenti, "Ricorso" + " " * 120000 + "[RefID_12]")
    assert voce_documenti("Ricorso.pdf   [RefID_ab12] e Atto [Notifica_ID:9]") == "Ricorso e Atto"



def test_riferimenti_finali_della_bozza_dopo_molti_spazi_restano_lineari():
    from lex.harness.scrittura_segnaposto import _RIF_FINALI

    # 23/12/2026: con «.search» il vecchio «\s*\(» ripartiva da ogni spazio (40.000 spazi: 1,4 s).
    inizio = time.monotonic()
    assert _RIF_FINALI.search("Testo" + " " * 120000 + "x") is None
    assert time.monotonic() - inizio < 1.0
    assert _RIF_FINALI.search("Il danno va risarcito (art. 2043 c.c.).").start() == len("Il danno va risarcito")
