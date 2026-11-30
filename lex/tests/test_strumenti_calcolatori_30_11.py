"""Scelta dei calcolatori aggiunti il 30/11/2026: Lex li usa con le parole dell'avvocato e non li confonde con i gemelli.

Gemelli dichiarati in ``lex/strumenti/usi_calcolatori.py``: impugnazione del licenziamento e impugnazioni delle
sentenze; deposito del ricorso e controricorso per cassazione; revocatoria e prescrizione; vizi e prescrizione;
occupazione e canone di locazione.
"""
from __future__ import annotations

import pytest

from lex.strumenti.calcolatori_mancanti import spiegazione_senza_termine, tipo_senza_calcolatore
from lex.strumenti.scelta import scegli
from lex.strumenti.scelta_calcoli import candidati_incerti


def _calcolo(domanda: str) -> str:
    calcoli = [c.parametri["strumento"] for c in scegli(domanda) if c.nome == "calcolo"]
    if calcoli:
        return calcoli[0]
    incerti = candidati_incerti(domanda)
    return "scelta:" + ",".join(incerti) if incerti else "-"


CASI = [
    ("impugnazione_licenziamento", "termine per impugnare il licenziamento comunicato il 10/10/2026"),
    ("impugnazione_licenziamento", "licenziato il 05/11/2026, quanto tempo ho per impugnare?"),
    ("impugnazione_licenziamento", "licenziamento illegittimo comunicato il 02/11/2026: entro quando impugnare?"),
    ("impugnazione_licenziamento", "il lavoratore licenziato ha impugnato il 20/11/2026, entro quando il ricorso?"),
    ("indennita_licenziamento", "licenziamento illegittimo, quanto spetta di indennità?"),
    # la sentenza sul licenziamento si appella con i termini delle impugnazioni
    ("impugnazioni", "sentenza del giudice del lavoro sul licenziamento, notificata il 10/09/2026: entro quando appello?"),
    ("revoca_dimissioni", "il lavoratore vuole revocare le dimissioni trasmesse il 20/11/2026"),
    ("revoca_dimissioni", "revoca delle dimissioni telematiche inviate il 25/11/2026"),
    ("deposito_ricorso_cassazione", "entro quando deposito il ricorso per cassazione notificato il 05/11/2026?"),
    ("controricorso_cassazione", "termine per il controricorso, ricorso notificato il 10/10/2026"),
    ("controricorso_cassazione", "controricorso entro quando? ricorso notificato il 03/07/2026"),
    ("impugnazioni", "sentenza notificata il 01/10/2026, termine per ricorso per cassazione?"),
    ("garanzia_vizi_vendita", "calcola la decadenza dell'azione di garanzia per vizi, consegna il 10/03/2026"),
    ("garanzia_vizi_vendita", "difetto di conformità sulla lavatrice consegnata il 05/05/2026: fino a quando il consumatore è tutelato?"),
    ("indennita_occupazione", "quanto spetta di indennità di occupazione per un immobile da 800 euro al mese?"),
    ("indennita_occupazione", "l'inquilino non ha rilasciato l'immobile dal 01/09/2026, canone 900 euro: quanto deve?"),
    ("canone_locazione", "aggiornamento istat del canone di 800 euro"),
    ("revocatoria_ordinaria", "entro quando va proposta l'azione revocatoria ordinaria? atto del 2022"),
    ("revocatoria_ordinaria", "azione revocatoria della donazione trascritta il 15/03/2022, è prescritta?"),
    ("prescrizione", "il credito del 2015 è prescritto?"),
    # la revocatoria fallimentare ha termini propri: mai la revocatoria ordinaria
    ("-", "il cliente ha subito una revocatoria fallimentare: termine?"),
]


@pytest.mark.parametrize(("atteso", "domanda"), CASI)
def test_scelta_dei_calcolatori_nuovi(atteso, domanda):
    assert _calcolo(domanda) == atteso, domanda


def test_la_querela_di_falso_si_spiega_senza_termine():
    domanda = "termine per la querela di falso contro il verbale del 10/06/2026?"
    assert tipo_senza_calcolatore(domanda) == "senza_termine"
    assert "art. 221" in spiegazione_senza_termine(domanda)
    assert _calcolo(domanda) == "-"


def test_l_appalto_privato_non_e_un_rito_amministrativo_ne_una_vendita():
    domanda = "entro quando denuncio i vizi dell'opera all'appaltatore? consegna dei lavori il 10/03/2026"
    assert _calcolo(domanda) == "-" and tipo_senza_calcolatore(domanda) == "mancante"
