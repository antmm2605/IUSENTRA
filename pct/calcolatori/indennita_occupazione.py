"""Indennità per la ritardata restituzione dell'immobile locato (art. 1591 c.c.).

Base normativa (archivio Normattiva del software, aggiornamento del 29/04/2026, consultato il 30/11/2026):
- art. 1591 c.c.: il conduttore in mora a restituire la cosa è tenuto a dare al locatore il corrispettivo convenuto
  fino alla riconsegna, salvo l'obbligo di risarcire il maggior danno.

Il calcolo è aritmetico e trasparente: corrispettivo mensile convenuto per ogni mese intero di occupazione, dal
giorno di inizio della mora a quello della riconsegna compresi, e per la frazione finale il corrispettivo mensile
diviso per i giorni del mese in cui la frazione comincia, moltiplicato per i giorni occupati. Dal totale si tolgono le
somme già versate. Il maggior danno non si calcola: va allegato e provato dal locatore. La data di inizio della mora è
un dato del caso (di regola il giorno successivo alla cessazione del contratto o alla data fissata per il rilascio) e
la indica l'avvocato.
"""
from __future__ import annotations

from calendar import monthrange
from datetime import date, timedelta
from typing import Any, Dict, List, Mapping

from pct.calcolatori._base import fmt_date_it, fmt_eur, parse_date, safe_float
from pct.calcolatori._computo_termini import fonte
from pct.ora_italiana import oggi_roma

# Tetti di sicurezza sui dati inseriti: nessuna occupazione di un immobile locato dura oltre cinquant'anni e nessun
# canone mensile supera un miliardo di euro; oltre, il dato è un errore di battitura e il calcolo non parte.
MASSIMO_GIORNI_OCCUPAZIONE = 50 * 366
MASSIMO_CANONE = 1_000_000_000.0
URL_1591 = "https://www.normattiva.it/uri-res/N2Ls?urn:nir:stato:regio.decreto:1942-03-16;262~art1591"


def _piu_mesi(giorno: date, mesi: int) -> date:
    """Lo stesso giorno ``mesi`` mesi dopo, o l'ultimo del mese se manca (calendario comune, art. 2963 c.c.)."""
    totale = giorno.month - 1 + mesi
    anno, mese = giorno.year + totale // 12, totale % 12 + 1
    return date(anno, mese, min(giorno.day, monthrange(anno, mese)[1]))


def periodo(inizio: date, riconsegna: date) -> tuple[int, int, date]:
    """Mesi interi, giorni residui (estremi compresi) e primo giorno della frazione finale.

    I mesi si contano sempre dal giorno iniziale (dal 31 gennaio: 28 o 29 febbraio, 31 marzo...), non a catena."""
    mesi = 0
    while _piu_mesi(inizio, mesi + 1) <= riconsegna + timedelta(days=1):
        mesi += 1
    cursore = _piu_mesi(inizio, mesi)
    return mesi, (riconsegna - cursore).days + 1, cursore


def calcola(payload: Mapping[str, Any]) -> Dict[str, Any]:
    canone = safe_float(payload.get("locc_canone_mensile"))
    if canone <= 0:
        raise ValueError("Indica il corrispettivo mensile convenuto (l'ultimo canone dovuto, con gli aggiornamenti).")
    inizio = parse_date(payload.get("locc_data_inizio_mora"))
    if inizio is None:
        raise ValueError("Indica il giorno dal quale il conduttore è in mora nella restituzione dell'immobile.")
    riconsegna = parse_date(payload.get("locc_data_riconsegna"))
    in_corso = riconsegna is None
    if in_corso:
        riconsegna = oggi_roma()
    if riconsegna < inizio:
        raise ValueError("La riconsegna non può precedere l'inizio della mora.")
    if (riconsegna - inizio).days > MASSIMO_GIORNI_OCCUPAZIONE:
        raise ValueError("Il periodo di occupazione supera i cinquant'anni: controlla le date di inizio della mora e di "
                         "riconsegna.")
    if canone > MASSIMO_CANONE:
        raise ValueError("Il corrispettivo mensile indicato è fuori misura: controlla l'importo.")
    versato = safe_float(payload.get("locc_importi_versati"))
    if versato < 0:
        raise ValueError("Le somme versate non possono essere negative.")

    mesi, giorni, inizio_frazione = periodo(inizio, riconsegna)
    giorni_mese = monthrange(inizio_frazione.year, inizio_frazione.month)[1]
    quota_mesi = round(canone * mesi, 2)
    quota_giorni = round(canone * giorni / giorni_mese, 2) if giorni else 0.0
    totale = round(quota_mesi + quota_giorni, 2)
    residuo = round(totale - versato, 2)

    righe: List[Dict[str, Any]] = [{"voce": f"{mesi} mesi interi × {fmt_eur(canone)} €", "importo": quota_mesi}]
    if giorni:
        righe.append({"voce": f"{giorni} giorni su {giorni_mese} del mese di {fmt_date_it(inizio_frazione)[3:]}",
                      "importo": quota_giorni})
    note = [
        "Il conduttore in mora deve il corrispettivo convenuto fino alla riconsegna, salvo il maggior danno (art. 1591 c.c.).",
        f"Periodo dal {fmt_date_it(inizio)} al {fmt_date_it(riconsegna)}, estremi compresi.",
        "La frazione di mese è calcolata sui giorni effettivi del mese in cui comincia.",
    ]
    avvisi = [
        "Il maggior danno (per esempio un canone di mercato più alto o una vendita persa) va allegato e provato dal "
        "locatore: non è calcolato.",
        "Gli interessi sulle somme dovute si calcolano a parte con il calcolatore degli interessi.",
    ]
    if in_corso:
        avvisi.insert(0, f"Riconsegna non indicata: il calcolo arriva a oggi, {fmt_date_it(riconsegna)}, e cresce finché "
                         "l'immobile non è restituito.")
    return {
        "canone_mensile_convenuto": canone,
        "data_inizio_mora": fmt_date_it(inizio),
        "data_riconsegna": fmt_date_it(riconsegna),
        "riconsegna_avvenuta": not in_corso,
        "mesi_interi": mesi,
        "giorni_residui": giorni,
        "totale_dovuto_per_occupazione": totale,
        "importo_gia_versato": versato,
        "residuo_da_pagare": residuo,
        "prospetto": righe,
        "notes": note,
        "warnings": avvisi,
        "sources": [fonte("Art. 1591 c.c.", URL_1591, "29/04/2026")],
    }


__all__ = ["calcola", "periodo"]
