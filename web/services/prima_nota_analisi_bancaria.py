"""Analisi canonica di un estratto conto CSV per la Prima nota."""
from collections.abc import Callable
from typing import Any

from pct.prima_nota import MovimentoPrimaNota
from pct.riconciliazione_bancaria import parse_estratto_csv, proponi_abbinamenti


def analizza_estratto(
    contenuto: bytes, registro, *, movimento_visibile: Callable[[MovimentoPrimaNota], bool] | None = None,
) -> dict:
    try:
        testo = contenuto.decode("utf-8-sig")
    except UnicodeDecodeError:
        testo = contenuto.decode("latin-1", errors="replace")
    righe, avvisi = parse_estratto_csv(testo)
    if not righe:
        raise ValueError(" ".join(avvisi) or "Nessun movimento leggibile nel file.")
    movimenti = registro.registro()
    proposte = proponi_abbinamenti(righe, movimenti)
    movimenti_index = {m.id: m for m in movimenti}

    def _movimento_breve(mid: str) -> dict[str, Any]:
        m = movimenti_index.get(mid)
        return {
            "id": mid,
            "data": getattr(m, "data", ""),
            "importo": float(getattr(m, "importo", 0.0)),
            "causale": getattr(m, "causale", "") or getattr(m, "controparte", ""),
        } if m else {"id": mid}

    def _dati_abbinamento(proposta) -> dict:
        identificativi = [mid for mid in (proposta.movimento_id, *proposta.candidati) if mid]
        if movimento_visibile is not None and any(
            mid not in movimenti_index or not movimento_visibile(movimenti_index[mid]) for mid in identificativi
        ):
            return {"tipo": "verifica_necessaria", "movimento": None, "candidati": []}
        return {
            "tipo": proposta.tipo,
            "movimento": _movimento_breve(proposta.movimento_id) if proposta.movimento_id else None,
            "candidati": [_movimento_breve(mid) for mid in proposta.candidati],
        }

    payload = [
        {
            "riga": {
                "id": p.riga.id,
                "data": p.riga.data,
                "importo": p.riga.importo,
                "descrizione": p.riga.descrizione,
                "verso": p.riga.verso,
            },
            **_dati_abbinamento(p),
        }
        for p in proposte
    ]
    conteggi = {
        "abbinamenti": sum(1 for p in payload if p["tipo"] == "abbinamento"),
        "ambigui": sum(1 for p in payload if p["tipo"] == "ambiguo"),
        "nuovi": sum(1 for p in payload if p["tipo"] == "nuovo_movimento"),
    }
    return {"ok": True, "proposte": payload, "avvisi": avvisi, "conteggi": conteggi}
