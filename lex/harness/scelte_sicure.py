"""Modalità S: il lato prima di tutto, si decide solo con un segnale forte, scelte nella stessa materia e fase.

È lo stesso cambio di struttura fatto per la scelta dei calcolatori (lex/strumenti, variante C): la scelta automatica
non deve indovinare. Tre regole, applicate dalla modalità S (riconoscimento._sicura):

1. Il lato prima di tutto (``lati_vietati``). Da segnali espliciti del testo si ricava la parte che scrive: accusato o
   persona offesa, condannato in una causa civile, convenuto o attore, spoliatore. Gli strumenti del lato opposto escono
   dai candidati prima della scelta e non si decidono né si propongono mai. Per le famiglie a due lati di lato.py
   (creditore e debitore, locatore e conduttore, lavoratore e datore…) vale lo stesso sul lato scritto nel testo
   (``fuori_lato``). Se il lato non è scritto, si chiede (riconoscimento._lato_non_indovinato).
2. Si decide solo con un segnale forte (``segnale_forte``): il nome proprio dello strumento, oppure un fatto che le
   regole riconoscono con un solo strumento; sempre senza negazione (gli istituti negati sono già esclusi) e con il lato
   coerente. In ogni altro caso si propongono 2 o 3 scelte; una domanda vaga non si decide mai: si chiedono i fatti.
3. Materia e fase (``fuori_materia_o_fase``): le scelte proposte stanno nel rito della prima (niente scelte penali
   nell'esecuzione contro la PA, niente scelte civili nella cassazione penale), salvo che il testo indichi anche l'altro
   rito; una sentenza penale definitiva toglie appello e cassazione penali (art. 648 c.p.p.: resta l'esecuzione).

Norme dei lati: artt. 120 e 336 c.p.p. e 74 c.p.p. (persona offesa e parte civile), art. 612 c.p.c. (esecuzione degli
obblighi di fare: la chiede chi ha vinto), artt. 163 e 167 c.p.c. (attore e convenuto), art. 1168 c.c. (reintegrazione:
la chiede lo spogliato).
"""
from __future__ import annotations

import re

from .norme import piano

# ------------------------------------------------------------------------------------------------- 1. il lato
_DELLA_PERSONA_OFFESA = frozenset({"pen_querela", "termine_querela", "pen_remissione_querela",
                                   "pen_opposizione_archiviazione", "pen_parte_civile"})
# Strumenti di chi ha vinto una causa civile e la esegue: non sono del condannato.
_DEL_CREDITORE_CHE_ESEGUE = frozenset({"es_obblighi_fare", "es_pignoramento_mobiliare", "es_pignoramento_immobiliare",
                                       "es_pignoramento_terzi", "pignoramento_terzi", "es_ricerca_beni", "ricerca_beni",
                                       "termini_precetto", "decreto_ingiuntivo", "mon_ricorso_credito",
                                       "notifica_decreto_ingiuntivo", "mon_provvisoria_esecuzione"})
# Condannato in una causa civile («la sentenza mi condanna a demolire», «sono stato condannato a pagare»).
_CONDANNATO_CIVILE = re.compile(
    r"(?:sono|siamo) stat[oaie] condannat\w* a (?:[a-z]+(?:are|ere|ire)\b|pagare|risarcire)|"
    r"(?:il mio|la mia) client\w* (?:e|e stat[oa]) condannat\w* a (?:[a-z]+(?:are|ere|ire)\b)|"
    r"(?:la sentenza|il giudice|il tribunale|la corte)[^.]{0,30}(?:mi|ci|lo|la|li) (?:condanna|ha condannat\w*|obbliga|ha obbligat\w*)"
    r"|(?:mi|ci) (?:hanno|ha) condannat\w* a (?:[a-z]+(?:are|ere|ire)\b)")
# Processo penale già aperto: la querela è alle spalle (proposta o non necessaria), resta la parte civile.
_PROCESSO_APERTO = re.compile(
    r"(?:c e|e gia|e stato|e) (?:gia )?(?:un |il )?processo|processo (?:e |e gia )?(?:iniziat|fissat|in corso|aperto|pendente|"
    r"contro)|prima udienza|udienza (?:e |e gia )?fissat|rinvio a giudizio|(?:e|sono) (?:gia )?(?:imputat|a processo)|"
    r"\bl imputato\b|gli imputati|dibattiment|decreto di citazione")
# Convenuto in una causa civile, attore che vuole farla.
_CONVENUTO = re.compile(r"(?:mi|ci) (?:hanno|ha) (?:citat|fatto causa)|(?:sono|siamo) stat[oaie] citat|"
                        r"(?:ho|abbiamo|ha) ricevut\w*[^.]{0,20}(?:un |l |la )?(?:atto di )?citazione|"
                        r"(?:sono|siamo) (?:il |la |i )?convenut|assisto (?:il|la) convenut|(?:mio|mia) client\w* (?:e )?convenut|"
                        # «atto di citazione notificato alla mia cliente», «ci è stata notificata una citazione»
                        r"citazione[^.]{0,30}notificat\w* (?:a me|a noi|al(?:la|lo|l)? (?:mi[oa] |nostr[oa] )?(?:client|assistit|"
                        r"societa)\w*)|(?:mi|ci|gli|le) e stat[oa] notificat\w* (?:un |una |l )?(?:atto di )?citazione")
_ATTORE = re.compile(r"(?:voglio|vogliamo|vorrei|devo|dobbiamo) (?:fare causa|citare|agire in giudizio|portarl\w* in tribunale)")
# Spoliatore: chi è accusato di avere tolto il possesso.
_SPOLIATORE = re.compile(r"(?:mi|ci) (?:accusa|accusano|hanno citat\w*|ha citat\w*|chiede|chiedono|ha fatto causa|"
                         r"hanno fatto causa|ha notificat\w*|hanno notificat\w*)[^.]{0,60}"
                         r"(?:spogli|reintegr|possesso)|(?:chiede|chiedono|vuole|vogliono) la reintegrazione (?:contro di me|nei miei)")


def lati_vietati(testo: str, per_nome) -> frozenset[str]:
    """Gli strumenti del lato opposto a quello che il testo dice in modo esplicito."""
    from .ambito import accusato_in_prima_persona, parla_l_accusato, si_presenta_vittima
    from .riconoscimento import _racconta_un_reato_subito, _strumenti_della_difesa

    t = piano(testo)
    out: set[str] = set()
    vittima = si_presenta_vittima(testo)
    accusato = accusato_in_prima_persona(testo) or (parla_l_accusato(testo) and not vittima)
    if accusato:
        out |= _DELLA_PERSONA_OFFESA
    elif vittima or _racconta_un_reato_subito(testo):
        out |= _strumenti_della_difesa()
        if _PROCESSO_APERTO.search(t):
            out |= {"pen_querela", "termine_querela"}
    if _CONDANNATO_CIVILE.search(t):
        out |= _DEL_CREDITORE_CHE_ESEGUE
    if _CONVENUTO.search(t) and not _ATTORE.search(t):
        out.add("civ_citazione")
    elif _ATTORE.search(t) and not _CONVENUTO.search(t):
        out.add("comparsa_risposta")
    if _SPOLIATORE.search(t):
        out |= {"pos_reintegrazione", "pos_manutenzione"}
    return frozenset(x for x in out if x in per_nome)


def fuori_lato(regola: str, testo: str) -> bool:
    """La regola è della famiglia a due lati e il testo scrive il lato opposto."""
    from .lato import famiglia, lato_della_parte

    fam = famiglia(regola)
    if not fam:
        # Ogni altro processo a due parti (convenuto, resistente, imputato): lato.PROCESSI.
        from .lato import strumento_della_controparte

        return strumento_della_controparte(regola, testo)
    lato = lato_della_parte(testo, fam[0])
    return lato is not None and lato != fam[1]


# ------------------------------------------------------------------------------------------- 3. pretesa negata
_DIRITTI_REALI = frozenset({"dr_usucapione", "dr_negatoria", "dr_confessoria", "dr_regolamento_confini"})
_SPOGLIO = re.compile(r"(?:mi|ci) (?:hanno|ha) (?:tolto|chiuso|bloccat|impedit|cambiat\w* (?:la )?serratur|occupat|sottratt|"
                      r"spogliat|recintat|murat)|(?:cambiat\w*|sostituit\w*) (?:la |le )?serratur|non (?:posso|possiamo|riesco) "
                      r"piu (?:entrare|passare|usare|accedere)|(?:mi|ci) impedisc\w*")


def pretese_negate(testo: str) -> frozenset[str]:
    """«Non chiedo la proprietà», «non mi interessa dimostrare che è mio»: escono le azioni sulla proprietà."""
    from .negazioni import tratti_negati

    if any(re.search(r"propriet|\be mio\b|\be nostro\b|\bdi mia proprieta|rivendic|usucap", x) for x in tratti_negati(testo)):
        return _DIRITTI_REALI
    return frozenset()


def verso_il_possesso(testo: str) -> bool:
    return bool(_SPOGLIO.search(piano(testo)))


# ---------------------------------------------------------------------------------------- 2. segnale forte
# Fonti che sono già un segnale forte, perché vengono da un fatto con un solo strumento o da una norma citata.
_FONTI_FORTI = frozenset({"querela dal racconto", "articoli citati", "danni chiesti, non la querela",
                          "canoni dopo il rilascio: decreto ingiuntivo", "nome dell'istituto+regole",
                          "unica scelta del lato scritto"})
# Punteggio delle regole da cui un fatto con un solo strumento possibile basta a decidere.
PUNTEGGIO_FORTE = 6


def segnale_forte(s, f, punteggi) -> bool:
    """La decisione ha un segnale forte: il nome proprio dello strumento, o un fatto riconosciuto dalle regole con un
    solo strumento (punteggio alto e nessun'altra regola con punteggio), e il lato coerente con quello scritto."""
    from .classificatore import equivalenti
    from .riconoscimento import lato_scritto, nome_proprio

    regola = s.regola[0]
    if fuori_lato(regola, f.testo):
        return False
    if s.fonte in _FONTI_FORTI:
        return True
    if not lato_scritto(regola, f.testo):
        return False
    if nome_proprio(regola, f.testo):
        return True
    from .fattispecie.materia_complementi import SCHEDE as _COMPLEMENTARI

    complementari = {sc.regola for sc in _COMPLEMENTARI}
    p = {r[0]: q for r, q in punteggi if q > 0}
    mio = p.get(regola, 0)
    altre = [q for x, q in p.items() if not equivalenti(x, regola) and x not in complementari]
    # Un fatto con un solo strumento: punteggio alto e nessun'altra regola vicina (al più metà del punteggio).
    return mio >= PUNTEGGIO_FORTE and all(2 * q <= mio for q in altre)


# ------------------------------------------------------------------------------------------ 4. materia e fase
_DEFINITIVA_PENALE = re.compile(r"(?:sentenza|condanna)[^.]{0,40}(?:definitiv|irrevocabil|passat\w* in giudicato)|"
                                r"ordine di (?:esecuzione|carcerazione)|(?:devo|deve) scontare|pena da scontare|"
                                r"condanna definitiva")
_IMPUGNAZIONI_PENALI = frozenset({"pen_appello", "pen_cassazione", "impugnazione_penale"})


def fasi_escluse(testo: str) -> frozenset[str]:
    """Sentenza penale definitiva: niente appello né cassazione penali, resta l'esecuzione."""
    return _IMPUGNAZIONI_PENALI if _DEFINITIVA_PENALE.search(piano(testo)) else frozenset()


def fuori_rito(regola: str, prima: str, testo: str) -> bool:
    """La scelta ``regola`` è di un rito diverso da quello della prima scelta (penale o non penale) e il testo non ha
    parole del suo rito."""
    from .ambito import (_AMMINISTRATIVO_POSSIBILE, _CIVILE, _LAVORO_POSSIBILE, _PENALE_POSSIBILE, _TRIBUTARIO_POSSIBILE,
                         PENALE, rito)

    penale_r, penale_p = rito(regola) == PENALE, rito(prima) == PENALE
    if penale_r == penale_p:
        return False
    t = piano(testo)
    penale = bool(_PENALE_POSSIBILE.search(t))
    non_penale = bool(_CIVILE.search(t) or _TRIBUTARIO_POSSIBILE.search(t) or _AMMINISTRATIVO_POSSIBILE.search(t)
                      or _LAVORO_POSSIBILE.search(t))
    # Fuori rito solo se il testo indica il rito della prima scelta e non quello della scelta: un testo che non dice il
    # processo («abbiamo perso in secondo grado») lascia entrambe.
    return (non_penale and not penale) if penale_r else (penale and not non_penale)


# ------------------------------------------------------------------- 5. risposta pronta sulla prima scelta
# Decisione dell'avvocato del 30/11/2026: quando lo strumento non è certo Lex prepara subito la risposta sulla prima
# scelta (norma vigente, termini, passi) e tiene le alternative a un clic. I limiti sono fissi: mai lo strumento della
# parte opposta (prima il lato), mai una domanda vaga (lì si chiedono i fatti), mai con una pretesa negata.
# Restano alla sola scelta, per prudenza (misura del 07/12/2026 sulle 507 frasi di sviluppo):
# - le bozze d'atto: non si redige su uno strumento incerto (dentro un fascicolo la bozza verrebbe anche salvata);
# - le domande di solo termine: lì la risposta è una scadenza, e la prima scelta era giusta 11 volte su 15 (73%);
# - le scelte di riti diversi (penale e non penale insieme): prima scelta giusta 10 volte su 16 (62%).
TIPI_CON_RISPOSTA_PRONTA = frozenset({"parere"})


_LIMITI_DEL_PIGNORAMENTO = re.compile(
    r"(?:stipendi|salari|pension)\w*[^?]{0,80}(?:quanto|quale parte|che parte|limit|quinto|minimo vitale|impignorab|pignorabil)|"
    r"(?:quanto|quale parte|che parte|limit|quinto|minimo vitale|impignorab|pignorabil)\w*[^?]{0,80}(?:stipendi|salari|pension)")


def risposta_pronta_esclusa(scelta, c, f) -> str:
    """Perché sulla prima delle scelte proposte NON si prepara la risposta; stringa vuota se si può preparare.

    ``scelta`` è la Scelta della modalità S con le sue 2-3 scelte (precisazione), ``c`` la comprensione, ``f`` i fatti."""
    from .ambito import PENALE, accusato_in_prima_persona, parla_l_accusato, rito, si_presenta_vittima
    from .lato import famiglia, lato_della_parte, scelte_sul_lato
    from .significato import voci
    from .riconoscimento import (PAROLE_GENERICA, _per_nome, _racconta_un_reato_subito, _strumenti_della_difesa, lato_scritto,
                                 variante_attiva)

    if c.tipo not in TIPI_CON_RISPOSTA_PRONTA:
        return "tipo di richiesta senza risposta pronta"
    # Solo le scelte della modalità S: è la sola con «prima il lato, poi si decide solo con un segnale forte».
    if len(scelta.precisazione) < 2 or scelta.fonte in ("", "regole") or variante_attiva() != "S":
        return "le scelte non vengono dalla struttura sicura"
    testo, prima = f.testo, scelta.precisazione[0]
    # Domanda vaga: si chiedono i fatti, non si prepara una risposta.
    if scelta.chiedi_fatti or scelta.materie or "domanda vaga" in scelta.fonte:
        return "domanda vaga"
    if not (c.racconto or f.importi or f.eventi) and len(piano(testo).split()) <= PAROLE_GENERICA:
        return "domanda vaga"
    # Pretesa negata («non chiedo la proprietà»): la prima scelta nasce da un'esclusione, non da un fatto.
    if pretese_negate(testo) or scelta.fonte.startswith(("proprietà esclusa", "istituto escluso")):
        return "pretesa negata"
    # Materia e fase: scelte di riti diversi dicono che non si sa nemmeno quale processo è.
    if len({rito(x) == PENALE for x in scelta.precisazione}) > 1:
        return "scelte di riti diversi"
    # Il lato prima di tutto: scritto nel testo e coerente con la prima scelta.
    if prima in lati_vietati(testo, _per_nome()) or fuori_lato(prima, testo):
        return "lato opposto"
    if prima in {"pignoramento_terzi", "es_pignoramento_terzi"} and _LIMITI_DEL_PIGNORAMENTO.search(piano(testo)) \
            and not fuori_lato(prima, testo):
        # Quanto si può pignorare di stipendio o pensione (art. 545 c.p.c.) è lo stesso per il creditore e per il
        # debitore: la risposta sui limiti non dipende dal lato, che può restare non scritto.
        return ""
    if not lato_scritto(prima, testo) or scelte_sul_lato(testo, prima):
        return "lato non scritto"
    fam = famiglia(prima)
    # Il dubbio dichiarato dalla modalità S è proprio il lato: la prima scelta deve essere lo strumento del lato scritto.
    if scelta.motivo.startswith("chi agisce o chi subisce"):
        del_dubbio = re.match(r"chi agisce o chi subisce \(([a-z]+)\)", scelta.motivo)
        if not (fam and lato_della_parte(testo, fam[0]) == fam[1] and (not del_dubbio or del_dubbio.group(1) == fam[0])):
            return "lato non scritto"
    # Fra le alternative c'è lo strumento proprio del lato scritto (la difesa del condominio per l'amministratore
    # citato): la prima scelta, che non è di quel lato, non si prepara.
    prima_del_lato_scritto = bool(fam) and lato_della_parte(testo, fam[0]) == fam[1]
    for x in scelta.precisazione[1:]:
        fx = famiglia(x)
        if fx and not prima_del_lato_scritto and (not fam or fam[0] != fx[0]) and lato_della_parte(testo, fx[0]) == fx[1]:
            return "lato non scritto"
    if fam and any((altra := famiglia(x)) and altra[0] == fam[0] and altra[1] != fam[1] for x in scelta.precisazione[1:]):
        return "lato non scritto"
    vittima = si_presenta_vittima(testo)
    accusato = accusato_in_prima_persona(testo) or (parla_l_accusato(testo) and not vittima)
    if prima in _DELLA_PERSONA_OFFESA and (accusato or not (vittima or _racconta_un_reato_subito(testo))):
        return "lato opposto" if accusato else "lato non scritto"
    if prima in _strumenti_della_difesa() and not accusato:
        return "lato opposto" if vittima else "lato non scritto"
    # Chi scrive subisce (accusato, condannato, convenuto, spoliatore) o agisce (vittima, attore): la prima scelta non
    # può essere uno strumento che il catalogo assegna al lato opposto.
    t = piano(testo)
    lato_prima = next((v.lato for v in voci() if v.regola == prima), None)
    subisce = bool(accusato or _CONDANNATO_CIVILE.search(t) or _SPOLIATORE.search(t)
                   or (_CONVENUTO.search(t) and not _ATTORE.search(t)))
    agisce = bool(vittima or (_ATTORE.search(t) and not _CONVENUTO.search(t)))
    if (subisce and not agisce and lato_prima == "attivo") or (agisce and not subisce and lato_prima == "passivo"):
        return "lato opposto"
    # Le regole riconoscono con i loro fatti uno strumento diverso dalla prima scelta (vicini e regole in disaccordo,
    # gemelli): la risposta su quella prima scelta contraddirebbe le regole. Restano le scelte.
    from .classificatore import equivalenti
    from .fattispecie import REGOLE, _scegli_dalle_regole

    riconosciuta = _scegli_dalle_regole(c, f, [(r, r[1](c, f)) for r in REGOLE if r[0] in _per_nome()])
    if riconosciuta and not equivalenti(riconosciuta[0], prima):
        return "le regole riconoscono un altro strumento"
    return ""
