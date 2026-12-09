"""Serie di controllo su importi, date e durate (07/12/2026): un valore si lega a una grandezza solo con un segnale scritto.

Famiglia di errori del banco indipendente («collegamento errato o mancante di date e importi»): «non paga da quattro
mesi, sono 3.200 euro» letto come canone mensile dava 12.800 euro di canoni scaduti. Regole provate qui:
- canone (periodico) solo con «al mese», «mensile», «di canone», «a rata», «N canoni da…»; totale solo con «sono», «in
  tutto», «complessivi», «totale», «arretrati di», «debito di»; senza segnale l'importo non si moltiplica: Lex chiede;
- i mesi di morosità sono quelli legati al mancato pagamento, non la durata del contratto;
- una somma di interessi non è il capitale; le parole di un'altra proposizione non qualificano l'importo;
- fra più importi non qualificati non si sceglie il primo né il più alto; fra più date della frase vale quella scritta
  accanto all'evento.
Frasi scritte per queste prove; nessuna viene dai banchi del valutatore.
"""
from __future__ import annotations

from datetime import date

import pytest

from lex.harness import rispondi
from lex.harness.fatti import leggi_fatti
from lex.harness.fattispecie.locazione import mesi_di_morosita
from lex.harness.fattispecie.strumenti import data_di, importo_di
from lex.harness.norme import ISTANTANEA, piano

SFRATTO = " (strumento: sfratto per morosità)"

# ----------------------------------------------------------------------------------- canone, rata, totale: la misura
MISURA = [
    ("Il conduttore non paga da quattro mesi, sono 3.200 euro.", 3200, "totale"),
    ("Il conduttore non paga da quattro mesi il canone di 800 euro al mese.", 800, "periodico"),
    ("Canone mensile di 650 euro, tre mensilità non pagate.", 650, "periodico"),
    ("L'inquilino deve 2.400 euro in tutto per tre mesi di affitto.", 2400, "totale"),
    ("La morosità complessiva è di 5.000 euro.", 5000, "totale"),
    ("Chiediamo i canoni arretrati per un totale di 1.950 euro.", 1950, "totale"),
    ("Il conduttore paga 700 euro mensili per il bilocale.", 700, "periodico"),
    ("Quattro canoni non pagati da 550 euro.", 550, "periodico"),
    ("Tre rate scadute da 300 euro non sono state versate.", 300, "periodico"),
    ("La rata di 450 euro di marzo non è stata pagata.", 450, "periodico"),
    ("Il finanziamento prevede 500 euro a rata.", 500, "periodico"),
    ("Paga 1.200 euro l'anno di spese condominiali.", 1200, "periodico"),
    ("Ha arretrati di 4.200 euro verso il locatore.", 4200, "totale"),
    ("Ha un debito di 7.500 euro con la finanziaria.", 7500, "totale"),
    ("Sono 800 euro al mese, da gennaio non versati.", 800, "periodico"),
    ("Restano da pagare 6.000 euro complessivi.", 6000, "totale"),
    ("Il conduttore versa 900 euro di canone e nient'altro.", 900, "periodico"),
    # senza segnale: né canone né totale
    ("Il conduttore non paga da quattro mesi, 3.200 euro.", 3200, ""),
    ("Il cliente mi parla di 9.000 euro per una fornitura.", 9000, ""),
    ("Il conduttore non paga da tre mesi: 2.100 euro.", 2100, ""),
]


@pytest.mark.parametrize(("testo", "valore", "misura"), MISURA)
def test_la_misura_dell_importo_viene_solo_dal_segnale_scritto(testo, valore, misura):
    importi = leggi_fatti(testo).importi
    assert [(i.valore, i.misura) for i in importi] == [(float(valore), misura)]


# ------------------------------------------------------------------------------------------------------- interessi
def test_gli_interessi_non_sono_il_capitale():
    f = leggi_fatti("Il debitore deve un capitale di 10.000 euro oltre a 450 euro di interessi.")
    assert [(i.valore, i.qualifica) for i in f.importi][1] == (450.0, "interessi")
    assert f.importi[0].qualifica != "interessi"
    assert leggi_fatti("Sono maturati interessi moratori pari a 380 euro.").importi[0].qualifica == "interessi"
    # «oltre interessi» dopo il capitale non trasforma il capitale in interessi
    assert leggi_fatti("Il credito è di 10.000 euro oltre interessi e spese.").importi[0].qualifica == "credito"
    assert f.importo_certo("credito").valore == 10000.0
    # Una somma di soli interessi non diventa il credito né il prezzo quando manca il capitale.
    soli = leggi_fatti("Sono maturati interessi moratori pari a 380 euro.")
    assert soli.importo_certo("credito") is None and soli.importo_certo("prezzo") is None
    assert soli.importo_certo("interessi").valore == 380.0


def test_le_parole_di_un_altra_proposizione_non_qualificano_l_importo():
    f = leggi_fatti("La controparte dichiara un reddito di 75.000 euro; la fattura non pagata è di 9.000 euro.")
    assert [i.qualifica for i in f.importi] == ["altro", "credito"]
    assert f.importo_certo("credito").valore == 9000.0


# ---------------------------------------------------------------------- fra più importi non si sceglie «il primo»
def test_fra_piu_importi_non_qualificati_il_dato_resta_da_completare():
    f = leggi_fatti("Il convenuto guadagna 2.000 euro e ha comprato un'auto da 15.000 euro.")
    assert f.importo_certo("credito") is None and f.importo_certo("prezzo") is None
    unico = leggi_fatti("Il cliente parla di 4.000 euro.")
    assert unico.importo_certo("credito").valore == 4000.0
    ripetuto = leggi_fatti("Chiede 4.000 euro. I 4.000 euro risultano dai messaggi.")
    assert ripetuto.importo_certo("credito").valore == 4000.0


# ------------------------------------------------------------------------------------------ durate: mesi di morosità
@pytest.mark.parametrize(("testo", "mesi"), [
    ("il conduttore non paga da quattro mesi", 4),
    ("non paga il canone da 5 mesi", 5),
    ("e moroso da cinque mesi", 5),
    ("due mensilita non versate", 2),
    ("tre canoni arretrati", 3),
    ("3 mesi di affitto non pagati", 3),
    ("sei mesi arretrati", 6),
    # durate di altro: non sono la morosità
    ("il contratto dura da 24 mesi e scade fra 6 mesi", None),
    ("abita li da dieci mesi con la famiglia", None),
    ("la disdetta va data sei mesi prima della scadenza", None),
])
def test_i_mesi_di_morosita_sono_solo_quelli_legati_al_mancato_pagamento(testo, mesi):
    assert mesi_di_morosita(piano(testo)) == mesi


# ---------------------------------------------------------------------------- date e importi accanto al loro evento
def test_fra_piu_date_della_frase_vale_quella_scritta_accanto_all_evento():
    f = leggi_fatti("Il decreto ingiuntivo, emesso il 05/10/2026, è stato notificato il 20/10/2026 al debitore.")
    assert data_di(f, r"notificat") == date(2026, 10, 20)
    assert data_di(f, r"emess") == date(2026, 10, 5)
    una = leggi_fatti("La sentenza è stata notificata il 02/11/2026.")
    assert data_di(una, r"notificat") == date(2026, 11, 2)
    f = leggi_fatti("Il contratto del 10/01/2020 è stato disdettato con raccomandata ricevuta il 15/06/2026.")
    assert data_di(f, r"ricevut") == date(2026, 6, 15) and data_di(f, r"contratto") == date(2020, 1, 10)


def test_fra_piu_importi_della_frase_vale_quello_scritto_accanto_alla_parola():
    f = leggi_fatti("Il cliente ha versato 2.000 euro di acconto e restano 5.000 euro di saldo.")
    assert importo_di(f, r"saldo") == 5000.0 and importo_di(f, r"acconto") == 2000.0


# ------------------------------------------------------------------------------- lo sfratto: totale, canone, domanda
pytestmark_norme = pytest.mark.skipif(not ISTANTANEA.is_file(), reason="istantanea delle norme non generata")


@pytestmark_norme
def test_sfratto_totale_dichiarato_non_si_moltiplica():
    r = rispondi("Il mio inquilino non paga il canone da quattro mesi, sono 3.200 euro, e il contratto ad uso abitativo "
                 "scade tra un anno: come lo mando via e recupero i soldi?" + SFRATTO)
    assert r.regola == "sfratto_morosita"
    assert "€ 3.200 in tutto" in r.testo and "12.800" not in r.testo


@pytestmark_norme
def test_sfratto_canone_mensile_per_i_mesi_non_pagati():
    r = rispondi("Il mio inquilino non paga da quattro mesi il canone di 800 euro al mese per l'appartamento ad uso "
                 "abitativo: come lo mando via?" + SFRATTO)
    assert r.regola == "sfratto_morosita" and "Canoni scaduti: € 3.200 (4 mensilità da € 800)" in r.testo


@pytestmark_norme
def test_sfratto_la_durata_del_contratto_non_e_la_morosita():
    r = rispondi("Contratto ad uso abitativo che scade fra dodici mesi; il conduttore non paga da tre mesi il canone di "
                 "700 euro al mese: come procedo?" + SFRATTO)
    assert "Canoni scaduti: € 2.100 (3 mensilità da € 700)" in r.testo and "8.400" not in r.testo


@pytestmark_norme
@pytest.mark.parametrize("domanda", [
    "Il mio inquilino non paga il canone da quattro mesi, 3.200 euro, uso abitativo: come lo mando via?",
    "Il conduttore dell'appartamento ad uso abitativo non paga da tre mesi: 2.100 euro. Come lo sfratto?",
])
def test_sfratto_senza_segnale_chiede_se_e_canone_o_totale(domanda):
    r = rispondi(domanda + SFRATTO)
    assert r.regola == "chiarimento_dati" and r.tipo == "chiarimento"
    assert "canone mensile oppure il totale" in r.testo and r.registro["dato_incerto"]
    assert "Canoni scaduti" not in r.testo


@pytestmark_norme
def test_la_procedibilita_non_chiede_l_importo():
    # La mediazione non dipende dal valore: un importo senza segnale non ferma la risposta sulla procedibilità.
    r = rispondi("Per la morosità del conduttore di un bilocale a Genova (quattro canoni non pagati, 2.200 euro) serve il "
                 "tentativo obbligatorio di conciliazione davanti a un organismo prima di andare dal giudice? "
                 "(strumento: procedibilità dello sfratto)", oggi=date(2026, 11, 23))
    assert r is not None and r.regola == "procedibilita_locazione" and "8.800" not in r.testo
