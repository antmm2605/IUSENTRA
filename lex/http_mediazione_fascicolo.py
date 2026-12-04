"""Consultazione dei procedimenti di mediazione collegati al fascicolo."""
from __future__ import annotations

import json
import re
import secrets
import time
from datetime import datetime
from urllib.parse import quote, urlencode

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload

_RICHIESTA = re.compile(
    r"\s*(?:mostra(?:mi)?|leggi(?:mi)?|elenca(?:mi)?|qual [èe])\s+(?:(?:il|lo|i|la|le)\s+)?"
    r"(?:mediazion[ei]|procediment[oi] di mediazione|stato della mediazione|incontri di mediazione)"
    r'(?:\s+(?:"([^"\r\n]+)"|“([^”\r\n]+)”|«([^»\r\n]+)»))?'
    r"\s+(?:del fascicolo|della pratica)(?:\s+(.+?))?\s*[.!?]?\s*$",
    re.I,
)
_CITAZIONE = r'(?:"[^"\r\n]+"|“[^”\r\n]+”|«[^»\r\n]+»)'
_NUOVA = re.compile(
    rf"\s*(?:prepara|crea|registra|apri)\s+(?:(?:un|una)\s+)?(?:nuov[oa]\s+)?"
    rf"(?:procedimento di mediazione|mediazione)\s+(?:(?:dal titolo|intitolat[oa])\s+)?(?P<titolo>{_CITAZIONE})"
    rf"(?:\s+(?:con\s+)?oggetto\s+(?P<oggetto>{_CITAZIONE}))?"
    r"\s+(?:nel fascicolo|del fascicolo|nella pratica|della pratica)(?:\s+(?P<fascicolo>.+?))?\s*[.!?]?\s*$",
    re.I,
)

_INCONTRO = re.compile(
    r"\s*(?:registra|aggiungi|prepara)\s+(?:un\s+)?incontro(?:\s+di mediazione)?\s+il\s+"
    r"(?P<data>\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4})\s+alle\s+(?P<ora>\d{1,2}:\d{2})"
    rf"(?:\s+luogo\s+(?P<luogo>{_CITAZIONE}))?(?:\s+presenze\s+(?P<presenze>{_CITAZIONE}))?"
    rf"(?:\s+note\s+(?P<note>{_CITAZIONE}))?\s+nella mediazione(?:\s+(?P<procedimento>{_CITAZIONE}))?"
    r"\s+(?:del fascicolo|della pratica)(?:\s+(?P<fascicolo>.+?))?\s*[.!?]?\s*$",
    re.I,
)

_CONFERMA_INCONTRO = re.compile(r"conferma incontro di mediazione ([a-f0-9]{24})", re.I)
_AMBITO_INCONTRO = "incontro_mediazione"

_BOZZA_PDF = re.compile(
    r"\s*(?P<azione>prepara|genera|crea|mostra(?:mi)?|apri|scarica)\s+(?:la\s+)?"
    rf"bozza(?:\s+pdf)?\s+(?:della mediazione|dell['’]istanza di mediazione|di mediazione)(?:\s+(?P<procedimento>{_CITAZIONE}))?"
    r"\s+(?:del fascicolo|della pratica)(?:\s+(?P<fascicolo>.+?))?\s*[.!?]?\s*$",
    re.I,
)

_DOCUMENTI = re.compile(
    r"\s*(?:mostra(?:mi)?|elenca(?:mi)?|apri|trova|scarica)\s+(?:(?:il|i|la|le|gli)\s+)?"
    r"(?P<tipo>documenti(?: collegati| di proroga)?|verbale|verbali|ricevuta(?: di deposito| di pagamento)?"
    r"|allegati|accordo(?: sottoscritto)?|ordinanza|delega|istanza|moduli(?: dell['’]organismo)?)"
    rf"\s+(?:della|di) mediazione(?:\s+(?P<procedimento>{_CITAZIONE}))?"
    r"\s+(?:del fascicolo|della pratica)(?:\s+(?!pagina\s+[1-9]\d{0,4}\s*[.!?]?\s*$)(?P<fascicolo>.+?))?"
    r"(?:\s+pagina (?P<pagina>[1-9]\d{0,4}))?\s*[.!?]?\s*$",
    re.I,
)

_COLLEGA_DOCUMENTO = re.compile(
    rf"\s*(?P<azione>collega|allega|scollega)\s+(?:il documento\s+)?(?P<documento>{_CITAZIONE})"
    r"\s+come\s+(?P<ruolo>allegato|istanza|ricevuta(?: di deposito)?|verbale|accordo(?: sottoscritto)?|ordinanza|delega|prova del pagamento)"
    rf"\s+(?:alla|nella|dalla) mediazione(?:\s+(?P<procedimento>{_CITAZIONE}))?"
    r"\s+(?:del fascicolo|della pratica)(?:\s+(?P<fascicolo>.+?))?\s*[.!?]?\s*$",
    re.I,
)
_CAMPI_COLLEGAMENTO = {
    "allegato": "allegati_documenti", "istanza": "istanza_documento",
    "ricevuta": "ricevuta_documento", "ricevuta di deposito": "ricevuta_documento",
    "verbale": "verbale_documento", "accordo": "accordo_documento", "accordo sottoscritto": "accordo_documento",
    "ordinanza": "ordinanza_documento", "delega": "delega_documento", "prova del pagamento": "pagamento_documento",
}

_DOCUMENTI_COLLEGATI = {
    "istanza_documento": ("istanza", "Istanza"),
    "ricevuta_documento": ("ricevuta", "Ricevuta di deposito"),
    "verbale_documento": ("verbale", "Verbale del procedimento"),
    "accordo_documento": ("accordo", "Accordo"),
    "ordinanza_documento": ("ordinanza", "Ordinanza"),
    "delega_documento": ("delega", "Delega"),
    "pagamento_documento": ("pagamento", "Ricevuta di pagamento"),
    "modulo_ufficiale_documento": ("modulo", "Modulo ufficiale"),
    "bozza_documento": ("bozza", "Bozza PDF"),
    "modulo_compilato_documento": ("modulo", "Modulo compilato"),
}


def _documenti_procedimento(procedimento: dict, tipo: str) -> dict[str, list[str]]:
    gruppi = {
        "verbale": "verbale", "verbali": "verbale", "ricevuta": "ricevuta", "ricevuta di deposito": "ricevuta",
        "allegati": "allegato", "accordo": "accordo", "accordo sottoscritto": "accordo",
        "ordinanza": "ordinanza", "delega": "delega", "istanza": "istanza",
        "ricevuta di pagamento": "pagamento", "documenti di proroga": "proroga",
        "moduli": "modulo", "moduli dell organismo": "modulo",
    }
    filtro = gruppi.get(tipo)
    documenti: dict[str, list[str]] = {}

    def aggiungi(identificativo: str | None, gruppo: str, etichetta: str) -> None:
        if identificativo and (filtro is None or gruppo == filtro):
            etichette = documenti.setdefault(identificativo, [])
            if etichetta not in etichette:
                etichette.append(etichetta)

    for campo, (gruppo, etichetta) in _DOCUMENTI_COLLEGATI.items():
        aggiungi(procedimento.get(campo), gruppo, etichetta)
    for numero, incontro in enumerate(procedimento.get("incontri", []), 1):
        aggiungi(incontro.get("verbale_documento"), "verbale", f"Verbale incontro {numero}")
    for identificativo in procedimento.get("allegati_documenti", []):
        aggiungi(identificativo, "allegato", "Allegato")
    for proroga in procedimento.get("proroghe", []):
        aggiungi(proroga.get("documento"), "proroga", "Accordo di proroga")
        aggiungi(proroga.get("comunicazione_giudice_documento"), "proroga", "Comunicazione al giudice della proroga")
    for modulo in procedimento.get("moduli_organismo", []):
        aggiungi(modulo.get("documento"), "modulo", "Modulo acquisito")
        for copia in modulo.get("copie_compilate", []):
            aggiungi(copia, "modulo", "Copia compilata")
    return documenti

_STORICO = re.compile(
    r"\s*(?:mostra(?:mi)?|leggi(?:mi)?|elenca(?:mi)?)\s+(?:(?:lo|il)\s+)?"
    rf"(?:storico(?: delle modifiche)?|registro delle modifiche|audit)\s+della mediazione(?:\s+(?P<procedimento>{_CITAZIONE}))?"
    r"\s+(?:del fascicolo|della pratica)(?:\s+(?P<fascicolo>.+?))?\s*[.!?]?\s*$",
    re.I,
)

_PARTI = re.compile(
    r"\s*(?:mostra(?:mi)?|leggi(?:mi)?|elenca(?:mi)?|chi sono|quali sono)\s+(?:(?:le|gli|i)\s+)?"
    rf"(?P<tipo>parti(?: e difensori)?|istanti|invitati|invitate|aderenti|difensori)\s+della mediazione"
    rf"(?:\s+(?P<procedimento>{_CITAZIONE}))?\s+(?:del fascicolo|della pratica)"
    r"(?:\s+(?P<fascicolo>.+?))?\s*[.!?]?\s*$",
    re.I,
)
_RUOLI_PARTI = {"istante": "Istante", "invitata": "Invitata", "aderente": "Aderente"}
_FILTRI_PARTI = {"istanti": "istante", "invitati": "invitata", "invitate": "invitata", "aderenti": "aderente"}

_AGGIUNGI_PARTE = re.compile(
    rf"\s*aggiungi\s+(?P<origine>la parte|il soggetto|il cliente)\s+(?P<nominativo>{_CITAZIONE})"
    rf"\s+come\s+(?P<ruolo>istante|invitata|invitato|aderente)(?:\s+con difensore\s+(?P<difensore>{_CITAZIONE}))?"
    rf"\s+(?:alla|nella) mediazione(?:\s+(?P<procedimento>{_CITAZIONE}))?"
    r"\s+(?:del fascicolo|della pratica)(?:\s+(?P<fascicolo>.+?))?\s*[.!?]?\s*$",
    re.I,
)

_RIMUOVI_PARTE = re.compile(
    rf"\s*(?:rimuovi|scollega)\s+(?:la parte\s+)?(?P<nominativo>{_CITAZIONE})"
    r"(?:\s+come\s+(?P<ruolo>istante|invitata|invitato|aderente))?"
    rf"\s+dalla mediazione(?:\s+(?P<procedimento>{_CITAZIONE}))?"
    r"\s+(?:del fascicolo|della pratica)(?:\s+(?P<fascicolo>.+?))?\s*[.!?]?\s*$",
    re.I,
)

_CALENDARIO = re.compile(
    r"\s*(?:mostra(?:mi)?|leggi(?:mi)?|elenca(?:mi)?|quali sono)\s+(?:(?:il|le|i)\s+)?"
    rf"(?P<tipo>calendario|date|scadenze|termini|proroghe)\s+della mediazione(?:\s+(?P<procedimento>{_CITAZIONE}))?"
    r"\s+(?:del fascicolo|della pratica)(?:\s+(?P<fascicolo>.+?))?\s*[.!?]?\s*$",
    re.I,
)

_DATA_MEDIAZIONE = r"\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4}"
_PROROGA = re.compile(
    r"\s*(?:aggiungi|registra|prepara)\s+(?:una\s+)?proroga\s+"
    rf"con accordo del\s+(?P<accordo>{_DATA_MEDIAZIONE})\s+(?:e\s+)?(?:nuova\s+)?scadenza(?:\s+al)?\s+(?P<scadenza>{_DATA_MEDIAZIONE})"
    rf"\s+documento\s+(?P<documento>{_CITAZIONE})(?:\s+comunicazione al giudice\s+(?P<comunicazione>{_CITAZIONE}))?"
    rf"\s+(?:nella|alla) mediazione(?:\s+(?P<procedimento>{_CITAZIONE}))?"
    r"\s+(?:del fascicolo|della pratica)(?:\s+(?P<fascicolo>.+?))?\s*[.!?]?\s*$",
    re.I,
)

_ESITO = re.compile(
    r"\s*(?:registra|prepara)\s+(?:la\s+)?conclusione\s+(?P<esito>con accordo|senza accordo)\s+"
    rf"il\s+(?P<data>{_DATA_MEDIAZIONE})\s+verbale\s+(?P<verbale>{_CITAZIONE})"
    rf"(?:\s+accordo\s+(?P<accordo>{_CITAZIONE}))?(?:\s+note\s+(?P<note>{_CITAZIONE}))?"
    rf"\s+(?:nella|della) mediazione(?:\s+(?P<procedimento>{_CITAZIONE}))?"
    r"\s+(?:del fascicolo|della pratica)(?:\s+(?P<fascicolo>.+?))?\s*[.!?]?\s*$",
    re.I,
)

_DEPOSITO = re.compile(
    r"\s*(?:registra|aggiorna|prepara)\s+(?:il\s+)?deposito(?:\s+effettivo)?\s+"
    rf"del\s+(?P<data>{_DATA_MEDIAZIONE})\s+istanza\s+(?P<istanza>{_CITAZIONE})\s+ricevuta\s+(?P<ricevuta>{_CITAZIONE})"
    rf"(?:\s+protocollo\s+(?P<protocollo>{_CITAZIONE}))?(?:\s+mediatore\s+(?P<mediatore>{_CITAZIONE}))?"
    rf"\s+(?:nella|della) mediazione(?:\s+(?P<procedimento>{_CITAZIONE}))?"
    r"\s+(?:del fascicolo|della pratica)(?:\s+(?P<fascicolo>.+?))?\s*[.!?]?\s*$",
    re.I,
)

_VERIFICHE = re.compile(
    r"\s*(?P<azione>cosa manca|mostra(?:mi)?|leggi(?:mi)?|elenca(?:mi)?|quali sono)\s+"
    r"(?:(?:le\s+)?(?P<tipo>verifiche(?: mancanti| da completare)?|controlli(?: mancanti| da completare)?|checklist)\s+)?"
    rf"(?:per la|della) mediazione(?:\s+(?P<procedimento>{_CITAZIONE}))?"
    r"\s+(?:del fascicolo|della pratica)(?:\s+(?P<fascicolo>.+?))?\s*[.!?]?\s*$",
    re.I,
)
_ETICHETTE_VERIFICHE = {
    "organismo": "Organismo e sede", "oggetto": "Oggetto e ragioni", "parti": "Parti",
    "valore": "Valore", "competenza": "Competenza", "informativa": "Informativa dell’avvocato",
    "riservatezza": "Riservatezza", "modulo": "Modulo dell’organismo",
    "assistenza": "Assistenza", "ordinanza": "Ordinanza",
}

_AMBITO_MODIFICA = "modifica_mediazione"
_ESITI_MODIFICA = {
    "nuovo procedimento": "Procedimento di mediazione salvato in bozza.",
    "deposito": "Deposito di mediazione registrato.",
    "esito": "Esito di mediazione registrato.",
    "proroga": "Proroga di mediazione registrata.",
    "collegamento documento": "Documento di mediazione collegato.",
    "scollegamento documento": "Documento di mediazione scollegato. Il file resta nel fascicolo.",
    "aggiunta parte": "Parte aggiunta alla mediazione.",
    "rimozione parte": "Parte rimossa dalla mediazione.",
}
_CONFERMA_MODIFICA = re.compile(
    r"conferma (?P<azione>" + "|".join(map(re.escape, _ESITI_MODIFICA)) + r") di mediazione (?P<nonce>[a-f0-9]{24})", re.I,
)

_STATI = {
    "bozza": "In preparazione", "pronta": "Pronta per il deposito", "depositata": "Depositata",
    "in_corso": "In corso", "accordo": "Conclusa con accordo",
    "mancato_accordo": "Conclusa senza accordo", "ritirata": "Ritirata",
}


def mediazione_fascicolo_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    nuova = _NUOVA.fullmatch(question)
    incontro = _INCONTRO.fullmatch(question)
    conferma_incontro = _CONFERMA_INCONTRO.fullmatch(question.strip().rstrip(".?!"))
    conferma_modifica = _CONFERMA_MODIFICA.fullmatch(question.strip().rstrip(".?!"))
    bozza_pdf = _BOZZA_PDF.fullmatch(question)
    documenti = _DOCUMENTI.fullmatch(question)
    collega_documento = _COLLEGA_DOCUMENTO.fullmatch(question)
    storico = _STORICO.fullmatch(question)
    parti = _PARTI.fullmatch(question)
    aggiungi_parte = _AGGIUNGI_PARTE.fullmatch(question)
    rimuovi_parte = _RIMUOVI_PARTE.fullmatch(question)
    date_mediazione = _CALENDARIO.fullmatch(question)
    proroga = _PROROGA.fullmatch(question)
    esito = _ESITO.fullmatch(question)
    deposito = _DEPOSITO.fullmatch(question)
    verifiche = _VERIFICHE.fullmatch(question)
    if verifiche and not verifiche["tipo"] and verifiche["azione"].casefold() != "cosa manca":
        verifiche = None
    match = nuova or incontro or bozza_pdf or documenti or collega_documento or storico or parti or aggiungi_parte or rimuovi_parte or date_mediazione or proroga or esito or deposito or verifiche or _RICHIESTA.fullmatch(question)
    if not (match or conferma_incontro or conferma_modifica):
        return None

    from flask import current_app, g, session
    from pct.mediazione_procedimenti import MediazioneProcedimentiRepository
    from pct.template_atti_lex_service import normalize_text
    from web.helpers import get_fascicoli
    from web.services.permessi_route import utente_ha_permesso
    from web.services.react_fascicoli_bridge import _italian_dates_in_text

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="mediazione_fascicolo")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Mediazione IUSENTRA", "renderer_blocks": blocchi}
        return payload

    if not utente_ha_permesso("fascicoli.leggi"):
        return risposta("Il profilo attivo non consente di consultare le mediazioni del fascicolo.")
    genera_pdf = bozza_pdf and bozza_pdf["azione"].casefold() in {"prepara", "genera", "crea"}
    modifica = nuova or incontro or conferma_incontro or conferma_modifica or genera_pdf or collega_documento or aggiungi_parte or rimuovi_parte or proroga or esito or deposito
    if modifica and not utente_ha_permesso("fascicoli.scrivi"):
        return risposta("Il profilo attivo non consente di modificare la mediazione nel fascicolo.")
    utente_id = str(getattr(g.get("utente_corrente"), "id", "") or "")
    contesto = [utente_id, session.get("tenant_slug")] if utente_id else None
    if conferma_modifica:
        percorso = percorso_conferma(_AMBITO_MODIFICA, conferma_modifica["nonce"].casefold())
        try:
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if not contesto or proposta["contesto"] != contesto or time.time() - proposta["creato"] > TTL:
                return risposta("La conferma non è più valida. Riapri il procedimento di mediazione.")
            if proposta["azione"] != conferma_modifica["azione"].casefold():
                return risposta("La conferma non corrisponde all’azione proposta.")
            percorso.unlink()
        except FileNotFoundError:
            return risposta("La conferma non è più valida. Riapri il procedimento di mediazione.")
        nativa = current_app.view_functions["fascicolo_mediazioni"](proposta["fascicolo"], aggiornamento_lex=proposta)
        esito_nativo = current_app.make_response(nativa).get_json() or {}
        if not esito_nativo.get("ok"):
            return risposta(esito_nativo.get("message") or "La mediazione non è stata aggiornata.")
        fid = quote(str(proposta["fascicolo"]), safe="")
        identificativo = esito_nativo.get("procedimento_salvato") or proposta["id"]
        parametri = urlencode({"fascicolo": proposta["fascicolo"], "procedimento": identificativo})
        return risposta(_ESITI_MODIFICA[proposta["azione"]], [{
            "type": "actions", "items": [{"label": "Apri procedimento di mediazione", "href": f"/fascicoli/{fid}#mediazione?{parametri}"}],
        }])

    if conferma_incontro:
        percorso = percorso_conferma(_AMBITO_INCONTRO, conferma_incontro[1].casefold())
        try:
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if not contesto or proposta["contesto"] != contesto or time.time() - proposta["creato"] > TTL:
                return risposta("La conferma non è più valida. Riapri il procedimento di mediazione.")
            percorso.unlink()
        except FileNotFoundError:
            return risposta("La conferma non è più valida. Riapri il procedimento di mediazione.")
        nativa = current_app.view_functions["fascicolo_mediazioni"](proposta["fascicolo"], aggiunta_incontro=proposta)
        esito_nativo = current_app.make_response(nativa).get_json() or {}
        if not esito_nativo.get("ok"):
            return risposta(esito_nativo.get("message") or "L’incontro non è stato registrato.")
        fid = quote(str(proposta["fascicolo"]), safe="")
        parametri = urlencode({"fascicolo": proposta["fascicolo"], "procedimento": proposta["id"]})
        return risposta("Incontro di mediazione registrato.", [{
            "type": "actions", "items": [{"label": "Apri procedimento di mediazione", "href": f"/fascicoli/{fid}#mediazione?{parametri}"}],
        }])

    if nuova:
        riferimento = nuova["fascicolo"]
        titolo = nuova["titolo"][1:-1].strip()
        oggetto = (nuova["oggetto"] or "")[1:-1].strip()
        if not titolo or len(titolo) > 250 or len(oggetto) > 500:
            return risposta("Indica un titolo fino a 250 caratteri e, se presente, un oggetto fino a 500 caratteri.")
    elif consultazione := bozza_pdf or documenti or collega_documento or storico or parti or aggiungi_parte or rimuovi_parte or date_mediazione or proroga or esito or deposito or verifiche:
        riferimento = consultazione["fascicolo"]
        nome = normalize_text((consultazione["procedimento"] or "")[1:-1])
    elif incontro:
        riferimento = incontro["fascicolo"]
        nome = normalize_text((incontro["procedimento"] or "")[1:-1])
        try:
            formato = "%d/%m/%Y %H:%M" if "/" in incontro["data"] else "%Y-%m-%d %H:%M"
            quando = datetime.strptime(f'{incontro["data"]} {incontro["ora"]}', formato)
        except ValueError:
            return risposta("Indica una data e un orario validi per l’incontro.")
        incontro_bozza = {"data_ora": quando.isoformat(timespec="minutes")}
        incontro_bozza.update({chiave: (incontro[chiave] or "")[1:-1].strip() for chiave in ("luogo", "presenze", "note")})
        if any(len(incontro_bozza[chiave]) > 300 for chiave in ("luogo", "presenze", "note")):
            return risposta("Usa al massimo 300 caratteri per luogo, presenze e note dell’incontro.")
    else:
        *nomi, riferimento = match.groups()
        nome = normalize_text(next((voce for voce in nomi if voce is not None), ""))
    try:
        gestore = get_fascicoli()
        pratiche = fascicoli_per_riferimento(gestore, (riferimento or "").strip(' “„”«»"'), fascicolo_id)
        if len(pratiche) != 1:
            return risposta("Indica un solo fascicolo visibile. Per un RG condiviso, specifica anno e ufficio giudiziario.")
        fascicolo = pratiche[0]
        if not nuova:
            repository = MediazioneProcedimentiRepository(gestore._studio_db)
            procedimenti = repository.lista(fascicolo.id)
    except Exception:
        current_app.logger.exception("Lettura Lex dei procedimenti di mediazione non riuscita")
        return risposta("Il registro delle mediazioni non è leggibile in questa richiesta.")

    fid = quote(str(fascicolo.id), safe="")

    def azioni_aggiornamento(azione, procedimento, dati, documenti, label, href, *, anagrafica=None):
        from web.services.mediazione_fascicolo import riferimenti_documentali

        azioni = [{"label": label, "href": href}]
        if contesto:
            nonce = secrets.token_hex(12)
            crea_conferma(_AMBITO_MODIFICA, nonce, {
                "contesto": contesto, "creato": time.time(), "fascicolo": fascicolo.id, "id": procedimento["id"],
                "versione": procedimento["versione"], "azione": azione, "dati": dati,
                "documenti": riferimenti_documentali(fascicolo, documenti),
                "anagrafica": anagrafica,
            })
            azioni.append({
                "label": f"Conferma {azione}", "kind": "mutation", "requires_confirmation": True,
                "prompt": f"Conferma {azione} di mediazione {nonce}",
            })
        return azioni

    if nuova:
        parametri = urlencode({"fascicolo": fascicolo.id, "nuova": "1", "titolo": titolo, "oggetto": oggetto})
        return risposta("Verifica i dati e conferma per salvare il procedimento in bozza.", [{
            "type": "client_card", "title": titolo, "subtitle": fascicolo.titolo,
            "fields": [{"label": "Oggetto", "value": oggetto}] if oggetto else [],
            "actions": azioni_aggiornamento(
                "nuovo procedimento", {"id": "", "versione": 0}, {"titolo": titolo, "oggetto": oggetto}, (),
                "Apri Nuova mediazione", f"/fascicoli/{fid}#mediazione?{parametri}",
            ),
        }])

    if nome:
        procedimenti = [
            voce for voce in procedimenti if nome in {
                normalize_text(voce.get("titolo")), normalize_text(voce.get("protocollo")), normalize_text(voce["id"]),
            }
        ]
    if not procedimenti:
        return risposta("Non risultano procedimenti di mediazione corrispondenti nel fascicolo.", [{
            "type": "actions", "title": "Fonte", "items": [
                {"label": "Apri Mediazione", "href": f"/fascicoli/{fid}#mediazione"},
            ],
        }])

    if verifiche:
        from pct.mediazione_procedimenti import verifica

        if len(procedimenti) != 1:
            return risposta("Più procedimenti corrispondono. Indica il titolo, il protocollo o l’ID della mediazione tra virgolette.")
        procedimento = procedimenti[0]
        controlli = verifica(procedimento)
        mancanti = sum(not controllo["ok"] for controllo in controlli)
        solo_mancanti = verifiche["azione"].casefold() == "cosa manca" or (
            (verifiche["tipo"] or "").casefold().endswith(("mancanti", "da completare"))
        )
        campi = [{
            "label": _ETICHETTE_VERIFICHE.get(controllo["id"], controllo["id"]),
            "value": "Completata" if controllo["ok"] else controllo["messaggio"],
        } for controllo in controlli if not solo_mancanti or not controllo["ok"]]
        parametri = urlencode({"fascicolo": fascicolo.id, "procedimento": procedimento["id"]})
        titolo = procedimento.get("titolo") or "Mediazione"
        testo = (
            f"«{titolo}». Verifiche da completare sui dati salvati: {mancanti} su {len(controlli)}."
            if mancanti else f"Per «{titolo}» tutte le verifiche del gestionale sui dati salvati risultano completate."
        )
        return risposta(testo, [{
            "type": "client_card", "title": titolo, "fields": campi,
            "actions": [{"label": "Apri verifiche della mediazione", "href": f"/fascicoli/{fid}#mediazione?{parametri}"}],
        }])

    if deposito:
        from pct.mediazione_procedimenti import normalizza

        if len(procedimenti) != 1:
            return risposta("Più procedimenti corrispondono. Indica il titolo, il protocollo o l’ID della mediazione tra virgolette.")
        procedimento = procedimenti[0]
        valore = deposito["data"]
        try:
            data_deposito = datetime.strptime(valore, "%d/%m/%Y" if "/" in valore else "%Y-%m-%d").date().isoformat()
        except ValueError:
            return risposta("Indica una data valida per il deposito già effettuato.")
        stato = procedimento.get("stato", "bozza")
        proposta_deposito = {"stato": "depositata" if stato in {"bozza", "pronta"} else stato,
                            "data_deposito": data_deposito}
        for campo, parametro, etichetta in (
            ("istanza_documento", "istanza", "l’istanza"), ("ricevuta_documento", "ricevuta", "la ricevuta"),
        ):
            riferimento_doc = normalize_text(deposito[parametro][1:-1])
            candidati = [
                doc for doc in fascicolo.documenti
                if not getattr(doc, "eliminato_il", "")
                and riferimento_doc in {normalize_text(doc.nome), normalize_text(doc.id)}
            ]
            if len(candidati) != 1:
                return risposta(f"Indica un solo documento del fascicolo per {etichetta}.")
            proposta_deposito[campo] = str(candidati[0].id)
        for campo, limite in (("protocollo", 150), ("mediatore", 300)):
            if deposito[campo]:
                testo = deposito[campo][1:-1].strip()
                if len(testo) > limite:
                    return risposta(f"Usa al massimo {limite} caratteri per {campo}.")
                proposta_deposito[campo] = testo
        if all(procedimento.get(chiave) == valore for chiave, valore in proposta_deposito.items()):
            return risposta("Il deposito con questi dati risulta già registrato nel procedimento.")
        try:
            normalizza({**procedimento, **proposta_deposito}, {str(doc.id) for doc in fascicolo.documenti})
        except (ValueError, KeyError) as exc:
            return risposta(f"Il gestionale segnala: {exc}")
        parametri = urlencode({"fascicolo": fascicolo.id, "procedimento": procedimento["id"],
                               "versione": procedimento["versione"], "deposito": "1", **proposta_deposito})
        return risposta("Verifica data, istanza e ricevuta del deposito già effettuato, poi conferma la registrazione.", [{
            "type": "client_card", "title": procedimento.get("titolo") or "Procedimento di mediazione",
            "fields": [{"label": "Deposito effettuato il", "value": _italian_dates_in_text(data_deposito)}],
            "actions": azioni_aggiornamento(
                "deposito", procedimento, proposta_deposito, (proposta_deposito.get("istanza_documento"), proposta_deposito.get("ricevuta_documento")),
                "Apri Registrazione deposito di mediazione", f"/fascicoli/{fid}#mediazione?{parametri}",
            ),
        }])

    if esito:
        from pct.mediazione_procedimenti import normalizza

        if len(procedimenti) != 1:
            return risposta("Più procedimenti corrispondono. Indica il titolo, il protocollo o l’ID della mediazione tra virgolette.")
        procedimento = procedimenti[0]
        stato = "accordo" if esito["esito"].casefold() == "con accordo" else "mancato_accordo"
        if stato == "accordo" and not esito["accordo"]:
            return risposta("Indica anche il documento dell’accordo sottoscritto presente nel fascicolo.")
        if stato == "mancato_accordo" and esito["accordo"]:
            return risposta("Per un esito senza accordo indica il verbale conclusivo.")
        valore = esito["data"]
        try:
            chiusura = datetime.strptime(valore, "%d/%m/%Y" if "/" in valore else "%Y-%m-%d").date().isoformat()
        except ValueError:
            return risposta("Indica una data di conclusione valida.")
        proposta_esito = {"stato": stato, "data_chiusura": chiusura, "accordo_documento": ""}
        if esito["note"]:
            note = esito["note"][1:-1].strip()
            if len(note) > 500:
                return risposta("Usa al massimo 500 caratteri per le note dell’esito.")
            proposta_esito["esito_note"] = note
        for campo, parametro, etichetta in (
            ("verbale_documento", "verbale", "il verbale conclusivo"),
            ("accordo_documento", "accordo", "l’accordo sottoscritto"),
        ):
            if not esito[parametro]:
                continue
            riferimento_doc = normalize_text(esito[parametro][1:-1])
            candidati = [
                doc for doc in fascicolo.documenti
                if not getattr(doc, "eliminato_il", "")
                and riferimento_doc in {normalize_text(doc.nome), normalize_text(doc.id)}
            ]
            if len(candidati) != 1:
                return risposta(f"Indica un solo documento del fascicolo per {etichetta}.")
            proposta_esito[campo] = str(candidati[0].id)
        try:
            normalizza({**procedimento, **proposta_esito}, {str(doc.id) for doc in fascicolo.documenti})
        except (ValueError, KeyError) as exc:
            return risposta(f"Il gestionale segnala: {exc}")
        parametri = urlencode({"fascicolo": fascicolo.id, "procedimento": procedimento["id"],
                               "versione": procedimento["versione"], "esito": "1", **proposta_esito})
        return risposta("Verifica l’esito e i documenti e poi conferma la registrazione.", [{
            "type": "client_card", "title": procedimento.get("titolo") or "Procedimento di mediazione",
            "fields": [
                {"label": "Esito proposto", "value": _STATI[stato]},
                {"label": "Data di conclusione", "value": _italian_dates_in_text(chiusura)},
            ],
            "actions": azioni_aggiornamento(
                "esito", procedimento, proposta_esito, (proposta_esito.get("verbale_documento"), proposta_esito.get("accordo_documento")),
                "Apri Registrazione esito della mediazione", f"/fascicoli/{fid}#mediazione?{parametri}",
            ),
        }])

    if proroga:
        from pct.mediazione_procedimenti import normalizza

        if len(procedimenti) != 1:
            return risposta("Più procedimenti corrispondono. Indica il titolo, il protocollo o l’ID della mediazione tra virgolette.")
        procedimento = procedimenti[0]
        proposta = {}
        try:
            for chiave, parametro in (("data_accordo", "accordo"), ("scadenza", "scadenza")):
                valore = proroga[parametro]
                formato = "%d/%m/%Y" if "/" in valore else "%Y-%m-%d"
                proposta[chiave] = datetime.strptime(valore, formato).date().isoformat()
        except ValueError:
            return risposta("Indica date valide per l’accordo e la nuova scadenza.")
        for chiave, parametro, etichetta in (
            ("documento", "documento", "l’accordo di proroga"),
            ("comunicazione_giudice_documento", "comunicazione", "la comunicazione al giudice"),
        ):
            if not proroga[parametro]:
                continue
            riferimento_documento = normalize_text(proroga[parametro][1:-1])
            candidati = [
                doc for doc in fascicolo.documenti
                if not getattr(doc, "eliminato_il", "")
                and riferimento_documento in {normalize_text(doc.nome), normalize_text(doc.id)}
            ]
            if len(candidati) != 1:
                return risposta(f"Indica un solo documento del fascicolo per {etichetta}.")
            proposta[chiave] = str(candidati[0].id)
        precedenti = procedimento.get("proroghe", [])
        if any(all(voce.get(chiave) == valore for chiave, valore in proposta.items()) for voce in precedenti):
            return risposta("Questa proroga risulta già registrata nel procedimento.")
        try:
            normalizza({**procedimento, "proroghe": [*precedenti, proposta]}, {str(doc.id) for doc in fascicolo.documenti})
        except (ValueError, KeyError) as exc:
            return risposta(f"Il gestionale segnala: {exc}")
        parametri = urlencode({"fascicolo": fascicolo.id, "procedimento": procedimento["id"],
                               "versione": procedimento["versione"], "proroga": "1", **proposta})
        return risposta("Verifica l’accordo e le date prima di confermare la registrazione.", [{
            "type": "client_card", "title": procedimento.get("titolo") or "Procedimento di mediazione",
            "fields": [
                {"label": "Data dell’accordo", "value": _italian_dates_in_text(proposta["data_accordo"])},
                {"label": "Nuova scadenza", "value": _italian_dates_in_text(proposta["scadenza"])},
            ],
            "actions": azioni_aggiornamento(
                "proroga", procedimento, {"proroghe": [*precedenti, proposta]},
                (proposta.get("documento"), proposta.get("comunicazione_giudice_documento")),
                "Apri Aggiungi proroga di mediazione", f"/fascicoli/{fid}#mediazione?{parametri}",
            ),
        }])

    if date_mediazione:
        from pct.mediazione_procedimenti import calendario

        if len(procedimenti) != 1:
            return risposta("Più procedimenti corrispondono. Indica il titolo, il protocollo o l’ID della mediazione tra virgolette.")
        procedimento = procedimenti[0]
        solo_proroghe = date_mediazione["tipo"].casefold() == "proroghe"
        dati_date = calendario(procedimento)
        campi = []
        if not solo_proroghe:
            campi = [
                {"label": label, "value": _italian_dates_in_text(valore)}
                for label, valore in (
                    ("Deposito registrato", procedimento.get("data_deposito")),
                    ("Ordinanza registrata", procedimento.get("data_ordinanza")),
                    ("Decorrenza nel gestionale", dati_date.get("decorrenza")),
                    ("Scadenza nel gestionale", dati_date.get("scadenza")),
                    ("Primo incontro da", dati_date.get("primo_incontro_da")),
                    ("Primo incontro entro", dati_date.get("primo_incontro_entro")),
                    ("Chiusura registrata", procedimento.get("data_chiusura")),
                )
                if valore
            ]
        parametri = urlencode({"fascicolo": fascicolo.id, "procedimento": procedimento["id"]})
        link = [{"label": "Apri procedimento di mediazione", "href": f"/fascicoli/{fid}#mediazione?{parametri}"}]
        id_documenti = {str(documento.id) for documento in fascicolo.documenti}
        for numero, proroga in enumerate(procedimento.get("proroghe", []), 1):
            accordo = _italian_dates_in_text(proroga["data_accordo"])
            entro = _italian_dates_in_text(proroga["scadenza"])
            campi.append({"label": f"Proroga {numero}", "value": f"Accordo del {accordo} · nuova scadenza {entro}"})
            for chiave, etichetta in (("documento", "Accordo di proroga"), ("comunicazione_giudice_documento", "Comunicazione al giudice")):
                identificativo = proroga.get(chiave)
                if identificativo in id_documenti:
                    did = quote(identificativo, safe="")
                    link.append({"label": f"{etichetta} {numero}", "href": f"/fascicoli/{fid}/documenti/{did}/visualizza"})
        fonte = {"type": "actions", "title": "Fonti", "items": link}
        if not campi:
            testo = "Non risultano proroghe registrate nel procedimento." if solo_proroghe else "Non risultano date o proroghe per il procedimento."
            return risposta(testo, [fonte])
        titolo = procedimento.get("titolo") or "Mediazione"
        testo = f"Proroghe registrate per «{titolo}»." if solo_proroghe else f"Calendario del gestionale per «{titolo}», sui dati salvati."
        return risposta(testo, [{"type": "client_card", "title": titolo, "fields": campi}, fonte])

    if rimuovi_parte:
        if len(procedimenti) != 1:
            return risposta("Più procedimenti corrispondono. Indica il titolo, il protocollo o l’ID della mediazione tra virgolette.")
        procedimento = procedimenti[0]
        nominativo = normalize_text(rimuovi_parte["nominativo"][1:-1])
        ruolo = (rimuovi_parte["ruolo"] or "").casefold()
        ruolo = "invitata" if ruolo == "invitato" else ruolo
        presenti = procedimento.get("parti", [])
        candidati = [
            (indice, voce) for indice, voce in enumerate(presenti)
            if nominativo in {normalize_text(voce.get("nome")), normalize_text(voce.get("codice_fiscale"))}
            and nominativo and (not ruolo or voce.get("ruolo") == ruolo)
        ]
        if not candidati:
            return risposta("Non risulta una parte corrispondente registrata nel procedimento.")
        if len(candidati) > 1:
            return risposta("Più parti corrispondono. Indica il ruolo oppure il codice fiscale tra virgolette.")
        indice, parte = candidati[0]
        residue = [voce for posizione, voce in enumerate(presenti) if posizione != indice]
        if residue and not any(voce.get("ruolo") == "istante" for voce in residue):
            return risposta("Il procedimento con altre parti richiede almeno una parte istante. Verifica le parti nel modulo.")
        parametri = urlencode({"fascicolo": fascicolo.id, "procedimento": procedimento["id"],
                               "versione": procedimento["versione"], "parte": "1", "rimuovi_indice": indice,
                               "nome": parte["nome"], "ruolo": parte["ruolo"]})
        return risposta("Verifica la parte e il ruolo prima di confermare la rimozione.", [{
            "type": "client_card", "title": parte["nome"], "subtitle": procedimento.get("titolo") or fascicolo.titolo,
            "fields": [{"label": "Ruolo da rimuovere", "value": _RUOLI_PARTI.get(parte["ruolo"], parte["ruolo"])}],
            "actions": azioni_aggiornamento(
                "rimozione parte", procedimento, {"parti": residue}, (),
                "Apri Rimuovi parte dalla mediazione", f"/fascicoli/{fid}#mediazione?{parametri}",
            ),
        }])

    if aggiungi_parte:
        from pct.template_atti_lex_service import clienti_per_riferimento
        from web.helpers import get_clienti, get_soggetti
        from web.services.clienti_visibilita import cliente_visibile, loader_clienti_visibili
        from web.services.mediazione_fascicolo import profilo_parte_mediazione

        if len(procedimenti) != 1:
            return risposta("Più procedimenti corrispondono. Indica il titolo, il protocollo o l’ID della mediazione tra virgolette.")
        procedimento = procedimenti[0]
        ruolo = aggiungi_parte["ruolo"].casefold()
        ruolo = "invitata" if ruolo == "invitato" else ruolo
        nominativo = aggiungi_parte["nominativo"][1:-1].strip()
        parte = {"nome": nominativo, "ruolo": ruolo, "difensore": (aggiungi_parte["difensore"] or "")[1:-1].strip()}
        origine = aggiungi_parte["origine"].casefold()
        anagrafica = None
        if origine != "la parte":
            if origine == "il soggetto":
                if not utente_ha_permesso("clienti.leggi"):
                    return risposta("Il profilo attivo non consente di consultare i soggetti dell’anagrafica.")
                anagrafiche = [
                    voce for voce in get_soggetti().tutti() if not voce.id_cliente or cliente_visibile(voce.id_cliente)
                ]
            else:
                anagrafiche = loader_clienti_visibili(get_clienti)().tutti(stato=None)
            candidati = clienti_per_riferimento(list(anagrafiche), normalize_text(nominativo))
            if len(candidati) != 1:
                return risposta("Indica una sola anagrafica visibile tramite nome completo, codice fiscale, partita IVA o ID.")
            dati = candidati[0]
            profilo = profilo_parte_mediazione(dati)
            parte.update(profilo)
            anagrafica = {
                "tipo": "soggetto" if origine == "il soggetto" else "cliente", "id": dati.id, "profilo": profilo,
            }
        if not parte["nome"] or any(len(valore) > 250 for valore in parte.values()):
            return risposta("Indica un nominativo e usa al massimo 250 caratteri per ciascun campo della parte.")
        presenti = procedimento.get("parti", [])
        codice = normalize_text(parte.get("codice_fiscale"))
        nome_parte = normalize_text(parte["nome"])
        for voce in presenti:
            if voce.get("ruolo") != ruolo:
                continue
            codice_presente = normalize_text(voce.get("codice_fiscale"))
            coincide = codice_presente == codice if codice and codice_presente else normalize_text(voce.get("nome")) == nome_parte
            if coincide:
                return risposta("La parte è già registrata con questo ruolo nel procedimento.")
        if len(presenti) >= 50:
            return risposta("Il procedimento ha raggiunto il limite di 50 parti registrabili.")
        if ruolo != "istante" and not any(voce.get("ruolo") == "istante" for voce in presenti):
            return risposta("Prima di aggiungere invitati o aderenti, indica almeno una parte istante.")
        parametri = urlencode({"fascicolo": fascicolo.id, "procedimento": procedimento["id"],
                               "versione": procedimento["versione"], "parte": "1", **parte})
        campi = [("Ruolo", _RUOLI_PARTI[ruolo]), *(
            (etichetta, parte.get(chiave)) for etichetta, chiave in (
                ("Identificativo fiscale", "codice_fiscale"), ("Indirizzo", "indirizzo"),
                ("PEC", "pec"), ("Email", "email"), ("Difensore", "difensore"),
            )
        )]
        return risposta("Verifica i dati anagrafici e il ruolo prima di confermare.", [{
            "type": "client_card", "title": parte["nome"], "subtitle": procedimento.get("titolo") or fascicolo.titolo,
            "fields": [{"label": label, "value": valore} for label, valore in campi if valore],
            "actions": azioni_aggiornamento(
                "aggiunta parte", procedimento, {"parti": [*presenti, parte]}, (),
                "Apri Aggiungi parte alla mediazione", f"/fascicoli/{fid}#mediazione?{parametri}", anagrafica=anagrafica,
            ),
        }])

    if parti:
        if len(procedimenti) != 1:
            return risposta("Più procedimenti corrispondono. Indica il titolo, il protocollo o l’ID della mediazione tra virgolette.")
        procedimento = procedimenti[0]
        tipo = normalize_text(parti["tipo"])
        filtro_ruolo = _FILTRI_PARTI.get(tipo)
        blocchi_parti = []
        for persona in procedimento.get("parti", []):
            ruolo = persona.get("ruolo", "")
            if filtro_ruolo and ruolo != filtro_ruolo:
                continue
            if tipo == "difensori" and not persona.get("difensore"):
                continue
            dettagli = (("Difensore", "difensore"),) if tipo == "difensori" else (
                ("Difensore", "difensore"), ("Rappresentante / delegato", "rappresentante"),
                ("Codice fiscale / P. IVA", "codice_fiscale"), ("PEC", "pec"),
                ("Email", "email"), ("Indirizzo", "indirizzo"),
            )
            campi = [{"label": label, "value": persona[chiave]} for label, chiave in dettagli if persona.get(chiave)]
            blocchi_parti.append({
                "type": "client_card", "title": persona.get("nome") or "Parte", "subtitle": _RUOLI_PARTI.get(ruolo, ruolo),
                "fields": campi,
            })
        parametri = urlencode({"fascicolo": fascicolo.id, "procedimento": procedimento["id"]})
        fonte = {"type": "actions", "title": "Fonte", "items": [
            {"label": "Apri procedimento di mediazione", "href": f"/fascicoli/{fid}#mediazione?{parametri}"},
        ]}
        if not blocchi_parti:
            return risposta("Non risultano parti o difensori corrispondenti nel procedimento.", [fonte])
        titolo = procedimento.get("titolo") or "Mediazione"
        return risposta(f"Parti e difensori registrati in «{titolo}».", [*blocchi_parti, fonte])

    if storico:
        if len(procedimenti) != 1:
            return risposta("Più procedimenti corrispondono. Indica il titolo, il protocollo o l’ID della mediazione tra virgolette.")
        procedimento = procedimenti[0]
        try:
            eventi = repository.audit(fascicolo.id, procedimento_id=procedimento["id"])
        except Exception:
            current_app.logger.exception("Lettura Lex dello storico delle mediazioni non riuscita")
            return risposta("Lo storico della mediazione non è leggibile in questa richiesta.")
        parametri = urlencode({"fascicolo": fascicolo.id, "procedimento": procedimento["id"], "storico": "1"})
        fonte = {"type": "actions", "title": "Fonte", "items": [
            {"label": "Apri lo storico della mediazione", "href": f"/fascicoli/{fid}#mediazione?{parametri}"},
        ]}
        if not eventi:
            return risposta("Non risultano modifiche registrate nel procedimento.", [fonte])
        campi = []
        for evento in eventi:
            data = datetime.fromisoformat(evento["timestamp"]).strftime("%d/%m/%Y %H:%M")
            azione = evento["azione"].replace("_", " ").capitalize()
            attore = f" · Utente {evento['attore']}" if evento.get("attore") else ""
            campi.append({"label": f"Versione {evento['versione']} · {data}", "value": azione + attore})
        titolo = procedimento.get("titolo") or "Mediazione"
        testo = f"Storico di «{titolo}». Modifiche mostrate: {len(eventi)}."
        if len(eventi) == 100:
            testo += " Il registro mostra fino a 100 modifiche recenti."
        return risposta(testo, [{"type": "client_card", "title": titolo, "fields": campi}, fonte])

    if collega_documento:
        from pct.mediazione_procedimenti import normalizza

        if len(procedimenti) != 1:
            return risposta("Più procedimenti corrispondono. Indica il titolo, il protocollo o l’ID della mediazione tra virgolette.")
        procedimento = procedimenti[0]
        nome_documento = normalize_text(collega_documento["documento"][1:-1])
        candidati = [
            documento for documento in fascicolo.documenti
            if not getattr(documento, "eliminato_il", "")
            and nome_documento in {normalize_text(documento.nome), normalize_text(documento.id)}
        ]
        if len(candidati) != 1:
            return risposta("Indica un solo documento del fascicolo tramite nome completo o identificativo.")
        documento = candidati[0]
        did = str(documento.id)
        ruolo = normalize_text(collega_documento["ruolo"])
        campo = _CAMPI_COLLEGAMENTO[ruolo]
        precedente = procedimento.get(campo)
        scollega = collega_documento["azione"].casefold() == "scollega"
        presente = did in (precedente or []) if campo == "allegati_documenti" else precedente == did
        if scollega and not presente:
            return risposta("Il documento non risulta collegato a questo procedimento con il ruolo indicato.")
        if not scollega and presente:
            testo = ("Il documento è già collegato come allegato a questo procedimento."
                     if campo == "allegati_documenti" else "Il documento è già collegato con questo ruolo.")
            return risposta(testo)
        if not scollega and campo != "allegati_documenti" and precedente:
            return risposta("Il ruolo ha già un documento collegato. Verifica il documento esistente nel modulo Mediazione.")
        dati_collegamento = {"fascicolo": fascicolo.id, "procedimento": procedimento["id"],
                             "versione": procedimento["versione"], "documento": did, "campo": campo}
        if scollega:
            dati_collegamento["azione_doc"] = "scollega"
        parametri = urlencode(dati_collegamento)
        if campo == "allegati_documenti":
            allegati = precedente or []
            valore = [voce for voce in allegati if voce != did] if scollega else [*allegati, did]
        else:
            valore = "" if scollega else did
        aggiornamento = {campo: valore}
        try:
            normalizza({**procedimento, **aggiornamento}, {str(doc.id) for doc in fascicolo.documenti})
        except (ValueError, KeyError) as exc:
            return risposta(f"Il gestionale segnala: {exc}")
        if scollega:
            testo = "Verifica la rimozione del collegamento prima di confermare. Il file resta nel fascicolo."
            azione = "scollegamento documento"
            etichetta = "Apri Scollega documento dalla mediazione"
        else:
            testo = "Verifica il documento selezionato prima di confermare il collegamento."
            azione = "collegamento documento"
            etichetta = "Apri Collega documento alla mediazione"
        return risposta(testo, [{
            "type": "client_card", "title": documento.nome, "subtitle": procedimento.get("titolo") or fascicolo.titolo,
            "fields": [{"label": "Collegamento", "value": ruolo.capitalize()}],
            "actions": azioni_aggiornamento(
                azione, procedimento, aggiornamento, (did,), etichetta, f"/fascicoli/{fid}#mediazione?{parametri}",
            ),
        }])

    if documenti:
        if len(procedimenti) != 1:
            return risposta("Più procedimenti corrispondono. Indica il titolo, il protocollo o l’ID della mediazione tra virgolette.")
        procedimento = procedimenti[0]
        per_id = {str(doc.id): doc for doc in fascicolo.documenti}
        tipo_documento = documenti["tipo"]
        riferimenti = [
            (identificativo, etichette) for identificativo, etichette in
            _documenti_procedimento(procedimento, normalize_text(tipo_documento)).items()
            if identificativo in per_id
        ]
        parametri = urlencode({"fascicolo": fascicolo.id, "procedimento": procedimento["id"]})
        azioni = [{"label": "Apri procedimento di mediazione", "href": f"/fascicoli/{fid}#mediazione?{parametri}"}]
        fonte = {"type": "actions", "title": "Fonte", "items": azioni}
        if not riferimenti:
            return risposta("Non risultano documenti collegati corrispondenti nel procedimento.", [fonte])
        pagina = int(documenti["pagina"] or 1)
        per_pagina = 8
        pagine = (len(riferimenti) + per_pagina - 1) // per_pagina
        if pagina > pagine:
            return risposta(f"Ultima pagina dei documenti disponibili {pagine}.", [fonte])
        comando = f"Mostra {tipo_documento} della mediazione «{procedimento['id']}» del fascicolo ID {fascicolo.id}"
        for etichetta, numero in (("Pagina precedente", pagina - 1), ("Pagina successiva", pagina + 1)):
            if 1 <= numero <= pagine:
                azioni.append({"label": etichetta, "prompt": f"{comando} pagina {numero}"})
        offset = (pagina - 1) * per_pagina
        blocchi_documenti = []
        for identificativo, etichette in riferimenti[offset:offset + per_pagina]:
            did = quote(identificativo, safe="")
            base = f"/fascicoli/{fid}/documenti/{did}"
            blocchi_documenti.append({
                "type": "client_card", "title": per_id[identificativo].nome, "subtitle": " · ".join(etichette),
                "actions": [
                    {"label": "Apri documento", "href": f"{base}/visualizza"},
                    {"label": "Scarica documento", "href": f"{base}/scarica"},
                ],
            })
        titolo = procedimento.get("titolo") or "Mediazione"
        testo = f"Documenti collegati a «{titolo}»."
        if pagine > 1:
            testo += f" Pagina {pagina} di {pagine}."
        return risposta(testo, [*blocchi_documenti, fonte])

    if bozza_pdf:
        if len(procedimenti) != 1:
            return risposta("Più procedimenti corrispondono. Indica il titolo, il protocollo o l’ID della mediazione tra virgolette.")
        procedimento = procedimenti[0]
        parametri = urlencode({"fascicolo": fascicolo.id, "procedimento": procedimento["id"]})
        link = [{"label": "Apri procedimento di mediazione", "href": f"/fascicoli/{fid}#mediazione?{parametri}"}]
        doc = next((
            documento for documento in fascicolo.documenti
            if str(documento.id) == procedimento.get("bozza_documento")
        ), None)
        if doc:
            did = quote(str(doc.id), safe="")
            link.append({"label": "Scarica bozza PDF", "href": f"/fascicoli/{fid}/documenti/{did}/scarica"})
        if genera_pdf:
            testo = "Apri il procedimento e premi «Prepara bozza dai dati della mediazione» per generare il PDF dai dati salvati."
        elif doc:
            testo = "La bozza PDF salvata nel fascicolo è disponibile."
        else:
            testo = "Non risulta una bozza PDF salvata per il procedimento."
        return risposta(testo, [{
            "type": "client_card", "title": procedimento.get("titolo") or "Procedimento di mediazione",
            "subtitle": fascicolo.titolo, "actions": link,
        }])

    if incontro:
        if len(procedimenti) != 1:
            return risposta("Più procedimenti corrispondono. Indica il titolo, il protocollo o l’ID della mediazione tra virgolette.")
        procedimento = procedimenti[0]
        if any(
            voce["data_ora"][:16] == incontro_bozza["data_ora"]
            and all(voce.get(chiave, "") == incontro_bozza[chiave] for chiave in ("luogo", "presenze", "note"))
            for voce in procedimento.get("incontri", [])
        ):
            return risposta("Un incontro con gli stessi dati è già registrato nel procedimento.")
        if len(procedimento.get("incontri", [])) >= 100:
            return risposta("Il procedimento ha raggiunto il limite di 100 incontri registrabili.")
        parametri = urlencode({"fascicolo": fascicolo.id, "procedimento": procedimento["id"],
                               "versione": procedimento["versione"], **incontro_bozza})
        azioni = [{"label": "Apri Aggiungi incontro di mediazione", "href": f"/fascicoli/{fid}#mediazione?{parametri}"}]
        if contesto:
            nonce = secrets.token_hex(12)
            crea_conferma(_AMBITO_INCONTRO, nonce, {
                "contesto": contesto, "creato": time.time(), "fascicolo": fascicolo.id, "id": procedimento["id"],
                "versione": procedimento["versione"], "incontro": incontro_bozza,
            })
            azioni.append({
                "label": "Conferma la registrazione", "kind": "mutation", "requires_confirmation": True,
                "prompt": f"Conferma incontro di mediazione {nonce}",
            })
        return risposta("Verifica i dati dell’incontro prima di registrarlo.", [{
            "type": "client_card", "title": procedimento.get("titolo") or "Procedimento di mediazione",
            "subtitle": fascicolo.titolo,
            "fields": [{"label": label, "value": valore} for label, valore in (
                ("Incontro", quando.strftime("%d/%m/%Y %H:%M")), ("Luogo", incontro_bozza["luogo"]),
                ("Presenze", incontro_bozza["presenze"]), ("Note", incontro_bozza["note"]),
            ) if valore],
            "actions": azioni,
        }])

    blocchi = []
    for voce in procedimenti:
        organismo = voce.get("organismo") or {}
        stato = voce.get("stato", "")
        campi = [
            {"label": label, "value": valore}
            for label, valore in (
                ("Ufficio giudiziario", fascicolo.tribunale), ("Stato", _STATI.get(stato, stato)),
                ("Organismo", organismo.get("nome") or voce.get("organismo_numero")),
                ("Protocollo", voce.get("protocollo")), ("Oggetto", voce.get("oggetto")),
                ("Mediatore", voce.get("mediatore")), ("Deposito", _italian_dates_in_text(voce.get("data_deposito", ""))),
                ("Chiusura", _italian_dates_in_text(voce.get("data_chiusura", ""))), ("Esito", voce.get("esito_note")),
            ) if valore
        ]
        for incontro in voce.get("incontri", []):
            quando = datetime.fromisoformat(incontro["data_ora"]).strftime("%d/%m/%Y %H:%M")
            dettagli = " · ".join(incontro[chiave] for chiave in ("luogo", "presenze", "note") if incontro.get(chiave))
            campi.append({"label": f"Incontro del {quando}", "value": dettagli or "Registrato"})
        parametri = urlencode({"fascicolo": fascicolo.id, "procedimento": voce["id"]})
        blocchi.append({
            "type": "client_card", "title": voce.get("titolo") or "Procedimento di mediazione",
            "subtitle": fascicolo.titolo, "fields": campi,
            "actions": [{"label": "Apri procedimento di mediazione", "href": f"/fascicoli/{fid}#mediazione?{parametri}"}],
        })
    return risposta(f"Procedimenti di mediazione registrati per «{fascicolo.titolo}».", blocchi)
