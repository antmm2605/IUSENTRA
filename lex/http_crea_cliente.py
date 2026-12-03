"""Registrazione confermata di un cliente a partire dai dati della chat."""
from __future__ import annotations

import json
import re
import secrets
import time
from urllib.parse import quote

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .formatting.ui_payloads import direct_answer_payload
from .http_modifica_recapito import _prepara_indirizzo

_AMBITO = "creazione_cliente"
_NUOVO = re.compile(r"(?:crea|registra|aggiungi) (?:un )?(?:nuovo )?cliente(?:\s+(.*))?", re.I | re.S)
_CONFERMA = re.compile(r"conferma creazione cliente ([a-f0-9]{24})", re.I)
_CAMPI = {
    "tipo": "tipo", "nome": "nome", "cognome": "cognome", "ragione sociale": "ragione_sociale",
    "codice fiscale": "codice_fiscale", "partita iva": "partita_iva", "forma giuridica": "forma_giuridica",
    "data nascita": "data_nascita", "luogo nascita": "luogo_nascita", "provincia nascita": "provincia_nascita",
    "sesso": "sesso", "nazionalita": "nazionalita", "rappresentante legale": "rappresentante_legale",
    "codice fiscale rappresentante": "cf_rappresentante", "avvocato referente": "avvocato_referente",
    "provenienza": "provenienza", "note": "note", "telefono": "telefono", "cellulare": "cellulare",
    "email": "email", "pec": "pec", "fax": "fax", "sito web": "sito_web", "tipo documento": "doc_tipo",
    "numero documento": "doc_numero", "documento rilasciato da": "doc_rilasciato_da",
    "data rilascio documento": "doc_data_rilascio", "data scadenza documento": "doc_data_scadenza",
    "residenza": "residenza", "domicilio": "domicilio", "sede legale": "sede_legale",
}
_INDIRIZZI = {"residenza": "", "domicilio": "dom_", "sede_legale": "sl_"}
_FORMATO = "Indica i campi separati da un punto e virgola, ad esempio “Crea cliente Nome Anna” seguito da “Cognome Rossi”."


def campi_cliente_da_testo(testo: str) -> dict[str, str]:
    from pct.template_atti_lex_service import normalize_text

    # Compatibilità con il comando precedente di preparazione del modulo.
    fisica = re.fullmatch(r'nome\s+[«“"]([^»”"]+)[»”"]\s+cognome\s+[«“"]([^»”"]+)[»”"][.!?]?', testo, re.I)
    if fisica:
        return {"nome": fisica[1].strip(), "cognome": fisica[2].strip()}

    dati = {}
    etichette = sorted(_CAMPI, key=len, reverse=True)
    for riga in re.split(r"[;\n]+", testo):
        riga = riga.strip()
        if not riga:
            continue
        etichetta = next((label for label in etichette
                          if normalize_text(riga[:len(label)]) == label and riga[len(label):len(label)+1].isspace()), "")
        chiave = _CAMPI.get(etichetta)
        valore = riga[len(etichetta):].strip().strip('«»“”"')
        if not chiave or not valore or chiave in dati:
            raise ValueError(_FORMATO)
        dati[chiave] = valore
    return dati


def crea_cliente_http_payload(question: str) -> dict | None:
    testo = question.strip()
    comando = _NUOVO.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo.rstrip(".!?"))
    if not (comando or conferma):
        return None

    from flask import current_app, g, session
    from pct.clienti import TipoCliente, TipoDocumento
    from pct.identificativi_fiscali import controllo_codice_fiscale
    from pct.template_atti_lex_service import normalize_text
    from web.helpers import get_clienti
    from web.services.clienti_anagrafica import crea_cliente_da_campi

    def risposta(messaggio: str, blocco: dict | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type=_AMBITO)
        if blocco:
            payload["lex_unified_chat"] = {"engine": "Clienti e Anagrafiche IUSENTRA", "renderer_blocks": [blocco]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("clienti.leggi", "clienti.scrivi")):
        return risposta("Il profilo attivo non consente di creare clienti.")

    studio = session.get("tenant_slug")
    try:
        if conferma:
            percorso = percorso_conferma(_AMBITO, conferma[1].casefold())
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta["utente"] != str(utente.id) or proposta["studio"] != studio
                    or time.time() - proposta["creato"] > TTL):
                return risposta("La conferma non è più valida. Riapri la proposta.")
            percorso.unlink()
            dati = proposta["dati"]
        else:
            dati = campi_cliente_da_testo(comando[1] or "")
    except FileNotFoundError:
        return risposta("La conferma non è più valida. Riapri la proposta.")
    except ValueError:
        return risposta(_FORMATO)

    nome, cognome, ragione_sociale = (dati.get(campo, "") for campo in ("nome", "cognome", "ragione_sociale"))
    tipo_val = dati.get("tipo", "persona giuridica" if ragione_sociale else "persona fisica")
    try:
        tipo = TipoCliente(normalize_text(tipo_val).upper().replace(" ", "_"))
    except ValueError:
        return risposta("Indica il tipo Persona fisica o Persona giuridica.")
    if tipo == TipoCliente.PERSONA_FISICA and (not (nome and cognome) or ragione_sociale):
        return risposta("Per una persona fisica indica nome e cognome. " + _FORMATO)
    if tipo == TipoCliente.PERSONA_GIURIDICA and (not ragione_sociale or nome or cognome):
        return risposta("Per una persona giuridica indica la ragione sociale. " + _FORMATO)
    cf_rappresentante = dati.get("cf_rappresentante", "").upper()
    if cf_rappresentante and not controllo_codice_fiscale(cf_rappresentante):
        return risposta("Il codice fiscale del rappresentante non è valido.")

    form = dict(dati)
    if "doc_tipo" in form:
        try:
            form["doc_tipo"] = TipoDocumento(normalize_text(form["doc_tipo"]).upper().replace(" ", "_")).value
        except ValueError:
            return risposta("Il tipo di documento non corrisponde a un’opzione dell’anagrafica.")
        if not any(dati.get(chiave) for chiave in ("doc_numero", "doc_rilasciato_da", "doc_data_rilascio", "doc_data_scadenza")):
            return risposta("Indica almeno un dato del documento, ad esempio il numero.")
    for indirizzo, prefix in _INDIRIZZI.items():
        if indirizzo in dati:
            campi_indirizzo = _prepara_indirizzo(dati[indirizzo])
            if not campi_indirizzo:
                return risposta("Per l’indirizzo indica via, civico e CAP con comune e provincia, oppure il paese estero.")
            form.update({prefix + chiave: valore for chiave, valore in campi_indirizzo.items()})

    archivio = get_clienti()
    cf = dati.get("codice_fiscale", "").strip().upper()
    piva = dati.get("partita_iva", "").strip()
    titolo = ragione_sociale or f"{cognome} {nome}"
    for cliente in archivio.tutti():
        stessa_identita = (cf and cf == cliente.codice_fiscale.upper()) or (piva and piva == cliente.partita_iva)
        stesso_nome = normalize_text(cliente.nome_completo) == normalize_text(titolo)
        distinguibile = (cf and cliente.codice_fiscale) or (piva and cliente.partita_iva)
        if stessa_identita or (stesso_nome and not distinguibile):
            return risposta("Una scheda cliente corrisponde già ai dati indicati. Verifica gli identificativi.")

    if conferma:
        try:
            cliente = crea_cliente_da_campi(archivio, tipo, form)
        except (ValueError, KeyError) as exc:
            return risposta(str(exc))
        runtime = current_app.extensions["core_runtime"]
        runtime["sync_pubblica"]("crea", "clienti", cliente.id)
        runtime["audit"]("clienti.crea", "cliente", cliente.id, dettagli=cliente.nome_completo)
        return risposta(f"Cliente «{cliente.nome_completo}» aggiunto all’anagrafica.", {
            "type": "client_card", "title": cliente.nome_completo,
            "fields": [{"label": "ID cliente", "value": cliente.id}],
            "url": f"/clienti/{quote(str(cliente.id), safe='')}",
            "actions": [
                {"label": "Leggi la nuova anagrafica", "prompt": f"Mostra la scheda anagrafica del cliente ID {cliente.id}"},
                {"label": "Prepara una procura alle liti", "prompt": f"Genera una procura alle liti per il cliente ID {cliente.id}"},
            ],
        })

    nonce = secrets.token_hex(12)
    crea_conferma(_AMBITO, nonce, {
        "utente": str(utente.id), "studio": studio, "creato": time.time(), "dati": dati,
    })
    return risposta("Verifica i dati prima di registrare il cliente.", {
        "type": "client_card", "title": titolo,
        "fields": [{"label": "Tipo", "value": tipo.value.replace("_", " ").capitalize()}] + [
            {"label": campo.capitalize(), "value": dati[chiave]}
            for campo, chiave in _CAMPI.items() if chiave in dati and chiave != "tipo"
        ],
        "actions": [{"label": "Conferma creazione cliente", "kind": "mutation", "requires_confirmation": True,
                     "prompt": f"Conferma creazione cliente {nonce}"}],
    })
