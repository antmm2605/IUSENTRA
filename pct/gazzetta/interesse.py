"""Quali atti della Gazzetta Ufficiale interessano uno studio legale: il criterio, in un punto solo.

Decisione dell'avvocato (26/11/2026): il testo completo si scarica solo per gli atti utili allo studio; il sommario
di tutti gli atti resta in archivio per la ricerca. I testi già scaricati e non utili restano, ma non compaiono
nei risultati predefiniti (pagina, API, Lex): si vedono con «Mostra anche gli atti non di interesse».

Il criterio legge solo ciò che il sommario ufficiale dichiara: serie, tipo dell'atto, rubrica, ente emanante e
titolo. Mai il testo. Le regole si applicano in ordine e la prima che corrisponde decide (``valuta``):

1. 4ª e 5ª Serie speciale (concorsi, bandi e contratti pubblici): mai.
2. 1ª Serie speciale (Corte costituzionale): sempre.
3. 2ª Serie speciale (Unione europea): regolamenti e direttive del Parlamento europeo e/o del Consiglio; gli altri
   atti (delegati, di esecuzione, decisioni) solo se il titolo tocca una materia dello studio; mai gli accordi SEE,
   la PESC, le nomine, le DOP/IGP, l'antidumping, i residui di antiparassitari.
4. 3ª Serie speciale (Regioni): leggi e regolamenti regionali, tutti tranne quelli solo contabili (bilancio,
   rendiconto, assestamento, debiti fuori bilancio). Sono poco più di 400 l'anno e sono diritto vigente nel
   contenzioso amministrativo, edilizio, sanitario, commerciale e tributario locale.
5. Serie generale, fonti primarie: leggi, decreti-legge, decreti legislativi, testi coordinati, e tutto ciò che la
   Gazzetta pubblica sotto «Leggi ed altri atti normativi» (regolamenti con d.P.R., d.P.C.M. e D.M. numerati).
6. Serie generale, rettifiche ed errata-corrige: seguono la sorte dell'atto rettificato.
7. Serie generale, atti minori, nell'ordine: mai l'AIFA; sempre la mancata conversione di un decreto-legge; mai le
   ordinanze (protezione civile, commissari, contingibili); sempre i compensi degli ausiliari e dei professionisti
   delle procedure (curatori, commissari, custodi, consulenti), anche se il titolo nomina l'amministrazione
   straordinaria; poi le esclusioni per materia (farmaci, cooperative e
   liquidazioni, vini e DOP, varietà vegetali, onorificenze, consigli comunali, enti di culto, consolati, titoli di
   Stato e cambi, emergenze, bilanci e riparti di fondi, provvedimenti su singoli soggetti) e i titoli che cominciano
   come una nomina o un'autorizzazione; poi entrano gli atti il cui titolo tocca una materia precisa dello studio
   (``_MATERIE``: interessi legali, usura, indici dei prezzi, contributo unificato, patrocinio, giudice di pace,
   stupefacenti, codice della strada, immigrazione…), gli atti degli enti di giustizia, delle autorità indipendenti
   e delle agenzie fiscali, le entrate in vigore dei trattati, le circolari, i regolamenti degli organi
   costituzionali, e gli atti di MEF, Lavoro e Interno sulle materie di loro competenza.
8. Tutto il resto: non di interesse.

Ogni modifica alle regole deve alzare ``VERSIONE``: l'archivio ricalcola la colonna ``interesse`` di tutti gli atti
alla prima apertura in scrittura (``ArchivioGazzetta._allinea_interesse``).
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any, Mapping
import unicodedata

VERSIONE = 2


@dataclass(frozen=True)
class Esito:
    utile: bool
    categoria: str  # chiave di ``CATEGORIE``
    regola: str  # la regola che ha deciso, leggibile


# chiave → (etichetta, entra fra gli atti utili)
CATEGORIE: dict[str, tuple[str, bool]] = {
    "corte_costituzionale": ("Corte costituzionale (1ª Serie speciale)", True),
    "fonti_primarie": ("Leggi, decreti-legge, decreti legislativi, testi coordinati", True),
    "atti_normativi": ("Regolamenti e altri atti normativi (d.P.R., d.P.C.M., D.M. numerati)", True),
    "rettifiche": ("Rettifiche ed errata-corrige di atti utili", True),
    "decreti_presidenziali": ("d.P.R. e d.P.C.M. di portata generale", True),
    "giustizia": ("Giustizia: Ministero, CSM, giurisdizioni, ordini forense e notarile", True),
    "fisco_tassi": ("Fisco, interessi legali, tassi e usura (MEF, Agenzie fiscali)", True),
    "indici_istat": ("ISTAT: indici dei prezzi al consumo", True),
    "lavoro_previdenza": ("Lavoro e previdenza", True),
    "immigrazione_cittadinanza": ("Immigrazione, cittadinanza, stato civile", True),
    "autorita": ("Autorità indipendenti e di vigilanza (Garante privacy, ANAC, Banca d'Italia, IVASS, CONSOB, AGCM, AGCOM)", True),
    "materie_studio": ("Altri atti su materie dello studio (tariffe, compensi, sanzioni, stupefacenti, circolazione stradale…)", True),
    "trattati": ("Entrata in vigore di trattati e convenzioni", True),
    "organi_costituzionali": ("Regolamenti degli organi costituzionali", True),
    "circolari": ("Circolari pubblicate in Gazzetta", True),
    "ue_legislativi": ("UE: regolamenti e direttive di Parlamento europeo e Consiglio", True),
    "ue_materie": ("UE: altri atti su materie dello studio", True),
    "regioni": ("Leggi e regolamenti regionali", True),
    "concorsi": ("Concorsi ed esami (4ª Serie speciale)", False),
    "contratti_pubblici": ("Bandi e contratti pubblici (5ª Serie speciale)", False),
    "farmaci": ("Farmaci e dispositivi (AIFA, Ministero della salute)", False),
    "cooperative_liquidazioni": ("Scioglimento e liquidazione di cooperative e società, commissari", False),
    "agricoltura": ("Vini, DOP e IGP, varietà vegetali, consorzi di tutela", False),
    "nomine_onorificenze": ("Nomine, onorificenze, incarichi", False),
    "enti_locali": ("Scioglimento di consigli comunali, dissesti, enti locali", False),
    "enti_culto_consolati": ("Enti di culto, consolati, exequatur", False),
    "titoli_cambi": ("Titoli di Stato, cambi, monete", False),
    "emergenze": ("Stati di emergenza e ordinanze di protezione civile o commissariali", False),
    "contabilita": ("Bilanci, rendiconti, riparti di fondi, finanziamenti", False),
    "provvedimenti_singoli": ("Provvedimenti su singoli soggetti o prodotti (autorizzazioni, riconoscimenti, esplosivi…)", False),
    "ue_tecnici": ("UE: atti tecnici, SEE, PESC, DOP, antidumping", False),
    "regioni_contabili": ("Regioni: bilanci, rendiconti, debiti fuori bilancio", False),
    "altro_non_utile": ("Altri atti senza interesse per lo studio", False),
}


def normalizza(valore: Any) -> str:
    """Minuscole, senza accenti né apostrofi, spazi singoli: «Modalita'» e «modalità» diventano «modalita»."""
    testo = unicodedata.normalize("NFKD", str(valore or "").casefold())
    testo = "".join(c for c in testo if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^0-9a-z]+", " ", testo).split())


def _re(*alternative: str) -> re.Pattern[str]:
    return re.compile(r"\b(?:" + "|".join(alternative) + r")")


# --- Serie generale: esclusioni per materia (sul titolo normalizzato) --------------------------------------------
_ESCLUSIONI: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("farmaci", _re(
        r"medicinal", r"immissione in commercio", r"importazione parallela", r"specialita medicinal", r"farmac[oi]\b",
        r"omeopatic", r"presidi[oi] medico", r"prodott[oi] fitosanitari", r"uso veterinario", r"biocid",
        r"acqua minerale", r"acque minerali", r"irccs", r"carattere scientifico",
    )),
    ("cooperative_liquidazioni", _re(
        r"societa cooperativa", r"cooperativ[ae]\b", r"commissario liquidatore", r"commissari liquidatori",
        r"liquidazione coatta", r"amministrazione straordinaria", r"gestione commissariale", r"comitato di sorveglianza",
        r"organi liquidatori", r"procedura di liquidazione", r"societa fiduciari", r"attivita fiduciaria",
        r"organizzazione e revisione contabile", r"revoca dell autorizzazione all esercizio",
        r"autorizzazione all esercizio dell attivita", r"decadenza dell autorizzazione", r"sospensione dell autorizzazione",
        r"modifica dell autorizzazione", r"organismo notificato", r"organismi notificati",
    )),
    ("agricoltura", _re(
        r"vin[oi]\b", r"\bdop\b", r"\bigp\b", r"\bdoc\b", r"\bdocg\b", r"denominazione di origine", r"denominazioni di origine",
        r"indicazione geografica", r"indicazioni geografiche", r"disciplinare di produzione", r"consorzio di tutela",
        r"consorzio per la tutela", r"consorzio tutela", r"consorzio volontario", r"varieta", r"registro nazionale delle varieta",
        r"sementi", r"prodotti agroalimentari tradizionali", r"calamita naturali", r"carattere di eccezionalita",
        r"eccezionale avversita", r"fondo di solidarieta nazionale", r"pesca", r"organismo di controllo",
        r"organismi di controllo", r"laboratorio", r"laboratori\b",
    )),
    ("nomine_onorificenze", _re(
        r"onorificenz", r"medagli", r"decorazion", r"ricompens", r"stella al merito", r"titolo di citta",
        r"assegno straordinario vitalizio", r"assegno vitalizio", r"ruolo dei dirigenti", r"ruoli del personale",
        r"notai dispensandi", r"dispensa di notai", r"dispensa dal servizio", r"trasferimento del notaio", r"destituzione", r"graduatoria", r"archivi notarili", r"ricostituzione del comitato",
        r"lettere credenziali", r"dimissioni",
    )),
    ("enti_locali", _re(
        r"scioglimento del consiglio comunale", r"scioglimento del consiglio provinciale", r"dissesto finanziario",
        r"commissione straordinaria", r"organo straordinario di liquidazione", r"gestione del comune",
    )),
    ("enti_culto_consolati", _re(
        r"exequatur", r"consolat[oi]", r"consolar[ei]", r"parrocchi", r"confraternit", r"personalita giuridica",
        r"monaster", r"diocesi", r"ente ecclesiastico", r"fine prevalente di culto", r"casa religiosa",
        r"modo di esistenza", r"mutamento della denominazione", r"istituto religioso", r"fondazione di religione",
    )),
    ("titoli_cambi", _re(
        r"cambi di riferimento", r"buoni ordinari del tesoro", r"buoni del tesoro", r"certificati di credito del tesoro",
        r"operazioni di sottoscrizione", r"tranche", r"emissione e corso legale", r"cessione della moneta", r"cessione delle monete", r"monet[ae] d (?:argento|oro)", r"monet[ae] (?:bimetallic|in cupronichel|a circolazione)", r"prezzo medio ponderato", r"titoli di stato",
        r"buoni postali", r"libretti", r"lotteri", r"francoboll", r"carte valori postali", r"capitale nominale rimborsato",
        r"quantitativi dei titoli", r"operazioni di concambio", r"riacquisto",
    )),
    ("emergenze", _re(
        r"stato di emergenza", r"protezione civile", r"eventi sismici", r"eccezionali eventi", r"eventi meteorologici",
        r"eventi alluvionali", r"ricostruzione", r"emergenza epidemiologica", r"covid", r"peste suina",
        r"stanziamento per la realizzazione degli interventi", r"contingibile e urgente",
    )),
    ("contabilita", _re(
        r"bilancio di previsione", r"conto consuntivo", r"rendiconto", r"conto finanziario", r"bilancio consuntivo",
        r"riparto", r"ripartizione", r"cofinanziamento", r"assegnazione di risorse", r"assegnazione delle risorse",
        r"assegnazione del fondo", r"riduzione delle risorse", r"rimodulazione", r"contribut[oi] a favore",
        r"contributo agli enti locali", r"domande di agevolazione", r"sportello", r"bando(?! tipo)\b", r"avviso pubblico",
        r"fondo sviluppo e coesione", r"pnrr", r"piano nazionale di ripresa", r"finanziament[oi](?! del terrorismo)\b",
        r"programma operativo", r"risorse finanziarie", r"unita di voto", r"riscossione coattiva",
    )),
    ("provvedimenti_singoli", _re(
        r"esplosiv", r"manufatt[oi]", r"riconoscimento e classificazione", r"annuncio di una", r"convocazione",
        r"piano stralcio", r"piano di gestione", r"piano di bacino", r"marchi[oi] di identificazione", r"metalli preziosi",
        r"elenco dei rappresentanti", r"iscrizione nell elenco", r"cerimonia", r"concession[ei] minerari",
        r"permesso di ricerca", r"trasferimento dal demanio", r"sdemanializzazione", r"passaggio dal demanio",
        r"dichiarazione di notevole interesse pubblico", r"rete nazionale di trasporto", r"istituti di patronato",
        r"scuola di specializzazione", r"corsi di specializzazione", r"abilitazione", r"psicoterapia",
        r"quote di sostanze", r"quote della sostanza", r"imprese autorizzate", r"competizioni motoristiche",
    )),
)
# Titolo che comincia così: atto su una persona, un organo o un singolo ente, non una regola. Esclude sempre.
_INIZIO_NOMINA = re.compile(
    r"^(?:nomina|conferma|conferimento|concessione|rinnovo|ricostituzione|costituzione|composizione|delega|attribuzione|"
    r"attribuzioni delegate|accettazione|cessazione|autorizzazione|approvazione della delibera|approvazione delle delibere|"
    r"approvazione della determinazione|comunicato concernente l approvazione|comunicato concernente la nomina|"
    r"riconoscimento|indizione delle elezioni|elezione|proclamazione)\b"
)
# Titolo che comincia così: di regola un provvedimento singolo; cede a una materia precisa e agli enti di giustizia.
_INIZIO_SINGOLO = re.compile(
    r"^(?:sostituzione|proroga|revoca|classificazione|scioglimento|soppressione|fusione|incorporazione|estinzione|"
    r"trasferimento della sede|affidamento|integrazione della composizione|approvazione delle modifiche|"
    r"approvazione parziale|approvazione dello statuto|approvazione del nuovo statuto|approvazione della convenzione)\b"
)

# Compensi degli ausiliari e dei professionisti delle procedure: regola generale anche quando il titolo nomina
# l'amministrazione straordinaria o la liquidazione coatta, quindi prevale sulle esclusioni per materia.
_COMPENSI = (r"(?:liquidazione dei compensi|parametri per la liquidazione|compens[oi] (?:spettant[ei] )?"
             r"(?:a[gi]?l?i? |dei |del |degli |per i |per gli )?(?:curator|custod|ausiliar|perit|consulent|"
             r"amministratori giudiziari|commissari giudiziali|commissari liquidatori|commissari straordinari|difensor|"
             r"professionist|arbitr|gestori della crisi|esperti|delegat))")

# --- Materie dello studio (sul titolo normalizzato) ---------------------------------------------------------------
# Espressioni precise: bastano da sole, qualunque sia l'ente, e prevalgono sulle esclusioni per materia.
_MATERIE = _re(
    # giustizia e processo
    r"contributo unificato", r"diritt[oi] di copia", r"spese di giustizia", r"patrocinio a spese dello stato",
    r"processo telematico", r"process[oi] civil", r"process[oi] penal", r"processo amministrativo",
    r"processo tributario", r"giustizia tributaria", r"giudic[ei] di pace", r"ufficial[ei] giudiziar", r"uffici giudiziari",
    r"notificazion", r"deposit[oi] telematic", r"organismi di mediazione", r"mediazione civile", r"mediatori esperti", r"mediatori familiari",
    r"negoziazione assistita", r"giustizia riparativa", r"vendite giudiziarie", r"portale delle vendite",
    r"crisi d impresa", r"crisi di impresa", r"sovraindebitamento", r"composizione negoziata", r"amministratori giudiziari",
    r"mancata conversione", r"intercettazion", r"ordinamento penitenziario", r"casellario", r"mancato funzionamento",
    r"irregolare funzionamento", r"misure di prevenzione", r"documentazione antimafia", r"custodia dei beni",
    # professione
    r"forense", r"avvocat", r"notaril", r"notariato", r"equo compenso", _COMPENSI,
    # obbligazioni, tassi, rivalutazione, danno
    r"interess[ei] legal", r"saggio degli interessi", r"saggio di interesse", r"interessi di mora", r"ritardo nei pagamenti",
    r"tassi di interesse effettivi globali", r"tassi effettivi globali", r"usura", r"indic[ei] dei prezzi al consumo",
    r"danno biologico", r"lesioni di lieve entita", r"tabella unica nazionale", r"massimali", r"r c auto", r"rc auto",
    r"responsabilita civile", r"fondo di garanzia per le vittime", r"usufrutto", r"valori agricoli medi",
    # lavoro e previdenza
    r"retribuzioni convenzionali", r"costo medio orario", r"coefficienti di trasformazione", r"minimal[ei] ",
    r"ammortizzatori sociali", r"integrazione salariale", r"licenziament", r"sicurezza sul lavoro",
    r"sicurezza nei luoghi di lavoro", r"rappresentativita sindacale", r"perequazione", r"rivalutazione delle pensioni",
    r"rivalutazione delle prestazioni", r"rivalutazione degli importi", r"rivalutazione delle rendite",
    r"infortuni sul lavoro", r"malattie professionali",
    # persone, famiglia, stranieri
    r"immigrazion", r"cittadinanza italiana", r"stranier", r"asilo", r"protezione internazionale", r"protezione temporanea",
    r"permess[oi] di soggiorno", r"flussi di ingresso", r"flussi d ingresso", r"rimpatri", r"paesi di origine sicuri",
    r"stato civile", r"anagrafe nazionale della popolazione", r"adozioni internazionali", r"terzo settore", r"amministrazione di sostegno",
    # penale, sanzioni, circolazione
    r"stupefacent", r"psicotrop", r"codice della strada", r"sanzioni amministrative", r"antiriciclaggio", r"riciclaggio (?:di denaro|dei proventi|e del finanziamento|e di finanziamento)", r"whistleblow",
    r"indizione del referendum", r"indizione dei referendum",
    r"limiti di reddito",
    # dati, impresa, contratti pubblici, digitale
    r"dati personali", r"protezione dei dati", r"registro delle imprese", r"registro imprese", r"titolar[ei] effettiv",
    r"contratti pubblici", r"soglie", r"bando tipo", r"espropri", r"firma digitale", r"firm[ae] elettronic",
    r"identita digitale", r"domicili[oi] digital", r"posta elettronica certificata", r"documento informatico",
    r"documenti informatici", r"responsabilita sanitaria", r"amministrazione digitale",
)
# Parole più larghe: valgono solo per l'ente che ha competenza sulla materia (MEF, Lavoro, Interno).
_MATERIE_MEF = _re(
    r"impost[ae]", r"tribut", r"fiscal", r"valore aggiunto", r"\biva\b", r"accis[ae]", r"catasto", r"catastal",
    r"dichiarazion", r"studi di settore", r"indici sintetici", r"credito d imposta", r"diritti doganali", r"bollo",
    r"successioni", r"tass[oi] ", r"interessi", r"pagamento differito", r"riscossione", r"cartelle", r"rateizzazion",
    r"dilazion", r"compensazion", r"giochi", r"valut[ae] virtual", r"cripto", r"revisori legali", r"revisione legale",
    r"contenzioso", r"agenti della riscossione", r"canone",
)
_MATERIE_LAVORO = _re(
    r"lavor", r"retribuzion", r"contributi previdenziali", r"contribuzione", r"sgravi", r"previdenz", r"pension", r"cassa integrazione", r"salarial",
    r"solidarieta", r"infortun", r"invalidita", r"disabilita", r"assegno", r"isee", r"sciopero", r"sindacal",
    r"contratt[oi] collettiv", r"reddito", r"occupazion", r"apprendistato", r"somministrazione", r"tirocin",
)
_MATERIE_INTERNO = _re(
    r"cittadin", r"anagraf", r"liste elettorali", r"document[oi] d identita", r"carta d identita", r"passaport",
    r"armi\b", r"sanzion", r"patent",
)

# --- Serie generale: enti i cui atti entrano (salve le esclusioni di sopra) --------------------------------------
_ENTI_GIUSTIZIA = _re(
    r"ministero della giustizia", r"consiglio superiore della magistratura", r"consiglio di presidenza della giustizia",
    r"segretariato generale della giustizia amministrativa", r"consiglio di stato", r"corte dei conti",
    r"consiglio nazionale forense", r"consiglio nazionale del notariato", r"avvocatura generale dello stato",
    r"corte costituzionale", r"scuola superiore della magistratura",
)
_ENTI_AUTORITA = _re(
    r"garante per la protezione dei dati personali", r"autorita nazionale anticorruzione", r"banca d italia",
    r"istituto per la vigilanza sulle assicurazioni", r"commissione nazionale per le societa e la borsa",
    r"autorita garante della concorrenza e del mercato", r"autorita per le garanzie nelle comunicazioni",
    r"commissione di vigilanza sui fondi pensione", r"commissione di garanzia dell attuazione della legge sullo sciopero",
    r"autorita garante per l infanzia", r"autorita di regolazione dei trasporti",
    r"autorita di regolazione per energia reti e ambiente", r"agenzia per l italia digitale",
    r"agenzia per la cybersicurezza nazionale", r"unita di informazione finanziaria",
)
_ENTI_FISCO = _re(r"agenzia delle entrate", r"agenzia delle dogane", r"dipartimento delle finanze")
_ENTE_ISTAT = _re(r"istituto nazionale di statistica")
_ENTE_ESTERI = _re(r"ministero degli affari esteri")
_ENTE_FARMACO = _re(r"agenzia italiana del farmaco")
_ENTE_INTERNO = _re(r"ministero dell interno")
_ENTE_LAVORO = _re(r"ministero del lavoro", r"istituto nazionale della previdenza sociale",
                   r"istituto nazionale per l assicurazione contro gli infortuni", r"ispettorato nazionale del lavoro")
_ENTE_MEF = _re(r"ministero dell economia e delle finanze")
_ENTRATA_IN_VIGORE = _re(r"entrata in vigore", r"atti internazionali entrati in vigore", r"denuncia del", r"denuncia della")
_IMMIGRAZIONE = _re(r"immigraz", r"cittadinanza", r"stranier", r"asilo", r"protezione", r"soggiorno", r"flussi", r"rimpatri",
                    r"paesi di origine", r"stato civile", r"anagraf")
_AUTORITA_REGOLE = _re(r"regolament", r"linee guida", r"disposizion", r"istruzion", r"codice di condotta",
                       r"regole deontologiche", r"piano nazionale anticorruzione", r"bando tipo", r"prezzi di riferimento")
# Atti delle autorità che riguardano solo il loro funzionamento o un singolo soggetto.
_AUTORITA_INTERNI = _re(r"contributo dovuto", r"contribuzione dovuta", r"oneri di funzionamento", r"calendario",
                        r"valutazione di idoneita", r"cancellazione", r"fattispecie contributiva", r"versamento del contributo")
# d.P.R. e d.P.C.M. fuori dalla rubrica normativa: entrano se il titolo annuncia una regola generale.
_REGOLA_GENERALE = re.compile(r"^(?:regolamento|disposizioni|disciplina|norme|criteri|modalita|definizione dei criteri|"
                              r"definizione delle modalita|linee guida|modifiche al regolamento|modifica del regolamento)\b")
_FORENSE = _re(r"forense", r"avvocat")
_RE_COMPENSI = _re(_COMPENSI)
_ORGANI_REGOLE = _re(r"regolament", r"norme integrative", r"legge costituzionale", r"statuto")
_RUBRICHE_NORMATIVE = frozenset({"leggi ed altri atti normativi", "leggi costituzionali", "testi coordinati e aggiornati"})
_TIPI_PRIMARI = frozenset({"legge", "decreto_legge", "decreto_legislativo", "testo_coordinato"})
# Nel titolo di una rettifica: l'atto rettificato è una fonte primaria.
_RETTIFICA_DI_FONTE_PRIMARIA = _re(
    r"relativo alla legge", r"relativo al decreto legge", r"relativo al decreto legislativo", r"relativo al testo",
    r"relativo alla legge costituzionale", r"relativo ai lavori preparatori",
    r"relativa alla legge", r"relativa al decreto legge", r"relativa al decreto legislativo",
)

# --- 2ª Serie speciale: Unione europea ----------------------------------------------------------------------------
_UE_MAI = _re(
    r"comitato misto see", r"accordo see", r"\bpesc\b", r"comitato politico e di sicurezza", r"autorita di vigilanza efta",
    r"regolamento onu", r"\bdop\b", r"\bigp\b", r"\bstg\b", r"indicazione geografica", r"indicazioni geografiche",
    r"denominazione di origine", r"antidumping", r"antisovvenzion", r"dazio compensativo", r"dazi compensativi",
    r"livelli massimi di residui", r"sostanz[ae] attiv[ae]", r"biocid", r"additiv[oi]", r"nuovo alimento", r"nuovi alimenti",
    r"geneticamente modificat", r"mangimi", r"peste suina", r"influenza aviaria", r"malattie animali", r"possibilita di pesca",
    r"pesca", r"nomina", r"discarico", r"norme armonizzate", r"omologazione", r"classificazione di talune merci",
    r"nomenclatura combinata", r"contingent[ei] tariffar", r"iniziativa dei cittadini", r"bilancio rettificativo",
    r"mobilitazione del fondo", r"prezzi rappresentativi", r"titoli di importazione", r"misure restrittive",
    r"chiusura dei conti", r"consiglio di associazione", r"comitato misto", r"comitato specializzato",
    r"consiglio di partenariato", r"avvio di negoziati", r"avvio dei negoziati", r"norme interne", r"regolamento interno",
    r"partecipazione dell irlanda", r"conclusione a nome dell unione", r"firma a nome dell unione", r"posizione da adottare", r"banca centrale europea",
)
_UE_LEGISLATIVO = re.compile(
    r"^(?:regolamento|direttiva) \(?ue(?: euratom)?\)? (?:\d+ \d+|n \d+ \d+) del (?:parlamento europeo e del consiglio|consiglio)\b"
)
_UE_MATERIE = _re(
    r"giudiziari", r"giurisdizion", r"competenza giurisdizionale", r"riconoscimento e l esecuzione", r"titolo esecutivo",
    r"notificazione", r"comunicazione degli atti", r"assunzione delle prove", r"obbligazioni alimentari", r"successioni",
    r"responsabilita genitoriale", r"regimi patrimoniali", r"insolvenza", r"legge applicabile", r"controversie di modesta entita",
    r"ingiunzione di pagamento", r"mandato d arresto", r"ordine europeo", r"procura europea", r"consumator",
    r"pratiche commerciali", r"dati personali", r"protezione dei dati", r"servizi digitali", r"mercati digitali",
    r"intelligenza artificiale", r"lavorator", r"sicurezza sociale", r"valore aggiunto", r"\biva\b", r"cooperazione amministrativa",
    r"codice doganale", r"riciclaggio", r"asilo", r"protezione internazionale", r"protezione temporanea", r"visti",
    r"frontiere", r"soggiorn", r"rimpatri", r"appalt", r"concessioni", r"soglie", r"aiuti di stato", r"de minimis",
    r"concorrenza", r"concentrazioni", r"marchi[oi]", r"brevett", r"diritto d autore", r"segreti commerciali",
    r"diritto societario", r"revisione legale", r"diritti dei passeggeri", r"pacchetti turistici", r"servizi di pagamento",
    r"credito ai consumatori", r"contratti di credito", r"abusi di mercato", r"mercati degli strumenti finanziari",
    r"cripto attivita", r"rendicontazione di sostenibilita", r"dovere di diligenza", r"responsabilita per danno", r"prodotti difettosi",
    r"whistleblow", r"segnalano violazioni", r"identita digitale", r"identificazione elettronica", r"cibersicurezza",
    r"parita", r"discriminazion", r"vittime", r"tratta di esseri umani", r"corruzione", r"confisca", r"terrorismo",
)

# --- 3ª Serie speciale: Regioni -----------------------------------------------------------------------------------
_REGIONI_CONTABILI = _re(
    r"bilancio di previsione", r"rendiconto", r"assestamento", r"variazion[ei] al bilancio", r"variazione di bilancio",
    r"debit[oi] fuori bilancio", r"riconoscimento della legittimita", r"riconoscimento di debit", r"bilancio consolidato",
    r"esercizio provvisorio", r"conto consuntivo",
)


def _atto_minore(ente: str, titolo: str, tipo: str, rubrica: str) -> Esito:
    """Serie generale, atti che non sono fonti primarie: esclusioni, materie precise, enti, materie dell'ente."""
    if _ENTE_FARMACO.search(ente):
        return Esito(False, "farmaci", "Agenzia italiana del farmaco")
    if "mancata conversione" in titolo:
        return Esito(True, "giustizia", "mancata conversione di un decreto-legge")
    if tipo == "ordinanza":
        return Esito(False, "emergenze", "ordinanza di protezione civile, commissariale o contingibile")
    compensi = _RE_COMPENSI.search(titolo)
    if compensi and not _INIZIO_NOMINA.match(titolo):
        return Esito(True, "giustizia" if _ENTI_GIUSTIZIA.search(ente) else "materie_studio",
                     f"compensi nelle procedure: «{compensi.group(0)}»")
    forense = _FORENSE.search(titolo)
    for categoria, regola in _ESCLUSIONI:
        trovato = regola.search(titolo)
        if trovato:
            return Esito(False, categoria, f"titolo: «{trovato.group(0)}»")
    nomina = _INIZIO_NOMINA.match(titolo)
    if nomina and not (nomina.group(0).startswith("approvazione") and (forense or _ENTI_AUTORITA.search(ente))):
        return Esito(False, "nomine_onorificenze", f"titolo che comincia con «{nomina.group(0)}»")
    materia = _MATERIE.search(titolo)
    singolo = _INIZIO_SINGOLO.match(titolo)
    if singolo and not materia and not _ENTI_GIUSTIZIA.search(ente):
        return Esito(False, "provvedimenti_singoli", f"titolo che comincia con «{singolo.group(0)}»")
    if materia:
        categoria = ("fisco_tassi" if _ENTE_MEF.search(ente) or _ENTI_FISCO.search(ente)
                     else "indici_istat" if _ENTE_ISTAT.search(ente)
                     else "giustizia" if _ENTI_GIUSTIZIA.search(ente)
                     else "autorita" if _ENTI_AUTORITA.search(ente)
                     else "lavoro_previdenza" if _ENTE_LAVORO.search(ente)
                     else "immigrazione_cittadinanza" if _ENTE_INTERNO.search(ente) and _IMMIGRAZIONE.search(titolo)
                     else "materie_studio")
        return Esito(True, categoria, f"titolo: «{materia.group(0).strip()}»")
    if _ENTE_ISTAT.search(ente):
        return Esito(False, "altro_non_utile", "ISTAT, atto diverso dagli indici dei prezzi")
    if _ENTE_ESTERI.search(ente):
        if _ENTRATA_IN_VIGORE.search(titolo):
            return Esito(True, "trattati", "Affari esteri, entrata in vigore di un accordo")
        return Esito(False, "altro_non_utile", "Affari esteri, atto diverso dall'entrata in vigore di un accordo")
    if _ENTI_GIUSTIZIA.search(ente):
        return Esito(True, "giustizia", "ente di giustizia")
    if _ENTI_AUTORITA.search(ente):
        interno = _AUTORITA_INTERNI.search(titolo)
        if interno:
            return Esito(False, "altro_non_utile", f"autorità, atto interno o su un singolo soggetto: «{interno.group(0)}»")
        if tipo == "comunicato" and not _AUTORITA_REGOLE.search(titolo):
            return Esito(False, "altro_non_utile", "autorità, comunicato senza contenuto di regola")
        return Esito(True, "autorita", "autorità indipendente o di vigilanza")
    if _ENTI_FISCO.search(ente):
        return Esito(True, "fisco_tassi", "agenzia fiscale")
    if rubrica == "circolari":
        return Esito(True, "circolari", "circolare pubblicata in Gazzetta")
    if rubrica == "atti degli organi costituzionali":
        if _ORGANI_REGOLE.search(titolo):
            return Esito(True, "organi_costituzionali", "regolamento di un organo costituzionale")
        return Esito(False, "altro_non_utile", "organo costituzionale, atto non regolamentare")
    for dell_ente, parole, categoria in (
        (_ENTE_MEF, _MATERIE_MEF, "fisco_tassi"), (_ENTE_LAVORO, _MATERIE_LAVORO, "lavoro_previdenza"),
        (_ENTE_INTERNO, _MATERIE_INTERNO, "materie_studio"),
    ):
        trovato = dell_ente.search(ente) and parole.search(titolo)
        if trovato:
            return Esito(True, categoria, f"ente competente, titolo: «{trovato.group(0).strip()}»")
    if tipo in {"dpr", "dpcm"} and _REGOLA_GENERALE.match(titolo):
        return Esito(True, "decreti_presidenziali", "d.P.R. o d.P.C.M. con regole generali")
    return Esito(False, "altro_non_utile", "nessuna regola di interesse")


def _unione_europea(titolo: str) -> Esito:
    senza_rettifica = re.sub(r"^rettifica (?:del|della|dell|di|al|alla) ", "", titolo)
    vietato = _UE_MAI.search(senza_rettifica)
    if vietato:
        return Esito(False, "ue_tecnici", f"titolo: «{vietato.group(0)}»")
    if "che autorizza" in senza_rettifica and "italia" not in senza_rettifica:
        return Esito(False, "ue_tecnici", "deroga concessa a un altro Stato membro")
    if _UE_LEGISLATIVO.match(senza_rettifica):
        return Esito(True, "ue_legislativi", "regolamento o direttiva di Parlamento europeo e/o Consiglio")
    materia = _UE_MATERIE.search(senza_rettifica)
    if materia and re.match(r"^(?:regolamento|direttiva|decisione|raccomandazione)\b", senza_rettifica):
        return Esito(True, "ue_materie", f"titolo: «{materia.group(0)}»")
    return Esito(False, "ue_tecnici", "atto dell'Unione senza materia dello studio")


def valuta(atto: Mapping[str, Any]) -> Esito:
    """La decisione per un atto del sommario (chiavi: serie, tipo, rubrica, emittente, intestazione, descrizione)."""
    serie = str(atto.get("serie") or "")
    tipo = str(atto.get("tipo") or "")
    rubrica = normalizza(atto.get("rubrica"))
    ente = normalizza(atto.get("emittente"))
    titolo = normalizza(atto.get("descrizione")) or normalizza(atto.get("intestazione"))
    if serie == "S4":
        return Esito(False, "concorsi", "4ª Serie speciale")
    if serie == "S5":
        return Esito(False, "contratti_pubblici", "5ª Serie speciale")
    if serie == "S1":
        return Esito(True, "corte_costituzionale", "1ª Serie speciale")
    if serie == "S2":
        return _unione_europea(titolo)
    if serie == "S3":
        contabile = _REGIONI_CONTABILI.search(titolo)
        if contabile:
            return Esito(False, "regioni_contabili", f"titolo: «{contabile.group(0)}»")
        return Esito(True, "regioni", "legge o regolamento regionale")
    if tipo in _TIPI_PRIMARI:
        return Esito(True, "fonti_primarie", "fonte primaria")
    if rubrica in _RUBRICHE_NORMATIVE:
        return Esito(True, "atti_normativi", "rubrica «Leggi ed altri atti normativi»")
    if tipo == "rettifica":
        if _RETTIFICA_DI_FONTE_PRIMARIA.search(titolo):
            return Esito(True, "rettifiche", "rettifica di una fonte primaria")
        # L'atto rettificato si valuta dal titolo, che ne riporta ente e oggetto («… del Ministero della giustizia, recante …»).
        rettificato = _atto_minore(f"{ente} {titolo}", titolo, "", "")
        return Esito(True, "rettifiche", f"rettifica di atto utile ({rettificato.regola})") if rettificato.utile else rettificato
    return _atto_minore(ente, titolo, tipo, rubrica)


def utile(atto: Mapping[str, Any]) -> bool:
    return valuta(atto).utile


# Il criterio in parole, per il riquadro della pagina (stesso ordine delle regole).
CRITERIO_IN_BREVE: dict[str, tuple[str, ...]] = {
    "entrano": (
        "Leggi, decreti-legge, decreti legislativi, testi coordinati, regolamenti (d.P.R., d.P.C.M., D.M. numerati) e relative rettifiche",
        "Tutta la Corte costituzionale: sentenze, ordinanze, ricorsi e ordinanze di rimessione",
        "Giustizia: Ministero, CSM, giurisdizioni, Consiglio nazionale forense e del notariato (uffici, telematico, tariffe, compensi)",
        "Fisco, interessi legali, tassi soglia dell'usura, indici ISTAT dei prezzi",
        "Lavoro e previdenza, immigrazione e cittadinanza, sanzioni e circolazione stradale, stupefacenti",
        "Autorità: Garante privacy, ANAC, Banca d'Italia, IVASS, CONSOB, AGCM, AGCOM",
        "Unione europea: regolamenti e direttive di Parlamento e Consiglio; gli altri atti solo sulle materie dello studio",
        "Leggi e regolamenti regionali, esclusi quelli solo contabili",
    ),
    "restano_fuori": (
        "Farmaci (AIFA), acque minerali, istituti di ricerca",
        "Scioglimento e liquidazione di cooperative, commissari liquidatori",
        "Vini, DOP e IGP, varietà vegetali, pesca",
        "Nomine, onorificenze, scioglimento dei consigli comunali, enti di culto, consolati",
        "Titoli di Stato, cambi, monete; bilanci, riparti di fondi, finanziamenti",
        "Stati di emergenza e ordinanze di protezione civile",
        "Concorsi (4ª Serie speciale), bandi e contratti pubblici (5ª Serie speciale)",
        "Unione europea: accordi SEE, PESC, DOP, antidumping, atti tecnici",
    ),
}

__all__ = ["CATEGORIE", "CRITERIO_IN_BREVE", "Esito", "VERSIONE", "normalizza", "utile", "valuta"]
