"""Nomi della sezione Documenti, risolti nell'ordine originale del fascicolo."""
from collections import Counter
from pathlib import Path


def nomi_per_oggetto(fascicolo) -> dict[int, str]:
    from web.services.react_fascicoli_bridge import (
        _clean_document_filename,
        _document_name_with_signature_suffix,
        _professional_document_name,
    )

    counters = Counter()
    return {id(d): _document_name_with_signature_suffix(
        d, _professional_document_name(d, counters),
        _clean_document_filename(getattr(d, "nome", "")), getattr(d, "nome_originale", ""),
        getattr(d, "nome_portale", ""), getattr(d, "percorso", ""),
    ) or "Documento" for d in getattr(fascicolo, "documenti", []) or []}


def nomi_documenti(fascicolo) -> dict[str, str]:
    names = nomi_per_oggetto(fascicolo)
    return {str(d.id): names[id(d)] for d in getattr(fascicolo, "documenti", []) or []
            if getattr(d, "id", None) and not getattr(d, "eliminato_il", "")}


def nome_allegato(nome, documento):
    """Mantiene il formato del file quando la dicitura mostrata è priva di estensione."""
    originale = str(getattr(documento, "nome", "") or "")
    ext = Path(originale).suffix
    if not nome:
        return originale
    if ext.lower() in {".pdf", ".pdfa", ".p7m", ".eml", ".msg", ".xml", ".docx", ".zip"} and not nome.lower().endswith(
            (ext.lower(), ".p7m", ".sig", ".pkcs7")):
        return nome + ext
    return nome


def nomi_notifica(payload, fascicolo_id, carica):
    """Risolve gli ID nel fascicolo autorizzato anche per bozze precedenti alla rinomina."""
    from web.services.lex_colloquio_fonti import allowed, case_by_id

    rows = payload.get("documenti")
    if not fascicolo_id or not isinstance(rows, list) or not rows or not allowed("fascicoli.leggi"):
        return payload
    case = case_by_id(fascicolo_id)
    if not case:
        return payload
    docs = {str(d.id): d for d in case.documenti if not getattr(d, "eliminato_il", "")}
    names = nomi_documenti(case)
    updated = []
    for row in rows:
        key = carica(row) if isinstance(row, dict) else ""
        if key in names and key in docs:
            row = {**row, "nome_fascicolo": names[key], "nome_file": nome_allegato(names[key], docs[key])}
        updated.append(row)
    return {**payload, "documenti": updated}
