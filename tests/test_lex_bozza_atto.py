"""La bozza completa dell'atto chiesta a Lex in chat (lex/bozza_atto.py, lex/bozza_atto_runtime.py).

Per ogni tipo di atto: con fascicolo e anagrafica completi l'atto non ha segnaposto e riporta i dati di cliente,
controparte, avvocato e ufficio; un dato mancante resta segnalato con il suo nome e non viene inventato; un dato
che non viene dal fascicolo, dall'anagrafica, dallo studio o dalla domanda è sempre rilevato.
"""
from __future__ import annotations

import json
import re
import time
from datetime import date
from types import SimpleNamespace

import pytest

from lex.bozza_atto import (
    ANAGRAFICA,
    CAMPI_NARRATIVI,
    BozzaAtto,
    componi_bozza,
    dati_dalla_domanda,
    dati_senza_provenienza,
    norme_citate,
    scegli_modello,
)
from pct.clienti import Cliente, Indirizzo, TipoCliente
from pct.fascicoli import Fascicolo, TipoFascicolo

OGGI = date(2026, 12, 9)

CONFIG = {
    "STUDIO_AVVOCATO": "Avv. Laura Verdi",
    "STUDIO_CF": "VRDLRA75B41L219X",
    "PCT_STUDIO_PEC": "laura.verdi@pecavvocati.it",
    "STUDIO_INDIRIZZO": "Corso Francia 10, 10143 Torino",
    "STUDIO_CITTA": "Torino",
    "studio": {"ordine_avvocati": "Torino", "regime_fiscale": "RF01"},
}


def _cliente(**campi) -> Cliente:
    cliente = Cliente(id="CL1", tipo=TipoCliente.PERSONA_GIURIDICA, ragione_sociale="Alfa Costruzioni S.r.l.",
                      partita_iva="01234567890", codice_fiscale="01234567890", rappresentante_legale="Mario Rossi",
                      cf_rappresentante="RSSMRA80A01L219K")
    cliente.indirizzo_sede_legale = Indirizzo(via="Via Roma", civico="1", cap="10121", comune="Torino", provincia="TO")
    for nome, valore in campi.items():
        setattr(cliente, nome, valore)
    return cliente


def _fascicolo(**campi) -> Fascicolo:
    fascicolo = Fascicolo(id="F1", numero="2026/1", titolo="Alfa c. Beta", tipo=TipoFascicolo.CIVILE, id_cliente="CL1",
                          nome_cliente="Alfa Costruzioni S.r.l.", controparte="Beta Impianti S.p.A.",
                          cf_controparte="09876543210", tribunale="Tribunale di Torino", numero_rg="1234", anno_rg=2026,
                          giudice="Dott. Paolo Bianchi", oggetto="Pagamento di forniture", valore_causa=15000.0,
                          data_prossima_udienza="2027-03-15")
    for nome, valore in campi.items():
        setattr(fascicolo, nome, valore)
    return fascicolo


PARTI = {"controparte_principale": {"nome_completo": "Beta Impianti S.p.A.", "partita_iva": "09876543210",
                                    "indirizzo": "Via Milano 5, 20121 Milano (MI)", "pec": "beta@pecimpresa.it"}}

# Dati che vengono dal fascicolo (fatti letti e verificati, documenti presenti) per i campi propri di ogni atto.
DOCUMENTI = ("Fattura n. 12/2026", "Contratto di fornitura")
CASI: dict[str, tuple[str, dict[str, tuple[object, str]]]] = {
    "CIV_RDI_001": ("Preparami un ricorso per decreto ingiuntivo per il cliente di questo fascicolo", {
        "competent_court": ("Tribunale di Torino", "fascicolo"),
        "credit_source": ("fornitura di materiali", "fatti verificati"),
        "requested_amount": ("15000", "fatti verificati"),
        "interest_requested": ("moratori ex D.Lgs. 231/2002", "avvocato"),
        "written_evidence": (list(DOCUMENTI), "documenti del fascicolo"),
    }),
    "CIV_OPPDI_001": ("Preparami l'opposizione a decreto ingiuntivo per il cliente di questo fascicolo", {
        "issuing_court": ("Tribunale di Torino", "fascicolo"),
        "injunction_number": ("321/2026", "fatti verificati"),
        "injunction_date": ("2026-11-02", "fatti verificati"),
        "injunction_service_date": ("2026-11-10", "fatti verificati"),
        "evidence_means": ("prova testimoniale sui fatti di causa", "avvocato"),
        "documents_offered": (list(DOCUMENTI), "documenti del fascicolo"),
        "request_for_stay_of_enforceability": ("non richiesta", "avvocato"),
    }),
    "STR_DIFF_001": ("Preparami una diffida alla controparte di questo fascicolo", {
        "specific_request": ("pagamento della somma di € 15.000,00", "fascicolo"),
        "deadline_assigned": ("2027-01-15", "avvocato"),
    }),
    "STR_MM_001": ("Preparami una diffida e messa in mora alla controparte di questo fascicolo", {
        "legal_relationship_title": ("contratto di fornitura", "documenti del fascicolo"),
        "requested_amount_or_performance": ("pagamento della somma di € 15.000,00", "fascicolo"),
        "deadline_assigned": ("2027-01-15", "avvocato"),
    }),
    "CIV_CIT_001": ("Preparami un atto di citazione per il cliente di questo fascicolo", {
        "court_name": ("Tribunale di Torino", "fascicolo"),
        "claim_subject": ("pagamento del corrispettivo della fornitura", "avvocato"),
        "evidence_means": ("prova testimoniale sui fatti di causa", "avvocato"),
        "documents_offered": (list(DOCUMENTI), "documenti del fascicolo"),
        "hearing_date": ("2027-06-21", "calcolo del software"),
        "appearance_notice": ("con invito a costituirsi nel termine di settanta giorni prima dell'udienza", "calcolo"),
        "ritual_warnings": (["la costituzione oltre il termine comporta le decadenze degli artt. 38 e 167 c.p.c."], "calcolo"),
        "case_value": ("15000", "fascicolo"),
        "_procedibilita": ("La domanda non è soggetta a condizione di procedibilità.", "avvocato"),
    }),
    "CIV_COM_001": ("Preparami la comparsa di costituzione e risposta per il cliente di questo fascicolo", {
        "court_name": ("Tribunale di Torino", "fascicolo"),
        "evidence_means": ("prova testimoniale sui fatti di causa", "avvocato"),
        "documents_offered": (list(DOCUMENTI), "documenti del fascicolo"),
    }),
    "LAV_RIC_001": ("Preparami un ricorso in materia di lavoro per il cliente di questo fascicolo", {
        "labour_court": ("Tribunale di Torino, sezione lavoro", "fascicolo"),
        "employment_start_date": ("2019-04-01", "fatti verificati"),
        "national_collective_agreement": ("CCNL Metalmeccanici industria", "fatti verificati"),
        "claim_subject": ("differenze retributive", "avvocato"),
        "evidence_means": ("prova testimoniale sui fatti di causa", "avvocato"),
        "documents_offered": (list(DOCUMENTI), "documenti del fascicolo"),
    }),
    "CIV_PROC_001": ("Preparami la procura alle liti per il cliente di questo fascicolo", {}),
    "STR_COM_001": ("Preparami una lettera al cliente con lo stato della causa e la prossima udienza", {}),
    "CIV_PREC_001": ("Preparami un atto di precetto per il cliente di questo fascicolo", {
        "enforcement_title": ("decreto ingiuntivo n. 321/2026 del Tribunale di Torino", "fatti verificati"),
        "title_service_date": ("2026-11-10", "fatti verificati"),
        "principal_amount": ("15000", "fatti verificati"),
        "interest_amount": ("250", "calcolo del software"),
        "costs_amount": ("540", "fatti verificati"),
        "_domicilio_esecuzione": ("Torino, presso lo studio del difensore", "avvocato"),
    }),
    "CIV_IST_001": ("Preparami un'istanza al giudice per il cliente di questo fascicolo", {
        "court_name": ("Tribunale di Torino", "fascicolo"),
    }),
}


def _narrativa(model_code, payload):
    """Il modello di linguaggio sostituito da un testo fisso, senza dati: scrive solo le parti narrative."""
    return {"campi": {c: "Parte narrativa redatta sui fatti del fascicolo." for c in CAMPI_NARRATIVI if c in payload},
            "modello": "stesura di prova"}


def _componi(model_code: str, domanda: str, dati: dict, **altro) -> BozzaAtto:
    # L'atto di citazione introduce un giudizio nuovo: l'udienza è quella indicata nell'atto, non la prossima
    # udienza di un fascicolo già pendente.
    fascicolo = _fascicolo(data_prossima_udienza="") if model_code == "CIV_CIT_001" else _fascicolo()
    argomenti = dict(fascicolo=fascicolo, cliente=_cliente(), config=CONFIG, parti=PARTI, dati_fascicolo=dati,
                     narrativa=_narrativa, oggi=OGGI)
    argomenti.update(altro)
    return componi_bozza(domanda, model_code, **argomenti)


@pytest.mark.parametrize("model_code", sorted(CASI))
def test_con_fascicolo_e_anagrafica_completi_ogni_atto_e_completo(model_code):
    domanda, dati = CASI[model_code]
    bozza = _componi(model_code, domanda, dati)
    testo = bozza.testo

    assert "[" not in testo, f"segnaposto residuo in {model_code}:\n{testo}"
    from lex.bozza_atto import parti_mancanti

    assert parti_mancanti(testo, model_code) == [], testo
    assert bozza.mancanti == []
    assert bozza.senza_provenienza == [], bozza.senza_provenienza
    assert "Alfa Costruzioni S.r.l." in testo
    assert "Avv. Laura Verdi" in testo
    if model_code != "STR_COM_001":
        assert "01234567890" in testo  # partita IVA del cliente, dall'anagrafica
    assert "Via Roma 1" in testo
    if model_code in {"STR_COM_001"}:
        for atteso in ("Tribunale di Torino", "1234/2026", "Dott. Paolo Bianchi", "15/03/2027"):
            assert atteso in testo
        return
    if model_code != "CIV_PROC_001":
        assert "Beta Impianti S.p.A." in testo
        assert "09876543210" in testo
        assert "Via Milano 5" in testo
    if not model_code.startswith("STR_"):
        assert "Mario Rossi" in testo  # legale rappresentante, dall'anagrafica
        assert "VRDLRA75B41L219X" in testo
        assert "laura.verdi@pecavvocati.it" in testo
    if model_code in {"CIV_COM_001", "CIV_IST_001"}:
        assert "1234/2026" in testo


def test_dati_della_domanda_entrano_nell_atto_senza_fascicolo():
    domanda = ("Preparami una bozza di ricorso per decreto ingiuntivo per un credito di 5.000 euro da fattura "
               "(dati fittizi: creditore Alfa srl, debitore Beta srl)")
    assert scegli_modello(domanda)[0] == "CIV_RDI_001"
    bozza = componi_bozza(domanda, "CIV_RDI_001", config=CONFIG, oggi=OGGI)
    assert "Ricorre la società Alfa srl" in bozza.testo
    assert "Beta srl" in bozza.testo
    assert "€ 5.000,00" in bozza.testo
    assert "[creditore]" not in bozza.testo
    assert bozza.senza_provenienza == []
    etichette = {m.etichetta for m in bozza.mancanti}
    assert "codice fiscale o partita IVA del cliente" in etichette
    assert "codice fiscale o partita IVA della controparte" in etichette


def test_il_cliente_nominato_nella_domanda_si_compila_dall_anagrafica():
    domanda = "Preparami una diffida: cliente Alfa Costruzioni S.r.l., controparte Gamma srl, importo 2.000 euro"
    bozza = componi_bozza(domanda, "STR_DIFF_001", config=CONFIG, clienti_noti=[_cliente()], oggi=OGGI)
    assert "01234567890" in bozza.testo and "Via Roma 1" in bozza.testo and "Mario Rossi" in bozza.testo
    assert "Gamma srl" in bozza.testo


def test_un_dato_mancante_resta_segnalato_e_non_si_inventa():
    cliente = _cliente(codice_fiscale="", partita_iva="")
    parti = {"controparte_principale": {"nome_completo": "Beta Impianti S.p.A.", "indirizzo": "Via Milano 5, 20121 Milano (MI)"}}
    domanda, dati = CASI["CIV_RDI_001"]
    bozza = _componi("CIV_RDI_001", domanda, dati, cliente=cliente, parti=parti,
                     fascicolo=_fascicolo(cf_controparte=""))
    marcatore = f"[codice fiscale o partita IVA del cliente: {ANAGRAFICA}]"
    assert marcatore in bozza.testo
    assert f"[codice fiscale o partita IVA della controparte: {ANAGRAFICA}]" in bozza.testo
    assert any(m.marcatore == marcatore for m in bozza.mancanti)
    assert "- codice fiscale o partita IVA del cliente: non presente in anagrafica." in bozza.sezione()
    # Nessun codice fiscale o partita IVA diversi da quelli dello studio.
    assert set(re.findall(r"\b\d{11}\b", bozza.testo)) == set()
    assert re.findall(r"\b[A-Z]{6}\d{2}[A-Z]\d{2}[A-Z]\d{3}[A-Z]\b", bozza.testo) == ["RSSMRA80A01L219K", "VRDLRA75B41L219X"]
    assert not bozza.completa


def test_un_dato_che_non_viene_da_nessuna_fonte_e_rilevato():
    domanda, dati = CASI["CIV_CIT_001"]

    def inventa(model_code, payload):
        return {"campi": {"legal_arguments": "Il 03/02/2025 la Delta Servizi S.r.l. ha versato € 7.777,00 con PEC a "
                                             "falso@pec.it."}}

    bozza = _componi("CIV_CIT_001", domanda, dati, narrativa=inventa)
    assert set(bozza.senza_provenienza) >= {"03/02/2025", "€ 7.777,00", "falso@pec.it", "Delta Servizi S.r.l."}
    assert not bozza.completa
    assert "**Attenzione**" in bozza.sezione()


@pytest.mark.parametrize("model_code", sorted(CASI))
def test_ogni_dato_dell_atto_ha_una_fonte(model_code):
    """Fallisce se il compilatore o la composizione scrivono un dato che non è nel fascicolo né nella domanda."""
    domanda, dati = CASI[model_code]
    bozza = _componi(model_code, domanda, dati)
    noti = [domanda, OGGI.strftime("%d/%m/%Y")]
    noti += [str(v) for v in vars(_cliente()).values()] + [str(v) for v in vars(_fascicolo()).values()]
    noti += [str(v) for v in PARTI["controparte_principale"].values()]
    noti += [json.dumps(CONFIG, ensure_ascii=False)]
    noti += [json.dumps({k: v for k, (v, _) in dati.items()}, ensure_ascii=False), "Via Roma 1, 10121 Torino (TO)"]
    noti += [d.valore for d in bozza.compilati if "tariffario" in d.fonte]  # calcoli del software dichiarati
    if model_code == "CIV_PREC_001":
        noti.append("15790")  # somma delle voci intimate, calcolata dal compilatore
    assert dati_senza_provenienza(bozza.testo, noti) == []


def test_dati_dalla_domanda_lato_dell_assistito():
    d = dati_dalla_domanda("Opposizione: creditore Alfa srl, debitore Beta srl, decreto ingiuntivo n. 45/2026 "
                           "notificato il 12/11/2026", "CIV_OPPDI_001")
    assert (d.assistito, d.controparte) == ("Beta srl", "Alfa srl")
    assert d.numero_decreto == "45/2026" and d.data_notifica == "2026-11-12"
    d = dati_dalla_domanda("diffida ad adempiere: committente Mario Rossi, appaltatore Edil Alfa srl")
    assert (d.assistito, d.controparte) == ("Mario Rossi", "Edil Alfa srl")


@pytest.mark.parametrize(("domanda", "atteso"), [
    ("Preparami una lettera al cliente con lo stato della causa e la prossima udienza", "STR_COM_001"),
    ("Preparami un atto di opposizione a decreto ingiuntivo", "CIV_OPPDI_001"),
    ("Preparami una diffida e messa in mora", "STR_MM_001"),
    ("Preparami la comparsa di costituzione e risposta", "CIV_COM_001"),
    ("Preparami un ricorso in materia di lavoro per differenze retributive", "LAV_RIC_001"),
    ("Preparami la procura alle liti per il cliente di questo fascicolo", "CIV_PROC_001"),
    ("Preparami un atto di precetto", "CIV_PREC_001"),
    ("Preparami un atto di citazione per il cliente di questo fascicolo", "CIV_CIT_001"),
])
def test_scelta_del_modello(domanda, atteso):
    assert scegli_modello(domanda)[0] == atteso


def test_senza_modello_certo_nessun_atto():
    assert scegli_modello("Preparami una dichiarazione di rinuncia all'eredità per il cliente fittizio Giorgio Blu") is None


def test_norme_citate_verificate_e_abrogate_segnalate():
    def verifica(estremi):
        return {"stato": "abrogata"} if "702-bis" in estremi else {"stato": "vigente", "url": "https://www.normattiva.it/x"}

    norme = norme_citate("ai sensi degli artt. 633 e 641 c.p.c. e dell'art. 702-bis c.p.c.; art. 13, comma 3, del "
                         "D.P.R. 115/2002", verifica)
    citazioni = {n["citazione"]: n["stato"] for n in norme}
    assert citazioni["art. 633 c.p.c."] == "vigente" and citazioni["art. 641 c.p.c."] == "vigente"
    assert citazioni["art. 702-bis c.p.c."] == "abrogata"
    assert citazioni["art. 13, comma 3 D.P.R. 115/2002"] == "vigente"
    estremi_letti = []
    norme_citate("art. 1454 c.c.", lambda e: estremi_letti.append(e) or {"stato": "vigente"})
    assert estremi_letti == ["art. 1454 R.D. 262/1942"]


# ---------------------------------------------------------------- nessuna scrittura senza conferma


class _Utente:
    def __init__(self, uid="u1", permessi=("fascicoli.leggi", "fascicoli.scrivi")):
        self.id = uid
        self._permessi = set(permessi)

    def ha_permesso(self, permesso):
        return permesso in self._permessi


@pytest.fixture
def app_lex(tmp_path, monkeypatch):
    from flask import Flask

    monkeypatch.setattr("web.services.registro_letture_runtime.percorso_registro", lambda: tmp_path / "registro.json")
    app = Flask(__name__)
    app.secret_key = "prova"
    return app


def test_la_bozza_in_chat_non_salva_e_propone_la_conferma(app_lex, monkeypatch):
    from flask import g, session

    from lex import bozza_atto_runtime as rt

    salvate = []
    monkeypatch.setattr("web.services.lex_bozza_fascicolo.salva_bozza", lambda *a, **k: salvate.append((a, k)))
    domanda, dati = CASI["CIV_RDI_001"]
    monkeypatch.setattr(rt, "prepara_bozza", lambda d, fascicolo_id="": _componi("CIV_RDI_001", d, dati))
    with app_lex.test_request_context("/"):
        g.utente_corrente = _Utente()
        session["tenant_slug"] = "studio-a"
        payload = rt.aggiungi_bozza({"answer": "Analisi.\n\n**Bozza dell'atto** (dal modello)\n\n[creditore]\n\n"
                                               "_Risposta costruita passo per passo._"}, domanda, fascicolo_id="F1")
    assert salvate == []
    assert "[creditore]" not in payload["answer"]
    assert "Dati da completare" in payload["answer"]
    assert payload["answer"].endswith("_Risposta costruita passo per passo._")
    documento = payload["lex_unified_chat"]["renderer_blocks"][-2]
    assert documento["type"] == "document_text" and "Alfa Costruzioni S.r.l." in documento["text"]
    azione = payload["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]
    assert azione["requires_confirmation"] is True and azione["prompt"].startswith("Conferma salvataggio bozza ")
    nonce = azione["prompt"].rsplit(" ", 1)[1]
    proposta = json.loads(rt.percorso_conferma(rt.AMBITO, nonce).read_text(encoding="utf-8"))
    assert proposta["fascicolo"] == "F1" and proposta["utente"] == "u1"


def test_senza_permesso_di_scrittura_nessuna_proposta_di_salvataggio(app_lex, monkeypatch):
    from flask import g

    from lex import bozza_atto_runtime as rt

    domanda, dati = CASI["STR_DIFF_001"]
    monkeypatch.setattr(rt, "prepara_bozza", lambda d, fascicolo_id="": _componi("STR_DIFF_001", d, dati))
    with app_lex.test_request_context("/"):
        g.utente_corrente = _Utente(permessi=("fascicoli.leggi",))
        payload = rt.aggiungi_bozza({"answer": "Analisi."}, domanda, fascicolo_id="F1")
    etichette = [a["label"] for a in payload["lex_unified_chat"]["renderer_blocks"][-1]["items"]]
    assert etichette == ["Apri il modello nel compilatore"]


def test_la_conferma_salva_solo_per_lo_stesso_utente_e_studio(app_lex, monkeypatch):
    from flask import g, session

    from lex import bozza_atto_runtime as rt

    salvate = []
    monkeypatch.setattr("web.services.lex_bozza_fascicolo.salva_bozza",
                        lambda fid, **k: salvate.append((fid, k)) or {"salvata": True, "nome": "bozza.pdf", "da_completare": []})
    monkeypatch.setattr("lex.fascicolo_accesso.fascicolo_accessibile", lambda fid: True)
    nonce = "a" * 24
    rt.crea_conferma(rt.AMBITO, nonce, {"utente": "u1", "studio": "studio-a", "creato": time.time(), "fascicolo": "F1",
                                        "modello": "CIV_RDI_001", "titolo": "Ricorso", "testo": "Testo"})
    with app_lex.test_request_context("/"):
        g.utente_corrente = _Utente(uid="u2")
        session["tenant_slug"] = "studio-a"
        altro = rt.conferma_salvataggio_http_payload(f"Conferma salvataggio bozza {nonce}")
    assert salvate == [] and "non è più valida" in altro["answer"]
    nonce = "b" * 24
    rt.crea_conferma(rt.AMBITO, nonce, {"utente": "u1", "studio": "studio-a", "creato": time.time(), "fascicolo": "F1",
                                        "modello": "CIV_RDI_001", "titolo": "Ricorso", "testo": "Testo"})
    with app_lex.test_request_context("/"):
        g.utente_corrente = _Utente(uid="u1")
        session["tenant_slug"] = "studio-a"
        esito = rt.conferma_salvataggio_http_payload(f"Conferma salvataggio bozza {nonce}")
        di_nuovo = rt.conferma_salvataggio_http_payload(f"Conferma salvataggio bozza {nonce}")
    assert [s[0] for s in salvate] == ["F1"] and "Salvata" in esito["answer"]
    assert "non è più valida" in di_nuovo["answer"]


def test_il_testo_salvato_usa_i_segnaposto_del_registro():
    from lex.bozza_atto_runtime import _testo_da_salvare

    domanda, dati = CASI["CIV_RDI_001"]
    bozza = _componi("CIV_RDI_001", domanda, dati, cliente=_cliente(codice_fiscale="", partita_iva=""))
    testo = _testo_da_salvare(bozza)
    assert "[da completare: codice fiscale o partita IVA del cliente (non presente in anagrafica)]" in testo
    from pct.bozze_passi.modello import da_completare

    assert da_completare(testo)


def test_cliente_dalla_domanda_non_ha_dati_inventati():
    bozza = componi_bozza("Preparami una procura alle liti per il cliente Giulia Neri", "CIV_PROC_001", config=CONFIG,
                          oggi=OGGI)
    assert "Giulia Neri" in bozza.testo
    assert f"[residenza o sede del cliente: {ANAGRAFICA}]" in bozza.testo
    assert bozza.senza_provenienza == []
    assert isinstance(bozza.to_dict()["mancanti"], list) and SimpleNamespace


def test_genere_della_persona_fisica_dal_codice_fiscale():
    cliente = Cliente(id="CL2", tipo=TipoCliente.PERSONA_FISICA, nome="Sara", cognome="Bianchi",
                      codice_fiscale="BNCSRA95A55L219X")
    cliente.indirizzo_residenza = Indirizzo(via="Via Po", civico="3", cap="10124", comune="Torino", provincia="TO")
    bozza = componi_bozza("Preparami la procura alle liti per il cliente di questo fascicolo", "CIV_PROC_001",
                          fascicolo=_fascicolo(nome_cliente="Bianchi Sara"), cliente=cliente, config=CONFIG, oggi=OGGI)
    assert "La sottoscritta Bianchi Sara" in bozza.testo
    assert "/a" not in bozza.testo


def test_conferma_scaduta_o_assente_per_le_parti_narrative(app_lex):
    from flask import g, session

    from lex import bozza_atto_runtime as rt

    with app_lex.test_request_context("/"):
        g.utente_corrente = _Utente(permessi=("fascicoli.leggi", "ai.usa"))
        session["tenant_slug"] = "studio-a"
        esito = rt.narrativa_http_payload("Scrivi le parti narrative della bozza " + "c" * 24)
        assert "non è più valida" in esito["answer"]
        assert rt.narrativa_http_payload("Scrivi una lettera") is None


Q115 = ("Preparami un'istanza al giudice per sollecitare il rinvio pregiudiziale alla Corte di giustizia su "
        "un'interpretazione della direttiva 93/13.")


def test_il_modello_generico_non_sostituisce_la_bozza_specifica_della_regola(app_lex, monkeypatch):
    """Q115: l'istanza di rinvio pregiudiziale (art. 267 TFUE) scritta dalla regola resta; l'istanza generica no."""
    from flask import g

    from lex import bozza_atto_runtime as rt

    chiamate = []
    monkeypatch.setattr(rt, "prepara_bozza", lambda *a, **k: chiamate.append(a) or None)
    risposta = "**Bozza dell'atto** (dal modello UE)\n\nIstanza di rinvio pregiudiziale ex art. 267 TFUE"
    with app_lex.test_request_context("/"):
        g.utente_corrente = _Utente()
        payload = rt.aggiungi_bozza({"answer": risposta}, Q115, bozza_della_regola="ISTANZA DI RINVIO PREGIUDIZIALE")
    assert payload["answer"] == risposta and chiamate == []


def test_specifico_prima_del_generico_nella_scelta_del_modello():
    from lex.bozza_atto import e_generico

    # Senza un modello specifico certo, l'istanza al giudice usa il modello generico.
    assert scegli_modello("Preparami un'istanza al giudice per il cliente di questo fascicolo")[0] == "CIV_IST_001"
    assert e_generico("CIV_IST_001") and not e_generico("CIV_OPPDI_001")
    # Un modello specifico del catalogo vince sulla parola «istanza».
    assert scegli_modello("Preparami un'istanza di rinvio dell'udienza penale")[0] != "CIV_IST_001"


def test_istanza_senza_contenuto_ha_comunque_tutte_le_parti_segnalate():
    from lex.bozza_atto import parti_mancanti

    bozza = _componi("CIV_IST_001", "Preparami un'istanza al giudice per il cliente di questo fascicolo",
                     {"court_name": ("Tribunale di Torino", "fascicolo")}, narrativa=None)
    assert parti_mancanti(bozza.testo, "CIV_IST_001") == []
    assert "[esposizione dei fatti:" in bozza.testo and "[provvedimento richiesto al giudice:" in bozza.testo
    assert bozza.testo.rstrip().endswith("Avv. Laura Verdi")


def test_generico_escluso_se_l_harness_chiede_lo_strumento(app_lex, monkeypatch):
    from flask import g

    from lex import bozza_atto_runtime as rt

    monkeypatch.setattr(rt, "prepara_bozza", lambda *a, **k: pytest.fail("bozza generica non attesa"))
    risposta = "**Serve una precisazione**\n- istanza di rinvio pregiudiziale (art. 267 TFUE) o ricorso per cassazione"
    with app_lex.test_request_context("/"):
        g.utente_corrente = _Utente()
        assert rt.aggiungi_bozza({"answer": risposta}, Q115)["answer"] == risposta


def test_la_data_di_notifica_senza_il_titolo_non_entra_nel_precetto():
    from lex.bozza_atto_runtime import scarta_date_senza_atto

    valori = {"title_service_date": ("27/05/2026", "fatti verificati"), "principal_amount": ("500", "fatti verificati")}
    avvisi = scarta_date_senza_atto("CIV_PREC_001", valori)
    assert valori == {} and "27/05/2026" in avvisi[0] and len(avvisi) == 2
    valori = {"title_service_date": ("2026-11-10", "x"), "enforcement_title": ("sentenza n. 1/2026", "x")}
    assert scarta_date_senza_atto("CIV_PREC_001", valori) == [] and "title_service_date" in valori


def test_f23_cosa_ho_capito_nomina_il_creditore():
    from lex.harness.fatti import leggi_fatti

    f = leggi_fatti("Preparami una bozza di ricorso per decreto ingiuntivo per un credito di 5.000 euro da fattura "
                    "(dati fittizi: creditore Alfa srl, debitore Beta srl)")
    assert (f.assistita.nome, f.controparte.nome) == ("Alfa srl", "Beta srl")
    # In un'opposizione il creditore è la controparte: non diventa la parte assistita.
    assert leggi_fatti("Opposizione a decreto ingiuntivo: creditore Alfa srl").assistita.nome == ""


def test_controparte_pubblica_completata_dall_indice_pa():
    """Il Ministero senza sede in anagrafica: sede, CF e PEC dall'IndicePA; difesa ex lege dell'Avvocatura."""
    from urllib.parse import urlsplit

    from pct.indice_pa import fonte, trova_ente

    indirizzo = urlsplit(fonte()["url"])
    assert (indirizzo.scheme, indirizzo.hostname) == ("https", "indicepa.gov.it")
    ministero = trova_ente("Ministero dell'Istruzione e del Merito")
    assert ministero and ministero["cf"] == "80185250588"
    assert trova_ente("MIM") == ministero
    fascicolo = _fascicolo(controparte="Ministero dell'Istruzione e del Merito", cf_controparte="",
                           avvocato_controparte="Avvocatura Distrettuale dello Stato di Torino")
    domanda, dati = CASI["CIV_RDI_001"]
    bozza = _componi("CIV_RDI_001", domanda, dati, fascicolo=fascicolo, parti={})
    assert "80185250588" in bozza.testo and "Viale di Trastevere" in bozza.testo and "00153 Roma (RM)" in bozza.testo
    assert "con domicilio ex lege presso l'Avvocatura Distrettuale dello Stato di Torino (art. 11 R.D. 1611/1933)" in bozza.testo
    assert not any("controparte" in m.etichetta for m in bozza.mancanti)
    assert bozza.senza_provenienza == []
    assert any("IndicePA" in d.fonte for d in bozza.compilati)
    assert trova_ente("Società inesistente di prova") is None


# ---------------------------------------------------------------- parti narrative per blocchi brevi

FATTI_STESURA = ["Parte assistita: Alfa Costruzioni S.r.l.", "Controparte: Beta Impianti S.p.A.",
                 "Documento nel fascicolo: Fattura n. 12/2026", "Data di deposito del ricorso: 01/06/2026"]
NORME_STESURA = [{"citazione": "art. 633 c.p.c.",
                  "testo": "Art. 633. (Condizione di ammissibilità). Su domanda di chi è creditore di una somma liquida "
                           "di danaro, il giudice competente pronuncia ingiunzione di pagamento. Altro comma."}]


def _scrivi(risposte):
    from lex.bozza_narrativa import scrivi_blocchi_brevi

    coda = list(risposte)
    payload = {"facts": "", "legal_arguments": "", "requests_or_conclusions": ""}
    return scrivi_blocchi_brevi(model_code="CIV_CIT_001", payload=payload,
                                campi_modello=["facts", "legal_arguments", "requests_or_conclusions"],
                                atto="Atto di Citazione", richiesta="citazione", fatti=FATTI_STESURA,
                                norme=NORME_STESURA, chiama_modello=lambda s, m: (coda.pop(0), "ollama:iusentra-lex:9b"),
                                noti=[])


def test_stesura_per_blocchi_il_codice_inserisce_fatti_e_norme():
    esito = _scrivi(["N1: Il credito della parte assistita è liquido ed è provato per iscritto.", "C2, C3"])
    fatto = esito.campi["facts"]
    assert "Parte assistita: Alfa Costruzioni S.r.l." in fatto and "01/06/2026" in fatto
    assert "Fattura n. 12/2026" in fatto
    diritto = esito.campi["legal_arguments"]
    assert diritto.startswith("Ai sensi dell'art. 633 c.p.c., secondo cui «Su domanda di chi è creditore di una somma "
                              "liquida di danaro, il giudice competente pronuncia ingiunzione di pagamento.»")
    assert "provato per iscritto" in diritto
    conclusioni = esito.campi["requests_or_conclusions"]
    assert "1) condannare la controparte al pagamento" in conclusioni and "(art. 91 c.p.c.)" in conclusioni
    assert [a for a in esito.avvertenze if not a.startswith("Fatto: riporta i soli dati verificati")] == []


def test_stesura_scarta_i_dati_scritti_a_mano_e_segnala_cosa_manca():
    esito = _scrivi(["N1: Il 3 marzo 2025 la controparte ha pagato 7.777 euro ai sensi dell'art. 2043 c.c.",
                     "MANCANO: le domande da proporre e i conteggi delle somme."])
    assert "legal_arguments" not in esito.campi and "requests_or_conclusions" not in esito.campi
    assert any("Diritto: nessuna motivazione ha superato i controlli" in a for a in esito.avvertenze)
    assert any("Conclusioni: da completare, mancano le domande da proporre" in a for a in esito.avvertenze)
    assert "facts" in esito.campi  # il fatto viene dal fascicolo


def test_stesura_ignora_norme_inesistenti_e_rigetto_per_chi_agisce():
    esito = _scrivi(["N9: Norma inesistente.", "C2, C4"])
    assert "legal_arguments" not in esito.campi
    assert "rigettare" not in esito.campi["requests_or_conclusions"]


def test_documenti_di_merito_senza_ricevute_e_file_tecnici():
    from lex.bozza_atto_runtime import documento_di_merito

    for tecnico in ("ACCETTAZIONE: Richiesta pagamento.eml", "DatiAtto.xml.p7m", "26830376s.pdf", "rt_15E000.PDF",
                    "17_03_2026 ore_ 10_05 CONSEGNA_ Richiesta.eml", "COPIA NON CRITTOGRAFATA DEPOSITO TELEMATICO: Ricorso.EML"):
        assert not documento_di_merito(tecnico), tecnico
    for merito in ("Contratto 24-25.PDF", "Lettera di diffida Carta Docenti.PDF", "Sentenza Cassazione.PDF"):
        assert documento_di_merito(merito)


def test_diritto_dai_principi_verificati_dell_harness():
    from lex.bozza_narrativa import scrivi_blocchi_brevi

    punti = [{"testo": "La carta elettronica spetta al docente con supplenza annuale su posto vacante e disponibile.",
              "fonti": [{"norma": "art. 1 l. 107/2015", "comma": "", "ancora": "del docente con contratto di supplenza annuale"}]}]
    coda = ["P1: F1, F99", "C1, C3, C4"]
    esito = scrivi_blocchi_brevi(model_code="LAV_RIC_001", payload={"legal_arguments": "", "requests_or_conclusions": ""},
                                 campi_modello=["legal_arguments", "requests_or_conclusions"], atto="Ricorso",
                                 richiesta="ricorso", fatti=FATTI_STESURA, norme=[], noti=[], punti=punti,
                                 chiama_modello=lambda s, m: (coda.pop(0), "m"), dati_da_acquisire=["anni scolastici"],
                                 rimedio="ricorso ex art. 414 c.p.c. per l'accertamento del diritto alla carta e la condanna "
                                         "del Ministero all'attribuzione")
    diritto = esito.campi["legal_arguments"]
    assert "(art. 1 l. 107/2015)" in diritto and "«del docente con contratto di supplenza annuale»" in diritto
    assert "Nel caso in esame il principio trova riscontro in: Fattura n. 12/2026." in diritto
    conclusioni = esito.campi["requests_or_conclusions"]
    assert "1) disporre l'accertamento del diritto alla carta e la condanna del Ministero all'attribuzione" in conclusioni
    assert "rivalutazione monetaria" in conclusioni  # rito del lavoro: art. 429 c.p.c.
    assert any("anni scolastici" in a for a in esito.avvertenze)


def test_fatto_con_i_fatti_di_merito_e_i_documenti_numerati():
    from lex.bozza_narrativa import scrivi_blocchi_brevi

    merito = [{"data": "2026-03-17", "etichetta": "Diffida e messa in mora del 17/03/2026", "documento": "Diffida.pdf",
               "pagina": "1"},
              {"data": "2024-09-12", "etichetta": "Contratto di lavoro a tempo determinato dal 12/09/2024 al 30/06/2025",
               "documento": "Contratto 24-25.PDF", "pagina": ""}]
    fatti = FATTI_STESURA + ["Documento nel fascicolo: Contratto 24-25.PDF", "Documento nel fascicolo: Diffida.pdf"]
    esito = scrivi_blocchi_brevi(model_code="LAV_RIC_001", payload={"facts": ""}, campi_modello=["facts"], atto="Ricorso",
                                 richiesta="ricorso", fatti=fatti, norme=[], noti=[], chiama_modello=lambda s, m: ("", "m"),
                                 fatti_merito=merito)
    righe = esito.campi["facts"].splitlines()
    assert righe[:2] == ["1. Contratto di lavoro a tempo determinato dal 12/09/2024 al 30/06/2025 (doc. 1).",
                         "2. Diffida e messa in mora del 17/03/2026 (doc. 2, pag. 1)."]
    assert esito.documenti[:2] == ["Contratto 24-25.PDF", "Diffida.pdf"] and "Fattura n. 12/2026" in esito.documenti


def test_nome_di_parte_troppo_corto_si_scarta():
    """24/12/2026: la riga dei nomi troppo corti era provata solo per caso; il confronto di copertura la perdeva."""
    from lex.bozza_atto import dati_dalla_domanda

    dati = dati_dalla_domanda("creditore Al, debitore Beta srl, euro 1.000")
    assert "Al" not in json.dumps(vars(dati), default=lambda o: getattr(o, "__dict__", str(o))).split('"')
    assert "Beta srl" in json.dumps(vars(dati), default=lambda o: getattr(o, "__dict__", str(o)))


def test_assistito_diverso_dal_cliente_del_fascicolo_vale_l_anagrafica():
    """24/12/2026: l'avviso del cliente diverso era provato solo per caso; il confronto di copertura lo perdeva."""
    bozza = componi_bozza("Preparami una procura alle liti per il cliente Giulia Neri", "CIV_PROC_001",
                          fascicolo=_fascicolo(nome_cliente="Alfa Costruzioni S.r.l."), cliente=_cliente(),
                          config=CONFIG, oggi=OGGI)
    assert any("La domanda indica «Giulia Neri», ma il cliente del fascicolo è" in a for a in bozza.avvertenze)
    assert "Giulia Neri" not in bozza.testo
