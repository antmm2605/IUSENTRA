"""Entrata di Lex per l'analisi di un estratto conto in Prima nota."""
from __future__ import annotations

import json
import re
import secrets
import time
from hashlib import sha256

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma

from .formatting.ui_payloads import direct_answer_payload

_RICHIESTA = re.compile(
    r"(?:analizza (?:l['’])?estratto conto|(?:mostra(?:mi)?|consulta|apri) "
    r"(?:la |le proposte (?:di |della )?)?riconciliazione bancaria"
    r"|(?:mostra(?:mi)?|esamina) (?:la )?riga bancaria [a-z0-9_-]+)"
    r"(?: in prima nota)?",
    re.I,
)


_FILE = re.compile(
    r"analizza (?:l['’])?estratto conto documento id ([a-z0-9_-]+) del fascicolo id ([a-z0-9_-]+)"
    r"(?: pagina ([1-9]\d{0,4}))?", re.I,
)

_CONFERMA = re.compile(r"conferma abbinamento estratto conto ([a-f0-9]{24})", re.I)
_AMBITO = "abbinamento_estratto_conto"


def riconciliazione_bancaria_http_payload(question: str) -> dict | None:
    domanda = question.strip().rstrip(".!?").rstrip()
    file = _FILE.fullmatch(domanda)
    conferma = _CONFERMA.fullmatch(domanda)
    if not (file or conferma or _RICHIESTA.fullmatch(domanda)):
        return None

    from flask import g

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(f"fatturazione.{azione}") for azione in ("leggi", "scrivi")):
        return direct_answer_payload(
            question, "Il profilo attivo non consente di analizzare estratti conto in Prima nota.",
            query_type="riconciliazione_bancaria",
        )
    if file or conferma:
        return _analizza_csv_archiviato(question, file, conferma)
    payload = direct_answer_payload(
        question, "Carica il CSV nel pannello Riconciliazione bancaria. Dopo l’analisi puoi chiedere a Lex le proposte nella stessa pagina.",
        query_type="riconciliazione_bancaria",
    )
    payload["lex_unified_chat"] = {"engine": "Prima nota IUSENTRA", "renderer_blocks": [{
        "type": "actions", "title": "Estratto conto",
        "items": [{"label": "Apri la riconciliazione bancaria", "href": "/prima-nota#riconciliazione-bancaria"}],
    }]}
    return payload

def _analizza_csv_archiviato(question: str, file: re.Match | None, conferma: re.Match | None) -> dict:
    from pathlib import PurePath

    from flask import current_app, g, session
    from pct.document_crypto import decrypt_doc
    from pct.formatting import format_euro_it
    from web.bootstrap.fascicoli_document_helpers import percorso_documento_lettura
    from web.helpers import get_fascicoli
    from web.services.clienti_visibilita import cliente_visibile
    from web.services.prima_nota_analisi_bancaria import analizza_estratto
    from .fascicolo_accesso import fascicolo_accessibile, fascicoli_per_riferimento

    def risposta(testo, blocchi=()):
        payload = direct_answer_payload(question, testo, query_type="riconciliazione_bancaria")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Prima nota IUSENTRA", "renderer_blocks": blocchi}
        return payload

    if not g.utente_corrente.ha_permesso("fascicoli.leggi"):
        return risposta("Il profilo attivo non consente di consultare il fascicolo.")
    studio = session.get("tenant_slug")
    utente = str(g.utente_corrente.id)
    if conferma:
        conferma_path = percorso_conferma(_AMBITO, conferma[1].casefold())
        try:
            proposta = json.loads(conferma_path.read_text(encoding="utf-8"))
            if (proposta["utente"] != utente or proposta["studio"] != studio
                    or time.time() - proposta["creato"] > TTL):
                return risposta("La conferma non è più valida. Riapri l’analisi.")
        except FileNotFoundError:
            return risposta("La conferma non è più valida. Riapri l’analisi.")
        did, fid = proposta["documento"], proposta["fascicolo"]
        pagina_raw = None
    else:
        did, fid, pagina_raw = file.groups()
    gestore = get_fascicoli()
    fascicoli = fascicoli_per_riferimento(gestore, f"id {fid}")
    if len(fascicoli) != 1:
        return risposta("Il fascicolo richiesto non è disponibile.")
    documento = next((doc for doc in fascicoli[0].documenti if str(doc.id) == did), None)
    if not documento or PurePath(documento.nome).suffix.casefold() not in {".csv", ".txt"}:
        return risposta("Indica un estratto conto CSV archiviato nel fascicolo.")
    runtime = current_app.extensions["core_runtime"]
    def movimento_visibile(movimento):
        return (
            (not movimento.cliente_id or cliente_visibile(movimento.cliente_id))
            and (not movimento.fascicolo_id or fascicolo_accessibile(movimento.fascicolo_id))
        )

    limite = 2 * 1024 * 1024
    try:
        with percorso_documento_lettura(gestore, fid, did).open("rb") as sorgente:
            grezzo = sorgente.read(limite + 4097)
        if len(grezzo) > limite + 4096:
            return risposta("Il file supera il limite di 2 MB.")
        dati = decrypt_doc(grezzo)
        if len(dati) > limite:
            return risposta("Il file supera il limite di 2 MB.")
        impronta = sha256(dati).hexdigest()
        if conferma and impronta != proposta["impronta"]:
            return risposta("L’estratto conto è cambiato. Riapri l’analisi.")
        registro = runtime["get_prima_nota"]()
        analisi = analizza_estratto(dati, registro, movimento_visibile=movimento_visibile)
    except ValueError as exc:
        return risposta(str(exc))
    except OSError:
        return risposta("L’estratto conto archiviato non è leggibile.")
    proposte = analisi["proposte"]
    if conferma:
        riga, candidato = proposta["riga"], proposta["movimento"]
        corrisponde = any(
            voce["riga"] == riga and (
                (candidato is None and voce["tipo"] == "nuovo_movimento")
                or (candidato is not None and voce["tipo"] in {"abbinamento", "ambiguo"}
                    and candidato in ([voce["movimento"]] if voce["movimento"] else voce["candidati"]))
            )
            for voce in proposte
        )
        if not corrisponde:
            return risposta("La proposta non è più disponibile. Riapri l’analisi.")
        try:
            conferma_path.unlink()
            if candidato is None:
                verso = riga["verso"]
                movimento = registro.registra_da_riga(
                    riga_estratto_id=riga["id"], data=riga["data"], tipo=verso,
                    importo=abs(riga["importo"]),
                    categoria="altri_incassi" if verso == "INCASSO" else "altri_pagamenti",
                    causale=(riga["descrizione"] or "Da estratto conto")[:240], metodo="banca",
                    creato_da=g.utente_corrente.username,
                )
            else:
                movimento = registro.marca_riconciliato(
                    candidato["id"], riga_estratto_id=riga["id"], importo_riga=riga["importo"],
                    verso_riga=riga["verso"],
                )
        except FileNotFoundError:
            return risposta("La conferma non è più valida. Riapri l’analisi.")
        except (ValueError, KeyError) as exc:
            return risposta(str(exc))
        if registro.write_protocol["persistentCommands"]:
            registro.confirm_audit(movimento.id)
        elif audit := runtime.get("audit"):
            evento = "prima_nota.registrato_da_banca" if candidato is None else "prima_nota.riconciliato"
            audit(evento, "prima_nota", movimento.id, dettagli=f"riga={riga['id']}")
        return risposta("Movimento bancario registrato e riconciliato." if candidato is None
                        else "Movimento riconciliato con l’estratto conto.")
    if audit := runtime.get("audit"):
        audit("prima_nota.riconciliazione_analisi", "prima_nota", did,
              dettagli=f"{len(proposte)} righe, {len(analisi['avvisi'])} avvisi")
    pagina = int(pagina_raw or 1)
    pagine = (len(proposte) + 7) // 8
    if pagina > pagine:
        return risposta(f"Le proposte sono disponibili in {pagine} pagine.")
    tipi = {"abbinamento": "Abbinamento proposto", "ambiguo": "Più candidati", "nuovo_movimento": "Nuovo movimento",
            "gia_riconciliato": "Già riconciliato", "verifica_necessaria": "Da verificare in Prima nota"}
    blocchi = []
    for proposta in proposte[(pagina - 1) * 8:pagina * 8]:
        riga = proposta["riga"]
        campi = [("ID riga", riga["id"]), ("Data", riga["data"]), ("Verso", riga["verso"]),
                 ("Importo", format_euro_it(riga["importo"])), ("Esito", tipi.get(proposta["tipo"], proposta["tipo"]))]
        movimenti = [proposta["movimento"]] if proposta["movimento"] else proposta["candidati"]
        campi.extend(("Movimento candidato", " · ".join(filter(None, (
            movimento.get("id"), movimento.get("data"), movimento.get("causale"),
        )))) for movimento in movimenti)
        azioni_riga = []
        candidati = movimenti if proposta["tipo"] in {"abbinamento", "ambiguo"} else []
        if proposta["tipo"] == "nuovo_movimento":
            candidati = [None]
            campi.append(("Categoria proposta", "Altri incassi" if riga["verso"] == "INCASSO" else "Altri pagamenti"))
        for movimento in candidati:
            nonce = secrets.token_hex(12)
            crea_conferma(_AMBITO, nonce, {"documento": did, "fascicolo": fid, "impronta": impronta,
                                           "riga": riga, "movimento": movimento, "studio": studio,
                                           "utente": utente, "creato": time.time()})
            etichetta = (f"Conferma con {movimento.get('causale') or movimento['id']}" if movimento
                         else "Conferma la registrazione in Prima nota")
            azioni_riga.append({"label": etichetta,
                                "kind": "mutation", "requires_confirmation": True,
                                "prompt": f"Conferma abbinamento estratto conto {nonce}"})
        blocchi.append({"type": "client_card", "title": riga["descrizione"] or riga["id"],
                       "actions": azioni_riga, "fields": [{"label": label, "value": valore} for label, valore in campi if valore]})
    if analisi["avvisi"]:
        blocchi.append({"type": "document_text", "title": "Avvisi dell’estratto conto",
                       "text": "\n".join(analisi["avvisi"][:50])})
    azioni = [{"label": "Apri la riconciliazione bancaria", "href": "/prima-nota#riconciliazione-bancaria"}]
    for etichetta, numero in (("Pagina precedente", pagina - 1), ("Pagina successiva", pagina + 1)):
        if 1 <= numero <= pagine:
            azioni.append({"label": etichetta,
                           "prompt": f"Analizza l’estratto conto documento id {did} del fascicolo id {fid} pagina {numero}"})
    blocchi.append({"type": "actions", "title": "Prima nota", "items": azioni})
    return risposta(f"Analizzate {len(proposte)} righe di «{documento.nome}». Pagina {pagina} di {pagine}.", blocchi)
