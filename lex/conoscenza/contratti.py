"""Schede dei contratti: giudice e rito, termini, rimedi e presupposti scritti da avvocato sul testo vigente.

Regola del completamento (lotto contratti): si scrive solo ciò che il testo vigente dice in modo espresso, con le parole
della norma come ancora (il controllore di Lex le cerca nel testo, come per ogni altra voce). Le voci entrano solo nelle
sezioni che le regole di Lex e le frasi delle norme dell'istituto hanno lasciato vuote.

- **Giudice e rito** delle cause sul contratto: valore (artt. 7, 9 e 12 c.p.c.), foro (artt. 18, 19, 20, 28 e 29 c.p.c.;
  art. 1341 c.c. per le condizioni generali; art. 33, comma 2, lett. u, cod. consumo per il consumatore), rito (artt. 163,
  281-decies e 316 c.p.c.), condizione di procedibilità (mediazione dell'art. 5 d.lgs. 28/2010 solo per i contratti che
  l'articolo nomina; negoziazione assistita dell'art. 3 d.l. 132/2014 per le domande di pagamento fino a cinquantamila
  euro, con le sue esclusioni). Regole proprie: rito del lavoro per l'agenzia (artt. 409, n. 3, 413 e 414 c.p.c.), rito
  locatizio e foro dell'immobile per il comodato di immobili urbani (artt. 447-bis e 21 c.p.c.).
- **Termini, rimedi, presupposti**: solo le frasi dell'istituto con un termine, un'azione o una fattispecie espressi
  (per esempio art. 1442 c.c., cinque anni per l'annullamento; art. 1957 c.c., sei mesi per le istanze contro il debitore).

Dove il testo non basta (nessun termine proprio, rinvio dubbio, contratto che l'art. 5 d.lgs. 28/2010 forse non comprende)
la sezione resta vuota e la lacuna è dichiarata con il motivo.
"""
from __future__ import annotations

from lex.harness.modello import Punto, Rif

ETICHETTA_GIUDICE = "Giudice e rito delle cause sul contratto (c.p.c.)"
ETICHETTA_PROPRIA = "Regola propria del contratto (testo vigente)"

V = tuple[str, str, tuple[tuple[str, str], ...], str]      # (sezione, testo, ((chiave, ancora), …), etichetta)


def _g(testo: str, *rif: tuple[str, str]) -> V:
    return ("giudice_rito", testo, rif, ETICHETTA_GIUDICE)


def _p(sezione: str, testo: str, *rif: tuple[str, str]) -> V:
    return (sezione, testo, rif, ETICHETTA_PROPRIA)


# --------------------------------------------------------------------------------------------- giudice e rito comuni
VALORE = _g(
    "Giudice per valore: nelle cause sull'esistenza, la validità o la risoluzione del contratto il valore si determina sulla "
    "parte del rapporto che è in contestazione. Il giudice di pace è competente per le cause relative a beni mobili di "
    "valore non superiore a diecimila euro, se la legge non le attribuisce a un altro giudice; per le altre, e per ogni "
    "causa di valore indeterminabile, è competente il tribunale.",
    ("cpc:12", "Il valore delle cause relative all'esistenza, alla validità o alla risoluzione di un rapporto giuridico "
               "obbligatorio si determina in base a quella parte del rapporto che è in contestazione"),
    ("cpc:7", "Il giudice di pace e' competente per le cause relative a beni mobili di valore non superiore a diecimila euro"),
    ("cpc:9", "Il tribunale e' competente per tutte le cause che non sono di competenza di altro giudice"),
    ("cpc:9", "per ogni causa di valore indeterminabile"))
FORO = _g(
    "Foro (salvo il consumatore, voce che segue): è competente il giudice del luogo di residenza o di domicilio del convenuto (della sede, se è una persona "
    "giuridica) e, per le cause relative a diritti di obbligazione, anche il giudice del luogo in cui l'obbligazione è sorta "
    "o deve eseguirsi. Le parti possono derogare alla competenza per territorio solo con atto scritto riferito ad affari "
    "determinati, e il foro scelto è esclusivo solo se lo dicono espressamente; nelle condizioni generali di contratto la "
    "deroga alla competenza non ha effetto se non è approvata specificamente per iscritto.",
    ("cpc:18", "e' competente il giudice del luogo in cui il convenuto ha la residenza o il domicilio"),
    ("cpc:19", "qualora sia convenuta una persona giuridica, e' competente il giudice del luogo dove essa ha sede"),
    ("cpc:20", "Per le cause relative a diritti di obbligazione e' anche competente il giudice del luogo in cui e' sorta o "
               "deve eseguirsi l'obbligazione dedotta in giudizio"),
    ("cpc:29", "deve riferirsi ad uno o più affari determinati e risultare da atto scritto"),
    ("cpc:29", "L'accordo non attribuisce al giudice designato competenza esclusiva quando ciò non è espressamente stabilito"),
    ("cc:1341", "se non sono specificamente approvate per iscritto"),
    ("cc:1341", "deroghe alla competenza dell'autorita' giudiziaria"))
CONSUMATORE = _g(
    "Contratto con un consumatore: il foro dell'obbligazione e i fori convenzionali non valgono contro di lui. Per le "
    "controversie sui diritti dei consumatori nei contratti (informazioni, contratti a distanza e negoziati fuori dei locali "
    "commerciali, recesso) la competenza territoriale inderogabile è del giudice del luogo di residenza o di domicilio del "
    "consumatore; negli altri contratti si presume vessatoria, fino a prova contraria, la clausola che fissa il foro in un "
    "luogo diverso dalla sua residenza o dal suo domicilio elettivo. Non è vessatoria la clausola che è stata oggetto di "
    "trattativa individuale; nei contratti su moduli o formulari è il professionista a doverla dimostrare.",
    ("dlgs206:66bis", "la competenza territoriale inderogabile e' del giudice del luogo di residenza o di domicilio del "
                      "consumatore"),
    ("dlgs206:33", "Si presumono vessatorie fino a prova contraria le clausole che hanno per oggetto, o per effetto, di"),
    ("dlgs206:33", "stabilire come sede del foro competente sulle controversie localita' diversa da quella di residenza o "
                   "domicilio elettivo del consumatore"),
    ("dlgs206:34", "Non sono vessatorie le clausole o gli elementi di clausola che siano stati oggetto di trattativa "
                   "individuale"),
    ("dlgs206:34", "incombe sul professionista l'onere di provare che le clausole"))
RITO = _g(
    "Rito: davanti al tribunale la domanda si propone con citazione; si introduce con il procedimento semplificato quando i "
    "fatti non sono controversi, la domanda si fonda su prova documentale, è di pronta soluzione o richiede un'istruzione "
    "non complessa (nelle cause del tribunale in composizione monocratica anche fuori di questi casi). Davanti al giudice di "
    "pace la domanda si propone nelle forme del procedimento semplificato.",
    ("cpc:163", "La domanda si propone mediante citazione a comparire a udienza fissa"),
    ("cpc:281decies", "Quando i fatti di causa non sono controversi, oppure quando la domanda e' fondata su prova "
                      "documentale, o e' di pronta soluzione o richiede un'istruzione non complessa"),
    ("cpc:281decies", "Nelle sole cause in cui il tribunale giudica in composizione monocratica, il giudizio puo' essere "
                      "introdotto nelle forme del procedimento semplificato anche se non ricorrono i presupposti"),
    ("cpc:316", "Davanti al giudice di pace la domanda si propone nelle forme del procedimento semplificato di cognizione"))
NEGOZIAZIONE = _g(
    "Prima della causa, negoziazione assistita: chi vuole chiedere in giudizio il pagamento, a qualsiasi titolo, di somme "
    "non superiori a cinquantamila euro deve invitare l'altra parte, tramite il suo avvocato, a una convenzione di "
    "negoziazione assistita; è condizione di procedibilità, eccepita dal convenuto a pena di decadenza o rilevata dal "
    "giudice non oltre la prima udienza. Non vale per i contratti fra professionisti e consumatori, per le materie della "
    "mediazione obbligatoria, per il decreto ingiuntivo e la sua opposizione, e quando la parte può stare in giudizio "
    "personalmente.",
    ("dl132:3", "chi intende proporre in giudizio una domanda di pagamento a qualsiasi titolo di somme non eccedenti "
                "cinquantamila euro"),
    ("dl132:3", "L'improcedibilita' deve essere eccepita dal convenuto, a pena di decadenza, o rilevata d'ufficio dal "
                "giudice, non oltre la prima udienza"),
    ("dl132:3", "Il presente comma non si applica alle controversie concernenti obbligazioni contrattuali derivanti da "
                "contratti conclusi tra professionisti e consumatori"),
    ("dl132:3", "nei procedimenti per ingiunzione, inclusa l'opposizione"),
    ("dl132:3", "La disposizione di cui al comma 1 non si applica quando la parte puo' stare in giudizio personalmente"))


def _mediazione(materia: str, ancora: str, condizione: str = "") -> V:
    return ("giudice_rito",
            f"Prima della causa, mediazione obbligatoria: per le controversie in materia di {materia}{condizione} chi vuole "
            "agire in giudizio deve prima esperire il procedimento di mediazione. È condizione di procedibilità della "
            "domanda, eccepita dal convenuto a pena di decadenza o rilevata d'ufficio dal giudice non oltre la prima "
            "udienza; non vale nel procedimento per decreto ingiuntivo (fino alla pronuncia sulla provvisoria esecuzione) e "
            "non impedisce i provvedimenti urgenti e cautelari.",
            (("dlgs28:5", ancora),
             ("dlgs28:5", "e' tenuto preliminarmente a esperire il procedimento di mediazione"),
             ("dlgs28:5", "L'improcedibilita' e' eccepita dal convenuto, a pena di decadenza, o rilevata d'ufficio dal giudice "
                          "non oltre la prima udienza"),
             ("dlgs28:5", "nei procedimenti per ingiunzione, inclusa l'opposizione, fino alla pronuncia sulle istanze di "
                          "concessione e sospensione della provvisoria esecuzione"),
             ("dlgs28:5", "non preclude in ogni caso la concessione dei provvedimenti urgenti e cautelari")),
            "Condizione di procedibilità del contratto (art. 5 d.lgs. 28/2010)")


MED_ASSICURAZIONE = _mediazione("contratti assicurativi", "contratti assicurativi, bancari e finanziari")
MED_COMODATO = _mediazione("comodato", "locazione, comodato, affitto di aziende")
MED_SOMMINISTRAZIONE = _mediazione("somministrazione", "rete, somministrazione, societa' di persone e subfornitura")
MED_MUTUO = _mediazione("contratti bancari e finanziari", "contratti assicurativi, bancari e finanziari",
                        " (il mutuo concluso con una banca o un intermediario finanziario)")

AGENZIA = (
    ("giudice_rito",
     "Rito del lavoro: le controversie sul rapporto di agenzia e di rappresentanza commerciale seguono il processo del lavoro "
     "quando il rapporto si concreta in una prestazione d'opera continuativa e coordinata, prevalentemente personale, anche "
     "se non subordinata. È competente il tribunale in funzione di giudice del lavoro del luogo in cui si trova il "
     "domicilio dell'agente; la domanda si propone con ricorso. Se la prestazione dell'agente non è prevalentemente "
     "personale valgono le regole ordinarie riportate sotto.",
     (("cpc:409", "rapporti di agenzia, di rappresentanza commerciale ed altri rapporti di collaborazione che si concretino "
                  "in una prestazione di opera continuativa e coordinata, prevalentemente personale, anche se non a "
                  "carattere subordinato"),
      ("cpc:413", "Le controversie previste dall'articolo 409 sono in primo grado di competenza del tribunale in funzione "
                  "di giudice del lavoro"),
      ("cpc:413", "Competente per territorio per le controversie previste dal numero 3) dell'articolo 409 e' il giudice nella "
                  "cui circoscrizione si trova il domicilio dell'agente"),
      ("cpc:414", "La domanda si propone con ricorso")),
     "Regola propria del contratto (testo vigente)"),
)
COMODATO_IMMOBILI = (
    ("giudice_rito",
     "Comodato di immobili urbani: la causa segue il rito delle locazioni (le norme del processo del lavoro richiamate "
     "dall'art. 447-bis c.p.c.), è competente il giudice del luogo dove si trova l'immobile e sono nulle le clausole di "
     "deroga alla competenza. Le regole che seguono valgono per il comodato di beni mobili.",
     (("cpc:447bis", "Le controversie in materia di locazione e di comodato di immobili urbani e quelle di affitto di aziende "
                     "sono disciplinate dagli articoli 414"),
      ("cpc:447bis", "Sono nulle le clausole di deroga alla competenza"),
      ("cpc:21", "per le cause in materia di locazione e comodato di immobili e di affitto di aziende")),
     "Regola propria del contratto (testo vigente)"),
)

_COMUNI = (VALORE, FORO, CONSUMATORE, RITO)
# Schede la cui sezione «Giudice e rito» ha già voci che non riguardano il giudice (art. 1943 c.c., domicilio del
# fideiussore): le voci comuni si scrivono lo stesso (quarta revisione).
GIUDICE_SEMPRE = {"ist-cc-fideiussione-disposizioni-generali"}
GIUDICE_DIRITTI_REALI = _g(
    "Azione reale su un immobile (rivendica, accertamento della proprietà): è competente il giudice del luogo dove si trova "
    "l'immobile e, trattandosi di diritti reali, prima della causa va esperita la mediazione obbligatoria (condizione di "
    "procedibilità); la negoziazione assistita non serve.",
    ("cpc:21", "Per le cause relative a diritti reali su beni immobili"),
    ("cpc:21", "e' competente il giudice del luogo dove e' posto l'immobile o l'azienda"),
    ("dlgs28:5", "in materia di condominio, diritti reali, divisione"),
    ("dlgs28:5", "e' tenuto preliminarmente a esperire il procedimento di mediazione"))
# Istituti dei contratti che hanno un giudice o un rito propri, o una condizione di procedibilità nominata dalla legge.
GIUDICE_PROPRIO: dict[str, tuple[V, ...]] = {
    "ist-cc-contratto-di-agenzia": AGENZIA + _COMUNI,
    "ist-cc-comodato": COMODATO_IMMOBILI + (MED_COMODATO,) + _COMUNI,
    "ist-cc-assicurazione-contro-i-danni": (MED_ASSICURAZIONE,) + _COMUNI,
    "ist-cc-assicurazione-disposizioni-generali": (MED_ASSICURAZIONE,) + _COMUNI,
    "ist-cc-assicurazione-sulla-vita": (MED_ASSICURAZIONE,) + _COMUNI,
    "ist-cc-somministrazione": (MED_SOMMINISTRAZIONE,) + _COMUNI,
    "ist-cc-mutuo": (MED_MUTUO,) + _COMUNI + (NEGOZIAZIONE,),
    "ist-cc-forma-del-contratto": (GIUDICE_DIRITTI_REALI,) + _COMUNI + (NEGOZIAZIONE,),
}
# Nessuna voce: il giudice dipende da una disciplina che il registro non contiene o che va letta caso per caso.
SENZA_GIUDICE: dict[str, str] = {
    "ist-ccii-garanzie-in-favore-degli-acquirenti-di-immobili-da-costruire":
        "le garanzie degli acquirenti di immobili da costruire si fanno valere anche nella crisi del costruttore (codice "
        "della crisi d'impresa): giudice e rito dipendono dalla procedura e vanno letti sul caso",
}
_FIDEIUSSIONE_BANCARIA = (
    "Giudice e rito: se la fideiussione data a una banca rientri fra i «contratti bancari» dell'art. 5 d.lgs. 28/2010 "
    "(mediazione obbligatoria al posto della negoziazione assistita) va verificato; e se il fideiussore è una persona fisica "
    "che garantisce per scopi estranei alla sua attività professionale va verificato se è consumatore (niente negoziazione "
    "assistita, foro del consumatore).")
LACUNE_GIUDICE: dict[str, str] = {
    "ist-cc-professioni-intellettuali":
        "Giudice e rito: per i compensi dell'avvocato c'è il rito speciale dell'art. 14 d.lgs. 150/2011, non presente nel "
        "registro delle norme; se la «opera» dell'art. 5 d.lgs. 28/2010 (mediazione obbligatoria) comprenda la prestazione "
        "d'opera intellettuale va verificato.",
    "ist-cc-appalto": "Giudice e rito: se il contratto d'«opera» nominato dall'art. 5 d.lgs. 28/2010 (mediazione "
                      "obbligatoria) comprenda l'appalto va verificato.",
    "ist-vizi-appalto": "Giudice e rito: se il contratto d'«opera» nominato dall'art. 5 d.lgs. 28/2010 (mediazione "
                        "obbligatoria) comprenda l'appalto va verificato.",
    "ist-cc-fideiussione-disposizioni-generali": "Giudice e rito: se la fideiussione a garanzia di un debito bancario rientri "
                                                 "fra i «contratti bancari» dell'art. 5 d.lgs. 28/2010 (mediazione "
                                                 "obbligatoria) va verificato.",
    "ist-cc-rapporti-tra-creditore-e-fideiussore": _FIDEIUSSIONE_BANCARIA,
    "ist-cc-estinzione-della-fideiussione": _FIDEIUSSIONE_BANCARIA,
}

# --------------------------------------------------------------------------------------------- termini, rimedi, presupposti
_NULLITA_IMPRESCRITTIBILE = _p(
    "termini", "Nullità: l'azione per far dichiarare la nullità del contratto non si prescrive, salvi gli effetti "
               "dell'usucapione e della prescrizione delle azioni di ripetizione.",
    ("cc:1422", "L'azione per far dichiarare la nullita' non e' soggetta a prescrizione, salvi gli effetti dell'usucapione e "
                "della prescrizione delle azioni di ripetizione"))
_NULLITA_AZIONE = _p(
    "rimedi", "Azione di nullità: producono nullità la mancanza di un requisito del contratto (accordo, causa, oggetto, forma "
              "prescritta a pena di nullità), l'illiceità della causa o del motivo comune determinante e la mancanza nell'oggetto "
              "dei requisiti di legge; la nullità può essere fatta valere da chiunque vi ha interesse e rilevata d'ufficio dal "
              "giudice.",
    ("cc:1418", "Producono nullita' del contratto la mancanza di uno dei requisiti indicati dall'art. 1325, l'illiceita' della "
                "causa, l'illiceita' dei motivi nel caso indicato dall'art. 1345"),
    ("cc:1421", "la nullita' puo' essere fatta valere da chiunque vi ha interesse e puo' essere rilevata d'ufficio dal giudice"))
_ANNULLAMENTO_5_ANNI = _p(
    "termini", "Annullamento per vizio del consenso: l'azione si prescrive in cinque anni, che decorrono da quando è cessata la "
               "violenza o è stato scoperto l'errore o il dolo. Chi è convenuto per l'esecuzione del contratto può opporre "
               "l'annullabilità anche dopo che l'azione si è prescritta.",
    ("cc:1442", "L'azione di annullamento si prescrive in cinque anni"),
    ("cc:1442", "Quando l'annullabilita' dipende da vizio del consenso o da incapacita' legale, il termine decorre dal giorno "
                "in cui e' cessata la violenza, e' stato scoperto l'errore o il dolo"),
    ("cc:1442", "L'annullabilita' puo' essere opposta dalla parte convenuta per l'esecuzione del contratto, anche se e' "
                "prescritta l'azione per farla valere"))
# Quarta revisione, errore pieno: per l'incapacità NATURALE (art. 428) il termine decorre dalla conclusione del contratto;
# le decorrenze del secondo comma dell'art. 1442 valgono solo per il vizio del consenso e l'incapacità legale.
_ANNULLAMENTO_INCAPACITA = _p(
    "termini", "Annullamento per incapacità: l'azione si prescrive in cinque anni. Per l'incapacità legale (interdetto, "
               "inabilitato, minore) i cinque anni decorrono da quando è cessato lo stato di interdizione o di inabilitazione o "
               "il minore è diventato maggiorenne. Per l'incapacità d'intendere o di volere di chi non è interdetto (art. 428 "
               "c.c.) decorrono invece dal giorno in cui il contratto è stato concluso, anche se la persona è ancora malata. "
               "Chi è convenuto per l'esecuzione del contratto può opporre l'annullabilità anche dopo che l'azione si è "
               "prescritta.",
    ("cc:1442", "L'azione di annullamento si prescrive in cinque anni"),
    ("cc:1442", "e' cessato lo stato d'interdizione o d'inabilitazione, ovvero il minore ha raggiunto la maggiore eta'"),
    ("cc:1442", "Negli altri casi il termine decorre dal giorno della conclusione del contratto"),
    ("cc:428", "L'azione si prescrive nel termine di cinque anni dal giorno in cui l'atto o il contratto e' stato compiuto"),
    ("cc:1442", "L'annullabilita' puo' essere opposta dalla parte convenuta per l'esecuzione del contratto, anche se e' "
                "prescritta l'azione per farla valere"))
ETICHETTA_REVISIONE = "Regola dell'istituto (revisione giuridica)"


def _r(sezione: str, testo: str, *rif: tuple[str, str]) -> V:
    return (sezione, testo, rif, ETICHETTA_REVISIONE)


# Voci che entrano sempre, anche se la sezione ha già voci: è la norma decisiva per la situazione che la scheda indica
# (quarta revisione giuridica). Vanno in testa alla sezione.
SEMPRE: dict[str, tuple[V, ...]] = {
    "ist-vizi-appalto": (
        _r("termini", "Rovina e gravi difetti di edifici e di altri immobili di lunga durata: l'appaltatore risponde verso il "
                      "committente e i suoi aventi causa se la rovina, il pericolo di rovina o i gravi difetti si manifestano nei "
                      "dieci anni dal compimento dell'opera, purché la denunzia sia fatta entro un anno dalla scoperta; il "
                      "diritto si prescrive in un anno dalla denunzia. Per le altre difformità e vizi restano i sessanta giorni e "
                      "i due anni dell'art. 1667 c.c.",
           ("cc:1669", "se, nel corso di dieci anni dal compimento, l'opera, per vizio del suolo o per difetto della costruzione, "
                       "rovina in tutto o in parte, ovvero presenta evidente pericolo di rovina o gravi difetti"),
           ("cc:1669", "l'appaltatore e' responsabile nei confronti del committente e dei suoi aventi causa, purche' sia fatta "
                       "la denunzia entro un anno dalla scoperta"),
           ("cc:1669", "Il diritto del committente si prescrive in un anno dalla denunzia"),
           ("cc:1667", "L'azione contro l'appaltatore si prescrive in due anni dal giorno della consegna dell'opera")),),
    "ist-cc-obbligazioni-del-venditore": (
        _r("termini", "Compratore consumatore e venditore professionista: non valgono gli otto giorni e l'anno dell'art. 1495 "
                      "c.c., ma il codice del consumo. Il venditore risponde dei difetti di conformità che si manifestano entro "
                      "due anni dalla consegna; l'azione si prescrive in ventisei mesi dalla consegna; il difetto che si "
                      "manifesta entro un anno si presume già esistente alla consegna, salvo prova contraria. Per i beni usati "
                      "le parti possono ridurre i termini, non sotto un anno (vedi la scheda sulla garanzia di conformità).",
           ("dlgs206:133", "Il venditore e' responsabile nei confronti del consumatore di qualsiasi difetto di conformita' "
                           "esistente al momento della consegna del bene"),
           ("dlgs206:133", "che si manifesta entro due anni da tale momento"),
           ("dlgs206:133", "si prescrive, in ogni caso, nel termine di ventisei mesi dalla consegna del bene"),
           ("dlgs206:135", "si presume che qualsiasi difetto di conformita' che si manifesta entro un anno dal momento in cui "
                           "il bene e' stato consegnato esistesse gia' a tale data"),
           ("dlgs206:133", "Nel caso di beni usati le parti possono limitare la durata della responsabilita'"),
           ("dlgs206:133", "ad un periodo di tempo non inferiore ad un anno")),),
    "ist-annullamento": (
        _r("termini", "Incapacità d'intendere o di volere di chi non è interdetto (art. 428 c.c.): i cinque anni decorrono dal "
                      "giorno in cui il contratto è stato concluso, non dalla guarigione. Per i contratti l'annullamento richiede "
                      "la malafede dell'altro contraente, che può risultare dal pregiudizio per l'incapace, dalla qualità del "
                      "contratto o altrimenti (il grave pregiudizio è il requisito degli atti unilaterali).",
           ("cc:428", "L'azione si prescrive nel termine di cinque anni dal giorno in cui l'atto o il contratto e' stato compiuto"),
           ("cc:1442", "Negli altri casi il termine decorre dal giorno della conclusione del contratto"),
           ("cc:428", "L'annullamento dei contratti non puo' essere pronunziato se non quando, per il pregiudizio che sia "
                      "derivato o possa derivare alla persona incapace d'intendere o di volere o per la qualita' del contratto "
                      "o altrimenti, risulta la malafede dell'altro contraente")),),
    "ist-cc-vizi-del-consenso": (
        _r("rimedi", "Dolo incidente: se i raggiri non hanno determinato il consenso ma solo condizioni diverse, il contratto è "
                     "valido e non si annulla; il contraente in mala fede risponde dei danni.",
           ("cc:1440", "Se i raggiri non sono stati tali da determinare il consenso, il contratto e' valido, benche' senza di "
                       "essi sarebbe stato concluso a condizioni diverse; ma il contraente in mala fede risponde dei danni")),),
    "ist-cc-causa-del-contratto": (
        _r("eccezioni", "Prestazione contraria al buon costume: chi ha pagato per uno scopo che, anche da parte sua, offende il "
                        "buon costume non può ripetere quanto ha pagato, anche se il contratto è nullo.",
           ("cc:2035", "Chi ha eseguito una prestazione per uno scopo che, anche da parte sua, costituisca offesa al buon "
                       "costume non puo' ripetere quanto ha pagato")),),
    "ist-cc-cessione-del-contratto": (
        _r("eccezioni", "Trasferimento d'azienda: l'acquirente dell'azienda subentra nei contratti per l'esercizio dell'azienda "
                        "che non hanno carattere personale senza il consenso dell'altro contraente, salvo patto diverso; il "
                        "terzo contraente può recedere entro tre mesi dalla notizia del trasferimento, se c'è giusta causa.",
           ("cc:2558", "l'acquirente dell'azienda subentra nei contratti stipulati per l'esercizio dell'azienda stessa che non "
                       "abbiano carattere personale"),
           ("cc:2558", "Il terzo contraente puo' tuttavia recedere dal contratto entro tre mesi dalla notizia del trasferimento, "
                       "se sussiste una giusta causa")),),
    "ist-cc-oggetto-del-contratto": (
        _r("eccezioni", "Determinazione dell'oggetto rimessa a un terzo: se non risulta che le parti vollero il suo mero "
                        "arbitrio, il terzo decide con equo apprezzamento e, se non decide o decide in modo manifestamente "
                        "iniquo o erroneo, decide il giudice. Solo se la determinazione era rimessa al mero arbitrio del terzo "
                        "e questi non la fa, senza accordo per sostituirlo, il contratto è nullo.",
           ("cc:1349", "non risulta che le parti vollero rimettersi al suo mero arbitrio, il terzo deve procedere con equo "
                       "apprezzamento"),
           ("cc:1349", "Se manca la determinazione del terzo o se questa e' manifestamente iniqua o erronea, la determinazione "
                       "e' fatta dal giudice"),
           ("cc:1349", "Se manca la determinazione del terzo e le parti non si accordano per sostituirlo, il contratto e' "
                       "nullo")),),
    "ist-cc-estinzione-della-fideiussione": (
        _r("eccezioni", "Termine dell'art. 1957 c.c.: prima di contarci va letto il contratto di fideiussione. I moduli bancari "
                        "contengono spesso una clausola che deroga all'art. 1957; la sua validità (anche rispetto allo schema "
                        "dell'ABI) è questione di giurisprudenza, da verificare sul caso.",
           ("cc:1957", "purche' il creditore entro sei mesi abbia proposto le sue istanze contro il debitore")),),
    "ist-rescissione": (
        _r("termini", "Prescrizione della rescissione: un anno dalla conclusione del contratto; ma se il fatto costituisce "
                      "reato si applica il termine più lungo dell'ultimo comma dell'art. 2947 c.c. A differenza "
                      "dell'annullamento, la rescindibilità non si può opporre in via di eccezione quando l'azione è prescritta.",
           ("cc:1449", "L'azione di rescissione si prescrive in un anno dalla conclusione del contratto; ma se il fatto "
                       "costituisce reato, si applica l'ultimo comma dell'art. 2947"),
           ("cc:1449", "La rescindibilita' del contratto non puo' essere opposta in via di eccezione quando l'azione e' "
                       "prescritta")),),
    "ist-risarcimento-contrattuale": (
        _r("rimedi", "Limite del danno prevedibile: se l'inadempimento o il ritardo non dipende da dolo del debitore, il "
                     "risarcimento è limitato al danno che si poteva prevedere quando è sorta l'obbligazione.",
           ("cc:1225", "Se l'inadempimento o il ritardo non dipende da dolo del debitore, il risarcimento e' limitato al danno "
                       "che poteva prevedersi nel tempo in cui e' sorta l'obbligazione")),
        _r("termini", "Termini brevi da controllare prima della prescrizione decennale: trasporto e spedizione, un anno "
                      "(diciotto mesi se il trasporto inizia o finisce fuori d'Europa); vizi dell'opera nell'appalto, denunzia "
                      "entro sessanta giorni e azione entro due anni dalla consegna; vizi nel contratto d'opera, denunzia "
                      "entro otto giorni e azione entro un anno dalla consegna.",
           ("cc:2951", "Si prescrivono in un anno i diritti derivanti dal contratto di spedizione e dal contratto di trasporto"),
           ("cc:2951", "La prescrizione si compie con il decorso di diciotto mesi se il trasporto ha inizio o termine fuori "
                       "d'Europa"),
           ("cc:1667", "L'azione contro l'appaltatore si prescrive in due anni dal giorno della consegna dell'opera"),
           ("cc:2226", "Il committente deve, a pena di decadenza, denunziare le difformita' e i vizi occulti al prestatore "
                       "d'opera entro otto giorni dalla scoperta"),
           ("cc:2226", "L'azione si prescrive entro un anno dalla consegna")),),
    "ist-cc-assicurazione-disposizioni-generali": (
        _r("termini", "Mancato pagamento del premio: se non è pagato il premio o la prima rata, l'assicurazione resta sospesa "
                      "fino alle ore ventiquattro del giorno del pagamento; per i premi successivi resta sospesa dalle ore "
                      "ventiquattro del quindicesimo giorno dopo la scadenza. Il contratto è risolto di diritto se "
                      "l'assicuratore non agisce per la riscossione entro sei mesi dalla scadenza (non vale per le "
                      "assicurazioni sulla vita).",
           ("cc:1901", "l'assicurazione resta sospesa fino alle ore ventiquattro del giorno in cui il contraente paga quanto e' "
                       "da lui dovuto"),
           ("cc:1901", "l'assicurazione resta sospesa dalle ore ventiquattro del quindicesimo giorno dopo quello della scadenza"),
           ("cc:1901", "il contratto e' risoluto di diritto se l'assicuratore, nel termine di sei mesi dal giorno in cui il "
                       "premio o la rata sono scaduti, non agisce per la riscossione"),
           ("cc:1901", "La presente norma non si applica alle assicurazioni sulla vita")),
        _r("termini", "Prescrizione: le rate di premio si prescrivono in un anno dalle singole scadenze; gli altri diritti dal "
                      "contratto di assicurazione in due anni dal fatto su cui si fondano (dieci anni nell'assicurazione sulla "
                      "vita); nella responsabilità civile il termine decorre dalla richiesta del terzo danneggiato o dalla sua "
                      "azione.",
           ("cc:2952", "Il diritto al pagamento delle rate di premio si prescrive in un anno dalle singole scadenze"),
           ("cc:2952", "si prescrivono in due anni dal giorno in cui si e' verificato il fatto su cui il diritto si fonda"),
           ("cc:2952", "ad esclusione del contratto di assicurazione sulla vita i cui diritti si prescrivono in dieci anni"),
           ("cc:2952", "il termine decorre dal giorno in cui il terzo ha richiesto il risarcimento all'assicurato o ha "
                       "promosso contro di questo l'azione")),
        _r("eccezioni", "Dichiarazioni inesatte o reticenti: il contratto è annullabile solo se il contraente ha agito con dolo "
                        "o colpa grave, e l'assicuratore decade se non dichiara di impugnare entro tre mesi da quando ha "
                        "conosciuto l'inesattezza; se il sinistro avviene prima, non paga.",
           ("cc:1892", "sono causa di annullamento del contratto quando il contraente ha agito con dolo o con colpa grave"),
           ("cc:1892", "L'assicuratore decade dal diritto d'impugnare il contratto se, entro tre mesi dal giorno in cui ha "
                       "conosciuto l'inesattezza della dichiarazione o la reticenza"),
           ("cc:1892", "Se il sinistro si verifica prima che sia decorso il termine indicato dal comma precedente, egli non e' "
                       "tenuto a pagare la somma assicurata")),
        _r("eccezioni", "Dichiarazioni inesatte senza dolo o colpa grave: il contratto non si annulla, ma l'assicuratore può "
                        "recedere entro tre mesi da quando ha conosciuto l'inesattezza; se il sinistro avviene prima, la somma "
                        "dovuta si riduce in proporzione fra il premio convenuto e quello che si sarebbe applicato conoscendo il "
                        "vero stato delle cose.",
           ("cc:1893", "Se il contraente ha agito senza dolo o colpa grave, le dichiarazioni inesatte e le reticenze non sono "
                       "causa di annullamento del contratto"),
           ("cc:1893", "l'assicuratore puo' recedere dal contratto stesso, mediante dichiarazione da farsi all'assicurato nei "
                       "tre mesi dal giorno in cui ha conosciuto l'inesattezza della dichiarazione o la reticenza"),
           ("cc:1893", "la somma dovuta e' ridotta in proporzione della differenza tra il premio convenuto e quello che sarebbe "
                       "stato applicato se si fosse conosciuto il vero stato delle cose")),),
    "ist-cc-assicurazione-contro-i-danni": (
        _r("eccezioni", "Avviso del sinistro e salvataggio: l'assicurato che non li adempie con dolo perde il diritto "
                        "all'indennità; se li omette per colpa, l'assicuratore può ridurre l'indennità in ragione del "
                        "pregiudizio sofferto.",
           ("cc:1915", "L'assicurato che dolosamente non adempie l'obbligo dell'avviso o del salvataggio perde il diritto "
                       "all'indennita'"),
           ("cc:1915", "l'assicuratore ha diritto di ridurre l'indennita' in ragione del pregiudizio sofferto")),
        _r("termini", "Prescrizione: i diritti dal contratto di assicurazione contro i danni si prescrivono in due anni dal "
                      "fatto su cui si fondano; nella responsabilità civile dalla richiesta del terzo danneggiato o dalla sua "
                      "azione; le rate di premio in un anno dalle singole scadenze.",
           ("cc:2952", "si prescrivono in due anni dal giorno in cui si e' verificato il fatto su cui il diritto si fonda"),
           ("cc:2952", "il termine decorre dal giorno in cui il terzo ha richiesto il risarcimento all'assicurato o ha "
                       "promosso contro di questo l'azione"),
           ("cc:2952", "Il diritto al pagamento delle rate di premio si prescrive in un anno dalle singole scadenze")),),
    "ist-cc-assicurazione-sulla-vita": (
        _r("termini", "Prescrizione: i diritti dal contratto di assicurazione sulla vita si prescrivono in dieci anni.",
           ("cc:2952", "ad esclusione del contratto di assicurazione sulla vita i cui diritti si prescrivono in dieci anni")),
        _r("rimedi", "Beneficiario: per effetto della designazione acquista un diritto proprio ai vantaggi dell'assicurazione "
                     "(non entra nell'eredità del contraente). Le somme dovute dall'assicuratore non si pignorano né si "
                     "sequestrano, ma per i premi pagati restano salve la revocatoria a favore dei creditori e la collazione, "
                     "l'imputazione e la riduzione delle donazioni.",
           ("cc:1920", "Per effetto della designazione il terzo acquista un diritto proprio ai vantaggi dell'assicurazione"),
           ("cc:1923", "non possono essere sottoposte ad azione esecutiva o cautelare"),
           ("cc:1923", "Sono salve, rispetto ai premi pagati, le disposizioni relative alla revocazione degli atti compiuti in "
                       "pregiudizio dei creditori e quelle relative alla collazione, all'imputazione e alla riduzione delle "
                       "donazioni")),),
    "ist-cc-trasporto-di-cose": (
        _r("termini", "Prescrizione: i diritti dal contratto di trasporto si prescrivono in un anno (diciotto mesi se il "
                      "trasporto inizia o finisce fuori d'Europa), dalla riconsegna avvenuta o dovuta o, in caso di sinistro, "
                      "dal sinistro. Il ricevimento delle cose senza riserve con il pagamento estingue le azioni, salvo dolo o "
                      "colpa grave del vettore; restano le azioni per perdita parziale o avaria non riconoscibili alla "
                      "riconsegna, se il danno è denunziato appena conosciuto e non oltre otto giorni dal ricevimento.",
           ("cc:2951", "Si prescrivono in un anno i diritti derivanti dal contratto di spedizione e dal contratto di trasporto"),
           ("cc:2951", "La prescrizione si compie con il decorso di diciotto mesi se il trasporto ha inizio o termine fuori "
                       "d'Europa"),
           ("cc:2951", "ovvero dal giorno in cui e' avvenuta o sarebbe dovuta avvenire la riconsegna della cosa al luogo di "
                       "destinazione"),
           ("cc:1698", "Il ricevimento senza riserve delle cose trasportate col pagamento di quanto e' dovuto al vettore "
                       "estingue le azioni derivanti dal contratto, tranne il caso di dolo o colpa grave del vettore"),
           ("cc:1698", "purche' in quest'ultimo caso il danno sia denunziato appena conosciuto e non oltre otto giorni dopo il "
                       "ricevimento")),
        _r("rimedi", "Limite del risarcimento per perdita o avaria: si calcola sul prezzo corrente delle cose nel luogo e nel "
                     "tempo della riconsegna e, nei trasporti nazionali terrestri, non può superare 1 euro per ogni chilogrammo "
                     "di peso lordo della merce perduta o avariata.",
           ("cc:1696", "Il danno derivante da perdita o da avaria si calcola secondo il prezzo corrente delle cose trasportate "
                       "nel luogo e nel tempo della riconsegna"),
           ("cc:1696", "non puo' essere superiore a 1 euro per ogni chilogrammo di peso lordo della merce perduta o avariata "
                       "nei trasporti nazionali terrestri")),),
    "ist-cc-comodato": (
        _r("rimedi", "Obblighi del comodatario: custodisce la cosa con la diligenza del buon padre di famiglia, la usa solo per "
                     "l'uso del contratto o della natura della cosa e non la concede a terzi senza il consenso del comodante; "
                     "se non li rispetta, il comodante può chiedere la restituzione immediata e il risarcimento. Chi usa la "
                     "cosa per un uso diverso o per un tempo più lungo risponde anche della perdita per causa non imputabile, "
                     "salvo provare che sarebbe perita comunque.",
           ("cc:1804", "Il comodatario e' tenuto a custodire e a conservare la cosa con la diligenza del buon padre di famiglia"),
           ("cc:1804", "Non puo' concedere a un terzo il godimento della cosa senza il consenso del comodante"),
           ("cc:1804", "il comodante puo' chiedere l'immediata restituzione della cosa, oltre al risarcimento del danno"),
           ("cc:1805", "Il comodatario che impiega la cosa per un uso diverso o per un tempo piu' lungo di quello a lui "
                       "consentito, e' responsabile della perdita avvenuta per causa a lui non imputabile")),),
    "ist-cc-fideiussione-disposizioni-generali": (
        _r("presupposti", "Fideiussione per obbligazioni future: si può prestare anche per un'obbligazione condizionale o "
                          "futura, ma in questo caso deve prevedere l'importo massimo garantito.",
           ("cc:1938", "La fideiussione puo' essere prestata anche per un'obbligazione condizionale o futura con la previsione, "
                       "in questo ultimo caso, dell'importo massimo garantito")),),
}


_FIDEIUSSIONE_SEI_MESI = _p(
    "termini", "Scadenza dell'obbligazione principale: il fideiussore resta obbligato solo se il creditore, entro sei mesi, ha "
               "proposto le sue istanze contro il debitore e le ha continuate con diligenza; se la fideiussione è limitata allo "
               "stesso termine dell'obbligazione principale, l'istanza va proposta entro due mesi. L'istanza contro il debitore "
               "interrompe la prescrizione anche contro il fideiussore.",
    ("cc:1957", "purche' il creditore entro sei mesi abbia proposto le sue istanze contro il debitore e le abbia con diligenza "
                "continuate"),
    ("cc:1957", "In questo caso pero' l'istanza contro il debitore deve essere proposta entro due mesi"),
    ("cc:1957", "L'istanza proposta contro il debitore interrompe la prescrizione anche nei confronti del fideiussore"))
_RECESSO_1373 = _p(
    "termini", "Recesso convenzionale: la facoltà di recedere si esercita finché il contratto non ha avuto un principio di "
               "esecuzione; nei contratti a esecuzione continuata o periodica anche dopo, ma il recesso non vale per le "
               "prestazioni già eseguite o in corso. Se è pattuito un corrispettivo, il recesso ha effetto quando è pagato. "
               "È salvo il patto contrario.",
    ("cc:1373", "tale facolta' puo' essere esercitata finche' il contratto non abbia avuto un principio di esecuzione"),
    ("cc:1373", "ma il recesso non ha effetto per le prestazioni gia' eseguite o in corso di esecuzione"),
    ("cc:1373", "questo ha effetto quando la prestazione e' eseguita"))

PROPRIE: dict[str, tuple[V, ...]] = {
    "ist-cc-accordo-delle-parti": (
        _p("termini", "Accettazione: deve giungere al proponente nel termine da lui stabilito o in quello ordinariamente "
                      "necessario secondo la natura dell'affare o gli usi; il proponente può ritenere efficace l'accettazione "
                      "tardiva se ne dà subito avviso all'altra parte. Nell'opzione senza termine per accettare, il termine lo "
                      "stabilisce il giudice.",
           ("cc:1326", "L'accettazione deve giungere al proponente nel termine da lui stabilito o in quello ordinariamente "
                       "necessario secondo la natura dell'affare o secondo gli usi"),
           ("cc:1326", "Il proponente puo' ritenere efficace l'accettazione tardiva, purche' ne dia immediatamente avviso "
                       "all'altra parte"),
           ("cc:1331", "Se per l'accettazione non e' stato fissato un termine, questo puo' essere stabilito dal giudice")),),
    "ist-cc-causa-del-contratto": (_NULLITA_IMPRESCRITTIBILE, _NULLITA_AZIONE),
    "ist-cc-oggetto-del-contratto": (_NULLITA_IMPRESCRITTIBILE, _NULLITA_AZIONE),
    "ist-cc-requisiti-del-contratto": (_NULLITA_IMPRESCRITTIBILE, _NULLITA_AZIONE),
    "ist-cc-forma-del-contratto": (
        _p("termini", "Forma richiesta a pena di nullità: il contratto senza la forma prescritta è nullo, e l'azione per farne "
                      "dichiarare la nullità non si prescrive, salvi gli effetti dell'usucapione e della prescrizione delle "
                      "azioni di ripetizione.",
           ("cc:1350", "Devono farsi per atto pubblico o per scrittura privata, sotto pena di nullita'"),
           ("cc:1422", "L'azione per far dichiarare la nullita' non e' soggetta a prescrizione, salvi gli effetti "
                       "dell'usucapione e della prescrizione delle azioni di ripetizione")),),
    "ist-cc-comodato": (
        _p("termini", "Restituzione: il comodatario restituisce la cosa alla scadenza del termine convenuto o, se manca, quando "
                      "se ne è servito secondo il contratto; se sopravviene al comodante un urgente e impreveduto bisogno, questi "
                      "può esigerla subito. Se il termine non è convenuto né risulta dall'uso, la cosa va restituita appena il "
                      "comodante la richiede.",
           ("cc:1809", "Il comodatario e' obbligato a restituire la cosa alla scadenza del termine convenuto o, in mancanza di "
                       "termine, quando se ne e' servito in conformita' del contratto"),
           ("cc:1809", "sopravviene un urgente e impreveduto bisogno al comodante, questi puo' esigerne la restituzione immediata"),
           ("cc:1810", "il comodatario e' tenuto a restituirla non appena il comodante la richiede")),),
    "ist-cc-contratto-a-favore-di-terzi": (
        _p("termini", "Revoca: lo stipulante può revocare o modificare la stipulazione finché il terzo non ha dichiarato, anche "
                      "al promittente, di volerne profittare.",
           ("cc:1411", "puo' essere revocata o modificata dallo stipulante, finche' il terzo non abbia dichiarato, anche in "
                       "confronto del promittente, di volerne profittare")),),
    "ist-cc-effetti-del-contratto-disposizioni-generali": (
        _RECESSO_1373,
        _p("rimedi", "Il contratto ha forza di legge tra le parti: si scioglie solo per mutuo consenso o per le cause ammesse "
                     "dalla legge (risoluzione, recesso, rescissione); verso i terzi produce effetti solo nei casi previsti "
                     "dalla legge.",
           ("cc:1372", "Il contratto ha forza di legge tra le parti"),
           ("cc:1372", "Non puo' essere sciolto che per mutuo consenso o per cause ammesse dalla legge"),
           ("cc:1372", "Il contratto non produce effetto rispetto ai terzi che nei casi previsti dalla legge"))),
    "ist-recesso-contratto": (_RECESSO_1373,),
    "ist-cc-estinzione-del-mandato": (
        _p("termini", "Preavviso: la revoca del mandato oneroso a tempo indeterminato e la rinuncia del mandatario obbligano al "
                      "risarcimento se manca un congruo preavviso, salvo giusta causa; la revoca prima della scadenza del termine "
                      "o del compimento dell'affare obbliga il mandante a risarcire i danni, salvo giusta causa. La rinuncia va "
                      "fatta in modo e in tempo che il mandante possa provvedere altrimenti.",
           ("cc:1725", "obbliga il mandante a risarcire i danni, se e' fatta prima della scadenza del termine o del compimento "
                       "dell'affare, salvo che ricorra una giusta causa"),
           ("cc:1725", "la revoca obbliga il mandante al risarcimento, qualora non sia dato un congruo preavviso"),
           ("cc:1727", "In ogni caso la rinunzia deve essere fatta in modo e in tempo tali che il mandante possa provvedere "
                       "altrimenti")),),
    "ist-cc-fideiussione-disposizioni-generali": (
        _FIDEIUSSIONE_SEI_MESI,
        _p("rimedi", "Il fideiussore è obbligato in solido con il debitore: il creditore può chiedergli il pagamento senza prima "
                     "escutere il debitore, salvo che le parti abbiano pattuito il beneficio dell'escussione. Il fideiussore "
                     "che ha pagato ha regresso contro il debitore principale ed è surrogato nei diritti del creditore.",
           ("cc:1944", "Il fideiussore e' obbligato in solido col debitore principale al pagamento del debito"),
           ("cc:1944", "Le parti pero' possono convenire che il fideiussore non sia tenuto a pagare prima dell'escussione del "
                       "debitore principale"),
           ("cc:1950", "Il fideiussore che ha pagato ha regresso contro il debitore principale"),
           ("cc:1949", "Il fideiussore che ha pagato il debito e' surrogato nei diritti che il creditore aveva contro il "
                       "debitore"))),
    "ist-cc-rapporti-tra-creditore-e-fideiussore": (_FIDEIUSSIONE_SEI_MESI,),
    "ist-cc-estinzione-della-fideiussione": (
        _p("rimedi", "Liberazione del fideiussore: la fideiussione si estingue quando, per fatto del creditore, non può operare "
                     "la surrogazione del fideiussore nei diritti, nel pegno, nelle ipoteche e nei privilegi del creditore; il "
                     "fideiussore per un'obbligazione futura è liberato se il creditore, senza la sua autorizzazione, ha fatto "
                     "credito al terzo sapendo che le sue condizioni patrimoniali erano peggiorate, e non vale la rinuncia "
                     "preventiva a questa liberazione.",
           ("cc:1955", "La fideiussione si estingue quando, per fatto del creditore, non puo' avere effetto la surrogazione del "
                       "fideiussore"),
           ("cc:1956", "Il fideiussore per un'obbligazione futura e' liberato se il creditore, senza speciale autorizzazione "
                       "del fideiussore, ha fatto credito al terzo"),
           ("cc:1956", "Non e' valida la preventiva rinuncia del fideiussore ad avvalersi della liberazione")),),
    "ist-cc-incapacita": (
        _p("presupposti", "Il contratto è annullabile se una delle parti era legalmente incapace di contrattare; lo è anche il "
                          "contratto concluso da una persona incapace d'intendere o di volere, alle condizioni dell'art. 428 c.c.",
           ("cc:1425", "Il contratto e' annullabile se una delle parti era legalmente incapace di contrattare"),
           ("cc:1425", "quando ricorrono le condizioni stabilite dall'art. 428, il contratto stipulato da persona incapace "
                       "d'intendere o di volere")),
        _ANNULLAMENTO_INCAPACITA,
        _p("eccezioni", "Il contratto non è annullabile se il minore ha occultato con raggiri la sua minore età; la semplice "
                        "dichiarazione di essere maggiorenne non impedisce l'impugnazione.",
           ("cc:1426", "Il contratto non e' annullabile, se il minore ha con raggiri occultato la sua minore eta'"),
           ("cc:1426", "la semplice dichiarazione da lui fatta di essere maggiorenne non e' di ostacolo all'impugnazione del "
                       "contratto"))),
    "ist-cc-vizi-del-consenso": (_ANNULLAMENTO_5_ANNI,),
    "ist-cc-rappresentanza-contratti-in-generale": (
        _p("termini", "Ratifica del contratto concluso senza poteri: il terzo può invitare l'interessato a pronunciarsi "
                      "assegnandogli un termine; scaduto il termine nel silenzio, la ratifica si intende negata. Il contratto "
                      "concluso dal rappresentante in conflitto di interessi è annullabile su domanda del rappresentato: "
                      "l'azione si prescrive in cinque anni dalla conclusione del contratto.",
           ("cc:1399", "Il terzo contraente puo' invitare l'interessato a pronunziarsi sulla ratifica assegnandogli un termine, "
                       "scaduto il quale, nel silenzio, la ratifica s'intende negata"),
           ("cc:1394", "puo' essere annullato su domanda del rappresentato"),
           ("cc:1442", "L'azione di annullamento si prescrive in cinque anni"),
           ("cc:1442", "Negli altri casi il termine decorre dal giorno della conclusione del contratto")),),
    "ist-cc-mutuo": (
        _p("termini", "Restituzione: se non è fissato un termine, lo stabilisce il giudice secondo le circostanze; lo stesso se "
                      "si è convenuto che il mutuatario paghi quando potrà.",
           ("cc:1817", "Se non e' fissato un termine per la restituzione, questo e' stabilito dal giudice, avuto riguardo alle "
                       "circostanze"),
           ("cc:1817", "il termine per il pagamento e' pure fissato dal giudice")),
        _p("eccezioni", "Interessi usurari: se sono convenuti interessi usurari la clausola è nulla e non sono dovuti interessi.",
           ("cc:1815", "Se sono convenuti interessi usurari, la clausola e' nulla e non sono dovuti interessi"))),
    "ist-cc-professioni-intellettuali": (
        _p("termini", "Compenso del professionista: si prescrive in tre anni (prescrizione presuntiva); l'eccezione è "
                      "rigettata se chi la oppone ha ammesso in giudizio che l'obbligazione non è stata estinta.",
           ("cc:2956", "dei professionisti, per il compenso dell'opera prestata e per il rimborso delle spese correlative"),
           ("cc:2956", "Si prescrive in tre anni il diritto"),
           ("cc:2959", "L'eccezione e' rigettata, se chi oppone la prescrizione nei casi indicati dagli articoli 2954, 2955 e "
                       "2956 ha comunque ammesso in giudizio che l'obbligazione non e' stata estinta")),),
    "ist-cc-cessione-dei-beni-ai-creditori": (
        _p("termini", "Rendiconto: il debitore ha diritto al rendiconto alla fine della liquidazione o alla fine di ogni anno, "
                      "se la gestione dura più di un anno.",
           ("cc:1983", "Il debitore ha diritto di controllare la gestione e di averne il rendiconto alla fine della "
                       "liquidazione, o alla fine di ogni anno se la gestione dura piu' di un anno")),),
    "ist-diffida-1454": (
        _p("termini", "Termine della diffida: non può essere inferiore a quindici giorni, salvo diverso patto o salvo che un "
                      "termine minore sia congruo per la natura del contratto o per gli usi; decorso il termine senza "
                      "adempimento, il contratto è risolto di diritto.",
           ("cc:1454", "Il termine non puo' essere inferiore a quindici giorni, salvo diversa pattuizione delle parti o salvo "
                       "che, per la natura del contratto o secondo gli usi, risulti congruo un termine minore"),
           ("cc:1454", "Decorso il termine senza che il contratto sia stato adempiuto, questo e' risoluto di diritto")),),
    "ist-cc-contratto-per-persona-da-nominare": (
        _p("rimedi", "Mancata nomina: se la dichiarazione di nomina non è fatta validamente nel termine (tre giorni dalla "
                     "stipulazione, salvo un termine diverso pattuito), il contratto produce i suoi effetti fra i contraenti "
                     "originari.",
           ("cc:1405", "Se la dichiarazione di nomina non e' fatta validamente nel termine stabilito dalla legge o dalle parti, "
                       "il contratto produce i suoi effetti fra i contraenti originari"),
           ("cc:1402", "nel termine di tre giorni dalla stipulazione del contratto, se le parti non hanno stabilito un termine "
                       "diverso")),),
    "ist-cc-simulazione": (
        _p("rimedi", "Azione di simulazione: i terzi possono far valere la simulazione contro le parti quando pregiudica i loro "
                     "diritti, e i creditori del simulato alienante quando pregiudica i loro; la simulazione non è opponibile ai "
                     "terzi di buona fede che hanno acquistato dal titolare apparente, salvi gli effetti della trascrizione della "
                     "domanda. La prova per testimoni è ammessa senza limiti se la domanda è proposta da creditori o terzi, e "
                     "anche dalle parti se è diretta a far valere l'illiceità del contratto dissimulato.",
           ("cc:1415", "I terzi possono far valere la simulazione in confronto delle parti, quando essa pregiudica i loro diritti"),
           ("cc:1416", "I creditori del simulato alienante possono far valere la simulazione che pregiudica i loro diritti"),
           ("cc:1415", "ai terzi che in buona fede hanno acquistato diritti dal titolare apparente, salvi gli effetti della "
                       "trascrizione della domanda di simulazione"),
           ("cc:1417", "La prova per testimoni della simulazione e' ammissibile senza limiti, se la domanda e' proposta da "
                       "creditori o da terzi")),),
    "ist-cc-obbligazioni-del-compratore": (
        _p("rimedi", "Mancato pagamento del prezzo: il compratore paga nel termine e nel luogo del contratto (in mancanza, alla "
                     "consegna e nel luogo della consegna); se non paga, il venditore può chiedere a sua scelta l'adempimento o "
                     "la risoluzione, salvo il risarcimento del danno, e dopo la domanda di risoluzione non può più chiedere "
                     "l'adempimento.",
           ("cc:1498", "Il compratore e' tenuto a pagare il prezzo nel termine e nel luogo fissati dal contratto"),
           ("cc:1498", "il pagamento deve avvenire al momento della consegna e nel luogo dove questa si esegue"),
           ("cc:1453", "l'altro puo' a sua scelta chiedere l'adempimento o la risoluzione del contratto, salvo, in ogni caso, il "
                       "risarcimento del danno"),
           ("cc:1453", "ma non puo' piu' chiedersi l'adempimento quando e' stata domandata la risoluzione")),),
    "ist-cc-eccessiva-onerosita": (
        _p("presupposti", "Eccessiva onerosità sopravvenuta: nei contratti a esecuzione continuata, periodica o differita, la "
                          "parte la cui prestazione è divenuta eccessivamente onerosa per avvenimenti straordinari e imprevedibili "
                          "può domandare la risoluzione; non può se l'onerosità rientra nell'alea normale del contratto, e "
                          "l'altra parte può evitarla offrendo di modificare equamente le condizioni.",
           ("cc:1467", "Nei contratti a esecuzione continuata o periodica ovvero a esecuzione differita, se la prestazione di "
                       "una delle parti e' divenuta eccessivamente onerosa per il verificarsi di avvenimenti straordinari e "
                       "imprevedibili"),
           ("cc:1467", "La risoluzione non puo' essere domandata se la sopravvenuta onerosita' rientra nell'alea normale del "
                       "contratto"),
           ("cc:1467", "La parte contro la quale e' domandata la risoluzione puo' evitarla offrendo di modificare equamente le "
                       "condizioni del contratto")),),
    "ist-cc-rendita-vitalizia": (
        _p("eccezioni", "Rate non pagate: il creditore della rendita non può chiedere la risoluzione del contratto, ma può far "
                        "sequestrare e vendere i beni del debitore per assicurare il pagamento della rendita; può chiedere la "
                        "risoluzione del vitalizio oneroso se il promittente non dà o diminuisce le garanzie pattuite.",
           ("cc:1878", "non puo' domandare la risoluzione del contratto, ma puo' far sequestrare e vendere i beni del suo "
                       "debitore"),
           ("cc:1877", "puo' chiedere la risoluzione del contratto, se il promittente non gli da' o diminuisce le garanzie "
                       "pattuite")),),
}

# Nozione o fattispecie nelle parole della norma, per le schede i cui presupposti riportano solo frasi senza nozione.
ETICHETTA_NOZIONE = "Nozione o fattispecie nel testo della norma"
NOZIONI: dict[str, tuple[str, tuple[tuple[str, str], ...]]] = {
    'ist-cc-assicurazione-sulla-vita': ("L'assicurazione può essere stipulata sulla vita propria o di un terzo; quella per il caso di morte di un terzo non è valida senza il consenso di questi (o del suo legale rappresentante), da provare per iscritto.",
        (('cc:1919', "L'assicurazione puo' essere stipulata sulla vita propria o su quella di un terzo"), ('cc:1919', "non e' valida se questi o il suo legale rappresentante non da' il consenso alla conclusione del contratto"))),
    'ist-cc-causa-del-contratto': ("Causa illecita: è quella contraria a norme imperative, all'ordine pubblico o al buon costume; produce la nullità del contratto.",
        (('cc:1343', "La causa e' illecita quando e' contraria a norme imperative, all'ordine pubblico o al buon costume"), ('cc:1418', "l'illiceita' della causa"))),
    'ist-cc-cessione-del-contratto': ("Ciascuna parte può sostituire a sé un terzo nei rapporti di un contratto a prestazioni corrispettive non ancora eseguite, purché l'altra parte vi consenta.",
        (('cc:1406', "Ciascuna parte puo' sostituire a se' un terzo nei rapporti derivanti da un contratto con prestazioni corrispettive, se queste non sono state ancora eseguite, purche' l'altra parte vi consenta"),)),
    'ist-cc-contratti-in-generale-disposizioni-preliminari': ("Nozione: è contratto l'accordo di due o più parti per costituire, regolare o estinguere tra loro un rapporto giuridico patrimoniale.",
        (('cc:1321', "Il contratto e' l'accordo di due o piu' parti per costituire, regolare o estinguere tra loro un rapporto giuridico patrimoniale"),)),
    'ist-cc-contratto-a-favore-di-terzi': ('La stipulazione a favore di un terzo è valida se lo stipulante vi ha interesse; salvo patto contrario, il terzo acquista il diritto contro il promittente per effetto della stipulazione.',
        (('cc:1411', "E' valida la stipulazione a favore di un terzo, qualora lo stipulante vi abbia interesse"), ('cc:1411', 'il terzo acquista il diritto contro il promittente per effetto della stipulazione'))),
    'ist-cc-contratto-per-persona-da-nominare': ('Al momento della conclusione del contratto una parte può riservarsi di nominare in seguito la persona che acquisterà i diritti e assumerà gli obblighi del contratto.',
        (('cc:1401', "Nel momento della conclusione del contratto una parte puo' riservarsi la facolta' di nominare successivamente la persona che deve acquistare i diritti e assumere gli obblighi nascenti dal contratto stesso"),)),
    'ist-cc-effetti-del-contratto-disposizioni-generali': ('Il contratto ha forza di legge tra le parti e non produce effetto rispetto ai terzi che nei casi previsti dalla legge.',
        (('cc:1372', 'Il contratto ha forza di legge tra le parti'), ('cc:1372', 'Il contratto non produce effetto rispetto ai terzi che nei casi previsti dalla legge'))),
    'ist-cc-estinzione-del-mandato': ("Il mandato si estingue per scadenza del termine o compimento dell'affare, per revoca del mandante, per rinuncia del mandatario, per morte, interdizione o inabilitazione dell'uno o dell'altro.",
        (('cc:1722', "per la scadenza del termine o per il compimento, da parte del mandatario, dell'affare per il quale e' stato conferito"), ('cc:1722', "per la morte, l'interdizione o l'inabilitazione del mandante o del mandatario"))),
    'ist-cc-estinzione-della-fideiussione': ('La fideiussione si estingue quando, per fatto del creditore, non può avere effetto la surrogazione del fideiussore nei diritti e nelle garanzie del creditore.',
        (('cc:1955', "La fideiussione si estingue quando, per fatto del creditore, non puo' avere effetto la surrogazione del fideiussore"),)),
    'ist-cc-fideiussione-disposizioni-generali': ("È fideiussore chi, obbligandosi personalmente verso il creditore, garantisce l'adempimento di un'obbligazione altrui; la fideiussione è efficace anche se il debitore non ne ha conoscenza.",
        (('cc:1936', "E' fideiussore colui che, obbligandosi personalmente verso il creditore, garantisce l'adempimento di un'obbligazione altrui"), ('cc:1936', "La fideiussione e' efficace anche se il debitore non ne ha conoscenza"))),
    'ist-cc-forma-del-contratto': ("Devono farsi per atto pubblico o per scrittura privata, a pena di nullità, i contratti elencati dall'art. 1350 c.c., fra cui quelli che trasferiscono la proprietà di beni immobili e le locazioni di immobili oltre nove anni.",
        (('cc:1350', "Devono farsi per atto pubblico o per scrittura privata, sotto pena di nullita'"), ('cc:1350', "i contratti che trasferiscono la proprieta' di beni immobili"), ('cc:1350', 'i contratti di locazione di beni immobili per una durata superiore a nove anni'))),
    'ist-cc-impossibilita-sopravvenuta': ("Nei contratti a prestazioni corrispettive, la parte liberata per l'impossibilità sopravvenuta della sua prestazione non può chiedere la controprestazione e deve restituire quella già ricevuta.",
        (('cc:1463', "la parte liberata per la sopravvenuta impossibilita' della prestazione dovuta non puo' chiedere la controprestazione, e deve restituire quella che abbia gia' ricevuta"),)),
    'ist-cc-interpretazione-del-contratto': ("Nell'interpretare il contratto si indaga la comune intenzione delle parti, senza fermarsi al senso letterale delle parole, valutando anche il loro comportamento successivo alla conclusione.",
        (('cc:1362', "Nell'interpretare il contratto si deve indagare quale sia stata la comune intenzione delle parti e non limitarsi al senso letterale delle parole"), ('cc:1362', 'si deve valutare il loro comportamento complessivo anche posteriore alla conclusione del contratto'))),
    'ist-cc-mediazione': ('È mediatore chi mette in relazione due o più parti per la conclusione di un affare, senza essere legato ad alcuna di esse da rapporti di collaborazione, di dipendenza o di rappresentanza.',
        (('cc:1754', "E' mediatore colui che mette in relazione due o piu' parti per la conclusione di un affare, senza essere legato ad alcuna di esse da rapporti di collaborazione, di dipendenza o di rappresentanza"),)),
    'ist-cc-obbligazioni-del-compratore': ('Il compratore deve pagare il prezzo nel termine e nel luogo fissati dal contratto.',
        (('cc:1498', "Il compratore e' tenuto a pagare il prezzo nel termine e nel luogo fissati dal contratto"),)),
    'ist-cc-obbligazioni-del-mandante': ('Il mandante, salvo patto contrario, deve fornire al mandatario i mezzi necessari per eseguire il mandato e adempiere le obbligazioni contratte a tal fine in nome proprio.',
        (('cc:1719', "e' tenuto a somministrare al mandatario i mezzi necessari per l'esecuzione del mandato"),)),
    'ist-cc-obbligazioni-del-mandatario': ('Il mandatario esegue il mandato con la diligenza del buon padre di famiglia (con minor rigore se è gratuito) e informa il mandante delle circostanze sopravvenute che possono portare alla revoca o alla modifica.',
        (('cc:1710', "Il mandatario e' tenuto a eseguire il mandato con la diligenza del buon padre di famiglia"), ('cc:1710', "se il mandato e' gratuito, la responsabilita' per colpa e' valutata con minor rigore"))),
    'ist-cc-oggetto-del-contratto': ("Requisiti dell'oggetto: deve essere possibile, lecito, determinato o determinabile; se mancano, il contratto è nullo.",
        (('cc:1346', "L'oggetto del contratto deve essere possibile, lecito, determinato o determinabile"), ('cc:1418', "la mancanza nell'oggetto dei requisiti stabiliti dall'art. 1346"))),
    'ist-cc-rapporti-tra-creditore-e-fideiussore': ("Il fideiussore è obbligato in solido con il debitore principale; le parti possono pattuire il beneficio dell'escussione.",
        (('cc:1944', "Il fideiussore e' obbligato in solido col debitore principale al pagamento del debito"), ('cc:1944', "Le parti pero' possono convenire che il fideiussore non sia tenuto a pagare prima dell'escussione del debitore principale"))),
    'ist-cc-rapporti-tra-fideiussore-e-debitore-principale': ('Il fideiussore che ha pagato è surrogato nei diritti del creditore contro il debitore e ha regresso contro il debitore principale.',
        (('cc:1949', "Il fideiussore che ha pagato il debito e' surrogato nei diritti che il creditore aveva contro il debitore"), ('cc:1950', 'Il fideiussore che ha pagato ha regresso contro il debitore principale'))),
    'ist-cc-rappresentanza-contratti-in-generale': ("Il potere di rappresentanza è conferito dalla legge o dall'interessato.",
        (('cc:1387', "Il potere di rappresentanza e' conferito dalla legge ovvero dall'interessato"),)),
    'ist-cc-rendita-vitalizia': ('La rendita vitalizia si costituisce a titolo oneroso, alienando un bene mobile o immobile o cedendo un capitale, oppure per donazione o testamento.',
        (('cc:1872', "La rendita vitalizia puo' essere costituita a titolo oneroso, mediante alienazione di un bene mobile o immobile o mediante cessione di capitale"), ('cc:1872', "La rendita vitalizia puo' essere costituita anche per donazione o per testamento"))),
    'ist-cc-vendita-con-riserva-della-proprieta': ("Nella vendita a rate con riserva della proprietà, il compratore acquista la proprietà con il pagamento dell'ultima rata, ma assume i rischi dalla consegna.",
        (('cc:1523', "il compratore acquista la proprieta' della cosa col pagamento dell'ultima rata di prezzo, ma assume i rischi dal momento della consegna"),)),
    'ist-cc-vendita-di-cose-immobili': ("Vendita a misura: se l'immobile è venduto a un tanto per unità di misura e la misura effettiva è inferiore, il compratore ha diritto a una riduzione; se è superiore, deve il supplemento di prezzo.",
        (('cc:1537', "il compratore ha diritto a una riduzione, se la misura effettiva dell'immobile e' inferiore a quella indicata nel contratto"), ('cc:1537', 'Se la misura risulta superiore a quella indicata nel contratto, il compratore deve corrispondere il supplemento'))),
    'ist-diffida-1454': ("Alla parte inadempiente l'altra può intimare per iscritto di adempiere in un congruo termine, dichiarando che, decorso inutilmente il termine, il contratto s'intenderà risolto.",
        (('cc:1454', "Alla parte inadempiente l'altra puo' intimare per iscritto di adempiere in un congruo termine, con dichiarazione che, decorso inutilmente detto termine, il contratto s'intendera' senz'altro risoluto"),)),
    'ist-recesso-contratto': ('Se a una parte è attribuita la facoltà di recedere, può esercitarla finché il contratto non ha avuto un principio di esecuzione (nei contratti a esecuzione continuata o periodica anche dopo, senza effetto sulle prestazioni eseguite).',
        (('cc:1373', "Se a una delle parti e' attribuita la facolta' di recedere dal contratto, tale facolta' puo' essere esercitata finche' il contratto non abbia avuto un principio di esecuzione"),)),
    'ist-rescissione': ("Il contratto con cui una parte ha assunto obbligazioni a condizioni inique, per la necessità nota all'altra di salvare sé o altri dal pericolo attuale di un danno grave alla persona, può essere rescisso su sua domanda.",
        (('cc:1447', "Il contratto con cui una parte ha assunto obbligazioni a condizioni inique, per la necessita', nota alla controparte, di salvare se' o altri dal pericolo attuale di un danno grave alla persona, puo' essere rescisso sulla domanda della parte che si e' obbligata"),)),
    'ist-risoluzione': ("Nei contratti a prestazioni corrispettive, se un contraente non adempie, l'altro può chiedere a sua scelta l'adempimento o la risoluzione, salvo il risarcimento del danno.",
        (('cc:1453', "Nei contratti con prestazioni corrispettive, quando uno dei contraenti non adempie le sue obbligazioni, l'altro puo' a sua scelta chiedere l'adempimento o la risoluzione del contratto, salvo, in ogni caso, il risarcimento del danno"),)),
}
def punti_contratti(id_scheda: str, vuote: set[str]) -> tuple[list[tuple[str, Punto, str]], list[str]]:
    """Voci (sezione, punto, etichetta) per le sezioni ancora vuote della scheda e lacune dichiarate."""
    voci: list[tuple[str, Punto, str]] = []
    lacune: list[str] = []
    if "giudice_rito" in vuote or id_scheda in GIUDICE_SEMPRE:
        if id_scheda in SENZA_GIUDICE:
            lacune.append(f"Giudice e rito non scritti: {SENZA_GIUDICE[id_scheda]}.")
        else:
            for sezione, testo, rif, etichetta in GIUDICE_PROPRIO.get(id_scheda, _COMUNI + (NEGOZIAZIONE,)):
                voci.append((sezione, Punto(testo, [Rif(k, a) for k, a in rif]), etichetta))
            if id_scheda in LACUNE_GIUDICE:
                lacune.append(LACUNE_GIUDICE[id_scheda])
    for sezione, testo, rif, etichetta in PROPRIE.get(id_scheda, ()):
        if sezione in vuote:
            voci.append((sezione, Punto(testo, [Rif(k, a) for k, a in rif]), etichetta))
    for sezione, testo, rif, etichetta in SEMPRE.get(id_scheda, ()):
        voci.append((sezione, Punto(testo, [Rif(k, a) for k, a in rif]), etichetta))
    if id_scheda in NOZIONI and ("presupposti" in vuote or "presupposti_senza_nozione" in vuote):
        testo, rif = NOZIONI[id_scheda]
        voci.append(("presupposti", Punto(testo, [Rif(k, a) for k, a in rif]), ETICHETTA_NOZIONE))
    return voci, lacune
