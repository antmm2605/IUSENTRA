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

Per gli articoli non nominati la competenza si legge dalla pena scritta nell'articolo (artt. 4, 5, 6, 33-bis, 33-ter e 550
c.p.p.), solo quando il testo dà una pena unica e chiara per il fatto base; le ipotesi con pena propria sono voci separate.
Il ragionamento è scritto: «pena massima → norma del c.p.p. → giudice; citazione diretta sì/no». Restano lacuna dichiarata:
rinvii, aumenti, più pene nella stessa frase, testi non consolidati, delitti contro la personalità dello Stato o con finalità
di terrorismo, la morte come evento di un delitto doloso (art. 5, lett. c), l'intervallo «da 600-bis a 600-sexies».
I delitti del capo I del titolo II (artt. 314-335) sono del collegiale per l'art. 33-bis, comma 1, lett. b).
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
    r"termine per la proposizione della querela|la querela (?:e['’]|è) (?:comunque )?irrevocabile|remissione della querela|"
    r"a richiesta del ministro|punibil\w* a richiesta|su richiesta del ministro", re.I)
_INCRIMINA = re.compile(r"\b(?:e['’]|è|sono|sia|siano) punit[oaie]\b|\bsoggiac\w+ alla pena\b|\bsi applica(?:no)? la (?:pena|reclusione|"
                        r"multa|ammenda)\b|\bla pena (?:e['’]|è) (?:della|dell['’])", re.I)
_PENA = re.compile(r"\breclusione\b|\bmulta\b|\barresto\b|\bammenda\b|\bergastolo\b|\beuro\b|\blire\b|€", re.I)
_TERMINE_PROPRIO = re.compile(r"termine per la proposizione della querela|querela[^.]{0,80}\bentro\b|\bmesi\b[^.]{0,60}querela", re.I)


# La frase dice che il reato DI QUESTO ARTICOLO è a querela («Il delitto è punibile a querela…», «è punito, a querela…»,
# «Si procede a querela…»). Non lo dicono le frasi che nominano la querela di un altro reato («non si applicano se si tratta
# di delitto punibile a querela»: artt. 361 e 362, omessa denuncia, procedibili d'ufficio) o che elencano «fatti
# perseguibili a querela» di altri articoli (artt. 623-ter, 649-bis).
_QUERELA_DEL_REATO = re.compile(r"(?:delitto|reato|fatto|contravvenzione) (?:e['’]|è) (?:punibile|punito|perseguibile|procedibile) "
                                r"a querela|(?:e['’]|è|sono) punit[oaie],? a querela|\bsi procede a querela|"
                                r"(?:e['’]|è) punibile a querela|(?:delitti|reati) [^.;]{0,120}sono (?:punibili|perseguibili) a querela",
                                re.I)
_QUERELA_DI_ALTRI = re.compile(r"non si applica|se si tratta di (?:un )?(?:delitto|reato)|non sono necessari|"
                               r"per i fatti perseguibili a querela|occorre,? oltre", re.I)


def frasi_procedibilita(chiave: str) -> list[tuple[str, str, bool]]:
    """(frase letterale dell'articolo, frase leggibile, la frase fissa un termine proprio per la querela)."""
    from .testo_norme import _SEGNI, accenti

    corpo = _corpo(chiave)
    if not corpo or "ARTICOLO ABROGATO" in corpo[:300].upper():
        return []
    out = []
    for grezza in re.split(r"(?<=[a-zàèéìòù'’)\d])\s?\.(?:\s*\)+)?\s*(?:\(\(?\d+[A-Za-z]?\)\)?\s*)*(?=\(*[A-ZÈ])", corpo):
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
        leggibile = accenti(" ".join(_SEGNI.sub(" ", grezza).split())).strip(" ;,")
        leggibile = re.sub(r"\s*\(+\s*\d+\w?\s*\)*\.?\s*$", "", leggibile).strip(" ;,")      # numero di nota in coda
        leggibile = re.sub(r"(?<=[.;:])\s+\d{1,4}\.?$", "", leggibile).strip(" ;,")           # «… 322-bis. 352.»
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
    from .correzioni import illegittimo_per_intero

    # Articoli abrogati o dichiarati illegittimi per intero (anche per somma di più sentenze): niente procedibilità,
    # querela o giudice, perché il reato non c'è più.
    articoli = [k for k in articoli if "ABROGAT" not in _corpo(k)[:300].upper() and not illegittimo_per_intero(k)]
    termine_proprio: list[str] = []
    for k in articoli:
        cit = NORME[k].citazione
        for ancora, leggibile, termine in frasi_procedibilita(k):
            voci.append(("presupposti", Punto(f"{cit}: {leggibile}", [Rif(k, ancora)]), ETICHETTA_PROCEDIBILITA))
            if termine:
                termine_proprio.append(k)
                voci.append(("termini", Punto(f"{cit}, termine della querela: {leggibile}", [Rif(k, ancora)]), ETICHETTA_PROCEDIBILITA))
            if _QUERELA_DEL_REATO.search(leggibile) and not _QUERELA_DI_ALTRI.search(leggibile) and k not in a_querela:
                a_querela.append(k)
        for norma, ancora, giudice, sede in competenze_nominate().get(k, ()):
            limite = re.sub(rf"^{_NUMERO}\s*,?\s*", "", ancora).strip()
            voci.append(("giudice_rito", Punto(
                f"{cit}: {giudice}" + (f" ({limite})" if limite else "") + f". Lo dice {sede}, che nomina l'articolo.",
                [Rif(norma, ancora)]), ETICHETTA_COMPETENZA))
            if k not in con_competenza:
                con_competenza.append(k)
    a_querela = [k for k in a_querela if k not in termine_proprio]      # chi ha un termine suo non segue i tre mesi
    # Solo i reati dei libri II e III: le regole del libro I (artt. 8, 9, 10, 58-bis, 127, 152, 158) non hanno un termine di
    # querela; gli elenchi di casi (artt. 623-ter, 649-bis) sono già fuori perché parlano dei «fatti perseguibili» di altri.
    a_querela = [k for k in a_querela if (n := _numero_cp(k)) is not None and n[0] >= 241]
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
    # La competenza riguarda i reati dei libri II e III (dall'art. 241): le regole del libro I non hanno un giudice proprio.
    reati = [k for k in reati if (n := _numero_cp(k)) is None or n[0] >= 241]
    # Articoli non nominati: la competenza si legge dalla pena scritta nell'articolo (artt. 4, 5, 6, 33-bis, 33-ter e 550
    # c.p.p.), solo se la cornice è chiara. Nessun calcolo della pena concreta.
    dalla_pena: list[str] = []
    senza: list[tuple[str, str]] = []
    parziali: list[tuple[str, str]] = []
    for k in reati:
        if k in con_competenza:
            continue
        voci_k, motivo = competenza_dalla_pena(k)
        for punto, etichetta in voci_k:
            voci.append(("giudice_rito", punto, etichetta))
        if voci_k:
            dalla_pena.append(k)
            if motivo:
                parziali.append((NORME[k].citazione, motivo))
        else:
            senza.append((NORME[k].citazione, motivo))
    if dalla_pena:
        voci.append(("giudice_rito", Punto(
            "Competenza dalla pena: conta la pena stabilita dalla legge per il reato, consumato o tentato; non si tiene conto "
            "della continuazione, della recidiva e delle circostanze, salvo le aggravanti con pena di specie diversa e quelle "
            "a effetto speciale. Se ne è contestata una (anche prevista da un altro articolo), giudice e rito vanno riletti "
            "su quella pena. Per il delitto tentato la pena è quella del delitto diminuita da un terzo a due terzi (art. 56 "
            "c.p.) e giudice e rito si leggono su di essa, salvo che la norma di attribuzione comprenda espressamente il "
            "tentativo (art. 33-bis, comma 2, c.p.p.: «anche nell'ipotesi del tentativo»).",
            [_ART4, Rif("cpp:4", "fatta eccezione delle circostanze aggravanti per le quali la legge stabilisce una pena di "
                                 "specie diversa da quella ordinaria del reato e di quelle ad effetto speciale"),
             Rif("cp:56", "negli altri casi, con la pena stabilita per il delitto, diminuita da un terzo a due terzi"),
             Rif("cpp:33bis", "anche nell'ipotesi del tentativo")]),
            "Regola per leggere la competenza dalla pena (art. 4 c.p.p.)"))
    def _raggruppa(coppie: list[tuple[str, str]]) -> str:
        gruppi: dict[str, list[str]] = {}
        for c, m in coppie:
            gruppi.setdefault(m, []).append(c)
        return "; ".join(f"{', '.join(cc)}: {m}" for m, cc in gruppi.items())

    if senza:
        lacune.append("Sezione incompleta: competenza e rito non sono scritti per questi articoli. " + _raggruppa(senza)
                      + ". Vanno letti sulla norma: la pena non si calcola in automatico.")
    if parziali:
        lacune.append("Competenza dalla pena scritta solo in parte. " + _raggruppa(parziali) + ".")
    ammoniti = [NORME[k].citazione for k in ("cp:612bis", "cp:612ter") if k in articoli]
    if ammoniti:
        # Legge speciale sulla procedibilità (quarta revisione): l'ammonimento del questore rende il reato procedibile
        # d'ufficio, anche verso una persona offesa diversa.
        voci.append(("presupposti", Punto(
            f"{', '.join(ammoniti)}: si procede d'ufficio quando il fatto è commesso da un soggetto già ammonito dal questore, "
            "anche se la persona offesa è diversa da quella per la cui tutela è stato adottato l'ammonimento (art. 8, comma 4, "
            "d.l. 11/2009). Fino a quando non è proposta querela, la persona offesa può chiedere al questore l'ammonimento.",
            [Rif("dl11_2009:8", "Si procede d'ufficio per i delitti previsti dagli articoli 612-bis e 612-ter quando il fatto "
                                "e' commesso da soggetto ammonito ai sensi del presente articolo"),
             Rif("dl11_2009:8", "Fino a quando non e' proposta querela per")]), ETICHETTA_PROCEDIBILITA))
    lacune.append("Procedibilità: sono riportate solo le frasi degli articoli che nominano la querela o la procedibilità "
                  "d'ufficio. Dove l'articolo tace si procede di regola d'ufficio (art. 50 c.p.p.), ma la querela può essere "
                  "prevista da un altro articolo dello stesso titolo: va verificato.")
    return voci, lacune


# --------------------------------------------------------------------------------------------- cornice edittale
# Competenza che dipende dalla pena (artt. 4, 5, 6, 33-bis, 33-ter e 550 c.p.p.). Non si calcola nessuna pena: si LEGGE la
# cornice scritta nell'articolo, e solo quando la frase è una di queste forme chiuse:
#   «… è punito con la reclusione da A a B anni [e/o con la multa …]», «… fino a B anni», «… con la multa …»,
#   «… con l'arresto … [e/o con l'ammenda …]», «… con l'ammenda …», «… con l'ergastolo», «La pena è della reclusione da A a B …».
# Rinvii ad altre pene, minimi senza massimo («non inferiore a»), aumenti oltre la regola ordinaria, elenchi per lettere,
# testi non consolidati: nessuna lettura, la lacuna resta dichiarata.
ETICHETTA_CORNICE = "Competenza dalla pena scritta nell'articolo"
_UNITA = {"uno": 1, "un": 1, "una": 1, "due": 2, "tre": 3, "quattro": 4, "cinque": 5, "sei": 6, "sette": 7, "otto": 8, "nove": 9,
          "dieci": 10, "undici": 11, "dodici": 12, "tredici": 13, "quattordici": 14, "quindici": 15, "sedici": 16,
          "diciassette": 17, "diciotto": 18, "diciannove": 19, "venti": 20, "ventuno": 21, "ventidue": 22, "ventitre": 23,
          "ventiquattro": 24, "venticinque": 25, "ventisei": 26, "ventisette": 27, "ventotto": 28, "ventinove": 29, "trenta": 30}
_N = r"(?:\d{1,2}|" + "|".join(sorted(_UNITA, key=len, reverse=True)) + r")"
_T = r"(?:anni|anno|mesi|mese|giorni)"
_DURATA = (rf"(?:da (?P<a>{_N})(?: (?P<ua>{_T}))? ad? (?P<b>{_N}) (?P<ub>{_T})|fino ad? (?P<f>{_N}) (?P<uf>{_T}))")
_PECUNIARIA = r"(?:[^.;:]{0,120})"
_PENA_BASE = re.compile(
    rf"(?:e['’]|è|sono) punit[oaie](?:,[^,]{{0,140}},)? con (?:"
    rf"(?P<erg>l['’]\s?ergastolo)"
    rf"|la reclusione {_DURATA}(?: (?P<cong>e|o) (?:con |della |)(?:la )?multa{_PECUNIARIA})?"
    rf"|(?P<multa>la multa){_PECUNIARIA}"
    rf"|l['’]\s?arresto (?:da {_N}(?: {_T})? ad? {_N} {_T}|fino ad? {_N} {_T})(?: (?:e|o) (?:con )?l['’]\s?ammenda{_PECUNIARIA})?(?P<arr>)"
    rf"|(?P<amm>l['’]\s?ammenda){_PECUNIARIA}"
    rf")\s*$", re.I)
_PENA_PROPRIA = re.compile(rf"^(?:La pena|Si applica la pena) (?:e['’]|è )?\s?della reclusione {_DURATA}(?: e (?:della |)(?:multa){_PECUNIARIA})?"
                           rf"(?P<cond>[,:]? ?(?:se|quando|qualora|nei casi|ove)\b.*)?$", re.I)
# «Se il fatto è commesso …, la pena è della reclusione da A a B anni [e della multa …]»: ipotesi con pena propria con la
# condizione in testa. Niente elenchi («: 1° …»), niente seconde pene nella stessa frase.
_PENA_PROPRIA_SE = re.compile(rf"^(?:Se|Quando|Qualora|Nei casi|Nel caso)\b[^:;]{{5,300}}?,? la pena (?:e['’]|è) della reclusione {_DURATA}"
                              rf"(?: e (?:della )?multa[^.;:]{{0,120}})?$", re.I)
_DUBBIO = re.compile(r"non inferiore|pen[ae] (?:stabilit|previst)[ae] (?:dall|nell|per)|stabilit[ae] dall['’ ]\s?articolo|"
                     r"aumentat[ae] (?:fino |da |della |di |dalla |del )|raddoppiat|triplicat|diminuit[ae] (?:fino|da|della|di)|"
                     r"si applicano le pene|le pene (?:stabilit|previst)|soggiace alle pene|rispettivamente", re.I)


def _anni(numero: str, unita: str) -> float:
    n = int(numero) if numero.isdigit() else _UNITA[numero.lower()]
    u = (unita or "anni").lower()
    return n if u.startswith("ann") else n / 12 if u.startswith("mes") else n / 365


def _massimo(m: re.Match) -> float | None:
    d = m.groupdict()
    if d.get("b"):
        return _anni(d["b"], d["ub"])
    if d.get("f"):
        return _anni(d["f"], d["uf"])
    return None


def _durata_detta(m: re.Match) -> str:
    d = m.groupdict()
    return (f"{d['b']} {d['ub']}" if d.get("b") else f"{d['f']} {d['uf']}").lower()


def _frasi(corpo: str) -> list[str]:
    out = []
    for f in re.split(r"(?<=[a-zàèéìòù'’)\d])\s?\.(?:\s*\)+)?\s*(?:\(\(?\d+[A-Za-z]?\)\)?\s*)*(?=\(*[A-ZÈ])", corpo):
        f = re.sub(r"^Art\.\s*\S+\.?\s*", "", f.strip())
        f = re.sub(r"^\(*[^()]{0,160}\)+\.?\s*(?=\(*[A-ZÈ])", "", f).strip()
        f = re.sub(r"\(\(|\)\)", "", f)                                  # segni di modifica
        f = re.sub(r"\s*\(\s*\d+\w?\s*\)", "", f).strip(" .")              # numeri di nota
        if f:
            out.append(" ".join(f.split()))
    return out


@dataclass(frozen=True)
class Cornice:
    ipotesi: str          # «fatto base» o «ipotesi con pena propria»
    ancora: str           # frase letterale dell'articolo che fissa la pena
    specie: str           # ergastolo | reclusione | multa | arresto | ammenda
    massimo: float | None  # anni di reclusione nel massimo
    detta: str            # la durata massima come è scritta («tre anni»)
    frase: str = ""       # frase intera dell'articolo (serve a riconoscere la morte come evento)


def cornici(chiave: str) -> tuple[list[Cornice], bool]:
    """(cornici lette con certezza, c'è almeno un'ipotesi dell'articolo la cui pena NON si legge con certezza)."""
    from .correzioni import testo_non_aggiornato

    corpo = _corpo(chiave)
    if not corpo or testo_non_aggiornato(chiave) or re.search(r"\b[a-z]\)\s+con (?:la|l['’])", corpo):
        return [], True      # testo dubbio, o pene per lettere a), b), c): non si legge
    trovate: list[Cornice] = []
    dubbio = False
    for f in _frasi(corpo):
        incrimina = re.search(r"(?:e['’]|è|sono) punit[oaie]\b", f, re.I)
        propria = _PENA_PROPRIA.search(f) or _PENA_PROPRIA_SE.search(f)
        if not incrimina and not propria:
            # Una frase che nomina una pena e non è letta («Se il fatto è commesso …, la pena è …») lascia un dubbio. Non
            # lo lascia l'aumento o la diminuzione senza misura («La pena è aumentata se …»): è la circostanza comune
            # (art. 64 c.p., fino a un terzo), che per l'art. 4 c.p.p. non conta.
            comune = re.match(r"(?:La pena|Le pene) (?:e['’]|è|sono) (?:aumentat|diminuit)[ae](?: se| quando| qualora| nei casi| per| ove|$)", f, re.I)
            if (_PENA.search(f) or _DUBBIO.search(f) or re.search(r"\bpen[ae]\b", f, re.I)) and not (comune and not _DUBBIO.search(f)):
                dubbio = True
            continue
        m = _PENA_BASE.search(f) if incrimina and not _DUBBIO.search(f) else None
        if not trovate and not m:
            # La prima frase che fissa una pena è il fatto base: se non si legge (o è un'ipotesi senza il fatto base
            # davanti), nessuna frase successiva può prenderne il posto.
            return [], True
        if _DUBBIO.search(f):
            dubbio = True
            continue
        if m:
            specie = ("ergastolo" if m.group("erg") else "multa" if m.group("multa") else "ammenda" if m.group("amm") else
                      "arresto" if m.group("arr") is not None and "arresto" in m.group(0).lower() else "reclusione")
            massimo = _massimo(m) if specie == "reclusione" else None
            trovate.append(Cornice("fatto base" if not any(c.ipotesi == "fatto base" for c in trovate) else
                                   "altra ipotesi dell'articolo con pena propria", m.group(0).strip(), specie, massimo,
                                   _durata_detta(m) if specie == "reclusione" else "", f))
        elif propria:
            ancora = re.split(r"\.\s", propria.group(0).strip())[0].strip(" .")
            # Due pene nella stessa frase («… da uno a sei anni se …, ed è da tre a otto anni se …»): non si legge.
            if len(re.findall(rf"\bda {_N}(?: {_T})? ad? {_N} {_T}", ancora, re.I)) > 1:
                dubbio = True
                continue
            trovate.append(Cornice("ipotesi con pena propria (aggravata o diversa)", ancora, "reclusione",
                                   _massimo(propria), _durata_detta(propria), f))
        else:
            dubbio = True
    if not any(c.ipotesi == "fatto base" for c in trovate):
        return [], True
    return trovate, dubbio


_MORTE = re.compile(r"\bmorte\b(?<!pena di morte)", re.I)
_COLPOSO = re.compile(r"\bper colpa\b|\bcolpos", re.I)
# Capo I del titolo II del libro II (artt. 314-335): tribunale collegiale per l'art. 33-bis, comma 1, lett. b), c.p.p.,
# esclusi gli artt. 329, 331 primo comma, 332, 334 e 335.
_ESCLUSI_33BIS_B = {"cp:329", "cp:332", "cp:334", "cp:335"}
# Delitti che l'art. 5, lett. a), c.p.p. esclude dalla corte di assise «comunque aggravati».
_ESCLUSI_ART5_A = {"cp:628", "cp:629", "cp:416bis"}


def _numero_cp(chiave: str) -> tuple[int, str] | None:
    m = re.fullmatch(rf"cp:(\d{{1,3}})({_SUFFISSI})?(\d*)", chiave)
    return (int(m.group(1)), (m.group(2) or "") + (m.group(3) or "")) if m else None


def _taglia_pecuniaria(ancora: str) -> str:
    """La frase della pena fino alla pena detentiva: gli importi in lire del testo non servono alla competenza."""
    return re.split(r"\s+(?:e|o) (?:con )?(?:la |della )?multa\b", ancora, maxsplit=1)[0].strip(" ,")


_CONDIZIONE = re.compile(r"\s((?:se|quando|qualora|nei casi|ove)\b.*)$", re.I)
_CONDIZIONE_IN_TESTA = re.compile(r"^(?:Se|Quando|Qualora|Nei casi|Nel caso)\b", re.I)


def _condizione(c: Cornice) -> str:
    """La condizione dell'ipotesi con pena propria («se il fatto è commesso …»), parole dell'articolo."""
    if _CONDIZIONE_IN_TESTA.match(c.ancora):
        return ""                      # la condizione apre la frase ed è già nelle parole riportate
    m = _CONDIZIONE.search(c.ancora) if c.ipotesi.startswith("ipotesi con pena propria") else None
    return m.group(1).strip(" ,") if m else ""


def _rif_pena(chiave: str, c: Cornice) -> list[Rif]:
    rif = [Rif(chiave, _taglia_pecuniaria(c.ancora) if c.specie == "reclusione" else c.ancora)]
    cond = _condizione(c)
    if cond and cond not in rif[0].ancora:
        rif.append(Rif(chiave, cond))
    return rif


def _frase_detta(c: Cornice) -> str:
    """La frase della pena come si legge nella voce: senza gli importi in lire, con la condizione dell'ipotesi."""
    if c.specie != "reclusione":
        return c.ancora
    detta = _taglia_pecuniaria(c.ancora)
    if detta != c.ancora:
        detta += " …, o con la multa" if re.search(r"\so (?:con )?(?:la )?multa", c.ancora) else " …, e con la multa"
        cond = _condizione(c)
        if cond and cond not in detta:
            detta += f" …, {cond}"
    return detta


_ART4 = Rif("cpp:4", "Per determinare la competenza si ha riguardo alla pena stabilita dalla legge per ciascun reato")
_ART6 = Rif("cpp:6", "Il tribunale e' competente per i reati che non appartengono alla competenza della corte di assise")
_MONO = Rif("cpp:33ter", "in tutti i casi non previsti dall'articolo 33-bis")


def giudice_dalla_cornice(c: Cornice) -> tuple[str, list[Rif]] | None:
    """Il ragionamento scritto: pena massima → norma del c.p.p. → giudice e rito. ``None`` se la cornice non basta."""
    if c.specie == "ergastolo":
        return ("pena: ergastolo → art. 5, comma 1, lett. a), c.p.p. → corte di assise; citazione diretta: no. Per il "
                "delitto tentato la pena è la reclusione non inferiore a dodici anni (art. 56 c.p.) e la competenza resta "
                "della corte di assise, tranne il tentato omicidio, che la stessa lett. a) esclude",
                [Rif("cpp:5", "per i delitti per i quali la legge stabilisce la pena dell'ergastolo"), _ART4,
                 Rif("cp:56", "con la reclusione non inferiore a dodici anni, se la pena stabilita e' l'ergastolo"),
                 Rif("cpp:5", "esclusi i delitti, comunque aggravati, di tentato omicidio")])
    if c.specie in ("arresto", "ammenda"):
        return ("pena: arresto o ammenda, quindi contravvenzione → artt. 6, 33-ter, comma 2, e 550, comma 1, c.p.p. → "
                "tribunale in composizione monocratica; citazione diretta: sì",
                [Rif("cpp:550", "quando si tratta di contravvenzioni"), _MONO, _ART6])
    if c.specie == "multa":
        return ("pena: sola multa → artt. 6, 33-ter, comma 2, e 550, comma 1, c.p.p. → tribunale in composizione "
                "monocratica; citazione diretta: sì",
                [Rif("cpp:550", "o con la multa, sola o congiunta alla predetta pena detentiva"), _MONO, _ART6, _ART4])
    if c.massimo is None:
        return None
    pena = f"pena massima: reclusione fino a {c.detta}"
    if c.massimo >= 24:
        return (f"{pena}, non inferiore nel massimo a ventiquattro anni → art. 5, comma 1, lett. a), c.p.p. → corte di "
                "assise; citazione diretta: no",
                [Rif("cpp:5", "reclusione non inferiore nel massimo a ventiquattro anni"), _ART4])
    if c.massimo > 10:
        return (f"{pena}, superiore nel massimo a dieci anni → artt. 6 e 33-bis, comma 2, c.p.p. → tribunale in "
                "composizione collegiale; citazione diretta: no (oltre quattro anni nel massimo, art. 550, comma 1)",
                [Rif("cpp:33bis", "i delitti puniti con la pena della reclusione superiore nel massimo a dieci anni"),
                 Rif("cpp:550", "delitti puniti con la pena della reclusione non superiore nel massimo a quattro anni"),
                 _ART6, _ART4])
    if c.massimo > 4:
        return (f"{pena}, superiore a quattro anni e non a dieci → artt. 6 e 33-ter, comma 2, c.p.p. → tribunale in "
                "composizione monocratica; citazione diretta: no (art. 550, comma 1, solo fino a quattro anni nel "
                "massimo): si procede con udienza preliminare",
                [_MONO, Rif("cpp:550", "delitti puniti con la pena della reclusione non superiore nel massimo a quattro anni"),
                 _ART6, _ART4])
    return (f"{pena}, non superiore nel massimo a quattro anni → artt. 6, 33-ter, comma 2, e 550, comma 1, c.p.p. → "
            "tribunale in composizione monocratica; citazione diretta: sì",
            [Rif("cpp:550", "delitti puniti con la pena della reclusione non superiore nel massimo a quattro anni"), _MONO,
             _ART6, _ART4])


def competenza_dalla_pena(chiave: str) -> tuple[list[tuple[Punto, str]], str]:
    """Voci (punto, etichetta) della competenza letta dalla pena scritta nell'articolo e, se resta un dubbio, il motivo
    della lacuna (stringa vuota se tutte le ipotesi dell'articolo sono lette)."""
    from lex.harness.controllo import _verifica_punto
    from lex.harness.norme import NORME

    cit = NORME[chiave].citazione
    num = _numero_cp(chiave)
    corpo = _corpo(chiave)
    if num and 241 <= num[0] <= 313:
        return [], ("delitto contro la personalità dello Stato: contano anche l'art. 5, comma 1, lett. d), e l'art. "
                    "33-bis, comma 1, lett. a), c.p.p. (rinvio all'art. 407), da leggere sulla norma")
    if re.search(r"finalit[aà]['’]? di terrorismo", corpo, re.I):
        return [], "finalità di terrorismo: contano l'art. 5, comma 1, lett. d-bis), e l'art. 33-bis, comma 1, lett. a), c.p.p."
    if num and 314 <= num[0] <= 335 and chiave not in _ESCLUSI_33BIS_B:
        if chiave == "cp:331":
            return [], ("l'art. 33-bis, comma 1, lett. b), c.p.p. esclude dal collegiale solo il primo comma dell'art. 331: "
                        "il giudice va letto comma per comma")
        return [(Punto(
            f"{cit}: delitto del capo I del titolo II del libro II del codice penale (delitti dei pubblici ufficiali contro "
            "la pubblica amministrazione) → art. 33-bis, comma 1, lett. b), c.p.p. → tribunale in composizione collegiale, "
            "qualunque sia la pena; citazione diretta: no (è del solo procedimento monocratico, art. 550 c.p.p.).",
            [Rif("cpp:33bis", "delitti previsti dal capo I dei titolo II del libro II del codice penale")]),
            "Competenza del capo del codice (art. 33-bis, lett. b, c.p.p.)")], ""
    if num and chiave in {"cp:600bis", "cp:600ter", "cp:600quater", "cp:600quinquies", "cp:600sexies"} | {
            f"cp:600quater{x}" for x in ("1",)}:
        return [], ("l'art. 33-bis, comma 1, lett. c), c.p.p. attribuisce al collegiale i delitti da 600-bis a 600-sexies "
                    "puniti con reclusione non inferiore nel massimo a cinque anni: va letto ipotesi per ipotesi")
    from .correzioni import illegittimo_per_intero, pronunce_costituzionali

    if illegittimo_per_intero(chiave):
        return [], f"articolo dichiarato illegittimo per intero ({illegittimo_per_intero(chiave)})"
    sulla_pena = [e for e, d, _i in pronunce_costituzionali(chiave)
                  if re.search(r"\bpena\b|reclusione|multa|arresto|ammenda|punit|minimo|massimo", d, re.I)]
    if sulla_pena:
        return [], f"la Corte costituzionale è intervenuta sulla pena ({', '.join(sulla_pena)}): va letta la pena risultante"
    cs, dubbio = cornici(chiave)
    if not cs:
        return [], "la pena non si legge con certezza dal testo: rinvii, aumenti, più pene o testo non consolidato"
    base = cs[0]
    if _MORTE.search(base.frase) and not _COLPOSO.search(base.frase):
        return [], ("la morte è evento del fatto: per i delitti dolosi conta l'art. 5, comma 1, lett. c), c.p.p. (corte di "
                    "assise), da leggere sulla norma")
    if base.massimo is not None and base.massimo >= 24 and chiave in _ESCLUSI_ART5_A:
        return [], "delitto che l'art. 5, comma 1, lett. a), c.p.p. esclude dalla corte di assise «comunque aggravato»"
    voci: list[tuple[Punto, str]] = []
    motivi: list[str] = []
    # Ipotesi con la morte come conseguenza di un delitto doloso (anche se la frase non è stata letta per altri motivi,
    # come le due pene dell'art. 591, terzo comma): corte di assise per l'art. 5, comma 1, lett. c), c.p.p.
    # Conta il delitto dell'articolo: se il fatto base è colposo (artt. 589, 589-bis) la lett. c) non vale per nessuna
    # delle sue ipotesi, anche se la frase dell'ipotesi non ripete «per colpa».
    if not _COLPOSO.search(base.frase) and any(
            _MORTE.search(f) and not _COLPOSO.search(f) and (_PENA.search(f) or re.search(r"\bpena\b", f, re.I))
            for f in _frasi(corpo) if f != base.frase):
        motivi.append("l'ipotesi in cui dal fatto deriva la morte è della corte di assise per l'art. 5, comma 1, lett. c), "
                      "c.p.p. (delitto doloso da cui è derivata la morte): la sua pena non è riportata")
    for c in cs:
        if c is not base and _MORTE.search(c.frase) and not _COLPOSO.search(c.frase):
            continue
        g = giudice_dalla_cornice(c)
        if g is None:
            dubbio = True
            continue
        ragionamento, rif = g
        detta = _frase_detta(c)
        if c is base:
            testa = f"{cit}, fatto base («{detta}»)"
        elif c.ipotesi.startswith("altra ipotesi"):
            inizio = " ".join(c.frase.split()[:14])
            testa = f"{cit}, {c.ipotesi}, nella frase che comincia «{inizio} …» («{detta}»)"
        else:
            testa = f"{cit}, {c.ipotesi} («{detta}»)"
        avviso = (" L'importo è stampato in lire: quello vigente in euro risulta dalle leggi di conversione e di adeguamento "
                  "delle pene pecuniarie e va letto sul testo, non è riportato qui." if re.search(r"\blire\b", detta, re.I) else "")
        punto = Punto(f"{testa}: {ragionamento}.{avviso}", _rif_pena(chiave, c) + rif)
        _verifica_punto(punto)
        if not punto.verificato:          # la frase della pena porta segni di modifica o note: non si ancora, non si scrive
            motivi.append(f"la frase della pena «{c.ancora}» non si ancora al testo vigente (segni di modifica o note)")
            continue
        voci.append((punto, ETICHETTA_CORNICE))
    if dubbio:
        motivi.append("altre ipotesi dell'articolo (aumenti, rinvii o pene in più frasi) non sono lette")
    return voci, "; ".join(motivi)
