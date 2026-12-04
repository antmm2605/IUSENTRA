"""Consultazione delle panoramiche native PAT e PTT."""
from __future__ import annotations

import json
import re
import secrets
import time

from flask import current_app, g, session
from pct.formatting import format_date_it, format_datetime_it

from .fascicolo_accesso import fascicolo_accessibile
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda, scheda_deposito_pat
from web.services import pat_formweb_panoramica, ptt_sigit_panoramica

_CONNESSIONE = re.compile(
    r"\s*(?:verifica|controlla|mostra(?:mi)?)\s+(?:lo stato (?:della |di )?|la )?"
    r"(?:connessione|raggiungibilità)\s+(?:al |del |con il |con )?(?:portale )?(ptt|sigit|pat|formweb|siga)\s*[.!?]?\s*$",
    re.I,
)

_RICHIESTA = re.compile(
    r"\s*(?:mostra(?:mi)?|consulta|elenca|leggi|apri)\s+(?:(?:la|i|il) )?"
    r"(?:panoramica|fascicoli|procedimenti|riepilogo)\s+(pat|formweb|amministrativi|ptt|sigit|tributari)"
    r"(?:\s+dello studio)?(?:\s+(da completare|tutti))?"
    r"(?:\s+cerca\s+(.+?))?(?:\s+pagina ([1-9]\d{0,4}))?\s*[?!]?\s*$",
    re.I,
)
_MODULI_PAT = re.compile(
    r"\s*(?:mostra(?:mi)?|consulta|elenca|leggi)\s+(?:i )?"
    r"moduli (?:compilabili )?(?:pat|formweb|siga)(?:\s+cerca\s+(.+?))?[.!?]?\s*$",
    re.I,
)
_COMPILA_PAT = re.compile(
    r"\s*(?:compila|genera)\s+(?:il )?modulo PAT(?: ID)? ([a-z0-9_-]+)"
    r" del fascicolo ID ([a-z0-9_-]+)(?:\s+con dati\s+(\{.*\}))?"
    r"(?:\s*;\s*allegati(?: ID)?\s+([a-z0-9_-]+(?:\s*,\s*[a-z0-9_-]+)*))?[.!?]?\s*$",
    re.I | re.S,
)
_VERIFICA_PAT = re.compile(
    r"\s*(?:verifica|controlla)\s+(?:il )?modulo PAT(?: firmato)? documento ID ([a-z0-9_-]+)"
    r" del fascicolo ID ([a-z0-9_-]+)(?:\s+per (PEC|upload))?[.!?]?\s*$",
    re.I,
)
_QUADRO_PAT = re.compile(
    r"\s*(?:mostra(?:mi)?|consulta|elenca|leggi|prepara)\s+(?:(?:il|lo|le|i) )?"
    r"(quadro|scheda|parti|documenti|pacchetto|dati rilevati|depositi|storico(?: dei depositi)?) (?:formweb|pat) del fascicolo ID ([a-z0-9_-]+)"
    r"(?:\s+pagina ([1-9]\d{0,3}))?[.!?]?\s*$",
    re.I,
)
_RIEPILOGO_PAT = re.compile(
    r"\s*(?:verifica|confronta|controlla)\s+(?:il )?riepilogo (?:formweb|pat) documento ID ([a-z0-9_-]+)"
    r" del fascicolo ID ([a-z0-9_-]+)[.!?]?\s*$",
    re.I,
)
_NUOVO_DEPOSITO_PAT = re.compile(
    r"\s*registra (?:un )?(?:nuovo )?deposito (?:formweb|pat) tipo ([a-z0-9_-]+) del fascicolo ID ([a-z0-9_-]+)"
    r" come ([a-z ]+?)(?:\s*;\s*identificativo:\s*([^;\r\n]+))?"
    r"(?:\s*;\s*note:\s*(.+))?[.!?]?\s*$",
    re.I,
)
_STATO_PAT = re.compile(
    r"\s*registra (?:lo )?stato del deposito (?:formweb|pat) ID ([a-z0-9_-]+) del fascicolo ID ([a-z0-9_-]+)"
    r" come ([a-z ]+?)(?:\s*;\s*identificativo:\s*([^;\r\n]+))?"
    r"(?:\s*;\s*note:\s*(.+))?[.!?]?\s*$",
    re.I,
)
_CONFERMA_STATO_PAT = re.compile(r"\s*conferma stato deposito formweb ([a-f0-9]{24})[.!?]?\s*$", re.I)
_AMBITO_STATO_PAT = "stato_deposito_formweb"
_CLASSIFICA_DOCUMENTO_PAT = re.compile(
    r"\s*classifica (?:il )?documento ID ([a-z0-9_-]+) del fascicolo ID ([a-z0-9_-]+)"
    r" per (?:formweb|pat) come ([a-z]+)(?:\s*;\s*descrizione:\s*(.+?))?[.!?]?\s*$",
    re.I,
)
_CLASSIFICA_PARTE_PAT = re.compile(
    r"\s*classifica (?:la )?parte ID ([a-z0-9_-]+) del fascicolo ID ([a-z0-9_-]+)"
    r" per (?:formweb|pat) come ([a-z]+)[.!?]?\s*$",
    re.I,
)
_CONFERMA_PARTE_PAT = re.compile(r"\s*conferma parte formweb ([a-f0-9]{24})[.!?]?\s*$", re.I)
_AMBITO_PARTE_PAT = "ruolo_parte_formweb"
_CONFERMA_DOCUMENTO_PAT = re.compile(r"\s*conferma documento formweb ([a-f0-9]{24})[.!?]?\s*$", re.I)
_AMBITO_DOCUMENTO_PAT = "ruolo_documento_formweb"
_PROCEDIMENTO_PAT = re.compile(
    r"\s*(?:aggiorna|modifica) (?:il )?procedimento (?:formweb|pat) del fascicolo ID ([a-z0-9_-]+)"
    r" con dati (\{.*\})[.!?]?\s*$",
    re.I | re.S,
)
_APPLICA_LETTI_PAT = re.compile(
    r"\s*(?:applica|prepara la conferma dei) (?:i )?dati rilevati (?:formweb|pat)"
    r" del fascicolo ID ([a-z0-9_-]+)[.!?]?\s*$",
    re.I,
)
_CONFERMA_PROCEDIMENTO_PAT = re.compile(r"\s*conferma procedimento formweb ([a-f0-9]{24})[.!?]?\s*$", re.I)
_AMBITO_PROCEDIMENTO_PAT = "procedimento_formweb"
_SEZIONI_CATALOGO_PAT = {
    "sedi": "sedi", "tipi di deposito": "depositi", "tipi di ricorso tar": "tipiRicorsoTar",
    "tipi di appello": "tipiRicorsoCds", "esenzioni tar": "esenzioniTar", "esenzioni appello": "esenzioniCds",
    "materie": "materie", "tipologie di amministrazione": "tipologieAmministrazione",
    "tipi di provvedimento": "tipiProvvedimento", "richieste alla segreteria": "richiesteSegreteria",
    "istanze": "istanze", "contributo unificato": "contributo", "tipologie di parte": "tipologieParte",
    "modalità di versamento": "modalitaVersamento", "codici tributo": "codiciTributo",
    "tipi di atto impugnato": "tipiAttoImpugnato", "modalità di notifica": "modalitaNotifica",
}
_SEZIONI_CATALOGO_PTT = {
    "sedi": "sedi", "corti": "sedi", "tipi di deposito": "depositi", "atti principali": "attiPrincipali",
    "altri atti": "altriAtti", "allegati": "allegati", "natura giuridica": "naturaGiuridica",
    "atti impugnati": "attiImpugnati", "materie": "materie", "tributi": "tributi", "tipi di ente": "tipiEnte",
    "pubblica udienza": "pubblicaUdienza", "modalità cut": "modalitaCut", "stati nir": "statiNir",
}
_CATALOGO_TELEMATICO = re.compile(
    r"\s*(?:mostra(?:mi)?|consulta|elenca|leggi) (?:il )?catalogo (formweb|pat|sigit|ptt)"
    r"(?:\s+(.+?))?[.!?]?\s*$",
    re.I,
)
_PER_PAGINA = 8


def _connessione_portale(question: str, portale: str) -> dict:
    tributario = portale in {"ptt", "sigit"}
    query_type = "ptt_connessione" if tributario else "pat_connessione"
    if not g.get("utente_corrente"):
        return direct_answer_payload(question, "Accedi allo studio per controllare la connessione.", query_type=query_type)

    from web.services import pat_formweb_azioni, ptt_sigit_azioni

    servizio = ptt_sigit_azioni if tributario else pat_formweb_azioni
    esito = servizio.connessione()
    data = f" Verifica del {esito['verificatoIl']}." if esito.get("verificatoIl") else ""
    testo = (
        f"{esito['messaggio']}{data} Tempo di risposta {esito['millisecondi']} ms. "
        "Il controllo riguarda la pagina pubblica di accesso."
    )
    return direct_answer_payload(question, testo, query_type=query_type)


def panoramica_pat_ptt_http_payload(question: str) -> dict | None:
    if connessione := _CONNESSIONE.fullmatch(question):
        return _connessione_portale(question, connessione[1].casefold())
    if catalogo := _CATALOGO_TELEMATICO.fullmatch(question):
        return _catalogo_telematico(question, catalogo[2], tributario=catalogo[1].casefold() in {"ptt", "sigit"})
    procedimento = _PROCEDIMENTO_PAT.fullmatch(question)
    conferma_procedimento = _CONFERMA_PROCEDIMENTO_PAT.fullmatch(question)
    applica_letti = _APPLICA_LETTI_PAT.fullmatch(question)
    if procedimento or conferma_procedimento or applica_letti:
        return _procedimento_pat(question, procedimento, conferma_procedimento, applica_letti)
    classifica_documento = _CLASSIFICA_DOCUMENTO_PAT.fullmatch(question)
    conferma_documento = _CONFERMA_DOCUMENTO_PAT.fullmatch(question)
    if classifica_documento or conferma_documento:
        return _classifica_voce_pat(question, classifica_documento, conferma_documento, parte=False)
    classifica_parte = _CLASSIFICA_PARTE_PAT.fullmatch(question)
    conferma_parte = _CONFERMA_PARTE_PAT.fullmatch(question)
    if classifica_parte or conferma_parte:
        return _classifica_voce_pat(question, classifica_parte, conferma_parte, parte=True)
    richiesta_stato = _STATO_PAT.fullmatch(question)
    conferma_stato = _CONFERMA_STATO_PAT.fullmatch(question)
    nuovo_deposito = _NUOVO_DEPOSITO_PAT.fullmatch(question)
    if richiesta_stato or conferma_stato or nuovo_deposito:
        return _stato_deposito_pat(question, richiesta_stato or nuovo_deposito, conferma_stato, nuovo=bool(nuovo_deposito))
    if riepilogo := _RIEPILOGO_PAT.fullmatch(question):
        return _riepilogo_pat(question, *riepilogo.groups())
    if quadro := _QUADRO_PAT.fullmatch(question):
        return _quadro_pat(question, *quadro.groups())
    if verifica := _VERIFICA_PAT.fullmatch(question):
        return _verifica_pat(question, *verifica.groups())
    if compila := _COMPILA_PAT.fullmatch(question):
        return _compila_pat(question, *compila.groups())
    if moduli := _MODULI_PAT.fullmatch(question):
        return _moduli_pat(question, (moduli[1] or "").strip(' “„”«»"'))
    match = _RICHIESTA.fullmatch(question)
    if not match:
        return None

    pat = match[1].casefold() in {"pat", "formweb", "amministrativi"}
    area = "PAT" if pat else "PTT"
    titolo = f"Panoramica {area} dello studio"

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type=f"panoramica_{area.lower()}")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": titolo, "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fascicoli.leggi"):
        return risposta(f"Il profilo attivo non consente di consultare i fascicoli {area}.")

    fonte = pat_formweb_panoramica if pat else ptt_sigit_panoramica
    quadro = fonte.panoramica()
    totale = quadro["totali"]
    cerca = (match[3] or "").strip(' “„”«»"').casefold()
    campi = ("titolo", "cliente", "numero", "sede", "nrg", "tipoRicorso", "corte", "rg")
    righe = [
        r for r in quadro["fascicoli"]
        if ((match[2] or "").casefold() != "da completare" or r["mancanti"])
        and (not cerca or any(cerca in str(r.get(campo) or "").casefold() for campo in campi))
    ]
    indicatori = (
        [("Inviati", "inviati"), ("Rifiutati", "rifiutati")] if pat
        else [("Termini entro 30 giorni", "termini"), ("Anomalie", "anomalie")]
    )
    riepilogo = _scheda(titolo, [
        ("Fascicoli visibili", totale["fascicoli"]), ("Da completare", totale["daCompletare"]),
        ("Depositati", totale["depositati"]), *((nome, totale[chiave]) for nome, chiave in indicatori),
        ("Fascicoli nel filtro", len(righe)),
    ])
    riepilogo["actions"] = [{"label": f"Apri la panoramica {area}", "href": "/pat" if pat else "/sigit"}]
    if not righe:
        return risposta(f"Nessun fascicolo {area} corrisponde al filtro.", [riepilogo])

    pagina = int(match[4] or 1)
    pagine = (len(righe) + _PER_PAGINA - 1) // _PER_PAGINA
    if pagina > pagine:
        return risposta(f"La panoramica è disponibile in {pagine} pagine.", [riepilogo])

    inizio = (pagina - 1) * _PER_PAGINA
    blocchi = [riepilogo]
    for riga in righe[inizio:inizio + _PER_PAGINA]:
        ultimo = riga["ultimoDeposito"] or {}
        termine = riga.get("termine") or {}
        dati = [
            ("Cliente", riga["cliente"]), ("Fascicolo", riga["numero"]),
            ("Ufficio giudiziario", riga["sede" if pat else "corte"]),
            ("NRG" if pat else "RG", riga["nrg" if pat else "rg"]),
            ("Tipo di ricorso", riga.get("tipoRicorso")),
            ("Dati mancanti", ", ".join(riga["mancanti"])),
            ("Ultimo deposito", ultimo.get("tipo")), ("Stato", ultimo.get("stato")),
            ("Aggiornamento", format_datetime_it(ultimo.get("quando"))),
            ("Termine", termine.get("titolo")), ("Scadenza", format_date_it(termine.get("scadenza"))),
            ("Giorni alla scadenza", termine.get("giorni")),
        ]
        scheda = _scheda(riga["titolo"], dati)
        scheda["actions"] = [{"label": f"Apri il fascicolo {area}", "href": riga["link"]}]
        blocchi.append(scheda)
    return risposta(f"Panoramica {area}. Pagina {pagina} di {pagine}.", blocchi)

def _moduli_pat(question: str, cerca: str) -> dict:
    from pct.pat_moduli import PAT_MODULES

    titolo = "Moduli PAT del gestionale"
    utente = g.get("utente_corrente")
    if not utente or not any(utente.ha_permesso(p) for p in ("fascicoli.leggi", "telematico.leggi")):
        return direct_answer_payload(question, "Il profilo attivo non consente di consultare i moduli PAT.",
                                     query_type="moduli_pat")

    parole = cerca.casefold().split()
    blocchi = []
    for modulo in PAT_MODULES:
        indicizzazione = " ".join((modulo.id, modulo.title, *modulo.formweb_types, *modulo.keywords)).casefold()
        if not all(parola in indicizzazione for parola in parole):
            continue
        scheda = _scheda(modulo.title, [
            ("ID modulo", modulo.id),
            ("Versione", modulo.version),
            ("Tipi Formweb associati", ", ".join(modulo.formweb_types)),
            ("Dati richiesti", ", ".join(modulo.required_data)),
            ("Allegati", ", ".join(modulo.attachments)),
            ("Note del gestionale", modulo.note),
        ])
        if modulo.url:
            scheda["actions"] = [{"label": "Apri il modulo dalla fonte ufficiale", "href": modulo.url}]
        blocchi.append(scheda)
    testo = f"Moduli PAT trovati nel gestionale: {len(blocchi)}." if blocchi else "Nessun modulo PAT corrisponde alla ricerca."
    blocchi.append({"type": "actions", "items": [{"label": "Apri i moduli PAT nel gestionale", "href": "/pat#moduli-pat"}]})
    payload = direct_answer_payload(question, testo, query_type="moduli_pat")
    payload["lex_unified_chat"] = {"engine": titolo, "renderer_blocks": blocchi}
    return payload

def _compila_pat(
    question: str, module_id: str, fascicolo_id: str, valori: str | None, allegati: str | None,
) -> dict:
    from pct.fascicoli import TipoFascicolo
    from web.blueprints.api_v1_react import compila_modulo_pat
    from web.helpers import get_fascicoli

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        esito = direct_answer_payload(question, testo, query_type="compila_modulo_pat")
        if blocchi:
            esito["lex_unified_chat"] = {"engine": "Moduli PAT IUSENTRA", "renderer_blocks": blocchi}
        return esito

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fascicoli.leggi"):
        return risposta("Il profilo attivo non consente di leggere i dati del fascicolo.")
    gestore = get_fascicoli()
    fascicolo = gestore.get(fascicolo_id)
    if not fascicolo_accessibile(fascicolo_id, carica=lambda _: fascicolo) or not fascicolo or fascicolo.tipo != TipoFascicolo.AMMINISTRATIVO:
        return risposta("Indica l’ID di un fascicolo amministrativo visibile.")
    try:
        fields = json.loads(valori) if valori else {}
    except (ValueError, RecursionError):
        return risposta("I dati aggiuntivi devono essere un oggetto JSON valido.")
    if not isinstance(fields, dict) or any(not isinstance(value, str) for value in fields.values()):
        return risposta("Indica i dati aggiuntivi come coppie di codice campo e testo.")
    documenti = [{"id": identificativo.strip()} for identificativo in allegati.split(",")] if allegati else []
    risultato = current_app.make_response(compila_modulo_pat({
        "moduleId": module_id.casefold(), "fascicoloId": fascicolo_id, "fields": fields, "documents": documenti,
    }, preview_requested=True))
    dati = risultato.get_json() or {}
    if not dati.get("ok"):
        messaggio = dati.get("errore") or "Il gestionale non ha generato il PDF PAT."
        if mancanti := dati.get("missing"):
            messaggio += " Mancano: " + ", ".join(mancanti) + "."
        return risposta(messaggio)
    verifica = dati.get("anteprima") or {}
    scheda = _scheda(dati["filename"], [
        ("Fascicolo", fascicolo.titolo), ("Formato", "PDF ministeriale XFA"),
        ("Allegati selezionati", dati["documentCount"]),
        ("Versione riletta", verifica.get("versione")),
        ("Impronta SHA-256 del PDF", verifica.get("impronta")),
        ("Modello ministeriale preservato", ("Sì" if verifica["modelloIntatto"] else "No") if verifica else ""),
    ])
    scheda["actions"] = [
        {"label": "Scarica il modulo compilato", "kind": "download", "href": dati["downloadUrl"]},
    ]
    messaggio = "Modulo PAT compilato con i dati del fascicolo e i dati aggiuntivi indicati."
    if documenti:
        messaggio += " Conserva gli allegati come file separati per Formweb."
    if not verifica:
        messaggio += " La rilettura dei campi del PDF non è disponibile."
    elif not verifica["modelloIntatto"]:
        messaggio += " La rilettura segnala che il modello ministeriale non è intatto."
    sezioni = [
        _scheda(sezione["titolo"], [(riga["etichetta"], riga["valore"]) for riga in sezione["righe"]])
        for sezione in verifica.get("sezioni", [])
    ]
    return risposta(messaggio, [scheda, *sezioni])

def _verifica_pat(question: str, documento_id: str, fascicolo_id: str, canale: str | None) -> dict:
    from pct.fascicoli import TipoFascicolo
    from pct.pat_verifica_modulo import verifica
    from web.blueprints.api_v1_react import _pat_read_document_bytes
    from web.helpers import get_fascicoli
    from web.services.deposito_route_helpers import PacchettoDepositoAggiornato, verifica_file_pacchetto

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        esito = direct_answer_payload(question, testo, query_type="verifica_modulo_pat")
        if blocchi:
            esito["lex_unified_chat"] = {"engine": "Verifica modulo PAT IUSENTRA", "renderer_blocks": blocchi}
        return esito

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fascicoli.leggi"):
        return risposta("Il profilo attivo non consente di leggere i documenti del fascicolo.")
    gestore = get_fascicoli()
    fascicolo = gestore.get(fascicolo_id)
    if not fascicolo_accessibile(fascicolo_id, carica=lambda _: fascicolo) or not fascicolo or fascicolo.tipo != TipoFascicolo.AMMINISTRATIVO:
        return risposta("Indica l’ID di un fascicolo amministrativo visibile.")
    documento = next((doc for doc in fascicolo.documenti if doc.id == documento_id), None)
    if documento is None:
        return risposta("Il documento indicato non è presente nel fascicolo.")
    canale = (canale or "pec").casefold()
    try:
        contenuto = _pat_read_document_bytes(gestore, fascicolo_id, documento_id)
        if len(contenuto) > 60 * 1024 * 1024:
            return risposta("Il file supera il limite di 60 MB della verifica del modulo PAT.")
        verifica_file_pacchetto(contenuto, {"sha256": documento.hash_sha256})
        esito = verifica(contenuto, canale)
    except PacchettoDepositoAggiornato:
        return risposta("L’impronta del file non corrisponde al documento archiviato. Controlla il documento nel fascicolo.")
    except Exception:
        current_app.logger.exception("Verifica del modulo PAT archiviato da Lex non riuscita")
        return risposta("Il gestionale non è riuscito a leggere o verificare il modulo archiviato.")

    scheda = _scheda(documento.nome, [
        ("Fascicolo", fascicolo.titolo), ("Canale controllato", canale.upper()),
        ("Modulo", esito.get("modulo")), ("Versione", esito.get("versione")),
        ("Firme rilevate", len(esito.get("firme") or [])), ("Allegati incorporati", len(esito.get("allegati") or [])),
    ])
    controlli = [_scheda("Controlli sul modulo", [
        (f"{riga['codice']} · {riga['livello']}", riga["messaggio"]) for riga in esito["esiti"]
    ])]
    testo = "Il modulo ha superato i controlli eseguiti." if esito["ok"] else "Il modulo presenta errori nei controlli eseguiti."
    return risposta(testo, [scheda, *controlli])

def _quadro_pat(question: str, sezione: str, fascicolo_id: str, pagina: str | None) -> dict:
    from urllib.parse import quote, urlencode

    from web.services import pat_formweb_azioni, pat_formweb_contesto
    from web.services.deposito_route_helpers import revisione_pacchetto

    titolo = "Preparazione Formweb"
    sezione = "depositi" if sezione.casefold().startswith("storico") else sezione.casefold()

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        esito = direct_answer_payload(question, testo, query_type="quadro_pat")
        if blocchi:
            esito["lex_unified_chat"] = {"engine": titolo, "renderer_blocks": blocchi}
        return esito

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fascicoli.leggi"):
        return risposta("Il profilo attivo non consente di consultare il fascicolo.")
    if not fascicolo_accessibile(fascicolo_id):
        return risposta("Indica un fascicolo amministrativo visibile.")
    try:
        quadro = pat_formweb_contesto.quadro(fascicolo_id, "atto-successivo")
        if quadro["tipoSuggerito"] == "ricorso":
            quadro = pat_formweb_contesto.quadro(fascicolo_id, "ricorso")
    except (LookupError, ValueError):
        return risposta("Indica un fascicolo amministrativo visibile.")

    base = f"/api/v1/ui/amministrativo/fascicoli/{quote(fascicolo_id, safe='')}"
    scheda = _scheda(quadro["fascicolo"]["titolo"], [
        ("Ufficio giudiziario", quadro["fascicolo"]["ufficio"]), ("NRG", quadro["procedimento"].get("nrg")),
        ("Tipo suggerito dal gestionale", quadro["tipoSuggerito"]), ("Parti", len(quadro["parti"])),
        ("Documenti", len(quadro["documenti"])), ("Depositi registrati", len(quadro["depositi"])),
    ])
    riferimento = f"Formweb del fascicolo ID {fascicolo_id}"
    scheda["actions"] = [
        {"label": f"Mostra {nome}", "prompt": f"Mostra {nome} {riferimento}"}
        for nome in ("scheda", "parti", "documenti", "pacchetto", "depositi", "dati rilevati") if nome != sezione
    ]
    righe = []
    if sezione == "scheda":
        righe = [_scheda(riga["titolo"], [(c["etichetta"], c["valore"]) for c in riga["righe"]])
                 for riga in quadro["scheda"]["sezioni"]]
    elif sezione == "parti":
        for ruolo in ("ricorrente", "resistente", "controinteressato"):
            parti = pat_formweb_azioni.parti_excel(quadro, ruolo)
            if parti:
                query = urlencode({"revisione": revisione_pacchetto(parti)})
                scheda["actions"].append({"label": f"Scarica Excel · {ruolo}", "kind": "download",
                                         "href": f"{base}/excel-parti/{ruolo}?{query}"})
        righe = [_scheda(p.get("denominazione") or " ".join(filter(None, (p.get("nome"), p.get("cognome")))) or p["ruolo"], [
            ("ID parte", p["id"]), ("Ruolo", p["ruolo"]), ("Tipologia", p["tipologia"]),
            ("Dati mancanti", ", ".join(p["mancanti"])),
        ]) for p in quadro["parti"]]
    elif sezione in {"documenti", "pacchetto"}:
        scelti = pat_formweb_azioni.documenti_pacchetto(quadro)
        documenti = scelti if sezione == "pacchetto" else quadro["documenti"]
        if scelti:
            query = urlencode({"revisione": revisione_pacchetto(scelti)})
            scheda["actions"].append({"label": "Scarica il pacchetto Formweb", "kind": "download",
                                     "href": f"{base}/pacchetto?{query}"})
        righe = [_scheda(d["nomeProposto"], [
            ("ID documento", d["id"]), ("Ruolo", d["ruolo"]), ("Impronta SHA-256", d["sha256"]),
            ("Bloccante", "Sì" if d["bloccante"] else "No"),
        ]) for d in documenti]
    elif sezione == "dati rilevati":
        if not quadro["letti"]:
            return risposta("Il gestionale non propone nuovi dati Formweb per il fascicolo.", [scheda])
        righe = _schede_dati_rilevati_pat(quadro["letti"])
        if utente.ha_permesso("fascicoli.scrivi"):
            scheda["actions"].append({"label": "Prepara la conferma",
                                     "prompt": f"Applica i dati rilevati {riferimento}"})
    elif sezione == "depositi":
        if not quadro["depositi"]:
            return risposta("Non risultano depositi Formweb registrati per il fascicolo.", [scheda])
        righe = [scheda_deposito_pat(deposito) for deposito in quadro["depositi"]]
    numero = int(pagina or 1)
    pagine = max(1, (len(righe) + _PER_PAGINA - 1) // _PER_PAGINA)
    if numero > pagine:
        return risposta(f"Ultima pagina disponibile {pagine}.", [scheda])
    inizio = (numero - 1) * _PER_PAGINA
    blocchi = [scheda, *righe[inizio:inizio + _PER_PAGINA]]
    if numero < pagine:
        blocchi.append({"type": "actions", "items": [{
            "label": "Pagina successiva", "prompt": f"Mostra {sezione} {riferimento} pagina {numero + 1}",
        }]})
    return risposta(f"{titolo}. Pagina {numero} di {pagine}.", blocchi)

def _riepilogo_pat(question: str, documento_id: str, fascicolo_id: str) -> dict:
    from web.services import pat_formweb_azioni, pat_formweb_contesto

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        esito = direct_answer_payload(question, testo, query_type="riscontro_riepilogo_pat")
        if blocchi:
            esito["lex_unified_chat"] = {"engine": "Riscontro riepilogo Formweb", "renderer_blocks": blocchi}
        return esito

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fascicoli.leggi"):
        return risposta("Il profilo attivo non consente di consultare il fascicolo.")
    if not fascicolo_accessibile(fascicolo_id):
        return risposta("Indica un fascicolo amministrativo visibile.")
    try:
        quadro = pat_formweb_contesto.contesto(fascicolo_id)
    except (LookupError, ValueError):
        return risposta("Indica un fascicolo amministrativo visibile.")
    documento = next((riga for riga in quadro["documenti"] if riga["id"] == documento_id), None)
    if documento is None:
        return risposta("Il riepilogo indicato non è presente nel fascicolo.")
    try:
        esito = pat_formweb_azioni.verifica_riepilogo_archiviato(fascicolo_id, quadro, documento)
    except (ValueError, OSError):
        return risposta("Il riepilogo non è leggibile o il file è cambiato. Controlla il documento archiviato.")

    scheda = _scheda(documento["nome"], [
        ("Fascicolo", quadro["fascicolo"]["titolo"]), ("Sede riportata", esito["sede"]),
        ("Formato di firma rilevato", esito["firma"]), ("Impronte estranee", len(esito["estranee"])),
    ])
    conteggio = sum(riga["atteso"] for riga in esito["documenti"])
    if not esito["leggibile"]:
        messaggio = "Il gestionale non è riuscito a leggere il riepilogo."
    elif conteggio == 0:
        messaggio = "Non ci sono documenti selezionati con cui confrontare il riepilogo."
    elif esito["conforme"]:
        messaggio = "Le impronte dei documenti selezionati corrispondono al riepilogo."
    else:
        messaggio = "Il riscontro tra i documenti selezionati e il riepilogo richiede verifica."
    righe = [_scheda(riga["nome"], [
        ("Impronta SHA-256", riga["sha256"]),
        ("Impronta presente nel riepilogo", "Sì" if riga["nelRiepilogo"] else "No"),
    ]) for riga in esito["documenti"]]
    if esito["estranee"]:
        righe.append(_scheda("Impronte estranee", [("SHA-256", impronta) for impronta in esito["estranee"]]))
    return risposta(messaggio, [scheda, *righe])

def _stato_deposito_pat(question: str, richiesta, conferma, *, nuovo: bool) -> dict:
    from pct.deposito_documenti import ClassificazioneDepositoAggiornata, revisione_deposito
    from pct.pat_formweb import catalogo
    from pct.pat_formweb.archivio import STATI
    from web.blueprints.api_v1_amministrativo import aggiorna_deposito_con_audit
    from web.services import pat_formweb_contesto

    from .conferme_operazioni import TTL, crea_conferma, percorso_conferma

    def risposta(testo: str, scheda: dict | None = None) -> dict:
        esito = direct_answer_payload(question, testo, query_type=_AMBITO_STATO_PAT)
        if scheda:
            esito["lex_unified_chat"] = {"engine": "Registro depositi Formweb", "renderer_blocks": [scheda]}
        return esito

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("fascicoli.leggi", "fascicoli.scrivi")):
        return risposta("Il profilo attivo non consente di aggiornare il registro dei depositi.")
    titolare = {"utente": str(utente.id), "studio": session.get("tenant_slug")}
    if conferma:
        percorso = percorso_conferma(_AMBITO_STATO_PAT, conferma[1].casefold())
        try:
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if any(proposta.get(k) != valore for k, valore in titolare.items()) or time.time() - proposta["creato"] > TTL:
                return risposta("La conferma non è più disponibile. Riapri la proposta.")
            if not fascicolo_accessibile(proposta["fascicolo"]):
                return risposta("Indica un fascicolo amministrativo visibile.")
            percorso.unlink()
        except (FileNotFoundError, ValueError):
            return risposta("La conferma non è più disponibile. Riapri la proposta.")
        try:
            voce = aggiorna_deposito_con_audit(proposta["fascicolo"], proposta["dati"])
        except ClassificazioneDepositoAggiornata as exc:
            return risposta(str(exc))
        except (LookupError, ValueError):
            return risposta("Il deposito non è più disponibile nel fascicolo indicato.")
        messaggio = "Stato del deposito registrato in IUSENTRA." if proposta["dati"].get("id") else "Deposito aggiunto al registro di IUSENTRA."
        return risposta(messaggio, _scheda("Deposito Formweb", [
            ("ID deposito", voce["id"]), ("Stato registrato", voce["stato"]), ("Identificativo", voce.get("identificativo")),
        ]))

    riferimento, fascicolo_id, stato, identificativo, note = richiesta.groups()
    stato = stato.strip().casefold()
    if stato not in STATI:
        return risposta("Scegli uno stato del registro: " + ", ".join(STATI) + ".")
    if not fascicolo_accessibile(fascicolo_id):
        return risposta("Indica un fascicolo amministrativo visibile.")
    try:
        fascicolo = pat_formweb_contesto.fascicolo_amministrativo(fascicolo_id)
        depositi = pat_formweb_contesto.archivio().fascicolo(fascicolo_id)["depositi"]
    except (LookupError, ValueError):
        return risposta("Indica un fascicolo amministrativo visibile.")
    if nuovo:
        tipo = riferimento.casefold()
        try:
            catalogo.deposito(tipo)
        except ValueError:
            tipi = ", ".join(voce["id"] for voce in catalogo.DEPOSITI)
            return risposta(f"Indica un tipo di deposito Formweb previsto dal gestionale: {tipi}.")
        if identificativo and any(
            str(voce.get("identificativo") or "").casefold() == identificativo.strip().casefold() for voce in depositi
        ):
            return risposta("L’identificativo è già presente nel registro del fascicolo.")
        deposito = {}
        dati = {"tipo": tipo, "stato": stato, "revisione": revisione_deposito(fascicolo_id, depositi)}
    else:
        deposito = next((voce for voce in depositi if voce["id"] == riferimento), None)
        if deposito is None:
            return risposta("Il deposito indicato non è registrato nel fascicolo.")
        dati = {"id": riferimento, "stato": stato, "revisione": revisione_deposito(fascicolo_id, deposito)}
    for chiave, valore in (("identificativo", identificativo), ("note", note)):
        if valore is not None:
            if len(valore.strip()) > 300:
                return risposta("Identificativo e note possono contenere fino a 300 caratteri ciascuno.")
            dati[chiave] = valore.strip()
    nonce = secrets.token_hex(12)
    crea_conferma(_AMBITO_STATO_PAT, nonce, {
        **titolare, "creato": time.time(), "fascicolo": fascicolo_id, "dati": dati,
    })
    scheda = _scheda("Nuovo deposito Formweb" if nuovo else "Aggiorna il registro Formweb", [
        ("Fascicolo", fascicolo.titolo), ("ID deposito", dati.get("id")), ("Tipo deposito", dati.get("tipo")),
        ("Stato attuale", deposito.get("stato")), ("Nuovo stato", stato),
        ("Identificativo", dati.get("identificativo")), ("Note", dati.get("note")),
    ])
    scheda["actions"] = [{"label": "Conferma lo stato del deposito", "kind": "mutation",
                          "requires_confirmation": True, "prompt": f"Conferma stato deposito Formweb {nonce}"}]
    return risposta("Conferma i dati da registrare in IUSENTRA per il deposito Formweb.", scheda)

def _classifica_voce_pat(question: str, richiesta, conferma, *, parte: bool) -> dict:
    from pct.deposito_documenti import ClassificazioneDepositoAggiornata
    from pct.pat_formweb.archivio import RUOLI_DOCUMENTO, RUOLI_PARTE
    from pct.pat_formweb.regole import LIMITE_DESCRIZIONE
    from web.services import pat_formweb_azioni, pat_formweb_contesto
    from web.services.deposito_route_helpers import revisione_pacchetto

    from .conferme_operazioni import TTL, crea_conferma, percorso_conferma

    ambito = _AMBITO_PARTE_PAT if parte else _AMBITO_DOCUMENTO_PAT
    entita = "parte" if parte else "documento"
    etichetta_id = f"ID {entita}"
    ruoli = RUOLI_PARTE if parte else RUOLI_DOCUMENTO

    def risposta(testo: str, scheda: dict | None = None) -> dict:
        esito = direct_answer_payload(question, testo, query_type=ambito)
        if scheda:
            esito["lex_unified_chat"] = {"engine": "Parti Formweb" if parte else "Documenti Formweb", "renderer_blocks": [scheda]}
        return esito

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("fascicoli.leggi", "fascicoli.scrivi")):
        return risposta("Il profilo attivo non consente di modificare la classificazione Formweb.")
    titolare = {"utente": str(utente.id), "studio": session.get("tenant_slug")}
    if conferma:
        percorso = percorso_conferma(ambito, conferma[1].casefold())
        try:
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if any(proposta.get(k) != valore for k, valore in titolare.items()) or time.time() - proposta["creato"] > TTL:
                return risposta("La conferma non è più disponibile. Riapri la proposta.")
            if not fascicolo_accessibile(proposta["fascicolo"]):
                return risposta("Indica un fascicolo amministrativo visibile.")
            percorso.unlink()
        except (FileNotFoundError, ValueError):
            return risposta("La conferma non è più disponibile. Riapri la proposta.")
        try:
            argomenti = (proposta["fascicolo"], proposta["id"], proposta["ruolo"])
            if parte:
                pat_formweb_azioni.ruolo_parte(*argomenti, revisione_attesa=proposta["revisione"])
            else:
                pat_formweb_azioni.ruolo_documento(
                    *argomenti, proposta["descrizione"], revisione_attesa=proposta["revisione"],
                )
        except ClassificazioneDepositoAggiornata as exc:
            return risposta(str(exc))
        except (LookupError, ValueError) as exc:
            return risposta(str(exc).strip("'"))
        testo = "Classificazione della parte salvata per Formweb." if parte else "Classificazione del documento salvata per Formweb."
        return risposta(testo, _scheda(proposta["nome"], [
            (etichetta_id, proposta["id"]), ("Ruolo", proposta["ruolo"]),
        ]))

    voce_id, fascicolo_id, ruolo = richiesta.groups()[:3]
    descrizione = None if parte else richiesta[4]
    ruolo = ruolo.casefold()
    if ruolo not in ruoli:
        return risposta("Ruoli Formweb disponibili: " + ", ".join(ruoli) + ".")
    if descrizione and len(descrizione.strip()) > LIMITE_DESCRIZIONE:
        return risposta(f"La descrizione può contenere fino a {LIMITE_DESCRIZIONE} caratteri.")
    if not fascicolo_accessibile(fascicolo_id):
        return risposta("Indica un fascicolo amministrativo visibile.")
    try:
        fascicolo = pat_formweb_contesto.fascicolo_amministrativo(fascicolo_id)
        salvato = pat_formweb_contesto.archivio().fascicolo(fascicolo_id)
        if parte:
            voci = pat_formweb_contesto.contesto(fascicolo_id, salvato=salvato, includi_parti_escluse=True)["parti"]
        else:
            voci = pat_formweb_contesto.documenti(fascicolo, salvato["documenti"])
    except (LookupError, ValueError):
        return risposta("Indica un fascicolo amministrativo visibile.")
    voce = next((riga for riga in voci if riga["id"] == voce_id), None)
    if voce is None:
        return risposta("La parte indicata non è presente nel fascicolo." if parte else "Il documento indicato non è presente nel fascicolo.")
    nome = (voce.get("denominazione") or " ".join(filter(None, (voce.get("nome"), voce.get("cognome"))))
            or voce_id) if parte else voce["nome"]
    descrizione = descrizione.strip() if descrizione is not None else voce.get("descrizione", "")
    nonce = secrets.token_hex(12)
    crea_conferma(ambito, nonce, {
        **titolare, "creato": time.time(), "fascicolo": fascicolo_id, "id": voce_id,
        "ruolo": ruolo, "descrizione": descrizione, "nome": nome,
        "revisione": revisione_pacchetto([voce]),
    })
    scheda = _scheda(nome, [
        ("Fascicolo", fascicolo.titolo), (etichetta_id, voce_id), ("Ruolo attuale", voce["ruolo"]),
        ("Nuovo ruolo", ruolo), ("Descrizione", descrizione),
    ])
    scheda["actions"] = [{"label": "Conferma classificazione", "kind": "mutation", "requires_confirmation": True,
                          "prompt": f"Conferma {entita} Formweb {nonce}"}]
    return risposta("Conferma la classificazione da usare per il deposito Formweb.", scheda)

def _schede_dati_rilevati_pat(letti: dict) -> list[dict]:
    return [_scheda({"sede": "Sede", "nrg": "NRG"}.get(campo, campo), [
        ("Valore proposto", voce.get("valore")), ("Verifica registrata", voce.get("verifica")),
        ("Fonte", voce.get("fonte")), ("Documenti", ", ".join(voce.get("documenti") or [])),
    ]) for campo, voce in letti.items()]


def _procedimento_pat(question: str, richiesta, conferma, applica_letti) -> dict:
    from pct.pat_formweb.archivio import CAMPI_PROCEDIMENTO
    from web.blueprints.api_v1_amministrativo import aggiorna_procedimento_con_audit
    from web.services import pat_formweb_azioni, pat_formweb_contesto

    from .conferme_operazioni import TTL, crea_conferma, percorso_conferma

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        esito = direct_answer_payload(question, testo, query_type=_AMBITO_PROCEDIMENTO_PAT)
        if blocchi:
            esito["lex_unified_chat"] = {"engine": "Procedimento Formweb", "renderer_blocks": blocchi}
        return esito

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("fascicoli.leggi", "fascicoli.scrivi")):
        return risposta("Il profilo attivo non consente di aggiornare il procedimento Formweb.")
    titolare = {"utente": str(utente.id), "studio": session.get("tenant_slug")}
    if conferma:
        percorso = percorso_conferma(_AMBITO_PROCEDIMENTO_PAT, conferma[1].casefold())
        try:
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if any(proposta.get(k) != valore for k, valore in titolare.items()) or time.time() - proposta["creato"] > TTL:
                return risposta("La conferma non è più disponibile. Riapri la proposta.")
            if not fascicolo_accessibile(proposta["fascicolo"]):
                return risposta("Indica un fascicolo amministrativo visibile.")
            percorso.unlink()
        except (FileNotFoundError, ValueError):
            return risposta("La conferma non è più disponibile. Riapri la proposta.")
        try:
            aggiorna_procedimento_con_audit(
                proposta["fascicolo"], proposta["dati"], campi_attesi=proposta.get("campi_attesi"),
            )
        except (LookupError, ValueError) as exc:
            return risposta(str(exc).strip("'"))
        return risposta("Dati del procedimento Formweb salvati in IUSENTRA.")

    if applica_letti:
        fascicolo_id = applica_letti[1]
        if not fascicolo_accessibile(fascicolo_id):
            return risposta("Indica un fascicolo amministrativo visibile.")
        try:
            quadro = pat_formweb_contesto.contesto(fascicolo_id)
        except (LookupError, ValueError):
            return risposta("Indica un fascicolo amministrativo visibile.")
        revisione = pat_formweb_contesto.revisione_letti(quadro)
        if not revisione:
            return risposta("Il gestionale non propone nuovi dati Formweb per il fascicolo.")
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO_PROCEDIMENTO_PAT, nonce, {
            **titolare, "creato": time.time(), "fascicolo": fascicolo_id, "dati": {"revisioneLetti": revisione},
        })
        scheda = _scheda(quadro["fascicolo"]["titolo"], [])
        scheda["actions"] = [{"label": "Conferma i dati rilevati", "kind": "mutation", "requires_confirmation": True,
                              "prompt": f"Conferma procedimento Formweb {nonce}"}]
        return risposta("Controlla i dati rilevati prima di applicarli al procedimento.",
                        [scheda, *_schede_dati_rilevati_pat(quadro["letti"])])

    fascicolo_id, testo = richiesta.groups()
    try:
        dati = json.loads(testo)
    except (ValueError, RecursionError):
        return risposta("Indica i dati da aggiornare in un oggetto JSON valido.")
    if not isinstance(dati, dict) or not dati or not dati.keys() <= set(CAMPI_PROCEDIMENTO):
        return risposta("Campi Formweb disponibili: " + ", ".join(CAMPI_PROCEDIMENTO) + ".")
    for campo, valore in dati.items():
        tipo = {"istanze": list, "attoImpugnato": dict, "versamento": dict, "pnrr": bool,
                "anteCausam": bool, "cassazionista": bool}.get(campo, str)
        if not isinstance(valore, tipo):
            return risposta(f"Il campo {campo} deve avere il tipo {tipo.__name__}.")
    if not fascicolo_accessibile(fascicolo_id):
        return risposta("Indica un fascicolo amministrativo visibile.")
    try:
        fascicolo = pat_formweb_contesto.fascicolo_amministrativo(fascicolo_id)
        attuali = pat_formweb_contesto.archivio().fascicolo(fascicolo_id)["procedimento"]
        proposta = pat_formweb_azioni.prepara_procedimento(fascicolo_id, dati)
    except (LookupError, ValueError) as exc:
        return risposta(str(exc).strip("'"))
    nonce = secrets.token_hex(12)
    crea_conferma(_AMBITO_PROCEDIMENTO_PAT, nonce, {
        **titolare, "creato": time.time(), "fascicolo": fascicolo_id, "dati": dati,
        "campi_attesi": {campo: attuali.get(campo) for campo in CAMPI_PROCEDIMENTO},
    })
    scheda = _scheda(fascicolo.titolo, [
        (campo, json.dumps(valore, ensure_ascii=False) if isinstance(valore, (list, dict, bool)) else valore or "Da svuotare")
        for campo, valore in proposta.items()
    ])
    scheda["actions"] = [{"label": "Conferma i dati Formweb", "kind": "mutation", "requires_confirmation": True,
                          "prompt": f"Conferma procedimento Formweb {nonce}"}]
    return risposta("Controlla i valori proposti prima di aggiornare il procedimento.", [scheda])

def _catalogo_telematico(question: str, filtro: str | None, *, tributario: bool) -> dict:
    from pct.pat_formweb.catalogo import catalogo as catalogo_pat
    from pct.ptt_sigit.catalogo import catalogo as catalogo_ptt

    canale = "SIGIT" if tributario else "Formweb"
    sezioni = _SEZIONI_CATALOGO_PTT if tributario else _SEZIONI_CATALOGO_PAT
    catalogo = catalogo_ptt if tributario else catalogo_pat
    titolo = f"Catalogo {canale} IUSENTRA"

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        esito = direct_answer_payload(question, testo, query_type="catalogo_ptt" if tributario else "catalogo_pat")
        if blocchi:
            esito["lex_unified_chat"] = {"engine": titolo, "renderer_blocks": blocchi}
        return esito

    utente = g.get("utente_corrente")
    if not utente or not any(utente.ha_permesso(p) for p in ("fascicoli.leggi", "telematico.leggi")):
        return risposta(f"Il profilo attivo non consente di consultare il catalogo {canale}.")
    selezione = re.fullmatch(
        rf"({'|'.join(sezioni)})(?: cerca (.+?))?(?: pagina ([1-9]\d{{0,3}}))?", filtro or "", re.I,
    )
    if not selezione:
        return risposta(f"Scegli una sezione del catalogo {canale}.", [{
            "type": "actions", "items": [
                {"label": nome.capitalize(), "prompt": f"Mostra il catalogo {canale} {nome}"}
                for nome in sezioni
            ],
        }])

    sezione = selezione[1].casefold()
    cerca = (selezione[2] or "").strip(' “„”«»"')
    parole = cerca.casefold().split()
    righe = []
    for valore in catalogo()[sezioni[sezione]]:
        voce = valore if isinstance(valore, dict) else {"descrizione": valore}
        nome = voce.get("descrizione") or voce.get("nome") or ""
        codice = voce.get("codice") or voce.get("id") or ""
        indice = " ".join((nome, codice, voce.get("citta") or "", voce.get("regione") or "")).casefold()
        if not all(parola in indice for parola in parole):
            continue
        chiave_registro = "rg" if tributario else "nrg"
        scheda = _scheda(nome, [
            ("Codice", codice), ("Ambito", voce.get("ambito")), ("Grado", voce.get("grado")),
            ("Regione", voce.get("regione")), ("Codice ufficio F23", voce.get("codiceF23")), ("PEC", voce.get("pec")),
            (f"{chiave_registro.upper()} richiesto", ("Sì" if voce[chiave_registro] else "No") if chiave_registro in voce else ""),
        ])
        if link := voce.get("link") or voce.get("fonte"):
            scheda["actions"] = [{"label": "Apri la fonte della voce", "href": link}]
        righe.append(scheda)
    if not righe:
        return risposta(f"Nessuna voce corrisponde alla ricerca nel catalogo {canale}.")
    pagina = int(selezione[3] or 1)
    pagine = (len(righe) + _PER_PAGINA - 1) // _PER_PAGINA
    if pagina > pagine:
        return risposta(f"Ultima pagina disponibile {pagine}.")
    primo = (pagina - 1) * _PER_PAGINA
    blocchi = righe[primo:primo + _PER_PAGINA]
    if pagina < pagine:
        base = f"Mostra il catalogo {canale} {sezione}" + (f" cerca «{cerca}»" if cerca else "")
        blocchi.append({"type": "actions", "items": [{
            "label": "Pagina successiva", "prompt": f"{base} pagina {pagina + 1}",
        }]})
    return risposta(f"Catalogo {canale} · {sezione}. Pagina {pagina} di {pagine}.", blocchi)
