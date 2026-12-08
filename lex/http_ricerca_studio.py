"""Ricerca esplicita di Lex nell'indice nativo dello studio corrente."""
from __future__ import annotations

import json
import logging
import re
import secrets
import time
from functools import lru_cache
from urllib.parse import quote, urlencode

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload

_LOG = logging.getLogger(__name__)
_RICHIESTA = re.compile(
    r"\s*(?:cerca(?:mi)?|trova(?:mi)?|ricerca)\s+(?:(?:nel|nello) studio|negli archivi dello studio)\s+(.+?)\s*[?!]?\s*$",
    re.I,
)
_SUGGERIMENTI = re.compile(
    r"\s*(?:mostra|dammi|elenca) (?:i )?suggerimenti (?:di )?ricerca (?:nello|dello) studio per (.+?)\s*[?!]?\s*$",
    re.I,
)

_CATEGORIE = {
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
_PER_PAGINA = 8
_MAX_RISULTATI = 100


def _suffisso(ricerca: str, pattern: str) -> re.Match | None:
    testo = ricerca.lstrip()
    inizio = len(ricerca) - len(testo)
    if testo and testo[0] in '"“«':
        chiusura = {'"': '"', '“': '”', '«': '»'}[testo[0]]
        fine = testo.find(chiusura, 1)
        if fine < 0:
            return None
        inizio += fine + 1
    return re.compile(pattern, re.I).search(ricerca, inizio)


_STATO_INDICE = re.compile(
    r"(?:mostra|consulta|leggi|controlla) (?:lo )?stato dell[’']indice (?:di |della )?"
    r"(?:ricerca studio|ricerca dello studio|cerca nello studio)[.!?]?", re.I,
)


def stato_indice_ricerca_http_payload(question: str) -> dict | None:
    if not _STATO_INDICE.fullmatch(question.strip()):
        return None

    from flask import g
    from pct.global_search.repository import GlobalSearchRepository
    from web.blueprints.global_search import _tenant_id
    from web.services.global_search_context import percorso_indice_ricerca_studio
    from .http_depositi_portale import _scheda

    def risposta(messaggio: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="stato_indice_ricerca")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Ricerca Studio IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("admin.configura"):
        return risposta("Lo stato complessivo dell’indice richiede il permesso di configurare lo studio.")
    fonte = {"type": "actions", "title": "Cerca nello studio", "items": [
        {"label": "Apri Cerca nello studio", "href": "/global-search"},
    ]}
    try:
        path = percorso_indice_ricerca_studio()
        if not path.is_file():
            return risposta("L’indice dello studio non è ancora disponibile.", [fonte])
        repository = GlobalSearchRepository(path, read_only=True)
        try:
            stato = repository.stats(_tenant_id())
        finally:
            repository.close()
    except Exception:
        _LOG.exception("Stato dell’indice di Ricerca Studio non disponibile")
        return risposta("Il gestionale non ha restituito lo stato dell’indice.", [fonte])
    scheda = _scheda("Stato dell’indice di Ricerca Studio", [
        ("Voci indicizzate", stato["total"]), ("Ultimo aggiornamento registrato", stato["last_indexed_at"]),
        ("Ricerca a testo pieno", "Attiva" if stato["fts_enabled"] else "Non disponibile"),
    ])
    conteggi = _scheda("Voci per tipologia", [
        (_CATEGORIE.get(tipo, (tipo, ""))[0], totale) for tipo, totale in stato["per_type"].items()
    ])
    return risposta("Statistiche dell’indice dello studio corrente.", [scheda, *([conteggi] if conteggi["fields"] else []), fonte])

_AGGIORNA = re.compile(
    r"(?:aggiorna|ricostruisci) (?:l['’]indice (?:di |del |della )?)?(?:ricerca studio|ricerca dello studio|cerca nello studio)[.!?]?",
    re.I,
)
_AGGIORNA_VOCE = re.compile(
    r"(?:aggiorna nell[’']indice di ricerca|reindicizza) (?:il )?"
    r"(?:(?P<tipo>cliente|fascicolo) id (?P<id>[a-z0-9_-]+)"
    r"|documento id (?P<doc>[a-z0-9_-]+) del fascicolo id (?P<fascicolo>[a-z0-9_-]+))[.!?]?", re.I,
)

_CONFERMA = re.compile(r"conferma aggiornamento indice ricerca ([a-f0-9]{24})", re.I)
_AMBITO = "aggiornamento_indice_ricerca"


def aggiorna_ricerca_studio_http_payload(question: str) -> dict | None:
    testo = question.strip()
    conferma = _CONFERMA.fullmatch(testo)
    voce = _AGGIORNA_VOCE.fullmatch(testo)
    if not conferma and not voce and not _AGGIORNA.fullmatch(testo):
        return None

    from flask import g, session
    from web.blueprints.global_search import _tenant_id, aggiorna_indice_studio, aggiorna_voce_indice_studio

    def risposta(messaggio, blocchi=None):
        payload = direct_answer_payload(question, messaggio, query_type="aggiornamento_ricerca_studio")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Ricerca Studio IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not any(utente.ha_permesso(permesso) for _, permesso in _CATEGORIE.values()):
        return risposta("Il profilo attivo non consente di aggiornare l’indice di Ricerca Studio.")
    def leggi_voce(tipo: str, identificativo: str) -> tuple[str, str] | None:
        if tipo == "cliente":
            from web.helpers import get_clienti
            from web.services.clienti_visibilita import loader_clienti_visibili

            cliente = loader_clienti_visibili(get_clienti)().get(identificativo)
            return (cliente.id, cliente.nome_completo) if cliente else None

        from web.helpers import get_fascicoli

        if not utente.ha_permesso("fascicoli.leggi"):
            return None
        fid, _, id_doc = identificativo.partition(":")
        candidati = fascicoli_per_riferimento(get_fascicoli(), f"id {fid}")
        if len(candidati) != 1:
            return None
        fascicolo = candidati[0]
        if tipo == "fascicolo":
            return fascicolo.id, fascicolo.titolo
        documento = next((doc for doc in fascicolo.documenti if doc.id == id_doc and not doc.eliminato_il), None)
        return (f"{fascicolo.id}:{documento.id}", documento.nome) if documento else None


    identita = {"tenant": _tenant_id(), "studio": session.get("tenant_slug"), "utente": str(utente.id)}
    if not conferma:
        dati_voce = {}
        if voce:
            if not utente.ha_permesso("admin.configura"):
                return risposta("L’aggiornamento della singola voce richiede il permesso di configurare lo studio.")
            tipo = voce["tipo"].casefold() if voce["tipo"] else "documento"
            identificativo = voce["id"] or f"{voce['fascicolo']}:{voce['doc']}"
            selezionata = leggi_voce(tipo, identificativo)
            if not selezionata:
                return risposta("La scheda indicata non è consultabile.")
            ident, titolo = selezionata
            dati_voce = {"tipo": tipo, "id": ident}
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {**identita, **dati_voce, "creato": time.time()})
        return risposta(f"Conferma l’aggiornamento nell’indice di «{titolo}»." if voce else "Conferma l’aggiornamento dell’indice di Ricerca Studio.", [
            {"type": "actions", "title": "Cerca nello studio", "items": [{
                "label": "Conferma aggiornamento indice", "kind": "mutation", "requires_confirmation": True,
                "prompt": f"Conferma aggiornamento indice ricerca {nonce}",
            }]},
        ])

    link = {"type": "actions", "title": "Cerca nello studio", "items": [
        {"label": "Apri Cerca nello studio", "href": "/global-search"},
    ]}
    try:
        percorso = percorso_conferma(_AMBITO, conferma[1].casefold())
        proposta = json.loads(percorso.read_text(encoding="utf-8"))
        if any(proposta.get(chiave) != valore for chiave, valore in identita.items()) or time.time() - proposta["creato"] > TTL:
            return risposta("La conferma non è più valida. Riapri la richiesta.")
        percorso.unlink()
        tipo = proposta.get("tipo")
        if tipo:
            if not utente.ha_permesso("admin.configura") or not leggi_voce(tipo, proposta["id"]):
                return risposta("La scheda indicata non è consultabile.")
            esito, status = aggiorna_voce_indice_studio(tipo, proposta["id"])
        else:
            esito, status = aggiorna_indice_studio()
    except FileNotFoundError:
        return risposta("La conferma non è più valida. Riapri la richiesta.")
    except Exception:
        _LOG.exception("Aggiornamento indice Ricerca Studio non riuscito")
        return risposta("L’aggiornamento non è stato confermato. Controlla lo stato dell’indice.", [link])
    if status != 200:
        return risposta(esito.get("message", "Aggiornamento non riuscito."), [link])
    report = esito.get("report") or {}
    if tipo:
        if not report.get("indexed"):
            return risposta("Il gestionale non ha indicizzato la scheda selezionata.", [link])
        return risposta("Scheda aggiornata nell’indice di ricerca dello studio.", [link])
    totale = (esito.get("stats") or {}).get("total", 0)
    errori = len(report.get("errors") or [])
    messaggio = f"Indice aggiornato. Voci indicizzate: {totale}."
    if errori:
        messaggio += f" L’aggiornamento di {errori} fonti ha restituito errori."
    return risposta(messaggio, [link])


def ricerca_studio_http_payload(question: str) -> dict | None:
    suggerimenti = _SUGGERIMENTI.fullmatch(question)
    match = suggerimenti or _RICHIESTA.fullmatch(question)
    if not match:
        return None

    from flask import g
    from pct.global_search.repository import GlobalSearchRepository
    from pct.global_search.service import GlobalSearchService
    from web.blueprints.global_search import _tenant_id, tipi_ricerca
    from web.helpers import get_fascicoli, get_soggetti
    from web.services.clienti_visibilita import accesso_globale_clienti, clienti_condivisi_con_utente
    from web.services.global_search_context import percorso_indice_ricerca_studio

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="ricerca_studio")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Ricerca Studio IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente:
        return risposta("Accedi allo studio per consultare i risultati.")
    tipi = [tipo for tipo, (_, permesso) in _CATEGORIE.items() if utente.ha_permesso(permesso)]
    globale = accesso_globale_clienti()
    condivisi = set() if globale else clienti_condivisi_con_utente()
    if condivisi and "cliente" not in tipi:
        tipi.append("cliente")
    if not tipi:
        return risposta("Il profilo attivo non consente di consultare gli archivi di Ricerca Studio.")

    ricerca = match[1]
    richiesta_pagina = _suffisso(ricerca, r"\s+pagina ([1-9]\d{0,3})$")
    pagina = int(richiesta_pagina[1]) if richiesta_pagina else 1
    if richiesta_pagina:
        ricerca = ricerca[:richiesta_pagina.start()]
    fascicolo_selezionato = None
    filtro_fascicolo = _suffisso(ricerca, r"\s+nel fascicolo (.+?)(?=\s+solo in [a-z_]+$|$)")
    if filtro_fascicolo:
        if not utente.ha_permesso("fascicoli.leggi"):
            return risposta("Il profilo attivo non consente di consultare il fascicolo.")
        candidati = fascicoli_per_riferimento(get_fascicoli(), filtro_fascicolo[1].strip(' “„”«»"'))
        if len(candidati) != 1:
            return risposta("Indica un solo fascicolo visibile, usando l’ID o il R.G. con l’ufficio giudiziario.")
        fascicolo_selezionato = candidati[0]
        ricerca = ricerca[:filtro_fascicolo.start()] + ricerca[filtro_fascicolo.end():]
    filtro_tipo = _suffisso(ricerca, r"\s+solo in ([a-z_]+)$")
    tipo = filtro_tipo[1].casefold() if filtro_tipo else ""
    if filtro_tipo:
        tipi_richiesti = tipi_ricerca(tipo)
        if tipi_richiesti and any(chiave not in _CATEGORIE for chiave in tipi_richiesti):
            return risposta("Indica una categoria come fascicoli, documenti, clienti, agenda, scadenze, comunicazioni, economia o telematico.")
        if tipi_richiesti:
            tipi = [chiave for chiave in tipi_richiesti if chiave in tipi]
            if not tipi:
                return risposta("Il profilo attivo non consente di consultare questa categoria.")
        ricerca = ricerca[:filtro_tipo.start()]
    fid_ricerca = str(fascicolo_selezionato.id) if fascicolo_selezionato else ""
    ricerca = ricerca.strip(' “„”«»"')
    if not 2 <= len(ricerca) <= 200:
        return risposta("Indica un testo di ricerca da 2 a 200 caratteri.")
    parametri = {"q": ricerca, **({"type": tipo} if tipo else {}), **({"fascicolo": fid_ricerca} if fid_ricerca else {})}
    fonte = {"type": "actions", "title": "Fonte", "items": [{
        "label": "Apri Cerca nello studio", "href": "/global-search?" + urlencode(parametri),
    }]}

    # I controlli sul dominio partecipano alla selezione prima del tetto di
    # risultati. Le cache vivono nella richiesta e hanno dimensione limitata.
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
        if riga["client_id"] and not globale and riga["client_id"] not in condivisi:
            return False
        if riga["entity_type"] == "soggetto" and not soggetto_consultabile(riga["entity_id"]):
            return False
        url = riga["source_url"]
        fid = riga["fascicolo_id"]
        if fid:
            if not utente.ha_permesso("fascicoli.leggi"):
                return False
            documenti = documenti_consultabili(fid)
            if documenti is None:
                return False
            if riga["entity_type"] == "documento":
                prefisso, _, id_doc = riga["entity_id"].partition(":")
                if prefisso != fid or id_doc not in documenti:
                    return False
                url = f"/fascicoli/{quote(fid, safe='')}/documenti/{quote(id_doc, safe='')}/visualizza"
        if not re.match(r"^/(?!/)[^\\\r\n]*$", url):
            return False
        riga["source_url"] = url
        return True

    try:
        path = percorso_indice_ricerca_studio()
        if not path.is_file():
            return risposta("L’indice di Ricerca Studio deve essere aggiornato.", [fonte])
        repository = GlobalSearchRepository(path, read_only=True)
        try:
            servizio = GlobalSearchService(repository)
            contesto = {"tenant_id": _tenant_id()}
            if not servizio.stats(contesto).get("total"):
                return risposta("L’indice di Ricerca Studio deve essere aggiornato.", [fonte])
            esito = servizio.search(
                contesto, ricerca, entity_types=tipi, limit=_MAX_RISULTATI,
                user=utente, fascicolo_id=fid_ricerca, result_filter=consultabile,
            )
        finally:
            repository.close()
    except Exception:
        _LOG.exception("Ricerca Studio non disponibile")
        return risposta("Ricerca Studio non ha restituito risultati consultabili.", [fonte])

    risultati = []
    for riga in esito["results"]:
        url = riga["source_url"]
        selezione = f"{riga['entity_type']}-{riga['entity_id']}"
        anteprima = "/global-search?" + urlencode({**parametri, "risultato": selezione, "limite": _MAX_RISULTATI})
        risultati.append({
            "type": "client_card", "title": riga["title"], "subtitle": _CATEGORIE[riga["entity_type"]][0],
            "items": list(filter(None, (riga["subtitle"], riga["snippet_text"]))), "url": url,
            "actions": [{"label": "Vedi nell’elenco della ricerca", "href": anteprima}],
        })
    if not risultati:
        return risposta("Non ho trovato risultati visibili nell’indice per questa ricerca.", [fonte])
    totale = (len(risultati) + _PER_PAGINA - 1) // _PER_PAGINA
    if pagina > totale:
        return risposta(f"I risultati consultabili sono disponibili in {totale} pagine.", [fonte])
    primo = (pagina - 1) * _PER_PAGINA
    testo = f"Risultati visibili per «{ricerca}». Pagina {pagina} di {totale}."
    if fascicolo_selezionato:
        testo += f" Fascicolo «{fascicolo_selezionato.titolo}»."
    if suggerimenti:
        scorciatoie = {
            "type": "actions", "title": "Suggerimenti di ricerca", "items": [
                {"label": riga["title"], "href": riga["url"]}
                for riga in risultati[primo:primo + _PER_PAGINA]
            ],
        }
        return risposta(f"Suggerimenti visibili per «{ricerca}». Pagina {pagina} di {totale}.", [scorciatoie, fonte])
    if pagina < totale:
        testo += f" Per continuare, ripeti la richiesta con «pagina {pagina + 1}»."
    if len(esito["results"]) == _MAX_RISULTATI:
        testo += " Per altri risultati, restringi il testo cercato."
    return risposta(testo, [*risultati[primo:primo + _PER_PAGINA], fonte])
