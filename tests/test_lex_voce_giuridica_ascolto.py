"""Comprensione del parlato giuridico (``lex.voce_giuridica.ascolto``): dal riconoscimento vocale alla domanda per Lex.

A sinistra quello che arriva dal microfono, a destra la domanda scritta che riceve Lex. La forma scritta deve
essere quella che la ricerca di Lex riconosce già (``lex.ricerca_unica.domanda.leggi_domanda``).
"""
from __future__ import annotations

import pytest

from lex.ricerca_unica.domanda import leggi_domanda
from lex.voce_giuridica import domanda_da_parlato

DOMANDE = {
    "articoli_e_codici": [
        ('articolo duemila cinquantuno codice civile', 'art. 2051 c.c.'),
        ('articolo duemilaquarantatré del codice civile', 'art. 2043 c.c.'),
        ("Cosa dice l'articolo centosessantatré del codice di procedura civile?", "Cosa dice l'art. 163 c.p.c.?"),
        ('articoli milleduecentodiciotto e milleduecentoventitré del codice civile', 'artt. 1218 e 1223 c.c.'),
        ('articolo seicentoquaranta codice penale', 'art. 640 c.p.'),
        ('articolo quattrocentoquindici bis del codice di procedura penale', 'art. 415-bis c.p.p.'),
        ('articolo centottantasei codice della strada', 'art. 186 c.d.s.'),
        ('articolo ventinove del codice del processo amministrativo', 'art. 29 c.p.a.'),
        ('articolo trentatré del codice del consumo', 'art. 33 cod. cons.'),
        ('articolo centoundici della costituzione', 'art. 111 Cost.'),
        ('articolo centodiciassette del testo unico bancario', 'art. 117 TUB'),
        ('articolo 2051 del codice civile', 'art. 2051 c.c.'),
        ('articoli 2043 e 2059 ci ci', 'artt. 2043 e 2059 c.c.'),
        ('ex articolo settecento codice di procedura civile', 'ex art. 700 c.p.c.'),
        ('articolo centonovantasei quater delle disposizioni di attuazione del codice di procedura civile', 'art. 196-quater disp. att. c.p.c.'),
        ('articolo 18 dello statuto dei lavoratori', 'art. 18 dello statuto dei lavoratori'),
        ('articolo seicentotrentatré ci pi ci', 'art. 633 c.p.c.'),
    ],
    "suffissi_e_commi": [
        ('quattrocentosettantatré bis trenta', '473-bis.30'),
        ('articolo quattrocentosettantatré bis punto trenta del codice di procedura civile', 'art. 473-bis.30 c.p.c.'),
        ('articolo centosettantuno ter codice di procedura civile', 'art. 171-ter c.p.c.'),
        ('articolo trecentosessanta comma primo numero tre codice di procedura civile', 'art. 360 co. 1 n. 3 c.p.c.'),
        ('articolo due comma tre lettera a del decreto legislativo ventotto del duemiladieci', 'art. 2 co. 3 lett. a) del d.lgs. 28/2010'),
        ('articolo quattordici comma uno bis', 'art. 14 co. 1-bis'),
        ('articolo 2 quater comma 1 lettera b', 'art. 2-quater co. 1 lett. b)'),
        ('articolo centottantatré sesto comma', 'art. 183 co. 6'),
        ('articolo seicentoquattordici bis', 'art. 614-bis'),
        ('articolo uno comma cinquantatré della legge centonovanta del duemiladodici', 'art. 1 co. 53 della l. 190/2012'),
    ],
    "fonti": [
        ('decreto legislativo centosessantacinque del duemilauno', 'd.lgs. 165/2001'),
        ('decreto legislativo trenta marzo duemilauno numero centosessantacinque', 'd.lgs. 165/2001'),
        ('decreto legislativo numero ventotto del duemiladieci', 'd.lgs. 28/2010'),
        ('legge cinquantatré del novantaquattro', 'l. 53/1994'),
        ('legge duecentoquarantuno del novanta', 'l. 241/1990'),
        ('decreto legge centotrentadue del duemilaquattordici', 'd.l. 132/2014'),
        ('decreto ministeriale cinquantacinque del duemilaquattordici', 'd.m. 55/2014'),
        ('articolo 13 del dpr 115 del 2002', 'art. 13 del d.P.R. 115/2002'),
        ('decreto del presidente della repubblica centoquindici del duemiladue', 'd.P.R. 115/2002'),
        ('regolamento ue seicentosettantanove del duemilasedici', 'reg. UE 2016/679'),
        ('regolamento ue milleduecentoquindici del duemiladodici', 'reg. UE 1215/2012'),
        ('direttiva europea ottantatré del duemilaundici', 'direttiva 2011/83/UE'),
        ('regio decreto duecentosessantasette del quarantadue', 'r.d. 267/1942'),
        ('legge costituzionale tre del duemilauno', 'legge costituzionale 3 del 2001'),
    ],
    "sentenze": [
        ('cassazione sezioni unite', 'Cass. SS.UU.'),
        ('cassazione sezioni unite cinquecento del novantanove', 'Cass. SS.UU., n. 500/1999'),
        ('cassazione civile sezione terza ordinanza numero milleduecentotrentaquattro del duemilaventiquattro', 'Cass. civ., sez. III, ord. n. 1234/2024'),
        ('cassazione penale sesta sezione sentenza numero dodici mila del ventitré', 'Cass. pen., sez. VI, sent. n. 12000/2023'),
        ('cassazione lavoro numero 1500 del 2023', 'Cass., sez. lav., n. 1500/2023'),
        ('corte costituzionale sentenza settantacinque del duemiladiciannove', 'Corte costituzionale, sentenza n. 75/2019'),
        ('consiglio di stato sezione quarta sentenza tremila del duemilaventitré', 'Cons. Stato, sez. IV, sent. n. 3000/2023'),
        ('sentenza numero quarantacinque del duemilaventi del tribunale di Bari', 'sentenza n. 45/2020 del tribunale di Bari'),
        ('corte di cassazione a sezioni unite sentenza numero 24418 del 2010', 'Cass. SS.UU., sent. n. 24418/2010'),
        ('la cassazione ha detto che il termine è perentorio', 'la cassazione ha detto che il termine è perentorio'),
    ],
    "sigle_e_ruolo": [
        ('il ci ti u ha depositato la relazione', 'il CTU ha depositato la relazione'),
        ("il pi emme ha chiesto l'archiviazione", "il P.M. ha chiesto l'archiviazione"),
        ('erre gi milleduecento del duemilaventicinque', 'RG 1200/2025'),
        ('rg dodici trentaquattro del duemilaventiquattro', 'RG 1234/2024'),
        ('registro generale numero quattromila cinquecento sessantasette barra duemilaventitré', 'RG 4567/2023'),
        ('ricorso per a ti pi', 'ricorso per ATP'),
        ("il gi i pi ha emesso l'ordinanza", "il GIP ha emesso l'ordinanza"),
        ('cerca il fascicolo erre gi 77 del 2025', 'cerca il fascicolo RG 77/2025'),
    ],
    "latino": [
        ("c'è il fumus boni uris e il pericolum in mora", "c'è il fumus boni iuris e il periculum in mora"),
        ('ricorso in audita altera parte', 'ricorso inaudita altera parte'),
        ('nebis in idem', 'ne bis in idem'),
        ('res giudicata', 'res iudicata'),
        ('il de cujus', 'il de cuius'),
        ('efficacia ex tunk', 'efficacia ex tunc'),
        ('ad abundanziam', 'ad abundantiam'),
        ('reformazio in peius', 'reformatio in peius'),
        ('razio decidendi', 'ratio decidendi'),
        ('par condizio creditorum', 'par condicio creditorum'),
        ('culpa in vigilando', 'culpa in vigilando'),
        ('ope legis', 'ope legis'),
        ('more usorio', 'more uxorio'),
        ('compensazio lucri cum danno', 'compensatio lucri cum damno'),
        ('legitimazio ad causam', 'legitimatio ad causam'),
    ],
    "parole_comuni_intatte": [
        ('ho due udienze domani e tre scadenze', 'ho due udienze domani e tre scadenze'),
        ("a che ora è l'udienza di domani", "a che ora è l'udienza di domani"),
        ('fissami un appuntamento con Mario Rossi domani alle sedici', 'fissami un appuntamento con Mario Rossi domani alle sedici'),
        ('quante PEC ho da leggere', 'quante PEC ho da leggere'),
        ('segna quattro ore di studio sulla pratica Bianchi', 'segna quattro ore di studio sulla pratica Bianchi'),
        ('il termine è di trenta giorni', 'il termine è di trenta giorni'),
        ('Art. 2051 c.c.', 'Art. 2051 c.c.'),
        ('d.lgs. 165/2001', 'd.lgs. 165/2001'),
        ('Cass. civ., sez. III, ord. n. 1234/2024', 'Cass. civ., sez. III, ord. n. 1234/2024'),
        ('sì', 'sì'),
    ],
}

CASI = [(categoria, detto, scritto) for categoria, casi in DOMANDE.items() for detto, scritto in casi]


@pytest.mark.parametrize("categoria,detto,scritto", CASI, ids=[f"{c}:{d[:40]}" for c, d, _ in CASI])
def test_domanda_per_categoria(categoria, detto, scritto):
    assert domanda_da_parlato(detto) == scritto
    assert domanda_da_parlato(scritto) == scritto, "una domanda già scritta in forma giuridica non cambia"


def test_esempi_dell_avvocato():
    assert domanda_da_parlato("articolo duemila cinquantuno codice civile") == "art. 2051 c.c."
    assert domanda_da_parlato("decreto legislativo centosessantacinque del duemilauno") == "d.lgs. 165/2001"
    assert domanda_da_parlato("quattrocentosettantatré bis trenta") == "473-bis.30"
    assert domanda_da_parlato("cassazione sezioni unite") == "Cass. SS.UU."


@pytest.mark.parametrize("detto,atto,articolo", [
    ("articolo duemila cinquantuno codice civile", "Codice civile", "2051"),
    ("articolo quattrocentosettantatré bis trenta del codice di procedura civile", "Codice di procedura civile", "473-bis.30"),
    ("articolo centottantasei codice della strada", "Codice della strada", "186"),
    ("articolo centoundici della costituzione", "Costituzione della Repubblica italiana", "111"),
    ("articolo centonovantasei quater delle disposizioni di attuazione del codice di procedura civile",
     "Disposizioni di attuazione del codice di procedura civile", "196-quater"),
    ("articolo 18 dello statuto dei lavoratori", "Statuto dei lavoratori", "18"),
])
def test_lex_riconosce_atto_e_articolo_dalla_domanda_parlata(detto, atto, articolo):
    letta = leggi_domanda(domanda_da_parlato(detto))
    assert letta.atto is not None and letta.atto.nome == atto
    assert letta.articolo == articolo


@pytest.mark.parametrize("detto,estremi", [
    ("decreto legislativo centosessantacinque del duemilauno", ("165", "2001")),
    ("legge cinquantatré del novantaquattro", ("53", "1994")),
    ("decreto ministeriale cinquantacinque del duemilaquattordici", ("55", "2014")),
    ("decreto del presidente della repubblica centoquindici del duemiladue", ("115", "2002")),
])
def test_lex_riconosce_gli_estremi_dell_atto_dalla_domanda_parlata(detto, estremi):
    letta = leggi_domanda(domanda_da_parlato(detto))
    assert letta.atto is not None or letta.estremi is not None
    assert "/".join(estremi) in letta.descrizione


@pytest.mark.parametrize("detto,corte,sentenza", [
    ("cassazione sezioni unite cinquecento del novantanove", "cassazione", ("500", "1999")),
    ("cassazione civile sezione terza ordinanza numero milleduecentotrentaquattro del duemilaventiquattro", "cassazione", ("1234", "2024")),
    ("corte costituzionale sentenza settantacinque del duemiladiciannove", "consulta", ("75", "2019")),
    ("consiglio di stato sezione quarta sentenza tremila del duemilaventitré", "amministrativa", ("3000", "2023")),
])
def test_lex_riconosce_corte_e_sentenza_dalla_domanda_parlata(detto, corte, sentenza):
    letta = leggi_domanda(domanda_da_parlato(detto))
    assert letta.corte == corte and letta.sentenza == sentenza


def test_i_numeri_comuni_non_diventano_cifre():
    for frase in ("ho due udienze domani", "tre clienti hanno chiamato", "fissa alle sedici e trenta", "fra venti giorni"):
        assert domanda_da_parlato(frase) == frase


@pytest.mark.parametrize("sentito, domanda", [
    ("Ci sono pieci nuove oggi?", "Ci sono PEC nuove oggi?"),          # prova a voce del 24/12/2026
    ("Ci sono pi e ci nuove?", "Ci sono PEC nuove?"),
    ("le piecì di oggi", "le PEC di oggi"),
    ("Mi leggi la pieci del tribunale?", "Mi leggi la PEC del tribunale?"),
])
def test_pec_sentita_male_dal_riconoscimento(sentito, domanda):
    assert domanda_da_parlato(sentito) == domanda


@pytest.mark.parametrize("frase", ["la pace è fatta", "una specie di accordo", "pieceworker"])
def test_parole_vicine_a_pec_restano(frase):
    assert domanda_da_parlato(frase) == frase
