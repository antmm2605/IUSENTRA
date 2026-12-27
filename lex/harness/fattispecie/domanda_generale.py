"""Schede per le domande di diritto fatte in generale, a voce o in chat («il vicino fa rumore di notte, che posso fare?»).

Banco del 26/12/2026: su 156 domande comuni di tutte le materie il motore rispondeva subito a 35; per le altre chiedeva di
scegliere uno strumento o la materia. Una scheda generale risponde con la regola di legge, in parole semplici, e lascia i
casi raccontati (date, importi, testi lunghi) agli strumenti specifici.
"""
from __future__ import annotations

from .schede import R, Punto, Scheda, p

REDAZIONE = r"\bprepar|\bredig|\bscriv(?:i|imi|ere (?:un|il|la|l)|er)\b(?! (?:un |il |mio |il mio )?testamento)|\bbozza"
PUNTEGGIO = 16
PAROLE_MASSIME = 22


def norma(testo: str, *coppie: str) -> Punto:
    """Un'affermazione con le sue norme: ``norma("testo", "cc:844", "parole della norma", "cp:659", "...")``."""
    return p(testo, *(R(coppie[i], coppie[i + 1]) for i in range(0, len(coppie), 2)))


def generale(regola: str, materia: str, nome: str, segnali: tuple[str, ...], risposta: list[Punto], *,
             resto: tuple[Punto, ...] = (), esclusi: str = "", rimedio: str = "", dati: tuple[str, ...] = (),
             consigli: tuple[str, ...] = (), dubbi: tuple[str, ...] = (), lato: str | None = None,
             sinonimi: tuple[str, ...] = (), situazioni: tuple[str, ...] = (), parole: int = PAROLE_MASSIME) -> Scheda:
    return Scheda(
        regola=regola, materia=materia, nome=nome, segnali=segnali,
        esclusi=(REDAZIONE, esclusi) if esclusi else (REDAZIONE,), punteggio=PUNTEGGIO, parole_massime=parole,
        capito=f"Domanda in generale: {nome}.", rimedio=rimedio, conclusione=list(risposta), inquadramento=list(resto),
        dati=list(dati), avvertenze=[f"Consiglio operativo: {x}" for x in consigli], dubbi=list(dubbi), lato=lato,
        sinonimi=sinonimi, situazioni=situazioni)
