"""Consultazione della scheda e dello stato registrato del fascicolo."""
from __future__ import annotations

import re
from urllib.parse import quote

from .fascicolo_accesso import agenda_visibile_del_fascicolo, fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload

_RICHIESTA = re.compile(
    r"\s*(?:mostra(?:mi)?|leggi|qual [èe]|dammi)\s+(?:(?:il|la|lo|i)\s+)?"
    r"(profilo|scheda|stato|dati(?: di ruolo)?)\s+(?:del fascicolo|della pratica)"
    r"(?:\s+(.+?))?\s*[.!?]?\s*$",
    re.I,
)


_NOTE = re.compile(
    r"\s*(?:mostra(?:mi)?|leggi(?:mi)?|consulta|dammi|quali sono)\s+(?:le\s+)?"
    r"(note|annotazioni)(?:\s+operative)?\s+(?:del fascicolo|della pratica)"
    r"(?:\s+(.+?))?\s*[.!?]?\s*$",
    re.I,
)

_ARCHIVIO = re.compile(
    r"\s*(?:mostra(?:mi)?|leggi|dammi|qual [èe]|scarica|apri)\s+"
    r"(?:(?:il|la|lo|i|l['’])\s*)?"
    r"(esito(?: finale)?|definizione|dati (?:di definizione|di archivio)|contenuto (?:dello zip|dell['’]archivio)|(?:archivio )?zip)"
    r"\s+(?:del fascicolo|della pratica)(?:\s+(.+?))?\s*[.!?]?\s*$",
    re.I,
)


_PAGINA_ARCHIVIO = re.compile(r"(.*?)(?:\s+|^)pagina ([1-9][0-9]{0,8})$", re.I)
_FILE_PER_PAGINA = 40


_FILE_ARCHIVIO = re.compile(
    r"\s*(?:scarica|trova|mostra(?:mi)?)\s+(?:il\s+)?file\s+(.+?)\s+"
    r"(?:dallo zip|nello zip|dall['’]archivio|nell['’]archivio)\s+"
    r"(?:del fascicolo|della pratica)(?:\s+(.+?))?\s*[.!?]?\s*$",
    re.I,
)


def _file_archivio(contenuto: list[dict], nome: str, fid: str) -> tuple[str, list[dict]]:
    voci = {
        voce["nome"]: voce for voce in contenuto
        if not {"", ".", ".."}.intersection(voce["nome"].split("/")) and "\\" not in voce["nome"]
    }
    if "/" in nome and nome in voci:
        trovati = [nome]
    else:
        trovati = [
            voce for voce in voci if nome.casefold() == (voce if "/" in nome else voce.rsplit("/", 1)[-1]).casefold()
        ]
    if not trovati:
        return "Non ho trovato un file con questo nome nello ZIP del fascicolo.", []
    if len(trovati) > 1:
        return "Più file corrispondono. Ripeti la richiesta indicando il nome completo nello ZIP.", [
            {"type": "client_card", "title": "File corrispondenti", "fields": [
                {"label": "Nome nello ZIP", "value": voce} for voce in trovati[:40]
            ]},
        ]
    selezionato = trovati[0]
    return "Il file è disponibile nello ZIP del fascicolo.", [{
        "type": "client_card", "title": selezionato,
        "fields": [{"label": "Dimensione", "value": f'{voci[selezionato]["dimensione"]} byte'}],
        "actions": [{
            "label": "Scarica il file",
            "href": f"/fascicoli/{fid}/archivio/file/{quote(selezionato, safe='/')}",
        }],
    }]


def _blocchi_archivio(fascicolo, gestore, inventario: bool, nome_file: str = "", *, pagina: int = 1) -> tuple[str, list[dict]]:
    from flask import current_app
    from web.services.react_fascicoli_bridge import _enum_value, _etichetta_stato, _italian_dates_in_text

    archivio = fascicolo.archivio
    fid = quote(str(fascicolo.id), safe="")
    link = [{"label": "Apri Gestione fascicolo", "href": f"/fascicoli/{fid}#gestione"}]
    if not archivio:
        return "Per questo fascicolo non risultano dati di definizione o di archivio.", [
            {"type": "actions", "title": "Fascicolo", "items": link},
        ]

    campi = [
        {"label": etichetta, "value": valore}
        for etichetta, valore in (
            ("Stato", _etichetta_stato(_enum_value(fascicolo.stato))),
            ("RG", fascicolo.rg_completo),
            ("Ufficio giudiziario", fascicolo.tribunale),
            ("Esito finale", archivio.esito_finale),
            ("Motivo", archivio.motivo),
            ("Note di definizione", _italian_dates_in_text(archivio.note_archivio)),
            ("Data di archivio", _italian_dates_in_text(archivio.data_archiviazione)),
            ("Registrato da", archivio.archiviato_da),
        )
        if valore
    ]
    try:
        contenuto = gestore.contenuto_archivio(fascicolo.id) if archivio.percorso_zip else []
    except Exception:
        current_app.logger.exception("Lex non ha potuto leggere il contenuto dello ZIP")
        contenuto = []
    if nome_file:
        if not contenuto:
            return "Lo ZIP del fascicolo non è disponibile.", [{"type": "actions", "title": "Fascicolo", "items": link}]
        return _file_archivio(contenuto, nome_file, fid)
    campi.append({"label": "ZIP", "value": "Disponibile" if contenuto else "Non disponibile"})
    blocchi = [{"type": "client_card", "title": fascicolo.titolo, "fields": campi}]
    if contenuto:
        link.append({"label": "Scarica ZIP fascicolo", "href": f"/fascicoli/{fid}/archivio/scarica"})
        if inventario:
            pagine = (len(contenuto) + _FILE_PER_PAGINA - 1) // _FILE_PER_PAGINA
            if pagina > pagine:
                return f"Lo ZIP del fascicolo ha {pagine} pagine di inventario.", [
                    *blocchi, {"type": "actions", "title": "Fonti", "items": link},
                ]
            inizio = (pagina - 1) * _FILE_PER_PAGINA
            ultimo = min(inizio + _FILE_PER_PAGINA, len(contenuto))
            blocchi.append({
                "type": "client_card", "title": f"File nello ZIP ({len(contenuto)})",
                "fields": [{"label": voce["nome"], "value": f'{voce["dimensione"]} byte'} for voce in contenuto[inizio:ultimo]],
            })
            if pagine > 1:
                blocchi[-1]["fields"].append({"label": "Pagina", "value": f"{pagina} di {pagine}"})
                base = f"Mostra il contenuto dello ZIP del fascicolo id {fascicolo.id}"
                link.extend(
                    {"label": label, "prompt": f"{base} pagina {numero}"}
                    for label, numero in (("Pagina precedente", pagina - 1), ("Pagina successiva", pagina + 1))
                    if 1 <= numero <= pagine
                )
    blocchi.append({"type": "actions", "title": "Fonti", "items": link})
    return f"Dati di definizione e archivio di «{fascicolo.titolo}».", blocchi


def profilo_fascicolo_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    richiesta_note = _NOTE.fullmatch(question)
    richiesta_file = _FILE_ARCHIVIO.fullmatch(question)
    richiesta_archivio = _ARCHIVIO.fullmatch(question)
    match = richiesta_note or richiesta_file or richiesta_archivio or _RICHIESTA.fullmatch(question)
    if not match:
        return None

    from flask import g
    from web.blueprints.api_v1_react import _studio_avvocato_titolare
    from web.helpers import get_fascicoli
    from web.services.react_fascicoli_bridge import _enum_value, _etichetta_stato, _italian_dates_in_text, _profile

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="profilo_fascicolo")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Fascicoli IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fascicoli.leggi"):
        return risposta("Il profilo attivo non consente di consultare la scheda del fascicolo.")
    richiesta, riferimento = match.groups()
    pagina = 1
    if richiesta_archivio and richiesta.casefold().startswith("contenuto") and riferimento:
        suffisso = _PAGINA_ARCHIVIO.fullmatch(riferimento.strip())
        if suffisso:
            riferimento, pagina = suffisso[1], int(suffisso[2])
    riferimento = (riferimento or "").strip(' “„”«»"')
    if not riferimento and not fascicolo_id:
        return risposta("Indica il titolo, il numero interno o l’ID del fascicolo.")
    gestore = get_fascicoli()
    fascicoli = fascicoli_per_riferimento(gestore, riferimento, fascicolo_id)
    if not fascicoli:
        return risposta("Non ho trovato un fascicolo visibile con questo riferimento.")
    if len(fascicoli) != 1:
        return risposta("Più fascicoli corrispondono. Indica l’ufficio giudiziario, il numero interno o l’ID del fascicolo.")

    fascicolo = fascicoli[0]
    fid = quote(str(fascicolo.id), safe="")
    if richiesta_note:
        fonte = {"type": "actions", "title": "Fonte", "items": [
            {"label": "Apri Profilo fascicolo", "href": f"/fascicoli/{fid}#profilo"},
        ]}
        note = _italian_dates_in_text(fascicolo.note)
        if not note.strip():
            return risposta(f"«{fascicolo.titolo}» non contiene note operative.", [fonte])
        campi = [
            {"label": etichetta, "value": valore}
            for etichetta, valore in (
                ("RG", fascicolo.rg_completo),
                ("Ufficio giudiziario", fascicolo.tribunale),
                ("Note operative", note),
            )
            if valore
        ]
        return risposta(f"Note operative di «{fascicolo.titolo}».", [
            {"type": "client_card", "title": fascicolo.titolo, "fields": campi}, fonte,
        ])
    if richiesta_file:
        return risposta(*_blocchi_archivio(fascicolo, gestore, False, richiesta.strip(' “„”«»"')))
    richiesta = richiesta.casefold()
    if richiesta_archivio:
        return risposta(*_blocchi_archivio(fascicolo, gestore, richiesta.startswith("contenuto"), pagina=pagina))
    completo = richiesta in {"profilo", "scheda", "dati"}
    stato = _etichetta_stato(_enum_value(fascicolo.stato))
    campi = [{"label": "Stato della pratica", "value": stato}]
    righe_ruolo = {"Tribunale", "N. registro", "Rif. interno", "Sezione", "Giudice", "Oggetto pratica", "Codice oggetto"}
    righe = _profile(
        fascicolo,
        apps=agenda_visibile_del_fascicolo(fascicolo, utente) if completo else None,
        studio_avvocato_titolare=_studio_avvocato_titolare() if completo else "",
    )
    for riga in righe:
        label = riga["label"]
        if not completo and label not in righe_ruolo:
            continue
        if label == "Compenso pattuito" and not utente.ha_permesso("fatturazione.leggi"):
            continue
        campi.append({"label": label, "value": riga["value"]})
    if fascicolo.codice_ufficio_portale:
        campi.append({"label": "Codice ufficio giudiziario", "value": fascicolo.codice_ufficio_portale})
    if completo and fascicolo.note:
        campi.append({"label": "Note", "value": _italian_dates_in_text(fascicolo.note)})

    link = [{"label": "Apri Profilo fascicolo", "href": f"/fascicoli/{fid}#profilo"}]
    if completo and fascicolo.id_cliente:
        link.append({"label": "Apri la scheda cliente", "href": f"/clienti/{quote(str(fascicolo.id_cliente), safe='')}"})
    blocchi = [
        {"type": "client_card", "title": fascicolo.titolo, "fields": campi},
        {"type": "actions", "title": "Fonti", "items": link},
    ]
    return risposta(f"«{fascicolo.titolo}» risulta nello stato «{stato}».", blocchi)
