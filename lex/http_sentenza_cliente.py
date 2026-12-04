"""Ricerca di una sentenza nel fascicolo indicato e sintesi con riferimenti di pagina."""
from __future__ import annotations

import logging
import re
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

from .formatting.ui_payloads import direct_answer_payload

_LOG = logging.getLogger(__name__)
_RG = re.compile(
    r"\br\.?\s*g\.?(?:\s*(?:numero|n[.°º]?))?\s*(\d{1,9})"
    r"(?:\s*[/\-]\s*|\s+(?:(?:ed?\s+)?anno\s+|del\s+))(\d{4})\b",
    re.I,
)
_INIZIO_UFFICIO = (
    r"\b(?:presso (?:il |la |l['’])?|(?:con )?ufficio(?: giudiziario)?\s*[:=]?\s*"
    r"|(?:del|della) (?=(?:tribunale|corte|giudice|procura|tar)\b))"
)
_UFFICIO = re.compile(_INIZIO_UFFICIO + r"(.+?)\s*[.!?]?\s*$", re.I)
_QUALIFICATORE_RG = re.compile(
    r"\b(?P<tipo>registro|subprocedimento|sub-procedimento)\s*[:=]?\s+(?P<valore>.*?)"
    r"(?=\s*(?:[,;]\s*)?(?:(?:registro|subprocedimento|sub-procedimento)\b|"
    + _INIZIO_UFFICIO + r"|(?:per (?:il |la ))?cliente\s+)|$)",
    re.I,
)
_RISPOSTA_UFFICIO = re.compile(
    r"(?:"
    r"(?:(?:l['’]ufficio(?: giudiziario)? (?:è |e |:)|(?:ufficio(?: giudiziario)?|codice ufficio)\s*[:=])\s*)(.+?)"
    r"|((?:tribunale|corte|giudice di pace|procura|tar)\s+.+?)"
    r")\s*[.!?]?$", re.I,
)
_FORMULE_SEZIONI = {
    "fatti": ("Fatti", "i fatti"),
    "motivazione": ("Motivazione", "la motivazione"),
    "dispositivo": ("Dispositivo", "il dispositivo"),
}
_SEZIONE = re.compile(
    r"^(?:(?:mostra(?:mi)?|leggi(?:mi)?|estrai) (?:(?:il|la|i) )?)?"
    r"(?P<sezione>fatti|motivazione|dispositivo) della sentenza\b", re.I,
)
_VERBO_SENTENZA_SELEZIONATA = (
    r"(?:(?P<azione>mostra|apri|visualizza|leggi|riassumi|sintetizza|scarica) (?:la )?"
    r"|(?:mostra|leggi) (?:i fatti|la motivazione|il dispositivo) della )"
)
_PAGINA_SENTENZA = re.compile(
    r"(?:apri|mostra(?:mi)?|visualizza|vai a) (?:la )?pagina (?P<pagina>[1-9][0-9]{0,5}) "
    r"della sentenza(?: (?P<riferimento>.+?))?[.!?]?", re.I,
)


_SENTENZE_PER_PAGINA = 6

_ELENCO_SENTENZE_ARCHIVIATE = re.compile(
    r"(?:elenca|mostra) (?:le )?sentenze (archiviate|da acquisire) del fascicolo id ([a-z0-9_-]+)"
    r"(?: pagina ([1-9]\d{0,4}))?[.!?]?", re.I,
)


def elenco_sentenze_fascicolo_http_payload(question: str) -> dict | None:
    match = _ELENCO_SENTENZE_ARCHIVIATE.fullmatch(question.strip())
    if not match:
        return None
    return sentenza_cliente_http_payload(
        question, fascicolo_id=match[2], pagina_elenco=int(match[3] or 1),
        solo_da_acquisire=match[1].casefold() == "da acquisire",
    )


def richiesta_pagina_sentenza(question: str) -> tuple[int, str] | None:
    match = _PAGINA_SENTENZA.fullmatch(question.strip())
    if not match:
        return None
    riferimento = match["riferimento"]
    return int(match["pagina"]), f"Mostra la sentenza {riferimento}" if riferimento else ""


_SINTESI = re.compile(r"\b(?:riassum\w*|sintesi|sintetizz\w*|riassunto)\b", re.I)
_SINTESI_BREVE = re.compile(
    r"(?:(?:ora|adesso)\s+)?(?:fammi|fai|mostrami|dammi|mi fai|mi dai|puoi farmi|puoi darmi)\s+(?:una|la)\s+sintesi"
    r"(?:\s+della sentenza)?|riassumila|sintetizzala|riassumi la sentenza", re.I,
)
_SCARICA_BREVE = re.compile(
    r"(?:(?:ora|adesso) )?(?:scaricala|scarica(?:mi)? (?:il PDF della |la )?sentenza(?: originale)?)", re.I,
)
_SCARICA_SENTENZA = re.compile(
    r"^(?:(?:ora|adesso) )?scarica(?:mi)? (?:il PDF della |la )?sentenza\b", re.I,
)
_SENTENZA_FASCICOLO = re.compile(
    r"(?:(?:mostra(?:mi)?|apri|leggi|visualizza|riassumi|sintetizza|scarica(?:mi)?) (?:il PDF della |la )?sentenza"
    r"|(?:fammi|fai|mostrami|dammi|mi fai|mi dai|puoi farmi|puoi darmi) (?:una|la) sintesi della sentenza"
    r"|(?:mostra(?:mi)?|leggi(?:mi)?|estrai) (?:(?:il|la|i) )?(?:fatti|motivazione|dispositivo) della sentenza)"
    r"(?P<fascicolo> (?:di|in) (?:questo|quel) fascicolo)?", re.I,
)

_SENTENZA_FASCICOLO_NOMINATO = re.compile(
    _VERBO_SENTENZA_SELEZIONATA + r"sentenza(?P<allegata> allegata)? (?:del|nel) fascicolo "
    r'(?:(?:numero )?(?P<numero>\d{4}/\d{1,9})|(?P<riferimento>id [a-z0-9_-]{1,80}|"[^"\r\n]+"|“[^”\r\n]+”|«[^»\r\n]+»))',
    re.I,
)


def riferimento_sentenza_fascicolo(question: str, precedente: str = "") -> tuple[str, bool, bool] | None:
    testo = question.strip().rstrip(".?!")
    seguito = bool(_SINTESI_BREVE.fullmatch(testo))
    richiesta = _SENTENZA_FASCICOLO_NOMINATO.fullmatch(precedente.strip().rstrip(".?!") if seguito else testo)
    if richiesta:
        riferimento = richiesta["numero"] or richiesta["riferimento"].strip(' “„”«»"')
        sintesi = seguito or (richiesta["azione"] or "").casefold() in {"riassumi", "sintetizza"}
        if riferimento:
            return riferimento, sintesi, bool(richiesta["allegata"])
    return None


_SENTENZA_SELEZIONATA = re.compile(
    _VERBO_SENTENZA_SELEZIONATA + r"sentenza id (?P<documento>[a-z0-9_-]{1,80})"
    r" del fascicolo id (?P<fascicolo>[a-z0-9_-]{1,80})(?: con impronta (?P<impronta>[a-f0-9]{64}))?", re.I,
)



_ELENCO_SENTENZE_ALLEGATE = re.compile(
    r"elenca le sentenze allegate del fascicolo id ([a-z0-9_-]{1,80})(?: pagina ([1-9]\d{0,4}))?", re.I,
)


def riferimento_elenco_sentenze_allegate(question: str) -> tuple[str, int] | None:
    richiesta = _ELENCO_SENTENZE_ALLEGATE.fullmatch(question.strip().rstrip(".?!"))
    return (richiesta[1], int(richiesta[2] or 1)) if richiesta else None


def richiesta_download_sentenza(question: str, precedente: str = "") -> bool:
    testo = question.strip().rstrip(".?!")
    if _RISPOSTA_UFFICIO.fullmatch(testo):
        testo = precedente.strip().rstrip(".?!")
    return bool(_SCARICA_SENTENZA.match(testo) or _SCARICA_BREVE.fullmatch(testo))


def richiesta_seguito_sentenza(question: str) -> tuple[bool, str] | None:
    testo = question.strip().rstrip(".?!")
    if _SINTESI_BREVE.fullmatch(testo):
        return True, ""
    if _SCARICA_BREVE.fullmatch(testo):
        return False, ""
    if sezione := _SEZIONE.fullmatch(testo):
        return False, sezione["sezione"].casefold()
    return None


def richiesta_sezione_sentenza(question: str, precedente: str = "") -> str:
    testo = question.strip()
    if _RISPOSTA_UFFICIO.fullmatch(testo):
        testo = precedente.strip()
    match = _SEZIONE.match(testo)
    return match["sezione"].casefold() if match else ""


def richiesta_sentenze_allegate(question: str, precedente: str = "", anteprecedente: str = "") -> bool:
    testo = question.strip().rstrip(".?!")
    if _SINTESI_BREVE.fullmatch(testo):
        return richiesta_sentenze_allegate(precedente, anteprecedente)
    if _RISPOSTA_UFFICIO.fullmatch(testo):
        return richiesta_sentenze_allegate(precedente)
    return bool(re.search(r"\bsentenz(?:a allegata|e allegate)\b", testo, re.I))


_SENTENZA_PEC_SELEZIONATA = re.compile(
    _VERBO_SENTENZA_SELEZIONATA + r"sentenza allegata con impronta (?P<impronta>[a-f0-9]{64})"
    r" del fascicolo id (?P<fascicolo>[a-z0-9_-]{1,80})", re.I,
)


def riferimento_sentenza_pec_selezionata(question: str, precedente: str = "") -> tuple[str, str, bool] | None:
    testo = question.strip().rstrip(".?!")
    seguito = bool(_SINTESI_BREVE.fullmatch(testo))
    richiesta = _SENTENZA_PEC_SELEZIONATA.fullmatch(precedente.strip().rstrip(".?!") if seguito else testo)
    if richiesta:
        sintesi = seguito or (richiesta["azione"] or "").casefold() in {"riassumi", "sintetizza"}
        return richiesta["fascicolo"], richiesta["impronta"].casefold(), sintesi
    return None


def riferimento_sentenza_selezionata(question: str, precedente: str = "") -> tuple[str, str, bool, str] | None:
    testo = question.strip().rstrip(".?!")
    seguito = bool(_SINTESI_BREVE.fullmatch(testo))
    richiesta = _SENTENZA_SELEZIONATA.fullmatch(precedente.strip().rstrip(".?!") if seguito else testo)
    if richiesta:
        sintesi = seguito or (richiesta["azione"] or "").casefold() in {"riassumi", "sintetizza"}
        return richiesta["fascicolo"], richiesta["documento"], sintesi, (richiesta["impronta"] or "").casefold()
    return None


def richiesta_sentenza_del_fascicolo(
    question: str, precedente: str = "", *, solo_esplicita: bool = False,
) -> bool:
    testo = question.strip().rstrip(".?!")
    richiesta = _SENTENZA_FASCICOLO.fullmatch(testo)
    if solo_esplicita:
        return bool(richiesta and richiesta["fascicolo"])
    return bool(richiesta or (
        _SINTESI_BREVE.fullmatch(testo) and _SENTENZA_FASCICOLO.fullmatch(precedente.strip().rstrip(".?!"))
    ))


_SEGNAZIONI = (
    ("Fatti", re.compile(r"\b(?:in fatto|svolgimento del processo|ragioni di fatto)\b", re.I)),
    ("Motivazione", re.compile(r"\b(?:in diritto|motivi della decisione|ragioni della decisione|considerato che)\b", re.I)),
    ("Dispositivo", re.compile(r"\b(?:p\s*\.?\s*q\s*\.?\s*m\.?|per questi motivi|definitivamente pronunciando)\b", re.I)),
)


def chiarisci_rg_sentenza(question: str) -> dict | None:
    if not re.search(r"\b(?:sentenza|sentenze allegate)\b", question, re.I) or not re.search(r"\bcliente\b", question, re.I):
        return None
    if len({(int(match[1]), int(match[2])) for match in _RG.finditer(question)}) < 2:
        return None
    return direct_answer_payload(
        question, "Indica un solo numero di R.G. con l’anno e l’ufficio giudiziario della sentenza da aprire.",
        query_type="sentenza_cliente",
    )


def riferimento_sentenza_cliente(question: str, precedente: str = "", anteprecedente: str = "") -> tuple[str, int, int, bool, str, str, str] | None:
    sintetizza = bool(_SINTESI.search(question))
    domanda = question
    if sintetizza and _SINTESI_BREVE.fullmatch(question.strip().rstrip(".?!")):
        riferimento = riferimento_sentenza_cliente(precedente, anteprecedente)
        if riferimento:
            nome, numero, anno, _, ufficio, registro, subprocedimento = riferimento
            return nome, numero, anno, True, ufficio, registro, subprocedimento
        return None
    if indicato := _RISPOSTA_UFFICIO.fullmatch(question.strip()):
        riferimento = riferimento_sentenza_cliente(precedente)
        ufficio = (indicato[1] or indicato[2]).strip(" ,.;!?“”«»\"")
        if riferimento and ufficio and len(ufficio) <= 250:
            nome, numero, anno, sintesi, _, registro, subprocedimento = riferimento
            return nome, numero, anno, sintesi, ufficio, registro, subprocedimento
    if not re.search(r"\b(?:sentenza|sentenze allegate)\b", domanda, re.I) or not re.search(r"\bcliente\b", domanda, re.I):
        return None
    rg = _RG.search(domanda)
    if not rg:
        return None
    registro = subprocedimento = ""
    qualificatori = list(_QUALIFICATORE_RG.finditer(domanda, rg.end()))
    if qualificatori:
        parti_domanda = []
        inizio = 0
        for qualificatore in qualificatori:
            parti_domanda.append(domanda[inizio:qualificatore.start()])
            inizio = qualificatore.end()
            valore = qualificatore["valore"].strip(' ,.;!?“”«»"')
            if not valore or len(valore) > 80:
                return None
            if qualificatore["tipo"].casefold() == "registro":
                registro = valore
            else:
                subprocedimento = valore
        domanda = "".join([*parti_domanda, domanda[inizio:]]).rstrip(" ,;")
    cliente = re.search(r"\bcliente\s+", domanda, re.I)
    if not cliente:
        return None
    ufficio = ""
    if cliente.start() >= rg.end() and (prima_del_cliente := _UFFICIO.search(domanda, rg.end(), cliente.start())):
        ufficio = re.sub(r"\s+(?:per (?:il|la)?|del|della)\s*$", "", prima_del_cliente[1], flags=re.I)
        ufficio = ufficio.strip(' ,.;!?“”«»"')
    elif indicato := _UFFICIO.search(domanda, max(rg.end(), cliente.end())):
        ufficio = indicato[1].strip(' ,.;!?“”«»"')
        domanda = domanda[:indicato.start()].rstrip(" ,;")
    if cliente.end() <= rg.start():
        riferimento = re.sub(
            r"\s+(?:(?:con|del|nel)\s+(?:il\s+)?numero(?:\s+di)?|numero(?:\s+di)?|con|del|nel)\s*$",
            "", domanda[cliente.end():rg.start()], flags=re.I,
        )
        if not ufficio and (indicazione := _UFFICIO.search(riferimento)):
            ufficio = indicazione[1].strip(" ,.;!?“”«»\"")
            riferimento = riferimento[:indicazione.start()]
    else:
        riferimento = domanda[cliente.end():]
    nome = riferimento.strip(" ,.;!?").strip(' “„”«»"').strip()
    if not nome or len(nome) > 250 or len(ufficio) > 250:
        return None
    return nome, int(rg[1]), int(rg[2]), sintetizza, ufficio, registro, subprocedimento


def _fascicoli_per_rg(fascicoli, numero: int, anno: int, ufficio: str) -> tuple[list, list]:
    from pct.pec_case_identity import case_identity_evidence

    di_ruolo, verificati = [], []
    for fascicolo in fascicoli:
        evidenza = case_identity_evidence({"numero_rg": f"{numero}/{anno}", "ufficio": ufficio}, fascicolo)
        if not evidenza["rg_match"]:
            continue
        di_ruolo.append(fascicolo)
        codice = str(getattr(fascicolo, "codice_ufficio_portale", "") or "").strip()
        if not ufficio or evidenza["office_match"] or (codice and codice.casefold() == ufficio.casefold()):
            verificati.append(fascicolo)
    return di_ruolo, verificati


def fascicoli_per_registro(fascicoli, registro: str, subprocedimento: str) -> list:
    from pct.polisWeb import chiave_registro_polisweb

    registro_atteso = chiave_registro_polisweb(registro)
    subprocedimento_atteso = subprocedimento.strip().casefold()
    return [
        caso for caso in fascicoli
        if (not registro_atteso or chiave_registro_polisweb(caso.registro_portale or caso.tipo_registro) == registro_atteso)
        and (not subprocedimento_atteso or str(caso.sub_procedimento or "").strip().casefold() == subprocedimento_atteso)
    ]


def _sentenze(fascicoli) -> list:
    from web.services.react_email_bridge import fascicolo_email_archiviate

    from .http_documento_cliente import _titoli

    risultati = []
    for fascicolo in fascicoli:
        id_eml = {voce["id"] for voce in fascicolo_email_archiviate(fascicolo)}
        for documento in fascicolo.documenti:
            if not documento.id or documento.eliminato_il or documento.id in id_eml:
                continue
            tipo = getattr(documento.tipo, "value", documento.tipo)
            metadati = (*_titoli(documento), documento.classificazione_portale, documento.tipo_atto_portale)
            if tipo == "SENTENZA" or any(re.search(r"(?<![a-z])sentenz[ae](?![a-z])", str(valore), re.I) for valore in metadati):
                risultati.append((fascicolo, documento))
    return risultati


def _righe_catalogo_pst(fascicolo, numero: int, anno: int):
    from pct.polisWeb import chiave_registro_polisweb
    from pct.pst_servizi_catalogo import SERVIZIO_PST_DOCUMENTI_FASCICOLO

    if not fascicolo.codice_ufficio_portale:
        return
    codice_ufficio = str(fascicolo.codice_ufficio_portale).strip().casefold()
    registro = chiave_registro_polisweb(
        getattr(fascicolo, "registro_portale", "") or getattr(fascicolo, "tipo_registro", "")
    )
    sotto = str(getattr(fascicolo, "sub_procedimento", "") or "").strip()
    for deposito in fascicolo.depositi_pct:
        if (
            deposito.stato != "IMPORTATO_DA_PST"
            or deposito.fonte_portale != "PolisWeb / PST"
            or deposito.servizio_portale != SERVIZIO_PST_DOCUMENTI_FASCICOLO
        ):
            continue
        for riga in deposito.documenti_portale or []:
            if (
                isinstance(riga, dict)
                and str(riga.get("codice_ufficio_portale") or "").strip().casefold() == codice_ufficio
                and str(riga.get("numero_fascicolo") or "").strip().lstrip("0") == str(numero)
                and str(riga.get("anno_fascicolo") or "").strip() == str(anno)
                and (not registro or chiave_registro_polisweb(riga.get("registro_portale")) == registro)
                and str(riga.get("sub_procedimento") or "").strip() == sotto
            ):
                yield deposito, riga


def _fonti_catalogo_pst(fascicolo, documento, numero: int, anno: int) -> list:
    id_portale = str(documento.id_documento_portale or "").strip()
    if not id_portale:
        return []
    return [
        (deposito, riga) for deposito, riga in _righe_catalogo_pst(fascicolo, numero, anno)
        if str(riga.get("id_documento") or "").strip() == id_portale
    ]


def _schede_riscontro_pst(fascicolo, fonti: list) -> list[dict]:
    from pct.formatting import format_datetime_it
    from .http_depositi_portale import _scheda

    schede = [_scheda("Allineamento del fascicolo con PolisWeb", [
        ("Ultimo allineamento registrato", format_datetime_it(getattr(fascicolo, "last_sync_at", "")) or "Nessuno registrato"),
        ("Stato allineamento", str(getattr(fascicolo, "sync_status", "") or "").replace("_", " ")),
        ("Riscontro del documento", "Corrispondenza nel catalogo acquisito" if fonti else "Da verificare nel catalogo PolisWeb"),
        ("Consultazione del registro", "Eseguibile con «Verifica con PolisWeb»" if getattr(fascicolo, "tribunale", "") or getattr(fascicolo, "codice_ufficio_portale", "")
         else "Indicare l’ufficio giudiziario nel fascicolo"),
        ("Confronto con l’originale ministeriale", "Confronto dei byte da eseguire"),
    ])]
    visti = set()
    for deposito, riga in fonti:
        chiave = (getattr(deposito, "id_deposito_esterno", ""), riga["id_documento"])
        if chiave in visti:
            continue
        visti.add(chiave)
        schede.append(_scheda("Voce del catalogo PolisWeb", [
            ("ID documento sul portale", riga["id_documento"]), ("ID deposito sul portale", chiave[0]),
            ("Codice ufficio", riga["codice_ufficio_portale"]), ("Registro", riga.get("registro_portale")),
            ("Subprocedimento", riga.get("sub_procedimento")),
            ("Busta registrata in IUSENTRA", format_datetime_it(getattr(deposito, "registrato_il", ""))),
        ]))
    return schede


def _sentenze_da_acquisire(fascicolo, gestore, numero: int, anno: int) -> list[dict]:
    from flask import current_app
    from web.services.react_fascicoli_bridge import _documents
    from .http_inventario_documenti import campi_inventario_documento
    from .http_registro_cancelleria import _url_verifica_assistita

    candidati = {
        (str(riga["id_documento"]).strip(), str(riga.get("nome") or "").strip())
        for _, riga in _righe_catalogo_pst(fascicolo, numero, anno)
        if str(riga.get("id_documento") or "").strip()
        and any(re.search(r"(?<![a-z])sentenz[ae](?![a-z])", str(riga.get(campo) or ""), re.I)
                for campo in ("nome", "tipo", "tipo_atto"))
    }
    if not candidati:
        return []
    runtime = current_app.extensions.get("polisweb_aggiornamento_registro")
    canale_server = bool(runtime and runtime["canale"]() == "reale")
    azioni = {}
    for voce in _documents(fascicolo, gestore_fascicoli=gestore, solo_inventario=True):
        if (
            voce["catalogStatus"] == "waiting_for_acquisition"
            and voce["source"] == "PolisWeb / PST"
            and (voce["portalDocumentId"], voce["portalName"]) in candidati
            and (href := voce["actions"]["acquire"])
        ):
            link = link_acquisizione_documento_pst(href, fascicolo, numero, anno)
            identificativo = voce["portalDocumentId"]
            verifica = {"label": f"Verifica con PolisWeb · {identificativo}"}
            if canale_server and re.fullmatch(r"[a-z0-9_:/.-]+", identificativo, re.I):
                verifica["prompt"] = f"Verifica il fascicolo id {fascicolo.id} documento id ministeriale {identificativo} con PolisWeb"
            else:
                verifica["href"] = _url_verifica_assistita(fascicolo, identificativo)
            azioni.setdefault(identificativo, {
                "type": "client_card",
                "title": voce["name"],
                "fields": [
                    {"label": "Disponibilità", "value": "Da acquisire"},
                    *campi_inventario_documento(voce),
                ],
                "actions": [
                    {"label": f"Acquisisci · {identificativo}", "href": link},
                    verifica,
                ],
            })
    return list(azioni.values())


def link_acquisizione_documento_pst(href: str, fascicolo, numero: int, anno: int) -> str:
    url = urlsplit(href)
    parametri = dict(parse_qsl(url.query))
    parametri.update(
        single_document="1", non_duplicare_documenti="1",
        numero=str(numero) if numero else "", anno=str(anno) if anno else "",
        ufficio=fascicolo.tribunale or fascicolo.codice_ufficio_portale,
        ufficio_codice=fascicolo.codice_ufficio_portale,
    )
    parametri.update({
        chiave: valore for chiave in (
            "registro_portale", "tipo_registro", "sub_procedimento", "id_dfa",
            "id_fascicolo_portale", "servizio_pst", "ruolo_polisweb",
        ) if (valore := str(getattr(fascicolo, chiave, "") or "").strip())
    })
    return urlunsplit(url._replace(
        query=urlencode({chiave: valore for chiave, valore in parametri.items() if valore}),
        fragment="wizard-acquisizione",
    ))


def _passaggi_sentenza(pagine: list[tuple[int, str]]) -> list[tuple[str, tuple[int, ...]]]:
    from pct.procedure_completion.extractor import summarize_passage

    passaggi = {}
    for indice, (pagina, testo) in enumerate(pagine):
        for etichetta, modello in _SEGNAZIONI:
            if etichetta in passaggi or not (segnale := modello.search(testo)):
                continue
            resto = testo[segnale.end():].lstrip(" .:-\n")
            prossimi = [m.start() for _, regex in _SEGNAZIONI if (m := regex.search(resto))]
            if prossimi:
                resto = resto[:min(prossimi)]
            elif len(resto) < 150 and indice + 1 < len(pagine) and pagine[indice + 1][0] == pagina + 1:
                seguito = pagine[indice + 1][1]
                successive = [m.start() for _, regex in _SEGNAZIONI if (m := regex.search(seguito))]
                seguito = (seguito[:min(successive)] if successive else seguito).strip()
                if seguito:
                    resto += "\n" + seguito
                    passaggi[etichetta] = (
                        f"{etichetta} (pp. {pagina}–{pagina + 1}) — {summarize_passage(resto, max_chars=650)}",
                        (pagina, pagina + 1),
                    )
                    continue
            if resto.strip():
                passaggi[etichetta] = (
                    f"{etichetta} (p. {pagina}) — {summarize_passage(resto, max_chars=650)}", (pagina,),
                )
    if passaggi:
        return [passaggi[etichetta] for etichetta, _ in _SEGNAZIONI if etichetta in passaggi]
    distinti = pagine[:1] + (pagine[-1:] if len(pagine) > 1 else [])
    return [
        (f"Passaggio (p. {pagina}) — {summarize_passage(testo, max_chars=650)}", (pagina,))
        for pagina, testo in distinti
    ]



_FINE_DISPOSITIVO = re.compile(
    r"^[ \t]*(?:(?:così decis[oa]|depositat[oa] in cancelleria|firmato digitalmente)\b"
    r"|il (?:giudice|presidente|relatore|cancelliere)[ \t]*$)",
    re.I | re.M,
)


def _testo_sezione(pagine: list[tuple[int, str]], etichetta: str) -> tuple[str, int, int] | None:
    segnali = dict(_SEGNAZIONI)
    segnale = segnali[etichetta]
    altre_sezioni = [modello for nome, modello in _SEGNAZIONI if nome != etichetta]
    for indice, (prima, testo) in enumerate(pagine):
        trovato = segnale.search(testo)
        if not trovato:
            continue
        estratti = []
        ultima = prima
        for pagina, contenuto in pagine[indice:]:
            if pagina > ultima + 1:
                break
            parte = contenuto[trovato.end():] if pagina == prima else contenuto
            limiti = [
                fine.start() for modello in [_FINE_DISPOSITIVO, *altre_sezioni]
                if (fine := modello.search(parte))
            ]
            if limiti:
                parte = parte[:min(limiti)]
            parte = parte.lstrip(" .:-\n").rstrip() if pagina == prima else parte.strip()
            if parte:
                estratti.append(parte)
                ultima = pagina
            if limiti:
                break
        if estratti:
            return "\n\n".join(estratti), prima, ultima
    return None


def sentenza_cliente_http_payload(
    question: str, nome: str = "", numero: int = 0, anno: int = 0, sintesi: bool = False,
    ufficio: str = "", registro: str = "", subprocedimento: str = "", *, fascicolo_id: str = "", fascicolo_negato: bool = False, documento_id: str = "",
    impronta_allegato: str = "", solo_allegati: bool = False, impronta_documento: str = "", sezione: str = "",
    pagina_richiesta: int = 0, pagina_elenco: int = 0, solo_da_acquisire: bool = False, scarica: bool = False,
    riferimento_fascicolo: str = "",
) -> dict:
    from flask import g
    from .sentenza_riscontro import riscontro_parte_sentenza
    from pct.document_crypto import decrypt_doc
    from pct.pec_case_identity import document_case_identity_evidence
    from pct.template_atti_lex_service import clienti_per_riferimento, normalize_text
    from web.bootstrap.fascicoli_document_helpers import nome_documento_operativo, percorso_documento_lettura
    from web.helpers import get_clienti, get_fascicoli
    from web.services.clienti_visibilita import cliente_visibile, loader_clienti_visibili
    from web.services.document_ocr_documento import MAX_DOCUMENTO_BYTES, conta_pagine, riconosci_pagina
    from web.services.document_tools import DocumentToolError

    def risposta(testo: str, blocchi: list[dict] | None = None, *, riferimento_pdf: str = "") -> dict:
        payload = direct_answer_payload(question, testo, query_type="sentenza_cliente")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Fascicolo IUSENTRA", "renderer_blocks": blocchi}
        if riferimento_pdf:
            payload["riferimento_sentenza"] = riferimento_pdf
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fascicoli.leggi"):
        return risposta("Il profilo attivo non consente di consultare le sentenze dei fascicoli.")
    sezione = sezione or richiesta_sezione_sentenza(question)
    scarica = scarica or richiesta_download_sentenza(question)
    operazione = "Sintetizza la" if sintesi else "Mostra la"
    if scarica:
        operazione = "Scarica la"
    if sezione:
        operazione = f"Mostra {_FORMULE_SEZIONI[sezione][1]} della"
    oggetto = "sentenza allegata" if solo_allegati else "sentenza"
    qualificatori = (f"; registro {registro}" if registro else "")
    if subprocedimento:
        qualificatori += f"; subprocedimento {subprocedimento}"
    fonte = None
    try:
        gestore = get_fascicoli()
        if fascicolo_negato:
            return risposta("Il fascicolo indicato non è accessibile con il profilo attivo.")
        cliente = None
        if fascicolo_id or riferimento_fascicolo:
            from pct.pec_case_identity import _case_role
            from .fascicolo_accesso import fascicoli_per_riferimento

            corrispondenti = fascicoli_per_riferimento(gestore, riferimento_fascicolo, fascicolo_id)
            if not corrispondenti:
                return risposta("Il fascicolo indicato non è accessibile con il profilo attivo.")
            if len(corrispondenti) > 1:
                return risposta("Più fascicoli visibili corrispondono. Indica il numero interno o l’ID del fascicolo.")
            ruolo = _case_role(corrispondenti[0])
            if id_cliente := corrispondenti[0].id_cliente:
                cliente = loader_clienti_visibili(get_clienti)().get(id_cliente)
            if ruolo:
                numero, anno = map(int, ruolo)
            if not riferimento_fascicolo:
                sintesi = sintesi or bool(_SINTESI.search(question))
        else:
            clienti = loader_clienti_visibili(get_clienti)().tutti(stato=None)
            candidati = clienti_per_riferimento(list(clienti), normalize_text(nome))
            if len(candidati) > 1:
                sede = f" presso {ufficio}" if ufficio else ""
                apertura = f"{operazione} {oggetto}"
                if pagina_richiesta:
                    apertura = f"Mostra la pagina {pagina_richiesta} della {oggetto}"
                azioni = [{
                    "label": f"{candidato.nome_completo} · ID {candidato.id}",
                    "prompt": f"{apertura} del cliente ID {candidato.id} RG {numero}/{anno}{sede}{qualificatori}",
                } for candidato in candidati[:_SENTENZE_PER_PAGINA]]
                testo = "Più schede cliente visibili corrispondono. Scegli la scheda oppure indica il codice fiscale o l’ID."
                if len(candidati) > len(azioni):
                    testo += f" Sono mostrate {len(azioni)} delle {len(candidati)} schede corrispondenti."
                return risposta(testo, [{"type": "actions", "title": "Scegli il cliente", "items": azioni}])
            if not candidati or not cliente_visibile(candidati[0].id):
                return risposta("Non ho trovato una scheda cliente visibile con questo riferimento.")
            cliente = candidati[0]
            fascicoli = [f for f in gestore.cerca(id_cliente=cliente.id, archiviati=True) if f.id_cliente == cliente.id]
            per_rg, corrispondenti = _fascicoli_per_rg(fascicoli, numero, anno, ufficio)
            if ufficio and per_rg and not corrispondenti:
                return risposta(f"Per RG {numero}/{anno} l’ufficio «{ufficio}» non coincide con quello registrato nei fascicoli visibili del cliente.")
        if registro or subprocedimento:
            corrispondenti = fascicoli_per_registro(corrispondenti, registro, subprocedimento)
            if not corrispondenti:
                return risposta(f"Nessun fascicolo visibile per RG {numero}/{anno} corrisponde al registro o al subprocedimento indicato.")
        if len(corrispondenti) > 1:
            blocchi = []
            if not ufficio:
                uffici = sorted({f.tribunale or f.codice_ufficio_portale for f in corrispondenti
                                 if f.tribunale or f.codice_ufficio_portale})
                azioni = []
                for sede in uffici:
                    _, esatti = _fascicoli_per_rg(corrispondenti, numero, anno, sede)
                    if len(esatti) == 1:
                        azioni.append({
                            "label": sede,
                            "prompt": f"{operazione} {oggetto} del cliente “{nome}” con RG {numero}/{anno} ufficio {sede}{qualificatori}",
                        })
                if azioni:
                    blocchi.append({"type": "actions", "title": "Uffici giudiziari registrati", "items": azioni})
                if len(azioni) == len(corrispondenti):
                    return risposta(f"Più fascicoli del cliente hanno RG {numero}/{anno}. Indica anche l’ufficio giudiziario.", blocchi)
            for caso in corrispondenti:
                campi = [{"label": "ID fascicolo", "value": caso.id}]
                for etichetta, valore in (
                    ("Ufficio", caso.tribunale or caso.codice_ufficio_portale),
                    ("Registro", caso.registro_portale or caso.tipo_registro), ("Subprocedimento", caso.sub_procedimento),
                ):
                    if valore:
                        campi.append({"label": etichetta, "value": str(valore)})
                blocchi.append({
                    "type": "client_card", "title": caso.titolo, "fields": campi,
                    "actions": [{
                        "label": "Scegli questo fascicolo",
                        "prompt": f"{operazione} {oggetto} del fascicolo ID {caso.id}",
                    }],
                })
            return risposta(f"Più fascicoli del cliente hanno RG {numero}/{anno}. Scegli il fascicolo per registro o subprocedimento.", blocchi)
        con_rg = bool(numero and anno)
        riferimento_fonte = f"RG {numero}/{anno}" if con_rg else "fascicolo aperto"
        def elenco_da_acquisire(acquisizioni, fascicolo, nota="", pagina=1):
            per_pagina = _SENTENZE_PER_PAGINA
            pagine = (len(acquisizioni) + per_pagina - 1) // per_pagina
            if pagina > pagine:
                return risposta(f"Ultima pagina delle sentenze da acquisire disponibile {pagine}.")
            offset = (pagina - 1) * per_pagina
            righe = acquisizioni[offset:offset + per_pagina]
            testo = (
                f"Il catalogo PolisWeb già acquisito riporta {len(acquisizioni)} "
                f"{'sentenza' if len(acquisizioni) == 1 else 'sentenze'} per RG {numero}/{anno}"
                f" · {fascicolo.tribunale or fascicolo.codice_ufficio_portale}. "
                "Acquisisci il PDF attraverso IUSENTRA per poterlo visualizzare o chiedere una sintesi."
            )
            if pagine > 1:
                testo += f" Pagina {pagina} di {pagine}."
                azioni = []
                for etichetta, numero_pagina in (("Pagina precedente", pagina - 1), ("Pagina successiva", pagina + 1)):
                    if 1 <= numero_pagina <= pagine:
                        azioni.append({
                            "label": etichetta,
                            "prompt": f"Elenca le sentenze da acquisire del fascicolo id {fascicolo.id} pagina {numero_pagina}",
                        })
                righe.append({"type": "actions", "title": "Sentenze da acquisire", "items": azioni})
            return risposta(testo + (f" {nota}" if nota else ""), righe)

        if solo_da_acquisire:
            fascicolo = corrispondenti[0] if corrispondenti else None
            acquisizioni = _sentenze_da_acquisire(fascicolo, gestore, numero, anno) if fascicolo and con_rg else []
            if not acquisizioni:
                return risposta("Nel catalogo PolisWeb già acquisito non risultano sentenze in attesa di acquisizione per questo fascicolo.")
            return elenco_da_acquisire(acquisizioni, fascicolo, pagina=pagina_elenco)

        risultati = [] if impronta_allegato or solo_allegati else _sentenze(corrispondenti)
        if documento_id:
            risultati = [(f, d) for f, d in risultati if str(d.id).casefold() == documento_id.casefold()]
            if len(risultati) != 1:
                return risposta("La sentenza selezionata non è disponibile nel fascicolo indicato.")
        fascicolo = corrispondenti[0] if corrispondenti else None
        verifica = ""
        prima = None
        fonti_pst = []
        descrizione_fonte = "archiviata"
        if (pagina_elenco and not solo_allegati) or len(risultati) > 1:
            from .http_depositi_portale import _scheda

            if not risultati:
                return risposta("Non risultano sentenze archiviate nel fascicolo indicato.")
            per_pagina = _SENTENZE_PER_PAGINA
            pagine = (len(risultati) + per_pagina - 1) // per_pagina
            pagina = pagina_elenco or 1
            if pagina > pagine:
                return risposta(f"Ultima pagina delle sentenze archiviate disponibile {pagine}.")
            schede = []
            offset = (pagina - 1) * per_pagina
            for fascicolo, documento in risultati[offset:offset + per_pagina]:
                riferimento = f"sentenza id {documento.id} del fascicolo id {fascicolo.id}"
                scheda = _scheda(documento.nome, [
                    ("ID documento", documento.id), ("Fascicolo", fascicolo.titolo),
                    ("Ufficio", fascicolo.tribunale or fascicolo.codice_ufficio_portale),
                    ("ID ministeriale", documento.id_documento_portale),
                ])
                scheda["actions"] = [
                    {"label": "Mostra il PDF", "prompt": f"Mostra la {riferimento}"},
                    {"label": "Sintetizza la sentenza", "prompt": f"Sintetizza la {riferimento}"},
                ]
                schede.append(scheda)
            if pagine > 1:
                navigazione = []
                for etichetta, numero_pagina in (("Pagina precedente", pagina - 1), ("Pagina successiva", pagina + 1)):
                    if 1 <= numero_pagina <= pagine:
                        navigazione.append({
                            "label": etichetta,
                            "prompt": f"Elenca le sentenze archiviate del fascicolo ID {fascicolo.id} pagina {numero_pagina}",
                        })
                schede.append({"type": "actions", "title": "Sentenze archiviate", "items": navigazione})
            return risposta(
                f"Ho trovato {len(risultati)} sentenze. Pagina {pagina} di {pagine}. Scegli il documento da aprire o sintetizzare.",
                schede,
            )
        if risultati:
            fascicolo, documento = risultati[0]
            percorso_stem = f"/fascicoli/{quote(str(fascicolo.id), safe='')}/documenti/{quote(str(documento.id), safe='')}"
            filename = documento.nome
            percorso = percorso_documento_lettura(gestore, fascicolo.id, documento.id)
            if percorso.stat().st_size > MAX_DOCUMENTO_BYTES:
                return risposta("Il file supera il limite del lettore interattivo di IUSENTRA.")
            dati = decrypt_doc(percorso.read_bytes())
            from hashlib import sha256

            impronta = sha256(dati).hexdigest()
            if impronta_documento and impronta_documento != impronta:
                return risposta("La sentenza è cambiata. Riapri la richiesta in Lex per consultare il PDF aggiornato.")
            scelta = f"sentenza id {documento.id} del fascicolo id {fascicolo.id} con impronta {impronta}"
            voci = [
                {"label": "Apri il PDF della sentenza", "href": f"{percorso_stem}/visualizza?impronta={impronta}"},
                {"label": "Scarica la sentenza originale", "kind": "download",
                 "href": f"{percorso_stem}/scarica?impronta={impronta}"},
            ]
            filename = nome_documento_operativo(documento, percorso, dati)
            totale = conta_pagine(dati, filename)
            prima = riconosci_pagina(dati, filename, 1)
            testo_iniziale = "\n".join(prima.paragraphs)
            intestazione = document_case_identity_evidence(testo_iniziale, fascicolo)
            parte = riscontro_parte_sentenza(testo_iniziale, fascicolo, cliente)
            conflitti = list(intestazione["conflicts"])
            if parte["conflitto"]:
                conflitti.append(parte["conflitto"])
            if conflitti:
                return risposta("L’intestazione del PDF è in conflitto con il fascicolo. " + " · ".join(conflitti) + ".")
            if ufficio and intestazione["office_match"]:
                verifica = " L’ufficio indicato coincide con quello registrato e con l’intestazione del PDF."
            elif ufficio:
                verifica = " L’ufficio coincide con quello registrato nel fascicolo. L’intestazione del PDF non ha fornito una conferma."
            elif intestazione["office_match"]:
                verifica = " L’ufficio registrato coincide con l’intestazione del PDF."
            else:
                verifica = " L’intestazione del PDF non ha fornito una conferma dell’ufficio giudiziario."
            if parte["stato"] == "identificativo":
                verifica += " L’identificativo della parte letto nell’epigrafe coincide con l’anagrafica del cliente."
            elif parte["stato"] == "nominativo":
                verifica += " Il nominativo del cliente compare tra le parti nell’epigrafe."
            if con_rg:
                fonti_pst = _fonti_catalogo_pst(fascicolo, documento, numero, anno)
            if fonti_pst:
                verifica += " L’identificativo del documento, il RG e il codice dell’ufficio coincidono con il catalogo PolisWeb già acquisito nel fascicolo."
                registro_catalogo = fascicolo.registro_portale or fascicolo.tipo_registro
                if registro_catalogo:
                    verifica += f" Registro verificato nel catalogo: {registro_catalogo}."
                if fascicolo.sub_procedimento:
                    verifica += f" Subprocedimento verificato: {fascicolo.sub_procedimento}."
            trovato = f"Ho trovato «{documento.nome}» nel fascicolo «{fascicolo.titolo}»."
        elif fascicolo:
            if not con_rg:
                return risposta("Nel fascicolo aperto non ci sono sentenze archiviate. Per il confronto con PEC o PolisWeb serve il R.G. del fascicolo.")
            allegati = []
            motivo_pec = ""
            if utente.ha_permesso("messaggi.leggi"):
                from itertools import chain

                from .sentenza_pec import iter_sentenze_eml_fascicolo_verificate, iter_sentenze_pec_verificate
                from web.services.document_tools import DocumentToolError

                try:
                    viste = set()
                    for voce in chain(
                        iter_sentenze_eml_fascicolo_verificate(
                            gestore, fascicolo, impronta_scelta=impronta_allegato, cliente=cliente,
                        ),
                        iter_sentenze_pec_verificate(
                            fascicolo, anno, impronta_scelta=impronta_allegato, cliente=cliente,
                        ),
                    ):
                        if voce.impronta in viste:
                            continue
                        viste.add(voce.impronta)
                        if len(allegati) == 1:
                            allegati[0] = allegati[0].metadati()
                        allegati.append(voce.metadati() if allegati else voce)
                        if impronta_allegato:
                            break
                except DocumentToolError as exc:
                    motivo_pec = str(exc)
            if not allegati:
                if impronta_allegato:
                    return risposta(motivo_pec or "La sentenza allegata selezionata non è disponibile o non coincide più con il fascicolo.")
                if solo_allegati:
                    return risposta(motivo_pec or "Non risultano sentenze allegate verificabili nelle comunicazioni accessibili del fascicolo.")
                acquisizioni = _sentenze_da_acquisire(fascicolo, gestore, numero, anno)
                if acquisizioni:
                    return elenco_da_acquisire(acquisizioni, fascicolo, nota=motivo_pec)
                if motivo_pec:
                    return risposta(motivo_pec)
                if utente.ha_permesso("messaggi.leggi"):
                    return risposta(f"Non ho trovato una sentenza archiviata o un allegato PEC con intestazione verificabile per RG {numero}/{anno}.")
                return risposta(f"Non ho trovato una sentenza archiviata nei fascicoli visibili del cliente per RG {numero}/{anno}.")
            if len(allegati) > 1 or (solo_allegati and not sintesi):
                from .http_depositi_portale import _scheda

                per_pagina = _SENTENZE_PER_PAGINA
                pagina = pagina_elenco or 1
                pagine = (len(allegati) + per_pagina - 1) // per_pagina
                if pagina > pagine:
                    return risposta(f"Ultima pagina delle sentenze allegate disponibile {pagine}.")
                offset = (pagina - 1) * per_pagina
                schede = []
                for allegato in allegati[offset:offset + per_pagina]:
                    impronta = allegato.impronta
                    riferimento = f"sentenza allegata con impronta {impronta} del fascicolo id {fascicolo.id}"
                    fonte_allegato = "EML archiviato" if allegato.href.startswith("/fascicoli/") else "PEC"
                    campi = [
                        ("Fascicolo", fascicolo.titolo), ("Provenienza", fonte_allegato),
                        ("Pagine del PDF", allegato.totale), ("Impronta dell’allegato originale", impronta),
                    ]
                    if allegato.riscontro_parte == "identificativo":
                        campi.append(("Identificativo della parte", "Conforme all’anagrafica"))
                    scheda = _scheda(allegato.nome, campi)
                    scheda["actions"] = [
                        {"label": "Mostra il PDF", "prompt": f"Mostra la {riferimento}"},
                        {"label": "Sintetizza la sentenza", "prompt": f"Sintetizza la {riferimento}"},
                        {"label": "Scarica la sentenza originale", "kind": "download", "href": allegato.download_href},
                        {"label": "Apri il messaggio d’origine", "href": allegato.messaggio_href},
                    ]
                    schede.append(scheda)
                testo = ("Più PDF nelle comunicazioni corrispondono. Scegli quale aprire o sintetizzare."
                         if len(allegati) > 1 else "Ho trovato una sentenza allegata nelle comunicazioni.")
                if pagine > 1:
                    azioni = []
                    for etichetta, numero_pagina in (("Pagina precedente", pagina - 1), ("Pagina successiva", pagina + 1)):
                        if 1 <= numero_pagina <= pagine:
                            azioni.append({
                                "label": etichetta,
                                "prompt": f"Elenca le sentenze allegate del fascicolo id {fascicolo.id} pagina {numero_pagina}",
                            })
                    schede.append({"type": "actions", "title": "Sentenze allegate", "items": azioni})
                    testo += f" Sentenze allegate {len(allegati)}. Pagina {pagina} di {pagine}."
                return risposta(testo + (f" {motivo_pec}" if motivo_pec else ""), schede)
            allegato = allegati[0]
            filename, dati, totale, prima = allegato.nome, allegato.dati, allegato.totale, allegato.prima
            voci = [{"label": "Apri il PDF della sentenza", "href": allegato.href}, {
                "label": "Apri la PEC originale", "href": allegato.messaggio_href,
            }, {
                "label": "Scarica la sentenza originale", "kind": "download", "href": allegato.download_href,
            }]
            impronta = allegato.impronta
            scelta = f"sentenza allegata con impronta {impronta} del fascicolo id {fascicolo.id}"
            if allegato.href.startswith("/fascicoli/"):
                descrizione_fonte = "nell’EML archiviato"
                trovato = f"Ho trovato «{filename}» in un messaggio EML archiviato nel fascicolo «{fascicolo.titolo}»."
            else:
                descrizione_fonte = "ricevuta via PEC"
                trovato = f"Ho trovato «{filename}» nella PEC per il fascicolo «{fascicolo.titolo}»."
            verifica = " R.G. e ufficio giudiziario coincidono con l’intestazione del PDF."
            if allegato.riscontro_parte == "identificativo":
                verifica += " L’identificativo della parte letto nell’epigrafe coincide con l’anagrafica del cliente."
            elif allegato.riscontro_parte == "nominativo":
                verifica += " Il nominativo del cliente compare tra le parti riconosciute nell’epigrafe."
            else:
                verifica += " Il nome del cliente compare nell’intestazione. Il riscontro come parte identificata nell’epigrafe è assente."
            if motivo_pec:
                verifica += f" {motivo_pec}"
        else:
            return risposta(f"Non ho trovato una sentenza archiviata nei fascicoli visibili del cliente per RG {numero}/{anno}.")
        cliente_collegato = cliente if cliente and cliente.id == fascicolo.id_cliente else None
        if cliente_collegato and utente.ha_permesso("clienti.leggi") and cliente_visibile(cliente_collegato.id):
            voci.extend([
                {"label": "Leggi l’anagrafica del cliente della sentenza",
                 "prompt": f"Leggi l’anagrafica del cliente ID {cliente_collegato.id}"},
                {"label": "Apri la cartella del cliente della sentenza",
                 "href": f"/clienti/{quote(cliente_collegato.id, safe='')}/cartella"},
            ])
        else:
            cliente_collegato = None
        if risultati and con_rg and utente.ha_permesso("messaggi.leggi"):
            voci.append({
                "label": "Cerca altre sentenze nelle comunicazioni",
                "prompt": f"Elenca le sentenze allegate del fascicolo id {fascicolo.id}",
            })
        if not sintesi and not sezione:
            voci.append({"label": "Sintetizza questo PDF", "prompt": f"Sintetizza la {scelta}"})
            voci.extend({"label": f"Mostra {titolo}", "prompt": f"Mostra {titolo} della {scelta}"}
                        for _, titolo in _FORMULE_SEZIONI.values())
        intestazione_fonte = f"Sentenza · {riferimento_fonte}"
        if fascicolo.tribunale or ufficio:
            intestazione_fonte += f" · {fascicolo.tribunale or ufficio}"
        if con_rg and utente.ha_permesso("fascicoli.scrivi") and (
            fascicolo.tribunale or fascicolo.codice_ufficio_portale
        ):
            verifica += " Puoi chiedere un riscontro aggiornato dal registro del fascicolo."
            voci.append({
                "label": "Apri Aggiorna dal registro",
                "href": f"/fascicoli/{quote(str(fascicolo.id), safe='')}#telematico",
            })
            voci.append({
                "label": "Aggiorna dal registro in Lex",
                "prompt": f"Aggiorna il fascicolo id {fascicolo.id} dal registro",
            })
        if fonti_pst:
            voci.append({"label": "Apri il fascicolo con il catalogo PolisWeb", "href": f"/fascicoli/{quote(str(fascicolo.id), safe='')}"})
        if con_rg and (fascicolo.tribunale or fascicolo.codice_ufficio_portale):
            id_locale = f" documento id {documento.id} con impronta {impronta}" if risultati else ""
            id_polisweb = str(documento.id_documento_portale or "").strip() if risultati else ""
            if id_polisweb:
                etichetta = "Verifica con PolisWeb"
            else:
                etichetta = "Verifica i dati del fascicolo con PolisWeb"
                verifica += (" Per confrontare il PDF con la copia ministeriale serve una copia archiviata "
                             "con identificativo PolisWeb.")
            voci.append({
                "label": etichetta,
                "prompt": f"Verifica il fascicolo id {fascicolo.id}{id_locale} con PolisWeb",
            })
        fonte = {"type": "actions", "title": intestazione_fonte, "items": voci}
        schede_pst = _schede_riscontro_pst(fascicolo, fonti_pst) if con_rg else []
        if risultati:
            from .http_depositi_portale import _scheda

            parte_pdf = {
                "identificativo": "Identificativo coincidente", "nominativo": "Nominativo coincidente",
            }.get(parte["stato"], "Riscontro assente")
            schede_pst.insert(0, _scheda("Riscontro sull’intestazione del PDF", [
                ("Ufficio registrato", fascicolo.tribunale or fascicolo.codice_ufficio_portale),
                ("Ufficio letto nel PDF", intestazione["source_office"]),
                ("Confronto ufficio", "Coincide" if intestazione["office_match"] else "Riscontro assente"),
                ("RG registrato", fascicolo.rg_completo),
                ("RG letto nel PDF", intestazione["source_rg"]),
                ("Confronto RG", "Coincide" if intestazione["rg_match"] else "Riscontro assente"),
                ("Parte nell’epigrafe", parte_pdf),
                ("ID cliente collegato", cliente_collegato.id if cliente_collegato else ""),
                ("SHA-256 del PDF archiviato", impronta),
            ]))
        if scarica:
            download = next(voce for voce in voci if voce.get("kind") == "download")
            fonte["items"] = [download, *[voce for voce in voci if voce is not download]]
            return risposta(trovato + verifica, [*schede_pst, fonte], riferimento_pdf=scelta)
        if pagina_richiesta:
            if pagina_richiesta > totale:
                return risposta(f"Il PDF della sentenza ha {totale} pagine. Indica una pagina da 1 a {totale}.", [fonte])
            href_pagina = f"{voci[0]['href']}#page={pagina_richiesta}"
            voci.insert(0, {"label": f"Apri il PDF a pagina {pagina_richiesta}", "href": href_pagina})
            return risposta(f"Pagina {pagina_richiesta} di {totale}. {trovato}{verifica}", [
                {"type": "sentenza_pdf", "title": f"{filename} · pagina {pagina_richiesta}", "href": href_pagina},
                *schede_pst, fonte,
            ], riferimento_pdf=scelta)
        if not sintesi and not sezione:
            return risposta(trovato + verifica, [
                {"type": "sentenza_pdf", "title": filename, "href": voci[0]["href"]}, *schede_pst, fonte,
            ], riferimento_pdf=scelta)
        pagine = []
        mancanti = []
        ocr = False
        for n in range(1, totale + 1):
            try:
                pagina = prima if n == 1 else riconosci_pagina(dati, filename, n)
            except DocumentToolError:
                mancanti.append(n)
                continue
            testo = "\n".join(pagina.paragraphs).strip()
            if testo:
                pagine.append((n, testo))
                ocr |= pagina.origine == "ocr"
            else:
                mancanti.append(n)
        if not pagine:
            return risposta("Il lettore non ha restituito testo sufficiente.", [fonte])
        avvisi = ["Verifica i passaggi riconosciuti con OCR sul PDF."] if ocr else []
        if mancanti:
            avvisi.append("Pagine senza testo estratto: " + ", ".join(map(str, mancanti)))
            verifica += " La lettura testuale è parziale. Le pagine indicate restano disponibili nel PDF."
        if sezione:
            titolo, formula = _FORMULE_SEZIONI[sezione]
            estratto = _testo_sezione(pagine, titolo)
            if not estratto:
                return risposta(f"Nel testo leggibile non ho individuato una sezione esplicita per {formula}.", [fonte])
            testo, prima_pagina, ultima_pagina = estratto
            riferimento_pagine = (f"Pagina {prima_pagina}" if prima_pagina == ultima_pagina
                                   else f"Pagine {prima_pagina}–{ultima_pagina}")
            if len(testo) > 9000:
                testo = testo[:9000] + "…"
                avvisi.append("Estratto interrotto per lunghezza. Apri il PDF per leggere il seguito.")
            blocco = {"type": "document_text", "title": titolo, "subtitle": riferimento_pagine,
                      "text": testo, "items": avvisi}
            fonte["items"].insert(0, {"label": f"Apri il PDF a pagina {prima_pagina}",
                                      "href": f"{voci[0]['href']}#page={prima_pagina}"})
            return risposta(f"{titolo} della sentenza {descrizione_fonte}. {riferimento_pagine}.{verifica}",
                            [blocco, *schede_pst, fonte], riferimento_pdf=scelta)
        passaggi = _passaggi_sentenza(pagine)
        pagine_citate = dict.fromkeys(pagina for _, numeri in passaggi for pagina in numeri)
        pdf_href = voci[0]["href"].split("#", 1)[0]
        fonte["items"][:0] = [
            {"label": f"Apri il PDF a pagina {pagina}", "href": f"{pdf_href}#page={pagina}"}
            for pagina in pagine_citate
        ]
        blocco = {
            "type": "document_text", "title": "Sintesi per estratti", "subtitle": f"{filename} · {len(pagine)} pagine lette su {totale}",
            "text": "\n\n".join(testo for testo, _ in passaggi), "items": avvisi,
        }
        riferimento_sintesi = f"per {riferimento_fonte}" if con_rg else f"nel fascicolo «{fascicolo.titolo}»"
        return risposta(f"Sintesi della sentenza {descrizione_fonte} {riferimento_sintesi}.{verifica}",
                        [blocco, *schede_pst, fonte], riferimento_pdf=scelta)
    except Exception:
        _LOG.exception("Lettura della sentenza del fascicolo non riuscita")
        return risposta("La sentenza non è disponibile per la lettura in questa richiesta.", [fonte] if fonte else None)
