"""Lettura diretta di un documento autorizzato nel fascicolo o nella cartella cliente."""
from __future__ import annotations

import re
import unicodedata
from pathlib import Path
from urllib.parse import quote

from .formatting.ui_payloads import direct_answer_payload

_ID_DOCUMENTO_PORTALE = re.compile(r"id (?:sul portale|portale|ministeriale)\s+(.+)", re.I)
_CARATTERI_PER_PARTE = 4500
_CORRISPONDENZE_PER_PAGINA = 8
_PAGINA_CORRISPONDENZE = re.compile(r"\s+corrispondenze pagina ([1-9]\d{0,5})[.!?]?\s*$", re.I)


def separa_pagina_corrispondenze(domanda: str) -> tuple[str, int]:
    if match := _PAGINA_CORRISPONDENZE.search(domanda):
        return domanda[:match.start()], int(match[1])
    return domanda, 1
_PAGINE_NATIVE = {".pdf", ".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp"}


def _pagina_corrispondenze(voci: list, numero: int, domanda: str) -> tuple[list, int, list[dict]]:
    pagine = (len(voci) + _CORRISPONDENZE_PER_PAGINA - 1) // _CORRISPONDENZE_PER_PAGINA
    inizio = (numero - 1) * _CORRISPONDENZE_PER_PAGINA
    domanda_base, _ = separa_pagina_corrispondenze(domanda)
    domanda_base = domanda_base.rstrip(" .!?")
    azioni = [
        {"label": titolo, "prompt": f"{domanda_base} corrispondenze pagina {indice}"}
        for titolo, indice in (("Pagina precedente", numero - 1), ("Pagina successiva", numero + 1))
        if 1 <= indice <= pagine
    ]
    return voci[inizio:inizio + _CORRISPONDENZE_PER_PAGINA], pagine, azioni


def _modalita_documento(azione: str, pagina: str | None, parte: str | None) -> str:
    azione = azione.casefold()
    if azione.startswith("scarica"):
        return "scarica_parte" if pagina or parte else "scarica"
    if azione.startswith(("apri", "visualizza")) and not (pagina or parte):
        return "anteprima"
    return "testo"


def riferimento_documento_cliente(question: str) -> tuple[str, str, int, int, str] | None:
    match = re.fullmatch(
        r"\s*(leggi(?:mi)?|mostra(?:mi)?|trascrivi(?:mi)?|apri(?:mi)?|visualizza|scarica(?:mi)?)\s+(?:(?:il )?testo\s+(?:del |di )?)?"
        r"(?:il )?(?:documento|file)\s+(.+?)"
        r"(?:\s+(?:del|di) cliente\s+(.+?))?"
        r"(?:\s+pagina ([1-9]\d{0,3}))?(?:\s+parte ([1-9]\d{0,4}))?\s*[?!]?\s*",
        question,
        re.I,
    )
    if not match:
        return None
    azione, nome, cliente, pagina, parte = match.groups()
    modalita = _modalita_documento(azione, pagina, parte)
    return nome.strip(" “„”«»\""), (cliente or "").strip(" “„”«»\""), int(pagina or 1), int(parte or 1), modalita


def riferimento_documento_fascicolo(question: str) -> tuple[str, str, int, int, str] | None:
    match = re.fullmatch(
        r"\s*(leggi(?:mi)?|mostra(?:mi)?|trascrivi(?:mi)?|apri(?:mi)?|visualizza|scarica(?:mi)?)\s+"
        r"(?:(?:il )?testo\s+(?:del |di )?)?(?:il )?(?:documento|file)\s+(.+?)"
        r"\s+(?:del|nel) fascicolo\s+(.+?)"
        r"(?:\s+pagina ([1-9]\d{0,3}))?(?:\s+parte ([1-9]\d{0,4}))?\s*[?!]?\s*",
        question,
        re.I,
    )
    if not match:
        return None
    azione, nome, fascicolo, pagina, parte = match.groups()
    modalita = _modalita_documento(azione, pagina, parte)
    return nome.strip(' “„”«»"'), fascicolo.strip(' “„”«»"'), int(pagina or 1), int(parte or 1), modalita


def riferimento_sintesi_documento(question: str) -> tuple[str, str, str, int, int | None] | None:
    match = re.fullmatch(
        r"\s*(?:(?:riassumi(?:mi)?|sintetizza)\s+(?:il )?"
        r"|(?:fammi|mostrami|dammi)\s+(?:una )?sintesi\s+(?:del |di un )?)"
        r"(?:documento|file)\s+(.+?)"
        r"(?:\s+(?:del|nel) fascicolo\s+(.+?)|\s+del cliente\s+(.+?))?"
        r"(?:\s+da pagina ([1-9]\d{0,3})\s+a pagina ([1-9]\d{0,3}))?\s*[?!]?\s*",
        question,
        re.I,
    )
    if not match:
        return None
    nome, fascicolo, cliente, prima, ultima = match.groups()
    riferimenti = tuple((valore or "").strip(' “„”«»"') for valore in (nome, fascicolo, cliente))
    return *riferimenti, int(prima or 1), int(ultima) if ultima else None



def riferimento_informazioni_documento(question: str) -> tuple[str, str, str] | None:
    match = re.fullmatch(
        r"\s*(?:(?:mostra(?:mi)?|leggi(?:mi)?|dammi)\s+)?"
        r"(?:(?:le|i|la)\s+)?(?:informazioni|metadati|dettagli|note|etichette|provenienza|data)"
        r"\s+(?:del|sul)\s+(?:documento|file)\s+(.+?)"
        r"(?:\s+(?:del|nel) fascicolo\s+(.+?)|\s+del cliente\s+(.+?))?[?!]?\s*",
        question,
        re.I,
    )
    if not match:
        return None
    return tuple((valore or "").strip(' “„”«»"') for valore in match.groups())


def _scheda_informazioni_documento(fascicolo, documento) -> dict:
    from pct.bozze_passi.modello import etichette_visibili
    from web.services.react_fascicoli_bridge import _bytes_label, _date_label_optional, _enum_value, _source_label_for_document

    tags = etichette_visibili(documento)
    campi = [
        ("Fascicolo", fascicolo.titolo),
        ("ID documento", documento.id),
        ("Tipo registrato", _enum_value(documento.tipo)),
        ("Data documento", _date_label_optional(documento.data_documento) or "Assente"),
        ("Caricato il", _date_label_optional(documento.data_caricamento)),
        ("Caricato da", documento.caricato_da),
        ("Dimensione", _bytes_label(documento.dimensione_bytes)),
        ("Provenienza", _source_label_for_document(documento)),
        ("Nome originale", documento.nome_originale),
        ("Servizio telematico", documento.servizio_portale),
        ("Nome nel portale", documento.nome_portale),
        ("Tipo di atto nel portale", documento.tipo_atto_portale),
        ("Mittente nel portale", documento.mittente_portale),
        ("Data deposito", _date_label_optional(documento.data_deposito_portale)),
        ("ID documento nel portale", documento.id_documento_portale),
        ("Etichette", ", ".join(tags) or "Assenti"),
        ("Note", documento.note or "Assenti"),
    ]
    return {
        "type": "client_card",
        "title": documento.nome,
        "fields": [{"label": label, "value": str(valore)} for label, valore in campi if valore],
    }


def _titoli(documento) -> tuple[str, ...]:
    return tuple(str(getattr(documento, campo, "") or "").strip() for campo in ("nome", "nome_originale", "nome_portale"))


def _seleziona_documenti(fascicoli, riferimento: str, *, consenti_id_portale: bool = False) -> list:
    from pct.template_atti_lex_service import normalize_text

    id_portale = _ID_DOCUMENTO_PORTALE.fullmatch(riferimento) if consenti_id_portale else None
    prefisso_id = riferimento.lower().startswith("id ")
    if id_portale:
        chiave = id_portale[1].strip(' “„”«»"').casefold()
    else:
        chiave = riferimento[3:].strip().casefold() if prefisso_id else normalize_text(riferimento)
    letterale = unicodedata.normalize("NFC", riferimento.strip()).casefold()
    if not letterale or (prefisso_id and not chiave):
        return []
    letterali, esatti, nomi_senza_estensione = [], [], []
    for fascicolo in fascicoli:
        for documento in fascicolo.documenti:
            if not getattr(documento, "id", None) or getattr(documento, "eliminato_il", ""):
                continue
            if prefisso_id:
                identificativo = documento.id_documento_portale if id_portale else documento.id
                if chiave == str(identificativo or "").casefold():
                    esatti.append((fascicolo, documento))
                continue
            nomi = _titoli(documento)
            possibili_riferimenti = (*nomi, documento.id)
            if letterale in {unicodedata.normalize("NFC", nome).casefold() for nome in possibili_riferimenti}:
                letterali.append((fascicolo, documento))
            elif chiave and chiave in {normalize_text(nome) for nome in possibili_riferimenti}:
                esatti.append((fascicolo, documento))
            elif chiave and chiave in {normalize_text(Path(nome).stem) for nome in nomi if nome}:
                nomi_senza_estensione.append((fascicolo, documento))
    return letterali or esatti or nomi_senza_estensione


def _testo_documento(data: bytes, nome: str, numero: int) -> tuple[str, int, str, list[str]]:
    from pct.document_intelligence.extraction import extract_text_from_document
    from web.services.document_ocr_documento import conta_pagine, riconosci_pagina

    suffisso = Path(nome).suffix.casefold()
    if data.startswith(b"%PDF-") and suffisso != ".pdf":
        nome += ".pdf"
    if suffisso in _PAGINE_NATIVE or nome.casefold().endswith((".pdf", ".pdf.p7m")):
        totale = conta_pagine(data, nome)
        if numero > totale:
            return "", totale, "", []
        pagina = riconosci_pagina(data, nome, numero)
        return "\n\n".join(pagina.paragraphs), totale, pagina.origine, []

    estratto = extract_text_from_document(data, nome, suffisso.lstrip("."))
    if not estratto.ok:
        return "", 0, "", []
    numerate = [pagina for pagina in estratto.pages if pagina.page_number is not None]
    if numerate:
        totale = max(pagina.page_number for pagina in numerate)
        pagina = next((p for p in numerate if p.page_number == numero), None)
        return pagina.text if pagina else "", totale, estratto.extraction_engine, estratto.warnings
    return (estratto.text if numero == 1 else ""), 1, estratto.extraction_engine, estratto.warnings


_MAX_PAGINE_SINTESI = 8


def _estratti_per_sintesi(pagine: list[tuple[int, str]]) -> list[str]:
    estratti = []
    visti = set()
    for numero, testo in pagine:
        testo = re.sub(r"\s+", " ", testo).strip()
        frasi = re.split(r"(?<=[.!?])\s+(?=[A-ZÀ-Ü])", testo)
        utili = [frase for frase in frasi if len(re.findall(r"\w+", frase)) >= 5] or frasi
        candidati = utili if len(utili) <= 2 else [utili[0], utili[-1]]
        for frase in candidati:
            chiave = frase.casefold()
            if chiave and chiave not in visti:
                visti.add(chiave)
                estratto = frase if len(frase) <= 440 else frase[:440].rsplit(" ", 1)[0] + "…"
                estratti.append(f"Pagina {numero} · {estratto}")
    return estratti


def _sintesi_documento(
    data: bytes, nome: str, prima: int, ultima: int | None, *, comando: str = "",
) -> tuple[str, list[dict]]:
    from pct.document_intelligence.extraction import extract_text_from_document
    from web.services.document_ocr_documento import conta_pagine, riconosci_pagina
    from web.services.document_tools import DocumentToolError

    if ultima is not None and (ultima < prima or ultima - prima + 1 > _MAX_PAGINE_SINTESI):
        return f"Indica un intervallo valido di massimo {_MAX_PAGINE_SINTESI} pagine.", []
    suffisso = Path(nome).suffix.casefold()
    avvisi = []
    testi = {}
    primo_errore = None
    if data.startswith(b"%PDF-") or suffisso in _PAGINE_NATIVE or nome.casefold().endswith(".pdf.p7m"):
        nome_lettura = nome + ".pdf" if data.startswith(b"%PDF-") and suffisso != ".pdf" else nome
        totale = conta_pagine(data, nome_lettura)
        fine = min(ultima or prima + _MAX_PAGINE_SINTESI - 1, totale)
        for numero in range(prima, fine + 1):
            try:
                pagina = riconosci_pagina(data, nome_lettura, numero)
            except DocumentToolError as exc:
                if primo_errore is None:
                    primo_errore = exc
                continue
            testi[numero] = "\n".join(pagina.paragraphs)
            if pagina.origine == "ocr":
                avvisi.append(f"Pagina {numero} letta con OCR. Verifica gli estratti sull’originale.")
    else:
        estratto = extract_text_from_document(data, nome, suffisso.lstrip("."))
        if not estratto.ok:
            return "Il lettore non ha restituito un testo da sintetizzare.", []
        testi = {pagina.page_number: pagina.text for pagina in estratto.pages if pagina.page_number is not None}
        testi = testi or {1: estratto.text}
        totale = max(testi)
        fine = min(ultima or prima + _MAX_PAGINE_SINTESI - 1, totale)
        avvisi.extend(estratto.warnings)

    if prima > totale:
        return f"La prima pagina richiesta non è disponibile. Il lettore ha individuato {totale} pagine.", []
    mancanti = [str(numero) for numero in range(prima, fine + 1) if not testi.get(numero, "").strip()]
    if mancanti:
        avvisi.append("Pagine senza testo estratto. " + ", ".join(mancanti) + ".")
    estratti = _estratti_per_sintesi([(numero, testi.get(numero, "")) for numero in range(prima, fine + 1)])
    if not estratti:
        if primo_errore is not None:
            raise primo_errore
        return "Il lettore non ha restituito testo sufficiente per una sintesi.", []
    testo = f"Sintesi per estratti di «{nome}», da pagina {prima} a pagina {fine} su {totale}."
    if mancanti:
        testo += " La lettura testuale è parziale."
    blocchi = [{"type": "document_text", "title": "Sintesi per estratti", "subtitle": nome,
                "text": "\n\n".join(estratti), "items": avvisi}]
    if fine < totale:
        intervallo = f"da pagina {fine + 1} a pagina {min(fine + _MAX_PAGINE_SINTESI, totale)}"
        if comando:
            blocchi.append({"type": "actions", "title": "Sintesi del documento",
                            "items": [{"label": "Sintetizza le pagine successive", "prompt": f"{comando} {intervallo}"}]})
        else:
            testo += f" Per continuare, ripeti la richiesta con «{intervallo}»."
    return testo, blocchi



def documento_cliente_http_payload(
    question: str, nome: str, riferimento_cliente: str, pagina: int, parte: int, *, fascicolo_id: str = "",
    riferimento_fascicolo: str = "", anteprima: bool = False,
    sintesi: bool = False, ultima_pagina: int | None = None, informazioni: bool = False,
    pagina_corrispondenze: int = 1, scarica: bool = False,
) -> dict:
    import logging

    from flask import g
    from .fascicolo_accesso import fascicoli_per_riferimento
    from pct.document_crypto import decrypt_doc
    from pct.template_atti_lex_service import clienti_per_riferimento, normalize_text
    from web.bootstrap.fascicoli_document_helpers import nome_documento_operativo, percorso_documento_lettura
    from web.helpers import get_clienti, get_fascicoli
    from web.services.clienti_visibilita import cliente_visibile, loader_clienti_visibili
    from web.services.document_ocr_documento import MAX_DOCUMENTO_BYTES
    from web.services.document_tools import DocumentToolError

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="documento_cliente")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Lettore documenti IUSENTRA", "renderer_blocks": blocchi}
        return payload

    def collegamento(fascicolo, documento) -> str:
        fid = quote(str(fascicolo.id), safe="")
        did = quote(str(documento.id), safe="")
        operazione = "scarica" if scarica else "visualizza"
        return f"/fascicoli/{fid}/documenti/{did}/{operazione}"

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fascicoli.leggi"):
        return risposta("Il profilo attivo non consente di leggere i documenti dei fascicoli.")
    if not (riferimento_cliente or riferimento_fascicolo or fascicolo_id):
        return risposta("Indica il cliente o il fascicolo a cui appartiene il documento.")
    try:
        gestore = get_fascicoli()
        if riferimento_fascicolo:
            fascicoli = fascicoli_per_riferimento(gestore, riferimento_fascicolo)
            if not fascicoli:
                return risposta("Non ho trovato un fascicolo visibile con questo riferimento.")
            if len(fascicoli) != 1:
                return risposta("Più fascicoli corrispondono. Indica il numero interno o l’ID del fascicolo.")
        elif riferimento_cliente:
            clienti = loader_clienti_visibili(get_clienti)().tutti(stato=None)
            candidati = clienti_per_riferimento(list(clienti), normalize_text(riferimento_cliente))
            if len(candidati) > 1:
                return risposta("Più schede cliente visibili corrispondono. Ripeti la richiesta con il codice fiscale.")
            if not candidati:
                return risposta("Non ho trovato una cartella cliente visibile con questo riferimento.")
            cliente = candidati[0]
            fascicoli = [f for f in gestore.cerca(id_cliente=cliente.id, archiviati=True) if f.id_cliente == cliente.id]
        else:
            fascicolo = gestore.get(fascicolo_id)
            fascicoli = [fascicolo] if fascicolo and (not fascicolo.id_cliente or cliente_visibile(fascicolo.id_cliente)) else []
        documenti = _seleziona_documenti(fascicoli, nome, consenti_id_portale=True)
        if not documenti:
            if id_portale := _ID_DOCUMENTO_PORTALE.fullmatch(nome):
                from web.services.react_fascicoli_bridge import _documents

                cercato = id_portale[1].strip(' “„”«»"').casefold()
                risultati = []
                for fascicolo in fascicoli:
                    if fascicolo.id_cliente and not cliente_visibile(fascicolo.id_cliente):
                        continue
                    risultati.extend(
                        (fascicolo, voce) for voce in _documents(fascicolo, gestore_fascicoli=gestore, solo_inventario=True)
                        if voce["catalogStatus"] == "waiting_for_acquisition"
                        and voce["portalDocumentId"] and voce["portalDocumentId"].casefold() == cercato
                    )
                if risultati:
                    risultati.sort(key=lambda riga: (riga[0].titolo.casefold(), str(riga[0].id), str(riga[1]["name"])))
                    voci, pagine, navigazione = _pagina_corrispondenze(risultati, pagina_corrispondenze, question)
                    if pagina_corrispondenze > pagine:
                        return risposta(f"Le corrispondenze sono disponibili in {pagine} pagine.")
                    azioni = [
                        {"label": f"Vai all’acquisizione · {voce['name']} · {fas.titolo} · {voce['portalDocumentId']}",
                         "href": voce["actions"]["acquire"]}
                        for fas, voce in voci if voce["actions"]["acquire"]
                    ]
                    messaggio = (
                        "Il documento risulta nel catalogo del portale ed è ancora da acquisire nel fascicolo."
                        if len(risultati) == 1 else "L’ID compare in più fascicoli. Scegli il fascicolo per l’acquisizione."
                    )
                    if pagine > 1:
                        messaggio += f" Pagina {pagina_corrispondenze} di {pagine}."
                    blocchi = [{"type": "actions", "title": "Acquisizione dal portale", "items": [*azioni, *navigazione]}]
                    if informazioni and len(risultati) == 1:
                        from .http_inventario_documenti import campi_inventario_documento

                        fascicolo, voce = risultati[0]
                        blocchi.insert(0, {
                            "type": "client_card",
                            "title": voce["name"],
                            "fields": [
                                {"label": "Fascicolo", "value": fascicolo.titolo},
                                {"label": "Disponibilità", "value": "Da acquisire"},
                                *campi_inventario_documento(voce),
                            ],
                        })
                    return risposta(messaggio, blocchi)
            return risposta("Non ho trovato il documento richiesto nei fascicoli visibili selezionati.")
        if len(documenti) > 1 or pagina_corrispondenze > 1:
            documenti.sort(key=lambda riga: (riga[0].titolo.casefold(), str(riga[0].id), str(riga[1].id)))
            voci, pagine, navigazione = _pagina_corrispondenze(documenti, pagina_corrispondenze, question)
            if pagina_corrispondenze > pagine:
                return risposta(f"Le corrispondenze sono disponibili in {pagine} pagine.")
            azioni = [
                {"label": f"{doc.nome} · {fas.titolo} · ID {doc.id}", "href": collegamento(fas, doc),
                 **({"kind": "download"} if scarica else {})}
                for fas, doc in voci
            ]
            return risposta(
                f"Documenti corrispondenti {len(documenti)}. Pagina {pagina_corrispondenze} di {pagine}. "
                "Scegli quello corretto oppure ripeti la richiesta indicando il suo ID.",
                [{"type": "actions", "title": "Documenti corrispondenti", "items": [*azioni, *navigazione]}],
            )
        fascicolo, documento = documenti[0]
        if fascicolo.id_cliente and not cliente_visibile(fascicolo.id_cliente):
            return risposta("Il documento richiesto non è visibile con il profilo attivo.")
        fonte = {"type": "actions", "title": "Fonte", "items": [{
            "label": "Apri il documento originale", "href": collegamento(fascicolo, documento),
        }]}
        if scarica:
            fonte["items"][0].update(label="Scarica il documento originale", kind="download")
            return risposta(f"Ho trovato «{documento.nome}» nel fascicolo «{fascicolo.titolo}».", [fonte])
        if informazioni:
            scheda = _scheda_informazioni_documento(fascicolo, documento)
            return risposta(f"Informazioni registrate per «{documento.nome}».", [scheda, fonte])
        if anteprima:
            return risposta(f"Ho trovato «{documento.nome}» nel fascicolo «{fascicolo.titolo}».", [fonte])
        percorso = percorso_documento_lettura(gestore, fascicolo.id, documento.id)
        if percorso.stat().st_size > MAX_DOCUMENTO_BYTES:
            return risposta("Il file supera il limite del lettore interattivo di IUSENTRA.", [fonte])
        data = decrypt_doc(percorso.read_bytes())
        filename = nome_documento_operativo(documento, percorso, data)
        riferimento_esatto = f"documento id {documento.id} nel fascicolo id {fascicolo.id}"
        if sintesi:
            messaggio, blocchi = _sintesi_documento(
                data, filename, pagina, ultima_pagina, comando=f"Sintetizza il {riferimento_esatto}",
            )
            return risposta(messaggio, [*blocchi, fonte])
        testo, totale, origine, avvisi = _testo_documento(data, filename, pagina)
    except DocumentToolError as exc:
        return risposta(f"Il lettore non ha restituito il testo richiesto. {exc}")
    except Exception:
        logging.getLogger(__name__).exception("Documento del fascicolo non leggibile")
        return risposta("Il contenuto del documento non è disponibile per la lettura in questa richiesta.")

    messaggio, blocchi = formatta_testo_documento(
        testo, totale, origine, avvisi, filename, pagina, parte, comando=f"Leggi il {riferimento_esatto}",
    )
    return risposta(messaggio, [*blocchi, fonte])


def formatta_testo_documento(
    testo: str, totale: int, origine: str, avvisi: list[str], filename: str, pagina: int, parte: int, *, comando: str = "",
) -> tuple[str, list[dict]]:
    if totale and pagina > totale:
        return f"La pagina richiesta non è disponibile. Il lettore ha individuato {totale} pagine.", []
    parti = (len(testo) + _CARATTERI_PER_PARTE - 1) // _CARATTERI_PER_PARTE
    azioni = []
    if comando and 1 < pagina <= totale:
        azioni.append({"label": "Pagina precedente", "prompt": f"{comando} pagina {pagina - 1}"})
    if comando and parte > 1 and parti:
        azioni.append({"label": "Parte precedente", "prompt": f"{comando} pagina {pagina} parte {min(parte - 1, parti)}"})
    if comando and parte < parti:
        azioni.append({"label": "Parte successiva", "prompt": f"{comando} pagina {pagina} parte {parte + 1}"})
    if comando and pagina < totale:
        azioni.append({"label": "Pagina successiva", "prompt": f"{comando} pagina {pagina + 1}"})
    navigazione = [{"type": "actions", "title": "Lettura del documento", "items": azioni}] if azioni else []
    if not testo:
        return "Il lettore non ha restituito testo per la pagina richiesta.", navigazione
    if parte > parti:
        return f"La pagina {pagina} è disponibile in {parti} parti.", navigazione
    inizio = (parte - 1) * _CARATTERI_PER_PARTE
    blocco = {
        "type": "document_text", "title": filename,
        "subtitle": f"Pagina {pagina} di {totale} · Parte {parte} di {parti}",
        "text": testo[inizio:inizio + _CARATTERI_PER_PARTE],
        "items": avvisi,
    }
    metodo = "Riconoscimento OCR. Verifica la trascrizione sull’originale." if origine == "ocr" else "Testo estratto dal documento archiviato."
    if not comando and parte < parti:
        metodo += f" Per continuare, ripeti la richiesta con «pagina {pagina} parte {parte + 1}»."
    elif not comando and pagina < totale:
        metodo += f" Per continuare, ripeti la richiesta con «pagina {pagina + 1}»."
    return metodo, [blocco, *navigazione]
