"""Installazione degli indici del riconoscimento di Lex: controlli, impronta, versione, idempotenza (cartelle di prova)."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import numpy as np
import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "installa_indice_vicini.py"


@pytest.fixture
def installa():
    spec = importlib.util.spec_from_file_location("installa_indice_vicini", SCRIPT)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


@pytest.fixture
def sorgenti(tmp_path):
    vicini, schede, dati = tmp_path / "vicini", tmp_path / "schede", tmp_path / "data"
    for c in (vicini, schede, dati):
        c.mkdir()
    np.save(vicini / "vettori.npy", np.eye(3, dtype=np.float16))
    (vicini / "etichette.json").write_text(json.dumps({"regole": ["caparra_confirmatoria", "recesso_contratto", None], "lati": {}}))
    np.save(schede / "vettori.npy", np.eye(2, dtype=np.float16))
    (schede / "schede.json").write_text(json.dumps([{"id": "a"}, {"id": "b"}]))
    return vicini, schede, dati


def _lancia(installa, sorgenti, *altro):
    vicini, schede, dati = sorgenti
    return installa.main(["--dati", str(dati), "--vicini", str(vicini), "--schede", str(schede), *altro])


def test_installa_controlla_ed_e_idempotente(installa, sorgenti):
    vicini, _schede, dati = sorgenti
    dest = dati / "lex" / "indice_vicini"
    assert _lancia(installa, sorgenti, "--controlla") == 1 and not dest.exists()      # il controllo non copia
    assert _lancia(installa, sorgenti) == 0
    versione = json.loads((dest / "versione.json").read_text())
    assert versione["esempi"] == 3 and versione["senza_regola"] == 1 and versione["formato"] == installa.FORMATO
    assert versione["file"]["vettori.npy"] == installa.impronta(vicini / "vettori.npy")
    assert json.loads((dati / "lex" / "indice_schede" / "versione.json").read_text())["schede"] == 2
    prima = (dest / "versione.json").stat().st_mtime_ns
    assert _lancia(installa, sorgenti) == 0 and (dest / "versione.json").stat().st_mtime_ns == prima   # nulla da fare
    assert _lancia(installa, sorgenti, "--controlla") == 0
    assert not list((dati / "lex").glob("*.nuovo")) and not list((dati / "lex").glob("*.vecchio"))


def test_indice_rovinato_o_cambiato_si_reinstalla(installa, sorgenti):
    vicini, _schede, dati = sorgenti
    dest = dati / "lex" / "indice_vicini"
    assert _lancia(installa, sorgenti) == 0
    (dest / "etichette.json").write_text("rovinato")
    assert _lancia(installa, sorgenti, "--controlla") == 1
    assert _lancia(installa, sorgenti) == 0 and json.loads((dest / "etichette.json").read_text())["regole"][0] == "caparra_confirmatoria"
    vecchia = json.loads((dest / "versione.json").read_text())["impronta"]
    (vicini / "etichette.json").write_text(json.dumps({"regole": ["caparra_confirmatoria", "caparra_confirmatoria", None], "lati": {}}))
    assert _lancia(installa, sorgenti, "--controlla") == 1
    assert _lancia(installa, sorgenti) == 0 and json.loads((dest / "versione.json").read_text())["impronta"] != vecchia


def test_sorgente_non_valida_non_tocca_l_installato(installa, sorgenti):
    vicini, _schede, dati = sorgenti
    dest = dati / "lex" / "indice_vicini"
    assert _lancia(installa, sorgenti) == 0
    buona = (dest / "versione.json").read_text()
    (vicini / "etichette.json").write_text(json.dumps({"regole": ["caparra_confirmatoria"], "lati": {}}))   # 1 etichetta, 3 vettori
    assert _lancia(installa, sorgenti) == 1 and (dest / "versione.json").read_text() == buona
    (vicini / "etichette.json").write_text(json.dumps({"regole": ["regola_che_non_esiste"] * 3, "lati": {}}))
    assert _lancia(installa, sorgenti) == 1 and (dest / "versione.json").read_text() == buona
    (vicini / "vettori.npy").unlink()
    assert _lancia(installa, sorgenti) == 1 and (dest / "versione.json").read_text() == buona
    assert installa.main(["--dati", str(dati / "non_esiste")]) == 1


def test_lex_legge_l_indice_installato(installa, sorgenti, monkeypatch):
    from lex.harness import vicini as v

    _vicini, _schede, dati = sorgenti
    assert _lancia(installa, sorgenti) == 0
    monkeypatch.delenv("LEX_VICINI_INDICE", raising=False)
    monkeypatch.setattr(v, "CARTELLE_PREDEFINITE", (dati / "lex" / "indice_vicini",))
    assert v.attivo() and v.cartella_indice() == str(dati / "lex" / "indice_vicini")


def test_stato_dice_se_gli_indici_installati_sono_integri(installa, sorgenti, capsys):
    """--stato non usa la sorgente: prima dell'installazione segnala che la modalità S è spenta (uscita 1)."""
    _vicini, _schede, dati = sorgenti
    assert installa.main(["--dati", str(dati), "--stato"]) == 1
    assert "la modalità S di Lex è spenta" in capsys.readouterr().out
    assert _lancia(installa, sorgenti) == 0
    capsys.readouterr()
    assert installa.main(["--dati", str(dati), "--stato"]) == 0
    assert "indice «vicini»: integro" in capsys.readouterr().out
    # un file cambiato dopo l'installazione non corrisponde più alla versione dichiarata
    (dati / "lex" / "indice_vicini" / "etichette.json").write_text("{}")
    assert installa.main(["--dati", str(dati), "--stato"]) == 1


def test_lo_stato_di_lex_dichiara_l_indice_mancante(installa, sorgenti, monkeypatch):
    from lex.harness.stato_indici import stato_riconoscimento

    _vicini, _schede, dati = sorgenti
    monkeypatch.delenv("LEX_RICONOSCIMENTO", raising=False)
    monkeypatch.setenv("LEX_VICINI_INDICE", "")
    monkeypatch.setenv("LEX_WIKI_INDICE", "")
    senza = stato_riconoscimento()
    assert senza["pronto"] is False and senza["modalita_richiesta"] == "S" and senza["modalita_effettiva"] == "R"
    assert "Indice dei vicini non installato" in senza["messaggio"] and not senza["indice_vicini"]["presente"]
    assert _lancia(installa, sorgenti) == 0
    monkeypatch.setenv("LEX_VICINI_INDICE", str(dati / "lex" / "indice_vicini"))
    monkeypatch.setenv("LEX_WIKI_INDICE", str(dati / "lex" / "indice_schede"))
    con = stato_riconoscimento()
    assert con["pronto"] is True and con["modalita_effettiva"] == "S"
    assert con["indice_vicini"]["presente"] and con["indice_vicini"]["vettori"] == 3 and con["indice_vicini"]["impronta"]


def test_senza_git_l_installazione_prosegue_e_dichiara_il_commit(installa, sorgenti, monkeypatch):
    """Nel container git non c'è: il commit viene da IUSENTRA_COMMIT, altrimenti «sconosciuto»; l'indice si installa."""
    _vicini, _schede, dati = sorgenti

    def senza_git(*_a, **_k):
        raise FileNotFoundError("git")

    monkeypatch.setattr(installa.subprocess, "run", senza_git)
    monkeypatch.delenv("IUSENTRA_COMMIT", raising=False)
    assert installa.commit_del_codice() == "sconosciuto"
    monkeypatch.setenv("IUSENTRA_COMMIT", "abc1234")
    assert installa.commit_del_codice() == "abc1234"
    assert _lancia(installa, sorgenti) == 0
    versione = json.loads((dati / "lex" / "indice_vicini" / "versione.json").read_text(encoding="utf-8"))
    assert versione["codice"] == "abc1234"
    assert installa.main(["--dati", str(dati), "--stato"]) == 0
