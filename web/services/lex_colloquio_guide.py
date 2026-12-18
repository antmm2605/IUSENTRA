"""Risposte di procedura dalla Guida pratica dello studio, quando Lex AI non ha una risposta verificata.

La Guida pratica (``pct/guida_pratica``, singleton ``get_guida_pratica_service()``) contiene oltre mille schede
curate «GUIDA_…» su istituti e procedure (CTU, appello civile, mediazione obbligatoria, cautelare al TAR…),
ciascuna con i riferimenti normativi primari, i passaggi della procedura e i termini. Al telefono, a una
domanda come «come si nomina un CTU?», Lex risponde con la scheda più pertinente e la cita; se nessuna scheda
è pertinente con sicurezza non dice nulla di suo (stesso principio delle fonti certe di Lex AI).
"""
from __future__ import annotations

import re
from functools import lru_cache

_VUOTE = {"come", "quale", "quali", "quando", "quanto", "cosa", "sono", "della", "delle", "degli", "dello", "nella",
          "nelle", "sulla", "sulle", "fare", "serve", "servono", "requisiti", "procedura", "propone", "proporre",
          "prevede", "chiede", "chiedere", "deve", "devo", "posso", "puo", "anche", "questa", "questo", "dire",
          "atto", "atti", "legge", "articolo", "codice", "tempo", "entro", "fatto", "fatti", "nostro", "nostra", "tempi", "spiega", "spiegami"}
_GENERICHE = {"obbligo_mediazione", "atto_principale", "adempimenti_fiscali", "coverage", "catalogo_xsd", "codice_deposito",
              "macro_area", "fascicolo_context", "adempimenti_fiscali_telematici", "quick_help", "normativa",
              "presidi_operativi_integrativi", "arricchimento_iusentra", "profilo_pratico_integrato"}
_FONTI = {"c.p.c.": "codice di procedura civile", "c.c.": "codice civile", "c.p.": "codice penale",
          "c.p.p.": "codice di procedura penale", "c.p.a.": "codice del processo amministrativo"}


def _radici(testo: str) -> set[str]:
    from web.services.lex_colloquio_studio import norm

    parole = re.findall(r"[a-z0-9]+", norm(testo))
    return {p[:5] for p in parole if len(p) >= 4 and p not in _VUOTE} | {p.upper() for p in parole if p in {"ctu", "ctp", "tar", "pec"}}


@lru_cache(maxsize=1)
def _indice() -> tuple[tuple[str, str, frozenset[str]], ...]:
    from pct.guida_pratica.service import get_guida_pratica_service

    voci = get_guida_pratica_service().list_guidance(limit=5000)
    return tuple((v["codice"], v["denominazione"], frozenset(_radici(v["denominazione"])))
                 for v in voci if str(v.get("codice", "")).startswith("GUIDA_"))


def scheda_pertinente(domanda: str) -> tuple[str, str] | None:
    """(codice, titolo) della scheda più pertinente, solo se la pertinenza è netta."""
    cercate = _radici(domanda)
    if not cercate:
        return None
    punteggi = sorted(((len(cercate & radici), -len(radici), codice, titolo) for codice, titolo, radici in _indice()),
                      reverse=True)
    if not punteggi or punteggi[0][0] == 0:
        return None
    migliore = punteggi[0]
    necessario = 1 if len(cercate) == 1 else 2
    pari = len(punteggi) > 1 and punteggi[1][0] == migliore[0] and migliore[0] < len(cercate)
    # Pertinenza netta: la scheda deve coprire almeno due terzi dei concetti della domanda.
    if migliore[0] < necessario or pari or migliore[0] / len(cercate) < 0.67:
        return None
    return migliore[2], migliore[3]


def _frase(testo: str) -> str:
    testo = re.sub(r"\s+", " ", str(testo)).strip().rstrip(".;")
    return testo[:1].upper() + testo[1:] + "." if testo else ""


def risposta_da_guida(domanda: str) -> tuple[str, str] | None:
    """(testo scritto, testo da dire) dalla Guida pratica, oppure None se nessuna scheda è pertinente."""
    trovata = scheda_pertinente(domanda)
    if not trovata:
        return None
    from pct.guida_pratica.service import get_guida_pratica_service

    codice, titolo = trovata
    scheda = get_guida_pratica_service().get_guidance(codice)
    titolo_breve = re.sub(r"\s*\((?:artt?\.|D\.|L\.)[^)]*\)?\s*$", "", titolo).strip()
    passaggi = []
    for chiave, valore in scheda.items():
        if chiave.startswith("_") or chiave in _GENERICHE or not isinstance(valore, dict):
            continue
        passaggi += [_frase(v) for v in valore.values() if isinstance(v, str) and len(v) > 12]
    per_fonte: dict[str, list[str]] = {}
    for rif in ((scheda.get("normativa") or {}).get("riferimenti_primari") or [])[:3]:
        fonte = _FONTI.get(str(rif.get("fonte", "")).strip(), str(rif.get("fonte", "")).strip())
        articolo = str(rif.get("articolo") or "").strip()
        if articolo and fonte:
            per_fonte.setdefault(fonte, []).append(re.sub(r"^(\d+)\s*-\s*(\d+)$", r"da \1 a \2", articolo))
    norme = []
    for fonte, articoli in per_fonte.items():
        plurale = len(articoli) > 1 or articoli[0].startswith("da ")
        elenco = articoli[0] if len(articoli) == 1 else ", ".join(articoli[:-1]) + " e " + articoli[-1]
        norme.append(f"{'articoli' if plurale else 'articolo'} {elenco} {'del ' if fonte.startswith('codice') else ''}{fonte}")
    termini = [_frase(t.get("termine", "")) for t in (scheda.get("termini_processuali") or []) if isinstance(t, dict)][:1]
    if not passaggi and not termini:
        return None
    tema = titolo_breve.split(":", 1)[0].strip()
    tema = tema[:1].lower() + tema[1:] if not tema[:3].isupper() else tema
    parlato = f"Secondo la nostra guida pratica su {tema}"
    if norme:
        parlato += ", che si fonda " + " e ".join(("sugli " if n.startswith("articoli") else "sull’") + n for n in norme) + ": "
    else:
        parlato += ": "
    from web.services.lex_colloquio_studio import norm

    chiede_termine = re.search(r"\b(?:entro quan\w*|termin\w*|quando scade|in quanto tempo|scadenz\w*)\b", norm(domanda))
    parlato += " ".join(termini + passaggi[:2] if chiede_termine and termini else passaggi[:3] + termini)
    from web.services.lex_voce_naturale import dettagli_parlati

    frasi = re.split(r"(?<=[.!?])\s+(?=[A-ZÀÈÉÌÒÙ«])", parlato)
    detto = ""
    for frase in frasi:
        if detto and len(detto) + len(frase) > 520:
            detto += " Il resto della scheda glielo lascio scritto."
            break
        detto = f"{detto} {frase}".strip()
    detto = re.sub(r": ([A-ZÀ-Ù])(?=[a-zà-ù])", lambda m: ": " + m[1].lower(), detto, count=1)
    parlato = dettagli_parlati(detto)
    scritto = f"Guida pratica: {titolo}. " + " ".join(passaggi + termini) + \
        (f" Riferimenti: {'; '.join(norme)}." if norme else "")
    return scritto.strip(), parlato.strip()


_SENZA_RISPOSTA = re.compile(
    r"^(?:Su questa domanda non ho una risposta verificata|Su questo non ho fonti abbastanza sicure|"
    r"In questo momento la ricerca è lenta|Sto ancora finendo la ricerca|In questo momento l’archivio delle norme|"
    r"Dai fatti descritti non riconosco|Ho trovato \d+ fonti pertinenti)")


def senza_risposta(parlato: str) -> bool:
    return bool(_SENZA_RISPOSTA.search(parlato or ""))
