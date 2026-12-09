"""Disponibilità dell'indice distinta da una ricerca valida senza risultati."""

import builtins
import io
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest
from flask import Flask, g

import pct.global_search.repository as repository_module
from pct.global_search.indexer import GlobalSearchIndexer
from pct.global_search.models import GlobalSearchDocument
from pct.global_search.repository import GlobalSearchRepository


def _registra_connessioni(monkeypatch, path, *, nega_corpo=False):
    originale = sqlite3.connect
    connessioni, letture_negate = [], []

    def autorizza(azione, tabella, colonna, *_):
        if azione == sqlite3.SQLITE_READ and tabella == "global_search_index" and colonna == "body":
            letture_negate.append((tabella, colonna))
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    def connetti(database, *args, **kwargs):
        conn = originale(database, *args, **kwargs)
        if str(database).split("?", 1)[0] in {str(path), path.as_uri()}:
            connessioni.append(conn)
            if nega_corpo:
                conn.set_authorizer(autorizza)
        return conn

    monkeypatch.setattr(repository_module.sqlite3, "connect", connetti)
    return connessioni, letture_negate


def _assert_chiuse(connessioni):
    assert len(connessioni) == 1
    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        connessioni[0].execute("SELECT 1")


@pytest.mark.parametrize("read_only", [True, False], ids=["consultazione", "manutenzione"])
def test_indice_corrotto_chiude_la_connessione_anche_se_il_costruttore_fallisce(
    tmp_path, monkeypatch, read_only,
):
    path = tmp_path / "global_search.db"
    prima = b"indice sintetico corrotto, non un database SQLite"
    path.write_bytes(prima)
    connessioni, _ = _registra_connessioni(monkeypatch, path)

    with pytest.raises(sqlite3.DatabaseError):
        GlobalSearchRepository(path, read_only=read_only)

    _assert_chiuse(connessioni)
    assert path.read_bytes() == prima


@pytest.mark.parametrize("stato", ["corrotto", "query_negata", "vuoto"])
def test_lex_segnala_indisponibilita_distinta_da_zero_risultati_nel_flusso_sse(
    tmp_path, monkeypatch, stato,
):
    from lex import orchestrator_http
    from web.blueprints import global_search

    path = tmp_path / "global_search.db"
    originale = tmp_path / "originale.pdf"
    contenuto = b"%PDF-1.4\nDocumento sintetico da non riaprire durante la ricerca.\n%%EOF"
    originale.write_bytes(contenuto)
    with closing(GlobalSearchRepository(path)) as repository:
        repository.upsert_document(GlobalSearchDocument(
            tenant_id="studio-collaudo", entity_type="documento", entity_id="F1:D1",
            title="Campione indicizzato", body="Contenuto gia indicizzato",
            fascicolo_id="F1", source_url="/fascicoli/F1/documenti/D1/visualizza",
            metadata={"path": str(originale)},
        ))
    if stato == "corrotto":
        path.write_bytes(b"indice sintetico corrotto, non un database SQLite")
    indice_prima = path.read_bytes()

    fascicolo = SimpleNamespace(
        id="F1", id_cliente="", titolo="Fascicolo sintetico",
        documenti=[SimpleNamespace(id="D1", eliminato_il=None, percorso=str(originale))],
    )
    vietate = []

    def vietato(*args, **kwargs):
        vietate.append("originale, scansione o percorso alternativo")
        raise AssertionError("La consultazione non deve riaprire fonti o avviare un percorso alternativo.")

    monkeypatch.setattr("web.services.global_search_context.percorso_indice_ricerca_studio", lambda: path)
    monkeypatch.setattr(global_search, "_tenant_id", lambda: "studio-collaudo")
    monkeypatch.setattr("web.services.clienti_visibilita.accesso_globale_clienti", lambda: False)
    monkeypatch.setattr("web.services.clienti_visibilita.clienti_condivisi_con_utente", lambda: set())
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: SimpleNamespace(
        get=lambda fid: fascicolo if fid == "F1" else None,
        tutti=vietato, leggi_documento=vietato,
    ))
    monkeypatch.setattr(GlobalSearchRepository, "_ensure_schema", vietato)
    monkeypatch.setattr(GlobalSearchIndexer, "reindex_all", vietato)
    monkeypatch.setattr(GlobalSearchIndexer, "reindex_entity", vietato)
    monkeypatch.setattr(orchestrator_http, "_structured_operational_http_payload", vietato)
    monkeypatch.setattr(orchestrator_http, "build_context_payload", vietato)
    monkeypatch.setattr(orchestrator_http, "build_bounded_http_payload", vietato)
    connessioni, letture_negate = _registra_connessioni(
        monkeypatch, path, nega_corpo=stato == "query_negata",
    )

    def proteggi(apri):
        def apertura(file, *args, **kwargs):
            if isinstance(file, (str, Path)) and Path(file).resolve() == originale:
                vietato()
            return apri(file, *args, **kwargs)
        return apertura

    app = Flask(__name__)
    app.secret_key = "collaudo-disponibilita-indice"
    domanda = "Cerca nello studio " + ("Nessunacorrispondenza" if stato == "vuoto" else "Campione")
    utente = SimpleNamespace(id="lettore", ha_permesso=lambda p: p == "fascicoli.leggi")
    orchestratore = SimpleNamespace(
        auth_guard=SimpleNamespace(ensure_can_access=lambda **_: None),
        dependencies=SimpleNamespace(resolve_social_and_operational_intent=vietato, resolved_runtime=vietato),
    )
    with monkeypatch.context() as guard:
        guard.setattr(builtins, "open", proteggi(builtins.open))
        guard.setattr(io, "open", proteggi(io.open))
        with app.test_request_context("/api/lex/chat", method="POST"):
            g.utente_corrente = utente
            risposta = orchestrator_http.chat_response(
                orchestratore, user=utente, studio="studio-collaudo", data={"question": domanda},
                resolve_messages=lambda **kw: (kw["explicit_question"], "", []),
                messages_with_effective_question=vietato,
            )
            try:
                assert risposta.mimetype == "text/event-stream"
                frames = [riga[6:] for riga in risposta.get_data(as_text=True).splitlines()
                          if riga.startswith("data: ")]
            finally:
                risposta.close()

    assert frames[-1] == "[DONE]"
    assert len(frames) == 2
    payload = json.loads(frames[0])["payload"]
    assert payload["query_type"] == "ricerca_studio"
    assert payload["disable_exports"] is True
    assert payload["web_fallback_used"] is False
    assert payload["execution_policy"]["allow_web_fallback"] is False
    blocchi = payload["lex_unified_chat"]["renderer_blocks"]
    assert blocchi[-1]["items"][0]["href"].startswith("/global-search?q=")
    assert not any(blocco["type"] == "client_card" for blocco in blocchi)
    assert not vietate
    _assert_chiuse(connessioni)
    assert originale.read_bytes() == contenuto
    assert path.read_bytes() == indice_prima
    if stato == "vuoto":
        assert payload["answer"] == "Non ho trovato risultati visibili nell’indice per questa ricerca."
        assert not payload.get("warnings")
        assert not any(blocco["type"] == "warning" for blocco in blocchi)
        assert not letture_negate
    else:
        assert "Ricerca Studio non è disponibile" in payload["answer"]
        assert "Non ho trovato risultati" not in payload["answer"]
        assert "non ha restituito risultati consultabili" not in payload["answer"]
        assert payload["warnings"] == [
            "Non è stato possibile consultare l’indice dello studio. Riprova tra poco.",
        ]
        assert blocchi[0]["type"] == "warning"
        assert blocchi[0]["items"] == payload["warnings"]
        pubblico = json.dumps(payload, ensure_ascii=False)
        assert str(tmp_path) not in pubblico
        assert "not a database" not in pubblico and "prohibited" not in pubblico
        assert bool(letture_negate) is (stato == "query_negata")
