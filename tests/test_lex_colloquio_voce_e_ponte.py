"""Colloquio vocale di Lex: versione parlata delle risposte e ponte verso il motore completo di Lex AI."""
from __future__ import annotations

import json
from datetime import date

import pytest
from flask import Flask, Response, g

from web.services import lex_colloquio_ponte as ponte
from web.services.lex_voce_naturale import colloquio_parlato, date_parlate, lex_parlato

OGGI = date(2026, 12, 17)  # giovedì


@pytest.mark.parametrize("scritto, parlato", [
    ("Non trovo riscontri per questa richiesta. Udienze in agenda il 17/12/2026, escluse le trattazioni scritte.",
     "Oggi non ha udienze in agenda, esclusi i procedimenti a trattazione scritta."),
    ("Non trovo riscontri per questa richiesta. Udienze in agenda il 18/12/2026, escluse le trattazioni scritte.",
     "Domani non ha udienze in agenda, esclusi i procedimenti a trattazione scritta."),
    ("Non trovo riscontri per questa richiesta. Udienze in agenda il 24/12/2026, escluse le trattazioni scritte.",
     "Giovedì 24 dicembre non ha udienze in agenda, esclusi i procedimenti a trattazione scritta."),
    ("Non trovo riscontri per questa richiesta. Appuntamenti in agenda dal 21/12/2026 al 27/12/2026.",
     "La prossima settimana non ha appuntamenti in agenda."),
    ("Non trovo riscontri per questa richiesta. Scadenze aperte fino al 16/12/2026.",
     "Non ha scadenze scadute ancora aperte."),
    ("La prossima udienza in agenda, escluse le trattazioni scritte, è 18/12/2026 alle 10:00. RG 5/2025.",
     "La prossima udienza, esclusi i procedimenti a trattazione scritta, è domani alle 10. RG 5/2025."),
])
def test_risposte_del_colloquio_dette_come_al_telefono(scritto, parlato):
    assert colloquio_parlato(scritto, OGGI) == parlato


def test_elenco_udienze_parlato_con_conteggio_e_orari():
    scritto = ("Udienze in agenda dal 14/12/2026 al 20/12/2026, escluse le trattazioni scritte: 2. "
               "15/12/2026 alle 09:30, RG 123/2024, Tribunale di Bari. 17/12/2026 alle 11:00, Rossi c. Bianchi. "
               "Dica “continua” per proseguire.")
    assert colloquio_parlato(scritto, OGGI) == (
        "Questa settimana ha due udienze in agenda, esclusi i procedimenti a trattazione scritta. "
        "Martedì 15 dicembre alle 9 e 30, RG 123/2024, Tribunale di Bari. Oggi alle 11, Rossi contro Bianchi. "
        "Se vuole, dica «continua» e proseguo.")


def test_date_di_altri_anni_e_date_non_valide():
    assert date_parlate("è il 05/01/2027", OGGI) == "è martedì 5 gennaio 2027"
    assert date_parlate("31/02/2026", OGGI) == "31/02/2026"


def test_risposta_di_lex_ai_detta_senza_sezioni_tecniche():
    risposta = ("**Sintesi operativa**\nIl contributo unificato per questo valore è di 518 euro. "
                "Va versato al momento dell’iscrizione a ruolo.\n\n**Quadro verificato**\n- Fonti: D.P.R. 115/2002")
    assert lex_parlato(risposta, OGGI) == (
        "Il contributo unificato per questo valore è di 518 euro. Va versato al momento dell’iscrizione a ruolo. "
        "Il dettaglio completo glielo lascio scritto qui sotto.")


def test_lettura_della_risposta_della_chat_in_flusso_e_json():
    flusso = "".join(f"data: {json.dumps(d)}\n\n" for d in ({"token": "Buon"}, {"token": "giorno."})) + "data: [DONE]\n\n"
    assert ponte.leggi_risposta(flusso) == "Buongiorno."
    finale = f"data: {json.dumps({'payload': {'answer': 'Risposta finale.'}})}\n\n"
    assert ponte.leggi_risposta(finale) == "Risposta finale."
    assert ponte.leggi_risposta(json.dumps({"answer": "In JSON."})) == "In JSON."


def test_storia_del_colloquio_limitata_e_breve():
    stato: dict = {}
    for i in range(5):
        ponte.aggiorna_storia(stato, f"domanda {i} " + "x" * 400, "risposta")
    assert len(stato["storia"]) == ponte.STORIA_TURNI
    assert all(len(q) <= ponte.STORIA_CARATTERI for q, _ in stato["storia"])
    assert stato["storia"][-1][0].startswith("domanda 4")


@pytest.fixture
def app():
    app = Flask(__name__)
    app.testing = True
    app.secret_key = "x" * 48
    return app


def test_ponte_spento_nei_test_e_acceso_dalla_configurazione(app):
    with app.test_request_context():
        assert ponte.attivo() is False
        app.config["LEX_COLLOQUIO_PONTE_LEX_AI"] = True
        assert ponte.attivo() is True


def test_domanda_fuori_dal_colloquio_passa_a_lex_ai_con_la_cronologia(app, monkeypatch):
    ricevuto = {}

    class LexFinto:
        def chat(self, *, user, studio, data):
            ricevuto.update(data)
            corpo = f"data: {json.dumps({'token': '**Sintesi operativa**' + chr(10) + 'Sì, il preventivo è pronto.'})}\n\n"
            return Response(corpo, mimetype="text/event-stream")

    monkeypatch.setattr(ponte, "_lex", lambda: LexFinto())
    with app.test_request_context():
        g.utente_corrente = type("U", (), {"id": "u1"})()
        scritto, parlato, fonte, conferma = ponte.chiedi_a_lex(
            "il preventivo del cliente Rossi è pronto?", {"storia": [["udienze di oggi?", "Oggi non ha udienze."]]})
    assert fonte == "Lex AI" and conferma == ""
    assert scritto == "Sintesi operativa\nSì, il preventivo è pronto."
    assert parlato == "Sì, il preventivo è pronto."
    assert ricevuto["messages"][0] == {"role": "user", "content": "udienze di oggi?"}
    assert ricevuto["messages"][-1] == {"role": "user", "content": "il preventivo del cliente Rossi è pronto?"}


def test_dialogo_usa_lex_ai_solo_per_argomenti_fuori_dal_colloquio(app, monkeypatch):
    from web.services import lex_colloquio_studio as studio

    app.config["LEX_COLLOQUIO_PONTE_LEX_AI"] = True
    monkeypatch.setattr(ponte, "chiedi_a_lex", lambda q, s, o: ("Scritto.", "Parlato.", "Lex AI", ""))
    with app.test_request_context():
        assert studio._domanda_per_lex_ai(studio.Clarify("Può precisare?", repair="topic"), "calcola il contributo", {}, "")
        assert studio._domanda_per_lex_ai(studio.Clarify(studio._OPERAZIONE + ". Non ho modificato nulla."),
                                          "crea un appuntamento", {}, "")
        # Dentro la lettura di un atto la richiesta di chiarimento resta del colloquio.
        assert studio._domanda_per_lex_ai(studio.Clarify("Quale passaggio?", repair="topic"), "x", {"atto": "a1"}, "") is None
        assert studio._domanda_per_lex_ai(studio.Clarify("Quale passaggio?", repair="document"), "x", {}, "") is None


def test_numeri_con_il_punto_non_spezzano_la_frase_parlata():
    assert lex_parlato("Mi servono il valore (es. 42.350 euro) e il rito.", OGGI) == (
        "Mi servono il valore (es. 42.350 euro) e il rito.")


def test_seguiti_di_lex_ai_restano_a_lex_ai(app):
    from web.services import lex_colloquio_studio as studio

    app.config["LEX_COLLOQUIO_PONTE_LEX_AI"] = True
    with app.test_request_context():
        assert studio._materia_per_lex_ai("quanto è il contributo unificato per 10.000 euro?", {})
        assert studio._materia_per_lex_ai("e se il valore fosse 50.000 euro?", {"via_lex": True})
        assert not studio._materia_per_lex_ai("e se il valore fosse 50.000 euro?", {})
        # Un argomento del colloquio torna al colloquio anche dopo un turno di Lex AI.
        assert not studio._materia_per_lex_ai("che udienze ho domani?", {"via_lex": True})


def test_importi_e_sigle_detti_bene():
    risposta = ("Contributo unificato per decreto ingiuntivo, valore € 10.000,00: € 118,50. "
                "Si aggiunge l'anticipazione forfettaria di € 27,00 (art. 30 D.P.R. 115/2002).")
    assert lex_parlato(risposta, OGGI) == (
        "Contributo unificato per decreto ingiuntivo, valore 10.000 euro: 118 euro e 50 centesimi. "
        "Si aggiunge l'anticipazione forfettaria di 27 euro (art. 30 D.P.R. 115/2002).")


def test_astensione_di_lex_ai_detta_in_breve():
    assert lex_parlato("Le fonti disponibili non bastano per rispondere. Cosa manca: fonti di classe A.", OGGI) == (
        "Su questo non ho fonti abbastanza sicure per risponderle a voce. Le ho lasciato scritto che cosa manca.")


def test_cosa_puoi_fare_presenta_anche_le_funzioni_di_lex_ai():
    parlato = colloquio_parlato("Posso consultare le pratiche e i dati a cui ha accesso, controllare agenda e posta "
                                "elettronica certificata o cercare un articolo nell’archivio normativo. Da dove partiamo?", OGGI)
    assert "contributo unificato" in parlato and parlato.endswith("Da dove partiamo?")


def test_un_solo_impegno_senza_ripetere_il_giorno():
    assert colloquio_parlato("Udienze in agenda il 18/12/2026, escluse le trattazioni scritte: 1. "
                             "18/12/2026 alle 10:00, RG 1234/2025, Tribunale di Bari.", OGGI) == (
        "Domani ha un’udienza in agenda, esclusi i procedimenti a trattazione scritta: alle 10, RG 1234/2025, Tribunale di Bari.")
    assert colloquio_parlato("Appuntamenti in agenda il 17/12/2026: 1. 17/12/2026 alle 17:00, Incontro, Studio.", OGGI) == (
        "Oggi ha un appuntamento: alle 17, Incontro, Studio.")


# ---------------------------------------------------------------- seguiti, operazioni e compensi detti a voce
def test_importi_con_euro_davanti():
    from web.services.lex_voce_naturale import importi_parlati

    assert importi_parlati("per la somma di euro 48.300,00 oltre interessi") == "per la somma di 48.300 euro oltre interessi"


def test_telefono_email_e_titoli_detti_a_voce():
    assert colloquio_parlato("Rossi Mario. Telefono: 080 5551234. PEC: mario.rossi@pec.it.", OGGI) == (
        "Rossi Mario: il telefono è zero otto zero cinque cinque cinque uno due tre quattro; "
        "l’indirizzo di posta certificata è mario punto rossi chiocciola pec punto it.")
    assert colloquio_parlato("Il giudice è la dott.ssa Laura Neri.", OGGI) == "Il giudice è la dottoressa Laura Neri."


def test_comando_appuntamento_da_richiesta_parlata(monkeypatch):
    from web.services import lex_colloquio_operazioni as op

    monkeypatch.setattr(op, "_cliente_unico", lambda persona: "CLI1" if "rossi" in persona.lower() else "")
    assert op.comando_appuntamento("fissa un appuntamento con Mario Rossi domani alle 16", OGGI) == (
        "crea un appuntamento “Incontro con Mario Rossi” il 18/12/2026 alle 16:00; cliente CLI1", "")
    assert op.comando_appuntamento("prenota una riunione con Edilsud lunedì alle 11 e 30", OGGI) == (
        "crea un appuntamento “Riunione con Edilsud” il 21/12/2026 alle 11:30", "")
    assert op.comando_appuntamento("fissa un appuntamento con Mario Rossi", OGGI) == ("", "Per quale giorno lo fisso?")
    assert op.comando_appuntamento("fissa un appuntamento con Mario Rossi domani", OGGI) == ("", "A che ora?")
    assert op.comando_appuntamento("che appuntamenti ho domani?", OGGI) == ("", "")


def test_proposta_di_lex_ai_diventa_domanda_di_conferma():
    from web.services.lex_colloquio_operazioni import proposta, risposta_conferma

    blocchi = [{"type": "client_card", "title": "Incontro con Mario Rossi", "fields": [
                   {"label": "Data e ora", "value": "2026-12-18T16:00:00"}, {"label": "Cliente", "value": "Mario Rossi"}]},
               {"type": "actions", "items": [{"label": "Conferma creazione appuntamento", "requires_confirmation": True,
                                              "prompt": "Conferma creazione appuntamento abc123"}]}]
    scritto, parlato, comando = proposta(blocchi)
    assert comando == "Conferma creazione appuntamento abc123"
    assert "sì, confermo" in scritto
    assert parlato.startswith("Ho preparato «Incontro con Mario Rossi», il 18/12/2026 alle 16:00, con Mario Rossi.")
    assert proposta([{"type": "actions", "items": [{"label": "Apri", "href": "/agenda"}]}]) == ("", "", "")
    assert risposta_conferma("si confermo") == "si" and risposta_conferma("no lascia stare") == "no"
    assert risposta_conferma("che udienze ho domani") == ""


@pytest.mark.parametrize("domanda, procedimento, valore", [
    ("quanto mi spetta per una causa da 50.000 euro?", "civile_cognizione_primo_grado", 50000),
    ("compenso per un decreto ingiuntivo da cinquantamila euro", "civile_monitorio", 50000),
    ("quanto chiedo per un ricorso al TAR di 20 mila euro", "amministrativo_tar", 20000),
    ("parcella per un licenziamento di 15.000 euro", "lavoro_licenziamento", 15000),
    ("quanto posso chiedere per un precetto da ottomila euro?", "esecuzione_precetto", 8000),
    ("onorari per una causa da centoventicinquemila euro", "civile_cognizione_primo_grado", 125000),
])
def test_compenso_parlato_diventa_comando_del_calcolatore(domanda, procedimento, valore):
    from web.services.lex_colloquio_operazioni import comando_compensi

    comando, chiarimento = comando_compensi(domanda)
    assert not chiarimento
    assert f"procedimento={procedimento}" in comando and comando.endswith(f"valore={valore}")


@pytest.mark.parametrize("domanda, dello_studio", [
    ("Compenso per un decreto ingiuntivo da cinquantamila euro", True),
    ("Quanto chiedo per un ricorso al TAR di 20 mila euro?", True),
    ("Parcella per un licenziamento di 15.000 euro", True),
    ("Quanto posso chiedere per un precetto da ottomila euro?", True),
    ("Quanto posso chiedere per il danno alla macchina?", False),
    ("Quanto posso chiedere per un licenziamento ingiusto?", False),
    ("Quanto posso chiedere per il divorzio?", False),
    ("Il cliente non paga la parcella: posso chiedere un decreto ingiuntivo?", False),
    ("L'agente ha diritto al compenso dopo la fine del contratto?", False),
])
def test_la_parcella_dell_avvocato_non_e_una_questione_di_legge(domanda, dello_studio):
    """L'importo della propria parcella lo dà il calcolatore dei compensi, non la voce sul decreto o sul ricorso."""
    from lex.ambito_domande import chiede_il_proprio_compenso
    from lex.harness import voci_vicine

    assert chiede_il_proprio_compenso(domanda) is dello_studio
    if dello_studio:
        assert not voci_vicine.questione_di_legge(domanda)


def test_compenso_senza_valore_chiede_il_valore():
    from web.services.lex_colloquio_operazioni import comando_compensi

    assert comando_compensi("quanto mi spetta per una causa?") == ("", "Qual è il valore della causa?")
    assert comando_compensi("che udienze ho domani?") == ("", "")


def test_risultato_dei_compensi_detto_in_breve():
    from web.services.lex_colloquio_operazioni import risultato

    scritto, parlato = risultato([{"type": "client_card", "title": "Calcolo dei compensi forensi", "fields": [
        {"label": "Grado", "value": "Tribunale"}, {"label": "Regola", "value": "Cognizione ordinaria di primo grado"},
        {"label": "Scaglione", "value": "Da € 26.000 a € 52.000"}, {"label": "Complessità", "value": "Media"},
        {"label": "Imponibile complessivo", "value": "€ 8.758,40"}, {"label": "Totale fattura teorica", "value": "€ 11.112,66"}]}])
    assert "Imponibile complessivo: € 8.758,40" in scritto
    assert parlato.startswith("Secondo i parametri forensi, per cognizione ordinaria di primo grado davanti al Tribunale")
    assert "il compenso è di € 8.758,40, spese generali comprese; con CPA e IVA il totale è € 11.112,66. Sono i valori medi" in parlato


def test_scelta_della_pec_per_mittente_o_posizione():
    from web.services.lex_colloquio_seguiti import _scegli_pec

    refs = [["p1", "Tribunale di Trani"], ["p2", "Tribunale di Bari"], ["p3", "Mario Rossi"]]
    assert _scegli_pec("cosa dice quella del tribunale di trani", refs) == 0
    assert _scegli_pec("leggimi quella di rossi", refs) == 2
    assert _scegli_pec("e la seconda", refs) == 1
    assert _scegli_pec("cosa dice quella del tribunale", refs) is None


def test_pec_dette_come_messaggi_di_posta_certificata():
    assert colloquio_parlato("PEC non lette, dalla più recente: 2. 17/12/2026 alle 19:39, da Tribunale di Trani. "
                             "Oggetto: Decreto ingiuntivo emesso. 17/12/2026 alle 15:00, da Mario Rossi. Oggetto: Documenti.", OGGI) == (
        "Ha due messaggi di posta certificata da leggere. Il più recente: oggi alle 19 e 39, dal Tribunale di Trani: "
        "Decreto ingiuntivo emesso. Poi uno da Mario Rossi.")
    assert colloquio_parlato("PEC ricevute il 17/12/2026, dalla più recente: 1. 17/12/2026 alle 15:00, da Mario Rossi. "
                             "Oggetto: Documenti.", OGGI) == (
        "Oggi è arrivato un messaggio di posta certificata: alle 15, da Mario Rossi: Documenti.")
    assert colloquio_parlato("Quale PEC le leggo? Quella del Tribunale di Trani, quella di Mario Rossi.", OGGI) == (
        "Quale vuole che le legga? Quello del Tribunale di Trani, quello di Mario Rossi.")


# ---------------------------------------------------------------- comandi detti a voce (scadenze, spostamenti, attività, messaggi)
@pytest.mark.parametrize("detto, comando", [
    ("crea una scadenza deposito note scritte per lunedì", "crea una scadenza “Deposito note scritte” per il 21/12/2026"),
    ("sposta l'appuntamento incontro con Mario Rossi a lunedì alle 10",
     "sposta l’appuntamento incontro con Mario Rossi al 21/12/2026 alle 10:00"),
    ("sposta la scadenza deposito comparsa conclusionale al 22/12/2026",
     "sposta la scadenza Deposito comparsa conclusionale al 22/12/2026"),
    ("prepara una pec a Mario Rossi con oggetto documenti mancanti dicendo di inviare il certificato medico",
     "prepara una bozza pec al cliente Mario Rossi oggetto “Documenti mancanti” testo “Di inviare il certificato medico”"),
    ("mandami un whatsapp a Mario Rossi dicendo che l'udienza è confermata",
     "prepara una bozza whatsapp al cliente Mario Rossi testo “L'udienza è confermata”"),
])
def test_comandi_parlati_diventano_comandi_di_lex_ai(detto, comando):
    from web.services.lex_colloquio_comandi import comando_parlato

    assert comando_parlato(detto, OGGI) == (comando, "")


@pytest.mark.parametrize("detto, domanda", [
    ("crea una scadenza deposito note", "Per quale data la segno?"),
    ("manda un sms a Mario Rossi", "Cosa scrivo nel messaggio?"),
    ("prepara una pec a Mario Rossi", "Che oggetto metto?"),
])
def test_comandi_incompleti_chiedono_il_dato_mancante(detto, domanda):
    from web.services.lex_colloquio_comandi import comando_parlato

    assert comando_parlato(detto, OGGI) == ("", domanda)


def test_data_senza_anno_gia_passata_e_quella_del_prossimo_anno(monkeypatch):
    from web.services import lex_colloquio_comandi as comandi

    monkeypatch.setattr(comandi, "fascicolo_unico", lambda nome: ("F4", ""))
    assert comandi.comando_parlato("segna una scadenza per il deposito della memoria entro il 15 gennaio nella pratica Edilsud",
                                   OGGI) == ("crea una scadenza “Deposito della memoria” per il 15/01/2027; fascicolo F4", "")


def test_il_deposito_telematico_resta_all_avvocato():
    from web.services.lex_colloquio_comandi import deposito_a_voce

    assert "firmato digitalmente da lei" in deposito_a_voce("fai il deposito della comparsa conclusionale")
    assert deposito_a_voce("quali depositi ho fatto?") == ""


def test_proposte_di_spostamento_e_completamento_dette_in_breve():
    from web.services.lex_colloquio_operazioni import proposta

    def blocchi(etichetta, campi):
        return [{"type": "client_card", "title": "Incontro con Mario Rossi", "fields": [{"label": k, "value": v} for k, v in campi]},
                {"type": "actions", "items": [{"label": etichetta, "requires_confirmation": True, "prompt": "Conferma x"}]}]

    assert proposta(blocchi("Conferma spostamento appuntamento", [("Data e ora proposte", "21/12/2026 10:00")]))[1] == (
        "Sposto «Incontro con Mario Rossi» a il 21/12/2026 alle 10:00. Confermo?")
    assert proposta(blocchi("Conferma completamento scadenza", [("Fascicolo", "RG 567/2026")]))[1] == (
        "Segno come completata «Incontro con Mario Rossi», per RG 567/2026. Confermo?")


def test_sezione_della_risposta_scelta_dalla_domanda():
    risposta = ("**Cosa ho capito**\n- Impugnazione con appello.\n\n**Conclusione**\n- L'appello si propone alla corte d'appello.\n\n"
                "**Termini**\n- Trenta giorni dalla notificazione della sentenza.\n\n**Norme applicate**\n- art. 325 c.p.c.")
    assert lex_parlato(risposta, OGGI, domanda="entro quanto si appella?").startswith("Trenta giorni dalla notificazione")
    assert lex_parlato(risposta, OGGI, domanda="a chi si propone?").startswith("L'appello si propone alla corte d'appello.")


# --- 2.495.0: panoramica dello studio, del Lei, scelte parlate, ore a voce ---------------------------------

def test_del_lei_e_scelta_parlata():
    from web.services.lex_voce_naturale import del_lei, lex_parlato

    assert del_lei("Quale vuoi approfondire? Dimmi il numero") == "Quale vuole approfondire? Mi dica il numero"
    voce = lex_parlato("La domanda non dice se il procedimento è civile o penale. Per non darti un termine "
                       "sbagliato, le chiedo di scegliere. 1. Appello? (procedimento civile) 2. Appello? (procedimento penale)")
    assert voce.endswith("Intende procedimento civile o procedimento penale?")
    assert "1." not in voce and "darti" not in voce


def test_voce_senza_citazione_e_senza_ripetizioni():
    from web.services.lex_voce_naturale import lex_parlato, senza_ripetizioni

    assert lex_parlato("> Art. 2043. Qualunque fatto.\nFonte ufficiale: https://normattiva.it").startswith("Art. 2043")
    assert senza_ripetizioni("La prossima udienza è il oggi alle 10. RG 1234/2025, Tribunale di Bari. RG 1234/2025, Tribunale di Bari.") \
        == "La prossima udienza è oggi alle 10. RG 1234/2025, Tribunale di Bari."


def test_forma_impersonale_e_deposito_solo_su_ordine():
    from web.services.lex_colloquio_comandi import deposito_a_voce
    from web.services.lex_colloquio_ponte import forma_impersonale

    assert forma_impersonale("come notifico un atto via pec?") == "come si notifica un atto via pec?"
    assert deposito_a_voce("deposita la memoria") and deposito_a_voce("lex deposita la conclusionale")
    assert not deposito_a_voce("cosa manca per depositare la conclusionale?")


def test_preventivo_va_ai_compensi_e_esito_ore():
    from web.services.lex_colloquio_operazioni import comando_compensi, esito_parlato

    assert "valore=30000" in comando_compensi("prepara un preventivo per una causa civile da 30.000 euro")[0]
    assert esito_parlato("Ho registrato 2 h in Ore lavorate. Data: 18/12/2026") == "Fatto, ho registrato 2 ore nel timesheet."
    assert esito_parlato("Ho registrato 1 h 30 min in Ore lavorate.") == "Fatto, ho registrato 1 ora e 30 minuti nel timesheet."


def test_ore_a_voce_chiede_conferma_senza_scrivere():
    from web.services.lex_colloquio_comandi import ore_a_voce

    domanda, comando = ore_a_voce("registra due ore e mezza di studio")
    assert domanda == "Registro 2 ore e 30 minuti di studio, con data oggi. Confermo?"
    assert comando == "registra 150 minuti per «Studio» oggi"
    assert ore_a_voce("quante ore ho lavorato?") is None


def test_periodi_della_panoramica():
    from datetime import date
    from web.services.lex_colloquio_panoramica import periodo

    oggi = date(2026, 12, 18)
    assert periodo("questa settimana", oggi) == (date(2026, 12, 14), date(2026, 12, 20), "questa settimana")
    assert periodo("questo mese", oggi)[:2] == (date(2026, 12, 1), date(2026, 12, 31))
    assert periodo("il mese scorso", oggi)[:2] == (date(2026, 11, 1), date(2026, 11, 30))


# --- 2.496.0: lessico forense, consultazioni della pratica, controlli predeposito a voce ----------------------

def test_lessico_forense_detto_per_intero():
    from web.services.lex_voce_naturale import lessico_forense

    detto = lessico_forense("Cass. civ., Sez. III, ord. n. 1234/2024; art. 5, lett. a), artt. 2043 ss.; Alfa Srl; con CPA e IVA; "
                            "il giudice è dott.ssa Neri")
    assert "Cassazione civile, sezione terza, ordinanza numero 1234 del 2024" in detto
    assert "lettera a" in detto and "e seguenti" in detto and "esse erre elle" in detto
    assert "cassa forense e IVA" in detto and "è la dottoressa Neri" in detto


def test_controlli_predeposito_detti_come_un_collaboratore():
    from web.services.lex_voce_naturale import lex_parlato

    assert lex_parlato("Controlli. Blocchi: 0; Avvisi: 0;").startswith("I controlli prima del deposito sono superati")
    assert lex_parlato("Esito. Blocchi: 2; Avvisi: 1;").startswith("Ci sono 2 controlli bloccanti da risolvere e un avviso")


def test_frasi_di_sistema_rese_professionali():
    from web.services.lex_voce_naturale import lex_parlato

    assert lex_parlato("Non risultano presìdi di notifica registrati per il fascicolo.") == \
        "Per questa pratica non risultano notifiche in corso o da completare."
    assert lex_parlato("Cabina operativa dello studio aggiornata. Oggi abbiamo…").startswith("Su questa domanda non ho")


def test_consultazioni_tradotte_nei_comandi_di_lex_ai():
    from web.services.lex_colloquio_consultazioni import comando_consultazione

    assert comando_consultazione("cosa manca per depositare la conclusionale?", {"case": "F1"}) == \
        ("mostra la checklist di deposito del fascicolo F1", "")
    assert comando_consultazione("ci sono notifiche da fare sulla pratica?", {"ultimo_fascicolo": "F2"}) == \
        ("mostra lo stato delle notifiche del fascicolo F2", "")
    assert comando_consultazione("cosa manca per depositare?", {})[1].startswith("Di quale pratica parliamo?")
    assert comando_consultazione("che tempo fa?", {}) is None


# --- 2.497.0: Guida pratica a voce quando Lex AI non ha una risposta verificata -----------------------------

def test_guida_pratica_risponde_sulle_procedure(app):
    from web.services.lex_colloquio_guide import risposta_da_guida, scheda_pertinente, senza_risposta

    with app.test_request_context():
        scritto, parlato = risposta_da_guida("come si nomina un CTU?")
        assert parlato.startswith("Secondo la nostra guida pratica su CTU")
        assert "articoli 61, 62 e 63 del codice di procedura civile" in parlato
        assert scritto.startswith("Guida pratica:")
        assert "30 giorni" in risposta_da_guida("entro quanto si propone appello civile?")[1]
        assert scheda_pertinente("che tempo fa?") is None
    assert senza_risposta("Su questo non ho fonti abbastanza sicure per risponderle a voce.")
    assert not senza_risposta("Il giudice è la dottoressa Neri.")


def test_costi_della_mediazione_dm150_a_voce():
    from web.services.lex_colloquio_panoramica import _mediazione
    from web.services.lex_colloquio_studio import norm

    testo, fonte, _ = _mediazione(norm("quanto costa una mediazione da 50.000 euro?"), {})
    assert "75,00 euro di spese di avvio e 120,00 euro per il primo incontro" in testo
    assert "945,00 euro" in testo and "ridotti di un quinto" in testo and fonte == "Mediazione D.M. 150/2023"
    assert _mediazione(norm("quanto costa una mediazione?"), {})[0].startswith("Qual è il valore della lite?")
    assert _mediazione(norm("la mediazione è obbligatoria per una locazione?"), {}) is None
