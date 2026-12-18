"""Guardrail del completamento SQL collettivo, senza dati degli studi."""

import json
from datetime import date
from types import SimpleNamespace

import pytest
from flask import Flask, g

from pct.controllo_studio.completamento import completa_scadute
from pct.storage import StudioDB
from web.bootstrap.controllo_studio_routes import register_controllo_studio_routes


@pytest.fixture
def db(tmp_path):
    database = StudioDB(str(tmp_path / "studio.db"))
    yield database
    database.chiudi()


def inserisci(db, sid, giorno="2026-09-01", stato="APERTO"):
    payload = {"id": sid, "titolo": "Prova controllata", "data_scadenza": giorno, "stato": stato,
               "tipo": "ADEMPIMENTO", "note": "Nota originale", "metadato_origine": {"conservare": True}}
    db.conn.execute("INSERT INTO scadenze (id,tipo,titolo,data_scadenza,stato,note,dati_json) VALUES (?,?,?,?,?,?,?)",
                    (sid, "ADEMPIMENTO", payload["titolo"], giorno, stato, payload["note"], json.dumps(payload)))
    db.conn.execute("COMMIT")


def test_completa_1222_in_una_transazione_preservando_futuro_metadata_e_mirror(db, tmp_path):
    ids = [f"prova-{n}" for n in range(1222)]
    def aggiungi(conn, sid):
        payload = {"id": sid, "tipo": "ADEMPIMENTO", "titolo": "Prova", "metadato_origine": "conservare"}
        conn.execute("INSERT INTO scadenze (id,tipo,titolo,data_scadenza,stato,note,dati_json) VALUES (?,?,?,?,?,?,?)",
                     (sid, "ADEMPIMENTO", "Prova", "2026-09-01", "APERTO", "Nota", json.dumps(payload)))
    db.salva_tabella("scadenze", ids, aggiungi)
    inserisci(db, "futura", "2026-10-01")
    mirror = tmp_path / "scadenze.json"
    risultato = completa_scadute(db, mirror, ids + [ids[0]], oggi=date(2026, 9, 30), attore="operatore-prova")
    assert len(risultato["completate"]) == 1222
    assert risultato["mirror_allineato"]
    assert db.conn.execute("SELECT stato FROM scadenze WHERE id = ?", ("futura",)).fetchone()["stato"] == "APERTO"
    riga = dict(db.conn.execute("SELECT * FROM scadenze WHERE id = ?", (ids[-1],)).fetchone())
    assert riga["stato"] == "COMPLETATO"
    assert "operatore-prova" in riga["note"]
    # Ora italiana: +01:00 in inverno, +02:00 in estate (la data di oggi decide quale).
    assert riga["completata_il"][-6:] in {"+01:00", "+02:00"}
    assert json.loads(riga["dati_json"])["metadato_origine"] == "conservare"
    assert json.loads(mirror.read_text(encoding="utf-8"))[ids[-1]]["stato"] == "COMPLETATO"
    ripetuta = completa_scadute(db, mirror, ids, oggi=date(2026, 9, 30))
    assert ripetuta["completate"] == [] and ripetuta["gia_completate"] == 1222
    assert dict(db.conn.execute("SELECT * FROM scadenze WHERE id = ?", (ids[-1],)).fetchone()) == riga


@pytest.mark.parametrize("altro,giorno,stato", [("inesistente", None, None), ("oggi", "2026-09-30", "APERTO"),
                                              ("futuro", "2026-10-01", "APERTO"), ("bozza", "2026-09-01", "BOZZA")])
def test_selezione_obsoleta_non_completa_neppure_la_prima_scadenza(db, tmp_path, altro, giorno, stato):
    inserisci(db, "scaduta")
    if giorno:
        inserisci(db, altro, giorno, stato)
    with pytest.raises(ValueError):
        completa_scadute(db, tmp_path / "scadenze.json", ["scaduta", altro], oggi=date(2026, 9, 30))
    assert db.conn.execute("SELECT stato FROM scadenze WHERE id = ?", ("scaduta",)).fetchone()["stato"] == "APERTO"


def test_id_di_un_altro_tenant_non_viene_trovato(db, tmp_path):
    altra = StudioDB(str(tmp_path / "altro-studio.db"))
    try:
        inserisci(altra, "altro-tenant")
        with pytest.raises(ValueError):
            completa_scadute(db, tmp_path / "scadenze.json", ["altro-tenant"])
        assert altra.conn.execute("SELECT stato FROM scadenze").fetchone()["stato"] == "APERTO"
    finally:
        altra.chiudi()


def test_endpoint_richiede_permesso_e_conferma_e_registra_intero_insieme(monkeypatch, db, tmp_path):
    import web.helpers as helpers
    monkeypatch.setattr(helpers, "_studio_db", lambda _: db)
    monkeypatch.setattr(helpers, "_cfg", lambda _: str(tmp_path / "scadenze.json"))
    audit = []
    app = Flask(__name__)
    register_controllo_studio_routes(app, {"audit": lambda *args, **kwargs: audit.append((args, kwargs))})
    permesso = False
    @app.before_request
    def utente():
        g.utente_corrente = SimpleNamespace(username="prova", ha_permesso=lambda _: permesso)
    inserisci(db, "scaduta", "2020-01-01")
    inserisci(db, "udienza", "2020-01-01")
    db.conn.execute("UPDATE scadenze SET tipo = 'UDIENZA' WHERE id = 'udienza'")
    db.conn.execute("COMMIT")
    client = app.test_client()
    endpoint = "/api/v1/ui/controllo-studio/scadenze/completa-scadute"
    assert client.post(endpoint, json={"ids": ["scaduta"], "conferma_adempimento": True}).status_code == 403
    permesso = True
    assert client.post(endpoint, json={"ids": ["scaduta"]}).status_code == 400
    assert client.post(endpoint, json={"ids": ["scaduta", "udienza"], "conferma_adempimento": True}).status_code == 409
    assert {riga["stato"] for riga in db.conn.execute("SELECT stato FROM scadenze")} == {"APERTO"}
    assert client.post(endpoint, json={"ids": ["scaduta"], "conferma_adempimento": True}).json["ok"]
    assert json.loads(audit[0][1]["dettagli"])["ids"] == ["scaduta"]


def test_lex_completa_solo_le_scadute_selezionate_dopo_conferma(monkeypatch, db, tmp_path):
    from lex.http_completa_scadenze import completa_scadenze_http_payload
    from lex.http_priorita_studio import priorita_studio_http_payload
    from pct.controllo_studio.voce import Voce
    from web.services import controllo_studio_runtime
    from pct.scadenziario import GestioneScadenziario
    from web import helpers
    from web.services import registro_letture_runtime

    mirror = str(tmp_path / "scadenze.json")
    monkeypatch.setattr(helpers, "_studio_db", lambda _: db)
    monkeypatch.setattr(helpers, "_cfg", lambda _: mirror)
    monkeypatch.setattr(helpers, "get_scadenziario", lambda: GestioneScadenziario(mirror, studio_db=db))
    monkeypatch.setattr(registro_letture_runtime, "percorso_registro", lambda: str(tmp_path / "letture.json"))
    for sid, giorno in (("prima", "2020-01-01"), ("seconda", "2020-01-02"),
                        ("non-selezionata", "2020-01-03"), ("futura", "2099-01-01")):
        inserisci(db, sid, giorno)
    ulteriori = [f"riga-{n}" for n in range(8)]
    for sid in ulteriori:
        inserisci(db, sid, "2020-01-03")
    selezionate = ["prima", "seconda", *ulteriori]
    quadro = {"voci": [
        Voce(f"scadenza-{sid}", "scadenze", "Gruppo " + sid, fascia="scaduto").to_dict()
        for sid in selezionate
    ] + [Voce("scadenza-non-selezionata", "scadenze", "Altra pratica", fascia="scaduto").to_dict()]}
    monkeypatch.setattr(controllo_studio_runtime, "costruisci_per_richiesta", lambda **_: quadro)
    app = Flask(__name__)
    app.secret_key = "solo test"
    audit = []
    app.extensions["core_runtime"] = {"audit": lambda *args, **kwargs: audit.append((args, kwargs)),
                                      "sync_pubblica": lambda *args: None}
    with app.test_request_context():
        g.utente_corrente = SimpleNamespace(id="test", username="operatore", ha_permesso=lambda _: True)
        errata = completa_scadenze_http_payload("Completa le scadenze scadute id prima, futura")
        assert "non è ancora scaduta" in errata["answer"]
        lista = priorita_studio_http_payload("Mostra le priorità dello studio per scadenze scadute cerca Gruppo pagina 2")
        azioni = lista["lex_unified_chat"]["renderer_blocks"][-1]["items"]
        comando = next(azione["prompt"] for azione in azioni if "tutte le scadenze scadute" in azione["label"])
        assert "pagina 2" not in comando
        proposta = priorita_studio_http_payload(comando)
        assert not audit
        assert "Verifica le 10 scadenze" in proposta["answer"]
        azione = proposta["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]
        assert azione["requires_confirmation"]
        esito = completa_scadenze_http_payload(azione["prompt"])
        assert "10 scadenze segnate come completate" in esito["answer"]
        ripetuta = completa_scadenze_http_payload(azione["prompt"])
        assert "conferma non è più valida" in ripetuta["answer"]
        assert "2 a 50 ID distinti" in completa_scadenze_http_payload(
            "Completa le scadenze ID futura, futura"
        )["answer"]
        assert "nota di adempimento" in completa_scadenze_http_payload(
            "Completa le scadenze scadute ID non-selezionata; nota Verifica"
        )["answer"]
        assert completa_scadenze_http_payload("Mostra le scadenze") is None
        assert "separati da virgola" in completa_scadenze_http_payload(
            "Completa le scadenze ???"
        )["answer"]
        g.utente_corrente.ha_permesso = lambda p: p != "scadenziario.scrivi"
        assert "non consente di completare" in completa_scadenze_http_payload(
            "Completa le scadenze ID non-selezionata, futura"
        )["answer"]
        g.utente_corrente.ha_permesso = lambda _: True
        assert "non è disponibile" in completa_scadenze_http_payload(
            "Completa le scadenze ID non-selezionata, assente"
        )["answer"]
        assert "già chiusa" in completa_scadenze_http_payload(
            "Completa le scadenze ID non-selezionata, prima"
        )["answer"]
        obsoleta = completa_scadenze_http_payload("Completa le scadenze ID non-selezionata, futura")
        comando_obsoleto = obsoleta["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]["prompt"]
        g.utente_corrente.id = "altro-operatore"
        assert "conferma non è più valida" in completa_scadenze_http_payload(comando_obsoleto)["answer"]
        g.utente_corrente.id = "test"
        db.conn.execute(
            "UPDATE scadenze SET data_scadenza = ?, dati_json = json_set(dati_json, '$.data_scadenza', ?) "
            "WHERE id = 'futura'",
            ("2099-01-02", "2099-01-02"),
        )
        db.conn.execute("COMMIT")
        assert "La selezione è cambiata" in completa_scadenze_http_payload(comando_obsoleto)["answer"]
        generica = completa_scadenze_http_payload(
            "Completa le scadenze ID non-selezionata, futura; nota Verifica conclusa"
        )
        assert "Nota da aggiungere a tutte: Verifica conclusa" in generica["answer"]
        comando_generico = generica["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]["prompt"]
        stati_prima = dict(db.conn.execute(
            "SELECT id, stato FROM scadenze WHERE id IN ('non-selezionata', 'futura')"
        ).fetchall())
        assert stati_prima == {"non-selezionata": "APERTO", "futura": "APERTO"}
        assert "2 scadenze segnate come completate" in completa_scadenze_http_payload(comando_generico)["answer"]
    righe = {riga["id"]: dict(riga) for riga in db.conn.execute("SELECT id, stato, note FROM scadenze")}
    assert {sid: riga["stato"] for sid, riga in righe.items()} == {
        **dict.fromkeys([*selezionate, "non-selezionata", "futura"], "COMPLETATO"),
    }
    assert "Adempimento confermato" in righe["prima"]["note"]
    assert audit[0][0][0] == "scadenze.completamento_collettivo"
    assert [voce[0][:3] for voce in audit[1:]] == [
        ("scadenziario.completa", "scadenza", "non-selezionata"),
        ("scadenziario.completa", "scadenza", "futura"),
    ]
    assert all("Verifica conclusa" in righe[sid]["note"] for sid in ("non-selezionata", "futura"))



def test_lex_completamento_selezione_verifica_lo_stesso_rg_nell_ufficio_richiesto(db, monkeypatch, tmp_path):
    from lex.http_completa_scadenze import completa_scadenze_http_payload as lex
    from pct.fascicoli import GestioneFascicoli, TipoFascicolo
    from pct.scadenziario import GestioneScadenziario

    fascicoli = GestioneFascicoli(str(tmp_path / "fascicoli.json"), studio_db=db)
    roma = fascicoli.nuovo("Pratica civile", TipoFascicolo.CIVILE, numero_rg="42", anno_rg=2026, tribunale="Tribunale di Roma")
    milano = fascicoli.nuovo("Pratica civile", TipoFascicolo.CIVILE, numero_rg="42", anno_rg=2026, tribunale="Tribunale di Milano")
    mirror = str(tmp_path / "scadenze.json")
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: fascicoli)
    monkeypatch.setattr("web.helpers.get_scadenziario", lambda: GestioneScadenziario(mirror, studio_db=db))
    monkeypatch.setattr("web.services.registro_letture_runtime.percorso_registro", lambda: str(tmp_path / "letture.json"))
    for sid, pratica in (("roma-1", roma), ("roma-2", roma), ("milano-1", milano)):
        inserisci(db, sid, "2020-01-01")
        db.conn.execute(
            "UPDATE scadenze SET id_fascicolo = ?, dati_json = json_set(dati_json, '$.id_fascicolo', ?) WHERE id = ?",
            (pratica.id, pratica.id, sid),
        )
        db.conn.execute("COMMIT")

    app = Flask(__name__)
    app.secret_key = "solo test"
    app.extensions["core_runtime"] = {"audit": lambda *args, **kwargs: None, "sync_pubblica": lambda *args: None}
    with app.test_request_context():
        def stati():
            return dict(db.conn.execute("SELECT id, stato FROM scadenze").fetchall())

        g.utente_corrente = SimpleNamespace(id="test", username="operatore", ha_permesso=lambda _: True)
        domanda = "Completa le scadenze ID roma-1, roma-2 del fascicolo RG 42/2026"
        assert "un solo fascicolo visibile" in lex(domanda)["answer"]
        assert "non è disponibile" in lex(domanda + " presso il Tribunale di Milano")["answer"]
        assert "non è disponibile" in lex(domanda.replace("roma-2", "milano-1") + " presso il Tribunale di Roma")["answer"]
        g.utente_corrente.ha_permesso = lambda scope: scope != "fascicoli.leggi"
        assert "non consente di consultare il fascicolo" in lex(domanda)["answer"]
        g.utente_corrente.ha_permesso = lambda _: True
        assert stati() == {"roma-1": "APERTO", "roma-2": "APERTO", "milano-1": "APERTO"}

        proposta = lex(domanda + " presso il Tribunale di Roma")["lex_unified_chat"]["renderer_blocks"]
        assert all({"label": "Ufficio giudiziario", "value": "Tribunale di Roma"} in scheda["fields"] for scheda in proposta[:-1])
        assert all({"label": "R.G.", "value": roma.rg_completo} in scheda["fields"] for scheda in proposta[:-1])
        assert "2 scadenze segnate come completate" in lex(proposta[-1]["items"][0]["prompt"])["answer"]
        assert stati() == {"roma-1": "COMPLETATO", "roma-2": "COMPLETATO", "milano-1": "APERTO"}


def test_lex_priorita_conserva_filtri_ordine_e_fonte(monkeypatch, db, tmp_path):
    from urllib.parse import parse_qs, urlsplit

    from lex.http_priorita_studio import priorita_studio_http_payload
    from pct.controllo_studio.voce import Voce
    from pct.scadenziario import GestioneScadenziario

    for identificativo in ("a", "b", "c", "fuori", "stato", "collegata"):
        inserisci(db, identificativo)
    archivio = GestioneScadenziario(str(tmp_path / "scadenze.json"), studio_db=db)
    monkeypatch.setattr("web.helpers.get_scadenziario", lambda: archivio)
    carica_scadenza = archivio.get
    esito_udienza = SimpleNamespace(id_appuntamento="A1", id_fascicolo="F1")
    monkeypatch.setattr(archivio, "get", lambda sid: esito_udienza if sid == "esito" else carica_scadenza(sid))
    preparazione = SimpleNamespace(id="P1", id_appuntamento="A1", id_fascicolo="F1", stato="attivo")
    monkeypatch.setattr("web.helpers.get_wizard_pro", lambda: SimpleNamespace(lista=lambda: [preparazione]))
    fascicolo = SimpleNamespace(id="F1", id_cliente="", titolo="Fascicolo collaudo")
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: SimpleNamespace(
        get={"F1": fascicolo}.get,
        tutti=lambda **_: [fascicolo],
    ))
    voci = [
        Voce("scadenza-a", "scadenze", "Zeta", data="2026-09-11", data_riferimento="2026-09-27",
             gravita="alta", etichetta="Da eseguire", fascia="scaduto"),
        Voce("scadenza-b", "scadenze", "Alfa", data="2026-09-13", data_riferimento="2026-09-23",
             gravita="alta", etichetta="Da eseguire", fascia="scaduto"),
        Voce("scadenza-c", "scadenze", "Normale", data_riferimento="2026-09-26",
             etichetta="Da eseguire", fascia="scaduto"),
        Voce("scadenza-fuori", "scadenze", "Prima dell’intervallo", data_riferimento="2026-09-12",
             gravita="alta", etichetta="Da eseguire", fascia="scaduto"),
        Voce("scadenza-stato", "scadenze", "Altro stato", data_riferimento="2026-09-24",
             gravita="alta", etichetta="Da verificare", fascia="scaduto"),
        Voce("scadenza-collegata", "scadenze", "Collegata", data_riferimento="2026-09-24",
             gravita="alta", etichetta="Da eseguire", fascia="scaduto", fascicolo={"id": "F1"}),
        Voce("scadenza-esito", "scadenze", "Esito dell’udienza", fascia="esito_udienza", fascicolo={"id": "F1"}),
    ]
    quadro = {"voci": [v.to_dict() for v in voci], "fonti_non_disponibili": ["Agenda"]}
    monkeypatch.setattr("web.services.controllo_studio_runtime.costruisci_per_richiesta", lambda **_: quadro)
    base = "Mostra le priorità dello studio per scadenze scadute"
    filtri = "; priorità alta; stato Da eseguire; data fonte; dal 2026-09-20; al 2026-09-30; senza fascicolo"
    with Flask(__name__).test_request_context():
        assert "non consente di consultare" in priorita_studio_http_payload(base)["answer"]
        permessi = {"scadenziario.leggi", "scadenziario.scrivi"}
        g.utente_corrente = SimpleNamespace(ha_permesso=permessi.__contains__)
        nel_fascicolo = base + " del fascicolo ID F1"
        assert "non consente di consultare il fascicolo" in priorita_studio_http_payload(nel_fascicolo)["answer"]
        assert "Scegli un fascicolo oppure" in priorita_studio_http_payload(nel_fascicolo + "; senza fascicolo")["answer"]
        permessi.add("fascicoli.leggi")
        assert "Indica un solo fascicolo visibile" in priorita_studio_http_payload(base + " del fascicolo ID F2")["answer"]
        collegata = priorita_studio_http_payload(nel_fascicolo)
        assert [b["title"] for b in collegata["lex_unified_chat"]["renderer_blocks"] if b["type"] == "client_card"] == ["Collegata"]
        risultato = priorita_studio_http_payload(base + filtri + "; ordina recenti")
        assert "Fonti non disponibili: Agenda." in risultato["answer"]
        blocchi = risultato["lex_unified_chat"]["renderer_blocks"]
        assert [b["title"] for b in blocchi if b["type"] == "client_card"] == ["Zeta", "Alfa"]
        fonte = parse_qs(urlsplit(blocchi[-1]["items"][0]["href"]).query)
        assert fonte == {
            "area": ["scadenze"], "periodo": ["scaduto"], "priorita": ["alta"], "stato": ["Da eseguire"],
            "data": ["fonte"], "da": ["2026-09-20"], "a": ["2026-09-30"],
            "fascicolo": ["non_collegato"], "ordine": ["recenti"],
        }

        risultato = priorita_studio_http_payload(base + filtri + "; ordina titolo")
        assert [b["title"] for b in risultato["lex_unified_chat"]["renderer_blocks"] if b["type"] == "client_card"] == [
            "Alfa", "Zeta",
        ]
        dettaglio = priorita_studio_http_payload("Mostra la priorità ID scadenza-a")
        assert "priorità selezionata" in dettaglio["answer"]
        assert dettaglio["lex_unified_chat"]["renderer_blocks"][1]["items"] == [
            {"label": "Verifica il completamento", "prompt": "Completa la scadenza id a"},
        ]
        permessi.add("agenda.leggi")
        udienza = priorita_studio_http_payload("Mostra la priorità ID scadenza-esito")
        assert udienza["lex_unified_chat"]["renderer_blocks"][1]["items"] == [
            {"label": "Consulta l’esito dell’udienza", "prompt": "Mostra esito udienza ID P1 del fascicolo ID F1"},
        ]
        for filtri_errati, messaggio in [
            ("; dal errata", "formato AAAA-MM-GG"),
            ("; dal 2026-10-01; al 2026-09-01", "data iniziale"),
            ("; priorità alta; priorità normale", "una sola volta"),
            ("; priorità inesistente", "Valori disponibili"),
        ]:
            assert messaggio in priorita_studio_http_payload(base + filtri_errati)["answer"]


def test_lex_priorita_marca_le_pec_nella_casella_primaria(monkeypatch, db, tmp_path):
    from lex.http_priorita_studio import priorita_studio_http_payload
    from pct.controllo_studio.voce import Voce
    from pct.email_mailbox_repository import EmailMailboxRepository
    from pct.email_sql_client import GestioneEmailSQL

    path = tmp_path / "email" / "casella.json"
    archivio = EmailMailboxRepository(db, "studio", "pec", path)
    archivio.ensure_schema()
    archivio.initialize({
        chiave: {"id": chiave, "cartella": "INBOX", "stato": "NON_LETTA", "letta_il": ""}
        for chiave in ("prima", "seconda", "fuori")
    }, source_of_truth="sqlite")
    gestore = GestioneEmailSQL(str(path), studio_db=db, tenant_key="studio", mailbox_kind="pec", tenant_root=tmp_path)
    monkeypatch.setattr("web.helpers.get_email_pec", lambda: gestore)
    quadro = {"voci": [
        Voce(f"pec-{chiave}", "comunicazioni", chiave,
             fascia="da_leggere" if chiave != "fuori" else "").to_dict()
        for chiave in ("prima", "seconda", "fuori")
    ]}
    monkeypatch.setattr("web.services.controllo_studio_runtime.costruisci_per_richiesta", lambda **_: quadro)

    app = Flask(__name__)
    audit = []
    app.extensions["core_runtime"] = {"audit": lambda *args, **kwargs: audit.append(args)}
    with app.test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda p: p == "agenda.leggi")
        assert "non consente di segnare" in priorita_studio_http_payload(
            "Segna lette le priorità PEC id pec-prima, pec-seconda"
        )["answer"]
        g.utente_corrente.ha_permesso = lambda p: p == "messaggi.leggi"
        assert "una sola volta" in priorita_studio_http_payload("Segna lette le priorità PEC id pec-prima, pec-prima")["answer"]
        assert "separati da virgole" in priorita_studio_http_payload("Segna lette le priorità PEC id pec-prima, seconda")["answer"]
        assert "non sono più visibili" in priorita_studio_http_payload("Segna lette le priorità PEC id pec-prima, pec-assente")["answer"]
        assert all(r["stato"] == "NON_LETTA" for r in archivio.load().values())

        lista = priorita_studio_http_payload("Mostra le priorità dello studio per comunicazioni da leggere")
        azioni = lista["lex_unified_chat"]["renderer_blocks"][-1]["items"]
        pagina = next(a["prompt"] for a in azioni if "questa pagina" in a["label"])
        assert "2 comunicazioni segnate come lette" in priorita_studio_http_payload(pagina)["answer"]
        assert {k: r["stato"] for k, r in archivio.load().items()} == {
            "prima": "LETTA", "seconda": "LETTA", "fuori": "NON_LETTA",
        }

        dettaglio = priorita_studio_http_payload("Mostra la priorità id pec-fuori")
        singola = dettaglio["lex_unified_chat"]["renderer_blocks"][1]["items"][0]["prompt"]
        assert "PEC segnata come letta" in priorita_studio_http_payload(singola)["answer"]
        assert archivio.load()["fuori"]["stato"] == "LETTA"
        assert [evento[0] for evento in audit] == ["controllo_studio.pec_lette", "pec.letta"]


def test_scadenza_storica_ha_revisione_stabile_senza_inventare_creata_il(monkeypatch):
    from datetime import datetime, timedelta

    import pct.scadenziario as scadenziario
    from web.services.scadenza_data_manuale import revisione_scadenza

    orologio = [datetime(2026, 12, 9, 12, 0, 0)]
    monkeypatch.setattr(scadenziario, "_adesso_roma", lambda: orologio[0])
    payload = {"id": "storica", "data_scadenza": "2020-01-01", "stato": "APERTO"}
    prima = scadenziario.Scadenza.from_dict(payload)
    orologio[0] += timedelta(seconds=2)
    seconda = scadenziario.Scadenza.from_dict(payload)

    assert prima.creata_il == seconda.creata_il == ""
    assert revisione_scadenza(prima) == revisione_scadenza(seconda)
    assert "creata_il" not in payload
    for registrata in ("", None, "2024-07-03T09:12:00+02:00"):
        storica = scadenziario.Scadenza.from_dict({**payload, "creata_il": registrata})
        assert storica.creata_il == registrata
    nuova = scadenziario.Scadenza(id="nuova")
    assert nuova.creata_il == "2026-12-09T12:00:02"


def test_lex_conferma_sql_stabile_quando_cambia_il_secondo(monkeypatch, db, tmp_path):
    from datetime import datetime, timedelta

    import pct.scadenziario as scadenziario
    from lex.http_completa_scadenze import completa_scadenze_http_payload as lex

    orologio = [datetime(2026, 12, 9, 12, 0, 0)]
    monkeypatch.setattr(scadenziario, "_adesso_roma", lambda: orologio[0])
    mirror = str(tmp_path / "scadenze.json")
    caricamenti = []

    def gestore():
        caricamenti.append(True)
        return scadenziario.GestioneScadenziario(mirror, studio_db=db)

    monkeypatch.setattr("web.helpers.get_scadenziario", gestore)
    monkeypatch.setattr("web.services.registro_letture_runtime.percorso_registro",
                        lambda: str(tmp_path / "letture.json"))
    for sid in ("legacy-a", "legacy-b"):
        inserisci(db, sid, "2020-01-01")
    inserisci(db, "futura", "2099-01-01")

    def righe():
        return [dict(r) for r in db.conn.execute("SELECT * FROM scadenze ORDER BY id")]

    prima = righe()
    app = Flask(__name__)
    app.secret_key = "solo test"
    audit, eventi = [], []
    app.extensions["core_runtime"] = {
        "audit": lambda *args, **kwargs: audit.append((args, kwargs)),
        "sync_pubblica": lambda *args: eventi.append(args),
    }

    with app.test_request_context():
        g.utente_corrente = SimpleNamespace(id="test", username="operatore", ha_permesso=lambda _: True)
        assert "non è ancora scaduta" in lex("Completa le scadenze scadute ID legacy-a, futura")["answer"]
        proposta = lex("Completa le scadenze ID legacy-a, legacy-b; nota Adempimento verificato")
        prompt = proposta["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]["prompt"]
        assert righe() == prima and not audit and not eventi
        orologio[0] += timedelta(seconds=2)

        letture_prima = len(caricamenti)
        g.utente_corrente.ha_permesso = lambda p: p != "scadenziario.scrivi"
        assert "non consente di completare" in lex(prompt)["answer"]
        assert len(caricamenti) == letture_prima
        assert righe() == prima and not audit and not eventi
        g.utente_corrente.ha_permesso = lambda _: True
        assert "2 scadenze segnate come completate" in lex(prompt)["answer"]
        assert len(audit) == 2 and eventi == [("modifica", "scadenze", "bulk")]
        confermate = righe()
        assert "conferma non è più valida" in lex(prompt)["answer"]
        assert righe() == confermate and len(audit) == 2 and len(eventi) == 1

    risultati = {r["id"]: r for r in confermate}
    assert {sid: r["stato"] for sid, r in risultati.items()} == {
        "legacy-a": "COMPLETATO", "legacy-b": "COMPLETATO", "futura": "APERTO",
    }
    assert risultati["futura"] == next(r for r in prima if r["id"] == "futura")
    assert all("Adempimento verificato" in risultati[sid]["note"] for sid in ("legacy-a", "legacy-b"))


@pytest.mark.parametrize("presente,valore", [
    (False, None), (True, None), (True, ""), (True, "2023-06-12T08:15:00+02:00"),
], ids=["solo-colonna-sql", "json-null", "json-vuoto", "json-data"])
def test_data_creazione_sql_preservata_se_json_omette_la_chiave(db, tmp_path, presente, valore):
    from pct.scadenziario import GestioneScadenziario

    inserisci(db, "storica", "2020-01-01")
    riga = dict(db.conn.execute("SELECT * FROM scadenze WHERE id = 'storica'").fetchone())
    payload = json.loads(riga["dati_json"])
    if presente:
        payload["creata_il"] = valore
    data_sql = "2024-07-03T09:12:00+02:00"
    db.conn.execute("UPDATE scadenze SET creato_il = ?, dati_json = ? WHERE id = 'storica'",
                    (data_sql, json.dumps(payload)))
    db.conn.execute("COMMIT")
    scritture = db.conn.total_changes
    gestore = GestioneScadenziario(str(tmp_path / "scadenze.json"), studio_db=db)
    attesa = valore if presente else data_sql
    assert gestore.get("storica").creata_il == attesa
    assert db.conn.total_changes == scritture
    gestore.completa_selezionate(["storica"], note="Adempimento verificato")
    confermata = dict(db.conn.execute("SELECT * FROM scadenze WHERE id = 'storica'").fetchone())
    assert confermata["stato"] == "COMPLETATO"
    assert confermata["creato_il"] == attesa
    assert json.loads(confermata["dati_json"])["creata_il"] == attesa


def test_bozze_sql_con_data_creazione_nulla_si_ordinano_senza_modificare_le_fonti(db, tmp_path):
    from pct.scadenziario import GestioneScadenziario

    for sid in ("con-data", "senza-data"):
        inserisci(db, sid, "2099-01-01", "BOZZA")
    data_nota = "2024-07-03T09:12:00+02:00"
    db.conn.execute("UPDATE scadenze SET creato_il = ? WHERE id = 'con-data'", (data_nota,))
    db.conn.execute("COMMIT")

    def righe():
        return [dict(r) for r in db.conn.execute("SELECT * FROM scadenze ORDER BY id")]

    prima = righe()
    scritture = db.conn.total_changes
    mirror = str(tmp_path / "scadenze.json")
    for _ in range(2):
        gestore = GestioneScadenziario(mirror, studio_db=db)
        assert gestore.get("senza-data").creata_il is None
        assert gestore.get("con-data").creata_il == data_nota
        assert [bozza.id for bozza in gestore.bozze()] == ["senza-data", "con-data"]
        assert righe() == prima
        assert db.conn.total_changes == scritture
