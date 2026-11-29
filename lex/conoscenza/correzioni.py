"""Correzioni delle schede dalla revisione giuridica indipendente (25/11/2026), ciascuna sul testo vigente.

Ogni voce aggiunta è una regola scritta da avvocato con le parole della norma come ancora (controllata dal controllore
di Lex come ogni altra voce); ogni voce tolta è indicata con la sezione e il motivo. Le correzioni valgono per ID di
istituto: se l'istituto cambia nome resta la stessa correzione.

Le pronunce della Corte costituzionale riportate nelle note di Normattiva diventano voci della scheda con il loro
dispositivo letterale (``pronunce_costituzionali``): un articolo dichiarato illegittimo per intero non entra più nelle
voci; una dichiarazione «nella parte in cui» si riporta accanto al testo come regola risultante.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from lex.harness.modello import Punto, Rif


@dataclass(frozen=True)
class Aggiunta:
    sezione: str
    testo: str
    rif: tuple[tuple[str, str], ...]
    etichetta: str = "Regola dell'istituto (revisione giuridica)"


@dataclass(frozen=True)
class Correzione:
    aggiungi: tuple[Aggiunta, ...] = ()
    togli: tuple[tuple[str, str], ...] = ()          # (sezione o «*», espressione sul testo della voce)
    in_testa: tuple[str, ...] = ()                   # sezioni in cui le regole della revisione vanno per prime
    sposta: tuple[tuple[str, str, str], ...] = ()    # (dalla sezione, alla sezione, espressione sul testo della voce)
    togli_sinonimi: tuple[str, ...] = ()
    togli_situazioni: tuple[str, ...] = ()            # espressioni sul testo della situazione
    sintesi: str = ""                                 # sintesi scritta da avvocato (sostituisce quella automatica)
    motivo: str = ""


A = Aggiunta
_APPRENDISTI = A(
    "eccezioni", "Licenziamento dell'apprendista: la legge sui licenziamenti individuali vale anche per gli apprendisti. L'art. "
                 "10 l. 604/1966 è stato dichiarato illegittimo nella parte in cui non li comprende fra i beneficiari "
                 "dell'indennità dell'art. 9 (Corte cost. n. 14/1970) e nella parte in cui li esclude dagli artt. 1-8 e 11-13 "
                 "nel corso del rapporto di apprendistato (Corte cost. n. 169/1973): anche l'apprendista impugna il "
                 "licenziamento nei termini dell'art. 6.",
    (("l604:10", "non comprende gli apprendisti tra i beneficiari della indennità"),
     ("l604:10", "esclude gli apprendisti dall'applicabilità nei loro confronti")))
_INVALIDITA_CIVILE = A(
    "termini", "Invalidità civile, cecità e sordità civile, handicap e disabilità: non c'è ricorso amministrativo e la domanda "
               "al giudice (l'istanza di accertamento tecnico preventivo obbligatorio dell'art. 445-bis c.p.c.) va proposta, a "
               "pena di decadenza, entro sei mesi dalla comunicazione del provvedimento.",
    (("dl269:42", "entro e non oltre sei mesi dalla data di comunicazione all'interessato del provvedimento emanato in sede "
                  "amministrativa"),
     ("dl269:42", "non trovano applicazione le disposizioni in materia di ricorso amministrativo")))
_CAUTELARE = (
    A("rimedi", "Contro l'ordinanza che concede o nega il provvedimento cautelare si propone reclamo al collegio nel termine "
                "perentorio di quindici giorni dalla pronuncia in udienza o dalla comunicazione o notificazione, se anteriore; "
                "non si appella e non si applicano i mezzi di impugnazione delle sentenze.",
      (("cpc:669terdecies", "è ammesso reclamo nel termine perentorio di quindici giorni dalla pronuncia in udienza ovvero "
                            "dalla comunicazione o dalla notificazione se anteriore"),)),
    A("termini", "Se il provvedimento è concesso prima della causa, il giudizio di merito va iniziato nel termine perentorio "
                 "fissato dal giudice, non superiore a sessanta giorni, o in mancanza entro sessanta giorni, a pena di "
                 "inefficacia.",
      (("cpc:669octies", "deve fissare un termine perentorio non superiore a sessanta giorni per l'inizio del giudizio di merito"),
       ("cpc:669octies", "la causa di merito deve essere iniziata entro il termine perentorio di sessanta giorni"))),
    A("giudice_rito", "La domanda cautelare si propone con ricorso al giudice competente, non con citazione.",
      (("cpc:669bis", "La domanda si propone con ricorso"),)),
)
_SEQUESTRO = _CAUTELARE + (
    A("termini", "Il provvedimento che autorizza il sequestro perde efficacia se non è eseguito entro trenta giorni dalla "
                 "pronuncia.", (("cpc:675", "perde efficacia, se non e' eseguito entro il termine di trenta giorni dalla pronuncia"),)),
    A("presupposti", "Il sequestro conservativo si autorizza su istanza del creditore che ha fondato timore di perdere la "
                     "garanzia del proprio credito.",
      (("cpc:671", "su istanza del creditore che ha fondato timore di perdere la garanzia del proprio credito"),)),
)
_OPPOSIZIONE_DI = (
    A("giudice_rito", "Competenza funzionale e inderogabile: l'opposizione si propone davanti all'ufficio giudiziario al quale "
                      "appartiene il giudice che ha emesso il decreto (anche il giudice di pace); il criterio del valore non "
                      "si applica.", (("cpc:645", "L'opposizione si propone davanti all'ufficio giudiziario al quale appartiene "
                                                  "il giudice che ha emesso il decreto"),)),
    A("eccezioni", "L'opponente (il debitore) è attore in senso formale: eccezioni e domande riconvenzionali vanno proposte "
                   "nell'atto introduttivo dell'opposizione, notificato al ricorrente; la comparsa di risposta è dell'opposto.",
      (("cpc:645", "L'atto introduttivo e' notificato al ricorrente nei modi di cui all'articolo 638"),)),
)
_GARANTE = (
    A("termini", "Il Garante decide il reclamo entro nove mesi dalla presentazione (dodici con motivate esigenze istruttorie "
                 "comunicate all'interessato).",
      (("privacy:143", "Il Garante decide il reclamo entro nove mesi dalla data di presentazione"),
       ("privacy:143", "il reclamo e' deciso entro dodici mesi"))),
    A("rimedi", "Contro il provvedimento del Garante si ricorre al tribunale, a pena di inammissibilità, entro trenta giorni "
                "dalla comunicazione (sessanta se il ricorrente risiede all'estero); scaduto il termine per la decisione senza "
                "provvedimento, entro trenta giorni dalla scadenza.",
      (("dlgs150_11:10", "è proposto, a pena di inammissibilità, entro trenta giorni dalla data di comunicazione del provvedimento"),
       ("dlgs150_11:10", "entro trenta giorni dalla scadenza del predetto termine, ricorrere al Tribunale"))),
    A("giudice_rito", "Il ricorso segue il rito del lavoro davanti al tribunale del luogo del titolare del trattamento o della "
                      "residenza dell'interessato, in via alternativa.",
      (("dlgs150_11:10", "sono regolate dal rito del lavoro"),
       ("dlgs150_11:10", "il tribunale del luogo in cui il titolare del trattamento risiede o ha sede ovvero il tribunale del "
                         "luogo di residenza dell'interessato"))),
)

# Seconda revisione, punto 3: decreto ingiuntivo per crediti di lavoro (retribuzioni, TFR). La regola generica del
# monitorio («giudice competente per valore», «giudice di pace o tribunale») non vale: la competenza è per materia.
_DI_LAVORO = (
    A("giudice_rito", "Per i crediti di lavoro il ricorso per decreto ingiuntivo va sempre al tribunale in funzione di giudice "
                      "del lavoro, qualunque sia l'importo: per l'ingiunzione è competente il giudice che lo sarebbe per la "
                      "domanda ordinaria, e le controversie di lavoro sono di competenza del tribunale in funzione di giudice "
                      "del lavoro. Il valore non conta e il giudice di pace non è mai competente.",
      (("cpc:637", "che sarebbe competente per la domanda proposta in via ordinaria"),
       ("cpc:413", "sono in primo grado di competenza del tribunale in funzione di giudice del lavoro"))),
    A("termini", "L'opposizione al decreto ingiuntivo per crediti di lavoro segue il rito del lavoro: si propone con ricorso, "
                 "che va depositato in cancelleria entro i quaranta giorni dalla notificazione del decreto. Notificare l'atto "
                 "nel termine e depositarlo dopo non basta: il decreto diventa definitivo.",
      (("cpc:641", "nel termine di quaranta giorni"),
       ("cpc:645", "il giudizio si svolge secondo le norme del processo di cognizione davanti al giudice adito"),
       ("cpc:414", "La domanda si propone con ricorso"))),
)
_TOGLI_DI_GENERICO = (("rimedi", r"giudice competente per valore"), ("giudice_rito", r"giudice di pace o il tribunale che sarebbe"),
                      ("presupposti", r"estratti autentici delle scritture contabili"), ("documenti", r"fatture"),
                      ("orientamenti", r"avvocati e procuratori|onorari professionali"),
                      ("*", r"^La prescrizione decorre dal giorno in cui il diritto può essere fatto valere"))

_TOGLI_DECORRENZA = (("*", r"^La prescrizione decorre dal giorno in cui il diritto può essere fatto valere"),)
_GIUDICE_SINISTRI = (
    A("giudice_rito", "Risarcimento del danno da circolazione di veicoli e natanti: è competente il giudice di pace se il "
                      "valore della controversia non supera venticinquemila euro; oltre, il tribunale.",
      (("cpc:7", "purche' il valore della controversia non superi venticinquemila euro"),
       ("cpc:9", "Il tribunale e' competente per tutte le cause che non sono di competenza di altro giudice"))),
)

CORREZIONI: dict[str, Correzione] = {
    # Seconda revisione, punto 5: foro esclusivo per gli enti previdenziali e giudice dell'ottemperanza.
    "esecuzione_contro_pa": Correzione(aggiungi=(
        A("giudice_rito", "Pignoramento di crediti contro le pubbliche amministrazioni dell'art. 413, quinto comma, c.p.c.: è "
                          "competente, salvo quanto disposto dalle leggi speciali, il giudice del luogo dove ha sede l'ufficio "
                          "dell'Avvocatura dello Stato nel cui distretto il creditore ha la residenza, il domicilio, la dimora "
                          "o la sede. La legge speciale più importante riguarda gli enti previdenziali (voce che segue).",
          (("cpc:26bis", "salvo quanto disposto dalle leggi speciali"),
           ("cpc:26bis", "il giudice del luogo dove ha sede l'ufficio dell'Avvocatura dello Stato nel cui distretto il "
                         "creditore ha la residenza, il domicilio, la dimora o la sede"))),
        A("giudice_rito", "Pignoramento presso terzi contro INPS, INAIL e gli altri enti di previdenza e assistenza "
                          "obbligatorie organizzati su base territoriale: va instaurato, a pena di improcedibilità rilevabile "
                          "d'ufficio, esclusivamente davanti al giudice dell'esecuzione della sede principale del tribunale "
                          "nella cui circoscrizione ha sede l'ufficio giudiziario che ha emesso il titolo. Il foro "
                          "dell'Avvocatura dello Stato (art. 26-bis c.p.c.) vale per le altre amministrazioni.",
          (("dl669:14", "deve essere instaurato, a pena di improcedibilità rilevabile d'ufficio, esclusivamente innanzi al "
                        "giudice dell'esecuzione della sede principale del Tribunale"),)),
        A("termini", "Contro gli enti previdenziali il pignoramento perde efficacia se entro un anno dal suo compimento non è "
                     "disposta l'assegnazione; l'ordinanza di assegnazione perde efficacia se il creditore non riscuote le "
                     "somme entro un anno da quando è stata emessa.",
          (("dl669:14", "Il pignoramento perde efficacia quando dal suo compimento è trascorso un anno"),
           ("dl669:14", "entro il termine di un anno dalla data in cui è stata emessa"))),
        A("giudice_rito", "Ottemperanza: per le sentenze del giudice amministrativo il ricorso si propone al giudice che ha "
                          "emesso il provvedimento (lo stesso TAR, anche per le sue sentenze confermate in appello con lo "
                          "stesso contenuto); per le sentenze del giudice ordinario passate in giudicato, al TAR nella cui "
                          "circoscrizione ha sede il giudice che ha emesso la sentenza.",
          (("cpa:113", "al giudice che ha emesso il provvedimento della cui ottemperanza si tratta"),
           ("cpa:113", "al tribunale amministrativo regionale nella cui circoscrizione ha sede il giudice che ha emesso la "
                       "sentenza"))),),
        togli=(("eccezioni", r"reintegrazione dei capitoli"),
               ("giudice_rito", r"^Pignoramento di crediti contro una pubblica amministrazione:")),
        sintesi="Notificare il titolo e attendere 120 giorni, poi precetto e pignoramento presso terzi (foro dell'Avvocatura "
                "dello Stato; contro INPS, INAIL e gli altri enti previdenziali, foro esclusivo del tribunale dell'ufficio che "
                "ha emesso il titolo); in alternativa, per le sentenze passate in giudicato, ricorso per ottemperanza al "
                "giudice amministrativo.",
        motivo="seconda revisione, punto 5"),
    # Seconda revisione, punto 6: disdetta a diciotto mesi e rinnovo di nove anni per alberghi e teatri.
    "sfratto_finita_locazione": Correzione(aggiungi=(
        A("rimedi", "Nelle locazioni ad uso diverso dall'abitazione il contratto si rinnova di sei anni in sei anni, salvo "
                    "disdetta con lettera raccomandata almeno dodici mesi prima della scadenza. Per gli immobili adibiti ad "
                    "attività alberghiere o teatrali il rinnovo è di nove anni in nove anni e la disdetta va data almeno "
                    "diciotto mesi prima. Alla prima scadenza il locatore può negare il rinnovo solo per i motivi di legge.",
          (("l392:28", "rispettivamente almeno 12 o 18 mesi prima della scadenza"), ("l392:28", "di nove anni in nove anni"),
           ("l392:28", "soltanto per i motivi di cui all'articolo 29"))),),
        togli=(("rimedi", r"almeno dodici mesi prima della scadenza; alla prima scadenza"),
               ("termini", r"termini di validità della concessione")), motivo="seconda revisione, punto 6"),
    "di_retribuzioni": Correzione(aggiungi=_DI_LAVORO, togli=_TOGLI_DI_GENERICO, motivo="seconda revisione, punto 3"),
    "tfr": Correzione(aggiungi=_DI_LAVORO, togli=_TOGLI_DI_GENERICO, motivo="seconda revisione, n. 141"),
    "cpa_procedimento_di_ingiunzione": Correzione(aggiungi=(
        A("presupposti", "Davanti al giudice amministrativo il decreto ingiuntivo si chiede nelle controversie di giurisdizione "
                         "esclusiva su diritti soggettivi di natura patrimoniale, con le norme del codice di procedura civile.",
          (("cpa:118", "Nelle controversie devolute alla giurisdizione esclusiva del giudice amministrativo, aventi ad oggetto "
                       "diritti soggettivi di natura patrimoniale"),)),
        A("termini", "L'opposizione al decreto si propone con ricorso nel termine di quaranta giorni dalla notificazione del "
                     "decreto indicato nell'ingiunzione (non il termine di sessanta giorni dell'azione di annullamento).",
          (("cpa:118", "L'opposizione si propone con ricorso"), ("cpc:641", "nel termine di quaranta giorni"))),
        A("giudice_rito", "Per l'ingiunzione è competente il presidente o un magistrato da lui delegato.",
          (("cpa:118", "Per l'ingiunzione e' competente il presidente o un magistrato da lui delegato"),))),
        togli=(("termini", r"azione di annullamento"),), motivo="revisione n. 4"),
    "cpc_sequestro": Correzione(aggiungi=_SEQUESTRO, togli=(("rimedi", r"mezzi per impugnare le sentenze"),
                                                           ("giudice_rito", r"citazione a comparire"),), motivo="revisione n. 13"),
    "cc_sequestro_conservativo_mezzi_di_conservazione_della_garanzia_patrim": Correzione(
        aggiungi=_SEQUESTRO, togli=(("giudice_rito", r"citazione a comparire|Il tribunale è competente|giudice di pace è competente"),
                                    ("termini", r"dieci anni|tempo determinato dalla legge")), motivo="revisione n. 53"),
    "foro_consumatore": Correzione(aggiungi=(
        A("giudice_rito", "Il foro del consumatore fissa solo il luogo (residenza o domicilio del consumatore); il giudice si "
                          "sceglie per valore e materia: giudice di pace fino a diecimila euro per le cause sui beni mobili, "
                          "altrimenti il tribunale.",
          (("dlgs206:66bis", "la competenza territoriale inderogabile e' del giudice del luogo di residenza o di domicilio del "
                             "consumatore"),
           ("cpc:7", "beni mobili di valore non superiore a diecimila euro"),
           ("cpc:9", "Il tribunale e' competente per tutte le cause che non sono di competenza di altro giudice"))),),
        togli=(("*", r"€\s?\d|Giudice di pace del luogo di residenza"),),
        sintesi="Il consumatore agisce o è convenuto davanti al giudice del luogo della sua residenza o del suo domicilio "
                "(foro inderogabile); il giudice è il giudice di pace o il tribunale secondo il valore e la materia. Se la "
                "causa è proposta altrove: eccezione di incompetenza per territorio.", motivo="revisione n. 27"),
    "cc_mediazione": Correzione(aggiungi=(
        A("termini", "Il diritto del mediatore al pagamento della provvigione si prescrive in un anno.",
          (("cc:2950", "Si prescrive in un anno il diritto del mediatore al pagamento della provvigione"),)),),
        togli=(("termini", r"dieci anni|tempo determinato dalla legge"),), motivo="revisione n. 31"),
    "cc_prescrizioni_brevi": Correzione(aggiungi=(
        A("termini", "Si prescrive in un anno il diritto del mediatore al pagamento della provvigione.",
          (("cc:2950", "Si prescrive in un anno il diritto del mediatore al pagamento della provvigione"),)),
        A("termini", "Si prescrivono in un anno i diritti derivanti dai contratti di spedizione e di trasporto (diciotto mesi "
                     "se il trasporto ha inizio o termine fuori d'Europa).",
          (("cc:2951", "Si prescrivono in un anno i diritti derivanti dal contratto di spedizione e dal contratto di trasporto"),
           ("cc:2951", "diciotto mesi se il trasporto ha inizio o termine fuori d'Europa"))),
        A("termini", "Gli altri diritti derivanti dal contratto di assicurazione si prescrivono in due anni dal fatto su cui il "
                     "diritto si fonda (dieci anni per l'assicurazione sulla vita); le rate di premio in un anno.",
          (("cc:2952", "si prescrivono in due anni dal giorno in cui si e' verificato il fatto su cui il diritto si fonda"),
           ("cc:2952", "Il diritto al pagamento delle rate di premio si prescrive in un anno dalle singole scadenze")))),
        motivo="revisione n. 93"),
    "cc_luci_e_delle_vedute": Correzione(aggiungi=(
        A("termini", "L'azione del proprietario contro la veduta illegittima è un'azione reale (negatoria) e non si estingue per "
                     "il decorso di dieci anni: il limite è l'acquisto della servitù da parte del vicino per usucapione "
                     "ventennale.",
          (("cc:949", "Il proprietario puo' agire per far dichiarare l'inesistenza di diritti affermati da altri sulla cosa"),
           ("cc:1158", "si acquistano in virtu' del possesso continuato per venti anni"))),),
        togli=(("termini", r"dieci anni|tempo determinato dalla legge"),), motivo="revisione n. 39"),
    "dlgs286_controllo_delle_frontiere_respingimento_ed_espulsione": Correzione(aggiungi=(
        A("giudice_rito", "Il decreto di espulsione del prefetto si impugna davanti al giudice di pace del luogo in cui ha sede "
                          "l'autorità che ha disposto l'espulsione, con il rito semplificato di cognizione.",
          (("dlgs286:13", "Avverso il decreto di espulsione può essere presentato ricorso all'autorità giudiziaria ordinaria"),
           ("dlgs150:18", "È competente il giudice di pace del luogo in cui ha sede l'autorità che ha disposto l'espulsione"),
           ("dlgs150:18", "sono regolate dal rito semplificato di cognizione"))),
        A("termini", "Il ricorso contro il decreto di espulsione si propone, a pena di inammissibilità, entro venti giorni dalla "
                     "notificazione (quaranta se il ricorrente risiede all'estero).",
          (("dlgs150:18", "entro venti giorni dalla notificazione del provvedimento, ovvero entro quaranta giorni"),))),
        motivo="revisione n. 55"),
    "cpc_impugnazioni_in_generale": Correzione(aggiungi=(
        A("giudice_rito", "L'appello contro le sentenze del giudice di pace si propone al tribunale, quello contro le sentenze "
                          "del tribunale alla corte d'appello del luogo del giudice che ha pronunciato.",
          (("cpc:341", "L'appello contro le sentenze del giudice di pace e del tribunale si propone rispettivamente al tribunale "
                       "ed alla corte di appello"),)),
        A("giudice_rito", "Le sentenze d'appello o in unico grado si impugnano con ricorso per cassazione; la revocazione si "
                          "propone davanti allo stesso giudice che ha pronunciato la sentenza.",
          (("cpc:360", "Le sentenze pronunciate in grado d'appello o in unico grado possono essere impugnate con ricorso per "
                       "cassazione"),
           ("cpc:398", "La revocazione si propone con citazione davanti allo stesso giudice che ha pronunciato la sentenza "
                       "impugnata")))),
        togli=(("giudice_rito", r"Il tribunale è competente per tutte|giudice di pace è competente|citazione a comparire"),),
        motivo="revisione n. 58"),
    "opposizione_di": Correzione(aggiungi=_OPPOSIZIONE_DI, togli=(
        ("giudice_rito", r"Il tribunale è competente per tutte|giudice di pace è competente per le cause"),
        ("eccezioni", r"comparsa di risposta")), motivo="revisione n. 73"),
    "opposizione_tardiva_di": Correzione(aggiungi=_OPPOSIZIONE_DI[:1], togli=(
        ("giudice_rito", r"Il tribunale è competente per tutte|giudice di pace è competente per le cause"),
        ("eccezioni", r"comparsa di risposta")), motivo="revisione n. 70"),
    "reclamo_garante": Correzione(aggiungi=_GARANTE, togli=(("termini", r"dieci anni|tempo determinato dalla legge"),),
                                  motivo="revisione n. 98"),
    "privacy_tutela_dinanzi_al_garante": Correzione(aggiungi=_GARANTE[1:], motivo="revisione n. 101"),
    "atpo_445bis": Correzione(aggiungi=(
        A("termini", "Invalidità civile: la domanda giudiziale (oggi l'istanza di accertamento tecnico preventivo) si propone, "
                     "a pena di decadenza, entro sei mesi dalla comunicazione del provvedimento amministrativo; il ricorso "
                     "amministrativo non si applica.",
          (("dl269:42", "La domanda giudiziale e' proposta, a pena di decadenza, avanti alla competente autorita' giudiziaria "
                        "entro e non oltre sei mesi dalla data di comunicazione all'interessato del provvedimento emanato in "
                        "sede amministrativa"),
           ("dl269:42", "non trovano applicazione le disposizioni in materia di ricorso amministrativo"))),), motivo="revisione n. 95"),
    "deposito_cauzionale": Correzione(aggiungi=(
        A("termini", "La restituzione del deposito è un credito che sorge alla riconsegna dell'immobile e si prescrive nel "
                     "termine ordinario di dieci anni; gli interessi legali annuali sul deposito seguono la prescrizione "
                     "quinquennale delle prestazioni periodiche.",
          (("cc:2946", "i diritti si estinguono per prescrizione con il decorso di dieci anni"),
           ("l392:11", "Esso e' produttivo di interessi legali che debbono essere corrisposti al conduttore alla fine di ogni anno"),
           ("cc:2948", "tutto cio' che deve pagarsi periodicamente ad anno o in termini piu' brevi"))),),
        togli=(("termini", r"pigioni delle case"),), motivo="revisione n. 147"),
    "l392_locazione_di_immobili_urbani_adibiti_ad_uso_di_abitazione": Correzione(aggiungi=(
        A("eccezioni", "Per le locazioni abitative gli artt. 1, 3 e da 12 a 26 l. 392/1978 (durata, rinnovazione, equo canone) "
                       "sono abrogati; durata e rinnovo seguono la l. 431/1998 (canale libero e canale concordato).",
          (("l392:1", "ha disposto (con l'art. 14 comma 4) l'abrogazione del presente articolo \"limitatamente alle locazioni "
                      "abitative\""),
           ("l431:2", "durata non inferiore a quattro anni"))),),
        togli_sinonimi=("rinnovazione tacita", "equo canone"),
        togli_situazioni=(r"rinnov|equo canone|disdetta",),
        sintesi="Locazioni abitative: durata, rinnovo e canone seguono la l. 431/1998. Della l. 392/1978 restano in vigore gli "
                "artt. 2 e da 4 a 11 (sublocazione, recesso del conduttore, morosità, successione nel contratto, oneri "
                "accessori, deposito cauzionale); gli artt. 1, 3 e da 12 a 26 sono abrogati per le locazioni abitative.",
        motivo="revisione n. 68"),
    # Seconda revisione, punto 2: nei crediti di lavoro privato la decorrenza ordinaria dell'art. 2935 c.c. non vale per
    # le retribuzioni (vale la regola di Corte cost. n. 63/1966, scritta fra i termini).
    # Seconda revisione, punto 10: la decadenza dell'art. 47 d.P.R. 639/1970 è il termine che fa perdere la causa.
    "ricorso_442": Correzione(aggiungi=(
        A("eccezioni", "Invalidità civile, cecità e sordità civile, handicap e disabilità: non si segue questa scheda. Non "
                       "c'è ricorso amministrativo e la domanda al giudice "
                       "(l'istanza di accertamento tecnico preventivo obbligatorio dell'art. 445-bis c.p.c.) va proposta, a "
                       "pena di decadenza, entro sei mesi dalla comunicazione del provvedimento.",
          (("dl269:42", "entro e non oltre sei mesi dalla data di comunicazione all'interessato del provvedimento emanato in "
                        "sede amministrativa"),
           ("dl269:42", "non trovano applicazione le disposizioni in materia di ricorso amministrativo"))),),
        sposta=(("rimedi", "termini", r"^Decadenza:"),), motivo="seconda revisione, punto 10; terza revisione, §2.5"),
    # Procedibilità nelle locazioni: i termini della morosità stanno fra i termini; effetto della domanda di mediazione.
    "procedibilita_locazione": Correzione(aggiungi=(
        A("termini", "Dal momento in cui la comunicazione della domanda di mediazione perviene alle parti, la domanda produce "
                     "sulla prescrizione gli effetti della domanda giudiziale e impedisce la decadenza, per una sola volta.",
          (("dlgs28:8", "la domanda di mediazione produce sulla prescrizione gli effetti della domanda giudiziale e impedisce "
                        "la decadenza per una sola volta"),)),),
        sposta=(("presupposti", "termini", r"decorsi venti giorni dalla scadenza|non superiore a novanta giorni"),),
        sintesi="Azioni ordinarie di locazione: la mediazione è condizione di procedibilità. Sfratto per morosità o per "
                "finita locazione: intimazione con citazione per la convalida senza mediazione preventiva; la mediazione "
                "va avviata dopo il mutamento del rito. Tribunale del luogo dell'immobile.",
        motivo="seconda revisione, §2.10"),
    # ------------------------------------------------------------ terza revisione, punto 6 (errori pieni e ancora presenti)
    "dlgs285_guida_sotto_l_influenza_dell_alcool": Correzione(aggiungi=(
        A("presupposti", "Lettera a): tasso alcolemico superiore a 0,5 e non superiore a 0,8 g/l. Illecito amministrativo: "
                         "sanzione da 543 a 2.170 euro e sospensione della patente da tre a sei mesi.",
          (("dlgs285:186", "superiore a 0,5 e non superiore a 0,8 grammi per litro"),
           ("dlgs285:186", "della sospensione della patente di guida da tre a sei mesi"))),
        A("presupposti", "Lettera b): tasso superiore a 0,8 e non superiore a 1,5 g/l. Reato: ammenda da 800 a 3.200 euro e "
                         "arresto fino a sei mesi; sospensione della patente da sei mesi a un anno.",
          (("dlgs285:186", "superiore a 0,8 e non superiore a 1,5 grammi per litro"),
           ("dlgs285:186", "della sospensione della patente di guida da sei mesi ad un anno"))),
        A("presupposti", "Lettera c): tasso superiore a 1,5 g/l. Reato: ammenda da 1.500 a 6.000 euro e arresto da sei mesi a "
                         "un anno; sospensione della patente da uno a due anni (raddoppiata se il veicolo è di persona estranea "
                         "al reato); confisca del veicolo, salvo che appartenga a persona estranea al reato; revoca della "
                         "patente in caso di recidiva nel biennio.",
          (("dlgs285:186", "superiore a 1,5 grammi per litro"),
           ("dlgs285:186", "della sospensione della patente di guida da uno a due anni"),
           ("dlgs285:186", "e' sempre disposta la confisca del veicolo con il quale e' stato commesso il reato"))),),
        togli=(("presupposti", r"da tre a sei mesi; b\)|da sei mesi ad un anno; c\)"),), motivo="terza revisione, art. 186 cod. strada"),
    "cc_depositi_bancari": Correzione(aggiungi=(
        A("eccezioni", "Stipendi e pensioni accreditati sul conto: le somme accreditate prima del pignoramento si pignorano solo "
                       "per la parte che supera il triplo dell'assegno sociale; quelle accreditate alla data del pignoramento o "
                       "dopo, nei limiti dei commi terzo, quarto, quinto e settimo dell'art. 545 c.p.c. Il pignoramento oltre i "
                       "limiti è parzialmente inefficace e l'inefficacia è rilevata dal giudice anche d'ufficio.",
          (("cpc:545", "per l'importo eccedente il triplo dell'assegno sociale"),
           ("cpc:545", "nei limiti previsti dal terzo, quarto, quinto e settimo comma"),
           ("cpc:545", "e' parzialmente inefficace"))),),
        togli=(("orientamenti", r"assoggettabili a espropriazione forzata|sequestrabilità e pignorabilità"),),
        motivo="terza revisione, art. 545 c.p.c."),
    "cc_interruzione_della_prescrizione": Correzione(aggiungi=(
        A("termini", "Se il processo si estingue, l'effetto interruttivo resta ma la sospensione no: il nuovo periodo di "
                     "prescrizione comincia dalla data dell'atto interruttivo (la notifica dell'atto introduttivo), non dalla "
                     "chiusura del giudizio. Il diritto può quindi essere già prescritto.",
          (("cc:2945", "Se il processo si estingue, rimane fermo l'effetto interruttivo e il nuovo periodo di prescrizione "
                       "comincia dalla data dell'atto interruttivo"),)),
        A("termini", "Arbitrato: la prescrizione non corre dalla notificazione dell'atto con la domanda di arbitrato fino a "
                     "quando il lodo non è più impugnabile o passa in giudicato la sentenza sull'impugnazione.",
          (("cc:2945", "Nel caso di arbitrato la prescrizione non corre dal momento della notificazione dell'atto contenente "
                       "la domanda di arbitrato"),))), motivo="terza revisione, art. 2945 c.c."),
    "cpc_disposizioni_relative_a_minori_interdetti_e_inabilitati": Correzione(aggiungi=(
        A("giudice_rito", "Vendita dei beni del minore o dell'interdetto: oggi autorizza il giudice tutelare, non il tribunale. I "
                          "genitori non possono alienare i beni del figlio senza l'autorizzazione del giudice tutelare; il "
                          "tutore non può alienare beni senza l'autorizzazione del giudice tutelare, che nell'autorizzare la "
                          "vendita stabilisce se farla all'incanto o a trattative private e fissa il prezzo minimo.",
          (("cc:320", "dopo autorizzazione del giudice tutelare"),
           ("cc:374", "Il tutore non puo' senza l'autorizzazione del giudice tutelare"),
           ("cc:376", "il giudice tutelare determina se debba farsi all'incanto o a trattative private"))),),
        sposta=(("giudice_rito", "eccezioni", r"sentito il parere del giudice tutelare"),), in_testa=("giudice_rito",),
        motivo="terza revisione, giudice tutelare"),
    "permesso_soggiorno": Correzione(aggiungi=(
        A("eccezioni", "Il giudice cambia secondo il provvedimento. Diniego, revoca o mancato rinnovo del permesso di soggiorno "
                       "(art. 5 d.lgs. 286/1998): ricorso al TAR. Solo per il nulla osta al ricongiungimento, il permesso per "
                       "motivi familiari e gli altri provvedimenti sull'unità familiare l'opposizione va al giudice ordinario: "
                       "per questi un ricorso al TAR farebbe perdere tempo.",
          (("dlgs286:6", "e' ammesso ricorso al tribunale amministrativo regionale competente"),
           ("dlgs286:30", "l'interessato puo' proporre opposizione all'autorita' giudiziaria ordinaria"))),),
        togli=(("eccezioni", r"^Il TAR non è il giudice di questi provvedimenti"),),
        sintesi="Diniego, revoca o mancato rinnovo del permesso di soggiorno: ricorso al TAR. Diniego del nulla osta al "
                "ricongiungimento o del permesso per motivi familiari: opposizione al tribunale ordinario (sezione "
                "specializzata in materia di immigrazione). Decreto di espulsione del prefetto: ricorso al giudice di pace "
                "entro venti giorni dalla notificazione (quaranta dall'estero).",
        motivo="terza revisione, permesso di soggiorno"),
    "cpc_correzione_delle_sentenze_e_delle_ordinanze": Correzione(
        togli=(("orientamenti", r"solo se contro le prime non sia stato proposto appello"),),
        motivo="terza revisione, art. 287 c.p.c."),
    # ------------------------------------------------------------ completamento della wiki, lotto 1: i 12 errori aperti
    "ricorso_tar": Correzione(aggiungi=(
        A("termini", "La sospensione feriale (1°-31 agosto) non si applica al procedimento cautelare: i termini della fase "
                     "cautelare corrono anche in agosto, compreso l'appello cautelare al Consiglio di Stato (trenta giorni "
                     "dalla notificazione dell'ordinanza o sessanta dalla pubblicazione).",
          (("cpa:54", "La sospensione dei termini prevista dal comma 2 non si applica al procedimento cautelare"),
           ("cpa:62", "nel termine di trenta giorni dalla notificazione dell'ordinanza, ovvero di sessanta giorni dalla sua "
                      "pubblicazione"))),), motivo="terza revisione, sospensione feriale e fase cautelare"),
    "ricorso_700": Correzione(aggiungi=(
        A("giudice_rito", "Prima della causa la domanda cautelare si propone al giudice competente per il merito; ma se per il "
                          "merito è competente il giudice di pace (nel testo: «conciliatore»), il ricorso d'urgenza si propone "
                          "al tribunale.",
          (("cpc:669ter", "la domanda si propone al giudice competente a conoscere del merito"),
           ("cpc:669ter", "Se competente per la causa di merito e' il conciliatore, la domanda si propone al tribunale"))),),
        togli=(("documenti", r"^giudice competente per il merito$"),
               ("rimedi", r"^Prima della causa la domanda si propone al giudice competente per il merito\.$")),
        in_testa=("giudice_rito",),
        sintesi="Ricorso ex art. 700 c.p.c. al giudice competente per il merito; se per il merito è competente il giudice di "
                "pace, al tribunale.", motivo="terza revisione, art. 669-ter, secondo comma"),
    "garanzia_conformita": Correzione(aggiungi=(
        A("termini", "Beni usati: le parti possono ridurre la durata della responsabilità del venditore (due anni) e il "
                     "termine di prescrizione (ventisei mesi) fino a un periodo non inferiore a un anno; va letto il contratto, "
                     "perché nelle vendite di usato la clausola è frequente.",
          (("dlgs206:133", "Nel caso di beni usati le parti possono limitare la durata della responsabilita'"),
           ("dlgs206:133", "ad un periodo di tempo non inferiore ad un anno"))),
        A("termini", "Se il difetto è rimediato con la riparazione, il periodo di responsabilità è esteso una volta di dodici "
                     "mesi: vale per i contratti conclusi dal 31 luglio 2026.",
          (("dlgs206:133", "il periodo di responsabilita' e' esteso una volta di dodici mesi"),
           ("dlgs206:133", "si applica ai contratti conclusi a decorrere dal 31 luglio 2026"))),),
        # Quarta revisione: fra i dati da raccogliere non va l'affermazione sui termini (è nelle voci dei termini).
        togli=(("documenti", r"da essa decorrono i due anni e i ventisei mesi"),),
        motivo="terza revisione, beni usati"),
    "pignoramento_immobiliare": Correzione(aggiungi=(
        A("termini", "Estratto del catasto e certificati delle iscrizioni e trascrizioni dei venti anni anteriori (o certificato "
                     "notarile) vanno depositati entro il termine dell'art. 497 (quarantacinque giorni); il termine si proroga "
                     "una sola volta, per giusti motivi, per non più di altri quarantacinque giorni. Se la documentazione "
                     "manca, il giudice dichiara anche d'ufficio l'inefficacia del pignoramento per quell'immobile.",
          (("cpc:567", "entro il termine previsto dall'articolo 497"),
           ("cpc:567", "può essere prorogato una sola volta"),
           ("cpc:567", "dichiara l'inefficacia del pignoramento relativamente all'immobile per il quale non è stata depositata "
                       "la prescritta documentazione"))),),
        togli=(("orientamenti", r"antinomia esistente nell.art\. 567"),), motivo="terza revisione, art. 567 c.p.c."),
    "cc_tirocinio": Correzione(aggiungi=(_APPRENDISTI,),
                               togli=(("orientamenti", r"La formulazione dell.art\. 10 della legge n\. 604"),),
                               motivo="terza revisione, apprendisti"),
    "cc_affitto_di_fondi_rustici": Correzione(aggiungi=(
        A("termini", "Legge speciale sui contratti agrari (l. 203/1982): l'affitto di fondo rustico ha la durata minima di "
                     "quindici anni, sia a coltivatore diretto sia a conduttore non coltivatore diretto; senza disdetta si "
                     "rinnova tacitamente. La disdetta va comunicata almeno un anno prima della scadenza, con lettera "
                     "raccomandata con avviso di ricevimento. Il preavviso di sei mesi del codice civile non basta.",
          (("l203:1", "hanno la durata minima di quindici anni"), ("l203:22", "e' di quindici anni"),
           ("l203:4", "La disdetta deve essere comunicata almeno un anno prima della scadenza del contratto, mediante lettera "
                      "raccomandata con avviso di ricevimento"))),
        A("eccezioni", "Patti diversi dalla legge sui contratti agrari sono validi solo se stipulati con l'assistenza delle "
                       "organizzazioni professionali agricole, o come transazioni davanti al giudice.",
          (("l203:45", "con l'assistenza delle rispettive organizzazioni professionali agricole"),)),
        A("giudice_rito", "Controversie sui contratti agrari: sezioni specializzate agrarie, rito del lavoro. Prima della causa "
                          "va data comunicazione, con raccomandata con avviso di ricevimento, all'altra parte e all'ispettorato "
                          "provinciale dell'agricoltura, per il tentativo di conciliazione.",
          (("dlgs150:11", "sono regolate dal rito del lavoro"), ("dlgs150:11", "Sono competenti le sezioni specializzate agrarie"),
           ("dlgs150:11", "è tenuto a darne preventiva comunicazione")))),
        in_testa=("termini",), motivo="terza revisione, l. 203/1982"),
    "cc_locazione_disposizioni_generali": Correzione(aggiungi=(
        A("presupposti", "Durata delle locazioni di immobili urbani: valgono le leggi speciali, non l'anno dell'art. 1574 c.c. "
                         "Abitazioni: non meno di quattro anni, rinnovati per altri quattro (l. 431/1998). Uso diverso: non meno "
                         "di sei anni, nove per alberghi e teatri; se la durata pattuita è inferiore o manca, vale quella di "
                         "legge (art. 27 l. 392/1978). L'art. 1574 c.c. resta per le locazioni fuori dalle leggi speciali.",
          (("l431:2", "di durata non inferiore a quattro anni"), ("l392:27", "non puo' essere inferiore a sei anni"),
           ("l392:27", "la locazione si intende pattuita per la durata rispettivamente prevista nei commi precedenti"))),
        A("presupposti", "Abitazioni a canone concordato: in alternativa al quattro più quattro, le parti possono stipulare sulla "
                         "base degli accordi locali fra le organizzazioni della proprietà e dei conduttori; la durata non può "
                         "essere inferiore a tre anni (salvi i contratti transitori dell'art. 5) e, alla prima scadenza, senza "
                         "accordo sul rinnovo il contratto è prorogato di diritto per due anni.",
          (("l431:2", "In alternativa a quanto previsto dal comma 1, le parti possono stipulare contratti di locazione"),
           ("l431:2", "I contratti di locazione stipulati ai sensi del comma 3 non possono avere durata inferiore ai tre anni, "
                      "ad eccezione di quelli di cui all'articolo 5"),
           ("l431:2", "il contratto è prorogato di diritto per due anni"))),),
        in_testa=("presupposti",), motivo="terza revisione, durata delle locazioni urbane"),
    "cpc_controversie_in_materia_di_previdenza_e_di_assistenza_obbligatorie": Correzione(aggiungi=(
        _INVALIDITA_CIVILE,
        A("termini", "Prestazioni dell'INPS: l'azione giudiziaria si propone, a pena di decadenza, entro tre anni per i "
                     "trattamenti pensionistici e entro un anno per le prestazioni temporanee, dalla comunicazione della "
                     "decisione sul ricorso amministrativo o dalla scadenza dei termini del procedimento.",
          (("dpr639:47", "a pena di decadenza, entro il termine di tre anni"), ("dpr639:47", "entro il termine di un anno")))),
        in_testa=("termini",), motivo="terza revisione, decadenze previdenziali"),
    "cpp_provvedimenti_sulla_giurisdizione_e_sulla_competenza": Correzione(aggiungi=(
        A("termini", "L'incompetenza per territorio e quella per connessione vanno eccepite, a pena di decadenza, prima della "
                     "conclusione dell'udienza preliminare o, se manca, entro il termine dell'art. 491, comma 1. Nei "
                     "procedimenti a citazione diretta la sede è l'udienza predibattimentale: le questioni non proposte subito "
                     "dopo il primo accertamento della costituzione delle parti sono precluse e non si possono riproporre in "
                     "dibattimento.",
          (("cpp:21", "prima della conclusione dell'udienza preliminare o, se questa manchi, entro il termine previsto "
                      "dall'articolo 491 comma 1"),
           ("cpp:554bis", "sono precluse se non proposte subito dopo compiuto, per la prima volta, l'accertamento della "
                          "costituzione delle parti"),
           ("cpp:554bis", "Esse non possono essere riproposte nell'udienza dibattimentale"))),),
        togli=(("termini", r"dall'articolo 491 comma\.$"),), in_testa=("termini",),
        motivo="terza revisione, udienza predibattimentale"),
    "mediazione": Correzione(aggiungi=(
        A("presupposti", "Nelle materie dell'art. 5, comma 1, d.lgs. 28/2010 (condominio, diritti reali, divisione, successioni "
                         "ereditarie, patti di famiglia, locazione, comodato, affitto di aziende, risarcimento del danno da "
                         "responsabilità medica e sanitaria e da diffamazione, contratti assicurativi, bancari e finanziari, "
                         "associazione in partecipazione, consorzio, franchising, opera, rete, somministrazione, società di "
                         "persone e subfornitura) chi agisce deve prima esperire la mediazione, che è condizione di "
                         "procedibilità della domanda. Fuori da queste materie non lo è.",
          (("dlgs28:5", "e' tenuto preliminarmente a esperire il procedimento di mediazione"),
           ("dlgs28:5", "l'esperimento del procedimento di mediazione e' condizione di procedibilita' della domanda"))),),
        togli=(("rimedi", r"^Mediazione: la domanda non rientra fra le materie"),), in_testa=("presupposti",),
        motivo="terza revisione, regola eseguita senza i fatti"),
    "ordinanza_ingiunzione": Correzione(aggiungi=(
        A("giudice_rito", "Va al tribunale quando la violazione riguarda tutela del lavoro, igiene e prevenzione degli "
                          "infortuni, previdenza e assistenza obbligatoria, ambiente, igiene degli alimenti e delle bevande, "
                          "materia valutaria e antiriciclaggio; quando è prevista una sanzione pecuniaria superiore nel massimo "
                          "a 15.493 euro, o quando, per una sanzione proporzionale senza limite massimo, è stata applicata una "
                          "sanzione superiore a 15.493 euro; quando è stata applicata una sanzione diversa da quella pecuniaria, "
                          "sola o congiunta. "
                          "Eccezione: per le violazioni del codice della strada, della legge sugli assegni (r.d. 1736/1933) e "
                          "della l. 386/1990 resta il giudice di pace anche se è applicata una sanzione accessoria.",
          (("dlgs150:6", "L'opposizione si propone davanti al tribunale quando la sanzione e' stata applicata per una violazione "
                         "concernente disposizioni in materia"),
           ("dlgs150:6", "se per la violazione e' prevista una sanzione pecuniaria superiore nel massimo a 15.493 euro"),
           ("dlgs150:6", "sanzione pecuniaria proporzionale senza previsione di un limite massimo, e' stata applicata una "
                         "sanzione superiore a 15.493 euro"),
           ("dlgs150:6", "fatta eccezione per le violazioni previste dal regio decreto 21 dicembre 1933, n. 1736, dalla legge "
                         "15 dicembre 1990, n. 386 e dal decreto legislativo 30 aprile 1992, n. 285"))),),
        togli=(("giudice_rito", r"^Va invece al tribunale per le violazioni"),),
        motivo="terza revisione, eccezione del codice della strada"),
    # ------------------------------------------------------------ completamento della wiki, lotto 2: istituti penali
    "abbreviato": Correzione(aggiungi=(
        A("giudice_rito", "Il giudizio abbreviato si chiede al giudice dell'udienza preliminare: la richiesta si propone, "
                          "oralmente o per iscritto, finché non sono formulate le conclusioni; la volontà dell'imputato è "
                          "espressa personalmente o con procuratore speciale; il giudice provvede con ordinanza.",
          (("cpp:438", "L'imputato puo' chiedere che il processo sia definito all'udienza preliminare allo stato degli atti"),
           ("cpp:438", "fino a che non siano formulate le conclusioni a norma degli articoli 421 e 422"),
           ("cpp:438", "Sulla richiesta il giudice provvede con ordinanza"))),),
        motivo="completamento, lotto penale"),
    "appello_penale": Correzione(aggiungi=(
        A("presupposti", "L'imputato può appellare le sentenze di condanna; il pubblico ministero solo quando modificano il "
                         "titolo del reato, escludono un'aggravante a effetto speciale o applicano una pena di specie diversa.",
          (("cpp:593", "l'imputato puo' appellare contro le sentenze di condanna"),)),
        A("giudice_rito", "Sull'appello contro le sentenze del tribunale decide la corte di appello; contro quelle della corte "
                          "di assise, la corte di assise di appello.",
          (("cpp:596", "Sull'appello proposto contro le sentenze pronunciate dal tribunale decide la corte di appello"),
           ("cpp:596", "decide la corte di assise di appello")))),
        in_testa=("presupposti",), motivo="completamento, lotto penale"),
    "cassazione_penale": Correzione(aggiungi=(
        A("presupposti", "Il ricorso per cassazione si propone solo per i motivi elencati dalla legge, fra cui l'inosservanza "
                         "o l'erronea applicazione della legge penale.",
          (("cpp:606", "Il ricorso per cassazione puo' essere proposto per i seguenti motivi"),
           ("cpp:606", "inosservanza o erronea applicazione della legge penale"))),),
        in_testa=("presupposti",), motivo="completamento, lotto penale"),
    "giustizia_riparativa": Correzione(aggiungi=(
        A("giudice_rito", "L'invio al Centro per la giustizia riparativa è disposto con ordinanza dal giudice che procede, "
                          "anche d'ufficio, in ogni stato e grado del procedimento; la richiesta dell'imputato o della vittima "
                          "si propone personalmente o con procuratore speciale.",
          (("cpp:129bis", "In ogni stato e grado del procedimento l'autorita' giudiziaria puo' disporre, anche d'ufficio"),
           ("cpp:129bis", "e' proposta personalmente o per mezzo di procuratore speciale"),
           ("cpp:129bis", "L'invio degli interessati e' disposto con ordinanza dal giudice che procede"))),),
        motivo="completamento, lotto penale"),
    "messa_alla_prova": Correzione(aggiungi=(
        A("termini", "La richiesta di messa alla prova si propone finché non sono formulate le conclusioni dell'udienza "
                     "preliminare, o fino alla dichiarazione di apertura del dibattimento nel giudizio direttissimo, o fino "
                     "alla conclusione dell'udienza predibattimentale nella citazione diretta; dopo il decreto di giudizio "
                     "immediato, nel termine dell'art. 458, comma 1; nel procedimento per decreto, con l'opposizione. Se la "
                     "proposta viene dal pubblico ministero in udienza, l'imputato può chiedere fino a venti giorni.",
          (("cpp:464bis", "fino a che non siano formulate le conclusioni a norma degli articoli 421 e 422"),
           ("cpp:464bis", "fino alla conclusione dell'udienza predibattimentale prevista dall'articolo 554-bis"),
           ("cpp:464bis", "la richiesta e' presentata con l'atto di opposizione"),
           ("cpp:464bis", "un termine non superiore a venti giorni"))),
        A("giudice_rito", "Sulla richiesta decide con ordinanza il giudice davanti al quale è proposta, nella stessa udienza o "
                          "in un'udienza in camera di consiglio, sentite le parti e la persona offesa; la volontà dell'imputato "
                          "è espressa personalmente o con procuratore speciale.",
          (("cpp:464quater", "decide con ordinanza nel corso della stessa udienza, sentite le parti nonche' la persona offesa"),
           ("cpp:464bis", "La volonta' dell'imputato e' espressa personalmente o per mezzo di procuratore speciale")))),
        motivo="completamento, lotto penale"),
    "opposizione_archiviazione": Correzione(aggiungi=(
        A("presupposti", "Con l'opposizione la persona offesa chiede la prosecuzione delle indagini e deve indicare, a pena di "
                         "inammissibilità, l'oggetto dell'investigazione suppletiva e i relativi elementi di prova.",
          (("cpp:410", "la persona offesa dal reato chiede la prosecuzione delle indagini preliminari indicando, a pena di "
                       "inammissibilita', l'oggetto della investigazione suppletiva e i relativi elementi di prova"),)),
        A("giudice_rito", "Decide il giudice (per le indagini preliminari): se l'opposizione è inammissibile e la notizia di "
                          "reato è infondata dispone l'archiviazione con decreto motivato; altrimenti fissa l'udienza in "
                          "camera di consiglio.",
          (("cpp:410", "il giudice dispone l'archiviazione con decreto motivato"),
           ("cpp:410", "il giudice provvede a norma dell'articolo 409 commi 2, 3, 4 e 5"),
           ("cpp:409", "fissa la data dell'udienza in camera di consiglio")))),
        in_testa=("presupposti",), motivo="completamento, lotto penale"),
    "parte_civile": Correzione(aggiungi=(
        A("presupposti", "L'azione civile per le restituzioni e il risarcimento del danno da reato si esercita nel processo "
                         "penale con la costituzione di parte civile, da parte di chi ha subìto il danno o dei suoi successori "
                         "universali, contro l'imputato e il responsabile civile.",
          (("cpp:74", "puo' essere esercitata nel processo penale dal soggetto al quale il reato ha recato danno"),
           ("cpp:76", "mediante la costituzione di parte civile"))),
        A("giudice_rito", "La dichiarazione di costituzione si deposita nella cancelleria del giudice che procede o si "
                          "presenta in udienza; produce effetti in ogni stato e grado del processo.",
          (("cpp:78", "e' depositata nella cancelleria del giudice che procede o presentata in udienza"),
           ("cpp:76", "produce i suoi effetti in ogni stato e grado del processo")))),
        in_testa=("presupposti",), motivo="completamento, lotto penale"),
    "patteggiamento": Correzione(aggiungi=(
        A("giudice_rito", "La richiesta di applicazione della pena si formula al giudice: in udienza oralmente, negli altri casi "
                          "con atto scritto; nel corso delle indagini preliminari il giudice, su richiesta congiunta o con il "
                          "consenso scritto dell'altra parte, fissa con decreto l'udienza per la decisione.",
          (("cpp:444", "L'imputato e il pubblico ministero possono chiedere al giudice l'applicazione"),
           ("cpp:446", "La richiesta e il consenso nell'udienza sono formulati oralmente; negli altri casi sono formulati con "
                       "atto scritto"),
           ("cpp:447", "fissa, con decreto, l'udienza per la decisione"))),),
        motivo="completamento, lotto penale"),
    "querela": Correzione(aggiungi=(
        A("giudice_rito", "La querela si presenta alle autorità che possono ricevere la denuncia (pubblico ministero o "
                          "ufficiale di polizia giudiziaria) o a un agente consolare all'estero; con sottoscrizione autentica "
                          "può essere recapitata da un incaricato o spedita con raccomandata. Si propone personalmente o con "
                          "procuratore speciale.",
          (("cpp:337", "alle autorita' alle quali puo' essere presentata denuncia ovvero a un agente consolare all'estero"),
           ("cpp:337", "puo' essere anche recapitata da un incaricato o spedita per posta in piego raccomandato"),
           ("cpp:336", "personalmente o a mezzo di procuratore speciale"))),),
        motivo="completamento, lotto penale"),
    "remissione_querela": Correzione(aggiungi=(
        A("giudice_rito", "La remissione e l'accettazione si fanno personalmente o con procuratore speciale, con dichiarazione "
                          "ricevuta dall'autorità che procede o da un ufficiale di polizia giudiziaria, che la trasmette subito. "
                          "Le spese del procedimento sono a carico del querelato, salvo patto diverso nell'atto di remissione.",
          (("cpp:340", "con dichiarazione ricevuta dall'autorita' procedente o da un ufficiale di polizia giudiziaria"),
           ("cpp:340", "Le spese del procedimento sono a carico del querelato"))),
        A("termini", "La remissione può intervenire solo prima della condanna, salvi i casi in cui la legge dispone "
                     "altrimenti; non può essere sottoposta a termini o a condizioni. Vale anche la remissione tacita: fatti "
                     "incompatibili con la volontà di persistere nella querela, o il querelante che senza giustificato motivo "
                     "non compare all'udienza in cui è citato come testimone.",
          (("cp:152", "La remissione puo' intervenire solo prima della condanna, salvi i casi per i quali la legge disponga "
                      "altrimenti"),
           ("cp:152", "La remissione non puo' essere sottoposta a termini o a condizioni"),
           ("cp:152", "non compare all'udienza alla quale e' stato citato in qualita' di testimone")))),
        motivo="completamento, lotto penale"),
    "differenze_retributive": Correzione(togli=_TOGLI_DECORRENZA, motivo="seconda revisione, punto 2"),
    "ricorso_414": Correzione(aggiungi=(
        A("termini", "Il ricorso e il decreto che fissa l'udienza si notificano al convenuto, a cura dell'attore, entro dieci "
                     "giorni dalla pronuncia del decreto; fra la notificazione e l'udienza di discussione devono passare "
                     "almeno trenta giorni.",
          (("cpc:415", "entro dieci giorni dalla data di pronuncia del decreto"),
           ("cpc:415", "un termine non minore di trenta giorni"))),),
        togli=_TOGLI_DECORRENZA,
        sintesi="Ricorso depositato nella cancelleria del tribunale in funzione di giudice del lavoro, per le controversie di "
                "lavoro subordinato privato; foro del luogo in cui è sorto il rapporto o si trova l'azienda o la dipendenza "
                "a cui il lavoratore è addetto.", motivo="seconda revisione, punti 2 e 10"),
    # Sinistri stradali: il giudice di pace solo fino a venticinquemila euro (art. 7 c.p.c.); l'art. 442 c.p.c. non c'entra.
    "negoziazione_sinistri": Correzione(aggiungi=_GIUDICE_SINISTRI, togli=(("giudice_rito", r"assicurazioni sociali"),),
        sintesi="Richiesta di risarcimento all'assicurazione, attesa dei termini, poi invito alla negoziazione assistita "
                "tramite avvocato; per la causa: giudice di pace fino a venticinquemila euro, tribunale oltre.",
        motivo="seconda revisione, §5"),
    "sinistro_stradale": Correzione(aggiungi=_GIUDICE_SINISTRI,
        sintesi="Richiesta di risarcimento all'assicurazione (propria, con il risarcimento diretto, o del responsabile), poi "
                "negoziazione assistita e causa: giudice di pace fino a venticinquemila euro, tribunale oltre.",
        motivo="seconda revisione, §5"),
    "cc_dichiarazione_giudiziale_della_paternita_e_della_maternita": Correzione(aggiungi=(
        A("giudice_rito", "L'azione si propone direttamente, senza giudizio di ammissibilità (l'art. 274 c.c. è stato "
                          "dichiarato illegittimo per intero), con il rito per le persone, i minorenni e le famiglie.",
          (("cc:274", "ha dichiarato l'illegittimita' costituzionale del presente articolo"),
           ("cpc:473bis", "Le disposizioni del presente titolo si applicano ai procedimenti relativi allo stato delle persone"))),),
        togli=(("*", r"ammissibilit|inchiesta"),), motivo="revisione n. 47"),
}


def correzione(istituto: str) -> Correzione | None:
    return CORREZIONI.get(istituto)


def punti(c: Correzione) -> list[tuple[str, Punto, str]]:
    return [(a.sezione, Punto(a.testo, [Rif(k, an) for k, an in a.rif]), a.etichetta) for a in c.aggiungi]


# --------------------------------------------------------------------------------------------- Corte costituzionale
# Regola generale (seconda revisione giuridica, punto 7): ogni norma usata dalla scheda che ha una dichiarazione di
# illegittimità costituzionale nelle note di Normattiva porta la regola che ne risulta, scritta come voce. La regola
# vale solo per il COMMA (o numero) colpito, mai per tutto l'articolo: «L'articolo non si applica» si scrive solo se la
# sentenza colpisce l'articolo intero. Una pronuncia su un testo poi modificato dal legislatore non è regola attuale.
PRONUNCE = Path(__file__).with_name("dati") / "pronunce_costituzionali.json"
ETICHETTA_COSTITUZIONALE = "Pronuncia della Corte costituzionale sul testo"


@lru_cache(maxsize=1)
def _pronunce() -> dict[str, list[dict]]:
    """Dichiarazioni lette nelle note (scripts/conoscenza_pronunce_costituzionali.py)."""
    try:
        return json.loads(PRONUNCE.read_text(encoding="utf-8")).get("norme", {})
    except (OSError, ValueError):
        return {}


@lru_cache(maxsize=1)
def _testo_non_aggiornato() -> frozenset[str]:
    try:
        return frozenset(json.loads(PRONUNCE.read_text(encoding="utf-8")).get("testo_non_aggiornato", []))
    except (OSError, ValueError):
        return frozenset()


CONSOLIDATE = Path(__file__).resolve().parents[1] / "harness" / "dati" / "norme_consolidate.json"


@lru_cache(maxsize=1)
def norme_consolidate() -> dict[str, dict]:
    """Esito del consolidamento degli articoli stampati senza le ultime modifiche (scripts/lex_harness_norme_consolidate.py)."""
    try:
        return json.loads(CONSOLIDATE.read_text(encoding="utf-8")).get("norme", {})
    except (OSError, ValueError):
        return {}


def testo_non_aggiornato(chiave: str) -> bool:
    """La biblioteca avvisa che «le note riportano modifiche che potrebbero non risultare nel testo» dell'articolo e il
    registro di Lex non è stato ancora consolidato (o la modifica è dubbia): le sue frasi non si copiano nelle schede.
    Un articolo «consolidata» o «gia_vigente» ha nel registro le parole vigenti e si usa normalmente."""
    return chiave in _testo_non_aggiornato() and norme_consolidate().get(chiave, {}).get("stato") not in ("consolidata", "gia_vigente")


def pronunce(chiave: str) -> list[dict]:
    """Le dichiarazioni di illegittimità annotate sull'articolo, comprese quelle su un testo poi modificato. Se una
    sentenza ha colpito l'articolo intero, le dichiarazioni parziali sullo stesso articolo non contano più."""
    tutte = list(_pronunce().get(chiave, []))
    intere = [x for x in tutte if x["intero"] and not x["storica"]]
    return intere or tutte


def pronunce_costituzionali(chiave: str) -> tuple[tuple[str, str, bool], ...]:
    """(estremi, dispositivo letterale, illegittimo per intero) delle sole pronunce che valgono per il testo di oggi."""
    return tuple((x["estremi"], x["dispositivo"], bool(x["intero"])) for x in pronunce(chiave) if not x["storica"])


# Articoli di cui ogni comma è stato dichiarato illegittimo, ma da più sentenze o da una sentenza che li elenca uno per
# uno: nessuna nota li dice «interi», eppure dell'articolo non resta nulla (dispositivi letti nelle note di Normattiva).
ILLEGITTIMI_PER_SOMMA: dict[str, str] = {
    # Adulterio: primo e secondo comma (n. 126/1968), terzo e quarto comma (n. 147/1969); l'articolo ha quattro commi.
    "cp:559": "Corte cost. n. 126/1968 e n. 147/1969",
    # Concubinato: commi primo, secondo e terzo (n. 147/1969); l'articolo ha tre commi.
    "cp:560": "Corte cost. n. 147/1969",
}


# Articoli di cui non resta una frase applicabile, anche se nessuna sentenza li ha colpiti per intero: le loro frasi non si
# copiano nelle schede (la pronuncia resta annotata).
SENZA_FRASI_APPLICABILI: dict[str, str] = {
    # Primo comma illegittimo nella parte sulla perdita dell'autorità maritale (Corte cost. n. 147/1969); il secondo comma
    # riguarda solo la condanna per adulterio o concubinato, i cui artt. 559 e 560 sono stati dichiarati illegittimi.
    "cp:562": "Corte cost. n. 126/1968 e n. 147/1969",
}


def illegittimo_per_intero(chiave: str) -> str:
    return next((e for e, _d, intero in pronunce_costituzionali(chiave) if intero), "") or ILLEGITTIMI_PER_SOMMA.get(chiave, "")


_ORDINALE = {"1": "primo", "2": "secondo", "3": "terzo", "4": "quarto", "5": "quinto", "6": "sesto", "7": "settimo",
             "8": "ottavo", "9": "nono", "10": "decimo", "ultimo": "ultimo"}


def parte_colpita(x: dict, numerati: bool) -> str:
    """«comma 110», «primo comma», «n. 4»: la parte dell'articolo a cui la pronuncia si riferisce («» se non indicata)."""
    parti = []
    if x.get("commi"):
        parti.append(("commi " if len(x["commi"]) > 1 else "comma ") + ", ".join(x["commi"]) if numerati else
                     " e ".join(_ORDINALE.get(c, c) for c in x["commi"]) + " comma")
    if x.get("numeri"):
        parti.append("n. " + ", ".join(x["numeri"]))
    return ", ".join(parti)


@lru_cache(maxsize=4096)
def _testo_piano(testo: str) -> tuple[str, bool]:
    """Il testo dell'articolo normalizzato e se ha i commi numerati, calcolati una volta per testo: generatore e lint
    chiedono il comma di ogni ancora sullo stesso articolo migliaia di volte (2.490.14, copertura critica oltre i 5 minuti).
    Il risultato dipende solo dal testo, quindi è identico a quello ricalcolato a ogni chiamata."""
    from lex.harness.norme import normalizza

    piano = normalizza(" ".join(testo.split()))
    return piano, bool(re.search(r"\s1\.\s+\S.*\s2\.\s+\S", piano))


def comma_dell_ancora(testo: str, ancora: str) -> str:
    """Il numero del comma («121») in cui cade l'ancora, per gli articoli a commi numerati («121. Al fine di …»);
    «» se i commi non sono numerati o l'ancora non si trova."""
    from lex.harness.norme import normalizza

    piano, numerati = _testo_piano(testo or "")
    i = piano.find(normalizza(" ".join((ancora or "").split()))) if ancora else -1
    if i < 0 or not numerati:
        return ""
    numeri = [m.group(1) for m in re.finditer(r"(?<!art\.)(?<!artt\.)(?<!n\.)(?<!articolo)(?<!comma)\s(\d{1,3}(?:-(?:bis|ter|quater|"
                                              r"quinquies|sexies|septies|octies))?)\.\s+(?=[a-z(«\"“])", piano[:i + 1])]
    return numeri[-1] if numeri else ""


def riguarda(x: dict, commi_usati: set[str]) -> bool:
    """La pronuncia tocca la parte dell'articolo che la scheda usa? Se la scheda usa commi noti e la pronuncia ne colpisce
    altri, non la riguarda (art. 1 l. 107/2015: la carta del docente è ai commi 121-124, la sentenza n. 251/2017 al 110)."""
    return not (x.get("commi") and commi_usati and not (set(x["commi"]) & commi_usati))


def voce_costituzionale(chiave: str, x: dict, fonte: dict) -> dict:
    """La voce con il dispositivo letterale intero, riferita alla sola parte colpita."""
    from lex.harness.norme import NORME, testo_norma

    t = testo_norma(chiave)
    numerati = bool(t and re.search(r"(?:^|\s)2\.\s+[A-ZÈ]", " ".join(t.testo.split())))
    cit, parte = NORME[chiave].citazione, parte_colpita(x, numerati)
    disp = x["dispositivo"].strip(" .\"“”")
    if x["intero"]:
        testo = f"{cit}: {x['estremi']} ha dichiarato l'illegittimità costituzionale dell'intero articolo. L'articolo non si applica."
    elif chiave in ILLEGITTIMI_PER_SOMMA:
        testo = (f"{cit}{', ' + parte if parte else ''}: {x['estremi']} ha dichiarato «{disp}». Con le dichiarazioni di "
                 f"{ILLEGITTIMI_PER_SOMMA[chiave]} sono illegittimi tutti i commi: l'articolo non si applica.")
    else:
        testo = (f"{cit}{', ' + parte if parte else ''}: {x['estremi']} ha dichiarato «{disp}». La regola vale solo per la "
                 f"parte indicata dalla sentenza; il resto dell'articolo resta in vigore.")
    return {"testo": testo, "etichetta": ETICHETTA_COSTITUZIONALE, "fonti": [fonte],
            "verifica": f"dispositivo letto nelle note di aggiornamento di Normattiva ({x.get('origine', 'testo vigente')})",
            "provenienza": "dichiarazione di illegittimità costituzionale annotata sul testo vigente"}


# Regole scritte da avvocato che sostituiscono la voce letterale: (norma, estremi della sentenza) → voci.
_RETRIBUZIONI_63 = (
    A("termini", "Retribuzioni: nel lavoro privato la prescrizione non decorre durante il rapporto di lavoro; i cinque anni "
                 "decorrono dalla cessazione del rapporto (Corte cost. n. 63/1966, che ha dichiarato illegittimi gli artt. "
                 "2948 n. 4, 2955 n. 2 e 2956 n. 1 c.c. nella parte in cui consentono che la prescrizione del diritto alla "
                 "retribuzione decorra durante il rapporto). Nel pubblico impiego contrattualizzato la prescrizione decorre "
                 "invece in costanza di rapporto, da quando ciascun credito sorge (Cass. S.U. n. 36197/2023).",
      (("cc:2948", "consentono che la prescrizione del diritto alla retribuzione decorra durante il rapporto di lavoro"),)),
)
_ACCESSORI_PREVIDENZA = (
    A("rimedi", "Accessori sui crediti previdenziali e assistenziali: il giudice riconosce gli interessi legali e il maggior "
                "danno da svalutazione (Corte cost. n. 156/1991 per la previdenza e n. 196/1993 per l'assistenza, sull'art. "
                "442 c.p.c.), ma i due importi non si cumulano: l'importo dovuto a titolo di interesse è portato in detrazione "
                "dalle somme spettanti per il maggior danno (art. 16, comma 6, l. 412/1991). Spetta quindi la maggior somma "
                "fra interessi e rivalutazione.",
      (("l412:16", "L'importo dovuto a titolo di interesse e' portato in detrazione dalle somme eventualmente spettanti a "
                   "ristoro del maggior danno subito dal titolare della prestazione"),
       ("cpc:442", "controversie derivanti dall'applicazione delle norme riguardanti le assicurazioni sociali"))),
)
_ART6_180 = ("l604:6", "entro il successivo termine di centottanta giorni")
REGOLE_COSTITUZIONALI: dict[tuple[str, str], tuple[Aggiunta, ...]] = {
    # Art. 6 l. 604/1966 (termini dell'impugnazione del licenziamento), dispositivi letti nelle note di Normattiva.
    ("l604:6", "Corte cost. n. 212/2020"): (
        A("termini", "L'impugnazione stragiudiziale del licenziamento resta efficace anche se, entro i centottanta giorni, il "
                     "lavoratore deposita un ricorso cautelare anteriore alla causa (artt. 669-bis, 669-ter e 700 c.p.c.): "
                     "vale come il deposito del ricorso di merito o la richiesta di conciliazione o arbitrato (Corte cost. "
                     "n. 212/2020, sull'art. 6, secondo comma, l. 604/1966).", (_ART6_180,)),
        A("termini", "Se la conciliazione o l'arbitrato richiesti sono rifiutati, o non si raggiunge l'accordo necessario per "
                     "espletarli, il ricorso al giudice va depositato a pena di decadenza entro sessanta giorni dal rifiuto o "
                     "dal mancato accordo.", (("l604:6", "entro sessanta giorni dal rifiuto o dal mancato accordo"),)),
    ),
    # Prescrizione delle retribuzioni: Corte cost. n. 63/1966 sugli artt. 2948 n. 4, 2955 n. 2 e 2956 n. 1 c.c.
    **{(k, "Corte cost. n. 63/1966"): _RETRIBUZIONI_63 for k in ("cc:2948", "cc:2955", "cc:2956")},
    # Art. 442 c.p.c.: interessi e maggior danno sui crediti previdenziali e assistenziali, letti con l'art. 16, comma 6,
    # l. 412/1991 (terza revisione, §2.5): oggi non c'è cumulo.
    **{("cpc:442", e): _ACCESSORI_PREVIDENZA for e in ("Corte cost. n. 156/1991", "Corte cost. n. 196/1993")},
    # Art. 287 c.p.c.: il limite «contro le quali non sia stato proposto appello» è caduto (terza revisione, §5).
    ("cpc:287", "Corte cost. n. 335/2004"): (
        A("presupposti", "Le sentenze, anche se appellate, e le ordinanze non revocabili possono essere corrette, su ricorso di "
                         "parte, dallo stesso giudice che le ha pronunciate, per omissioni o per errori materiali o di calcolo: "
                         "il limite «contro le quali non sia stato proposto appello» è stato dichiarato illegittimo (Corte cost. "
                         "n. 335/2004).",
          (("cpc:287", "possono essere corrette, su ricorso di parte, dallo stesso giudice che le ha pronunciate"),)),
    ),
    # Art. 10 l. 604/1966: la legge sui licenziamenti vale anche per gli apprendisti.
    **{("l604:10", e): (_APPRENDISTI,) for e in ("Corte cost. n. 14/1970", "Corte cost. n. 169/1973")},
    ("l604:6", "Corte cost. n. 111/2025"): (
        A("termini", "Se quando riceve la comunicazione del licenziamento, o durante i sessanta giorni per impugnarlo, il "
                     "lavoratore è incapace di intendere o di volere, la previa impugnazione stragiudiziale non è richiesta: il "
                     "licenziamento si impugna entro il termine complessivo di decadenza di duecentoquaranta giorni dalla "
                     "ricezione della comunicazione, con il deposito del ricorso, anche cautelare, o con la richiesta di "
                     "conciliazione o arbitrato (Corte cost. n. 111/2025, sull'art. 6, primo comma, l. 604/1966).",
          (("l604:6", "entro sessanta giorni dalla ricezione della sua comunicazione in forma scritta"), _ART6_180)),
    ),
}


# Pronunce che toccano una sola materia: fuori da quelle materie la scheda usa l'articolo per altro (l'art. 2948 n. 4
# c.c. vale anche per canoni e interessi) e la regola sulle retribuzioni non la riguarda.
SOLO_MATERIE: dict[tuple[str, str], frozenset[str]] = {
    (k, "Corte cost. n. 63/1966"): frozenset({"lavoro", "pubblico impiego", "previdenza", "prescrizione e decadenza"})
    for k in ("cc:2948", "cc:2955", "cc:2956")}


def pertinente_alla_materia(chiave: str, estremi: str, materia: str) -> bool:
    materie = SOLO_MATERIE.get((chiave, estremi))
    return materie is None or materia in materie


def regola_scritta(chiave: str, estremi: str) -> tuple[Aggiunta, ...]:
    return REGOLE_COSTITUZIONALI.get((chiave, estremi), ())
