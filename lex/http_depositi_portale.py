"""Consultazione dei depositi amministrativi PAT e penali PDP del fascicolo."""
from __future__ import annotations

import json
import re
import secrets
import time
from urllib.parse import quote, urlencode

from .fascicolo_accesso import fascicolo_accessibile, fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload

_RICHIESTA = re.compile(
    r"\s*(?:leggi|mostra(?:mi)?|consulta|elenca|apri)\s+(?:(?:il|i|la|le|gli) )?"
    r"(quadro|procedimento|atto impugnato|contributo unificato|versamento|depositi|deposito|documenti|registri|udienze|parti|soggetti)\s+(pat|formweb|pdp|amministrativ[oi]|penal[ei])"
    r"(?:\s+(?:con )?id ([a-z0-9_/-]{1,200}))?\s+del fascicolo"
    r"(?:\s+(?!pagina\s+[1-9]\d{0,4}\s*[?!]?\s*$)(.+?))?"
    r"(?:\s+pagina ([1-9]\d{0,4}))?\s*[?!]?\s*$",
    re.I,
)
_EXCEL_PARTI = re.compile(
    r"\s*(?:prepara(?:mi)?|scarica|esporta)\s+(?:il |l['’])?(?:foglio )?(?:excel|xlsx)"
    r"\s+(?:(?:dei|delle|per i|per le) )?(ricorrenti|resistenti|controinteressati)"
    r"\s+(?:pat|formweb)\s+del fascicolo\s+(.+?)\s*[?!]?\s*$",
    re.I,
)
_PREPARA_PDP = re.compile(
    r"\s*(?:prepara(?:mi)?|crea)\s+(?:una bozza di |il )?deposito\s+(?:pdp|penale)\s+atto\s+(.+?)"
    r"\s+con (?:il )?(?:documento|file)\s+(.+?)\s+(?:nel|del) fascicolo\s+([^;]+?)"
    r"(?:\s*;\s*abilitante(?: ID)?\s+([a-z0-9_-]+))?"
    r"(?:\s*;\s*allegati?(?: ID)?\s+([a-z0-9_-]+(?:\s*,\s*[a-z0-9_-]+)*))?\s*[.!?]?\s*$",
    re.I,
)
_CONFERMA_PREPARA_PDP = re.compile(r"\s*conferma preparazione deposito PDP ([a-f0-9]{24})[.!?]?\s*$", re.I)
_AMBITO_PREPARA_PDP = "preparazione_deposito_pdp"
_SCHEDA_DEPOSITO_PDP = re.compile(
    r"\s*(?:leggi|consulta|mostra(?:mi)?|apri)\s+(?:la )?scheda\s+(?:di compilazione\s+)?del deposito"
    r"\s+(?:pdp|penale)\s+(?:(?:id|identificativo) )?([a-z0-9_/-]{1,200})"
    r"\s+(?:del|nel) fascicolo\s+(.+?)(?:\s+pagina ([1-9]\d{0,4}))?\s*[?!]?\s*$",
    re.I,
)
_CATALOGO_PDP = re.compile(
    r"\s*(?:elenca|consulta|mostra(?:mi)?|cerca)\s+(?:(?:il|gli) )?(catalogo atti|atti successivi|atti iniziali|atti)"
    r"\s+(?:pdp|penali)\s*(?:cerca\s+(.+?)\s+)?(?:del|nel) fascicolo\s+(.+?)"
    r"(?:\s+pagina ([1-9]\d{0,4}))?\s*[?!]?\s*$",
    re.I,
)
_SCHEDA_ATTO_PDP = re.compile(
    r"\s*(?:leggi|consulta|mostra(?:mi)?|apri)\s+(?:la )?scheda (?:dell['’])?atto\s+(?:pdp|penale)"
    r"\s+(.+?)\s+(?:del|nel) fascicolo\s+(.+?)\s*[?!]?\s*$",
    re.I,
)
_PROCEDIMENTO_PDP = re.compile(
    r"\s*(?:registra|segna|imposta)\s+(?:il )?procedimento\s+(?:pdp|penale)\s+(?:come|a)\s+"
    r"(autorizzato|non autorizzato|avocato|non avocato)\s+(?:nel|del) fascicolo\s+(.+?)\s*[?!]?\s*$",
    re.I,
)
_CONFERMA_PROCEDIMENTO_PDP = re.compile(r"\s*conferma procedimento PDP ([a-f0-9]{24})[.!?]?\s*$", re.I)
_AMBITO_PROCEDIMENTO_PDP = "procedimento_pdp"
_SOGGETTO_PDP = re.compile(
    r"\s*(?:aggiungi|registra|associa)\s+(?:il )?soggetto\s+(?:pdp|penale)\s+(.+?)\s+come\s+(.+?)"
    r"\s+(?:del|nel) fascicolo\s+(.+?)\s*[?!]?\s*$",
    re.I,
)
_CONFERMA_SOGGETTO_PDP = re.compile(r"\s*conferma soggetto PDP ([a-f0-9]{24})[.!?]?\s*$", re.I)
_AMBITO_SOGGETTO_PDP = "soggetto_pdp"
_NUOVO_REGISTRO_PDP = re.compile(
    r"\s*(?:aggiungi|registra)\s+(?:il |un )?registro\s+(?:pdp|penale)\s+"
    r"(?:(?:tipo\s+)?([a-z])\s+)?([0-9]{1,8})\s*/\s*([12][0-9]{3})\s+(?:ufficio|per)\s+(.+?)"
    r"\s+(?:del|nel) fascicolo\s+([^;]+?)"
    r"(?:\s*;\s*sede:\s*(.+?))?\s*[.!?]?\s*$",
    re.I,
)
_CONFERMA_REGISTRO_PDP = re.compile(r"\s*conferma registro PDP ([a-f0-9]{24})[.!?]?\s*$", re.I)
_AMBITO_REGISTRO_PDP = "registro_pdp"
_IMPORTA_EXPORT_PDP = re.compile(
    r"\s*(?:importa|carica)\s+(?:l['’])?export\s+(?:pdp|penale)"
    r"(?:\s+(?:tipo )?(procedimenti|depositi|udienze))?\s+(?:del|nel) fascicolo\s+([^;]+?)"
    r"(?:\s*;\s*documento ID\s+([a-z0-9_-]+))?\s*[.!?]?\s*$",
    re.I,
)
_CONFERMA_EXPORT_PDP = re.compile(r"\s*conferma importazione export PDP ([a-f0-9]{24})[.!?]?\s*$", re.I)
_AMBITO_EXPORT_PDP = "export_pdp_archiviato"
_REGISTRA_RICEVUTA_PDP = re.compile(
    r"\s*(?:registra|carica|archivia)\s+(?:(?:la|il) |l['’])?(ricevuta|esito)\s+(?:del )?deposito\s+(?:pdp|penale)"
    r"\s+(?:(?:id|identificativo) )?([a-z0-9_/-]{1,200})\s+(?:del|nel) fascicolo\s+([^;]+?)"
    r"(?:\s*;\s*documento ID\s+([a-z0-9_-]+))?\s*[.!?]?\s*$",
    re.I,
)
_CONFERMA_RICEVUTA_PDP = re.compile(r"\s*conferma ricevuta PDP ([a-f0-9]{24})[.!?]?\s*$", re.I)
_AMBITO_RICEVUTA_PDP = "ricevuta_pdp_archiviata"
_CONFERMA_STATO_PDP = re.compile(r"\s*conferma stato deposito PDP ([a-f0-9]{24})[.!?]?\s*$", re.I)
_AMBITO_STATO_PDP = "stato_deposito_pdp"
_STATO_PDP = re.compile(
    r"\s*(?:aggiorna|cambia)\s+(?:il )?deposito\s+(?:pdp|penale)\s+(?:(?:id|identificativo) )?"
    r"([a-z0-9_/-]{1,200})\s+(?:come|a|in)\s+(.+?)\s+(?:nel|del) fascicolo\s+(.+?)\s*[?!]?\s*$",
    re.I,
)
_DETTAGLIO_PAT = re.compile(
    r"\s*(?:leggi|mostra(?:mi)?|consulta|apri)\s+(?:il )?dettaglio\s+(?:del )?deposito"
    r"\s+(?:pat|formweb|amministrativo)\s+(id|identificativo)\s+([^;\r\n]+?)"
    r"\s+(?:del|nel) fascicolo\s+(.+?)\s*[?!]?\s*$",
    re.I,
)
_DETTAGLIO_PDP = re.compile(
    r"\s*(?:leggi|mostra(?:mi)?|consulta|apri)\s+(?:(?:il|la|i|l['’])\s*)?"
    r"(ricevuta|esito|controlli|dettaglio)\s+(?:del )?deposito\s+(?:pdp|penale)"
    r"\s+(?:con )?(?:id |identificativo )?([a-z0-9_/-]{1,200})\s+(?:del|nel) fascicolo\s+(.+?)\s*[?!]?\s*$",
    re.I,
)
_SCHEDA_COMPILAZIONE = re.compile(
    r"\s*(?:(?:prepara(?:mi)?|mostra(?:mi)?|leggi|consulta|apri)\s+(?:la )?scheda|apri\s+(?:il )?deposito)"
    r"\s+(?:pat|formweb)"
    r"(?:\s+(?:tipo|per)\s+(.+?))?\s+(?:nel|del) fascicolo\s+(.+?)"
    r"(?:\s+pagina ([1-9]\d{0,4}))?\s*[?!]?\s*$",
    re.I,
)
_VERIFICA_RIEPILOGO = re.compile(
    r"\s*(?:verifica|controlla)\s+(?:il )?riepilogo\s+(?:pat|formweb)\s+(?:file\s+|documento\s+)?(.+?)"
    r"\s+(?:nel|del) fascicolo\s+(.+?)(?:\s+pagina ([1-9]\d{0,4}))?\s*[?!]?\s*$",
    re.I,
)
_REGISTRA_PAT = re.compile(
    r"\s*(?:registra|annota)\s+(?:il |un )?deposito\s+(?:pat|formweb)\s+tipo\s+(.+?)"
    r"\s+(?:nel|del) fascicolo\s+(.+?)\s*[?!]?\s*$",
    re.I,
)
_AGGIORNA_PAT = re.compile(
    r"\s*(?:aggiorna|cambia)\s+(?:il )?deposito\s+(?:pat|formweb)\s+(?:id )?([\w/-]{1,200})"
    r"\s+(?:come|a|in)\s+(in preparazione|riepilogo verificato|inviato|depositato|rifiutato)"
    r"\s+(?:nel|del) fascicolo\s+(.+?)\s*[?!]?\s*$",
    re.I,
)
_CONFERMA_LETTI = re.compile(
    r"\s*(?:conferma|usa)\s+(?:i )?dati\s+(?:letti|rilevati|estratti)\s+(?:pat|formweb)"
    r"\s+(?:nel|del) fascicolo\s+(.+?)\s*[?!]?\s*$",
    re.I,
)
_RUOLO_PARTE = re.compile(
    r"\s*(?:imposta|assegna|cambia)\s+(?:il )?ruolo\s+(?:pat|formweb)\s+(?:di|per)\s+(.+?)"
    r"\s+(?:come|a|in)\s+(ricorrente|resistente|controinteressato|escludi|non nel deposito)"
    r"\s+(?:nel|del) fascicolo\s+(.+?)\s*[?!]?\s*$",
    re.I,
)
_RUOLI_EXCEL = {"ricorrenti": "ricorrente", "resistenti": "resistente", "controinteressati": "controinteressato"}
_PER_PAGINA = 8


def _scheda(titolo: str, campi: list[tuple]) -> dict:
    return {"type": "client_card", "title": titolo,
            "fields": [{"label": label, "value": str(valore)} for label, valore in campi if valore not in ("", None)]}


def _documento_href(base: str, identificativo: str) -> str:
    return f"{base}/documenti/{quote(identificativo, safe='')}/visualizza"


def scheda_deposito_pat(deposito: dict) -> dict:
    from pct.formatting import format_datetime_it

    riepilogo = deposito.get("riepilogo") or {}
    return _scheda(deposito.get("tipo") or "Deposito Formweb", [
        ("ID deposito", deposito["id"]),
        ("Stato registrato", deposito.get("stato")),
        ("Identificativo del portale", deposito.get("identificativo")),
        ("Creato il", format_datetime_it(deposito.get("creatoIl"))),
        ("Aggiornato il", format_datetime_it(deposito.get("aggiornatoIl"))),
        ("Note", deposito.get("note")),
        ("Esito riepilogo", ("Conforme" if riepilogo.get("conforme") else "Da verificare") if riepilogo else ""),
    ])


def _righe_pat(dati: dict, richiesta: str, base: str) -> list[dict]:
    from pct.formatting import format_datetime_it

    if richiesta == "depositi":
        return [_scheda(f"Deposito PAT {voce['id']}", [
            ("Tipo", voce.get("tipo")), ("Stato registrato", voce.get("stato")),
            ("Identificativo Formweb", voce.get("identificativo")), ("Aggiornamento", format_datetime_it(voce.get("aggiornatoIl"))),
            ("Riepilogo", (voce.get("riepilogo") or {}).get("titolo")), ("Note", voce.get("note")),
        ]) for voce in dati["depositi"]]
    if richiesta == "documenti":
        return [{
            **_scheda(doc["nome"], [
                ("Ruolo PAT", doc["ruolo"]), ("Firma", doc["firma"]), ("Impronta SHA-256", doc["sha256"]),
                ("Classificazione", "Scelta registrata" if doc["sceltaAvvocato"] else "Proposta da verificare"),
                ("Controlli sui metadati", " · ".join(esito["messaggio"] for esito in doc["esiti"])),
            ]),
            "actions": [{"label": "Apri il documento nel fascicolo", "href": _documento_href(base, doc["id"])}],
        } for doc in dati["documenti"]]
    if richiesta == "parti":
        return [_scheda(
            voce.get("denominazione") or " ".join(filter(None, (voce.get("cognome"), voce.get("nome")))),
            [("Ruolo nel Formweb", voce.get("ruolo")), ("Codice fiscale", voce.get("codiceFiscale")),
             ("PEC", voce.get("pec")), ("Fonte", voce.get("fonte")),
             ("Dati mancanti", " · ".join(voce.get("mancanti") or []))],
        ) for voce in dati["parti"]]
    from pct.pat_formweb import catalogo

    proc = dati["procedimento"]
    contrib = dati["contributo"]
    sede = proc.get("sede") or ""
    tipo = proc.get("tipoRicorso")
    dati_catalogo = catalogo.catalogo()
    nome_sede = next((v["descrizione"] for v in dati_catalogo["sedi"] if v["codice"] == sede), sede)
    nome_tipo = next((v["descrizione"] for v in catalogo.tipi_ricorso(sede) if v["codice"] == tipo), tipo)
    righe = []
    if richiesta in {"quadro", "procedimento"}:
        righe.append(_scheda("Procedimento PAT", [
            ("Ufficio del fascicolo", dati["fascicolo"]["ufficio"]), ("Sede Formweb", nome_sede),
            ("NRG", proc.get("nrg")), ("Oggetto", proc.get("oggetto")), ("Tipo di ricorso", nome_tipo),
            ("Posizione dell’assistito", proc.get("posizione")), ("Materia", proc.get("materia")),
            ("Valore della controversia", proc.get("valore")), ("Fax", proc.get("fax")),
            ("Finanziamento PNRR", _indicatore(proc, "pnrr")),
            ("Istanze ante causam", _indicatore(proc, "anteCausam")),
            ("Difensore cassazionista", _indicatore(proc, "cassazionista")),
            ("Istanze", " · ".join(proc.get("istanze") or [])),
            ("Depositi registrati", len(dati["depositi"])), ("Documenti", len(dati["documenti"])),
        ]))
        for campo, voce in dati["letti"].items():
            righe.append(_scheda(f"{campo.upper()} da verificare", [
                ("Valore rilevato", voce.get("valore")), ("Fonte", voce.get("fonte")),
                ("Documenti", " · ".join(voce.get("documenti") or [])),
            ]))
    if richiesta in {"quadro", "procedimento", "atto impugnato"}:
        atto = proc.get("attoImpugnato") or {}
        righe.append(_scheda("Atto impugnato", [
            ("Autorità emanante", atto.get("organo")), ("Tipo", atto.get("altroTipo") or atto.get("tipo")),
            ("Numero", atto.get("numero")), ("Anno", atto.get("anno")),
            ("Indicazione", "Non indicato o non conosciuto" if atto.get("nonIndicato") else
             "Nessun dato registrato" if not atto else ""),
        ]))
    if richiesta in {"quadro", "procedimento", "contributo unificato", "versamento"}:
        if richiesta != "versamento":
            righe.append(_scheda("Contributo unificato PAT", [
                ("Tipologia registrata", proc.get("cuTipologia")), ("Esenzione registrata", proc.get("esenzione")),
                ("Importo proposto in euro", contrib.get("importo")), ("Esenzione proposta", contrib.get("esenzione")),
                ("Nota del calcolatore", contrib.get("nota")),
            ]))
        f24 = contrib["versamentoDati"]
        righe.append(_scheda("Versamento del contributo PAT", [
            ("Dati del quadro", contrib.get("versamento") or "Nessun versamento registrato"),
            ("Data F24", f24.get("data")), ("Importo versato in euro", f24.get("importo")),
            ("Protocollo telematico", f24.get("estremi")), ("Codice tributo", f24.get("codiceTributo")),
            ("Numero riga F24", f24.get("numeroRiga")), ("Elementi identificativi", f24.get("elementi")),
            ("Versamento per altro ufficio", _indicatore(f24, "altroUfficio")),
        ]))
    return righe


def _indicatore(dati: dict, campo: str) -> str:
    if campo not in dati:
        return ""
    return "Sì" if dati[campo] else "No"


def _dettaglio_pdp(dati: dict, deposito: dict, categoria: str, base: str) -> list[dict]:
    from pct.formatting import format_datetime_it

    quadro = _righe_pdp({**dati, "depositi": [deposito]}, "depositi", base)[0]
    quadro["fields"].extend(_scheda("", [
        ("Registro", deposito["registro"]), ("Data di arrivo registrata", format_datetime_it(deposito["dataArrivo"])),
        ("Ultimo aggiornamento", format_datetime_it(deposito["aggiornatoIl"])),
    ])["fields"])
    righe = [quadro]
    if categoria in {"ricevuta", "dettaglio"}:
        verifica = deposito["verificaRicevuta"]
        if verifica.get("messaggio"):
            righe.append(_scheda("Confronto registrato della ricevuta", [
                ("Esito", verifica["messaggio"]), ("Campi corrispondenti", verifica.get("corrispondenti")),
                ("Campi confrontati", verifica.get("totale")),
            ]))
            righe.extend(_scheda(v.get("etichetta") or v["campo"], [
                ("Letto nella ricevuta", v.get("letto")), ("Atteso nel deposito", v.get("atteso")),
                ("Esito", "Corrisponde" if v.get("ok") else "Non corrisponde"),
            ]) for v in verifica.get("voci") or [])
        else:
            righe.append(_scheda("Ricevuta", [("Confronto", "Nessun confronto registrato con il deposito preparato")]))
    if categoria in {"controlli", "dettaglio"}:
        controlli = deposito["controlli"]
        for voce in controlli.get("esiti") or []:
            righe.append(_scheda(voce.get("codice") or "Controllo", [
                ("Livello", voce.get("livello")), ("Esito registrato", voce.get("messaggio")),
            ]))
        if not controlli.get("esiti"):
            righe.append(_scheda("Controlli del deposito", [("Esito", "Nessun dettaglio registrato")]))
    if categoria == "esito":
        disponibili = {d["id"] for d in dati["documenti"]}
        if deposito.get("esitoId") not in disponibili:
            righe.append(_scheda("Documento di esito", [("Archivio del fascicolo", "Esito PDF non disponibile")]))
    return righe


def _righe_pdp(dati: dict, richiesta: str, base: str) -> list[dict]:
    from pct.formatting import format_datetime_it

    if richiesta == "depositi":
        righe = []
        disponibili = {d["id"] for d in dati["documenti"]}
        for voce in dati["depositi"]:
            riga = _scheda(f"Deposito PDP {voce['id']}", [
                ("Atto", voce.get("attoNome")), ("Ufficio", voce.get("ufficioEtichetta")),
                ("Stato registrato", voce.get("statoEtichetta")), ("Identificativo PDP", voce.get("identificativo")),
                ("Data invio registrata", format_datetime_it(voce.get("dataInvio"))), ("Fonte", voce.get("fonte")),
                ("Motivazione", voce.get("motivazione")),
            ])
            riga["actions"] = [
                {"label": label, "href": _documento_href(base, voce[chiave])}
                for chiave, label in (("ricevutaId", "Apri la ricevuta locale"), ("esitoId", "Apri l’esito locale"))
                if voce.get(chiave) in disponibili
            ]
            righe.append(riga)
        return righe
    if richiesta == "documenti":
        return [{
            **_scheda(doc["nome"], [("Firma registrata", "Sì" if doc["firmato"] else "No"), ("Data", doc["data"])]),
            "actions": [{"label": "Apri il documento nel fascicolo", "href": _documento_href(base, doc["id"])}],
        } for doc in dati["documenti"]]
    if richiesta == "registri":
        return [_scheda(f"{voce['numero']}/{voce['anno']}", [
            ("Ufficio", voce.get("ufficioNome") or voce.get("ufficioEtichetta")), ("Registro", voce.get("registro")),
            ("Magistrato", voce.get("magistrato")), ("Protocollo", voce.get("protocollo")),
        ]) for voce in dati["registri"]]
    if richiesta == "soggetti":
        return [_scheda(voce["nome"], [
            ("ID", voce["id"]), ("Ruolo PDP", voce["ruoloEtichetta"]), ("Codice fiscale", voce["codiceFiscale"]),
            ("Natura", voce["natura"]), ("Fonte", voce["fonte"]),
        ]) for voce in dati["soggetti"]]
    if richiesta == "udienze":
        return [_scheda(voce.get("causale") or "Udienza", [
            ("Quando", format_datetime_it(voce.get("quando"))), ("Ufficio", voce.get("ufficio")),
            ("Aula", voce.get("aula")), ("Luogo", voce.get("luogo")),
        ]) for voce in dati["udienze"]]
    proc = dati["procedimento"]
    return [_scheda("Procedimento PDP", [
        ("Ufficio del fascicolo", dati["fascicolo"]["tribunale"]), ("RG", dati["fascicolo"]["rg"]),
        ("Autorizzazione registrata", "Sì" if proc["autorizzato"] else "Da verificare"),
        ("Depositi registrati", len(dati["depositi"])), ("Registri", len(dati["registri"])),
    ])]


def _tipo_deposito(richiesta: str) -> dict | None:
    from pct.pat_formweb.catalogo import DEPOSITI

    chiave = " ".join(richiesta.strip(' “„”«»"').casefold().split())
    trovati = [v for v in DEPOSITI if chiave in (v["id"].casefold(), v["nome"].casefold())]
    return trovati[0] if len(trovati) == 1 else None


def _compilazione_pat(dati: dict, tipo: str, base: str, pagina: int) -> tuple[str, list[dict]]:
    from pct.pat_formweb.scheda import scheda

    guida = scheda(dati, tipo)
    stati = {"ok": "Pronto", "manca": "Da indicare", "verifica": "Da verificare", "facoltativo": "Facoltativo"}
    gruppi = [(sezione["titolo"], riga) for sezione in guida["sezioni"] for riga in sezione["righe"]]
    pagine = max(1, (len(gruppi) + _PER_PAGINA - 1) // _PER_PAGINA)
    apertura = f"{base}?{urlencode({'pat': 'scheda', 'pat_tipo': tipo})}#pat-formweb"
    quadro = _scheda(guida["nome"], [
        ("Fascicolo", dati["fascicolo"]["titolo"]), ("Ufficio giudiziario", dati["fascicolo"]["ufficio"]),
        ("Stato", "Pronto per il Formweb" if guida["pronto"] else "Dati da completare o verificare"),
        ("Campi da indicare", len(guida["mancanti"])), ("Campi da verificare", len(guida["daVerificare"])),
        ("Sezioni del modulo", " · ".join(sezione["titolo"] for sezione in guida["sezioni"])),
    ])
    quadro["actions"] = [
        {"label": "Apri la scheda di compilazione", "href": apertura},
        {"label": "Apri il tipo di deposito sul portale Formweb", "href": guida["link"]},
    ]
    if pagina > pagine:
        return f"La scheda di compilazione è disponibile in {pagine} pagine.", [quadro]
    inizio = (pagina - 1) * _PER_PAGINA
    righe = []
    for sezione, riga in gruppi[inizio:inizio + _PER_PAGINA]:
        voce = _scheda(riga["etichetta"], [
            ("Sezione", sezione), ("Valore", riga["valore"]), ("Stato", stati[riga["stato"]]),
            ("Natura del documento", riga.get("descrizione")), ("Indicazioni", riga.get("nota")),
        ])
        if correzione := riga.get("risolvi"):
            destinazione = correzione.get("href") or f"{base}?{urlencode({'pat': correzione['scheda']})}#pat-formweb"
            voce["actions"] = [{"label": correzione["etichetta"], "href": destinazione}]
        righe.append(voce)
    return f"Scheda di compilazione Formweb. Pagina {pagina} di {pagine}.", [quadro, *righe]


def _compilazione_pdp(fascicolo: object, dati: dict, base: str) -> list[dict]:
    deposito, scheda = dati["deposito"], dati["scheda"]
    righe = [_scheda(deposito["attoNome"], [
        ("ID deposito", deposito["id"]), ("Stato registrato", deposito["statoEtichetta"]),
        ("Canale indicato", (scheda.get("canale") or {}).get("etichetta")),
        ("Istruzioni del modulo", (scheda.get("canale") or {}).get("nota")),
    ])]
    for sezione in scheda["sezioni"]:
        if sezione["voci"]:
            righe.append(_scheda(sezione["titolo"], [
                campo for v in sezione["voci"] for campo in (
                    (v["etichetta"], v["valore"]), ("Indicazioni", v.get("nota")),
                )
            ]))
    locali = {d.id: d for d in getattr(fascicolo, "documenti", []) if not d.eliminato_il}
    for doc in deposito["file"]:
        live = locali.get(doc.get("documentoId"))
        impronta = str(doc.get("sha256") or "").casefold()
        esatta = live is not None and impronta and impronta in {
            str(live.hash_sha256 or "").casefold(), str(live.hash_contenuto_sha256 or "").casefold(),
        }
        voce = _scheda(doc["nome"], [
            ("Ruolo", doc["ruolo"]), ("Oggetto", doc.get("oggetto")), ("Impronta del file preparato", impronta),
            ("Verifica in archivio", "Identità confermata" if esatta else "File originale non confermato nel fascicolo"),
        ])
        if esatta:
            voce["actions"] = [{"label": "Apri il documento preparato", "href": _documento_href(base, live.id)}]
        righe.append(voce)
    return righe


def _catalogo_pdp(dati: dict, base: str, lista: re.Match | None, scheda: re.Match | None,
                   pagina: int) -> tuple[str, list[dict]]:
    from pct.penale_pdp import catalogo

    proc = dati["procedimento"]
    ufficio = proc["ufficio"]
    if not ufficio:
        return "Indica l’ufficio di destinazione del procedimento prima di consultare il catalogo.", []
    ruoli = [s["ruolo"] for s in dati["soggetti"]]
    categorie = {"atti iniziali": True, "atti successivi": False}
    principali = categorie.get(lista[1].casefold()) if lista else None
    cerca = (lista[2] or "").strip(' “„”«»"') if lista else ""
    ammessi = catalogo.atti_ammessi(ufficio, ruoli, avocato_pg=proc["avocatoPg"], principali=principali, cerca=cerca)
    if scheda:
        chiave = " ".join(scheda[1].strip(' “„”«»"').casefold().split())
        candidati = [a for a in ammessi if chiave in (a.codice.casefold(), " ".join(a.nome.casefold().split()))]
        if len(candidati) != 1:
            return "Indica il codice o il nome esatto di un atto PDP ammesso nel fascicolo.", []
        atto = candidati[0]
        dettagli = catalogo.scheda(atto.codice)
        opzioni = catalogo.contestuali_per(atto.codice, ufficio, ruoli, avocato_pg=proc["avocatoPg"])
        fondamentali = _scheda(atto.nome, [
            ("Codice", atto.codice), ("Voce del portale", dettagli["menu"]), ("Riferimento del catalogo", atto.norma),
            ("Ufficio del fascicolo", dati["fascicolo"]["tribunale"]), ("Destinazione PDP", proc["ufficioEtichetta"]),
            ("Un solo soggetto", "Sì" if dettagli["unSoloSoggetto"] else "No"),
            ("Conferma di ricezione", "Sì" if atto.conferma_ricezione else "No"),
            ("Procura speciale", dettagli.get("procuraSpeciale")),
            ("Atti contestuali ammessi", " · ".join(f"{v.codice} {v.nome}" for v in opzioni)),
        ])
        righe = [fondamentali, *[_scheda(c["etichetta"], [
            ("Stato", "Obbligatorio" if c["obbligatorio"] else "Facoltativo"), ("Tipo", c["tipo"]),
            ("Opzioni", " · ".join(c["opzioni"])), ("Nota", c["nota"]),
        ]) for c in dettagli["campi"]]]
        cerca, principali = dettagli["menu"] or atto.nome, atto.principale
        testo = "Dati richiesti dal catalogo PDP per l’atto indicato."
    else:
        fasi = {v["codice"]: v["descrizione"] for v in dati["fasi"]}
        pagine = max(1, (len(ammessi) + _PER_PAGINA - 1) // _PER_PAGINA)
        if pagina > pagine:
            return f"Il catalogo è disponibile in {pagine} pagine.", []
        if not ammessi:
            return "Nessun atto rientra nei filtri del catalogo per questo fascicolo.", []
        inizio = (pagina - 1) * _PER_PAGINA
        righe = [_scheda(a.nome, [
            ("Codice", a.codice), ("Fase", fasi.get(a.fase)),
            ("Menu", "Depositi" if a.principale else "Atti successivi"), ("Riferimento del catalogo", a.norma),
        ]) for a in ammessi[inizio:inizio + _PER_PAGINA]]
        testo = f"Catalogo PDP per {proc['ufficioEtichetta']}. Pagina {pagina} di {pagine}."
    filtri = {"atto_cerca": cerca, "atto_menu": "1" if principali else "0" if principali is False else "tutti"}
    righe.append({"type": "actions", "items": [{"label": "Apri il catalogo atti nel fascicolo",
                  "href": f"{base}?pdp=deposito#penale-pdp?{urlencode(filtri)}"}]})
    return testo, righe


def depositi_portale_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    if conferma_export := _CONFERMA_EXPORT_PDP.fullmatch(question):
        return _conferma_export_pdp(question, conferma_export[1].casefold())
    if conferma_registro := _CONFERMA_REGISTRO_PDP.fullmatch(question):
        return _conferma_anagrafica_pdp(question, conferma_registro[1].casefold(), soggetto=False)
    if conferma_soggetto := _CONFERMA_SOGGETTO_PDP.fullmatch(question):
        return _conferma_anagrafica_pdp(question, conferma_soggetto[1].casefold(), soggetto=True)
    if conferma_procedimento := _CONFERMA_PROCEDIMENTO_PDP.fullmatch(question):
        return _conferma_procedimento_pdp(question, conferma_procedimento[1].casefold())
    if conferma_ricevuta := _CONFERMA_RICEVUTA_PDP.fullmatch(question):
        return _conferma_ricevuta_pdp(question, conferma_ricevuta[1].casefold())
    if conferma_preparazione := _CONFERMA_PREPARA_PDP.fullmatch(question):
        return _conferma_preparazione_pdp(question, conferma_preparazione[1].casefold())
    if conferma_stato := _CONFERMA_STATO_PDP.fullmatch(question):
        return _conferma_stato_pdp(question, conferma_stato[1].casefold())

    match = _RICHIESTA.fullmatch(question)
    excel = _EXCEL_PARTI.fullmatch(question)
    cambio = _RUOLO_PARTE.fullmatch(question)
    conferma = _CONFERMA_LETTI.fullmatch(question)
    registra = _REGISTRA_PAT.fullmatch(question)
    aggiorna = _AGGIORNA_PAT.fullmatch(question)
    verifica = _VERIFICA_RIEPILOGO.fullmatch(question)
    compilazione = _SCHEDA_COMPILAZIONE.fullmatch(question)
    dettaglio_pat = _DETTAGLIO_PAT.fullmatch(question)
    dettaglio_pdp = _DETTAGLIO_PDP.fullmatch(question)
    stato_pdp = _STATO_PDP.fullmatch(question)
    prepara_pdp = _PREPARA_PDP.fullmatch(question)
    ricevuta_pdp = _REGISTRA_RICEVUTA_PDP.fullmatch(question)
    export_pdp = _IMPORTA_EXPORT_PDP.fullmatch(question)
    registro_pdp = _NUOVO_REGISTRO_PDP.fullmatch(question)
    soggetto_pdp = _SOGGETTO_PDP.fullmatch(question)
    procedimento_pdp = _PROCEDIMENTO_PDP.fullmatch(question)
    catalogo_pdp = _CATALOGO_PDP.fullmatch(question)
    atto_pdp = _SCHEDA_ATTO_PDP.fullmatch(question)
    scheda_deposito_pdp = _SCHEDA_DEPOSITO_PDP.fullmatch(question)
    if not any((match, excel, cambio, conferma, registra, aggiorna, verifica, compilazione,
                dettaglio_pat, dettaglio_pdp, stato_pdp, prepara_pdp, ricevuta_pdp, export_pdp, registro_pdp, soggetto_pdp, procedimento_pdp, catalogo_pdp, atto_pdp, scheda_deposito_pdp)):
        return None

    from flask import g
    from pct.fascicoli import TipoFascicolo
    from web.helpers import get_fascicoli
    from web.services import pat_formweb_contesto, penale_pdp_contesto
    from web.services.tenant_paths import TenantDataPathError

    if scheda_deposito_pdp:
        richiesta, portale, id_deposito = "depositi", "pdp", scheda_deposito_pdp[1]
        riferimento, pagina_raw = scheda_deposito_pdp[2], scheda_deposito_pdp[3]
    elif catalogo_pdp or atto_pdp:
        riferimento = catalogo_pdp[3] if catalogo_pdp else atto_pdp[2]
        richiesta, portale, id_deposito = "catalogo", "pdp", ""
        pagina_raw = catalogo_pdp[4] if catalogo_pdp else "1"
    elif procedimento_pdp:
        richiesta, portale, id_deposito, riferimento, pagina_raw = "procedimento", "pdp", "", procedimento_pdp[2], "1"
    elif soggetto_pdp:
        richiesta, portale, id_deposito, riferimento, pagina_raw = "soggetti", "pdp", "", soggetto_pdp[3], "1"
    elif registro_pdp:
        richiesta, portale, id_deposito, riferimento, pagina_raw = "registri", "pdp", "", registro_pdp[5], "1"
    elif export_pdp:
        richiesta, portale, id_deposito, riferimento, pagina_raw = "importa", "pdp", "", export_pdp[2], "1"
    elif ricevuta_pdp:
        richiesta, portale, id_deposito, riferimento, pagina_raw = "depositi", "pdp", ricevuta_pdp[2], ricevuta_pdp[3], "1"
    elif prepara_pdp:
        richiesta, portale, id_deposito, riferimento, pagina_raw = "prepara", "pdp", "", prepara_pdp[3], "1"
    elif stato_pdp:
        richiesta, portale, id_deposito, riferimento, pagina_raw = "depositi", "pdp", stato_pdp[1], stato_pdp[3], "1"
    elif dettaglio_pat:
        richiesta, portale, id_deposito, riferimento, pagina_raw = "depositi", "pat", "", dettaglio_pat[3], "1"
    elif dettaglio_pdp:
        richiesta, portale, id_deposito, riferimento, pagina_raw = "depositi", "pdp", dettaglio_pdp[2], dettaglio_pdp[3], "1"
    elif compilazione:
        richiesta, portale, id_deposito, riferimento, pagina_raw = "scheda", "pat", "", compilazione[2], compilazione[3]
    elif verifica:
        richiesta, portale, id_deposito, riferimento, pagina_raw = "depositi", "pat", "", verifica[2], verifica[3]
    elif registra or aggiorna:
        riferimento = registra[2] if registra else aggiorna[3]
        richiesta, portale, id_deposito, pagina_raw = "depositi", "pat", "", "1"
    elif conferma:
        richiesta, portale, id_deposito, riferimento, pagina_raw = "procedimento", "pat", "", conferma[1], "1"
    elif cambio:
        richiesta, portale, id_deposito, riferimento, pagina_raw = "parti", "pat", "", cambio[3], "1"
    elif excel:
        richiesta, portale, id_deposito, riferimento, pagina_raw = "parti", "pat", "", excel[2], "1"
    else:
        richiesta, portale, id_deposito, riferimento, pagina_raw = match.groups()
    pat = portale.casefold() in {"pat", "formweb", "amministrativo", "amministrativi"}
    sigla = "PAT" if pat else "PDP"

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type=f"depositi_{sigla.lower()}")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": f"{sigla} IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fascicoli.leggi"):
        return risposta(f"Il profilo attivo non consente di consultare il quadro {sigla}.")
    if (cambio or conferma or registra or aggiorna) and not utente.ha_permesso("fascicoli.scrivi"):
        return risposta("Il profilo attivo non consente di modificare il quadro Formweb.")
    if (stato_pdp or prepara_pdp or ricevuta_pdp or export_pdp or registro_pdp or soggetto_pdp or procedimento_pdp) and not utente.ha_permesso("fascicoli.scrivi"):
        return risposta("Il profilo attivo non consente di aggiornare i depositi PDP.")
    riferimento = (riferimento or "").strip(' “„”«»"')
    if not riferimento and not fascicolo_id:
        return risposta("Indica il titolo, l’ID oppure il RG con l’ufficio giudiziario del fascicolo.")
    fascicoli = fascicoli_per_riferimento(get_fascicoli(), riferimento, fascicolo_id)
    if len(fascicoli) != 1:
        return risposta("Indica un solo fascicolo visibile, usando l’ID oppure il RG con l’ufficio giudiziario.")
    fascicolo = fascicoli[0]
    if fascicolo.tipo != (TipoFascicolo.AMMINISTRATIVO if pat else TipoFascicolo.PENALE):
        return risposta(f"Il quadro {sigla} richiede un fascicolo {'amministrativo' if pat else 'penale'}.")

    richiesta = "depositi" if id_deposito or richiesta.casefold() == "deposito" else richiesta.casefold()
    if pat and richiesta in {"registri", "udienze", "soggetti"}:
        return risposta("Per il PAT puoi consultare il quadro, i documenti o i depositi registrati.")
    if richiesta in {"parti", "atto impugnato", "contributo unificato", "versamento"} and not pat:
        return risposta("Per il PDP puoi consultare il quadro del procedimento o i registri.")
    base = f"/fascicoli/{quote(str(fascicolo.id), safe='')}"
    if pat:
        sezione = {"depositi": "riepilogo", "documenti": "documenti", "parti": "parti", "scheda": "scheda"}.get(richiesta, "procedimento")
        href = f"{base}?pat={sezione}#pat-formweb"
    else:
        sezione = {"depositi": "depositi", "prepara": "deposito", "importa": "importa", "catalogo": "deposito"}.get(richiesta, "procedimento")
        href = f"{base}?pdp={sezione}#penale-pdp" if richiesta != "documenti" else f"{base}#documenti"
    fonte = {"type": "actions", "items": [{"label": f"Apri la sezione {sigla} del fascicolo", "href": href}]}
    try:
        dati = pat_formweb_contesto.contesto(fascicolo.id) if pat else penale_pdp_contesto.quadro(fascicolo.id, crea_caso=False)
    except (LookupError, ValueError, TenantDataPathError):
        return risposta(f"Il quadro {sigla} del fascicolo non è disponibile.", [fonte])
    if not dati:
        return risposta("Non risulta inizializzato un procedimento PDP nel fascicolo.", [fonte])
    if catalogo_pdp or atto_pdp:
        testo, righe = _catalogo_pdp(dati, base, catalogo_pdp, atto_pdp, int(pagina_raw or 1))
        return risposta(testo, righe or [fonte])
    if procedimento_pdp:
        testo = procedimento_pdp[1].casefold()
        campo = "avocatoPg" if "avocato" in testo else "autorizzato"
        valore = not testo.startswith("non ")
        caso = penale_pdp_contesto.caso(fascicolo.id, crea=False)
        if not caso or caso["id"] != dati["procedimento"]["id"]:
            return risposta("Il procedimento PDP è cambiato. Ripeti la richiesta.", [fonte])
        corrente = bool(caso["avocato_pg" if campo == "avocatoPg" else "authorized"])
        if corrente == valore:
            return risposta("Il procedimento ha già lo stato richiesto.", [fonte])
        from flask import session

        from .conferme_operazioni import crea_conferma

        revisione = penale_pdp_contesto.revisione_procedimento(fascicolo.id, caso)
        parametri = urlencode({"pdp": "procedimento", "pdp_campo_stato": campo, "pdp_valore_stato": "1" if valore else "0",
                               "pdp_revisione_stato": revisione})
        fonte["items"].insert(0, {"label": "Apri la conferma del procedimento PDP",
                                  "href": f"{base}?{parametri}#penale-pdp"})
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO_PROCEDIMENTO_PDP, nonce, {
            "utente": str(utente.id), "studio": session.get("tenant_slug"), "creato": time.time(),
            "fascicolo": fascicolo.id, "dati": {campo: valore, "revisioneProcedimento": revisione},
        })
        scheda = _scheda("Procedimento PDP", [
            ("Fascicolo", fascicolo.titolo), ("Ufficio giudiziario", fascicolo.tribunale), ("Stato proposto", testo),
        ])
        scheda["actions"] = [{"label": "Conferma lo stato del procedimento", "kind": "mutation",
                             "requires_confirmation": True, "prompt": f"Conferma procedimento PDP {nonce}"}]
        return risposta("Verifica lo stato mostrato dal portale prima di confermare la registrazione.", [scheda, fonte])
    if soggetto_pdp:
        def chiave(testo: str) -> str:
            return " ".join(testo.strip(' “„”«»"').casefold().split())

        ruolo = chiave(soggetto_pdp[2])
        ruoli = [r for r in dati["ruoli"] if ruolo in (chiave(r["codice"]), chiave(r["descrizione"]))]
        if len(ruoli) != 1:
            return risposta("Indica un ruolo del catalogo PDP per il soggetto rappresentato.", [fonte])
        richiesto = chiave(soggetto_pdp[1])
        fonti = [v for v in penale_pdp_contesto.anagrafiche_rappresentati(fascicolo)
                 if richiesto in {chiave(v[k]) for k in ("id", "nome", "alias", "codiceFiscale")}]
        if len(fonti) > 1 and fonti[0]["codiceFiscale"] and all(
            f["codiceFiscale"] == fonti[0]["codiceFiscale"] for f in fonti
        ):
            fonti = fonti[:1]
        if not richiesto or len(fonti) != 1:
            return risposta("Indica una sola anagrafica del fascicolo per nome esatto, codice fiscale o ID.", [fonte])
        voce, ruolo_pdp = fonti[0], ruoli[0]
        caso = penale_pdp_contesto.caso(fascicolo.id, crea=False)
        if not caso or caso["id"] != dati["procedimento"]["id"]:
            return risposta("Il procedimento PDP è cambiato. Ripeti la richiesta.", [fonte])
        revisione = penale_pdp_contesto.revisione_soggetto(fascicolo.id, caso, voce, ruolo_pdp["codice"])
        parametri = urlencode({"soggetto_fonte": voce["id"], "soggetto_nome": voce["nome"], "soggetto_cf": voce["codiceFiscale"],
                               "soggetto_natura": voce["natura"], "soggetto_ruolo": ruolo_pdp["codice"], "soggetto_rev": revisione})
        fonte["items"].insert(0, {"label": "Apri la conferma del soggetto PDP",
                                  "href": f"{base}?pdp=procedimento#penale-pdp?{parametri}"})
        from flask import session

        from .conferme_operazioni import crea_conferma

        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO_SOGGETTO_PDP, nonce, {
            "utente": str(utente.id), "studio": session.get("tenant_slug"), "creato": time.time(),
            "fascicolo": fascicolo.id, "dati": {"soggettoFonte": voce["id"], "ruolo": ruolo_pdp["codice"],
                                                "revisioneSoggetto": revisione},
        })
        scheda = _scheda(voce["nome"], [
            ("Fascicolo", fascicolo.titolo), ("Ruolo proposto", ruolo_pdp["descrizione"]),
            ("Codice fiscale", voce["codiceFiscale"]), ("Fonte", voce["fonte"]),
        ])
        scheda["actions"] = [{"label": "Conferma soggetto PDP", "kind": "mutation", "requires_confirmation": True,
                             "prompt": f"Conferma soggetto PDP {nonce}"}]
        return risposta("Verifica l’anagrafica e il ruolo prima di confermare.", [scheda, fonte])
    if registro_pdp:
        from pct.penale_pdp.export_pdp import SIGLE_UFFICIO

        from flask import session

        from .conferme_operazioni import crea_conferma

        tipo, numero, anno, ufficio_richiesto, _, sede_richiesta = registro_pdp.groups()
        tipo = (tipo or "N").upper()
        chiave = " ".join(ufficio_richiesto.strip(' “„”«»"').casefold().split())
        codice = SIGLE_UFFICIO.get(chiave.upper(), chiave.upper())
        uffici = [u for u in dati["uffici"] if codice == u["codice"]
                  or chiave == " ".join(u["descrizione"].casefold().split())]
        if len(uffici) != 1 or tipo not in {r["codice"] for r in dati["registriTipi"]} or int(numero) == 0:
            return risposta("Indica un ufficio del catalogo PDP e un numero, anno e tipo di registro validi.", [fonte])
        ufficio = uffici[0]
        numero = str(int(numero))
        caso = penale_pdp_contesto.caso(fascicolo.id, crea=False)
        if not caso or caso["id"] != dati["procedimento"]["id"]:
            return risposta("Il procedimento PDP è cambiato. Ripeti la richiesta.", [fonte])
        registri = penale_pdp_contesto.archivio().registri(caso["id"])
        if any((r["office_code"], str(r["register_number"]).lstrip("0"), str(r["register_year"]))
               == (ufficio["codice"], numero, anno) for r in registri):
            return risposta("Il numero di ruolo è già registrato per questo ufficio del procedimento.", [fonte])
        sedi = {r["office_name"] for r in registri if r["office_code"] == ufficio["codice"] and r["office_name"]}
        if penale_pdp_contesto.ufficio_da_nome(fascicolo.tribunale) == ufficio["codice"]:
            sedi.add(fascicolo.tribunale)
        nome_ufficio = (sede_richiesta or "").strip(' “„”«»"')
        if not nome_ufficio and len(sedi) == 1:
            nome_ufficio = next(iter(sedi))
        if not nome_ufficio:
            return risposta("Indica la denominazione esatta dell’ufficio aggiungendo «; sede: …».", [fonte])
        sede_codice = penale_pdp_contesto.ufficio_da_nome(nome_ufficio)
        if sede_codice and sede_codice != ufficio["codice"]:
            return risposta("La sede indicata non corrisponde al tipo di ufficio PDP selezionato.", [fonte])
        revisione = penale_pdp_contesto.revisione_registri(fascicolo.id, fascicolo, caso, registri)
        parametri = urlencode({"pdp": "procedimento", "pdp_reg_ufficio": ufficio["codice"], "pdp_reg_tipo": tipo,
                               "pdp_reg_ufficio_nome": nome_ufficio,
                               "pdp_reg_numero": numero, "pdp_reg_anno": anno,
                               "pdp_reg_revisione": revisione})
        fonte["items"].insert(0, {"label": "Apri la conferma del registro PDP",
                                  "href": f"{base}?{parametri}#penale-pdp"})
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO_REGISTRO_PDP, nonce, {
            "utente": str(utente.id), "studio": session.get("tenant_slug"), "creato": time.time(),
            "fascicolo": fascicolo.id, "dati": {"ufficio": ufficio["codice"], "ufficioNome": nome_ufficio,
                "registro": tipo, "numero": numero, "anno": anno, "revisioneRegistri": revisione},
        })
        scheda = _scheda(f"{tipo}{anno}/{numero}", [
            ("Fascicolo", fascicolo.titolo), ("Ufficio del registro", nome_ufficio), ("Tipo di ufficio PDP", ufficio["descrizione"]),
        ])
        scheda["actions"] = [{"label": "Conferma registro PDP", "kind": "mutation", "requires_confirmation": True,
                             "prompt": f"Conferma registro PDP {nonce}"}]
        return risposta("Verifica il numero di ruolo e l’ufficio prima di confermare.", [scheda, fonte])
    if export_pdp:
        from web.services.penale_pdp_import import revisione_contesto_export

        caso = penale_pdp_contesto.caso(fascicolo.id, crea=False)
        if not caso or caso["id"] != dati["procedimento"]["id"]:
            return risposta("Il procedimento PDP è cambiato. Ripeti la richiesta.", [fonte])
        tipo = (export_pdp[1] or "").casefold()
        revisione_contesto = revisione_contesto_export(fascicolo.id, fascicolo, caso)
        if documento_id := export_pdp[3]:
            return _anteprima_export_pdp(risposta, fascicolo, documento_id, tipo, revisione_contesto, fonte)
        parametri = urlencode({"pdp": "importa", "pdp_export": revisione_contesto,
                               "pdp_export_tipo": tipo})
        fonte["items"].insert(0, {"label": "Apri l’importazione dell’export PDP",
                                  "href": f"{base}?{parametri}#penale-pdp"})
        return risposta("Carica l’export e verifica l’anteprima delle righe prima di importarle.", [
            _scheda("Importazione export PDP", [
                ("Ufficio giudiziario", fascicolo.tribunale), ("RG", dati["fascicolo"]["rg"]), ("Tipo richiesto", tipo),
            ]), fonte,
        ])
    if prepara_pdp:
        from pct.penale_pdp import catalogo
        from web.services.penale_pdp_depositi import revisione_preparazione

        proc = dati["procedimento"]
        ufficio = proc["ufficio"]
        if not ufficio:
            return risposta("Indica l’ufficio di destinazione nel procedimento PDP.", [fonte])
        ruoli = [s["ruolo"] for s in dati["soggetti"]]
        testo_atto = " ".join(prepara_pdp[1].strip(' “„”«»"').casefold().split())
        ammessi = catalogo.atti_ammessi(ufficio, ruoli, avocato_pg=proc["avocatoPg"])
        atti = [a for a in ammessi if testo_atto in {a.codice.casefold(), " ".join(a.nome.casefold().split())}]
        if len(atti) != 1:
            return risposta("Indica un solo atto PDP ammesso per ufficio e soggetti, con il nome esatto o il codice.", [fonte])
        chiave = prepara_pdp[2].strip(' “„”«»"').casefold()
        chiave = chiave.removeprefix("id ").strip()
        documenti = [d for d in dati["documenti"] if chiave in (d["id"].casefold(), d["nome"].casefold())]
        if len(documenti) != 1:
            return risposta("Indica un solo documento principale del fascicolo per nome esatto o ID.", [fonte])
        documento, atto = documenti[0], atti[0]
        file = [{"documentoId": documento["id"], "ruolo": "principale"}]
        impronte_attese = {}
        abilitante_id = prepara_pdp[4]
        if abilitante_id:
            abilitante = next((d for d in fascicolo.documenti if d.id.casefold() == abilitante_id.casefold()
                               and not d.eliminato_il and d.id != documento["id"]), None)
            if abilitante is None or not abilitante.hash_sha256:
                return risposta("Indica un documento abilitante distinto, presente nel fascicolo e con impronta registrata.", [fonte])
            file.append({"documentoId": abilitante.id, "ruolo": "abilitante", "oggetto": abilitante.nome})
            impronte_attese[abilitante.id] = abilitante.hash_sha256
        allegati = []
        if prepara_pdp[5]:
            identificativi = [voce.strip().casefold() for voce in prepara_pdp[5].split(",")]
            disponibili = {d.id.casefold(): d for d in fascicolo.documenti if not d.eliminato_il and d.hash_sha256}
            allegati = [disponibili.get(identificativo) for identificativo in identificativi]
            gia_scelti = {voce["documentoId"].casefold() for voce in file}
            if (len(set(identificativi)) != len(identificativi) or gia_scelti.intersection(identificativi)
                    or any(allegato is None for allegato in allegati)):
                return risposta("Indica allegati distinti, presenti nel fascicolo e con impronta registrata.", [fonte])
            for allegato in allegati:
                file.append({"documentoId": allegato.id, "ruolo": "allegato", "oggetto": allegato.nome})
                impronte_attese[allegato.id] = allegato.hash_sha256
        try:
            revisione = revisione_preparazione(fascicolo.id, fascicolo, ufficio, atto.codice, documento["id"])
        except LookupError:
            return risposta("Il documento principale non è più disponibile.", [fonte])
        parametri = urlencode({"pdp": "deposito", "pdp_atto": atto.codice, "pdp_ufficio": ufficio,
                               "pdp_documento": documento["id"], "pdp_preparazione": revisione})
        fonte["items"].insert(0, {"label": "Apri la preparazione del deposito PDP", "href": f"{base}?{parametri}#penale-pdp"})
        scheda = _scheda(atto.nome, [
            ("Ufficio giudiziario", fascicolo.tribunale), ("Destinazione PDP", proc["ufficioEtichetta"]),
            ("Documento principale", documento["nome"]), ("Firma registrata", "Sì" if documento["firmato"] else "No"),
            ("Soggetti del procedimento", " · ".join(s["nome"] for s in dati["soggetti"])),
        ])
        from flask import session

        from .conferme_operazioni import crea_conferma

        selezionati = [s for s in dati["soggetti"] if s["ruolo"] in atto.ruoli] if getattr(atto, "ruoli", ()) else dati["soggetti"]
        soggetti = selezionati if len(selezionati) == 1 else []
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO_PREPARA_PDP, nonce, {
            "utente": str(utente.id), "studio": session.get("tenant_slug"), "creato": time.time(),
            "fascicolo": fascicolo.id, "soggetti": soggetti, "impronte_attese": impronte_attese,
            "dati": {"atto": atto.codice, "ufficio": ufficio, "revisionePreparazione": revisione,
                     "soggetti": [s["id"] for s in soggetti], "file": file},
        })
        if abilitante_id:
            scheda["fields"].append({"label": "Documento abilitante", "value": abilitante.nome})
        scheda["fields"].extend({"label": "Allegato", "value": allegato.nome} for allegato in allegati)
        scheda["fields"].append({"label": "Soggetto selezionato", "value": soggetti[0]["nome"] if soggetti else "Da indicare"})
        scheda["actions"] = [{"label": "Conferma preparazione PDP", "kind": "mutation", "requires_confirmation": True,
                             "prompt": f"Conferma preparazione deposito PDP {nonce}"}]
        return risposta("Controlla i dati proposti prima di salvare la preparazione in IUSENTRA.", [scheda, fonte])
    if compilazione:
        if compilazione[1]:
            scelta = _tipo_deposito(compilazione[1])
            if not scelta:
                from pct.pat_formweb.catalogo import DEPOSITI

                ammessi = ", ".join(v["nome"] for v in DEPOSITI)
                return risposta(f"Indica un tipo di deposito previsto dal Formweb. Tipi disponibili: {ammessi}.", [fonte])
            tipo = scelta["id"]
        else:
            tipo = pat_formweb_contesto.tipo_suggerito(dati)
        testo, blocchi = _compilazione_pat(dati, tipo, base, int(pagina_raw or 1))
        return risposta(testo, blocchi)
    if verifica:
        from pct.pat_formweb.letture import sede_da_testo
        from web.services.deposito_route_helpers import PacchettoDepositoAggiornato
        from web.services.pat_formweb_azioni import verifica_riepilogo_archiviato

        riferimento = verifica[1].strip()
        id_esplicito = re.fullmatch(r"id\s+([a-z0-9_-]+)", riferimento, re.I)
        chiave = (id_esplicito[1] if id_esplicito else riferimento.strip(' “„”«»"')).casefold()
        candidati = [d for d in dati["documenti"] if chiave == d["id"].casefold()
                     or (not id_esplicito and chiave == d["nome"].casefold())]
        if len(candidati) != 1:
            return risposta("Indica un solo riepilogo del fascicolo per nome esatto o ID documento.", [fonte])
        doc = candidati[0]
        if not doc["nome"].casefold().endswith((".pdf", ".p7m")):
            return risposta("Indica un riepilogo Formweb in formato PDF o P7M.", [fonte])
        try:
            esito = verifica_riepilogo_archiviato(fascicolo.id, dati, doc)
        except (OSError, LookupError, PacchettoDepositoAggiornato):
            return risposta("Il file del riepilogo è cambiato o non è disponibile.", [fonte])
        except ValueError as exc:
            return risposta(str(exc), [fonte])
        if not esito["leggibile"]:
            return risposta("Il documento indicato non contiene un PDF leggibile per la verifica PAT.", [fonte])
        sede_documento = sede_da_testo(esito["sede"])
        sede_fascicolo = pat_formweb_contesto.sede_da_ufficio(fascicolo.tribunale)
        sede_procedimento = dati["procedimento"].get("sede")
        sedi_attese = {s for s in (sede_fascicolo, sede_procedimento) if s}
        conflitto = bool(sede_documento and sedi_attese - {sede_documento})
        esito_sede = ("Ufficio discordante" if conflitto else "Ufficio corrispondente" if sede_documento in sedi_attese
                      else "Ufficio non confermato")
        coerente = esito["conforme"] and esito["documenti"] and not conflitto and bool(esito["impronte"])
        quadro = _scheda(doc["nome"], [
            ("Esito", "Controllo di firma e impronte superato" if coerente else "Riepilogo da verificare"),
            ("Firma rilevata", esito["firma"]), ("Titolo rilevato", esito["titolo"]),
            ("Sede nel riepilogo", esito["sede"]), ("Ufficio del fascicolo", fascicolo.tribunale),
            ("Verifica ufficio", esito_sede), ("Impronte rilevate", len(esito["impronte"])),
            ("Impronte estranee", len(esito["estranee"])),
        ])
        quadro["actions"] = [{"label": "Apri il riepilogo nel fascicolo", "href": _documento_href(base, doc["id"])}]
        verifiche = [_scheda(d["nome"], [
            ("Impronta registrata SHA-256", d["sha256"]),
            ("Nel riepilogo", "Sì" if d["nelRiepilogo"] else "No"),
        ]) for d in esito["documenti"]]
        verifiche.extend(_scheda("Impronta estranea", [("SHA-256", h)]) for h in esito["estranee"])
        pagina = int(pagina_raw or 1)
        pagine = max(1, (len(verifiche) + _PER_PAGINA - 1) // _PER_PAGINA)
        if pagina > pagine:
            return risposta(f"Dettaglio delle impronte disponibile in {pagine} pagine.", [quadro, fonte])
        inizio = (pagina - 1) * _PER_PAGINA
        return risposta(f"Verifica del riepilogo archiviato. Pagina {pagina} di {pagine}.", [
            quadro, *verifiche[inizio:inizio + _PER_PAGINA], fonte,
        ])
    if registra or aggiorna:
        from pct.deposito_documenti import revisione_deposito

        parametri = {"pat": "riepilogo"}
        registro = dati["depositi"]
        if registra:
            scelto = _tipo_deposito(registra[1])
            if not scelto:
                return risposta("Indica il tipo di deposito previsto nella scheda PAT.", [fonte])
            parametri.update(lex_tipo=scelto["id"], lex_revisione_deposito=revisione_deposito(fascicolo.id, registro))
            testo = f"Registrazione proposta per «{scelto['nome']}». Riporta lo stato e l’identificativo dalla ricevuta Formweb."
            righe = []
        else:
            chiave = aggiorna[1].casefold()
            righe_trovate = [d for d in registro if chiave in (str(d["id"]).casefold(), str(d.get("identificativo") or "").casefold())]
            if len(righe_trovate) != 1:
                return risposta("Indica un solo deposito PAT del fascicolo con l’ID registrato.", [fonte])
            deposito = righe_trovate[0]
            stato = aggiorna[2].casefold()
            parametri.update(lex_deposito=deposito["id"], lex_stato=stato,
                             lex_revisione_deposito=revisione_deposito(fascicolo.id, deposito))
            testo = f"Stato proposto «{stato}». Verifica l’esito riportato dal Formweb e conferma nella scheda del fascicolo."
            righe = _righe_pat({"depositi": righe_trovate}, "depositi", base)
        fonte["items"].insert(0, {"label": "Apri la conferma del deposito PAT",
                                  "href": f"{base}?{urlencode(parametri)}#pat-formweb"})
        return risposta(testo, [*righe, fonte])
    if conferma:
        revisione = pat_formweb_contesto.revisione_letti(dati)
        if not revisione:
            return risposta("Non risultano dati PAT da confermare in questo fascicolo.", [fonte])
        parametri = urlencode({"pat": "procedimento", "lex_letti": revisione})
        fonte["items"].insert(0, {"label": "Apri la conferma dei dati rilevati",
                                  "href": f"{base}?{parametri}#pat-formweb"})
        return risposta("Verifica i valori e le fonti, poi conferma nella scheda PAT del fascicolo.",
                        [*_righe_pat(dati, richiesta, base), fonte])
    if cambio:
        from web.services.deposito_route_helpers import revisione_pacchetto

        def chiave(valore: str) -> str:
            return " ".join(valore.strip(' “„”«»"').casefold().split())

        richiesta_parte = chiave(cambio[1])
        parti = [p for p in dati["parti"] if richiesta_parte in {
            chiave(p.get("id") or ""), chiave(p.get("codiceFiscale") or ""), chiave(p.get("denominazione") or ""),
            chiave(f"{p.get('cognome') or ''} {p.get('nome') or ''}"),
            chiave(f"{p.get('nome') or ''} {p.get('cognome') or ''}"),
        }]
        if not richiesta_parte or len(parti) != 1:
            return risposta("Indica una sola parte del fascicolo per nome esatto, codice fiscale o ID.", [fonte])
        parte = parti[0]
        ruolo = cambio[2].casefold()
        if ruolo == "non nel deposito":
            ruolo = "escludi"
        if parte["ruolo"] == ruolo:
            return risposta("La parte ha già il ruolo richiesto nel Formweb.", [*_righe_pat({"parti": parti}, "parti", base), fonte])
        parametri = urlencode({"pat": "parti", "lex_parte": parte["id"], "lex_ruolo": ruolo,
                              "lex_revisione": revisione_pacchetto(parti)})
        fonte["items"].insert(0, {"label": "Apri la conferma del ruolo",
                                  "href": f"{base}?{parametri}#pat-formweb"})
        return risposta(f"Ruolo Formweb proposto: {ruolo}. Conferma nella scheda Parti del fascicolo.",
                        [*_righe_pat({"parti": parti}, "parti", base), fonte])
    if excel:
        from web.services.deposito_route_helpers import revisione_pacchetto
        from web.services.pat_formweb_azioni import parti_excel

        gruppo = excel[1].casefold()
        ruolo = _RUOLI_EXCEL[gruppo]
        parti = parti_excel(dati, ruolo)
        if not parti:
            return risposta(f"Non risultano {gruppo} in questo fascicolo PAT.", [fonte])
        dati["parti"] = parti
        fid = quote(str(fascicolo.id), safe="")
        fonte["items"].insert(0, {
            "label": f"Scarica Excel {gruppo}",
            "href": f"/api/v1/ui/amministrativo/fascicoli/{fid}/excel-parti/{ruolo}?revisione={revisione_pacchetto(parti)}",
        })
    if dettaglio_pat:
        campo = dettaglio_pat[1].casefold()
        valore = dettaglio_pat[2].strip(' “„”«»"').casefold()
        depositi = [d for d in dati["depositi"] if str(d.get(campo) or "").casefold() == valore]
        if not depositi:
            return risposta("Nessun deposito PAT del fascicolo corrisponde al riferimento indicato.", [fonte])
        if len(depositi) > 1:
            return risposta("Più depositi PAT hanno lo stesso identificativo. Indica l’ID del deposito.", [fonte])
        return risposta(f"Dettaglio archiviato del deposito PAT del fascicolo «{fascicolo.titolo}».",
                        [scheda_deposito_pat(depositi[0]), fonte])
    if id_deposito:
        chiave = id_deposito.casefold()
        dati["depositi"] = [d for d in dati["depositi"]
                            if chiave in (str(d["id"]).casefold(), str(d.get("identificativo") or "").casefold())]
        if len(dati["depositi"]) != 1:
            return risposta(f"Indica un solo deposito {sigla} del fascicolo con l’ID registrato.", [fonte])
    if not pat and id_deposito:
        deposito = dati["depositi"][0]
        parametri = urlencode({"pdp": "depositi", "pdp_deposito": deposito["id"]})
        fonte["items"].insert(0, {"label": "Apri il dettaglio del deposito PDP", "href": f"{base}?{parametri}#penale-pdp"})
        if scheda_deposito_pdp:
            from web.services.penale_pdp_depositi import dettaglio

            try:
                quadro = dettaglio(fascicolo.id, deposito["id"], crea_caso=False)
            except LookupError:
                return risposta("Il deposito PDP non è più disponibile.", [fonte])
            if quadro["deposito"] != deposito:
                return risposta("Il deposito è cambiato durante la consultazione. Ripeti la richiesta.", [fonte])
            righe = _compilazione_pdp(fascicolo, quadro, base)
            pagina = int(pagina_raw or 1)
            pagine = (len(righe) + _PER_PAGINA - 1) // _PER_PAGINA
            if pagina > pagine:
                return risposta(f"La scheda di compilazione è disponibile in {pagine} pagine.", [fonte])
            inizio = (pagina - 1) * _PER_PAGINA
            return risposta(f"Scheda di compilazione del deposito PDP. Pagina {pagina} di {pagine}.",
                            [*righe[inizio:inizio + _PER_PAGINA], fonte])
        if ricevuta_pdp:
            from web.services.penale_pdp_depositi import revisione_stato_corrente

            tipo = "esito" if ricevuta_pdp[1].casefold() == "esito" else "deposito"
            if tipo == "esito" and not deposito["identificativo"]:
                return risposta("Registra prima una ricevuta di invio con l’identificativo PDP.", [fonte])
            if deposito["ricevutaId" if tipo == "deposito" else "esitoId"]:
                return risposta("Il documento di questo tipo è già registrato nel deposito.", [fonte])
            try:
                revisione = revisione_stato_corrente(fascicolo.id, deposito)
            except LookupError:
                return risposta("Il deposito PDP è cambiato o non è più disponibile.", [fonte])
            if documento_id := ricevuta_pdp[4]:
                from flask import session

                from .conferme_operazioni import crea_conferma

                documento = next((doc for doc in fascicolo.documenti if doc.id.casefold() == documento_id.casefold()
                                  and not doc.eliminato_il), None)
                if documento is None or not documento.hash_sha256:
                    return risposta("Indica un documento archiviato in questo fascicolo con impronta registrata.", [fonte])
                nonce = secrets.token_hex(12)
                crea_conferma(_AMBITO_RICEVUTA_PDP, nonce, {
                    "utente": str(utente.id), "studio": session.get("tenant_slug"), "creato": time.time(),
                    "fascicolo": fascicolo.id, "deposito": deposito["id"], "dati": {
                        "documento_id": documento.id, "impronta": documento.hash_sha256, "revisione": revisione, "tipo": tipo,
                    },
                })
                scheda = _scheda(documento.nome, [
                    ("Fascicolo", fascicolo.titolo), ("ID deposito", deposito["id"]),
                    ("Tipo", "Esito" if tipo == "esito" else "Ricevuta di invio"),
                    ("Identificativo già registrato", deposito["identificativo"]),
                ])
                scheda["actions"] = [{"label": "Conferma associazione al deposito", "kind": "mutation",
                                     "requires_confirmation": True, "prompt": f"Conferma ricevuta PDP {nonce}"}]
                return risposta("Conferma il documento da verificare e associare al deposito.", [scheda, fonte])
            proposta = urlencode({"pdp": "depositi", "pdp_deposito": deposito["id"],
                                   "pdp_ricevuta": tipo, "pdp_ricevuta_rev": revisione})
            fonte["items"].insert(0, {"label": "Apri la registrazione della ricevuta PDP",
                                      "href": f"{base}?{proposta}#penale-pdp"})
            righe = _righe_pdp(dati, "depositi", base)
            return risposta("Carica il PDF per verificare l’identificativo e l’ufficio prima di associarlo al deposito.",
                            [*righe, fonte])
        if stato_pdp:
            from pct.penale_pdp import stati
            from web.services.penale_pdp_depositi import revisione_stato_corrente

            richiesto = stati.normalizza(stato_pdp[2])
            if richiesto not in {codice for codice, _, _ in stati.STATI_UFFICIALI}:
                return risposta("Indica uno stato ufficiale del deposito PDP.", [fonte])
            if deposito["stato"] in {"BOZZA", "PRONTO"}:
                return risposta("Il deposito è ancora in preparazione. Registra prima la ricevuta di invio nel dettaglio.", [fonte])
            if deposito["stato"] == richiesto:
                return risposta("Il deposito ha già lo stato richiesto.", [fonte])
            try:
                revisione = revisione_stato_corrente(fascicolo.id, deposito)
            except LookupError:
                return risposta("Il deposito PDP è cambiato o non è più disponibile.", [fonte])
            proposta = urlencode({"pdp": "depositi", "pdp_deposito": deposito["id"],
                                   "pdp_stato": richiesto, "pdp_revisione": revisione})
            fonte["items"].insert(0, {"label": "Apri la conferma dello stato PDP",
                                      "href": f"{base}?{proposta}#penale-pdp"})
            from flask import session

            from .conferme_operazioni import crea_conferma

            nonce = secrets.token_hex(12)
            crea_conferma(_AMBITO_STATO_PDP, nonce, {
                "utente": str(utente.id), "studio": session.get("tenant_slug"), "creato": time.time(),
                "fascicolo": fascicolo.id, "deposito": deposito["id"], "stato": richiesto, "revisione": revisione,
            })
            scheda_proposta = _scheda(f"Deposito PDP {deposito['id']}", [
                ("Fascicolo", fascicolo.titolo), ("Stato registrato", stati.etichetta(deposito["stato"])),
                ("Stato proposto", stati.etichetta(richiesto)),
            ])
            scheda_proposta["actions"] = [{"label": "Conferma lo stato PDP", "kind": "mutation",
                                          "requires_confirmation": True, "prompt": f"Conferma stato deposito PDP {nonce}"}]
            return risposta(f"Stato proposto «{stati.etichetta(richiesto)}». Verifica l’esito del portale prima di confermare.",
                            [scheda_proposta, fonte])
        if dettaglio_pdp:
            blocchi = _dettaglio_pdp(dati, deposito, dettaglio_pdp[1].casefold(), base)
            return risposta(f"Dettaglio archiviato del deposito PDP del fascicolo «{fascicolo.titolo}».", [*blocchi, fonte])
    righe = (_righe_pat if pat else _righe_pdp)(dati, richiesta, base)
    if not righe:
        return risposta(f"La sezione richiesta non contiene voci nel quadro {sigla}.", [fonte])
    pagina = int(pagina_raw or 1)
    pagine = (len(righe) + _PER_PAGINA - 1) // _PER_PAGINA
    if pagina > pagine:
        return risposta(f"Il quadro richiesto è disponibile in {pagine} pagine.", [fonte])
    inizio = (pagina - 1) * _PER_PAGINA
    return risposta(f"{sigla} del fascicolo «{fascicolo.titolo}». Pagina {pagina} di {pagine}.", [
        *righe[inizio:inizio + _PER_PAGINA], fonte,
    ])

def _conferma_stato_pdp(question: str, nonce: str) -> dict:
    from flask import g, session

    from pct.penale_pdp import stati
    from web.blueprints.api_v1_penale import aggiorna_stato_con_audit
    from .conferme_operazioni import TTL, percorso_conferma

    def risposta(testo: str) -> dict:
        return direct_answer_payload(question, testo, query_type=_AMBITO_STATO_PDP)

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("fascicoli.leggi", "fascicoli.scrivi")):
        return risposta("Il profilo attivo non consente di aggiornare lo stato del deposito PDP.")
    percorso = percorso_conferma(_AMBITO_STATO_PDP, nonce)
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
    try:
        esito = aggiorna_stato_con_audit(proposta["fascicolo"], proposta["deposito"], {
            "stato": proposta["stato"], "revisione": proposta["revisione"],
        })
    except (LookupError, ValueError) as exc:
        return risposta(str(exc).strip("'"))
    stato = stati.etichetta(esito["deposito"]["stato"])
    return risposta(f"Stato «{stato}» registrato in IUSENTRA per il deposito PDP.")

def _conferma_preparazione_pdp(question: str, nonce: str) -> dict:
    from flask import g, session

    from pct.penale_pdp import stati
    from web.blueprints.api_v1_penale import prepara_deposito_con_audit
    from web.services.penale_pdp_contesto import quadro
    from .conferme_operazioni import TTL, percorso_conferma

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        esito = direct_answer_payload(question, testo, query_type=_AMBITO_PREPARA_PDP)
        if blocchi:
            esito["lex_unified_chat"] = {"engine": "Deposito penale PDP", "renderer_blocks": blocchi}
        return esito

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("fascicoli.leggi", "fascicoli.scrivi")):
        return risposta("Il profilo attivo non consente di preparare un deposito PDP.")
    percorso = percorso_conferma(_AMBITO_PREPARA_PDP, nonce)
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
        corrente = quadro(fid, crea_caso=False)
        if not corrente or any(voce not in corrente["soggetti"] for voce in proposta["soggetti"]):
            return risposta("Il procedimento o il soggetto è cambiato. Riapri la proposta.")
        deposito = prepara_deposito_con_audit(
            fid, proposta["dati"], impronte_attese=proposta.get("impronte_attese"),
        )["deposito"]
    except (LookupError, ValueError) as exc:
        return risposta(str(exc).strip("'"))
    controlli = deposito["controlli"]
    scheda = _scheda(f"Deposito PDP {deposito['id']}", [
        ("Stato", stati.etichetta(deposito["stato"])), ("Atto", deposito["atto"]),
        *((f"Controllo {voce['codice']}", voce["messaggio"]) for voce in controlli["esiti"]),
    ])
    base = f"/fascicoli/{quote(fid, safe='')}"
    query = urlencode({"pdp": "depositi", "pdp_deposito": deposito["id"]})
    scheda["actions"] = [{"label": "Apri il deposito nel fascicolo", "href": f"{base}?{query}#penale-pdp"}]
    return risposta("Preparazione del deposito PDP salvata in IUSENTRA.", [scheda])

def _conferma_ricevuta_pdp(question: str, nonce: str) -> dict:
    from flask import g, session

    from pct.formatting import format_datetime_it
    from pct.penale_pdp import stati

    from web.blueprints.api_v1_penale import associa_ricevuta_archiviata_con_audit
    from .conferme_operazioni import TTL, percorso_conferma

    def risposta(testo: str, scheda: dict | None = None) -> dict:
        esito = direct_answer_payload(question, testo, query_type=_AMBITO_RICEVUTA_PDP)
        if scheda:
            esito["lex_unified_chat"] = {"engine": "Ricevute PDP", "renderer_blocks": [scheda]}
        return esito

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("fascicoli.leggi", "fascicoli.scrivi")):
        return risposta("Il profilo attivo non consente di associare ricevute PDP.")
    percorso = percorso_conferma(_AMBITO_RICEVUTA_PDP, nonce)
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
    try:
        esito = associa_ricevuta_archiviata_con_audit(proposta["fascicolo"], proposta["deposito"], **proposta["dati"])
    except (LookupError, ValueError) as exc:
        return risposta(str(exc).strip("'"))
    deposito = esito["deposito"]
    letti = esito["letti"]
    scheda = _scheda("Esito PDP archiviato" if letti["tipo"] == "esito" else "Ricevuta PDP archiviata", [
        ("ID deposito", deposito["id"]), ("Identificativo di invio", deposito["identificativo"]),
        ("Stato registrato", stati.etichetta(deposito["stato"])), ("Ufficio riportato", letti.get("ufficio")),
        ("Data di invio", format_datetime_it(letti.get("dataInvio"))), ("Data dell’esito", format_datetime_it(letti.get("dataEsito"))),
        ("Motivazione riportata", letti.get("motivazione")),
    ])
    base = f"/fascicoli/{quote(proposta['fascicolo'], safe='')}"
    scheda["actions"] = [{"label": "Apri il PDF associato", "href": _documento_href(base, proposta["dati"]["documento_id"])}]
    return risposta(f"Documento associato al deposito PDP con identificativo {deposito['identificativo']}.", scheda)

def _conferma_procedimento_pdp(question: str, nonce: str) -> dict:
    from flask import g, session

    from web.blueprints.api_v1_penale import aggiorna_procedimento_con_audit
    from .conferme_operazioni import TTL, percorso_conferma

    def risposta(testo: str) -> dict:
        return direct_answer_payload(question, testo, query_type=_AMBITO_PROCEDIMENTO_PDP)

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("fascicoli.leggi", "fascicoli.scrivi")):
        return risposta("Il profilo attivo non consente di aggiornare il procedimento PDP.")
    percorso = percorso_conferma(_AMBITO_PROCEDIMENTO_PDP, nonce)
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
    try:
        aggiorna_procedimento_con_audit(proposta["fascicolo"], proposta["dati"])
    except (LookupError, ValueError) as exc:
        return risposta(str(exc).strip("'"))
    return risposta("Stato del procedimento PDP registrato in IUSENTRA.")

def _conferma_anagrafica_pdp(question: str, nonce: str, *, soggetto: bool) -> dict:
    from flask import g, session

    from web.services.penale_pdp_contesto import salva_registro_da_proposta, salva_soggetto_da_proposta
    from .conferme_operazioni import TTL, percorso_conferma

    ambito = _AMBITO_SOGGETTO_PDP if soggetto else _AMBITO_REGISTRO_PDP

    def risposta(testo: str) -> dict:
        return direct_answer_payload(question, testo, query_type=ambito)

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("fascicoli.leggi", "fascicoli.scrivi")):
        return risposta("Il profilo attivo non consente di aggiornare il procedimento PDP.")
    percorso = percorso_conferma(ambito, nonce)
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
    try:
        salva = salva_soggetto_da_proposta if soggetto else salva_registro_da_proposta
        voce = salva(proposta["fascicolo"], proposta["dati"])
    except (LookupError, ValueError) as exc:
        return risposta(str(exc).strip("'"))
    if soggetto:
        return risposta(f"{voce['nome']} associato al procedimento PDP.")
    return risposta(f"Registro PDP {voce['protocollo']} salvato in IUSENTRA.")

def _contenuto_export_pdp(fascicolo_id: str, documento_id: str) -> tuple[str, bytes]:
    from web.blueprints.api_v1_penale import LIMITE_UPLOAD
    from web.helpers import get_fascicoli
    from web.services.document_crypto import decrypt_doc

    gestore = get_fascicoli()
    fascicolo = gestore.get(fascicolo_id)
    documento = next((doc for doc in fascicolo.documenti if doc.id == documento_id and not doc.eliminato_il), None) if fascicolo else None
    if documento is None:
        raise LookupError("Il documento dell’export non è più presente nel fascicolo.")
    nome = str(documento.nome_originale or documento.nome)
    if not nome.lower().endswith((".xlsx", ".csv")) or documento.dimensione_bytes > LIMITE_UPLOAD:
        raise ValueError("Indica un export PDP in formato XLSX o CSV, fino a 20 MB.")
    percorso = gestore.percorso_documento_lettura(fascicolo_id, documento_id)
    contenuto = decrypt_doc(percorso.read_bytes())
    if not contenuto or len(contenuto) > LIMITE_UPLOAD:
        raise ValueError("Indica un export PDP in formato XLSX o CSV, fino a 20 MB.")
    return nome, contenuto


def _anteprima_export_pdp(risposta, fascicolo, documento_id, tipo, revisione_contesto, fonte):
    from flask import g, session
    from pct.formatting import format_date_it, format_datetime_it

    from web.blueprints.api_v1_penale import importa_export_con_audit
    from .conferme_operazioni import crea_conferma

    documento = next((doc for doc in fascicolo.documenti if doc.id.casefold() == documento_id.casefold()
                      and not doc.eliminato_il), None)
    if documento is None:
        return risposta("Indica un export archiviato in questo fascicolo.", [fonte])
    try:
        nome, contenuto = _contenuto_export_pdp(fascicolo.id, documento.id)
        esito = importa_export_con_audit(fascicolo.id, contenuto, anteprima=True, contesto_atteso=revisione_contesto,
                                         tipo_atteso=tipo)
    except (LookupError, ValueError, OSError) as exc:
        return risposta(str(exc).strip("'"), [fonte])
    scheda = _scheda(nome, [
        ("Fascicolo", fascicolo.titolo), ("Tipo di export", esito["tipo"]), ("Righe pertinenti", esito["pertinenti"]),
        ("Righe ignorate", esito["ignorate"]), ("Ufficio discordante", esito["ufficioDiscordante"]),
        ("Ufficio non verificato", esito["ufficioNonVerificato"]),
    ])
    if not esito["pertinenti"]:
        return risposta("Nessuna riga importabile per il fascicolo.", [scheda, fonte])
    nonce = secrets.token_hex(12)
    crea_conferma(_AMBITO_EXPORT_PDP, nonce, {
        "utente": str(g.utente_corrente.id), "studio": session.get("tenant_slug"), "creato": time.time(),
        "fascicolo": fascicolo.id, "documento": documento.id, "tipo": esito["tipo"], "contesto": revisione_contesto,
        "revisione": esito["revisione"], "storico": esito["confermaStorico"],
    })
    scheda["actions"] = [{
        "label": "Conferma che lo storico appartiene al fascicolo e importa" if esito["confermaStorico"] else "Conferma importazione PDP",
        "kind": "mutation", "requires_confirmation": True, "prompt": f"Conferma importazione export PDP {nonce}",
    }]
    righe = [_scheda(riga.get("identificativo") or riga.get("registroLetto") or riga.get("causale") or "Riga dell’export", [
        ("Ufficio", riga.get("ufficio")), ("Atto", riga.get("tipoAtto")), ("Stato", riga.get("stato")),
        ("Registro", riga.get("registroLetto")),
        ("Udienza", (format_datetime_it(riga["quando"]) if "T" in riga["quando"] else format_date_it(riga["quando"]))
         if riga.get("quando") else ""),
        ("Causale", riga.get("causale")), ("Luogo", riga.get("luogo")), ("Aula", riga.get("aula")),
    ]) for riga in esito["anteprima"]]
    testo = "Controlla l’anteprima delle righe pertinenti prima di importarle."
    if esito["confermaStorico"]:
        testo = "L’export contiene udienze senza ufficio indicato. Conferma l’appartenenza dello storico a questo fascicolo."
    return risposta(testo, [scheda, *righe, fonte])


def _conferma_export_pdp(question: str, nonce: str) -> dict:
    from flask import g, session

    from web.blueprints.api_v1_penale import importa_export_con_audit
    from .conferme_operazioni import TTL, percorso_conferma

    def risposta(testo: str) -> dict:
        return direct_answer_payload(question, testo, query_type=_AMBITO_EXPORT_PDP)

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("fascicoli.leggi", "fascicoli.scrivi")):
        return risposta("Il profilo attivo non consente di importare export PDP.")
    percorso = percorso_conferma(_AMBITO_EXPORT_PDP, nonce)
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
        _, contenuto = _contenuto_export_pdp(fid, proposta["documento"])
        esito = importa_export_con_audit(
            fid, contenuto, anteprima=False, contesto_atteso=proposta["contesto"], revisione_attesa=proposta["revisione"],
            tipo_atteso=proposta["tipo"], storico_confermato=proposta["storico"],
        )
    except (LookupError, ValueError, OSError) as exc:
        return risposta(str(exc).strip("'"))
    return risposta(f"Export PDP elaborato. Righe importate {esito['importati']}, aggiornate {esito['aggiornati']}, "
                    f"ignorate {esito['ignorate']}, udienze aggiunte in agenda {esito['inAgenda']}.")
