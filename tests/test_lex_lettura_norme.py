"""Verifiche tecniche sul testo effettivo della biblioteca Normattiva."""
import json

import pytest

from web.services.lex_colloquio_studio import Clarify, norm, rg
from web.services.lex_lettura_norme import ARCHIVE, archived, reference


@pytest.mark.parametrize("atto,key", [
    ("D.Lgs. n. 24/2023", "dlgs_24_2023"),
    ("D.P.R. 62/2013", "dpr_62_2013"),
    ("legge 40 del 2004", "legge_40_2004"),
    ("decreto legge 179 barra 2012", "dl_179_2012"),
])
def test_riferimenti_biblioteca(atto, key):
    _, actual, article = reference(norm(f"Leggi l’articolo 1 del {atto}"))
    assert actual == key and article == "1"
    with (ARCHIVE / f"{key}.jsonl").open(encoding="utf-8") as stream:
        original = next(row for row in map(json.loads, stream) if row["articolo"] == article)
    assert archived(actual, article) == original


def test_sigla_non_univoca():
    with pytest.raises(Clarify):
        reference(norm("Leggi l’articolo 1 del D.P.M. 24/2023"))


def test_data_non_e_ruolo():
    assert not rg("14/09/2027")


def test_piu_risultati_lettura_della_sola_edizione_datata(monkeypatch):
    from lex.retrieval import normativa
    from web.services.lex_lettura_norme import leggi

    row = archived("dlgs_24_2023", "1")
    monkeypatch.setattr(normativa, "search_normativa_sources", lambda *args, **kwargs: [row, row])
    q = norm("Leggi l’articolo 1 del D.Lgs. 24/2023?")
    state = {}
    chunks = []
    for _ in range(20):
        answer, citation, state = leggi(q, state, "")
        assert row["consolidato_al"] in citation
        if not chunks:
            assert "più risultati" in answer and row["consolidato_al"] in answer
        part = answer.split("va verificata. ")[-1].removeprefix("Proseguo. ")
        chunks.append(part.removesuffix(" Mi dica continua per il seguito."))
        if "lettura" not in state:
            break
    assert " ".join(chunks) == " ".join(row["testo"].split())


def test_intenti_atto_e_contesto():
    from web.services.lex_lettura_atti import richiesta, tema_domanda

    assert richiesta("analizza a fondo il fascicolo", {})
    assert richiesta("leggi il documento numero due", {})
    assert richiesta("cosa dispone il decreto", {})
    assert not richiesta("leggi il decreto legge 179 del 2012", {})
    assert not richiesta("firma il documento", {})
    assert not richiesta("prossime udienze dello studio", {"atto": True})
    assert not richiesta("continua", {"atto": True})
    assert richiesta("continua", {"atto": True, "pos": 490})
    assert tema_domanda("quali sono i termini") == "termini"
    assert tema_domanda("quanto ha liquidato") == "importi"


def test_accesso_atto_senza_sessione():
    from flask import Flask

    from web.services.lex_lettura_atti import leggi_atto

    with Flask(__name__).test_request_context(), pytest.raises(PermissionError):
        leggi_atto("leggi documento uno", "leggi documento uno", {}, "")


def test_nome_visualizzato_e_selezione_numerica():
    from web.services.lex_lettura_atti import nome_richiesto

    assert nome_richiesto("Leggi documento due") == ""
    assert nome_richiesto("Leggi il documento numero 3") == ""
    assert nome_richiesto("Leggi il documento chiamato «Memoria.pdf.p7m»") == "Memoria.pdf.p7m"
    assert nome_richiesto("Analizza il documento Note scritte") == "Note scritte"
    assert nome_richiesto("Leggi il file denominato Ricorso.pdf") == "Ricorso.pdf"


def test_separazione_dispositivo_e_istanze():
    from web.services.lex_lettura_atti import passaggio, tema_domanda

    richiesta = "La parte chiede un termine di trenta giorni per le note scritte."
    for tema in ("decisione", "termini", "udienza"):
        assert not passaggio(richiesta, tema)
        assert not passaggio("Ricorso. Si cita «P.Q.M. assegna trenta giorni».", tema)
    atto = richiesta + " P.Q.M. rigetta l’istanza."
    assert "rigetta" in passaggio(atto, "decisione")
    assert not passaggio(atto, "termini")
    assert not passaggio(atto, "udienza")
    assert "rigetta" not in passaggio(atto, "domande")
    assert "dieci" in passaggio(atto + " Assegna invece dieci giorni.", "termini")
    assert tema_domanda("che termine ha chiesto") == "domande"
    assert tema_domanda("che termine ha disposto il giudice") == "termini"


def test_dispositivo_con_elenco_lungo():
    from web.services.lex_lettura_atti import passaggio

    ordine = "DISPONE la sostituzione dell’udienza con note scritte;"
    termine = "ASSEGNA alle parti termine perentorio sino alla data della predetta udienza;"
    body = ordine + " " + termine + " AVVISA " + "altri avvertimenti " * 60
    assert passaggio(body, "termini") == termine
    assert ordine in passaggio(body, "udienza")
    assert termine in passaggio(body, "decisione")


@pytest.fixture
def colloquio_atti(monkeypatch):
    from types import SimpleNamespace
    from flask import Flask, g
    from web.blueprints.topbar import topbar
    from web.services import lex_colloquio_fonti as fonti
    from web.services import lex_lettura_atti as atti

    body = ("Ordinanza. Il ricorrente chiede un termine di trenta giorni per le note. "
            "P.Q.M. Il giudice rigetta la richiesta. Assegna invece un termine di dieci giorni.")
    current = SimpleNamespace(
        id="atto-corrente", nome="stored-1.pdf", nome_portale="Ordinanza note scritte.pdf.p7m",
        data_caricamento="2026-01-02", body=body,
    )
    other = SimpleNamespace(
        id="altro-atto", nome="stored-2.pdf", nome_portale="Altro provvedimento.pdf",
        data_caricamento="2026-01-03", body="Ordinanza. Il Giudice assegna un termine di venti giorni.",
    )
    case = SimpleNamespace(
        id="caso-fittizio", titolo="Pratica di collaudo", numero_rg="", anno_rg=0,
        numero="001", tribunale="", stato=SimpleNamespace(value="aperto"), oggetto="",
        giudice="", attivita=[], depositi_pct=[], documenti=[current, other],
    )
    access = {"atto": True, "fascicolo": True, "utente": "operatore", "studio": "test"}
    # Dati e ACL di fixture. Restano reali i controlli HTTP, il selettore
    # degli atti, la firma del contesto, la risoluzione dei nomi e gli estratti.
    monkeypatch.setattr(fonti.helpers, "get_fascicoli", lambda: {case.id: case})
    monkeypatch.setattr(fonti, "fascicolo_accessibile", lambda key, **_: key == case.id and access["fascicolo"])
    monkeypatch.setattr(atti, "testo", lambda _case, doc, name: ("pdf", doc.body))

    app = Flask(__name__)
    app.secret_key = "solo-collaudo"
    app.config["TESTING"] = True
    app.register_blueprint(topbar)

    @app.before_request
    def _identity():
        g.utente_corrente = SimpleNamespace(
            id=access["utente"], username=access["utente"],
            ha_permesso=lambda perm: perm == "agenda.leggi" or (access["atto"] and perm == "fascicoli.leggi"),
        )
        g.tenant = SimpleNamespace(id=access["studio"], slug=access["studio"])

    with app.test_client() as client:
        with client.session_transaction() as session:
            session["_csrf_token"] = "fixture"
        def ask(question, context="", **extras):
            response = client.post("/api/dashboard/lex-colloquio", headers={"X-CSRF-Token": "fixture"},
                                   json={**{"question": question, "context": context, "opened": case.id,
                                            "username": access["utente"], "tenant": access["studio"]}, **extras})
            assert response.status_code == 200 and response.headers["Cache-Control"] == "private, no-store"
            payload = response.get_json()
            assert payload["ok"]
            assert payload["source"] != "Verifica non riuscita"
            return payload
        yield ask, current, other, access


@pytest.mark.parametrize("question", [
    "A che punto è la pratica che sto consultando?",
    "Fammi il quadro del fascicolo che abbiamo qui davanti",
    "Qual è lo stato della causa aperta?",
])
def test_riferimenti_naturali_alla_pratica_aperta(colloquio_atti, question):
    ask, _, _, _ = colloquio_atti
    answer = ask(question)
    assert answer["source"] == "Fascicolo"
    assert "Non trovo una pratica" not in answer["text"]
    assert answer["context"]


@pytest.mark.parametrize(("question", "expected", "forbidden"), [
    ("Che termine ha chiesto la parte?", "trenta", "dieci"),
    ("Che termine ha disposto il giudice?", "dieci", "trenta"),
    ("Il giudice ha accolto il termine chiesto dalla parte?", "rigetta", "trenta"),
    ("Quale termine ha deciso il giudice rispetto a quello chiesto dalla parte?", "dieci", "trenta"),
    ("La parte aveva chiesto trenta giorni ma il giudice quanti giorni ha dato?", "dieci", "trenta"),
])
def test_colloquio_separa_intento_e_parlante(colloquio_atti, question, expected, forbidden):
    ask, current, other, _ = colloquio_atti
    selection = ask(f"Leggi il documento chiamato «{current.nome_portale}»")
    answer = ask(question, selection["context"])
    assert expected in answer["text"] and forbidden not in answer["text"]
    assert current.nome_portale in answer["source"] and other.nome_portale not in answer["source"]
    assert current.nome not in answer["source"]


def test_colloquio_confronto_e_fonte_stesso_atto(colloquio_atti):
    ask, current, _, _ = colloquio_atti
    selection = ask("Leggi documento due")
    answer = ask("Confronta il termine chiesto dalla parte e quello fissato dal giudice", selection["context"])
    party, court = answer["text"].split("Dispositivo:")
    assert "Richiesta della parte" in party and "trenta" in party and "dieci" not in party
    assert "dieci" in court and "trenta" not in court
    source = ask("Dove lo leggi?", answer["context"])
    assert source["source"] == answer["source"] == selection["source"]
    assert current.nome_portale in source["text"]
    assert "trenta" in source["text"] and "dieci" in source["text"]
    assert "pagina" not in source["text"].casefold()
    assert "senza calcolare" in answer["text"]


def test_colloquio_fonte_e_continua_rispettano_posizione(colloquio_atti):
    ask, current, _, _ = colloquio_atti
    current.body += " " + "Premessa per il collaudo del testo. " * 18 + " Chiusura del documento simulato."
    first = ask("Leggi documento due")
    source = ask("Da quale documento?", first["context"])
    assert "Mi dica continua" in first["text"] and current.nome_portale in source["text"]
    after = ask("Continua", source["context"])
    assert "Proseguo." in after["text"] and "Chiusura del documento simulato." in after["text"]
    assert "trenta" not in after["text"] and after["source"] == first["source"]
    end = ask("Continua", after["context"])
    assert "Ho letto tutto" in end["text"] and end["source"] == first["source"]


@pytest.mark.parametrize("change", ["testo", "revoca", "cambio-studio", "eliminato", "non-visibile"])
def test_colloquio_fonte_non_riusa_contesto_non_valido(colloquio_atti, change):
    ask, current, _, access = colloquio_atti
    first = ask("Leggi documento due")
    if change == "testo":
        current.body += " Testo aggiornato dopo la prima lettura."
    elif change == "revoca":
        access["atto"] = False
    elif change == "cambio-studio":
        access["studio"] = "altro-studio"
    elif change == "eliminato":
        current.eliminato_il = "2026-12-13"
    else:
        access["fascicolo"] = False
    for question in ("Dove lo leggi?", "Continua"):
        reply = ask(question, first["context"])
        assert reply["source"] == "" and _solo_ripartenza(reply)
        assert current.nome_portale not in reply["text"]
        assert "trenta" not in reply["text"] and "dieci" not in reply["text"]


@pytest.mark.parametrize(("body", "question", "expected", "forbidden"), [
    ("P.Q.M. Il giudice rigetta il ricorso. Si allega il precedente provvedimento che accoglie il ricorso.",
     "Cosa ha deciso il giudice?", "rigetta", "accoglie"),
    ("P.Q.M. Il giudice rigetta il ricorso. Si richiama il termine scaduto il 10 gennaio nell'altro procedimento.",
     "Che termine ha disposto il giudice?", "Non posso confermarlo", "10 gennaio"),
    ("P.Q.M. Si allega il precedente provvedimento che accoglie il ricorso.",
     "Cosa ha deciso il giudice?", "Non posso confermarlo", "accoglie"),
    ("P.Q.M. ASSEGNA alle parti termine perentorio sino alla data della predetta udienza.",
     "Che termine ha disposto il giudice?", "sino alla data della predetta udienza", "alle 00:00"),
])
def test_colloquio_non_attribuisce_richiami_a_un_nuovo_dispositivo(colloquio_atti, body, question, expected, forbidden):
    ask, current, _, _ = colloquio_atti
    current.body = body
    selection = ask("Leggi documento due")
    result = ask(question, selection["context"])
    assert expected in result["text"] and forbidden not in result["text"]
    assert current.nome_portale in result["source"]


@pytest.mark.parametrize("autorita", ["Il GdL", "Il G.d.L.", "Il G. d. L.", "Il giudice del lavoro"])
def test_rinvio_in_verbale_dopo_istanze(autorita):
    from web.services.lex_lettura_atti import passaggio

    ordine = f"{autorita} Rinvia per la discussione all’udienza."
    testo = "Verbale. La parte chiede l’accoglimento. " + ordine
    assert passaggio(testo, "decisione") == ordine
    assert passaggio(testo, "udienza") == ordine
    assert not passaggio("Ricorso. Si richiama «" + ordine + "»", "decisione")
    assert not passaggio(testo, "termini")


def test_colloquio_revoca_distinta_da_termine(colloquio_atti):
    ask, current, _, _ = colloquio_atti
    current.body = ("Ordinanza. P.Q.M. REVOCA il precedente decreto del 10 gennaio; "
                    "ASSEGNA termine per il deposito sino al 24 gennaio.")
    reading = ask("Leggi documento due")
    decision = ask("Cosa ha deciso il giudice?", reading["context"])
    assert "REVOCA" in decision["text"]
    assert current.nome_portale in decision["source"]
    deadline = ask("Che termine ha disposto il giudice?", decision["context"])
    assert "24 gennaio" in deadline["text"]
    assert "10 gennaio" not in deadline["text"]
    assert deadline["source"] == decision["source"]


@pytest.mark.parametrize("verbo", ["differisce", "rinvia"])
def test_colloquio_verbale_non_ripete_rinvio_storico(colloquio_atti, verbo):
    ask, current, _, _ = colloquio_atti
    current.body = ("Verbale. Con decreto del 3 dicembre il GdL rinvia all’udienza del 18 gennaio 2027. "
                    f"Oggi il GdL, sentite le parti, {verbo} la discussione al 25 gennaio 2027.")
    reading = ask("Leggi documento due")
    answer = ask("A quando è stata rinviata l’udienza in questo verbale?", reading["context"])
    assert "25 gennaio" in answer["text"] and "18 gennaio" not in answer["text"]
    source = ask("Dove lo leggi?", answer["context"])
    assert source["source"] == answer["source"]
    assert current.nome_portale in source["text"]
    assert "25 gennaio" in source["text"] and "18 gennaio" not in source["text"]


def test_colloquio_verbale_solo_richiamo_o_frase_citata(colloquio_atti):
    ask, current, _, _ = colloquio_atti
    current.body = ("Verbale. Con decreto del 3 dicembre il GdL rinvia all’udienza del 18 gennaio 2027. "
                    "Il difensore legge: «Oggi il GdL, sentite le parti, differisce la discussione al 25 gennaio 2027.»")
    reading = ask("Leggi documento due")
    answer = ask("A quando è stata rinviata l’udienza in questo verbale?", reading["context"])
    assert "Non posso confermarlo" in answer["text"]
    assert "18 gennaio" not in answer["text"] and "25 gennaio" not in answer["text"]


def test_colloquio_tematico_con_documento_intitolato(colloquio_atti):
    ask, current, _, _ = colloquio_atti
    answer = ask(f"Che termine dispone il giudice nell’atto intitolato «{current.nome_portale}»?")
    assert "dieci" in answer["text"] and "trenta" not in answer["text"]
    assert "senza calcolare" in answer["text"] and current.nome_portale in answer["source"]


def test_turni_correzione_e_confronto(colloquio_atti):
    ask, current, other, _ = colloquio_atti
    selection = ask("Che cosa ha disposto il giudice?")
    assert "Quale controlliamo" in selection["text"]
    answer = ask("Il secondo", selection["context"])
    assert "rigetta" in answer["text"] and "trenta" not in answer["text"]
    correction = ask("Non hai capito", answer["context"])
    assert "documento" in correction["text"]
    party = ask("E le parti?", correction["context"])
    assert "trenta" in party["text"] and "dieci" not in party["text"]
    due = ask("Entro quando dobbiamo depositare?", party["context"])
    assert "dieci" in due["text"] and "trenta" not in due["text"]
    assert current.nome_portale in due["source"]


def test_invito_non_equivale_al_termine(colloquio_atti):
    ask, current, _, _ = colloquio_atti
    current.body = ("Decreto. Il giudice DISPONE la sostituzione con note scritte; "
                    "ASSEGNA alle parti termine perentorio sino alla data della predetta udienza; "
                    "AVVISA che il giudice provvederà entro trenta giorni. "
                    "INVITA i difensori al deposito entro le ore 9.30 del giorno di scadenza.")
    start = ask("Leggi Ordinanza note scritte.pdf.p7m")
    answer = ask("E le 9 e 30 sono tassative?", start["context"])
    assert "09:30" in answer["text"] and "invito" in answer["text"]
    assert "perentorio" in answer["text"] and "trenta giorni" not in answer["text"]


def test_discordanza_rg_anche_se_omessa_dall_indice(monkeypatch):
    from types import SimpleNamespace
    from web.services import lex_lettura_atti as atti
    case = SimpleNamespace(numero_rg="125/2026")
    doc = SimpleNamespace(dimensione_bytes=1200)
    monkeypatch.setattr(atti, "_prima_pagina", lambda *_: "N. R.G. 00412/2026 TRIBUNALE")
    msg = atti.controllo_ruolo(case, doc, "Decreto.pdf.p7m", "FISSA udienza il 15/01/2027")
    assert "discordante" in msg and "412/2026" in msg and "125/2026" in msg
    assert not atti._rg_intestazione("Il 15/01/2027 FISSA in relazione al RG 123/2020")


def test_correzione_non_insiste_sulla_pratica(colloquio_atti):
    ask, _, _, _ = colloquio_atti
    first = ask("Senti, mi aiuti a fare il punto?", opened="")
    assert "settimana" in first["text"]
    second = ask("Non hai capito", first["context"], opened="")
    third = ask("Te lo spiego meglio", second["context"], opened="")
    assert "ascolto" in third["text"]
    assert len({first["text"], second["text"], third["text"]}) == 3


def test_verbale_insistenza_non_e_accoglimento(colloquio_atti):
    ask, current, _, _ = colloquio_atti
    current.body = ("Verbale. Il difensore insiste per l’accoglimento delle domande, con vittoria di spese. "
                    "Il GdL Rinvia per la discussione all’udienza del 7 maggio 2020. Firmato Da: Firma Serial#: 123")
    start = ask("Leggi documento due")
    party = ask("Cosa ha chiesto la parte?", start["context"])
    assert "insiste per l’accoglimento" in party["text"] and "Rinvia" not in party["text"]
    judge = ask("E il giudice?", party["context"])
    assert "Rinvia" in judge["text"] and "accoglimento" not in judge["text"]
    assert "Serial" not in judge["text"] and "Firmato" not in judge["text"]
    date = ask("E quando dobbiamo tornare?", judge["context"])
    assert "7 maggio 2020" in date["text"] and "già trascorsa" in date["text"]


def test_decreto_anticipazione_data_ora():
    from web.services.lex_lettura_atti import passaggio

    testo = "Decreto. Il giudice, per esigenze di calendario, ANTICIPA l’udienza al 22/02/2030 ore 10:15."
    for tema in ("decisione", "udienza"):
        assert "ANTICIPA" in passaggio(testo, tema)
        assert "22/02/2030 ore 10:15" in passaggio(testo, tema)
    assert not passaggio("Ricorso. La parte chiede che il giudice anticipi l’udienza.", "decisione")


def test_dialogo_naturale_baseline_5baa(colloquio_atti):
    ask, current, other, _ = colloquio_atti
    current.body = ("Decreto. Il ricorrente chiede un termine di trenta giorni per le note. "
                    "P.Q.M. Il giudice FISSA l’udienza al 22/02/2030 ore 10:15. "
                    "ASSEGNA alle parti termine perentorio per il deposito sino al 19/02/2030 ore 09:30.")
    turns = [
        ("Leggi documento due", None),
        ("Che cosa ha chiesto la parte?", "trenta"),
        ("Quando dobbiamo tornare?", "10:15"),
        ("E a che ora?", "10:15"),
        ("No, intendevo: entro quando dobbiamo depositare?", "09:30"),
        ("Dove lo leggi?", "09:30"),
        ("Non hai capito", None),
        ("Te lo spiego meglio", "ascolto"),
    ]
    ctx=""; results=[]
    for q, expected in turns:
        ans=ask(q, ctx); ctx=ans["context"]
        results.append((q, None if expected is None else expected in ans["text"], ans["text"]))
    ctx = ""
    recovery = []
    for _ in range(4):
        ans = ask("Il frullatore è il mio avvocato?", ctx, opened="")
        ctx = ans["context"]
        recovery.append(ans["text"])
        assert bool(ans.get("pause_voice")) == (len(recovery) == 3)
    print("RISULTATI:", results, "RECUPERO:", recovery)
    assert all(ok is not False for _,ok,_ in results)
    assert all(a != b for a,b in zip(recovery,recovery[1:]))


def test_firma_intermedia_solo_stesso_verbale():
    from web.services.lex_lettura_atti import passaggio

    header = "Verbale di prima udienza n. cronol. 1/2026 del 01/01/2026 RG n. 2/2026"
    footer = " Firmato Da: Firma Emesso Da: Certificatore Serial#: abc123 "
    first = header + " La parte chiede. Il giudice RILEVATO quanto sopra." + footer
    order = " DISPONE la rinnovazione entro il termine perentorio; RINVIA all’udienza."
    doc = first + header + order + footer + "RINVIA altrove."
    assert "RINVIA all’udienza" in passaggio(doc, "udienza")
    assert "termine perentorio" in passaggio(doc, "termini")
    assert "altrove" not in passaggio(doc, "decisione")
    for different in ("", header + "1", header.replace("2/", "3/"), header.replace("1/", "4/"),
                      header.replace("01/01", "02/01"), "Allegato " + header):
        assert not passaggio(first + different + order, "decisione")


def test_rilettura_richiede_atto_aperto():
    from web.services.lex_lettura_atti import richiesta
    for phrase in ("puoi rileggermi il verbale", "rileggilo da capo", "mi rileggi il testo"):
        assert richiesta(phrase, {"atto": "current"})
        assert not richiesta(phrase, {})
    assert not richiesta("firma e rileggi il verbale", {"atto": "current"})


def test_colloquio_cambio_tema_correzione_e_fonte(colloquio_atti):
    ask, current, _, access = colloquio_atti
    current.body = ("Decreto. Il ricorrente chiede un termine di trenta giorni per le note. "
                    "P.Q.M. Il giudice FISSA l’udienza al 22/02/2030 ore 10:15. "
                    "ASSEGNA alle parti termine perentorio per il deposito sino al 19/02/2030 ore 09:30.")
    ctx = ask("Leggi documento due")["context"]
    for question, wanted, excluded in (
        ("In due parole che cosa ha chiesto la controparte?", "trenta", "10:15"),
        ("E il giudice invece?", "10:15", "trenta"),
        ("Quindi abbiamo trenta giorni?", "Dispositivo:", "Sì,"),
        ("Mi interessa il deposito", "09:30", "10:15"),
        ("E l’udienza?", "10:15", "09:30"),
        ("Scusa, intendevo il termine per le note", "09:30", "10:15"),
        ("Ma da dove viene questa data?", "09:30", "10:15"),
    ):
        result = ask(question, ctx)
        assert wanted in result["text"] and excluded not in result["text"]
        assert current.nome_portale in result["source"]
        ctx = result["context"]
    summary = ask("Fammi un riepilogo di quello che abbiamo detto", ctx)
    assert all(x in summary["text"] for x in ("trenta", "10:15", "09:30"))
    access["fascicolo"] = False
    assert "permessi" in ask("Ricapitoliamo", ctx)["text"]


def test_colloquio_riparazione_documento_e_ripresa(colloquio_atti):
    ask, current, _, _ = colloquio_atti
    ctx = ask("Leggi documento due")["context"]
    replies = set()
    for i in range(3):
        response = ask("Non era quello che ti avevo chiesto", ctx)
        replies.add(response["text"])
        assert bool(response.get("pause_voice")) == (i == 2)
        ctx = response["context"]
    assert len(replies) == 3
    assert "dieci" in ask("Mi interessa il deposito", ctx)["text"]
    current.body += " Rettifica."
    assert "cambiato" in ask("Ricapitoliamo", ctx)["text"]


def test_seguito_non_assorbe_altra_pratica_o_azione():
    from web.services.lex_dialogo_professionale import _seguito_atto
    for q in ("firma il deposito", "e l udienza del cliente alfa", "riepilogo rg 11 2030", "invia la decisione"):
        assert not _seguito_atto(q)


def test_interruzione_agenda_ripresa_e_revoca(colloquio_atti, monkeypatch):
    from web.services import lex_dialogo_professionale as lex
    ask, current, _, access = colloquio_atti
    monkeypatch.setattr(lex, "giornata", lambda day: ("Agenda di " + day, "Agenda", {}))
    ctx = ask("Leggi documento due")["context"]
    ctx = ask("E il giudice?", ctx)["context"]
    for q, expected in (("Come siamo messi domani?", "domani"), ("E oggi invece?", "oggi")):
        result = ask(q, ctx)
        assert expected in result["text"] and "dieci" not in result["text"]
        ctx = result["context"]
    result = ask("Torniamo a prima", ctx)
    assert "dieci" in result["text"] and current.nome_portale in result["source"]
    assert "trenta" in ask("Torniamo al documento, e la controparte?", ctx)["text"]
    access["fascicolo"] = False
    assert "permessi" in ask("Riprendiamo da dove eravamo rimasti", ctx)["text"]


def test_correzione_contrasto_ripetizione_e_fonte(colloquio_atti):
    ask, current, _, _ = colloquio_atti
    ctx = ask("Leggi documento due")["context"]
    ctx = ask("Buongiorno Lex", ctx)["context"]
    result = ask("Sì grazie", ctx)
    assert "trenta" in result["text"] and "dieci" in result["text"]
    result = ask("No, non l’udienza, intendevo il deposito", result["context"])
    assert "dieci" in result["text"] and "trenta" not in result["text"]
    assert "dieci" in ask("Non ho sentito", result["context"])["text"]
    current.body += " Nuova versione."
    assert "cambiato" in ask("Me lo ripeti?", result["context"])["text"]


def test_modello_suggerisce_soltanto_e_chiede_conferma(colloquio_atti, monkeypatch):
    from web.services import lex_filo_dialogo as filo
    ask, _, _, _ = colloquio_atti
    ctx = ask("Leggi documento due")["context"]
    phrase = "Mi sfugge il margine che abbiamo per muoverci"
    monkeypatch.setattr(filo, "_proposta", lambda *args: "termini")
    prompt = ask(phrase, ctx)
    assert "termine" in prompt["text"] and "dieci" not in prompt["text"]
    assert "dieci" in ask("Esatto", prompt["context"])["text"]
    assert "dieci" not in ask("No", prompt["context"])["text"]
    monkeypatch.setattr(filo, "_proposta", lambda *args: "Scade venerdì")
    assert "venerdì" not in ask(phrase, ctx)["text"]

    def offline(*args):
        raise TimeoutError

    monkeypatch.setattr(filo, "_proposta", offline)
    result = ask(phrase, ctx)
    assert "dieci" in ask("Il termine", result["context"])["text"]


def test_colloquio_modalita_e_scadenza(colloquio_atti):
    ask, current, _, access = colloquio_atti
    current.body = ("Decreto. DISPONE che l’udienza già fissata sia sostituita dal deposito di note scritte; "
                    "ASSEGNA alle parti termine perentorio sino alla data della predetta udienza.")
    assert "Buongiorno" in ask("Buongiorno Lex, mi dai una mano?", opened="")["text"]
    assert "cognome" in ask("Una singola pratica, grazie", opened="")["text"]
    ctx = ask("Leggi documento due")["context"]
    answer = ask("Quindi dobbiamo andare in tribunale o bastano le note?", ctx)
    assert "sostituito" in answer["text"] and current.nome_portale in answer["source"]
    for q in ("Sì, grazie", "E per quando dobbiamo depositarle?"):
        due = ask(q, answer["context"])
        assert "termine perentorio" in due["text"]
    simple = ask("In parole semplici?", answer["context"])
    assert "al posto della comparizione" in simple["text"]
    assert current.nome_portale in ask("Qual è la fonte?", simple["context"])["source"]
    access["fascicolo"] = False
    assert "permessi" in ask("Sì", answer["context"])["text"]


def test_modalita_non_dedotta_da_richiesta(colloquio_atti):
    ask, current, _, _ = colloquio_atti
    current.body = "Ricorso. La parte chiede che l’udienza sia sostituita dal deposito di note scritte."
    ctx = ask("Leggi documento due")["context"]
    assert "non riesco" in ask("Serve andare in aula?", ctx)["text"]


@pytest.mark.parametrize("saluto", ["Grazie, buon lavoro", "Grazie mille, arrivederci"])
def test_congedo_dopo_lettura_chiude_contesto(colloquio_atti, saluto):
    ask, *_ = colloquio_atti
    answer = ask(saluto, ask("Leggi documento due")["context"])
    assert "A presto" in answer["text"]
    assert not answer["context"]


@pytest.mark.parametrize("anno", ["2020", "2098"])
def test_comparizione_su_rinvio(colloquio_atti, anno):
    ask, current, *_ = colloquio_atti
    current.body = f"Verbale. Il giudice RINVIA per la discussione all’udienza del 10 marzo {anno}."
    answer = ask("Dobbiamo ancora presentarci?", ask("Leggi documento due")["context"])
    assert anno in answer["text"]
    assert ("trascorsa" in answer["text"]) == (anno == "2020")


@pytest.mark.parametrize("q", ["A che ora si deposita?", "Quindi la data è confermata?", "Mi dai la fonte?"])
def test_chiarimento_dopo_discordanza(colloquio_atti, monkeypatch, q):
    from web.services import lex_lettura_atti as atti
    ask, current, _, access = colloquio_atti
    monkeypatch.setattr(atti, "controllo_ruolo", lambda *args: "Attenzione, numero di ruolo discordante.")
    ctx = ask("Leggi documento due")["context"]
    answer = ask(q, ctx)
    assert "discordante" in answer["text"] and "dieci" not in answer["text"]
    if "fonte" in q:
        assert current.nome_portale in answer["source"]
    access["fascicolo"] = False
    assert "permessi" in ask(q, ctx)["text"]


def test_deposito_impersonale_e_comando(colloquio_atti):
    ask, *_ = colloquio_atti
    ctx = ask("Leggi documento due")["context"]
    assert "dieci" in ask("A che ora si deposita?", ctx)["text"]
    assert "Non ho modificato" in ask("Deposita le note", ctx)["text"]


def test_ricontrolla_discordanza_dopo_rettifica(colloquio_atti, monkeypatch):
    from web.services import lex_lettura_atti as atti
    ask, current, *_ = colloquio_atti
    monkeypatch.setattr(atti, "controllo_ruolo", lambda *args: "Attenzione, numero di ruolo discordante.")
    ctx = ask("Leggi documento due")["context"]
    monkeypatch.setattr(atti, "controllo_ruolo", lambda *args: "")
    answer = ask("Mi dai la fonte?", ctx)
    assert "Riapra" in answer["text"] and not answer["source"]
    current.eliminato_il = "2026-03-01"
    assert "disponibile" in ask("La data è confermata?", ctx)["text"]


# Processo civile, trattazione scritta e fissazione di udienza, art. 127-ter c.p.c.
# Formula di riferimento, G.U. consultata il 15/12/2026
# https://www.gazzettaufficiale.it/eli/gu/2026/12/05/141/p2/pdf#page=46
# Gli orari, gli inviti e le date sono varianti sintetiche per distinguere le clausole.
@pytest.mark.parametrize("orario", [
    "Le undici e trenta sono tassative?", "Ma le 11:30 sono vincolanti?",
    "È un orario obbligatorio?", "È solo un invito?",
])
def test_orario_e_rettifica_non_ripetono_il_termine(colloquio_atti, orario):
    ask, current, _, _ = colloquio_atti
    current.body = ("Decreto. Il giudice DISPONE la sostituzione con note scritte; "
                    "ASSEGNA alle parti termine perentorio sino alla data della predetta udienza; "
                    "INVITA i difensori al deposito entro le ore 11.30 del giorno di scadenza.")
    start = ask("Leggi Ordinanza note scritte.pdf.p7m")
    due = ask("Entro quando dobbiamo depositare le note?", start["context"])
    hour = ask(orario, due["context"])
    assert "perentorio" in due["text"]
    assert hour["text"] != due["text"] and "11:30" in hour["text"]
    assert "invito" in hour["text"] and "perentorio" in hour["text"]
    assert "INVITA i difensori" in ask("Mi dai la fonte?", hour["context"])["text"]
    correction = ask("No, intendevo il termine per le note", hour["context"])
    assert "perentorio" in correction["text"] and "11:30" not in correction["text"]
    assert "fissazione" in correction["text"]
    assert "ASSEGNA" in ask("Dove sta scritto?", correction["context"])["text"]


def test_orario_anche_nel_termine_non_ridotto_a_invito(colloquio_atti):
    ask, current, _, _ = colloquio_atti
    current.body = ("P.Q.M. ASSEGNA termine perentorio entro le ore 15:00 del 23/05/2032; "
                    "INVITA i difensori al deposito entro le ore 11.30.")
    start = ask("Leggi Ordinanza note scritte.pdf.p7m")
    hour = ask("Le quindici sono tassative?", start["context"])
    assert "15:00" in hour["text"] and "perentorio" in hour["text"]


def test_domanda_orario_senza_termine_assegnato(colloquio_atti):
    ask, current, _, _ = colloquio_atti
    current.body = "P.Q.M. DISPONE lo scambio di note; INVITA i difensori al deposito entro le ore 11.30."
    start = ask("Leggi Ordinanza note scritte.pdf.p7m")
    hour = ask("Le 11:30 sono tassative?", start["context"])
    assert "invito" in hour["text"] and "termine assegnato" not in hour["text"]
    assert "non posso" in hour["text"].lower()


def test_fonte_invito_ricontrolla_il_documento(colloquio_atti):
    ask, current, _, _ = colloquio_atti
    current.body = "P.Q.M. DISPONE lo scambio di note; INVITA i difensori al deposito entro le ore 11.30."
    start = ask("Leggi Ordinanza note scritte.pdf.p7m")
    hour = ask("È solo un invito?", start["context"])
    current.body = "P.Q.M. Il giudice revoca il provvedimento."
    source = ask("Dove sta scritto?", hour["context"])
    assert "cambiato" in source["text"] and not source["source"] and not source["context"]


def test_rinvio_futuro_non_e_un_termine_di_deposito(colloquio_atti):
    ask, current, _, _ = colloquio_atti
    current.body = ("Verbale. La parte chiede un termine di quaranta giorni. "
                    "P.Q.M. Il giudice RINVIA l’udienza al 12/04/2094 ore 12:45.")
    start = ask("Leggi Ordinanza note scritte.pdf.p7m")
    hearing = ask("Quando si torna davanti al giudice?", start["context"])
    assert "12/04/2094" in hearing["text"] and "trascorsa" not in hearing["text"]
    due = ask("Entro quando dobbiamo depositare?", hearing["context"])
    assert "12/04/2094" not in due["text"] and "quaranta" not in due["text"]


def test_punto_vago_non_sostituisce_il_documento_con_la_pratica(colloquio_atti, monkeypatch):
    from web.services import lex_dialogo_professionale as dialogo

    ask, current, _, _ = colloquio_atti
    start = ask("Leggi documento due")
    decision = ask("E il giudice?", start["context"], opened="")
    assert "rigetta" in decision["text"]
    monkeypatch.setattr(dialogo, "resolve", lambda *_: ("Quadro pratica", "Fascicolo", {}))
    ctx = decision["context"]
    answers = set()
    for i, question in enumerate(("Quel punto là", "Quello di cui parlavo", "No, quell’altro punto")):
        reply = ask(question, ctx, opened="")
        assert not reply["source"] and reply["context"]
        assert bool(reply.get("pause_voice")) == (i == 2)
        answers.add(reply["text"])
        ctx = reply["context"]
    assert len(answers) == 3
    again = ask("Cosa ha deciso il giudice?", ctx, opened="")
    assert "rigetta" in again["text"] and current.nome_portale in again["source"]


def test_punto_esplicito_cambia_argomento(colloquio_atti, monkeypatch):
    from web.services import lex_dialogo_professionale as dialogo

    ask, _, _, _ = colloquio_atti
    start = ask("Leggi documento due")
    monkeypatch.setattr(dialogo, "resolve", lambda q, *_: (q, "Quadro di prova", {}))
    for question in ("A che punto siamo?", "A che punto è questa pratica?", "Facciamo il punto sul fascicolo"):
        assert ask(question, start["context"])["source"] == "Quadro di prova"


@pytest.mark.parametrize("question", [
    "Quali documenti ci sono nel fascicolo?", "Che atti abbiamo in questa pratica?",
    "Mi fai vedere i documenti del fascicolo?", "Cosa c’è tra gli atti?",
])
def test_elenco_naturale_e_scelta_stabile(colloquio_atti, question):
    ask, current, other, access = colloquio_atti
    start = ask("Leggi documento due")
    listing = ask(question, start["context"], opened="")
    assert listing["source"] == "Fascicolo · documenti"
    assert current.nome_portale in listing["text"] and other.nome_portale in listing["text"]
    current.data_caricamento = "2026-01-05"
    selected = ask("Leggi documento due", listing["context"], opened="")
    assert current.nome_portale in selected["source"] and "dieci" in selected["text"]
    access["fascicolo"] = False
    assert "permessi" in ask(question, start["context"], opened="")["text"]


def test_elenco_non_assorbe_un_riferimento_esplicito(colloquio_atti, monkeypatch):
    from web.services import lex_dialogo_professionale as dialogo

    ask, _, _, _ = colloquio_atti
    start = ask("Leggi documento due")
    monkeypatch.setattr(dialogo, "resolve", lambda q, *_: (q, "Altra ricerca", {}))
    other = ask("Quali documenti ci sono nel fascicolo RG 98765/2090?", start["context"])
    assert other["source"] == "Altra ricerca"


@pytest.mark.parametrize("choice", [
    "La seconda, per favore", "Scelgo la seconda", "Quella con RG 502/2092",
    "La numero due, grazie", "Direi la seconda, se possibile", "revoca",
])
def test_scelta_tra_pratiche_omonime(colloquio_atti, monkeypatch, choice):
    from types import SimpleNamespace
    from web.services import lex_colloquio_fonti as db

    ask, _, _, access = colloquio_atti
    cases = {
        str(i): SimpleNamespace(
            id=str(i), titolo="Collaudo Alfa", numero_rg=f"50{i}/2092", anno_rg=2092,
            nome_cliente="Alfa", controparte="", numero=str(i), tribunale="Ufficio di prova",
            stato=SimpleNamespace(value="ATTIVO"), oggetto=f"oggetto{i}", giudice="",
            depositi_pct=[], attivita=[],
        ) for i in (1, 2)
    }
    monkeypatch.setattr(db.helpers, "get_fascicoli", lambda: cases)
    monkeypatch.setattr(db, "cases", lambda *_: list(cases.values()))
    monkeypatch.setattr(db, "fascicolo_accessibile", lambda key, **_: key in cases and access["fascicolo"])
    listing = ask("Fascicolo Alfa", opened="")
    assert "501/2092" in listing["text"] and "502/2092" in listing["text"]
    assert "oggetto" not in listing["text"]
    if choice == "revoca":
        access["fascicolo"] = False
        denied = ask("La seconda, per favore", listing["context"], opened="")
        assert "permessi" in denied["text"] and not denied["source"] and not denied["context"]
    else:
        selected = ask(choice, listing["context"], opened="")
        assert "oggetto2" in selected["text"] and "oggetto1" not in selected["text"]


def test_scelta_cortese_fra_documenti(colloquio_atti):
    ask, current, _, _ = colloquio_atti
    listing = ask("Ultimi documenti")
    for question in ("Il secondo grazie", "Leggi il documento due per cortesia", "Il numero due, per favore"):
        result = ask(question, listing["context"])
        assert current.nome_portale in result["source"]


@pytest.mark.parametrize("separate", [True, False])
def test_invito_a_piu_punti_cita_anche_orario(colloquio_atti, separate):
    ask, current, _, _ = colloquio_atti
    assignment = "ASSEGNA termine perentorio per le note sino alla data della predetta udienza; "
    current.body = ("P.Q.M. DISPONE la sostituzione con note scritte; "
                    + (assignment if separate else "")
                    + "INVITA le parti a collaborare; INVITA i difensori a seguire queste indicazioni; "
                    + "usare un indice; " * 50
                    + "curare il deposito entro le ore 11.30 del giorno di scadenza.")
    start = ask("Leggi documento due")
    due = ask("Entro quando dobbiamo depositare le note?", start["context"])
    hour = ask("Le undici e trenta sono tassative?", due["context"])
    assert "11:30" in hour["text"] and "invito" in hour["text"]
    if separate:
        assert "perentorio" in hour["text"] and hour["text"] != due["text"]
    else:
        assert "non posso" in hour["text"].lower() and "termine assegnato" not in hour["text"]
    source = ask("Mi dai la fonte?", hour["context"])
    assert "INVITA i difensori" in source["text"] and "11.30" in source["text"]
    assert "INVITA le parti" not in source["text"]


def test_invito_non_assorbe_ordine_successivo():
    from web.services.lex_lettura_atti import _passaggio_invito

    assert not _passaggio_invito("P.Q.M. INVITA le parti a conciliare; ORDINA il deposito entro le ore 13.00.")


@pytest.fixture
def udienza_lex(colloquio_atti, monkeypatch):
    from datetime import datetime, timedelta
    from types import SimpleNamespace
    from web.services import lex_colloquio_studio as studio

    ask, _, _, access = colloquio_atti
    when = (datetime.now(studio.db.ROME) + timedelta(days=14)).replace(
        hour=11, minute=45, second=0, microsecond=0, tzinfo=None)
    event = SimpleNamespace(id="udienza-fittizia", id_fascicolo="caso-fittizio", id_cliente="",
                            procedimento="RG 42/2031", tribunale="Tribunale di prova", titolo="Udienza",
                            data_ora_dt=when, note=f"Rinvio d’ufficio. Decorrenza: {when:%d/%m/%Y ore %H:%M}.")
    rows = [event]
    monkeypatch.setattr(studio.db, "appointments", lambda start, end, hearing: list(rows) if hearing else [])
    monkeypatch.setattr(studio, "written_hearing", lambda e: getattr(e, "written", False))
    return ask, event, rows, access


def test_rinvio_agenda_e_fonte(udienza_lex):
    ask, event, _, _ = udienza_lex
    first = ask("Prossima udienza di questa pratica")
    assert "11:45" in first["text"]
    detail = ask("È un rinvio o una prima fissazione?", first["context"])
    assert "rinvio d’ufficio" in detail["text"] and detail["source"] == "Agenda"
    source = ask("Da dove ricavi questa data?", detail["context"])
    assert "agenda" in source["text"].lower() and "provvedimento" in source["text"]
    again = ask("L’udienza è stata rinviata?", source["context"])
    assert "rinvio" in again["text"] and len({detail["text"], source["text"], again["text"]}) == 3
    event.note = "Prima fissazione"
    changed = ask("È un rinvio?", again["context"])
    assert "prima fissazione" in changed["text"] and "d’ufficio" not in changed["text"]


@pytest.mark.parametrize("note", ["Istanza di rinvio", "Nessun rinvio", "Fissazione udienza",
                                  "Rinvio d’ufficio. Decorrenza: 01/01/2001 ore 11:45.",
                                  "Rinvio richiesto ma respinto", "Rinvio d’ufficio revocato"])
def test_rinvio_non_deducibile(udienza_lex, note):
    ask, event, _, _ = udienza_lex
    event.note = note
    first = ask("Quando è la prossima udienza?")
    answer = ask("È stata rinviata?", first["context"])
    assert "non distingue" in answer["text"] and answer["source"] == "Agenda"


@pytest.mark.parametrize("change", ["id", "fascicolo", "accesso", "note_scritte", "simultanee", "orario"])
def test_rinvio_ricontrolla_evento_e_accesso(udienza_lex, change):
    from copy import copy
    from datetime import timedelta

    ask, event, rows, access = udienza_lex
    if change == "simultanee":
        rows.append(copy(event))
        rows[-1].id = "seconda"
    first = ask("Prossima udienza di questa pratica")
    assert "11:45" in first["text"]
    if change == "id":
        event.id = "nuova"
    elif change == "fascicolo":
        event.id_fascicolo = "altro"
    elif change == "accesso":
        access["fascicolo"] = False
    elif change == "note_scritte":
        event.written = True
    elif change == "orario":
        event.data_ora_dt += timedelta(hours=1)
    result = ask("È un rinvio?", first["context"])
    assert "rinvio d’ufficio" not in result["text"] and "11:45" not in result["text"]
    assert any(word in result["text"] for word in ("permessi", "quale udienza", "ricontrollare"))


def test_rinvio_revoca_agenda_e_richiesta_di_modifica(udienza_lex, monkeypatch):
    from web.services import lex_colloquio_studio as studio

    ask, event, _, _ = udienza_lex
    first = ask("Quando è la prossima udienza?")
    change = ask("Sposta l’udienza", first["context"])
    assert "Non ho modificato nulla" in change["text"]
    monkeypatch.setattr(studio.db, "allowed", lambda permission: permission != "agenda.leggi")
    denied = ask("Da dove ricavi questa data?", first["context"])
    assert "permessi" in denied["text"] and "11:45" not in denied["text"]


def test_rinvio_non_ripete_dubbio_e_rilegge_nota(udienza_lex):
    ask, event, _, _ = udienza_lex
    event.note = "Richiesta di rinvio"
    first = ask("Quando è la prossima udienza?")
    detail = ask("È un rinvio?", first["context"])
    again = ask("È stata spostata?", detail["context"])
    assert detail["text"] != again["text"] and "solo la data" in again["text"]
    event.note = f"RINVIO D'UFFICIO. Decorrenza: {event.data_ora_dt:%d/%m/%Y ore %H:%M}."
    source = ask("Mi dai la fonte?", again["context"])
    assert "rinvio d’ufficio" in source["text"] and source["source"] == "Agenda"


@pytest.mark.parametrize("label", ["Evento", "Descrizione evento", "Evento e descrizione"])
def test_rinvio_campi_originali_agenda(udienza_lex, label):
    ask, event, _, _ = udienza_lex
    note = "Evento: RINVIO D'UFFICIO\nDescrizione evento: Rinvio d’ufficio." if label == "Evento e descrizione" else (
        f"{label}: RINVIO D'UFFICIO")
    event.note = f"Fonte: test interno\n{note}\nDecorrenza letta: {event.data_ora_dt.isoformat()}\nHash: fittizio"
    first = ask("Prossima udienza di questa pratica")
    follow = ask("È un rinvio o una prima fissazione?", first["context"])
    source = ask("Da dove ricavi questa data?", follow["context"])
    confirm = ask("L’udienza è stata rinviata?", source["context"])
    for result in (follow, source, confirm):
        assert result["source"] == "Agenda" and "rinvio d’ufficio" in result["text"]
        assert "11:45" in result["text"] and "fittizio" not in result["text"] and "test interno" not in result["text"]
    assert "provvedimento" in source["text"]
    assert len({result["text"] for result in (follow, source, confirm)}) == 3


@pytest.mark.parametrize("extra", ["Evento: Prima fissazione", "Descrizione evento: Richiesta di rinvio",
                                    "Decorrenza letta: 2001-01-01T11:45:00", "Decorrenza letta: ignota",
                                    "Rinvio revocato", "Termine proposto: deposito note"])
def test_rinvio_note_discordanti(udienza_lex, extra):
    ask, event, _, _ = udienza_lex
    event.note = f"Evento: RINVIO D'UFFICIO\nDecorrenza letta: {event.data_ora_dt.isoformat()}\n{extra}"
    first = ask("Prossima udienza di questa pratica")
    follow = ask("È un rinvio?", first["context"])
    assert "non distingue" in follow["text"] and "d’ufficio" not in follow["text"]


@pytest.mark.parametrize("reply", ["Sì, grazie", "No, grazie", "revoca"])
def test_rinvio_riconferme_alternate_e_proposta_documenti(udienza_lex, reply):
    ask, _, _, access = udienza_lex
    first = ask("Prossima udienza di questa pratica")
    result = first
    texts = []
    for q in ("È un rinvio o una prima fissazione?", "Da dove ricavi questa data?",
              "L’udienza è stata rinviata?", "Mi dai la fonte?", "Quindi è un rinvio d’ufficio?"):
        result = ask(q, result["context"])
        assert "rinvio d’ufficio" in result["text"] and "11:45" in result["text"]
        texts.append(result["text"])
    assert len(set(texts)) == len(texts)
    assert "documenti" in texts[-1] and "agenda" in texts[-1].lower()
    if reply == "revoca":
        access["fascicolo"] = False
        denied = ask("Sì", result["context"])
        assert "permessi" in denied["text"] and "Numero 1." not in denied["text"]
    elif reply.startswith("No"):
        declined = ask(reply, result["context"])
        assert "Numero 1." not in declined["text"] and "agenda" in declined["text"]
        assert "rinvio d’ufficio" in ask("È stata rinviata?", declined["context"])["text"]
    else:
        docs = ask(reply, result["context"])
        assert "Numero 1." in docs["text"] and "documenti" in docs["source"]
        assert "Altro provvedimento" in ask("Il primo", docs["context"])["source"]


def _solo_ripartenza(answer):
    """Il nuovo contesto dice soltanto che ci si è salutati e che cosa si sta chiedendo: nessun fascicolo né documento."""
    return set(_signed_dialogue_state(answer)) <= {"salutato", "repair"}


def _signed_dialogue_state(answer):
    from web.services.lex_colloquio_studio import context_signer

    return context_signer().loads(answer["context"]) if answer["context"] else {}


def _hearing_documents_offer(ask):
    """Arriva alla proposta tramite gli stessi turni HTTP dell'avvocato."""
    result = ask("Prossima udienza di questa pratica")
    for question in ("È un rinvio o una prima fissazione?", "Da dove ricavi questa data?",
                     "L’udienza è stata rinviata?", "Mi dai la fonte?", "Quindi è un rinvio d’ufficio?"):
        result = ask(question, result["context"])
    assert result["source"] == "Agenda" and "documenti" in result["text"]
    assert _signed_dialogue_state(result).get("hearing_documents") is True
    return result


@pytest.mark.parametrize("pause", [
    "Un attimo", "Aspetta", "Un momento", "Dammi un secondo", "Sì, ma aspetta",
    "Non ora", "Ne parliamo dopo", "Te lo spiego meglio",
    "Scusami, un attimo", "Un attimo, torno subito", "Torno subito",
    "Non ora, ne parliamo dopo", "Ok, dammi un attimo, per favore",
    "Per favore, aspetta un momento", "No, non adesso", "Sì, ma prima aspetta un momento",
])
def test_hearing_documents_pausa_conferma_e_lettura(udienza_lex, pause):
    ask, _, _, _ = udienza_lex
    offer = _hearing_documents_offer(ask)
    before = _signed_dialogue_state(offer)
    paused = ask(pause, offer["context"])
    after = _signed_dialogue_state(paused)
    assert after.get("hearing_documents") is True
    assert after["case"] == before["case"] and after["hearing_key"] == before["hearing_key"]
    assert "repair" not in after and not paused.get("pause_voice")
    assert paused["source"] == "" and "Numero 1." not in paused["text"]
    assert "Altro provvedimento" not in paused["text"] and "11:45" not in paused["text"]
    listing = ask("Sì", paused["context"], opened="")
    assert listing["source"] == "Fascicolo · documenti" and "Numero 1." in listing["text"]
    assert not _signed_dialogue_state(listing).get("hearing_documents")
    reading = ask("Il primo", listing["context"], opened="")
    assert "Altro provvedimento" in reading["source"] and "venti giorni" in reading["text"]


@pytest.mark.parametrize("resume", [
    "Eccomi", "Riprendiamo", "Riprendiamo da dove eravamo rimasti", "Continuiamo",
    "Eccomi, continuiamo", "Sì, riprendiamo", "Riprendiamo il discorso",
])
def test_hearing_documents_ripresa_richiede_ancora_conferma(udienza_lex, resume):
    ask, _, _, _ = udienza_lex
    offer = _hearing_documents_offer(ask)
    paused = ask("Un attimo", offer["context"])
    resumed = ask(resume, paused["context"], opened="")
    state = _signed_dialogue_state(resumed)
    assert state.get("hearing_documents") is True and "repair" not in state
    assert "documenti" in resumed["text"] and "?" in resumed["text"]
    assert resumed["source"] == "" and "Numero 1." not in resumed["text"]
    listing = ask("Sì, grazie", resumed["context"], opened="")
    assert listing["source"] == "Fascicolo · documenti" and "Numero 1." in listing["text"]


def test_hearing_documents_pause_ripetute_non_eseguono_o_ripetono_elenco(udienza_lex, monkeypatch):
    from web.services import lex_dialogo_professionale as dialogo

    ask, _, _, _ = udienza_lex
    history = dialogo.storico
    calls = []

    def tracked_history(kind, state, opened, offset=0):
        calls.append((kind, state.get("case")))
        return history(kind, state, opened, offset)

    monkeypatch.setattr(dialogo, "storico", tracked_history)
    result = _hearing_documents_offer(ask)
    for question in ("Un attimo", "Un attimo", "Aspetta", "Eccomi", "Riprendiamo"):
        result = ask(question, result["context"])
        state = _signed_dialogue_state(result)
        assert state.get("hearing_documents") is True and "repair" not in state
        assert not calls and "Numero 1." not in result["text"]
    listing = ask("Sì", result["context"])
    assert calls == [("documenti", "caso-fittizio")]
    repeated = ask("Sì", listing["context"])
    assert calls == [("documenti", "caso-fittizio")]
    assert "Numero 1." not in repeated["text"]
    assert not _signed_dialogue_state(repeated).get("hearing_documents")


@pytest.mark.parametrize("decline", ["No", "No, grazie", "Lascia stare"])
def test_hearing_documents_rifiuto_dopo_pausa_chiude_solo_proposta(udienza_lex, decline):
    ask, _, _, _ = udienza_lex
    offer = _hearing_documents_offer(ask)
    paused = ask("Un attimo", offer["context"])
    refused = ask(decline, paused["context"])
    assert "agenda" in refused["text"] and "Numero 1." not in refused["text"]
    state = _signed_dialogue_state(refused)
    assert not state.get("hearing_documents") and "repair" not in state
    late = ask("Sì", refused["context"])
    assert "Numero 1." not in late["text"] and late["source"] == ""
    hearing = ask("È stata rinviata?", refused["context"])
    assert hearing["source"] == "Agenda" and "rinvio d’ufficio" in hearing["text"]


@pytest.mark.parametrize("question", ["Cambia argomento", "Ripartiamo", "Arrivederci"])
def test_hearing_documents_reset_e_congedo_non_sono_riprese(udienza_lex, question):
    ask, _, _, _ = udienza_lex
    offer = _hearing_documents_offer(ask)
    paused = ask("Un attimo", offer["context"])
    closed = ask(question, paused["context"])
    state = _signed_dialogue_state(closed)
    assert not any(key in state for key in ("hearing_documents", "case", "hearing_key", "atto"))
    assert closed["source"] == ""
    late = ask("Sì", closed["context"])
    assert "Numero 1." not in late["text"] and late["source"] == ""


def test_hearing_documents_cambio_argomento_conserva_il_nuovo_tema(udienza_lex):
    ask, _, _, _ = udienza_lex
    offer = _hearing_documents_offer(ask)
    paused = ask("Un attimo", offer["context"])
    changed = ask("Prossimi appuntamenti dello studio", paused["context"])
    state = _signed_dialogue_state(changed)
    assert changed["source"] == "Agenda" and state["topic"] == "appuntamenti"
    assert not state.get("hearing_documents")
    late = ask("Sì", changed["context"])
    assert "Numero 1." not in late["text"] and late["source"] == ""


@pytest.mark.parametrize("question", [
    "Parliamo invece di prestazioni", "Un attimo fa pensavo ad altro",
])
def test_hearing_documents_chiarimento_non_riattiva_vecchia_proposta(udienza_lex, question):
    ask, _, _, _ = udienza_lex
    offer = _hearing_documents_offer(ask)
    # Il cambio non riconosciuto attraversa davvero Clarify e il gestore HTTP.
    # La pulizia di una sola copia locale del dict non basta in questo percorso.
    changed = ask(question, offer["context"])
    state = _signed_dialogue_state(changed)
    assert state.get("repair", {}).get("kind") == "topic"
    assert not state.get("hearing_documents")
    late = ask("Sì", changed["context"])
    assert "Numero 1." not in late["text"] and late["source"] == ""


@pytest.mark.parametrize("question", [
    "Un attimo, parliamo invece delle scadenze", "Sospensione dei termini",
])
def test_hearing_documents_frase_mista_e_termini_non_sono_pause(udienza_lex, question):
    ask, _, _, _ = udienza_lex
    offer = _hearing_documents_offer(ask)
    changed = ask(question, offer["context"])
    # La fixture non consente scadenziario. Una pausa erronea aggirerebbe il
    # normale controllo del nuovo argomento, lasciando viva la vecchia proposta.
    assert "permessi" in changed["text"] and changed["context"] == ""
    assert changed["source"] == "" and "Numero 1." not in changed["text"]
    assert "Numero 1." not in ask("Sì", changed["context"])["text"]


def test_hearing_documents_nuovo_rg_non_e_conferma(udienza_lex, monkeypatch):
    from web.services import lex_colloquio_fonti as db

    ask, _, _, _ = udienza_lex
    offer = _hearing_documents_offer(ask)
    queries = []

    def no_visible_cases(query="", client_id=""):
        queries.append((query, client_id))
        return []

    monkeypatch.setattr(db, "cases", no_visible_cases)
    changed = ask("Sì, però controlla il fascicolo RG 98765/2090", offer["context"])
    assert queries == [("98765", "")]
    assert "Non trovo una pratica visibile" in changed["text"]
    assert "Numero 1." not in changed["text"]
    assert not _signed_dialogue_state(changed).get("hearing_documents")
    assert "Numero 1." not in ask("Sì", changed["context"])["text"]


@pytest.mark.parametrize("permission", ["atto", "fascicolo"])
@pytest.mark.parametrize("reply", ["Sì", "Riprendiamo"])
def test_hearing_documents_revoca_durante_pausa(udienza_lex, permission, reply):
    ask, _, _, access = udienza_lex
    offer = _hearing_documents_offer(ask)
    paused = ask("Un attimo", offer["context"])
    access[permission] = False
    denied = ask(reply, paused["context"])
    assert "permessi" in denied["text"] and denied["source"] == "" and denied["context"] == ""
    assert "Altro provvedimento" not in denied["text"] and "11:45" not in denied["text"]
    assert "Numero 1." not in denied["text"]


def test_hearing_documents_revoca_agenda_preserva_accesso_documenti(udienza_lex, monkeypatch):
    from web.services import lex_colloquio_fonti as db

    ask, _, _, _ = udienza_lex
    offer = _hearing_documents_offer(ask)
    paused = ask("Un attimo", offer["context"])
    allowed = db.allowed
    monkeypatch.setattr(db, "allowed", lambda permission: permission != "agenda.leggi" and allowed(permission))
    resumed = ask("Riprendiamo", paused["context"])
    assert _signed_dialogue_state(resumed).get("hearing_documents") is True
    assert "11:45" not in resumed["text"] and resumed["source"] == ""
    listing = ask("Sì", resumed["context"])
    assert listing["source"] == "Fascicolo · documenti" and "Numero 1." in listing["text"]


@pytest.mark.parametrize("identity", ["utente", "studio"])
@pytest.mark.parametrize("reply", ["Sì", "Riprendiamo"])
def test_hearing_documents_contesto_non_trasferibile(udienza_lex, identity, reply):
    ask, _, _, access = udienza_lex
    offer = _hearing_documents_offer(ask)
    paused = ask("Un attimo", offer["context"])
    access[identity] = "altro"
    rejected = ask(reply, paused["context"])
    # Dal 2.502.26 un contesto non valido riparte da capo, senza rimproveri: nulla di quanto si era letto può restare.
    assert rejected["source"] == "" and _solo_ripartenza(rejected)
    assert "Numero 1." not in rejected["text"] and "Altro provvedimento" not in rejected["text"]


@pytest.mark.parametrize("invalid", ["firma", "scadenza"])
def test_hearing_documents_token_alterato_o_scaduto(udienza_lex, monkeypatch, invalid):
    from time import time

    from itsdangerous.timed import TimestampSigner

    ask, _, _, _ = udienza_lex
    clock = [int(time())]
    monkeypatch.setattr(TimestampSigner, "get_timestamp", lambda self: clock[0])
    offer = _hearing_documents_offer(ask)
    paused = ask("Un attimo", offer["context"])
    token = paused["context"]
    if invalid == "firma":
        payload, signature = token.rsplit(".", 1)
        token = payload + "." + ("A" if signature[0] != "A" else "B") + signature[1:]
    else:
        clock[0] += 901
    rejected = ask("Sì", token)
    # Dal 2.502.26 un contesto non valido riparte da capo, senza rimproveri: nulla di quanto si era letto può restare.
    assert rejected["source"] == "" and _solo_ripartenza(rejected)
    assert "Numero 1." not in rejected["text"]


@pytest.mark.parametrize("change", ["testo", "nome", "ordine", "rimosso"])
def test_hearing_documents_rilegge_fonti_correnti_dopo_pausa(udienza_lex, colloquio_atti, change):
    ask, _, _, _ = udienza_lex
    _, current, other, _ = colloquio_atti
    offer = _hearing_documents_offer(ask)
    paused = ask("Un attimo", offer["context"])
    old_name = other.nome_portale
    expected = other
    if change == "testo":
        other.body += " Aggiornamento di collaudo dopo la pausa."
    elif change == "nome":
        other.nome_portale = "Provvedimento aggiornato.pdf"
    elif change == "ordine":
        current.data_caricamento = "2026-01-05"
        expected = current
    else:
        other.eliminato_il = "2026-12-15"
        expected = current
    listing = ask("Sì", paused["context"], opened="")
    assert listing["source"] == "Fascicolo · documenti"
    assert f"Numero 1. {expected.nome_portale}" in listing["text"]
    if change in {"nome", "rimosso"}:
        assert old_name not in listing["text"]
    reading = ask("Il primo", listing["context"], opened="")
    assert expected.nome_portale in reading["source"]
    if change == "testo":
        assert "Aggiornamento di collaudo dopo la pausa" in reading["text"]
    elif change in {"ordine", "rimosso"}:
        assert "dieci giorni" in reading["text"] and "venti giorni" not in reading["text"]


def test_hearing_documents_pausa_senza_proposta_non_crea_consenso(colloquio_atti):
    ask, _, _, _ = colloquio_atti
    result = {"context": ""}
    for question in ("Un attimo", "Eccomi", "Sì"):
        result = ask(question, result["context"])
        assert not _signed_dialogue_state(result).get("hearing_documents")
        assert "Numero 1." not in result["text"] and result["source"] == ""
