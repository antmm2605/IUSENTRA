"""Autorizza l'indice per singola fonte corrente, prima di aprire i byte."""
from __future__ import annotations

import hashlib
from contextlib import contextmanager

from pct.registro_letture.controller_modello import (
    FonteSuperata, PrenotazionePersa, StatoPrenotazione,
)
from .publication import publication, reading_publication, system_failure


class OriginaleAlterato(ValueError):
    """Il file conservato non ha più l'impronta registrata al caricamento (art. 20 CAD).

    Non è una fonte superata: l'inventario del fascicolo è quello corrente, sono i byte sul disco a non
    corrispondere. È l'errore di quel solo documento, con il suo motivo; l'impronta registrata non si tocca.
    """

    codice = "stored_file_altered"

    def __init__(self):
        super().__init__("Il file conservato non corrisponde più all'impronta registrata al caricamento.")


def valid_digest(value):
    value = str(value or "").lower()
    return len(value) == 64 and all(char in "0123456789abcdef" for char in value)


class DocumentReadingController:
    def __init__(self, registry, tenant, fascicolo, objects, validate_current):
        self.registry, self.tenant, self.fascicolo = registry, str(tenant), str(fascicolo)
        self.objects = {item.oggetto_id: item for item in objects if item.tipo == "documento"}
        self.validate_current = validate_current

    def _failure(self, source, code):
        source.metadata["_controller_state"] = "error"
        source.metadata["_controller_error"] = code

    @contextmanager
    def source(self, service, source, records, context):
        from .indexer import _ready_source_has_extracted_text, _state_for_source

        source.metadata.pop("_controller_state", None)
        source.metadata.pop("_controller_error", None)
        if (source.tenant_id, source.fascicolo_id) != (self.tenant, self.fascicolo):
            raise FonteSuperata("Fonte DocumentAI appartenente a un altro studio o fascicolo.")
        key = str(source.metadata.get("documento_id") or source.source_id)
        obj = self.objects.get(key)
        if obj is None:
            raise FonteSuperata("Fonte DocumentAI assente dall'inventario corrente.")
        declared = str(source.sha256 or "").lower()
        if declared and declared not in {obj.sha256, obj.sha256_archivio}:
            raise FonteSuperata("L'impronta DocumentAI non coincide con il documento corrente.")
        source.sha256 = obj.sha256 if valid_digest(obj.sha256) else ""
        usable = _ready_source_has_extracted_text(
            service, tenant_id=self.tenant, fascicolo_id=self.fascicolo,
            source=source, records=records)
        outcome = self.registry.prenota_lettura(self.tenant, self.fascicolo, obj, "indice_documentale")
        if outcome.stato == StatoPrenotazione.GIA_LETTO:
            if not usable:
                self._failure(source, "testo_salvato_incompleto")
            yield False
            return
        if outcome.stato != StatoPrenotazione.ACQUISITA:
            if outcome.stato == StatoPrenotazione.OCCUPATA:
                source.metadata["_controller_state"] = "indexing"
            else:
                self._failure(source, "recupero_mirato_necessario")
            yield False
            return
        with self.registry.lettura_in_corso(outcome.prenotazione):
            @contextmanager
            def guard():
                claim = self.registry.lettura_corrente()
                with self.registry.pubblicazione_lettura(claim):
                    self.validate_current(obj)
                    yield
                    self.validate_current(obj)

            yielded = False
            try:
                with reading_publication(guard):
                    native_state = _state_for_source(source, records)
                    # Una ricevuta SQL negativa/ready incompleta non autorizza da sola
                    # una nuova lettura: occorre il bersaglio esplicito del recupero.
                    if not usable and native_state in {"error", "ready", "archived", "indexing"}:
                        if not outcome.prenotazione.recupero_generazione:
                            self._failure(source, "testo_salvato_incompleto" if native_state == "ready"
                                          else "recupero_mirato_necessario")
                            self._receipt(source, obj, "errore")
                            yielded = True
                            yield False
                            return
                    if not usable and source.supported:
                        self._read_current(source, obj)
                    source.metadata["_controller_retry"] = bool(outcome.prenotazione.recupero_generazione)
                    yielded = True
                    yield True
                    current = records  # aggiornati in-place dall'indicizzatore nativo
                    good = _ready_source_has_extracted_text(
                        service, tenant_id=self.tenant, fascicolo_id=self.fascicolo,
                        source=source, records=current)
                    if good:
                        self._receipt(source, obj, "letto")
                    else:
                        self._failure(source, "source_processing_failed")
                        self._receipt(source, obj, "errore" if source.supported else "non_leggibile")
            except FonteSuperata:
                # Dentro un evento del fascicolo la coda riprende il giro da capo (il chiamante gestisce
                # ``PrenotazionePersa``). In una richiesta diretta («Riprova errori») la sola fonte cambiata
                # si salta: nessuna ricevuta sulla revisione superata, prenotazione rilasciata, gli altri
                # documenti proseguono e chi ha chiesto la lettura riallinea l'inventario.
                if outcome.prenotazione.evento is not None:
                    raise
                self.registry.rilascia_lettura(self.registry.lettura_corrente())
                source.metadata["_controller_state"] = "indexing"
                source.metadata["_controller_superata"] = True
                if not yielded:
                    yield False
            except PrenotazionePersa:
                raise
            except Exception as exc:
                if system_failure(exc):
                    self.registry.rilascia_lettura(self.registry.lettura_corrente())
                    raise
                self._failure(source, getattr(exc, "codice", "") or "source_processing_failed")
                with reading_publication(guard):
                    self._receipt(source, obj, "errore", motivo=str(exc)[:300])
                if not yielded:
                    yield False
            finally:
                source.metadata.pop("_controller_retry", None)

    def _read_current(self, source, obj):
        with publication():
            pass  # verifica token e revisione prima dell'I/O, senza tenere lock durante l'estrazione
        if not valid_digest(obj.sha256) and not valid_digest(obj.sha256_archivio):
            raise ValueError("Impronta corrente mancante: lettura originale non autorizzata.")
        if source.content_bytes is not None:
            content = bytes(source.content_bytes)
        else:
            if source.content_path is None:
                raise ValueError("Originale corrente non disponibile.")
            raw = source.content_path.read_bytes()
            if obj.sha256_archivio and hashlib.sha256(raw).hexdigest() != obj.sha256_archivio:
                # L'inventario è stato appena allineato al fascicolo: se i byte non corrispondono, il file
                # è stato riscritto fuori dall'archivio. Errore del documento, non fonte superata.
                raise OriginaleAlterato()
            content = source.decrypt(raw) if source.decrypt is not None else raw
        digest = hashlib.sha256(content).hexdigest()
        # Negli inventari storici l'impronta del file conservato occupa anche il campo del contenuto: per
        # il registro vale «contenuto non ancora imparato» (impronte_contenuto_per_archivi) e si impara qui.
        noto = obj.sha256 if obj.sha256 != obj.sha256_archivio else ""
        if noto and digest != noto:
            raise FonteSuperata("Il contenuto letto non coincide con la fonte corrente.")
        if obj.sha256_archivio:
            self.registry.registra_impronta_contenuto(
                self.tenant, self.fascicolo, obj.tipo, obj.oggetto_id,
                sha256=digest, sha256_archivio=obj.sha256_archivio, dimensione=len(content))
        source.sha256, source.size_bytes = digest, len(content)
        source.content_bytes, source.content_path, source.decrypt = bytes(content), None, None

    def _receipt(self, source, obj, state, *, motivo=""):
        with publication():
            current = self.registry.oggetto(self.tenant, self.fascicolo, obj.tipo, obj.oggetto_id)
            self.registry.segna_letto(
                self.tenant, self.fascicolo, current, "indice_documentale", stato=state,
                esito={"stato": "ready" if state == "letto" else "error",
                       "error_code": source.metadata.get("_controller_error", ""),
                       "motivo": motivo or source.metadata.get("_controller_error", "")})
