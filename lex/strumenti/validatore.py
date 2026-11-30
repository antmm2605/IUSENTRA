"""Validatore delle chiamate proposte dal modello piccolo, sulla mappa degli strumenti.

Una chiamata del modello si usa solo se è eseguibile così com'è sulla mappa (``mappa.json``):

- forma: un oggetto con ``nome`` (testo) e ``parametri`` (oggetto, anche assente);
- lo strumento esiste; per ``calcolo`` esiste anche il calcolatore;
- i parametri sono quelli ammessi dallo strumento (e i campi quelli dichiarati dal calcolatore), con il loro tipo e
  formato: date gg/mm/aaaa esistenti, interi, numeri, vero/falso, scelte fra i valori ammessi, atti normativi
  riconosciuti; i parametri obbligatori ci sono;
- ``fascicolo: "corrente"`` solo se un fascicolo è aperto (la mappa lo vieta altrimenti).

Una chiamata non valida si **scarta** con i suoi motivi: non si indovina che cosa il modello volesse dire. Si
correggono solo le forme certe, una per una, e la correzione resta scritta nel risultato:

- data ISO ``aaaa-mm-gg`` (anche con l'ora) di un giorno esistente → ``gg/mm/aaaa``;
- intero scritto come testo di sole cifre (``"27"``) → 27; numero scritto come testo di sole cifre, eventualmente con
  la virgola decimale e il simbolo dell'euro (``"2400"``, ``"2400,50 €"``) → numero; ``"2.400"`` o ``"2,400"`` restano
  ambigui (migliaia o decimali?) e si scartano;
- vero/falso scritto come ``"true"``/``"false"`` → booleano;
- scelta ammessa scritta con maiuscole o spazi diversi (``"Divisione"`` → ``"divisione"``), solo se corrisponde a un
  unico valore ammesso.

Il controllo finale è sempre ``mappa.valida_chiamata`` sulla chiamata corretta: il validatore non è più largo della mappa.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from .mappa import mappa, strumento, valida_chiamata

_ISO = re.compile(r"^(\d{4})-(\d{2})-(\d{2})(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?$")
_INTERO = re.compile(r"^[+-]?\d+$")
_NUMERO = re.compile(r"^([+-]?\d+)(?:,(\d+))?$")


@dataclass
class Esito:
    """Esito della validazione di una chiamata: ``chiamata`` è None se scartata (``errori`` dice perché)."""

    originale: Any
    chiamata: dict[str, Any] | None = None
    errori: list[str] = field(default_factory=list)
    correzioni: list[str] = field(default_factory=list)

    @property
    def valida(self) -> bool:
        return self.chiamata is not None

    def to_dict(self) -> dict[str, Any]:
        return {"originale": self.originale, "chiamata": self.chiamata, "errori": self.errori, "correzioni": self.correzioni}


def _data_iso(valore: Any) -> str | None:
    m = _ISO.match(valore.strip()) if isinstance(valore, str) else None
    if not m:
        return None
    try:
        giorno = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None
    return giorno.strftime("%d/%m/%Y")


def _intero(valore: Any) -> int | None:
    if isinstance(valore, str) and _INTERO.match(valore.strip()):
        return int(valore.strip())
    return None


def _numero(valore: Any) -> int | float | None:
    if not isinstance(valore, str):
        return None
    testo = re.sub(r"\s*(?:€|euro|eur)\s*$", "", valore.strip(), flags=re.IGNORECASE)
    testo = re.sub(r"^(?:€|euro|eur)\s*", "", testo, flags=re.IGNORECASE)
    m = _NUMERO.match(testo)
    if not m:
        return None
    return float(f"{m.group(1)}.{m.group(2)}") if m.group(2) else int(m.group(1))


def _booleano(valore: Any) -> bool | None:
    if isinstance(valore, str) and valore.strip().lower() in ("true", "false"):
        return valore.strip().lower() == "true"
    return None


def _scelta(valore: Any, ammessi: list[str]) -> str | None:
    if not isinstance(valore, str) or valore in ammessi:
        return None
    chiave = " ".join(valore.lower().split())
    trovati = [v for v in ammessi if " ".join(v.lower().split()) == chiave]
    return trovati[0] if len(trovati) == 1 else None


def _correggi(tipo: str, valore: Any, ammessi: list[str] | None, dove: str, correzioni: list[str]) -> Any:
    """Il valore corretto se la forma è certa, altrimenti il valore così com'è (lo giudica poi la mappa)."""
    nuovo = None
    if tipo in ("data", "date"):
        nuovo = _data_iso(valore)
        motivo = "data in formato ISO convertita in gg/mm/aaaa"
    elif tipo == "intero":
        nuovo = _intero(valore)
        motivo = "intero scritto come testo convertito in numero"
    elif tipo == "number":
        nuovo = _numero(valore)
        motivo = "importo/numero scritto come testo (solo cifre) convertito in numero"
    elif tipo == "booleano":
        nuovo = _booleano(valore)
        motivo = "vero/falso scritto come testo convertito"
    elif tipo in ("scelta", "select") and ammessi:
        nuovo = _scelta(valore, ammessi)
        motivo = "scelta ammessa scritta con maiuscole o spazi diversi"
    if nuovo is None:
        return valore
    correzioni.append(f"{dove}: {motivo} («{valore}» → «{nuovo}»)")
    return nuovo


def valida(chiamata: Any, *, fascicolo_aperto: bool = False) -> Esito:
    """Valida una chiamata proposta (dict con ``nome`` e ``parametri``); corregge solo le forme certe."""
    esito = Esito(originale=chiamata)
    if not isinstance(chiamata, dict):
        esito.errori.append("la chiamata non è un oggetto JSON {nome, parametri}")
        return esito
    nome, parametri = chiamata.get("nome"), chiamata.get("parametri", {})
    altre = sorted(set(chiamata) - {"nome", "parametri"})
    if altre:
        esito.errori.append(f"chiavi non previste nella chiamata: {', '.join(altre)}")
    if not isinstance(nome, str) or not nome.strip():
        esito.errori.append("manca il nome dello strumento")
        return esito
    if parametri is None:
        parametri = {}
    if not isinstance(parametri, dict):
        esito.errori.append("i parametri non sono un oggetto JSON")
        return esito
    voce = strumento(nome)
    if voce is None:
        esito.errori.append(f"strumento «{nome}» inesistente")
        return esito
    corretti: dict[str, Any] = {}
    for p, valore in parametri.items():
        spec = voce["parametri"].get(p)
        if spec is None:
            corretti[p] = valore  # lo segnala valida_chiamata
            continue
        corretti[p] = _correggi(spec["tipo"], valore, spec.get("valori"), p, esito.correzioni)
    if nome == "calcolo" and isinstance(corretti.get("campi"), dict):
        calc = mappa()["calcolatori"].get(str(corretti.get("strumento")))
        if calc is not None:
            campi = {}
            for c, valore in corretti["campi"].items():
                spec = calc["campi"].get(c)
                campi[c] = valore if spec is None else _correggi(spec["tipo"], valore, spec.get("valori"), f"campi.{c}",
                                                                 esito.correzioni)
                if spec is not None and spec["tipo"] in ("text", "textarea") and not isinstance(campi[c], str):
                    esito.errori.append(f"campo «{c}»: non è un testo")
            corretti["campi"] = campi
    elif nome == "calcolo" and "campi" in corretti and corretti["campi"] is not None:
        esito.errori.append("campi: non è un oggetto")
    esito.errori += valida_chiamata(nome, corretti)
    if not fascicolo_aperto and str(corretti.get("fascicolo", "")).strip().lower() == "corrente":
        esito.errori.append("«fascicolo: corrente» senza un fascicolo aperto")
    if esito.errori:
        esito.correzioni = []
        return esito
    esito.chiamata = {"nome": nome, "parametri": corretti}
    return esito


def valida_tutte(chiamate: Any, *, fascicolo_aperto: bool = False) -> tuple[list[dict[str, Any]], list[Esito]]:
    """Le chiamate valide (corrette solo nelle forme certe, senza doppioni) e tutti gli esiti, scartate comprese."""
    if not isinstance(chiamate, list):
        esito = Esito(originale=chiamate, errori=["la risposta non è una lista di chiamate"])
        return [], [esito]
    valide, esiti, viste = [], [], set()
    for c in chiamate:
        esito = valida(c, fascicolo_aperto=fascicolo_aperto)
        esiti.append(esito)
        if esito.valida:
            impronta = repr(sorted(esito.chiamata["parametri"].items(), key=lambda kv: kv[0])) + esito.chiamata["nome"]
            if impronta not in viste:
                viste.add(impronta)
                valide.append(esito.chiamata)
    return valide, esiti


__all__ = ["Esito", "valida", "valida_tutte"]
