"""Istituti giuridici per nome: l'avvocato scrive «decreto ingiuntivo», la ricerca apre l'art. 633 c.p.c.

La rubrica dell'articolo spesso non contiene il nome dell'istituto (art. 633 c.p.c. «Condizioni di ammissibilità»,
art. 543 c.p.c. «Forma del pignoramento», art. 2119 c.c. «Recesso per giusta causa»): il nome è nella rubrica del
capo o della sezione, o nell'uso forense. Qui ogni istituto porta agli articoli che lo disciplinano, nell'ordine in
cui l'avvocato li apre (prima la norma che lo definisce, poi le principali collegate).

Ogni voce indica l'atto con la chiave di ``nomi_atti.ATTI_NOTI`` e i numeri di articolo come sono nel testo vigente
di Normattiva («337-ter», «21-novies»). Il test ``tests/test_ricerca_unica_istituti.py`` controlla ogni articolo sul
catalogo della biblioteca (``tests/fixtures/ricerca_unica/istituti_articoli.json``, rubriche lette dai testi
vigenti il 29/11/2026): un articolo che non esiste o una rubrica che non c'entra fanno fallire il test.

Fonti: testi vigenti Normattiva dei codici e delle leggi indicate (rubriche degli articoli e dei capi).
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from lex.ricerca_unica.nomi_atti import normalizza


@dataclass(frozen=True)
class Istituto:
    nomi: tuple[str, ...]
    articoli: tuple[tuple[str, str], ...]  # (chiave dell'atto, numero dell'articolo)


def _i(nomi: str, *articoli: str) -> Istituto:
    """``_i("decreto ingiuntivo|procedimento d'ingiunzione", "cpc 633", "cpc 641")``."""
    return Istituto(tuple(n.strip() for n in nomi.split("|")),
                    tuple((a.split()[0], a.split()[1]) for a in articoli))


ISTITUTI: tuple[Istituto, ...] = (
    # Costituzione
    _i("principio di uguaglianza|principio di eguaglianza|uguaglianza", "cost 3"),
    _i("diritto al lavoro", "cost 4", "cost 35"),
    _i("liberta personale", "cost 13"),
    _i("inviolabilita del domicilio", "cost 14"),
    _i("liberta di associazione", "cost 18"),
    _i("liberta di manifestazione del pensiero|liberta di espressione|liberta di stampa", "cost 21"),
    _i("diritto di difesa|diritto alla difesa|inviolabilita della difesa", "cost 24"),
    _i("irretroattivita della legge penale|principio di legalita penale|riserva di legge penale", "cost 25", "cp 2"),
    _i("diritto alla salute", "cost 32"),
    _i("diritto di sciopero", "cost 40"),
    _i("giusto processo|ragionevole durata del processo|principio del contraddittorio", "cost 111"),
    # Obbligazioni e contratti
    _i("responsabilita del debitore|inadempimento delle obbligazioni|inadempimento contrattuale|responsabilita contrattuale",
       "cc 1218", "cc 1223"),
    _i("risarcimento del danno da inadempimento", "cc 1223", "cc 1218"),
    _i("interessi legali|interessi moratori|saggio degli interessi", "cc 1284", "cc 1224"),
    _i("anatocismo|interessi sugli interessi|capitalizzazione degli interessi", "cc 1283", "tub 120"),
    _i("caparra confirmatoria", "cc 1385"),
    _i("clausola penale", "cc 1382"),
    _i("contratto preliminare", "cc 1351", "cc 2932"),
    _i("esecuzione specifica dell obbligo di concludere un contratto", "cc 2932"),
    _i("clausole vessatorie|clausole abusive", "consumo 33", "cc 1341", "cc 1342"),
    _i("simulazione del contratto|simulazione", "cc 1414"),
    _i("nullita del contratto", "cc 1418", "cc 1421"),
    _i("annullabilita del contratto|annullamento del contratto", "cc 1425", "cc 1427"),
    _i("rescissione del contratto|rescissione per lesione", "cc 1448", "cc 1447"),
    _i("risoluzione per inadempimento|risoluzione del contratto", "cc 1453", "cc 1455"),
    _i("diffida ad adempiere", "cc 1454"),
    _i("clausola risolutiva espressa", "cc 1456"),
    _i("eccezione di inadempimento|eccezione di inadempimento inadimplenti non est adimplendum", "cc 1460"),
    _i("eccessiva onerosita sopravvenuta|eccessiva onerosita", "cc 1467"),
    _i("garanzia per i vizi della cosa venduta|vizi della cosa venduta|garanzia per vizi", "cc 1490", "cc 1495"),
    _i("difformita e vizi dell opera|vizi dell appalto|garanzia per le difformita e i vizi", "cc 1667", "cc 1668"),
    _i("rovina e difetti di cose immobili|gravi difetti dell immobile", "cc 1669"),
    _i("mandato", "cc 1703"),
    _i("mutuo usurario|interessi usurari|usura", "cc 1815", "cp 644", "usura 2"),
    _i("fideiussione", "cc 1936", "cc 1957"),
    _i("contratto di assicurazione", "cc 1882"),
    _i("ingiustificato arricchimento|arricchimento senza causa", "cc 2041", "cc 2042"),
    _i("ripetizione dell indebito|indebito oggettivo|pagamento dell indebito", "cc 2033"),
    # Fatti illeciti
    _i("risarcimento per fatto illecito|fatto illecito|responsabilita extracontrattuale|danno ingiusto",
       "cc 2043", "cc 2059"),
    _i("danno non patrimoniale|danno morale|danno biologico", "cc 2059"),
    _i("responsabilita dei genitori|culpa in vigilando|responsabilita dei precettori", "cc 2048"),
    _i("responsabilita dei padroni e dei committenti|responsabilita del datore per fatto del dipendente", "cc 2049"),
    _i("esercizio di attivita pericolose|attivita pericolose", "cc 2050"),
    _i("danno cagionato da cosa in custodia|danni da cosa in custodia|cose in custodia|responsabilita del custode", "cc 2051"),
    _i("danno cagionato da animali|danni da animali", "cc 2052"),
    _i("rovina di edificio", "cc 2053"),
    _i("circolazione di veicoli|responsabilita da circolazione stradale|sinistro stradale", "cc 2054", "assicurazioni 144"),
    _i("responsabilita medica|responsabilita sanitaria|colpa medica|malpractice medica", "responsabilita_sanitaria 7",
       "responsabilita_sanitaria 6"),
    # Prescrizione e tutela dei diritti
    _i("prescrizione|prescrizione dei diritti|estinzione dei diritti per prescrizione", "cc 2934", "cc 2946", "cp 157"),
    _i("prescrizione ordinaria|prescrizione decennale", "cc 2946"),
    _i("prescrizione del diritto al risarcimento del danno|prescrizione quinquennale", "cc 2947", "cc 2948"),
    _i("interruzione della prescrizione|atto interruttivo della prescrizione", "cc 2943", "cc 2945"),
    _i("sospensione della prescrizione", "cc 2941", "cc 2942"),
    _i("decadenza", "cc 2964"),
    _i("azione revocatoria|revocatoria ordinaria|azione pauliana", "cc 2901"),
    _i("azione surrogatoria", "cc 2900"),
    _i("sequestro conservativo", "cpc 671", "cc 2905"),
    _i("ipoteca", "cc 2808"),
    _i("trascrizione della domanda giudiziale", "cc 2652"),
    # Proprietà, possesso, diritti reali
    _i("proprieta|diritto di proprieta", "cc 832"),
    _i("immissioni", "cc 844"),
    _i("distanze nelle costruzioni|distanze tra costruzioni", "cc 873"),
    _i("azione di rivendicazione|rivendicazione", "cc 948"),
    _i("servitu prediali|servitu", "cc 1027"),
    _i("servitu di passaggio coattivo|passaggio coattivo", "cc 1051"),
    _i("comunione", "cc 1100"),
    _i("scioglimento della comunione|divisione", "cc 1111", "cc 713"),
    _i("possesso", "cc 1140"),
    _i("usucapione|usucapione dei beni immobili", "cc 1158", "cc 1159", "cc 1161"),
    _i("azione di reintegrazione|azione di spoglio|reintegrazione nel possesso", "cc 1168"),
    _i("azione di manutenzione", "cc 1170"),
    _i("denuncia di nuova opera", "cc 1171"),
    _i("denuncia di danno temuto", "cc 1172"),
    # Condominio
    _i("parti comuni dell edificio|parti comuni|beni comuni del condominio", "cc 1117"),
    _i("supercondominio", "cc 1117-bis"),
    _i("distacco dal riscaldamento centralizzato|distacco dall impianto di riscaldamento", "cc 1118"),
    _i("innovazioni|innovazioni nel condominio", "cc 1120", "cc 1121"),
    _i("ripartizione delle spese condominiali|ripartizione delle spese|spese condominiali|millesimi",
       "cc 1123", "cc 1124"),
    _i("amministratore di condominio|nomina dell amministratore|revoca dell amministratore", "cc 1129", "cc 1130"),
    _i("assemblea condominiale|assemblea del condominio|costituzione dell assemblea|maggioranze condominiali",
       "cc 1136"),
    _i("impugnazione delle deliberazioni dell assemblea|impugnazione della delibera condominiale|delibera condominiale",
       "cc 1137"),
    _i("regolamento di condominio", "cc 1138"),
    _i("riscossione dei contributi condominiali|decreto ingiuntivo condominiale|condomino moroso", "disp_att_cc 63"),
    _i("mediazione in materia di condominio", "disp_att_cc 71-quater"),
    # Locazione
    _i("locazione|contratto di locazione", "cc 1571"),
    _i("riparazioni del locatore|obblighi del locatore", "cc 1575", "cc 1576"),
    _i("miglioramenti e addizioni|migliorie", "cc 1592", "cc 1593"),
    _i("sublocazione", "cc 1594"),
    _i("durata della locazione abitativa|canone concordato|contratto a canone concordato", "locazioni 2"),
    _i("disdetta del contratto di locazione|diniego di rinnovo alla prima scadenza", "locazioni 3"),
    _i("deposito cauzionale", "equo_canone 11"),
    _i("recesso del conduttore", "equo_canone 27", "locazioni 3"),
    _i("locazione ad uso diverso dall abitazione|locazione commerciale", "equo_canone 27", "equo_canone 34"),
    _i("indennita per la perdita dell avviamento|indennita di avviamento", "equo_canone 34"),
    _i("prelazione del conduttore|diritto di prelazione del conduttore", "equo_canone 38"),
    _i("morosita del conduttore|sanatoria della morosita|termine di grazia", "equo_canone 55", "equo_canone 5"),
    _i("intimazione di sfratto per morosita|sfratto per morosita|convalida di sfratto per morosita", "cpc 658", "cpc 663"),
    _i("licenza per finita locazione|sfratto per finita locazione", "cpc 657", "cpc 663"),
    _i("convalida di sfratto|convalida della licenza o dello sfratto", "cpc 663", "cpc 657", "cpc 658"),
    _i("cedolare secca", "cedolare 3"),
    # Famiglia e persone
    _i("separazione personale dei coniugi|separazione dei coniugi|separazione", "cc 150", "cc 151"),
    _i("addebito della separazione|separazione con addebito", "cc 151"),
    _i("assegno di mantenimento del coniuge|mantenimento del coniuge", "cc 156"),
    _i("divorzio|scioglimento del matrimonio|cessazione degli effetti civili del matrimonio", "divorzio 3", "divorzio 1"),
    _i("assegno divorzile", "divorzio 5"),
    _i("affidamento condiviso|affidamento condiviso dei figli|responsabilita genitoriale", "cc 337-ter"),
    _i("affidamento esclusivo|affidamento super esclusivo", "cc 337-quater"),
    _i("assegnazione della casa familiare|casa familiare", "cc 337-sexies"),
    _i("mantenimento dei figli maggiorenni|figli maggiorenni|assegno per i figli maggiorenni", "cc 337-septies"),
    _i("mantenimento dei figli|assegno di mantenimento dei figli", "cc 337-ter", "cc 315-bis"),
    _i("comunione legale dei beni|comunione legale", "cc 177"),
    _i("fondo patrimoniale", "cc 167", "cc 170"),
    _i("separazione dei beni", "cc 215"),
    _i("riconoscimento del figlio", "cc 250"),
    _i("disconoscimento della paternita", "cc 243-bis"),
    _i("dichiarazione giudiziale di paternita|accertamento della paternita", "cc 269"),
    _i("obbligazione alimentare|obbligo degli alimenti|alimenti", "cc 433", "cc 438"),
    _i("amministrazione di sostegno|amministratore di sostegno", "cc 404", "cc 405"),
    _i("interdizione", "cc 414"),
    _i("inabilitazione", "cc 415"),
    _i("adozione|adozione dei minori", "adozione 6", "adozione 7"),
    _i("unione civile|unioni civili|convivenza di fatto", "unioni_civili 1"),
    # Successioni
    _i("acquisto dell eredita|apertura della successione", "cc 456", "cc 459"),
    _i("accettazione dell eredita|accettazione espressa|accettazione tacita", "cc 470", "cc 474", "cc 476"),
    _i("accettazione con beneficio d inventario|beneficio d inventario|beneficio di inventario", "cc 484", "cc 490"),
    _i("rinuncia all eredita|rinunzia all eredita|rinuncia dell eredita", "cc 519", "cc 521"),
    _i("petizione di eredita", "cc 533"),
    _i("legittimari|quota di legittima|legittima|quota di riserva", "cc 536", "cc 537"),
    _i("quota disponibile", "cc 556"),
    _i("azione di riduzione|riduzione delle disposizioni lesive della legittima|lesione di legittima",
       "cc 553", "cc 554", "cc 555"),
    _i("successione legittima", "cc 565"),
    _i("testamento olografo", "cc 602"),
    _i("testamento pubblico", "cc 603"),
    _i("testamento segreto", "cc 604"),
    _i("legato", "cc 649"),
    _i("collazione", "cc 737"),
    _i("divisione ereditaria", "cc 713"),
    _i("dichiarazione di successione", "successioni 28"),
    # Processo civile
    _i("competenza per valore", "cpc 7"),
    _i("competenza per territorio|foro competente", "cpc 18", "cpc 20"),
    _i("litispendenza", "cpc 39"),
    _i("connessione|continenza", "cpc 40", "cpc 39"),
    _i("condanna alle spese|spese di lite|spese processuali", "cpc 91", "cpc 92"),
    _i("lite temeraria|responsabilita aggravata", "cpc 96"),
    _i("notificazione|notificazione degli atti", "cpc 137"),
    _i("notifica a mezzo pec|notificazione a mezzo posta elettronica certificata", "notifiche_avvocati 3-bis"),
    _i("rimessione in termini", "cpc 153"),
    _i("atto di citazione|citazione", "cpc 163"),
    _i("termini a comparire|termine a comparire", "cpc 163-bis"),
    _i("comparsa di costituzione e risposta|costituzione del convenuto", "cpc 167", "cpc 166"),
    _i("verifiche preliminari", "cpc 171-bis"),
    _i("memorie integrative|memorie 171 ter", "cpc 171-ter"),
    _i("querela di falso", "cpc 221"),
    _i("prova testimoniale", "cpc 244"),
    _i("procedimento semplificato di cognizione|rito semplificato", "cpc 281-decies"),
    _i("sospensione del processo", "cpc 295"),
    _i("interruzione del processo", "cpc 299"),
    _i("estinzione del processo", "cpc 307"),
    _i("termine per appellare|termine breve per impugnare|termine lungo per impugnare|termini per l impugnazione",
       "cpc 325", "cpc 327"),
    _i("appello|atto di appello", "cpc 342", "cpc 339"),
    _i("ricorso per cassazione|motivi di ricorso per cassazione", "cpc 360"),
    _i("revocazione", "cpc 395"),
    _i("opposizione di terzo", "cpc 404"),
    _i("rito del lavoro|controversie di lavoro", "cpc 409", "cpc 414"),
    _i("accertamento tecnico preventivo obbligatorio previdenziale", "cpc 445-bis"),
    _i("procedimento in materia di persone minorenni e famiglie|rito famiglia", "cpc 473-bis"),
    _i("decreto ingiuntivo|procedimento d ingiunzione|procedimento di ingiunzione|ricorso per decreto ingiuntivo",
       "cpc 633", "cpc 638", "cpc 641"),
    _i("provvisoria esecuzione del decreto ingiuntivo|decreto ingiuntivo provvisoriamente esecutivo", "cpc 642", "cpc 648"),
    _i("opposizione a decreto ingiuntivo|opposizione al decreto ingiuntivo", "cpc 645", "cpc 641", "cpc 650"),
    _i("procedimento cautelare|procedimenti cautelari", "cpc 669-bis"),
    _i("sequestro giudiziario", "cpc 670"),
    _i("accertamento tecnico preventivo", "cpc 696", "cpc 696-bis"),
    _i("consulenza tecnica preventiva", "cpc 696-bis"),
    _i("provvedimento d urgenza|provvedimenti d urgenza|ricorso ex art 700", "cpc 700"),
    _i("azione di classe|class action", "cpc 840-bis"),
    _i("mediazione obbligatoria|condizione di procedibilita mediazione", "mediazione 5"),
    # Esecuzione forzata
    _i("titolo esecutivo", "cpc 474"),
    _i("atto di precetto|precetto", "cpc 480"),
    _i("pignoramento", "cpc 491", "cpc 492"),
    _i("ricerca dei beni da pignorare con modalita telematiche|ricerca telematica dei beni", "cpc 492-bis"),
    _i("conversione del pignoramento", "cpc 495"),
    _i("intervento dei creditori", "cpc 499"),
    _i("pignoramento presso terzi|pignoramento del conto corrente", "cpc 543", "cpc 547"),
    _i("dichiarazione del terzo", "cpc 547", "cpc 548"),
    _i("limiti di pignorabilita|pignorabilita dello stipendio|pignoramento dello stipendio|pignoramento della pensione",
       "cpc 545"),
    _i("pignoramento immobiliare", "cpc 555"),
    _i("esecuzione per consegna o rilascio|rilascio dell immobile", "cpc 605", "cpc 608"),
    _i("esecuzione degli obblighi di fare|obblighi di fare e di non fare", "cpc 612"),
    _i("opposizione all esecuzione|opposizione a precetto", "cpc 615"),
    _i("opposizione agli atti esecutivi", "cpc 617"),
    _i("opposizione di terzo all esecuzione", "cpc 619"),
    _i("sospensione dell esecuzione", "cpc 624"),
    _i("estinzione del processo esecutivo", "cpc 629", "cpc 630"),
    # Spese di giustizia
    _i("contributo unificato", "spese_giustizia 9", "spese_giustizia 13"),
    _i("raddoppio del contributo unificato|doppio del contributo unificato", "spese_giustizia 13"),
    _i("anticipazione forfettaria", "spese_giustizia 30"),
    _i("patrocinio a spese dello stato|gratuito patrocinio|patrocinio gratuito", "spese_giustizia 74", "spese_giustizia 76"),
    _i("revoca del patrocinio a spese dello stato", "spese_giustizia 136"),
    # Diritto penale
    _i("legittima difesa", "cp 52"),
    _i("stato di necessita", "cp 54"),
    _i("delitto tentato|tentativo", "cp 56"),
    _i("attenuanti generiche|circostanze attenuanti generiche", "cp 62-bis"),
    _i("reato continuato|continuazione", "cp 81"),
    _i("recidiva", "cp 99"),
    _i("concorso di persone nel reato|concorso nel reato", "cp 110"),
    _i("particolare tenuita del fatto|tenuita del fatto", "cp 131-bis"),
    _i("prescrizione del reato|estinzione del reato per prescrizione", "cp 157", "cp 161"),
    _i("sospensione condizionale della pena", "cp 163"),
    _i("sospensione del procedimento con messa alla prova|messa alla prova", "cp 168-bis", "cpp 464-bis"),
    _i("peculato", "cp 314"),
    _i("concussione", "cp 317"),
    _i("corruzione|corruzione per l esercizio della funzione", "cp 318", "cp 319"),
    _i("violazione degli obblighi di assistenza familiare", "cp 570"),
    _i("maltrattamenti in famiglia|maltrattamenti contro familiari e conviventi", "cp 572"),
    _i("omicidio colposo", "cp 589"),
    _i("omicidio stradale", "cp 589-bis"),
    _i("lesioni personali", "cp 582"),
    _i("lesioni personali colpose", "cp 590"),
    _i("lesioni personali stradali", "cp 590-bis"),
    _i("diffamazione", "cp 595"),
    _i("violenza sessuale", "cp 609-bis"),
    _i("violenza privata", "cp 610"),
    _i("minaccia", "cp 612"),
    _i("atti persecutori|stalking", "cp 612-bis"),
    _i("furto", "cp 624"),
    _i("furto in abitazione|furto con strappo", "cp 624-bis"),
    _i("rapina", "cp 628"),
    _i("estorsione", "cp 629"),
    _i("truffa", "cp 640"),
    _i("truffa aggravata per il conseguimento di erogazioni pubbliche", "cp 640-bis"),
    _i("frode informatica", "cp 640-ter"),
    _i("appropriazione indebita", "cp 646"),
    _i("ricettazione", "cp 648"),
    _i("riciclaggio", "cp 648-bis"),
    _i("autoriciclaggio", "cp 648-ter.1"),
    _i("bancarotta fraudolenta", "ccii 322"),
    _i("omesso versamento di ritenute|omesso versamento iva", "reati_tributari 10-bis", "reati_tributari 10-ter"),
    _i("dichiarazione fraudolenta", "reati_tributari 2", "reati_tributari 3"),
    _i("responsabilita amministrativa degli enti|modello organizzativo 231", "enti_231 5", "enti_231 6"),
    # Procedura penale
    _i("costituzione di parte civile|parte civile", "cpp 74", "cpp 76"),
    _i("difensore di ufficio|difensore d ufficio", "cpp 97"),
    _i("restituzione nel termine", "cpp 175"),
    _i("intercettazioni|intercettazioni di conversazioni", "cpp 266", "cpp 267"),
    _i("misure cautelari personali|misure cautelari", "cpp 272", "cpp 273"),
    _i("esigenze cautelari", "cpp 274"),
    _i("arresti domiciliari", "cpp 284"),
    _i("custodia cautelare in carcere", "cpp 285"),
    _i("riesame|tribunale del riesame", "cpp 309"),
    _i("sequestro preventivo", "cpp 321"),
    _i("sequestro probatorio", "cpp 253"),
    _i("querela|diritto di querela", "cpp 336", "cp 120"),
    _i("improcedibilita per superamento dei termini di durata", "cpp 344-bis"),
    _i("incidente probatorio", "cpp 392"),
    _i("durata delle indagini preliminari|termini delle indagini", "cpp 405", "cpp 407"),
    _i("archiviazione|richiesta di archiviazione", "cpp 408", "cpp 411"),
    _i("opposizione alla richiesta di archiviazione|opposizione all archiviazione", "cpp 410"),
    _i("avviso di conclusione delle indagini preliminari|avviso di conclusione delle indagini|avviso 415 bis",
       "cpp 415-bis"),
    _i("richiesta di rinvio a giudizio", "cpp 416"),
    _i("udienza preliminare", "cpp 421", "cpp 424"),
    _i("giudizio abbreviato|rito abbreviato", "cpp 438"),
    _i("applicazione della pena su richiesta delle parti|applicazione della pena su richiesta|patteggiamento",
       "cpp 444", "cpp 445"),
    _i("giudizio direttissimo|rito direttissimo", "cpp 449"),
    _i("giudizio immediato|rito immediato", "cpp 453"),
    _i("decreto penale di condanna", "cpp 459"),
    _i("opposizione al decreto penale di condanna|opposizione a decreto penale", "cpp 461"),
    _i("sospensione del procedimento con messa alla prova dell imputato", "cpp 464-bis"),
    _i("appello penale", "cpp 593"),
    _i("ricorso per cassazione penale", "cpp 606"),
    _i("revisione|revisione della sentenza di condanna", "cpp 629"),
    _i("rescissione del giudicato", "cpp 629-bis"),
    # Amministrativo
    _i("termine del procedimento amministrativo|conclusione del procedimento", "procedimento 2"),
    _i("motivazione del provvedimento amministrativo|obbligo di motivazione", "procedimento 3"),
    _i("responsabile del procedimento", "procedimento 5", "procedimento 6"),
    _i("comunicazione di avvio del procedimento|avvio del procedimento", "procedimento 7"),
    _i("preavviso di rigetto|comunicazione dei motivi ostativi", "procedimento 10-bis"),
    _i("conferenza di servizi", "procedimento 14"),
    _i("segnalazione certificata di inizio attivita|scia", "procedimento 19"),
    _i("silenzio assenso", "procedimento 20"),
    _i("revoca del provvedimento amministrativo|revoca in autotutela", "procedimento 21-quinquies"),
    _i("annullamento d ufficio|annullamento in autotutela|autotutela amministrativa", "procedimento 21-novies"),
    _i("accesso ai documenti amministrativi|accesso agli atti|diritto di accesso", "procedimento 22",
       "procedimento 24", "procedimento 25"),
    _i("accesso civico|accesso civico generalizzato", "trasparenza 5"),
    _i("ricorso al tar|azione di annullamento|termine per il ricorso al tar|ricorso giurisdizionale amministrativo",
       "cpa 29", "cpa 41"),
    _i("azione di condanna|risarcimento del danno da provvedimento illegittimo", "cpa 30"),
    _i("azione avverso il silenzio|ricorso avverso il silenzio|silenzio inadempimento", "cpa 31", "cpa 117"),
    _i("misure cautelari nel processo amministrativo|sospensiva al tar|tutela cautelare", "cpa 55", "cpa 56"),
    _i("appello al consiglio di stato", "cpa 100", "cpa 101"),
    _i("giudizio di ottemperanza|ottemperanza", "cpa 112", "cpa 114"),
    _i("rito accesso|ricorso in materia di accesso", "cpa 116"),
    _i("rito appalti|ricorso in materia di appalti", "cpa 119", "cpa 120"),
    _i("ricorso straordinario al presidente della repubblica|ricorso straordinario", "ricorsi_amministrativi 8"),
    # Lavoro
    _i("obblighi del datore di lavoro in materia di sicurezza|tutela delle condizioni di lavoro", "cc 2087", "tusl 18"),
    _i("mansioni del lavoratore|mutamento di mansioni|demansionamento|ius variandi", "cc 2103"),
    _i("obbligo di fedelta|patto di non concorrenza", "cc 2105", "cc 2125"),
    _i("preavviso di licenziamento|recesso dal contratto a tempo indeterminato", "cc 2118"),
    _i("licenziamento per giusta causa|giusta causa|recesso per giusta causa", "cc 2119", "licenziamenti 1"),
    _i("licenziamento per giustificato motivo|giustificato motivo oggettivo|giustificato motivo soggettivo",
       "licenziamenti 3"),
    _i("impugnazione del licenziamento|termine per impugnare il licenziamento", "licenziamenti 6"),
    _i("licenziamento illegittimo|reintegrazione nel posto di lavoro|tutela reale", "statuto 18", "tutele_crescenti 3"),
    _i("tutele crescenti|licenziamento nel contratto a tutele crescenti", "tutele_crescenti 3"),
    _i("trattamento di fine rapporto|tfr", "cc 2120"),
    _i("automaticita delle prestazioni previdenziali|omissione contributiva|contributi omessi", "cc 2116"),
    _i("prescrizione dei crediti di lavoro|prescrizione della retribuzione", "cc 2948"),
    _i("controlli a distanza|videosorveglianza dei lavoratori", "statuto 4"),
    _i("sanzioni disciplinari|procedimento disciplinare", "statuto 7"),
    _i("repressione della condotta antisindacale|condotta antisindacale", "statuto 28"),
    _i("contratto a termine|contratto di lavoro a tempo determinato", "contratti_lavoro 19"),
    _i("somministrazione di lavoro", "contratti_lavoro 30"),
    _i("lavoro a tempo parziale|part time", "contratti_lavoro 4"),
    _i("lavoro agile|smart working", "lavoro_agile 18"),
    _i("documento di valutazione dei rischi|valutazione dei rischi", "tusl 28", "tusl 17"),
    _i("responsabile del servizio di prevenzione e protezione|rspp", "tusl 31", "tusl 32"),
    _i("formazione dei lavoratori", "tusl 37"),
    _i("sorveglianza sanitaria|medico competente", "tusl 41", "tusl 25"),
    _i("congedo di maternita", "maternita 16"),
    _i("congedo parentale", "maternita 32"),
    _i("permessi legge 104|permessi per assistenza a familiari disabili", "handicap 33"),
    # Previdenza
    _i("naspi|indennita di disoccupazione", "naspi 1", "naspi 3"),
    _i("prescrizione dei contributi previdenziali", "pensioni 3"),
    _i("pensione di inabilita", "invalidi_civili 12"),
    _i("assegno mensile di invalidita|assegno di invalidita civile", "invalidi_civili 13"),
    # Tributario
    _i("contraddittorio preventivo|contraddittorio endoprocedimentale", "contribuente 6-bis"),
    _i("tutela dell affidamento|legittimo affidamento del contribuente", "contribuente 10"),
    _i("autotutela tributaria", "contribuente 10-quater"),
    _i("interpello", "contribuente 11"),
    _i("liquidazione automatica delle dichiarazioni|controllo automatizzato", "accertamento 36-bis"),
    _i("controllo formale delle dichiarazioni", "accertamento 36-ter"),
    _i("accertamento sintetico|redditometro", "accertamento 38"),
    _i("accertamento induttivo|accertamento analitico induttivo", "accertamento 39"),
    _i("termine di decadenza dell accertamento|termini per l accertamento", "accertamento 43"),
    _i("ravvedimento operoso|ravvedimento", "sanzioni_tributarie 13"),
    _i("accertamento con adesione", "adesione 1", "adesione 6"),
    _i("ricorso tributario|ricorso alla corte di giustizia tributaria", "processo_tributario 18"),
    _i("termine per il ricorso tributario|termine per ricorrere", "processo_tributario 21"),
    _i("sospensione dell atto impugnato", "processo_tributario 47"),
    _i("conciliazione giudiziale tributaria|conciliazione tributaria", "processo_tributario 48"),
    # Impresa, società, crisi
    _i("assetti organizzativi adeguati|adeguati assetti", "cc 2086"),
    _i("doveri degli amministratori|diligenza degli amministratori", "cc 2392"),
    _i("azione sociale di responsabilita", "cc 2393"),
    _i("azione di responsabilita dei creditori sociali|responsabilita verso i creditori sociali", "cc 2394"),
    _i("responsabilita degli amministratori di srl|azione di responsabilita contro gli amministratori di srl",
       "cc 2476"),
    _i("responsabilita degli amministratori|azione di responsabilita contro gli amministratori", "cc 2392", "cc 2393",
       "cc 2476"),
    _i("impugnazione delle delibere assembleari|invalidita delle deliberazioni", "cc 2377", "cc 2479-ter"),
    _i("recesso del socio", "cc 2437", "cc 2473"),
    _i("scioglimento della societa|cause di scioglimento", "cc 2484"),
    _i("cessione d azienda|trasferimento d azienda", "cc 2556", "cc 2558", "cc 2112"),
    _i("concorrenza sleale", "cc 2598"),
    _i("stato di insolvenza|insolvenza|crisi d impresa", "ccii 2"),
    _i("composizione negoziata della crisi|composizione negoziata", "ccii 12"),
    _i("ristrutturazione dei debiti del consumatore|piano del consumatore|sovraindebitamento", "ccii 67"),
    _i("concordato minore", "ccii 74"),
    _i("concordato preventivo", "ccii 84"),
    _i("liquidazione giudiziale|fallimento|dichiarazione di fallimento", "ccii 121"),
    _i("azione revocatoria fallimentare|revocatoria fallimentare", "ccii 166"),
    _i("liquidazione controllata", "ccii 268"),
    _i("esdebitazione", "ccii 278", "ccii 282"),
    _i("marchio d impresa|tutela del marchio|contraffazione del marchio", "proprieta_industriale 20"),
    # Banca, finanza, assicurazioni
    _i("mutuo fondiario", "tub 38"),
    _i("forma dei contratti bancari|contratti bancari", "tub 117"),
    _i("modifica unilaterale delle condizioni contrattuali|ius variandi bancario", "tub 118"),
    _i("credito ai consumatori", "tub 121", "tub 124"),
    _i("servizi di investimento|intermediazione finanziaria", "tuf 21"),
    _i("azione diretta contro l assicuratore", "assicurazioni 144"),
    _i("procedura di risarcimento|offerta di risarcimento del danno rc auto", "assicurazioni 148"),
    _i("risarcimento diretto", "assicurazioni 149"),
    _i("fondo di garanzia per le vittime della strada", "assicurazioni 283"),
    # Consumatori
    _i("pratiche commerciali scorrette|pratiche commerciali ingannevoli", "consumo 20", "consumo 21"),
    _i("foro del consumatore", "consumo 66-bis", "consumo 33"),
    _i("diritto di recesso del consumatore|diritto di recesso|ripensamento", "consumo 52", "consumo 54"),
    _i("garanzia legale di conformita|garanzia legale|difetto di conformita|prodotto difettoso",
       "consumo 128", "consumo 129", "consumo 135-bis"),
    _i("responsabilita del produttore|danno da prodotti difettosi", "consumo 114"),
    # Privacy e digitale
    _i("domicilio digitale", "cad 3-bis"),
    _i("documento informatico|efficacia probatoria del documento informatico", "cad 20"),
    _i("copie informatiche|copia per immagine", "cad 22", "cad 23"),
    _i("firma digitale|firma elettronica qualificata", "cad 24", "cad 21"),
    _i("posta elettronica certificata|pec", "cad 48", "pec 4"),
    _i("trattamento dei dati personali per motivi di interesse pubblico", "privacy 2-sexies"),
    _i("consenso del minore|consenso dei minori ai servizi della societa dell informazione", "privacy 2-quinquies"),
    _i("trattamento dei dati relativi a condanne penali|dati giudiziari", "privacy 2-octies"),
    _i("reclamo al garante|reclamo al garante privacy", "privacy 141"),
    # Edilizia, paesaggio, ambiente
    _i("attivita edilizia libera", "tue 6"),
    _i("comunicazione di inizio lavori asseverata|cila", "tue 6-bis"),
    _i("permesso di costruire", "tue 10", "tue 11"),
    _i("segnalazione certificata di inizio attivita edilizia|scia edilizia", "tue 22"),
    _i("agibilita|segnalazione certificata per l agibilita", "tue 24"),
    _i("lottizzazione abusiva", "tue 30"),
    _i("demolizione delle opere abusive|interventi eseguiti in assenza di permesso|abuso edilizio|ordinanza di demolizione",
       "tue 31"),
    _i("accertamento di conformita|sanatoria edilizia|permesso in sanatoria", "tue 36", "tue 36-bis"),
    _i("sanzioni penali edilizie|reati edilizi", "tue 44"),
    _i("autorizzazione paesaggistica", "beni_culturali 146"),
    _i("rifiuti|definizione di rifiuto", "ambiente 183"),
    _i("bonifica dei siti contaminati|bonifica", "ambiente 242"),
    _i("danno ambientale", "ambiente 300"),
    # Circolazione stradale
    _i("patente a punti|decurtazione dei punti", "cds 126-bis"),
    _i("limiti di velocita|eccesso di velocita", "cds 142"),
    _i("precedenza|obbligo di precedenza", "cds 145"),
    _i("sorpasso", "cds 148"),
    _i("cinture di sicurezza", "cds 172"),
    _i("uso del telefono alla guida|uso di apparecchi radiotelefonici", "cds 173"),
    _i("guida sotto l influenza dell alcool|guida in stato di ebbrezza|alcoltest", "cds 186", "cds 186-bis"),
    _i("guida sotto l effetto di stupefacenti|guida in stato di alterazione da stupefacenti", "cds 187"),
    _i("omissione di soccorso|comportamento in caso di incidente|fuga dopo un incidente", "cds 189"),
    _i("obbligo di assicurazione|circolazione senza assicurazione", "cds 193"),
    _i("notificazione del verbale|notifica della multa", "cds 201"),
    _i("ricorso al prefetto", "cds 203"),
    _i("ricorso al giudice di pace contro la multa|opposizione al verbale|ricorso contro la multa", "cds 204-bis",
       "riti 7"),
    _i("sequestro del veicolo", "cds 213"),
    _i("fermo amministrativo del veicolo", "cds 214"),
    _i("sospensione della patente", "cds 218"),
    _i("revoca della patente", "cds 219"),
    _i("opposizione a ordinanza ingiunzione|opposizione alle sanzioni amministrative", "riti 6", "depenalizzazione 22"),
    # Immigrazione
    _i("permesso di soggiorno", "tui 5"),
    _i("permesso di soggiorno ue per soggiornanti di lungo periodo|carta di soggiorno", "tui 9"),
    _i("espulsione amministrativa|espulsione dello straniero|decreto di espulsione", "tui 13"),
    _i("trattenimento nel centro di permanenza per i rimpatri|trattenimento cpr", "tui 14"),
    _i("divieti di espulsione|protezione speciale", "tui 19"),
    _i("lavoro subordinato degli stranieri|ingresso per lavoro", "tui 22"),
    _i("ricongiungimento familiare", "tui 29"),
    _i("status di rifugiato|protezione internazionale|protezione sussidiaria", "qualifiche 2", "procedure_asilo 35"),
    _i("ricorso contro il diniego di protezione internazionale", "procedure_asilo 35-bis"),
    _i("cittadinanza italiana|acquisto della cittadinanza", "cittadinanza 1", "cittadinanza 9"),
    # Professione forense
    _i("formazione continua dell avvocato|aggiornamento professionale", "forense 11", "cdf 15"),
    _i("compenso dell avvocato|compensi professionali dell avvocato|patto di quota lite", "forense 13"),
    _i("parametri per la liquidazione dei compensi|liquidazione dei compensi", "parametri_forensi 4"),
    _i("equo compenso", "equo_compenso 1", "equo_compenso 3"),
    _i("dovere di competenza", "cdf 14"),
    _i("rapporto di fiducia e accettazione dell incarico", "cdf 23"),
    _i("conflitto di interessi|conflitto di interessi dell avvocato", "cdf 24"),
    _i("dovere di riservatezza e segreto professionale|segreto professionale", "cdf 28"),
    _i("rinuncia al mandato", "cdf 32"),
    _i("informazioni sull esercizio dell attivita professionale|pubblicita dell avvocato", "cdf 35"),
    _i("divieto di accaparramento di clientela|accaparramento di clientela", "cdf 37"),
    # Ordinamento militare
    _i("causa di servizio|dipendenza da causa di servizio|equo indennizzo", "causa_servizio 1"),
)

_VUOTE = {"il", "lo", "la", "i", "gli", "le", "un", "una", "uno", "di", "del", "dello", "della", "dei", "degli",
          "delle", "a", "al", "allo", "alla", "ai", "agli", "alle", "da", "dal", "dalla", "in", "nel", "nella", "nei",
          "su", "sul", "sulla", "per", "con", "e", "ed", "o", "d", "l", "ex", "art", "dell", "nell", "all", "dall",
          "sull", "un", "una"}
# Parole che indicano dove cercare, non l'istituto: «Cassazione patteggiamento» resta «patteggiamento».
_CONTORNO = {"cassazione", "cass", "sentenza", "sentenze", "giurisprudenza", "massima", "norma", "norme", "articolo",
             "codice", "come", "si", "cosa", "quando", "quanto", "chi", "che", "e", "corte", "costituzionale",
             "tar", "cga", "civ", "pen", "sez", "sezioni", "unite", "ordinanza", "ordinanze",
             "pronuncia", "pronunce", "circolare", "prassi", "inps", "agenzia", "entrate"}


def _parole(testo: str) -> list[str]:
    return [p for p in normalizza(testo).split() if p not in _VUOTE]



def _stessa_parola(a: str, b: str) -> bool:
    """Stessa parola o sua flessione («sfratto»/«sfratti», «abusivo»/«abusive»), non parole vicine («interpello»/
    «interdizione»): uguali, oppure diverse solo nelle ultime due lettere, con almeno quattro lettere in comune."""
    if a == b:
        return True
    comune = len(next((a[:i] for i in range(min(len(a), len(b)), 0, -1) if a[:i] == b[:i]), ""))
    return comune >= 4 and comune >= max(len(a), len(b)) - 2


_INDICE = [(tuple(_parole(nome)), istituto) for istituto in ISTITUTI for nome in istituto.nomi]


# Corti e uffici scritti nella domanda («Consiglio di Stato accesso agli atti»): si tolgono prima di leggere l'istituto.
_CORTI = re.compile(r"\b(?:consiglio di stato|corte costituzionale|corte di cassazione|corte suprema di cassazione|"
                    r"corte di giustizia(?: dell unione europea| ue)?|corte d appello|corte di appello|giudice di pace|"
                    r"sezioni unite|tribunale amministrativo regionale)\b")


def istituti_nominati(parole: list[str] | str) -> list[Istituto]:
    """Istituti il cui nome è nella domanda (parole già normalizzate, senza articoli e preposizioni).

    Un nome vale se tutte le sue parole compaiono nella domanda (anche flesse: «sfratti» per «sfratto», «rinunzia»
    per «rinuncia») e copre quasi tutta la domanda: «decreto ingiuntivo» sì, «decreto» da solo no. Prima i nomi più
    lunghi: «opposizione a decreto ingiuntivo» vince su «decreto ingiuntivo».
    """
    testo = _CORTI.sub(" ", normalizza(parole if isinstance(parole, str) else " ".join(parole)))
    domanda = [p for p in testo.split() if p not in _VUOTE and p not in _CONTORNO]
    if not domanda:
        return []
    trovati: list[tuple[int, Istituto]] = []
    for nome, istituto in _INDICE:
        if not nome or len(nome) > len(domanda):
            continue
        if all(any(_stessa_parola(r, w) for r in domanda) for w in nome):
            scoperte = len(domanda) - len(nome)
            if scoperte <= max(1, len(domanda) // 2):
                trovati.append((len(nome) * 10 - scoperte, istituto))
    trovati.sort(key=lambda v: -v[0])
    uscita: list[Istituto] = []
    for _punti, istituto in trovati:
        if istituto not in uscita:
            uscita.append(istituto)
    return uscita[:3]


def articoli_citati() -> list[tuple[str, str]]:
    """Tutti gli articoli citati dal lessico (per il test e per la scheda di controllo)."""
    visti: list[tuple[str, str]] = []
    for istituto in ISTITUTI:
        for voce in istituto.articoli:
            if voce not in visti:
                visti.append(voce)
    return visti


__all__ = ["ISTITUTI", "Istituto", "articoli_citati", "istituti_nominati"]
