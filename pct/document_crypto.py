"""Cifratura condivisa dei documenti conservati a riposo."""

from __future__ import annotations

import hashlib
import os


ENC_MAGIC = b"PCTENC\x01"


class ChiaveDocumentiMancante(ValueError):
    """Documento cifrato a riposo (``PCTENC``) ma ``PCT_DOC_KEY`` non impostata."""

    def __init__(self) -> None:
        super().__init__(
            "Documento cifrato: chiave dei documenti dello studio non configurata (PCT_DOC_KEY)."
        )


def doc_key() -> bytes | None:
    """Restituisce la chiave AES-256 derivata dalla configurazione del tenant."""
    raw = os.getenv("PCT_DOC_KEY", "")
    if not raw:
        return None
    return hashlib.sha256(raw.encode()).digest()


def gia_cifrato(data: bytes) -> bool:
    """Vero se ``data`` è già un documento cifrato con la chiave corrente (sigillo AES-GCM valido)."""
    if not data.startswith(ENC_MAGIC) or len(data) < len(ENC_MAGIC) + 12 + 16:
        return False
    key = doc_key()
    if not key:
        return False
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    payload = data[len(ENC_MAGIC):]
    try:
        AESGCM(key).decrypt(payload[:12], payload[12:], None)
    except InvalidTag:
        return False
    return True


def encrypt_doc(data: bytes) -> bytes:
    """Cifra i byte con AES-256-GCM; senza chiave mantiene il payload invariato.

    Un contenuto che è già un cifrato valido con la chiave dello studio (per esempio un documento scaricato
    dall'archivio e ricaricato) resta com'è. Coerenza delle impronte: ``hash_sha256`` del fascicolo è quella
    dei byte conservati (quelli restituiti qui), che il controllo notturno di integrità confronta con il file
    sul disco; l'impronta del **contenuto** (``hash_contenuto_sha256``) è quella dei byte in chiaro e va
    calcolata con :func:`impronta_contenuto`, non sui byte ricevuti, che in questo caso sono ancora cifrati.
    """
    key = doc_key()
    if not key:
        return data
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    if gia_cifrato(data):
        # Mai cifrare due volte: chi legge toglie un solo strato e vedrebbe ancora byte cifrati.
        return bytes(data)
    nonce = os.urandom(12)
    ciphertext = AESGCM(key).encrypt(nonce, data, None)
    return ENC_MAGIC + nonce + ciphertext


def decrypt_doc(data: bytes) -> bytes:
    """Decifra un documento IUSENTRA; i payload non cifrati restano invariati."""
    if not data.startswith(ENC_MAGIC):
        return data
    key = doc_key()
    if not key:
        raise ChiaveDocumentiMancante()
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    payload = data[len(ENC_MAGIC) :]
    if len(payload) < 13:
        raise ValueError("Documento cifrato non valido.")
    nonce, ciphertext = payload[:12], payload[12:]
    return AESGCM(key).decrypt(nonce, ciphertext, None)


def impronta_contenuto(data: bytes) -> str:
    """SHA-256 del contenuto in chiaro: se ``data`` è già un cifrato valido dello studio, del contenuto decifrato.

    È l'impronta da registrare come ``hash_contenuto_sha256``: per un documento ricaricato già cifrato, la
    SHA-256 dei byte ricevuti coinciderebbe con quella dei byte conservati e non con quella del contenuto.
    """
    if gia_cifrato(data):
        return hashlib.sha256(decrypt_doc(data)).hexdigest()
    return hashlib.sha256(data).hexdigest()
