from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from web.services.react_document_archive_bridge import build_react_document_archive_payload


def _documento(*, doc_id: str, nome: str, tipo: str, eliminato_il: str = ""):
    return SimpleNamespace(
        id=doc_id,
        nome=nome,
        nome_originale=nome,
        tipo=tipo,
        dimensione_bytes=2048,
        data_caricamento="2026-08-14T10:30:00",
        data_documento="2026-08-13",
        note="Documento di prova controllato",
        tags=["prova"],
        fonte_documento="CARICAMENTO_STUDIO",
        eliminato_il=eliminato_il,
        eliminato_da="Avv. Test" if eliminato_il else "",
    )


def _payload(query=None):
    fascicolo = SimpleNamespace(
        id="FASC-1",
        numero="2026/001",
        numero_rg="1025",
        anno_rg="2026",
        titolo="Ricorso lavoro",
        nome_cliente="Cliente Controllato",
        stato="APERTO",
        documenti=[_documento(doc_id="DOC-1", nome="Ricorso.pdf", tipo="RICORSO")],
        documenti_cestino=[
            _documento(
                doc_id="DOC-2",
                nome="Procura.pdf.p7m",
                tipo="PROCURA",
                eliminato_il="2026-08-14T11:45:00",
            )
        ],
    )
    gestore = SimpleNamespace(tutti=lambda archiviati=True: [fascicolo])
    return build_react_document_archive_payload(
        get_fascicoli=lambda: gestore,
        query=query or {},
    )


def test_archivio_documenti_aggrega_attivi_e_cestino_tenant_aware():
    payload = _payload()

    assert payload["source"] == "fascicoli_tenant"
    assert payload["summary"] == {"active": 1, "trash": 1, "matters": 1, "formats": 1}
    assert payload["items"][0]["name"] == "Ricorso.pdf"
    assert payload["items"][0]["documentDate"] == "13/08/2026"
    assert payload["items"][0]["actions"]["delete"].endswith("/elimina")

    cestino = _payload({"scope": "cestino"})
    assert cestino["items"][0]["name"] == "Procura.pdf.p7m"
    assert cestino["items"][0]["format"] == "PDF.P7M"
    assert cestino["items"][0]["deletedAt"].startswith("14/08/2026")
    assert cestino["items"][0]["actions"]["restore"].endswith("/ripristina")
    assert cestino["items"][0]["actions"]["permanentDelete"].endswith("/elimina-definitivamente")
    assert cestino["items"][0]["actions"]["download"] == ""


def test_archivio_documenti_filtra_senza_modificare_i_dati():
    payload = _payload({"q": "ricorso", "tipo": "RICORSO", "formato": "PDF", "fascicolo": "FASC-1"})

    assert payload["pagination"]["total"] == 1
    assert payload["items"][0]["id"] == "DOC-1"
    assert _payload({"q": "inesistente"})["items"] == []
    assert _payload({'q': 'Cliente Controllato'})['pagination']['total'] == 1
    assert _payload()['facets']['matters'][0]['client'] == 'Cliente Controllato'


def test_archivio_documenti_react_espone_comandi_e_layout_operativi():
    source = Path("frontend/src/components/EditorProfessionalePage.tsx").read_text(encoding="utf-8")
    css = Path("frontend/src/components/EditorProfessionalePage.css").read_text(encoding="utf-8")

    assert 'title="Documenti"' in source
    assert "Sposta nel cestino" in source
    assert "Ripristina documento" in source
    assert "Esporta originali" in source
    assert "window.location.assign" not in source
    assert ".iu-editor-pro-table" in css
    assert ".iu-editor-pro-filters" in css
    assert "@media(max-width:640px)" in css


def test_lex_consulta_archivio_e_cestino_solo_dei_fascicoli_visibili(monkeypatch):
    from flask import Flask, g
    from lex.http_inventario_documenti import inventario_documenti_http_payload
    from web.blueprints import api_v1_react

    visibile = SimpleNamespace(
        id="FASC-1", id_cliente="C1", titolo="Ricorso lavoro",
        documenti=[_documento(doc_id="DOC-1", nome="Ricorso.pdf", tipo="RICORSO")],
        documenti_cestino=[_documento(doc_id="DOC-2", nome="Bozza riservata.pdf", tipo="RICORSO", eliminato_il="2026-08-14")],
    )
    nascosto = SimpleNamespace(
        id="FASC-2", id_cliente="C2", titolo="Pratica esclusa",
        documenti=[_documento(doc_id="DOC-3", nome="Ricorso non visibile.pdf", tipo="RICORSO")],
        documenti_cestino=[_documento(doc_id="DOC-4", nome="Copia non visibile.pdf", tipo="RICORSO")],
    )
    gestore = SimpleNamespace(tutti=lambda archiviati: [visibile, nascosto])
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: gestore)
    monkeypatch.setattr("web.services.clienti_visibilita.clienti_condivisi_con_utente", lambda: {"C1"})
    monkeypatch.setattr(api_v1_react, "_fascicoli_loader", lambda: lambda: gestore)
    monkeypatch.setattr(api_v1_react, "_api_key_valida", lambda: False)
    domanda = "Mostra l’archivio documentale dello studio cerca “Ricorso” tipo RICORSO formato PDF"
    with Flask(__name__).test_request_context():
        assert "non consente" in inventario_documenti_http_payload(domanda)["answer"]
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda permesso: permesso == "fascicoli.leggi")
        nativo = api_v1_react.editor_professionale_react_payload().get_json()
        assert nativo["summary"] == {"active": 1, "trash": 1, "matters": 1, "formats": 1}
        assert [voce["id"] for voce in nativo["items"]] == ["DOC-1"]
        assert [voce["value"] for voce in nativo["facets"]["matters"]] == ["FASC-1"]
        risposta = inventario_documenti_http_payload(domanda)
        assert risposta["answer"] == "Documenti trovati 1. Pagina 1 di 1."
        fonte, scheda = risposta["lex_unified_chat"]["renderer_blocks"]
        assert fonte["items"][0]["href"] == "/documenti?scope=attivi&q=Ricorso&tipo=RICORSO&formato=PDF&page=1"
        assert scheda["title"] == "Ricorso.pdf"
        esportazione = inventario_documenti_http_payload(
            "Prepara l’esportazione degli originali dell’archivio documentale dello studio formato PDF"
        )
        assert "Originali selezionati in questa pagina: 1." in esportazione["answer"]
        fonte = esportazione["lex_unified_chat"]["renderer_blocks"][0]
        assert fonte["items"][0]["href"] == "/documenti?scope=attivi&formato=PDF&page=1&originale=FASC-1%3ADOC-1"
        assert scheda["actions"][1]["href"] == "/fascicoli/FASC-1/documenti/DOC-1/visualizza"
        assert scheda["actions"][-1]["prompt"] == "Sintetizza il documento ID DOC-1 nel fascicolo ID FASC-1"
        cestino = inventario_documenti_http_payload("Mostra il cestino dei documenti dello studio nel fascicolo ID FASC-1")
        assert cestino["answer"] == "Documenti trovati 1. Pagina 1 di 1."
        fonte, scheda = cestino["lex_unified_chat"]["renderer_blocks"]
        assert fonte["items"][0]["href"] == "/documenti?scope=cestino&fascicolo=FASC-1&page=1"
        assert scheda["title"] == "Bozza riservata.pdf"
        assert scheda["actions"] == [{"label": "Apri il fascicolo", "href": "/fascicoli/FASC-1"}]
        assert "Nessun documento visibile" in inventario_documenti_http_payload(
            "Elenca i documenti dello studio nel fascicolo ID FASC-2"
        )["answer"]
        visibile.documenti.extend(
            _documento(doc_id=f"DOC-{indice}", nome=f"Ricorso {indice}.pdf", tipo="RICORSO")
            for indice in range(10, 60)
        )
        seconda = inventario_documenti_http_payload(domanda + " pagina 2")
        assert seconda["answer"] == "Documenti trovati 51. Pagina 2 di 2."
        fonte, scheda, navigazione = seconda["lex_unified_chat"]["renderer_blocks"]
        assert fonte["items"][0]["href"].endswith("&page=2")
        assert navigazione["items"] == [{"label": "Pagina precedente", "prompt": domanda + " pagina 1"}]
        assert scheda["title"].startswith("Ricorso")


def test_chat_archivio_documenti_condivide_risultati_e_originale_della_pagina(tmp_path):
    import json
    from urllib.parse import parse_qs, urlsplit

    from pct.fascicoli import TipoDocumento, TipoFascicolo
    from tests.test_penale_pdp import pdf_testo
    from tests.test_react_shell import _app

    app = _app(tmp_path)
    originale = pdf_testo("Ricorso di collaudo")
    with app.app_context():
        fascicoli = app.extensions["core_runtime"]["get_fascicoli"]()
        pratica = fascicoli.nuovo("Pratica di collaudo", TipoFascicolo.CIVILE)
        fascicoli.aggiungi_documento(pratica.id, "Ricorso.pdf", TipoDocumento.RICORSO, originale)
        fascicoli.aggiungi_documento(pratica.id, "Dichiarazione.pdf", TipoDocumento.ALLEGATO, pdf_testo("Altro atto"))

    with app.test_client() as client:
        assert client.post("/login", data={"username": "admin", "password": "admin"}).status_code == 302
        nativo = client.get("/api/v1/ui/editor-professionale", query_string={"tipo": "RICORSO", "formato": "PDF"})
        assert nativo.status_code == 200
        [documento] = nativo.get_json()["items"]
        def chiedi(domanda):
            chat = client.post("/api/assistente/chat", json={"messages": [{"role": "user", "content": domanda}]})
            assert chat.status_code == 200
            evento = next(riga[6:] for riga in chat.get_data(as_text=True).splitlines() if riga.startswith("data: {"))
            return json.loads(evento)["payload"]

        payload = chiedi("Mostra l’archivio documentale dello studio tipo RICORSO formato PDF")
        assert payload["query_type"] == "archivio_documenti_studio"
        _, scheda = payload["lex_unified_chat"]["renderer_blocks"]
        assert scheda["title"] == documento["name"]
        scarica = next(azione["href"] for azione in scheda["actions"] if azione.get("kind") == "download")
        assert scarica == documento["actions"]["download"]
        risposta = client.get(scarica)
        assert risposta.status_code == 200
        assert risposta.data == originale

        esportazione = chiedi("Prepara l’esportazione degli originali dell’archivio documentale dello studio formato PDF")
        assert "Originali selezionati in questa pagina: 2." in esportazione["answer"]
        link_export = esportazione["lex_unified_chat"]["renderer_blocks"][0]["items"][0]["href"]
        chiavi = parse_qs(urlsplit(link_export).query)["originale"]
        tutti = client.get("/api/v1/ui/editor-professionale", query_string={"formato": "PDF"}).get_json()["items"]
        assert chiavi == [f"{voce['matterId']}:{voce['id']}" for voce in tutti]

        sposta = next(azione["prompt"] for azione in scheda["actions"] if azione["label"] == "Sposta nel cestino")
        proposta = chiedi(sposta)
        assert proposta["query_type"] == "cestino_documenti"
        assert client.get(scarica).data == originale
        [conferma] = proposta["lex_unified_chat"]["renderer_blocks"][0]["actions"]
        assert conferma["requires_confirmation"]
        chiedi(conferma["prompt"])

        cestino = chiedi("Mostra il cestino dei documenti dello studio tipo RICORSO")
        _, scheda_cestino = cestino["lex_unified_chat"]["renderer_blocks"]
        assert scheda_cestino["title"] == documento["name"]
        azioni = {azione["label"]: azione["prompt"] for azione in scheda_cestino["actions"] if "prompt" in azione}
        assert set(azioni) == {"Ripristina", "Elimina definitivamente"}
        proposta_eliminazione = chiedi(azioni["Elimina definitivamente"])
        assert "L’eliminazione è definitiva" in proposta_eliminazione["answer"]
        [conferma_eliminazione] = proposta_eliminazione["lex_unified_chat"]["renderer_blocks"][0]["actions"]
        assert conferma_eliminazione["requires_confirmation"]
        nativo_cestino = client.get("/api/v1/ui/editor-professionale", query_string={"scope": "cestino"})
        assert [voce["id"] for voce in nativo_cestino.get_json()["items"]] == [documento["id"]]
        proposta_ripristino = chiedi(azioni["Ripristina"])
        [conferma_ripristino] = proposta_ripristino["lex_unified_chat"]["renderer_blocks"][0]["actions"]
        assert conferma_ripristino["requires_confirmation"]
        chiedi(conferma_ripristino["prompt"])
        assert client.get(scarica).data == originale
        chiedi(conferma_eliminazione["prompt"])
        assert client.get(scarica).data == originale
