"""Deposito tributario dal fascicolo: quadro NIR, controlli dei file, pacchetto, termini, depositi, apertura veloce."""

from __future__ import annotations

import io
import zipfile

from pct.fascicoli import TipoDocumento, TipoFascicolo
from pct.soggetti import RuoloSoggetto, TipoSoggetto
from tests.test_pat_formweb import pdf_pades
from tests.test_penale_pdp import pdf_testo
from tests.test_react_shell import _app

H = {"X-API-Key": "react-test-key"}


def _fascicolo(app):
    from pct.clienti import GestioneClienti, TipoCliente

    with app.app_context():
        rt = app.extensions["core_runtime"]
        cliente = GestioneClienti(db_path=app.config["CLIENTI_DB"]).nuovo(
            TipoCliente.PERSONA_FISICA, nome="Anna", cognome="Verdi", codice_fiscale="VRDNNA80A41A662P")
        gf = rt["get_fascicoli"]()
        f = gf.nuovo("Verdi c/ Agenzia Entrate Bari", TipoFascicolo.TRIBUTARIO, nome_cliente="Verdi Anna", id_cliente=cliente.id,
                     tribunale="Corte di giustizia tributaria di primo grado di Bari")
        soggetti = rt["get_soggetti"]()
        agenzia = soggetti.crea(TipoSoggetto.PUBBLICA_AMMINISTRAZIONE, ragione_sociale="Agenzia delle Entrate - Direzione provinciale di Bari")
        soggetti.aggiungi_parte(f.id, agenzia.id, RuoloSoggetto.CONTROPARTE)
        ricorso = gf.aggiungi_documento(f.id, "Ricorso tributario.pdf", TipoDocumento.RICORSO, pdf_pades(pdf_testo("Ricorso")), firmato=True)
        avviso = gf.aggiungi_documento(f.id, "Avviso di accertamento TK1.pdf", TipoDocumento.ALLEGATO, pdf_testo("Avviso"))
        foto = gf.aggiungi_documento(f.id, "Fotografie.zip", TipoDocumento.ALLEGATO, b"PK\x03\x04zip")
        return f.id, {"ricorso": ricorso, "avviso": avviso, "zip": foto}


def test_quadro_nir_e_procedimento(tmp_path):
    app = _app(tmp_path)
    fid, docs = _fascicolo(app)
    base = f"/api/v1/ui/tributario/fascicoli/{fid}"
    with app.test_client() as client:
        quadro = client.get(base, headers=H).get_json()
        assert quadro["ok"] and quadro["procedimento"]["corte"] == "PBA" and quadro["tipoSuggerito"] == "ricorso"
        assert quadro["parti"]["ricorrenti"][0]["natura"] == "F01"
        assert quadro["parti"]["resistenti"][0]["tipoEnte"] == "Agenzie fiscali"
        documenti = {d["id"]: d for d in quadro["documenti"]}
        assert documenti[docs["ricorso"].id]["ruolo"] == "atto" and documenti[docs["ricorso"].id]["firma"] == "pades"
        assert documenti[docs["avviso"].id]["tipologia"] == "ATTO IMPUGNATO"
        assert documenti[docs["zip"].id]["bloccante"]

        salvato = client.post(f"{base}/procedimento", headers=H, json={
            "notificaRicorso": "2026-07-20", "cutModalita": "F23",
            "atti": [{"tipo": "AVVISO DI ACCERTAMENTO", "numero": "TK1", "dataNotifica": "2026-06-01", "tributo": "12.000,00",
                      "materia": "Accertamento imposte", "tributo_tipo": "IRPEF"}]}).get_json()
        assert salvato["cut"]["totale"] == 120 and salvato["termini"][0]["scadenza"] == "2026-09-21"
        righe = {r["etichetta"]: r for s in salvato["scheda"]["sezioni"] for r in s["righe"]}
        assert righe["Codice ufficio F23"]["valore"] and righe["CUT dovuto"]["valore"] == "€ 120,00"
        assert client.post(f"{base}/procedimento", headers=H, json={"atti": [{"tipo": "INVENTATO"}]}).status_code == 400
        assert client.post(f"{base}/procedimento", headers=H, json={"corte": "XYZ"}).status_code == 400

        client.post(f"{base}/documenti/{docs['zip'].id}", headers=H, json={"ruolo": "escludi"})
        controllo = client.post(f"{base}/controllo", headers=H).get_json()
        file = {f["id"]: f for f in controllo["file"]}
        assert docs["zip"].id not in file
        assert {e["codice"] for e in file[docs["avviso"].id]["esiti"]} == {"PDFA"}
        assert controllo["conforme"]

        pacchetto = client.get(f"{base}/pacchetto", headers=H)
        nomi = zipfile.ZipFile(io.BytesIO(pacchetto.data)).namelist()
        assert nomi[0].startswith("01 Ricorso tributario") and "Indice deposito PTT.csv" in nomi and len(nomi) == 3

        primo = client.post(f"{base}/termini/costituzione", headers=H).get_json()
        secondo = client.post(f"{base}/termini/costituzione", headers=H).get_json()
        assert primo["gia"] is False and secondo["gia"] is True and primo["scadenza"] == "2026-09-21"

        depositato = client.post(f"{base}/depositi", headers=H, json={"tipo": "ricorso", "stato": "depositata", "rg": "123/2026"})
        assert depositato.status_code == 200
        dopo = client.post(f"{base}/procedimento", headers=H, json={"rg": "123/2026"}).get_json()
        assert dopo["tipoSuggerito"] == "altri-atti" and dopo["depositi"][0]["stato"] == "depositata"
        assert client.post(f"{base}/depositi", headers=H, json={"tipo": "ricorso", "stato": "inventato"}).status_code == 400

        pagina = client.get(f"/api/v1/ui/fascicoli/{fid}", headers=H).get_json()
        assert pagina["telematic"][0]["href"].endswith("#ptt-sigit")
        panoramica = client.get("/api/v1/ui/tributario/panoramica", headers=H).get_json()
        assert panoramica["fascicoli"][0]["id"] == fid and panoramica["fascicoli"][0]["corte"].endswith("di Bari")


def test_non_tributario_e_connessione(tmp_path, monkeypatch):
    from web.services import ptt_sigit_azioni

    app = _app(tmp_path)
    with app.app_context():
        f = app.extensions["core_runtime"]["get_fascicoli"]().nuovo("Civile", TipoFascicolo.CIVILE)
    monkeypatch.setattr(ptt_sigit_azioni, "_leggi", lambda url, limite: (200, b"<html>Processo Tributario Telematico</html>"))
    ptt_sigit_azioni._CONNESSIONE.clear()
    with app.test_client() as client:
        assert client.get(f"/api/v1/ui/tributario/fascicoli/{f.id}", headers=H).status_code == 400
        assert client.get("/api/v1/ui/tributario/fascicoli/ZZZ", headers=H).status_code == 404
        esito = client.get("/api/v1/ui/tributario/connessione", headers=H).get_json()
        assert esito["raggiungibile"] is True and esito["url"] == "https://sigit.finanze.it/NIRWeb/login.jsp"
        catalogo = client.get("/api/v1/ui/tributario/catalogo-apertura?ufficio=CTP%20Bari", headers=H).get_json()
        assert catalogo["corte"]["codice"] == "PBA"


def test_lex_connessione_ptt_usa_la_verifica_della_pagina_tributaria(tmp_path, monkeypatch):
    from web.services import ptt_sigit_azioni

    app = _app(tmp_path)
    monkeypatch.setattr(ptt_sigit_azioni, "_CONNESSIONE", {})
    casi = [
        ((200, b"Processo Tributario Telematico"), "Verifica la connessione al PTT", True),
        ((200, b"Risposta inattesa"), "Controlla la raggiungibilità del SIGIT", False),
    ]
    with app.test_client() as client:
        client.post("/login", data={"username": "admin", "password": "admin"})
        for risposta_portale, domanda, raggiungibile in casi:
            monkeypatch.setattr(ptt_sigit_azioni, "_leggi", lambda url, limite: risposta_portale)
            ptt_sigit_azioni._CONNESSIONE.clear()
            nativo = client.get("/api/v1/ui/tributario/connessione").get_json()
            assert nativo["raggiungibile"] is raggiungibile
            risposta = client.post("/api/assistente/chat", json={"messages": [{"role": "user", "content": domanda}]})
            assert risposta.status_code == 200
            testo = risposta.get_data(as_text=True)
            assert nativo["messaggio"] in testo
            assert nativo["verificatoIl"] in testo
            assert "pagina pubblica di accesso" in testo


def test_fascicolo_veloce_tributario_apre_il_ptt(tmp_path):
    app = _app(tmp_path)
    with app.test_client() as client:
        client.post("/login", data={"username": "admin", "password": "admin"})
        risposta = client.post("/fascicoli/nuovo", headers={**H, "Accept": "application/json", "X-Requested-With": "XMLHttpRequest"}, data={
            "titolo": "Bianchi c/ Comune di Lecce", "tipo": "TRIBUTARIO", "oggetto": "Avviso IMU 2021", "fascicolo_veloce": "1",
            "controparte": "Comune di Lecce", "ptt_corte": "PLE", "ptt_atto_tipo": "AVVISO DI ACCERTAMENTO", "ptt_atto_numero": "IMU21",
            "ptt_valore": "4.000,00", "ptt_notifica_ricorso": "2026-09-01"})
        assert risposta.status_code in {200, 201, 302}, risposta.get_data(as_text=True)[:400]
        corpo = risposta.get_json(silent=True) or {}
        destinazione = corpo.get("redirect") or corpo.get("target") or risposta.headers.get("Location", "")
        assert destinazione.endswith("#ptt-sigit"), corpo


def test_lex_classifica_documento_ptt_con_conferma_e_revisione(tmp_path):
    from types import SimpleNamespace
    from flask import g, request

    from lex.http_ptt import ptt_http_payload

    app = _app(tmp_path)

    @app.post("/api/v1/ui/test-lex-ptt")
    def lex_ptt():
        g.utente_corrente = SimpleNamespace(id="qa", username="qa", ha_permesso=lambda _: True)
        return ptt_http_payload(request.get_json()["question"])

    fid, docs = _fascicolo(app)
    doc_id = docs["zip"].id
    base = f"/api/v1/ui/tributario/fascicoli/{fid}"
    richiesta = f"Classifica il documento ID {doc_id} del fascicolo ID {fid} per SIGIT come escludi"
    with app.test_client() as client:
        def lex(question):
            return client.post("/api/v1/ui/test-lex-ptt", headers=H, json={"question": question}).get_json()

        def prepara():
            return lex(richiesta)["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]

        conferma = prepara()
        assert client.post(f"{base}/documenti/{doc_id}", headers=H, json={
            "ruolo": "allegato", "tipologia": "ALTRI DOCUMENTI", "descrizione": "Fotografie",
        }).status_code == 200
        assert "è cambiato" in lex(conferma)["answer"]
        conferma = prepara()
        assert "salvata per il PTT" in lex(conferma)["answer"]
        assert "non è più disponibile" in lex(conferma)["answer"]
        rapporto = client.post(f"{base}/controllo", headers=H).get_json()
        assert doc_id not in {file["id"] for file in rapporto["file"]}
        assert rapporto["conforme"]

        fascicolo = f"del fascicolo ID {fid}"
        assert "nome esatto o ID" in lex(f"Controlla il documento PTT {fascicolo}")["answer"]
        assert "escluso" in lex(f"Controlla il documento PTT {doc_id} {fascicolo}")["answer"]
        avviso = docs["avviso"]
        verifica = lex(f"Controlla il documento PTT {avviso.id} {fascicolo}")
        testata, documento, fonte = verifica["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "File controllati", "value": "1"} in testata["fields"]
        assert documento["actions"][0]["href"] == f"/fascicoli/{fid}/documenti/{avviso.id}/visualizza"
        assert fonte["items"][0]["href"] == f"/fascicoli/{fid}?scheda_ptt=documenti#ptt-sigit"
        assert "disponibile in 1 pagine" in lex(f"Controlla il pacchetto PTT {fascicolo} pagina 2")["answer"]
        assert "Indica una tipologia PTT prevista" in lex(f"Prepara la scheda PTT tipo inesistente {fascicolo}")["answer"]

        procedimento = f"Aggiorna il procedimento SIGIT del fascicolo ID {fid} con dati "
        assert "Corte non presente" in lex(procedimento + '{"corte":"XYZ"}')["answer"]
        nuovo_procedimento = procedimento + (
            '{"notificaRicorso":"2026-07-20","atti":[{"tipo":"AVVISO DI ACCERTAMENTO","tributo":"12.000,00"}]}'
        )

        def proponi_procedimento():
            return lex(nuovo_procedimento)["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]

        conferma = proponi_procedimento()
        assert client.get(base, headers=H).get_json()["cut"]["totale"] != 120
        assert client.post(f"{base}/procedimento", headers=H, json={"note": "verifica successiva"}).status_code == 200
        assert "sono cambiati" in lex(conferma)["answer"]
        assert "salvati in IUSENTRA" in lex(proponi_procedimento())["answer"]
        quadro = client.get(base, headers=H).get_json()
        assert quadro["procedimento"]["note"] == "verifica successiva"
        assert quadro["cut"]["totale"] == 120
        assert quadro["termini"][0]["scadenza"] == "2026-09-21"

        richiesta_termine = f"Registra il termine costituzione PTT del fascicolo ID {fid}"

        def proponi_termine():
            return lex(richiesta_termine)["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]

        precedente = proponi_termine()
        assert client.post(f"{base}/procedimento", headers=H, json={"notificaRicorso": "2026-07-25"}).status_code == 200
        assert "Il termine è cambiato" in lex(precedente)["answer"]
        assert "Termine registrato nello scadenziario" in lex(proponi_termine())["answer"]
        assert "già presente nello scadenziario" in lex(proponi_termine())["answer"]
        registrato = client.post(f"{base}/termini/costituzione", headers=H).get_json()
        assert registrato["gia"] and registrato["scadenza"] != "2026-09-21"

        richiesta_deposito = (
            f"Registra il deposito SIGIT tipo ricorso del fascicolo ID {fid}"
            "; stato: trasmessa; ricevuta: SIGIT-QA-001; RG: 123/2026"
        )

        def proponi_deposito(domanda):
            return lex(domanda)["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]

        assert "non contiene voci" in lex(f"Mostra i depositi PTT {fascicolo}")["answer"]
        assert "tipologia di deposito prevista" in lex(richiesta_deposito.replace("tipo ricorso", "tipo inesistente"))["answer"]
        assert "Stato NIR non previsto" in lex(richiesta_deposito.replace("trasmessa", "inesistente"))["answer"]
        assert "300 caratteri" in lex(richiesta_deposito + "; note: " + "x" * 301)["answer"]
        assert "un solo deposito PTT" in lex(f"Aggiorna il deposito SIGIT ricevuta inesistente come acquisita {fascicolo}")["answer"]
        assert "Indica un termine calcolato" in lex(richiesta_termine.replace("costituzione", "inesistente"))["answer"]
        assert "Indica un solo fascicolo visibile" in lex("Mostra il quadro PTT del fascicolo ID inesistente")["answer"]
        prima, seconda = proponi_deposito(richiesta_deposito), proponi_deposito(richiesta_deposito)
        assert not client.get(base, headers=H).get_json()["depositi"]
        assert "trasmessa" in lex(prima)["answer"]
        assert "è cambiato" in lex(seconda)["answer"]
        assert "già presente" in lex(richiesta_deposito)["answer"]
        modifica = f"Aggiorna il deposito SIGIT ricevuta SIGIT-QA-001 come acquisita del fascicolo ID {fid}; note: esito verificato"
        assert "acquisita" in lex(proponi_deposito(modifica))["answer"]
        [deposito] = client.get(base, headers=H).get_json()["depositi"]
        assert deposito["ricevuta"] == "SIGIT-QA-001" and deposito["rg"] == "123/2026"
        assert deposito["stato"] == "acquisita" and deposito["note"] == "esito verificato"


        def blocchi(domanda):
            return lex(domanda)["lex_unified_chat"]["renderer_blocks"]

        deposito_lex, _ = blocchi(f"Mostra i depositi PTT {fascicolo}")
        assert {"label": "Ricevuta registrata", "value": deposito["ricevuta"]} in deposito_lex["fields"]
        assert {"label": "RG", "value": deposito["rg"]} in deposito_lex["fields"]
        per_id, _ = blocchi(f"Mostra il deposito PTT ID {deposito['id']} {fascicolo}")
        per_ricevuta, _ = blocchi(f"Leggi il dettaglio del deposito SIGIT ricevuta SIGIT-QA-001 {fascicolo}")
        assert per_id == per_ricevuta == deposito_lex
        assert "Nessun deposito PTT" in lex(f"Mostra il deposito PTT ricevuta SIGIT-QA-00 {fascicolo}")["answer"]
        assert client.get(base, headers=H).get_json()["depositi"] == [deposito]
        termini_lex = blocchi(f"Leggi i termini PTT {fascicolo}")
        assert any({"label": "ID", "value": "costituzione"} in scheda.get("fields", []) for scheda in termini_lex)
        documenti_lex = blocchi(f"Elenca i documenti PTT {fascicolo}")
        avviso_lex = next(scheda for scheda in documenti_lex
                         if {"label": "ID documento", "value": avviso.id} in scheda.get("fields", []))
        assert avviso_lex["actions"][0]["href"] == documento["actions"][0]["href"]
        assert "disponibile in" in lex(f"Elenca i documenti PTT {fascicolo} pagina 99")["answer"]
        quadro_lex = blocchi(f"Mostra il quadro PTT {fascicolo}")
        assert {"label": "Depositi registrati", "value": "1"} in quadro_lex[1]["fields"]
        nota = blocchi(f"Leggi la nota di iscrizione a ruolo SIGIT {fascicolo}")
        assert nota[-1]["items"][0]["href"] == f"/fascicoli/{fid}?scheda_ptt=procedimento#ptt-sigit"
        nir = blocchi(f"Prepara la scheda PTT tipo ricorso {fascicolo}")
        assert nir[-1]["items"][0]["href"] == f"/fascicoli/{fid}?scheda_ptt=scheda&ptt_tipo=ricorso#ptt-sigit"
        nir_pagina_due = blocchi(f"Prepara la scheda PTT tipo ricorso {fascicolo} pagina 2")
        assert nir_pagina_due[1]["fields"] != nir[1]["fields"]
        assert nir_pagina_due[-1] == nir[-1]

        richiesta_pacchetto = f"Prepara il pacchetto SIGIT del fascicolo ID {fid}"
        risposta = lex(richiesta_pacchetto)
        rapporto, *_ = risposta["lex_unified_chat"]["renderer_blocks"]
        link = rapporto["actions"][0]["href"]
        risposta_zip = client.get(link, headers=H)
        assert risposta_zip.status_code == 200
        with zipfile.ZipFile(io.BytesIO(risposta_zip.data)) as archivio:
            assert len(archivio.namelist()) == 3 and "Indice deposito PTT.csv" in archivio.namelist()
        assert client.post(f"{base}/documenti/{docs['avviso'].id}", headers=H, json={"ruolo": "escludi"}).status_code == 200
        assert client.get(link, headers=H).status_code == 409

        from pct.ptt_sigit import catalogo

        for comando, indirizzo in (
            ("SIGIT", catalogo.PORTALE), ("il Telecontenzioso", catalogo.TELECONTENZIOSO),
            ("la consultazione pubblica tributaria", catalogo.CONSULTAZIONE_PUBBLICA),
        ):
            apertura = lex(f"Apri {comando} del fascicolo ID {fid}")
            scheda, _ = apertura["lex_unified_chat"]["renderer_blocks"]
            assert {"label": "Codice sede SIGIT", "value": "PBA"} in scheda["fields"]
            assert scheda["actions"][0]["href"] == indirizzo


def test_catalogo_acquisizione_ptt_usa_i_codici_delle_corti_sigit(tmp_path):
    from pct.ptt_sigit.catalogo import sedi

    app = _app(tmp_path)
    with app.test_client() as client:
        response = client.get("/api/v1/ui/telematico/surface/ptt", headers=H)

    assert response.status_code == 200
    payload = response.get_json()
    attese = {sede["codice"]: sede for sede in sedi()}
    uffici = {ufficio["codice"]: ufficio for ufficio in payload["offices"]}
    assert uffici.keys() == attese.keys()
    assert len(uffici) == len(payload["offices"])
    assert uffici["PBA"]["nome"] == attese["PBA"]["nome"]
    assert uffici["PBA"]["comune"] == "Bari"
    assert payload["officeSummary"]["source"] == "Catalogo PTT / SIGIT"


def test_lex_zip_sigit_scarica_i_file_del_fascicolo_scelto(tmp_path):
    import hashlib

    app = _app(tmp_path)
    fid, docs = _fascicolo(app)
    with app.test_client() as client:
        client.post("/login", data={"username": "admin", "password": "admin"})
        for comando in (
            f"Prepara il pacchetto SIGIT del fascicolo ID {fid}",
            f"Mostra lo ZIP di deposito SIGIT del fascicolo ID {fid}",
        ):
            risposta = client.post("/api/assistente/context", json={"question": comando}).get_json()
            link = next(azione["href"]
                        for blocco in risposta["lex_unified_chat"]["renderer_blocks"]
                        for azione in (blocco.get("actions") or blocco.get("items") or [])
                        if "/pacchetto?revisione=" in azione.get("href", ""))
            assert link.startswith(f"/api/v1/ui/tributario/fascicoli/{fid}/")
            scaricato = client.get(link, headers=H)
            assert scaricato.status_code == 200
            with zipfile.ZipFile(io.BytesIO(scaricato.data)) as contenuto:
                impronte = {hashlib.sha256(contenuto.read(nome)).hexdigest() for nome in contenuto.namelist()
                           if nome != "Indice deposito PTT.csv"}
            assert docs["avviso"].hash_sha256 in impronte
            assert docs["zip"].hash_sha256 in impronte
