"""Catalogo e archivio delle pratiche contrattuali dello studio."""
from __future__ import annotations

import json
import re
import secrets
import time
from urllib.parse import quote

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicolo_accessibile
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_CATALOGO = re.compile(r"(?:mostra(?:mi)?|consulta|elenca) (?:il )?catalogo (?:dei )?contratti(?: area ([a-z0-9_-]+))?[.!?]?", re.I)
_FAMIGLIA = re.compile(r"(?:mostra(?:mi)?|consulta) (?:la )?famiglia contrattuale id ([a-z0-9_-]{1,80})[.!?]?", re.I)
_ARCHIVIO = re.compile(r"(?:mostra(?:mi)?|consulta|elenca) (?:le )?pratiche contrattuali(?: pagina ([1-9]\d{0,4}))?[.!?]?", re.I)
_PRATICA = re.compile(r"(?:mostra(?:mi)?|consulta) (?:la )?pratica contrattuale id ([a-z0-9_-]{1,40})[.!?]?", re.I)
_STORICO = re.compile(
    r"(?:mostra(?:mi)?|consulta) (?:lo )?storico della pratica contrattuale id ([a-z0-9_-]{1,40})"
    r"(?: pagina ([1-9]\d{0,4}))?[.!?]?", re.I,
)
_VERSIONE = re.compile(
    r"mostra (?:la )?versione ([1-9]\d?) della pratica contrattuale id ([a-z0-9_-]{1,40})"
    r" con revisione ([a-f0-9]{64})[.!?]?", re.I,
)
_BOZZA = re.compile(
    r"(?:mostra(?:mi)?|leggi|consulta) (?:la )?bozza della pratica contrattuale id ([a-z0-9_-]{1,40})[.!?]?",
    re.I,
)
_NUOVA = re.compile(
    r"crea (?:una )?pratica contrattuale (?:con )?modello ([a-z0-9_-]{1,80})"
    r"(?: nel fascicolo id ([a-z0-9_-]{1,80}))?(?:;\s*titolo:\s*(.+?))?[.!?]?", re.I,
)
_CONFERMA = re.compile(r"conferma nuova pratica contrattuale ([a-f0-9]{24})[.!?]?", re.I)
_AMBITO = "nuova_pratica_contrattuale"
_QUESTIONARIO = re.compile(
    r"(?:mostra(?:mi)?|consulta) (?:il )?questionario della pratica contrattuale id ([a-z0-9_-]{1,40})[.!?]?", re.I,
)
_RISPONDI = re.compile(
    r"rispondi al questionario della pratica contrattuale id ([a-z0-9_-]{1,40})\s*;\s*(.+)", re.I | re.S,
)
_VALUTAZIONE = re.compile(
    r"registra (?:la )?valutazione del punto ([a-z0-9_-]+) della pratica contrattuale id ([a-z0-9_-]{1,40})"
    r"\s*;\s*nota:\s*(.+)", re.I | re.S,
)
_STATO_PRATICA = re.compile(
    r"cambia lo stato della pratica contrattuale id ([a-z0-9_-]{1,40}) a ([a-z_]+)[.!?]?", re.I,
)
_PARTE = re.compile(
    r"(?:compila|modifica) (?:la )?parte ([ab]) della pratica contrattuale id ([a-z0-9_-]{1,40})\s*;\s*(.+)", re.I | re.S,
)
_CAMPI_PARTE = {
    "nome": "Nome o denominazione", "codice_fiscale": "Codice fiscale o partita IVA",
    "sede": "Sede o residenza", "pec": "PEC", "rappresentante": "Rappresentante",
}
_COMPILA = re.compile(r"(?:compila|modifica) (?:la )?bozza della pratica contrattuale id ([a-z0-9_-]{1,40})\s*;\s*(.+)", re.I | re.S)
_CONFERMA_COMPILA = re.compile(r"conferma (?:compilazione|cambio stato) contratto ([a-f0-9]{24})[.!?]?", re.I)
_AMBITO_COMPILA = "compila_pratica_contrattuale"
_SALVA = re.compile(r"salva (?:la )?bozza della pratica contrattuale id ([a-z0-9_-]{1,40}) nel fascicolo[.!?]?", re.I)
_CONFERMA_SALVA = re.compile(r"conferma salvataggio contratto ([a-f0-9]{24})[.!?]?", re.I)
_AMBITO_SALVA = "salva_bozza_contratto"
_ELIMINA = re.compile(r"elimina (?:la )?pratica contrattuale id ([a-z0-9_-]{1,40})[.!?]?", re.I)
_CONFERMA_ELIMINA = re.compile(r"conferma eliminazione pratica contrattuale ([a-f0-9]{24})[.!?]?", re.I)
_AMBITO_ELIMINA = "elimina_pratica_contrattuale"
_PAGINA = 8


def contratti_studio_http_payload(question: str) -> dict | None:
    testo = question.strip()
    catalogo = _CATALOGO.fullmatch(testo)
    famiglia = _FAMIGLIA.fullmatch(testo)
    archivio = _ARCHIVIO.fullmatch(testo)
    pratica = _PRATICA.fullmatch(testo)
    anteprima = _BOZZA.fullmatch(testo)
    storico = _STORICO.fullmatch(testo)
    versione = _VERSIONE.fullmatch(testo)
    nuova = _NUOVA.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo)
    questionario = _QUESTIONARIO.fullmatch(testo)
    rispondi = _RISPONDI.fullmatch(testo)
    compila = _COMPILA.fullmatch(testo)
    parte = _PARTE.fullmatch(testo)
    stato_pratica = _STATO_PRATICA.fullmatch(testo)
    valutazione = _VALUTAZIONE.fullmatch(testo)
    conferma_compila = _CONFERMA_COMPILA.fullmatch(testo)
    salva = _SALVA.fullmatch(testo)
    conferma_salva = _CONFERMA_SALVA.fullmatch(testo)
    elimina = _ELIMINA.fullmatch(testo)
    conferma_elimina = _CONFERMA_ELIMINA.fullmatch(testo)
    if not (catalogo or famiglia or archivio or pratica or anteprima or storico or versione or nuova or conferma or questionario or rispondi or compila or parte or stato_pratica or valutazione or conferma_compila or salva or conferma_salva or elimina or conferma_elimina):
        return None

    from flask import current_app, g, session
    from web.blueprints import api_v1_contratti as nativo
    from web.services.contratti_runtime import archivio as apri_archivio, bozza_pratica

    fonte = {"type": "actions", "items": [{"label": "Apri Contratti", "href": "/contratti"}]}

    def risposta(messaggio, blocchi=None):
        payload = direct_answer_payload(question, messaggio, query_type="contratti_studio")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Contratti IUSENTRA", "renderer_blocks": [*blocchi, fonte] if fonte not in blocchi else blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fascicoli.leggi"):
        return risposta("Il profilo attivo non consente di consultare i contratti.")

    if salva or conferma_salva or elimina or conferma_elimina:
        if not utente.ha_permesso("fascicoli.scrivi"):
            return risposta("Il profilo attivo non consente questa operazione sulla pratica contrattuale.", [fonte])
        return _operazione_pratica(
            risposta, utente, [str(utente.id), session.get("tenant_slug")], salva or elimina,
            conferma_salva or conferma_elimina, elimina=bool(elimina or conferma_elimina),
        )

    if compila or parte or rispondi or stato_pratica or valutazione or conferma_compila:
        if not utente.ha_permesso("fascicoli.scrivi"):
            return risposta("Il profilo attivo non consente di compilare pratiche contrattuali.", [fonte])
        return _compila_contratto(risposta, utente, [str(utente.id), session.get("tenant_slug")], compila or parte or rispondi or stato_pratica or valutazione, conferma_compila,
                                 questionario=bool(rispondi), cambio_stato=bool(stato_pratica), valutazione=bool(valutazione), parte=bool(parte))

    if nuova or conferma:
        if not utente.ha_permesso("fascicoli.scrivi"):
            return risposta("Il profilo attivo non consente di creare pratiche contrattuali.", [fonte])
        contesto = [str(utente.id), session.get("tenant_slug")]
        if conferma:
            percorso = percorso_conferma(_AMBITO, conferma[1].casefold())
            try:
                proposta = json.loads(percorso.read_text(encoding="utf-8"))
                if proposta["contesto"] != contesto or time.time() - proposta["creato"] > TTL:
                    return risposta("La conferma non è più valida.", [fonte])
                dati = proposta["dati"]
                if not _accesso_pratica(dati["fascicolo_id"], utente):
                    return risposta("Il fascicolo indicato non è disponibile.", [fonte])
                percorso.unlink()
            except FileNotFoundError:
                return risposta("La conferma non è più disponibile.", [fonte])
            esito = current_app.make_response(nativo.nuova_pratica(dati_lex=dati)).get_json() or {}
            if not esito.get("ok"):
                return risposta(esito.get("message") or "La pratica non è stata creata.", [fonte])
            voce = esito["pratica"]
            scheda = _scheda_pratica(voce)
            scheda["actions"] = [{"label": "Mostra la pratica", "prompt": f"Mostra pratica contrattuale ID {voce['id']}"}]
            return risposta("Pratica contrattuale creata.", [scheda])

        codice, fid, titolo = nuova.groups()
        fid = fid or ""
        if not _accesso_pratica(fid, utente):
            return risposta("Indica un fascicolo accessibile per creare la pratica.", [fonte])
        esito = current_app.make_response(nativo.dettaglio(codice.casefold())).get_json() or {}
        if not esito.get("ok"):
            return risposta("Il modello richiesto non è disponibile.", [fonte])
        voce = esito["contratto"]
        titolo = (titolo or voce["nome"]).strip()
        if not titolo or len(titolo) > 200:
            return risposta("Indica un titolo da 1 a 200 caratteri.", [fonte])
        dati = {"titolo": titolo, "contratto_id": voce["id"], "fascicolo_id": fid}
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {"contesto": contesto, "creato": time.time(), "dati": dati})
        scheda = _scheda(titolo, [("Modello", voce["nome"]), ("ID fascicolo", fid)])
        scheda["actions"] = [{
            "label": "Conferma nuova pratica contrattuale", "prompt": f"Conferma nuova pratica contrattuale {nonce}",
        }]
        return risposta("Verifica il modello e il fascicolo prima di creare la pratica.", [scheda])

    if catalogo:
        dati = current_app.make_response(nativo.catalogo()).get_json() or {}
        if not dati.get("ok"):
            return risposta("Il catalogo dei contratti non è disponibile.", [fonte])
        codice = (catalogo[1] or "").casefold()
        if not codice:
            aree = [{"label": area["titolo"], "prompt": f"Mostra catalogo contratti area {area['id']}"}
                    for area in dati["aree"]]
            return risposta(f"Catalogo dei contratti. Famiglie censite {dati['totale']}.", [
                _scheda("Catalogo contratti", [("Ricognizione", dati["data_ricognizione"]), ("Stato", dati["stato_verifica"])]),
                {"type": "actions", "items": aree},
            ])
        area = next((riga for riga in dati["aree"] if riga["id"] == codice), None)
        if area is None:
            return risposta("L’area indicata non è presente nel catalogo.", [fonte])
        azioni = [{"label": voce["nome"], "prompt": f"Mostra famiglia contrattuale ID {voce['id']}"} for voce in area["voci"]]
        return risposta(area["titolo"], [{"type": "actions", "items": azioni}])

    if famiglia:
        esito = current_app.make_response(nativo.dettaglio(famiglia[1].casefold()))
        dati = esito.get_json() or {}
        if not dati.get("ok"):
            return risposta("La famiglia contrattuale non è disponibile.", [fonte])
        voce = dati["contratto"]
        scheda = _scheda(voce["nome"], [
            ("ID", voce["id"]), ("Area", voce["area"]), ("Forma", voce["forma"]),
            ("Qualificazione", voce["qualificazione"]), ("Note del catalogo", voce.get("note")),
            ("Riferimenti del catalogo", ", ".join(voce["riferimenti"])),
        ])
        clausole = _scheda("Clausole del modello", [(riga["titolo"], riga["norma"]) for riga in dati["clausole"]])
        return risposta("Scheda del catalogo contratti.", [scheda, clausole])

    def visibile(voce):
        return _accesso_pratica(voce.get("fascicolo_id"), utente)

    try:
        registro = apri_archivio()
        if pratica or anteprima or questionario or storico or versione:
            identificativo = versione[2] if versione else (pratica or anteprima or questionario or storico)[1]
            voce = registro.pratica(identificativo)
            if not visibile(voce):
                return risposta("La pratica contrattuale non è disponibile.", [fonte])
            if storico or versione:
                return _storico_contratto(risposta, utente, voce, storico, versione)
            if questionario:
                return risposta("Questionario e valutazione del compilatore.", _blocchi_questionario(voce))
            if anteprima:
                return risposta("Anteprima della bozza contrattuale.", _blocchi_bozza(bozza_pratica(voce), voce["id"]))
            scheda = _scheda_pratica(voce)
            scheda["actions"] = [{
                "label": "Mostra la bozza", "prompt": f"Mostra la bozza della pratica contrattuale ID {voce['id']}",
            }, {
                "label": "Mostra il questionario", "prompt": f"Mostra il questionario della pratica contrattuale ID {voce['id']}",
            }]
            scheda["actions"].append({
                "label": "Mostra lo storico", "prompt": f"Mostra lo storico della pratica contrattuale ID {voce['id']}",
            })
            return risposta("Pratica contrattuale dello studio.", [scheda])
        voci = [voce for voce in registro.elenco() if visibile(voce)]
    except LookupError:
        return risposta("La pratica contrattuale non è disponibile.", [fonte])
    except Exception:
        current_app.logger.exception("Lettura archivio contratti da Lex non riuscita")
        return risposta("L’archivio dei contratti non è disponibile.", [fonte])

    pagina = int(archivio[1] or 1)
    pagine = max(1, (len(voci) + _PAGINA - 1) // _PAGINA)
    if pagina > pagine:
        return risposta(f"Ultima pagina disponibile {pagine}.", [fonte])
    schede = []
    primo = (pagina - 1) * _PAGINA
    for voce in voci[primo:primo + _PAGINA]:
        scheda = _scheda_pratica(voce)
        scheda["actions"] = [{"label": "Mostra la pratica", "prompt": f"Mostra pratica contrattuale ID {voce['id']}"}]
        schede.append(scheda)
    if pagina < pagine:
        fonte["items"].append({"label": "Pagina successiva", "prompt": f"Mostra pratiche contrattuali pagina {pagina + 1}"})
    return risposta(f"Pratiche contrattuali {len(voci)}. Pagina {pagina} di {pagine}.", schede or [fonte])


def _scheda_pratica(voce):
    return _scheda(voce["titolo"], [(etichetta, voce.get(chiave)) for etichetta, chiave in (
        ("ID", "id"), ("Modello", "contratto_nome"), ("Stato", "stato"),
        ("Fascicolo", "fascicolo_id"), ("Cliente", "cliente"),
        ("Aggiornata il", "aggiornata_il"), ("Note", "note"),
    )])


def _accesso_pratica(fid, utente):
    return bool(fascicolo_accessibile(fid)) if fid else utente.ha_permesso("clienti.leggi")


def _blocchi_bozza(bozza, pid):
    nota = bozza["nota_avvocato"]
    elementi = [bozza["luogo_data"], *(voce["testo"] for voce in bozza["comparenti"]), *bozza["premesse"]]
    elementi.extend(f"Art. {voce['numero']} — {voce['titolo']}\n{voce['testo']}" for voce in bozza["articoli"])
    if bozza["firme"]:
        elementi.append("Firme\n" + "\n".join(bozza["firme"]))
    if bozza["allegati"]:
        elementi.append("Allegati\n" + "\n".join(bozza["allegati"]))
    scheda = _scheda("Dati della bozza", [
        ("Forma indicata", nota["forma"]), ("Pronta per la redazione", "Sì" if bozza["pronta"] else "No"),
        ("Campi da completare", ", ".join(bozza["da_completare"])),
        ("Nota del compilatore", nota["avvertenza"]),
    ])
    if pid:
        base = f"/api/v1/ui/contratti/pratiche/{pid}"
        scheda["actions"] = [
            {"label": "Scarica la bozza DOCX", "href": f"{base}/bozza.docx"},
            {"label": "Scarica la nota DOCX", "href": f"{base}/nota.docx"},
        ]
    return [scheda, {"type": "document_text", "title": bozza["titolo"], "text": "\n\n".join(elementi)}]


def _compila_contratto(risposta, utente, contesto, richiesta, conferma, *, questionario=False, cambio_stato=False, valutazione=False, parte=False):
    from flask import current_app
    from pct.contratti.archivio import STATI, revisione_pratica
    from pct.contratti.bozza import campi_richiesti, ruoli
    from web.blueprints import api_v1_contratti as nativo
    from web.services.contratti_runtime import archivio

    try:
        registro = archivio()
        if conferma:
            percorso = percorso_conferma(_AMBITO_COMPILA, conferma[1].casefold())
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if proposta["contesto"] != contesto or time.time() - proposta["creato"] > TTL:
                return risposta("La conferma non è più valida.")
            voce = registro.pratica(proposta["id"])
            if not _accesso_pratica(voce.get("fascicolo_id"), utente):
                return risposta("La pratica contrattuale non è disponibile.")
            percorso.unlink()
            esito = current_app.make_response(nativo.aggiorna_pratica(
                voce["id"], dati_lex=proposta.get("aggiornamento") or {"dati": proposta["dati"]}, revisione_attesa=proposta["revisione"],
            )).get_json() or {}
            if not esito.get("ok"):
                return risposta(esito.get("message") or "La bozza non è stata aggiornata.")
            if "stato" in proposta.get("aggiornamento", {}):
                return risposta("Stato della pratica contrattuale aggiornato.", [_scheda_pratica(esito["pratica"])])
            if "decisioni" in proposta.get("aggiornamento", {}):
                return risposta("Valutazione registrata nella pratica contrattuale.", _blocchi_questionario(esito["pratica"]))
            if "fatti" in proposta.get("aggiornamento", {}):
                return risposta("Risposte del questionario aggiornate.", _blocchi_questionario(esito["pratica"]))
            return risposta("Campi della bozza aggiornati.", [{"type": "actions", "items": [{
                "label": "Mostra la bozza", "prompt": f"Mostra la bozza della pratica contrattuale ID {voce['id']}",
            }]}])

        voce = registro.pratica(richiesta[2] if valutazione or parte else richiesta[1])
        if not _accesso_pratica(voce.get("fascicolo_id"), utente):
            return risposta("La pratica contrattuale non è disponibile.")
        if cambio_stato:
            stato = richiesta[2].casefold()
            if stato not in STATI:
                return risposta("Stato non riconosciuto. Stati disponibili: " + ", ".join(STATI) + ".")
            if stato == voce["stato"]:
                return risposta("La pratica è già nello stato richiesto.")
            nonce = secrets.token_hex(12)
            crea_conferma(_AMBITO_COMPILA, nonce, {
                "contesto": contesto, "creato": time.time(), "id": voce["id"],
                "revisione": revisione_pratica(voce), "aggiornamento": {"stato": stato},
            })
            scheda = _scheda(voce["titolo"], [("Stato attuale", voce["stato"]), ("Nuovo stato", stato)])
            scheda["actions"] = [{
                "label": "Conferma cambio stato contratto", "prompt": f"Conferma cambio stato contratto {nonce}",
            }]
            return risposta("Verifica lo stato scelto prima di confermare.", [scheda])
        if voce["stato"] not in {"bozza", "in_revisione"}:
            return risposta("Apri una pratica in bozza o in revisione per compilare i campi.")
        if valutazione:
            from pct.contratti.selezione import valuta

            esito = valuta(voce["contratto_id"], voce.get("fatti") or {})
            codice = richiesta[1].casefold()
            punto = next((punto for punto in esito["punti_avvocato"] if punto["id"] == codice), None)
            if punto is None:
                return risposta("Il punto indicato non è presente nella valutazione attuale.")
            nota = richiesta[3].strip()
            if not nota or len(nota) > 4000:
                return risposta("Indica una nota per il punto da valutare.")
            decisioni = {**(voce.get("decisioni") or {}), codice: {"valutato": True, "nota": nota}}
            nonce = secrets.token_hex(12)
            crea_conferma(_AMBITO_COMPILA, nonce, {
                "contesto": contesto, "creato": time.time(), "id": voce["id"],
                "revisione": revisione_pratica(voce), "aggiornamento": {"decisioni": decisioni},
            })
            scheda = _scheda(voce["titolo"], [("Punto", codice), ("Controllo", punto["messaggio"]), ("Nota", nota)])
            scheda["actions"] = [{
                "label": "Conferma valutazione", "prompt": f"Conferma compilazione contratto {nonce}",
            }]
            return risposta("Verifica il punto e la nota prima di registrare la valutazione.", [scheda])
        domande = {domanda.id: domanda for domanda in _domande_pratica(voce)} if questionario else {}
        schema = ({chiave: domanda.testo for chiave, domanda in domande.items()} if questionario else
                  {campo["id"]: campo["etichetta"] for campo in campi_richiesti(voce["contratto_id"])})
        if parte:
            schema = _CAMPI_PARTE
        aggiornamenti = {}
        for campo_richiesto in richiesta[3 if parte else 2].split(";"):
            chiave, separatore, valore = campo_richiesto.partition(":")
            chiave, valore = chiave.strip().casefold(), valore.strip()
            limite = 300 if parte else 4000
            if not separatore or chiave not in schema or chiave in aggiornamenti or not valore or len(valore) > limite:
                return risposta("Usa codici distinti del modello nel formato «codice: valore», separati da punto e virgola.",
                                [_scheda("Campi del modello", list(schema.items()))])
            aggiornamenti[chiave] = valore
        if questionario:
            try:
                fatti = {chiave: _risposta_questionario(domande[chiave], valore) for chiave, valore in aggiornamenti.items()}
            except ValueError as exc:
                return risposta(str(exc))
            aggiornamento = {"fatti": {**(voce.get("fatti") or {}), **fatti}}
        elif parte:
            indice = 0 if richiesta[1].casefold() == "a" else 1
            dati = voce.get("dati") or {}
            parti = list(dati.get("parti") or [])
            parti += [{} for _ in range(max(0, 2 - len(parti)))]
            parti[indice] = {**parti[indice], **aggiornamenti}
            aggiornamento = {"dati": {**dati, "parti": parti}}
        else:
            dati = voce.get("dati") or {}
            aggiornamento = {"dati": {**dati, "campi": {**(dati.get("campi") or {}), **aggiornamenti}}}
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO_COMPILA, nonce, {
            "contesto": contesto, "creato": time.time(), "id": voce["id"],
            "revisione": revisione_pratica(voce), "aggiornamento": aggiornamento,
        })
        campi_scheda = [(schema[k], valore) for k, valore in aggiornamenti.items()]
        if parte:
            campi_scheda.insert(0, ("Ruolo", ruoli(voce["contratto_id"])[indice]))
        scheda = _scheda(voce["titolo"], campi_scheda)
        scheda["actions"] = [{
            "label": "Conferma compilazione contratto", "prompt": f"Conferma compilazione contratto {nonce}",
        }]
        return risposta("Verifica i valori prima di aggiornare la bozza.", [scheda])
    except FileNotFoundError:
        return risposta("La conferma non è più disponibile.")
    except LookupError:
        return risposta("La pratica contrattuale non è disponibile.")


def _operazione_pratica(risposta, utente, contesto, richiesta, conferma, *, elimina):
    from flask import current_app
    from pct.contratti.archivio import revisione_pratica
    from web.blueprints import api_v1_contratti as nativo
    from web.services.contratti_runtime import archivio, nome_file

    ambito = _AMBITO_ELIMINA if elimina else _AMBITO_SALVA
    try:
        if conferma:
            percorso = percorso_conferma(ambito, conferma[1].casefold())
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if proposta["contesto"] != contesto or time.time() - proposta["creato"] > TTL:
                return risposta("La conferma non è più valida.")
            if not (elimina and _accesso_pratica(proposta["fascicolo"], utente) or fascicolo_accessibile(proposta["fascicolo"])):
                return risposta("Il fascicolo indicato non è disponibile.")
            percorso.unlink()
            operazione = nativo.elimina_pratica if elimina else nativo.salva_nel_fascicolo
            esito = current_app.make_response(operazione(
                proposta["id"], revisione_attesa=proposta["revisione"],
            )).get_json() or {}
            if not esito.get("ok"):
                return risposta(esito.get("message") or "La bozza non è stata archiviata.")
            if elimina:
                return risposta("Pratica contrattuale eliminata.")
            doc = esito["documento"]
            fid, did = (quote(str(doc[k]), safe="") for k in ("fascicolo_id", "documento_id"))
            return risposta("Bozza contrattuale salvata nel fascicolo.", [{"type": "actions", "items": [{
                "label": "Apri il documento archiviato", "href": f"/fascicoli/{fid}/documenti/{did}/visualizza",
            }]}])

        voce = archivio().pratica(richiesta[1])
        fid = voce.get("fascicolo_id")
        if not (elimina and _accesso_pratica(fid, utente) or fascicolo_accessibile(fid)):
            return risposta("Collega un fascicolo accessibile alla pratica contrattuale.")
        nonce = secrets.token_hex(12)
        crea_conferma(ambito, nonce, {
            "contesto": contesto, "creato": time.time(), "id": voce["id"],
            "fascicolo": fid, "revisione": revisione_pratica(voce),
        })
        if elimina:
            scheda = _scheda_pratica(voce)
            scheda["actions"] = [{
                "label": "Conferma eliminazione pratica contrattuale",
                "prompt": f"Conferma eliminazione pratica contrattuale {nonce}",
            }]
            return risposta("Verifica la pratica selezionata prima di confermare l’eliminazione.", [scheda])
        scheda = _scheda(voce["titolo"], [
            ("ID fascicolo", fid), ("Stato", voce["stato"]), ("Documento", nome_file(voce, f"_{voce['stato']}")),
        ])
        scheda["actions"] = [{
            "label": "Conferma salvataggio contratto", "prompt": f"Conferma salvataggio contratto {nonce}",
        }]
        return risposta("Verifica il documento e il fascicolo prima di archiviare la bozza.", [scheda])
    except FileNotFoundError:
        return risposta("La conferma non è più disponibile.")
    except LookupError:
        return risposta("La pratica contrattuale non è disponibile.")


def _domande_pratica(voce):
    from pct.contratti.catalogo import domande_comuni, famiglia

    return (*famiglia(voce["contratto_id"]).domande, *domande_comuni())


def _risposta_questionario(domanda, valore):
    normalizzato = valore.casefold()
    if domanda.tipo == "si_no" and normalizzato in {"sì", "si", "no"}:
        return normalizzato != "no"
    if domanda.tipo == "scelta":
        opzione = next((opzione for opzione in domanda.opzioni if opzione.casefold() == normalizzato), None)
        if opzione is not None:
            return opzione
    if domanda.tipo == "numero" and re.fullmatch(r"[+-]?[0-9]{1,12}(?:[.,][0-9]{1,6})?", valore):
        return float(valore.replace(",", "."))
    raise ValueError(f"Risposta non valida per {domanda.id}. Consulta il questionario del modello.")


def _blocchi_questionario(voce):
    from pct.contratti.selezione import valuta

    fatti = voce.get("fatti") or {}
    esito = valuta(voce["contratto_id"], fatti)
    domande = []
    for domanda in _domande_pratica(voce):
        valore = fatti.get(domanda.id)
        risposta = ("Sì" if valore else "No") if isinstance(valore, bool) else valore
        if risposta is None:
            risposta = ", ".join(domanda.opzioni) or ("Sì o no" if domanda.tipo == "si_no" else "Numero")
        domande.append((f"{domanda.id} · {domanda.testo}", risposta))
    indicatori = _scheda("Valutazione del compilatore", [
        ("Domande aperte", len(esito["domande_aperte"])), ("Controlli sospesi", len(esito["controlli_sospesi"])),
        ("Controlli bloccanti", len(esito["bloccanti"])), ("Punti da valutare", len(esito["punti_avvocato"])),
    ])
    blocchi = [indicatori, _scheda("Domande e risposte", domande)]
    decisioni = voce.get("decisioni") or {}
    for punto in esito["punti_avvocato"]:
        decisione = decisioni.get(punto["id"]) or {}
        blocchi.append(_scheda("Punto da valutare", [
            ("ID", punto["id"]), ("Controllo del compilatore", punto["messaggio"]),
            ("Valutato", "Sì" if decisione.get("valutato") else "No"), ("Nota", decisione.get("nota")),
        ]))
    return blocchi


def _storico_contratto(risposta, utente, voce, storico, versione):
    from pct.contratti.archivio import revisione_pratica
    from web.services.contratti_runtime import bozza_pratica

    visibili = [riga for riga in voce.get("storico", [])
                if _accesso_pratica(riga["versione"].get("fascicolo_id"), utente)]
    revisione = revisione_pratica(voce)
    if versione:
        if versione[3].casefold() != revisione:
            return risposta("Lo storico è cambiato. Riapri l’elenco delle versioni.")
        numero = int(versione[1])
        if numero > len(visibili):
            return risposta("La versione indicata non è disponibile.")
        riga = visibili[numero - 1]
        precedente = {**voce, **riga["versione"]}
        testata = _scheda(f"Versione {numero}", [
            ("Titolo", precedente["titolo"]), ("Stato", precedente["stato"]),
            ("Registrata il", riga["il"]), ("Operatore", riga.get("autore")),
        ])
        return risposta("Versione storica della bozza contrattuale.", [testata, *_blocchi_bozza(bozza_pratica(precedente), None)])

    if not visibili:
        return risposta("La pratica non ha versioni precedenti consultabili.")
    pagina = int(storico[2] or 1)
    pagine = (len(visibili) + _PAGINA - 1) // _PAGINA
    if pagina > pagine:
        return risposta(f"Ultima pagina disponibile {pagine}.")
    primo = (pagina - 1) * _PAGINA
    azioni = [{"label": f"Versione {numero} · {riga['il']}",
               "prompt": f"Mostra la versione {numero} della pratica contrattuale ID {voce['id']} con revisione {revisione}"}
              for numero, riga in enumerate(visibili[primo:primo + _PAGINA], start=primo + 1)]
    if pagina < pagine:
        azioni.append({"label": "Pagina successiva",
                       "prompt": f"Mostra lo storico della pratica contrattuale ID {voce['id']} pagina {pagina + 1}"})
    return risposta(f"Versioni precedenti {len(visibili)}. Pagina {pagina} di {pagine}.",
                    [{"type": "actions", "items": azioni}])
