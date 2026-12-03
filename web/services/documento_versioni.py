"""Lettura verificata dei file attuali e storici di un documento."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

_SHA256 = re.compile(r"[a-f0-9]{64}")


def _path_archiviato(gestore: Any, relativo: str) -> Path | None:
    if not relativo:
        return None
    root = Path(gestore.documents_dir).resolve()
    file = (root / Path(relativo.replace(chr(92), "/"))).resolve()
    return file if file.is_relative_to(root) and file.is_file() else None


def versioni_documento(gestore: Any, fascicolo_id: str, documento: Any) -> list[dict]:
    attuale = {
        "numero": "attuale", "nome": documento.nome_originale or documento.nome,
        "impronta": documento.hash_sha256, "dimensione": documento.dimensione_bytes,
        "data": documento.data_caricamento, "operatore": documento.caricato_da, "percorso": documento.percorso,
    }
    storico = [{
        "numero": str(numero), "nome": v.metadati.get("nome_originale") or v.metadati.get("nome") or "",
        "impronta": v.hash_sha256, "dimensione": v.dimensione_bytes, "data": v.sostituito_il,
        "operatore": v.sostituito_da, "percorso": v.percorso,
    } for numero, v in enumerate(documento.versioni or [], 1)]

    base = f"/fascicoli/{quote(str(fascicolo_id), safe='')}/documenti/{quote(str(documento.id), safe='')}/versioni"
    for riga in [attuale, *storico]:
        relativo = riga.pop("percorso")
        impronta = str(riga["impronta"] or "").casefold()
        riga["nome"] = riga["nome"] or Path(str(relativo or "").replace(chr(92), "/")).name or documento.nome
        disponibile = _SHA256.fullmatch(impronta) and _path_archiviato(gestore, relativo)
        riga["href"] = f"{base}/{riga['numero']}/scarica?{urlencode({'impronta': impronta})}" if disponibile else ""
    return [attuale, *reversed(storico)]


def leggi_versione_documento(
    gestore: Any, documento: Any, numero: str, impronta_attesa: str, decifra, *, limite_bytes: int | None = None,
) -> tuple[str, bytes]:
    if numero == "attuale":
        relativo = documento.percorso
        impronta = str(documento.hash_sha256 or "").casefold()
        contenuto_atteso = str(documento.hash_contenuto_sha256 or "").casefold()
        nome = documento.nome_originale or documento.nome
    else:
        storico = documento.versioni or []
        if not re.fullmatch(r"[1-9]\d{0,7}", numero) or int(numero) > len(storico):
            raise LookupError("Versione non trovata.")
        voce = storico[int(numero) - 1]
        relativo = voce.percorso
        impronta = str(voce.hash_sha256 or "").casefold()
        contenuto_atteso = str(voce.metadati.get("hash_contenuto_sha256") or "").casefold()
        nome = voce.metadati.get("nome_originale") or voce.metadati.get("nome") or ""
    if not _SHA256.fullmatch(impronta_attesa) or impronta != impronta_attesa:
        raise ValueError("Il riferimento alla versione è cambiato. Riapri lo storico.")
    percorso = _path_archiviato(gestore, relativo)
    if percorso is None:
        raise FileNotFoundError("Il file di questa versione non è disponibile nello storico.")
    if limite_bytes is not None and percorso.stat().st_size > limite_bytes:
        raise ValueError("Il file supera il limite del lettore interattivo di IUSENTRA.")
    archiviato = percorso.read_bytes()
    if limite_bytes is not None and len(archiviato) > limite_bytes:
        raise ValueError("Il file supera il limite del lettore interattivo di IUSENTRA.")
    dati = decifra(archiviato)
    sha_file = hashlib.sha256(archiviato).hexdigest()
    sha_contenuto = hashlib.sha256(dati).hexdigest()
    if impronta not in {sha_file, sha_contenuto} or contenuto_atteso not in {"", impronta, sha_contenuto}:
        raise ValueError("Il file non coincide con l’impronta registrata per la versione.")
    nome = Path(str(nome or percorso.name).replace(chr(92), "/")).name
    return nome, dati
