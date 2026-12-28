"""Testi costruiti per rallentare la lettura a voce (CodeQL py/polynomial-redos, 27/12/2026): il tempo resta breve."""
import time

import pytest

from lex.voce_giuridica import latino_sentito, parti
from web.services import lex_voce_lei, lex_voce_naturale, lex_voce_nomi

LUNGO = 60_000


def _svelta(funzione, testo):
    inizio = time.perf_counter()
    esito = funzione(testo)
    assert time.perf_counter() - inizio < 3
    return esito


@pytest.mark.parametrize("testo", ["a" + "\t" * LUNGO, "+ 1" + "/ " * LUNGO, "Rossi" + " " * LUNGO + "c", "/\t" * LUNGO])
def test_parti_con_spazi_senza_fine(testo):
    _svelta(parti.leggi_parti, testo)


@pytest.mark.parametrize("testo", ["a Milano " * (LUNGO // 9), "in " + " " * LUNGO + "Roma", "a " + "Bari e " * (LUNGO // 7)])
def test_tanti_luoghi_di_fila(testo):
    assert _svelta(lex_voce_nomi.nome_detto, testo) is False


def test_virgolette_aperte_senza_fine():
    _svelta(lex_voce_lei.del_lei, "«" * LUNGO)
    assert "«Tu paghi»" in lex_voce_lei.del_lei("Nella lettera c'è scritto «Tu paghi» e basta.")


def test_elenco_di_indirizzi_senza_fine():
    _svelta(lex_voce_naturale._senza_voci_con_indirizzo, "-" + "http://" * LUNGO)
    testo = "Il termine è di trenta giorni.\n- Normattiva: https://www.normattiva.it/x\n- Porta la sentenza."
    assert lex_voce_naturale._senza_voci_con_indirizzo(testo) == "Il termine è di trenta giorni.\n\n- Porta la sentenza."


def test_significato_chiesto_con_testo_lungo():
    _svelta(latino_sentito.significato_chiesto, "e " * LUNGO + "che cosa significa?")


def test_pragma_tradotto_con_testo_lungo():
    from pct import storage_postgres

    class Archivio:
        def table_columns(self, tabella):
            return ["id", tabella]

    connessione = object.__new__(storage_postgres.PostgresCompatConnection)
    connessione._backend = Archivio()
    _svelta(connessione._handle_pragma, "pragma\ttable_info((" * LUNGO)
    righe = connessione._handle_pragma("PRAGMA table_info('fascicoli')").fetchall()
    assert [r["name"] for r in righe] == ["id", "fascicoli"]
