"""Creazione confermata di un appuntamento nell'Agenda dello studio."""
from __future__ import annotations

import json
import re
import secrets
import time
from datetime import datetime
from urllib.parse import quote

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload
from .http_esito_udienza import _DATA, _giorno

_AMBITO = "creazione_appuntamento"
_INIZIO = r"(?:crea|fissa|prenota|registra) (?:un |una |un['’])?(appuntamento|udienza|promemoria)"
_RICHIESTA = re.compile(
    _INIZIO + r'\s+[«“"]([^»”"\r\n]+)[»”"]\s+'
    rf"(?:il|per il) ({_DATA}) (?:alle|ore) (\d{{1,2}}:\d{{2}})(?: per (\d{{1,4}}) minuti)?[.!?]?",
    re.I,
)
_CONFERMA = re.compile(r"conferma creazione appuntamento ([a-f0-9]{24})", re.I)
_OPZIONE = re.compile(r"(fascicolo|cliente|tipo|luogo|avvocato|note|promemoria|durata)\s+(.+)", re.I)
_TIPI = {"appuntamento": "CONSULTAZIONE", "udienza": "UDIENZA", "promemoria": "ALTRO"}


def _identita_cliente(cliente) -> list:
    return [cliente.id, cliente.nome_completo, cliente.codice_fiscale, cliente.partita_iva]


def _ora_locale(valore: str) -> datetime:
    from pct.agenda import _dt_locale

    return _dt_locale(valore)


def _primo_orario_libero(agenda, data_ora: str, durata: int) -> str:
    """Primo inizio libero dopo l'orario chiesto, a passi di 15 minuti, dalle 9 alle 19 dei giorni feriali (14 giorni)."""
    from datetime import timedelta

    inizio = _ora_locale(data_ora)
    candidato = inizio + timedelta(minutes=15)
    limite = inizio + timedelta(days=14)
    while candidato < limite:
        fine = candidato + timedelta(minutes=durata)
        if candidato.weekday() >= 5 or candidato.hour < 9 or (fine.hour, fine.minute) > (19, 0) or fine.date() != candidato.date():
            giorno = candidato.date() + timedelta(days=0 if candidato.hour < 9 else 1)
            candidato = datetime.combine(giorno, datetime.min.time()).replace(hour=9)
            if candidato.weekday() >= 5:
                continue
        try:
            libero = not agenda._controlla_sovrapposizioni(candidato.strftime("%Y-%m-%dT%H:%M:00"), durata)
        except ValueError:  # ora inesistente al cambio dell'ora legale
            libero = False
        if libero:
            stesso_giorno = candidato.date() == inizio.date()
            return f"alle {candidato:%H:%M}" + ("" if stesso_giorno else f" del {candidato:%d/%m/%Y}")
        candidato += timedelta(minutes=15)
    return ""


def _messaggio_sovrapposizione(agenda, sovrapposti, data_ora: str, durata: int) -> str:
    """«Alle 16:00 del 12/01/2027 ha già «Udienza Rossi». Vuole che lo fissi comunque, o preferisce un altro orario? …»"""
    quando = _ora_locale(data_ora)
    from web.helpers import get_fascicoli
    from web.services.agenda_accesso import appuntamento_visibile

    impegni = []
    riservati = 0
    for voce in sovrapposti:
        if not appuntamento_visibile(voce, get_fascicoli):
            riservati += 1
            continue
        inizio = _ora_locale(voce.data_ora)
        orario = "" if inizio == quando else f" (dalle {inizio:%H:%M})"
        impegni.append(f"«{voce.titolo}»{orario}")
    if riservati:
        impegni.append("un impegno riservato" if riservati == 1 else f"{riservati} impegni riservati")
    elenco = impegni[0] if len(impegni) == 1 else ", ".join(impegni[:-1]) + " e " + impegni[-1]
    testo = (f"Alle {quando:%H:%M} del {quando:%d/%m/%Y} ha già {elenco}. "
             "Vuole che lo fissi comunque, o preferisce un altro orario?")
    if libero := _primo_orario_libero(agenda, data_ora, durata):
        testo += f" Il primo libero è {libero}."
    return testo


def crea_appuntamento_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    testo = question.strip()
    conferma = _CONFERMA.fullmatch(testo.rstrip(".!?"))
    comando, *parti = re.split(r"\s*;\s*", testo)
    domanda = _RICHIESTA.fullmatch(comando)
    if not (conferma or domanda or re.match(_INIZIO + r"\b", testo, re.I)):
        return None

    from flask import current_app, g, session
    from pct.agenda import TipoAppuntamento, _dt_utc
    from pct.agenda_sql_writer import AgendaConflict
    from pct.template_atti_lex_service import clienti_per_riferimento, normalize_text
    from web.helpers import get_agenda, get_clienti, get_fascicoli
    from web.services.clienti_visibilita import loader_clienti_visibili
    from .http_completa_scadenza import _identita_fascicolo

    def risposta(messaggio: str, blocchi=()) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="crea_appuntamento")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Agenda IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("agenda.leggi", "agenda.scrivi")):
        return risposta("Il profilo attivo non consente di creare appuntamenti.")
    studio = session.get("tenant_slug")
    agenda = get_agenda()

    def cliente_visibile(cid):
        return loader_clienti_visibili(get_clienti)().get(cid)

    if conferma:
        percorso = percorso_conferma(_AMBITO, conferma[1].casefold())
        try:
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta["utente"] != str(utente.id) or proposta["studio"] != studio
                    or time.time() - proposta["creato"] > TTL):
                raise FileNotFoundError
            percorso.unlink()
        except FileNotFoundError:
            return risposta("La conferma non è più valida. Riapri la proposta.")
        dati = proposta["dati"]
        if dati["id_fascicolo"]:
            if not utente.ha_permesso("fascicoli.leggi"):
                return risposta("Il fascicolo non è più accessibile.")
            candidati = fascicoli_per_riferimento(get_fascicoli(), "", dati["id_fascicolo"])
            if len(candidati) != 1 or _identita_fascicolo(candidati[0]) != proposta["fascicolo"]:
                return risposta("Il fascicolo è cambiato o non è più accessibile. Riapri la proposta.")
        if dati["id_cliente"]:
            cliente = cliente_visibile(dati["id_cliente"])
            if not cliente or _identita_cliente(cliente) != proposta["cliente"]:
                return risposta("L’anagrafica del cliente è cambiata o non è più accessibile. Riapri la proposta.")
        # Si accetta la sovrapposizione solo con gli impegni già mostrati nella proposta e confermati dall'avvocato.
        sovrapposti = agenda._controlla_sovrapposizioni(dati["data_ora"], dati["durata_minuti"])
        accettati = set(proposta.get("sovrapposti") or [])
        if sovrapposti and not {v.id for v in sovrapposti} <= accettati:
            return risposta(_messaggio_sovrapposizione(agenda, sovrapposti, dati["data_ora"], dati["durata_minuti"])
                            + " Me lo richieda con l’orario che preferisce.")
        try:
            dati["tipo"] = TipoAppuntamento(dati["tipo"])
            voce = agenda.aggiungi(**dati, allow_overlap=bool(sovrapposti))
        except AgendaConflict:
            return risposta("L’Agenda è cambiata. Riapri la proposta.")
        except ValueError as exc:
            return risposta(str(exc))
        runtime = current_app.extensions["core_runtime"]
        runtime["audit"]("agenda.crea", "appuntamento", voce.id)
        runtime["sync_pubblica"]("crea", "agenda", voce.id)
        return risposta("Appuntamento aggiunto all’Agenda.", [{"type": "actions", "title": "Agenda", "items": [{
            "label": "Apri appuntamento", "href": f"/agenda/{quote(str(voce.id), safe='')}",
        }]}])

    if not domanda:
        return risposta("Indica il titolo tra virgolette, la data e l’ora, come «Crea un appuntamento “Riunione” il 15/01/2027 alle 10:30».")
    categoria, titolo, data, ora, durata_testo = domanda.groups()
    titolo = titolo.strip()
    if not 4 <= len(titolo) <= 200:
        return risposta("Indica un titolo da 4 a 200 caratteri.")
    try:
        orario = datetime.strptime(ora, "%H:%M").strftime("%H:%M")
        data_ora = f"{_giorno(data)}T{orario}:00"
        _dt_utc(data_ora, validate_local=True)
    except ValueError as exc:
        return risposta(f"Indica una data e un’ora valide per l’Agenda. {exc}")

    opzioni = {}
    for parte in parti:
        opzione = _OPZIONE.fullmatch(parte)
        if not opzione or opzione[1].casefold() in opzioni:
            return risposta("Indica ciascun campo facoltativo una sola volta, dopo un punto e virgola.")
        opzioni[opzione[1].casefold()] = opzione[2].strip().strip('«»“”"').strip()
    if durata_testo and "durata" in opzioni:
        return risposta("Indica una sola durata.")
    durata_testo = durata_testo or opzioni.get("durata", "60")
    promemoria = opzioni.get("promemoria", "60")
    if not re.fullmatch(r"[0-9]{1,4}", durata_testo) or not 1 <= int(durata_testo) <= 1440:
        return risposta("Indica la durata in minuti, tra 1 e 1440.")
    if not re.fullmatch(r"[0-9]{1,5}", promemoria):
        return risposta("Indica il promemoria come numero di minuti prima dell’appuntamento.")
    tipo_richiesto = normalize_text(opzioni.get("tipo", _TIPI[categoria.casefold()]))
    tipo = next((t for t in TipoAppuntamento if normalize_text(t.value) == tipo_richiesto), None)
    if tipo is None:
        return risposta("Il tipo indicato non è disponibile in Agenda.")

    pratica = None
    if riferimento := opzioni.get("fascicolo"):
        if not utente.ha_permesso("fascicoli.leggi"):
            return risposta("Il profilo attivo non consente di consultare il fascicolo.")
        corrente = riferimento.casefold() == "questo fascicolo"
        candidati = fascicoli_per_riferimento(get_fascicoli(), "" if corrente else riferimento, fascicolo_id)
        if len(candidati) != 1:
            return risposta("Indica un solo fascicolo visibile, usando l’ID o il R.G. con l’ufficio giudiziario.")
        pratica = candidati[0]
    cliente = None
    if riferimento := opzioni.get("cliente"):
        visibili = loader_clienti_visibili(get_clienti)().tutti(stato=None)
        candidati = clienti_per_riferimento(list(visibili), normalize_text(riferimento))
        if len(candidati) != 1:
            return risposta("Indica un solo cliente visibile, usando il codice fiscale, la partita IVA o l’ID.")
        cliente = candidati[0]
        if pratica and pratica.id_cliente and pratica.id_cliente != cliente.id:
            return risposta("Il cliente indicato non coincide con quello del fascicolo.")
    elif pratica and pratica.id_cliente:
        cliente = cliente_visibile(pratica.id_cliente)
        if not cliente:
            return risposta("L’anagrafica del cliente del fascicolo non è disponibile.")

    dati = {
        "titolo": titolo, "tipo": tipo.value, "data_ora": data_ora, "durata_minuti": int(durata_testo),
        "luogo": opzioni.get("luogo", ""), "avvocato": opzioni.get("avvocato", ""),
        "note": opzioni.get("note", ""), "reminder_minuti": int(promemoria),
        "id_fascicolo": getattr(pratica, "id", ""), "procedimento": getattr(pratica, "rg_completo", ""),
        "tribunale": getattr(pratica, "tribunale", ""), "id_cliente": getattr(cliente, "id", ""),
        "cliente": getattr(cliente, "nome_completo", ""), "cf_cliente": getattr(cliente, "codice_fiscale", "") or "",
    }
    sovrapposti = agenda._controlla_sovrapposizioni(data_ora, dati["durata_minuti"])
    nonce = secrets.token_hex(12)
    crea_conferma(_AMBITO, nonce, {
        "utente": str(utente.id), "studio": studio, "creato": time.time(),
        "dati": dati, "fascicolo": _identita_fascicolo(pratica) if pratica else [],
        "cliente": _identita_cliente(cliente) if cliente else [],
        "sovrapposti": [v.id for v in sovrapposti],
    })
    campi = [("Data e ora", data_ora), ("Durata", f"{durata_testo} min"), ("Tipo", tipo.value.capitalize()),
             ("Fascicolo", getattr(pratica, "titolo", "")), ("R.G.", dati["procedimento"]),
             ("Ufficio giudiziario", dati["tribunale"]), ("Cliente", dati["cliente"]),
             ("Luogo", dati["luogo"]), ("Avvocato", dati["avvocato"]),
             ("Promemoria", f"{promemoria} min"), ("Note", dati["note"])]
    messaggio = "Verifichi i dati prima di aggiungere l’appuntamento in Agenda."
    etichetta = "Conferma creazione appuntamento"
    if sovrapposti:
        messaggio = _messaggio_sovrapposizione(agenda, sovrapposti, data_ora, dati["durata_minuti"])
        campi.insert(0, ("Già in Agenda a quell’ora", messaggio))
        etichetta = "Conferma creazione appuntamento sovrapposto"
    return risposta(messaggio, [
        {"type": "client_card", "title": titolo, "fields": [
            {"label": label, "value": valore} for label, valore in campi if valore]},
        {"type": "actions", "title": "Agenda", "items": [{
            "label": etichetta, "kind": "mutation", "requires_confirmation": True,
            "prompt": f"Conferma creazione appuntamento {nonce}",
        }]},
    ])
