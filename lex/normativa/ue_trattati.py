"""Trattati dell'Unione europea e Carta dei diritti fondamentali, divisi in articoli come gli altri atti della biblioteca.

Fonte: versioni consolidate pubblicate nella Gazzetta ufficiale dell'Unione europea C 202 del 7 giugno 2016 (ultima
versione consolidata ufficiale dei trattati), scaricate dall'Ufficio delle pubblicazioni con negoziazione del contenuto
(``publications.europa.eu/resource/celex/<CELEX>``, ``Accept: application/xhtml+xml``, ``Accept-Language: ita``; il
CELEX contiene «/», da scrivere ``%2F``). eur-lex.europa.eu risponde ai client automatici con una challenge anti-bot:
il collegamento mostrato all'avvocato resta quello di EUR-Lex, la stessa pubblicazione ufficiale.

- TUE  — CELEX 12016M/TXT, articoli 1-55;
- TFUE — CELEX 12016E/TXT, articoli 1-358;
- Carta dei diritti fondamentali dell'Unione europea — CELEX 12016P/TXT, articoli 1-54.

Righe del documento e formato degli articoli sono quelli di ``lex.normativa.ue_regolamenti`` («Art. 267. (ex
articolo 234 del TCE) La Corte …»). Preambolo, protocolli, allegati, dichiarazioni, firme e spiegazioni sono esclusi.
La riga «(ex articolo … del TCE)» del TFUE non è una rubrica: resta in testa al testo dell'articolo.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from lex.normativa.ue_regolamenti import (
    _DIVISIONE_TESTO_RE,
    ArticoloUE,
    AttoUE,
    _numero_articolo,
    _unisci_etichette,
    controlla,
    righe_documento,
)

URI_PUBBLICAZIONI = "https://publications.europa.eu/resource/celex/{celex}"
URL_EURLEX = "https://eur-lex.europa.eu/legal-content/IT/TXT/?uri=CELEX:{celex}"
DATA_VERSIONE = "2016-06-07"  # GUUE C 202 del 7 giugno 2016
FONTE_TESTO = "Ufficio delle pubblicazioni dell'UE (GUUE C 202 del 07/06/2016, versione italiana)"


@dataclass(frozen=True)
class TrattatoUE:
    chiave: str          # collezione «Lex fonti: <chiave>»
    celex: str           # «12016E/TXT»
    sigla: str           # «TFUE»
    titolo: str
    ultimo: int          # ultimo articolo atteso

    @property
    def urn(self) -> str:
        return f"urn:nir:unione.europea:trattato:{DATA_VERSIONE};{self.chiave}"

    @property
    def url(self) -> str:
        return URL_EURLEX.format(celex=self.celex)

    @property
    def uri_pubblicazioni(self) -> str:
        return URI_PUBBLICAZIONI.format(celex=self.celex.replace("/", "%2F"))


TRATTATI: tuple[TrattatoUE, ...] = (
    TrattatoUE("tue", "12016M/TXT", "TUE", "Trattato sull'Unione europea (versione consolidata)", 55),
    TrattatoUE("tfue", "12016E/TXT", "TFUE", "Trattato sul funzionamento dell'Unione europea (versione consolidata)", 358),
    TrattatoUE("carta_ue", "12016P/TXT", "Carta UE", "Carta dei diritti fondamentali dell'Unione europea", 54),
)
PER_CHIAVE = {t.chiave: t for t in TRATTATI}
PER_CELEX = {t.celex: t for t in TRATTATI}

_SEZIONI = {"ti-section-1", "ti-section-2"}
_FINE_RE = re.compile(r"^(?:IN FEDE DI CHE|Fatto a\s)")


def dividi_trattato(html: bytes | str, trattato: TrattatoUE) -> AttoUE:
    """Articoli del trattato (o della Carta) dal primo «Articolo 1» al primo titolo di documento successivo."""
    atto = AttoUE(titolo=trattato.titolo, data_atto=DATA_VERSIONE, tipo="UE", numero=trattato.chiave,
                  anno=DATA_VERSIONE[:4], formato="vecchio")
    corrente: ArticoloUE | None = None
    corpo: list[str] = []
    attesa_rubrica = False
    iniziato = False

    def chiudi() -> None:
        nonlocal corrente, corpo
        if corrente is not None:
            corrente.righe = _unisci_etichette(corpo)
            atto.articoli.append(corrente)
        corrente, corpo = None, []

    for riga in righe_documento(html):
        testo = riga.testo
        numero = _numero_articolo(testo) if "ti-art" in riga.classi else None
        if numero is not None:
            if iniziato and numero == "1":
                break  # un nuovo «Articolo 1»: protocollo o atto successivo nello stesso fascicolo della GUUE
            chiudi()
            atto.intestazioni += 1
            corrente, attesa_rubrica, iniziato = ArticoloUE(numero=numero, rubrica=""), True, True
            continue
        if not iniziato:
            continue
        if "doc-ti" in riga.classi or "separator" in riga.classi or _FINE_RE.match(testo):
            break
        if riga.classi & _SEZIONI or _DIVISIONE_TESTO_RE.match(testo):
            chiudi()
            attesa_rubrica = False
            continue
        if corrente is None:
            continue
        if attesa_rubrica:
            attesa_rubrica = False
            if "sti-art" in riga.classi and not testo.startswith("(ex "):
                corrente.rubrica = testo
                continue
        corpo.append(testo)
    chiudi()
    return atto


def controlla_trattato(atto: AttoUE, trattato: TrattatoUE) -> list[str]:
    """Controlli di ``ue_regolamenti.controlla`` e numero dell'ultimo articolo atteso."""
    errori = controlla(atto)
    ultimo = max((int(re.match(r"\d+", a.numero).group(0)) for a in atto.articoli), default=0)
    if ultimo != trattato.ultimo:
        errori.append(f"ultimo articolo {ultimo}, atteso {trattato.ultimo}")
    return errori


def righe_jsonl(atto: AttoUE, trattato: TrattatoUE, *, raccolto_il: str) -> list[dict[str, Any]]:
    """Righe nel formato di ``lex.normativa.consultazione.importa_fonti``."""
    return [{
        "chiave": trattato.chiave, "atto": trattato.sigla, "articolo": art.numero, "rubrica": art.rubrica,
        "testo": art.testo, "titolo_atto": f"{trattato.titolo}. [GUUE C 202 del 07/06/2016]",
        "data_atto": DATA_VERSIONE, "urn": trattato.urn, "vigenza": "VIGENTE", "fonte_testo": FONTE_TESTO,
        "url": trattato.url, "consolidato_al": DATA_VERSIONE, "raccolto_il": raccolto_il,
        "provenienza_integrazione": {"celex": trattato.celex, "uri_pubblicazioni": trattato.uri_pubblicazioni,
                                     "vigenza_richiesta": raccolto_il},
    } for art in atto.articoli]


def collegamento_eurlex(urn: str) -> str:
    """Pagina EUR-Lex dell'atto UE della biblioteca: trattati per CELEX, regolamenti «3AAAAR NNNN» dall'URN."""
    urn = str(urn or "")
    if ":unione.europea:trattato:" in urn:
        trattato = PER_CHIAVE.get(urn.rsplit(";", 1)[-1])
        return trattato.url if trattato else ""
    m = re.match(r"urn:nir:unione\.europea:regolamento:(\d{4})-\d{2}-\d{2};(\d+)$", urn)
    return URL_EURLEX.format(celex=f"3{m.group(1)}R{int(m.group(2)):04d}") if m else ""


__all__ = ["TRATTATI", "collegamento_eurlex", "TrattatoUE", "PER_CELEX", "PER_CHIAVE", "controlla_trattato", "dividi_trattato", "righe_jsonl"]
