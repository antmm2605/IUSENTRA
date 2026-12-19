"""Pronunce dalla fonte ufficiale: Corte costituzionale (dati aperti).

Il sito www.cortecostituzionale.it protegge le pagine con una verifica anti-robot: non si forza. La Corte pubblica
però l'archivio completo delle pronunce come **dati aperti** (https://dati.cortecostituzionale.it, licenza CC BY-SA
3.0), aggiornato ogni giorno: si scarica il file ufficiale del periodo (una volta sola finché non cambia: il sito
risponde «non modificato») e si legge la pronuncia con lo stesso lettore dell'importazione settimanale
(``pct/corte_costituzionale_opendata.py``).

Non collegate qui (vedi ``NON_COLLEGATE``): Corte di cassazione e giustizia amministrativa.
"""
from __future__ import annotations

import os
from pathlib import Path

from .documento import Documento, NonTrovato
from .rete import ClienteCortese, FonteNonRaggiungibile
from .richiesta import Richiesta

# Fonti riconosciute nella domanda ma non interrogabili su richiesta, con il motivo detto all'avvocato.
NON_COLLEGATE = {
    "cassazione": ("il servizio SentenzeWeb della Corte di cassazione si legge solo con il certificato della "
                   "connessione configurato per l'alimentazione dell'archivio, che gira per conto suo"),
    "amministrativa": ("il sito della giustizia amministrativa vieta la lettura automatica delle pagine di ricerca "
                       "(robots.txt); le decisioni arrivano nell'archivio dall'alimentazione dei dati aperti"),
}


def _cartella() -> Path:
    radice = os.environ.get("LEX_RICERCA_UFFICIALE_DIR") or os.path.join(
        os.environ.get("PCT_DATA_ROOT") or os.environ.get("PCT_DATA_DIR") or "/data", "fonti", "ricerca_ufficiale")
    return Path(radice)


def _file_periodo(rete: ClienteCortese, periodo: str) -> Path:
    from pct.corte_costituzionale_opendata import nome_file_pronunce, url_pronunce

    cartella = _cartella()
    cartella.mkdir(parents=True, exist_ok=True)
    percorso, segno = cartella / nome_file_pronunce(periodo), cartella / (nome_file_pronunce(periodo) + ".etag")
    intestazioni = {}
    if percorso.is_file() and segno.is_file():
        intestazioni["If-None-Match"] = segno.read_text(encoding="utf-8").strip()
    try:
        risposta = rete.get(url_pronunce(periodo), intestazioni=intestazioni, massimo=40, limite=200 * 1024 * 1024,
                            ammessi=(200, 304))
    except FonteNonRaggiungibile:
        if percorso.is_file():
            return percorso          # il sito non risponde: vale la copia ufficiale già scaricata
        raise
    if int(risposta.status_code) == 200:
        provvisorio = percorso.with_suffix(".parziale")
        provvisorio.write_bytes(risposta.content)
        provvisorio.replace(percorso)
        segno.write_text(str(risposta.headers.get("ETag") or ""), encoding="utf-8")
    elif not percorso.is_file():
        raise FonteNonRaggiungibile("i dati aperti della Corte costituzionale non sono stati scaricati")
    return percorso


def corte_costituzionale(richiesta: Richiesta, rete: ClienteCortese) -> Documento:
    from pct.corte_costituzionale_opendata import PERIODI, componi_record, leggi_pronunce, url_pronunce

    anno = int(richiesta.anno)
    periodo = next((p for p in PERIODI if int(p[:4]) <= anno and (p.endswith("oggi") or anno <= int(p[5:]))), "")
    if not periodo:
        raise NonTrovato("la Corte costituzionale non ha pronunce di quell'anno")
    percorso = _file_periodo(rete, periodo)
    pronuncia = next((p for p in leggi_pronunce(percorso, dal_anno=anno)
                      if str(p.get("anno_pronuncia")).strip() == richiesta.anno
                      and str(p.get("numero_pronuncia")).strip().lstrip("0") == richiesta.numero), None)
    record = componi_record(pronuncia) if pronuncia else None
    if not record or not record.get("testo_integrale"):
        raise NonTrovato("nei dati aperti della Corte costituzionale non c'è una pronuncia con questi estremi")
    return Documento(
        fonte="consulta", ente="Corte costituzionale", titolo=record["titolo"],
        tipo=str(record["tipo_provvedimento"]).capitalize(), numero=richiesta.numero, anno=richiesta.anno,
        data=record.get("data_deposito") or record.get("data_decisione") or "", url=record["url_pagina_ufficiale"],
        url_testo=url_pronunce(periodo), testo=record["testo_integrale"],
        versione="testo dei dati aperti della Corte costituzionale (dati.cortecostituzionale.it)",
        oggetto=record.get("principio_sintetico") or "",
        extra={"record": record, "dispositivo": record.get("principio_sintetico") or "", "ecli": record["ecli"]})


__all__ = ["NON_COLLEGATE", "corte_costituzionale"]
