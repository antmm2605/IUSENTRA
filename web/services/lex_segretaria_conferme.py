"""Conferme a voce sicure: che cosa basta dire perché un'operazione proposta al telefono parta davvero.

Al telefono un «ok» può essere un intercalare, una parola colta dal rumore di fondo o la risposta a qualcun
altro nella stanza. Per questo:

* ogni operazione che scrive resta una proposta finché l'avvocato non la conferma (codice monouso con
  scadenza di ``lex/conferme_operazioni.py``: qui non si aggiunge e non si toglie nulla a quel controllo);
* le scritture ordinarie (salvare una bozza, una nota, un appuntamento) partono con un sì esplicito:
  «sì», «sì, salva», «confermo», «procedi»;
* gli **invii** (email, PEC, messaggi) e le **eliminazioni** partono solo con una conferma che ripete
  l'azione: «confermo l'invio», «sì, invia», «confermo l'eliminazione», «sì, elimina». Un «sì» o un «ok»
  da soli non bastano: la segretaria ripete che cosa farebbe e chiede la frase completa;
* un «ok», un «perfetto» o un «vai» da soli non confermano mai nulla.

Depositi telematici e invii sui portali non passano di qui: restano in sola preparazione (``CLAUDE.md``,
«Regola obbligatoria — Portale Servizi Telematici»; firma digitale dell'avvocato, art. 12 D.M. 44/2011).
"""
from __future__ import annotations

import re

INVIO, ELIMINAZIONE, SCRITTURA = "invio", "eliminazione", "scrittura"

_SI = {"si", "si grazie", "si confermo", "si conferma", "confermo", "conferma", "confermato", "si procedi", "procedi",
       "procedi pure", "si salva", "si salvala", "si salvalo", "salva", "salvala", "salvalo", "salva pure", "confermo il salvataggio",
       "si va bene", "va bene", "va bene confermo", "si d accordo", "d accordo", "si certo", "certo", "si fallo", "fallo",
       "ok confermo", "ok si", "si ok", "si registra", "si fissa", "si fissalo", "si segna", "si applica", "applica",
       "si applicala", "confermo la modifica", "confermo la correzione", "si correggi", "si esatto", "si perfetto",
       "si inserisci", "si aggiungi", "si crea", "si prepara", "si comunque", "si fissalo comunque", "fissalo comunque",
       "lo fissi comunque", "si lo fissi comunque", "si fissa comunque", "fissa comunque"}
_NO = {"no", "no grazie", "annulla", "lascia stare", "non confermare", "aspetta", "lascia perdere", "no lascia stare",
       "non farlo", "fermati", "no annulla", "non confermo", "no aspetta", "annulla tutto", "no non inviare", "non inviare",
       "non inviarla", "non eliminare", "no non eliminare", "ferma", "stop", "niente", "non salvare", "no non salvare"}
# Parole che al telefono non sono una conferma: intercalari, assensi vaghi, rumore trascritto.
_AMBIGUE = {"ok", "okay", "okei", "perfetto", "vai", "esatto", "bene", "ottimo", "mh", "mmh", "eh", "ah", "gia", "appunto",
            "giusto", "boh", "forse", "credo", "penso di si", "direi", "direi di si", "vabbe", "vabbe ok", "ok ok", "ok va bene",
            "ok perfetto", "ok grazie", "si si", "aha", "uhm", "allora", "dai", "ok dai", "va be"}
_CONFERMA_INVIO = re.compile(
    r"(?:(?:si|ok|va bene|certo) )?(?:conferm\w+ (?:l |lo |la |il )?(?:invio|spedizione|trasmissione)(?: (?:della|dell|del|di) .+)?|"
    r"(?:si|confermo|conferma) (?:invia|inviala|invialo|inviali|inviale|spedisci|spediscila|spediscilo|manda|mandala|mandalo)(?: pure)?(?: .+)?|"
    r"(?:invia|inviala|invialo|spedisci|spediscila|manda|mandala|mandalo) pure|"
    r"confermo e (?:invia|invio|spedisci))")
_CONFERMA_ELIMINAZIONE = re.compile(
    r"(?:(?:si|ok|va bene|certo) )?(?:conferm\w+ (?:l |lo |la |il )?(?:eliminazione|cancellazione|annullamento|rimozione|revoca|svuotamento)"
    r"(?: (?:della|dell|del|di|dello) .+)?|"
    r"(?:si|confermo|conferma) (?:elimina|eliminala|eliminalo|eliminali|eliminale|cancella|cancellala|cancellalo|annulla|annullala|annullalo|"
    r"rimuovi|rimuovila|rimuovilo|revoca|revocala|revocalo|svuota|svuotalo)(?: pure)?(?: .+)?|"
    r"(?:elimina|eliminala|eliminalo|cancella|cancellala|cancellalo|rimuovi|svuota) pure|"
    r"confermo e (?:elimina|elimino|cancella|cancello))")
_PAROLE_INVIO = re.compile(r"\b(?:invi\w*|spedi\w*|spedizion\w*|trasmi\w*|trasmett\w*|recapit\w*|inoltr\w*|pubblic\w*|"
                           r"promemoria|richiesta (?:documento|firma)|riepilogo finale)\b", re.I)
_PAROLE_ELIMINAZIONE = re.compile(r"\b(?:elimin\w*|cancell\w*|annull\w*|rimozion\w*|rimuov\w*|svuot\w*|revoc\w*|"
                                  r"scolleg\w*|distru\w*|definitiv\w*|cestin\w*|storn\w*|scart\w*|pulizia)\b", re.I)
_NON_INVIO = re.compile(r"\b(?:bozza|prepara\w*)\b", re.I)


class ComandoDiConferma(str):
    """Comando di conferma di Lex AI con il tipo di rischio e la descrizione detta a voce."""

    tipo: str = SCRITTURA
    cosa: str = ""

    def __new__(cls, comando: str, tipo: str = SCRITTURA, cosa: str = ""):
        oggetto = super().__new__(cls, comando)
        oggetto.tipo = tipo
        oggetto.cosa = cosa
        return oggetto


def tipo_di_operazione(etichetta: str = "", comando: str = "") -> str:
    """Invio, eliminazione o scrittura ordinaria, dall'etichetta del pulsante di conferma e dal suo comando."""
    testo = f"{etichetta} {comando}"
    if _PAROLE_ELIMINAZIONE.search(etichetta) or (not etichetta and _PAROLE_ELIMINAZIONE.search(comando)):
        return ELIMINAZIONE
    if _PAROLE_INVIO.search(etichetta) and not _NON_INVIO.search(etichetta):
        return INVIO
    if not etichetta and _PAROLE_INVIO.search(testo) and not _NON_INVIO.search(testo):
        return INVIO
    return SCRITTURA


def frase_richiesta(tipo: str) -> str:
    """La frase che la segretaria chiede di dire per confermare."""
    if tipo == INVIO:
        return "Per inviare dica «confermo l’invio»; altrimenti dica «annulla»."
    if tipo == ELIMINAZIONE:
        return "Per eliminare dica «confermo l’eliminazione»; altrimenti dica «annulla»."
    return "Confermo?"


def risposta(q: str, tipo: str = SCRITTURA) -> str:
    """«si», «no», «ambigua» (assenso che non basta) oppure "" se la frase non risponde alla conferma.

    ``q`` è la frase normalizzata (minuscole, senza accenti né punteggiatura).
    """
    q = re.sub(r"^(?:allora|ecco|dunque|lex|senti) ", "", q.strip())
    q = re.sub(r" (?:grazie|lex|per favore|per cortesia)$", "", q) if q not in _SI | _NO else q
    if q in _NO:
        return "no"
    if tipo == INVIO:
        if _CONFERMA_INVIO.fullmatch(q):
            return "si"
        return "ambigua" if q in _SI or q in _AMBIGUE or _CONFERMA_ELIMINAZIONE.fullmatch(q) else ""
    if tipo == ELIMINAZIONE:
        if _CONFERMA_ELIMINAZIONE.fullmatch(q):
            return "si"
        return "ambigua" if q in _SI or q in _AMBIGUE or _CONFERMA_INVIO.fullmatch(q) else ""
    if q in _SI:
        return "si"
    if q in _AMBIGUE:
        return "ambigua"
    return ""


def e_assenso(q: str) -> bool:
    """La frase è un sì, un no o un assenso vago: serve a dire «non ho operazioni in sospeso» quando non c'è nulla."""
    return bool(risposta(q)) or bool(_CONFERMA_INVIO.fullmatch(q)) or bool(_CONFERMA_ELIMINAZIONE.fullmatch(q))


def richiamo(tipo: str, cosa: str) -> str:
    """Risposta a un assenso che non basta: si ripete l'operazione e si chiede la conferma esplicita."""
    cosa = (cosa or "").strip().rstrip(".")
    cosa = re.sub(r"\s*(?:Confermo\?|Per (?:inviare|eliminare) dica .+)$", "", cosa).strip().rstrip(".")
    premessa = f"{cosa}. " if cosa else ""
    if tipo == INVIO:
        return (f"{premessa}Per sicurezza non invio nulla senza una conferma esplicita: "
                "dica «confermo l’invio» oppure «annulla».")
    if tipo == ELIMINAZIONE:
        return (f"{premessa}Per sicurezza non elimino nulla senza una conferma esplicita: "
                "dica «confermo l’eliminazione» oppure «annulla».")
    return f"{premessa}Per sicurezza mi serve una conferma esplicita: dica «sì, confermo» oppure «annulla»."


def e_annullamento(q: str) -> bool:
    """«Annulla», «lascia stare», «non inviare»: un rifiuto che non può essere scambiato per una domanda."""
    return q in _NO - {"no", "no grazie", "aspetta", "niente", "stop"}


def rifiuto_di_una_proposta(q: str) -> bool:
    """Con una proposta in attesa, una frase che comincia con «no» o che dice di annullare è un rifiuto.

    «No, cambia l'ora», «no aspetta un attimo», «annulla pure»: la proposta si lascia cadere e non si scrive nulla;
    l'avvocato ripete la richiesta come la vuole. Vale solo mentre una conferma è in attesa.
    """
    return bool(re.fullmatch(r"(?:no|non)\b.*|.*\b(?:annulla|annullala|annullalo|lascia stare|lascia perdere)\b.*", q.strip()))
