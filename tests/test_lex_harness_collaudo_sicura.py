"""Collaudo della modalità predefinita del riconoscimento (S) sui casi storici, con i vicini veri.

Serve l'indice dei vicini (LEX_VICINI_INDICE, per esempio ~/iusentra-controlli/lex/classificatore/vicini/completo) e il
servizio di embedding (Ollama con embeddinggemma su LEX_VICINI_URL): senza, i test si saltano (la modalità torna alle
sole regole, già collaudate da tests/test_lex_harness_collaudo.py).

In modalità S Lex può rispondere direttamente oppure chiedere fra 2-3 strumenti. Il collaudo segue l'avvocato: se Lex
chiede, si rimanda la domanda con lo strumento giusto (quello delle regole deterministiche, verificate 47/47 e 22/22) e
si valuta la risposta finale. Deve valere, per ogni caso: la risposta finale è corretta, lo strumento giusto è sempre
fra le scelte proposte, e nessuna risposta diretta usa uno strumento diverso da quello giusto.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from lex.harness import vicini
from lex.harness.http import payload_harness
from lex.harness.norme import ISTANTANEA
from tests.lex_collaudo.punteggio import carica, carica_casi, valuta, valuta_caso


def _vicini_veri() -> bool:
    if os.environ.get("LEX_RICONOSCIMENTO", "").strip().upper() not in ("", "S") or not vicini.attivo():
        return False
    try:
        vicini.embed(["prova"], timeout=20)
    except Exception:
        return False
    return True


pytestmark = pytest.mark.skipif(not ISTANTANEA.is_file() or not _vicini_veri(),
                                reason="indice dei vicini o servizio di embedding non disponibili")


def _certa(domanda: str) -> str:
    from lex.risposte_certe import risposta_certa

    esito = risposta_certa(domanda)
    if esito is None:
        return ""
    fonti = "\n".join(f"- {f['title']}: {f['url']}" for f in esito.fonti)
    return esito.testo + (f"\n\nFonti:\n{fonti}" if fonti else "")


def _con_le_regole(domanda: str):
    """La risposta di riferimento: sole regole (LEX_VICINI_INDICE vuota spegne i vicini)."""
    prima = os.environ.get("LEX_VICINI_INDICE")
    os.environ["LEX_VICINI_INDICE"] = ""
    try:
        return payload_harness(domanda, risposta_certa=_certa)
    finally:
        if prima is None:
            os.environ.pop("LEX_VICINI_INDICE", None)
        else:
            os.environ["LEX_VICINI_INDICE"] = prima


def segui_l_avvocato(domanda: str) -> dict:
    """Risposta in modalità S; se Lex chiede, la scelta dello strumento giusto e la risposta finale."""
    from lex.harness import _nome_regola
    from lex.harness.comprensione import comprendi
    from lex.harness.fatti import leggi_fatti
    from lex.harness.fattispecie import scegli
    from lex.harness.normalizzazione import normalizza_richiesta

    riferimento = _con_le_regole(domanda)
    c = comprendi(domanda)
    regola = scegli(c, leggi_fatti(normalizza_richiesta(domanda)), "R") if c.per_harness else None
    regola_giusta = regola[0] if regola else ((riferimento or {}).get("lex_harness") or {}).get("rule")
    payload = payload_harness(domanda, risposta_certa=_certa)
    dettaglio = (payload or {}).get("lex_harness") or {}
    esito = {"regola_giusta": regola_giusta, "regola": dettaglio.get("rule"), "passi": 1, "payload": payload,
             "fra_le_scelte": None, "motivo": ((dettaglio.get("registro") or {}).get("riconoscimento") or {}).get("motivo", "")}
    if dettaglio.get("rule") == "chiarimento_strumento" and ((riferimento or {}).get("lex_harness") or {}).get("rule") != "chiarimento_strumento":
        scelte = dettaglio.get("choices") or []
        candidati = ((dettaglio.get("registro") or {}).get("riconoscimento") or {}).get("candidati") or []
        from lex.harness.classificatore import equivalenti

        giusta = next((s for s, x in zip(scelte, candidati) if equivalenti(x, regola_giusta)), None)
        esito["fra_le_scelte"] = giusta is not None
        esito["passi"] = 2
        if giusta:
            assert _nome_regola(next(x for x in candidati if equivalenti(x, regola_giusta))) in giusta
            esito["payload"] = payload_harness(giusta, risposta_certa=_certa)
            esito["regola"] = ((esito["payload"] or {}).get("lex_harness") or {}).get("rule")
    return esito


def _testo(esito: dict) -> str:
    return str((esito["payload"] or {}).get("answer") or "")


def _riepilogo(nome: str, righe: list[tuple[str, dict, bool]]) -> str:
    dirette = [i for i, e, ok in righe if e["passi"] == 1]
    chieste = [i for i, e, ok in righe if e["passi"] == 2]
    sbagliate = [i for i, e, ok in righe if not ok]
    return (f"{nome}: corrette {len(righe) - len(sbagliate)}/{len(righe)}; risposta diretta {len(dirette)}, dopo la scelta "
            f"{len(chieste)} ({', '.join(chieste)}); non corrette: {sbagliate}")


def test_batteria_in_modalita_sicura():
    righe = []
    for d in carica():
        e = segui_l_avvocato(d["domanda"])
        v = valuta(d, _testo(e), operativa=e["payload"] is None)
        assert not v.inventate, (d["id"], v)
        assert e["fra_le_scelte"] is not False, (d["id"], "lo strumento giusto non è fra le scelte", e["regola_giusta"])
        righe.append((d["id"], e, v.corretta))
    print(_riepilogo("batteria", righe))
    assert all(ok for _, _, ok in righe), _riepilogo("batteria", righe)


def test_casi_dell_avvocato_in_modalita_sicura():
    righe = []
    for caso in carica_casi():
        e = segui_l_avvocato(caso["domanda"])
        v = valuta_caso(caso, _testo(e))
        assert v.criteri["inventate"], (caso["id"], v)
        assert e["fra_le_scelte"] is not False, (caso["id"], "lo strumento giusto non è fra le scelte", e["regola_giusta"])
        righe.append((caso["id"], e, v.corretto))
    print(_riepilogo("casi", righe))
    assert all(ok for _, _, ok in righe), _riepilogo("casi", righe)


def test_casi_in_testo_libero_in_modalita_sicura():
    os.environ.setdefault("LEX_HARNESS_GIURISPRUDENZA", "0")
    attese = {c["id"]: c for c in carica_casi()}
    libero = json.loads((Path(__file__).parent / "lex_collaudo" / "casi_avvocato_testo_libero.json").read_text(encoding="utf-8"))["casi"]
    righe = []
    for caso in libero:
        e = segui_l_avvocato(caso["domanda"])
        v = valuta_caso(attese[caso["id"]], _testo(e))
        assert v.criteri["inventate"], (caso["id"], v)
        assert e["fra_le_scelte"] is not False, (caso["id"], "lo strumento giusto non è fra le scelte", e["regola_giusta"])
        righe.append((caso["id"], e, v.corretto))
    print(_riepilogo("testo libero", righe))
    assert all(ok for _, _, ok in righe), _riepilogo("testo libero", righe)
