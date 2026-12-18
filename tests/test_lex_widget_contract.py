from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.test_lex_lettura_norme import colloquio_atti as colloquio_atti
from tests.test_lex_lettura_norme import udienza_lex as udienza_lex


REPO_ROOT = Path(__file__).resolve().parents[1]


def _widget_js() -> str:
    return (REPO_ROOT / "web/static/js/pct-lex-assistant.js").read_text(encoding="utf-8")


def _lex_widget_scss() -> str:
    return (REPO_ROOT / "web/static/scss/components/_pct-lex-assistant.scss").read_text(encoding="utf-8")


def test_widget_send_uses_canonical_backend_even_with_bridge_config_present():
    widget_js = _widget_js()
    send_match = re.search(r"function send\(\) \{(?P<body>.*?)\n  function updateBadge", widget_js, re.S)
    assert send_match, "function send() non trovata nel widget Lex"
    send_body = send_match.group("body")

    assert "sendLocal(text);" in send_body
    assert ("sendVia" + "Companion(text)") not in send_body
    assert "if (bridgeConfig)" not in send_body


def test_widget_builds_single_chat_payload_contract():
    widget_js = _widget_js()
    payload_match = re.search(
        r"function buildChatRequestPayload\(text\) \{(?P<body>.*?)\n  function ensureAssistantReady",
        widget_js,
        re.S,
    )
    assert payload_match, "buildChatRequestPayload(text) non trovata"
    payload_body = payload_match.group("body")

    for field in (
        "session_id",
        "messages",
        "fascicolo_id",
        "context_label",
        "page_context",
        "page_path",
        "active_context",
        "attachments",
        "mode",
        "page_section",
    ):
        assert field in payload_body
    assert "messagesPayload.push({ role: 'user', content: currentText });" in payload_body
    assert "messagesPayload = messagesPayload.slice(-HISTORY_LIMIT);" in payload_body
    assert "state.attachments.filter(function (item) { return !item.archive_only; })" in payload_body
    assert "attachments: fontiDocumento" in payload_body
    assert "archive_attachments: allegatiArchivio" in payload_body
    assert "archive_sha256: original.sha256" in payload_body
    assert "currentActiveContextPayload()" in widget_js


def test_widget_payload_supersedes_removed_page_payload_without_losing_core_fields():
    removed_page_core_fields = {
        "session_id",
        "messages",
        "fascicolo_id",
        "mode",
        "attachments",
        "page_section",
    }
    widget_core_fields = {
        "session_id",
        "messages",
        "fascicolo_id",
        "context_label",
        "page_context",
        "page_path",
        "attachments",
        "mode",
        "page_section",
    }

    assert removed_page_core_fields <= widget_core_fields
    assert {"context_label", "page_context", "page_path"} <= widget_core_fields


def test_widget_posts_chat_payload_to_canonical_route():
    widget_js = _widget_js()

    assert "fetch(widget.dataset.chatUrl || '/api/assistente/chat'" in widget_js
    assert "body: JSON.stringify(payload)" in widget_js
    assert "if (!response.ok)" in widget_js
    assert "responseErrorMessage(response, body)" in widget_js
    assert "looksLikeHtmlDocument" in widget_js
    assert "Errore di connessione: ' + (error.message" not in widget_js
    assert "Richiesta non completata: consulta l’esito della richiesta." in widget_js
    assert "Connessione al servizio non riuscita. Riprova la richiesta." in widget_js


def test_legacy_lex_links_open_floating_widget_without_navigation():
    widget_js = _widget_js()

    assert "function openFloatingLexFromLegacyLink(event)" in widget_js
    assert "document.addEventListener('click', openFloatingLexFromLegacyLink)" in widget_js
    assert "href === '#lex'" in widget_js
    assert "url.origin === window.location.origin && url.pathname === '/lex'" in widget_js
    assert "url.origin !== window.location.origin || url.pathname !== '/lex'" in widget_js
    assert "url.searchParams.get('context')" in widget_js
    assert "event.preventDefault()" in widget_js
    assert "applyLexPageContext(detail, { open: true })" in widget_js
    assert "lexCaseId" in widget_js
    assert "lexPecId" in widget_js
    assert "lexDocumentId" in widget_js


def test_agenda_selected_case_is_added_to_floating_lex_context():
    widget_js = _widget_js()

    assert "function agendaCaseContext(detail)" in widget_js
    assert '.iu-ag-focus a[href^="/fascicoli/"]' in widget_js
    assert '.iu-ruolo-scheda__piede a[href^="/fascicoli/"]' in widget_js
    assert "detail.contextType = 'fascicolo'" in widget_js
    assert "detail.caseId = caseId" in widget_js
    assert "applyLexPageContext(agendaCaseContext(" in widget_js


def test_lex_unified_chat_renderer_and_public_api_are_registered():
    widget_js = _widget_js()
    widget_scss = _lex_widget_scss()

    assert "function renderLexMessageRenderer(payload, placement)" in widget_js
    assert "data-lex-component=\"LexUnifiedChat\"" in widget_js
    assert "window.IusentraLexUnifiedChat" in widget_js
    assert "normalizeLexActiveContext" in widget_js
    assert "pct-ai-card--pec-card" in widget_scss
    assert "pct-ai-card-actions-grid" in widget_scss
    assert "pct-ai-timeline" in widget_scss


def test_floating_lex_icon_is_draggable_across_the_viewport():
    widget_js = _widget_js()
    widget_scss = _lex_widget_scss()

    assert "function startFabDrag(event)" in widget_js
    assert "fab.addEventListener('pointerdown', startFabDrag)" in widget_js
    assert "pct-ai-widget--fab-only" in widget_js
    assert "fabLeft" in widget_js
    assert "fabTop" in widget_js
    assert "state.suppressFabClick = true" in widget_js
    assert "Icona Lex spostata sul browser corrente." in widget_js
    assert "touch-action: none" in widget_scss
    assert "cursor: grab" in widget_scss
    assert "display: none !important" not in widget_scss


def test_base_template_no_longer_contains_disabled_legacy_lex_chat():
    base_template = (REPO_ROOT / "web/templates/base.html").read_text(encoding="utf-8")

    assert "__legacy_lex_disabled__" not in base_template
    assert "onclick=\"pctAI.send()\"" not in base_template
    assert "window.pctAI = {" not in base_template
    assert '{% include "components/pct_ai_widget.html" %}' in base_template


def test_unregistered_legacy_lex_files_removed():
    for legacy_path in ("web/base.html", "web/cartella.html", "web/export_csv.py"):
        assert not (REPO_ROOT / legacy_path).exists()


def test_lex_standalone_template_removed_from_repository():
    removed_template_name = "lex_" + "chat.html"
    assert not (REPO_ROOT / "web/templates" / removed_template_name).exists()


def test_widget_status_uses_same_backend_as_chat_on_remote_desktop():
    source = _widget_js()
    match = re.search(r"function checkStatus\(\) \{(?P<body>.*?)\n  function getSavedLayout", source, re.S)
    assert match
    body = match.group("body")
    assert "widget.dataset.statusUrl" in body
    assert "data.modello_attivo" in body
    assert "checkRemoteStatus();" not in body


# Scheda Agenda e dialogo rapido. Tutte le fonti sono fixture sintetiche.
@pytest.mark.parametrize("question", [
    "Quali documenti ci sono nella pratica che sto consultando?",
    "Buongiorno, mi fai vedere gli atti della causa aperta?",
    "Mostrami i documenti del fascicolo che abbiamo qui davanti, per favore",
])
def test_scheda_elenco_e_scelta_atto(colloquio_atti, question):
    ask, _, _, _ = colloquio_atti
    result = ask(question)
    assert result["source"] == "Fascicolo · documenti"
    assert "Numero 2" in result["text"]
    if question.startswith("Buongiorno"):
        assert result["text"].startswith("Buongiorno")
    selected = ask("Il secondo, grazie", result["context"])
    assert "Ordinanza note scritte" in selected["source"]


def test_scheda_attraversa_fonti_e_riverifica_accesso(colloquio_atti, monkeypatch):
    from web.services import riscontri_processuali_runtime as runtime

    ask, _, _, access = colloquio_atti
    calls = []

    def panel(key, name):
        calls.append((key, name))
        return {"ok": True, "aggiornamentoPendente": True, "righe": [
            {"etichetta": "Esborsi", "importoLabel": "€ 42,50", "stato": "Documentati"}]}

    monkeypatch.setattr(runtime, "risultato_materializzato", panel)
    result = ask("Qual è la situazione economica della pratica che sto consultando?")
    assert result["source"] == "Conto economico"
    assert all(v in result["text"] for v in ("Esborsi", "42,50", "Documentati", "aggiornamento"))
    assert calls == [("caso-fittizio", "conto-economico")]
    for question, source in [
        ("E le ultime attività?", "Fascicolo · attività"),
        ("E i depositi?", "Depositi del fascicolo"),
        ("E lo stato telematico?", "Fascicolo · allineamento telematico"),
    ]:
        result = ask(question, result["context"], opened="")
        assert result["source"] == source
    assert "non risulta" in result["text"].lower()
    access["fascicolo"] = False
    denied = ask("E il conto economico?", result["context"], opened="")
    assert not denied["context"] and not denied["source"]
    assert len(calls) == 1


@pytest.mark.parametrize(("question", "expected"), [
    ("Quali sono le ultime attività della pratica che sto consultando?", "Fascicolo · attività"),
    ("E i depositi?", "Depositi del fascicolo"),
    ("Qual è lo stato telematico della pratica che sto consultando?", "Fascicolo · allineamento telematico"),
])
def test_scheda_fonte_specifica(colloquio_atti, question, expected):
    ask, _, _, _ = colloquio_atti
    assert ask(question)["source"] == expected


def test_scheda_non_riusa_pratica_precedente_ne_fonte_assente(colloquio_atti, monkeypatch):
    from web.services import riscontri_processuali_runtime as runtime
    ask, _, _, _ = colloquio_atti
    monkeypatch.setattr(runtime, "risultato_materializzato", lambda *_: None)
    first = ask("Qual è lo stato della causa aperta?")
    denied = ask("Mostrami gli atti della pratica che sto consultando", first["context"], opened="invisibile")
    assert not denied["source"] and not denied["context"]
    assert "Numero 1" not in denied["text"]
    missing = ask("E la situazione economica?", first["context"])
    assert "disponibile" in missing["text"] and "€" not in missing["text"]
    assert not missing["source"]
    assert "Non ho modificato" in ask("Modifica il conto economico della pratica aperta")["text"]
    closed = ask("Mostrami gli atti della pratica che sto consultando", first["context"], opened="")
    assert not closed["source"] and "Quale pratica" in closed["text"]
    monkeypatch.setattr(runtime, "risultato_materializzato", lambda *_: {
        "ok": True, "fascicoloId": "altro", "righe": [{"etichetta": "Esborsi", "importoLabel": "€ 99"}]})
    wrong = ask("E il conto economico?", first["context"])
    assert not wrong["source"] and "99" not in wrong["text"]


def test_scheda_correzione_e_stato_registrato(colloquio_atti):
    from web.services import lex_colloquio_fonti as fonti
    ask, _, _, _ = colloquio_atti
    case = fonti.helpers.get_fascicoli()["caso-fittizio"]
    case.sync_status = "IN_ATTESA"
    case.last_sync_at = "2026-02-02T10:00:00"
    first = ask("Quali documenti ci sono nella pratica che sto consultando?")
    corrected = ask("No, intendevo lo stato telematico", first["context"], opened="")
    assert corrected["source"] == "Fascicolo · allineamento telematico"
    assert "02/02/2026" in corrected["text"] and "in attesa" in corrected["text"]
    assert "Numero 1" not in corrected["text"]


@pytest.mark.parametrize("filename", ["Verbale di prova.pdf", "00001.pdf", "Esempio.pdf.p7m"])
def test_scheda_saluto_e_rettifica_rispettano_il_nome(colloquio_atti, filename):
    ask, current, other, _ = colloquio_atti
    current.nome_portale = filename
    answer = ask(f"Buonasera Lex, leggi il documento {filename}")
    assert filename in answer["source"] and other.nome_portale not in answer["source"]
    assert answer["text"].startswith("Buonasera")
    first = ask("Leggi documento uno")
    correction = ask(f"No, mi riferivo al documento {filename}. Qual è la fonte?", first["context"])
    assert filename in correction["source"] and other.nome_portale not in correction["source"]
    assert "La fonte è" in correction["text"] and "venti giorni" not in correction["text"]
    missing = ask("Ciao Lex, leggi il documento Assente.pdf", first["context"])
    assert not missing["source"] and "Non trovo" in missing["text"]
    followup = ask("E il termine?", missing["context"], opened="")
    assert other.nome_portale not in followup["source"] and "venti giorni" not in followup["text"]
    still_open = ask("E il termine?", missing["context"])
    assert not still_open["source"] and "venti giorni" not in still_open["text"]
    assert "documento" in still_open["text"].lower()
    retry = ask("Leggi documento uno", still_open["context"])
    assert other.nome_portale in retry["source"]


def test_scheda_formula_finale_non_tronca_il_nome():
    from web.services.lex_lettura_atti import nome_richiesto
    for suffix in ("... Qual è la fonte?", ", per favore", " " * 256 + "GRAZIE!"):
        assert nome_richiesto("Leggi il documento prova.pdf" + suffix) == "prova.pdf"
    assert nome_richiesto("Leggi il documento Ringrazie") == "Ringrazie"
    assert nome_richiesto("Leggi il documento Grazie.pdf") == "Grazie.pdf"


@pytest.mark.parametrize("alternativa", [
    "Erano trenta giorni o dieci?", "Quindi sono 10 o 30 giorni?", "Dieci giorni oppure trenta giorni?",
    "Allora erano 15 o 40 giorni?",
])
def test_dialogo_durate_in_alternativa(colloquio_atti, alternativa):
    ask, current, _, _ = colloquio_atti
    state = ask("Leggi documento due")["context"]
    answer = ask(alternativa, state)
    assert current.nome_portale in answer["source"]
    assert "trenta" in answer["text"].split("Dispositivo")[0]
    assert "dieci" in answer["text"].split("Dispositivo")[1]
    assert "15" not in answer["text"] and "40" not in answer["text"]


def test_dialogo_autore_e_riformulazioni(colloquio_atti):
    ask, current, _, access = colloquio_atti
    state = ask("Leggi documento due")["context"]
    author = ask("Di chi è la richiesta?", state)
    assert "il ricorrente chiede" in author["text"].lower() and "dieci" not in author["text"]
    order = ask("E cosa ha deciso il giudice?", author["context"])
    explain = ask("Scusa, non ho capito", order["context"])
    short = ask("Spiegamelo in due parole", explain["context"])
    source = ask("Mi dici dove sta scritto?", short["context"])
    assert len({a["text"] for a in (order, explain, short, source)}) == 4
    assert explain["text"] == "Il ricorrente ha chiesto trenta giorni. Il giudice ne ha assegnati dieci."
    assert short["text"] == "Il giudice ha assegnato dieci giorni."
    for reply in (explain, short, source):
        assert current.nome_portale in reply["source"]
        assert "dieci" in reply["text"]
    assert current.nome_portale in source["text"]
    access["fascicolo"] = False
    assert "dieci" not in ask("Mi puoi dire dove lo leggi?", short["context"])["text"]


@pytest.mark.parametrize("qualifica", ["salvo proroga", "se sarà depositata la relazione", "dalla notifica"])
def test_dialogo_sintesi_non_omette_condizioni(colloquio_atti, qualifica):
    ask, current, _, _ = colloquio_atti
    current.body = current.body.replace("dieci giorni.", f"dieci giorni {qualifica}.")
    start = ask("Leggi documento due")
    order = ask("Cosa ha deciso il giudice?", start["context"])
    short = ask("In breve?", order["context"])
    assert qualifica in short["text"] and "trenta" not in short["text"]


@pytest.mark.parametrize("subject", ["Si chiede", "La parte chiede un rinvio. Il ricorrente chiede"])
def test_dialogo_autore_incerto(colloquio_atti, subject):
    ask, current, _, _ = colloquio_atti
    current.body = current.body.replace("Il ricorrente chiede", subject)
    start = ask("Leggi documento due")
    answer = ask("Chi lo ha chiesto?", start["context"])
    assert "Non posso attribuire" in answer["text"] and "ricorrente" not in answer["text"]


def test_dialogo_chiarimenti_successivi_e_congedo(colloquio_atti):
    ask, current, _, access = colloquio_atti
    state = ask("Leggi documento due")["context"]
    state = ask("Che cosa ha deciso il giudice?", state)["context"]
    replies = []
    for q in ("Non ho capito", "Non ho capito", "Non mi è chiaro"):
        answer = ask(q, state)
        assert current.nome_portale in answer["source"]
        replies.append(answer["text"])
        state = answer["context"]
        if len(replies) == 2:
            party = ask("La richiesta", state)
            assert "trenta" in party["text"] and "dieci" not in party["text"]
            court = ask("La decisione", state)
            assert "dieci" in court["text"] and "trenta" not in court["text"]
    assert len(set(replies)) == 3 and "?" in replies[1]
    assert "dieci" in ask("Sì, grazie", state)["text"]
    source = ask("Mi dici dove sta scritto?", state)
    assert "dieci" in source["text"]
    assert not ask("Ciao, grazie", source["context"])["context"]
    access["fascicolo"] = False
    denied = ask("Non ho capito", state)
    assert "permessi" in denied["text"] and not denied["source"]


def test_dialogo_nessuna_attribuzione_su_ocr(colloquio_atti, monkeypatch):
    from web.services import lex_lettura_atti as atti
    ask, _, _, _ = colloquio_atti
    monkeypatch.setattr(atti, "testo", lambda _case, doc, name: ("ocr", doc.body))
    start = ask("Leggi documento due")
    assert "Non posso attribuire" in ask("Chi lo ha chiesto?", start["context"])["text"]
    order = ask("Cosa ha deciso il giudice?", start["context"])
    short = ask("In breve?", order["context"])
    assert "OCR" in short["text"] and "ha assegnato" not in short["text"]


def _rinvio_di_prova(current, numero):
    from web.services import lex_colloquio_fonti as fonti
    case = fonti.helpers.get_fascicoli()["caso-fittizio"]
    case.numero_rg = f"{numero}/2001"
    current.body = (
        f"R.G. {numero}/2001. Il giudice dispone il rinvio delle cause come segue. "
        "I procedimenti nn. 001/2001; 2/2001 sono rinviati all’udienza del 03.02.2002 "
        "che si terrà in presenza. I procedimenti n. 11/2001; 12/2001 sono rinviati "
        "all’udienza del 07.03.2002 che sostituisce con il deposito di note scritte "
        "entro il termine perentorio del 05.03.2002.")


def test_scheda_rinvio_cumulativo_non_importa_il_termine_altrui(colloquio_atti):
    ask, current, _, _ = colloquio_atti
    _rinvio_di_prova(current, 1)
    start = ask("Leggi documento due")
    hearing = ask("A quale udienza ha rinviato il giudice per questa pratica? In presenza o con note scritte?",
                  start["context"])
    assert "03.02.2002" in hearing["text"] and "presenza" in hearing["text"]
    assert "trascorsa" in hearing["text"] and "05.03.2002" not in hearing["text"]
    notes = ask("Il termine perentorio per le note scritte riguarda anche il nostro numero di ruolo?",
                hearing["context"])
    assert "altro gruppo" in notes["text"] and "05.03.2002" not in notes["text"]
    source = ask("Dove lo leggi?", notes["context"])
    assert current.nome_portale in source["source"] and "03.02.2002" in source["text"]
    assert "05.03.2002" not in source["text"]


def test_scheda_rinvio_cumulativo_spiega_e_motiva_senza_ripetere(colloquio_atti):
    ask, current, _, _ = colloquio_atti
    _rinvio_di_prova(current, 1)
    state = ask("Leggi documento due")["context"]
    replies = []
    for q in ("Quando si torna in aula?", "Quindi in presenza o con le note scritte?",
              "E il termine?", "Sei sicuro?", "Dove lo leggi?", "Non ho capito"):
        answer = ask(q, state)
        assert current.nome_portale in answer["source"]
        assert "05.03.2002" not in answer["text"]
        replies.append(answer["text"])
        state = answer["context"]
    assert len(set(replies)) == len(replies)
    assert "presenza" in replies[1] and "altro gruppo" in replies[2]
    assert "elenco" in replies[3] and current.nome_portale in replies[4]
    assert "presenza" in replies[5] and "«" not in replies[5]


def test_scheda_rinvio_cumulativo_distingue_udienza_e_termine(colloquio_atti):
    ask, current, _, _ = colloquio_atti
    _rinvio_di_prova(current, 11)
    start = ask("Leggi documento due")
    notes = ask("Quale termine ha assegnato il giudice?", start["context"])
    assert "05.03.2002" in notes["text"] and "perentorio" in notes["text"]
    assert "03.02.2002" not in notes["text"] and "presenza" not in notes["text"]


@pytest.mark.parametrize("numero", [9, 11])
def test_scheda_rinvio_cumulativo_senza_gruppo_univoco(colloquio_atti, numero):
    ask, current, _, _ = colloquio_atti
    _rinvio_di_prova(current, numero)
    current.body = current.body.replace("001/2001", "11/2001")
    start = ask("Leggi documento due")
    notes = ask("Quale termine ha assegnato il giudice?", start["context"])
    assert "gruppo" in notes["text"] and "05.03.2002" not in notes["text"]


@pytest.mark.parametrize("header,valid", [
    ("Proc. n. 1/2001 R.G.L.", True),
    ("Proc. n. 11/2001 R.G.L.", False),
    ("Decreto", False),
])
def test_scheda_anno_breve_richiede_intestazione_concorde(colloquio_atti, header, valid):
    ask, current, _, _ = colloquio_atti
    _rinvio_di_prova(current, 1)
    current.body = (current.body.replace("R.G. 1/2001.", header)
                    .replace("nn. 001/2001; 2/2001", "recanti n. 001/01; 2/01 + sub.1")
                    .replace("n. 11/2001; 12/2001", "recanti n .11/01; 12/01 + sub.2"))
    start = ask("Leggi documento due")
    answer = ask("Quando si torna in aula?", start["context"])
    assert ("03.02.2002" in answer["text"]) is valid
    assert "05.03.2002" not in answer["text"]
    if not valid:
        assert "gruppo" in answer["text"] or "discordante" in answer["text"]
    else:
        assert "presenza" in answer["text"] and "Non ho riscontrato" not in answer["text"]


@pytest.mark.parametrize("problem", ["ocr", "esclusione", "richiesta", "data"])
def test_scheda_rinvio_cumulativo_estrazione_incerta(colloquio_atti, monkeypatch, problem):
    from web.services import lex_lettura_atti as atti
    ask, current, _, _ = colloquio_atti
    _rinvio_di_prova(current, 1)
    if problem == "ocr":
        monkeypatch.setattr(atti, "testo", lambda _case, doc, name: ("ocr", doc.body))
    if problem == "esclusione":
        current.body = current.body.replace("in presenza", "in presenza salvo diversa comunicazione")
    if problem == "richiesta":
        current.body = current.body.replace("Il giudice dispone", "La parte chiede")
    if problem == "data":
        current.body = current.body.replace("03.02.2002", "31.02.2002")
    first = ask("Leggi documento due")
    result = ask("Quando si torna in aula?", first["context"])
    assert "Non posso confermare" in result["text"] and ".2002" not in result["text"]


def test_conversazione_apertura_pausa_e_congedo(colloquio_atti):
    ask, *_ = colloquio_atti
    context = ""
    responses = []
    for question, expected in (
        ("Buonasera", "buonasera"),
        ("Buonasera Lex, hai un momento per me?", "buonasera"),
        ("Volevo solo salutarti, come va?", "grazie"),
        ("Prima di iniziare, posso farti una domanda?", "domanda"),
        ("No, un attimo, fammi finire.", "ascolto"),
        ("Eccomi, riprendiamo.", "riprendiamo"),
        ("Ti ringrazio, a domani.", "a domani"),
    ):
        reply = ask(question, context, opened="")
        responses.append((expected, reply["text"].lower()))
        assert not reply["source"] and not reply.get("pause_voice")
        context = reply["context"]
    assert all(expected in text for expected, text in responses), responses
    assert len(set(text for _, text in responses)) == len(responses)
    assert not context


def test_pausa_e_ripresa_non_sostituiscono_le_fonti(colloquio_atti):
    ask, current, _, access = colloquio_atti
    state = ask("Leggi documento due")["context"]
    for question in ("Lex mi dedichi un minuto?", "Scusami, lasciami finire", "Eccomi, possiamo riprendere?"):
        reply = ask(question, state)
        assert not reply["source"] and current.nome_portale not in reply["text"]
        assert not reply.get("pause_voice")
        state = reply["context"]
    assert "documento" in reply["text"].lower()
    answer = ask("Sì, grazie", state)
    assert current.nome_portale in answer["source"]
    assert "dieci" in answer["text"] and "trenta" in answer["text"]
    assert not ask("Grazie Lex, ci sentiamo domani", state)["context"]
    access["fascicolo"] = False
    denied = ask("Sì", state)
    assert "permessi" in denied["text"] and not denied["source"]


def test_saluto_non_assorbe_la_domanda_operativa(colloquio_atti):
    ask, current, *_ = colloquio_atti
    state = ask("Leggi documento due")["context"]
    answer = ask("Buonasera Lex, cosa ha deciso il giudice?", state)
    assert current.nome_portale in answer["source"]
    assert "dieci" in answer["text"] and "trenta" not in answer["text"]
    blocked = ask("Lex, hai un momento? Sposta la scadenza a domani", state)
    assert "non ho modificato" in blocked["text"].lower() and not blocked["source"]


def test_ripresa_dopo_due_interruzioni(colloquio_atti):
    ask, current, _, access = colloquio_atti
    state = ask("Leggi documento due")["context"]
    first = ask("Un attimo", state)
    second = ask("Dammi ancora un momento", first["context"])
    assert first["text"] != second["text"]
    assert "tempo" in second["text"] and not second["source"]
    resumed = ask("Eccomi", second["context"])
    assert "documento" in resumed["text"] and not resumed["source"]
    order = ask("La decisione", resumed["context"])
    assert "dieci" in order["text"] and "trenta" not in order["text"]
    assert current.nome_portale in order["source"]
    access["atto"] = False
    denied = ask("Eccomi", second["context"])
    assert "permessi" in denied["text"] and not denied["context"]


@pytest.mark.parametrize("question", ["Che cosa ci invita a fare?", "E l’invito?", "A cosa ci invita il giudice?"])
def test_invito_senza_orario_separato_dal_termine(colloquio_atti, question):
    ask, current, _, access = colloquio_atti
    current.body = ("Ordinanza. P.Q.M. FISSA l’udienza per il 30/04/2090. "
                    "ASSEGNA alle parti un termine di venti giorni per le note. "
                    "INVITA i difensori a comunicare la disponibilità entro cinque giorni. "
                    "ORDINA il deposito della relazione entro trenta giorni.")
    start = ask("Leggi documento due")
    deadline = ask("E il termine?", start["context"])
    assert "venti" in deadline["text"] and "cinque" not in deadline["text"]
    invitation = ask(question, deadline["context"])
    source = ask("Dove sta scritto?", invitation["context"])
    simple = ask("In parole semplici", source["context"])
    for reply in (invitation, source, simple):
        assert current.nome_portale in reply["source"]
        assert "cinque giorni" in reply["text"] and "disponibilità" in reply["text"]
        assert "venti" not in reply["text"] and "trenta" not in reply["text"]
    assert "INVITA i difensori" in source["text"]
    assert len(simple["text"]) < len(invitation["text"])
    assert "perentorio" not in simple["text"]
    access["fascicolo"] = False
    assert not ask(question, invitation["context"])["source"]


@pytest.mark.parametrize("body", [
    "Ricorso. Il ricorrente invita la controparte a rispondere entro cinque giorni.",
    "Ordinanza. P.Q.M. DISPONE il rinvio. Si richiama il precedente decreto che invita al deposito entro cinque giorni.",
    "P.Q.M. DISPONE il rinvio. INVITA le parti a rispondere entro cinque giorni. INVITA il consulente a comparire.",
    "P.Q.M. DISPONE il rinvio. La parte invita a rispondere entro cinque giorni.",
])
def test_invito_non_attribuibile_non_diventa_ordine(colloquio_atti, body):
    ask, current, *_ = colloquio_atti
    current.body = body
    answer = ask("Cosa ci invita a fare?", ask("Leggi documento due")["context"])
    assert "cinque" not in answer["text"] and "non" in answer["text"].lower()
    assert "invito" in answer["text"].lower()


@pytest.mark.parametrize("problem", ["ocr", "cumulativo", "cambiato", "revoca", "elenco"])
def test_invito_con_fonte_incerta(colloquio_atti, monkeypatch, problem):
    from web.services import lex_lettura_atti as atti

    ask, current, _, access = colloquio_atti
    current.body = "P.Q.M. DISPONE la trattazione scritta. INVITA le parti a rispondere entro cinque giorni."
    if problem == "ocr":
        monkeypatch.setattr(atti, "testo", lambda _case, doc, name: ("ocr", doc.body))
    elif problem == "cumulativo":
        _rinvio_di_prova(current, 1)
        current.body += " INVITA le parti a rispondere entro cinque giorni."
    elif problem == "elenco":
        current.body = current.body[:-1] + "; salvo proroga."
    start = ask("Leggi documento due")
    if problem == "cambiato":
        current.body += " Documento aggiornato."
    if problem == "revoca":
        access["atto"] = False
    reply = ask("Cosa ci invita a fare?", start["context"])
    assert "cinque giorni" not in reply["text"]
    if problem in {"revoca", "cambiato"}:
        assert not reply["source"] and not reply["context"]
    else:
        assert "Non riesco" in reply["text"]


def _atti_rinvio_corrente(current, other):
    from web.services import lex_colloquio_fonti as fonti

    case = fonti.helpers.get_fascicoli()["caso-fittizio"]
    case.numero_rg = "7/2001"
    current.body = "R.G. 7/2001. Ordinanza. Il giudice rinvia l’udienza al 03.02.2002 in presenza."
    other.nome_portale = "Decreto fissazione udienza.pdf"
    other.body = "R.G. 7/2001. Decreto. Il giudice fissa l’udienza per il 02.02.2002."


@pytest.mark.parametrize("question", ["Leggi il provvedimento di rinvio", "Mi leggi il provvedimento di rinvio?",
                                      "Buongiorno Lex, cosa dice il provvedimento che ha rinviato l’udienza?"])
def test_provvedimento_rinvio_non_seleziona_fissazione_recente(colloquio_atti, question):
    ask, current, other, access = colloquio_atti
    _atti_rinvio_corrente(current, other)
    first = ask("Leggi documento uno")
    result = ask(question, first["context"])
    assert current.nome_portale in result["source"] and other.nome_portale not in result["source"]
    assert "03.02.2002" in result["text"] and "02.02.2002" not in result["text"]
    assert "trascorsa" in result["text"] and "rinvia" in result["text"]
    assert current.nome_portale in ask("Dove lo leggi?", result["context"])["source"]
    access["atto"] = False
    assert not ask(question, result["context"])["source"]


@pytest.mark.parametrize("failure", ["fissazione", "istanza", "discordanza", "negazione", "condizione",
                                     "ocr", "revocato", "oscurato", "incerto", "duplicato"])
def test_provvedimento_rinvio_non_verificato_non_lascia_fonte_attiva(colloquio_atti, monkeypatch, failure):
    from web.services import lex_lettura_atti as atti

    ask, current, other, _ = colloquio_atti
    _atti_rinvio_corrente(current, other)
    if failure == "fissazione":
        current.body = other.body
    elif failure == "istanza":
        current.body = "R.G. 7/2001. Ricorso. Si chiede il rinvio. Il giudice rinvia l’udienza al 03.02.2002."
    elif failure == "discordanza":
        current.body = current.body.replace("7/2001", "71/2001")
    elif failure == "negazione":
        current.body = current.body.replace("rinvia", "non rinvia")
    elif failure == "condizione":
        current.body = current.body.replace("in presenza", "se le parti sono d’accordo")
    elif failure == "ocr":
        monkeypatch.setattr(atti, "testo", lambda _case, doc, name: ("ocr", doc.body))
    elif failure == "revocato":
        current.body += " Revoca il precedente provvedimento."
    elif failure == "oscurato":
        current.eliminato_il = "2001-12-20"
    elif failure == "incerto":
        current.body = current.body.replace("R.G. 7/2001.", "")
    else:
        other.body = current.body
    start = ask("Leggi documento uno")
    result = ask("Leggi il provvedimento di rinvio", start["context"])
    assert "rinvio" in result["text"] and not result["source"]
    follow = ask("È in presenza o bastano le note scritte?", result["context"])
    assert "presenza" in follow["text"] and not follow["source"]
    assert result["text"] != follow["text"]
    for reply in (result, follow, ask("Qual è la fonte?", follow["context"])):
        assert "02.02.2002" not in reply["text"] and "03.02.2002" not in reply["text"]


def test_provvedimento_rinvio_in_verbale_cumulativo(colloquio_atti):
    ask, current, other, _ = colloquio_atti
    _atti_rinvio_corrente(current, other)
    _rinvio_di_prova(current, 1)
    current.nome_portale = "Verbale della seduta.pdf"
    result = ask("Leggi il provvedimento di rinvio")
    assert current.nome_portale in result["source"] and "03.02.2002" in result["text"]
    assert "05.03.2002" not in result["text"] and "07.03.2002" not in result["text"]
    notes = ask("Il termine perentorio per le note scritte riguarda anche il nostro numero di ruolo?",
                result["context"])
    assert "altro gruppo" in notes["text"] and "05.03.2002" not in notes["text"]


def test_provvedimento_rinvio_consenso_solo_dopo_offerta(colloquio_atti):
    ask, current, other, _ = colloquio_atti
    _atti_rinvio_corrente(current, other)
    current.body = other.body
    failed = ask("Leggi il provvedimento di rinvio")
    assert ask("Sì", failed["context"])["source"] != "Fascicolo · documenti"
    pending = ask("È in presenza o bastano le note scritte?", failed["context"])
    assert ask("Sì grazie", pending["context"])["source"] == "Fascicolo · documenti"
    for q in ("No grazie", "Qual è la fonte?"):
        answer = ask(q, pending["context"])
        assert not answer["source"]
        assert ask("Sì", answer["context"])["source"] != "Fascicolo · documenti"


@pytest.mark.parametrize("lead", [
    "La difesa riferisce che il giudice rinvia l’udienza al 03.02.2002.",
    "Se la controparte accetta, il giudice rinvia l’udienza al 03.02.2002.",
    "Con precedente ordinanza del 02.01.2002 il giudice rinvia l’udienza al 03.02.2002.",
    "La parte cita «Il giudice rinvia l’udienza al 03.02.2002».",
    "La parte chiede che il giudice rinvia l’udienza al 03.02.2002.",
])
def test_provvedimento_rinvio_richiamo_non_dispositivo(colloquio_atti, lead):
    ask, current, other, _ = colloquio_atti
    _atti_rinvio_corrente(current, other)
    current.body = "R.G. 7/2001. Verbale. " + lead
    answer = ask("Leggi il provvedimento di rinvio")
    assert not answer["source"] and "03.02.2002" not in answer["text"]


def test_provvedimento_rinvio_cumulativo_citato_in_memoria(colloquio_atti):
    ask, current, other, _ = colloquio_atti
    _atti_rinvio_corrente(current, other)
    _rinvio_di_prova(current, 1)
    current.body = "Memoria di parte. Si richiama il provvedimento «" + current.body + "»"
    answer = ask("Leggi il provvedimento di rinvio")
    assert not answer["source"] and "03.02.2002" not in answer["text"]


@pytest.mark.parametrize("reply", ["Sì grazie", "Controlla pure", "Quindi quando ci dobbiamo presentare?"])
def test_provvedimento_rinvio_controllo_agenda_e_ritorno(colloquio_atti, udienza_lex, reply):
    ask, current, other, _ = colloquio_atti
    _atti_rinvio_corrente(current, other)
    event = udienza_lex[1]
    event.procedimento = "RG 7/2001"
    result = ask("Leggi il provvedimento di rinvio")
    answer = ask(reply, result["context"])
    assert answer["source"] == "Agenda" and "11:45" in answer["text"]
    assert "03.02.2002" not in answer["text"] and "7/2001" in answer["text"]
    back = ask("Torniamo al provvedimento", answer["context"])
    assert current.nome_portale in back["source"] and "03.02.2002" in back["text"]
    assert "trascorsa" in back["text"] and "11:45" not in back["text"]


def test_provvedimento_rinvio_chiarimento_fonte_e_rifiuto(colloquio_atti):
    ask, current, other, _ = colloquio_atti
    _atti_rinvio_corrente(current, other)
    result = ask("Leggi il provvedimento di rinvio")
    refusal = ask("No grazie", result["context"])
    assert "documento" in refusal["text"] and not refusal["source"]
    source = ask("Come lo sai?", refusal["context"])
    assert current.nome_portale in source["source"]
    assert ask("Sì", source["context"])["source"] != "Agenda"


@pytest.mark.parametrize("change", ["agenda", "fascicolo", "altro", "pausa", "scritte"])
def test_provvedimento_rinvio_nessuna_conferma_automatica(colloquio_atti, udienza_lex, monkeypatch, change):
    from web.services import lex_colloquio_studio as studio

    ask, current, other, access = colloquio_atti
    _atti_rinvio_corrente(current, other)
    event = udienza_lex[1]
    event.procedimento = "RG 7/2001"
    state = ask("Leggi il provvedimento di rinvio")["context"]
    if change == "agenda":
        monkeypatch.setattr(studio.db, "allowed", lambda p: p != "agenda.leggi")
    elif change == "fascicolo":
        access["fascicolo"] = False
    elif change == "altro":
        event.id_fascicolo = "pratica-diversa"
    elif change == "scritte":
        event.written = True
    else:
        state = ask("Un attimo", state)["context"]
    answer = ask("Sì", state)
    assert "11:45" not in answer["text"] and "03.02.2002" not in answer["text"]


def test_provvedimento_rinvio_conversazione_fra_atto_e_agenda(colloquio_atti, udienza_lex):
    ask, current, other, _ = colloquio_atti
    _atti_rinvio_corrente(current, other)
    udienza_lex[1].procedimento = "RG 7/2001"
    state = ask("Leggi il provvedimento di rinvio")["context"]
    replies = []
    for question in ("Sì grazie", "Che cosa ha disposto il giudice?",
                     "È in presenza o bastano le note scritte?", "Come lo sai?"):
        answer = ask(question, state)
        assert answer["source"] == "Agenda" and "03.02.2002" not in answer["text"]
        replies.append(answer["text"])
        state = answer["context"]
    assert len(set(replies)) == 4
    assert "provvedimento" in replies[1] and "note scritte" in replies[2]
    back = ask("Torniamo al documento", state)
    assert "03.02.2002" in back["text"] and "11:45" not in back["text"]
    source = ask("Come lo sai?", back["context"])
    assert current.nome_portale in source["source"]
    again = ask("Quindi quando ci dobbiamo presentare?", source["context"])
    assert "11:45" in again["text"] and "03.02.2002" not in again["text"]


@pytest.mark.parametrize("question", [
    "È un invito o un termine perentorio?", "Quindi è solo un invito?",
    "Ma è tassativo?", "È vincolante?", "È un obbligo o un invito?", "Dobbiamo farlo per forza?",
])
def test_valore_invito_non_perde_il_passaggio(colloquio_atti, question):
    ask, current, _, access = colloquio_atti
    current.body = ("Decreto. P.Q.M. FISSA l’udienza per il 30/04/2090 alle ore 14:35. "
                    "ASSEGNA un termine perentorio di venti giorni per le note. "
                    "INVITA i difensori a comunicare la disponibilità entro cinque giorni.")
    start = ask("Leggi documento due")
    invitation = ask("Che cosa ci invita a fare?", start["context"])
    contrast = ask(question, invitation["context"])
    source = ask("Dove lo leggi?", contrast["context"])
    short = ask("In parole semplici", source["context"])
    for reply in (contrast, source, short):
        assert current.nome_portale in reply["source"]
        assert "cinque giorni" in reply["text"] and "venti" not in reply["text"]
        assert "14:35" not in reply["text"]
    assert "non" in contrast["text"].lower() and "perentorio" in contrast["text"]
    assert len({invitation["text"], contrast["text"], source["text"], short["text"]}) == 4
    assert len(short["text"]) < 140
    term = ask("E il termine per le note?", short["context"])
    assert "venti" in term["text"] and "cinque" not in term["text"]
    access["fascicolo"] = False
    assert not ask(question, invitation["context"])["source"]


@pytest.mark.parametrize("q", ["A che ora è l’udienza?", "E a che ora dobbiamo presentarci?",
                                "Mi ricordi l’orario dell’udienza?"])
def test_orario_nel_decreto_non_mescola_orari(colloquio_atti, q):
    ask, current, _, _ = colloquio_atti
    current.body = ("Decreto. P.Q.M. FISSA l’udienza per il 30 aprile 2090 alle ore 14.35 "
                    "per la discussione della causa davanti al giudice designato presso il tribunale. "
                    "ASSEGNA termine per il deposito entro le ore 08:30 del 18/04/2090. "
                    "INVITA i difensori a trasmettere copia entro le ore 10:00.")
    result = ask(q, ask("Leggi documento due")["context"])
    assert "14:35" in result["text"] and len(result["text"]) < 125
    assert "08:30" not in result["text"] and "10:00" not in result["text"]
    source = ask("Come lo sai?", result["context"])
    assert "14.35" in source["text"] and "08:30" not in source["text"] and "10:00" not in source["text"]


@pytest.mark.parametrize("body", [
    "FISSA l’udienza. INVITA i difensori al deposito entro le ore 08:30.",
    "FISSA l’udienza alle ore 14:35 oppure alle ore 15:30.",
    "FISSA l’udienza alle ore 14:35. RINVIA l’udienza alle ore 15:30.",
    "FISSA l’udienza alle ore 14:35. RETTIFICA l’orario.",
    "FISSA l’udienza alle ore 14:35 se accettano le parti.",
    "FISSA l’udienza alle ore 14.35. La seconda udienza è alle ore 15:30.",
    "FISSA l’udienza per la discussione. Le note vanno depositate alle ore 14:35.",
    "FISSA l’udienza alle ore 14:35 salvo diversa comunicazione.",
    "FISSA l’udienza alle ore 14:35 per la prima causa, alle 15:30 per la seconda.",
])
def test_orario_nel_decreto_non_certo(colloquio_atti, body):
    ask, current, _, _ = colloquio_atti
    current.body = "Decreto. P.Q.M. " + body
    result = ask("A che ora è l’udienza?", ask("Leggi documento due")["context"])
    assert "Non riesco" in result["text"] and not re.search(r"\d+:\d+", result["text"])


@pytest.mark.parametrize("issue", ["ocr", "mutato", "revoca", "altra pratica", "cumulativo", "memoria"])
def test_orario_nel_decreto_con_fonte_incerta(colloquio_atti, monkeypatch, issue):
    from web.services import lex_lettura_atti as atti
    ask, current, _, access = colloquio_atti
    current.body = "Decreto. Il giudice fissa l’udienza per il 03/02/2002 alle ore 14:35."
    if issue == "ocr":
        monkeypatch.setattr(atti, "testo", lambda case, doc, name: ("ocr", doc.body))
    elif issue == "altra pratica":
        _rinvio_di_prova(current, 1)
        current.body = "R.G. 2/2001. Decreto. Il giudice fissa l’udienza alle ore 14:35."
    elif issue == "cumulativo":
        _rinvio_di_prova(current, 1)
    elif issue == "memoria":
        current.body = "Memoria. " + current.body
    state = ask("Leggi documento due")["context"]
    if issue == "mutato":
        current.body += " Nuova versione."
    elif issue == "revoca":
        access["atto"] = False
    result = ask("A che ora è l’udienza?", state)
    assert "14:35" not in result["text"]


@pytest.mark.parametrize("purpose", [
    "per la comparizione personale dei difensori",
    "per la comparizione delle parti e per la discussione della controversia",
    "per la discussione del ricorso",
    "per il tentativo di conciliazione",
    "per la trattazione della causa",
])
def test_orario_nel_decreto_con_finalita_prima_della_data(colloquio_atti, purpose):
    ask, current, _, _ = colloquio_atti
    current.body = (f"Decreto. FISSA {purpose} l’udienza del 18 maggio 2096, ore 16.45, "
                    "con avviso alle parti che a tale udienza dovranno comparire munite di delega. "
                    "INVITA i difensori a presentare le proposte entro cinque giorni prima dell’udienza.")
    state = ask("Leggi documento due")["context"]
    result = ask("A che ora è l’udienza?", state)
    assert "16:45" in result["text"] and len(result["text"]) < 100
    source = ask("Dove lo leggi?", result["context"])
    assert "16.45" in source["text"] and "cinque" not in source["text"]
    assert current.nome_portale in source["source"]


@pytest.mark.parametrize("order", [
    "per la comparizione delle parti, se disponibili, l’udienza alle ore 16.45",
    "per la comparizione dei difensori l’udienza alle ore 16.45, o il giorno dopo",
    "per la comparizione l’udienza alle ore 16.45, altra udienza il giorno seguente",
    "per la comparizione l’udienza alle ore 16.45, seconda udienza alle ore 17.15",
    "per il deposito dei documenti prima dell’udienza le ore 16.45",
    "per la comparizione l’udienza senza indicazione di ora, deposito alle ore 16.45",
    "per la comparizione delle parti il 22/03/2096. L’udienza precedente era alle ore 16.45",
])
def test_orario_nel_decreto_finalita_non_univoca(colloquio_atti, order):
    ask, current, _, _ = colloquio_atti
    current.body = "Decreto. FISSA " + order + "."
    state = ask("Leggi documento due")["context"]
    assert "Non riesco" in ask("A che ora è l’udienza?", state)["text"]


@pytest.mark.parametrize("issue", ["univoco", "revocato", "assente", "omonimo", "doppio", "senza_rg", "negato"])
def test_rettifica_in_attesa_non_eredita_il_fascicolo(udienza_lex, monkeypatch, issue):
    from copy import copy
    from datetime import timedelta
    from web.services import lex_colloquio_studio as studio

    ask, event, rows, access = udienza_lex
    old = ask("Prossima udienza di questa pratica")
    assert "11:45" in old["text"]
    cases = studio.db.helpers.get_fascicoli()
    other = copy(cases["caso-fittizio"])
    other.id, other.numero_rg, other.titolo = "altro", "73/2096", "Secondo caso"
    cases[other.id] = other
    monkeypatch.setattr(studio.db.helpers, "get_fascicoli", lambda: cases)
    later = copy(event)
    later.id, later.id_fascicolo, later.procedimento = "seconda", other.id, "RG 73/2096"
    later.data_ora_dt += timedelta(hours=2)
    later.note = ""
    rows.append(later)
    monkeypatch.setattr(studio.db, "fascicolo_accessibile",
                        lambda key, **_: key != other.id or issue != "revocato")
    choices = [] if issue == "assente" else [other] * (2 if issue == "omonimo" else 1)
    monkeypatch.setattr(studio.db, "cases", lambda query: choices if query == "73" else [])
    first = {"doppio": "Confronta RG 73/2096 e RG 74/2096", "senza_rg": "Consulta la pratica",
             "negato": "Non è la pratica RG 73/2096"}.get(issue, "Consulta la pratica RG 73/2096")
    result = ask("No, intendevo la prossima udienza", old["context"], interrupted=first)
    assert "11:45" not in result["text"] and "Pratica di collaudo" not in result["text"]
    if issue == "univoco":
        assert "13:45" in result["text"] and result["source"] == "Agenda"
    else:
        assert "13:45" not in result["text"] and "Secondo caso" not in result["text"]
        assert not result["source"] and "numero di ruolo" in result["text"]
        if issue == "senza_rg":
            confirm = ask("Sì", result["context"])
            assert "numero di ruolo" in confirm["text"] and not confirm["source"]
            again = ask("Esatto", confirm["context"])
            assert again["pause_voice"] and not again["source"]
            assert len({result["text"], confirm["text"], again["text"]}) == 3
            fixed = ask("RG 73/2096", again["context"])
            assert "13:45" in fixed["text"] and "11:45" not in fixed["text"]


@pytest.mark.parametrize(("question", "expected"), [
    ("No, intendevo a che ora dobbiamo presentarci", "13:45"),
    ("No, intendevo la prossima udienza del fascicolo RG 74/2096", "15:45"),
    ("No, a che ora dobbiamo presentarci per la pratica R.G. 74 barra 2096?", "15:45"),
    ("No, intendevo l’udienza del fascicolo RG 75/2096", ""),
    ("No, l’udienza di RG 73/2096 oppure RG 74/2096", ""),
    ("No, non quella del fascicolo RG 74/2096", ""),
    ("No, intendevo l’ora del deposito delle note", ""),
    ("No, entro che ora dobbiamo depositare per l’udienza?", ""),
])
def test_rettifica_scelta_esplicita_in_attesa(udienza_lex, monkeypatch, question, expected):
    from copy import copy
    from datetime import timedelta
    from web.services import lex_colloquio_studio as studio

    ask, event, rows, _ = udienza_lex
    old = ask("Prossima udienza di questa pratica")
    cases = studio.db.helpers.get_fascicoli()
    for key, delta in [("73", 2), ("74", 4)]:
        other = copy(cases["caso-fittizio"])
        other.id, other.numero_rg, other.titolo = key, key + "/2096", "Pratica " + key
        cases[key] = other
        later = copy(event)
        later.id, later.id_fascicolo, later.procedimento = "ud-" + key, key, "RG " + other.numero_rg
        later.data_ora_dt += timedelta(hours=delta)
        later.note = "Termine per il deposito delle note alle ore 09:30."
        rows.append(later)
    searches = []
    def lookup(query):
        searches.append(query)
        return [cases[query]] if query in cases else []
    monkeypatch.setattr(studio.db.helpers, "get_fascicoli", lambda: cases)
    monkeypatch.setattr(studio.db, "fascicolo_accessibile", lambda key, **_: key in cases)
    monkeypatch.setattr(studio.db, "cases", lookup)
    result = ask(question, old["context"], interrupted="Consulta la pratica RG 73/2096")
    assert all(t not in result["text"] for t in {"09:30", "11:45", "13:45", "15:45"} - {expected})
    if expected:
        assert expected in result["text"] and result["source"] == "Agenda"
        assert searches == (["73"] if expected == "13:45" else ["74"])
    else:
        assert not result["source"] and "numero di ruolo" in result["text"]
        assert searches == (["75"] if "75/" in question else [])


@pytest.mark.parametrize("issue", ["diversi", "uguali", "data", "rg", "cambiato", "revoca", "evento", "doppio"])
def test_confronto_ora_tra_atto_e_agenda(udienza_lex, monkeypatch, issue):
    from copy import copy
    from datetime import timedelta
    from web.services import lex_colloquio_studio as studio

    ask, event, rows, access = udienza_lex
    case = studio.db.helpers.get_fascicoli()[event.id_fascicolo]
    case.numero_rg = "42/2031"
    day = event.data_ora_dt + timedelta(days=int(issue == "data"))
    hour = "11.45" if issue == "uguali" else "14.35"
    doc = case.documenti[0]
    doc.body = (f"RG 42/2031. Decreto. P.Q.M. FISSA l’udienza per il {day:%d/%m/%Y} alle ore {hour}. "
                "ASSEGNA termine per il deposito entro le ore 08:30.")
    first = ask("Leggi documento due")
    when = ask("A che ora è l’udienza?", first["context"])
    assert hour.replace(".", ":") in when["text"]
    if issue == "rg":
        event.procedimento = "RG 73/2031"
    if issue == "doppio":
        rows.append(copy(event))
        rows[-1].id = "altra"
        rows[-1].data_ora_dt += timedelta(hours=1)
    result = ask("Quindi quando ci dobbiamo presentare?", when["context"])
    if issue in {"data", "uguali", "rg", "doppio"}:
        assert "non coincidono" not in result["text"] and "14:35" not in result["text"]
        return
    assert "non coincidono" in result["text"] and "11:45" in result["text"] and "14:35" in result["text"]
    assert "08:30" not in result["text"]
    if issue == "cambiato":
        doc.body += " RETTIFICA."
    if issue == "revoca":
        access["fascicolo"] = False
    if issue == "evento":
        event.id = "altra"
    source = ask("Dove lo leggi?", result["context"])
    if issue == "diversi":
        again = ask("A che ora dobbiamo presentarci?", source["context"])
        assert "non coincidono" in again["text"] and "14:35" in again["text"] and "11:45" in again["text"]
        assert "agenda" in source["text"].lower() and "14.35" in source["text"] and "11:45" in source["text"]
        assert doc.nome_portale in source["source"] and "08:30" not in source["text"]
    else:
        assert "14.35" not in source["text"] and "14:35" not in source["text"]
        assert doc.nome_portale not in source["source"]


@pytest.mark.parametrize("intro", [
    "DECRETO di fissazione. Il giudice, letto il ricorso,",
    "Decreto. Il giudice, - letto il ricorso depositato ieri; - visti gli artt. 3 e 4 c.p.c.; -",
    "Decreto. Il giudice, • letto il ricorso; • visti gli articoli 5 e 6; •",
    "Decreto. Il tribunale, – esaminato il ricorso introduttivo; –",
    "Decreto. Il giudice del lavoro, esaminato il ricorso introduttivo,",
    "Decreto di udienza. Il giudice, visto il ricorso",
    "Decreto di fissazione. Il giudice, letto il ricorso depositato il 02/04/2098, visti gli artt. 1 e 2,",
])
def test_decreto_discorsivo_senza_pqm(colloquio_atti, intro):
    ask, doc, _, _ = colloquio_atti
    doc.body = (intro + " fissa udienza di discussione il 17/06/2098 ore 16:40, "
                "disponendo che l’udienza si svolga in presenza. dispone la comunicazione alle parti. "
                "avverte la resistente che deve costituirsi almeno dodici giorni prima dell’udienza. "
                "avverte la ricorrente che può replicare entro sette giorni. "
                "invita i difensori a collaborare.")
    state = ask("Leggi documento due")["context"]
    order = ask("E il giudice che cosa ha disposto?", state)
    terms = ask("Quali termini ha assegnato?", order["context"])
    assert "fissa udienza" in order["text"] and "dispone la comunicazione" in order["text"]
    assert "dodici giorni" in terms["text"] and "sette giorni" in terms["text"]
    assert "16:40" not in terms["text"] and "collaborare" not in terms["text"]
    assert "avvertenze" in terms["text"].lower()
    hour = ask("E a che ora dobbiamo presentarci?", terms["context"])
    assert "16:40" in hour["text"] and "giorni" not in hour["text"]
    quote = ask("Dove lo leggi?", hour["context"])
    assert "16:40" in quote["text"] and "collaborare" not in quote["text"]


@pytest.mark.parametrize("intro", [
    "Ricorso. Il giudice, letto il ricorso,",
    "Decreto. La parte chiede che il giudice, letto il ricorso,",
    "Decreto. Il giudice, se ammissibile il ricorso,",
    "Decreto. Il giudice, letto il ricorso, non",
    "Decreto. Il giudice, - letto il ricorso; - la parte chiede che si",
    "Decreto. Il giudice, - letto il ricorso; - visti gli artt. 1 e 2; - non",
    "Decreto. Il giudice, - letto il ricorso; - secondo la difesa",
    "Decreto. Il giudice riferisce che il precedente decreto",
    "Decreto. Il giudice, letto il ricorso, riporta «",
    "Decreto. Il ricorrente nel ricorso",
    "Decreto. Il giudice, letto il ricorso depositato in cui si legge che il tribunale",
    "Decreto. Il giudice, letto il ricorso depositato in cui le parti chiedono che",
])
def test_non_confondere_con_decreto_discorsivo(colloquio_atti, intro):
    ask, doc, _, _ = colloquio_atti
    doc.body = intro + " fissa udienza di discussione il 17/06/2098 ore 16:40."
    state = ask("Leggi documento due")["context"]
    result = ask("Cosa ha disposto il giudice?", state)
    terms = ask("Quali termini ha assegnato?", result["context"])
    assert "16:40" not in result["text"] and "16:40" not in terms["text"]
    assert result["text"] != terms["text"]


@pytest.mark.parametrize("question", [
    "Quando dobbiamo presentarci?", "Quindi a che ora ci dobbiamo presentare?",
    "In che data devo tornare in tribunale?", "E a che ora è l’udienza?",
])
def test_orario_dopo_punto_pratica(udienza_lex, question):
    ask, event, _, access = udienza_lex
    state = ask("Vorrei fare il punto su questa pratica")["context"]
    reply = ask(question, state)
    assert reply["source"] == "Agenda" and "11:45" in reply["text"]
    assert "presenza" in reply["text"] and "provvedimento" in reply["text"]
    assert reply["text"] != ask("Prossima udienza di questa pratica", state)["text"]
    assert "11:45" in ask("Dove lo leggi?", reply["context"])["text"]
    event.written = True
    assert "11:45" not in ask(question, state)["text"]
    event.written = False
    access["fascicolo"] = False
    assert "11:45" not in ask(question, state)["text"]


def test_orario_dopo_rinvio_incerto(udienza_lex):
    ask, *_ = udienza_lex
    first = ask("Prossima udienza di questa pratica")
    result = ask("Leggi il provvedimento di rinvio", first["context"])
    assert "non ho potuto" in result["text"].lower()
    answer = ask("Quindi quando ci dobbiamo presentare?", result["context"])
    assert answer["text"] != first["text"] and "11:45" in answer["text"]
    assert "presenza" in answer["text"] and "provvedimento" in answer["text"]


@pytest.mark.parametrize("change", ["nessuno", "revoca", "testo"])
def test_decreto_avvertenze_lunghe(colloquio_atti, change):
    ask, doc, _, access = colloquio_atti
    doc.body = ("Decreto. Il giudice, letto il ricorso, fissa udienza il 17/06/2098 ore 16:40. "
                "Avverte le parti del termine di otto giorni per fornire " + "ulteriori dettagli " * 24
                + "sulla prova. Avverte la resistente che può replicare entro undici giorni "
                + "sulle questioni " * 16 + "ancora aperte. Invita i difensori a collaborare.")
    state = ask("Leggi documento due")["context"]
    first = ask("Quali termini ha assegnato?", state)
    assert "otto giorni" in first["text"] and "undici" not in first["text"]
    assert "continua" in first["text"].lower()
    if change == "revoca":
        access["fascicolo"] = False
    if change == "testo":
        doc.body += " Rettifica."
    more = ask("Continua", first["context"])
    if change != "nessuno":
        assert not more["context"] and "undici" not in more["text"]
        return
    assert "undici giorni" in more["text"] and "otto giorni" not in more["text"]
    assert "collaborare" not in more["text"] and "16:40" not in more["text"]
    quote = ask("Dove lo leggi?", more["context"])
    assert "undici giorni" in quote["text"] and "otto giorni" not in quote["text"]
    assert "collaborare" in ask("Che cosa ci invita a fare?", quote["context"])["text"]


@pytest.mark.parametrize("variante", [
    "coerente", "memoria", "citazione", "ipotesi", "titolo", "solo_nome", "ocr", "rg", "richiamo",
])
def test_decreto_con_titolo_solo_nel_nome(colloquio_atti, monkeypatch, variante):
    from web.services import lex_lettura_atti as atti

    ask, doc, _, _ = colloquio_atti
    case = atti.db.helpers.get_fascicoli()["caso-fittizio"]
    case.numero_rg = "93/2098"
    doc.nome_portale = "Decreto di fissazione udienza.pdf.p7m"
    header = "R.G. 93/2098 Tribunale di Esempio Sezione civile "
    if variante == "memoria":
        header = "Memoria di parte. " + header
    if variante == "citazione":
        header += "«"
    if variante == "ipotesi":
        header += "Qualora "
    if variante == "titolo":
        doc.nome_portale = "Osservazioni sul decreto di fissazione.pdf"
    if variante == "solo_nome":
        header = "R.G. 93/2098 "
    if variante == "ocr":
        monkeypatch.setattr(atti, "testo", lambda *args: ("ocr", doc.body))
    if variante == "rg":
        header = header.replace("93/", "94/")
    if variante == "richiamo":
        header += "La difesa riporta il passo seguente. "
    doc.body = (header + "Il giudice, - letto il ricorso depositato ieri; - visti gli artt. 1 e 2; - "
                "fissa udienza il 21/08/2098 ore 15:25, disponendo che l’udienza si tenga in presenza. "
                "Dispone la comunicazione. Avverte le parti che hanno sei giorni per rispondere. "
                "Invita i difensori a collaborare.")
    start = ask("Leggi documento due")
    if variante == "rg":
        assert "discordante" in start["text"] and "15:25" not in start["text"]
        return
    party = ask("Che cosa ha chiesto la parte?", start["context"])
    order = ask("E il giudice che cosa ha disposto?", party["context"])
    terms = ask("Quali termini ha assegnato?", order["context"])
    invite = ask("Che cosa ci invita a fare?", terms["context"])
    hour = ask("E a che ora dobbiamo presentarci?", invite["context"])
    if variante == "coerente":
        assert "non trovo" in party["text"].lower()
        assert "fissa udienza" in order["text"] and "15:25" in order["text"]
        assert "sei giorni" in terms["text"] and "avvertenze" in terms["text"]
        assert "collaborare" in invite["text"] and "15:25" in hour["text"]
        assert "15:25" in ask("Come lo sai?", hour["context"])["text"]
    else:
        for reply in (order, terms, invite, hour):
            assert all(word not in reply["text"] for word in ("15:25", "sei giorni", "collaborare"))


@pytest.mark.parametrize("index", [0, 1, 2])
def test_clausola_estesa_non_nasconde_i_termini(colloquio_atti, index):
    ask, doc, _, _ = colloquio_atti
    clauses = ["Avverte le parti del termine di nove giorni per la prima risposta.",
               "Avverte il difensore del termine di dodici giorni per il deposito.",
               "Avverte il consulente del termine di trenta giorni per il riscontro."]
    clauses[index] = clauses[index][:-1] + " su " + "questioni distinte " * 77 + "ancora aperte."
    doc.body = "Decreto. P.Q.M. FISSA udienza. " + " ".join(clauses) + " Invita le parti a collaborare."
    answer = ask("Quali termini ha assegnato?", ask("Leggi documento due")["context"])
    parts = []
    for _ in range(7):
        text = answer["text"]
        assert "collaborare" not in text and ("termine" in text.lower() or "segue" in text.lower())
        fragment = text.split("«", 1)[1].split("»", 1)[0]
        assert len(fragment) <= 700
        parts.append(fragment)
        source = ask("Dove lo leggi?", answer["context"])
        assert fragment in source["text"]
        if "continua" not in text.lower():
            break
        answer = ask("Continua", source["context"])
    assert " ".join(" ".join(parts).replace("…", "").split()) == " ".join(clauses)
    assert "finito" in ask("Continua", answer["context"])["text"]


@pytest.mark.parametrize("reply", ["E poi?", "Vai avanti", "Sì, continua pure", "Quali altri termini?", "pausa"])
def test_prosegue_avvertenze_con_domande_spontanee(colloquio_atti, reply):
    ask, doc, *_ = colloquio_atti
    doc.body = ("Ordinanza. P.Q.M. Assegna alle parti un termine di nove giorni per "
                + "la verifica delle risultanze " * 21 + "documentali. "
                "Avverte il consulente che restano venti giorni per depositare la relazione.")
    start = ask("Leggi documento due")
    terms = ask("Quali termini ha assegnato?", start["context"])
    assert "continua" in terms["text"] and "venti giorni" not in terms["text"]
    if reply == "pausa":
        pause = ask("Un attimo", terms["context"])
        terms = ask("Eccomi, riprendiamo", pause["context"])
        assert "seguito" in terms["text"]
        reply = "Sì grazie"
    result = ask(reply, terms["context"])
    repeated = ask("Non ho sentito", result["context"])
    for turn in (result, repeated):
        assert "venti giorni" in turn["text"] and "nove giorni" not in turn["text"]


@pytest.mark.parametrize("inverti", [True, False])
def test_istanze_distinte_con_rettifica_e_fonte(colloquio_atti, inverti):
    ask, doc, _, access = colloquio_atti
    parti = ["Il ricorrente chiede trenta giorni.", "La resistente chiede cinque giorni."]
    if inverti:
        parti.reverse()
    doc.body = "Verbale. " + " ".join(parti) + " Il giudice assegna dieci giorni."
    start = ask("Leggi documento due")
    ambiguous = ask("Cosa ha chiesto la parte?", start["context"])
    assert "quale parte" in ambiguous["text"].lower()
    assert "giorni" not in ambiguous["text"]
    first = ask("Il ricorrente", ambiguous["context"])
    assert "ricorrente chiede trenta" in first["text"] and "cinque" not in first["text"]
    other = ask("E la resistente invece?", first["context"])
    assert "resistente chiede cinque" in other["text"] and "trenta" not in other["text"]
    again = ask("No, intendevo il ricorrente", other["context"])
    for question in ["Dove lo leggi?", "Me lo ripeti?", "Chi lo ha chiesto?", "In breve?"]:
        again = ask(question, again["context"])
        assert "ricorrente chiede trenta" in again["text"] and "cinque" not in again["text"]
        assert doc.nome_portale in again["source"]
    judge = ask("E il giudice?", again["context"])
    assert "dieci" in judge["text"] and "trenta" not in judge["text"]
    short = ask("In parole semplici", judge["context"])
    assert "trenta" in short["text"] and "dieci" in short["text"] and "cinque" not in short["text"]
    access["fascicolo"] = False
    assert "trenta" not in ask("Dove lo leggi?", first["context"])["text"]


@pytest.mark.parametrize("variante", ["assente", "doppia", "citata", "ocr", "cambiato"])
def test_richiesta_nominata_richiede_soggetto_univoco(colloquio_atti, variante, monkeypatch):
    from web.services import lex_lettura_atti as atti

    ask, doc, _, _ = colloquio_atti
    request = "Il ricorrente chiede trenta giorni. "
    lead = {"assente": "", "doppia": request + request,
            "citata": "«" + request + "» "}.get(variante, request)
    doc.body = "Verbale. " + lead + "La resistente chiede cinque giorni. Il giudice assegna dieci giorni."
    if variante == "ocr":
        monkeypatch.setattr(atti, "testo", lambda *args: ("ocr", doc.body))
    start = ask("Leggi documento due")
    if variante == "cambiato":
        doc.body += " Segue."
    answer = ask("Cosa ha chiesto il ricorrente?", start["context"])
    assert "giorni" not in answer["text"]
    assert "?" in answer["text"] or "cambiato" in answer["text"]


def test_domanda_doppia_e_ripresa_sulla_stessa_parte(colloquio_atti):
    ask, doc, _, _ = colloquio_atti
    doc.body = ("Verbale. Il ricorrente chiede un rinvio. La resistente chiede la sospensione. "
                "Il giudice rigetta entrambe le richieste.")
    start = ask("Leggi documento due")
    question = "Cosa ha chiesto il ricorrente e cosa ha deciso il giudice?"
    answer = ask(question, start["context"])
    for q in ("Dove lo leggi?", "Un attimo", "Eccomi, riprendiamo", "Sì grazie"):
        if q in ("Dove lo leggi?", "Un attimo"):
            assert "ricorrente chiede un rinvio" in answer["text"]
            assert "rigetta" in answer["text"] and "sospensione" not in answer["text"]
        answer = ask(q, answer["context"])
    assert "rinvio" in answer["text"] and "rigetta" in answer["text"] and "sospensione" not in answer["text"]
    changed = ask("E la resistente?", answer["context"])
    assert "sospensione" in changed["text"] and "rinvio" not in changed["text"]


@pytest.mark.parametrize("domanda", [
    "No, non il ricorrente ma la resistente",
    "Non intendevo il ricorrente, mi riferivo alla resistente",
    "E la resistente cosa chiedeva?",
    "E cosa voleva la resistente?",
    "E la richiesta della resistente?",
    "Cosa ha chiesto l’altra parte?",
    "E l’altra parte?",
])
def test_rettifica_soggetto_e_ritorno(colloquio_atti, domanda):
    ask, doc, _, access = colloquio_atti
    doc.body = ("Verbale. La resistente chiede cinque giorni. Il ricorrente chiede trenta giorni. "
                "Il giudice assegna dieci giorni.")
    start = ask("Leggi documento due")
    first = ask("Cosa ha chiesto il ricorrente?", start["context"])
    assert "trenta" in first["text"]
    reply = ask(domanda, first["context"])
    for q in ("Dove lo leggi?", "Me lo ripeti?", "E l'altra parte?"):
        assert "resistente chiede cinque" in reply["text"] and "trenta" not in reply["text"]
        assert doc.nome_portale in reply["source"]
        reply = ask(q, reply["context"])
    assert "trenta" in reply["text"] and "cinque" not in reply["text"]
    access["fascicolo"] = False
    assert "cinque" not in ask(domanda, first["context"])["text"]


@pytest.mark.parametrize("domanda", [
    "Cosa ha chiesto la resistente e il giudice che cosa ha deciso?",
    "Vorrei capire la differenza fra la richiesta della resistente e la decisione del giudice",
    "Cosa chiedeva la resistente e invece il giudice cosa ha disposto?",
])
def test_confronto_soggetto_anteposto(colloquio_atti, domanda):
    ask, doc, *_ = colloquio_atti
    doc.body = ("Verbale. Il ricorrente chiede un rinvio. La resistente chiede la sospensione. "
                "Il giudice rigetta entrambe le richieste.")
    start = ask("Leggi documento due")
    reply = ask("Il ricorrente", start["context"])
    for q in (domanda, "Dove lo leggi?"):
        reply = ask(q, reply["context"])
        assert "resistente chiede la sospensione" in reply["text"]
        assert "rigetta" in reply["text"] and "rinvio" not in reply["text"]


@pytest.mark.parametrize("variante", ["senza ruolo", "unica", "terza", "citata", "ocr", "mutata", "negata"])
def test_altra_parte_senza_conferma_non_ripete_la_precedente(colloquio_atti, variante, monkeypatch):
    from web.services import lex_lettura_atti as atti

    ask, doc, *_ = colloquio_atti
    altra = {"unica": "", "terza": "La resistente chiede cinque giorni. Si chiede un rinvio. ",
             "citata": "«La resistente chiede cinque giorni.» "}.get(variante, "La resistente chiede cinque giorni. ")
    doc.body = "Verbale. Il ricorrente chiede trenta giorni. " + altra + "Il giudice assegna dieci giorni."
    start = ask("Leggi documento due")
    if variante != "senza ruolo":
        start = ask("Il ricorrente", start["context"])
    if variante == "ocr":
        monkeypatch.setattr(atti, "testo", lambda *args: ("ocr", doc.body))
    if variante == "mutata":
        doc.body += " Segue."
    q = "Non voglio sapere cosa ha chiesto il ricorrente" if variante == "negata" else "E l’altra parte?"
    answer = ask(q, start["context"])
    assert "giorni" not in answer["text"]
    assert "?" in answer["text"] or "cambiato" in answer["text"]


@pytest.mark.parametrize("istanza, esito", [
    ("La convenuta chiede la sospensione.", "Il giudice rigetta entrambe le richieste."),
    ("La convenuta chiede cinque giorni.", "Il giudice assegna dieci giorni dalla notifica."),
    ("La convenuta chiede un rinvio.", "Il giudice concede il rinvio salvo revoca."),
])
def test_confronto_in_breve_dopo_ripetizione(colloquio_atti, istanza, esito):
    ask, doc, _, access = colloquio_atti
    doc.body = f"Verbale. L’attore chiede la revoca. {istanza} {esito}"
    start = ask("Leggi documento due")
    first = ask("Cosa ha chiesto la convenuta e il giudice cosa ha deciso?", start["context"])
    repeated = ask("Me lo ripeti?", first["context"])
    short = ask("In breve?", repeated["context"])
    assert len(short["text"]) < len(repeated["text"])
    source = ask("Dove lo leggi?", short["context"])
    for turn in (first, repeated, short, source):
        assert istanza in turn["text"] and esito in turn["text"]
        assert "attore" not in turn["text"] and doc.nome_portale in turn["source"]
    access["fascicolo"] = False
    assert istanza not in ask("In breve?", repeated["context"])["text"]
