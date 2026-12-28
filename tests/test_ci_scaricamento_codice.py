"""Lo scaricamento del codice nei controlli online non può restare muto senza limite.

28/12/2026: su sedici macchine una sola è rimasta ferma quindici minuti in ``git fetch``
senza ricevere un byte; il controllo è stato annullato e la pubblicazione della 2.504.1
bloccata, con tutti i test verdi. Con il limite di git sulla velocità minima il
collegamento muto si chiude e ``actions/checkout`` riprova da solo.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

FLUSSI = Path(__file__).resolve().parents[1] / ".github" / "workflows"
PUBBLICAZIONE = (
    "ci.yml",
    "ci-required-gates.yml",
    "ci_quality_overlay.yml",
    "codeql.yml",
    "frontend-ci.yml",
    "security-supply-chain.yml",
    "deploy-hetzner.yml",
)


@pytest.mark.parametrize("nome", PUBBLICAZIONE)
def test_lo_scaricamento_muto_si_chiude_e_riprova(nome: str) -> None:
    ambiente = yaml.safe_load((FLUSSI / nome).read_text(encoding="utf-8"))["env"]
    assert int(ambiente["GIT_HTTP_LOW_SPEED_LIMIT"]) >= 1000
    # Tre tentativi di actions/checkout devono stare nel limite più breve dei lavori.
    assert 30 <= int(ambiente["GIT_HTTP_LOW_SPEED_TIME"]) <= 120
