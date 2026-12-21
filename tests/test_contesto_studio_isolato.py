"""I lavori automatici aprono ogni studio con una memoria di richiesta (flask.g) nuova.

21/12/2026: dentro un job dello scheduler è già attivo un contesto applicativo e
`test_request_context` lo riusa; così `g._fascicoli_mirato` del primo studio
(studio di prova) restava al secondo studio, che non trovava più i propri fascicoli
(«Consegna economica delle sentenze non completata», 802 avvisi in 24 ore).
"""
from __future__ import annotations

import re
from pathlib import Path

from flask import Flask, g

RADICE = Path(__file__).resolve().parents[1]


def test_il_contesto_dello_studio_non_eredita_la_memoria_dello_studio_precedente():
    from web.services.proposte_storico_runtime import _contesto_studio

    app = Flask(__name__)
    visti: list[object] = []
    with app.app_context():
        for slug in ("studio-prova", "studio-reale"):
            with _contesto_studio(app, {}, slug):
                visti.append(getattr(g, "_fascicoli_mirato", None))
                g._fascicoli_mirato = f"archivio di {slug}"
    assert visti == [None, None]


def test_ogni_contesto_di_richiesta_dei_lavori_apre_un_contesto_applicativo_nuovo():
    scoperti = []
    for cartella in ("web/services", "pct"):
        for file in sorted((RADICE / cartella).rglob("*.py")):
            for numero, riga in enumerate(file.read_text(encoding="utf-8").splitlines(), start=1):
                if re.search(r"with\s+\w+\.test_request_context\(", riga) and "app_context()" not in riga:
                    scoperti.append(f"{file.relative_to(RADICE)}:{numero}")
    assert scoperti == []
