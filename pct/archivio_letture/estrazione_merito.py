"""Fatti di merito dei documenti del fascicolo: contratti e supplenze, diffide, lettere e risposte, decreti,
sentenze, verbali, fatture.

Estrazione nel motore documenti (``motore_documenti.leggi_testo``), mai nella richiesta dell'avvocato (CLAUDE.md,
«Registro delle letture»). Ogni fatto:
- è ancorato a parole del testo che lo dichiarano («contratto … dal 01/09/2024 al 30/06/2025», «Oggetto: …»,
  «P.Q.M.»): niente ancora, niente fatto;
- porta il brano (``contesto``), la posizione e la pagina del documento (prova «pagina» quando il testo ha i salti
  pagina dell'estrazione);
- è «verificata» se il testo è nativo o la seconda lettura OCR riporta lo stesso brano, altrimenti «plausibile» e
  resta da confermare (``Contesto.testo_secondario``, come per la domanda dell'atto);
- si salva come categoria «evento» con campo ``merito_<tipo>``: nessuna nuova categoria nell'archivio.

L'etichetta è la frase con cui la bozza racconta il fatto («Contratto di lavoro a tempo determinato per l'anno
scolastico 2024/2025, dal 01/09/2024 al 30/06/2025»): solo parole copiate dal documento o forme fisse.

Base: art. 2697 c.c. (onere della prova, i fatti si raccontano con il documento che li prova); art. 163, comma 3,
n. 4, e art. 414 n. 4 c.p.c. (esposizione dei fatti nell'atto); art. 20 CAD (impronta del documento letto).
"""
from __future__ import annotations

import re
from datetime import date
from typing import Iterable

from pct.registro_letture.fatti_repository import Fatto

VERSIONE_ESTRAZIONE_MERITO = "merito:v1"
_DATA = r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{2,4})"
_ANNO_SCOLASTICO = re.compile(r"\b(?:a\.?\s?s\.?|anno scolastico)\s*(20\d{2})\s*[/-]\s*(20\d{2}|\d{2})\b", re.I)
_PERIODO = re.compile(r"\bdal\s+" + _DATA + r"\s+(?:al|fino al)\s+" + _DATA, re.I)
_CONTRATTO = re.compile(r"\bcontratto\s+(?:individuale\s+)?(?:di\s+lavoro\s+)?(?:a\s+tempo\s+(determinato|indeterminato)|"
                        r"di\s+supplenza|di\s+prestazione)", re.I)
_SUPPLENZA = re.compile(r"\bsupplenza\s+(annuale|temporanea|breve(?:\s+e\s+saltuaria)?|fino\s+al\s+termine\s+delle\s+attivit\w+\s+"
                        r"didattiche)", re.I)
_QUALIFICA = re.compile(r"\b(?:in\s+qualit[àa]\s+di|profilo\s+(?:professionale\s+)?(?:di)?|qualifica\s+(?:di)?)\s*:?\s*"
                        r"([A-Za-zÀ-ÿ' ]{4,60}?)(?=[,.;\n]|\s+(?:presso|per|con|dal|nella|classe))", re.I)
_CLASSE = re.compile(r"\bclasse\s+di\s+concorso\s*:?\s*([A-Z]{1,2}\s?-?\s?\d{2,3})\b", re.I)
_SCUOLA = re.compile(r"\b((?:Istituto\s+(?:Comprensivo|Tecnico|Professionale|d['’]Istruzione\s+Superiore|Statale)|Liceo|"
                     r"Direzione\s+Didattica|Circolo\s+Didattico|I\.?\s?C\.?|I\.?\s?I\.?\s?S\.?)\s+[^\n,;]{3,70})", re.I)
_OGGETTO = re.compile(r"(?:^|\n)\s*Oggetto\s*:\s*([^\n]{8,240})", re.I)
_DIFFIDA = re.compile(r"\b(diffid\w+|mett\w*\s+in\s+mora|intim\w+|invit\w+\s+e\s+diffid\w+)\b", re.I)
_RICHIESTA = re.compile(r"\b((?:diffida|diffidano|chiede|chiedono|invita|invitano|intima|intimano)\b[^.]{20,400}\.)", re.I)
_TERMINE = re.compile(r"\bentro\s+(?:e\s+non\s+oltre\s+)?(?:il\s+termine\s+di\s+)?(\d{1,3}|quindici|trenta|sessanta|dieci|venti)"
                      r"\s+giorni\b", re.I)
_RISPOSTA = re.compile(r"\b(?:in\s+riscontro\s+(?:alla|a)|in\s+risposta\s+(?:alla|a)|con\s+riferimento\s+alla\s+(?:Vostra|Sua|"
                       r"nota|richiesta|istanza|diffida))\b[^.]{5,300}\.", re.I)
_PQM = re.compile(r"\bP\.?\s?Q\.?\s?M\.?\b|\bper\s+questi\s+motivi\b", re.I)
_DECISIONE = re.compile(r"\b((?:accoglie|rigetta|dichiara|condanna|ingiunge|revoca|conferma|respinge)\b[^.]{10,500}\.)", re.I)
_INGIUNGE = re.compile(r"\bingiunge\s+a\s+([^,]{3,120}?)\s+di\s+pagare[^.]{0,80}?(?:somma\s+di\s+)?(?:€|euro)\s*([\d.]+,\d{2})", re.I)
_VERBALE = re.compile(r"\bverbale\s+(?:di\s+|del\s+|della\s+)?([a-zà-ù ]{3,60}?)(?:\s+del\s+" + _DATA + r")?\b", re.I)
_FATTURA = re.compile(r"\bfattura\s+(?:n\.?|numero)\s*([\w/-]{1,20})\s+del\s+" + _DATA, re.I)
_TOTALE = re.compile(r"\b(?:totale\s+(?:documento|fattura|da\s+pagare)|importo\s+totale)\s*:?\s*(?:€|euro|eur)?\s*([\d.]+,\d{2})",
                     re.I)
_DATA_LETTERA = re.compile(r"(?:^|\n)\s*[A-ZÀ-Ý][A-Za-zÀ-ÿ' ]{2,40},?\s+(?:l[ìi]\s+)?" + _DATA + r"\s*(?:\n|$)")
_NUMERI = {"dieci": 10, "quindici": 15, "venti": 20, "trenta": 30, "sessanta": 60}


def _iso(g: str, m: str, a: str) -> str:
    anno = int(a) + (2000 if len(a) == 2 else 0)
    try:
        return date(anno, int(m), int(g)).isoformat()
    except ValueError:
        return ""


def _it(iso: str) -> str:
    return f"{iso[8:10]}/{iso[5:7]}/{iso[:4]}" if iso else ""


def _spazi(testo: str) -> str:
    return " ".join(str(testo or "").split())


def _pagina(testo: str, posizione: int) -> str:
    """La pagina del documento, se l'estrazione ha conservato i salti pagina (\\f)."""
    return str(testo[:posizione].count("\f") + 1) if "\f" in testo else ""


def _fatto(testo: str, inizio: int, fine: int, *, campo: str, valore: str, etichetta: str, origine: str,
           secondario: str, regola: str) -> Fatto:
    brano = _spazi(testo[max(0, inizio - 60):min(len(testo), fine + 60)])
    ancora = _spazi(testo[inizio:fine])
    # Verificata: testo nativo, oppure la seconda lettura dell'OCR contiene le stesse parole dell'ancora.
    concorde = len(ancora) >= 12 and ancora.lower() in _spazi(secondario).lower()
    verifica = "verificata" if origine == "nativo" or concorde else "plausibile"
    prove = [{"codice": "ancora_merito", "esito": "ok", "dettaglio": f"{regola}: «{ancora[:160]}»"}]
    pagina = _pagina(testo, inizio)
    if pagina:
        prove.append({"codice": "pagina", "esito": "ok", "dettaglio": pagina})
    if origine != "nativo":
        prove.append({"codice": "doppia_lettura", "esito": "ok" if concorde else "attenzione",
                      "dettaglio": "stesse parole nella seconda lettura" if concorde else "da confermare: una sola lettura OCR"})
    return Fatto(categoria="evento", campo=f"merito_{campo}", valore=valore, valore_letto=ancora[:240], etichetta=etichetta,
                 contesto=brano[:500], posizione=inizio, origine=origine, confidenza=.95 if verifica == "verificata" else .7,
                 verifica=verifica, prove=prove)


def _contratto(testo: str, **kw) -> list[Fatto]:
    m = _CONTRATTO.search(testo)
    periodo = _PERIODO.search(testo)
    if not m or not periodo:
        return []
    dal, al = _iso(*periodo.group(1, 2, 3)), _iso(*periodo.group(4, 5, 6))
    if not dal or not al or al < dal:
        return []
    tipo = {"determinato": "a tempo determinato", "indeterminato": "a tempo indeterminato"}.get(
        (m.group(1) or "").lower(), "di supplenza" if "supplenza" in m.group(0).lower() else "")
    parti = [f"Contratto di lavoro {tipo}".strip()]
    anno = _ANNO_SCOLASTICO.search(testo)
    if anno:
        fine_anno = anno.group(2) if len(anno.group(2)) == 4 else "20" + anno.group(2)
        parti.append(f"per l'anno scolastico {anno.group(1)}/{fine_anno}")
    supplenza = _SUPPLENZA.search(testo)
    if supplenza:
        parti.append(f"(supplenza {_spazi(supplenza.group(1)).lower()})")
    qualifica = _QUALIFICA.search(testo)
    classe = _CLASSE.search(testo)
    if qualifica:
        parti.append(f"in qualità di {_spazi(qualifica.group(1)).strip()}"
                     + (f", classe di concorso {_spazi(classe.group(1))}" if classe else ""))
    scuola = _SCUOLA.search(testo)
    if scuola:
        parti.append(f"presso {_spazi(scuola.group(1)).rstrip(' .')}")
    parti.append(f"dal {_it(dal)} al {_it(al)}")
    inizio = min(m.start(), periodo.start())
    fine = max(m.end(), periodo.end())
    return [_fatto(testo, inizio, fine, campo="contratto", valore=f"{dal}|{al}", etichetta=" ".join(parti),
                   regola="contratto con il periodo", **kw)]


def _lettera(testo: str, nome: str, **kw) -> list[Fatto]:
    fatti: list[Fatto] = []
    oggetto = _OGGETTO.search(testo)
    data = _DATA_LETTERA.search(testo[:1500])
    data_iso = _iso(*data.group(1, 2, 3)) if data else ""
    diffida = bool(_DIFFIDA.search(testo[:4000])) or "diffida" in nome.lower()
    risposta = _RISPOSTA.search(testo[:4000])
    if risposta:
        quando = f" del {_it(data_iso)}" if data_iso else ""
        fatti.append(_fatto(testo, risposta.start(), risposta.end(), campo="risposta", valore=data_iso or "senza_data",
                            etichetta=f"Nota di risposta{quando}: «{_spazi(risposta.group(0))[:300]}»",
                            regola="risposta a una richiesta", **kw))
        return fatti
    if not (oggetto or diffida):
        return []
    richiesta = _RICHIESTA.search(testo)
    termine = _TERMINE.search(testo)
    tipo = "Diffida e messa in mora" if diffida else "Lettera"
    frase = tipo + (f" del {_it(data_iso)}" if data_iso else "")
    if oggetto:
        frase += f", oggetto: «{_spazi(oggetto.group(1)).rstrip('.')}»"
    if richiesta:
        frase += f"; si legge: «{_spazi(richiesta.group(1))[:320]}»"
    if termine:
        giorni = termine.group(1)
        frase += f" (termine di {_NUMERI.get(giorni.lower(), giorni)} giorni)"
    ancora = oggetto or richiesta or _DIFFIDA.search(testo)
    if not ancora:
        return []
    fatti.append(_fatto(testo, ancora.start(), ancora.end(), campo="diffida" if diffida else "lettera",
                        valore=data_iso or "senza_data", etichetta=frase, regola="oggetto o richiesta della lettera", **kw))
    return fatti


def _provvedimento(testo: str, nome: str, **kw) -> list[Fatto]:
    fatti: list[Fatto] = []
    ingiunge = _INGIUNGE.search(testo)
    if ingiunge:
        fatti.append(_fatto(testo, ingiunge.start(), ingiunge.end(), campo="decreto_ingiuntivo", valore=ingiunge.group(2),
                            etichetta=f"Decreto ingiuntivo: «{_spazi(ingiunge.group(0))[:300]}»",
                            regola="dispositivo del decreto ingiuntivo", **kw))
        return fatti
    pqm = _PQM.search(testo)
    if pqm:
        decisione = _DECISIONE.search(testo, pqm.end())
        if decisione and decisione.start() - pqm.end() < 600:
            tipo = "Sentenza" if re.search(r"\bsentenza\b", testo[:3000], re.I) else "Provvedimento"
            fatti.append(_fatto(testo, decisione.start(), decisione.end(), campo="decisione",
                                valore=_spazi(decisione.group(1))[:120],
                                etichetta=f"{tipo}, dispositivo: «{_spazi(decisione.group(1))[:360]}»",
                                regola="dispositivo dopo P.Q.M.", **kw))
    return fatti


def _verbale(testo: str, **kw) -> list[Fatto]:
    m = _VERBALE.search(testo[:2000])
    if not m:
        return []
    data = _iso(m.group(2), m.group(3), m.group(4)) if m.group(2) else ""
    return [_fatto(testo, m.start(), m.end(), campo="verbale", valore=data or "senza_data",
                   etichetta=f"Verbale di {_spazi(m.group(1)).lower()}" + (f" del {_it(data)}" if data else ""),
                   regola="intestazione del verbale", **kw)]


def _fattura(testo: str, **kw) -> list[Fatto]:
    m = _FATTURA.search(testo)
    if not m:
        return []
    data = _iso(*m.group(2, 3, 4))
    totale = _TOTALE.search(testo)
    etichetta = f"Fattura n. {m.group(1)} del {_it(data)}" + (f", totale € {totale.group(1)}" if totale else "")
    return [_fatto(testo, m.start(), m.end(), campo="fattura", valore=f"{m.group(1)}|{data}", etichetta=etichetta,
                   regola="numero e data della fattura", **kw)]


def estrai_merito(testo: str, *, origine: str, nome: str = "", testo_secondario: str = "",
                  nature: Iterable[str] = ()) -> list[Fatto]:
    """I fatti di merito del documento, ancorati; nessun fatto se il documento non è di uno dei tipi riconosciuti."""
    testo = str(testo or "")
    if not testo.strip():
        return []
    nature = set(nature)
    kw = {"origine": origine, "secondario": testo_secondario}
    nome_basso = str(nome or "").lower()
    fatti: list[Fatto] = []
    if "contratto_lavoro" in nature or "contratt" in nome_basso or _CONTRATTO.search(testo[:3000]):
        fatti += _contratto(testo, **kw)
    if not fatti and re.search(r"fattura", nome_basso + " " + testo[:400], re.I):
        fatti += _fattura(testo, **kw)
    if not fatti and re.search(r"\b(sentenza|decreto|ordinanza)\b", nome_basso + " " + testo[:1500], re.I):
        fatti += _provvedimento(testo, nome_basso, **kw)
    if not fatti and re.search(r"\bverbale\b", nome_basso + " " + testo[:600], re.I):
        fatti += _verbale(testo, **kw)
    atto_di_parte = re.search(r"\b(?:RICORSO|ATTO DI CITAZIONE|COMPARSA|MEMORIA|ATTO DI PRECETTO)\b", testo[:1500])
    if not fatti and not atto_di_parte and not (nature & {"precedente_giurisprudenziale", "procura"}):
        fatti += _lettera(testo, nome_basso, **kw)
    return fatti


__all__ = ["VERSIONE_ESTRAZIONE_MERITO", "estrai_merito"]
