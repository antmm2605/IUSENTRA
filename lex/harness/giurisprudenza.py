"""Fase 5 — giurisprudenza: pronunce lette negli archivi di IUSENTRA, in sola lettura, con gli estremi.

Archivi consultati: il corpus nativo dello studio (Corte costituzionale e fonti pubbliche, ``GIURISPRUDENZA_DB``)
e il corpus pubblico SentenzeWeb della Cassazione (``IUSENTRA_SENTENZEWEB_DIRECTORY``). Entrambi si aprono in sola
lettura, con il ripiego sull'istantanea immutabile per gli archivi WAL non scrivibili.

Regola: l'harness non afferma il contenuto di una pronuncia. Riporta gli estremi trovati e la massima ufficiale
quando c'è, come «da leggere prima di citarla». La ricerca ha un tempo massimo: se l'archivio non risponde (disco
saturo) la fase lo dichiara e la risposta non aspetta.
"""
from __future__ import annotations

import logging
import os
import re
from concurrent.futures import ThreadPoolExecutor, TimeoutError as _Scaduto
from dataclasses import dataclass, field
from typing import Any, Callable

_log = logging.getLogger(__name__)
_ESECUTORE = ThreadPoolExecutor(max_workers=2, thread_name_prefix="lex-giurisprudenza")


def _esecutore_limitato():
    from lex.tempo_ricerca import EsecutoreLimitato

    return EsecutoreLimitato("lex-giurisprudenza", posti=4, per_utente=1)


# Quattro posti: due archivi per due ricerche contemporanee; uno per utente e archivio.
_ESECUTORE_LIMITATO = _esecutore_limitato()


def data_italiana(valore: str) -> str:
    """La data di deposito come la legge l'avvocato (gg/mm/aaaa); un valore non riconosciuto resta com'è."""
    from pct.formatting import format_date_it

    return format_date_it(valore) or str(valore)


@dataclass
class Pronuncia:
    archivio: str
    organo: str
    sezione: str
    numero: str
    anno: str
    data: str = ""
    url: str = ""
    massima: str = ""
    link: str = ""        # pagina leggibile nel lettore di IUSENTRA (mai la risposta JSON del motore Italgiure)
    brano: str = ""       # il passo della sentenza che cita la norma: serve a ordinare per pertinenza al tema
    pertinenza: int = 0

    @property
    def estremi(self) -> str:
        sez = f", sez. {self.sezione}" if self.sezione else ""
        return f"{self.organo}{sez}, n. {self.numero}/{self.anno}" + (f" (dep. {data_italiana(self.data)})" if self.data else "")


@dataclass
class EsitoGiurisprudenza:
    stato: str
    pronunce: list[Pronuncia] = field(default_factory=list)
    archivi: list[str] = field(default_factory=list)
    errori: list[str] = field(default_factory=list)
    righe: list[dict[str, Any]] = field(default_factory=list, repr=False)   # righe grezze (solo per il precalcolo)
    tema: str = ""                      # il tema della domanda usato per ordinare (vuoto: nessun tema riconosciuto)
    ricerca: str = ""                   # collegamento alla ricerca completa nell'archivio delle sentenze

    def to_dict(self) -> dict[str, Any]:
        return {"stato": self.stato, "archivi": self.archivi, "errori": self.errori, "tema": self.tema,
                "ricerca": self.ricerca,
                "pronunce": [dict(vars(p), estremi=p.estremi, collegamento=collegamento_leggibile(p))
                             for p in self.pronunce]}


def _url_leggibile(url: str) -> str:
    """L'URL ufficiale solo se è una pagina da leggere: la risposta JSON del motore Italgiure («select?…wt=json») no."""
    u = str(url or "")
    return "" if ("wt=json" in u or "/select?" in u or "sn.solr" in u) else u


def lettore_interno(archivio: str, ident: Any) -> str:
    """La pagina leggibile della sentenza nel lettore di IUSENTRA (stesso lettore della ricerca giuridica)."""
    if ident in (None, ""):
        return ""
    if "SentenzeWeb" in archivio:
        return f"/giurisprudenza/?sentenzeweb={ident}"
    if archivio.startswith("archivio dello studio"):
        return f"/giurisprudenza/{ident}"
    return ""


def collegamento_leggibile(p: Pronuncia) -> str:
    return p.link or _url_leggibile(p.url)


def _riga(archivio: str, r: dict[str, Any]) -> Pronuncia:
    return Pronuncia(archivio, str(r.get("organo_giudicante") or ""), str(r.get("sezione") or ""),
                     str(r.get("numero_sentenza") or ""), str(r.get("anno_sentenza") or ""), str(r.get("data_deposito") or ""),
                     _url_leggibile(str(r.get("url_pagina_ufficiale") or r.get("url_html_ufficiale") or r.get("url_pdf_ufficiale") or "")),
                     " ".join(str(r.get("massima_ufficiale") or r.get("principio_sintetico") or "").split())[:400],
                     lettore_interno(archivio, r.get("id")))


def archivi() -> list[tuple[str, Any]]:
    """Gli archivi disponibili in questo processo, in sola lettura."""
    uscita: list[tuple[str, Any]] = []
    try:
        from pct.sentenzeweb_corpus import configured_corpus

        cass = configured_corpus()
        if cass is not None:
            uscita.append(("Cassazione (SentenzeWeb)", cass))
    except Exception:
        _log.exception("harness: archivio SentenzeWeb non apribile")
    try:
        from web.helpers import get_giurisprudenza_corpus_readonly

        uscita.append(("archivio dello studio (Consulta e fonti pubbliche)", get_giurisprudenza_corpus_readonly()))
    except Exception:
        _log.debug("harness: archivio nativo non disponibile fuori dall'applicazione", exc_info=True)
    return uscita


def cerca(domanda: str, *, limite: int = 3, secondi: float | None = None,
          sorgenti: Callable[[], list[tuple[str, Any]]] | None = None, utente: str = "",
          grezze: bool = False) -> EsitoGiurisprudenza:
    """Pronunce per la domanda (testo o estremi «9449/2016») in tutti gli archivi, entro un tempo massimo."""
    secondi = float(os.environ.get("LEX_HARNESS_GIURISPRUDENZA_SECONDI", "6")) if secondi is None else secondi
    elenco = (sorgenti or archivi)()
    if not elenco:
        return EsitoGiurisprudenza("nessun archivio della giurisprudenza disponibile")
    esito = EsitoGiurisprudenza("consultata", archivi=[n for n, _ in elenco])
    # Una citazione («Cass. S.U. n. 5425/2021») si cerca per soli estremi: niente scansione del testo integrale,
    # che sugli 8,6 GB di SentenzeWeb e con il disco saturo richiede minuti.
    from pct.giurisprudenza_corpus import estremi_dalla_domanda

    coppie = estremi_dalla_domanda(domanda)["coppie"]
    domanda = f"{coppie[0][0]}/{coppie[0][1]}" if len(coppie) == 1 else domanda
    # Posti contati e tempo massimo dentro il lavoro: alla scadenza SQLite si interrompe e il posto si libera
    # (prima la ricerca proseguiva in sfondo e occupava disco e thread). Senza posto libero non si accoda.
    from lex.tempo_ricerca import EsecutoreLimitato, PostoNonDisponibile, RicercaTroppoLunga

    futuri = {}
    for nome, corpus in elenco:
        try:
            futuri[nome] = _ESECUTORE_LIMITATO.avvia(corpus.cerca_sentenze, q=domanda, limit=limite, semantica=False,
                                                    secondi=secondi, utente=f"{utente}:{nome}")
        except PostoNonDisponibile:
            esito.errori.append(f"{nome}: archivio già occupato da altre ricerche, riprova fra poco")
    for nome, futuro in futuri.items():
        try:
            righe = list(EsecutoreLimitato.attendi(futuro, secondi))
            esito.pronunce += [_riga(nome, r) for r in righe]
            if grezze:
                esito.righe += righe
        except (_Scaduto, RicercaTroppoLunga):
            esito.errori.append(f"{nome}: nessuna risposta entro {secondi:.0f} s (archivio lento o disco saturo)")
        except Exception as exc:
            _log.exception("harness: ricerca nella giurisprudenza non riuscita (%s)", nome)
            esito.errori.append(f"{nome}: errore {type(exc).__name__}")
    if esito.errori and not esito.pronunce:
        esito.stato = "archivio non disponibile"
    return esito


_ESTREMI = re.compile(r"\b(\d{1,6})/(\d{4})\b")


def per_estremi(numero: str, anno: str, **kw) -> EsitoGiurisprudenza:
    """La pronuncia con quegli estremi, se l'archivio la contiene (nessun risultato di altri anni)."""
    esito = cerca(f"{numero}/{anno}", **kw)
    esito.pronunce = [p for p in esito.pronunce if p.numero.lstrip("0") == str(numero).lstrip("0") and p.anno == str(anno)]
    return esito


def sezione(esito: EsitoGiurisprudenza) -> str:
    if not esito.pronunce:
        if esito.tema and esito.stato.startswith("nessuna pronuncia pertinente"):
            righe = ["**Giurisprudenza negli archivi di IUSENTRA**",
                     f"- Fra le pronunce che citano la norma nessuna riguarda il tema «{esito.tema}»: non ne cito di "
                     "estranee." if "non valutabile" not in esito.stato else
                     "- Le pronunce dell'indice per questa norma non hanno il passo che la cita: non posso dire quali "
                     f"riguardano il tema «{esito.tema}», quindi non le cito."]
            if esito.ricerca:
                righe.append(f"- [Ricerca completa nell'archivio delle sentenze]({esito.ricerca})")
            return "\n".join(righe)
        return ""
    titolo = ("**Giurisprudenza negli archivi di IUSENTRA** (pertinenti al tema «" + esito.tema + "»; leggere la "
              "pronuncia prima di citarla)") if esito.tema else (
        "**Giurisprudenza negli archivi di IUSENTRA** (estremi trovati; leggere la pronuncia prima di citarla)")
    righe = [titolo]
    for p in esito.pronunce:
        # La massima resta nel registro: nel testo solo gli estremi, perché il controllo delle citazioni non può
        # verificare le norme richiamate dentro una massima. Il collegamento apre la pagina leggibile della sentenza.
        link = collegamento_leggibile(p)
        righe.append(f"- [{p.estremi}]({link})" if link else f"- {p.estremi}")
    if esito.ricerca:
        righe.append(f"- [Altre pronunce sul tema]({esito.ricerca})")
    return "\n".join(righe)


_DATI = __import__("pathlib").Path(__file__).with_name("dati")
_PRECALCOLATE = _DATI / "giurisprudenza_per_norma.json.gz"
_PRECALCOLATE_VECCHIE = _DATI / "giurisprudenza_per_norma.json"


@__import__("functools").lru_cache(maxsize=2)
def _indice_da(percorso: str, mtime: float) -> dict[str, Any]:
    import gzip
    import json

    p = __import__("pathlib").Path(percorso)
    dati = p.read_bytes()
    return json.loads((gzip.decompress(dati) if p.suffix == ".gz" else dati).decode("utf-8"))


def _indice() -> dict[str, Any]:
    for p in (_PRECALCOLATE, _PRECALCOLATE_VECCHIE):
        try:
            return _indice_da(str(p), p.stat().st_mtime)
        except (OSError, ValueError):
            continue
    return {}


# Parole che non dicono il tema: richiesta di giurisprudenza, organi, tempi, riferimenti alla norma.
_NON_TEMA = frozenset("""giurisprudenza sentenza sentenze pronuncia pronunce ordinanza ordinanze cassazione corte sezioni
unite sezione recente recenti ultima ultime orientamento orientamenti massima massime principio diritto caso tema
articolo art artt comma codice civile penale procedura c.c c.p.c c.p c.p.p cod civ legge decreto d.lgs dlgs d.l l
sul sulla sullo sui sugli sulle della dello degli delle del dei nel nella nei negli nelle con per tra fra che come
quale quali quando dove cosa chi sono stato stata essere alla allo agli alle dal dalla dagli dalle una uno gli
mi ci si vi ne non anche piu molto dopo prima ancora oggi ogni tutti tutte sua suo loro questo questa quello quella
cerca cercami trova trovami dammi dimmi mostrami elenca indica spiega serve servono vorrei voglio devo posso
cliente clienti assistito assistita fatto fatti risponde rispondere possiamo nostro nostra mio mia suoi sue
dell nell sull dall all tramite recente recenti
senti senta sentite scusa scusi scusate aspetta aspetti allora ecco ciao buongiorno buonasera grazie favore hanno abbiamo
avete aveva avevano erano sara avere fare faccio fanno stava stanno quindi pero invece
""".split())


def _radice(parola: str) -> str:
    """Radice per il confronto: sei lettere; le parole corte senza la vocale finale («danno» e «danni» → «dann»)."""
    return parola[:-1] if len(parola) <= 6 else parola[:6]


def parole_del_tema(domanda: str, *, escluse: str = "") -> list[str]:
    """Le radici delle parole che dicono il tema della domanda, senza quelle della norma citata."""
    from .norme import piano

    via = {_radice(p) for p in re.findall(r"[a-z]+", piano(escluse))}
    out = []
    for p in re.findall(r"[a-z]+", piano(domanda)):
        if len(p) < 4 or p in _NON_TEMA or _radice(p) in via:
            continue
        if _radice(p) not in out:
            out.append(_radice(p))
    return out


def _pertinenza(p: Pronuncia, radici: list[str]) -> int:
    from .norme import piano

    testo = {_radice(w) for w in re.findall(r"[a-z]+", piano(" ".join((p.brano, p.massima))))}
    return sum(1 for r in radici if r in testo)


def per_norme(chiavi: list[str], *, tema: str = "", limite: int = 4) -> EsitoGiurisprudenza | None:
    """Pronunce precalcolate per norma (``scripts/lex_harness_giurisprudenza.py``): lettura istantanea, senza archivio.

    Con un ``tema`` (la domanda dell'avvocato) i candidati si ordinano per pertinenza: contano le parole del tema che
    compaiono nel passo della sentenza che cita la norma o nella massima. Una pronuncia che cita la norma ma parla
    d'altro (art. 2051 c.c. citato in una causa di somministrazione) non si propone; se nessuna è pertinente lo si
    dice, con il collegamento alla ricerca completa. Senza tema: le pronunce più recenti, come prima.
    None se nessuna delle norme è nell'indice."""
    from urllib.parse import urlencode

    from .norme import NORME

    indice = _indice()
    voci = indice.get("norme", {})
    if not any(k in voci for k in chiavi):
        return None
    campi = set(Pronuncia.__dataclass_fields__)
    trovate = [Pronuncia(**{c: v for c, v in p.items() if c in campi}) for k in chiavi for p in voci.get(k, [])]
    # Norme per cui nessuna pronuncia è stata trovata dopo la ricerca anche sulle fonti ufficiali: lo si dice, con
    # le fonti consultate e la data, invece di lasciare un elenco vuoto.
    note = [indice.get("senza_pronunce", {}).get(k, {}).get("esito", "") for k in chiavi] if not trovate else []
    stato = f"indice precalcolato del {indice.get('generato_il', '')}"
    citazioni = " ".join(f"{NORME[k].citazione} {NORME[k].rubrica}" for k in chiavi if k in NORME)
    # La scelta dello strumento aggiunta alla domanda («(strumento: …)») non è il tema.
    tema = re.sub(r"\(\s*strumento\s*:[^)]*\)", " ", tema or "")
    radici = parole_del_tema(tema, escluse=citazioni) if tema.strip() else []
    esito = EsitoGiurisprudenza(stato, archivi=list(indice.get("archivi", [])), errori=[n for n in note if n])
    if not radici:
        esito.pronunce = trovate[:limite]          # senza tema: l'ordine dell'indice, come prima
        return esito
    visti, uniche = set(), []
    for p in trovate:
        chiave = (p.organo, p.numero.lstrip("0"), p.anno)
        if chiave in visti:
            continue
        visti.add(chiave)
        p.pertinenza = _pertinenza(p, radici)
        uniche.append(p)
    # Con un tema di tre o più parole servono almeno due parole in comune: una sola («danni») non dice il tema.
    soglia = 1 if len(radici) <= 2 else 2
    pertinenti = sorted((p for p in uniche if p.pertinenza >= soglia), key=lambda p: (p.pertinenza, p.data), reverse=True)
    from .norme import piano

    esito.tema = " ".join(w for w in re.findall(r"[a-z]+", piano(tema)) if _radice(w) in radici and len(w) >= 4)[:80] or tema[:80]
    # La ricerca completa parte dalla norma che ha dato più candidati (la norma del tema, non la prescrizione).
    principale = max(chiavi, key=lambda k: len(voci.get(k, [])), default="")
    citazione = NORME[principale].citazione if principale in NORME else ""
    esito.ricerca = "/giurisprudenza/?" + urlencode({"q": f"{citazione} {esito.tema}".strip()})
    esito.pronunce = pertinenti[:limite]
    if not esito.pronunce and trovate:
        valutabili = any(p.brano or p.massima for p in uniche)
        esito.stato = ("nessuna pronuncia pertinente al tema fra quelle che citano la norma" if valutabili else
                       "nessuna pronuncia pertinente: pertinenza non valutabile senza il passo che cita la norma")
    return esito


def dal_vivo_per_tema(chiave: str, tema: str, *, limite: int = 6, secondi: float = 8.0,
                      sorgenti: Callable[[], list[tuple[str, Any]]] | None = None, utente: str = "",
                      letture_massime: int = 4) -> EsitoGiurisprudenza | None:
    """Quando l'indice precalcolato non ha pronunce pertinenti: ricerca dal vivo con le parole del tema; il passo è
    quello intorno alla parola più distintiva del tema e l'ordinamento è lo stesso, per pertinenza.

    Tempo massimo complessivo (``secondi``) per ricerca e letture: oltre la scadenza si risponde con ciò che si ha.
    Il passo si prende prima dal brano restituito dalla ricerca; il testo integrale si legge solo se manca, per le
    prime ``letture_massime`` pronunce, ciascuna entro il tempo che resta. ``utente`` va alla ricerca per i posti
    contati per utente (lex/tempo_ricerca.EsecutoreLimitato)."""
    import time

    from .norme import NORME, piano

    scadenza = time.monotonic() + max(0.5, float(secondi))
    norma = NORME.get(chiave)
    escluse = f"{norma.citazione} {norma.rubrica}" if norma else ""
    radici = parole_del_tema(tema, escluse=escluse)
    if not radici:
        return None
    parole = [w for w in re.findall(r"[a-z]+", piano(tema)) if _radice(w) in radici and len(w) >= 4]
    esito = cerca(" ".join(parole), limite=limite * 2, secondi=max(0.5, scadenza - time.monotonic()),
                  sorgenti=sorgenti, grezze=True, utente=utente)
    elenco = dict((sorgenti or archivi)())
    distintiva = (max(parole, key=len) if parole else "")[:6]
    letture = 0
    for p, r in zip(esito.pronunce, esito.righe):
        resta = scadenza - time.monotonic()
        if resta <= 0:
            break                                         # tempo massimo complessivo: si risponde con ciò che si ha
        testo = " ".join(str(r.get(k) or "") for k in ("brano_citazione", "brano_testo", "massima_ufficiale",
                                                         "principio_sintetico", "oggetto"))
        if distintiva not in piano(testo) and letture < letture_massime and p.archivio in elenco:
            letture += 1
            futuro = _ESECUTORE.submit(elenco[p.archivio].get_sentenza, r.get("id"))
            try:
                testo = str((futuro.result(timeout=resta) or {}).get("testo_integrale") or "")
            except _Scaduto:
                futuro.cancel()
                break
            except Exception:  # noqa: BLE001 - il testo che non si legge lascia la pronuncia senza passo
                testo = ""
        t = piano(testo)
        pos = t.find(distintiva) if distintiva else -1
        if pos >= 0:
            inizio = max(0, pos - 450)
            p.brano = " ".join(t[inizio:inizio + 900].split())
        p.pertinenza = _pertinenza(p, radici)
    soglia = 1 if len(radici) <= 2 else 2
    esito.pronunce = sorted((p for p in esito.pronunce if p.pertinenza >= soglia),
                            key=lambda p: (p.pertinenza, p.data), reverse=True)[:limite]
    esito.righe = []
    esito.tema = " ".join(parole)[:80]
    esito.stato = "ricerca dal vivo nell'archivio" if esito.pronunce else (
        "nessuna pronuncia pertinente al tema fra quelle che citano la norma")
    return esito
