"""Bridge React della prima nota di studio (registro cronologico di cassa)."""

from __future__ import annotations

from datetime import date
from typing import Any, Callable

from pct.prima_nota import CATEGORIE, METODI, riepiloga_movimenti

_CATEGORIA_LABEL = {
    "onorari": "Onorari",
    "anticipazioni_rimborsate": "Anticipazioni rimborsate (art. 15)",
    "altri_incassi": "Altri incassi",
    "anticipazioni_clienti": "Anticipazioni per clienti (art. 15)",
    "spese_studio": "Spese di studio",
    "compensi_terzi": "Compensi a terzi",
    "imposte_contributi": "Imposte e contributi",
    "contributi_previdenziali": "Contributi Cassa Forense",
    "altri_pagamenti": "Altri pagamenti",
}


def _text(value: Any, fallback: str = "") -> str:
    cleaned = " ".join(str(value or "").split()).strip()
    return cleaned or fallback


def _money(value: float) -> str:
    intero, decimali = f"{float(value or 0.0):,.2f}".split(".")
    return f"€ {intero.replace(',', '.')},{decimali}"


def _movimento_payload(m: Any) -> dict[str, Any]:
    return {
        "id": m.id,
        "data": m.data,
        "tipo": m.tipo,
        "importo": float(m.importo),
        "importoLabel": _money(m.importo),
        "categoria": m.categoria,
        "categoriaLabel": _CATEGORIA_LABEL.get(m.categoria, m.categoria),
        "controparte": m.controparte,
        "causale": m.causale,
        "metodo": m.metodo,
        "documento": m.documento_riferimento,
        "fascicoloId": m.fascicolo_id,
        "parcellaId": m.parcella_id,
        "note": m.note,
        "stornoDi": m.storno_di,
        "riconciliatoIl": m.riconciliato_il,
        "rigaEstrattoId": m.riga_estratto_id,
        "stornabile": not str(m.note or "").casefold().startswith("storno di"),
        "actions": {"storna": f"/prima-nota/{m.id}/storna"},
    }


def opzioni_prima_nota() -> dict[str, list[dict[str, str]]]:
    return {
        "categorieIncasso": [
            {"value": c, "label": _CATEGORIA_LABEL.get(c, c)} for c in CATEGORIE["INCASSO"]
        ],
        "categoriePagamento": [
            {"value": c, "label": _CATEGORIA_LABEL.get(c, c)} for c in CATEGORIE["PAGAMENTO"]
        ],
        "metodi": [{"value": m, "label": m.capitalize()} for m in METODI],
    }


def _riepilogo_payload(saldi: dict[str, Any]) -> dict[str, Any]:
    return {
        "incassi": saldi["incassi"],
        "incassiLabel": _money(saldi["incassi"]),
        "pagamenti": saldi["pagamenti"],
        "pagamentiLabel": _money(saldi["pagamenti"]),
        "saldo": saldi["saldo"],
        "saldoLabel": _money(saldi["saldo"]),
        "movimenti": saldi["movimenti"],
        "perCategoria": [
            {
                "categoria": categoria,
                "label": _CATEGORIA_LABEL.get(categoria, categoria),
                "importo": importo,
                "importoLabel": _money(importo),
            }
            for categoria, importo in sorted(saldi["per_categoria"].items(), key=lambda kv: -kv[1])
        ],
    }


def build_react_prima_nota_payload(
    *,
    get_prima_nota: Callable[[], Any],
    query: dict[str, Any] | None = None,
) -> dict[str, Any]:
    params = query or {}
    dal = _text(params.get("dal"))
    al = _text(params.get("al"))
    tipo = _text(params.get("tipo"))
    registro = get_prima_nota()
    filtri_aggiuntivi: dict[str, Any] = {
        campo: _text(params.get(campo)) for campo in ("categoria", "metodo") if _text(params.get(campo))
    }
    if params.get("da_riconciliare") == "1":
        filtri_aggiuntivi["da_riconciliare"] = True
    movimenti = registro.registro(dal=dal, al=al, tipo=tipo, **filtri_aggiuntivi)
    saldi = registro.saldi(dal=dal, al=al)
    linked = frozenset()
    repository = getattr(registro, '_repository', None)
    if repository is not None:
        from pct.parcella_incassi_repository import verified_installment_keys
        linked = verified_installment_keys(repository.db, repository.tenant,
            {movement.id: movement.to_dict() for movement in movimenti})
    return {
        "source": "repository_reali",
        "writeProtocol": registro.write_protocol,
        "generatedAt": date.today().isoformat(),
        "contracts": {"mock_fallback": False, "writes": "operational_routes", "route_owner": "react_shell"},
        "filters": {"dal": dal, "al": al, "tipo": tipo, **filtri_aggiuntivi},
        "summary": _riepilogo_payload(saldi),
        "filteredSummary": _riepilogo_payload(riepiloga_movimenti(movimenti)) if tipo or filtri_aggiuntivi else None,
        "movimenti": [{**_movimento_payload(m), "incassoCollegato": m.id in linked} for m in reversed(movimenti)],
        "options": opzioni_prima_nota(),
        "actions": {
            "registra": "/prima-nota/registra",
            "riconcilia": "/prima-nota/riconcilia-parcelle",
            "esporta": "/prima-nota/esporta.csv",
            "analizzaEstratto": "/prima-nota/riconciliazione/analizza",
            "confermaRiconciliazione": "/prima-nota/riconciliazione/conferma",
        },
        "nonRiconciliati": len(registro.non_riconciliati(dal=dal, al=al)),
        "avvertenza": (
            "La prima nota registra ed esporta i movimenti; il riepilogo dell'anno dà stime di supporto "
            "(reddito, imposta sostitutiva, IVA a debito). Dichiarazioni e versamenti restano al commercialista."
        ),
    }
