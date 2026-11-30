"""Udienza attuale: rinvio espresso e termine delle note, con prova del passaggio."""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import replace

from .modello import Conclusione, Contraddizione, Udienza
from .testo import data_it, giorno, semplice

_RINVIO = re.compile(r"\b(?:rinvia|differisce|anticipa)\b")
_GIA_FISSATA = re.compile(r"\budienza\b.{0,30}\bgia fissata\b")


def udienze_attuali(udienze: list[Udienza], conclusioni: list[Conclusione]) -> tuple[list[Udienza], list[Contraddizione]]:
    """Non basta una seconda data: serve una disposizione di rinvio e un solo antecedente futuro.

    Il termine delle note viene dalle conclusioni gia calcolate, inclusi gli aggiustamenti del calendario;
    la data dell'udienza sostituita resta distinta. Nessuna modifica agli originali o all'agenda.
    """
    attuali: list[Udienza] = []
    passaggi: list[Contraddizione] = []
    per_atto = Counter(u.fonte.oggetto_id for u in udienze if u.fonte)
    for nuova in sorted(udienze, key=lambda u: (u.fonte.data if u.fonte else "", u.data)):
        fonte = nuova.fonte
        pronuncia = giorno(fonte.data) if fonte else None
        brano = semplice(fonte.brano) if fonte else ""
        if fonte and pronuncia and per_atto[fonte.oggetto_id] == 1 and _RINVIO.search(brano) and _GIA_FISSATA.search(brano):
            precedenti = [u for u in attuali if u.fonte and giorno(u.fonte.data)
                          and giorno(u.fonte.data) < pronuncia and giorno(u.data)
                          and giorno(u.data) >= pronuncia and u.data != nuova.data]
            if len(precedenti) == 1:
                vecchia = precedenti[0]
                attuali.remove(vecchia)
                passaggi.append(Contraddizione(
                    "udienza_superata", f"Udienza del {data_it(vecchia.data)} sostituita dal {data_it(nuova.data)}.",
                    True, "Il provvedimento successivo dispone espressamente il rinvio o l'anticipazione dell'unica udienza gia fissata.", fonte,
                ))
        attuali.append(nuova)
    risultato = []
    for udienza in attuali:
        date_note = {c.termine.scadenza for c in conclusioni if c.codice == "note_127ter" and c.termine
                     and c.termine.scadenza and c.letto and udienza.fonte
                     and c.letto.oggetto_id == udienza.fonte.oggetto_id and not c.dubbi}
        if udienza.modalita == "note_scritte" and len(date_note) == 1:
            effettiva = next(iter(date_note))
            if effettiva != udienza.data:
                passaggi.append(Contraddizione(
                    "udienza_sostituita_da_note", f"Il termine delle note del {data_it(effettiva)} vale come udienza.",
                    True, f"Il provvedimento sostituisce l'udienza del {data_it(udienza.data)}; art. 127-ter, ultimo comma, c.p.c.", udienza.fonte,
                ))
                udienza = replace(udienza, data_effettiva=effettiva)
        risultato.append(udienza)
    return sorted(risultato, key=lambda u: u.data_effettiva or u.data), passaggi
