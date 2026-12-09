"""«Giurisprudenza recente della Cassazione sul caso fortuito nella responsabilità da cose in custodia».

Prova in chat del 09/12/2026: una richiesta di giurisprudenza su un tema, senza articolo, finiva in «Di che cosa si
tratta?». Il tema è chiaro: Lex ricava l'istituto dalle schede di istituto (indice delle schede, lex/harness/wiki.py),
ne prende le norme di riferimento verificate e dà le pronunce che le citano ordinate per pertinenza al tema
(lex/harness/giurisprudenza.per_norme: passo della sentenza che cita la norma, pagina leggibile nel lettore di
IUSENTRA), con la scheda e la ricerca completa nell'archivio delle sentenze. Se l'istituto non si ricava con
sicurezza o nessuna pronuncia è pertinente, lo dice e apre la ricerca completa: mai pronunce estranee.
"""
from __future__ import annotations

import re
from urllib.parse import urlencode

_RICHIESTA = re.compile(
    r"^(?:(?:cerca|cercami|trova|trovami|dammi|mostrami|elenca)\s+(?:la\s+|le\s+)?)?(?:giurisprudenza|sentenze|"
    r"pronunce|orientament\w*|massime|precedenti|cassazione|sezioni unite)\b.{0,80}?\b(?:sull|sul|sulla|sullo|sui|sugli|"
    r"sulle|in tema di|in materia di|riguardo a|riguardo al|riguardo alla|circa)\b\s+(?P<tema>.+)$")
_ARTICOLO = re.compile(r"\bart(?:icol[oi])?\.?\s*\d")
SOGLIA_WIKI = 0.80


def _piano(testo: str) -> str:
    from lex.harness.norme import piano

    return " ".join(piano(testo).replace("?", " ").split())


def tema_della_richiesta(domanda: str) -> str:
    """Il tema di una richiesta di sola giurisprudenza; vuoto se la domanda cita un articolo o non è una ricerca."""
    t = _piano(domanda).rstrip(" .")
    if _ARTICOLO.search(t):
        return ""                                   # con l'articolo vale lo strumento delle sentenze sull'articolo
    m = _RICHIESTA.match(t)
    return m.group("tema").strip() if m else ""


def istituti_del_tema(tema: str) -> list[dict]:
    """Le schede di istituto del tema: la prima dall'indice delle schede; la seconda se vicina quanto la prima."""
    from lex.conoscenza import consultazione
    from lex.harness import wiki

    esito = wiki.cerca(tema)
    if esito is None or not esito.schede or esito.punteggi[0] < SOGLIA_WIKI:
        return []
    scelte = [esito.schede[0]]
    if len(esito.schede) > 1 and esito.punteggi[1] >= esito.punteggi[0] - 0.02:
        scelte.append(esito.schede[1])
    out = []
    for s in scelte:
        scheda = consultazione.scheda_visibile(s.id)
        if scheda is not None:
            out.append(scheda)
    return out


def _utente_corrente() -> str:
    """L'identificativo dell'utente della richiesta, per i posti contati della ricerca nelle sentenze."""
    try:
        from flask import g

        utente = g.get("utente_corrente") or g.get("utente")
        return str(getattr(utente, "id", "") or getattr(utente, "username", "") or "")
    except Exception:  # noqa: BLE001 - fuori da una richiesta (test, script): nessun utente
        return ""


def giurisprudenza_tema_http_payload(question: str) -> dict | None:
    tema = tema_della_richiesta(question)
    if not tema:
        return None
    from lex.harness.giurisprudenza import per_norme, sezione

    schede = istituti_del_tema(tema)
    chiavi: list[str] = []
    for s in schede:
        chiavi += [f["chiave"] for f in s.get("fonti", []) if f.get("tipo") == "norma" and f.get("stato") == "vigente"][:4]
    chiavi = list(dict.fromkeys(chiavi))
    righe: list[str] = []
    fonti: list[dict] = []
    esito = per_norme(chiavi, tema=tema, limite=6) if chiavi else None
    if chiavi and (esito is None or not esito.pronunce):
        # L'indice precalcolato non ha pronunce pertinenti: ricerca dal vivo, con tempo massimo, sulla norma principale.
        from lex.harness.giurisprudenza import dal_vivo_per_tema

        try:
            vivo = dal_vivo_per_tema(chiavi[0], tema, utente=_utente_corrente())
        except Exception:  # noqa: BLE001 - l'archivio non leggibile non blocca la risposta
            vivo = None
        if vivo is not None and vivo.pronunce:
            esito = vivo
    ricerca = "/giurisprudenza/?" + urlencode({"q": tema})
    if schede:
        nomi = "; ".join(f"[{s['titolo']}](/ricerca-legale/conoscenza?scheda={s['id']})" for s in schede)
        citazioni = ", ".join(f["citazione"] for s in schede for f in s.get("fonti", [])
                              if f.get("chiave") in chiavi)[:300]
        righe += [f"**Giurisprudenza sul tema «{tema}»**",
                  f"- Istituto: {nomi}.", f"- Norme di riferimento: {citazioni}." if citazioni else ""]
        fonti += [{"title": s["titolo"], "url": f"/ricerca-legale/conoscenza?scheda={s['id']}"} for s in schede]
    else:
        righe += [f"**Giurisprudenza sul tema «{tema}»**",
                  "- Dal tema non ricavo con sicurezza l'istituto e le sue norme: apro la ricerca completa nell'archivio "
                  "delle sentenze."]
    if esito is not None:
        blocco = sezione(esito)
        if blocco:
            righe += ["", blocco]
        fonti += [{"title": p.estremi, "url": p.link or p.url} for p in esito.pronunce if p.link or p.url]
    if not any("Ricerca completa" in r or "Altre pronunce" in r for r in righe):
        righe += ["", f"- [Ricerca completa nell'archivio delle sentenze]({ricerca})"]
    from lex.formatting.ui_payloads import direct_answer_payload

    payload = direct_answer_payload(question, "\n".join(r for r in righe if r is not None), query_type="giurisprudenza_tema",
                                    sources=fonti, citations=[f["title"] for f in fonti])
    trovate = bool(esito and esito.pronunce)
    payload.update({"confidence": 0.8 if trovate else 0.5, "confidence_label": "media" if trovate else "bassa",
                    "confidence_reason": "Pronunce che citano le norme dell'istituto, ordinate per pertinenza al tema; "
                                         "leggerle prima di citarle.",
                    "engine": "Lex — giurisprudenza per tema", "focus_topic": "giurisprudenza",
                    "focus_label": "Giurisprudenza"})
    return payload
