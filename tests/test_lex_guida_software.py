"""Guida al software in chat (lex/http_guida_software.py): risposta immediata sul menu, mai la ricerca generica.

Collaudo in chat del 07/12/2026: «Verifica la connessione a SIGIT», «Apri il registro di cancelleria», «Dove trovo la
voce Scadenze e termini» arrivavano al limite di 60 secondi; «A cosa serve la voce di menu Comunicazioni?» mostrava
anagrafiche estranee.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from lex.http_guida_software import CATALOGO, guida_software_http_payload

RADICE = Path(__file__).resolve().parents[1]


def test_ogni_collegamento_del_catalogo_esiste_nel_menu_o_fra_le_pagine():
    app = (RADICE / "frontend" / "src" / "App.tsx").read_text(encoding="utf-8")
    shell = (RADICE / "web" / "blueprints" / "react_shell.py").read_text(encoding="utf-8")
    menu = set(re.findall(r"href: '([^']+)'", app))
    pagine = set(re.findall(r'\("(/[^"]*)", "src/', shell))
    for voce in CATALOGO:
        base = voce.href.split("?")[0].rstrip("/") or "/"
        assert voce.href in menu or base in {p.rstrip("/") or "/" for p in pagine} or voce.href == "/", voce.href


@pytest.mark.parametrize("domanda,titolo,href", [
    ("Verifica la connessione a SIGIT", "PTT (SIGIT)", "/sigit"),
    ("Verifica la connessione al PAT della giustizia amministrativa", "PAT (TAR)", "/pat"),
    ("Apri il registro di cancelleria", "PolisWeb e PST", "/polisWeb"),
    ("Apri l'archivio documenti", "Archivio dei documenti", "/editor-professionale"),
    ("Come esporto gli originali dei documenti?", "Archivio dei documenti", "/editor-professionale"),
    ("Dove trovo la PEC del tribunale di Milano?", "Uffici giudiziari", "/tribunali"),
])
def test_voce_di_menu_con_collegamento(domanda, titolo, href):
    p = guida_software_http_payload(domanda)
    assert p is not None and p["query_type"] == "guida_software"
    assert f"**{titolo}**" in p["answer"] and f"]({href})" in p["answer"]


def test_sezione_del_menu_con_tutte_le_sue_voci():
    p = guida_software_http_payload("A cosa serve la voce di menu Comunicazioni?")
    assert "**Comunicazioni**" in p["answer"]
    for href in ("/email/", "/email-ordinaria/", "/messaggi"):
        assert f"]({href})" in p["answer"]
    s = guida_software_http_payload("Dove trovo la voce Scadenze e termini e cosa contiene?")
    assert "](/scadenziario)" in s["answer"] and "](/scadenziario/calcola-termini)" in s["answer"]


def test_lex_non_prova_le_connessioni_ai_portali():
    p = guida_software_http_payload("Verifica la connessione a SIGIT")
    assert "non prova la connessione" in p["answer"] and "SPID, CIE o CNS" in p["answer"]


@pytest.mark.parametrize("domanda", ["Verifica la connessione al PAT", "Mostra lo stato della connessione al Formweb",
                                     "Verifica la connessione al PTT"])
def test_la_verifica_vera_della_connessione_non_e_sostituita_dalla_guida(domanda):
    """PAT e PTT hanno il controllo della pagina pubblica di accesso (lex/http_panoramica_pat_ptt): la guida al menu
    non deve rispondere al suo posto (unione con la 2.499.0, 18/12/2026)."""
    assert guida_software_http_payload(domanda) is None


@pytest.mark.parametrize("domanda", [
    "Dove trovo il termine per il ricorso al TAR?",
    "Entro quando devo proporre appello?",
    "Apri il fascicolo Rossi",
    "Cerca il fascicolo più recente dello studio",
    "Scrivimi la ricetta della carbonara",
    "Dove si trova la norma sulla responsabilità da cose in custodia?",
])
def test_le_altre_domande_non_sono_della_guida(domanda):
    assert guida_software_http_payload(domanda) is None


def test_messaggio_del_limite_di_tempo_senza_refuso():
    """«Il server» diventava «Il ambiente» nel filtro dei testi visibili (collaudo 07/12/2026)."""
    from lex.limite_tempo import MESSAGGIO_TEMPO

    assert "server" not in MESSAGGIO_TEMPO.lower() and "Il sistema è sotto carico" in MESSAGGIO_TEMPO
    guardia = (RADICE / "web" / "static" / "js" / "iusentra-visible-text-guard.js").read_text(encoding="utf-8")
    assert "\"L'ambiente\" : \"l'ambiente\"" in guardia and "ll'ambiente" in guardia


@pytest.mark.parametrize("domanda,fuori", [
    ("Scrivimi la ricetta della carbonara", True),
    ("Che tempo fa domani a Napoli?", True),
    ("Chi ha vinto il campionato di calcio?", True),
    ("Il ristorante mi ha servito una carbonara avariata e sono finito in ospedale: posso chiedere i danni?", False),
    ("Il tour operator ha cancellato la vacanza: ho diritto al rimborso?", False),
    ("Entro quando devo proporre appello?", False),
])
def test_domande_fuori_ambito_risposta_immediata(domanda, fuori):
    from lex.http_guida_software import fuori_ambito_http_payload

    p = fuori_ambito_http_payload(domanda)
    assert (p is not None) is fuori
    if p:
        assert p["query_type"] == "fuori_ambito" and p["sources"] == [] and "fuori dall'ambito" in p["answer"]
