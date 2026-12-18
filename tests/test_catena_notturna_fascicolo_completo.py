"""Collaudo permanente della catena notturna su un fascicolo completo (richiesta dell'avvocato del 04/11/2026).

Una PEC di cancelleria con la sentenza in .zip, collegata con certezza al fascicolo (R.G., ufficio e cliente
coincidenti), attraversa la catena notturna vera (``pct/scheduler_notturno``) con il semaforo dei motori vero su
SQLite temporaneo, un passo per giro come di notte:

fase 2 PEC nel fascicolo → fase 3 attesa OCR → fase 4 letture (coda degli eventi del registro) → fase 5 presidio.

Alla fine: sentenza ed .eml nel fascicolo, testo letto, sentenza riconosciuta, fascicolo definito
automaticamente (annullabile), credito registrato perché certo, nessun oggetto «da leggere» residuo.

Base: art. 3 D.M. 44/2011 e art. 20 CAD (integrità delle letture); art. 16, comma 4, D.L. 179/2012
(comunicazioni di cancelleria); art. 132 e art. 91 c.p.c. (sentenza e condanna alle spese).
Dati di prova sintetici: nessun dato reale di clienti.
"""

from __future__ import annotations

import io
import threading
import uuid
import zipfile
from datetime import datetime, timedelta
from email import policy
from email.message import EmailMessage
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from pct.fascicoli import StatoFascicolo, TipoDocumento, TipoFascicolo
from tests.test_archivio_letture_runtime import _app, _pdf

ROMA = "Europe/Rome"

RIGHE_SENTENZA = [
    "TRIBUNALE DI TORINO",
    "REPUBBLICA ITALIANA - IN NOME DEL POPOLO ITALIANO",
    "Il Tribunale di Torino, in composizione monocratica, ha pronunciato la seguente",
    "SENTENZA n. 321/2026 pubblicata il 15/10/2026 nella causa iscritta al R.G. n. 777/2026",
    "tra BIANCHI ANNA (attrice), rappresentata e difesa dall'avv. Verdi, e DELTA S.R.L. (convenuta).",
    "Svolgimento del processo. Motivi della decisione.",
    "P.Q.M. Il Tribunale, definitivamente pronunciando, accoglie la domanda e condanna DELTA S.R.L.",
    "alla rifusione delle spese di lite in favore di BIANCHI ANNA, che liquida in euro 2.500,00",
    "per compensi, oltre accessori.",
]


def _zip(nome: str, dati: bytes) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archivio:
        archivio.writestr(nome, dati)
    return buffer.getvalue()


def _pec_sentenza(sentenza: bytes) -> bytes:
    msg = EmailMessage()
    msg["From"] = "Per conto di: tribunale.torino@civile.ptel.giustiziacert.it <posta-certificata@giustiziacert.it>"
    msg["To"] = "studio@pec.example.test"
    msg["Subject"] = "POSTA CERTIFICATA: COMUNICAZIONE RG 777/2026 - DEPOSITO SENTENZA"
    msg["Date"] = "Mon, 02 Nov 2026 10:30:00 +0100"
    msg["Message-ID"] = "<sentenza-777@example.test>"
    msg.set_content("Comunicazione di cancelleria: deposito della sentenza n. 321/2026 nel procedimento R.G. 777/2026.")
    msg.add_attachment(_zip("321s.pdf", sentenza), maintype="application", subtype="zip", filename="321s.pdf.zip")
    msg.add_attachment(b"<postacert tipo=\"posta-certificata\"/>", maintype="application", subtype="xml", filename="daticert.xml")
    return msg.as_bytes(policy=policy.SMTP)


class _LettureInSfondo:
    """Le letture in sfondo partono in un thread che aspetta il semaforo: nel collaudo si raccolgono e girano
    fra un giro e l'altro della catena, quando il passo ha liberato il semaforo (come in produzione)."""

    def __init__(self):
        self.in_attesa: list = []

    def Thread(self, target=None, name=None, daemon=None, **_):  # noqa: N802 - stessa firma di threading.Thread
        lista = self.in_attesa
        return SimpleNamespace(start=lambda: lista.append(target))

    def esegui(self) -> int:
        eseguite = 0
        while self.in_attesa:
            self.in_attesa.pop(0)()
            eseguite += 1
        return eseguite


def _ai_sintetica(monkeypatch):
    """SQL e consumatori reali, solo il trasporto del modello è sintetico e senza rete."""
    from pct.local_ai import LocalAIService, OllamaHttpClient

    monkeypatch.setenv("PCT_LOCAL_AI_AUTO_BOOTSTRAP", "0")
    monkeypatch.setenv("PCT_LOCAL_AI_CHAT_MODEL", "test-chat")
    monkeypatch.setenv("PCT_LOCAL_AI_EMBED_MODEL", "test-embed")
    monkeypatch.setenv("IUSENTRA_EMBEDDING_PROVIDER", "local")

    def request(_client, method, path, payload=None, **_kwargs):
        if path == "/version":
            return {"version": "0.99.0"}
        if path in {"/tags", "/ps"}:
            return {"models": [{"name": name} for name in ("test-chat", "test-embed")]}
        if path == "/embed":
            return {"embeddings": [[1.0, 0.0, 0.0] for _ in payload["input"]]}
        if path == "/generate":
            return {"response": "{}", "done": True}
        if path == "/chat":
            return {"message": {"role": "assistant", "content": "{}"}, "done": True}
        pytest.fail(f"Richiesta AI non prevista nel collaudo: {method} {path}")

    monkeypatch.setattr(OllamaHttpClient, "_request", request)
    monkeypatch.setattr(LocalAIService, "_start_managed_ollama", lambda *a, **k: pytest.fail("Il collaudo non avvia o scarica Ollama"))


@pytest.fixture()
def ambiente(tmp_path, monkeypatch):
    _ai_sintetica(monkeypatch)
    monkeypatch.setenv("PCT_SEMAFORO_DB", str(tmp_path / "semaforo_motori.sqlite"))
    monkeypatch.setenv("PCT_SEMAFORO_MOTORI", "1")
    import pct.archivio_letture.presidi as presidi
    from datetime import date

    monkeypatch.setattr(presidi, "oggi_roma", lambda: date(2026, 11, 3))
    app = _app(tmp_path)
    app.config["SENTENZA_ECONOMIC_DB"] = str(tmp_path / "economico" / "sentenza_economic.db")
    app.config.setdefault("FEATURE_FLAGS", {})
    with app.app_context():
        fascicoli = app.extensions["core_runtime"]["get_fascicoli"]()
        fascicolo = fascicoli.nuovo("Bianchi / Delta S.r.l.", TipoFascicolo.CIVILE, nome_cliente="Anna Bianchi",
                                    tribunale="Tribunale di Torino", numero_rg="777", anno_rg=2026,
                                    controparte="Delta S.r.l.")
    return SimpleNamespace(app=app, fascicolo_id=fascicolo.id, tmp=tmp_path)


def _paths(app) -> dict:
    chiavi = ("EMAIL_CASELLA_DB", "FASCICOLI_DB", "FASCICOLI_DOCS", "SCADENZIARIO_DB", "AGENDA_DB", "PEC_AUDIT_DB")
    return {k: app.config[k] for k in chiavi if app.config.get(k)}


def _ingesta_e_collega(app, fascicolo_id: str, *, sentenza: bytes | None = None) -> str:
    """Fasi 1-2 a monte: la PEC entra nel presidio e il linker la collega con certezza (R.G. + ufficio)."""
    from pct.pec_pipeline import canonical_json, iso_now
    from web.services.pec_pipeline_runtime import repository_from_paths

    repo = repository_from_paths(_paths(app), tenant_label="default")
    esito = repo.ingest_mime(_pec_sentenza(sentenza or _pdf(RIGHE_SENTENZA)), account_email="studio@pec.example.test",
                             folder="INBOX", imap_uid="INBOX:UID:777", actor="pytest")
    repo.run_pending_jobs(limit=40)
    message_id = str(esito["id"])
    with repo.connect() as conn:
        versione = repo.latest_parsed_row(conn, message_id)
        conn.execute(
            "INSERT INTO pec_fascicolo_links (id, message_id, parsed_version_id, fascicolo_id, score, status, seeds_json, candidates_json, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (uuid.uuid4().hex, message_id, versione["id"], fascicolo_id, 1.0, "ruolo_certificato_ufficio",
             canonical_json({}), canonical_json([]), iso_now()),
        )
        conn.execute("UPDATE pec_messages SET linked_fascicolo_id=?, status='linked' WHERE id=?", (fascicolo_id, message_id))
    return message_id


def _lavori(app):
    """I lavori della catena per le fasi 2-5, con la stessa chiamata e lo stesso contesto dello scheduler."""
    from pct.scheduler_notturno.guardia import custodisci

    def pec_nel_fascicolo():
        with app.app_context():
            from web.services.pec_fascicolo_documenti_runtime import limite_recupero, recupero_per_studi

            return recupero_per_studi([("default", _paths(app))], limite=limite_recupero(app.config))

    def letture():
        with app.app_context():
            from web.services.archivio_letture_runtime import lettura_automatica_per_tutti

            return lettura_automatica_per_tutti(app, limite_oggetti=150, usa_marker_scheduler=True)

    def presidio_economico():
        with app.app_context():
            from web.services.fascicoli_presidi_runtime import run_fascicoli_document_economic_presidio_for_all_tenants

            return run_fascicoli_document_economic_presidio_for_all_tenants(app, limit_per_tenant=25, actor="IUSENTRA scheduler")

    funzioni = {
        "pec_fascicolo_documenti_recupero": pec_nel_fascicolo,
        "archivio_letture_automatico": letture,
        "fascicoli_document_economic_presidio": presidio_economico,
    }
    return {nome: SimpleNamespace(func=custodisci(nome, f), args=(), kwargs={}, next_run_time=datetime.now())
            for nome, f in funzioni.items()}


def _esegui_notte(registro_notte, lavori, sfondo, *, ocr_in_coda=lambda: 0, giri_massimi: int = 400):
    """Un passo per giro, come il lavoro ``sequenza_notturna``; l'orologio avanza di 2 minuti a ogni lettura."""
    from datetime import timedelta
    from zoneinfo import ZoneInfo

    from pct.scheduler_notturno import catena

    ambiente = catena.Ambiente(trova_lavoro=lavori.get, memoria_libera_mb=lambda: 8000,
                               ocr_in_coda=ocr_in_coda, scarica_ai_locale=lambda: [])
    orologio = {"ora": datetime(2026, 11, 3, 21, 31, tzinfo=ZoneInfo(ROMA))}

    def adesso():
        orologio["ora"] += timedelta(minutes=2)
        sfondo.esegui()  # le letture in sfondo avanzano mentre la catena aspetta il giro successivo
        return orologio["ora"]

    esiti = []
    for _ in range(giri_massimi):
        esito = catena.esegui_passo(registro_notte, ambiente, adesso=adesso)
        sfondo.esegui()
        if esito.get("skipped") and "conclusa" in str(esito.get("message")):
            break
        esiti.append(esito)
    return esiti


def test_pec_con_sentenza_in_zip_completa_il_fascicolo_in_una_notte(ambiente, monkeypatch):
    import web.services.archivio_letture_runtime as archivio
    from pct.scheduler_notturno.registro import RegistroNotte

    app, fascicolo_id = ambiente.app, ambiente.fascicolo_id
    from pct.scheduler_notturno import catena

    sfondo = _LettureInSfondo()
    monkeypatch.setattr(archivio, "threading", SimpleNamespace(Thread=sfondo.Thread, Lock=threading.Lock, get_ident=threading.get_ident))
    message_id = _ingesta_e_collega(app, fascicolo_id)
    registro_notte = RegistroNotte(ambiente.tmp / "scheduler_registry.sqlite")
    esiti = _esegui_notte(registro_notte, _lavori(app), sfondo)
    eseguiti = {e["lavoro"]: e["esito"] for e in esiti if e.get("lavoro")}
    assert eseguiti["pec_fascicolo_documenti_recupero"] == "completato", esiti
    assert eseguiti["archivio_letture_automatico"] == "completato", esiti
    assert eseguiti["fascicoli_document_economic_presidio"] == "completato", esiti

    with app.app_context():
        from web.services.registro_letture_runtime import registro_corrente, tenant_corrente

        fascicolo = app.extensions["core_runtime"]["get_fascicoli"]().get(fascicolo_id)
        nomi = {d.nome_originale or d.nome: d for d in fascicolo.documenti}
        # 1. documento ed .eml nel fascicolo, con la provenienza della PEC.
        assert "321s.pdf" in nomi, sorted(nomi)
        assert any(d.tipo == TipoDocumento.COMUNICAZIONE and str(d.nome).endswith(".eml") for d in fascicolo.documenti)
        assert f"iusentra:pec:{message_id}" in nomi["321s.pdf"].tags
        # 2. testo letto e nessun oggetto «da leggere» per i motori.
        registro, tenant = registro_corrente(), tenant_corrente()
        assert registro.da_leggere(tenant, fascicolo_id, "motore_documenti", tipi=("documento",)) == []
        assert registro.da_leggere(tenant, fascicolo_id, "motore_pec", tipi=("pec", "allegato_pec")) == []
        # 3. sentenza riconosciuta e definizione automatica (annullabile).
        assert fascicolo.stato == StatoFascicolo.DEFINITO, fascicolo.stato
        from web.services.sentenza_proposte_runtime import proposte_sentenza_payload

        proposte = proposte_sentenza_payload(fascicolo)
        (voce,) = proposte["automatiche"]
        assert voce["numero"] == "321" and voce["definito"] and voce["dataDefinizione"] == "2026-10-15"
        # 4. credito certo: condannata la controparte, beneficiario il cliente, importo unico (art. 91 c.p.c.).
        from web.services.sentenza_economic_runtime import _repo

        crediti = [e for e in _repo().list_economic_events(tenant, fascicolo_id=fascicolo_id) if e["event_type"].startswith("apri_credito")]
        assert len(crediti) == 1 and crediti[0]["status"] == "confirmed", crediti
        assert crediti[0]["event_type"] == "apri_credito_cliente" and float(crediti[0]["amount"]) == 2500.0
        # 5. la sentenza non crea udienze o termini futuri da confermare: nessuna scadenza inventata.
        assert not [f for f in registro.fatti(tenant, fascicolo_id) if f.campo in {"udienza", "termine"}]

    # Il presidio economico (fase 5) chiede una verifica del contributo unificato: l'evento lo legge il primo giro
    # della coda (alle 07:33 di giorno, o la fase 4 della notte dopo). Dopo quel giro la coda è vuota.
    from tests.test_document_ai_controller41 import trace_reads

    nuove_aperture = trace_reads(monkeypatch, [Path(app.config["FASCICOLI_DOCS"]) / d.percorso for d in fascicolo.documenti])
    with app.app_context():
        from web.services.archivio_letture_runtime import lettura_automatica_per_tutti

        lettura_automatica_per_tutti(app, limite_oggetti=150, usa_marker_scheduler=True)
    sfondo.esegui()
    with app.app_context():
        assert registro_corrente().eventi_da_riprendere(tenant_corrente()) == []
    assert nuove_aperture == []

    # L'avvocato può annullare la definizione automatica: il fascicolo torna in corso.
    with app.test_request_context("/"):
        from web.services.sentenza_proposte_runtime import decidi_definizione, proposte_sentenza_payload

        fascicolo = app.extensions["core_runtime"]["get_fascicoli"]().get(fascicolo_id)
        (voce,) = proposte_sentenza_payload(fascicolo)["automatiche"]
        decidi_definizione(fascicolo, voce["id"], esito="annulla", utente="avv1")
    with app.app_context():
        from pct.fascicoli import GestioneFascicoli

        riletto = GestioneFascicoli(db_path=app.config["FASCICOLI_DB"], documents_dir=app.config["FASCICOLI_DOCS"]).get(fascicolo_id)
        assert riletto.stato == StatoFascicolo.IN_CORSO, [(a.stato_precedente, a.stato_nuovo) for a in riletto.avanzamento]

    # Il registro della notte riporta ogni passo, in ordine.
    passi = [e["lavoro"] for e in esiti if e.get("lavoro")]
    assert passi.index("pec_fascicolo_documenti_recupero") < passi.index("archivio_letture_automatico") < passi.index(
        "fascicoli_document_economic_presidio")


# --- correzioni emerse dal collaudo ---------------------------------------------------------------------------

def test_passo_ripetuto_si_ferma_quando_i_totali_sono_a_zero():
    """«limite» e «studi» non sono lavoro: il recupero PEC a vuoto non si ripete per 40 minuti."""
    from pct.scheduler_notturno.catena import _niente_da_fare

    assert _niente_da_fare({"ok": True, "limite": 100, "studi": 1, "totals": {"esaminati": 0, "restano": 0, "errori": 0}})
    assert _niente_da_fare({"ok": True, "limite": 100, "studi": 1, "totals": {"esaminati": 3, "restano": 0}})
    assert not _niente_da_fare({"ok": True, "limite": 100, "studi": 1, "totals": {"esaminati": 3, "restano": 1}})
    # Letture: eventi pronti o letture in sfondo ancora vive tengono aperto il passo.
    assert not _niente_da_fare({"ok": True, "mode": "event_queue", "totals": {"esaminati": 0, "restano": 2}})
    assert _niente_da_fare({"ok": True, "mode": "event_queue", "totals": {"esaminati": 0, "restano": 0}})
    assert not _niente_da_fare({"ok": True, "lette": 2, "errori": 0})  # catalogo Lex: si ripete finché legge
    assert _niente_da_fare(None)


def test_passo_ripetuto_rilascia_lo_scheduler_e_riprende_dal_registro(tmp_path, monkeypatch):
    from pct.scheduler_notturno import catena
    from pct.scheduler_notturno.registro import RegistroNotte
    from pct.scheduler_notturno.sequenza import Fase, Passo

    passo = Passo("x", ripeti_minuti=40)
    fase = Fase(1, "letture", "", (passo,))
    monkeypatch.setattr(catena, "passi_in_ordine", lambda: [(fase, passo)])
    giri = iter([{"totals": {"esaminati": 1}}, {"totals": {"esaminati": 1}}, {"totals": {"esaminati": 0}}])
    momento = datetime(2026, 11, 3, 22, 0, tzinfo=ZoneInfo("Europe/Rome"))
    job = SimpleNamespace(func=lambda: next(giri), args=(), kwargs={}, next_run_time=momento)
    amb = catena.Ambiente(lambda _nome: job, lambda: 8000, lambda: 0, lambda: [])
    db = tmp_path / "scheduler.sqlite"

    for i in range(2):
        ora = momento + timedelta(minutes=i)
        registro = RegistroNotte(db)
        assert catena.esegui_passo(registro, amb, ora, adesso=lambda: ora)["esito"] == "in_corso"
        assert registro.avanzamento("2026-11-03")["indice"] == 0

    ora = momento + timedelta(minutes=2)
    registro = RegistroNotte(db)
    assert catena.esegui_passo(registro, amb, ora, adesso=lambda: ora)["esito"] == "completato"
    assert registro.avanzamento("2026-11-03")["conclusa"] == 1
    assert [r["esito"] for r in registro.passi("2026-11-03")] == ["completato"]
    esito = registro.passo("2026-11-03", 0)["risultato"]
    assert [giro["totals"]["esaminati"] for giro in esito["giri"]] == [1, 1, 0]


@pytest.mark.parametrize("intestazione", [
    "TRIBUNALE DI TORINO REPUBBLICA ITALIANA-IN NOME DEL POPOLO ITALIANO Il Tribunale di Torino, in composizione monocratica,",
    "TRIBUNALE DI TORINO IN NOME DEL POPOLO ITALIANO Il Giudice",
    "REPUBBLICA ITALIANA IN NOME DEL POPOLO ITALIANO TRIBUNALE ORDINARIO DI TORINO Sezione Prima civile",
])
def test_intestazione_su_una_riga_non_cambia_l_ufficio(intestazione):
    """Righe unite dall'estrazione del testo: la formula d'intestazione (art. 132 c.p.c.) chiude l'ufficio."""
    from pct.pec_case_identity import document_case_identity_evidence

    fascicolo = SimpleNamespace(nome_cliente="Anna Bianchi", numero_rg="777", anno_rg="2026", tribunale="Tribunale di Torino",
                                id_cliente="")
    esito = document_case_identity_evidence(intestazione + " SENTENZA nella causa R.G. n. 777/2026 tra BIANCHI ANNA (attrice)",
                                            fascicolo)
    assert esito["office_match"] and esito["complete_match"], esito


def test_lettura_in_sfondo_nello_studio_unico_non_si_ferma_sulle_discordanze():
    """Studio unico: le discordanze restano non disponibili (V48) con un errore riconoscibile, che la lettura in
    sfondo salta invece di chiudere in errore il fascicolo (l'avanzamento resta dimostrato dal test sopra)."""
    import inspect

    import web.services.archivio_letture_runtime as archivio
    from web.services.discordanze_letture_runtime import StudioNonIdentificato

    assert issubclass(StudioNonIdentificato, RuntimeError)
    assert "except StudioNonIdentificato" in inspect.getsource(archivio.avvia_lettura_in_background)


def _due_studi(tmp_path, app):
    """Registro con due studi e una casella PEC ciascuno, come sul server."""
    import json as _json

    registro = tmp_path / "tenants.json"
    studi = {slug: {"id": f"id-{slug}", "slug": slug, "storage_key": f"key-{slug}", "nome": slug, "stato": "attivo"}
             for slug in ("alfa", "beta")}
    registro.write_text(_json.dumps(studi), encoding="utf-8")
    app.config.update(MULTI_TENANT=True, TENANTS_REGISTRY=str(registro))
    caselle = {}
    for slug in studi:
        email = tmp_path / "tenants" / f"key-{slug}" / "email"
        email.mkdir(parents=True)
        caselle[slug] = email / "casella.json"
    return caselle


def test_due_studi_e_due_caselle_il_presidio_pec_non_usa_il_contesto_di_un_altro_studio(tmp_path):
    """Prova sul server del 04/11/2026 (2.480.2): «La casella richiesta non appartiene allo studio corrente».

    Nasce in web/services/email_storage_runtime._context_for_path quando ``g.tenant`` è uno studio e la casella
    è di un altro. Senza contesto (come lo scheduler) ogni casella si attribuisce al suo studio dal registro.
    """
    import inspect

    from flask import g

    import pct.scheduler as scheduler_mod
    from pct.tenant import StudioLegale
    from web.services.email_storage_runtime import _context_for_path

    app = _app(tmp_path)
    caselle = _due_studi(tmp_path, app)
    with app.app_context():
        for slug, casella in caselle.items():
            owner, _root = _context_for_path(casella.resolve())
            assert owner.slug == slug
    with app.test_request_context("/"):
        g.tenant = StudioLegale(id="id-alfa", slug="alfa", storage_key="key-alfa")
        with pytest.raises(RuntimeError, match="non appartiene allo studio corrente"):
            _context_for_path(caselle["beta"].resolve())
    # Il presidio PEC dello scheduler non entra più in un contesto di richiesta per studio.
    assert "contesto_studio" not in inspect.getsource(scheduler_mod)


def test_recupero_pec_con_due_studi_scrive_gli_eventi_nel_registro_di_ciascuno(tmp_path, monkeypatch):
    """Nessun contesto web: ogni studio scrive nel proprio registro con il proprio identificativo; uno studio
    guasto non ferma l'altro."""
    from flask import has_request_context

    import web.services.pec_fascicolo_documenti_runtime as runtime
    from pct.registro_letture import RegistroLetture
    from pct.tenant import DatabaseConfig

    app = _app(tmp_path)
    app.config.update(MULTI_TENANT=True)
    percorsi = {slug: {
        "FASCICOLI_DB": str(tmp_path / slug / "fascicoli" / "fascicoli.json"),
        "STUDIO_DB": str(tmp_path / slug / "studio.db"),
        "_TENANT_DATABASE_CONFIG": DatabaseConfig(mode="SQLITE"),
        "_TENANT_LETTURE_ID": slug,
    } for slug in ("alfa", "beta", "guasto")}
    contesti: list[bool] = []

    def recupera(repo, *, limite, eventi=None):
        if repo.slug == "guasto":
            raise OSError("casella non leggibile")
        contesti.append(has_request_context())
        eventi(f"F-{repo.slug}", 1, True)
        return {"ok": True, "esaminati": 1, "restano": 0}

    monkeypatch.setattr(runtime, "recupera_storico", recupera)
    monkeypatch.setattr(runtime, "repository_from_paths", lambda paths, tenant_label="": SimpleNamespace(slug=tenant_label))
    monkeypatch.setattr(runtime, "_notifiche_l53", lambda repo: {})
    with app.app_context():
        esito = runtime.recupero_per_studi([(s, p) for s, p in percorsi.items()], limite=10)
    assert contesti == [False, False]
    assert esito["totals"]["errori"] == 1 and esito["totals"]["esaminati"] == 2
    for slug in ("alfa", "beta"):
        registro = RegistroLetture(Path(percorsi[slug]["FASCICOLI_DB"]).resolve().parent.parent / "intelligence" / "registro_letture.db")
        assert [e["fascicolo_id"] for e in registro.eventi_da_riprendere(slug)] == [f"F-{slug}"]


def test_riletture_e_verifiche_periodiche_valgono_anche_nella_sera_della_catena():
    """La fase 4 della catena parte verso le 22: riletture, verifiche e riprese devono poter partire anche lì."""
    from datetime import time

    from pct.scheduler_notturno import finestra
    from web.services.archivio_letture_runtime import ORE_RILETTURA

    assert finestra.inizio() <= time(21, 59)
    assert {21, 22, 23, 0, 3, 5} <= set(ORE_RILETTURA)
    assert not {8, 11, 14, 18} & set(ORE_RILETTURA)


# --- sentenza scansionata: OCR nella stessa notte -------------------------------------------------------------

def _pdf_senza_testo() -> bytes:
    """Una scansione: solo grafica, nessun testo estraibile."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    buffer = io.BytesIO()
    pagina = canvas.Canvas(buffer, pagesize=A4)
    pagina.rect(60, 400, 400, 300, fill=1)
    pagina.save()
    return buffer.getvalue()


def test_sentenza_scansionata_arrivata_stanotte_e_letta_nella_stessa_notte(ambiente, monkeypatch):
    import pct.ocr_worker as worker
    import web.services.archivio_letture_runtime as archivio
    from pct.scheduler_notturno import catena
    from pct.scheduler_notturno.registro import RegistroNotte
    from web.services.ocr_runtime import OCRRuntime

    app, fascicolo_id = ambiente.app, ambiente.fascicolo_id
    ocr = OCRRuntime(queue_db_path=str(ambiente.tmp / "ocr_jobs.db"))
    app.extensions["ocr_runtime"] = ocr
    letture_ocr = []

    def estrai_testo(*args):
        letture_ocr.append(args)
        return "\n".join(RIGHE_SENTENZA)

    monkeypatch.setattr(worker, "ocr_estrai_testo", estrai_testo)
    sfondo = _LettureInSfondo()
    monkeypatch.setattr(archivio, "threading", SimpleNamespace(Thread=sfondo.Thread, Lock=threading.Lock, get_ident=threading.get_ident))
    _ingesta_e_collega(app, fascicolo_id, sentenza=_pdf_senza_testo())

    def ocr_in_coda() -> int:
        in_coda = ocr.store.pending_count()
        for _ in range(in_coda):  # worker, claim e pubblicazione reali; solo l'estrazione è sintetica
            worker._lavora_un_job(ocr.store, "prova-notte", app=app)
        return in_coda

    esiti = _esegui_notte(RegistroNotte(ambiente.tmp / "scheduler_registry.sqlite"), _lavori(app), sfondo, ocr_in_coda=ocr_in_coda)
    passi = [e.get("lavoro") for e in esiti if e.get("lavoro")]
    assert passi.index("archivio_letture_automatico") < passi.index("__attesa_ocr_letture") < passi.index("archivio_letture_dopo_ocr")
    assert len(letture_ocr) == 1, "la scansione va all'OCR dopo la prima lettura e prima della seconda"
    assert ocr.store.status_snapshot()["errori"] == 0
    assert ocr.store.pending_count() == 0
    with app.app_context():
        fascicolo = app.extensions["core_runtime"]["get_fascicoli"]().get(fascicolo_id)
        assert fascicolo.stato == StatoFascicolo.DEFINITO, fascicolo.stato


def test_errore_del_controllo_economico_non_ferma_la_lettura(tmp_path, monkeypatch):
    """Il guard conserva le letture positive; riparte solo la consegna economica fallita."""
    import web.services.sentenza_economic_runtime as economia
    from pct.registro_letture.controller_modello import PresidiNonDisponibili
    from tests.test_archivio_letture_runtime import _seed
    from tests.test_document_ai_controller41 import trace_reads

    _ai_sintetica(monkeypatch)
    app = _app(tmp_path)
    fascicolo_id, _d, _r = _seed(app)
    analisi_reale = economia.ensure_fascicolo_sentenza_economic_analysis

    def guasto(_fid):
        raise OSError("archivio economico non leggibile")

    monkeypatch.setattr(economia, "ensure_fascicolo_sentenza_economic_analysis", guasto)
    with app.test_request_context("/"):
        from web.services.archivio_letture_runtime import leggi_fascicolo
        from web.services.registro_letture_runtime import registro_corrente, tenant_corrente

        fascicolo = app.extensions["core_runtime"]["get_fascicoli"]().get(fascicolo_id)
        reads = trace_reads(monkeypatch, [Path(app.config["FASCICOLI_DOCS"]) / d.percorso for d in fascicolo.documenti])
        with pytest.raises(PresidiNonDisponibili, match="archivio economico non leggibile"):
            leggi_fascicolo(fascicolo, recupera_metadati=True)
        registro, tenant = registro_corrente(), tenant_corrente()
        prima = registro.letture(tenant, fascicolo_id, lettore="motore_documenti")
        assert len(prima) == 2 and all(r.stato == "letto" for r in prima)
        righe = registro_corrente().righe_fascicoli(tenant_corrente(), lettore="presidio_economico")
        assert any(r.get("stato") == "errore" and r.get("fascicolo_id") == fascicolo_id for r in righe), righe
        reads.clear()
        monkeypatch.setattr(economia, "ensure_fascicolo_sentenza_economic_analysis", analisi_reale)
        esito = leggi_fascicolo(fascicolo, recupera_metadati=True)
        assert esito["documenti"]["letti"] == 0 and esito["fermo"]
        assert reads == [] and registro.letture(tenant, fascicolo_id, lettore="motore_documenti") == prima
        assert not esito["economia"].get("errore")


@pytest.mark.parametrize("formato", [".eml", ".msg"])
def test_comunicazione_con_sentenza_allegata_non_definisce_il_fascicolo(ambiente, formato):
    from web.services.sentenza_proposte_runtime import esamina_oggetto

    with ambiente.app.app_context():
        fascicolo = ambiente.app.extensions["core_runtime"]["get_fascicoli"]().get(ambiente.fascicolo_id)
    fonte = SimpleNamespace(nome="comunicazione" + formato, sha256="a" * 64, tipo="documento", oggetto_id="fonte")
    documento = SimpleNamespace(tipo=TipoDocumento.COMUNICAZIONE)
    testo = "\n".join(RIGHE_SENTENZA)
    esito = esamina_oggetto(fascicolo=fascicolo, oggetto=fonte, documento=documento,
                           testo=testo, catalogo=("Sentenza", "sentenza"))
    assert esito["pertinente"] is False and esito["proposta"] is False
    fonte.nome = "sentenza.pdf"
    allegato = esamina_oggetto(fascicolo=fascicolo, oggetto=fonte, documento=documento,
                              testo=testo, catalogo=("Sentenza", "sentenza"))
    assert allegato["pertinente"] and allegato["proposta"]
    assert allegato["estremi"] == {"numero": "321", "anno": "2026", "data": "2026-10-15"}


def _presidi_prenotati(tmp_path):
    from pct.registro_letture import RegistroLetture

    registro = RegistroLetture(tmp_path / "presidi.db")
    registro.accoda_evento("studio-a", "fascicolo", presidi=True)
    evento = registro.reclama_evento("studio-a", "fascicolo", "worker-a")
    assert evento and evento["presidi"]
    return registro, evento["generation"]


def test_presidi_completati_e_cache_si_pubblicano_insieme_nello_studio_proprietario(tmp_path):
    import sqlite3

    from pct.registro_letture.pubblicazione import completa_presidi_evento

    registro, generazione = _presidi_prenotati(tmp_path)
    registro.accoda_evento("studio-b", "fascicolo", presidi=True)
    registro.accoda_evento("studio-a", "altro-fascicolo", presidi=True)
    assert registro.presidi_in_corso("studio-a", "fascicolo")
    with registro.evento_in_corso("studio-a", "fascicolo", "worker-a", generazione):
        with registro.pubblicazione_evento():
            completa_presidi_evento(registro)
            assert not registro.presidi_in_corso("studio-a", "fascicolo")
            assert registro.presidi_in_corso("studio-b", "fascicolo")
            assert registro.presidi_in_corso("studio-a", "altro-fascicolo")
            # La consultazione esterna non vede un positivo prima della cache.
            with sqlite3.connect(f"file:{registro.db_path}?mode=ro", uri=True) as esterno:
                assert esterno.execute(
                    "SELECT claimed_presidi FROM letture_eventi WHERE tenant_id=? AND fascicolo_id=?",
                    ("studio-a", "fascicolo"),
                ).fetchone()[0] == 1
            registro.payload_cache_set("studio-a", "fascicolo", "scheda", '{"pronta":true}', expires_at="2099-01-01")
    assert not registro.presidi_in_corso("studio-a", "fascicolo")
    assert registro.payload_cache_get("studio-a", "fascicolo", "scheda") == '{"pronta":true}'


def test_cache_rifiutata_ripristina_i_presidi_da_concludere(tmp_path, monkeypatch):
    from pct.registro_letture.controller_modello import PresidiNonDisponibili
    from pct.registro_letture.pubblicazione import completa_presidi_evento
    from web.blueprints import api_v1_react as api
    from web.services import archivio_letture_runtime as runtime, obblighi_notifica_sintesi

    registro, generazione = _presidi_prenotati(tmp_path)
    monkeypatch.setattr(obblighi_notifica_sintesi, "leggi_completi", lambda fid: [])
    monkeypatch.setattr(api, "prepara_lettura_in_cache", lambda fid: False)
    with registro.evento_in_corso("studio-a", "fascicolo", "worker-a", generazione):
        with pytest.raises(PresidiNonDisponibili, match="ancora da preparare"):
            with registro.pubblicazione_evento():
                completa_presidi_evento(registro)
                runtime._prepara_lettura("fascicolo")
    assert registro.presidi_in_corso("studio-a", "fascicolo")
    assert registro.esito_evento("studio-a", "fascicolo")["stato"] == "running"


def test_presidi_conclusi_non_cancellano_la_richiesta_successiva(tmp_path):
    from pct.registro_letture.pubblicazione import completa_presidi_evento

    registro, generazione = _presidi_prenotati(tmp_path)
    registro.accoda_evento("studio-a", "fascicolo", presidi=True)
    with registro.evento_in_corso("studio-a", "fascicolo", "worker-a", generazione):
        with registro.pubblicazione_evento():
            completa_presidi_evento(registro)
            assert registro.presidi_in_corso("studio-a", "fascicolo")
    assert registro.concludi_evento("studio-a", "fascicolo", "worker-a", generazione, riuscito=True)
    successivo = registro.reclama_evento("studio-a", "fascicolo", "worker-b")
    assert successivo["generation"] > generazione and successivo["presidi"]


def test_prenotazione_persa_non_conferma_i_presidi_del_nuovo_worker(tmp_path):
    from pct.registro_letture.controller_modello import PrenotazionePersa
    from pct.registro_letture.pubblicazione import completa_presidi_evento

    registro, generazione = _presidi_prenotati(tmp_path)
    with pytest.raises(PrenotazionePersa, match="fuori dalla pubblicazione"):
        completa_presidi_evento(registro)
    with registro.connection() as conn:
        conn.execute("UPDATE letture_eventi SET lease_until='2000-01-01T00:00:00Z'")
    nuovo = registro.reclama_evento("studio-a", "fascicolo", "worker-b")
    assert nuovo and nuovo["presidi"]
    with registro.evento_in_corso("studio-a", "fascicolo", "worker-a", generazione):
        with pytest.raises(PrenotazionePersa), registro.pubblicazione_evento():
            completa_presidi_evento(registro)
    assert registro.presidi_in_corso("studio-a", "fascicolo")
    with registro.connection() as conn:
        assert conn.execute("SELECT worker_id FROM letture_eventi").fetchone()[0] == "worker-b"


def test_lease_scaduta_durante_la_conferma_non_azzera_il_claim(tmp_path, monkeypatch):
    from pct.registro_letture.controller_modello import PrenotazionePersa
    from pct.registro_letture.pubblicazione import completa_presidi_evento

    registro, generazione = _presidi_prenotati(tmp_path)
    with registro.evento_in_corso("studio-a", "fascicolo", "worker-a", generazione):
        with pytest.raises(PrenotazionePersa, match="prima della conferma"), registro.pubblicazione_evento():
            orologio = iter([registro._adesso(), "2099-01-01T00:00:00Z"])
            monkeypatch.setattr(registro, "_adesso", lambda: next(orologio))
            completa_presidi_evento(registro)
    assert registro.presidi_in_corso("studio-a", "fascicolo")


@pytest.mark.parametrize("conferma", [True, False])
def test_cache_reale_non_espone_payload_prima_del_commit_o_dopo_lease_persa(ambiente, monkeypatch, conferma):
    import sqlite3
    from contextlib import nullcontext

    from pct.registro_letture.controller_modello import PrenotazionePersa
    from pct.registro_letture.pubblicazione import completa_presidi_evento
    from web.services.lettura_cache import LetturaPayloadCache, chiave_lettura
    from web.services.registro_letture_runtime import registro_corrente, tenant_corrente

    cache = LetturaPayloadCache()
    app, fid = ambiente.app, ambiente.fascicolo_id
    directory = ambiente.tmp / "cache-transazione"
    app.config["LETTURA_FASCICOLO_CACHE_DIR"] = str(directory)
    with app.test_request_context("/"):
        registro, tenant = registro_corrente(), tenant_corrente()
        registro.accoda_evento(tenant, fid, presidi=True)
        evento = registro.reclama_evento(tenant, fid, "worker-cache")
        key = chiave_lettura(tenant, fid)
        outcome = nullcontext() if conferma else pytest.raises(PrenotazionePersa)
        with outcome, monkeypatch.context() as patch:
            with registro.evento_in_corso(tenant, fid, "worker-cache", evento["generation"]), registro.pubblicazione_evento():
                completa_presidi_evento(registro)
                cache.set(key, b'{"pronta":true}')
                assert cache.get(key) == b'{"pronta":true}'
                assert cache._memory.get(key) is None
                assert not list(directory.glob("*.json"))
                with sqlite3.connect(f"file:{registro.db_path}?mode=ro", uri=True) as esterno:
                    assert esterno.execute("SELECT COUNT(*) FROM letture_payload_cache").fetchone()[0] == 0
                if not conferma:
                    patch.setattr(registro, "_adesso", lambda: "2099-01-01T00:00:00Z")
        assert cache.get(key) == (b'{"pronta":true}' if conferma else None)
        assert registro.presidi_in_corso(tenant, fid) is not conferma
        assert not list(directory.glob("*.json"))


def test_errore_sql_nella_pubblicazione_non_crea_ripieghi_in_memoria_o_su_file(ambiente, monkeypatch):
    from pct.registro_letture import RegistroLetture
    from pct.registro_letture.pubblicazione import completa_presidi_evento
    from web.services.lettura_cache import LetturaPayloadCache, chiave_lettura
    from web.services.registro_letture_runtime import registro_corrente, tenant_corrente

    cache = LetturaPayloadCache()
    app, fid = ambiente.app, ambiente.fascicolo_id
    directory = ambiente.tmp / "cache-sql-guasto"
    app.config["LETTURA_FASCICOLO_CACHE_DIR"] = str(directory)
    with app.test_request_context("/"):
        registro, tenant = registro_corrente(), tenant_corrente()
        registro.accoda_evento(tenant, fid, presidi=True)
        evento = registro.reclama_evento(tenant, fid, "worker-cache")
        key = chiave_lettura(tenant, fid)

        def non_disponibile(*args, **kwargs):
            raise OSError("cache SQL non disponibile")

        monkeypatch.setattr(RegistroLetture, "payload_cache_set", non_disponibile)
        with registro.evento_in_corso(tenant, fid, "worker-cache", evento["generation"]):
            with pytest.raises(OSError, match="cache SQL non disponibile"), registro.pubblicazione_evento():
                completa_presidi_evento(registro)
                cache.set(key, b'{"pronta":true}')
        assert cache._memory.get(key) is None
        assert not list(directory.glob("*.json"))
        assert registro.presidi_in_corso(tenant, fid)


def test_pubblicazione_sostituisce_cache_precedente_con_stessa_chiave(ambiente, monkeypatch):
    import json
    import time

    from pct.registro_letture.pubblicazione import completa_presidi_evento
    from web.services.lettura_cache import LetturaPayloadCache, chiave_lettura
    from web.services.registro_letture_runtime import registro_corrente, tenant_corrente

    cache = LetturaPayloadCache()
    app, fid = ambiente.app, ambiente.fascicolo_id
    app.config["LETTURA_FASCICOLO_CACHE_DIR"] = str(ambiente.tmp / "cache-precedente")
    with app.test_request_context("/"):
        registro, tenant = registro_corrente(), tenant_corrente()
        registro.accoda_evento(tenant, fid, presidi=True)
        evento = registro.reclama_evento(tenant, fid, "worker-cache")
        key = chiave_lettura(tenant, fid)
        cache.set(key, b'{"revisione":"precedente"}')
        assert cache.get(key) == b'{"revisione":"precedente"}'
        # Copia locale preesistente, prodotta dal precedente ripiego su file.
        data, meta = cache._paths(key)
        data.write_bytes(b'{"revisione":"precedente"}')
        meta.write_text(json.dumps({"key": key, "expires_at": time.time() + 3600}))
        with registro.evento_in_corso(tenant, fid, "worker-cache", evento["generation"]), registro.pubblicazione_evento():
            completa_presidi_evento(registro)
            cache.set(key, b'{"revisione":"corrente"}')
        assert cache.get(key) == b'{"revisione":"corrente"}'
        assert not data.exists() and not meta.exists()
        cache._memory.clear()
        monkeypatch.setattr(cache, "_db_get", lambda key, **kwargs: None)
        assert cache.get(key) is None  # SQL indisponibile non risuscita la copia precedente.


@pytest.mark.parametrize("discordanza", ["studio", "fascicolo", "registro"])
def test_cache_rifiuta_ambito_diverso_dalla_transazione_prenotata(ambiente, monkeypatch, discordanza):
    from pct.registro_letture import RegistroLetture
    from pct.registro_letture.controller_modello import PrenotazionePersa
    from web.services.lettura_cache import LetturaPayloadCache, chiave_lettura
    from web.services.registro_letture_runtime import registro_corrente, tenant_corrente

    cache = LetturaPayloadCache()
    app, fid = ambiente.app, ambiente.fascicolo_id
    estraneo = RegistroLetture(ambiente.tmp / "registro-estraneo.db")
    with app.test_request_context("/"):
        registro, tenant = registro_corrente(), tenant_corrente()
        registro.accoda_evento(tenant, fid, presidi=True)
        evento = registro.reclama_evento(tenant, fid, "worker-cache")
        key = list(chiave_lettura(tenant, fid))
        if discordanza == "studio":
            key[1] = "studio-estraneo@versione"
        elif discordanza == "fascicolo":
            key[2] = "fascicolo-estraneo"
        else:
            monkeypatch.setitem(app.config, "REGISTRO_LETTURE_DB", str(estraneo.db_path))
        with registro.evento_in_corso(tenant, fid, "worker-cache", evento["generation"]):
            with pytest.raises(PrenotazionePersa, match="Cache Lettura"), registro.pubblicazione_evento():
                cache.set(tuple(key), b'{"pronta":true}')
        assert cache._memory.get(tuple(key)) is None
        for owner in (registro, estraneo):
            with owner.connection() as conn:
                assert conn.execute("SELECT COUNT(*) FROM letture_payload_cache").fetchone()[0] == 0


@pytest.mark.parametrize("lettore_in_ritardo", [False, True])
def test_lettore_concorrente_non_ripopola_cache_vecchia_dopo_commit(tmp_path, monkeypatch, lettore_in_ritardo):
    from concurrent.futures import ThreadPoolExecutor
    from flask import Flask

    from pct.registro_letture.pubblicazione import completa_presidi_evento
    from web.services.lettura_cache import LetturaPayloadCache, chiave_lettura
    from web.services.registro_letture_runtime import registro_corrente

    app = Flask("cache-concorrente")
    app.config.update(MULTI_TENANT=False, REGISTRO_LETTURE_DB=str(tmp_path / "registro.db"),
                      LETTURA_FASCICOLO_CACHE_DIR=str(tmp_path / "cache"))
    cache, letto, rilascia = LetturaPayloadCache(), threading.Event(), threading.Event()
    main_thread = threading.get_ident()
    get_sql = cache._db_get

    def sql_con_barriera(key, **kwargs):
        value = get_sql(key, **kwargs)
        if threading.get_ident() != main_thread:
            letto.set()
            if lettore_in_ritardo:
                assert rilascia.wait(10)
        return value

    monkeypatch.setattr(cache, "_db_get", sql_con_barriera)
    with app.test_request_context("/"):
        registro = registro_corrente()
        registro.accoda_evento("single-studio", "fascicolo", presidi=True)
        evento = registro.reclama_evento("single-studio", "fascicolo", "worker-cache")
        key = chiave_lettura("single-studio", "fascicolo")
        cache.set(key, b'{"versione":"precedente"}')

        def consultazione():
            with app.test_request_context("/consultazione"):
                return cache.get(key)

        with ThreadPoolExecutor(max_workers=1) as pool:
            try:
                with registro.evento_in_corso("single-studio", "fascicolo", "worker-cache", evento["generation"]), registro.pubblicazione_evento():
                    completa_presidi_evento(registro)
                    cache.set(key, b'{"versione":"corrente"}')
                    futuro = pool.submit(consultazione)
                    assert letto.wait(10)
                    if not lettore_in_ritardo:
                        assert futuro.result(timeout=10) == b'{"versione":"precedente"}'
            finally:
                rilascia.set()
            assert futuro.result(timeout=10) == b'{"versione":"precedente"}'
        assert cache.get(key) == b'{"versione":"corrente"}'
        assert cache._memory.get(key) is None
