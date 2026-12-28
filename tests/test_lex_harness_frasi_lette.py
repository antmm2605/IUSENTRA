"""Il deposito delle frasi già lette resta sempre intero: due lavori insieme, o un lavoro fermato a metà, non devono rovinarlo."""

from __future__ import annotations

import numpy as np
import pytest

from scripts import addestra_decisione


@pytest.fixture()
def deposito(tmp_path, monkeypatch):
    percorso = tmp_path / "frasi.npz"
    monkeypatch.setenv("LEX_FRASI_LETTE", str(percorso))
    monkeypatch.setattr(addestra_decisione, "_leggi", lambda testi, _consegna: np.eye(4, dtype=np.float32)[: len(testi)])
    addestra_decisione.leggi(["prima frase"])
    return percorso


def test_scrittura_interrotta_non_rovina_il_deposito(deposito, monkeypatch):
    def a_meta(percorso, **_dati):
        with open(percorso, "wb") as file:
            file.write(b"PK\x03\x04 scritto a meta")
        raise OSError("disco pieno")

    monkeypatch.setattr(addestra_decisione.np, "savez", a_meta)
    with pytest.raises(OSError):
        addestra_decisione.leggi(["seconda frase"])
    with np.load(deposito) as dati:
        assert dati["testi"].tolist() == ["prima frase"]
    assert [f.name for f in deposito.parent.iterdir()] == [deposito.name]


def test_le_frasi_nuove_si_aggiungono(deposito):
    addestra_decisione.leggi(["seconda frase"])
    with np.load(deposito) as dati:
        assert dati["testi"].tolist() == ["prima frase", "seconda frase"]


def test_una_frase_guasta_nel_deposito_si_rilegge(deposito):
    """Il 28/12/2026 un solo vettore rovinato fra duecentomila ha azzerato un addestramento intero."""
    with np.load(deposito) as dati:
        testi, vettori = dati["testi"], dati["vettori"].copy()
    vettori[0, 1:] = np.nan
    np.savez(deposito, testi=testi, vettori=vettori)
    assert np.isfinite(addestra_decisione.leggi(["prima frase"])).all()
    with np.load(deposito) as dati:
        assert np.isfinite(dati["vettori"]).all()


def test_un_modello_che_non_riconosce_le_sue_frasi_non_sostituisce_quello_buono():
    with pytest.raises(SystemExit):
        addestra_decisione.controlla(np.array([[np.nan, 1.0]]), np.array([0]))
    with pytest.raises(SystemExit):
        addestra_decisione.controlla(np.array([[0.1, 1.0], [0.2, 1.0]]), np.array([0, 0]))
    assert addestra_decisione.controlla(np.array([[1.0, 0.1], [0.2, 1.0]]), np.array([0, 1])) == 1.0
