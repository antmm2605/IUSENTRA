"""Scadenze lette dai PDF dei fascicoli: lettura in sfondo, anteprima dall'archivio.

La pagina Scadenziario apriva e leggeva i PDF di tutti i fascicoli dentro la
richiesta dell'avvocato, con un limite di tempo che fermava la scansione a metà.
Ora ogni PDF si legge una volta sola, in sfondo, e le scadenze trovate si
conservano nel registro delle letture (lettore `scadenze_pdf`, impronta del
documento): l'anteprima le prende dal registro senza aprire file e, se qualche
documento è nuovo o cambiato, avvia la lettura in sfondo e lo dichiara
(`summary.pending`). Il client ripete l'anteprima finché la lettura non finisce.

Base normativa: art. 3 D.M. 44/2011 e art. 20 CAD (impronta e integrità dei
documenti informatici); regola del registro delle letture (CLAUDE.md).
"""

from __future__ import annotations

import hashlib
import logging
import threading
from dataclasses import fields
from time import monotonic
from typing import Any, Callable

from flask import current_app, g, has_request_context

from pct.registro_letture.controller_modello import FonteSuperata, PrenotazionePersa, StatoPrenotazione
from web.services import pdf_deadline_import as pdf

logger = logging.getLogger(__name__)

LETTORE = "scadenze_pdf"
VERSIONE = "scadenze-pdf.v1"

_LOCK = threading.Lock()
_IN_CORSO: dict[str, int] = {}
_CAMPI_CANDIDATO = {f.name for f in fields(pdf.PdfDeadlineCandidate)}


def _tenant() -> str:
    from web.services.registro_letture_runtime import tenant_corrente

    return tenant_corrente()


def _documenti_pdf(gestione_fascicoli: Any, fascicolo: Any, *, oggetti=()) -> list[tuple[Any, Any, Any]]:
    """(documento, percorso, oggetto del registro) dei PDF presenti, senza aprire i file."""
    from pct.registro_letture.inventario import oggetto_da_documento
    from web.services.registro_letture_runtime import cifratura_attiva

    cifrati = cifratura_attiva()
    noti = {oggetto.oggetto_id: oggetto for oggetto in oggetti if oggetto.tipo == "documento"}
    righe = []
    for documento in list(getattr(fascicolo, "documenti", []) or []):
        percorso = pdf._document_path(gestione_fascicoli, fascicolo, documento)
        if not pdf._is_pdf_document(documento, percorso, require_available=False):
            continue
        oggetto = oggetto_da_documento(documento, fascicolo, cifratura_attiva=cifrati)
        if oggetto is not None:
            noto = noti.get(oggetto.oggetto_id)
            if (noto and noto.presente and not oggetto.sha256 and oggetto.sha256_archivio
                    and noto.sha256_archivio == oggetto.sha256_archivio):
                oggetto.sha256 = noto.sha256
            righe.append((documento, percorso, oggetto))
    return righe


def _letture_registrate(registro: Any, tenant: str, fascicolo_id: str, *, oggetti) -> dict[tuple[str, str], Any]:
    letti = {}
    correnti = {(oggetto.oggetto_id, oggetto.impronta) for oggetto in oggetti if oggetto.presente}
    for lettura in registro.letture(tenant, fascicolo_id, lettore=LETTORE):
        # Una nuova versione del motore non autorizza da sola a riaprire una
        # fonte invariata. Gli errori restano distinti e richiedono recupero mirato.
        chiave = (lettura.oggetto_id, lettura.sha256)
        if chiave in correnti and lettura.stato in {"letto", "errore", "non_leggibile"}:
            letti[chiave] = lettura
    if any(lettura.stato != "letto" for lettura in letti.values()):
        # Il recupero esplicito mantiene la ricevuta negativa finché riesce.
        # Durante il claim è ancora pendente per la UI, senza riaprire i successi.
        with registro.connection() as conn:
            richiesti = conn.execute(
                "SELECT oggetto_id,sha256 FROM letture_lavori WHERE tenant_id=? AND fascicolo_id=? "
                "AND lettore=? AND recovery_generation>0 AND stato IN ('pending','running')",
                (tenant, fascicolo_id, LETTORE),
            ).fetchall()
        for richiesto in richiesti:
            chiave = (richiesto["oggetto_id"], richiesto["sha256"])
            if chiave in letti and letti[chiave].stato != "letto":
                letti.pop(chiave)
    return letti


def _candidato(dati: dict[str, Any], markers: dict[str, str], semantic: dict[str, str]) -> pdf.PdfDeadlineCandidate:
    candidato = pdf.PdfDeadlineCandidate(**{k: v for k, v in dati.items() if k in _CAMPI_CANDIDATO})
    esistente = markers.get(candidato.id, "") or semantic.get(candidato.semantic_key, "")
    candidato.duplicate = bool(esistente)
    candidato.existing_deadline_id = esistente
    candidato.selected = not candidato.duplicate and candidato.confidence >= 0.68
    return candidato


def _fascicolo_corrente(fascicolo_id):
    """Il catalogo SQL proprietario, senza riutilizzare copie in memoria del worker."""
    from pct.fascicoli import GestioneFascicoli
    from web.services.document_intelligence_runtime import fascicoli_db_path
    from web.services.studio_readonly import request_studio_reader

    with request_studio_reader(fascicoli_db_path()) as backend:
        rows = backend.fetchall_readonly("SELECT * FROM fascicoli WHERE id=?", (str(fascicolo_id),))
    return GestioneFascicoli._row_to_fascicolo(dict(rows[0])) if rows else None


def _verifica_catalogo(fascicolo_id, oggetto):
    from pct.registro_letture.inventario import oggetto_da_documento
    from web.services.registro_letture_runtime import cifratura_attiva

    corrente = _fascicolo_corrente(fascicolo_id)
    documento = next((doc for doc in getattr(corrente, "documenti", ()) if str(doc.id) == oggetto.oggetto_id), None)
    fonte = oggetto_da_documento(documento, corrente, cifratura_attiva=cifratura_attiva()) if documento else None
    if (fonte is None or fonte.sha256_archivio != oggetto.sha256_archivio
            or (fonte.sha256 and oggetto.sha256 and fonte.sha256 != oggetto.sha256)):
        raise FonteSuperata("Il documento delle scadenze è stato sostituito o rimosso.")


def leggi_documento(registro: Any, tenant: str, fascicolo: Any, documento: Any, percorso: Any, oggetto: Any) -> int:
    """Prenota la fonte corrente, apre una sola volta e pubblica con CAS."""
    from pct.document_crypto import decrypt_doc
    from pct.document_intelligence.security import DEFAULT_MAX_DOCUMENT_AI_BYTES
    from web.services.archivio_letture_tentativi import SECONDI_PER_TURNO, errore_di_sistema

    if _tenant() != tenant:
        raise FonteSuperata("Studio delle scadenze diverso dal proprietario corrente.")
    fascicolo_id = str(fascicolo.id)
    prenotazione = registro.prenota_lettura(tenant, fascicolo_id, oggetto, LETTORE)
    if prenotazione.stato != StatoPrenotazione.ACQUISITA:
        return 0
    with registro.lettura_in_corso(prenotazione.prenotazione):
        inizio = ultimo_rinnovo = monotonic()

        def verifica_attiva():
            nonlocal ultimo_rinnovo
            adesso = monotonic()
            if adesso - inizio > SECONDI_PER_TURNO:
                raise TimeoutError("Tempo di lettura PDF esaurito: occorre recupero mirato.")
            if adesso - ultimo_rinnovo >= 30:
                with registro.pubblicazione_lettura(registro.lettura_corrente()):
                    _verifica_catalogo(fascicolo_id, oggetto)
                    registro.rinnova_lettura(registro.lettura_corrente())
                ultimo_rinnovo = adesso

        try:
            with registro.pubblicazione_lettura(registro.lettura_corrente()):
                _verifica_catalogo(fascicolo_id, oggetto)
            if not oggetto.sha256_archivio:
                raise ValueError("Impronta del PDF conservato non disponibile.")
            if percorso.stat().st_size > DEFAULT_MAX_DOCUMENT_AI_BYTES:
                raise ValueError("PDF oltre la dimensione consentita dal motore documentale: occorre recupero mirato.")
            archivio = percorso.read_bytes()
            if hashlib.sha256(archivio).hexdigest() != oggetto.sha256_archivio:
                # Il catalogo è appena stato verificato: sono i byte sul disco a non corrispondere più
                # all'impronta registrata. Errore di quel solo PDF con il suo motivo (art. 20 CAD); senza
                # ricevuta la lettura veniva ritentata a ogni giro, per sempre.
                from pct.document_intelligence.reading_controller import OriginaleAlterato
                raise OriginaleAlterato()
            contenuto = decrypt_doc(archivio)
            digest = hashlib.sha256(contenuto).hexdigest()
            if oggetto.sha256 and digest != oggetto.sha256:
                raise FonteSuperata("Il contenuto del PDF non coincide con la fonte prenotata.")
            registro.registra_impronta_contenuto(
                tenant, fascicolo_id, oggetto.tipo, oggetto.oggetto_id,
                sha256=digest, sha256_archivio=oggetto.sha256_archivio, dimensione=len(contenuto),
            )
            candidati = pdf._candidates_from_document(
                fascicolo=fascicolo, documento=documento, path=percorso,
                existing_markers={}, existing_semantic={}, content_bytes=contenuto,
                strict=True, check_active=verifica_attiva,
            )
            verifica_attiva()
            stato, esito = "letto", {"candidati": [c.to_dict() for c in candidati]}
        except PrenotazionePersa:
            registro.rilascia_lettura(registro.lettura_corrente())
            raise
        except Exception as exc:
            from pct.document_intelligence.guasti import CODICE_GENERICO, classifica

            if errore_di_sistema(exc):
                registro.rilascia_lettura(registro.lettura_corrente(), incolpevole=not isinstance(exc, MemoryError))
                raise
            guasto = classifica(exc)
            logger.warning("Scadenze PDF: documento %s non letto: %s", documento.id, guasto.causa)
            # I messaggi propri di questo lettore sono già in italiano; per gli altri vale il motivo del codice.
            motivo = str(exc)[:240] if guasto.codice == CODICE_GENERICO and isinstance(exc, ValueError) else guasto.motivo
            candidati, stato = [], "errore"
            esito = {"candidati": [], "motivo": motivo, "error_code": guasto.codice, "causa": guasto.causa}
        try:
            with registro.pubblicazione_lettura(registro.lettura_corrente()):
                _verifica_catalogo(fascicolo_id, oggetto)
                corrente = registro.oggetto(tenant, fascicolo_id, oggetto.tipo, oggetto.oggetto_id)
                registro.segna_letto(tenant, fascicolo_id, corrente, LETTORE, versione=VERSIONE, stato=stato, esito=esito)
        except PrenotazionePersa:
            # Esito non pubblicabile (fonte sostituita): nessuna prenotazione resta appesa.
            registro.rilascia_lettura(registro.lettura_corrente())
            raise
        return len(candidati)


def _avvia_in_sfondo(fascicoli_ids: list[str]) -> bool:
    """Una sola lettura per studio alla volta; legge i PDF mancanti dei fascicoli indicati."""
    if not has_request_context():
        return False
    from web.services.registro_letture_context import risolvi_registro

    tenant = _tenant()
    backend_prenotato = risolvi_registro()
    with _LOCK:
        if _IN_CORSO.get(tenant):
            return True
        _IN_CORSO[tenant] = 1
    app = current_app._get_current_object()
    percorsi = dict(getattr(g, "data_paths", {}) or {})
    contesto = {
        "studio_risolto": getattr(g, "tenant", None) is not None,
        "tenant_context_slug": getattr(g, "tenant_context_slug", ""),
        "multi_tenant_enabled": getattr(g, "multi_tenant_enabled", False),
    }

    def corsa() -> None:
        try:
            with app.app_context(), app.test_request_context("/__scadenze-pdf"):
                g.data_paths = percorsi
                g.tenant = None
                if contesto["studio_risolto"]:
                    from pct.tenant import GestioneTenant

                    g.tenant = GestioneTenant(app.config["TENANTS_REGISTRY"]).get(tenant)
                    if g.tenant is None:
                        raise FonteSuperata("Studio della lettura PDF non più disponibile.")
                g.tenant_context_slug = contesto["tenant_context_slug"]
                g.multi_tenant_enabled = contesto["multi_tenant_enabled"]
                g.tenant_context_required = False
                g.tenant_context_missing = False
                from web.helpers import get_fascicoli
                from web.services.registro_letture_runtime import aggiorna_inventario, registro_corrente

                if _tenant() != tenant or risolvi_registro() != backend_prenotato:
                    raise FonteSuperata("Proprietario o backend delle scadenze cambiato dopo l'avvio.")
                gestione = get_fascicoli()
                registro = registro_corrente()
                for fascicolo_id in fascicoli_ids:
                    fascicolo = _fascicolo_corrente(fascicolo_id)
                    if fascicolo is None:
                        continue
                    aggiorna_inventario(fascicolo, registro=registro, con_pec=False)
                    oggetti = registro.oggetti(tenant, fascicolo_id)
                    letti = _letture_registrate(registro, tenant, fascicolo_id, oggetti=oggetti)
                    for documento, percorso, oggetto in _documenti_pdf(gestione, fascicolo, oggetti=oggetti):
                        if (oggetto.oggetto_id, oggetto.impronta) in letti:
                            continue
                        try:
                            leggi_documento(registro, tenant, fascicolo, documento, percorso, oggetto)
                        except PrenotazionePersa:
                            logger.info("Fonte PDF superata o prenotazione persa: risultato non pubblicato (%s).", documento.id)
        except Exception:
            logger.exception("Lettura in sfondo delle scadenze PDF interrotta")
        finally:
            with _LOCK:
                _IN_CORSO.pop(tenant, None)

    from pct.semaforo_motori import in_turno

    # Un solo motore pesante alla volta sul server (pct/semaforo_motori/).
    threading.Thread(target=in_turno("lettura scadenze PDF", corsa), name=f"scadenze-pdf-{tenant}", daemon=True).start()
    return True


def lettura_in_corso() -> bool:
    try:
        return bool(_IN_CORSO.get(_tenant()))
    except Exception:
        return False


def anteprima(
    *,
    gestione_fascicoli: Any,
    gestione_scadenziario: Any,
    id_fascicolo: str = "",
    avvia_lettura: bool = True,
    fascicolo_visibile: Callable[[Any], bool] | None = None,
) -> dict[str, Any]:
    """Le scadenze già lette dai PDF, senza aprire file; i PDF nuovi si leggono in sfondo."""
    from web.services.registro_letture_runtime import registro_corrente

    registro = registro_corrente()
    tenant = _tenant()
    fascicoli = pdf._fascicoli_da_scansionare(gestione_fascicoli, id_fascicolo)
    if fascicolo_visibile is not None:
        fascicoli = [fascicolo for fascicolo in fascicoli if fascicolo_visibile(fascicolo)]
    markers, semantic = pdf._existing_import_markers(gestione_scadenziario)
    candidati: list[pdf.PdfDeadlineCandidate] = []
    letti = da_leggere = errori = 0
    avvisi = []
    con_mancanti: list[str] = []
    for fascicolo in fascicoli:
        fascicolo_id = str(getattr(fascicolo, "id", "") or "")
        oggetti = registro.oggetti(tenant, fascicolo_id)
        registrati = _letture_registrate(registro, tenant, fascicolo_id, oggetti=oggetti)
        mancanti = 0
        for _documento, _percorso, oggetto in _documenti_pdf(gestione_fascicoli, fascicolo, oggetti=oggetti):
            chiave = (oggetto.oggetto_id, oggetto.impronta)
            if chiave in registrati:
                lettura = registrati[chiave]
                if lettura.stato == "letto":
                    letti += 1
                    candidati.extend(_candidato(dati, markers, semantic) for dati in (lettura.esito or {}).get("candidati", []))
                else:
                    errori += 1
                    avvisi.append(f"{oggetto.nome}: lettura PDF non riuscita; occorre recupero mirato.")
            else:
                mancanti += 1
        if mancanti:
            da_leggere += mancanti
            con_mancanti.append(fascicolo_id)
    candidati = pdf._deduplicate_candidates(candidati)
    candidati.sort(key=lambda item: (item.duplicate, item.due_date, item.fascicolo_label, item.document_name))
    avviata = bool(con_mancanti) and avvia_lettura and _avvia_in_sfondo(con_mancanti)
    if da_leggere:
        avvisi.append(
            f"{da_leggere} PDF ancora da leggere: la lettura prosegue in sfondo e l'elenco si aggiorna da solo."
            if avviata else f"{da_leggere} PDF ancora da leggere."
        )
    risultato = pdf.PdfDeadlinePreview(candidati, len(fascicoli), letti, errori, avvisi).to_dict()
    risultato["summary"]["pending"] = da_leggere
    risultato["summary"]["scanning"] = bool(da_leggere and (avviata or lettura_in_corso()))
    return risultato


def candidati_per_import(*, gestione_fascicoli: Any, gestione_scadenziario: Any, id_fascicolo: str = "") -> list[pdf.PdfDeadlineCandidate]:
    """Per l'importazione: gli stessi candidati dell'anteprima, dal registro."""
    esito = anteprima(
        gestione_fascicoli=gestione_fascicoli,
        gestione_scadenziario=gestione_scadenziario,
        id_fascicolo=id_fascicolo,
        avvia_lettura=False,
    )
    return [pdf.PdfDeadlineCandidate(**{k: v for k, v in c.items() if k in _CAMPI_CANDIDATO}) for c in esito["candidates"]]


__all__ = ["LETTORE", "VERSIONE", "anteprima", "candidati_per_import", "leggi_documento", "lettura_in_corso"]
