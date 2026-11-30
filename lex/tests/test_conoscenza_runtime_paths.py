"""Il notturno usa la radice persistente dei container e conserva le priorità esplicite."""
from pathlib import Path

import pytest

from lex.conoscenza.notturno import cartella_runtime


@pytest.fixture
def ambiente_vuoto(monkeypatch):
    for nome in ("IUSENTRA_CONOSCENZA_DIR", "PCT_DATA_DIR", "PCT_DATA_ROOT"):
        monkeypatch.delenv(nome, raising=False)
    return monkeypatch


def test_radice_del_volume_docker(ambiente_vuoto, tmp_path):
    ambiente_vuoto.setenv("PCT_DATA_ROOT", str(tmp_path))
    assert cartella_runtime() == tmp_path / "conoscenza"


def test_cartella_specifica_precede_le_radici(ambiente_vuoto, tmp_path):
    ambiente_vuoto.setenv("PCT_DATA_ROOT", str(tmp_path / "root"))
    ambiente_vuoto.setenv("PCT_DATA_DIR", str(tmp_path / "legacy"))
    ambiente_vuoto.setenv("IUSENTRA_CONOSCENZA_DIR", str(tmp_path / "esplicita"))
    assert cartella_runtime() == tmp_path / "esplicita"


def test_radice_compatibile_esplicita_resta_prioritaria(ambiente_vuoto, tmp_path):
    ambiente_vuoto.setenv("PCT_DATA_ROOT", str(tmp_path / "root"))
    ambiente_vuoto.setenv("PCT_DATA_DIR", str(tmp_path / "legacy"))
    assert cartella_runtime() == tmp_path / "legacy" / "conoscenza"


def test_radice_vuota_non_nasconde_quella_del_container(ambiente_vuoto):
    ambiente_vuoto.setenv("PCT_DATA_DIR", "  ")
    ambiente_vuoto.setenv("PCT_DATA_ROOT", " /data ")
    assert cartella_runtime() == Path("/data/conoscenza")


def test_senza_configurazione_non_scrive_nel_codice(ambiente_vuoto):
    assert cartella_runtime() is None
