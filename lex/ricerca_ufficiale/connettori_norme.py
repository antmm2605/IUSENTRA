"""Atti normativi dalla fonte ufficiale: Normattiva, Gazzetta Ufficiale, atti dell'Unione europea.

- **Normattiva** (www.normattiva.it): si entra dall'indirizzo permanente dell'atto (URN NIR, costruita dagli
  estremi) e si scarica il testo **vigente alla data di oggi** nel formato Akoma Ntoso offerto dalla pagina
  dell'atto. Le pagine di ricerca del sito (``/ricerca/``) sono vietate dal suo ``robots.txt`` e non si usano.
- **Gazzetta Ufficiale** (www.gazzettaufficiale.it): ricerca del sito per numero e anno del provvedimento nella
  Serie generale; il testo è quello **pubblicato** (non aggiornato alle modifiche successive) e si legge con il
  lettore dell'archivio della Gazzetta (``pct/gazzetta/testo_atto.py``).
- **Unione europea**: il testo in italiano si scarica dall'Ufficio delle pubblicazioni (``publications.europa.eu``,
  archivio CELLAR) con il numero CELEX ricavato dagli estremi; è il testo **pubblicato nella Gazzetta ufficiale
  dell'Unione**, non la versione consolidata. EUR-Lex non consente la lettura automatica delle sue pagine.
"""
from __future__ import annotations

import html
import re
from datetime import datetime
from urllib.parse import quote

from lxml import etree, html as lxml_html

from .documento import ROMA, Documento, NonTrovato, data_italiana, pulisci
from .rete import ClienteCortese, FonteNonRaggiungibile
from .richiesta import Richiesta

NORMATTIVA = "https://www.normattiva.it"
GAZZETTA = "https://www.gazzettaufficiale.it"
_AKN = {"a": "http://docs.oasis-open.org/legaldocml/ns/akn/3.0"}
_LATINI = ("bis", "ter", "quater", "quinquies", "sexies", "septies", "octies", "novies", "nonies", "decies",
           "undecies", "duodecies", "terdecies", "quaterdecies", "quinquiesdecies", "sexiesdecies", "septiesdecies",
           "octiesdecies")


def numero_articolo(scritto: str) -> str:
    """«Articolo 1.», «Art. 3-bis» → «1», «3bis»."""
    m = re.search(r"(\d{1,4})\s*-?\s*(" + "|".join(sorted(_LATINI, key=len, reverse=True)) + r")?", str(scritto or "").lower())
    return (m.group(1) + (m.group(2) or "")) if m else ""


# --- Normattiva --------------------------------------------------------------------------------------------------

def _testo_nodo(nodo) -> str:
    return pulisci("\n".join(t for t in nodo.itertext()))


def _articoli_akn(radice) -> list[dict[str, str]]:
    articoli = []
    for nodo in radice.iterfind(".//a:body//a:article", _AKN):
        num, rubrica = nodo.find("a:num", _AKN), nodo.find("a:heading", _AKN)
        intestazione = " ".join("".join(num.itertext()).split()) if num is not None else ""
        titolo = " ".join("".join(rubrica.itertext()).split()) if rubrica is not None else ""
        corpo = []
        for figlio in nodo:
            if figlio is num or figlio is rubrica:
                continue
            corpo.append(_testo_nodo(figlio))
        testo = pulisci("\n".join(c for c in corpo if c))
        if numero_articolo(intestazione) and testo:
            articoli.append({"numero": numero_articolo(intestazione), "rubrica": titolo.strip(" ()"), "testo": testo,
                             "intestazione": intestazione})
    return articoli


def normattiva(richiesta: Richiesta, rete: ClienteCortese) -> Documento:
    if not richiesta.urn:
        raise NonTrovato("per questo tipo di atto Normattiva non ha un indirizzo permanente univoco")
    urn = f"urn:nir:{richiesta.urn}:{richiesta.data or richiesta.anno};{richiesta.numero}"
    return _normattiva_da_pagina(richiesta, rete, f"{NORMATTIVA}/uri-res/N2Ls?{quote(urn, safe=':;.~-')}", urn)


def normattiva_per_codice(richiesta: Richiesta, rete: ClienteCortese, data_gu: str, codice: str) -> Documento:
    """Il testo vigente su Normattiva dell'atto individuato in Gazzetta (data di pubblicazione e codice redazionale)."""
    return _normattiva_da_pagina(
        richiesta, rete, f"{NORMATTIVA}/atto/caricaDettaglioAtto?atto.dataPubblicazioneGazzetta={data_gu}"
                         f"&atto.codiceRedazionale={codice}", "")


def _normattiva_da_pagina(richiesta: Richiesta, rete: ClienteCortese, pagina_url: str, urn: str) -> Documento:
    pagina = rete.get(pagina_url, massimo=20)
    if int(pagina.status_code) == 404:
        raise NonTrovato("Normattiva non ha un atto con questi estremi")
    collegamento = re.search(r"/do/atto/caricaAKN\?[^\"']+", pagina.text)
    if not collegamento:
        raise NonTrovato("Normattiva non ha un atto con questi estremi")
    risposta = rete.get(NORMATTIVA + html.unescape(collegamento.group(0)), massimo=25)
    try:
        radice = etree.fromstring(risposta.content, parser=etree.XMLParser(resolve_entities=False, no_network=True,
                                                                             huge_tree=False))
    except etree.XMLSyntaxError as exc:
        raise FonteNonRaggiungibile("Normattiva non ha restituito il testo dell'atto") from exc
    tipo = " ".join("".join(radice.xpath("string(.//a:preface//a:docType)", namespaces=_AKN)).split())
    numero = "".join(radice.xpath("string(.//a:preface//a:docNumber)", namespaces=_AKN)).strip()
    data = str((radice.xpath(".//a:preface//a:docDate/@date", namespaces=_AKN) or [""])[0])
    titolo = " ".join("".join(radice.xpath("string(.//a:preface//a:docTitle)", namespaces=_AKN)).split())
    urn_ufficiale = str((radice.xpath(".//a:FRBRWork/a:FRBRalias[@name='urn:nir']/@value", namespaces=_AKN) or [urn])[0])
    # L'indirizzo permanente può risolvere su un atto diverso (stesso numero, altro tipo): si confrontano gli estremi.
    # Il tipo deve coincidere: un «DECRETO DEL PRESIDENTE DELLA REPUBBLICA» non è il decreto ministeriale chiesto.
    tipi_ammessi = {"D.M.": {"DECRETO", "DECRETO MINISTERIALE"}}.get(richiesta.tipo, {richiesta.tipo_ufficiale})
    if numero != richiesta.numero or data[:4] != richiesta.anno or (richiesta.data and data != richiesta.data) \
            or tipo.upper() not in tipi_ammessi:
        raise NonTrovato("Normattiva ha restituito un atto con estremi diversi da quelli chiesti")
    articoli = _articoli_akn(radice)
    if not articoli:
        raise NonTrovato("il testo dell'atto su Normattiva non ha articoli leggibili")
    vigenza = (re.search(r"dataVigenza=(\d{8})", collegamento.group(0)) or [None, ""])[1]
    vigenza_iso = f"{vigenza[:4]}-{vigenza[4:6]}-{vigenza[6:]}" if vigenza else datetime.now(ROMA).date().isoformat()
    intestazione = f"{tipo} {data_italiana(data)}, n. {numero}"
    return Documento(
        fonte="normattiva", ente="Normattiva", titolo=f"{intestazione} — {titolo}".strip(" —"), tipo=richiesta.tipo,
        numero=numero, anno=data[:4], data=data, url=f"{NORMATTIVA}/uri-res/N2Ls?{quote(urn_ufficiale, safe=':;.~-')}",
        url_testo=pagina_url, testo="\n\n".join(f"{a['intestazione']} {a['rubrica']}\n{a['testo']}".strip() for a in articoli),
        versione=f"testo vigente al {data_italiana(vigenza_iso)} (Normattiva)", articoli=articoli, oggetto=titolo,
        extra={"urn": urn_ufficiale, "titolo_atto": titolo, "tipo_ufficiale": tipo, "vigenza": vigenza_iso})


# --- Gazzetta Ufficiale ------------------------------------------------------------------------------------------

_CAMPI_RICERCA_GU = (
    "giornoProvvedimento", "meseProvvedimento", "descrizioneTipoProvvedimento", "codiceTipoProvvedimento",
    "descrizioneTipoProvvedimentoHidden", "descrizioneEmettitore", "codiceEmettitore", "descrizioneEmettitoreHidden",
    "descrizioneMateria", "codiceMateria", "descrizioneMateriaHidden", "titolo", "titoloNot", "testo", "testoNot",
    "giornoPubblicazioneDa", "mesePubblicazioneDa", "annoPubblicazioneDa", "giornoPubblicazioneA",
    "mesePubblicazioneA", "annoPubblicazioneA",
)
_ATTO_GU = re.compile(r"atto\.dataPubblicazioneGazzetta=(\d{4}-\d{2}-\d{2})&(?:amp;)?atto\.codiceRedazionale=([0-9A-Z]{6,10})")
_ARTICOLO_GU = re.compile(r"(?m)^\s*Art\.\s*(\d{1,4}(?:\s*-\s*[a-z]+)?)\s*$")


class _SessioneGazzetta:
    """Adatta il cliente cortese alla sessione che il lettore dell'archivio della Gazzetta si aspetta."""

    def __init__(self, rete: ClienteCortese):
        self._rete = rete

    def get(self, url: str, timeout: float = 60):
        return self._rete.get(url, massimo=timeout)

    def post(self, url: str, data=None, timeout: float = 60):
        return self._rete.post(url, dati=data, massimo=timeout)


def _articoli_gu(testo: str) -> list[dict[str, str]]:
    segni = list(_ARTICOLO_GU.finditer(testo))
    articoli = []
    for i, m in enumerate(segni):
        corpo = testo[m.end(): segni[i + 1].start() if i + 1 < len(segni) else len(testo)].strip()
        righe = corpo.split("\n")
        rubrica = righe[0].strip() if righe and len(righe[0]) < 160 and not re.match(r"\s*1\.", righe[0]) else ""
        articoli.append({"numero": numero_articolo(m.group(1)), "rubrica": rubrica, "intestazione": f"Art. {m.group(1)}",
                         "testo": pulisci("\n".join(righe[1:] if rubrica else righe))})
    return [a for a in articoli if a["numero"] and a["testo"]]


def gazzetta(richiesta: Richiesta, rete: ClienteCortese) -> Documento:
    from pct.gazzetta.testo_atto import TestoNonDisponibile, leggi_testo

    rete.get(f"{GAZZETTA}/ricerca/atto/serie_generale/originario", parametri={"reset": "true", "normativi": "false"})
    dati = {campo: "" for campo in _CAMPI_RICERCA_GU}
    dati.update({"numeroProvvedimento": richiesta.numero, "annoProvvedimento": richiesta.anno, "attiNumerati": "true",
                 "tipoRicercaTitolo": "ALL_WORDS", "tipoRicercaTesto": "ALL_WORDS", "cerca": "Cerca"})
    if richiesta.data:
        dati.update({"giornoProvvedimento": richiesta.data[8:], "meseProvvedimento": richiesta.data[5:7]})
    esito = rete.post(f"{GAZZETTA}/do/ricerca/atto/serie_generale/originario/0", dati=dati)
    trovati = list(dict.fromkeys(_ATTO_GU.findall(str(esito.url)) or _ATTO_GU.findall(esito.text)))
    if not trovati:
        raise NonTrovato("la ricerca della Gazzetta Ufficiale non ha trovato un atto con questi estremi")
    # Se l'atto è anche su Normattiva si preferisce il testo vigente: il testo della Gazzetta è quello pubblicato.
    if len(trovati) == 1:
        try:
            return normattiva_per_codice(richiesta, rete, *trovati[0])
        except NonTrovato:
            pass
    letti = []
    for data_gu, codice in trovati[:4]:
        url_atto = (f"{GAZZETTA}/atto/serie_generale/caricaDettaglioAtto/originario?atto.dataPubblicazioneGazzetta="
                    f"{data_gu}&atto.codiceRedazionale={codice}")
        try:
            letto = leggi_testo(url_atto, sessione=_SessioneGazzetta(rete))
        except TestoNonDisponibile:
            continue
        testa = " ".join(f"{letto.intestazione} {letto.testo[:1500]}".split())
        estremi = re.search(r"\b(?P<tipo>[A-Z][A-Z' -]{3,80}?)\s+(?P<g>\d{1,2})\s+(?P<m>[a-z]+)\s+(?P<a>\d{4})\s*,\s*n\.\s*(?P<n>\d+)", testa)
        if not estremi or estremi["n"] != richiesta.numero or estremi["a"] != richiesta.anno:
            continue
        tipo_scritto = estremi["tipo"].strip()
        attesi = {"D.M.": ("DECRETO",), "D.P.C.M.": ("DECRETO DEL PRESIDENTE DEL CONSIGLIO",)}.get(
            richiesta.tipo, (richiesta.tipo_ufficiale,))
        if not any(tipo_scritto.endswith(a) or a in tipo_scritto for a in attesi):
            continue
        if richiesta.tipo == "D.M." and "PRESIDENTE" in tipo_scritto:
            continue
        letti.append((data_gu, codice, url_atto, letto, estremi, testa))
    if not letti:
        raise NonTrovato("la ricerca della Gazzetta Ufficiale per numero e anno non restituisce un atto di questo tipo")
    if len(letti) > 1:
        raise NonTrovato("in Gazzetta Ufficiale ci sono più atti con questo numero e anno: serve la data o il ministero")
    data_gu, codice, url_atto, letto, estremi, testa = letti[0]
    from .richiesta import _MESI

    mese = _MESI.index(estremi["m"].lower()) + 1 if estremi["m"].lower() in _MESI else 0
    data = f"{estremi['a']}-{mese:02d}-{int(estremi['g']):02d}" if mese else ""
    intestazione = letto.intestazione or testa[:300]
    titolo = f"{estremi['tipo'].strip()} {estremi['g']} {estremi['m']} {estremi['a']}, n. {estremi['n']}"
    return Documento(
        fonte="gazzetta", ente="Gazzetta Ufficiale", titolo=titolo, tipo=richiesta.tipo, numero=richiesta.numero,
        anno=richiesta.anno, data=data, url=url_atto, url_testo=letto.url_testo, testo=letto.testo,
        versione=f"testo pubblicato nella Gazzetta Ufficiale del {data_italiana(data_gu)}, senza le modifiche successive",
        articoli=_articoli_gu(letto.testo), oggetto=intestazione,
        extra={"codice_redazionale": codice, "data_gu": data_gu, "intestazione": intestazione,
               "articoli_contati": letto.articoli})


# --- Unione europea ----------------------------------------------------------------------------------------------

_VERSIONE_UE = "testo pubblicato nella Gazzetta ufficiale dell'Unione europea, non consolidato con le modifiche successive"
_ARTICOLO_UE = re.compile(r"(?m)^\s*Articolo\s+(\d{1,3})\s*$")


def _estremi_ue_nel_testo(richiesta: Richiesta, testo: str) -> bool:
    return bool(re.search(rf"(?<!\d)(?:{richiesta.anno}/0*{richiesta.numero}|0*{richiesta.numero}/{richiesta.anno})(?!\d)", testo))


def _data_ue(titolo: str) -> str:
    from .richiesta import _MESI

    data = re.search(r"\bdel\s+(\d{1,2})(?:°|º|o)?\s+([a-z]+)\s+(\d{4})", titolo)
    return (f"{data[3]}-{_MESI.index(data[2].lower()) + 1:02d}-{int(data[1]):02d}"
            if data and data[2].lower() in _MESI else "")


def _eurlex_pdf(richiesta: Richiesta, rete: ClienteCortese, sorgente: str) -> Documento:
    from pct.gazzetta.eurlex import url_eurlex
    from pct.prassi.fonti import testo_pdf

    risposta = rete.get(sorgente, intestazioni={"Accept": "application/pdf", "Accept-Language": "it"}, massimo=25)
    if int(risposta.status_code) == 404 or "pdf" not in str(risposta.headers.get("Content-Type") or ""):
        raise NonTrovato("l'Ufficio delle pubblicazioni dell'Unione non ha il testo in italiano di questo atto")
    try:
        testo = pulisci(testo_pdf(risposta.content))
    except Exception as exc:
        raise NonTrovato("il PDF ufficiale dell'atto non è leggibile") from exc
    inizio = re.search(r"(?i)\b(?:regolamento|direttiva)\b[^\n]{0,40}\d{1,4}/\d{1,4}", testo)
    titolo = " ".join(testo[inizio.start(): inizio.start() + 420].split()) if inizio else ""
    if not titolo or not _estremi_ue_nel_testo(richiesta, titolo[:200]):
        raise NonTrovato("l'atto restituito dall'Ufficio delle pubblicazioni non ha gli estremi chiesti")
    segni = list(_ARTICOLO_UE.finditer(testo))
    articoli = []
    for i, m in enumerate(segni):
        corpo = testo[m.end(): segni[i + 1].start() if i + 1 < len(segni) else len(testo)].strip()
        righe = corpo.split("\n")
        rubrica = righe[0].strip() if righe and len(righe[0]) < 140 and not re.match(r"\s*(?:1\.|[a-z]\))", righe[0]) else ""
        articoli.append({"numero": m.group(1), "rubrica": rubrica, "intestazione": f"Articolo {m.group(1)}",
                         "testo": pulisci("\n".join(righe[1:] if rubrica else righe))})
    return Documento(
        fonte="eurlex", ente="Unione europea — Ufficio delle pubblicazioni (EUR-Lex)", titolo=titolo, tipo=richiesta.tipo,
        numero=richiesta.numero, anno=richiesta.anno, data=_data_ue(titolo), url=url_eurlex(richiesta.celex),
        url_testo=sorgente, testo=testo, versione=_VERSIONE_UE + " (letto dal PDF ufficiale)",
        articoli=[a for a in articoli if a["testo"]], oggetto=titolo, extra={"celex": richiesta.celex})


def eurlex(richiesta: Richiesta, rete: ClienteCortese) -> Documento:
    from pct.gazzetta.eurlex import url_eurlex

    if not url_eurlex(richiesta.celex):
        raise NonTrovato("estremi dell'atto dell'Unione non riconosciuti")
    sorgente = f"https://publications.europa.eu/resource/celex/{richiesta.celex}"
    risposta = rete.get(sorgente, intestazioni={"Accept": "application/xhtml+xml", "Accept-Language": "it"}, massimo=25)
    if int(risposta.status_code) == 404:
        # Gli atti meno recenti sono pubblicati solo in PDF.
        return _eurlex_pdf(richiesta, rete, sorgente)
    tipo_contenuto = str(risposta.headers.get("Content-Type") or "")
    if "html" not in tipo_contenuto:
        raise NonTrovato("il testo in italiano di questo atto non è disponibile in un formato leggibile")
    albero = lxml_html.fromstring(risposta.content, parser=lxml_html.HTMLParser(encoding="utf-8", no_network=True))
    for nodo in albero.xpath("//script|//style"):
        nodo.drop_tree()
    for nodo in albero.xpath("//p|//div|//tr|//li|//br|//h1|//h2|//h3"):
        nodo.tail = "\n" + (nodo.tail or "")          # ogni capoverso su una riga sua: i commi restano distinti
    titolo = " ".join(" ".join(n.text_content() for n in albero.xpath("//*[contains(@class,'eli-main-title')]")
                               or albero.xpath("//*[contains(@class,'oj-doc-ti')]")).split())
    anno, numero = richiesta.anno, richiesta.numero
    if not titolo or not _estremi_ue_nel_testo(richiesta, titolo):
        raise NonTrovato("l'atto restituito dall'Ufficio delle pubblicazioni non ha gli estremi chiesti")
    articoli = []
    for nodo in albero.xpath("//div[contains(@class,'eli-subdivision') and starts-with(@id,'art_')]"):
        if not re.fullmatch(r"art_\d+[a-z]*", str(nodo.get("id") or "")):
            continue
        intestazione = " ".join(" ".join(n.text_content() for n in nodo.xpath(".//p[contains(@class,'oj-ti-art')]")).split())
        rubrica = " ".join(" ".join(n.text_content() for n in nodo.xpath(".//*[contains(@class,'oj-sti-art')]")).split())
        corpo = pulisci(nodo.text_content())
        for testa in (intestazione, rubrica):
            if testa and corpo.startswith(testa):
                corpo = corpo[len(testa):].strip()
        if numero_articolo(intestazione) and corpo:
            articoli.append({"numero": numero_articolo(intestazione), "rubrica": rubrica, "intestazione": intestazione,
                             "testo": corpo})
    testo = pulisci(albero.text_content())
    data_iso = _data_ue(titolo)
    return Documento(
        fonte="eurlex", ente="Unione europea — Ufficio delle pubblicazioni (EUR-Lex)", titolo=titolo[:600],
        tipo=richiesta.tipo, numero=numero, anno=anno, data=data_iso, url=url_eurlex(richiesta.celex),
        url_testo=sorgente, testo=testo,
        versione=_VERSIONE_UE, articoli=articoli, oggetto=titolo[:600], extra={"celex": richiesta.celex})


__all__ = ["eurlex", "gazzetta", "normattiva", "numero_articolo"]
