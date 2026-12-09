"""Domande di diritto senza fatti: l'articolo si trova dalla rubrica ufficiale e si risponde con il testo vigente.

«Entro quale termine deve costituirsi il convenuto nel rito ordinario?» non è una fattispecie con fatti da
qualificare: la risposta è il testo di una norma. Le rubriche dei quattro codici (c.c., c.p.c., c.p., c.p.p.) e,
dal 09/12/2026, di tutti i codici e testi unici della biblioteca (codice della strada, del consumo, TUB, TUIR, testo
unico immigrazione, codice del processo amministrativo, CCII…) sono lette una volta dall'archivio Normattiva del
software (``scripts/lex_harness_rubriche.py [--biblioteca]`` → ``dati/rubriche_codici.json``); qui si confrontano le
parole della domanda con le rubriche e, se un articolo vince con certezza, se ne legge il testo vigente (istantanea
dell'harness, testi archiviati o archivio dal vivo). Nessuna norma a memoria: se l'articolo non si legge, non si
risponde con quell'articolo.

Soglia di pertinenza: la rubrica deve coprire almeno metà delle parole che dicono l'istituto nella domanda
(``SOGLIA_PERTINENZA``). Una domanda lunga con due parole in comune con una rubrica qualsiasi non riceve articoli
estranei: sotto soglia nessun articolo.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .norme import NORME, Norma, _archivio_dal_vivo, _istantanea, piano

RUBRICHE = Path(__file__).with_name("dati") / "rubriche_codici.json"
TESTI = Path(__file__).with_name("dati") / "testi_codici.json.gz"
_URN = {"cc": "urn:nir:stato:regio.decreto:1942-03-16;262", "cpc": "urn:nir:stato:regio.decreto:1940-10-28;1443",
        "cp": "urn:nir:stato:regio.decreto:1930-10-19;1398",
        "cpp": "urn:nir:presidente.repubblica:decreto:1988-09-22;447"}

_ESTREMI = {"cc": "r.d. 262/1942", "cpc": "r.d. 1443/1940", "cp": "r.d. 1398/1930", "cpp": "d.p.r. 447/1988"}
_SIGLA = {"cc": "c.c.", "cpc": "c.p.c.", "cp": "c.p.", "cpp": "c.p.p."}
CODICI = ("cc", "cpc", "cp", "cpp")
SOGLIA_PERTINENZA = 0.5
# Gli altri codici e testi unici si cercano solo se la domanda nomina l'atto o la sua materia.
_MATERIE_ATTI: tuple[tuple[str, tuple[str, ...]], ...] = (
    (r"\btar\b|consiglio di stato|giustizia amministrativ|processo amministrativ|rito amministrativ|ricorso amministrativ",
     ("cpa", "ricorsi_amministrativi")),
    (r"procedimento amministrativ|accesso agli atti|silenzio|autotutela|preavviso di rigetto|annullamento d ufficio",
     ("procedimento", "trasparenza")),
    (r"tributar|contribuente|accertamento|cartella|imposta|irpef|\biva\b|tuir|agenzia delle entrate|riscossion",
     ("processo_tributario", "contribuente", "adesione", "accertamento", "sanzioni_tributarie", "tuir", "iva",
      "reati_tributari")),
    (r"codice della strada|\bmulta\b|verbale|patente|autovelox|velocita|circolazion|veicol",
     ("cds", "depenalizzazione", "riti")),
    (r"consumator|garanzia legale|difetto di conformita|recesso|contratti a distanza|clausol\w* vessator",
     ("consumo",)),
    (r"privacy|dati personali|garante|interessato|titolare del trattamento", ("privacy",)),
    (r"stranier|permesso di soggiorno|immigrazion|espulsion|protezione internazionale|asilo|cittadinanza",
     ("tui", "procedure_asilo", "qualifiche", "cittadinanza")),
    (r"liquidazione giudiziale|fallim|concordat|sovraindebit|crisi d impresa|insolvenz|esdebitazion",
     ("ccii", "fallimentare", "sovraindebitamento")),
    (r"ediliz|permesso di costruire|abuso edilizio|sanatoria|scia\b|condono", ("tue",)),
    (r"\bbanca|bancari|mutuo|conto corrente|usura|interessi usurari|centrale rischi", ("tub", "usura", "tuf")),
    (r"lavorat|licenziament|datore|dimission|contratto di lavoro|mansion|sicurezza sul lavoro|maternita|naspi",
     ("statuto", "licenziamenti", "tutele_crescenti", "contratti_lavoro", "tusl", "maternita", "naspi")),
    (r"locazion|locator|conduttor|canone|sfratt|inquilin", ("locazioni", "equo_canone")),
    (r"divorzi|unione civile|unioni civili|conviven|adozion", ("divorzio", "unioni_civili", "adozione")),
    (r"appalt|gara pubblica|contratti pubblici|stazione appaltante", ("appalti",)),
    (r"assicura|sinistro|rc auto|risarcimento diretto", ("assicurazioni",)),
    (r"stupefacent|droga|spaccio", ("stupefacenti",)),
    (r"spese di giustizia|contributo unificato|patrocinio a spese dello stato|gratuito patrocinio", ("spese_giustizia",)),
    (r"mediazione|mediator", ("mediazione",)),
    (r"enti locali|consiglio comunale|sindaco|giunta", ("tuel",)),
    (r"responsabilita amministrativa degli enti|modello organizzativo|231", ("enti_231",)),
    (r"responsabilita sanitaria|medico|struttura sanitaria|malpractice", ("responsabilita_sanitaria",)),
    (r"antiriciclaggio", ("antiriciclaggio",)),
    (r"ambient|rifiuti|inquinament|scarichi", ("ambiente",)),
)


@lru_cache(maxsize=1)
def _atti() -> dict[str, dict[str, str]]:
    """Codici e testi unici della biblioteca nelle rubriche (sigla, URN, nome), oltre ai quattro codici."""
    try:
        return dict(json.loads(RUBRICHE.read_text(encoding="utf-8")).get("atti") or {})
    except (OSError, ValueError):
        return {}


def _sigla_citazione(sigla: str) -> str:
    """«D.Lgs. 285/1992» → «d.lgs. 285/1992»: la forma delle citazioni dell'harness."""
    s = _SIGLA.get(sigla)
    if s:
        return s
    breve = str((_atti().get(sigla) or {}).get("sigla") or sigla)
    return re.sub(r"^(D\.Lgs\.|D\.P\.R\.|R\.D\.|L\.|D\.L\.|D\.M\.)", lambda m: m.group(1).lower(), breve)


def _urn(sigla: str) -> str:
    return _URN.get(sigla) or str((_atti().get(sigla) or {}).get("urn") or "")
# Parole della domanda che non identificano l'istituto (forma della domanda, richiesta di citare, tempo).
_VUOTE = set("""entro quale quali quando quanto quanti come cosa deve devono devo puo possono essere fare
termine termini giorni giorno mesi anni norma norme articolo articoli cita citare indica indicami dimmi spiega
rito ordinario ordinaria cognizione processo civile penale codice procedura secondo prevede previsto prevista
nella nello negli della dello degli delle dalla dallo dagli dalle sulla sullo sugli sulle alla allo agli alle
anche oppure ovvero quale qual essere stato stata parte parti caso casi regola regole vigente vigenti oggi""".split())
# Riti speciali del c.p.c.: si scelgono solo se la domanda li nomina (la stessa rubrica torna in più riti).
_RITI_SPECIALI = (
    (r"lavor|previdenz|locazion|comodat|affitt", lambda n: 409 <= n <= 447),
    (r"famigli|separazion|divorzi|minor|figli|coniug", lambda n: 473 <= n <= 474),
    (r"semplificat", lambda n: n == 281),
)


@dataclass(frozen=True)
class Candidato:
    sigla: str
    numero: str
    rubrica: str
    punteggio: int

    @property
    def chiave(self) -> str:
        return f"{self.sigla}:{self.numero}"

    @property
    def citazione(self) -> str:
        return f"art. {leggibile(self.numero)} {_sigla_citazione(self.sigla)}"


def leggibile(numero: str) -> str:
    """«163bis» → «163-bis»; «473bis12» → «473-bis.12»."""
    m = re.fullmatch(r"(\d+)([a-z]*)(\d*)", numero)
    if not m:
        return numero
    return m.group(1) + (f"-{m.group(2)}" if m.group(2) else "") + (f".{m.group(3)}" if m.group(3) else "")


def _radici(testo: str) -> set[str]:
    parole = re.findall(r"[a-z]{4,}", piano(testo))
    return {p[:6] for p in parole if p not in _VUOTE}


@lru_cache(maxsize=1)
def _indice() -> dict[str, dict[str, tuple[str, frozenset[str]]]]:
    try:
        dati = json.loads(RUBRICHE.read_text(encoding="utf-8")).get("rubriche", {})
    except (OSError, ValueError):
        return {}
    return {s: {n: (r, frozenset(_radici(r))) for n, r in voci.items()} for s, voci in dati.items()}


def _codici_della_domanda(t: str) -> tuple[str, ...]:
    """Gli atti in cui cercare: quelli nominati nella domanda, altrimenti quelli della materia, altrimenti i codici."""
    from lex.ricerca_unica.nomi_atti import normalizza, trova_nomi

    disponibili = _indice()
    nominati = tuple(a.chiave for a, _ in trova_nomi(normalizza(t)) if a.chiave in disponibili)
    if nominati:
        return nominati
    if re.search(r"\bc\s*\.?\s*p\s*\.?\s*p\b|procedura penale", t):
        return ("cpp",)
    if re.search(r"\bc\s*\.?\s*p\s*\.?\s*c\b|procedura civile", t):
        return ("cpc",)
    if re.search(r"\bc\s*\.?\s*c\b|codice civile", t):
        return ("cc",)
    if re.search(r"\bc\s*\.?\s*p\b|codice penale", t):
        return ("cp",)
    speciali: list[str] = []
    for segnale, atti in _MATERIE_ATTI:
        if re.search(segnale, t):
            speciali += [a for a in atti if a in disponibili and a not in speciali]
    if re.search(r"\btar\b|consiglio di stato|giustizia amministrativa|rito amministrativo|processo amministrativo|"
                 r"corte di giustizia tributaria|ricorso tributario|rito tributario|accertamento fiscale", t):
        return tuple(speciali)                  # processi speciali: mai gli articoli dei codici ordinari
    if re.search(r"penal|reato|imputat|indagat|querel|pubblico ministero", t):
        return ("cpp", "cp", *speciali)
    if re.search(r"\b(?:rito|udienz|convenut|attor|citazion|comparsa|giudizi|processo|sentenz|appell|ricors|"
                 r"pignorament|precett|esecuzion|notific|costitu\w* in giudizio)", t):
        return ("cpc", "cc", *speciali)
    return (*speciali, "cc", "cpc", "cp", "cpp")


def candidati(domanda: str) -> list[Candidato]:
    """Articoli la cui rubrica contiene tutte le sue parole significative presenti nella domanda (almeno due)."""
    t = piano(domanda)
    radici = _radici(domanda)
    if len(radici) < 2:
        return []
    indice = _indice()
    trovati: list[Candidato] = []
    from lex.ricerca_unica.nomi_atti import normalizza, trova_nomi

    # Le parole del nome dell'atto («codice della strada») non dicono l'istituto: non contano per la pertinenza.
    nome_atto = {w[:6] for a, (i, j) in trova_nomi(normalizza(t)) for w in normalizza(t)[i:j].split()}
    radici_tema = radici - nome_atto or radici
    for posto, sigla in enumerate(_codici_della_domanda(t)):
        for numero, (rubrica, parole) in indice.get(sigla, {}).items():
            comuni = radici_tema & parole
            mancanti = len(parole - comuni)
            # La rubrica deve essere richiamata dalla domanda: «Costituzione del convenuto» sì, «Costituzione
            # dell'attore» no; con tre parole in comune si tollera una parola della rubrica non detta («diritto»).
            # Soglia di pertinenza: la rubrica copre almeno metà delle parole che dicono l'istituto nella domanda.
            if len(comuni) < SOGLIA_PERTINENZA * len(radici_tema):
                continue
            if (len(comuni) >= 2 and not mancanti) or (len(comuni) >= 3 and mancanti <= 1):
                trovati.append(Candidato(sigla, numero, rubrica, len(comuni) * 10 - mancanti * 5 - posto))
    if not trovati:
        return []
    for segnale, nel_rito in _RITI_SPECIALI:
        speciale = [c for c in trovati if c.sigla == "cpc" and nel_rito(_intero(c.numero))]
        if re.search(segnale, t):
            trovati = speciale or trovati
        elif len(speciale) < len(trovati):
            trovati = [c for c in trovati if c not in speciale]
    migliore = max(c.punteggio for c in trovati)
    return sorted((c for c in trovati if c.punteggio == migliore), key=lambda c: (c.sigla, _intero(c.numero), c.numero))


def _intero(numero: str) -> int:
    m = re.match(r"\d+", numero)
    return int(m.group()) if m else 0


@lru_cache(maxsize=1)
def _testi() -> dict:
    import gzip

    try:
        return json.loads(gzip.decompress(TESTI.read_bytes()).decode("utf-8"))
    except (OSError, ValueError):
        return {}


def url_normattiva(sigla: str, numero: str) -> str:
    """URN Normattiva dell'articolo: «473bis12» → «~art473bis.12» (come nell'istantanea dell'harness)."""
    m = re.fullmatch(r"(\d+[a-z]*)(\d*)", numero)
    articolo = (m.group(1) + (f".{m.group(2)}" if m.group(2) else "")) if m else numero
    return f"https://www.normattiva.it/uri-res/N2Ls?{_urn(sigla)}~art{articolo}"


def testo_vigente(c: Candidato) -> dict | None:
    """Testo vigente: istantanea dell'harness, poi testi dei codici letti dall'archivio con le rubriche (stessa
    versione VIGENTE), infine l'archivio Normattiva dal vivo."""
    riga = _istantanea().get(c.chiave) if c.chiave in NORME else None
    if riga and riga.get("testo"):
        return riga
    dati = _testi()
    testo = ((dati.get("testi") or {}).get(c.sigla) or {}).get(c.numero)
    if testo:
        return {"testo": testo, "url": url_normattiva(c.sigla, c.numero), "vigente": True,
                "aggiornamento": str((dati.get("aggiornamento") or {}).get(c.sigla) or "")}
    if c.sigla not in _ESTREMI:
        return None                         # altri atti: solo i testi archiviati con le rubriche
    norma = Norma(c.chiave, f"art. {leggibile(c.numero)} {_ESTREMI[c.sigla]}", c.citazione, c.rubrica)
    return _archivio_dal_vivo(norma)


def disposizione(testo: str) -> str:
    """Il testo dell'articolo senza le note di aggiornamento e i rinvii numerici di Normattiva."""
    corpo = re.split(r"\s-{5,}\s*AGGIORNAMENTO|\s-{5,}", str(testo or ""), maxsplit=1)[0]
    corpo = re.sub(r"\s*\(\(\d+\)\)|\s*\(\d{1,3}\)(?=\s|$)", "", corpo)
    corpo = corpo.replace("((", "").replace("))", "")
    return " ".join(corpo.split())


def _frase_del_termine(testo: str) -> str:
    for frase in re.split(r"(?<=[.;])\s+", testo):
        if re.search(r"\bgiorni\b|\bmesi\b|\banni\b|\bentro\b|\bprima dell", frase):
            return frase.strip()
    return ""


@dataclass
class RispostaRubrica:
    testo: str
    fonti: list[dict[str, str]]
    norme: list[str]


def rispondi_da_rubrica(domanda: str, tipo: str) -> RispostaRubrica | None:
    trovati = candidati(domanda)
    if not trovati or len(trovati) > 3:
        return None
    letti = [(c, r) for c in trovati if (r := testo_vigente(c)) and r.get("testo") and r.get("vigente", True)]
    if not letti:
        return None
    principale, riga = letti[0]
    corpo = disposizione(riga["testo"])
    if not corpo or re.search(r"^art\.\s*[^.]{1,20}\.\s*\(?articolo abrogato\b", piano(corpo)):
        return None
    agg = f", aggiornamento dell'archivio {riga['aggiornamento']}" if riga.get("aggiornamento") else ""
    righe = ["**Cosa ho capito**",
             f"- La rubrica ufficiale più vicina è «{principale.rubrica}». "
             "Per applicare il testo a un caso concreto occorre verificare rito, atti e date.", ""]
    frase = _frase_del_termine(corpo) if tipo == "termine" or re.search(r"\btermin|\bentro\b|quando", piano(domanda)) else ""
    if len(letti) == 1:
        righe += ["**Risposta**", f"- {principale.citazione} ({principale.rubrica}): «{frase or corpo[:600]}»", ""]
    else:
        righe += ["**Risposta**", f"- La rubrica «{principale.rubrica}» compare in più articoli: indica il contratto, "
                  "il rito o l'istituto per scegliere quello giusto. Riporto i riferimenti disponibili.", ""]
    righe += [f"**Testo archiviato di {principale.citazione}** (Normattiva, archivio di IUSENTRA{agg})",
              "", f"> {corpo}", ""]
    for c, r in letti[1:]:
        righe.append(f"- {c.citazione} ({c.rubrica}): «{disposizione(r['testo'])[:400]}»")
    if len(letti) > 1:
        righe.append("")
    if principale.chiave == "cpc:166" and re.search(
        r"d\.\s*lgs\.?\s*(?:10 ottobre 2022, n\.\s*)?149", str(riga["testo"]), re.I,
    ):
        righe.append("_Nota di vigenza: il testo è quello introdotto dal d.lgs. 149/2022, che si applica ai "
                     "procedimenti instaurati dal 28/02/2023; per quelli pendenti a quella data valgono le "
                     "disposizioni anteriori (art. 35 d.lgs. 149/2022)._")
        righe.append("")
    if riga.get("url"):
        righe.append(f"Fonte ufficiale: {riga['url']}")
    fonti = [{"title": f"Normattiva — {c.citazione}", "url": str(r.get("url") or "")} for c, r in letti if r.get("url")]
    return RispostaRubrica("\n".join(righe).strip(), fonti, [c.chiave for c, _ in letti])
