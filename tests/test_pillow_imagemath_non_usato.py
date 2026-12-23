"""ImageMath di Pillow non si usa: la falla GHSA-rr9w-vmjp-9cg9 (CVE-2026-137940) non deve diventare raggiungibile.

Pillow 13.0.0 va in errore fatale con divisione o modulo di ImageMath su immagini di tipo I lette da un TIFF
costruito apposta. Finché non esce la versione corretta l'audit delle dipendenze esclude solo quella voce
(.github/workflows/security-supply-chain.yml): questo test garantisce che nessun modulo del software la usi.
"""

from __future__ import annotations

import re
from pathlib import Path

RADICE = Path(__file__).resolve().parents[1]
CARTELLE = ("audit", "core", "integrations", "legal_deposit", "legal_document_ingestion", "legal_intelligence",
            "legal_ocr", "legal_regex", "lex", "pct", "tools", "web")
USO = re.compile(r"\bImageMath\b")


def test_nessun_modulo_usa_imagemath():
    usi = []
    for cartella in CARTELLE:
        base = RADICE / cartella
        if not base.is_dir():
            continue
        for file in base.rglob("*.py"):
            if "node_modules" in file.parts or "dist" in file.parts:
                continue
            testo = file.read_text(encoding="utf-8", errors="replace")
            if USO.search(testo):
                usi.append(str(file.relative_to(RADICE)))
    assert usi == [], f"ImageMath di Pillow usato in {usi}: togliere l'esclusione dall'audit solo con Pillow corretto"
