"""La segretaria dà sempre del Lei all'avvocato: nei testi di risposta niente «tue/tuo/hai/puoi/vuoi»."""
import ast
import glob
import re

import pytest

_FILE = sorted(glob.glob("lex/http_*.py") + glob.glob("web/services/lex_segretaria*.py")
               + glob.glob("web/services/lex_colloquio*.py"))
_TU = re.compile(r"\b(?:tue|tuo|tuoi|tua|[Pp]uoi|[Hh]ai|[Vv]uoi|possiedi)\b")
# Stringhe che descrivono ciò che dice l'avvocato (pattern, frasi di ingresso), non risposte.
_REGEX = re.compile(r"\(\?|\\b|\\s|\[\^|\|")


def _risposte(percorso):
    albero = ast.parse(open(percorso, encoding="utf-8").read())
    ingressi = set()
    for nodo in ast.walk(albero):
        # Argomenti di re.* e insiemi/tuple di frasi riconosciute: sono ciò che dice l'avvocato.
        if isinstance(nodo, ast.Call) and isinstance(nodo.func, ast.Attribute) and getattr(nodo.func.value, "id", "") == "re":
            ingressi.update(id(n) for a in nodo.args for n in ast.walk(a))
        if isinstance(nodo, ast.Compare):
            ingressi.update(id(n) for c in nodo.comparators for n in ast.walk(c))
        if isinstance(nodo, (ast.Set, ast.Assign)) and isinstance(getattr(nodo, "value", nodo), ast.Set):
            ingressi.update(id(n) for n in ast.walk(nodo))
    for nodo in ast.walk(albero):
        if isinstance(nodo, ast.Constant) and isinstance(nodo.value, str) and id(nodo) not in ingressi:
            if not _REGEX.search(nodo.value) and " " in nodo.value and nodo.value.count("\n") < 3:
                yield nodo.lineno, nodo.value


@pytest.mark.parametrize("percorso", _FILE)
def test_nessun_tu_rivolto_all_avvocato(percorso):
    trovati = [(riga, testo) for riga, testo in _risposte(percorso) if _TU.search(testo)]
    assert trovati == [], trovati


def test_note_salvate_ed_eliminate_al_lei():
    testo = open("lex/http_note_avvocato.py", encoding="utf-8").read()
    assert "Nota salvata nelle Sue note" in testo and "Nota eliminata dalle Sue note" in testo
