"""Fonti dell'Unione europea nella biblioteca e nella ricerca unica (30/11/2026).

- TUE, TFUE e Carta dei diritti fondamentali: versioni consolidate GUUE C 202 del 07/06/2016, pacchetto
  ``lex/normativa/integrazioni/biblioteca_20261130`` (testo dall'Ufficio delle pubblicazioni, link EUR-Lex);
- sigle e nomi degli atti UE nella ricerca unica, estremi «2016/679», link «Fonte ufficiale» verso EUR-Lex;
- Gazzetta, 2ª Serie speciale: CELEX dagli estremi ufficiali, collegamento al testo su EUR-Lex.
"""
import json
from pathlib import Path

import pytest

from lex.normativa.ue_trattati import PER_CHIAVE, TRATTATI, collegamento_eurlex, controlla_trattato, dividi_trattato
from lex.ricerca_unica.domanda import leggi_domanda
from lex.ricerca_unica.nomi_atti import PER_CHIAVE as ATTI
from lex.ricerca_unica.norme import collegamento_ufficiale
from pct.gazzetta.eurlex import celex_da_descrizione, url_eurlex

PACCHETTO = Path(__file__).resolve().parents[1] / "lex" / "normativa" / "integrazioni" / "biblioteca_20261130" / "atti"


def _righe(chiave):
    return [json.loads(r) for r in (PACCHETTO / f"{chiave}.jsonl").read_text(encoding="utf-8").splitlines() if r.strip()]


@pytest.mark.parametrize("chiave, articoli", [("tue", 55), ("tfue", 358), ("carta_ue", 54)])
def test_pacchetto_dei_trattati_completo_e_numerato(chiave, articoli):
    righe = _righe(chiave)
    assert [r["articolo"] for r in righe] == [str(n) for n in range(1, articoli + 1)]
    assert {r["urn"] for r in righe} == {PER_CHIAVE[chiave].urn}
    assert all(r["url"].startswith("https://eur-lex.europa.eu/legal-content/IT/TXT/?uri=CELEX:12016") for r in righe)
    assert all(r["testo"].startswith(f"Art. {r['articolo']}.") and len(r["testo"]) > 20 for r in righe)


def test_articoli_chiave_dei_trattati():
    tfue = {r["articolo"]: r for r in _righe("tfue")}
    assert "competente a pronunciarsi, in via pregiudiziale" in tfue["267"]["testo"]
    assert tfue["267"]["testo"].startswith("Art. 267. (ex articolo 234 del TCE)") and tfue["267"]["rubrica"] == ""
    carta = {r["articolo"]: r for r in _righe("carta_ue")}
    assert carta["47"]["rubrica"] == "Diritto a un ricorso effettivo e a un giudice imparziale"
    assert carta["8"]["rubrica"] == "Protezione dei dati di carattere personale"
    tue = {r["articolo"]: r for r in _righe("tue")}
    assert "Carta dei diritti fondamentali" in tue["6"]["testo"]


def test_divisione_di_un_trattato_minimo():
    html = ("<html><body><p class='doc-ti'>TRATTATO</p><p class='ti-section-1'>TITOLO I</p>"
            "<p class='ti-art'>Articolo 1</p><p class='sti-art'>(ex articolo 1 del TUE)</p><p class='normal'>Testo uno.</p>"
            "<p class='ti-art'>Articolo 2</p><p class='sti-art'>Rubrica due</p><p class='normal'>1. Primo.</p>"
            "<p class='doc-ti'>PROTOCOLLI</p><p class='ti-art'>Articolo 1</p><p class='normal'>protocollo</p></body></html>")
    from lex.normativa.ue_trattati import TrattatoUE

    atto = dividi_trattato(html, TrattatoUE("prova", "12016X/TXT", "PR", "Prova", 2))
    assert [a.testo for a in atto.articoli] == ["Art. 1. (ex articolo 1 del TUE) Testo uno.", "Art. 2. (Rubrica due). 1. Primo."]
    assert controlla_trattato(atto, TrattatoUE("prova", "12016X/TXT", "PR", "Prova", 2)) == []


@pytest.mark.parametrize("domanda, chiave, articolo", [
    ("art. 267 TFUE", "tfue", "267"), ("art. 19 TUE", "trattato_ue", "19"), ("art. 6 T.U.E.", "trattato_ue", "6"),
    ("art. 47 Carta dei diritti fondamentali", "carta_ue", "47"), ("carta di Nizza", "carta_ue", ""),
    ("art. 6 GDPR", "gdpr", "6"), ("regolamento privacy", "gdpr", ""), ("regolamento (UE) 2016/679 art. 17", "gdpr", "17"),
    ("Bruxelles I bis", "bruxelles_i_bis", ""), ("reg. UE 1215/2012", "bruxelles_i_bis", ""),
    ("regolamento Roma I", "roma_i", ""), ("reg. Roma II art. 4", "roma_ii", "4"),
    ("regolamento 2020/1784", "notifica_ue", ""), ("regolamento successioni", "successioni_ue", ""),
    ("Bruxelles II ter", "bruxelles_ii_ter", ""), ("decreto ingiuntivo europeo", "ingiunzione_ue", ""),
    ("reg. CE 1896/2006", "ingiunzione_ue", ""), ("controversie di modesta entità", "modesta_entita_ue", ""),
    ("regolamento insolvenza", "insolvenza_ue", ""), ("AI Act art. 5", "ai_act", "5"),
])
def test_atti_ue_riconosciuti(domanda, chiave, articolo):
    d = leggi_domanda(domanda)
    assert d.atto is ATTI[chiave] and d.articolo == articolo


def test_possessivo_tue_non_e_il_trattato():
    assert leggi_domanda("le tue spese legali").atto is None


def test_estremi_degli_atti_ue_nella_forma_d_uso():
    assert ATTI["gdpr"].estremi == "Reg. (UE) 2016/679"
    assert ATTI["gdpr"].urn == "urn:nir:unione.europea:regolamento:2016-04-27;679"
    assert ATTI["tfue"].urn == "urn:nir:unione.europea:trattato:2016-06-07;tfue" and ATTI["tfue"].estremi == "TFUE"


def test_fonte_ufficiale_eurlex_per_gli_atti_ue_normattiva_per_gli_italiani():
    assert collegamento_ufficiale("urn:nir:unione.europea:regolamento:2016-04-27;679", "6") == \
        "https://eur-lex.europa.eu/legal-content/IT/TXT/?uri=CELEX:32016R0679"
    assert collegamento_ufficiale(ATTI["tfue"].urn, "267") == "https://eur-lex.europa.eu/legal-content/IT/TXT/?uri=CELEX:12016E/TXT"
    assert collegamento_eurlex("urn:nir:unione.europea:regolamento:2006-12-12;1896").endswith("CELEX:32006R1896")
    assert "normattiva.it" in collegamento_ufficiale("urn:nir:stato:regio.decreto:1942-03-16;262", "2051")
    assert all(t.url.startswith("https://eur-lex.europa.eu/") for t in TRATTATI)


@pytest.mark.parametrize("descrizione, celex", [
    ("Regolamento delegato (UE) 2026/1560 della Commissione, che integra la direttiva 2013/34/UE", "32026R1560"),
    ("Regolamento (UE) 2022/2065 del Parlamento europeo e del Consiglio", "32022R2065"),
    ("Regolamento (CE) n. 1896/2006 del Parlamento europeo", "32006R1896"),
    ("Rettifica del regolamento (UE) n. 1215/2012 del Parlamento europeo", "32012R1215"),
    ("Rettifica della direttiva 2013/32/UE del Parlamento europeo", "32013L0032"),
    ("Direttiva (UE) 2024/1785 del Parlamento europeo", "32024L1785"),
    ("Decisione di esecuzione (UE) 2026/12 della Commissione", "32026D0012"),
    ("Decisione (PESC) 2026/77 del Consiglio", "32026D0077"),
    ("Raccomandazione (EU) 2023/2425 della Commissione", "32023H2425"),
    ("Decisione n. 1/2026 del comitato commerciale specializzato", ""),
    ("Decisione del garante europeo della protezione dei dati [2025/2608]", ""),
])
def test_celex_dagli_estremi_della_serie_ue(descrizione, celex):
    assert celex_da_descrizione(descrizione) == celex
    assert url_eurlex(celex) == (f"https://eur-lex.europa.eu/legal-content/IT/TXT/?uri=CELEX:{celex}" if celex else "")


def test_archivio_gazzetta_collega_la_serie_ue_e_toglie_gli_errori(tmp_path):
    from pct.gazzetta.archivio import ArchivioGazzetta

    archivio = ArchivioGazzetta(tmp_path / "gu.sqlite")
    with archivio._connetti() as conn:
        for i, (serie, descrizione) in enumerate([
            ("S2", "Regolamento (UE) 2024/1689 del Parlamento europeo e del Consiglio"),
            ("S2", "Decisione n. 1/2026 del comitato commerciale specializzato"),
            ("SG", "Regolamento (UE) 2024/1689 citato in una legge"),
        ]):
            atto_id = f"gu_{i:024x}"
            conn.execute("INSERT INTO atti (id, serie, numero_gu, data_gu, tipo, descrizione, url, url_sommario, posizione, "
                         "acquisito_il, interesse) VALUES (?, ?, '1', '2026-11-20', 'atto_ue', ?, "
                         "'https://www.gazzettaufficiale.it/x', '', ?, '2026-11-20', 1)", (atto_id, serie, descrizione, i))
            conn.execute("INSERT INTO testi_errori (id, tentativi, messaggio, quando) VALUES (?, 3, 'non pubblica', 'x')",
                         (atto_id,))
        conn.commit()
    esito = archivio.collega_eurlex(quando="2026-11-30T02:00:00")
    assert esito == {"esaminati": 2, "collegati": 1, "errori_tolti": 1}
    dati = archivio.testo(f"gu_{0:024x}")
    assert dati["celex"] == "32024R1689" and dati["url_eurlex"].endswith("CELEX:32024R1689")
    assert archivio.interesse_in_cifre()["testi_eurlex_utili"] == 1
    assert [a["id"] for a in archivio.atti_senza_testo(tentativi_massimi=5)] == [f"gu_{2:024x}", f"gu_{1:024x}"]


def test_voce_della_gazzetta_porta_il_link_eurlex_solo_per_la_serie_ue():
    from web.services.gazzetta_runtime import voce

    base = {"id": "gu_" + "0" * 24, "numero_gu": "90", "data_gu": "2026-11-16", "url_sommario": "", "intestazione": "",
            "tipo": "atto_ue", "url": "https://www.gazzettaufficiale.it/x"}
    s2 = voce({**base, "serie": "S2", "descrizione": "Regolamento delegato (UE) 2026/1560 della Commissione"})
    assert s2["eurlexUrl"] == "https://eur-lex.europa.eu/legal-content/IT/TXT/?uri=CELEX:32026R1560"
    assert voce({**base, "serie": "SG", "descrizione": "Regolamento (UE) 2026/1560"})["eurlexUrl"] == ""
