"""Pronuncia del linguaggio giuridico per la sintesi vocale (``lex.voce_giuridica.pronuncia``).

Ogni categoria chiesta dall'avvocato ha la sua tabella di casi presi da citazioni, atti e risposte reali di Lex:
a sinistra il testo scritto, a destra come Lex lo dice. Le tabelle sono la specifica: una voce nuova del
dizionario si aggiunge qui con il suo caso.
"""
from __future__ import annotations

import pytest

from lex.voce_giuridica import (
    chiede_lettura_per_esteso,
    codici_riservati,
    dizionario,
    in_lettere,
    lettera_per_lettera,
    pronuncia,
)
from lex.voce_giuridica.numeri import da_lettere, valore_parola

LETTURE = {
    "articoli_e_codici": [
        ('art. 2051 c.c.', 'articolo duemilacinquantuno del codice civile.'),
        ("Ai sensi dell'art. 2043 c.c. chi cagiona un danno ingiusto lo risarcisce.", "Ai sensi dell'articolo duemilaquarantatré del codice civile chi cagiona un danno ingiusto lo risarcisce."),
        ('artt. 1218 e 1223 c.c.', 'articoli milleduecentodiciotto e milleduecentoventitré del codice civile.'),
        ('art. 163 c.p.c.', 'articolo centosessantatré del codice di procedura civile.'),
        ('ex art. 700 c.p.c.', 'ex articolo settecento del codice di procedura civile.'),
        ('art. 640 c.p.', 'articolo seicentoquaranta del codice penale.'),
        ('art. 415-bis c.p.p.', 'articolo quattrocentoquindici bis del codice di procedura penale.'),
        ('art. 186 c.d.s.', 'articolo centottantasei del codice della strada.'),
        ('art. 29 c.p.a.', 'articolo ventinove del codice del processo amministrativo.'),
        ('art. 33 cod. cons.', 'articolo trentatré del codice del consumo.'),
        ('art. 196-quater disp. att. c.p.c.', 'articolo centonovantasei quàter delle disposizioni di attuazione del codice di procedura civile.'),
        ('art. 56-bis disp. att. c.p.p.', 'articolo cinquantasei bis delle disposizioni di attuazione del codice di procedura penale.'),
        ('art. 24 Cost.', 'articolo ventiquattro della Costituzione.'),
        ('artt. 3 e 111 Cost.', 'articoli tre e centoundici della Costituzione.'),
        ('art. 109 TUIR', 'articolo centonove del testo unico delle imposte sui redditi'),
        ('art. 117 TUB', 'articolo centodiciassette del testo unico bancario'),
        ('art. 21 TUF', 'articolo ventuno del testo unico della finanza'),
        ('art. 2 c.c.i.i.', 'articolo due del codice della crisi d’impresa e dell’insolvenza.'),
        ('art. 13 d.P.R. 115/2002', 'articolo tredici del decreto del Presidente della Repubblica numero centoquindici del duemiladue'),
        ('art. 18 St. lav.', 'articolo diciotto dello Statuto dei lavoratori.'),
        ('art. 12 disp. prel. c.c.', 'articolo dodici delle disposizioni preliminari al codice civile.'),
        ('Il c.p.c. distingue il rito ordinario dal rito semplificato.', 'Il codice di procedura civile distingue il rito ordinario dal rito semplificato.'),
        ('art. 96 c.p.c. Il giudice condanna la parte soccombente.', 'articolo novantasei del codice di procedura civile. Il giudice condanna la parte soccombente.'),
        ('art. 149 cod. ass.', 'articolo centoquarantanove del codice delle assicurazioni private.'),
        ('art. 2 CAD', 'articolo due del codice dell’amministrazione digitale'),
    ],
    "suffissi_e_numerazioni": [
        ('art. 473-bis.30 c.p.c.', 'articolo quattrocentosettantatré bis punto trenta del codice di procedura civile.'),
        ('art. 473-bis c.p.c.', 'articolo quattrocentosettantatré bis del codice di procedura civile.'),
        ('art. 171-ter c.p.c.', 'articolo centosettantuno ter del codice di procedura civile.'),
        ('art. 127-ter c.p.c.', 'articolo centoventisette ter del codice di procedura civile.'),
        ('art. 2-quater', 'articolo due quàter'),
        ('art. 16-quinquies', 'articolo sedici quìnquies'),
        ('art. 3-sexies', 'articolo tre sèxies'),
        ('art. 14-septies', 'articolo quattordici sèpties'),
        ('art. 10-octies', 'articolo dieci òcties'),
        ('art. 25-novies', 'articolo venticinque nòvies'),
        ('art. 4-decies', 'articolo quattro dècies'),
        ('art. 13-undecies', 'articolo tredici undècies'),
        ('art. 196-duodecies disp. att. c.p.c.', 'articolo centonovantasei duodècies delle disposizioni di attuazione del codice di procedura civile.'),
        ('art. 360, co. 1, n. 3, c.p.c.', 'articolo trecentosessanta, comma uno, numero tre del codice di procedura civile.'),
        ('art. 5, c. 2', 'articolo cinque, comma due'),
        ('comma 1-bis', 'comma uno bis'),
        ('art. 35-bis, comma 2-bis', 'articolo trentacinque bis, comma due bis'),
        ('art. 183, co. 6, n. 2, c.p.c.', 'articolo centottantatré, comma sei, numero due del codice di procedura civile.'),
        ('art. 2, co. 3, lett. a), d.lgs. 28/2010', 'articolo due, comma tre, lettera a del decreto legislativo numero ventotto del duemiladieci'),
        ('lett. a) e b)', 'lettera a e bi'),
        ('nn. 3 e 5', 'numeri tre e cinque'),
        ('artt. 633 ss. c.p.c.', 'articoli seicentotrentatré e seguenti del codice di procedura civile.'),
        ('artt. 2043 e segg. c.c.', 'articoli duemilaquarantatré e seguenti del codice civile.'),
        ('cfr. art. 1175 c.c.', 'confronta articolo millecentosettantacinque del codice civile.'),
        ('v. art. 5', 'vedi articolo cinque'),
        ('art. 614-bis c.p.c.', 'articolo seicentoquattordici bis del codice di procedura civile.'),
        ('art. 1, co. 53, l. 190/2012', 'articolo uno, comma cinquantatré della legge numero centonovanta del duemiladodici'),
        ('commi 2 e 3', 'commi due e tre'),
        ('art. 12, u.c.', 'articolo dodici, ultimo comma.'),
        ('Titolo II del Libro IV', 'Titolo secondo del Libro quarto'),
    ],
    "fonti": [
        ('d.lgs. 30 marzo 2001, n. 165', 'decreto legislativo trenta marzo duemilauno, numero centosessantacinque'),
        ('d.lgs. n. 165/2001', 'decreto legislativo numero centosessantacinque del duemilauno'),
        ('d.lgs. 28/2010', 'decreto legislativo numero ventotto del duemiladieci'),
        ('D.Lgs. 149/2022', 'Decreto legislativo numero centoquarantanove del duemilaventidue'),
        ('d.l. 132/2014', 'decreto legge numero centotrentadue del duemilaquattordici'),
        ('d.l. 18 ottobre 2012, n. 179', 'decreto legge diciotto ottobre duemiladodici, numero centosettantanove'),
        ('d.P.R. 115/2002', 'decreto del Presidente della Repubblica numero centoquindici del duemiladue'),
        ('d.P.R. 30 maggio 2002, n. 115', 'decreto del Presidente della Repubblica trenta maggio duemiladue, numero centoquindici'),
        ('d.m. 55/2014', 'decreto ministeriale numero cinquantacinque del duemilaquattordici'),
        ('D.M. 10 marzo 2014, n. 55', 'Decreto ministeriale dieci marzo duemilaquattordici, numero cinquantacinque'),
        ('d.P.C.M. 16 febbraio 2016, n. 40', 'decreto del Presidente del Consiglio dei ministri sedici febbraio duemilasedici, numero quaranta'),
        ('l. 53/1994', 'legge numero cinquantatré del millenovecentonovantaquattro'),
        ('l. 21 gennaio 1994, n. 53', 'legge ventuno gennaio millenovecentonovantaquattro, numero cinquantatré'),
        ('L. 247/2012', 'Legge numero duecentoquarantasette del duemiladodici'),
        ('legge n. 241/1990', 'legge numero duecentoquarantuno del millenovecentonovanta'),
        ('r.d. 16 marzo 1942, n. 267', 'regio decreto sedici marzo millenovecentoquarantadue, numero duecentosessantasette'),
        ('l. cost. 3/2001', 'legge costituzionale numero tre del duemilauno'),
        ('l.r. 12/2005', 'legge regionale numero dodici del duemilacinque'),
        ('reg. UE 2016/679', 'regolamento dell’Unione europea numero seicentosettantanove del duemilasedici'),
        ('Reg. (UE) n. 1215/2012', 'Regolamento dell’Unione europea numero milleduecentoquindici del duemiladodici'),
        ('reg. CE 1896/2006', 'regolamento della Comunità europea numero milleottocentonovantasei del duemilasei'),
        ('dir. 2011/83/UE', 'direttiva numero ottantatré del duemilaundici'),
        ('direttiva 93/13/CEE', 'direttiva numero tredici del millenovecentonovantatré'),
        ('art. 267 TFUE', 'articolo duecentosessantasette del Trattato sul funzionamento dell’Unione europea'),
        ('art. 6 CEDU', 'articolo sei della Convenzione europea dei diritti dell’uomo'),
        ('art. 6 GDPR', 'articolo sei del regolamento europeo sulla protezione dei dati'),
        ('d.lgs. 81/08', 'decreto legislativo numero ottantuno del duemilaotto'),
        ('d.lgs. 82/2005 e s.m.i.', 'decreto legislativo numero ottantadue del duemilacinque e successive modificazioni.'),
        ('art. 3-bis l. 53/1994', 'articolo tre bis della legge numero cinquantatré del millenovecentonovantaquattro'),
        ('art. 16 d.l. 179/2012', 'articolo sedici del decreto legge numero centosettantanove del duemiladodici'),
    ],
    "sentenze": [
        ('Cass. civ., sez. III, ord. n. 1234/2024', 'Cassazione civile, sezione terza, ordinanza numero milleduecentotrentaquattro del duemilaventiquattro'),
        ('Cass. civ., Sez. Un., n. 500/1999', 'Cassazione civile, Sezioni Unite, numero cinquecento del millenovecentonovantanove'),
        ('Cass. SS.UU. n. 24418/2010', 'Cassazione Sezioni Unite numero ventiquattromilaquattrocentodiciotto del duemiladieci'),
        ('Cass. pen., sez. VI, n. 12345/2023', 'Cassazione penale, sezione sesta, numero dodicimilatrecentoquarantacinque del duemilaventitré'),
        ('Cass., sez. lav., n. 1500/2023', 'Cassazione, sezione lavoro, numero millecinquecento del duemilaventitré'),
        ('Cass. civ., Sez. 6-3, ord. 12/03/2020, n. 7001', 'Cassazione civile, sezione sesta, sottosezione terza, ordinanza dodici marzo duemilaventi, numero settemilauno'),
        ('Cass. civ., sez. I, 5 maggio 2021, n. 11800', 'Cassazione civile, sezione prima, cinque maggio duemilaventuno, numero undicimilaottocento'),
        ('Cass. civ., sez. trib., n. 400/2022', 'Cassazione civile, sezione tributaria, numero quattrocento del duemilaventidue'),
        ('Corte cost. n. 75/2019', 'Corte costituzionale numero settantacinque del duemiladiciannove'),
        ('Corte cost., sent. n. 238/2014', 'Corte costituzionale, sentenza numero duecentotrentotto del duemilaquattordici'),
        ('C. cost., ord. n. 207/2018', 'Corte costituzionale, ordinanza numero duecentosette del duemiladiciotto'),
        ('Cons. Stato, sez. IV, n. 3456/2023', 'Consiglio di Stato, sezione quarta, numero tremilaquattrocentocinquantasei del duemilaventitré'),
        ('Cons. St., Ad. plen., n. 9/2014', 'Consiglio di Stato, Adunanza plenaria, numero nove del duemilaquattordici'),
        ('TAR Lazio, sez. II-bis, n. 100/2024', 'Tar Lazio, sezione seconda bis, numero cento del duemilaventiquattro'),
        ('T.A.R. Puglia, Bari, sez. I', 'Tar Puglia, Bari, sezione prima'),
        ('CGUE C-415/11', 'Corte di giustizia dell’Unione europea causa ci quattrocentoquindici barra undici'),
        ('Corte giust. UE, 14 marzo 2013, causa C-415/11', 'Corte di giustizia dell’Unione europea, quattordici marzo duemilatredici, causa ci quattrocentoquindici barra undici'),
        ('ECLI:IT:CASS:2024:1234CIV', 'identificativo ECLI riportato per iscritto'),
        ('Corte EDU, 7 luglio 2011', 'Corte europea dei diritti dell’uomo, sette luglio duemilaundici'),
        ('Trib. Bari, sent. n. 45/2020', 'Tribunale di Bari, sentenza numero quarantacinque del duemilaventi'),
        ('App. Milano, sez. II, n. 800/2022', 'Corte d’appello di Milano, sezione seconda, numero ottocento del duemilaventidue'),
        ('G.d.P. Trani, sent. n. 12/2021', 'Giudice di pace di Trani, sentenza numero dodici del duemilaventuno'),
        ('cfr. Cass. n. 5/2020', 'confronta Cassazione numero cinque del duemilaventi'),
        ('Cass. civ., sez. II, sent. n. 9/2019, dep. 03/01/2019', 'Cassazione civile, sezione seconda, sentenza numero nove del duemiladiciannove, depositata il tre gennaio duemiladiciannove'),
        ('Cass. civ., sez. un., 22 luglio 1999, n. 500', 'Cassazione civile, Sezioni Unite, ventidue luglio millenovecentonovantanove, numero cinquecento'),
    ],
    "atti_e_processo": [
        ('R.G. 1234/2024', 'Registro generale numero milleduecentotrentaquattro del duemilaventiquattro'),
        ('RG n. 567/2025', 'Registro generale numero cinquecentosessantasette del duemilaventicinque'),
        ('N.R.G. 77/2025', 'Ruolo generale numero settantasette del duemilaventicinque'),
        ('R.G.N.R. 1200/2022', 'Registro generale delle notizie di reato numero milleduecento del duemilaventidue'),
        ('R.G.E. 45/2023', 'Registro generale delle esecuzioni numero quarantacinque del duemilaventitré'),
        ('il G.I. dott. Rossi', 'il giudice istruttore dottor Rossi'),
        ("il G.U.P. ha fissato l'udienza", "il giudice dell’udienza preliminare ha fissato l'udienza"),
        ("il G.I.P. ha emesso l'ordinanza", "il giudice per le indagini preliminari ha emesso l'ordinanza"),
        ("il P.M. ha chiesto l'archiviazione", "il pubblico ministero ha chiesto l'archiviazione"),
        ('la CTU è stata depositata', 'la ci ti u è stata depositata'),
        ('il CTP di parte attrice', 'il ci ti pi di parte attrice'),
        ('ricorso per ATP ex art. 696-bis c.p.c.', 'ricorso per accertamento tecnico preventivo ex articolo seicentonovantasei bis del codice di procedura civile.'),
        ('D.I. n. 45/2023', 'Decreto ingiuntivo numero quarantacinque del duemilaventitré'),
        ('il c.d. rito semplificato', 'il cosiddetto rito semplificato'),
        ('ex lege', 'ex lège'),
        ('ivi', 'ìvi'),
        ('ibidem', 'ibìdem'),
        ('P.Q.M.', 'Per questi motivi'),
        ('deposito tramite PCT', 'deposito tramite processo civile telematico'),
        ('notifica a mezzo PEC', 'notifica a mezzo posta elettronica certificata'),
        ('il G.E. ha disposto la vendita', 'il giudice dell’esecuzione ha disposto la vendita'),
        ('il G.D. del fallimento', 'il giudice delegato del fallimento'),
        ('pubblicato in G.U. n. 50 del 2023', 'pubblicato in Gazzetta Ufficiale numero cinquanta del duemilaventitré'),
        ('Rossi c. Bianchi S.r.l.', 'Rossi contro Bianchi esse erre elle.'),
        ('avv. Mario Rossi', 'avvocato Mario Rossi'),
        ('dott.ssa Laura Neri', 'dottoressa Laura Neri'),
        ('Alfa S.p.A. in persona del l.r.p.t.', 'Alfa esse pi a in persona del legale rappresentante pro tèmpore'),
        ('il c.u. è di € 518,00', 'il contributo unificato è di cinquecentodiciotto euro'),
        ('il CCNL applicato', 'il contratto collettivo nazionale di lavoro applicato'),
        ('il TFR maturato', 'il trattamento di fine rapporto maturato'),
    ],
    "latino": [
        ('ricorso inaudita altera parte', 'ricorso inaudìta àltera parte'),
        ('fumus boni iuris', 'fùmus bòni iùris'),
        ('periculum in mora', 'perìculum in mòra'),
        ('ne bis in idem', 'ne bis in ìdem'),
        ('res iudicata', 'res iudicàta'),
        ('actio negatoria', 'àczio negatòria'),
        ('infortunio in itinere', 'infortunio in itìnere'),
        ('efficacia ex nunc', 'efficacia ex nunc'),
        ('efficacia ex tunc', 'efficacia ex tunc'),
        ('una tantum', 'ùna tàntum'),
        ('pro quota', 'pro quòta'),
        ('il de cuius', 'il de cùius'),
        ('ad abundantiam', 'ad abundànziam'),
        ('ratio decidendi', 'ràzio decidèndi'),
        ('obiter dictum', 'òbiter dìctum'),
        ('iura novit curia', 'iùra nòvit cùria'),
        ('erga omnes', 'èrga òmnes'),
        ('inter partes', 'ìnter pàrtes'),
        ('ultra petita', 'ùltra petìta'),
        ('culpa in vigilando', 'cùlpa in vigilàndo'),
        ('onus probandi', 'ònus probàndi'),
        ('in dubio pro reo', 'in dùbio pro rèo'),
        ('tempus regit actum', 'tèmpus règit àctum'),
        ('reformatio in peius', 'reformàzio in pèius'),
        ('restitutio in integrum', 'restitùzio in ìntegrum'),
        ('prima facie', 'prìma fàcie'),
        ('more uxorio', 'mòre uxòrio'),
        ('par condicio creditorum', 'par condìcio creditòrum'),
        ('an debeatur e quantum debeatur', 'an debeàtur e quàntum debeàtur'),
        ('compensatio lucri cum damno', 'compensàzio lùcri cum dàmno'),
        ('in limine litis', 'in lìmine lìtis'),
        ('ope legis', 'òpe lègis'),
        ('sine die', 'sìne dìe'),
        ('rebus sic stantibus', 'rèbus sic stàntibus'),
        ('dies a quo', 'dìes a quo'),
    ],
    "importi_date_ore": [
        ('udienza del 18/12/2026', 'udienza del diciotto dicembre duemilaventisei'),
        ('udienza del 18/12/2026 alle 9:30', 'udienza del diciotto dicembre duemilaventisei alle nove e trenta'),
        ('il 1/1/2023', 'il primo gennaio duemilaventitré'),
        ('dal 1° al 31 agosto', 'dal primo al trentuno agosto'),
        ('1-31 agosto', 'dal primo al trentuno agosto'),
        ('ore 10:00', 'ore dieci'),
        ('alle 12.30', 'alle dodici e trenta'),
        ('€ 1.234,56', 'milleduecentotrentaquattro euro e cinquantasei centesimi'),
        ('euro 10.000,00', 'diecimila euro'),
        ('€ 518,00', 'cinquecentodiciotto euro'),
        ('1.500 euro', 'millecinquecento euro'),
        ('€ 1.000.000', 'un milione di euro'),
        ('€ 1', 'un euro'),
        ('€ 0,50', 'cinquanta centesimi'),
        ('interessi al 2,5%', 'interessi al due virgola cinque per cento'),
        ('IVA al 22%', 'IVA al ventidue per cento'),
        ('CPA 4%', 'CPA quattro per cento'),
        ('tasso BCE + 8 punti', 'tasso Bi Ci E più otto punti'),
        ('20 gg. liberi', 'venti giorni liberi'),
        ('entro 30 gg dalla notifica', 'entro trenta giorni dalla notifica'),
        ('termine di 60 giorni', 'termine di sessanta giorni'),
        ('pena da 3-5 anni', 'pena da tre a cinque anni'),
        ('1 anno', 'un anno'),
        ('valore di € 52.000,01', 'valore di cinquantaduemila euro e un centesimo'),
        ('12.03.2024', 'dodici marzo duemilaventiquattro'),
        ('interessi dello 0,5‰', 'interessi dello zero virgola cinque per mille'),
        ('anni 2023/2024', 'anni duemilaventitré duemilaventiquattro'),
        ('2° comma', 'secondo comma'),
        ('art. 6.1 CEDU', 'articolo sei punto uno della Convenzione europea dei diritti dell’uomo'),
        ('il 15/10/2026 scade il termine', 'il quindici ottobre duemilaventisei scade il termine'),
    ],
    "codici_riservati": [
        ('C.F. RSSMRA80A01H501Z', 'codice fiscale riportato per iscritto'),
        ('codice fiscale: RSSMRA80A01H501Z', 'codice fiscale riportato per iscritto'),
        ('IBAN IT60X0542811101000000123456', 'IBAN riportato per iscritto'),
        ('IBAN: IT60 X054 2811 1010 0000 0123 456', 'IBAN riportato per iscritto'),
        ('veicolo targato AB123CD', 'veicolo con targa riportata per iscritto'),
        ('targa AB 123 CD', 'targa riportata per iscritto'),
        ('P.IVA 01234567890', 'partita IVA riportata per iscritto'),
        ('PEC mario.rossi@pec.it', 'Posta elettronica certificata mario punto rossi chiocciola pec punto it'),
        ('tel. 080 5551234', 'telefono zero otto zero cinque cinque cinque uno due tre quattro'),
        ('https://www.normattiva.it/uri-res/N2Ls?urn:nir:stato:legge:1969-10-07;742~art1', ''),
        ('id 550e8400-e29b-41d4-a716-446655440000', 'id identificativo riportato per iscritto'),
    ],
    "segni_e_pause": [
        ('**Conclusione**\n- Il ricorso è ammissibile.\n- Il termine è di trenta giorni.', 'Conclusione. Il ricorso è ammissibile. Il termine è di trenta giorni.'),
        ('attore/ricorrente', 'attore o ricorrente'),
        ('e/o', 'e o'),
        ('Il termine (perentorio) decorre dalla notifica.', 'Il termine, perentorio, decorre dalla notifica.'),
        ('INAMMISSIBILE il ricorso', 'inammissibile il ricorso'),
        ('termine breve — trenta giorni', 'termine breve, trenta giorni'),
        ('pubblicazione. (art. 325 c.p.c.; art. 326 c.p.c.; art. 327 c.p.c.)', 'pubblicazione, articoli trecentoventicinque, trecentoventisei e trecentoventisette del codice di procedura civile.'),
        ('(art. 29 c.p.a.; art. 1 l. 742/1969)', 'articolo ventinove del codice del processo amministrativo; articolo uno della legge numero settecentoquarantadue del millenovecentosessantanove.'),
        ('Rossi & Bianchi', 'Rossi e Bianchi'),
        ('«appello»', 'appello'),
    ],
}

CASI = [(categoria, scritto, detto) for categoria, casi in LETTURE.items() for scritto, detto in casi]


def test_almeno_centocinquanta_casi_e_tutte_le_categorie():
    assert len(CASI) >= 150
    assert set(LETTURE) == {"articoli_e_codici", "suffissi_e_numerazioni", "fonti", "sentenze", "atti_e_processo", "latino",
                            "importi_date_ore", "codici_riservati", "segni_e_pause"}
    assert all(len(casi) >= 10 for casi in LETTURE.values())


@pytest.mark.parametrize("categoria,scritto,detto", CASI, ids=[f"{c}:{s[:40]}" for c, s, _ in CASI])
def test_lettura_per_categoria(categoria, scritto, detto):
    assert pronuncia(scritto) == detto


@pytest.mark.parametrize("categoria,scritto,detto", CASI, ids=[f"{c}:{s[:40]}" for c, s, _ in CASI])
def test_la_pronuncia_e_idempotente_e_senza_cifre(categoria, scritto, detto):
    assert pronuncia(detto) == detto
    assert not any(c.isdigit() for c in detto), "i numeri si dicono sempre per intero"


def test_esempi_dell_avvocato():
    assert pronuncia("art. 2051 c.c.") == "articolo duemilacinquantuno del codice civile."
    assert "quattrocentosettantatré bis punto trenta" in pronuncia("473-bis.30")
    assert pronuncia("co. 2") == "comma due"
    assert pronuncia("d.lgs. 30 marzo 2001, n. 165") == "decreto legislativo trenta marzo duemilauno, numero centosessantacinque"
    assert pronuncia("tasso BCE + 8 punti") == "tasso Bi Ci E più otto punti"
    assert pronuncia("20 gg. liberi") == "venti giorni liberi"


def test_codici_letti_solo_su_richiesta_esplicita():
    testo = "Codice fiscale RSSMRA80A01H501Z, IBAN IT60X0542811101000000123456, veicolo targato AB123CD."
    assert pronuncia(testo) == ("codice fiscale riportato per iscritto, IBAN riportato per iscritto, "
                                "veicolo con targa riportata per iscritto.")
    esteso = pronuncia(testo, per_esteso=True)
    assert "erre esse esse emme" in esteso and "targato a bi, uno due tre, ci di" in esteso
    assert "RSSMRA" not in esteso and "riportat" not in esteso
    assert lettera_per_lettera("AB123CD") == "a bi, uno due tre, ci di"
    assert codici_riservati("C.F. RSSMRA80A01H501Z") == "codice fiscale riportato per iscritto"


@pytest.mark.parametrize("domanda,atteso", [
    ("Qual è il codice fiscale di Mario Rossi?", True), ("Dimmi l'IBAN dello studio", True),
    ("Me lo detti lettera per lettera", True), ("Leggimi la targa del veicolo", True),
    ("Chi è il cliente della pratica Bianchi?", False), ("Quando scade il termine?", False), ("", False),
])
def test_richiesta_esplicita_di_un_codice(domanda, atteso):
    assert chiede_lettura_per_esteso(domanda) is atteso


@pytest.mark.parametrize("numero,detto", [
    (0, "zero"), (1, "uno"), (8, "otto"), (21, "ventuno"), (23, "ventitré"), (28, "ventotto"), (80, "ottanta"), (100, "cento"),
    (101, "centouno"), (108, "centootto"), (165, "centosessantacinque"), (180, "centottanta"), (473, "quattrocentosettantatré"),
    (1000, "mille"), (1942, "millenovecentoquarantadue"), (2001, "duemilauno"), (2051, "duemilacinquantuno"),
    (24418, "ventiquattromilaquattrocentodiciotto"), (1_000_000, "un milione"), (2_500_000, "due milioni cinquecentomila"),
])
def test_numeri_detti_per_intero(numero, detto):
    assert in_lettere(numero) == detto
    assert valore_parola(detto.replace(" ", "")) in (numero, None) or da_lettere(detto.split())[0] is not None


def test_dizionario_dichiarato_e_valido():
    assert dizionario.controlla() == []
    dati = dizionario.carica()
    assert len(dati["latino"]) >= 150 and len(dizionario.voci()) >= 180
    for nome in ("codici", "fonti", "organi", "provvedimenti", "sigle_processo", "abbreviazioni", "titoli", "latino", "suffissi"):
        assert dati[nome], nome


@pytest.mark.parametrize("voce", dizionario.carica()["latino"], ids=lambda v: v["scritto"])
def test_ogni_latinismo_del_dizionario_si_pronuncia_come_dichiarato(voce):
    assert pronuncia(f"Vale il principio {voce['scritto']} nel caso.") == f"Vale il principio {voce['detto']} nel caso."


@pytest.mark.parametrize("voce", [v for v in dizionario.voci() if not v.prima_di_numero and not v.prima_di_maiuscola],
                         ids=lambda v: v.scritto[0])
def test_ogni_sigla_del_dizionario_si_scioglie(voce):
    for forma in voce.scritto:
        detto = pronuncia(f"Secondo {forma} vale.")
        assert voce.detto.lower() in detto.lower(), (forma, detto)


@pytest.mark.parametrize("scritto,detto", [
    ("Domani ha 1 udienza e 2 scadenze.", "Domani ha un'udienza e due scadenze."),
    ("La prossima settimana ha 1 udienza, 1 appuntamento e 1 scadenza.",
     "La prossima settimana ha un'udienza, un appuntamento e una scadenza."),
    ("Lunedì 28 ha 1 scadenza.", "Lunedì ventotto ha una scadenza."),
])
def test_uno_davanti_al_nome_detto_come_al_telefono(scritto, detto):
    """Prova a voce del 25/12/2026: «ha 1 udienza» si diceva «una udienza»; al telefono si dice «un'udienza»,
    e «1 appuntamento» è «un appuntamento»."""
    assert pronuncia(scritto) == detto
