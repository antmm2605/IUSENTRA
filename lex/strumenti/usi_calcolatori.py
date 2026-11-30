"""Come l'avvocato chiede ciascuno dei calcolatori di Strumenti legali, con le sue parole.

Per ogni calcolatore: espressioni (sul testo senza accenti e in minuscolo) che descrivono la situazione per cui serve,
anche senza «calcola» né il nome dello strumento («sentenza notificata il …, entro quando appello?», «danno da
incidente con 8 punti di invalidità», «quanto paga di imposta di successione il figlio»). Il peso distingue l'uso
specifico (3) dal generico (1). ``CAMPI_DA_USO`` dà il valore di un campo di scelta quando l'uso lo rende certo
(es. impugnazione di una delibera condominiale → modello «CIV_IMPUGNAZIONE_DELIBERA_1137»).

Il test ``lex/tests/test_strumenti_usi.py`` controlla che ogni calcolatore della mappa abbia almeno un uso e che ogni
valore di ``CAMPI_DA_USO`` sia una scelta ammessa dal calcolatore.
"""
from __future__ import annotations

# Il credito del lavoratore verso il datore (retribuzioni e voci accessorie), per l'art. 429, comma 3, c.p.c.
_CREDITO_DI_LAVORO = (r".{0,400}?(?:stipend\w*|retribuzion\w*(?! annu)|differenze retributive|credit\w* retributiv\w*|"
                      r"credit\w* (?:del|della|di un|di una|dei) (?:dipendent\w*|lavorat(?:or|ric)\w*|operai\w*|impiegat\w*)|\bmensilita\b|"
                      r"straordinar\w* non (?:pagat|retribuit)\w*|(?:lavoro|ore) straordinar\w*|\bstraordinari\b|tredicesim\w*|quattordicesim\w*|ferie non godute|"
                      r"spettanze (?:di fine rapporto|retributive|del lavoratore)|(?:condannat\w*|condanna) (?:il |del |la )?(?:datore|societa datrice)|"
                      r"giudice del lavoro (?:ha|aveva) (?:condannat|liquidat|riconosciut)\w*)")
# Lo stipendio come reddito (pignoramento, mutuo, assegno, patrocinio) non è un credito di lavoro da rivalutare.
_NON_REDDITO = r"^(?!.*(?:pignor|\bmutuo\b|finanziament|mantenimento|\bassegno\b|patrocinio|usur|\bquinto\b|cessione del))"

# Un credito retributivo detto con le sue parole (differenze retributive, straordinari, TFR o mensilità non pagati):
# chi lo chiede vuole il calcolo del credito (art. 429, comma 3, c.p.c.), anche se il lavoratore è stato licenziato.
_VOCE_RETRIBUTIVA = (r"(?:differenze retributive|credit\w* di lavoro|credit\w* retributiv\w*|ferie non godute|"
                     r"(?:\btfr\b|trattamento di fine rapporto|mensilita|stipend\w*|retribuzion\w*|tredicesim\w*|quattordicesim\w*|buste paga|"
                     r"\bstraordinari\b|lavoro straordinario|ore (?:di )?straordinari\w*|straordinario)"
                     r"(?=.{0,60}(?:non (?:\w+ )?(?:pagat|corrispost|versat|liquidat|retribuit|dat)\w*|mai (?:pagat|corrispost|versat|arrivat)\w*|"
                     r"arretrat\w*|non (?:e|sono) (?:mai )?arrivat\w*|doveva(?:no)? essere pagat\w*|insolut\w*))|"
                     r"(?:non (?:\w+ )?(?:hanno|ha) (?:mai )?(?:pagat|dat|corrispost|versat)\w*|arretrat\w*).{0,40}(?:\btfr\b|mensilita|stipend\w*|"
                     r"retribuzion\w*|tredicesim\w*|quattordicesim\w*|\bstraordinari\b))")
# L'indennità per il licenziamento si chiede con le sue parole: con una voce retributiva e senza queste parole la
# domanda è un credito di lavoro, non un'indennità (art. 3 d.lgs. 23/2015, art. 18 l. 300/1970).
_NON_SOLO_CREDITO_RETRIBUTIVO = (r"^(?!(?=.*" + _VOCE_RETRIBUTIVA + r")(?!.*(?:indennita (?:di|per|per il|risarcitori\w*|sostitutiv\w*)|"
                                 r"risarciment\w*|tutele crescenti|reintegr\w*|mensilita di (?:indennita|risarcimento)|\bpreavviso\b)))")

# Compensi che non sono dell'avvocato o che hanno un loro calcolatore.
_NON_ALTRI_COMPENSI = (r"^(?!.*(?:\bctu\b|consulente tecnic|\bperit[oi]\b|amministratore|curator\w*|mediator\w*|\barbitr\w*|custode|"
                       r"\bagente\b|occasional\w*|tariffa oraria|\ba ore\b|a tempo\b|euro (?:l'|all')ora|patrocinio a spese|gratuito patrocinio|\bnotai\w*|notaril\w*|"
                       r"cassa forense|lite temeraria|forfettari\w*|flat tax|coefficiente di redditivita|\btass[ae]\b|quante tasse|"
                       r"imposta sostitutiva|\birpef\b|\bimpost[ae] (?:sui|sugli|da pagare)))")

# La domanda sul compenso dell'avvocato detta in breve: il verbo di chi chiede quanto gli spetta (o quanto si deve
# all'avvocato) e una causa, un giudizio o un valore in cifre.
_IMPORTO_IN_CIFRE = r"(?:\d{1,3}(?:\.\d{3})+|\d+ ?(?:mila|k)\b|\d+(?:,\d+)? ?(?:euro|€))"
_CAUSA_O_VALORE = (r"(?:\bcaus[ae]\b|\blite\b|\bgiudizi\w*|\bcontroversi\w*|decreto ingiuntivo|\bdecreto\b|\bmonitorio\b|\bricorso\b|"
                   r"\bappello\b|\bprecetto\b|\bvalore\b|\bpratica\b|\bvertenz\w*|" + _IMPORTO_IN_CIFRE + r")")
# Il preventivo come sostantivo (un preventivo, fammi il preventivo, preventivo per la causa), mai l'aggettivo
# («controlli preventivi», «sequestro preventivo», «autorizzazione preventiva»).
_PREVENTIVO_DEL_COMPENSO = (r"(?:(?:^|[:;,.]\s*)|\b(?:un|il|del|nel|al|col|per il|i|dei|questo|quel|mio|nostro|tuo)\s)preventiv[oi]\b"
                            r"(?! (?:controll\w*|verific\w*|esam\w*|deposit\w*|sequestr\w*|misur\w*|cautel\w*|tecnic\w*))")
# Gli atti, i depositi e i controlli del processo telematico non sono il compenso, anche con un valore in cifre.
_NON_ATTI_NE_DEPOSITI = (r"(?!.*(?:deposit\w*|\bpct\b|telematic\w*|\bbusta\b|firma digitale|firmat\w* digitalmente|\bpdf\b|"
                         r"ricevut\w* di (?:accettazione|consegna)|\bcontroll\w* (?:preventiv|formal|automatic)\w*|"
                         r"(?:sequestr|misur|autorizzazion|verific|esam)\w* preventiv\w*|in via preventiva|preventivamente))")
_VERBO_DEL_COMPENSO = (r"quanto (?:(?:ci |mi |gli |le )?(?:prendo|prendiamo|chiedo|chiediamo|incasso|incassiamo|fatturo|fatturiamo|guadagno|"
                       r"guadagniamo|mi pago|metto in parcella|mi spetta|ci spetta|devo chiedere|dovrei chiedere|posso chiedere|possiamo chiedere|"
                       r"posso fatturare|chiedo al cliente|si chiede al cliente))\b|"
                       r"quanto (?:si deve|devo|dobbiamo|deve|devono|si paga|pago|paghiamo|costa|costano|chiede|prende|prendono) (?:dare )?(?:all'|a un |al mio |al )?"
                       r"(?:avvocat\w*|legale|difensore)|"
                       r"(?:quanto|cosa) (?:posso|possiamo|devo) (?:chiedere|fatturare|mettere in parcella)|"
                       # il preventivo e il costo della difesa per il cliente (art. 13, comma 5, l. 247/2012)
                       r"" + _PREVENTIVO_DEL_COMPENSO + r"|costo della (?:difesa|causa|lite|vertenza)|cost\w* (?:della|per la) difesa|"
                       r"quanto (?:mi |gli |le |ci |vi )?(?:costa|costera|verrebbe a costare|viene a costare) (?:la|una|questa) (?:causa|lite|vertenza|difesa)|"
                       r"quanto costa (?:difendersi|difenderlo|difenderla|difenderci)|(?:mett\w*|metter\w*) in conto|"
                       r"spese da anticipare|(?:anticipo|fondo spese) (?:da chiedere|al cliente)")
# Il compenso detto con il suo nome (parcella, notula, onorario, spese di lite): vale solo con il valore in cifre.
_NOME_DEL_COMPENSO = (r"\bliquidazion\w* (?:delle |della )?(?:spese|compens\w*|onorari\w*)(?! (?:del ctu|condominial\w*|mediche|di mediazione))|"
                       r"\bnotula\b|\bparcella\b|\bonorari\w*\b|\bcompens\w*(?! (?:a tempo|orari\w*|a ore))|spese (?:legali|di lite|del giudizio|processuali)")
_VALORE_IN_CIFRE = r"(?:" + _IMPORTO_IN_CIFRE + r"|\bvalore (?:di |della causa (?:di )?)?\d)"
_COMPENSO_CHIESTO = (r"(?:" + _VERBO_DEL_COMPENSO + r").{0,120}" + _CAUSA_O_VALORE + r"|" + _CAUSA_O_VALORE + r".{0,120}(?:" + _VERBO_DEL_COMPENSO + r")|"
                     r"(?:" + _NOME_DEL_COMPENSO + r").{0,120}" + _VALORE_IN_CIFRE + r"|" + _VALORE_IN_CIFRE + r".{0,120}(?:" + _NOME_DEL_COMPENSO + r")")
# La competenza si chiede con le parole del giudice o dell'ufficio: allora non è il compenso.
_PAROLE_DELLA_COMPETENZA = (r"competen\w*|convien\w* (?:il |andare (?:dal|al|in) |(?:fare|proporre) (?:la causa )?(?:dal|al|in) )?(?:tribunale|giudice di pace)|\bcompete\b|(?:quale|che|qual e il|a quale|davanti a quale|presso quale) (?:giudice|ufficio|tribunale|autorita)|"
                            r"giudice di pace o (?:il |al |in )?tribunale|tribunale o (?:il |al |dal )?giudice di pace|"
                            r"(?:dove|davanti a chi|a chi) (?:la |lo )?(?:faccio|facciamo|propongo|proponiamo|incardino|incardiniamo|instauro|porto|mi rivolgo|ci rivolgiamo|devo andare|si va)|"
                            r"(?:va|vado|andiamo|devo andare|si va|bisogna andare|rivolger\w*) (?:dal|al|davanti al|in) (?:giudice|tribunale)|"
                            r"(?:la |lo )?(?:porto|portiamo|faccio|facciamo|propongo|incardino|posso (?:portare|fare|proporre)(?: la causa)?) (?:davanti al|dal|al|in) (?:giudice|tribunale)")
_NON_GIUDICE_COMPETENTE = r"(?!.*(?:" + _PAROLE_DELLA_COMPETENZA + r"))"
_NON_ALTRO_ISTITUTO = (r"(?!.*(?:risarc\w*|\btfr\b|fine rapporto|interess\w*|rivalut\w*|contributo unificato|\bcontribut\w*|mantenimento|"
                       r"\bassegno\b|\bimpost\w*|\bimu\b|cedolare|\bregistro\b|indennit\w*|danno|\bpunti\b|invalidit\w*|eredit\w*|legittima|"
                       r"stipend\w*|retribu\w*|\bmensilit\w*|ravvediment\w*|sanzion\w*|\bmulta\b|\bcanon\w*|affitt\w*|\bore\b|\bctu\b))")

# La parcella già emessa, inviata o pagata è un dato dello studio (conto del fascicolo), non un compenso da calcolare.
# Così il preventivo già accettato o firmato («c'è un preventivo accettato per questa causa?»).
_NON_GIA_EMESSA = (r"(?!.*\b(?:emess|inviat|registrat|pagat|incassat|saldat|fatturat|ricevut|accettat|firmat|sottoscritt|approvat)\w*)"
                   r"(?!.*(?:c'e (?:un|il) preventivo|esiste (?:un|il) preventivo|abbiamo (?:un|il|fatto il|fatto un) preventivo))")

# Le perifrasi della cedolare secca (art. 3 d.lgs. 23/2011), usate anche per riconoscere il regime di arrivo.
PERIFRASI_CEDOLARE = (r"(?:imposta|tassazione|regime|tassa)\w* (?:sostitutiv\w*|piatt\w*|forfettari\w* (?:sugli|sui|degli|dei) (?:affitt|canon))\w*"
                      r"(?=.{0,60}(?:canon\w*|affitt\w*|locazion\w*|immobil\w*|redditi fondiari|21|10 ?%))|"
                      r"(?:imposta|regime|tassazione)\w* sostitutiv\w* (?:sui|sugli|dei|degli|delle|per (?:i|gli|le)) (?:canon|affitt|locazion)\w*|"
                      r"\bflat tax (?:sugli|sui|degli|dei) (?:affitt|canon)\w*|\btassa piatta\b|"
                      r"aliquota (?:fissa|unica|secca|piatta|agevolata|sostitutiva)? ?(?:del |al )?(?:21|10) ?(?:%|per cento)(?=.{0,80}(?:canon\w*|affitt\w*|locazion\w*|concordat\w*))|"
                      r"(?:canon\w*|affitt\w*|locazion\w*).{0,80}aliquota (?:fissa|unica|secca|piatta|agevolata|sostitutiva)? ?(?:del |al )?(?:21|10) ?(?:%|per cento)|"
                      r"regime sostitutiv\w* (?:delle|sulle|per le) locazion\w*|"
                      r"(?:opzione|optare|opto|scelta) (?:per |dell')?(?:l')?(?:art\.? ?|articolo )3 (?:del )?(?:d\.? ?lgs\.?|decreto legislativo) ?(?:n\.? ?)?23(?:/| del )2011|"
                      r"(?:art\.? ?|articolo )3 (?:del )?(?:d\.? ?lgs\.?|decreto legislativo) ?(?:n\.? ?)?23(?:/| del )2011")

# Le stesse perifrasi senza il contesto (canoni, affitti): servono solo a dire quale regime è la destinazione quando la
# cedolare è già fra i candidati («canone 9.000 tassato IRPEF: conviene l'aliquota fissa del 21%?»).
PERIFRASI_CEDOLARE_NUDA = (r"(?:imposta|tassazione|regime|tassa)\w* (?:sostitutiv|piatt)\w*|\bflat tax\b|"
                           r"aliquota (?:fissa |unica |secca |piatta |agevolata |sostitutiva )?(?:del |al )?(?:21|10) ?(?:%|per cento)|"
                           r"(?:opzione |optare |opto |scelta )?(?:per |dell')?(?:l')?(?:art\.? ?|articolo )3 (?:del )?(?:d\.? ?lgs\.?|decreto legislativo) ?(?:n\.? ?)?23(?:/| del )2011")

_NON_RICERCA_DEL_SOGGETTO = (r"^(?!.*(?:di chi (?:e|sono)|\bchi e\b|a chi (?:appartiene|corrisponde)|\btrova\w*|\bcerca\w*|nello studio|"
                             r"\bpratich\w*|\bfascicol\w*|\bnostr\w*|\bclient\w*|in archivio|anagrafic\w*|controparte))")

# (identificativo del calcolatore, peso, espressione regolare)
USI: tuple[tuple[str, int, str], ...] = (
    # ---------------------------------------------------------------- termini e notifiche
    # ---------------------------------------------------------------- calcolatori del 30/11/2026
    # art. 6 L. 604/1966: impugnare il licenziamento (60 giorni), poi ricorso o conciliazione (180 giorni)
    ("impugnazione_licenziamento", 4, r"(?:impugn\w*|contestar\w*|oppor\w*|opporsi)\b.{0,40}\blicenziament\w*|"
                                      r"\blicenziament\w*.{0,100}(?:impugn\w*|entro quando|quando scade|\btermine\b|sessanta giorni|60 giorni|decadenz\w*)|"
                                      r"\b604(?:/1966|/66)?\b|(?:180|centottanta) giorni.{0,80}(?:ricorso|conciliazion\w*)"),
    ("impugnazione_licenziamento", 4, r"\blicenziat\w*\b.{0,80}\bimpugn\w*|\bimpugn\w*.{0,40}\blicenziat\w*"),
    ("impugnazione_licenziamento", 3, r"licenziat\w*.{0,80}(?:entro quando|quanto tempo ho|in tempo|termine per)"),
    # art. 26 D.Lgs. 151/2015: revoca delle dimissioni telematiche entro sette giorni
    ("revoca_dimissioni", 4, r"(?:revoc\w*|ritira\w*|ritirar\w*|ripensa\w*|annullar\w*)\b.{0,50}(?:dimission\w*|risoluzione consensuale)|"
                             r"(?:dimission\w*|risoluzione consensuale).{0,110}(?:revoc\w*|ritira\w*|ripensa\w*|sette giorni|7 giorni)"),
    ("revoca_dimissioni", 3, r"dimission\w*.{0,60}(?:entro quando|quando scade|\btermine\b|contest\w*)|(?:entro quando|contest\w*).{0,40}dimission\w*"),
    # art. 369 c.p.c.: deposito del ricorso per cassazione dall'ultima notificazione
    ("deposito_ricorso_cassazione", 4, r"deposit\w* (?:telematicamente )?(?:del |il |di un )?\bricors\w* (?:per|in) cassazione|"
                                       r"\bricors\w* (?:per|in) cassazione.{0,80}\bdeposit\w*\b(?! (?:del |il |di un )?controricors\w*)|"
                                       r"\b369 c\.?p\.?c|improcedibil\w*.{0,60}ricorso (?:per|in) cassazione"),
    # art. 370 c.p.c.: controricorso entro quaranta giorni
    ("controricorso_cassazione", 4, r"\bcontroricors\w*|\b370 c\.?p\.?c"),
    # art. 1495 c.c. e artt. 128 ss. codice del consumo
    ("garanzia_vizi_vendita", 4, r"garanzia (?:per (?:i )?vizi|legale di conformita|legale (?:sul|del) (?:bene|prodotto))|difett\w* di conformita|"
                                 r"\b1495\b|vizi (?:della cosa|occulti)|denunci\w* (?:dei |del |i |il )?(?:vizi\w*|difett\w*)|"
                                 r"\bviz(?:io|i)\b.{0,60}\bscopert\w*[^?]{0,80}\bdenunci\w*"),
    ("garanzia_vizi_vendita", 3, r"(?:vizi\w*|difett\w*|non funziona|rott\w*|guast\w*).{0,80}(?:vendit\w*|compravendit\w*|acquist\w*|comprat\w*|venditore|consegn\w*)|"
                                 r"(?:vendit\w*|acquist\w*|comprat\w*|venditore).{0,80}(?:vizi\w*|difett\w*|non funziona\w*|guast\w*|rott[oaie]\b)"),
    # art. 1591 c.c.: indennità di occupazione dopo la cessazione della locazione
    ("indennita_occupazione", 4, r"indennita (?:di |per (?:l')?)occupazion\w*|occupazione (?:senza titolo|sine titulo|abusiva) (?:dell'|di un |del )?(?:immobile|appartamento|locale)|"
                                 r"\b1591\b|ritardat\w* (?:restituzione|riconsegna|rilascio) (?:dell'|del |di un )?(?:immobile|appartamento|locale|casa)"),
    ("indennita_occupazione", 4, r"(?:conduttore|inquilino|affittuario).{0,80}(?:non (?:ha |)?(?:rilasciat|restituit|riconsegnat|lasciat|liberat)\w*|(?:resta\w*|rimast\w*|riman\w*) (?:nell'|nel |in )(?:immobile|appartamento|locale|casa)|occup\w*)"),
    # art. 2903 c.c.: azione revocatoria ordinaria; art. 2929-bis c.c.
    ("revocatoria_ordinaria", 4, r"(?:azione )?revocatori[ao]\b(?! (?:fallimentar|concorsual|della liquidazion))|\bpauliana\b|\b2903\b|2929[- ]?bis"),
    ("impugnazioni", 3, r"(?:entro quando|quando scade|termine|scadenza|fino a quando|in tempo)\b.{0,60}\b(?:appell\w*|ricorso per cassazione|ricorrere in cassazione|impugn\w*|cassazione)"),
    # «opposizione al precetto», «termine per opporsi al precetto»: il termine dell'esecuzione (artt. 615 e 617 c.p.c.).
    ("termini_processuali", 3, r"(?:opposizion\w*|oppor\w*|opporsi)\b.{0,40}\bprecetto\b|\bprecetto\b.{0,80}(?:opposizion\w*|oppor\w*)"),
    ("impugnazioni", 3, r"\b(?:appell\w*|impugn\w*|ricorso per cassazione)\b.{0,80}\b(?:sentenza|pronuncia)\b.{0,60}\b(?:notificat\w*|pubblicat\w*|depositat\w*)"),
    ("impugnazioni", 2, r"\b(?:sentenza|pronuncia)\b.{0,60}\b(?:notificat\w*|pubblicat\w*|depositat\w*)\b.{0,80}\b(?:appell\w*|cassazione|impugn\w*)"),
    ("impugnazioni", 2, r"termine (?:breve|lungo) (?:per )?(?:l'|d')?(?:appell|impugn)"),
    # Stile telegrafico: «appello termine lungo senza notifica, pubblicata il …», «sentenza … no notifica termine lungo».
    ("impugnazioni", 3, r"^(?!.*(?:\bpenal\w*|\breat\w*|imputat\w*))(?=.*\btermine (?:lungo|breve)\b)(?=.*(?:appell\w*|impugn\w*|cassazione|sentenz\w*|pronunci\w*))"),
    ("termini_processuali", 4, r"(?:impugn\w*|opporsi|opposizione).{0,30}delibera.{0,100}(?:condomin\w*|assemble\w*|1137)|(?:condomin\w*|assemble\w*|1137).{0,100}(?:impugn\w*|opporsi|opposizione).{0,30}delibera"),
    ("termini_processuali", 4, r"(?:impugn\w*|opporsi|opposizione).{0,30}delibera (?:condominiale|dell'assemblea|assembleare)|delibera (?:condominiale|assembleare).{0,60}(?:impugn|entro quando|termine)"),
    ("termini_processuali", 4, r"(?:opposizione|oppors\w*|opporre).{0,30}decreto ingiuntivo|decreto ingiuntivo.{0,60}(?:opposizione|oppors|entro quando|termine)"),
    ("termini_processuali", 3, r"memori\w* (?:integrativ\w*|171[- ]?ter|ex art\. 171[- ]?ter)|171[- ]?ter"),
    ("termini_processuali", 3, r"\bprecetto\b.{0,60}(?:efficacia|scade|perde|entro|giorni|90|novanta|fino a quando|pignorare)|(?:efficacia|scadenza) del precetto"),
    ("termini_processuali", 2, r"(?:costitu\w+|comparsa di risposta).{0,40}(?:entro quando|termine|giorni prima)|(?:entro quando|termine).{0,40}costitu"),
    ("termini_processuali", 2, r"reclamo (?:cautelare|contro (?:l'|il )?(?:ordinanza|provvedimento) cautelare)|669-?terdecies"),
    ("termini_processuali", 2, r"riassun\w+.{0,40}(?:termine|entro|giorni|mesi)|(?:termine|entro).{0,40}riassun"),
    ("termini_processuali", 2, r"(?:ricorso|impugn\w*).{0,30}\btar\b.{0,60}(?:entro|termine|giorni|scade)|(?:entro|termine).{0,40}ricorso al tar"),
    ("termini_processuali", 2, r"ricorso (?:alla|in) (?:corte di giustizia tributaria|commissione tributaria)|(?:avviso di accertamento|cartella).{0,60}(?:entro quando|termine per ricorrere|ricorr)"),
    ("termini_processuali", 2, r"(?:multa|verbale|contravvenzione).{0,60}(?:ricorso al prefetto|giudice di pace|pagamento ridotto|entro quando)"),
    ("termini_processuali", 2, r"(?:entro quando|quando scade|termine per|scadenza del termine).{0,60}(?:notifica|depositare|deposito|costituirsi|memoria|note|comparsa|costituzione|replica|conclusionale)"),
    ("termini_processuali", 3, r"note scritte|trattazione scritta|127-?ter|note di trattazione|(?:udienza|rinvio).{0,60}(?:quando scade|entro quando|termine per)"),
    ("termini_processuali", 2, r"sospensione feriale"),
    ("termini_processuali", 4, r"opposizione agli atti esecutivi|\b617 c\.?p\.?c|opposizione all'esecuzione.{0,60}(?:entro|termine|giorni)"),
    ("termini_processuali", 2, r"calcol\w* (?:il |un |i )?termin\w*|termin\w*.{0,80}(?:a partire dal|decorr\w* dal|dal giorno)"),
    ("termini_penali", 4, r"(?:415-?bis|avviso (?:di )?conclusione (?:delle )?indagini).{0,80}(?:memori|entro|termine|giorni)|(?:memori|entro|termine).{0,60}415-?bis"),
    ("termini_penali", 4, r"(?:opposizione|oppors\w*).{0,20}decreto penale|decreto penale di condanna"),
    ("termini_penali", 3, r"\briesame\b|appello cautelare|(?:impugn\w*|appell\w*).{0,40}(?:sentenza|condanna) penal"),
    ("termini_penali", 4, r"oppo\w*.{0,40}archiviazion\w*|archiviazion\w*.{0,80}(?:oppo\w*|410)|\b410 c\.?p\.?p"),
    ("termini_penali", 2, r"(?:entro quando|termine).{0,60}(?:impugnare|appellare|appello).{0,60}(?:imputat|reato|penal|condann)"),
    ("indagini_preliminari", 3, r"durata (?:massima )?delle indagini|indagini preliminari.{0,60}(?:scad|durata|proroga|termine)|(?:scad|termine).{0,40}indagini"),
    # La detenzione raccontata a voce («in carcere da agosto», «detenuto da tre mesi») e la domanda di quanto può durare.
    ("custodia_durata", 4, r"(?:in carcere|detenut\w*|ai domiciliari|agli arresti|in custodia|in cella|dentro)\b.{0,100}"
                           r"(?:quanto (?:\w+ ){0,3}(?:restare|rimanere|durare|stare|tenerl\w*)|fino a quando|durata massima|per quanto tempo|al massimo)|"
                           r"(?:quanto (?:\w+ ){0,3}(?:restare|rimanere|stare)|fino a quando (?:\w+ ){0,2}(?:restare|rimanere|stare)).{0,40}(?:in carcere|detenut\w*|ai domiciliari|in custodia|dentro)"),
    # La persona appena arrestata o fermata: la misura cautelare, la convalida.
    ("custodia_cautelare", 4, r"(?:arrestat\w*|fermat[oa]\b|fermati\b|in stato di fermo|portat\w* in carcere).{0,100}(?:cosa succede|che succede|cosa accade|e adesso|"
                              r"convalida|cosa (?:devo|dobbiamo|possiamo) fare|interrogatorio di garanzia)"),
    ("conta_giorni", 4, r"quant[oi] (?:tempo |giorni )?(?:manca|mancano)\b|quanti giorni (?:mancano|ci sono|passano|intercorrono)|"
                        r"(?:giorni|tempo) (?:tra|fra) (?:il|due date|oggi)|quanti giorni da(?:l| oggi)"),
    ("onorari_forensi", 4, r"\bcompens\w* (?:dell'avvocato|professional\w*|forens\w*|secondo i parametri|da parametri|ai parametri)|"
                           r"parametri forensi|\bd\.?\s?m\.? 55/2014|parametri (?:del )?d\.?\s?m\.? 55"),
    ("custodia_cautelare", 3, r"custodia cautelare|arresti domiciliari|misura cautelare personale"),
    ("custodia_durata", 4, r"(?:in carcere|detenut\w*|agli arresti domiciliari|in custodia(?: cautelare)?) dal \d|arrestat\w* il \d|"
                           r"durata (?:massima )?della detenzione|quanto (?:puo|deve) (?:restare|stare|rimanere) in (?:carcere|custodia|detenzione)|"
                           r"(?:fino a quando|per quanto tempo) (?:puo )?(?:restare|stare|rimanere) (?:in carcere|detenut\w*|ai domiciliari)|"
                           r"(?:durare|dura|durata)\b.{0,30}(?:al massimo|massim\w*).{0,60}custodia|custodia.{0,60}(?:durare|durata) (?:al )?massim\w*|"
                           r"durata (?:massima )?della custodia|termini (?:di fase )?della custodia|scarcerazione per decorrenza"),
    ("improcedibilita_penale", 3, r"improcedibil\w*|344-?bis"),
    ("prescrizione_penale", 3, r"prescrizion\w* (?:del reato|penale)|(?:reato|delitto|contravvenzione|truffa|furto|lesioni|diffamazione|appropriazione).{0,80}prescri|prescri\w*.{0,40}(?:reato|delitto)"),
    ("prescrizione", 3, r"(?:credito|diritto|risarcimento|fattura|debito|canoni|stipendi|pagamento|danno).{0,80}(?:si prescrive|prescritt\w*|prescrizione)|(?:si prescrive|prescritt\w*|prescrizione).{0,60}(?:credito|diritto|risarcimento|fattura|debito)"),
    ("prescrizione", 3, r"(?:danno|credito|risarciment\w*|fattura|debito|diritto).{0,80}(?:e |sia |sono )?(?:prescritt\w*|in prescrizione|caduto in prescrizione)"),
    ("prescrizione", 3, r"calcol\w* (?:la |della )?prescrizione(?! (?:del reato|penale))"),
    # «Cartella vecchia di 8 anni, è prescritta?», «la bolletta del 2019 si prescrive?»: il credito della pretesa
    # (cartella, avviso, bollo, bolletta, multa), non il reato.
    ("prescrizione", 3, r"^(?!.*(?:\breat\w*|penal\w*|imputat\w*|indagat\w*))"
                        r".*?(?:cartell\w*|avvis\w* di (?:pagamento|accertamento|addebito)|\bbollo\b|bollett\w*|\bmulta\b|\bverbal\w*|tribut\w*|\bcanon\w*)"
                        r".{0,100}(?:prescritt\w*|si prescriv\w*|in prescrizione|prescrizione)"),
    # «Le fatture del 2018 sono prescritte?», «gli straordinari non pagati del 2019 sono prescritti?»: il credito civile
    # (fatture, retribuzioni, canoni) con l'anno o la data; non il reato.
    ("prescrizione", 3, r"^(?!.*(?:\breat\w*|penal\w*|imputat\w*|indagat\w*))"
                        r".*?(?:fattur\w*|stipend\w*|retribuzion\w*|mensilita|straordinar\w*|differenze retributive|\btfr\b|bollett\w*|"
                        r"rate\b|parcell\w*|canon\w*|credit\w*).{0,80}(?:sono|e|si sono|siano|sia) (?:gia |ormai )?prescritt\w*"),
    # «si può ancora chiedere?»: un credito nel tempo è una domanda di prescrizione, non una scadenza dello studio.
    ("prescrizione", 4, r"(?:credit\w*|debit\w*|fattur\w*|risarciment\w*|diritt\w*|somm[ae]\b|import\w*|canon\w*|stipend\w*|danni\b).{0,100}"
                        r"(?:si (?:puo|possono) ancora (?:chiedere|pretendere|esigere|recuperare|agire|richiedere)|e ancora esigibil\w*|"
                        r"(?:posso|possiamo|puo|possono) ancora (?:chiedere|recuperare|agire|pretendere|esigere|richiedere|incassare))|"
                        r"(?:si puo|posso|possiamo|puo) ancora (?:chiedere|pretendere|esigere|recuperare|agire|richiedere).{0,100}"
                        r"(?:credit\w*|debit\w*|fattur\w*|risarciment\w*|somm[ae]\b|import\w*)"),
    ("prescrizione", 4, r"(?:risarciment\w*|credit\w*|\bdann[oi]\b|sinistro|incidente|tamponamento|fattur\w*|debit\w*|canon\w*).{0,100}"
                        r"(?:siamo|sono|e|sei|siete|si e) ancora in tempo|(?:siamo|sono) ancora in tempo.{0,80}(?:risarciment\w*|credit\w*|\bdann[oi]\b|fattur\w*)"),
    ("prescrizione", 1, r"\bprescrizione\b|\bprescritt\w*|si prescrive"),
    ("perfezionamento_notifica", 3, r"(?:notifica|notificazione)\b.{0,60}(?:si (?:e )?perfezion\w*|perfezionat\w*|perfezionamento)|perfezionamento della notifica|perfezion\w*.{0,30}notific"),
    # Il perfezionamento nominato è solo questo calcolo (art. 147 c.p.c., art. 3-bis l. 53/1994), anche senza «quando».
    ("perfezionamento_notifica", 4, r"perfezionament\w* (?:della |di una |delle )?notific\w*|notific\w* (?:telematic\w*|via pec|a mezzo pec|pec)\b.{0,60}perfezion\w*"),
    ("perfezionamento_notifica", 2, r"(?:compiuta giacenza|art\.? ?140|art\.? ?143|irreperibil\w*).{0,60}notific|notific.{0,60}(?:compiuta giacenza|140|143)"),
    ("conta_giorni", 3, r"quanti giorni (?:ci sono|passano|intercorrono|mancano)|giorni (?:tra|fra) (?:il|due date)|differenza (?:in giorni )?tra (?:due )?date"),
    # ---------------------------------------------------------------- interessi, rivalutazione, crediti
    ("interessi", 3, r"interess\w* (?:legal\w*|moratori\w*|di mora|commerciali|convenzional\w*)|saggio (?:legale|degli interessi)|1284|231/2002"),
    ("interessi", 2, r"\binteress\w*\b.{0,60}(?:su|sul|sulla|per)\b.{0,30}\d"),
    ("interessi", 3, r"\binteress\w*\b.{0,80}\d[\d.,]*\s*(?:euro|€)"),
    # Domande brevi e colloquiali: il verbo di calcolo sugli interessi («il cliente ha 3.000 euro di debito dal 2021,
    # quanto sono gli interessi?», «calcola gli interessi», «fammi il conto degli interessi»). Il calcolo prevale sul
    # nome del cliente o del conto.
    ("interessi", 3, r"(?:\bquant[oaie]\b|\bcalcol\w*|\bconteggi\w*|il conto (?:degli|sugli|per gli)|a quanto ammont\w*).{0,30}\binteress\w*\b"),
    ("interessi_acconti", 4, r"interess\w*.{0,120}(?:acconti|pagamenti parziali|versamenti parziali)|(?:acconti|pagamenti parziali).{0,60}interess"),
    ("rivalutazione_istat", 4, r"\blire\b.{0,60}(?:rivalut\w*|oggi|euro|attualizz)|(?:rivalut\w*|attualizz\w*).{0,60}\blire\b"),
    ("rivalutazione_istat", 3, r"rivalut\w*.{0,40}(?:istat|monetaria|foi)|(?:istat|indice foi).{0,40}rivalut|adeguamento istat (?:di|della) (?:somma|importo|credito)"),
    ("rivalutazione_istat", 2, r"(?:\bquant[oaie]\b|\bcalcol\w*|\bconto\b|\bconteggi\w*|a quanto ammont\w*).{0,40}\brivalutazion\w*.{0,60}\d|"
                               r"\d[\d.,]*\s*(?:euro|€).{0,60}\brivalut\w*"),
    # «Rivaluta 10.000 euro dal 2015», «quanto valgono oggi 5.000 euro del 2010?», «aggiornamento istat di 20.000 euro»,
    # «quanto diventano con l'istat?»: la somma da rivalutare, non il canone (adeguamento del canone) né il credito di
    # lavoro o il risarcimento (che hanno i loro calcolatori).
    ("rivalutazione_istat", 3, r"^(?!.*(?:\bcanon\w*|affitt\w*|locazion\w*|stipend\w*|retribu\w*|\btfr\b|risarc\w*|\bdanno\b|lavorat\w*|\blire\b))"
                               r".*?(?:\brivalut\w*\b.{0,40}" + _IMPORTO_IN_CIFRE + r"|" + _IMPORTO_IN_CIFRE + r".{0,60}\brivalut\w*|"
                               r"quanto (?:valgono|vale|diventano|diventa|varrebbero|varrebbe) (?:oggi|adesso|attualmente|ora)|"
                               r"(?:aggiornament\w*|adeguament\w*) istat (?:di |della |del |dell')?(?:\d|somma|importo|credito)|con (?:l'|gli indici )?istat\b)"),
    ("rivalutazione_media", 3, r"rivalut\w*.{0,30}media annua|media annua.{0,30}rivalut"),
    ("maggior_danno", 4, r"risarciment\w*.{0,80}rivalutazione e interess\w*|rivalutazione e interess\w*.{0,60}risarciment\w*"),
    ("maggior_danno", 4, r"credit\w* di valore|maggior danno|rivalutazione e interessi (?:compensativi|sul danno)|interessi compensativi"),
    ("crediti_lavoro", 5, r"credit\w* di lavoro"),
    ("crediti_lavoro", 3, r"credit\w* di lavoro|differenze retributive.{0,40}(?:rivalut|interess)|(?:stipendi|retribuzioni) non pagat\w*.{0,60}(?:rivalut|interess)|429 (?:c\.?p\.?c|comma 3)"),
    # Art. 429, comma 3, c.p.c.: sui crediti di lavoro interessi E rivalutazione si calcolano insieme, d'ufficio, dalla
    # maturazione. Chi chiede «gli interessi sugli stipendi non pagati» chiede questo calcolo, non gli interessi legali
    # semplici (che darebbero una somma più bassa). Non vale per il pignoramento dello stipendio né quando lo stipendio
    # è solo il reddito di chi paga un mutuo o un assegno.
    ("crediti_lavoro", 5, _NON_REDDITO + _CREDITO_DI_LAVORO + r".{0,140}(?:interess\w*|svalutazion\w*|\baccessori\b|dal dovuto al saldo)|"
                          + _NON_REDDITO + r".{0,400}?(?:interess\w*|svalutazion\w*|\baccessori\b).{0,140}" + _CREDITO_DI_LAVORO),
    # La sola rivalutazione: vale se il credito è detto non pagato o arretrato (la «rivalutazione» nel conteggio del TFR
    # che matura è un'altra cosa: art. 2120 c.c.).
    ("crediti_lavoro", 5, _NON_REDDITO + r"(?=.*(?:non (?:pagat|corrispost|versat|retribuit)|arretrat|\bcredit))" + _CREDITO_DI_LAVORO + r".{0,140}rivalut\w*|"
                          + _NON_REDDITO + r"(?=.*(?:non (?:pagat|corrispost|versat|retribuit)|arretrat|\bcredit)).{0,400}?rivalut\w*.{0,140}" + _CREDITO_DI_LAVORO),
    # Il TFR già maturato e non pagato è un credito di lavoro: sugli interessi decide l'art. 429; la sola «rivalutazione
    # del TFR» resta al calcolatore del TFR (art. 2120 c.c.).
    ("crediti_lavoro", 5, _NON_REDDITO + r".{0,400}?(?:\btfr\b|trattamento di fine rapporto|liquidazione).{0,140}(?:interess\w*|\baccessori\b|dal dovuto al saldo)|"
                          + _NON_REDDITO + r".{0,400}?(?:interess\w*|\baccessori\b).{0,100}(?:\btfr\b|trattamento di fine rapporto)"),
    # Il credito di lavoro non pagato di cui si chiede il valore di oggi.
    ("crediti_lavoro", 4, _NON_REDDITO + _CREDITO_DI_LAVORO + r".{0,160}(?:quanto (?:ammonta|vale|fa|e diventat\w*|sarebbe)|(?:ammonta|vale) (?:ad )?oggi|\bad oggi\b|aggiornat\w* a oggi)"),
    # La voce retributiva non pagata con una domanda di calcolo o con l'importo («straordinari non pagati per 3.400 euro:
    # quanto spetta?», «differenze retributive del dipendente licenziato, 12.000 euro dal …»). Il TFR non pagato pesa
    # come il TFR da calcolare (che vale 4) più uno: è già maturato e se ne chiede il credito.
    ("crediti_lavoro", 5, _NON_REDDITO + r"(?=.*(?:\btfr\b|trattamento di fine rapporto))(?=.*" + _VOCE_RETRIBUTIVA + r")"
                          r"(?=.*(?:\bquant[oaie]\b|\bcalcol\w*|a quanto ammont\w*|\bconteggi\w*|\bspett\w*|\bchieder\w*|\binteress\w*|\bdovut\w*|"
                          r"\d[\d.,]*\s*(?:euro|€)))"),
    ("crediti_lavoro", 4, _NON_REDDITO + r"(?=.*" + _VOCE_RETRIBUTIVA + r")"
                          r"(?!.*(?:contribut\w* unificat|\bonorari\w*|\bparcella\b|spese (?:legali|di lite)|competen\w*|valore della causa|"
                          r"\b(?:causa|giudizio|ricorso)\b.{0,40}\b(?:per|di|sulle) (?:le )?differenze))"
                          r"(?=.*(?:\bquant[oaie]\b|\bcalcol\w*|a quanto ammont\w*|\bconteggi\w*|\bspett\w*|\bchieder\w*|\bdovut\w*|\bdevo chiedere|"
                          r"\d[\d.,]*\s*(?:euro|€)))"),
    ("usura", 3, r"usur\w*|tasso soglia|soglia (?:antiusura|d'usura|di usura)"),
    ("taeg", 3, r"\btaeg\b|tasso annuo effettivo globale|costo (?:totale )?del (?:credito|finanziamento)"),
    ("piano_ammortamento", 3, r"piano di ammortamento|rata (?:del mutuo|mensile del (?:mutuo|finanziamento))|ammortamento (?:francese|alla francese)"),
    ("surroga", 3, r"\bsurroga\b|portabilita del mutuo|surrogazione del mutuo"),
    ("rendimento_bot", 3, r"rendimento (?:dei |di un |del )?bot|\bbot\b.{0,30}rendiment"),
    ("pronti_contro_termine", 3, r"pronti contro termine"),
    ("percentuali", 2, r"(?:quanto e|calcola) il \d+ ?(?:%|per ?cento) di|percentuale di \d|che percentuale"),
    # «Il conto del cliente è 5.000 euro: quanto è l'IVA?»: l'IVA su un importo, non la partita IVA né il regime.
    ("scorporo_iva", 2, r"^(?!.*(?:partita iva|forfettari|fattur\w* (?:dell'|di un )?agente|enasarco))"
                        r".*?(?:(?:\bquant[oaie]\b|\bcalcol\w*|a quanto ammont\w*|aggiung\w*|togli\w*).{0,30}\biva\b.{0,60}\d|"
                        r"\d[\d.,]*\s*(?:euro|€).{0,60}(?:\bquant[oaie]\b|\bcalcol\w*|a quanto ammont\w*).{0,20}\biva\b)"),
    ("scorporo_iva", 3, r"scorpor\w*.{0,20}iva|\biva\b.{0,30}(?:inclusa|compresa|esclusa|da aggiungere)|(?:lordo|netto) (?:di|dell') ?iva"),
    ("tabella_istat", 4, r"^(?!.*(?:\bmora\b|morator|\btass[oi]\b))(?:.*?(?:tabell\w*|elenc\w*).{0,30}(?:indic\w* )?(?:istat|foi)|.*?(?:indic\w*) (?:istat|foi).{0,30}tabell\w*)"),
    ("tabella_istat", 2, r"tabella (?:degli )?indici istat|indice istat (?:di|del) (?:mese|anno)|indici foi"),
    ("tabella_tassi", 4, r"(?:qual e|quanto era|quanto vale) il (?:tasso|saggio) (?:legale|di interesse legale)|tass\w* (?:legal\w*|bce) (?:del|nel|degli|dal) \d{4}|tabella (?:dei )?tassi|saggio degli interessi legali (?:del|nel|per il)"),
    # La tabella dei tassi di mora commerciali (d.lgs. 231/2002: tasso BCE + 8 punti, per semestre) chiesta in breve,
    # senza una somma da calcolare: la tabella dei tassi, non gli indici ISTAT né il calcolo degli interessi.
    ("tabella_tassi", 4, r"^(?!.*(?:\d{1,3}(?:\.\d{3})+|\d+ ?(?:euro|€)|\bsu (?:una |un )?(?:fattura|credito|somma|importo)|scadut\w*|\bistat\b|\bfoi\b))"
                         r".*?(?:(?:tass\w*|sagg\w*|interess\w*|tabell\w*|elenc\w*)\W+(?:\w+\W+){0,3}?(?:di )?(?:mora|morator\w*)\b"
                         r"(?=.{0,60}(?:commercial\w*|transazion\w*|231|tabell\w*|semestr\w*|\b(?:19|20)\d{2}\b|elenc\w*|storic\w*|ultimi anni|vigent\w*|bce))|"
                         r"\b(?:mora|morator\w*) commercial\w*.{0,40}(?:tabell\w*|semestr\w*|\b(?:19|20)\d{2}\b|elenc\w*)|"
                         r"tass\w* bce (?:piu|\+) ?(?:8|otto) punti|tabell\w*.{0,40}(?:mora|morator\w*))"),
    ("tabella_tassi", 2, r"tabella (?:dei )?tassi|tasso legale (?:del|nel|dell'anno|vigente)|tassi (?:legali|bce) (?:degli anni|storici)"),
    # ---------------------------------------------------------------- giustizia, compensi, spese
    ("contributo_unificato", 4, r"contributo unificato|(?<!termine \()iscri\w* (?:a|al) ruolo(?!.{0,60}\btermin)|iscrizione (?:a|al) ruolo|"
                                r"(?:marca da )?bollo.{0,30}contribut\w*|contribut\w*.{0,30}(?:marca da )?bollo|\bbollo e contributo\b"),
    # Il contributo del processo tributario (art. 13, c. 6-quater d.P.R. 115/2002), detto anche «contributo tributario».
    ("contributo_unificato", 4, r"contributo (?:unificato )?tributari\w*|contributo (?:per|del) (?:il )?(?:ricorso|processo|giudizio) tributari\w*|"
                                r"(?:ricorso|processo|giudizio|causa) tributari\w*.{0,80}\bcontribut\w*|\bcontribut\w*.{0,60}(?:impugnare|ricorrere contro) (?:una |la |l'|un )?"
                                r"(?:cartell\w*|avviso|accertament\w*|iscrizione ipotecaria|fermo)"),
    # «Quanto si paga di contributo per un ricorso al TAR?», «contributo per l'appello al Consiglio di Stato»: il
    # contributo del giudizio (art. 13 d.P.R. 115/2002), non i contributi previdenziali né il contributo al mantenimento.
    ("contributo_unificato", 4, r"\bcontribut\w*\b(?! (?:previdenzial|inps|integrativ|soggettiv|alla cassa|cassa|forens|di mantenimento|al mantenimento|"
                                r"per il mantenimento|alimentar|condominial|di bonifica|figurativ|volontar))"
                                r".{0,40}\b(?:ricorso|ricorsi|appello|giudizio|causa|\btar\b|consiglio di stato|decreto ingiuntivo|cassazione|iscrizione)\b"),
    # La sigla in stile telegrafico: «CU cassazione valore 50.000», «c.u. appello 30.000».
    ("contributo_unificato", 4, r"(?:\bcu\b|\bc\. ?u\.)(?=.{0,40}(?:cassazione|\bcass\b|appello|ricorso|causa|decreto|\bvalore\b|\d))"),
    ("contributo_unificato", 3, r"contributo unificato|\bcu\b.{0,20}(?:causa|ricorso|decreto|appello)|marca da bollo (?:per l'iscrizione|da 27)|quanto costa iscrivere a ruolo|spese di iscrizione a ruolo"),
    ("onorari_forensi", 4, r"nota (?:spese|compensi|onorari).{0,40}(?:penal\w*|difesa|processo|procedimento|giudizio|causa)|"
                           r"(?:onorari\w*|compens\w*|parcella|parametri)\b.{0,60}(?:penal\w*|mediazione|negoziazione|stragiudizial\w*|tar|tributari\w*|esecuzion\w*)|"
                           r"(?:quanto|cosa) (?:posso|devo) (?:chiedere|mettere|fatturare)\b.{0,40}(?:parcella|compens|cliente|causa|giudizio)|in parcella per"),
    ("onorari_forensi", 3, r"(?:compens\w*|parcella|onorari\w*|parametri) (?:dell'avvocato|forens\w*|professional\w*|del legale|del difensore)|parametri forensi|d\.?m\.? ?55(?:/2014)?|tariffa forense|quanto (?:posso chiedere|chiedo|mi spetta) (?:di compenso|come avvocato|per la causa)"),
    # Il compenso dell'avvocato per un giudizio o una fase, anche quando la domanda nomina il giudice e un valore
    # («compenso per una causa da 26.000 euro davanti al giudice di pace» non è la competenza per valore). Non il
    # compenso di altri (consulente, perito, amministratore, curatore, mediatore, agente) né quello a ore.
    ("onorari_forensi", 4, _NON_ALTRI_COMPENSI + r".{0,400}?(?:\bonorari\w*|\bcompens\w*|\bparametri (?:medi|minimi|massimi)\b).{0,120}"
                           r"(?:\bcaus[ae]\b|\bgiudizi\w*|decreto ingiuntivo|\bmonitorio\b|\bappello\b|\bprecetto\b|\bricorso\b|\bcassazione\b|giudice di pace|"
                           r"\btribunale\b|corte d'appello|\bfas[ei] (?:di studio|introduttiv\w*|istruttori\w*|decisional\w*|cautelar\w*)|\bscaglion\w*|"
                           r"separazion\w*|divorzi\w*|\bsfratto\b|opposizione|pignorament\w*|\bdifesa\b)|"
                           + _NON_ALTRI_COMPENSI + r".{0,400}?(?:\bcaus[ae]\b|\bgiudizi\w*|decreto ingiuntivo|\bappello\b|\bprecetto\b|\bricorso\b|\bcassazione\b|"
                           r"giudice di pace|\btribunale\b|corte d'appello).{0,120}(?:\bonorari\w*|\bcompens\w* (?:medi\w*|minim\w*|massim\w*|dell'avvocato|del difensore|del legale)|"
                           r"quanto (?:posso|devo|possiamo) chiedere (?:di compenso|al cliente))"),
    # «Quanto viene la parcella per…», «quanto costa l'avvocato per…»: si chiede l'importo da parametri, non una
    # parcella già emessa dallo studio.
    ("onorari_forensi", 4, _NON_ALTRI_COMPENSI + r"(?!.*(?:interess|\bmora\b|rivalut|scadut|insolut))"
                           r".{0,400}?(?:(?:quant\w*|calcol\w*|a quanto|importo della).{0,60}\bparcella\b|\bparcella\b.{0,100}(?:quanto (?:viene|fa|sarebbe|posso|devo)|a quanto ammont\w*)|"
                           r"quanto (?:mi |ci |gli |le )?(?:cost\w+|prende|chiede|si prende) (?:l'|un |il mio |il )?avvocat\w*)"),
    # La parcella, le spese legali o di lite di una causa di cui si dà il valore: compenso da parametri (d.m. 55/2014),
    # non la competenza per valore anche se la domanda nomina il giudice di pace o il tribunale.
    ("onorari_forensi", 4, _NON_ALTRI_COMPENSI + _NON_GIA_EMESSA + r"(?!.*(?:interess|\bmora\b|rivalut|scadut|insolut|competent\w*|\bcompete\b|competenza))"
                           r".{0,400}?(?:\bparcella\b|\bnotula\b|spese (?:legali|di lite|del giudizio|processuali)|\bonorari\w*|"
                           r"(?:quanto|cosa) (?:si paga|costa|costano|prende|chiede) (?:di |l'|un |il )?avvocat\w*|\bcompens\w* (?:dell'|del mio |di un )?avvocat\w*)"
                           r".{0,120}(?:\bcaus[ae]\b|\bgiudizi\w*|decreto ingiuntivo|\bricorso\b|\bappello\b|giudice di pace|\btribunale\b|\bvalore\b|\d[\d.,]*\s*(?:euro|€))"),
    # La domanda breve e colloquiale di chi chiede quanto spetta all'avvocato per una causa di cui dice il valore
    # («causa da 30.000, quanto prendo?», «quanto chiedo al cliente per un decreto da 5.000?», «quanto si deve
    # all'avvocato?», «liquidazione spese causa da 7.000»): compenso da parametri (d.m. 55/2014), non la competenza per
    # valore. Non quando si chiede il giudice o l'ufficio competente, né quando la somma chiesta è un altro istituto
    # (risarcimento, TFR, interessi, rivalutazione, contributo unificato, mantenimento, imposte).
    ("onorari_forensi", 4, _NON_ALTRI_COMPENSI + _NON_GIUDICE_COMPETENTE + _NON_ALTRO_ISTITUTO + _NON_ATTI_NE_DEPOSITI
                           + _NON_GIA_EMESSA
                           + r".{0,400}?(?:" + _COMPENSO_CHIESTO + r")"),
    ("compenso_a_tempo", 4, r"\b\d+ ore\b.{0,60}\d+ ?(?:euro|€) (?:l'|all'|a |per |ogni )ora|\d+ ?(?:euro|€) (?:l'|all'|a |per |ogni )ora\b.{0,60}\b\d+ ore\b"),
    ("compenso_a_tempo", 3, r"compens\w* orari\w*|\b\d+(?:,\d+)? ore\b.{0,60}(?:compens\w*|tariff\w*|fattur\w*|parcell\w*|quanto (?:chiedo|prendo|viene|fa|costa))|compenso a (?:tempo|ore)|tariffa oraria|(?:ore|ora) di (?:lavoro|attivita).{0,40}compens|a ore"),
    # «Reddito 11.500, rientra nel patrocinio?»: i limiti di reddito (art. 76 d.P.R. 115/2002), anche senza «gratuito».
    ("patrocinio_spese_stato", 3, r"rientr\w* (?:nel|nei limiti del|nel limite del) (?:gratuito )?patrocinio|"
                                  r"\bpatrocinio\b.{0,60}\breddit\w*|\breddit\w*.{0,80}\bpatrocinio\b"),
    ("patrocinio_spese_stato", 3, r"^(?!.*(?:lite temerari|responsabilita aggravata|\b96\b|abuso del processo))(?:.*?)(?:patrocinio a spese dello stato|gratuito patrocinio|ammissione al patrocinio|liquidazione (?:del difensore )?(?:a carico dello stato|in patrocinio))"),
    # La lite temeraria nominata (art. 96 c.p.c.) è il suo calcolo anche se una parte è in patrocinio a spese dello Stato.
    ("lite_temeraria", 4, r"lite temerari\w*|responsabilita aggravata|art\.? ?96 (?:(?:primo|secondo|terzo|1|2|3)\.? ?(?:comma|co\.)? ?)?c\.?p\.?c|"
                          r"\b96 (?:(?:primo|secondo|terzo|1|2|3|i|ii|iii)\.? ?(?:comma|co\.)? ?)?c\.?p\.?c\b|\b96,? (?:primo|secondo|terzo) comma|"
                          r"abuso del processo|(?:mala fede|colpa grave).{0,60}(?:\b96\b|risarc\w*|condann\w*)"),
    ("lite_temeraria", 3, r"lite temeraria|responsabilita aggravata|art\.? ?96 c\.?p\.?c|abuso del processo"),
    ("ctu", 4, r"compens\w* (?:del|al|per il) (?:ctu|consulente tecnico|perito)|liquidazione (?:del|al) (?:ctu|consulente|perito)|\bvacazion\w*"),
    ("ctu", 3, r"\bctu\b|consulen\w* tecnic\w* d'ufficio|vacazion\w*|compens\w* (?:del|al) (?:consulente|perito|ausiliario)|ausiliari del giudice"),
    ("indennita_mediazione", 3, r"indennita di mediazione|spese (?:della|di) mediazione|costo della mediazione|quanto costa (?:la )?mediazione|organismo di mediazione.{0,40}(?:costo|spese|quanto)"),
    ("procedibilita_adr", 4, r"(?:devo|serve|occorre|bisogna|obbligatori\w*).{0,40}(?:mediazione|negoziazione assistita)(?! .{0,10}(?:costo|indennita))|(?:mediazione|negoziazione).{0,40}(?:prima di|condizione di procedibilita|obbligatori)"),
    ("procedibilita_adr", 3, r"(?:mediazione|negoziazione).{0,40}(?:obbligatori\w*|condizione di procedibilita|necessari\w*|serve|devo fare)|condizione di procedibilita|(?:devo|serve|e obbligatori\w*).{0,40}(?:mediazione|negoziazione)"),
    # La competenza per valore si chiede come «quale giudice», «va al giudice di pace o in tribunale»: con la parcella, gli
    # onorari, le spese legali o di lite e senza parole di competenza la domanda è sul compenso (onorari forensi).
    # La competenza per valore solo con una domanda sul giudice («quale giudice», «giudice di pace o tribunale», «è
    # competente», «vado dal giudice di pace?», «fino a quanto»): il valore e il nome del giudice da soli sono un
    # aggancio debole (una domanda sul deposito, sul compenso o su un atto li nomina senza chiedere la competenza).
    ("competenza_valore", 3, r"^(?=.*(?:" + _PAROLE_DELLA_COMPETENZA + r"|\bo (?:in |al |il |dal )?(?:tribunale|giudice di pace)|"
                             r"(?:giudice di pace|tribunale).{0,30}fino a|limit\w* (?:di valore|di competenza|del giudice di pace)))"
                             r".*?(?:competent\w* per valore|giudice di pace.{0,60}(?:valore|fino a|euro|\d)|(?:\d|euro).{0,80}(?:giudice di pace|tribunale)|(?:competent\w*|compete).{0,60}(?:giudice di pace|tribunale).{0,40}(?:valore|euro|\d)|competenza per valore|(?:va|vado|devo andare) (?:dal|davanti al) giudice di pace o (?:in |al )?tribunale)"),
    # «Causa da 30.000, quale giudice?», «chi è competente per 12.000 euro?», «valore 6.000, dove la faccio?»: il giudice
    # o l'ufficio chiesto con il valore in cifre, anche senza nominare il giudice di pace o il tribunale (art. 7 c.p.c.).
    # Non la competenza per territorio («per il comune di …»), che ha il suo calcolatore.
    ("competenza_valore", 3, r"^(?!.*(?:comune di|\bterritor\w*|\bsede\b|\bper (?:milano|roma|napoli|torino)\b))"
                             r"(?=.*(?:" + _PAROLE_DELLA_COMPETENZA + r"|chi (?:e|sara) competente))(?=.*" + _IMPORTO_IN_CIFRE + r")"),
    ("valore_causa", 3, r"valore della (?:causa|controversia|lite)|(?:come si|come) determin\w* il valore|dichiarazione di valore"),
    ("uffici_competenti", 4, r"(?:qual e il|quale|che) (?:tribunale|giudice di pace|procura|unep|corte d'appello) (?:e )?competente (?:per|di) (?:il comune di )?[a-z']+|(?:comune|citta) di [a-z']+.{0,40}(?:tribunale|giudice di pace|procura|unep) competent"),
    ("uffici_competenti", 3, r"uffic\w* (?:giudiziari\w* )?(?:sono |e )?competent\w*.{0,30}(?:comune|per|di)|(?:tribunale|giudice di pace|procura|unep|corte d'appello) (?:competente )?(?:per|di) (?:il comune di )?[a-z']+.{0,20}\?|(?:quale|che) (?:tribunale|giudice di pace|procura|unep).{0,30}(?:competent|e competente)|competenza territoriale (?:per|di) [a-z']+"),
    ("nota_credito", 4, r"precisazione del credito|precisare il credito|nota (?:di )?precisazione"),
    ("nota_credito", 3, r"nota di precisazione del credito|precisazione del credito|nota spese.{0,30}(?:esecuzione|precetto|credito)"),
    # Quanto si pignora di un reddito: il calcolo della quota pignorabile (art. 545 c.p.c.), anche se la domanda nomina
    # l'inquilino o i canoni non pagati (non la detrazione del canone).
    ("pignoramento", 4, r"^(?!.*(?:\bparcell\w*|onorari\w*|\bcompens\w*|\bnotula\b|spese (?:legali|di lite)|contributo unificato|\bprecetto\b))"
                        r".*?(?:(?:quanto|che quota|quale quota|quota).{0,40}\bpignor\w*.{0,80}(?:stipend\w*|pension\w*|busta paga|retribu\w*|reddit\w*|guadagn\w*|netti)|"
                        r"\bpignor\w*.{0,80}(?:stipend\w*|pension\w*|busta paga|retribu\w*).{0,60}(?:quanto|quota|resta|\d)|"
                        r"(?:stipend\w*|pension\w*|busta paga|retribu\w*).{0,60}\bpignor\w*.{0,60}(?:quanto|quota|resta|\?)|quota pignorabil\w*|"
                        r"(?:pignorament\w* (?:del|di un) )?quinto (?:dello stipendio|della pensione|della busta paga|su))"),
    ("pignoramento", 3, r"pignor\w*.{0,60}(?:stipendio|pensione|busta paga|quinto|retribuzione)|(?:stipendio|pensione|busta paga).{0,60}pignor|quota pignorabile|quinto (?:dello stipendio|della pensione)"),
    ("imposta_registro", 3, r"(?:\bquant[oaie]\b|\bcalcol\w*|\bpag\w*).{0,30}\b(?:di |il |l')?registro\b.{0,40}(?:sentenza|decreto ingiuntivo|\blodo\b|verbale)|"
                            r"\bregistro\b.{0,20}(?:sul|sulla|del|della|per il|per la) (?:sentenza|decreto ingiuntivo|lodo|verbale)"),
    # «Quanto costa registrare una sentenza?»: l'imposta di registro sull'atto giudiziario (d.P.R. 131/1986).
    ("imposta_registro", 3, r"registrar\w* (?:una |la |il |un |l')?(?:sentenz\w*|decreto ingiuntivo|decreto|lodo|verbale|ordinanza)"),
    ("imposta_registro", 3, r"imposta di registro|registrazione (?:della|di una|del) (?:sentenza|decreto ingiuntivo|lodo|verbale)|tassa di registro"),
    # ---------------------------------------------------------------- danni
    ("danno_biologico", 3, r"danno biologico|punt\w* di invalidita|invalidita permanente|micropermanent\w*|(?:incidente|sinistro|caduta|infortunio).{0,80}(?:invalidita|punti|%)|tabelle (?:di milano|milanesi|ministeriali|unica nazionale)"),
    # «Quanto spetta? 20 punti, 45 anni»: i punti di invalidità con l'età, anche senza la parola «danno».
    ("danno_biologico", 3, r"^(?!.*(?:spread|percentual|\bpil\b|patente))"
                           r".*?(?:\b\d{1,2} punti\b.{0,40}\b\d{1,3} anni\b|\b\d{1,3} anni\b.{0,40}\b\d{1,2} punti\b)"),
    ("danno_parentale", 3, r"(?:perdita|morte|decesso) (?:del|della|di un|di una|dei) (?:padre|madre|figli\w*|coniuge|marito|moglie|fratell\w*|sorell\w*|nonn\w*|congiunt\w*|parent\w*)|danno (?:da perdita )?parentale|perdita del rapporto parentale"),
    ("danno_premorienza", 3, r"premorienz\w*|(?:morto|deceduto|morta|deceduta) (?:per )?(?:altra|altre) cause|deceduto prima della liquidazione"),
    ("danno_terminale", 3, r"danno (?:terminale|catastrofale|tanatologico)|(?:sopravvissut\w*|e morto dopo|deceduto dopo) \d+ giorni|lucida agonia"),
    ("consenso_informato", 3, r"consenso informato|mancata informazione (?:del paziente|medica)|lesione dell'autodeterminazione"),
    ("diffamazione", 4, r"diffamazion\w*.{0,80}(?:quanto|risarc\w*|danno|liquid\w*|importo)|(?:risarc\w*|danno|quanto).{0,60}diffamazion"),
    ("diffamazione", 3, r"diffamazion\w*.{0,60}(?:risarc|danno|quanto|liquid)|danno da diffamazion\w*|(?:articolo|post|giornale|stampa).{0,60}(?:diffamat\w*|lesivo della reputazione)"),
    ("capitalizzazione_rendita", 3, r"capitalizz\w*.{0,30}rendita|rendita vitalizia.{0,30}(?:capital|valore)|coefficient\w* di capitalizzazione|lucro cessante futuro"),
    # ---------------------------------------------------------------- lavoro e previdenza
    # «Liquidazione del …» da sola è una parola debole (del consulente, del compenso, del danno): vale solo del lavoratore.
    ("tfr", 4, r"\btfr\b|trattamento di fine rapporto|\bbuonuscita\b|(?:di|la|il|alla|a) fine (?:del )?rapporto|"
               r"(?:cosa|quanto) (?:gli|le|mi|ci) spetta.{0,40}(?:fine del rapporto|cessazione del rapporto|dimission|licenzia)|"
               r"liquidazione (?:del (?:lavorat\w*|dipendent\w*|rapporto)|di fine|maturata|che (?:gli|le) spetta)"),
    ("tfr", 3, r"\btfr\b|trattamento di fine rapporto|liquidazione (?:di fine rapporto|del lavoratore)|(?:dipendent\w*|lavorator\w*|assunt\w*|in servizio|in azienda).{0,80}\bliquidazione\b"),
    # Il TFR chiesto per conto del cliente con i verbi del ricevere («quanto prende, riceve, incassa, porta a casa di
    # liquidazione»), o la liquidazione legata alla fine del lavoro; non la liquidazione giudiziale, del danno o delle spese.
    ("tfr", 4, r"\bliquidazione\b(?! (?:giudizial|coatt|del danno|delle spese|dei compensi|dell'eredit|della societa|del patrimonio|dell'attivo))"
               r"(?=.{0,120}(?:lascia\w* il lavoro|lascia\w* l'azienda|dimess\w*|dimission\w*|licenziat\w*|pension\w*|anni di (?:lavoro|servizio)|"
               r"di lavoro|di servizio|fine (?:del )?lavoro|cessazion\w*|\d+ anni))|"
               r"(?:lascia\w* il lavoro|lascia\w* l'azienda|dimess\w*|dimission\w*|anni di (?:lavoro|servizio)|operai\w*|impiegat\w*|dipendent\w*|"
               r"lavorat(?:or|ric)\w*|magazzinier\w*|commess\w*|colf|badant\w*).{0,100}\bliquidazione\b(?! (?:giudizial|coatt|del danno|delle spese))|"
               r"quanto (?:\w+ )?(?:prend\w*|ricev\w*|incass\w*|porta a casa|gli dann\w*|le dann\w*|mi dann\w*|(?:gli |le |mi )?verr\w* (?:dat|liquidat|corrispost|pagat)\w*)"
               r" (?:di |come )?(?:liquidazione|tfr|trattamento di fine rapporto|buonuscita)"),
    ("indennita_licenziamento", 3, _NON_SOLO_CREDITO_RETRIBUTIVO + r".*?(?:licenziat\w*.{0,80}(?:senza giusta causa|senza giustificato motivo|illegittim\w*|ingiustificat\w*|\bnullo\b|annullat\w*)|"
                                   r"(?:senza giusta causa|illegittim\w*|ingiustificat\w*).{0,40}licenzia\w*)"),
    ("indennita_licenziamento", 3, _NON_SOLO_CREDITO_RETRIBUTIVO + r".*?(?:(?:quanto|spett\w*|indennita|risarciment\w*).{0,60}licenziat\w*|indennita (?:di|per il|per) licenziament\w*|(?:licenziat\w*|licenziamento).{0,80}(?:quanto|spetta|mensilita|indennita|risarc)|tutele crescenti|indennita sostitutiva del preavviso|preavviso.{0,30}mensilit)"),
    ("contributi_cassa_forense", 3, r"cassa forense|contribut\w* (?:previdenzial\w* )?(?:dell'avvocato|forens\w*|alla cassa)|contributo (?:soggettivo|integrativo)"),
    ("reversibilita", 4, r"reversibilita|pensione (?:ai superstiti|indiretta)|vedov\w*.{0,60}pension\w*|pension\w* del (?:marito|coniuge|moglie) (?:defunt\w*|decedut\w*|mort\w*)"),
    ("fattura_agente", 3, r"\benasarco\b|fattura (?:dell'|di un )?agente|provvigion\w*.{0,30}(?:fattura|enasarco)"),
    ("prestazione_occasionale", 3, r"prestazione occasionale|ricevuta (?:per )?(?:compenso )?occasionale|lavoro autonomo occasionale|ritenuta d'acconto.{0,30}occasional"),
    # ---------------------------------------------------------------- famiglia e successioni
    ("assegno_mantenimento", 4, r"(?:quanto|che importo|quale importo).{0,60}(?:mantenimento|assegno)|mantenimento.{0,60}(?:quanto|figli|coniuge|ex)|assegno (?:di mantenimento|divorzile|per i figli)"),
    ("assegno_mantenimento", 3, r"assegno.{0,60}(?:guadagn\w*|reddit\w*|stipend\w*)|(?:separat\w*|divorziat\w*|ex coniuge).{0,60}assegno|assegno (?:di mantenimento|divorzile|perequativo)|mantenimento (?:del|dei|della|per) (?:figli\w*|coniuge|moglie|marito|ex)|quanto (?:deve|devo) (?:versare|dare) (?:per|ai|al|alla) (?:figli|moglie|marito|ex)"),
    ("successione_legittima", 3, r"eredit\w*.{0,60}(?:figli|coniuge|moglie|marito|fratell|genitori)|asse ereditario.{0,80}(?:coniuge|moglie|marito|figli|fratell|genitori)|"
                                 r"(?:coniuge|moglie|marito|figli|fratell|genitori).{0,80}asse ereditario|"
                                 r"(?:moglie|marito|coniuge).{0,40}(?:figli|fratell|genitori).{0,80}(?:eredit|patrimonio|spett|quot|divid|va a chi|a chi va)|"
                                 r"(?:del defunto|del de cuius|alla morte).{0,80}(?:eredit|spett|quot|divid|a chi va)|"
                                 r"patrimonio.{0,120}(?:a chi va|chi eredita|come si divide)|"
                                 r"patrimonio.{0,80}(?:moglie|marito|coniuge|figli).{0,60}(?:eredit|spett|quot|divid)"),
    ("successione_legittima", 4, r"successione legittima|eredi legittimi|chi eredita|(?:muore|morto|morta|deceduto|deceduta) senza testamento|ab intestato"),
    # «Quanto spetta alla moglie in successione con due figli?»: la quota ereditaria, non l'imposta.
    ("successione_legittima", 3, r"^(?!.*(?:impost\w*|\btass[ae]\b|franchigi\w*|aliquot\w*|testament\w*|legittima\b|riserva))"
                                 r".*?(?:(?:quanto|che quota|cosa) (?:spetta|eredita|prende|va|tocca) (?:al|alla|ai|alle|a) (?:moglie|marito|coniuge|figli\w*|fratell\w*|"
                                 r"sorell\w*|genitori|vedov\w*|nipot\w*).{0,60}\bsuccession\w*|\bsuccession\w*.{0,60}(?:quanto|che quota) (?:spetta|eredita|prende|tocca))"),
    ("successione_legittima", 3, r"successione legittima|quote (?:ereditarie|di eredita)|senza testamento.{0,120}(?:spetta|eredi|quota|si divide|divisione)|(?:come si divide|divisione).{0,40}eredit|(?:eredi|eredita).{0,60}(?:senza testamento|ab intestato)|chi eredita|quanto (?:eredita|spetta (?:al|alla|ai) (?:coniuge|figli|fratell))"),
    # La morte raccontata con gli eredi e i beni, senza una domanda espressa: chi eredita e quanto.
    ("successione_legittima", 4, r"^(?!.*(?:risarc|\bdanno|incident|sinistro|pension|reversibil|impost|tass[ae]\b))"
                                 r"(?=.*(?:\bmort[oa]\b|decedut\w*|defunt\w*|de cuius|scompars[oa]\b|venut[oa] a mancare))"
                                 r"(?=.*(?:figli|fratell\w*|sorell\w*|coniuge|moglie|marito|nipot\w*|genitor\w*|madre|padre|vedov\w*))"
                                 r"(?=.*(?:lascia\w*|patrimonio|eredit\w*|\beuro\b|immobil\w*|\bcasa\b|\bbeni\b|conto corrente))"),
    # L'eredità descritta con i beni e gli eredi, senza la parola «morto»: chi eredita e quanto.
    ("successione_legittima", 4, r"^(?!.*(?:risarc|\bdanno|incident|sinistro|pension|reversibil|impost|tass[ae]\b|testament))"
                                 r"(?=.*(?:\beredit\w*|asse ereditario|\beredi\b|patrimonio (?:del|della) (?:defunt|de cuius)))"
                                 r"(?=.*(?:figli\w*|fratell\w*|sorell\w*|coniuge|moglie|marito|nipot\w*|genitor\w*|madre|padre))"
                                 r"(?=.*(?:\beuro\b|\d{2,}|immobil\w*|appartament\w*|\bcasa\b|conto corrente))"),
    ("quote_riserva", 4, r"legittima les\w*|les\w* (?:della |la )?legittima|testament\w*.{0,60}(?:tutto|intero patrimonio).{0,60}(?:figli|coniuge|legittima)"),
    ("quote_riserva", 4, r"quot\w* di (?:riserva|legittima)|\blegittima\b.{0,40}(?:figli|coniuge|spett|quanto)|(?:quanto|che quota).{0,60}legittima|legittimari"),
    ("quote_riserva", 3, r"quot\w* (?:di )?riserva|legittima (?:del|dei|spettante)|legittimari\w*|lesione della legittima|disponibile.{0,30}testament|azione di riduzione"),
    ("imposte_successione", 3, r"(?:tass\w*|impost\w*).{0,60}eredit\w*|eredit\w*.{0,60}(?:tass\w*|impost\w*)|impost\w* di successione|tass\w* (?:di|sulla) successione|franchigia (?:di|da) (?:un milione|1\.000\.000|100\.000)|dichiarazione di successione.{0,60}(?:impost|quanto|pagare)|impost\w* (?:ipotecari\w*|catastal\w*).{0,40}successione"),
    ("usufrutto", 3, r"usufrutto|nuda proprieta|diritto di abitazione.{0,30}valore"),
    ("grado_parentela", 4, r"che parentela|parentela (?:c'e )?(?:tra|fra)|grado di parentela|che grado (?:di parentela )?(?:e|sono)|parent\w* di (?:primo|secondo|terzo|quarto|quinto|sesto) grado|\b(?:cugin\w*|zi[oa]|nipot\w*|cognat\w*)\b.{0,40}(?:\bgrado\b|parent)"),
    # ---------------------------------------------------------------- immobili e imposte
    ("canone_locazione", 3, r"(?:aggiornament\w*|adeguament\w*|rivalutazion\w*) (?:istat )?(?:del |dell'|di un |il )?(?:canone|affitto)|canone.{0,40}(?:aggiorn\w*|adegu\w*|istat)"),
    ("cedolare_secca", 3, r"cedolare secca"),
    # La cedolare detta con una perifrasi (art. 3 d.lgs. 23/2011): imposta sostitutiva sui canoni, tassa piatta,
    # aliquota fissa del 21% o del 10%, regime sostitutivo delle locazioni, opzione dell'art. 3.
    ("cedolare_secca", 3, PERIFRASI_CEDOLARE),
    # «Quanto si paga di cedolare su 12.000 euro?»: la cedolare con un importo, non l'acconto delle imposte.
    ("cedolare_secca", 3, r"^(?!.*\bacconto\b).*?\bcedolare\b"),
    ("detrazione_canone", 3, r"^(?!.*\bpignor)(?:.*?)(?:detrazion\w*.{0,40}(?:canon\w*|affitt\w*|locazion\w*|inquilin\w*)|(?:inquilin\w*|conduttore).{0,40}(?:detrazion|detra\w*)|\bdetra\w*.{0,40}(?:inquilin\w*|conduttore|affitt\w*|canon\w*))"),
    ("imu", 3, r"\bimu\b|imposta municipale"),
    ("valore_catastale", 3, r"valore catastale|rendita catastale.{0,40}(?:valore|rivalut|moltiplic)|base imponibile catastale|prezzo valore"),
    ("categorie_catastali", 3, r"categori\w* catastal\w*|(?:cosa (?:e|significa)|che cos'e) (?:la )?(?:categoria )?a/?\d|categoria [a-f]/?\d"),
    # la tabella del catasto chiesta per gruppo è solo questo calcolatore
    ("categorie_catastali", 4, r"tabella (?:del |dal )?catast\w*|gruppo catastal\w*|(?:categori\w*|elenco) del catasto"),
    ("imposte_compravendita", 4, r"acquist\w* (?:della |di una |la )?(?:prima |seconda )?casa.{0,60}impost|prima casa.{0,60}impost|impost\w*.{0,40}(?:acquisto|compravendita|rogito)"),
    ("imposte_compravendita", 3, r"impost\w* (?:sulla|per la|di) (?:compravendita|acquisto (?:della|di una) casa|rogito)|(?:compro|acquisto|comprare) (?:casa|un immobile|un appartamento).{0,80}(?:impost|tasse|quanto pago)|agevolazion\w* prima casa"),
    ("riparto_spese", 3, r"ripart\w* (?:delle )?spese|ripartizione (?:delle )?(?:spese|utenze|bollette)|millesim\w*|spese condominiali.{0,40}(?:divid|ripart|quota)"),
    ("irpef", 3, r"tassazione ordinaria|regime (?:fiscale )?ordinario|\birpef\b|scaglioni (?:irpef|di reddito)|imposta (?:lorda|sul reddito delle persone)"),
    ("acconto_imposte", 3, r"acconto (?:irpef|imposte|cedolare|di novembre|di giugno)|secondo acconto|primo acconto"),
    ("rateazione_imposte", 3, r"rateizz\w*|rateazion\w*|rate (?:delle imposte|del saldo)|pagare a rate (?:le )?(?:imposte|tasse)"),
    ("ravvedimento_operoso", 4, r"(?:pagat\w*|versat\w*|saldat\w*) (?:\w+ )?tardi\b.{0,80}sanzion|(?:rata|rottamazione|definizione agevolata).{0,80}(?:tardi\b|in ritardo|di ritardo)|"
                                r"(?:ridurre|riduzione|ridott\w*) (?:la |della )?sanzion\w*.{0,60}(?:ritardo|tardi|tardiv)|(?:ritardo|tardi|tardiv).{0,80}(?:ridurre|riduzione|ridott\w*) (?:la |della )?sanzion"),
    ("ravvedimento_operoso", 4, r"(?:cartell\w*|\bf24\b|impost\w*|tribut\w*|\biva\b|\bimu\b|\btass[ae]\b|avviso bonario|\brata\b|rottamazione).{0,80}"
                                r"(?:in ritardo|di ritardo|tardiv\w*|regolarizz\w*|oltre la scadenza|dopo la scadenza)|"
                                r"(?:in ritardo|di ritardo|tardiv\w*|regolarizz\w*).{0,80}(?:cartell\w*|\bf24\b|impost\w*|tribut\w*|\biva\b|\bimu\b|\btass[ae]\b)"),
    ("ravvedimento_operoso", 4, r"ravvediment\w*|(?:quanto|che) sanzion\w*.{0,60}(?:ritardo|tardiv|non (?:ho )?pagat|omesso versamento)|(?:pagato|versato|pagamento) (?:in ritardo|di ritardo|tardiv\w*).{0,60}(?:f24|imposta|tributo|sanzion)|sanzion\w* ridott\w*.{0,30}(?:ritardo|tardiv)"),
    # Un tributo scaduto o una scadenza saltata, e la domanda di quanto costa rimediare ora: ravvedimento, in qualunque ordine.
    ("ravvedimento_operoso", 4, r"^(?=.*(?:cartell\w*|\bf24\b|impost\w*|tribut\w*|\biva\b|\bimu\b|\btari\b|\btass[ae]\b|bollo auto|\brata\b|"
                                r"acconto|versament\w*|dichiarazion\w*))"
                                r"(?=.*(?:scadut\w*|saltat\w*|non (?:ho |ha |abbiamo |hanno )?(?:pagat|versat)\w*|omess\w*|dimenticat\w*|mancat\w*|oltre il termine))"
                                r"(?=.*(?:in piu\b|in regola|regolarizz\w*|sanzion\w*|\badesso\b|\bora\b|\boggi\b|quanto|costa|rimediare|sistemare))"),
    # Il regime forfettario dell'avvocato o del professionista (l. 190/2014): le tasse sui compensi, non gli onorari.
    ("regime_forfettario", 4, r"\bforfettari\w*|flat tax (?:per gli |degli )?(?:autonomi|professionist\w*|partite iva)|coefficiente di redditivita"),
    ("regime_forfettario", 3, r"(?:regime )?forfettari\w*|flat tax (?:per gli )?autonomi|coefficiente di redditivita"),
    ("detrazioni_familiari", 3, r"detrazion\w* (?:per )?(?:familiari|figli|coniuge) a carico|familiari a carico"),
    ("detrazioni_reddito", 3, r"detrazion\w* (?:per |da )?(?:lavoro dipendente|pensione|redditi assimilati|tipo di reddito)"),
    # Il codice fiscale si calcola dai dati anagrafici o si decodifica (nascita, sesso, comune, validità); chi chiede di
    # chi è un codice o di trovarlo nello studio cerca un soggetto (clienti, ricerca nello studio), non un calcolo.
    ("codice_fiscale", 3, _NON_RICERCA_DEL_SOGGETTO + r".*?(?:codice fiscale.{0,40}(?:calcol|verific|controll|genera|e giusto|corretto)|(?:calcol|verific|controll).{0,20}codice fiscale)"),
    ("codice_fiscale", 4, _NON_RICERCA_DEL_SOGGETTO + r".*?(?:decodific\w*.{0,30}(?:codice fiscale|\bcf\b)|(?:codice fiscale|\bcf\b).{0,60}(?:decodific|data di nascita|"
                          r"luogo di nascita|comune di nascita|nat[oa] (?:a|il|nel)|\bsesso\b|leggere|cosa (?:significa|vuol dire)|e valido|e corretto)|"
                          r"\b[a-z]{6}\d{2}[a-z]\d{2}[a-z]\d{3}[a-z]\b.{0,60}(?:decodific|data di nascita|luogo|comune|nat[oa]|\bsesso\b|valido|corretto|significa)|"
                          r"(?:codice fiscale|\bcf\b).{0,40}\bnat[oa] a\b.{0,60}\b\d{1,2}/\d{1,2}/\d{4}\b)"),
    # ---------------------------------------------------------------- penale
    ("pena_riti_alternativi", 3, r"(?:pena|condanna).{0,60}(?:abbreviat\w*|patteggi\w*|riti alternativi|attenuant\w*|riduzione)|patteggiamento.{0,40}(?:pena|quanto)|rito abbreviato.{0,60}(?:pena|sconto|ridu\w*)|sconto di pena|(?:attenuant\w*|abbreviat\w*|patteggi\w*).{0,60}(?:pena|ridu\w*)"),
)

# Le tasse del professionista (forfettario, flat tax, IRPEF, imposta sostitutiva) non sono il suo compenso: nessun uso
# degli onorari scatta se la domanda parla delle imposte sui compensi.
_NON_FISCO = (r"^(?!.*(?:forfettari\w*|flat tax|coefficiente di redditivita|\btass[ae]\b|quante tasse|imposta sostitutiva|\birpef\b|"
              r"\bimpost[ae] (?:sui|sugli|da pagare)|\bpartita iva\b))")
USI = tuple((i, p, _NON_FISCO + r".*?(?:" + e + r")") if i == "onorari_forensi" else (i, p, e) for i, p, e in USI)

# Campo di scelta il cui valore è certo dall'uso nominato nella domanda.
CAMPI_DA_USO: tuple[tuple[str, str, str, str], ...] = (
    # (calcolatore, campo, valore, espressione)
    ("termini_processuali", "term_modello", "CIV_IMPUGNAZIONE_DELIBERA_1137", r"delibera (?:condominiale|assembleare|dell'assemblea)"),
    ("termini_processuali", "term_modello", "LAV_OPPOSIZIONE_DI",
     r"^(?=.*decreto ingiuntivo)(?=.*(?:\btfr\b|fine rapporto|retribuzion\w*|stipend\w*|"
     r"lavorator\w*|dipendent\w*|datore di lavoro|giudice del lavoro|rito del lavoro|credit\w* di lavoro|"
     r"previdenz\w*|\binps\b|\binail\b|contribut\w* previdenzial\w*))"),
    ("termini_processuali", "term_modello", "CIV_OPPOSIZIONE_DI", r"opposizione.{0,30}decreto ingiuntivo|oppor\w*.{0,30}decreto ingiuntivo|decreto ingiuntivo.{0,80}(?:opposizion\w*|oppor\w*)"),
    ("termini_processuali", "term_modello", "CIV_MEMORIA_171_TER_1", r"prima memoria.{0,30}171|171[- ]?ter.{0,30}(?:prima|n\.? ?1|comma 1)"),
    ("termini_processuali", "term_modello", "CIV_MEMORIA_171_TER_2", r"seconda memoria.{0,30}171|171[- ]?ter.{0,30}(?:seconda|n\.? ?2)"),
    ("termini_processuali", "term_modello", "CIV_MEMORIA_171_TER_3", r"terza memoria.{0,30}171|171[- ]?ter.{0,30}(?:terza|n\.? ?3)"),
    ("termini_processuali", "term_modello", "ESE_PRECETTO_EFFICACIA_90GG", r"efficacia del precetto|precetto.{0,40}(?:perde efficacia|90|novanta)"),
    ("termini_processuali", "term_modello", "ESE_PRECETTO_ADEMPIMENTO_10GG", r"precetto.{0,40}(?:10|dieci) giorni|termine (?:per )?adempiere (?:al )?precetto"),
    ("termini_processuali", "term_modello", "ESE_OPPOSIZIONE_ATTI_617", r"opposizione agli atti esecutivi|\b617\b"),
    ("termini_processuali", "term_modello", "CIV_RECLAMO_CAUTELARE_669_TERDECIES", r"reclamo cautelare|669-?terdecies"),
    ("termini_processuali", "term_modello", "AMM_RICORSO_29", r"ricorso (?:al )?tar(?!.{0,30}appalt)"),
    ("termini_processuali", "term_modello", "AMM_APPALTI_120", r"(?:appalt|gara).{0,40}(?:tar|ricorso)|(?:tar|ricorso).{0,40}(?:appalt|gara)"),
    ("termini_processuali", "term_modello", "TRIB_RICORSO_21", r"(?:ricorso|ricorrere).{0,40}(?:corte di giustizia tributaria|commissione tributaria|avviso di accertamento|cartella)"),
    ("termini_processuali", "term_modello", "IMM_RICORSO_ESPULSIONE_18", r"espulsion\w*"),
    ("termini_processuali", "term_modello", "CDS_RICORSO_PREFETTO_60GG", r"ricorso al prefetto"),
    ("termini_processuali", "term_modello", "CDS_RICORSO_GDP_30GG", r"(?:multa|verbale).{0,60}giudice di pace|ricorso al giudice di pace.{0,40}(?:multa|verbale)"),
    ("termini_processuali", "term_modello", "CIV_COSTITUZIONE_CONVENUTO_166", r"costitu\w+ (?:del )?convenut\w*|convenut\w*.{0,30}costitu"),
    ("termini_processuali", "term_modello", "CIV_RIASSUNZIONE_305", r"riassun\w*.{0,40}interruzione|interruzione.{0,40}riassun"),
    ("termini_penali", "tp_atto", "memorie_415bis", r"415-?bis|conclusione (?:delle )?indagini"),
    ("termini_penali", "tp_atto", "opposizione_decreto_penale", r"decreto penale"),
    ("termini_penali", "tp_atto", "riesame_personale", r"riesame(?!.{0,20}reale)"),
    ("termini_penali", "tp_atto", "opposizione_archiviazione", r"opposizione (?:alla richiesta di |all')archiviazione|archiviazion\w*.{0,80}oppo\w*|oppo\w*.{0,40}archiviazion"),
    ("termini_penali", "tp_atto", "impugnazione_sentenza", r"(?:impugn\w*|appell\w*).{0,40}sentenza"),
    ("impugnazioni", "imp_mezzo", "cassazione", r"cassazione"),
    ("impugnazioni", "imp_mezzo", "appello", r"\bappell\w*"),
    ("interessi", "int_tipo", "mora_commerciale", r"(?:mora|ritardat\w* pagament\w*).{0,40}(?:commercial|transazion|fornitur|imprese)|231/2002"),
    ("interessi", "int_tipo", "legali", r"interess\w* legal\w*"),
    ("perfezionamento_notifica", "not_canale", "pec", r"\bpec\b|posta elettronica certificata|notific\w* telematic\w*"),
    ("perfezionamento_notifica", "not_canale", "posta", r"(?:a mezzo|per|con) (?:il servizio )?post\w*|raccomandat\w*"),
    ("perfezionamento_notifica", "not_canale", "art140", r"\b140\b|irreperibil\w* relativ"),
    ("perfezionamento_notifica", "not_canale", "art143", r"\b143\b|irreperibil\w* assolut"),
    ("danno_biologico", "db_ambito", "circolazione", r"incidente stradale|sinistro stradale|tamponament|circolazione|rc auto|in auto|in moto"),
    ("danno_biologico", "db_ambito", "sanitaria", r"malpractice|responsabilita (?:medica|sanitaria)|errore medico|ospedal\w*|interven\w* chirurgic"),
    ("assegno_mantenimento", "man_percorso", "divorzio", r"divorzi\w*"),
    ("assegno_mantenimento", "man_percorso", "separazione", r"separazion\w*.{0,40}(?:coniuge|moglie|marito)|(?:coniuge|moglie|marito).{0,40}separazion"),
    ("assegno_mantenimento", "man_percorso", "figli", r"figli\w*"),
    ("contributo_unificato", "cu_grado", "appello", r"\bappell\w*"),
    ("contributo_unificato", "cu_grado", "cassazione", r"cassazione"),
    ("contributo_unificato", "cu_categoria", "decreto_ingiuntivo", r"decreto ingiuntivo|monitorio"),
    ("contributo_unificato", "cu_categoria", "lavoro", r"(?:causa|controversia|ricorso) di lavoro|giudice del lavoro"),
    ("contributo_unificato", "cu_categoria", "separazione_consensuale", r"separazione consensuale"),
    ("onorari_forensi", "onorari_materia", "PENALE", r"\bpenal\w*"),
    ("onorari_forensi", "onorari_materia", "MEDIAZIONE", r"mediazion\w*"),
    ("onorari_forensi", "onorari_materia", "NEGOZIAZIONE_ASSISTITA", r"negoziazion\w* assistit\w*"),
    ("onorari_forensi", "onorari_materia", "STRAGIUD", r"stragiudizial\w*"),
    # Pubblico impiego: niente cumulo di interessi e rivalutazione (art. 22, comma 36, l. 724/1994; Corte cost. 459/2000
    # lo ha tolto solo per il lavoro privato).
    ("crediti_lavoro", "lav_regime", "pubblico", r"pubblico impiego|dipendent\w* pubblic\w*|impiegat\w* (?:pubblic\w*|comunal\w*|statal\w*)|"
                                                 r"dipendent\w* (?:comunal\w*|statal\w*|del comune|del ministero|dell'asl|della regione|dell'ente)|pubblica amministrazione|"
                                                 r"(?:insegnant\w*|docent\w*|infermier\w*|funzionari\w*) (?:statal\w*|pubblic\w*|di ruolo|comunal\w*|dell'asl)"),
    ("onorari_forensi", "onorari_grado", "GIUDICE_DI_PACE", r"giudice di pace"),
    ("onorari_forensi", "onorari_grado", "CORTE_APPELLO", r"\bappello\b(?!.{0,20}penal)"),
    ("onorari_forensi", "onorari_materia", "LAVORO", r"(?:causa|controversia) di lavoro|giudice del lavoro"),
    ("pignoramento", "pig_tipo_reddito", "pensione", r"pension\w*"),
    ("pignoramento", "pig_tipo_reddito", "stipendio", r"stipend\w*|busta paga|retribuzion\w*"),
    ("pignoramento", "pig_tipo_credito", "alimentare", r"aliment\w*|mantenimento"),
    ("pignoramento", "pig_tipo_credito", "esattoriale", r"esattorial\w*|agenzia (?:delle )?entrate riscossione|cartell\w*|fisco"),
    ("indennita_licenziamento", "lic_regime", "piccola_impresa", r"(?:meno di|sotto i|fino a) (?:15|quindici) dipendenti|piccola impresa"),
    ("indennita_licenziamento", "lic_regime", "preavviso", r"indennita (?:sostitutiva )?(?:del|di) preavviso"),
    ("imposta_registro", "reg_tipo_atto", "decreto_ingiuntivo", r"decreto ingiuntivo"),
    ("imposta_registro", "reg_tipo_atto", "verbale_conciliazione", r"verbale di conciliazione|conciliazione"),
    ("imposta_registro", "reg_tipo_atto", "sentenza_separazione", r"sentenza di separazione"),
    ("imposta_registro", "reg_tipo_atto", "lodo_arbitrale", r"\blodo\b"),
    ("competenza_valore", "comp_materia", "opposizione_decreto_ingiuntivo",
     r"oppo\w*.{0,60}(?:decreto ingiuntivo|ingiunzione|\b650\b)|decreto ingiuntivo.{0,80}oppo\w*|opposizione tardiva"),
    ("competenza_valore", "comp_materia", "lavoro_previdenza",
     r"\btfr\b|fine rapporto|retribu\w*|stipend\w*|straordinar\w*|lavorator\w*|dipendent\w*|datore di lavoro|"
     r"credit\w* di lavoro|rapporto di lavoro|licenziament\w*|previdenz\w*|\binps\b|\binail\b"),
    ("competenza_valore", "comp_materia", "danno_circolazione", r"incidente|sinistro|circolazione|veicol\w*|auto\b"),
    ("competenza_valore", "comp_materia", "beni_mobili", r"beni mobili|merce|fornitur|vendita di|prestito|fattur\w*"),
)


__all__ = ["CAMPI_DA_USO", "USI"]


# ------------------------------------------------------------------------------------------------ segnali forti
# Il nome proprio di ciascun calcolo: con il nome (o con un uso di peso 4, che nomina un oggetto giuridico con un solo
# calcolatore possibile) la regola decide da sola; con i soli usi deboli propone 2 o 3 calcolatori fra cui scegliere.
# Fra nomi sovrapposti vale il più lungo («acconto IRPEF» è l'acconto, non l'IRPEF lorda).
NOMI_PROPRI: dict[str, str] = {
    "impugnazione_licenziamento": r"impugnazion\w* (?:del |di un |dei )?licenziament\w*|impugnar\w* (?:il |un )?licenziament\w*|"
                                  r"(?:termin\w*|decadenz\w*) (?:per |dell'|di )?(?:impugn\w* )?(?:il |del )?licenziament\w*",
    "revoca_dimissioni": r"revoca (?:delle |della )?(?:dimissioni|risoluzione consensuale)|revocare (?:le )?dimissioni",
    "deposito_ricorso_cassazione": r"deposito del ricorso (?:per|in) cassazione",
    "controricorso_cassazione": r"\bcontroricors\w*",
    "garanzia_vizi_vendita": r"garanzia (?:per (?:i )?vizi|legale di conformita)|vizi (?:della cosa )?vendut\w*|difett\w* di conformita",
    "indennita_occupazione": r"indennita (?:di |per (?:l')?)occupazion\w*",
    "revocatoria_ordinaria": r"(?:azione )?revocatori[ao]\b(?! (?:fallimentar|concorsual|della liquidazion))|\bpauliana\b",
    "acconto_imposte": r"(?:(?:primo|secondo) )?\baccont[oi] (?:irpef|ires|irap|imu|cedolare|d'imposta|delle imposte|di novembre|di giugno|imposte)|(?:primo|secondo) acconto",
    "assegno_mantenimento": r"assegno (?:di )?(?:mantenimento|divorzile)|mantenimento (?:dei|del|della|per i|per il) (?:figli\w*|coniuge|moglie|marito)|\bassegno\b.{0,60}(?:separat\w*|divorz\w*|moglie|marito|coniuge|figli)|(?:separat\w*|divorz\w*|moglie|marito|coniuge).{0,60}\bassegno\b",
    "canone_locazione": r"(?:aggiornament\w*|adeguament\w*) (?:istat )?(?:del |dell'|di un |il )?(?:canone|affitto)|\bcanone\b.{0,40}(?:aggiorn\w*|adegu\w*|\bistat\b)",
    "capitalizzazione_rendita": r"capitalizzazione (?:di una |della )?rendita",
    "categorie_catastali": r"categori\w* catastal\w*",
    "cedolare_secca": r"cedolare secca|\bcedolare\b|" + PERIFRASI_CEDOLARE + r"",
    "codice_fiscale": r"(?:calcol\w*|decodific\w*|genera\w*) (?:il )?codice fiscale",
    "compenso_a_tempo": r"compenso a (?:tempo|ore)|compenso orario|tariffa oraria|\b\d+(?:,\d+)? ore\b.{0,40}\d+ ?(?:euro|€)",
    "competenza_valore": r"(?:" + _PAROLE_DELLA_COMPETENZA + r"|chi (?:e|sara) competente).{0,80}" + _IMPORTO_IN_CIFRE + r"|" + _IMPORTO_IN_CIFRE + r".{0,80}(?:" + _PAROLE_DELLA_COMPETENZA + r"|chi (?:e|sara) competente)|competenza per valore|competent\w* per valore|giudice di pace o (?:in |il |al )?tribunale|tribunale o (?:il |dal |al )?giudice di pace",
    "consenso_informato": r"consenso informato",
    "conta_giorni": r"(?:quanti|conta(?:re)? i?) giorni (?:ci sono |passano )?(?:tra|fra|dal)",
    "contributi_cassa_forense": r"contribut\w* (?:alla |della )?cassa forense|cassa forense",
    "contributo_unificato": r"contributo unificato",
    "crediti_lavoro": r"credit\w* di lavoro|differenze retributive|429,? (?:comma )?3",
    "ctu": r"\bctu\b|consulente tecnico d'ufficio|\bvacazion\w*",
    "custodia_cautelare": r"custodia cautelare",
    "custodia_durata": r"durata (?:massima )?della custodia|(?:durare|durata) (?:al )?massim\w*.{0,30}custodia(?: cautelare)?|custodia(?: cautelare)?.{0,40}(?:durare|durata) (?:al )?massim\w*",
    "danno_biologico": r"danno biologico|micropermanent\w*|macropermanent\w*|punt\w* di invalidita|invalidita permanente|\d+ ?% di invalidita|\b\d{1,2} punti\b.{0,40}\b\d{1,3} anni\b|\b\d{1,3} anni\b.{0,40}\b\d{1,2} punti\b",
    "danno_parentale": r"(?:danno (?:da )?)?perdita (?:del rapporto )?parentale|danno parentale|perdita (?:del|della|di un|di una|dei) (?:padre|madre|figli\w*|coniuge|marito|moglie|fratell\w*|sorell\w*|congiunt\w*|nonn\w*)",
    "danno_premorienza": r"premorienz\w*",
    "danno_terminale": r"danno (?:terminale|catastrofale|tanatologico)|\bcoma\b|lucida agonia|(?:sopravvissut\w*|e morto|e deceduto|morto|deceduto) (?:dopo|per) \d+ (?:giorni|ore|settimane)|danno da morte",
    "detrazione_canone": r"detrazion\w* (?:per |dei |del |sui )?(?:canon\w*|affitt\w*|inquilin\w*|conduttor\w*)|detrazion\w*.{0,40}(?:inquilin\w*|conduttor\w*|canon\w*|affitt\w*)|\bdetra\w*.{0,30}(?:inquilin\w*|conduttor\w*|affitt\w*)",
    "detrazioni_familiari": r"detrazion\w*.{0,30}(?:familiari|figli\w*|coniuge) a carico|figli a carico|detrazion\w* (?:per |dei )?(?:familiari|figli|coniuge) a carico|familiari a carico",
    "detrazioni_reddito": r"detrazion\w* (?:per |da |sul |di |sulla )?(?:la |il |i |un |una )?(?:tipo di )?(?:reddito|pension\w*|lavoro dipendente|redditi di pensione)",
    "diffamazione": r"diffamazion\w*|diffamat\w*",
    "fattura_agente": r"enasarco|fattura (?:dell')?agente",
    "grado_parentela": r"grado di parentela|che parentela",
    "imposta_registro": r"imposta di registro|tassa di registro|registrar\w* (?:una |la |il )?(?:sentenz\w*|decreto|lodo|verbale)|\bregistro\b.{0,30}(?:sentenz\w*|decreto|lodo|verbale)|(?:di |il )registro\b",
    "imposte_compravendita": r"impost\w* (?:sulla |di |della )?compravendita|impost\w* (?:ipotecari\w* e catastal\w*|prima casa)",
    "imposte_successione": r"impost\w* di successione|tass\w* (?:di |sulla )?successione|(?:tass\w*|impost\w*).{0,40}(?:eredit\w*|successione)|eredit\w*.{0,40}(?:tass\w*|impost\w*)",
    "improcedibilita_penale": r"improcedibilita|344-?bis",
    "impugnazioni": r"(?:scadenza|termine) (?:per )?(?:la |il ricorso (?:in|per) )?cassazione|termin\w* (?:di|per l'|per) (?:impugnazion\w*|appell\w*)|termine (?:breve|lungo)|ricors\w* (?:per|in) cassazione|ricorrere in cassazione|termin\w* (?:per|di) (?:l\')?(?:appell|impugn)\w*|(?:appellare|impugnare) (?:la |una )?sentenza|(?:appell\w*|impugn\w*|cassazione)\b.{0,60}\bsentenz\w*|\bsentenz\w*.{0,80}\b(?:appell\w*|impugn\w*|ricorr\w* in cassazione|ricorso (?:per|in) cassazione)",
    "imu": r"\bimu\b|imposta municipale",
    "indagini_preliminari": r"durata delle indagini|indagini preliminari",
    "indennita_licenziamento": r"indennita (?:di|per (?:il )?)licenziament\w*|tutele crescenti|indennita\b.{0,40}licenzi\w*|licenzi\w*.{0,80}\bindennita\b|licenziament\w* (?:illegittim|ingiustificat)\w*|licenzi\w*.{0,60}(?:giusta causa|giustificato motivo|senza motivo)|(?:giusta causa|giustificato motivo).{0,60}licenzi\w*|licenziat\w* ingiustament\w*",
    "indennita_mediazione": r"indennita di mediazione|cost\w* (?:della |di una |di )?mediazion\w*|spese (?:della |di )?mediazion\w*|quanto costa (?:la |una )?mediazion\w*",
    "interessi": r"interess\w* (?:legal\w*|morator\w*|di mora)(?! .{0,20}tabell)|\binteress\w*\b(?=.{0,80}(?:capitale|\btasso\b|\bsu \d|\d[\d.]* ?(?:euro|€)|\bdal \d))|quant[oi] (?:sono |fanno |vengono )?(?:gli )?interess\w*|calcol\w* (?:gli )?interess\w*",
    "interessi_acconti": r"interess\w*.{0,40}(?:acconti|pagamenti parziali)|(?:acconti|pagamenti parziali|versamenti parziali).{0,60}\binteress\w*",
    "irpef": r"\birpef\b|scaglioni (?:irpef|di reddito)",
    "lite_temeraria": r"lite temerari\w*|responsabilita aggravata|\b96 (?:c\.?p\.?c|cpc)|art\.? ?96",
    "maggior_danno": r"maggior danno|credit\w* di valore",
    "nota_credito": r"precisazione del credito|precisar\w* (?:il )?credito|nota di precisazione",
    "onorari_forensi": r"onorari forensi|parametri forensi|d\.?m\.? ?55(?:/2014)?|compens\w* (?:dell'avvocato|del difensore|del legale|forens\w*)",
    "patrocinio_spese_stato": r"patrocinio a spese dello stato|gratuito patrocinio|rientr\w* nel (?:gratuito )?patrocinio|\bpatrocinio\b.{0,60}\breddit\w*|\breddit\w*.{0,80}\bpatrocinio\b",
    "pena_riti_alternativi": r"riti alternativi|riduzion\w* (?:della )?pena|\bpena\b.{0,40}(?:rito abbreviato|patteggiament\w*)|(?:rito abbreviato|patteggiament\w*).{0,40}\bpena\b|si riduce (?:una |la )?pena|riduce\w*.{0,20}\bpena\b",
    "percentuali": r"calcol\w* (?:la |della )?percentual\w*",
    "perfezionamento_notifica": r"perfezionament\w* (?:della |di una )?notific\w*|si perfeziona",
    "piano_ammortamento": r"piano (?:di )?ammortamento",
    "pignoramento": r"quota pignorabil\w*|quinto (?:dello stipendio|della pensione)|pignorament\w* (?:dello |della |del )?(?:stipendio|pensione|busta paga)",
    "prescrizione": r"prescrizione (?:civile|del credito|dei crediti|del diritto|del risarcimento)|\bprescrizion\w*(?! (?:penal\w*|del reato|dei reati))|si prescriv\w*|\bprescritt\w*|caduto in prescrizione",
    "prescrizione_penale": r"prescrizione (?:penale|del reato)",
    "prestazione_occasionale": r"prestazion\w* occasional\w*|ritenuta d'acconto (?:del|sulla) (?:20|ventI)",
    "procedibilita_adr": r"condizione di procedibilita|mediazione obbligatori\w*|obbligatori\w* (?:la )?mediazion\w*|negoziazione assistita obbligatori\w*",
    "pronti_contro_termine": r"pronti contro termine",
    "quote_riserva": r"quot\w* di (?:riserva|legittima)|legittima les\w*|lesione (?:della )?legittima|legittimari",
    "rateazione_imposte": r"rateazion\w*|rateizzazion\w*",
    "ravvedimento_operoso": r"ravvediment\w*|sanzion\w* ridott\w*|(?:paga|pago|costa)\w* in piu se (?:versa|pago|paga)",
    "regime_forfettario": r"regime forfettari\w*|\bforfettari\w*",
    "rendimento_bot": r"rendimento (?:dei |del )?(?:bot|btp|titoli)|\bbot\b",
    "reversibilita": r"reversibilita",
    "riparto_spese": r"riparto (?:delle )?spese|ripartizione (?:delle )?spese|millesim\w*",
    "rivalutazione_istat": r"rivalutazion\w* (?:monetaria|istat)|rivalut\w*.{0,40}(?:\bistat\b|\bfoi\b)|indice foi|\brivalut(?:a|are|ami|ate|iamo|o)\b(?! .{0,40}(?:canon\w*|affitt\w*|credit\w* di (?:lavoro|valore)|risarc\w*|danno|media annua))|quanto (?:valgono|vale|diventano|diventa) oggi|(?:aggiornament|adeguament)\w* istat (?:di |della |del )?(?:\d|somma|importo|credito)|quanto (?:diventa|diventano|vale|valgono) con l'istat|rivalutazion\w* (?:di|del|della|su) (?:\d|una somma|un importo|un credito)",
    "rivalutazione_media": r"media annua",
    "scorporo_iva": r"scorpor\w*|(?:aggiung\w*|aggiunta|calcol\w*|togli\w*) (?:l')?iva|\biva (?:compresa|inclusa|esclusa)|quanto (?:e|fa|viene) l'iva|\biva\b.{0,20}(?:su|di) \d",
    "successione_legittima": r"successione legittima|senza testamento|successione\b.{0,60}(?:figli\w*|coniuge|moglie|marito|fratell\w*|genitor\w*)|chi eredita|quota (?:di|in) successione",
    "surroga": r"surrog\w*",
    "tabella_istat": r"tabell\w* (?:degli )?(?:indici )?istat|indici (?:istat|foi)",
    "tabella_tassi": r"tabell\w* (?:dei |degli )?(?:tassi|saggi|interess\w*)(?: (?:di mora|morator\w*|legal\w*))?|(?:tass\w*|sagg\w*) (?:degli )?(?:interess\w* )?(?:di mora|morator\w*|legal\w*) (?:del|nel|degli anni|per il|in vigore|vigent\w*|storic\w*|commercial\w*)|bce (?:piu|\+) ?(?:8|otto)",
    "taeg": r"\btaeg\b",
    "termini_penali": r"(?:impugnazion\w*|appello|ricorso) penal\w*|585 c\.?p\.?p",
    "termini_processuali": r"sospensione feriale|171[- ]?ter|efficacia del precetto|(?:opposizion\w*|oppors\w*) (?:al |a |a un )?(?:precetto|decreto ingiuntivo)|termine (?:per )?(?:costituirsi|la costituzione|la comparsa)|costituzione del convenuto|comparsa di risposta|comparse conclusionali|memori\w* (?:di replica|conclusionali|integrative)|termine per (?:la |le )?repli\w*|termine per costitu\w*|\bart\.? ?(?:189|190|183|166|167|163-?bis|171-?ter|281-?\w+|557|669-?\w+|615|617|618|325|326|327|702-?\w+)\b|calcol\w* (?:il |i )termin[ei]\b(?! (?:breve |lungo )?(?:per|di|dell') ?(?:l')?(?:appell\w*|impugn\w*|ricors\w* (?:in|per) cassazione|cassazione))|dura\w* (?:il |del )?precetto|\bprecetto\b.{0,60}(?:efficac\w*|perde|fino a quando|pignorar\w*|90 giorni|novanta)|note scritte|trattazione scritta|127-?ter|(?:opposizion\w*|oppor\w*)\b.{0,40}\bprecetto\b|\bprecetto\b.{0,80}(?:opposizion\w*|oppor\w*)",
    "tfr": r"\btfr\b|trattamento di fine rapporto",
    "uffici_competenti": r"uffic\w* competent\w*|competenza territoriale|uffic\w* (?:giudiziari\w* )?(?:sono |e )?competent\w*|(?:quale|che) (?:tribunale|giudice di pace|procura|unep|corte d\'appello) (?:e )?competent\w* (?:per|di)",
    "usufrutto": r"usufrutto|nuda proprieta",
    "usura": r"\busura\b|usurari\w*|soglia (?:di |dell')?usura|antiusura",
    "valore_catastale": r"valore catastale|rendita catastale",
    "valore_causa": r"valore della (?:causa|controversia|lite)",
}

# Calcolatori gemelli: le stesse parole li richiamano. Fra loro si chiede sempre, salvo che il nome proprio di uno solo
# sia nella domanda.
GEMELLI: tuple[frozenset[str], ...] = (
    # calcolatori del 30/11/2026: il licenziamento non è una sentenza, ma le stesse parole («impugnare», «termine»)
    # richiamano entrambi; il deposito del ricorso e il controricorso sono i due lati dello stesso giudizio.
    frozenset({"impugnazione_licenziamento", "impugnazioni"}),
    frozenset({"impugnazione_licenziamento", "indennita_licenziamento"}),
    frozenset({"impugnazione_licenziamento", "revoca_dimissioni"}),
    frozenset({"deposito_ricorso_cassazione", "controricorso_cassazione", "impugnazioni"}),
    frozenset({"revocatoria_ordinaria", "prescrizione"}),
    frozenset({"garanzia_vizi_vendita", "prescrizione"}),
    frozenset({"indennita_occupazione", "canone_locazione"}),
    frozenset({"impugnazioni", "termini_processuali"}),
    frozenset({"irpef", "acconto_imposte", "detrazioni_reddito", "detrazioni_familiari", "detrazione_canone", "cedolare_secca",
               "regime_forfettario"}),
    frozenset({"interessi", "tabella_tassi", "interessi_acconti", "maggior_danno"}),
    frozenset({"rivalutazione_istat", "tabella_istat", "canone_locazione", "rivalutazione_media", "maggior_danno"}),
    frozenset({"danno_biologico", "danno_terminale", "danno_premorienza", "danno_parentale"}),
    frozenset({"indennita_mediazione", "procedibilita_adr"}),
    frozenset({"onorari_forensi", "scorporo_iva", "compenso_a_tempo", "contributo_unificato"}),
    frozenset({"prescrizione", "prescrizione_penale"}),
    frozenset({"termini_penali", "prescrizione_penale", "improcedibilita_penale"}),
    frozenset({"quote_riserva", "successione_legittima", "imposte_successione"}),
)

# Il nome che, in compagnia di un altro, non nomina il calcolo: «lite temeraria contro un cliente in gratuito patrocinio»
# chiede la lite temeraria, non il patrocinio.
_CREDITO_RETRIBUTIVO_NON_PAGATO = (r"differenze retributive|credit\w* di lavoro|credit\w* (?:del|della|di un|di una|dei) (?:dipendent\w*|lavorat(?:or|ric)\w*)|"
                                   r"(?:stipend\w*|retribu\w*|mensilit\w*|\btfr\b|tredicesim\w*|straordinari\w*)\W+(?:\w+\W+){0,8}?"
                                   r"(?:non (?:\w+ )?(?:pagat|dat|corrispost|versat|arrivat)\w*|mai (?:pagat|arrivat)\w*|arretrat\w*|doveva(?:no)? essere pagat\w*)|"
                                   r"non (?:\w+ ){0,3}?(?:pagat|dat|corrispost|versat)\w*\W+(?:\w+\W+){0,3}?(?:stipend\w*|retribu\w*|mensilit\w*|\btfr\b|tredicesim\w*)")
_RAVVEDIMENTO = (r"ravvediment\w*|sanzion\w* ridott\w*|\bin ritardo\b|non (?:abbiamo|ho|ha|hanno) versat\w* in tempo|"
                 r"versa\w* (?:adesso|ora|in ritardo)|\bscadut\w*|tardiv\w*")
NOMI_SOLO_SENZA: dict[str, str] = {
    # i vizi dell'opera nell'appalto hanno termini propri (art. 1667 c.c.), non quelli della vendita
    "garanzia_vizi_vendita": r"appaltator\w*|\bappalt\w*|vizi dell'opera|difformita dell'opera|\b1667\b|\b1669\b",
    # la sentenza sul licenziamento si impugna con i termini delle impugnazioni, non con l'art. 6 L. 604/1966
    "impugnazione_licenziamento": r"\b(?:sentenz\w*|pronunci\w*|lodo|appell\w*|reclamo|cassazione|controricors\w*)\b",
    # la revocatoria concorsuale ha termini propri, che il calcolatore della revocatoria ordinaria non copre
    "revocatoria_ordinaria": r"fallimentar\w*|concorsual\w*|liquidazione giudiziale|\bcuratore\b",
    # la prescrizione della revocatoria o della garanzia per vizi ha il suo calcolatore (decorrenza propria)
    "prescrizione": r"revocatori[ao]\b(?! (?:fallimentar|concorsual))|\bpauliana\b|garanzia per (?:i )?vizi|difett\w* di conformita|\b1495\b|\bviz(?:io|i)\b.{0,60}\bscopert\w*[^?]{0,80}\bdenunci\w*",
    # il termine per impugnare il licenziamento non è l'indennità (art. 6 L. 604/1966), salvo che si chieda quanto spetta
    "indennita_licenziamento": r"^(?!.*(?:quanto (?!tempo)|indennita|mensilita|risarc\w*|spett\w*)).*(?:entro quando|quando scade|"
                               r"termin\w* (?:per |di )?(?:impugn|contest)\w*|quanto tempo ho|in tempo per)",
    "patrocinio_spese_stato": r"lite temerari|responsabilita aggravata|\b96\b|abuso del processo",
    # l'oggetto impugnato deve coincidere: un licenziamento, una delibera, una multa o un atto fiscale non sono una sentenza
    "impugnazioni": r"^(?!.*\b(?:sentenz\w*|pronunci\w*|lodo)\b).*(?:licenziament\w*|delibera\w*|\bmult[ae]\b|verbal\w*|cartell\w*|"
                    r"avvis\w* di accertamento|provvediment\w* amministrativ\w*|decreto ingiuntivo|\bprecetto\b|dimission\w*|trasferiment\w*)|"
                    # il deposito del ricorso e il controricorso non sono il termine per impugnare (artt. 369 e 370 c.p.c.)
                    r"deposit\w* (?:del |il |di un )?ricorso|controricors\w*",
    # rivalutazione e interessi insieme, o su un danno, sono il maggior danno o una scelta: mai la sola rivalutazione
    "rivalutazione_istat": r"risarc\w*|\bdanno\b|credit\w* di valore|maggior danno|compensativ\w*",
    # gli interessi con acconti, nella precisazione del credito o sui crediti di valore hanno i loro calcolatori
    "interessi": r"acconti|pagamenti parziali|versamenti parziali|precisa\w* (?:il )?credito|precisazione|maggior danno|credit\w* di valore|"
                 r"compensativ\w*|sul danno|risarc\w*|\bdanno\b|" + _CREDITO_RETRIBUTIVO_NON_PAGATO,
    # il TFR non pagato è un credito di lavoro da rivalutare (art. 429, comma 3, c.p.c.), non il TFR da calcolare
    "tfr": _CREDITO_RETRIBUTIVO_NON_PAGATO,
    # il ritardo nel versamento è il ravvedimento, non l'imposta da calcolare
    "imu": _RAVVEDIMENTO,
    "irpef": _RAVVEDIMENTO,
    "acconto_imposte": _RAVVEDIMENTO,
    # la prescrizione delle differenze retributive è la prescrizione, non il credito
    "crediti_lavoro": r"prescri\w*|contributo unificato|\bcu\b",
    # «fino a quando al massimo», «durata massima»: la durata della custodia, non la misura
    "custodia_cautelare": r"fino a quando|al massimo|durata massima|durare",
    # le imposte dell'acquisto con il valore catastale sono le imposte della compravendita
    "valore_catastale": r"\bimpost\w*|acquist\w*|compravendit\w*",
    # le tasse o l'imposta di successione non sono la successione legittima
    "successione_legittima": r"\btass\w*|\bimpost\w*",
}

# Calcoli chiesti insieme che sono un altro calcolo o una scelta: rivalutazione e interessi sulla stessa somma sono il
# maggior danno, gli interessi o la rivalutazione (art. 1224, comma 2, c.c.): si chiede quale.
INSIEME_SI_CHIEDE: tuple[tuple[frozenset[str], tuple[str, ...]], ...] = (
    (frozenset({"interessi", "rivalutazione_istat"}), ("maggior_danno", "interessi", "rivalutazione_istat")),
)
