"""24/12/2026: di notte un fascicolo concluso con la scheda Lettura non ancora pronta faceva fallire, ogni minuto,
la ripresa della coda letture di tutti gli studi. Quel fascicolo si rinvia al giro successivo, gli altri proseguono."""
from __future__ import annotations

from flask import Flask

from pct.registro_letture.controller_modello import PresidiNonDisponibili
from web.services import archivio_letture_runtime as runtime


class _Registro:
    def righe_fascicoli(self, tenant_id, lettore):
        return []

    def sintesi_studio(self, tenant_id):
        return [{"fascicolo_id": "NON-PRONTO", "stato": "DEFINITO"}, {"fascicolo_id": "PRONTO", "stato": "ARCHIVIATO"}]


def test_scheda_non_pronta_rinvia_solo_quel_fascicolo(monkeypatch):
    preparati = []

    def prepara(fascicolo_id):
        preparati.append(fascicolo_id)
        if fascicolo_id == "NON-PRONTO":
            raise PresidiNonDisponibili("La scheda Lettura è ancora da preparare.")
        return True

    monkeypatch.setattr(runtime, "ORE_RILETTURA", frozenset(range(24)))
    monkeypatch.setattr(runtime, "_prepara_lettura", prepara)
    app = Flask(__name__)

    assert runtime.aggiorna_esperienza_conclusi(app, _Registro(), "studio", {}) == 1
    assert preparati == ["NON-PRONTO", "PRONTO"]
