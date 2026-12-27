"""La segretaria al telefono: apertura della chiamata con il saluto dell'ora e presentazione di ciò che sa fare.

Quando l'avvocato tocca l'icona del telefono, risponde una collaboratrice di studio: «Buongiorno, Avvocato
Rossi. Come posso esserle utile?». Il saluto segue l'ora di Roma (regola del fuso di ``CLAUDE.md``), le fasce
sono configurabili, il cognome viene dal profilo dell'utente e non si inventa: se il profilo non lo dice con
sicurezza, resta «Avvocato». Il promemoria degli impegni è facoltativo e si dice solo se c'è qualcosa in
agenda; legge gli stessi dati, con gli stessi permessi, del colloquio (``lex_colloquio_fonti``).

Base normativa: nessuna funzione giuridica nuova. Riservatezza dei dati letti: art. 5 Reg. UE 2016/679 e
art. 13 L. 247/2012 (i dati si dicono solo all'utente autenticato che ha i permessi per vederli).
"""
from __future__ import annotations

import os
import re
from datetime import datetime, time, timedelta

from flask import current_app, g, has_app_context

# Inizio del giorno, del pomeriggio e della sera (ora di Roma). Prima dell'inizio del giorno è ancora «Buonasera».
FASCE_PREDEFINITE = (time(5, 0), time(13, 0), time(18, 0))
_RUOLI_AVVOCATO = {"AVVOCATO", "AMMINISTRATORE"}
_TITOLI = {"avv", "avvocato", "avvocata", "avv.to", "avvto", "dott", "dottor", "dottore", "dottoressa", "dr", "prof",
           "professore", "professoressa", "sig", "signor", "signora", "studio", "legale"}
# Nomi di servizio dei profili: non sono cognomi e non si pronunciano.
_GENERICI = {"amministratore", "admin", "super", "utente", "segreteria", "prova", "demo", "test", "titolare", "collaboratore"}
_PARTICELLE = {"de", "di", "del", "della", "dello", "dei", "degli", "dal", "dalla", "da", "la", "lo", "li", "le", "d", "van", "von"}
DOMANDA_DEL_PROMEMORIA = "Che impegni ho {giorno}?"


def _ora(valore: str) -> time:
    ore, minuti = valore.strip().split(":")
    return time(int(ore), int(minuti))


def fasce() -> tuple[time, time, time]:
    """Fasce del saluto: ``LEX_SEGRETARIA_FASCE`` nella configurazione o ``IUSENTRA_LEX_SEGRETARIA_FASCE`` nell'ambiente.

    Formato «05:00,13:00,18:00» (giorno, pomeriggio, sera) oppure «13:00,18:00». Un valore non valido non
    blocca la chiamata: valgono le fasce predefinite.
    """
    valore = (current_app.config.get("LEX_SEGRETARIA_FASCE") if has_app_context() else None) \
        or os.environ.get("IUSENTRA_LEX_SEGRETARIA_FASCE") or ""
    if not valore:
        return FASCE_PREDEFINITE
    try:
        orari = [_ora(parte) for parte in str(valore).split(",") if parte.strip()]
    except (ValueError, TypeError):
        return FASCE_PREDEFINITE
    if len(orari) == 2:
        orari.insert(0, FASCE_PREDEFINITE[0])
    if len(orari) != 3 or not orari[0] < orari[1] < orari[2]:
        return FASCE_PREDEFINITE
    return orari[0], orari[1], orari[2]


def adesso() -> datetime:
    from web.services.lex_colloquio_fonti import ROME

    return datetime.now(ROME)


def a_roma(quando: datetime | None) -> datetime:
    """L'istante nell'ora di Roma: un orario senza fuso è già di Roma, uno con fuso viene convertito."""
    from web.services.lex_colloquio_fonti import ROME

    if quando is None:
        return datetime.now(ROME)
    return quando.replace(tzinfo=ROME) if quando.tzinfo is None else quando.astimezone(ROME)


def saluto(quando: datetime | None = None) -> str:
    """«Buongiorno» fino alle 13:00, «Buon pomeriggio» fino alle 18:00, poi «Buonasera» (ora di Roma)."""
    ora = a_roma(quando).time()
    giorno, pomeriggio, sera = fasce()
    if giorno <= ora < pomeriggio:
        return "Buongiorno"
    if pomeriggio <= ora < sera:
        return "Buon pomeriggio"
    return "Buonasera"


def cognome(nome_completo: str) -> str:
    """Cognome da dire al telefono, solo se il profilo lo indica con sicurezza; altrimenti stringa vuota."""
    parole = [p for p in re.findall(r"[A-Za-zÀ-ÖØ-öø-ÿ'’]+", str(nome_completo or ""))
              if p.lower().strip(".'’") not in _TITOLI]
    if len(parole) < 2 or any(p.lower() in _GENERICI for p in parole) or len(set(p.lower() for p in parole)) == 1:
        return ""
    inizio = len(parole) - 1
    while inizio > 1 and parole[inizio - 1].lower().strip("'’") in _PARTICELLE:
        inizio -= 1
    return " ".join(p[:1].upper() + p[1:] for p in parole[inizio:])


def appellativo(utente=None) -> str:
    """«Avvocato Rossi», «Avvocato» oppure "" per chi non è avvocato (segreteria, praticante, contabile)."""
    utente = utente if utente is not None else g.get("utente_corrente")
    ruolo = getattr(utente, "ruolo", "")
    ruolo = str(getattr(ruolo, "value", ruolo) or "").upper()
    if ruolo not in _RUOLI_AVVOCATO:
        return ""
    return ("Avvocato " + cognome(getattr(utente, "nome_completo", ""))).strip()


def _quanti(numero: int, singolare: str, plurale: str) -> str:
    if numero == 1:
        return ("un’" if singolare[0] in "aeiou" else "una ") + singolare
    try:
        from lex.voce_giuridica.numeri import in_lettere

        detto = in_lettere(numero)
    except Exception:  # il dizionario dei numeri è un aiuto: senza, il numero resta in cifre
        detto = str(numero)
    return f"{detto} {plurale}"


def promemoria(quando: datetime | None = None) -> tuple[str, str]:
    """(frase «Oggi ha due udienze e una scadenza: vuole che gliele legga?», domanda da porre se risponde sì).

    Di sera si guarda a domani. Si contano solo i dati che il profilo può leggere; senza impegni non si dice nulla.
    """
    from web.services import lex_colloquio_fonti as db

    ora = a_roma(quando)
    di_sera = ora.time() >= fasce()[2]
    giorno = ora.date() + timedelta(days=1 if di_sera else 0)
    udienze = scadenze = 0
    try:
        if db.allowed("agenda.leggi"):
            udienze = sum(1 for _ in db.appointments(giorno, giorno, True))
        if db.allowed("scadenziario.leggi"):
            scadenze = sum(1 for _ in db.deadlines(giorno, giorno, "", ""))
    except Exception as exc:  # il promemoria è facoltativo: un dato non leggibile non deve togliere il saluto
        current_app.logger.warning("Promemoria della chiamata non disponibile (%s)", type(exc).__name__)
        return "", ""
    voci = [_quanti(udienze, "udienza", "udienze")] if udienze else []
    if scadenze:
        voci.append(_quanti(scadenze, "scadenza", "scadenze"))
    if not voci:
        return "", ""
    quando_detto = "Domani" if di_sera else "Oggi"
    pronome = "gliele" if udienze + scadenze > 1 else "gliela"
    return (f"{quando_detto} ha {' e '.join(voci)}: vuole che {pronome} legga?",
            DOMANDA_DEL_PROMEMORIA.format(giorno=quando_detto.lower()))


def frase_di_apertura(quando: datetime | None = None, utente=None) -> str:
    chi = appellativo(utente)
    return f"{saluto(quando)}{', ' + chi if chi else ''}. Come posso esserle utile?"


def apertura(quando: datetime | None = None) -> dict:
    """Risposta del primo turno della chiamata, nello stesso formato di ``dialogue``."""
    from web.services import lex_colloquio_naturale as naturale
    from web.services.lex_colloquio_studio import context_signer

    naturale.prepara()  # mentre Lex saluta si caricano i modelli della prima domanda
    testo = frase_di_apertura(quando)
    # Il saluto è detto: al «Buonasera» dell'avvocato Lex non ripete il cognome (prova a voce h11 del 25/12/2026).
    stato = {"salutato": True}
    frase, domanda = promemoria(quando)
    if frase:
        testo += " " + frase
        stato["offerta"] = domanda
    return {"text": testo, "voice": testo, "source": "", "context": context_signer().dumps(stato), "apertura": True}


_SALUTI = (r"(?:(?:buongiorno|buon giorno|buonasera|buona sera|buon pomeriggio|ciao|salve|pronto|lex|segretaria|"
           r"signorina|mi sente|mi senti|c e nessuno)\s*)")
# «Come va?» detto al telefono (prova con audio vero del 24/12/2026): una persona risponde «bene, grazie».
_COME_VA = r"(?:come va|come stai|come sta|come andiamo|tutto bene|tutto a posto|come ti va)(?: lex| oggi)*"


_PRESENZA = re.compile(r"(?:(?:pronto|mi sente|mi senti|mi sente bene|mi senti bene|c e nessuno|ci sei|ci sei ancora|"
                       r"sei li|sei ancora li|lex)\s*)+")


def risposta_al_saluto(domanda_normalizzata: str, quando: datetime | None = None, in_corso: bool = False) -> str:
    """«Buongiorno», «pronto», «ciao Lex», «come va?» detti dall'avvocato durante la chiamata: si risponde come al
    telefono.

    A telefonata avviata (``in_corso``) «Pronto?», «Mi senti?», «Ci sei?» o «Lex?» chiedono se Lex c'è ancora: una
    persona risponde «Sì, la sento» e non saluta di nuovo (telefonata del 25/12/2026).
    """
    q = domanda_normalizzata
    if in_corso and _PRESENZA.fullmatch(q):
        if re.fullmatch(r"(?:lex\s*)+", q):
            return f"Sì{titolo()}, mi dica."
        if re.search(r"\b(?:ci sei|sei (?:ancora )?li)\b", q):
            return f"Sì, sono qui{titolo()}. Mi dica pure."
        return f"Sì, la sento{titolo()}. Mi dica pure."
    saluti = re.fullmatch(rf"{_SALUTI}+(?:\s*{_COME_VA})?", q)
    if not saluti and re.fullmatch(rf"(?:{_SALUTI})*{_COME_VA}", q):
        return f"Bene, grazie{titolo()}. Mi dica pure."
    if not saluti:
        return ""
    bene = " Bene, grazie." if re.search(_COME_VA, q) else ""
    if in_corso:
        # Il cognome si è detto nel primo saluto: dopo pochi secondi una persona non lo ripete (prova a voce del
        # 25/12/2026, giro h10: «Buonasera, Avvocato Rossi» due volte di seguito).
        return f"{saluto(quando)}{titolo()}.{bene} Mi dica pure."
    chi = appellativo()
    return f"{saluto(quando)}{', ' + chi if chi else ''}.{bene} Mi dica pure."


_SI_OFFERTA = re.compile(r"(?:si|certo|volentieri|va bene|d accordo|ok|prego)?(?: (?:grazie|certo|volentieri|per favore))*"
                         r"(?: ?(?:leggi|leggile|leggila|leggimele|leggimela|legga|le legga|la legga|me le legga|me la legga|dimmele|dimmela|"
                         r"mi dica|dica|dica pure|legga pure|vai|proceda|procedi))?")
_NO_OFFERTA = re.compile(r"(?:no|non serve|non ora|dopo|piu tardi|lascia stare|non importa)(?: (?:grazie|non serve|non ora|dopo))*")


def risposta_all_offerta(domanda: str, offerta: str) -> tuple[str, str]:
    """(domanda da trattare, risposta diretta). Il sì al promemoria dell'apertura diventa la domanda sugli impegni."""
    if not offerta:
        return domanda, ""
    from web.services.lex_colloquio_studio import norm

    q = norm(domanda)
    if q and _NO_OFFERTA.fullmatch(q):
        return domanda, "Va bene. Mi dica pure come posso esserle utile."
    if q and _SI_OFFERTA.fullmatch(q):
        return offerta, ""
    return domanda, ""


def titolo(utente=None) -> str:
    """«, Avvocato» per chiudere una frase di cortesia; vuoto per chi non è avvocato."""
    return ", Avvocato" if appellativo(utente) else ""


_CHI_SEI = {"aiuto", "cosa puoi fare", "che cosa puoi fare", "cosa sai fare", "che cosa sai fare", "come puoi aiutarmi",
            "in cosa puoi aiutarmi", "cosa puoi fare per me", "chi sei", "con chi parlo", "cosa sa fare", "come puo aiutarmi"}


def presentazione(domanda_normalizzata: str) -> str:
    """«Cosa sai fare?»: il ruolo detto in breve, senza promettere ciò che il software non fa."""
    if domanda_normalizzata not in _CHI_SEI:
        return ""
    return ("Sono Lex, la sua assistente di studio" + titolo() + ". Posso leggerle i fascicoli con parti, udienze, scadenze e "
            "documenti, la posta certificata e gli articoli di legge vigenti; preparare atti con l’anagrafica e bozze di email "
            "e di posta certificata; "
            "prendere note e appuntamenti; fare calcoli, termini e ricerche di giurisprudenza. Salvo, invio o elimino "
            "solo dopo la sua conferma esplicita; i depositi telematici restano da firmare a lei. Da dove cominciamo?")
