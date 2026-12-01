import pytest

from lex.harness.http import payload_harness
from lex.risposte_certe import risposta_certa


def certa(domanda):
    risposta = risposta_certa(domanda)
    return risposta.testo if risposta else ""


@pytest.mark.parametrize("domanda,riscontro", [
    ("Il debitore ha già proposto opposizione a decreto ingiuntivo. "
     "Assisto il creditore opposto. Qual è la prossima fase?", "Per il creditore opposto"),
    ("L'opposizione a decreto ingiuntivo è già stata depositata. "
     "Il decreto era notificato il 10/11/2026. Cosa occorre fare adesso?", "L'opposizione risulta già introdotta"),
])
def test_giudizio_pendente_non_viene_trattato_come_opposizione_da_proporre(domanda, riscontro):
    risposta = payload_harness(domanda, risposta_certa=certa)
    assert risposta["lex_harness"]["rule"] == "giudizio_opposizione_pendente"
    assert riscontro in risposta["answer"]
    assert "Somma ingiunta" not in risposta["answer"]
    assert riscontro in risposta_certa(domanda).testo


def test_creditore_chiede_il_termine_del_debitore():
    domanda = ("Ho notificato il 10/11/2026 un decreto ingiuntivo come creditore. "
               "Il decreto fissa venti giorni. Qual è il termine di opposizione del debitore?")
    risposta = payload_harness(domanda, risposta_certa=certa)
    assert "30/11/2026" not in risposta["answer"]
    assert "perfezionamento della notificazione del decreto per il destinatario" in risposta["answer"]

    confermata = domanda.replace(
        "Ho notificato il 10/11/2026 un decreto ingiuntivo come creditore.",
        "Il decreto ingiuntivo risulta notificato al debitore il 10/11/2026. Agisco come creditore.",
    )
    risposta = payload_harness(confermata, risposta_certa=certa)
    assert "30/11/2026" in risposta["answer"]
    assert "Rimedio:" not in risposta["answer"]
