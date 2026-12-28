"""Varianti del riconoscimento dello strumento (quale regola di Lex risponde alla domanda), tutte con la stessa interfaccia.

``fattispecie.scegli(c, f, variante=…)`` e ``fattispecie.scegli_scelta`` scelgono la variante: argomento, altrimenti la
variabile LEX_RICONOSCIMENTO, altrimenti «R». Ogni variante restituisce una ``Scelta``: la regola, oppure le 2-3 scelte
fra cui l'avvocato deve indicare quella giusta (precisazione). Norme, termini e testo della risposta restano sempre delle
regole deterministiche: le varianti decidono solo quale regola applicare. Se un servizio esterno (modello, embedding) non
risponde, ogni variante torna alle sole regole.

- R (predefinita): solo regole (riconoscimento a parole chiave e punteggi di fattispecie/). La seconda lettura la dà il modello
  di decisione (decisione.py, conferma.py), che conosce tutte le voci. Misura del 27/12/2026: sulle 632 domande da avvocato
  delle prove lo strumento giusto è il primo 618 volte con R e 430 con S; sulle 849 storie mai viste le due si equivalgono.
- M: solo il classificatore addestrato (classificatore.py), con decodifica vincolata sugli id e i lati del catalogo.
- C: prima le regole; M dove tacciono o sono incerte; in disaccordo su strumenti diversi, precisazione.
- F: vicini più prossimi con embeddinggemma sugli esempi etichettati (vicini.py), voto pesato e soglia di confidenza.
- W: schede di istituto (wiki.py): embedding con più vettori per scheda e BM25; dall'istituto alle regole collegate.
- E: le regole e F propongono i primi 5 candidati; M sceglie solo fra quelli, con decodifica vincolata.
- WM: W propone le prime 5 schede con il testo breve; M sceglie solo fra le loro regole e indica il lato.
- S (predefinita fino al 27/12/2026): F come primo segnale, con le regole di sicurezza: coppie di rimedi gemelli → si chiede sempre;
  domande vaghe → precisazione fra 2-3 scelte o richiesta dei fatti; R conferma F o, in disaccordo, si chiede; W ordina
  soltanto le scelte da proporre. Senza indice dei vicini: R.
- G: voto fra R, M, F, W e WM; se concordano si usa il risultato, se discordano Lex chiede fra le 2-3 scelte.
"""
from __future__ import annotations

import logging
import os
import re

from collections.abc import Callable
from contextvars import ContextVar
from functools import partial

from .comprensione import Comprensione
from .fatti import Fatti

_log = logging.getLogger(__name__)
VARIANTI: dict[str, Callable] = {}
# Modalità predefinita dell'harness: le regole, che il modello di decisione conferma, corregge o mette in dubbio
# (conferma.py). Fino al 27/12/2026 era S (vicini come primo segnale), che resta disponibile con LEX_RICONOSCIMENTO.
PREDEFINITA = "R"


def variante(nome: str):
    def registra(fn):
        VARIANTI[nome] = fn
        return fn
    return registra


def variante_attiva(indicata: str | None = None) -> str:
    """La variante indicata (sconosciuta: errore), altrimenti LEX_RICONOSCIMENTO (sconosciuta: «R», con un avviso),
    altrimenti la predefinita."""
    if indicata:
        v = indicata.strip().upper()
        if v not in VARIANTI:
            raise ValueError(f"variante di riconoscimento sconosciuta: {v} (ammesse: {', '.join(VARIANTI)})")
        return v
    v = (os.environ.get("LEX_RICONOSCIMENTO", "") or PREDEFINITA).strip().upper()
    if v not in VARIANTI:
        _log.warning("LEX_RICONOSCIMENTO=%s sconosciuta: uso le sole regole (R)", v)
        return "R"
    return v


def _oltre_i_confini(testo: str) -> frozenset[str]:
    """Le regole che con queste parole non rispondono (``dati/confini.txt``): vale per le schede e per gli strumenti completi."""
    from .fattispecie.materia_base import confini
    from .norme import piano

    t = piano(testo)
    return frozenset(regola for regola, parole in confini().items() if re.search(parole, t))


def scegli(c: Comprensione, f: Fatti, indicata: str | None = None):
    from .fattispecie import REGOLE
    from .fattispecie.monitorio import regole_incompatibili_monitorio

    escluse = _ESCLUSE.get() | regole_incompatibili_monitorio(f.testo) | _oltre_i_confini(f.testo)
    segno = _ESCLUSE.set(escluse)
    try:
        punteggi = [(regola, regola[1](c, f)) for regola in REGOLE if regola[0] not in escluse]
        return VARIANTI[variante_attiva(indicata)](c, f, punteggi)
    finally:
        _ESCLUSE.reset(segno)



# Regole tolte dal riconoscimento per questa domanda (la querela negata dalla persona offesa): _per_nome e i vicini
# non le vedono, e la modalità S sceglie come se non esistessero.
_ESCLUSE: ContextVar[frozenset[str]] = ContextVar("lex_regole_escluse", default=frozenset())


def _per_nome():
    from .fattispecie import REGOLE

    escluse = _ESCLUSE.get()
    return {r[0]: r for r in REGOLE if r[0] not in escluse}


def _senza_escluse(esito):
    """L'esito dei vicini senza le regole escluse: il primo candidato rimasto prende il posto del primo vicino."""
    escluse = _ESCLUSE.get()
    if esito is None or not escluse or (esito.regola not in escluse and not set(esito.candidati) & escluse):
        return esito
    from dataclasses import replace

    coppie = [(x, q) for x, q in zip(esito.candidati, esito.quote or (0.0,) * len(esito.candidati)) if x not in escluse]
    if esito.regola not in escluse:
        return replace(esito, candidati=tuple(x for x, _ in coppie), quote=tuple(q for _, q in coppie))
    if not coppie:
        return replace(esito, regola=None, confidenza=0.0, candidati=(), quote=())
    (primo, quota), resto = coppie[0], coppie[1:]
    return replace(esito, regola=primo, confidenza=quota, candidati=tuple(x for x, _ in resto), quote=tuple(q for _, q in resto))


@variante("R")
def _solo_regole(c: Comprensione, f: Fatti, punteggi):
    from .fattispecie import Scelta, _scegli_dalle_regole

    return Scelta(_scegli_dalle_regole(c, f, punteggi))


def _precisazione(prime, fonte: str, confidenza, ripiego=None):
    """Le prime 2-3 scelte distinte (a meno degli equivalenti) fra cui chiedere; con meno di due scelte, il ripiego."""
    from .classificatore import equivalenti
    from .fattispecie import Scelta

    per_nome = _per_nome()
    scelte: list[str] = []
    for x in prime:
        if x and x in per_nome and not any(equivalenti(x, y) for y in scelte):
            scelte.append(x)
    if len(scelte) < 2:
        if ripiego is not None:
            return ripiego
        return Scelta(per_nome[scelte[0]] if scelte else None, (), fonte, confidenza)
    return Scelta(None, tuple(scelte[:3]), fonte, confidenza)


@variante("M")
def _modello(c: Comprensione, f: Fatti, punteggi):
    """M: solo il classificatore addestrato, con decodifica vincolata (grammatica con gli id e i lati del catalogo).

    Confidenza alta: la regola del modello. Bassa: precisazione fra la sua scelta e le seconde scelte. «Nessuna regola»:
    precisazione fra i candidati del modello, se ce ne sono almeno due. Senza risposta: le sole regole."""
    from . import classificatore
    from .fattispecie import Scelta

    esito = classificatore.classifica(f.testo)
    if esito is None:
        return _solo_regole(c, f, punteggi)
    per_nome = _per_nome()
    if esito.regola is None:
        return _precisazione(esito.candidati, "classificatore", esito.confidenza,
                             Scelta(None, (), "classificatore", esito.confidenza))
    if esito.alta:
        return Scelta(per_nome[esito.regola], (), "classificatore", esito.confidenza)
    return _precisazione([esito.regola, *esito.candidati], "classificatore", esito.confidenza)


# Le regole riconoscono «con sicurezza» quando il punteggio migliore arriva a questa soglia senza pari fra strumenti
# diversi. Misura sulla validazione del classificatore (934 frasi, 25/11): esattezza delle sole regole 33-59% con
# punteggio 2-6, 63% con 7, 85% con 8 o più.
SOGLIA_REGOLE_SICURE = 7


def regole_sicure(punteggi, dalle_regole) -> bool:
    from .classificatore import equivalenti
    from .fattispecie.materia_complementi import SCHEDE as _COMPLEMENTARI

    if dalle_regole is None:
        return False
    complementari = {sc.regola for sc in _COMPLEMENTARI}
    massimo = max(p for _, p in punteggi)
    pari = {r[0] for r, p in punteggi if p == massimo and r[0] not in complementari}
    if any(not equivalenti(x, y) for x in pari for y in pari):
        return False                                   # pari fra strumenti diversi: le regole sono incerte
    return dict((r[0], p) for r, p in punteggi).get(dalle_regole[0], 0) >= SOGLIA_REGOLE_SICURE


def _combina(c: Comprensione, f: Fatti, punteggi, esito, fonte: str):
    """Prima le regole, poi un riconoscitore con confidenza (classificatore o altro) dove tacciono o sono incerte.

    - Riconoscitore senza risposta o con un'uscita non valida sul catalogo: decidono le sole regole.
    - Riconoscitore e regole concordi (anche fra voci equivalenti dei due cataloghi): decide la regola riconosciuta.
    - Regole che tacciono: confidenza alta, propone il riconoscitore e le regole correggono il lato (_lato_della_parte);
      confidenza bassa, precisazione fra le sue prime 2-3 scelte.
    - Regole sicure e riconoscitore in disaccordo: con confidenza bassa decidono le regole; con confidenza alta Lex chiede
      una precisazione fra le due scelte (strumenti diversi cambiano termine o giudice: non si sceglie da soli).
    - Regole incerte e riconoscitore in disaccordo: stessa famiglia con il lato della parte scritto nel testo, decidono
      le regole; stessa famiglia con il lato che non si capisce, decide il riconoscitore con confidenza alta; strumenti
      diversi, precisazione fra le prime 2-3 scelte.
    """
    from .classificatore import equivalenti
    from .fattispecie import Scelta, _lato_della_parte, _scegli_dalle_regole
    from .lato import famiglia, lato_della_parte

    dalle_regole = _scegli_dalle_regole(c, f, punteggi)
    if esito is None:
        return Scelta(dalle_regole)
    per_nome = _per_nome()
    proposta = per_nome.get(esito.regola) if esito.regola else None
    solo = Scelta(dalle_regole, (), "regole", esito.confidenza)
    if proposta is None:
        # Domanda vaga, ambigua o fuori materia per il riconoscitore: se le regole non riconoscono nulla si chiede fra i
        # suoi candidati; altrimenti decidono le regole.
        return _precisazione(esito.candidati, fonte, esito.confidenza, solo) if dalle_regole is None else solo
    if dalle_regole is not None and equivalenti(dalle_regole[0], proposta[0]):
        return Scelta(dalle_regole, (), fonte + "+regole", esito.confidenza)               # confermata
    if dalle_regole is None:
        if esito.alta:
            return Scelta(_lato_della_parte(proposta, punteggi, f), (), fonte + "+regole", esito.confidenza)
        return _precisazione([proposta[0], *esito.candidati], fonte, esito.confidenza, solo)
    if regole_sicure(punteggi, dalle_regole):
        if not esito.alta:
            return solo
        return _precisazione([dalle_regole[0], proposta[0]], fonte, esito.confidenza, solo)
    fam_m, fam_r = famiglia(proposta[0]), famiglia(dalle_regole[0])
    if fam_m and fam_r and fam_m[0] == fam_r[0]:
        # Stessa famiglia (decreto o opposizione, sfratto o difesa del conduttore): se il testo dice chi assistiamo
        # decidono le regole; se il lato non si capisce, il riconoscitore con confidenza alta.
        if lato_della_parte(f.testo, fam_r[0]) or not esito.alta:
            return solo
        return Scelta(proposta, (), fonte, esito.confidenza)
    return _precisazione([proposta[0], dalle_regole[0], *esito.candidati], fonte, esito.confidenza, solo)


@variante("C")
def _regole_poi_modello(c: Comprensione, f: Fatti, punteggi):
    """C: prima le regole; il classificatore (M, con decodifica vincolata) dove tacciono o sono incerte (_combina)."""
    from . import classificatore

    return _combina(c, f, punteggi, classificatore.classifica(f.testo), "classificatore")


@variante("F")
def _vicini(c: Comprensione, f: Fatti, punteggi):
    """F: vicini più prossimi (vicini.py). Confidenza alta: la regola più votata; bassa: precisazione fra le prime 2-3;
    voto per «nessuna regola»: nessuna regola. Senza indice o senza embedding: le sole regole."""
    from . import vicini
    from .fattispecie import Scelta

    esito = vicini.riconosci(f.testo)
    if esito is None:
        return _solo_regole(c, f, punteggi)
    if esito.regola is None:
        return Scelta(None, (), "vicini", esito.confidenza)
    if esito.alta:
        return Scelta(_per_nome()[esito.regola], (), "vicini", esito.confidenza)
    return _precisazione([esito.regola, *esito.candidati], "vicini", esito.confidenza)


def regola_della_scheda(regole: tuple[str, ...], c: Comprensione, f: Fatti, punteggi) -> tuple[str | None, tuple[str, ...]]:
    """La regola dell'istituto: se è una sola, quella; se sono più, decidono i fatti (la regola che le regole riconoscono
    con il punteggio più alto) e poi il lato della parte scritto nel testo; altrimenti nessuna, con le regole fra cui
    chiedere."""
    from .lato import famiglia, lato_della_parte
    from .significato import voci

    per_nome = _per_nome()
    regole = tuple(r for r in regole if r in per_nome)
    if len(regole) <= 1:
        return (regole[0] if regole else None), ()
    p = dict((r[0], q) for r, q in punteggi)
    vive = [r for r in regole if p.get(r, 0) > 0]
    if vive:
        return max(vive, key=lambda r: p[r]), ()
    lati = {v.regola: v.lato for v in voci()}
    fam = next((famiglia(r) for r in regole if famiglia(r)), None)
    lato = lato_della_parte(f.testo, fam[0] if fam else None)
    if lato:
        stesse = [r for r in regole if lati.get(r) == lato]
        if len(stesse) == 1:
            return stesse[0], ()
    return None, regole


@variante("W")
def _schede(c: Comprensione, f: Fatti, punteggi):
    """W: l'istituto dalle schede (wiki.py), poi la sua regola (regola_della_scheda). Confidenza alta e regola decisa dai
    fatti: quella regola, con il lato corretto dalle regole; altrimenti precisazione fra le regole delle 2-3 schede più
    vicine (o fra le regole dell'istituto, se i fatti non bastano a sceglierne una)."""
    from . import wiki
    from .fattispecie import Scelta, _lato_della_parte

    esito = wiki.cerca(f.testo)
    if esito is None or not esito.schede:
        return _solo_regole(c, f, punteggi)
    regola, fra = regola_della_scheda(esito.schede[0].regole, c, f, punteggi)
    if esito.alta:
        if regola:
            return Scelta(_lato_della_parte(_per_nome()[regola], punteggi, f), (), "schede", esito.confidenza)
        return _precisazione(fra, "schede", esito.confidenza)
    prime = []
    for sch in esito.schede[:3]:
        r, altre = regola_della_scheda(sch.regole, c, f, punteggi)
        prime.append(r or altre[0])
    return _precisazione(prime, "schede", esito.confidenza)


def _candidati_regole(punteggi, quanti: int = 5) -> list[str]:
    """Le regole riconosciute dalle regole, dal punteggio più alto, senza voci equivalenti e senza schede complementari."""
    from .classificatore import equivalenti

    out: list[str] = []
    for r, p in sorted(punteggi, key=lambda rp: -rp[1]):
        if p <= 0 or len(out) >= quanti:
            break
        if not any(equivalenti(r[0], x) for x in out):
            out.append(r[0])
    return out


def _scelta_del_modello_fra(c: Comprensione, f: Fatti, punteggi, candidati: list[str], fonte: str, contesto: str = ""):
    """Il classificatore sceglie solo fra i candidati (grammatica ristretta). Confidenza alta: la sua scelta, con il lato
    corretto dalle regole; bassa: precisazione fra la sua scelta e gli altri candidati; «nessuna» o nessuna risposta:
    decidono le regole."""
    from . import classificatore
    from .fattispecie import Scelta, _lato_della_parte

    per_nome = _per_nome()
    ammessi = tuple(x for x in candidati if x in per_nome)
    if not ammessi:
        return _modello(c, f, punteggi)
    esito = classificatore.classifica(f.testo, ammessi=ammessi, contesto=contesto)
    if esito is None or esito.regola is None:
        return _solo_regole(c, f, punteggi)
    if esito.alta:
        return Scelta(_lato_della_parte(per_nome[esito.regola], punteggi, f), (), fonte, esito.confidenza)
    return _precisazione([esito.regola, *esito.candidati, *ammessi], fonte, esito.confidenza)


@variante("E")
def _modello_fra_regole_e_vicini(c: Comprensione, f: Fatti, punteggi):
    """E: i primi 5 candidati fra le regole riconosciute (per punteggio) e i vicini più prossimi (F); M sceglie solo fra
    quelli."""
    from . import vicini
    from .classificatore import equivalenti

    candidati = _candidati_regole(punteggi)
    esito_f = vicini.riconosci(f.testo)
    if esito_f is not None:
        for x in ([esito_f.regola] if esito_f.regola else []) + list(esito_f.candidati):
            if len(candidati) >= 5:
                break
            if not any(equivalenti(x, y) for y in candidati):
                candidati.append(x)
    return _scelta_del_modello_fra(c, f, punteggi, candidati, "classificatore fra candidati")


@variante("WM")
def _modello_fra_schede(c: Comprensione, f: Fatti, punteggi):
    """WM: le prime 5 schede di istituto (W) con il loro testo breve (nome, situazioni, presupposti) entrano nelle
    istruzioni; il classificatore sceglie solo fra le regole collegate (grammatica ristretta, ognuna con il suo lato)."""
    from . import wiki

    esito = wiki.cerca(f.testo)
    if esito is None or not esito.schede:
        return _solo_regole(c, f, punteggi)
    candidati: list[str] = []
    righe = []
    for sch in esito.schede[:5]:
        regole = [r for r in sch.regole if r in _per_nome() and r not in candidati]
        candidati += regole
        if regole:
            righe.append(f"- {', '.join(regole)}: {sch.breve}")
    contesto = ("Istituti candidati (scegli solo fra queste regole):\n" + "\n".join(righe)) if righe else ""
    return _scelta_del_modello_fra(c, f, punteggi, candidati, "classificatore fra schede", contesto)


VOTANTI = ("R", "M", "F", "W", "WM")


@variante("G")
def _voto(c: Comprensione, f: Fatti, punteggi):
    """G: voto fra R, M, F, W e WM. Votano solo le varianti che decidono una regola (non chi chiede una precisazione né
    chi è tornato alle sole regole perché il suo servizio non risponde). Tutti i voti sullo stesso strumento (a meno
    degli equivalenti): quello, con il lato corretto dalle regole. Voti su strumenti diversi (cambiano termine, giudice
    o lato): precisazione fra le 2-3 scelte più votate. Nessun voto: precisazione fra le prime scelte proposte, se ce ne
    sono almeno due, altrimenti nessuna regola."""
    from .classificatore import equivalenti
    from .fattispecie import Scelta, _lato_della_parte

    voti: list[tuple[str, tuple]] = []
    proposte: list[str] = []
    for nome in VOTANTI:
        s = VARIANTI[nome](c, f, punteggi)
        if s.regola is not None and (nome == "R" or s.fonte != "regole"):
            voti.append((nome, s.regola))
        elif s.precisazione:
            proposte.append(s.precisazione[0])
    if not voti:
        return _precisazione(proposte, "voto", None, Scelta(None, (), "voto", None))
    gruppi: list[list[tuple[str, tuple]]] = []
    for v in voti:
        g = next((g for g in gruppi if equivalenti(g[0][1][0], v[1][0])), None)
        if g is None:
            gruppi.append([v])
        else:
            g.append(v)
    gruppi.sort(key=lambda g: -len(g))                # a parità di voti resta l'ordine R, M, F, W, WM
    quota = round(len(gruppi[0]) / len(voti), 3)
    if len(gruppi) == 1:
        da_r = next((r for n, r in gruppi[0] if n == "R"), None)
        regola = da_r or _lato_della_parte(gruppi[0][0][1], punteggi, f)
        return Scelta(regola, (), "voto", quota)
    return _precisazione([g[0][1][0] for g in gruppi], "voto", quota)


# ------------------------------------------------------------------------------------------------ S: modalità sicura
# Un vicino conta fra i «primi vicini» se ha almeno questa quota del voto (o è fra i primi QUANTI_VICINI candidati).
QUOTA_VICINO = float(os.environ.get("LEX_SICURA_QUOTA_VICINO", "0.05"))
QUOTA_VAGA = float(os.environ.get("LEX_SICURA_QUOTA_VAGA", "0.10"))
QUANTI_VICINI = int(os.environ.get("LEX_SICURA_QUANTI_VICINI", "3"))
# Spenta: con vicini incerti e regole sicure su una regola che è solo fra i primi vicini (non la prima) si chiede.
CONFERMA_FRA_I_VICINI = os.environ.get("LEX_SICURA_CONFERMA_FRA_I_VICINI", "0").strip() == "1"
# Due scelte invece di tre: la terza si toglie se pesa meno di questa parte (la metà) della scelta più votata.
RAPPORTO_TERZA = float(os.environ.get("LEX_SICURA_RAPPORTO_TERZA", "0.5"))
# Conferma del classificatore (fuori dai gemelli): confidenza minima della sua scelta. LEX_SICURA_CLASSIFICATORE=0 la spegne.
SOGLIA_CONFERMA = float(os.environ.get("LEX_SICURA_SOGLIA_CONFERMA", "0.40"))
# Domanda vaga per il classificatore: «nessuna regola» con almeno questa confidenza.
SOGLIA_VAGA_CLASSIFICATORE = float(os.environ.get("LEX_SICURA_SOGLIA_VAGA", "0.80"))
# Domanda generica per il testo: poche parole, nessuna data, nessun importo.
PAROLE_GENERICA = int(os.environ.get("LEX_SICURA_PAROLE_GENERICA", "13"))
# Domanda breve che nomina un istituto: somiglianza minima con un nome del catalogo (misura del 28/11: istituti nominati
# da 0,44 in su, domande vaghe fino a 0,34) e somiglianza da cui un gemello nominato impone di chiedere.
SOGLIA_NOMINATO = float(os.environ.get("LEX_SICURA_SOGLIA_NOMINATO", "0.42"))
SOGLIA_GEMELLO_NOMINATO = float(os.environ.get("LEX_SICURA_SOGLIA_GEMELLO_NOMINATO", "0.20"))
# Domande brevi che nominano un istituto: spente per impostazione (LEX_S_DECIDE_BREVI=0, misura del valutatore del
# 28/11): S propone le scelte e non decide mai da sola. Con LEX_S_DECIDE_BREVI=1 decide solo se il testo contiene il
# nome proprio dell'istituto (nome_proprio), mai un nome generico di attività o di materia, e solo con il lato scritto.
DECIDE_BREVI = os.environ.get("LEX_S_DECIDE_BREVI", "0").strip() == "1"
# Oltre questa lunghezza un testo è un racconto: un articolo citato non rovescia la regola decisa.
RACCONTO_LUNGO = 400
# LEX_S_ARTICOLI=0: gli articoli citati negli appunti non decidono mai, ordinano soltanto le scelte.
DECIDE_ARTICOLI = os.environ.get("LEX_S_ARTICOLI", "1").strip() != "0"
# Domanda vaga per i vicini: gli esempi negativi (domande vaghe o fuori materia) hanno almeno questa quota del voto.
SOGLIA_ALTA_VAGA = float(os.environ.get("LEX_SICURA_SOGLIA_NEGATIVI", "0.50"))


def _ordine_delle_schede(testo: str) -> dict[str, int]:
    """Seconda voce (W): la posizione di ogni regola nell'ordine delle schede di istituto più vicine. Vuoto se le schede
    non sono disponibili. Serve solo a ordinare le scelte da proporre: non decide mai."""
    from . import wiki

    esito = wiki.cerca(testo)
    ordine: dict[str, int] = {}
    if esito is not None:
        for sch in esito.schede:
            for r in sch.regole:
                ordine.setdefault(r, len(ordine))
    return ordine


def _pesi_dei_vicini(esito) -> dict[str, float]:
    """Il peso di ogni regola fra i vicini: la quota del voto (la confidenza per la prima)."""
    pesi = {x: q for x, q in zip(esito.candidati, esito.quote or ())}
    if esito.regola:
        pesi[esito.regola] = max(esito.confidenza, pesi.get(esito.regola, 0.0))
    return pesi


# Parole che da sole non fanno il nome proprio di un istituto: attività, materie, atti generici.
_GENERICHE = frozenset("""recupero recuperare credito crediti debito debiti risarcimento danni danno contratto contratti lavoro
causa cause ricorso ricorsi atto atti azione azioni tutela difesa pratica pratiche consulenza parere assistenza problema lite
liti questione diritto diritti civile penale materia procedura procedimento domanda richiesta istanza termini termine
eredita condominio famiglia casa soldi pagamento pagamenti somme fatture fattura impresa societa banca sentenza sentenze
provvedimento provvedimenti ordinanza decreto atto multa multe verbale impugnare impugnazione impugnazioni impugno
contestare contestazione contesto inps inail ente enti comune agenzia entrate istituto amministrazione""".split())
_VUOTE = frozenset("il lo la i gli le l un una uno di del dello della dei degli delle da dal dalla a al alla ai e o per "
                   "in con su sul nel nella ex art contro verso".split())


def _nomi(regola: str) -> list[str]:
    """Il nome dell'istituto nel catalogo e i suoi sinonimi (schede e significato delle regole)."""
    out: list[str] = []
    try:
        from .fattispecie.significato_regole import NOMI, SIGNIFICATO

        out += [NOMI[regola]] if regola in NOMI else []
        out += list(SIGNIFICATO.get(regola, (None, (), ()))[1])
    except ImportError:
        pass
    voce = _per_nome().get(regola)
    sch = getattr(voce[1], "__self__", None) if voce else None
    if sch is not None:
        out += [getattr(sch, "nome", "")] + list(getattr(sch, "sinonimi", ()) or ())
    return [x for x in out if x]


def _nomi_nel_testo(regola: str, testo: str) -> list[str]:
    from .norme import piano

    radici = {w[:6] for w in re.findall(r"[a-z]+", piano(testo))}
    trovati = []
    for nome in _nomi(regola):
        piene = [w for w in re.findall(r"[a-z]+", piano(nome)) if w not in _VUOTE]
        proprie = [w for w in piene if w not in _GENERICHE]
        # Le parole generiche del nome («sentenza», «civile») possono mancare; quelle proprie devono esserci tutte.
        if proprie and all(w[:6] in radici for w in proprie):
            trovati.append(piano(nome))
    return trovati


def nome_proprio(regola: str, testo: str) -> bool:
    """Il testo contiene il nome proprio dell'istituto (o un suo sinonimo del catalogo): tutte le parole piene del nome,
    di cui almeno una non generica. «Opposizione al precetto» sì; «recupero del credito» no (attività generica)."""
    return bool(_nomi_nel_testo(regola, testo))


# Un nome con una di queste parole è già lo strumento di una parte («opposizione a precetto», «ricorso per decreto
# ingiuntivo»); «decreto ingiuntivo» o «sfratto» da soli sono l'oggetto, comune ai due lati.
_NOME_DI_PARTE = re.compile(r"oppos|sanatori|conversion|ricorso per|impugnazion|difesa|notifica|intimazion|regresso")


# Parole di contorno di una domanda che nomina soltanto l'istituto («Decreto ingiuntivo, come funziona?»).
_CONTORNO = frozenset("""come funziona funzionano termini termine tempi tempo costi costo regole cosa che si fa fare faccio
procedo procede procedere quando quanto quanti quali quale requisiti presupposti serve servono chi dove info informazioni
procedura spiegami spiega mi ci vorrei sapere sapere domanda breve sintesi in""".split())


def solo_il_nome(regola: str, testo: str) -> bool:
    """La domanda è fatta del solo nome dell'istituto e di parole di contorno: nessun indizio della parte assistita
    («possiamo chiedere», «il cliente era ricoverato» sono indizi, e decidono le regole del lato)."""
    from .norme import piano

    nomi = _nomi_nel_testo(regola, testo)
    if not nomi:
        return False
    del_nome = {w[:6] for n in nomi for w in re.findall(r"[a-z]+", n)}
    resto = [w for w in re.findall(r"[a-z]+", piano(testo)) if w not in _VUOTE and w not in _CONTORNO and w[:6] not in del_nome]
    return not resto


def lato_scritto(regola: str, testo: str) -> bool:
    """Per uno strumento che cambia secondo il lato (creditore o debitore, locatore o conduttore, lavoratore o datore),
    il testo dice quale parte assistiamo? Uno strumento senza lato non ha bisogno del lato."""
    from .lato import famiglia, lato_della_parte
    from .norme import piano

    fam = famiglia(regola)
    if fam is None or lato_della_parte(testo, fam[0]) is not None:
        return True
    t = piano(testo)
    # La parola di parte del nome («opposizione», «ricorso per») deve essere scritta nel testo.
    return any((m := _NOME_DI_PARTE.search(n)) and m.group(0) in t for n in _nomi_nel_testo(regola, testo))


def _con_l_altro_lato(scelte: list[str], testo: str) -> list[str]:
    """Le scelte con lo strumento dell'altro lato accanto a ogni strumento il cui lato il testo non dice."""
    from .lato import ATTIVO, PASSIVO, famiglia, regole_del_lato

    per_nome = _per_nome()
    out: list[str] = []
    for x in scelte:
        if x and x not in out:
            out.append(x)
        fam = famiglia(x) if x else None
        if fam and not lato_scritto(x, testo):
            altro = next((y for y in regole_del_lato(fam[0], PASSIVO if fam[1] == ATTIVO else ATTIVO) if y in per_nome), None)
            if altro and altro not in out:
                out.append(altro)
    return out


def _chiedi_fra(scelte, testo: str, fonte: str, confidenza, motivo: str = "", pesi: dict[str, float] | None = None,
                fisse: int = 0, riserve=()):
    """Precisazione fra le prime 2-3 scelte (distinte a meno degli equivalenti), ordinate con la seconda voce delle
    schede; con meno di due scelte Lex chiede i fatti.

    - Si tolgono le scelte di un processo che il testo esclude (ambito.esclusa_dal_testo: mai l'appello penale per una
      causa civile). Se ne restano meno di due si completano con le ``riserve`` compatibili (altri vicini, altre regole
      riconosciute) e solo alla fine con le scelte tolte: la domanda ha sempre due scelte, se c'erano.
    - Se il testo parla di diffamazione, la querela è fra le scelte (querela.scelta_da_aggiungere).
    - Due scelte invece di tre quando la terza pesa molto meno della più votata (``pesi``: quota del voto dei vicini,
      sommata fra voci equivalenti; RAPPORTO_TERZA). Le prime ``fisse`` scelte (la coppia di gemelli, la regola
      riconosciuta dalle regole) non si tolgono mai."""
    from . import querela
    from .ambito import esclusa_dal_testo
    from .classificatore import equivalenti
    from .fattispecie import Scelta

    per_nome = _per_nome()
    distinte: list[str] = []
    for x in scelte:
        if x and x in per_nome and not any(equivalenti(x, y) for y in distinte):
            distinte.append(x)
    buone = [x for x in distinte if not esclusa_dal_testo(x, testo)]
    if len(buone) < 2 and len(buone) < len(distinte):
        for x in riserve:
            if len(buone) >= 2:
                break
            if x in per_nome and not esclusa_dal_testo(x, testo) and not any(equivalenti(x, y) for y in buone):
                buone.append(x)
                fisse = 0                                # la coppia proposta non è più quella dei gemelli
        if len(buone) == 1:
            # Ancora una sola scelta: il gemello dello stesso processo (appello o ricorso tributario, appello o
            # cassazione penale), non quello di un processo che il testo esclude.
            from .ambito import rito
            from .gemelli import coppie

            stesso = sorted(y for coppia in coppie() if buone[0] in coppia for y in coppia
                            if y != buone[0] and y in per_nome and rito(y) == rito(buone[0]) and not esclusa_dal_testo(y, testo))
            buone += stesso[:1]
        buone += [x for x in distinte if x not in buone][:max(0, 2 - len(buone))]
    elif len(buone) == 1 and len(distinte) == 1:
        # Una sola scelta rimasta (le altre tolte dal testo o escluse): il gemello dello stesso processo, invece di
        # chiedere i fatti a vuoto.
        from .ambito import rito
        from .gemelli import coppie

        stesso = sorted(y for coppia in coppie() if buone[0] in coppia for y in coppia
                        if y != buone[0] and y in per_nome and rito(y) == rito(buone[0]) and not esclusa_dal_testo(y, testo))
        buone += stesso[:1]
    distinte = buone
    della_querela = querela.scelta_da_aggiungere(testo, distinte)
    if della_querela and della_querela in per_nome and distinte:
        distinte.insert(1, della_querela)
        fisse = max(fisse, 2)
    distinte = distinte[:3]
    if len(distinte) < 2:
        return Scelta(None, (), fonte, confidenza, chiedi_fatti=True, motivo=motivo or "domanda senza fatti sufficienti")
    if len(distinte) == 3 and pesi is not None and fisse < 3:
        def peso(x: str) -> float:
            return sum(q for y, q in pesi.items() if equivalenti(x, y))

        if peso(distinte[2]) < RAPPORTO_TERZA * max(peso(x) for x in distinte):
            distinte = distinte[:2]
    ordine = _ordine_delle_schede(testo)
    if ordine:
        posizione = {x: min((ordine[y] for y in ordine if equivalenti(x, y)), default=len(ordine) + k)
                     for k, x in enumerate(distinte)}
        distinte.sort(key=posizione.__getitem__)
    return Scelta(None, tuple(distinte), fonte, confidenza, motivo=motivo)


_RICHIESTA_DELL_AVVOCATO = re.compile(r"richiesta dell.avvocato\s*:?\s*", re.IGNORECASE)


def testo_per_i_vicini(f: Fatti) -> str:
    """Il testo da confrontare con gli esempi. Gli esempi sono domande come le scrive l'avvocato in chat; nel formato a
    intestazione («Data di oggi… Parte assistita… Controparte… Richiesta dell'avvocato…») nomi, date e luoghi
    dell'intestazione allontanano la domanda da ogni esempio: si confronta la richiesta, preceduta dal ruolo della parte
    assistita e della controparte (chi assistiamo decide lo strumento)."""
    m = _RICHIESTA_DELL_AVVOCATO.search(f.testo)
    if not m or len(f.testo) - m.end() < 20:
        return f.testo
    ruoli = []
    if f.assistita.ruolo:
        ruoli.append(f"Assisto la parte che è {f.assistita.ruolo}.")
    if f.controparte.ruolo:
        ruoli.append(f"La controparte è {f.controparte.ruolo}.")
    return " ".join([*ruoli, f.testo[m.end():].strip()])


def _sciolto_dal_testo(scelta: str, gemello: str, punteggi_per_nome: dict[str, int], testo: str, *, stretto: bool) -> bool:
    """Il testo scioglie il dubbio fra ``scelta`` e il suo ``gemello``?

    - Gemelli di lato (chi agisce, chi subisce): sì se la parte assistita è scritta ed è quella di ``scelta``; se non è
      scritta, sì solo se le regole non vedono nel testo alcun segno del gemello; no se è scritta la parte opposta.
    - Altri gemelli: sì se le regole riconoscono ``scelta`` e danno al gemello un punteggio più basso (``stretto``:
      nessun punteggio), cioè il testo nomina uno strumento e non l'altro.
    """
    from .gemelli import sempre_da_chiedere, stesso_lato
    from .lato import famiglia, lato_della_parte

    p_scelta, p_gemello = punteggi_per_nome.get(scelta, 0), punteggi_per_nome.get(gemello, 0)
    if p_scelta <= 0 or sempre_da_chiedere(scelta, gemello):
        return False                                 # grado e rito dell'impugnazione: si chiede sempre
    if stesso_lato(scelta, gemello) is False:
        fam = famiglia(scelta)
        lato = lato_della_parte(testo, fam[0])
        if lato is not None:
            return lato == fam[1]
        return p_gemello == 0
    return p_gemello == 0 if stretto else p_gemello < p_scelta


def _sicura_vicini(c: Comprensione, f: Fatti, punteggi):
    """S (predefinita): i vicini più prossimi (F) sono il primo segnale, con cinque regole di sicurezza.

    1. Gemelli: se fra i primi vicini (o fra il primo vicino e la regola riconosciuta dalle regole) c'è una coppia di
       rimedi gemelli (gemelli.py: cambia giudice, termine o lato), Lex chiede, anche con il primo molto avanti. Risponde
       direttamente solo se vicini (con confidenza alta) e regole indicano lo stesso strumento e il testo scioglie il
       dubbio (_sciolto_dal_testo: lo strumento o la parte assistita sono scritti). LEX_SICURA_GEMELLI=sempre toglie
       l'eccezione.
       Si chiede anche se il testo dice che assistiamo la parte opposta a quella dello strumento votato.
    2. Domande vaghe (i vicini votano «nessuna regola» o la domanda è lontana da ogni esempio): precisazione fra 2-3
       scelte, se ci sono; altrimenti Lex chiede i fatti. Mai una regola scelta per vicinanza di parole.
    3. Le regole (R) non decidono da sole: confermano i vicini quando indicano lo stesso strumento; in disaccordo si
       chiede fra le scelte. Disaccordo vero è quello con vicini sicuri (confidenza alta). Se i vicini sono incerti e la
       regola riconosciuta con sicurezza è fra i primi vicini, vale la conferma: le due voci indicano la stessa regola
       (purché le regole non vedano nel testo né il primo vicino né un gemello della regola).
    4. Le schede di istituto (W) ordinano solo le scelte da proporre (_ordine_delle_schede).
    5. Norme, termini e testo della risposta restano della regola deterministica scelta.
    Senza indice o senza embedding: le sole regole (R), come prima.
    """
    from . import classificatore, vicini
    from .ambito import esclusa_dal_testo, materie_possibili
    from .classificatore import equivalenti
    from .fattispecie import Scelta, _scegli_dalle_regole
    from .gemelli import gemelli
    from .lato import famiglia, lato_della_parte, regole_del_lato
    from .norme import piano

    esito = _senza_escluse(vicini.riconosci(testo_per_i_vicini(f)))
    if esito is None:
        return _solo_regole(c, f, punteggi)
    per_nome = _per_nome()
    dalle_regole = _scegli_dalle_regole(c, f, punteggi)
    r_nome = dalle_regole[0] if dalle_regole else None
    p = {r[0]: q for r, q in punteggi}
    conf = esito.confidenza
    quote = esito.quote or (1.0,) * len(esito.candidati)
    primi = [x for k, (x, q) in enumerate(zip(esito.candidati, quote)) if k < QUANTI_VICINI and q >= QUOTA_VICINO and x in per_nome]
    sempre = os.environ.get("LEX_SICURA_GEMELLI", "").strip().lower() == "sempre"
    if (r_nome and not vicini.conosce(r_nome) and regole_sicure(punteggi, dalle_regole)
            and not esclusa_dal_testo(r_nome, f.testo)):
        # 0. Lo strumento delle regole non ha esempi nell'indice (regola aggiunta dopo la sua costruzione): i vicini non
        # possono né votarlo né smentirlo, e nemmeno dire che la domanda è vaga. Con il segnale sicuro delle regole decide
        # la regola, come senza indice (prove del 25 e 26/12/2026: animali in condominio, danno da provvedimento).
        return Scelta(dalle_regole, (), "regole: strumento non presente nell'indice dei vicini", conf)
    # Ogni domanda di precisazione usa i pesi dei vicini (due scelte invece di tre) e, se il testo esclude delle scelte,
    # le completa con gli altri vicini e con le altre regole riconosciute.
    chiedi = partial(_chiedi_fra, pesi=_pesi_dei_vicini(esito), riserve=(*esito.candidati, *_candidati_regole(punteggi)))

    def di_che_si_tratta(motivo: str):
        # 2. Domanda vaga: Lex chiede di che cosa si tratta, con le materie possibili (dalle parole del testo e dagli
        # strumenti con un seguito vero fra i vicini). Mai una regola scelta per vicinanza di parole.
        vicine = [x for x, q in zip(esito.candidati, quote) if q >= QUOTA_VAGA and x in per_nome][:QUANTI_VICINI]
        return Scelta(None, (), "vicini: domanda vaga", conf, chiedi_fatti=True, motivo=motivo,
                      materie=materie_possibili(f.testo, [r_nome, *vicine]))

    def istituto_nominato():
        """Domanda breve che nomina un istituto («Appello civile, termini?», «Liquidazione controllata: requisiti»): non
        è vaga anche se gli esempi vicini sono domande vaghe. La ricerca per significato sui nomi del catalogo
        (significato.cerca) dice quale istituto è nominato. Se le regole riconoscono proprio quello, nessun altro nome è
        vicino e non c'è un gemello, si risponde; altrimenti si propongono le scelte. Mai «di che cosa si tratta»."""
        from .significato import cerca

        nomi = [(v.regola, s) for v, s in cerca(f.testo, 6) if v.regola in per_nome]
        if not nomi or nomi[0][1] < SOGLIA_NOMINATO:
            return None
        if not any(nome_proprio(x, f.testo) for x, _ in nomi[:3]):
            # Nome generico di attività o di materia («recupero del credito», «una causa di lavoro»): domanda vaga.
            return None
        cima = nomi[0][1]
        vicine = [x for x, s in nomi[1:] if s >= RAPPORTO_TERZA * cima and not equivalenti(x, nomi[0][0])]
        if (DECIDE_BREVI and r_nome and equivalenti(r_nome, nomi[0][0]) and nome_proprio(r_nome, f.testo)
                and lato_scritto(r_nome, f.testo) and not vicine and not sempre
                and not any(gemelli(r_nome, x) for x, s in nomi[1:] if s >= SOGLIA_GEMELLO_NOMINATO)
                and not esclusa_dal_testo(r_nome, f.testo)):
            return Scelta(dalle_regole, (), "nome dell'istituto+regole", conf)
        altre = vicine or [x for x, s in nomi[1:] if s >= SOGLIA_GEMELLO_NOMINATO and not equivalenti(x, nomi[0][0])]
        from .nomi_espliciti import domanda_sull_istituto, scelta_dal_nome

        if (not sempre and os.environ.get("LEX_SICURA_NOME_SCRITTO", "1").strip() != "0"
                and domanda_sull_istituto(f.testo)):
            # Le domande brevi che nominano soltanto l'istituto («Messa alla prova.») restano alle scelte
            # (DECIDE_BREVI, misura del valutatore del 28/11).
            scritto = scelta_dal_nome([r_nome, nomi[0][0], *altre, *(x for x, _ in nomi[1:3])], f.testo)
            if scritto is not None and scritto in per_nome and not esclusa_dal_testo(scritto, f.testo):
                if dalle_regole and equivalenti(dalle_regole[0], scritto):
                    return Scelta(dalle_regole, (), "nome dell'istituto scritto", conf)
                return Scelta(per_nome[scritto], (), "nome dell'istituto scritto", conf)
        primi_due = _con_l_altro_lato([r_nome or nomi[0][0], nomi[0][0]], f.testo)
        senza_lato = len(primi_due) > len({r_nome or nomi[0][0], nomi[0][0]})
        s = _chiedi_fra([*primi_due, *altre, *(x for x, _ in nomi[1:])], f.testo, "vicini: istituto nominato", conf,
                        "la domanda non dice quale parte assistiamo: scegli lo strumento del tuo lato" if senza_lato else
                        "la domanda nomina l'istituto ma non i fatti: scegli lo strumento",
                        pesi=None if senza_lato else dict(nomi), fisse=len(primi_due) if senza_lato else (1 if r_nome else 0),
                        riserve=esito.candidati)
        return s if s.precisazione else None

    generica = len(piano(f.testo).split()) <= PAROLE_GENERICA and not f.importi and not f.eventi
    if esito.regola is None or esito.regola not in per_nome or conf <= 0.0:
        # 2. Domanda vaga o lontana dagli esempi.
        if generica:
            nominato = istituto_nominato()
            if nominato is not None:
                return nominato
        if (generica and not regole_sicure(punteggi, dalle_regole)) or (
                r_nome is None and esito.regola is None and conf >= SOGLIA_ALTA_VAGA):
            return di_che_si_tratta("la domanda non dice di che cosa si tratta")
        # Domanda con dei fatti ma lontana dagli esempi: si propongono solo strumenti con un seguito vero fra i vicini
        # (QUOTA_VAGA); tre scelte prese a caso fra esempi lontani confondono, meglio chiedere di che cosa si tratta.
        seguiti = [x for x, q in zip(esito.candidati, quote) if q >= QUOTA_VAGA and x in per_nome][:QUANTI_VICINI]
        s = chiedi([*([esito.regola] if esito.regola in per_nome and conf > 0.0 else []), r_nome, *seguiti], f.testo,
                        "vicini: domanda vaga", conf, "i fatti non bastano a riconoscere lo strumento",
                        fisse=1 if r_nome else 0)
        return s if s.precisazione else di_che_si_tratta("i fatti non bastano a riconoscere lo strumento")
    primo = esito.regola
    d_accordo = bool(r_nome) and equivalenti(r_nome, primo)

    def gemelli_aperti(scelta: str, fra, *, stretto: bool) -> list[tuple[str, str]]:
        aperti = []
        for x in fra:
            motivo = gemelli(scelta, x) if x else None
            # Il testo può sciogliere il dubbio solo se anche i vicini sono sicuri (confidenza alta): con vicini incerti
            # e un gemello fra i primi si chiede sempre.
            if motivo and (sempre or not esito.alta or not _sciolto_dal_testo(scelta, x, p, f.testo, stretto=stretto)):
                aperti.append((x, motivo))
        return aperti

    def parte_opposta() -> str | None:
        """Lo strumento dell'altra parte, se il testo dice che assistiamo la parte opposta a quella del primo vicino."""
        fam = famiglia(primo)
        lato = lato_della_parte(f.testo, fam[0]) if fam else None
        if fam and lato and lato != fam[1]:
            return next((x for x in regole_del_lato(fam[0], lato) if x in per_nome), None) or primo
        return None

    def confermata_dal_classificatore() -> bool:
        """1-bis. Fuori dai gemelli: il classificatore indica la stessa regola che S mette al primo posto (il primo
        vicino)? Solo per pareri e redazioni, mai se il testo esclude il processo della regola. Classificatore spento,
        muto o in ritardo: False, e Lex chiede come prima."""
        if (os.environ.get("LEX_SICURA_CLASSIFICATORE", "1").strip() == "0" or sempre
                or c.tipo not in {"parere", "redazione"} or esclusa_dal_testo(primo, f.testo)):
            return False
        voto = classificatore.classifica(f.testo)
        return (voto is not None and voto.regola is not None and equivalenti(voto.regola, primo)
                and voto.confidenza >= SOGLIA_CONFERMA)

    def vaga_per_il_classificatore() -> bool:
        if os.environ.get("LEX_SICURA_CLASSIFICATORE", "1").strip() == "0":
            return False
        voto = classificatore.classifica(f.testo)
        return voto is not None and voto.regola is None and voto.confidenza >= SOGLIA_VAGA_CLASSIFICATORE

    def dal_nome_scritto(candidati) -> Scelta | None:
        """1-ter. Il nome esplicito dello strumento, con rito e parte coerenti, scioglie il dubbio fra gemelli
        (nomi_espliciti.py): «proporre appello» in una causa civile, «ricorso al TAR», «ritirare la querela»."""
        if sempre or os.environ.get("LEX_SICURA_NOME_SCRITTO", "1").strip() == "0":
            return None
        from .nomi_espliciti import scelta_dal_nome

        x = scelta_dal_nome([c for c in candidati if c], f.testo)
        if x is None or esclusa_dal_testo(x, f.testo):
            return None
        if dalle_regole and equivalenti(dalle_regole[0], x):
            return Scelta(dalle_regole, (), "vicini+nome scritto", conf)
        return Scelta(per_nome[x], (), "vicini+nome scritto", conf) if x in per_nome else None

    if d_accordo:
        # 1 e 3. Vicini e regole indicano lo stesso strumento: si risponde, salvo un gemello che il testo non scioglie.
        aperti = gemelli_aperti(r_nome, primi, stretto=False)
        if aperti:
            return dal_nome_scritto([r_nome, *(x for x, _ in aperti)]) or chiedi(
                [primo, *(x for x, _ in aperti), *primi], f.testo, "vicini: gemelli", conf, aperti[0][1], fisse=2)
        return Scelta(dalle_regole, (), "vicini+regole", conf)
    if r_nome:
        # 3. Regole e primo vicino diversi.
        confermata = (CONFERMA_FRA_I_VICINI and not sempre and not esito.alta and any(equivalenti(r_nome, x) for x in primi)
                      and regole_sicure(punteggi, dalle_regole) and p.get(primo, 0) == 0
                      and not gemelli_aperti(r_nome, [primo, *primi], stretto=True))
        if confermata:
            return Scelta(dalle_regole, (), "vicini+regole", conf)
        gemello = gemelli(primo, r_nome)
        # 1-bis. Disaccordo fuori dai gemelli: decide il primo vicino solo se il classificatore lo conferma.
        if (not gemello and not any(gemelli(primo, x) for x in primi) and parte_opposta() is None
                and confermata_dal_classificatore()):
            return Scelta(per_nome[primo], (), "vicini+classificatore", conf)
        # Vicini e regole in disaccordo (gemelli o no): decide lo strumento scritto dall'avvocato, se è uno solo.
        dal_nome = dal_nome_scritto([primo, r_nome, *primi])
        if dal_nome is not None:
            return dal_nome
        return chiedi([primo, r_nome, *primi], f.testo, "vicini: gemelli" if gemello else "vicini: disaccordo con le regole",
                           conf, gemello or "i vicini e le regole indicano strumenti diversi", fisse=2)
    # Le regole tacciono: decidono i vicini solo se sicuri, senza gemelli fra i primi e senza la parte opposta nel testo.
    aperti = [(x, gemelli(primo, x)) for x in primi if gemelli(primo, x)]
    if aperti:
        return dal_nome_scritto([primo, *(x for x, _ in aperti)]) or chiedi(
            [primo, *(x for x, _ in aperti), *primi], f.testo, "vicini: gemelli", conf, aperti[0][1], fisse=2)
    altro = parte_opposta()
    if altro is not None:
        return chiedi([primo, altro if altro != primo else None, *primi], f.testo, "vicini: gemelli", conf,
                           "il testo indica la parte opposta a quella dello strumento più vicino", fisse=2)
    if esito.alta and not esclusa_dal_testo(primo, f.testo):
        return Scelta(per_nome[primo], (), "vicini", conf)
    if not esito.alta:
        # Vicini poco sicuri e regole mute: (1-bis) decide il primo vicino solo se il classificatore lo conferma;
        # domanda generica (o vaga per il classificatore): di che cosa si tratta.
        if confermata_dal_classificatore():
            return Scelta(per_nome[primo], (), "vicini+classificatore", conf)
        if generica:
            nominato = istituto_nominato()
            if nominato is not None:
                return nominato
        if generica or vaga_per_il_classificatore():
            return di_che_si_tratta("la domanda non dice di che cosa si tratta")
    return dal_nome_scritto([primo, *primi, *esito.candidati]) or chiedi(
        [primo, *primi, *esito.candidati], f.testo, "vicini", conf, "più strumenti vicini, nessuno prevale")


@variante("S")
def _sicura(c: Comprensione, f: Fatti, punteggi):
    """S: prima si tolgono dai candidati gli istituti che il testo esclude (_esclusi_dal_testo: negazioni esplicite e
    rimedi generici quando il testo indica quello speciale), poi la scelta (_sicura_con_i_lati) e le correzioni finali
    sul tributario e sulla crisi del consumatore."""
    escluse = _esclusi_dal_testo(f)
    if not escluse:
        s = _sicura_con_i_lati(c, f, punteggi)
    else:
        segno = _ESCLUSE.set(_ESCLUSE.get() | escluse)
        try:
            s = _sicura_con_i_lati(c, f, [(r, q) for r, q in punteggi if r[0] not in escluse])
            if not (s.regola or s.precisazione or s.materie):
                s = _vicini_nella_materia_dell_escluso(s, f, escluse)
        finally:
            _ESCLUSE.reset(segno)
    s = _ricorso_tributario_prima(s, f, escluse)
    s = _consumatore_prima_la_ristrutturazione(s, f, escluse)
    s = _ricorso_giudiziale_previdenza(s, f, escluse)
    s = _canoni_dopo_il_rilascio(s, f, escluse)
    s = _danni_della_diffamazione(s, f, escluse)
    s = _possesso_se_la_proprieta_e_negata(s, f, escluse)
    s = _decidi_solo_con_un_segnale_forte(s, c, f, punteggi, escluse)
    s = _prima_lo_strumento_del_lato_scritto(s, c, f, punteggi, escluse)
    return _mai_una_scelta_sola(s, f)


def _prima_lo_strumento_del_lato_scritto(s, c: Comprensione, f: Fatti, punteggi, escluse):
    """Ordine delle scelte proposte (non decide nulla): lo strumento che le regole riconoscono, se è quello del lato
    scritto nel testo (difesa del locatore, del condominio, opposizione del conduttore), sta fra le scelte ed è la prima.
    Senza questo l'ordine delle schede e i filtri di materia potevano toglierlo o metterlo dopo lo strumento di un'altra
    famiglia (banco degli errori pericolosi con l'indice attivo, 07/12/2026)."""
    from . import scelte_sicure
    from .fattispecie import Scelta, _scegli_dalle_regole
    from .lato import famiglia, lato_della_parte

    if s.regola or len(s.precisazione) < 2:
        return s
    dalle_regole = _scegli_dalle_regole(c, f, [(r, q) for r, q in punteggi if r[0] not in escluse])
    nome = dalle_regole[0] if dalle_regole else None
    fam = famiglia(nome) if nome else None
    if (not fam or nome not in _per_nome() or lato_della_parte(f.testo, fam[0]) != fam[1]
            or scelte_sicure.fuori_lato(nome, f.testo) or s.precisazione[0] == nome):
        return s
    return Scelta(None, (nome, *(x for x in s.precisazione if x != nome))[:3], s.fonte, s.confidenza, motivo=s.motivo,
                  chiedi_fatti=s.chiedi_fatti, materie=s.materie)


def _mai_una_scelta_sola(s, f: Fatti):
    """Una domanda di precisazione con una sola scelta non si può porre (rispondi la scarta e ripiega sulla ricerca per
    significato, che può prendere lo strumento del lato opposto). Se il lato della scelta rimasta è scritto e coerente,
    è lo strumento (il gemello del lato opposto è stato tolto); altrimenti si chiedono i fatti."""
    from . import scelte_sicure
    from .ambito import materie_possibili
    from .fattispecie import Scelta

    if s.regola or len(s.precisazione) != 1:
        return s
    unica = s.precisazione[0]
    per_nome = _per_nome()
    if unica in per_nome and lato_scritto(unica, f.testo) and not scelte_sicure.fuori_lato(unica, f.testo):
        return Scelta(per_nome[unica], (), "unica scelta del lato scritto", s.confidenza, motivo=s.motivo)
    return Scelta(None, (), s.fonte, s.confidenza, chiedi_fatti=True, motivo=s.motivo or "servono i fatti",
                  materie=materie_possibili(f.testo, [unica]))


def _possesso_se_la_proprieta_e_negata(s, f: Fatti, escluse):
    """«Non chiedo la proprietà» con fatti di spoglio: la tutela del possesso (artt. 1168 e 1170 c.c.)."""
    from . import scelte_sicure
    from .fattispecie import Scelta

    per_nome = _per_nome()
    if not scelte_sicure.pretese_negate(f.testo) or not scelte_sicure.verso_il_possesso(f.testo):
        return s
    if s.regola and s.regola[0].startswith("pos_"):
        return s
    scelte = tuple(x for x in ("pos_reintegrazione", "pos_manutenzione") if x in per_nome and x not in escluse)
    if len(scelte) < 2:
        return s
    return Scelta(None, scelte, "proprietà esclusa: tutela del possesso", s.confidenza,
                  motivo="non si chiede la proprietà ma si lamenta uno spoglio o una molestia: azioni possessorie")


def _decidi_solo_con_un_segnale_forte(s, c: Comprensione, f: Fatti, punteggi, escluse):
    """Struttura della scelta (scelte_sicure.py, come per i calcolatori): una decisione resta solo con un segnale forte e
    il lato coerente; altrimenti diventa una domanda con 2-3 scelte, e una domanda vaga chiede i fatti. Le scelte
    proposte stanno dal lato scritto e nel rito della prima."""
    from . import scelte_sicure, vicini
    from .ambito import materie_possibili
    from .classificatore import equivalenti
    from .fattispecie import Scelta
    from .norme import piano

    per_nome = _per_nome()
    testo = f.testo
    if s.fonte == "regole" and not vicini.attivo():
        # Senza un indice dei vicini configurato S è la variante R (sole regole). Con l'indice configurato ma i vicini
        # muti (servizio di embedding in ritardo) la porta vale: le sole regole decidono solo con un segnale forte.
        return s
    if s.regola and not scelte_sicure.segnale_forte(s, f, punteggi):
        decisa = s.regola[0]
        esito = vicini.riconosci(testo_per_i_vicini(f))
        candidati = [decisa, *(esito.candidati if esito else ()), *_candidati_regole(punteggi)]
        generica = len(piano(testo).split()) <= PAROLE_GENERICA and not f.importi and not f.eventi
        nessun_fatto = not any(q > 0 for _r, q in punteggi)
        if generica and nessun_fatto and not any(nome_proprio(x, testo) for x in candidati if x):
            return Scelta(None, (), "domanda vaga: si chiedono i fatti", s.confidenza, chiedi_fatti=True,
                          motivo="la domanda non dice abbastanza per scegliere lo strumento",
                          materie=materie_possibili(testo, [decisa]))
        validi = [x for x in candidati if x and x in per_nome and x not in escluse
                  and not scelte_sicure.fuori_lato(x, testo)]
        distinti = []
        for x in validi:
            if not any(equivalenti(x, y) for y in distinti):
                distinti.append(x)
        if len(distinti) < 2:
            # Un solo candidato ma senza segnale forte: si completano le scelte con gli strumenti più vicini per
            # significato; se non ce ne sono, si chiedono i fatti. Mai una decisione debole.
            from .significato import cerca

            for v, _q in cerca(testo, 8):
                x = v.regola
                if (x in per_nome and x not in escluse and not scelte_sicure.fuori_lato(x, testo)
                        and not any(equivalenti(x, y) for y in distinti)):
                    distinti.append(x)
            if len(distinti) < 2:
                return Scelta(None, (), "senza segnale forte: si chiedono i fatti", s.confidenza, chiedi_fatti=True,
                              motivo="i fatti non bastano a scegliere lo strumento con certezza",
                              materie=materie_possibili(testo, [decisa]))
        from .nomi_espliciti import scelta_dal_nome

        if (os.environ.get("LEX_SICURA_NOME_SCRITTO", "1").strip() != "0"
                and os.environ.get("LEX_SICURA_GEMELLI", "").strip().lower() != "sempre"
                and scelta_dal_nome(distinti, testo) == decisa):
            # Lo strumento deciso dalle regole è quello scritto dall'avvocato e nessun altro candidato è nominato.
            return Scelta(s.regola, (), "regole+nome scritto", s.confidenza)
        s = _chiedi_fra(distinti, testo, "senza segnale forte: scelte", s.confidenza,
                        "i fatti indicano più strumenti possibili: scegli quello giusto", fisse=1)
        if not s.precisazione:
            return s
        if decisa in s.precisazione and s.precisazione[0] != decisa:
            # Lo strumento che era stato deciso resta il primo: è il riferimento della materia e del lato delle scelte.
            s = Scelta(None, (decisa, *(x for x in s.precisazione if x != decisa)), s.fonte, s.confidenza, motivo=s.motivo)
        s = _scelte_della_stessa_materia(_scelte_di_un_solo_lato(s, f), f)
    if s.regola or not s.precisazione:
        return s
    prima = s.precisazione[0]
    tenute = [x for x in s.precisazione if x not in escluse and not scelte_sicure.fuori_lato(x, testo)
              and (x == prima or not scelte_sicure.fuori_rito(x, prima, testo))]
    if len(tenute) == len(s.precisazione):
        return s
    if len(tenute) == 1:
        from .gemelli import coppie

        stesso = sorted(y for coppia in coppie() if tenute[0] in coppia for y in coppia
                        if y != tenute[0] and y in per_nome and y not in escluse
                        and not scelte_sicure.fuori_lato(y, testo) and not scelte_sicure.fuori_rito(y, tenute[0], testo))
        tenute += stesso[:1]
    if not tenute:
        return Scelta(None, (), s.fonte, s.confidenza, chiedi_fatti=True, motivo=s.motivo,
                      materie=materie_possibili(testo, list(s.precisazione)))
    return Scelta(None, tuple(tenute[:3]), s.fonte, s.confidenza, motivo=s.motivo)


# Domanda già respinta dall'ente e azione in tribunale: il ricorso giudiziale (art. 442 c.p.c.; decadenza dell'art. 47
# d.P.R. 639/1970) va fra le scelte e prima del ricorso amministrativo (la cui scheda spiega l'art. 443 c.p.c.).
_ENTE_PREVIDENZIALE = re.compile(r"\binps\b|\binail\b|ente previdenzial|istituto previdenzial|cassa (?:forense|previdenz)")
_RESPINTA = re.compile(r"respint|rigettat|negat|rifiutat|bocciat|non accolt")
_IN_TRIBUNALE = re.compile(r"tribunale|\bgiudice\b|fare causa|in causa|in giudizio|ricorso giudiziale|via giudiziaria")


def _ricorso_giudiziale_previdenza(s, f: Fatti, escluse):
    from .fattispecie import Scelta
    from .norme import piano

    per_nome = _per_nome()
    t = piano(f.testo)
    giudiziale = "prev_ricorso_giudiziale"
    if (giudiziale not in per_nome or giudiziale in escluse or not _ENTE_PREVIDENZIALE.search(t)
            or not _RESPINTA.search(t) or not _IN_TRIBUNALE.search(t)):
        return s
    decisa = s.regola[0] if s.regola else None
    if decisa == giudiziale or (decisa is None and s.precisazione[:1] == (giudiziale,)):
        return s
    resto = [x for x in (decisa, *s.precisazione) if x and x != giudiziale]
    return Scelta(None, tuple([giudiziale, *resto][:3]), "domanda respinta: prima il ricorso giudiziale", s.confidenza,
                  motivo="domanda già respinta dall'ente: ricorso giudiziale, dopo il ricorso amministrativo se manca")


# Canoni non pagati dopo che l'inquilino ha lasciato l'immobile (o con lo sfratto escluso da chi scrive): il credito si
# recupera con il decreto ingiuntivo (artt. 633 ss. c.p.c.), non con lo sfratto, che serve a riavere l'immobile.
_CANONI = re.compile(r"canon\w*[^.]{0,30}(?:non pagat|arretrat|dovut|insolut|scadut)|affitt\w*[^.]{0,20}(?:non pagat|arretrat)|"
                     r"mensilit\w* (?:non pagat|arretrat)")
_IMMOBILE_LASCIATO = re.compile(r"(?:se ne e|se ne sono) (?:gia )?andat|ha (?:gia )?(?:lasciato|liberato|riconsegnato|rilasciato)|"
                                r"(?:restituit|riconsegnat)\w* le chiavi|e (?:gia )?uscit|ha traslocato|e andat\w* via")


# Chi scrive è l'inquilino a cui si chiedono i canoni: il decreto ingiuntivo è lo strumento dell'altra parte.
_SCRIVE_L_INQUILINO = re.compile(r"(?:sono|siamo|ero|eravamo) (?:l |gli |stat\w* )?(?:inquilin|conduttor|in affitto)|"
                                 r"(?:il |la )?(?:mio |mia )?(?:padron\w* di casa|proprietari\w*|locator\w*) (?:mi |ci )?"
                                 r"(?:chiede|vuole|pretende|ha chiesto|reclama)")


def _canoni_dopo_il_rilascio(s, f: Fatti, escluse):
    from .fattispecie import Scelta
    from .norme import piano

    per_nome = _per_nome()
    t = piano(f.testo)
    if ("decreto_ingiuntivo" not in per_nome or "decreto_ingiuntivo" in escluse or not _CANONI.search(t)
            or not (_IMMOBILE_LASCIATO.search(t) or "sfratto_morosita" in escluse) or _SCRIVE_L_INQUILINO.search(t)):
        return s
    if s.regola and s.regola[0] in ("decreto_ingiuntivo", "mon_ricorso_credito"):
        return s
    return Scelta(per_nome["decreto_ingiuntivo"], (), "canoni dopo il rilascio: decreto ingiuntivo", s.confidenza,
                  motivo="l'immobile è già libero: si recuperano i canoni con il decreto ingiuntivo")


def _danni_della_diffamazione(s, f: Fatti, escluse):
    """Diffamazione e persona offesa che chiede solo i danni (o rifiuta la querela): se non è già decisa una regola civile,
    il rimedio è il risarcimento civile (artt. 2043 e 2059 c.c.), con la querela come nota (querela.accanto)."""
    from . import querela
    from .fattispecie import Scelta

    from .ambito import PENALE, rito

    per_nome = _per_nome()
    if ((s.regola and rito(s.regola[0]) != PENALE) or "rc_diffamazione" in escluse or "rc_diffamazione" not in per_nome
            or not querela.solo_civile(f.testo) or querela.reato_a_querela(f.testo) != querela.DIFFAMAZIONE):
        return s
    return Scelta(per_nome["rc_diffamazione"], (), "danni chiesti, non la querela", s.confidenza,
                  motivo="la persona offesa chiede solo il risarcimento civile")


def _nome_principale_ridotto(regola: str) -> list[list[str]]:
    """Il nome principale dell'istituto nel catalogo del significato, senza parole generiche né azioni
    («impugnazione del licenziamento» -> [«licenziamento»]); i sinonimi non contano."""
    from .norme import piano
    from .significato import voci

    nome = next((v.nome for v in voci() if v.regola == regola), "")
    parole = [w for w in re.findall(r"[a-z]+", piano(nome)) if w not in _VUOTE and w not in _GENERICHE]
    return [parole] if parole else []


def _parola_principale(regola: str) -> str | None:
    """La prima parola piena del nome principale dell'istituto («sfratto» per «sfratto per morosità»), se non generica."""
    nomi = _nomi(regola)
    if not nomi:
        return None
    from .norme import piano

    parole = [w for w in re.findall(r"[a-z]+", piano(nomi[0])) if w not in _VUOTE]
    return parole[0] if parole and parole[0] not in _GENERICHE else None


_AZIONI = frozenset("impugnare impugnazione impugnazioni impugno contestare contestazione contesto".split())


def _vicini_nella_materia_dell_escluso(s, f: Fatti, escluse):
    """Tolti gli istituti esclusi non resta nulla da proporre: si propongono gli istituti più vicini per significato
    nella materia di quelli esclusi («non sono stato licenziato, mi hanno trasferito per punizione»: lavoro), invece di
    chiedere i fatti a vuoto."""
    from .significato import area, cerca

    materie = {area(x) for x in escluse if x != "pen_parte_civile"} - {None}
    if not materie:
        return s
    vicine = [v.regola for v, _ in cerca(f.testo, 12) if v.regola in _per_nome() and area(v.regola) in materie]
    nuova = _chiedi_fra(vicine, f.testo, "istituto escluso: altri della stessa materia", s.confidenza,
                        "il testo esclude uno strumento: scegli fra gli altri della stessa materia")
    return nuova if nuova.precisazione else s


def _parole_proprie(regola: str, con_le_azioni: bool = False) -> list[list[str]]:
    """Le parole piene dei nomi dell'istituto, senza le generiche; ``con_le_azioni`` tiene anche l'azione («impugnare»)."""
    from .norme import piano

    generiche = _GENERICHE - _AZIONI if con_le_azioni else _GENERICHE
    out = []
    for nome in _nomi(regola):
        proprie = [w for w in re.findall(r"[a-z]+", piano(nome)) if w not in _VUOTE and w not in generiche]
        if proprie:
            out.append(proprie)
    return out


# Procedimento penale in corso: senza, la costituzione di parte civile (art. 74 c.p.p.) non ha dove farsi.
_PROCEDIMENTO_PENALE = re.compile(
    r"\bimputat|\bindagat|processo|udienza|rinvio a giudizio|dibattiment|procura|\bpm\b|pubblico ministero|"
    r"decreto di citazione|giudice penale|procedimento penale|indagini|\bgip\b|\bgup\b|parte civile|\barrest|"
    # Autore preso, fermato o denunciato dalle forze dell'ordine: il procedimento è aperto.
    r"(?:carabinieri|polizia|vigili|finanza)[^.]{0,40}(?:l hanno|lo hanno|la hanno|li hanno|hanno) (?:pres|fermat|arrestat|"
    r"denunciat|identificat)|(?:l hanno|lo hanno|la hanno|li hanno) (?:arrestat|fermat|denunciat)")
_CONDOMINIO = re.compile(r"condomin|amministrator\w* (?:del |di )?(?:palazzo|stabile|condomin)")
_SOCIETA = re.compile(r"\bsocieta|\bsrl\b|s\.r\.l|\bspa\b|\bsoci[oa]?\b|assemblea dei soci|consiglio di amministrazione|cda\b")
_LOCAZIONE = re.compile(r"affitt|locazion|inquilin|conduttor|locator|padron\w* di casa|proprietari\w* (?:di casa|dell appartamento)|"
                        r"canone|392 ?(?:/|del) ?(?:19)?78")


_PREVIDENZA = re.compile(r"\binps\b|\binail\b|ente previdenzial|pension|invalidit|\bnaspi\b|disoccupazion|reversibilit|"
                        r"indennit\w* (?:di malattia|di maternita|di accompagnamento|di disoccupazione)|assegno (?:di invalidita|"
                        r"sociale|ordinario)|contributi previdenziali|prestazion\w* previdenzial")
_RAPPORTO_DI_LAVORO = re.compile(r"\bdatore|licenzi|stipend|bust[ae] paga|mansion|\bferie\b|\btfr\b|contratto di lavoro|"
                                 r"\bcapo\b|azienda|straordinar|retribuz")


def _esclusi_dal_testo(f: Fatti) -> frozenset[str]:
    """Istituti che il testo esclude, per tutta la scelta:
    - quelli che chi scrive esclude in modo esplicito (negazioni.esclusi);
    - la costituzione di parte civile senza un procedimento penale in corso;
    - le impugnazioni e le responsabilità societarie per un condominio (art. 1129 e 1137 c.c., non il diritto delle
      società), salvo che il testo parli di una società;
    - il recesso contrattuale generale quando il contratto è una locazione (art. 27 l. 392/1978 per il conduttore);
    - gli strumenti della persona offesa quando l'accusa è rivolta a chi scrive o al suo cliente."""
    from . import negazioni
    from .norme import piano

    per_nome = _per_nome()
    out = set(negazioni.esclusi(f.testo, per_nome, _parole_proprie, partial(_parole_proprie, con_le_azioni=True),
                                _parola_principale))
    out |= negazioni.esclusi_per_fatto_negato(f.testo, per_nome, _nome_principale_ridotto)
    t = piano(f.testo)
    if not _PROCEDIMENTO_PENALE.search(t):
        out.add("pen_parte_civile")
    if _CONDOMINIO.search(t) and not _SOCIETA.search(t):
        out |= {r for r in per_nome if r.startswith("soc_")}
    if _LOCAZIONE.search(t):
        out |= {"recesso_contratto", "con_recesso"}
    if _PREVIDENZA.search(t) and not _RAPPORTO_DI_LAVORO.search(t):
        # Previdenza senza un rapporto con il datore: i rimedi previdenziali (ricorso amministrativo, accertamento
        # tecnico, ricorso giudiziale con la decadenza dell'art. 47 d.P.R. 639/1970), non il ricorso di lavoro generico.
        out |= {"lav_ricorso_414", "crediti_lavoro", "lav_crediti", "lav_decreto_ingiuntivo", "lav_tfr"}
    from .fattispecie.lavoro import SOLO_PROSPETTO

    if re.search(SOLO_PROSPETTO, t):  # la busta paga mai consegnata non è una somma da chiedere (l. 4/1953)
        out |= {"crediti_lavoro", "lav_crediti", "lav_decreto_ingiuntivo", "lav_tfr"}
    from .ambito import accusato_in_prima_persona

    if accusato_in_prima_persona(f.testo):
        # Accusa rivolta a chi scrive (o al suo cliente): gli strumenti della persona offesa non sono i suoi.
        out |= _DELLA_PERSONA_OFFESA - {"rc_diffamazione"}
    from . import querela, scelte_sicure

    if querela.solo_civile(f.testo) and querela.persona_offesa(f.testo):
        # La persona offesa chiede solo il civile («denuncia no»): querela e termine della querela non sono candidati.
        out |= _QUERELA_E_DENUNCIA
    # Il lato prima di tutto, la pretesa negata, la fase (scelte_sicure.py).
    out |= scelte_sicure.lati_vietati(f.testo, per_nome) | scelte_sicure.pretese_negate(f.testo)
    out |= scelte_sicure.fasi_escluse(f.testo)
    return frozenset(x for x in out if x in per_nome)


# Atto impositivo già notificato o ricevuto: il ricorso (sessanta giorni) viene prima dell'autotutela, che non sospende
# il termine (art. 21 d.lgs. 546/1992; artt. 10-quater e 10-quinquies l. 212/2000).
_ATTO_NOTIFICATO = re.compile(
    r"(?:avviso|cartella|accertamento|atto|intimazione|ingiunzione|rettifica|liquidazione)[^.]{0,80}(?:notificat|ricevut|"
    r"arrivat|consegnat|recapitat)|(?:notificat|ricevut|arrivat|recapitat)\w*[^.]{0,60}(?:avviso|cartella|accertamento|"
    r"atto impositivo|intimazione|rettifica)")
_ATTO_GIA_DEFINITIVO = re.compile(r"definitiv|scadut\w*[^.]{0,30}termin|termin\w*[^.]{0,30}scadut|fuori termine|"
                                  r"non (?:ho|abbiamo) fatto ricorso in tempo|ricorso (?:gia )?(?:presentat|depositat|propost)|"
                                  r"(?:ho|abbiamo) gia fatto ricorso|pendente|in pendenza")


def _ricorso_tributario_prima(s, f: Fatti, escluse):
    """Atto impositivo notificato e scelta (o decisione) sull'autotutela: il ricorso tributario va fra le scelte e prima,
    salvo che il testo lo escluda o dica che l'atto è definitivo o già impugnato."""
    from .ambito import _TRIBUTARIO_EVIDENTE
    from .fattispecie import Scelta
    from .norme import piano

    per_nome = _per_nome()
    t = piano(f.testo)
    decisa = s.regola[0] if s.regola else None
    if ("ricorso_tributario" not in per_nome or "ricorso_tributario" in escluse or not _TRIBUTARIO_EVIDENTE.search(t)
            or not _ATTO_NOTIFICATO.search(t) or _ATTO_GIA_DEFINITIVO.search(t)):
        return s
    if decisa == "trib_autotutela" or (decisa is None and "trib_autotutela" in s.precisazione
                                       and "ricorso_tributario" not in s.precisazione[:1]):
        resto = [x for x in (decisa, *s.precisazione) if x and x != "ricorso_tributario"]
        return Scelta(None, tuple(["ricorso_tributario", *resto][:3]), "atto notificato: prima il ricorso", s.confidenza,
                      motivo="l'atto è notificato: il ricorso ha un termine che l'autotutela non sospende")
    return s


# Consumatore (senza impresa) con un reddito: prima il piano di ristrutturazione dei debiti (art. 67 CCII);
# l'esdebitazione dell'incapiente (art. 283 CCII) solo se non può offrire nulla.
_CONSUMATORE = re.compile(r"consumator|non (?:ho|abbiamo|ha) (?:mai avuto )?(?:una |un )?(?:ditta|impresa|partita iva|attivita)|"
                          r"\bdipendent|pensionat|\bstipendio\b|\bpensione\b|\bprivat[oa]\b|persona fisica")
_REDDITO = re.compile(r"stipendio|pensione|reddito|guadagn|busta paga|lavoro (?:fisso|a tempo)|rate|ogni mese|mensil|tenere la casa|"
                      r"salvare la casa|conservare la casa")
_INCAPIENTE = re.compile(r"incapient|non (?:ho|abbiamo|ha) (?:nessun|alcun) (?:reddito|bene)|nulla da (?:offrire|dare)|"
                         r"niente da (?:offrire|dare)|nullatenente|senza (?:reddito|lavoro|beni)")


def _consumatore_prima_la_ristrutturazione(s, f: Fatti, escluse):
    from .fattispecie import Scelta
    from .norme import piano

    per_nome = _per_nome()
    t = piano(f.testo)
    if (s.regola is None or s.regola[0] != "crisi_esdebitazione" or "crisi_ristrutturazione_consumatore" in escluse
            or "crisi_ristrutturazione_consumatore" not in per_nome or not _CONSUMATORE.search(t)
            or not _REDDITO.search(t) or _INCAPIENTE.search(t)):
        return s
    return Scelta(None, ("crisi_ristrutturazione_consumatore", "crisi_esdebitazione"), "consumatore con un reddito",
                  s.confidenza, motivo="consumatore con un reddito: piano di ristrutturazione o esdebitazione")


def _sicura_con_i_lati(c: Comprensione, f: Fatti, punteggi):
    """S: la scelta dei vicini e delle regole (_sicura_vicini), poi due correzioni che vengono dal testo:

    1. querela chiesta raccontando il fatto (querela.da_proporre): la persona offesa di un reato a querela chiede che
       l'autore sia punito, non solo i danni. Lo strumento è la querela, con il suo termine (artt. 120 e 124 c.p., art.
       336 c.p.p.): una regola civile o una domanda di precisazione senza la querela le lascerebbero scadere i tre mesi;
    2. articoli citati negli appunti telegrafici (articoli.py): indicano il rimedio anche se non è nominato."""
    from . import querela

    from .ambito import parla_l_accusato, si_presenta_vittima

    vittima = si_presenta_vittima(f.testo)
    if not vittima and (parla_l_accusato(f.testo) or _voci_della_difesa(c, f)):
        s = _dal_lato_della_difesa(c, f, punteggi)
    elif vittima or _racconta_un_reato_subito(f.testo):
        s = _con_la_parte_civile(_dal_lato_della_persona_offesa(c, f, punteggi), f)
    else:
        s = _sicura_vicini(c, f, punteggi)
    if querela.solo_civile(f.testo):
        s = _senza_la_querela(s, c, f, punteggi)
    else:
        s = _querela_dal_racconto(s, f)
    s = _dagli_articoli(s, f)
    s = _scelte_di_un_solo_lato(s, f)
    s = _scelte_di_un_solo_processo(s, f)
    s = _scelte_della_stessa_materia(s, f)
    return _lato_non_indovinato(s, f)


_IMPRESA = re.compile(r"\bbanc|societ|fallim|crisi d|sovraindebit|usur|mutuo|finanziament|fideiussion|privacy|dati personali|"
                      r"garante|esdebit|liquidazion|concordat|anatocism|centrale rischi|estratt\w* conto|debiti con")
_STRAGIUDIZIALE = re.compile(r"mediazion|negoziazion|transazion|accordo|\bparere\b|diffida|lettera")


def _scelte_della_stessa_materia(s, f: Fatti):
    """Fra le scelte restano quelle della materia della prima, o di una materia che il testo indica con le sue parole, o
    nominate per nome: alla responsabilità sanitaria non si propongono il TAR o l'ordinanza-ingiunzione, al deposito
    cauzionale non si propone l'usura. Se così resterebbe una sola scelta, le scelte non cambiano."""
    from .ambito import (_AMMINISTRATIVO_POSSIBILE, _INDIZI, _LAVORO_POSSIBILE, _PENALE_POSSIBILE, _TRIBUTARIO_POSSIBILE,
                         AMMINISTRATIVO, LAVORO, PENALE, TRIBUTARIO)
    from .fattispecie import Scelta
    from .norme import piano
    from .significato import area

    if s.regola or len(s.precisazione) < 2:
        return s
    t = piano(f.testo)
    parole = {**dict(_INDIZI), PENALE: _PENALE_POSSIBILE, TRIBUTARIO: _TRIBUTARIO_POSSIBILE,
              AMMINISTRATIVO: _AMMINISTRATIVO_POSSIBILE, LAVORO: _LAVORO_POSSIBILE,
              "impresa": _IMPRESA, "stragiudiziale": _STRAGIUDIZIALE}
    indicate = {k for k, espr in parole.items() if espr.search(t)}
    prima = area(s.precisazione[0])
    tenute = [s.precisazione[0]] + [x for x in s.precisazione[1:]
                                    if area(x) == prima or area(x) in indicate or nome_proprio(x, f.testo)]
    if len(tenute) == len(s.precisazione) or len(tenute) < 2:
        return s
    return Scelta(None, tuple(tenute), s.fonte, s.confidenza, motivo=s.motivo)


def _dal_lato_della_persona_offesa(c: Comprensione, f: Fatti, punteggi):
    """Persona offesa: gli strumenti dell'indagato o dell'imputato (riti, cause di estinzione, difesa del querelato) non
    si propongono. Se la scelta resta senza candidati, si propongono gli strumenti della persona offesa più vicini per
    significato (querela, parte civile, opposizione all'archiviazione, remissione): mai «chiedo i fatti» a vuoto."""
    from .significato import cerca

    difesa = _strumenti_della_difesa()
    segno = _ESCLUSE.set(_ESCLUSE.get() | difesa)
    try:
        s = _sicura_vicini(c, f, [(r, q) for r, q in punteggi if r[0] not in difesa])
        if s.regola or s.precisazione or s.materie:
            return s
        offesa = _DELLA_PERSONA_OFFESA - {"rc_diffamazione"}
        vicinanza = {v.regola: q for v, q in cerca(f.testo, len(_per_nome()))}
        ordinate = sorted((x for x in offesa if x in _per_nome()), key=lambda x: -vicinanza.get(x, 0.0))
        nuova = _chiedi_fra(ordinate[:3], f.testo, "lato della persona offesa", s.confidenza,
                            "chi scrive è la persona offesa: scegli lo strumento")
        return nuova if nuova.precisazione else s
    finally:
        _ESCLUSE.reset(segno)


_SOLDI = re.compile(r"\bsoldi\b|\bdanni\b|risarc|rimbors|pagare|farmi pagare|spese mediche|le cure|\bdenaro\b|ristoro")
_PROCESSO_IN_CORSO = re.compile(r"\bimputat|processo|udienza|rinvio a giudizio|dibattiment")


def _con_la_parte_civile(s, f: Fatti):
    """Persona offesa che chiede i soldi mentre c'è un processo all'imputato: la costituzione di parte civile (art. 74
    c.p.p.) è fra le scelte, accanto agli strumenti civili."""
    from .fattispecie import Scelta
    from .norme import piano

    t = piano(f.testo)
    per_nome = _per_nome()
    if (s.regola or "pen_parte_civile" not in per_nome or "pen_parte_civile" in s.precisazione
            or not _SOLDI.search(t) or not _PROCESSO_IN_CORSO.search(t)):
        return s
    return Scelta(None, ("pen_parte_civile", *s.precisazione)[:3], s.fonte, s.confidenza, motivo=s.motivo)


def _scelte_di_un_solo_lato(s, f: Fatti):
    """Le scelte proposte stanno da un lato solo del processo penale.

    - Chi scrive è accusato (accusa rivolta a lui, al cliente o a un familiare; oppure parla da indagato o imputato senza
      presentarsi come vittima): fra le scelte non compaiono gli strumenti della persona offesa (querela, remissione,
      opposizione all'archiviazione, parte civile). Se resta una sola scelta, si completa con gli strumenti della difesa.
    - Altrimenti, se fra le scelte c'è uno strumento della persona offesa, non compaiono quelli della difesa; se resta una
      sola scelta, si completa con gli altri strumenti della persona offesa."""
    from .ambito import accusato_in_prima_persona, parla_l_accusato, si_presenta_vittima
    from .fattispecie import Scelta

    if s.regola or not s.precisazione:
        return s
    offesa = _DELLA_PERSONA_OFFESA - {"rc_diffamazione"}
    difesa = _strumenti_della_difesa()
    accusato = accusato_in_prima_persona(f.testo) or (parla_l_accusato(f.testo) and not si_presenta_vittima(f.testo))
    if accusato:
        togli, riserve = offesa, ("pen_difesa_querelato", "pen_condotte_riparatorie", "pen_messa_alla_prova")
    elif set(s.precisazione) & offesa or si_presenta_vittima(f.testo) or _racconta_un_reato_subito(f.testo):
        togli, riserve = difesa, ("pen_querela", "pen_remissione_querela", "pen_opposizione_archiviazione", "pen_parte_civile")
    else:
        return s
    rimaste = [x for x in s.precisazione if x not in togli]
    if len(rimaste) == len(s.precisazione):
        return s
    per_nome = _per_nome()
    for x in riserve:
        if len(rimaste) >= 2:
            break
        if x in per_nome and x not in rimaste:
            rimaste.append(x)
    return Scelta(None, tuple(rimaste[:3]), s.fonte, s.confidenza, motivo=s.motivo)


# Strumenti di un processo non penale: impugnazioni e atti del processo civile, rimedi tributari, esecuzione forzata.
_NON_PENALI_DI_PROCESSO = frozenset({"es_obblighi_fare", "es_opposizione_esecuzione", "opposizione_atti_esecutivi",
                                     "es_opposizione_terzo", "opposizione_precetto", "termini_precetto",
                                     "es_conversione_pignoramento"})


def _scelte_di_un_solo_processo(s, f: Fatti):
    """Fra le scelte di un'impugnazione o di un atto del processo civile (cassazione, revocazione, appello), di un rimedio
    tributario o dell'esecuzione forzata (anche di un obbligo di fare) non compaiono scelte penali, se il testo non ha
    alcuna parola del penale. Se resta una sola scelta, si completa con il suo gemello dello stesso processo."""
    from .ambito import (_CIVILE, _PENALE_EVIDENTE, _PENALE_POSSIBILE, _PROCESSO_CIVILE, _TRIBUTARIO_EVIDENTE,
                         _TRIBUTARIO_POSSIBILE, PENALE, TRIBUTARIO, rito)
    from .fattispecie import Scelta
    from .gemelli import coppie
    from .norme import piano

    t = piano(f.testo)
    if s.regola or not s.precisazione or _PENALE_EVIDENTE.search(t):
        return s
    non_penali = [x for x in s.precisazione if x in _PROCESSO_CIVILE or x in _NON_PENALI_DI_PROCESSO or rito(x) == TRIBUTARIO]
    if not non_penali:
        return s
    penali = [x for x in s.precisazione if rito(x) == PENALE]
    nominato = any(nome_proprio(x, f.testo) for x in non_penali) and not any(nome_proprio(x, f.testo) for x in penali)
    # Il testo deve indicare il processo non penale. Un tributario evidente o uno strumento civile nominato bastano
    # anche con qualche parola che sa di penale («condanna», «sentenza»); altrimenti servono parole del civile o del
    # tributario e nessuna del penale.
    if not (_TRIBUTARIO_EVIDENTE.search(t) or nominato):
        if _PENALE_POSSIBILE.search(t) or not (_CIVILE.search(t) or _TRIBUTARIO_POSSIBILE.search(t)):
            return s
    rimaste = [x for x in s.precisazione if rito(x) != PENALE]
    if len(rimaste) == len(s.precisazione) or not rimaste:
        return s
    if len(rimaste) == 1:
        per_nome = _per_nome()
        stesso = sorted(y for coppia in coppie() if rimaste[0] in coppia for y in coppia
                        if y != rimaste[0] and y in per_nome and rito(y) == rito(rimaste[0]))
        rimaste += stesso[:1]
    return Scelta(None, tuple(rimaste[:3]), s.fonte, s.confidenza, motivo=s.motivo)


def _lato_non_indovinato(s, f: Fatti):
    """3. Domanda breve senza fatti (nessuna data, nessun importo) su uno strumento che cambia secondo il lato, senza la
    parte assistita: Lex non sceglie il lato, propone lo strumento di entrambi i lati (creditore e debitore, locatore e
    conduttore). Con i fatti raccontati decidono le regole del lato (lato.py), come prima."""
    from .fattispecie import Scelta
    from .norme import piano

    if f.importi or f.eventi or len(piano(f.testo).split()) > PAROLE_GENERICA:
        return s
    if not s.regola:
        # Scelte proposte su una domanda fatta del solo nome: ci deve essere anche lo strumento dell'altro lato.
        primo = s.precisazione[0] if s.precisazione else None
        if not primo or lato_scritto(primo, f.testo) or not solo_il_nome(primo, f.testo):
            return s
        entrambi = _con_l_altro_lato([primo], f.testo)
        if len(entrambi) < 2 or entrambi[1] in s.precisazione:
            return s
        return Scelta(None, tuple([*entrambi, *(x for x in s.precisazione if x not in entrambi)][:3]), s.fonte, s.confidenza,
                      motivo="la domanda non dice quale parte assistiamo: scegli lo strumento del tuo lato")
    decisa = s.regola[0]
    if lato_scritto(decisa, f.testo) or not solo_il_nome(decisa, f.testo):
        return s
    entrambi = _con_l_altro_lato([decisa], f.testo)
    if len(entrambi) < 2:
        return s
    return Scelta(None, tuple(entrambi), "lato non scritto", s.confidenza,
                  motivo="la domanda non dice quale parte assistiamo: scegli lo strumento del tuo lato")


def _querela_dal_racconto(s, f: Fatti):
    from . import querela
    from .ambito import PENALE, rito
    from .fattispecie import Scelta

    decisa = s.regola[0] if s.regola else None
    if not querela.da_proporre(f.testo):
        return s
    if decisa in ("pen_querela", "termine_querela") or (decisa and rito(decisa) == PENALE):
        return s
    per_nome = _per_nome()
    if "pen_querela" not in per_nome:
        return s
    return Scelta(per_nome["pen_querela"], (), "querela dal racconto", s.confidenza,
                  motivo="la persona offesa chiede che l'autore sia punito: querela entro il suo termine")


_QUERELA_E_DENUNCIA = frozenset({"pen_querela", "termine_querela"})
# Strumenti della persona offesa: a chi è indagato o imputato non si propongono.
_DELLA_PERSONA_OFFESA = frozenset({"pen_querela", "termine_querela", "pen_remissione_querela",
                                   "pen_opposizione_archiviazione", "pen_parte_civile", "rc_diffamazione"})


# Quota del voto dei vicini sugli strumenti penali della difesa da cui il lato della difesa prevale sul tema del fatto, e
# confidenza minima del classificatore sullo stesso lato.
QUOTA_DIFESA = float(os.environ.get("LEX_SICURA_QUOTA_DIFESA", "0.35"))
SOGLIA_DIFESA_CLASSIFICATORE = float(os.environ.get("LEX_SICURA_SOGLIA_DIFESA", "0.60"))


def _strumenti_della_difesa() -> frozenset[str]:
    """Le regole penali dal lato di chi è indagato o imputato (lato passivo nel catalogo del significato)."""
    from .ambito import PENALE, rito
    from .significato import voci

    return frozenset(v.regola for v in voci() if v.lato == "passivo" and rito(v.regola) == PENALE)


# Reato subito da chi scrive (anche procedibile d'ufficio: scippo, rapina, aggressione): è la persona offesa.
_SUBITO = re.compile(
    r"(?:mi|ci|gli|le) (?:ha|hanno|aveva|avevano) (?:rubat|strappat|scippat|truffat|picchiat|aggredit|spint|minacciat|offes|"
    r"derubat|investit|mors|ferit|rapinat|molestat|perseguitat|insultat|diffamat)|"
    r"(?:sono|siamo|e) stat[oaie] (?:derubat|scippat|aggredit|picchiat|truffat|rapinat|investit|molestat|minacciat|ferit)|"
    r"\bvittima\b|persona offesa")


def _racconta_un_reato_subito(testo: str) -> bool:
    from . import querela
    from .norme import piano

    return querela.reato_a_querela(testo) is not None or bool(_SUBITO.search(piano(testo)))


def _voci_della_difesa(c: Comprensione, f: Fatti) -> bool:
    """Senza le parole dell'accusato, il lato della difesa vale se le voci lo indicano: i vicini danno agli strumenti
    penali della difesa almeno QUOTA_DIFESA del voto, oppure il classificatore ne sceglie uno con confidenza sufficiente.
    Mai se il testo racconta un reato subito da chi scrive (querela.reato_a_querela)."""
    from . import classificatore, querela, vicini
    from .ambito import _PENALE_POSSIBILE
    from .norme import piano

    if querela.reato_a_querela(f.testo) is not None or querela.chiesta(f.testo) or _SUBITO.search(piano(f.testo)):
        return False
    offesa = _DELLA_PERSONA_OFFESA - {"rc_diffamazione"}
    if any(nome_proprio(x, f.testo) for x in offesa):
        # Il testo nomina uno strumento della persona offesa (archiviazione, parte civile, querela, remissione).
        return False

    difesa = _strumenti_della_difesa()
    esito = vicini.riconosci(testo_per_i_vicini(f))
    peso = 0.0
    if not _PENALE_POSSIBILE.search(piano(f.testo)):
        # Senza parole del penale, un istituto non penale nominato (la revocazione, l'opposizione di terzo) tiene il lato.
        from .ambito import _PROCESSO_CIVILE
        from .significato import cerca

        if any(v.regola in _PROCESSO_CIVILE and nome_proprio(v.regola, f.testo) for v, _ in cerca(f.testo, 6)):
            return False
    if esito is not None:
        if esito.regola in offesa:
            return False                     # il primo vicino è uno strumento della persona offesa
        coppie = [(esito.regola, esito.confidenza), *zip(esito.candidati, esito.quote or ())]
        peso = sum(q for x, q in coppie if x in difesa)
        if peso >= QUOTA_DIFESA:
            return True
    # Il classificatore si interroga solo se c'è già un segno del penale (voto dei vicini o parole del testo).
    if (os.environ.get("LEX_SICURA_CLASSIFICATORE", "1").strip() == "0" or c.tipo not in {"parere", "redazione"}
            or (peso < 0.05 and not _PENALE_POSSIBILE.search(piano(f.testo)))):
        return False
    voto = classificatore.classifica(f.testo)
    return voto is not None and voto.regola in difesa and voto.confidenza >= SOGLIA_DIFESA_CLASSIFICATORE


def _dal_lato_della_difesa(c: Comprensione, f: Fatti, punteggi):
    """Chi scrive è indagato o imputato (ambito.parla_l_accusato): la materia penale e il lato della difesa prevalgono
    sul tema del fatto. La scelta si fa con le stesse voci (vicini, regole, classificatore) ma senza gli strumenti della
    persona offesa e, se il testo non parla anche di una causa civile, senza le regole non penali. Se così non resta
    nulla, si propongono gli strumenti penali della difesa più vicini per significato: mai «chiedo i fatti» a vuoto."""
    from .ambito import PENALE, anche_civile, rito
    from .fattispecie import REGOLE
    from .significato import cerca

    escluse = set(_DELLA_PERSONA_OFFESA)
    if not anche_civile(f.testo):
        escluse |= {r[0] for r in REGOLE if rito(r[0]) != PENALE}
    segno = _ESCLUSE.set(_ESCLUSE.get() | frozenset(escluse))
    try:
        s = _sicura_vicini(c, f, [(r, q) for r, q in punteggi if r[0] not in escluse])
        if s.regola or s.precisazione:
            return s
        vicine = [v.regola for v, _ in cerca(f.testo, 12) if v.regola in _per_nome() and rito(v.regola) == PENALE]
        difesa = list(dict.fromkeys([*vicine, "pen_difesa_querelato", "pen_messa_alla_prova"]))
        nuova = _chiedi_fra(difesa, f.testo, "lato della difesa", s.confidenza,
                            "chi scrive è indagato o imputato: scegli lo strumento della difesa")
        return nuova if nuova.precisazione else s
    finally:
        _ESCLUSE.reset(segno)


def _senza_la_querela(s, c: Comprensione, f: Fatti, punteggi):
    """La persona offesa dice di non volere la querela o la denuncia («non voglio denunciare», «niente querela»).

    La negazione toglie SOLO le regole della querela e della denuncia: la scelta si rifà con le stesse voci (vicini,
    regole, classificatore) come se quelle due regole non esistessero. Le altre regole penali (remissione, opposizione
    all'archiviazione, parte civile, riti dell'imputato) restano e decidono o vanno fra le scelte come senza negazione.
    Non vale per chi scrive da indagato o imputato o chiede una difesa (querela.persona_offesa): lì la negazione non
    riguarda la querela della vittima. Per la diffamazione, se la nuova scelta non trova nulla, il rimedio è il
    risarcimento civile (artt. 2043 e 2059 c.c.), con il termine della querela come nota (querela.accanto)."""
    from . import querela
    from .fattispecie import Scelta

    decisa = s.regola[0] if s.regola else None
    if not querela.persona_offesa(f.testo):
        return s
    if decisa not in _QUERELA_E_DENUNCIA and not set(s.precisazione) & _QUERELA_E_DENUNCIA:
        return s
    segno = _ESCLUSE.set(_ESCLUSE.get() | _QUERELA_E_DENUNCIA)
    try:
        nuova = _sicura_vicini(c, f, [(r, q) for r, q in punteggi if r[0] not in _QUERELA_E_DENUNCIA])
        per_nome = _per_nome()
    finally:
        _ESCLUSE.reset(segno)
    if nuova.regola or nuova.precisazione:
        return nuova
    if querela.reato_a_querela(f.testo) == querela.DIFFAMAZIONE and "rc_diffamazione" in per_nome:
        return Scelta(per_nome["rc_diffamazione"], (), "danni chiesti, non la querela", s.confidenza,
                      motivo="la persona offesa chiede solo il risarcimento civile")
    return nuova


def _dagli_articoli(s, f: Fatti):
    """Le regole indicate dagli articoli citati. Se S tace o chiede di che cosa si tratta e gli articoli indicano un solo
    rimedio (con il codice scritto, non escluso dal testo, dal lato giusto), decide quello; altrimenti i rimedi citati
    vanno in testa alle scelte. Se S ha deciso un rimedio che gli articoli non indicano, si chiede fra i due."""
    from . import articoli
    from .ambito import esclusa_dal_testo
    from .comprensione import e_racconto_di_fatti
    from .classificatore import equivalenti
    from .fattispecie import Scelta
    from .lato import famiglia, lato_della_parte

    per_nome = _per_nome()
    from . import querela

    citati = [(r, scritto) for r, scritto in articoli.rimedi_citati(f.testo) if r in per_nome
              and not (r in _QUERELA_E_DENUNCIA and querela.solo_civile(f.testo))]
    if not citati:
        return s
    regole = [r for r, _ in citati]
    decisa = s.regola[0] if s.regola else None
    if decisa and any(equivalenti(decisa, r) for r in regole):
        return s
    if decisa and (e_racconto_di_fatti(f.testo) or len(f.testo) >= RACCONTO_LUNGO):
        # Racconto lungo con una regola decisa: gli articoli citati sono la storia della pratica, non la decidono.
        return s
    if s.regola is None and s.precisazione and any(equivalenti(x, r) for x in s.precisazione for r in regole):
        # Le scelte comprendono già il rimedio citato: va al primo posto.
        prima = [x for x in s.precisazione if any(equivalenti(x, r) for r in regole)]
        return Scelta(None, tuple([*prima, *(x for x in s.precisazione if x not in prima)][:3]), s.fonte, s.confidenza,
                      motivo=s.motivo)
    unico = regole[0] if len(regole) == 1 else None
    if (unico and decisa is None and not s.precisazione and DECIDE_ARTICOLI and citati[0][1]
            and articoli.puo_decidere(unico, f.testo) and not esclusa_dal_testo(unico, f.testo)):
        fam = famiglia(unico)
        lato = lato_della_parte(f.testo, fam[0]) if fam else None
        if lato is None or lato == fam[1]:
            return Scelta(per_nome[unico], (), "articoli citati", s.confidenza)
    scelte = _chiedi_fra([*regole, decisa, *s.precisazione], f.testo, "articoli citati", s.confidenza,
                         "gli articoli citati indicano il rimedio: scegli lo strumento", fisse=min(2, len(regole) + bool(decisa)))
    return scelte if scelte.precisazione else s
