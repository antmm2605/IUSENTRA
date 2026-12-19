"""Il documento letto dalla fonte ufficiale: testo, indirizzo, data di lettura, impronta."""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

ROMA = ZoneInfo("Europe/Rome")


class NonTrovato(LookupError):
    """La fonte ufficiale ha risposto, ma il documento con quegli estremi non c'è (o non è uno solo)."""


def adesso_iso() -> str:
    return datetime.now(ROMA).replace(microsecond=0).isoformat()


def data_italiana(iso: str) -> str:
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", str(iso or ""))
    return f"{m[3]}/{m[2]}/{m[1]}" if m else ""


def pulisci(testo: str) -> str:
    righe = (" ".join(r.replace("\xa0", " ").split()) for r in str(testo or "").split("\n"))
    return "\n".join(r for r in righe if r)


@dataclass
class Documento:
    fonte: str                    # chiave della fonte («inps», «normattiva» …)
    ente: str                     # nome dell'ente che pubblica
    titolo: str                   # titolo ufficiale, come lo scrive la fonte
    tipo: str
    numero: str
    anno: str
    data: str                     # data del documento, AAAA-MM-GG ("" se la fonte non la dà)
    url: str                      # pagina ufficiale da citare
    url_testo: str                # indirizzo da cui è stato letto il testo
    testo: str                    # testo integrale letto
    versione: str = ""            # che testo è: vigente a una data, originario pubblicato, ecc.
    articoli: list[dict[str, str]] = field(default_factory=list)   # numero, rubrica, testo (atti normativi)
    oggetto: str = ""
    letto_il: str = field(default_factory=adesso_iso)
    extra: dict[str, Any] = field(default_factory=dict)            # dati per l'importazione nell'archivio

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.testo.encode("utf-8")).hexdigest()


__all__ = ["Documento", "NonTrovato", "ROMA", "adesso_iso", "data_italiana", "pulisci"]
