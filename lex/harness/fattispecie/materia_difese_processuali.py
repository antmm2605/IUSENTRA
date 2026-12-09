"""Difesa di chi subisce l'azione, rito per rito: lo strumento è la costituzione in giudizio con le eccezioni proprie
della domanda ricevuta, non l'azione della controparte.

Nate dal collaudo in chat del 06/12/2026 («lato sbagliato»): il convenuto in un'azione di risoluzione riceveva la domanda
di risoluzione, il donatario convenuto l'azione di riduzione, il Comune resistente il termine per ricorrere al TAR,
l'imputato la costituzione di parte civile. Ogni scheda risponde solo se il testo scrive che la parte assistita è quella
che subisce (``lato.subisce_il_processo``).

Base normativa (testo vigente): artt. 166 e 167 c.p.c.; artt. 1455 e 1460 c.c.; artt. 555, 559, 564 e 2946 c.c.; art. 5
d.lgs. 28/2010; artt. 46, 52 e 119 c.p.a.; art. 1 l. 742/1969; art. 589-bis c.p.
"""
from __future__ import annotations

from dataclasses import dataclass

from ..comprensione import Comprensione
from ..fatti import Fatti
from ..lato import subisce_il_processo
from ..termini import data_breve, termine_giorni
from .schede import R, Scheda, p
from .strumenti import data_evento


@dataclass
class SchedaDifesa(Scheda):
    """Scheda che vale solo per chi subisce il processo della famiglia indicata (lato.PROCESSI)."""
    processo: str = ""

    def riconosci(self, c: Comprensione, f: Fatti) -> int:
        punteggio = super().riconosci(c, f)
        return punteggio if punteggio and subisce_il_processo(f.testo, self.processo) else 0


_COSTITUZIONE = p("Il convenuto si costituisce almeno settanta giorni prima dell'udienza di comparizione fissata nell'atto di "
                  "citazione, depositando la comparsa di risposta.",
                  R("cpc:166", "almeno settanta giorni prima dell'udienza di comparizione fissata nell'atto di citazione"))
_DECADENZE = p("Nella comparsa di risposta il convenuto propone tutte le sue difese prendendo posizione in modo chiaro e "
               "specifico sui fatti dell'attore e, a pena di decadenza, le domande riconvenzionali e le eccezioni processuali "
               "e di merito non rilevabili d'ufficio.",
               R("cpc:167", "prendendo posizione in modo chiaro e specifico sui fatti posti dall'attore"),
               R("cpc:167", "A pena di decadenza deve proporre le eventuali domande riconvenzionali e le eccezioni processuali e di merito"))

DIFESA_INADEMPIMENTO = SchedaDifesa(
    regola="con_difesa_inadempimento", materia="contratti — difesa del convenuto", processo="civile", lato="passivo",
    nome="difesa del convenuto nell'azione di risoluzione o di adempimento (eccezione di inadempimento)",
    segnali=(r"risoluzion|inadempi|adempiment|non ha (?:pagato|consegnato|eseguito)|contratt",),
    alcuni=(r"risoluzion|inadempi|adempiment|\b(?:art\w*\.?|ex)\s*14(?:53|55|60)\b",),
    esclusi=(r"locazion|sfratt|\blavoro\b|licenzia|condomin|appalto pubblic|\btar\b",), punteggio=9,
    capito="Assisto il convenuto in una causa di risoluzione o di adempimento del contratto: difesa con le eccezioni sul "
           "proprio inadempimento e su quello dell'attore.",
    rimedio="comparsa di costituzione e risposta con eccezione di inadempimento (art. 1460 c.c.) e, se ne ricorrono i "
            "presupposti, contestazione della gravità dell'inadempimento (art. 1455 c.c.)",
    giudice="giudice davanti al quale l'attore ha proposto la domanda",
    conclusione=[
        p("Nei contratti con prestazioni corrispettive ciascun contraente può rifiutarsi di adempiere la sua obbligazione se "
          "l'altro non adempie o non offre di adempiere contemporaneamente la propria, salvo che siano stabiliti termini "
          "diversi per l'adempimento; il rifiuto non è ammesso se, avuto riguardo alle circostanze, è contrario alla buona "
          "fede.",
          R("cc:1460", "puo' rifiutarsi di adempiere la sua obbligazione, se l'altro non adempie"),
          R("cc:1460", "il rifiuto e' contrario alla buona fede")),
        p("Il contratto non si può risolvere se l'inadempimento contestato al convenuto ha scarsa importanza, avuto riguardo "
          "all'interesse dell'altra parte.", R("cc:1455", "ha scarsa importanza")),
        _DECADENZE,
    ],
    termini=[_COSTITUZIONE],
    avvertenze=["Consiglio operativo: proporre l'eccezione di inadempimento già nella comparsa depositata nel termine, con i "
                "fatti e i documenti che provano l'inadempimento dell'attore."],
    cosa_fare=["Leggere nell'atto di citazione la data dell'udienza e calcolare a ritroso il termine per costituirsi.",
               "Ricostruire quale prestazione dell'attore è mancata o è stata offerta in ritardo, e in che ordine dovevano "
               "essere eseguite le prestazioni.",
               "Valutare la domanda riconvenzionale (adempimento, risoluzione per colpa dell'attore, danni) nella stessa comparsa."],
    dati=["data dell'udienza indicata nella citazione", "contratto e prestazioni rimaste ineseguite da ciascuna parte",
          "corrispondenza e diffide scambiate"],
)

DIFESA_RIDUZIONE = SchedaDifesa(
    regola="suc_difesa_riduzione", materia="successioni — difesa del convenuto", processo="civile", lato="passivo",
    nome="difesa del donatario o del beneficiario convenuto nell'azione di riduzione",
    segnali=(r"riduzion|legittim|lesione (?:della|di) (?:quota|legittima)",), alcuni=(r"donatari|donazion|testament|legat|ered",),
    punteggio=10,
    capito="Assisto il donatario (o il beneficiario del testamento) convenuto da un legittimario con l'azione di riduzione.",
    rimedio="comparsa di costituzione e risposta con le eccezioni sulle condizioni dell'azione di riduzione, "
            "sull'imputazione di quanto ricevuto dal legittimario, sull'ordine della riduzione e sulla prescrizione",
    giudice="tribunale davanti al quale il legittimario ha proposto la domanda",
    conclusione=[
        p("Il legittimario che non ha accettato l'eredità con beneficio d'inventario non può chiedere la riduzione delle "
          "donazioni e dei legati, salvo che siano stati fatti a persone chiamate come coeredi: il donatario non coerede può "
          "eccepirlo.",
          R("cc:564", "non ha accettato l'eredita' col beneficio d'inventario non puo' chiedere la riduzione delle donazioni e dei legati"),
          R("cc:564", "a persone chiamate come coeredi")),
        p("Il legittimario che chiede la riduzione deve imputare alla sua porzione legittima le donazioni e i legati a lui "
          "fatti, salvo espressa dispensa: va chiesto il conto di quanto ha già ricevuto dal defunto.",
          R("cc:564", "deve imputare alla sua porzione legittima le donazioni e i legati a lui fatti")),
        p("Le donazioni si riducono solo dopo che è esaurito il valore dei beni di cui il defunto ha disposto per "
          "testamento, e cominciando dall'ultima per risalire alle anteriori: una donazione più antica viene toccata per "
          "ultima.", R("cc:555", "non si riducono se non dopo esaurito il valore dei beni di cui e' stato disposto per testamento"),
          R("cc:559", "cominciando dall'ultima e risalendo via via alle anteriori")),
        p("L'azione di riduzione è soggetta alla prescrizione ordinaria di dieci anni: verificare da quando decorre nel caso "
          "concreto.", R("cc:2946", "con il decorso di dieci anni")),
        _DECADENZE,
    ],
    procedibilita=[p("Le successioni ereditarie sono fra le materie della mediazione obbligatoria: se l'attore non l'ha "
                     "esperita, l'improcedibilità va eccepita dal convenuto a pena di decadenza non oltre la prima udienza.",
                     R("dlgs28:5", "successioni ereditarie"),
                     R("dlgs28:5", "eccepita dal convenuto, a pena di decadenza"))],
    termini=[_COSTITUZIONE],
    avvertenze=["Consiglio operativo: controllare se l'atto dell'attore indica il valore dei beni lasciati, quello dei beni "
                "donati e la quota di legittima che assume lesa; se manca, contestarlo in modo specifico nella comparsa."],
    cosa_fare=["Verificare se l'attore ha accettato l'eredità con beneficio d'inventario e se il convenuto è un coerede.",
               "Ricostruire le donazioni e i legati ricevuti dall'attore, da imputare alla sua quota.",
               "Ricostruire la data di ogni donazione e le disposizioni del testamento, per l'ordine della riduzione.",
               "Controllare la data di apertura della successione per la prescrizione."],
    dati=["data di apertura della successione", "data e valore della donazione ricevuta", "testamento, se esiste",
          "donazioni e legati ricevuti dal legittimario attore", "data dell'udienza indicata nella citazione"],
)


def _termine_costituzione_pa(a, c: Comprensione, f: Fatti) -> None:
    notifica = data_evento(f, r"(?:ricorso|atto)[^0-9.;]{0,40}notificat\w*(?: il| in data)?") or data_evento(
        f, r"notificat\w*(?: il| in data)?")
    if notifica is None:
        return
    scadenza = termine_giorni(notifica, 60)
    a.termini.append(p(
        f"Ricorso notificato il {data_breve(notifica)}: costituzione, memorie, istanze, prove e documenti entro "
        f"{data_breve(scadenza)} (sessanta giorni dal perfezionamento della notificazione, con la sospensione feriale e la "
        "proroga della scadenza che cade di sabato o in un giorno festivo).",
        R("cpa:46", "Nel termine di sessanta giorni dal perfezionamento nei propri confronti della notificazione del ricorso"),
        R("cpa:52", "si applica anche ai termini che scadono nella giornata del sabato"),
        R("l742:1", "giurisdizioni ordinarie ed a quelle amministrative")))
    a.dati_mancanti = [d for d in a.dati_mancanti if not d.startswith("data in cui la notificazione")]


COSTITUZIONE_RESISTENTE = SchedaDifesa(
    regola="amm_costituzione_resistente", materia="amministrativo — difesa dell'amministrazione o del controinteressato",
    processo="amministrativo", lato="passivo",
    nome="costituzione dell'amministrazione resistente o del controinteressato davanti al TAR (art. 46 c.p.a.)",
    segnali=(r"\btar\b|tribunale amministrativo|consiglio di stato|ricorso (?:giurisdizionale )?amministrativ|processo amministrativ",),
    punteggio=10,
    capito="Assisto l'amministrazione resistente (o il controinteressato) in un ricorso al giudice amministrativo.",
    rimedio="atto di costituzione con memoria difensiva e deposito del provvedimento impugnato e degli atti del procedimento",
    giudice="tribunale amministrativo regionale davanti al quale è proposto il ricorso",
    conclusione=[
        p("Le parti intimate possono costituirsi, presentare memorie, fare istanze, indicare i mezzi di prova e produrre "
          "documenti nel termine di sessanta giorni dal perfezionamento, nei propri confronti, della notificazione del "
          "ricorso.",
          R("cpa:46", "Nel termine di sessanta giorni dal perfezionamento nei propri confronti della notificazione del ricorso"),
          R("cpa:46", "le parti intimate possono costituirsi, presentare memorie")),
        p("Nello stesso termine l'amministrazione deve produrre il provvedimento impugnato e gli atti e i documenti in base "
          "ai quali è stato emanato, quelli in esso citati e quelli che ritiene utili al giudizio.",
          R("cpa:46", "deve produrre l'eventuale provvedimento impugnato")),
    ],
    termini=[p("Nei riti abbreviati (appalti e le altre materie dell'art. 119 c.p.a.) i termini processuali ordinari sono "
               "dimezzati, con le eccezioni indicate dalla norma: controllare il rito del ricorso ricevuto.",
               R("cpa:119", "Tutti i termini processuali ordinari sono dimezzati"))],
    extra=_termine_costituzione_pa,
    avvertenze=["Consiglio operativo: se il ricorso contiene un'istanza cautelare, la camera di consiglio può arrivare prima "
                "dei sessanta giorni: leggere subito il decreto di fissazione e costituirsi in tempo per la discussione."],
    cosa_fare=["Annotare la data in cui la notificazione del ricorso si è perfezionata per l'ente.",
               "Raccogliere dal responsabile del procedimento il provvedimento impugnato e tutti gli atti istruttori.",
               "Verificare la procura e l'eventuale delibera o determina di resistenza in giudizio.",
               "Controllare se è chiesta una misura cautelare e la data della camera di consiglio."],
    dati=["data in cui la notificazione del ricorso si è perfezionata per l'ente", "rito del ricorso (ordinario, abbreviato, appalti)",
          "istanza cautelare e data della camera di consiglio", "provvedimento impugnato e atti del procedimento"],
)

OMICIDIO_STRADALE = Scheda(
    regola="pen_omicidio_stradale", materia="penale — difesa dell'imputato", lato="passivo",
    nome="difesa nell'omicidio stradale: pena e concorso di colpa della vittima (art. 589-bis c.p.)",
    segnali=(r"omicidio stradale|589-?bis",),
    esclusi=(r"parte civile|persona offesa|familiari della vittima|eredi della vittima|risarciment\w* (?:ai|dei|per i) (?:familiari|"
             r"congiunti|parenti)",), punteggio=9, tipi=frozenset({"parere", "redazione"}),
    capito="Assisto l'indagato o l'imputato di omicidio stradale: pena prevista e incidenza della colpa di altri, anche "
           "della vittima.",
    rimedio="difesa sul nesso causale e sul concorso di colpa, con richiesta della diminuzione prevista dall'art. 589-bis c.p. "
            "quando l'evento non è conseguenza esclusiva della condotta dell'imputato",
    conclusione=[
        p("Chi cagiona per colpa la morte di una persona con violazione delle norme sulla circolazione stradale è punito con "
          "la reclusione da due a sette anni; le pene sono più alte nelle ipotesi aggravate (guida in stato di ebbrezza o "
          "sotto l'effetto di stupefacenti e le altre condotte indicate dalla norma).",
          R("cp:589bis", "e' punito con la reclusione da due a sette anni")),
        p("Se l'evento non è esclusiva conseguenza dell'azione o dell'omissione del colpevole, la pena è diminuita fino alla "
          "metà: il concorso di colpa della vittima (o di un terzo) riduce quindi la pena.",
          R("cp:589bis", "non sia esclusiva conseguenza dell'azione o dell'omissione del colpevole, la pena e' diminuita fino alla meta'")),
    ],
    avvertenze=["Consiglio operativo: la diminuzione richiede la prova della condotta colposa della vittima o di un terzo e "
                "della sua efficacia causale: servono i rilievi, la consulenza cinematica e i testimoni del sinistro."],
    cosa_fare=["Acquisire il verbale dei rilievi, le fotografie, i dati della scatola nera e le dichiarazioni dei testimoni.",
               "Valutare una consulenza tecnica sulla dinamica (velocità, punto d'urto, condotta della vittima).",
               "Verificare quale ipotesi dell'art. 589-bis è contestata e le aggravanti, per i riti alternativi possibili."],
    dati=["capo d'imputazione e comma contestato", "dinamica del sinistro e condotta della vittima",
          "esito degli accertamenti su alcol e stupefacenti", "fase del procedimento"],
)

SCHEDE = (DIFESA_RIDUZIONE, DIFESA_INADEMPIMENTO, COSTITUZIONE_RESISTENTE, OMICIDIO_STRADALE)
