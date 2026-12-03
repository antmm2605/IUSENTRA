"""Verifica della firma di un documento archiviato, per fascicolo e file esatti."""
from __future__ import annotations

import re
from urllib.parse import quote, urlencode

from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_RICHIESTA = re.compile(
    r'(?:verifica|controlla|mostra(?:mi)?|leggi) (?:(?:la|le) )?'
    r'(?P<tipo>firm[ae](?: digitale| digitali)?(?: eidas)?|eidas) '
    r'(?:del|sul|per il) documento (?P<nome>"[^"\r\n]+"|“[^”\r\n]+”|«[^»\r\n]+»|id [a-z0-9_-]+)'
    r'(?: (?:del|nel) fascicolo (?P<fascicolo>.+?))?', re.I,
)
_APRI_FIRMA = re.compile(
    r'(?:firma|prepara (?:la )?firma (?:del|del documento)|apri (?:la )?firma (?:del|del documento)) '
    r'(?:il documento |documento )?(?P<nome>"[^"\r\n]+"|“[^”\r\n]+”|«[^»\r\n]+»|id [a-z0-9_-]+)'
    r'(?: (?P<esterna>con firma esterna|firma esterna))?'
    r'(?: (?:del|nel) fascicolo (?P<fascicolo>.+?))?', re.I,
)
_EIDAS_ESITI = {
    "firma_qualificata": "Firma elettronica qualificata",
    "sigillo_qualificato": "Sigillo elettronico qualificato",
    "certificato_qualificato": "Certificato qualificato, dispositivo da accertare",
    "firma_non_valida": "Firma non valida",
    "non_determinabile": "Qualifica non accertata",
}


def _esito_trivalente(valore) -> str:
    if valore is True:
        return "Verificata"
    if valore is False:
        return "Non verificata"
    return "Non accertata"


def verifica_firma_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    testo = question.strip().rstrip(".?!")
    firma_guidata = _APRI_FIRMA.fullmatch(testo)
    match = firma_guidata or _RICHIESTA.fullmatch(testo)
    if not match:
        return None

    from flask import current_app, g
    from pct.formatting import format_datetime_it
    from web.helpers import get_fascicoli

    eidas = not firma_guidata and "eidas" in match["tipo"].casefold()
    titolo = "Firma documento" if firma_guidata else "Verifica eIDAS" if eidas else "Verifica firma"

    def risposta(messaggio: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="verifica_eidas" if eidas else "verifica_firma")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": titolo, "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fascicoli.leggi"):
        return risposta("Il profilo attivo non consente di consultare le firme dei fascicoli.")
    if firma_guidata and not utente.ha_permesso("fascicoli.scrivi"):
        return risposta("Il profilo attivo non consente di aprire la firma del documento.")

    fascicoli = fascicoli_per_riferimento(get_fascicoli(), (match["fascicolo"] or "").strip(' “„”«»"'), fascicolo_id)
    if len(fascicoli) != 1:
        return risposta("Indica un solo fascicolo visibile. Puoi usare l’ID oppure il RG con l’ufficio giudiziario.")
    fascicolo = fascicoli[0]
    nome = match["nome"].strip(' “„”«»"').casefold()
    if nome.startswith("id "):
        candidati = [d for d in fascicolo.documenti if d.id.casefold() == nome[3:].strip()]
    else:
        candidati = [d for d in fascicolo.documenti if nome in {
            d.nome.casefold(), str(d.nome_originale or "").casefold(), str(getattr(d, "nome_portale", "") or "").casefold(),
        }]
    if len(candidati) != 1:
        return risposta("Indica un solo documento presente nel fascicolo. Se il nome è ambiguo, usa l’ID.")
    doc = candidati[0]
    rotta = "api_verifica_eidas_documento" if eidas else "api_info_firma_documento"
    esito = current_app.make_response(current_app.view_functions[rotta](
        fascicolo.id, doc.id, impronta_attesa=str(doc.hash_sha256 or ""),
    ))
    dati = esito.get_json() or {}
    if esito.status_code >= 400 or dati.get("errore"):
        return risposta(dati.get("errore") or "Il gestionale non ha completato la verifica.")

    firme = dati.get("firme") or []
    copertura = dati.get("copertura") or {}
    riepilogo = _scheda(dati.get("nome") or doc.nome, [
        ("Fascicolo", fascicolo.titolo), ("Ufficio giudiziario", fascicolo.tribunale), ("Registro", fascicolo.rg_completo),
        ("Impronta SHA-256", dati.get("sha256")), ("Firme rilevate", len(firme)),
        ("Stato nella scheda", (dati.get("signed_ui") or {}).get("label")),
        ("Fonte di fiducia", dati.get("fonte_fiducia")), ("Verifica del", format_datetime_it(dati.get("verifica_al"))),
        ("Liste verificate", len(copertura.get("paesi_verificati") or []) if eidas else ""),
        ("Liste non disponibili", ", ".join(copertura.get("paesi_non_disponibili") or [])),
    ])
    base = f"/fascicoli/{quote(str(fascicolo.id), safe='')}/documenti/{quote(str(doc.id), safe='')}"
    if firma_guidata:
        query = urlencode({"impronta": dati["sha256"]})
        sezione = "#firma-esterna" if firma_guidata["esterna"] else ""
        riepilogo["actions"] = [{"label": "Apri la firma del documento", "href": f"{base}/firma?{query}{sezione}"},
                                {"label": "Visualizza il documento", "href": f"{base}/visualizza"}]
        gia_firmato = bool(firme) or bool((dati.get("signed_ui") or {}).get("firmato"))
        return risposta(
            "Il documento contiene già firme. Controlla la scheda prima di confermare una nuova firma."
            if gia_firmato else "Documento selezionato. Apri la scheda per firmare o caricare la copia firmata.",
            [riepilogo],
        )
    riepilogo["actions"] = [{"label": "Apri la scheda firma", "href": f"{base}/firma"},
                            {"label": "Visualizza il documento", "href": f"{base}/visualizza"}]
    dettagli = []
    for indice, firma in enumerate(firme, 1):
        if eidas:
            esito_firma = str(firma.get("esito") or "")
            dettagli.append(_scheda(f"Firma {firma.get('numero') or indice}", [
                ("Esito", _EIDAS_ESITI.get(esito_firma, esito_firma)), ("Formato", firma.get("formato")),
                ("Integrità", _esito_trivalente(firma.get("integrita"))),
                ("Catena di fiducia", _esito_trivalente(firma.get("catena_fidata"))),
                ("Revoca", _esito_trivalente(firma.get("revoca_verificata"))),
                ("Certificato qualificato", "Sì" if firma.get("certificato_qualificato") is True else "Non accertato"),
                ("Dispositivo qualificato", "Sì" if firma.get("qscd") is True else "Non accertato"),
            ]))
        else:
            dettagli.append(_scheda(firma.get("intestatario") or f"Firma {indice}", [
                ("Formato", firma.get("formato")), ("Emittente", firma.get("emittente_cn") or firma.get("emittente")),
                ("Certificato valido dal", firma.get("valido_dal")), ("Certificato valido fino al", firma.get("valido_al")),
                ("Algoritmo", firma.get("algoritmo")), ("Numero di serie", firma.get("seriale")),
            ]))
    if not firme:
        return risposta("Il gestionale non ha rilevato firme nel file verificato.", [riepilogo])
    return risposta(f"{titolo} del documento archiviato. Firme rilevate {len(firme)}.", [riepilogo, *dettagli])
