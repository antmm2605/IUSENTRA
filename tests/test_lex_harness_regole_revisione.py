"""Cinque regole di Lex corrette dopo la terza revisione giuridica della wiki: ogni regola è ancorata al testo vigente e
porta l'eccezione che prima mancava. Per ciascuna: i casi che devono scattare e i casi vicini che non devono."""
from __future__ import annotations

import pytest

from tests.lex_materie_casi import risposta


def _pulita(r) -> None:
    assert r is not None and not r.affermazioni_tolte and not r.citazioni_non_verificate, (r and r.affermazioni_tolte,
                                                                                         r and r.citazioni_non_verificate)


# ------------------------------------------------------------------ ricorso al TAR: sospensione feriale e fase cautelare
@pytest.mark.parametrize("frase", [
    "Il Comune ha notificato il diniego del permesso di costruire il 10/07/2026: entro quando va impugnato al TAR?",
    "Il Comune ha emesso un'ordinanza di demolizione notificata il 02/09/2026: entro quando va fatto il ricorso al TAR?",
])
def test_ricorso_tar_dice_che_il_cautelare_non_e_sospeso_in_agosto(frase):
    r = risposta(frase)
    _pulita(r)
    assert r.regola == "ricorso_tar"
    assert "non si applica però al procedimento cautelare" in r.testo and "appello cautelare" in r.testo
    assert "sessanta giorni" in r.testo


@pytest.mark.parametrize("frase", [
    "Hanno respinto la domanda di protezione internazionale: entro quando si ricorre?",          # non va al TAR
    "Voglio fare ricorso straordinario al Presidente della Repubblica contro il diniego del Comune.",
])
def test_ricorso_tar_non_scatta_nei_casi_vicini(frase):
    r = risposta(frase)
    assert r is None or r.regola != "ricorso_tar"


# ------------------------------------------------------------------ ricorso d'urgenza: art. 669-ter, secondo comma
@pytest.mark.parametrize("frase", [
    "Il vicino sta per abbattere il muro di confine: possiamo chiedere un provvedimento d'urgenza ex art. 700 c.p.c.?",
    "Serve un ricorso d'urgenza per un pregiudizio imminente e irreparabile: a quale giudice?",
])
def test_ricorso_700_indica_il_tribunale_se_il_merito_e_del_giudice_di_pace(frase):
    r = risposta(frase)
    _pulita(r)
    assert r.regola == "cau_700"
    assert "giudice di pace" in r.testo and "si propone al tribunale" in r.testo


@pytest.mark.parametrize("frase", [
    "Vogliamo chiedere il sequestro conservativo dei beni del debitore prima della causa.",
    "Il TAR ha respinto la sospensiva: come si impugna?",
])
def test_ricorso_700_non_scatta_nei_casi_vicini(frase):
    r = risposta(frase)
    assert r is None or r.regola != "cau_700"


# ------------------------------------------------------------------ garanzia di conformità: beni usati
AVVISO_USATO = "non inferiore a un anno"


@pytest.mark.parametrize("frase", [
    "La lavatrice comprata in negozio ha un difetto: quali rimedi ha il consumatore e in che termini?",
    "Il telefono acquistato da consumatore si è rotto dopo otto mesi: garanzia legale?",
    "L'auto usata comprata dal concessionario come consumatore ha un difetto al motore: cosa posso chiedere?",
])
def test_garanzia_di_conformita_avverte_sempre_dei_beni_usati(frase):
    """Qualunque delle tre regole gemelle risponda, l'avviso sui beni usati (art. 133, comma 4, cod. consumo) c'è."""
    r = risposta(frase)
    _pulita(r)
    assert r.regola in ("garanzia_conformita", "cons_garanzia", "cons_prodotto_difettoso")
    assert "usat" in r.testo and any(x in r.testo for x in (AVVISO_USATO, "non meno di un anno", "non sotto un anno")), r.regola


def test_le_due_regole_gemelle_della_garanzia_danno_lo_stesso_avviso():
    """Le due regole, eseguite sulla stessa domanda generica, portano la stessa frase sui beni usati, ancorata all'art. 133."""
    from datetime import date

    from lex.conoscenza import generatore

    frase = "Se il bene è usato, le parti possono aver limitato la responsabilità del venditore e la prescrizione fino a un " \
            "periodo non inferiore a un anno: va letto il contratto."
    for nome in ("garanzia_conformita", "cons_garanzia"):
        esito = generatore._esegui_regola(nome, ["Garanzia legale di conformità", "Il prodotto comprato ha un difetto."], date(2026, 11, 28))
        assert esito.analisi is not None, (nome, esito.errore)
        punti = [p for p in esito.analisi.punti() if p.testo == frase]
        assert punti, nome
        assert all(r.chiave == "dlgs206:133" for r in punti[0].rif) and not any(frase in t for t in esito.tolte), nome


def test_garanzia_di_conformita_non_scatta_per_la_vendita_fra_imprese():
    r = risposta("La nostra società ha comprato un macchinario da un'altra impresa e ha vizi: termini per la denuncia?")
    assert r is None or r.regola != "garanzia_conformita"


# ------------------------------------------------------------------ mediazione: materia non riconosciuta
def test_mediazione_senza_materia_non_conclude_che_non_serve():
    r = risposta("Prima di fare causa devo fare la mediazione obbligatoria?")
    _pulita(r)
    assert r.regola in ("mediazione_obbligatoria", "vg_mediazione")
    assert "non è condizione di procedibilità" not in r.testo
    # Lo strumento dice che la materia non è riconosciuta; la voce breve elenca subito le materie.
    assert ("La materia di questa lite non è stata riconosciuta" in r.testo or r.regola == "vg_mediazione") and "condominio" in r.testo


def test_mediazione_con_materia_riconosciuta_resta_obbligatoria():
    for frase in ("La lite riguarda un contratto di comodato: la mediazione è obbligatoria prima della causa?",
                  "Lite con la banca per un mutuo: devo fare la mediazione obbligatoria prima della causa?"):
        r = risposta(frase)
        _pulita(r)
        assert r.regola == "mediazione_obbligatoria"
        assert "Mediazione obbligatoria" in r.testo and "condizione di procedibilità" in r.testo
        assert "non è stata riconosciuta" not in r.testo


# ------------------------------------------------------------------ ordinanza-ingiunzione: sanzione applicata ed eccezione
@pytest.mark.parametrize("frase", [
    "Il prefetto ha notificato un'ordinanza-ingiunzione con la sospensione della patente: a quale giudice ci opponiamo?",
    "Ordinanza-ingiunzione dell'ispettorato del lavoro notificata il 03/11/2026: giudice e termine per l'opposizione?",
])
def test_ordinanza_ingiunzione_con_eccezione_del_codice_della_strada(frase):
    r = risposta(frase)
    _pulita(r)
    assert r.regola == "ordinanza_ingiunzione"
    assert "è stata applicata una sanzione diversa da quella pecuniaria" in r.testo
    assert "codice della strada" in r.testo and "resta il giudice di pace" in r.testo
    assert "non è solo pecuniaria" not in r.testo           # la vecchia formula guardava alla sanzione «prevista»


def test_ordinanza_ingiunzione_non_e_il_decreto_ingiuntivo():
    r = risposta("Ci hanno notificato un decreto ingiuntivo per fatture non pagate: come ci opponiamo?")
    assert r is None or r.regola != "ordinanza_ingiunzione"
