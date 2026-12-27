"""Lex parla legge le parti, i numeri romani, le abbreviazioni degli atti e il latino (richiesta del 27/12/2026).

A sinistra il testo come sta negli atti, a destra come lo legge un avvocato. I nomi sono inventati.
"""
from __future__ import annotations

import pytest

from lex.voce_giuridica import dizionario, pronuncia
from lex.voce_giuridica.numeri import da_romano, ordinale

PARTI = [
    ("Rossi c. Bianchi", "Rossi contro Bianchi"),
    ("Rossi c/ Bianchi", "Rossi contro Bianchi"),
    ("Rossi c/Bianchi + altri", "Rossi contro Bianchi più altri"),
    ("ROSSI MARIO C/ VERDI LUCA", "Rossi Mario contro Verdi Luca"),
    ("Causa Rossi / Bianchi", "Causa Rossi contro Bianchi"),
    ("Rossi M. c. Bianchi L.", "Rossi M. contro Bianchi L."),
    ("Rossi + Verdi c. Bianchi", "Rossi e Verdi contro Bianchi"),
    ("X c. Y", "X contro Y"),
    ("Rossi/Bianchi", "Rossi, Bianchi"),
    ("ROSSI MARIO+ 1 / MINISTERO DELL'ISTRUZIONE E DEL MERITO+ 2",
     "Rossi Mario più un altro contro Ministero dell'Istruzione e del Merito più altri due"),
    ("ROSSI ADA+ 1 /  / ALFA S.R.L. IN P.L.R.P.T.",
     "Rossi Ada più un altro contro Alfa esse erre elle in persona del legale rappresentante pro tèmpore"),
    ("Rossi Mario c Bianchi Luca", "Rossi Mario contro Bianchi Luca"),
    ("/ COMUNE DI NAPOLI", "contro Comune di Napoli"),
    ("INPS / INAIL", "INPS, INAIL"),
    ("P.M. c. Rossi, p.o. Bianchi, p.c. Verdi", "Pubblico ministero contro Rossi, persona offesa Bianchi, parte civile Verdi"),
    ("ric. Rossi, res. Bianchi", "ricorrente Rossi, resistente Bianchi"),
    ("attore Rossi, conv. Bianchi, terzo chiam. Beta Ass.ni S.p.A.", "attore Rossi, convenuto Bianchi, terzo chiamato Beta Assicurazioni esse pi a."),
    ("Fall. Alfa S.r.l. c. Cond. Via Roma", "Fallimento Alfa esse erre elle, contro Condominio Via Roma"),
    ("Rossi, rapp.to e difeso dall'Avv. Neri, elett.te dom.to in Napoli",
     "Rossi, rappresentato e difeso dall'avvocato Neri, elettivamente domiciliato in Napoli"),
    ("esercente la resp. gen. sul minore A.B.", "esercente la responsabilità genitoriale sul minore a bi."),
    ("Ministero dell'Istruzione - U.S.R. Campania, in persona del l.r.p.t.",
     "Ministero dell'Istruzione, Ufficio scolastico regionale Campania, in persona del legale rappresentante pro tèmpore"),
]

ROMANI = [
    ("Corte d'Appello, IV sezione", "Corte d'Appello, quarta sezione"),
    ("II sez. civ.", "seconda sezione civile"),
    ("art. 117, comma II, Cost.", "articolo centodiciassette, comma secondo della Costituzione."),
    ("il XX secolo", "il ventesimo secolo"),
    ("Parte II, Titolo III-bis", "Parte seconda, Titolo terzo bis"),
    ("i motivi I, II e III", "i motivi primo, secondo e terzo"),
    ("motivo I", "motivo primo"),
    ("III motivo di ricorso", "terzo motivo di ricorso"),
    ("I grado e II grado", "primo grado e secondo grado"),
    ("§ III", "paragrafo terzo"),
    ("XVIII legislatura", "diciottesima legislatura"),
    ("allegato II", "allegato due"),
    ("vol. XII", "volume dodici"),
    ("al punto VIII", "al punto otto"),
    ("Corso Vittorio Emanuele II", "Corso Vittorio Emanuele secondo"),
    ("Papa Giovanni XXIII", "Papa Giovanni ventitreesimo"),
    ("Umberto I", "Umberto primo"),
    ("Piazza XX Settembre", "Piazza venti settembre"),
    ("Via IV Novembre 12", "Via quattro novembre dodici"),
    ("Rossi II c. Beta", "Rossi secondo contro Beta"),
    ("LXXV", "settantacinque"),
    ("II° grado", "secondo grado"),
    ("IV-V sez.", "quarta e quinta sezione"),
    ("classe III B", "classe terza B"),
]
# Qui le maiuscole non sono numeri: articolo, pronomi, lettere, omissis e sigle.
NON_ROMANI = ["I motivi sono fondati", "SI COMUNICA CHE VI È UDIENZA", "la parte XXX ha chiesto", "allegato C", "CI RISERVIAMO"]

GIURIDICO = [
    ("R.G.N.R. 100/25", "Registro generale delle notizie di reato numero cento del duemilaventicinque"),
    ("R.G. G.I.P. 55/26", "Registro generale del giudice per le indagini preliminari numero cinquantacinque del duemilaventisei"),
    ("interno 12/4", "interno dodici barra quattro"),
    ("udienza alle h. 9,30", "udienza alle ore nove e trenta"),
    ("ore 9,30", "ore nove e trenta"),
    ("all.ti 1-5", "allegati da uno a cinque"),
    ("pagg. 3-7", "pagine da tre a sette"),
    ("comp. e risp.", "comparsa di costituzione e risposta"),
    ("decreto prov.ss. esec.", "decreto provvisoriamente esecutivo"),
    ("V.G. n. 12/26", "Volontaria giurisdizione numero dodici del duemilaventisei"),
    ("Trib. Napoli Nord, G.U. dott.ssa Bianchi", "Tribunale di Napoli Nord, giudice unico dottoressa Bianchi"),
    ("G.U. n. 236 dell'8/10/2022", "Gazzetta Ufficiale numero duecentotrentasei dell'otto ottobre duemilaventidue"),
    ("C.d.S., sez. IV, n. 12/2024", "Consiglio di Stato, sezione quarta, numero dodici del duemilaventiquattro"),
    ("art. 142 C.d.S.", "articolo centoquarantadue del codice della strada."),
    ("30/06/26", "trenta giugno duemilaventisei"),
    ("a.s. 2025/26", "anno scolastico duemilaventicinque ventisei"),
    ("D.L.n.18/2020", "Decreto legge numero diciotto del duemilaventi"),
    ("Trib. S. Maria C.V., sez. lavoro", "Tribunale di Santa Maria Capua Vetere, sezione lavoro"),
    ("TRIBUNALE DI NAPOLI - SEZ. II CIVILE", "Tribunale di Napoli, sezione seconda civile"),
    ("tab. A", "tabella A"),
    ("la quota di 1/3", "la quota di un terzo"),
    ("2/3 dell'eredità", "due terzi dell'eredità"),
    ("pari a 5/12", "pari a cinque dodicesimi"),
    ("opp. a D.I.", "opposizione a decreto ingiuntivo"),
    ("conv. in l. 27/2020", "convertito in legge numero ventisette del duemilaventi"),
    ("ibid.", "ibìdem"),
    ("nota Q.Z.W. del 2026", "nota cu zeta doppia vu del duemilaventisei"),
]

LATINO_NUOVO = [
    "ictu oculi", "mutatis mutandis", "error in procedendo", "error in iudicando", "aliud pro alio", "aberratio ictus",
    "iure proprio", "iure hereditatis", "litis contestatio", "uti singuli", "uti possidetis", "motu proprio", "electio fori",
    "forum rei sitae", "forum commissi delicti", "onus probandi incumbit ei qui dicit", "actor sequitur forum rei",
    "quisque de populo", "iusta causa", "prorogatio", "pactum de non petendo", "constitutum possessorium",
    "usque ad sidera", "apud iudicem", "sic et simpliciter", "conditio iuris", "dolus bonus", "dolus malus",
    "exceptio doli generalis", "lex specialis derogat generali", "propter rem", "pro indiviso",
    "semel heres semper heres", "nemo plus iuris", "nulla poena sine lege", "obtorto collo", "quid pluris", "quid iuris",
    "venire contra factum proprium", "negotium mixtum cum donatione", "mala gestio", "infra petita", "in peius", "in melius",
    "ab externo", "mens rea", "modus operandi", "ex professo", "sub condicione", "ultra dimidium", "in executivis",
]


@pytest.mark.parametrize("scritto, detto", PARTI + ROMANI + GIURIDICO, ids=lambda v: v[:40])
def test_si_legge_come_lo_legge_un_avvocato(scritto, detto):
    assert pronuncia(scritto) == detto
    assert pronuncia(detto) == detto, "letto due volte resta uguale"


@pytest.mark.parametrize("scritto", NON_ROMANI)
def test_le_maiuscole_che_non_sono_numeri_restano(scritto):
    assert pronuncia(scritto).lower() == scritto.lower()


@pytest.mark.parametrize("locuzione", LATINO_NUOVO)
def test_la_locuzione_latina_ha_la_sua_pronuncia(locuzione):
    dette = {v["scritto"]: v["detto"] for v in dizionario.latino()}
    assert locuzione in dette
    assert any(c in dette[locuzione] for c in "àèìòù"), "manca l'accento che guida la voce"


def test_la_grafia_con_la_j_si_legge_uguale():
    assert pronuncia("presunzione juris et de jure") == pronuncia("presunzione iuris et de iure")


def test_numeri_romani_solo_se_scritti_bene():
    assert [da_romano(r) for r in ("I", "IV", "IX", "XIV", "XL", "XCIX", "CCC")] == [1, 4, 9, 14, 40, 99, 300]
    assert [da_romano(r) for r in ("", "IIII", "VX", "IC", "ABC", "XXXX")] == [None] * 6
    assert ordinale(23) == "ventitreesimo" and ordinale(41, femminile=True) == "quarantunesima"
