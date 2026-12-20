"""Che cosa fa il giro notturno per ciascun codice di guasto, e che cosa resta da fare alla persona.

Quattro vie, una per natura del guasto:

* ``RILETTURA``: il difetto è nel contenuto o è passeggero; il documento si rilegge e l'estrattore ripara da
  sé una copia di lettura (``strumenti``). Tentativi limitati, attesa crescente;
* ``CIFRATO``: il file conservato non corrisponde più a quello scritto; si prova a ricostruire l'originale
  identico, accettato solo se il sigillo AES-GCM lo conferma;
* ``CONFIGURAZIONE``: permessi, file assente, chiave dello studio mancante. Il software non può e non deve
  rimediare da solo: indica il percorso o la fonte e riparte quando la causa è rimossa;
* ``DEFINITIVO``: nessuno strumento può riuscire (password di apertura, file oltre il limite).

Base normativa: art. 20 CAD e art. 3 D.M. 44/2011 (l'originale non si modifica).
"""
from __future__ import annotations

RILETTURA, CIFRATO, CONFIGURAZIONE, DEFINITIVO = "rilettura", "cifrato", "configurazione", "definitivo"

_VIE = {
    "encrypted_document_damaged": CIFRATO, "stored_file_altered": CIFRATO, "encrypted_document": CIFRATO,
    "source_access_denied": CONFIGURAZIONE, "source_unavailable": CONFIGURAZIONE,
    "document_key_missing": CONFIGURAZIONE,
    "pdf_password_protected": DEFINITIVO, "file_too_large": DEFINITIVO, "unsupported_file_type": DEFINITIVO,
}

_AZIONI = {
    "pdf_password_protected": "Caricare nel fascicolo la versione del PDF senza password di apertura.",
    "file_too_large": "Il file supera il limite di lettura: dividerlo in più parti o caricarne una versione ridotta.",
    "unsupported_file_type": "Il formato non è fra quelli leggibili: caricare il documento in PDF.",
    "encrypted_document_damaged": "Ricaricare l'originale dal portale telematico, dalla PEC o dalla copia dello studio.",
    "stored_file_altered": "Verificare il file e ricaricare l'originale dal portale telematico, dalla PEC o dalla copia dello studio.",
    "encrypted_document": "Ricaricare l'originale dal portale telematico, dalla PEC o dalla copia dello studio.",
    "pdf_inspector_failed": "Ricaricare il PDF originale, o una nuova scansione leggibile.",
    "pdf_extraction_failed": "Ricaricare il PDF originale, o una nuova scansione leggibile.",
    "pdf_payload_unavailable": "Ricaricare il documento firmato originale (.p7m) o il PDF che contiene.",
    "image_unreadable": "Ricaricare l'immagine originale o una nuova scansione.",
    "image_ocr_failed": "Ricaricare una scansione più nitida del documento.",
    "image_ocr_empty": "Ricaricare una scansione più nitida del documento.",
}
AZIONE_GENERICA = "Aprire il documento per verificarlo e, se non si apre, ricaricare l'originale."


def via(codice: str) -> str:
    """La via di riparazione del codice; un codice sconosciuto si riprova con la rilettura (scelta prudente)."""
    return _VIE.get(str(codice or ""), RILETTURA)


def azione(codice: str) -> str:
    return _AZIONI.get(str(codice or ""), AZIONE_GENERICA)
