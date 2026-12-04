"""Operazioni PTT/SIGIT e consultazione del quadro tributario del fascicolo."""
from __future__ import annotations

import json
import re
import secrets
import time
from urllib.parse import quote, urlencode

from .fascicolo_accesso import fascicolo_accessibile, fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload

_CONNESSIONE_PTT = re.compile(
    r"\s*(?:verifica|controlla|mostra(?:mi)?)\s+(?:lo stato (?:della |di )?|la )?"
    r"(?:connessione|raggiungibilità)\s+(?:al |del |con il |con )?(?:portale )?(?:ptt|sigit)\s*[.!?]?\s*$",
    re.I,
)

_RICHIESTA = re.compile(
    r"\s*(?:leggi|mostra(?:mi)?|consulta|elenca|apri)\s+(?:(?:il|i|la|le) )?"
    r"(quadro|scheda|depositi|documenti|termini|nota di iscrizione(?: a ruolo)?)\s+"
    r"(?:ptt|sigit|tributari[oaie])\s+del fascicolo"
    r"(?:\s+(?!pagina\s+[1-9]\d{0,4}\s*[?!]?\s*$)(.+?))?"
    r"(?:\s+pagina ([1-9]\d{0,4}))?\s*[?!]?\s*$",
    re.I,
)
_DETTAGLIO_DEPOSITO = re.compile(
    r"\s*(?:leggi|mostra(?:mi)?|consulta|apri)\s+(?:(?:il )?dettaglio (?:del )?|il )?"
    r"deposito\s+(?:ptt|sigit|tributario)\s+(id|ricevuta)\s+([^;\r\n]+?)"
    r"\s+(?:del|nel) fascicolo\s+(.+?)\s*[?!]?\s*$",
    re.I,
)
_CONTROLLO_FILE = re.compile(
    r"\s*(?:verifica|controlla)\s+(?:(?:il |i )?(documento|file|documenti|pacchetto)\s+)(?:ptt|sigit)"
    r"(?:\s+(.+?))?\s+(?:nel|del) fascicolo\s+(.+?)"
    r"(?:\s+pagina ([1-9]\d{0,4}))?\s*[?!]?\s*$",
    re.I,
)
_PREPARA_PACCHETTO = re.compile(
    r"\s*(?:prepara(?:mi)?|scarica)\s+(?:il )?pacchetto (?:ptt|sigit)"
    r"\s+(?:nel|del) fascicolo\s+(.+?)(?:\s+pagina ([1-9]\d{0,4}))?[.!?]?\s*$",
    re.I,
)
_APRI_SIGIT = re.compile(
    r"\s*apri\s+(?:(?:il|la) )?(sigit|portale ptt|telecontenzioso|consultazione pubblica tributaria)"
    r"\s+(?:nel|del|per il) fascicolo\s+(.+?)[.!?]?\s*$",
    re.I,
)
_SCHEDA_NIR = re.compile(
    r"\s*(?:prepara(?:mi)?|mostra(?:mi)?|leggi|consulta)\s+(?:la )?(?:scheda|nir|nota di iscrizione a ruolo)"
    r"\s+(?:ptt|sigit)\s+(?:tipo|per)\s+(.+?)\s+(?:nel|del) fascicolo\s+(.+?)"
    r"(?:\s+pagina ([1-9]\d{0,4}))?\s*[?!]?\s*$",
    re.I,
)
_REGISTRA_TERMINE = re.compile(
    r"\s*(?:aggiungi|registra|porta)\s+(?:nello scadenziario )?(?:il )?termine(?: di)?"
    r"\s+(.+?)\s+(?:(?:nel|nello) scadenziario )?(?:ptt|sigit)\s+del fascicolo\s+(.+?)\s*[?!]?\s*$",
    re.I,
)
_DATI_DEPOSITO = (
    r"(?:\s*;\s*ricevuta:\s*([^;\r\n]+))?(?:\s*;\s*rg:\s*([^;\r\n]+))?"
    r"(?:\s*;\s*note:\s*(.+?))?\s*[.!?]?\s*$"
)
_NUOVO_DEPOSITO = re.compile(
    r"\s*(?:registra|annota)\s+(?:il |un )?deposito\s+(?:ptt|sigit)\s+tipo\s+(.+?)"
    r"\s+(?:nel|del) fascicolo\s+([^;]+?)(?:\s*;\s*stato:\s*([^;\r\n]+))?" + _DATI_DEPOSITO,
    re.I,
)
_AGGIORNA_DEPOSITO = re.compile(
    r"\s*(?:aggiorna|cambia)\s+(?:il )?deposito\s+(?:ptt|sigit)\s+(?:(?:id|ricevuta) )?(.+?)"
    r"\s+(?:come|a|in)\s+(.+?)\s+(?:nel|del) fascicolo\s+([^;]+?)" + _DATI_DEPOSITO,
    re.I,
)
_CONFERMA_DEPOSITO_PTT = re.compile(r"\s*conferma deposito PTT ([a-f0-9]{24})[.!?]?\s*$", re.I)
_AMBITO_DEPOSITO_PTT = "deposito_ptt"
_CLASSIFICA_DOCUMENTO_PTT = re.compile(
    r"\s*classifica (?:il )?documento ID ([a-z0-9_-]+) del fascicolo ID ([a-z0-9_-]+)"
    r" per (?:ptt|sigit) come (atto|allegato|escludi)"
    r"(?:\s*;\s*tipologia:\s*([^;\r\n]+))?(?:\s*;\s*descrizione:\s*(.+?))?[.!?]?\s*$",
    re.I,
)
_CONFERMA_DOCUMENTO_PTT = re.compile(r"\s*conferma documento PTT ([a-f0-9]{24})[.!?]?\s*$", re.I)
_AMBITO_DOCUMENTO_PTT = "ruolo_documento_ptt"
_PROCEDIMENTO_PTT = re.compile(
    r"\s*(?:aggiorna|modifica) (?:il )?procedimento (?:ptt|sigit) del fascicolo ID ([a-z0-9_-]+)"
    r" con dati (\{.*\})[.!?]?\s*$",
    re.I | re.S,
)
_CONFERMA_PROCEDIMENTO_PTT = re.compile(r"\s*conferma procedimento PTT ([a-f0-9]{24})[.!?]?\s*$", re.I)
_AMBITO_PROCEDIMENTO_PTT = "procedimento_ptt"
_CONFERMA_TERMINE_PTT = re.compile(r"\s*conferma termine PTT ([a-f0-9]{24})[.!?]?\s*$", re.I)
_AMBITO_TERMINE_PTT = "termine_ptt"
_PER_PAGINA = 8


def _connessione_ptt_payload(question: str) -> dict:
    from flask import g
    from web.services.ptt_sigit_azioni import connessione

    if not g.get("utente_corrente"):
        testo = "Accedi allo studio per controllare la connessione al PTT."
    else:
        esito = connessione()
        testo = (
            f"{esito['messaggio']} Verifica del {esito['verificatoIl']} "
            f"({esito['millisecondi']} ms). Il controllo riguarda la pagina pubblica di accesso."
        )
    return direct_answer_payload(question, testo, query_type="ptt_connessione")


def ptt_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    if _CONNESSIONE_PTT.fullmatch(question):
        return _connessione_ptt_payload(question)
    if conferma_deposito := _CONFERMA_DEPOSITO_PTT.fullmatch(question):
        return _conferma_deposito_ptt(question, conferma_deposito[1].casefold())
    if conferma_termine := _CONFERMA_TERMINE_PTT.fullmatch(question):
        return _conferma_termine_ptt(question, conferma_termine[1].casefold())
    procedimento = _PROCEDIMENTO_PTT.fullmatch(question)
    conferma_procedimento = _CONFERMA_PROCEDIMENTO_PTT.fullmatch(question)
    if procedimento or conferma_procedimento:
        return _procedimento_ptt(question, procedimento, conferma_procedimento)
    classifica = _CLASSIFICA_DOCUMENTO_PTT.fullmatch(question)
    conferma = _CONFERMA_DOCUMENTO_PTT.fullmatch(question)
    if classifica or conferma:
        return _classifica_documento_ptt(question, classifica, conferma)
    match = _RICHIESTA.fullmatch(question)
    dettaglio = _DETTAGLIO_DEPOSITO.fullmatch(question)
    registra = _REGISTRA_TERMINE.fullmatch(question)
    nuovo = _NUOVO_DEPOSITO.fullmatch(question)
    aggiorna = _AGGIORNA_DEPOSITO.fullmatch(question)
    compilazione = _SCHEDA_NIR.fullmatch(question)
    controllo = _CONTROLLO_FILE.fullmatch(question)
    prepara_pacchetto = _PREPARA_PACCHETTO.fullmatch(question)
    apri_sigit = _APRI_SIGIT.fullmatch(question)
    if not any((match, dettaglio, registra, nuovo, aggiorna, compilazione, controllo, prepara_pacchetto, apri_sigit)):
        return None

    from flask import g
    from pct.formatting import format_date_it, format_datetime_it
    from pct.ptt_sigit import catalogo
    from web.helpers import get_fascicoli
    from web.services.ptt_sigit_contesto import quadro
    from web.services.ptt_sigit_azioni import revisione_termine_ptt
    from pct.template_atti_lex_service import normalize_text
    from web.services.tenant_paths import TenantDataPathError

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="ptt_registra_termine" if registra else "ptt_fascicolo")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "PTT IUSENTRA", "renderer_blocks": blocchi}
        return payload

    def scheda(titolo: str, campi: list[tuple]) -> dict:
        return {"type": "client_card", "title": titolo,
                "fields": [{"label": label, "value": str(valore)} for label, valore in campi if valore not in ("", None)]}

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fascicoli.leggi"):
        return risposta("Il profilo attivo non consente di consultare il quadro PTT.")
    if apri_sigit:
        richiesta, riferimento, pagina_raw = "quadro", apri_sigit[2], "1"
    elif dettaglio:
        richiesta, riferimento, pagina_raw = "depositi", dettaglio[3], "1"
    elif prepara_pacchetto:
        richiesta, riferimento, pagina_raw = "documenti", *prepara_pacchetto.groups()
    elif controllo:
        richiesta, riferimento, pagina_raw = "documenti", controllo[3], controllo[4]
    elif compilazione:
        richiesta, riferimento, pagina_raw = "scheda", compilazione[2], compilazione[3]
    elif nuovo or aggiorna:
        if not utente.ha_permesso("fascicoli.scrivi"):
            return risposta("Il profilo attivo non consente di modificare il registro PTT.")
        richiesta, riferimento, pagina_raw = "depositi", nuovo[2] if nuovo else aggiorna[3], "1"
    elif registra:
        if not utente.ha_permesso("fascicoli.scrivi"):
            return risposta("Il profilo attivo non consente di registrare termini dal quadro PTT.")
        termine_richiesto = registra[1]
        richiesta, riferimento, pagina_raw = "termini", registra[2], "1"
    else:
        richiesta, riferimento, pagina_raw = match.groups()
    riferimento = (riferimento or "").strip(' “„”«»"')
    if not riferimento and not fascicolo_id:
        return risposta("Indica il titolo, l’ID oppure il RG con l’ufficio giudiziario del fascicolo tributario.")
    fascicoli = fascicoli_per_riferimento(get_fascicoli(), riferimento, fascicolo_id)
    if len(fascicoli) != 1:
        return risposta("Indica un solo fascicolo visibile, usando l’ID oppure il RG con l’ufficio giudiziario.")
    fascicolo = fascicoli[0]
    tipo = ""
    if compilazione:
        chiave = normalize_text(compilazione[1].strip(' “„”«»"'))
        tipi = [v for v in catalogo.DEPOSITI if chiave in {normalize_text(v["id"]), normalize_text(v["nome"])}]
        if len(tipi) != 1:
            return risposta(f"Indica una tipologia PTT prevista. Tipi disponibili: {', '.join(v['nome'] for v in catalogo.DEPOSITI)}.")
        tipo = tipi[0]["id"]
    try:
        dati = quadro(fascicolo.id, tipo)
    except ValueError:
        return risposta("Il quadro PTT è disponibile per i fascicoli tributari.")
    except (LookupError, TenantDataPathError):
        return risposta("Il quadro PTT del fascicolo non è disponibile.")

    richiesta = richiesta.casefold()
    sezione = ("procedimento" if richiesta.startswith("nota di iscrizione")
               else richiesta if richiesta in {"depositi", "documenti"} else "scheda")
    base = f"/fascicoli/{quote(str(fascicolo.id), safe='')}"
    fonte = {"type": "actions", "title": "Registro PTT", "items": [
        {"label": "Apri la sezione PTT del fascicolo", "href": f"{base}?scheda_ptt={sezione}#ptt-sigit"},
    ]}
    if apri_sigit:
        destinazione = apri_sigit[1].casefold()
        links = {
            "sigit": ("Apri SIGIT", dati["linkPortale"]),
            "portale ptt": ("Apri SIGIT", dati["linkPortale"]),
            "telecontenzioso": ("Apri il Telecontenzioso", dati["telecontenzioso"]),
            "consultazione pubblica tributaria": ("Apri la consultazione pubblica", catalogo.CONSULTAZIONE_PUBBLICA),
        }
        etichetta, href = links[destinazione]
        procedimento = dati["procedimento"]
        corte = catalogo.sede(procedimento.get("corte") or "") or {}
        testata = scheda(fascicolo.titolo, [
            ("Ufficio giudiziario", corte.get("nome") or fascicolo.tribunale), ("Codice sede SIGIT", corte.get("codice")),
            ("RG", procedimento.get("rg")), ("Tipo suggerito dal gestionale", dati["tipoSuggerito"]),
        ])
        testata["actions"] = [{"label": etichetta, "href": href}]
        testo = ("Usa i riferimenti del fascicolo per la consultazione pubblica." if destinazione == "consultazione pubblica tributaria"
                 else "Apri il portale e accedi con il tuo profilo per operare sul fascicolo.")
        return risposta(testo, [testata, fonte])
    if controllo or prepara_pacchetto:
        from web.services.deposito_route_helpers import revisione_pacchetto
        from web.services.ptt_sigit_azioni import controlla_documento, controlla_file, documenti_pacchetto

        riferimento_file = (controllo[2] or "").strip(' “„”«»"').casefold() if controllo else ""
        if controllo and (controllo[1].casefold() == "documento" or riferimento_file):
            abbinati = [d for d in dati["documenti"] if riferimento_file in (d["id"].casefold(), d["nome"].casefold())]
            if not riferimento_file or len(abbinati) != 1:
                return risposta("Indica un solo documento PTT del fascicolo per nome esatto o ID.", [fonte])
            if abbinati[0]["ruolo"] == "escludi":
                return risposta("Il documento indicato è escluso dalla selezione PTT.", [fonte])
            esito = None
            file = [controlla_documento(fascicolo.id, abbinati[0])]
        else:
            esito = controlla_file(fascicolo.id, ctx=dati)
            file = esito["file"]
        totale = len(file)
        pagina = int(pagina_raw or 1)
        pagine = max(1, (totale + _PER_PAGINA - 1) // _PER_PAGINA)
        quadro_controllo = scheda("Controllo tecnico PTT", [
            ("Ufficio giudiziario", fascicolo.tribunale), ("File controllati", totale),
            ("Esito del pacchetto", ("Nessuna anomalia bloccante" if esito["conforme"] else "Anomalie bloccanti") if esito else ""),
            *((problema["codice"], problema["messaggio"]) for problema in (esito["deposito"] if esito else [])),
        ])
        selezionati = documenti_pacchetto(dati) if esito is not None else []
        if selezionati:
            revisione = urlencode({"revisione": revisione_pacchetto(selezionati)})
            fid = quote(str(fascicolo.id), safe="")
            quadro_controllo["actions"] = [{
                "label": "Scarica il pacchetto PTT", "kind": "download",
                "href": f"/api/v1/ui/tributario/fascicoli/{fid}/pacchetto?{revisione}",
            }]
        if pagina > pagine:
            return risposta(f"Il dettaglio del controllo è disponibile in {pagine} pagine.", [quadro_controllo, fonte])
        inizio = (pagina - 1) * _PER_PAGINA
        righe = []
        for doc in file[inizio:inizio + _PER_PAGINA]:
            voce = scheda(doc["nome"], [
                ("Ruolo PTT", doc["ruolo"]),
                ("Esito", "Anomalie bloccanti" if doc["bloccante"] else "Nessuna anomalia bloccante"),
                *((f"{problema['livello'].capitalize()} · {problema['codice']}", problema["messaggio"])
                  for problema in doc["esiti"]),
            ])
            voce["actions"] = [{"label": "Apri il documento nel fascicolo",
                                 "href": f"{base}/documenti/{quote(doc['id'], safe='')}/visualizza"}]
            righe.append(voce)
        return risposta(f"Controllo locale dei file PTT. Pagina {pagina} di {pagine}.", [quadro_controllo, *righe, fonte])
    if nuovo or aggiorna:
        from flask import session

        from pct.deposito_documenti import revisione_deposito
        from .conferme_operazioni import crea_conferma

        parametri = {"scheda_ptt": "depositi"}
        registro = dati["depositi"]
        if nuovo:
            tipo = normalize_text(nuovo[1].strip(' “„”«»"'))
            tipi = [v for v in catalogo.DEPOSITI if tipo in {normalize_text(v["id"]), normalize_text(v["nome"])}]
            if len(tipi) != 1:
                return risposta("Indica una tipologia di deposito prevista nella scheda PTT.", [fonte])
            stato = next((s for s in catalogo.STATI_NIR if normalize_text(s) == normalize_text(nuovo[3] or "in preparazione")), "")
            dati_deposito = {"tipo": tipi[0]["id"], "stato": stato, "revisione": revisione_deposito(fascicolo.id, registro)}
            parametri.update(lex_tipo_ptt=tipi[0]["id"], lex_revisione_ptt=dati_deposito["revisione"])
            testo = f"Registrazione proposta per «{tipi[0]['nome']}». Riporta lo stato, la ricevuta e il RGR/RGA dal SIGIT."
            scheda_proposta = scheda(tipi[0]["nome"], [("Fascicolo", fascicolo.titolo)])
        else:
            chiave = aggiorna[1].strip(' “„”«»"').casefold()
            trovati = [d for d in registro if chiave in (str(d["id"]).casefold(), str(d.get("ricevuta") or "").casefold())]
            if not chiave or len(trovati) != 1:
                return risposta("Indica un solo deposito PTT del fascicolo tramite ID o ricevuta registrata.", [fonte])
            stati = [s for s in catalogo.STATI_NIR if normalize_text(s) == normalize_text(aggiorna[2])]
            if len(stati) != 1:
                return risposta(f"Stato NIR non previsto. Stati disponibili: {', '.join(catalogo.STATI_NIR)}.", [fonte])
            deposito, stato = trovati[0], stati[0]
            parametri.update(lex_deposito_ptt=deposito["id"], lex_stato_ptt=stato,
                             lex_revisione_ptt=revisione_deposito(fascicolo.id, deposito))
            testo = f"Stato proposto «{stato}». Verifica l’esito riportato dal SIGIT prima di confermare."
            dati_deposito = {"id": deposito["id"], "stato": stato, "revisione": parametri["lex_revisione_ptt"]}
            scheda_proposta = scheda(f"Deposito PTT {deposito['id']}", [
                ("Stato registrato", deposito.get("stato")), ("Ricevuta", deposito.get("ricevuta")), ("RG", deposito.get("rg")),
            ])
        fonte["items"].insert(0, {"label": "Apri la conferma del deposito PTT",
                                  "href": f"{base}?{urlencode(parametri)}#ptt-sigit"})
        if not stato:
            return risposta(f"Stato NIR non previsto. Stati disponibili: {', '.join(catalogo.STATI_NIR)}.", [fonte])
        for chiave, valore in zip(("ricevuta", "rg", "note"), (nuovo or aggiorna).groups()[3:]):
            if valore is not None:
                if len(valore.strip()) > 300:
                    return risposta("Ricevuta, RG e note possono contenere fino a 300 caratteri ciascuno.", [fonte])
                dati_deposito[chiave] = valore.strip()
        if nuovo and dati_deposito.get("ricevuta") and any(
            str(d.get("ricevuta") or "").casefold() == dati_deposito["ricevuta"].casefold() for d in registro
        ):
            return risposta("La ricevuta è già presente nel registro del fascicolo.", [fonte])
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO_DEPOSITO_PTT, nonce, {
            "utente": str(utente.id), "studio": session.get("tenant_slug"), "creato": time.time(),
            "fascicolo": fascicolo.id, "dati": dati_deposito,
        })
        scheda_proposta["fields"].extend(scheda("", [
            ("Stato da registrare", stato), ("Ricevuta da registrare", dati_deposito.get("ricevuta")),
            ("RG da registrare", dati_deposito.get("rg")), ("Note", dati_deposito.get("note")),
        ])["fields"])
        scheda_proposta["actions"] = [{"label": "Conferma la registrazione PTT", "kind": "mutation",
                                       "requires_confirmation": True, "prompt": f"Conferma deposito PTT {nonce}"}]
        return risposta(testo, [scheda_proposta, fonte])
    if registra:
        chiave = normalize_text(termine_richiesto.strip(' “„”«»"'))
        candidati = [t for t in dati["termini"] if chiave in {
            normalize_text(t["id"]), normalize_text(t["titolo"]),
        }]
        if len(candidati) != 1:
            return risposta("Indica un termine calcolato del fascicolo usando il titolo o l’ID riportato nella scheda PTT.", [fonte])
        from flask import session

        from .conferme_operazioni import crea_conferma

        termine = candidati[0]
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO_TERMINE_PTT, nonce, {
            "utente": str(utente.id), "studio": session.get("tenant_slug"), "creato": time.time(),
            "fascicolo": fascicolo.id, "termine": termine["id"], "revisione": revisione_termine_ptt(termine),
        })
        parametri = urlencode({"lex_termine_ptt": termine["id"], "lex_revisione": revisione_termine_ptt(termine),
                                "lex_scadenza": termine["scadenza"]})
        fonte["items"].insert(0, {"label": "Verifica il termine PTT", "href": f"{base}?{parametri}#ptt-sigit"})
        proposta = scheda(termine["titolo"], [
            ("Fascicolo", fascicolo.titolo), ("Scadenza calcolata", format_date_it(termine["scadenza"])),
            ("Riferimento", termine["norma"]),
        ])
        proposta["actions"] = [{"label": "Conferma la registrazione nello scadenziario", "kind": "mutation",
                               "requires_confirmation": True, "prompt": f"Conferma termine PTT {nonce}"}]
        return risposta("Controlla la scadenza calcolata prima di registrarla.", [proposta, fonte])
    if richiesta == "scheda":
        nir = dati["scheda"]
        apertura = urlencode({"scheda_ptt": "scheda", "ptt_tipo": nir["tipo"]})
        fonte["items"].insert(0, {"label": "Apri la scheda NIR richiesta", "href": f"{base}?{apertura}#ptt-sigit"})
        intestazione = scheda(nir["nome"], [
            ("Fascicolo", fascicolo.titolo), ("Ufficio giudiziario", fascicolo.tribunale),
            ("Stato", "Pronto secondo i controlli del modulo" if nir["pronto"] else "Dati da completare o verificare"),
            ("Campi da indicare", len(nir["mancanti"])), ("Campi da verificare", len(nir["daVerificare"])),
            ("Sezioni del modulo", " · ".join(sezione["titolo"] for sezione in nir["sezioni"])),
        ])
        righe = [(sezione["titolo"], riga) for sezione in nir["sezioni"] for riga in sezione["righe"]]
        pagina = int(pagina_raw or 1)
        pagine = max(1, (len(righe) + _PER_PAGINA - 1) // _PER_PAGINA)
        if pagina > pagine:
            return risposta(f"La scheda NIR è disponibile in {pagine} pagine.", [intestazione, fonte])
        inizio = (pagina - 1) * _PER_PAGINA
        stati = {"ok": "Pronto", "manca": "Da indicare", "verifica": "Da verificare", "facoltativo": "Facoltativo"}
        campi = [scheda(riga["etichetta"], [
            ("Sezione", sezione), ("Valore", riga["valore"]), ("Stato", stati[riga["stato"]]),
            ("Indicazioni", riga.get("nota")),
        ]) for sezione, riga in righe[inizio:inizio + _PER_PAGINA]]
        return risposta(f"Scheda NIR. Pagina {pagina} di {pagine}.", [intestazione, *campi, fonte])
    rows = []
    if richiesta == "depositi":
        depositi = dati["depositi"]
        if dettaglio:
            campo = dettaglio[1].casefold()
            valore = dettaglio[2].strip(' “„”«»"').casefold()
            depositi = [voce for voce in depositi if str(voce.get(campo) or "").casefold() == valore]
            if not depositi:
                return risposta("Nessun deposito PTT del fascicolo corrisponde al riferimento indicato.", [fonte])
            if len(depositi) > 1:
                return risposta("Più depositi PTT hanno la stessa ricevuta. Indica l’ID del deposito.", [fonte])
        for voce in depositi:
            rows.append(scheda(f"Deposito PTT {voce['id']}", [
                ("Tipo", voce.get("tipo")), ("Stato registrato", voce.get("stato")), ("RG", voce.get("rg")),
                ("Ricevuta registrata", voce.get("ricevuta")), ("Aggiornamento", format_datetime_it(voce.get("aggiornatoIl"))),
                ("Note", voce.get("note")),
            ]))
    elif richiesta == "documenti":
        for doc in dati["documenti"]:
            blocco = scheda(doc["nome"], [
                ("ID documento", doc["id"]), ("Ruolo PTT", doc["ruolo"]), ("Tipologia", doc["tipologia"]),
                ("Classificazione", "Scelta registrata" if doc["sceltaAvvocato"] else "Proposta da verificare"),
                ("Firma", doc["firma"]), ("Impronta SHA-256", doc["sha256"]),
                ("Controlli sui metadati", " · ".join(esito["messaggio"] for esito in doc["esiti"])),
            ])
            blocco["actions"] = [{"label": "Apri il documento nel fascicolo",
                                  "href": f"{base}/documenti/{quote(str(doc['id']), safe='')}/visualizza"}]
            rows.append(blocco)
    elif richiesta == "termini":
        for termine in dati["termini"]:
            rows.append(scheda(termine["titolo"], [
                ("ID", termine["id"]), ("Scadenza calcolata", format_date_it(termine["scadenza"])), ("Riferimento", termine["norma"]),
            ]))
    else:
        preparazione = dati["scheda"]
        rows.append(scheda(preparazione["nome"], [
            ("RG", dati["procedimento"].get("rg")), ("Ufficio del fascicolo", fascicolo.tribunale),
            ("Stato", "Pronto secondo i controlli del modulo" if preparazione["pronto"] else "Dati da completare o verificare"),
            ("Dati mancanti", " · ".join(preparazione["mancanti"])),
            ("Da verificare", " · ".join(preparazione["daVerificare"])),
        ]))
        if sezione == "procedimento":
            for gruppo in preparazione["sezioni"]:
                rows.append(scheda(gruppo["titolo"], [
                    (riga["etichetta"], riga["valore"] or riga["nota"]) for riga in gruppo["righe"]
                ]))
        else:
            rows.append(scheda("Dati del fascicolo PTT", [
                ("Depositi registrati", len(dati["depositi"])), ("Documenti", len(dati["documenti"])),
                ("Termini calcolati", len(dati["termini"])),
            ]))
    if not rows:
        return risposta("La sezione richiesta non contiene voci nel quadro PTT di questo fascicolo.", [fonte])
    pagina = int(pagina_raw or 1)
    pagine = (len(rows) + _PER_PAGINA - 1) // _PER_PAGINA
    if pagina > pagine:
        return risposta(f"Il quadro richiesto è disponibile in {pagine} pagine.", [fonte])
    inizio = (pagina - 1) * _PER_PAGINA
    return risposta(f"PTT del fascicolo «{fascicolo.titolo}». Pagina {pagina} di {pagine}.", [
        *rows[inizio:inizio + _PER_PAGINA], fonte,
    ])

def _classifica_documento_ptt(question: str, richiesta, conferma) -> dict:
    from flask import g, session

    from pct.ptt_sigit import catalogo, regole
    from web.services import ptt_sigit_azioni, ptt_sigit_contesto
    from web.services.deposito_route_helpers import revisione_pacchetto

    from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
    from .http_depositi_portale import _scheda

    def risposta(testo: str, scheda: dict | None = None) -> dict:
        esito = direct_answer_payload(question, testo, query_type=_AMBITO_DOCUMENTO_PTT)
        if scheda:
            esito["lex_unified_chat"] = {"engine": "Documenti PTT IUSENTRA", "renderer_blocks": [scheda]}
        return esito

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("fascicoli.leggi", "fascicoli.scrivi")):
        return risposta("Il profilo attivo non consente di classificare i documenti PTT.")
    titolare = {"utente": str(utente.id), "studio": session.get("tenant_slug")}
    if conferma:
        percorso = percorso_conferma(_AMBITO_DOCUMENTO_PTT, conferma[1].casefold())
        try:
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if any(proposta.get(k) != valore for k, valore in titolare.items()) or time.time() - proposta["creato"] > TTL:
                return risposta("La conferma non è più disponibile. Riapri la proposta.")
            if not fascicolo_accessibile(proposta["fascicolo"]):
                return risposta("Indica un fascicolo tributario visibile.")
            percorso.unlink()
        except (FileNotFoundError, ValueError):
            return risposta("La conferma non è più disponibile. Riapri la proposta.")
        try:
            ptt_sigit_azioni.ruolo_documento(
                proposta["fascicolo"], proposta["documento"], proposta["ruolo"],
                proposta["tipologia"], proposta["descrizione"], revisione_attesa=proposta["revisione"],
            )
        except (LookupError, ValueError) as exc:
            return risposta(str(exc).strip("'"))
        return risposta("Classificazione del documento salvata per il PTT.")

    documento_id, fascicolo_id, ruolo, tipologia, descrizione = richiesta.groups()
    if not fascicolo_accessibile(fascicolo_id):
        return risposta("Indica un fascicolo tributario visibile.")
    try:
        fascicolo = ptt_sigit_contesto.fascicolo_tributario(fascicolo_id)
        scelte = ptt_sigit_contesto.archivio().fascicolo(fascicolo_id)["documenti"]
    except (LookupError, ValueError):
        return risposta("Indica un fascicolo tributario visibile.")
    documento = next((doc for doc in ptt_sigit_contesto.documenti(fascicolo, scelte) if doc["id"] == documento_id), None)
    if documento is None:
        return risposta("Il documento indicato non è presente nel fascicolo.")
    ruolo = ruolo.casefold()
    if ruolo != "allegato" and tipologia:
        return risposta("La tipologia si indica per i documenti classificati come allegato.")
    tipologia = (tipologia or documento["tipologia"] or "").strip().upper() if ruolo == "allegato" else ""
    if tipologia and tipologia not in catalogo.ALLEGATI:
        return risposta("La tipologia indicata non è presente nel catalogo degli allegati PTT.")
    descrizione = descrizione.strip() if descrizione is not None else documento.get("descrizione", "")
    if len(descrizione) > regole.LIMITE_DESCRIZIONE:
        return risposta(f"La descrizione può contenere fino a {regole.LIMITE_DESCRIZIONE} caratteri.")
    nonce = secrets.token_hex(12)
    crea_conferma(_AMBITO_DOCUMENTO_PTT, nonce, {
        **titolare, "creato": time.time(), "fascicolo": fascicolo_id, "documento": documento_id,
        "ruolo": ruolo, "tipologia": tipologia, "descrizione": descrizione,
        "revisione": revisione_pacchetto([documento]),
    })
    scheda = _scheda(documento["nome"], [
        ("Fascicolo", fascicolo.titolo), ("Ruolo attuale", documento["ruolo"]), ("Nuovo ruolo", ruolo),
        ("Tipologia", tipologia), ("Descrizione", descrizione),
    ])
    scheda["actions"] = [{"label": "Conferma classificazione PTT", "kind": "mutation", "requires_confirmation": True,
                          "prompt": f"Conferma documento PTT {nonce}"}]
    return risposta("Conferma la classificazione da usare per il deposito tributario.", scheda)

def _procedimento_ptt(question: str, richiesta, conferma) -> dict:
    from flask import g, session

    from pct.ptt_sigit.archivio import CAMPI_PROCEDIMENTO
    from web.blueprints.api_v1_tributario import salva_procedimento_con_audit
    from web.services import ptt_sigit_azioni, ptt_sigit_contesto

    from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
    from .http_depositi_portale import _scheda

    def risposta(testo: str, scheda: dict | None = None) -> dict:
        esito = direct_answer_payload(question, testo, query_type=_AMBITO_PROCEDIMENTO_PTT)
        if scheda:
            esito["lex_unified_chat"] = {"engine": "Procedimento PTT IUSENTRA", "renderer_blocks": [scheda]}
        return esito

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("fascicoli.leggi", "fascicoli.scrivi")):
        return risposta("Il profilo attivo non consente di aggiornare il procedimento PTT.")
    titolare = {"utente": str(utente.id), "studio": session.get("tenant_slug")}
    if conferma:
        percorso = percorso_conferma(_AMBITO_PROCEDIMENTO_PTT, conferma[1].casefold())
        try:
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if any(proposta.get(k) != valore for k, valore in titolare.items()) or time.time() - proposta["creato"] > TTL:
                return risposta("La conferma non è più disponibile. Riapri la proposta.")
            if not fascicolo_accessibile(proposta["fascicolo"]):
                return risposta("Indica un fascicolo tributario visibile.")
            percorso.unlink()
        except (FileNotFoundError, ValueError):
            return risposta("La conferma non è più disponibile. Riapri la proposta.")
        try:
            salva_procedimento_con_audit(proposta["fascicolo"], proposta["dati"], campi_attesi=proposta["campi_attesi"])
        except (LookupError, ValueError) as exc:
            return risposta(str(exc).strip("'"))
        return risposta("Dati del procedimento PTT salvati in IUSENTRA.")

    fascicolo_id, testo = richiesta.groups()
    if not fascicolo_accessibile(fascicolo_id):
        return risposta("Indica un fascicolo tributario visibile.")
    try:
        dati = json.loads(testo)
    except (ValueError, RecursionError):
        return risposta("Indica i dati da aggiornare in un oggetto JSON valido.")
    campi = set(CAMPI_PROCEDIMENTO) - {"grado", "tipoDeposito"}
    if not isinstance(dati, dict) or not dati or not dati.keys() <= campi:
        return risposta("Campi PTT disponibili: " + ", ".join(sorted(campi)) + ".")
    for campo, valore in dati.items():
        tipo = {"atti": list, "sentenza": dict, "prova": bool, "sospensione": bool}.get(campo, str)
        if not isinstance(valore, tipo):
            return risposta(f"Il campo {campo} deve avere il tipo {tipo.__name__}.")
        if campo == "atti" and (len(valore) > 20 or any(not isinstance(atto, dict) for atto in valore)):
            return risposta("Per gli atti impugnati indica al massimo 20 oggetti JSON.")
    try:
        fascicolo = ptt_sigit_contesto.fascicolo_tributario(fascicolo_id)
        attuali = ptt_sigit_contesto.archivio().fascicolo(fascicolo_id)["procedimento"]
        proposta = ptt_sigit_azioni.prepara_procedimento(dati)
    except (LookupError, ValueError) as exc:
        return risposta(str(exc).strip("'"))

    nonce = secrets.token_hex(12)
    crea_conferma(_AMBITO_PROCEDIMENTO_PTT, nonce, {
        **titolare, "creato": time.time(), "fascicolo": fascicolo_id, "dati": dati,
        "campi_attesi": {campo: attuali.get(campo) for campo in CAMPI_PROCEDIMENTO},
    })
    scheda = _scheda(fascicolo.titolo, [
        (campo, json.dumps(valore, ensure_ascii=False) if isinstance(valore, (list, dict, bool)) else valore or "Da svuotare")
        for campo, valore in proposta.items()
    ])
    scheda["actions"] = [{"label": "Conferma i dati PTT", "kind": "mutation", "requires_confirmation": True,
                          "prompt": f"Conferma procedimento PTT {nonce}"}]
    return risposta("Controlla i valori proposti prima di aggiornare il procedimento PTT.", scheda)

def _conferma_termine_ptt(question: str, nonce: str) -> dict:
    from flask import g, session

    from pct.formatting import format_date_it
    from web.blueprints.api_v1_tributario import registra_termine_con_audit
    from web.services.ptt_sigit_azioni import TerminePttAggiornato

    from .conferme_operazioni import TTL, percorso_conferma

    def risposta(testo: str) -> dict:
        return direct_answer_payload(question, testo, query_type=_AMBITO_TERMINE_PTT)

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("fascicoli.leggi", "fascicoli.scrivi")):
        return risposta("Il profilo attivo non consente di registrare termini dal quadro PTT.")
    percorso = percorso_conferma(_AMBITO_TERMINE_PTT, nonce)
    try:
        proposta = json.loads(percorso.read_text(encoding="utf-8"))
        if (proposta["utente"] != str(utente.id) or proposta["studio"] != session.get("tenant_slug")
                or time.time() - proposta["creato"] > TTL):
            return risposta("La conferma non è più disponibile. Riapri la proposta.")
        if not fascicolo_accessibile(proposta["fascicolo"]):
            return risposta("Indica un fascicolo tributario visibile.")
        percorso.unlink()
    except (FileNotFoundError, ValueError):
        return risposta("La conferma non è più disponibile. Riapri la proposta.")
    try:
        esito = registra_termine_con_audit(proposta["fascicolo"], proposta["termine"], revisione_attesa=proposta["revisione"])
    except (TerminePttAggiornato, LookupError, ValueError) as exc:
        return risposta(str(exc).strip("'"))
    stato = "Il termine è già presente nello scadenziario" if esito["gia"] else "Termine registrato nello scadenziario"
    return risposta(f"{stato} con data {format_date_it(esito['scadenza'])}.")

def _conferma_deposito_ptt(question: str, nonce: str) -> dict:
    from flask import g, session

    from web.blueprints.api_v1_tributario import aggiorna_deposito_con_audit

    from .conferme_operazioni import TTL, percorso_conferma

    def risposta(testo: str) -> dict:
        return direct_answer_payload(question, testo, query_type=_AMBITO_DEPOSITO_PTT)

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("fascicoli.leggi", "fascicoli.scrivi")):
        return risposta("Il profilo attivo non consente di aggiornare il registro PTT.")
    percorso = percorso_conferma(_AMBITO_DEPOSITO_PTT, nonce)
    try:
        proposta = json.loads(percorso.read_text(encoding="utf-8"))
        if (proposta["utente"] != str(utente.id) or proposta["studio"] != session.get("tenant_slug")
                or time.time() - proposta["creato"] > TTL):
            return risposta("La conferma non è più disponibile. Riapri la proposta.")
        if not fascicolo_accessibile(proposta["fascicolo"]):
            return risposta("Indica un fascicolo tributario visibile.")
        percorso.unlink()
    except (FileNotFoundError, ValueError):
        return risposta("La conferma non è più disponibile. Riapri la proposta.")
    try:
        voce = aggiorna_deposito_con_audit(proposta["fascicolo"], proposta["dati"])
    except (LookupError, ValueError) as exc:
        return risposta(str(exc).strip("'"))
    return risposta(f"Deposito PTT {voce['id']} registrato in IUSENTRA con stato «{voce['stato']}».")
