"""Fatti di merito dei documenti (pct/archivio_letture/estrazione_merito.py) e loro racconto nella bozza.

Testi costruiti sui tipi di documento più comuni dei fascicoli (supplenze, diffida per la carta del docente, risposta
dell'amministrazione, sentenza, decreto ingiuntivo, verbale, fattura); nomi e dati fittizi.
"""
from __future__ import annotations

from pct.archivio_letture.estrazione_merito import estrai_merito

CONTRATTO = """MINISTERO DELL'ISTRUZIONE E DEL MERITO
Istituto Comprensivo Statale "G. Verdi" di Novara
CONTRATTO INDIVIDUALE DI LAVORO A TEMPO DETERMINATO
Anno scolastico 2024/25
Tra il Dirigente scolastico e la sig.ra Maria Bianchi, si stipula il presente contratto per supplenza fino al termine delle
attività didattiche, in qualità di docente di scuola secondaria, classe di concorso A022, per n. 18 ore settimanali,
dal 12/09/2024 al 30/06/2025.
"""
DIFFIDA = """Avv. Laura Verdi
Al Ministero dell'Istruzione e del Merito
Torino, 17/03/2026
Oggetto: Richiesta pagamento annualità "Carta del docente" - Maria Bianchi
Il sottoscritto difensore, per conto della prof.ssa Maria Bianchi, diffida e mette in mora codesta Amministrazione ad
attribuire la carta elettronica per l'aggiornamento e la formazione per gli anni scolastici 2022/23, 2023/24 e 2024/25,
entro e non oltre trenta giorni dal ricevimento della presente.
Distinti saluti.
"""
RISPOSTA = """Ufficio Scolastico Regionale per il Piemonte
Roma, 20/04/2026
In riscontro alla diffida del 17/03/2026, si comunica che la carta del docente non spetta ai docenti con contratto di
supplenza fino al termine delle attività didattiche per gli anni anteriori al 2023.
"""
SENTENZA = """TRIBUNALE DI VICENZA - SEZIONE LAVORO
SENTENZA
... motivi della decisione ...
P.Q.M.
Il Giudice del lavoro, definitivamente pronunciando, accoglie il ricorso e condanna il Ministero ad attribuire la carta
elettronica per gli anni scolastici indicati, con spese compensate.
"""
DECRETO = """TRIBUNALE DI TORINO
DECRETO INGIUNTIVO
ingiunge a Beta Impianti S.p.A. di pagare al ricorrente la somma di € 15.000,00 oltre interessi.
"""
FATTURA = """Alfa Costruzioni S.r.l.
Fattura n. 12/2026 del 10/01/2026
Totale documento € 15.000,00
"""
VERBALE = """VERBALE DI CONCILIAZIONE del 05/02/2026
Le parti, comparse davanti alla commissione, raggiungono l'accordo.
"""


def _uno(testo, nome="", origine="nativo", **kw):
    fatti = estrai_merito(testo, origine=origine, nome=nome, **kw)
    assert len(fatti) == 1, fatti
    return fatti[0]


def test_contratto_di_supplenza():
    f = _uno(CONTRATTO, "Contratto 24-25.PDF")
    assert f.categoria == "evento" and f.campo == "merito_contratto" and f.verifica == "verificata"
    assert f.valore == "2024-09-12|2025-06-30"
    for parte in ("a tempo determinato", "anno scolastico 2024/2025", "supplenza fino al termine delle attività didattiche",
                  "docente di scuola secondaria", "classe di concorso A022", "Istituto Comprensivo Statale",
                  "dal 12/09/2024 al 30/06/2025"):
        assert parte in f.etichetta, (parte, f.etichetta)
    assert any(p["codice"] == "ancora_merito" for p in f.prove)


def test_diffida_con_oggetto_richiesta_e_termine():
    f = _uno(DIFFIDA, "Lettera di diffida Carta Docenti.PDF")
    assert f.campo == "merito_diffida" and f.valore == "2026-03-17"
    assert f.etichetta.startswith("Diffida e messa in mora del 17/03/2026, oggetto: «Richiesta pagamento annualità")
    assert "diffida e mette in mora codesta Amministrazione" in f.etichetta and "(termine di 30 giorni)" in f.etichetta


def test_risposta_dell_amministrazione():
    f = _uno(RISPOSTA, "Nota USR.pdf")
    assert f.campo == "merito_risposta" and f.valore == "2026-04-20"
    assert "In riscontro alla diffida del 17/03/2026" in f.etichetta


def test_sentenza_decreto_verbale_fattura():
    assert "accoglie il ricorso e condanna il Ministero" in _uno(SENTENZA, "Sentenza.pdf").etichetta
    decreto = _uno(DECRETO, "Decreto ingiuntivo.pdf")
    assert decreto.campo == "merito_decreto_ingiuntivo" and decreto.valore == "15.000,00"
    fattura = _uno(FATTURA, "Fattura 12.pdf")
    assert fattura.etichetta == "Fattura n. 12/2026 del 10/01/2026, totale € 15.000,00"
    verbale = _uno(VERBALE, "verbale.pdf")
    assert verbale.etichetta == "Verbale di conciliazione del 05/02/2026"


def test_ocr_senza_seconda_lettura_resta_da_confermare_e_con_pagina():
    testo = "Pagina uno\f" + CONTRATTO
    f = _uno(testo, "Contratto.pdf", origine="ocr")
    assert f.verifica == "plausibile"
    assert {"codice": "pagina", "esito": "ok", "dettaglio": "2"} in f.prove
    concorde = _uno(testo, "Contratto.pdf", origine="ocr", testo_secondario=CONTRATTO)
    assert concorde.verifica == "verificata"


def test_nessun_fatto_senza_ancora_e_negli_atti_di_parte():
    assert estrai_merito("Documento senza contenuti rilevanti.", origine="nativo", nome="nota.pdf") == []
    ricorso = "RICORSO EX ART. 414 C.P.C.\nCon diffida del 17/03/2026 la ricorrente ha chiesto il pagamento."
    assert estrai_merito(ricorso, origine="nativo", nome="Ricorso.pdf") == []
    contratto_senza_periodo = "CONTRATTO INDIVIDUALE DI LAVORO A TEMPO DETERMINATO\nAnno scolastico 2024/25"
    assert estrai_merito(contratto_senza_periodo, origine="nativo", nome="Contratto.pdf") == []


def test_il_motore_documenti_legge_i_fatti_di_merito():
    from pct.archivio_letture.collaudo import Contesto
    from pct.archivio_letture.motore_documenti import VERSIONE_MOTORE_DOCUMENTI, VERSIONI_MOTORE_DOCUMENTI_COMPATIBILI, leggi_testo

    fatti = leggi_testo(DIFFIDA, origine="nativo", contesto=Contesto(), nome="Lettera di diffida.pdf")
    assert any(f.campo == "merito_diffida" for f in fatti)
    assert VERSIONE_MOTORE_DOCUMENTI.endswith("+merito:v1")
    assert VERSIONE_MOTORE_DOCUMENTI in VERSIONI_MOTORE_DOCUMENTI_COMPATIBILI  # nessuna rilettura generale


def test_rilettura_mirata_delle_sole_fonti_di_merito():
    from pct.archivio_letture.riletture_mirate import oggetti_da_rileggere
    from pct.registro_letture.fatti_repository import Fatto

    contratto = Fatto(categoria="evento", campo="natura_documentale", valore="contratto_lavoro", tipo="documento", oggetto_id="D1")
    altro = Fatto(categoria="data", campo="deposito", valore="2026-05-12", tipo="documento", oggetto_id="D2", contesto="deposito")
    vecchia = "motore-documenti.v16+ricevuta-xml:v1"
    esito = oggetti_da_rileggere([contratto, altro], {("documento", "D1"): vecchia, ("documento", "D2"): vecchia})
    assert set(esito) == {("documento", "D1")} and "merito" in esito[("documento", "D1")]
    assert oggetti_da_rileggere([contratto], {("documento", "D1"): vecchia + "+merito:v1"}) == {}


def test_il_fatto_della_bozza_racconta_i_fatti_in_ordine_con_i_documenti():
    from lex.bozza_narrativa import racconto_di_merito

    fatti = [{"data": "2026-04-20", "etichetta": "Nota di risposta del 20/04/2026", "documento": "Nota USR.pdf", "pagina": ""},
             {"data": "2024-09-12", "etichetta": "Contratto di lavoro a tempo determinato dal 12/09/2024 al 30/06/2025",
              "documento": "Contratto 24-25.PDF", "pagina": "1"},
             {"data": "2026-03-17", "etichetta": "Diffida e messa in mora del 17/03/2026", "documento": "Diffida.pdf", "pagina": ""}]
    testo, documenti = racconto_di_merito(fatti, ["Sentenza.pdf", "Diffida.pdf"])
    assert testo.splitlines() == [
        "1. Contratto di lavoro a tempo determinato dal 12/09/2024 al 30/06/2025 (doc. 1, pag. 1).",
        "2. Diffida e messa in mora del 17/03/2026 (doc. 2).",
        "3. Nota di risposta del 20/04/2026 (doc. 3)."]
    assert documenti == ["Contratto 24-25.PDF", "Diffida.pdf", "Nota USR.pdf", "Sentenza.pdf"]
