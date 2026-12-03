"""Completamento, modifica ed eliminazione confermata di una scadenza."""
from __future__ import annotations

import json
import re
import secrets
import time
from datetime import date, datetime
from urllib.parse import quote, urlencode

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicoli_per_riferimento, fascicolo_accessibile
from .formatting.ui_payloads import direct_answer_payload
from .scadenza_responsabile import nome_responsabile, riferimento_responsabile
from .scadenza_ricalcolo import ricalcola_scadenza
from .scadenza_ufficio import OPZIONI_UFFICIO

_RICHIESTA = re.compile(
    r"\s*(?:completa|chiudi|(?:segna|marca) come (?:completata|adempiuta))\s+(?:la\s+)?scadenza\s+"
    r"(.+?)(?:\s+(?:del fascicolo|della pratica)\s+(.+?))?\s*[.!?]?\s*$",
    re.I,
)

_SPOSTA = re.compile(
    r"\s*(?:sposta|aggiorna|cambia)\s+(?:la\s+)?(?:data (?:della )?)?scadenza\s+"
    r"(.+?)(?:\s+(?:del fascicolo|della pratica)\s+(.+?))?\s+(?:al|alla data del)\s+"
    r"(\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4})\s*[.!?]?\s*$",
    re.I,
)


_ELIMINA = re.compile(
    r"\s*(?:elimina|cancella)\s+(?:la\s+)?scadenza\s+"
    r"(.+?)(?:\s+(?:del fascicolo|della pratica)\s+(.+?))?\s*[.!?]?\s*$",
    re.I,
)

_MODIFICA = re.compile(
    r"\s*(?:modifica|aggiorna)\s+(?:la\s+)?scadenza\s+"
    r"([^;]+?)(?:\s+(?:del fascicolo|della pratica)\s+([^;]+?))?\s*;\s*(.+)",
    re.I,
)
_CAMPI_MODIFICA = {
    "titolo": ("titolo", "Titolo"), "descrizione": ("descrizione", "Descrizione"),
    "nota": ("note", "Note"), "note": ("note", "Note"),
    "perentoria": ("perentorio", "Perentoria"), "tipo": ("tipo", "Tipo"),
    "responsabile": ("id_utente_responsabile", "Responsabile"),
    "fascicolo": ("id_fascicolo", "Fascicolo"),
}

_AMBITO = "aggiornamento_scadenza"
_NOTA = re.compile(r"(.*?)\s*;\s*nota\s+(.+)", re.I | re.S)
_CONFERMA = re.compile(r"conferma (completamento|nuova data|eliminazione|modifica) scadenza ([a-f0-9]{24})", re.I)


def _identita_fascicolo(fascicolo) -> list:
    return [fascicolo.titolo, fascicolo.id_cliente, fascicolo.rg_completo, fascicolo.tribunale,
            fascicolo.codice_ufficio_portale]


def _etichetta_fascicolo(fascicolo) -> str:
    return " · ".join(testo for testo in (fascicolo.titolo, fascicolo.rg_completo, fascicolo.tribunale) if testo)


def completa_scadenza_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    conferma = _CONFERMA.fullmatch(question.strip().rstrip(".!?"))
    nota_match = _NOTA.fullmatch(question)
    match = _RICHIESTA.fullmatch(nota_match[1] if nota_match else question)
    nota = nota_match[2].strip().strip('«»“”"') if nota_match and match else ""
    sposta = _SPOSTA.fullmatch(question)
    elimina = _ELIMINA.fullmatch(question)
    modifica = _MODIFICA.fullmatch(question)
    if not (match or sposta or elimina or modifica or conferma):
        return None

    from flask import current_app, g, session
    from pct.scadenziario_sql_writer import ScadenziarioConflict
    from pct.scadenziario import StatoTermine, TipoTermine
    from pct.scadenze_stato import esito_udienza_da_registrare
    from pct.scadenze_titolo_avvocato import traccia_titolo_avvocato
    from pct.template_atti_lex_service import normalize_text
    from web.helpers import get_fascicoli, get_scadenziario, get_utenti
    from web.services.react_scadenziario_bridge import _all_scadenze, _row
    from web.services.scadenza_data_manuale import revisione_data_manuale, revisione_scadenza

    azione = conferma[1].casefold() if conferma else (
        "eliminazione" if elimina else "modifica" if modifica else "nuova data" if sposta else "completamento"
    )
    eliminazione = azione == "eliminazione"
    modifica_dati = azione == "modifica"
    verifica_stato = not (eliminazione or modifica_dati)
    tipo_richiesta = {"eliminazione": "elimina_scadenza", "nuova data": "sposta_scadenza",
                      "completamento": "completa_scadenza", "modifica": "modifica_scadenza"}[azione]

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type=tipo_richiesta)
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Scadenziario IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(permesso) for permesso in ("scadenziario.leggi", "scadenziario.scrivi")):
        return risposta("Il profilo attivo non consente di modificare scadenze.")

    studio = session.get("tenant_slug")
    gestore = get_scadenziario()
    if conferma:
        percorso = percorso_conferma(_AMBITO, conferma[2].casefold())
        scaduta = "La conferma non è più valida. Riapri la proposta."
        try:
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta["utente"] != str(utente.id) or proposta["studio"] != studio
                    or proposta["azione"] != azione or time.time() - proposta["creato"] > TTL):
                return risposta(scaduta)
            percorso.unlink()
        except FileNotFoundError:
            return risposta(scaduta)
        voce = gestore.get(proposta["scadenza"])
        if not voce or (voce.id_fascicolo and (
            not utente.ha_permesso("fascicoli.leggi") or not fascicolo_accessibile(voce.id_fascicolo)
        )):
            return risposta("La scadenza non è più accessibile.")
        if revisione_scadenza(voce) != proposta["revisione"]:
            return risposta("La scadenza è cambiata. Riapri la proposta.")
        fascicolo = None
        if (eliminazione or modifica_dati) and voce.id_fascicolo:
            fascicolo = get_fascicoli().get(voce.id_fascicolo)
            if not fascicolo or proposta.get("fascicolo") != _identita_fascicolo(fascicolo):
                return risposta("I dati del fascicolo sono cambiati. Riapri la proposta.")
        if verifica_stato and voce.stato not in {StatoTermine.APERTO, StatoTermine.SCADUTO}:
            return risposta("Lo stato della scadenza è cambiato. Riapri la proposta.")
        try:
            if eliminazione:
                gestore.elimina(voce.id)
                esito = "Scadenza eliminata."
                audit = "scadenziario.elimina"
            elif modifica_dati:
                campi_modifica = proposta["variazioni"]
                if nuovo_responsabile := campi_modifica.get("id_utente_responsabile"):
                    responsabile = get_utenti().get(nuovo_responsabile)
                    if (not responsabile or not responsabile.attivo
                            or nome_responsabile(responsabile) != proposta["nuovo_responsabile"]):
                        return risposta("Il responsabile è cambiato o non è più attivo. Riapri la proposta.")
                destinazione = fascicolo
                if nuovo_id := campi_modifica.get("id_fascicolo"):
                    if not utente.ha_permesso("fascicoli.leggi") or not fascicolo_accessibile(nuovo_id):
                        return risposta("Il fascicolo di destinazione non è più accessibile.")
                    destinazione = get_fascicoli().get(nuovo_id)
                    if not destinazione or _identita_fascicolo(destinazione) != proposta["nuovo_fascicolo"]:
                        return risposta("Il fascicolo di destinazione è cambiato. Riapri la proposta.")
                if proposta.get("calcolo"):
                    if campi_modifica.get("id_fascicolo") == "":
                        destinazione = None
                    calcolo_attuale = ricalcola_scadenza(voce, fascicolo, destinazione, proposta["opzioni_calcolo"])
                    if calcolo_attuale != proposta["calcolo"]:
                        return risposta("L’esito del calcolo è cambiato. Riapri la proposta.")
                    campi_modifica.update(calcolo_attuale)
                traccia = traccia_titolo_avvocato(voce, campi_modifica.get("titolo", voce.titolo))
                gestore.aggiorna(voce.id, **campi_modifica, **traccia)
                esito = "Dati della scadenza aggiornati."
                audit = "scadenziario.modifica"
            elif azione == "nuova data":
                if not revisione_data_manuale(voce):
                    return risposta("Questa scadenza ha un calcolo associato. Apri il modulo per rivedere il calcolo.")
                gestore.aggiorna(voce.id, data_scadenza=proposta["data"])
                esito = "Data della scadenza aggiornata."
                audit = "scadenziario.modifica"
            else:
                if esito_udienza_da_registrare(voce):
                    return risposta("Registra l’esito dell’udienza dalla sua preparazione.")
                gestore.completa(voce.id, note=proposta["nota"])
                esito = "Scadenza segnata come completata."
                audit = "scadenziario.completa"
        except ScadenziarioConflict:
            return risposta("La scadenza è cambiata. Riapri la proposta.")
        except (ValueError, KeyError) as exc:
            return risposta(str(exc))
        runtime = current_app.extensions["core_runtime"]
        runtime["audit"](audit, "scadenza", voce.id)
        runtime["sync_pubblica"]("elimina" if eliminazione else "modifica", "scadenze", voce.id)
        if eliminazione:
            return risposta(esito, [{"type": "actions", "title": "Scadenziario", "items": [{
                "label": "Apri lo Scadenziario", "href": "/scadenziario",
            }]}])
        return risposta(esito, [{"type": "actions", "title": "Scadenziario", "items": [{
            "label": "Apri la scadenza", "href": f"/scadenziario/{quote(str(voce.id), safe='')}",
        }]}])

    titolo, riferimento = (elimina or modifica or sposta or match).groups()[:2]
    nuova_data = None
    if sposta:
        try:
            nuova_data = (datetime.strptime(sposta[3], "%d/%m/%Y").date()
                          if "/" in sposta[3] else date.fromisoformat(sposta[3]))
        except ValueError:
            return risposta("Indica una data valida per la scadenza.")
    titolo = titolo.strip(' “„”«»"')
    id_esatto = titolo[3:].strip() if titolo.casefold().startswith("id ") else ""
    pratica = None
    if riferimento or fascicolo_id:
        if not utente.ha_permesso("fascicoli.leggi"):
            return risposta("Il profilo attivo non consente di consultare il fascicolo.")
        candidati = fascicoli_per_riferimento(get_fascicoli(), (riferimento or "").strip(' “„”«»"'), fascicolo_id)
        if len(candidati) != 1:
            return risposta("Indica un solo fascicolo visibile, usando il titolo, l’ID o il RG con l’ufficio giudiziario.")
        pratica = candidati[0]

    puo_leggere_fascicoli = utente.ha_permesso("fascicoli.leggi")
    chiave = normalize_text(titolo)
    scadenze = [
        voce for voce in _all_scadenze(gestore)
        if (str(voce.id) == id_esatto if id_esatto else bool(chiave) and normalize_text(voce.titolo) == chiave)
        and (not pratica or voce.id_fascicolo == pratica.id)
        and (not voce.id_fascicolo or (puo_leggere_fascicoli and fascicolo_accessibile(voce.id_fascicolo)))
    ]
    if not scadenze:
        return risposta("Non ho trovato una scadenza visibile con questo riferimento.")
    if len(scadenze) != 1:
        return risposta("Più scadenze corrispondono. Indica l’ID della scadenza o il fascicolo con l’ufficio giudiziario.")
    voce = scadenze[0]
    if azione == "completamento" and esito_udienza_da_registrare(voce):
        return risposta("Registra l’esito dell’udienza dalla sua preparazione.")
    if verifica_stato and voce.stato == StatoTermine.COMPLETATO:
        return risposta("La scadenza indicata risulta già completata.")
    if verifica_stato and voce.stato not in {StatoTermine.APERTO, StatoTermine.SCADUTO}:
        return risposta("Lo stato della scadenza indicata non consente il completamento.")

    fascicoli = {pratica.id: pratica} if pratica else get_fascicoli() if voce.id_fascicolo else {}
    dati = _row(voce, gestione_fascicoli=fascicoli, gestione_utenti=None)
    campi = [{"label": label, "value": dati[key]} for key, label in (
        ("dateLabel", "Scadenza"), ("statusLabel", "Stato"), ("fascicoloLabel", "Fascicolo"),
        ("officeLabel", "Ufficio giudiziario"),
    ) if dati.get(key)]
    href = f"/scadenziario/{quote(str(voce.id), safe='')}?vista=tutte"
    apertura = {"label": "Verifica la scadenza", "href": href}
    testo_proposta = "Verifica i dati prima di registrare il completamento."
    identita_pratica = []
    variazioni = {}
    nuovo_responsabile, nuovo_fascicolo = "", []
    calcolo, opzioni_calcolo = {}, {}
    if eliminazione or modifica_dati:
        campi.append({"label": "ID scadenza", "value": str(voce.id)})
        if voce.id_fascicolo:
            pratica = pratica or get_fascicoli().get(voce.id_fascicolo)
            if not pratica:
                return risposta("La scadenza non è più accessibile.")
            identita_pratica = _identita_fascicolo(pratica)
            if pratica.rg_completo:
                campi.append({"label": "R.G.", "value": pratica.rg_completo})
    if eliminazione:
        testo_proposta = "Verifica quale scadenza eliminare. La conferma rimuove la voce dallo Scadenziario."
    elif modifica:
        testo_proposta = "Verifica le modifiche alla scadenza prima di salvarle."
        proposti = set()
        destinazione = pratica
        for parte in modifica[3].split(";"):
            parte = parte.strip()
            opzione = next((nome for nome in (*OPZIONI_UFFICIO, "ricalcola")
                            if parte.casefold().startswith(nome + " ")), "")
            if opzione:
                valore_opzione = parte[len(opzione):].strip()
                if opzione in opzioni_calcolo or not valore_opzione:
                    return risposta("Indica ciascuna opzione del ricalcolo una sola volta.")
                opzioni_calcolo[opzione] = valore_opzione
                continue
            chiave_campo, _, valore = parte.partition(" ")
            campo, etichetta = _CAMPI_MODIFICA.get(chiave_campo.casefold(), ("", ""))
            valore = valore.strip().strip('«»“”"').strip()
            if not campo or campo in proposti or not valore:
                return risposta("Indica ciascun campo una sola volta tra titolo, descrizione, note, tipo, perentoria, responsabile e fascicolo.")
            proposti.add(campo)
            if campo == "titolo" and not 4 <= len(valore) <= 200:
                return risposta("Indica un titolo da 4 a 200 caratteri.")
            if campo == "tipo":
                tipo = next((t for t in TipoTermine if normalize_text(t.value) == normalize_text(valore)), None)
                if tipo is None:
                    return risposta("Il tipo indicato non è disponibile nello Scadenziario.")
                valore = tipo.value
            if campo == "perentorio":
                if normalize_text(valore) not in {"si", "no"}:
                    return risposta("Per il campo perentoria indica «sì» o «no».")
                valore = normalize_text(valore) == "si"
            attuale = getattr(voce, campo)
            attuale_testo = getattr(attuale, "value", attuale)
            nuovo_testo = valore
            if campo == "perentorio":
                attuale_testo = "Sì" if attuale else "No"
                nuovo_testo = "Sì" if valore else "No"
            if campo == "id_utente_responsabile":
                utenti = get_utenti()
                responsabile = None
                if normalize_text(valore) != "nessuno":
                    responsabile = riferimento_responsabile(utenti, valore)
                    if not responsabile:
                        return risposta("Indica un solo responsabile attivo, usando il nome utente o l’ID.")
                precedente = utenti.get(attuale) if attuale else None
                attuale_testo = nome_responsabile(precedente) if precedente else (attuale or "Nessuno")
                nuovo_responsabile = nome_responsabile(responsabile) if responsabile else ""
                nuovo_testo = nuovo_responsabile or "Nessuno"
                valore = responsabile.id if responsabile else ""
            if campo == "id_fascicolo":
                if not utente.ha_permesso("fascicoli.leggi"):
                    return risposta("Il profilo attivo non consente di consultare il fascicolo.")
                destinazione = None
                if normalize_text(valore) != "nessuno":
                    candidati = fascicoli_per_riferimento(get_fascicoli(), valore)
                    if len(candidati) != 1:
                        return risposta("Indica un solo fascicolo di destinazione visibile, usando l’ID o il RG con l’ufficio.")
                    destinazione = candidati[0]
                valore = destinazione.id if destinazione else ""
                attuale_testo = _etichetta_fascicolo(pratica) if pratica else "Nessuno"
                nuovo_testo = _etichetta_fascicolo(destinazione) if destinazione else "Nessuno"
                nuovo_fascicolo = _identita_fascicolo(destinazione) if destinazione else []
            if attuale == valore:
                continue
            variazioni[campo] = valore
            campi.extend([
                {"label": f"{etichetta} prima", "value": attuale_testo or "Vuoto"},
                {"label": f"{etichetta} dopo", "value": nuovo_testo},
            ])
        flag_ricalcolo = opzioni_calcolo.pop("ricalcola", "")
        autorizza_ricalcolo = normalize_text(flag_ricalcolo) == "si"
        if flag_ricalcolo and not autorizza_ricalcolo:
            return risposta("Per ricalcolare indica «ricalcola sì».")
        cambia_calcolata = "id_fascicolo" in variazioni and (voce.ha_calcolo_avanzato or voce.source_event_at)
        if (cambia_calcolata or opzioni_calcolo) and not autorizza_ricalcolo:
            return risposta("Per cambiare il fascicolo di un termine calcolato o le regole locali aggiungi «ricalcola sì».")
        if autorizza_ricalcolo:
            try:
                calcolo = ricalcola_scadenza(voce, pratica, destinazione, opzioni_calcolo)
            except (ValueError, KeyError) as exc:
                return risposta(str(exc))
            campi.extend({"label": label, "value": valore} for label, valore in (
                ("Evento origine", voce.source_event_at),
                ("Termine legale prima", voce.legal_due_at or voce.data_scadenza),
                ("Termine legale dopo", calcolo["legal_due_at"]),
                ("Termine operativo dopo", calcolo["operational_due_at"] or "Nessuno"),
                ("Ufficio del calcolo", calcolo["judicial_office_name"] or "Nessuno"),
                ("Regola locale prima", voce.judicial_office_patron_name or "Nessuna"),
                ("Regola locale dopo", calcolo["judicial_office_patron_name"] or "Nessuna"),
                ("Fonte indicata", calcolo["judicial_office_source_url"]),
                ("Dettaglio calcolo", " ".join(json.loads(calcolo["trace_json"]))),
            ) if valore)
        if not variazioni and not calcolo:
            return risposta("I dati indicati sono già registrati nella scadenza.")
    elif nuova_data:
        revisione = revisione_data_manuale(voce)
        modifica_url = f"/scadenziario/{quote(str(voce.id), safe='')}/modifica"
        if not revisione:
            return risposta("Questa scadenza ha un calcolo associato. Apri il modulo per rivedere il calcolo.", [{
                "type": "actions", "title": "Scadenziario", "items": [{"label": "Apri il calcolo del termine", "href": modifica_url}],
            }])
        if voce.data_scadenza == nuova_data.isoformat():
            return risposta("La scadenza è già registrata per la data indicata.")
        query = urlencode({"lex_nuova_data": nuova_data.isoformat(), "lex_revisione": revisione})
        campi.append({"label": "Data proposta", "value": nuova_data.strftime("%d/%m/%Y")})
        apertura = {"label": "Verifica la nuova data", "href": f"{modifica_url}?{query}"}
        testo_proposta = "Verifica la nuova data prima di registrarla."
    elif nota:
        campi.append({"label": "Nota di completamento", "value": nota})

    nonce = secrets.token_hex(12)
    crea_conferma(_AMBITO, nonce, {
        "utente": str(utente.id), "studio": studio, "creato": time.time(),
        "scadenza": voce.id, "azione": azione, "revisione": revisione_scadenza(voce),
        "data": nuova_data.isoformat() if nuova_data else "", "nota": nota, "fascicolo": identita_pratica,
        "calcolo": calcolo, "opzioni_calcolo": opzioni_calcolo,
        "variazioni": variazioni, "nuovo_responsabile": nuovo_responsabile, "nuovo_fascicolo": nuovo_fascicolo,
    })
    return risposta(testo_proposta, [
        {"type": "client_card", "title": dati["title"], "fields": campi},
        {"type": "actions", "title": "Scadenziario", "items": [
            apertura, {"label": f"Conferma {azione} scadenza", "kind": "mutation", "requires_confirmation": True,
                        "prompt": f"Conferma {azione} scadenza {nonce}"},
        ]},
    ])
