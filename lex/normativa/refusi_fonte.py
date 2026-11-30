"""Refusi presenti nel testo ufficiale (Gazzetta Ufficiale e Normattiva), segnalati con una nota e mai corretti nel testo.

Il testo dell'articolo resta quello della fonte: un refuso della Gazzetta Ufficiale è riprodotto da Normattiva ed è
il testo che l'avvocato cita. La scheda dell'articolo aggiunge una nota che dice quale parola è errata, come va letta
e dove si trova l'errore, così chi cita sa che la parola è della fonte e non dell'archivio.

Ogni voce è verificata sulla fonte ufficiale; la data della verifica è nella voce. Una voce vale solo se la parola
errata si trova ancora nel testo dell'articolo: se Normattiva correggerà il refuso, la nota sparisce da sola.

Voci verificate:
- d.lgs. 9 aprile 2008, n. 81, art. 63, comma 3: «i posi di lavoro utilizzati da lavoratori disabili». Il comma è
  stato sostituito dall'art. 39, comma 1, lett. a), del d.lgs. 3 agosto 2009, n. 106 (G.U. n. 180 del 05/08/2009,
  S.O. n. 142), che nel testo pubblicato reca già «posi». Normattiva riporta «posi» sia nell'art. 63 vigente
  (aggiornamento all'atto pubblicato il 14/11/2026) sia nell'art. 39 del d.lgs. 106/2009; verificato il 29/11/2026.
  Il comma 3 originario del d.lgs. 81/2008 e l'allegato IV, punto 1.1.6, parlano di «posti di lavoro».
- c.p.p., art. 347, comma 3: «la comunicazione della notizia di reato è data immediatamente anche anche in forma
  orale»; Normattiva, testo vigente, verificato il 29/11/2026 (collaudo automatico dei testi di 78 atti).
"""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class RefusoFonte:
    urn: str          # URN NIR dell'atto
    articolo: str     # numero dell'articolo come nell'archivio («63», «126-bis»)
    comma: str
    stampato: str     # tratto del testo ufficiale che contiene il refuso
    lettura: str      # come va letto
    origine: str      # da dove viene il refuso
    verificato_il: str  # gg/mm/aaaa

    def nota(self) -> str:
        return (f"Nel comma {self.comma} si legge «{self.stampato}», da intendere «{self.lettura}». {self.origine} "
                f"Il testo resta quello della fonte (verificato su Normattiva il {self.verificato_il}).")


REFUSI: tuple[RefusoFonte, ...] = (
    RefusoFonte(
        urn="urn:nir:stato:decreto.legislativo:2008-04-09;81", articolo="63", comma="3",
        stampato="i posi di lavoro", lettura="i posti di lavoro",
        origine=("L’errore è nel testo dell’art. 39, comma 1, lett. a), del d.lgs. 3 agosto 2009, n. 106, che ha "
                 "sostituito il comma, ed è riprodotto da Normattiva."),
        verificato_il="29/11/2026",
    ),
    RefusoFonte(
        urn="urn:nir:stato:decreto.del.presidente.della.repubblica:1988-09-22;447", articolo="347", comma="3",
        stampato="immediatamente anche anche in forma orale", lettura="immediatamente anche in forma orale",
        origine="La parola ripetuta è nel testo vigente pubblicato da Normattiva.",
        verificato_il="29/11/2026",
    ),
)


def _numero(valore: object) -> str:
    return re.sub(r"[\s.-]", "", re.sub(r"^art(?:icolo)?\.?\s*", "", str(valore or "").strip(), flags=re.I)).lower()


def refusi_articolo(item: dict) -> list[dict[str, str]]:
    """Le note sui refusi della fonte per l'articolo, solo se il tratto errato è ancora nel testo."""
    urn = str(item.get("urn") or "")
    numero = _numero(item.get("number"))
    testo = " ".join(str(item.get("text") or "").split())
    uscita = []
    for voce in REFUSI:
        if urn.split("~")[0].split("!")[0] != voce.urn or numero != _numero(voce.articolo):
            continue
        if voce.stampato in testo:
            uscita.append({"comma": voce.comma, "stampato": voce.stampato, "lettura": voce.lettura, "nota": voce.nota()})
    return uscita


__all__ = ["REFUSI", "RefusoFonte", "refusi_articolo"]
