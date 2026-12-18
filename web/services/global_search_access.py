"""Permessi e visibilità condivisi dalle ricerche HTTP dello studio.

Riusa la policy della ricerca diretta di Lex. Il callback viene applicato
dal repository prima della quota e degli snippet; non legge il contenuto dei
documenti e non conserva cache oltre la richiesta.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from functools import lru_cache
from typing import Any
from urllib.parse import quote

CATEGORIE_RICERCA = {
    "fascicolo": ("Fascicolo", "fascicoli.leggi"),
    "documento": ("Documento", "fascicoli.leggi"),
    "deposito": ("Deposito", "fascicoli.leggi"),
    "cliente": ("Cliente", "clienti.leggi"),
    "soggetto": ("Soggetto", "clienti.leggi"),
    "scadenza": ("Scadenza", "scadenziario.leggi"),
    "appuntamento": ("Appuntamento", "agenda.leggi"),
    "udienza": ("Udienza", "agenda.leggi"),
    "preventivo": ("Preventivo", "fatturazione.leggi"),
    "conferimento": ("Conferimento", "fatturazione.leggi"),
    "fattura": ("Fattura", "fatturazione.leggi"),
    "pagamento": ("Pagamento", "fatturazione.leggi"),
    "comunicazione": ("Comunicazione", "messaggi.leggi"),
    "pec": ("PEC", "messaggi.leggi"),
    "email": ("Email ordinaria", "messaggi.leggi"),
    "template_atto": ("Modello di atto", "fascicoli.leggi"),
    "legal_intelligence": ("Legal Intelligence", "fascicoli.leggi"),
}


def criteri_ricerca_studio(
    utente: Any,
) -> tuple[list[str], Callable[[dict[str, Any]], bool]]:
    from web.helpers import get_fascicoli, get_soggetti
    from web.services.clienti_visibilita import accesso_globale_clienti, clienti_condivisi_con_utente

    if utente is None:
        return [], lambda riga: False

    tipi = [tipo for tipo, (_, permesso) in CATEGORIE_RICERCA.items() if utente.ha_permesso(permesso)]
    globale = accesso_globale_clienti()
    condivisi = set() if globale else clienti_condivisi_con_utente()
    if condivisi and "cliente" not in tipi:
        tipi.append("cliente")
    ammessi = frozenset(tipi)

    @lru_cache(maxsize=1)
    def gestore_fascicoli():
        return get_fascicoli()

    @lru_cache(maxsize=1)
    def gestore_soggetti():
        return get_soggetti()

    @lru_cache(maxsize=128)
    def documenti_consultabili(fid):
        fascicolo = gestore_fascicoli().get(fid)
        if not fascicolo or (fascicolo.id_cliente and not globale and fascicolo.id_cliente not in condivisi):
            return None
        return frozenset(doc.id for doc in fascicolo.documenti if not doc.eliminato_il)

    @lru_cache(maxsize=128)
    def soggetto_consultabile(identificativo):
        soggetto = gestore_soggetti().get(identificativo)
        return bool(soggetto and (not soggetto.id_cliente or globale or soggetto.id_cliente in condivisi))

    def consultabile(riga):
        tipo = riga["entity_type"]
        if tipo not in ammessi:
            return False
        cliente = riga["client_id"] or (riga["entity_id"] if tipo == "cliente" else "")
        if cliente and not globale and cliente not in condivisi:
            return False
        if tipo == "soggetto" and not soggetto_consultabile(riga["entity_id"]):
            return False
        url = riga["source_url"]
        fid = riga["fascicolo_id"] or (riga["entity_id"] if tipo == "fascicolo" else "")
        if tipo in {"documento", "deposito"} and not fid:
            return False
        if fid:
            if not utente.ha_permesso("fascicoli.leggi"):
                return False
            documenti = documenti_consultabili(fid)
            if documenti is None:
                return False
            if tipo == "documento":
                prefisso, _, id_doc = riga["entity_id"].partition(":")
                if prefisso != fid or id_doc not in documenti:
                    return False
                url = f"/fascicoli/{quote(fid, safe='')}/documenti/{quote(id_doc, safe='')}/visualizza"
        if not re.match(r"^/(?!/)[^\\\r\n]*$", url):
            return False
        # Solo la copia normalizzata della riga corrente; nessuna scrittura SQL.
        riga["source_url"] = url
        return True

    return tipi, consultabile
