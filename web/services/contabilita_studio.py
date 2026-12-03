"""Letture contabili condivise dalla pagina Prima nota e da Lex."""
from __future__ import annotations

from typing import Any


def riepilogo_studio(core: dict[str, Any], anno: int, *, startup: bool = False,
                     periodicita: str = "trimestrale") -> dict[str, Any]:
    from pct.contabilita.registro_iva import registro_fatture_emesse
    from pct.contabilita.riepilogo import riepilogo_annuale

    regime = core["get_config_studio"]().config.fatturazione.regime_fiscale
    if regime not in {"RF01", "RF02", "RF19"}:
        raise RuntimeError("Configurazione del regime fiscale non disponibile.")
    esito = riepilogo_annuale(core["get_prima_nota"](), anno, regime=regime, startup=startup)
    if regime != "RF19":
        registro = registro_fatture_emesse(core["get_fatturazione"](), anno, periodicita=periodicita)
        esito["registro_iva"] = {k: registro[k] for k in (
            "liquidazioni", "proforma_escluse", "totale_imponibile", "totale_iva", "note",
        )}
        esito["registro_iva"]["fatture"] = len(registro["fatture"])
    return esito
