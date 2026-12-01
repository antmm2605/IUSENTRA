"""Quale calcolatore serve alla domanda e con quali campi, anche quando l'avvocato descrive la situazione.

Precedenza al calcolo: se la domanda chiede «entro quando», «quanto», «a quanto ammonta», «spetta», «quando scade»,
«si prescrive»… e descrive una situazione che un calcolatore risolve (``usi_calcolatori.USI``), il calcolo prevale sui
dati dello studio («sentenza notificata», «scade», «udienza» non bastano a mandare la domanda allo scadenziario o alle
ricevute). Una domanda sui dati dello studio («abbiamo», «nostro», «nel fascicolo», «in agenda») senza date né importi
non è un calcolo.
"""
from __future__ import annotations

import re
from functools import lru_cache

from . import estrazione as ex
from .mappa import mappa
from .negazioni import senza_negati
from .usi_calcolatori import CAMPI_DA_USO, GEMELLI, INSIEME_SI_CHIEDE, NOMI_PROPRI, NOMI_SOLO_SENZA, PERIFRASI_CEDOLARE_NUDA, USI

RICHIESTA_DI_CALCOLO = re.compile(
    r"\be prescritt\w*|\bsi e prescritt\w*|\bsono (?:gia )?prescritt\w*|\bsi sono prescritt\w*|caduto in prescrizione|ancora in tempo|(?:si puo|posso|possiamo|puo) ancora|\bcalcol\w*|\bquant[oaie]\b|a quanto ammont\w*|entro quando|(?:ultimo )?giorno utile|\bultimo giorno per\b|termine ultimo|\btermine (?:per|di)\b|\btermine\s*\?|quanto tempo|entro che (?:data|giorno)|fino a quando|quando scade|"
    r"quando (?:si )?(?:prescrive|perfeziona|matura)|\bscade\b|\bscadono\b|\bspett\w*\b|devo pagare|\bcosta\b|\bcostano\b|"
    r"\bverific\w*|\bstima\w*|\bdetermin\w*|\brivaluta\w*|\bscorpor\w*|in tempo per|sono ancora in tempo|e usurari\w*|"
    r"supera la soglia|che grado|chi eredita|\bcompetent\w*|\be obbligatori\w*|serve (?:la|il) (?:mediazione|negoziazione)|"
    r"\btabell\w*|\bentro\s*\?|\bentro (?:il|quale|che)\b|\bscadenza\s*\w*\s*\?|\bconvien\w*|\bha diritto|\brientr\w* (?:nel|nei|nella)|vuole sapere se|chiede se|\btermine (?:lungo|breve)\b|"
    r"\bmi fai (?:il )?(?:calcolo|conto)|\bfammi (?:il )?(?:calcolo|conto)|\bconteggi\w*|a quanto (?:si riduce|arriva)|che pena|quale pena|come si (?:liquid|calcol)\w*")
DATI_DELLO_STUDIO = re.compile(
    r"\babbiamo\b|\bnostr\w|\blo studio\b|nello scadenziario|\bin agenda\b|nel fascicolo|quest[oa] (?:incarico|pratica|causa|fascicolo)|"
    r"del cliente|ricevut\w* (?:e )?(?:arrivat|ricevut)|e arrivat\w*|sono arrivat\w*|abbiamo ricevut")


def _numeri_o_date(t: str) -> bool:
    return bool(ex.date_it(t) or ex.importi(t) or ex.percentuali(t) or re.search(
        r"\b\d{1,3}(?:\.\d{3})+\b|\b\d+ (?:anni|mesi|giorni|punti|figli|vacazioni)\b|\b(?:nel|del|dal) (?:19|20)\d{2}\b", t))


@lru_cache(maxsize=1)
def _usi_compilati() -> tuple[tuple[str, int, re.Pattern[str]], ...]:
    calcolatori = mappa()["calcolatori"]
    return tuple((i, p, re.compile(e)) for i, p, e in USI if i in calcolatori)


def punteggi_usi(t: str) -> dict[str, int]:
    """Per ogni calcolatore il peso dell'uso più specifico riconosciuto (non la somma: tre usi generici non battono un uso
    specifico come «interessi con acconti»); a parità di peso conta quanti usi corrispondono (decimi)."""
    pesi: dict[str, int] = {}
    quanti: dict[str, int] = {}
    for ident, peso, schema in _usi_compilati():
        if schema.search(t):
            pesi[ident] = max(pesi.get(ident, 0), peso)
            quanti[ident] = quanti.get(ident, 0) + 1
    return {i: pesi[i] * 10 + min(quanti[i], 9) for i in pesi}


# Calcolatori dei termini e della procedura: si scelgono solo fra quelli del rito della domanda.
PROCEDURALI = frozenset({"impugnazioni", "termini_processuali", "termini_penali", "indagini_preliminari", "custodia_cautelare",
                         "custodia_durata", "improcedibilita_penale", "competenza_valore", "perfezionamento_notifica",
                         "prescrizione", "prescrizione_penale", "procedibilita_adr", "impugnazione_licenziamento",
                         "deposito_ricorso_cassazione", "controricorso_cassazione"})
AMMESSI_PER_RITO = {
    "penale": {"termini_penali", "indagini_preliminari", "custodia_cautelare", "custodia_durata", "improcedibilita_penale",
               "prescrizione_penale", "perfezionamento_notifica"},
    "sanzioni": {"termini_processuali", "perfezionamento_notifica"},
    "condominio": {"termini_processuali", "perfezionamento_notifica", "procedibilita_adr"},
    "tributario": {"termini_processuali", "perfezionamento_notifica"},
    "amministrativo": {"termini_processuali", "perfezionamento_notifica"},
    "lavoro": {"impugnazioni", "termini_processuali", "perfezionamento_notifica", "prescrizione", "procedibilita_adr",
               "impugnazione_licenziamento", "deposito_ricorso_cassazione", "controricorso_cassazione"},
}
PREDEFINITO_PER_RITO = {"penale": "termini_penali", "sanzioni": "termini_processuali", "condominio": "termini_processuali",
                        "tributario": "termini_processuali", "amministrativo": "termini_processuali", "lavoro": "impugnazioni"}
_DOMANDA_DI_TERMINE = re.compile(r"entro quando|quando scade|\btermin\w*|\bscad\w*|giorno utile|fino a quando|"
                                 r"\bimpugn\w*|\bappell\w*|\bricors\w*|\bopposizion\w*|\boppor\w*|in tempo")


def _secondo_il_rito(t: str, ordinati: list[tuple[str, int]]) -> str | None:
    """Il calcolatore procedurale ammesso dal rito; None se il rito non è detto o la domanda non è di termini."""
    r = ex.rito(t)
    if not r or not ordinati or not (ordinati[0][0] in PROCEDURALI or _DOMANDA_DI_TERMINE.search(t)):
        return None
    if ordinati[0][0] not in PROCEDURALI:
        # Una domanda di termine («entro quando», «quando scade») con un rito detto resta un calcolo di termini.
        if re.search(r"entro quando|quando scade|giorno utile|fino a quando|\btermine (?:per|di)\b|quanto tempo", t):
            return next((i for i, _ in ordinati if i in AMMESSI_PER_RITO[r]), PREDEFINITO_PER_RITO[r])
        # Un atto del rito notificato o ricevuto che si vuole impugnare («ricorso contro l'avviso di accertamento IRPEF
        # ricevuto il …»): il calcolo è il termine, non l'imposta nominata nell'atto.
        if (ordinati[0][1] < 40 and re.search(r"\bimpugn\w*|\bricors\w*|\bopposizion\w*|\boppor\w*|\bappell\w*|\bcontestar\w*", t)
                and re.search(r"notificat\w*|ricevut\w*|consegnat\w*|\b\d{1,2}/\d{1,2}/\d{4}\b", t) and not re.search(r"\bquant[oaie]\b", t)):
            return next((i for i, _ in ordinati if i in AMMESSI_PER_RITO[r]), PREDEFINITO_PER_RITO[r])
        return ordinati[0][0]
    ammessi = AMMESSI_PER_RITO[r]
    for ident, _ in ordinati:
        if ident in ammessi:
            return ident
    return PREDEFINITO_PER_RITO[r] if _DOMANDA_DI_TERMINE.search(t) else None


# Regimi fiscali che la domanda può mettere a confronto: parola che li nomina → calcolatore.
_REGIMI = (("cedolare_secca", r"(?:(?:la |alla |per la |della |l'|all'|per l'|il |al |per il |un |una )?(?:cedolare(?: secca)?|" + PERIFRASI_CEDOLARE_NUDA + r"))"),
           ("irpef", r"(?:l'|all'|per l'|dell')?irpef(?: ordinaria)?|(?:il |al |per il )?regime ordinario|(?:la |alla )?tassazione ordinaria"))
_VERSO = r"(?:convien\w*|converrebbe|meglio|passare|passo|passiamo|passaggio|optare|opto|opzione|scegliere|scelgo|aderire|tornare|rientrare|applicare)"


def _regime_verso_cui(t: str, candidati: list[str]) -> str:
    """Con due regimi fiscali fra i candidati: quello verso cui la domanda chiede di passare («conviene la cedolare?»,
    «passare all'IRPEF?»); vuoto se la domanda non lo dice o li nomina entrambi come destinazione."""
    regimi = [(i, e) for i, e in _REGIMI if i in candidati]
    if len(regimi) < 2:
        return ""
    # «L'IRPEF o la cedolare?», «tra IRPEF e cedolare»: i due regimi messi in alternativa, nessuna destinazione.
    (_, a), (_, b) = regimi[0], regimi[1]
    if re.search(r"(?:" + a + r")\W+(?:o|oppure|e|vs|contro|rispetto a(?:lla|ll')?)\W+(?:" + b + r")|(?:" + b + r")\W+(?:o|oppure|e|vs|contro|rispetto a(?:lla|ll')?)\W+(?:" + a + r")", t):
        return ""
    verso = [i for i, e in regimi if re.search(_VERSO + r"\W+(?:\w+\W+){0,3}?" + r"(?:" + e + r")(?!\w)", t)]
    return verso[0] if len(verso) == 1 else ""


_CAMBIO = (r"\b(?:convien\w*|converrebbe|meglio|passare|passo|passiamo|passaggio|optare|opto|opzione|scegliere|scelgo|aderire|"
           r"tornare|rientrare|cambiare|cambio|alternativ\w*|in alternativa)\b")


def _cambio_di_regime_incerto(t: str, candidati: list[str]) -> tuple[str, ...]:
    """I due regimi da proporre se la domanda chiede un cambio di regime e riconosce un solo regime, non come
    destinazione («ho l'IRPEF sui canoni, conviene il regime agevolato?»); vuota altrimenti."""
    regimi = [(i, e) for i, e in _REGIMI if i in candidati]
    if len(regimi) != 1 or not re.search(_CAMBIO, t):
        return ()
    ident, e = regimi[0]
    if re.search(_VERSO + r"\W+(?:\w+\W+){0,3}?(?:" + e + r")", t) or re.search(r"\b(?:opzione|optare|opto|scelta)\W+(?:per\W+)?(?:l'|dell')?(?:art|articolo)", t):
        return ()  # il regime riconosciuto è la destinazione («conviene la cedolare», «opzione dell'art. 3»)
    return tuple(i for i, _ in _REGIMI)


def nomi_propri(t: str) -> set[str]:
    """I calcolatori il cui nome proprio è nella domanda; fra nomi sovrapposti resta il più lungo."""
    trovati = []
    for ident, schema in _NOMI_COMPILATI():
        for m in schema.finditer(t):
            trovati.append((m.start(), m.end(), ident))
    tenuti = {i for a, b, i in trovati
              if not any(a2 <= a and b <= b2 and (b2 - a2) > (b - a) and i2 != i for a2, b2, i2 in trovati)}
    return {i for i in tenuti if not (i in NOMI_SOLO_SENZA and re.search(NOMI_SOLO_SENZA[i], t))}


@lru_cache(maxsize=1)
def _NOMI_COMPILATI() -> tuple[tuple[str, re.Pattern[str]], ...]:
    calcolatori = mappa()["calcolatori"]
    return tuple((i, re.compile(e)) for i, e in NOMI_PROPRI.items() if i in calcolatori)


def _forti_piu_specifici(t: str, nomi: set[str]) -> set[str]:
    """I calcolatori con un segnale forte: il nome proprio (già senza i nomi contenuti in uno più lungo) o un uso di peso 4."""
    forti = set(nomi) | {i for i, p in punteggi_usi(t).items() if p >= 40}  # (gli esclusi si tolgono in _scelta)
    # Il contesto che dice che il calcolo è un altro toglie forza anche all'uso («TFR non pagato» è il credito di lavoro).
    return {i for i in forti if not (i in NOMI_SOLO_SENZA and re.search(NOMI_SOLO_SENZA[i], t))}


def _gemelli_di(ident: str) -> set[str]:
    return {g for gruppo in GEMELLI if ident in gruppo for g in gruppo} - {ident}


def _gemelli_presenti(ident: str, punteggi: dict[str, int], nomi: set[str]) -> list[str]:
    """I gemelli di ``ident`` richiamati anche loro dalla domanda (un uso o il nome)."""
    return sorted(g for g in _gemelli_di(ident) if g in punteggi or g in nomi)


def _incerti(ordinati: list[tuple[str, int]]) -> list[str]:
    """I calcolatori dello stesso livello di peso del primo, se sono più di uno (la regola allora non sceglie)."""
    if not ordinati:
        return []
    livello = ordinati[0][1] // 10
    stessi = [i for i, p in ordinati if p // 10 == livello]
    return stessi if len(stessi) > 1 else []


def candidati_incerti(domanda: str) -> list[str]:
    """I calcolatori fra cui la domanda di calcolo non decide (da proporre all'avvocato); vuota se il calcolatore è
    univoco, se la domanda non è un calcolo o se chiede i dati dello studio."""
    return [i for i in _scelta(domanda)[1] if i != DEROGA_SENZA_GEMELLI and _conforme_al_rito(i, domanda) == i]


@lru_cache(maxsize=512)
def _scelta(domanda: str) -> tuple[str, tuple[str, ...]]:
    """Il calcolatore che la domanda chiede; vuoto se non è un calcolo o se due calcolatori si equivalgono.
    Per i termini prima si riconosce il rito (penale, lavoro, condominio, tributario, amministrativo, sanzioni) e si
    sceglie solo fra i calcolatori di quel rito: un appello penale non è un appello civile."""

    t = ex.normalizza(domanda)
    chiede = bool(RICHIESTA_DI_CALCOLO.search(t))
    dati = _numeri_o_date(t)
    # Quanto si DEVE per legge, o entro quando: decide il calcolatore. Il dato dello studio vale solo se si chiede che cosa
    # è stato registrato, pagato, incassato o emesso.
    dovuto = re.search(r"quanto (?:si |devo |dobbiamo |deve |devono )?(?:deve|dovr\w*|versare|pagare|chiedere|spetta|costa)|"
                       r"per legge|\bdovut\w*|\bspett\w*|entro quando|quando scade|\btermine\b|giorno utile|"
                       r"\bminimo\b|\bmassimo\b|parametri|a quanto ammont|\bcalcol\w*|in ritardo|di ritardo|\btardi\b|ridurre (?:la )?sanzion\w*|tardiv\w*|regolarizz\w*|"
                       r"cosa comporta|quanto (?:prender\w*|gli spetta|le spetta|mi spetta)|quanto si paga|quanto costa|devo pagare|"
                       # i verbi del ricevere: quanto prende, riceve, incassa, porta a casa, gli danno
                       r"quanto (?:\w+ )?(?:prend\w*|ricev\w*|incass\w*|porta a casa|gli dann\w*|le dann\w*|mi dann\w*|(?:gli |le |mi )?verr\w*)|"
                       r"(?:si puo|posso|possiamo|puo) ancora|in piu\b|in regola|"
                       # «ha ricevuto una cartella di 8 anni fa, è prescritta?»: si chiede se il diritto è estinto, non che
                       # cosa è stato ricevuto
                       r"\b(?:e|sia|sono|siano) (?:gia )?prescritt\w*|si prescriv\w*|caduto in prescrizione", t)
    # «Non hanno pagato», «non mi hanno versato»: la negazione dice che il credito è dovuto, non che è registrato.
    t_reg = re.sub(r"\bnon (?:(?:mi|ci|gli|le|ti|vi|lo|la|li) )?(?:(?:ha|hanno|abbiamo|ho|avete|e|sono) )?(?:(?:mai|ancora|gia) )?"
                   r"(?:stat\w* )?(?:pagat|versat|incassat|registrat|emess|fatturat|saldat|ricevut|corrispost|anticipat|dat)\w*", " ", t)
    registrato = re.search(r"(?:ha|hanno|abbiamo|risulta|(?:e|sono) (?:gia )?stat\w*) (?:gia |gia' )?(?:pagat|versat|incassat|registrat|emess|fatturat|"
                           r"saldat|ricevut)\w*|(?:pagat|incassat|registrat|emess|fatturat)\w* (?:dal cliente|nel fascicolo|in contabilita)", t_reg)
    # Un uso che nomina l'istituto da calcolare (ravvedimento, TFR…) vale anche se la domanda parla del cliente o di un
    # pagamento in ritardo: «il cliente ha pagato in ritardo la cartella: ravvedimento?» è un calcolo.
    # Il verbo e il suo tempo decidono: passato o registrato → contabilità del fascicolo; dovuto → calcolatore.
    gia_registrato = re.search(r"\bgia (?:pagat|versat|incassat|emess|registrat|fatturat|saldat)\w*|\brisulta\w* (?:pagat|versat|incassat|emess|registrat|saldat)|\brisulta\w*|(?:abbiamo|ho|ha|hanno|avete) (?:gia )?(?:pagat|versat|emess|incassat|registrat|"
                               r"fatturat|saldat|anticipat)\w*|(?:e|sono) (?:gia )?stat\w* (?:pagat|versat|incassat|emess|registrat|saldat)\w*", t_reg)
    istituto_nominato = (not gia_registrato or dovuto) and any(p >= 40 for p in punteggi_usi(t).values())
    if (registrato or gia_registrato) and not dovuto and not istituto_nominato:
        return "", ()
    if DATI_DELLO_STUDIO.search(t) and not dati and not dovuto and not istituto_nominato:
        return "", ()
    if re.search(r"\bcalcol\w*|mi fai il calcolo", t):  # «calcola <nome del calcolatore>»: vale il nome
        presenti = [(t.find(titolo), -len(titolo), ident) for titolo, ident in
                    ((ex.normalizza(v["titolo"]).split(" — ")[0], k) for k, v in mappa()["calcolatori"].items())
                    if len(titolo) >= 6 and titolo in t]
        if presenti:  # il nome che viene per primo (subito dopo «calcola»), a parità il più lungo
            return min(presenti)[2], ()
    # I tratti negati («non è un reato», «non mi interessa se è obbligatoria») escono dal testo prima di riconoscere.
    t = senza_negati(t)
    # Il contesto che indica un altro calcolo esclude il calcolatore (nome e usi): l'impugnazione del licenziamento non è
    # l'impugnazione di una sentenza, il TFR non pagato è un credito di lavoro.
    esclusi = {i for i, e in NOMI_SOLO_SENZA.items() if re.search(e, t)}
    # Una domanda di termine non decide mai un calcolatore di costi, salvo che chieda anche il costo.
    if _DOMANDA_DI_SOLO_TERMINE.search(t) and not _CHIEDE_UN_COSTO.search(t):
        esclusi |= CALCOLATORI_DI_COSTI
    # E una domanda di costo non decide mai un calcolatore di termini, salvo che chieda anche il termine.
    if _CHIEDE_UN_COSTO.search(t) and not _DOMANDA_DI_SOLO_TERMINE.search(t):
        esclusi |= CALCOLATORI_DI_TERMINI
    tutti = punteggi_usi(t)
    punteggi = {i: p for i, p in tutti.items() if i not in esclusi}
    for insieme, proposte in INSIEME_SI_CHIEDE:
        if insieme <= set(punteggi) and not ({"crediti_lavoro", "maggior_danno"} & set(punteggi)):
            return "", proposte
    nomi = nomi_propri(t) - esclusi
    forti = _forti_piu_specifici(t, nomi) - esclusi
    if punteggi or nomi:
        ordinati = sorted(punteggi.items(), key=lambda x: -x[1])
        primo, peso = ordinati[0] if ordinati else (next(iter(nomi)), 0)
        del_rito = _secondo_il_rito(t, ordinati)
        del_rito = None if del_rito in esclusi else del_rito
        if del_rito and (chiede or dati or peso >= 30):
            # Il rito decide il calcolatore dei termini, ma un gemello richiamato dalle stesse parole fa chiedere, salvo
            # il nome proprio del calcolo.
            vicini = [i for i in _gemelli_presenti(del_rito, punteggi, nomi) if _conforme_al_rito(i, domanda) == i]
            if vicini and del_rito not in nomi:
                return "", tuple([del_rito] + vicini)[:3]
            return del_rito, ()
        # Due regimi a confronto («ora ho l'IRPEF, conviene la cedolare?»): il calcolo è quello verso cui si passa.
        verso = _regime_verso_cui(t, [i for i, _ in ordinati])
        if verso:
            return verso, ()
        dubbio = _cambio_di_regime_incerto(t, [i for i, _ in ordinati])
        if dubbio:
            return "", dubbio
        # Un uso di peso 4 basta da solo (oggetto giuridico con un solo calcolatore); il nome proprio vale con una
        # richiesta di calcolo o con i dati («qual è la regola sulla diffamazione?» non è un calcolo).
        # Il nome proprio vale con una richiesta di calcolo o con i dati da calcolare; un uso di peso 4 anche da solo
        # («che parentela c'è», «legittima lesa?»).
        richiesta = chiede or dati
        forti = {i for i in forti if richiesta or punteggi.get(i, 0) >= 40}
        # Decide da sola solo con un segnale forte, e uno solo: fra più segnali forti (tolti quelli contenuti in uno più
        # specifico) si chiede.
        if forti:
            if len(forti) == 1:
                return next(iter(forti)), ()
            ordine = sorted(forti, key=lambda i: (-punteggi.get(i, 0), -(i in nomi), i))
            return "", tuple(ordine[:3])
        # Solo segnali deboli: calcolo sbagliato è peggio di calcolo mancato, si propongono i candidati e i gemelli.
        if not richiesta:
            return "", ()
        # Un solo calcolatore riconosciuto, senza gemelli (l'oggetto ha un solo calcolo possibile: «20 punti, 45 anni»):
        # decide; un calcolatore con gemelli («rivaluta», «cedolare», «interessi») si propone con loro.
        # La deroga è segnata (``con_deroga``): chi legge i risultati sa che il calcolatore è stato deciso da un uso debole.
        if len(ordinati) == 1 and not _gemelli_di(primo) and peso >= 30:
            return primo, (DEROGA_SENZA_GEMELLI,)
        # Fuori ambito: senza un segnale coerente (nome proprio o uso specifico, peso 3) non si propongono scelte.
        coerenti = [i for i, p in ordinati if p >= 30] + sorted(nomi)
        if not coerenti:
            return "", ()
        candidati = [i for i in dict.fromkeys(coerenti)][:3]
        for g in _gemelli_presenti(primo, punteggi, nomi) + sorted(_gemelli_di(primo)):
            if g not in candidati and len(candidati) < 3:
                candidati.append(g)
        return "", tuple(candidati)
    # Solo dati raccontati, nessuna domanda espressa: un atto del rito notificato o ricevuto con la sua data è un termine.
    r = ex.rito(t)
    if r and PREDEFINITO_PER_RITO[r] not in esclusi and ex.date_it(domanda) and re.search(r"notific\w*|ricevut\w*|depositat\w*|pubblicat\w*|comunicat\w*|\blett[ao]\b|emess[ao]|pronunciat[ao]", t):
        return PREDEFINITO_PER_RITO[r], ()
    if chiede:
        if r and PREDEFINITO_PER_RITO[r] not in esclusi and _DOMANDA_DI_TERMINE.search(t) and re.search(r"entro quando|quando scade|giorno utile|fino a quando|termine|quanto tempo|\bentro\s*\?|\bscadenza\b|quanti giorni", t):
            return PREDEFINITO_PER_RITO[r], ()
        # Il riconoscimento per titolo è un indizio, non un segnale coerente: senza nome né uso la domanda è fuori ambito.
    return "", ()



def _conforme_al_rito(ident: str, domanda: str) -> str:
    """Un calcolatore dei termini vale solo per il suo rito: le impugnazioni civili non calcolano un termine penale, né
    l'opposizione a un verbale (sanzioni), un ricorso tributario o amministrativo. Fuori rito vale il calcolatore del
    rito se si chiede un termine, altrimenti nessuno."""
    if not ident or ident not in PROCEDURALI:
        return ident
    t = senza_negati(ex.normalizza(domanda))
    r = ex.rito(t)
    # Fuori rito: nel penale ogni calcolatore procedurale civile; negli altri riti le impugnazioni civili. La prescrizione
    # civile di una cartella o di un canone resta tale anche se la domanda nomina il fisco o il condominio.
    fuori = (r == "penale" and ident not in AMMESSI_PER_RITO["penale"]) or (ident == "impugnazioni" and r in (
        "sanzioni", "tributario", "amministrativo", "condominio"))
    if not r or not fuori:
        return ident
    if r == "penale" and ident == "prescrizione":
        return "prescrizione_penale"
    return PREDEFINITO_PER_RITO[r] if _DOMANDA_DI_TERMINE.search(t) or ex.date_it(domanda) else ""


DEROGA_SENZA_GEMELLI = "__deroga_senza_gemelli__"
CALCOLATORI_DI_TERMINI = frozenset({"impugnazioni", "termini_processuali", "termini_penali", "perfezionamento_notifica",
                                    "indagini_preliminari", "conta_giorni", "impugnazione_licenziamento", "revoca_dimissioni",
                                    "deposito_ricorso_cassazione", "controricorso_cassazione", "garanzia_vizi_vendita",
                                    "revocatoria_ordinaria"})
# Calcolatori di costi e compensi: non rispondono mai a una domanda di termine.
CALCOLATORI_DI_COSTI = frozenset({"contributo_unificato", "onorari_forensi", "imposta_registro", "indennita_mediazione", "ctu",
                                  "compenso_a_tempo", "patrocinio_spese_stato", "contributi_cassa_forense", "lite_temeraria",
                                  "nota_credito", "fattura_agente", "prestazione_occasionale", "scorporo_iva"})
_DOMANDA_DI_SOLO_TERMINE = re.compile(r"entro quando|quando scade|\bscadenz\w*|\btermin[ei]\b|giorno utile|ultimo giorno|"
                                      r"quanti giorni|fino a quando|\bentro\s*\?|in tempo")
_CHIEDE_UN_COSTO = re.compile(r"quanto (?:costa|si paga|pago|devo (?:pagare|versare)|e|viene|fa)\b|\bcost[oi]\b|\bimport\w*|"
                              r"\bpagare\b|\bversare\b|a quanto ammont\w*|\bcalcol\w* (?:il |l')?(?:contribut|onorar|compens|impost)")


def con_deroga(domanda: str) -> bool:
    """Vero se il calcolatore è stato deciso dalla deroga: un solo uso specifico, nessun gemello, nessun nome proprio."""
    return _scelta(domanda)[1] == (DEROGA_SENZA_GEMELLI,)


def calcolatore(domanda: str) -> str:
    """Il calcolatore che la domanda chiede; vuoto se non è un calcolo o se più calcolatori si equivalgono."""
    ident = _scelta(domanda)[0]
    if not ident and re.search(r"\breclamo cautelare\b", ex.normalizza(domanda)):
        ident = calcolo_per_evento(domanda)
    return _conforme_al_rito(ident, domanda)

# Un evento del processo con la sua data (o con la domanda di termine) chiede il calcolo del termine, anche se nomina
# un'udienza, una PEC, il cliente o un fascicolo. Ogni voce: calcolatore, campo e valore del modello, evento.
EVENTI_PROCESSUALI: tuple[tuple[str, str, str, str], ...] = (
    ("termini_penali", "tp_atto", "motivi_nuovi", r"motivi (?:nuovi|aggiunti)\b.{0,80}(?:appell|condann|penal|585|corte d'appello|udienza)|"
                                                  r"(?:appell\w* penal\w*|condann\w*|585 c\.?p\.?p).{0,80}motivi (?:nuovi|aggiunti)"),
    ("perfezionamento_notifica", "", "", r"(?:quando|da quando) (?:si )?(?:perfeziona|e perfezionat|si considera perfezionat)|perfezionat\w* per il (?:notificante|destinatario)|"
                                         r"notific\w*.{0,80}(?:consegnat\w* alle|ricevut\w* dal destinatario|spedit\w*).{0,80}(?:perfezion|decorr|da quando)|"
                                         r"perfezionamento (?:della )?notific"),
    ("termini_processuali", "term_modello", "CIV_COSTITUZIONE_CONVENUTO_166",
     r"(?:costitu\w*|comparsa(?: di risposta)?).{0,80}(?:convenut\w*|udienza)|(?:convenut\w*|citazione notificat\w*|citat\w* in giudizio|udienza).{0,100}(?:costitu\w*|comparsa)|"
     r"costituzione del convenuto"),
    ("termini_processuali", "term_modello", "CIV_IMPUGNAZIONE_DELIBERA_1137",
     r"(?:delibera\w*|verbale (?:dell'|della )?assemblea).{0,40}(?:condomin\w*).{0,80}(?:ricevut|arrivat|comunicat|notificat|impugn|\d{1,2}/\d{1,2}/\d{4})|"
     r"condomin\w*.{0,40}(?:delibera\w*|verbale).{0,80}(?:ricevut|arrivat|comunicat|impugn|\d{1,2}/\d{1,2}/\d{4})"),
    ("termini_processuali", "term_modello", "CIV_RECLAMO_CAUTELARE_669_TERDECIES",
     r"(?:ordinanza|provvedimento) cautelar\w*.{0,80}(?:reclam|comunicat|\d{1,2}/\d{1,2}/\d{4})|reclam\w*.{0,60}(?:cautelar|ricorso d'urgenza|\b700\b)|"
     r"(?:ricorso d'urgenza|\b700 c\.?p\.?c|sequestro).{0,80}(?:rigettat|accolt|respint|reclam)"),
    ("termini_processuali", "term_modello", "AMM_APPALTI_120",
     r"aggiudicazion\w*.{0,100}(?:comunicat|ricevut|notificat|impugn|ricorr|\d{1,2}/\d{1,2}/\d{4})|esclusion\w* dalla gara|"
     r"(?:gara|appalto).{0,60}(?:aggiudicat|esclus).{0,60}(?:impugn|ricorr|\d{1,2}/\d{1,2}/\d{4})"),
    ("impugnazioni", "imp_mezzo", "cassazione", r"sentenza (?:della corte )?d'appello.{0,120}(?:cassazione)|cassazione.{0,30}(?:contro|avverso) (?:la )?sentenza|(?:ricors\w*|ricorrere) (?:in|per) cassazione.{0,80}(?:notificat|pubblicat|depositat|\d{1,2}/\d{1,2}/\d{4})"),
)


def calcolo_per_evento(domanda: str) -> str:
    """Il calcolatore del termine se la domanda racconta un evento del processo con la data o chiede il termine;
    vuoto se non c'è un evento o se si chiede che cosa è già stato fatto («abbiamo già depositato la comparsa?»)."""
    t = ex.normalizza(domanda)
    if re.search(r"\bgia (?:depositat|fatt|presentat|notificat|pagat|versat)|(?:abbiamo|ho|hanno) (?:gia )?(?:depositat|presentat|fatto)\w*|"
                 r"\bmodell\w*|fac[- ]?simile|\bbozza\b|come si (?:fa|procede|redige)", t):
        return ""
    termine = bool(ex.date_it(domanda)) or bool(re.search(
        r"entro quando|quando scade|ultimo giorno|giorno utile|\btermine\b|\btermini\b|in tempo|possiamo ancora|posso ancora|vogliamo|voglio|"
        r"da quando|quando si|\bimpugn\w*|\breclam\w*|\bricorr\w*", t))
    if not termine:
        return ""
    for ident, _campo, _valore, schema in EVENTI_PROCESSUALI:
        if re.search(schema, t) and ident in mappa()["calcolatori"]:
            # l'evento non scavalca il contesto che indica un altro calcolo (licenziamento, deposito del ricorso…)
            if ident in NOMI_SOLO_SENZA and re.search(NOMI_SOLO_SENZA[ident], senza_negati(t)):
                return ""
            return _conforme_al_rito(ident, domanda)
    return ""


# Per questi calcoli una data appartiene all'evento dichiarato, non alla posizione nel modulo.
DATE_DEI_NUOVI_CALCOLI = {
    "impugnazione_licenziamento": {
        "lic_imp_data_comunicazione": r"(?:ricevut\w* la comunicazione scritta|comunicat\w*|ricevut\w*|licenziat\w*)(?: al(?:la)? (?:lavorator\w*|lavoratrice|dipendent\w*))?",
        "lic_imp_data_motivi": r"motivi (?:ricevuti|comunicati)",
        "lic_imp_data_impugnazione": r"impugnat\w* per iscritto|impugnat\w*|impugnazione (?:stragiudiziale )?spedita",
        "lic_imp_data_rifiuto": r"rifiut\w*|mancato accordo",
    },
    "revoca_dimissioni": {
        "dim_data_trasmissione": (r"(?:trasmess\w*|trasmissione|inviat\w*)"
                                   r"(?: (?:le |delle )?dimissioni(?: telematiche)?)?"
                                   r"(?: (?:lunedi|martedi|mercoledi|giovedi|venerdi|sabato|domenica))?"),
    },
    "deposito_ricorso_cassazione": {"cass_dep_notifica_1": r"notificat\w*|notifica(?:zione)?"},
    "controricorso_cassazione": {
        "cass_contr_notifica": (r"(?:notifica(?:zione)? del ricorso|notificat\w*|notifica(?:zione)?)"
                               r"(?: (?:al(?:la)? |a |all')(?:(?:mi[oa]|tu[oa]|su[oa]) )?"
                               r"(?:assistit\w*|intimat\w*|ricorrent\w*|resistent\w*|controparte))?"),
    },
    "garanzia_vizi_vendita": {
        "gv_data_consegna": r"consegnat\w*|consegna",
        "gv_data_scoperta": r"scopert[oa] il vizio|scopert\w*",
        "gv_data_contratto": r"contratto (?:concluso|stipulato)|acquistat\w*",
    },
    "indennita_occupazione": {
        "locc_data_inizio_mora": r"inizio (?:della )?mora|in mora|non ha rilasciato l'immobile",
        "locc_data_riconsegna": r"riconsegnat\w*|riconsegna|rilasciat\w*",
    },
    "revocatoria_ordinaria": {
        "rev_data_atto": r"atto|stipulat\w*",
        "rev_data_trascrizione": r"trascritt\w*|trascrizione",
        "rev_data_notifica_domanda": r"citazione notificata|notifica(?:zione)? della citazione",
    },
}
_DATA_ITALIANA = r"(\d{1,2}[/.\-]\d{1,2}[/.\-]\d{4})"


def campi(ident: str, domanda: str) -> dict[str, object]:
    """I campi del calcolatore: quelli scritti nella domanda e quelli resi certi dall'uso nominato."""
    voce = mappa()["calcolatori"][ident]
    uscita = ex.campi_calcolatore(domanda, voce["campi"])
    t = ex.normalizza(domanda)
    for campo, segnale in DATE_DEI_NUOVI_CALCOLI.get(ident, {}).items():
        uscita.pop(campo, None)
        m = re.search(r"(?:" + segnale + r")\s*(?:(?:il|del|dal|in data)\s+)?" + _DATA_ITALIANA, t)
        if m:
            uscita[campo] = m[1]
    if ident == "garanzia_vizi_vendita" and "gv_regime" not in uscita and re.search(
        r"\btra (?:due )?(?:privati|imprese|professionisti)\b|"
        r"\bper l.attivita da un.altra impresa\b", t,
    ):
        uscita["gv_regime"] = "codice_civile"
    if ident == "deposito_ricorso_cassazione":
        # Una notifica ulteriore va identificata prima di usare un termine unico.
        for campo in ("cass_dep_notifica_2", "cass_dep_notifica_3"):
            uscita.pop(campo, None)
    for calc, campo, valore, schema in CAMPI_DA_USO:
        if calc == ident and campo not in uscita and campo in voce["campi"] and re.search(schema, t):
            if valore in voce["campi"][campo].get("valori", [valore]):
                uscita[campo] = valore
    # L'evento del processo fissa il modello del termine (costituzione, delibera, reclamo, appalti, motivi nuovi…).
    for calc, campo, valore, schema in EVENTI_PROCESSUALI:
        if (calc == ident and campo and campo in voce["campi"] and campo not in uscita and re.search(schema, t)
                and valore in voce["campi"][campo].get("valori", [valore])):
            uscita[campo] = valore
            break
    # Il rito fissa il modello di termine e le regole (sospensione feriale esclusa nel rito del lavoro: art. 3 l. 742/1969).
    r = ex.rito(t)
    scelte_rito = {
        ("termini_processuali", "tributario"): ("term_modello", "TRIB_APPELLO_51" if re.search(r"appell", t) else "TRIB_RICORSO_21"),
        ("termini_processuali", "amministrativo"): ("term_modello", "AMM_APPELLO_92" if re.search(r"appell", t) else
                                                    "AMM_APPALTI_120" if re.search(r"appalt|gara", t) else "AMM_RICORSO_29"),
        ("termini_processuali", "condominio"): ("term_modello", "CIV_IMPUGNAZIONE_DELIBERA_1137"),
        ("termini_penali", "penale"): ("tp_atto", "impugnazione_sentenza" if re.search(r"appell|impugn|cassazione", t) else ""),
        ("impugnazioni", "lavoro"): ("imp_sospensione_feriale", "esclusa"),
    }
    if (ident, r) in scelte_rito:
        campo, valore = scelte_rito[(ident, r)]
        if valore and campo in voce["campi"] and campo not in uscita and valore in voce["campi"][campo].get("valori", []):
            uscita[campo] = valore
    if ident == "termini_processuali" and r == "sanzioni" and "term_modello" not in uscita:
        if re.search(r"prefett", t):
            uscita["term_modello"] = "CDS_RICORSO_PREFETTO_60GG"
        elif re.search(r"giudice di pace", t):
            uscita["term_modello"] = "CDS_RICORSO_GDP_30GG"
    # Credito di lavoro: la data detta («dal…», «maturato il…», «scaduto il…») è la maturazione del diritto, da cui
    # decorrono interessi e rivalutazione (art. 429, comma 3, c.p.c.); è la liquidazione solo se è detta come pagamento.
    if ident == "crediti_lavoro":
        _D = r"(\d{1,2}/\d{1,2}/\d{4})"
        dette: set[str] = set()  # le date che la domanda attribuisce con le sue parole
        # «doveva essere pagato il …» è la scadenza (maturazione), non il giorno del pagamento.
        for campo, schema in (("lav_data_maturazione", r"(?:(?:maturat|scadut|dovut)\w*|(?:dovev\w+|andav\w+|era da|erano da) (?:essere )?(?:pagat|versat|corrispost|liquidat)\w*) (?:il|dal|in data|entro il) " + _D),
                              ("lav_data_liquidazione", r"(?:liquidat|pagat|saldat|versat|corrispost)\w* (?:il|in data) " + _D)):
            trovata = re.search(schema, t)
            data = ex.date_it(trovata.group(1)) if trovata else []
            if data and not (campo == "lav_data_liquidazione" and uscita.get("lav_data_maturazione") == data[0] and dette):
                uscita = {k: v for k, v in uscita.items() if v != data[0]}
                uscita[campo] = data[0]
                dette.add(campo)
        if "lav_data_liquidazione" in uscita and "lav_data_maturazione" not in uscita and "lav_data_liquidazione" not in dette:
            if len(ex.date_it(domanda)) == 1 and not re.search(r"fino al \d|\bal \d{1,2}/", t):
                uscita["lav_data_maturazione"] = uscita.pop("lav_data_liquidazione")
    # Compenso a tempo: «12 ore a 150 euro l'ora» sono le ore e la tariffa oraria, non una percentuale.
    if ident == "compenso_a_tempo":
        ore = re.search(r"\b(\d+(?:,\d+)?) ore\b", t)
        tariffa = re.search(r"(\d{1,3}(?:\.\d{3})*(?:,\d+)?) ?(?:euro|€) (?:l'|all'|a |per |ogni )ora\b", t)
        if ore and tariffa:
            uscita = {k: v for k, v in uscita.items() if k not in {"cat_spese_generali_percent", "cat_massimale_ore", "cat_soglia_ore", "cat_minuti"}
                      or re.search(r"spese generali|massimale|soglia|minuti", t)}
            uscita["cat_ore"] = float(ore.group(1).replace(",", "."))
            uscita["cat_tariffa_oraria"] = float(tariffa.group(1).replace(".", "").replace(",", "."))
    # «notificata il …» è la data di notificazione, non di pubblicazione.
    # «Non notificata», «senza notifica», «notifica mai fatta»: la data resta la pubblicazione (termine lungo).
    non_notificata = re.search(r"\b(?:non|senza|no|mai) (?:(?:e|e stata|stata) )?notific\w*|notifica mai|nessuna notific\w*", t)
    if ident == "impugnazioni" and re.search(r"notificat\w*", t) and not re.search(r"pubblicat\w*|depositat\w*", t) and not non_notificata:
        if "imp_data_pubblicazione" in uscita and "imp_data_notificazione" not in uscita:
            uscita["imp_data_notificazione"] = uscita.pop("imp_data_pubblicazione")
    # Una data sola in una domanda di termine è l'evento da cui il termine decorre.
    date = ex.date_it(domanda)
    if len(date) == 1:
        evento = [n for n, c in voce["campi"].items() if c["tipo"] == "date" and n not in uscita and re.search(
            r"evento|pubblicazione|notificazione|decorrenza|invio|fatto|data_inizio|sinistro", n)]
        gia = [n for n, v in uscita.items() if v == date[0]]
        if evento and not gia:
            nome = next((n for n in evento if "notific" in n and re.search(r"notificat", t)), evento[0])
            uscita[nome] = date[0]
    return uscita


__all__ = ["DATI_DELLO_STUDIO", "EVENTI_PROCESSUALI", "RICHIESTA_DI_CALCOLO", "calcolatore", "candidati_incerti", "calcolo_per_evento", "campi", "punteggi_usi"]
