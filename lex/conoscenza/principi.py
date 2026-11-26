"""Principio di diritto di una pronuncia: la sola frase della Corte che afferma una regola sull'articolo citato.

Regola dell'avvocato (revisione giuridica, punto 4): nella giurisprudenza delle schede entrano solo i principi di
diritto, legati all'atto giusto. Non entrano il racconto dei fatti, lo svolgimento del processo, i motivi delle parti,
le intestazioni e i frammenti troncati. Se la pronuncia non contiene un principio leggibile, non entra: la sezione
resta vuota e lo dichiara.

Una frase è un principio quando, tutta intera (dal punto al punto):
- cita l'articolo con il SUO atto (l'espressione di ``citazioni.modello_citazione``: «art. 2043 c.c.», non un articolo
  con lo stesso numero di un'altra legge);
- contiene una formula con cui la Corte afferma una regola («principio di diritto», «questa Corte ha chiarito», «va
  ribadito», «costante orientamento», «deve ritenersi», oppure l'avvio tipico della massima «In tema di …»);
- non contiene formule di racconto (motivi di ricorso, difese, fatti, importi, tesi riferite al condizionale).

Il testo riportato è sempre letterale: una o più frasi intere della pronuncia, mai riscritte.
Solo libreria standard: il modulo è usato anche dal passo «leggi» di scripts/conoscenza_passaggi_pronunce.py.
"""
from __future__ import annotations

import re
import unicodedata

MINIMO, MASSIMO = 60, 1500


def piano(testo: str) -> str:
    """Minuscole senza accenti; apostrofi e virgolette diventano spazi («dell'art.» → «dell art.»)."""
    t = unicodedata.normalize("NFKD", testo or "")
    t = "".join(c for c in t if not unicodedata.combining(c)).lower()
    return re.sub(r"[’'`\u0091\u0092]", " ", t)


# Il punto chiude la frase se dopo viene una maiuscola seguita da minuscole e prima non c'è un'abbreviazione («art.»,
# «n.», «Sez.», «Cass.», una lettera sola come in «c.p.c.» o «P.M.»). Dopo «c.c.» o «civ.» la frase può finire.
_ABBREVIAZIONI = ("art", "artt", "n", "nn", "sez", "cfr", "cass", "sent", "ord", "lett", "co", "pag", "ss", "lgs", "cod",
                  "proc", "un", "cit", "es", "rv", "disp", "att", "reg", "ecc", "segg", "seg", "est", "pres", "rel")
_NON_ABBREVIAZIONE = "".join(rf"(?<!(?i:\b{a}))" for a in _ABBREVIAZIONI) + r"(?<!\b[A-Za-z])"
_CONFINE = re.compile(_NON_ABBREVIAZIONE + r"[.](?=[»”\"]?\s*[«“\"(]?[A-ZÀÈÉ][a-zàèéìòù’'])"
                      r"|(?<=[a-zàèéìòù)][.])(?=\s*(?:[A-Z]{2,}|È)\b)")
# I codici chiudono la frase quando dopo viene una maiuscola: «… dall'art. 2043 c.c. La Corte …».
# Numero di paragrafo della motivazione («… posteriore". 1.2 La Quinta Sezione …», «… materia.24. Il motivo …»).
_CONFINE_PARAGRAFO = re.compile(r"(?<=[a-zàèéìòù)»”\"][.])\s*(?=\d{1,2}(?:\.\d{1,2})*\.?\s?[-–—]?\s*[A-ZÀÈÉ«“\"])"
                                r"|(?<=[a-zàèéìòù)][.][»”\"])\s*(?=\d{1,2}(?:\.\d{1,2})*\.?\s?[-–—]?\s*[A-ZÀÈÉ])")
_CONFINE_CODICE = re.compile(r"(?i:\bc\.\s?c|\bc\.\s?p\.\s?c|\bc\.\s?p\.\s?p|\bc\.\s?p\.\s?a|\bc\.\s?p|\bcod\.\s?civ|\bcod\.\s?pen|"
                             r"\bproc\.\s?civ|\bproc\.\s?pen)[.](?=\s*[«“\"]?[A-ZÀÈÉ][a-zàèéìòù’'])")


def confini(testo: str) -> list[int]:
    """Posizioni (dopo il punto) in cui finisce una frase."""
    return sorted({m.end() for m in _CONFINE.finditer(testo)} | {m.end() for m in _CONFINE_CODICE.finditer(testo)}
                  | {m.end() for m in _CONFINE_PARAGRAFO.finditer(testo)})


FORMULA = re.compile(
    r"\bprincipio di diritto\b|"
    r"\b(?:va|vanno|deve essere|devono essere)\s?(?:qui |quindi |pertanto |dunque |anzitutto |al riguardo |percio )?(?:affermat|ribadit|enunciat)|"
    r"\b(?:costante|consolidat\w*|pacific\w*|univoc\w*|ferm\w) ?(?:orientament|giurisprudenz|insegnament|indirizz)|"
    r"\b(?:orientament|indirizz|giurisprudenz|insegnament)\w* ?(?:ormai )?(?:costante|consolidat|pacific|di ?legittimita|"
    r"di ?quest[ae] ?(?:suprema ?)?corte|costituzionale)|"
    r"\bquesta ?(?:suprema ?)?corte ?(?:ha|afferma)\s?(?:gia |piu volte |ripetutamente |costantemente |reiteratamente |da tempo |ormai |infatti )*"
    r"(?:affermato|chiarito|precisato|statuito|ritenuto|stabilito|insegnato|sottolineato|rilevato|riconosciuto|escluso|ammesso|con)|"
    r"\bsezioni ?unite\b[^.]{0,120}\b(?:hanno|ha) (?:gia |infatti )?(?:affermato|chiarito|precisato|statuito|ritenuto|stabilito|"
    r"risolto|composto|ribadito|enunciato)|"
    r"\bdeve (?:quindi |pertanto |dunque |percio )?(?:affermarsi|ritenersi)\b|\bdiritto vivente\b|\bius receptum\b|"
    r"\be principio (?:consolidato|pacifico|costante|generale|acquisito)")
_AVVIO_MASSIMA = re.compile(r"^[«“\"]?in (?:tema|materia) di\b")

RACCONTO = re.compile(
    # motivi e difese delle parti
    r"\bha dedotto\b|\bdeduce\b|\bdeducono\b|\blamenta\b|\blamentano\b|\bespone\b|\briferisce\b|\bpremette\b|\bha proposto\b|"
    r"\bsostiene\b|\bsostengono\b|\bassume che\b|\bdenuncia\b|\bdenunciano\b|\bcensura\b|\bcensurano\b|\bad avviso\b|"
    r"\brimettente\b|\bremittente\b|\bdenunciat[ao]\b|\bpredett\w+|\ba quo\b|\brammenta\b|\binvoca\b|\bricostruisce\b|\bsi duole\b|\bqualora questa corte\b|"
    r"\bdifesa (?:dello stato|erariale)\b|\bavvocatura\b|\binterveniente\b|\b(?:contro)?ricorrent\w+|\bappellant\w+|"
    r"\bresistent\w+|\bcon il (?:primo|secondo|terzo|quarto|quinto|sesto|settimo|\w+ ed ultimo) motivo\b|\bmotiv[oi] di (?:ricorso|appello|gravame)\b|"
    r"\bi (?:due|tre|quattro) motivi\b|\bviolazione (?:e|e/o|o|ovvero) falsa applicazione\b|\bviolazione (?:dell art|degli artt)\b|"
    r"\bomess[ao] (?:esame|pronuncia|motivazione)\b|"
    # questione di costituzionalità riferita o dichiarata inammissibile: non è una regola sull'istituto
    r"\bquestion[ei] di legittimita costituzionale\b|\binammissibil\w+|\bnorma (?:censurata|impugnata|denunciata)\b|"
    r"\bimpugnat[oaie]\b|\bin riferimento a(?:ll|gli) art\w*\b|"
    # decisioni dei giudici del caso
    r"\b(?:aveva|avevano|ha|hanno) (?:annullato|considerato|rigettato|accolto|confermato|respinto|condannato|dichiarato|"
    r"correttamente|erroneamente)\b|\bgiudic[ei] di (?:primo|secondo) grado\b|\bcorte d[i ] ?appello\b|\bcgt\b|"
    r"\bil collegio\b|\bla sentenza e in linea\b|\bil motivo e\b|"
    r"\b(?:disposizion[ei]|norm[ae]) censurat[ae]\b|\bcensurat[oaie] dal\b|\b[a-z]{4,}erebbe(?:ro)?\b|"
    # svolgimento del processo e fatti
    r"\bsvolgimento del processo\b|\bfatti di causa\b|\britenuto in fatto\b|\brilevato che\b|\bnel caso di specie\b|\bnel caso in esame\b|\bp\.?\s?q\.?\s?m\b|\bnon vi e luogo\b|\bspese (?:di lite|del giudizio|sostenute|processuali)\b|\bmanifesta infondatezza\b|\bprende le mosse\b|"
    r"\bnella specie\b|\bnella fattispecie in esame\b|\bodiern\w+\b|\bgiudice di rinvio\b|\bsentenza impugnata\b|"
    r"\bcorte (?:territoriale|di merito|distrettuale|d appello ha)\b|\btribunale ha\b|"
    r"\b(?:affermo|propose|proposero|rigetto|accolse|condanno|dichiaro|osservo|ritenne|costitui|costituirono|costituitosi|"
    r"costituitasi|convenne|convenuto in giudizio|chiese|chiesero|eccepi|dedusse|impugno|notifico|conveniva|chiedeva|"
    r"lamentava|deduceva)\b|"
    # tesi riferite (condizionale) e dati del caso
    r"\b(?:sarebbe|sarebbero|avrebbe|avrebbero|dovrebbe|dovrebbero|potrebbe|potrebbero|risulterebbe|violerebbe|"
    r"contrasterebbe|tratterebbe|determinerebbe|comporterebbe)\b|\b(?:sig|sigg|dott|avv)\b[.]|\b(?:euro|eur)\s?\d|"
    r"\bs[.]?p[.]?a\b|\bs[.]?r[.]?l\b|\bs[.]?n[.]?c\b|"
    # intestazioni
    r"\bha pronunciato la seguente\b|\bnel giudizio di legittimita costituzionale\b|\bpromoss[oi] (?:dal|con)\b|"
    r"\biscritt[ae] al n\b|\bregistro ordinanze\b|\bgazzetta ufficiale\b")
_IMPORTI = re.compile(r"[€]\s?\d|\b\d{1,3}(?:\.\d{3})+,\d{2}\b")
_CODA_ABBREVIATA = re.compile(r"(?:\b(?:" + "|".join(_ABBREVIAZIONI) + r")|\b[a-z])[.]\s*$", re.I)

CONTROVERSA = re.compile(r"\bcontrasto (?:di giurisprudenza|giurisprudenziale|interpretativo|(?:tra|fra) le sezioni|insorto)\b|"
                         r"\b(?:composto|risolto|risolvendo|componendo|superando) il (?:precedente )?(?:contrasto|diverso ?orientamento)\b|"
                         r"\bquestione (?:interpretativa|controversa|di massima|rimessa)\b|\brimess\w+ alle sezioni ?unite\b|"
                         r"\bdubbi\w* interpretativ\w+|\borientamento (?:minoritario|contrario|opposto)\b")


def e_principio(frase: str, *, massima: bool = False) -> bool:
    """La frase intera afferma una regola e non racconta. La massima è già un principio: le si chiede solo di non
    essere un'intestazione o un racconto."""
    if not MINIMO <= len(frase) <= MASSIMO or _CODA_ABBREVIATA.search(frase) or _IMPORTI.search(frase):
        return False
    t = piano(frase)
    if RACCONTO.search(t) or re.match(r"(?:cost|cedu|cod|civ|pen|proc)\b", t):
        return False
    if "nella parte in cui" in t and "illegittim" not in t:      # quesito di costituzionalità, non regola
        return False
    return massima or bool(FORMULA.search(t) or _AVVIO_MASSIMA.search(t))


def e_controversa(frase: str) -> bool:
    """Il principio risolve o dichiara una questione controversa (contrasto, rimessione alle Sezioni Unite)."""
    return bool(CONTROVERSA.search(piano(frase)))


def _frasi(testo: str) -> list[tuple[int, int]]:
    tagli = [0] + confini(testo) + [len(testo)]
    return [(a, b) for a, b in zip(tagli, tagli[1:]) if testo[a:b].strip()]


def principio(testo: str, modello: str | None, *, massima: bool = False, intero: bool = True, tema: str = "") -> str:
    """Il principio di diritto che cita l'articolo (``modello``: espressione di ``modello_citazione``), letterale.

    ``intero=False`` quando ``testo`` è un passaggio ritagliato: la prima e l'ultima frase possono essere troncate e si
    usano solo se il ritaglio comincia e finisce su un confine di frase.
    Fra più frasi valide vince quella che dichiara il «principio di diritto»; poi la prima.
    ``tema``: espressione che la frase deve contenere (questioni mirate, es. il giudicato implicito sull'art. 37 c.p.c.).
    """
    testo = " ".join((testo or "").split())
    if not testo or not modello:
        return ""
    frasi = _frasi(testo)
    scelte: list[str] = []
    for m in re.finditer(modello, testo, re.I):
        i = next((n for n, (a, b) in enumerate(frasi) if a <= m.start() < b), None)
        if i is None:
            continue
        a, b = frasi[i]
        if m.end() > b:          # la citazione scavalca un confine sbagliato («cod. proc. Civ.»): frase non affidabile
            continue
        if not intero:
            if i == 0 and not re.match(r"\s*[«“\"]?[A-ZÀÈÉ][a-zàèéìòù’']", testo):
                continue
            if i == len(frasi) - 1 and not re.search(r"[a-zàèéìòù)»”\"]{2}[.][»”\"]?\s*$", testo):
                continue
        frase = re.sub(r"^\d{1,2}(?:\.\d{1,2})*\.?\s?[-–—]?\s*(?=[A-ZÀÈÉ«“\"])", "", testo[a:b].strip())
        candidate = [frase]
        if i and (i > 1 or intero or re.match(r"\s*[«“\"]?[A-ZÀÈÉ][a-zàèéìòù’']", testo)):
            # «Questa Corte ha già affermato che:» + la frase fra virgolette che segue.
            prima = testo[frasi[i - 1][0]:frasi[i - 1][1]].strip()
            if frase[:1] in "«“\"" or prima.endswith(":"):
                candidate.append(prima + " " + frase)
        for c in candidate:
            if e_principio(c, massima=massima) and c not in scelte and (not tema or re.search(tema, c, re.I)):
                scelte.append(c)
                break
    if not scelte:
        return ""
    return next((c for c in scelte if "principio di diritto" in piano(c)), scelte[0])
