"""Deposito penale PDP dal fascicolo: quadro, catalogo, preparazione, ricevuta, esito, import."""

from __future__ import annotations

import io
from datetime import date, timedelta
from zipfile import ZipFile

from pct.fascicoli import TipoDocumento, TipoFascicolo
from tests.test_penale_pdp import _pdf_ricevuta, _xlsx, p7m, pdf_testo
from tests.test_react_shell import _app

H = {"X-API-Key": "react-test-key"}


def _fascicolo(app):
    with app.app_context():
        gf = app.extensions["core_runtime"]["get_fascicoli"]()
        f = gf.nuovo("Stato c/ Bianchi", TipoFascicolo.PENALE, nome_cliente="Mario Bianchi",
                     tribunale="Procura della Repubblica presso il Tribunale di Palmi", numero_rg="1096", anno_rg=2023)
        gf.aggiorna(f.id, qualifica_giudiziale_titolare="Indagato")
        nomina = gf.aggiungi_documento(f.id, "nomina.pdf.p7m", TipoDocumento.ATTO_GIUDIZIARIO, p7m(pdf_testo()))
        verbale = gf.aggiungi_documento(f.id, "verbale identificazione.pdf", TipoDocumento.VERBALE, pdf_testo("Verbale di identificazione"))
        return f.id, nomina.id, verbale.id


def test_flusso_completo_deposito_penale(tmp_path):
    from types import SimpleNamespace
    from flask import g, request

    from lex.http_depositi_portale import depositi_portale_http_payload

    app = _app(tmp_path)

    @app.post("/api/v1/ui/test-lex-pdp")
    def lex_pdp():
        g.utente_corrente = SimpleNamespace(id="qa", username="qa", ha_permesso=lambda _: True)
        return depositi_portale_http_payload(request.get_json()["question"])

    fid, nomina, verbale = _fascicolo(app)
    base = f"/api/v1/ui/penale/fascicoli/{fid}"
    with app.test_client() as client:
        quadro = client.get(base, headers=H).get_json()
        assert quadro["ok"] and quadro["procedimento"]["ufficio"] == "PM-U"
        assert quadro["registri"][0]["protocollo"] == "PM: N2023/1096"
        assert quadro["soggetti"][0]["ruolo"] == "IND" and quadro["canale"]["obbligatorio"] is True
        soggetto = quadro["soggetti"][0]["id"]

        atti = client.get(f"{base}/atti?principali=1", headers=H).get_json()["atti"]
        assert "P02" in {a["codice"] for a in atti}
        scheda = client.get("/api/v1/ui/penale/atti/P02?ufficio=PM-U&ruoli=IND", headers=H).get_json()
        assert scheda["atto"]["principale"] and scheda["contestuali"]

        def lex(domanda):
            return client.post("/api/v1/ui/test-lex-pdp", headers=H, json={"question": domanda}).get_json()

        with app.app_context():
            fascicoli = app.extensions["core_runtime"]["get_fascicoli"]()
            senza_ufficio = fascicoli.nuovo("Pratica penale senza ufficio", TipoFascicolo.PENALE)
        assert "Non risulta inizializzato un procedimento PDP" in lex(
            f"Mostra gli atti iniziali PDP del fascicolo ID {senza_ufficio.id}"
        )["answer"]
        catalogo = lex(f"Mostra gli atti iniziali PDP del fascicolo ID {fid}")
        assert "Catalogo PDP" in catalogo["answer"]
        schede_lex = catalogo["lex_unified_chat"]["renderer_blocks"]
        codici_lex = [campo["value"] for voce in schede_lex for campo in voce.get("fields", [])
                      if campo["label"] == "Codice"]
        assert codici_lex and set(codici_lex) <= {a["codice"] for a in atti}
        dettaglio = lex(f"Mostra la scheda dell’atto PDP P02 del fascicolo ID {fid}")
        assert "Dati richiesti dal catalogo PDP" in dettaglio["answer"]
        atto_lex = dettaglio["lex_unified_chat"]["renderer_blocks"][0]
        assert {"label": "Codice", "value": "P02"} in atto_lex["fields"]
        assert "Atti contestuali ammessi" in {campo["label"] for campo in atto_lex["fields"]}
        assert "nome esatto" in lex(f"Mostra la scheda dell’atto PDP X999 del fascicolo ID {fid}")["answer"]
        assert "rientra nei filtri" in lex(
            f"Mostra gli atti PDP cerca inesistente del fascicolo ID {fid}"
        )["answer"]
        assert "pagine" in lex(f"Mostra gli atti PDP del fascicolo ID {fid} pagina 999")["answer"]
        sezioni = {
            "quadro": "Procedimento PDP", "registri": "PM: N2023/1096",
            "soggetti": "Mario Bianchi", "documenti": "nomina.pdf.p7m",
        }
        for sezione, valore in sezioni.items():
            esito = lex(f"Mostra {sezione} PDP del fascicolo ID {fid}")
            assert valore.casefold() in str(esito["lex_unified_chat"]["renderer_blocks"]).casefold()
        assert "non contiene voci" in lex(f"Mostra depositi PDP del fascicolo ID {fid}")["answer"]

        richiesta = {"atto": "P02", "ufficio": "PM-U", "soggetti": [soggetto],
                     "file": [{"documentoId": nomina, "ruolo": "principale"}]}
        domanda = f"Prepara il deposito PDP atto P02 con il documento ID {nomina} del fascicolo ID {fid}"
        proposta = client.post("/api/v1/ui/test-lex-pdp", headers=H, json={"question": domanda}).get_json()
        conferma = proposta["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]
        assert not client.get(base, headers=H).get_json()["depositi"]
        esito_lex = client.post("/api/v1/ui/test-lex-pdp", headers=H, json={"question": conferma}).get_json()
        assert "salvata in IUSENTRA" in esito_lex["answer"]
        [deposito_lex] = client.get(base, headers=H).get_json()["depositi"]
        bozza = client.get(f"{base}/depositi/{deposito_lex['id']}", headers=H).get_json()
        assert bozza["deposito"]["stato"] == "BOZZA"
        assert "ABILITANTE" in [e["codice"] for e in bozza["deposito"]["controlli"]["esiti"]]
        did = bozza["deposito"]["id"]

        riferimento = f"del deposito PDP ID {did} del fascicolo ID {fid}"
        def schede_dettaglio(domanda):
            return lex(domanda)["lex_unified_chat"]["renderer_blocks"]

        assert "Esito PDF non disponibile" in repr(schede_dettaglio(f"Leggi l’esito {riferimento}"))
        assert "Nessun confronto registrato" in repr(schede_dettaglio(f"Leggi la ricevuta {riferimento}"))
        controlli = schede_dettaglio(f"Leggi i controlli {riferimento}")
        assert "ABILITANTE" in {riga.get("title") for riga in controlli}
        scheda_compilazione = f"Mostra la scheda di compilazione {riferimento}"
        righe = schede_dettaglio(scheda_compilazione)
        assert {"label": "ID deposito", "value": did} in righe[0]["fields"]
        assert any("Identità confermata" in repr(riga["fields"]) for riga in righe if "fields" in riga)
        assert "scheda di compilazione è disponibile" in lex(scheda_compilazione + " pagina 99")["answer"]

        richiesta["file"].append({"documentoId": verbale, "ruolo": "abilitante", "oggetto": "Verbale di identificazione"})
        pronto = client.post(f"{base}/depositi/{did}", json=richiesta, headers=H).get_json()
        assert pronto["deposito"]["stato"] == "PRONTO", pronto["deposito"]["controlli"]
        titoli = [s["titolo"] for s in pronto["scheda"]["sezioni"]]
        assert titoli[:3] == ["Dove", "Ufficio destinazione", "Identificazione procedimento"]
        altro_registro = client.post(f"{base}/registri", headers=H, json={
            "ufficio": "PM-U", "ufficioNome": "Procura di Palmi", "registro": "N",
            "numero": "999", "anno": "2026", "corrente": True,
        })
        assert altro_registro.status_code == 200
        scheda = client.get(f"{base}/depositi/{did}", headers=H).get_json()["scheda"]
        identificazione = next(s for s in scheda["sezioni"] if s["titolo"] == "Identificazione procedimento")
        assert next(v["valore"] for v in identificazione["voci"] if v["etichetta"] == "Numero") == "1096"


        righe = [
            ["MINISTERO della GIUSTIZIA"], ["IDENTIFICA", "TIV", "O 2026/0012345 POR", "T", "ALE DEPOSITO atti PENALI"],
            ["L'avvocato ROSSI MARIO RSSMRA80A01H501U ha inviato all'ufficio PROCURA DELLA REPUBBLICA PRESSO IL TRIBUNALE DI P", "ALMI in data"],
            ["24/09/2026 alle ore 18:10:00, in relazione al pr", "ocedimento: REGISTRO NOTI PM nr. 1096/2023, l'atto di Nomina a difensore di"],
            ["fiducia, nell'interesse dei seguenti soggetti rappresentati, in qualità di IND./IMP./RESP.AMM.: BIANCHI MARIO 01/01/1980"],
            ["con nr. 0 allegati"], ["Roma, 24/09/2026 18:10"],
        ]
        with app.app_context():
            gestore = app.extensions["core_runtime"]["get_fascicoli"]()
            documento = gestore.aggiungi_documento(fid, "Ricevuta PDP archiviata.pdf", TipoDocumento.ALLEGATO, _pdf_ricevuta(righe))
        domanda_ricevuta = f"Registra la ricevuta del deposito PDP ID {did} del fascicolo ID {fid}; documento ID {documento.id}"
        proposta_ricevuta = client.post("/api/v1/ui/test-lex-pdp", headers=H, json={"question": domanda_ricevuta}).get_json()
        conferma_ricevuta = proposta_ricevuta["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]
        ricevuta = client.post("/api/v1/ui/test-lex-pdp", headers=H, json={"question": conferma_ricevuta}).get_json()
        assert "Documento associato" in ricevuta["answer"], ricevuta
        dep = client.get(f"{base}/depositi/{did}", headers=H).get_json()["deposito"]
        assert dep["ricevutaId"] == documento.id
        assert dep["identificativo"] == "2026/0012345" and dep["stato"] == "INVIATO" and dep["dataInvio"] == "2026-09-24T18:10:00"
        verifica = dep["verificaRicevuta"]
        assert verifica["totale"] >= 5 and verifica["corrispondenti"] == verifica["totale"], verifica
        assert dep["ricevutaId"]

        altro = [["Il deposito con IDENTIFICATIVO 2026/0099999, inviato all'ufficio PROCURA DI PALMI in data 24/09/2026 alle ore 18:10,"],
                 ["è stato accettato in data 25/09/2026 alle ore 09:00"]]
        sbagliata = client.post(f"{base}/depositi/{did}/ricevuta", headers=H, content_type="multipart/form-data",
                                data={"ricevuta": (io.BytesIO(_pdf_ricevuta(altro)), "esito.pdf")})
        assert sbagliata.status_code == 400 and "2026/0099999" in sbagliata.get_json()["message"]

        def lex(question):
            return client.post("/api/v1/ui/test-lex-pdp", headers=H, json={"question": question}).get_json()

        def proponi():
            domanda = f"Aggiorna il deposito PDP ID {did} come Accolto del fascicolo ID {fid}"
            return lex(domanda)["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]

        conferma = proponi()
        intermedio = client.post(f"{base}/depositi/{did}/stato", json={"stato": "In transito"}, headers=H).get_json()
        assert intermedio["deposito"]["stato"] == "IN_TRANSITO"
        assert "è cambiato" in lex(conferma)["answer"]
        conferma = proponi()
        assert "Stato «Accolto» registrato" in lex(conferma)["answer"]
        assert "non è più disponibile" in lex(conferma)["answer"]
        assert client.get(base, headers=H).get_json()["procedimento"]["autorizzato"] is True

        domanda_esito = f"Registra l’esito del deposito PDP ID {did} del fascicolo ID {fid}; documento ID "

        def proponi_esito(doc):
            return lex(domanda_esito + doc.id)["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]

        corretto = [[riga.replace("2026/0099999", "2026/0012345") for riga in gruppo] for gruppo in altro]
        sede_errata = [[riga.replace("PALMI", "ROMA") for riga in gruppo] for gruppo in corretto]
        with app.app_context():
            gestore = app.extensions["core_runtime"]["get_fascicoli"]()
            esito_errato = gestore.aggiungi_documento(fid, "Esito errato.pdf", TipoDocumento.ALLEGATO, _pdf_ricevuta(altro))
            esito_sede = gestore.aggiungi_documento(fid, "Esito sede errata.pdf", TipoDocumento.ALLEGATO, _pdf_ricevuta(sede_errata))
            esito_corretto = gestore.aggiungi_documento(fid, "Esito corretto.pdf", TipoDocumento.ALLEGATO, _pdf_ricevuta(corretto))
        assert "stesso identificativo" in lex(proponi_esito(esito_errato))["answer"]
        assert "ufficio giudiziario" in lex(proponi_esito(esito_sede))["answer"]
        assert not client.get(f"{base}/depositi/{did}", headers=H).get_json()["deposito"]["esitoId"]
        risposta = lex(proponi_esito(esito_corretto))
        assert "Documento associato" in risposta["answer"]
        [scheda_esito] = risposta["lex_unified_chat"]["renderer_blocks"]
        assert any(campo["label"] == "Data dell’esito" and "25/09/2026" in campo["value"] for campo in scheda_esito["fields"])
        assert client.get(f"{base}/depositi/{did}", headers=H).get_json()["deposito"]["esitoId"] == esito_corretto.id
        scheda_ricevuta, confronto, *_ = schede_dettaglio(f"Leggi la ricevuta {riferimento}")
        assert confronto["title"] == "Confronto registrato della ricevuta"
        assert any(azione["href"].endswith(f"/{documento.id}/visualizza") for azione in scheda_ricevuta["actions"])
        risultato_esito = schede_dettaglio(
            f"Leggi l’esito del deposito PDP identificativo 2026/0012345 del fascicolo ID {fid}"
        )[0]
        assert {"label": "Identificativo PDP", "value": "2026/0012345"} in risultato_esito["fields"]
        assert any(azione["href"].endswith(f"/{esito_corretto.id}/visualizza") for azione in risultato_esito["actions"])
        assert esito_sede.id not in repr(risultato_esito)

        def proponi_procedimento(stato):
            domanda = f"Registra il procedimento PDP come {stato} del fascicolo ID {fid}"
            return lex(domanda)["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]

        conferma = proponi_procedimento("non autorizzato")
        prima = client.get(base, headers=H).get_json()["procedimento"]
        assert prima["autorizzato"] is True
        assert client.post(f"{base}/procedimento", headers=H, json={"avocatoPg": True}).status_code == 200
        assert "è cambiato" in lex(conferma)["answer"]
        assert "registrato in IUSENTRA" in lex(proponi_procedimento("non autorizzato"))["answer"]
        aggiornato = client.get(base, headers=H).get_json()["procedimento"]
        assert not aggiornato["autorizzato"] and aggiornato["avocatoPg"]
        assert "registrato in IUSENTRA" in lex(proponi_procedimento("non avocato"))["answer"]
        assert "registrato in IUSENTRA" in lex(proponi_procedimento("autorizzato"))["answer"]

        export = _xlsx([["Ident. Invio", "Data Invio", "Data Arrivo", "Num. Registro", "Ufficio", "Magistrato", "Soggetti Rappr.", "Tipo Atto", "Stato"],
                        ["2026/0012345", "24/09/2026 18:10", "24/09/2026 18:12", "PM: N2023/1096", "PROCURA DI PALMI", "", "M. B.",
                         "Nomina difensore di fiducia (artt. 96, 100, 101 cpp)", "Rifiutato"],
                        ["2026/0099955", "24/09/2026 18:10", "", "PM: N2023/1096", "PROCURA DI ROMA", "", "M. B.",
                         "Memorie difensive (artt. 121, 367 cpp)", "Accolto"],
                        ["2025/0000001", "01/02/2025 10:00", "", "PM: N2024/9", "PROCURA DI PALMI", "", "X. Y.", "Memorie difensive (artt. 121, 367 cpp)", "Accolto"]])
        anteprima = client.post(f"{base}/import", headers=H, content_type="multipart/form-data",
                                data={"export": (io.BytesIO(export), "depositi.xlsx"), "anteprima": "1"}).get_json()
        assert anteprima["tipo"] == "depositi" and anteprima["pertinenti"] == 1 and anteprima["ignorate"] == 2
        assert anteprima["ufficioDiscordante"] == 1
        with app.app_context():
            gestore = app.extensions["core_runtime"]["get_fascicoli"]()
            documento_export = gestore.aggiungi_documento(fid, "Depositi da PDP.xlsx", TipoDocumento.ALLEGATO, export)
        domanda_export = f"Importa l’export PDP depositi del fascicolo ID {fid}; documento ID {documento_export.id}"
        proposta_export = lex(domanda_export)
        assert "Controlla l’anteprima" in proposta_export["answer"], proposta_export["answer"]
        scheda_export, *_ = proposta_export["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "Righe pertinenti", "value": "1"} in scheda_export["fields"]
        assert {"label": "Righe ignorate", "value": "2"} in scheda_export["fields"]
        assert client.get(base, headers=H).get_json()["depositi"][0]["stato"] == "ACCOLTO"
        conferma_export = scheda_export["actions"][0]["prompt"]
        assert "aggiornate 1" in lex(conferma_export)["answer"]
        assert "non è più disponibile" in lex(conferma_export)["answer"]
        depositi = client.get(base, headers=H).get_json()["depositi"]
        assert depositi[0]["stato"] == "RIGETTATO"

        giorno = (date.today() + timedelta(days=30)).strftime("%d/%m/%Y")
        udienze = f"Data e ora;Tipo ufficio;Aula;Luogo;Causale\n{giorno} 09:30;DIB;2;Palmi;Prima udienza\n01/01/2020 09:00;GIP;1;Palmi;Udienza preliminare\n"
        with app.app_context():
            gestore = app.extensions["core_runtime"]["get_fascicoli"]()
            documento_udienze = gestore.aggiungi_documento(fid, "Storico udienze.csv", TipoDocumento.ALLEGATO, udienze.encode())
        domanda_udienze = f"Importa l’export PDP udienze del fascicolo ID {fid}; documento ID {documento_udienze.id}"

        def proponi_udienze():
            esito = lex(domanda_udienze)
            assert "senza ufficio indicato" in esito["answer"]
            principale, *righe = esito["lex_unified_chat"]["renderer_blocks"]
            assert principale["actions"][0]["label"] == "Conferma che lo storico appartiene al fascicolo e importa"
            assert any(riga.get("title") == "Prima udienza" for riga in righe)
            return principale["actions"][0]["prompt"]

        conferma_udienze = proponi_udienze()
        assert not client.get(base, headers=H).get_json()["udienze"]
        esito_udienze = lex(conferma_udienze)["answer"]
        assert "importate 2" in esito_udienze and "aggiunte in agenda 1" in esito_udienze
        assert len(client.get(base, headers=H).get_json()["udienze"]) == 2
        elenco_udienze = lex(f"Mostra le udienze PDP del fascicolo ID {fid}")["lex_unified_chat"]["renderer_blocks"]
        schede_udienze = {voce["title"]: voce for voce in elenco_udienze if voce["type"] == "client_card"}
        assert set(schede_udienze) == {"Prima udienza", "Udienza preliminare"}
        assert {voce["label"]: voce["value"] for voce in schede_udienze["Prima udienza"]["fields"]}.items() >= {
            "Aula": "2", "Luogo": "Palmi",
        }.items()
        duplicato = lex(proponi_udienze())["answer"]
        assert "importate 0" in duplicato and "aggiunte in agenda 0" in duplicato

        domanda_registro = f"Registra il registro PDP tipo N 777/2026 ufficio PM del fascicolo ID {fid}; sede: Procura della Repubblica di Palmi"

        def proponi_registro():
            proposta = lex(domanda_registro)
            return proposta["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]

        prima, seconda = proponi_registro(), proponi_registro()
        assert "salvato in IUSENTRA" in lex(prima)["answer"]
        assert "sono cambiati" in lex(seconda)["answer"]
        assert "già registrato" in lex(domanda_registro)["answer"]
        registri = client.get(base, headers=H).get_json()["registri"]
        assert sum(voce["protocollo"] == "PM: N2026/777" for voce in registri) == 1

        from pct.soggetti import RuoloSoggetto, TipoSoggetto

        with app.app_context():
            anagrafiche = app.extensions["core_runtime"]["get_soggetti"]()
            persona = anagrafiche.crea(TipoSoggetto.PERSONA_FISICA, nome="Laura", cognome="Verdi")
            anagrafiche.aggiungi_parte(fid, persona.id, RuoloSoggetto.ASSISTITO)

        domanda_soggetto = f"Associa il soggetto PDP soggetto:{persona.id} come IND del fascicolo ID {fid}"

        def proponi_soggetto():
            proposta = lex(domanda_soggetto)
            return proposta["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]

        prima, seconda = proponi_soggetto(), proponi_soggetto()
        assert "associato al procedimento PDP" in lex(prima)["answer"]
        assert "già rappresentato" in lex(seconda)["answer"]
        associati = client.get(base, headers=H).get_json()["soggetti"]
        assert sum("Laura" in voce["nome"] and voce["ruolo"] == "IND" for voce in associati) == 1


def test_non_penale_e_permessi(tmp_path):
    app = _app(tmp_path)
    with app.app_context():
        gf = app.extensions["core_runtime"]["get_fascicoli"]()
        civile = gf.nuovo("Rossi c/ Verdi", TipoFascicolo.CIVILE, nome_cliente="Rossi")
    with app.test_client() as client:
        risposta = client.get(f"/api/v1/ui/penale/fascicoli/{civile.id}", headers=H)
        assert risposta.status_code == 400
        assert client.get("/api/v1/ui/penale/fascicoli/inesistente", headers=H).status_code == 404
        assert client.get(f"/api/v1/ui/penale/fascicoli/{civile.id}").status_code == 401


def test_pagina_pdp_e_centro_telematico_con_la_nuova_logica(tmp_path):
    app = _app(tmp_path)
    fid, nomina, verbale = _fascicolo(app)
    with app.test_client() as client:
        vuota = client.get("/api/v1/ui/penale/panoramica", headers=H).get_json()
        assert vuota["ok"] and vuota["totali"]["procedimenti"] == 1
        assert vuota["procedimenti"][0]["azione"]["codice"] in {"REGISTRO", "NOMINA"}
        base = f"/api/v1/ui/penale/fascicoli/{fid}"
        soggetto = client.get(base, headers=H).get_json()["soggetti"][0]["id"]
        client.post(f"{base}/depositi", headers=H, json={"atto": "P02", "ufficio": "PM-U", "soggetti": [soggetto],
                                                        "file": [{"documentoId": nomina, "ruolo": "principale"}]})
        dati = client.get("/api/v1/ui/penale/panoramica", headers=H).get_json()
        riga = dati["procedimenti"][0]
        assert riga["href"] == f"/fascicoli/{fid}#penale-pdp" and riga["protocollo"] == "PM: N2023/1096"
        assert riga["azione"]["codice"] == "COMPLETARE" and dati["totali"]["inPreparazione"] == 1
        assert any(v["inVigore"] for v in dati["calendario"]) and dati["link"]["pdp"].startswith("https://servizipst")

        telematico = client.get("/api/v1/ui/telematico", headers=H).get_json()
        canali = telematico.get("channels") or telematico.get("data", {}).get("channels")
        pdp = next(c for c in canali if c["id"] == "pdp")
        assert [m["label"] for m in pdp["metrics"]] == ["Procedimenti", "In attesa di esito", "Da fare"]
        assert pdp["metrics"][0]["value"] == 1 and pdp["quickActions"][0]["href"] == "/pdp"
        assert "acquisizione" not in pdp["importHref"]
        assert pdp["lastSyncAt"] == "" and "CNS/CIE" in pdp["environmentLabel"]


def test_accesso_agli_atti_in_react_usa_le_rotte_collaudate(tmp_path):
    from types import SimpleNamespace
    from urllib.parse import parse_qs, urlsplit
    from flask import g, request

    from lex.http_pdp_accesso import accesso_pdp_http_payload

    app = _app(tmp_path)

    @app.post("/api/v1/ui/test-lex-pdp-attivita")
    def lex_pdp():
        limitati = request.headers.get("X-Test-Limited-Visibility") == "1"
        g.utente_corrente = SimpleNamespace(id="qa", username="qa", ha_permesso=lambda p: not limitati or p == "fascicoli.leggi")
        return accesso_pdp_http_payload(request.get_json()["question"])

    fid, nomina, _verbale = _fascicolo(app)
    base = f"/api/v1/ui/penale/fascicoli/{fid}/accesso-atti"
    with app.test_client() as client:
        vuoto = client.get(base, headers=H).get_json()
        assert vuoto["ok"] and vuoto["casoId"] and vuoto["checklist"] and vuoto["richieste"] == []
        assert "percorso" not in str(vuoto["documentiFascicolo"])

        domanda_collega = f"Collega il documento ID {nomina} come Nomina all’accesso agli atti PDP del fascicolo ID {fid}"

        def proponi_collegamento():
            risposta = client.post("/api/v1/ui/test-lex-pdp-attivita", headers=H, json={"question": domanda_collega}).get_json()
            return risposta["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]

        prima, seconda = proponi_collegamento(), proponi_collegamento()
        assert "Documento collegato" in client.post(
            "/api/v1/ui/test-lex-pdp-attivita", headers=H, json={"question": prima},
        ).get_json()["answer"]
        assert "sono cambiati" in client.post(
            "/api/v1/ui/test-lex-pdp-attivita", headers=H, json={"question": seconda},
        ).get_json()["answer"]
        domanda_pdf = f"Genera la richiesta PDF di accesso agli atti PDP del fascicolo ID {fid}"

        def lex_pdf(question):
            return client.post("/api/v1/ui/test-lex-pdp-attivita", headers=H, json={"question": question}).get_json()

        prima = lex_pdf(domanda_pdf)["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]
        seconda = lex_pdf(domanda_pdf)["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]
        esito_pdf = lex_pdf(prima)
        assert "generata e salvata" in esito_pdf["answer"]
        scheda_pdf, = esito_pdf["lex_unified_chat"]["renderer_blocks"]
        documento_id = scheda_pdf["actions"][1]["href"].split("/")[-2]
        with app.app_context():
            from web.services.document_crypto import decrypt_doc

            gestore = app.extensions["core_runtime"]["get_fascicoli"]()
            percorso = gestore.percorso_documento_lettura(fid, documento_id)
            assert decrypt_doc(percorso.read_bytes()).startswith(b"%PDF")
        assert "sono cambiati" in lex_pdf(seconda)["answer"]
        cerca = client.post(f"{base}/cerca-pec", headers=H)
        assert cerca.status_code in {200, 400} and "message" in cerca.get_json() or cerca.get_json()["ok"]
        richiesta = client.post(f"{base}/richiesta", headers=H, data={
            "request_type": "access_to_case_file", "request_status": "submitted", "request_reference": "RIF-1",
            "download_available_until": "2026-10-01T18:00", "notes": "prova"})
        assert richiesta.get_json()["ok"], richiesta.get_json()
        pec = client.post(f"{base}/registra-pec", headers=H, data={
            "subject": "Accesso atti autorizzato", "body_text": "Password: Abc123XY", "extracted_password": "Abc123XY",
            "download_available_until": "2026-10-01T18:00"})
        assert pec.get_json()["ok"], pec.get_json()
        attivita = client.post(f"{base}/nuova-attivita", headers=H, data={
            "task_type": "download_case_file", "title": "Scarica il fascicolo", "priority": "high"})
        assert attivita.get_json()["ok"], attivita.get_json()

        stato = client.get(base, headers=H).get_json()
        assert any(r["statoEtichetta"] == "Depositata" and r["riferimento"] == "RIF-1" for r in stato["richieste"])
        assert any(d["ruolo"] == "Richiesta di accesso" for d in stato["documentiCollegati"])
        assert stato["pec"][0]["password"] == "Abc123XY" and stato["download"]["passwordDisponibile"]
        assert any(d["ruolo"] == "Nomina" for d in stato["documentiCollegati"])
        aperta = next(a for a in stato["attivita"] if a["titolo"] == "Scarica il fascicolo")
        fatto = client.post(f"{base}/completa-attivita", headers=H, data={"task_id": aperta["id"], "completion_note": "ok"})
        assert fatto.get_json()["ok"], fatto.get_json()
        assert not next(a for a in client.get(base, headers=H).get_json()["attivita"] if a["id"] == aperta["id"])["aperta"]

        def lex(question):
            return client.post("/api/v1/ui/test-lex-pdp-attivita", headers=H, json={"question": question}).get_json()

        def prepara(question):
            return lex(question)["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]

        domanda = f"Crea una nuova attività Verifica allegati priorità alta di accesso agli atti PDP del fascicolo ID {fid}"
        prima, seconda = prepara(domanda), prepara(domanda)
        assert "creata in IUSENTRA" in lex(prima)["answer"]
        assert "sono cambiati" in lex(seconda)["answer"]
        task = next(a for a in client.get(base, headers=H).get_json()["attivita"] if a["titolo"] == "Verifica allegati")
        completa = f"Completa l’attività ID {task['id']} di accesso agli atti PDP del fascicolo ID {fid}"
        prima, seconda = prepara(completa), prepara(completa)
        assert "Attività PDP completata" in lex(prima)["answer"]
        assert "è cambiata" in lex(seconda)["answer"]
        assert not next(a for a in client.get(base, headers=H).get_json()["attivita"] if a["id"] == task["id"])["aperta"]

        domanda_richiesta = (
            f"Registra la richiesta di accesso agli atti PDP tipo Copia di atti stato Depositata"
            f" riferimento RIF-QA-2 del fascicolo ID {fid}; note: Copia acquisita"
        )
        prima, seconda = prepara(domanda_richiesta), prepara(domanda_richiesta)
        assert not any(r["riferimento"] == "RIF-QA-2" for r in client.get(base, headers=H).get_json()["richieste"])
        assert "registrata in IUSENTRA" in lex(prima)["answer"]
        assert "è cambiato" in lex(seconda)["answer"]
        assert "già registrato" in lex(domanda_richiesta)["answer"]
        [nuova] = [r for r in client.get(base, headers=H).get_json()["richieste"] if r["riferimento"] == "RIF-QA-2"]
        assert nuova["statoEtichetta"] == "Depositata" and nuova["note"] == "Copia acquisita"

        ambito = f"di accesso agli atti PDP del fascicolo ID {fid}"

        def blocchi(payload):
            return payload["lex_unified_chat"]["renderer_blocks"]

        assert "Indica una sola richiesta" in lex(f"Mostra la richiesta ID sconosciuta {ambito}")["answer"]
        richiesta, _ = blocchi(lex(f"Mostra la richiesta riferimento RIF-QA-2 {ambito}"))
        assert {"label": "ID", "value": nuova["id"]} in richiesta["fields"]
        assert {"label": "Note", "value": "Copia acquisita"} in richiesta["fields"]
        *documenti, fonte = blocchi(lex(f"Mostra i documenti {ambito}"))
        assert any(azione["href"].endswith(f"/{nomina}/visualizza")
                   for riga in documenti for azione in riga.get("actions", []))
        assert fonte["items"][0]["href"] == f"/fascicoli/{fid}?pdp=accesso#penale-pdp"
        pec, _ = blocchi(lex(f"Mostra la PEC {ambito}"))
        assert pec["title"] == "Accesso atti autorizzato" and "Abc123XY" not in repr(pec)

        for domanda, risposta in ((f"Mostra la PEC {ambito}", "consultare la PEC"),
                                  (domanda_richiesta, "modificare l’accesso agli atti PDP")):
            negato = client.post("/api/v1/ui/test-lex-pdp-attivita", headers={**H, "X-Test-Limited-Visibility": "1"},
                                 json={"question": domanda}).get_json()
            assert risposta in negato["answer"] and "lex_unified_chat" not in negato
        importa = lex(f"Importa il pacchetto scaricato dal PDP nel fascicolo ID {fid}")
        scheda_importa, azioni_importa = blocchi(importa)
        assert any(campo["label"] == "Ufficio del fascicolo" for campo in scheda_importa["fields"])
        indirizzo = urlsplit(azioni_importa["items"][0]["href"])
        assert indirizzo.path == f"/fascicoli/{fid}" and indirizzo.fragment == "penale-pdp"
        assert set(parse_qs(indirizzo.query)) == {"pdp", "pdp_importa"}
        assert "Indica il tipo e lo stato" in lex(domanda_richiesta.replace("Copia di atti", "inesistente"))["answer"]
        assert "già collegato" in lex(domanda_collega)["answer"]
        assert "una sola attività aperta" in lex(completa)["answer"]
        *cronologia, _ = blocchi(lex(f"Mostra la cronologia {ambito}"))
        assert cronologia and all(voce["title"] for voce in cronologia)

        for numero in range(10):
            risposta = client.post(f"{base}/nuova-attivita", headers=H, data={
                "task_type": "download_case_file", "title": f"Verifica documento {numero}", "priority": "high",
            })
            assert risposta.get_json()["ok"]
        titolo_attivita = f"Mostra le attività {ambito}"
        prima = lex(titolo_attivita)
        assert "Pagina 1 di 2" in prima["answer"]
        avanti = next(azione["prompt"] for azione in blocchi(prima)[-1]["items"] if azione["label"] == "Pagina successiva")
        assert avanti.endswith(f"ID {fid} pagina 2")
        seconda = lex(avanti)
        assert "Pagina 2 di 2" in seconda["answer"]
        attivita_native = client.get(base, headers=H).get_json()["attivita"]
        titoli_lex = [voce["title"] for pagina in (prima, seconda) for voce in blocchi(pagina)[:-1]]
        assert titoli_lex == [voce["titolo"] for voce in attivita_native]
        indietro = next(azione["prompt"] for azione in blocchi(seconda)[-1]["items"] if azione["label"] == "Pagina precedente")
        assert blocchi(lex(indietro)) == blocchi(prima)
        assert "disponibile in 2 pagine" in lex(titolo_attivita + " pagina 3")["answer"]

        errata = client.post(f"{base}/sconosciuta", headers=H)
        assert errata.status_code == 400


def test_apertura_fascicolo_penale_imposta_il_procedimento_pdp(tmp_path):
    from pct.clienti import GestioneClienti, TipoCliente
    from tests.test_react_shell import _crea_operatore, _login

    app = _app(tmp_path)
    _crea_operatore(app)
    cliente = GestioneClienti(db_path=app.config["CLIENTI_DB"]).nuovo(
        TipoCliente.PERSONA_FISICA, nome="Luca", cognome="Bianchi", codice_fiscale="BNCLCU80A01H501U")
    with app.test_client() as client:
        _login(client)
        assert client.get("/api/v1/ui/penale/catalogo-apertura", headers=H).get_json()["uffici"]
        normale = client.post("/fascicoli/nuovo", data={
            "id_cliente": cliente.id, "titolo": "Stato c/ Bianchi", "tipo": TipoFascicolo.PENALE.value,
            "oggetto": "Difesa nel procedimento", "tribunale": "Tribunale di Palmi", "numero_rg": "1096", "anno_rg": "2023",
            "qualifica_giudiziale_titolare": "Parte civile",
            "pdp_ufficio": "PM-U", "pdp_registro": "N", "pdp_numero": "", "pdp_anno": "", "pdp_magistrato": "Dott.ssa Verdi",
            "pdp_ruolo": "IND", "pdp_altro_nome": "Anna Bianchi", "pdp_altro_ruolo": "OFF", "pdp_autorizzato": "1",
        }, follow_redirects=False)
        assert normale.status_code in {302, 303}
        fid = normale.headers["Location"].split("/fascicoli/", 1)[1].split("/", 1)[0].split("#")[0]
        quadro = client.get(f"/api/v1/ui/penale/fascicoli/{fid}", headers=H).get_json()
        assert quadro["procedimento"]["ufficio"] == "PM-U" and quadro["procedimento"]["autorizzato"] is True
        assert [r["protocollo"] for r in quadro["registri"]] == ["PM: N2023/1096"] and quadro["registri"][0]["magistrato"] == "Dott.ssa Verdi"
        assert sorted((s["nome"], s["ruolo"]) for s in quadro["soggetti"]) == [("Anna Bianchi", "OFF"), ("Bianchi Luca", "IND")]

        veloce = client.post("/fascicoli/nuovo", data={
            "id_cliente": cliente.id, "titolo": "Veloce penale", "tipo": TipoFascicolo.PENALE.value, "oggetto": "Nomina",
            "tribunale": "Procura della Repubblica presso il Tribunale di Palmi",
            "fascicolo_veloce": "1", "pdp_ufficio": "PM-U", "pdp_numero": "55", "pdp_anno": "2026", "pdp_ruolo": "IND",
        }, follow_redirects=False)
        assert veloce.status_code in {302, 303}, veloce.get_data(as_text=True)[:300]
        assert veloce.headers["Location"].endswith("#penale-pdp")

        civile = client.post("/fascicoli/nuovo", data={
            "id_cliente": cliente.id, "titolo": "Civile", "tipo": TipoFascicolo.CIVILE.value, "oggetto": "x",
            "tribunale": "Tribunale di Milano", "pdp_ufficio": "PM-U"}, follow_redirects=False)
        assert civile.status_code in {302, 303} and "#penale-pdp" not in civile.headers["Location"]

def test_import_pdp_conserva_documenti_omonimi_e_non_duplica_il_pacchetto(tmp_path):
    app = _app(tmp_path)
    fid, _nomina, _verbale = _fascicolo(app)
    base = f"/api/v1/ui/penale/fascicoli/{fid}/accesso-atti"
    pacchetto = io.BytesIO()
    with ZipFile(pacchetto, "w") as archivio:
        archivio.writestr("primo/Verbale.pdf", pdf_testo("Primo verbale"))
        archivio.writestr("secondo/Verbale.pdf", pdf_testo("Secondo verbale"))
    with app.test_client() as client:
        for _ in range(2):
            risposta = client.post(f"{base}/importa-scaricato", headers=H,
                                  data={"files": (io.BytesIO(pacchetto.getvalue()), "pacchetto.zip")})
            assert risposta.status_code == 200 and risposta.get_json()["ok"], risposta.get_json()
            documenti = client.get(base, headers=H).get_json()["documentiCollegati"]
            assert len(documenti) == 2
            assert len({d["documentoId"] for d in documenti if d["documentoId"]}) == 2


def test_lex_prepara_deposito_pdp_con_abilitante(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from flask import g, request

    from lex.http_depositi_portale import depositi_portale_http_payload
    from web.services import penale_pdp_depositi

    app = _app(tmp_path)

    @app.post("/api/v1/ui/test-lex-pdp-abilitante")
    def lex_pdp():
        g.utente_corrente = SimpleNamespace(id="qa", username="qa", ha_permesso=lambda _: True)
        return depositi_portale_http_payload(request.get_json()["question"])

    fid, nomina, verbale = _fascicolo(app)
    base = f"/api/v1/ui/penale/fascicoli/{fid}"
    with app.app_context():
        gestore = app.extensions["core_runtime"]["get_fascicoli"]()
        allegati = [
            gestore.aggiungi_documento(fid, nome, TipoDocumento.ALLEGATO, pdf_testo(nome))
            for nome in ("Memoria.pdf", "Ricevuta.pdf")
        ]
    richiesta_base = f"Prepara il deposito PDP atto P02 con il documento ID {nomina} del fascicolo ID {fid}; abilitante ID {verbale}"
    richiesta = richiesta_base + "; allegati ID " + ", ".join(doc.id for doc in allegati)
    with app.test_client() as client:
        assert client.get(base, headers=H).get_json()["soggetti"]
        def lex(question):
            return client.post("/api/v1/ui/test-lex-pdp-abilitante", headers=H, json={"question": question}).get_json()

        assert "documento abilitante distinto" in lex(richiesta.replace(verbale, nomina))["answer"]
        for identificativi in ("inesistente", verbale, f"{allegati[0].id}, {allegati[0].id}"):
            assert "Indica allegati distinti" in lex(richiesta_base + "; allegati ID " + identificativi)["answer"]

        def proponi():
            scheda = lex(richiesta)["lex_unified_chat"]["renderer_blocks"][0]
            assert any(campo["label"] == "Documento abilitante" for campo in scheda["fields"])
            assert [campo["value"] for campo in scheda["fields"] if campo["label"] == "Allegato"] == [doc.nome for doc in allegati]
            return scheda["actions"][0]["prompt"]

        conferma = proponi()
        leggi = penale_pdp_depositi._leggi

        def alterato(fid, documento):
            nome, contenuto = leggi(fid, documento)
            return nome, contenuto + b"\n% cambia\n" if documento == alterato_id else contenuto

        for alterato_id in (verbale, allegati[1].id):
            with monkeypatch.context() as modificato:
                modificato.setattr(penale_pdp_depositi, "_leggi", alterato)
                assert "Un documento del deposito è cambiato" in lex(conferma)["answer"]
            conferma = proponi()
        assert not client.get(base, headers=H).get_json()["depositi"]
        assert "salvata in IUSENTRA" in lex(conferma)["answer"]
        assert "non è più disponibile" in lex(conferma)["answer"]
        [pronto] = client.get(base, headers=H).get_json()["depositi"]
        assert pronto["stato"] == "PRONTO"
        assert {(voce["documentoId"], voce["ruolo"]) for voce in pronto["file"]} == {
            (nomina, "principale"), (verbale, "abilitante"), *((doc.id, "allegato") for doc in allegati),
        }


def test_lex_pagina_i_procedimenti_pdp_con_filtri_e_ordine_nativi(tmp_path):
    app = _app(tmp_path)
    with app.app_context():
        fascicoli = app.extensions["core_runtime"]["get_fascicoli"]()
        titoli = [f"Collaudo penale {numero:02}" for numero in range(10)]
        for titolo in titoli:
            fascicoli.nuovo(titolo, TipoFascicolo.PENALE, tribunale="Tribunale di Palmi")
        fascicoli.nuovo("Altro procedimento penale", TipoFascicolo.PENALE)
        fascicoli.nuovo("Collaudo civile escluso", TipoFascicolo.CIVILE)

    with app.test_client() as client:
        client.post("/login", data={"username": "admin", "password": "admin"})

        def chat(domanda):
            response = client.post("/api/assistente/context", json={"question": domanda})
            assert response.status_code == 200
            return response.get_json()

        nativo = client.get("/api/v1/ui/penale/panoramica", headers=H).get_json()
        assert nativo["totali"]["procedimenti"] == 11
        selezione = [voce for voce in nativo["procedimenti"] if voce["titolo"] in titoli]
        domanda = 'Mostra i procedimenti PDP dello studio non autorizzati cerca "Collaudo penale"'
        prima = chat(domanda)
        assert prima["query_type"] == "panoramica_pdp" and "Pagina 1 di 2" in prima["answer"]
        riepilogo, *schede_prima = prima["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "Procedimenti visibili", "value": "11"} in riepilogo["fields"]
        assert {"label": "Procedimenti nel filtro", "value": "10"} in riepilogo["fields"]
        avanti = riepilogo["actions"][-1]
        assert avanti["label"] == "Pagina successiva" and avanti["prompt"] == domanda + " pagina 2"

        seconda = chat(avanti["prompt"])
        assert "Pagina 2 di 2" in seconda["answer"]
        riepilogo, *schede_seconda = seconda["lex_unified_chat"]["renderer_blocks"]
        indietro = riepilogo["actions"][-1]
        assert indietro["label"] == "Pagina precedente" and indietro["prompt"] == domanda + " pagina 1"
        schede = [*schede_prima, *schede_seconda]
        assert [scheda["title"] for scheda in schede] == [voce["titolo"] for voce in selezione]
        assert [[azione["href"] for azione in scheda["actions"]] for scheda in schede] == [
            [voce["href"], voce["accessoAttiHref"]] for voce in selezione
        ]
        assert "disponibile in 2 pagine" in chat(domanda + " pagina 3")["answer"]
        assert "Nessun procedimento PDP" in chat("Mostra i procedimenti PDP in attesa di esito")["answer"]
        da_fare = chat("Mostra i procedimenti PDP dello studio da fare cerca inesistente")
        assert "Nessun procedimento PDP" in da_fare["answer"]
