"""Contratti interni del lavoro per fonte; nessun accesso a file o motori."""
from dataclasses import dataclass
from enum import Enum


class StatoPrenotazione(str, Enum):
    ACQUISITA = "acquisita"
    GIA_LETTO = "gia_letto"
    OCCUPATA = "occupata"
    NON_RICHIESTA = "non_richiesta"


class PrenotazionePersa(RuntimeError):
    """Il risultato non può più essere pubblicato da questo lavoratore."""


class ProprietaFonteLegacyNonRisolta(RuntimeError):
    """Identità storica ambigua: nessuna nuova lettura o adozione automatica."""

    codice = "proprieta_fonte_legacy_non_risolta"


class FonteSuperata(PrenotazionePersa):
    """La fonte letta non è più la revisione corrente."""


class LettureIncomplete(RuntimeError):
    """Le fonti hanno esiti negativi terminali: nessun successo complessivo."""


class PresidiNonDisponibili(RuntimeError):
    """Le letture restano valide; il consumer SQL deve riprendere con backoff."""


@dataclass(frozen=True)
class EventoLettura:
    tenant: str
    fascicolo: str
    worker: str
    generazione: int


@dataclass(frozen=True)
class Prenotazione:
    tenant: str
    fascicolo: str
    tipo: str
    oggetto_id: str
    impronta: str
    lettore: str
    token: str
    evento: EventoLettura | None = None
    recupero_generazione: int = 0
    # Quante volte questa revisione è stata prenotata senza un esito (compresa questa).
    tentativi: int = 0

    @property
    def chiave(self):
        return (self.tenant, self.fascicolo, self.tipo, self.oggetto_id,
                self.impronta, self.lettore)


@dataclass(frozen=True)
class EsitoPrenotazione:
    stato: StatoPrenotazione
    prenotazione: Prenotazione | None = None
