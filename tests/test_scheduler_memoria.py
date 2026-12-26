"""Memoria del pianificatore: restituita al sistema dopo i lavori (26/12/2026, 10,7 GB in 34 ore in produzione)."""
from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest

from pct import scheduler_memoria as memoria

MB = 1024 * 1024


@pytest.fixture()
def orologio(monkeypatch):
    stato = SimpleNamespace(ora=1000.0, usi=[], restituzioni=0)
    monkeypatch.setattr(memoria.time, "monotonic", lambda: stato.ora)
    monkeypatch.setattr(memoria, "memoria_propria", lambda: stato.usi.pop(0))

    def restituisci():
        stato.restituzioni += 1

    monkeypatch.setattr(memoria, "restituisci_al_sistema", restituisci)
    return stato


def _evento(job_id):
    return SimpleNamespace(job_id=job_id)


def test_dopo_un_lavoro_la_memoria_torna_al_sistema_e_il_registro_dice_quale(orologio, caplog):
    orologio.usi = [500 * MB, 1800 * MB, 700 * MB]  # avvio, prima e dopo la restituzione
    sorvegliante = memoria.SorveglianteMemoria()
    with caplog.at_level(logging.INFO, logger=memoria.logger.name):
        orologio.ora += 120
        sorvegliante.lavoro_finito(_evento("workspace_intelligence_snapshot"))
    assert orologio.restituzioni == 1
    assert "workspace_intelligence_snapshot" in caplog.text
    assert "1100 MB" in caplog.text  # restituiti


def test_lavori_ravvicinati_una_sola_restituzione_al_minuto(orologio, caplog):
    orologio.usi = [500 * MB, 900 * MB, 510 * MB]
    sorvegliante = memoria.SorveglianteMemoria()
    orologio.ora += 10
    sorvegliante.lavoro_finito(_evento("primo"))
    assert orologio.restituzioni == 0
    orologio.ora += 60
    with caplog.at_level(logging.INFO, logger=memoria.logger.name):
        sorvegliante.lavoro_finito(_evento("secondo"))
    assert orologio.restituzioni == 1
    assert "primo" in caplog.text and "secondo" in caplog.text


def test_il_battito_non_conta_come_lavoro(orologio):
    orologio.usi = [500 * MB]
    sorvegliante = memoria.SorveglianteMemoria()
    orologio.ora += 300
    sorvegliante.lavoro_finito(_evento("battito_scheduler"))
    assert orologio.restituzioni == 0


def test_variazioni_piccole_non_riempiono_il_registro(orologio, caplog):
    orologio.usi = [500 * MB, 505 * MB, 503 * MB]
    sorvegliante = memoria.SorveglianteMemoria()
    orologio.ora += 120
    with caplog.at_level(logging.INFO, logger=memoria.logger.name):
        sorvegliante.lavoro_finito(_evento("agenda_scadenziario_notifications"))
    assert orologio.restituzioni == 1
    assert not caplog.text


def test_un_errore_di_misura_non_ferma_i_lavori(monkeypatch):
    sorvegliante = memoria.SorveglianteMemoria()

    def rotto():
        raise OSError("proc assente")

    monkeypatch.setattr(memoria, "memoria_propria", rotto)
    monkeypatch.setattr(memoria.time, "monotonic", lambda: 1e9)
    sorvegliante.lavoro_finito(_evento("qualsiasi"))  # non solleva


def test_memoria_propria_somma_quella_in_uso_e_quella_nello_swap(tmp_path):
    stato = tmp_path / "status"
    stato.write_text("Name:\tpython\nVmRSS:\t  99999 kB\nRssAnon:\t    2048 kB\nVmSwap:\t    1024 kB\n", encoding="utf-8")
    assert memoria.memoria_propria(stato) == 3 * MB


def test_restituisci_al_sistema_funziona_davvero():
    memoria.restituisci_al_sistema()  # con glibc chiama malloc_trim; altrove non fa nulla
