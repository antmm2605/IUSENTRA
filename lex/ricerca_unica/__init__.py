"""Motore unico della ricerca giuridica: la stessa porta per la pagina «Cerca norme, sentenze e prassi» e per Lex.

Uso::

    from lex.ricerca_unica import cerca
    esito = cerca("art. 186 codice della strada")
    esito["gruppi"]["norme"]["risultati"][0]   # l'articolo 186 del D.Lgs. 285/1992, con fonte e link Normattiva

``cerca(domanda, tipi=None, filtri=None)`` legge la domanda (nome o sigla del codice, estremi, articolo, corte, anno),
interroga in parallelo le fonti richieste e restituisce i risultati raggruppati per tipo:

- ``norme``: biblioteca normativa (testi vigenti Normattiva e raccolta «Codici e leggi»): l'atto, l'articolo cercato e,
  con ``con_testo=True``, il testo vigente con le note di aggiornamento consolidate;
- ``sentenze``: Cassazione (SentenzeWeb), Corte costituzionale e merito (archivio dello studio), giustizia
  amministrativa (testi archiviati e catalogo OpenGA);
- ``prassi``: circolari e risoluzioni dell'Agenzia delle Entrate, circolari e messaggi dell'INPS;
- ``gazzetta``: atti della Gazzetta Ufficiale;
- ``schede``: schede di istituto della conoscenza giuridica;
- ``modelli``: modelli d'atto con le norme che li disciplinano.

Ogni risultato ha tipo, estremi, data in gg/mm/aaaa, brano, link interno, link ufficiale e l'elenco delle fonti. Lo
stesso atto o la stessa sentenza presenti in più archivi sono un solo risultato con tutte le fonti. Ogni gruppo ha un
tempo massimo (``tempo``, 2 secondi): se un archivio non risponde in tempo il gruppo lo dice e la ricerca prosegue.
Nessun testo è generato: ogni risultato viene da un archivio ufficiale locale, con il suo collegamento.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as TempoScaduto
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from lex.ricerca_unica.domanda import Domanda, leggi_domanda
from lex.ricerca_unica.risultato import ETICHETTE_TIPI, TIPI, Fonte, Risultato, unisci

_log = logging.getLogger(__name__)
TEMPO_MASSIMO = float(os.getenv("IUSENTRA_RICERCA_UNICA_SECONDI") or 2.0)
# Prima ricerca del processo, finché il riscaldamento non è finito: import dei moduli, cataloghi degli atti e prime
# letture degli archivi costano 6-9 secondi (misura del 29/11/2026 sull'8080). In quel caso si aspetta di più invece
# di dire «non ha risposto» per una fonte che c'è; dopo, il limite torna a TEMPO_MASSIMO.
TEMPO_PRIMA_RICERCA = float(os.getenv("IUSENTRA_RICERCA_UNICA_SECONDI_PRIMA") or 15.0)
_PRONTO = threading.Event()
_RISCALDAMENTO_AVVIATO = False


def _gia_caldo(gruppi: Mapping[str, Mapping[str, Any]], tempi: Mapping[str, float]) -> bool:
    from lex.ricerca_unica.altre_fonti import modelli_pronti

    return (bool(gruppi) and all(g["stato"] == "ok" for g in gruppi.values()) and modelli_pronti()
            and max(tempi.values(), default=0.0) < TEMPO_MASSIMO)


def _archivio_completo(tipo: str, d: Domanda) -> dict[str, str]:
    from urllib.parse import urlencode

    testo = " ".join(d.parole) or d.testo
    if tipo == "norme":
        if d.atto or d.estremi:
            return {"etichetta": "Sfoglia codici e leggi", "link": "/ricerca-legale/codici?vista=vigenti"}
        return {"etichetta": "Cerca nel testo dei codici e delle leggi",
                "link": "/ricerca-legale/codici?" + urlencode({"vista": "vigenti", "q": testo})}
    return {
        "sentenze": {"etichetta": "Apri l'archivio completo delle sentenze", "link": "/giurisprudenza/?" + urlencode({"q": testo})},
        "prassi": {"etichetta": "Prassi: Agenzia delle Entrate e INPS", "link": ""},
        "gazzetta": {"etichetta": "Apri l'archivio completo della Gazzetta Ufficiale",
                     "link": "/ricerca-legale/gazzetta-ufficiale?" + urlencode({"q": testo})},
        "schede": {"etichetta": "Apri tutte le schede di istituto", "link": "/ricerca-legale/conoscenza"},
        "modelli": {"etichetta": "Apri le norme dei modelli d'atto", "link": "/ricerca-legale/schede-atti"},
    }[tipo]


def _corpus_studio() -> Path | None:
    try:
        from flask import has_request_context

        if not has_request_context():
            return None
        from web.helpers import get_giurisprudenza_corpus_readonly

        return Path(get_giurisprudenza_corpus_readonly().db_path)
    except Exception:
        _log.debug("Archivio giurisprudenza dello studio non disponibile", exc_info=True)
        return None


def _con_app(funzione: Callable[[], Any]) -> Callable[[], Any]:
    """Il lavoro nel thread vede la stessa configurazione dell'applicazione (percorsi degli archivi)."""
    try:
        from flask import current_app, has_app_context

        if has_app_context():
            app = current_app._get_current_object()

            def nel_contesto():
                with app.app_context():
                    return funzione()

            return nel_contesto
    except Exception:
        pass
    return funzione


def _lavori(d: Domanda, tipi: Iterable[str], *, config: Mapping[str, Any], scadenza: float, con_testo: bool,
            limite: int, corpus_studio: Path | None) -> dict[str, Callable[[], tuple[list[Risultato], list[str], int]]]:
    from lex.ricerca_unica import altre_fonti, norme, sentenze

    def gruppo_norme():
        risultati, avviso = norme.cerca_norme(d, config=config, scadenza=scadenza, con_testo=con_testo, limite=limite)
        return risultati, [avviso] if avviso else [], len(risultati)

    def gruppo_sentenze():
        from lex.retrieval.archivi_pubblici import cerca_testi_ga

        testo = altre_fonti.testo_di_ricerca(d)
        ga = (lambda: cerca_testi_ga(f"n. {d.sentenza[0]}/{d.sentenza[1]}" if d.sentenza else testo, limite=6)) if (
            testo or d.sentenza) else None
        openga = None
        if testo and not d.sentenza and os.getenv("IUSENTRA_OPENGA_SEARCH_URL", "").strip():
            from web.services.ricerca_legale_altre_corti import decisioni_giustizia_amministrativa

            openga = lambda: decisioni_giustizia_amministrativa(testo)  # noqa: E731
        archivi = sentenze.archivi_sentenze(dict(config), corpus_studio)
        return sentenze.cerca_sentenze(d, archivi=archivi, scadenza=scadenza, limite=limite, ga=ga, openga=openga)

    def semplice(funzione):
        def lavoro():
            risultati = funzione(d, limite=limite)
            return risultati, [], len(risultati)
        return lavoro

    tutti = {"norme": gruppo_norme, "sentenze": gruppo_sentenze, "prassi": semplice(altre_fonti.cerca_prassi),
             "gazzetta": semplice(altre_fonti.cerca_gazzetta), "schede": semplice(altre_fonti.cerca_schede),
             "modelli": semplice(altre_fonti.cerca_modelli)}
    return {t: tutti[t] for t in tipi if t in tutti}


def unisci_gruppi(gruppi: dict[str, dict[str, Any]]) -> None:
    """Un atto presente in biblioteca e in Gazzetta resta una voce sola fra le norme, con la Gazzetta fra le fonti."""
    norme = {r["chiave"]: r for r in gruppi.get("norme", {}).get("risultati", []) if r.get("chiave")}
    gazzetta = gruppi.get("gazzetta")
    if not norme or not gazzetta:
        return
    restano = []
    for r in gazzetta["risultati"]:
        presente = norme.get(r.get("chiave"))
        if presente is None:
            restano.append(r)
            continue
        nomi = {f["nome"] for f in presente["fonti"]}
        presente["fonti"].extend(f for f in r["fonti"] if f["nome"] not in nomi)
        presente.setdefault("dettagli", {})["gazzetta"] = r.get("estremi", "")
    gazzetta["uniti_alle_norme"] = len(gazzetta["risultati"]) - len(restano)
    gazzetta["risultati"] = restano


def cerca(domanda: str, tipi: Iterable[str] | None = None, filtri: Mapping[str, str] | None = None, *,
          config: Mapping[str, Any] | None = None, corpus_studio: Path | None = None, tempo: float | None = None,
          con_testo: bool = False, limite: int = 12) -> dict[str, Any]:
    """Cerca in tutte le fonti (o in ``tipi``) e restituisce risultati raggruppati, senza doppioni.

    ``filtri``: ``corte`` (cassazione, consulta, amministrativa, merito), ``anno`` (aaaa), ``ente`` (INPS, Agenzia
    delle Entrate); prevalgono su quanto letto nella domanda.
    """
    inizio = time.monotonic()
    d = leggi_domanda(domanda)
    for nome in ("corte", "anno", "ente"):
        valore = str((filtri or {}).get(nome) or "").strip()
        if valore:
            setattr(d, nome, valore)
    if config is None:
        try:
            from flask import current_app, has_app_context

            config = dict(current_app.config) if has_app_context() else {}
        except Exception:
            config = {}
    richiesti = [t for t in (tipi or TIPI) if t in TIPI]
    freddo = tempo is None and not _PRONTO.is_set()
    limite_tempo = (TEMPO_PRIMA_RICERCA if freddo else TEMPO_MASSIMO) if tempo is None else tempo
    scadenza = inizio + limite_tempo
    corpus = corpus_studio if corpus_studio is not None else (_corpus_studio() if "sentenze" in richiesti else None)
    lavori = _lavori(d, richiesti, config=config, scadenza=scadenza, con_testo=con_testo, limite=limite,
                     corpus_studio=corpus)
    # Un esecutore per ricerca: un archivio lento della ricerca precedente non fa aspettare quella nuova.
    esecutore = ThreadPoolExecutor(max_workers=max(1, len(lavori)), thread_name_prefix="ricerca-unica")
    fine: dict[str, float] = {}

    def misurato(tipo: str, lavoro: Callable[[], Any]) -> Callable[[], Any]:
        def eseguito():
            try:
                return lavoro()
            finally:
                fine[tipo] = time.monotonic()
        return eseguito

    in_corso = {tipo: (esecutore.submit(_con_app(misurato(tipo, lavoro))), time.monotonic())
                for tipo, lavoro in lavori.items()}
    esecutore.shutdown(wait=False)
    gruppi: dict[str, dict[str, Any]] = {}
    tempi: dict[str, float] = {}
    for tipo, (futuro, partenza) in in_corso.items():
        gruppo = {"tipo": tipo, "etichetta": ETICHETTE_TIPI[tipo], "stato": "ok", "risultati": [], "totale": 0,
                  "avvisi": [], "archivio": _archivio_completo(tipo, d)}
        try:
            risultati, avvisi, totale = futuro.result(timeout=max(0.05, scadenza + 0.4 - time.monotonic()))
            gruppo.update(risultati=[r.come_dizionario() for r in unisci(risultati)], avvisi=avvisi, totale=totale)
        except TempoScaduto:
            gruppo.update(stato="tempo_scaduto", avvisi=[
                f"{ETICHETTE_TIPI[tipo]}: l'archivio non ha risposto entro {limite_tempo:.0f} secondi. "
                "Restringi la ricerca (anno, corte) o apri l'archivio completo."])
        except Exception as exc:
            from lex.ricerca_unica.altre_fonti import ModelliInPreparazione

            if isinstance(exc, ModelliInPreparazione):
                gruppo.update(stato="in_preparazione", avvisi=["Il catalogo dei modelli d'atto si sta preparando: "
                                                               "ripeti la ricerca fra qualche secondo."])
                tempi[tipo] = round(fine.get(tipo, time.monotonic()) - partenza, 3)
                gruppi[tipo] = gruppo
                continue
            _log.warning("Ricerca unica: gruppo %s non disponibile", tipo, exc_info=True)
            gruppo.update(stato="non_disponibile", avvisi=[f"{ETICHETTE_TIPI[tipo]}: archivio non disponibile in questo momento."])
        tempi[tipo] = round(fine.get(tipo, time.monotonic()) - partenza, 3)
        gruppi[tipo] = gruppo
    unisci_gruppi(gruppi)
    if freddo and not _RISCALDAMENTO_AVVIATO and _gia_caldo(gruppi, tempi):
        # Senza riscaldamento in corso: il processo è pronto quando una ricerca intera risponde entro il limite
        # ordinario; con il riscaldamento avviato lo dichiara solo il riscaldamento, a lavoro finito.
        _PRONTO.set()
    return {"ok": True, "domanda": d.testo, "interpretazione": d.come_dizionario(), "gruppi": gruppi,
            "tipi": richiesti, "tempi": tempi, "tempo_totale": round(time.monotonic() - inizio, 3)}


_PREPARATO = False


def prepara(config: Mapping[str, Any] | None = None) -> None:
    """Prepara in sfondo i cataloghi letti a ogni ricerca (atti, modelli d'atto), una volta per processo."""
    global _PREPARATO
    if _PREPARATO:
        return
    _PREPARATO = True
    configurazione = dict(config or {})
    if _RISCALDAMENTO_AVVIATO:
        return  # il riscaldamento del worker prepara già cataloghi e modelli

    def lavoro():
        try:
            from lex.ricerca_unica.altre_fonti import _carica_modelli
            from lex.ricerca_unica.norme import indice_catalogo

            indice_catalogo(configurazione)
            _carica_modelli()
        except Exception:
            _log.debug("Preparazione della ricerca unica non riuscita", exc_info=True)

    import threading

    threading.Thread(target=_con_app(lavoro), name="ricerca-unica-prepara", daemon=True).start()


DOMANDE_DI_RISCALDAMENTO = ("art. 2051 c.c.", "prescrizione")


def riscalda(config: Mapping[str, Any] | None = None, corpus_studio: Path | str | None = None) -> dict[str, Any]:
    """Prepara il processo alla prima ricerca dell'avvocato: moduli, cataloghi, indici degli articoli dei codici e
    prime letture di tutti gli archivi (norme, sentenze, prassi, Gazzetta, schede, modelli). Solo letture.

    Restituisce i tempi; a fine lavoro il limite ordinario (``TEMPO_MASSIMO``) vale anche per la prima ricerca.
    """
    inizio = time.monotonic()
    configurazione = dict(config or {})
    tempi: dict[str, float] = {}
    try:
        from lex.ricerca_unica import altre_fonti
        from lex.ricerca_unica.norme import CODICI_RUBRICA, _edizioni_atto, indice_articoli, indice_catalogo
        from lex.ricerca_unica.nomi_atti import PER_CHIAVE

        indice = indice_catalogo(configurazione)
        tempi["catalogo"] = round(time.monotonic() - inizio, 3)
        for chiave in CODICI_RUBRICA:
            for voce in _edizioni_atto(indice, PER_CHIAVE[chiave]):
                if voce.get("_origine") == "vigenti":
                    indice_articoli(int(voce["id"]))
        tempi["codici"] = round(time.monotonic() - inizio, 3)
        altre_fonti._carica_modelli()
        tempi["modelli"] = round(time.monotonic() - inizio, 3)
        corpus = Path(corpus_studio) if corpus_studio else None
        for domanda in DOMANDE_DI_RISCALDAMENTO:
            esito = cerca(domanda, config=configurazione, corpus_studio=corpus, tempo=60.0)
            tempi[domanda] = esito["tempo_totale"]
    except Exception:
        _log.warning("Riscaldamento della ricerca unica non completato", exc_info=True)
    finally:
        _PRONTO.set()
    tempi["totale"] = round(time.monotonic() - inizio, 3)
    _log.info("Ricerca unica pronta: %s", tempi)
    return tempi


def riscalda_in_sfondo(app: Any = None, *, corpus_studio: Path | str | None = None) -> threading.Thread | None:
    """Riscaldamento in un thread demone, una volta per processo (gunicorn ``post_worker_init``).

    ``IUSENTRA_RICERCA_UNICA_RISCALDA=0`` lo spegne; il processo dello scheduler non ne ha bisogno.
    """
    global _RISCALDAMENTO_AVVIATO
    if _RISCALDAMENTO_AVVIATO or str(os.getenv("IUSENTRA_RICERCA_UNICA_RISCALDA", "1")).strip().lower() in {
            "0", "false", "no", "off"}:
        return None
    config = dict(getattr(app, "config", None) or {})
    if config.get("PCT_SCHEDULER_WORKER") or config.get("TESTING"):
        return None
    _RISCALDAMENTO_AVVIATO = True

    def lavoro():
        if app is not None and hasattr(app, "app_context"):
            with app.app_context():
                riscalda(config, corpus_studio)
        else:
            riscalda(config, corpus_studio)

    filo = threading.Thread(target=lavoro, name="ricerca-unica-riscaldamento", daemon=True)
    filo.start()
    return filo


def articoli_dell_atto(act_id: int, filtro: str = "") -> dict[str, Any]:
    """Elenco degli articoli di un atto («Sfoglia gli articoli»), filtrato per numero o per parole della rubrica."""
    from lex.ricerca_unica.norme import filtra_articoli, indice_articoli

    tutti = indice_articoli(int(act_id))
    scelti = filtra_articoli(tutti, filtro)
    return {"ok": True, "act_id": act_id, "totale": len(tutti), "trovati": len(scelti), "articoli": scelti}


__all__ = ["Domanda", "Fonte", "Risultato", "TIPI", "articoli_dell_atto", "cerca", "leggi_domanda", "prepara", "riscalda",
           "riscalda_in_sfondo"]
