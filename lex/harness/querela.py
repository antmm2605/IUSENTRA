"""La querela accanto all'azione civile: quando il fatto raccontato è anche un reato procedibile a querela.

Chi è stato diffamato (o ha subito un altro reato procedibile a querela) e chiede dei danni ha davanti due strade, e una
ha un termine breve: il diritto di querela non si può più esercitare decorsi tre mesi dal giorno della notizia del fatto
(art. 124 c.p., «salvo che la legge disponga altrimenti»); la diffamazione è punibile a querela della persona offesa
(art. 597 c.p.). Un parere che parli solo della causa civile (prescrizione di cinque anni) lascia scadere la querela.
Per questo Lex propone sempre la querela, con il suo termine, accanto all'azione civile o prima di essa:

- nella risposta di una regola non penale (``accanto``): un punto nei termini e un passo in «Cosa fare»;
- nella domanda di precisazione (``nota`` e ``scelta_da_aggiungere``): la querela è fra le scelte e il termine è scritto.

Norme lette nella biblioteca vigente (codici_leggi.sqlite, 26/11/2026): artt. 120, 124, 595 e 597 c.p.; per furto, truffa,
appropriazione indebita e lesioni la legge prevede la querela con casi di procedibilità d'ufficio (artt. 624, 640, 646 e
582 c.p.): Lex lo dice in forma condizionale. Termini diversi dai tre mesi: sei mesi per gli atti persecutori e per la
diffusione illecita di immagini (artt. 612-bis e 612-ter c.p.), dodici mesi per la violenza sessuale (art. 609-septies
c.p.): testi vigenti letti nella stessa biblioteca il 28/11/2026 e aggiunti all'archivio delle norme dell'harness
(norme_materie.py). Per questi reati Lex non afferma mai i tre mesi: scrive il termine speciale con la sua norma
(``SPECIALI``).
Mai dal lato di chi è accusato: a chi è stato querelato non si propone di querelare.
"""
from __future__ import annotations

import re

from .modello import Analisi, Punto, Rif
from .norme import piano

DIFFAMAZIONE, ALTRO_REATO, TERMINE_SPECIALE = "diffamazione", "altro reato", "termine speciale"

_DIFFAMAZIONE = re.compile(
    r"diffam|recension\w* (?:fals|offensiv|denigrator)|post (?:offensiv|denigrator)|articolo (?:offensiv|denigrator)|"
    r"(?:scritt|pubblicat|dett|post)\w*[^.]{0,80}(?:sono un|e un|siamo dei?|sia un)\s*(?:ladr|truffator|delinquent|incapac|"
    r"disonest|imbroglion)|offes\w*[^.]{0,40}reputazion|reputazion\w*[^.]{0,40}(?:offes|les|rovinat)|sputtan|"
    r"(?:fals\w*|menzogn\w*|calunni\w*)[^.]{0,40}(?:sui social|su facebook|su instagram|su google|in chat|sul giornale|online)")
# Diffamazione raccontata senza nominarla: a chi scrive si attribuisce un fatto o un epiteto (art. 595 c.p.: «offende
# l'altrui reputazione») e il testo dice che l'hanno saputo o letto più persone (gruppo, social, giornale, clienti).
_ATTRIBUZIONE = re.compile(
    r"dat\w* (?:del|della|dei|delle) (?:ladr|truffator|delinquent|incapac|disonest|imbroglion|spacciator|bugiard|evasor|"
    r"criminal)|(?:va|vanno|andava) (?:dicendo|raccontando)|(?:racconta|dice|dicono|raccontano)\w* in giro|"
    r"(?:scritt|scriv\w*|pubblicat|dett|post\w*|raccont\w*|dicendo|dice|detto)[^.]{0,60}\bche (?:sono|siamo|io |il mio |"
    r"la mia |mio |mia |maltratt|rub|falsific|spacc|vend|evad|non pag|truff|picchi)|"
    r"accusat\w* di (?:aver|avere|essere)|(?:rovin|distrugg|led|les)\w*[^.]{0,20}reputazion|"
    r"(?:sono un|e un|siamo dei?|sia un)\s*(?:ladr|truffator|delinquent|incapac|disonest|imbroglion|spacciator|criminal)")
_PUBBLICO = re.compile(
    r"facebook|instagram|tiktok|social|whatsapp|telegram|forum|\bblog|giornal|articol|quotidian|\bpost\b|gruppo|\bchat\b|"
    r"\bmail\b|ai clienti|in giro|a tutti|davanti a tutti|in riunione|recension|pagina|sul web|online|in rete|bacheca")
# Reati per i quali il codice prevede la querela della persona offesa (con casi di procedibilità d'ufficio).
_ALTRO_REATO = re.compile(
    r"truffat|\btruffa\b|appropriazione indebita|si e (?:appropriat|tenut)\w*[^.]{0,40}(?:soldi|denaro|somm|ben)|"
    r"\bfurto\b|derubat|mi (?:ha|hanno) rubat|lesioni|percoss|picchiat|pres[oa] a (?:pugni|schiaffi|calci)|minacciat|"
    r"\bminacc[ei]\b|(?:danneggiat|rigat|squarciat|sfregiat|rott)\w*[^.]{0,30}(?:apposta|volontariamente|per dispetto)")
# Reati con un termine di querela diverso dai tre mesi: (parole del testo, norma, termine, reato, parole della norma).
SPECIALI: tuple[tuple[re.Pattern, str, str, str, str], ...] = (
    (re.compile(r"violenza sessuale|abus\w* sessual|stupr|609"), "cp:609septies", "dodici mesi", "violenza sessuale",
     "e' di ((dodici)) mesi"),          # parole del testo vigente, con i segni di modifica di Normattiva
    (re.compile(r"revenge porn|(?:foto|video|immagini)[^.]{0,40}(?:intim|sessual|hard)|612 ?ter"), "cp:612ter", "sei mesi",
     "diffusione illecita di immagini o video sessualmente espliciti", "Il termine per la proposizione della querela e' di sei mesi"),
    (re.compile(r"stalk|atti persecutori|perseguit(?:at|ar|and|ino)|\b(?:mi|ci|ti|la|lo|li|le) perseguit|pedina|612 ?bis"), "cp:612bis", "sei mesi", "atti persecutori",
     "Il termine per la proposizione della querela e' di sei mesi"),
)


def speciale(testo: str) -> tuple[str, str, str, str] | None:
    """(norma, termine, reato, parole della norma) del reato con termine speciale di cui parla il testo, o None."""
    t = piano(testo)
    return next(((chiave, termine, reato, ancora) for espr, chiave, termine, reato, ancora in SPECIALI if espr.search(t)), None)


_TERMINE_SPECIALE = re.compile(
    r"stalk|atti persecutori|perseguit(?:at|ar|and|ino)|\b(?:mi|ci|ti|la|lo|li|le) perseguit|pedina|violenza sessuale|abus\w* sessual|stupr|revenge porn|"
    r"(?:foto|video|immagini)[^.]{0,40}(?:intim|sessual|hard)|612 ?bis|612 ?ter|609")
# Chi scrive (o il suo cliente) è l'accusato, non la persona offesa.
_ACCUSATO = re.compile(
    r"mi (?:ha|hanno) (?:querelat|denunciat)|(?:ci|lo|la|li) (?:ha|hanno) (?:querelat|denunciat)|"
    r"(?:ricevut|notificat)\w* (?:una |la |un )?(?:querela|denuncia|avviso di garanzia|citazione|atto di citazione)|"
    r"\bimputat|\bindagat|\bquerelat[oaie]\b|(?:sono|e|sei|siamo|siete|stat[oaie]|viene|vengo|venga) accusat\w* di|citat\w* (?:in giudizio |in causa )?per diffamazion|"
    r"(?:chiede|chiedono|vuole|vogliono)\w*[^.]{0,30}danni[^.]{0,30}(?:a me|al mio|alla mia|al cliente|alla cliente)|"
    r"difend\w*[^.]{0,40}(?:accus|querel|diffamazion)|mi accus|ci accus|convenut|(?<!farlo )(?<!farla )(?<!farli )(?<!venga )(?<!sia )(?<!essere )condann|\bassolt|custodia cautelare|"
    r"\barrest|patteggi|\bpena\b|mio assistito e (?:accusat|sotto processo)")
# La querela c'è già (si chiede di rimetterla, di opporsi all'archiviazione, di costituirsi parte civile).
_GIA_PROPOSTA = re.compile(
    r"(?:ho|ha|abbiamo|hanno|avevo|aveva) (?:gia )?(?:presentat|sport|propost|fatt|depositat)\w* (?:la |una |regolare )?(?:querela|denuncia)|"
    r"ritirar\w*|rimetter\w*|remission|archiviazion|archiviar|parte civile|(?:mia|nostra|sua) (?:querela|denuncia)|"
    # A parole: la denuncia c'è già e la procura vuole chiudere.
    r"(?:ho|abbiamo|avevo|avevamo) (?:gia )?(?:denunciat|querelat)|(?:sono|siamo) (?:gia )?andat\w* (?:dai carabinieri|alla polizia|"
    r"in questura|in procura)|(?:procura|\bpm\b|pubblico ministero|magistrat)[^.]{0,80}(?:chiuder|chiud\w* (?:il|la)|"
    r"mettere da parte|non procedere|lasciar\w* cadere)")
# Regole che già trattano la querela o un processo penale: non serve l'avviso.
_GIA_PENALE = frozenset({"termine_querela", "pen_querela", "pen_remissione_querela", "pen_opposizione_archiviazione"})
_TESTO_124 = "decorsi tre mesi dal giorno della notizia del fatto"
# La querela è chiesta in modo esplicito: nella risposta di una regola civile il suo termine va in testa alla conclusione.
_CHIESTA = re.compile(r"querel|denunci|sporgere|procedere penalmente")
# La querela è chiesta senza nominarla: il cliente racconta il fatto e chiede che l'autore sia punito penalmente (la
# querela è la manifestazione della volontà che si proceda, art. 336 c.p.p.). «Condannare» vale solo se non è a pagare.
_PUNIZIONE = re.compile(
    r"\bpunit|\bpunir|\bpunisc|punizion|\bpenalment|(?:giudice|giustizia|sede|processo|tribunale|procedimento|via) penal|"
    r"\bprocessat|sotto processo|a processo|perseguit\w*[^.]{0,20}(?:penal|legge)|\bperseguir|"
    r"(?:dai|ai) carabinieri|alla polizia|in questura|in procura|alla procura|"
    r"(?:farl\w*|venga|sia|essere) condannat\w*(?![^.]{0,25}(?:a pagar|a risarc|al risarc|ai danni|alle spese|a restitu))|"
    r"farl\w* condannare(?![^.]{0,25}(?:a pagar|a risarc|al risarc|ai danni|alle spese|a restitu))|"
    r"in galera|in carcere|(?:risponda|rispondere|paghi|pagare)[^.]{0,40}penal|"
    r"(?:sanzionat|punit)\w*[^.]{0,20}(?:penal|legge)")
# Chi chiede solo i danni o dice di non volere il penale: resta la regola civile (la querela solo come nota, con il suo
# termine, se la persona offesa cambiasse idea). La negazione prevale sempre sulla richiesta di punizione.
_PENALE_PAROLA = r"(?:istituto escluso qd|\bdenunc|\bquerel|\bpenal|\bprocura\b|\bcarabinier|\bpolizia|\bpunir|\bpunit|\bprocess|\bgalera|\bcarcere|\bsporgere)"
_SOLO_CIVILE = re.compile(
    r"\bsolo (?:essere |venire |ottenere |avere |chiedere |che mi (?:paghi|risarcisca) )?(?:i |il |un |dei |del |al |la |una )?"
    r"(?:danni|risarc|soldi|civile|in sede civile|causa civile|ristoro)|"
    r"soltanto (?:i |il |al )?(?:danni|risarc|soldi|civile)|unicamente (?:i |il )?(?:danni|risarc)|"
    r"\bnon (?!so se|sappiamo se|sa se|sanno se)(?:voglio|vogliamo|vuole|vogliono|intendo|intende|intendiamo|desidero|desidera|"
    r"interessa|mi interessa|ci interessa|gli interessa|le interessa|ho intenzione di|ha intenzione di|abbiamo intenzione di|"
    r"cerco|cerca|chiedo|chiede|chiediamo|serve|mi serve|ci serve|e il caso di|la|il|una|un)\b[^.;]{0,40}" + _PENALE_PAROLA + r"|"
    r"(?:\bniente|\bnessuna|\bnessun|\bsenza|\bevitare|\bevitiamo|\bescludo|\besclude|\bescluso|\besclusa|\bno a|\bno al|\bno alla)\b"
    r"[^.;]{0,25}" + _PENALE_PAROLA + r"|"
    r"(?:denuncia|querela|penale)[^.;]{0,12}\bno\b|lasci\w* (?:stare|perdere) (?:il penale|la denuncia|la querela|le denunce)")


def solo_civile(testo: str) -> bool:
    """Chi scrive chiede solo il risarcimento o dice di non volere la denuncia o la querela. Toglie soltanto la querela:
    gli altri strumenti penali restano (riconoscimento._senza_la_querela)."""
    return bool(_SOLO_CIVILE.search(piano(testo)))


def persona_offesa(testo: str) -> bool:
    """Chi scrive (o il cliente) è la persona offesa, non l'indagato o l'imputato, e non chiede una difesa."""
    from .ambito import parla_l_accusato

    return not parla_l_accusato(testo)


def chiesta(testo: str) -> bool:
    """La querela è chiesta, in modo esplicito o chiedendo che l'autore sia punito penalmente."""
    t = piano(testo)
    return bool(_CHIESTA.search(t) or _PUNIZIONE.search(t)) and not _SOLO_CIVILE.search(t)


def da_proporre(testo: str) -> bool:
    """Chi scrive è la persona offesa di un reato a querela e chiede che l'autore sia punito (con o senza la parola
    «querela»), non solo i danni: lo strumento è la querela, con il suo termine (artt. 120, 124 e 336)."""
    return reato_a_querela(testo) is not None and chiesta(testo)


def reato_a_querela(testo: str) -> str | None:
    """Il fatto raccontato è un reato per cui serve la querela? ``DIFFAMAZIONE``, ``ALTRO_REATO``, ``TERMINE_SPECIALE``
    (reato con un termine di querela diverso dai tre mesi) oppure None. None anche quando chi scrive è l'accusato."""
    t = piano(testo)
    if _ACCUSATO.search(t) or _GIA_PROPOSTA.search(t):
        return None
    if _TERMINE_SPECIALE.search(t):
        return TERMINE_SPECIALE
    if _DIFFAMAZIONE.search(t) or (_ATTRIBUZIONE.search(t) and _PUBBLICO.search(t)):
        return DIFFAMAZIONE
    if _ALTRO_REATO.search(t):
        return ALTRO_REATO
    return None


def accanto(a: Analisi, testo: str) -> bool:
    """Aggiunge all'analisi di una regola non penale la querela con il suo termine. True se l'ha aggiunta."""
    from .ambito import PENALE, rito

    tipo = reato_a_querela(testo)
    if tipo == TERMINE_SPECIALE and a.regola in ("pen_querela", "termine_querela"):
        return _termine_speciale(a, testo)
    if tipo is None or a.regola in _GIA_PENALE or rito(a.regola) == PENALE:
        return False
    if any("querela" in p.testo.lower() and "tre mesi" in p.testo.lower() for p in [*a.termini, *a.conclusione]):
        return False
    if tipo == TERMINE_SPECIALE:
        chiave, termine, reato, ancora = speciale(testo)
        (a.conclusione if chiesta(testo) else a.termini).insert(0, Punto(
            f"Querela: per il reato di {reato} il termine per proporre la querela è di {termine}, non quello ordinario di "
            "tre mesi; decorre dal giorno della notizia del fatto. Va valutata prima dell'azione civile o insieme ad essa; "
            "la legge prevede anche casi in cui si procede d'ufficio.",
            [Rif(chiave, ancora), Rif("cp:124", "Salvo che la legge disponga altrimenti")]))
        a.cosa_fare.insert(0, f"Decidere subito con il cliente se proporre querela: accertare la data in cui ha avuto "
                              f"notizia del fatto e contare i {termine}.")
        return True
    dove = a.conclusione if chiesta(testo) else a.termini      # chiesta in modo esplicito: in testa alla risposta
    if tipo == DIFFAMAZIONE:
        dove.insert(0, Punto(
            "Querela: la diffamazione è punibile a querela della persona offesa e il diritto di querela si perde decorsi "
            "tre mesi dal giorno della notizia del fatto. È il termine più breve: va valutata prima dell'azione civile o "
            "insieme ad essa.", [Rif("cp:597", "a querela della persona offesa"), Rif("cp:124", _TESTO_124)]))
    else:
        dove.insert(0, Punto(
            "Querela: se il fatto è un reato procedibile a querela della persona offesa, il diritto di querela si perde "
            "decorsi tre mesi dal giorno della notizia del fatto, salvo che la legge disponga altrimenti. È il termine più "
            "breve: va valutata prima dell'azione civile o insieme ad essa.",
            [Rif("cp:120", "ha diritto di querela"), Rif("cp:124", _TESTO_124)]))
    a.cosa_fare.insert(0, "Decidere subito con il cliente se proporre querela: accertare la data in cui ha avuto notizia "
                          "del fatto e contare i tre mesi; nessun accordo o atto incompatibile con la volontà di querelare "
                          "prima della decisione (vale come rinuncia tacita).")
    a.avvertenze.append(Punto("Non si può più proporre querela se c'è stata rinuncia espressa o tacita; è rinuncia tacita "
                              "il compimento di fatti incompatibili con la volontà di querelarsi.",
                              [Rif("cp:124", "fatti incompatibili con la volonta' di querelarsi")]))
    return True


def _termine_speciale(a: Analisi, testo: str) -> bool:
    """Regola della querela per un reato con un termine diverso dai tre mesi (atti persecutori, immagini sessualmente
    esplicite, violenza sessuale): i punti che danno i tre mesi (e la data calcolata su di essi) si tolgono e in testa va
    il termine speciale con la sua norma. Mai i tre mesi per lo stalking."""
    chiave, termine, reato, ancora = speciale(testo)
    if any(termine in p.testo for p in a.conclusione):
        return False
    a.conclusione = [p for p in a.conclusione if "tre mesi" not in p.testo and "querela entro" not in p.testo]
    a.conclusione.insert(0, Punto(
        f"Per il reato di {reato} il termine per proporre la querela è di {termine}, non quello ordinario di tre mesi: "
        "decorre dal giorno della notizia del fatto. La legge prevede anche casi in cui si procede d'ufficio.",
        [Rif(chiave, ancora), Rif("cp:124", "Salvo che la legge disponga altrimenti")]))
    a.cosa_fare.insert(0, f"Accertare la data in cui il cliente ha avuto notizia del fatto e contare i {termine}.")
    if a.rimedio and "tre mesi" in a.rimedio:
        a.rimedio = a.rimedio.replace("tre mesi", termine)
    return True


def scelta_da_aggiungere(testo: str, scelte: list[str] | tuple[str, ...]) -> str | None:
    """La regola della querela da mettere fra le scelte di una precisazione, se il testo parla di diffamazione, chi scrive
    è la persona offesa e nessuna delle scelte è già la querela. Per gli altri reati basta la nota: la querela dipende dal
    reato e dalle sue aggravanti, e una scelta in più toglierebbe posto allo strumento civile chiesto."""
    if (reato_a_querela(testo) != DIFFAMAZIONE or solo_civile(testo)
            or any(x in ("pen_querela", "termine_querela") for x in scelte)):
        return None
    return "pen_querela"


def nota(testo: str) -> str:
    """La riga da aggiungere alla domanda di precisazione: la querela e il suo termine, comunque scelga l'avvocato."""
    tipo = reato_a_querela(testo)
    if tipo is None:
        return ""
    if tipo == TERMINE_SPECIALE:
        chiave, termine, reato, _ancora = speciale(testo)
        from .norme import NORME

        return (f"- Attenzione alla querela: per il reato di {reato} il termine per proporre la querela è di {termine} "
                f"({NORME[chiave].citazione}), non quello ordinario di tre mesi (art. 124 c.p.). Valutala prima dell'azione "
                "civile o insieme ad essa.")
    quale = ("la diffamazione è punibile a querela della persona offesa (art. 597 c.p.)" if tipo == DIFFAMAZIONE
             else "se il fatto è un reato procedibile a querela")
    return (f"- Attenzione alla querela: {quale}; la querela va proposta entro tre mesi dal giorno della notizia del fatto "
            "(art. 124 c.p.). È il termine più breve: valutala prima dell'azione civile o insieme ad essa.")
