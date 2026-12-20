"""Viste amministrative di sola lettura tramite gli endpoint del gestionale."""
from __future__ import annotations

import re

from flask import current_app

from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_VISTE = (
    (r"(?:mostra|consulta|leggi) (?:il )?riepilogo (?:di |dell[’'])?amministrazione",
     "amministrazione_page", "Amministrazione", "/amministrazione"),
    (r"(?:mostra|consulta|leggi|verifica) (?:la )?prontezza (?:del )?prodotto",
     "amministrazione_product_readiness", "Prontezza prodotto", "/amministrazione?tab=prontezza-prodotto"),
    (r"(?:mostra|consulta|verifica|controlla) (?:la )?(?:consistenza|coerenza) (?:dei )?dati(?: dello studio)?",
     "amministrazione_data_consistency", "Coerenza dati", "/amministrazione?tab=consistenza-dati"),
)
_STATO_PRONTEZZA = (
    ("Funzioni censite", "total"), ("Verificate", "verified"), ("Parziali", "partial"),
    ("Da verificare", "pending"), ("Bloccate", "blocked"),
)

_PRONTEZZA_DETTAGLIO = re.compile(
    r'(?:mostra|consulta|verifica) (?:la )?prontezza (?:della funzione|di) "?([^"]+?)"?', re.I,
)

_MODULI_AMMINISTRAZIONE = re.compile(
    r"(?:mostra|elenca|consulta) (?:i )?moduli (?:di |dell[’'])?amministrazione"
    r'(?: (operativi|protetti))?', re.I,
)

_PERMESSI_CATEGORIA = re.compile(
    r'(?:mostra|elenca|consulta) (?:i )?permessi della categoria "?([^"]+?)"?', re.I,
)

_COERENZA_AREA = re.compile(
    r'(?:mostra|consulta|verifica|controlla) (?:la )?(?:coerenza|consistenza) (?:dei )?dati'
    r""" (?:per|dell[’']area) "?([^"]+?)"?""", re.I,
)

_EVENTI = re.compile(
    r'(?:mostra|elenca|consulta) (?:gli |il registro degli )?eventi (?:di )?'
    r'(?:coerenza|consistenza) dati(?: (in attesa|elaborati|falliti|pending|processed|failed))?'
    r'(?: cerca "([^"]{1,160})")?(?: pagina ([1-9][0-9]{0,5}))?',
    re.I,
)
_STATI_EVENTI = {"in attesa": "PENDING", "elaborati": "PROCESSED", "falliti": "FAILED"}


def _blocchi_eventi(payload: dict) -> list[dict]:
    eventi = payload.get("events", {})
    if not eventi.get("readable"):
        return []
    return [
        _scheda("Registro eventi", [
            ("Eventi trovati", eventi["total"]), ("Pagina", eventi["page"]),
            ("Stato", eventi["status"]), ("Ricerca", eventi["query"]),
        ]),
        *[
            _scheda(riga["event_type"], [
                ("ID", riga["id"]), ("Entità", riga["aggregate_type"]),
                ("ID entità", riga["aggregate_id"]), ("Stato", riga["status"]),
                ("Tentativi", riga["attempts"]), ("Creato", riga["created_at"]),
                ("Elaborato", riga["processed_at"]),
            ])
            for riga in eventi["records"]
        ],
    ]


def _prontezza_dettaglio(payload: dict, riferimento: str) -> tuple[str, list[dict]]:
    chiave = riferimento.casefold()
    funzioni = payload.get("capabilities", [])
    corrispondenze = [
        riga for riga in funzioni if chiave in (riga["id"].casefold(), riga["module"].casefold())
    ]
    if not corrispondenze:
        corrispondenze = [riga for riga in funzioni if chiave in riga["module"].casefold()]
    if not corrispondenze:
        return "Nessuna funzione corrispondente nel registro di prontezza.", []
    if len(corrispondenze) > 1:
        return "Indichi quale funzione vuole consultare.", [{
            "type": "actions", "title": "Funzioni corrispondenti",
            "items": [
                {"label": riga["module"], "prompt": f"Mostra la prontezza della funzione {riga['id']}"}
                for riga in corrispondenze
            ],
        }]

    riga = corrispondenze[0]
    return f"{riga['module']}. Stato registrato: {riga['statusLabel']}.", [
        _scheda(riga["module"], [
            ("ID", riga["id"]), ("Stato", riga["statusLabel"]), ("Dettaglio", riga["statusNote"]),
            ("Responsabile", riga["owner"]), ("Operazioni", ", ".join(riga["operations"])),
            ("Permessi", ", ".join(riga["permissions"])), ("Dipendenze", ", ".join(riga["dependencies"])),
            ("Limiti", riga["limitations"]), ("Ripristino", riga["rollback"]),
            ("Prossimo passo", riga["nextAction"]),
        ]),
        *[
            _scheda(prova["label"], [
                ("Stato", prova["status"]), ("Ultima verifica", prova["lastVerified"]),
                ("Riferimento", prova["reference"]), ("Note", prova["note"]),
            ])
            for prova in riga["evidence"]
        ],
    ]


def _coerenza_area(payload: dict, riferimento: str) -> tuple[str, list[dict]]:
    chiave = riferimento.casefold()
    domini = payload.get("domains", [])
    corrispondenze = [
        riga for riga in domini if chiave in (riga["id"].casefold(), riga["label"].casefold())
    ]
    if not corrispondenze:
        corrispondenze = [riga for riga in domini if chiave in riga["label"].casefold()]
    if not corrispondenze:
        return "Nessuna area corrispondente in Coerenza dati.", []
    return "Conteggi delle tabelle dallo studio corrente.", [
        _scheda(riga["label"], [
            ("Stato", riga["status"]),
            ("Origine", payload.get("sourceOfTruth")),
            ("Record complessivi", riga["records"]),
            *[
                (tabella["table"], "Non leggibile" if tabella["count"] is None else tabella["count"])
                for tabella in riga["tables"]
            ],
        ])
        for riga in corrispondenze
    ]


def _blocchi_amministrazione(payload: dict, titolo: str, categoria: str = "") -> list[dict]:
    sezioni = payload.get("sections", [])
    if categoria:
        chiave = categoria.casefold()
        return [
            _scheda(sezione["title"], [
                (voce["label"], f"{voce['id']} · {voce['value']} ruoli predefiniti")
                for voce in sezione["items"]
            ])
            for sezione in sezioni
            if sezione["kind"] == "permissions" and chiave in sezione["title"].casefold()
        ]
    return [
        _scheda(titolo, [(m["label"], m["value"]) for m in payload.get("metrics", [])]),
        *[
            _scheda(sezione["title"], [(voce["label"], voce["value"]) for voce in sezione["items"]])
            for sezione in sezioni if sezione["kind"] in {"roles", "security"}
        ],
    ]


def _blocchi_moduli(payload: dict, filtro: str) -> list[dict]:
    gruppi = (
        ("operativi", "Moduli operativi", "operational_routes"),
        ("protetti", "Aree protette", "legacy_routes"),
    )
    blocchi = []
    for tipo, titolo, chiave in gruppi:
        if filtro and filtro != tipo:
            continue
        moduli = payload.get(chiave, [])
        if moduli:
            blocchi.append(_scheda(titolo, [
                (modulo["label"], modulo["note"]) for modulo in moduli
            ]))
            blocchi.append({"type": "actions", "title": titolo, "items": [
                {"label": modulo["label"], "href": modulo["href"]} for modulo in moduli
            ]})
    return blocchi


def amministrazione_http_payload(question: str) -> dict | None:
    testo = " ".join(question.split()).rstrip(".?!")
    eventi = _EVENTI.fullmatch(testo)
    dettaglio = _PRONTEZZA_DETTAGLIO.fullmatch(testo)
    area = _COERENZA_AREA.fullmatch(testo)
    permessi = _PERMESSI_CATEGORIA.fullmatch(testo)
    moduli = _MODULI_AMMINISTRAZIONE.fullmatch(testo)
    kwargs = {}
    if eventi:
        stato, ricerca, pagina = eventi.groups()
        stato = (stato or "").lower()
        codice = _STATI_EVENTI.get(stato, stato.upper())
        kwargs["event_filters"] = {
            "event_status": codice, "event_query": ricerca or "", "event_page": int(pagina or 1),
        }
        endpoint, titolo = "amministrazione_data_consistency", "Registro eventi"
        href = "/amministrazione?tab=consistenza-dati"
    elif moduli:
        endpoint, titolo, href = "amministrazione_page", "Moduli di Amministrazione", "/amministrazione"
    elif permessi:
        endpoint, titolo, href = "amministrazione_page", "Permessi predefiniti", "/amministrazione"
    elif area:
        endpoint, titolo = "amministrazione_data_consistency", "Coerenza dati"
        href = "/amministrazione?tab=consistenza-dati"
    elif dettaglio:
        endpoint, titolo = "amministrazione_product_readiness", "Prontezza prodotto"
        href = "/amministrazione?tab=prontezza-prodotto"
    else:
        for pattern, endpoint, titolo, href in _VISTE:
            if re.fullmatch(pattern, testo, re.I):
                break
        else:
            return None

    vista = current_app.view_functions[f"api_v1_react.{endpoint}"]
    response = current_app.make_response(vista(**kwargs))
    payload = response.get_json(silent=True) or {}
    avvisi = [riga["message"] for riga in payload.get("warnings", []) if riga.get("message")]
    if response.status_code >= 400 or not payload:
        return direct_answer_payload(
            question, " ".join(avvisi) or "Vista amministrativa non disponibile per la sessione corrente.",
            query_type=endpoint,
        )

    messaggio = ""
    if eventi:
        blocchi = _blocchi_eventi(payload)
    elif area:
        messaggio, blocchi = _coerenza_area(payload, area[1].strip())
    elif dettaglio:
        messaggio, blocchi = _prontezza_dettaglio(payload, dettaglio[1].strip())
    elif moduli:
        blocchi = _blocchi_moduli(payload, (moduli[1] or "").lower())
    elif endpoint == "amministrazione_page":
        blocchi = _blocchi_amministrazione(payload, titolo, permessi[1].strip() if permessi else "")
        if permessi and not blocchi:
            messaggio = "Nessuna categoria corrispondente nel catalogo dei permessi."
    elif endpoint == "amministrazione_product_readiness":
        summary = payload.get("summary", {})
        blocchi = [_scheda(titolo, [(label, summary.get(key)) for label, key in _STATO_PRONTEZZA])]
        blocchi.extend(
            _scheda(riga["module"], [("Stato", riga["statusLabel"]), ("Dettaglio", riga["statusNote"])])
            for riga in payload.get("capabilities", [])
        )
    else:
        blocchi = [
            _scheda(riga["label"], [("Record", riga["records"]), ("Stato", riga["status"])])
            for riga in payload.get("domains", [])
        ]
        outbox = payload.get("outbox", {})
        if outbox.get("readable"):
            blocchi.append(_scheda("Registro eventi", [
                ("In attesa", outbox.get("pending")), ("Elaborati", outbox.get("processed")),
                ("Falliti", outbox.get("failed")), ("Totale", outbox.get("total")),
            ]))

    blocchi = [blocco for blocco in blocchi if blocco.get("fields") or blocco.get("items")]
    blocchi.append({"type": "actions", "title": titolo, "items": [{"label": f"Apri {titolo}", "href": href}]})
    risposta = direct_answer_payload(question, " ".join(filter(None, [messaggio, *avvisi])) or f"{titolo} dello studio.", query_type=endpoint)
    risposta["lex_unified_chat"] = {"engine": titolo, "renderer_blocks": blocchi}
    return risposta
