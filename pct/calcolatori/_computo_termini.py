"""Computo comune dei termini dei calcolatori «di decadenza e di rito» aggiunti il 30/11/2026.

Non riscrive le regole di computo: chiama il motore unico ``pct.termini_processuali.ItalianDeadlineCalculator``
(esclusione del dies a quo, computo a giorni o a mesi secondo il calendario comune, sospensione feriale dal 1° al
31 agosto, proroga del sabato e del giorno festivo con il calendario nazionale versionato).

Base normativa delle opzioni:
- art. 155 c.p.c.: dies a quo escluso (primo comma), mesi secondo il calendario comune (secondo comma), proroga del
  festivo (quarto comma) e del sabato per gli atti processuali fuori udienza (quinto comma);
- art. 2963 c.c.: computo dei termini di prescrizione secondo il calendario comune, proroga del festivo (terzo comma);
  il sabato non è festivo nel diritto sostanziale;
- art. 1 L. 742/1969: sospensione feriale dei soli termini processuali; art. 3: esclusa per le controversie degli
  artt. 429 e 459 c.p.c. e per gli affari dell'art. 92 R.D. 12/1941.

Fonti consultate il 30/11/2026 sull'archivio Normattiva del software e su www.normattiva.it.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Dict, List

from pct.calcolatori._base import fmt_date_it
from pct.termini_processuali import ItalianDeadlineCalculator

CONSULTATO_IL = "30/11/2026"
# Tetto di sicurezza delle durate (cento anni): nessun termine di legge o pattuito li supera.
MASSIMO_GIORNI = 36600
MASSIMO_MESI = 1200


def fonte(titolo: str, url: str, aggiornamento: str = "") -> Dict[str, str]:
    """Voce di fonte con la data di consultazione (e l'aggiornamento dell'archivio, se noto)."""
    nota = f"consultato il {CONSULTATO_IL}" + (f", testo aggiornato al {aggiornamento}" if aggiornamento else "")
    return {"title": f"{titolo} ({nota})", "url": url}


def termine(
    evento: date,
    valore: int,
    *,
    unita: str = "days",
    sospensione_feriale: bool = False,
    proroga_sabato: bool = False,
    proroga_festivo: bool = True,
    materia: str = "civil",
    norma: str = "",
    codice: str = "AD_HOC",
    nome: str = "Termine",
) -> Dict[str, Any]:
    """Scadenza calcolata dal motore unico: data finale, data senza proroghe e passaggi del computo."""
    massimo = MASSIMO_MESI if unita == "months" else MASSIMO_GIORNI
    if not 1 <= int(valore) <= massimo:
        raise ValueError(f"Durata del termine fuori misura: ammessi da 1 a {massimo} {'mesi' if unita == 'months' else 'giorni'}.")
    try:
        esito = _calcola(evento, valore, unita, sospensione_feriale, proroga_sabato, proroga_festivo, materia, norma, codice, nome)
    except OverflowError as exc:
        raise ValueError("La scadenza cadrebbe oltre il calendario gestito: controlla la data inserita.") from exc
    return _esito(esito)


def _calcola(evento, valore, unita, sospensione_feriale, proroga_sabato, proroga_festivo, materia, norma, codice, nome):
    return ItalianDeadlineCalculator().calculate(
        evento,
        valore,
        "forward",
        period_type=unita,
        suspend_august=sospensione_feriale,
        ferial_suspension_policy="applies" if sospensione_feriale else "not_applicable",
        extend_saturday=proroga_sabato,
        extend_holiday=proroga_festivo,
        matter_type=materia,
        reference_law=norma,
        template_code=codice,
        template_name=nome,
    )


def _esito(esito: Dict[str, Any]) -> Dict[str, Any]:
    finale = date.fromisoformat(str(esito["deadline"]))
    grezza = date.fromisoformat(str(esito["rawDeadline"]))
    return {
        "data": finale,
        "grezza": grezza,
        "spiegazione": str(esito.get("explanation") or ""),
        "passaggi": [
            {"passaggio": voce.get("label", ""), "data": fmt_date_it(voce.get("date"))}
            for voce in esito.get("steps") or []
        ],
    }


def termine_sostanziale(evento: date, valore: int, *, unita: str = "days", norma: str = "", nome: str = "Termine") -> Dict[str, Any]:
    """Termine di diritto sostanziale (decadenza o prescrizione): nessuna sospensione feriale, nessuna proroga del sabato.

    Restituisce la data senza proroga (``prudenziale``, quella da rispettare) e la data con la proroga del giorno
    festivo dell'art. 2963, terzo comma, c.c. (``con_proroga``): l'atto stragiudiziale si può compiere anche di
    domenica (PEC, raccomandata spedita il giorno prima), e affidarsi alla proroga espone a una contestazione evitabile.
    """
    con = termine(evento, valore, unita=unita, proroga_festivo=True, norma=norma, nome=nome)
    # I passaggi mostrati sono quelli della data da rispettare, senza la proroga (che si spiega a parte nelle note).
    senza = termine(evento, valore, unita=unita, proroga_festivo=False, norma=norma, nome=nome)
    return {
        "prudenziale": senza["data"],
        "con_proroga": con["data"],
        "passaggi": senza["passaggi"],
    }


def riga(termine_label: str, decorrenza: date, durata: str, scadenza: date, norma: str) -> Dict[str, str]:
    return {
        "termine": termine_label,
        "decorrenza": fmt_date_it(decorrenza),
        "durata": durata,
        "scadenza": fmt_date_it(scadenza),
        "norma": norma,
    }


def proposta(titolo: str, scadenza: date, norma: str) -> Dict[str, str]:
    """Voce per lo scadenziario (``web/services/strumenti_scadenze_runtime.py``)."""
    return {"titolo": titolo, "data": scadenza.isoformat(), "norma": norma}


def solo_future(proposte: List[Dict[str, str]], oggi: date | None = None) -> List[Dict[str, str]]:
    """Le scadenze da riportare nello scadenziario: solo quelle non ancora decorse (le altre sono già scadute)."""
    from pct.ora_italiana import oggi_roma

    giorno = (oggi or oggi_roma()).isoformat()
    return [voce for voce in proposte if str(voce.get("data") or "") >= giorno]


def avvisi_decorsi(righe: List[Dict[str, str]], oggi: date | None = None) -> List[str]:
    """Un avviso per ogni termine della tabella già decorso alla data di oggi."""
    from pct.ora_italiana import oggi_roma

    giorno = oggi or oggi_roma()
    uscita = []
    for voce in righe:
        try:
            scade = date(*map(int, reversed(str(voce.get("scadenza", "")).split("/"))))
        except (TypeError, ValueError):
            continue
        if scade < giorno:
            uscita.append(f"Termine già decorso il {voce['scadenza']}: {voce.get('termine', '')}.")
    return uscita


def con_stato_di_oggi(risultato: Dict[str, Any], oggi: date | None = None) -> Dict[str, Any]:
    """Il risultato con gli avvisi dei termini già decorsi e senza proporre allo scadenziario le date passate."""
    decorsi = avvisi_decorsi(list(risultato.get("termini") or []), oggi)
    if decorsi:
        risultato["warnings"] = decorsi + list(risultato.get("warnings") or [])
    if "scadenze_proposte" in risultato:
        risultato["scadenze_proposte"] = solo_future(list(risultato["scadenze_proposte"]), oggi)
    return risultato


def nota_proroga(prudenziale: date, con_proroga: date) -> List[str]:
    if prudenziale == con_proroga:
        return []
    return [
        f"La scadenza cade il {fmt_date_it(prudenziale)}, giorno festivo: con la proroga dell'art. 2963, terzo comma, "
        f"c.c. slitterebbe al {fmt_date_it(con_proroga)}. Il calcolatore indica come data da rispettare quella senza "
        "proroga."
    ]


__all__ = ["CONSULTATO_IL", "MASSIMO_GIORNI", "MASSIMO_MESI", "avvisi_decorsi", "con_stato_di_oggi", "fonte", "nota_proroga", "solo_future", "proposta", "riga", "termine", "termine_sostanziale"]
