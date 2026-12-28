"""La segretaria al telefono: dal parlato trascritto all'azione di Lex AI, con la conferma a voce.

Ogni prova passa dall'endpoint reale del colloquio (``POST /api/dashboard/lex-colloquio``) con un motore di Lex AI
finto che registra i comandi ricevuti e «scrive» solo quando riceve un comando di conferma: così si vede che nessuna
scrittura parte senza la conferma esplicita detta a voce.
"""
from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

import pytest

NONCE = "0123456789abcdef01234567"
RADICE = Path(__file__).resolve().parents[1]


class LexFinto:
    """Risponde come i gestori nativi di Lex AI: propone, e scrive soltanto alla conferma con il codice monouso."""

    def __init__(self):
        self.comandi: list[str] = []
        self.scritture: list[str] = []
        self.aperti: list[str] = []

    @staticmethod
    def _proposta(titolo, campi, etichetta, prompt, *, dichiarata=True, nella_scheda=False):
        voce = {"label": etichetta, "prompt": f"{prompt} {NONCE}"}
        if dichiarata:
            voce["requires_confirmation"] = True
        scheda = {"type": "client_card", "title": titolo, "fields": [{"label": k, "value": v} for k, v in campi.items()]}
        if nella_scheda:
            scheda["actions"] = [voce]
            return "Verifica i dati prima di confermare.", [scheda]
        return "Verifica i dati prima di confermare.", [scheda, {"type": "actions", "items": [voce]}]

    def __call__(self, domanda, stato, aperto=""):
        self.comandi.append(domanda)
        self.aperti.append(aperto)
        d = domanda.lower()
        if re.fullmatch(r"(?:conferma|esegui decisione) .*[a-f0-9]{24}", d) or re.match(r"registra \d+ minuti", d):
            self.scritture.append(domanda)
            return "Operazione eseguita.", []
        if d.startswith(("crea un appuntamento", "crea un promemoria", "crea un’udienza")):
            titolo = re.search(r"“(.+?)”", domanda)[1]
            quando = re.search(r"il (\d\d/\d\d/\d{4}) alle (\d\d:\d\d)", domanda)
            iso = f"{quando[1][6:]}-{quando[1][3:5]}-{quando[1][:2]}T{quando[2]}"
            return self._proposta(titolo, {"Data e ora": iso}, "Conferma creazione appuntamento", "Conferma creazione appuntamento")
        if d.startswith("crea una scadenza"):
            return self._proposta(re.search(r"“(.+?)”", domanda)[1], {"Scadenza": "2027-01-15"},
                                  "Conferma creazione scadenza", "Conferma creazione scadenza")
        if d.startswith("aggiungi alle mie note"):
            return self._proposta("Le mie note", {"Nota da aggiungere": re.search(r"“(.+?)”", domanda)[1]},
                                  "Conferma nuova nota", "Conferma nuova nota")
        if d.startswith("elimina la mia nota id"):
            return self._proposta("Le mie note", {"Nota da eliminare": "Comprare le marche da bollo"},
                                  "Conferma eliminazione nota", "Conferma eliminazione nota")
        if d.startswith("correggi nel documento id"):
            prima, dopo = re.search(r"il testo «(.+?)» con «(.+?)»", domanda).groups()
            return self._proposta("Diffida Rossi.docx", {"Fascicolo": "Rossi c. Beta", "Testo attuale": prima, "Testo proposto": dopo},
                                  "Conferma correzione documento", "Conferma correzione documento", nella_scheda=True)
        if d.startswith("aggiungi in chat la nota"):
            # Come lex/http_modifica_dati_fascicolo.py: pulsante con il codice ma senza «requires_confirmation».
            return self._proposta("Rossi c. Beta", {"Nota da aggiungere": re.search(r"“(.+?)”", domanda)[1]},
                                  "Conferma aggiornamento dati", "Conferma aggiornamento dati fascicolo", dichiarata=False)
        if d.startswith("prepara una bozza"):
            return "Bozza pronta nel compositore.", [{"type": "actions", "items": [
                {"label": "Apri il compositore PEC", "href": "/email/componi?bozza=1"}]}]
        if d.startswith("invia una"):
            # Come lex/http_invia_messaggio_telefono.py: «Conferma invio PEC» senza «requires_confirmation».
            return self._proposta("Rossi Mario", {"Destinatario": "mario.rossi@pec.example", "Oggetto": "Aggiornamento pratica",
                                                  "Testo": "L’udienza è fissata per il 13 gennaio"},
                                  "Conferma invio PEC", "Conferma invio messaggio posta", dichiarata=False)
        if d.startswith(("elimina l", "cancella l")) and "appuntamento" in d:
            return self._proposta("Incontro con Rossi", {"Data e ora": "2026-12-19T10:00"},
                                  "Conferma eliminazione appuntamento", "Conferma eliminazione appuntamento")
        if "cestino" in d or "elimina definitivamente" in d:
            # Come lex/http_cestino_documenti.py: il pulsante sta dentro la scheda.
            return self._proposta("Sposta nel cestino", {"Fascicolo": "Rossi c. Beta", "Documento": "ricorso.pdf",
                                                         "ID documento": "D9"},
                                  "Conferma sposta nel cestino", "Conferma operazione cestino", nella_scheda=True)
        if d.startswith("sostituisci nella bozza dei prossimi passi"):
            prima, dopo = re.search(r"il testo «(.+?)» con «(.+?)»", domanda).groups()
            return self._proposta("Diffida", {"Testo attuale": prima, "Testo proposto": dopo},
                                  "Conferma sostituzione nella bozza", "Conferma sostituzione testo bozza", nella_scheda=True)
        if d.startswith("preparami") and "diffida" in d:
            return ("Template individuato: Diffida (STR_DIFF_001).\nCliente: Rossi Mario.\nControparte: Beta S.r.l..\n"
                    "Conformità: block, affidabilità 0.49.\nNessuna bozza è stata salvata: il gate bloccante richiede correzioni.\n\n"
                    "**Dati da completare**\n- fatti e inadempimento contestato: non presente nel fascicolo.\n"
                    "- termine (es. quindici giorni): non presente nel fascicolo.\n\n**Da dove vengono i dati**\n- Cliente: Rossi Mario"), []
        if d.startswith("preparami"):
            return ("Template individuato: Procura alle liti (CIV_PROC_001).\nCliente: Rossi Mario.\nControparte: Beta S.r.l..\n"
                    "Conformità: ok, affidabilità 0.94.\nNessuna bozza è stata salvata senza conferma esplicita.\n\n"
                    "**Dati da completare**\n- Nessuno: tutti i dati dell'atto risultano dal fascicolo.\n",
                    [{"type": "actions", "items": [{"label": "Salva bozza nel fascicolo",
                                                    "prompt": "Salva la bozza di procura nel fascicolo id F1 per il cliente id C1"}]}])
        if d.startswith("salva la bozza"):
            return self._proposta("Procura alle liti", {}, "Conferma salvataggio procura", "Conferma salvataggio procura", nella_scheda=True)
        if d.startswith("qual è il testo dell'articolo 5 d.lgs. 28/2010"):
            return ("**Art. 5 D.Lgs. 28/2010** — testo dall'archivio Normattiva di IUSENTRA (importato il 11/10/2026):\n\n"
                    "> Art. 5. (Condizione di procedibilità) [AVVISO: vedi note.] 1. Chi intende esercitare in giudizio un'azione "
                    "è tenuto a esperire la mediazione. 2. L'esperimento del procedimento di mediazione è condizione di "
                    "procedibilità della domanda ((introduttiva del giudizio)) . 2-bis. Quando l'esperimento è condizione. "
                    "3. Per assolvere alla condizione le parti possono: a) altro. (171) ----------- AGGIORNAMENTO (171) Nota.\n\n"
                    "Fonte ufficiale: https://www.normattiva.it/uri-res/N2Ls?urn:nir:stato:decreto.legislativo:2010-03-04;28~art5"), []
        if d.startswith("qual è il testo dell'articolo 2043 codice civile"):
            return ("**art. 2043 c.c. — Risarcimento per fatto illecito**: testo vigente dall'archivio Normattiva di IUSENTRA.\n\n"
                    "> Art. 2043. (Risarcimento per fatto illecito). Qualunque fatto doloso o colposo, che cagiona ad altri un danno "
                    "ingiusto, obbliga colui che ha commesso il fatto a risarcire il danno.\n\nFonte ufficiale: "
                    "https://www.normattiva.it/uri-res/N2Ls?urn:nir:stato:regio.decreto:1942-03-16;262~art2043"), []
        if d.startswith("qual è il testo dell'articolo 183 codice di procedura civile"):
            return ("**art. 183 c.p.c.**: testo vigente.\n\n> Art. 183. (Prima comparizione) All'udienza le parti devono comparire. "
                    "Il giudice interroga liberamente le parti."), []
        if d.startswith("qual è il testo"):
            return ("Il testo dell'articolo non è stato reperito nella consultazione Normattiva eseguita, quindi non lo riporto: "
                    "non ricostruisco a memoria il testo di una norma. https://www.normattiva.it/uri-res/N2Ls?urn:x"), []
        return "Risposta di Lex AI.", []


@pytest.fixture
def chiamata(monkeypatch, tmp_path):
    from flask import Flask, g

    from web.blueprints.topbar import topbar
    from web.services import lex_colloquio_comandi as comandi
    from web.services import lex_colloquio_fonti as fonti
    from web.services import lex_colloquio_ponte as ponte

    lex = LexFinto()
    pratica = SimpleNamespace(id="F1", titolo="Rossi c. Beta", numero_rg="12", anno_rg=2026, rg_completo="12/2026",
                              numero="001", tribunale="Tribunale di Bari", id_cliente="C1",
                              documenti=[SimpleNamespace(id="D9", nome="ricorso.pdf", data_caricamento="2026-12-01T10:00:00",
                                                         eliminato_il="")])
    monkeypatch.setattr(ponte, "risposta_di_lex", lex)
    monkeypatch.setattr(comandi, "fascicolo_unico", lambda nome: ("F1", "") if "rossi" in nome.lower() else
                        ("", f"Non trovo una pratica «{nome}». Mi dice il cliente o il numero di ruolo?"))
    monkeypatch.setattr(fonti, "case_by_id", lambda chiave: pratica if chiave == "F1" else None)
    monkeypatch.setattr("web.helpers.get_clienti", lambda: SimpleNamespace(
        tutti=lambda: [SimpleNamespace(id="C1", nome_completo="Rossi Mario")]), raising=False)
    app = Flask(__name__)
    app.secret_key = "solo-collaudo"
    app.config.update(TESTING=True, LEX_COLLOQUIO_PONTE_LEX_AI=True)
    app.register_blueprint(topbar)

    @app.before_request
    def _identita():
        g.utente_corrente = SimpleNamespace(id="avv", username="avv", nome_completo="Mario Bianchi", ruolo="AVVOCATO",
                                            ha_permesso=lambda permesso: True)
        g.tenant = SimpleNamespace(id="studio", slug="studio")
        g.data_paths = {"STUDIO_DB": str(tmp_path / "studio" / "studio.db")}

    with app.test_client() as client:
        with client.session_transaction() as sessione:
            sessione["_csrf_token"] = "fixture"
        contesto = {"valore": ""}

        def dico(frase, aperto="", **altro):
            risposta = client.post("/api/dashboard/lex-colloquio", headers={"X-CSRF-Token": "fixture"},
                                   json={"question": frase, "context": contesto["valore"], "opened": aperto,
                                         "username": "avv", "tenant": "studio", **altro})
            assert risposta.status_code == 200, risposta.get_data(as_text=True)
            esito = risposta.get_json()
            assert esito["ok"] and esito.get("source") != "Verifica non riuscita", esito
            contesto["valore"] = esito.get("context", "")
            return esito

        def aggiungi(**voci):
            from web.services.lex_colloquio_studio import context_signer

            with app.test_request_context():
                _identita()
                firma = context_signer()
                contesto["valore"] = firma.dumps(dict(firma.loads(contesto["valore"]), **voci))

        def stato():
            from web.services.lex_colloquio_studio import context_signer

            with app.test_request_context():
                _identita()
                return context_signer().loads(contesto["valore"]) if contesto["valore"] else {}

        yield SimpleNamespace(dico=dico, lex=lex, stato=stato, aggiungi=aggiungi, app=app, nuova=lambda: contesto.update(valore=""),
                              pratica=pratica, identita=_identita)


# ---------------------------------------------------------------- apertura
def test_apertura_della_chiamata_dall_endpoint(chiamata, monkeypatch):
    from web.services import lex_colloquio_fonti as fonti
    from web.services import lex_segretaria as segretaria

    monkeypatch.setattr(fonti, "appointments", lambda *a: iter(range(2)))
    monkeypatch.setattr(fonti, "deadlines", lambda *a: iter(()))
    esito = chiamata.dico("Apertura della chiamata", apertura=True)
    assert re.fullmatch(r"(Buongiorno|Buon pomeriggio|Buonasera), Avvocato Bianchi\. Come posso esserle utile\? "
                        r"(Oggi|Domani) ha due udienze: vuole che gliele legga\?", esito["text"])
    assert esito["voice"] == esito["text"] and chiamata.lex.comandi == []
    assert chiamata.stato()["offerta"].startswith("Che impegni ho")
    # «No, grazie» all'offerta: nessuna ricerca, solo la disponibilità.
    assert chiamata.dico("no grazie")["text"] == "Va bene. Mi dica pure come posso esserle utile."
    assert segretaria.risposta_all_offerta("sì, grazie", "Che impegni ho oggi?") == ("Che impegni ho oggi?", "")
    assert segretaria.risposta_all_offerta("legga pure", "Che impegni ho oggi?") == ("Che impegni ho oggi?", "")
    assert segretaria.risposta_all_offerta("fissami un appuntamento", "Che impegni ho oggi?") == ("fissami un appuntamento", "")


def test_al_saluto_risponde_come_al_telefono(chiamata):
    assert re.fullmatch(r"(Buongiorno|Buon pomeriggio|Buonasera), Avvocato Bianchi\. Mi dica pure\.", chiamata.dico("Buongiorno")["text"])
    assert chiamata.lex.comandi == []


# ---------------------------------------------------------------- capacità che scrivono: proposta, conferma, scrittura
SCRITTURE = [
    # (capacità, frase detta, pratica aperta, comando atteso per Lex AI, tipo di conferma, conferma valida, cosa ripete)
    ("appuntamento", "Fissami un appuntamento con Mario Rossi domani alle 16", "",
     r"crea un appuntamento “Incontro con Mario Rossi” il \d\d/\d\d/\d{4} alle 16:00; cliente C1", "scrittura", "sì, confermo",
     "Incontro con Mario Rossi"),
    ("scadenza", "Segnami una scadenza per il deposito della memoria entro il 15 gennaio nella pratica Rossi", "",
     r"crea una scadenza “Deposito della memoria” per il 15/01/\d{4}; fascicolo F1", "scrittura", "confermo", "Deposito della memoria"),
    ("nota sul fascicolo", "Prendi nota su questa pratica: sentire la cliente per i documenti mancanti", "F1",
     r"aggiungi in chat la nota “Sentire la cliente per i documenti mancanti” al fascicolo id F1", "scrittura", "sì, salva",
     "«Sentire la cliente per i documenti mancanti». Confermo?"),
    ("nota con il nome della pratica", "Annota sulla pratica Rossi che bisogna chiamare il CTU", "",
     r"aggiungi in chat la nota “Bisogna chiamare il CTU” al fascicolo id F1", "scrittura", "sì", "Bisogna chiamare il CTU"),
    ("eliminazione appuntamento", "Elimina l'appuntamento con Rossi di domani", "",
     r"[Ee]limina l'appuntamento con Rossi di domani", "eliminazione", "confermo l'eliminazione", "Elimino «Incontro con Rossi»"),
    ("cestino documenti", "Sposta nel cestino il documento ricorso.pdf del fascicolo Rossi", "",
     r"sposta nel cestino il documento id D9", "eliminazione", "sì, elimina", "Sposto nel cestino il documento «ricorso"),
    ("eliminazione documento a voce", "Elimina il documento ricorso", "F1",
     r"sposta nel cestino il documento id D9", "eliminazione", "confermo l'eliminazione", "Sposto nel cestino il documento «ricorso"),
]


@pytest.mark.parametrize("capacita, frase, aperto, comando, tipo, conferma, ripete", SCRITTURE, ids=[s[0] for s in SCRITTURE])
def test_scrittura_solo_dopo_conferma_esplicita(chiamata, capacita, frase, aperto, comando, tipo, conferma, ripete):
    proposta = chiamata.dico(frase, aperto)
    assert re.fullmatch(comando, chiamata.lex.comandi[-1]), chiamata.lex.comandi
    assert chiamata.lex.scritture == [], "la richiesta non deve scrivere: deve solo proporre"
    stato = chiamata.stato()
    assert stato["conferma_lex"].endswith(NONCE) and stato["conferma_tipo"] == tipo
    # La segretaria ripete che cosa farà e chiede la conferma.
    assert ripete in proposta["voice"] or ripete in proposta["text"], proposta
    attesa = {"scrittura": "Confermo?", "eliminazione": "dica «confermo l’eliminazione»", "invio": "dica «confermo l’invio»"}[tipo]
    assert attesa in proposta["voice"]
    # Un «ok» o un intercalare non confermano: la proposta resta in sospeso e nulla viene scritto.
    inviati = len(chiamata.lex.comandi)
    for vago in ("ok", "perfetto", "mh", "vai", "ok grazie"):
        richiamo = chiamata.dico(vago, aperto)
        assert "conferma esplicita" in richiamo["text"], (vago, richiamo)
        assert chiamata.lex.scritture == [] and len(chiamata.lex.comandi) == inviati
        assert chiamata.stato()["conferma_lex"].endswith(NONCE)
    if tipo != "scrittura":
        # Per eliminazioni e invii non basta nemmeno un sì generico.
        for generico in ("sì", "confermo", "va bene", "sì, salva"):
            assert "conferma esplicita" in chiamata.dico(generico, aperto)["text"]
            assert chiamata.lex.scritture == [] and chiamata.stato()["conferma_lex"].endswith(NONCE)
    chiamata.dico(conferma, aperto)
    assert len(chiamata.lex.scritture) == 1 and chiamata.lex.scritture[0].endswith(NONCE)
    assert "conferma_lex" not in chiamata.stato()


@pytest.mark.parametrize("frase, aperto", [(s[1], s[2]) for s in SCRITTURE], ids=[s[0] for s in SCRITTURE])
def test_annulla_non_scrive(chiamata, frase, aperto):
    chiamata.dico(frase, aperto)
    assert chiamata.dico("annulla", aperto)["text"] == "Va bene, non ho fatto nulla."
    assert chiamata.lex.scritture == [] and "conferma_lex" not in chiamata.stato()
    # Una conferma tardiva non trova più nulla da confermare.
    chiamata.dico("sì, confermo", aperto)
    assert chiamata.lex.scritture == []


def test_nota_generale_va_nella_raccolta_delle_note_con_conferma(chiamata):
    proposta = chiamata.dico("Prendi nota: comprare le marche da bollo")
    assert chiamata.lex.comandi == ["aggiungi alle mie note “Comprare le marche da bollo”"]
    assert "Aggiungo alle sue note: «Comprare le marche da bollo». Confermo?" in proposta["voice"] and chiamata.lex.scritture == []
    assert "conferma esplicita" in chiamata.dico("ok")["text"] and chiamata.lex.scritture == []
    chiamata.dico("sì, salva")
    assert chiamata.lex.scritture == [f"Conferma nuova nota {NONCE}"]


def test_bozza_di_atto_con_anagrafica_letta_in_sintesi_e_salvata_solo_con_conferma(chiamata):
    bozza = chiamata.dico("Preparami una procura alle liti per questa pratica", "F1")
    assert chiamata.lex.comandi[0] == "Preparami una procura alle liti per il cliente di questo fascicolo"
    assert chiamata.lex.aperti[0] == "F1"
    # La richiesta di salvataggio prepara solo la conferma monouso: nessuna scrittura.
    assert chiamata.lex.comandi[1].startswith("Salva la bozza di procura nel fascicolo id F1") and chiamata.lex.scritture == []
    assert "Ho preparato la bozza «Procura alle liti» per Rossi Mario contro Beta S.r.l." in bozza["text"]
    assert "Tutti i dati dell’atto risultano dal fascicolo" in bozza["text"] and "Dica «sì, salva»" in bozza["text"]
    assert "conferma esplicita" in chiamata.dico("ok", "F1")["text"] and chiamata.lex.scritture == []
    chiamata.dico("sì, salva", "F1")
    assert chiamata.lex.scritture == [f"Conferma salvataggio procura {NONCE}"]


def test_bozza_di_atto_bloccata_dice_cosa_manca_e_non_salva(chiamata):
    assert "Per quale pratica preparo una diffida" in chiamata.dico("Preparami una diffida")["text"]
    bozza = chiamata.dico("Rossi")
    assert chiamata.lex.comandi == ["Preparami una diffida per il cliente di questo fascicolo"] and chiamata.lex.aperti == ["F1"]
    assert "Restano da completare: fatti e inadempimento contestato; termine (es. quindici giorni)" in bozza["text"]
    assert "Non ho salvato nulla" in bozza["text"] and "conferma_lex" not in chiamata.stato()
    assert chiamata.lex.scritture == []


def test_email_e_pec_bozza_riletta_e_invio_solo_con_conferma_ripetuta(chiamata):
    bozza = chiamata.dico("Scrivi una PEC a Mario Rossi con oggetto aggiornamento pratica dicendo che l'udienza è fissata per il 13 gennaio")
    # Il nome detto diventa quello dell'anagrafica; la bozza si rilegge per intero e non parte.
    assert chiamata.lex.comandi == ["prepara una bozza pec al cliente Rossi Mario oggetto “Aggiornamento pratica” "
                                    "testo “L'udienza è fissata per il 13 gennaio”"]
    for parte in ("Ho preparato la PEC per Rossi Mario", "Oggetto: Aggiornamento pratica", "Testo: L'udienza è fissata per il 13 gennaio",
                  "non l’ho inviata"):
        assert parte in bozza["text"], bozza["text"]
    assert chiamata.lex.scritture == [] and "conferma_lex" not in chiamata.stato()
    proposta = chiamata.dico("inviala")
    assert chiamata.lex.comandi[-1].startswith("invia una pec al cliente Rossi Mario oggetto “Aggiornamento pratica”")
    assert chiamata.stato()["conferma_tipo"] == "invio" and chiamata.lex.scritture == []
    for parte in ("Sto per inviare la PEC a mario", "oggetto: Aggiornamento pratica", "dica «confermo l’invio»"):
        assert parte in proposta["voice"], proposta["voice"]
    for non_basta in ("sì", "ok", "va bene", "confermo", "sì grazie", "perfetto", "certo"):
        richiamo = chiamata.dico(non_basta)
        assert "non invio nulla senza una conferma esplicita" in richiamo["text"], (non_basta, richiamo)
        assert chiamata.lex.scritture == []
    chiamata.dico("confermo l'invio")
    assert chiamata.lex.scritture == [f"Conferma invio messaggio posta {NONCE}"]


def test_correzione_di_una_bozza_con_conferma_e_versione_precedente(chiamata, monkeypatch):
    testo = "<p>Si diffida il <b>Ministero dell&#x27;Istruzione</b> ad adempiere entro dieci giorni.</p>"
    monkeypatch.setattr("web.services.bozze_passi_runtime.payload_bozze",
                        lambda fid: {"bozze": [{"titolo": "Diffida", "documentoId": "D1"}]})
    monkeypatch.setattr("web.blueprints.api_v1_passaggi._bozza_accessibile",
                        lambda fid, did, scrittura: SimpleNamespace(testo_html=testo, titolo="Diffida"))
    proposta = chiamata.dico("Correggi la bozza: sostituisci dieci giorni con quindici giorni", "F1")
    assert chiamata.lex.comandi == ["sostituisci nella bozza dei prossimi passi id D1 del fascicolo id F1 "
                                    "il testo «dieci giorni» con «quindici giorni»"]
    assert "sostituisco «dieci giorni» con «quindici giorni»" in proposta["voice"]
    assert "La versione precedente resta nello storico" in proposta["voice"] and chiamata.lex.scritture == []
    assert "conferma esplicita" in chiamata.dico("ok", "F1")["text"] and chiamata.lex.scritture == []
    chiamata.dico("sì, applica", "F1")
    assert chiamata.lex.scritture == [f"Conferma sostituzione testo bozza {NONCE}"]
    # Il passaggio detto senza maiuscole viene ritrovato com'è scritto; se non c'è non si propone nulla.
    chiamata.nuova()
    chiamata.dico("Nella bozza sostituisci ministero dell'istruzione con Ministero dell'Istruzione e del Merito", "F1")
    assert "il testo «Ministero dell'Istruzione» con «Ministero dell'Istruzione e del Merito»" in chiamata.lex.comandi[-1]
    chiamata.nuova()
    inviati = len(chiamata.lex.comandi)
    assert "non trovo «venti giorni»" in chiamata.dico("Correggi la bozza: sostituisci venti giorni con trenta giorni", "F1")["text"]
    assert len(chiamata.lex.comandi) == inviati


def test_correzione_senza_bozze_lo_dice_e_non_inventa(chiamata, monkeypatch):
    monkeypatch.setattr("web.services.bozze_passi_runtime.payload_bozze", lambda fid: {"bozze": []})
    monkeypatch.setattr("web.services.lex_lettura_atti.nomi_visibili", lambda pratica: {})
    risposta = chiamata.dico("Correggi il documento: sostituisci dieci giorni con quindici giorni", "F1")
    assert "non ci sono documenti Word o di testo né bozze che posso correggere" in risposta["text"] and chiamata.lex.comandi == []


def test_ore_lavorate_con_conferma(chiamata):
    domanda = chiamata.dico("Registra due ore di studio sulla pratica Rossi")
    assert "Confermo?" in domanda["text"] and chiamata.lex.scritture == []
    assert "conferma esplicita" in chiamata.dico("ok")["text"] and chiamata.lex.scritture == []
    chiamata.dico("sì")
    assert len(chiamata.lex.scritture) == 1 and chiamata.lex.scritture[0].startswith("registra 120 minuti")


def test_il_deposito_telematico_resta_in_preparazione(chiamata):
    risposta = chiamata.dico("Deposita la memoria")
    assert "va firmato digitalmente da lei" in risposta["text"] and chiamata.lex.comandi == []


def test_atto_per_il_cliente_di_questa_pratica_non_ripete_il_cliente(chiamata):
    """Prova con audio del 19/12/2026: «…per il cliente di questa pratica» dava «Il cliente indicato non coincide»."""
    chiamata.dico("Preparami una bozza di procura per il cliente di questa pratica", "F1")
    assert chiamata.lex.comandi[0] == "Preparami una procura per il cliente di questo fascicolo"
    chiamata.dico("annulla", "F1")
    chiamata.nuova()
    chiamata.lex.comandi.clear()
    chiamata.dico("Preparami una diffida per il nostro assistito", "F1")
    assert chiamata.lex.comandi[0] == "Preparami una diffida per il cliente di questo fascicolo"


def test_scadenza_senza_pratica_detta_si_propone_per_la_pratica_aperta(chiamata):
    chiamata.dico("Segnami una scadenza per i deposito delle note il 15 gennaio 2027", "F1")
    assert chiamata.lex.comandi[0] == "crea una scadenza “Deposito delle note” per il 15/01/2027; fascicolo F1"
    chiamata.nuova()
    chiamata.lex.comandi.clear()
    chiamata.dico("Segnami una scadenza per il deposito delle note il 15 gennaio 2027")
    assert chiamata.lex.comandi[0] == "crea una scadenza “Deposito delle note” per il 15/01/2027"


def test_appuntamento_con_data_senza_anno_non_lascia_l_articolo_nel_titolo(monkeypatch):
    from datetime import date
    from web.services import lex_colloquio_operazioni as operazioni

    monkeypatch.setattr(operazioni, "_cliente_unico", lambda persona: "")
    comando, domanda = operazioni.comando_appuntamento("Fissami un appuntamento con Sara Spagnolo il 12 gennaio alle 16", date(2026, 12, 19))
    assert domanda == "" and comando.startswith("crea un appuntamento “Incontro con Sara Spagnolo” il 12/01/2027 alle 16:00")


def test_articolo_chiesto_in_sigla_si_dice_articolo(chiamata, monkeypatch):
    """Prova con audio del 19/12/2026: «Le leggo l’art 2043 c.c.» veniva detto «l’art … codice civile»."""
    from lex.voce_giuridica import pronuncia

    monkeypatch.setattr("lex.retrieval.normativa.search_normativa_sources", lambda *a, **k: [])
    risposta = chiamata.dico("Leggimi l'art. 2043 c.c.")
    assert chiamata.lex.comandi == ["Qual è il testo dell'articolo 2043 c.c.?"]
    assert "dell’articolo 2043 c.c." in risposta["text"] or risposta["text"].startswith("Le leggo l’articolo 2043 c.c.")
    assert "articolo duemilaquarantatré del codice civile" in pronuncia(risposta["text"])


def test_annulla_senza_nulla_in_sospeso_non_interroga_lex(chiamata):
    assert "Non c’è nulla in sospeso" in chiamata.dico("annulla")["text"]
    assert chiamata.lex.comandi == []


@pytest.mark.parametrize("rifiuto", ["No, annulla", "no, cambia tutto", "annulla pure", "no aspetta un attimo"])
def test_con_una_proposta_in_attesa_un_no_la_lascia_cadere_e_non_interroga_lex(chiamata, rifiuto):
    """Prova con audio del 19/12/2026: «No, a nulla» finiva a Lex AI («Di che cosa si tratta?»)."""
    chiamata.dico("Prendi nota: comprare le marche da bollo")
    comandi = list(chiamata.lex.comandi)
    assert chiamata.dico(rifiuto)["text"] == "Va bene, non ho fatto nulla."
    assert chiamata.lex.comandi == comandi and chiamata.lex.scritture == []
    assert "conferma_lex" not in chiamata.stato()
    chiamata.dico("sì, confermo")
    assert chiamata.lex.scritture == []


# ---------------------------------------------------------------- capacità che leggono


@pytest.mark.parametrize("rifiuto", ["No, non è questo.", "non intendevo questo", "no, non è questo che ti ho chiesto",
                                     "Ha capito male.", "Era un'altra cosa.", "Mi ha capito male, avvocato"])
@pytest.mark.parametrize("altre", [None, {"nomi": ["sfratto per morosità"], "domanda": "non mi paga l'affitto"}])
def test_non_e_questo_con_una_scrittura_in_attesa_la_fa_cadere(chiamata, rifiuto, altre):
    """Revisione di sicurezza del 28/12/2026: «no, non è questo» rispondeva subito e lasciava valida la conferma, così un
    «sì, confermo» detto dopo eseguiva l'operazione appena rifiutata."""
    chiamata.dico("Prendi nota: comprare le marche da bollo")
    assert chiamata.stato()["conferma_lex"]
    if altre:
        chiamata.aggiungi(altre_lex=altre)
    chiamata.dico(rifiuto)
    assert "conferma_lex" not in chiamata.stato()
    chiamata.dico("sì, confermo")
    assert chiamata.lex.scritture == []


def test_una_frase_non_capita_non_lascia_valida_la_conferma(chiamata, monkeypatch):
    """La frase capita male dal riconoscimento non è una conferma: la proposta non può restare eseguibile a sua insaputa."""
    from web.services import lex_colloquio_naturale as naturale

    chiamata.dico("Prendi nota: comprare le marche da bollo")
    monkeypatch.setattr(naturale, "capisci", lambda *_: naturale.NON_CAPITA)
    chiamata.dico("Fori P3 stamma lira")
    assert "conferma_lex" not in chiamata.stato()
    chiamata.dico("sì, confermo")
    assert chiamata.lex.scritture == []


def test_rifiutare_una_scelta_toglie_anche_la_conferma_rimasta(chiamata):
    chiamata.dico("Prendi nota: comprare le marche da bollo")
    chiamata.aggiungi(scelta_lex={"nomi": ["recesso del conduttore", "sfratto per morosità"], "domanda": "la casa"})
    chiamata.dico("nessuna di queste")
    assert "conferma_lex" not in chiamata.stato()


def test_confermo_senza_nulla_in_attesa_risponde_subito(chiamata):
    """Telefonata del 28/12/2026: dopo il rifiuto, «sì, confermo» partiva in una ricerca di venti secondi."""
    chiamata.dico("Prendi nota: comprare le marche da bollo")
    chiamata.dico("no, non è questo")
    comandi = list(chiamata.lex.comandi)
    assert chiamata.dico("Sì, confermo.")["text"].startswith("Non ho operazioni in sospeso da confermare")
    assert chiamata.lex.comandi == comandi and chiamata.lex.scritture == []


def test_la_nota_dettata_con_a_non_tiene_la_preposizione(chiamata):
    """«Prendi nota, comprare le marche» sentito «prendi nota a comprare le marche» (telefonata del 28/12/2026)."""
    chiamata.dico("Prendi nota a comprare le marche da bollo")
    assert chiamata.lex.comandi[-1] == "aggiungi alle mie note “Comprare le marche da bollo”"


def test_lettura_di_un_articolo_dal_testo_ufficiale(chiamata, monkeypatch):
    monkeypatch.setattr("lex.retrieval.normativa.search_normativa_sources", lambda *a, **k: [])
    risposta = chiamata.dico("Leggimi l'articolo 2043 del codice civile")
    assert chiamata.lex.comandi == ["Qual è il testo dell'articolo 2043 codice civile?"]
    assert risposta["text"].startswith("Le leggo l’articolo 2043 codice civile, dall’archivio Normattiva. Art. 2043.")
    assert "obbliga colui che ha commesso il fatto a risarcire il danno." in risposta["text"]
    assert risposta["source"].startswith("Normattiva · articolo 2043 codice civile") and "normattiva.it" in risposta["source"]


def test_lettura_di_un_comma_numerato_e_seguito(chiamata):
    risposta = chiamata.dico("Leggimi il comma 2 dell'articolo 5 del decreto legislativo 28 del 2010")
    assert chiamata.lex.comandi == ["Qual è il testo dell'articolo 5 d.lgs. 28/2010?"]
    assert risposta["text"].startswith("Le leggo l’articolo 5 d.lgs. 28/2010, comma 2, dall’archivio Normattiva. "
                                       "L'esperimento del procedimento di mediazione è condizione di procedibilità della domanda "
                                       "introduttiva del giudizio.")
    # Solo quel comma: né il primo, né il 2-bis, né le note di aggiornamento.
    assert "Chi intende" not in risposta["text"] and "Quando l'esperimento" not in risposta["text"]
    assert "AGGIORNAMENTO" not in risposta["text"] and "((" not in risposta["text"]
    chiamata.nuova()
    assert "comma 2-bis, dall’archivio Normattiva. Quando l'esperimento è condizione." in \
        chiamata.dico("Leggimi il comma 2 bis dell'articolo 5 del decreto legislativo 28 del 2010")["text"]
    chiamata.nuova()
    assert "il comma 9 non c’è" in chiamata.dico("Leggimi il comma 9 dell'articolo 5 del decreto legislativo 28 del 2010")["text"]
    # Il sì all'offerta di leggere l'articolo dall'inizio.
    assert chiamata.dico("sì")["text"].startswith("Le leggo l’articolo 5 d.lgs. 28/2010, dall’archivio Normattiva. Art. 5.")


def test_comma_di_un_codice_senza_numerazione_non_si_isola(chiamata):
    risposta = chiamata.dico("Leggimi il secondo comma dell'articolo 183 del codice di procedura civile")
    assert "i commi di questo articolo non sono numerati" in risposta["text"]
    assert "All'udienza le parti devono comparire." in risposta["text"]


def test_articolo_non_reperito_non_si_ricostruisce_a_memoria(chiamata, monkeypatch):
    monkeypatch.setattr("lex.retrieval.normativa.search_normativa_sources", lambda *a, **k: [])
    risposta = chiamata.dico("Leggimi l'articolo 9999 del codice civile")
    assert "non ho reperito il testo" in risposta["text"] and "non lo ricostruisco a memoria" in risposta["text"]
    assert "normattiva.it" in risposta["text"]


def test_commi_numerati_solo_se_consecutivi():
    from web.services.lex_segretaria_norme import commi_numerati

    assert commi_numerati("Art. 1. (Oggetto) 1. Primo. 2. Secondo: 1) a; 2) b. 3. Terzo.") == {
        "1": "Primo.", "2": "Secondo: 1) a; 2) b.", "3": "Terzo."}
    assert commi_numerati("Art. 183. All'udienza le parti devono comparire. Il giudice provvede.") == {}
    assert commi_numerati("Art. 7. Testo senza commi. 3. Numero isolato.") == {}


# ---------------------------------------------------------------- regole delle conferme
def test_regole_delle_conferme_a_voce():
    from web.services import lex_segretaria_conferme as c

    for frase in ("si", "si confermo", "confermo", "si salva", "procedi", "va bene", "si grazie"):
        assert c.risposta(frase) == "si", frase
    for frase in ("ok", "perfetto", "vai", "esatto", "mh", "ok grazie", "si si"):
        assert c.risposta(frase) == "ambigua", frase
    for frase in ("no", "annulla", "lascia stare", "non inviare", "no grazie"):
        assert c.risposta(frase) == "no" and c.risposta(frase, c.INVIO) == "no" and c.risposta(frase, c.ELIMINAZIONE) == "no"
    assert c.risposta("che udienze ho domani") == "" and c.risposta("che udienze ho domani", c.INVIO) == ""
    for frase in ("confermo l invio", "si confermo l invio", "confermo l invio della pec", "si invia", "si inviala", "inviala pure"):
        assert c.risposta(frase, c.INVIO) == "si", frase
        assert c.risposta(frase, c.ELIMINAZIONE) != "si", frase
    for frase in ("si", "ok", "confermo", "va bene", "si salva", "procedi", "certo", "confermo l eliminazione"):
        assert c.risposta(frase, c.INVIO) == "ambigua", frase
    for frase in ("confermo l eliminazione", "si elimina", "si eliminalo", "confermo la cancellazione", "si cancella", "elimina pure"):
        assert c.risposta(frase, c.ELIMINAZIONE) == "si", frase
        assert c.risposta(frase, c.INVIO) != "si", frase
    for frase in ("si", "ok", "confermo", "procedi", "confermo l invio"):
        assert c.risposta(frase, c.ELIMINAZIONE) == "ambigua", frase


ETICHETTE = {
    "invio": ["Conferma invio PEC", "Conferma invio email ordinaria", "Conferma invio SMS", "Conferma invio WhatsApp",
              "Conferma invio messaggio portale", "Conferma richiesta documento portale", "Conferma richiesta firma Portale Clienti",
              "Conferma riepilogo finale Portale Clienti", "Conferma i promemoria", "Conferma invio in approvazione",
              "Conferma pubblicazione articolo"],
    "eliminazione": ["Conferma sposta nel cestino", "Conferma elimina definitivamente", "Conferma eliminazione appuntamento",
                     "Conferma eliminazione scadenza", "Conferma eliminazione anagrafica cliente", "Conferma eliminazione soggetto",
                     "Conferma eliminazione multipla soggetti", "Conferma eliminazione backup", "Conferma eliminazione",
                     "Conferma eliminazione trattamento", "Conferma eliminazione pratica contrattuale", "Conferma eliminazione definitiva",
                     "Conferma storno incasso", "Conferma lo storno", "Conferma lo scarto del timer", "Conferma revoca link",
                     "Conferma pulizia condivisioni", "Conferma scollegamento soggetto"],
    "scrittura": ["Salva la bozza nel fascicolo", "Conferma salvataggio bozza", "Conferma salvataggio procura",
                  "Conferma creazione appuntamento", "Conferma creazione scadenza", "Conferma spostamento appuntamento",
                  "Conferma completamento scadenza", "Conferma aggiornamento dati", "Conferma aggiornamento nota faldone",
                  "Conferma sostituzione nella bozza", "Conferma rinomina", "Conferma ripristino versione", "Conferma ripristina documento",
                  "Conferma archiviazione PEC", "Conferma esito udienza", "Registra la voce proposta"],
}


@pytest.mark.parametrize("tipo, etichetta", [(t, e) for t, voci in ETICHETTE.items() for e in voci])
def test_tipo_di_rischio_dalle_etichette_reali_di_lex(tipo, etichetta):
    from web.services.lex_segretaria_conferme import tipo_di_operazione

    assert tipo_di_operazione(etichetta, f"{etichetta} {NONCE}") == tipo


# ---------------------------------------------------------------- guardie: nessuna scrittura senza conferma
def _etichette_di_conferma_nel_codice() -> set[str]:
    trovate: set[str] = set()
    for percorso in sorted((RADICE / "lex").glob("*.py")):
        for m in re.finditer(r'"label":\s*f?"(Conferma[^"{}]{0,80})"', percorso.read_text(encoding="utf-8")):
            trovate.add(m[1].strip())
    return trovate


def test_ogni_pulsante_di_conferma_di_lex_diventa_una_domanda_a_voce():
    """Fallisce se un'azione che scrive non chiede conferma a voce.

    Per ogni etichetta «Conferma …» dei gestori nativi di Lex AI si costruisce la proposta così come può arrivare
    (pulsante con il codice monouso, anche senza ``requires_confirmation`` e anche dentro la scheda): il colloquio
    deve riconoscerla come conferma in attesa, altrimenti a voce l'operazione resterebbe senza domanda.
    """
    from web.services.lex_colloquio_operazioni import proposta
    from web.services.lex_segretaria_conferme import ELIMINAZIONE, INVIO, tipo_di_operazione

    etichette = _etichette_di_conferma_nel_codice()
    assert len(etichette) >= 60, "le etichette di conferma di Lex AI non sono state trovate: controllare la scansione"
    for etichetta in sorted(etichette):
        voce = {"label": etichetta, "prompt": f"{etichetta} {NONCE}"}
        for blocchi in ([{"type": "actions", "items": [voce]}], [{"type": "client_card", "title": "X", "actions": [voce]}]):
            scritto, parlato, comando = proposta(blocchi)
            assert comando == voce["prompt"], f"«{etichetta}»: la proposta non viene riconosciuta come conferma a voce"
            assert parlato.rstrip().endswith(("Confermo?", "dica «annulla».")), (etichetta, parlato)
        if re.search(r"\b(?:invio|invia)\b", etichetta, re.I) and "bozza" not in etichetta.lower():
            assert tipo_di_operazione(etichetta, voce["prompt"]) == INVIO, etichetta
        if re.search(r"\b(?:eliminazione|elimina|cestino|svuota)", etichetta, re.I):
            assert tipo_di_operazione(etichetta, voce["prompt"]) == ELIMINAZIONE, etichetta


def test_il_colloquio_non_scrive_mai_direttamente():
    """Fallisce se un modulo della voce scrive nei dati dello studio senza passare dai comandi governati di Lex AI."""
    scritture = re.compile(r"\.(?:aggiungi|salva|elimina|rimuovi|aggiorna|sostituisci_documento|scrivi|invia|crea|modifica|"
                           r"cancella|registra|archivia)\w*\(|\bopen\([^)]*[\"'][wa]b?[\"']|\.write_text\(|\.unlink\(|\bsmtplib\b")
    moduli = sorted((RADICE / "web" / "services").glob("lex_colloquio_*.py")) + \
        sorted((RADICE / "web" / "services").glob("lex_segretaria*.py"))
    assert len(moduli) >= 12
    for modulo in moduli:
        if modulo.name == "lex_colloquio_audio.py":  # trascrizione e sintesi: non tocca i dati dello studio
            continue
        for numero, riga in enumerate(modulo.read_text(encoding="utf-8").splitlines(), 1):
            codice = riga.split("#")[0]
            assert not scritture.search(codice), f"{modulo.name}:{numero} scrive senza conferma: {riga.strip()}"


def test_nessun_comando_con_codice_parte_senza_proposta_in_sospeso(chiamata):
    """Qualunque frase detta senza una proposta in sospeso non può mai diventare un comando di conferma."""
    for frase in ("sì", "confermo", "confermo l'invio", "sì, elimina", "ok", f"Conferma invio messaggio posta {NONCE}",
                  f"conferma operazione cestino {NONCE}", "sì, salva", "procedi"):
        chiamata.nuova()
        chiamata.dico(frase)
    assert chiamata.lex.scritture == []


def test_la_conferma_di_un_altra_bozza_non_viene_intercettata_dalla_procura(tmp_path, monkeypatch):
    """«Conferma salvataggio bozza <codice>» della bozza dell'atto non deve fermarsi nel salvataggio della procura."""
    from lex import http_salva_procura

    monkeypatch.setattr(http_salva_procura, "percorso_conferma", lambda ambito, nonce: tmp_path / f"conferme_{ambito}" / nonce)
    assert http_salva_procura.salva_procura_http_payload(f"Conferma salvataggio bozza {NONCE}") is None


# ---------------------------------------------------------------- ruolo, cortesia, resto, codici
def test_ruolo_e_cortesia_con_il_titolo(chiamata):
    presentazione = chiamata.dico("Cosa sai fare?")["text"]
    assert presentazione.startswith("Sono Lex, la sua assistente di studio, Avvocato.")
    assert "solo dopo la sua conferma esplicita" in presentazione and chiamata.lex.comandi == []
    assert chiamata.dico("grazie mille")["text"] == "È un piacere, Avvocato. Sono qui se serve altro."
    assert chiamata.dico("a dopo")["text"] == "A dopo, Avvocato. Buon lavoro."


def test_offerta_del_resto_di_una_risposta_lunga(chiamata, monkeypatch):
    from web.services import lex_colloquio_ponte as ponte
    from web.services.lex_voce_naturale import OFFERTA_DEL_RESTO

    frasi = [f"Frase numero {i} della risposta sul termine per proporre appello, che resta lunga e discorsiva." for i in range(1, 13)]
    monkeypatch.setattr(ponte, "risposta_di_lex", lambda d, s, a="": (" ".join(frasi), []))
    prima = chiamata.dico("Entro quanto si propone appello contro una sentenza del tribunale?")
    assert prima["voice"].endswith(OFFERTA_DEL_RESTO) and "Frase numero 12" not in prima["voice"]
    assert chiamata.stato()["resto"]
    seguito = chiamata.dico("sì")
    assert "Frase numero" in seguito["voice"] and seguito["voice"] != prima["voice"]
    assert "Non ho operazioni in sospeso" not in seguito["text"]
    assert prima["voice"].split(".")[0] not in seguito["voice"]


def test_codice_fiscale_lettera_per_lettera_solo_su_richiesta(chiamata, monkeypatch):
    from web.services import lex_colloquio_studio as studio

    monkeypatch.setattr(studio, "colloquio_parlato", lambda testo: testo)
    monkeypatch.setattr("web.services.lex_dialogo_professionale.colloquio",
                        lambda q, s, o: ("Il codice fiscale è RSSMRA80A01H501U.", "Clienti", {}))
    monkeypatch.setattr(studio, "panoramica", lambda q, s: None)
    monkeypatch.setattr(studio, "seguito", lambda q, s: None)
    per_esteso = chiamata.dico("Leggimi lettera per lettera il codice fiscale del cliente")["voice"]
    assert "RSSMRA80A01H501U" not in per_esteso and len(per_esteso) > len("Il codice fiscale è RSSMRA80A01H501U.")


def test_termine_con_la_data_detta_a_voce(chiamata):
    chiamata.dico("Calcola il termine di 30 giorni dal 15 dicembre 2026")
    assert chiamata.lex.comandi == ["Calcola il termine di 30 giorni dal 15/12/2026"] and chiamata.lex.scritture == []


def test_date_senza_anno_e_richieste_non_di_termine():
    from datetime import date

    from web.services.lex_segretaria_comandi import _termine

    oggi = date(2026, 12, 18)
    assert _termine("calcolami il termine di 60 giorni dal 10 gennaio", {}, "", oggi)["comando"] == "Calcola il termine di 60 giorni dal 10/01/2027"
    assert _termine("calcola il termine di 30 giorni dal 15 dicembre", {}, "", oggi)["comando"] == "Calcola il termine di 30 giorni dal 15/12/2026"
    assert _termine("Calcola il termine di 30 giorni dal 15/12/2026", {}, "", oggi) is None
    assert _termine("quando scade il termine di 6 mesi dalla pubblicazione", {}, "", oggi) is None


def test_cliente_omonimo_o_assente_si_chiede_senza_preparare(chiamata, monkeypatch):
    from web.services import lex_colloquio_ponte as ponte

    monkeypatch.setattr(ponte, "risposta_di_lex", lambda d, s, a="": (
        "Indica il nominativo completo o il codice fiscale di un solo cliente visibile collegato al fascicolo, se indicato.", []))
    risposta = chiamata.dico("Scrivi una PEC a Luca Verdi con oggetto saluti dicendo che la richiamo domani")
    assert "non trovo un solo cliente con questo nome" in risposta["text"] and "Non ho preparato nulla" in risposta["text"]
    assert "bozza_messaggio" not in chiamata.stato()
    # Senza bozza, «inviala» non può diventare un invio.
    assert "conferma_lex" not in chiamata.stato()
    assert chiamata.dico("inviala")["text"].startswith("Non ho una bozza pronta da inviare.")
    assert "conferma_lex" not in chiamata.stato()


def test_atto_generico_senza_pratica_chiede_la_pratica(chiamata):
    assert chiamata.dico("Vorrei un ricorso per decreto ingiuntivo")["text"].startswith("Per quale pratica preparo un ricorso per decreto ingiuntivo?")
    assert chiamata.dico("lascia stare")["text"] == "Va bene, non ho preparato nulla."
    assert chiamata.lex.comandi == []


def test_archivio_lento_non_e_norma_mancante(chiamata, monkeypatch):
    from web.services import lex_colloquio_ponte as ponte

    monkeypatch.setattr(ponte, "risposta_di_lex", lambda d, s, a="": (
        "Lex non ha completato la risposta entro 60 secondi.\nIl server è sotto carico. La richiesta è stata interrotta "
        "per non bloccare l'applicazione: riprova fra qualche minuto.", []))
    risposta = chiamata.dico("Leggimi il comma 2 dell'articolo 5 del decreto legislativo 28 del 2010")
    assert "archivio normativo è lento" in risposta["text"] and "non ho reperito" not in risposta["text"]
    assert chiamata.dico("continua")["text"] == "Non ho una lettura in corso. Mi dica che cosa vuole che le legga."


def test_richiesta_a_meta_si_chiude_con_annulla_e_destinatario_con_ad(chiamata):
    assert chiamata.dico("Scrivi una PEC con oggetto saluti")["text"] == "A chi la mando?"
    assert chiamata.dico("annulla")["text"] == "Va bene, lascio stare. Non ho fatto nulla."
    assert chiamata.lex.comandi == []
    chiamata.dico("Scrivi una PEC ad Mario Rossi con oggetto aggiornamento pratica dicendo che la richiamo domani")
    assert chiamata.lex.comandi[-1].startswith("prepara una bozza pec al cliente Rossi Mario oggetto “Aggiornamento pratica”")


# ---------------------------------------------------------------- accesso al fascicolo (nessun elenco senza permesso)
@pytest.mark.parametrize("frase", [
    "Correggi la bozza: sostituisci dieci giorni con quindici giorni",
    "Correggi la bozza di questa pratica",
    "Prendi nota su questa pratica: sentire la cliente",
    "Preparami una diffida per questa pratica",
    "Leggimi le PEC di questa pratica",
    "Com'è il conto economico di questa pratica?",
])
def test_fascicolo_non_accessibile_nessun_elenco_e_messaggio_generico(chiamata, monkeypatch, frase):
    """L'ID della pratica aperta arriva dal browser: senza accesso non si elenca, non si nomina e non si interroga nulla."""
    from web.services.lex_segretaria_comandi import NON_ACCESSIBILE

    elencate = []
    monkeypatch.setattr("web.services.bozze_passi_runtime.payload_bozze",
                        lambda fid: elencate.append(fid) or {"bozze": [{"titolo": "Diffida riservata Verdi", "documentoId": "D9"}]})
    monkeypatch.setattr("web.blueprints.api_v1_passaggi._bozza_accessibile",
                        lambda fid, did, scrittura: SimpleNamespace(testo_html="<p>dieci giorni</p>", titolo="Diffida riservata Verdi"))
    risposta = chiamata.dico(frase, "F-ALTRUI")
    assert risposta["text"] == NON_ACCESSIBILE, risposta
    assert "Verdi" not in risposta["text"] + risposta["voice"] and "F-ALTRUI" not in risposta["text"] + risposta["voice"]
    assert elencate == [] and chiamata.lex.comandi == [] and chiamata.lex.scritture == []


def test_fascicolo_del_contesto_firmato_riverificato_a_ogni_turno(chiamata, monkeypatch):
    """Anche la pratica rimasta nel contesto viene riverificata: se l'accesso è stato tolto, non si elenca più nulla."""
    from web.services import lex_colloquio_fonti as fonti
    from web.services.lex_segretaria_comandi import NON_ACCESSIBILE, _fascicolo

    with chiamata.app.test_request_context():
        assert _fascicolo("su questa pratica", {"case": "F1"}, "")[0] == "F1"
        monkeypatch.setattr(fonti, "case_by_id", lambda chiave: None)
        assert _fascicolo("su questa pratica", {"case": "F1"}, "")[:2] == ("", NON_ACCESSIBILE)
        assert _fascicolo("sulla pratica Rossi: testo", {}, "")[:2] == ("", NON_ACCESSIBILE)

        def rotto(chiave):
            raise RuntimeError("archivio non leggibile")

        monkeypatch.setattr(fonti, "case_by_id", rotto)
        assert _fascicolo("su questa pratica", {}, "F1")[:2] == ("", NON_ACCESSIBILE)


def test_email_al_cliente_del_fascicolo_aperto_con_la_procura(chiamata, monkeypatch):
    # «al cliente» con il fascicolo aperto è il cliente della pratica, non un nome da cercare (collaudo 20/12/2026).
    domanda = chiamata.dico("Manda una email al cliente con la procura", "F1")
    assert domanda["text"] == "Che oggetto metto?" and chiamata.lex.comandi == []
    bozza = chiamata.dico("Invio della procura alle liti", "F1")
    assert chiamata.lex.comandi == ["prepara una bozza email oggetto “Invio della procura alle liti”"]
    assert chiamata.lex.aperti == ["F1"]
    assert "non trovo un solo cliente" not in bozza["text"]
    assert "La procura non l’ho allegata" in bozza["text"] and "non l’ho inviata" in bozza["text"]


def test_email_al_cliente_senza_recapito_lo_dice(chiamata, monkeypatch):
    from web.services import lex_colloquio_ponte as ponte

    monkeypatch.setattr(ponte, "risposta_di_lex", lambda domanda, stato, aperto="": (
        "Nell’anagrafica di Rossi Mario manca un indirizzo valido per email ordinaria.", []))
    risposta = chiamata.dico("Manda una email al cliente con oggetto aggiornamento pratica", "F1")
    assert risposta["text"] == ("Non posso prepararla: nella scheda di Rossi Mario non c’è un indirizzo valido per email "
                                "ordinaria. Lo aggiunga nell’anagrafica del cliente e me lo richieda. Non ho preparato nulla.")


def test_procura_con_dettaglio_non_inserito_lo_dice(chiamata):
    # Collaudo 20/12/2026: il dettaglio dettato veniva scartato in silenzio.
    bozza = chiamata.dico("Preparami una procura alle liti con facoltà di chiamare in causa la compagnia assicuratrice", "F1")
    assert chiamata.lex.comandi[0] == ("Preparami una procura alle liti con facoltà di chiamare in causa la compagnia "
                                       "assicuratrice per il cliente di questo fascicolo")
    assert ("Quello che mi ha indicato in più, «con facoltà di chiamare in causa la compagnia assicuratrice», "
            "non l’ho inserito") in bozza["text"]
    assert chiamata.lex.scritture == []


def test_elimina_il_documento_detto_come_nel_collaudo(chiamata):
    # Collaudo 20/12/2026: «elimina il documento procura alle liti 20261220» finiva in una consulenza fuori tema.
    chiamata.pratica.documenti.append(SimpleNamespace(id="P20", nome="procura_alle_liti_20261220.docx",
                                                      data_caricamento="2026-12-20T09:00:00", eliminato_il=""))
    proposta = chiamata.dico("Elimina il documento procura alle liti 20261220", "F1")
    assert chiamata.lex.comandi == ["sposta nel cestino il documento id P20"] and chiamata.lex.aperti == ["F1"]
    assert "dica «confermo l’eliminazione»" in proposta["voice"] and chiamata.lex.scritture == []
    assert "conferma esplicita" in chiamata.dico("sì", "F1")["text"] and chiamata.lex.scritture == []
    chiamata.dico("confermo l'eliminazione", "F1")
    assert chiamata.lex.scritture == [f"Conferma operazione cestino {NONCE}"]


def test_elimina_documento_inesistente_o_definitivo_non_propone_nulla(chiamata):
    assert "non trovo un documento «sentenza appello»" in chiamata.dico("Cancella il documento sentenza appello", "F1")["text"]
    assert "non elimino documenti in modo definitivo" in chiamata.dico("Elimina definitivamente il documento ricorso", "F1")["text"]
    assert chiamata.lex.comandi == [] and chiamata.lex.scritture == []


def test_il_destinatario_si_legge_anche_con_molti_spazi_senza_rallentare():
    """CodeQL 21/12/2026: frasi con migliaia di spazi non devono far rallentare la lettura del comando."""
    import time

    from web.services.lex_segretaria_atti import _destinatario

    assert _destinatario("prepara una bozza pec al cliente Sara Spagnolo con oggetto “udienza”")[0] == "Sara Spagnolo"
    assert _destinatario("bozza email per la cliente  Mario Rossi   nel fascicolo 12")[0] == "Mario Rossi"
    assert _destinatario("bozza email al cliente") is None
    inizio = time.monotonic()
    assert _destinatario("al cliente x" + "\t" * 20000 + "y") is not None
    assert time.monotonic() - inizio < 0.5
