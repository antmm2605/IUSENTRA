"""Ambito della domanda: il processo (penale, tributario, del lavoro, amministrativo, civile) che il testo indica.

Serve alla modalità S del riconoscimento (riconoscimento.py) per due cose, e non decide mai lo strumento:

1. togliere dalle scelte da proporre quelle di un processo che il testo esclude. Chi chiede dell'appello contro la
   condanna a restituire una caparra non deve vedersi proporre l'appello penale o quello tributario; chi difende un
   imputato non deve vedersi proporre l'appello del rito del lavoro. Sono errori di giudice e di rito, i più pericolosi.
   Il criterio è prudente: una scelta si toglie solo se il testo non ha alcuna parola del suo processo (o ha parole
   evidenti di un altro), e mai fino a restare con meno di due scelte;
2. dire, davanti a una domanda vaga, di quali materie può trattarsi (``materie_possibili``).

Le parole sono cercate sul testo «piano» (minuscolo, senza accenti e senza apostrofi: norme.piano).
"""
from __future__ import annotations

import re

from .norme import piano

PENALE, TRIBUTARIO, LAVORO, AMMINISTRATIVO, CIVILE = "penale", "tributario", "lavoro", "amministrativo", "civile"

# Processo penale in corso o reato: basta una di queste parole perché una regola penale resti fra le scelte.
_PENALE_POSSIBILE = re.compile(
    r"penal|\breat|imputat|indagat|pubblico ministero|\bpm\b|\bgip\b|\bgup\b|procura|querel|denunc|reclusion|\barrest|"
    r"\bassolt|assoluzion|patteggi|parte civile|dibattiment|abbreviat|riesame|custodia cautelare|misura cautelare|"
    r"domiciliar|carcer|\bpena\b|ammenda|furt[oi]\b|rubat|truff|lesion|omicid|rapin|spaccio|stupefacent|appropriazione|"
    r"ricettazion|bancarotta|diffam|minacc|percoss|picchi|aggredi|aggression|stalk|persecutor|violenz|maltratt|estors|"
    r"calunni|sequestro preventivo|sequestro probatorio|corte d ?assise|sorveglianza|messa alla prova|"
    r"guida in stato di ebbrezza|archiviazion|condann\w*[^.]{0,40}\b(?:mesi|anni|anno)\b|decreto penale|casellario|"
    r"giustizia riparativa|persona offesa|vittima|divieto di avvicinamento|allontanamento dalla casa|obbligo di (?:dimora|firma)|"
    r"misura (?:coercitiva|interdittiva)|braccialetto elettronico")
# Processo penale evidente: parole che non si usano per una causa civile.
_PENALE_EVIDENTE = re.compile(
    r"\bimputat|\bindagat|reclusion|pubblico ministero|\bpm\b|\bgip\b|\bgup\b|custodia cautelare|\bassolt|assoluzion|"
    r"patteggi|dibattiment|(?:sentenza|processo|procedimento|giudice|tribunale|condanna) penale|arresti domiciliari|"
    r"sequestro preventivo|corte d ?assise|decreto penale|messa alla prova|giudizio abbreviato|rito abbreviato|"
    # Una condanna a mesi o anni è una pena: la condanna civile è a pagare, a fare, a rilasciare.
    r"condann\w*[^.]{0,30}\b(?:un anno|\w+ (?:mesi|anni))\b|divieto di avvicinamento")
_TRIBUTARIO_POSSIBILE = re.compile(
    r"tribut|\bfisc|accertament|cartell|agenzia|entrate|riscossion|\bimu\b|\btari\b|\btasi\b|\biva\b|irpef|\birap\b|"
    r"\bires\b|\btass|impost|contribuent|\bavvis|\bruol|rottamaz|erario|bollo auto|intimazione di pagamento|"
    r"fermo amministrativo|ipoteca esattoriale|definizione agevolata|autotutela|adesione|registro\b|dogan|accis")
_TRIBUTARIO_EVIDENTE = re.compile(
    r"avviso di accertamento|cartell\w* (?:esattorial|di pagamento)|agenzia delle entrate|corte di giustizia tributaria|"
    r"commissione tributaria|contribuent|\btributari|\birpef\b|\birap\b|\bimu\b|\btari\b|intimazione di pagamento|"
    r"accertamento (?:fiscale|tributario|\w+ del comune|ires|irpef|iva|imu|tari)|avviso (?:ires|irpef|iva|imu|tari)|"
    r"agente della riscossione|\bires\b|autotutela tributaria|istanza di autotutela|sgravio|"
    # Appunti telegrafici: sigle, norme e termini che si usano solo nel tributario.
    r"\bade\b|\bader\b|\bcgt\b|\bcgt ?[12]\b|\bctp\b|\bctr\b|546 ?(?:/|del) ?(?:19)?92|175 ?(?:/|del) ?2024|"
    r"212 ?(?:/|del) ?2000|statuto (?:dei diritti )?del contribuent|218 ?(?:/|del) ?(?:19)?97|reclamo.mediazione|"
    r"\b17 ?-? ?bis\b[^.]{0,40}546|atto impositiv|pretesa (?:tributaria|impositiva|erariale)|giudizio tributario|"
    r"\bfisco\b|\berario\b|imposta di registro|\bavviso (?:di )?liquidazione|annullamento d.ufficio[^.]{0,60}(?:impost|tribut|avviso|atto impositiv|cartell)|"
    r"(?:avviso|accertamento|cartella|atto|rettifica)[^.]{0,20}\biva\b|\biva\b[^.]{0,20}(?:avviso|accertament|rettifica)|"
    r"autotutela (?:obbligatoria|facoltativa)|10 ?-? ?(?:quater|quinquies)")
# Con un testo tributario evidente restano solo le regole non tributarie di cui il testo ha una parola propria: mai la
# privacy, il TAR o l'appello civile per un avviso di accertamento.
_ANCHE_NEL_TRIBUTARIO: dict[str, re.Pattern] = {
    AMMINISTRATIVO: re.compile(r"\btar\b|consiglio di stato|giudice amministrativo|ricorso straordinario|\bgara\b|appalt|"
                               r"concorso|permesso di (?:costruire|soggiorno)|accesso agli atti"),
    LAVORO: re.compile(r"licenzi|\bdatore|dipendent|retribu|stipend|\btfr\b|\binps\b|contributi previdenziali|pension"),
    "esecuzione": re.compile(r"pignor|precett|esecuzione forzata|decreto ingiuntiv|ipoteca|fermo"),
    "impresa": re.compile(r"banca|societ|fallim|crisi|sovraindebit|esdebit|liquidazione|concordato|privacy|dati personali|garante"),
    "contratti": re.compile(r"contratt|caparra|vendit|acquist|consumator|garanzia"),
    "responsabilita": re.compile(r"risarc|\bdanni\b|sinistr|incident"),
    "famiglia": re.compile(r"separa|divorzi|\bfigli|mantenim|coniug"),
    "successioni": re.compile(r"eredit|\berede|defunt|success|testament"),
    "locazione": re.compile(r"affitt|locazion|inquilin|sfratt|canone"),
    "diritti reali": re.compile(r"condomin|confin|servitu|usucap|possess"),
    "sanzioni": re.compile(r"multa|verbale|codice della strada|autovelox|ordinanza.ingiunzion|prefett"),
    "stragiudiziale": re.compile(r"mediazion|negoziazion|transazion|\bparere\b"),
}
_LAVORO_POSSIBILE = re.compile(
    r"lavor|licenzi|\bdatore|dipendent|retribu|stipend|mensilit|\btfr\b|mansion|\binps\b|\binail\b|previden|pension|"
    r"invalidit|sindaca|\bccnl\b|busta paga|\bferie\b|straordinar|assunzion|assunt|dimission|infortun|docent|insegnant|"
    r"supplenz|precari|impiegat|operai|\bcolf\b|badante|apprendist|demansion|mobbing|contributi")
_AMMINISTRATIVO_POSSIBILE = re.compile(
    r"\btar\b|consiglio di stato|amministrativ|\bcomune\b|regione|ministero|prefett|questur|\bgara\b|aggiudicaz|"
    r"stazione appaltante|concorso|permesso|licenza|autorizzazion|concession|diniego|silenzio|ordinanza|espropri|"
    r"graduatoria|ente pubblico|pubblica amministrazione|\bpa\b|capo dello stato|soggiorno|espulsion|asilo|ottemperanza")
# Parole di una causa civile (denaro, contratti, atti del processo civile): con queste un testo non è «solo penale».
_CIVILE = re.compile(
    r"\beuro\b|€|\bcivil|contratt|risarcim|\bdanni\b|pagare|pagament|caparra|credit|debit|fattur|citazion|convenut|\battor|"
    r"decreto ingiuntiv|precett|pignor|sfratt|locazion|affitt|condomin|eredit|separazion|divorzi|mantenim|giudice di pace|"
    r"tribunale civile|sentenz\w*[^.?]{0,40}(?:notificat|pubblicat)|restitu|vendit|acquist|appalt|fornitur|societ")

# Chi scrive (o il cliente) è indagato o imputato, o chiede una difesa penale. Parole del cliente comprese: «mi hanno
# beccato», «mi accusano», «rischio il processo». Con queste la materia penale e il lato difesa prevalgono sul tema del
# fatto (il taccheggio non è una pratica commerciale scorretta, la lite fra vicini non è un ordine di protezione).
_ACCUSATO = re.compile(
    r"\bimputat|\bindagat|avviso di garanzia|informazione di garanzia|avviso (?:della |di )?conclusione|"
    r"decreto di citazione|rinvio a giudizio|decreto penale|patteggi|messa alla prova|"
    r"(?:mi|ci|lo|la|li|gli|le) (?:hanno|ha|aveva|avevano|avrebbe|avrebbero) (?:gia )?(?:denunciat|querelat|beccat|fermat|arrestat|sorpres|pizzicat|"
    r"trattenut|perquisit|identificat|portat\w* in caserma|"
    r"trovat\w* con|accusat|incriminat|indagat|rinviat)|"
    r"(?:sono|e|siamo|sei) stat[oaie] (?:denunciat|querelat|accusat|processat|arrestat|fermat|beccat|sorpres)|"
    # Condanna penale, non a pagare, a risarcire o a rilasciare (quella è civile).
    r"(?:sono|e|siamo|sei) stat[oaie] condannat\w*(?![^.;]{0,60}(?:\ba [a-z]+(?:are|ere|ire)\b|al pagament|al risarc|"
    r"al rilasc|alle spese|tribunale civile|giudice civile|in sede civile))|"
    r"(?:sono|e|siamo|sei) (?:accusat|denunciat|querelat|processat)|"
    r"(?:sono|e|siamo) (?:sotto processo|sotto indagine)|\bmi accusano|\bci accusano|\blo accusano|\bla accusano|"
    r"(?:ricevut|notificat|arrivat)\w*[^.]{0,20}(?:querela|denuncia|informazione di garanzia|avviso di garanzia|citazione a giudizio)|"
    r"rischi\w* (?:il |un )?(?:processo|penale|condanna|carcere|galera|la fedina)|fedina penale|incensurat|"
    # Formule generali del codice e della pratica (artt. 369, 415-bis, 416, 453, 459 c.p.p.).
    r"sottopost\w* (?:a |alle )?indagini|udienza preliminare|giudizio immediato|(?:sono|siamo|e) a processo|"
    r"\bmi contestano|\bgli contestano|(?:querela|denuncia) contro di (?:me|noi|lui|lei)|"
    r"condann\w*[^.]{0,60}senza (?:udienza|processo|essere (?:sentit|convocat))|"
    r"\bdifen?[ds]\w*[^.]{0,30}(?:penal|accus|imputat|querel|denunc|reato|procura|carabinier|polizia)")
# Parole di una causa civile vera accanto al penale (sfratto, decreto ingiuntivo, contratto, lavoro): con queste le regole
# civili restano possibili anche per chi è accusato.
_CIVILE_FORTE = re.compile(r"citazion\w* (?:in giudizio |civile)|decreto ingiuntiv|precett|pignor|sfratt|locazion|contratt|"
                           r"licenzi|separazion|divorzi|eredit|condomin|cartella|tribut|\binps\b|risarc\w* (?:chiest|in sede civile)|"
                           r"affitt|fattur|stipend|mutuo|\bbanca\b|assicura|tribunale civile|giudice civile|in sede civile|"
                           r"causa civile|\bconvenut|\battor[ei]\b")


# Accusa rivolta a chi scrive (prima persona): prevale anche se il testo parla della persona offesa.
_ACCUSATO_IO = re.compile(
    r"(?:mi|ci) (?:hanno|ha|aveva|avevano|avrebbe|avrebbero) (?:gia )?(?:denunciat|querelat|beccat|fermat|arrestat|sorpres|"
    r"pizzicat|accusat|incriminat|indagat|rinviat|contestat|trattenut|perquisit|identificat|portat\w* in caserma)|(?:sono|siamo) (?:stat[oaie] )?(?:denunciat|querelat|accusat|"
    r"indagat|imputat|arrestat|fermat|beccat|sorpres|processat|sottopost\w* (?:a |alle )?indagini)|"
    r"(?:io |noi )?(?:sono|siamo) (?:io |noi )?(?:il|la|i|le|l) (?:querelat|denunciat|indagat|imputat|accusat)|"
    r"(?:il|la|i|le|l) (?:querelat|denunciat|indagat|imputat|accusat)\w* (?:sono|siamo) (?:io|noi)\b|\b(?:mi|ci) accusano|"
    r"\b(?:mi|ci) contestano|contro di (?:me|noi)|rischio (?:il |un )?(?:processo|penale|condanna|carcere)|"
    r"(?:mi|ci) (?:e|sono) (?:arrivat|stat[oaie] notificat)\w*[^.]{0,30}(?:decreto penale|avviso di garanzia|"
    r"informazione di garanzia|citazione a giudizio|avviso (?:della |di )?conclusione)|"
    # Il cliente o un familiare di chi scrive è l'accusato.
    r"(?:mio|mia|il mio|la mia) (?:cliente|assistit[oa]|figli[oa]|marito|moglie|fratello|sorella|padre|madre|compagn[oa]) "
    r"(?:e|sono) (?:stat[oa] )?(?:imputat|indagat|accusat|denunciat|querelat|arrestat|processat|fermat|sotto processo)")
# Chi scrive si presenta come vittima, danneggiato o persona offesa (anche nominando «l'imputato» o «l'indagato»).
_VITTIMA = re.compile(
    r"parte civile|costituir\w*[^.]{0,20}parte|\bdanneggiat[oaie]\b|persona offesa|\bvittima\b|(?:ho|abbiamo) subito|"
    r"(?:mi|ci|gli|le) (?:ha|hanno|aveva|avevano) (?:rubat|strappat|scippat|truffat|picchiat|aggredit|spint|minacciat|"
    r"offes|derubat|investit|mors|ferit|rapinat|molestat|perseguitat|insultat|diffamat|danneggiat|rigat|rott)|"
    r"(?:sono|siamo) stat[oaie] (?:derubat|scippat|aggredit|picchiat|truffat|rapinat|investit|molestat|minacciat|ferit|"
    r"diffamat|offes)|(?:mio|mia|il mio|la mia) (?:cliente|assistit[oa]) (?:e|sono) (?:stat[oa] )?(?:la vittima|"
    r"danneggiat|ferit|truffat|derubat|aggredit|investit)")


def accusato_in_prima_persona(testo: str) -> bool:
    """Accusa rivolta a chi scrive. Un'accusa informale che chi scrive dice falsa («mi ha accusato di aver rubato, accusa
    infondata e diffusa via mail») è la diffamazione che subisce, non un'accusa penale."""
    t = piano(testo)
    trovate = [m.group(0) for m in _ACCUSATO_IO.finditer(t)]
    if not trovate:
        return False
    informali = all(re.match(r"(?:mi|ci) (?:hanno|ha|aveva|avevano|avrebbe|avrebbero) (?:gia )?accusat", x) for x in trovate)
    return not (informali and _FALSO.search(t))


# Chi ha presentato la querela o la denuncia è la persona offesa.
_QUERELANTE = re.compile(r"(?:ho|abbiamo|avevo|avevamo) (?:gia )?(?:fatto|presentat\w*|sporto|depositat\w*) (?:la |una |regolare )?"
                         r"(?:querela|denuncia)|(?:mia|nostra) (?:querela|denuncia)|ritir\w*[^.]{0,20}(?:la |mia )?(?:querela|denuncia)")
# Un altro ha fatto qualcosa a chi scrive («il motociclista che mi ha travolto», «le lesioni che mi ha fatto»): è la
# persona offesa, con qualsiasi verbo che non sia un'accusa o un atto del procedimento.
_FATTO_A_ME = re.compile(r"\b(?:mi|ci) (?:ha|hanno|aveva|avevano) (?:gia )?([a-z]+)")
_VERBI_DELL_ACCUSA = re.compile(r"^(?:denunciat|querelat|accusat|fermat|beccat|arrestat|sorpres|pizzicat|indagat|incriminat|"
                                r"contestat|rinviat|citat|convocat|notificat|scritt|dett|chiest|propost|offert|dat|mandat|"
                                r"inviat|spiegat|consigliat|rispost|telefonat|cercat|trovat|chiamat|avvisat|informat|trattenut|perquisit|identificat|"
                                r"multat|segnalat|sanzionat|controllat|interrogat|ammonit|sequestrat|portat in caserma)")
_PROCESSO_ALTRUI = re.compile(r"\bimputat|\bindagat|processo|udienza|procura|\bpm\b|giudice penale")


# Chi scrive dichiara di assistere l'accusato: «difendo l'imputato», «assisto il conducente indagato».
_DIFENSORE_DELL_ACCUSATO = re.compile(
    r"\b(?:difendo|difendiamo|assisto|assistiamo|rappresento|tutelo) (?:il |la |lo |l |un |una |i |gli )?(?:mio |mia )?"
    r"(?:[a-z]+ ){0,3}?(?:imputat|indagat|accusat\w* di|arrestat|querelat[oa]\b|condannat)")


def si_presenta_vittima(testo: str) -> bool:
    """Chi scrive (o il cliente) è vittima, danneggiato o persona offesa: il lato della difesa non prevale, anche se il
    testo nomina l'imputato o l'indagato, salvo un'accusa rivolta a chi scrive."""
    if accusato_in_prima_persona(testo):
        return False
    t = piano(testo)
    if _DIFENSORE_DELL_ACCUSATO.search(t):
        # «Difendo il conducente imputato: il concorso di colpa della vittima riduce la pena?»: la vittima è un terzo,
        # chi scrive assiste l'accusato (collaudo in chat del 06/12/2026).
        return False
    if _VITTIMA.search(t) or _QUERELANTE.search(t):
        return True
    if _PROCESSO_ALTRUI.search(t):
        return any(re.search(r"(?:at|ut|it|tt|st|ss|rs|lt|nt)[oaie]$", v) and not _VERBI_DELL_ACCUSA.search(v)
                   for v in _FATTO_A_ME.findall(t))
    return False


# Frase riferita sul conto di chi scrive («ha pubblicato che il mio cliente è indagato», «dice in giro che sono stato
# arrestato»): è la diffamazione che subisce, non un'accusa vera.
_RIFERITO = re.compile(r"(?:pubblicat|scritt|scriv|dett|dic|raccont|sostien|mess\w* in giro|post)\w*(?: \w+){0,4} che "
                       r"(?:il mio|la mia|mio|mia|io|sono|siamo|noi|lui|lei|e)\b[^.;:,]*")


# La frase riferita è una diceria solo se chi scrive dice che è falsa od offensiva; un atto ricevuto («un foglio con
# scritto che sono sottoposto a indagini») resta un'accusa vera.
_FALSO = re.compile(r"\bfals|non e vero|inventat|diffam|calunni|bugi|menzogn|reputazion|offes|infondat|\bdiceria|in giro|"
                    r"(?:va|vanno) dicendo|a tutti")


def parla_l_accusato(testo: str) -> bool:
    """Chi scrive è indagato o imputato (o lo è il cliente), o chiede una difesa penale. Le frasi riferite sul suo conto
    non contano."""
    t = piano(testo)
    if _FALSO.search(t):
        t = _RIFERITO.sub(" ", t)
    return bool(_ACCUSATO.search(t))


def anche_civile(testo: str) -> bool:
    return bool(_CIVILE_FORTE.search(piano(testo)))


# Regole del processo civile che non hanno senso in un processo penale o tributario evidente: impugnazioni e cautele
# civili, atti introduttivi e difese del rito ordinario, procedimento monitorio.
_PROCESSO_CIVILE = frozenset({
    "civ_appello", "civ_cassazione", "civ_revocazione", "civ_opposizione_terzo", "civ_regolamento_competenza",
    "civ_memorie_171ter", "civ_citazione", "civ_rimessione_termini", "comparsa_risposta", "rito_semplificato",
    "competenza_pagamento", "cau_reclamo", "cau_700", "cau_atp", "cau_istruzione_preventiva", "decreto_ingiuntivo",
    "mon_ricorso_credito", "opposizione_decreto_ingiuntivo", "mon_opposizione_di", "mon_opposizione_tardiva",
    "mon_provvisoria_esecuzione", "notifica_decreto_ingiuntivo", "lav_decreto_ingiuntivo",
})
# Impugnazioni del rito del lavoro: senza una parola del lavoro nel testo non si propongono.
_IMPUGNAZIONI_LAVORO = frozenset({"appello_lavoro", "lav_appello"})


def rito(regola: str) -> str:
    """Il processo a cui appartiene la regola (dall'area del catalogo del significato)."""
    from .significato import area

    a = area(regola)
    if a in (PENALE, TRIBUTARIO, LAVORO, AMMINISTRATIVO):
        return a
    return CIVILE


def esclusa_dal_testo(regola: str, testo: str) -> bool:
    """Il testo esclude il processo della regola? Prudente: nel dubbio la regola resta fra le scelte."""
    t = piano(testo)
    from .significato import area

    r = rito(regola)
    penale_evidente = bool(_PENALE_EVIDENTE.search(t)) and not _CIVILE.search(t)
    tributario_evidente = bool(_TRIBUTARIO_EVIDENTE.search(t))
    if tributario_evidente and r not in (TRIBUTARIO, PENALE) and regola not in _PROCESSO_CIVILE:
        propria = _ANCHE_NEL_TRIBUTARIO.get(r if r in (AMMINISTRATIVO, LAVORO) else area(regola))
        if propria is not None and not propria.search(t):
            return True
    if r == PENALE:
        # Regola penale per un testo senza alcuna parola del penale e con parole di un altro processo.
        return not _PENALE_POSSIBILE.search(t) and bool(
            _CIVILE.search(t) or _TRIBUTARIO_POSSIBILE.search(t) or _LAVORO_POSSIBILE.search(t)
            or _AMMINISTRATIVO_POSSIBILE.search(t))
    if r == TRIBUTARIO:
        return not _TRIBUTARIO_POSSIBILE.search(t) or penale_evidente
    if r == LAVORO:
        if regola in _IMPUGNAZIONI_LAVORO and not _LAVORO_POSSIBILE.search(t):
            return True
        return (penale_evidente or tributario_evidente) and not _LAVORO_POSSIBILE.search(t)
    if r == AMMINISTRATIVO:
        return (penale_evidente or tributario_evidente) and not _AMMINISTRATIVO_POSSIBILE.search(t)
    if regola in _PROCESSO_CIVILE:
        return penale_evidente or (tributario_evidente and not _CIVILE_PROCESSO.search(t))
    return False


# Con queste parole anche un testo tributario può riguardare un atto del processo civile (decreto ingiuntivo, citazione).
_CIVILE_PROCESSO = re.compile(r"decreto ingiuntiv|citazion|convenut|comparsa|giudice di pace|tribunale civile|corte d ?appello")


def compatibili(scelte: list[str], testo: str) -> list[str]:
    """Le scelte senza quelle di un processo escluso dal testo, nello stesso ordine. Se ne resterebbero meno di due, si
    completano con le prime tolte: la domanda di precisazione ha sempre almeno due scelte (quando c'erano)."""
    buone = [x for x in scelte if not esclusa_dal_testo(x, testo)]
    if len(buone) >= 2 or len(buone) == len(scelte):
        return buone
    tolte = [x for x in scelte if x not in buone]
    return [x for x in scelte if x in buone or x in tolte[:2 - len(buone)]]


# ------------------------------------------------------------------------------------------- materie (domande vaghe)
# Le materie che Lex tratta, nell'ordine in cui si elencano quando la domanda non dà alcun indizio.
MATERIE: tuple[tuple[str, str], ...] = (
    ("contratti", "contratti e obbligazioni (inadempimento, vizi, recesso, consumatori)"),
    ("esecuzione", "recupero dei crediti ed esecuzione (decreto ingiuntivo, precetto, pignoramento, opposizioni)"),
    ("processo", "processo civile (citazione, comparsa, appello, cassazione, misure cautelari)"),
    ("lavoro", "lavoro e previdenza (licenziamento, retribuzioni, pubblico impiego, INPS)"),
    ("famiglia", "famiglia (separazione, divorzio, figli, mantenimento)"),
    ("successioni", "successioni (eredità, rinuncia, legittima, divisione)"),
    ("locazione", "locazioni (sfratto, canoni, disdetta)"),
    ("diritti reali", "condominio, proprietà e possesso"),
    ("responsabilita", "risarcimento del danno (sinistri, responsabilità sanitaria, cose in custodia, diffamazione)"),
    ("penale", "penale (querela, impugnazioni, riti alternativi, misure cautelari)"),
    ("tributario", "tributario (avvisi di accertamento, cartelle, ricorso, appello, autotutela)"),
    ("amministrativo", "amministrativo (ricorso al TAR, accesso agli atti, silenzio, immigrazione)"),
    ("sanzioni", "sanzioni amministrative (verbali del codice della strada, ordinanze-ingiunzione)"),
    ("impresa", "banca, società, crisi d'impresa e protezione dei dati personali"),
    ("stragiudiziale", "mediazione, negoziazione assistita e transazione"),
)
_NOME_MATERIA = dict(MATERIE)
# Parole del testo che indicano una materia anche quando gli esempi vicini non aiutano.
_INDIZI: tuple[tuple[str, re.Pattern], ...] = (
    ("contratti", re.compile(r"contratt|caparra|preliminare|acquist|vendit|fornitur|appalt|garanzia")),
    ("esecuzione", re.compile(r"precett|pignor|decreto ingiuntiv|credit|debit|fattur")),
    ("lavoro", re.compile(r"lavor|licenzi|datore|stipend|\binps\b|pension")),
    ("famiglia", re.compile(r"separa|divorzi|\bfigli|mantenim|coniug|mogli|marit")),
    ("successioni", re.compile(r"eredit|testament|defunt|success")),
    ("locazione", re.compile(r"affitt|locazion|inquilin|sfratt|canone")),
    ("diritti reali", re.compile(r"condomin|confin|servitu|usucap|vicin")),
    ("responsabilita", re.compile(r"risarc|\bdanni\b|incident|sinistr|infortun")),
    ("penale", re.compile(r"penal|\breat|querel|denunc|imputat|indagat|arrest")),
    ("tributario", re.compile(r"tribut|\bfisc|cartell|accertament|agenzia delle entrate|\btass")),
    ("amministrativo", re.compile(r"\btar\b|comune|amministrativ|permesso|concorso")),
    ("sanzioni", re.compile(r"multa|verbale|autovelox|sanzion")),
    ("processo", re.compile(r"tribunale|causa|giudice|ricors|impugn|appell|sentenz|notific|citazion|udienza")),
)
QUANTE_MATERIE = 5


def materie_possibili(testo: str, regole: list[str] | tuple[str, ...] = ()) -> tuple[str, ...]:
    """I nomi delle materie da proporre per una domanda vaga: prima quelle indicate dalle parole del testo, poi quelle
    degli strumenti più vicini; con pochi indizi, anche le materie principali. Mai più di QUANTE_MATERIE."""
    from .significato import area

    t = piano(testo)
    chiavi: list[str] = [k for k, espr in _INDIZI if espr.search(t)]
    for r in regole:
        a = area(r) if r else None
        if a in _NOME_MATERIA and a not in chiavi:
            chiavi.append(a)
    if len(chiavi) < 3:
        # Pochi indizi: si aggiungono le materie principali, perché l'avvocato trovi comunque la sua.
        chiavi += [k for k, _nome in MATERIE if k not in chiavi]
    return tuple(_NOME_MATERIA[k] for k in chiavi[:QUANTE_MATERIE])
