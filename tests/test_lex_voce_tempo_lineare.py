"""CodeQL 21/12/2026: le trasformazioni della voce di Lex non rallentano su testi pieni di spazi, cifre o parentesi."""
from __future__ import annotations

import time

from web.services import lex_voce_naturale as voce
from web.services.lex_segretaria_documenti import voce_documenti


def _durata(funzione, testo: str) -> float:
    inizio = time.monotonic()
    funzione(testo)
    return time.monotonic() - inizio


def _lineare(funzione, testo_di, quanti: int) -> None:
    """Il tempo cresce in proporzione al testo: quattro volte il testo, al più otto volte il tempo (più 0,1 s di rumore).

    Una crescita quadratica (il difetto da fermare) moltiplica il tempo per sedici e fallisce su qualunque macchina; un
    limite fisso in secondi dipendeva invece dalla velocità della macchina e dalla misura della copertura (23/12/2026:
    pronuncia, lineare ma lenta, superava 1 s solo su GitHub).
    """
    funzione("x")  # la preparazione delle espressioni alla prima chiamata è un costo fisso, non dipende dal testo
    breve = min(_durata(funzione, testo_di(quanti // 4)) for _ in range(2))
    lungo = _durata(funzione, testo_di(quanti))
    assert lungo <= 8 * breve + 0.1, f"{getattr(funzione, '__name__', funzione)}: {breve:.3f} s -> {lungo:.3f} s"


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
    _lineare(voce.senza_ripetizioni, lambda n: "Fine." + "\t" * n + "x", 30000)
    _lineare(lambda t: voce._segno_tra_spazi(t, "/", " o "), lambda n: "a" + "\t" * n + "b", 30000)
    _lineare(voce.importi_parlati, lambda n: "0" * n, 30000)
    _lineare(voce.testo_pulito, lambda n: "[" * n, 30000)
    _lineare(voce.testo_pulito, lambda n: "[](" * n, 10000)
    _lineare(voce._un_solo_elemento, lambda n: " ha un " * n + ".", 10000)
    _lineare(voce_documenti, lambda n: "atto.pdf" + "\t" * n + "caricamento:", 30000)


def test_intestazioni_codici_e_percentuali_non_rallentano():
    from lex.voce_giuridica.pronuncia import pronuncia as pronuncia_parlata

    _lineare(voce.lex_parlato, lambda n: "\n\t" * n + "x", 15000)
    _lineare(voce.lex_parlato, lambda n: "Testo (" + "(art." * n + ")", 8000)
    _lineare(pronuncia_parlata, lambda n: "iban" + "\t" * n, 30000)
    _lineare(pronuncia_parlata, lambda n: "p.i." + "\t" * n, 30000)
    _lineare(pronuncia_parlata, lambda n: "0" * n, 30000)
    assert "per cento" in pronuncia_parlata("tasso del 12,5%")


def test_numeri_lunghissimi_email_e_serie_senza_spazi():
    from lex.voce_giuridica.pronuncia import pronuncia as pronuncia_parlata

    # Un numero di migliaia di cifre si legge cifra per cifra, senza errore (int() rifiuta oltre 4300 cifre).
    assert pronuncia_parlata("€ " + "1" * 5000)
    assert pronuncia_parlata("1" * 5000 + "%")
    assert "chiocciola" in pronuncia_parlata("Scrivere a mario.rossi@studio-legale.it entro oggi.")
    assert "trattino basso" in voce.dettagli_parlati("Mail: avv_bianchi@pec.it.")
    for unita in ("1-", "c.", "1.", "p.i.", "aaaaa@"):
        _lineare(pronuncia_parlata, lambda n, u=unita: "Il " + u * n, 40000 // len(unita))
        _lineare(voce.lex_parlato, lambda n, u=unita: "Il " + u * n, 40000 // len(unita))


def test_codici_dopo_molti_spazi_restano_lineari():
    # 23/12/2026: «\s*\[» ripartiva da ogni spazio di una lunga serie (30.000 spazi: 0,8 s sul PC, oltre 1 s su GitHub;
    # 120.000: 13 s). Con l'inizio solo sul primo spazio della serie il tempo cresce in modo lineare.
    _lineare(voce_documenti, lambda n: "atto.pdf" + "\t" * n + "caricamento:", 120000)
    _lineare(voce_documenti, lambda n: "Ricorso" + " " * n + "[RefID_12]", 120000)
    assert voce_documenti("Ricorso.pdf   [RefID_ab12] e Atto [Notifica_ID:9]") == "Ricorso e Atto"


def test_riferimenti_finali_della_bozza_dopo_molti_spazi_restano_lineari():
    from lex.harness.scrittura_segnaposto import _RIF_FINALI

    # 23/12/2026: con «.search» il vecchio «\s*\(» ripartiva da ogni spazio (40.000 spazi: 1,4 s).
    assert _RIF_FINALI.search("Testo" + " " * 120000 + "x") is None
    _lineare(_RIF_FINALI.search, lambda n: "Testo" + " " * n + "x", 120000)
    assert _RIF_FINALI.search("Il danno va risarcito (art. 2043 c.c.).").start() == len("Il danno va risarcito")
