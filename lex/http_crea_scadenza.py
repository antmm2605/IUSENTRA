"""Creazione confermata di scadenze manuali e calcolate nello Scadenziario."""
from __future__ import annotations

import json
import re
import secrets
import time
from datetime import date, datetime
from urllib.parse import quote

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload
from .scadenza_responsabile import nome_responsabile, riferimento_responsabile
from .scadenza_ufficio import OPZIONI_UFFICIO, dati_ufficio_calcolo

_AMBITO = "creazione_scadenza"
_INIZIO = r"(?:crea|aggiungi|registra) (?:una )?scadenza"
_RICHIESTA = re.compile(
    _INIZIO + r'\s+[«“"]([^»”"\r\n]+)[»”"]\s+(per il|il|al|dal)\s+'
    r"(\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4})(?:[T ](\d{2}:\d{2}))?[.!?]?",
    re.I,
)
_CONFERMA = re.compile(r"conferma creazione scadenza ([a-f0-9]{24})", re.I)
_OPZIONI = (
    "fascicolo", "tipo", "responsabile", "descrizione", "nota", "preset", "profilo",
    "anticipo operativo", *OPZIONI_UFFICIO,
)
_OPZIONI_PATTERN = "|".join(_OPZIONI)
_OPZIONE = re.compile(rf"({_OPZIONI_PATTERN})\s+(.+)", re.I)


def _richiesta_calcolo(opzioni, evento, fascicolo, id_fascicolo, uffici):
    from pct.scadenziario import PRESET_TERMINI, profili_termine_builtin
    from pct.template_atti_lex_service import normalize_text

    preset, profilo = opzioni.get("preset"), opzioni.get("profilo")
    if bool(preset) == bool(profilo):
        raise ValueError("Indica un solo preset o profilo per calcolare il termine.")
    catalogo = PRESET_TERMINI if preset else profili_termine_builtin()
    chiave = normalize_text(preset or profilo)
    codici = [codice for codice, voce in catalogo.items()
              if chiave in {normalize_text(codice), normalize_text(voce.get("label"))}]
    if len(codici) != 1:
        raise ValueError("Indica il nome o il codice esatto di un preset o profilo dello Scadenziario.")
    codice = codici[0]
    default = catalogo[codice].get("operational_lead_business_days", 0) if preset else 0
    anticipo = opzioni.get("anticipo operativo", str(default))
    if not re.fullmatch(r"[0-9]{1,3}", anticipo):
        raise ValueError("Indica l’anticipo operativo come numero intero di giorni lavorativi.")
    return {
        "preset" if preset else "deadline_profile_code": codice,
        "source_event_at": evento, "id_fascicolo": id_fascicolo,
        **dati_ufficio_calcolo(opzioni, fascicolo, uffici),
        "operational_lead_business_days": int(anticipo),
    }



def _identita(fascicolo) -> list[str]:
    return [str(getattr(fascicolo, campo, "") or "") for campo in (
        "id", "id_cliente", "titolo", "rg_completo", "tribunale", "codice_ufficio_portale",
    )]


def crea_scadenza_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    testo = question.strip()
    conferma = _CONFERMA.fullmatch(testo.rstrip(".!?"))
    if not conferma and not re.match(_INIZIO + r"\b", testo, re.I):
        return None

    from flask import current_app, g, session
    from pct.scadenziario import TipoTermine
    from pct.scadenziario_sql_writer import ScadenziarioConflict
    from pct.template_atti_lex_service import normalize_text
    from web.helpers import get_fascicoli, get_scadenziario, get_utenti
    from web.services.scadenza_calcolata import dati_scadenza_calcolata

    def risposta(messaggio: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="crea_scadenza")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Scadenziario IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("scadenziario.leggi", "scadenziario.scrivi")):
        return risposta("Il profilo attivo non consente di creare scadenze.")
    studio = session.get("tenant_slug")

    if conferma:
        percorso = percorso_conferma(_AMBITO, conferma[1].casefold())
        scaduta = "La conferma non è più valida. Riapri la proposta."
        try:
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta["utente"] != str(utente.id) or proposta["studio"] != studio
                    or time.time() - proposta["creato"] > TTL):
                return risposta(scaduta)
            percorso.unlink()
        except FileNotFoundError:
            return risposta(scaduta)
        dati = proposta["dati"]
        pratica = None
        if dati["id_fascicolo"]:
            if not utente.ha_permesso("fascicoli.leggi"):
                return risposta("Il fascicolo non è più accessibile.")
            candidati = fascicoli_per_riferimento(get_fascicoli(), "", dati["id_fascicolo"])
            if len(candidati) != 1 or _identita(candidati[0]) != proposta["fascicolo"]:
                return risposta("Il fascicolo è cambiato o non è più accessibile. Riapri la proposta.")
            pratica = candidati[0]
        if dati["id_utente_responsabile"]:
            responsabile = get_utenti().get(dati["id_utente_responsabile"])
            if (not responsabile or not responsabile.attivo
                    or nome_responsabile(responsabile) != proposta["responsabile"]):
                return risposta("Il responsabile è cambiato o non è più attivo. Riapri la proposta.")
        dati["tipo"] = TipoTermine(dati["tipo"])
        try:
            if richiesta := proposta.get("richiesta_calcolo"):
                runtime = current_app.extensions["core_runtime"]
                richiesta_attuale = _richiesta_calcolo(
                    proposta["opzioni_calcolo"], richiesta["source_event_at"], pratica, dati["id_fascicolo"],
                    runtime["judicial_offices"](),
                )
                calcolo = current_app.extensions["calcola_scadenza_form"](richiesta_attuale)
                campi_calcolo = dati_scadenza_calcolata(calcolo, dati["descrizione"])
                if richiesta_attuale != richiesta or campi_calcolo != proposta["campi_calcolo"]:
                    return risposta("L’esito del calcolo è cambiato. Riapri la proposta.")
                dati.update(campi_calcolo)
            voce = get_scadenziario().nuova(**dati)
        except ScadenziarioConflict:
            return risposta("Lo Scadenziario è cambiato. Riapri la proposta.")
        except (ValueError, KeyError) as exc:
            return risposta(str(exc))
        runtime = current_app.extensions["core_runtime"]
        runtime["audit"]("scadenziario.crea", "scadenza", voce.id, voce.titolo)
        runtime["sync_pubblica"]("crea", "scadenze", voce.id)
        return risposta("Scadenza creata nello Scadenziario.", [{
            "type": "actions", "title": "Scadenziario", "items": [{
                "label": "Apri la scadenza", "href": f"/scadenziario/{quote(str(voce.id), safe='')}",
            }],
        }])

    comando, *parti = re.split(rf"\s*;\s*(?=(?:{_OPZIONI_PATTERN})\s)", testo, flags=re.I)
    match = _RICHIESTA.fullmatch(comando)
    if not match:
        return risposta("Indica il titolo tra virgolette e una data esplicita, come in «Crea una scadenza “Verifica documenti” per il 20/01/2027».")
    titolo, preposizione, data_testo, ora = match.groups()
    usa_calcolo = preposizione.casefold() == "dal"
    titolo = titolo.strip()
    if not 4 <= len(titolo) <= 200:
        return risposta("Indica un titolo da 4 a 200 caratteri.")
    try:
        scadenza = (datetime.strptime(data_testo, "%d/%m/%Y").date()
                    if "/" in data_testo else date.fromisoformat(data_testo))
        if ora:
            datetime.strptime(ora, "%H:%M")
    except ValueError:
        return risposta("Indica una data e un’ora valide." if ora else "Indica una data valida per la scadenza.")
    opzioni = {}
    for parte in parti:
        opzione = _OPZIONE.fullmatch(parte)
        if not opzione or opzione[1].casefold() in opzioni:
            return risposta("Indica ciascun campo opzionale una sola volta.")
        opzioni[opzione[1].casefold()] = opzione[2].strip()
    if not usa_calcolo and (ora or {"preset", "profilo", "anticipo operativo", *OPZIONI_UFFICIO} & opzioni.keys()):
        return risposta("Per un termine calcolato indica l’evento origine con «dal», poi il preset o il profilo.")
    tipo = next((t for t in TipoTermine if normalize_text(t.value.replace("_", " ")) ==
                 normalize_text(opzioni.get("tipo", "Altro"))), None)
    if tipo is None:
        return risposta("Il tipo indicato non è disponibile nello Scadenziario.")

    pratica = None
    identita, etichetta_responsabile, id_responsabile = [], "", ""
    if riferimento := opzioni.get("fascicolo"):
        if not utente.ha_permesso("fascicoli.leggi"):
            return risposta("Il profilo attivo non consente di consultare il fascicolo.")
        corrente = riferimento.casefold() == "questo fascicolo"
        candidati = fascicoli_per_riferimento(get_fascicoli(), "" if corrente else riferimento, fascicolo_id)
        if len(candidati) != 1:
            return risposta("Indica un solo fascicolo visibile, usando il titolo, l’ID o il RG con l’ufficio giudiziario.")
        pratica = candidati[0]
        identita = _identita(pratica)
    if riferimento := opzioni.get("responsabile"):
        responsabile = riferimento_responsabile(get_utenti(), riferimento)
        if not responsabile:
            return risposta("Indica un solo responsabile attivo, usando il nome utente o l’ID.")
        id_responsabile = responsabile.id
        etichetta_responsabile = nome_responsabile(responsabile)

    dati = {
        "titolo": titolo, "tipo": tipo.value, "data_scadenza": scadenza.isoformat(),
        "id_fascicolo": identita[0] if identita else "", "id_utente_responsabile": id_responsabile,
        "descrizione": opzioni.get("descrizione", ""), "note": opzioni.get("nota", ""),
    }
    campi = [("Data", scadenza.strftime("%d/%m/%Y")), ("Tipo", tipo.value.replace("_", " ").capitalize()),
             ("Fascicolo", identita[2] if identita else "Nessuno"),
             ("R.G.", identita[3] if identita else ""), ("Ufficio giudiziario", identita[4] if identita else ""),
             ("Responsabile", etichetta_responsabile or "Nessuno"), ("Descrizione", dati["descrizione"]),
             ("Nota", dati["note"])]
    richiesta_calcolo, campi_calcolo = {}, {}
    if usa_calcolo:
        try:
            evento = scadenza.isoformat() + (f"T{ora}" if ora else "")
            runtime = current_app.extensions["core_runtime"]
            richiesta_calcolo = _richiesta_calcolo(opzioni, evento, pratica, dati["id_fascicolo"], runtime["judicial_offices"]())
            calcolo = current_app.extensions["calcola_scadenza_form"](richiesta_calcolo)
            campi_calcolo = dati_scadenza_calcolata(calcolo, dati["descrizione"])
        except (ValueError, KeyError) as exc:
            return risposta(str(exc))
        campi[0] = ("Evento origine", evento)
        campi.extend([
            ("Profilo", calcolo["profile"].label),
            ("Ufficio da repertorio", calcolo["judicial_office_name"]),
            ("Codice ufficio", richiesta_calcolo["judicial_office_id"]),
            ("Regola locale", (
                f"{richiesta_calcolo['office_patron_name']} {richiesta_calcolo['office_patron_day']}/"
                f"{richiesta_calcolo['office_patron_month']} · {opzioni.get('modalità ufficio', 'aperto')}"
                if richiesta_calcolo["office_patron_day"] else ""
            )),
            ("Fonte indicata", richiesta_calcolo["office_source_url"]),
            ("Data verifica indicata", richiesta_calcolo["office_verified_at"]),
            ("Termine calcolato", campi_calcolo["legal_due_at"]),
            ("Termine operativo", campi_calcolo["operational_due_at"]),
            ("Dettaglio calcolo", " ".join(calcolo["result"].trace)),
        ])
    nonce = secrets.token_hex(12)
    crea_conferma(_AMBITO, nonce, {
        "utente": str(utente.id), "studio": studio, "creato": time.time(),
        "dati": dati, "fascicolo": identita, "responsabile": etichetta_responsabile,
        "richiesta_calcolo": richiesta_calcolo, "campi_calcolo": campi_calcolo,
        "opzioni_calcolo": opzioni if usa_calcolo else {},
    })
    return risposta("Verifica i dati prima di creare la scadenza.", [
        {"type": "client_card", "title": titolo, "fields": [
            {"label": label, "value": valore} for label, valore in campi if valore
        ]},
        {"type": "actions", "title": "Scadenziario", "items": [{
            "label": "Conferma creazione scadenza", "kind": "mutation", "requires_confirmation": True,
            "prompt": f"Conferma creazione scadenza {nonce}",
        }]},
    ])


_CALCOLA_TERMINE = re.compile(
    r"calcola (?:un |il )?termine(?: (?:dello scadenziario|processuale))? dal\s+"
    r"(\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4})(?:[T ](\d{2}:\d{2}))?[.!?]?",
    re.I,
)
_CATALOGO_TERMINI = re.compile(r"(?:elenca|mostra) (?:i )?(preset|profili) (?:dei termini|dello scadenziario)[.!?]?", re.I)
_OPZIONI_CALCOLO = (
    "fascicolo", "preset", "profilo", "anticipo operativo",
    "giorni", "mesi", "anni", "computo", "sospensione feriale", *OPZIONI_UFFICIO,
)
_PARAMETRI_SEMPLICI = {"giorni", "mesi", "anni", "computo", "sospensione feriale"}


def calcola_scadenza_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    testo = question.strip()
    catalogo = _CATALOGO_TERMINI.fullmatch(testo)
    comando, *parti = re.split(r"\s*;\s*", testo)
    richiesta = _CALCOLA_TERMINE.fullmatch(comando)
    if not (catalogo or richiesta):
        return None

    from flask import current_app, g
    from pct.scadenziario import PRESET_TERMINI, calcola_termine, profili_termine_builtin, è_giorno_lavorativo
    from pct.template_atti_lex_service import normalize_text
    from web.helpers import get_fascicoli

    def risposta(messaggio: str, campi=()) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="calcola_termine")
        if campi:
            payload["lex_unified_chat"] = {"engine": "Scadenziario IUSENTRA", "renderer_blocks": [{
                "type": "client_card", "title": "Calcolo dello Scadenziario",
                "fields": [{"label": label, "value": valore} for label, valore in campi if valore],
            }]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("scadenziario.leggi"):
        return risposta("Il profilo attivo non consente di consultare lo Scadenziario.")
    if catalogo:
        voci = PRESET_TERMINI if catalogo[1].casefold() == "preset" else profili_termine_builtin()
        return risposta("Disponibili nello Scadenziario.", [(codice, dati["label"]) for codice, dati in sorted(voci.items())])

    data_testo, ora = richiesta.groups()
    try:
        inizio = (datetime.strptime(data_testo, "%d/%m/%Y").date()
                  if "/" in data_testo else date.fromisoformat(data_testo))
        if ora:
            datetime.strptime(ora, "%H:%M")
    except ValueError:
        return risposta("Indica una data e un’ora valide." if ora else "Indica una data valida per l’evento origine.")
    opzioni = {}
    for parte in parti:
        campo = next((nome for nome in _OPZIONI_CALCOLO if parte.casefold().startswith(nome + " ")), "")
        valore = parte[len(campo):].strip()
        if not campo or not valore or campo in opzioni:
            return risposta("Indica ogni parametro del calcolo una sola volta, dopo un punto e virgola.")
        opzioni[campo] = valore
    if opzioni.keys() & _PARAMETRI_SEMPLICI:
        if ora or opzioni.keys() - _PARAMETRI_SEMPLICI:
            return risposta("Per il calcolo semplice indica data, giorni, mesi o anni. Per includere il fascicolo o l’ufficio usa un preset o un profilo.")
        quantita = {nome: opzioni.get(nome, "0") for nome in ("giorni", "mesi", "anni")}
        if not all(re.fullmatch(r"[0-9]{1,3}", n) for n in quantita.values()) or not any(int(n) for n in quantita.values()):
            return risposta("Indica una durata positiva con giorni, mesi o anni interi.")
        computo = normalize_text(opzioni.get("computo", "continui"))
        feriale = normalize_text(opzioni.get("sospensione feriale", "sì"))
        if computo not in {"continui", "lavorativi", "liberi"} or feriale not in {"si", "no"}:
            return risposta("Indica il computo tra continui, lavorativi e liberi, e la sospensione feriale con «sì» o «no».")
        try:
            scadenza = calcola_termine(inizio, tipo=computo, sospensione_feriale=feriale == "si",
                                      **{nome: int(n) for nome, n in quantita.items()})
        except (ValueError, OverflowError) as exc:
            return risposta(f"Calcolo non disponibile. {exc}")
        return risposta("Termine calcolato dallo Scadenziario.", [
            ("Decorrenza", inizio.isoformat()), ("Termine calcolato", scadenza.isoformat()),
            ("Giorno lavorativo", "Sì" if è_giorno_lavorativo(scadenza) else "No"),
            ("Computo", computo), ("Sospensione feriale", "Sì" if feriale == "si" else "No"),
        ])

    pratica = None
    if riferimento := opzioni.get("fascicolo"):
        if not utente.ha_permesso("fascicoli.leggi"):
            return risposta("Il profilo attivo non consente di consultare il fascicolo.")
        corrente = riferimento.casefold() == "questo fascicolo"
        candidati = fascicoli_per_riferimento(get_fascicoli(), "" if corrente else riferimento, fascicolo_id)
        if len(candidati) != 1:
            return risposta("Indica un solo fascicolo visibile, usando l’ID o il RG con l’ufficio giudiziario.")
        pratica = candidati[0]
    evento = inizio.isoformat() + (f"T{ora}" if ora else "")
    try:
        runtime = current_app.extensions["core_runtime"]
        parametri = _richiesta_calcolo(opzioni, evento, pratica, getattr(pratica, "id", ""), runtime["judicial_offices"]())
        calcolo = current_app.extensions["calcola_scadenza_form"](parametri)
    except (ValueError, KeyError, OverflowError) as exc:
        return risposta(str(exc))
    esito = calcolo["result"]
    return risposta("Termine calcolato dallo Scadenziario.", [
        ("Evento origine", evento), ("Profilo", calcolo["profile"].label),
        ("Fascicolo", getattr(pratica, "titolo", "")), ("R.G.", getattr(pratica, "rg_completo", "")),
        ("Ufficio giudiziario", calcolo["judicial_office_name"] or getattr(pratica, "tribunale", "")),
        ("Codice ufficio", calcolo["judicial_office_id"]), ("Fonte indicata", calcolo["judicial_office_source_url"]),
        ("Termine iniziale", esito.raw_due_at), ("Termine calcolato", esito.legal_due_at),
        ("Termine operativo", esito.operational_due_at), ("Termine a giorni pieni", esito.scadenza_di_legge),
        ("Dettaglio calcolo", " ".join(esito.trace)),
    ])
