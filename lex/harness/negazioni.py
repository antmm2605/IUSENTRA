"""Istituti esclusi in modo esplicito da chi scrive: escono dai candidati del riconoscimento, da qualunque voce arrivino.

«Non voglio impugnare il licenziamento, chiedo solo le differenze», «non mi interessa la rateizzazione», «non è un
sinistro stradale», «nessun ricorso al TAR»: chi scrive esclude un istituto. Se Lex lo sceglie lo stesso (perché le
parole del testo lo nominano), sbaglia lo strumento proprio dove l'avvocato è stato chiaro. Questo modulo trova i tratti
negati del testo e gli istituti del catalogo il cui nome (o un suo sinonimo) cade lì dentro; la modalità S
(riconoscimento.py) li toglie dai candidati di vicini, regole e classificatore e rifà la scelta.

Prudenza, perché una negazione di fatto non è un'esclusione: «non mi ha pagato il TFR» racconta un fatto, non esclude il
TFR. Contano solo le formule della volontà o della qualificazione («non voglio», «non intendo», «non mi interessa», «non
chiedo», «non è», «non si tratta di», «nessun…»), e la parola già segnata come esclusa dalla normalizzazione («senza
querela», «non vogliamo fare causa»: normalizzazione.togli_negati). Un istituto nominato anche fuori dal tratto negato
non si esclude.
"""
from __future__ import annotations

import re

from .normalizzazione import PREFISSO_ESCLUSA
from .norme import piano

# La formula che esclude, seguita dalle parole di raccordo («fare», «un», «il», «più»…) prima dell'istituto.
_FORMULA = re.compile(
    r"\bnon (?:(?:e|era|sono|e stato|e stata) (?=(?:un|una|uno|il|la|lo|l|i|gli|le|del|della|di)\b)|si tratta di|parlo di|"
    r"parliamo di|voglio|vogliamo|vuole|vogliono|vorrei|vorremmo|"
    r"intendo|intende|intendiamo|intendono|chiedo|chiediamo|chiede|chiedono|cerco|cerchiamo|mi interessa|ci interessa|"
    r"gli interessa|le interessa|interessa|mi interessano|ci interessano|mi serve|ci serve|serve|ho intenzione di|"
    r"ha intenzione di|abbiamo intenzione di|penso a|pensiamo a|faro|faremo|e il caso di|e questione di|riguarda)\b"
    r"|\bnessun[oa]?\b|\bescludo\b|\bescludiamo\b|\bnon mi riferisco a\b"
    # Contrapposizione dopo la richiesta vera: «voglio i danni, non la querela».
    r"|(?<=[,;] )non(?= (?:la|il|lo|l|i|gli|le|un|una|uno)\b)")
_RACCORDO = r"(?:\s+(?:piu|proprio|affatto|davvero|ancora|assolutamente|fare|proporre|presentare|chiedere|avviare|aprire|" \
            r"impugnare|contestare|ricorrere|andare|un|una|uno|il|lo|la|l|i|gli|le|di|del|della|dei|delle|a|al|alla|ai|in|" \
            r"per|nel|nella|con|alcun\w*))*"
# Il tratto negato finisce alla fine dell'inciso o dove comincia la richiesta vera («…, voglio solo…», «…ma…»).
_FINE = re.compile(r"[,.;:?!\[]|\b(?:ma|pero|bensi|solo|soltanto|invece|anzi|voglio|vogliamo|chiedo|chiediamo|vorrei)\b")
PAROLE_DEL_TRATTO = 8


def _con_le_parole_escluse(t: str) -> str:
    """Il testo piano con le parole escluse dalla normalizzazione rimesse al loro posto, segnate con «#»."""
    return re.sub(PREFISSO_ESCLUSA + r"([a-z]+)", lambda m: "#" + m.group(1)[::-1], t)


def tratti_negati(testo: str) -> list[str]:
    """I tratti del testo (in minuscolo, senza accenti) che chi scrive esclude."""
    t = _con_le_parole_escluse(piano(testo))
    tratti: list[str] = []
    for m in re.finditer(_FORMULA.pattern + _RACCORDO, t):
        resto = t[m.end():]
        fine = _FINE.search(resto)
        tratto = " ".join((resto[:fine.start()] if fine else resto).split()[:PAROLE_DEL_TRATTO])
        if tratto:
            tratti.append(tratto)
    # Parole già escluse dalla normalizzazione: il loro tratto comincia dalla parola esclusa.
    for m in re.finditer(r"#([a-z]+)", t):
        resto = t[m.start() + 1:]
        fine = _FINE.search(resto)
        tratti.append(" ".join((resto[:fine.start()] if fine else resto).split()[:PAROLE_DEL_TRATTO]))
    return [x.replace("#", "") for x in tratti if x]


def _radici(testo: str) -> set[str]:
    return {w[:6] for w in re.findall(r"[a-z]+", testo)}


def esclusi(testo: str, regole, nomi, nomi_pieni=None, testa=None) -> frozenset[str]:
    """Le regole (fra ``regole``) che chi scrive esclude: un loro nome proprio (``nomi(regola)`` -> parole piene del nome
    senza le generiche) sta tutto in un tratto negato e non compare nel resto del testo."""
    tratti = tratti_negati(testo)
    if not tratti:
        return frozenset()
    t = _con_le_parole_escluse(piano(testo)).replace("#", "")
    # Le parentesi aggiunte dalla normalizzazione («[sinistro stradale]») ripetono le parole del testo: non contano.
    fuori = re.sub(r"\[[^\]]*\]", " ", t)
    for x in tratti:
        fuori = fuori.replace(x, " ")
    radici_fuori = _radici(fuori)
    nomi_pieni = nomi_pieni or nomi
    out: dict[str, int] = {}
    per_parola: dict[str, str] = {}          # regole escluse per la sola parola principale -> quella parola
    for tratto in tratti:
        radici = _radici(tratto)
        # Per ogni regola, il nome più lungo che sta tutto nel tratto.
        lunghezza: dict[str, int] = {}
        for regola in regole:
            for parole in nomi(regola):
                if parole and all(w[:6] in radici for w in parole):
                    lunghezza[regola] = max(lunghezza.get(regola, 0), len(set(w[:6] for w in parole)))
        if not lunghezza and testa is not None:
            # Il tratto nomina solo la parola principale di un istituto («non ci interessa lo sfratto»): escono gli
            # istituti il cui nome comincia da quella parola («sfratto per morosità», «sfratto per finita locazione»).
            piene = [w[:6] for w in re.findall(r"[a-z]+", tratto) if len(w) > 3]
            for regola in regole:
                principale = testa(regola)
                if principale and principale[:6] in piene[:2]:
                    lunghezza[regola] = 1
                    per_parola[regola] = principale[:6]
        if lunghezza:
            # Solo gli istituti nominati con più precisione: «impugnare il licenziamento» esclude l'impugnazione del
            # licenziamento, non ogni impugnazione.
            massimo = max(lunghezza.values())
            for r, n in lunghezza.items():
                if n == massimo:
                    out[r] = max(out.get(r, 0), n)

    def nominato_fuori(regola: str, quanto: int) -> bool:
        # Fuori dal tratto conta il nome completo, con l'azione («impugnare il licenziamento»): il solo fatto («mi hanno
        # licenziato») non riporta l'istituto escluso. Escluso per la parola principale («lo sfratto»), l'istituto torna
        # solo con un nome che contiene quella parola.
        parola = per_parola.get(regola)
        return any(p and len(set(w[:6] for w in p)) >= quanto and all(w[:6] in radici_fuori for w in p)
                   and (parola is None or parola in {w[:6] for w in p})
                   for p in nomi_pieni(regola))

    # Un istituto nominato anche fuori dai tratti negati, con un nome almeno altrettanto preciso, resta («dal giudice di
    # pace, non dal prefetto»: «prefetto» è anche sinonimo dell'opposizione al giudice di pace, che però è nominata).
    return frozenset(r for r, n in out.items() if not nominato_fuori(r, n))


def solo_negato(testo: str, radice: str) -> bool:
    """La parola (radice, sul testo piano) compare ed è sempre dentro un tratto negato: «non voglio impugnare il
    licenziamento» non è una domanda sul licenziamento."""
    t = _con_le_parole_escluse(piano(testo)).replace("#", "")
    if radice not in t:
        return False
    fuori = t
    for x in tratti_negati(testo):
        fuori = fuori.replace(x, " ")
    return radice not in fuori


def negato(testo: str, radice: str) -> bool:
    """La parola (radice, sul testo piano) compare in almeno un tratto negato."""
    return any(radice in x for x in tratti_negati(testo))


# Fatto negato («senza licenziamento», «non mi hanno licenziato», «non sono stato licenziato», «non c'è stato alcun
# sfratto»): il rimedio che presuppone quel fatto non c'entra, anche se la frase non è di volontà.
_FATTO_NEGATO = re.compile(
    r"\bsenza (?:alcun\w* |nessun\w* |il |lo |la |l |un |una |uno )?([a-z]+)|"
    r"\bnon (?:mi|ci|lo|la|li|le|gli) (?:hanno|ha) (?:mai |ancora )?([a-z]+(?:at|ut|it)[oaie])\b|"
    r"\bnon (?:sono|siamo|e|era) (?:mai |ancora )?stat[oaie] ([a-z]+(?:at|ut|it)[oaie])\b|"
    r"\bnon c e stat[oa] (?:alcun\w* |nessun\w* |un |una |uno |il |la )?([a-z]+)")
# Dopo il fatto, una qualificazione («per giusta causa», «a voce», «con preavviso») nega il modo, non il fatto.
_QUALIFICA = re.compile(r"\s+(?:per|con|a voce|in tronco|senza|perche|dopo|prima)\b")


def fatti_negati(testo: str) -> list[str]:
    """Le radici (sei lettere) dei fatti che il testo nega: «non mi hanno licenziato» -> «licenz»."""
    t = piano(testo)
    out = []
    for m in _FATTO_NEGATO.finditer(t):
        parola = next(g for g in m.groups() if g)
        if len(parola) < 5 or _QUALIFICA.match(t[m.end():]):
            continue
        out.append(parola[:6])
    return out


def esclusi_per_fatto_negato(testo: str, regole, nomi_ridotti) -> frozenset[str]:
    """Le regole il cui nome, tolte le parole generiche e le azioni, è il solo fatto negato («impugnazione del
    licenziamento» -> «licenziamento»), purché il fatto non sia anche affermato nel testo fuori dalla negazione."""
    radici = set(fatti_negati(testo))
    if not radici:
        return frozenset()
    t = piano(testo)
    fuori = _FATTO_NEGATO.sub(" ", t)
    affermati = {w[:6] for w in re.findall(r"[a-z]+", re.sub(r"\[[^\]]*\]", " ", fuori))}
    negati = radici - affermati
    if not negati:
        return frozenset()
    out = set()
    for regola in regole:
        for parole in nomi_ridotti(regola):
            if len(parole) == 1 and parole[0][:6] in negati:
                out.add(regola)
                break
    return frozenset(out)
