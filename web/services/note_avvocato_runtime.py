"""Le note personali dell'utente corrente: lettura e scrittura con i permessi della richiesta.

Le note sono un appunto di lavoro accanto all'Agenda: si leggono con «agenda.leggi» e si scrivono con
«agenda.scrivi», come gli appuntamenti e i promemoria. Ogni utente vede e modifica soltanto le proprie
(``pct/note_avvocato/archivio.py``).
"""
from __future__ import annotations

from typing import Any

from flask import g, has_request_context

from pct.note_avvocato import ArchivioNote, Nota, percorso_archivio

LETTURA, SCRITTURA = "agenda.leggi", "agenda.scrivi"


class NoteNonDisponibili(RuntimeError):
    """L'archivio dello studio non è raggiungibile in questa richiesta."""


def archivio_corrente(data_paths: dict[str, Any] | None = None) -> ArchivioNote | None:
    percorsi = data_paths if data_paths is not None else (dict(getattr(g, "data_paths", {}) or {}) if has_request_context() else {})
    percorso = percorso_archivio(percorsi)
    return ArchivioNote(percorso) if percorso else None


def _utente():
    return g.get("utente_corrente") if has_request_context() else None


def consentito(permesso: str) -> bool:
    controllo = getattr(_utente(), "ha_permesso", None)
    return bool(callable(controllo) and controllo(permesso))


def _contesto(permesso: str) -> tuple[ArchivioNote, str]:
    utente = _utente()
    if utente is None or not consentito(permesso):
        raise PermissionError("Il profilo attivo non consente questa operazione sulle note.")
    archivio = archivio_corrente()
    if archivio is None:
        raise NoteNonDisponibili("Archivio delle note non disponibile.")
    return archivio, str(utente.id)


def note_dell_utente(*, limite: int = 100, cerca: str = "") -> list[Nota]:
    archivio, utente_id = _contesto(LETTURA)
    return archivio.elenco(utente_id, limite=limite, cerca=cerca)


def nota_dell_utente(nota_id: str) -> Nota | None:
    archivio, utente_id = _contesto(LETTURA)
    return archivio.get(utente_id, nota_id)


def aggiungi_nota(testo: str, *, origine: str) -> Nota:
    archivio, utente_id = _contesto(SCRITTURA)
    return archivio.aggiungi(utente_id, testo, origine=origine)


def elimina_nota(nota_id: str) -> bool:
    archivio, utente_id = _contesto(SCRITTURA)
    return archivio.elimina(utente_id, nota_id)


def data_it(iso: str) -> str:
    """«2026-12-18T18:20:00+01:00» → «18/12/2026 18:20»."""
    testo = str(iso or "")
    return f"{testo[8:10]}/{testo[5:7]}/{testo[:4]} {testo[11:16]}".strip() if len(testo) >= 16 else testo


def voce(nota: Nota) -> dict[str, str]:
    return {"id": nota.id, "testo": nota.testo, "origine": nota.origine, "creataIl": data_it(nota.creata_il)}
