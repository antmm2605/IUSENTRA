"""Consultazione dell'ultimo riscontro del fascicolo dal registro di cancelleria."""
from __future__ import annotations

import re
from urllib.parse import quote

from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload

_RICHIESTA = re.compile(
    r"\s*(?:elenca(?:mi)?|mostra(?:mi)?|leggi|quali sono)\s+(?:(?:il|le|lo|gli)\s+)?"
    r"(?:(stato del|variazioni dal|variazioni del|eventi dal|eventi del)\s+)?registro di cancelleria"
    r"\s+(?:del fascicolo|della pratica)"
    r"(?:\s+(?!pagina\s+[1-9]\d{0,4}\s*[.!?]?\s*$)(.+?))?"
    r"(?:\s+pagina ([1-9]\d{0,4}))?\s*[.!?]?\s*$",
    re.I,
)
_PER_PAGINA = 8


def registro_cancelleria_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    match = _RICHIESTA.fullmatch(question)
    if not match:
        return None

    from flask import current_app, g
    from web.helpers import get_fascicoli
    from web.services.polisweb_fascicolo_sync import stato_registro_cancelleria

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="registro_cancelleria")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Registro di cancelleria IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fascicoli.leggi"):
        return risposta("Il profilo attivo non consente di consultare il registro associato al fascicolo.")
    vista, riferimento, pagina_raw = match.groups()
    eventi = (vista or "").casefold().startswith("eventi")
    riferimento = (riferimento or "").strip(' “„”«»"')
    if not riferimento and not fascicolo_id:
        return risposta("Indica il titolo, il numero interno o l’ID del fascicolo.")
    gestore = get_fascicoli()
    fascicoli = fascicoli_per_riferimento(gestore, riferimento, fascicolo_id)
    if not fascicoli:
        return risposta("Non ho trovato un fascicolo visibile con questo riferimento.")
    if len(fascicoli) != 1:
        return risposta("Più fascicoli corrispondono. Indica il numero interno o l’ID del fascicolo.")

    fascicolo = fascicoli[0]
    fonte = {"type": "actions", "title": "Fonte", "items": [{
        "label": "Apri Servizi telematici nel fascicolo",
        "href": f"/fascicoli/{quote(str(fascicolo.id), safe='')}#telematico",
    }]}
    if fascicolo.numero_rg and fascicolo.anno_rg and (fascicolo.tribunale or fascicolo.codice_ufficio_portale):
        fonte["items"].append({
            "label": "Verifica con PolisWeb",
            "prompt": f"Verifica il fascicolo id {fascicolo.id} con PolisWeb",
        })
    try:
        stato = stato_registro_cancelleria(gestore, fascicolo, limite=20 if eventi else None, includi_eventi=eventi)
    except Exception:
        current_app.logger.exception("Lettura del registro di cancelleria tramite Lex non riuscita")
        return risposta("Lo storico del registro di cancelleria non è disponibile.", [fonte])

    campi = [{"label": label, "value": valore} for label, valore in (
        ("Ufficio giudiziario", fascicolo.tribunale or fascicolo.codice_ufficio_portale),
        ("RG", fascicolo.rg_completo),
        ("Ultimo allineamento registrato", stato["lastSyncAt"] or "Nessuno registrato"),
        ("Stato allineamento", stato["syncStatus"].replace("_", " ")),
        ("Monitoraggio", "Attivo" if stato["monitorato"] else "Nessuna lettura conservata"),
    ) if valore]
    scheda = {"type": "client_card", "title": fascicolo.titolo, "fields": campi}
    fonte["items"].append({
        "label": "Mostra variazioni registrate" if eventi else "Mostra eventi dell’ultima lettura",
        "prompt": f"Mostra {'le variazioni dal' if eventi else 'gli eventi del'} registro di cancelleria del fascicolo id {fascicolo.id}",
    })
    differenze = [voce for voce in stato["eventi" if eventi else "differenze"] if isinstance(voce, dict) and voce.get("messaggio")]
    if not differenze:
        return risposta("L’ultima lettura non contiene eventi datati." if eventi else "Non risultano variazioni registrate per questo fascicolo.", [scheda, fonte])
    pagina = int(pagina_raw or 1)
    totale = (len(differenze) + _PER_PAGINA - 1) // _PER_PAGINA
    if pagina > totale:
        return risposta(f"Il registro è disponibile in {totale} pagine per questa vista.", [scheda, fonte])
    primo = (pagina - 1) * _PER_PAGINA
    blocchi = [scheda]
    for voce in differenze[primo:primo + _PER_PAGINA]:
        campi = [{"label": label, "value": voce[chiave]} for chiave, label in (
            ("rilevataIl", "Rilevata il"), ("dataPrecedente", "Data precedente"), ("dataCorrente", "Data evento" if eventi else "Data corrente"),
        ) if voce.get(chiave)]
        blocchi.append({"type": "client_card", "title": voce["messaggio"], "fields": campi})
    etichetta_vista = "Eventi dell’ultima lettura" if eventi else "Variazioni registrate"
    testo = f"{etichetta_vista} {len(differenze)}. Pagina {pagina} di {totale}."
    for etichetta, destinazione in (("Pagina precedente", pagina - 1), ("Pagina successiva", pagina + 1)):
        if 1 <= destinazione <= totale:
            fonte["items"].append({
                "label": etichetta,
                "prompt": f"Mostra {'gli eventi del' if eventi else 'le variazioni dal'} registro di cancelleria del fascicolo id {fascicolo.id} pagina {destinazione}",
            })
    return risposta(testo, [*blocchi, fonte])


_AGGIORNA = re.compile(
    r'(?:aggiorna|sincronizza) (?:il )?fascicolo(?: id (?P<id>[a-z0-9_-]+))?'
    r' (?:dal registro(?: di cancelleria)?|da polisweb)', re.I,
)
_CONFERMA_AGGIORNAMENTO = re.compile(r'conferma aggiornamento registro ([a-f0-9]{24})', re.I)
_AMBITO_AGGIORNAMENTO = "aggiornamento_registro"


def _revisione_registro(fascicolo) -> list:
    return [str(getattr(fascicolo, campo, "") or "") for campo in (
        "numero_rg", "anno_rg", "tribunale", "codice_ufficio_portale", "registro_portale",
        "tipo_registro", "id_fascicolo_portale", "id_dfa", "sub_procedimento", "ruolo_polisweb",
        "servizio_pst", "last_sync_at",
    )]


def aggiorna_registro_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    testo = question.strip().rstrip(".?!")
    richiesta = _AGGIORNA.fullmatch(testo)
    conferma = _CONFERMA_AGGIORNAMENTO.fullmatch(testo)
    if not richiesta and not conferma:
        return None

    import json
    import secrets
    import time

    from flask import current_app, g, session
    from pct.pec_case_identity import _case_role
    from web.helpers import get_fascicoli
    from web.services.security_redaction import redact_exception_details
    from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
    from .http_depositi_portale import _scheda

    def risposta(messaggio: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="aggiornamento_registro")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Registro di cancelleria IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fascicoli.scrivi"):
        return risposta("Il profilo attivo non consente di aggiornare il fascicolo dal registro.")
    runtime = current_app.extensions.get("polisweb_aggiornamento_registro")
    try:
        if conferma:
            percorso = percorso_conferma(_AMBITO_AGGIORNAMENTO, conferma[1].casefold())
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta["utente"] != str(utente.id) or proposta["studio"] != session.get("tenant_slug")
                    or time.time() - proposta["creato"] > TTL):
                return risposta("La conferma non è più valida. Riapri la proposta.")
            fascicolo_id = proposta["fascicolo"]
        else:
            fascicolo_id = richiesta["id"] or fascicolo_id
        if not fascicolo_id:
            return risposta("Apri il fascicolo o indica il suo ID per aggiornare il registro.")
        fascicoli = fascicoli_per_riferimento(get_fascicoli(), "", fascicolo_id)
        if not fascicoli:
            return risposta("Il fascicolo indicato non è accessibile con il profilo attivo.")
        fascicolo = fascicoli[0]
        sede = fascicolo.tribunale or fascicolo.codice_ufficio_portale
        ruolo = _case_role(fascicolo)
        if not sede or not ruolo:
            return risposta("Per aggiornare il registro servono ufficio giudiziario, numero e anno di R.G.")
        azione = {"type": "actions", "title": "Registro di cancelleria", "items": [{
            "label": "Apri Servizi telematici nel fascicolo",
            "href": f"/fascicoli/{quote(str(fascicolo.id), safe='')}#telematico",
        }]}
        if not runtime or runtime["canale"]() != "reale":
            return risposta("La consultazione richiede la smart card nel percorso assistito o un certificato dello studio configurato sul server.", [azione])

        revisione = _revisione_registro(fascicolo)
        if conferma:
            if proposta["revisione"] != revisione:
                return risposta("Il fascicolo o l’ultimo allineamento è cambiato. Riapri la proposta.", [azione])
            percorso.unlink()
            esito = runtime["aggiorna"](fascicolo_id, utente.username)
            if not esito.get("ok"):
                return risposta(redact_exception_details(esito.get("message") or "Aggiornamento non completato."), [azione])
            scheda = _scheda(fascicolo.titolo, [
                ("Ultimo allineamento", esito.get("last_sync_at")), ("Stato", esito.get("sync_status")),
                ("Voci di deposito registrate", esito.get("depositi_importati")),
                ("Proposte di scadenza", esito.get("proposte_scadenze")),
            ])
            return risposta("Aggiornamento dal registro completato.", [scheda, azione])

        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO_AGGIORNAMENTO, nonce, {
            "creato": time.time(), "utente": str(utente.id), "studio": session.get("tenant_slug"),
            "fascicolo": fascicolo_id, "revisione": revisione,
        })
        scheda = _scheda(fascicolo.titolo, [
            ("Ufficio giudiziario", sede), ("R.G.", f"{ruolo[0]}/{ruolo[1]}"),
            ("Registro", fascicolo.registro_portale or fascicolo.tipo_registro), ("Subprocedimento", fascicolo.sub_procedimento),
        ])
        scheda["actions"] = [{
            "label": "Conferma aggiornamento registro", "kind": "mutation", "requires_confirmation": True,
            "prompt": f"Conferma aggiornamento registro {nonce}",
        }]
        return risposta("Conferma la consultazione PolisWeb e l’aggiornamento del fascicolo con i dati acquisiti.", [scheda, azione])
    except FileNotFoundError:
        return risposta("La conferma non è più valida. Riapri la proposta.")
    except Exception:
        current_app.logger.exception("Aggiornamento PolisWeb tramite Lex non riuscito")
        return risposta("L’aggiornamento dal registro non è riuscito.")


_VERIFICA_LIVE = re.compile(
    r'(?:verifica|riscontra) (?:il )?fascicolo'
    r'(?: id (?P<id>[a-z0-9_-]+)| rg (?P<numero>[0-9]{1,9})/(?P<anno>[0-9]{4})'
    r'(?: (?:presso |ufficio(?: giudiziario)? )(?P<ufficio>[^;\n]{1,160}?))?'
    r'(?:;\s*registro (?P<registro>[^;\n]{1,80}?))?'
    r'(?:;\s*sub(?:-)?procedimento (?P<subprocedimento>[^;\n]{1,80}?))?)?'
    r'(?: documento id (?:(?P<ministeriale>ministeriale) )?(?P<documento>[a-z0-9_:/.-]+)'
    r'(?: con impronta (?P<impronta>[a-f0-9]{64}))?)? (?:su|con) polisweb', re.I,
)


_FONTE_RISCONTRO_SENTENZA = r"(?:l[’'])?(?:ufficio giudiziario|polisweb|il registro di cancelleria)"
_VERIFICA_SENTENZA_CORRENTE = re.compile(
    r"(?:verifica(?:la|mela)?|riscontra(?:la)?)"
    rf"(?: (?:questa|la) sentenza)? (?:con|presso|su) {_FONTE_RISCONTRO_SENTENZA}",
    re.I,
)
_VERIFICA_SENTENZA_IDENTIFICATA = re.compile(
    r"(?:verifica|riscontra) (?:la )?sentenza (?P<riferimento>.+?)(?: pagina (?P<pagina>[1-9]\d{0,4}))?"
    rf" (?:con|presso|su) {_FONTE_RISCONTRO_SENTENZA}",
    re.I,
)
_PAGINA_ELENCO_SENTENZE = re.compile(
    r"Elenca le sentenze (?P<tipo>archiviate|allegate) (?P<riferimento>del fascicolo id [a-z0-9_-]+ pagina [1-9]\d{0,4})",
    re.I,
)


def _azioni_selezione_riscontro(selezione: dict) -> None:
    for blocco in selezione.get("lex_unified_chat", {}).get("renderer_blocks", []):
        for azione in (*blocco.get("actions", []), *blocco.get("items", [])):
            if not isinstance(azione, dict):
                continue
            prompt = azione.get("prompt") or ""
            if prompt.startswith("Mostra la sentenza "):
                azione["prompt"] = f"Verifica la {prompt.removeprefix('Mostra la ')} con PolisWeb"
                if azione.get("label") == "Mostra il PDF":
                    azione["label"] = "Verifica con PolisWeb"
            elif pagina := _PAGINA_ELENCO_SENTENZE.fullmatch(prompt):
                allegata = " allegata" if pagina["tipo"].casefold() == "allegate" else ""
                azione["prompt"] = f"Verifica la sentenza{allegata} {pagina['riferimento']} con PolisWeb"


def verifica_sentenza_corrente_http_payload(question: str, riferimento: object, precedente: str = "") -> dict | None:
    testo = question.strip().rstrip(".?!")
    richiesta = _VERIFICA_SENTENZA_IDENTIFICATA.fullmatch(testo)
    corrente = _VERIFICA_SENTENZA_CORRENTE.fullmatch(testo)
    precedente_verifica = None if richiesta or corrente else _VERIFICA_SENTENZA_IDENTIFICATA.fullmatch(
        precedente.strip().rstrip(".?!"),
    )
    if not (richiesta or corrente or precedente_verifica):
        return None

    from .http_sentenza_cliente import (
        _RISPOSTA_UFFICIO, chiarisci_rg_sentenza, riferimento_sentenza_cliente, riferimento_sentenza_fascicolo,
        riferimento_sentenza_pec_selezionata, riferimento_sentenza_selezionata, sentenza_cliente_http_payload,
    )

    scelta_ufficio = bool(precedente_verifica and _RISPOSTA_UFFICIO.fullmatch(question.strip()))
    if precedente_verifica and not scelta_ufficio:
        return None
    if identificata := richiesta or precedente_verifica:
        domanda_sentenza = f"Mostra la sentenza {identificata['riferimento']}"
        if chiarimento := chiarisci_rg_sentenza(domanda_sentenza):
            return direct_answer_payload(question, chiarimento["answer"], query_type="verifica_polisweb")
        identificazione = (riferimento_sentenza_cliente(question, domanda_sentenza) if scelta_ufficio
                           else riferimento_sentenza_cliente(domanda_sentenza))
        pagina = int(identificata["pagina"] or 0)
        if identificazione and not pagina:
            selezione = sentenza_cliente_http_payload(question, *identificazione)
        elif not scelta_ufficio and (pratica := riferimento_sentenza_fascicolo(domanda_sentenza)):
            nome_fascicolo, _, solo_allegati = pratica
            opzioni = {"pagina_elenco": pagina} if pagina else {}
            selezione = sentenza_cliente_http_payload(
                question, riferimento_fascicolo=nome_fascicolo, solo_allegati=solo_allegati, **opzioni,
            )
        elif not pagina and (documento := riferimento_sentenza_selezionata(domanda_sentenza)):
            fid, did, _, impronta = documento
            selezione = sentenza_cliente_http_payload(
                question, fascicolo_id=fid, documento_id=did, impronta_documento=impronta,
            )
        elif not pagina and (allegato := riferimento_sentenza_pec_selezionata(domanda_sentenza)):
            fid, impronta, _ = allegato
            selezione = sentenza_cliente_http_payload(question, fascicolo_id=fid, impronta_allegato=impronta)
        else:
            return direct_answer_payload(
                question, "Indica il cliente, il numero di R.G., l’anno e l’ufficio giudiziario della sentenza oppure il fascicolo.",
                query_type="verifica_polisweb",
            )
        if not (riferimento := selezione.get("riferimento_sentenza")):
            _azioni_selezione_riscontro(selezione)
            return selezione

    if isinstance(riferimento, str) and len(riferimento) <= 300:
        candidato = f"Mostra la {riferimento}"
        if sentenza := riferimento_sentenza_selezionata(candidato):
            fascicolo, documento, _, impronta = sentenza
            if impronta:
                return verifica_registro_http_payload(
                    f"Verifica il fascicolo id {fascicolo} documento id {documento} con impronta {impronta} con PolisWeb",
                    domanda_originale=question,
                )
        if allegato := riferimento_sentenza_pec_selezionata(candidato):
            from web.helpers import get_fascicoli
            from .http_sentenza_cliente import _sentenze

            fid, impronta, _ = allegato
            esito_allegato = sentenza_cliente_http_payload(
                question, fascicolo_id=fid, impronta_allegato=impronta,
            )
            if esito_allegato.get("riferimento_sentenza") != riferimento:
                return direct_answer_payload(question, esito_allegato["answer"], query_type="verifica_polisweb")

            pratiche = fascicoli_per_riferimento(get_fascicoli(), "", fid)
            copie = [
                str(doc.id) for _, doc in _sentenze(pratiche)
                if str(doc.id_documento_portale or "").strip()
                and str(doc.hash_contenuto_sha256 or "").casefold() == impronta
            ]
            documento = f" documento id {copie[0]} con impronta {impronta}" if len(copie) == 1 else ""
            riscontro = verifica_registro_http_payload(
                f"Verifica il fascicolo id {fid}{documento} con PolisWeb", domanda_originale=question,
            )
            if riscontro and not documento:
                riscontro["answer"] += (
                    " Questo riscontro riguarda il fascicolo. Per confrontare i byte dell’allegato serve"
                    " una copia archiviata con lo stesso SHA-256 e un identificativo PolisWeb univoco."
                )
            return riscontro
    return direct_answer_payload(
        question, "Apri o sintetizza la sentenza indicando cliente, R.G. e ufficio giudiziario, poi chiedi il riscontro.",
        query_type="verifica_polisweb",
    )


def verifica_registro_http_payload(
    question: str, fascicolo_id: str = "", *, domanda_originale: str = "",
) -> dict | None:
    richiesta = _VERIFICA_LIVE.fullmatch(question.strip().rstrip(".?!"))
    if not richiesta:
        return None

    from flask import current_app, g
    from pct.formatting import format_datetime_it
    from web.helpers import get_clienti, get_fascicoli
    from web.services.clienti_visibilita import loader_clienti_visibili
    from web.services.polisweb_fascicolo_sync import verifica_fascicolo_nel_registro
    from .http_depositi_portale import _scheda
    from .http_sentenza_cliente import _fascicoli_per_rg, _righe_catalogo_pst, _sentenze, fascicoli_per_registro

    def risposta(messaggio: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(domanda_originale or question, messaggio, query_type="verifica_polisweb")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "PolisWeb IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fascicoli.leggi"):
        return risposta("Il profilo attivo non consente di consultare il fascicolo tramite PolisWeb.")
    fid = richiesta["id"] or fascicolo_id
    numero, anno = richiesta["numero"], richiesta["anno"]
    if not fid and not numero:
        return risposta("Apri il fascicolo o indica il suo ID oppure RG, anno e ufficio giudiziario.")
    try:
        gestore = get_fascicoli()
        if numero:
            candidati = fascicoli_per_riferimento(gestore, f"RG {numero}/{anno}")
            ufficio = (richiesta["ufficio"] or "").strip()
            _, fascicoli = _fascicoli_per_rg(candidati, int(numero), int(anno), ufficio)
            registro = richiesta["registro"] or ""
            subprocedimento = richiesta["subprocedimento"] or ""
            if registro or subprocedimento:
                fascicoli = fascicoli_per_registro(fascicoli, registro, subprocedimento)
                if not fascicoli:
                    return risposta("Nessun fascicolo visibile corrisponde al registro o al subprocedimento indicato.")
            if len(fascicoli) > 1:
                messaggio = (
                    "Più fascicoli visibili hanno questo RG e ufficio. Scegli il fascicolo."
                    if ufficio else
                    "Più fascicoli visibili hanno questo RG. Indica anche l’ufficio giudiziario o scegli il fascicolo."
                )
                prefisso = "ministeriale " if richiesta["ministeriale"] else ""
                documento = f" documento id {prefisso}{richiesta['documento']}" if richiesta["documento"] else ""
                if richiesta["impronta"]:
                    documento += f" con impronta {richiesta['impronta']}"
                opzioni = [{
                    "label": " · ".join(filter(None, (
                        voce.tribunale or voce.codice_ufficio_portale, voce.numero, voce.titolo,
                        voce.registro_portale or voce.tipo_registro,
                        f"Subprocedimento {voce.sub_procedimento}" if voce.sub_procedimento else "",
                    ))),
                    "prompt": f"Verifica il fascicolo id {voce.id}{documento} con PolisWeb",
                } for voce in fascicoli]
                return risposta(messaggio, [{"type": "actions", "title": "Fascicoli corrispondenti", "items": opzioni}])
        else:
            fascicoli = fascicoli_per_riferimento(gestore, "", fid)
        if not fascicoli:
            return risposta("Il fascicolo indicato non è accessibile con il profilo attivo.")
        fascicolo = fascicoli[0]
        id_portale = ""
        id_archivio = ""
        if richiesta["ministeriale"]:
            from pct.pec_case_identity import _case_role

            if richiesta["impronta"]:
                return risposta("Per verificare l’impronta apri una copia archiviata nel fascicolo.")
            ruolo = _case_role(fascicolo)
            if ruolo:
                numero_rg, anno_rg = map(int, ruolo)
                corrispondenze = {
                    str(riga["id_documento"]).strip()
                    for _, riga in _righe_catalogo_pst(fascicolo, numero_rg, anno_rg)
                    if str(riga.get("id_documento") or "").strip().casefold() == richiesta["documento"].casefold()
                }
                if len(corrispondenze) == 1:
                    id_portale = corrispondenze.pop()
            if not id_portale:
                return risposta("L’identificativo ministeriale non risulta nel catalogo acquisito per il fascicolo indicato.")
        elif richiesta["documento"]:
            documenti = [doc for _, doc in _sentenze(fascicoli) if str(doc.id).casefold() == richiesta["documento"].casefold()]
            if len(documenti) != 1:
                return risposta("La sentenza indicata non è disponibile nel fascicolo.")
            id_archivio = str(documenti[0].id)
            id_portale = str(documenti[0].id_documento_portale or "").strip()
        impronta = (richiesta["impronta"] or "").casefold()
        impronta_pdf = ""
        if id_archivio:
            from hashlib import sha256
            from pct.document_crypto import decrypt_doc
            from web.bootstrap.fascicoli_document_helpers import percorso_documento_lettura
            from web.services.document_ocr_documento import MAX_DOCUMENTO_BYTES

            try:
                percorso = percorso_documento_lettura(gestore, fascicolo.id, id_archivio)
                if percorso.stat().st_size <= MAX_DOCUMENTO_BYTES:
                    dati = decrypt_doc(percorso.read_bytes())
                    if dati.startswith(b"%PDF-"):
                        impronta_pdf = sha256(dati).hexdigest()
            except (OSError, KeyError, ValueError):
                if impronta:
                    return risposta("Il PDF archiviato non è disponibile. Riapri la sentenza prima del riscontro con PolisWeb.")
            if impronta and impronta != impronta_pdf:
                return risposta("Il PDF della sentenza è cambiato o non è leggibile. Riapri la sentenza prima del riscontro con PolisWeb.")
        azione = {"type": "actions", "title": "PolisWeb", "items": [{
            "label": "Apri Servizi telematici nel fascicolo",
            "href": f"/fascicoli/{quote(str(fascicolo.id), safe='')}#telematico",
        }]}
        runtime = current_app.extensions.get("polisweb_aggiornamento_registro")
        cliente = loader_clienti_visibili(get_clienti)().get(fascicolo.id_cliente) if fascicolo.id_cliente else None
        esito = verifica_fascicolo_nel_registro(
            fascicolo, auth_mode=runtime["canale"]() if runtime else "", documento_portale=id_portale, cliente=cliente,
        )
        senza_id_documento = bool(id_archivio and not id_portale)
        confronto_pdf = (
            "Identificativo PolisWeb del PDF assente. È possibile riscontrare i dati del fascicolo."
            if senza_id_documento else "Confronto dei byte non eseguito" if id_portale else ""
        )
        if richiesta["ministeriale"]:
            confronto_pdf = "Per confrontare il PDF occorre prima acquisire la copia nel fascicolo."
        if not esito["ok"]:
            if esito.get("requires_local_signer"):
                azione["items"].insert(0, {
                    "label": "Verifica il fascicolo con smart card" if senza_id_documento else "Verifica con smart card",
                    "href": _url_verifica_assistita(
                        fascicolo, id_portale, id_archivio if id_portale else "", impronta_pdf if id_portale else "",
                    ),
                })
            stato_remoto = "Da completare con smart card" if esito.get("requires_local_signer") else "Non confermato"
            scheda = _scheda("Riscontro remoto PolisWeb", [
                ("Stato", stato_remoto),
                ("Ufficio registrato nel fascicolo", fascicolo.tribunale or fascicolo.codice_ufficio_portale),
                ("R.G. nel fascicolo", fascicolo.rg_completo),
                ("Contenuto PDF", confronto_pdf),
                ("SHA-256 del PDF archiviato", impronta_pdf),
            ])
            return risposta(esito["message"], [scheda, azione])
        messaggio = "PolisWeb ha restituito un fascicolo corrispondente."
        riscontro = ""
        if id_portale:
            occorrenze = esito.get("occorrenze_documento", 0)
            stato_documento = esito.get("riscontro_documento")
            if stato_documento == "catalogo_non_disponibile":
                riscontro = "Catalogo di PolisWeb non disponibile per il confronto"
                messaggio += " La verifica del documento rimane da completare."
            elif stato_documento == "discordante":
                riscontro = "Identificativo trovato con metadati del fascicolo discordanti"
            elif stato_documento == "deposito_discordante":
                riscontro = "Identificativo trovato con dati di deposito discordanti dal catalogo acquisito"
            elif stato_documento == "metadati":
                riscontro = "Identificativo, numero e anno R.G. coincidono nel catalogo"
            elif occorrenze == 1:
                riscontro = "Una voce con l’identificativo ministeriale richiesto"
            elif occorrenze > 1:
                riscontro = "Più voci con lo stesso identificativo"
            else:
                riscontro = "Identificativo assente nel catalogo restituito"
            if stato_documento in {"discordante", "deposito_discordante"}:
                messaggio += " Il documento presenta dati discordanti e il PDF non è stato confrontato."
            elif stato_documento != "catalogo_non_disponibile" and occorrenze != 1:
                messaggio += " Per questo documento il catalogo non ha restituito una corrispondenza univoca."
        if (impronta_pdf and esito.get("occorrenze_documento") == 1
                and esito.get("riscontro_documento") in {"metadati", "identificativo"}):
            azione["items"].insert(0, {
                "label": "Confronta il PDF archiviato con l’originale ministeriale",
                "href": _url_verifica_assistita(fascicolo, id_portale, id_archivio, impronta_pdf),
            })
        cliente_registro = {
            "identificativo": "Identificativo fiscale della parte coincidente",
            "nominativo": "Nominativo della parte coincidente",
            "non_disponibile": "Riscontro anagrafico non disponibile",
        }.get(esito.get("riscontro_cliente"), "")
        dati_documento = esito.get("metadati_documento") or {}
        scheda = _scheda("Consultazione PolisWeb", [
            ("Consultato il", format_datetime_it(esito["consultato_il"], include_timezone=True)),
            ("R.G.", f'{esito["numero"]}/{esito["anno"]}'), ("Ufficio giudiziario", esito["ufficio"]),
            ("Codice ufficio", esito["codice_ufficio"]), ("Registro", esito["registro"]),
            ("Subprocedimento", esito.get("sub_procedimento")),
            ("ID fascicolo sul portale", esito["id_fascicolo"]),
            ("Riscontro del cliente nel registro", cliente_registro),
            ("ID documento sul portale", id_portale), ("Riscontro del documento nel catalogo", riscontro),
            ("Nome nel catalogo", dati_documento.get("nome")), ("Tipo nel catalogo", dati_documento.get("tipo")),
            ("Data deposito restituita", dati_documento.get("deposito")),
            ("ID deposito restituito", dati_documento.get("id_deposito")),
            ("Contenuto PDF", confronto_pdf),
            ("SHA-256 del PDF archiviato", impronta_pdf),
        ])
        return risposta(messaggio, [scheda, azione])
    except Exception:
        current_app.logger.exception("Consultazione PolisWeb tramite Lex non riuscita")
        return risposta("La consultazione del registro non è riuscita.")

def _url_verifica_assistita(fascicolo, id_portale: str, id_archivio: str = "", impronta: str = "") -> str:
    from flask import url_for
    from pct.pec_case_identity import _case_role
    from pct.polisWeb import chiave_registro_polisweb

    numero, anno = _case_role(fascicolo)
    parametri = {
        "fascicolo_id": fascicolo.id, "numero": numero, "anno": anno, "verifica_pst": "1",
        "ufficio": fascicolo.tribunale or fascicolo.codice_ufficio_portale,
        "ufficio_codice": fascicolo.codice_ufficio_portale,
        "registro_portale": chiave_registro_polisweb(fascicolo.registro_portale or fascicolo.tipo_registro),
        "id_fascicolo_portale": fascicolo.id_fascicolo_portale, "id_dfa": fascicolo.id_dfa,
        "sub_procedimento": fascicolo.sub_procedimento, "servizio_pst": fascicolo.servizio_pst,
        "ruolo_polisweb": fascicolo.ruolo_polisweb, "id_documento": id_portale,
        "id_documento_archiviato": id_archivio, "impronta_documento_archiviato": impronta,
    }
    return url_for("portale_acquisizione_wizard", portale="pst", _anchor="wizard-acquisizione", **{
        chiave: valore for chiave, valore in parametri.items() if valore
    })
