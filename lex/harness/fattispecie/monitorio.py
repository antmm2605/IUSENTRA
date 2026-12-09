"""Procedimento monitorio: ricorso per decreto ingiuntivo e suoi termini (artt. 633 ss. c.p.c.)."""
from __future__ import annotations

import re

from ..comprensione import Comprensione
from ..fatti import Fatti, euro
from ..modello import Analisi, Punto, Rif
from ..norme import piano, testo_norma
from .. import procedura as P


# Crediti di lavoro o di previdenza (artt. 409 e 442 c.p.c.): TFR, retribuzioni, straordinari, contributi.
_CREDITO_DI_LAVORO = (r"\btfr\b|trattamento di fine rapporto|retribu\w*|stipend\w*|straordinar\w*|busta paga|"
                      r"lavorator\w*|ex dipendent\w*|datore di lavoro|credit\w* di lavoro|contribut\w* previdenzial\w*")


def riconosci_ricorso_di(c: Comprensione, f: Fatti) -> int:
    t = piano(f.testo)
    if c.atto == "ricorso per decreto ingiuntivo" and not re.search(r"oppo|contributo unificato", t) and not (
            c.tipo == "termine" and re.search(r"notificat|emess|notifica", t)):
        return 3
    # Credito documentato da fatture, diffida già inviata o richiesta di agire: il passo è il ricorso monitorio.
    from .stragiudiziale import _DIFFIDA_GIA_FATTA

    richiesta = piano(f.richiesta) or t
    if ("fattur" in t and not re.search(r"oppo|sfratt|locazion|decreto ingiuntivo n\.", t) and c.tipo in {"parere", "redazione"}
            and (re.search(_DIFFIDA_GIA_FATTA, t) or re.search(r"recuper\w* (?:il )?credit|ottenere il pagamento|incassar|"
                                                               r"agire per il pagamento|decreto ingiuntivo|ingiunzion", richiesta))
            and not re.search(r"diffida|messa in mora|lettera", richiesta)):
        return 5
    return 0


def analizza_ricorso_di(c: Comprensione, f: Fatti) -> Analisi:
    a = Analisi("decreto_ingiuntivo", "monitorio", modello="MON_001")
    from .stragiudiziale import _fatture

    t = piano(f.testo)
    fatture = _fatture(t)
    m_tot = re.search(r"(?:complessiv\w*|totale|in tutto)\s*(?:di\s*)?(?:euro\s*|€\s*)([\d.]+(?:,\d+)?)", t)
    credito = f.importo_certo("credito")
    valore = (sum(x[2] for x in fatture) if len(fatture) > 1 else None) or (
        float(m_tot.group(1).replace(".", "").replace(",", ".")) if m_tot else None) or (credito.valore if credito else None)
    if not valore:
        a.dati_mancanti.append("importo del credito (fatture e somme già pagate)")
    a.valore = valore
    a.capito = [f"Credito di {euro(valore) if valore else '[importo da completare]'} di {f.assistita.nome or '[creditore]'} "
                f"verso {f.controparte.nome or '[debitore]'}" + (" documentato da fattura." if f.ha("fattura") else ".")]
    a.inquadramento = [
        Punto("Il decreto ingiuntivo si chiede per un credito di una somma liquida di danaro di cui si dà prova scritta.",
              [Rif("cpc:633", "somma liquida di danaro"), Rif("cpc:633", "prova scritta")]),
        Punto("Per i crediti di imprenditori relativi a somministrazioni di merci e di danaro o a prestazioni di servizi "
              "sono prova scritta anche gli estratti autentici delle scritture contabili.",
              [Rif("cpc:634", "estratti autentici delle scritture contabili")]),
        Punto("L'esecuzione provvisoria si può chiedere, fra l'altro, se il credito è fondato su cambiale, assegno o "
              "atto ricevuto da notaio, o se c'è pericolo di grave pregiudizio nel ritardo.",
              [Rif("cpc:642", "pericolo di grave pregiudizio nel ritardo")]),
    ]
    a.competenza = [Punto("Competente è il giudice di pace o il tribunale che sarebbe competente per la domanda proposta "
                          "in via ordinaria.", [Rif("cpc:637", "competente per la domanda proposta in via ordinaria")])]
    if re.search(_CREDITO_DI_LAVORO, t):
        # Il giudice «che sarebbe competente per la domanda proposta in via ordinaria» (art. 637) per un credito di
        # lavoro o di previdenza è il tribunale in funzione di giudice del lavoro, a qualunque valore (artt. 409, 413).
        a.competenza.append(Punto("Credito di lavoro o di previdenza: in via ordinaria è competente il tribunale in "
                                  "funzione di giudice del lavoro, a qualunque valore; il giudice di pace non lo è mai.",
                                  [Rif("cpc:413", "tribunale in funzione di giudice del lavoro")]))
        a.giudice = "Tribunale in funzione di giudice del lavoro"
    elif valore:
        giudice, punti = P.giudice_per_valore(valore)
        a.competenza += punti
        citta, foro = P.foro_convenuto(f)
        a.competenza += foro
        a.giudice = P.ufficio(giudice, citta) if giudice else giudice
        if a.giudice:
            a.competenza.append(Punto("Per i crediti pecuniari liquidi concorre anche il domicilio del creditore, dove "
                                      "l'obbligazione deve eseguirsi.", [Rif("cc:1182", "domicilio che il creditore ha al tempo della scadenza"),
                                                                         Rif("cpc:20", "deve eseguirsi l'obbligazione")]))
    a.procedibilita = [Punto("Né mediazione né negoziazione assistita sono condizioni di procedibilità del ricorso per "
                             "decreto ingiuntivo: entrambe le discipline escludono i procedimenti per ingiunzione.",
                             [Rif("dl132:3", "procedimenti per ingiunzione, inclusa l'opposizione"),
                              Rif("dlgs28:5", "procedimenti per ingiunzione, inclusa l'opposizione")])]
    a.termini = [
        Punto("Il decreto va notificato entro sessanta giorni dalla pronuncia (novanta se all'estero), altrimenti diventa "
              "inefficace.", [Rif("cpc:644", "sessanta giorni")]),
        Punto("L'intimato può proporre opposizione entro il termine fissato nel decreto, che decorre "
              "dalla notificazione. Per l’intimato residente in Italia il termine ordinario è di quaranta giorni, salvo diversa durata fissata nei limiti dell’art. 641 c.p.c.",
              [Rif("cpc:641", "quaranta giorni")]),
    ]
    alternativa = ""
    if valore and a.giudice and f.sede_assistita and f.sede_assistita.lower() not in a.giudice.lower():
        giudice_v = P.giudice_per_valore(valore)[0]
        alternativa = P.ufficio(giudice_v, f.sede_assistita) if giudice_v else ""
    if alternativa:
        a.competenza.append(Punto(f"Per un credito di danaro il creditore può scegliere anche il foro del proprio domicilio, "
                                  f"luogo in cui l'obbligazione deve eseguirsi: {alternativa}.",
                                  [Rif("cc:1182", "domicilio che il creditore ha al tempo della scadenza"),
                                   Rif("cpc:20", "deve eseguirsi l'obbligazione")]))
        a.giudice = (f"{alternativa} (foro del creditore) o {a.giudice} (foro del debitore)" if " di " in a.giudice
                     else f"{alternativa} (foro del creditore)")
    a.conclusione = [Punto(f"Ricorso per decreto ingiuntivo al {a.giudice or 'giudice competente per valore'}"
                           + (f" per {euro(valore)}" if valore else "") + ", oltre interessi e spese; richiesta di provvisoria "
                           "esecuzione solo se ne ricorrono i presupposti.", [Rif("cpc:633", "somma liquida di danaro"),
                                                                              Rif("cpc:637", "competente per la domanda proposta in via ordinaria")])]
    a.cosa_fare = ["Allegare fattura ed estratto autentico delle scritture contabili (o altra prova scritta).",
                   "Calcolare il contributo unificato (ridotto alla metà per il procedimento d'ingiunzione).",
                   "Annotare il termine di sessanta giorni per la notificazione del decreto."]
    if c.tipo == "redazione":
        from ..bozze import ricorso_generico

        a.bozza = ricorso_generico(
            "Ricorso per decreto ingiuntivo (artt. 633 ss. c.p.c.)", a.giudice, f,
            "ingiunzione di pagamento" + (f" di {euro(valore)}" if valore else ""),
            ["Il credito è liquido, certo ed esigibile e risulta da prova scritta (art. 633 c.p.c.): "
             + (", ".join(f"fattura n. {n} del {d.strftime('%d/%m/%Y')} ({euro(v)})" for n, d, v in fatture) if fatture
                else "fattura n. [da completare]") + " ed estratto autentico delle scritture contabili (art. 634 c.p.c.).",
             "Competenza: art. 637 c.p.c. in relazione al valore e ai fori degli artt. 19 e 20 c.p.c.",
             "[Eventuale] Esecuzione provvisoria: presupposti dell'art. 642 c.p.c. [da completare]."],
            f"ingiungere a {f.controparte.nome or '[debitore]'} di pagare nel termine fissato ai sensi "
            "dell'art. 641 c.p.c., decorrente dalla notificazione, la somma di "
            + (euro(valore) if valore else "[da completare]") + ", oltre interessi e spese della procedura, con l'avvertimento "
            "che entro lo stesso termine può proporre opposizione.", "fattura, estratto autentico, solleciti.",
            "artt. 633, 634, 637 e 641 c.p.c.")
    return a


def riconosci_notifica_di(c: Comprensione, f: Fatti) -> int:
    t = piano(f.testo)
    return 3 if "decreto ingiuntivo" in t and re.search(r"entro quan\w* va notificat|notificar\w* (?:il decreto|entro)|termine per (?:la )?notific", t) else 0


def analizza_notifica_di(c: Comprensione, f: Fatti) -> Analisi:
    a = Analisi("notifica_decreto_ingiuntivo", "monitorio")
    a.conclusione = [Punto("Il decreto ingiuntivo va notificato entro sessanta giorni dalla pronuncia, novanta se la "
                           "notificazione si fa all'estero; altrimenti diventa inefficace.", [Rif("cpc:644", "sessanta giorni")])]
    return a


# ------------------------------------------------------------------- opposizione a decreto ingiuntivo
_DECRETO_INGIUNTIVO = re.compile(r"\b(?:decreto (?:d ingiunzione|di ingiunzione|ingiuntivo|monitorio)|titolo monitorio|ingiunzione di pagamento)\b")
_OPPOSIZIONE_INTRODOTTA = re.compile(
    r"\b(?:opposizione(?: a (?:un |quel )?decreto ingiuntivo| al decreto)? (?:e gia stata|e stata gia|e stata|gia|e gia) "
    r"(?:proposta|depositata|notificata|promossa|introdotta|iscritta a ruolo)"
    r"|(?:ho|abbiamo|ha|hanno) (?:gia )?(?:proposto|depositato|notificato|ricevuto|promosso|introdotto) (?:l |un )?opposizione"
    r"|(?:ho|abbiamo|ha|hanno|mi hanno|ci hanno) (?:gia )?(?:ricevuto|notificato|depositato)"
    r" (?:la |una |l |un )?(?:notifica (?:della |del )|atto di )?(?:citazione|ricorso) (?:in |di |d )opposizione"
    r"|(?:ricevut[oa]|notificat[oa]|depositat[oa]) (?:la |una |l |un )?"
    r"(?:atto di )?(?:citazione|ricorso) (?:in |di |d )opposizione"
    r"|(?:mi|ci|gli|le) e stat[oa] notificat[oa] (?:(?:oggi|ieri|validamente|ritualmente|via pec) )?(?:la |una |l |un )?(?:notifica (?:della |del )|atto di )?(?:citazione|ricorso) (?:in |di |d )opposizione"
    r"|(?:si e|mi sono|ci siamo) (?:gia )?oppost[oaie] (?:al decreto|all ingiunzione)"
    r"|(?:ricevut[oa]|notificat[oa]|depositat[oa]) (?:l |un )?atto (?:di |d |introduttivo dell )opposizione"
    r"|(?:l )?atto (?:di |d |introduttivo dell )opposizione (?:mi |ci |gli |le )?(?:e gia stat[oa]|e stat[oa]|e gia)"
    r" (?:ricevut[oa]|notificat[oa]|depositat[oa])"
    r"|(?:citazione|ricorso) (?:in opposizione|per l opposizione) (?:mi |ci |gli |le )?"
    r"(?:e gia stat[oa]|e stat[oa]|e gia) (?:ricevut[oa]|notificat[oa]|depositat[oa])"
    r"|(?:citazione|ricorso) (?:per|di|in) l? ?opposizione[^.;!?]{0,40}"
    r"(?:ricevut[oa]|notificat[oa]|depositat[oa])"
    r"|(?:citazione|ricorso|atto introduttivo) dell opposizione[^.;!?]{0,40}"
    r"(?:ricevut[oa]|notificat[oa]|depositat[oa])"
    r"|(?:ricevut[oa]|riceve|ricevo) (?:la |una )?(?:notifica della )?citazione"
    r"[^.;!?]{0,62}\b(?:opposizion\w*|645)"
    r"|(?:citazione (?:gia )?notificata|notificat[oa] (?:la |una )?citazione)"
    r"[^.;!?]{0,80}(?:con cui|che)[^.;!?]{0,45}(?:contest\w*|impugn\w*|oppor\w*)[^.;!?]{0,35}\bdecreto"
    r"|notificat[oa] e (?:gia )?iscritt[oa] a ruolo (?:l |un )?opposizione"
    r"|opposizione (?:e |risulta )?(?:gia )?(?:pendente|in corso)"
    r"|(?:causa|giudizio) di opposizione (?:e )?(?:gia )?(?:pendent[ea]|iscritt[oa] a ruolo))\b"
)

_TERMINE_DI_OPPOSIZIONE = re.compile(
    r"\b(?:termin[ei]|scadenz[ae]|entro quando|entro quanto|quanto tempo|quanti giorni|fino a quando|"
    r"ultimo giorno|entro quanti giorni|entro (?:che|quale) data|quanto (?:mi|gli) resta|quando (?:devo |dobbiamo )?(?:costituir|depositar)\w*)\b"
)
_ATTO_CONCORRENTE = re.compile(
    r"\b(?:precetto|esecuzione forzata|pignoramento|opposizione all esecuzione|"
    # L'ingiunzione di pagamento europea ha il suo termine (trenta giorni, art. 16 Reg. CE 1896/2006), non quello
    # dell'art. 641 c.p.c.: tutte le forme del nome, non la sola «ingiunzione europea» (collaudo in chat del 06/12/2026).
    r"opposizione agli atti esecutivi|ingiunzion\w* (?:di pagamento )?europe\w*|decreto ingiuntivo europeo|"
    r"1896 ?/ ?2006|procedimento europeo d ?ingiunzione|european order for payment|decreto penale(?: di condanna)?|"
    r"ordinanza[ -]ingiunzione|ingiunzione (?:fiscale|amministrativa)|decreto cautelare|cartella di pagamento|revocazione|appello)\b"
)
_MONITORIO_NEGATO = re.compile(
    r"\bnon (?:e |ho ricevuto |si tratta di |riguarda |(?:a |di )un )?(?:un )?decreto ingiuntivo\b"
)
_GIUDIZIO_CONCLUSO = re.compile(
    r"\b(?:opposizione (?:e |e stata )?(?:accolta|rigettata|respinta|definita) in via definitiva|"
    r"sentenza (?:definitiva|passata in giudicato))\b"
)


def _atto_concorrente_positivo(testo: str) -> bool:
    return any(
        not re.search(r"\b(?:non|ne|senza|nessun[oa]) (?:[a-z]+ ){0,6}$", testo[:m.start()])
        for m in _ATTO_CONCORRENTE.finditer(testo)
    )


def _ambito_opposizione_monitoria(testo: str) -> bool:
    return bool(_DECRETO_INGIUNTIVO.search(testo)
                and not _atto_concorrente_positivo(testo)
                and not _MONITORIO_NEGATO.search(testo))


_SOSPENSIONE_GIA_DISPOSTA = re.compile(
    r"\b(?:ha (?:gia )?sospeso|(?:e |gia )?stata sospesa|sospensione[^.;!?]{0,40}(?:gia disposta|disposta dal giudice)"
    r"|(?:(?:ha |e stata )?dispost[oa]|(?:ha |e stata )?concess[oa]) (?:la )?sospensione)\b"
)
_NESSUNA_OPPOSIZIONE = re.compile(
    r"\b(?:nessuna opposizione|senza (?:alcuna )?opposizione|non (?:e stata )?proposta opposizione|"
    r"non (?:si e |ha )?oppost[oa]|non ha proposto opposizione)\b"
)


def esito_fase_monitoria(testo: str) -> tuple[str, str] | None:
    """Riconosce gli effetti della sospensione o la richiesta di esecutorietà per mancata opposizione."""
    t = piano(testo)
    numero, ancora, risposta = "", "", ""
    opposizione_esecutiva = _OPPOSIZIONE_ESECUTIVA_ESPLICITA.search(t)
    contestazione_diritto = re.search(
        r"\b(?:diritto (?:del creditore |della parte istante )?(?:a|di) procedere|opposizione all esecuzione|"
        r"(?:art(?:icolo)?\.?\s*|ex )615|"
        r"(?:credito|debito|somma|pretesa|importo)(?: (?:e|era|e stat[oa]))? (?:gia |integralmente )?"
        r"(?:pagat[oa]|saldat[oa]|estint[oa]|versat[oa])|"
        r"(?:ho|ha|abbiamo|hanno) (?:gia |integralmente )?pagato|intervenuto pagamento|"
        r"pagamento gia (?:avvenuto|eseguito|effettuato)|estinzione (?:del debito|del credito|dell obbligazione)"
        r"[^.;!?]{0,40}\bpagamento)\b", t,
    )
    vizi_formali = any(
        not re.search(r"\b(?:non|nessun[oa]|senza) (?:[a-z]+ ){0,5}$", t[:m.start()])
        for m in re.finditer(
            r"\b(?:opposizione agli atti esecutivi|vizi formali|(?:difett\w*|vizi\w*) di forma|"
            r"regolarita formale|forma (?:del precetto|dell atto)|(?:art(?:icolo)?\.?\s*|ex )617)\b", t,
        )
    )
    atto_esecutivo = re.search(r"\b(?:precetto|pignoramento|atto esecutivo|titolo esecutivo)\b", t)
    if opposizione_esecutiva and contestazione_diritto and not vizi_formali:
        numero = "615"
        ancora = "si contesta il diritto della parte istante a procedere ad esecuzione forzata"
        prima = "Prima dell'inizio dell'esecuzione si propone opposizione al precetto con citazione davanti al giudice competente."
        dopo = "A esecuzione iniziata si ricorre al giudice dell'esecuzione, che fissa l'udienza e il termine di notifica."
        if re.search(r"\b(?:solo il precetto|soltanto il precetto|non (?:c e|vi e) (?:ancora )?pignoramento|nessun pignoramento)\b", t):
            fase = prima
        else:
            fase = (f"{prima} {dopo} Per individuare il passaggio applicabile serve sapere "
                    "se il pignoramento è già stato eseguito.")
        risposta = (
            "La contestazione del diritto del creditore a procedere rientra nell'opposizione all'esecuzione "
            f"(art. 615 c.p.c.). {fase}"
        )
    elif atto_esecutivo and vizi_formali and not contestazione_diritto:
        numero = "617"
        ancora = "regolarita formale del titolo esecutivo e del precetto"
        risposta = (
            "La contestazione della regolarità formale dell'atto rientra nell'opposizione agli atti esecutivi (art. 617 c.p.c.). "
            "Prima dell'inizio dell'esecuzione, per i vizi del titolo o del precetto, il termine per notificare "
            "la citazione è di venti giorni dalla notificazione dell'atto contestato. "
            "A esecuzione iniziata si ricorre al giudice dell'esecuzione. "
            "Per individuare la scadenza serve la data dell'atto contestato e sapere se l'esecuzione è già iniziata."
        )
    elif _atto_concorrente_positivo(t) or _MONITORIO_NEGATO.search(t):
        return None
    elif (re.search(r"\bdecreto\b", t) and re.search(r"\b(?:esecuzione provvisoria|provvisoria esecuzione|provvisoriamente esecutiv\w*)\b", t)
            and re.search(r"\bopposizion\w*\b", t)
            and any(_SOSPENSIONE_GIA_DISPOSTA.search(frase)
                    and not re.search(r"\b(?:non|se|qualora|ipotizz\w*|potrebbe|sarebbe)\b", frase)
                    for frase in re.split(r"[.;!?]", t))):
        numero = "649"
        ancora = "sospendere l esecuzione provvisoria del decreto"
        risposta = (
            "La sospensione incide sulla possibilità di procedere esecutivamente nei limiti del provvedimento. "
            "Il giudizio di opposizione prosegue per decidere sul credito e sulla sorte del decreto. "
            "Per capire se la sospensione è integrale o parziale, occorre leggere il dispositivo dell'ordinanza."
        )
    elif (re.search(r"\bdecreto\b", t) and _NESSUNA_OPPOSIZIONE.search(t)
            and re.search(r"\b(?:esecutorieta|dichiar\w* esecutiv\w*|render\w* esecutiv\w*)\b", t)
            and re.search(r"\b(?:scadut\w*|decors\w*|spirat\w*)\b", t)
            and re.search(r"\bnotific(?:a|azione|at\w*)\b", t)):
        numero = "647"
        ancora = "il giudice che ha pronunciato il decreto"
        risposta = (
            "Il ricorrente può chiedere al giudice che ha pronunciato il decreto la dichiarazione di esecutorietà "
            "ai sensi dell'art. 647 c.p.c., documentando la notificazione e la scadenza del termine. "
            "Il giudice ordina di rinnovare la notificazione se risulta o appare probabile che l'intimato "
            "non abbia avuto conoscenza del decreto."
        )
    if not numero and not _DECRETO_INGIUNTIVO.search(t):
        if (_OPPOSIZIONE_INTRODOTTA.search(t)
                and (_TERMINE_DI_OPPOSIZIONE.search(t)
                     or re.search(r"\b(?:deposit\w*|iscrizion\w*|costituir\w*|esecutorieta)\b", t))
                and not (re.search(r"\b(?:se|qualora)\b", t) or _GIUDIZIO_CONCLUSO.search(t))):
            return (
                "L'opposizione risulta già introdotta. Per il prossimo adempimento servono il rito, "
                "la parte assistita e l'atto o provvedimento che fissa la prossima scadenza. "
                "Se la causa è già iscritta e le parti si sono costituite, indica quale atto devi depositare.",
                "",
            )
    if not numero:
        return None
    norma = testo_norma(f"cpc:{numero}")
    if not norma or not norma.vigente or ancora not in piano(norma.testo):
        return f"L'effetto va verificato nell'archivio IUSENTRA all'art. {numero} c.p.c.", ""
    return risposta, numero


_OPPOSIZIONE_ESECUTIVA_ESPLICITA = re.compile(
    r"\b(?:opposizione (?:all esecuzione|agli atti esecutivi|al precetto|al pignoramento)"
    r"|(?:art(?:icolo)?\.?\s*|ex )(?:615|617)\b)\b"
)


def regole_incompatibili_monitorio(testo: str) -> frozenset[str]:
    """Esclude procedimenti diversi quando il quesito identifica quello pertinente."""
    t = piano(testo)
    if _OPPOSIZIONE_ESECUTIVA_ESPLICITA.search(t):
        return frozenset({"mon_opposizione_di", "opposizione_decreto_ingiuntivo"})
    escluse = set()
    if (_DECRETO_INGIUNTIVO.search(t)
            and not re.search(r"\b(?:rito abbreviato|giudizio abbreviato|decreto penale|imputat\w*|pubblico ministero|438 c)\b", t)):
        escluse.add("pen_abbreviato")
    if chiede_termine_opposizione(t):
        escluse.update({"lav_ricorso_414", "decreto_ingiuntivo", "mon_ricorso_credito"})
    return frozenset(escluse)



_RICHIESTA_OPPOSIZIONE = re.compile(r"\b(?:opposizion\w*|oppor(?:mi|ti|ci|vi|si|re|lo))\b")

_TERMINE_DOCUMENTALE_SPECIALE = re.compile(
    r"\btermine(?: di opposizione)?(?: e | e stato | )?(?:abbreviat\w*|accorciat\w*|ridott\w*|"
    r"aumentat\w*|divers\w*|fissat\w* nel decreto)\b|"
    r"\b(?:giudice|decreto|provvedimento)[^.;!?]{0,72}\b(?:abbreviat\w*|accorciat\w*|ridott\w*)\b|"
    r"\b(?:abbreviat\w*|accorciat\w*|ridott\w*)\b[^.;!?]{0,42}\bgiorni\b"
)


def chiede_termine_decreto_non_identificato(testo: str) -> bool:
    t = piano(testo)
    return bool(
        (re.search(r"\bdecreto\b", t)
         or (_RICHIESTA_OPPOSIZIONE.search(t) and re.search(r"\bprovvedimento\b", t) and re.search(_DURATA_GIORNI, t)))
        and not _DECRETO_INGIUNTIVO.search(t)
        and not (_atto_concorrente_positivo(t) or _OPPOSIZIONE_INTRODOTTA.search(t)
                 or _GIUDIZIO_CONCLUSO.search(t) or re.search(r"\bnon (?:e |si tratta di )?(?:un )?decreto\b", t))
        and (_TERMINE_DI_OPPOSIZIONE.search(t) or re.search(_DURATA_GIORNI, t))
        and (_TERMINE_DOCUMENTALE_SPECIALE.search(t)
             or re.search(r"\btermine ordinario\b", t)
             or _RICHIESTA_OPPOSIZIONE.search(t))
    )


def chiede_termine_opposizione(testo: str) -> bool:
    t = piano(testo)
    if (not _ambito_opposizione_monitoria(t)
            or re.search(r"\b(?:opposizione tardiva|opposizione ex (?:art )?650)\b", t)):
        return False
    if _TERMINE_DOCUMENTALE_SPECIALE.search(t):
        return True
    if not _TERMINE_DI_OPPOSIZIONE.search(t):
        return False
    if _RICHIESTA_OPPOSIZIONE.search(t):
        return True
    if (re.search(r"\b(?:termine (?:per|di) (?:la )?notifica|quanto tempo per notificare|644)\b", t)
            or not re.search(r"\b(?:fino a quando|ultimo giorno|entro (?:che|quale) data|scadenza)\b", t)):
        return False
    from ..fatti import leggi_fatti

    return data_notifica_opposizione(leggi_fatti(testo)) is not None


_CREDITORE_OPPOSTO = re.compile(r"\b(?:creditore|creditrice) oppost[oa]\b")
_RICEZIONE_CITAZIONE_OPPOSTO = re.compile(
    r"\b(?:ricevut[oa]|riceve|ricevo|notificat[oa])\b[^.;!?]{0,60}\bcitazione\b"
    r"|\bcitazione\b[^.;!?]{0,60}\b(?:ricevut[oa]|notificat[oa])\b"
)


def opposizione_gia_introdotta(testo: str) -> bool:
    t = piano(testo)
    if not _ambito_opposizione_monitoria(t) or _GIUDIZIO_CONCLUSO.search(t):
        return False
    if any(
        not re.search(r"\bnon\b", m.group())
        and not re.search(r"\b(?:non|se|qualora) (?:mi |ci )?$", t[:m.start()])
        for m in _OPPOSIZIONE_INTRODOTTA.finditer(t)
    ):
        return True
    if not _CREDITORE_OPPOSTO.search(t) or not chiede_costituzione_monitoria(t):
        return False
    return any(
        _RICEZIONE_CITAZIONE_OPPOSTO.search(frase)
        and not re.search(r"\b(?:non|mai|forse|se|qualora|devo ricevere|ipotizz\w*)\b", frase)
        for frase in re.split(r"[.;!?]", t)
    )

_RICHIESTA_COSTITUZIONE = re.compile(
    r"\b(?:costituir[a-z]*|costituit[oaie]|costituzione|comparsa di risposta|memoria di costituzione)\b"
)
_COSTITUZIONE_ESEGUITA = re.compile(
    r"\b(?:(?:sono|si e|siamo) (?:gia )?costituit[oaie]|gia costituit[oaie]|"
    r"comparsa di risposta (?:e gia stata|e stata|gia) depositata)\b"
)


def chiede_costituzione_monitoria(testo: str) -> bool:
    t = piano(testo)
    return bool(_ambito_opposizione_monitoria(t) and not _COSTITUZIONE_ESEGUITA.search(t)
                and any(_RICHIESTA_COSTITUZIONE.search(frase) and _TERMINE_DI_OPPOSIZIONE.search(frase)
                        for frase in re.split(r"[.;!?]", t)))


def _costituzione_opposto(testo: str) -> str:
    from datetime import date

    from lex.risposte_certe import date_nella_domanda
    from ..termini import calcolo_termine, data_breve

    norma = testo_norma("cpc:166")
    ancora = "almeno settanta giorni prima dell udienza di comparizione fissata nell atto di citazione"
    if norma is None or not norma.vigente or ancora not in piano(norma.testo):
        return "Il termine di costituzione richiede la verifica dell'art. 166 c.p.c. nell'archivio IUSENTRA."
    if not re.search(r"\b(?:(?:rito|procedimento|giudizio)(?: e(?: quello)?| segue il)?(?: civile)? ordinario|ordinario di cognizione|cognizione ordinaria)\b", testo):
        return "Per il creditore opposto servono il rito e l'atto o provvedimento che fissa l'udienza."
    rinvii = re.sub(
        r"\bnon (?:e |risulta |sono |e stata |ha subito )?(?:stata )?(?:differit\w*|rinviat\w*|anticipat\w*|rinvi[oi]|differimento|anticipazione)\b",
        "", testo,
    )
    rinvii = re.sub(r"\bnessun (?:provvedimento di )?(?:rinvio|differimento|anticipo)\b", "", rinvii)
    if re.search(r"\b(?:rito del lavoro|locazione|semplificat\w*|differit\w*|rinviat\w*|anticipat\w*|rinvio|differimento|anticipo)\b", rinvii):
        return "Per il creditore opposto servono il rito e l'atto o provvedimento che fissa l'udienza."
    udienze = set()
    for frase in re.split(r"[;!?]|\.(?!\d)", testo):
        if not re.search(r"\bcitazione\b", frase) or not re.search(r"\budienza\b", frase):
            continue
        valori = date_nella_domanda(frase)
        if len(valori) == 1 and not re.search(r"\b(?:notificat\w*|ricevut\w*|redatt\w*)\s+(?:il|del|in data)\b", frase):
            udienze.add(valori[0])
            continue
        for m in re.finditer(
            r"\budienza(?: di (?:prima )?comparizione)? (?:fissata |indicata )?(?:(?:nell atto di |nella )citazione )?"
            r"(?:per il |del |il |in data )?(" + _DATA_NOTIFICA_OPPOSIZIONE + r")\b", frase,
        ):
            udienze.update(date_nella_domanda(m[1]))
    if len(udienze) != 1:
        return "Nel rito ordinario l'art. 166 c.p.c. prevede almeno 70 giorni prima dell'udienza indicata nella citazione. Serve quella data univoca."
    udienza = next(iter(udienze))
    risultato = calcolo_termine("CIV_COSTITUZIONE_CONVENUTO_166", udienza)
    prudenziale = data_breve(date.fromisoformat(risultato["deadline"]))
    legale = data_breve(date.fromisoformat(risultato["legalDeadline"]))
    date_calcolate = f"Termine prudenziale a giorni liberi: {prudenziale}."
    if legale != prudenziale:
        date_calcolate += f" A giorni pieni: {legale}."
    return (f"Per il creditore opposto, la costituzione avviene almeno 70 giorni prima dell'udienza "
            f"indicata nella citazione del {data_breve(udienza)} (art. 166 c.p.c.). {date_calcolate}")


def testo_giudizio_opposizione(testo: str) -> str:
    from ..lato import ATTIVO, PASSIVO, lato_dichiarato

    lato = lato_dichiarato(testo, "monitorio")
    t = piano(testo)
    if lato not in {ATTIVO, PASSIVO}:
        if re.search(r"\b(?:(?:creditore|creditrice) oppost[oa]|come (?:creditore|creditrice))\b", t):
            lato = ATTIVO
        elif re.search(r"\b(?:debitor[ea] opponent[ea]|intimat[oa] opponent[ea])\b", t):
            lato = PASSIVO
    if lato == ATTIVO and chiede_costituzione_monitoria(t):
        return "L'opposizione risulta già introdotta. " + _costituzione_opposto(t)
    parte = {
        ATTIVO: "Per il creditore opposto, controlla il termine per costituirsi in base al rito e all'atto ricevuto. ",
        PASSIVO: "Per il debitore opponente, controlla lo stato del giudizio e gli adempimenti successivi. ",
    }.get(lato, "Indica se assisti il creditore opposto o il debitore opponente. ")
    return ("L'opposizione risulta già introdotta. Il giudizio prosegue secondo il rito applicabile "
            "davanti al giudice adito (art. 645 c.p.c.). " + parte
            + "Per individuare la prossima scadenza servono l'atto introduttivo, il rito e l'eventuale provvedimento che fissa l'udienza.")


def riconosci_opposizione_di(c: Comprensione, f: Fatti) -> int:
    if not _ambito_opposizione_monitoria(piano(f.testo)):
        return 0
    return 5 if c.atto == "opposizione a decreto ingiuntivo" or (
        re.search(r"opposizion", piano(f.testo)) and re.search(r"decreto ingiuntivo n\.", piano(f.testo))) else 0


_UNITA = ("", "uno", "due", "tre", "quattro", "cinque", "sei", "sette", "otto", "nove")
_DECINE = {20: "venti", 30: "trenta", 40: "quaranta", 50: "cinquanta", 60: "sessanta",
           70: "settanta", 80: "ottanta", 90: "novanta"}
_GIORNI_IN_LETTERE = {
    "dieci": 10, "undici": 11, "dodici": 12, "tredici": 13, "quattordici": 14,
    "quindici": 15, "sedici": 16, "diciassette": 17, "diciotto": 18, "diciannove": 19,
    **{(nome[:-1] if u in (1, 8) else nome) + unita: decina + u
       for decina, nome in _DECINE.items() for u, unita in enumerate(_UNITA)},
}
_GIORNI_IN_LETTERE.update({"cento" + nome: 100 + v for nome, v in _GIORNI_IN_LETTERE.items() if v <= 20})
_GIORNI_IN_LETTERE.update({"cento" + nome: 100 + v for v, nome in enumerate(_UNITA)})

_DURATA_GIORNI = r"(\d{1,3}|" + "|".join(_GIORNI_IN_LETTERE) + r")\s+giorni\b"
_TERMINE_DECRETO = re.compile(
    r"\b(?:termine (?:per (?:l )?opposizione )?(?:fissato|assegnato|indicato|ridotto|aumentato|stabilito|concesso)"
    r"(?: (?:nel|dal) (?:decreto|provvedimento|dispositivo))?|(?:il )?(?:decreto|provvedimento|dispositivo)[^.;!?]{0,40}?(?:fissa|assegna|indica|stabilisce|concede|prescrive|prevede|riduce|aumenta|accorda|attribuisce)"
    r"(?: (?:all intimat[oa]|al debitore))?(?: (?:un|il) termine)?|termine (?:nel|del) decreto"
    r"|giudice (?:ha )?(?:fissato|assegnato|indicato) (?:nel decreto )?(?:un|il) termine)"
    r"\s*(?:(?:e pari a|pari a|a|di|e)\s+|[:=]\s*)?" + _DURATA_GIORNI
)
_CLAUSOLA_DI_OPPOSIZIONE = re.compile(
    r"\b(?:nel|sul) (?:decreto|provvedimento|dispositivo)(?: (?:leggo|si legge|e scritto|e indicato))?"
    r"\s*:?\s*[«\"']?entro " + _DURATA_GIORNI +
    r"[^.;!?]{0,55}\b(?:opposizione|oppors[ia])\b"
)
_DURATA_OPPOSIZIONE_NEL_DECRETO = re.compile(
    r"\b(?:nel|dal|sul) (?:decreto|provvedimento|dispositivo)[^.;!?]{0,48}?"
    r"(?:per (?:l )?opposizione|per opporsi)[^.;!?\d]{0,18}" + _DURATA_GIORNI
)
_TERMINE_OPPOSIZIONE_NEL_DISPOSITIVO = re.compile(
    r"\b(?:decreto|provvedimento|dispositivo)[^.;!?]{0,65}"
    r"\b(?:opposizione|opporre|oppors[ia])\b[^.;!?]{0,55}?"
    r"\b(?:entro (?:il termine di )?|nel termine di |nel limite di )"
    + _DURATA_GIORNI
)
_TERMINE_ACCORDATO_DAL_GIUDICE = re.compile(
    r"\b(?:il )?giudice (?:ha )?(?:concesso|assegnato|fissato|accordato|stabilito|"
    r"concede|assegna|fissa|accorda|stabilisce)(?: (?:all intimat[oa]|al debitore))?"
    r"(?: (?:un|il) termine (?:di|pari a))?\s+" + _DURATA_GIORNI +
    r" (?:per|ai fini di) (?:proporre (?:l )?opposizione|oppors[ia]|l opposizione)\b"
)
_CLAUSOLA_TRASCRITTA_DI_OPPOSIZIONE = re.compile(
    r"\b(?:decreto|provvedimento|dispositivo)[^.;!?]{0,80}"
    r"[«\"](?:[^.;!?]{0,45})?\bentro (?:il termine di )?" + _DURATA_GIORNI +
    r"[^.;!?]{0,75}\b(?:opposizione|oppors[ia])\b"
)
_TERMINE_DI_PAGAMENTO_INGIUNTO = re.compile(
    r"\bingiunge (?:il pagamento|di pagare|di consegnare)"
    r"(?:[^.;!?]|\.(?=\d)){0,135}?\bentro (?:il termine di )?" + _DURATA_GIORNI
)
_DUBBIO_TERMINE_DECRETO = re.compile(
    r"termine (?:e |e stato )?(?:abbreviat|accorciat|ridott|aumentat|diverso|fissat|assegnat|indicat)|"
    r"(?:decreto|provvedimento|dispositivo)[^.;!?]{0,40}?(?:fissa|assegna|indica|stabilisce|concede|prescrive|prevede|riduce|aumenta|accorda|attribuisce)|"
    r"\b(?:termine|opposizione|opporsi)[^.;!?]{0,28}?\b(?:entro|di|in) (?:\d{1,3}|[a-z]{3,20}) giorni\b|"
    r"\b(?:decreto|provvedimento|dispositivo)[^.;!?]{0,70}\b(?:termine|opposizione|opporsi)[^.;!?]{0,70}\bgiorni\b|"
    r"\b(?:decreto|provvedimento|dispositivo)[^.;!?]{0,70}\bgiorni\b[^.;!?]{0,45}\b(?:opposizione|opporsi)\b"
)


def _numero_giorni(valore: str) -> int:
    return int(valore) if valore.isdigit() else _GIORNI_IN_LETTERE[valore]


def parametri_opposizione() -> dict[str, tuple[int, int, int]] | None:
    """Termini ordinari e limiti per residenza letti dall'art. 641 archiviato."""
    norma = testo_norma("cpc:641")
    if norma is None or not norma.vigente:
        return None
    testo = piano(norma.testo)
    numero = _DURATA_GIORNI.removesuffix(r"\s+giorni\b") + r"\b"
    formule = {
        "italia": (
            r"nel termine di " + _DURATA_GIORNI + r"[^.]{0,95}nello stesso termine",
            r"ridotto sino a " + _DURATA_GIORNI + r" oppure aumentato a " + numero,
        ),
        "ue": (
            r"altri stati dell unione europea,? il termine e di " + _DURATA_GIORNI,
            r"puo essere ridotto fino a " + _DURATA_GIORNI,
        ),
        "extra_ue": (
            r"risiede in altri stati,? il termine e di " + _DURATA_GIORNI,
            r",? comunque,? non puo essere inferiore a " + numero + r" ne superiore a " + numero,
        ),
    }
    regole = {}
    for area, (base, limiti) in formule.items():
        corrispondenza = re.search(base, testo)
        if corrispondenza is None:
            return None
        if area == "italia":
            intervallo = re.search(limiti, testo)
        else:
            intervallo = re.match(r" e\s*" + limiti, testo[corrispondenza.end():])
        if intervallo is None:
            return None
        ordinario = _numero_giorni(corrispondenza[1])
        minimo = _numero_giorni(intervallo[1])
        massimo = _numero_giorni(intervallo[2]) if intervallo.lastindex == 2 else ordinario
        if not 0 < minimo <= ordinario <= massimo:
            return None
        regole[area] = ordinario, minimo, massimo
    return regole


_RESIDENZA_DICHIARATA = re.compile(
    r"\b(?:(?P<soggetto>intimat[oa]|debitore|debitrice|ingiunt[oa]|creditore|creditrice|ricorrente) )?"
    r"(?:(?:e )?residente|risied[eo]|(?:ha )?residenza(?: e| stabilita)?|vivo)"
    r"(?:\s*[:=]\s*|\s+)(?:in |a |nel |nello |negli |nel territorio di )?"
)
_RESIDENZA_INCERTA = re.compile(
    r"\b(?:all estero|extra ue|extraue|altro stato|fuori (?:dall ue|dall italia))\b|"
    r"\b(?:risied|residenz)\w*"
)
_AREA_RESIDENZA = {
    "italia": r"italia\b",
    "ue": r"(?:un altro stato (?:dell unione europea|ue)|(?:unione europea|ue)|"
          r"un paese (?:dell unione europea|ue)|austria|belgio|bulgaria|cipro|croazia|"
          r"danimarca|estonia|finlandia|francia|germania|grecia|irlanda|lettonia|"
          r"lituania|lussemburgo|malta|paesi bassi|polonia|portogallo|repubblica ceca|"
          r"cechia|romania|slovacchia|slovenia|spagna|svezia|ungheria)\b",
    "extra_ue": r"(?:un (?:paese|altro stato|paese al) )?(?:extra ?ue|fuori dall (?:unione europea|ue)|"
                r"regno unito|svizzera|stati uniti|canada)\b",
}


def area_residenza_opposizione(testo: str) -> str | None:
    from ..lato import ATTIVO, lato_dichiarato

    testo = piano(testo)
    creditore = lato_dichiarato(testo, "monitorio") == ATTIVO or bool(re.search(r"\bcome creditor[a-z]*\b", testo))
    aree = set()
    for match in _RESIDENZA_DICHIARATA.finditer(testo):
        soggetto = match["soggetto"] or ""
        if soggetto.startswith("credit") or soggetto == "ricorrente":
            continue
        if not soggetto and creditore:
            continue
        luogo = testo[match.end():]
        area = next((area for area, formula in _AREA_RESIDENZA.items() if re.match(formula, luogo)), None)
        if area is None:
            from pct.territorio_italia import territorio_db_path, verifica_comune_italiano

            comune = re.match(r"([a-z][a-z -]{1,39}?)(?:\s*\(([a-z]{2})\))?(?=[,.;!?]|$)", luogo)
            if comune and territorio_db_path().is_file():
                esito = verifica_comune_italiano(comune[1], comune[2] or "")
                if esito["stato"] == "concordante":
                    area = "italia"
        aree.add(area)
    return next(iter(aree)) if len(aree) == 1 else None


def giorni_opposizione(testo: str) -> tuple[int | None, bool]:
    """Usa il decreto o il termine ordinario applicabile alla residenza indicata."""
    regole = parametri_opposizione()
    if regole is None:
        return None, False
    testo = piano(testo)
    area = area_residenza_opposizione(testo)
    ordinario, minimo, massimo = regole[area or "italia"]
    espressioni = [
        m.group(1)
        for formula in (_TERMINE_DECRETO, _CLAUSOLA_DI_OPPOSIZIONE, _DURATA_OPPOSIZIONE_NEL_DECRETO,
                        _TERMINE_OPPOSIZIONE_NEL_DISPOSITIVO, _TERMINE_ACCORDATO_DAL_GIUDICE,
                        _CLAUSOLA_TRASCRITTA_DI_OPPOSIZIONE, _TERMINE_DI_PAGAMENTO_INGIUNTO)
        for m in formula.finditer(testo)
        if not re.search(r"\bnon\b", m.group())
    ]
    valori = {_numero_giorni(v) for v in espressioni}
    if len(valori) == 1 and minimo <= (giorni := next(iter(valori))) <= massimo:
        return giorni, True
    if (valori or re.search(_DURATA_GIORNI, testo) or _TERMINE_DOCUMENTALE_SPECIALE.search(testo)
            or _DUBBIO_TERMINE_DECRETO.search(testo)
            or (area is None and _RESIDENZA_INCERTA.search(testo))):
        return None, False
    return ordinario, False


_DATA_NOTIFICA_OPPOSIZIONE = (
    r"(?:\d{4}-\d{1,2}-\d{1,2}|\d{1,2}[./-]\d{1,2}[./-]\d{4}"
    r"|\d{1,2} (?:gennaio|febbraio|marzo|aprile|maggio|giugno|luglio|agosto|"
    r"settembre|ottobre|novembre|dicembre) \d{4})"
)
_OGGETTO_NOTIFICA_MONITORIA = r"(?:decreto(?: ingiuntivo)?|ingiunzione)(?: n\. ?[0-9]+(?:/[0-9]+)?)?"
_QUALIFICA_NOTIFICA = r"(?:rituale|valida|validamente|ritualmente)"
_DESTINATARIO_NOTIFICA = (
    r"(?:al destinatario|all intimat[oa]|al debitore|alla debitrice|per il destinatario|"
    r"per l intimat[oa]|per il debitore|per la debitrice)"
)
_PERFEZIONAMENTO = r"(?:(?:si e |e (?:stata )?)?(?:avvenuta|perfezionata|eseguita)|si perfeziona)"
_OGGETTO_DELLA_NOTIFICA = (
    r"(?:del (?:ricorso e del )?decreto(?: ingiuntivo)?|dell ingiunzione)"
)
_NOTIFICA_OPPOSIZIONE = (
    _OGGETTO_NOTIFICA_MONITORIA + r"[^.;!?0-9]{0,50}notificat[a-z]*"
    r"|notificat[a-z]*[^.;!?0-9]{0,100}" + _OGGETTO_NOTIFICA_MONITORIA +
    r"|notific(?:a|azione)(?: " + _QUALIFICA_NOTIFICA + r")? " + _OGGETTO_DELLA_NOTIFICA
    + r"(?:(?: " + _QUALIFICA_NOTIFICA + r")?(?: " + _PERFEZIONAMENTO + r")?)"
)
_NOTIFICA_DESTINATARIO = re.compile(
    r"\b(?:notific(?:a|azione)(?: " + _QUALIFICA_NOTIFICA + r")?(?: " + _OGGETTO_DELLA_NOTIFICA + r")? "
    + _DESTINATARIO_NOTIFICA + r"(?: " + _PERFEZIONAMENTO + r")?"
    r"|notific(?:a|azione)(?: " + _OGGETTO_DELLA_NOTIFICA + r")? " + _PERFEZIONAMENTO + r" "
    + _DESTINATARIO_NOTIFICA +
    r"|(?:mi|ci) e stat[oa] notificat[oa] (?:il|un|l )?" + _OGGETTO_NOTIFICA_MONITORIA +
    r"|(?:ho|abbiamo|ha|hanno) ricevuto (?:la notific(?:a|azione)(?: " + _QUALIFICA_NOTIFICA + r")? del "
    r"|per notifica il )" + _OGGETTO_NOTIFICA_MONITORIA +
    r")\s*(?::\s*)?(?:il |in data |del |in data del )?(" + _DATA_NOTIFICA_OPPOSIZIONE + r")\b"
)
_DATA_DOPO_NOTIFICA = re.compile(
    r"\s*(?::\s*)?(?:(?:" + _QUALIFICA_NOTIFICA + r"|a mezzo pec|via pec|a mani|"
    + _DESTINATARIO_NOTIFICA + r") ){0,3}(?:il |in data |del )?(" + _DATA_NOTIFICA_OPPOSIZIONE + r")\b"
)
_DATA_AL_DESTINATARIO = re.compile(
    r"\s+(?:a |al |alla |all |ai |alle )[^0-9.;!?:]{1,48}?\s+(?:il |in data |del )("
    + _DATA_NOTIFICA_OPPOSIZIONE + r")\b"
)
_DATA_PRIMA_NOTIFICA = re.compile(
    r"(?:^|\b(?:il|in data) )(" + _DATA_NOTIFICA_OPPOSIZIONE +
    r")(?:\s*[-–:]\s*|[, ]+)(?:(?:mi|ci) (?:hanno |e stat[oa] )?|e stat[oa] |si e |viene )?$"
)


_NOTIFICA_QUALIFICATA = re.compile(
    r"\b(?:notific(?:a|azione|at[a-z]*)|ricevut[oa])\b[^.;!?]{0,85}"
    r"\b(?:ritual\w*|valid\w*|perfezionat[ao]|destinatario|a me|al debitore)\b"
    r"|\b(?:ritual\w*|valid\w*|perfezionat[ao])\b[^.;!?]{0,42}\bnotific(?:a|azione|at[a-z]*)\b"
)
_ATTI_E_DATE_CONCORRENTI = re.compile(
    r"\b(?:emess\w*|deposit\w*|pronunciat\w*|pubblicat\w*|non|mai|forse|"
    r"ipotizz\w*|quando|se|notificante|mittente|precetto|pignoramento|udienza|opposizione notificata|"
    r"ricorso per decreto)\b"
)


def _data_di_notifica_qualificata(frase: str):
    """Collega una data unica a una notifica descritta nella stessa clausola."""
    from lex.risposte_certe import date_nella_domanda

    date = set()
    for clausola in re.split(r"[;!?]|\.(?!\d)", frase):
        if (not _DECRETO_INGIUNTIVO.search(clausola) or not _NOTIFICA_QUALIFICATA.search(clausola)
                or _ATTI_E_DATE_CONCORRENTI.search(clausola)):
            continue
        valori = date_nella_domanda(clausola)
        if len(valori) == 1:
            date.add(valori[0])
    return date


def data_notifica_opposizione(f: Fatti):
    from lex.risposte_certe import date_nella_domanda
    from .strumenti import frasi

    esplicite, generiche, qualificate = set(), set(), set()
    for frase in frasi(f):
        t = piano(frase)
        qualificate.update(_data_di_notifica_qualificata(t))
        for m in _NOTIFICA_DESTINATARIO.finditer(t):
            if not re.search(r"\bnon (?:ancora |e |mai |stata |stato |risulta |risultava |pare )*$", t[:m.start()]):
                esplicite.update(date_nella_domanda(m[1]))
        for m in re.finditer(_NOTIFICA_OPPOSIZIONE, t):
            prima, dopo = t[:m.start()], t[m.end():]
            if (re.search(r"\bnon\b", m.group())
                    or re.search(r"\bnon (?:ancora |e |mai |stata |stato |risulta |risultava |pare )*$", prima)
                    or re.match(r"\s+(?:non\b|(?:per il|al) notificante\b)", dopo)):
                continue
            legame = (_DATA_DOPO_NOTIFICA.match(dopo) or _DATA_AL_DESTINATARIO.match(dopo)
                      or _DATA_PRIMA_NOTIFICA.search(prima))
            if legame:
                generiche.update(date_nella_domanda(legame[1]))
    date = esplicite or (generiche | qualificate)
    return next(iter(date)) if len(date) == 1 else None


def aggiungi_scadenza_opposizione(a: Analisi, _c: Comprensione, f: Fatti) -> None:
    from ..lato import ATTIVO, lato_dichiarato
    from ..termini import data_breve, termine_giorni

    testo = piano(f.testo)
    if lato_dichiarato(f.testo, "monitorio") == ATTIVO or re.search(r"\bcome creditor[a-z]*\b", testo):
        a.capito = ["Richiesta sul termine di opposizione del debitore, dal lato del creditore."]
        a.rimedio = ""

    notifica = data_notifica_opposizione(f)
    giorni, esplicito = giorni_opposizione(f.testo)
    area = area_residenza_opposizione(testo)
    if giorni is None:
        if parametri_opposizione() is None:
            a.dubbi.append("Il termine non è calcolabile perché l'art. 641 c.p.c. non è verificabile nell'archivio locale.")
            return
        a.dati_mancanti.append("numero di giorni esattamente indicato nel decreto")
        if area is None:
            a.dati_mancanti.append("residenza dell'intimato")
    if notifica is None:
        a.dati_mancanti.append("data univoca di perfezionamento della notificazione del decreto per il destinatario")
    if notifica is None or giorni is None:
        return
    limite = termine_giorni(notifica, giorni, sospensione_feriale=not _CREDITO_DI_LAVORO_RE.search(testo))
    descrizione = {"italia": "in Italia", "ue": "in un altro Stato UE", "extra_ue": "fuori dall’UE"}
    if esplicito:
        base = "termine indicato nel decreto"
    elif area:
        base = f"termine ordinario per residenza {descrizione[area]}, da verificare sul decreto"
    else:
        base = "ipotesi di residenza in Italia e termine ordinario, da verificare sul decreto"
    a.termini.append(Punto(
        f"Dal {data_breve(notifica)}, {giorni} giorni ({base}): {data_breve(limite)}.",
        [Rif("cpc:641", "nello stesso termine")],
    ))
    if limite >= f.oggi:
        a.avvertenze.append(
            "Se questa è la scadenza applicabile e il termine è ancora aperto, si usa l'opposizione ordinaria. "
            "L'opposizione tardiva (art. 650 c.p.c.) presuppone che il termine ordinario sia trascorso."
        )


_CREDITO_DI_LAVORO_RE = re.compile(_CREDITO_DI_LAVORO + r"|previdenza|rito del lavoro")


def analizza_opposizione_di(c: Comprensione, f: Fatti) -> Analisi:
    from ..termini import termine_anni
    from .strumenti import date_in, forma

    t = piano(f.testo)
    a = Analisi("opposizione_decreto_ingiuntivo", "monitorio", modello="MON_011", forma=forma(c))
    m_not = re.search(r"(\d{1,2}/\d{1,2}/\d{4})\s*-\s*viene notificato[^.]{0,80}decreto ingiuntivo", t) or re.search(
        r"decreto ingiuntivo[^.]{0,80}notificat\w*[^.]{0,20}(\d{1,2}/\d{1,2}/\d{4})", t)
    notifica = date_in(m_not.group(1))[0] if m_not else None
    m_uff = re.search(r"del (tribunale di [a-z]+)", t)
    ufficio = m_uff.group(1).title() if m_uff else "ufficio che ha emesso il decreto"
    fatture = [(m.group(2), date_in(m.group(1))[0], float(m.group(3).replace(".", "")))
               for m in re.finditer(r"(\d{1,2}/\d{1,2}/\d{4})\s*-(?:(?!\d{1,2}/\d{1,2}/\d{4}).){0,160}?fattura n\.\s*(\d+) di euro ([\d.]+)", t)]
    scadenze = {m.group(1): date_in(m.group(2))[0] for m in re.finditer(r"fattura n\.\s*(\d+)(?:(?!\d{1,2}/\d{1,2}/\d{4}).){0,120}?scadenz\w*[^0-9]{0,20}(\d{1,2}/\d{1,2}/\d{4})", t)}
    m_ing = re.search(r"ingiunge il pagamento di euro ([\d.]+)|per euro ([\d.]+) \(fatture", t)
    ingiunto = float((m_ing.group(1) or m_ing.group(2)).replace(".", "")) if m_ing else sum(v for *_, v in fatture)
    m_pag = re.search(r"paga a [^.]{0,40}?euro ([\d.]+)[^.]{0,80}?fattura n\.\s*(\d+)", t)
    deposito = (date_in((re.search(r"(\d{1,2}/\d{1,2}/\d{4})\s*-[^.]{0,40}deposita ricorso", t) or [None, ""])[1] or "") or [None])[0]
    # Art. 645 c.p.c. dopo il d.lgs. 164/2024: «atto introduttivo», giudizio secondo le norme del processo di cognizione
    # applicabile. La citazione è la forma del solo rito ordinario; nel rito del lavoro e delle locazioni serve il ricorso.
    a.rimedio = ("opposizione a decreto ingiuntivo con l'atto introduttivo del rito applicabile: citazione nel rito ordinario, "
                 "ricorso nel rito del lavoro e delle locazioni (artt. 641 e 645 c.p.c.)")
    a.giudice = ufficio
    a.inquadramento = [
        Punto("L'opposizione si propone nel termine indicato nel decreto davanti all'ufficio giudiziario al quale "
              "appartiene il giudice che ha emesso il decreto, con l'atto introduttivo del rito che regola la causa: citazione "
              "nel rito ordinario; ricorso, da depositare entro lo stesso termine, nel rito del lavoro e in quello delle "
              "locazioni.",
              [Rif("cpc:641", "nello stesso termine"), Rif("cpc:645", "ufficio giudiziario al quale appartiene il giudice"),
               Rif("cpc:645", "il giudizio si svolge secondo le norme del processo di cognizione davanti al giudice adito")]),
    ]
    prescritte = []
    # La prescrizione si interrompe con la notificazione dell'atto che inizia il giudizio (art. 2943, comma 1, c.c.):
    # per il monitorio conta la notifica di ricorso e decreto, non il deposito del ricorso.
    interruzione = notifica or deposito
    for n, d, v in fatture:
        sc = scadenze.get(n)
        if sc and interruzione and termine_anni(sc, 10) < interruzione and re.search(r"mai chiesto per iscritto|mai riconosciut", t):
            prescritte.append((n, sc, v))
            a.inquadramento.append(Punto(
                f"La fattura n. {n} ({euro(v)}) scadeva il {sc.strftime('%d/%m/%Y')}: la prescrizione decorre dal giorno in cui "
                f"il diritto può essere fatto valere e il termine ordinario è di dieci anni, maturati il "
                f"{termine_anni(sc, 10).strftime('%d/%m/%Y')}, prima della "
                + ("notificazione del ricorso e del decreto" if notifica else "proposizione del ricorso (data della notifica da verificare)")
                + ", che è l'atto interruttivo, e senza altri atti interruttivi: si eccepisce la prescrizione.",
                [Rif("cc:2935", "dal giorno in cui il diritto puo essere fatto valere"), Rif("cc:2946", "dieci anni"),
                 Rif("cc:2943", "notificazione dell'atto con il quale si inizia un giudizio")]))
    pagato = None
    if m_pag:
        pagato = (float(m_pag.group(1).replace(".", "")), m_pag.group(2))
        a.inquadramento.append(Punto(
            f"Chi ha più debiti verso la stessa persona può dichiarare, quando paga, quale intende soddisfare: il pagamento di "
            f"{euro(pagato[0])} va imputato alla fattura n. {pagato[1]}, come da causale.", [Rif("cc:1193", "dichiarare")]))
    aggiungi_scadenza_opposizione(a, c, f)
    dovuto = ingiunto - sum(v for *_, v in prescritte) - (pagato[0] if pagato else 0)
    if m_ing or fatture:
        a.conclusione = [Punto(f"Somma ingiunta {euro(ingiunto)}; non dovuti {euro(ingiunto - dovuto)}"
                               + (" (fattura prescritta e pagamento)" if prescritte and pagato else "") +
                               f"; somma effettivamente dovuta in linea capitale {euro(dovuto)}. Chiedere la revoca del decreto e "
                               "l'accertamento della minor somma, senza contestare le forniture non contestabili.",
                               [Rif("cpc:645", "ufficio giudiziario al quale appartiene il giudice")])]
    else:
        a.dati_mancanti.append("importo risultante dal decreto e documentazione dei singoli crediti contestati")
    a.procedibilita = [Punto("La negoziazione assistita non si applica ai procedimenti per ingiunzione, inclusa "
                             "l'opposizione; la mediazione, se la materia la richiede, non si applica fino alla pronuncia sulle "
                             "istanze di provvisoria esecuzione.", [Rif("dl132:3", "procedimenti per ingiunzione, inclusa l'opposizione"),
                                                                   Rif("dlgs28:5", "procedimenti per ingiunzione, inclusa l'opposizione")])]
    a.dati_mancanti += ["codici fiscali e PEC delle parti", "data dell'udienza nel rispetto dei termini a comparire"]
    if c.tipo == "redazione" and (m_ing or fatture):
        from ..bozze import ricorso_generico

        a.bozza = ricorso_generico(
            "Atto di citazione in opposizione a decreto ingiuntivo (artt. 641 e 645 c.p.c.)", ufficio.upper(), f,
            "revoca del decreto ingiuntivo e accertamento della minor somma dovuta",
            ["Tempestività da verificare sul termine indicato nel decreto e sulla notificazione. Opposizione davanti all'ufficio che ha emesso il decreto (artt. 641 e "
             "645 c.p.c.).", "Prescrizione decennale della fattura scaduta da oltre dieci anni (artt. 2935 e 2946 c.c.).",
             "Pagamento parziale imputato dal debitore alla fattura indicata in causale (art. 1193 c.c.).",
             f"Somma dovuta in linea capitale: {euro(dovuto)}."],
            "revocare il decreto ingiuntivo; dichiarare prescritto il credito della fattura indicata e parzialmente estinto per "
            f"pagamento quello della fattura saldata in parte; accertare che l'opponente deve la sola somma di {euro(dovuto)}; "
            "con vittoria di spese.", "decreto notificato, fatture, contabile del bonifico.",
            "artt. 163, 641 e 645 c.p.c.")
    return a
