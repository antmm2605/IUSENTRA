"""Atti del portale già acquisiti nel fascicolo.

Una busta telematica è un archivio con nomi di file univoci (D.M. 44/2011 art. 14 e Specifiche tecniche
DGSIA): nello stesso deposito lo stesso nome indica lo stesso file. Fuori dalla busta il nome resta un
ripiego per i soli cataloghi storici senza identificativi (regola del 03/12/2026): un atto identificato
può avere lo stesso nome di un altro già acquisito.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable

# Documenti scaricati da un portale telematico (l'acquisizione guidata registra PORTALE_TELEMATICO).
FONTI_PORTALE = frozenset({"PORTALE_TELEMATICO", "PST", "POLISWEB"})
_RIFERIMENTI = (
    ("id_documento", "id_documento_portale"),
    ("id_cat", "id_cat_portale"),
    ("id_repeatto", "id_repeatto_portale"),
    ("msg_id", "msg_id_portale"),
)
_NOMI = ("nome", "nome_originale", "nome_portale", "percorso")


def _testo(valore: Any) -> str:
    return str(valore if valore is not None else "").strip()


def chiave_nome(valore: Any) -> str:
    """Nome confrontabile: minuscolo, senza punteggiatura, la copia firmata vale come l'originale."""
    grezzo = _testo(valore).lower()
    if grezzo.endswith(".pdf.p7m"):
        grezzo = grezzo[:-4]
    elif grezzo.endswith(".p7m") and ".pdf" not in grezzo:
        grezzo = grezzo[:-4]
    return re.sub(r"[^a-z0-9]+", "", grezzo)


def riferimenti_riga(riga: dict[str, Any]) -> frozenset[tuple[str, str]]:
    """Identificativi ministeriali di una riga del catalogo del portale."""
    valori = (
        ("id_documento", riga.get("id_documento") or riga.get("id_documento_portale")),
        ("id_cat", riga.get("id_cat")),
        ("id_repeatto", riga.get("id_repeatto")),
        ("msg_id", riga.get("msg_id")),
    )
    return frozenset((campo, _testo(valore)) for campo, valore in valori if _testo(valore))


def riferimenti_documento(doc: Any) -> frozenset[tuple[str, str]]:
    """Identificativi ministeriali salvati sul documento del fascicolo."""
    return frozenset(
        (campo, valore) for campo, attributo in _RIFERIMENTI if (valore := _testo(getattr(doc, attributo, "")))
    )


def impronta_riga(riga: dict[str, Any]) -> str:
    return _testo(riga.get("sha256") or riga.get("hash_sha256") or riga.get("hash")).lower()


@dataclass(frozen=True)
class _Locale:
    id: str
    deposito: str
    riferimenti: frozenset[tuple[str, str]]
    impronte: frozenset[str]
    nomi: frozenset[str]


def _locale(doc: Any) -> _Locale:
    return _Locale(
        id=_testo(getattr(doc, "id", "")),
        deposito=_testo(getattr(doc, "id_deposito_pct", "")),
        riferimenti=riferimenti_documento(doc),
        impronte=frozenset(
            impronta for campo in ("hash_contenuto_sha256", "hash_sha256")
            if (impronta := _testo(getattr(doc, campo, "")).lower())
        ),
        nomi=frozenset(chiave for campo in _NOMI if (chiave := chiave_nome(getattr(doc, campo, "")))),
    )


class DocumentiAcquisiti:
    """Riconosce, fra i documenti del fascicolo, quello che corrisponde a una riga del catalogo del portale."""

    def __init__(self, documenti: Iterable[Any]):
        self._locali = tuple(_locale(doc) for doc in documenti or ())

    def documento_di(self, riga: Any, id_deposito_pct: Any = "") -> str:
        """Id del documento del fascicolo che corrisponde alla riga, oppure stringa vuota."""
        if not isinstance(riga, dict):
            return ""
        if collegato := _testo(riga.get("local_doc_id")):
            return collegato
        riferimenti = riferimenti_riga(riga)
        impronta = impronta_riga(riga)
        nome = chiave_nome(riga.get("nome"))
        deposito = _testo(id_deposito_pct)
        criteri = (
            lambda locale: bool(riferimenti & locale.riferimenti),
            lambda locale: bool(impronta) and impronta in locale.impronte,
            lambda locale: bool(nome and deposito) and locale.deposito == deposito and nome in locale.nomi,
            lambda locale: bool(nome) and not riferimenti and nome in locale.nomi,
        )
        for criterio in criteri:
            if trovato := next((locale.id for locale in self._locali if criterio(locale)), ""):
                return trovato
        return ""


def documento_dal_portale(doc: Any, depositi_del_portale: Iterable[str] = ()) -> bool:
    """Documento del fascicolo scaricato da un portale telematico.

    Vale la provenienza registrata, un identificativo ministeriale, il nome del portale o il collegamento
    a un deposito censito dal catalogo del portale. Il nome originale di un file caricato dallo studio
    non basta.
    """
    if _testo(getattr(doc, "fonte_documento", "")).upper() in FONTI_PORTALE:
        return True
    if riferimenti_documento(doc) or _testo(getattr(doc, "nome_portale", "")):
        return True
    deposito = _testo(getattr(doc, "id_deposito_pct", ""))
    return bool(deposito) and deposito in set(depositi_del_portale)
