"""Autorizza l'indice per singola fonte corrente, prima di aprire i byte."""
from __future__ import annotations

import hashlib
from contextlib import contextmanager

from pct.registro_letture.controller_modello import (
    FonteSuperata, PrenotazionePersa, StatoPrenotazione,
)
from .guasti import (
    CODICE_LETTORE_CADUTO, TENTATIVI_INTERROTTI_MASSIMI, GiroDiLettura, Guasto, conta_tentativo, eccezione_del_giro,
    guasto_di_sistema, registra_nel_log,
)
from .motivi_lettura import motivo_per_avvocato
from .publication import publication, reading_publication
from .riparazione.lettura import riparazioni_del_giro


def _rilascia_senza_contare(registry, claim, *, incolpevole=True):
    """Token rilasciato (di norma senza contare il tentativo); se neppure questo riesce lo libera la scadenza.

    Non solleva: l'errore che conta è quello che ha fermato la lettura e risale al giro.
    """
    import logging

    try:
        registry.rilascia_lettura(claim, incolpevole=incolpevole)
    except Exception:
        logging.getLogger(__name__).warning("Prenotazione non rilasciata (registro non raggiungibile): "
                                            "si libera alla scadenza", exc_info=True)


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
        # Un controller per giro del fascicolo: ricorda i sigilli AES-GCM rifiutati di fila (chiave sbagliata).
        self.giro = GiroDiLettura()

    def _failure(self, source, code):
        source.metadata["_controller_state"] = "error"
        source.metadata["_controller_error"] = code

    def _superata(self, source, claim=None, *, incolpevole=False):
        """La sola fonte cambiata si salta: nessuna ricevuta sulla revisione superata, prenotazione rilasciata.

        Gli altri documenti proseguono e chi ha chiesto la lettura riallinea l'inventario. Il tentativo si
        conta: una fonte che risulta cambiata a ogni giro non tiene occupato il fascicolo per sempre.
        """
        if claim is not None:
            self.registry.rilascia_lettura(claim, incolpevole=incolpevole)
        source.metadata["_controller_state"] = "indexing"
        source.metadata["_controller_superata"] = True

    def _chiudi_con_guasto(self, source, obj, guard, guasto: Guasto, claim):
        """Ricevuta negativa del solo documento. Vero se è stata scritta.

        Se proprio ora il registro non è raggiungibile (database bloccato) la ricevuta non si scrive: il token
        si rilascia senza contare il tentativo e il guasto di sistema risale al giro, che riprende da solo.
        """
        self._failure(source, guasto.codice)
        try:
            with reading_publication(guard):
                self._receipt(source, obj, "errore", guasto=guasto)
            return True
        except FonteSuperata:
            self._superata(source, claim)
        except PrenotazionePersa:
            self.registry.rilascia_lettura(claim)
            if claim.evento is not None:
                raise
            source.metadata["_controller_state"] = "indexing"
        except Exception as exc:
            if not guasto_di_sistema(exc):
                raise
            _rilascia_senza_contare(self.registry, claim)
            raise
        return False

    @contextmanager
    def source(self, service, source, records, context):
        from .indexer import _ready_source_has_extracted_text, _state_for_source

        for chiave in ("_controller_state", "_controller_error", "_controller_superata", "_index_failure"):
            source.metadata.pop(chiave, None)
        key = str(source.metadata.get("documento_id") or source.source_id)
        obj = self.objects.get(key)
        declared = str(source.sha256 or "").lower()
        if ((source.tenant_id, source.fascicolo_id) != (self.tenant, self.fascicolo) or obj is None
                or (declared and declared not in {obj.sha256, obj.sha256_archivio})):
            # Fonte di un altro fascicolo, tolta dall'inventario o con un'altra impronta: non è la revisione
            # corrente. Si salta lei sola, senza ricevuta; l'inventario si riallinea dopo il giro.
            self._superata(source)
            yield False
            return
        source.sha256 = obj.sha256 if valid_digest(obj.sha256) else ""
        usable = _ready_source_has_extracted_text(
            service, tenant_id=self.tenant, fascicolo_id=self.fascicolo,
            source=source, records=records)
        try:
            outcome = self.registry.prenota_lettura(self.tenant, self.fascicolo, obj, "indice_documentale")
        except FonteSuperata:
            self._superata(source)
            yield False
            return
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
        claim = outcome.prenotazione
        with self.registry.lettura_in_corso(claim):
            @contextmanager
            def guard():
                with self.registry.pubblicazione_lettura(self.registry.lettura_corrente()):
                    self.validate_current(obj)
                    yield
                    self.validate_current(obj)

            if claim.tentativi > TENTATIVI_INTERROTTI_MASSIMI:
                # Le letture precedenti di questa stessa revisione non si sono mai concluse (lettore caduto,
                # memoria esaurita, fonte sempre «cambiata», ma anche riavvii del servizio: una prenotazione
                # scaduta non dice quale dei due). La ricevuta è «errore» riprovabile, mai «non_leggibile»: la
                # riparazione notturna (via ``RILETTURA``) e «Riprova errori» la riprendono azzerando i tentativi.
                self._chiudi_con_guasto(source, obj, guard, Guasto(
                    CODICE_LETTORE_CADUTO, motivo_per_avvocato(CODICE_LETTORE_CADUTO),
                    f"{claim.tentativi - 1} letture interrotte senza esito"), claim)
                yield False
                return
            yielded = False
            try:
                with reading_publication(guard):
                    native_state = _state_for_source(source, records)
                    # Una ricevuta SQL negativa/ready incompleta non autorizza da sola
                    # una nuova lettura: occorre il bersaglio esplicito del recupero.
                    if not usable and native_state in {"error", "ready", "archived", "indexing"}:
                        if not claim.recupero_generazione:
                            self._failure(source, "testo_salvato_incompleto" if native_state == "ready"
                                          else "recupero_mirato_necessario")
                            self._receipt(source, obj, "errore")
                            yielded = True
                            yield False
                            return
                    if not usable and source.supported:
                        self._read_current(source, obj)
                    source.metadata["_controller_retry"] = bool(claim.recupero_generazione)
                    yielded = True
                    with riparazioni_del_giro() as riparazioni:
                        yield True
                    if riparazioni:
                        source.metadata["_riparazioni"] = list(riparazioni)
                    current = records  # aggiornati in-place dall'indicizzatore nativo
                    good = _ready_source_has_extracted_text(
                        service, tenant_id=self.tenant, fascicolo_id=self.fascicolo,
                        source=source, records=current)
                    if good:
                        self._receipt(source, obj, "letto")
                        self.giro.interrompi_serie()
                    else:
                        # La causa vera è quella registrata dall'indicizzatore per questa fonte.
                        causa = dict(source.metadata.get("_index_failure") or {})
                        self.giro.interrompi_serie()
                        self._failure(source, str(causa.get("error_code") or "source_processing_failed"))
                        self._receipt(source, obj, "errore" if source.supported else "non_leggibile",
                                      motivo=str(causa.get("message") or ""), causa=str(causa.get("causa") or ""))
            except FonteSuperata:
                # La sola fonte cambiata si salta, dentro e fuori da un evento del fascicolo: gli altri
                # documenti proseguono, l'inventario si riallinea e la lettura riprende (docs/REGISTRO_LETTURE.md).
                self._superata(source, claim)
                if not yielded:
                    yield False
            except PrenotazionePersa:
                # Prenotazione del fascicolo o della fonte non più nostra: si libera il proprio token. Dentro
                # un evento il giro è di un altro lavoratore e ci si ferma; in una richiesta diretta si salta.
                self.registry.rilascia_lettura(claim)
                if claim.evento is not None:
                    raise
                source.metadata["_controller_state"] = "indexing"
                if not yielded:
                    yield False
            except Exception as exc:
                guasto = registra_nel_log(exc, fascicolo=self.fascicolo, documento=obj.oggetto_id,
                                          lettore="indice_documentale", giro=self.giro)
                if guasto.sistema:
                    # Memoria esaurita ed errore di I/O si contano sul documento: alla quarta volta si chiude lui.
                    _rilascia_senza_contare(self.registry, claim, incolpevole=not conta_tentativo(exc))
                    errore = eccezione_del_giro(guasto, exc)
                    if errore is exc:
                        raise
                    raise errore
                self._chiudi_con_guasto(source, obj, guard, guasto, claim)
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

    def _receipt(self, source, obj, state, *, motivo="", causa="", guasto: Guasto | None = None):
        codice = guasto.codice if guasto else source.metadata.get("_controller_error", "")
        esito = {"stato": "ready" if state == "letto" else "error", "error_code": codice,
                 "motivo": (guasto.motivo if guasto else motivo) or codice}
        if guasto or causa:
            esito["causa"] = guasto.causa if guasto else causa
        if state == "letto" and source.metadata.get("_riparazioni"):
            # Letto da una copia di lettura riparata: strumento e impronte restano nella ricevuta (art. 20 CAD).
            esito["riparazione"] = {"esito": "riparato", **source.metadata["_riparazioni"][-1]}
        with publication():
            current = self.registry.oggetto(self.tenant, self.fascicolo, obj.tipo, obj.oggetto_id)
            self.registry.segna_letto(
                self.tenant, self.fascicolo, current, "indice_documentale", stato=state, esito=esito)
