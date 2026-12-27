"""Regole per materia descritte come schede: riconoscimento, schema della risposta, norme vigenti, termini.

Una scheda dichiara da avvocato: quando si applica (segnali del testo), che cosa si conclude e perché (punti con la
norma e l'«ancora» letterale del testo vigente), giudice, procedibilità, rito, termini (calcolati dal motore dei termini
se il testo indica la data di partenza), cosa fare, dati da chiedere, avvertenze. Il motore trasforma la scheda nella
coppia (riconosci, analizza) dell'elenco ``REGOLE``: il controllo delle ancore e la composizione restano quelli
dell'harness (``controllo.py``, ``composizione.py``).
"""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache

from ..comprensione import Comprensione
from ..fatti import Fatti
from ..modello import Analisi, Punto, Rif
from ..norme import piano
from ..termini import data_breve, termine_anni, termine_giorni, termine_mesi


# Ripetizione limitata e solo dall'inizio di un numero: niente backtracking quadratico su lunghe file di cifre e punti.
_IMPORTO = re.compile(r"(?:\b(?:euro|eur)\s*|€\s*)\d[\d.,]{0,20}|(?<![\d.,])\b\d[\d.,]{0,20}\s*(?:euro|eur\b|€|mila\b)")


@lru_cache(maxsize=None)
def _segnale(segnale: str, da_inizio_parola: bool) -> re.Pattern[str]:
    """Il segnale già compilato: le schede sono centinaia e la memoria di ``re`` (512 voci) le ricompilava a ogni domanda.

    Nelle domande generali il segnale comincia sempre all'inizio di una parola: «vas» (i vasi sulle scale) scattava dentro
    «evasione fiscale», «oppo» dentro «troppo», «ente» dentro «patente» (26/12/2026).
    """
    return re.compile(rf"\b(?:{segnale})" if da_inizio_parola else segnale)


@lru_cache(maxsize=32)
def segnali_del_testo(testo: str) -> str:
    """Testo su cui si cercano i segnali delle schede: calcolato una volta per richiesta, non per ogni scheda."""
    return senza_importi(piano(testo))


def senza_importi(t: str) -> str:
    """Il testo con gli importi resi neutri: «650 euro» non è l'art. 650 c.p.c. nei segnali delle schede."""
    return _IMPORTO.sub(" [importo] ", t)


@dataclass(frozen=True)
class Scadenza:
    """Termine calcolato dalla data scritta dopo l'evento («notificato il 04/12/2026»)."""
    descrizione: str            # «ricorso entro» …
    quantita: int
    unita: str                  # «giorni» | «mesi» | «anni»
    evento: str                 # espressione dell'evento nel testo (senza accenti)
    rif: tuple[Rif, ...]
    sospensione_feriale: bool = True
    sostanziale: bool = False
    modello: str = ""           # modello del motore dei termini (pct/termini_processuali.py), se esiste


@dataclass
class Bozza:
    titolo: str
    oggetto: str
    diritto: list[str]
    conclusioni: str
    documenti: str
    norme_struttura: str


@dataclass
class Scheda:
    regola: str
    materia: str
    nome: str
    segnali: tuple[str, ...]                    # tutte devono comparire
    alcuni: tuple[str, ...] = ()                # almeno una (se indicate)
    esclusi: tuple[str, ...] = ()               # nessuna deve comparire
    punteggio: int = 6
    tipi: frozenset[str] = frozenset({"parere", "redazione", "termine", "calcolo"})
    rimedio: str = ""
    giudice: str = ""
    modello: str = ""
    capito: str = ""
    conclusione: list[Punto] = field(default_factory=list)
    inquadramento: list[Punto] = field(default_factory=list)
    competenza: list[Punto] = field(default_factory=list)
    procedibilita: list[Punto] = field(default_factory=list)
    rito: list[Punto] = field(default_factory=list)
    termini: list[Punto] = field(default_factory=list)
    scadenze: list[Scadenza] = field(default_factory=list)
    cosa_fare: list[str] = field(default_factory=list)
    dati: list[str] = field(default_factory=list)
    avvertenze: list[str] = field(default_factory=list)
    dubbi: list[str] = field(default_factory=list)
    bozza: Bozza | None = None
    extra: Callable[[Analisi, Comprensione, Fatti], None] | None = None
    # Ricerca per significato (fattispecie/significato_materie.py): lato della parte assistita, sinonimi, situazioni tipiche.
    lato: str | None = None                       # «attivo», «passivo»; None se vale per entrambi
    sinonimi: tuple[str, ...] = ()
    situazioni: tuple[str, ...] = ()
    # Domande in generale (domanda_generale.py): si scelgono solo con materia_base.scheda_di_base, prima delle altre regole, e
    # non entrano fra i candidati del riconoscimento; oltre queste parole è un caso raccontato. Zero: scheda di un caso.
    parole_massime: int = 0
    # Schede nate per domande brevi (``materia_domande_*``): in un caso scritto per esteso bastano due parole sparse a farle
    # scattare («prescrizione» e «paga» in 180 parole), perciò oltre queste parole tacciono. Zero: nessun limite.
    parole_domanda: int = 0

    def __post_init__(self) -> None:
        # Un solo segnale scritto senza virgola finale è una stringa, non una tupla: lo si normalizza.
        for nome in ("segnali", "alcuni", "esclusi"):
            valore = getattr(self, nome)
            if isinstance(valore, str):
                setattr(self, nome, (valore,))

    # ------------------------------------------------------------------ riconoscimento
    def riconosci(self, c: Comprensione, f: Fatti) -> int:
        if c.tipo not in self.tipi or self.parole_massime:
            return 0
        testo = segnali_del_testo(f.testo)
        if self.parole_domanda and len(testo.split()) > self.parole_domanda:
            return 0
        return self.punteggio if self.corrisponde(testo) else 0

    def corrisponde(self, t: str, *, senza: frozenset[str] = frozenset()) -> bool:
        """I segnali della scheda nel testo già preparato da ``segnali_del_testo`` (``senza``: segnali da non pretendere)."""
        intere = bool(self.parole_massime)
        if not all(_segnale(s, intere).search(t) for s in self.segnali if s not in senza):
            return False
        if self.alcuni and not any(_segnale(s, intere).search(t) for s in self.alcuni):
            return False
        return not any(_segnale(s, intere).search(t) for s in self.esclusi)

    # ------------------------------------------------------------------ analisi
    def analizza(self, c: Comprensione, f: Fatti) -> Analisi:
        a = Analisi(self.regola, self.materia, modello=self.modello)
        a.forma = "atto" if c.tipo == "redazione" else "parere (consulenza)"
        a.rimedio, a.giudice = self.rimedio, self.giudice
        a.capito = [self.capito or f"Domanda su: {self.nome}."]
        for nome in ("conclusione", "inquadramento", "competenza", "procedibilita", "rito", "termini"):
            setattr(a, nome, list(getattr(self, nome)))
        a.cosa_fare, a.avvertenze, a.dubbi = list(self.cosa_fare), list(self.avvertenze), list(self.dubbi)
        a.dati_mancanti = list(self.dati)
        for s in self.scadenze:
            p = _calcola(s, f)
            if p is not None:
                a.termini.append(p)
        if self.extra is not None:
            self.extra(a, c, f)
        if c.tipo == "redazione" and self.bozza is not None:
            from ..bozze import ricorso_generico

            b = self.bozza
            a.bozza = ricorso_generico(b.titolo, a.giudice, f, b.oggetto, b.diritto, b.conclusioni, b.documenti,
                                       b.norme_struttura)
        return a

    def regola_harness(self) -> tuple[str, Callable[[Comprensione, Fatti], int], Callable[[Comprensione, Fatti], Analisi]]:
        return (self.regola, self.riconosci, self.analizza)


def _calcola(s: Scadenza, f: Fatti) -> Punto | None:
    from .strumenti import data_evento

    dal = data_evento(f, s.evento)
    if dal is None:
        return None
    if s.modello:
        from ..termini import termine

        al = termine(s.modello, dal)
        return Punto(f"Dal {data_breve(dal)}: {s.descrizione} {data_breve(al)} ({s.quantita} {s.unita}, calcolo del motore "
                     f"dei termini di IUSENTRA).", list(s.rif))
    if s.unita == "giorni":
        al = termine_giorni(dal, s.quantita, sospensione_feriale=s.sospensione_feriale, sostanziale=s.sostanziale)
    elif s.unita == "mesi":
        al = termine_mesi(dal, s.quantita, sospensione_feriale=s.sospensione_feriale, sostanziale=s.sostanziale)
    else:
        al = termine_anni(dal, s.quantita, sostanziale=s.sostanziale)
    feriale = (" con la sospensione feriale dei termini" if s.sospensione_feriale and not s.sostanziale
               else " senza sospensione feriale")
    return Punto(f"Dal {data_breve(dal)}: {s.descrizione} {data_breve(al)} ({s.quantita} {s.unita}{feriale}).",
                 list(s.rif))


def R(chiave: str, ancora: str, comma: str = "") -> Rif:
    return Rif(chiave, ancora, comma)


def p(testo: str, *rif: Rif) -> Punto:
    return Punto(testo, list(rif))
