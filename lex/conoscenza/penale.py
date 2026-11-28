"""Schede penali: procedibilità, termine di querela, competenza e rito scritti solo con fonte certa.

Regola dell'avvocato (completamento della wiki, lotto penale): nessun calcolo automatico della pena. Si scrive solo ciò
che il testo dice in modo espresso:

- **Procedibilità**: la frase dell'articolo che nomina la querela, la richiesta o la procedibilità d'ufficio («Il delitto è
  punibile a querela della persona offesa», «Si procede tuttavia d'ufficio se…»), letterale.
- **Termine di querela**: la regola generale dell'art. 124 c.p. (tre mesi dalla notizia del fatto, salvo che la legge
  disponga altrimenti) e, se l'articolo ha un termine suo, la sua frase letterale.
- **Competenza e rito**: solo per gli articoli del codice penale che una norma di competenza NOMINA per numero: giudice di
  pace (art. 4 d.lgs. 274/2000), citazione diretta a giudizio (art. 550, comma 2, c.p.p.), tribunale collegiale (art.
  33-bis, comma 1, lett. c, l, o), tribunale monocratico (art. 33-ter, comma 1-bis), corte di assise (art. 5, lett. b e
  d-bis). La voce riporta le parole dell'elenco, con le limitazioni che l'elenco stesso pone.

Per gli articoli non nominati la competenza dipende dalla pena (artt. 5, 6, 33-bis, comma 2, e 550, comma 1, c.p.p.) e non
si scrive: resta lacuna dichiarata. Gli intervalli («da 600-bis a 600-sexies») e i rinvii a un capo intero non si leggono.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

from lex.harness.modello import Punto, Rif

ETICHETTA_PROCEDIBILITA = "Procedibilità nel testo della norma"
ETICHETTA_COMPETENZA = "Competenza nominata dalla legge per questo articolo"

_SUFFISSI = "bis|ter|quater|quinquies|sexies|septies|octies|novies|decies"
_NUMERO = rf"\d{{2,3}}(?:\s?-\s?(?:{_SUFFISSI}))?"


@dataclass(frozen=True)
class Elenco:
    norma: str           # chiave della norma di competenza
    inizio: str          # espressione che precede l'elenco degli articoli del codice penale
    giudice: str         # che cosa dice l'elenco per gli articoli nominati
    sede: str            # citazione leggibile della sede


ELENCHI: tuple[Elenco, ...] = (
    Elenco("dlgs274:4", r"a\) per i delitti consumati o tentati previsti dagli articoli ",
           "competenza del giudice di pace", "art. 4, comma 1, lett. a), d.lgs. 274/2000"),
    Elenco("dlgs274:4", r"b\) per le contravvenzioni previste dagli articoli ",
           "competenza del giudice di pace", "art. 4, comma 1, lett. b), d.lgs. 274/2000"),
    Elenco("cpp:550", r"quando si procede per i reati previsti dagli articoli ",
           "citazione diretta a giudizio, nel procedimento davanti al tribunale in composizione monocratica",
           "art. 550, comma 2, c.p.p."),
    Elenco("cpp:33bis", r"c\) delitti previsti dagli articoli ",
           "tribunale in composizione collegiale", "art. 33-bis, comma 1, lett. c), c.p.p."),
    Elenco("cpp:33bis", r"l\) delitto previsto dall['’ ]\s?articolo ",
           "tribunale in composizione collegiale", "art. 33-bis, comma 1, lett. l), c.p.p."),
    Elenco("cpp:33bis", r"o\) delitto previsto dall['’ ]\s?articolo ",
           "tribunale in composizione collegiale", "art. 33-bis, comma 1, lett. o), c.p.p."),
    Elenco("cpp:33ter", r"i delitti previsti dagli articoli ",
           "tribunale in composizione monocratica", "art. 33-ter, comma 1-bis, c.p.p."),
    Elenco("cpp:5", r"b\) per i delitti consumati previsti dagli articoli ",
           "corte di assise, per il delitto consumato", "art. 5, comma 1, lett. b), c.p.p."),
    Elenco("cpp:5", r"per i delitti consumati o tentati di cui agli articoli ",
           "corte di assise, per il delitto consumato o tentato", "art. 5, comma 1, lett. d-bis), c.p.p."),
)


def _corpo(chiave: str) -> str:
    from lex.harness.norme import testo_norma

    t = testo_norma(chiave)
    if t is None:
        return ""
    piano = " ".join(t.testo.split())
    piano = re.sub(r"\[AVVISO:[^\]]*\]", " ", piano)
    m = re.search(r"-{4,}|AGGIORNAMENTO\s*\(", piano)
    return piano[:m.start()] if m else piano


def _chiave_cp(numero: str) -> str:
    return "cp:" + re.sub(r"\s?-\s?", "", numero.lower())


@lru_cache(maxsize=1)
def competenze_nominate() -> dict[str, tuple[tuple[str, str, str, str], ...]]:
    """chiave dell'articolo del codice penale → ((norma di competenza, ancora letterale, giudice, sede), …)."""
    out: dict[str, list[tuple[str, str, str, str]]] = {}
    for e in ELENCHI:
        corpo = _corpo(e.norma)
        for m in re.finditer(e.inizio + r"(.+?)\s*del codice penale", corpo):
            elenco = m.group(1)
            # Gli intervalli («da 600-bis a 600-sexies puniti con …») non si leggono: restano lacuna.
            elenco_senza = re.sub(rf"\bda {_NUMERO} a {_NUMERO}[^,]*", lambda x: " " * len(x.group(0)), elenco)
            voci = list(re.finditer(rf"(?:(?<=^)|(?<=, )|(?<= e ))({_NUMERO})\b", elenco_senza))
            for i, v in enumerate(voci):
                fine = voci[i + 1].start() if i + 1 < len(voci) else len(elenco)
                grezza = elenco[v.start():fine].rstrip()
                grezza = re.split(r",\s*da\s+\d", grezza)[0]          # l'intervallo che segue non appartiene a questa voce
                grezza = re.sub(r"(?:,|\s+e)$", "", grezza).rstrip(" ,")
                out.setdefault(_chiave_cp(v.group(1)), []).append((e.norma, grezza, e.giudice, e.sede))
    return {k: tuple(v) for k, v in out.items()}


_QUERELA = re.compile(
    r"punibil\w* a querela|punit\w* a querela|perseguibil\w* a querela|procedibil\w* a querela|si procede a querela|"
    r"querela della persona offesa|si procede,? (?:(?:tuttavia|comunque|in ogni caso|altresi['’]?|altresì|sempre|pero['’]?),? )?d['’ ]\s?ufficio|"
    r"termine per la proposizione della querela|la querela (?:e['’]|è) irrevocabile|remissione della querela|"
    r"a richiesta del ministro|punibil\w* a richiesta|su richiesta del ministro", re.I)
_INCRIMINA = re.compile(r"\b(?:e['’]|è|sono|sia|siano) punit[oaie]\b|\bsoggiac\w+ alla pena\b|\bsi applica(?:no)? la (?:pena|reclusione|"
                        r"multa|ammenda)\b|\bla pena (?:e['’]|è) (?:della|dell['’])", re.I)
_PENA = re.compile(r"\breclusione\b|\bmulta\b|\barresto\b|\bammenda\b|\bergastolo\b|\beuro\b|\blire\b|€", re.I)
_TERMINE_PROPRIO = re.compile(r"termine per la proposizione della querela|querela[^.]{0,80}\bentro\b|\bmesi\b[^.]{0,60}querela", re.I)


def frasi_procedibilita(chiave: str) -> list[tuple[str, str, bool]]:
    """(frase letterale dell'articolo, frase leggibile, la frase fissa un termine proprio per la querela)."""
    from .testo_norme import _SEGNI, accenti

    corpo = _corpo(chiave)
    if not corpo or "ARTICOLO ABROGATO" in corpo[:300].upper():
        return []
    out = []
    for grezza in re.split(r"(?<=[a-zàèéìòù'’)\d])\s?\.(?:\s*\)+)?\s*(?:\(\(?\d+\w?\)\)?\s*)*(?=\(*[A-ZÈ])", corpo):
        grezza = grezza.strip()
        grezza = re.sub(r"^Art\.\s*\S+\.?\s*", "", grezza).strip()                              # numero dell'articolo
        grezza = re.sub(r"^\(*[^()]{0,160}\)+\.?\s*(?=\(*[A-ZÈ])", "", grezza).strip()                # rubrica fra parentesi
        if not _QUERELA.search(grezza) or len(grezza) < 25 or re.search(r"ABROGAT|SOPPRESS", grezza):
            continue
        # Una frase che porta anche la pena non si copia (la pena non si riporta, e nei testi con modifiche non
        # consolidate è quella vecchia): resta solo l'inciso sulla querela.
        if _PENA.search(grezza):
            m = re.search(r"a querela della persona offesa", grezza, re.I)
            if not m:
                continue
            out.append((m.group(0), "Il reato è punibile a querela della persona offesa (lo dice la frase che fissa la pena).", False))
            continue
        ancora = re.sub(r"^\(+|\)+$", "", grezza).strip()
        leggibile = accenti(" ".join(_SEGNI.sub(" ", ancora).split())).strip(" ;,")
        leggibile = re.sub(r"\s*\(+\s*\d+\w?\s*\)*\.?\s*$", "", leggibile).strip(" ;,")      # numero di nota in coda
        if leggibile and not leggibile.endswith("."):
            leggibile += "."
        out.append((ancora, leggibile, bool(_TERMINE_PROPRIO.search(leggibile))))
    return out


def punti_penali(chiavi: list[str]) -> tuple[list[tuple[str, Punto, str]], list[str]]:
    """Voci (sezione, punto, etichetta) e lacune dichiarate per gli articoli del codice penale di una scheda."""
    from lex.harness.norme import NORME

    articoli = [k for k in dict.fromkeys(chiavi) if k.startswith("cp:") and k in NORME]
    if not articoli:
        return [], []
    voci: list[tuple[str, Punto, str]] = []
    a_querela: list[str] = []
    con_competenza: list[str] = []
    articoli = [k for k in articoli if "ABROGAT" not in _corpo(k)[:300].upper()]
    termine_proprio: list[str] = []
    for k in articoli:
        cit = NORME[k].citazione
        for ancora, leggibile, termine in frasi_procedibilita(k):
            voci.append(("presupposti", Punto(f"{cit}: {leggibile}", [Rif(k, ancora)]), ETICHETTA_PROCEDIBILITA))
            if termine:
                termine_proprio.append(k)
                voci.append(("termini", Punto(f"{cit}, termine della querela: {leggibile}", [Rif(k, ancora)]), ETICHETTA_PROCEDIBILITA))
            if re.search(r"a querela", leggibile, re.I) and k not in a_querela:
                a_querela.append(k)
        for norma, ancora, giudice, sede in competenze_nominate().get(k, ()):
            limite = re.sub(rf"^{_NUMERO}\s*,?\s*", "", ancora).strip()
            voci.append(("giudice_rito", Punto(
                f"{cit}: {giudice}" + (f" ({limite})" if limite else "") + f". Lo dice {sede}, che nomina l'articolo.",
                [Rif(norma, ancora)]), ETICHETTA_COMPETENZA))
            if k not in con_competenza:
                con_competenza.append(k)
    a_querela = [k for k in a_querela if k not in termine_proprio]      # chi ha un termine suo non segue i tre mesi
    if a_querela:
        nomi = ", ".join(NORME[k].citazione for k in a_querela)
        voci.append(("termini", Punto(
            f"Querela ({nomi}): va proposta entro tre mesi dal giorno della notizia del fatto che costituisce il reato, salvo "
            f"che la legge disponga altrimenti; non si può più proporre dopo la rinuncia espressa o tacita.",
            [Rif("cp:124", "il diritto di querela non puo' essere esercitato, decorsi tre mesi dal giorno della notizia del "
                           "fatto che costituisce il reato"),
             Rif("cp:124", "se vi e' stata rinuncia espressa o tacita")]), "Termine di querela (regola generale)"))
    lacune = []
    # Solo gli articoli che puniscono un fatto hanno un giudice: definizioni, circostanze e regole comuni non contano.
    reati = [k for k in articoli if _INCRIMINA.search(_corpo(k))]
    senza = [NORME[k].citazione for k in reati if k not in con_competenza]
    if senza:
        lacune.append("Sezione incompleta: competenza e rito sono scritti solo per gli articoli che la legge nomina per numero"
                      + (" (" + ", ".join(NORME[k].citazione for k in con_competenza) + ")" if con_competenza else "")
                      + f". Per gli altri {len(senza)} articoli dipendono dalla pena (artt. 5, 6, 33-bis, comma 2, e 550, comma 1, "
                        "c.p.p.) e vanno letti sulla norma: la pena non si calcola in automatico.")
    lacune.append("Procedibilità: sono riportate solo le frasi degli articoli che nominano la querela o la procedibilità "
                  "d'ufficio. Dove l'articolo tace si procede di regola d'ufficio (art. 50 c.p.p.), ma la querela può essere "
                  "prevista da un altro articolo dello stesso titolo: va verificato.")
    return voci, lacune
