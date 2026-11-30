"""Forma unica di un risultato e unione dei doppioni, dentro una fonte e fra fonti diverse.

Ogni risultato porta la sua ``chiave``: lo stesso atto (data e numero), la stessa sentenza (corte, numero, anno) o lo
stesso documento di prassi hanno la stessa chiave in qualsiasi archivio. Due risultati con la stessa chiave diventano
uno solo, con l'elenco delle fonti che lo contengono: l'avvocato vede una voce, Lex cita una voce con tutte le fonti.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any, Iterable

TIPI = ("norme", "sentenze", "prassi", "gazzetta", "schede", "modelli")
ETICHETTE_TIPI = {
    "norme": "Norme",
    "sentenze": "Sentenze",
    "prassi": "Prassi",
    "gazzetta": "Gazzetta Ufficiale",
    "schede": "Schede di istituto",
    "modelli": "Modelli d'atto",
}


@dataclass
class Fonte:
    nome: str            # «Testi vigenti (Normattiva)», «Corte di cassazione — SentenzeWeb»
    link: str = ""       # indirizzo ufficiale o pagina interna


@dataclass
class Risultato:
    tipo: str                    # uno di TIPI
    chiave: str                  # identità per i doppioni
    titolo: str
    estremi: str = ""            # «D.Lgs. 30/04/1992, n. 285», «Cass. civ., sez. III, n. 1234/2023»
    data: str = ""               # gg/mm/aaaa
    anno: str = ""
    corte: str = ""              # «cassazione», «consulta», «amministrativa», «merito»
    brano: str = ""
    link: str = ""               # pagina interna dove leggerlo per intero
    link_ufficiale: str = ""
    fonti: list[Fonte] = field(default_factory=list)
    dettagli: dict[str, Any] = field(default_factory=dict)
    punteggio: float = 0.0

    def come_dizionario(self) -> dict[str, Any]:
        dati = asdict(self)
        dati["fonti"] = [asdict(f) for f in self.fonti]
        dati["brano"] = senza_codici_fiscali(dati["brano"])
        if self.tipo != "norme":
            # Il testo degli articoli arriva già nella lettura preparata di «Codici e leggi», uguale a quello di Lex.
            dati["brano"] = leggibile(dati["brano"])
        dati["titolo"] = leggibile(_SEGNI_MODIFICA.sub("", dati["titolo"]))
        dati["estremi"] = leggibile(dati["estremi"])
        return dati


# Segni di Normattiva per le parti modificate («((Diritto del minore ad una famiglia))»): nei titoli non servono.
_SEGNI_MODIFICA = re.compile(r"\(\(\s*|\s*\)\)")
# Parole attaccate nei testi estratti da SentenzeWeb e dalla Gazzetta: «dalConsigliere», «Farolfi.Numero».
_ATTACCATE = re.compile(r"(?<=[a-zàèéìòù]{2})(?=[A-Z][a-zàèéìòù]{2,})")
_PUNTO_ATTACCATO = re.compile(r"(?<=[a-zàèéìòù]{3}[.;:])(?=[A-Z][a-zàèéìòù]{2,})")


def leggibile(testo: str) -> str:
    """Testo pronto da leggere: accenti al posto degli apostrofi di Normattiva («modalita'» → «modalità»), uno spazio
    fra le parole attaccate dall'estrazione («dalConsigliere» → «dal Consigliere»). Le parole non cambiano."""
    if not testo:
        return testo
    from lex.normativa.presentazione_articolo import _accenti

    testo = _PUNTO_ATTACCATO.sub(" ", _ATTACCATE.sub(" ", str(testo)))
    return _accenti(testo)


# Codice fiscale delle persone fisiche (DM 23/12/1976; omocodia: cifre sostituite da L M N P Q R S T U V), con
# l'eventuale etichetta che lo precede («c.f.», «cod. fisc.», «codice fiscale»).
_CODICE_FISCALE = re.compile(
    r"(?:\b(?:c\.\s?f\.|cod\.\s?fisc\.|codice\s+fiscale)\s*:?\s*)?"
    r"(?<![A-Za-z0-9])[A-Z]{6}[0-9LMNPQRSTUV]{2}[ABCDEHLMPRST][0-9LMNPQRSTUV]{2}[A-Z][0-9LMNPQRSTUV]{3}[A-Z](?![A-Za-z0-9])",
    re.IGNORECASE)


def senza_codici_fiscali(testo: str) -> str:
    """I brani mostrati non riportano codici fiscali (dati personali delle parti e dei difensori, art. 52 d.lgs.
    196/2003 e art. 5 GDPR, minimizzazione): al loro posto «[c.f. omesso]»."""
    return _CODICE_FISCALE.sub("[c.f. omesso]", str(testo or "")) if testo else testo


def data_italiana(valore: Any) -> str:
    """«2023-03-25», «2023-03-25T10:00» → «25/03/2023»; «25/03/2023» resta; un anno solo resta anno."""
    testo = str(valore or "").strip()
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", testo)
    if m:
        return f"{m.group(3)}/{m.group(2)}/{m.group(1)}"
    m = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})", testo)
    if m:
        return f"{int(m.group(1)):02d}/{int(m.group(2)):02d}/{m.group(3)}"
    return testo if re.fullmatch(r"\d{4}", testo) else ""


def chiave_atto(data_atto: str, numero: Any) -> str:
    """Stesso atto in biblioteca e in Gazzetta: data dell'atto e numero."""
    numero = str(numero or "").strip().lstrip("0")
    return f"atto:{str(data_atto or '')[:10]}:{numero}" if data_atto and numero else ""


def chiave_sentenza(corte: str, numero: Any, anno: Any, sede: str = "") -> str:
    numero = re.sub(r"\D", "", str(numero or "")).lstrip("0")
    anno = str(anno or "")[:4]
    if corte == "amministrativa" and len(numero) == 9 and numero.startswith(anno):
        numero = numero[4:].lstrip("0")  # OpenGA: «202601456» → «1456»
    return f"sentenza:{corte}:{sede}:{numero}:{anno}" if numero and anno else ""


def unisci(risultati: Iterable[Risultato]) -> list[Risultato]:
    """Un solo risultato per chiave, con le fonti di tutti; resta il più ricco (brano e link più completi)."""
    uniti: dict[str, Risultato] = {}
    ordine: list[str] = []
    for r in risultati:
        chiave = r.chiave or f"{r.tipo}:{len(ordine)}:{r.titolo}"
        presente = uniti.get(chiave)
        if presente is None:
            uniti[chiave] = r
            ordine.append(chiave)
            continue
        principale, altro = (presente, r) if _ricchezza(presente) >= _ricchezza(r) else (r, presente)
        nomi = {f.nome for f in principale.fonti}
        principale.fonti.extend(f for f in altro.fonti if f.nome not in nomi)
        principale.link_ufficiale = principale.link_ufficiale or altro.link_ufficiale
        principale.link = principale.link or altro.link
        principale.brano = principale.brano or altro.brano
        principale.data = principale.data or altro.data
        principale.punteggio = max(principale.punteggio, altro.punteggio)
        for nome, valore in altro.dettagli.items():
            principale.dettagli.setdefault(nome, valore)
        uniti[chiave] = principale
    return [uniti[c] for c in ordine]


def _ricchezza(r: Risultato) -> int:
    return len(r.brano) + (200 if r.link else 0) + (100 if r.link_ufficiale else 0) + (300 if r.tipo == "norme" else 0)


__all__ = ["ETICHETTE_TIPI", "Fonte", "Risultato", "TIPI", "chiave_atto", "chiave_sentenza", "data_italiana", "senza_codici_fiscali", "unisci"]
