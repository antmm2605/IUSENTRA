"""Segretaria al telefono: riassunto e nomi dei documenti, materia della pratica, raccolta delle note, correzione dei documenti."""
from __future__ import annotations

import io
import re
from types import SimpleNamespace

import pytest

from tests.test_lex_segretaria_capacita import NONCE, LexFinto, chiamata  # noqa: F401 - la chiamata dall'endpoint reale

assert LexFinto


# ---------------------------------------------------------------- nomi dei documenti detti in modo umano
@pytest.mark.parametrize("nome, atteso", [
    ("COPIA NON CRITTOGRAFATA DEPOSITO TELEMATICO: Ricorso Gallo (originale notificato).pdf RG: 1134 - 2025 [JQ261-L01] [RefID_001_d8aaJo3qzf]",
     "copia del deposito telematico, Ricorso Gallo (originale notificato)"),
    ("Ordinanza note scritte.pdf.p7m", "Ordinanza note scritte"),
    ("ricorso_1234_enc.pdf", "ricorso 1234 enc"),
    ("ACCETTAZIONE: Notificazione ai sensi della legge n. 53 - 1994 [JQ261-L01] [Notifica_ID:oNbAboCm]",
     "ricevuta di accettazione, Notificazione ai sensi della legge n. 53 - 1994"),
    ("Sentenza n. 308/2026.pdf", "Sentenza n. 308/2026"),
])
def test_nome_del_documento_senza_estensione_e_codici(nome, atteso):
    from web.services.lex_segretaria_documenti import nome_umano

    assert nome_umano(nome) == atteso


def test_voce_senza_estensioni_e_codici_ma_con_il_ruolo_della_pratica():
    from web.services.lex_segretaria_documenti import voce_documenti

    detto = voce_documenti("Per Gallo contro MIM, RG 1134/2025, TRIBUNALE DI NOVARA. Numero 1. COPIA NON CRITTOGRAFATA DEPOSITO "
                           "TELEMATICO: Ricorso Gallo (originale notificato).pdf RG: 1134, 2025 [JQ261-L01] [RefID_001_d8aaJo3qzf], "
                           "caricamento: domenica 31 maggio. I più recenti: 20200029s.pdf; nota.docx.")
    assert detto == ("Per Gallo contro MIM, RG 1134/2025, TRIBUNALE DI NOVARA. Numero 1. Copia del deposito telematico, Ricorso Gallo "
                     "(originale notificato), caricato domenica 31 maggio. I più recenti: 20200029s; nota.")
    # Le parentesi quadre che non sono codici del deposito restano (avviso di illegittimità costituzionale di una norma).
    assert voce_documenti("Le leggo l’articolo 5. [AVVISO: vedi note.] 1. Chi intende.") == "Le leggo l’articolo 5. [AVVISO: vedi note.] 1. Chi intende."


# ---------------------------------------------------------------- riassunto da avvocato
def _pratica():
    return SimpleNamespace(id="F1", nome_cliente="Rossi Mario", controparte="Beta S.r.l.", tribunale="Tribunale di Bari",
                           oggetto="Pagamento di fatture", titolo="Rossi c. Beta")


def test_riassunto_composto_da_fascicolo_e_passaggi_letterali(monkeypatch):
    from web.services import lex_segretaria_documenti as documenti

    monkeypatch.setattr("web.services.archivio_letture_runtime.pagine_documento", lambda pratica, documento: [
        "Ricorso. Il ricorrente chiede la condanna al pagamento di euro 12.000.", "P.Q.M. il giudice fissa l'udienza del 13/01/2027."])
    testo = ("Ricorso. Il ricorrente chiede la condanna al pagamento di euro 12.000. "
             "P.Q.M. il giudice fissa l'udienza del 13/01/2027.")
    passaggi = {"domande": "Il ricorrente chiede la condanna al pagamento di euro 12.000.",
                "udienza": "il giudice fissa l'udienza del 13/01/2027."}
    documento = SimpleNamespace(id="D1", nome="ricorso_1234_enc.pdf", data_caricamento="2026-03-12T10:00:00")
    riassunto = documenti.riassunto(_pratica(), documento, "ricorso_1234_enc.pdf", testo, "pdf", lambda tema: passaggi.get(tema, ""))
    assert riassunto.startswith("Riassunto di ricorso 1234 enc, caricato il 12/03/2026.")
    assert "Parti, dal fascicolo: assistiamo Rossi Mario contro Beta S.r.l., davanti a Tribunale di Bari." in riassunto
    assert "Oggetto, dal fascicolo: Pagamento di fatture." in riassunto
    assert "Richieste: «Il ricorrente chiede la condanna al pagamento di euro 12.000.» (pagina 1)." in riassunto
    assert "Udienza: «il giudice fissa l'udienza del 13/01/2027.» (pagina 2)." in riassunto
    # Ciò che il testo non dice non compare: nessuna decisione e nessun termine inventati.
    assert "Decisione:" not in riassunto and "Termini:" not in riassunto
    assert riassunto.endswith("Se vuole, le leggo un punto per intero.")


def test_riassunto_dice_quando_il_testo_non_da_nulla_di_verificabile(monkeypatch):
    from web.services import lex_segretaria_documenti as documenti

    monkeypatch.setattr("web.services.archivio_letture_runtime.pagine_documento", lambda pratica, documento: [])
    documento = SimpleNamespace(id="D1", nome="scansione.pdf", data_caricamento="")
    riassunto = documenti.riassunto(_pratica(), documento, "scansione.pdf", "testo senza passaggi riconoscibili", "ocr", lambda tema: "")
    assert riassunto.startswith("Riassunto di scansione. Parti, dal fascicolo: assistiamo Rossi Mario contro Beta S.r.l.")
    assert "non trovo passaggi certi su richieste, decisione, udienza o termini: non li ricostruisco" in riassunto
    assert "Richieste:" not in riassunto and "Decisione:" not in riassunto


def test_riassumilo_senza_documento_aperto_non_diventa_una_domanda_di_diritto(chiamata):
    assert chiamata.dico("Riassumilo")["text"].startswith("Non ho un documento aperto da riassumere.")
    assert chiamata.lex.comandi == []


def test_riassunto_con_i_fatti_di_merito_e_la_pagina(monkeypatch):
    from web.services import lex_segretaria_documenti as documenti

    fatto = SimpleNamespace(campo="merito_decisione", valore_letto="Il Tribunale ha accolto il ricorso con sentenza del 23/04/2026.",
                            verifica="verificata", prove=[{"codice": "pagina", "esito": "ok", "dettaglio": "3"}])
    incerto = SimpleNamespace(campo="merito_diffida", valore_letto="Diffida ricevuta il 02/02/2026.", verifica="plausibile", prove=[])
    monkeypatch.setattr("pct.archivio_letture.estrazione_merito.estrai_merito", lambda *a, **k: [fatto, incerto])
    monkeypatch.setattr("web.services.archivio_letture_runtime.pagine_documento", lambda pratica, documento: [])
    documento = SimpleNamespace(id="D1", nome="Sentenza.pdf", data_caricamento="2026-04-24")
    riassunto = documenti.riassunto(_pratica(), documento, "Sentenza.pdf", "testo", "ocr", lambda tema: "")
    assert "Decisione: Il Tribunale ha accolto il ricorso con sentenza del 23/04/2026 (pagina 3)." in riassunto
    assert "Diffida: Diffida ricevuta il 02/02/2026 — lettura da confrontare con l’originale." in riassunto
    assert "riconoscimento ottico" in riassunto


# ---------------------------------------------------------------- materia della pratica nelle domande giuridiche
@pytest.mark.parametrize("campi, attesa", [
    ({"tipo_procedimento": "Lavoro - retribuzione", "tribunale": "TRIBUNALE DI TORINO"}, "civile"),
    ({"tribunale": "Procura della Repubblica di Bari", "oggetto": "art. 640 c.p."}, "penale"),
    ({"tribunale": "TAR Lazio"}, "amministrativo"),
    ({"tribunale": "Corte di giustizia tributaria", "area_pratica": "Tributario"}, "tributario"),
    ({"oggetto": "consulenza"}, ""),
])
def test_materia_del_fascicolo_solo_se_certa(campi, attesa):
    from web.services.lex_segretaria_documenti import materia_del_fascicolo

    assert materia_del_fascicolo(SimpleNamespace(**campi)) == attesa
    assert materia_del_fascicolo(None) == ""


def test_dentro_una_pratica_non_si_chiede_civile_o_penale(chiamata, monkeypatch):
    from web.services import lex_colloquio_ponte as ponte

    chiamata.pratica.tipo_procedimento, chiamata.pratica.area_pratica = "Lavoro", ""
    chieste = []

    def lex(domanda, stato, aperto=""):
        chieste.append((domanda, aperto))
        if "nel procedimento civile" in domanda:
            return "L'appello si propone entro trenta giorni dalla notificazione della sentenza (art. 325 c.p.c.).", []
        return ("La domanda riguarda un'impugnazione, ma non dice se il procedimento è civile o penale. "
                "Intende procedimento civile o procedimento penale?"), []

    monkeypatch.setattr(ponte, "risposta_di_lex", lex)
    risposta = chiamata.dico("Entro quanto si propone appello contro una sentenza del tribunale?", "F1")
    assert chieste == [("Entro quanto si propone appello contro una sentenza del tribunale?", "F1"),
                       ("Entro quanto si propone appello contro una sentenza del tribunale nel procedimento civile?", "F1")]
    assert "Intende procedimento civile" not in risposta["text"]
    assert risposta["text"].startswith("Per questa pratica, che è un procedimento civile: L'appello si propone entro trenta giorni")
    # Fuori da una pratica valgono le regole della chat: la domanda di Lex AI resta, senza indovinare la materia.
    chiamata.nuova()
    chieste.clear()
    fuori = chiamata.dico("Entro quanto si propone appello contro una sentenza del tribunale?")
    assert len(chieste) == 1 and "civile o" in fuori["text"]


# ---------------------------------------------------------------- raccolta delle note dell'avvocato
def test_archivio_delle_note_per_utente_con_eliminazione_logica(tmp_path):
    from pct.note_avvocato import ArchivioNote, percorso_archivio

    archivio = ArchivioNote(percorso_archivio({"STUDIO_DB": str(tmp_path / "studio" / "studio.db")}))
    assert archivio.percorso.name == "note_avvocato.sqlite" and archivio.percorso.parent.name == "intelligence"
    assert archivio.elenco("avv") == []
    prima = archivio.aggiungi("avv", "  Comprare le   marche da bollo ", origine="voce")
    seconda = archivio.aggiungi("avv", "Richiamare il collega", origine="chat")
    archivio.aggiungi("altro", "Nota di un altro utente")
    assert prima.testo == "Comprare le marche da bollo" and prima.origine == "voce"
    assert [n.testo for n in archivio.elenco("avv")] == ["Richiamare il collega", "Comprare le marche da bollo"]
    assert [n.id for n in archivio.elenco("avv", cerca="marche")] == [prima.id]
    # Le note sono di chi le ha scritte: un altro utente non le legge e non le elimina.
    assert archivio.get("altro", prima.id) is None and archivio.elimina("altro", prima.id) is False
    assert archivio.elimina("avv", prima.id) is True and archivio.elimina("avv", prima.id) is False
    assert [n.id for n in archivio.elenco("avv")] == [seconda.id]
    for sbagliata in ("", "   ", "x" * 2001):
        with pytest.raises(ValueError):
            archivio.aggiungi("avv", sbagliata)


@pytest.fixture
def contesto_lex(tmp_path, monkeypatch):
    from flask import Flask, g, session

    from lex import http_correggi_documento, http_note_avvocato

    app = Flask(__name__)
    app.secret_key = "solo-collaudo"
    permessi = {"agenda.leggi", "agenda.scrivi", "fascicoli.leggi", "fascicoli.scrivi"}
    for modulo in (http_note_avvocato, http_correggi_documento):
        monkeypatch.setattr(modulo, "percorso_conferma", lambda ambito, nonce: tmp_path / f"conferme_{ambito}" / nonce)
        monkeypatch.setattr(modulo, "crea_conferma", lambda ambito, nonce, proposta: (
            (tmp_path / f"conferme_{ambito}").mkdir(exist_ok=True),
            (tmp_path / f"conferme_{ambito}" / nonce).write_text(__import__("json").dumps(proposta), encoding="utf-8")))
    with app.test_request_context("/"):
        g.utente_corrente = SimpleNamespace(id="avv", username="avv", ha_permesso=lambda p: p in permessi)
        g.data_paths = {"STUDIO_DB": str(tmp_path / "studio" / "studio.db")}
        session["tenant_slug"] = "studio"
        yield SimpleNamespace(permessi=permessi, tmp=tmp_path, g=g)


def _blocchi(payload):
    return (payload.get("lex_unified_chat") or {}).get("renderer_blocks") or []


def _conferma(payload):
    voce = next(v for b in _blocchi(payload) for v in (b.get("items") or b.get("actions") or []) if v.get("requires_confirmation"))
    assert re.fullmatch(r"Conferma .+ [a-f0-9]{24}", voce["prompt"])
    return voce["prompt"]


def _testo(payload):
    return str(payload.get("answer") or payload.get("risposta") or "")


def test_note_in_chat_aggiunta_lettura_ed_eliminazione_solo_con_conferma(contesto_lex):
    from lex.http_note_avvocato import note_avvocato_http_payload as lex
    from web.services import note_avvocato_runtime as note

    assert lex("Quali udienze ho domani?") is None
    assert "Non hai ancora note" in _testo(lex("Mostra le mie note"))
    proposta = lex("Aggiungi alle mie note “Comprare le marche da bollo”", "voce")
    assert note.note_dell_utente() == [], "la proposta non deve scrivere"
    conferma = _conferma(proposta)
    assert conferma.startswith("Conferma nuova nota ")
    assert "Nota salvata" in _testo(lex(conferma))
    salvate = note.note_dell_utente()
    assert [(n.testo, n.origine) for n in salvate] == [("Comprare le marche da bollo", "voce")]
    # Il codice è monouso.
    assert "non è più valida" in _testo(lex(conferma)) and len(note.note_dell_utente()) == 1
    assert "1. Comprare le marche da bollo" in _testo(lex("Leggi le mie note"))
    eliminazione = lex(f"Elimina la mia nota id {salvate[0].id}")
    assert len(note.note_dell_utente()) == 1
    assert "Nota eliminata" in _testo(lex(_conferma(eliminazione))) and note.note_dell_utente() == []
    assert "Non trovo questa nota" in _testo(lex(f"Elimina la mia nota id {salvate[0].id}"))


def test_note_in_chat_rispettano_i_permessi(contesto_lex):
    from lex.http_note_avvocato import note_avvocato_http_payload as lex

    contesto_lex.permessi.discard("agenda.scrivi")
    assert "non consente di modificare le note" in _testo(lex("Aggiungi alle mie note “Prova”"))
    contesto_lex.permessi.discard("agenda.leggi")
    assert "non consente di consultare le note" in _testo(lex("Mostra le mie note"))


def test_api_della_pagina_le_mie_note(tmp_path, monkeypatch):
    from flask import Flask, g

    from web.blueprints import api_v1_note_avvocato as modulo

    monkeypatch.setattr(modulo, "_audit_event", lambda *a, **k: None)
    app = Flask(__name__)
    app.secret_key = "solo-collaudo"
    app.config["TESTING"] = True
    utente = {"id": "avv", "permessi": {"agenda.leggi", "agenda.scrivi"}}
    app.register_blueprint(modulo.api_v1_note_avvocato, url_prefix="/api/v1/ui/note-avvocato")

    @app.before_request
    def _identita():
        g.utente_corrente = SimpleNamespace(id=utente["id"], username=utente["id"], is_authenticated=True,
                                            ha_permesso=lambda p: p in utente["permessi"])
        g.data_paths = {"STUDIO_DB": str(tmp_path / "studio" / "studio.db")}

    monkeypatch.setattr("web.blueprints.api_v1_react._richiedi_auth", lambda f: f, raising=False)
    with app.test_client() as client:
        prima = client.get("/api/v1/ui/note-avvocato")
        if prima.status_code in (401, 302):
            pytest.skip("il decoratore di autenticazione richiede la sessione completa dell'applicazione")
        assert prima.get_json() == {"ok": True, "note": [], "puo_scrivere": True}
        assert client.post("/api/v1/ui/note-avvocato", json={"testo": ""}).status_code == 400
        nuova = client.post("/api/v1/ui/note-avvocato", json={"testo": "Richiamare il collega"}).get_json()
        assert nuova["ok"] and nuova["nota"]["origine"] == "pagina" and re.fullmatch(r"\d\d/\d\d/\d{4} \d\d:\d\d", nuova["nota"]["creataIl"])
        assert [n["testo"] for n in client.get("/api/v1/ui/note-avvocato").get_json()["note"]] == ["Richiamare il collega"]
        # Un altro utente dello studio non vede e non elimina la nota.
        utente["id"] = "altro"
        assert client.get("/api/v1/ui/note-avvocato").get_json()["note"] == []
        assert client.post(f"/api/v1/ui/note-avvocato/{nuova['nota']['id']}/elimina", json={}).status_code == 404
        utente["id"] = "avv"
        utente["permessi"] = {"agenda.leggi"}
        assert client.post("/api/v1/ui/note-avvocato", json={"testo": "x"}).status_code == 403
        assert client.post(f"/api/v1/ui/note-avvocato/{nuova['nota']['id']}/elimina", json={}).status_code == 403
        utente["permessi"] = {"agenda.leggi", "agenda.scrivi"}
        assert client.post(f"/api/v1/ui/note-avvocato/{nuova['nota']['id']}/elimina", json={}).get_json()["ok"]
        utente["permessi"] = set()
        assert client.get("/api/v1/ui/note-avvocato").status_code == 403


def test_leggimi_le_mie_note_ed_eliminazione_a_voce(chiamata):
    from web.services import note_avvocato_runtime as note

    assert chiamata.dico("Leggimi le mie note")["text"].startswith("Non ha ancora note.")
    with chiamata.app.test_request_context():
        chiamata.identita()
        note.aggiungi_nota("Comprare le marche da bollo", origine="voce")
        note.aggiungi_nota("Richiamare il collega Bianchi", origine="pagina")
    lette = chiamata.dico("Leggimi le mie note")
    assert lette["text"].startswith("Ha due note. 1. Richiamare il collega Bianchi, del ")
    assert "2. Comprare le marche da bollo, del " in lette["text"] and chiamata.lex.comandi == []
    proposta = chiamata.dico("Elimina la nota sulle marche")
    assert re.fullmatch(r"elimina la mia nota id [a-f0-9]{12}", chiamata.lex.comandi[-1])
    assert chiamata.stato()["conferma_tipo"] == "eliminazione" and "dica «confermo l’eliminazione»" in proposta["voice"]
    assert "conferma esplicita" in chiamata.dico("sì")["text"] and chiamata.lex.scritture == []
    chiamata.dico("confermo l'eliminazione")
    assert chiamata.lex.scritture == [f"Conferma eliminazione nota {NONCE}"]
    chiamata.nuova()
    assert "Quale nota elimino?" in chiamata.dico("Elimina la nota sul viaggio")["text"]


# ---------------------------------------------------------------- correzione dei documenti caricati
def _word(*paragrafi) -> bytes:
    from docx import Document

    documento = Document()
    for testo in paragrafi:
        documento.add_paragraph(testo)
    uscita = io.BytesIO()
    documento.save(uscita)
    return uscita.getvalue()


def _archivio_finto(monkeypatch, documento, dati):
    from lex import http_correggi_documento as modulo

    fascicolo = SimpleNamespace(id="F1", titolo="Rossi c. Beta", documenti=[documento])
    salvati = []

    class Fascicoli:
        def sostituisci_documento(self, id_fasc, id_doc, **dettagli):
            salvati.append((id_fasc, id_doc, dettagli))
            contenuto["dati"] = dettagli["contenuto"]

    contenuto = {"dati": dati}
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: Fascicoli(), raising=False)
    monkeypatch.setattr(modulo, "fascicoli_per_riferimento", lambda manager, riferimento, fid: [fascicolo] if (fid or riferimento) else [])
    monkeypatch.setattr("lex.http_documento_cliente._seleziona_documenti",
                        lambda fascicoli, riferimento, **k: [(fascicolo, documento)] if riferimento.lower() in {"id d1", documento.nome.lower()} else [])
    monkeypatch.setattr("web.services.archivio_letture_runtime._bytes_documento", lambda fid, doc: contenuto["dati"])
    monkeypatch.setattr("web.services.document_crypto.encrypt_doc", lambda dati: dati)
    monkeypatch.setattr("pct.document_signature_state.document_bytes_have_real_digital_signature", lambda dati, nome: b"FIRMA" in dati)
    return salvati, contenuto


def test_correzione_di_un_word_su_nuova_versione_solo_con_conferma(contesto_lex, monkeypatch):
    from docx import Document

    from lex.http_correggi_documento import correggi_documento_http_payload as lex

    documento = SimpleNamespace(id="D1", nome="Diffida Rossi.docx", firmato_digitalmente=False, eliminato_il="")
    originale = _word("Si diffida la Beta S.r.l. ad adempiere entro dieci giorni.", "Distinti saluti.")
    salvati, contenuto = _archivio_finto(monkeypatch, documento, originale)
    assert lex("Mostra i documenti del fascicolo") is None
    comando = "Correggi nel documento id D1 del fascicolo id F1 il testo «dieci giorni» con «quindici giorni»"
    proposta = lex(comando)
    assert salvati == [], "la proposta non deve scrivere"
    assert "nuova versione" in _testo(proposta) and "originale resta" in _testo(proposta)
    campi = {c["label"]: c["value"] for c in _blocchi(proposta)[0]["fields"]}
    assert campi["Testo attuale"] == "dieci giorni" and campi["Testo proposto"] == "quindici giorni"
    conferma = _conferma(proposta)
    assert conferma.startswith("Conferma correzione documento ")
    esito = lex(conferma)
    assert "Correzione salvata come nuova versione" in _testo(esito) and len(salvati) == 1
    id_fasc, id_doc, dettagli = salvati[0]
    assert (id_fasc, id_doc, dettagli["nome_file"]) == ("F1", "D1", "Diffida Rossi.docx")
    # La versione precedente resta nello storico: non si chiede mai di non conservarla.
    assert dettagli.get("preserve_version_snapshot", True) is True and "Correzione da Lex" in dettagli["note"]
    paragrafi = [p.text for p in Document(io.BytesIO(dettagli["contenuto"])).paragraphs]
    assert paragrafi == ["Si diffida la Beta S.r.l. ad adempiere entro quindici giorni.", "Distinti saluti."]
    # Codice monouso; un passaggio assente o ripetuto non si propone.
    assert "non è più valida" in _testo(lex(conferma)) and len(salvati) == 1
    assert "una sola volta" in _testo(lex("Correggi nel documento id D1 del fascicolo id F1 il testo «trenta giorni» con «x»"))


def test_correzione_annullata_se_il_file_cambia_dopo_la_proposta(contesto_lex, monkeypatch):
    from lex.http_correggi_documento import correggi_documento_http_payload as lex

    documento = SimpleNamespace(id="D1", nome="nota.txt", firmato_digitalmente=False, eliminato_il="")
    salvati, contenuto = _archivio_finto(monkeypatch, documento, "Termine di dieci giorni.".encode())
    conferma = _conferma(lex("Correggi nel documento id D1 del fascicolo id F1 il testo «dieci giorni» con «venti giorni»"))
    contenuto["dati"] = "Termine di dieci giorni dalla notifica.".encode()
    assert "è cambiato dopo la proposta" in _testo(lex(conferma)) and salvati == []


@pytest.mark.parametrize("nome, firmato, dati, atteso", [
    ("Ricorso.pdf.p7m", False, b"x", "firmato digitalmente"),
    ("Ricorso.docx", True, b"x", "firmato digitalmente"),
    ("Ricorso.pdf", False, b"%PDF-1.7", "Correggo solo documenti Word"),
])
def test_documenti_firmati_e_pdf_non_si_modificano(contesto_lex, monkeypatch, nome, firmato, dati, atteso):
    from lex.http_correggi_documento import correggi_documento_http_payload as lex

    documento = SimpleNamespace(id="D1", nome=nome, firmato_digitalmente=firmato, eliminato_il="")
    salvati, _contenuto = _archivio_finto(monkeypatch, documento, dati)
    risposta = lex("Correggi nel documento id D1 del fascicolo id F1 il testo «dieci giorni» con «venti giorni»")
    assert atteso in _testo(risposta) and "bozza corretta" in _testo(risposta)
    assert salvati == [] and not any(b.get("actions") for b in _blocchi(risposta))


def test_correzione_richiede_il_permesso_di_scrittura(contesto_lex, monkeypatch):
    from lex.http_correggi_documento import correggi_documento_http_payload as lex

    contesto_lex.permessi.discard("fascicoli.scrivi")
    assert "non consente di correggere" in _testo(lex("Correggi nel documento id D1 del fascicolo id F1 il testo «a» con «b»"))


def test_correzione_a_voce_di_un_documento_caricato(chiamata, monkeypatch):
    word = SimpleNamespace(id="D1", nome="Diffida Rossi.docx", firmato_digitalmente=False, eliminato_il="", data_caricamento="2026-12-01")
    firmato = SimpleNamespace(id="D2", nome="Ricorso depositato.pdf.p7m", firmato_digitalmente=True, eliminato_il="", data_caricamento="2026-11-01")
    chiamata.pratica.documenti = [word, firmato]
    monkeypatch.setattr("web.services.bozze_passi_runtime.payload_bozze", lambda fid: {"bozze": []})
    monkeypatch.setattr("web.services.lex_lettura_atti.nomi_visibili", lambda pratica: {id(d): d.nome for d in pratica.documenti})
    monkeypatch.setattr("web.services.archivio_letture_runtime._bytes_documento",
                        lambda fid, doc: _word("Si diffida il Ministero dell'Istruzione ad adempiere entro dieci giorni."))
    monkeypatch.setattr("pct.document_signature_state.document_bytes_have_real_digital_signature", lambda dati, nome: False)
    proposta = chiamata.dico("Correggi il documento diffida: sostituisci dieci giorni con quindici giorni", "F1")
    assert chiamata.lex.comandi == ["correggi nel documento id D1 del fascicolo id F1 il testo «dieci giorni» con «quindici giorni»"]
    assert "Nel documento «Diffida Rossi» sostituisco «dieci giorni» con «quindici giorni»" in proposta["voice"]
    assert "Salvo una nuova versione: l’originale resta nello storico" in proposta["voice"] and chiamata.lex.scritture == []
    assert "conferma esplicita" in chiamata.dico("ok", "F1")["text"] and chiamata.lex.scritture == []
    chiamata.dico("sì, applica", "F1")
    assert chiamata.lex.scritture == [f"Conferma correzione documento {NONCE}"]
    # L'atto firmato non si tocca: lo dice e propone una bozza corretta.
    chiamata.nuova()
    inviati = len(chiamata.lex.comandi)
    rifiuto = chiamata.dico("Correggi il documento ricorso depositato: sostituisci dieci giorni con quindici giorni", "F1")
    assert "è firmato digitalmente" in rifiuto["text"] and "bozza corretta" in rifiuto["text"]
    assert len(chiamata.lex.comandi) == inviati
    # Un passaggio che non c'è non diventa una proposta.
    chiamata.nuova()
    assert "non trovo «venti giorni»" in chiamata.dico("Correggi il documento diffida: sostituisci venti giorni con trenta giorni", "F1")["text"]
    assert len(chiamata.lex.comandi) == inviati


def test_leggimi_il_ricorso_sceglie_l_atto_e_non_la_busta_di_deposito_e_lo_riassume(chiamata, monkeypatch):
    from web.services import lex_lettura_atti as atti

    corpo = ("Ricorso ex art. 414 c.p.c. Il ricorrente chiede la condanna del Ministero al pagamento di euro 2.500 a titolo di "
             "carta del docente. P.Q.M. voglia il Tribunale accogliere il ricorso.")
    busta = SimpleNamespace(id="B1", nome="deposito.eml", nome_portale="", data_caricamento="2026-05-31", hash_sha256="", dimensione_bytes=10,
                            eliminato_il="", body="Egregio sig. Cancelliere, allego alla presente il file crittografato Atto.enc con il ricorso.")
    atto = SimpleNamespace(id="A1", nome="Ricorso Rossi.pdf", nome_portale="", data_caricamento="2026-05-30", hash_sha256="",
                           dimensione_bytes=10, eliminato_il="", body=corpo)
    chiamata.pratica.documenti = [busta, atto]
    for campo, valore in (("nome_cliente", "Rossi Mario"), ("controparte", "Ministero"), ("oggetto", "Carta del docente"),
                          ("stato", SimpleNamespace(value="aperto")), ("giudice", ""), ("attivita", []), ("depositi_pct", [])):
        setattr(chiamata.pratica, campo, valore)
    nomi = {id(busta): "DEPOSITO TELEMATICO: Ricorso Rossi.pdf RG: 12 - 2026 [JQ261-L01]", id(atto): "Ricorso Rossi.pdf"}
    monkeypatch.setattr(atti, "nomi_visibili", lambda pratica: nomi)
    monkeypatch.setattr(atti, "testo", lambda pratica, documento, nome: ("pdf", documento.body))
    monkeypatch.setattr("web.services.archivio_letture_runtime.pagine_documento", lambda pratica, documento: [])
    letto = chiamata.dico("Leggimi il ricorso", "F1")
    assert "Ricorso Rossi.pdf" in letto["source"] and "DEPOSITO TELEMATICO" not in letto["source"], letto
    assert chiamata.stato().get("atto") == "A1"
    riassunto = chiamata.dico("Riassumilo", "F1")
    assert riassunto["text"].startswith("Riassunto di Ricorso Rossi, caricato il 30/05/2026."), riassunto["text"]
    assert "Parti, dal fascicolo: assistiamo Rossi Mario contro Ministero" in riassunto["text"]
    assert "Richieste: «" in riassunto["text"] and "carta del docente" in riassunto["text"]
    assert "Passaggi da verificare" not in riassunto["text"] and chiamata.lex.comandi == []


def test_leggimi_il_ricorso_preferisce_l_atto_che_si_chiama_ricorso(chiamata, monkeypatch):
    """Prova con audio del 19/12/2026 (fascicolo 3B9795CA): veniva letta l'attestazione di conformità, più recente,
    perché il suo testo nomina il ricorso."""
    from web.services import lex_lettura_atti as atti

    def doc(chiave, nome, giorno, corpo):
        return SimpleNamespace(id=chiave, nome=nome, nome_portale="", data_caricamento=giorno, hash_sha256="", dimensione_bytes=10,
                               eliminato_il="", body=corpo)

    attestazione = doc("T1", "Attestazione di conformita (originale notificato).pdf", "2026-06-02",
                       "ATTESTAZIONE DI CONFORMITÀ Il sottoscritto attesta che le copie informatiche: -Ricorso Rossi, depositato in data 20/11/2025")
    autocertificazione = doc("C1", "Autocertificazione ricorso.pdf", "2026-06-01", "Il sottoscritto dichiara il proprio reddito.")
    ricorso = doc("A1", "Ricorso Rossi.pdf", "2026-05-30", "Ricorso ex art. 414 c.p.c. Il ricorrente chiede la condanna del Ministero.")
    chiamata.pratica.documenti = [attestazione, autocertificazione, ricorso]
    for campo, valore in (("nome_cliente", "Rossi Mario"), ("controparte", "Ministero"), ("oggetto", "Carta del docente"),
                          ("stato", SimpleNamespace(value="aperto")), ("giudice", ""), ("attivita", []), ("depositi_pct", [])):
        setattr(chiamata.pratica, campo, valore)
    nomi = {id(d): d.nome for d in chiamata.pratica.documenti}
    monkeypatch.setattr(atti, "nomi_visibili", lambda pratica: nomi)
    monkeypatch.setattr(atti, "testo", lambda pratica, documento, nome: ("pdf", documento.body))
    monkeypatch.setattr("web.services.archivio_letture_runtime.pagine_documento", lambda pratica, documento: [])
    letto = chiamata.dico("Leggimi il ricorso", "F1")
    assert "Ricorso Rossi.pdf" in letto["source"], letto
    assert chiamata.stato().get("atto") == "A1"
    assert "corrispondenze" not in letto["text"]


def test_riassunto_lungo_al_telefono_si_dice_a_porzioni_e_il_seguito_si_chiede(chiamata, monkeypatch):
    """Prova con audio del 19/12/2026: il riassunto del ricorso durava novanta secondi senza interruzioni."""
    from web.services import lex_lettura_atti as atti

    corpo = ("Ricorso ex art. 414 c.p.c. " + "Il ricorrente espone di avere prestato servizio come docente a tempo determinato. " * 6
             + "Il ricorrente chiede la condanna del Ministero al pagamento di euro 2.500 a titolo di carta del docente. "
             + "In diritto si deduce la violazione della clausola 4 dell'accordo quadro sul lavoro a tempo determinato. " * 5
             + "P.Q.M. voglia il Tribunale accogliere il ricorso e condannare il Ministero al pagamento delle spese di lite. "
             + "Si fissa l'udienza di discussione per il giorno 13/01/2027 alle ore 11:00. " * 3)
    atto = SimpleNamespace(id="A1", nome="Ricorso Rossi.pdf", nome_portale="", data_caricamento="2026-05-30", hash_sha256="",
                           dimensione_bytes=10, eliminato_il="", body=corpo)
    chiamata.pratica.documenti = [atto]
    for campo, valore in (("nome_cliente", "Rossi Mario"), ("controparte", "Ministero"), ("oggetto", "Carta del docente"),
                          ("stato", SimpleNamespace(value="aperto")), ("giudice", ""), ("attivita", []), ("depositi_pct", [])):
        setattr(chiamata.pratica, campo, valore)
    monkeypatch.setattr(atti, "nomi_visibili", lambda pratica: {id(atto): "Ricorso Rossi.pdf"})
    monkeypatch.setattr(atti, "testo", lambda pratica, documento, nome: ("pdf", documento.body))
    monkeypatch.setattr("web.services.archivio_letture_runtime.pagine_documento", lambda pratica, documento: [])
    lungo = ("Riassunto di Ricorso Rossi, caricato il 30/05/2026. Parti, dal fascicolo: assistiamo Rossi Mario contro Ministero. "
             + " ".join(f"Passaggio numero {n}: «il ricorrente chiede la condanna del Ministero al pagamento della somma dovuta "
                        f"a titolo di carta del docente per l’annualità {2018 + n}» (pagina {n})." for n in range(1, 8)))
    monkeypatch.setattr("web.services.lex_segretaria_documenti.riassunto", lambda *a, **k: lungo)
    chiamata.dico("Leggimi il ricorso", "F1")
    riassunto = chiamata.dico("Riassumilo", "F1")
    assert riassunto["text"] == lungo
    assert len(riassunto["voice"]) < len(riassunto["text"]) and riassunto["voice"].endswith("Se vuole, le leggo anche il resto.")
    assert riassunto["voice"].startswith("Riassunto di Ricorso Rossi")
    assert chiamata.stato().get("resto") and chiamata.stato().get("atto") == "A1"
    seguito = chiamata.dico("sì", "F1")
    assert seguito["text"] and seguito["text"] in riassunto["text"] and chiamata.lex.comandi == []
    assert chiamata.stato().get("atto") == "A1"
