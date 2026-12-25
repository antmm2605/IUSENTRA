"""Gazzetta di riserva: l'archivio del server a volte risulta per poco in sola lettura (esecuzioni del 18-23/12/2026).

L'importazione riprova senza perdere nulla; se la sola lettura persiste fallisce con un messaggio chiaro che dice di
chi sono i file del database, così la causa si individua alla prima occorrenza.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

import pytest

from pct.gazzetta import riserva
from pct.gazzetta.archivio import ArchivioGazzetta

SOLA_LETTURA = sqlite3.OperationalError("attempt to write a readonly database")


def _dati():
    adesso = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    return {"acquisito_il": adesso, "fascicoli": [], "atti": [], "verifiche": ["SG"]}


@pytest.fixture
def attese(monkeypatch):
    fatte = []
    monkeypatch.setattr(riserva.time, "sleep", fatte.append)
    return fatte


def test_importazione_riprova_se_l_archivio_e_per_poco_in_sola_lettura(tmp_path, monkeypatch, attese):
    percorso = tmp_path / "gazzetta_ufficiale.sqlite"
    ArchivioGazzetta(percorso)
    originale, fallite = ArchivioGazzetta.registra_esito, []

    def una_volta_in_sola_lettura(self, *args, **kwargs):
        if not fallite:
            fallite.append(1)
            raise SOLA_LETTURA
        return originale(self, *args, **kwargs)

    monkeypatch.setattr(ArchivioGazzetta, "registra_esito", una_volta_in_sola_lettura)
    riserva.importa(percorso, _dati())
    assert attese == [15]
    assert ArchivioGazzetta(percorso).stato_serie()["SG"]["ultimo_esito_ok"]


def test_sola_lettura_persistente_fallisce_con_i_proprietari_dei_file(tmp_path, monkeypatch, attese, capsys):
    percorso = tmp_path / "gazzetta_ufficiale.sqlite"
    ArchivioGazzetta(percorso)

    def sempre_in_sola_lettura(self, *args, **kwargs):
        raise SOLA_LETTURA

    monkeypatch.setattr(ArchivioGazzetta, "registra_esito", sempre_in_sola_lettura)
    with pytest.raises(RuntimeError, match="in sola lettura") as errore:
        riserva.importa(percorso, _dati())
    assert attese == [15, 30, 45]
    assert "gazzetta_ufficiale.sqlite " in str(errore.value) and "processo" in str(errore.value)
    assert capsys.readouterr().err.count("nuovo tentativo fra") == 3


def test_altri_errori_del_database_non_si_ripetono(tmp_path, monkeypatch, attese):
    percorso = tmp_path / "gazzetta_ufficiale.sqlite"
    ArchivioGazzetta(percorso)

    def bloccato(self, *args, **kwargs):
        raise sqlite3.OperationalError("no such table: serie_stato")

    monkeypatch.setattr(ArchivioGazzetta, "registra_esito", bloccato)
    with pytest.raises(sqlite3.OperationalError, match="no such table"):
        riserva.importa(percorso, _dati())
    assert attese == []
