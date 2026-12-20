"""Identità degli esiti delle fonti, indipendente dal nome visualizzato."""
from __future__ import annotations
from typing import Any
from .sources import DocumentAISource


def source_error_key(value: dict[str, Any]) -> tuple[str, str, str, str]:
    return tuple(str(value.get(key) or "") for key in ("tenant_id", "fascicolo_id", "source_id", "sha256"))


def source_identity(source: DocumentAISource) -> dict[str, str]:
    return {"tenant_id": source.tenant_id, "fascicolo_id": source.fascicolo_id,
            "source_id": source.source_id, "sha256": source.sha256}


def source_error(source: DocumentAISource, exc: Exception) -> dict[str, Any]:
    """L'esito negativo di una fonte: codice e motivo dalla classificazione unica dei guasti."""
    from .guasti import classifica

    guasto = classifica(exc)
    return {**source_identity(source), "document_id": str(source.metadata.get("documento_id") or source.source_id),
            "filename": source.filename, "error_code": guasto.codice, "message": guasto.motivo}
