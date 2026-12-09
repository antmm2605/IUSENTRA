from pct.schede_lex import blocco_scadenze, controlla_risposta, ripara_risposta

RISOLTA = {"campi": [
    {"campo": "costituzione", "etichetta": "Ultimo giorno per costituirsi", "stato": "calcolato", "valore": "29/01/2027",
     "spiegazione": "70 giorni prima dell'udienza del 09/04/2027", "scaduto": False},
    {"campo": "difensore", "etichetta": "Difensore", "stato": "compilato", "valore": "Avv. Rossi"}]}
MESSAGGIO = "Udienza del 09/04/2027 indicata in citazione; atto del 19/10/2026"


def test_blocco_contiene_la_data_calcolata():
    blocco = blocco_scadenze(RISOLTA)
    assert "29/01/2027" in blocco and "non ricalcolarle" in blocco
    assert blocco_scadenze({"campi": []}) == ""


def test_data_ricalcolata_dal_modello_viene_segnalata_e_corretta():
    # errore tipico del pilota: un giorno di scarto
    risposta = "Il convenuto deve costituirsi entro il 28/01/2027, 70 giorni prima dell'udienza del 09/04/2027."
    esito = controlla_risposta(risposta, RISOLTA, MESSAGGIO)
    assert esito == {"mancanti": ["29/01/2027"], "estranee": ["28/01/2027"], "ok": False}
    riparata = ripara_risposta(risposta, RISOLTA, MESSAGGIO)
    assert "29/01/2027" in riparata and "28/01/2027" in riparata.split("prevalgono")[1]


def test_risposta_corretta_resta_invariata():
    risposta = "Costituzione entro il 29/01/2027 (udienza del 9/4/2027)."
    assert controlla_risposta(risposta, RISOLTA, MESSAGGIO)["ok"]
    assert ripara_risposta(risposta, RISOLTA, MESSAGGIO) == risposta


def test_data_calcolata_da_fonte_non_confermata_non_diventa_certa_per_lex():
    from datetime import date

    from pct.registro_letture.fatti_repository import Fatto
    from pct.schede_compilazione import risolvi_scheda, scheda_per_template

    scheda = scheda_per_template("CIV_ORD_009")
    fatti = [Fatto(categoria="data", campo="udienza", valore="2027-04-18", etichetta="Udienza")]
    risolta = risolvi_scheda(scheda, {}, fatti=fatti, oggi=date(2026, 10, 21))
    blocco = blocco_scadenze(risolta)
    assert "05/02/2027" in blocco
    assert "non presentarlo come confermato" in blocco


def test_primo_giorno_utile_trascorso_non_viene_presentato_come_decadenza():
    risolta = {"campi": [{"campo": "decorrenza", "etichetta": "Primo giorno utile per procedere",
                           "stato": "calcolato", "valore": "01/10/2026", "scaduto": True}]}
    assert "01/10/2026" in blocco_scadenze(risolta)
    assert "scaduto" not in blocco_scadenze(risolta)


def test_runtime_date_discordanti_non_produce_scadenza_certa(monkeypatch):
    from types import SimpleNamespace

    from pct.registro_letture.fatti_repository import Fatto
    from pct.template_atti_lex_deadlines import completa_scadenze
    from web.services import archivio_letture_runtime

    monkeypatch.setattr(archivio_letture_runtime, "fatti_fascicolo", lambda f: [
        Fatto(categoria="data", campo="udienza", valore=d, verifica="verificata")
        for d in ("2027-04-09", "2027-04-18")
    ])
    answer, result = completa_scadenze("Risposta", "CIV_COM_001", {}, SimpleNamespace(id="caso"))
    assert result["stato"] == "dati_insufficienti" and result["scadenze"] == []
    assert "manca una data di partenza univoca" in answer.casefold()


def test_data_nel_titolo_sql_non_viene_segnalata_come_inventata(monkeypatch):
    from types import SimpleNamespace

    from pct.registro_letture.fatti_repository import Fatto
    from pct.template_atti_lex_deadlines import completa_scadenze
    from web.services import archivio_letture_runtime

    monkeypatch.setattr(archivio_letture_runtime, "fatti_fascicolo", lambda f: [
        Fatto(categoria="data", campo="udienza", valore="2027-04-09", verifica="verificata")])
    answer, _ = completa_scadenze("Fascicolo: COLLAUDO 13/07/2026", "CIV_COM_001", {},
                                 SimpleNamespace(id="caso", titolo="COLLAUDO 13/07/2026"))
    assert "29/01/2027" in answer
    assert "Date da verificare perché" not in answer


def test_runtime_errore_archivio_resta_esplicito(monkeypatch):
    from types import SimpleNamespace

    from pct.template_atti_lex_deadlines import completa_scadenze
    from web.services import archivio_letture_runtime

    def unavailable(fascicolo):
        raise RuntimeError("archivio non disponibile")

    monkeypatch.setattr(archivio_letture_runtime, "fatti_fascicolo", unavailable)
    answer, result = completa_scadenze("Risposta", "CIV_COM_001", {}, SimpleNamespace(id="caso"))
    assert result["stato"] == "non_disponibile"
    assert "Non è stato possibile verificare" in answer


def test_comparsa_richiesta_come_modello_usa_il_percorso_deterministico():
    from lex.http_bounded_bridge import _is_template_act_request, _resolve_workflow_hint

    context = {"effective_question": "Usa il modello CIV_COM_001 per la comparsa di costituzione",
               "focus_topic": "fascicoli"}
    assert _resolve_workflow_hint(context, {"intent": "bozza_atto"}) == "atto_da_template"
    context["effective_question"] = "Qual è il termine per la comparsa di costituzione?"
    assert not _is_template_act_request(context["effective_question"], context, {"intent": "normativa"})


def test_ingresso_template_non_costruisce_contesti_estranei(monkeypatch):
    from lex import http_bounded_bridge
    from lex.http_template_bridge import template_http_payload

    calls = []
    monkeypatch.setattr(http_bounded_bridge, "build_bounded_http_payload", lambda **kw: calls.append(kw) or {"answer": "ok"})
    common = {"user": object(), "studio": object(), "data": {}, "attachments": []}
    assert template_http_payload(**common, question="Usa template CIV_COM_001: comparsa di costituzione") == {"answer": "ok"}
    assert calls[0]["studio_context"]["focus_topic"] == "template_act"
    assert template_http_payload(**common, question="Qual è il termine della comparsa di costituzione?") is None
    assert template_http_payload(**common, question="Mostra le udienze di oggi") is None
    assert len(calls) == 1


def test_contesto_template_non_legge_agenda_documenti_o_contabilita(monkeypatch):
    from lex.context import builder
    from lex.contracts import LexRequest
    from lex.retrieval.source_router import SourceRouter

    def forbidden(*args, **kwargs):
        raise AssertionError("Contesto estraneo alla compilazione")

    for name in ("load_agenda_context", "load_scadenze_context", "load_document_context",
                 "load_economic_context", "load_fascicolo_lettura_context", "build_studio_context"):
        monkeypatch.setattr(builder, name, forbidden)
    request = LexRequest(tenant_id="studio", user_id="avvocato", session_id="sessione",
                         query="Usa template CIV_COM_001", fascicolo_id="caso", workflow_hint="atto_da_template")
    context = builder.LexContextBuilder().build_request_context(request, "atto_da_template")
    assert context["permessi"]["can_use_lex"]
    assert {type(s).__name__ for s in SourceRouter().resolve(request, context, "atto_da_template")} == {
        "TemplateAttiSource", "ComplianceSource"}


def _risolta(con_lettera: bool):
    from types import SimpleNamespace
    from pct.schede_compilazione import risolvi_scheda, scheda_per_template
    from datetime import date
    s = scheda_per_template("LAV_003")
    fatti = [SimpleNamespace(categoria="data", campo="comunicazione", valore="2026-09-01", etichetta="Comunicazione del 01/09/2026", verifica="plausibile")]
    documenti = ["Lettera di licenziamento del 01/09/2026.pdf"] if con_lettera else []
    return risolvi_scheda(s, {"lawyer": "Avv. Rossi", "client_or_sender": "Mario Bianchi"}, fatti=fatti, documenti=documenti, oggi=date(2026, 10, 1))


def test_astensione_decisa_dal_software_senza_documento_obbligatorio():
    from pct.schede_lex import decisione
    d = decisione(_risolta(con_lettera=False))
    assert d["esito"] == "astensione" and "non determinabile con le fonti disponibili" in d["messaggio"]
    assert any(b["campo"] == "lettera" for b in d["bloccanti"])


def test_messaggio_per_lex_contiene_scheda_scadenze_e_dati_mancanti():
    from pct.schede_lex import decisione, messaggio_blocco
    r = _risolta(con_lettera=True)
    d = decisione(r)
    assert d["esito"] in ("domande", "redazione") and d["domande"] == r["domande"]
    m = messaggio_blocco(r, r["scrive_lex"][0], "[1] l. 604/1966 · art. 6")
    assert "impugnazione stragiudiziale: 31/10/2026" in m and "[DATO MANCANTE" in m and "Mario Bianchi" in m


def test_sabato_non_proroga_i_termini_sostanziali_e_penali():
    from datetime import date
    from pct.schede_termini import calcola
    # 60 giorni dal 01/09/2026 = sabato 31/10/2026
    civile = calcola({"base": "comunicazione", "giorni": 60, "direzione": "avanti", "feriale": False}, date(2026, 9, 1))
    sostanziale = calcola({"base": "comunicazione", "giorni": 60, "direzione": "avanti", "feriale": False, "sabato": False}, date(2026, 9, 1))
    assert civile["scadenza"] == "2026-11-02" and sostanziale["scadenza"] == "2026-10-31"


def test_configurazione_del_modello_lex_sul_server():
    import json
    import re
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    config = json.loads((root / "deploy/hetzner/lex_modello.json").read_text(encoding="utf-8"))
    for block in (config, config["ritorno"]):
        assert re.fullmatch(r"[a-z0-9-]+:[a-z0-9.]+", block["modello"])
        assert re.fullmatch(r"[0-9a-f]{64}", block["digest"])
        assert re.fullmatch(r"[0-9a-f]{64}", block["sha256sums"])
        assert re.fullmatch(r"[a-z0-9-]+", block["prefisso"])
    workflow = (root / ".github/workflows/deploy-hetzner.yml").read_text(encoding="utf-8")
    assert "deploy/hetzner/lex_modello.json" in workflow
    assert "install_lex_modello.py" in workflow and "verify_lex_modello.py" in workflow


def test_nome_atto_senza_richiesta_di_redazione_non_compila_un_modello():
    from lex.http_bounded_bridge import _is_template_act_request

    assert not _is_template_act_request("Quando posso proporre opposizione a decreto ingiuntivo?", {}, {})
    assert not _is_template_act_request("Mi hanno notificato un atto di citazione. È valido?", {}, {})
    assert _is_template_act_request("Compila una comparsa di costituzione", {}, {})


def test_procura_del_fascicolo_passa_al_compilatore_con_l_anagrafica_collegata(monkeypatch):
    from types import SimpleNamespace
    from lex.http_template_bridge import template_http_payload
    from pct.template_atti_lex_service import procura_del_fascicolo, riferimenti_anagrafici_atto

    question = "Genera una procura alle liti di questo fascicolo"
    assert procura_del_fascicolo(question, solo_esplicita=True)
    assert riferimenti_anagrafici_atto(question) == ("", "")
    assert not procura_del_fascicolo("Che cos’è la procura alle liti?")
    assert not procura_del_fascicolo("Genera una procura alle liti per Mario Rossi")

    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: object())
    monkeypatch.setattr(
        "lex.fascicolo_accesso.fascicoli_per_riferimento",
        lambda _gestore, _riferimento, fid: [SimpleNamespace(id_cliente="CL1")] if fid == "F1" else [],
    )
    monkeypatch.setattr("lex.http_bounded_bridge.build_bounded_http_payload", lambda **kwargs: kwargs["studio_context"])
    user = SimpleNamespace(ha_permesso=lambda _permesso: True)
    contesto = template_http_payload(
        user=user, studio=None, question=question, attachments=[],
        data={"fascicolo_id": "F1", "active_context": {"client_id": "ALTRO", "model_code": "CIV_PROCBASE_001"}},
    )
    assert contesto["active_context"] == {"case_id": "F1", "client_id": "CL1", "model_code": "CIV_PROC_001"}



def test_salvataggio_procura_riconosce_il_cliente_della_proposta():
    from flask import Flask
    from lex.http_salva_procura import salva_procura_http_payload

    with Flask(__name__).test_request_context():
        risposta = salva_procura_http_payload("Salva la bozza di procura nel fascicolo ID F1 per il cliente ID C2")
        assert risposta["query_type"] == "salvataggio_procura"
        assert "non consente" in risposta["answer"]

def test_elenco_procure_usa_solo_bozze_non_firmate_del_compilatore(monkeypatch):
    from types import SimpleNamespace
    from flask import Flask, g
    from lex.http_salva_procura import bozze_atti_http_payload

    def documento(id_documento, **diversi):
        return SimpleNamespace(**({
            "id": id_documento, "nome": f"Procura {id_documento}.docx", "eliminato_il": "",
            "firmato_digitalmente": False, "fonte_documento": "TEMPLATE_ATTI_COMPILATORE",
            "tags": ["bozza-editor", "civ_proc_001"], "data_caricamento": "2026-12-01T10:00:00",
        } | diversi))

    fascicolo = SimpleNamespace(id="F1", titolo="Fascicolo prova", documenti=[
        documento("OK"), documento("FIRMATO", firmato_digitalmente=True),
        documento("CESTINO", eliminato_il="2026-12-01"),
        documento("CARICATO", fonte_documento="CARICAMENTO_STUDIO"),
        documento("ALTRO", tags=["bozza-editor", "civ_mem_001"]),
    ])
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: object())
    monkeypatch.setattr("lex.http_salva_procura.fascicoli_per_riferimento", lambda _repo, _ref, fid: [
        fascicolo,
    ] if fid == "F1" else [])
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda permesso: permesso == "fascicoli.leggi")
        risultato = bozze_atti_http_payload("Elenca le bozze di procura nel fascicolo id F1")
        schede = risultato["lex_unified_chat"]["renderer_blocks"]
        assert [scheda["title"] for scheda in schede] == ["Procura OK.docx"]
        assert schede[0]["actions"] == [
            {"label": "Apri documento", "href": "/fascicoli/F1/documenti/OK/visualizza"},
            {"label": "Scarica il DOCX salvato", "kind": "download", "href": "/fascicoli/F1/documenti/OK/scarica"},
            {"label": "Versioni della bozza", "prompt": "Elenca le versioni del documento id OK nel fascicolo F1"},
        ]
        assert "non è disponibile" in bozze_atti_http_payload(
            "Apri la bozza di procura nel fascicolo id F1 documento id ALTRO",
        )["answer"]
        risultato = bozze_atti_http_payload("Elenca le bozze del compilatore nel fascicolo id F1")
        assert {scheda["title"] for scheda in risultato["lex_unified_chat"]["renderer_blocks"]} == {
            "Procura OK.docx", "Procura ALTRO.docx",
        }
        risultato = bozze_atti_http_payload("Elenca le bozze del modello CIV_MEM_001 nel fascicolo id F1")
        assert [scheda["title"] for scheda in risultato["lex_unified_chat"]["renderer_blocks"]] == ["Procura ALTRO.docx"]
        fascicolo.documenti.extend(documento(f"PROCURA{i}") for i in range(8))
        risultato = bozze_atti_http_payload("Elenca le bozze di procura nel fascicolo id F1")
        azione = risultato["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]
        assert "CIV_PROC_001" in azione["prompt"]
        altra_pagina = bozze_atti_http_payload(azione["prompt"])
        assert len(altra_pagina["lex_unified_chat"]["renderer_blocks"]) == 1


def test_redazione_di_questo_fascicolo_conserva_il_cliente_nominato():
    from pct.template_atti_lex_service import redazione_del_fascicolo, riferimenti_anagrafici_atto

    domanda = "Redigi un atto di citazione per il cliente Mario Rossi di questo fascicolo"
    assert redazione_del_fascicolo(domanda) == "redigi un atto di citazione per il cliente mario rossi"
    assert riferimenti_anagrafici_atto(domanda) == ("mario rossi", "")
    assert riferimenti_anagrafici_atto(
        "Genera una procura alle liti nel fascicolo ID F23 per il cliente Mario Rossi"
    ) == ("mario rossi", "id f23")
    assert riferimenti_anagrafici_atto(
        "Genera una procura alle liti per RG 23/2026 presso il Tribunale di Palmi per il cliente Mario Rossi"
    ) == ("mario rossi", "rg 23 2026 presso il tribunale di palmi")
    assert not redazione_del_fascicolo("Mostra i documenti di questo fascicolo")
    assert not redazione_del_fascicolo("Prepara un atto di citazione nel fascicolo RG 123/2026")


def test_riferimento_cliente_verifica_insieme_denominazione_e_partita_iva():
    from pct.template_atti_lex_service import clienti_per_riferimento, riferimenti_anagrafici_atto

    prima = {"id": "C1", "ragione_sociale": "Alfa Collaudo", "partita_iva": "00123450011", "codice_fiscale": "00987650015"}
    seconda = {"id": "C2", "ragione_sociale": "Alfa Collaudo", "partita_iva": "00987650015"}
    domanda = "Genera una procura alle liti del cliente Alfa Collaudo con partita IVA 00987650015"
    riferimento, _ = riferimenti_anagrafici_atto(domanda)
    assert clienti_per_riferimento([prima, seconda], riferimento) == [seconda]
    assert clienti_per_riferimento([prima, seconda], riferimento.replace("alfa", "beta")) == []
    assert clienti_per_riferimento([prima, seconda], riferimento.replace("partita iva", "codice fiscale")) == [prima]
