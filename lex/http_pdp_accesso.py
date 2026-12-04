"""Lettura del workspace di accesso agli atti PDP del fascicolo."""
from __future__ import annotations

import json
import re
import secrets
import time
from urllib.parse import quote, urlencode

from .fascicolo_accesso import fascicolo_accessibile, fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _documento_href, _scheda

_RICHIESTA = re.compile(
    r"\s*(?:leggi|mostra(?:mi)?|consulta|elenca|apri)\s+(?:(?:il|i|la|le|gli|l['’])\s*)?"
    r"(?:(richiest[ae]|documenti|attivit[àa]|cronologia|pec|stato)(?:\s+(?:id|riferimento)\s+([^\s]+))?\s+(?:di |dell['’])?)?"
    r"accesso agli atti(?:\s+(?:pdp|penale))?\s+(?:del|nel) fascicolo\s+(.+?)"
    r"(?:\s+pagina ([1-9]\d{0,4}))?\s*[?!]?\s*$",
    re.I,
)
_IMPORTA = re.compile(
    r"\s*(?:importa|archivia)\s+(?:(?:il|i|lo) )?(?:fascicolo|file|documenti|pacchetto|zip)"
    r"\s+scaricat[oi]\s+(?:dal )?pdp\s+(?:nel|del) fascicolo\s+(.+?)\s*[?!]?\s*$",
    re.I,
)
_REGISTRA_RICHIESTA = re.compile(
    r"\s*(?:registra|annota)\s+(?:la |una )?richiesta di accesso agli atti(?:\s+(?:pdp|penale))?"
    r"\s+tipo\s+(.+?)\s+stato\s+(.+?)\s+(?:riferimento|identificativo)\s+([\w/-]{1,120})"
    r"\s+(?:nel|del) fascicolo\s+([^;]+?)"
    r"(?:\s*;\s*note:\s*(.+?))?\s*[.!?]?\s*$",
    re.I,
)
_COLLEGA = re.compile(
    r"\s*(?:collega|associa)\s+(?:il )?(?:documento|file)\s+(.+?)\s+come\s+(.+?)"
    r"\s+(?:all['’]|in )?accesso agli atti(?:\s+(?:pdp|penale))?\s+(?:nel|del) fascicolo\s+(.+?)\s*[?!]?\s*$",
    re.I,
)
_NUOVA_ATTIVITA = re.compile(
    r"\s*(?:crea|aggiungi|registra)\s+(?:una )?(?:nuova )?attivit[àa]\s+(.+?)"
    r"(?:\s+priorit[àa]\s+(bassa|media|alta|urgente))?"
    r"\s+(?:di )?accesso agli atti(?:\s+(?:pdp|penale))?\s+(?:nel|del) fascicolo\s+(.+?)\s*[?!]?\s*$",
    re.I,
)
_COMPLETA = re.compile(
    r"\s*(?:completa|chiudi|segna come fatta)\s+(?:l['’])?attivit[àa]\s+(.+?)"
    r"\s+(?:di )?accesso agli atti(?:\s+(?:pdp|penale))?\s+(?:nel|del) fascicolo\s+(.+?)\s*[?!]?\s*$",
    re.I,
)
_GENERA = re.compile(
    r"\s*(?:genera(?:mi)?|prepara(?:mi)?)\s+(?:la |una )?richiesta (?:pdf )?di accesso agli atti"
    r"(?:\s+(?:pdp|penale))?(?:\s+pdf)?\s+(?:del|nel) fascicolo\s+(.+?)\s*[?!]?\s*$",
    re.I,
)
_CONFERMA_ATTIVITA = re.compile(r"\s*conferma attivit[àa] accesso PDP ([a-f0-9]{24})[.!?]?\s*$", re.I)
_AMBITO_ATTIVITA = "attivita_accesso_pdp"
_PER_PAGINA = 8


def accesso_pdp_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    if conferma := _CONFERMA_ATTIVITA.fullmatch(question):
        return _conferma_attivita_pdp(question, conferma[1].casefold())

    match = _RICHIESTA.fullmatch(question)
    genera = _GENERA.fullmatch(question)
    completa = _COMPLETA.fullmatch(question)
    nuova = _NUOVA_ATTIVITA.fullmatch(question)
    collega = _COLLEGA.fullmatch(question)
    registra = _REGISTRA_RICHIESTA.fullmatch(question)
    importa = _IMPORTA.fullmatch(question)
    if not any((match, genera, completa, nuova, collega, registra, importa)):
        return None

    from flask import g
    from pct.formatting import format_date_it, format_datetime_it
    from web.helpers import get_fascicoli
    from web.services.penale_accesso_atti import contesto_generazione, quadro
    from web.services.penale_pdp_contesto import repository
    from web.services.tenant_paths import TenantDataPathError

    if importa:
        categoria, identificativo, riferimento, pagina_raw = "importa", "", importa[1], ""
    elif registra:
        categoria, identificativo, riferimento, pagina_raw = "registra", registra[3], registra[4], ""
    elif collega:
        categoria, identificativo, riferimento, pagina_raw = "collega", collega[1], collega[3], ""
    elif nuova:
        categoria, identificativo, riferimento, pagina_raw = "nuova", "", nuova[3], ""
    elif completa:
        categoria, identificativo, riferimento, pagina_raw = "completa", completa[1], completa[2], ""
    elif genera:
        categoria, identificativo, riferimento, pagina_raw = "genera", "", genera[1], ""
    else:
        categoria, identificativo, riferimento, pagina_raw = match.groups()
    categoria = (categoria or "stato").casefold()
    utente = g.get("utente_corrente")
    fonte = None

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="accesso_atti_pdp")
        elementi = [*(blocchi or []), *([fonte] if fonte else [])]
        if elementi:
            payload["lex_unified_chat"] = {"engine": "Accesso agli atti PDP", "renderer_blocks": elementi}
        return payload

    if not utente or not utente.ha_permesso("fascicoli.leggi"):
        return risposta("Il profilo attivo non consente di consultare il fascicolo.")
    if (genera or completa or nuova or collega or registra or importa) and not utente.ha_permesso("fascicoli.scrivi"):
        return risposta("Il profilo attivo non consente di modificare l’accesso agli atti PDP.")
    if categoria == "pec" and not utente.ha_permesso("messaggi.leggi"):
        return risposta("Il profilo attivo non consente di consultare la PEC.")
    trovati = fascicoli_per_riferimento(get_fascicoli(), riferimento.strip(' “„”«»"'), fascicolo_id)
    if len(trovati) != 1:
        return risposta("Indica un solo fascicolo visibile, usando l’ID oppure il RG con l’ufficio giudiziario.")
    fascicolo = trovati[0]
    base = f"/fascicoli/{quote(str(fascicolo.id), safe='')}"
    try:
        dati = quadro(fascicolo.id, crea_caso=False)
    except (LookupError, ValueError, TenantDataPathError):
        return risposta("L’accesso agli atti PDP richiede un fascicolo penale disponibile.")
    fonte = {"type": "actions", "items": [{"label": "Apri Accesso agli atti", "href": f"{base}?pdp=accesso#penale-pdp"}]}
    if not dati:
        return risposta("Non risulta inizializzato un procedimento PDP nel fascicolo.")

    if genera:
        try:
            caso, revisione = contesto_generazione(fascicolo.id)
        except (LookupError, ValueError, TenantDataPathError) as exc:
            return risposta(str(exc))
        params = urlencode({"pdp": "accesso", "pdp_genera_accesso": revisione})
        fonte["items"].insert(0, {"label": "Apri la conferma della richiesta PDF",
                                  "href": f"{base}?{params}#penale-pdp"})
        scheda = _scheda("Richiesta di accesso agli atti PDP", [
            ("Ufficio del fascicolo", fascicolo.tribunale), ("Ufficio della richiesta", caso.get("office_name")),
            ("Registro", f"{caso.get('register_type') or 'RGNR'} {caso['register_number']}/{caso['register_year']}"),
            ("Assistito", caso.get("assisted_party_name")), ("Difensore", caso.get("defense_counsel_name")),
        ])
        _proponi_azione_accesso_pdp(scheda, fascicolo.id, revisione, {}, azione="genera")
        return risposta("Controlla i dati prima di generare la richiesta PDF nel fascicolo.", [scheda])

    if importa:
        from web.services.penale_accesso_atti import revisione_importazione
        from web.services.penale_pdp_contesto import caso as caso_pdp

        caso = caso_pdp(fascicolo.id, crea=False)
        if not caso or caso["id"] != dati["casoId"]:
            return risposta("Il procedimento PDP è cambiato. Ripeti la richiesta.")
        params = urlencode({"pdp": "accesso", "pdp_importa": revisione_importazione(fascicolo.id, caso)})
        fonte["items"].insert(0, {"label": "Apri l’importazione dei file PDP",
                                  "href": f"{base}?{params}#penale-pdp"})
        return risposta("Seleziona i file scaricati e conferma l’importazione nel fascicolo.", [
            _scheda("Importazione dal PDP", [
                ("Fascicolo", fascicolo.titolo), ("Ufficio del fascicolo", fascicolo.tribunale),
                ("Ufficio nel procedimento PDP", caso.get("office_name")),
                ("Registro", f"{caso.get('register_type') or 'RGNR'} {caso['register_number']}/{caso['register_year']}"),
            ]),
        ])

    if registra:
        from web.services.penale_accesso_atti import STATI_RICHIESTA, TIPI_RICHIESTA, revisione_registrazione
        from web.services.penale_pdp_contesto import caso as caso_pdp

        def opzione(elenco: list[tuple[str, str]], testo: str) -> tuple[str, str] | None:
            chiave = " ".join(testo.strip(' “„”«»"').casefold().split())
            return next(((c, e) for c, e in elenco if chiave in (c.casefold(), e.casefold())), None)

        tipo = opzione(TIPI_RICHIESTA, registra[1])
        stato = opzione(STATI_RICHIESTA, registra[2])
        if tipo is None or stato is None:
            return risposta("Indica il tipo e lo stato previsti nella scheda Accesso agli atti.")
        caso = caso_pdp(fascicolo.id, crea=False)
        if not caso or caso["id"] != dati["casoId"]:
            return risposta("Il procedimento PDP è cambiato. Ripeti la richiesta.")
        richieste = repository().list_access_requests(caso["id"])
        if any(str(r.get("request_reference") or "").strip().casefold() == identificativo.casefold() for r in richieste):
            return risposta("Il riferimento è già registrato nel procedimento PDP del fascicolo.")
        revisione = revisione_registrazione(fascicolo.id, caso, richieste)
        note = (registra[5] or "").strip()
        params = urlencode({"tipo_richiesta": tipo[0], "stato_richiesta": stato[0], "riferimento": identificativo,
                            "revisione_richiesta": revisione})
        fonte["items"].insert(0, {"label": "Apri la registrazione della richiesta PDP",
                                  "href": f"{base}?pdp=accesso#penale-pdp?{params}"})
        scheda = _scheda(tipo[1], [
            ("Fascicolo", fascicolo.titolo), ("Ufficio giudiziario", fascicolo.tribunale), ("Stato", stato[1]),
            ("Riferimento", identificativo), ("Note", note),
        ])
        _proponi_azione_accesso_pdp(scheda, fascicolo.id, revisione, {
            "request_type": tipo[0], "request_status": stato[0], "request_reference": identificativo, "notes": note,
        }, azione="registra")
        return risposta("Controlla lo stato e il riferimento riportati dal portale prima di confermare.", [scheda])

    if collega:
        from web.services.penale_accesso_atti import RUOLI_DOCUMENTO, revisione_collegamento
        from web.services.penale_pdp_contesto import caso as caso_pdp

        chiave = identificativo.strip(' “„”«»"').casefold().removeprefix("id ").strip()
        candidati = [d for d in dati["documentiFascicolo"] if chiave in (d["id"].casefold(), d["nome"].casefold())]
        if len(candidati) != 1:
            return risposta("Indica un solo documento del fascicolo per nome esatto o ID.")
        doc = candidati[0]
        if any(d["documentoId"] == doc["id"] for d in dati["documentiCollegati"]):
            return risposta("Il documento è già collegato all’accesso agli atti del fascicolo.")
        ruolo = " ".join(collega[2].strip(' “„”«»"').casefold().split())
        ruoli = [(c, e) for c, e in RUOLI_DOCUMENTO if ruolo in (c.casefold(), e.casefold())]
        if len(ruoli) != 1:
            return risposta("Indica il ruolo del documento previsto nella scheda Accesso agli atti.")
        codice, etichetta = ruoli[0]
        caso = caso_pdp(fascicolo.id, crea=False)
        if not caso or caso["id"] != dati["casoId"]:
            return risposta("Il procedimento PDP è cambiato. Ripeti la richiesta.")
        try:
            revisione = revisione_collegamento(fascicolo.id, caso, doc["id"], codice)
        except LookupError:
            return risposta("Il documento non è più disponibile nel fascicolo.")
        params = urlencode({"pdp": "accesso", "pdp_collega": doc["id"], "pdp_ruolo_doc": codice,
                            "pdp_revisione_doc": revisione})
        fonte["items"].insert(0, {"label": "Apri la conferma del collegamento PDP",
                                  "href": f"{base}?{params}#penale-pdp"})
        scheda = _scheda(doc["nome"], [
            ("ID documento", doc["id"]), ("Ruolo proposto", etichetta), ("Ufficio giudiziario", fascicolo.tribunale),
        ])
        _proponi_azione_accesso_pdp(scheda, fascicolo.id, revisione, {"documento": doc["id"], "ruolo": codice}, azione="collega")
        return risposta("Controlla il documento e il ruolo prima di confermare il collegamento.", [scheda])

    if nuova:
        from web.services.penale_accesso_atti import PRIORITA, revisione_nuova_attivita
        from web.services.penale_pdp_contesto import caso as caso_pdp

        titolo = nuova[1].strip(' “„”«»"')
        if not titolo:
            return risposta("Indica il titolo dell’attività da registrare.")
        caso = caso_pdp(fascicolo.id, crea=False)
        if not caso or caso["id"] != dati["casoId"]:
            return risposta("Il procedimento PDP è cambiato. Ripeti la richiesta.")
        priorita = (nuova[2] or "media").casefold()
        codice, etichetta = next((c, e) for c, e in PRIORITA if e.casefold() == priorita)
        revisione = revisione_nuova_attivita(fascicolo.id, caso)
        parametri = urlencode({"titolo": titolo, "priorita": codice, "revisione": revisione})
        fonte["items"].insert(0, {"label": "Apri la nuova attività PDP",
                                  "href": f"{base}?pdp=accesso#penale-pdp?{parametri}"})
        scheda = _scheda(titolo, [("Priorità", etichetta), ("Ufficio giudiziario", fascicolo.tribunale)])
        _proponi_azione_accesso_pdp(scheda, fascicolo.id, revisione, {"title": titolo, "priority": codice}, azione="crea")
        return risposta("Controlla i dati prima di creare l’attività PDP.", [scheda])

    if completa:
        from pct.deposito_documenti import revisione_deposito

        chiave = " ".join(identificativo.strip(' “„”«»"').casefold().removeprefix("id ").split())
        candidati = [t for t in repository().list_tasks(dati["casoId"], only_open=True)
                     if chiave in (t["id"].casefold(), " ".join(t["title"].casefold().split()))]
        if len(candidati) != 1:
            return risposta("Indica una sola attività aperta con l’ID o il titolo esatto nel fascicolo.")
        task = candidati[0]
        revisione = revisione_deposito(dati["casoId"], task)
        params = urlencode({"pdp": "accesso", "pdp_attivita": task["id"], "pdp_attivita_rev": revisione})
        fonte["items"].insert(0, {"label": "Apri la conferma dell’attività PDP",
                                  "href": f"{base}?{params}#penale-pdp"})
        scheda = _scheda(task["title"], [
            ("ID", task["id"]), ("Ufficio giudiziario", fascicolo.tribunale),
            ("Scadenza", format_datetime_it(task.get("due_at"))), ("Descrizione", task.get("description")),
        ])
        _proponi_azione_accesso_pdp(scheda, fascicolo.id, revisione, {"task": task["id"]}, azione="completa")
        return risposta("Controlla l’attività prima di confermarne il completamento.", [scheda])

    locali = {d.id for d in fascicolo.documenti if not d.eliminato_il}

    def documento(voce: dict, relazione: str = "") -> dict:
        scheda = _scheda(voce["titolo"], [
            ("Ruolo", voce["ruolo"]), ("Collegamento alla richiesta", relazione), ("Fonte", voce["fonte"]),
            ("Firma registrata", "Sì" if voce["firmato"] else "No"), ("Archiviato il", format_datetime_it(voce["quando"])),
        ])
        if voce["documentoId"] in locali:
            scheda["actions"] = [{"label": "Apri il documento nel fascicolo", "href": _documento_href(base, voce["documentoId"])}]
        return scheda

    if categoria in {"richiesta", "richieste"}:
        richieste = dati["richieste"]
        if identificativo:
            chiave = identificativo.casefold()
            richieste = [r for r in richieste if chiave in (r["id"].casefold(), r["riferimento"].casefold())]
            if len(richieste) != 1:
                return risposta("Indica una sola richiesta di accesso agli atti del fascicolo per ID o riferimento.")
        righe = [_scheda(r["tipo"], [
            ("ID", r["id"]), ("Riferimento", r["riferimento"]), ("Stato registrato", r["statoEtichetta"]),
            ("Depositata il", format_datetime_it(r["depositataIl"])), ("Download fino al", format_datetime_it(r["downloadFinoAl"])),
            ("Pagamento richiesto", "Sì" if r["pagamento"] else "No"), ("Importo in euro", r["importo"]),
            ("Gratuito patrocinio", "Sì" if r["gratuitoPatrocinio"] else "No"), ("Note", r["note"]),
        ]) for r in richieste]
        if identificativo:
            legami = repository().documenti_richiesta_accesso(dati["casoId"], richieste[0]["id"])
            righe.extend(documento(d, legami[d["id"]]) for d in dati["documentiCollegati"] if d["id"] in legami)
    elif categoria == "documenti":
        righe = [documento(d) for d in dati["documentiCollegati"]]
    elif categoria in {"attività", "attivita"}:
        righe = [_scheda(t["titolo"], [
            ("ID", t["id"]), ("Tipo", t["tipo"]), ("Priorità", t["prioritaEtichetta"]), ("Scadenza", format_date_it(t["scadenza"])),
            ("Stato", "Aperta" if t["aperta"] else "Chiusa"), ("Descrizione", t["descrizione"]),
        ]) for t in dati["attivita"]]
    elif categoria == "cronologia":
        righe = [_scheda(e["titolo"], [
            ("Quando", format_datetime_it(e["quando"])), ("Fonte", e["fonte"]), ("Descrizione", e["descrizione"]),
        ]) for e in dati["cronologia"]]
    elif categoria == "pec":
        righe = [_scheda(m["oggetto"], [
            ("Mittente", m["mittente"]), ("Data", format_datetime_it(m["data"])),
            ("Avviso di download", "Sì" if m["avvisoDownload"] else "No"),
        ]) for m in dati["pec"]]
    else:
        download = dati["download"]
        righe = [_scheda("Accesso agli atti PDP", [
            ("Ufficio giudiziario", fascicolo.tribunale), ("Richieste", len(dati["richieste"])),
            ("Documenti collegati", len(dati["documentiCollegati"])), ("Attività aperte", sum(t["aperta"] for t in dati["attivita"])),
            ("Stato del download", download["stato"]), ("Disponibile fino al", format_datetime_it(download["finoAl"])),
        ]), *[_scheda(c["titolo"], [
            ("Stato", "Completato" if c["fatto"] else "Da completare"), ("Dettaglio", c["dettaglio"]),
        ]) for c in dati["checklist"]]]
    if not righe:
        return risposta("La sezione richiesta non contiene voci registrate per questo fascicolo.")
    pagina = int(pagina_raw or 1)
    pagine = (len(righe) + _PER_PAGINA - 1) // _PER_PAGINA
    if pagina > pagine:
        return risposta(f"La sezione è disponibile in {pagine} pagine.")
    if pagine > 1:
        sezione = f"{categoria} di " if match[1] else ""
        if identificativo:
            sezione = f"{categoria} ID {identificativo} di "
        comando = f"Mostra {sezione}accesso agli atti PDP del fascicolo ID {fascicolo.id}"
        if pagina > 1:
            fonte["items"].append({"label": "Pagina precedente", "prompt": f"{comando} pagina {pagina - 1}"})
        if pagina < pagine:
            fonte["items"].append({"label": "Pagina successiva", "prompt": f"{comando} pagina {pagina + 1}"})
    inizio = (pagina - 1) * _PER_PAGINA
    return risposta(f"Accesso agli atti del fascicolo «{fascicolo.titolo}». Pagina {pagina} di {pagine}.",
                    righe[inizio:inizio + _PER_PAGINA])

def _proponi_azione_accesso_pdp(scheda: dict, fid: str, revisione: str, dati: dict, *, azione: str) -> None:
    from flask import g, session

    from .conferme_operazioni import crea_conferma

    nonce = secrets.token_hex(12)
    crea_conferma(_AMBITO_ATTIVITA, nonce, {
        "utente": str(g.utente_corrente.id), "studio": session.get("tenant_slug"), "creato": time.time(),
        "fascicolo": fid, "revisione": revisione, "dati": dati, "azione": azione,
    })
    scheda["actions"] = [{
        "label": {"genera": "Conferma generazione del PDF", "completa": "Conferma completamento",
                  "crea": "Conferma nuova attività", "collega": "Conferma collegamento del documento",
                  "registra": "Conferma registrazione della richiesta"}[azione],
        "kind": "mutation", "requires_confirmation": True, "prompt": f"Conferma attività accesso PDP {nonce}",
    }]


def _conferma_attivita_pdp(question: str, nonce: str) -> dict:
    from flask import g, session

    from web.services.penale_accesso_atti import (
        collega_da_proposta, completa_attivita_da_proposta, crea_attivita_da_proposta, genera_da_proposta,
        registra_richiesta_da_proposta,
    )
    from .conferme_operazioni import TTL, percorso_conferma

    def risposta(testo: str, scheda: dict | None = None) -> dict:
        esito = direct_answer_payload(question, testo, query_type=_AMBITO_ATTIVITA)
        if scheda:
            esito["lex_unified_chat"] = {"engine": "Accesso agli atti PDP", "renderer_blocks": [scheda]}
        return esito

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("fascicoli.leggi", "fascicoli.scrivi")):
        return risposta("Il profilo attivo non consente di aggiornare l’accesso agli atti PDP.")
    percorso = percorso_conferma(_AMBITO_ATTIVITA, nonce)
    try:
        proposta = json.loads(percorso.read_text(encoding="utf-8"))
        if (proposta["utente"] != str(utente.id) or proposta["studio"] != session.get("tenant_slug")
                or time.time() - proposta["creato"] > TTL):
            return risposta("La conferma non è più disponibile. Riapri la proposta.")
        if not fascicolo_accessibile(proposta["fascicolo"]):
            return risposta("Indica un fascicolo penale visibile.")
        percorso.unlink()
    except (FileNotFoundError, ValueError):
        return risposta("La conferma non è più disponibile. Riapri la proposta.")
    fid = proposta["fascicolo"]
    try:
        azione = proposta.get("azione") or ("genera" if proposta.get("genera") else "completa" if proposta.get("task") else "crea")
        if azione == "registra":
            registra_richiesta_da_proposta(fid, proposta["revisione"], dati_richiesta=proposta["dati"])
            return risposta("Richiesta di accesso agli atti PDP registrata in IUSENTRA.")
        if azione == "collega":
            dati = proposta["dati"]
            collega_da_proposta(fid, dati["documento"], dati["ruolo"], proposta["revisione"], dalla_chat=True)
            return risposta("Documento collegato all’accesso agli atti PDP.")
        if azione == "genera":
            esito = genera_da_proposta(fid, proposta["revisione"])
            documento_id = esito["documentoId"]
            base = f"/fascicoli/{quote(fid, safe='')}"
            scheda = _scheda(esito["nome"], [("Riferimento richiesta", esito["riferimento"])])
            scheda["actions"] = [
                {"label": "Apri la richiesta PDF", "href": _documento_href(base, documento_id)},
                {"label": "Scarica la richiesta PDF", "kind": "download",
                 "href": f"{base}/documenti/{quote(documento_id, safe='')}/scarica"},
            ]
            return risposta("Richiesta di accesso PDP generata e salvata nel fascicolo.", scheda)
        if azione == "completa":
            task = proposta.get("task") or proposta["dati"]["task"]
            completa_attivita_da_proposta(fid, task, proposta["revisione"])
            return risposta("Attività PDP completata.")
        crea_attivita_da_proposta(fid, proposta["revisione"], dati_attivita=proposta["dati"])
    except (LookupError, ValueError) as exc:
        return risposta(str(exc).strip("'"))
    return risposta("Attività PDP creata in IUSENTRA.")
