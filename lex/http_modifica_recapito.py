"""Compila una modifica di recapito nel modulo nativo di clienti e soggetti."""
from __future__ import annotations

import json
import re
import secrets
import time
from dataclasses import asdict, replace
from urllib.parse import quote, urlencode

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .formatting.ui_payloads import direct_answer_payload

_DESTINATARIO = (
    r"(?:del (cliente|soggetto)\s+(.+?)|"
    r"(?:(?:del|della)\s+|dell['’])(.+?)\s+del fascicolo(?:\s+(.+?))?)"
)
_VERBO_MODIFICA = r"\s*(?:imposta|aggiorna|cambia|modifica)\s+(?:(?:il|la|l['’])\s*)?"
_RICHIESTA = re.compile(
    _VERBO_MODIFICA + r"(pec|email|telefono|cellulare)\s+" + _DESTINATARIO
    + r"\s+(?:a|in|con)(?!\s+(?:codice fiscale|c f|cf|partita iva|p iva)\b)\s+"
    r'(?:"([^"\r\n]+)"|“([^”\r\n]+)”|«([^»\r\n]+)»|([^\r\n]+?))\s*[!?]?\s*$', re.I,
)
_INDIRIZZO_SOGGETTO = re.compile(
    _VERBO_MODIFICA + r"indirizzo\s+" + _DESTINATARIO
    + r'\s+(?:a|in)\s+["“«](?P<indirizzo>[^"”»\r\n]{1,240})["”»]\s*[!?]?\s*$', re.I,
)
_PARTE_NOMINATIVA = re.compile(
    r'(.+?)\s+(?:"([^"\r\n]+)"|“([^”\r\n]+)”|«([^»\r\n]+)»|\(([^()\r\n]+)\))'
)
_STATO_CLIENTE = re.compile(r"\s*(archivia|riattiva)\s+(?:il\s+)?cliente\s+(.+?)\s*[!?]?\s*$", re.I)
_INDIRIZZO_CLIENTE = re.compile(
    r'(?:imposta|aggiorna|cambia|modifica) (?:(?:il|la) )?(?P<tipo>sede legale|domicilio|residenza)'
    r' del cliente (?P<cliente>[^\r\n]{1,250}?) (?:a|in) (?:["“«])(?P<indirizzo>[^"”»\r\n]{1,240})(?:["”»])', re.I,
)
_INDIRIZZO_IT = re.compile(
    r"(?P<via>[^,]{1,120}),\s*(?P<civico>[^,]{1,15}),\s*(?P<cap>\d{5})\s+"
    r"(?P<comune>[^(),]{1,80})\s+\((?P<provincia>[a-z]{2})\)", re.I,
)
_INDIRIZZO_ESTERO = re.compile(
    r"(?P<via>[^,]{1,120}),\s*(?P<civico>[^,]{1,15}),\s*(?P<cap>[a-z0-9][a-z0-9 -]{0,18})?\s*,"
    r"\s*(?P<comune>[^,]{1,80}),\s*(?P<nazione>[^\W\d_](?:[^\W\d_]|[ '\u2019-]){1,59})", re.I,
)
_TIPI_INDIRIZZO = {"sede_legale": "Sede legale", "domicilio": "Domicilio", "residenza": "Residenza"}
_CONFERMA_RECAPITO = re.compile(r"conferma aggiornamento (?P<tipo>recapito|stato cliente|indirizzo cliente|indirizzo soggetto) (?P<nonce>[a-f0-9]{24})", re.I)
_AMBITO_RECAPITO = "recapito_cliente"
_CAMPI_RECAPITO = {"pec": "PEC", "email": "Email", "telefono": "Telefono", "cellulare": "Cellulare"}
_EMAIL = re.compile(r"[^\s,;<>@]+@[^\s,;<>@]+\.[^\s,;<>@]+")



def _prepara_indirizzo(testo: str) -> dict[str, str] | None:
    from pct.clienti import Indirizzo

    testo = testo.strip()
    italiano = _INDIRIZZO_IT.fullmatch(testo)
    dati = italiano or _INDIRIZZO_ESTERO.fullmatch(testo)
    if not dati:
        return None
    campi = {nome: (valore or "").strip() for nome, valore in dati.groupdict().items()}
    if not all(campi.get(nome) for nome in ("via", "civico", "comune")):
        return None
    if italiano:
        campi["provincia"] = campi["provincia"].upper()
    elif campi["nazione"].casefold() in {"italia", "italy", "it", "ita"}:
        return None
    return asdict(Indirizzo(**campi))


def modifica_recapito_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    match = _RICHIESTA.fullmatch(question)
    stato_cliente = _STATO_CLIENTE.fullmatch(question)
    indirizzo_cliente = _INDIRIZZO_CLIENTE.fullmatch(question.strip().rstrip(".?!"))
    indirizzo_soggetto = _INDIRIZZO_SOGGETTO.fullmatch(question)
    conferma = _CONFERMA_RECAPITO.fullmatch(question.strip())
    if not any((match, stato_cliente, indirizzo_cliente, indirizzo_soggetto, conferma)):
        return None

    from flask import current_app, g, session
    from pct.clienti import Indirizzo, StatoCliente
    from pct.condivisione import RuoloCondivisione
    from pct.soggetti import soggetto_revision
    from pct.template_atti_lex_service import clienti_per_riferimento, normalize_text
    from web.helpers import get_clienti, get_fascicoli, get_soggetti
    from web.services.clienti_visibilita import loader_clienti_visibili

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="modifica_recapito")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Anagrafiche IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente:
        return risposta("Accedi allo studio per modificare le anagrafiche.")
    runtime = current_app.extensions.get("core_runtime") or {}
    scrivibile = runtime.get("cliente_accessibile")
    tenant = session.get("tenant_slug")
    utente_id = str(getattr(utente, "id", "") or "")
    if conferma:
        try:
            percorso = percorso_conferma(_AMBITO_RECAPITO, conferma["nonce"].casefold())
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (not tenant or not utente_id or proposta["utente"] != utente_id or proposta["studio"] != tenant
                    or time.time() - proposta["creato"] > TTL):
                return risposta("La conferma non è più valida. Riapri la proposta.")
            tipo_proposta = proposta.get("tipo", "cliente")
            soggetto = tipo_proposta == "soggetto"
            if soggetto and not all(utente.ha_permesso(p) for p in ("clienti.leggi", "clienti.scrivi")):
                return risposta("Il profilo attivo non consente di modificare i soggetti.")
            gestore = get_soggetti() if soggetto else get_clienti()
            scheda = gestore.get(proposta.get("scheda") or proposta.get("cliente"))
            id_cliente = (scheda.id_cliente if soggetto else scheda.id) if scheda else ""
            if not scheda or (id_cliente and (
                not callable(scrivibile) or not scrivibile(id_cliente, RuoloCondivisione.SCRITTURA)
            )):
                return risposta(f"Il profilo attivo non consente di modificare questa scheda {tipo_proposta}.")
            if soggetto and proposta.get("fascicolo"):
                from .fascicolo_accesso import fascicoli_per_riferimento

                fid = proposta["fascicolo"]
                if not utente.ha_permesso("fascicoli.leggi") or not fascicoli_per_riferimento(get_fascicoli(), "", fid):
                    return risposta("Il fascicolo della proposta non è più accessibile.")
                nel_ruolo = {voce.id for parte, voce in gestore.parti_fascicolo(fid)
                             if parte.ruolo.value == proposta["ruolo"]}
                if scheda.id not in nel_ruolo or (proposta["ruolo_univoco"] and len(nel_ruolo) != 1):
                    return risposta("Il ruolo nel fascicolo è cambiato. Riapri la proposta.")
            campo = proposta["campo"]
            stato_richiesto = campo == "stato"
            indirizzo_richiesto = campo == "indirizzo" if soggetto else campo in _TIPI_INDIRIZZO
            tipo_conferma = f"indirizzo {tipo_proposta}" if indirizzo_richiesto else ("stato cliente" if stato_richiesto else "recapito")
            if tipo_conferma != conferma["tipo"].casefold():
                return risposta("La conferma non corrisponde alla proposta.")
            if stato_richiesto:
                if soggetto or proposta["valore"] not in {StatoCliente.ATTIVO.value, StatoCliente.ARCHIVIATO.value}:
                    return risposta("Lo stato richiesto non è disponibile.")
                attuale = scheda.stato.value
            elif indirizzo_richiesto:
                attuale = asdict(scheda.indirizzo if soggetto else getattr(scheda, f"indirizzo_{campo}"))
            elif campo in _CAMPI_RECAPITO:
                attuale = getattr(scheda.recapiti, campo)
            else:
                return risposta("Il campo richiesto non è disponibile.")
            revisione = soggetto_revision(scheda) if soggetto else scheda.modificato_il
            if [revisione, attuale] != proposta["revisione"]:
                return risposta("L’anagrafica è cambiata. Riapri la proposta.")
            percorso.unlink()
            if soggetto:
                campi = ({"indirizzo": Indirizzo(**proposta["valore"])} if indirizzo_richiesto else
                         {"recapiti": replace(scheda.recapiti, **{campo: proposta["valore"]})})
                gestore.aggiorna(scheda.id, expected_revision=revisione, **campi)
                if callable(audit := runtime.get("audit")):
                    audit("soggetti.modifica", "soggetto", scheda.id, dettagli=scheda.nome_completo)
            else:
                if stato_richiesto:
                    gestore.aggiorna(scheda.id, stato=StatoCliente(proposta["valore"]))
                elif indirizzo_richiesto:
                    gestore.aggiorna_indirizzo(scheda.id, campo, **proposta["valore"])
                else:
                    gestore.aggiorna_recapiti(scheda.id, **{campo: proposta["valore"]})
                if callable(sync := runtime.get("sync_pubblica")):
                    sync("modifica", "clienti", scheda.id)
            if stato_richiesto:
                nuovo_stato = "archiviata" if proposta["valore"] == StatoCliente.ARCHIVIATO.value else "riattivata"
                return risposta(f"Scheda cliente «{scheda.nome_completo}» {nuovo_stato}.")
            if indirizzo_richiesto:
                return risposta(f"Indirizzo aggiornato per «{scheda.nome_completo}».")
            return risposta(f"{_CAMPI_RECAPITO[campo]} aggiornata per «{scheda.nome_completo}»."
                            if campo in {"pec", "email"} else f"{_CAMPI_RECAPITO[campo]} aggiornato per «{scheda.nome_completo}».")
        except FileNotFoundError:
            return risposta("La conferma non è più valida. Riapri la proposta.")
        except ValueError as exc:
            return risposta(str(exc))
    if stato_cliente:
        azione, nome = stato_cliente.groups()
        campo, tipo, ruolo, riferimento_fascicolo = "stato", "cliente", None, None
        valore = StatoCliente.ARCHIVIATO.value if azione.casefold() == "archivia" else StatoCliente.ATTIVO.value
    elif indirizzo_cliente or indirizzo_soggetto:
        if indirizzo_cliente:
            campo = indirizzo_cliente["tipo"].casefold().replace(" ", "_")
            tipo, nome, ruolo, riferimento_fascicolo = "cliente", indirizzo_cliente["cliente"], None, None
        else:
            campo = "indirizzo"
            tipo, nome, ruolo, riferimento_fascicolo, _ = indirizzo_soggetto.groups()
            if tipo and tipo.casefold() == "cliente":
                return risposta("Indica quale indirizzo del cliente modificare: sede legale, domicilio o residenza.")
        valore = _prepara_indirizzo((indirizzo_cliente or indirizzo_soggetto)["indirizzo"])
        if not valore:
            return risposta(
                "Indica l’indirizzo italiano come «Via, civico, CAP Comune (Provincia)» "
                "oppure quello estero come «Via, civico, codice postale, città, paese»."
            )
    else:
        campo, tipo, nome, ruolo, riferimento_fascicolo, *valori = match.groups()
        valore = next(v.strip() for v in valori if v is not None)
    if ruolo and (parte_nominativa := _PARTE_NOMINATIVA.fullmatch(ruolo)):
        ruolo, *nominativi = parte_nominativa.groups()
        nome = next(nominativo for nominativo in nominativi if nominativo is not None)
    tipo = (tipo or "soggetto").casefold()
    fascicolo = None
    campo = campo.casefold()
    if campo in {"pec", "email"}:
        if len(valore) > 254 or not _EMAIL.fullmatch(valore):
            return risposta("Indica un solo indirizzo email valido.")
    elif campo in _CAMPI_RECAPITO and (len(valore) > 40 or not re.fullmatch(r"\+?[\d\s()./-]+", valore) or len(re.findall(r"\d", valore)) < 3):
        return risposta("Indica un numero di telefono valido.")

    try:
        if tipo == "cliente":
            archivio = loader_clienti_visibili(get_clienti)().tutti(stato=None)
        else:
            if not utente.ha_permesso("clienti.leggi") or not utente.ha_permesso("clienti.scrivi"):
                return risposta("Il profilo attivo non consente di modificare i soggetti.")
            soggetti = get_soggetti()
            if ruolo:
                if not utente.ha_permesso("fascicoli.leggi"):
                    return risposta("Il profilo attivo non consente di consultare i fascicoli.")
                from .fascicolo_accesso import fascicoli_per_riferimento

                fascicoli = fascicoli_per_riferimento(get_fascicoli(), riferimento_fascicolo or "", fascicolo_id)
                if len(fascicoli) != 1:
                    return risposta("Indica il numero interno o l’ID di un solo fascicolo visibile.")
                fascicolo = fascicoli[0]
                from .http_soggetti_parti import ruolo_soggetto_per_riferimento

                ruolo_cercato = ruolo_soggetto_per_riferimento(ruolo)
                soggetti_del_ruolo = {
                    soggetto.id: soggetto
                    for parte, soggetto in soggetti.parti_fascicolo(fascicolo.id)
                    if parte.ruolo == ruolo_cercato
                }
                candidati_soggetti = soggetti_del_ruolo.values()
            else:
                candidati_soggetti = soggetti.tutti()
            archivio = [
                soggetto for soggetto in candidati_soggetti
                if not soggetto.id_cliente or (
                    callable(scrivibile) and scrivibile(soggetto.id_cliente, RuoloCondivisione.LETTURA)
                )
            ]
        candidati = clienti_per_riferimento(list(archivio), normalize_text(nome)) if nome else list(archivio)
        if ruolo and not candidati:
            return risposta("Non ho trovato una scheda soggetto visibile che corrisponde al ruolo e al riferimento indicati nel fascicolo.")
        if ruolo and len(candidati) > 1:
            return risposta("Più soggetti ricoprono questo ruolo nel fascicolo. Ripeti la richiesta aggiungendo il nominativo completo, il codice fiscale o l’ID tra virgolette dopo il ruolo.")
        if len(candidati) != 1:
            return risposta(f"Indica il nominativo completo o il codice fiscale di un solo {tipo} visibile.")
        scheda = candidati[0]
        id_cliente = scheda.id if tipo == "cliente" else scheda.id_cliente
        if id_cliente and (not callable(scrivibile) or not scrivibile(id_cliente, RuoloCondivisione.SCRITTURA)):
            return risposta(f"Il profilo attivo non consente di modificare questa scheda {tipo}.")
        if campo == "stato" and scheda.stato == valore:
            return risposta(f"Il cliente risulta già {valore.lower()}.")
    except Exception:
        current_app.logger.exception("Preparazione della modifica anagrafica tramite Lex non riuscita")
        return risposta("La scheda anagrafica non è disponibile in questa richiesta.")

    area = "clienti" if tipo == "cliente" else "soggetti"
    scheda_id = quote(str(scheda.id), safe="")
    frammento = urlencode({f"id_{tipo}": scheda.id, "campo": campo, "valore": valore})
    indirizzo_richiesto = campo in _TIPI_INDIRIZZO or campo == "indirizzo"
    etichetta = _TIPI_INDIRIZZO.get(campo, "Indirizzo") if indirizzo_richiesto else _CAMPI_RECAPITO.get(campo, "Nuovo stato")
    valore_mostrato = str(Indirizzo(**valore)) if indirizzo_richiesto else valore.capitalize() if campo == "stato" else valore
    link_modifica = f"/{area}/{scheda_id}/modifica"
    if not indirizzo_richiesto:
        link_modifica += f"#lex-recapito?{frammento}"
    blocco = {
        "type": "client_card", "title": scheda.nome_completo,
        "fields": [{"label": etichetta, "value": valore_mostrato}],
        "actions": [{"label": f"Apri Modifica {tipo}", "href": link_modifica}],
    }
    if fascicolo is not None:
        blocco["subtitle"] = f"{ruolo.strip().capitalize()} · {fascicolo.titolo}"
    if tenant and utente_id:
        stato_richiesto = campo == "stato"
        if indirizzo_richiesto:
            attuale = asdict(scheda.indirizzo if tipo == "soggetto" else getattr(scheda, f"indirizzo_{campo}"))
        else:
            attuale = scheda.stato.value if stato_richiesto else getattr(scheda.recapiti, campo)
        if attuale == valore:
            return risposta(f"Il dato indicato è già registrato per «{scheda.nome_completo}».")
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO_RECAPITO, nonce, {
            "utente": utente_id, "studio": tenant, "creato": time.time(),
            "tipo": tipo, "scheda": scheda.id, "campo": campo, "valore": valore,
            "revisione": [soggetto_revision(scheda) if tipo == "soggetto" else scheda.modificato_il, attuale],
            "fascicolo": fascicolo.id if fascicolo else "", "ruolo": ruolo_cercato.value if fascicolo else "",
            "ruolo_univoco": bool(fascicolo and not nome),
        })
        campo_attuale = "Stato attuale" if stato_richiesto else f"{etichetta} attuale"
        valore_attuale = str(Indirizzo(**attuale)) if indirizzo_richiesto else attuale
        blocco["fields"].insert(0, {"label": campo_attuale, "value": valore_attuale or "Assente"})
        tipo_conferma = f"indirizzo {tipo}" if indirizzo_richiesto else ("stato cliente" if stato_richiesto else "recapito")
        blocco["actions"].append({
            "label": f"Conferma aggiornamento {tipo_conferma}", "kind": "mutation", "requires_confirmation": True,
            "prompt": f"Conferma aggiornamento {tipo_conferma} {nonce}",
        })
        testo = "Verifica i dati proposti e conferma per salvare."
        return risposta(testo, [blocco])
    return risposta("La modifica è pronta nel modulo. Verifica i dati e salva la scheda per applicarla.", [blocco])
