"""Prassi dalla fonte ufficiale: Agenzia delle Entrate, INPS, INAIL, Garante per la protezione dei dati personali.

- **Agenzia delle Entrate** (www.agenziaentrate.gov.it): elenchi ufficiali di circolari, risoluzioni e risposte agli
  interpelli (pagina dell'anno in corso e archivio per anno); il testo è il PDF pubblicato dall'Agenzia.
- **INPS** (www.inps.it): servizio di ricerca di «Circolari, messaggi e normativa» del sito, filtrato per numero;
  il testo è la scheda ufficiale del documento (lo stesso servizio che alimenta l'archivio della prassi).
- **INAIL** (www.inail.it): elenco ufficiale delle circolari (le più recenti) e pagina di dettaglio.
- **Garante privacy** (www.garanteprivacy.it): pagina ufficiale del provvedimento per numero di doc. web.
"""
from __future__ import annotations

import html
import json
import re
from urllib.parse import urljoin, urlsplit

from lxml import html as lxml_html

from .documento import Documento, NonTrovato, pulisci
from .rete import ClienteCortese
from .richiesta import _MESI, Richiesta

ADE = "https://www.agenziaentrate.gov.it"
_ELENCHI_ADE = {
    "Circolare": ("/portale/normativa-e-prassi/circolari", "/portale/normativa-e-prassi/circolari/archivio-circolari", "circolari"),
    "Risoluzione": ("/portale/normativa-e-prassi/risoluzioni", "/portale/normativa-e-prassi/risoluzioni/archivio-risoluzioni",
                    "risoluzioni"),
    "Risposta": ("/portale/normativa-e-prassi/risposte-agli-interpelli/interpelli",
                 "/portale/normativa-e-prassi/risposte-agli-interpelli/interpelli/archivio-interpelli", "interpelli"),
}
_PAROLE_ADE = {parola for *_, parola in _ELENCHI_ADE.values()}
_VOCE_ADE = re.compile(
    r"(Circolare|Risoluzione|Risposta)\s+n\.?\s*°?\s*([0-9]+)(?:/[A-Z])?\s+del\s+(\d{1,2})/(\d{1,2})/(\d{4})", re.I)
# Elenco corrente, archivio, pagina dell'anno e i dodici mesi: un documento di dicembre deve restare raggiungibile.
_PAGINE_ADE = 16


def _voci_ade(pagina: str) -> list[dict[str, str]]:
    voci, segni = [], list(_VOCE_ADE.finditer(pagina))
    for i, m in enumerate(segni):
        fine = segni[i + 1].start() if i + 1 < len(segni) else min(len(pagina), m.end() + 4000)
        pdf = re.search(r'<a [^>]*href="([^"]+?\.pdf[^"]*)"[^>]*>(.*?)</a>', pagina[m.end():fine], re.S | re.I)
        if not pdf:
            continue
        tipo, numero, g, mese, anno = m.groups()
        voci.append({"tipo": tipo.capitalize(), "numero": str(int(numero)), "data": f"{anno}-{int(mese):02d}-{int(g):02d}",
                     "oggetto": " ".join(html.unescape(re.sub(r"<[^>]+>", " ", pdf.group(2))).split()),
                     "pdf": urljoin(ADE, html.unescape(pdf.group(1)))})
    return voci


def _collegamenti_ade(pagina: str, parola: str, anno: str) -> list[str]:
    """Pagine d'elenco dello stesso tipo che riguardano l'anno chiesto (anno e mesi), mai i documenti."""
    esito = []
    for href in re.findall(r'href="([^"]+)"', pagina):
        url = urljoin(ADE, html.unescape(href)).split("#")[0].split("?")[0]
        parti = urlsplit(url)
        if parti.hostname != "www.agenziaentrate.gov.it" or "/documents/" in parti.path or "territorio" in parti.path:
            continue
        if anno not in parti.path or any(altra in parti.path for altra in _PAROLE_ADE - {parola}):
            continue
        # Le pagine dei mesi non hanno sempre il tipo nell'indirizzo (luglio 2020: «/portale/luglio-20202»).
        if parola in parti.path or any(mese in parti.path.lower() for mese in _MESI):
            esito.append(url)
    return list(dict.fromkeys(esito))


def agenzia_entrate(richiesta: Richiesta, rete: ClienteCortese) -> Documento:
    from pct.prassi.fonti import testo_pdf

    corrente, archivio, parola = _ELENCHI_ADE[richiesta.tipo]
    coda, viste, trovata, pagina_trovata = [ADE + corrente, ADE + archivio], set(), None, ""
    while coda and len(viste) < _PAGINE_ADE and trovata is None:
        url = coda.pop(0)
        if url in viste:
            continue
        viste.add(url)
        risposta = rete.get(url)
        if int(risposta.status_code) == 404:
            continue
        for voce in _voci_ade(risposta.text):
            if voce["tipo"] == richiesta.tipo and voce["numero"] == richiesta.numero and voce["data"][:4] == richiesta.anno:
                trovata, pagina_trovata = voce, url
                break
        if trovata is None:
            nuove = [u for u in _collegamenti_ade(risposta.text, parola, richiesta.anno) if u not in viste and u not in coda]
            coda = nuove + coda       # prima le pagine dell'anno chiesto
    if trovata is None:
        raise NonTrovato("negli elenchi ufficiali dell'Agenzia delle Entrate non c'è un documento con questi estremi")
    pdf = rete.get(trovata["pdf"], massimo=25)
    if int(pdf.status_code) == 404:
        raise NonTrovato("il documento è in elenco ma il suo PDF non è più pubblicato")
    try:
        testo = pulisci(testo_pdf(pdf.content))
    except Exception as exc:
        raise NonTrovato("il PDF ufficiale del documento non è leggibile") from exc
    if len(testo) < 200:
        raise NonTrovato("il PDF ufficiale del documento non contiene testo leggibile")
    numero = trovata["numero"] + ("/E" if richiesta.tipo != "Risposta" else "")
    g, m, a = trovata["data"][8:], trovata["data"][5:7], trovata["data"][:4]
    return Documento(
        fonte="ade", ente="Agenzia delle Entrate", titolo=f"{richiesta.tipo} n. {numero} del {g}/{m}/{a}",
        tipo=richiesta.tipo, numero=trovata["numero"], anno=richiesta.anno, data=trovata["data"], url=pagina_trovata,
        url_testo=trovata["pdf"], testo=testo, versione="testo del PDF pubblicato dall'Agenzia delle Entrate",
        oggetto=trovata["oggetto"],
        # Nell'archivio della prassi il numero è scritto come negli elenchi dell'Agenzia, senza «/E».
        extra={"voce": {"ente": "Agenzia delle Entrate", "tipo": richiesta.tipo, "numero": trovata["numero"], "data": trovata["data"],
                        "oggetto": trovata["oggetto"], "url": pagina_trovata, "url_testo": trovata["pdf"]}})


# --- INPS --------------------------------------------------------------------------------------------------------

def inps(richiesta: Richiesta, rete: ClienteCortese) -> Documento:
    from pct.prassi.fonti import INPS, INPS_ELENCO, _esadecimale, inps_documenti, inps_testo

    selettori = ".".join(_esadecimale(str(p)) for p in (INPS_ELENCO, 0, 100, "giorno", "DESC", "circolari-e-messaggi",
                                                        f"n_{richiesta.numero}"))
    elenco = rete.get(f"{INPS}/content/scorporati/search/jcr:content.search.{selettori}.json")
    try:
        voci = inps_documenti(json.loads(elenco.content))
    except (ValueError, TypeError) as exc:
        raise NonTrovato("il servizio di ricerca dell'INPS non ha restituito un elenco leggibile") from exc
    voce = next((v for v in voci if v["tipo"] == richiesta.tipo and v["numero"] == richiesta.numero
                 and v["data"][:4] == richiesta.anno), None)
    if voce is None:
        raise NonTrovato("il servizio di ricerca dell'INPS non ha un documento con questi estremi")
    scheda = rete.get(voce["url_testo"])
    if int(scheda.status_code) == 404:
        raise NonTrovato("il documento è in elenco ma la sua scheda non è più pubblicata")
    try:
        testo = pulisci(inps_testo(json.loads(scheda.content), lambda url: rete.get(url, massimo=25)))
    except (ValueError, TypeError) as exc:
        raise NonTrovato("la scheda ufficiale del documento non è leggibile") from exc
    if len(testo) < 200:
        raise NonTrovato("la scheda ufficiale del documento non contiene il testo")
    g, m, a = voce["data"][8:], voce["data"][5:7], voce["data"][:4]
    return Documento(
        fonte="inps", ente="INPS", titolo=f"{voce['tipo']} INPS n. {voce['numero']} del {g}/{m}/{a}", tipo=voce["tipo"],
        numero=voce["numero"], anno=a, data=voce["data"], url=voce["url"], url_testo=voce["url_testo"], testo=testo,
        versione="testo della scheda ufficiale pubblicata dall'INPS", oggetto=voce["oggetto"], extra={"voce": voce})


# --- INAIL -------------------------------------------------------------------------------------------------------

INAIL_ELENCO = ("https://www.inail.it/portale/it/atti-e-documenti/note-provvedimenti-e-istruzioni-operative/"
                "normativa-circolari-inail.html")
_VOCE_INAIL = re.compile(
    r'href="(?P<url>[^"]*normativa-circolari-inail/dettaglio\.[^"]+\.html)"[^>]*>(?P<titolo>[^<]*?[Cc]ircolare[^<]*?n\.\s*'
    r"(?P<numero>\d+)\s+del(?:l['’&#39;]+)?\s*(?P<g>\d{1,2})\s+(?P<m>[a-z]+)\s+(?P<anno>\d{4})[^<]*)<", re.I)


def inail(richiesta: Richiesta, rete: ClienteCortese) -> Documento:
    elenco = rete.get(INAIL_ELENCO)
    testo_elenco = html.unescape(elenco.text) if int(elenco.status_code) == 200 else ""
    voce = next((m for m in _VOCE_INAIL.finditer(testo_elenco)
                 if m["numero"] == richiesta.numero and m["anno"] == richiesta.anno), None)
    if voce is None:
        raise NonTrovato("nell'elenco ufficiale delle circolari INAIL più recenti non c'è un documento con questi estremi")
    url = urljoin(INAIL_ELENCO, voce["url"])
    pagina = rete.get(url)
    if int(pagina.status_code) == 404:
        raise NonTrovato("la pagina ufficiale della circolare non è più pubblicata")
    albero = lxml_html.fromstring(pagina.content, parser=lxml_html.HTMLParser(encoding="utf-8", no_network=True))
    for nodo in albero.xpath("//script|//style|//nav|//header|//footer"):
        nodo.drop_tree()
    corpo = albero.xpath("//main") or albero.xpath("//body")
    testo = pulisci(corpo[0].text_content()) if corpo else ""
    allegati = [urljoin(url, h) for h in albero.xpath("//a[contains(@href,'.pdf')]/@href")]
    principale = next((a for a in allegati if "circolare" in a.lower() or "testo" in a.lower()), "")
    url_testo = url
    if principale and urlsplit(principale).hostname == "www.inail.it":
        from pct.prassi.fonti import testo_pdf

        pdf = rete.get(principale, massimo=25)
        if int(pdf.status_code) == 200:
            try:
                integrale = pulisci(testo_pdf(pdf.content))
            except Exception:
                integrale = ""
            if len(integrale) > len(testo):
                testo, url_testo = integrale, principale
    if len(testo) < 200 or not re.search(rf"\b{richiesta.numero}\b", testo[:3000] + voce["titolo"]):
        raise NonTrovato("la pagina ufficiale della circolare non contiene il testo")
    mese = _MESI.index(voce["m"].lower()) + 1 if voce["m"].lower() in _MESI else 0
    data = f"{voce['anno']}-{mese:02d}-{int(voce['g']):02d}" if mese else ""
    titolo = " ".join(voce["titolo"].split()).split(" - pubblicato")[0]
    return Documento(
        fonte="inail", ente="INAIL", titolo=titolo, tipo="Circolare", numero=richiesta.numero, anno=richiesta.anno,
        data=data, url=url, url_testo=url_testo, testo=testo, versione="testo pubblicato dall'INAIL", oggetto=titolo,
        extra={"voce": {"ente": "INAIL", "tipo": "Circolare", "numero": richiesta.numero, "data": data or f"{richiesta.anno}-01-01",
                        "oggetto": titolo, "url": url, "url_testo": url_testo}})


# --- Garante per la protezione dei dati personali ----------------------------------------------------------------

def garante(richiesta: Richiesta, rete: ClienteCortese) -> Documento:
    url = f"https://www.garanteprivacy.it/home/docweb/-/docweb-display/docweb/{richiesta.numero}"
    pagina = rete.get(url)
    if int(pagina.status_code) == 404:
        raise NonTrovato("il Garante non pubblica un documento con questo numero")
    albero = lxml_html.fromstring(pagina.content, parser=lxml_html.HTMLParser(encoding="utf-8", no_network=True))
    for nodo in albero.xpath("//script|//style"):
        nodo.drop_tree()
    titolo = " ".join(albero.xpath("string(//title)").split()).replace(" - Garante Privacy", "")
    blocchi = sorted((pulisci(n.text_content()) for n in albero.xpath("//div[@id='div-to-print']")), key=len)
    testo = blocchi[-1] if blocchi else ""
    inizio = testo.find(f"[doc. web n. {richiesta.numero}]")
    if 0 < inizio < 3000:
        testo = testo[inizio:]          # prima c'è solo l'elenco «Vedi anche»
    if f"[{richiesta.numero}]" not in titolo and f"[doc. web n. {richiesta.numero}]" not in testo[:2000] or len(testo) < 200:
        raise NonTrovato("il Garante non pubblica un documento con questo numero")
    data = re.search(r"del(?:l['’])?\s*(\d{1,2})(?:°|º)?\s+([a-z]+)\s+(\d{4})", titolo, re.I)
    data_iso = (f"{data[3]}-{_MESI.index(data[2].lower()) + 1:02d}-{int(data[1]):02d}"
                if data and data[2].lower() in _MESI else "")
    tipo = titolo.split(" ", 1)[0].capitalize() if titolo else "Provvedimento"
    return Documento(
        fonte="garante", ente="Garante per la protezione dei dati personali", titolo=titolo, tipo=tipo,
        numero=richiesta.numero, anno=data_iso[:4], data=data_iso, url=url, url_testo=url, testo=testo,
        versione="testo pubblicato dal Garante", oggetto=titolo,
        extra={"voce": {"ente": "Garante privacy", "tipo": tipo, "numero": richiesta.numero,
                        "data": data_iso or "1900-01-01", "oggetto": titolo, "url": url, "url_testo": url}})


__all__ = ["agenzia_entrate", "garante", "inail", "inps"]
