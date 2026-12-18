"""Fatti di merito dei documenti del fascicolo: contratti e supplenze, diffide, lettere e risposte, decreti,
sentenze della causa, verbali, fatture.

Estrazione nel motore documenti (``motore_documenti.leggi_testo``), mai nella richiesta dell'avvocato (CLAUDE.md,
«Registro delle letture»). Ogni fatto:
- è ancorato a parole del testo che lo dichiarano («contratto … dal 01/09/2024 al 30/06/2025», «Oggetto: …»,
  «P.Q.M.»): niente ancora, niente fatto;
- ha nel ``valore`` la frase con cui la bozza lo racconta, sempre chiusa a fine periodo (mai tronca), e nelle prove
  la data del fatto, la pagina del documento (dalle pagine salvate dal motore OCR/PDF) e il brano;
- è «verificata» se il testo è nativo, se la seconda lettura riporta le stesse parole o se i suoi dati sono coerenti
  fra loro (periodo del contratto dentro l'anno scolastico, data della lettera non futura); altrimenti «plausibile»
  e la bozza lo racconta con il segnale «da controllare»;
- si salva come categoria «evento» con campo ``merito_<tipo>``: nessuna nuova categoria nell'archivio.

Esclusi: precedenti giurisprudenziali allegati (natura del documento o nomi oscurati «XXXXX»/«omissis»), ricevute e
buste PEC, atti di parte (ricorso, citazione, comparsa, memoria).

Base: art. 2697 c.c. (i fatti si raccontano con il documento che li prova); art. 163, comma 3, n. 4, e art. 414
n. 4 c.p.c. (esposizione dei fatti nell'atto); art. 20 CAD (impronta del documento letto).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Iterable, Sequence

from pct.registro_letture.fatti_repository import Fatto

VERSIONE_ESTRAZIONE_MERITO = "merito:v2"
_MESI = {"gennaio": 1, "febbraio": 2, "marzo": 3, "aprile": 4, "maggio": 5, "giugno": 6, "luglio": 7, "agosto": 8,
         "settembre": 9, "ottobre": 10, "novembre": 11, "dicembre": 12}
_DATA_NUM = r"(\d{1,2})\s?[/.-]\s?(\d{1,2})\s?[/.-]\s?(\d{4}|\d{2})"
_DATA_LETT = r"(\d{1,2})(?:°|º)?\s+(" + "|".join(_MESI) + r")\s+(\d{4})"
_UNA_DATA = re.compile(_DATA_NUM + "|" + _DATA_LETT, re.I)
_ANNO_SCOLASTICO = re.compile(r"\b(?:a\.?\s?s\.?|anno\s+scolastico)\s*:?\s*(20\d{2})\s*[/-]\s*(20\d{2}|\d{2})\b", re.I)
_INIZIO = re.compile(r"\b(?:dal|decorrenza(?:\s+giuridica|\s+economica)?(?:\s+dal)?|a\s+decorrere\s+dal|con\s+inizio\s+(?:il|dal)|"
                     r"presa\s+di\s+servizio(?:\s+il)?)\s*:?\s*$", re.I)
_FINE = re.compile(r"\b(?:al|fino\s+al|sino\s+al|termine(?:\s+(?:il|al))?|scadenza(?:\s+(?:il|al))?|cessazione(?:\s+(?:il|al))?)"
                   r"\s*:?\s*$", re.I)
_CONTRATTO = re.compile(r"\bcontratto\s+(?:individuale\s+)?(?:di\s+lavoro\s+)?(?:subordinato\s+)?(?:a\s+tempo\s+"
                        r"(determinato|indeterminato)|di\s+supplenza|di\s+prestazione)", re.I)
_SUPPLENZA = re.compile(r"\bsupplenz\w*\s+(annuale|temporanea|breve(?:\s+e\s+saltuaria)?|fino\s+al\s+termine\s+delle\s+attivit\w+"
                        r"\s+didattiche|(?:fino\s+)?al\s+(?:31[/.]0?8|30[/.]0?6))", re.I)
_QUALIFICA = re.compile(r"\b(?:in\s+qualit[àa]\s+di|profilo\s+(?:professionale\s+)?(?:di\s+)?|qualifica\s+(?:di\s+)?)\s*:?\s*"
                        r"((?:docente|insegnante|collaboratore|assistente|educatore)[A-Za-zÀ-ÿ' ]{0,50}?)"
                        r"(?=[,.;\n]|\s+(?:presso|per|con|dal|nella|classe|a\s+tempo))", re.I)
_CLASSE = re.compile(r"\bclasse\s+di\s+concorso\s*:?\s*([A-Z]{1,2}\s?-?\s?\d{2,3})\b", re.I)
_SCUOLA = re.compile(r"\b((?:Istituto\s+(?:Comprensivo|Tecnico|Professionale|d['’]\s?Istruzione\s+Superiore|Statale|Magistrale)|"
                     r"Liceo|Direzione\s+Didattica|Circolo\s+Didattico|Scuola\s+(?:Primaria|Secondaria))\b[^\n,;]{2,90})", re.I)
_FINE_NOME_SCUOLA = re.compile(r"\s+(?:in\s+virt[uù]|per\s|con\s|ai\s+sensi|tra\s|e\s+il\s|rappresentat|codice|c\.f\.|via\s)", re.I)
_OGGETTO = re.compile(r"(?:^|\n)\s*(?:Oggetto|OGGETTO)\s*:\s*([^\n]{8,240})")
_DIFFIDA = re.compile(r"\b(diffid\w+|mett\w*\s+in\s+mora|messa\s+in\s+mora)\b", re.I)
_RICHIESTA = re.compile(r"\b(?:diffida|diffidano|chiede|chiedono|invita|invitano|intima|intimano)\b", re.I)
_TERMINE = re.compile(r"\bentro\s+(?:e\s+non\s+oltre\s+)?(?:il\s+termine\s+di\s+)?(\d{1,3}|quindici|trenta|sessanta|dieci|venti)"
                      r"\s+giorni\b", re.I)
_RISPOSTA = re.compile(r"\b(?:in\s+riscontro\s+(?:alla|a|al)|in\s+risposta\s+(?:alla|a|al)|riscontrando\s+la|in\s+esito\s+alla|"
                       r"con\s+riferimento\s+alla\s+(?:Vostra|Sua|nota|richiesta|istanza|diffida))\b", re.I)
_PQM = re.compile(r"\bP\.?\s?Q\.?\s?M\.?(?=\W)|\bper\s+questi\s+motivi\b", re.I)
_DECISIONE = re.compile(r"\b(?:accoglie|rigetta|dichiara|condanna|revoca|conferma|respinge)\b", re.I)
_INGIUNGE = re.compile(r"\bingiunge\s+a\s+([^,]{3,120}?)\s+di\s+pagare[^.]{0,80}?(?:somma\s+di\s+)?(?:€|euro)\s*([\d.]+,\d{2})", re.I)
_VERBALE = re.compile(r"\bverbale\s+(?:di\s+|del\s+|della\s+)?([a-zà-ù ]{3,60}?)(?:\s+del\s+" + _DATA_NUM + r")?\b", re.I)
_FATTURA = re.compile(r"\bfattura\s+(?:n\.?|numero)\s*([\w/-]{1,20})\s+del\s+" + _DATA_NUM, re.I)
_TOTALE = re.compile(r"\b(?:totale\s+(?:documento|fattura|da\s+pagare)|importo\s+totale)\s*:?\s*(?:€|euro|eur)?\s*([\d.]+,\d{2})", re.I)
_LUOGO_DATA = re.compile(r"(?:^|\n)\s*[A-ZÀ-Ý][A-Za-zÀ-ÿ' ]{2,40},?\s+(?:l[ìi]\s+)?(?:" + _DATA_NUM + "|" + _DATA_LETT + r")\s*(?:\n|$)",
                         re.I)
_RICEVUTA_PEC = re.compile(r"^\s*(?:CONSEGNA|ACCETTAZIONE|AVVENUTA\s+CONSEGNA|POSTA\s+CERTIFICATA|ANOMALIA|AVVISO|"
                           r"DEPOSITO\s+TELEMATICO|COPIA\s+NON\s+CRITTOGRAFATA|NOTIFICAZIONE\s+AI\s+SENSI|ERRORE)\b", re.I)
_ATTO_DI_PARTE = re.compile(r"\b(?:RICORSO|ATTO DI CITAZIONE|COMPARSA|MEMORIA|ATTO DI PRECETTO|NOTE DI TRATTAZIONE)\b")
_OSCURATO = re.compile(r"\bX{4,}\b|\bomissis\b|\[\s*\.\.\.\s*\]", re.I)
_NUMERI = {"dieci": 10, "quindici": 15, "venti": 20, "trenta": 30, "sessanta": 60}
_FINE_PERIODO = re.compile(r"[.;](?=\s|$)|\n\s*\n")
FRASE_MASSIMA = 420


def _iso_num(g: str, m: str, a: str) -> str:
    anno = int(a) + (2000 if len(a) == 2 else 0)
    try:
        return date(anno, int(m), int(g)).isoformat()
    except ValueError:
        return ""


def _iso(match: re.Match, primo: int = 1) -> str:
    """Data ISO da un gruppo numerico (gg/mm/aaaa) o letterale («1 settembre 2025»)."""
    g = match.groups()[primo - 1:primo + 5]
    if g[0]:
        return _iso_num(g[0], g[1], g[2])
    if len(g) >= 6 and g[3]:
        try:
            return date(int(g[5]), _MESI[g[4].lower()], int(g[3])).isoformat()
        except (ValueError, KeyError):
            return ""
    return ""


def _it(iso: str) -> str:
    return f"{iso[8:10]}/{iso[5:7]}/{iso[:4]}" if iso else ""


def _spazi(testo: str) -> str:
    return " ".join(str(testo or "").split())


def _date(testo: str) -> list[tuple[int, int, str]]:
    out = []
    for m in _UNA_DATA.finditer(testo):
        iso = _iso(m)
        if iso:
            out.append((m.start(), m.end(), iso))
    return out


_ABBREVIAZIONI = re.compile(r"(?i)(?:\b(?:art|artt|n|nn|sig|sigg|sig\.ra|dott|prof|avv|ecc|pag|cfr|lett|co|comma|s\.p\.a|"
                            r"s\.r\.l|s\.a\.s|s\.n\.c|c\.p\.c|c\.c|c\.p|d\.lgs|d\.l|d\.p\.r|l|p\.iva|c\.f|v|vs|ss|segg|"
                            r"a\.s|prot|rif|tel|ord|sez|r\.g)|\b[A-Za-z])$")


def frase_intera(testo: str, inizio: int, *, massimo: int = FRASE_MASSIMA) -> str:
    """Dal punto indicato fino alla fine del periodo (punto o punto e virgola seguiti da maiuscola, a capo o fine testo;
    non dopo un'abbreviazione come «S.p.A.» o «art.»). Se il periodo non finisce entro il massimo: stringa vuota,
    mai una frase tronca."""
    pezzo = testo[inizio:inizio + massimo + 1]
    for m in re.finditer(r"[.;](?=\s|$)|\n\s*\n", pezzo):
        prima = pezzo[:m.start()]
        if m.group(0) == "." and _ABBREVIAZIONI.search(prima.split()[-1] if prima.split() else ""):
            continue
        dopo = pezzo[m.end():].lstrip()
        if m.group(0) in ".;" and dopo and not (dopo[0].isupper() or dopo[0] in "«\"'(" or pezzo[m.end():m.end() + 2].count("\n")):
            continue
        return _spazi(prima).rstrip(" ,:") + "."
    if len(testo) - inizio <= massimo and testo[inizio:].strip():
        resto = _spazi(testo[inizio:]).rstrip(" ,:")
        return resto if resto.endswith(".") else ""
    return ""


def _pagina(testo: str, posizione: int, ancora: str, pagine: Sequence[str]) -> str:
    """La pagina del documento: dalle pagine salvate dal motore OCR/PDF (la pagina che contiene l'ancora), dai salti
    pagina o dalle intestazioni «Pagina n» del testo."""
    chiave = re.sub(r"\W+", "", ancora.lower())[:60]
    if pagine and chiave:
        for numero, pagina in enumerate(pagine, 1):
            if chiave in re.sub(r"\W+", "", str(pagina or "").lower()):
                return str(numero)
    if "\f" in testo:
        return str(testo[:posizione].count("\f") + 1)
    marcatori = list(re.finditer(r"\bpag(?:ina|\.)\s*(\d{1,3})\s*(?:di|/)\s*\d{1,3}\b", testo, re.I))
    if marcatori:
        prima = [m for m in marcatori if m.start() <= posizione]
        if not prima:
            return "1"
        ultimo = prima[-1]
        # Piè di pagina («Pagina 1 di 3» a fine pagina): il testo dopo è della pagina successiva.
        in_testa = marcatori[0].start() < max(200, len(testo) // 20)
        return ultimo.group(1) if in_testa else str(int(ultimo.group(1)) + 1)
    return "1" if not pagine and len(testo) < 3500 else ""


@dataclass
class _Lettura:
    testo: str
    origine: str
    secondario: str
    pagine: Sequence[str]
    oggi: date


def _fatto(l: _Lettura, inizio: int, fine: int, *, campo: str, frase: str, data_fatto: str, regola: str,
           coerente: bool = False, etichetta: str = "", chiave: str = "") -> Fatto | None:
    frase = _spazi(frase).strip()
    if not frase or not frase.endswith((".", "»", ")")):
        return None
    if not frase.endswith("."):
        frase += "."
    ancora = _spazi(l.testo[inizio:fine])
    parole = set(re.findall(r"\w{4,}", ancora.lower()))
    comuni = parole & set(re.findall(r"\w{4,}", _spazi(l.secondario).lower()))
    concorde = len(parole) >= 3 and len(comuni) >= 0.8 * len(parole)
    verifica = "verificata" if l.origine == "nativo" or concorde or coerente else "plausibile"
    prove = [{"codice": "ancora_merito", "esito": "ok", "dettaglio": f"{regola}: «{ancora[:160]}»"}]
    if data_fatto:
        prove.append({"codice": "data_fatto", "esito": "ok", "dettaglio": data_fatto})
    pagina = _pagina(l.testo, inizio, ancora, l.pagine)
    if pagina:
        prove.append({"codice": "pagina", "esito": "ok", "dettaglio": pagina})
    if l.origine != "nativo":
        prove.append({"codice": "doppia_lettura", "esito": "ok" if concorde else "attenzione",
                      "dettaglio": "stesse parole nella seconda lettura" if concorde else "una sola lettura OCR"})
    if coerente:
        prove.append({"codice": "coerenza", "esito": "ok", "dettaglio": "dati del documento coerenti fra loro"})
    brano = _spazi(l.testo[max(0, inizio - 60):min(len(l.testo), fine + 60)])
    # Valore: la chiave del fatto (data, periodo, numero); valore letto: la frase con cui la bozza lo racconta.
    return Fatto(categoria="evento", campo=f"merito_{campo}", valore=(chiave or data_fatto or frase)[:120], valore_letto=frase[:1200],
                 etichetta=(etichetta or frase)[:120], contesto=brano[:300], posizione=inizio, origine=l.origine,
                 confidenza=.95 if verifica == "verificata" else .7, verifica=verifica, prove=prove)


def _contratto(l: _Lettura) -> list[Fatto]:
    t = l.testo
    m = _CONTRATTO.search(t)
    anno = _ANNO_SCOLASTICO.search(t)
    date_testo = _date(t)
    dal = al = ""
    pos_dal = pos_al = -1
    for inizio, fine, iso in date_testo:
        prima = t[max(0, inizio - 45):inizio]
        if not dal and _INIZIO.search(prima):
            dal, pos_dal = iso, inizio
        elif dal and not al and _FINE.search(prima) and iso > dal:
            al, pos_al = iso, inizio
    if not (m or anno) or not (dal or anno):
        return []
    tipo = {"determinato": "a tempo determinato", "indeterminato": "a tempo indeterminato"}.get(
        ((m.group(1) if m else "") or "").lower(), "di supplenza" if m and "supplenza" in m.group(0).lower() else "")
    frase = f"Contratto di lavoro {tipo}".replace("  ", " ").strip()
    anni = ""
    coerente = False
    if anno:
        fine_anno = anno.group(2) if len(anno.group(2)) == 4 else "20" + anno.group(2)
        anni = f"{anno.group(1)}/{fine_anno}"
        frase += f" per l'anno scolastico {anni}"
        # Coerenza: il periodo cade nell'anno scolastico (1 settembre - 31 agosto).
        coerente = bool(dal) and f"{anno.group(1)}-09-01" <= dal <= f"{fine_anno}-08-31" and (not al or al <= f"{fine_anno}-08-31")
    supplenza = _SUPPLENZA.search(t)
    if supplenza:
        frase += f", supplenza {_spazi(supplenza.group(1)).lower()}"
    qualifica = _QUALIFICA.search(t)
    if qualifica:
        frase += f", in qualità di {_spazi(qualifica.group(1)).strip()}"
        classe = _CLASSE.search(t)
        if classe:
            frase += f", classe di concorso {_spazi(classe.group(1))}"
    scuola = _SCUOLA.search(t)
    if scuola:
        nome = _FINE_NOME_SCUOLA.split(_spazi(scuola.group(1)))[0].strip(" .\"'“”")
        if 6 <= len(nome) <= 90:
            frase += f", presso {nome}"
    if dal and al:
        frase += f", dal {_it(dal)} al {_it(al)}"
    elif dal:
        frase += f", con decorrenza dal {_it(dal)}"
    inizio = min(x for x in (m.start() if m else -1, anno.start() if anno else -1, pos_dal) if x >= 0)
    fine = max(x for x in (m.end() if m else 0, anno.end() if anno else 0, pos_al if pos_al >= 0 else pos_dal) if x >= 0)
    fatto = _fatto(l, inizio, max(fine, inizio + 10), campo="contratto", frase=frase + ".", data_fatto=dal or f"{anni[:4]}-09-01",
                   chiave=f"{dal}|{al}" if dal else f"a.s. {anni}",
                   regola="contratto con anno scolastico o periodo", coerente=coerente,
                   etichetta=f"Contratto a.s. {anni}" if anni else f"Contratto dal {_it(dal)}")
    return [fatto] if fatto else []


def _data_lettera(t: str) -> tuple[str, int]:
    m = _LUOGO_DATA.search(t[:2500])
    if m:
        return _iso(m), m.start()
    return "", -1


def _lettera(l: _Lettura, nome: str, pec: bool) -> list[Fatto]:
    t = l.testo
    data, _ = _data_lettera(t)
    if data and data > l.oggi.isoformat():
        data = ""
    risposta = _RISPOSTA.search(t[:5000])
    if risposta:
        quando = f" del {_it(data)}" if data else ""
        citazione = frase_intera(t, risposta.start())
        if citazione:
            f = _fatto(l, risposta.start(), risposta.start() + len(citazione), campo="risposta", data_fatto=data,
                       frase=f"Con nota{quando} l'amministrazione ha risposto: «{citazione.rstrip('.')}»",
                       regola="risposta a una richiesta", coerente=bool(data), etichetta=f"Risposta{quando}")
            return [f] if f else []
    if pec:
        return []  # una PEC (busta o ricevuta) non è la lettera: lo è il documento allegato
    oggetto = _OGGETTO.search(t)
    if oggetto and _RICEVUTA_PEC.match(oggetto.group(1)):
        return []
    diffida = bool(_DIFFIDA.search(t[:5000])) or "diffida" in nome
    if not (oggetto or diffida):
        return []
    tipo = "Diffida e messa in mora" if diffida else "Lettera"
    frase = tipo + (f" del {_it(data)}" if data else "")
    if oggetto:
        testo_oggetto = _spazi(oggetto.group(1)).rstrip(" .")
        frase += f" avente ad oggetto «{testo_oggetto}»"
    richiesta = _RICHIESTA.search(t, oggetto.end() if oggetto else 0)
    citazione = frase_intera(t, richiesta.start()) if richiesta else ""
    if citazione and len(citazione) > 25:
        frase += f", nella quale si legge: «{citazione.rstrip('.')}»"
    termine = _TERMINE.search(t)
    if termine and citazione and termine.group(0).lower() not in citazione.lower():
        giorni = termine.group(1)
        frase += f", con termine di {_NUMERI.get(giorni.lower(), giorni)} giorni"
    ancora = oggetto or richiesta or _DIFFIDA.search(t)
    if not ancora:
        return []
    f = _fatto(l, ancora.start(), ancora.end(), campo="diffida" if diffida else "lettera", frase=frase + ".", data_fatto=data,
               regola="oggetto o richiesta della lettera", coerente=bool(data and oggetto),
               etichetta=f"{tipo}" + (f" del {_it(data)}" if data else ""))
    return [f] if f else []


def _provvedimento(l: _Lettura, cliente: str) -> list[Fatto]:
    t = l.testo
    ingiunge = _INGIUNGE.search(t)
    if ingiunge:
        citazione = frase_intera(t, ingiunge.start())
        if citazione:
            f = _fatto(l, ingiunge.start(), ingiunge.end(), campo="decreto_ingiuntivo", data_fatto="", chiave=ingiunge.group(2),
                       frase=f"Il decreto ingiuntivo dispone: «{citazione.rstrip('.')}»", regola="dispositivo del decreto ingiuntivo",
                       etichetta=f"Decreto ingiuntivo per € {ingiunge.group(2)}")
            return [f] if f else []
    # La decisione di un'altra causa (precedente allegato) non è un fatto della causa: serve il nome dell'assistito.
    nomi_cliente = [n for n in re.findall(r"[A-Za-zÀ-ÿ']{4,}", cliente or "")]
    if _OSCURATO.search(t) or (nomi_cliente and not any(re.search(rf"\b{re.escape(n)}\b", t, re.I) for n in nomi_cliente)):
        return []
    pqm = _PQM.search(t)
    if not pqm:
        return []
    decisione = _DECISIONE.search(t, pqm.end())
    if not decisione or decisione.start() - pqm.end() > 600:
        return []
    citazione = frase_intera(t, decisione.start(), massimo=600)
    if not citazione:
        return []
    tipo = "sentenza" if re.search(r"\bsentenza\b", t[:3000], re.I) else "provvedimento"
    f = _fatto(l, decisione.start(), decisione.start() + len(citazione), campo="decisione", data_fatto="",
               frase=f"Con {tipo} il giudice ha così deciso: «{citazione.rstrip('.')}»", regola="dispositivo dopo P.Q.M.",
               etichetta=f"Dispositivo della {tipo}")
    return [f] if f else []


def _verbale(l: _Lettura) -> list[Fatto]:
    m = _VERBALE.search(l.testo[:2000])
    if not m:
        return []
    data = _iso_num(m.group(2), m.group(3), m.group(4)) if m.group(2) else ""
    frase = f"Verbale di {_spazi(m.group(1)).lower()}" + (f" del {_it(data)}" if data else "")
    f = _fatto(l, m.start(), m.end(), campo="verbale", frase=frase + ".", data_fatto=data, regola="intestazione del verbale",
               coerente=bool(data))
    return [f] if f else []


def _fattura(l: _Lettura) -> list[Fatto]:
    m = _FATTURA.search(l.testo)
    if not m:
        return []
    data = _iso_num(m.group(2), m.group(3), m.group(4))
    totale = _TOTALE.search(l.testo)
    frase = f"Fattura n. {m.group(1)} del {_it(data)}" + (f", per un totale di € {totale.group(1)}" if totale else "")
    f = _fatto(l, m.start(), m.end(), campo="fattura", frase=frase + ".", data_fatto=data, regola="numero e data della fattura",
               chiave=f"{m.group(1)}|{data}",
               coerente=bool(data and totale))
    return [f] if f else []


def estrai_merito(testo: str, *, origine: str, nome: str = "", testo_secondario: str = "",
                  nature: Iterable[str] = (), pagine: Sequence[str] = (), cliente: str = "",
                  oggi: date | None = None) -> list[Fatto]:
    """I fatti di merito del documento, ancorati; nessun fatto se il documento non è di uno dei tipi riconosciuti."""
    testo = str(testo or "")
    if not testo.strip():
        return []
    nature = set(nature)
    if "precedente_giurisprudenziale" in nature or "procura" in nature or "documento_identita" in nature:
        return []
    l = _Lettura(testo, origine, testo_secondario, list(pagine or ()), oggi or date.today())
    nome_basso = str(nome or "").lower()
    pec = "messaggio_pec" in nature or bool(_RICEVUTA_PEC.match(nome or "")) or nome_basso.endswith((".eml", ".msg"))
    # Una nota di risposta che parla di contratti resta una risposta; un contratto si riconosce dalla natura, dal nome
    # o dall'intestazione (le prime righe), non da una menzione nel corpo.
    if _RISPOSTA.search(testo[:1500]) and "contratto_lavoro" not in nature:
        return _lettera(l, nome_basso, pec)
    if not pec and ("contratto_lavoro" in nature or "contratto_prestazione_opera" in nature or "contratt" in nome_basso
                    or _CONTRATTO.search(testo[:600])):
        # Un contratto non si legge mai come lettera, anche se manca il periodo.
        return _contratto(l)
    if not pec and re.search(r"fattura", nome_basso + " " + testo[:400], re.I):
        return _fattura(l)
    if not pec and re.search(r"\b(sentenza|decreto|ordinanza)\b", nome_basso + " " + testo[:1500], re.I):
        return _provvedimento(l, cliente)
    if not pec and re.search(r"\bverbale\b", nome_basso + " " + testo[:600], re.I):
        return _verbale(l)
    if _ATTO_DI_PARTE.search(testo[:1500]) and not pec:
        return []
    return _lettera(l, nome_basso, pec)


__all__ = ["FRASE_MASSIMA", "VERSIONE_ESTRAZIONE_MERITO", "estrai_merito", "frase_intera"]
