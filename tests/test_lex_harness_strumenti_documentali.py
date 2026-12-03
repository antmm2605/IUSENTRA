"""Apertura dei tre moduli documentali autentici dalla chat di Lex."""
from __future__ import annotations

import pytest

from lex.harness.strumenti_documentali import strumento_richiesto
from lex.orchestrator_http import _harness_http_payload


@pytest.fixture(scope="module")
def studio_autenticato(tmp_path_factory):
    from tests.test_strumenti_legali_end_to_end import _client

    return _client(tmp_path_factory.mktemp("lex-strumenti-documentali"))


@pytest.mark.parametrize(("domanda", "ident"), [
    ("Confronta i due file byte per byte", "impronta_documenti"),
    ("Confronta le due versioni del testo", "confronta_testi"),
    ("Avvia l’OCR della scansione", "ocr_documento_word"),
])
def test_la_chat_apre_lo_strumento_gia_presente_nel_catalogo(studio_autenticato, domanda, ident):
    payload = _harness_http_payload(domanda, attachments=[], data={})
    assert payload["lex_harness"]["rule"] == "strumento_documentale"
    assert payload["disable_exports"]
    azione, = payload["lex_unified_chat"]["renderer_blocks"][0]["items"]
    assert azione["href"] == f"/strumenti-legali/?tool={ident}"
    pagina = studio_autenticato.get(f"{azione['href']}&embed=source", follow_redirects=True)
    assert pagina.status_code == 200 and b'class="react-shell-document"' in pagina.data
    catalogo = studio_autenticato.get("/api/v1/ui/strumenti-legali", query_string={"tool": ident})
    assert catalogo.status_code == 200
    dati = catalogo.get_json()
    modulo, = [voce for voce in dati["strumenti"] if voce["id"] == ident]
    assert dati["tool_attivo"] == ident
    assert modulo["reso_in_react"] and modulo["title"] == azione["label"]


@pytest.mark.parametrize("domanda", [
    "Non usare l’OCR della scansione",
    "Quale valore probatorio ha l’impronta del documento?",
    "Confronta la disciplina desumibile dai due testi normativi",
])
def test_non_apre_un_modulo_per_domande_su_fonti_o_operazioni_negate(domanda):
    assert strumento_richiesto(domanda) is None
