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


def _prova(fatto, codice):
    return next((p["dettaglio"] for p in fatto.prove if p["codice"] == codice), None)


def test_contratto_di_supplenza_con_anno_periodo_e_frase_intera():
    f = _uno(CONTRATTO, "Contratto 24-25.PDF")
    assert f.categoria == "evento" and f.campo == "merito_contratto" and f.verifica == "verificata"
    assert f.valore == "2024-09-12|2025-06-30"
    assert f.valore_letto == ("Contratto di lavoro a tempo determinato per l'anno scolastico 2024/2025, supplenza fino al termine "
                        "delle attività didattiche, in qualità di docente di scuola secondaria, classe di concorso A022, presso "
                        "Istituto Comprensivo Statale \"G. Verdi\" di Novara, dal 12/09/2024 al 30/06/2025.")
    assert _prova(f, "data_fatto") == "2024-09-12" and _prova(f, "pagina") == "1"
    assert f.etichetta == "Contratto a.s. 2024/2025"


def test_contratto_senza_periodo_resta_contratto_e_non_diventa_lettera():
    testo = ("Oggetto: contratto individuale di lavoro a tempo determinato stipulato tra il Dirigente scolastico e il docente\n"
             "CONTRATTO INDIVIDUALE DI LAVORO A TEMPO DETERMINATO\nAnno scolastico 2025/26\n"
             "presso Istituto d'Istruzione Superiore \"L. Da Vinci\" di Borgomanero in virtù dell'allegato decreto")
    f = _uno(testo, "Contratto 25-26.pdf")
    assert f.campo == "merito_contratto" and "anno scolastico 2025/2026" in f.valore_letto
    assert "in virt" not in f.valore_letto and f.valore_letto.endswith("Borgomanero.")


def test_diffida_con_oggetto_richiesta_intera_e_anni():
    f = _uno(DIFFIDA, "Lettera di diffida Carta Docenti.PDF")
    assert f.campo == "merito_diffida" and _prova(f, "data_fatto") == "2026-03-17" and f.verifica == "verificata"
    assert f.valore_letto.startswith("Diffida e messa in mora del 17/03/2026 avente ad oggetto «Richiesta pagamento annualità")
    assert "per gli anni scolastici 2022/23, 2023/24 e 2024/25, entro e non oltre trenta giorni dal ricevimento della presente»" in f.valore_letto
    assert f.valore_letto.endswith(".")


def test_risposta_dell_amministrazione_con_frase_intera():
    f = _uno(RISPOSTA, "Nota USR.pdf")
    assert f.campo == "merito_risposta" and _prova(f, "data_fatto") == "2026-04-20"
    assert f.valore_letto.startswith("Con nota del 20/04/2026 l'amministrazione ha risposto: «In riscontro alla diffida del 17/03/2026")
    assert f.valore_letto.endswith("per gli anni anteriori al 2023».")


def test_sentenza_della_causa_decreto_verbale_fattura():
    sentenza = _uno(SENTENZA.replace("condanna il Ministero", "condanna il Ministero in favore di Maria Bianchi"), "Sentenza.pdf", cliente="Bianchi Maria")
    assert sentenza.campo == "merito_decisione" and "accoglie il ricorso e condanna il Ministero" in sentenza.valore_letto
    decreto = _uno(DECRETO, "Decreto ingiuntivo.pdf")
    assert decreto.campo == "merito_decreto_ingiuntivo" and "€ 15.000,00" in decreto.valore_letto
    assert _uno(FATTURA, "Fattura 12.pdf").valore_letto == "Fattura n. 12/2026 del 10/01/2026, per un totale di € 15.000,00."
    assert _uno(VERBALE, "verbale.pdf").valore_letto == "Verbale di conciliazione del 05/02/2026."


def test_precedenti_allegati_esclusi():
    oscurato = SENTENZA.replace("condanna il Ministero", "condanna il Ministero in favore della ricorrente XXXXX XXXX")
    assert estrai_merito(oscurato, origine="nativo", nome="Sentenza_Tribunale_Vicenza.pdf") == []
    # La sentenza che non nomina l'assistito è di un'altra causa.
    assert estrai_merito(SENTENZA, origine="nativo", nome="Sentenza Cassazione.pdf", cliente="Spagnolo Sara") == []
    assert estrai_merito(SENTENZA, origine="nativo", nome="x.pdf", nature={"precedente_giurisprudenziale"}) == []


def test_pec_e_ricevute_non_sono_diffide():
    pec = "Oggetto: DEPOSITO TELEMATICO: Ricorso Gallo [JQ261-L01]\nIl sottoscritto diffida e mette in mora."
    assert estrai_merito(pec, origine="nativo", nome="DEPOSITO TELEMATICO: Ricorso Gallo.eml") == []
    consegna = "Oggetto: CONSEGNA: Richiesta pagamento annualità CARTA DEL DOCENTE\nRicevuta di avvenuta consegna."
    assert estrai_merito(consegna, origine="nativo", nome="lettera.pdf") == []
    assert estrai_merito(DIFFIDA, origine="nativo", nome="CONSEGNA: Richiesta.eml", nature={"messaggio_pec"}) == []


def test_pagina_dalle_pagine_salvate_e_verifica():
    pagine = ["Prima pagina del contratto, intestazione.", CONTRATTO]
    f = _uno("\n\n".join(pagine), "Contratto.pdf", origine="ocr", pagine=pagine)
    assert _prova(f, "pagina") == "2"
    assert f.verifica == "verificata" and _prova(f, "coerenza")  # periodo dentro l'anno scolastico
    incoerente = CONTRATTO.replace("Anno scolastico 2024/25", "Anno scolastico 2019/20")
    g = _uno(incoerente, "Contratto.pdf", origine="ocr")
    assert g.verifica == "plausibile"
    h = _uno(incoerente, "Contratto.pdf", origine="ocr", testo_secondario=incoerente)
    assert h.verifica == "verificata"


def test_nessun_fatto_senza_ancora_e_negli_atti_di_parte():
    assert estrai_merito("Documento senza contenuti rilevanti.", origine="nativo", nome="nota.pdf") == []
    ricorso = "RICORSO EX ART. 414 C.P.C.\nCon diffida del 17/03/2026 la ricorrente ha chiesto il pagamento."
    assert estrai_merito(ricorso, origine="nativo", nome="Ricorso.pdf") == []


def test_frase_mai_tronca():
    from pct.archivio_letture.estrazione_merito import frase_intera

    assert frase_intera("Si chiede il pagamento della somma dovuta. Altro.", 0) == "Si chiede il pagamento della somma dovuta."
    assert frase_intera("INVITA " + "parola " * 200, 0) == ""


def test_il_motore_documenti_legge_i_fatti_di_merito():
    from pct.archivio_letture.collaudo import Contesto
    from pct.archivio_letture.motore_documenti import VERSIONE_MOTORE_DOCUMENTI, VERSIONI_MOTORE_DOCUMENTI_COMPATIBILI, leggi_testo

    fatti = leggi_testo(DIFFIDA, origine="nativo", contesto=Contesto(), nome="Lettera di diffida.pdf",
                        metadata={"pagine": [DIFFIDA]})
    assert any(f.campo == "merito_diffida" for f in fatti)
    assert VERSIONE_MOTORE_DOCUMENTI.endswith("+merito:v2")
    assert VERSIONE_MOTORE_DOCUMENTI in VERSIONI_MOTORE_DOCUMENTI_COMPATIBILI  # nessuna rilettura generale


def test_rilettura_mirata_per_natura_nome_e_prima_versione():
    from pct.archivio_letture.riletture_mirate import oggetti_da_rileggere
    from pct.registro_letture.fatti_repository import Fatto

    contratto = Fatto(categoria="evento", campo="natura_documentale", valore="contratto_lavoro", tipo="documento", oggetto_id="D1")
    altro = Fatto(categoria="data", campo="deposito", valore="2026-05-12", tipo="documento", oggetto_id="D2", contesto="deposito")
    v1 = Fatto(categoria="evento", campo="merito_lettera", valore="Lettera, oggetto: «contratto stipulato tra il»",
               tipo="documento", oggetto_id="D4")
    vecchia = "motore-documenti.v16+ricevuta-xml:v1"
    versioni = {("documento", k): vecchia for k in ("D1", "D2", "D3", "D4", "D5")}
    versioni[("documento", "D4")] = vecchia + "+merito:v1"
    nomi = {("documento", "D3"): "Lettera di diffida Carta Docenti.PDF", ("documento", "D5"): "Ricevuta.xml"}
    esito = oggetti_da_rileggere([contratto, altro, v1], versioni, nomi=nomi)
    assert set(esito) == {("documento", "D1"), ("documento", "D3"), ("documento", "D4")}
    assert oggetti_da_rileggere([contratto], {("documento", "D1"): vecchia + "+merito:v2"}) == {}


def test_racconto_con_documenti_pagine_e_segnale_da_controllare():
    from lex.bozza_narrativa import racconto_di_merito

    fatti = [{"data": "2026-04-20", "frase": "Con nota del 20/04/2026 l'amministrazione ha risposto: «No».",
              "documento": "Nota USR.pdf", "pagina": "1", "da_controllare": True},
             {"data": "2024-09-12", "frase": "Contratto di lavoro per l'anno scolastico 2024/2025.",
              "documento": "Contratto 24-25.PDF", "pagina": "2"},
             {"data": "2026-03-17", "frase": "Diffida e messa in mora del 17/03/2026.", "documento": "Diffida.pdf", "pagina": "1"}]
    testo, documenti = racconto_di_merito(fatti, ["Sentenza.pdf", "Diffida.pdf"])
    assert testo.splitlines() == [
        "1. Contratto di lavoro per l'anno scolastico 2024/2025 (doc. 1, pag. 2).",
        "2. Diffida e messa in mora del 17/03/2026 (doc. 2, pag. 1).",
        "3. Con nota del 20/04/2026 l'amministrazione ha risposto: «No» (doc. 3, pag. 1) "
        "[da controllare: letto con una sola lettura OCR]."]
    assert documenti == ["Contratto 24-25.PDF", "Diffida.pdf", "Nota USR.pdf", "Sentenza.pdf"]


def test_merito_da_fatti_esclude_precedenti_pec_e_doppioni():
    from types import SimpleNamespace as N

    from lex.bozza_atto_runtime import merito_da_fatti

    def fatto(oid, campo, valore, verifica="verificata", data="2026-03-17", pagina="1"):
        return N(oggetto_id=oid, campo=campo, valore=valore, valore_letto=valore, verifica=verifica,
                 prove=[{"codice": "data_fatto", "dettaglio": data}, {"codice": "pagina", "dettaglio": pagina}])

    letti = [fatto("P", "natura_documentale", "precedente_giurisprudenziale"),
             fatto("P", "merito_decisione", "Con sentenza il giudice ha così deciso: «accoglie».", data=""),
             fatto("D1", "merito_diffida", "Diffida e messa in mora del 17/03/2026.", verifica="plausibile"),
             fatto("D2", "merito_diffida", "Diffida e messa in mora del 17/03/2026."),
             fatto("E", "merito_diffida", "Diffida e messa in mora del 17/03/2026."),
             fatto("C", "merito_contratto", "Contratto di lavoro presso Istituto in vir", data="2024-09-12")]
    nomi = {"P": "Sentenza.pdf", "D1": "Diffida scansione.pdf", "D2": "Diffida.pdf", "E": "CONSEGNA: Diffida.eml", "C": "C.pdf"}
    esito = merito_da_fatti(letti, nomi)
    assert [(e["documento"], e["da_controllare"]) for e in esito] == [("Diffida.pdf", False)]


def test_dati_della_causa_senza_precedenti_termini_generici_e_date_future(monkeypatch):
    from types import SimpleNamespace as N

    from lex import bozza_atto_runtime as rt

    def f(oid, categoria, campo, valore, etichetta):
        return N(oggetto_id=oid, categoria=categoria, campo=campo, valore=valore, etichetta=etichetta, verifica="verificata")

    letti = [f("P", "evento", "natura_documentale", "precedente_giurisprudenziale", "Precedente"),
             f("P", "data", "provvedimento", "2023-04-20", "Data della decisione: 20/04/2023"),
             f("A", "data", "deposito", "2026-05-12", "Data di deposito del ricorso: 12/05/2026"),
             f("A", "data", "termine", "2025-11-19", "Termine del 19/11/2025"),
             f("A", "data", "costituzione", "2099-06-07", "Costituzione del convenuto, dieci giorni prima — 07/06/2099")]
    monkeypatch.setattr("web.services.archivio_letture_runtime.fatti_fascicolo", lambda fascicolo: letti)
    fascicolo = N(id="F", tribunale="", sezione="", rg_completo="", giudice="", oggetto="", valore_causa=0,
                  data_prossima_udienza="", documenti=[])
    fatti = rt.fatti_per_stesura(fascicolo, None, {"client_or_sender": "Gallo Alessandro",
                                                   "counterparty_or_recipient": "Ministero dell'istruzione e del merito (MIM)"})
    testo = " | ".join(fatti)
    assert "Data di deposito del ricorso: 12/05/2026" in testo
    assert "20/04/2023" not in testo and "Termine del" not in testo and "2099" not in testo
    assert "Controparte: Ministero dell'istruzione e del merito (MIM)" in testo


def test_controparte_abbreviata_estesa_con_la_denominazione_dell_indice_pa():
    from lex.bozza_atto import componi_bozza

    fascicolo = N_fascicolo = __import__("types").SimpleNamespace(
        id="F", numero="", titolo="", tipo=None, id_cliente="", nome_cliente="Gallo Alessandro", controparte="MIM",
        cf_controparte="", tribunale="Tribunale di Novara", sezione="", giudice="", numero_rg="1134", anno_rg=2025,
        rg_completo="RG 1134/2025", oggetto="Retribuzione", note="", valore_causa=500.0, documenti=[],
        data_prossima_udienza="", codice_oggetto_pst="", avvocato_controparte="")
    bozza = componi_bozza("Preparami una diffida alla controparte di questo fascicolo", "STR_DIFF_001",
                          fascicolo=N_fascicolo, config={"STUDIO_AVVOCATO": "Avv. Laura Verdi"})
    assert "Ministero dell'istruzione e del merito (MIM)" in bozza.testo and "80185250588" in bozza.testo
    assert fascicolo is N_fascicolo
