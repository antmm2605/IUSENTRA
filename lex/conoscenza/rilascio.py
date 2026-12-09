"""Rilascio delle schede di istituto: quali schede si mostrano all'avvocato e a Lex, e perché le altre no.

Decisione dell'avvocato del 09/12/2026 (collaudo in chat del 07/12): si espongono tutte le schede che superano i
controlli di qualità del rilascio graduale, non più un elenco fisso di dieci. Ogni scheda esposta resta con la dicitura
«Da verificare da parte dell'avvocato». I controlli sono deterministici (nessuna valutazione semantica):

1. la scheda è attiva (non ritirata dal catalogo);
2. nessun errore segnalato dalla revisione giuridica è ancora aperto o da ricontrollare (``errori_segnalati``);
3. fonti vigenti verificate: almeno una norma fra le fonti ha il testo vigente nella biblioteca, e nessuna norma usata
   come riferimento è abrogata;
4. il controllo della wiki (``lint.py``) non ha segnalazioni sulla scheda: norme abrogate usate, collegamenti rotti,
   giurisprudenza senza principio di diritto, illegittimità costituzionale non riportata, riesame scaduto;
5. le fonti da cui dipende sono ancora quelle della generazione (``stato_attuale`` non «da riesaminare»).

Le schede che non superano un controllo sono elencate in ``rilascio_graduale.json`` con il motivo. Il file si
ricalcola con ``scripts/conoscenza_rilascio.py`` dopo ogni generazione o riconvalida delle schede.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from . import deposito

DICITURA = "Da verificare da parte dell'avvocato"
CRITERIO = ("schede che superano i controlli di qualità del rilascio: scheda attiva, nessun errore della revisione "
            "giuridica aperto, almeno una norma con testo vigente verificato nella biblioteca e nessuna norma abrogata "
            "usata come riferimento, nessuna segnalazione del controllo della wiki, fonti invariate dalla generazione "
            "(decisione dell'avvocato del 09/12/2026)")


def motivi_esclusione(s: dict[str, Any], *, segnalazioni: list[dict[str, Any]],
                      stato: Callable[[dict[str, Any]], dict[str, Any]]) -> list[str]:
    """I motivi per cui la scheda non si espone; lista vuota se supera tutti i controlli."""
    motivi: list[str] = []
    if s.get("stato_ciclo") == "ritirata" or s.get("ritirata"):
        motivi.append("scheda ritirata: l'istituto non è più nel catalogo")
    aperti = [e for e in s.get("errori_segnalati") or [] if e.get("stato") != "ricontrollato"]
    if aperti:
        motivi.append(f"{len(aperti)} errori della revisione giuridica non ancora ricontrollati")
    norme = [f for f in s.get("fonti") or [] if f.get("tipo") == "norma"]
    vigenti = [f for f in norme if f.get("stato") == "vigente" and f.get("vigente", True)]
    if not vigenti:
        motivi.append("nessuna norma con testo vigente verificato fra le fonti")
    abrogate = [f["citazione"] for f in norme if f.get("stato") == "abrogata" and f.get("stato_biblioteca") is not None]
    if abrogate:
        motivi.append("norma abrogata usata come riferimento: " + ", ".join(abrogate))
    for x in segnalazioni:
        motivi.append(f"controllo della wiki, {x['categoria'].replace('_', ' ')}: {x['descrizione']}")
    st = stato(s)
    if st.get("stato") == "da_riesaminare":
        motivi.extend(st.get("motivi") or ["fonti cambiate dopo la generazione"])
    return motivi


def calcola(*, archivio: Path | None = None, precedente: dict[str, Any] | None = None,
            adesso: datetime | None = None) -> dict[str, Any]:
    """Il rilascio di oggi: schede esposte (con lo storico delle revisioni giuridiche già fatte) ed escluse con motivo."""
    from .consultazione import stato_attuale
    from .lint import controlla

    adesso = adesso or datetime.now(deposito.ROMA)
    p = archivio or deposito.ARCHIVIO
    rapporto = controlla(archivio=p, adesso=adesso)
    per_scheda: dict[str, list[dict[str, Any]]] = {}
    for x in rapporto["segnalazioni"]:
        per_scheda.setdefault(x["scheda"], []).append(x)
    storico = (precedente or {}).get("schede") or {}
    schede = list(deposito.leggi_archivio(p).get("schede", {}).values())
    esposte: dict[str, Any] = {}
    escluse: dict[str, Any] = {}
    materie: dict[str, dict[str, int]] = {}
    for s in sorted(schede, key=lambda s: s["id"]):
        if s.get("stato_ciclo") == "ritirata":
            continue
        motivi = motivi_esclusione(s, segnalazioni=per_scheda.get(s["id"], []), stato=stato_attuale)
        conteggio = materie.setdefault(s["materia"], {"esposte": 0, "escluse": 0})
        if motivi:
            escluse[s["id"]] = {"titolo": s["titolo"], "materia": s["materia"], "motivi": motivi}
            conteggio["escluse"] += 1
            continue
        voce = {k: v for k, v in (storico.get(s["id"]) or {}).items()}
        voce["stato"] = voce.get("stato") or "controlli di qualità superati; revisione giuridica da fare"
        voce["tipo"] = s.get("tipo", "istituto")
        esposte[s["id"]] = voce
        conteggio["esposte"] += 1
    return {
        "criterio": CRITERIO,
        "dicitura": DICITURA,
        "revisione": adesso.date().isoformat(),
        "stato": (f"{len(esposte)} schede esposte con la dicitura «{DICITURA}», {len(escluse)} escluse con il motivo. "
                  "Le dieci schede della prima revisione giuridica conservano voti e note; le altre non sono ancora "
                  "state rilette da un giurista."),
        "controlli": ["scheda attiva", "nessun errore della revisione aperto", "norma vigente verificata",
                      "nessuna norma abrogata usata", "controllo della wiki senza segnalazioni", "fonti invariate"],
        "materie": dict(sorted(materie.items())),
        "schede": esposte,
        "escluse": escluse,
    }


def scrivi(rilascio: dict[str, Any], percorso: Path | None = None) -> Path:
    p = percorso or deposito.RILASCIO
    deposito._scrivi_atomico(p, json.dumps(rilascio, ensure_ascii=False, indent=1) + "\n")
    return p
