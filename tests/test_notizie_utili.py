from __future__ import annotations

from typing import Any

import pytest

from pct.notizie_utili import (
    CASSAZIONE_URL,
    PST_GIUSTIZIA_URL,
    _cassa_candidates,
    _collect_cassazione,
    _collect_pst_giustizia,
    _date_iso,
    _response,
)


class _Response:
    def __init__(self, content: bytes, url: str):
        self.content = content
        self.url = url

    def raise_for_status(self) -> None:
        return None


def _request_from(fixtures: dict[str, bytes]):
    def _request(url: str, **_kwargs: Any) -> _Response:
        return _Response(fixtures[url], url)

    return _request


def test_date_italiane_con_anno_breve_e_esteso():
    assert _date_iso("Pubblicata il 6 ago 2026") == "2026-08-06"
    assert _date_iso("Aggiornato il 17/08/26") == "2026-08-17"


def test_pst_giustizia_legge_titolo_data_e_collegamento_ufficiale():
    html = """
    <html><body>
      <div class="card-body">
        <h3>Webinar Istanza web per i professionisti</h3>
        <p>6 ago 2026</p>
        <p>Nuove indicazioni operative per i servizi telematici.</p>
        <a href="/PST/it/news_istanza_web.wp">Leggi di più</a>
      </div>
    </body></html>
    """.encode("utf-8")
    rows = _collect_pst_giustizia(
        _request_from({PST_GIUSTIZIA_URL: html}),
        limit=5,
    )

    assert len(rows) == 1
    assert rows[0]["source_code"] == "pst_giustizia"
    assert rows[0]["published_at"] == "2026-08-06"
    assert rows[0]["source_url"] == "https://pst.giustizia.it/PST/it/news_istanza_web.wp"


def test_cassa_include_gli_aggiornamenti_della_sezione_info_cassa():
    from lxml import html as lxml_html

    tree = lxml_html.fromstring("""
      <main>
        <a href="/info-cassa/contributi-2026/">Contributi previdenziali e indicazioni operative 2026</a>
      </main>
    """)

    rows = _cassa_candidates(tree)

    assert rows == [(
        "Contributi previdenziali e indicazioni operative 2026",
        "https://www.cfnews.it/info-cassa/contributi-2026/",
    )]


def test_cassazione_legge_solo_notizie_datate_dalla_pagina_ufficiale():
    html = """
    <html><body><main>
      <article>
        <time>17/08/2026</time>
        <h3><a href="/it/ultime_decisioni.page">Ultime decisioni della Corte di Cassazione</a></h3>
        <p>Raccolta aggiornata dei provvedimenti pubblicati.</p>
      </article>
    </main></body></html>
    """.encode("utf-8")
    rows = _collect_cassazione(
        _request_from({CASSAZIONE_URL: html}),
        limit=5,
    )

    assert len(rows) == 1
    assert rows[0]["source_code"] == "cassazione"
    assert rows[0]["published_at"] == "2026-08-17"
    assert rows[0]["source_url"] == "https://www.cortedicassazione.it/it/ultime_decisioni.page"


def test_raccoglitore_rifiuta_reindirizzamenti_fuori_dalle_fonti_ammesse():
    def _request(_url: str, **_kwargs: Any) -> _Response:
        return _Response(b"<html></html>", "https://example.invalid/notizia")

    with pytest.raises(ValueError, match="reindirizzato"):
        _response(_request, PST_GIUSTIZIA_URL)


def test_raccoglitore_non_contatta_la_destinazione_di_un_redirect_non_ammesso():
    called: list[str] = []

    class _RedirectResponse(_Response):
        status_code = 302
        headers = {"Location": "http://127.0.0.1/internal"}

    def _request(url: str, **_kwargs: Any) -> _Response:
        called.append(url)
        return _RedirectResponse(b"", url)

    with pytest.raises(ValueError, match="reindirizzato"):
        _response(_request, PST_GIUSTIZIA_URL)

    assert called == [PST_GIUSTIZIA_URL]


def test_gazzetta_resta_una_fonte_diretta_e_non_un_elenco_in_cache():
    from pct.notizie_utili import (
        AGGREGATED_SOURCE_IDS,
        DIRECT_SOURCE_IDS,
        _source_collectors,
    )

    collectors = _source_collectors(lambda *_args, **_kwargs: None, limit=12)

    assert set(collectors) == set(AGGREGATED_SOURCE_IDS)
    assert "gazzetta_ufficiale" in DIRECT_SOURCE_IDS
    assert "gazzetta_ufficiale" not in collectors

@pytest.fixture
def cnf_transport(monkeypatch):
    """CNF index inspected at https://www.consiglionazionaleforense.it/, 30/11/2026."""
    import json
    from pathlib import Path
    import subprocess
    from types import SimpleNamespace
    import requests

    state = {"calls": [], "http_calls": [], "body": b"<html>CNF completo</html>", "status": 200,
             "redirect": "", "returncode": 0, "exception": None, "metadata": None}

    def denied(url, **kwargs):
        state["http_calls"].append(url)
        response = requests.Response()
        response.status_code = 403
        response.url = url
        response._content = b"CloudFront: Request blocked"
        response._content_consumed = True
        return response

    def curl(command, **kwargs):
        state["calls"].append(command)
        assert command[1] == "--disable"
        assert "--insecure" not in command and "-k" not in command
        assert "--location" not in command and "-L" not in command
        assert command[command.index("--proto") + 1] == "=https"
        assert command[command.index("--max-filesize") + 1] == str(state.get("expected_max", 3 * 1024 * 1024))
        assert kwargs["timeout"] <= 15
        if state["exception"]:
            raise state["exception"]
        Path(command[command.index("--output") + 1]).write_bytes(state["body"])
        metadata = state["metadata"]
        if metadata is None:
            metadata = json.dumps({"http_code": state["status"], "redirect_url": state["redirect"],
                                   "content_type": "text/html; charset=utf-8"}).encode()
        return SimpleNamespace(returncode=state["returncode"], stdout=metadata, stderr=b"")

    monkeypatch.setattr(requests, "get", denied)
    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/curl" if name == "curl" else None)
    monkeypatch.setattr(subprocess, "run", curl)
    return state


def test_cnf_recupera_la_pagina_integrale_dopo_il_403(cnf_transport):
    import requests
    from pct.notizie_utili import CNF_URL

    cnf_transport["body"] = b"<html>" + b"CNF " * 100000 + b"fine originale</html>"
    result = _response(requests.get, CNF_URL)
    assert result.status_code == 200
    assert result.content == cnf_transport["body"]
    assert b"".join(result.iter_content(chunk_size=65536)) == cnf_transport["body"]
    assert cnf_transport["http_calls"] == [CNF_URL]
    assert len(cnf_transport["calls"]) == 1
    assert "IUSENTRA/1.0" in " ".join(cnf_transport["calls"][0])


def test_cnf_redirect_esterno_bloccato_prima_di_contattarlo(cnf_transport):
    import requests
    from pct.notizie_utili import CNF_URL

    cnf_transport.update(status=302, redirect="http://127.0.0.1/internal")
    with pytest.raises(ValueError, match="reindirizzato"):
        _response(requests.get, CNF_URL)
    assert cnf_transport["http_calls"] == [CNF_URL]
    assert len(cnf_transport["calls"]) == 1


def test_cnf_non_trasforma_un_secondo_403_in_successo(cnf_transport):
    import requests
    from pct.notizie_utili import CNF_URL

    cnf_transport["status"] = 403
    with pytest.raises(requests.HTTPError):
        _response(requests.get, CNF_URL)


@pytest.mark.parametrize("failure", ["tls", "timeout", "oversized", "metadata", "oserror"])
def test_cnf_errori_del_trasporto_restano_errori(cnf_transport, failure):
    import requests
    import subprocess
    from pct.notizie_utili import CNF_URL

    if failure == "tls":
        cnf_transport["returncode"] = 60
    elif failure == "timeout":
        cnf_transport["exception"] = subprocess.TimeoutExpired("curl", 12)
    elif failure == "oversized":
        cnf_transport["body"] = b"x" * (3 * 1024 * 1024 + 1)
    elif failure == "metadata":
        cnf_transport["metadata"] = b"invalid metadata"
    else:
        cnf_transport["exception"] = OSError("unavailable")
    with pytest.raises(requests.RequestException):
        _response(requests.get, CNF_URL)


def test_altre_fonti_non_usano_il_recupero_cnf(cnf_transport):
    import requests

    with pytest.raises(requests.HTTPError):
        _response(requests.get, PST_GIUSTIZIA_URL)
    assert not cnf_transport["calls"]


def test_cnf_senza_curl_conserva_il_403(cnf_transport, monkeypatch):
    import requests
    from pct.notizie_utili import CNF_URL

    monkeypatch.setattr("shutil.which", lambda _name: None)
    with pytest.raises(requests.HTTPError):
        _response(requests.get, CNF_URL)
    assert not cnf_transport["calls"]


def test_cnf_non_esegue_un_trasporto_reale_con_getter_iniettato(cnf_transport):
    import requests
    from pct.notizie_utili import CNF_URL

    def injected(url, **kwargs):
        return requests.get(url, **kwargs)

    with pytest.raises(requests.HTTPError):
        _response(injected, CNF_URL)
    assert not cnf_transport["calls"]

@pytest.fixture
def cnf_reader_cache(monkeypatch):
    from pct import legal_update_web_verification as verification
    monkeypatch.setattr(verification, '_load_cached_download', lambda *_a, **_kw: (b'', ''))
    monkeypatch.setattr(verification, '_store_download_cache', lambda *_a, **_kw: None)
    return verification


def test_cnf_lettore_interno_legge_la_fonte_dopo_il_403(cnf_transport, cnf_reader_cache):
    cnf_transport['body'] = ('<html><head><title>Centenario CNF</title></head><body><main>'
        '<h1>Centenario del Consiglio Nazionale Forense</h1><p>26 novembre 2026</p>'
        '<p>Comunicazione istituzionale pubblicata dal Consiglio Nazionale Forense.</p>'
        '</main></body></html>').encode()
    result = cnf_reader_cache.fetch_official_reader_content(
        'https://www.consiglionazionaleforense.it/web/cnf-news/-/24697-449')
    assert result['ok'] is True
    assert result['source_name'] == 'Consiglio Nazionale Forense'
    assert any('Comunicazione istituzionale' in block for block in result['blocks'])
    assert len(cnf_transport['calls']) == 1


def test_cnf_lettore_interno_non_segue_redirect_non_ammessi(cnf_transport, cnf_reader_cache):
    cnf_transport.update(status=302, redirect='http://127.0.0.1/internal')
    content, _kind = cnf_reader_cache._download_limited(
        'https://www.consiglionazionaleforense.it/web/cnf-news/-/24697-449', timeout=8, max_bytes=3 * 1024 * 1024)
    assert content == b''
    assert len(cnf_transport['http_calls']) == 1
    assert len(cnf_transport['calls']) == 1


def test_cnf_lettore_interno_rispetta_il_budget_residuo(cnf_transport, cnf_reader_cache, monkeypatch):
    limits = iter([8.0, 2.5])
    monkeypatch.setattr(cnf_reader_cache, '_check_budget', lambda: next(limits, 2.5))
    content, _kind = cnf_reader_cache._download_limited(
        'https://www.consiglionazionaleforense.it/web/cnf-news/-/24697-449', timeout=8, max_bytes=3 * 1024 * 1024)
    assert content == cnf_transport['body']
    command = cnf_transport['calls'][0]
    assert float(command[command.index('--max-time') + 1]) == 2.5


def test_cnf_lettore_interno_non_supera_un_budget_esaurito(cnf_transport, cnf_reader_cache, monkeypatch):
    limits = iter([8.0])
    def budget():
        try:
            return next(limits)
        except StopIteration:
            raise cnf_reader_cache.VerificationBudgetExpired()
    monkeypatch.setattr(cnf_reader_cache, '_check_budget', budget)
    content, _kind = cnf_reader_cache._download_limited(
        'https://www.consiglionazionaleforense.it/web/cnf-news/-/24697-449', timeout=8, max_bytes=3 * 1024 * 1024)
    assert content == b''
    assert not cnf_transport['calls']


def test_cnf_lettore_preserva_il_limite_del_chiamante(cnf_transport, cnf_reader_cache):
    cnf_transport['body'] = b'x' * (3 * 1024 * 1024 + 1)
    cnf_transport['expected_max'] = 4 * 1024 * 1024
    content, _kind = cnf_reader_cache._download_limited(
        'https://www.consiglionazionaleforense.it/web/cnf-news/-/24697-449', timeout=8, max_bytes=4 * 1024 * 1024)
    assert content == cnf_transport['body']


def test_cnf_lettore_senza_trasporto_non_dichiara_successo(cnf_transport, cnf_reader_cache, monkeypatch):
    monkeypatch.setattr('shutil.which', lambda _name: None)
    result = cnf_reader_cache.fetch_official_reader_content(
        'https://www.consiglionazionaleforense.it/web/cnf-news/-/24697-449')
    assert result['ok'] is False
    assert not cnf_transport['calls']


def test_cnf_monitor_registra_la_disponibilita_della_fonte_originale(cnf_transport, tmp_path):
    from pct.legal_intelligence import GestioneLegalIntelligence
    manager = GestioneLegalIntelligence(str(tmp_path / 'monitor.json'), timeout=8)
    result = manager.monitor_source('cnf', aggiorna_cataloghi=False)
    assert result['ok'] is True
    assert result['run']['status_code'] == 200
    assert result['run']['official_url'] == 'https://www.consiglionazionaleforense.it/'
    assert 'TLS ridotta' not in result['run']['warning']
    assert len(cnf_transport['calls']) == 1


def test_cnf_monitor_con_client_iniettato_non_usa_la_rete_reale(cnf_transport, tmp_path):
    import requests
    from pct.legal_intelligence import GestioneLegalIntelligence
    manager = GestioneLegalIntelligence(str(tmp_path / 'monitor.json'), timeout=8)
    def injected(url, **kwargs):
        return requests.get(url, **kwargs)
    result = manager.monitor_source('cnf', request_get=injected, aggiorna_cataloghi=False)
    assert result['ok'] is False
    assert result['run']['status_code'] == 403
    assert not cnf_transport['calls']


def test_cnf_monitor_non_riduce_la_verifica_tls(cnf_transport, tmp_path, monkeypatch):
    import requests
    from pct.legal_intelligence import GestioneLegalIntelligence
    calls = []
    def invalid_certificate(url, **kwargs):
        calls.append(kwargs)
        raise requests.exceptions.SSLError('certificate invalid')
    monkeypatch.setattr(requests, 'get', invalid_certificate)
    manager = GestioneLegalIntelligence(str(tmp_path / 'monitor.json'), timeout=8)
    result = manager.monitor_source('cnf', aggiorna_cataloghi=False)
    assert result['ok'] is False
    assert calls and all(call.get('verify', True) is True for call in calls)
    assert not cnf_transport['calls']
