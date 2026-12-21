"""Schede di istituto nuove pubblicate senza toccare le altre (lex/conoscenza/deposito.aggiungi_nuove).

Una scheda già presente non si sovrascrive mai; solo un istituto del catalogo cambiato (in ``rigenerate``) ha una
nuova revisione, con lo storico e l'evento nel registro append-only.
"""
from __future__ import annotations

from lex.conoscenza import deposito


def _scheda(ident: str, impronta: str, **dipendenze: str) -> dict:
    return {"id": ident, "titolo": f"Istituto {ident}", "materia": "civile", "impronta": impronta * 64,
            "dipendenze": dipendenze or {"norma:cc:1453": "v1"}}


def test_aggiunta_e_rigenerazione_senza_sovrascrivere(tmp_path):
    percorsi = {"archivio": tmp_path / "schede.json", "registro": tmp_path / "registro.jsonl"}
    esito = deposito.aggiungi_nuove([_scheda("a", "1"), _scheda("b", "2")], ora="2026-12-21T10:00:00+01:00", **percorsi)
    assert esito == {"aggiunte": ["a", "b"], "aggiornate": []}
    # Già presenti e senza istituti cambiati: nulla si scrive.
    assert deposito.aggiungi_nuove([_scheda("a", "9")], ora="2026-12-21T11:00:00+01:00", **percorsi) == {"aggiunte": []}
    assert deposito.leggi_archivio(percorsi["archivio"])["schede"]["a"]["impronta"] == "1" * 64

    esito = deposito.aggiungi_nuove([], ora="2026-12-22T10:00:00+01:00", **percorsi,
                                    rigenerate=[_scheda("a", "3", **{"norma:cc:1453": "v2", "norma:cc:1454": "v1"}),
                                                _scheda("b", "2"), _scheda("z", "4")])
    assert esito == {"aggiunte": [], "aggiornate": ["a"]}
    scheda = deposito.leggi_archivio(percorsi["archivio"])["schede"]["a"]
    assert scheda["revisione"] == 2 and scheda["storia"][-1]["motivo"].startswith("istituto del catalogo cambiato")
    eventi = deposito.leggi_registro(percorsi["registro"])
    assert [e["operazione"] for e in eventi] == ["generazione", "generazione", "aggiornamento"]
    assert eventi[-1]["cambiate"] == ["norma:cc:1453"] and eventi[-1]["aggiunte"] == ["norma:cc:1454"]
    registro = deposito.log_md(eventi)
    assert "revision: 1 -> 2" in registro and "fonti_cambiate: norma:cc:1453" in registro


def test_data_illeggibile_e_rilascio_assente(tmp_path, monkeypatch):
    assert deposito._data_it("non una data") == "" and deposito._data_it(None) == ""
    monkeypatch.setattr(deposito, "RILASCIO", tmp_path / "manca.json")
    assert deposito.rilascio_dichiarato() == {}
    assert deposito.adesso().startswith("20")
