"""Guardrail del registro delle discordanze e degli esiti condivisi."""
from pct.registro_letture import RegistroLetture
from pct.discordanze_letture_repository import RegistroDiscordanze


def test_discordanza_unica_isolata_e_audit_idempotente(tmp_path):
    registro = RegistroLetture(tmp_path / "registro.db")
    repo = RegistroDiscordanze(registro)
    voce = {"chiave": "cliente-1", "titolo": "Codice fiscale discordante", "fonti": [{"id": "doc-1"}]}
    repo.riconcilia("studio-a", "f1", "cf_cliente_atto", [voce, voce])
    repo.riconcilia("studio-a", "f1", "cf_cliente_atto", [voce])
    assert repo.aperte("studio-a")["totale"] == 1
    assert repo.aperte("studio-b")["totale"] == 0
    with registro.connection() as c:
        assert c.execute("SELECT COUNT(*) FROM letture_discordanze_audit").fetchone()[0] == 1
    repo.riconcilia("studio-a", "f1", "cf_cliente_atto", [])
    assert repo.aperte("studio-a")["totale"] == 0
    with registro.connection() as c:
        assert c.execute("SELECT stato FROM letture_discordanze").fetchone()[0] == "superata"
        assert c.execute("SELECT COUNT(*) FROM letture_discordanze_audit").fetchone()[0] == 2


def test_lettura_pendente_non_pubblica_esiti_precedenti(tmp_path):
    registro = RegistroLetture(tmp_path / "registro.db")
    repo = RegistroDiscordanze(registro)
    repo.riconcilia("studio-a", "f1", "cf", [{"chiave": "c1"}])
    registro.accoda_evento("studio-a", "f1", forza=False)
    result = repo.aperte("studio-a")
    assert result["totale"] == 0
    assert result["lettureInCorso"] == 0
    assert result["lettureInCoda"] == 1
    assert result["voci"] == []

    assert registro.reclama_evento("studio-a", "f1", "worker", lease_seconds=60)
    repo.riconcilia("studio-a", "f2", "cf", [{"chiave": "c2"}])
    result = repo.aperte("studio-a")
    assert result["lettureInCorso"] == 1
    assert result["lettureInCoda"] == 0
    assert [voce["fascicoloId"] for voce in result["voci"]] == ["f2"]

    with registro.connection() as c:
        c.execute("UPDATE letture_eventi SET lease_until=? WHERE tenant_id=? AND fascicolo_id=?",
                  ("2000-01-01T00:00:00+00:00", "studio-a", "f1"))
    result = repo.aperte("studio-a")
    assert result["lettureInCorso"] == 0
    assert result["lettureInCoda"] == 1


def test_revisioni_esiti_condivise_e_isolamento(tmp_path):
    repo = RegistroDiscordanze(RegistroLetture(tmp_path / "registro.db"))
    repo.pubblica_esito("studio-a", "f1", {"in_corso": True})
    revision = repo.esito("studio-a", "f1")[1]
    repo.pubblica_esito("studio-a", "f1", {"in_corso": False})
    assert repo.esito("studio-a", "f1")[1] != revision
    assert repo.esito("studio-b", "f1") == ({}, "")


def test_paginazione_non_perde_il_totale(tmp_path):
    repo = RegistroDiscordanze(RegistroLetture(tmp_path / "registro.db"))
    repo.riconcilia("studio-a", "f1", "cf", [{"chiave": str(n)} for n in range(7)])
    first = repo.aperte("studio-a", page=1, limit=3)
    second = repo.aperte("studio-a", page=2, limit=3)
    last = repo.aperte("studio-a", page=3, limit=3)
    assert first["totale"] == second["totale"] == last["totale"] == 7
    assert first["altre"] and second["altre"] and not last["altre"]
    assert len({v["chiave"] for page in (first, second, last) for v in page["voci"]}) == 7


def test_riferimenti_sql_prevalgono_su_payload_storico(tmp_path):
    repo = RegistroDiscordanze(RegistroLetture(tmp_path / "registro.db"))
    repo.riconcilia("studio-a", "f1", "giudice_da_fonte",
                   [{"chiave": "giudice", "campo": "giudice"}])
    voce = repo.aperte("studio-a")["voci"][0]
    assert (voce["fascicoloId"], voce["codice"], voce["chiave"]) == ("f1", "giudice_da_fonte", "giudice")
    repo.riconcilia("studio-a", "f1", "giudice_da_fonte",
                   [{"chiave": "giudice", "fascicoloId": "estraneo", "codice": "altro"}])
    voce = repo.aperte("studio-a")["voci"][0]
    assert (voce["fascicoloId"], voce["codice"]) == ("f1", "giudice_da_fonte")
    assert repo.aperte("studio-b")["voci"] == []


def test_giudici_discordanti_pubblicano_confronto_apribile(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from web.services.giudice_fascicolo_runtime import consegna_giudice
    from web.services import registro_letture_runtime
    registro = RegistroLetture(tmp_path / "registro.db")
    facts = [SimpleNamespace(id=f"fatto-{i}", campo="giudice", valore=nome,
                             oggetto_id=f"doc-{i}", sha256=str(i) * 64,
                             contesto=f"Il giudice {nome}", prove=[], verifica="verificata")
             for i, nome in ((1, "Mario Rossi"), (2, "Laura Verdi"))]
    monkeypatch.setattr(registro, "fatti", lambda *a, **kw: facts)
    monkeypatch.setattr(registro_letture_runtime, "registro_corrente", lambda: registro)
    monkeypatch.setattr(registro_letture_runtime, "tenant_corrente", lambda: "studio-a")
    case = SimpleNamespace(id="f1", id_cliente="c1", titolo="Rossi c. Ente",
                           nome_cliente="Rossi Luigi", numero_rg="12", anno_rg="2026",
                           numero="2026/3", giudice="Mario Rossi",
                           documenti=[SimpleNamespace(id=f"doc-{i}", nome=f"Provvedimento {i}.pdf")
                                      for i in (1, 2)])
    result = consegna_giudice(case, facts)
    assert all(r["stato"] == "non_pertinente" for r in result)
    voce = RegistroDiscordanze(registro).aperte("studio-a")["voci"][0]
    assert voce["titolo"] == "Giudice da verificare"
    assert voce["valoreAnagrafica"] == case.giudice == "Mario Rossi"
    assert voce["valoriAtto"] == ["Laura Verdi", "Mario Rossi"]
    assert voce["cliente"] == "Rossi Luigi" and voce["rg"] == "12/2026"
    assert [f["href"] for f in voce["fonti"]] == [
        "/fascicoli/f1/documenti/doc-1/visualizza", "/fascicoli/f1/documenti/doc-2/visualizza"]
    assert len(voce["evidenze"]) == 2

    case.stato = "DEFINITO"
    for fatto in facts:
        fatto.prove = [{"codice": "magistrato_intestazione", "esito": "ok"}]
    consegna_giudice(case, facts)
    assert RegistroDiscordanze(registro).aperte("studio-a")["voci"] == []
    assert case.giudice == "Mario Rossi"


def test_parita_schema_sqlite_postgresql():
    from pathlib import Path
    root = Path(__file__).parents[1] / "pct" / "sql"
    assert (root / "20261002_letture_discordanze.sql").read_bytes() == (root / "20261002_letture_discordanze_postgres.sql").read_bytes()


def test_nome_discordante_con_prova_idempotente_senza_correggere_cliente(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from web.services import discordanze_letture_runtime as runtime
    registro = RegistroLetture(tmp_path / 'registro.db')
    repo = RegistroDiscordanze(registro)
    monkeypatch.setattr(runtime, 'repository', lambda: (repo, 'studio-a'))
    caso = SimpleNamespace(id='f1', id_cliente='c1', titolo='Ricorso', nome_cliente='Rossi Mario',
                           numero_rg='', anno_rg='', numero='2026/1',
                           documenti=[SimpleNamespace(id='d1', nome='Ricorso.pdf')])
    fonte = {'id': 'd1', 'sha256': 'a' * 64, 'valore': 'Rosso Mario', 'citazione': 'Il ricorrente Rosso Mario'}
    runtime.pubblica_discordanza_nome_cliente(caso, caso.nome_cliente, [fonte, fonte])
    prima = repo.aperte('studio-a')['voci'][0]
    runtime.pubblica_discordanza_nome_cliente(caso, caso.nome_cliente, [fonte])
    seconda = repo.aperte('studio-a')['voci'][0]
    assert prima['revisione'] == seconda['revisione']
    assert seconda['valoreAnagrafica'] == 'Rossi Mario'
    assert seconda['valoriAtto'] == ['Rosso Mario']
    assert len(seconda['fonti']) == 1
    assert seconda['fonti'][0]['href'] == '/fascicoli/f1/documenti/d1/visualizza'
    assert caso.nome_cliente == 'Rossi Mario'
    assert repo.aperte('studio-b')['totale'] == 0
    with registro.connection() as c:
        assert c.execute('SELECT COUNT(*) FROM letture_discordanze_audit').fetchone()[0] == 1
    runtime.pubblica_discordanza_nome_cliente(caso, caso.nome_cliente, [{**fonte, 'valore': 'Mario Rossi'}])
    assert repo.aperte('studio-a')['totale'] == 0


def test_nome_discordante_rifiuta_fonti_estranee(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from web.services import discordanze_letture_runtime as runtime
    repo = RegistroDiscordanze(RegistroLetture(tmp_path / 'registro.db'))
    monkeypatch.setattr(runtime, 'repository', lambda: (repo, 'studio-a'))
    caso = SimpleNamespace(id='F0', documenti=[])
    # Una fonte estranea al fascicolo non si pubblica e non interrompe la lettura (07/11/2026).
    runtime.pubblica_discordanza_nome_cliente(caso, 'Rossi Mario',
                                             [{'id': 'altro', 'sha256': 'a' * 64, 'valore': 'Rosso Mario'}])
    assert repo.aperte('studio-a')['totale'] == 0


def test_impronta_con_prefisso_archivio_non_blocca(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from web.services import discordanze_letture_runtime as runtime
    repo = RegistroDiscordanze(RegistroLetture(tmp_path / 'registro.db'))
    monkeypatch.setattr(runtime, 'repository', lambda: (repo, 'studio-a'))
    caso = SimpleNamespace(id='F1', documenti=[SimpleNamespace(id='D1', nome='atto.pdf')], numero_rg='1', anno_rg='2026',
                           id_cliente='C1', titolo='Causa', nome_cliente='Rossi Mario')
    runtime.pubblica_discordanza_nome_cliente(caso, 'Rossi Mario',
                                             [{'id': 'D1', 'sha256': 'archivio:' + 'b' * 64, 'valore': 'Bianchi Luca'}])


def test_coassistiti_nello_stesso_originale_non_sono_nomi_alternativi(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from web import helpers
    from web.services import archivio_letture_runtime, discordanze_letture_runtime as runtime

    registro = RegistroLetture(tmp_path / "registro.db")
    repo = RegistroDiscordanze(registro)
    monkeypatch.setattr(runtime, "repository", lambda: (repo, "studio-a"))
    monkeypatch.setattr(helpers, "get_clienti", lambda: {})
    caso = SimpleNamespace(id="f1", id_cliente="c1", titolo="Ricorso congiunto",
                           nome_cliente="Rossi Mario", numero_rg="", anno_rg="", numero="2026/1",
                           documenti=[SimpleNamespace(id="d1", nome="Ricorso.pdf")])
    fatti = [
        SimpleNamespace(categoria="parte", campo="assistito", valore=nome, valore_letto="",
                        verifica="verificata", id=f"f{i}", oggetto_id="d1", sha256="a" * 64,
                        contesto=f"Ricorrente: {nome}", prove=[])
        for i, nome in enumerate(("Rossi Mario", "Verdi Anna"))
    ]
    def fatti_del_fascicolo(_caso, *, categoria, canonico):
        assert categoria == "parte" and canonico is False
        return fatti

    monkeypatch.setattr(archivio_letture_runtime, "fatti_fascicolo", fatti_del_fascicolo)
    runtime.pubblica_discordanza_nome_cliente(caso, caso.nome_cliente, [
        {"id": "d1", "sha256": "a" * 64, "valore": "Verdi Anna"},
    ])
    assert repo.aperte("studio-a")["totale"] == 1
    runtime.verifica_discordanze_fascicolo(caso)
    assert repo.aperte("studio-a")["totale"] == 0
    fatti[0].sha256 = "b" * 64
    runtime.verifica_discordanze_fascicolo(caso)
    assert repo.aperte("studio-a")["totale"] == 1


def test_lex_presa_visione_limitata_alle_verifiche_visibili(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from flask import Flask, g, session

    from lex import http_discordanze_studio
    from pct.controllo_studio.letture import LettureControllo
    from web.services import controllo_studio_letture, discordanze_letture_runtime, registro_letture_runtime

    registro = RegistroLetture(tmp_path / "registro.db")
    repo = RegistroDiscordanze(registro)
    letture = LettureControllo(registro, "studio-a")
    for fid, titolo in (("visibile", "Discordanza visibile"), ("riservato", "Discordanza riservata")):
        repo.riconcilia("studio-a", fid, "confronto", [{
            "chiave": "cliente", "titolo": titolo, "valoreAnagrafica": "Valore anagrafico", "valoriAtto": ["Valore letto"],
        }])
    monkeypatch.setattr(discordanze_letture_runtime, "repository", lambda **_kwargs: (repo, "studio-a"))
    monkeypatch.setattr(controllo_studio_letture, "repository", lambda **_kwargs: letture)
    monkeypatch.setattr(registro_letture_runtime, "utente_corrente_id", lambda: "utente-a")
    monkeypatch.setattr(registro_letture_runtime, "percorso_registro", lambda: str(tmp_path / "letture.json"))
    monkeypatch.setattr(http_discordanze_studio, "fascicolo_accessibile", lambda fid: fid == "visibile")
    app = Flask(__name__)
    app.secret_key = "solo test"
    with app.test_request_context():
        session["tenant_slug"] = "studio-a"
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda _: True)
        leggi = http_discordanze_studio.discordanze_studio_http_payload
        scheda, azioni = leggi("Mostra le discordanze dello studio")["lex_unified_chat"]["renderer_blocks"]
        assert scheda["title"] == "Discordanza visibile"
        assert not letture.viste("utente-a")
        conferma = next(azione["prompt"] for azione in azioni["items"] if azione.get("requires_confirmation"))
        repo.riconcilia("studio-a", "visibile", "confronto", [{
            "chiave": "cliente", "titolo": "Discordanza aggiornata", "valoriAtto": ["Valore aggiornato"],
        }])
        assert "La verifica è cambiata" in leggi(conferma)["answer"]
        assert not letture.viste("utente-a")
        scheda, azioni = leggi("Mostra le discordanze dello studio")["lex_unified_chat"]["renderer_blocks"]
        assert scheda["title"] == "Discordanza aggiornata"
        conferma = next(azione["prompt"] for azione in azioni["items"] if azione.get("requires_confirmation"))
        assert "salvata per 1" in leggi(conferma)["answer"]
        assert set(letture.viste("utente-a")) == {("visibile", "confronto", "cliente")}
        assert not letture.viste("utente-b")
        assert "non è più valida" in leggi(conferma)["answer"]
