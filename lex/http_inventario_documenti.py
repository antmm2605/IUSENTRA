"""Consultazione dell’archivio documentale dello studio e dell’inventario del fascicolo."""
from __future__ import annotations

import re
import unicodedata
from urllib.parse import quote, urlencode

from .fascicolo_accesso import fascicoli_per_riferimento
from .http_depositi_portale import _scheda
from .formatting.ui_payloads import direct_answer_payload

_RICHIESTA = re.compile(
    r"\s*(?:elenca(?:mi)?|mostra(?:mi)?|quali sono)\s+(?:(?:i|l['’])\s*)?"
    r"(?:inventario(?: dei documenti)?|documenti(?: (del portale|da acquisire|archiviati|in bozza))?)\s+"
    r"(?:(?:del|nel) fascicolo(?:\s+(?!pagina\s+[1-9]\d{0,4}\s*[.!?]?\s*$)(.+?))?|(?:di|in) questo fascicolo)"
    r'(?:\s+(con nome contenente|con id (?:documento|deposito)(?: sul portale)?)'
    r'\s+("[^"\r\n]+"|“[^”\r\n]+”|«[^»\r\n]+»|[a-z0-9_:/-]+))?'
    r"(?:\s+pagina ([1-9]\d{0,4}))?\s*[.!?]?\s*$",
    re.I,
)
_ARCHIVIO_STUDIO = re.compile(
    r"(?:(?:elenca(?:mi)?|mostra(?:mi)?|consulta|cerca(?:mi)?)\s+(?:l[’']|il |i )?"
    r"|(?P<esporta>prepara l[’']esportazione degli originali dell[’']))"
    r'(?P<ambito>archivio (?:documentale|dei documenti)|cestino dei documenti|documenti) dello studio'
    r'(?: cerca (?P<ricerca>"[^"\r\n]+"|“[^”\r\n]+”|«[^»\r\n]+»))?'
    r'(?: tipo (?P<tipo>[a-z0-9_]+))?(?: formato (?P<formato>[a-z0-9.]+))?'
    r'(?: nel fascicolo ID (?P<fascicolo>[a-z0-9_-]+))?'
    r'(?: pagina (?P<pagina>[1-9]\d{0,4}))?[.!?]?',
    re.I,
)

_PER_PAGINA = 8


def campi_inventario_documento(voce: dict) -> list[dict]:
    return [{"label": label, "value": voce[key]} for key, label in (
        ("type", "Tipo"), ("source", "Fonte"), ("documentDate", "Data"),
        ("portalClass", "Tipo di atto nel portale"), ("portalDate", "Data deposito"),
        ("portalSender", "Mittente"), ("portalDocumentId", "ID sul portale"),
        ("portalDepositId", "ID deposito sul portale"),
    ) if voce.get(key) and (key != "documentDate" or voce[key] != voce.get("portalDate"))]


def _archivio_documenti_studio(question: str, richiesta: re.Match[str]) -> dict:
    from flask import current_app, g
    from web.helpers import get_fascicoli
    from web.services.react_document_archive_bridge import build_react_document_archive_payload, filtro_fascicoli_archivio

    utente = g.get("utente_corrente")
    query_type = "archivio_documenti_studio"
    if not utente or not utente.ha_permesso("fascicoli.leggi"):
        return direct_answer_payload(
            question, "Il profilo attivo non consente di consultare l’archivio documentale.", query_type=query_type,
        )

    query = {
        "scope": "cestino" if richiesta["ambito"].lower().startswith("cestino") else "attivi",
        "q": (richiesta["ricerca"] or "").strip(' "“”«»')[:200],
        "tipo": (richiesta["tipo"] or "").upper(),
        "formato": (richiesta["formato"] or "").upper(),
        "fascicolo": richiesta["fascicolo"] or "",
        "page": int(richiesta["pagina"] or 1),
    }
    try:
        archivio = build_react_document_archive_payload(
            get_fascicoli=get_fascicoli, query=query,
            fascicolo_visibile=filtro_fascicoli_archivio(),
        )
    except Exception:
        current_app.logger.exception("Lettura dell’archivio documentale da Lex non riuscita")
        return direct_answer_payload(question, "L’archivio documentale non è disponibile. Riprova.", query_type=query_type)

    paginazione = archivio["pagination"]
    query["page"] = paginazione["page"]
    parametri = [(chiave, valore) for chiave, valore in query.items() if valore]
    export = richiesta["esporta"]
    originali = [
        f"{voce['matterId']}:{voce['id']}"
        for voce in archivio["items"] if voce["actions"]["download"]
    ] if export else []
    link = "/documenti?" + urlencode(parametri + [("originale", chiave) for chiave in originali])
    etichetta = "Apri Documenti con gli originali selezionati" if originali else "Apri Documenti"
    fonte = {"type": "actions", "title": "Archivio documentale", "items": [{"label": etichetta, "href": link}]}
    blocchi = [fonte]
    modifica = utente.ha_permesso("fascicoli.scrivi")
    for voce in archivio["items"]:
        scheda = _scheda(voce["name"], [
            ("Tipo", voce["typeLabel"]), ("Formato", voce["format"]),
            ("Fascicolo", voce["matterTitle"]), ("Riferimento", voce["matterRef"]),
            ("Cliente", voce["matterClient"]), ("Fonte", voce["source"]),
            ("Data del documento", voce["documentDate"]), ("Caricato il", voce["uploadedAt"]),
            ("Spostato nel cestino il", voce["deletedAt"]),
            ("Spostato nel cestino da", voce["deletedBy"]), ("Note", voce["notes"]),
            ("Etichette", ", ".join(voce["tags"])),
        ])
        azioni = voce["actions"]
        scheda["actions"] = [{"label": "Apri il fascicolo", "href": azioni["matter"]}]
        if azioni["preview"]:
            scheda["actions"].append({"label": "Apri il documento", "href": azioni["preview"]})
        riferimento = f"documento ID {voce['id']} nel fascicolo ID {voce['matterId']}"
        if azioni["download"]:
            scheda["actions"].extend([
                {"label": "Scarica il documento", "href": azioni["download"], "kind": "download"},
                {"label": "Leggi il testo", "prompt": f"Leggi il {riferimento}"},
                {"label": "Sintetizza", "prompt": f"Sintetizza il {riferimento}"},
            ])
        if modifica and azioni["delete"]:
            scheda["actions"].append({"label": "Sposta nel cestino", "prompt": f"Sposta nel cestino il {riferimento}"})
        if modifica and azioni["restore"]:
            scheda["actions"].append({"label": "Ripristina", "prompt": f"Ripristina il {riferimento}"})
        if modifica and azioni["permanentDelete"]:
            scheda["actions"].append({
                "label": "Elimina definitivamente", "prompt": f"Elimina definitivamente il {riferimento}",
            })
        blocchi.append(scheda)

    if paginazione["pages"] > 1:
        comando = question.strip().rstrip(".!?")
        if richiesta["pagina"]:
            comando = re.sub(r"\s+pagina \d+$", "", comando, flags=re.I)
        corrente = paginazione["page"]
        blocchi.append({
            "type": "actions", "title": "Pagine dell’archivio", "items": [
                {"label": label, "prompt": f"{comando} pagina {numero}"}
                for label, numero in (("Pagina precedente", corrente - 1), ("Pagina successiva", corrente + 1))
                if 1 <= numero <= paginazione["pages"]
            ],
        })

    testo = f"Documenti trovati {paginazione['total']}. Pagina {paginazione['page']} di {paginazione['pages']}."
    if not paginazione["total"]:
        testo = "Nessun documento visibile corrisponde alla richiesta."
    if export and originali:
        testo += f" Originali selezionati in questa pagina: {len(originali)}. Apri Documenti per esportarli."
    elif export and paginazione["total"]:
        testo += " In questa pagina non ci sono originali scaricabili."
    payload = direct_answer_payload(question, testo, query_type=query_type)
    payload["lex_unified_chat"] = {"engine": "Documenti IUSENTRA", "renderer_blocks": blocchi}
    return payload


def inventario_documenti_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    if archivio_studio := _ARCHIVIO_STUDIO.fullmatch(question.strip()):
        return _archivio_documenti_studio(question, archivio_studio)
    match = _RICHIESTA.fullmatch(question)
    if not match:
        return None

    from flask import g
    from web.helpers import get_fascicoli
    from web.services.react_fascicoli_bridge import _documents

    from .http_editor_libero import bozza_apribile_nell_editor

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="inventario_documenti")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Documenti IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fascicoli.leggi"):
        return risposta("Il profilo attivo non consente di consultare i documenti del fascicolo.")
    filtro, riferimento, criterio, valore, pagina_raw = match.groups()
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
    cestinati = {str(doc.id) for doc in fascicolo.documenti if doc.eliminato_il}
    bozze = {str(doc.id) for doc in fascicolo.documenti if bozza_apribile_nell_editor(doc)}
    modifica = utente.ha_permesso("fascicoli.scrivi")
    risultati = [
        voce for voce in _documents(fascicolo, gestore_fascicoli=gestore, solo_inventario=True)
        if voce["catalogStatus"] == "waiting_for_acquisition" or str(voce["id"]) not in cestinati
    ]
    filtro = (filtro or "").casefold()
    if filtro == "del portale":
        risultati = [voce for voce in risultati if any(voce.get(campo) for campo in ("portalDocumentId", "portalIdCat", "portalIdRepeatto", "portalMessageId"))
                     or voce["source"] == "Portale Servizi" or voce["catalogStatus"] == "waiting_for_acquisition"]
    elif filtro == "da acquisire":
        risultati = [voce for voce in risultati if voce["catalogStatus"] == "waiting_for_acquisition"]
    elif filtro == "archiviati":
        risultati = [voce for voce in risultati if voce["catalogStatus"] != "waiting_for_acquisition"]

    elif filtro == "in bozza":
        risultati = [voce for voce in risultati if voce["catalogStatus"] != "waiting_for_acquisition"
                     and str(voce["id"]) in bozze]

    if criterio:
        criterio = criterio.casefold()
        chiave = unicodedata.normalize("NFC", valore.strip(' “„”«»"')).casefold()
        if not chiave:
            return risposta("Indica il nome o l’identificativo da cercare.")
        if criterio == "con nome contenente":
            risultati = [voce for voce in risultati if chiave in unicodedata.normalize("NFC", voce["name"]).casefold()]
        else:
            campo = "portalDepositId" if criterio.startswith("con id deposito") else "portalDocumentId"
            risultati = [voce for voce in risultati if chiave == unicodedata.normalize("NFC", voce[campo]).casefold()]

    fonte = {"type": "actions", "title": "Fonte", "items": [{
        "label": "Apri Documenti nel fascicolo",
        "href": f"/fascicoli/{quote(str(fascicolo.id), safe='')}#sezione-documenti",
    }]}
    if not risultati:
        return risposta("L’inventario non contiene documenti per questa richiesta.", [fonte])
    pagina = int(pagina_raw or 1)
    totale = (len(risultati) + _PER_PAGINA - 1) // _PER_PAGINA
    if pagina > totale:
        return risposta(f"L’inventario è disponibile in {totale} pagine.", [fonte])
    primo = (pagina - 1) * _PER_PAGINA
    blocchi = []
    azioni = []
    riferimento_esatto = f"nel fascicolo id {fascicolo.id}"
    for voce in risultati[primo:primo + _PER_PAGINA]:
        da_acquisire = voce["catalogStatus"] == "waiting_for_acquisition"
        campi = [{"label": "Disponibilità", "value": "Da acquisire" if da_acquisire else "In archivio"}]
        campi.extend(campi_inventario_documento(voce))
        scheda = {"type": "client_card", "title": voce["name"], "fields": campi}
        blocchi.append(scheda)
        if da_acquisire:
            href = voce["actions"]["acquire"]
            azione = "Vai all’acquisizione"
        else:
            href = voce["actions"]["preview"] or voce["actions"]["download"]
            azione = "Apri"
            download = voce["actions"]["download"]
            if download:
                documento = f"documento id {voce['id']} {riferimento_esatto}"
                scheda["actions"] = [
                    {"label": "Scarica documento", "kind": "download", "href": download},
                    {"label": "Leggi il testo", "prompt": f"Leggi il {documento}"},
                    {"label": "Sintetizza", "prompt": f"Sintetizza il {documento}"},
                    {"label": "Metadati del documento", "prompt": f"Mostra i metadati del {documento}"},
                ]
        if not da_acquisire and str(voce["id"]) in bozze:
            campi.append({"label": "Stato redazionale", "value": "Bozza"})
        if modifica and not da_acquisire and str(voce["id"]) in bozze:
            scheda.setdefault("actions", []).append({
                "label": "Apri la bozza nell’editor",
                "prompt": f"Apri la bozza ID {voce['id']} del fascicolo ID {fascicolo.id} nell’editor",
            })
        if href:
            etichetta = f"{azione} · {voce['name']}"
            identificativo = voce.get("portalDocumentId") or voce.get("portalDepositId")
            if identificativo:
                etichetta += f" · {identificativo}"
            azioni.append({"label": etichetta, "href": href})
    if azioni:
        blocchi.append({"type": "actions", "title": "Documenti", "items": azioni})
    testo = f"Documenti trovati {len(risultati)} nell’inventario di «{fascicolo.titolo}». Pagina {pagina} di {totale}."
    if totale > 1:
        tipo = f"documenti {filtro}" if filtro else "documenti"
        ricerca = f" {criterio} {valore}" if criterio else ""
        blocchi.append({
            "type": "actions", "title": "Inventario del fascicolo",
            "items": [
                {"label": label, "prompt": f"Elenca i {tipo} {riferimento_esatto}{ricerca} pagina {numero}"}
                for label, numero in (("Pagina precedente", pagina - 1), ("Pagina successiva", pagina + 1))
                if 1 <= numero <= totale
            ],
        })
    return risposta(testo, [*blocchi, fonte])
