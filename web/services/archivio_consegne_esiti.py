"""Esiti dei destinatari SQL: un errore temporaneo non equivale a consegna."""
from __future__ import annotations

from collections.abc import Mapping

from pct.registro_letture.controller_modello import PresidiNonDisponibili


def consegna_verificata(rapporto, destinatario):
    if not isinstance(rapporto, Mapping):
        raise PresidiNonDisponibili(destinatario + ": esito della consegna non disponibile.")
    if rapporto.get("code") == "feature_disabled":
        return rapporto
    failure = next((rapporto.get(key) for key in ("errore", "error", "errori", "errors")
                    if rapporto.get(key)), None)
    if not failure and str(rapporto.get("status") or "") in {"error", "errore", "rinviato", "failed"}:
        failure = rapporto.get("motivo") or rapporto.get("status")
    if not failure and rapporto.get("ok") is False:
        failure = rapporto.get("code") or "non_completato"
    if failure:
        raise PresidiNonDisponibili(destinatario + ": " + str(failure)[:400])
    return rapporto
