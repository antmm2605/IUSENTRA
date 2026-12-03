"""Ricerca paginata nel catalogo SQL dei fascicoli con visibilità per cliente."""
from __future__ import annotations

import re
from urllib.parse import quote, urlencode

from .formatting.ui_payloads import direct_answer_payload

_LISTA = re.compile(r"\s*(?:elenca(?:mi)?|mostra(?:mi)?|cerca(?:mi)?|quali sono)\s+(?:i\s+)?fascicoli\b", re.I)
_STATO = re.compile(r"^(aperti|in corso|sospesi|definiti|da archiviare|attivi|archiviati)\b", re.I)
_STATI = {"aperti": "aperto", "in corso": "in_corso", "sospesi": "sospeso",
          "definiti": "definito", "da archiviare": "da_archiviare", "attivi": "", "archiviati": ""}
_FILTRO = re.compile(
    r'(del cliente|cliente|(?:presso (?:il |la )?)?ufficio|presso(?: il| la)?|rg|cerca|con titolo)\s+'
    r'(?:"([^"]+)"|“([^”]+)”|«([^»]+)»|(.+?))'
    r'(?=\s+(?:del cliente|cliente|ufficio|presso|rg|cerca|con titolo)\b|$)',
    re.I,
)
_PAGINA = re.compile(r"(?:^|\s)pagina ([1-9]\d{0,4})$", re.I)
_PER_PAGINA = 8
_FILTRI_OPERATIVI = {
    "senza rg": "missing_rg_only", "con alert": "alerts_only",
    "con comunicazioni non lette": "communications_only",
    "con pagamenti in sospeso": "payments_only", "duplicati": "duplicates_only",
}
_TIPI_ELENCO = {"civile", "penale", "amministrativo", "tributario", "lavoro", "stragiudiziale", "altro"}

_VOCI_ECONOMICHE = {
    "contributo unificato": "contributo_unificato",
    "liquidazione": "liquidazione_giudice",
    "parcella": "parcella",
}
_PARAMETRI_ECONOMICI = {
    "contributo_unificato": "cu", "liquidazione_giudice": "liquidazione", "parcella": "parcella",
}
_STATI_ECONOMICI = {
    "non previsto": "non_previsto", "da registrare": "da_registrare",
    "pagato": "pagato", "pagata": "pagato", "parziale": "parziale",
    "non prevista": "non_previsto", "da emettere": "da_emettere",
}
_FILTRO_ECONOMICO = re.compile(r"(contributo unificato|liquidazione|parcella)\s+(.+)")



def _leggi_filtri(resto: str) -> tuple[dict, dict, bool]:
    parti = [""]
    for frammento in re.split(r'("[^"]*"|“[^”]*”|«[^»]*»|;)', resto):
        if frammento == ";":
            parti.append("")
        else:
            parti[-1] += frammento
    resto, *criteri = (parte.strip() for parte in parti)
    filtri = {}
    operativi = {}
    archivio = False
    if stato := _STATO.match(resto):
        archivio = stato[1].casefold() == "archiviati"
        if valore := _STATI[stato[1].casefold()]:
            filtri["status"] = valore
        resto = resto[stato.end():].strip()
    while resto:
        campo = _FILTRO.match(resto)
        if not campo:
            raise ValueError("Indica lo stato, il cliente, l’ufficio o il numero RG. Per esempio «Elencami i fascicoli in corso del cliente “Mario Rossi” ufficio “Tribunale di Milano”».")
        nome, *valori = campo.groups()
        valore = next(v.strip() for v in valori if v is not None)
        nome = nome.casefold()
        chiave = "client" if "cliente" in nome else "court" if nome.startswith(("ufficio", "presso")) else "rg" if nome == "rg" else "q"
        if not valore or len(valore) > 250 or chiave in filtri:
            raise ValueError("Indica un solo valore per ciascun filtro.")
        filtri[chiave] = re.sub(r"\s*/\s*", "/", valore) if chiave == "rg" else valore
        resto = resto[campo.end():].strip()

    for criterio in criteri:
        chiave = criterio.casefold().strip()
        if archivio:
            filtro_archivio = {"con zip": "zip", "con esito finale": "esiti"}.get(chiave)
            if not filtro_archivio or "filtro_archivio" in filtri:
                raise ValueError("Nell’archivio scegli un filtro tra «con ZIP» e «con esito finale».")
            filtri["filtro_archivio"] = filtro_archivio
            continue
        if economico := _FILTRO_ECONOMICO.fullmatch(chiave):
            voce = _VOCI_ECONOMICHE[economico[1]]
            stato = _STATI_ECONOMICI.get(economico[2])
            if not stato or (stato == "da_emettere" and voce != "parcella"):
                raise ValueError("Indica uno stato economico previsto dalla vista Fascicoli.")
            pagamenti = operativi.setdefault("payment_filters", {})
            if voce in pagamenti:
                raise ValueError("Indica un solo stato per ciascuna voce economica.")
            pagamenti[voce] = stato
        elif flag := _FILTRI_OPERATIVI.get(chiave):
            operativi[flag] = True
        elif chiave.startswith("tipo ") and chiave[5:] in _TIPI_ELENCO and "type_filter" not in operativi:
            operativi["type_filter"] = chiave[5:]
        else:
            raise ValueError("Usa filtri come «tipo civile», «senza RG» o «con comunicazioni non lette».")
    return filtri, operativi, archivio


def _parametri_catalogo(filtri: dict, operativi: dict) -> dict:
    parametri = {**filtri, **{
        ("type" if nome == "type_filter" else nome): "1" if valore is True else valore
        for nome, valore in operativi.items() if nome != "payment_filters"
    }}
    if pagamenti := operativi.get("payment_filters"):
        parametri.update({_PARAMETRI_ECONOMICI[nome]: valore for nome, valore in pagamenti.items()})
        parametri["vista"] = "economica"
    return parametri



def _parametri_export(filtri: dict, archivio: bool) -> dict:
    if archivio:
        return {"stato": "ARCHIVIATO", "archivio_filtrato": "1", **filtri}
    return {"catalogo": "1", **filtri}


def elenco_fascicoli_http_payload(question: str) -> dict | None:
    match = _LISTA.match(question)
    if not match:
        return None

    from flask import current_app, g
    from pct.fascicoli_list_query import FascicoliListNotReady
    from web.services.clienti_visibilita import accesso_globale_clienti, clienti_condivisi_con_utente

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="elenco_fascicoli")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Fascicoli IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fascicoli.leggi"):
        return risposta("Il profilo attivo non consente di consultare i fascicoli.")
    domanda_base = question.strip(" .?!")
    resto = question[match.end():].strip(" .?!")
    pagina_raw = _PAGINA.search(resto)
    pagina = int(pagina_raw[1]) if pagina_raw else 1
    if pagina_raw:
        resto = resto[:pagina_raw.start()].strip()
    try:
        filtri, operativi, archivio = _leggi_filtri(resto)
    except ValueError as exc:
        return risposta(str(exc))

    globale = accesso_globale_clienti()
    visibili = None if globale else clienti_condivisi_con_utente()
    try:
        if archivio:
            payload = _pagina_archivio(filtri, visibili, pagina)
        else:
            runtime = current_app.extensions.get("core_runtime") or {}
            provider = runtime.get("build_fascicoli_list_payload")
            if not callable(provider):
                return risposta("Il catalogo dei fascicoli non è disponibile in questa richiesta.")
            params = {("query" if nome == "q" else nome): valore for nome, valore in filtri.items()}
            payload = provider(pagina_lex=True, client_keys=visibili, page=pagina, page_size=_PER_PAGINA, sort="rg", **params, **operativi)
    except FascicoliListNotReady:
        return risposta("Il catalogo dei fascicoli è in aggiornamento o deve essere preparato.")
    except Exception:
        current_app.logger.exception("Lettura del catalogo fascicoli tramite Lex non riuscita")
        return risposta("Il catalogo dei fascicoli non è disponibile in questa richiesta.")

    navigazione = payload["pagination"]
    href_elenco = "/fascicoli/archivio" if archivio else "/fascicoli"
    url_filtri = _parametri_catalogo(filtri, operativi)
    if url_filtri or (pagina > 1 and not archivio):
        parametri_elenco = url_filtri if archivio else {**url_filtri, "page": pagina, "page_size": _PER_PAGINA}
        href_elenco += "?" + urlencode(parametri_elenco)
    fonte = [{"type": "actions", "title": "Fonte", "items": [{
        "label": "Apri Archivio fascicoli" if archivio else "Apri elenco fascicoli", "href": href_elenco,
    }]}] if globale else []
    if not navigazione["total"]:
        return risposta("Nessun fascicolo visibile corrisponde ai filtri.", fonte)
    if pagina > navigazione["pages"]:
        return risposta(f"I fascicoli trovati sono disponibili in {navigazione['pages']} pagine.", fonte)
    blocchi = []
    for voce in payload["items"]:
        campi = [{"label": label, "value": voce[key]} for key, label in (
            ("rg", "RG"), ("client", "Cliente"), ("court", "Ufficio"), ("statusLabel", "Stato"),
            ("internalRef", "Riferimento interno"),
        ) if voce.get(key)]
        if not voce.get("statusLabel") and voce.get("status"):
            campi.append({"label": "Stato", "value": str(voce["status"]).replace("_", " ").capitalize()})
        if voce.get("type"):
            campi.append({"label": "Tipo", "value": str(voce["type"]).replace("_", " ").capitalize()})
        riepilogo = voce.get("paymentSummary") or {}
        presidio = riepilogo.get("proformaPresidio") or {}
        if pagamenti := operativi.get("payment_filters"):
            for etichetta, chiave in _VOCI_ECONOMICHE.items():
                if chiave not in pagamenti:
                    continue
                voce_economica = (riepilogo.get("items") or {}).get(chiave) or {}
                stato = voce_economica.get("statusLabel")
                importo = voce_economica.get("importoLabel")
                if chiave == "parcella" and presidio.get("existingCount"):
                    stato = presidio.get("statusLabel") or stato
                    importo = presidio.get("totalLabel") or importo
                if stato:
                    valore = " · ".join(filter(None, (stato, importo)))
                    campi.append({"label": etichetta.capitalize(), "value": valore})
        if voce.get("refreshPending"):
            campi.append({"label": "Dati", "value": "Aggiornamento in corso"})
        azioni = [{"label": "Apri fascicolo", "href": f"/fascicoli/{quote(str(voce['id']), safe='')}"}]
        if "parcella" in operativi.get("payment_filters", {}) and presidio.get("existingCount") and utente.ha_permesso("fatturazione.leggi"):
            azioni.append({
                "label": "Apri documenti economici",
                "href": "/fatturazione?" + urlencode({"id_fascicolo": voce["id"]}),
            })
            if presidio.get("existingDraftCount"):
                azioni.append({
                    "label": "Apri le bozze del fascicolo",
                    "href": "/fatturazione?" + urlencode({"id_fascicolo": voce["id"], "stato": "BOZZA"}),
                })
                azioni.append({
                    "label": "Mostra le bozze in Lex",
                    "prompt": f"Mostra le bozze di fatturazione del fascicolo ID {voce['id']}",
                })
        if dati_archivio := voce.get("archive"):
            campi.extend({"label": label, "value": dati_archivio[key]} for key, label in (
                ("outcome", "Esito finale"), ("archivedAt", "Archiviato il"), ("reason", "Motivo"), ("notes", "Note archivio"),
            ) if dati_archivio.get(key))
            if dati_archivio.get("zipAvailable"):
                azioni.append({"label": "Scarica ZIP di archivio", "href": f"/fascicoli/{quote(str(voce['id']), safe='')}/archivio/scarica"})
        if archivio and utente.ha_permesso("fascicoli.archivia"):
            azioni.append({
                "label": "Prepara il ripristino",
                "prompt": f"Ripristina in chat il fascicolo ID {voce['id']}",
            })
        blocchi.append({"type": "client_card", "title": voce["title"], "fields": campi, "actions": azioni})
    testo = f"Fascicoli visibili trovati {navigazione['total']}. Pagina {pagina} di {navigazione['pages']}."
    if pagina_raw:
        domanda_base = _PAGINA.sub("", domanda_base).rstrip()
    pagine = [
        {"label": etichetta, "prompt": f"{domanda_base} pagina {numero}"}
        for etichetta, numero in (("Pagina precedente", pagina - 1), ("Pagina successiva", pagina + 1))
        if 1 <= numero <= navigazione["pages"]
    ]
    if payload["items"]:
        selezione = {"ids": ",".join(str(voce["id"]) for voce in payload["items"])}
        if archivio:
            selezione["stato"] = "ARCHIVIATO"
        pagine.extend({
            "label": f"Esporta questa pagina in {formato.upper()}",
            "href": f"/fascicoli/export.{formato}?{urlencode(selezione)}",
        } for formato in ("csv", "pdf"))
    if payload["items"]:
        filtri_export = urlencode(_parametri_export(url_filtri, archivio))
        pagine.extend({
            "label": f"Esporta tutti i risultati in {formato.upper()}",
            "href": f"/fascicoli/export.{formato}?{filtri_export}",
        } for formato in ("csv", "pdf"))
    if pagine:
        blocchi.append({"type": "actions", "title": "Azioni del catalogo", "items": pagine})
    return risposta(testo, [*blocchi, *fonte])



def _pagina_archivio(filtri: dict, visibili: set[str] | None, pagina: int) -> dict:
    from flask import current_app
    from web.helpers import get_fascicoli
    from web.services.react_fascicoli_bridge import filtro_archivio_fascicoli, righe_archivio_fascicoli

    runtime = current_app.extensions.get("core_runtime") or {}
    carica = runtime.get("get_fascicoli_elenco") or get_fascicoli
    righe = righe_archivio_fascicoli(
        carica(), query=filtri.get("q", ""), filtro=filtro_archivio_fascicoli(filtri, visibili),
    )
    primo = (pagina - 1) * _PER_PAGINA
    totale = len(righe)
    return {
        "items": righe[primo:primo + _PER_PAGINA],
        "pagination": {"total": totale, "pages": (totale + _PER_PAGINA - 1) // _PER_PAGINA},
    }


_ESPORTA = re.compile(
    r"(?:esporta|scarica) (?:l['’]elenco dei |tutti i |i )?fascicoli"
    r"(?P<filtri>(?:[\s;][^\r\n]*)?) in (?P<formato>csv|pdf)[.!?]?",
    re.I,
)


def esporta_fascicoli_http_payload(question: str) -> dict | None:
    match = _ESPORTA.fullmatch(question.strip())
    if not match:
        return None

    from flask import g

    def risposta(testo):
        return direct_answer_payload(question, testo, query_type="esporta_fascicoli")

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fascicoli.leggi"):
        return risposta("Il profilo attivo non consente di esportare i fascicoli.")

    resto = match["filtri"].strip()
    if _PAGINA.search(resto):
        return risposta("L’esportazione include tutte le pagine. Rimuovi il numero di pagina.")
    try:
        filtri, operativi, archivio = _leggi_filtri(resto)
    except ValueError as exc:
        return risposta(str(exc))
    parametri = _parametri_export(_parametri_catalogo(filtri, operativi), archivio) if resto else {}
    formato = match["formato"].casefold()
    href = f"/fascicoli/export.{formato}"
    if parametri:
        href += "?" + urlencode(parametri)
    payload = risposta(f"Scarica l’elenco dei fascicoli in {formato.upper()} dal gestionale.")
    payload["lex_unified_chat"] = {"engine": "Fascicoli IUSENTRA", "renderer_blocks": [{
        "type": "actions", "items": [{"label": f"Scarica {formato.upper()} fascicoli", "href": href}],
    }]}
    return payload
