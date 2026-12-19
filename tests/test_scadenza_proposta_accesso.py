"""Accesso alle proposte di scadenza: stessi permessi, senza ricaricare l'archivio dei fascicoli.

Preparazione dell'8080 del 19/12/2026: lo Scadenziario impiegava 60-90 secondi perché il controllo di accesso
ricaricava tutti i fascicoli per ogni proposta. Base dei permessi: art. 32 GDPR, art. 2-quaterdecies
D.Lgs. 196/2003, art. 13 L. 247/2012.
"""
from __future__ import annotations

import time
from types import SimpleNamespace

import pytest
from flask import Flask, g

from pct.fascicoli import GestioneFascicoli, TipoFascicolo
from pct.storage import StudioDB

FASCICOLI = 320
PROPOSTE = 61


class _Condivisioni:
    def ids_clienti_accessibili(self, _uid):
        return ["C-CONDIVISO"]


def _utente(*permessi):
    return SimpleNamespace(id="u1", ha_permesso=lambda p: p in permessi)


def _proposta(fid=""):
    return SimpleNamespace(id="S-" + (fid or "libera"), id_fascicolo=fid)


@pytest.fixture
def studio(tmp_path, monkeypatch):
    """Studio SQL con 320 fascicoli e l'accesso vero di ``web.helpers.get_fascicoli`` contato."""
    import web.helpers as helpers

    db = StudioDB.get(str(tmp_path / "studio.db"))
    percorsi = dict(db_path=str(tmp_path / "fascicoli.json"), documents_dir=str(tmp_path / "docs"),
                    archive_dir=str(tmp_path / "arch"), studio_db=db)
    for cliente in ("C-CONDIVISO", "C-NON-CONDIVISO"):
        db.conn.execute("INSERT INTO clienti(id,tipo,cognome,nome,ragione_sociale,dati_json) VALUES (?,?,?,?,?,?)",
                        (cliente, "persona_fisica", "Rossi", "Mario", "", "{}"))
    db.conn.commit()
    gestore = GestioneFascicoli(**percorsi)
    ids = {}
    for numero in range(FASCICOLI):
        cliente = ("C-CONDIVISO", "C-NON-CONDIVISO", "")[numero % 3]
        ids.setdefault(cliente, []).append(gestore.nuovo(f"Pratica {numero}", TipoFascicolo.CIVILE, id_cliente=cliente).id)
    conteggi = {"completi": 0, "puntuali": 0, "letture_singole": 0}
    originale = GestioneFascicoli._carica_singolo

    def conta_singolo(self, ident):
        conteggi["letture_singole"] += 1
        return originale(self, ident)

    def get_fascicoli():
        # Come web/helpers.py: con «fascicoli_sql_puntuali» un gestore leggero tenuto in g per la richiesta,
        # altrimenti l'archivio completo ricaricato a ogni chiamata.
        if g.get("fascicoli_sql_puntuali", False):
            if g.get("_gestore_puntuale") is None:
                conteggi["puntuali"] += 1
                g._gestore_puntuale = GestioneFascicoli(**percorsi, carica_tutto=False)
            return g._gestore_puntuale
        conteggi["completi"] += 1
        return GestioneFascicoli(**percorsi)

    monkeypatch.setattr(GestioneFascicoli, "_carica_singolo", conta_singolo)
    monkeypatch.setattr(helpers, "get_fascicoli", get_fascicoli)
    app = Flask(__name__)
    app.extensions["core_runtime"] = {"get_condivisioni": lambda: _Condivisioni()}
    return SimpleNamespace(app=app, ids=ids, conteggi=conteggi, get_fascicoli=get_fascicoli)


def test_permessi_invariati_con_la_lettura_del_solo_fascicolo(studio):
    from web.services.scadenza_proposta_accesso import proposta_scadenza_visibile as visibile

    condiviso, altrui, libero = (studio.ids[k][0] for k in ("C-CONDIVISO", "C-NON-CONDIVISO", ""))
    with studio.app.test_request_context("/"):
        g.utente_corrente = _utente("scadenziario.leggi", "fascicoli.leggi")
        assert visibile(_proposta(condiviso)) is True
        assert visibile(_proposta(libero)) is True
        assert visibile(_proposta(altrui)) is False          # cliente non condiviso
        assert visibile(_proposta("INESISTENTE")) is False    # fascicolo che non c'è
        assert visibile(_proposta("")) is True                # proposta senza fascicolo
        assert not g.get("fascicoli_sql_puntuali", False)     # l'impostazione non resta accesa
    with studio.app.test_request_context("/"):
        g.utente_corrente = _utente("scadenziario.leggi")     # senza «fascicoli.leggi»
        assert visibile(_proposta(condiviso)) is False and visibile(_proposta("")) is True
    with studio.app.test_request_context("/"):
        g.utente_corrente = _utente("fascicoli.leggi", "clienti.leggi")   # senza «scadenziario.leggi»
        assert visibile(_proposta(condiviso)) is False and visibile(_proposta("")) is False
    with studio.app.test_request_context("/"):
        g.utente_corrente = _utente("scadenziario.leggi", "fascicoli.leggi", "clienti.leggi")
        assert visibile(_proposta(altrui)) is True            # chi legge tutta l'anagrafica vede tutto
        assert visibile(_proposta("INESISTENTE")) is False
    with studio.app.test_request_context("/"):
        assert visibile(_proposta("")) is False               # nessun utente
    assert studio.conteggi["completi"] == 0


def test_stesso_esito_del_controllo_con_archivio_completo(studio):
    from web.services.scadenza_proposta_accesso import proposta_scadenza_visibile as visibile

    tutti = [fid for gruppo in studio.ids.values() for fid in gruppo] + ["INESISTENTE", ""]
    with studio.app.test_request_context("/"):
        g.utente_corrente = _utente("scadenziario.leggi", "fascicoli.leggi")
        archivio = studio.get_fascicoli()
        attesi = {fid: visibile(_proposta(fid), lambda: archivio) for fid in tutti}
        assert {fid: visibile(_proposta(fid)) for fid in tutti} == attesi
        assert sum(attesi.values()) == len(studio.ids["C-CONDIVISO"]) + len(studio.ids[""]) + 1
        assert not any(attesi[fid] for fid in studio.ids["C-NON-CONDIVISO"])


def test_errore_di_lettura_nega_l_accesso(studio, monkeypatch):
    from web.services.scadenza_proposta_accesso import proposta_scadenza_visibile as visibile

    def rotto(self, _ident):
        raise RuntimeError("archivio non leggibile")

    monkeypatch.setattr(GestioneFascicoli, "get", rotto)
    with studio.app.test_request_context("/"):
        g.utente_corrente = _utente("scadenziario.leggi", "fascicoli.leggi", "clienti.leggi")
        assert visibile(_proposta(studio.ids[""][0])) is False


def test_sessantuno_proposte_non_ricaricano_l_archivio(studio):
    from web.services.scadenza_proposta_accesso import proposta_scadenza_visibile as visibile

    distinti = [fid for gruppo in studio.ids.values() for fid in gruppo[:7]][:20]
    proposte = [_proposta(distinti[n % len(distinti)]) for n in range(PROPOSTE)]
    with studio.app.test_request_context("/"):
        g.utente_corrente = _utente("scadenziario.leggi", "fascicoli.leggi")
        inizio = time.perf_counter()
        esiti = [visibile(p) for p in proposte]
        durata = time.perf_counter() - inizio
        assert True in esiti and False in esiti
    # Nessun caricamento completo, un solo gestore per richiesta, ogni fascicolo letto una volta sola.
    assert studio.conteggi == {"completi": 0, "puntuali": 1, "letture_singole": len(distinti)}
    assert durata < 1.0, f"controllo di accesso troppo lento: {durata:.2f} s"


def test_la_pagina_passa_l_archivio_gia_letto_e_i_comandi_di_lex_leggono_un_fascicolo():
    from pathlib import Path

    radice = Path(__file__).resolve().parents[1]
    vista = (radice / "web/blueprints/api_v1_react.py").read_text(encoding="utf-8")
    blocco = vista.split("def scadenziario_react_list", 1)[1].split("@api_v1_react.get", 1)[0]
    assert blocco.count("get_fascicoli()") == 1
    assert "proposta_scadenza_visibile(proposta, archivio_della_richiesta)" in blocco
    assert "visibilita_proposta = proposta_scadenza_visibile" not in blocco
    for nome in ("lex/http_proposte_scadenza.py", "lex/http_lavorazione_agenda.py"):
        assert "proposta_scadenza_visibile(scadenza, get_fascicoli)" not in (radice / nome).read_text(encoding="utf-8")
