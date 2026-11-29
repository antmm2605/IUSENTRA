"""Schede penali: giudice e rito dalla pena scritta, competenze nominate, termini di querela e lacune dichiarate
(lex/conoscenza/penale.py).

Le regole misurate sono quelle del c.p.p. vigente: art. 5 (corte di assise: ergastolo o reclusione non inferiore nel
massimo a ventiquattro anni), art. 33-bis (collegiale: reclusione superiore nel massimo a dieci anni; capo I del titolo II
del libro II c.p.), art. 33-ter (monocratico negli altri casi), art. 550 (citazione diretta: contravvenzioni, multa,
reclusione non superiore nel massimo a quattro anni); art. 124 c.p. (querela entro tre mesi salvo termine proprio).
"""
from __future__ import annotations

import pytest

from lex.conoscenza import penale
from lex.conoscenza.penale import Cornice, giudice_dalla_cornice


@pytest.fixture(autouse=True)
def _senza_archivio_vivo(monkeypatch):
    monkeypatch.setenv("LEX_HARNESS_ARCHIVIO_VIVO", "0")
    monkeypatch.setenv("LEX_HARNESS_GIURISPRUDENZA", "0")


def _cornice(specie: str, massimo: float | None = None, detta: str = "") -> Cornice:
    return Cornice("fatto base", "e' punito con …", specie, massimo, detta)


@pytest.mark.parametrize(("specie", "massimo", "detta", "giudice", "diretta", "norma"), [
    ("ergastolo", None, "", "corte di assise", "no", "cpp:5"),
    ("reclusione", 24.0, "ventiquattro anni", "corte di assise", "no", "cpp:5"),
    # Oltre dieci anni nel massimo il collegiale (art. 33-bis, comma 2); dieci anni esatti restano al monocratico.
    ("reclusione", 12.0, "dodici anni", "tribunale in composizione collegiale", "no", "cpp:33bis"),
    ("reclusione", 10.0, "dieci anni", "tribunale in composizione monocratica", "no", "cpp:33ter"),
    # Quattro anni esatti: citazione diretta (art. 550, comma 1: «non superiore nel massimo a quattro anni»).
    ("reclusione", 4.0, "quattro anni", "tribunale in composizione monocratica", "sì", "cpp:550"),
    ("reclusione", 0.5, "sei mesi", "tribunale in composizione monocratica", "sì", "cpp:550"),
    ("arresto", None, "", "tribunale in composizione monocratica", "sì", "cpp:550"),
    ("ammenda", None, "", "tribunale in composizione monocratica", "sì", "cpp:550"),
    ("multa", None, "", "tribunale in composizione monocratica", "sì", "cpp:550"),
])
def test_giudice_e_citazione_diretta_dalla_pena_massima(specie, massimo, detta, giudice, diretta, norma):
    ragionamento, rif = giudice_dalla_cornice(_cornice(specie, massimo, detta))
    assert giudice in ragionamento and f"citazione diretta: {diretta}" in ragionamento
    assert norma in {r.chiave for r in rif}
    if detta:
        assert f"reclusione fino a {detta}" in ragionamento


def test_reclusione_senza_massimo_letto_non_da_un_giudice():
    # «non inferiore a …» senza massimo: la pena non si legge, nessun giudice inventato.
    assert giudice_dalla_cornice(_cornice("reclusione", None)) is None


def test_ergastolo_ricorda_il_tentativo_e_l_esclusione_del_tentato_omicidio():
    ragionamento, rif = giudice_dalla_cornice(_cornice("ergastolo"))
    assert "non inferiore a dodici anni (art. 56 c.p.)" in ragionamento and "tentato omicidio" in ragionamento
    assert any(r.chiave == "cp:56" for r in rif)


@pytest.mark.parametrize(("chiave", "motivo"), [
    ("cp:270", "personalità dello Stato"),
    ("cp:331", "primo comma"),
    ("cp:600bis", "da 600-bis a 600-sexies"),
    # Adulterio: dichiarato illegittimo per intero da Corte cost. 126/1968 e 147/1969.
    ("cp:559", "illegittimo per intero (Corte cost. n. 126/1968 e n. 147/1969)"),
    ("cp:640", "Corte costituzionale"),
    ("cp:584", "la morte è evento del fatto"),
])
def test_competenza_dalla_pena_resta_lacuna_quando_la_legge_rinvia_altrove(chiave, motivo):
    voci, spiegazione = penale.competenza_dalla_pena(chiave)
    assert voci == [] and motivo in spiegazione


def test_furto_monocratico_con_citazione_diretta_e_peculato_al_collegiale():
    voci, motivo = penale.competenza_dalla_pena("cp:624")
    assert motivo == "" and len(voci) == 1
    testo = voci[0][0].testo
    assert "fino a tre anni" in testo and "tribunale in composizione monocratica; citazione diretta: sì" in testo
    voci, _ = penale.competenza_dalla_pena("cp:314")
    assert "lett. b), c.p.p. → tribunale in composizione collegiale, qualunque sia la pena" in voci[0][0].testo


def test_testo_assente_o_pene_per_lettere_non_si_leggono():
    assert penale._corpo("cp:99999") == ""
    assert penale.cornici("cp:99999") == ([], True)
    # Art. 604-bis c.p.: pene diverse per le lettere a) e b) dello stesso comma.
    assert penale.cornici("cp:604bis") == ([], True)


def test_scheda_senza_articoli_del_codice_penale_non_ha_voci_penali():
    assert penale.punti_penali(["cc:1453", "cpc:633"]) == ([], [])


def test_querela_termine_proprio_regola_generale_e_ammonimento():
    voci, lacune = penale.punti_penali(["cp:575", "cp:589", "cp:612bis", "cp:609septies", "cp:581"])
    testi = [(sezione, p.testo) for sezione, p, _e in voci]
    # Termine proprio della querela: sei mesi per gli atti persecutori, dodici per la violenza sessuale.
    sei_mesi = "art. 612-bis c.p., termine della querela: Il termine per la proposizione della querela è di sei mesi."
    assert ("termini", sei_mesi) in testi
    assert any(s == "termini" and t.startswith("art. 609-septies c.p., termine della querela") and "dodici mesi" in t
               for s, t in testi)
    # I tre mesi dell'art. 124 c.p. valgono solo per chi non ha un termine suo (le percosse, art. 581).
    generale = [t for s, t in testi if s == "termini" and t.startswith("Querela (")]
    assert generale and generale[0].startswith("Querela (art. 581 c.p.): va proposta entro tre mesi")
    assert "612-bis" not in generale[0] and "609-septies" not in generale[0]
    # Competenza nominata: le percosse sono del giudice di pace (art. 4, comma 1, lett. a, d.lgs. 274/2000).
    assert any("art. 581 c.p.: competenza del giudice di pace" in t for s, t in testi if s == "giudice_rito")
    # Ammonimento del questore: procedibilità d'ufficio (art. 8, comma 4, d.l. 11/2009).
    assert any("già ammonito dal questore" in t and "d.l. 11/2009" in t for s, t in testi if s == "presupposti")
    # Omicidio (pena «non inferiore a ventuno anni»): lacuna dichiarata, nessun giudice calcolato.
    assert any(x.startswith("Sezione incompleta") and "art. 575 c.p." in x for x in lacune)
    assert not any(s == "giudice_rito" and t.startswith("art. 575 c.p.") for s, t in testi)
    # Omicidio colposo: fatto base letto, le altre ipotesi restano «scritte solo in parte».
    assert any(x.startswith("Competenza dalla pena scritta solo in parte") and "art. 589 c.p." in x for x in lacune)
