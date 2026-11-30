"""Parametri di uno strumento già scelto, estratti dalla domanda con il codice deterministico (nessun modello).

Serve alle varianti che scelgono lo strumento per somiglianza (F, vicini più prossimi) o per voto (G): lo strumento
viene da lì, i parametri da qui. Prima si usano i parametri delle regole, se le regole hanno scelto lo stesso
strumento (stesso calcolatore); altrimenti si leggono dal testo con ``lex.strumenti.estrazione``. Un parametro
obbligatorio che il testo non dice rende la chiamata non eseguibile: si scarta (``None``), non si inventa.
"""
from __future__ import annotations

from typing import Any

from . import estrazione as ex
from .mappa import strumento
from .schema_vincolato import etichetta
from .validatore import valida

# Strumenti per cui le regole cercano sempre per argomento anche se «cerca» non è obbligatorio.
_CERCA_SEMPRE = {"giurisprudenza_cassazione_consulta", "giustizia_amministrativa", "prassi_ade_inps", "modelli_atto",
                 "aggiornamenti_normativi", "web_ufficiale", "pagine_software", "ricerca_studio"}


def _argomento(domanda: str) -> str:
    return ex.togli_cornice(ex.argomento(ex.normalizza(domanda))) or ex.argomento(ex.normalizza(domanda))


def _dal_testo(nome: str, domanda: str, fascicolo_aperto: bool) -> dict[str, Any] | None:
    voce = strumento(nome)
    if voce is None:
        return None
    spec = voce["parametri"]
    par: dict[str, Any] = {}
    if "fascicolo" in spec:
        pratica = ex.pratica_indicata(domanda)
        if pratica or fascicolo_aperto:
            par["fascicolo"] = pratica or "corrente"
    citato = ex.articolo_citato(domanda)
    if nome == "norma_testo_vigente":
        if not citato:
            return None
        par.update(articolo=citato[0], atto=citato[1])
        if ex.comma(domanda):
            par["comma"] = ex.comma(domanda)
    elif nome == "sentenze_per_norma":
        if not citato:
            return None
        par["norma"] = f"art. {citato[0]} {citato[1]}"
    elif nome == "giurisprudenza_cassazione_consulta":
        org = ex.organo(domanda)
        if org in ("cassazione", "consulta"):
            par["corte"] = org
    elif nome == "giustizia_amministrativa":
        org = ex.organo(domanda)
        if org in ("consiglio_di_stato", "tar", "cgars"):
            par["organo"] = org
    elif nome == "prassi_ade_inps" and ex.ente_prassi(domanda):
        par["ente"] = ex.ente_prassi(domanda)
    for p in ("cerca", "argomento", "procedura"):
        if p in spec and (spec[p].get("obbligatorio") or nome in _CERCA_SEMPRE and p == "cerca"):
            valore = _argomento(domanda)
            if valore:
                par[p] = valore
    date = ex.date_it(domanda)
    if date and "dal" in spec:
        par["dal"] = date[0]
        if len(date) > 1 and "al" in spec:
            par["al"] = date[1]
    return par


def chiamata_per(etichetta_scelta: str, domanda: str, fascicolo_aperto: bool,
                 regole: list[dict[str, Any]] | None = None) -> dict[str, Any] | None:
    """La chiamata eseguibile per l'etichetta («nome» o «calcolo:<id>»), o None se i parametri certi non bastano."""
    if regole is None:
        from .scelta import scegli

        regole = [c.to_dict() for c in scegli(domanda, fascicolo_aperto=fascicolo_aperto)]
    for c in regole:
        if etichetta(c) == etichetta_scelta:
            return c
    if etichetta_scelta.startswith("calcolo:"):
        from .scelta_calcoli import campi

        ident = etichetta_scelta.split(":", 1)[1]
        try:
            valori = campi(ident, domanda)
        except KeyError:
            return None
        chiamata = {"nome": "calcolo", "parametri": {"strumento": ident, **({"campi": valori} if valori else {})}}
    else:
        par = _dal_testo(etichetta_scelta, domanda, fascicolo_aperto)
        if par is None:
            return None
        chiamata = {"nome": etichetta_scelta, "parametri": par}
    esito = valida(chiamata, fascicolo_aperto=fascicolo_aperto)
    return esito.chiamata


__all__ = ["chiamata_per"]
