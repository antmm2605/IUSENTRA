"""Domande di precisazione: quando un'impugnazione può essere civile o penale e il testo non dice quale, Lex non indovina.

Termini, giudice e forma dell'appello o del ricorso per cassazione cambiano del tutto fra processo civile (artt. 325, 327,
339 ss. e 360 ss. c.p.c.) e processo penale (artt. 585, 593 ss. e 606 ss. c.p.p.): una risposta sulla materia sbagliata
darebbe un termine sbagliato. Si chiede quindi di scegliere fra due domande complete, già pronte da rimandare.
"""
from __future__ import annotations

import re

from .norme import piano

# Si chiede solo per l'impugnazione di una sentenza (appello, cassazione, sentenza o condanna impugnata): l'impugnazione di
# atti amministrativi, rinunce o provvedimenti del giudice civile ha già la sua materia.
_IMPUGNAZIONE = r"\bappell|cassazione|\bimpugn\w*[^.?]{0,40}(?:sentenz|condann)|(?:sentenz|condann)[^.?]{0,80}\bimpugn"
_CIVILE = (r"\bc\.c\b|codice civile|cpc\b|codice di procedura civile|civil|\battor|\bconvenut|citazion|c\.p\.c|giudice di pace|decreto ingiuntiv|\blavor|previdenz|tributar|\btar\b|"
           r"consiglio di stato|amministrativ|contratt|risarciment|condanna\w* (?:al|a) (?:pagare|pagamento|risarcire|rilasciare)|"
           r"sfratt|locazion|condomin|separazion|divorzi|precett|esecuzion|cartella|\beuro\b|€|caparra|credit|debit|fattur|"
           r"societ|eredit|testament|famiglia|figli|immobil|danni|assicura|consumator|banca|mutuo|tribunale civile|corte d appello civile|"
           # La sentenza «notificata» o «pubblicata» è il lessico dei termini civili (artt. 325 e 327 c.p.c.); nel processo
           # penale il termine decorre dal deposito o dalla lettura.
           r"sentenz\w*[^.?]{0,40}(?:notificat|pubblicat)|(?:notificat|pubblicat)\w*[^.?]{0,20}sentenz|"
           r"\bavvis|autotutela|accertament|\bimu\b|\btari\b|\biva\b|irpef|dopo la notifica|revocazion|opposizione di terzo|"
           r"regolamento di competenza|licenzia|dimission|protezione (?:internazionale|sussidiaria|speciale)|rifugiat|asilo|"
           r"permesso di soggiorno|espulsion|"
           r"verbale|sanzione amministrativ|ordinanza[- ]ingiunzion|delibera|lodo|provvediment\w* (?:amministrativ|del comune|della regione)")
_PENALE = (r"\bc\.p\.(?!c)|\bc\.p\b(?!\.c)|\bcp\b|\bcpp\b|codice penale|penal|imputat|\breat|pubblico ministero|\bpm\b|\bgip\b|\bgup\b|querel|c\.p\.p|\bpena\b|reclusion|\barrest|assolt|"
           r"assoluzion|patteggiament|parte civile|indagat|procura della repubblica|dibattiment|abbreviat|riesame|custodia|multa|"
           r"ammenda|furto|truffa|lesion|omicidi|rapina|spaccio|stupefacent|appropriazione|ricettazion|bancarotta|diffamazion|"
           r"corte d assise|tribunale di sorveglianza|esecuzione della pena|carcer|domiciliar|messa alla prova")


def impugnazione_generica(domanda: str) -> bool:
    """Una decisione senza estremi o materia non identifica un rimedio processuale."""
    t = piano(domanda).strip()
    if re.search(r"\bmi e arrivat[oa] (?:una decisione|una sentenza|un provvedimento)\b", t) and re.search(
        r"\b(?:che|quale) ricorso posso fare\b", t,
    ) and not re.search(r"\b(?:civile|penale|tributari\w*|amministrativ\w*|disciplinar\w*|licenziament\w*)\b", t):
        return True
    return re.fullmatch(
        r"(?:(?:ho|abbiamo) ricevuto (?:una decisione|una sentenza|un provvedimento)[,;:]? "
        r"(?:(?:e )?(?:vorrei|vogliamo) impugnarl[oa]|(?:come|quando|entro quando) (?:posso )?impugnarl[oa])"
        r"(?:[,:;] (?:quali possibilita ho|che cosa posso fare|cosa posso fare|entro quando))?|"
        r"(?:come|entro quando) (?:posso )?impugnare (?:una decisione|una sentenza|un provvedimento))[?.!]*",
        t,
    ) is not None


def solo_termini_in_generale(domanda: str) -> bool:
    """«Quali sono i termini per il ricorso in cassazione?»: nessun caso e nessuna data. Un collega dice subito i termini
    del processo civile e di quello penale (materia_domande_frequenti.py), senza far scegliere (prova del 26/12/2026)."""
    from ..ambito_domande import termine_di_legge

    t = piano(domanda)
    return termine_di_legge(domanda) and bool(re.search(r"\bappell|cassazion", t)) and not re.search(
        r"\d|notificat|pubblicat|depositat|sentenz|ordinanz|prepar|redig|scriv|motiv|incidental", t)


def materia_da_chiarire(domanda: str) -> list[str] | None:
    """Le due domande complete fra cui scegliere, se l'impugnazione non indica la materia; altrimenti None."""
    t = piano(domanda)
    # «Corte d'appello» che ha deciso non è una domanda di appello.
    # Si chiede quando la risposta cambia davvero fra i due processi: termini, motivi o redazione dell'impugnazione.
    if not re.search(r"entro|termin|quando|tempi|giorni|scade|prepar|redig|scriv|motiv|come (?:si |la |lo )?(?:propon|impugn)", t):
        return None
    if not re.search(_IMPUGNAZIONE, re.sub(r"(?:corte|sentenz\w*|giudizio|grado|giudice) d ?appello", "", t)) or re.search(_CIVILE, t) or re.search(_PENALE, t):
        return None
    if solo_termini_in_generale(domanda):
        return None
    base = domanda.strip()
    return [f"{base} (procedimento civile)", f"{base} (procedimento penale)"]


def testo_chiarimento(scelte: list[str]) -> str:
    return ("**Serve una precisazione**\n"
            "- La domanda riguarda un'impugnazione, ma non dice se il procedimento è civile o penale. Termini, giudice e "
            "forma cambiano del tutto fra i due processi: per non darti un termine sbagliato, ti chiedo di scegliere.\n\n"
            "**Scegli una delle due domande e rimandala**\n"
            f"1. {scelte[0]}\n"
            f"2. {scelte[1]}")


def testo_chiarimento_lato(scelte: list[str]) -> str:
    return ("**Serve una precisazione**\n"
            "- Lo stesso atto apre strade opposte secondo la parte che assisti: chi agisce ha i suoi passi e i suoi termini, "
            "chi lo subisce ha le opposizioni con termini diversi e spesso brevi. Per non darti lo strumento dell'altra "
            "parte, ti chiedo chi assisti.\n\n"
            "**Scegli una delle due domande e rimandala**\n"
            f"1. {scelte[0]}\n"
            f"2. {scelte[1]}")


def testo_chiarimento_strumento(scelte: list[str], nomi: list[str], motivo: str = "", nota: str = "") -> str:
    """``nota``: una riga in più che vale comunque scelga l'avvocato (per esempio la querela e il suo termine)."""
    righe = "\n".join(f"{k}. {s}" for k, s in enumerate(scelte, 1))
    perche = (f"\n- Perché lo chiedo: {motivo[0].upper()}{motivo[1:].rstrip('.')}. Sono strumenti diversi: sbagliare "
              "significa sbagliare termine, giudice o parte.") if motivo else ""
    return ("**Serve una precisazione**\n"
            "- Dai fatti descritti non riconosco con certezza lo strumento. I più vicini sono: " + "; ".join(nomi) + ". "
            "Scegli quello che ti serve: rispondo con le norme vigenti di quello strumento." + perche
            + (("\n" + nota) if nota else "") + "\n\n"
            "**Scegli una delle domande e rimandala**\n" + righe)


def testo_risposta_pronta(nome: str, alternative: list[str], motivo: str = "", nota: str = "") -> str:
    """Intestazione della risposta pronta sulla prima scelta: il dubbio resta scritto in testa, con le alternative."""
    altre = " o ".join(f"«{a}»" for a in alternative)
    perche = f"\n- Perché il dubbio: {motivo[0].upper()}{motivo[1:].rstrip('.')}." if motivo else ""
    return (f"**Ho preparato la risposta per: {nome}**\n"
            "- Dai fatti descritti non riconosco con certezza lo strumento: questa è l'ipotesi più vicina. Norme, termini "
            "e passi qui sotto valgono solo per questo strumento: verifica che sia il tuo caso prima di usarli.\n"
            f"- **Se invece il caso è {altre}**, clicca sul pulsante dell'alternativa («Se invece il caso è…») oppure "
            "rimanda la domanda aggiungendo in fondo «(strumento: nome dello strumento)»: apro la risposta completa "
            "di quello." + perche
            + (("\n" + nota) if nota else ""))


def testo_ipotesi_vicina(nome: str, alternative: list[str]) -> str:
    """Intestazione quando la domanda somiglia nettamente a una sola voce: che cosa ho capito, e come correggermi."""
    altre = " o ".join(f"«{a}»" for a in alternative)
    return (f"**Ho preparato la risposta per: {nome}**\n"
            "- È la voce più vicina alle parole usate: verifica che sia il tuo caso prima di usare norme e termini.\n"
            + (f"- **Se invece il caso è {altre}**, clicca sul pulsante dell'alternativa." if altre
               else "- Se intendevi altro, dimmelo con altre parole."))


def testo_chiedi_fatti() -> str:
    return ("**Servono i fatti**\n"
            "- La domanda è troppo generica per scegliere lo strumento giusto, e non voglio indovinare. Indicami:\n"
            "  1. chi assisti (chi agisce o chi subisce: creditore o debitore, lavoratore o datore, locatore o conduttore…);\n"
            "  2. che cosa è successo o quale atto è arrivato, con la data (notifica, comunicazione, scadenza);\n"
            "  3. che cosa vuoi ottenere (agire, difenderti, impugnare, sapere un termine).\n"
            "- Con questi dati rispondo con le norme vigenti dello strumento che serve.")


def testo_di_che_si_tratta(materie: list[str]) -> str:
    """Domanda vaga: prima dei fatti Lex chiede la materia, elencando quelle possibili."""
    return ("**Di che cosa si tratta?**\n"
            "- La domanda è troppo generica per scegliere lo strumento giusto, e non voglio indovinare: giudice, termine e "
            "rimedio cambiano da una materia all'altra. Può riguardare:\n"
            + "\n".join(f"  {k}. {m};" for k, m in enumerate(materie, 1)) + "\n"
            "  oppure un'altra materia: indicala tu.\n"
            "- Rimanda la domanda con la materia e i fatti essenziali: chi assisti (chi agisce o chi subisce), che cosa è "
            "successo o quale atto è arrivato e in che data, che cosa vuoi ottenere.")


def testo_fuori_materia() -> str:
    return ("**Serve una precisazione**\n"
            "- La richiesta riguarda il diritto, ma non riconosco né la fattispecie né uno strumento vicino fra quelli che le "
            "regole di Lex sanno trattare con le norme vigenti. Per non indovinare, ti chiedo di indicare i fatti essenziali: "
            "chi assisti, che cosa è successo o quale atto hai ricevuto, e che cosa vuoi ottenere.\n"
            "- Se la questione è fuori dalle materie delle regole (per esempio una consulenza fiscale di pianificazione o una "
            "questione di diritto straniero), Lex non la tratta: va esaminata dall'avvocato.")


def testo_dati_mancanti(strumento: str, dati: list[str]) -> str:
    return ("**Servono alcuni dati**\n"
            f"- Lo strumento è: {strumento}. Per rispondere con le norme vigenti, senza supporre fatti, mi serve:\n"
            + "\n".join(f"  - {d}" for d in dati) + "\n"
            "- Rimanda la domanda con questi dati.")
