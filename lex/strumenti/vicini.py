"""Indice per significato degli esempi d'addestramento e variante **F** (vicini più prossimi).

Ogni esempio (domanda → strumenti attesi) si trasforma in un vettore con ``embeddinggemma`` di ollama; una domanda
nuova si confronta con tutti gli esempi (coseno) e lo strumento si sceglie per voto pesato dei vicini più simili.
I parametri non vengono dai vicini ma dal codice deterministico (``lex.strumenti.parametri``): la variante non
inventa nulla, al più sceglie uno strumento sbagliato. Contano prima gli esempi con lo stesso contesto (fascicolo
aperto o no); gli altri entrano solo a completare i vicini, con un quarto del peso. Se la somiglianza migliore è bassa o il voto è incerto, non sceglie (Lex propone le categorie).

L'indice si salva in cache (``LEX_STRUMENTI_INDICE_DIR``, predefinito ``~/.cache/iusentra-lex``) con l'impronta del
file d'esempi e del modello di embedding: si ricalcola solo se cambiano.
"""
from __future__ import annotations

import hashlib
import json
import os
import urllib.request
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .schema_vincolato import etichetta

MODELLO_EMBEDDING = "embeddinggemma:300m"
PREFISSO = "task: sentence similarity | query: "
_SEGNO_FASCICOLO = "[fascicolo aperto] "


def _embed(testi: list[str], url: str, modello: str, timeout: float = 60.0) -> list[list[float]]:
    corpo = json.dumps({"model": modello, "input": [PREFISSO + t for t in testi]}).encode()
    req = urllib.request.Request(url.rstrip("/") + "/api/embed", data=corpo, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())["embeddings"]


def esempi_da_file(file: Path) -> list[dict[str, Any]]:
    """Esempi da un file jsonl in formato chat (train_v7: system/user/assistant) o strutturato (domanda/strumenti)."""
    esempi = []
    for riga in file.read_text(encoding="utf-8").splitlines():
        if not riga.strip():
            continue
        e = json.loads(riga)
        if "messages" in e and "domanda" not in e:
            utente = next(m["content"] for m in e["messages"] if m["role"] == "user")
            risposta = json.loads(next(m["content"] for m in e["messages"] if m["role"] == "assistant"))
            fa = utente.startswith(_SEGNO_FASCICOLO)
            esempi.append({"domanda": utente[len(_SEGNO_FASCICOLO):] if fa else utente, "fascicolo_aperto": fa,
                           "strumenti": risposta.get("strumenti") or []})
        else:
            esempi.append({"domanda": e["domanda"], "fascicolo_aperto": bool((e.get("contesto") or {}).get("fascicolo_aperto")),
                           "strumenti": e.get("strumenti") or []})
    return esempi


@dataclass
class Vicino:
    somiglianza: float
    etichette: tuple[str, ...]
    fascicolo_aperto: bool
    domanda: str


class Indice:
    def __init__(self, esempi: list[dict[str, Any]], vettori: Any, *, url: str, modello: str = MODELLO_EMBEDDING):
        import numpy as np

        self.esempi = esempi
        v = np.asarray(vettori, dtype=np.float32)
        self.vettori = v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-9)
        self.url, self.modello = url, modello
        self.etichette = [tuple(etichetta(c) for c in e["strumenti"]) for e in esempi]
        self._memo: dict[tuple[str, bool, int], dict[str, Any]] = {}  # le varianti E, F e G chiedono lo stesso voto

    @classmethod
    def da_esempi(cls, file: Path, *, url: str = "http://127.0.0.1:11434", modello: str = MODELLO_EMBEDDING,
                  cartella_cache: Path | None = None) -> Indice:
        import numpy as np

        file = Path(file)
        impronta = hashlib.sha256(file.read_bytes() + modello.encode() + PREFISSO.encode()).hexdigest()[:16]
        cartella = cartella_cache or Path(os.environ.get("LEX_STRUMENTI_INDICE_DIR", Path.home() / ".cache" / "iusentra-lex"))
        cache = cartella / f"vicini_{file.stem}_{impronta}.npy"
        esempi = esempi_da_file(file)
        if cache.exists():
            vettori = np.load(cache)
        else:
            vettori = []
            for i in range(0, len(esempi), 64):
                vettori += _embed([e["domanda"] for e in esempi[i:i + 64]], url, modello)
            cartella.mkdir(parents=True, exist_ok=True)
            np.save(cache, np.asarray(vettori, dtype=np.float32))
        return cls(esempi, vettori, url=url, modello=modello)

    def vettore(self, domanda: str) -> Any:
        import numpy as np

        v = np.asarray(_embed([domanda], self.url, self.modello, timeout=10.0)[0], dtype=np.float32)
        return v / max(float(np.linalg.norm(v)), 1e-9)

    def vicini(self, domanda: str, fascicolo_aperto: bool, k: int = 10) -> list[Vicino]:
        import numpy as np

        simili = self.vettori @ self.vettore(domanda)
        migliori = np.argsort(-simili)[: k * 3]
        tutti = [Vicino(float(simili[i]), self.etichette[i], self.esempi[i]["fascicolo_aperto"], self.esempi[i]["domanda"])
                 for i in migliori if simili[i] > 0]
        # La stessa domanda con o senza fascicolo aperto chiede strumenti diversi: prima i vicini dello stesso contesto.
        stessi = [v for v in tutti if v.fascicolo_aperto == fascicolo_aperto]
        return (stessi + [v for v in tutti if v.fascicolo_aperto != fascicolo_aperto])[:k]

    def voto(self, domanda: str, fascicolo_aperto: bool, k: int = 10) -> dict[str, Any]:
        """Le etichette del primo strumento in ordine di voto, con la sequenza più votata per la vincitrice."""
        chiave = (domanda, fascicolo_aperto, k)
        if chiave in self._memo:
            return self._memo[chiave]
        if len(self._memo) > 256:
            self._memo.clear()
        self._memo[chiave] = risultato = self._voto(domanda, fascicolo_aperto, k)
        return risultato

    def _voto(self, domanda: str, fascicolo_aperto: bool, k: int) -> dict[str, Any]:
        vicini = self.vicini(domanda, fascicolo_aperto, k)
        punti: Counter[str] = Counter()
        sequenze: dict[str, Counter[tuple[str, ...]]] = defaultdict(Counter)
        for v in vicini:
            peso = v.somiglianza ** 4 * (1.0 if v.fascicolo_aperto == fascicolo_aperto else 0.25)
            primo = v.etichette[0] if v.etichette else ""
            punti[primo] += peso
            sequenze[primo][v.etichette] += peso
        totale = sum(punti.values()) or 1.0
        classifica = [(e, p / totale) for e, p in punti.most_common()]
        vincitrice = classifica[0][0] if classifica else ""
        return {"classifica": classifica, "sequenza": sequenze[vincitrice].most_common(1)[0][0] if vincitrice else (),
                "somiglianza_migliore": vicini[0].somiglianza if vicini else 0.0, "vicini": vicini}


# Soglie della variante F: sotto la somiglianza minima o con un voto troppo diviso non si sceglie. Un calcolatore
# sbagliato è l'errore più pericoloso: per un calcolatore serve un voto più netto (tarato sul banco interno del 25/11:
# a quota 0,7 i calcolatori sbagliati scendono da 10 a 2 su 400, gli strumenti giusti da 316 a 243).
SOMIGLIANZA_MINIMA = 0.55
QUOTA_MINIMA = 0.50
QUOTA_MINIMA_CALCOLATORE = 0.70


def variante_f(domanda: str, fascicolo_aperto: bool, config: Any) -> Any:
    from .parametri import chiamata_per
    from .varianti import Esito, _regole, non_riconosciuto

    esito = Esito()
    if config.vicini is None:
        esito.dettagli["vicini"] = "indice non disponibile: restano le regole"
        esito.chiamate = _regole(domanda, fascicolo_aperto)
        esito.origine = "regole" if esito.chiamate else "nessuna"
        return esito if esito.chiamate else non_riconosciuto(domanda, esito)
    try:
        voto = config.vicini.voto(domanda, fascicolo_aperto)
    except OSError as exc:  # ollama spento: le regole
        esito.dettagli["vicini"] = f"embedding non disponibile ({exc}): restano le regole"
        esito.chiamate = _regole(domanda, fascicolo_aperto)
        esito.origine = "regole" if esito.chiamate else "nessuna"
        return esito if esito.chiamate else non_riconosciuto(domanda, esito)
    esito.dettagli["voto_vicini"] = voto["classifica"][:3]
    esito.dettagli["somiglianza_migliore"] = round(voto["somiglianza_migliore"], 3)
    if not voto["classifica"] or voto["somiglianza_migliore"] < SOMIGLIANZA_MINIMA:
        return non_riconosciuto(domanda, esito)
    vincitrice, quota = voto["classifica"][0]
    if quota < (QUOTA_MINIMA_CALCOLATORE if vincitrice.startswith("calcolo:") else QUOTA_MINIMA):
        return non_riconosciuto(domanda, esito)
    if voto["classifica"][0][0] == "":  # i vicini dicono «nessuno strumento»
        return non_riconosciuto(domanda, esito)
    regole = _regole(domanda, fascicolo_aperto)
    chiamate = []
    for e in voto["sequenza"] or (voto["classifica"][0][0],):
        c = chiamata_per(e, domanda, fascicolo_aperto, regole)
        if c is not None and c not in chiamate:
            chiamate.append(c)
    if not chiamate:
        esito.dettagli["parametri"] = "i parametri certi non bastano per lo strumento votato"
        return non_riconosciuto(domanda, esito)
    esito.chiamate, esito.origine = chiamate[:3], "vicini"
    return esito


__all__ = ["MODELLO_EMBEDDING", "QUOTA_MINIMA", "QUOTA_MINIMA_CALCOLATORE", "SOMIGLIANZA_MINIMA", "Indice", "Vicino", "esempi_da_file", "variante_f"]
