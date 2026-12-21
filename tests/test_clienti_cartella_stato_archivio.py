from types import SimpleNamespace
import pytest

from pct.clienti import Cliente, TipoCliente
from pct.fascicoli import Fascicolo, StatoFascicolo, TipoFascicolo
from web.services.react_clienti_bridge import build_react_cliente_cartella_payload
# Caricato prima di ogni sostituzione: se lo importasse per la prima volta un test, il modulo terrebbe per sempre i
# registri finti (``from web.helpers import get_fascicoli``) e i test successivi leggerebbero quelli.
import web.blueprints.api_v1_react  # noqa: E402,F401
import web.services.document_intelligence_runtime  # noqa: E402,F401


def test_cartella_distingue_preparazione_archivio_e_archiviazione_confermata(monkeypatch):
    cliente = Cliente(id='C1', tipo=TipoCliente.PERSONA_FISICA, nome='Anna', cognome='Bianchi')
    cases = [Fascicolo(id=identifier, numero=f'2026/{index}', titolo=identifier,
        tipo=TipoFascicolo.CIVILE, stato=state, id_cliente='C1')
        for index, (identifier, state) in enumerate([
            ('DA_ARCHIVIARE', StatoFascicolo.DEFINITO),
            ('ARCHIVIATO', StatoFascicolo.ARCHIVIATO),
            ('APERTO', StatoFascicolo.APERTO)], 1)]
    cases[0].stato_pratica_operativa = 'Da archiviare'
    # Uno stato nativo esplicito prevale anche su un vecchio flag discordante.
    cases[0].archiviato = True
    monkeypatch.setattr('web.services.identita_cliente_runtime.documenti_identita_cliente', lambda *_: [])
    monkeypatch.setattr('web.services.react_cliente_comunicazioni.pec_collegate_cartella', lambda *_: [])
    empty = SimpleNamespace(lista=lambda **_: [], tutti=lambda **_: [], per_cliente=lambda *_: [],
        preventivi_per_cliente=lambda *_: [], conferimenti_per_cliente=lambda *_: [])
    result = build_react_cliente_cartella_payload(
        get_clienti=lambda: SimpleNamespace(get=lambda _: cliente),
        get_fascicoli=lambda: SimpleNamespace(cerca=lambda **_: cases),
        get_agenda=lambda: empty, get_messaggi=lambda: empty, get_scadenziario=lambda: empty,
        get_preventivi=lambda: empty, get_fatturazione=lambda: empty, id_cliente='C1')
    assert result['summary']['activeMatters'] == 2
    assert result['summary']['archivedMatters'] == 1
    assert [case['id'] for case in result['matters']['active']] == ['DA_ARCHIVIARE', 'APERTO']
    assert [case['id'] for case in result['matters']['archived']] == ['ARCHIVIATO']
    assert cases[0].stato == StatoFascicolo.DEFINITO
    assert cases[1].stato == StatoFascicolo.ARCHIVIATO


def test_cartella_lex_non_interroga_i_repository_delle_sezioni_non_richieste(monkeypatch):
    cliente = Cliente(id="C1", tipo=TipoCliente.PERSONA_FISICA, nome="Anna", cognome="Bianchi")
    fascicolo = Fascicolo(id="F1", numero="2026/1", titolo="Pratica", tipo=TipoFascicolo.CIVILE, id_cliente="C1")

    def vietato(*args, **kwargs):
        raise AssertionError("Lettura di una sezione non richiesta")

    monkeypatch.setattr("web.services.identita_cliente_runtime.documenti_identita_cliente", vietato)
    monkeypatch.setattr("web.services.react_cliente_comunicazioni.pec_collegate_cartella", vietato)
    risultato = build_react_cliente_cartella_payload(
        get_clienti=lambda: SimpleNamespace(get=lambda _: cliente),
        get_fascicoli=lambda: SimpleNamespace(cerca=lambda **_: [fascicolo]),
        get_agenda=vietato, get_messaggi=vietato, get_scadenziario=vietato,
        get_preventivi=vietato, get_fatturazione=vietato, id_cliente="C1",
        include_catalogs=True, read_sections=frozenset({"fascicoli"}),
    )
    assert [riga["id"] for riga in risultato["matters"]["active"]] == ["F1"]
    assert risultato["appointments"] == []
    assert risultato["messages"] == []


def test_cartella_lex_filtra_i_permessi_e_legge_le_pagine_successive(monkeypatch):
    from flask import Flask, g
    from lex import http_anagrafica_cliente as servizio

    app = Flask(__name__)
    cliente = Cliente(id="C1", tipo=TipoCliente.PERSONA_FISICA, nome="Anna", cognome="Bianchi")
    righe = [{"title": f"Voce {i}", "href": f"/agenda/{i}"} for i in range(25)]
    sezioni = []
    def carica(_, richieste):
        sezioni.append(richieste)
        return {"appointments": righe}

    monkeypatch.setattr(servizio, "_carica_cartella_cliente", carica)
    monkeypatch.setattr("web.services.clienti_visibilita.loader_clienti_visibili",
                        lambda _: lambda: SimpleNamespace(tutti=lambda: [cliente]))
    with app.test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda permesso: permesso == "agenda.leggi")
        domanda = "Elenca gli appuntamenti del cliente Anna Bianchi pagina 2"
        richiesta = servizio.riferimento_cartella_cliente(domanda)
        assert richiesta == ("anna bianchi", "appuntamenti", 2)
        risposta = servizio.cartella_cliente_http_payload(domanda, *richiesta)
        blocchi = risposta["lex_unified_chat"]["renderer_blocks"]
        assert [b["title"] for b in blocchi if b.get("url")] == [f"Voce {i}" for i in range(20, 25)]
        assert sezioni == [frozenset({"appuntamenti"})]
        negata = servizio.cartella_cliente_http_payload("Mostra le parcelle", "anna bianchi", "parcelle", 1)
        assert "non consente" in negata["answer"]
        assert sezioni == [frozenset({"appuntamenti"})]


def test_lettore_cliente_seleziona_titolo_esatto_e_ignora_documenti_eliminati():
    from lex.http_documento_cliente import _seleziona_documenti, riferimento_documento_cliente

    domanda = "Leggi il documento “Atto.pdf” del cliente Mario Rossi pagina 2 parte 3"
    assert riferimento_documento_cliente(domanda) == ("Atto.pdf", "Mario Rossi", 2, 3, "testo")
    assert riferimento_documento_cliente("Apri il documento “Atto.pdf” del cliente Mario Rossi") == (
        "Atto.pdf", "Mario Rossi", 1, 1, "anteprima",
    )

    assert riferimento_documento_cliente("Scarica il documento “Atto.pdf” del cliente Mario Rossi") == (
        "Atto.pdf", "Mario Rossi", 1, 1, "scarica",
    )
    sepolto = SimpleNamespace(id="X", nome="Atto.pdf", eliminato_il="2026-01-01")
    documento = SimpleNamespace(id="A", nome="Atto.pdf")
    simile = SimpleNamespace(id="B", nome="Atto aggiornato.pdf")
    fascicolo = SimpleNamespace(documenti=[sepolto, documento, simile])
    assert _seleziona_documenti([fascicolo], "Atto.pdf") == [(fascicolo, documento)]
    assert _seleziona_documenti([fascicolo], "Atto") == [(fascicolo, documento)]
    trattino = SimpleNamespace(id="C", nome="Sentenza-ricevuta.pdf")
    spazio = SimpleNamespace(id="D", nome="Sentenza ricevuta.pdf")
    alias = SimpleNamespace(id="E", nome="Acquisizione.pdf", nome_originale="Sentenza-ricevuta.pdf")
    fascicolo.documenti = [trattino, spazio]
    assert _seleziona_documenti([fascicolo], "Sentenza-ricevuta.pdf") == [(fascicolo, trattino)]
    assert _seleziona_documenti([fascicolo], "Sentenza ricevuta.pdf") == [(fascicolo, spazio)]
    assert _seleziona_documenti([fascicolo], "sentenza_ricevuta.pdf") == [(fascicolo, trattino), (fascicolo, spazio)]
    fascicolo.documenti.append(alias)
    assert _seleziona_documenti([fascicolo], "Sentenza-ricevuta.pdf") == [(fascicolo, trattino), (fascicolo, alias)]



def test_lettore_cliente_legge_la_pagina_pdf_scelta_e_attesta_la_fine():
    import fitz
    from lex.http_documento_cliente import _testo_documento

    with fitz.open() as pdf:
        pdf.new_page().insert_text((50, 60), "Prima pagina: " + "Testo sintetico per verificare il contenuto originale. " * 3)
        pdf.new_page().insert_text((50, 60), "Seconda pagina: " + "Contenuto nativo completamente separato. " * 3)
        data = pdf.tobytes()
    testo, totale, metodo, _ = _testo_documento(data, "atto.pdf", 2)
    assert "Seconda pagina" in testo
    assert "Prima pagina" not in testo
    assert totale == 2 and metodo == "testo"
    assert _testo_documento(data, "atto.pdf", 3) == ("", 2, "", [])


def test_lettore_cliente_usa_il_testo_visibile_della_mail_archiviata():
    from lex.http_documento_cliente import _testo_documento

    mail = (
        b"From: mittente@example.test\r\nTo: destinatario@example.test\r\nSubject: Messaggio sintetico\r\n"
        b"MIME-Version: 1.0\r\nContent-Type: text/plain; charset=UTF-8\r\n\r\n"
        b"Il corpo della comunicazione e' leggibile."
    )
    testo, numero_pagine, _, _ = _testo_documento(mail, "messaggio.eml", 1)
    assert "Il corpo della comunicazione e' leggibile." in testo
    assert numero_pagine == 1


def test_lettura_pec_identifica_l_oggetto_e_non_apre_la_casella_senza_permesso(monkeypatch):
    from flask import Flask, g
    from lex import http_messaggio_casella as servizio

    app = Flask(__name__)
    domanda = "Leggi la PEC con oggetto “Invito (udienza)” parte 2"
    assert servizio.riferimento_messaggio_casella(domanda) == ("pec", "oggetto", "Invito (udienza)", 2)
    assert servizio.riferimento_messaggio_casella("Leggi l’email ordinaria con id abc") == ("ordinaria", "id", "abc", 1)
    assert servizio.riferimento_messaggio_casella("Mostrami tutte le PEC di ieri") is None
    assert servizio.riferimento_messaggio_casella("Mostra la PEC di ieri") is None

    allegato = "Leggi l’allegato “Allegato pagina 7.pdf” della PEC con oggetto “Invito parte 2” pagina 3 parte 4"
    indice = "Leggi l’allegato indice 0 dell’email ordinaria con id abc"
    assert servizio.riferimento_allegato_casella(allegato) == (
        "pec", "oggetto", "Invito parte 2", 4, "Allegato pagina 7.pdf", 3,
    )
    assert servizio.riferimento_allegato_casella(indice) == ("ordinaria", "id", "abc", 1, 0, 1)
    sintesi = "Sintetizza l’allegato indice 2 della PEC con id pec-1 da pagina 2 a pagina 3"
    assert servizio.riferimento_allegato_casella(sintesi) == ("pec", "id", "pec-1", 1, 2, 2, True, 3)
    assert servizio.riferimento_allegato_casella(sintesi.replace("Sintetizza", "Leggi")) is None

    def vietato(*args, **kwargs):
        raise AssertionError("lettura non autorizzata")

    monkeypatch.setattr("web.services.tenant_paths.tenant_data_path", vietato)
    with app.test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda _: False)
        risposta = servizio.messaggio_casella_http_payload(domanda, *servizio.riferimento_messaggio_casella(domanda))
        assert risposta["query_type"] == "messaggio_casella"
        assert "non consente" in risposta["answer"]
        risposta = servizio.messaggio_casella_http_payload(allegato, *servizio.riferimento_allegato_casella(allegato))
        assert "non consente" in risposta["answer"]
        risposta = servizio.messaggio_casella_http_payload(sintesi, *servizio.riferimento_allegato_casella(sintesi))
        assert "non consente" in risposta["answer"]


def test_rappresentante_per_denominazione_verifica_permessi_prima_della_proposta(monkeypatch):
    from flask import Flask, g
    from lex import http_rappresentante_cliente as servizio
    from pct.clienti import TipoCliente

    cliente = SimpleNamespace(id="C1", ragione_sociale="Alfa Collaudo", partita_iva="00123450011",
                              tipo=TipoCliente.PERSONA_GIURIDICA)
    gestore = SimpleNamespace(tutti=lambda **_: [cliente])
    monkeypatch.setattr("web.helpers.get_clienti", lambda: gestore)
    app = Flask(__name__)
    app.extensions["core_runtime"] = {"cliente_accessibile": lambda *_: False}
    with app.test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda scope: scope == "clienti.leggi")
        risposta = servizio.rappresentante_cliente_http_payload(
            "Imposta il legale rappresentante del cliente Alfa Collaudo con partita IVA 00123450011 a «Mario Rossi»"
        )
        assert "non è accessibile in scrittura" in risposta["answer"]
        assert "lex_unified_chat" not in risposta


def test_dispositivo_riporta_le_pagine_senza_aggiungere_la_firma():
    from lex.http_sentenza_cliente import _testo_sezione

    pagine = [
        (1, "Motivi della decisione"),
        (2, "P.Q.M.\nAccoglie la domanda."),
        (3, "Compensa le spese.\nCosì deciso il 1 marzo.\nIl Giudice"),
    ]
    assert _testo_sezione(pagine, "Dispositivo") == ("Accoglie la domanda.\n\nCompensa le spese.", 2, 3)


def test_testo_sezione_motivazione_si_ferma_al_dispositivo():
    from lex.http_sentenza_cliente import _testo_sezione

    pagine = [
        (1, "Svolgimento del processo\nLa parte ha proposto ricorso."),
        (2, "Motivi della decisione\nLa prova documentale è sufficiente."),
        (3, "Va riconosciuto il diritto.\nP.Q.M.\nAccoglie la domanda."),
    ]
    assert _testo_sezione(pagine, "Fatti") == ("La parte ha proposto ricorso.", 1, 1)
    assert _testo_sezione(pagine, "Motivazione") == ("La prova documentale è sufficiente.\n\nVa riconosciuto il diritto.", 2, 3)


def test_sentenza_riusa_ufficio_rg_e_cliente_nella_sintesi():
    from lex.http_sentenza_cliente import riferimento_sentenza_cliente

    domanda = "Mostrami la sentenza del cliente “Mario Rossi” con RG n. 00123 ed anno 2026 del Tribunale di Milano"
    assert riferimento_sentenza_cliente(domanda) == ("Mario Rossi", 123, 2026, False, "Tribunale di Milano", "", "")
    richiesta = "Visualizza la sentenza arrivata per il cliente Mario Rossi con numero R.G. 123 e anno 2026 presso il Tribunale di Milano"
    assert riferimento_sentenza_cliente(richiesta) == ("Mario Rossi", 123, 2026, False, "Tribunale di Milano", "", "")
    for richiesta in (
        "Apri la sentenza RG n° 123/2026 presso il Tribunale di Milano per il cliente Mario Rossi",
        "Apri la sentenza RG n° 123/2026 del cliente Mario Rossi presso il Tribunale di Milano",
        "Apri la sentenza RG numero 123 anno 2026 ufficio giudiziario: Tribunale di Milano, cliente Mario Rossi",
    ):
        assert riferimento_sentenza_cliente(richiesta) == ("Mario Rossi", 123, 2026, False, "Tribunale di Milano", "", "")

    for richiesta in (
        "Apri la sentenza del cliente Mario Rossi RG 123/2026 registro Lavoro; subprocedimento 2 presso il Tribunale di Milano",
        "Apri la sentenza del cliente Mario Rossi RG 123/2026 registro Lavoro presso il Tribunale di Milano; subprocedimento 2",
        "Apri la sentenza RG 123/2026 registro Lavoro; subprocedimento 2 presso il Tribunale di Milano per il cliente Mario Rossi",
    ):
        assert riferimento_sentenza_cliente(richiesta) == ("Mario Rossi", 123, 2026, False, "Tribunale di Milano", "Lavoro", "2")

    assert riferimento_sentenza_cliente("Fammi una sintesi", domanda) == ("Mario Rossi", 123, 2026, True, "Tribunale di Milano", "", "")
    assert riferimento_sentenza_cliente("Fammi una sintesi") is None


def test_sentenza_conserva_la_sede_scelta_nel_riepilogo_successivo():
    from lex.http_sentenza_cliente import riferimento_sentenza_cliente

    domanda = "Mostra la sentenza del cliente Mario Rossi RG 123/2026"
    scelta = "Tribunale di Milano"
    assert riferimento_sentenza_cliente(scelta, domanda) == ("Mario Rossi", 123, 2026, False, scelta, "", "")
    assert riferimento_sentenza_cliente("Fammi una sintesi", scelta, domanda) == ("Mario Rossi", 123, 2026, True, scelta, "", "")
    assert riferimento_sentenza_cliente("Ufficio: MIL01", domanda) == ("Mario Rossi", 123, 2026, False, "MIL01", "", "")
    assert riferimento_sentenza_cliente("Fammi una sintesi", scelta, "Qual è la prossima scadenza?") is None


def test_sentenza_breve_del_fascicolo_richiede_contesto_esplicito_o_precedente():
    from lex.http_sentenza_cliente import richiesta_sentenza_del_fascicolo

    precedente = "Mostrami la sentenza di questo fascicolo"
    assert richiesta_sentenza_del_fascicolo(precedente, solo_esplicita=True)
    assert richiesta_sentenza_del_fascicolo("Fammi una sintesi", precedente)
    assert richiesta_sentenza_del_fascicolo("Riassumi la sentenza")
    assert not richiesta_sentenza_del_fascicolo("Fammi una sintesi", "Mostra la cronologia")
    assert not richiesta_sentenza_del_fascicolo("Mostra la sentenza del cliente Mario Rossi RG 123/2026")


def test_sentenza_selezionata_mantiene_entrambi_gli_identificativi_nella_sintesi():
    from lex.http_sentenza_cliente import riferimento_sentenza_selezionata

    prompt = "Mostra la sentenza id DOC01 del fascicolo id FASC02"
    assert riferimento_sentenza_selezionata(prompt) == ("FASC02", "DOC01", False, "")
    assert riferimento_sentenza_selezionata("Fammi una sintesi", prompt) == ("FASC02", "DOC01", True, "")
    assert riferimento_sentenza_selezionata(prompt.replace("Mostra", "Sintetizza")) == ("FASC02", "DOC01", True, "")
    assert riferimento_sentenza_selezionata("Mostra la sentenza id DOC01") is None
    impronta = "b" * 64
    legata = prompt.replace("Mostra", "Sintetizza") + " con impronta " + impronta
    assert riferimento_sentenza_selezionata(legata) == ("FASC02", "DOC01", True, impronta)


def test_sentenza_non_confonde_stesso_rg_in_uffici_diversi():
    from lex.http_sentenza_cliente import _fascicoli_per_rg

    milano = SimpleNamespace(tribunale="Tribunale Ordinario di Milano", numero_rg="00123/2026", anno_rg=2026, codice_ufficio_portale="MIL01")
    roma = SimpleNamespace(tribunale="Tribunale di Roma", numero_rg="123", anno_rg=2026)
    altro_anno = SimpleNamespace(tribunale="Tribunale di Milano", numero_rg="123", anno_rg=2025)
    assert _fascicoli_per_rg([milano, roma, altro_anno], 123, 2026, "Tribunale di Milano") == ([milano, roma], [milano])
    assert _fascicoli_per_rg([milano, roma], 123, 2026, "mil01") == ([milano, roma], [milano])
    assert _fascicoli_per_rg([milano, roma], 123, 2026, "Milano") == ([milano, roma], [])


def test_nuovo_fascicolo_collega_solo_la_scheda_cliente_visibile(monkeypatch):
    from urllib.parse import parse_qs, urlsplit

    from flask import Flask, g
    from lex.http_nuovo_fascicolo import nuovo_fascicolo_http_payload
    from web.services.react_fascicoli_bridge import _query_prefill

    cliente = SimpleNamespace(id="CL-27", nome="Mario", cognome="Rossi")
    app = Flask(__name__)
    domanda = "Prepara un fascicolo civile per il cliente Mario Rossi titolo “Restituzione & consegna” oggetto “Bene trattenuto” RG 43/2026 presso Tribunale di Milano."
    monkeypatch.setattr("web.services.clienti_visibilita.loader_clienti_visibili", lambda _: (
        lambda: SimpleNamespace(tutti=lambda **_: [cliente])
    ))
    with app.test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda _: False)
        assert "non consente" in nuovo_fascicolo_http_payload(domanda)["answer"]
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda permesso: permesso == "fascicoli.scrivi")
        assert nuovo_fascicolo_http_payload("Apri il fascicolo Rossi") is None
        assert "non ho trovato" in nuovo_fascicolo_http_payload(domanda.replace("Mario Rossi", "Carlo Bianchi"))["answer"].lower()
        risposta = nuovo_fascicolo_http_payload(domanda)
    href = risposta["lex_unified_chat"]["renderer_blocks"][0]["items"][0]["href"]
    valori = {nome: voci[0] for nome, voci in parse_qs(urlsplit(href).query).items()}
    assert valori["id_cliente"] == "CL-27"
    assert valori["tipo"] == "CIVILE"
    assert valori["ufficio_competente"] == "Tribunale di Milano"
    assert _query_prefill(valori) == {
        "title": "Restituzione & consegna", "object": "Bene trattenuto", "numeroRg": "43", "annoRg": "2026",
    }


def test_ore_lavorate_applica_periodo_e_permesso(monkeypatch):
    from datetime import date

    from flask import Flask, g
    from lex.http_ore_lavorate import _filtri_domanda, ore_lavorate_http_payload

    oggi = date(2026, 12, 1)
    domanda = "Mostrami le ore lavorate per il cliente Mario Rossi dal 01/11/2026 al 30/11/2026"
    opzioni = dict.fromkeys(("utente", "q", "fatturabile", "stato", "ordina", "cliente", "fascicolo"), "")
    assert _filtri_domanda(domanda + " pagina 2", oggi) == (
        "cliente", "Mario Rossi", "2026-11-01", "2026-11-30", opzioni, 2,
    )
    assert _filtri_domanda("Quante ore ho lavorato ieri?", oggi) == (
        "", "", "2026-11-30", "2026-11-30", opzioni, 1,
    )
    assert "date valide" in _filtri_domanda("Mostrami le ore lavorate dal 31/11/2026 al 30/11/2026", oggi)

    def vietato():
        raise AssertionError("Il timesheet non va aperto senza permesso.")

    monkeypatch.setattr("web.helpers.get_timesheet", vietato)
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda _: False)
        assert "non consente" in ore_lavorate_http_payload(domanda)["answer"]


def test_appuntamenti_agenda_filtra_domenica_e_nome_del_cliente(monkeypatch):
    from datetime import date

    from flask import Flask, g
    from lex.http_appuntamenti import _appuntamenti_domanda, appuntamenti_http_payload

    domenica = date(2026, 12, 6)
    domanda = "Mostrami le udienze del cliente Mario Rossi la prossima settimana"
    assert _appuntamenti_domanda(domanda, domenica) == ("udienze", "Mario Rossi", date(2026, 12, 7), date(2026, 12, 13), 1, {})
    assert _appuntamenti_domanda("Che appuntamenti ho domani?", domenica) == ("appuntamenti", "", date(2026, 12, 7), date(2026, 12, 7), 1, {})
    assert "data valida" in _appuntamenti_domanda("Mostrami gli appuntamenti del 31/11/2026", domenica)

    def vietato():
        raise AssertionError("L'Agenda non va aperta senza permesso.")

    monkeypatch.setattr("web.helpers.get_agenda", vietato)
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda _: False)
        assert "non consente" in appuntamenti_http_payload(domanda)["answer"]


def test_scadenze_registrate_riusa_vista_periodo_e_permesso(monkeypatch):
    from datetime import date

    from flask import Flask, g
    from lex.http_scadenze import _filtri_scadenze, scadenze_http_payload

    oggi = date(2026, 12, 1)
    domanda = "Mostrami le scadenze scadute del cliente Mario Rossi dal 01/11/2026 al 30/11/2026"
    assert _filtri_scadenze(domanda + " pagina 2", oggi) == (
        {"vista": "scadute", "dal": "2026-11-01", "al": "2026-11-30"}, "Mario Rossi", 2,
    )
    assert _filtri_scadenze("Che scadenze ho domani?", oggi) == (
        {"vista": "aperte", "dal": "2026-12-02", "al": "2026-12-02"}, "", 1,
    )

    assert _filtri_scadenze(
        "Mostra le scadenze avanzate domani; tipo deposito memoria; priorità alta; solo perentorie; "
        "solo operative; fascicolo ID F1 pagina 2", oggi,
    ) == (
        {"vista": "avanzate", "dal": "2026-12-02", "al": "2026-12-02", "tipo": "DEPOSITO_MEMORIA",
         "priorita": "ALTA", "perentorio": "1", "operative": "1", "fascicolo": "ID F1"}, "", 2,
    )

    def vietato():
        raise AssertionError("Lo Scadenziario non va aperto senza permesso.")

    monkeypatch.setattr("web.helpers.get_scadenziario", vietato)
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda _: False)
        assert "non consente" in scadenze_http_payload(domanda)["answer"]


def test_scadenziario_lex_conserva_i_filtri_nei_collegamenti(monkeypatch):
    from flask import Flask, g
    from lex.http_scadenze import scadenze_http_payload

    def seleziona(_scadenziario, _fascicoli, _utente, filtri):
        assert filtri == {"vista": "aperte", "tipo": "ALTRO", "q": "Termine", "perentorio": "1"}
        return list(range(9)), {}

    monkeypatch.setattr("web.helpers.get_scadenziario", lambda: object())
    monkeypatch.setattr("web.services.scadenziario_export_filtri.scadenze_visibili_filtrate", seleziona)
    monkeypatch.setattr("web.services.react_scadenziario_bridge._row", lambda numero, **_: {
        "id": f"S{numero}", "title": f"Termine {numero}", "dateLabel": "Oggi",
    })
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda _: True)
        prima = scadenze_http_payload("Mostra le scadenze aperte; tipo altro; cerca “Termine”; solo perentorie")
        azioni = prima["lex_unified_chat"]["renderer_blocks"][-1]["items"]
        seconda = scadenze_http_payload(azioni[-1]["prompt"])
        scheda, fonte = seconda["lex_unified_chat"]["renderer_blocks"]
        assert scheda["title"] == "Termine 8"
        assert scheda["actions"][0]["href"].split("?")[1] == fonte["items"][0]["href"].split("?")[1]
        assert fonte["items"][-1]["label"] == "Pagina precedente"


def test_soggetti_parti_distinguono_scheda_e_fascicolo_e_richiedono_permesso(monkeypatch):
    from flask import Flask, g
    from lex.http_soggetti_parti import _riferimento, soggetti_parti_http_payload

    domanda = "Mostrami tutte le parti del fascicolo “Pratica Rossi”"
    assert _riferimento(domanda) == ("parti", "Pratica Rossi")
    assert _riferimento("Leggi la scheda del soggetto Carlo Verdi?") == ("soggetto", "Carlo Verdi")

    def vietato():
        raise AssertionError("Il fascicolo non va aperto senza permesso.")

    monkeypatch.setattr("web.helpers.get_fascicoli", vietato)
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda permesso: permesso == "clienti.leggi")
        assert "non consente di consultare i fascicoli" in soggetti_parti_http_payload(domanda)["answer"]


def test_dettaglio_preventivo_riconosce_riferimenti_e_richiede_permesso(monkeypatch):
    from flask import Flask, g
    from lex.http_preventivo import _riferimento_preventivo, preventivo_http_payload

    domanda = "Mostrami il dettaglio del preventivo “Esame contratto” del cliente Mario Rossi pagina 2"
    assert _riferimento_preventivo(domanda) == ("Esame contratto", "Mario Rossi", 2)
    assert _riferimento_preventivo("Leggi il preventivo numero 2026/001") == ("2026/001", "", 1)

    def vietato():
        raise AssertionError("Il repository non va aperto senza permesso.")

    monkeypatch.setattr("web.helpers.get_preventivi_readonly", vietato)
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda _: False)
        assert "non consente" in preventivo_http_payload(domanda)["answer"]


def test_dettaglio_conferimento_riconosce_incarico_e_richiede_permesso(monkeypatch):
    from flask import Flask, g
    from lex.http_preventivo import preventivo_http_payload

    def vietato():
        raise AssertionError("Il repository non va aperto senza permesso.")

    monkeypatch.setattr("web.helpers.get_preventivi_readonly", vietato)
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda _: False)
        payload = preventivo_http_payload("Leggi il conferimento d’incarico “Consulenza” del cliente Mario Rossi")
        assert payload["query_type"] == "conferimento_registrato"
        assert "non consente" in payload["answer"]
        archivio = preventivo_http_payload("Mostrami i conferimenti del cliente Mario Rossi")
        assert archivio["query_type"] == "conferimento_archivio"
        assert "non consente" in archivio["answer"]


def test_parcella_riconosce_documento_e_richiede_permesso(monkeypatch):
    from flask import Flask, g
    from lex.http_parcella import _RICHIESTA, parcella_http_payload

    domanda = "Mostrami il dettaglio della proforma numero PF-2026/001 del cliente Mario Rossi pagina 2"
    assert _RICHIESTA.fullmatch(domanda).groups() == ("proforma", "PF-2026/001", "Mario Rossi", "2")

    def vietato():
        raise AssertionError("La fatturazione non va aperta senza permesso.")

    monkeypatch.setattr("web.helpers.get_fatturazione", vietato)
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda _: False)
        assert "non consente" in parcella_http_payload(domanda)["answer"]


def test_depositi_leggono_fascicolo_soltanto_con_permesso(monkeypatch):
    from flask import Flask, g
    from lex.http_depositi import _RICHIESTA, depositi_http_payload

    domanda = "Mostrami le ricevute del deposito PCT id D27 del fascicolo “Pratica Rossi” pagina 2"
    assert _RICHIESTA.fullmatch(domanda).groups() == ("ricevute", "PCT", "D27", "“Pratica Rossi”", "2")

    def vietato():
        raise AssertionError("Il fascicolo non va aperto senza permesso.")

    monkeypatch.setattr("web.helpers.get_fascicoli", vietato)
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda _: False)
        assert "non consente" in depositi_http_payload(domanda)["answer"]


def test_notifiche_legali_richiedono_permesso_su_messaggi_e_fascicoli(monkeypatch):
    from flask import Flask, g
    from lex.http_notifiche_legali import _RICHIESTA, notifiche_legali_http_payload

    domanda = "Mostrami lo stato delle notifiche legali del fascicolo “Pratica Rossi” pagina 2"
    assert _RICHIESTA.fullmatch(domanda).groups() == (None, "“Pratica Rossi”", "2")
    assert _RICHIESTA.fullmatch("Mostrami il presidio di notifica id P27 del fascicolo Rossi").groups() == (
        "P27", "Rossi", None,
    )

    def vietato():
        raise AssertionError("Il fascicolo non va aperto senza entrambi i permessi.")

    monkeypatch.setattr("web.helpers.get_fascicoli", vietato)
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda permesso: permesso == "messaggi.leggi")
        assert "non consente" in notifiche_legali_http_payload(domanda)["answer"]


def test_priorita_studio_non_consulta_fonti_senza_permesso(monkeypatch):
    from flask import Flask, g
    from lex.http_priorita_studio import _RICHIESTA, _filtri_avanzati, priorita_studio_http_payload

    domanda = "Mostrami le priorità dello studio per scadenze oggi pagina 2"
    assert _RICHIESTA.fullmatch(domanda).groups() == ("scadenze", "oggi", None, None, "", "2")
    ricerca = "Mostra le priorità dello studio per scadenze oggi del fascicolo ID F1 cerca «attività Rossi» pagina 2"
    assert _RICHIESTA.fullmatch(ricerca).groups() == ("scadenze", "oggi", "ID F1", "«attività Rossi»", "", "2")
    con_filtri = _RICHIESTA.fullmatch(
        "Mostra le priorità dello studio per scadenze; priorità alta; dal 2026-12-01; data fonte; ordina recenti pagina 2",
    )
    assert con_filtri.groups()[-1] == "2"
    assert _filtri_avanzati(con_filtri["avanzati"]) == {
        "priorita": "alta", "da": "2026-12-01", "data": "fonte", "ordine": "recenti",
    }

    def vietato(**_):
        raise AssertionError("Il quadro non va aperto senza permesso.")

    monkeypatch.setattr("web.services.controllo_studio_runtime.costruisci_per_richiesta", vietato)
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda _: False)
        assert "non consente" in priorita_studio_http_payload(domanda)["answer"]


def test_piano_giorno_non_consulta_snapshot_senza_i_permessi_nativi(monkeypatch):
    from flask import Flask, g
    from lex.http_piano_giorno import _RICHIESTA, piano_giorno_http_payload

    domanda = "Mostrami il piano del giorno per il 02/12/2026 pagina 3"
    assert _RICHIESTA.fullmatch(domanda).groups() == (None, "02/12/2026", "3")

    def vietato(**_):
        raise AssertionError("Il piano non va aperto senza i permessi nativi.")

    monkeypatch.setattr("web.services.react_daily_plan_bridge.build_react_daily_plan_payload", vietato)
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(id="u1", ha_permesso=lambda p: p == "agenda.leggi")
        assert "non consente" in piano_giorno_http_payload(domanda)["answer"]


def test_panoramica_mostra_solo_indicatori_con_permesso_e_non_confonde_guasti_con_zero(monkeypatch):
    from flask import Flask, g
    from lex.http_panoramica import panoramica_http_payload

    monkeypatch.setattr("web.blueprints.api_v1_react.dashboard_payload_for_request", lambda: ({
        "stats": {"pecUnread": 0, "clientMessages": 3, "unpaidAmount": "€ 57"},
        "degraded_sources": ["Casella PEC"],
        "cache": {"stale": True},
    }, {}))
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda p: p == "messaggi.leggi")
        risposta = panoramica_http_payload("Mostrami la panoramica dello studio")

    blocchi = risposta["lex_unified_chat"]["renderer_blocks"]
    indicatori = {riga["title"]: riga["fields"][0]["value"] for riga in blocchi if riga["type"] == "client_card"}
    assert indicatori == {"PEC da esaminare": "Dato non disponibile", "Messaggi dei clienti": "3"}
    assert "in attesa di aggiornamento" in risposta["answer"]


def test_sentenza_catalogo_pst_richiede_identificativo_e_rg_esatti():
    from types import SimpleNamespace
    from lex.http_sentenza_cliente import _fonti_catalogo_pst
    from pct.pst_servizi_catalogo import SERVIZIO_PST_DOCUMENTI_FASCICOLO

    riga = {"id_documento": "ID-44", "numero_fascicolo": "00345", "anno_fascicolo": "2026"}
    deposito = SimpleNamespace(
        stato="IMPORTATO_DA_PST", fonte_portale="PolisWeb / PST",
        servizio_portale=SERVIZIO_PST_DOCUMENTI_FASCICOLO, documenti_portale=[riga],
    )
    fascicolo = SimpleNamespace(codice_ufficio_portale="0151460099", depositi_pct=[deposito])
    documento = SimpleNamespace(id_documento_portale="ID-44")
    assert not _fonti_catalogo_pst(fascicolo, documento, 345, 2026)
    riga["codice_ufficio_portale"] = "0580910099"
    assert not _fonti_catalogo_pst(fascicolo, documento, 345, 2026)
    riga["codice_ufficio_portale"] = "0151460099"
    assert _fonti_catalogo_pst(fascicolo, documento, 345, 2026)
    assert not _fonti_catalogo_pst(fascicolo, documento, 346, 2026)
    assert not _fonti_catalogo_pst(fascicolo, documento, 345, 2025)
    documento.id_documento_portale = "ID-45"
    assert not _fonti_catalogo_pst(fascicolo, documento, 345, 2026)
    documento.id_documento_portale = "ID-44"
    fascicolo.codice_ufficio_portale = ""
    assert not _fonti_catalogo_pst(fascicolo, documento, 345, 2026)
    fascicolo.codice_ufficio_portale = "0151460099"
    deposito.stato = "IMPORTATO_DA_PORTALE"
    assert not _fonti_catalogo_pst(fascicolo, documento, 345, 2026)

    deposito.stato = "IMPORTATO_DA_PST"
    fascicolo.registro_portale = "ESIM"
    fascicolo.sub_procedimento = "2"
    assert not _fonti_catalogo_pst(fascicolo, documento, 345, 2026)
    riga.update(registro_portale="ESM", sub_procedimento="2")
    assert not _fonti_catalogo_pst(fascicolo, documento, 345, 2026)
    riga["registro_portale"] = "SIECIC_ESIM"
    assert _fonti_catalogo_pst(fascicolo, documento, 345, 2026)
    riga["sub_procedimento"] = "3"
    assert not _fonti_catalogo_pst(fascicolo, documento, 345, 2026)

    from lex.http_sentenza_cliente import _schede_riscontro_pst

    riga["sub_procedimento"] = "2"
    fascicolo.last_sync_at = "2026-12-01T10:00:00+00:00"
    fascicolo.sync_status = "SINCRONIZZATO"
    deposito.registrato_il = "2026-11-29T10:00:00+00:00"
    deposito.id_deposito_esterno = "PST-BUSTA"
    riepilogo, voce = _schede_riscontro_pst(fascicolo, _fonti_catalogo_pst(fascicolo, documento, 345, 2026))
    campi = {f["label"]: f["value"] for f in riepilogo["fields"]}
    dettagli = {f["label"]: f["value"] for f in voce["fields"]}
    assert campi["Ultimo allineamento registrato"] == "01/12/2026 11:00"
    assert dettagli["Busta registrata in IUSENTRA"] == "29/11/2026 11:00"
    assert dettagli["ID deposito sul portale"] == "PST-BUSTA"



def test_inventario_documenti_lex_distingue_archivio_e_catalogo_portale(monkeypatch):
    from flask import Flask, g
    from lex.http_inventario_documenti import _RICHIESTA, inventario_documenti_http_payload
    from pct.fascicoli import Documento, EsitoDepositoPCT, TipoDocumento

    fascicolo = Fascicolo(
        id="F1", numero="2026/1", titolo="Pratica Rossi", tipo=TipoFascicolo.CIVILE,
        documenti=[Documento(id="D1", nome="Contratto.pdf", tipo=TipoDocumento.ALTRO, percorso="Contratto.pdf")],
        depositi_pct=[EsitoDepositoPCT(
            id="P1", stato="IMPORTATO_DA_PST", fonte_portale="PolisWeb / PST",
            timestamp="2026-12-01", tipo_atto="SENTENZA", pec_destinatario="",
            documenti_portale=[{"nome": "Sentenza.pdf", "id_documento": "PST-44"}],
        )],
    )
    gestore = SimpleNamespace(get=lambda id_fasc: fascicolo if id_fasc == "F1" else None)
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: gestore)
    domanda = "Elencami i documenti del fascicolo"
    assert _RICHIESTA.fullmatch(domanda + " pagina 2").groups() == (None, None, None, None, "2")
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda _: False)
        assert "non consente" in inventario_documenti_http_payload(domanda, "F1")["answer"]
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda scope: scope == "fascicoli.leggi")
        payload = inventario_documenti_http_payload(domanda, "F1")
        blocchi = payload["lex_unified_chat"]["renderer_blocks"]
        stati = {blocco["fields"][0]["value"] for blocco in blocchi if blocco["type"] == "client_card"}
        assert stati == {"In archivio", "Da acquisire"}
        hrefs = {voce["href"] for blocco in blocchi if blocco["type"] == "actions" for voce in blocco["items"]}
        assert "/fascicoli/F1/documenti/D1/visualizza" in hrefs
        assert any(url.startswith("/portali/pst/acquisizione?") and "PST-44" in url for url in hrefs)
        solo_portale = inventario_documenti_http_payload("Mostrami i documenti da acquisire del fascicolo", "F1")
        assert "Documenti trovati 1" in solo_portale["answer"]
        fascicolo.id_cliente = "C1"
        monkeypatch.setattr("web.services.clienti_visibilita.cliente_visibile", lambda _: False)
        assert "fascicolo visibile" in inventario_documenti_http_payload(domanda, "F1")["answer"]


def test_sentenza_da_acquisire_richiede_voce_pst_dello_stesso_rg(monkeypatch):
    from urllib.parse import parse_qs, urlsplit

    from flask import Flask
    from lex.http_sentenza_cliente import _sentenze_da_acquisire
    from pct.fascicoli import EsitoDepositoPCT
    from pct.pst_servizi_catalogo import SERVIZIO_PST_DOCUMENTI_FASCICOLO

    deposito = EsitoDepositoPCT(
        id="P1", stato="IMPORTATO_DA_PST", fonte_portale="PolisWeb / PST",
        timestamp="2026-12-01", tipo_atto="SENTENZA", pec_destinatario="",
        servizio_portale=SERVIZIO_PST_DOCUMENTI_FASCICOLO,
        documenti_portale=[
            {"nome": "Sentenza corretta.pdf", "id_documento": "ID-44", "numero_fascicolo": "00345", "anno_fascicolo": "2026", "codice_ufficio_portale": "0151460099", "registro_portale": "ESIM", "sub_procedimento": "2"},
            {"nome": "Sentenza altro RG.pdf", "id_documento": "ID-45", "numero_fascicolo": "346", "anno_fascicolo": "2026"},
            {"nome": "Verbale.pdf", "tipo_atto": "VERBALE", "id_documento": "ID-46", "numero_fascicolo": "345", "anno_fascicolo": "2026"},
        ],
    )
    fascicolo = Fascicolo(
        id="F1", numero="2026/1", titolo="Pratica Rossi", tipo=TipoFascicolo.CIVILE,
        codice_ufficio_portale="0151460099", depositi_pct=[deposito], numero_rg="345", anno_rg=2026,
        registro_portale="ESIM", sub_procedimento="2", id_dfa="DFA1", id_fascicolo_portale="PST1",
    )
    app = Flask(__name__)
    app.add_url_rule("/portali/<portale>/acquisizione", "portale_acquisizione_wizard", lambda portale: "")
    with app.test_request_context():
        schede = _sentenze_da_acquisire(fascicolo, SimpleNamespace(), 345, 2026)
        assert [scheda["title"] for scheda in schede] == ["Sentenza corretta.pdf"]
        assert {"label": "ID sul portale", "value": "ID-44"} in schede[0]["fields"]
        azione = schede[0]["actions"][0]
        assert azione["label"] == "Acquisisci · ID-44"
        assert "/portali/pst/acquisizione?" in azione["href"]
        query = parse_qs(urlsplit(azione["href"]).query)
        assert query["id_documento"] == ["ID-44"]
        assert query["registro_portale"] == ["ESIM"]
        assert query["sub_procedimento"] == ["2"]
        assert query["id_dfa"] == ["DFA1"]
        assert query["id_fascicolo_portale"] == ["PST1"]
        assert _sentenze_da_acquisire(fascicolo, SimpleNamespace(), 345, 2025) == []
        fascicolo.codice_ufficio_portale = ""
        assert _sentenze_da_acquisire(fascicolo, SimpleNamespace(), 345, 2026) == []


def test_cronologia_lex_usa_attivita_storico_e_eventi_nativi(monkeypatch):
    from flask import Flask, g
    from lex.http_cronologia_fascicolo import _RICHIESTA, cronologia_fascicolo_http_payload
    from pct.fascicoli import AttivitaProcessuale, AvanzamentoPratica, TipoAttivita

    fascicolo = Fascicolo(
        id="F1", numero="2026/1", titolo="Pratica Rossi", tipo=TipoFascicolo.CIVILE,
        attivita=[
            AttivitaProcessuale("A1", TipoAttivita.ALTRO, "2026-11-20", "Incontro studio", id_documento="D1"),
            AttivitaProcessuale("T1", TipoAttivita.CONSULTAZIONE, "2026-11-23", "Acquisizione file ufficiali"),
        ],
        avanzamento=[AvanzamentoPratica("2026-11-25", "Decisione registrata", "APERTO", "DEFINITO")],
    )
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: SimpleNamespace(get=lambda _: fascicolo))

    def vietato():
        raise AssertionError("Agenda consultata senza permesso.")

    monkeypatch.setattr("web.helpers.get_agenda", vietato)
    domanda = "Mostrami la cronologia del fascicolo"
    assert _RICHIESTA.fullmatch(domanda + " pagina 2").groups() == ("cronologia", None, "2")
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda _: False)
        assert "non consente" in cronologia_fascicolo_http_payload(domanda, "F1")["answer"]
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda scope: scope == "fascicoli.leggi")
        payload = cronologia_fascicolo_http_payload(domanda, "F1")
        blocchi = payload["lex_unified_chat"]["renderer_blocks"]
        assert [blocco["subtitle"] for blocco in blocchi if blocco["type"] == "client_card"] == [
            "Attività processuale", "Cambio di stato",
        ]
        href = blocchi[-2]["items"][0]["href"]
        assert href == "/fascicoli/F1/documenti/D1/visualizza"
        tecnici = cronologia_fascicolo_http_payload("Mostrami gli eventi tecnici della pratica", "F1")
        voci = tecnici["lex_unified_chat"]["renderer_blocks"]
        assert voci[0]["title"] == "Acquisizione file ufficiali"
        assert voci[-1]["items"][0]["href"] == "/fascicoli/F1#eventi-tecnici"
        fascicolo.id_cliente = "C1"
        monkeypatch.setattr("web.services.clienti_visibilita.cliente_visibile", lambda _: False)
        assert "fascicolo visibile" in cronologia_fascicolo_http_payload(domanda, "F1")["answer"]


def test_registro_cancelleria_lex_legge_lo_stesso_storico_del_pannello(tmp_path, monkeypatch):
    from flask import Flask, g
    from lex.http_registro_cancelleria import registro_cancelleria_http_payload
    from pct.polisweb_eventi import EventoRegistro
    from web.services.polisweb_fascicolo_sync import _diff_repository, stato_registro_cancelleria

    fascicolo = Fascicolo(id="F1", numero="2026/1", titolo="Pratica Rossi", tipo=TipoFascicolo.CIVILE,
                         tribunale="Tribunale di Milano", numero_rg="345", anno_rg=2026)
    gestore = SimpleNamespace(db_path=tmp_path / "fascicoli.json", get=lambda _: fascicolo, tutti=lambda **_: [fascicolo])
    repository = _diff_repository(gestore)
    repository.registra_lettura("F1", [EventoRegistro("udienza", "Prima udienza", "2026-11-27", "test")])
    repository.registra_lettura("F1", [EventoRegistro("udienza", "Prima udienza", "2026-12-10", "test")])
    for giorno in range(11, 31):
        repository.registra_lettura("F1", [EventoRegistro("udienza", "Prima udienza", f"2026-12-{giorno}", "test")])
    prima = repository.db_path.read_bytes()
    native = stato_registro_cancelleria(gestore, fascicolo)
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: gestore)
    domanda = "Mostrami le variazioni dal registro di cancelleria del fascicolo"
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda _: False)
        assert "non consente" in registro_cancelleria_http_payload(domanda, "F1")["answer"]
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda scope: scope == "fascicoli.leggi")
        risposta = registro_cancelleria_http_payload(domanda, "F1")
        blocchi = risposta["lex_unified_chat"]["renderer_blocks"]
        assert blocchi[1]["title"] == native["differenze"][0]["messaggio"]
        assert blocchi[-1]["items"][0]["href"] == "/fascicoli/F1#telematico"
        verifica, eventi, successiva = blocchi[-1]["items"][1:]
        assert verifica == {"label": "Verifica con PolisWeb", "prompt": "Verifica il fascicolo id F1 con PolisWeb"}
        ultima = registro_cancelleria_http_payload(eventi["prompt"])
        assert "Eventi dell’ultima lettura 1" in ultima["answer"]
        evento = ultima["lex_unified_chat"]["renderer_blocks"][1]
        assert evento["fields"] == [{"label": "Data evento", "value": "2026-12-30"}]
        seconda = registro_cancelleria_http_payload(successiva["prompt"])
        assert len(native["differenze"]) == 20
        assert "Variazioni registrate 21. Pagina 2 di 3" in seconda["answer"]
        seconda_azioni = seconda["lex_unified_chat"]["renderer_blocks"][-1]["items"]
        assert seconda_azioni[-2]["label"] == "Pagina precedente"
        terza = registro_cancelleria_http_payload(seconda_azioni[-1]["prompt"])
        assert "Pagina 3 di 3" in terza["answer"]
        assert terza["lex_unified_chat"]["renderer_blocks"][-2]["fields"][-1]["value"] == "2026-12-10"
        altro = Fascicolo(
            id="F2", numero="2026/2", titolo="Altra pratica", tipo=TipoFascicolo.CIVILE,
            tribunale="Tribunale di Roma", numero_rg="345", anno_rg=2026,
        )
        gestore.tutti = lambda **_: [fascicolo, altro]
        gestore.get = {"F1": fascicolo, "F2": altro}.get
        assert "Indica il titolo" in registro_cancelleria_http_payload(domanda)["answer"]
        assert "Più fascicoli" in registro_cancelleria_http_payload(f"{domanda} RG 345/2026")["answer"]
        roma = registro_cancelleria_http_payload(f"{domanda} RG 345/2026 presso il Tribunale di Roma")
        assert "Non risultano variazioni" in roma["answer"]
        blocchi_roma = roma["lex_unified_chat"]["renderer_blocks"]
        assert blocchi_roma[0]["title"] == "Altra pratica"
        assert not any(voce.get("href", "").startswith("/fascicoli/F1") for voce in blocchi_roma[-1]["items"])
        fascicolo.id_cliente = "C1"
        monkeypatch.setattr("web.services.clienti_visibilita.cliente_visibile", lambda _: False)
        assert "fascicolo visibile" in registro_cancelleria_http_payload(domanda, "F1")["answer"]
    assert repository.db_path.read_bytes() == prima


def test_nuova_attivita_lex_precompila_solo_fascicolo_visibile(monkeypatch):
    from flask import Flask, g
    from urllib.parse import parse_qs, urlsplit
    from lex.http_nuova_attivita import nuova_attivita_http_payload

    gcase = Fascicolo(id="F1", numero="2026/1", titolo="Pratica Rossi", tipo=TipoFascicolo.CIVILE)
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: SimpleNamespace(get=lambda _: gcase))
    richiesta = "Registra un’attività il 25/11/2026 titolo “Incontro” tipo consultazione descrizione “Nota sintetica”"
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda scope: scope == "fascicoli.leggi")
        assert "non consente" in nuova_attivita_http_payload(richiesta, "F1")["answer"]
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda _: True)
        risposta = nuova_attivita_http_payload(richiesta, "F1")
        url = urlsplit(risposta["lex_unified_chat"]["renderer_blocks"][0]["items"][0]["href"])
        assert url.path == "/fascicoli/F1"
        assert not url.query
        assert parse_qs(url.fragment.split("?", 1)[1]) == {
            "data": ["2026-11-25"], "titolo": ["Incontro"], "tipo": ["CONSULTAZIONE"], "descrizione": ["Nota sintetica"],
        }
        assert not gcase.attivita
        assert "Controlla la data" in nuova_attivita_http_payload(richiesta.replace("25/11", "31/11"), "F1")["answer"]
        gcase.id_cliente = "C1"
        monkeypatch.setattr("web.services.clienti_visibilita.cliente_visibile", lambda _: False)
        assert "fascicolo visibile" in nuova_attivita_http_payload(richiesta, "F1")["answer"]


def test_profilo_fascicolo_lex_mostra_stato_e_dati_visibili(monkeypatch):
    from flask import Flask, g
    from lex.http_profilo_fascicolo import profilo_fascicolo_http_payload

    fascicolo = Fascicolo(
        id="F1", numero="2026/1", titolo="Pratica Rossi", tipo=TipoFascicolo.CIVILE,
        tribunale="Tribunale di Milano", numero_rg="345", anno_rg=2026, giudice="Giudice Verdi",
        stato=StatoFascicolo.IN_CORSO, note="Nota ordinaria", note_riservate="Nota riservata",
        compenso_pattuito=1200,
    )
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: SimpleNamespace(get=lambda _: fascicolo))
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda scope: scope == "fascicoli.leggi")
        payload = profilo_fascicolo_http_payload("Mostrami la scheda del fascicolo", "F1")
        blocchi = payload["lex_unified_chat"]["renderer_blocks"]
        campi = {riga["label"]: riga["value"] for riga in blocchi[0]["fields"]}
        assert campi["Stato della pratica"] == "In corso"
        assert campi["N. registro"] == "RG 345/2026"
        assert campi["Giudice"] == "Giudice Verdi"
        assert campi["Note"] == "Nota ordinaria"
        assert "Compenso pattuito" not in campi
        assert "Nota riservata" not in str(payload)
        assert blocchi[1]["items"][0]["href"] == "/fascicoli/F1#profilo"
        stato = profilo_fascicolo_http_payload("Qual è lo stato del fascicolo", "F1")
        assert "In corso" in stato["answer"]
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda _: False)
        assert "non consente" in profilo_fascicolo_http_payload("Mostrami la scheda del fascicolo", "F1")["answer"]


def test_udienze_scadenze_del_fascicolo_rispettano_permessi_e_stato(monkeypatch):
    from flask import Flask, g
    from lex.http_udienze_scadenze import udienze_scadenze_http_payload
    from pct.agenda import Appuntamento, TipoAppuntamento
    from pct.scadenziario import Scadenza, StatoTermine

    fascicolo = Fascicolo(id="F1", numero="2026/1", titolo="Pratica Rossi", tipo=TipoFascicolo.CIVILE)
    appuntamenti = [
        Appuntamento("A1", "Udienza visibile", TipoAppuntamento.UDIENZA, "2027-01-21T11:00:00", 30, "", id_fascicolo="F1"),
        Appuntamento("A2", "Altro fascicolo", TipoAppuntamento.UDIENZA, "2027-01-21T14:00:00", 30, "", id_fascicolo="F2"),
        Appuntamento("A3", "Cliente non condiviso", TipoAppuntamento.UDIENZA, "2027-01-21T15:00:00", 30, "", id_fascicolo="F1", id_cliente="C2"),
    ]
    termini = [
        Scadenza(id="S1", id_fascicolo="F1", titolo="Termine registrato", data_scadenza="2027-01-22"),
        Scadenza(id="S2", id_fascicolo="F1", titolo="Termine già concluso", data_scadenza="2027-01-22", stato=StatoTermine.COMPLETATO),
        Scadenza(id="S3", id_fascicolo="F1", titolo="Udienza visibile", data_scadenza="2027-01-21"),
    ]
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: SimpleNamespace(get=lambda fid: fascicolo if fid == "F1" else None))
    monkeypatch.setattr("lex.fascicolo_accesso._cliente_visibile", lambda _: False)
    app = Flask(__name__)
    app.extensions["core_runtime"] = {
        "get_agenda_candidati_fascicolo": lambda _: appuntamenti,
        "get_scadenze_del_fascicolo": lambda _: termini,
    }
    domanda = "Mostrami le udienze e scadenze del fascicolo"
    with app.test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda scope: scope in {"fascicoli.leggi", "scadenziario.leggi"})
        parziale = udienze_scadenze_http_payload(domanda, "F1")
        assert "Agenda non disponibile" in parziale["answer"]
        assert "/agenda/A1" not in str(parziale)
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda _: True)
        payload = udienze_scadenze_http_payload(domanda, "F1")
        blocchi = payload["lex_unified_chat"]["renderer_blocks"]
        assert [blocco["title"] for blocco in blocchi if blocco["type"] == "client_card"] == ["Udienza visibile", "Termine registrato"]
        assert blocchi[-1]["items"][0]["href"] == "/fascicoli/F1#udienze"

        assert "Indica il titolo" in udienze_scadenze_http_payload(domanda)["answer"]
        assert "Non ho trovato" in udienze_scadenze_http_payload(domanda, "F2")["answer"]
        g.utente_corrente.ha_permesso = lambda scope: scope in {"fascicoli.leggi", "agenda.leggi"}
        solo_agenda = udienze_scadenze_http_payload(domanda, "F1")
        assert "non consente di consultare lo Scadenziario" in solo_agenda["answer"]
        assert "Termine registrato" not in repr(solo_agenda)
        assert "Udienza visibile" in repr(solo_agenda)
        assert "fonti richieste" in udienze_scadenze_http_payload("Mostra le scadenze del fascicolo", "F1")["answer"]
        g.utente_corrente.ha_permesso = lambda _: True
        assert "disponibili in una sola pagina" in udienze_scadenze_http_payload(domanda + " pagina 2", "F1")["answer"]


def test_audit_fascicolo_lex_separa_operazioni_e_prova_e_richiede_permesso(monkeypatch):
    from flask import Flask, g
    from lex.http_audit_fascicolo import audit_fascicolo_http_payload

    fascicolo = Fascicolo(id="F1", numero="2026/1", titolo="Pratica Rossi", tipo=TipoFascicolo.CIVILE)
    registrazioni = [SimpleNamespace(
        id="A1", event_type="document_attached", created_at="2026-11-25T10:00:00Z",
        message="Documento collegato", reason="", payload={"document_id": "D1"},
    )]
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: SimpleNamespace(get=lambda _: fascicolo))
    monkeypatch.setattr("web.helpers.get_practice_engine", lambda: SimpleNamespace(list_audit=lambda _: registrazioni))
    domanda = "Mostrami l’audit del fascicolo"
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda scope: scope == "fascicoli.leggi")
        assert "non consente" in audit_fascicolo_http_payload(domanda, "F1")["answer"]
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda _: True)
        payload = audit_fascicolo_http_payload(domanda, "F1")
        blocchi = payload["lex_unified_chat"]["renderer_blocks"]
        assert blocchi[0]["subtitle"] == "Registro operativo"
        assert not any(campo["label"] == "Firma" for campo in blocchi[0]["fields"])
        assert blocchi[0]["actions"][0]["href"].startswith("/fascicoli/F1/documenti/D1/visualizza")
        assert blocchi[-1]["items"] == [{"label": "Apri Audit nel fascicolo", "href": "/fascicoli/F1#audit"}]
        solo_prova = audit_fascicolo_http_payload("Mostrami l’audit probatorio del fascicolo", "F1")
        assert "Nessun evento" in solo_prova["answer"]
        fascicolo.id_cliente = "C1"
        monkeypatch.setattr("web.services.clienti_visibilita.cliente_visibile", lambda _: False)
        assert "fascicolo visibile" in audit_fascicolo_http_payload(domanda, "F1")["answer"]


def test_registro_attivita_lex_usa_filtri_nativi_e_permesso(monkeypatch):
    from flask import Flask, g
    from lex.http_registro_attivita import registro_attivita_http_payload
    from pct.auth import EventoAudit

    operatore = SimpleNamespace(id="U1", username="mrossi", nome_completo="Mario Rossi", attivo=True)
    evento = EventoAudit(id="A1", timestamp="2026-11-25T18:20:00", id_utente="U1", username="mrossi",
                         azione="clienti.crea", dettagli="Registrazione di collaudo", esito="OK")
    chiamate = []

    def carica(**filtri):
        chiamate.append(filtri)
        return [evento]

    gestore = SimpleNamespace(tutti=lambda: [operatore], audit_log=carica)
    monkeypatch.setattr("web.helpers.get_utenti", lambda: gestore)
    monkeypatch.setattr("web.services.react_audit_bridge.build_audit_view",
                        lambda voci: {"eventi": [voce.to_dict() for voce in voci]})
    domanda = "Mostrami il registro attività dello studio operatore “Mario Rossi” azione clienti.crea del 25/11/2026"
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda _: False)
        assert "non consente" in registro_attivita_http_payload(domanda)["answer"]
        assert not chiamate
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda scope: scope == "audit.leggi")
        payload = registro_attivita_http_payload(domanda)
        assert chiamate == [{
            "id_utente": "U1", "azione": "clienti.crea", "da": "2026-11-25", "a": "2026-11-25T23:59:59.999999", "limit": 200,
        }]
        blocchi = payload["lex_unified_chat"]["renderer_blocks"]
        assert any(campo["value"] == "Registrazione di collaudo" for campo in blocchi[0]["fields"])
        assert blocchi[1]["items"][0]["href"] == "/registro-attivita?da=2026-11-25&a=2026-11-25&id_utente=U1&azione=clienti.crea"

        dettaglio = registro_attivita_http_payload(blocchi[0]["actions"][0]["prompt"])
        scheda, = dettaglio["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "ID evento", "value": "A1"} in scheda["fields"]
        assert chiamate[-1] == {"limit": 10000}
        assert "Evento audit non trovato" in registro_attivita_http_payload("Mostra evento audit id inesistente")["answer"]

        esportazione = domanda.replace("Mostrami il", "Esporta il") + " in CSV"
        snapshot = list(chiamate)
        [scheda] = registro_attivita_http_payload(esportazione)["lex_unified_chat"]["renderer_blocks"]
        assert scheda["items"][0]["href"] == (
            "/audit/esporta.csv?da=2026-11-25&a=2026-11-25T23%3A59%3A59.999999&id_utente=U1&azione=clienti.crea"
        )

        assert "Ometti il numero di pagina" in registro_attivita_http_payload(esportazione.removesuffix(" in CSV") + " pagina 2")["answer"]
        assert "data valida" in registro_attivita_http_payload(domanda.replace("25/11", "31/11"))["answer"]
        assert "data iniziale" in registro_attivita_http_payload(
            domanda.replace("del 25/11/2026", "dal 26/11/2026 al 25/11/2026")
        )["answer"]
        assert "Indica al massimo un operatore" in registro_attivita_http_payload(
            domanda.replace("azione clienti.crea", "azione clienti.crea azione clienti.modifica")
        )["answer"]
        assert "un solo operatore dello studio" in registro_attivita_http_payload(
            domanda.replace("Mario Rossi", "Operatore inesistente")
        )["answer"]
        assert "Indica operatore, azione o periodo" in registro_attivita_http_payload(
            domanda.replace("azione clienti.crea", "criterio imprevisto")
        )["answer"]
        assert "un solo operatore" in registro_attivita_http_payload(domanda.replace("Mario Rossi", "Inesistente"))["answer"]
        assert chiamate == snapshot

        from urllib.parse import parse_qs, urlsplit

        for limite, chiave, valore_csv in (
            ("dal 25/11/2026", "da", "2026-11-25"),
            ("fino al 25/11/2026", "a", "2026-11-25T23:59:59.999999"),
        ):
            comando = domanda.replace("del 25/11/2026", limite)
            elenco = registro_attivita_http_payload(comando)["lex_unified_chat"]["renderer_blocks"]
            filtro_vista = parse_qs(urlsplit(elenco[-1]["items"][0]["href"]).query)
            assert filtro_vista[chiave] == ["2026-11-25"]
            assert ({"da", "a"} & filtro_vista.keys()) == {chiave}
            assert chiamate[-1][chiave] == valore_csv
            assert ({"da", "a"} & chiamate[-1].keys()) == {chiave}
            prima_export = list(chiamate)
            risposta_csv = registro_attivita_http_payload(comando.replace("Mostrami il", "Esporta il") + " in CSV")
            link_csv = risposta_csv["lex_unified_chat"]["renderer_blocks"][0]["items"][0]["href"]
            assert parse_qs(urlsplit(link_csv).query) == {**filtro_vista, chiave: [valore_csv]}
            assert chiamate == prima_export


def test_utenti_studio_lex_isola_studio_e_legge_permessi_effettivi(monkeypatch):
    from flask import Flask, g
    from lex.http_utenti_studio import utenti_studio_http_payload
    from pct.auth import RuoloUtente, Utente

    interno = Utente(id="U1", username="mrossi", nome_completo="Mario Rossi", ruolo=RuoloUtente.SEGRETERIA,
                     tenant_slug="studio-a", permessi_extra=["audit.leggi"], permessi_negati=["clienti.leggi"],
                     password_hash="valore-da-non-restutire", totp_secret="segreto-da-non-restituire")
    esterno = Utente(id="U2", username="esterno", tenant_slug="studio-b")
    gestore = SimpleNamespace(tutti=lambda: [interno, esterno], get=lambda _: interno,
                             per_ruolo=lambda ruolo: [interno] if ruolo == interno.ruolo else [])
    monkeypatch.setattr("web.helpers.get_utenti", lambda: gestore)
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda _: False)
        assert "non consente" in utenti_studio_http_payload("Mostrami gli utenti dello studio")["answer"]
        g.utente_corrente = SimpleNamespace(tenant_slug="studio-a", ha_permesso=lambda scope: scope == "utenti.leggi")
        lista = utenti_studio_http_payload("Mostrami gli utenti attivi dello studio con ruolo segreteria")
        assert "Mario Rossi" in str(lista)
        assert "esterno" not in str(lista)
        permessi = utenti_studio_http_payload("Mostrami i permessi effettivi dell’utente mrossi")
        scheda = permessi["lex_unified_chat"]["renderer_blocks"][0]
        assert "audit.leggi" in scheda["items"]
        assert "clienti.leggi" not in scheda["items"]
        assert "segreto-da-non-restituire" not in str(permessi)
        assert "valore-da-non-restutire" not in str(permessi)
        profilo = utenti_studio_http_payload("Mostrami i permessi del ruolo segreteria")
        assert "Segreteria" in profilo["answer"]
        assert "Permessi di base" in profilo["answer"]

        personalizzati = utenti_studio_http_payload("Mostra i permessi personalizzati dell’utente mrossi")
        schede = {blocco["title"]: blocco for blocco in personalizzati["lex_unified_chat"]["renderer_blocks"]}
        assert "audit.leggi" in schede["Permessi aggiunti"]["items"]
        assert "clienti.leggi" in schede["Permessi negati"]["items"]
        assert "clienti.leggi" not in schede["Permessi effettivi"]["items"]
        matrice = utenti_studio_http_payload("Quali ruoli hanno il permesso clienti.leggi")
        campi = matrice["lex_unified_chat"]["renderer_blocks"][0]["fields"]
        assert {"label": "Segreteria", "value": "Concesso"} in campi
        assert "non è riconosciuto" in utenti_studio_http_payload("Quali ruoli hanno il permesso inventato.scopo")["answer"]
        assert "Non ho trovato un ruolo" in utenti_studio_http_payload("Mostra i permessi del ruolo inesistente")["answer"]
        assert "Mario Rossi" in str(utenti_studio_http_payload("Chi ha il ruolo segreteria"))
        assert "un solo utente visibile" in utenti_studio_http_payload("Mostra la scheda dell’utente esterno")["answer"]

        reimposta = "Apri la reimpostazione della password dell’utente mrossi"
        assert "non consente di reimpostare" in utenti_studio_http_payload(reimposta)["answer"]
        g.utente_corrente.ha_permesso = lambda scope: scope in {"utenti.leggi", "utenti.scrivi"}
        prepara = utenti_studio_http_payload(reimposta)
        azione = prepara["lex_unified_chat"]["renderer_blocks"][0]["items"][0]
        assert azione["href"] == "/utenti/U1/modifica#reimpostazione-credenziale"
        assert interno.password_hash == "valore-da-non-restutire"


def test_bozza_messaggio_lex_precompila_recapito_specifico_senza_invii(monkeypatch):
    from flask import Flask, g
    from urllib.parse import parse_qs, urlsplit
    from lex.http_bozza_messaggio import bozza_messaggio_http_payload

    cliente = Cliente(id="C1", tipo=TipoCliente.PERSONA_FISICA, nome="Mario", cognome="Rossi")
    cliente.recapiti.pec = "rossi@pec.example.test"
    cliente.recapiti.email = "rossi@example.test"
    fascicolo = Fascicolo(id="F1", numero="2026/1", titolo="Pratica Rossi", tipo=TipoFascicolo.CIVILE, id_cliente="C1")
    gestore = SimpleNamespace(tutti=lambda **_: [cliente], get=lambda _: cliente)
    monkeypatch.setattr("web.helpers.get_clienti", lambda: gestore)
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: SimpleNamespace(get=lambda _: fascicolo))
    monkeypatch.setattr("web.services.clienti_visibilita.loader_clienti_visibili", lambda loader: loader)
    monkeypatch.setattr("web.services.clienti_visibilita.cliente_visibile", lambda _: True)
    domanda = "Prepara una PEC oggetto “Aggiornamento” testo “Ci sentiamo domani”"
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda _: False)
        assert "non consente" in bozza_messaggio_http_payload(domanda, "F1")["answer"]
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda _: True)
        bozza = bozza_messaggio_http_payload(domanda, "F1")
        url = urlsplit(bozza["lex_unified_chat"]["renderer_blocks"][0]["items"][0]["href"])
        assert url.path == "/email/scrivi" and not url.query
        assert parse_qs(url.fragment.split("?", 1)[1]) == {
            "a": ["rossi@pec.example.test"], "oggetto": ["Aggiornamento"], "corpo": ["Ci sentiamo domani"], "id_cliente": ["C1"],
        }
        ordinaria = bozza_messaggio_http_payload("Prepara una email al cliente Mario Rossi oggetto “Aggiornamento”")
        assert "rossi%40example.test" in str(ordinaria)
        cliente.recapiti.pec = ""
        assert "manca un indirizzo valido per PEC" in bozza_messaggio_http_payload(domanda, "F1")["answer"]

        assert "Indica il cliente o il fascicolo" in bozza_messaggio_http_payload("Prepara una PEC")["answer"]
        assert "destinatario" in bozza_messaggio_http_payload(domanda)["answer"]
        assert "un solo cliente" in bozza_messaggio_http_payload(
            "Prepara una email al cliente Non Esistente oggetto “Aggiornamento”"
        )["answer"]
        assert "da 1 a 250" in bozza_messaggio_http_payload(
            'Prepara una PEC al cliente Mario Rossi oggetto "' + "x" * 251 + '"'
        )["answer"]
        sospeso = SimpleNamespace(ha_permesso=lambda scope: scope == "messaggi.scrivi")
        g.utente_corrente = sospeso
        assert "non consente di consultare il fascicolo" in bozza_messaggio_http_payload(domanda, "F1")["answer"]
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda _: True)

        telefono = "Prepara un SMS al cliente Mario Rossi testo “Conferma ricezione”"
        assert "manca un numero valido per SMS" in bozza_messaggio_http_payload(telefono)["answer"]
        assert "testo del messaggio tra virgolette" in bozza_messaggio_http_payload(
            "Prepara un WhatsApp al cliente Mario Rossi"
        )["answer"]
        assert "da 1 a 3000" in bozza_messaggio_http_payload(
            'Prepara un SMS al cliente Mario Rossi testo "' + "x" * 3001 + '"'
        )["answer"]
        cliente.recapiti.cellulare = "+393331234567"
        for canale in ("SMS", "WhatsApp"):
            bozza = bozza_messaggio_http_payload(telefono.replace("SMS", canale))
            url = urlsplit(bozza["lex_unified_chat"]["renderer_blocks"][0]["items"][0]["href"])
            assert url.path == "/messaggi/nuovo"
            assert parse_qs(url.query) == {"canale": [canale.upper()], "id_cliente": ["C1"]}
            assert parse_qs(url.fragment.split("?", 1)[1]) == {
                "canale": [canale.upper()], "id_cliente": ["C1"], "telefono": [cliente.recapiti.cellulare],
                "testo": ["Conferma ricezione"],
            }


def test_conto_economico_lex_usa_il_conto_nativo_e_non_cambia_lo_stato(monkeypatch):
    from flask import Flask, g
    from lex.http_conto_economico import conto_economico_http_payload

    fascicolo = Fascicolo(id="F1", numero="2026/1", titolo="Pratica Rossi", tipo=TipoFascicolo.CIVILE)
    conto = {
        "ok": True, "aggiornamentoPendente": True,
        "righe": [{"etichetta": "Spese ed esborsi", "importoLabel": "€ 42,50", "stato": "Documentate",
                   "fonti": [{"label": "Ricevuta", "href": "/fascicoli/F1/documenti/D1/visualizza"}]}],
        "percorso": {"passi": [{"etichetta": "Verifica esborsi", "fatto": True}], "prossimoPasso": "Procedi"},
    }
    chiamate = []

    def carica(*args, **kwargs):
        chiamate.append((args, kwargs))
        return conto

    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: SimpleNamespace(get=lambda _: fascicolo))
    monkeypatch.setattr("web.services.fascicolo_conto_economico_runtime.conto_economico_con_riscontri", carica)
    monkeypatch.setattr("web.services.riscontri_processuali_runtime.lettura_materializzata", lambda _: {"fonte": "salvata"})
    richiesta = "Mostrami il conto economico del fascicolo"
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda _: False)
        assert "non consente" in conto_economico_http_payload(richiesta, "F1")["answer"]
        assert not chiamate
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda scope: scope == "fascicoli.leggi")
        risposta = conto_economico_http_payload(richiesta, "F1")
        blocchi = risposta["lex_unified_chat"]["renderer_blocks"]
        assert blocchi[0]["fields"][0]["value"] == "€ 42,50"
        assert blocchi[0]["actions"][0]["href"] == "/fascicoli/F1/documenti/D1/visualizza"
        assert "aggiornamento" in risposta["answer"]
        assert "Procedi" not in risposta["answer"]
        assert chiamate == [(("F1",), {"lettura": {"fonte": "salvata"}, "puo_leggere_fascicolo": True})]
        fascicolo.id_cliente = "C1"
        monkeypatch.setattr("web.services.clienti_visibilita.cliente_visibile", lambda _: False)
        assert "fascicolo visibile" in conto_economico_http_payload(richiesta, "F1")["answer"]


def test_conto_economico_lex_senza_accesso_ai_documenti(monkeypatch):
    from flask import Flask, g
    from lex.http_conto_economico import conto_economico_http_payload

    fascicolo = Fascicolo(id="F1", numero="2026/1", titolo="Pratica Rossi", tipo=TipoFascicolo.CIVILE)
    conto = {
        "ok": True,
        "righe": [{"etichetta": "Esborsi", "fonti": [{"label": "Ricevuta cartacea"}]}],
        "percorso": {"prossimoPasso": "Verifica esborsi"},
    }

    def carica(fascicolo_id, *, lettura, puo_leggere_fascicolo):
        assert fascicolo_id == "F1" and lettura is None and not puo_leggere_fascicolo
        return conto

    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: SimpleNamespace(get=lambda _: fascicolo))
    monkeypatch.setattr("web.services.fascicolo_conto_economico_runtime.conto_economico_con_riscontri", carica)
    richiesta = "Mostrami il conto economico del fascicolo"
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda scope: scope == "fatturazione.leggi")
        assert "Indica il titolo" in conto_economico_http_payload(richiesta)["answer"]
        risposta = conto_economico_http_payload(richiesta, "F1")
        assert "Verifica esborsi" in risposta["answer"]
        blocco = risposta["lex_unified_chat"]["renderer_blocks"][0]
        assert blocco["fields"] == [{"label": "Fonti", "value": "Ricevuta cartacea"}]
        assert blocco["actions"] == []
        conto["ok"] = False
        assert "non è disponibile" in conto_economico_http_payload(richiesta, "F1")["answer"]


def test_elenco_fascicoli_lex_invoca_catalogo_con_filtri_e_scope(monkeypatch):
    from flask import Flask, g
    from lex.http_elenco_fascicoli import elenco_fascicoli_http_payload

    chiamate = []

    def carica(**params):
        chiamate.append(params)
        return {"items": [{"id": "F1", "title": "Pratica Rossi", "status": "in_corso", "rg": "345/2026"}],
                "pagination": {"total": 9, "pages": 2}}

    monkeypatch.setattr("web.services.clienti_visibilita.clienti_condivisi_con_utente", lambda: {"C1"})
    app = Flask(__name__)
    app.extensions["core_runtime"] = {"build_fascicoli_list_payload": carica}
    domanda = "Elencami i fascicoli in corso del cliente “Mario Rossi” ufficio “Tribunale di Milano” RG 345 / 2026 pagina 2"
    with app.test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda _: False)
        assert "non consente" in elenco_fascicoli_http_payload(domanda)["answer"]
        assert not chiamate
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda scope: scope == "fascicoli.leggi")
        payload = elenco_fascicoli_http_payload(domanda)
        assert chiamate == [{
            "pagina_lex": True, "client_keys": {"C1"}, "page": 2, "page_size": 8, "sort": "rg",
            "status": "in_corso", "client": "Mario Rossi", "court": "Tribunale di Milano", "rg": "345/2026",
        }]
        blocchi = payload["lex_unified_chat"]["renderer_blocks"]
        assert blocchi[0]["actions"][0]["href"] == "/fascicoli/F1"
        assert blocchi[1]["items"][:1] == [{
            "label": "Pagina precedente",
            "prompt": domanda.removesuffix("2") + "1",
        }]
        elenco_fascicoli_http_payload(blocchi[1]["items"][0]["prompt"])
        assert chiamate[1] == {**chiamate[0], "page": 1}

        elenco_fascicoli_http_payload(
            "Elencami i fascicoli attivi; tipo civile; senza RG; con alert; con comunicazioni non lette; "
            "con pagamenti in sospeso; duplicati"
        )
        assert chiamate[-1] == {
            "pagina_lex": True, "client_keys": {"C1"}, "page": 1, "page_size": 8, "sort": "rg",
            "type_filter": "civile", "missing_rg_only": True, "alerts_only": True,
            "communications_only": True, "payments_only": True, "duplicates_only": True,
        }



def test_export_fascicoli_lex_condivide_i_filtri_del_catalogo():
    from urllib.parse import parse_qs, urlsplit

    from flask import Flask, g
    from lex.http_elenco_fascicoli import esporta_fascicoli_http_payload

    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda scope: scope == "fascicoli.leggi")
        risposta = esporta_fascicoli_http_payload(
            "Esporta i fascicoli attivi del cliente “Rossi; Studio” ufficio Milano; tipo civile; senza RG in PDF"
        )
        href = risposta["lex_unified_chat"]["renderer_blocks"][0]["items"][0]["href"]
        assert parse_qs(urlsplit(href).query) == {
            "catalogo": ["1"], "client": ["Rossi; Studio"], "court": ["Milano"],
            "type": ["civile"], "missing_rg_only": ["1"],
        }
        fuori_pagina = esporta_fascicoli_http_payload("Esporta i fascicoli attivi pagina 2 in CSV")
        assert "tutte le pagine" in fuori_pagina["answer"]

        economico = esporta_fascicoli_http_payload(
            "Esporta i fascicoli attivi; contributo unificato pagato; liquidazione parziale; parcella da emettere in CSV"
        )
        href = economico["lex_unified_chat"]["renderer_blocks"][0]["items"][0]["href"]
        assert parse_qs(urlsplit(href).query) == {
            "catalogo": ["1"], "cu": ["pagato"], "liquidazione": ["parziale"],
            "parcella": ["da_emettere"], "vista": ["economica"],
        }



def test_archivio_fascicoli_lex_filtra_prima_di_produrre_le_righe(monkeypatch):
    from flask import Flask, g
    from lex.http_elenco_fascicoli import elenco_fascicoli_http_payload
    from pct.fascicoli import DatiArchivio

    comune = dict(numero="2026/1", tipo=TipoFascicolo.CIVILE, stato=StatoFascicolo.ARCHIVIATO,
                  tribunale="Tribunale di Milano", anno_rg=2026, codice_ufficio_portale="MILANO")
    visibile = Fascicolo(id="F1", titolo="Ricorso archiviato", id_cliente="C1", numero_rg="345", **comune, archivio=DatiArchivio(
        data_archiviazione="2026-11-25", motivo="Decisione", esito_finale="Favorevole",
        percorso_zip="/archivio/interno/riservato.zip",
    ))
    escluso = Fascicolo(id="F2", titolo="Pratica non condivisa", id_cliente="C2", numero_rg="345", **comune)
    simile = Fascicolo(id="F3", titolo="RG simile", id_cliente="C1", numero_rg="1345", **comune)
    gestore = SimpleNamespace(tutti=lambda **filtri: [visibile, escluso, simile] if filtri["stato"] == StatoFascicolo.ARCHIVIATO else [])
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: gestore)
    monkeypatch.setattr("web.services.clienti_visibilita.clienti_condivisi_con_utente", lambda: {"C1"})
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda scope: scope == "fascicoli.leggi")
        payload = elenco_fascicoli_http_payload("Mostrami i fascicoli archiviati ufficio MILANO RG 00345/2026")
        blocchi = payload["lex_unified_chat"]["renderer_blocks"]
        assert [blocco["title"] for blocco in blocchi if blocco["type"] == "client_card"] == ["Ricorso archiviato"]
        campi = {riga["label"]: riga["value"] for riga in blocchi[0]["fields"]}
        assert campi["Esito finale"] == "Favorevole"
        assert campi["Motivo"] == "Decisione"
        assert campi["Archiviato il"] == "2026-11-25"
        assert blocchi[0]["actions"][-1]["href"] == "/fascicoli/F1/archivio/scarica"
        assert "/archivio/interno/" not in str(payload)
        assert not any("prompt" in azione for azione in blocchi[0]["actions"])
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda scope: scope in {"fascicoli.leggi", "fascicoli.archivia"})
        archivio = elenco_fascicoli_http_payload("Mostrami i fascicoli archiviati ufficio MILANO RG 00345/2026")
        scheda = archivio["lex_unified_chat"]["renderer_blocks"][0]
        assert scheda["actions"][-1] == {
            "label": "Prepara il ripristino",
            "prompt": "Ripristina in chat il fascicolo ID F1",
        }



def test_documento_per_fascicolo_nominato_usa_solo_la_pratica_indicata(monkeypatch):
    from flask import Flask, g
    from lex.http_documento_cliente import documento_cliente_http_payload, riferimento_documento_fascicolo
    from pct.fascicoli import Documento, TipoDocumento

    documento = Documento(id="D1", nome="Atto.pdf", tipo=TipoDocumento.ALTRO, percorso="Atto.pdf")
    attivo = Fascicolo(id="F1", numero="2026/1", titolo="Pratica attiva", tipo=TipoFascicolo.CIVILE, documenti=[documento])
    richiesto = Fascicolo(id="F2", numero="2026/2", titolo="Pratica richiesta", tipo=TipoFascicolo.CIVILE, documenti=[documento])
    gestore = SimpleNamespace(tutti=lambda **_: [attivo, richiesto])
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: gestore)
    domanda = "Visualizza il documento “Atto.pdf” del fascicolo “Pratica richiesta”"
    assert riferimento_documento_fascicolo(domanda) == ("Atto.pdf", "Pratica richiesta", 1, 1, "anteprima")
    assert riferimento_documento_fascicolo(
        "Leggi il documento “Atto.pdf” del fascicolo “Pratica richiesta” pagina 2 parte 3"
    ) == ("Atto.pdf", "Pratica richiesta", 2, 3, "testo")
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda scope: scope == "fascicoli.leggi")
        payload = documento_cliente_http_payload(
            domanda, "Atto.pdf", "", 1, 1, fascicolo_id="F1", riferimento_fascicolo="Pratica richiesta", anteprima=True,
        )
        blocchi = payload["lex_unified_chat"]["renderer_blocks"]
        assert blocchi[0]["items"][0]["href"] == "/fascicoli/F2/documenti/D1/visualizza"
        richiesto.id_cliente = "C2"
        monkeypatch.setattr("web.services.clienti_visibilita.cliente_visibile", lambda _: False)
        negato = documento_cliente_http_payload(
            domanda, "Atto.pdf", "", 1, 1, fascicolo_id="F1", riferimento_fascicolo="Pratica richiesta", anteprima=True,
        )
        assert "fascicolo visibile" in negato["answer"]


def test_elenco_documenti_usa_id_esatto_e_mantiene_fascicolo_tra_pagine(monkeypatch):
    from flask import Flask, g
    from lex.http_inventario_documenti import inventario_documenti_http_payload
    from pct.fascicoli import Documento, TipoDocumento

    documenti = [
        Documento(id=f"D{i}", nome=f"Atto {i}.pdf", tipo=TipoDocumento.ALTRO, percorso=f"Atto {i}.pdf")
        for i in range(9)
    ]
    documenti.append(Documento(id="ALTRO", nome="Relazione.pdf", tipo=TipoDocumento.ALTRO, percorso="relazione.pdf"))
    documenti.append(
        Documento(id="TRASH", nome="Nel cestino.pdf", tipo=TipoDocumento.ALTRO, percorso="trashed.pdf", eliminato_il="2026-01-01")
    )
    richiesto = Fascicolo(id="F1", numero="2026/1", titolo="Roma", tipo=TipoFascicolo.CIVILE, documenti=documenti)
    omonimo = Fascicolo(id="F2", numero="2026/2", titolo="F1", tipo=TipoFascicolo.CIVILE)
    gestore = SimpleNamespace(tutti=lambda **_: [omonimo, richiesto])
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: gestore)
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda scope: scope == "fascicoli.leggi")
        prima = inventario_documenti_http_payload("Elenca i documenti del fascicolo id F1", "F2")
        blocchi = prima["lex_unified_chat"]["renderer_blocks"]
        assert "Documenti trovati 10" in prima["answer"] and "Pagina 1 di 2" in prima["answer"]
        assert sum(blocco["type"] == "client_card" for blocco in blocchi) == 8
        assert "Nel cestino" not in str(blocchi)
        seconda = inventario_documenti_http_payload(blocchi[-2]["items"][0]["prompt"], "F2")
        assert "Documenti trovati 10" in seconda["answer"] and "Pagina 2 di 2" in seconda["answer"]
        assert sum(b["type"] == "client_card" for b in seconda["lex_unified_chat"]["renderer_blocks"]) == 2

        filtrata = inventario_documenti_http_payload(
            "Elenca i documenti archiviati del fascicolo ID F1 con nome contenente “ATTO”", "F2",
        )
        assert "Documenti trovati 9" in filtrata["answer"]
        prossimo = filtrata["lex_unified_chat"]["renderer_blocks"][-2]["items"][0]["prompt"]
        assert prossimo == "Elenca i documenti archiviati nel fascicolo id F1 con nome contenente “ATTO” pagina 2"
        ultima = inventario_documenti_http_payload(prossimo, "F2")
        blocchi_ultima = ultima["lex_unified_chat"]["renderer_blocks"]
        assert [b["title"] for b in blocchi_ultima if b["type"] == "client_card"] in [[f"Atto {i}.pdf"] for i in range(9)]
        assert blocchi_ultima[-2]["items"][0]["prompt"].endswith("con nome contenente “ATTO” pagina 1")


def test_navigazione_lettore_mantiene_documento_e_salta_pagina_senza_testo():
    from lex.http_documento_cliente import formatta_testo_documento, riferimento_documento_fascicolo

    comando = "Leggi il documento id D1 nel fascicolo id F1"
    _, blocchi = formatta_testo_documento("", 3, "", [], "Atto.pdf", 2, 1, comando=comando)
    assert [riferimento_documento_fascicolo(voce["prompt"]) for voce in blocchi[0]["items"]] == [
        ("id D1", "id F1", 1, 1, "testo"), ("id D1", "id F1", 3, 1, "testo"),
    ]


def test_sintesi_documento_riferisce_intervallo_pagine_e_ocr(monkeypatch):
    from lex.http_documento_cliente import _sintesi_documento, riferimento_sintesi_documento

    domanda = "Fammi una sintesi del documento “Atto.pdf” del fascicolo “Pratica Rossi” da pagina 2 a pagina 3"
    assert riferimento_sintesi_documento(domanda) == ("Atto.pdf", "Pratica Rossi", "", 2, 3)
    assert riferimento_sintesi_documento("Riassumi il documento Atto.pdf del cliente Mario Rossi") == (
        "Atto.pdf", "", "Mario Rossi", 1, None,
    )
    chiamate = []

    def riconosci(_data, _nome, pagina):
        chiamate.append(pagina)
        if pagina == 2:
            return SimpleNamespace(origine="ocr", paragraphs=["Il verbale attesta la consegna del bene."])
        return SimpleNamespace(origine="pdf", paragraphs=[])

    monkeypatch.setattr("web.services.document_ocr_documento.conta_pagine", lambda *_: 12)
    monkeypatch.setattr("web.services.document_ocr_documento.riconosci_pagina", riconosci)
    messaggio, blocchi = _sintesi_documento(b"%PDF-", "Atto.pdf", 2, 3)
    assert chiamate == [2, 3]
    assert "da pagina 2 a pagina 3 su 12" in messaggio
    assert "Pagina 2 · Il verbale attesta la consegna del bene." in blocchi[0]["text"]
    assert any("OCR" in avviso for avviso in blocchi[0]["items"])
    assert "Pagine senza testo estratto. 3." in blocchi[0]["items"]
    assert not _sintesi_documento(b"%PDF-", "Atto.pdf", 1, 10)[1]
    assert chiamate == [2, 3]


def test_collaboratori_lex_verifica_visibilita_e_gestione_del_fascicolo(monkeypatch):
    from flask import Flask, g
    from lex.http_collaboratori import collaboratori_http_payload
    from pct.condivisione import RuoloCondivisione

    cliente = Cliente(id="C1", tipo=TipoCliente.PERSONA_FISICA, nome="Mario", cognome="Rossi")
    fascicolo = Fascicolo(id="F1", numero="2026/1", titolo="Pratica Rossi", tipo=TipoFascicolo.CIVILE, id_cliente=cliente.id)
    accesso = SimpleNamespace(id_utente="U2", username="collab", nome_completo="Collaboratore sintetico",
                             ruolo=RuoloCondivisione.LETTURA, is_scaduto=False)
    permessi_gestore = set()
    condivisioni = SimpleNamespace(
        ha_accesso=lambda *_: False, collaboratori_di=lambda _: [accesso],
        ha_accesso_fascicolo=lambda utente, id_fascicolo, _: (utente, id_fascicolo) in permessi_gestore,
        collaboratori_fascicolo=lambda _: [accesso],
    )
    monkeypatch.setattr("web.helpers.get_clienti", lambda: SimpleNamespace(tutti=lambda **_: [cliente]))
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: SimpleNamespace(tutti=lambda **_: [fascicolo]))
    monkeypatch.setattr("web.helpers.get_utenti", lambda: SimpleNamespace(tutti=lambda **_: []))
    app = Flask(__name__)
    app.extensions["core_runtime"] = {"get_condivisioni": lambda: condivisioni}
    with app.test_request_context():
        g.utente_corrente = SimpleNamespace(id="U1", ha_permesso=lambda scope: scope == "clienti.leggi")
        cartella = collaboratori_http_payload("Mostrami i collaboratori del cliente Mario Rossi")
        blocchi = cartella["lex_unified_chat"]["renderer_blocks"]
        assert blocchi[0]["title"] == "Collaboratore sintetico"
        assert {"label": "Accesso", "value": "Lettura"} in blocchi[0]["fields"]
        assert blocchi[-1]["items"][0]["href"] == "/clienti/C1/collaboratori"
        domanda = "Mostrami i collaboratori del fascicolo Pratica Rossi"
        assert "può gestire" in collaboratori_http_payload(domanda)["answer"]
        permessi_gestore.add(("U1", "F1"))
        pratica = collaboratori_http_payload(domanda)
        assert pratica["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]["href"] == "/fascicoli/F1#collaboratori-fascicolo"

        condivisioni.collaboratori_fascicolo = lambda _: [
            SimpleNamespace(**{**vars(accesso), "id_utente": f"U{i}", "nome_completo": f"Collaboratore {i}"})
            for i in range(10)
        ]
        prima = collaboratori_http_payload(domanda)["lex_unified_chat"]["renderer_blocks"]
        assert [blocco["title"] for blocco in prima[:-1]] == [f"Collaboratore {i}" for i in range(8)]
        avanti = prima[-1]["items"][1]
        assert avanti["prompt"] == "Mostra i collaboratori del fascicolo ID F1 pagina 2"
        seconda = collaboratori_http_payload(avanti["prompt"])["lex_unified_chat"]["renderer_blocks"]
        assert [blocco["title"] for blocco in seconda[:-1]] == ["Collaboratore 8", "Collaboratore 9"]
        assert seconda[-1]["items"][1]["prompt"] == "Mostra i collaboratori del fascicolo ID F1 pagina 1"
        assert "disponibili in 2 pagine" in collaboratori_http_payload(domanda + " pagina 3")["answer"]


def test_indirizzi_italiani_ed_esteri_distinguono_cap_provincia_e_nazione():
    from lex.http_modifica_recapito import _prepara_indirizzo

    londra = _prepara_indirizzo("Via di Prova, 7, SW1A 1AA, Londra, Regno Unito")
    assert londra == {"via": "Via di Prova", "civico": "7", "cap": "SW1A 1AA",
                      "comune": "Londra", "provincia": "", "nazione": "Regno Unito"}
    assert _prepara_indirizzo("Via Prova, 7, , Dubai, Emirati Arabi Uniti")["cap"] == ""
    assert _prepara_indirizzo("Via di Prova, 7, 00100 Roma (rm)")["provincia"] == "RM"
    assert _prepara_indirizzo("Via di Prova, 7, 00100, Roma, Italia") is None


def test_modifica_recapito_lex_verifica_permesso_e_prepara_solo_il_campo(monkeypatch):
    from flask import Flask, g
    from urllib.parse import parse_qs, urlsplit
    from lex.http_modifica_recapito import modifica_recapito_http_payload
    from pct.condivisione import RuoloCondivisione

    cliente = Cliente(id="C1", tipo=TipoCliente.PERSONA_FISICA, nome="Mario", cognome="Rossi")
    cliente.recapiti.pec = "precedente@pec.example.test"
    monkeypatch.setattr("web.helpers.get_clienti", lambda: SimpleNamespace(tutti=lambda **_: [cliente]))
    permessi = set()
    app = Flask(__name__)
    app.extensions["core_runtime"] = {"cliente_accessibile": lambda id_cliente, ruolo: (id_cliente, ruolo) in permessi}
    domanda = "Imposta la PEC del cliente “Mario Rossi” a “nuova@pec.example.test”"
    with app.test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda scope: scope == "clienti.leggi")
        assert "non consente" in modifica_recapito_http_payload(domanda)["answer"]
        permessi.add(("C1", RuoloCondivisione.SCRITTURA))
        payload = modifica_recapito_http_payload(domanda)
        link = payload["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["href"]
        url = urlsplit(link)
        assert url.path == "/clienti/C1/modifica" and not url.query
        assert parse_qs(url.fragment.split("?", 1)[1]) == {
            "id_cliente": ["C1"], "campo": ["pec"], "valore": ["nuova@pec.example.test"],
        }
        assert cliente.recapiti.pec == "precedente@pec.example.test"
        assert "solo indirizzo" in modifica_recapito_http_payload(domanda.replace("nuova@pec.example.test", "recapito"))["answer"]


def test_modifica_recapito_lex_soggetto_collegato_richiede_scrittura_sul_cliente(monkeypatch):
    from flask import Flask, g
    from lex.http_modifica_recapito import modifica_recapito_http_payload
    from pct.condivisione import RuoloCondivisione
    from pct.soggetti import Soggetto, TipoSoggetto

    soggetto = Soggetto(id="S1", tipo=TipoSoggetto.PERSONA_FISICA, nome="Alba", cognome="Bianchi", id_cliente="C1")
    monkeypatch.setattr("web.helpers.get_soggetti", lambda: SimpleNamespace(tutti=lambda: [soggetto]))
    app = Flask(__name__)
    accesso = {RuoloCondivisione.LETTURA}
    app.extensions["core_runtime"] = {"cliente_accessibile": lambda id_cliente, ruolo: id_cliente == "C1" and ruolo in accesso}
    domanda = "Imposta il cellulare del soggetto Alba Bianchi a 3331234567"
    with app.test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda scope: scope == "clienti.leggi")
        assert "non consente" in modifica_recapito_http_payload(domanda)["answer"]
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda scope: scope in {"clienti.leggi", "clienti.scrivi"})
        assert "non consente" in modifica_recapito_http_payload(domanda)["answer"]
        accesso.add(RuoloCondivisione.SCRITTURA)
        payload = modifica_recapito_http_payload(domanda)
        link = payload["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["href"]
        assert link == "/soggetti/S1/modifica#lex-recapito?id_soggetto=S1&campo=cellulare&valore=3331234567"
        assert not soggetto.recapiti.cellulare


def test_modifica_recapito_lex_parte_richiede_fascicolo_e_ruolo_univoci(monkeypatch):
    from flask import Flask, g
    from lex.http_modifica_recapito import modifica_recapito_http_payload
    from pct.soggetti import RuoloSoggetto, Soggetto, TipoSoggetto

    controparte = Soggetto(id="S1", tipo=TipoSoggetto.PERSONA_FISICA, nome="Alba", cognome="Bianchi")
    testimone = Soggetto(id="S2", tipo=TipoSoggetto.PERSONA_FISICA, nome="Lucia", cognome="Verdi")
    ruolo = SimpleNamespace(ruolo=RuoloSoggetto.CONTROPARTE)
    collegamenti = [(ruolo, controparte), (SimpleNamespace(ruolo=RuoloSoggetto.TESTIMONE), testimone)]
    pratica = SimpleNamespace(id="F1", titolo="Pratica Roma", numero="2026/01", rg_completo="10/2026", id_cliente="")
    fascicoli = SimpleNamespace(tutti=lambda **_: [pratica], get=lambda fid: pratica if fid == "F1" else None)
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: fascicoli)
    monkeypatch.setattr("web.helpers.get_soggetti", lambda: SimpleNamespace(
        parti_fascicolo=lambda fid: collegamenti if fid == "F1" else [],
    ))

    app = Flask(__name__)
    domanda = "Imposta la PEC della controparte del fascicolo Pratica Roma a nuova@pec.example.test"
    with app.test_request_context():
        abilitazioni = {"clienti.leggi", "clienti.scrivi"}
        g.utente_corrente = SimpleNamespace(ha_permesso=abilitazioni.__contains__)
        assert "non consente di consultare" in modifica_recapito_http_payload(domanda)["answer"]
        abilitazioni.add("fascicoli.leggi")
        payload = modifica_recapito_http_payload(domanda)
        blocco = payload["lex_unified_chat"]["renderer_blocks"][0]
        assert blocco["subtitle"] == "Controparte · Pratica Roma"
        assert blocco["actions"][0]["href"].startswith("/soggetti/S1/modifica#")
        assert "un solo fascicolo visibile" in modifica_recapito_http_payload(
            domanda.replace("Pratica Roma", "Pratica Milano"), "F1",
        )["answer"]
        assert modifica_recapito_http_payload(domanda.replace(" Pratica Roma", ""), "F1")["lex_unified_chat"]
        nominativa = domanda.replace("controparte", "controparte «Lucia Verdi»")
        assert "Non ho trovato" in modifica_recapito_http_payload(nominativa)["answer"]
        collegamenti.append((ruolo, testimone))
        assert "Più soggetti" in modifica_recapito_http_payload(domanda)["answer"]
        for domanda_precisa in (nominativa, domanda.replace("controparte", "controparte (S2)")):
            payload = modifica_recapito_http_payload(domanda_precisa)
            blocco = payload["lex_unified_chat"]["renderer_blocks"][0]
            assert blocco["actions"][0]["href"].startswith("/soggetti/S2/modifica#")


def test_lex_prepara_archiviazione_e_riattivazione_cliente_senza_salvare(monkeypatch):
    from flask import Flask, g
    from lex.http_modifica_recapito import modifica_recapito_http_payload
    from pct.clienti import StatoCliente
    from pct.condivisione import RuoloCondivisione

    cliente = Cliente(id="C1", tipo=TipoCliente.PERSONA_FISICA, nome="Alba", cognome="Bianchi")
    monkeypatch.setattr("web.helpers.get_clienti", lambda: SimpleNamespace(tutti=lambda **_: [cliente]))
    permessi = set()
    app = Flask(__name__)
    app.extensions["core_runtime"] = {
        "cliente_accessibile": lambda id_cliente, ruolo: id_cliente == "C1" and ruolo in permessi,
    }
    domanda = "Archivia il cliente Alba Bianchi"
    with app.test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda scope: scope == "clienti.leggi")
        assert "non consente" in modifica_recapito_http_payload(domanda)["answer"]
        permessi.add(RuoloCondivisione.SCRITTURA)
        for azione, attuale, richiesto in (
            ("Archivia", StatoCliente.ATTIVO, StatoCliente.ARCHIVIATO),
            ("Riattiva", StatoCliente.ARCHIVIATO, StatoCliente.ATTIVO),
        ):
            cliente.stato = attuale
            domanda = f"{azione} il cliente Alba Bianchi"
            payload = modifica_recapito_http_payload(domanda)
            azione_modulo = payload["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]
            assert azione_modulo["href"] == f"/clienti/C1/modifica#lex-recapito?id_cliente=C1&campo=stato&valore={richiesto.value}"
            assert cliente.stato == attuale
            cliente.stato = richiesto
            assert "risulta già" in modifica_recapito_http_payload(domanda)["answer"]


def test_lex_archivio_fascicolo_disambigua_rg_con_ufficio_e_verifica_permesso(monkeypatch):
    from flask import Flask, g
    from lex.http_archivio_fascicolo import archivio_fascicolo_http_payload
    from pct.fascicoli import StatoFascicolo

    pratiche = [
        SimpleNamespace(
            id=citta, titolo=f"Pratica {citta}", numero=f"INT-{citta}", rg_completo="00314/2026",
            tribunale=f"Tribunale di {citta}", stato=StatoFascicolo.APERTO, id_cliente="",
        )
        for citta in ("Roma", "Milano")
    ]
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: SimpleNamespace(tutti=lambda **_: pratiche))
    permessi = {"fascicoli.leggi"}
    domanda = "Archivia il fascicolo RG 314/2026"
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=permessi.__contains__)
        assert "non consente" in archivio_fascicolo_http_payload(domanda)["answer"]
        permessi.add("fascicoli.archivia")
        assert "Più fascicoli" in archivio_fascicolo_http_payload(domanda)["answer"]
        assert "tutti gli estremi" in archivio_fascicolo_http_payload(
            domanda + " presso il Tribunale di Firenze",
        )["answer"]
        specifica = domanda + " presso il Tribunale di Milano"
        payload = archivio_fascicolo_http_payload(specifica)
        card = payload["lex_unified_chat"]["renderer_blocks"][0]
        assert card["actions"] == [{"label": "Vai a Archivia con ZIP", "href": "/fascicoli/Milano#gestione"}]
        assert pratiche[1].stato == StatoFascicolo.APERTO
        pratiche[1].stato = StatoFascicolo.ARCHIVIATO
        assert "già archiviato" in archivio_fascicolo_http_payload(specifica)["answer"]
        ripristino = archivio_fascicolo_http_payload(specifica.replace("Archivia", "Ripristina"))
        assert ripristino["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["label"] == "Vai a Ripristina"


def test_lex_propone_sospensione_e_ripresa_solo_da_stati_compatibili(monkeypatch):
    from flask import Flask, g
    from lex.http_archivio_fascicolo import archivio_fascicolo_http_payload
    from pct.fascicoli import StatoFascicolo

    pratica = SimpleNamespace(
        id="F1", titolo="Pratica Roma", numero="2026/01", rg_completo="10/2026",
        tribunale="Tribunale di Roma", stato=StatoFascicolo.APERTO, id_cliente="",
    )
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: SimpleNamespace(tutti=lambda **_: [pratica]))
    permessi = {"fascicoli.leggi", "fascicoli.archivia"}
    sospendi = "Sospendi il fascicolo Pratica Roma"
    riprendi = "Riprendi il fascicolo Pratica Roma"
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=permessi.__contains__)
        assert "non consente questa modifica" in archivio_fascicolo_http_payload(sospendi)["answer"]
        permessi.add("fascicoli.scrivi")
        for domanda, attuale, richiesto in (
            (sospendi, StatoFascicolo.APERTO, StatoFascicolo.SOSPESO),
            (riprendi, StatoFascicolo.SOSPESO, StatoFascicolo.IN_CORSO),
        ):
            pratica.stato = attuale
            payload = archivio_fascicolo_http_payload(domanda)
            azione = payload["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]
            assert azione["href"] == f"/fascicoli/F1#gestione?id=F1&stato_attuale={attuale.value}&stato={richiesto.value}"
            assert pratica.stato == attuale
        pratica.stato = StatoFascicolo.ARCHIVIATO
        assert "stato attuale" in archivio_fascicolo_http_payload(sospendi)["answer"]
        assert "stato attuale" in archivio_fascicolo_http_payload(riprendi)["answer"]


def test_lex_prepara_definizione_con_esito_e_motivo_nel_fascicolo_esatto(monkeypatch):
    from urllib.parse import parse_qs, urlsplit

    from flask import Flask, g
    from lex.http_archivio_fascicolo import archivio_fascicolo_http_payload
    from pct.fascicoli import StatoFascicolo

    pratica = SimpleNamespace(
        id="F1", titolo="Pratica Roma", numero="2026/01", rg_completo="10/2026",
        tribunale="Tribunale di Roma", stato=StatoFascicolo.APERTO, id_cliente="",
    )
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: SimpleNamespace(tutti=lambda **_: [pratica]))
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso={"fascicoli.leggi", "fascicoli.scrivi"}.__contains__)
        richiesta = "Definisci il fascicolo Pratica Roma"
        assert "esito finale tra virgolette" in archivio_fascicolo_http_payload(richiesta)["answer"]
        richiesta += ' con esito «Accordo raggiunto» motivo "Conciliazione" note “Verbale acquisito”'
        risposta = archivio_fascicolo_http_payload(richiesta)
        azione = risposta["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]
        link = urlsplit(azione["href"])
        assert link.path == "/fascicoli/F1"
        assert parse_qs(link.fragment.split("?", 1)[1]) == {
            "id": ["F1"], "stato_attuale": ["APERTO"], "esito_finale": ["Accordo raggiunto"],
            "motivo": ["Conciliazione"], "note": ["Verbale acquisito"],
        }
        assert pratica.stato == StatoFascicolo.APERTO
        pratica.stato = StatoFascicolo.ARCHIVIATO
        assert "già archiviato" in archivio_fascicolo_http_payload(richiesta)["answer"]


def test_lex_legge_definizione_e_inventario_senza_esporre_percorso_zip(monkeypatch):
    from flask import Flask, g
    from lex.http_profilo_fascicolo import profilo_fascicolo_http_payload
    from pct.fascicoli import DatiArchivio

    pratica = Fascicolo(
        id="F1", titolo="Pratica Roma", tipo=TipoFascicolo.CIVILE, numero="2026/01",
        numero_rg="10", anno_rg=2026, tribunale="Tribunale di Roma", stato=StatoFascicolo.DEFINITO,
        archivio=DatiArchivio(
            data_archiviazione="2026-12-01", esito_finale="Accordo", motivo="Conciliazione", note_archivio="Verbale acquisito",
            percorso_zip="/archivio/studio/pratica.zip",
        ),
    )
    file = [{"nome": "documenti/verbale.pdf", "dimensione": 250}]
    letture = []
    def contenuto(fid):
        letture.append(fid)
        return file

    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: SimpleNamespace(
        get=lambda fid: pratica if fid == "F1" else None, tutti=lambda **_: [pratica], contenuto_archivio=contenuto,
    ))
    with Flask(__name__).test_request_context():
        domanda = "Mostrami il contenuto dello ZIP del fascicolo"
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda _: False)
        assert "non consente" in profilo_fascicolo_http_payload(domanda, "F1")["answer"]
        assert not letture
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda scope: scope == "fascicoli.leggi")
        risposta = profilo_fascicolo_http_payload(domanda, "F1")
        scheda, inventario, fonti = risposta["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "Esito finale", "value": "Accordo"} in scheda["fields"]
        assert inventario["fields"] == [{"label": "documenti/verbale.pdf", "value": "250 byte"}]
        assert fonti["items"][-1]["href"] == "/fascicoli/F1/archivio/scarica"
        assert "/archivio/studio/pratica.zip" not in str(risposta)
        file.extend({"nome": f"documenti/voce-{n}.pdf", "dimensione": n} for n in range(1, 41))
        risposta = profilo_fascicolo_http_payload(domanda, "F1")
        fonti = risposta["lex_unified_chat"]["renderer_blocks"][-1]
        comando = next(voce["prompt"] for voce in fonti["items"] if voce["label"] == "Pagina successiva")
        assert "documenti/voce-40.pdf" not in str(risposta)
        seconda = profilo_fascicolo_http_payload(comando)
        assert "documenti/voce-40.pdf" in str(seconda)
        assert "documenti/voce-39.pdf" not in str(seconda)
        assert "2 di 2" in str(seconda)
        file.clear()
        risposta = profilo_fascicolo_http_payload(domanda, "F1")
        assert "Scarica ZIP fascicolo" not in str(risposta)
        assert "Non disponibile" in str(risposta)


def test_lex_file_nello_zip_richiede_percorso_quando_il_nome_e_ambiguo(monkeypatch):
    from flask import Flask, g
    from lex.http_profilo_fascicolo import profilo_fascicolo_http_payload
    from pct.fascicoli import DatiArchivio

    pratica = Fascicolo(
        id="F1", titolo="Pratica Roma", tipo=TipoFascicolo.CIVILE, numero="2026/01",
        archivio=DatiArchivio(data_archiviazione="2026-12-01", percorso_zip="/archivio/studio/pratica.zip"),
    )
    voci = [
        {"nome": nome, "dimensione": 250}
        for nome in ("documenti/Verbale #1.pdf", "atti/Verbale #1.pdf", "../fuori.pdf")
    ]
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: SimpleNamespace(
        get=lambda fid: pratica if fid == "F1" else None, contenuto_archivio=lambda _: voci,
    ))
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda scope: scope == "fascicoli.leggi")
        domanda = "Scarica il file «Verbale #1.pdf» dallo ZIP del fascicolo"
        ambigua = profilo_fascicolo_http_payload(domanda, "F1")
        assert "Più file corrispondono" in ambigua["answer"]
        assert "/archivio/file/" not in str(ambigua)
        precisa = profilo_fascicolo_http_payload(domanda.replace("«Verbale", "«atti/Verbale"), "F1")
        azione = precisa["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]
        assert azione["href"] == "/fascicoli/F1/archivio/file/atti/Verbale%20%231.pdf"
        anomala = profilo_fascicolo_http_payload(domanda.replace("Verbale #1.pdf", "../fuori.pdf"), "F1")
        assert "Non ho trovato" in anomala["answer"]


def test_lex_note_operative_risolve_ufficio_e_usa_la_nota_del_profilo(monkeypatch):
    from flask import Flask, g
    from lex.http_profilo_fascicolo import profilo_fascicolo_http_payload

    pratiche = [
        Fascicolo(
            id=citta, titolo=f"Pratica {citta}", numero=f"INT-{citta}", tipo=TipoFascicolo.CIVILE,
            numero_rg="10", anno_rg=2026, tribunale=f"Tribunale di {citta}", note=note,
            note_riservate="Nota di accesso riservato",
        )
        for citta, note in (("Milano", "Attesa ricevuta del 2026-12-01"), ("Roma", ""))
    ]
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: SimpleNamespace(tutti=lambda **_: pratiche))
    domanda = "Leggimi le annotazioni operative del fascicolo RG 10/2026"
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda scope: scope == "fascicoli.leggi")
        assert "Più fascicoli" in profilo_fascicolo_http_payload(domanda)["answer"]
        risposta = profilo_fascicolo_http_payload(domanda + " presso il Tribunale di Milano")
        scheda, fonte = risposta["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "Note operative", "value": "Attesa ricevuta del 01/12/2026"} in scheda["fields"]
        assert fonte["items"][0]["href"] == "/fascicoli/Milano#profilo"
        assert "Nota di accesso riservato" not in str(risposta)
        assert "non contiene note operative" in profilo_fascicolo_http_payload(
            domanda + " presso il Tribunale di Roma",
        )["answer"]


def test_lex_modifica_note_fascicolo_prepara_testo_e_revisione_del_record_visibile(monkeypatch):
    from urllib.parse import parse_qs, urlsplit

    from flask import Flask, g
    from lex.http_modifica_note_fascicolo import modifica_note_fascicolo_http_payload

    pratica = Fascicolo(
        id="F1", titolo="Pratica Roma", tipo=TipoFascicolo.CIVILE, numero="2026/01",
        numero_rg="10", anno_rg=2026, tribunale="Tribunale di Roma", note="Nota precedente",
    )
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: SimpleNamespace(tutti=lambda **_: [pratica]))
    domanda = "Sostituisci le note operative del fascicolo RG 10/2026 presso il Tribunale di Roma con «Nuova nota»"
    permessi = {"fascicoli.leggi"}
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=permessi.__contains__)
        assert "non consente" in modifica_note_fascicolo_http_payload(domanda)["answer"]
        permessi.add("fascicoli.scrivi")
        risposta = modifica_note_fascicolo_http_payload(domanda)
        azione = risposta["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]
        link = urlsplit(azione["href"])
        assert link.path == "/fascicoli/F1/modifica" and not link.query
        parametri = parse_qs(link.fragment.split("?", 1)[1], keep_blank_values=True)
        assert parametri == {"id": ["F1"], "note": ["Nuova nota"], "revisione": [pratica.revisione_modifica]}
        assert pratica.note == "Nota precedente"
        assert "un solo fascicolo" in modifica_note_fascicolo_http_payload(
            domanda.replace("Tribunale di Roma", "Tribunale di Milano"),
        )["answer"]
        aggiungi = "Aggiungi «Nuova nota» alle note operative del fascicolo RG 10/2026 presso il Tribunale di Roma"
        risposta = modifica_note_fascicolo_http_payload(aggiungi)
        blocco = risposta["lex_unified_chat"]["renderer_blocks"][0]
        assert blocco["fields"][0] == {"label": "Testo da aggiungere", "value": "Nuova nota"}
        frammento = urlsplit(blocco["actions"][0]["href"]).fragment.split("?", 1)[1]
        assert parse_qs(frammento)["operazione"] == ["aggiungi"]
        assert pratica.note == "Nota precedente"


def test_lex_propone_scollegamento_del_solo_ruolo_indicato(monkeypatch, tmp_path):
    from urllib.parse import parse_qs, urlsplit

    from flask import Flask, g
    from lex.http_soggetti_parti import soggetti_parti_http_payload
    from pct.soggetti import ParteProcessuale, RuoloSoggetto, Soggetto, TipoSoggetto
    from web.services.deposito_participant_correction import party_link_revision

    soggetto = Soggetto(id="S1", tipo=TipoSoggetto.PERSONA_FISICA, nome="Alba", cognome="Bianchi")
    testimone = ParteProcessuale(id_soggetto="S1", ruolo=RuoloSoggetto.TESTIMONE)
    altro = ParteProcessuale(id_soggetto="S1", ruolo=RuoloSoggetto.ALTRO)
    pratica = SimpleNamespace(id="F1", titolo="Pratica Roma", numero="10", rg_completo="", id_cliente="")
    collegamenti = [(testimone, soggetto), (altro, soggetto)]
    monkeypatch.setattr("web.helpers.get_soggetti", lambda: SimpleNamespace(get=lambda _: soggetto, parti_fascicolo=lambda _: collegamenti))
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: SimpleNamespace(get=lambda _: pratica, tutti=lambda **_: [pratica]))
    domanda = "Scollega il soggetto «Alba Bianchi» come testimone dal fascicolo Pratica Roma"
    monkeypatch.setattr("lex.http_soggetti_parti.percorso_conferma", lambda _, nonce: tmp_path / nonce)
    monkeypatch.setattr("lex.conferme_operazioni.percorso_conferma", lambda _, nonce: tmp_path / nonce)
    with Flask(__name__).test_request_context():
        permessi = {"clienti.leggi", "fascicoli.leggi"}
        g.utente_corrente = SimpleNamespace(id="U1", ha_permesso=permessi.__contains__)
        assert "non consente" in soggetti_parti_http_payload(domanda)["answer"]
        permessi.add("fascicoli.scrivi")
        risposta = soggetti_parti_http_payload(domanda)
        link = risposta["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["href"]
        fragment = parse_qs(urlsplit(link).fragment.split("?", 1)[1])
        assert fragment["parte"] == [testimone.id]
        assert fragment["revisione"] == [party_link_revision(testimone, soggetto)]
        conferma = risposta["lex_unified_chat"]["renderer_blocks"][0]["actions"][1]
        assert conferma["requires_confirmation"]
        testimone.note = "Modificato dopo la proposta"
        assert "Il collegamento è cambiato" in soggetti_parti_http_payload(conferma["prompt"])["answer"]
        assert len(collegamenti) == 2


def test_lex_fascicoli_soggetto_legge_tutti_i_ruoli_solo_nelle_pratiche_visibili(monkeypatch):
    from flask import Flask, g
    from lex.http_soggetti_parti import soggetti_parti_http_payload
    from pct.soggetti import ParteProcessuale, RuoloSoggetto, Soggetto, TipoSoggetto

    soggetto = Soggetto(id="S1", tipo=TipoSoggetto.PERSONA_FISICA, nome="Alba", cognome="Bianchi")
    visibile = Fascicolo(
        id="F1", titolo="Pratica Roma", tipo=TipoFascicolo.CIVILE, numero="2026/01",
        numero_rg="10", anno_rg=2026, tribunale="Tribunale di Roma", stato=StatoFascicolo.ARCHIVIATO,
    )
    nascosto = Fascicolo(id="F2", titolo="Pratica riservata", numero="2026/02", tipo=TipoFascicolo.CIVILE, id_cliente="C2")
    ruoli = [(ParteProcessuale(id_soggetto="S1", ruolo=ruolo), soggetto) for ruolo in (
        RuoloSoggetto.TESTIMONE, RuoloSoggetto.ALTRO,
    )]
    letture = []

    def parti(fid):
        letture.append(fid)
        return ruoli

    monkeypatch.setattr("web.helpers.get_soggetti", lambda: SimpleNamespace(
        tutti=lambda: [soggetto], fascicoli_con_soggetto=lambda _: ["F1", "F2"], parti_fascicolo=parti,
    ))
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: SimpleNamespace(get={"F1": visibile, "F2": nascosto}.get))
    monkeypatch.setattr("web.services.clienti_visibilita.cliente_visibile", lambda cid: cid != "C2")
    with Flask(__name__).test_request_context():
        permessi = {"clienti.leggi"}
        g.utente_corrente = SimpleNamespace(ha_permesso=permessi.__contains__)
        domanda = "In quali fascicoli compare il soggetto «Alba Bianchi»?"
        assert "non consente" in soggetti_parti_http_payload(domanda)["answer"]
        permessi.add("fascicoli.leggi")
        risposta = soggetti_parti_http_payload(domanda)
        scheda, fonte = risposta["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "Ruoli", "value": "Testimone, Altro"} in scheda["fields"]
        assert {"label": "Stato", "value": "Archiviato"} in scheda["fields"]
        assert scheda["url"] == "/fascicoli/F1#soggetti"
        assert fonte["items"][0]["href"] == "/soggetti/S1"
        assert "Pratica riservata" not in str(risposta)
        assert letture == ["F1"]


def test_lex_parti_filtrate_per_ruolo_e_controparte_legacy(monkeypatch):
    from flask import Flask, g
    from lex.http_soggetti_parti import soggetti_parti_http_payload
    from pct.soggetti import ParteProcessuale, RuoloSoggetto, Soggetto, TipoSoggetto

    pratica = Fascicolo(
        id="F1", titolo="Pratica Roma", tipo=TipoFascicolo.CIVILE, numero="2026/01",
        controparte="Alfa S.p.A.",
    )
    testimone = Soggetto(id="S1", tipo=TipoSoggetto.PERSONA_FISICA, nome="Alba", cognome="Bianchi")
    ctu = Soggetto(id="S2", tipo=TipoSoggetto.PERSONA_FISICA, nome="Paolo", cognome="Verdi", id_cliente="C2")
    collegamenti = [
        (ParteProcessuale(id_soggetto="S1", ruolo=RuoloSoggetto.TESTIMONE), testimone),
        (ParteProcessuale(id_soggetto="S2", ruolo=RuoloSoggetto.PERITO_CTU), ctu),
    ]
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: SimpleNamespace(get=lambda _: pratica))
    monkeypatch.setattr("web.helpers.get_soggetti", lambda: SimpleNamespace(parti_fascicolo=lambda _: collegamenti))
    monkeypatch.setattr("web.services.clienti_visibilita.cliente_visibile", lambda cid: cid != "C2")
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso={"clienti.leggi", "fascicoli.leggi"}.__contains__)
        risposta = soggetti_parti_http_payload("Mostrami i testimoni del fascicolo", "F1")
        scheda, fonte = risposta["lex_unified_chat"]["renderer_blocks"]
        assert scheda["url"] == "/soggetti/S1"
        assert fonte["items"][0]["href"] == "/fascicoli/F1"
        assert "Alfa" not in str(risposta) and ctu.nome_completo not in str(risposta)
        risposta = soggetti_parti_http_payload("Chi è il CTU del fascicolo?", "F1")
        assert "Nessun soggetto visibile" in risposta["answer"] and ctu.nome_completo not in str(risposta)
        risposta = soggetti_parti_http_payload("Qual è la controparte del fascicolo?", "F1")
        assert risposta["lex_unified_chat"]["renderer_blocks"][0]["title"] == "Alfa S.p.A."


def test_lex_incarichi_distinguono_profilo_fascicolo_e_soggetto_collegato(monkeypatch):
    from flask import Flask, g
    from lex.http_soggetti_parti import soggetti_parti_http_payload
    from pct.soggetti import ParteProcessuale, RuoloSoggetto, Soggetto, TipoSoggetto

    pratica = Fascicolo(
        id="F1", titolo="Pratica Roma", tipo=TipoFascicolo.CIVILE, numero="2026/01",
        giudice="Giudice Verdi", cancelliere="Anna Riva", ctu="Altra indicazione CTU",
    )
    perito = Soggetto(id="S1", tipo=TipoSoggetto.PERSONA_FISICA, nome="Alba", cognome="Bianchi")
    collegamento = ParteProcessuale(id_soggetto="S1", ruolo=RuoloSoggetto.PERITO_CTU)
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: SimpleNamespace(get=lambda _: pratica))
    monkeypatch.setattr("web.helpers.get_soggetti", lambda: SimpleNamespace(
        parti_fascicolo=lambda _: [(collegamento, perito)],
    ))
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso={"clienti.leggi", "fascicoli.leggi"}.__contains__)
        domanda = "Chi è il CTU del fascicolo?"
        risultato = soggetti_parti_http_payload(domanda, "F1")
        scheda, profilo, _ = risultato["lex_unified_chat"]["renderer_blocks"]
        assert scheda["url"] == "/soggetti/S1"
        assert profilo["title"] == "Altra indicazione CTU"
        assert profilo["url"] == "/fascicoli/F1#profilo"
        pratica.ctu = perito.nome_completo
        risultato = soggetti_parti_http_payload(domanda, "F1")
        assert len(risultato["lex_unified_chat"]["renderer_blocks"]) == 2
        for nome, atteso in (("giudice", "Giudice Verdi"), ("cancelliere", "Anna Riva")):
            risultato = soggetti_parti_http_payload(f"Chi è il {nome} del fascicolo?", "F1")
            assert risultato["lex_unified_chat"]["renderer_blocks"][0]["title"] == atteso


def test_lex_incarichi_ctu_legge_registro_e_date_dopo_verifica_accesso(tmp_path, monkeypatch):
    from flask import Flask, g
    from lex.http_incarichi_ctu import incarichi_ctu_http_payload
    from pct.ctu import GestioneCtu

    pratica = Fascicolo(
        id="F1", titolo="Pratica Roma", tipo=TipoFascicolo.CIVILE, numero="2026/01",
        numero_rg="10", anno_rg=2026, tribunale="Tribunale di Roma",
    )
    registro = GestioneCtu(str(tmp_path / "ctu.json"))
    incarico = registro.nuovo(fascicolo_id="F1", nome_ctu="Ing. Verdi", termine_deposito="2026-12-29")
    registro.aggiungi_ctp(incarico.id, nome="Dott. Neri", parte="Parte attrice")
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: SimpleNamespace(get=lambda fid: pratica if fid == "F1" else None))
    letture = []

    def carica():
        letture.append(True)
        return registro

    app = Flask(__name__)
    app.extensions["core_runtime"] = {"get_ctu": carica}
    with app.test_request_context():
        domanda = "Mostrami l'incarico CTU del fascicolo"
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda _: False)
        assert not letture
        assert "non consente" in incarichi_ctu_http_payload(domanda.replace("l'incarico", "l’incarico"), "F1")["answer"]
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda scope: scope == "fascicoli.leggi")
        risposta = incarichi_ctu_http_payload(domanda, "F1")
        scheda, fonte = risposta["lex_unified_chat"]["renderer_blocks"]
        assert scheda["title"] == "Ing. Verdi"
        assert {"label": "Consulente di parte", "value": "Dott. Neri · Parte attrice"} in scheda["fields"]
        assert any(campo["value"] == "29/12/2026" for campo in scheda["fields"])
        assert fonte["items"][0]["href"] == "/fascicoli/F1#ctu"
        assert letture == [True]


def test_lex_nuovo_incarico_ctu_precompila_date_esplicite_senza_scrivere(monkeypatch):
    from urllib.parse import parse_qs, urlsplit

    from flask import Flask, g
    from lex.http_incarichi_ctu import incarichi_ctu_http_payload

    pratica = Fascicolo(
        id="F1", titolo="Pratica Roma", tipo=TipoFascicolo.CIVILE, numero="2026/01",
        numero_rg="10", anno_rg=2026, tribunale="Tribunale di Roma",
    )
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: SimpleNamespace(tutti=lambda **_: [pratica]))
    app = Flask(__name__)
    app.extensions["core_runtime"] = {"get_ctu": lambda: pytest.fail("La bozza non deve aprire o scrivere nel registro CTU")}
    domanda = "Prepara un incarico CTU per «Ing. Verdi» nel fascicolo Pratica Roma con nomina 1/12/2026 deposito 2026-12-29"
    with app.test_request_context():
        abilitazioni = {"fascicoli.leggi"}
        g.utente_corrente = SimpleNamespace(ha_permesso=abilitazioni.__contains__)
        assert "non consente" in incarichi_ctu_http_payload(domanda)["answer"]
        abilitazioni.add("fascicoli.scrivi")
        assert "una sola data valida" in incarichi_ctu_http_payload(domanda.replace("1/12/2026", "31/11/2026"))["answer"]
        risultato = incarichi_ctu_http_payload(domanda)
        link = urlsplit(risultato["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["href"])
        assert link.path == "/fascicoli/F1"
        assert parse_qs(link.fragment.split("?", 1)[1]) == {
            "fascicolo": ["F1"], "nomeCtu": ["Ing. Verdi"],
            "dataNomina": ["2026-12-01"], "termineDeposito": ["2026-12-29"],
        }


def test_lex_scadenze_ctu_richiedono_un_incarico_univoco_e_usano_proposte_native(tmp_path, monkeypatch):
    from flask import Flask, g
    from lex.http_incarichi_ctu import incarichi_ctu_http_payload
    from pct.ctu import GestioneCtu

    pratica = Fascicolo(
        id="F1", titolo="Pratica Roma", tipo=TipoFascicolo.CIVILE, numero="2026/01",
        numero_rg="10", anno_rg=2026, tribunale="Tribunale di Roma",
    )
    registro = GestioneCtu(str(tmp_path / "ctu.json"))
    incarico = registro.nuovo(
        fascicolo_id="F1", nome_ctu="Ing. Verdi", termine_osservazioni="2026-12-22",
        termine_deposito="2026-12-29",
    )
    registro.nuovo(fascicolo_id="F1", nome_ctu="Ing. Bianchi")
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: SimpleNamespace(get=lambda fid: pratica if fid == "F1" else None))
    app = Flask(__name__)
    app.extensions["core_runtime"] = {"get_ctu": lambda: registro}
    domanda = "Proponi le scadenze in bozza del CTU del fascicolo"
    with app.test_request_context():
        abilitazioni = {"fascicoli.leggi"}
        g.utente_corrente = SimpleNamespace(ha_permesso=abilitazioni.__contains__)
        assert "non consente" in incarichi_ctu_http_payload(domanda, "F1")["answer"]
        abilitazioni.add("fascicoli.scrivi")
        assert "Più incarichi" in incarichi_ctu_http_payload(domanda, "F1")["answer"]
        risposta = incarichi_ctu_http_payload(domanda.replace("CTU del", "CTU «Ing. Verdi» del"), "F1")
        scheda = risposta["lex_unified_chat"]["renderer_blocks"][0]
        assert [campo["value"] for campo in scheda["fields"]] == ["22/12/2026", "29/12/2026"]
        assert scheda["actions"][0]["href"] == f"/fascicoli/F1#ctu?fascicolo=F1&incarico={incarico.id}"
        assert "non risultano date" in incarichi_ctu_http_payload(domanda.replace("CTU del", "CTU «Ing. Bianchi» del"), "F1")["answer"]


def test_lex_propone_ctp_solo_per_incarico_univoco_e_non_duplica_proposta(tmp_path, monkeypatch):
    from urllib.parse import parse_qs, urlsplit

    from flask import Flask, g
    from lex.http_incarichi_ctu import incarichi_ctu_http_payload
    from pct.ctu import GestioneCtu

    pratica = Fascicolo(id="F1", titolo="Pratica Roma", tipo=TipoFascicolo.CIVILE, numero="2026/01")
    registro = GestioneCtu(str(tmp_path / "ctu.json"))
    incarico = registro.nuovo(fascicolo_id="F1", nome_ctu="Ing. Verdi")
    registro.nuovo(fascicolo_id="F1", nome_ctu="Ing. Bianchi")
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: SimpleNamespace(get=lambda fid: pratica if fid == "F1" else None))
    app = Flask(__name__)
    app.extensions["core_runtime"] = {"get_ctu": lambda: registro}
    domanda = "Aggiungi il CTP «Dott. Rossi» per la parte «Convenuta» all’incarico CTU del fascicolo"
    with app.test_request_context():
        abilitazioni = {"fascicoli.leggi"}
        g.utente_corrente = SimpleNamespace(ha_permesso=abilitazioni.__contains__)
        assert "non consente" in incarichi_ctu_http_payload(domanda, "F1")["answer"]
        abilitazioni.add("fascicoli.scrivi")
        assert "Più incarichi" in incarichi_ctu_http_payload(domanda, "F1")["answer"]
        precisa = domanda.replace("CTU del", "CTU «Ing. Verdi» del")
        esito = incarichi_ctu_http_payload(precisa, "F1")
        link = esito["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["href"]
        dati = parse_qs(urlsplit(link).fragment.split("?", 1)[1])
        assert dati["incarico"] == [incarico.id] and dati["nome"] == ["Dott. Rossi"]
        assert not registro.get(incarico.id).consulenti_parte
        registro.aggiungi_ctp(incarico.id, nome="Dott. Rossi", parte="Convenuta")
        assert "già registrato" in incarichi_ctu_http_payload(precisa, "F1")["answer"]


def test_lex_operazioni_peritali_legge_solo_incarico_selezionato(tmp_path, monkeypatch):
    from flask import Flask, g
    from lex.http_incarichi_ctu import incarichi_ctu_http_payload
    from pct.ctu import GestioneCtu

    pratica = Fascicolo(id="F1", titolo="Pratica Roma", tipo=TipoFascicolo.CIVILE, numero="2026/01")
    registro = GestioneCtu(str(tmp_path / "ctu.json"))
    incarico = registro.nuovo(fascicolo_id="F1", nome_ctu="Ing. Verdi")
    altro = registro.nuovo(fascicolo_id="F1", nome_ctu="Ing. Bianchi")
    registro.aggiungi_operazione(incarico.id, {
        "data": "2026-12-03", "ora": "10:30", "tipo": "sopralluogo",
        "descrizione": "Verifica accessi", "minuti": 95, "presenza_giudice": True,
    })
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: SimpleNamespace(get=lambda fid: pratica if fid == "F1" else None))
    app = Flask(__name__)
    app.extensions["core_runtime"] = {"get_ctu": lambda: registro}
    with app.test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso={"fascicoli.leggi"}.__contains__)
        domanda = "Mostrami le operazioni peritali del CTU «Ing. Verdi» del fascicolo"
        risposta = incarichi_ctu_http_payload(domanda, "F1")
        scheda = risposta["lex_unified_chat"]["renderer_blocks"][0]
        assert scheda["fields"] == [{
            "label": "03/12/2026 10:30 · Sopralluogo",
            "value": "Verifica accessi · 95 min · Alla presenza del giudice",
        }]
        assert scheda["actions"][0]["href"] == f"/fascicoli/F1#ctu?fascicolo=F1&incarico={incarico.id}&gestione=1"
        assert altro.nome_ctu not in str(risposta)
        tutte = incarichi_ctu_http_payload("Mostrami le operazioni peritali del fascicolo", "F1")
        blocchi = {scheda["title"]: scheda for scheda in tutte["lex_unified_chat"]["renderer_blocks"]}
        assert set(blocchi) == {incarico.nome_ctu, altro.nome_ctu}
        assert {"label": "Operazioni", "value": "Nessuna registrata"} in blocchi[altro.nome_ctu]["fields"]


def test_lex_prepara_operazione_peritale_con_dati_espliciti(tmp_path, monkeypatch):
    from urllib.parse import parse_qs, urlsplit

    from flask import Flask, g
    from lex.http_incarichi_ctu import incarichi_ctu_http_payload
    from pct.ctu import GestioneCtu

    pratica = Fascicolo(id="F1", titolo="Pratica Roma", tipo=TipoFascicolo.CIVILE, numero="2026/01")
    registro = GestioneCtu(str(tmp_path / "ctu.json"))
    incarico = registro.nuovo(fascicolo_id="F1", nome_ctu="Ing. Verdi")
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: SimpleNamespace(get=lambda fid: pratica if fid == "F1" else None))
    app = Flask(__name__)
    app.extensions["core_runtime"] = {"get_ctu": lambda: registro}
    domanda = (
        "Registra un sopralluogo il 5/12/2026 alle 9:15 durata 95 minuti luogo «Via nuova» "
        "descrizione «Verifica guidata Lex» alla presenza del giudice nell’incarico CTU «Ing. Verdi» del fascicolo"
    )
    with app.test_request_context():
        abilitazioni = {"fascicoli.leggi"}
        g.utente_corrente = SimpleNamespace(ha_permesso=abilitazioni.__contains__)
        assert "non consente" in incarichi_ctu_http_payload(domanda, "F1")["answer"]
        abilitazioni.add("fascicoli.scrivi")
        esito = incarichi_ctu_http_payload(domanda, "F1")
        link = esito["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["href"]
        dati = parse_qs(urlsplit(link).fragment.split("?", 1)[1])
        assert dati == {
            "fascicolo": ["F1"], "incarico": [incarico.id], "gestione": ["1"], "operazione": ["1"],
            "tipo": ["sopralluogo"], "luogo": ["Via nuova"], "descrizione": ["Verifica guidata Lex"],
            "data": ["2026-12-05"], "ora": ["09:15"], "ore": ["1"], "minuti": ["35"], "presenza_giudice": ["1"],
        }
        assert not registro.get(incarico.id).operazioni
        assert "data e" in incarichi_ctu_http_payload(domanda.replace("9:15", "25:15"), "F1")["answer"]


def test_lex_liquidazione_ctu_riporta_i_valori_registrati_per_incarico(tmp_path, monkeypatch):
    from flask import Flask, g
    from lex.http_incarichi_ctu import incarichi_ctu_http_payload
    from pct.ctu import GestioneCtu

    pratica = Fascicolo(
        id="F1", titolo="Pratica Roma", tipo=TipoFascicolo.CIVILE, numero="2026/01",
        tribunale="Tribunale di Roma",
    )
    registro = GestioneCtu(str(tmp_path / "ctu.json"))
    incarico = registro.nuovo(fascicolo_id="F1", nome_ctu="Ing. Verdi")
    registro.aggiorna(
        incarico.id, stato="LIQUIDAZIONE", importo_liquidato="1275,50",
        data_comunicazione_decreto="2026-12-02", data_deposito_relazione="2026-12-01",
    )
    registro.nuovo(fascicolo_id="F1", nome_ctu="Ing. Bianchi")
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: SimpleNamespace(get=lambda fid: pratica if fid == "F1" else None))
    app = Flask(__name__)
    app.extensions["core_runtime"] = {"get_ctu": lambda: registro}
    domanda = "Mostrami la liquidazione del CTU «Ing. Verdi» del fascicolo"
    with app.test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso={"fascicoli.leggi"}.__contains__)
        risultato = incarichi_ctu_http_payload(domanda, "F1")
        scheda = risultato["lex_unified_chat"]["renderer_blocks"][0]
        campi = {riga["label"]: riga["value"] for riga in scheda["fields"]}
        assert campi["Importo liquidato (€)"] == "1275,50"
        assert campi["Comunicazione del decreto"] == "02/12/2026"
        assert campi["Stato dell’incarico"] == "Liquidazione"
        assert scheda["actions"][0]["href"] == f"/fascicoli/F1#ctu?fascicolo=F1&incarico={incarico.id}&gestione=1"
        assert "Ing. Bianchi" not in str(risultato)
        non_liquidato = incarichi_ctu_http_payload(domanda.replace("Verdi", "Bianchi"), "F1")
        assert "Non registrato" in str(non_liquidato)


def test_lex_modifica_liquidazione_ctu_prepara_importo_e_data_senza_scrivere(tmp_path, monkeypatch):
    from urllib.parse import parse_qs, urlsplit

    from flask import Flask, g
    from lex.http_incarichi_ctu import incarichi_ctu_http_payload
    from pct.ctu import GestioneCtu

    pratica = Fascicolo(id="F1", titolo="Pratica Roma", tipo=TipoFascicolo.CIVILE, numero="2026/01")
    registro = GestioneCtu(str(tmp_path / "ctu.json"))
    incarico = registro.nuovo(fascicolo_id="F1", nome_ctu="Ing. Verdi", importo_liquidato="1275,50")
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: SimpleNamespace(tutti=lambda **_: [pratica]))
    app = Flask(__name__)
    app.extensions["core_runtime"] = {"get_ctu": lambda: registro}
    domanda = (
        "Aggiorna l’importo liquidato del CTU «Ing. Verdi» del fascicolo Pratica Roma "
        "a 1.375,6 euro decreto comunicato il 3/12/2026"
    )
    with app.test_request_context():
        abilitazioni = {"fascicoli.leggi"}
        g.utente_corrente = SimpleNamespace(ha_permesso=abilitazioni.__contains__)
        assert "non consente" in incarichi_ctu_http_payload(domanda)["answer"]
        abilitazioni.add("fascicoli.scrivi")
        esito = incarichi_ctu_http_payload(domanda)
        link = esito["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["href"]
        assert parse_qs(urlsplit(link).fragment.split("?", 1)[1]) == {
            "fascicolo": ["F1"], "incarico": [incarico.id], "gestione": ["1"],
            "importoLiquidato": ["1375,60"], "dataComunicazioneDecreto": ["2026-12-03"],
        }
        assert registro.get(incarico.id).importo_liquidato == "1275,50"
        assert "data valida" in incarichi_ctu_http_payload(domanda.replace("3/12/2026", "31/11/2026"))["answer"]


def test_lex_istanza_ctu_apre_compenso_solo_per_incarico_ausiliario(tmp_path, monkeypatch):
    from flask import Flask, g
    from lex.http_incarichi_ctu import incarichi_ctu_http_payload
    from pct.ctu import GestioneCtu

    pratica = Fascicolo(id="F1", titolo="Pratica Roma", tipo=TipoFascicolo.CIVILE, numero="2026/01")
    registro = GestioneCtu(str(tmp_path / "ctu.json"))
    incarico = registro.nuovo(fascicolo_id="F1", nome_ctu="Ing. Verdi", ruolo_studio="AUSILIARIO")
    registro.salva_compenso(incarico.id, {"modalita": "vacazioni", "vacazioni": "4"})
    registro.nuovo(fascicolo_id="F1", nome_ctu="Ing. Bianchi", ruolo_studio="PARTE")
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: SimpleNamespace(get=lambda fid: pratica if fid == "F1" else None))
    app = Flask(__name__)
    app.extensions["core_runtime"] = {"get_ctu": lambda: registro}
    domanda = "Prepara la bozza dell’istanza di liquidazione del CTU «Ing. Verdi» del fascicolo"
    with app.test_request_context():
        abilitazioni = {"fascicoli.leggi"}
        g.utente_corrente = SimpleNamespace(ha_permesso=abilitazioni.__contains__)
        assert "non consente" in incarichi_ctu_http_payload(domanda, "F1")["answer"]
        abilitazioni.add("fascicoli.scrivi")
        risposta = incarichi_ctu_http_payload(domanda, "F1")
        scheda = risposta["lex_unified_chat"]["renderer_blocks"][0]
        assert {"label": "Criterio di compenso salvato", "value": "Vacazioni"} in scheda["fields"]
        assert scheda["actions"][0]["href"] == f"/fascicoli/F1#ctu?fascicolo=F1&incarico={incarico.id}&gestione=1&compenso=1"
        assert not pratica.documenti
        assert "lo studio assiste il CTU" in incarichi_ctu_http_payload(domanda.replace("Verdi", "Bianchi"), "F1")["answer"]


def test_elenco_clienti_lex_filtra_tipo_e_condivisione_prima_della_paginazione(monkeypatch):
    from flask import Flask, g
    from lex.http_anagrafica_cliente import elenco_clienti_http_payload
    from pct.clienti import Cliente, TipoCliente

    visibili = [
        Cliente(id=f"PG{i}", tipo=TipoCliente.PERSONA_GIURIDICA, ragione_sociale=f"Studio {i:02d}")
        for i in range(9)
    ]
    for i, cliente in enumerate(visibili):
        cliente.modificato_il = f"2026-12-{i + 1:02d}"
        cliente.avvocato_referente = "Avv. Elena Ferri"
    fisica = Cliente(id="PF1", tipo=TipoCliente.PERSONA_FISICA, nome="Anagrafica", cognome="Fisica")
    privata = Cliente(id="PG90", tipo=TipoCliente.PERSONA_GIURIDICA, ragione_sociale="Studio Riservato")
    monkeypatch.setattr("web.helpers.get_clienti", lambda: SimpleNamespace(tutti=lambda: [*visibili, fisica, privata]))
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: SimpleNamespace(tutti=lambda **_: []))
    monkeypatch.setattr(
        "web.services.clienti_visibilita.clienti_condivisi_con_utente",
        lambda: {cliente.id for cliente in [*visibili, fisica]},
    )
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda _: False)
        payload = elenco_clienti_http_payload("Mostra i clienti attivi persone giuridiche cerca Studio ordina per aggiornamento")
        assert "Clienti visibili trovati 9. Pagina 1 di 2" in payload["answer"]
        azioni = payload["lex_unified_chat"]["renderer_blocks"][-1]["items"]
        seconda = elenco_clienti_http_payload(azioni[-1]["prompt"])
        assert [blocco["title"] for blocco in seconda["lex_unified_chat"]["renderer_blocks"][:-1]] == ["Studio 00"]
        assert "Riservato" not in str(payload)
        assert "ordina per aggiornamento" in azioni[-1]["prompt"]

        from urllib.parse import parse_qs, urlsplit

        filtri = elenco_clienti_http_payload(
            "Mostra i clienti attivi persone giuridiche cerca Studio ordina per aggiornamento"
            "; referente “Elena Ferri”; solo da verificare; solo senza recapiti"
        )
        azioni_filtri = filtri["lex_unified_chat"]["renderer_blocks"][-1]["items"]
        assert parse_qs(urlsplit(azioni_filtri[0]["href"]).query) == {
            "q": ["Studio"], "stato": ["ATTIVO"], "tipo": ["pg"], "ordine": ["recenti"],
            "referente": ["Elena Ferri"], "verifica": ["1"], "senza_recapiti": ["1"],
        }
        assert "Pagina 2 di 2" in elenco_clienti_http_payload(azioni_filtri[-1]["prompt"])["answer"]

        assert "non consente" in elenco_clienti_http_payload("Mostra i clienti ordina per procedimenti")["answer"]

        controllo = elenco_clienti_http_payload("Controlla le anagrafiche dei clienti ID PG1, PG90, PF1")
        schede = controllo["lex_unified_chat"]["renderer_blocks"][:-1]
        assert [scheda["title"] for scheda in schede] == ["Fisica Anagrafica", "Studio 01"]
        assert all(any(campo["label"] == "Controllo anagrafica" and "recapiti assenti" in campo["value"]
                       for campo in scheda["fields"]) for scheda in schede)



def test_lex_confronta_file_dello_storico_e_verifica_impronte(tmp_path, monkeypatch):
    from hashlib import sha256

    from flask import Flask, g
    from lex.http_versioni_documento import versioni_documento_http_payload
    from pct.fascicoli import Documento, DocumentoVersione, TipoDocumento

    prima, attuale = b"prima versione", b"seconda versione"
    (tmp_path / "precedente.txt").write_bytes(prima)
    (tmp_path / "attuale.txt").write_bytes(attuale)
    documento = Documento(
        id="D1", nome="Attuale.txt", tipo=TipoDocumento.ALTRO, percorso="attuale.txt",
        hash_sha256=sha256(attuale).hexdigest(),
        versioni=[DocumentoVersione(
            sha256(prima).hexdigest(), "precedente.txt", len(prima), "2026-12-03", "Operatore",
        )],
    )
    fascicolo = Fascicolo(id="F1", numero="2026/1", titolo="Collaudo versioni", tipo=TipoFascicolo.CIVILE)
    fascicolo.documenti.append(documento)
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: SimpleNamespace(
        documents_dir=tmp_path, get=lambda _: fascicolo, tutti=lambda **_: [fascicolo],
    ))
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda scope: scope == "fascicoli.leggi")
        storico = versioni_documento_http_payload("Mostra le versioni del documento ID D1 nel fascicolo ID F1")
        scheda = storico["lex_unified_chat"]["renderer_blocks"][-1]
        azione = next(voce["prompt"] for voce in scheda["actions"] if "byte per byte" in voce["label"])
        confronto = versioni_documento_http_payload(azione)
        assert "contenuti binari diversi" in confronto["answer"]
        assert sha256(prima).hexdigest() in str(confronto)
        assert sha256(attuale).hexdigest() in str(confronto)
        (tmp_path / "precedente.txt").write_bytes(b"contenuto cambiato")
        assert "non coincide con l’impronta" in versioni_documento_http_payload(azione)["answer"]


def test_lex_panoramica_rispetta_permessi_e_fonti_degradate_nelle_schede(monkeypatch):
    from flask import Flask, g

    from lex.http_panoramica import panoramica_http_payload

    quadro = {
        "status": "ok",
        "incomplete_registry": {"percent": 75, "totalMissing": 6, "items": [
            {"label": "Clienti", "count": 2}, {"label": "Soggetti", "count": 4},
        ]},
        "economic": [
            {"label": "Fatturato mese", "value": "€ 120", "note": "Emissioni confermate"},
            {"label": "Ore lavorate", "value": "5 h"},
        ],
        "deadline_distribution": [
            {"label": "Urgenti", "count": 2, "percent": 25},
            {"label": "Ordinarie", "count": 6, "percent": 75},
        ],
    }
    chiamate = []

    def carica(**opzioni):
        chiamate.append(opzioni)
        return quadro, {}

    monkeypatch.setattr("web.blueprints.api_v1_react.dashboard_payload_for_request", carica)
    anagrafiche = "Mostra le anagrafiche da completare in Panoramica"
    economia = "Mostra il riepilogo economico della Panoramica"
    scadenze = "Mostra la distribuzione delle scadenze in Panoramica"

    def valori(scheda):
        return {campo["label"]: campo["value"] for campo in scheda["fields"]}

    with Flask(__name__).test_request_context():
        permessi = {"agenda.leggi", "scadenziario.leggi", "fascicoli.leggi", "fatturazione.leggi"}
        g.utente_corrente = SimpleNamespace(ha_permesso=permessi.__contains__)
        assert "non consente di consultare" in panoramica_http_payload(anagrafiche)["answer"]
        assert "accesso ai dati dell’intero studio" in panoramica_http_payload(economia)["answer"]
        assert "scadenze di tutto lo studio" in panoramica_http_payload(scadenze)["answer"]
        assert chiamate == []

        permessi.add("clienti.leggi")
        scheda = panoramica_http_payload(anagrafiche)["lex_unified_chat"]["renderer_blocks"][0]
        assert valori(scheda) == {"Completate": "75%", "Da completare": "6", "Clienti": "2", "Soggetti": "4"}
        quadro["degraded_sources"] = ["Soggetti", "Timesheet", "Scadenziario"]
        parziale = panoramica_http_payload(anagrafiche)
        assert "riepilogo delle anagrafiche è parziale" in parziale["answer"]
        assert valori(parziale["lex_unified_chat"]["renderer_blocks"][0]) == {
            "Clienti": "2", "Soggetti": "Dato non disponibile",
        }
        schede = panoramica_http_payload(economia)["lex_unified_chat"]["renderer_blocks"]
        assert [(b["title"], valori(b)) for b in schede] == [
            ("Fatturato mese", {"Valore": "€ 120", "Dettaglio": "Emissioni confermate"}),
            ("Ore lavorate", {"Valore": "Dato non disponibile"}),
        ]
        assert "temporaneamente indisponibile" in panoramica_http_payload(scadenze)["answer"]
        quadro["degraded_sources"] = []
        distribuzione = panoramica_http_payload(scadenze)
        assert "Scadenze aperte in Panoramica: 8" in distribuzione["answer"]
        assert valori(distribuzione["lex_unified_chat"]["renderer_blocks"][0]) == {"Urgenti": "25%", "Ordinarie": "75%"}
        assert all(opzioni == {"refresh": True, "allow_stale": False} for opzioni in chiamate)


def test_lex_panoramica_riscontra_le_voci_sui_registri_prima_di_mostrarle(monkeypatch):
    from flask import Flask, g

    from lex.http_panoramica import panoramica_http_payload

    registri = {
        "scadenza": SimpleNamespace(id_cliente="C1", id_fascicolo="F1"),
        "riservata": SimpleNamespace(id_cliente="C2", id_fascicolo="F2"),
    }
    fascicoli = {"F1": SimpleNamespace(id_cliente="C1"), "F2": SimpleNamespace(id_cliente="C2")}
    monkeypatch.setattr("web.helpers.get_scadenziario", lambda: registri)
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: fascicoli)
    monkeypatch.setattr("web.services.clienti_visibilita.clienti_condivisi_con_utente", lambda: {"C1"})
    monkeypatch.setattr("web.services.storico_messaggi.leggi_storico_messaggi_visibili",
                        lambda: [SimpleNamespace(id="M1")])
    quadro = {
        "status": "ok",
        "worklist": [
            {"id": "in-lavorazione", "title": "Scadenza visibile", "href": "/scadenziario/scadenza"},
            {"id": "riservata", "title": "Scadenza riservata", "href": "/scadenziario/riservata"},
            {"id": "arretrata", "title": "Riga rimossa", "href": "/scadenziario/inesistente"},
            {"id": "action-studio", "title": "Riepilogo scadenziario", "href": "/scadenziario"},
            {"id": "sconosciuta", "title": "Riga non prevista", "href": "/registro/altro"},
        ],
        "client_messages": [
            {"id": "m1", "title": "Messaggio visibile", "href": "/messaggi/M1"},
            {"id": "m2", "title": "Messaggio riservato", "href": "/messaggi/M2"},
        ],
        "lex_suggestions": [
            "Verifica le azioni urgenti prima di aggiornare agenda e fascicoli.",
            "Completa le anagrafiche mancanti per evitare blocchi in preventivi, incarichi e atti.",
            "Genera o firma i conferimenti incarico collegati ai preventivi pronti.",
        ],
        "degraded_sources": ["Agenda"],
    }
    monkeypatch.setattr("web.blueprints.api_v1_react.dashboard_payload_for_request", lambda **_: (quadro, {}))

    with Flask(__name__).test_request_context():
        permessi = {"fascicoli.leggi", "scadenziario.leggi", "scadenziario.scrivi", "messaggi.leggi"}
        g.utente_corrente = SimpleNamespace(ha_permesso=permessi.__contains__)
        coda = "Mostra cosa lavorare adesso in Panoramica"
        risultato = panoramica_http_payload(coda)
        assert [b["title"] for b in risultato["lex_unified_chat"]["renderer_blocks"] if b["type"] == "client_card"] == [
            "Scadenza visibile",
        ]
        assert "temporaneamente indisponibili" in risultato["answer"]
        dettaglio = panoramica_http_payload("Mostra la voce della Panoramica ID in-lavorazione")
        assert dettaglio["lex_unified_chat"]["renderer_blocks"][1]["items"] == [
            {"label": "Completa la scadenza", "prompt": "Completa la scadenza id scadenza"},
        ]
        assert "Nessuna voce verificabile" in panoramica_http_payload("Mostra la voce della Panoramica ID riservata")["answer"]

        messaggio = panoramica_http_payload("Mostra i messaggi dei clienti in Panoramica ID m1")
        schede = messaggio["lex_unified_chat"]["renderer_blocks"]
        assert schede[0]["url"] == "/messaggi/M1"
        assert schede[1]["items"][0]["prompt"] == "Leggi il messaggio dello storico id M1"
        assert "Nessuna voce verificabile" in panoramica_http_payload(
            "Mostra i messaggi dei clienti in Panoramica ID m2"
        )["answer"]

        suggerimenti = "Mostra i suggerimenti Lex in Panoramica"
        assert "richiedono accesso alle anagrafiche" in panoramica_http_payload(suggerimenti)["answer"]
        permessi.add("clienti.leggi")
        estesa = panoramica_http_payload(coda)
        assert "Riepilogo scadenziario" in str(estesa["lex_unified_chat"]["renderer_blocks"])
        elenco = panoramica_http_payload(suggerimenti)
        assert [x["prompt"] for x in elenco["lex_unified_chat"]["renderer_blocks"][0]["items"]] == [
            "Mostra le anagrafiche da completare in Panoramica",
        ]
        permessi.update({"agenda.leggi", "fatturazione.leggi"})
        assert len(panoramica_http_payload(suggerimenti)["lex_unified_chat"]["renderer_blocks"][0]["items"]) == 3


def test_lex_panoramica_collega_presidio_conferimento_e_incasso_alla_voce_corretta(monkeypatch):
    from flask import Flask, g

    from lex.http_panoramica import panoramica_http_payload
    from pct.fatturazione import StatoParcella

    quadro = {
        "status": "ok",
        "notification_presidia": [
            {"id": "presidio-N1", "title": "Notifica visibile",
             "href": "/notifiche-legali?section=presidi&coda=da-lavorare&presidio=N1"},
            {"id": "presidio-N0", "title": "Presidio non più disponibile",
             "href": "/notifiche-legali?section=presidi&coda=da-lavorare&presidio=N0"},
        ],
        "missing_engagements": [
            {"id": "conferimento-V1", "title": "Preventivo da completare", "href": "/preventivi?preventivo=V1"},
        ],
        "billing_work": [
            {"id": "parcella-P1", "title": "Parcella da riscuotere",
             "href": "/incassi-pagamenti?id_parcella=P1#registra-incasso"},
            {"id": "parcella-P2", "title": "Parcella già saldata",
             "href": "/incassi-pagamenti?id_parcella=P2#registra-incasso"},
        ],
    }
    fascicolo = SimpleNamespace(id="F1", id_cliente="C1")
    preventivo = SimpleNamespace(id_fascicolo="F1", id_cliente="C1")
    parcelle = {
        "P1": SimpleNamespace(id_fascicolo="F1", id_cliente="C1", stato=StatoParcella.EMESSA),
        "P2": SimpleNamespace(id_fascicolo="F1", id_cliente="C1", stato=StatoParcella.PAGATA),
    }
    monkeypatch.setattr("web.blueprints.api_v1_react.dashboard_payload_for_request", lambda **_: (quadro, {}))
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: {"F1": fascicolo})
    monkeypatch.setattr("web.helpers.get_preventivi_readonly", lambda: SimpleNamespace(get_preventivo={"V1": preventivo}.get))
    monkeypatch.setattr("web.helpers.get_fatturazione", lambda: parcelle)
    abilitato = False
    monkeypatch.setattr("web.services.notification_presidia_runtime.legal_notification_presidia_rollout",
                        lambda **_: {"enabled": abilitato})
    registro_notifiche = {"N1": {"fascicolo_id": "F1"}}
    monkeypatch.setattr("web.services.notification_presidia_runtime.build_notification_presidio_repository",
                        lambda **_: SimpleNamespace(get_presidio=registro_notifiche.__getitem__))

    with Flask(__name__).test_request_context():
        permessi = {"messaggi.leggi", "clienti.leggi", "fatturazione.leggi"}
        g.utente_corrente = SimpleNamespace(ha_permesso=permessi.__contains__)
        presidi = "Mostra i presìdi di notifica in Panoramica"
        assert "non consente di consultare i presìdi" in panoramica_http_payload(presidi)["answer"]
        permessi.add("fascicoli.leggi")
        assert "registro dei presìdi di notifica non è disponibile" in panoramica_http_payload(presidi)["answer"]
        abilitato = True
        notifica = panoramica_http_payload(presidi + " ID presidio-N1")
        azione = notifica["lex_unified_chat"]["renderer_blocks"][1]["items"][0]
        assert azione["prompt"].casefold() == "mostra il presidio id n1 del fascicolo id f1"
        assert "Nessuna voce verificabile" in panoramica_http_payload(presidi + " ID presidio-N0")["answer"]

        domanda = "Mostra i conferimenti mancanti in Panoramica ID conferimento-V1"
        prima = panoramica_http_payload(domanda)
        assert [a["label"] for a in prima["lex_unified_chat"]["renderer_blocks"][1]["items"]] == ["Leggi il preventivo"]
        permessi.add("fatturazione.scrivi")
        dopo = panoramica_http_payload(domanda)
        assert dopo["lex_unified_chat"]["renderer_blocks"][1]["items"][1]["prompt"] == "Prepara il conferimento dal preventivo id V1"

        incassi = panoramica_http_payload("Mostra gli incassi da seguire in Panoramica")
        assert [r["title"] for r in incassi["lex_unified_chat"]["renderer_blocks"] if r["type"] == "client_card"] == [
            "Parcella da riscuotere",
        ]
        dettaglio = panoramica_http_payload("Mostra gli incassi da seguire in Panoramica ID parcella-P1")
        assert dettaglio["lex_unified_chat"]["renderer_blocks"][1]["items"][0]["prompt"] == "Mostra gli incassi della parcella id P1"


def test_lex_panoramica_segnala_le_fonti_non_leggibili_senza_restituire_dati(monkeypatch):
    from flask import Flask, g

    from lex.http_panoramica import panoramica_http_payload

    def indisponibile(**_):
        raise LookupError("Archivio del collaudo non disponibile")

    monkeypatch.setattr("web.blueprints.api_v1_react.dashboard_payload_for_request", indisponibile)
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda _: True)
        for domanda, messaggio in [
            ("Mostra la panoramica", "non ha restituito i suoi indicatori"),
            ("Mostra i suggerimenti in Panoramica", "temporaneamente indisponibili"),
            ("Mostra le anagrafiche da completare in Panoramica", "temporaneamente indisponibile"),
            ("Mostra il riepilogo economico in Panoramica", "temporaneamente indisponibile"),
            ("Mostra la distribuzione delle scadenze in Panoramica", "temporaneamente indisponibile"),
            ("Mostra cosa lavorare adesso in Panoramica", "temporaneamente indisponibile"),
        ]:
            risultato = panoramica_http_payload(domanda)
            assert messaggio in risultato["answer"]
            assert all(b["type"] == "actions" for b in risultato.get("lex_unified_chat", {}).get("renderer_blocks", []))


def test_lex_preventivo_sql_dettaglio_documenti_e_proposte(tmp_path, monkeypatch):
    from urllib.parse import parse_qs, urlsplit

    from flask import Flask, g

    from lex.http_preventivo import preventivo_http_payload
    from pct.preventivi import GestionePreventivi, StatoPreventivo, VoceScadenza
    from pct.storage import StudioDB

    clienti = {
        "rossi": SimpleNamespace(id="rossi", nome_completo="Ada Rossi"),
        "verdi": SimpleNamespace(id="verdi", nome_completo="Ada Verdi"),
    }
    app = Flask(__name__)
    app.extensions["core_runtime"] = {
        "get_condivisioni": lambda: SimpleNamespace(ids_clienti_accessibili=lambda _: {"rossi"}),
    }
    monkeypatch.setattr("web.helpers.get_clienti", lambda: SimpleNamespace(
        get=clienti.get, tutti=lambda **_: list(clienti.values()),
    ))
    db = StudioDB(str(tmp_path / "studio.db"))

    def manager():
        return GestionePreventivi(str(tmp_path / "preventivi.json"), studio_db=db)

    monkeypatch.setattr("web.helpers.get_preventivi_readonly", manager)
    try:
        gestore = manager()
        voce = gestore.crea_preventivo(id_cliente="rossi", oggetto="Consulenza", voci=[])
        riservato = gestore.crea_preventivo(id_cliente="verdi", oggetto="Oggetto riservato", voci=[])
        gestore.aggiorna_piano_pagamenti(voce.id, [
            VoceScadenza("Acconto", 125.5, "2026-02-01", True, "2026-02-04"),
            VoceScadenza("Saldo", 240, "2026-03-01"),
        ])
        riferimento = f"preventivo id {voce.id}"
        permessi = {"fatturazione.leggi", "fatturazione.scrivi"}

        def blocchi(domanda):
            return preventivo_http_payload(domanda)["lex_unified_chat"]["renderer_blocks"]

        def azione(domanda):
            return blocchi(domanda)[-1]["items"][0]["href"]

        with app.test_request_context():
            g.utente_corrente = SimpleNamespace(id="operatore", ha_permesso=permessi.__contains__)
            archivio = blocchi("Elenca i preventivi")
            assert [riga["title"] for riga in archivio[:-1]] == ["Consulenza"]
            assert "Non ho trovato" in preventivo_http_payload(f"Leggi preventivo id {riservato.id}")["answer"]
            assert "Nessuna registrazione" in preventivo_http_payload("Elenca i preventivi anno 1999")["answer"]
            assert "1 pagine" in preventivo_http_payload("Elenca i preventivi pagina 2")["answer"]

            dettaglio = blocchi("Leggi il preventivo oggetto “Consulenza” del cliente Ada Rossi")
            assert [riga["title"] for riga in dettaglio[:-1]] == ["Consulenza", "Acconto", "Saldo"]
            assert blocchi(f"Apri il PDF del {riferimento}")[0]["href"] == f"/preventivi/p/{voce.id}/pdf?viewer=mobile"
            assert azione(f"Scarica il PDF del {riferimento}").endswith("/pdf?download=1")

            acconto, saldo, _ = blocchi(f"Mostra le rate del {riferimento}")
            assert {"label": "Stato", "value": "Pagata"} in acconto["fields"]
            assert {"label": "Data pagamento", "value": "04/02/2026"} in acconto["fields"]
            assert {"label": "Stato", "value": "Da pagare"} in saldo["fields"]
            assert "disponibile in 1 pagine" in preventivo_http_payload(f"Mostra le rate del {riferimento} pagina 2")["answer"]

            revisione = manager().get_preventivo(voce.id).revisione
            rata = f'Aggiungi una rata "Spese" da 36,50 euro con scadenza {{}} al {riferimento}'
            frammento = urlsplit(azione(rata.format("07/03/2026"))).fragment
            pagina, parametri = frammento.split("?", 1)
            assert pagina == "rata-preventivo-lex"
            assert parse_qs(parametri) == {
                "revision": [revisione], "descrizione": ["Spese"], "importo": ["36.50"], "scadenza": ["2026-03-07"],
            }
            assert "data di scadenza valida" in preventivo_http_payload(rata.format("31/02/2026"))["answer"]

            assert azione(f"Prepara una nuova revisione del {riferimento}").endswith(f"revision={revisione}")
            assert azione(f"Accetta il {riferimento}").endswith(f"#accettazione-studio-lex?revision={revisione}")
            stato = azione(f"Imposta lo stato del {riferimento} a INVIATO")
            assert parse_qs(urlsplit(stato).fragment.split("?", 1)[1]) == {"stato": ["INVIATO"], "revision": [revisione]}
            assert parse_qs(urlsplit(azione(f"Prepara la proforma da {riferimento}")).query) == {
                "id_preventivo": [voce.id], "documento_operativo": ["PROFORMA"],
            }
            assert manager().get_preventivo(voce.id).stato is StatoPreventivo.BOZZA
            assert len(manager().get_preventivo(voce.id).piano_pagamenti) == 2

            permessi.remove("fatturazione.scrivi")
            assert "non consente" in preventivo_http_payload(rata.format("07/03/2026"))["answer"]
            assert "non consente" in preventivo_http_payload(f"Imposta lo stato del {riferimento} a INVIATO")["answer"]

            gestore = manager()
            successivo = gestore.crea_revisione(voce.id)
            versioni = blocchi(f"Mostra le versioni del {riferimento}")
            assert [riga["actions"][0]["href"] for riga in versioni[:-1]] == [
                f"/preventivi/p/{voce.id}", f"/preventivi/p/{successivo.id}",
            ]

            gestore.aggiorna_preventivo(voce.id, accettato_il="2026-03-08T11:00:00", accettato_via="studio")
            incarico = gestore.crea_conferimento(
                avvocato_referente="Avvocato di prova", id_cliente="rossi",
                oggetto="Incarico collegato", id_preventivo=voce.id,
            )
            link_incarico = f"/preventivi/conferimento/{incarico.id}"
            cronologia = blocchi(f"Mostra la cronologia del {riferimento}")[0]["items"]
            assert any(riga["title"] == "Accettazione registrata" and "studio" in riga["source"] for riga in cronologia)
            assert any(riga["title"] == "Conferimento creato" and riga["url"] == link_incarico for riga in cronologia)
            dettaglio_incarico = blocchi(f"Leggi il conferimento id {incarico.id}")
            assert dettaglio_incarico[0]["title"] == "Incarico collegato"
            assert dettaglio_incarico[-1]["items"][-1]["href"] == f"/preventivi/p/{voce.id}"
            permessi.add("fatturazione.scrivi")
            assert azione(f"Converti il {riferimento}") == link_incarico
            assert azione(f"Registra la firma del conferimento id {incarico.id}").startswith(
                link_incarico + "#firma-studio-lex?revision="
            )
    finally:
        db.chiudi()


def test_lex_precompila_preventivo_e_conferimento_dal_cliente(monkeypatch):
    from urllib.parse import parse_qs, urlsplit

    from flask import Flask, g

    from lex.http_preventivo import nuovo_preventivo_http_payload

    cliente = SimpleNamespace(id="rossi", nome_completo="Ada Rossi")
    fascicolo = SimpleNamespace(id="pratica1", id_cliente=cliente.id, titolo="Consulenza")
    monkeypatch.setattr("web.helpers.get_clienti", lambda: SimpleNamespace(
        get={cliente.id: cliente}.get, tutti=lambda **_: [cliente],
    ))
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: SimpleNamespace(get={fascicolo.id: fascicolo}.get, tutti=lambda **_: [fascicolo]))
    permessi = {"clienti.leggi", "fascicoli.leggi", "fatturazione.leggi", "fatturazione.scrivi"}

    def modulo(domanda, fascicolo_id=""):
        payload = nuovo_preventivo_http_payload(domanda, fascicolo_id)
        return urlsplit(payload["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]["href"])

    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=permessi.__contains__)
        preventivo = modulo(
            "Prepara un preventivo per il cliente Ada Rossi con oggetto “Consulenza” con voce “Colloquio” da 150 euro",
            fascicolo.id,
        )
        assert preventivo.path == "/preventivi/nuovo"
        assert parse_qs(preventivo.query) == {"id_cliente": [cliente.id], "id_fascicolo": [fascicolo.id]}
        assert parse_qs(preventivo.fragment.split("?", 1)[1]) == {
            "oggetto": ["Consulenza"], "descrizione1": ["Colloquio"], "tipo1": ["ONORARIO"], "importo1": ["150"],
        }

        conferimento = modulo("Prepara un conferimento per il fascicolo id pratica1 con compenso 250,50 euro")
        assert conferimento.path == "/preventivi/conferimento/nuovo"
        assert parse_qs(conferimento.query) == {"id_cliente": [cliente.id], "id_fascicolo": [fascicolo.id]}
        assert parse_qs(conferimento.fragment.split("?", 1)[1]) == {"compenso": ["250.50"]}

        assert nuovo_preventivo_http_payload("Apri l’agenda") is None
        assert "un solo cliente" in nuovo_preventivo_http_payload("Crea un preventivo per il cliente Ada Verdi")["answer"]
        assert "un solo fascicolo" in nuovo_preventivo_http_payload("Crea un preventivo nel fascicolo id ignoto")["answer"]
        assert "Indica fino a cinque voci" in nuovo_preventivo_http_payload(
            "Crea un preventivo per il cliente Ada Rossi con voce incompleta"
        )["answer"]
        assert "compenso per il conferimento" in nuovo_preventivo_http_payload(
            "Crea un preventivo per il cliente Ada Rossi con compenso 100 euro"
        )["answer"]

        fascicolo.id_cliente = "cliente-diverso"
        assert "appartengono a schede diverse" in nuovo_preventivo_http_payload(
            "Crea un preventivo per il cliente Ada Rossi nel fascicolo id pratica1"
        )["answer"]
        assert "collegato a un cliente visibile" in nuovo_preventivo_http_payload(
            "Crea un preventivo per il fascicolo id pratica1"
        )["answer"]

        permessi.remove("fascicoli.leggi")
        assert "non consente di consultare il fascicolo" in nuovo_preventivo_http_payload(
            "Crea un preventivo per il fascicolo id pratica1"
        )["answer"]
        permessi.remove("fatturazione.scrivi")
        assert "non consente la preparazione" in nuovo_preventivo_http_payload(
            "Crea un preventivo per il cliente Ada Rossi"
        )["answer"]


def test_lex_collega_e_scollega_solo_il_ruolo_confermato_nel_repository_sql(tmp_path, monkeypatch):
    from flask import Flask, g, session

    from lex.http_elenco_soggetti import elenco_soggetti_http_payload
    from lex.http_soggetti_parti import soggetti_parti_http_payload as lex
    from pct.clienti import GestioneClienti
    from pct.fascicoli import GestioneFascicoli
    from pct.soggetti import GestioneSoggetti, RuoloSoggetto, TipoSoggetto
    from pct.storage import StudioDB

    db = StudioDB(str(tmp_path / "studio.db"))

    def soggetti():
        return GestioneSoggetti(str(tmp_path / "soggetti.json"), str(tmp_path / "parti.json"), studio_db=db)

    def fascicoli():
        return GestioneFascicoli(str(tmp_path / "fascicoli.json"), studio_db=db)

    audit = []
    app = Flask(__name__)
    app.secret_key = "solo-collaudo"
    app.extensions["core_runtime"] = {"audit": lambda *args, **_: audit.append(args)}
    monkeypatch.setattr("web.helpers.get_soggetti", soggetti)
    monkeypatch.setattr("web.helpers.get_fascicoli", fascicoli)
    monkeypatch.setattr("web.helpers.get_clienti", lambda: GestioneClienti(str(tmp_path / "clienti.json"), studio_db=db))
    monkeypatch.setattr("web.services.clienti_visibilita.cliente_visibile", lambda cid: bool(cid))
    monkeypatch.setattr("web.services.registro_letture_runtime.percorso_registro", lambda: tmp_path / "registro.json")
    try:
        albo = soggetti()
        persona = albo.crea(TipoSoggetto.PERSONA_FISICA, nome="Alba", cognome="Bianchi")
        cliente = GestioneClienti(str(tmp_path / "clienti.json"), studio_db=db).nuovo(
            TipoCliente.PERSONA_FISICA, nome="Marco", cognome="Collaudo",
        )
        pratica = fascicoli().nuovo(
            "Pratica di collaudo", TipoFascicolo.CIVILE, id_cliente=cliente.id, nome_cliente=cliente.nome_completo,
            controparte="Controparte storica",
        )
        albo.aggiungi_parte(pratica.id, persona.id, RuoloSoggetto.ALTRO)

        def ruoli():
            return {parte.ruolo: parte.note for parte, voce in soggetti().parti_fascicolo(pratica.id) if voce.id == persona.id}

        with app.test_request_context():
            g.utente_corrente = SimpleNamespace(id="operatore", ha_permesso=lambda _: True)
            session["tenant_slug"] = "studio-prova"
            comando = f"Collega il soggetto ID {persona.id} come testimone al fascicolo ID {pratica.id}; nota “Verbale di prova”"

            def conferma(payload):
                scheda, = payload["lex_unified_chat"]["renderer_blocks"]
                return next(voce["prompt"] for voce in scheda["actions"] if voce.get("requires_confirmation"))

            proposta = conferma(lex(comando))
            assert ruoli() == {RuoloSoggetto.ALTRO: ""}
            session["tenant_slug"] = "studio-diverso"
            assert "non è più valida" in lex(proposta)["answer"]
            session["tenant_slug"] = "studio-prova"
            assert "collegato al fascicolo come Testimone" in lex(proposta)["answer"]
            assert ruoli() == {RuoloSoggetto.ALTRO: "", RuoloSoggetto.TESTIMONE: "Verbale di prova"}
            assert "già collegato" in lex(comando)["answer"]

            filtri = f"Mostra i soggetti con fascicoli; fascicolo ID {pratica.id}; ruolo testimone; ordina per fascicoli"
            voci = elenco_soggetti_http_payload(filtri)["lex_unified_chat"]["renderer_blocks"]
            assert [voce["title"] for voce in voci[:-1]] == [persona.nome_completo]
            assert {"label": "Ruolo nel fascicolo", "value": "Testimone"} in voci[0]["fields"]
            ricerca_libera = elenco_soggetti_http_payload("Cerca i soggetti Bianchi")
            schede = ricerca_libera["lex_unified_chat"]["renderer_blocks"][:-1]
            assert [voce["title"] for voce in schede] == [persona.nome_completo]
            assert "Indica un ruolo processuale" in elenco_soggetti_http_payload(
                filtri.replace("testimone", "qualifica inesistente"),
            )["answer"]
            assert "Nessun soggetto visibile" in elenco_soggetti_http_payload("Mostra i soggetti enti e società")["answer"]
            assert "Nessun soggetto visibile" in elenco_soggetti_http_payload(
                filtri.replace("testimone", "controparte")
            )["answer"]
            assert "filtri distinti" in elenco_soggetti_http_payload(filtri + "; ruolo testimone")["answer"]
            assert "pagina positivo" in elenco_soggetti_http_payload(filtri + "; pagina 0")["answer"]
            assert "pagina 2 non esiste" in elenco_soggetti_http_payload(filtri + "; pagina 2")["answer"]
            assert "ordinare per nome" in elenco_soggetti_http_payload(filtri.replace("per fascicoli", "per data"))["answer"]
            assert "tipo di soggetto supportato" in elenco_soggetti_http_payload(filtri + "; tipo sconosciuto")["answer"]
            g.utente_corrente.ha_permesso = lambda scope: scope != "fascicoli.leggi"
            assert "non consente la consultazione dei fascicoli" in elenco_soggetti_http_payload(filtri)["answer"]
            g.utente_corrente.ha_permesso = lambda _: True

            elenco = lex(f"Mostra tutte le parti del fascicolo ID {pratica.id}")
            fiches = elenco["lex_unified_chat"]["renderer_blocks"][:-1]
            assert {voce["title"] for voce in fiches} == {persona.nome_completo, cliente.nome_completo, "Controparte storica"}
            testimone = next(voce for voce in fiches if voce.get("subtitle") == "Testimone")
            assert {"label": "Note del ruolo nel fascicolo", "value": "Verbale di prova"} in testimone["fields"]

            comando = f"Scollega il soggetto ID {persona.id} come testimone dal fascicolo ID {pratica.id}"
            rimozione = conferma(lex(comando))
            assert len(ruoli()) == 2
            assert "scollegato dal fascicolo come Testimone" in lex(rimozione)["answer"]
            assert "non è più valida" in lex(rimozione)["answer"]
            assert ruoli() == {RuoloSoggetto.ALTRO: ""}
        assert [evento[0] for evento in audit] == ["soggetti.aggiungi_parte", "soggetti.rimuovi_parte"]
    finally:
        db.chiudi()


def test_lex_depositi_filtra_il_canale_e_protegge_le_fonti_pec(monkeypatch):
    from flask import Flask, g

    from lex.http_depositi import depositi_http_payload as lex
    from pct.fascicoli import EsitoDepositoPCT
    from web.services.react_fascicoli_bridge import _deposits

    pratica = Fascicolo(id="F1", titolo="Pratica PCT", tipo=TipoFascicolo.CIVILE, numero="2026/01")
    civile = [
        EsitoDepositoPCT(
            id=f"PCT{i}", timestamp=f"2026-11-{i:02}T11:00:00", stato="CONSEGNATO", tipo_atto="MEMORIA",
            pec_destinatario="cancelleria@giustiziacert.test", id_deposito_esterno=f"BUSTA{i}", fonte_portale="PEC_PCT",
            ricevuta_consegna=f"Ricevuta sintetica {i}",
        ) for i in range(1, 8)
    ]
    civile[0].fonti_ricevute = {"consegna": "ricevuta-uno"}
    penale = EsitoDepositoPCT(
        id="PDP1", timestamp="2026-12-01T10:00:00", stato="INVIATO", tipo_atto="MEMORIA",
        pec_destinatario="", id_deposito_esterno="PENALE1", fonte_portale="PDP",
    )
    pratica.depositi_pct = [*civile, penale]
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: SimpleNamespace(tutti=lambda **_: [pratica]))
    monkeypatch.setattr("web.services.registro_letture_runtime.registro_corrente",
                        lambda: SimpleNamespace(fatti=lambda *_, **__: []))

    permessi = {"fascicoli.leggi"}
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=permessi.__contains__)
        comando = "Mostra i depositi PCT del fascicolo ID F1"
        nativo = _deposits(pratica)
        lista = lex(comando)
        assert "Pagina 1 di 2" in lista["answer"]
        schede = lista["lex_unified_chat"]["renderer_blocks"][:-1]
        assert [voce["subtitle"] for voce in schede] == [
            f"ID {voce['id']}" for voce in nativo if voce["source"] == "PEC_PCT"
        ][:6]
        assert "PENALE1" not in repr(lista)

        avanti = lista["lex_unified_chat"]["renderer_blocks"][-1]["items"][-1]
        assert avanti["prompt"] == comando + " pagina 2"
        ultima, navigazione = lex(avanti["prompt"])["lex_unified_chat"]["renderer_blocks"]
        assert ultima["subtitle"] == f"ID {[voce for voce in nativo if voce['source'] == 'PEC_PCT'][-1]['id']}"
        assert navigazione["items"][-1]["prompt"] == comando + " pagina 1"
        assert "disponibili in 2 pagine" in lex(comando + " pagina 3")["answer"]

        lettura = "Mostra lo stato del deposito PCT id BUSTA1 del fascicolo ID F1"
        solo_stato = lex(lettura)["lex_unified_chat"]["renderer_blocks"]
        assert solo_stato[0]["subtitle"] == "ID PCT1" and "ricevuta-uno" not in repr(solo_stato)
        permessi.add("messaggi.leggi")
        scheda, fonti, _ = lex(lettura)["lex_unified_chat"]["renderer_blocks"]
        assert scheda["subtitle"] == "ID PCT1"
        assert fonti["items"][0]["href"] == "/email/?audit_id=ricevuta-uno"
        assert "Non risultano depositi" in lex(lettura.replace("BUSTA1", "PENALE1"))["answer"]


def test_lex_elenco_fascicoli_usa_il_presidio_economico_per_le_bozze(monkeypatch):
    from urllib.parse import parse_qs, urlsplit

    from flask import Flask, g
    from lex.http_elenco_fascicoli import elenco_fascicoli_http_payload as lex

    richieste = []

    def carica(**filtri):
        richieste.append(filtri)
        return {"items": [{
            "id": "F1", "title": "Pratica con proforma", "refreshPending": True,
            "paymentSummary": {
                "items": {"parcella": {"statusLabel": "Da emettere"}, "contributo_unificato": {
                    "statusLabel": "Pagato", "importoLabel": "€ 98,00",
                }},
                "proformaPresidio": {"existingCount": 1, "existingDraftCount": 1,
                                     "statusLabel": "Una bozza", "totalLabel": "€ 240,00"},
            },
        }], "pagination": {"total": 1, "pages": 1}}

    app = Flask(__name__)
    app.extensions["core_runtime"] = {"build_fascicoli_list_payload": carica}
    monkeypatch.setattr("web.services.clienti_visibilita.clienti_condivisi_con_utente", lambda: {"C1"})
    with app.test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso={"fascicoli.leggi", "fatturazione.leggi"}.__contains__)
        comando = "Elenca i fascicoli attivi; parcella da emettere; contributo unificato pagato"
        esito = lex(comando)
        assert richieste[-1]["payment_filters"] == {"parcella": "da_emettere", "contributo_unificato": "pagato"}
        scheda, azioni = esito["lex_unified_chat"]["renderer_blocks"]
        campi = {riga["label"]: riga["value"] for riga in scheda["fields"]}
        assert campi == {"Contributo unificato": "Pagato · € 98,00", "Parcella": "Una bozza · € 240,00",
                         "Dati": "Aggiornamento in corso"}
        apri_bozze = next(voce["href"] for voce in scheda["actions"] if voce["label"] == "Apri le bozze del fascicolo")
        assert parse_qs(urlsplit(apri_bozze).query) == {"id_fascicolo": ["F1"], "stato": ["BOZZA"]}
        esporta = next(voce["href"] for voce in azioni["items"] if voce["label"] == "Esporta tutti i risultati in CSV")
        assert {"parcella": ["da_emettere"], "cu": ["pagato"]}.items() <= parse_qs(urlsplit(esporta).query).items()
        assert "uno stato economico previsto" in lex("Elenca i fascicoli attivi; contributo unificato da emettere")["answer"]
        assert "un solo stato" in lex(comando + "; parcella pagata")["answer"]
        assert len(richieste) == 1
