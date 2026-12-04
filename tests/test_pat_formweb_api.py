"""Deposito amministrativo dal fascicolo: quadro Formweb, Excel parti, pacchetto, riepilogo, apertura."""

from __future__ import annotations

import hashlib
import io
import zipfile

from pct.fascicoli import TipoDocumento, TipoFascicolo
from pct.pat_formweb import excel_parti, regole
from pct.soggetti import RuoloSoggetto, TipoSoggetto
from tests.test_pat_formweb import pdf_pades, riepilogo_pdf
from tests.test_penale_pdp import pdf_testo
from tests.test_react_shell import _app

H = {"X-API-Key": "react-test-key"}


def _fascicolo(app):
    from pct.clienti import GestioneClienti, TipoCliente

    with app.app_context():
        rt = app.extensions["core_runtime"]
        cliente = GestioneClienti(db_path=app.config["CLIENTI_DB"]).nuovo(
            TipoCliente.PERSONA_FISICA, nome="Luca", cognome="Bianchi", codice_fiscale="BNCLCU80A01H501U")
        gf = rt["get_fascicoli"]()
        f = gf.nuovo("Bianchi c/ Comune di Palmi", TipoFascicolo.AMMINISTRATIVO, nome_cliente="Bianchi Luca",
                     id_cliente=cliente.id, tribunale="TAR Calabria - Reggio", numero_rg="123", anno_rg=2026)
        gf.aggiorna(f.id, oggetto="Annullamento della delibera di giunta n. 12/2026")
        soggetti = rt["get_soggetti"]()
        comune = soggetti.crea(TipoSoggetto.PUBBLICA_AMMINISTRAZIONE, ragione_sociale="Comune di Palmi", partita_iva="00282160802")
        impresa = soggetti.crea(TipoSoggetto.PERSONA_GIURIDICA, ragione_sociale="Edil Sud S.r.l.", partita_iva="01234567890")
        soggetti.aggiungi_parte(f.id, comune.id, RuoloSoggetto.CONTROPARTE)
        soggetti.aggiungi_parte(f.id, impresa.id, RuoloSoggetto.CONTROPARTE)
        ricorso = pdf_pades(pdf_testo("Ricorso al TAR"))
        doc_ricorso = gf.aggiungi_documento(f.id, "Ricorso T.A.R. firmato.pdf", TipoDocumento.RICORSO, ricorso, firmato=True)
        doc_procura = gf.aggiungi_documento(f.id, "Procura alle liti.pdf", TipoDocumento.PROCURA,
                                            pdf_pades(pdf_testo("Procura")), firmato=True)
        doc_delibera = gf.aggiungi_documento(f.id, "Delibera n.12-2026.pdf", TipoDocumento.ALLEGATO, pdf_testo("Delibera"))
        return f.id, impresa.id, {"ricorso": doc_ricorso, "procura": doc_procura, "delibera": doc_delibera}


def test_quadro_e_scheda_formweb_dal_fascicolo(tmp_path):
    app = _app(tmp_path)
    fid, impresa, docs = _fascicolo(app)
    base = f"/api/v1/ui/amministrativo/fascicoli/{fid}"
    with app.test_client() as client:
        quadro = client.get(base, headers=H).get_json()
        assert quadro["ok"] and quadro["procedimento"]["sede"] == "tar_rc" and quadro["procedimento"]["nrg"] == "202600123"
        assert [(p["ruolo"], p["tipologia"]) for p in quadro["parti"]] == [
            ("ricorrente", "Persona fisica"), ("resistente", "Amministrazione"), ("controinteressato", "Persona giuridica")]
        documenti = {d["id"]: d for d in quadro["documenti"]}
        assert documenti[docs["ricorso"].id]["ruolo"] == "atto" and documenti[docs["ricorso"].id]["nomeProposto"] == "Ricorso TAR firmato.pdf"
        assert documenti[docs["procura"].id]["ruolo"] == "procura" and not documenti[docs["procura"].id]["bloccante"]
        assert documenti[docs["delibera"].id]["nomeProposto"] == "Delibera n12 2026.pdf"
        assert documenti[docs["ricorso"].id]["sha256"] == docs["ricorso"].hash_sha256.upper()
        bozza = {r["etichetta"]: r["valore"] for r in quadro["scheda"]["sezioni"][0]["righe"]}
        assert bozza["Sede"] == "TAR CALABRIA - REGGIO CALABRIA" and bozza["Tipologia"] == "da indicare"

        salvato = client.post(f"{base}/procedimento", headers=H, json={
            "tipoRicorso": "1", "cuTipologia": "Non esente", "istanze": ["Domanda cautelare collegiale", "Inventata"],
            "attoImpugnato": {"organo": "Comune di Palmi", "tipo": "DELIBERA", "numero": "12", "anno": "2026"}}).get_json()
        assert salvato["procedimento"]["istanze"] == ["Domanda cautelare collegiale"]
        assert salvato["contributo"]["importo"] == 650
        bozza = {r["etichetta"]: r["valore"] for r in salvato["scheda"]["sezioni"][0]["righe"]}
        assert bozza["Tipologia"] == "ORDINARIO"

        versato = client.post(f"{base}/procedimento", headers=H, json={
            "versamento": {"data": "2026-09-25", "modalita": "MODELLO F23", "codiceTributo": "GA01", "estremi": "B01005032242812163493826",
                           "importo": "650", "numeroRiga": "1", "elementi": "bncluc80a01h224x"},
            "attoImpugnato": {"organo": "ignorato", "nonIndicato": True}}).get_json()
        contributo = next(s for s in versato["scheda"]["sezioni"] if s["titolo"] == "Contributo unificato")
        estremi = next(r for r in contributo["righe"] if r["etichetta"] == "Estremi del versamento")
        # Istruzioni v9.6.2: modalità unica MODELLO F24, codice tributo dalla tendina del modulo.
        assert estremi["valore"] == ("25/09/2026 · MODELLO F24 · cod. tributo GA01 · riga 1 · B01005032242812163493826 · € 650"
                                     " · BNCLUC80A01H224X")
        assert versato["procedimento"]["attoImpugnato"]["nonIndicato"] is True
        assert versato["procedimento"]["attoImpugnato"]["organo"] == ""
        vuoto = client.post(f"{base}/procedimento", headers=H, json={"versamento": {"numeroRiga": "1"}}).get_json()
        assert vuoto["procedimento"].get("versamento") in (None, {})
        for sbagliato in ({"versamento": {"data": "25/09"}}, {"versamento": {"codiceTributo": "941T"}},
                          {"versamento": {"estremi": "X" * 25}}, {"attoImpugnato": {"anno": "3026"}},
                          {"attoImpugnato": {"organo": "X" * 121}}):
            assert client.post(f"{base}/procedimento", headers=H, json=sbagliato).status_code == 400

        errore = client.post(f"{base}/procedimento", headers=H, json={"tipoRicorso": "Z3"})
        assert errore.status_code == 400 and "non previsto" in errore.get_json()["message"]
        assert client.post(f"{base}/procedimento", headers=H, json={"nrg": "12"}).status_code == 400

        escluso = client.post(f"{base}/parti/{impresa}", headers=H, json={"ruolo": "escludi"}).get_json()
        assert [p["ruolo"] for p in escluso["parti"]] == ["ricorrente", "resistente"]
        documento = client.post(f"{base}/documenti/{docs['delibera'].id}", headers=H,
                                json={"ruolo": "allegato", "descrizione": "Delibera impugnata"}).get_json()
        assert next(d for d in documento["documenti"] if d["id"] == docs["delibera"].id)["descrizione"] == "Delibera impugnata"
        assert client.post(f"{base}/documenti/sconosciuto", headers=H, json={"ruolo": "atto"}).status_code == 404


def test_excel_parti_e_pacchetto_con_nomi_del_formweb(tmp_path):
    app = _app(tmp_path)
    fid, _impresa, docs = _fascicolo(app)
    base = f"/api/v1/ui/amministrativo/fascicoli/{fid}"
    with app.test_client() as client:
        risposta = client.get(f"{base}/excel-parti/resistente", headers=H)
        assert risposta.status_code == 200 and "Excel_Parti_resistenti.xlsx" in risposta.headers["Content-Disposition"]
        assert excel_parti.leggi(risposta.data)[1] == ["Amministrazione", "", "", "00282160802", "", "Comune di Palmi"]
        assert client.get(f"{base}/excel-parti/giudice", headers=H).status_code == 400

        zip_risposta = client.get(f"{base}/pacchetto", headers=H)
        assert zip_risposta.status_code == 200
        archivio = zipfile.ZipFile(io.BytesIO(zip_risposta.data))
        nomi = archivio.namelist()
        assert set(nomi) == {"Ricorso TAR firmato.pdf", "Procura alle liti.pdf", "Delibera n12 2026.pdf", "Indice deposito.csv"}
        assert all(regole.nome_valido(n) for n in nomi)
        indice = archivio.read("Indice deposito.csv").decode("utf-8-sig")
        assert hashlib.sha256(archivio.read("Ricorso TAR firmato.pdf")).hexdigest().upper() in indice
        assert "atto;Ricorso TAR firmato.pdf" in indice and "conforme" in indice


def test_riepilogo_verificato_salvato_e_deposito_registrato(tmp_path):
    from types import SimpleNamespace
    from flask import g, request
    from lex.http_depositi_portale import depositi_portale_http_payload
    from lex.http_panoramica_pat_ptt import panoramica_pat_ptt_http_payload

    app = _app(tmp_path)
    permessi = {"fascicoli.leggi", "fascicoli.scrivi", "clienti.leggi"}

    @app.post("/api/v1/ui/test-lex-riepilogo")
    def lex_riepilogo():
        g.utente_corrente = SimpleNamespace(id="qa", username="qa", ha_permesso=permessi.__contains__)
        domanda = request.get_json()["question"]
        return panoramica_pat_ptt_http_payload(domanda) or depositi_portale_http_payload(domanda)

    fid, _impresa, docs = _fascicolo(app)
    base = f"/api/v1/ui/amministrativo/fascicoli/{fid}"
    with app.test_client() as client:
        client.post(f"{base}/documenti/{docs['delibera'].id}", headers=H, json={"ruolo": "escludi"})
        righe = ["Giustizia amministrativa", "Riepilogo Deposito Ricorso", "Sede: TAR CALABRIA - REGGIO CALABRIA"]
        for doc in (docs["ricorso"], docs["procura"]):
            impronta = doc.hash_sha256.upper()
            righe += [f"{doc.nome}", impronta[:32], impronta[32:]]
        firmato = pdf_pades(riepilogo_pdf(righe))
        esito = client.post(f"{base}/riepilogo", headers=H, data={
            "file": (io.BytesIO(firmato), "RiepilogoGenerato_3100_24_09_2026.pdf"), "tipo": "ricorso"},
            content_type="multipart/form-data").get_json()
        assert esito["ok"] and esito["esito"]["conforme"], esito
        assert esito["deposito"]["stato"] == "riepilogo verificato"
        did = esito["deposito"]["id"]

        inviato = client.post(f"{base}/depositi", headers=H, json={"id": did, "stato": "inviato", "identificativo": "2026TAR0001"})
        assert inviato.get_json()["deposito"]["identificativo"] == "2026TAR0001"
        quadro = client.get(base, headers=H).get_json()
        assert quadro["depositi"][0]["stato"] == "inviato"
        salvato = next(d for d in quadro["documenti"] if d["nome"].startswith("RiepilogoGenerato"))
        assert salvato["ruolo"] == "escludi"  # la prova del deposito non rientra nei file da depositare
        domanda = f"Verifica il riepilogo Formweb documento ID {salvato['id']} del fascicolo ID {fid}"
        risposta = client.post("/api/v1/ui/test-lex-riepilogo", headers=H, json={"question": domanda}).get_json()
        assert "corrispondono al riepilogo" in risposta["answer"]
        scheda, *comparati = risposta["lex_unified_chat"]["renderer_blocks"]
        assert len(comparati) == 2
        assert all({"label": "Impronta presente nel riepilogo", "value": "Sì"} in riga["fields"] for riga in comparati)
        assert client.get(base, headers=H).get_json()["depositi"] == quadro["depositi"]
        storico = client.post("/api/v1/ui/test-lex-riepilogo", headers=H, json={
            "question": f"Mostra lo storico dei depositi Formweb del fascicolo ID {fid}",
        }).get_json()
        _, scheda_deposito = storico["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "ID deposito", "value": did} in scheda_deposito["fields"]
        assert {"label": "Identificativo del portale", "value": "2026TAR0001"} in scheda_deposito["fields"]
        assert {"label": "Stato registrato", "value": "inviato"} in scheda_deposito["fields"]
        assert {"label": "Esito riepilogo", "value": "Conforme"} in scheda_deposito["fields"]

        richiesta = f"Registra lo stato del deposito Formweb ID {did} del fascicolo ID {fid} come depositato"

        def lex(question):
            return client.post("/api/v1/ui/test-lex-riepilogo", headers=H, json={"question": question}).get_json()

        for riferimento in (f"ID {did}", "identificativo 2026TAR0001"):
            dettaglio = lex(f"Mostra il dettaglio del deposito PAT {riferimento} del fascicolo ID {fid}")
            assert dettaglio["lex_unified_chat"]["renderer_blocks"][0] == scheda_deposito
        assert "Nessun deposito PAT" in lex(
            f"Leggi il dettaglio del deposito Formweb identificativo 2026TAR000 del fascicolo ID {fid}"
        )["answer"]
        assert client.get(base, headers=H).get_json()["depositi"] == quadro["depositi"]

        comando_file = f'Controlla il riepilogo Formweb file "{salvato["nome"]}" del fascicolo ID {fid}'
        risposta_file = lex(comando_file)
        assert "Verifica del riepilogo archiviato" in risposta_file["answer"]
        copertina, *impronte, _ = risposta_file["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "Verifica ufficio", "value": "Ufficio corrispondente"} in copertina["fields"]
        assert len(impronte) == 2
        assert all({"label": "Nel riepilogo", "value": "Sì"} in riga["fields"] for riga in impronte)
        assert "disponibile in 1 pagine" in lex(comando_file + " pagina 2")["answer"]
        assert "disponibile in 1 pagine" in lex(domanda + " pagina 2")["answer"]
        assert "per nome esatto" in lex(comando_file.replace(salvato["nome"], "inesistente.pdf"))["answer"]

        def proponi():
            return lex(richiesta)["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]

        conferma = proponi()
        assert client.get(base, headers=H).get_json()["depositi"][0]["stato"] == "inviato"
        client.post(f"{base}/depositi", headers=H, json={"id": did, "stato": "inviato", "note": "verifica successiva"})
        assert "è cambiato" in lex(conferma)["answer"]
        conferma = proponi()
        assert "Stato del deposito registrato" in lex(conferma)["answer"]
        assert "non è più disponibile" in lex(conferma)["answer"]
        assert client.get(base, headers=H).get_json()["depositi"][0]["stato"] == "depositato"

        nuovo = f"Registra un nuovo deposito Formweb tipo atto-successivo del fascicolo ID {fid} come inviato; identificativo: PAT-NUOVO"
        prima = lex(nuovo)["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]
        seconda = lex(nuovo)["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]
        assert "Deposito aggiunto" in lex(prima)["answer"]
        assert "è cambiato" in lex(seconda)["answer"]
        assert "già presente" in lex(nuovo)["answer"]
        aggiunti = [d for d in client.get(base, headers=H).get_json()["depositi"] if d.get("identificativo") == "PAT-NUOVO"]
        assert len(aggiunti) == 1 and aggiunti[0]["tipo"] == "atto-successivo"

        di_nuovo = client.post(f"{base}/riepilogo", headers=H, data={
            "file": (io.BytesIO(firmato), "RiepilogoGenerato_3100_24_09_2026.pdf"), "tipo": "ricorso", "salva": "0"},
            content_type="multipart/form-data").get_json()
        assert di_nuovo["esito"]["conforme"]

        non_firmato = client.post(f"{base}/riepilogo", headers=H, data={
            "file": (io.BytesIO(riepilogo_pdf(righe[:4])), "Riepilogo.pdf"), "tipo": "ricorso", "salva": "0"},
            content_type="multipart/form-data").get_json()
        assert not non_firmato["esito"]["conforme"] and non_firmato["deposito"]["stato"] == "in preparazione"
        assert client.post(f"{base}/depositi", headers=H, json={"tipo": "ricorso", "stato": "perso"}).status_code == 400

        depositi_precedenti = client.get(base, headers=H).get_json()["depositi"]
        assert "non è presente" in lex(domanda.replace(salvato["id"], "inesistente"))["answer"]
        assert "fascicolo amministrativo visibile" in lex(domanda.replace(fid, "inesistente"))["answer"]
        permessi.remove("fascicoli.leggi")
        assert "non consente" in lex(domanda)["answer"]
        permessi.add("fascicoli.leggi")

        assert client.post(f"{base}/documenti/{docs['delibera'].id}", headers=H, json={"ruolo": "allegato"}).status_code == 200
        confronto = lex(domanda)
        assert "richiede verifica" in confronto["answer"]
        schede = confronto["lex_unified_chat"]["renderer_blocks"]
        delibera = next(scheda for scheda in schede if "Delibera" in scheda["title"])
        assert {"label": "Impronta presente nel riepilogo", "value": "No"} in delibera["fields"]

        for doc in docs.values():
            assert client.post(f"{base}/documenti/{doc.id}", headers=H, json={"ruolo": "escludi"}).status_code == 200
        confronto = lex(domanda)
        assert "Non ci sono documenti selezionati" in confronto["answer"]
        estranee = next(scheda for scheda in confronto["lex_unified_chat"]["renderer_blocks"]
                         if scheda["title"] == "Impronte estranee")
        assert {voce["value"] for voce in estranee["fields"]} == {
            docs["ricorso"].hash_sha256.upper(), docs["procura"].hash_sha256.upper(),
        }
        assert client.get(base, headers=H).get_json()["depositi"] == depositi_precedenti


def test_sezione_solo_per_fascicoli_amministrativi_e_catalogo(tmp_path, monkeypatch):
    from web.services import pat_formweb_azioni

    app = _app(tmp_path)
    with app.app_context():
        civile = app.extensions["core_runtime"]["get_fascicoli"]().nuovo("Civile", TipoFascicolo.CIVILE)
    with app.test_client() as client:
        risposta = client.get(f"/api/v1/ui/amministrativo/fascicoli/{civile.id}", headers=H)
        assert risposta.status_code == 400 and "amministrativi" in risposta.get_json()["message"]
        assert client.get("/api/v1/ui/amministrativo/fascicoli/inesistente", headers=H).status_code == 404
        catalogo = client.get("/api/v1/ui/amministrativo/catalogo", headers=H).get_json()
        assert catalogo["ok"] and len(catalogo["depositi"]) == 8 and catalogo["tipiRicorsoTar"]
        apertura = client.get("/api/v1/ui/amministrativo/catalogo-apertura?ufficio=TAR Lazio - Latina", headers=H).get_json()
        assert apertura["sede"] == {"codice": "tar_lt", "descrizione": "TAR LAZIO - LATINA", "ambito": "TAR"}

        monkeypatch.setattr(pat_formweb_azioni, "_CONNESSIONE", {})
        monkeypatch.setattr(pat_formweb_azioni, "_leggi", lambda url, limite: (200, b"<html><siga-root></siga-root></html>"))
        assert client.get("/api/v1/ui/amministrativo/connessione", headers=H).get_json()["raggiungibile"] is True
        monkeypatch.setattr(pat_formweb_azioni, "_CONNESSIONE", {})

        def fallisce(url, limite):
            raise OSError("rete")
        monkeypatch.setattr(pat_formweb_azioni, "_leggi", fallisce)
        assert client.get("/api/v1/ui/amministrativo/connessione", headers=H).get_json()["raggiungibile"] is False


def test_lex_connessione_pat_verifica_le_pagine_pubbliche_del_portale(tmp_path, monkeypatch):
    from web.services import pat_formweb_azioni

    app = _app(tmp_path)
    monkeypatch.setattr(pat_formweb_azioni, "_CONNESSIONE", {})
    casi = [
        (200, "Verifica la connessione al PAT", True),
        (503, "Mostra lo stato della connessione al Formweb", False),
    ]
    with app.test_client() as client:
        client.post("/login", data={"username": "admin", "password": "admin"})
        for stato_modulistica, domanda, raggiungibile in casi:
            monkeypatch.setattr(
                pat_formweb_azioni, "_leggi",
                lambda url, limite: (stato_modulistica, b"") if url.endswith("/env.js") else (200, b"<siga-root>"),
            )
            pat_formweb_azioni._CONNESSIONE.clear()
            nativo = client.get("/api/v1/ui/amministrativo/connessione").get_json()
            assert nativo["raggiungibile"] is raggiungibile
            risposta = client.post("/api/assistente/chat", json={"messages": [{"role": "user", "content": domanda}]})
            assert risposta.status_code == 200
            testo = risposta.get_data(as_text=True)
            assert nativo["messaggio"] in testo
            assert "pagina pubblica di accesso" in testo


def test_apertura_fascicolo_amministrativo_imposta_il_procedimento(tmp_path):
    from pct.clienti import GestioneClienti, TipoCliente
    from tests.test_react_shell import _crea_operatore, _login

    app = _app(tmp_path)
    _crea_operatore(app)
    cliente = GestioneClienti(db_path=app.config["CLIENTI_DB"]).nuovo(
        TipoCliente.PERSONA_FISICA, nome="Luca", cognome="Bianchi", codice_fiscale="BNCLCU80A01H501U")
    with app.test_client() as client:
        _login(client)
        normale = client.post("/fascicoli/nuovo", data={
            "id_cliente": cliente.id, "titolo": "Bianchi c/ Comune", "tipo": TipoFascicolo.AMMINISTRATIVO.value,
            "oggetto": "Annullamento", "tribunale": "TAR Calabria - Reggio",
            "pat_tipo_ricorso": "85", "pat_posizione": "ricorrente", "pat_cu": "Non esente"}, follow_redirects=False)
        assert normale.status_code in {302, 303}
        fid = normale.headers["Location"].split("/fascicoli/", 1)[1].split("/", 1)[0].split("#")[0]
        quadro = client.get(f"/api/v1/ui/amministrativo/fascicoli/{fid}", headers=H).get_json()
        assert quadro["procedimento"]["tipoRicorso"] == "85" and quadro["procedimento"]["sede"] == "tar_rc"
        assert quadro["contributo"]["importo"] == 300

        veloce = client.post("/fascicoli/nuovo", data={
            "id_cliente": cliente.id, "titolo": "Veloce TAR", "tipo": TipoFascicolo.AMMINISTRATIVO.value, "oggetto": "Silenzio",
            "tribunale": "TAR Calabria - Reggio", "controparte": "Comune di Palmi", "cf_controparte": "00282160802",
            "fascicolo_veloce": "1", "pat_sede": "tar_rc", "pat_tipo_ricorso": "86"}, follow_redirects=False)
        assert veloce.status_code in {302, 303}, veloce.get_data(as_text=True)[:300]
        assert veloce.headers["Location"].endswith("#pat-formweb")

        errato = client.post("/fascicoli/nuovo", data={
            "id_cliente": cliente.id, "titolo": "Sede errata", "tipo": TipoFascicolo.AMMINISTRATIVO.value, "oggetto": "x",
            "tribunale": "TAR Calabria - Reggio", "pat_sede": "tar_xx"}, follow_redirects=False)
        assert errato.status_code in {302, 303}  # il fascicolo nasce comunque; il PAT si completa dopo


def test_ricorso_gia_depositato_dati_letti_e_deposito_registrato(tmp_path, monkeypatch):
    """Fascicolo senza ufficio né NRG: sede e NRG arrivano dall'archivio delle letture, nessun documento riletto."""
    from types import SimpleNamespace
    from urllib.parse import parse_qs, urlsplit
    from flask import g, request

    from lex.http_depositi_portale import depositi_portale_http_payload
    from lex.http_panoramica_pat_ptt import panoramica_pat_ptt_http_payload
    from pct.registro_letture.fatti_repository import Fatto
    from web.services import archivio_letture_runtime

    app = _app(tmp_path)

    @app.post("/api/v1/ui/test-lex-dati-rilevati")
    def lex_dati_rilevati():
        g.utente_corrente = SimpleNamespace(id="qa", username="qa", ha_permesso=lambda _: True)
        domanda = request.get_json()["question"]
        return panoramica_pat_ptt_http_payload(domanda) or depositi_portale_http_payload(domanda)

    with app.app_context():
        gf = app.extensions["core_runtime"]["get_fascicoli"]()
        f = gf.nuovo("Precetto Tar Roma", TipoFascicolo.AMMINISTRATIVO, nome_cliente="Verdi Anna")
        sentenza = gf.aggiungi_documento(f.id, "Sentenza.PDF", TipoDocumento.ALLEGATO, pdf_testo("Sentenza"))
        precetto = gf.aggiungi_documento(f.id, "Atto di precetto Avv. Verdi", TipoDocumento.ALLEGATO, pdf_testo("Precetto"),
                                         nome_originale="Atto di precetto Avv. Verdi.pdf")
        fid = f.id
    fatto = Fatto(categoria="ruolo", campo="numero_ruolo", valore="10549/2025", verifica="verificata", oggetto_id=sentenza.id,
                  tipo="documento", motore="documenti", fascicolo_id=fid, contesto="Il Tribunale Amministrativo Regionale per il Lazio (Sezione Seconda) ha pronunciato la presente "
                                     "SENTENZA sul ricorso numero di registro generale 10549 del 2025")
    chiamate = []
    originale = archivio_letture_runtime.fatti_fascicolo

    def fatti(fascicolo, **filtri):
        if filtri != {"categoria": "ruolo"}:
            return originale(fascicolo, **filtri)
        chiamate.append(filtri)
        return [fatto]  # nessuna lettura: i fatti vengono dall'archivio

    monkeypatch.setattr(archivio_letture_runtime, "fatti_fascicolo", fatti)
    base = f"/api/v1/ui/amministrativo/fascicoli/{fid}"
    with app.test_client() as client:
        quadro = client.get(f"{base}?tipo=atto-successivo", headers=H).get_json()
        assert chiamate and chiamate[0] == {"categoria": "ruolo"}
        assert quadro["letti"]["nrg"]["valore"] == "202510549" and quadro["letti"]["sede"]["valore"] == "tar_rm"
        assert quadro["tipoSuggerito"] == "atto-successivo"
        righe = {r["etichetta"]: r for r in quadro["scheda"]["sezioni"][0]["righe"]}
        assert righe["Sede"]["valore"] == "TAR LAZIO - ROMA" and righe["Sede"]["stato"] == "verifica"
        assert righe["NRG"]["valore"] == "202510549" and "«Sentenza.PDF»" in righe["NRG"]["nota"]
        assert quadro["procedimento"]["nrg"] == ""  # proposta, non ancora confermata
        documenti = {d["id"]: d for d in quadro["documenti"]}
        assert documenti[precetto.id]["nomeProposto"] == "Atto di precetto Avv Verdi.pdf"
        assert not [e for e in documenti[precetto.id]["esiti"] if e["codice"] == "FORMATO"]

        revisione = quadro["revisioneLetti"]
        assert revisione
        url = f"{base}/procedimento?tipo=atto-successivo"
        assert client.post(url, headers=H, json={"revisioneLetti": "superata"}).status_code == 409
        def lex(question):
            return client.post("/api/v1/ui/test-lex-dati-rilevati", headers=H, json={"question": question}).get_json()

        dai_dati = f"Usa i dati letti Formweb nel fascicolo ID {fid}"
        guidata = lex(dai_dati)
        azione = guidata["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]
        parametri = parse_qs(urlsplit(azione["href"]).query)
        assert parametri["lex_letti"] == [revisione]
        assert "Verifica i valori e le fonti" in guidata["answer"]
        lettura = lex(f"Mostra i dati rilevati Formweb del fascicolo ID {fid}")
        scheda, *valori = lettura["lex_unified_chat"]["renderer_blocks"]
        assert any({"label": "Documenti", "value": "Sentenza.PDF"} in voce["fields"] for voce in valori)
        proposta = lex(next(a["prompt"] for a in scheda["actions"] if a["label"] == "Prepara la conferma"))
        comando = proposta["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]
        assert client.get(base, headers=H).get_json()["procedimento"]["nrg"] == ""
        assert "salvati in IUSENTRA" in lex(comando)["answer"]
        confermato = client.get(base, headers=H).get_json()
        assert "non è più disponibile" in lex(comando)["answer"]
        assert client.post(url, headers=H, json={"revisioneLetti": revisione}).status_code == 409
        assert confermato["procedimento"]["nrg"] == "202510549" and "nrg" not in confermato["letti"]
        assert "Non risultano dati PAT da confermare" in lex(dai_dati)["answer"]
        registrato = client.post(f"{base}/depositi", headers=H, json={"tipo": "ricorso", "stato": "depositato", "note": "depositato prima di IUSENTRA"})
        assert registrato.status_code == 200
        quadro = client.get(base, headers=H).get_json()
        assert quadro["depositi"][0]["stato"] == "depositato" and quadro["depositi"][0]["note"] == "depositato prima di IUSENTRA"

        pagina = client.get(f"/api/v1/ui/fascicoli/{fid}", headers=H).get_json()
        assert pagina["telematic"][0]["href"].endswith("#pat-formweb")
        assert not any("PolisWeb" in voce["label"] for voce in pagina["telematic"])


def test_lex_compila_modulo_pat_dal_fascicolo_e_scarica_pdf(tmp_path):
    from types import SimpleNamespace
    from flask import g, request

    from lex.http_panoramica_pat_ptt import panoramica_pat_ptt_http_payload

    app = _app(tmp_path)
    permessi = {"fascicoli.leggi", "clienti.leggi"}

    @app.post("/api/v1/ui/test-lex-pat")
    def lex_pat():
        g.utente_corrente = SimpleNamespace(ha_permesso=permessi.__contains__)
        return panoramica_pat_ptt_http_payload(request.get_json()["question"])

    fid, _, documenti = _fascicolo(app)
    richiesta = f"Compila il modulo PAT ID deposito_atto del fascicolo ID {fid}"
    with app.test_client() as client:
        for dati, messaggio in (("{invalido}", "oggetto JSON valido"), ('{"tipologia_atto":42}', "codice campo e testo")):
            errato = client.post("/api/v1/ui/test-lex-pat", headers=H, json={"question": richiesta + " con dati " + dati}).get_json()
            assert messaggio in errato["answer"]
        mancante = client.post("/api/v1/ui/test-lex-pat", headers=H, json={"question": richiesta})
        assert "Tipologia atto" in mancante.get_json()["answer"]
        campi = ' con dati {"tipologia_atto":"Memoria"}'
        estraneo = client.post("/api/v1/ui/test-lex-pat", headers=H, json={
            "question": richiesta + campi + "; allegati ID estraneo",
        }).get_json()
        assert "Selezione documenti non valida" in estraneo["answer"]
        esito = client.post("/api/v1/ui/test-lex-pat", headers=H, json={
            "question": richiesta + campi + f"; allegati ID {documenti['ricorso'].id}, {documenti['procura'].id}",
        }).get_json()
        assert "Modulo PAT compilato" in esito["answer"]
        scheda, *sezioni = esito["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "Allegati selezionati", "value": "2"} in scheda["fields"]
        pdf = client.get(scheda["actions"][0]["href"], headers=H)
        assert pdf.status_code == 200 and pdf.data.startswith(b"%PDF")
        assert b"/XFA" in pdf.data
        assert {"label": "Modello ministeriale preservato", "value": "Sì"} in scheda["fields"]
        assert {"label": "Impronta SHA-256 del PDF", "value": hashlib.sha256(pdf.data).hexdigest().upper()} in scheda["fields"]
        assert any("123" in campo["value"] for sezione in sezioni for campo in sezione["fields"])

        firmato = pdf_pades(pdf.data)
        with app.app_context():
            gestore = app.extensions["core_runtime"]["get_fascicoli"]()
            documento = gestore.aggiungi_documento(fid, "Modulo PAT firmato.pdf", TipoDocumento.ALLEGATO, firmato)
            alterato = gestore.aggiungi_documento(
                fid, "Modulo PAT alterato.pdf", TipoDocumento.ALLEGATO, firmato + b"\n% aggiunta dopo la firma\n",
            )
            percorso = gestore.percorso_documento_lettura(fid, documento.id)
            assert percorso.resolve().is_relative_to(tmp_path.resolve())
        def controllo(doc_id, fascicolo_id=fid):
            domanda = f"Verifica il modulo PAT firmato documento ID {doc_id} del fascicolo ID {fascicolo_id} per PEC"
            return client.post("/api/v1/ui/test-lex-pat", headers=H, json={"question": domanda}).get_json()

        assert "ha superato" in controllo(documento.id)["answer"]
        assert "presenta errori" in controllo(alterato.id)["answer"]
        assert "non è presente" in controllo("estraneo")["answer"]
        assert "fascicolo amministrativo visibile" in controllo(documento.id, "inesistente")["answer"]
        permessi.remove("fascicoli.leggi")
        assert "non consente" in controllo(documento.id)["answer"]
        escluso = client.post("/api/v1/ui/test-lex-pat", headers=H, json={"question": richiesta}).get_json()
        assert "non consente" in escluso["answer"]
        permessi.add("fascicoli.leggi")

        percorso.write_bytes(firmato + b"\n% alterazione nell'archivio di collaudo\n")
        assert "impronta del file non corrisponde" in controllo(documento.id)["answer"]
        percorso.write_bytes(firmato)
        assert "ha superato" in controllo(documento.id)["answer"]


def test_lex_formweb_prepara_scheda_excel_e_pacchetto(tmp_path):
    from types import SimpleNamespace
    from flask import g, request

    from lex.http_depositi_portale import depositi_portale_http_payload
    from lex.http_panoramica_pat_ptt import panoramica_pat_ptt_http_payload
    from pct.pat_formweb.catalogo import link_deposito

    app = _app(tmp_path)

    @app.post("/api/v1/ui/test-lex-formweb")
    def lex_formweb():
        permessi = {"fascicoli.leggi", "fascicoli.scrivi"}
        if request.headers.get("X-Test-Limited-Visibility") != "1":
            permessi.add("clienti.leggi")
        g.utente_corrente = SimpleNamespace(id="qa", username="qa", ha_permesso=permessi.__contains__)
        domanda = request.get_json()["question"]
        return panoramica_pat_ptt_http_payload(domanda) or depositi_portale_http_payload(domanda)

    fid, _, docs = _fascicolo(app)
    with app.test_client() as client:
        def apri(sezione, portale="Formweb"):
            esito = client.post("/api/v1/ui/test-lex-formweb", headers=H, json={
                "question": f"Mostra {sezione} {portale} del fascicolo ID {fid}",
            }).get_json()
            return esito["lex_unified_chat"]["renderer_blocks"]

        scheda, *sezioni = apri("scheda")
        assert sezioni and {"label": "NRG", "value": "202600123"} in scheda["fields"]
        quadro, *sezioni_quadro = apri("procedimento")
        assert {"label": "NRG", "value": "202600123"} in quadro["fields"]
        assert {voce.get("title") for voce in sezioni_quadro} >= {
            "Atto impugnato", "Contributo unificato PAT", "Versamento del contributo PAT",
        }
        contributo, *_ = apri("contributo unificato")
        assert contributo["title"] == "Contributo unificato PAT"
        atto, *_ = apri("atto impugnato")
        assert atto["title"] == "Atto impugnato"
        documento, *_ = apri("documenti", "amministrativi")
        assert any("/visualizza" in azione["href"] for azione in documento["actions"])
        parti, *righe_parti = apri("parti")
        assert len(righe_parti) == 3
        excel = next(a["href"] for a in parti["actions"] if "/excel-parti/resistente?" in a.get("href", ""))
        risultato = client.get(excel, headers=H)
        assert risultato.status_code == 200 and excel_parti.leggi(risultato.data)[1][-1] == "Comune di Palmi"
        pacchetto, *documenti = apri("pacchetto")
        azione = next(a["href"] for a in pacchetto["actions"] if "/pacchetto?" in a.get("href", ""))
        risultato = client.get(azione, headers=H)
        assert risultato.status_code == 200 and len(documenti) == 3
        with zipfile.ZipFile(io.BytesIO(risultato.data)) as contenuto:
            assert "Indice deposito.csv" in contenuto.namelist()

        doc_id = docs["delibera"].id
        domanda = f"Classifica il documento ID {doc_id} del fascicolo ID {fid} per Formweb come escludi"

        def lex(question):
            return client.post("/api/v1/ui/test-lex-formweb", headers=H, json={"question": question}).get_json()

        def proponi():
            return lex(domanda)["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]

        prima = proponi()
        base = f"/api/v1/ui/amministrativo/fascicoli/{fid}"
        client.post(f"{base}/documenti/{doc_id}", headers=H, json={"ruolo": "allegato", "descrizione": "nuova descrizione"})
        assert "è cambiato" in lex(prima)["answer"]
        conferma = proponi()
        assert "Classificazione del documento salvata" in lex(conferma)["answer"]
        assert "non è più disponibile" in lex(conferma)["answer"]
        assert client.get(azione, headers=H).status_code == 409
        _, *aggiornati = apri("pacchetto")
        assert len(aggiornati) == 2

        resistente = next(riga for riga in righe_parti if riga["title"] == "Comune di Palmi")
        parte_id = next(campo["value"] for campo in resistente["fields"] if campo["label"] == "ID parte")
        base_parte = f"Classifica la parte ID {parte_id} del fascicolo ID {fid} per Formweb come"

        def conferma_ruolo(ruolo):
            proposta = lex(f"{base_parte} {ruolo}")
            comando = proposta["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]
            return lex(comando)

        assert "Classificazione della parte salvata" in conferma_ruolo("escludi")["answer"]
        elenco_excel = f"Scarica l’Excel dei resistenti Formweb del fascicolo ID {fid}"
        assert "Non risultano resistenti" in lex(elenco_excel)["answer"]
        assert client.get(excel, headers=H).status_code == 409
        assert len(apri("parti")) == 3  # riepilogo e due parti
        assert "Classificazione della parte salvata" in conferma_ruolo("resistente")["answer"]
        parti_aggiornate, *_ = apri("parti")
        url = next(a["href"] for a in parti_aggiornate["actions"] if "/excel-parti/resistente?" in a.get("href", ""))
        assert excel_parti.leggi(client.get(url, headers=H).data)[1][-1] == "Comune di Palmi"
        esito_excel = lex(elenco_excel)
        fonte_excel = esito_excel["lex_unified_chat"]["renderer_blocks"][-1]
        accesso = next(azione["href"] for azione in fonte_excel["items"] if azione["label"] == "Scarica Excel resistenti")
        assert accesso == url

        procedimento = f"Aggiorna il procedimento Formweb del fascicolo ID {fid} con dati "
        assert "NRG di 9 cifre" in lex(procedimento + '{"nrg":"12"}')["answer"]
        dati = '{"tipoRicorso":"1","oggetto":"Annullamento della delibera contestata"}'

        def proposta_procedimento():
            risposta = lex(procedimento + dati)
            return risposta["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]

        conferma = proposta_procedimento()
        assert client.get(base, headers=H).get_json()["procedimento"]["oggetto"] != "Annullamento della delibera contestata"
        assert client.post(f"{base}/procedimento", headers=H, json={"materia": "Appalti"}).status_code == 200
        assert "sono cambiati" in lex(conferma)["answer"]
        assert "salvati in IUSENTRA" in lex(proposta_procedimento())["answer"]
        registrato = client.get(base, headers=H).get_json()["procedimento"]
        assert registrato["tipoRicorso"] == "1"
        assert registrato["oggetto"] == "Annullamento della delibera contestata"
        assert registrato["materia"] == "Appalti"

        destinazione = lex(f"Apri il deposito Formweb tipo documento successivo del fascicolo ID {fid}")
        scheda_portale = destinazione["lex_unified_chat"]["renderer_blocks"][0]
        assert scheda_portale["title"] == "Documento successivo"
        assert scheda_portale["actions"][1]["href"] == link_deposito("documento-successivo")
        automatico = lex(f"Apri il deposito Formweb del fascicolo ID {fid}")
        assert automatico["lex_unified_chat"]["renderer_blocks"][0]["actions"][1]["href"] == link_deposito("atto-successivo")

        conferma = proposta_procedimento()
        accesso_limitato = {**H, "X-Test-Limited-Visibility": "1"}
        for domanda in (f"Mostra i depositi Formweb del fascicolo ID {fid}", conferma):
            negato = client.post("/api/v1/ui/test-lex-formweb", headers=accesso_limitato,
                                 json={"question": domanda}).get_json()
            assert "fascicolo amministrativo visibile" in negato["answer"]
            assert "lex_unified_chat" not in negato
        assert "salvati in IUSENTRA" in lex(conferma)["answer"]


def test_lex_apre_acquisizione_assistita_pat_e_ptt(tmp_path):
    from types import SimpleNamespace
    from urllib.parse import parse_qs, urlsplit

    from flask import g

    from lex.orchestrator_http import _harness_http_payload

    app = _app(tmp_path)
    pat, _, _ = _fascicolo(app)
    with app.app_context():
        archivio = app.extensions["core_runtime"]["get_fascicoli"]()
        ptt = archivio.nuovo(
            "Fascicolo tributario di collaudo", TipoFascicolo.TRIBUTARIO,
            tribunale="Corte di giustizia tributaria di primo grado di Bari",
        ).id
    with app.test_client() as client:
        assert client.post(f"/api/v1/ui/tributario/fascicoli/{ptt}/procedimento",
                           headers=H, json={"rg": "456/2025"}).status_code == 200
    with app.test_request_context():
        permessi = {"fascicoli.leggi", "clienti.leggi", "telematico.leggi"}
        g.utente_corrente = SimpleNamespace(id="qa", username="qa", ha_permesso=permessi.__contains__)

        def domanda(canale, fid):
            testo = f"Apri l’acquisizione guidata {canale} del fascicolo ID {fid}"
            return _harness_http_payload(testo, attachments=[], data={})

        for canale, fid, sede, numero, anno in (
            ("PAT", pat, "tar_rc", "123", "2026"),
            ("SIGIT", ptt, "PBA", "456", "2025"),
        ):
            payload = domanda(canale, fid)
            [scheda] = payload["lex_unified_chat"]["renderer_blocks"]
            [azione] = scheda["actions"]
            destinazione = urlsplit(azione["href"])
            portale = "pat" if canale == "PAT" else "ptt"
            assert destinazione.path == f"/portali/{portale}/acquisizione"
            assert destinazione.fragment == "wizard-acquisizione"
            assert parse_qs(destinazione.query) == {
                "fascicolo_id": [fid], "mode": ["update_existing"], "ufficio": [sede],
                "ufficio_codice": [sede], "numero": [numero], "anno": [anno],
            }

        assert "tributario" in domanda("PTT", pat)["answer"]
        permessi.remove("telematico.leggi")
        assert "non consente" in domanda("PAT", pat)["answer"]


def test_catalogo_acquisizione_pat_espone_alias_siga(tmp_path):
    app = _app(tmp_path)
    with app.test_client() as client:
        response = client.get("/api/v1/ui/telematico/surface/pat", headers=H)

    assert response.status_code == 200
    [reggio] = [office for office in response.get_json()["offices"] if office["codice"] == "T170001"]
    assert reggio["codicePortale"] == "tar_rc"


def test_lex_panoramiche_pat_e_ptt_distinguono_registri_e_pagine(tmp_path):
    from types import SimpleNamespace
    from flask import g, request

    from lex.http_panoramica_pat_ptt import panoramica_pat_ptt_http_payload

    app = _app(tmp_path)
    permessi = {"fascicoli.leggi", "clienti.leggi"}

    @app.post("/api/v1/ui/test-panoramiche-lex")
    def panoramiche_lex():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda voce: voce in permessi)
        return panoramica_pat_ptt_http_payload(request.get_json()["question"])

    with app.app_context():
        fascicoli = app.extensions["core_runtime"]["get_fascicoli"]()
        titoli_pat = {f"Pratica PAT esclusiva {i}" for i in range(9)}
        for titolo in sorted(titoli_pat):
            fascicoli.nuovo(titolo, TipoFascicolo.AMMINISTRATIVO, tribunale="TAR Calabria - Reggio")
        fiscale = fascicoli.nuovo("Pratica tributaria esclusiva", TipoFascicolo.TRIBUTARIO, tribunale="CGT Palermo")
        fascicoli.nuovo("Pratica civile estranea", TipoFascicolo.CIVILE)

    with app.test_client() as client:
        def lex(domanda):
            response = client.post("/api/v1/ui/test-panoramiche-lex", headers=H, json={"question": domanda})
            assert response.status_code == 200
            return response.get_json()

        for area, percorso in (("PAT", "amministrativo"), ("PTT", "tributario")):
            nativo = client.get(f"/api/v1/ui/{percorso}/panoramica", headers=H).get_json()
            assert nativo["ok"], nativo
            riepilogo = lex(f"Mostra la panoramica {area} dello studio")["lex_unified_chat"]["renderer_blocks"][0]
            assert {"label": "Fascicoli visibili", "value": str(nativo["totali"]["fascicoli"])} in riepilogo["fields"]
            assert {"label": "Da completare", "value": str(nativo["totali"]["daCompletare"])} in riepilogo["fields"]

        pat_prima = lex("Mostra i fascicoli PAT dello studio da completare")
        assert "Pagina 1 di 2" in pat_prima["answer"]
        pat_seconda = lex("Mostra i fascicoli PAT dello studio da completare pagina 2")
        assert "Pagina 2 di 2" in pat_seconda["answer"]
        pagine = [pagina["lex_unified_chat"]["renderer_blocks"][1:] for pagina in (pat_prima, pat_seconda)]
        assert {voce["title"] for pagina in pagine for voce in pagina if voce["type"] == "client_card"} == titoli_pat
        assert "disponibile in 2 pagine" in lex("Mostra i fascicoli PAT dello studio pagina 3")["answer"]

        ptt = lex("Mostra i fascicoli PTT dello studio cerca tributaria esclusiva")
        assert fiscale.id in repr(ptt)
        assert not any(titolo in repr(ptt) for titolo in titoli_pat)
        assert "Nessun fascicolo PTT" in lex("Mostra i fascicoli PTT dello studio cerca inesistente")["answer"]
        permessi.remove("fascicoli.leggi")
        assert "non consente" in lex("Mostra la panoramica PAT dello studio")["answer"]


def test_lex_pacchetto_pat_vincola_lo_zip_alla_selezione_verificata(tmp_path):
    app = _app(tmp_path)
    fid, _, docs = _fascicolo(app)
    with app.app_context():
        fascicoli = app.extensions["core_runtime"]["get_fascicoli"]()
        allegati = [
            fascicoli.aggiungi_documento(
                fid, f"Allegato {numero}.pdf", TipoDocumento.ALLEGATO, pdf_testo(f"Allegato {numero}"),
            )
            for numero in range(1, 8)
        ]
    base = f"/api/v1/ui/amministrativo/fascicoli/{fid}"

    with app.test_client() as client:
        client.post("/login", data={"username": "admin", "password": "admin"})

        def lex(question):
            risposta = client.post("/api/assistente/context", json={"question": question})
            assert risposta.status_code == 200
            return risposta.get_json()

        assert "Indica il titolo" in lex("Prepara il pacchetto PAT del fascicolo")["answer"]
        assert "Indica un solo fascicolo visibile" in lex("Prepara il pacchetto PAT del fascicolo ID inesistente")["answer"]
        with app.app_context():
            fascicoli = app.extensions["core_runtime"]["get_fascicoli"]()
            civile = fascicoli.nuovo("Fascicolo civile estraneo", TipoFascicolo.CIVILE)
        assert "richiede un fascicolo amministrativo" in lex(f"Prepara lo ZIP PAT del fascicolo ID {civile.id}")["answer"]

        comando = f"Scarica il pacchetto di deposito PAT del fascicolo ID {fid}"
        risposta = lex(comando)
        assert "10 documenti selezionati" in risposta["answer"]
        assert "L’elenco completo è nella scheda Documenti e nell’indice dello ZIP" in risposta["answer"]
        *documenti, collegamenti = risposta["lex_unified_chat"]["renderer_blocks"]
        assert len(documenti) == 8
        href = collegamenti["items"][0]["href"]
        assert href.startswith(f"{base}/pacchetto?revisione=")
        zip_nativo = client.get(href, headers=H)
        assert zip_nativo.status_code == 200
        with zipfile.ZipFile(io.BytesIO(zip_nativo.data)) as contenuto:
            impronte = {hashlib.sha256(contenuto.read(nome)).hexdigest() for nome in contenuto.namelist()
                       if nome != "Indice deposito.csv"}
            assert impronte == {doc.hash_sha256 for doc in [*docs.values(), *allegati]}

        for doc in [*docs.values(), *allegati]:
            assert client.post(f"{base}/documenti/{doc.id}", headers=H, json={"ruolo": "escludi"}).status_code == 200
        assert client.get(href, headers=H).status_code == 409
        assert "Nessun documento è selezionato" in lex(comando)["answer"]


def test_lex_classifica_documenti_pat_e_ptt_sulla_revisione_nativa(tmp_path):
    from urllib.parse import parse_qs, urlsplit

    app = _app(tmp_path)
    fid_pat, _, pat = _fascicolo(app)
    with app.app_context():
        fascicoli = app.extensions["core_runtime"]["get_fascicoli"]()
        pratica = fascicoli.nuovo("Collaudo classificazione tributaria", TipoFascicolo.TRIBUTARIO)
        fid_ptt = pratica.id
        avviso = fascicoli.aggiungi_documento(fid_ptt, "Avviso tributario.pdf", TipoDocumento.ALLEGATO, pdf_testo("Avviso"))
        fascicoli.aggiungi_documento(fid_ptt, "Documento da conservare.pdf", TipoDocumento.ALLEGATO, pdf_testo("Altro"))

    with app.test_client() as client:
        client.post("/login", data={"username": "admin", "password": "admin"})

        def chat(domanda):
            response = client.post("/api/assistente/context", json={"question": domanda})
            assert response.status_code == 200
            return response.get_json()

        for sigla, area, fid, doc, altro in (
            ("PAT", "amministrativo", fid_pat, pat["delibera"], fid_ptt),
            ("PTT", "tributario", fid_ptt, avviso, fid_pat),
        ):
            base = f"/api/v1/ui/{area}/fascicoli/{fid}"
            endpoint = f"{base}/documenti/{doc.id}"
            comando = f'Classifica il documento "{doc.nome}" come non depositare per il {sigla} nel fascicolo ID {fid}'

            def prepara(domanda):
                esito = chat(domanda)
                assert esito["query_type"] == f"classificazione_{sigla.lower()}"
                [scheda] = esito["lex_unified_chat"]["renderer_blocks"]
                [azione] = scheda["items"]
                link = urlsplit(azione["href"])
                assert link.path == f"/fascicoli/{fid}"
                return parse_qs(link.query)

            assert "ruolo indicato non è previsto" in chat(comando.replace("non depositare", "ruolo inventato"))["answer"]
            assert "non è disponibile per questo tipo di fascicolo" in chat(comando.replace(fid, altro))["answer"]
            assert "un solo documento presente" in chat(comando.replace(doc.nome, "inesistente.pdf"))["answer"]
            assert "un solo fascicolo visibile" in chat(comando.replace(fid, "inesistente"))["answer"]
            prima = client.get(base, headers=H).get_json()["documenti"]
            proposta = prepara(comando)
            assert proposta["lex_documento"] == [doc.id] and proposta["lex_ruolo"] == ["escludi"]
            assert proposta == prepara(comando.replace(f'"{doc.nome}"', f"ID {doc.id}"))
            assert client.get(base, headers=H).get_json()["documenti"] == prima

            assert client.post(endpoint, headers=H, json={"ruolo": "allegato", "descrizione": "Descrizione nuova"}).status_code == 200
            vecchia = {"ruolo": "escludi", "revision": proposta["lex_revisione"][0]}
            assert client.post(endpoint, headers=H, json=vecchia).status_code == 409
            revisione = prepara(comando)["lex_revisione"][0]
            risposta = client.post(endpoint, headers=H, json={"ruolo": "escludi", "revision": revisione})
            assert risposta.status_code == 200
            dati = {voce["id"]: voce for voce in risposta.get_json()["documenti"]}
            assert dati[doc.id]["ruolo"] == "escludi"
            assert {voce["id"]: voce for voce in prima if voce["id"] != doc.id} == {
                ident: voce for ident, voce in dati.items() if ident != doc.id
            }


def test_lex_propone_ruoli_e_stati_formweb_con_i_parametri_nativi(tmp_path):
    from urllib.parse import parse_qs, urlsplit

    app = _app(tmp_path)
    fid, _, _ = _fascicolo(app)
    base = f"/api/v1/ui/amministrativo/fascicoli/{fid}"
    ambito = f"nel fascicolo ID {fid}"
    with app.test_client() as client:
        client.post("/login", data={"username": "admin", "password": "admin"})

        def chat(domanda):
            response = client.post("/api/assistente/context", json={"question": domanda})
            assert response.status_code == 200
            return response.get_json()

        def parametri(domanda, label):
            esito = chat(domanda)
            azioni = esito["lex_unified_chat"]["renderer_blocks"][-1]
            link = next(azione["href"] for azione in azioni["items"] if azione["label"] == label)
            indirizzo = urlsplit(link)
            assert indirizzo.path == f"/fascicoli/{fid}" and indirizzo.fragment == "pat-formweb"
            return {chiave: valori[0] for chiave, valori in parse_qs(indirizzo.query).items()}

        nativo = client.get(base, headers=H).get_json()
        parte = next(voce for voce in nativo["parti"] if voce["ruolo"] == "resistente")
        codice = parte["codiceFiscale"]
        ruolo = f"Assegna il ruolo Formweb di {codice} come non nel deposito {ambito}"
        assert "già il ruolo" in chat(ruolo.replace("non nel deposito", "resistente"))["answer"]
        assert "Indica una sola parte" in chat(ruolo.replace(codice, "NOME INESISTENTE"))["answer"]
        proposta = parametri(ruolo, "Apri la conferma del ruolo")
        assert proposta["lex_parte"] == parte["id"] and proposta["lex_ruolo"] == "escludi"
        assert client.get(base, headers=H).get_json()["parti"] == nativo["parti"]
        endpoint = f"{base}/parti/{parte['id']}"
        assert client.post(endpoint, headers=H, json={"ruolo": "controinteressato"}).status_code == 200
        assert client.post(endpoint, headers=H, json={"ruolo": "escludi", "revision": proposta["lex_revisione"]}).status_code == 409
        revisione = parametri(ruolo, "Apri la conferma del ruolo")["lex_revisione"]
        esclusa = client.post(endpoint, headers=H, json={"ruolo": "escludi", "revision": revisione})
        assert esclusa.status_code == 200
        assert parte["id"] not in {voce["id"] for voce in esclusa.get_json()["parti"]}

        assert "tipo di deposito previsto" in chat(f"Annota un deposito Formweb tipo inesistente {ambito}")["answer"]
        nuovo = parametri(f"Annota un deposito Formweb tipo ricorso {ambito}", "Apri la conferma del deposito PAT")
        assert nuovo["lex_tipo"] == "ricorso"
        assert not client.get(base, headers=H).get_json()["depositi"]
        creato = client.post(f"{base}/depositi", headers=H, json={
            "tipo": nuovo["lex_tipo"], "stato": "inviato", "identificativo": "REG-COLLAUDO",
            "revisione": nuovo["lex_revisione_deposito"],
        })
        assert creato.status_code == 200
        deposito = creato.get_json()["deposito"]
        aggiornamento = f"Cambia il deposito Formweb REG-COLLAUDO come depositato {ambito}"
        assert "un solo deposito PAT" in chat(aggiornamento.replace("REG-COLLAUDO", "INESISTENTE"))["answer"]
        stato = parametri(aggiornamento, "Apri la conferma del deposito PAT")
        assert stato["lex_deposito"] == deposito["id"] and stato["lex_stato"] == "depositato"
        assert client.get(base, headers=H).get_json()["depositi"][0]["stato"] == "inviato"
        risposta = client.post(f"{base}/depositi", headers=H, json={
            "id": deposito["id"], "stato": "inviato", "note": "Variazione confermata in studio",
        })
        assert risposta.status_code == 200
        superata = {"id": stato["lex_deposito"], "stato": stato["lex_stato"], "revisione": stato["lex_revisione_deposito"]}
        assert client.post(f"{base}/depositi", headers=H, json=superata).status_code == 409
        stato = parametri(aggiornamento, "Apri la conferma del deposito PAT")
        salvato = client.post(f"{base}/depositi", headers=H, json={
            "id": stato["lex_deposito"], "stato": stato["lex_stato"], "revisione": stato["lex_revisione_deposito"],
        })
        assert salvato.status_code == 200 and salvato.get_json()["deposito"]["stato"] == "depositato"
