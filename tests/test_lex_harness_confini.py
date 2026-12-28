"""Confini fra le voci di legge, voce dell'avvocato e porta d'ingresso della telefonata (27/12/2026).

Le voci brevi rispondono a chi racconta il proprio problema; gli strumenti completi all'avvocato che chiede il rimedio per un
cliente. ``dati/confini.txt`` dice con quali parole una voce breve deve lasciare il posto.
"""
from __future__ import annotations

import re

import pytest

from lex.ambito_domande import ordina_un_lavoro, questione_in_generale
from lex.harness import argomenti, rispondi, voce_avvocato
from lex.harness.comprensione import comprendi
from lex.harness.fattispecie import materia_base
from lex.harness.fattispecie.materia_base import confini, scheda_di_base
from lex.harness.fattispecie.materia_domande_frequenti import piu_completa
from lex.harness.fattispecie.materie import PAROLE_DOMANDA, SCHEDE
from lex.harness.norme import ISTANTANEA

pytestmark = pytest.mark.skipif(not ISTANTANEA.is_file(), reason="istantanea delle norme non generata")


def test_ogni_confine_riguarda_una_voce_che_esiste_ed_e_una_espressione_valida():
    voci = {s.regola for s in (*materia_base.SCHEDE, *SCHEDE)} | set(argomenti.schede())
    assert len(confini()) >= 90
    assert not sorted(set(confini()) - voci)
    for regola, espressione in confini().items():
        re.compile(espressione)
        assert not re.search(r"(?<=[|(])\d{3,4}(?=[|)])", espressione), regola


@pytest.mark.parametrize("domanda, non_e", [
    ("Come impugno la delibera adottata dal consiglio di una spa?", "vf_adozione"),
    ("Il pubblico ministero vuole archiviare la denuncia per truffa: cosa può fare la persona offesa?", "vn_truffa"),
    ("Restituzione dei canoni pagati in nero: serve la mediazione?", "vg_mediazione"),
    ("Entro quanto va notificato il decreto ingiuntivo dopo l'emissione?", "ese_opposizione_decreto"),
    ("Devo portare il cane dal veterinario, ci vado a piedi o in macchina?", "wb_veterinario"),
    ("Un ex collega ha scritto su Facebook che sono un ladro e che ho rubato in azienda. Voglio chiedere i danni.", "vr_furto"),
])
def test_la_voce_breve_lascia_il_posto(domanda, non_e):
    assert scheda_di_base(domanda) != non_e


@pytest.mark.parametrize("domanda, avvocato", [
    ("La mia assistita non riceve lo stipendio: che azione abbiamo?", True),
    ("Assisto il legittimario leso dalle donazioni: come agisco in riduzione?", True),
    ("Hanno cambiato la serratura mentre ero fuori: quale azione propongo?", True),
    ("Il mio datore non mi paga lo stipendio", False),
    ("Possiamo separarci senza andare dal giudice?", False),
])
def test_chi_parla_come_un_avvocato(domanda, avvocato):
    assert voce_avvocato.parla(domanda) is avvocato


def test_all_avvocato_lo_strumento_al_cliente_la_voce_breve():
    avvocato = rispondi("Assisto il legittimario leso dalle donazioni fatte dal padre al fratello: come agisco in riduzione?")
    cliente = rispondi("Mio padre ha lasciato tutto a mio fratello con il testamento e a me niente")
    assert avvocato.regola == "suc_riduzione" and cliente.regola in {"suc_lasciato_fuori", "suc_legittima"}


def test_fra_due_voci_gemelle_vince_la_piu_completa():
    assert piu_completa("Chi eredita se non ci sono figli?", "voce_inesistente") == "voce_inesistente"
    regola = scheda_di_base("Quando si può pignorare lo stipendio?")
    assert piu_completa("Quando si può pignorare lo stipendio?", regola)


def test_le_schede_delle_domande_tacciono_nei_casi_scritti_per_esteso():
    scheda = next(s for s in SCHEDE if s.regola == "lav_prescrizione_crediti")
    assert scheda.parole_domanda == PAROLE_DOMANDA
    from lex.harness.fatti import leggi_fatti

    breve = "In quanti anni si prescrivono gli stipendi non pagati?"
    lunga = breve + " " + "Il cliente ha consegnato i materiali al cantiere e aspetta il saldo. " * 10
    assert scheda.riconosci(comprendi(breve), leggi_fatti(breve)) > 0
    assert scheda.riconosci(comprendi(lunga), leggi_fatti(lunga)) == 0


@pytest.mark.parametrize("frase, ordine", [
    ("Mi leggi il contratto di affitto?", True), ("Prepara una lettera per l'inquilino che non paga", True),
    ("Può aprire il fascicolo di ieri?", True), ("Legga pure", True),
    ("Elimina la scadenza di lunedì", True), ("Puoi spostare l'appuntamento con Rossi a martedì?", True),
    ("Annullare un'udienza è possibile?", False), ("Posso cancellare l'ipoteca prima della scadenza del mutuo?", False),
    ("Il vicino mi legge la posta", False), ("Ho aperto un bar e il Comune me lo chiude", False),
    ("Mi scrive di continuo e mi segue", False), ("L'inquilino non paga da tre mesi", False),
])
def test_un_ordine_non_e_una_questione_di_legge(frase, ordine):
    assert ordina_un_lavoro(frase) is ordine


def test_quanto_mi_deve_ancora_un_cliente_resta_allo_studio():
    assert not questione_in_generale("Quanto mi deve ancora il cliente del condominio?")
    assert questione_in_generale("Cosa devo ancora pagare per il mantenimento di mio figlio?")


def test_un_saluto_non_e_una_domanda_di_diritto():
    assert not comprendi("ciao, buongiorno").per_harness


def test_mai_una_scelta_sola():
    r = rispondi("il vicino ha alzato un muro sul confine e mi toglie la luce")
    assert r is not None and (r.regola != "chiarimento_strumento" or len(r.registro["scelte"]) >= 2)


@pytest.mark.parametrize("domanda", [
    "Il datore non mi ha dato la busta paga",
    "Il mio capo non mi consegna mai le buste paga",
    "Non ho mai ricevuto il cedolino dal datore di lavoro",
])
def test_la_busta_paga_mai_consegnata_non_e_uno_stipendio_non_pagato(domanda):
    """Il prospetto che manca (l. 4/1953) è un'altra cosa dalle differenze retributive da chiedere in giudizio."""
    risposta = rispondi(domanda)
    assert risposta is None or risposta.regola not in {"crediti_lavoro", "lav_crediti"}


def test_lo_stipendio_non_pagato_resta_un_credito_di_lavoro():
    risposta = rispondi("Il datore non mi ha dato la busta paga e non mi paga lo stipendio da tre mesi: preparo il ricorso?")
    assert risposta is not None and risposta.regola in {"crediti_lavoro", "lav_crediti", "lav_stipendio_non_pagato", "lav_ricorso_414"}


@pytest.mark.parametrize("domanda, sbagliata", [
    ("Ho perso il lavoro perché l'azienda si è trasferita in Polonia", "lav_mansioni_trasferimento"),
    ("La signora di sotto dice che i miei tacchi la fanno impazzire e minaccia di denunciarmi", "vr_minaccia"),
    ("Mio suocero vuole fare causa a mio marito per dei soldi prestati", "wa_nonni_mantenimento"),
    ("Ho bucato il tubo dell'acqua del vicino facendo un foro", "wa_tubi_nel_terreno"),
    ("Il concorso di colpa del danneggiato riduce il risarcimento?", "con_risarcimento_inadempimento"),
    ("La responsabilità per cose in custodia ammette la prova contraria?", "vw_caduta_scale"),
    ("Ho pagato due volte la stessa bolletta della luce", "cons_bolletta"),
    ("Hanno messo all'asta la casa dei miei genitori", "ese_prima_casa"),
    ("Il patteggiamento compare nel certificato penale?", "pen_patteggiamento"),
    ("Se non pago l'università a mio figlio posso smettere di mantenerlo?", "fam_mantenimento"),
])
def test_una_parola_in_comune_non_basta_per_rispondere(domanda, sbagliata):
    """Banchi 33 e 37 (28/12/2026): l'azienda trasferita non è un cambio di sede, chi minaccia una causa non commette minaccia."""
    risposta = rispondi(domanda)
    assert risposta is None or risposta.regola != sbagliata


def test_chi_minaccia_un_male_resta_una_minaccia():
    assert rispondi("Il vicino mi minaccia di spaccarmi la faccia: è reato?").regola in {"vr_minaccia", "vq_minacciato"}
