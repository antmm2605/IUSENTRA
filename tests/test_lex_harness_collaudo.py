"""Collaudo di Lex sulla batteria di domande reali (tests/lex_collaudo/domande.json), con punteggio automatico.

Ogni risposta attesa è scritta come la scriverebbe l'avvocato, sulla norma vigente: conclusione, norme da citare,
espressioni vietate. La soglia di chiusura è il 90% di risposte corrette e nessuna norma non verificata.
"""
from __future__ import annotations

import re
from urllib.parse import urlsplit

import pytest

from lex.harness.http import payload_harness
from lex.harness.norme import ISTANTANEA
from tests.lex_collaudo.punteggio import carica, riepilogo, valuta

pytestmark = pytest.mark.skipif(not ISTANTANEA.is_file(), reason="istantanea delle norme non generata")


def _certa(domanda: str) -> str:
    from lex.risposte_certe import risposta_certa

    esito = risposta_certa(domanda)
    if esito is None:
        return ""
    fonti = "\n".join(f"- {f['title']}: {f['url']}" for f in esito.fonti)
    return esito.testo + (f"\n\nFonti:\n{fonti}" if fonti else "")


def _risposta(domanda: dict) -> tuple[str, bool]:
    payload = payload_harness(domanda["domanda"], risposta_certa=_certa)
    return (str(payload.get("answer") or "") if payload else ""), payload is None


def test_parere_caparra_confronta_i_rimedi_anche_senza_importo():
    payload = payload_harness(
        "Se ho versato una caparra confirmatoria e il venditore è inadempiente, quali rimedi posso scegliere?",
        risposta_certa=_certa,
    )
    risposta = payload["answer"]
    for espressione in ("Recesso", "doppio della caparra", "Adempimento", "risoluzione", "danno va provato", "1385"):
        assert espressione in risposta
    assert "Contratto preliminare di compravendita" not in risposta
    assert "Azione consigliata:" not in risposta


def test_caparra_confirmatoria_con_contratto_eseguito():
    payload = payload_harness(
        "C'è una caparra confirmatoria e il contratto è stato regolarmente eseguito. Che fine fa la caparra?",
        risposta_certa=_certa,
    )
    risposta = payload["answer"]
    assert "si restituisce" in risposta
    assert "si imputa" in risposta
    assert "condanna al pagamento del doppio" not in risposta


def test_querela_di_falso_chiesta_come_termine_nella_chat():
    payload = payload_harness("Entro quando posso proporre querela di falso nel giudizio civile?", risposta_certa=_certa)
    assert payload["lex_harness"]["rule"] == "istituto_senza_termine"
    assert "stato e grado" in payload["answer"] and "221" in payload["answer"]


def test_valore_domanda_distinto_dal_reddito_della_parte():
    payload = payload_harness(
        "La controparte ha un reddito di 75.000 euro. Voglio recuperare un credito di 9.000 euro. Quale giudice è competente?",
        risposta_certa=_certa,
    )
    risposta = payload["answer"]
    assert "9.000" in risposta
    assert "pagamento di 75.000" not in risposta


def test_reddito_senza_importo_chiesto_non_determina_competenza():
    payload = payload_harness(
        "La controparte dichiara un reddito di 75.000 euro. Quale giudice è competente per il mio credito?",
        risposta_certa=_certa,
    )
    assert payload["lex_harness"]["rule"] == "chiarimento_dati"
    assert "valore della causa" in payload["answer"]


@pytest.mark.parametrize(("domanda", "attesa", "prima_data"), [
    ("L'assemblea condominiale ha approvato la delibera il 10/11/2026. Ero assente. "
     "La delibera mi è stata comunicata il 16/11/2026. Entro quando posso impugnarla?",
     "16/12/2026", "10/12/2026"),
    ("Il Comune ha adottato un diniego amministrativo il 05/11/2026. "
     "Il provvedimento è stato notificato il 12/11/2026. Entro quando posso impugnarlo al TAR?",
     "11/01/2027", "04/01/2027"),
])
def test_il_termine_decorre_dal_fatto_rilevante(domanda, attesa, prima_data):
    payload = payload_harness(domanda, risposta_certa=_certa)
    assert payload is not None
    assert attesa in payload["answer"], payload["answer"]
    assert prima_data not in payload["answer"]


def test_batteria_almeno_90_per_cento_e_nessuna_norma_inventata():
    esiti = []
    for domanda in carica():
        testo, operativa = _risposta(domanda)
        esiti.append(valuta(domanda, testo, operativa=operativa))
    giuste = sum(1 for e in esiti if e.corretta)
    print(riepilogo(esiti))
    assert not [e.id for e in esiti if e.inventate], riepilogo(esiti)
    assert giuste / len(esiti) >= 0.9, riepilogo(esiti)


def test_ferrandina_risolto_per_intero():
    domanda = next(d for d in carica() if d["id"] == "ferrandina")
    testo, _ = _risposta(domanda)
    esito = valuta(domanda, testo)
    assert esito.corretta, esito
    for sezione in ("**Cosa ho capito**", "**Conclusione**", "**Come e perché**", "**Termini**", "**Cosa fare**",
                    "**Dubbi e dati da completare**", "**Norme applicate**", "**Bozza dell'atto**"):
        assert sezione in testo


def test_casi_avvocato_almeno_90_per_cento():
    from tests.lex_collaudo.punteggio import carica_casi, riepilogo_casi, valuta_caso

    esiti = []
    for caso in carica_casi():
        payload = payload_harness(caso["domanda"], risposta_certa=_certa)
        esiti.append(valuta_caso(caso, str(payload.get("answer") or "") if payload else ""))
    print(riepilogo_casi(esiti))
    assert all(e.criteri["inventate"] for e in esiti), riepilogo_casi(esiti)
    assert sum(1 for e in esiti if e.corretto) / len(esiti) >= 0.9, riepilogo_casi(esiti)


def test_data_breach_distingue_obblighi_di_titolare_e_responsabile():
    titolare = payload_harness(
        "Come titolare del trattamento ho appreso oggi di un data breach. Quanto tempo ho per notificare al Garante?"
    )["answer"]
    assert "entro 72 ore da quando viene a conoscenza" in titolare
    assert "salvo che sia improbabile un rischio" in titolare
    assert "spiega i motivi" in titolare
    assert "comunicazione pubblica" in titolare
    fonti = (urlsplit(url) for url in re.findall(r"https://[^\s)>]+", titolare))
    assert any(fonte.scheme == "https" and fonte.hostname == "eur-lex.europa.eu" for fonte in fonti)

    responsabile = payload_harness(
        "Sono il responsabile del trattamento e ho appena scoperto un data breach. A chi devo comunicarlo?"
    )["answer"]
    assert "informa il titolare senza ingiustificato ritardo" in responsabile
    assert "entro 72 ore" not in responsabile


def test_contributo_unificato_lavoro_separa_reddito_e_valore_della_causa():
    from lex.risposte_certe import risposta_certa

    q = "Contributo unificato per causa di lavoro con valore della causa di 75.000 euro"
    assert "€ 0,00" in risposta_certa(q + " e reddito imponibile di 25.000 euro").testo
    assert "€ 0,00" in risposta_certa("Contributo unificato lavoro, valore 75.000 e reddito imponibile 25.000").testo
    assert "indica il reddito imponibile" in risposta_certa(q).testo
    assert "€ 75.000,00" in risposta_certa(q + " e reddito imponibile di 50.000 euro").testo
    assert "mi servono il valore della causa" in risposta_certa(
        "Contributo unificato per causa di lavoro, il reddito imponibile è 50.000 euro"
    ).testo


def test_scadenza_scheda_richiede_una_decorrenza_univoca_e_non_negata():
    from lex.harness.fatti import leggi_fatti
    from lex.harness.fattispecie.schede import Scadenza, _calcola

    scadenza = Scadenza("test", 15, "giorni", r"notificat[a-z]*", ())
    assert _calcola(scadenza, leggi_fatti("Provvedimento notificato il 10/11/2026.")) is not None
    assert _calcola(scadenza, leggi_fatti("Provvedimento non notificato il 10/11/2026.")) is None
    assert _calcola(scadenza, leggi_fatti(
        "Provvedimento notificato il 10/11/2026. Provvedimento notificato il 12/11/2026."
    )) is None


def test_un_atto_raccontato_non_diventa_una_richiesta_di_redazione():
    from lex.harness.comprensione import comprendi

    assert comprendi("Il collega ha preparato una comparsa di costituzione. Entro quando va depositata?").tipo == "termine"
    assert comprendi("Ho un dubbio sul precetto. Puoi preparare un'opposizione?").tipo == "redazione"


def test_opposizione_calcola_sul_termine_del_decreto():
    from lex.risposte_certe import risposta_certa

    q = ("Opposizione a decreto ingiuntivo notificato il 10/11/2026. "
         "Il decreto fissa venti giorni. Entro quando?")
    assert "30/11/2026" in risposta_certa(q).testo
    assert "30/11/2026" in payload_harness(q, risposta_certa=_certa)["answer"]


def test_opposizione_con_termine_ridotto_chiede_la_durata():
    from lex.risposte_certe import risposta_certa

    q = ("Opposizione a decreto ingiuntivo notificato il 10/11/2026. "
         "Il termine è ridotto. Entro quando?")
    for answer in (risposta_certa(q).testo, payload_harness(q, risposta_certa=_certa)["answer"]):
        assert "numero di giorni esattamente indicato nel decreto" in answer
        assert "21/12/2026" not in answer


def test_memorie_usano_udienza_differita_anziche_data_della_comunicazione():
    from lex.risposte_certe import risposta_certa

    domanda = (
        "Udienza fissata al 20/04/2027. Udienza differita al 11/05/2027. "
        "Il decreto è stato comunicato il 15/01/2027. Quali sono le scadenze delle memorie integrative?"
    )
    certa = risposta_certa(domanda).testo
    harness = payload_harness(domanda, risposta_certa=_certa)["answer"]
    for risposta in (certa, harness):
        assert "11/05/2027" in risposta
        assert "31/03/2027" in risposta
        assert "computo a giorni pieni giovedì 01/04/2027" in risposta
        assert "15/01/2027" not in risposta
    assert "data originaria" in certa
    assert "70 giorni prima" not in certa


@pytest.mark.parametrize("domanda", [
    "Opposizione a decreto ingiuntivo. La notifica del decreto si è perfezionata il 10/11/2026. "
    "Il decreto fissa 20 giorni. Entro quando?",
    "Opposizione a decreto ingiuntivo notificato il 10/11/2026. "
    "Il giudice ha assegnato nel decreto un termine di 20 giorni. Entro quando?",
    "Il decreto ingiuntivo mi è stato notificato il 10/11/2026 e nel provvedimento leggo: "
    "«entro venti giorni può essere proposta opposizione». Qual è la scadenza?",
])
def test_termine_opposizione_riconosce_formulazioni_equivalenti(domanda):
    risposta = payload_harness(domanda, risposta_certa=_certa)
    assert risposta is not None
    assert "30/11/2026" in risposta["answer"]
    assert "21/12/2026" not in risposta["answer"]


def test_citazione_articolo_21_cpc_nella_chat():
    from lex.orchestrator_http import _harness_http_payload

    payload = _harness_http_payload("art. 21 c.p.c.", attachments=[], data={})
    assert payload is not None
    assert "diritti reali" in payload["answer"].lower()
    assert any("normattiva" in fonte["url"] for fonte in payload["sources"])


def test_citazione_articolo_separata_da_una_domanda_applicativa():
    from lex.testi_ufficiali import riconosci_articolo

    assert riconosci_articolo("art. 21 c.p.c.", solo_citazione=True)
    assert riconosci_articolo("art. 21 c.p.c. quale foro se vendo casa?", solo_citazione=True) is None


def test_pagamento_effettivo_distinto_dal_vizio_formale_ipotetico():
    from lex.harness.http import payload_harness

    payload = payload_harness(
        "Il debitore ha pagato integralmente dopo la formazione del titolo, prima della notifica del precetto. "
        "Il creditore notifica ugualmente il precetto. Quale opposizione è pertinente e che cosa cambierebbe "
        "se si contestasse soltanto un vizio formale del precetto? Indica fatti da provare e norme."
    )
    assert payload["lex_harness"]["rule"] == "distinzione_opposizioni_esecutive"
    assert "art. 615 c.p.c." in str(payload)
    assert "art. 617 c.p.c." in str(payload)


def test_rinvio_ue_distingue_validita_e_interpretazione():
    from lex.harness.http import payload_harness

    payload = payload_harness(
        "Un giudice civile di ultimo grado ritiene rilevante un dubbio sulla validità di un regolamento UE. "
        "Distingui validità e interpretazione e spiega quando deve rivolgersi alla CGUE."
    )
    assert payload["lex_harness"]["rule"] == "rinvio_pregiudiziale_ue"
    assert "61985CJ0314" in str(payload)
    assert "62019CJ0561" in str(payload)


def test_istanza_congiunta_di_trattazione_scritta_restituisce_una_bozza(monkeypatch):
    from lex import testi_ufficiali
    from lex.harness.http import payload_harness

    monkeypatch.setattr(testi_ufficiali, "risposta_articolo", lambda *args, **kwargs: {
        "tipo": "testo_articolo",
        "testo": "Se lo richiedono tutte le parti costituite.",
        "fonti": [],
    })
    payload = payload_harness(
        "Stendi una bozza sintetica di istanza di trattazione scritta ex art. 127-ter c.p.c. "
        "Le parti concordano e chiedono al giudice la sostituzione della prossima udienza."
    )
    assert payload["lex_harness"]["rule"] == "bozza_istanza_trattazione_scritta"
    assert "[numero/anno]" in str(payload)
    assert "provvedimento" in str(payload)
