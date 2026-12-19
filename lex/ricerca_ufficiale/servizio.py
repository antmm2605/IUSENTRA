"""Ricerca di riserva sulle fonti ufficiali: cerca, legge, cita alla lettera, riporta nell'archivio.

Richiesta dell'avvocato del 19/12/2026: «se non ci fosse una fonte, si può attivare la ricerca web, così la legge e
poi la riporta; così avremo sempre le risposte che cerchiamo».

Ordine dei passi (``cerca_e_riporta``):

1. la domanda passa dal filtro unico: da qui in poi esistono solo gli estremi pubblici del documento;
2. se il documento è già stato riportato, si rilegge dall'archivio locale (nessuna richiesta esterna);
3. se è già negli archivi locali per altra via, la ricerca non parte (risponde il resto di Lex);
4. altrimenti si interroga il sito ufficiale dell'ente che lo pubblica, entro il tempo massimo;
5. il passo citato deve essere un tratto letterale del testo letto e la risposta passa dalle guardie
   anti-invenzione della chat (citazioni, riferimenti, allucinazioni);
6. il documento entra nell'archivio locale con provenienza, data e impronta.

Spegnimento: ``LEX_RICERCA_UFFICIALE=0``.
"""
from __future__ import annotations

import logging
import os
import re
import time
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any, Callable

from . import archivio
from .connettori_norme import eurlex, gazzetta, normattiva
from .connettori_prassi import agenzia_entrate, garante, inail, inps
from .connettori_pronunce import NON_COLLEGATE, corte_costituzionale
from .documento import Documento, NonTrovato, data_italiana
from .passo import Passo, letterale, scegli
from .rete import ClienteCortese, FonteNonRaggiungibile
from .richiesta import Richiesta, richiesta_da_domanda

_LOG = logging.getLogger(__name__)
CONNETTORI: dict[str, Callable[[Richiesta, ClienteCortese], Documento]] = {
    "normattiva": normattiva, "gazzetta": gazzetta, "eurlex": eurlex, "consulta": corte_costituzionale,
    "ade": agenzia_entrate, "inps": inps, "inail": inail, "garante": garante,
}
# Domini dei siti ufficiali (catalogo lex/research/official_sources.py): tutto il resto è «fonte non ufficiale».
DOMINI_UFFICIALI = (
    "normattiva.it", "gazzettaufficiale.it", "europa.eu", "cortecostituzionale.it", "cortedicassazione.it",
    "giustizia.it", "giustizia-amministrativa.it", "agenziaentrate.gov.it", "inps.it", "inail.it",
    "garanteprivacy.it", "gov.it", "corteconti.it", "senato.it", "camera.it", "bancaditalia.it",
    "consiglionazionaleforense.it", "anticorruzione.it", "agcom.it", "agcm.it", "istat.it", "coe.int",
)


def attiva() -> bool:
    return str(os.environ.get("LEX_RICERCA_UFFICIALE", "1")).strip().lower() not in {"0", "false", "no", "off"}


def dominio_ufficiale(url: str) -> bool:
    from urllib.parse import urlsplit

    host = (urlsplit(str(url or "")).hostname or "").lower()
    return any(host == d or host.endswith("." + d) for d in DOMINI_UFFICIALI)


@dataclass
class Esito:
    stato: str                      # non_pertinente | in_locale | riportata_locale | trovata | non_trovata |
    #                                 non_raggiungibile | non_collegata | fermata_dalle_guardie
    richiesta: Richiesta | None = None
    documento: Documento | None = None
    passo: Passo | None = None
    importazione: dict[str, str] = field(default_factory=dict)
    motivo: str = ""
    uscite: list[dict[str, Any]] = field(default_factory=list)
    altre_pagine: list[dict[str, Any]] = field(default_factory=list)   # ripiego: motori generici
    secondi: float = 0.0
    parole_tolte: int = 0

    @property
    def con_risposta(self) -> bool:
        return (self.stato in {"trovata", "riportata_locale", "in_locale"} and self.documento is not None
                and self.passo is not None)


# --- guardie anti-invenzione della chat --------------------------------------------------------------------------

def _evidenza(documento: Documento) -> dict[str, Any]:
    return {"source_type": "web_ufficiale", "source_id": documento.sha256[:16], "title": documento.titolo,
            "content": documento.testo, "text": documento.testo, "score": 1.0, "trust_class": "A", "source_level": 1,
            "verified_reference": True, "authority": documento.ente, "official_url": documento.url,
            "metadata": {"official_url": documento.url, "numero_provvedimento": documento.numero, "anno": documento.anno,
                         "numero_sentenza": documento.numero if documento.fonte == "consulta" else "",
                         "anno_sentenza": documento.anno if documento.fonte == "consulta" else "",
                         "ecli": documento.extra.get("ecli", "")}}


def guardie(domanda_filtrata: str, testo_risposta: str, documento: Documento) -> list[str]:
    """Le stesse guardie della chat sul testo della risposta, con il documento ufficiale come unica evidenza.

    Restituisce i motivi di blocco (elenco vuoto = risposta ammessa).
    """
    from lex.guards.citation_guard import CitationGuard
    from lex.guards.hallucination_guard import HallucinationGuard
    from lex.guards.legal_reference_guard import LegalReferenceGuard

    flusso = {"consulta": "giurisprudenza", "ade": "prassi", "inps": "prassi", "inail": "prassi",
              "garante": "prassi"}.get(documento.fonte, "normativa")
    prove = {"items": [_evidenza(documento)], "citations": [
        {"title": documento.titolo, "url": documento.url, "excerpt": documento.testo, "authority": documento.ente,
         "trust_class": "A", "source_level": 1, "verified_reference": True}]}
    richiesta = SimpleNamespace(query=domanda_filtrata, require_citations=True, require_official_sources=True, metadata={})
    bozza = SimpleNamespace(text=testo_risposta)
    blocchi: list[str] = []
    for guardia in (CitationGuard(), LegalReferenceGuard(), HallucinationGuard()):
        verdetto = guardia.check(request=richiesta, workflow=flusso, evidence=prove, draft=bozza)
        if not verdetto.allowed:
            blocchi.extend(list(verdetto.warnings or verdetto.reasons or [type(guardia).__name__]))
    return blocchi


# --- testo della risposta ----------------------------------------------------------------------------------------

def testo_risposta(esito: Esito) -> str:
    """Il testo detto in chat e al telefono. Vuoto quando deve rispondere il resto di Lex."""
    r = esito.richiesta
    if r is None or esito.stato in {"non_pertinente", "non_collegata"} or (esito.stato == "in_locale" and not esito.con_risposta):
        return ""
    if esito.stato == "non_raggiungibile":
        return (f"Nel nostro archivio non c'è {_con_articolo(r)}. L'ho cercato sulla fonte ufficiale ({r.etichetta_fonte}), "
                f"ma non sono riuscito a leggerlo: {esito.motivo}. Non ti riporto un testo che non ho letto: "
                "riprova fra qualche minuto." + _altre_pagine(esito))
    if esito.stato == "non_trovata":
        return (f"Nel nostro archivio non c'è {_con_articolo(r)}. L'ho cercato sulla fonte ufficiale ({r.etichetta_fonte}), "
                f"senza esito: {esito.motivo}. Non ti riporto un testo che non ho letto; se serve, controlla numero e anno."
                + _altre_pagine(esito))
    if esito.stato == "fermata_dalle_guardie":
        return (f"Ho trovato {_con_articolo(r)} sulla fonte ufficiale ({r.etichetta_fonte}), ma i controlli sulle citazioni "
                f"non mi permettono di riportarne il testo con certezza. Aprilo dalla pagina ufficiale: {esito.documento.url}")
    d, p = esito.documento, esito.passo
    if p is None:
        return (f"Ho letto {_con_articolo(r, senza_articolo=True)} sulla fonte ufficiale ({d.ente}): {d.titolo}. "
                f"Nel testo non c'è l'art. {r.articolo}: controlla il numero dell'articolo. Pagina ufficiale: {d.url}")
    letto = data_italiana(d.letto_il)
    if esito.stato == "in_locale":
        apertura = f"È nel nostro archivio ({d.extra.get('archivio') or 'archivio locale'})."
    elif esito.stato == "riportata_locale":
        apertura = (f"È nel nostro archivio: l'avevo riportato dalla fonte ufficiale ({d.ente}) il {letto}.")
    else:
        apertura = f"Nel nostro archivio non c'è: l'ho cercato sulla fonte ufficiale ({d.ente})."
    righe = [apertura, "", f"**{d.titolo}** — {p.che_cosa}", "", f"«{p.testo}»"]
    if _ABROGATO.search(p.testo):
        righe += ["", "Attenzione: la fonte ufficiale segnala che questa disposizione è abrogata; il passo sopra è la nota "
                      "di abrogazione, non un testo in vigore."]
    if p.troncato:
        righe += ["", "Il testo prosegue oltre questo passo: l'intero documento è alla pagina ufficiale."]
    origine = f" (testo letto da {d.url_testo})" if d.url_testo and d.url_testo != d.url else ""
    quando = (f" — {'acquisito' if esito.stato == 'in_locale' else 'letto'} il {letto}" if letto else "")
    righe += ["", f"Fonte: {d.ente} — {d.url}{origine}{quando}." + (f" È il {d.versione}." if d.versione else "")]
    if esito.stato == "trovata":
        if esito.importazione.get("esito") == "riportato":
            righe.append(f"L'ho riportato nel nostro archivio ({esito.importazione['archivio']}): "
                         "la prossima volta rispondo da lì.")
        else:
            righe.append("Non l'ho potuto riportare nel nostro archivio"
                         + (f" ({esito.importazione['motivo']})" if esito.importazione.get("motivo") else "")
                         + ": la prossima volta lo cerco di nuovo sulla fonte ufficiale.")
    return "\n".join(righe)


_ABROGATO = re.compile(r"\b(?:PROVVEDIMENTO|ARTICOLO|COMMA)\s+ABROGAT[OA]\b|\(\(\s*ABROGAT[OA]\b")


def _con_articolo(r: Richiesta, *, senza_articolo: bool = False) -> str:
    base = r.etichetta
    con_articolo = bool(r.articolo) and not senza_articolo
    if r.fonte in {"normattiva", "gazzetta"}:
        femminile = r.tipo.startswith("L.")
        return (f"l'art. {r.articolo} {'della' if femminile else 'del'} {base}" if con_articolo
                else f"{'la' if femminile else 'il'} {base}")
    if r.fonte == "eurlex":
        base = base[0].lower() + base[1:]
        femminile = base.startswith("direttiva")
        return (f"l'art. {r.articolo} {'della' if femminile else 'del'} {base}" if con_articolo
                else f"{'la' if femminile else 'il'} {base}")
    return f"il {base}" if base.startswith(("messaggio", "provvedimento")) else f"la {base}"


def _altre_pagine(esito: Esito) -> str:
    if not esito.altre_pagine:
        return ""
    righe = ["", "", "Con il motore di ricerca ho trovato queste pagine, che non ho usato per rispondere:"]
    for pagina in esito.altre_pagine[:4]:
        segno = "pagina di un sito ufficiale, da aprire" if pagina["ufficiale"] else "fonte non ufficiale, solo per orientarsi"
        righe.append(f"- {pagina['titolo']} — {pagina['url']} ({segno})")
    return "\n".join(righe)


def _come(esito: Esito, stato: str) -> Esito:
    from dataclasses import replace

    return replace(esito, stato=stato)


# --- ripiego: motori generici ------------------------------------------------------------------------------------

def _ripiego_motori(domanda: str, motore: Callable[[str], list[dict[str, Any]]] | None) -> list[dict[str, Any]]:
    """Ultimo ripiego: i motori generici, con il testo filtrato. Ogni pagina è marcata ufficiale o non ufficiale;
    nessuna è letta, citata o importata."""
    try:
        if motore is None:
            from lex.retrieval.official_web import search_free_public_web

            def motore(testo: str) -> list[dict[str, Any]]:
                return search_free_public_web(testo, limit_results=6)
        righe = motore(domanda) or []
    except Exception:  # noqa: BLE001 - il ripiego non deve mai togliere la risposta
        return []
    pagine = []
    for riga in righe[:6]:
        url = str(riga.get("url") or "")
        if url.startswith("https://") or url.startswith("http://"):
            pagine.append({"titolo": " ".join(str(riga.get("title") or url).split())[:160], "url": url,
                           "ufficiale": dominio_ufficiale(url)})
    return pagine


# --- il servizio -------------------------------------------------------------------------------------------------

def cerca_e_riporta(domanda: str, *, rete: ClienteCortese | None = None, importa: bool = True,
                    motore: Callable[[str], list[dict[str, Any]]] | None = None, con_ripiego: bool = True) -> Esito:
    inizio = time.monotonic()
    filtrato, richiesta = richiesta_da_domanda(domanda)
    if richiesta is None or not attiva():
        return Esito("non_pertinente", parole_tolte=filtrato.parole_tolte)
    esito = Esito("non_trovata", richiesta=richiesta, parole_tolte=filtrato.parole_tolte)

    def _chiudi(stato: str, motivo: str = "") -> Esito:
        esito.stato, esito.motivo = stato, motivo or esito.motivo
        esito.uscite = list(rete.uscite) if rete is not None else []
        esito.secondi = round(time.monotonic() - inizio, 1)
        return esito

    riga = archivio.riportata(richiesta)
    if riga:
        documento = archivio.leggi_riportata(riga)
        if documento is not None:
            esito.documento = documento
            esito.passo = scegli(documento, articolo=richiesta.articolo, comma=richiesta.comma, parole=richiesta.parole)
            if esito.passo is not None and guardie(filtrato.testo, testo_risposta(_come(esito, "riportata_locale")), documento):
                return _chiudi("fermata_dalle_guardie", "il testo riletto dall'archivio non supera i controlli sulle citazioni")
            return _chiudi("riportata_locale")
    if archivio.presente_in_locale(richiesta):
        # Prassi e pronunce della Consulta già acquisite: si leggono dall'archivio. Le norme le legge il resto di Lex.
        documento = archivio.leggi_locale(richiesta)
        if documento is not None:
            passo = scegli(documento, parole=richiesta.parole)
            esito.documento, esito.passo = documento, passo
            if passo is None or guardie(filtrato.testo, testo_risposta(_come(esito, "in_locale")), documento):
                esito.documento, esito.passo = None, None
        return _chiudi("in_locale")
    if richiesta.fonte in NON_COLLEGATE:
        return _chiudi("non_collegata", NON_COLLEGATE[richiesta.fonte])

    recente = archivio.senza_esito_recente(richiesta, time.time())
    if recente:
        # Stessa ricerca fallita da poco: non si interroga di nuovo il sito, si ripete l'esito con il suo motivo.
        return _chiudi(recente["stato"], f"{recente['motivo']} (ricerca fatta alle {time.strftime('%H:%M', time.localtime(recente['quando']))})")

    rete = rete or ClienteCortese()
    try:
        try:
            documento = CONNETTORI[richiesta.fonte](richiesta, rete)
        except NonTrovato:
            if richiesta.fonte != "normattiva" or richiesta.tipo not in {"D.M.", "D.P.R.", "L.", "D.Lgs.", "D.L."}:
                raise
            documento = gazzetta(richiesta, rete)     # atto non su Normattiva: testo pubblicato in Gazzetta
    except NonTrovato as exc:
        if con_ripiego:
            esito.altre_pagine = _ripiego_motori(filtrato.testo, motore)
        archivio.annota_senza_esito(richiesta, "non_trovata", str(exc), time.time())
        return _chiudi("non_trovata", str(exc))
    except FonteNonRaggiungibile as exc:
        if con_ripiego:
            esito.altre_pagine = _ripiego_motori(filtrato.testo, motore)
        archivio.annota_senza_esito(richiesta, "non_raggiungibile", str(exc), time.time())
        return _chiudi("non_raggiungibile", str(exc))
    except Exception as exc:  # noqa: BLE001 - una pagina cambiata non deve far cadere la chat né far inventare
        _LOG.warning("Ricerca ufficiale non riuscita (%s): %s", richiesta.fonte, exc)
        return _chiudi("non_raggiungibile", "la pagina ufficiale non ha la forma attesa")

    esito.documento = documento
    esito.passo = scegli(documento, articolo=richiesta.articolo, comma=richiesta.comma, parole=richiesta.parole)
    if esito.passo is not None:
        if not letterale(esito.passo.testo, documento.testo):
            return _chiudi("fermata_dalle_guardie", "il passo non coincide con il testo letto")
        esito.stato = "trovata"
        blocchi = guardie(filtrato.testo, testo_risposta(esito), documento)
        if blocchi:
            return _chiudi("fermata_dalle_guardie", "; ".join(blocchi[:3]))
    if importa:
        esito.importazione = archivio.riporta(richiesta, documento)
    return _chiudi("trovata")


def fonti_della_risposta(esito: Esito) -> list[dict[str, Any]]:
    """La fonte ufficiale nella forma delle schede «Fonti» della chat."""
    d = esito.documento
    if d is None:
        return []
    return [{"title": d.titolo, "url": d.url, "official_url": d.url, "authority": d.ente, "source_type": "web_ufficiale",
             "excerpt": esito.passo.testo if esito.passo else "", "trust_class": "A", "source_level": 1,
             "verified_reference": True, "read_at": d.letto_il, "sha256": d.sha256, "version_label": d.versione,
             "local_archive": esito.importazione.get("archivio") or d.extra.get("archivio") or ""}]


__all__ = ["CONNETTORI", "Esito", "attiva", "cerca_e_riporta", "dominio_ufficiale", "fonti_della_risposta",
           "guardie", "testo_risposta"]
