"""Strumento scritto nella domanda: il nome esplicito scioglie il dubbio fra gemelli (variante S).

Collaudo in chat del 07/12/2026: Lex chiedeva «Serve una precisazione» anche quando l'avvocato scriveva lo strumento
(«entro quando devo proporre appello?», «impugnare la delibera», «ricorso al TAR», «ricorso alla Corte di giustizia
tributaria»). I gemelli (gemelli.py) cambiano giudice, termine o lato: Lex non sceglie per vicinanza di parole, ma se il
testo nomina uno solo dei gemelli, con il processo (rito) e la parte coerenti, la scelta è quella dell'avvocato.

Regole, tutte richieste insieme (``scelta_dal_nome``):
1. fra i candidati in dubbio uno solo ha il nome scritto nel testo, non negato («la messa alla prova, non il
   patteggiamento»: il patteggiamento è escluso, non nominato);
2. per le impugnazioni contano grado e rito: «appello» nomina l'appello ma non dice se civile, del lavoro, penale o
   tributario. Il rito deve essere scritto (parole del processo penale, del lavoro, tributario, amministrativo) e il
   testo non deve contenere parole di un altro rito; per l'appello civile servono parole del processo civile. «Corte
   d'appello», «sentenza d'appello», «condannato in appello» indicano il grado già fatto, non l'appello da proporre;
3. se lo strumento ha due lati (chi agisce, chi subisce), la parte scritta nel testo non è quella opposta.
Altrimenti si continua a chiedere: nel dubbio, mai uno strumento scelto da Lex.

Base normativa delle distinzioni: artt. 325-327, 339, 360, 395, 404, 434 c.p.c.; artt. 309, 585, 593, 606 c.p.p.;
artt. 50-51, 62 d.lgs. 546/1992; artt. 29, 41 c.p.a.; artt. 124, 152, 162-ter, 168-bis, 444, 438 c.p.p./c.p.;
artt. 615, 617, 619, 641, 648-650, 669-terdecies, 700 c.p.c.; artt. 470, 484, 519 c.c.; art. 1137 c.c.
"""
from __future__ import annotations

import re

from .norme import piano

# ----------------------------------------------------------------------------------------------- impugnazioni
# Grado: quale impugnazione è nominata. Il grado già percorso («corte d'appello», «in appello») si toglie prima.
_GRADO_FATTO = re.compile(r"\bcorte d\s?appello\b|\b(?:sentenza|giudice|giudizio|grado|tributario|tributaria|decisione)"
                          r" (?:di |d\s?)?appello\b|\bin appello\b|\bcondannat\w* in (?:secondo grado|appello)\b|"
                          r"\bcorte di appello\b|\bcorte d appello\b|\bcondannat\w* (?:\w+ )?in (?:secondo grado|appello)\b|"
                          r"\b(?:anche )?in secondo grado\b")
_GRADI: dict[str, str] = {
    "appello": r"\bappell\w*|\bsecondo grado\b|\bimpugn\w*[^?]{0,80}\bprimo grado\b|\bprimo grado\b[^?]{0,140}"
               r"(?:\bimpugn\w*|\bsecondo grado\b)",
    "cassazione": r"\bcassazion\w*|\bsuprema corte\b|\bpiu in alto\b",
    "revocazione": r"\brevocazion\w*",
    "opposizione_terzo": r"\bopposizione di terzo\b|\bnon era parte del giudizio\b|\bnon (?:e|era) stat[oa] parte\b",
    "riesame": r"\briesame\b",
    "primo_tributario": r"\b(?:ricors\w*|impugn\w*|contest\w*)\b[^.?]{0,80}\b(?:avviso|cartella|accertamento|"
                        r"diniego di rimborso|atto impositivo|intimazione di pagamento)\b|\b(?:avviso|cartella|"
                        r"accertamento)\b[^.?]{0,120}\b(?:ricors\w*|impugn\w*)\b",
    "tar": r"\btar\b|\btribunale amministrativo\b",
    "straordinario": r"\bricorso straordinario\b|\bcapo dello stato\b|\bpresidente della repubblica\b",
}
# Rito: parole che dicono il processo. Un rito si considera scritto solo se nessun altro rito ha parole nel testo.
_RITI: dict[str, str] = {
    "penale": r"\bpenal\w*|\bimputat\w*|\breat\w*|\bc\.? ?p\.? ?p\b|\breclusion\w*|\barrest\w*|\bfurto\b|\btruff\w*|"
              r"\bbancarott\w*|\blesion\w*|\bevasione fiscale\b|\bomicidi\w*|\brapin\w*|\bstalking\b|\bminacc\w*|"
              r"\bpubblico ministero\b|\bgip\b|\bgup\b|\bcustodia cautelare\b|\bletta in udienza\b|\blettura del dispositivo\b|"
              r"\briserva di motivazione\b|\bdecreto penale\b|\bindagat\w*|\bquerel\w*|\bpersona offesa\b",
    "lavoro": r"\blavor\w*|\blicenzia\w*|\bdipendent\w*|\bdatore\b|\bgiudice del lavoro\b|\binps\b|\binail\b|"
              r"\bprevidenz\w*|\bcontributi\b|\bretribuz\w*",
    "tributario": r"\btributar\w*|\bcorte di giustizia tributaria\b|\bcommissione tributaria\b|\bavviso di accertamento\b|"
                  r"\bcartella\b|\birpef\b|\biva\b|\bimu\b|\btari\b|\bagenzia delle entrate\b|\bcontribuente\b|\bfiscal\w*",
    "amministrativo": r"\btar\b|\bconsiglio di stato\b|\bamministrativ\w*|\bpermesso di costruire\b",
    "civile": r"\bcivil\w*|\bc\.? ?p\.? ?c\b|\bcitazion\w*|\brisarciment\w*|\bdanni\b|\bcontratt\w*|\bfornitur\w*|"
              r"\bcondomin\w*|\blocazion\w*|\bservitu\b|\bcaparr\w*|\battore\b|\bconvenut\w*|\binfiltrazion\w*|"
              r"\beredit\w*|\bdivision\w*|\bpropriet\w*|\bdivorzi\w*|\bseparazion\w*|\bmantenimento\b|\bconiug\w*|\btetto\b|\baffitto\b|\bpubblicat\w*|\bnotificata all avvocato\b",
}
# Il rito penale vince sulle parole comuni («danni» della parte civile): penale e civile insieme restano in dubbio.
IMPUGNAZIONI: dict[str, tuple[str, frozenset[str]]] = {
    "civ_appello": ("appello", frozenset({"civile"})),
    "civ_cassazione": ("cassazione", frozenset({"civile", "tributario", "lavoro"})),
    "civ_revocazione": ("revocazione", frozenset({"civile"})),
    "civ_opposizione_terzo": ("opposizione_terzo", frozenset({"civile"})),
    "appello_lavoro": ("appello", frozenset({"lavoro"})),
    "lav_appello": ("appello", frozenset({"lavoro"})),
    "appello_tributario": ("appello", frozenset({"tributario"})),
    "ricorso_tributario": ("primo_tributario", frozenset({"tributario"})),
    "pen_appello": ("appello", frozenset({"penale"})),
    "impugnazione_penale": ("appello", frozenset({"penale"})),
    "pen_cassazione": ("cassazione", frozenset({"penale"})),
    "pen_riesame": ("riesame", frozenset({"penale"})),
    "ricorso_tar": ("tar", frozenset({"amministrativo"})),
    "ricorso_straordinario": ("straordinario", frozenset({"amministrativo"})),
}

# ----------------------------------------------------------------------------------------------- altri gemelli
NOMI: dict[str, str] = {
    # querela (artt. 120, 124, 152 c.p.; art. 410 c.p.p.)
    "pen_remissione_querela": r"\britir\w*[^.?]{0,25}\bquerel\w*|\bquerel\w*[^.?]{0,40}\britir\w*|\bremission\w*|"
                              r"\brimett\w*[^.?]{0,15}\bquerel\w*|\bquerela[^.?]{0,25}\britirarla\b|\britirarla\b",
    "pen_opposizione_archiviazione": r"\barchiviazion\w*|\barchiviat\w*|\bcaso (?:verra|sara) chiuso\b|\bchiusura del caso\b|"
                                     r"\bfermare la chiusura\b",
    "pen_querela": r"\b(?:presentare|sporgere|proporre|presento|sporgo|propongo|fare)\b[^.?]{0,12}\bquerela\b|\bquerelarl\w*\b|"
                   r"\b(?:voglio|vorrei|posso) querelar\w*",
    "termine_querela": r"\b(?:presentare|sporgere|proporre|presento|sporgo|propongo|fare)\b[^.?]{0,12}\bquerela\b|"
                       r"\bquerelarl\w*\b|\b(?:voglio|vorrei|posso) querelar\w*",
    "pen_difesa_querelato": r"\bquerelat[oa]\b|\b(?:mi hanno|hanno|ha) querelat\w*|\bstato querelat\w*",
    # riti e definizioni del processo penale (artt. 438, 444, 464-bis, 162, 162-bis, 162-ter c.p.p./c.p.)
    "pen_messa_alla_prova": r"\bmessa alla prova\b",
    "pen_patteggiamento": r"\bpatteggi\w*",
    "pen_abbreviato": r"\b(?:rito |giudizio )?abbreviato\b",
    "pen_oblazione": r"\boblazion\w*",
    "pen_tenuita": r"\btenuita\b|\b131 ?bis\b",
    # Restituire o risarcire prima del processo è la condotta riparatoria anche senza il nome tecnico: con il
    # querelato nel testo i due strumenti restano in dubbio e si chiede.
    "pen_condotte_riparatorie": r"\bcondotte riparatorie\b|\b162 ?ter\b|\brestitu\w*|\brisarc\w*|\brimedia\w*|\briparar\w*",
    "pen_opposizione_decreto_penale": r"\bdecreto penale\b",
    "pen_giustizia_riparativa": r"\bgiustizia riparativa\b",
    # successioni (artt. 484, 519 c.c.)
    "suc_beneficio_inventario": r"\bbeneficio d\s?inventario\b",
    "suc_rinuncia_eredita": r"\brinun[cz]\w*[^.?]{0,20}\beredit\w*|\bnon (?:la |lo )?vogl\w+ (?:l )?eredit\w*",
    # divorzio senza separazione (art. 3 l. 898/1970), rottamazione, incidente di esecuzione (art. 673 c.p.p.), INPS, scuola
    "fam_divorzio_immediato": r"\b(?:carcere|ergastolo|condannat\w*)\b[^.]{0,60}\bdivorzi\w*",
    "trib_definizione_agevolata": r"\brottamazion\w*|\bpace fiscale\b|\bdefinizione agevolata\b",
    "pen_esecuzione": r"\babolitio criminis\b|\bincidente di esecuzione\b|\bnon e piu reato\b[^?]{0,60}\bsentenza\b",
    "prev_ricorso_amministrativo": r"\b(?:contest\w*|impugn\w*|ricors\w*|oppor\w*)\b[^.?]{0,40}\binps\b|"
                                   r"\binps\b[^.?]{0,40}\b(?:contest\w*|impugn\w*|ricors\w*|oppor\w*)\b",
    "pi_ricostruzione_carriera": r"\bricostruzione (?:di|della) carriera\b",
    "pi_differenze_retributive": r"\bdifferenze retributiv\w*|\b(?:azienda sanitaria|asl|asp|ospedale|comune|ministero)\b[^?]{0,80}"
                                 r"\blivello (?:inferiore|piu basso)\b",
    # contratto (artt. 1418, 1425, 1447, 1453, 2932 c.c.)
    "con_annullamento": r"\bannull\w*",
    "con_nullita": r"\bnullit\w*|\bnull[oa]\b",
    # Strumenti nominati con parole comuni (prove a voce del 26/12/2026): la caparra, la revoca dell'amministratore.
    # Con il rogito mancato c'è anche l'altra strada (la sentenza che trasferisce la casa): il nome da solo non decide.
    "caparra_confirmatoria": r"^(?!.*\b(?:rogito|notaio|preliminare)\b).*\bcaparra\b(?! penitenzial)",
    "dr_revoca_amministratore": r"\brevoc\w*[^.?]{0,25}\bamministrator\w*|\b(?:cacciare|cambiare|togliere|mandare via) "
                                r"(?:l |un )?amministrator\w*",
    "suc_senza_figli": r"\b(?:senza|non (?:ci sono|ha|aveva|c erano|abbiamo|ho)) (?:mai avuto )?(?:i |dei )?figli\b",
    # «condominio» da solo è il luogo, non la lite: la lite condominiale è nominata solo se è scritta come tale.
    "lite_condominio": r"\b(?:lit[ei]|caus[ae]|controversi[ae]) (?:\w+ ){0,2}condomin\w*",
    "con_rescissione": r"\brescission\w*|\brescind\w*",
    "con_risoluzione": r"\brisoluzion\w*|\brisolver\w*|\brisolto\b",
    "con_esecuzione_2932": r"\b2932\b|\besecuzione (?:in forma )?specifica\b",
    # opposizioni esecutive (artt. 615, 617, 619 c.p.c.)
    "opposizione_atti_esecutivi": r"\batti esecutivi\b|\b617\b",
    "es_opposizione_esecuzione": r"\bcontest\w* [^.?]{0,15}diritto del creditore\b|\bopposizione all\s?esecuzione\b|\b615\b|\boppor\w*[^.?]{0,6}all\s?esecuzione\b",
    "es_opposizione_terzo": r"\bopposizione di terzo all\s?esecuzione\b|\b619\b|\bterzo proprietario\b",
    "es_conversione_pignoramento": r"\bconversione del pignoramento\b|\b495\b|\bpagar\w* [^.?]{0,20}\bevitare (?:la vendita|l asta)\b",
    # monitorio (artt. 641, 645, 648-650 c.p.c.)
    "mon_provvisoria_esecuzione": r"\bprovvisori\w* esecu\w*",
    "mon_opposizione_tardiva": r"\bopposizione tardiva\b|\b650\b|\bdecreto ingiuntivo\b[^?]{0,80}\b(?:vecchio indirizzo|"
                               r"mai (?:ricevut\w*|arrivat\w*|notificat\w*)|non (?:l )?(?:ho|abbiamo) (?:mai )?ricevut\w*)",
    # cautelare (artt. 669-terdecies, 700 c.p.c.)
    "cau_reclamo": r"\breclam\w*[^.?]{0,40}\b(?:cautelar\w*|ordinanza|700|sequestro|provvedimento)\b|\b669 ?terdecies\b",
    "cau_700": r"\b700\b|\bprovvedimento d\s?urgenza\b",
    # sanzioni amministrative (art. 203 c.d.s.; artt. 6-7 d.lgs. 150/2011)
    "cds_prefetto": r"\bprefett\w*",
    "opposizione_verbale_cds": r"\bgiudice di pace\b",
    "ordinanza_ingiunzione": r"\bordinanza ?ingiunzion\w*",
    # tributario
    "sospensione_tributaria": r"\bsospension\w*|\bsospender\w*|\bsospensiv\w*",
    "reclamo_mediazione_tributaria": r"\breclamo\b|\bmediazione tributaria\b",
    # condominio (art. 1137 c.c.): «delibera … impugnarla» anche in due frasi della stessa domanda
    "impugnazione_delibera": r"\bimpugn\w*[^.?]{0,30}\bdelibera\w*|\bdelibera\w*[^?]{0,160}\bimpugn\w*",
    "cond_impugnazione_delibera": r"\bimpugn\w*[^.?]{0,30}\bdelibera\w*|\bdelibera\w*[^?]{0,160}\bimpugn\w*",
    "difesa_condominio": r"\bassist\w* (?:il|un) condominio\b|\bdifend\w* (?:il|un) condominio\b|\bper conto del condominio\b",
    "str_mediazione": r"\bmediazion\w*",
    # monitorio (artt. 633, 645 c.p.c.)
    "decreto_ingiuntivo": r"\b(?:documenti|prove|prova|serve|servono)\b[^.?]{0,30}\bper (?:un|il|chiedere il) decreto ingiuntivo\b|"
        r"\bricorso (?:per|monitorio)\b[^.?]{0,25}\b(?:decreto )?ingiuntiv\w*|\b(?:chiedere|ottenere|richiedere) "
                          r"(?:un |il )?decreto ingiuntivo\b|\bricorso per ingiunzione\b",
    "mon_ricorso_credito": r"\b(?:documenti|prove|prova|serve|servono)\b[^.?]{0,30}\bper (?:un|il|chiedere il) decreto ingiuntivo\b|"
        r"\bricorso (?:per|monitorio)\b[^.?]{0,25}\b(?:decreto )?ingiuntiv\w*|\b(?:chiedere|ottenere|richiedere) "
                           r"(?:un |il )?decreto ingiuntivo\b|\bricorso per ingiunzione\b",
    "opposizione_decreto_ingiuntivo": r"\bopposizion\w* (?:a|al|contro (?:il|un)) decreto ingiuntivo\b|\boppor\w*[^.?]{0,10}\b"
                                      r"(?:al|a un) decreto ingiuntivo\b",
    "mon_opposizione_di": r"\bopposizion\w* (?:a|al|contro (?:il|un)) decreto ingiuntivo\b|\boppor\w*[^.?]{0,10}\b"
                          r"(?:al|a un) decreto ingiuntivo\b",
    "rito_semplificato": r"\brito semplificato\b|\b281 ?decies\b",
    # famiglia (artt. 473-bis.47, 473-bis.51 c.p.c.; art. 6 d.l. 132/2014)
    "separazione_consensuale": r"\bseparazione consensuale\b",
    "separazione_giudiziale": r"\bseparazione giudiziale\b",
    "negoziazione_familiare": r"\bnegoziazione assistita\b",
    # locazioni (artt. 657-669 c.p.c.; art. 55 l. 392/1978)
    # «Come faccio a mandare via un inquilino che non paga?» è lo sfratto per morosità detto con parole comuni.
    "sfratto_morosita": r"\bsfratto per morosita\b|\b(?:sfratt(?:o|are|arlo|arla)|mandar\w* via|cacciar\w*|buttar\w* fuori|"
                        r"liberar\w* (?:la casa|l appartamento))\b[^.?]{0,60}\b(?:non (?:mi )?paga\w*|moros\w*)|"
                        r"\bnon (?:mi )?paga\w*\b[^.?]{0,60}\b(?:sfratt\w*|mandar\w* via|cacciar\w*|buttar\w* fuori)",
    "negoziazione_locazione_inadatta": r"\bnegoziazione\b",
    "sanatoria_morosita": r"\btermine di grazia\b|\bsanatoria della morosita\b|\bsanare la morosita\b",
    "opposizione_convalida": r"\bopposizion\w*[^.?]{0,30}\bconvalida\b|\boppormi (?:alla|allo) (?:convalida|sfratto)\b",
    # penale (art. 461 c.p.p.)
    # Unione europea (artt. 263 e 267 TFUE; reg. CE 1896/2006)
    "ue_ricorso_annullamento": r"\bricorso (?:di|per) annullamento\b[^.?]{0,60}\b(?:263|tfue|unione|ue|commissione)\b|"
                               r"\b263\b[^.?]{0,10}\btfue\b",
    "ue_rinvio_pregiudiziale": r"\brinvio pregiudiziale\b",
    "ue_opposizione_ingiunzione_europea": r"\bingiunzione (?:di pagamento )?europea\b",
    # difesa nel rito del lavoro (art. 416 c.p.c.: memoria difensiva) e comparsa del rito ordinario (art. 167 c.p.c.)
    "difesa_datore_lavoro": r"\b(?:assist\w*|difend\w*|rappresent\w*)\s+(?:il |la |l |un |una )?(?:datore|azienda|societa "
                            r"datrice|ditta)\w*\b[^?]{0,200}\b(?:ricors\w*|impugn\w*|licenzia\w*|lavorat\w*|dipendent\w*)|"
                            r"\bmemoria difensiva\b|\b416\b",
    "comparsa_risposta": r"\bcomparsa (?:di risposta|di costituzione)\b|\b167\b",
    # tributario (d.lgs. 218/1997)
    "trib_adesione": r"\baccertamento con adesione\b",
    # immigrazione (art. 35 d.lgs. 25/2008)
    # «Ricorso al TAR contro il diniego del permesso di soggiorno»: l'avvocato ha già scelto lo strumento. Il nome di questa
    # scheda, che riunisce diniego (TAR) ed espulsione (giudice di pace), è scritto solo se si parla di espulsione.
    "imm_permesso_espulsione": r"\bespulsion\w*|\bespuls[oaie]\b",
    "imm_protezione_internazionale": r"\bprotezione internazionale\b|\bcommissione territoriale\b",
}

_NEGAZIONE = re.compile(r"\b(?:non|escludo|esclusa?|escluso)\s+(?:\w+\s+){0,3}$")


def _scritto(espressione: str, t: str) -> bool:
    """L'espressione compare nel testo (già «piano») almeno una volta non negata subito prima («non il …»)."""
    for m in re.finditer(espressione, t):
        if not _NEGAZIONE.search(t[max(0, m.start() - 25):m.start()]):
            return True
    return False


def _riti_scritti(t: str) -> set[str]:
    return {r for r, e in _RITI.items() if re.search(e, t)}


def strumento_scritto(regola: str, testo: str) -> bool | None:
    """True se il testo nomina lo strumento della regola (con il rito coerente per le impugnazioni), False se lo
    strumento ha un nome dichiarato qui e il testo non lo nomina, None se la regola non ha un nome dichiarato."""
    t = piano(testo)
    if regola in IMPUGNAZIONI:
        grado, riti = IMPUGNAZIONI[regola]
        senza_fatto = _GRADO_FATTO.sub(" ", t)
        if not _scritto(_GRADI[grado], senza_fatto if grado == "appello" else t):
            return False
        if grado == "primo_tributario" and re.search(r"\bsentenz\w*|\bprimo grado\b|\bsecondo grado\b|\bappell\w*", t):
            return False                      # c'è già una decisione: non è il ricorso contro l'atto
        scritti = _riti_scritti(t)
        if grado in {"tar", "straordinario"}:
            return True                       # il giudice scritto («ricorso al TAR») dice anche il processo
        if grado in {"primo_tributario", "riesame"}:
            # Il nome stesso dice il processo: basta che non sia scritto un rito incompatibile.
            return not (scritti - riti - {"civile", "lavoro"})
        if "civile" in riti and riti != {"civile"}:
            # Cassazione: civile (anche tributario o lavoro), mai con parole del processo penale.
            return "penale" not in scritti
        if riti == {"civile"}:
            return "civile" in scritti and not (scritti & {"penale", "lavoro", "tributario", "amministrativo"})
        if not scritti & riti or scritti - riti - {"civile"}:
            return False
        # Lavoro e tributario usano parole del diritto civile («contratto», «pubblicata»); nel penale sono ammesse
        # solo quelle della parte civile («danni», «risarcimento»).
        return "penale" not in riti or "civile" not in scritti or _solo_parole_comuni(t)
    espressione = NOMI.get(regola)
    if espressione is None:
        return None
    return _scritto(espressione, t)


def _solo_parole_comuni(t: str) -> bool:
    """Nel penale le parole civili ammesse sono quelle della parte civile («danni», «risarcimento»)."""
    civili = {m.group(0) for m in re.finditer(_RITI["civile"], t)}
    return civili <= {"danni", "risarcimento", "risarcimenti", "pubblicata", "pubblicato"}


_SULL_ISTITUTO = re.compile(
    r"^(?:spiegami|spiega|illustrami|cos e|che cos e|cosa e|in cosa consiste|come funziona)\b|"
    r"^quando (?:un|una|il|la|lo|l|i|gli|le) (?:\w+ ){1,3}(?:e|sono|diventa|si considera) \w+$")


def domanda_sull_istituto(testo: str) -> bool:
    """Chi chiede di spiegare un istituto scritto («spiegami la caparra», «quando un contratto è nullo?») non sceglie un
    rimedio per un caso: si risponde con quell'istituto. Le domande che lo nominano soltanto restano alle scelte."""
    return bool(_SULL_ISTITUTO.search(piano(testo).strip(" ?.!")))


def scelta_dal_nome(candidati, testo: str) -> str | None:
    """Fra i candidati in dubbio, quello il cui nome è scritto nel testo, se è uno solo e la parte è coerente."""
    from .classificatore import equivalenti
    from .lato import famiglia, lato_della_parte
    from .riconoscimento import nome_proprio

    def lato_opposto(x: str) -> bool:
        fam = famiglia(x)
        lato = lato_della_parte(testo, fam[0]) if fam else None
        return lato is not None and lato != fam[1]

    distinti: list[str] = []
    for x in candidati:
        # Lo strumento della parte opposta a quella scritta («assisto il datore»: non l'impugnazione del lavoratore)
        # non è un'alternativa e non tiene aperto il dubbio.
        if x and not lato_opposto(x) and not any(equivalenti(x, y) for y in distinti):
            distinti.append(x)
    if not distinti:
        return None
    if len(distinti) == 1:
        # Le altre scelte erano dello strumento della parte opposta: resta lo strumento scritto, se è nominato.
        return distinti[0] if strumento_scritto(distinti[0], testo) else None
    scritti = []
    for x in distinti:
        esito = strumento_scritto(x, testo)
        if esito is None:
            # Strumento senza nome dichiarato qui: se il testo ne contiene il nome del catalogo («caparra
            # confirmatoria») è l'oggetto della domanda o un'alternativa vera, e il dubbio resta.
            if nome_proprio(x, testo):
                return None
            continue
        if esito:
            scritti.append(x)
    if len(scritti) != 1:
        return None
    return scritti[0]
