"""La catena di alimentazione dell'archivio dentro l'applicazione.

Qui i due motori incontrano i dati dello studio: i testi dei documenti (nativo
dal PDF, OCR dalla cache dell'indice di ricerca, indice documentale), i
messaggi del presidio PEC con i loro allegati, le date che agenda,
scadenziario, PEC e portale già conoscono (per il collaudo). La lettura è
incrementale per costruzione: si chiede al registro delle letture quali
oggetti i motori non hanno ancora letto e si leggono solo quelli; a lettura
fatta l'oggetto è segnato e non si rilegge finché il suo contenuto non
cambia. Nessuna lettura avviene nella richiesta dell'avvocato: la lettura
automatica gira nello scheduler, in un thread di sfondo al caricamento di un
documento o al collegamento di una PEC, e nel worker OCR a testo pronto.
"""

from __future__ import annotations

import logging
import json
import os
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from pathlib import Path
from typing import Any, Callable, Iterable

from flask import current_app, g, has_app_context, has_request_context

from pct.archivio_letture import VERSIONE_MOTORE_DOCUMENTI, VERSIONE_MOTORE_PEC, fatti_da_allegato, fatti_da_messaggio, leggi_testo, riassunto_archivio
from pct.archivio_letture.ciclo import StatoCiclo, stato_ciclo
from pct.archivio_letture.collaudo import Contesto, contesto_da_fascicolo
from pct.registro_letture.controller_modello import FonteSuperata, PrenotazionePersa, LettureIncomplete, PresidiNonDisponibili
from web.services.archivio_letture_controller import lettura_prenotata, oggetto_letto, pubblicazione_derivata
from web.services.archivio_consegne_esiti import consegna_verificata
from pct.registro_letture import Fatto, Lettura, Oggetto, RegistroLetture, StatoFascicolo
from web.services.archivio_letture_tentativi import (
    OGGETTI_PER_GIRO,
    SECONDI_PER_TURNO,
    errore_di_sistema,
    lettura_non_riuscita,
    progresso_giro,
)
from web.services.lettura_cache import invalida_lettura
from web.services.registro_letture_runtime import (
    _righe_pec_collegate,
    aggiorna_inventario,
    percorso_registro,
    registro_corrente,
    registro_per_percorsi,
    tenant_corrente,
)

logger = logging.getLogger(__name__)
LETTORE_DOCUMENTI = "motore_documenti"
LETTORE_PEC = "motore_pec"
BYTE_MASSIMI_PDF = 8_000_000
BYTE_MASSIMI_EMAIL = 128 * 1024 * 1024
VERSIONE_ESTRAZIONE_FORMATI = "2026.09.17.v4"
_LOCK = threading.Lock()
_IN_CORSO: set[tuple[str, str]] = set()
# Letture in sfondo vive nel processo dello scheduler (thread e loro riprese a 30 secondi). Il tick di ogni minuto
# ne avviava fino a 20 per studio senza contare quelle ancora in corso: il 02/11/2026, con 241 fascicoli rimessi in
# coda, il processo è arrivato a 112 thread e 18 GB ed è stato chiuso tre volte dal kernel per memoria esaurita.
LETTURE_CONCORRENTI = 2
_ATTIVE: set[tuple[str, str]] = set()
_SCHEDULER_IDLE_MARKER = "archivio_letture_scheduler_idle.json"
_SCHEDULER_IDLE_ORE_DEFAULT = 24
ROME = ZoneInfo("Europe/Rome")


def _testo(valore: Any) -> str:
    return " ".join(str(valore or "").split()).strip()


def _adesso_utc() -> datetime:
    return datetime.now(timezone.utc)


def _iso_utc(valore: datetime) -> str:
    return valore.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _leggi_iso_utc(valore: Any) -> datetime | None:
    testo = str(valore or "").strip()
    if not testo:
        return None
    try:
        letto = datetime.fromisoformat(testo.replace("Z", "+00:00"))
    except ValueError:
        return None
    return letto if letto.tzinfo else letto.replace(tzinfo=timezone.utc)


def _scheduler_idle_ore(app: Any | None = None) -> int:
    raw = ""
    try:
        raw = str((getattr(app, "config", {}) or {}).get("IUSENTRA_ARCHIVIO_LETTURE_IDLE_ORE") or "")
    except Exception:
        raw = ""
    raw = raw or os.getenv("IUSENTRA_ARCHIVIO_LETTURE_IDLE_ORE", "")
    try:
        ore = int(str(raw or "").strip())
    except (TypeError, ValueError):
        ore = _SCHEDULER_IDLE_ORE_DEFAULT
    return max(0, ore)


def _scheduler_idle_path(paths: dict[str, Any] | None = None) -> Path:
    registro_path = Path(percorso_registro(paths or {})).resolve()
    return registro_path.parent / _SCHEDULER_IDLE_MARKER


def _scheduler_idle_attivo(app: Any, paths: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """Vero quando il giro schedulato può saltare la scansione pesante.

    Il marker è volutamente tenant-aware e vive accanto al registro delle
    letture: non è fonte di dati processuali, è solo il semaforo che evita di
    riesaminare ogni dieci minuti fascicoli già confermati.
    """
    if _scheduler_idle_ore(app) <= 0:
        return None
    percorso = _scheduler_idle_path(paths)
    try:
        dati = json.loads(percorso.read_text(encoding="utf-8"))
    except Exception:
        return None
    if dati.get("versione_documenti") != VERSIONE_MOTORE_DOCUMENTI or dati.get("versione_pec") != VERSIONE_MOTORE_PEC:
        return None
    fino_a = _leggi_iso_utc(dati.get("fino_a"))
    if fino_a is None or fino_a <= _adesso_utc():
        return None
    return dati


def _scrivi_scheduler_idle(app: Any, paths: dict[str, Any] | None, report: dict[str, Any]) -> None:
    percorso = _scheduler_idle_path(paths)
    deve_restare_attivo = (
        int(report.get("documenti_letti") or 0) == 0
        and int(report.get("pec_lette") or 0) == 0
        and int(report.get("senza_testo") or 0) == 0
        and int(report.get("promossi") or 0) == 0
        and int(report.get("restano") or 0) == 0
    )
    if not deve_restare_attivo or _scheduler_idle_ore(app) <= 0:
        try:
            percorso.unlink(missing_ok=True)
        except Exception:
            logger.debug("Marker inattività letture non rimosso: %s", percorso, exc_info=True)
        return
    adesso = _adesso_utc()
    dati = {
        "stato": "fermo",
        "ultimo_giro": _iso_utc(adesso),
        "fino_a": _iso_utc(adesso + timedelta(hours=_scheduler_idle_ore(app))),
        "versione_documenti": VERSIONE_MOTORE_DOCUMENTI,
        "versione_pec": VERSIONE_MOTORE_PEC,
        "fascicoli": int(report.get("fascicoli") or 0),
        "esaminati_ultimo_giro": int(report.get("esaminati") or 0),
    }
    try:
        percorso.parent.mkdir(parents=True, exist_ok=True)
        temporaneo = percorso.with_suffix(percorso.suffix + ".tmp")
        temporaneo.write_text(json.dumps(dati, ensure_ascii=False, indent=2), encoding="utf-8")
        temporaneo.replace(percorso)
    except Exception:
        logger.debug("Marker inattività letture non scritto: %s", percorso, exc_info=True)


def riattiva_scheduler_letture(paths: dict[str, Any] | None = None) -> None:
    """Rimuove il marker di inattività quando un evento reale cambia il fascicolo."""
    try:
        _scheduler_idle_path(paths).unlink(missing_ok=True)
    except Exception:
        logger.debug("Marker inattività letture non riattivato", exc_info=True)


def _report_scheduler_saltato(marker: dict[str, Any]) -> dict[str, Any]:
    fascicoli = int(marker.get("fascicoli") or 0)
    return {
        "fascicoli": fascicoli,
        "esaminati": 0,
        "documenti_letti": 0,
        "pec_lette": 0,
        "fatti": 0,
        "verificati": 0,
        "promossi": 0,
        "senza_testo": 0,
        "restano": 0,
        "saltati": fascicoli,
        "fermo": True,
        "prossimo_controllo": str(marker.get("fino_a") or ""),
    }


# ---- i testi di un documento --------------------------------------------------

def _formato_documento(documento: Any) -> str:
    # Il titolo della PEC non è il nome fisico del file acquisito.
    for campo in ("percorso", "nome_originale", "nome"):
        estensione = Path(str(getattr(documento, campo, "") or "")).suffix.lower()
        if estensione in {".eml", ".pdf", ".zip", ".p7m", ".xml", ".docx", ".doc", ".txt", ".rtf"}:
            return estensione
    return ""


def _bytes_documento(fascicolo_id: str, documento: Any, *, solleva: bool = False) -> bytes:
    """I byte in chiaro del documento conservato; vuoto se non si possono leggere.

    ``solleva`` (motore dei documenti): il guasto del file risale come eccezione del SOLO documento, così la
    ricevuta porta il motivo vero (file assente, permessi, cifrato danneggiato, file alterato) e non «senza
    testo». Un file i cui byte non corrispondono all'impronta registrata è un errore di quel documento
    (``stored_file_altered``, art. 20 CAD), mai la perdita della prenotazione dell'intero fascicolo.
    """
    try:
        from pct.document_crypto import decrypt_doc
        from pct.document_intelligence.reading_controller import OriginaleAlterato
        from pct.document_intelligence.security import DocumentAIValidationError
        from web.helpers import get_fascicoli

        # Non riusare un manager messo in cache in una lettura precedente della
        # stessa richiesta: un documento appena caricato o sostituito deve essere
        # visibile subito e letto solo lui.
        manager = get_fascicoli()
        percorso = manager.percorso_documento_lettura(fascicolo_id, str(documento.id))
        limit = BYTE_MASSIMI_EMAIL
        if not percorso.exists():
            raise FileNotFoundError(str(percorso))
        if percorso.stat().st_size > limit:
            raise DocumentAIValidationError("File superiore al limite configurato per la lettura.")
        import hashlib
        raw = percorso.read_bytes()
        archive = hashlib.sha256(raw).hexdigest()
        expected = str(getattr(documento, "hash_sha256", "") or "").lower()
        if expected and archive != expected:
            raise OriginaleAlterato()
        data = decrypt_doc(raw)
        registro = registro_corrente()
        if registro.lettura_corrente() is not None:
            registro.registra_impronta_contenuto(
                tenant_corrente(), fascicolo_id, "documento", str(documento.id),
                sha256=hashlib.sha256(data).hexdigest(), sha256_archivio=archive,
                dimensione=len(data))
        return data
    except PrenotazionePersa:
        raise
    except Exception as exc:
        from pct.document_intelligence.guasti import guasto_di_sistema

        if solleva or guasto_di_sistema(exc):
            raise
        logger.info("Documento %s/%s non leggibile dal disco: %s", fascicolo_id,
                    getattr(documento, "id", ""), type(exc).__name__)
        return b""


def _testo_nativo(fascicolo_id: str, documento: Any, *, contenuto: bytes | None = None) -> str:
    formato = _formato_documento(documento)
    if formato == ".eml" or str(getattr(documento, "mime_type", "")) == "message/rfc822":
        from email import policy
        from email.parser import BytesParser
        data = _bytes_documento(fascicolo_id, documento)
        if not data:
            return ""
        message = BytesParser(policy=policy.default).parsebytes(data)
        if not message.get("From") or not message.get("Subject"):
            return ""
        body = message.get_body(preferencelist=("plain", "html"))
        text = str(body.get_content()) if body else ""
        if body is not None and body.get_content_type() == "text/html":
            from bs4 import BeautifulSoup
            soup = BeautifulSoup(text, "html.parser")
            for elemento in soup(["script", "style"]):
                elemento.decompose()
            text = soup.get_text(" ", strip=True)
        pec = "posta certificata" in str(message.get("Subject", "")).lower() or bool(message.get("X-Trasporto"))
        return f"Tipo contenuto: messaggio {'PEC' if pec else 'email'}\nMittente: {message.get('From', '')}\nOggetto: {message.get('Subject', '')}\n\n{text}"
    if formato != ".pdf":
        return ""
    dati = contenuto if contenuto is not None else _bytes_documento(fascicolo_id, documento)
    if not dati:
        return ""
    try:
        import io

        import pdfplumber  # type: ignore

        from legal_ocr.motore.testo import _testo_nativo_affidabile, testo_nativo_pagina
        import fitz

        pagine: list[str] = []
        with pdfplumber.open(io.BytesIO(dati)) as pdf, fitz.open(stream=dati, filetype="pdf") as fonte:
            for numero, pagina in enumerate(pdf.pages):
                pagine.append(testo_nativo_pagina(fonte.load_page(numero), testo_base=pagina.extract_text() or ""))
        testo = "\n\n".join(parte for parte in pagine if parte.strip()).strip()
        return testo if _testo_nativo_affidabile(testo) else ""
    except Exception:
        return ""


def fatto_timbro_pubblicazione_pat(fascicolo_id: str, documento: Any, testo: str) -> Fatto | None:
    """Il PDF PAT può conservare il timbro nella resa visibile della firma."""
    from subprocess import DEVNULL, PIPE, SubprocessError, run
    from pct.formatting import format_date_it
    from pct.termine_lungo_sentenza import data_pubblicazione_pat

    intestazione = "".join(testo[:600].split()).casefold()
    if "reg.prov.coll." not in intestazione or "reg.ric." not in intestazione or _formato_documento(documento) != ".pdf":
        return None
    giorno = data_pubblicazione_pat(testo)
    if giorno is None:
        raw = _bytes_documento(fascicolo_id, documento)
        if not raw.startswith(b"%PDF-"):
            return None
        try:
            estratto = run(["pdftotext", "-f", "1", "-l", "1", "-layout", "-", "-"],
                           input=raw, stdout=PIPE, stderr=DEVNULL, check=True, timeout=5)
        except (OSError, SubprocessError):
            return None
        giorno = data_pubblicazione_pat(estratto.stdout.decode("utf-8", errors="replace"))
    if giorno is None:
        return None
    citazione = "Pubblicato il " + format_date_it(giorno)
    return Fatto(categoria="data", campo="pubblicazione_pat", valore=giorno.isoformat(), valore_letto=citazione,
                 etichetta="Pubblicazione della sentenza PAT", contesto=citazione, origine="nativo",
                 confidenza=0.99, verifica="verificata",
                 prove=[{"codice": "timbro_pubblicazione_pat", "esito": "ok", "dettaglio": citazione + " · pagina 1"}])


def _testo_ocr(documento: Any) -> str:
    try:
        from web.helpers import get_indice

        return str(get_indice().get_ocr_cache(_testo(getattr(documento, "hash_sha256", ""))) or "")
    except Exception:
        return ""


def testi_indice_archivio(fascicolo: Any, *, documento_ids: set[str] | None = None) -> dict[str, str]:
    """Testo SQL corrente, abbinato all'impronta del contenuto: nessun nome o JSON storico."""
    from web.services.document_intelligence_runtime import build_document_ai_service, document_ai_tenant_id
    from web.services.registro_letture_runtime import impronte_contenuto
    fid = str(fascicolo.id)
    cache = getattr(g, "_archivio_testi_sql", {}) if has_app_context() else {}
    impronta = tuple((str(d.id), str(getattr(d, "hash_contenuto_sha256", "") or ""),
                     str(getattr(d, "hash_sha256", "") or "")) for d in fascicolo.documenti)
    chiave_cache = (tenant_corrente(), fid, impronta)
    if chiave_cache in cache:
        return cache[chiave_cache] if documento_ids is None else {oid: testo for oid, testo in cache[chiave_cache].items() if oid in documento_ids}
    motori_cache = getattr(g, "_archivio_motori_sql", {}) if has_app_context() else {}
    repository = (build_document_ai_service(read_only=True) if has_request_context()
                  else build_document_ai_service()).repository
    tenant = document_ai_tenant_id()
    records = sorted(repository.list_documents(tenant, fid), key=lambda r: str(r.updated_at or ""), reverse=True)
    by_sha = {}
    for record in records:
        if str(record.status) == "ready" and record.sha256:
            by_sha.setdefault(record.sha256, record)
    hashes = impronte_contenuto(fid)
    text_by_record: dict[str, str] = {}
    engine_by_record: dict[str, bool] = {}

    def _testo(record: Any) -> str:
        if record.id not in text_by_record:
            extracted = repository.get_extracted_text(tenant, fid, record.id, record.current_version_id)
            warnings = [str(w).casefold() for w in (getattr(extracted, "warnings", None) or [])]
            if any(any(word in w for word in ("truncat", "troncat", "partial", "parzial", "incomplet"))
                   for w in warnings):
                raise ValueError("Testo SQL parziale: occorre recuperare la fonte, non confermare la lettura.")
            text = str(getattr(extracted, "text", "") or "")
            engine_by_record[record.id] = _motore_nativo(extracted)
            # Un record letto dal file ancora cifrato («PCTENC…») non è il testo del documento.
            text_by_record[record.id] = "" if text.lstrip().startswith("PCTENC") else text
        return text_by_record[record.id]

    result = {}
    motori: dict[str, bool] = {}
    for doc in fascicolo.documenti:
        if documento_ids is not None and str(doc.id) not in documento_ids:
            continue
        from web.services.registro_letture_runtime import cifratura_attiva
        archive = str(getattr(doc, "hash_sha256", "") or "")
        declared = str(getattr(doc, "hash_contenuto_sha256", "") or "")
        sha = (declared if declared and (declared != archive or not cifratura_attiva())
               else (hashes.nota(doc) if hashes else "")) or (archive if not cifratura_attiva() else "")
        record = by_sha.get(sha)
        testo = _testo(record) if record is not None else ""
        if testo.strip():
            motori[str(doc.id)] = engine_by_record.get(record.id, False)
        if not testo.strip():
            # Scansione: il testo esiste solo nella cache OCR (scritta dal worker). Senza, proposta di definizione e
            # controllo economico non vedevano mai la sentenza scansionata (collaudo della catena del 04/11/2026).
            testo = _testo_ocr(doc)
        if testo.strip():
            result[str(doc.id)] = testo
    if has_app_context() and documento_ids is None:
        cache[chiave_cache] = result
        g._archivio_testi_sql = cache
        motori_cache[chiave_cache] = motori
        g._archivio_motori_sql = motori_cache
    return result


# Motori che leggono soltanto il testo scritto nel PDF, senza OCR (come giudice_archivio_recovery).
_MOTORI_TESTO_NATIVO = frozenset({"pdfplumber", "pypdf", "pymupdf"})


def _motore_nativo(estratto: Any) -> bool:
    """Il testo salvato viene tutto dal livello testuale del PDF.

    PDF Inspector può mescolare pagine native e pagine lette come immagine: ogni pagina passata
    dall'immagine lascia un avviso («Pagina N: …») o le fonti d'identità; senza alcun avviso e senza
    fonti d'identità tutte le pagine sono native. Nel dubbio si risponde False e il PDF si rilegge.
    """
    motore = str(getattr(estratto, "extraction_engine", "") or "")
    if motore in _MOTORI_TESTO_NATIVO:
        return True
    from pct.document_intelligence import pdf_inspector_engine

    pdf_inspector = motore.startswith("pdf-inspector:") or motore == pdf_inspector_engine.ENGINE_VERSION
    if not pdf_inspector or list(getattr(estratto, "warnings", None) or []):
        return False
    return not any(getattr(pagina, "identity_sources", None) for pagina in (getattr(estratto, "pages", None) or []))


def _indice_da_testo_nativo(fascicolo: Any, documento: Any) -> bool:
    """Il testo dell'indice viene dal testo nativo del PDF (non dall'OCR): vale come lettura nativa.

    Evita di riaprire il file già letto dall'indicizzazione nello stesso giro (21/12/2026). Senza contesto
    applicativo il motore non è noto e si risponde False: il PDF si rilegge come prima.
    """
    if _formato_documento(documento) != ".pdf" or not has_app_context():
        return False
    testi_indice_archivio(fascicolo)
    for motori in (getattr(g, "_archivio_motori_sql", {}) or {}).values():
        if str(documento.id) in motori:
            return bool(motori[str(documento.id)])
    return False


def _testo_indice(fascicolo: Any, documento: Any) -> str:
    return testi_indice_archivio(fascicolo).get(str(documento.id), "")


def pagine_documento(fascicolo: Any, documento: Any) -> list[str]:
    """Il testo di ogni pagina come lo ha salvato il motore OCR/PDF (indice documentale): dice in che pagina sta un
    fatto. Solo il testo già salvato, nessun file riaperto; lista vuota se le pagine non ci sono."""
    try:
        from web.services.document_intelligence_runtime import build_document_ai_service, document_ai_tenant_id

        repository = build_document_ai_service().repository
        tenant = document_ai_tenant_id()
        fid = _testo(getattr(fascicolo, "id", ""))
        sha = {_testo(getattr(documento, c, "")) for c in ("hash_contenuto_sha256", "hash_sha256")} - {""}
        record = next((r for r in sorted(repository.list_documents(tenant, fid), key=lambda r: str(r.updated_at or ""), reverse=True)
                       if str(r.status) == "ready" and r.sha256 in sha), None)
        if record is None:
            return []
        estratto = repository.get_extracted_text(tenant, fid, record.id, record.current_version_id)
        return [str(getattr(p, "text", "") or (p.get("text", "") if isinstance(p, dict) else "")) for p in (getattr(estratto, "pages", None) or [])]
    except Exception:  # noqa: BLE001 - senza pagine il fatto resta senza numero di pagina
        logger.debug("Pagine salvate non disponibili per il documento %s", getattr(documento, "id", ""), exc_info=True)
        return []


def testi_documento(fascicolo: Any, documento: Any, *, preferisci_salvati: bool = False) -> list[tuple[str, str]]:
    """Le letture disponibili del documento, dalla più affidabile: (origine, testo).

    Con ``preferisci_salvati`` si consultano soltanto testi già estratti e associati
    all'impronta corrente. Se mancano, il chiamante riceve un elenco vuoto.

    Alla prima lettura il testo nativo del PDF resta la fonte principale anche se l'indice
    ha già un testo: l'indice può venire dall'OCR e non dà la certezza del testo nativo,
    quindi un'udienza letta solo da lì resterebbe «plausibile» e non arriverebbe all'agenda.
    """
    fascicolo_id = _testo(getattr(fascicolo, "id", ""))
    salvati: list[tuple[str, str]] = []
    ocr = _testo_ocr(documento)
    if ocr.strip():
        salvati.append(("ocr", ocr))
    indice = _testo_indice(fascicolo, documento)
    if indice.lstrip().startswith("PCTENC"):
        indice = ""  # encrypted storage is never readable evidence
    if indice.strip() and indice.strip() != ocr.strip():
        salvati.append(("indice", indice))
    if preferisci_salvati:
        return salvati
    if indice.strip() and _indice_da_testo_nativo(fascicolo, documento):
        from legal_ocr.motore.testo import _testo_nativo_affidabile

        if _testo_nativo_affidabile(indice.strip()):
            return [("nativo", indice)] + [voce for voce in salvati if voce[0] != "indice"]
    nativo = _testo_nativo(fascicolo_id, documento)
    return ([("nativo", nativo)] if nativo else []) + salvati


# ---- le date già note (per il collaudo) ------------------------------------------

def date_note_fascicolo(fascicolo: Any, *, messaggi_pec: Iterable[dict[str, Any]] | None = None) -> dict[str, list[str]]:
    note: dict[str, list[str]] = {}
    fascicolo_id = _testo(getattr(fascicolo, "id", ""))

    def aggiungi(valore: Any, fonte: str) -> None:
        giorno = _testo(valore)[:10]
        if len(giorno) == 10 and giorno[4] == "-":
            elenco = note.setdefault(giorno, [])
            if fonte not in elenco:
                elenco.append(fonte)

    try:
        from web.helpers import get_scadenziario

        for scadenza in get_scadenziario().tutte(id_fascicolo=fascicolo_id, solo_aperte=False):
            aggiungi(getattr(scadenza, "data_scadenza", ""), "scadenziario")
    except Exception:
        pass
    try:
        from web.helpers import get_agenda

        ruolo = f"{_testo(getattr(fascicolo, 'numero_rg', ''))}/{_testo(getattr(fascicolo, 'anno_rg', ''))}" if _testo(getattr(fascicolo, "numero_rg", "")) else ""
        for appuntamento in get_agenda().tutti():
            if _testo(getattr(appuntamento, "id_fascicolo", "")) == fascicolo_id or (ruolo and ruolo in _testo(getattr(appuntamento, "procedimento", ""))):
                aggiungi(getattr(appuntamento, "data_ora", ""), "agenda")
    except Exception:
        pass
    for documento in list(getattr(fascicolo, "documenti", []) or []):
        aggiungi(getattr(documento, "data_deposito_portale", ""), "portale")
        aggiungi(getattr(documento, "data_comunicazione_cancelleria", ""), "portale")
    for messaggio in list(messaggi_pec or []):
        for udienza in list(messaggio.get("udienze") or []):
            aggiungi(udienza.get("hearing_date"), "presidio PEC")
        for termine in list(messaggio.get("termini") or []):
            aggiungi(termine.get("dies_a_quo_date"), "presidio PEC")
    return note


def importi_noti_fascicolo(fascicolo: Any) -> dict[str, list[str]]:
    """Gli importi che il fascicolo già registra: servono al collaudo come riscontro.

    Un importo letto in una sentenza che coincide con un pagamento registrato o
    con una parcella non è più una proposta: è un dato confermato da un'altra
    fonte, e il collaudo lo verifica.
    """
    noti: dict[str, list[str]] = {}

    def aggiungi(valore: Any, fonte: str) -> None:
        try:
            numero = float(valore)
        except (TypeError, ValueError):
            return
        if numero <= 0:
            return
        elenco = noti.setdefault(f"{round(numero, 2):.2f}", [])
        if fonte not in elenco:
            elenco.append(fonte)

    for voce in list(getattr(fascicolo, "pagamenti", []) or []):
        dati = voce if isinstance(voce, dict) else getattr(voce, "__dict__", {})
        for chiave in ("importo", "importo_previsto", "importo_pagato"):
            aggiungi(dati.get(chiave) if isinstance(dati, dict) else getattr(voce, chiave, None), "pagamenti del fascicolo")
    try:
        from web.helpers import get_fatturazione

        for parcella in get_fatturazione().tutte():
            if _testo(getattr(parcella, "id_fascicolo", "")) == _testo(getattr(fascicolo, "id", "")):
                aggiungi(getattr(parcella, "totale", None), "parcella")
    except Exception:
        pass
    aggiungi(getattr(fascicolo, "valore_causa", None), "valore della causa")
    return noti


def _messaggi_pec(fascicolo: Any) -> list[dict[str, Any]] | None:
    """Le PEC del fascicolo; None se il presidio non risponde (da non confondere con «nessuna PEC»)."""
    try:
        from web.services.fascicolo_pec_presidio import messaggi_pec_per_fascicolo

        return messaggi_pec_per_fascicolo(fascicolo, solleva=True)
    except Exception as exc:
        logger.warning("Presidio PEC non raggiungibile per %s: letture PEC rinviate (%s)", getattr(fascicolo, "id", ""), exc)
        return None


def _registra_ricevute_deposito(fascicolo: Any, registro: RegistroLetture, tenant: str,
                                messaggi: list[dict[str, Any]]) -> int:
    from web.services.correlazioni_ricevute_archivio import registra_ricevute

    aggiunte = registra_ricevute(fascicolo, registro, tenant, messaggi)
    if aggiunte:
        from web.services.pannelli_pronti_runtime import segnala_scrittura_fascicolo

        invalida_lettura(fascicolo.id)
        segnala_scrittura_fascicolo(fascicolo.id)
    return aggiunte


# ---- la lettura del fascicolo -----------------------------------------------------

def _attribuisci(fatti: Iterable[Fatto], oggetto: Oggetto, motore: str) -> list[Fatto]:
    esito = []
    for fatto in fatti:
        fatto.motore, fatto.tipo, fatto.oggetto_id, fatto.sha256 = motore, oggetto.tipo, oggetto.oggetto_id, oggetto.impronta
        esito.append(fatto)
    return esito


def _avvocati_dello_studio() -> list[str]:
    """L'avvocato titolare dalle impostazioni dello studio: riconosce il nostro lato negli atti."""
    nomi = [_testo(os.getenv("PCT_STUDIO_AVVOCATO", ""))]
    try:
        from flask import current_app, has_app_context

        if has_app_context():
            nomi.append(_testo(current_app.config.get("STUDIO_AVVOCATO", "")))
    except Exception:  # pragma: no cover - fuori da Flask resta la variabile d'ambiente
        pass
    return [n for n in nomi if n]


def _leggi_documenti(fascicolo: Any, registro: RegistroLetture, tenant: str, contesto: Contesto, *, forza: bool, limite: int, rileggi_superati: bool = False, fine_turno: float | None = None) -> dict[str, int]:
    from web.helpers import get_clienti
    id_cliente = str(getattr(fascicolo, "id_cliente", "") or "")
    cliente = get_clienti().get(id_cliente) if id_cliente else None
    fascicolo_id = _testo(getattr(fascicolo, "id", ""))
    conteggi = {"da_leggere": 0, "letti": 0, "senza_testo": 0, "assenti": 0, "fatti": 0, "verificati": 0}
    if forza and registro.evento_corrente() is None:
        registro.accoda_evento(tenant, fascicolo_id, forza=True)
    da_leggere = registro.da_leggere(tenant, fascicolo_id, LETTORE_DOCUMENTI, tipi=("documento",))
    documenti = {str(getattr(d, "id", "")): d for d in list(getattr(fascicolo, "documenti", []) or [])}
    # Versione e regole non riaprono una ricevuta positiva della stessa fonte.
    da_rileggere: set[tuple[str, str, str]] = set()
    conteggi["da_leggere"] = len(da_leggere)
    conteggi["riletti"] = 0
    cache: dict[str, Any] = {}
    documenti = {str(getattr(d, "id", "")): d for d in list(getattr(fascicolo, "documenti", []) or [])}
    conteggi["chiusi_per_errore"] = 0
    conteggi["errori_temporanei"] = 0
    for oggetto in da_leggere[:limite]:
        if fine_turno is not None and time.monotonic() >= fine_turno:
            break
        with lettura_prenotata(registro, tenant, fascicolo_id, oggetto, LETTORE_DOCUMENTI,
                              VERSIONE_MOTORE_DOCUMENTI, conteggi) as acquisita:
            if not acquisita:
                continue
            _leggi_un_documento(fascicolo, registro, tenant, fascicolo_id, contesto, oggetto, documenti=documenti,
                                da_rileggere=da_rileggere, cliente=cliente, conteggi=conteggi, cache=cache)
    return conteggi


def _leggi_un_documento(fascicolo: Any, registro: RegistroLetture, tenant: str, fascicolo_id: str, contesto: Contesto, oggetto: Oggetto, *,
                        documenti: dict[str, Any], da_rileggere: set[tuple[str, str, str]], cliente: Any,
                        conteggi: dict[str, int], cache: dict[str, Any]) -> None:
    """Un documento: legge, registra i fatti e segna la lettura; aggiorna i conteggi del giro."""
    documento = documenti.get(oggetto.oggetto_id)
    if documento is None:
        # L'oggetto è nell'inventario ma il documento non c'è più: senza questa
        # chiusura resterebbe «da leggere» per sempre e la lettura automatica
        # non risulterebbe mai completa.
        conteggi["assenti"] += 1
        registro.segna_letto(tenant, fascicolo_id, oggetto, LETTORE_DOCUMENTI, stato="non_leggibile", esito={"motivo": "documento non più presente nel fascicolo"}, versione=VERSIONE_MOTORE_DOCUMENTI)
        return
    rilettura = (oggetto.tipo, oggetto.oggetto_id, oggetto.impronta) in da_rileggere
    letture = testi_documento(fascicolo, documento, preferisci_salvati=True) if rilettura else testi_documento(fascicolo, documento)
    if not letture:
        from web.services.archivio_testo_contenitori import estrai_contenuto
        data = _bytes_documento(fascicolo_id, documento, solleva=True)
        nome = str(getattr(documento, "percorso", "") or oggetto.nome)
        estratto = estrai_contenuto(data, nome)
        if estratto.testo.strip() and not estratto.errori:
            letture = [(estratto.origine, estratto.testo)]
        else:
            conteggi["senza_testo"] += 1
            motivo = "; ".join(estratto.errori) or "Il file è leggibile ma non contiene testo estraibile."
            registro.segna_letto(tenant, fascicolo_id, oggetto, LETTORE_DOCUMENTI, stato="non_leggibile", esito={"motivo": motivo, "estrattore_versione": VERSIONE_ESTRAZIONE_FORMATI}, versione=VERSIONE_MOTORE_DOCUMENTI)
            return
    oggetto = oggetto_letto(registro, tenant, fascicolo_id, oggetto)
    origine, testo = letture[0]
    contesto_documento = Contesto(
        oggi=contesto.oggi,
        anno_riferimento=contesto.anno_riferimento,
        data_minima=contesto.data_minima,
        numero_rg=contesto.numero_rg,
        anno_rg=contesto.anno_rg,
        ufficio_giudiziario=contesto.ufficio_giudiziario,
        date_note=contesto.date_note,
        importi_noti=contesto.importi_noti,
        avvocati_studio=contesto.avvocati_studio,
        cliente=contesto.cliente,
    )
    if len(letture) > 1:
        contesto_documento.testo_secondario, contesto_documento.etichetta_secondario = letture[1][1], {"ocr": "lettura OCR", "indice": "indice documentale", "nativo": "testo nativo del PDF"}[letture[1][0]]
    metadata = {"tipo_documento": _testo(getattr(documento, "tipo", "")), "classification": _testo(getattr(documento, "classificazione_portale", ""))}
    if "scaglioni_cu" not in cache:
        # Gli scaglioni del contributo unificato si leggono una volta per fascicolo.
        from web.services.sentenza_economic_runtime import _cu_tiers
        cache["scaglioni_cu"] = _cu_tiers()
    metadata.update(codice_fiscale_cliente=getattr(cliente, "codice_fiscale", ""), fascicolo=fascicolo, documento_id=documento.id,
                    document_hash_sha256=_testo(getattr(documento, "hash_sha256", "")), cu_tiers=cache["scaglioni_cu"],
                    pagine=pagine_documento(fascicolo, documento))
    estratti = leggi_testo(testo, origine=origine, contesto=contesto_documento, nome=oggetto.nome, metadata=metadata)
    if timbro := fatto_timbro_pubblicazione_pat(fascicolo_id, documento, testo):
        estratti.append(timbro)
    fatti = _attribuisci(estratti, oggetto, "documenti")
    with registro.pubblicazione_lettura(registro.lettura_corrente()):
        registro.registra_fatti(tenant, fascicolo_id, oggetto, "documenti", fatti, versione=VERSIONE_MOTORE_DOCUMENTI)
        registro.segna_letto(tenant, fascicolo_id, oggetto, LETTORE_DOCUMENTI, esito={"origine": origine, "estrattore_versione": VERSIONE_ESTRAZIONE_FORMATI, "letture": [o for o, _ in letture], "fatti": len(fatti), "verificati": sum(1 for f in fatti if f.verifica == "verificata")}, versione=VERSIONE_MOTORE_DOCUMENTI)
    conteggi["letti"] += 1
    conteggi["fatti"] += len(fatti)
    conteggi["verificati"] += sum(1 for f in fatti if f.verifica == "verificata")


def _bytes_allegato_pec(oggetto: Any, repository: Any, cache: dict[str, bytes]) -> bytes:
    import hashlib
    from email import policy
    from email.parser import BytesParser
    if oggetto.origine not in cache:
        raw, row = repository.original_mime(oggetto.origine)
        if hashlib.sha256(raw).hexdigest() != row["mime_sha256"]:
            raise ValueError("Impronta del messaggio originale non corrispondente.")
        cache[oggetto.origine] = raw
    for part in BytesParser(policy=policy.default).parsebytes(cache[oggetto.origine]).walk():
        payload = part.get_payload(decode=True)
        if isinstance(payload, bytes) and payload and hashlib.sha256(payload).hexdigest() == oggetto.sha256:
            return payload
    raise ValueError("Allegato non ritrovato nel messaggio originale con la stessa impronta.")


def _allegato_tecnico(oggetto: Any, repository: Any, cache: dict[str, bytes]) -> dict[str, Any] | None:
    """Ispeziona il contenitore binario reale; non certifica la firma né decifra la busta."""
    import hashlib
    from email import policy
    from email.parser import BytesParser
    from asn1crypto.cms import ContentInfo
    if not str(oggetto.nome).lower().endswith((".p7s", ".enc")):
        return None
    if oggetto.origine not in cache:
        raw, row = repository.original_mime(oggetto.origine)
        if hashlib.sha256(raw).hexdigest() != row["mime_sha256"]:
            return None
        cache[oggetto.origine] = raw
    for part in BytesParser(policy=policy.default).parsebytes(cache[oggetto.origine]).walk():
        raw = part.get_payload(decode=True) or b""
        if not raw or hashlib.sha256(raw).hexdigest() != oggetto.sha256:
            continue
        try:
            cms = ContentInfo.load(raw, strict=True)
            kind = cms["content_type"].native
            if kind == "signed_data" and cms["content"]["encap_content_info"]["content"].native is None:
                return {"analisi": "metadati_tecnici", "tipo": "firma_separata", "motivo": "Firma PEC separata: struttura CMS letta; nessun testo autonomo. La validità crittografica resta nel presidio firme."}
            if kind == "enveloped_data":
                cms["content"]["encrypted_content_info"]["content_encryption_algorithm"].native
                return {"analisi": "metadati_tecnici", "tipo": "busta_cifrata", "motivo": "Busta cifrata: struttura CMS letta; contenuto riservato al destinatario. Atti e ricevute sono letti dalle rispettive fonti."}
        except (ValueError, TypeError, KeyError):
            return None
    return None


def _leggi_pec(fascicolo: Any, registro: RegistroLetture, tenant: str, contesto: Contesto, messaggi: list[dict[str, Any]] | None, *, limite: int, fine_turno: float | None = None) -> dict[str, int]:
    fascicolo_id = _testo(getattr(fascicolo, "id", ""))
    conteggi = {"da_leggere": 0, "letti": 0, "assenti": 0, "fatti": 0, "verificati": 0, "rinviati": 0}
    da_leggere = registro.da_leggere(tenant, fascicolo_id, LETTORE_PEC, tipi=("pec", "allegato_pec"))
    conteggi["da_leggere"] = len(da_leggere)
    if messaggi is None:
        conteggi["rinviati"] = len(da_leggere)
        return conteggi
    per_id = {str(m.get("id")): m for m in messaggi}
    from web.helpers import get_clienti
    client_id = _testo(getattr(fascicolo, "id_cliente", ""))
    cliente = get_clienti().get(client_id) if client_id and da_leggere else None
    codice_fiscale_cliente = _testo(getattr(cliente, "codice_fiscale", ""))
    allegati: dict[str, dict[str, Any]] = {}
    if any(o.tipo == "allegato_pec" for o in da_leggere):
        for riga in _righe_pec_collegate(fascicolo_id, con_testo=True):
            for allegato in list(riga.get("allegati") or []):
                allegati[str(allegato.get("id") or "")] = allegato
    from web.services.pec_pipeline_runtime import repository_for_current_request
    repository_pec = repository_for_current_request()
    mime_cache: dict[str, bytes] = {}
    for oggetto in da_leggere[:limite]:
        if fine_turno is not None and time.monotonic() >= fine_turno:
            break
        with lettura_prenotata(registro, tenant, fascicolo_id, oggetto, LETTORE_PEC,
                              VERSIONE_MOTORE_PEC, conteggi) as acquisita:
            if not acquisita:
                continue
            if oggetto.tipo == "pec":
                messaggio = per_id.get(oggetto.oggetto_id)
                if messaggio is None:
                    # Il messaggio non è più collegato al fascicolo: si chiude la lettura
                    # invece di lasciare l'oggetto in attesa a ogni giro.
                    conteggi["assenti"] += 1
                    registro.segna_letto(tenant, fascicolo_id, oggetto, LETTORE_PEC, stato="non_leggibile", esito={"motivo": "messaggio PEC non più collegato al fascicolo"}, versione=VERSIONE_MOTORE_PEC)
                    continue
                fatti = _attribuisci(fatti_da_messaggio(messaggio, contesto), oggetto, "pec")
            else:
                allegato = allegati.get(oggetto.oggetto_id)
                testo = str((allegato or {}).get("ocr_text") or "")
                if not testo.strip():
                    tecnico = _allegato_tecnico(oggetto, repository_pec, mime_cache) if allegato is not None else None
                    if tecnico:
                        with registro.pubblicazione_lettura(registro.lettura_corrente()):
                            registro.registra_fatti(tenant, fascicolo_id, oggetto, "pec", [], versione=VERSIONE_MOTORE_PEC)
                            registro.segna_letto(tenant, fascicolo_id, oggetto, LETTORE_PEC, esito=tecnico, versione=VERSIONE_MOTORE_PEC)
                        conteggi["letti"] += 1
                        continue
                    motivo = "Allegato non più presente nella PEC collegata."
                    if allegato is not None:
                        from web.services.archivio_testo_contenitori import estrai_contenuto
                        try:
                            estratto = estrai_contenuto(_bytes_allegato_pec(oggetto, repository_pec, mime_cache), oggetto.nome)
                            testo = estratto.testo if not estratto.errori else ""
                            motivo = "; ".join(estratto.errori) or "Allegato privo di testo estraibile."
                        except (ValueError, OSError) as exc:
                            motivo = str(exc)
                    if not testo.strip():
                        conteggi["assenti"] += 1
                        registro.segna_letto(tenant, fascicolo_id, oggetto, LETTORE_PEC, stato="non_leggibile", esito={"motivo": motivo, "estrattore_versione": VERSIONE_ESTRAZIONE_FORMATI}, versione=VERSIONE_MOTORE_PEC)
                        continue
                messaggio_fonte = per_id.get(oggetto.origine) or {}
                primary_events = {str(e.get("primary_event") or "") for e in messaggio_fonte.get("eventi") or []}
                tipo_documento = "SENTENZA" if primary_events & {"deposito_sentenza", "sentenza_a_verbale", "sentenza_a_verbale_429"} else ""
                fatti = _attribuisci(fatti_da_allegato(
                    testo, nome=oggetto.nome, contesto=contesto,
                    metadata={"fascicolo": fascicolo, "fascicolo_id": fascicolo_id,
                              "codice_fiscale_cliente": codice_fiscale_cliente,
                              "documento_id": oggetto.oggetto_id, "document_hash_sha256": oggetto.impronta,
                              "tipo_documento": tipo_documento},
                ), oggetto, "pec")
            with registro.pubblicazione_lettura(registro.lettura_corrente()):
                registro.registra_fatti(tenant, fascicolo_id, oggetto, "pec", fatti, versione=VERSIONE_MOTORE_PEC)
                registro.segna_letto(tenant, fascicolo_id, oggetto, LETTORE_PEC, esito={"estrattore_versione": VERSIONE_ESTRAZIONE_FORMATI, "fatti": len(fatti), "verificati": sum(1 for f in fatti if f.verifica == "verificata")}, versione=VERSIONE_MOTORE_PEC)
            conteggi["letti"] += 1
            conteggi["fatti"] += len(fatti)
            conteggi["verificati"] += sum(1 for f in fatti if f.verifica == "verificata")
    return conteggi


def _ricollauda_plausibili(fascicolo: Any, registro: RegistroLetture, tenant: str, contesto: Contesto) -> int:
    """I fatti plausibili si riprovano con le date note di oggi: una concordanza nuova li verifica."""
    from pct.archivio_letture import collauda

    fascicolo_id = _testo(getattr(fascicolo, "id", ""))
    promossi = 0
    per_oggetto: dict[tuple[str, str, str, str], list[Fatto]] = {}
    for fatto in registro.fatti(tenant, fascicolo_id, verifiche=("plausibile",)):
        if fatto.categoria != "data" or fatto.valore.split("T")[0] not in contesto.date_note:
            continue
        per_oggetto.setdefault((fatto.tipo, fatto.oggetto_id, fatto.sha256, fatto.motore), []).append(fatto)
    for (tipo, oggetto_id, sha, motore), plausibili in per_oggetto.items():
        tutti = [f for f in registro.fatti_oggetto(tenant, tipo, oggetto_id, fascicolo_id=fascicolo_id) if f.sha256 == sha and f.motore == motore]
        cambiato = False
        for fatto in tutti:
            if any(fatto.id == p.id for p in plausibili):
                fatto.prove = [p for p in fatto.prove if p.get("codice") not in {"orizzonte", "doppia_lettura", "concordanza"}]
                fatto.verifica = "plausibile"
                collauda(fatto, contesto)
                if fatto.verifica == "verificata":
                    promossi += 1
                    cambiato = True
        if cambiato:
            oggetto = Oggetto(tipo=tipo, oggetto_id=oggetto_id, sha256=sha if not sha.startswith(("archivio:", "dimensione:")) else "", sha256_archivio=sha[9:] if sha.startswith("archivio:") else "", dimensione=int(sha[11:]) if sha.startswith("dimensione:") else 0)
            registro.registra_fatti(tenant, fascicolo_id, oggetto, motore, tutti, versione=VERSIONE_MOTORE_DOCUMENTI if motore == "documenti" else VERSIONE_MOTORE_PEC)
    return promossi


def _recupera_esiti_sentenze(fascicolo: Any, registro: RegistroLetture, tenant: str) -> dict[str, int]:
    """Esito e spese delle sentenze lette prima dell'estrazione dell'esito, dal testo salvato (evento puntuale)."""
    from web.services.esito_sentenze_recovery import registra_scadenze_precedenti_alla_decisione, recupera_esiti

    try:
        esito = recupera_esiti(fascicolo, registro, tenant)
        esito["scadenze_superate"] = registra_scadenze_precedenti_alla_decisione(fascicolo, registro, tenant)
    except PrenotazionePersa:
        raise
    except Exception:
        logger.exception("Recupero dell'esito delle sentenze non riuscito per %s", getattr(fascicolo, "id", ""))
        return {"controllate": 0, "recuperate": 0}
    if esito.get("recuperate") or esito.get("scadenze_superate"):
        from web.services.pannelli_pronti_runtime import segnala_scrittura_fascicolo

        fascicolo_id = _testo(getattr(fascicolo, "id", ""))
        invalida_lettura(fascicolo_id)
        segnala_scrittura_fascicolo(fascicolo_id)
    return esito


def _riapri_per_regole(fascicolo: Any, registro: RegistroLetture, tenant: str) -> int:
    """Riapre le sole fonti già lette che le regole correnti leggerebbero diversamente (rilettura mirata).

    Regole in ``pct/archivio_letture/riletture_mirate`` (termine per le note assegnato dal giudice,
    art. 127-ter c.p.c.; provvedimenti collettivi letti per il ruolo del fascicolo). Solo SQL già
    registrato; la rilettura usa il testo salvato. Una fonte riletta porta la versione corrente e non
    si riapre più.
    """
    from pct.archivio_letture.riletture_mirate import oggetti_da_rileggere

    fascicolo_id = _testo(getattr(fascicolo, "id", ""))
    try:
        oggetti = {(o.tipo, o.oggetto_id): o for o in registro.oggetti(tenant, fascicolo_id)}
        versioni: dict[tuple[str, str], str] = {}
        for lettore in (LETTORE_DOCUMENTI, LETTORE_PEC):
            for lettura in registro.letture(tenant, fascicolo_id, lettore=lettore):
                oggetto = oggetti.get((lettura.tipo, lettura.oggetto_id))
                if lettura.stato == "letto" and oggetto is not None and oggetto.impronta == lettura.sha256:
                    versioni[(lettura.tipo, lettura.oggetto_id)] = lettura.versione_lettore
        if not versioni:
            return 0
        fatti = [f for f in (
                     *registro.fatti(tenant, fascicolo_id, categoria="data", verifiche=None),
                     *registro.fatti(tenant, fascicolo_id, categoria="importo", campo="liquidazione_giudice"),
                     # La regola dei fatti di merito parte dalla natura del documento e dai fatti di merito già letti.
                     *registro.fatti(tenant, fascicolo_id, categoria="evento", verifiche=None),
                 )
                 if (f.tipo, f.oggetto_id) in oggetti and f.sha256 == oggetti[(f.tipo, f.oggetto_id)].impronta]
        riaperti = 0
        buste_email = {
            (f.tipo, f.oggetto_id)
            for f in registro.fatti(tenant, fascicolo_id, categoria="evento", campo="natura_documentale")
            if f.valore == "messaggio_pec" and (f.tipo, f.oggetto_id) in oggetti
            and f.sha256 == oggetti[(f.tipo, f.oggetto_id)].impronta
        }
        nomi = {chiave: str(getattr(o, "nome", "") or "") for chiave, o in oggetti.items()}
        for (tipo, oggetto_id), motivo in oggetti_da_rileggere(fatti, versioni, buste_email=buste_email, nomi=nomi).items():
            lettore = LETTORE_DOCUMENTI if tipo == "documento" else LETTORE_PEC
            if registro.riapri_lettura(tenant, fascicolo_id, oggetti[(tipo, oggetto_id)], lettore, motivo=motivo):
                riaperti += 1
        if riaperti:
            logger.info("Rilettura mirata di %s fonti del fascicolo %s per le regole correnti", riaperti, fascicolo_id)
        return riaperti
    except Exception:
        logger.exception("Rilettura mirata non preparata per il fascicolo %s", fascicolo_id)
        return 0


def _concorda_instaurazione(fascicolo: Any, registro: RegistroLetture, tenant: str) -> int:
    """Date dell'atto introduttivo lette con l'OCR e confermate da un'altra fonte del fascicolo (solo SQL).

    Regola in pct/archivio_letture/instaurazione (art. 35 d.lgs. 149/2022: testo applicabile secondo la data di
    instaurazione). Come la riammissione dei ruoli gira anche a ciclo fermo e costa una lettura mirata."""
    fascicolo_id = _testo(getattr(fascicolo, "id", ""))
    try:
        correnti = {(o.tipo, o.oggetto_id, o.impronta) for o in registro.oggetti(tenant, fascicolo_id) if o.presente}
        promossi = registro.concorda_instaurazione(tenant, fascicolo_id, oggetti_correnti=correnti)
    except Exception as exc:
        logger.debug("Riscontro delle date dell'atto introduttivo non riuscito per %s: %s", fascicolo_id, exc)
        return 0
    if promossi:
        logger.info("Confermate %s date dell'atto introduttivo dal riscontro fra fonti nel fascicolo %s", len(promossi), fascicolo_id)
        invalida_lettura(fascicolo_id)
        try:
            from web.services.pannelli_pronti_runtime import segnala_scrittura_fascicolo

            segnala_scrittura_fascicolo(fascicolo_id)
        except Exception as exc:
            logger.debug("Pannelli non segnalati dopo il riscontro delle date di %s: %s", fascicolo_id, exc)
    return len(promossi)


def _riammetti_ruoli(fascicolo: Any, registro: RegistroLetture, tenant: str) -> int:
    """Numeri di ruolo respinti da una regola superata (ufficio letto tagliato) riammessi con la regola di oggi.

    Solo SQL già registrato (pct/archivio_letture/riammissione_ruolo). Un ruolo riammesso rimette la sentenza
    nella Lettura e nel modello della causa: la Lettura salvata si invalida e i pannelli si ricalcolano."""
    fascicolo_id = _testo(getattr(fascicolo, "id", ""))
    try:
        contesto = contesto_da_fascicolo(fascicolo)
        riammessi = registro.riammetti_ruoli(tenant, fascicolo_id, numero_rg=contesto.numero_rg, anno_rg=contesto.anno_rg)
    except Exception as exc:
        logger.debug("Riammissione dei ruoli non riuscita per %s: %s", fascicolo_id, exc)
        return 0
    if riammessi:
        logger.info("Riammessi %s numeri di ruolo respinti da una regola superata nel fascicolo %s", len(riammessi), fascicolo_id)
        invalida_lettura(fascicolo_id)
        try:
            from web.services.pannelli_pronti_runtime import segnala_scrittura_fascicolo

            segnala_scrittura_fascicolo(fascicolo_id)
        except Exception as exc:
            logger.debug("Pannelli non segnalati dopo la riammissione dei ruoli di %s: %s", fascicolo_id, exc)
    return len(riammessi)


def _riconvalida(fascicolo: Any, registro: RegistroLetture, tenant: str, *, con_notifiche: bool = True) -> dict[str, Any]:
    """Le regole di oggi ripassano ciò che è già registrato: niente resta aperto per una regola superata.

    Chi ha già letto un documento non lo rilegge; ma le anomalie e i fatti
    registrati con regole più larghe vanno riportati alle regole correnti,
    altrimenti l'avvocato continua a vedere conferme che il software oggi non
    chiederebbe più.
    """
    from pct.registro_letture.riconvalida import contesto_riconvalida

    fascicolo_id = _testo(getattr(fascicolo, "id", ""))
    esito = {"anomalie": 0, "fatti": 0}
    try:
        contesto = contesto_riconvalida(fascicolo)
        contesti_date: dict[tuple[str, str], list[str]] = {}
        for fatto in registro.fatti(tenant, fascicolo_id, verifiche=None):
            if fatto.categoria == "data" and fatto.contesto:
                contesti_date.setdefault((fatto.oggetto_id, fatto.valore_letto), []).append(fatto.contesto)
        contesto["contesti_date"] = contesti_date
        esito["anomalie"] = len(registro.chiudi_anomalie_superate(tenant, fascicolo_id, contesto=contesto))
    except Exception as exc:
        logger.debug("Riconvalida delle anomalie non riuscita per %s: %s", fascicolo_id, exc)
    try:
        esclusioni = {f.oggetto_id: f.contesto for f in registro.fatti(tenant, fascicolo_id, verifiche=("verificata", "corretta")) if f.campo == "natura_documentale" and f.valore in {"contratto_lavoro", "contratto_prestazione_opera", "documento_identita", "precedente_giurisprudenziale"}}
        esito["fatti"] = len(registro.riconvalida_fatti(tenant, fascicolo_id, esclusioni_oggetto=esclusioni))
    except Exception as exc:
        logger.debug("Riconvalida dei fatti non riuscita per %s: %s", fascicolo_id, exc)
    esito["ruoli_riammessi"] = _riammetti_ruoli(fascicolo, registro, tenant)
    esito["date_instaurazione_confermate"] = _concorda_instaurazione(fascicolo, registro, tenant)
    try:
        # Le discordanze già aperte si ripassano con le regole di oggi (2.469.0: codici fiscali letti male,
        # enti al posto del cliente, secondo nome): quelle che oggi non nascerebbero si chiudono da sole.
        from web.services.discordanze_letture_runtime import verifica_discordanze_fascicolo

        verifica_discordanze_fascicolo(fascicolo)
    except Exception as exc:
        logger.debug("Riconvalida delle discordanze non riuscita per %s: %s", fascicolo_id, exc)
    try:
        # Incassi senza prova, proforma automatiche doppie, scadenze degli obblighi di notifica (10/11/2026).
        from web.services.riconvalida_economia_runtime import riconvalida_fascicolo

        esito["economia_notifiche"] = riconvalida_fascicolo(fascicolo, con_notifiche=con_notifiche)
    except Exception as exc:
        logger.debug("Riconvalida economica e delle notifiche non riuscita per %s: %s", fascicolo_id, exc)
    return esito


def _impronta_viva(fascicolo: Any) -> str:
    """L'impronta dell'inventario corrente: documenti e PEC collegate, senza aprire file.

    Si basa sui metadati che il fascicolo già porta (identificativo, impronta
    SHA-256 del documento, dimensione) e sulle PEC collegate: cambia appena un
    documento viene aggiunto, sostituito o rimosso, o appena arriva una PEC.
    """
    from pct.registro_letture import impronta_inventario
    from web.services.registro_letture_runtime import inventario_fascicolo

    try:
        return impronta_inventario(inventario_fascicolo(fascicolo, con_pec=True, richiedi_pec=True))
    except Exception as exc:
        # Un errore non vuol dire «nulla è cambiato»: con un'impronta vuota il
        # fascicolo risultava fermo e non si leggeva più. Si rilegge.
        logger.warning("Impronta del fascicolo non calcolata per %s: %s", getattr(fascicolo, "id", ""), exc)
        return "impronta-non-calcolata"


def stato_ciclo_fascicolo(fascicolo_id: str, registro: RegistroLetture, tenant: str, *, impronta: str = "") -> StatoCiclo:
    """Dove sta il fascicolo nel ciclo dei due motori: fermo, da leggere o in errore."""
    from pct.registro_letture import versione_compatibile_lettore

    riga = dict(registro.impronta_fascicolo(tenant, fascicolo_id, LETTORE_DOCUMENTI) or {})
    if riga.get("esito_json") and "esito" not in riga:
        import json

        try:
            riga["esito"] = json.loads(str(riga.get("esito_json") or "{}"))
        except (TypeError, ValueError):
            riga["esito"] = {}
    return stato_ciclo(
        riga or None,
        versione_attesa=VERSIONE_MOTORE_DOCUMENTI,
        impronta_attesa=impronta,
        versione_compatibile=lambda versione: versione_compatibile_lettore(LETTORE_DOCUMENTI, versione, VERSIONE_MOTORE_DOCUMENTI),
    )


def _mancanti_motori(registro: RegistroLetture, tenant: str, fascicolo_id: str) -> tuple[int, int]:
    """Oggetti ancora non letti dai due motori, anche se la riga ciclo dice fermo."""
    try:
        stato = registro.stato_fascicolo(tenant, fascicolo_id, lettori=(LETTORE_DOCUMENTI, LETTORE_PEC))
    except Exception as exc:
        logger.exception("Stato oggetti dei motori non leggibile per %s", fascicolo_id)
        raise RuntimeError("Stato della lettura non disponibile: il ciclo resta aperto.") from exc
    mancanti = sum(int(voce.da_leggere or 0) for voce in stato.lettori)
    errori = sum(int(voce.errori or 0) for voce in stato.lettori)
    return mancanti, errori


def _segna_ciclo(registro: RegistroLetture, tenant: str, fascicolo_id: str, *, impronta: str, totali: int, letti: int, stato: str, motivo: str = "", riconferma: bool = False) -> None:
    """La ricevuta del fascicolo è pubblicata solo dal proprietario corrente."""
    with registro.pubblicazione_evento():
        registro.segna_fascicolo(
            tenant, fascicolo_id, LETTORE_DOCUMENTI,
            impronta=impronta, oggetti_totali=totali, oggetti_letti=letti,
            stato=stato, versione=VERSIONE_MOTORE_DOCUMENTI,
            esito={"motivo": motivo} if motivo else {}, riconferma=riconferma,
        )


def _azzera_errore_coda(registro: RegistroLetture, tenant: str, fascicolo_id: str) -> None:
    try:
        registro.azzera_errore_evento(tenant, fascicolo_id)
    except Exception as exc:
        logger.debug("Errore della coda non azzerato per %s: %s", fascicolo_id, exc)


def _aggiorna_sintesi(fascicolo: Any, registro: RegistroLetture, *, solo_se_cambiata: bool = False) -> None:
    from web.services.sintesi_fascicolo_runtime import aggiorna_sintesi_fascicolo

    aggiorna_sintesi_fascicolo(fascicolo, registro=registro, solo_se_cambiata=solo_se_cambiata)


def _segna_riga_pec(registro: RegistroLetture, tenant: str, fascicolo_id: str, *, impronta: str) -> None:
    """Una PEC negativa è dichiarata in errore; non si conta fra quelle lette."""
    with registro.pubblicazione_evento():
        stato = registro.stato_fascicolo(tenant, fascicolo_id, lettori=(LETTORE_PEC,))
        voce = next((v for v in stato.lettori if v.lettore == LETTORE_PEC), None)
        if voce is None or not (voce.letti + voce.da_leggere + voce.errori):
            return
        registro.segna_fascicolo(
            tenant, fascicolo_id, LETTORE_PEC, impronta=impronta,
            oggetti_totali=voce.letti + voce.da_leggere + voce.errori, oggetti_letti=voce.letti,
            stato="errore" if voce.errori else ("parziale" if voce.da_leggere else "completa"),
            versione=VERSIONE_MOTORE_PEC,
            esito={"errori": voce.errori, "da_leggere": voce.da_leggere},
        )


def _consegna_ai_presidi(fascicolo: Any, registro: RegistroLetture) -> dict[str, Any]:
    """L'archivio consegna ai presìdi che scrivono; un guasto qui non ferma il ciclo."""
    try:
        from web.services.consegna_presidi_runtime import consegna_fascicolo

        return consegna_fascicolo(fascicolo, registro=registro)
    except PrenotazionePersa:
        raise
    except Exception as exc:
        logger.exception("Consegna ai presìdi non riuscita per il fascicolo %s", getattr(fascicolo, "id", ""))
        return {"errore": f"{type(exc).__name__}: {exc}"[:200], "consegnati": 0, "non_pertinenti": 0, "rifiutati": 0}


def _analisi_economica_sentenze(fascicolo: Any, registro: RegistroLetture, tenant: str, fascicolo_id: str) -> dict[str, Any]:
    """La lettura positiva resta valida; un guasto economico riprende la consegna da SQL."""
    try:
        from web.services.sentenza_economic_runtime import ensure_fascicolo_sentenza_economic_analysis

        return consegna_verificata(ensure_fascicolo_sentenza_economic_analysis(fascicolo_id), "Economia della sentenza")
    except (PrenotazionePersa, PresidiNonDisponibili):
        raise
    except Exception as exc:
        motivo = f"{type(exc).__name__}: {exc}"[:200]
        logger.exception("Controllo economico delle sentenze non riuscito per il fascicolo %s", fascicolo_id)
        try:
            # Riga del lettore «presidio_economico» in errore: la vede l'inventario e il giro successivo riprova.
            registro.segna_fascicolo(tenant, fascicolo_id, "presidio_economico", impronta="", oggetti_totali=0,
                                     oggetti_letti=0, stato="errore", esito={"errore": motivo})
        except PrenotazionePersa:
            raise
        except Exception:
            logger.warning("Errore del controllo economico non scritto nel registro per %s", fascicolo_id)
        raise PresidiNonDisponibili("Economia della sentenza non consegnata: " + motivo) from exc


def _proposte_definizione(fascicolo: Any, registro: RegistroLetture, tenant: str) -> dict[str, Any]:
    """La sentenza che decide la causa diventa una proposta di definizione, da confermare dall'avvocato."""
    try:
        from web.services.sentenza_proposte_runtime import aggiorna_proposte_definizione

        return consegna_verificata(aggiorna_proposte_definizione(fascicolo, registro, tenant), "Definizione del fascicolo")
    except (PrenotazionePersa, PresidiNonDisponibili):
        raise
    except Exception as exc:
        logger.warning("Proposte di definizione non aggiornate per %s: %s", getattr(fascicolo, "id", ""), exc)
        raise PresidiNonDisponibili("Proposte di definizione non consegnate.") from exc


def _allinea_obblighi_notifica(fascicolo: Any) -> tuple[dict[str, Any], list[dict[str, Any]] | None]:
    """Il presidio notifiche: dai documenti catalogati gli obblighi con scadenza entrano nello scadenziario.

    Restituisce anche gli obblighi calcolati: la loro sintesi per il quadro del fascicolo si salva dopo
    l'eventuale invalidazione della Lettura, che altrimenti la cancellerebbe subito.
    """
    try:
        from web.services.obblighi_notifica_runtime import allinea_scadenze
        from web.services.obblighi_notifica_sintesi import valuta

        with pubblicazione_derivata():
            obblighi = valuta(fascicolo)
            return allinea_scadenze(fascicolo, obblighi), obblighi
    except PrenotazionePersa:
        raise
    except Exception as exc:
        logger.exception("Obblighi di notifica non allineati per il fascicolo %s", getattr(fascicolo, "id", ""))
        return {"errore": f"{type(exc).__name__}: {exc}"[:200]}, None


def _aggiorna_rag(fascicolo: Any, registro: RegistroLetture) -> dict[str, Any]:
    """Consegna i frammenti salvati; un guasto riprende solo i destinatari.

    Le letture positive restano valide. I vettori ancora da calcolare seguono
    la coda di manutenzione; un errore SQL conserva invece la consegna pendente.
    """
    try:
        from web.services.rag_archivio_runtime import aggiorna_rag_da_archivio

        return consegna_verificata(aggiorna_rag_da_archivio(fascicolo, registro), "Indice di Lex")
    except (PrenotazionePersa, PresidiNonDisponibili):
        raise
    except Exception as exc:
        logger.warning("Indice semantico rimandato per il fascicolo %s: %s", getattr(fascicolo, "id", ""), exc)
        raise PresidiNonDisponibili("Indice di Lex non aggiornato.") from exc


def _aggiorna_catalogo_sql(fascicolo: Any, registro: RegistroLetture) -> dict[str, Any]:
    """Aggiorna il solo derivato catalogo dai testi SQL, senza riaprire documenti."""
    try:
        from web.services.catalogo_archivio_runtime import aggiorna_catalogo_da_archivio

        report = aggiorna_catalogo_da_archivio(fascicolo, registro=registro)
        report["rag"] = _aggiorna_rag(fascicolo, registro)
        return consegna_verificata(report, "Catalogo documentale")
    except (PrenotazionePersa, PresidiNonDisponibili):
        raise
    except Exception as exc:
        logger.exception("Aggiornamento catalogo SQL non riuscito per il fascicolo %s", getattr(fascicolo, "id", ""))
        raise PresidiNonDisponibili("Catalogo documentale non aggiornato.") from exc


def _allinea_ocr(fascicolo: Any, registro: RegistroLetture, tenant: str) -> dict[str, int]:
    """«Testo e ricerca» dal registro: OCR chiuso dove c'è già testo, accodato una volta dove manca (D4 del collaudo)."""
    try:
        from web.services.ocr_da_archivio import allinea_ocr_fascicolo

        return allinea_ocr_fascicolo(registro, tenant, fascicolo)
    except (PrenotazionePersa, PresidiNonDisponibili):
        raise
    except Exception as exc:
        logger.warning("Lettore OCR non allineato per il fascicolo %s: %s", getattr(fascicolo, "id", ""), exc)
        raise PresidiNonDisponibili("Allineamento OCR non disponibile.") from exc


def _norme_citate(fascicolo: Any, registro: RegistroLetture, tenant: str) -> dict[str, int]:
    """Norme citate negli atti, dai testi già salvati, per le Notizie utili pertinenti al fascicolo."""
    try:
        from web.services.notiziario_norme_runtime import aggiorna_norme_citate

        return consegna_verificata(aggiorna_norme_citate(fascicolo, registro, tenant), "Norme citate")
    except (PrenotazionePersa, PresidiNonDisponibili):
        raise
    except Exception as exc:
        logger.warning("Norme citate non aggiornate per il fascicolo %s: %s", getattr(fascicolo, "id", ""), exc)
        raise PresidiNonDisponibili("Norme citate non aggiornate.") from exc


def leggi_fascicolo(fascicolo: Any, *, forza: bool = False, limite: int = 200, registro: RegistroLetture | None = None, recupera_metadati: bool = False, rileggi_superati: bool = False, rinvia_derivati: bool = False, fine_turno: float | None = None) -> dict[str, Any]:
    """Un giro del ciclo: i motori leggono solo ciò che manca, l'archivio conferma, poi ci si ferma.

    Il ciclo è chiuso: quando tutto è letto e l'archivio ha confermato, il
    fascicolo resta **fermo** e questa funzione non apre più nulla. Si riattiva
    su un documento nuovo, su un documento cambiato, su una PEC nuova o al
    ricontrollo periodico degli eventi non consegnati. Il cambio del lettore
    non deve riavviare la lettura del contenuto invariato.

    Con ``rinvia_derivati`` (lettura a pezzi della coda) un giro che lascia oggetti
    da leggere salva soltanto le letture: consegna ai presìdi, catalogo, indice
    semantico e analisi economica si eseguono una volta, al giro che chiude il fascicolo.
    """
    registro = registro or registro_corrente()
    tenant = tenant_corrente()
    fascicolo_id = _testo(getattr(fascicolo, "id", ""))
    if not fascicolo_id:
        return {"documenti": {}, "pec": {}, "promossi": 0, "ciclo": {}}
    if not forza:
        # L'impronta si calcola dal fascicolo vivo — dai metadati dei documenti e
        # dalle PEC collegate, senza aprire alcun file — e si confronta con quella
        # che l'archivio ha confermato: se coincidono il ciclo è fermo e qui non
        # si fa nulla. Confrontare l'archivio con sé stesso non vedrebbe mai un
        # documento nuovo.
        impronta_prima = _impronta_viva(fascicolo)
        prima = stato_ciclo_fascicolo(fascicolo_id, registro, tenant, impronta=impronta_prima)
        mancanti_motori, errori_motori = _mancanti_motori(registro, tenant, fascicolo_id)
        if impronta_prima != "impronta-non-calcolata" and not prima.da_leggere and not mancanti_motori and not errori_motori:
            # Anche a ciclo fermo la regola di oggi ripassa i ruoli respinti da una regola superata (solo SQL).
            _riammetti_ruoli(fascicolo, registro, tenant)
            _concorda_instaurazione(fascicolo, registro, tenant)
            metadati = {}
            consegne = {}
            economia = {}
            if recupera_metadati:
                from web.services.giudice_archivio_recovery import recupera_giudice

                metadati = recupera_giudice(fascicolo, registro, tenant, limite=limite)
                metadati["esiti"] = _recupera_esiti_sentenze(fascicolo, registro, tenant)
                if getattr(fascicolo, "depositi_pct", ()):
                    metadati["ricevute_deposito"] = _registra_ricevute_deposito(
                        fascicolo, registro, tenant, _messaggi_pec(fascicolo) or [],
                    )
                consegne = _consegna_ai_presidi(fascicolo, registro)
                consegne["proposte_definizione"] = _proposte_definizione(fascicolo, registro, tenant)
                economia = _analisi_economica_sentenze(fascicolo, registro, tenant, fascicolo_id)
            catalogo = _aggiorna_catalogo_sql(fascicolo, registro)
            # Fascicolo fermo: la riga di sintesi si riscrive solo se è cambiata l'identità (stato, date, cliente…).
            _allinea_ocr(fascicolo, registro, tenant)
            _norme_citate(fascicolo, registro, tenant)
            _aggiorna_sintesi(fascicolo, registro, solo_se_cambiata=not bool(catalogo.get("ricevute_registro")))
            errori_consegne = bool(consegne.get("errore") or int(consegne.get("rifiutati") or 0))
            if not int(metadati.get("restano") or 0) and not errori_consegne:
                _azzera_errore_coda(registro, tenant, fascicolo_id)
            return {
                "inventario": {},
                "documenti": {"da_leggere": 0, "letti": 0, "senza_testo": 0, "assenti": 0, "fatti": 0, "verificati": 0},
                "pec": {"da_leggere": 0, "letti": 0, "assenti": 0, "fatti": 0, "verificati": 0},
                "promossi": 0, "riconvalidati": {"anomalie": 0, "fatti": 0}, "restano": int(metadati.get("restano") or 0),
                "catalogo": catalogo, "metadati": metadati, "consegne": consegne, "economia": economia,
                "fermo": not int(metadati.get("restano") or 0) and not errori_consegne, "ciclo": prima.to_dict(),
            }
        if not prima.da_leggere:
            logger.info(
                "Ciclo letture riaperto per %s: riga fascicolo ferma ma oggetti mancanti=%s errori storici=%s",
                fascicolo_id, mancanti_motori, errori_motori,
            )
    try:
        messaggi = _messaggi_pec(fascicolo)
        inventario = aggiorna_inventario(fascicolo, registro=registro, con_pec=messaggi is not None)
        impronta_lavorata = _impronta_viva(fascicolo)
        # I metadati delle fonti già archiviate non devono attendere l'OCR
        # di un nuovo documento. Il recupero usa checkpoint SQL e riscontra
        # solo le fonti pertinenti; nessuna lettura viene spostata nelle GET.
        if recupera_metadati:
            from web.services.giudice_archivio_recovery import recupera_giudice

            anticipati = recupera_giudice(fascicolo, registro, tenant, limite=limite)
            if anticipati.get("fatti") and messaggi is not None:
                consegne_anticipate = _consegna_ai_presidi(fascicolo, registro)
                if consegne_anticipate.get("errore"):
                    raise RuntimeError("Consegna dei metadati del fascicolo non completata.")
                invalida_lettura(fascicolo_id)
        contesto = contesto_da_fascicolo(fascicolo, date_note=date_note_fascicolo(fascicolo, messaggi_pec=messaggi or []))
        contesto.importi_noti = importi_noti_fascicolo(fascicolo)
        contesto.avvocati_studio = tuple(dict.fromkeys([*contesto.avvocati_studio, *_avvocati_dello_studio()]))
        # Gli obblighi si allineano con i fatti e il catalogo aggiornati in chiusura del giro.
        riconvalidati = _riconvalida(fascicolo, registro, tenant, con_notifiche=messaggi is None)
        documenti = _leggi_documenti(fascicolo, registro, tenant, contesto, forza=forza, limite=limite, rileggi_superati=rileggi_superati, fine_turno=fine_turno)
        pec = _leggi_pec(fascicolo, registro, tenant, contesto, messaggi, limite=limite, fine_turno=fine_turno)
        if messaggi and getattr(fascicolo, "depositi_pct", ()):
            pec["riscontri_deposito"] = _registra_ricevute_deposito(fascicolo, registro, tenant, messaggi)
        promossi = _ricollauda_plausibili(fascicolo, registro, tenant, contesto)
        _recupera_esiti_sentenze(fascicolo, registro, tenant)
    except PrenotazionePersa:
        raise
    except Exception as exc:
        # Il fascicolo non esce dal ciclo: resta in errore dichiarato e si riprova.
        logger.exception("Giro del ciclo non riuscito per il fascicolo %s", fascicolo_id)
        _segna_ciclo(registro, tenant, fascicolo_id, impronta="", totali=0, letti=0, stato="errore", motivo=f"{type(exc).__name__}: {exc}"[:300])
        raise
    # Seconda gamba della catena: l'archivio consegna ai presìdi che scrivono, e
    # loro confermano. Un fatto già consegnato non viene riproposto.
    metadati = {}
    if recupera_metadati:
        from web.services.giudice_archivio_recovery import recupera_giudice
        metadati = recupera_giudice(fascicolo, registro, tenant, limite=limite)
    chiusi_documenti = (documenti["letti"] + documenti["senza_testo"] + documenti["assenti"]
                        + int(documenti.get("riletture_senza_testo") or 0) + int(documenti.get("chiusi_per_errore") or 0))
    chiusi_pec = pec["letti"] + pec["assenti"] + int(pec.get("chiusi_per_errore") or 0)
    restano, errori_fonti = _mancanti_motori(registro, tenant, fascicolo_id)
    # Lo stato per oggetto comprende anche errori non eleggibili: resta visibile.
    from pct.registro_letture.lettori import tipi_lettore
    pendenti_effettivi = sum(len(registro.da_leggere(tenant, fascicolo_id, reader, tipi=tipi_lettore(reader)))
                            for reader in (LETTORE_DOCUMENTI, LETTORE_PEC))
    restano = max(restano, pendenti_effettivi)
    restano += int(metadati.get("restano") or 0)
    motivo = f"{restano} oggetti oltre il tetto di questo giro" if restano else ""
    if messaggi is None:
        restano += int(not pec["da_leggere"])
        motivo = "Archivio PEC non consultabile: controllo da ripetere."
    consegne: dict[str, Any] = {}
    catalogo: dict[str, Any] = {}
    economia: Any = {}
    obblighi_calcolati: list[dict[str, Any]] | None = None
    if messaggi is not None and not (rinvia_derivati and restano > 0):
        consegne = _consegna_ai_presidi(fascicolo, registro)
        catalogo = _aggiorna_catalogo_sql(fascicolo, registro)
        consegne["obblighi_notifica"], obblighi_calcolati = _allinea_obblighi_notifica(fascicolo)
        economia = _analisi_economica_sentenze(fascicolo, registro, tenant, fascicolo_id)
        consegne["proposte_definizione"] = _proposte_definizione(fascicolo, registro, tenant)
    if documenti["letti"] or pec["letti"] or promossi or riconvalidati["anomalie"] or riconvalidati["fatti"] or metadati.get("fatti"):
        invalida_lettura(fascicolo_id)
    if obblighi_calcolati is not None:
        from web.services.obblighi_notifica_sintesi import salva as salva_sintesi_obblighi

        with pubblicazione_derivata():
            salva_sintesi_obblighi(fascicolo_id, obblighi_calcolati)
    errore_obblighi = (consegne.get("obblighi_notifica") or {}).get("errore")
    if errore_obblighi:
        _segna_ciclo(
            registro, tenant, fascicolo_id, impronta=_impronta_viva(fascicolo),
            totali=len(registro.oggetti(tenant, fascicolo_id)), letti=chiusi_documenti + chiusi_pec,
            stato="errore", motivo=f"Obblighi di notifica: {errore_obblighi}",
        )
        raise PresidiNonDisponibili(f"Obblighi di notifica non allineati: {errore_obblighi}")
    # La lettura e la consegna restano distinguibili; un rifiuto non è un ciclo completo.
    errori_consegne = bool(consegne.get("errore") or int(consegne.get("rifiutati") or 0))
    if errori_consegne:
        motivo = "Consegne ai presìdi non completate."
    impronta = impronta_lavorata
    totali_oggetti = len(registro.oggetti(tenant, fascicolo_id))
    riepilogo = registro.stato_fascicolo(tenant, fascicolo_id, lettori=(LETTORE_DOCUMENTI, LETTORE_PEC))
    letti_correnti = sum(voce.letti for voce in riepilogo.lettori)
    _segna_ciclo(
        registro, tenant, fascicolo_id,
        impronta=impronta, totali=len(registro.oggetti(tenant, fascicolo_id)),
        letti=letti_correnti,
        stato="errore" if errori_fonti or errori_consegne or messaggi is None else ("parziale" if restano else "completa"),
        motivo=motivo, riconferma=forza,
    )
    if messaggi is not None:
        _segna_riga_pec(registro, tenant, fascicolo_id, impronta=impronta)
    _allinea_ocr(fascicolo, registro, tenant)
    _norme_citate(fascicolo, registro, tenant)
    _aggiorna_sintesi(fascicolo, registro)
    if restano == 0 and errori_fonti == 0:
        _azzera_errore_coda(registro, tenant, fascicolo_id)
    dopo = stato_ciclo_fascicolo(fascicolo_id, registro, tenant, impronta=impronta)
    return {
        "inventario": inventario, "documenti": documenti, "pec": pec, "promossi": promossi, "riconvalidati": riconvalidati,
        "consegne": consegne, "metadati": metadati, "catalogo": catalogo, "economia": economia, "restano": restano, "errori_fonti": errori_fonti, "fermo": restano == 0 and errori_fonti == 0 and not errori_consegne, "ciclo": dopo.to_dict(),
    }


def fatti_fascicolo(fascicolo: Any, **filtri: Any) -> list[Fatto]:
    """I fatti utili del fascicolo dall'archivio (mai una lettura in questa chiamata)."""
    canonico = bool(filtri.pop("canonico", True))
    from web.services.archivio_fatti_precaricati import fatti_precaricati

    in_memoria = fatti_precaricati(_testo(getattr(fascicolo, "id", "")), filtri, canonico)
    if in_memoria is not None:
        return in_memoria
    try:
        fatti = registro_corrente().fatti(tenant_corrente(), _testo(getattr(fascicolo, "id", "")), **filtri)
        if not canonico or filtri.get("motore") or filtri.get("tipo"):
            return fatti
        from pct.archivio_letture import fatti_canonici

        return fatti_canonici(fatti)
    except Exception as exc:
        logger.exception("Archivio delle letture non disponibile per %s", getattr(fascicolo, "id", ""))
        raise RuntimeError("Archivio delle letture non disponibile: impossibile verificare i dati del fascicolo.") from exc


MOTIVI_IN_ATTESA = {
    "da_leggere": "non ancora letto dai motori",
    "da_rileggere": "il contenuto è cambiato: va riletto",
    "regole_aggiornate": "regole di lettura aggiornate: verifica automatica in corso",
    "in_corso": "lettura in corso",
    "errore": "la lettura precedente è fallita",
    "non_leggibile": "contenuto non leggibile: verificare il motivo registrato",
}


def oggetti_in_attesa(stato: Any, *, letture: Iterable[Any] = ()) -> list[dict[str, str]]:
    """Gli oggetti che i motori devono ancora leggere, con il motivo in italiano.

    Il pannello deve poter dire *quale* oggetto manca e perché: «la lettura
    automatica deve ancora leggere 1 oggetto» senza dire quale non è una
    informazione utilizzabile dall'avvocato.
    """
    motivi_registrati = {
        (lettura.tipo, lettura.oggetto_id, lettura.lettore): _testo((lettura.esito or {}).get("motivo"))
        for lettura in letture
    }
    in_attesa: list[dict[str, str]] = []
    stati_in_attesa = {"da_leggere", "da_rileggere", "regole_aggiornate", "in_corso"}
    for riga in list(getattr(stato, "per_oggetto", []) or []):
        for lettore, stato_lettura in dict(riga.get("letture") or {}).items():
            if lettore not in {LETTORE_DOCUMENTI, LETTORE_PEC} or stato_lettura not in stati_in_attesa:
                continue
            registrato = motivi_registrati.get((str(riga.get("tipo") or ""), str(riga.get("oggetto_id") or ""), lettore))
            in_attesa.append({
                "tipo": str(riga.get("tipo") or ""),
                "oggetto_id": str(riga.get("oggetto_id") or ""),
                "nome": str(riga.get("nome") or "") or str(riga.get("oggetto_id") or ""),
                "motore": "documenti" if lettore == LETTORE_DOCUMENTI else "PEC",
                "motivo": MOTIVI_IN_ATTESA[stato_lettura] if stato_lettura == "regole_aggiornate" else registrato or MOTIVI_IN_ATTESA[stato_lettura],
            })
    return in_attesa


def stato_archivio_payload(
    fascicolo: Any,
    *,
    registro: RegistroLetture | None = None,
    fatti: Iterable[Fatto] | None = None,
    fatti_gia_canonici: bool = False,
    stato: StatoFascicolo | None = None,
    letture_salvate: list[Lettura] | None = None,
) -> dict[str, Any]:
    """Il riquadro dell'archivio nel pannello «Letture e verifiche».

    Chi ha già costruito lo snapshot canonico può passarlo qui: stato, sintesi e
    contesto Lex restano riferiti alla stessa lettura SQL senza ricaricarla.
    """
    from pct.formatting import format_datetime_it

    registro = registro or registro_corrente()
    tenant = tenant_corrente()
    fascicolo_id = _testo(getattr(fascicolo, "id", ""))
    from pct.archivio_letture import fatti_canonici

    elenco_fatti = list(fatti) if fatti is not None else registro.fatti(tenant, fascicolo_id, verifiche=None)
    canonici = elenco_fatti if fatti_gia_canonici else fatti_canonici(elenco_fatti)
    riassunto = riassunto_archivio(canonici)
    from web.services.decorrenze_qualificazione_runtime import qualificazioni_fascicolo

    riassunto["decorrenze_notifica"] = qualificazioni_fascicolo(
        fascicolo, registro=registro, fatti=elenco_fatti)
    if letture_salvate is None:
        letture_salvate = registro.letture(tenant, fascicolo_id)
    if stato is None:
        stato = registro.stato_fascicolo(tenant, fascicolo_id, lettori=(LETTORE_DOCUMENTI, LETTORE_PEC),
                                         letture_salvate=letture_salvate)
    lettori = {voce.lettore: voce for voce in stato.lettori}
    ultima = max([voce.ultima_lettura for voce in stato.lettori] + [""])
    da_leggere = sum(voce.da_leggere for voce in stato.lettori)
    errori = sum(voce.errori for voce in stato.lettori)
    in_attesa = oggetti_in_attesa(stato, letture=letture_salvate)
    with _LOCK:
        in_corso = (tenant, fascicolo_id) in _IN_CORSO
    # Il processo web non possiede il lavoro eseguito dallo scheduler.
    # La coda SQL è il riscontro condiviso, anche durante una lease attiva.
    evento = registro.esito_evento(tenant, fascicolo_id)
    in_corso = in_corso or evento["stato"] in {"pending", "running"}
    from pct.registro_letture.pubblicazione import evento_scheda_corrente

    claim = evento_scheda_corrente(registro)
    if (claim and (claim.tenant, claim.fascicolo) == (tenant, fascicolo_id)
            and int(evento["generation"]) == claim.generazione):
        # Solo la scheda finale del nostro claim descrive l'esito atteso dopo
        # la conclusione. I lettori esterni e le nuove richieste vedono la coda
        # reale; fonti da leggere ed errori restano sempre nel risultato.
        in_corso = False
        evento = {**evento, "stato": "idle", "available_at": "", "last_error": "", "last_error_code": ""}
    riassunto.update({
        "versione": {"documenti": VERSIONE_MOTORE_DOCUMENTI, "pec": VERSIONE_MOTORE_PEC},
        "lettura_automatica": {
            "in_corso": in_corso,
            "da_leggere": da_leggere,
            "errori": errori,
            "completa": da_leggere == 0 and errori == 0 and not in_corso and evento["stato"] != "failed",
            "stato_coda": evento["stato"],
            "tentativi": int(evento["attempts"]),
            "errore_evento": evento["last_error"],
            "codice_errore_evento": evento["last_error_code"],
            "prossimo_tentativo": evento["available_at"],
            "prossimo_tentativo_it": format_datetime_it(evento["available_at"]) if evento["available_at"] else "",
            "ultima_lettura": ultima,
            "ultima_lettura_it": format_datetime_it(ultima) if ultima else "",
            "documenti": {"letti": lettori[LETTORE_DOCUMENTI].letti, "da_leggere": lettori[LETTORE_DOCUMENTI].da_leggere, "errori": lettori[LETTORE_DOCUMENTI].errori} if LETTORE_DOCUMENTI in lettori else {},
            "pec": {"letti": lettori[LETTORE_PEC].letti, "da_leggere": lettori[LETTORE_PEC].da_leggere} if LETTORE_PEC in lettori else {},
            "in_attesa": in_attesa,
        },
        "collaudo_lettore": collaudo_lettore_payload(),
    })
    return riassunto


def decidi_fatto(fatto_id: str, *, esito: str, valore: str = "", registro: RegistroLetture | None = None, fascicolo_id: str = "", qualificazione: dict | None = None) -> dict[str, Any]:
    """L'avvocato conferma («verificata»), corregge («corretta», con il valore giusto) o ignora un fatto dell'archivio."""
    from web.services.registro_letture_runtime import utente_corrente_id

    registro = registro or registro_corrente()
    verifica = {"confermata": "verificata", "verificata": "verificata", "corretta": "corretta", "ignorata": "ignorata"}.get(_testo(esito).lower(), "")
    if not verifica:
        raise ValueError("Esito non valido.")
    valore_iso = ""
    if verifica == "corretta":
        from pct.registro_letture.verifica_date import interpreta_data

        data = interpreta_data(valore)
        if data is None:
            raise ValueError("Per correggere serve una data nel formato gg/mm/aaaa.")
        valore_iso = data.isoformat()
    from web.services.decorrenze_qualificazione_runtime import decidi_qualificazione

    qualificato = decidi_qualificazione(
        fatto_id, esito=verifica, valore=valore_iso, fascicolo_id=fascicolo_id,
        registro=registro, qualificazione=qualificazione)
    if qualificato is not None:
        invalida_lettura(str(qualificato.get("fascicolo_id") or fascicolo_id))
        return qualificato
    fatto = registro.decidi_fatto(tenant_corrente(), fatto_id, verifica=verifica, valore=valore_iso, utente_id=utente_corrente_id(), fascicolo_id=fascicolo_id)
    if fatto.fascicolo_id:
        invalida_lettura(fatto.fascicolo_id)
    return fatto.to_dict()


def collaudo_lettore_payload() -> dict[str, Any]:
    try:
        from legal_ocr.collaudo import ultimo_esito

        return ultimo_esito(percorso_collaudo())
    except Exception:
        return {"eseguito": False}


def percorso_collaudo() -> Path:
    base = ""
    if has_app_context():
        base = _testo(current_app.config.get("SEARCH_INDEX"))
    return Path(base).resolve().parent.parent / "intelligence" / "collaudo_lettore.json" if base else Path("./data/intelligence/collaudo_lettore.json")


# ---- la lettura in sfondo e la lettura automatica ------------------------------------

def _indicizza_fonti_pendenti(fascicolo_id: str, tenant_slug: str, *, fine_turno: float | None = None) -> dict[str, Any]:
    """La porta dell'indice decide per documento; nessun forza globale del fascicolo."""
    from web.services.document_intelligence_runtime import build_lex_indexing_summary_payload

    context = {"user": None, "user_id": "archivio-letture.indice",
               "tenant_slug": tenant_slug, "skip_permission_check": True}
    return build_lex_indexing_summary_payload(
        fascicolo_id, process=True, retry_errors=False, user_context=context,
        apply_automations=False, fine_turno=fine_turno, aggiorna_catalogo=False)


def _messaggi_falliti_per_la_busta(stato: dict[str, Any]) -> int:
    """Messaggi (non la busta stessa) annotati «non applicabili» perché la vecchia lettura falliva su Atto.enc."""
    from pct.document_intelligence.busta_cifrata import e_busta_cifrata

    return sum(1 for nota in list(stato.get("source_notes") or [])
               if isinstance(nota, dict) and not e_busta_cifrata(str(nota.get("filename") or "")))


class _FascicoloInesistente(LookupError):
    """Il fascicolo dell'evento non esiste più nell'archivio dello studio."""


def chiudi_oggetti_fascicolo_inesistente(registro: RegistroLetture, tenant_id: str, fascicolo_id: str) -> int:
    """Gli oggetti di un fascicolo che non esiste più non sono «da leggere»: si segnano non presenti."""
    chiusi = 0
    try:
        for oggetto in registro.oggetti(tenant_id, fascicolo_id):
            registro.rimuovi_oggetto(tenant_id, fascicolo_id, oggetto.tipo, oggetto.oggetto_id)
            chiusi += 1
    except Exception:
        logger.exception("Oggetti del fascicolo inesistente %s non chiusi", fascicolo_id)
    logger.info("Fascicolo %s non più presente: evento chiuso, %d oggetti segnati non presenti", fascicolo_id, chiusi)
    return chiusi


def avvia_lettura_in_background(app: Any, fascicolo_id: str, *, paths: dict[str, Any] | None = None, tenant_slug: str = "", forza: bool = False, _accoda_evento: bool = True,
                                prioritario: bool = False) -> bool:
    """Accoda dal web; il drain scheduler legge un solo fascicolo e coordina i processi."""
    fascicolo_id = _testo(fascicolo_id)
    if not fascicolo_id:
        return False
    tenant_id = _testo(tenant_slug) or (tenant_corrente() if has_app_context() else "single-studio")
    chiave_lavoro = (tenant_id, fascicolo_id)
    try:
        if has_request_context() and (app.config.get("MULTI_TENANT") or getattr(g, "multi_tenant_enabled", False)):
            if tenant_id != tenant_corrente():
                raise RuntimeError("Studio della coda discordante con il contesto corrente.")
        registro = registro_per_percorsi(paths)
        if _accoda_evento:
            registro.accoda_evento(tenant_id, fascicolo_id, forza=forza, prioritario=prioritario)
            return True
    except Exception:
        logger.exception("Evento di lettura non accodato per il fascicolo %s", fascicolo_id)
        return False

    def corsa() -> None:
        try:
            _corsa()
        except sqlite3.OperationalError as exc:
            if not _archivio_occupato(exc):
                raise
            logger.warning("Coda Lettura occupata per %s: il registro riprenderà il lavoro al prossimo turno.", fascicolo_id)
        finally:
            with _LOCK:
                _ATTIVE.discard(chiave_lavoro)
                _IN_CORSO.discard(chiave_lavoro)

    def _corsa() -> None:
        worker_id = f"{os.getpid()}-{threading.get_ident()}-{uuid.uuid4().hex}"
        inizio_turno = time.monotonic()
        while True:
            evento = registro.reclama_evento(tenant_id, fascicolo_id, worker_id)
            if evento is None:
                return
            with _LOCK:
                _IN_CORSO.add(chiave_lavoro)
            generazione = int(evento["generation"])
            riuscito = sospeso = perso = False
            errore_evento = codice_errore = ""
            tenant_del_giro = None
            fascicolo = None
            try:
                with app.app_context(), app.test_request_context("/__archivio-letture/" + fascicolo_id), \
                        registro.evento_in_corso(tenant_id, fascicolo_id, worker_id, generazione):
                    g.data_paths = dict(paths or {})
                    g.tenant = None
                    g.tenant_context_slug = tenant_slug
                    g.tenant_context_required = False
                    g.tenant_context_missing = False
                    g.storage_runtime = None
                    g.fascicoli_sql_puntuali = True
                    g.multi_tenant_enabled = bool(app.config.get("MULTI_TENANT"))
                    if g.multi_tenant_enabled:
                        from pct.tenant import GestioneTenant

                        if not tenant_slug:
                            raise RuntimeError("Studio della coda non identificato.")
                        tenant_del_giro = GestioneTenant(registry_path=app.config["TENANTS_REGISTRY"]).get(tenant_slug)
                        if tenant_del_giro is None:
                            raise RuntimeError("Studio della coda non disponibile.")
                        g.tenant = tenant_del_giro
                    if tenant_corrente() != tenant_id:
                        raise RuntimeError("Studio della lettura discordante con la coda.")
                    if g.multi_tenant_enabled:
                        from .registro_letture_context import RegistroLettureContextError, postgres_dsn

                        if postgres_dsn(g.data_paths) != registro.postgres_dsn:
                            raise RegistroLettureContextError("Backend del registro cambiato dopo l'accodamento.")
                    from web.helpers import get_fascicoli

                    fascicolo = get_fascicoli().get(fascicolo_id)
                    if fascicolo is None:
                        raise _FascicoloInesistente(fascicolo_id)
                    indice = {} if evento.get("solo_presidi") else _indicizza_fonti_pendenti(
                        fascicolo_id, tenant_slug, fine_turno=inizio_turno + SECONDI_PER_TURNO,
                    )
                    if indice.get("rinviato"):
                        sospeso = True
                        return
                    # L'indicizzazione può durare: si controlla che la prenotazione sia ancora nostra.
                    if not registro.rinnova_evento(tenant_id, fascicolo_id, worker_id, generazione):
                        perso = True
                        return
                    if evento.get("presidi"):
                        # Il comando puntuale deve aggiornare anche i fatti
                        # storici superati dalle regole correnti. Solo brani
                        # SQL già registrati, nel fascicolo richiesto; nessuna
                        # nuova lettura o riconvalida massiva al deploy.
                        _riconvalida(fascicolo, registro, tenant_slug or tenant_id)
                    # I bersagli del recupero sono già persistiti dalla prenotazione dell'evento.
                    forza_giro = False
                    while True:
                        # A pezzi: ogni giro legge al più OGGETTI_PER_GIRO oggetti e li salva; un riavvio
                        # perde al massimo il giro in corso, mai il lavoro già registrato.
                        report = leggi_fascicolo(fascicolo, forza=forza_giro, registro=registro, recupera_metadati=True,
                                                 rileggi_superati=False, limite=OGGETTI_PER_GIRO, rinvia_derivati=True,
                                                 fine_turno=inizio_turno + SECONDI_PER_TURNO)
                        forza_giro = False
                        consegne = dict(report.get("consegne") or {})
                        catalogo = dict(report.get("catalogo") or {})
                        rag = dict(catalogo.get("rag") or {})
                        if consegne.get("errore") or int(consegne.get("rifiutati") or 0):
                            raise PresidiNonDisponibili("Consegna ai presìdi non completata.")
                        if catalogo.get("status") == "error" or catalogo.get("error") or rag.get("status") == "error" or rag.get("error"):
                            raise PresidiNonDisponibili("Derivati SQL del fascicolo non aggiornati.")
                        restano = int(report.get("restano") or 0)
                        if restano <= 0:
                            if int(indice.get("errors") or 0):
                                raise LettureIncomplete("Indice documentale con fonti non completate: recupero mirato necessario.")
                            if int(report.get("errori_fonti") or 0):
                                raise LettureIncomplete("Lettura terminata con fonti non leggibili: recupero mirato necessario.")
                            from web.services.discordanze_letture_runtime import StudioNonIdentificato, verifica_discordanze_fascicolo

                            # I passi finali (discordanze, notifiche, esiti, Lettura, verifiche) possono
                            # durare: la prenotazione si proroga prima di ognuno, il giro non scade a metà.
                            def proroga() -> None:
                                if not registro.rinnova_evento(tenant_id, fascicolo_id, worker_id, generazione):
                                    raise PrenotazionePersa("Prenotazione persa prima dei passi finali")

                            proroga()
                            try:
                                verifica_discordanze_fascicolo(fascicolo)
                            except StudioNonIdentificato:
                                # Studio unico: le discordanze non sono disponibili (V48), ma notifiche, esiti
                                # delle udienze e scheda «Lettura» vanno preparati lo stesso. Prima l'errore
                                # chiudeva in errore ogni lettura in sfondo (collaudo della catena del 04/11/2026).
                                pass
                            except Exception as exc:
                                # Il controllo delle discordanze non ferma mai la lettura del fascicolo: un suo errore
                                # rimetteva in coda lo stesso fascicolo a ogni giro (07/11/2026, letture ferme).
                                logger.warning("Verifica delle discordanze non riuscita per %s: %s", fascicolo_id, exc)
                            proroga()
                            # Una relata o una ricevuta appena entrata può chiudere una notifica
                            # aperta: si riallineano solo i presìdi di questo fascicolo, ora.
                            notifiche = dict(_riallinea_notifiche_del_fascicolo(fascicolo_id) or {})
                            if notifiche.get("ok") is False or notifiche.get("errore") or notifiche.get("errori"):
                                raise PresidiNonDisponibili("Riesame notifiche non completato: " +
                                    str(notifiche.get("errore") or notifiche.get("errori") or "consumer_non_disponibile")[:400])
                            from web.services.notifiche_storiche_archivio import registra_riscontri_notifiche

                            proroga()
                            from web.services.valore_causa_archivio import registra_valore_iscrizione

                            valore_aggiornato = registra_valore_iscrizione(fascicolo, registro, tenant_id)
                            if registra_riscontri_notifiche(fascicolo, registro, tenant_id) or valore_aggiornato:
                                from web.services.lettura_cache import invalida_lettura

                                invalida_lettura(fascicolo_id)
                            # Le udienze passate ricevono l'esito dalle comunicazioni di cancelleria lette (V28).
                            _registra_esiti_udienze(fascicolo)
                            proroga()
                            if evento.get("presidi"):
                                proroga()
                                from web.services.fascicolo_lettura_verifiche import esegui_verifiche

                                verifiche = esegui_verifiche(app, fascicolo_id, paths=dict(paths or {}), tenant_slug=tenant_slug)
                                if verifiche.get("errori"):
                                    raise PresidiNonDisponibili("Riesame dei presìdi non completato: " +
                                                                str(verifiche["errori"])[:400])
                            # Cache costruita prima di rilasciare la prenotazione, mai nel finally.
                            proroga()
                            with registro.pubblicazione_evento():
                                if evento.get("presidi"):
                                    from pct.registro_letture.pubblicazione import completa_presidi_evento

                                    completa_presidi_evento(registro)
                                from pct.registro_letture.pubblicazione import preparazione_scheda_evento

                                with preparazione_scheda_evento(registro):
                                    _prepara_lettura(fascicolo_id)
                            riuscito = True
                            break
                        if time.monotonic() - inizio_turno >= SECONDI_PER_TURNO:
                            # I risultati già confermati restano salvati; riprende la stessa coda.
                            sospeso = True
                            break
                        if progresso_giro(report) <= 0:
                            raise RuntimeError(f"Lettura ferma con {restano} oggetti ancora da lavorare.")
                        # Il giro ha salvato letture: la prenotazione si proroga e il budget dei tentativi riparte.
                        if not registro.rinnova_evento(tenant_id, fascicolo_id, worker_id, generazione, progresso=True):
                            perso = True
                            break
            except FonteSuperata as exc:
                # Una fonte cambiata fuori dai percorsi per documento (che la saltano da soli): la prenotazione
                # del fascicolo è ancora nostra, quindi l'evento si conclude e torna in coda con attesa
                # crescente. Lasciarlo «in lavoro» lo bloccava fino alla scadenza della prenotazione (30 minuti).
                errore_evento = "Una fonte è cambiata durante la lettura: il giro riprende con l'inventario riallineato."
                codice_errore = "FonteSuperata"
                logger.warning("Lettura in sfondo del fascicolo %s da riprendere: %s", fascicolo_id, exc)
            except PrenotazionePersa:
                perso = True
            except _FascicoloInesistente:
                # Il fascicolo non c'è più (eliminato o di un altro studio): non c'è nulla da leggere. L'evento si chiude
                # e gli oggetti restano nel registro come non presenti; ritentarlo produceva centinaia di errori al
                # giorno (collaudo del 03/11/2026: 612 in 24 ore su 5 fascicoli inesistenti).
                try:
                    with registro.evento_in_corso(tenant_id, fascicolo_id, worker_id, generazione), registro.pubblicazione_evento():
                        chiudi_oggetti_fascicolo_inesistente(registro, tenant_id, fascicolo_id)
                    riuscito = True
                except PrenotazionePersa:
                    perso = True
            except Exception as exc:
                if isinstance(exc, sqlite3.OperationalError) and _archivio_occupato(exc):
                    sospeso = True
                    logger.warning("Lettura del fascicolo %s rinviata: archivio SQL occupato.", fascicolo_id)
                elif isinstance(exc, LettureIncomplete):
                    # Esito governato, non un guasto: restano fonti in errore da letture precedenti, che il giro in
                    # sfondo non ritenta (serve il recupero mirato, «Riprova errori»). L'evento si chiude come
                    # terminale con il suo codice; nel registro dei log basta un avviso senza traccia
                    # (19/12/2026: 22 tracce di errore in tre ore per 18 fascicoli già noti).
                    errore_evento, codice_errore = str(exc), type(exc).__name__
                    logger.warning("Lettura in sfondo del fascicolo %s conclusa con fonti da recuperare: %s",
                                   fascicolo_id, exc)
                else:
                    errore_evento, codice_errore = str(exc), type(exc).__name__
                    logger.exception("Lettura in sfondo del fascicolo %s interrotta", fascicolo_id)
            finally:
                ancora_pendente = False
                try:
                    if sospeso:
                        if not registro.sospendi_evento(tenant_id, fascicolo_id, worker_id, generazione):
                            perso = True
                    elif not perso:
                        ancora_pendente = registro.concludi_evento(
                            tenant_id, fascicolo_id, worker_id, generazione, riuscito=riuscito,
                            terminale=codice_errore == "LettureIncomplete",
                            **({"errore": errore_evento, "codice_errore": codice_errore} if not riuscito else {})
                        )
                except PrenotazionePersa:
                    perso = True
                with _LOCK:
                    _IN_CORSO.discard(chiave_lavoro)
            if sospeso or perso:
                # Il tick riprende il fascicolo in coda, entro LETTURE_CONCORRENTI, dopo gli altri in attesa.
                return
            if not riuscito:
                # L'evento resta in coda (pending con attesa): lo riprende il tick, entro il limite di letture
                # contemporanee. Un Timer qui creava thread fuori da ogni conteggio.
                return
            if not ancora_pendente or time.monotonic() - inizio_turno >= SECONDI_PER_TURNO:
                return

    with _LOCK:
        if chiave_lavoro in _ATTIVE:
            return False
        _ATTIVE.add(chiave_lavoro)
    try:
        from pct.semaforo_motori import PRIORITA_DIFFERIBILE, PRIORITA_URGENTE, in_turno

        priorita = PRIORITA_URGENTE if prioritario else PRIORITA_DIFFERIBILE
        threading.Thread(target=in_turno("letture del fascicolo", corsa, priorita=priorita),
                         name=f"archivio-letture-{fascicolo_id}", daemon=True).start()
    except Exception:
        with _LOCK:
            _ATTIVE.discard(chiave_lavoro)
        raise
    return True


def letture_attive() -> int:
    """Letture in sfondo vive in questo processo (thread avviati e non ancora conclusi)."""
    with _LOCK:
        return len(_ATTIVE)


# Quattro fascicoli ogni 10 minuti tra mezzanotte e le 6: circa 144 per notte. Con 2 per giro i 190 fascicoli
# letti da un motore vecchio richiedevano tre notti senza intoppi (verifica del 01/11/2026).
RILETTURE_PER_GIRO = 4
# Di notte, ora italiana: nessun carico durante il lavoro dello studio. Dalla 2.479 la lettura notturna gira solo
# nella fase 4 della catena (pct/scheduler_notturno), che parte dalle 22 circa: con le sole ore 0-5 riletture,
# verifiche periodiche e riprese delle letture ferme non partivano mai se la fase 4 finiva prima di mezzanotte
# (collaudo della catena notturna del 04/11/2026). Anche le ore serali della finestra notturna valgono.
ORE_RILETTURA = frozenset({21, 22, 23, 0, 1, 2, 3, 4, 5})


def _liquidazioni_da_riallineare(registro: RegistroLetture, tenant_id: str, *, limite: int) -> list[str]:
    """Fascicoli che hanno almeno una liquidazione corrente letta prima della nuova regola."""
    from pct.archivio_letture.riletture_mirate import REGOLA_IDENTITA_LIQUIDAZIONE

    if limite <= 0:
        return []
    with registro.connection() as conn:
        return [r["fascicolo_id"] for r in conn.execute(
            """
            SELECT DISTINCT f.fascicolo_id
            FROM letture_fatti f
            JOIN letture l ON l.tenant_id=f.tenant_id AND l.fascicolo_id=f.fascicolo_id
              AND l.tipo=f.tipo AND l.oggetto_id=f.oggetto_id AND l.sha256=f.sha256
              AND l.lettore=CASE WHEN f.tipo='documento' THEN 'motore_documenti' ELSE 'motore_pec' END
            JOIN letture_oggetti o ON o.tenant_id=f.tenant_id AND o.fascicolo_id=f.fascicolo_id
              AND o.tipo=f.tipo AND o.oggetto_id=f.oggetto_id AND o.presente=1
            WHERE f.tenant_id=? AND f.categoria='importo' AND f.campo='liquidazione_giudice'
              AND f.verifica IN ('verificata','corretta','plausibile') AND f.tipo IN ('documento','allegato_pec')
              AND l.stato='letto' AND l.versione_lettore NOT LIKE ?
              AND f.sha256=CASE WHEN o.sha256<>'' THEN LOWER(o.sha256)
                  WHEN o.sha256_archivio<>'' THEN 'archivio:' || LOWER(o.sha256_archivio)
                  ELSE 'dimensione:' || CAST(o.dimensione AS TEXT) END
            ORDER BY f.fascicolo_id LIMIT ?
            """, (tenant_id, "%+" + REGOLA_IDENTITA_LIQUIDAZIONE + "%", limite),
        ).fetchall()]


def _versione_documenti_aggiornata(versione: str) -> bool:
    from pct.archivio_letture.riletture_mirate import REGOLA_ATTO_INTRODUTTIVO, REGOLA_IDENTITA_LIQUIDAZIONE

    # Le regole aggiunte dopo l'identità della liquidazione (atto introduttivo, 24/11/2026) non accodano i
    # fascicoli: le fonti toccate si rileggono con la rilettura mirata.
    senza_atto = VERSIONE_MOTORE_DOCUMENTI.removesuffix("+" + REGOLA_ATTO_INTRODUTTIVO)
    precedente = senza_atto.removesuffix("+" + REGOLA_IDENTITA_LIQUIDAZIONE)
    return versione in {VERSIONE_MOTORE_DOCUMENTI, senza_atto, precedente}


def fascicoli_da_aggiornare(registro: RegistroLetture, tenant_id: str, *, limite: int) -> list[str]:
    """Prepara le revisioni mirate, poi il recupero dei fascicoli incompleti o in errore."""
    if limite <= 0:
        return []
    da_aggiornare: list[str] = []
    righe = [r for r in registro.righe_fascicoli(tenant_id, lettore=LETTORE_DOCUMENTI)
             if _testo(r.get("stato")) in {"errore", "parziale"}]
    righe.sort(key=lambda r: _testo(r.get("aggiornato_il")))
    da_aggiornare.extend(_testo(r["fascicolo_id"]) for r in righe if r.get("fascicolo_id"))
    return list(dict.fromkeys(da_aggiornare))[:limite]


def accoda_riletture_notturne(registro: RegistroLetture, tenant_id: str, *, ora: int | None = None,
                              limite: int = RILETTURE_PER_GIRO) -> int:
    """Di notte accoda pochi fascicoli da aggiornare: la rilettura usa solo i testi già salvati."""
    from datetime import datetime

    from pct.ora_italiana import ROME_TZ

    if (datetime.now(ROME_TZ).hour if ora is None else ora) not in ORE_RILETTURA:
        return 0
    # Solo le riletture pesanti: lo storico delle proposte dalla sentenza ha il suo lotto leggero
    # (proposte_storico_runtime, a ogni giro della coda).
    try:
        da_aggiornare = fascicoli_da_aggiornare(registro, tenant_id, limite=limite)
    except Exception:
        logger.exception("Riletture notturne non accodate per %s", tenant_id or "studio")
        return 0
    return sum(bool(registro.accoda_evento(tenant_id, fid, solo_se_fermo=True)) for fid in da_aggiornare)


def accoda_verifiche_periodiche(registro: RegistroLetture, tenant_id: str, *, ora: int | None = None,
                               limite: int = RILETTURE_PER_GIRO) -> int:
    """Recupera le verifiche che mancano o hanno una nuova revisione delle fonti."""
    from datetime import datetime, timedelta, timezone

    from pct.discordanze_letture_repository import RegistroDiscordanze
    from pct.ora_italiana import ROME_TZ
    from web.services.esito_sentenze_recovery import accoda_decisioni_incomplete
    from web.services.fascicolo_lettura_verifiche import ORE_MASSIME_IN_CORSO, VERSIONE_VERIFICHE

    if not tenant_id or limite <= 0 or (datetime.now(ROME_TZ).hour if ora is None else ora) not in ORE_RILETTURA:
        return 0
    soglia = (datetime.now(timezone.utc) - timedelta(hours=ORE_MASSIME_IN_CORSO)).isoformat()
    riscontri = accoda_decisioni_incomplete(registro, tenant_id, prima_di=soglia, limite=limite)
    da_verificare = RegistroDiscordanze(registro).fascicoli_da_verificare(
        tenant_id, versione=VERSIONE_VERIFICHE, retry_prima_di=soglia, limite=limite-riscontri,
    )
    return riscontri + sum(
        bool(registro.accoda_evento(tenant_id, fid, presidi=True, solo_se_fermo=True)) for fid in da_verificare
    )


def _prepara_lettura(fascicolo_id: str) -> bool:
    """Risultati consultivi preparati dopo l'ultima scrittura del ciclo documentale."""
    try:
        from web.helpers import get_fascicoli
        from web.services.obblighi_notifica_sintesi import leggi_completi, salva, valuta

        if leggi_completi(fascicolo_id) is None:
            fascicolo = get_fascicoli().get(fascicolo_id)
            if fascicolo is not None:
                salva(fascicolo_id, valuta(fascicolo))
    except (PrenotazionePersa, PresidiNonDisponibili):
        raise
    except Exception as exc:
        logger.warning("Obblighi di notifica del fascicolo %s non preparati in sfondo: %s", fascicolo_id, exc)
        raise PresidiNonDisponibili("Sintesi delle notifiche non preparata.") from exc
    try:
        from web.blueprints.api_v1_react import prepara_lettura_in_cache

        prepared = prepara_lettura_in_cache(fascicolo_id)
        if not prepared:
            raise PresidiNonDisponibili("La scheda Lettura è ancora da preparare.")
        return prepared
    except (PrenotazionePersa, PresidiNonDisponibili):
        raise
    except Exception as exc:
        logger.warning("Lettura del fascicolo %s non preparata in sfondo: %s", fascicolo_id, exc)
        raise PresidiNonDisponibili("Scheda Lettura non preparata.") from exc


def _registra_esiti_udienze(fascicolo: Any) -> int:
    """Esito delle udienze passate dalle PEC di cancelleria già lette (pct/esito_udienza.py).

    Fonte certa: il primo evento comunicato dalla cancelleria dal giorno dell'udienza in poi
    (art. 136 c.p.c.; art. 16, c. 4, D.L. 179/2012). Senza evento l'udienza resta
    «esito da registrare». Si esegue a evento, alla fine della lettura del fascicolo.
    """
    try:
        from pct.archivio_letture.presidi import eventi_letti
        from pct.esito_udienza import registra_esiti
        from pct.ora_italiana import oggi_roma
        from web.helpers import get_agenda, get_scadenziario

        oggi = oggi_roma()
        eventi = eventi_letti(fatti_fascicolo(fascicolo), oggi=oggi)
        scadenziario = get_scadenziario()
        fascicolo_id = _testo(getattr(fascicolo, "id", ""))
        registrate = registra_esiti(scadenziario, fascicolo_id=fascicolo_id, eventi=eventi, oggi=oggi,
                                    agenda=get_agenda())
        # Scadenze di deposito adempiute dal deposito consegnato nel termine (pct/deposito_adempimento.py).
        from pct.deposito_adempimento import abbina_depositi
        from web.services.correlazioni_ricevute_archivio import depositi_da_archivio

        abbina_depositi(scadenziario, fascicolo_id=fascicolo_id, depositi=depositi_da_archivio(fascicolo))
        return registrate
    except (PrenotazionePersa, PresidiNonDisponibili):
        raise
    except Exception as exc:  # conserva la lettura, riprende solo la consegna
        logger.warning("Esiti delle udienze non registrati per %s: %s", getattr(fascicolo, "id", ""), exc)
        raise PresidiNonDisponibili("Esiti delle udienze o dei depositi non consegnati.") from exc


def _riallinea_notifiche_del_fascicolo(fascicolo_id: str) -> dict[str, Any]:
    """Presìdi di notifica aperti del fascicolo riallineati alle prove appena lette.

    Sostituisce il riallineamento che l'elenco «Notifiche legali» faceva a ogni
    apertura su 50 presìdi dello studio (circa 18 secondi in produzione): ora
    avviene una volta, quando nel fascicolo entra un documento o una PEC.
    Base normativa: L. 53/1994 art. 3-bis; art. 196-undecies disp. att. c.p.c.
    """
    try:
        from web.services.fascicolo_lettura_verifiche import verifica_notifiche

        return verifica_notifiche(fascicolo_id)
    except PrenotazionePersa:
        raise
    except Exception as exc:  # la notifica non deve fermare la lettura del fascicolo
        logger.warning("Presìdi di notifica del fascicolo %s non riallineati: %s", fascicolo_id, exc)
        return {"esaminati": 0, "riallineati": 0, "errore": f"{type(exc).__name__}"}


def _studi_della_coda(app: Any) -> list[tuple[str, dict[str, Any]]]:
    targets: list[tuple[str, dict[str, Any]]] = []
    if app.config.get("MULTI_TENANT"):
        from pct.tenant import GestioneTenant, StatoTenant

        manager = GestioneTenant(registry_path=app.config["TENANTS_REGISTRY"])
        for studio in manager.lista():
            if studio.stato == StatoTenant.SOSPESO:
                continue
            from .registro_letture_context import database_del_tenant

            database = database_del_tenant(studio)
            paths = dict(manager.percorsi_dati(studio.slug, reconcile_aliases=False))
            paths["_TENANT_DATABASE_CONFIG"] = database
            paths["_TENANT_LETTURE_ID"] = _testo(studio.slug)
            targets.append((_testo(studio.slug), paths))
    else:
        paths = {key: app.config[key] for key in (
            "REGISTRO_LETTURE_DB", "FASCICOLI_DB", "FASCICOLI_DB_PATH", "STUDIO_DB",
            "IUSENTRA_REGISTRO_LETTURE_DSN",
        ) if app.config.get(key)}
        database = app.config.get("TENANT_DATABASE_CONFIG")
        override = str(paths.get("IUSENTRA_REGISTRO_LETTURE_DSN") or os.getenv("IUSENTRA_REGISTRO_LETTURE_DSN") or "").strip()
        mode = str(getattr(database, "mode", "") or "").strip().upper()
        # L'override del solo registro rimane valido nell'installazione singola
        # con core locale; un proprietario PostgreSQL esplicito resta prioritario.
        if database is not None and not (override and mode in {"SQLITE", "SQLITE3", "JSON", "LOCAL", "FILESYSTEM"}):
            paths["_TENANT_DATABASE_CONFIG"] = database
        if override:
            paths["IUSENTRA_REGISTRO_LETTURE_DSN"] = override
        targets.append(("single-studio", paths))
    return targets


def accoda_recupero_completo(app: Any, *, limite_per_tenant: int = 1000) -> dict[str, int]:
    """Recupero completo, avviato a mano dalla console «Pianificazioni» (o la domenica notte).

    Mette in coda tutti i fascicoli letti con un motore superato o rimasti in errore o a metà; li legge poi il
    giro ogni 10 minuti, venti per studio alla volta. Non legge nulla qui (richiesta dell'avvocato del 01/11/2026:
    recuperare subito le letture ferme, a studio chiuso).
    """
    studi = accodati = 0
    for tenant_id, paths in _studi_della_coda(app):
        studi += 1
        registro = registro_per_percorsi(paths)
        try:
            for fascicolo_id in fascicoli_da_aggiornare(registro, tenant_id, limite=limite_per_tenant):
                registro.accoda_evento(tenant_id, fascicolo_id)
                accodati += 1
        except Exception:
            logger.exception("Recupero completo delle letture non accodato per %s", tenant_id or "studio")
    return {"studi": studi, "accodati": accodati}


# Fascicoli fermi in errore rimessi in coda per giro dello scheduler: a lotti, la coda li legge due alla volta.
LOTTO_RIPRESA_FERME = 20
# Un fascicolo sospeso si riprova una sola volta per notte: fermo da almeno sei ore.
ORE_FERMO_PRIMA_DELLA_RIPRESA = 6


def riprendi_letture_ferme(registro: RegistroLetture, tenant_id: str, *, ora: int | None = None,
                           limite: int = LOTTO_RIPRESA_FERME) -> int:
    """Nessun fascicolo resta fermo per sempre in «Lettura interrotta».

    - Subito, a lotti: i fascicoli fermati dal vecchio conteggio dei riavvii (``ERRORE_TEMPO_STORICO``,
      fino alla 2.476.0 tre riavvii per memoria esaurita bastavano a fermarli). È la riconvalida
      dello stato storico: idempotente, perché la ripresa azzera l'errore.
    - Di notte (00-06 ora italiana): ogni altro fascicolo fermo da almeno sei ore riparte con un
      budget nuovo, una volta per notte.
    La ripresa non rilegge nulla di già letto: il registro dice cosa manca.
    """
    from pct.ora_italiana import ROME_TZ

    ripresi = 0
    try:
        ripresi += len(registro.riprendi_letture_ferme(tenant_id, limite=limite, solo_tempo_esaurito=True))
        ora_corrente = datetime.now(ROME_TZ).hour if ora is None else ora
        if ora_corrente in ORE_RILETTURA:
            ripresi += len(registro.riprendi_letture_ferme(tenant_id, limite=RILETTURE_PER_GIRO,
                                                           ferme_da_secondi=ORE_FERMO_PRIMA_DELLA_RIPRESA * 3600))
    except Exception:
        logger.exception("Letture ferme non riprese per %s", tenant_id or "studio")
    return ripresi


# Fascicoli con letture dell'indice interrotte ripresi a ogni giro notturno della coda: pochi, e solo se la coda
# non ha già lavoro. Ogni fascicolo riprende tutte le sue letture interrotte; quelle con il testo già salvato si
# chiudono senza riaprire il file (collaudo del 20/12/2026: 1.563 ricevute «Lettura precedente non completata.»
# su 92 fascicoli, 1.475 con il testo già pronto).
INTERROTTE_PER_GIRO = 4
# Con questa coda già in attesa (in giri da INTERROTTE_PER_GIRO) il recupero aspetta il giro successivo.
CODA_PIENA_GIRI = 3


def riprendi_letture_interrotte(registro: RegistroLetture, tenant_id: str, *, ora: int | None = None,
                                limite: int = INTERROTTE_PER_GIRO) -> int:
    """Una lettura interrotta non è un errore del documento: di notte si riprende da sola, poche per giro.

    Registra i bersagli del recupero mirato (``letture_lavori.recovery_generation``) per le sole letture non
    concluse dell'indice documentale e accoda il fascicolo: lo legge la coda esistente, con i suoi limiti e il
    semaforo dei motori pesanti. I documenti già letti non si riaprono; gli errori con una causa del documento
    (file troppo grande, pagine illeggibili, file alterato) restano errori. Mai nella finestra diurna
    (regola dell'avvocato del 19/12/2026).
    """
    from pct.scheduler_notturno import finestra_diurna

    if not tenant_id or limite <= 0 or finestra_diurna.in_finestra():
        return 0
    if (datetime.now(ROME).hour if ora is None else ora) not in ORE_RILETTURA:
        return 0
    try:
        if len(registro.eventi_da_riprendere(tenant_id, limite=limite * CODA_PIENA_GIRI)) >= limite * CODA_PIENA_GIRI:
            return 0  # la coda ha già lavoro per alcuni giri: non la si allunga
        ripresi = 0
        for fascicolo_id in registro.fascicoli_con_letture_interrotte(tenant_id, "indice_documentale", limite=limite):
            esito = registro.richiedi_recupero_lettore(tenant_id, fascicolo_id, "indice_documentale", solo_interrotte=True)
            if esito["richiesti"]:
                registro.accoda_evento(tenant_id, fascicolo_id)
                ripresi += 1
        if ripresi:
            logger.info("Letture interrotte dell'indice riprese per %s: %d fascicoli accodati", tenant_id, ripresi)
        return ripresi
    except Exception:
        logger.exception("Letture interrotte non riprese per %s", tenant_id or "studio")
        return 0


# Lettori di base che il giro deve portare a zero: senza testo indicizzato, catalogo e OCR la Lettura non riconosce
# sentenze e atti (verifica del 05/11/2026: sentenza del 08/10 mai indicizzata, definizione mai proposta).
LETTORI_DI_BASE = ("ocr", "indice_documentale", "catalogo", "motore_documenti")
# Fascicoli con letture mancanti accodati a ogni giro (ogni 10 minuti): 4 per giro, 24 l'ora.
PENDENTI_PER_GIRO = 4
# Un fascicolo già accodato per letture mancanti non torna in coda prima di 6 ore: la riga di sintesi può
# aggiornarsi solo a lettura conclusa e non deve far girare a vuoto sempre gli stessi fascicoli.
ORE_TRA_DUE_RIPRESE = 6
_ACCODATI_PENDENTI: dict[tuple[str, str], float] = {}


def accoda_letture_pendenti(registro: RegistroLetture, tenant_id: str, *, limite: int = PENDENTI_PER_GIRO,
                            adesso: float | None = None) -> int:
    """Nessun documento resta mai letto: accoda i fascicoli con letture di base mancanti, i meno recenti per primi.

    Fino alla 2.480.7 entravano in coda solo i fascicoli con un evento (documento nuovo, PEC collegata, errore o
    lettore superato): migliaia di documenti mai indicizzati restavano fermi per sempre. Un fascicolo senza letture
    mancanti non entra in coda: nessuna rilettura di ciò che è invariato (art. 3 D.M. 44/2011; art. 20 CAD).
    """
    ora = time.time() if adesso is None else adesso
    soglia = ora - ORE_TRA_DUE_RIPRESE * 3600
    candidati = []
    for riga in registro.sintesi_studio(tenant_id):
        fascicolo_id = _testo(riga.get("fascicolo_id"))
        lettori = riga.get("lettori") or {}
        mancanti = sum(int((lettori.get(nome) or {}).get("da_leggere") or 0) for nome in LETTORI_DI_BASE)
        ultima = _ACCODATI_PENDENTI.get((tenant_id, fascicolo_id))
        if not fascicolo_id or mancanti <= 0 or (ultima is not None and ultima > soglia):
            continue
        candidati.append((_testo(riga.get("aggiornato_il")), fascicolo_id))
    accodati = 0
    for _quando, fascicolo_id in sorted(candidati)[:max(0, limite)]:
        if registro.accoda_evento(tenant_id, fascicolo_id, solo_se_fermo=True):
            accodati += 1
        _ACCODATI_PENDENTI[(tenant_id, fascicolo_id)] = ora
    return accodati


def _archivio_occupato(exc: sqlite3.OperationalError) -> bool:
    messaggio = str(exc).lower()
    return "locked" in messaggio or "busy" in messaggio


def aggiorna_esperienza_conclusi(app: Any, registro: RegistroLetture, tenant_id: str, paths: dict[str, Any],
                                *, limite: int = 4) -> int:
    """Prepara un lotto storico con i dati già letti, anche a seguito di nuove regole."""
    from pct.ragionamento import VERSIONE
    from pct.registro_letture.lettori import LETTORE_PERCORSO_CONCLUSO
    from web.services.ragionamento_raccolta import STATI_PERCORSO_CONCLUSO

    if datetime.now(ROME).hour not in ORE_RILETTURA:
        return 0
    pronti = {r["fascicolo_id"] for r in registro.righe_fascicoli(tenant_id, lettore=LETTORE_PERCORSO_CONCLUSO)
              if r["versione_lettore"] == VERSIONE}
    candidati = [r["fascicolo_id"] for r in registro.sintesi_studio(tenant_id)
                 if _testo(r.get("stato")).upper() in STATI_PERCORSO_CONCLUSO and r["fascicolo_id"] not in pronti]
    fatti = 0
    for fascicolo_id in candidati[:max(0, limite)]:
        with app.app_context(), app.test_request_context("/__esperienza-fascicoli/" + fascicolo_id):
            g.data_paths = dict(paths)
            g.tenant_context_slug = tenant_id
            g.tenant_context_required = False
            if tenant_id and app.config.get("MULTI_TENANT"):
                from pct.tenant import GestioneTenant

                g.tenant = GestioneTenant(registry_path=app.config["TENANTS_REGISTRY"]).get(tenant_id)
            try:
                fatti += int(_prepara_lettura(fascicolo_id))
            except PresidiNonDisponibili as exc:
                # Un fascicolo con la scheda non ancora pronta si rinvia al giro successivo: non ferma la ripresa
                # della coda letture degli altri fascicoli e degli altri studi (24/12/2026).
                logger.info("Esperienza del fascicolo concluso %s rinviata: %s", fascicolo_id, exc)
    return fatti


_RINVIATA = object()


def _se_libero(attivita: Callable[[], Any], ripiego: Any) -> Any:
    """L'attività, oppure il ripiego se l'archivio è occupato da un altro motore («database is locked»).

    Gli altri errori non si nascondono: un archivio occupato rinvia la sola attività al giro successivo (05/11/2026).
    """
    try:
        return attivita()
    except sqlite3.OperationalError as exc:
        if not _archivio_occupato(exc):
            raise
        logger.warning("Archivio delle letture occupato: attività rinviata al giro successivo (%s)", exc)
        return ripiego


def riprendi_eventi_lettura(app: Any, *, limite_per_tenant: int = 20, solo_prioritari: bool = False) -> dict[str, int]:
    """Il tick esistente riprende la sola coda SQL, senza enumerare i fascicoli."""
    targets = _studi_della_coda(app)
    trovati = avviati = accodati = ripresi_fermi = proposte_storico = rinvii = residui = 0

    def se_libero(attivita: Callable[[], Any], ripiego: Any) -> Any:
        nonlocal rinvii
        esito = _se_libero(attivita, _RINVIATA)
        if esito is _RINVIATA:
            rinvii += 1
            return ripiego
        return esito

    for tenant_id, paths in targets:
        registro = registro_per_percorsi(paths)
        from web.services.proposte_storico_runtime import esamina_proposte_storico_studio

        # Ogni attività di servizio è indipendente: un archivio occupato da un altro motore («database is locked»)
        # rinvia quella sola attività al giro successivo, senza far fallire la ripresa delle letture (05/11/2026).
        if not solo_prioritari:
            accodati += se_libero(lambda: accoda_riletture_notturne(registro, tenant_id), 0)
            accodati += se_libero(lambda: accoda_verifiche_periodiche(registro, tenant_id), 0)
            ripresi_fermi += se_libero(lambda: riprendi_letture_ferme(registro, tenant_id), 0)
            accodati += se_libero(lambda: accoda_letture_pendenti(registro, tenant_id), 0)
            accodati += se_libero(lambda: riprendi_letture_interrotte(registro, tenant_id), 0)
            # Ogni documento difettoso prova a ripararsi da solo, di notte, con tentativi limitati (20/12/2026).
            from web.services.riparazione_documenti_runtime import ripara_studio

            accodati += int(se_libero(lambda: ripara_studio(app, registro, tenant_id, paths), {}).get("riletture_richieste") or 0)
            proposte_storico += int(se_libero(lambda: esamina_proposte_storico_studio(app, registro, tenant_id, paths), {}).get("fascicoli") or 0)
            se_libero(lambda: aggiorna_esperienza_conclusi(app, registro, tenant_id, paths), 0)
        residui += se_libero(lambda: registro.eventi_aperti(tenant_id), 0)
        liberi = LETTURE_CONCORRENTI - letture_attive()
        if liberi <= 0:
            continue
        with _LOCK:
            attive = tuple(fid for owner, fid in _ATTIVE if owner == tenant_id)
        eventi = se_libero(
            lambda: registro.eventi_da_riprendere(
                tenant_id, limite=min(limite_per_tenant, liberi), escludi=attive,
                **({"solo_prioritari": True} if solo_prioritari else {}),
            ), []
        )
        trovati += len(eventi)
        for evento in eventi:
            if letture_attive() >= LETTURE_CONCORRENTI:
                break
            slug = _testo(evento.get("tenant_id")) or tenant_id
            if avvia_lettura_in_background(
                app,
                _testo(evento.get("fascicolo_id")),
                paths=paths,
                tenant_slug=slug,
                _accoda_evento=False,
                prioritario=bool(evento.get("priorita")),
            ):
                avviati += 1
    return {"tenant": len(targets), "trovati": trovati, "avviati": avviati, "riletture_accodate": accodati,
            "ferme_riprese": ripresi_fermi, "proposte_storico": proposte_storico, "rinvii_archivio": rinvii, "eventi_aperti": residui}


def _contesto_corrente() -> tuple[dict[str, Any], str]:
    if not has_app_context():
        return {}, ""
    return dict(getattr(g, "data_paths", {}) or {}), _testo(getattr(g, "tenant_context_slug", ""))


def lettura_dopo_evento(fascicolo_id: str) -> bool:
    """Chiamata dagli eventi del registro (documento caricato, PEC collegata): parte il thread se c'è un'app."""
    if not has_app_context():
        return False
    paths, slug = _contesto_corrente()
    try:
        # L'evento nasce da un'azione dell'avvocato (documento caricato o modificato, PEC collegata, «Leggi i nuovi»):
        # passa davanti a recuperi e riletture di massa (collaudo dei motori del 03/11/2026).
        return avvia_lettura_in_background(current_app._get_current_object(), fascicolo_id, paths=paths, tenant_slug=slug, prioritario=True)
    except Exception as exc:
        logger.debug("Lettura in sfondo non avviata per %s: %s", fascicolo_id, exc)
        return False


def stato_lettura_fascicolo(documenti: dict[str, Any], pec: dict[str, Any], *, rilettura_mirata: bool = False) -> str:
    """mai_letto, in_errore, fermo, da_aggiornare o da_leggere, dalle righe del registro dei due motori.

    La versione del motore resta provenienza della ricevuta. Solo lavoro aperto,
    fonte cambiata o recupero esplicito possono richiedere una nuova lettura.
    """
    stato_documenti, stato_pec = _testo(documenti.get("stato")), _testo(pec.get("stato"))
    if not documenti and not pec:
        return "mai_letto"
    if "errore" in (stato_documenti, stato_pec):
        return "in_errore"
    if stato_documenti in ("", "completa") and stato_pec in ("", "completa"):
        if rilettura_mirata:
            return "da_aggiornare"
        return "fermo"
    return "da_leggere"


def panoramica_letture(*, includi_fermi: bool = True, limite: int = 0) -> dict[str, Any]:
    """Lo stato della lettura su tutti i fascicoli dello studio, in una schermata.

    Con trecento fascicoli non si puo' aprirli uno alla volta per sapere se sono
    stati letti. Qui si guarda il registro — non i documenti: nessun file viene
    aperto e nessuna impronta ricalcolata — e si dice, per ciascuno, se i due
    motori hanno finito, quanto hanno letto e quando.

    La riga di un fascicolo mai esaminato non esiste nel registro: quel
    fascicolo compare come «mai letto», che e' un'informazione, non un errore.
    """
    from web.helpers import get_fascicoli

    registro = registro_corrente()
    tenant = tenant_corrente()
    try:
        righe_documenti = {
            _testo(r.get("fascicolo_id")): r for r in registro.righe_fascicoli(tenant, lettore=LETTORE_DOCUMENTI)
        }
        righe_pec = {
            _testo(r.get("fascicolo_id")): r for r in registro.righe_fascicoli(tenant, lettore=LETTORE_PEC)
        }
        riletture_mirate: set[str] = set()
        conteggi = registro.conteggi_letture(tenant)
    except Exception:
        logger.exception("Panoramica delle letture non disponibile")
        return {"ok": False, "message": "Registro delle letture non leggibile."}

    fascicoli = list(get_fascicoli().tutti(archiviati=True))
    voci: list[dict[str, Any]] = []
    totali = {"fascicoli": 0, "fermi": 0, "da_leggere": 0, "in_errore": 0, "mai_letti": 0, "da_aggiornare": 0,
              "oggetti_letti": 0, "oggetti_non_leggibili": 0}
    for fascicolo in fascicoli:
        fascicolo_id = _testo(getattr(fascicolo, "id", ""))
        if not fascicolo_id:
            continue
        totali["fascicoli"] += 1
        documenti = righe_documenti.get(fascicolo_id) or {}
        pec = righe_pec.get(fascicolo_id) or {}
        per_stato = conteggi.get(fascicolo_id) or {}
        letti = int(per_stato.get("letto", 0))
        non_leggibili = int(per_stato.get("non_leggibile", 0))
        totali["oggetti_letti"] += letti
        totali["oggetti_non_leggibili"] += non_leggibili
        stato = stato_lettura_fascicolo(documenti, pec, rilettura_mirata=fascicolo_id in riletture_mirate)
        totali[{"fermo": "fermi", "da_leggere": "da_leggere", "in_errore": "in_errore", "mai_letto": "mai_letti",
                "da_aggiornare": "da_aggiornare"}[stato]] += 1
        if stato == "fermo" and not includi_fermi:
            continue
        voci.append({
            "fascicoloId": fascicolo_id,
            "numero": _testo(getattr(fascicolo, "numero", "")),
            "titolo": _testo(getattr(fascicolo, "titolo", "")),
            "cliente": _testo(getattr(fascicolo, "nome_cliente", "")),
            "stato": stato,
            "documentiLetti": int(documenti.get("oggetti_letti") or 0),
            "documentiTotali": int(documenti.get("oggetti_totali") or 0),
            "pecLette": int(pec.get("oggetti_letti") or 0),
            "pecTotali": int(pec.get("oggetti_totali") or 0),
            "nonLeggibili": non_leggibili,
            "ultimaLettura": _iso_a_etichetta(_testo(documenti.get("aggiornato_il")) or _testo(pec.get("aggiornato_il"))),
            "versioneMotore": _testo(documenti.get("versione_lettore")),
        })
    ordine = {"in_errore": 0, "mai_letto": 1, "da_leggere": 2, "da_aggiornare": 3, "fermo": 4}
    voci.sort(key=lambda v: (ordine.get(v["stato"], 9), v["numero"] or v["fascicoloId"]))
    if limite > 0:
        voci = voci[:limite]
    totali["tutti_fermi"] = totali["fascicoli"] > 0 and totali["fermi"] == totali["fascicoli"]
    return {"ok": True, "totali": totali, "fascicoli": voci}


def _iso_a_etichetta(valore: str) -> str:
    """La data come la scrive un atto italiano; vuota se non c'e'."""
    testo = _testo(valore)
    if not testo:
        return ""
    try:
        momento = datetime.fromisoformat(testo.replace("Z", "+00:00"))
    except ValueError:
        return testo[:19]
    if momento.tzinfo is None:
        momento = momento.replace(tzinfo=ROME)
    return momento.astimezone(ROME).strftime("%d/%m/%Y %H:%M")


def lettura_automatica_corrente(*, limite_oggetti: int = 150, usa_marker_scheduler: bool = False) -> dict[str, Any]:
    """Tutti i fascicoli dello studio corrente: legge solo ciò che manca, entro un tetto di oggetti per giro."""
    from web.helpers import get_fascicoli

    paths, _slug = _contesto_corrente()
    app_obj = current_app._get_current_object() if has_app_context() else None
    if usa_marker_scheduler:
        marker = _scheduler_idle_attivo(app_obj, paths)
        if marker:
            return _report_scheduler_saltato(marker)
    registro = registro_corrente()
    fascicoli = list(get_fascicoli().tutti(archiviati=True))
    report = {"fascicoli": len(fascicoli), "esaminati": 0, "documenti_letti": 0, "pec_lette": 0, "fatti": 0, "verificati": 0, "promossi": 0, "senza_testo": 0, "restano": 0, "saltati": 0}
    residuo = max(1, int(limite_oggetti))
    # Prima i fascicoli aperti, poi gli archiviati; dentro ciascun gruppo prima i mai letti e poi quelli
    # esaminati da più tempo. Con l'ordine fisso per codice il tetto di oggetti si esauriva sempre sui primi
    # fascicoli e quelli in fondo all'elenco non venivano mai raggiunti (verifica del 01/11/2026: fascicolo
    # fermo al 17/09/2026). Ogni giro aggiorna la riga del fascicolo, quindi l'elenco ruota da solo.
    try:
        ultimo_giro = {_testo(r.get("fascicolo_id")): _testo(r.get("aggiornato_il")) for r in registro.righe_fascicoli(tenant_corrente(), lettore=LETTORE_DOCUMENTI)}
    except Exception:
        ultimo_giro = {}
    fascicoli.sort(key=lambda f: (
        1 if _testo(getattr(getattr(f, "stato", ""), "value", getattr(f, "stato", ""))).upper() == "ARCHIVIATO" else 0,
        ultimo_giro.get(_testo(getattr(f, "id", "")), ""),
        _testo(getattr(f, "id", "")),
    ))
    for fascicolo in fascicoli:
        if residuo <= 0:
            report["restano"] += 1
            continue
        try:
            # Anche i documenti letti da una versione precedente del motore: senza rilettura un fascicolo chiuso,
            # in cui non entra più nulla, restava per sempre «da leggere» (verifica del 01/11/2026: 76 oggetti).
            esito = leggi_fascicolo(fascicolo, limite=residuo, registro=registro, rileggi_superati=True)
        except Exception as exc:
            logger.warning("Lettura automatica non completata per il fascicolo %s: %s", getattr(fascicolo, "id", ""), exc)
            continue
        report["esaminati"] += 1
        documenti = esito.get("documenti") or {}
        pec = esito.get("pec") or {}
        documenti_letti = int(documenti.get("letti") or 0)
        pec_lette = int(pec.get("letti") or 0)
        senza_testo = int(documenti.get("senza_testo") or 0)
        letti = documenti_letti + pec_lette
        residuo -= letti + senza_testo
        report["documenti_letti"] += documenti_letti
        report["pec_lette"] += pec_lette
        report["fatti"] += int(documenti.get("fatti") or 0) + int(pec.get("fatti") or 0)
        report["verificati"] += int(documenti.get("verificati") or 0) + int(pec.get("verificati") or 0)
        report["promossi"] += int(esito["promossi"])
        report["senza_testo"] += senza_testo
        report["restano"] += int(esito["restano"])
    if usa_marker_scheduler:
        _scrivi_scheduler_idle(app_obj, paths, report)
    _sveglia_lettura_sentenze(report)
    return report


def _sveglia_lettura_sentenze(report: dict[str, Any]) -> None:
    """Chiede il giro Lex quando e' arrivato davvero qualcosa di nuovo.

    Il giro che riconosce le sentenze girava a orologio ogni dieci minuti e
    per accorgersi che non c'era niente da fare elencava decine di migliaia
    di file. Ma chi sa che e' arrivato un documento nuovo e' questo motore,
    ed e' lui a doverlo dire — appena l'ha letto, non dieci minuti dopo.

    `dedupe_open=True` serve a non accodare una richiesta per ogni documento
    di un fascicolo con trecento allegati: finche' ce n'e' una in attesa,
    basta quella.

    Se la richiesta non riesce non si solleva nulla: il giro notturno resta
    la rete di sicurezza, e questa e' un'accelerazione, non l'unica strada.
    """
    if int(report.get("documenti_letti") or 0) <= 0 and int(report.get("pec_lette") or 0) <= 0:
        return
    try:
        from web.services.scheduler_admin_surface import request_scheduler_run

        request_scheduler_run(
            "lex_sentenza_economia_auto",
            username="motore letture",
            dedupe_open=True,
        )
    except Exception:
        logger.debug(
            "Richiesta di lettura sentenze non inoltrata: la passata notturna la recuperera'.",
            exc_info=True,
        )


def lettura_automatica_per_tutti(app: Any, *, limite_oggetti: int = 150, usa_marker_scheduler: bool = False) -> dict[str, Any]:
    """Il job dello scheduler: ogni studio attivo, con il suo contesto tenant-aware."""
    if usa_marker_scheduler:
        # Il recupero periodico usa soltanto la coda SQL. La scansione storica
        # resta esplicita (usa_marker_scheduler=False), mai attivata dal timer.
        recupero = riprendi_eventi_lettura(app, limite_per_tenant=max(1, min(20, int(limite_oggetti))))
        rinvii = int(recupero.get("rinvii_archivio") or 0)
        return {
            "ok": True, "job": "archivio_letture_automatico", "mode": "event_queue",
            "message": f"Archivio delle letture occupato: {rinvii} controlli da ripetere." if rinvii else "",
            "tenants": [], "queue": recupero,
            # Il numero dei posti disponibili limita gli avvii, non il lavoro residuo nel registro.
            "totals": {"esaminati": int(recupero.get("avviati") or 0),
                       "restano": max(int(recupero.get("eventi_aperti") or 0), letture_attive()) + rinvii,
                       "rinvii_archivio": rinvii},
        }

    from web.services.fascicoli_presidi_runtime import _active_tenants, _attach_tenant_context

    totali = {"fascicoli": 0, "esaminati": 0, "documenti_letti": 0, "pec_lette": 0, "fatti": 0, "verificati": 0, "promossi": 0, "senza_testo": 0, "restano": 0, "saltati": 0}
    studi: list[dict[str, Any]] = []
    attivi = _active_tenants(app)
    if attivi:
        from pct.tenant import GestioneTenant

        manager = GestioneTenant(registry_path=app.config["TENANTS_REGISTRY"])
        for studio in attivi:
            slug = _testo(getattr(studio, "slug", "")).lower()
            with app.app_context(), app.test_request_context(f"/__scheduler/archivio-letture/{slug}"):
                _attach_tenant_context(manager, studio)
                report = lettura_automatica_corrente(limite_oggetti=limite_oggetti, usa_marker_scheduler=usa_marker_scheduler)
            studi.append({"tenant": slug, **report})
    elif app.config.get("MULTI_TENANT"):
        return {"ok": False, "job": "archivio_letture_automatico", "error": "nessuno studio attivo: la lettura automatica non ha fascicoli su cui lavorare", "tenants": [], "totals": totali}
    else:
        with app.app_context(), app.test_request_context("/__scheduler/archivio-letture/default"):
            g.multi_tenant_enabled = False
            g.tenant_context_missing = False
            g.tenant_context_slug = ""
            report = lettura_automatica_corrente(limite_oggetti=limite_oggetti, usa_marker_scheduler=usa_marker_scheduler)
        studi.append({"tenant": "default", **report})
    for voce in studi:
        for chiave in totali:
            totali[chiave] += int(voce.get(chiave) or 0)
    prossimi = sorted(str(voce.get("prossimo_controllo") or "") for voce in studi if voce.get("prossimo_controllo"))
    if prossimi:
        totali["prossimo_controllo"] = prossimi[0]
    return {"ok": True, "job": "archivio_letture_automatico", "tenants": studi, "totals": totali}


def _consegna_dopo_ocr(registro: RegistroLetture, tenant: str, fascicolo_id: str) -> None:
    """I fatti letti dal worker OCR arrivano ai presìdi al giro successivo della coda.

    Il worker OCR gira senza Flask e non può scrivere agenda e scadenziario: riapre
    il ciclo del fascicolo (l'impronta dei documenti non cambia con l'OCR, quindi
    senza questo il fascicolo resterebbe «fermo») e accoda l'evento che lo
    scheduler riprende entro un minuto, con la consegna ai presìdi.
    """
    _segna_ciclo(
        registro, tenant, fascicolo_id, impronta="", totali=0, letti=0, stato="parziale",
        motivo="nuovi dati letti dall'OCR da consegnare ai presìdi",
    )
    try:
        registro.accoda_evento(tenant, fascicolo_id)
    except Exception as exc:
        logger.warning("Evento di consegna dopo l'OCR non accodato per %s: %s", fascicolo_id, exc)


def registra_lettura_ocr_nell_archivio(job: Any, testo: str) -> int:
    """Il testo OCR già indicizzato viene verificato dalla coda nel contesto del tenant.

    Il worker non possiede il contesto Flask/SQL dello studio: non deve estrarre
    fatti usando il database globale né chiudere il motore documenti senza RG.
    Riapre soltanto questa fonte e conserva i fatti fino alla lettura governata.
    """
    registro_path = _testo(getattr(job, "registro_path", ""))
    if not registro_path or not str(testo or "").strip():
        return 0
    registro = registro_per_percorsi({"REGISTRO_LETTURE_DB": registro_path})
    tenant = _testo(getattr(job, "tenant_id", ""))
    oggetto = registro.oggetto(tenant, job.id_fasc, "documento", job.id_doc)
    if oggetto is None:
        raise ValueError("Fonte OCR assente dal registro dello studio.")
    # Il job porta l'impronta del file conservato (cifrato quando la cifratura è attiva), il registro conosce anche
    # quella del contenuto in chiaro: va bene l'una o l'altra. Confrontare solo l'impronta del registro faceva
    # finire in errore ogni OCR di un documento cifrato (collaudo dei motori del 03/11/2026).
    impronta_job = _testo(getattr(job, "hash_sha256", "")).lower()
    if impronta_job not in {oggetto.impronta, _testo(oggetto.sha256).lower(), _testo(oggetto.sha256_archivio).lower()} - {""}:
        raise ValueError("Impronta OCR diversa dalla fonte corrente del fascicolo.")
    registro.accoda_testo_ocr(tenant, job.id_fasc, oggetto)
    return 0


__all__ = [
    "LETTORE_DOCUMENTI", "LETTORE_PEC", "avvia_lettura_in_background", "collaudo_lettore_payload", "date_note_fascicolo", "decidi_fatto", "fatti_fascicolo", "importi_noti_fascicolo",
    "leggi_fascicolo", "lettura_automatica_corrente", "lettura_automatica_per_tutti", "lettura_dopo_evento", "percorso_collaudo",
    "registra_lettura_ocr_nell_archivio", "stato_archivio_payload", "testi_documento",
]
