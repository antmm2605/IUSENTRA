"""Proposta e conferma della creazione di un soggetto nell'anagrafica dello studio."""
from __future__ import annotations

import json
import re
import secrets
import time
from types import SimpleNamespace
from urllib.parse import quote

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload

_AMBITO = "creazione_soggetto"
_NUOVO = re.compile(r"(?:crea|registra|aggiungi) (?:un )?(?:nuovo )?soggetto(?:\s+(.*))?", re.I | re.S)
_CONFERMA = re.compile(r"conferma creazione soggetto ([a-f0-9]{24})", re.I)
_CAMPI = (
    "tipo", "nome", "cognome", "ragione sociale", "codice fiscale", "partita iva",
    "data nascita", "luogo nascita", "provincia nascita", "sesso", "forma giuridica",
    "rappresentante legale", "qualifica", "ordine", "numero iscrizione", "via", "civico",
    "cap", "comune", "provincia", "nazione", "telefono", "cellulare", "email", "pec",
    "fax", "sito web", "note", "tag", "ruolo", "fascicolo", "nota collegamento",
)
_FORMATO = "Indica i campi su righe separate, ad esempio “Crea soggetto” seguito da “Nome Anna” e “Cognome Rossi”."


def campi_soggetto_da_testo(testo: str) -> dict[str, str]:
    campi = {}
    for riga in re.split(r"[;\n]+", testo):
        riga = riga.strip()
        if not riga:
            continue
        campo = next((voce for voce in sorted(_CAMPI, key=len, reverse=True)
                      if riga.casefold().startswith(voce + " ")), "")
        chiave = campo.replace(" ", "_")
        valore = riga[len(campo):].strip()
        if not campo or not valore or chiave in campi:
            raise ValueError(_FORMATO)
        campi[chiave] = valore
    return campi


def crea_soggetto_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    testo = question.strip()
    comando = _NUOVO.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo.rstrip(".!?"))
    if not (comando or conferma):
        return None

    from flask import current_app, g, session
    from pct.soggetti import TipoSoggetto, SoggettoConcurrentUpdate, soggetto_coincide_con_cliente
    from pct.template_atti_lex_service import normalize_text
    from web.helpers import get_clienti, get_fascicoli, get_soggetti
    from .http_soggetti_parti import ruolo_soggetto_per_riferimento
    from web.services.soggetti_anagrafica import crea_soggetto_da_campi

    def risposta(messaggio: str, blocco: dict | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type=_AMBITO)
        if blocco:
            payload["lex_unified_chat"] = {"engine": "Soggetti e Parti IUSENTRA", "renderer_blocks": [blocco]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("clienti.leggi", "clienti.scrivi")):
        return risposta("Il profilo attivo non consente di creare soggetti.")
    studio = session.get("tenant_slug")
    try:
        if conferma:
            percorso = percorso_conferma(_AMBITO, conferma[1].casefold())
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta["utente"] != str(utente.id) or proposta["studio"] != studio
                    or time.time() - proposta["creato"] > TTL):
                return risposta("La conferma non è più valida. Riapri la proposta.")
            percorso.unlink()
            campi = proposta["campi"]
        else:
            campi = campi_soggetto_da_testo(comando[1] or "")
    except FileNotFoundError:
        return risposta("La conferma non è più valida. Riapri la proposta.")
    except ValueError:
        return risposta(_FORMATO)

    fascicolo = None
    collegamento = None
    identita_fascicolo = None
    if campi.keys() & {"ruolo", "fascicolo", "nota_collegamento"}:
        if not all(utente.ha_permesso(p) for p in ("fascicoli.leggi", "fascicoli.scrivi")):
            return risposta("Il profilo attivo non consente di collegare soggetti al fascicolo.")
        ruolo = ruolo_soggetto_per_riferimento(campi.get("ruolo", ""))
        if ruolo is None:
            return risposta("Indica il ruolo della nuova parte, ad esempio “Ruolo Testimone”.")
        gestore = get_fascicoli()
        if conferma:
            fascicoli = fascicoli_per_riferimento(gestore, "", proposta["fascicolo"])
        else:
            fascicoli = fascicoli_per_riferimento(gestore, campi.get("fascicolo", ""), fascicolo_id)
        if len(fascicoli) != 1:
            return risposta("Indica un solo fascicolo visibile. Se il RG è condiviso, specifica l’ufficio giudiziario.")
        fascicolo = fascicoli[0]
        identita_fascicolo = [
            fascicolo.id_cliente, fascicolo.titolo, fascicolo.rg_completo, fascicolo.tribunale, fascicolo.codice_ufficio_portale,
        ]
        if conferma:
            identita_attesa = proposta["identita_fascicolo"]
            identita_corrente = identita_fascicolo[:4] if len(identita_attesa) == 4 else identita_fascicolo
            if identita_corrente != identita_attesa:
                return risposta("I dati identificativi del fascicolo sono cambiati. Riapri la proposta.")
        collegamento = (fascicolo.id, ruolo, campi.get("nota_collegamento", ""))

    tipo_val = campi.get("tipo", "Persona giuridica" if campi.get("ragione_sociale") else "Persona fisica")
    try:
        tipo = TipoSoggetto(normalize_text(tipo_val).upper().replace(" ", "_"))
    except ValueError:
        return risposta("Indica un tipo di soggetto supportato dall’anagrafica.")
    nome = campi.get("nome", "")
    cognome = campi.get("cognome", "")
    denominazione = campi.get("ragione_sociale", "")
    if bool(denominazione) == bool(nome or cognome) or ((nome or cognome) and not (nome and cognome)):
        return risposta("Indica nome e cognome oppure la ragione sociale. " + _FORMATO)
    if (tipo in {TipoSoggetto.PERSONA_FISICA, TipoSoggetto.PROFESSIONISTA}) != bool(nome):
        return risposta("I dati identificativi non corrispondono al tipo di soggetto indicato.")
    titolo = denominazione or f"{nome} {cognome}"
    identita = SimpleNamespace(
        id_cliente="", nome=nome, cognome=cognome, ragione_sociale=denominazione,
        codice_fiscale=campi.get("codice_fiscale", ""), partita_iva=campi.get("partita_iva", ""),
    )
    archivio = get_soggetti()
    if (soggetto_coincide_con_cliente(identita, get_clienti().tutti())
            or soggetto_coincide_con_cliente(identita, archivio.tutti())):
        return risposta("Esiste già una scheda anagrafica compatibile con i dati indicati. Verifica il nominativo.")

    if conferma:
        try:
            soggetto = crea_soggetto_da_campi(archivio, tipo, campi, collegamento=collegamento)
        except SoggettoConcurrentUpdate:
            return risposta("L’anagrafica è cambiata. Riapri la proposta.")
        except KeyError:
            return risposta("Il fascicolo non è più disponibile. Riapri la proposta.")
        except ValueError as exc:
            return risposta(str(exc))
        audit = current_app.extensions["core_runtime"]["audit"]
        audit("soggetti.crea", "soggetto", soggetto.id, dettagli=soggetto.nome_completo)
        esito = f"Soggetto «{soggetto.nome_completo}» creato."
        if collegamento:
            audit("soggetti.aggiungi_parte", "fascicolo", fascicolo.id,
                  dettagli=f"{soggetto.nome_completo} -> {ruolo.label}")
            esito = f"Soggetto «{soggetto.nome_completo}» creato e collegato come {ruolo.label}."
        return risposta(esito, {
            "type": "client_card", "title": soggetto.nome_completo,
            "fields": [{"label": "ID soggetto", "value": soggetto.id}],
            "url": f"/soggetti/{quote(str(soggetto.id), safe='')}",
        })

    nonce = secrets.token_hex(12)
    crea_conferma(_AMBITO, nonce, {
        "utente": str(utente.id), "studio": studio, "creato": time.time(), "campi": campi,
        "fascicolo": fascicolo.id if fascicolo else "", "identita_fascicolo": identita_fascicolo,
    })
    campi_fascicolo = [
        {"label": label, "value": valore} for label, valore in (
            ("Fascicolo", fascicolo.titolo), ("ID fascicolo", fascicolo.id),
            ("Registro generale", fascicolo.rg_completo), ("Ufficio giudiziario", fascicolo.tribunale),
            ("Codice ufficio giudiziario", fascicolo.codice_ufficio_portale),
            ("Ruolo nel fascicolo", ruolo.label),
        ) if valore
    ] if fascicolo else []
    return risposta("Verifica i dati prima di creare il soggetto.", {
        "type": "client_card", "title": titolo,
        "fields": [{"label": "Tipo", "value": tipo.value.replace("_", " ").capitalize()}] + [
            {"label": chiave.replace("_", " ").capitalize(), "value": valore}
            for chiave, valore in campi.items() if chiave not in {"tipo", "fascicolo", "ruolo"}
        ] + campi_fascicolo,
        "actions": [{"label": "Conferma creazione soggetto", "kind": "mutation", "requires_confirmation": True,
                     "prompt": f"Conferma creazione soggetto {nonce}"}],
    })
