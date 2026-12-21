"""Comandi di Lex in chat: i casi di confine di note, correzione dei documenti, norma dalla rubrica, giurisprudenza
per tema ed esportazione del dizionario della voce.

Ogni errore si dice all'avvocato con un messaggio chiaro e non modifica nulla; una conferma vale una sola volta e
solo per l'operazione proposta.
"""
from __future__ import annotations

import io
from types import SimpleNamespace

import pytest

from tests.test_lex_segretaria_documenti_note import (  # noqa: F401 - fixture e utilità condivise
    _archivio_finto,
    _conferma,
    _testo,
    _word,
    contesto_lex,
)

COMANDO = "Correggi nel documento id D1 del fascicolo id F1 il testo «dieci giorni» con «quindici giorni»"


# --- note dell'avvocato ----------------------------------------------------------------------------------------------

def test_conferma_di_un_altra_operazione_o_di_una_nota_gia_eliminata(contesto_lex):  # noqa: F811
    from lex.http_note_avvocato import note_avvocato_http_payload as lex
    from web.services import note_avvocato_runtime as note

    nonce = _conferma(lex("Aggiungi alle mie note “Depositare la memoria”")).rsplit(" ", 1)[1]
    assert "non è più valida" in _testo(lex(f"Conferma eliminazione nota {nonce}"))
    assert note.note_dell_utente() == []

    salvata = note.aggiungi_nota("Chiamare il cliente", origine="chat")
    eliminazione = _conferma(lex(f"Elimina la mia nota id {salvata.id}"))
    note.elimina_nota(salvata.id)
    assert "La nota non c’è più" in _testo(lex(eliminazione))
    assert "Indica il testo della nota" in _testo(lex("Aggiungi alle mie note “   ”"))


@pytest.mark.parametrize("errore, atteso", [
    (PermissionError("no"), "non consente questa operazione sulle note"),
    (ValueError("Nota troppo lunga."), "Nota troppo lunga."),
    (RuntimeError("archivio giù"), "Le note non sono disponibili in questa richiesta"),
])
def test_guasti_dell_archivio_delle_note_si_dicono(contesto_lex, monkeypatch, errore, atteso):  # noqa: F811
    from lex.http_note_avvocato import note_avvocato_http_payload as lex
    from web.services import note_avvocato_runtime as note

    def guasto(**_):
        raise errore

    monkeypatch.setattr(note, "note_dell_utente", guasto)
    assert atteso in _testo(lex("Mostra le mie note"))


# --- correzione dei documenti caricati -------------------------------------------------------------------------------

def _documento(nome="Diffida.docx"):
    return SimpleNamespace(id="D1", nome=nome, firmato_digitalmente=False, eliminato_il="")


def test_correzione_dentro_una_tabella_e_su_piu_tratti(contesto_lex, monkeypatch):  # noqa: F811
    from docx import Document

    from lex.http_correggi_documento import correggi_documento_http_payload as lex

    word = Document()
    word.add_paragraph("Premessa.")
    paragrafo = word.add_paragraph()
    paragrafo.add_run("Termine di dieci ")
    paragrafo.add_run("giorni dalla notifica.")
    word.add_table(rows=1, cols=1).cell(0, 0).text = "Tabella: venti giorni."
    uscita = io.BytesIO()
    word.save(uscita)
    salvati, contenuto = _archivio_finto(monkeypatch, _documento(), uscita.getvalue())

    assert "Correzione salvata" in _testo(lex(_conferma(lex(COMANDO))))
    contenuto["dati"] = salvati[-1][2]["contenuto"]
    testo = [p.text for p in Document(io.BytesIO(contenuto["dati"])).paragraphs]
    assert testo[1] == "Termine di quindici giorni dalla notifica."
    comando_tabella = "Correggi nel documento id D1 del fascicolo id F1 il testo «venti giorni» con «trenta giorni»"
    assert "Correzione salvata" in _testo(lex(_conferma(lex(comando_tabella))))
    finale = Document(io.BytesIO(salvati[-1][2]["contenuto"]))
    assert finale.tables[0].cell(0, 0).text == "Tabella: trenta giorni."


def test_testo_modificabile_per_formato():
    from lex.http_correggi_documento import testo_modificabile

    assert testo_modificabile("\ufeffNota del cliente.".encode("utf-8"), "nota.txt") == "Nota del cliente."
    assert testo_modificabile(_word("Uno.", "Due."), "atto.docx") == "Uno.\nDue."
    assert testo_modificabile(b"%PDF", "atto.pdf") is None


def test_correzione_rifiutata_nei_casi_non_certi(contesto_lex, monkeypatch):  # noqa: F811
    from lex import http_correggi_documento as modulo
    from lex.http_correggi_documento import correggi_documento_http_payload as lex

    salvati, contenuto = _archivio_finto(monkeypatch, _documento("nota.txt"), "dieci giorni e dieci giorni.".encode())
    assert "compaia una sola volta" in _testo(lex(COMANDO))
    assert "coincide con quello da sostituire" in _testo(
        lex("Correggi nel documento id D1 del fascicolo id F1 il testo «dieci giorni» con «dieci giorni»"))
    assert "Indica un solo documento" in _testo(
        lex("Correggi nel documento id D9 del fascicolo id F1 il testo «dieci giorni» con «venti giorni»"))
    contenuto["dati"] = b""
    assert "Non riesco a leggere il file" in _testo(lex(COMANDO))
    contenuto["dati"] = b"FIRMA dieci giorni"
    assert "firmato digitalmente" in _testo(lex(COMANDO))
    monkeypatch.setattr(modulo, "fascicoli_per_riferimento", lambda manager, riferimento, fid: [])
    assert "Indichi un solo fascicolo" in _testo(lex(COMANDO))
    assert salvati == []


def test_conferma_di_un_altro_utente_o_su_documento_sparito(contesto_lex, monkeypatch):  # noqa: F811
    from lex.http_correggi_documento import correggi_documento_http_payload as lex

    salvati, _contenuto = _archivio_finto(monkeypatch, _documento("nota.txt"), "Termine di dieci giorni.".encode())
    conferma = _conferma(lex(COMANDO))
    avvocato = contesto_lex.g.utente_corrente
    contesto_lex.g.utente_corrente = SimpleNamespace(id="altro", username="altro", ha_permesso=avvocato.ha_permesso)
    assert "non è più valida" in _testo(lex(conferma))
    contesto_lex.g.utente_corrente = avvocato

    conferma = _conferma(lex(COMANDO))
    monkeypatch.setattr("lex.http_documento_cliente._seleziona_documenti", lambda fascicoli, riferimento, **k: [])
    assert "non è più disponibile nel fascicolo" in _testo(lex(conferma))
    assert salvati == []


def test_guasto_durante_la_correzione_non_modifica_il_documento(contesto_lex, monkeypatch):  # noqa: F811
    from lex.http_correggi_documento import correggi_documento_http_payload as lex

    salvati, _contenuto = _archivio_finto(monkeypatch, _documento("nota.txt"), "Termine di dieci giorni.".encode())

    def guasto(fid, doc):
        raise RuntimeError("archivio non raggiungibile")

    monkeypatch.setattr("web.services.archivio_letture_runtime._bytes_documento", guasto)
    assert "Il documento non è stato modificato" in _testo(lex(COMANDO)) and salvati == []


# --- norma dalla rubrica ---------------------------------------------------------------------------------------------

def test_norma_dalla_rubrica_solo_con_un_unico_articolo_e_una_fonte(monkeypatch):
    from lex.harness import rubriche
    from lex.http_norma_per_rubrica import norma_per_rubrica_http_payload

    domanda = "Quali sono i limiti di velocità nel codice della strada?"
    monkeypatch.setattr(rubriche, "candidati", lambda question: [])
    assert norma_per_rubrica_http_payload(domanda) is None
    monkeypatch.setattr(rubriche, "candidati", lambda question: ["art142"])
    monkeypatch.setattr(rubriche, "rispondi_da_rubrica", lambda question, tipo: SimpleNamespace(testo="x", fonti=[]))
    assert norma_per_rubrica_http_payload(domanda) is None


# --- giurisprudenza per tema -----------------------------------------------------------------------------------------

def _scheda(ident, titolo):
    return {"id": ident, "titolo": titolo, "fonti": [{"tipo": "norma", "stato": "vigente", "chiave": "cc:2051",
                                                      "citazione": "art. 2051 c.c."}]}


def test_istituti_del_tema_prende_la_seconda_scheda_solo_se_vicina(monkeypatch):
    from lex.conoscenza import consultazione
    from lex.harness import wiki
    from lex.http_giurisprudenza_tema import istituti_del_tema

    monkeypatch.setattr(wiki, "cerca", lambda tema: None)
    assert istituti_del_tema("custodia") == []
    schede = [SimpleNamespace(id="a"), SimpleNamespace(id="b")]
    monkeypatch.setattr(wiki, "cerca", lambda tema: SimpleNamespace(schede=schede, punteggi=[0.9, 0.89]))
    monkeypatch.setattr(consultazione, "scheda_visibile", lambda ident: _scheda(ident, ident.upper()) if ident == "a" else None)
    assert [s["id"] for s in istituti_del_tema("custodia")] == ["a"]           # la seconda non è più visibile
    monkeypatch.setattr(wiki, "cerca", lambda tema: SimpleNamespace(schede=schede, punteggi=[0.5]))
    assert istituti_del_tema("custodia") == []


def test_ricerca_dal_vivo_quando_l_indice_non_ha_pronunce(monkeypatch):
    from lex import http_giurisprudenza_tema as modulo
    from lex.harness import giurisprudenza

    monkeypatch.setattr(modulo, "istituti_del_tema", lambda tema: [_scheda("custodia", "Responsabilità da cose in custodia")])
    monkeypatch.setattr(giurisprudenza, "per_norme", lambda chiavi, tema, limite: SimpleNamespace(pronunce=[]))
    pronuncia = SimpleNamespace(estremi="Cass. civ. n. 1/2026", link="/giurisprudenza/1", url="")
    monkeypatch.setattr(giurisprudenza, "sezione", lambda esito: "Pronunce trovate")
    monkeypatch.setattr(giurisprudenza, "dal_vivo_per_tema",
                        lambda chiave, tema, utente: SimpleNamespace(pronunce=[pronuncia]))
    domanda = "Giurisprudenza recente sul caso fortuito nella custodia"
    payload = modulo.giurisprudenza_tema_http_payload(domanda)
    assert payload is not None and payload["confidence_label"] == "media"
    assert {"title": "Cass. civ. n. 1/2026", "url": "/giurisprudenza/1"} in payload["sources"]

    def guasto(chiave, tema, utente):
        raise OSError("archivio non leggibile")

    monkeypatch.setattr(giurisprudenza, "dal_vivo_per_tema", guasto)
    payload = modulo.giurisprudenza_tema_http_payload(domanda)
    assert payload is not None and payload["confidence_label"] == "bassa"


def test_utente_corrente_dentro_e_fuori_da_una_richiesta():
    from flask import Flask, g

    from lex.http_giurisprudenza_tema import _utente_corrente

    assert _utente_corrente() == ""
    with Flask(__name__).test_request_context("/"):
        g.utente_corrente = SimpleNamespace(id="", username="avv")
        assert _utente_corrente() == "avv"


# --- dizionario della voce per il browser ----------------------------------------------------------------------------

def test_esportazione_del_dizionario_della_voce(monkeypatch, tmp_path, capsys):
    from lex.voce_giuridica import esporta

    monkeypatch.setattr(esporta, "allineato", lambda: True)
    assert esporta.main(["--check"]) == 0
    monkeypatch.setattr(esporta, "allineato", lambda: False)
    assert esporta.main(["--check"]) == 1
    assert "non è allineato" in capsys.readouterr().err
    destinazione = tmp_path / "dizionario-giuridico.js"
    monkeypatch.setattr(esporta, "DESTINAZIONE", destinazione)
    assert esporta.main([]) == 0
    assert destinazione.read_text(encoding="utf-8") == esporta.contenuto()


# --- rilascio delle schede di istituto e termine del ricorso di annullamento UE --------------------------------------

def test_scheda_ritirata_esclusa_e_rilascio_scritto(tmp_path):
    from lex.conoscenza import rilascio

    ritirata = {"id": "x", "ritirata": True, "fonti": [{"tipo": "norma", "stato": "vigente", "citazione": "art. 1 c.c."}]}
    motivi = rilascio.motivi_esclusione(ritirata, segnalazioni=[], stato=lambda s: {"stato": "aggiornata"})
    assert motivi == ["scheda ritirata: l'istituto non è più nel catalogo"]
    percorso = rilascio.scrivi({"schede": {}, "dicitura": rilascio.DICITURA}, tmp_path / "rilascio.json")
    assert percorso.read_text(encoding="utf-8").startswith('{\n "schede": {}')


def test_annullamento_ue_con_pubblicazione_e_notifica_e_scadenza_di_sabato(monkeypatch):
    from datetime import date

    from lex.harness.fattispecie import materia_unione_europea as ue

    a = SimpleNamespace(dubbi=[], termini=[], dati_mancanti=[])
    monkeypatch.setattr(ue, "data_evento", lambda f, schema: date(2026, 3, 2))
    ue._termine_annullamento(a, None, None)
    assert a.termini == [] and a.dubbi[0].startswith("La domanda indica sia la pubblicazione sia la notificazione")
    ue._fine_settimana(a, date(2026, 12, 19), "prorogata")
    assert a.dubbi[-1] == "Il sabato 19/12/2026 è un sabato o una domenica: prorogata"
