"""24/12/2026: il profilo dell'avvocato cambia impronta quando cambiano i permessi (nuova versione). Il calcolo in
sfondo, con la sessione salvata, salvava sotto il profilo nuovo e lasciava «superate» per sempre le voci del vecchio:
316 voci ricalcolate ogni 10 secondi e la catena sempre «in aggiornamento». Il profilo che non torna più si dimentica."""
from __future__ import annotations

import sqlite3

from flask import Flask, Response

from pct.pannelli_pronti.archivio import ArchivioPannelli
from web.services import pannelli_pronti_sfondo as sfondo
from web.services.pannelli_pronti_runtime import INTESTAZIONE, INTESTAZIONE_PROFILO


def test_dimentica_profilo_toglie_solo_voci_e_sessione_di_quel_profilo(tmp_path):
    archivio = ArchivioPannelli(tmp_path / "pannelli_pronti.db")
    for profilo in ("vecchio", "nuovo"):
        archivio.segna_tentativo(chiave_voce="k-" + profilo, fascicolo_id="F1", pannello="lettura", percorso="/p",
                                 profilo=profilo, impronta="x", motivo="prova")
    with sqlite3.connect(archivio.percorso) as conn:
        conn.executemany("INSERT INTO profili VALUES (?, '{}', '2026-12-24')", [("vecchio",), ("nuovo",)])

    assert archivio.dimentica_profilo("vecchio") == 1
    assert {v[3] for v in archivio.voci_del_fascicolo("F1")} == {"nuovo"}
    assert archivio.sessione("vecchio") is None and archivio.sessione("nuovo") == {}


class _Archivio:
    def __init__(self):
        self.dimenticati = []

    def sessione(self, profilo):
        return {"utente": profilo}

    def dimentica_profilo(self, profilo):
        self.dimenticati.append(profilo)
        return 1


def test_ricalcolo_con_profilo_diverso_dimentica_il_vecchio_e_salta_le_sue_voci():
    app = Flask(__name__)
    app.secret_key = "prova"
    chiamate = []

    @app.get("/p/<nome>")
    def pannello(nome):
        chiamate.append(nome)
        risposta = Response("{}", mimetype="application/json")
        risposta.headers[INTESTAZIONE] = "calcolato"
        risposta.headers[INTESTAZIONE_PROFILO] = "nuovo"
        return risposta

    archivio = _Archivio()
    voci = [sfondo.DaRicalcolare("F1", "lettura", "/p/a", "vecchio", "fonti cambiate"),
            sfondo.DaRicalcolare("F1", "quadro", "/p/b", "vecchio", "fonti cambiate"),
            sfondo.DaRicalcolare("F1", "lettura", "/p/c", "nuovo", "fonti cambiate")]

    esiti = sfondo.ricalcola(app, archivio, voci)

    assert archivio.dimenticati == ["vecchio"]
    assert chiamate == ["a", "c"]
    assert esiti["calcolati"] == 2
