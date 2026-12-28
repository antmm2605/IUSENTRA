"""Il modello di decisione: percentuali, argomenti gemelli, seconda lettura del giudice (26/12/2026)."""
from __future__ import annotations

import math

import numpy as np
import pytest

from lex.harness import argomenti, decisione, giudice, vicini, voci_vicine
from lex.harness.fattispecie import REGOLE
from lex.harness.significato import strumento_indicato


@pytest.fixture(autouse=True)
def _pulito():
    vicini.azzera()
    decisione._ultime.clear()
    giudice.registra(None)
    yield
    giudice.registra(None)
    decisione._ultime.clear()


def _frase(monkeypatch, *regole):
    """La frase «vale» la media dei pesi di quegli argomenti: il modello la riconosce senza servizio di significato."""
    pesi, nomi, _ = decisione._modello()
    suoi = pesi[:, [nomi.index(r) for r in regole]]
    letture = (suoi / np.linalg.norm(suoi, axis=2, keepdims=True)).mean(axis=1)
    monkeypatch.setattr(vicini, "embed", lambda testi, timeout=0, priorita="", consegne=("",): letture[:len(consegne)])


def _incerta(monkeypatch):
    """Una frase a metà fra il volo e il treno: la prima lettura non basta."""
    _frase(monkeypatch, "cons_volo")
    altre = ("vz_bagaglio", "wb_concerto_annullato", "vs_viaggio_annullato", "vs_caduta_autobus", "vl_ferie", "vf_nonni",
             "vl_straordinario")
    quote = [("cons_volo", 0.40), ("vj_treno_ritardo", 0.30), *((r, 0.02) for r in altre)]
    monkeypatch.setattr(decisione, "probabilita", lambda letture: quote)


def test_il_modello_e_addestrato_sulle_frasi_di_oggi():
    """Aggiunta una voce, una domanda o un racconto, si rilancia ``scripts/addestra_decisione.py``."""
    with np.load(decisione.PESI, allow_pickle=False) as dati:
        assert str(dati["impronta"]) == decisione.impronta(voci_vicine.esempi())
        assert set(map(str, dati["regole"])) == {r for _, r in voci_vicine.esempi()}


def test_tre_letture_con_consegne_diverse_e_un_byte_per_numero():
    """La frase si legge tre volte e i punteggi si sommano: con 1.300 argomenti la voce giusta è fra le prime nove 98 volte
    su 100 (27/12/2026). Il file resta piccolo anche con migliaia di argomenti."""
    pesi, nomi, _ = decisione._modello()
    assert pesi.shape[:2] == (len(decisione.CONSEGNE), len(nomi)) and decisione.CONSEGNE[0] == vicini.PREFISSO
    with np.load(decisione.PESI, allow_pickle=False) as dati:
        assert dati["pesi"].dtype == np.int8
    una = decisione.probabilita(pesi[:, nomi.index("cons_volo")])
    assert una[0][0] == "cons_volo" and sum(q for _, q in una) == pytest.approx(1, abs=1e-4)


def test_ogni_voce_porta_le_storie_di_studio_piu_simili():
    """Il giudice legge, accanto al nome della voce, due storie dello stesso argomento e mai quelle di un altro."""
    storie = {}
    for testo, regola in voci_vicine.esempi():
        storie.setdefault(regola, set()).add(testo)
    voci = ["cons_volo", "trib_fermo_auto", "vl_ferie"]
    for regola, trovate in zip(voci, decisione.simili(decisione._modello()[0][0][0], voci), strict=True):
        assert len(trovate) == decisione.STORIE and set(trovate) <= storie[regola]


def test_ogni_argomento_del_modello_si_apre():
    """Una voce proposta deve arrivare alla sua risposta: ventitré avevano lo stesso nome di uno strumento."""
    chiuse = [r for r in decisione._modello()[1] if r not in decisione.FUORI and voci_vicine._scelta("Mi serve", r) is None]
    assert chiuse == []
    assert strumento_indicato("Mi serve (strumento: recesso dal contratto in generale)") == "vt_recesso"


def test_i_gemelli_esistono_e_stanno_in_un_solo_gruppo():
    righe = [r.split() for r in decisione.GEMELLI.read_text(encoding="utf-8").splitlines() if r.strip() and r[0] != "#"]
    tutti = [x for riga in righe for x in riga]
    assert len(tutti) == len(set(tutti)) and all(len(r) > 1 for r in righe)
    conosciuti = {r[0] for r in REGOLE} | {r for _, r in argomenti.racconti()} | set(decisione._modello()[1])
    assert set(tutti) <= conosciuti


def test_i_racconti_parlano_solo_di_argomenti_che_esistono():
    regole = {r[0] for r in REGOLE} | set(argomenti.schede())
    ignote = {r for _, r in voci_vicine.racconti() if r not in regole and r not in decisione.FUORI and not r.startswith("ist_")}
    assert ignote == set()


def test_gli_argomenti_gemelli_contano_insieme():
    esito = decisione.unisci([("vl_ferie", 0.4), ("lav_ferie", 0.35), ("vl_straordinario", 0.1)])
    assert esito.regola == "vl_ferie" and esito.certezza == pytest.approx(0.75)
    assert [r for r, _ in esito.altre] == ["vl_straordinario"]


def test_il_giudice_sposta_la_decisione():
    prime = [("vj_treno_ritardo", 0.30), ("cons_volo", 0.45), ("vz_bagaglio", 0.05)]
    assert decisione.unisci(prime).regola == "cons_volo"
    esito = decisione.unisci(prime, [-9.0, math.log(0.95), math.log(0.04), -9.0])
    assert esito.regola == "vj_treno_ritardo" and esito.certezza > 0.6 and esito.due_letture


def test_a_parita_di_lettura_vince_l_argomento_piu_comune():
    from lex.harness import argomenti

    nomi, partenza = decisione._modello()[1], decisione._partenza()
    precisi = {r for _, r in argomenti.racconti()}
    assert {bool(p < 0) for r, p in zip(nomi, partenza, strict=True) if r in precisi} == {True}
    assert {float(p) for r, p in zip(nomi, partenza, strict=True) if r not in precisi} == {0.0}


def test_conta_la_somiglianza_con_la_storia_piu_vicina():
    """Una frase uguale a una storia di studio dà a quell'argomento la somiglianza più alta (27/12/2026): su 539 frasi mai
    viste il primo posto giusto passa dall'87,6% all'89,4%."""
    storie, di_chi, _, riduzione = decisione._storie()
    regole = decisione._modello()[1]
    numero = int(di_chi[len(di_chi) // 2])
    storia = storie[(di_chi == numero).nonzero()[0][0]]
    frase = riduzione @ storia  # la frase che, ridotta, è proprio quella storia
    vicine = decisione._somiglianza(frase, len(regole))
    assert len(vicine) == len(regole) and int(vicine.argmax()) == numero and vicine[numero] == pytest.approx(1, abs=0.02)
    assert np.isfinite(vicine).all()  # chi non ha storie prende la media e non resta escluso


def test_le_parole_che_escludono_una_voce_la_tolgono_anche_al_modello():
    """«Si spaccia per me» non è spaccio: la voce esce dalle proposte e le altre non diventano per questo più certe."""
    quote = [("vr_spaccio", 0.40), ("vq_identita_rubata", 0.20), ("cons_volo", 0.01)]
    assert decisione._dentro_i_confini("Uno in rete si spaccia per me", quote) == quote[1:]
    assert decisione._dentro_i_confini("Mi hanno preso mentre spacciavo", quote) == quote


def test_tolta_la_voce_letta_con_certezza_lex_chiede_fra_le_altre():
    """Se la voce esclusa era quella che il modello leggeva, le altre salgono fin dove Lex chiede, mai fino a rispondere."""
    quote = [("vr_spaccio", 0.80), ("vq_identita_rubata", 0.04), ("cons_volo", 0.02)]
    restano = decisione._dentro_i_confini("Uno in rete si spaccia per me", quote)
    assert [r for r, _ in restano] == ["vq_identita_rubata", "cons_volo"]
    assert restano[0][1] == pytest.approx(decisione.CHIEDE) and restano[1][1] == pytest.approx(decisione.CHIEDE / 2)
    assert decisione.CHIEDE < decisione.UNA_LETTURA[1]
    vita = [("vr_spaccio", 0.80), (sorted(decisione.FUORI)[0], 0.15), ("cons_volo", 0.02)]
    assert decisione._dentro_i_confini("Uno in rete si spaccia per me", vita) == vita[1:]  # vita di ogni giorno: nessuna domanda


def test_nessuno_di_questi_abbassa_la_certezza():
    prime = [("cons_volo", 0.30), ("vz_bagaglio", 0.05)]
    convinto = decisione.unisci(prime, [-12.0, math.log(0.98), -5.0]).certezza
    assert decisione.unisci(prime, [math.log(0.98), -5.0, -9.0]).certezza < 0.6 < 0.95 < convinto


def test_certezza_alta_senza_chiedere_al_giudice(monkeypatch):
    _frase(monkeypatch, "trib_fermo_auto")
    giudice.registra(None, lambda testo, n: pytest.fail("non serve la seconda lettura"))
    esito = decisione.decidi("Mi hanno messo le ganasce alla macchina")
    assert esito.regola == "trib_fermo_auto" and esito.sicura and not esito.due_letture


def test_nel_dubbio_legge_anche_il_giudice_con_un_caso_per_voce(monkeypatch):
    _incerta(monkeypatch)
    chieste = []

    def misura(testo, n):
        chieste.append(testo)
        riga = next(r for r in testo.splitlines() if "treno in ritardo o cancellato" in r)
        return [0.0 if i == int(riga[0]) else -8.0 for i in range(n + 1)]

    giudice.registra(None, misura)
    esito = decisione.decidi("Ho perso la coincidenza")
    assert esito.regola == "vj_treno_ritardo" and esito.due_letture
    assert chieste[0].count("(per esempio: «") == decisione.CANDIDATI
    decisione.decidi("Ho perso la coincidenza")
    assert len(chieste) == 1  # nello stesso turno si decide una volta sola


@pytest.mark.parametrize("misura", [lambda t, n: None, lambda t, n: [0.0], lambda t, n: 1 / 0])
def test_giudice_muto_o_sbagliato_resta_la_prima_lettura(monkeypatch, misura):
    _incerta(monkeypatch)
    giudice.registra(None, misura)
    esito = decisione.decidi("Ho perso la coincidenza")
    assert esito is not None and not esito.due_letture


def test_servizio_spento_nessuna_decisione(monkeypatch):
    def spento(*_a, **_k):
        raise OSError("servizio spento")

    monkeypatch.setattr(vicini, "embed", spento)
    assert decisione.decidi("Posso mettere le piante sul pianerottolo?") is None


def test_vita_quotidiana_non_e_una_questione_di_diritto(monkeypatch):
    _frase(monkeypatch, "_vita")
    esito = decisione.decidi("Stasera cucino la pasta")
    assert not esito.di_diritto and esito.fuori > voci_vicine.FUORI_DAL_DIRITTO
    assert voci_vicine.vicine("Stasera cucino la pasta") == []


# ------------------------------------------------------------------ la seconda lettura sul motore della voce
def test_le_cifre_della_risposta_diventano_pesi():
    from web.services import lex_giudice_voci as g

    dati = {"logprobs": [{"top_logprobs": [{"token": "2", "logprob": -0.1}, {"token": " 0", "logprob": -3.0},
                                           {"token": "9", "logprob": -4.0}, {"token": "Il", "logprob": -5.0}]}]}
    assert g._cifre(dati, 3) == [-3.0, g.SCONOSCIUTA, -0.1, g.SCONOSCIUTA]
    assert g._cifre({"logprobs": [{"top_logprobs": [{"token": "Il", "logprob": -1.0}]}]}, 3) is None
    assert g._cifre({}, 3) is None


def test_si_usa_solo_un_modello_gia_sulla_scheda_grafica(monkeypatch):
    from web.services import lex_giudice_voci as g
    from web.services import lex_voce_motore as motori

    motore = motori.Motore("http://prova", {}, True)
    in_memoria = [{"name": "gemma3:4b", "size_vram": 5}, {"name": "iusentra-lex:9b", "size_vram": 0, "context_length": 8192}]
    monkeypatch.setattr(motori, "_in_memoria", lambda m: in_memoria)
    g._letto.clear()
    assert g._lettore(motore) is None
    in_memoria[1]["size_vram"] = 7
    g._letto.clear()
    assert g._lettore(motore) == ("iusentra-lex:9b", 8192)
    g._letto.clear()
