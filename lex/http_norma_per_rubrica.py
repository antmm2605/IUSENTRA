"""«Quali sono i limiti di velocità nel codice della strada?»: la norma dell'atto nominato, dal testo vigente.

Prova in chat del 09/12/2026: la domanda finiva in «Di che cosa si tratta?» (l'harness cerca uno strumento per un
caso, ma qui non c'è un caso: si chiede che cosa dice una legge). Se la domanda nomina un codice o un testo unico della
biblioteca, chiede il contenuto di una disciplina e non racconta fatti, e la rubrica ufficiale individua un solo
articolo con tutte le parole del tema, la risposta è quell'articolo nel testo vigente (lex/harness/rubriche.py), con
la fonte Normattiva. Altrimenti si prosegue con il percorso ordinario.
"""
from __future__ import annotations

import re

_CONTENUTO = re.compile(r"^(?:quali sono|qual e|cosa prevede|che cosa prevede|cosa dice|che cosa dice|cosa stabilisce|"
                        r"che cosa stabilisce|come (?:disciplina|regola)|qual e la disciplina|cosa dispone|dimmi cosa prevede)\b")
_FATTI = re.compile(r"\b(?:mio|mia|miei|mie|cliente|assistit\w*|ho |abbiamo|mi hanno|ci hanno|\d{1,2}/\d{1,2}/\d{2,4})")


def norma_per_rubrica_http_payload(question: str) -> dict | None:
    from lex.ricerca_unica.nomi_atti import normalizza, trova_nomi

    t = normalizza(question)
    if not _CONTENUTO.search(t) or _FATTI.search(t) or not trova_nomi(t):
        return None
    from lex.harness.rubriche import candidati, rispondi_da_rubrica

    trovati = candidati(question)
    if len(trovati) != 1:
        return None
    esito = rispondi_da_rubrica(question, "norma")
    if esito is None or not esito.fonti:
        return None
    from lex.formatting.ui_payloads import direct_answer_payload

    payload = direct_answer_payload(question, esito.testo, query_type="norma_per_rubrica", sources=esito.fonti,
                                    citations=[f["title"] for f in esito.fonti], legal_reference_guard_active=True)
    payload.update({"confidence": 0.85, "confidence_label": "alta",
                    "confidence_reason": "Articolo individuato dalla rubrica ufficiale dell'atto nominato, testo vigente.",
                    "engine": "Lex — norma dalla rubrica", "focus_topic": "norma_per_rubrica",
                    "focus_label": "Testo della norma"})
    return payload
