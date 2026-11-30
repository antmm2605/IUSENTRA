import pytest
from lex.harness.fattispecie.monitorio import giorni_opposizione
from lex.harness.http import payload_harness
from lex.risposte_certe import risposta_certa


def certa(domanda):
    risposta = risposta_certa(domanda)
    return risposta.testo if risposta else ""


@pytest.mark.parametrize(("frase", "giorni"), [
    ("Il decreto stabilisce quindici giorni per opporsi.", 15),
    ("Il provvedimento concede 25 giorni.", 25),
    ("Nel decreto per opporsi risultano ventotto giorni.", 28),
    ("Nel provvedimento leggo entro trentuno giorni è possibile opporsi.", 31),
    ("Il decreto fissa ventitré giorni.", 23),
])
def test_opposizione_durata_documentale(frase, giorni):
    assert giorni_opposizione(frase) == (giorni, True)


def test_durata_presente_ma_non_attribuita_al_decreto():
    assert giorni_opposizione("Dicono che posso proporre opposizione entro 25 giorni.") == (None, False)
    assert giorni_opposizione("Il decreto non stabilisce un termine di 25 giorni.") == (None, False)


def test_calcolo_usa_durata_del_provvedimento():
    q = ("Opposizione a decreto ingiuntivo: il decreto è stato notificato il 10 novembre 2026. "
         "Il provvedimento concede quindici giorni per opporsi. Entro quando?")
    p = payload_harness(q, risposta_certa=certa)
    assert p is not None
    assert "25/11/2026" in p["answer"]
    assert "21/12/2026" not in p["answer"]


def test_opposizione_usa_testo_archiviato_come_fonte(monkeypatch):
    from dataclasses import replace
    from lex.harness.fattispecie import monitorio

    fonte = monitorio.testo_norma("cpc:641")
    assert fonte is not None
    fonte_modificata = replace(fonte, testo=fonte.testo.replace(
        "nel termine di quaranta giorni", "nel termine di trentacinque giorni", 1,
    ))
    monkeypatch.setattr(monitorio, "testo_norma", lambda _chiave: fonte_modificata)
    assert monitorio.giorni_opposizione("Decreto ingiuntivo: qual è il termine?") == (35, False)


def test_opposizione_blocca_calcolo_senza_fonte_locale(monkeypatch):
    from lex.harness.fattispecie import monitorio

    monkeypatch.setattr(monitorio, "testo_norma", lambda _chiave: None)
    q = "Opposizione a decreto ingiuntivo notificato il 10/11/2026. Qual è la scadenza?"
    diretta = risposta_certa(q)
    assert "non è verificabile nell'archivio locale" in diretta.testo
    assert "40 giorni" not in diretta.testo
    assert "21/12/2026" not in diretta.testo
