"""Apre l’importazione di calendario e passa l’ICS scelto all’anteprima nativa."""
from __future__ import annotations

import re

from flask import g, url_for

from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_RICHIESTA = re.compile(
    r'(?:importa|apri (?:l[’\']importazione del|l[’\']anteprima del)) '
    r'(?:un |il )?(?:calendario(?: ICS)?|file ICS|l[’\']allegato ICS)'
    r'(?: (?P<nome>"[^"\r\n]+"|“[^”\r\n]+”|«[^»\r\n]+»))?'
    r'(?: (?:in|nell[’\']) ?agenda)?', re.I,
)


def importa_calendario_http_payload(question: str, allegati: list) -> dict | None:
    richiesta = _RICHIESTA.fullmatch(question.strip().rstrip(".?!"))
    if not richiesta:
        return None

    def risposta(messaggio: str, scheda: dict | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="importa_calendario")
        if scheda is not None:
            payload["lex_unified_chat"] = {"engine": "Agenda IUSENTRA", "renderer_blocks": [scheda]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("agenda.leggi", "agenda.scrivi")):
        return risposta("Il profilo attivo non consente di importare eventi in agenda.")

    nome = (richiesta["nome"] or "").strip(' “„”«»"').casefold()
    candidati = []
    for allegato in allegati:
        if not isinstance(allegato, dict):
            continue
        file = str(allegato.get("name") or "")
        identificativo = str(allegato.get("id") or "")
        if (file.casefold().endswith(".ics") and (not nome or file.casefold() == nome)
                and re.fullmatch(r"[a-f0-9]{32}", identificativo)):
            candidati.append((file, identificativo))
    if len(candidati) > 1:
        return risposta("Sono presenti più file ICS. Indica tra virgolette il nome esatto del file.")
    if not candidati and nome:
        return risposta("Il file ICS richiesto non è disponibile nella chat. Allegalo di nuovo oppure apri l’importazione in Agenda.")
    if not candidati:
        scheda = _scheda("Importa calendario", [])
        scheda["actions"] = [{"label": "Apri importazione calendario", "href": url_for("importa_calendario")}]
        return risposta("Apri l’importazione in Agenda per scegliere il file o la sorgente del calendario.", scheda)

    file, identificativo = candidati[0]
    scheda = _scheda(file, [("Destinazione", "Agenda dello studio")])
    scheda["actions"] = [
        {"label": "Apri anteprima calendario", "kind": "agenda_import_file", "attachment_id": identificativo},
        {"label": "Mostra gli eventi in Lex", "prompt": f"Mostra gli eventi del file ICS ID {identificativo}"},
    ]
    return risposta("Apri l’anteprima per rivedere e selezionare gli eventi da importare.", scheda)


_EVENTI = re.compile(
    r"mostra gli eventi del file ICS ID ([a-f0-9]{32})(?: pagina ([1-9]\d{0,3}))?[.!?]?",
    re.I,
)
_EVENTI_PER_PAGINA = 8
_MAX_BASE64_ICS = 2_800_000


def _eventi_ics_verificati(allegati: list, identificativo: str, file_base64):
    import base64
    import binascii
    from hashlib import sha256

    from pct.ical_import import parse_ics_bytes

    allegato = next((voce for voce in allegati if isinstance(voce, dict)
                    and str(voce.get("id") or "").casefold() == identificativo
                    and str(voce.get("name") or "").casefold().endswith(".ics")), None)
    if not allegato or not isinstance(file_base64, str) or not file_base64:
        raise ValueError("Il file ICS originale non è disponibile. Allegalo di nuovo alla chat.")
    if len(file_base64) > _MAX_BASE64_ICS:
        raise ValueError("Il file è troppo grande per la consultazione in chat. Aprilo dall’importazione di Agenda.")
    try:
        raw = base64.b64decode(file_base64, validate=True)
    except (ValueError, binascii.Error):
        raise ValueError("Il file ICS ricevuto non è leggibile.")
    impronta = str(allegato.get("archive_sha256") or "").casefold()
    if sha256(raw).hexdigest() != impronta:
        raise ValueError("Il contenuto non coincide con il file ICS allegato. Allegalo di nuovo alla chat.")
    try:
        eventi = parse_ics_bytes(raw)
    except (ValueError, OverflowError):
        raise ValueError("Il file ICS non contiene un calendario leggibile.")
    return eventi


def eventi_ics_http_payload(question: str, allegati: list, file_base64) -> dict | None:
    match = _EVENTI.fullmatch(question.strip())
    if not match:
        return None

    def risposta(messaggio: str) -> dict:
        return direct_answer_payload(question, messaggio, query_type="anteprima_eventi_ics")

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("agenda.leggi"):
        return risposta("Il profilo attivo non consente di consultare gli eventi di Agenda.")
    identificativo, numero = match.groups()
    identificativo = identificativo.casefold()
    try:
        eventi = _eventi_ics_verificati(allegati, identificativo, file_base64)
    except ValueError as exc:
        return risposta(str(exc))
    if not eventi:
        return risposta("Il file ICS non contiene eventi validi.")
    pagina = int(numero or 1)
    pagine = (len(eventi) + _EVENTI_PER_PAGINA - 1) // _EVENTI_PER_PAGINA
    if pagina > pagine:
        return risposta(f"Pagina non disponibile. L’anteprima contiene {pagine} pagine.")
    inizio = (pagina - 1) * _EVENTI_PER_PAGINA
    blocchi = [_scheda(evento.titolo, [
        ("Numero evento", numero_evento), ("Inizio", evento.data_ora), ("Tutto il giorno", "Sì" if evento.tutto_giorno else "No"),
        ("Durata in minuti", "" if evento.tutto_giorno else evento.durata_minuti),
        ("Luogo", evento.luogo), ("Stato", evento.stato_ical), ("Ricorrenza", evento.rrule),
    ]) for numero_evento, evento in enumerate(eventi[inizio:inizio + _EVENTI_PER_PAGINA], start=inizio + 1)]
    azioni = []
    if utente.ha_permesso("agenda.scrivi"):
        azioni.append({"label": "Apri anteprima calendario", "kind": "agenda_import_file", "attachment_id": identificativo})
        selezione = ", ".join(str(n) for n in range(inizio + 1, min(len(eventi), inizio + _EVENTI_PER_PAGINA) + 1))
        azioni.append({
            "label": "Prepara importazione degli eventi di questa pagina",
            "prompt": f"Importa gli eventi {selezione} del file ICS ID {identificativo}",
        })
    for label, indice in (("Pagina precedente", pagina - 1), ("Pagina successiva", pagina + 1)):
        if 1 <= indice <= pagine:
            azioni.append({"label": label, "prompt": f"Mostra gli eventi del file ICS ID {identificativo} pagina {indice}"})
    if azioni:
        blocchi.append({"type": "actions", "title": "Anteprima calendario", "items": azioni})
    payload = risposta(f"Eventi nel file ICS: {len(eventi)}. Pagina {pagina} di {pagine}.")
    payload["lex_unified_chat"] = {"engine": "Agenda IUSENTRA", "renderer_blocks": blocchi}
    return payload


_IMPORTA_EVENTI = re.compile(
    r"importa gli eventi ([1-9]\d{0,3}(?: *, *[1-9]\d{0,3}){0,49}) del file ICS ID ([a-f0-9]{32})[.!?]?",
    re.I,
)
_CONFERMA_EVENTI = re.compile(r"conferma importazione eventi ICS ([a-f0-9]{24})", re.I)


def importa_eventi_ics_http_payload(question: str, allegati: list, file_base64) -> dict | None:
    richiesta = _IMPORTA_EVENTI.fullmatch(question.strip())
    conferma = _CONFERMA_EVENTI.fullmatch(question.strip())
    if not (richiesta or conferma):
        return None

    import json
    import secrets
    import time

    from flask import current_app, session
    from pct.agenda import TipoAppuntamento
    from pct.ical_import import dict_to_evento, evento_to_dict
    from web.helpers import get_agenda

    from .conferme_operazioni import TTL, crea_conferma, percorso_conferma

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="importazione_eventi_ics")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Agenda IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("agenda.leggi", "agenda.scrivi")):
        return risposta("Il profilo attivo non consente di importare eventi in agenda.")
    contesto = [str(utente.id), session.get("tenant_slug")]
    ambito = "importazione_eventi_ics"
    if conferma:
        percorso = percorso_conferma(ambito, conferma[1].casefold())
        try:
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if proposta["contesto"] != contesto or time.time() - proposta["creato"] > TTL:
                return risposta("La conferma non è più valida. Riapri la proposta.")
            percorso.unlink()
        except FileNotFoundError:
            return risposta("La conferma non è più valida. Riapri la proposta.")

        agenda = get_agenda()
        etichette = {
            "created": "Creato", "updated": "Aggiornato", "skipped": "Già allineato",
            "conflict": "Conflitto di orario", "failed": "Non importato per errore",
        }
        esiti = dict.fromkeys(etichette, 0)
        righe = []
        for dati in proposta["eventi"]:
            evento = dict_to_evento(dati)
            messaggio = ""
            appuntamento = None
            try:
                esito = agenda.upsert_da_evento_importato(
                    evento, provider="manual_generico", default_tipo=TipoAppuntamento.ALTRO, reminder_minuti=60,
                )
                codice = esito.get("outcome")
                if codice not in esiti:
                    codice = "failed"
                if codice == "conflict":
                    messaggio = esito.get("message") or ""
                elif codice in {"created", "updated", "skipped"}:
                    appuntamento = esito.get("appuntamento")
            except ValueError as exc:
                codice = "conflict"
                messaggio = str(exc)
            except Exception:
                current_app.logger.exception("Importazione di un evento ICS da Lex non riuscita")
                codice = "failed"
            esiti[codice] += 1
            riga = _scheda(evento.titolo, [
                ("Inizio", evento.data_ora), ("Esito", etichette[codice]), ("Dettaglio", messaggio),
            ])
            if appuntamento is not None:
                riga["url"] = url_for("dettaglio_appuntamento", id_app=appuntamento.id)
            righe.append(riga)
        return risposta("Importazione ICS terminata.", [
            _scheda("Esito dell’importazione", [
                ("Creati", esiti["created"]), ("Aggiornati", esiti["updated"]),
                ("Già allineati", esiti["skipped"]), ("Conflitti", esiti["conflict"]),
                ("Non importati per errore", esiti["failed"]),
            ]),
            *righe,
        ])

    try:
        eventi = _eventi_ics_verificati(allegati, richiesta[2].casefold(), file_base64)
    except ValueError as exc:
        return risposta(str(exc))
    indici = sorted({int(voce) for voce in richiesta[1].split(",")})
    if indici[-1] > len(eventi):
        return risposta("Uno o più numeri degli eventi non appartengono al file ICS. Riapri l’anteprima.")
    selezione = [eventi[indice - 1] for indice in indici]
    nonce = secrets.token_hex(12)
    crea_conferma(ambito, nonce, {
        "contesto": contesto, "creato": time.time(),
        "eventi": [evento_to_dict(evento) for evento in selezione],
    })
    blocchi = [_scheda(evento.titolo, [("Numero evento", numero), ("Inizio", evento.data_ora)])
               for numero, evento in zip(indici, selezione, strict=True)]
    blocchi.append({"type": "actions", "title": "Agenda", "items": [{
        "label": "Conferma importazione eventi", "kind": "mutation", "requires_confirmation": True,
        "prompt": f"Conferma importazione eventi ICS {nonce}",
    }]})
    return risposta(f"Conferma l’importazione di {len(selezione)} eventi in Agenda.", blocchi)
