"""Voci delle schede di istituto lette dal TESTO VIGENTE delle norme di riferimento, con la frase esatta.

Per gli istituti ricavati dalla struttura dei codici (e per gli altri, a completamento) le sezioni si compilano con le
frasi delle norme dell'istituto: ogni voce è una frase del testo vigente riportata com'è (solo l'accento al posto
dell'apostrofo e senza i segni «((…))» delle modifiche) e la sua ancora letterale passa dal controllore di Lex
(``lex.harness.controllo._verifica_punto``). La sezione si sceglie da parole del testo (un termine in giorni/mesi/anni,
un giudice con la forma della domanda, una prova o un onere, un rimedio): la classificazione orienta la lettura, non
aggiunge nulla alla norma, e la voce lo dichiara («frase della norma»).

Quando una sezione essenziale resta vuota, la scheda può riportare la NORMA GENERALE della materia (competenza del
tribunale, prescrizione ordinaria, mezzi di impugnazione…), sempre con la frase esatta e con la dicitura «norma generale
della materia, salvo disciplina speciale»: non è una norma dell'istituto e la voce lo dice.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

from lex.harness.modello import Punto, Rif

from .struttura import accenti

MASSIMO_PER_SEZIONE = 5
_NOTE = re.compile(r"-{5,}|<!\[CDATA\[|\bAGGIORNAMENTO\s*\(\d+|\[AVVISO:[^\]]*\]")
# Prima il numero di nota fra doppie parentesi («((356))»): tolte le parentesi resterebbe un «356» nella frase.
_SEGNI = re.compile(r"\(\(\s*\d{1,4}[a-z]?\s*\)\)|\(\(|\)\)|\(\d{1,3}[a-z]?\)|\(\s*\d{1,3}\s*\)")


@dataclass(frozen=True)
class Frase:
    chiave: str
    grezza: str        # come nel testo vigente dell'archivio (per l'ancora)
    leggibile: str     # per la lettura: accenti, senza segni di modifica e richiami alle note
    ordine: int        # posizione nell'articolo (0 = prima frase)


def _corpo(testo: str) -> str:
    """Il testo dell'articolo senza intestazione («Art. N. (rubrica).») e senza le note di aggiornamento."""
    t = " ".join(testo.split())
    m = _NOTE.search(t)
    if m:
        t = t[:m.start()]
    numerato = re.search(r"(?:^|\s)1\.\s+(?=[A-ZÈ(])", t)
    if numerato and numerato.start() < 400:
        return t[numerato.start():].strip()
    m = re.match(r"Art\.\s*[\w.-]+\.?\s*(?:\(\(?\s*\(?[^)]{2,220}\)\)?\)?\.?)?\s*", t)
    return t[m.end():].strip() if m else t


_NOTA_ABROGAZIONE = re.compile(r"ha disposto \(con l'art\. [\w ,.-]{1,40}?\) l'abrogazione del presente articolo"
                               r"(?P<limite>\s*\"?limitatamente[^\"]{0,120}\"?)?(?!\s*\S*\s*Tale abrogazione non)", re.I)


@lru_cache(maxsize=4096)
def abrogazione_nelle_note(chiave: str) -> str:
    """Abrogazione dell'articolo riportata SOLO nelle note di aggiornamento di Normattiva (il testo resta stampato, come
    per gli artt. 1, 3 e 12-26 l. 392/1978 abrogati dall'art. 14 l. 431/1998 per le locazioni abitative): la nota letta,
    o vuoto. Una nota che rinvia o nega l'abrogazione («Tale abrogazione non è stata riproposta») non conta."""
    from lex.harness.norme import testo_norma

    t = testo_norma(chiave)
    if t is None:
        return ""
    m = re.search(r"-{5,}|AGGIORNAMENTO \(", t.testo)
    note = t.testo[m.start():] if m else ""
    for a in _NOTA_ABROGAZIONE.finditer(note):
        seguito = note[a.end():a.end() + 60]
        if re.search(r"Tale abrogazione non|proroga", seguito + note[max(0, a.start() - 80):a.start()], re.I):
            continue
        inizio = note.rfind("AGGIORNAMENTO", 0, a.start())
        return " ".join(note[inizio if inizio >= 0 else a.start():a.end()].split())[:300]
    return ""


def frasi(chiave: str) -> list[Frase]:
    from lex.harness.norme import testo_norma

    t = testo_norma(chiave)
    if t is None or not t.vigente or abrogazione_nelle_note(chiave):
        return []
    from .correzioni import SENZA_FRASI_APPLICABILI, illegittimo_per_intero

    if illegittimo_per_intero(chiave) or chiave in SENZA_FRASI_APPLICABILI:
        return []
    from .correzioni import testo_non_aggiornato

    if testo_non_aggiornato(chiave):
        return []      # il testo stampato può non avere le ultime modifiche: nessuna frase letterale
    corpo = _corpo(t.testo)
    # Commi numerati («1. … 2. …») e, dentro il comma, frasi chiuse dal punto seguito da maiuscola.
    pezzi = re.split(r"\s(?=\d{1,2}(?:-(?:bis|ter|quater|quinquies))?\.\s+[A-ZÈ(])", corpo)
    out: list[Frase] = []
    for pezzo in pezzi:
        for f in re.split(r"(?<=[a-z0-9'’)])\.\s+(?=[A-ZÈ])", pezzo):
            f = f.strip()
            f = re.sub(r"^\d{1,2}(?:-(?:bis|ter|quater|quinquies))?\.\s+", "", f)
            if re.search(r"ABROGAT|SOPPRESS|NON PIU' PREVIST", f) or len(f) < 25:
                continue
            leggibile = accenti(" ".join(_SEGNI.sub(" ", f).split())).strip(" ;,")
            # Numeri delle note di Normattiva rimasti a fine frase («… dell'industria. 117.»): non sono parole della norma.
            leggibile = re.sub(r"(?<=[.;:])\s+\d{1,3}\.?$", "", leggibile)
            # Frammento che comincia con la minuscola (resto di una rubrica o di un elenco): non è una frase della norma.
            if len(leggibile) < 25 or leggibile[:1].islower():
                continue
            if not leggibile.endswith((".", ":", ";")):
                leggibile += "."
            if len(leggibile) > 1500:   # elenco lunghissimo: si taglia a fine voce, e lo si dichiara con «…»
                leggibile = leggibile[:1500].rsplit(";", 1)[0] + "; …"
            out.append(Frase(chiave, f, leggibile, len(out)))
    return out


def ancora(frase: Frase) -> str:
    """La parte continua più lunga della frase senza segni di modifica: è letteralmente nel testo vigente."""
    pezzi = [p.strip(" ,;.") for p in _SEGNI.split(frase.grezza)]
    pezzi = [p for p in pezzi if len(p) >= 20]
    if not pezzi:
        return ""
    return max(pezzi, key=len)[:400]


# --------------------------------------------------------------------------------------------- classificazione
_UNITA = r"(?:giorn[oi]|mes[ei]|ann[oi]|or[ae]|settiman[ae])"
_TERMINI = re.compile(rf"\b(?:entro|nel termine|non oltre|decors[oi]|dopo|prima|dalla data|dal giorno)\b[^.]{{0,120}}\b{_UNITA}\b|"
                      r"\bsi prescriv|\bprescrizione\b|\bdecadenza\b|\bdecade\b|\btermine perentorio\b|\bdecorr", re.I)
_GIUDICE = re.compile(r"\b(?:tribunale|giudice di pace|corte d'appello|corte di appello|corte di cassazione|corte di assise|"
                      r"tribunale amministrativo|tribunale per i minorenni|consiglio di stato|giudice (?:competente|del lavoro|"
                      r"dell'esecuzione|tutelare|istruttore|ordinario|amministrativo|delle indagini preliminari|"
                      r"dell'udienza preliminare)|corte di giustizia tributaria|prefetto|garante)\b", re.I)
_FORMA = re.compile(r"\b(?:competent|si propone|propone|proporre|ricorso|citazione|decide|provvede|pronuncia|camera di "
                    r"consiglio|con decreto|con ordinanza|con sentenza|reclamo|istanza|domanda|giurisdizione)\w*", re.I)
_PROVE = re.compile(r"\b(?:onere della prova|deve provare|deve dimostrare|prova (?:che|contraria|del|della|dei|delle|per)|"
                    r"si presum|presunzion|fa piena prova|mezzi di prova|non e' ammessa la prova|non è ammessa la prova)", re.I)
_RIMEDI = re.compile(r"\b(?:pu[oò]'? (?:chiedere|domandare|agire|proporre|opporsi|ricorrere|esigere|pretendere|recedere|"
                     r"ottenere|impugnare|richiedere|promuovere|essere impugnat|essere annullat|esercitare)|"
                     r"possono (?:chiedere|domandare|agire|proporre|opporsi|ricorrere|esigere|pretendere|recedere|ottenere|"
                     r"impugnare|richiedere|promuovere|esercitare)|ha(?:nno)? diritto|ha(?:nno)? facolt|risarcimento|"
                     r"(?:e'|è|sono) tenut\w* al risarcimento|restituzion|e' null|è null|sono null|annullabil|si risolve|"
                     r"azione|impugnazion|opposizione|revoca|rescission|risoluzion|indennit)\w*", re.I)
_ECCEZIONI = re.compile(r"\b(?:salvo che|salvo il|salvi i|salve le|non si applica|non si applicano|non pu[oò]'? essere opposta|"
                        r"non e' ammess|non è ammess|in deroga|tranne che|non ha effetto|e' inefficace|è inefficace|"
                        r"sono inefficaci|non pu[oò]'? essere fatta valere|eccezione)\b", re.I)
_PENALE = re.compile(r"\b(?:e' punit|è punit|sono punit|si applica la pena|la pena e'|la pena è|e' punibile|è punibile|"
                     r"con la reclusione|con l'arresto|con la multa|con l'ammenda)", re.I)
_QUERELA = re.compile(r"\ba querela della persona offesa\b|\bpunibile a querela\b", re.I)
_DEFINIZIONE = re.compile(r"\b(?:e' il contratto|è il contratto|si intende|si intendono|si considera|si considerano|"
                          r"e' l'atto|è l'atto|e' la|è la|e' il|è il|sono quelli|chiunque|quando|se)\b", re.I)


def classifica(f: Frase) -> str | None:
    t = f.leggibile
    if _PENALE.search(t):
        return "presupposti"
    if _TERMINI.search(t):
        return "termini"
    if _GIUDICE.search(t) and _FORMA.search(t):
        return "giudice_rito"
    if _PROVE.search(t):
        return "prove_oneri"
    if _RIMEDI.search(t):
        return "rimedi"
    if _ECCEZIONI.search(t):
        return "eccezioni"
    if f.ordine == 0 or _DEFINIZIONE.search(t[:160]):
        return "presupposti"
    return None


ETICHETTA_NON_SINTESI = "Testo della norma, non sintesi dei presupposti"
# Frase che dà la nozione o i requisiti dell'istituto (definizione, fattispecie, oggetto, condizioni del diritto).
_NOZIONE = re.compile(r"\b(?:è|e') (?:il|la|l'|un|una) (?:contratto|atto|negozio|diritto|potere|facoltà|obbligo|"
                      r"procedimento|provvedimento|azione|domanda|ricorso)\b|\bsi intend\w+|\bsi consider\w+|\bconsiste\b|"
                      r"\bchiunque\b|\bha (?:per oggetto|diritto)\b|\bhanno diritto\b|\bsono (?:oggetto|soggett\w+|ammess\w+)\b|"
                      r"\bpu[oò]'? (?:chiedere|domandare|essere proposta|proporre)\b|\bsi applica(?:no)? (?:ai|alle|al|alla)\b|"
                      r"\bpresupposto\b|\brequisit\w+", re.I)
_ETICHETTE = {"presupposti": "Testo della norma", "termini": "Termine nel testo della norma",
              "giudice_rito": "Giudice e forma nel testo della norma", "prove_oneri": "Prova nel testo della norma",
              "rimedi": "Rimedio nel testo della norma", "eccezioni": "Limite o eccezione nel testo della norma"}


def voci_dal_testo(norme: list[str]) -> list[tuple[str, Punto, str, str]]:
    """(sezione, punto da verificare, etichetta, provenienza) per le frasi delle norme dell'istituto, nell'ordine degli
    articoli; al massimo ``MASSIMO_PER_SEZIONE`` per sezione."""
    from lex.harness.norme import NORME

    conteggi: dict[str, int] = {}
    out = []
    for chiave in norme:
        if chiave not in NORME:
            continue
        for f in frasi(chiave):
            sezione = classifica(f)
            if sezione is None or conteggi.get(sezione, 0) >= MASSIMO_PER_SEZIONE:
                continue
            a = ancora(f)
            if not a:
                continue
            etichetta = _ETICHETTE[sezione]
            if sezione == "presupposti" and _PENALE.search(f.leggibile):
                etichetta = "Fattispecie e pena nel testo della norma"
            elif sezione == "presupposti" and not _NOZIONE.search(f.leggibile[:200]):
                # Prima frase dell'articolo che non definisce l'istituto (tipico delle norme processuali).
                etichetta = ETICHETTA_NON_SINTESI
            if _QUERELA.search(f.leggibile):
                etichetta = "Condizione di procedibilità nel testo della norma"
            out.append((sezione, Punto(f.leggibile, [Rif(chiave, a)]), etichetta,
                        f"frase di {NORME[chiave].citazione} (norma di riferimento dell'istituto)"))
            conteggi[sezione] = conteggi.get(sezione, 0) + 1
    if not conteggi.get("presupposti"):
        # Nessuna frase d'apertura riconosciuta: la prima frase delle norme non già riportata in un'altra sezione.
        prese = {p.testo for _, p, _, _ in out}
        for chiave in norme:
            if chiave not in NORME:
                continue
            f = next((f for f in frasi(chiave) if f.leggibile not in prese and ancora(f)), None)
            if f:
                out.append(("presupposti", Punto(f.leggibile, [Rif(chiave, ancora(f))]), ETICHETTA_NON_SINTESI,
                            f"frase di {NORME[chiave].citazione} (norma di riferimento dell'istituto)"))
                break
    return out


def querela(norme: list[str]) -> bool:
    return any(_QUERELA.search(f.leggibile) for k in norme for f in frasi(k))


# --------------------------------------------------------------------------------------------- norme generali
# (sezione, chiave, frase esatta del testo vigente). Valgono solo dove la sezione dell'istituto resta vuota e si
# dichiarano come norma generale della materia, salvo disciplina speciale.
G = tuple[str, str, str]
_CIVILE_GIUDICE: tuple[G, ...] = (
    ("giudice_rito", "cpc:9", "Il tribunale e' competente per tutte le cause che non sono di competenza di altro giudice"),
    ("giudice_rito", "cpc:7", "Il giudice di pace e' competente per le cause relative a beni mobili di valore non superiore a "
                              "diecimila euro, quando dalla legge non sono attribuite alla competenza di altro giudice"),
    ("giudice_rito", "cpc:163", "La domanda si propone mediante citazione a comparire a udienza fissa"),
)
_PRESCRIZIONE: tuple[G, ...] = (
    ("termini", "cc:2934", "Ogni diritto si estingue per prescrizione, quando il titolare non lo esercita per il tempo "
                           "determinato dalla legge"),
    ("termini", "cc:2946", "Salvi i casi in cui la legge dispone diversamente, i diritti si estinguono per prescrizione con "
                           "il decorso di dieci anni"),
)
_INDISPONIBILI: tuple[G, ...] = (
    ("termini", "cc:2934", "Non sono soggetti alla prescrizione i diritti indisponibili e gli altri diritti indicati dalla legge"),
)
_TUTELA: tuple[G, ...] = (
    ("rimedi", "cc:2907", "Alla tutela giurisdizionale dei diritti provvede l'autorita' giudiziaria su domanda di parte"),
)
_PROCESSO_CIVILE: tuple[G, ...] = (
    ("termini", "cpc:152", "I termini stabiliti dalla legge sono ordinatori, tranne che la legge stessa li dichiari "
                           "espressamente perentori"),
    ("rimedi", "cpc:323", "I mezzi per impugnare le sentenze, oltre al regolamento di competenza nei casi previsti dalla legge, "
                          "sono: l'appello, il ricorso per cassazione, la revocazione e l'opposizione di terzo"),
    ("giudice_rito", "cpc:9", "Il tribunale e' competente per tutte le cause che non sono di competenza di altro giudice"),
)
_PENALE_REATI: tuple[G, ...] = (
    ("giudice_rito", "cpp:4", "Per determinare la competenza si ha riguardo alla pena stabilita dalla legge per ciascun reato "
                              "consumato o tentato"),
    ("giudice_rito", "cpp:6", "Il tribunale e' competente per i reati che non appartengono alla competenza della corte di assise"),
    ("termini", "cp:157", "La prescrizione estingue il reato decorso il tempo corrispondente al massimo della pena edittale "
                          "stabilita dalla legge e comunque un tempo non inferiore a sei anni se si tratta di delitto e a "
                          "quattro anni se si tratta di contravvenzione"),
    ("rimedi", "cp:185", "Ogni reato, che abbia cagionato un danno patrimoniale o non patrimoniale, obbliga al risarcimento il "
                         "colpevole"),
    ("rimedi", "cpp:74", "L'azione civile per le restituzioni e per il risarcimento del danno di cui all' articolo 185 del "
                         "codice penale puo' essere esercitata nel processo penale dal soggetto al quale il reato ha recato danno"),
)
_QUERELA_GENERALE: tuple[G, ...] = (
    ("termini", "cp:124", "il diritto di querela non puo' essere esercitato, decorsi tre mesi dal giorno della notizia del "
                          "fatto che costituisce il reato"),
    ("rimedi", "cp:120", "Ogni persona offesa da un reato per cui non debba procedersi d'ufficio o dietro richiesta o istanza "
                         "ha diritto di querela"),
)
_PROCESSO_PENALE: tuple[G, ...] = (
    ("termini", "cpp:173", "I termini si considerano stabiliti a pena di decadenza soltanto nei casi previsti dalla legge"),
    ("rimedi", "cpp:568", "La legge stabilisce i casi nei quali i provvedimenti del giudice sono soggetti a impugnazione e "
                          "determina il mezzo con cui possono essere impugnati"),
    ("giudice_rito", "cpp:4", "Per determinare la competenza si ha riguardo alla pena stabilita dalla legge per ciascun reato "
                              "consumato o tentato"),
)
_AMMINISTRATIVO: tuple[G, ...] = (
    ("giudice_rito", "cpa:7", "Sono devolute alla giurisdizione amministrativa le controversie, nelle quali si faccia questione "
                              "di interessi legittimi e, nelle particolari materie indicate dalla legge, di diritti soggettivi"),
    ("termini", "cpa:29", "L'azione di annullamento per violazione di legge, incompetenza ed eccesso di potere si propone nel "
                          "termine di decadenza di sessanta giorni"),
    ("rimedi", "cpa:29", "L'azione di annullamento per violazione di legge, incompetenza ed eccesso di potere si propone nel "
                         "termine di decadenza di sessanta giorni"),
)
_TRIBUTARIO: tuple[G, ...] = (
    ("giudice_rito", "dlgs546:2", "Appartengono alla giurisdizione tributaria tutte le controversie aventi ad oggetto i "
                                  "tributi di ogni genere e specie comunque denominati"),
    ("termini", "dlgs546:21", "Il ricorso deve essere proposto a pena di inammissibilita' entro sessanta giorni dalla data di "
                              "notificazione dell'atto impugnato"),
    ("rimedi", "dlgs546:19", "Il ricorso puo' essere proposto avverso"),
)
_LAVORO: tuple[G, ...] = (
    ("giudice_rito", "cpc:413", "Le controversie previste dall'articolo 409 sono in primo grado di competenza del tribunale in "
                                "funzione di giudice del lavoro"),
    ("rimedi", "cpc:414", "La domanda si propone con ricorso"),
    ("termini", "cc:2948", "gli interessi e, in generale, tutto cio' che deve pagarsi periodicamente ad anno o in termini piu' brevi"),
)
_PUBBLICO_IMPIEGO: tuple[G, ...] = (
    ("giudice_rito", "dlgs165:63", "Sono devolute al giudice ordinario, in funzione di giudice del lavoro, tutte le controversie "
                                   "relative ai rapporti di lavoro alle dipendenze delle pubbliche amministrazioni"),
    ("rimedi", "cpc:414", "La domanda si propone con ricorso"),
    ("termini", "cc:2948", "gli interessi e, in generale, tutto cio' che deve pagarsi periodicamente ad anno o in termini piu' brevi"),
)
_FAMIGLIA: tuple[G, ...] = (
    ("giudice_rito", "cpc:473bis", "Le disposizioni del presente titolo si applicano ai procedimenti relativi allo stato delle "
                                   "persone, ai minorenni e alle famiglie attribuiti alla competenza del tribunale ordinario, del "
                                   "giudice tutelare e del tribunale per i minorenni"),
    ("rimedi", "cpc:473bis12", "La domanda si propone con ricorso"),
)
_LOCAZIONI: tuple[G, ...] = (
    ("giudice_rito", "cpc:447bis", "Le controversie in materia di locazione e di comodato di immobili urbani e quelle di affitto "
                                   "di aziende sono disciplinate dagli articoli 414"),
    ("termini", "cc:2948", "le pigioni delle case, i fitti dei beni rustici e ogni altro corrispettivo di locazioni"),
)
_SOCIETA: tuple[G, ...] = (
    ("termini", "cc:2949", "Si prescrivono in cinque anni i diritti che derivano dai rapporti sociali, se la societa' e' "
                           "iscritta nel registro delle imprese"),
)
_ILLECITO: tuple[G, ...] = (
    ("termini", "cc:2947", "Il diritto al risarcimento del danno derivante da fatto illecito si prescrive in cinque anni dal "
                           "giorno in cui il fatto si e' verificato"),
)
_OBBLIGAZIONI: tuple[G, ...] = (
    ("rimedi", "cc:1218", "Il debitore che non esegue esattamente la prestazione dovuta e' tenuto al risarcimento del danno"),
)
_ESECUZIONE: tuple[G, ...] = (
    ("giudice_rito", "cpc:26", "Per l'esecuzione forzata su cose mobili o immobili è competente il giudice del luogo in cui le "
                               "cose si trovano"),
    ("rimedi", "cpc:615", "Quando si contesta il diritto della parte istante a procedere ad esecuzione forzata e questa non e' "
                          "ancora iniziata, si puo' proporre opposizione al precetto con citazione davanti al giudice competente"),
    ("termini", "cpc:152", "I termini stabiliti dalla legge sono ordinatori, tranne che la legge stessa li dichiari "
                           "espressamente perentori"),
)
_CRISI: tuple[G, ...] = (
    ("rimedi", "ccii:51", "Contro la sentenza del tribunale che pronuncia sull'omologazione del concordato preventivo, del piano "
                          "di ristrutturazione soggetto a omologazione o degli accordi di ristrutturazione oppure dispone "
                          "l'apertura della liquidazione giudiziale le parti possono proporre reclamo"),
    ("termini", "ccii:51", "Il reclamo e' proposto con ricorso da depositare nella cancelleria della corte di appello nel "
                           "termine di trenta giorni"),
)
_CRISI_GIUDICE: tuple[G, ...] = (
    ("giudice_rito", "ccii:27", "e' competente il tribunale nel cui circondario il debitore ha il centro degli interessi "
                                "principali"),
)
_IMMIGRAZIONE: tuple[G, ...] = (
    ("giudice_rito", "dlgs286:13", "Avverso il decreto di espulsione può essere presentato ricorso all'autorità giudiziaria "
                                   "ordinaria"),
)
_PRIVACY: tuple[G, ...] = (
    ("rimedi", "privacy:140bis", "l'interessato puo' proporre reclamo al Garante o ricorso dinanzi all'autorita' giudiziaria"),
    ("giudice_rito", "privacy:152", "sono attribuite all'autorita' giudiziaria ordinaria"),
)
_STRADA_SANZIONI: tuple[G, ...] = (
    ("rimedi", "dlgs285:203", "possono proporre ricorso al prefetto del luogo della commessa violazione"),
    ("termini", "dlgs285:203", "nel termine di giorni sessanta dalla contestazione o dalla notificazione"),
    ("giudice_rito", "dlgs285:204bis", "possono proporre opposizione davanti all'autorita' giudiziaria ordinaria"),
)
_BANCARIO: tuple[G, ...] = (
    ("rimedi", "tub:128bis", "I soggetti di cui all'articolo 115 aderiscono a sistemi di risoluzione stragiudiziale delle "
                             "controversie con la clientela"),
)

_CIVILI = ("contratti", "obbligazioni", "diritti reali e condominio", "successioni", "garanzie del credito", "persone ed enti",
           "consumatori", "bancario e finanziario", "società e impresa", "responsabilità civile", "possessorio",
           "prescrizione e decadenza", "locazioni", "stragiudiziale")
_PROCESSUALI_CIVILI = ("civile ordinario", "impugnazioni civili", "prove", "arbitrato", "cautelare e urgenza", "monitorio")


def _penale_di_parte_speciale(atto: str, norme: list[str]) -> bool:
    """Reati: codice penale dal libro II (art. 241 in poi) o norme penali di leggi speciali nella materia «penale»."""
    for k in norme:
        prefisso, numero = k.split(":", 1)
        if prefisso == "cp":
            m = re.match(r"\d+", numero)
            if m and int(m.group()) >= 241:
                return True
        elif prefisso not in ("cp",):
            return True
    return False


def generali(materia: str, norme: list[str]) -> tuple[G, ...]:
    """Le norme generali della materia dell'istituto (nell'ordine in cui si propongono)."""
    if materia == "penale":
        if not _penale_di_parte_speciale("cp", norme):
            return ()
        return _PENALE_REATI + (_QUERELA_GENERALE if querela(norme) else ())
    if materia == "procedura penale":
        return _PROCESSO_PENALE
    if materia == "amministrativo":
        return _AMMINISTRATIVO
    if materia == "tributario":
        return _TRIBUTARIO
    if materia == "lavoro":
        return _LAVORO
    if materia == "pubblico impiego":
        return _PUBBLICO_IMPIEGO
    if materia == "famiglia e minori":
        return _FAMIGLIA + _INDISPONIBILI
    if materia == "esecuzione":
        return _ESECUZIONE
    if materia == "crisi d'impresa e sovraindebitamento":
        return _CRISI + _CRISI_GIUDICE
    if materia == "immigrazione":
        return _IMMIGRAZIONE
    if materia == "privacy":
        return _PRIVACY + _CIVILE_GIUDICE[:1] + _PRESCRIZIONE
    if materia in ("violazioni amministrative", "circolazione stradale"):
        return _STRADA_SANZIONI
    if materia in _PROCESSUALI_CIVILI:
        return _PROCESSO_CIVILE
    if materia == "locazioni":
        return _LOCAZIONI + _TUTELA
    if materia == "responsabilità civile":
        return _CIVILE_GIUDICE + _ILLECITO + _TUTELA
    if materia == "società e impresa":
        return _CIVILE_GIUDICE + _SOCIETA + _PRESCRIZIONE + _TUTELA
    if materia == "bancario e finanziario":
        return _CIVILE_GIUDICE + _PRESCRIZIONE + _BANCARIO + _OBBLIGAZIONI
    if materia in ("contratti", "obbligazioni", "consumatori"):
        return _CIVILE_GIUDICE + _PRESCRIZIONE + _OBBLIGAZIONI
    if materia in _CIVILI:
        return _CIVILE_GIUDICE + _PRESCRIZIONE + _TUTELA
    return ()


def punti_generali(materia: str, norme: list[str], vuote: set[str]) -> list[tuple[str, Punto, str, str]]:
    from lex.harness.norme import NORME

    out = []
    for sezione, chiave, frase in generali(materia, norme):
        if sezione not in vuote or chiave not in NORME:
            continue
        testo = accenti(frase).rstrip(".") + "."
        out.append((sezione, Punto(testo, [Rif(chiave, frase)]), "Norma generale della materia",
                    f"{NORME[chiave].citazione}: norma generale della materia, salvo disciplina speciale dell'istituto"))
    return out


# --------------------------------------------------------------------------------------------- testo unico tributario
@lru_cache(maxsize=1)
def corrispondenze_tu175() -> dict[str, str]:
    """Articolo del d.lgs. 546/1992 → articolo del testo unico della giustizia tributaria che lo riprende, letto
    dall'indicazione della fonte scritta nel testo unico («( articolo 18 del decreto legislativo n. 546 del 1992 )»)."""
    from lex.harness.norme import NORME, testo_norma

    out: dict[str, str] = {}
    for chiave in NORME:
        if not chiave.startswith(("tu175:", "dlgs175:")):
            continue
        t = testo_norma(chiave)
        if t is None:
            continue
        for m in re.finditer(r"articol[oi]\s+([\d\-a-z ,e]+?)\s+del decreto legislativo n\.\s*546 del 1992", t.testo[:600]):
            for num in re.findall(r"\d+(?:-(?:bis|ter|quater))?", m.group(1)):
                out.setdefault(f"dlgs546:{num.replace('-', '')}", chiave)
    return out


ANCORA_DECORRENZA_TU = "Le disposizioni del presente testo unico si applicano dal"


def punti_testo_unico(norme: list[str]) -> list[tuple[str, Punto, str, str]]:
    """Per le norme del d.lgs. 546/1992 (processo tributario vigente) la sede futura nel testo unico, che si applica dal
    1° gennaio 2027 (art. 131 d.lgs. 175/2024, testo vigente)."""
    from lex.harness.norme import NORME

    decorrenza = next((k for k in ("tu175:131", "dlgs175:131") if k in NORME), "")
    if not decorrenza:
        return []
    mappa = corrispondenze_tu175()
    out = []
    for k in norme:
        tu = mappa.get(k)
        if not tu:
            continue
        num546 = re.sub(r"^(\d+)([a-z]+)$", r"\1-\2", k.split(":")[1])
        rubrica = f" («{NORME[tu].rubrica}»)" if NORME[tu].rubrica else ""
        testo = (f"Dal 1° gennaio 2027 la disciplina dell'art. {num546} d.lgs. 546/1992 è ripresa dall'"
                 f"{NORME[tu].citazione}{rubrica}; fino ad allora si applica il d.lgs. 546/1992.")
        out.append(("eccezioni", Punto(testo, [Rif(decorrenza, ANCORA_DECORRENZA_TU),
                                               Rif(tu, "del decreto legislativo n. 546 del 1992")]),
                    "Disciplina futura (testo unico della giustizia tributaria)",
                    "art. 131 d.lgs. 175/2024 (decorrenza) e articolo del testo unico che indica la fonte"))
    return out
