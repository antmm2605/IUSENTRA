"""Domande di base dette a voce (terzo giro del 26/12/2026): lavoro, contratti, eredità senza figli e penale."""
from __future__ import annotations

import pytest

from tests.lex_materie_casi import controlla, risposta

CASI = [
    ("Posso licenziare un dipendente senza preavviso?", "lav_licenziare_dipendente"),
    ("Come faccio a licenziare un operaio?", "lav_licenziare_dipendente"),
    ("Un contratto verbale è valido?", "con_forma_verbale"),
    ("Il contratto fatto a voce vale?", "con_forma_verbale"),
    ("Quante ferie spettano a un lavoratore?", "lav_ferie"),
    ("Le ferie non godute si possono farsele pagare?", "lav_ferie"),
    ("Cosa rischia chi guida ubriaco?", "pen_guida_ebbrezza"),
    ("Mi hanno fermato in macchina con un tasso alcolemico di 1,2: che succede?", "pen_guida_ebbrezza"),
    ("La polizia può perquisire casa mia senza mandato?", "pen_perquisizione"),
    ("Si può impugnare una transazione?", "con_impugnare_transazione"),
    ("Che differenza c'è tra querela e denuncia?", "pen_querela_o_denuncia"),
    ("Chi eredita se non ci sono figli?", "suc_senza_figli"),
    ("Mio zio è morto senza figli, a chi va la casa?", "suc_senza_figli"),
    ("Ho firmato una caparra e il venditore si è tirato indietro, che faccio?", "caparra_confirmatoria"),
    ("Come si revoca un amministratore di condominio?", "dr_revoca_amministratore"),
    ("Quando un contratto è nullo?", "con_nullita"),
    ("Ad agosto i termini sono sospesi?", "proc_sospensione_feriale"),
    ("Come si calcola il termine di trenta giorni se cade di domenica?", "proc_computo_termini"),
    ("Se un termine scade di sabato che succede?", "proc_computo_termini"),
]


@pytest.mark.parametrize("frase,regola", CASI)
def test_domanda_di_base(frase, regola):
    controlla(frase, regola)


@pytest.mark.parametrize("frase,parole", [
    ("Posso licenziare un dipendente senza preavviso?", ("giusta causa", "giustificato motivo", "per iscritto", "contestargli")),
    ("Un contratto verbale è valido?", ("accordo delle parti", "casa", "nullo")),
    ("Quante ferie spettano a un lavoratore?", ("quattro settimane", "diciotto mesi")),
    ("Cosa rischia chi guida ubriaco?", ("543", "arresto", "confiscato", "raddoppiano")),
    ("La polizia può perquisire casa mia senza mandato?", ("flagranza", "decreto", "sette")),
    ("Si può impugnare una transazione?", ("errore di diritto", "infondata")),
    ("Che differenza c'è tra querela e denuncia?", ("persona offesa", "tre mesi", "ufficio")),
    ("Chi eredita se non ci sono figli?", ("due terzi", "fratelli")),
    ("Ad agosto i termini sono sospesi?", ("31 agosto", "lavoro", "sfratti")),
    ("Come si calcola il termine di trenta giorni se cade di domenica?", ("primo giorno non festivo", "sabato")),
])
def test_la_risposta_contiene_la_sostanza(frase, parole):
    testo = risposta(frase).testo
    for parola in parole:
        assert parola in testo, (parola, testo[:1500])


@pytest.mark.parametrize("frase,mai", [
    ("Posso licenziare un dipendente in malattia?", "lav_licenziare_dipendente"),
    ("Mi hanno licenziato senza preavviso il 10/11/2026, che faccio?", "lav_licenziare_dipendente"),
    ("Mi hanno notificato il verbale di assemblea con il contratto di appalto", "con_forma_verbale"),
    ("Come si divide l'eredità tra moglie e due figli?", "suc_senza_figli"),
    ("Ho ricevuto un decreto penale per guida in stato di ebbrezza", "pen_guida_ebbrezza"),
    ("Voglio ritirare la querela che ho fatto", "pen_querela_o_denuncia"),
])
def test_non_prende_le_domande_vicine(frase, mai):
    r = risposta(frase)
    assert r is None or r.regola != mai, r.regola


@pytest.mark.parametrize("frase,candidati,attesa", [
    ("Ho firmato una caparra e il venditore si è tirato indietro, che faccio?",
     ["caparra_confirmatoria", "con_esecuzione_2932", "cons_recesso"], "caparra_confirmatoria"),
    ("Come si revoca un amministratore di condominio?", ["dr_revoca_amministratore", "lite_condominio"],
     "dr_revoca_amministratore"),
])
def test_il_nome_comune_scioglie_il_dubbio(frase, candidati, attesa):
    from lex.harness.nomi_espliciti import scelta_dal_nome

    assert scelta_dal_nome(candidati, frase) == attesa


def test_quando_un_contratto_e_nullo_risponde_anche_con_i_vicini(monkeypatch):
    """Con l'indice dei vicini «Quando un contratto è nullo?» chiedeva «nullità o recesso?» (26/12/2026)."""
    from lex.harness.nomi_espliciti import domanda_sull_istituto

    assert domanda_sull_istituto("Quando un contratto è nullo?")
    assert domanda_sull_istituto("Spiegami il rinvio pregiudiziale")
    assert not domanda_sull_istituto("Messa alla prova.")
    assert not domanda_sull_istituto("Ho firmato un contratto nullo, che faccio?")


def test_l_eredita_senza_figli_e_nominata_da_sola():
    from lex.harness.nomi_espliciti import scelta_dal_nome

    assert scelta_dal_nome(["suc_senza_figli", "suc_rinuncia_eredita", "suc_divisione"],
                           "Chi eredita se non ci sono figli?") == "suc_senza_figli"


def test_la_caparra_senza_importo_da_la_regola_e_non_un_modulo_vuoto():
    testo = risposta("Ho firmato una caparra e il venditore si è tirato indietro, che faccio?").testo
    assert "il doppio della caparra" in testo and "[" not in testo.split("**Norme applicate**")[0]
    assert "l'esecuzione" in testo and "importo della caparra" in testo


@pytest.mark.parametrize("frase", ["Quando serve la mediazione obbligatoria?", "Quando è obbligatoria la mediazione?",
                                   "Per quali cause serve la mediazione?"])
def test_la_mediazione_in_generale_elenca_le_materie(frase):
    r = risposta(frase)
    assert r.regola in ("mediazione_obbligatoria", "vg_mediazione")
    for parola in ("condominio", "locazione", "primo incontro", "decreto ingiuntivo"):
        assert parola in r.testo, (parola, r.testo[:1500])
    assert "non è stata riconosciuta" not in r.testo


def test_la_mediazione_nello_sfratto_dice_che_prima_della_convalida_non_serve():
    testo = risposta("Quando serve la mediazione nello sfratto per morosità?").testo
    assert "Non serve prima" in testo and "convalida di uno sfratto" in testo
