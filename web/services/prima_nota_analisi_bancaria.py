"""Analisi canonica di un estratto conto CSV per la Prima nota."""
from typing import Any

from pct.riconciliazione_bancaria import parse_estratto_csv, proponi_abbinamenti


def analizza_estratto(contenuto: bytes, registro) -> dict:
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

    payload = [
        {
            "riga": {
                "id": p.riga.id,
                "data": p.riga.data,
                "importo": p.riga.importo,
                "descrizione": p.riga.descrizione,
                "verso": p.riga.verso,
            },
            "tipo": p.tipo,
            "movimento": _movimento_breve(p.movimento_id) if p.movimento_id else None,
            "candidati": [_movimento_breve(mid) for mid in p.candidati],
        }
        for p in proposte
    ]
    conteggi = {
        "abbinamenti": sum(1 for p in proposte if p.tipo == "abbinamento"),
        "ambigui": sum(1 for p in proposte if p.tipo == "ambiguo"),
        "nuovi": sum(1 for p in proposte if p.tipo == "nuovo_movimento"),
    }
    return {"ok": True, "proposte": payload, "avvisi": avvisi, "conteggi": conteggi}
