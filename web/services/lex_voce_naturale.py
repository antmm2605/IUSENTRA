"""Versione parlata delle risposte del colloquio con Lex.

La risposta scritta resta quella precisa del colloquio (data completa, titolo della fonte, elenco).
Al telefono Lex la dice come la direbbe un collaboratore di studio: «oggi», «domani»,
«giovedì 17 dicembre», «non ha udienze in agenda», senza intestazioni e sezioni tecniche.
Sigle, articoli e numeri di ruolo li pronuncia poi ``voceGiuridica`` nel browser
(``web/static/js/lex-colloquio.js``): qui non si toccano.

Fuso orario di riferimento: Europe/Rome (regola del progetto per tutta la logica utente).
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from lex.voce_giuridica.pronuncia import chiede_lettura_per_esteso, codici_riservati, sostituisci_email
from web.services.lex_voce_lei import del_lei

ROMA = ZoneInfo("Europe/Rome")
_MESI = "gennaio febbraio marzo aprile maggio giugno luglio agosto settembre ottobre novembre dicembre".split()
_GIORNI = "lunedì martedì mercoledì giovedì venerdì sabato domenica".split()
_QUANTI = {1: "una", 2: "due", 3: "tre", 4: "quattro", 5: "cinque", 6: "sei", 7: "sette", 8: "otto", 9: "nove", 10: "dieci"}
_DATA = r"(\d{2})/(\d{2})/(\d{4})"


def oggi() -> date:
    return datetime.now(ROMA).date()


_VICINI = {"oggi", "domani", "ieri", "dopodomani"}


def _giorno(d: date, rif: date) -> str:
    """«oggi», «domani», «ieri», «giovedì 18 dicembre» (anno solo se diverso da quello corrente)."""
    delta = (d - rif).days
    if delta == 0:
        return "oggi"
    if delta == 1:
        return "domani"
    if delta == -1:
        return "ieri"
    if delta == 2:
        return "dopodomani"
    testo = f"{_GIORNI[d.weekday()]} {d.day}{'º' if d.day == 1 else ''} {_MESI[d.month - 1]}"
    return testo if d.year == rif.year else f"{testo} {d.year}"


def _ora(hh: str, mm: str) -> str:
    h, m = int(hh), int(mm)
    return f"{h}" if m == 0 else f"{h} e {m}"


def _data(match: re.Match, rif: date) -> str:
    try:
        return _giorno(date(int(match[3]), int(match[2]), int(match[1])), rif)
    except ValueError:
        return match[0]


def date_parlate(testo: str, rif: date | None = None) -> str:
    """Sostituisce date e orari numerici con la forma che si usa a voce."""
    rif = rif or oggi()

    def con_ora(m: re.Match) -> str:
        giorno = _data(m, rif)
        return f"{giorno} alle {_ora(m[4], m[5])}"

    def intervallo(m: re.Match) -> str:
        try:
            d1 = date(int(m[3]), int(m[2]), int(m[1]))
            d2 = date(int(m[6]), int(m[5]), int(m[4]))
        except ValueError:
            return m[0]
        if d1.weekday() == 0 and (d2 - d1).days == 6:
            lunedi = rif - timedelta(days=rif.weekday())
            settimana = {0: "questa settimana", 7: "la prossima settimana", -7: "la settimana scorsa"}.get((d1 - lunedi).days)
            if settimana:
                return settimana[:1].upper() + settimana[1:] if m[0][0] == "D" else settimana
        g1, g2 = _giorno(d1, rif), _giorno(d2, rif)
        if d1.year == d2.year and d1.month == d2.month and g1 not in _VICINI:
            g1 = g1.rsplit(" ", 2 if d1.year != rif.year else 1)[0]
        # «Da lunedì…» con la voce di sintesi si sente «dal lune di»: «tra lunedì 14 e domenica 20» si capisce sempre.
        return f"{'T' if m[0][0] == 'D' else 't'}ra {g1} e {g2}"

    testo = re.sub(r"\b[dD]al " + _DATA + r" al " + _DATA, intervallo, testo)
    testo = re.sub(r"\bfino al " + _DATA, lambda m: "fino a " + _data(m, rif), testo)
    testo = re.sub(_DATA + r" alle (\d{1,2}):(\d{2})", con_ora, testo)
    testo = re.sub(r"\bil " + _DATA, lambda m: (lambda g: g if g in {"oggi", "domani", "ieri", "dopodomani"}
                                                    else "il " + g)(_data(m, rif)), testo)
    testo = re.sub(_DATA, lambda m: _data(m, rif), testo)
    testo = re.sub(r"\balle (\d{1,2}):(\d{2})\b", lambda m: "alle " + _ora(m[1], m[2]), testo)
    # La risposta scritta può già portare il giorno («lunedì 12/10/2026»): a voce si dice una volta sola.
    testo = re.sub(r"\b(lunedì|martedì|mercoledì|giovedì|venerdì|sabato|domenica) \1\b", r"\1", testo)
    # «Periodo: domani, 28/12/2026» a voce diventava «domani, domani» (telefonata del 27/12/2026).
    testo = re.sub(r"\b(oggi|domani|ieri|dopodomani), \1\b", r"\1", testo)
    # A voce si dice «è mercoledì 23 dicembre», non «è il mercoledì 23 dicembre».
    # L'articolo resta quando la data non c'è («lo stesso vale per il sabato»).
    return re.sub(r"\bil (oggi|domani|ieri|dopodomani|(?:lunedì|martedì|mercoledì|giovedì|venerdì|sabato|domenica)(?= (?:\d|primo)))\b",
                  r"\1", testo)


def _quando(intervallo: str) -> str:
    """Intervallo già parlato («il giovedì…», «oggi», «dal … al …») come apertura di frase."""
    intervallo = intervallo.strip()
    if intervallo.startswith("il "):
        intervallo = intervallo[3:]
    return intervallo[:1].upper() + intervallo[1:]


def _quanti(numero: int, singolare: str, plurale: str) -> str:
    if numero == 1:
        articolo = "un" if singolare.split()[0] in _MASCHILI else ("un’" if singolare[:1] in "aeiouàèéìòù" else "una")
        return f"{articolo}{'' if articolo.endswith('’') else ' '}{singolare}"
    return f"{_QUANTI.get(numero, str(numero))} {plurale}"


_MASCHILI = {"appuntamento", "deposito", "messaggio"}


# Riformulazioni dei modelli del colloquio (web/services/lex_colloquio_studio.events), già con date parlate.
_INTERVALLO = (r"(oggi|domani|ieri|dopodomani|questa settimana|la prossima settimana|la settimana scorsa|il [^.:,]+?|(?:lunedì|martedì|mercoledì|giovedì|venerdì|sabato|domenica) [^.:,]+?|"
               r"tra [^.:]+? e [^.:,]+?|fino a [^.:,]+?)")
# Le frasi scritte degli elenchi vuoti (lex_colloquio_studio.nessun_riscontro); resta riconosciuta anche la
# forma precedente «Non trovo riscontri per questa richiesta. <titolo>.».
_VECCHIO = r"Non trovo riscontri per questa richiesta\. "
_VUOTI = [
    (re.compile(r"(?:" + _VECCHIO + r"U|Non risultano u)dienze in agenda " + _INTERVALLO
                + r", escluse le trattazioni scritte\."),
     lambda m: f"{_quando(m[1])} non ha udienze in agenda, esclusi i procedimenti a trattazione scritta."),
    (re.compile(r"(?:" + _VECCHIO + r"T|Non risultano t)rattazioni scritte in agenda " + _INTERVALLO + r"\."),
     lambda m: f"{_quando(m[1])} non ha trattazioni scritte in agenda."),
    (re.compile(r"(?:" + _VECCHIO + r"A|Non risultano a)ppuntamenti in agenda " + _INTERVALLO + r"\."),
     lambda m: f"{_quando(m[1])} non ha appuntamenti in agenda."),
    (re.compile(r"(?:" + _VECCHIO + r"S|Non risultano s)cadenze aperte fino a [^.]+\."),
     lambda m: "Non ha scadenze scadute ancora aperte."),
    (re.compile(r"(?:" + _VECCHIO + r"S|Non risultano s)cadenze aperte " + _INTERVALLO + r"\."),
     lambda m: f"{_quando(m[1])} non ha scadenze aperte."),
    (re.compile(r"(?:" + _VECCHIO + r"|Non ci sono )PEC non lette(?: " + _INTERVALLO
                + r")?(?:, dalla più recente)?( dal domicilio PEC registrato)?\."),
     lambda m: (f"{_quando(m[1])} non ha" if m[1] else "Non ha") + " messaggi di posta certificata da leggere"
               + (" dal domicilio registrato del cliente." if m[2] else ".")),
    (re.compile(r"(?:" + _VECCHIO + r"|Non risultano )PEC ricevute(?: " + _INTERVALLO
                + r")?(?:, dalla più recente)?( dal domicilio PEC registrato)?\."),
     lambda m: (f"{_quando(m[1])} non sono arrivati" if m[1] else "Non risultano") + " messaggi di posta certificata"
               + (" dal domicilio registrato del cliente." if m[2] else ".")),
    (re.compile(r"(?:" + _VECCHIO + r"D|Non risultano d)epositi registrati(?:, dal più recente)?\."),
     lambda m: "Per questa pratica non risultano depositi registrati."),
    (re.compile(_VECCHIO[:-1]), lambda m: "Non ho trovato nulla."),
]
_ELENCHI = [
    (re.compile(r"Udienze in agenda " + _INTERVALLO + r", escluse le trattazioni scritte: (\d+)\. "),
     lambda m: f"{_quando(m[1])} ha {_quanti(int(m[2]), 'udienza', 'udienze')} in agenda, "
               "esclusi i procedimenti a trattazione scritta. "),
    (re.compile(r"Trattazioni scritte in agenda " + _INTERVALLO + r": (\d+)\. "),
     lambda m: f"{_quando(m[1])} ha {_quanti(int(m[2]), 'trattazione scritta', 'trattazioni scritte')} in agenda. "),
    (re.compile(r"Appuntamenti in agenda " + _INTERVALLO + r": (\d+)\. "),
     lambda m: f"{_quando(m[1])} ha {_quanti(int(m[2]), 'appuntamento', 'appuntamenti')}. "),
    (re.compile(r"Scadenze aperte " + _INTERVALLO + r": (\d+)\. "),
     lambda m: f"{_quando(m[1])} ha {_quanti(int(m[2]), 'scadenza aperta', 'scadenze aperte')}. "),
    (re.compile(r"PEC non lette(?: " + _INTERVALLO + r")?, dalla più recente: (\d+)\. "),
     lambda m: f"Ha {_quanti(int(m[2]), 'messaggio di posta certificata', 'messaggi di posta certificata')} da leggere. "
               + ("" if m[2] == "1" else "Il più recente: ")),
    (re.compile(r"PEC ricevute(?: " + _INTERVALLO + r")?, dalla più recente: (\d+)\. "),
     lambda m: (f"{_quando(m[1])} " if m[1] else "")
               + ("è arrivato" if m[2] == "1" else ("sono arrivati" if m[1] else "Risultano"))
               + f" {_quanti(int(m[2]), 'messaggio di posta certificata', 'messaggi di posta certificata')}. "
               + ("" if m[2] == "1" else "Il più recente: ")),
    (re.compile(r"Depositi registrati, dal più recente: (\d+)\. "),
     lambda m: f"Risultano {_quanti(int(m[1]), 'deposito', 'depositi')}. Il più recente: "),
]
_RITOCCHI = [
    (re.compile(r"(?:Di’|Dica) “continua” per proseguire\.|Puoi anche dire continua\."), "Se vuole, dica «continua» e proseguo."),
    (re.compile(r"\bStato registrato: "), "stato "),
    (re.compile(r"\(data in Agenda\)"), ""),
    (re.compile(r"La prossima udienza in agenda, escluse le trattazioni scritte, è "),
     "La prossima udienza, esclusi i procedimenti a trattazione scritta, è "),
    (re.compile(r"^Posso consultare le pratiche e i dati a cui ha accesso, controllare agenda e posta elettronica "
                r"certificata o cercare un articolo nell’archivio normativo\. Da dove partiamo\?"),
     "Posso seguirla su pratiche, clienti, agenda, udienze, scadenze e PEC, leggere gli atti e gli articoli "
     "di legge, e fare calcoli come contributo unificato, compensi e interessi, oltre a preventivi e fatture. "
     "Da dove partiamo?"),
    (re.compile(r"^Posso consultare lo studio in sola lettura\. Indicami una pratica, un cliente o un periodo per agenda e PEC\."),
     "Mi chieda pure: agenda, udienze, PEC, scadenze, pratiche e clienti, ma anche calcoli, compensi, "
     "preventivi, fatture e ricerche giuridiche."),
    (re.compile(r"(, da [^.]+)\. Oggetto: "), r"\1: "),
    (re.compile(r"^Giudice indicato: (?=dott\.ssa|dottoressa)"), "Il giudice è la "),
    (re.compile(r"^Giudice indicato: "), "Il giudice è "),
    (re.compile(r"^Fascicoli: \d+\. (.+?)\. \d+\. (.+?)\. Quale vuoi approfondire\?$"),
     r"Ho trovato due pratiche: \1; e \2. Quale vuole approfondire?"),
    (re.compile(r"(?:(?<=^)|(?<=\. ))Controparte registrata: "), "La controparte è "),
    (re.compile(r"(?:(?<=^)|(?<=\. ))Giudice: (?=dott\.ssa|dottoressa)"), "Il giudice è la "),
    (re.compile(r"(?:(?<=^)|(?<=\. ))Giudice: (?=dott\.|dottor)"), "Il giudice è il "),
    (re.compile(r"(?:(?<=^)|(?<=\. ))Giudice: "), "Il giudice è "),
    (re.compile(r"\bè (Comune|Tribunale|Ministero|Consiglio) "), r"è il \1 "),
    (re.compile(r"\bè (Regione|Provincia|Agenzia|Procura|Corte) "), r"è la \1 "),
    (re.compile(r"(?:(?<=^)|(?<=\. ))Oggetto: "), "L’oggetto è: "),
    # Etichetta dei modelli dell'agenda: a voce «per la causa X, parte Y», mai «parte barra soggetto due punti».
    (re.compile(r"\b(per|di) Parte/soggetto:\s*"), r"\1 "),
    (re.compile(r"[,;]?\s*\bParte/soggetto:\s*"), ", parte "),
    (re.compile(r"\bscadenza (?=(?:oggi|domani|dopodomani|lunedì|martedì|mercoledì|giovedì|venerdì|sabato|domenica)\b)"),
     "che scade "),
    (re.compile(r"^La PEC (del|della|dell’|di|dal) "), r"Il messaggio \1 "),
    (re.compile(r"\barrivata (oggi|ieri|il|lunedì|martedì|mercoledì|giovedì|venerdì|sabato|domenica|\d)"), r"arrivato \1"),
    (re.compile(r"^Quale PEC le leggo\? (.*)$"), lambda m: "Quale vuole che le legga? " + m[1].replace("quella", "quello").replace("Quella", "Quello")),
    (re.compile(r"Verifica limitata alle ultime (\d+) PEC indicizzate con data disponibile\."),
     r"Ho controllato gli ultimi \1 messaggi arrivati."),
    (re.compile(r"\bPEC\b(?! (?:da|del|della|di) )"), "posta certificata"),
    (re.compile(r"\s{2,}"), " "),
]


_CIFRE = "zero uno due tre quattro cinque sei sette otto nove".split()
_PREPOSIZIONI = [(re.compile(r"\b(di|da) (Tribunale|TAR|Giudice|Consiglio|Garante)\b"), {"di": "del", "da": "dal"}),
                 (re.compile(r"\b(di|da) (Corte|Procura|Cancelleria|Segreteria|Commissione|Agenzia)\b"), {"di": "della", "da": "dalla"}),
                 (re.compile(r"\b(di|da) (Ufficio|Ordine|INPS|INAIL)\b"), {"di": "dell’", "da": "dall’"})]


def _telefono(m: re.Match) -> str:
    cifre = re.sub(r"\D", "", m[0])
    return " ".join(_CIFRE[int(c)] for c in cifre)


def _indirizzo(m: re.Match) -> str:
    return m[0].replace("@", " chiocciola ").replace(".", " punto ").replace("-", " trattino ").replace("_", " trattino basso ")


_RISPOSTA_SU_UNA_IPOTESI = re.compile(r"^\*\*Ho preparato la risposta per: ([^*\n]{3,120})\*\*")


def _ipotesi_detta(risposta: str) -> str:
    """La risposta è pronta su una voce non certa: al telefono si dice che cosa si è capito, prima di rispondere."""
    m = _RISPOSTA_SU_UNA_IPOTESI.match(risposta.lstrip())
    if not m:
        return ""
    nome = m[1].strip()
    # «Parliamo di è arrivato un precetto» non si può dire: se il nome è già una frase, la si dice così com'è.
    frase = re.match(r"(?:è|sono|come|quando|quanto|quanti|dove|una parte muore|un erede ha|il giudice non|il datore ritira)\b", nome)
    return f"Se ho capito bene, la questione è questa: {nome}. " if frase else f"Se ho capito bene, parliamo di {nome}. "


# Frasi scritte che dicono soltanto «non ho capito quale strumento»: al telefono si chiede e basta.
_PREMESSA_DI_SCELTA = re.compile(r"richiede la conferma della fattispecie|non riconosco con certezza lo strumento")


def _materia_parlata(testo: str) -> str:
    """«Può riguardare: 1. contratti (vizi, recesso); 2. …»: si nominano le materie, non gli elenchi fra parentesi."""
    materie = [" ".join(x.split()) for x in re.findall(r"(?<=\s)\d\.\s+([^();:]{3,60}?)\s*\([^()]*\)\s*;", testo)][:3]
    if not materie:
        return testo
    return (f"Mi manca qualche elemento per risponderle bene. Di che materia parliamo: {', '.join(materie)} o altro? "
            "Mi dica in due parole che cosa è successo.")


def scelta_parlata(testo: str) -> str:
    """Le scelte numerate scritte («1. … (procedimento civile) 2. … (procedimento penale)») diventano una domanda breve."""
    m = re.search(r"\s1\.\s", testo)
    if not m:
        return testo
    if "Può riguardare:" in testo[:m.start() + 1]:
        return _materia_parlata(testo)
    opzioni = re.findall(r"\((?:strumento: )?([^()]{2,60})\)", testo[m.start():])
    if not opzioni:
        return testo
    premessa = re.split(r"(?<=[.!?])\s+", testo[:m.start()].strip(), maxsplit=1)[0]
    domanda = " o ".join(dict.fromkeys(opzioni[:3]))
    if _PREMESSA_DI_SCELTA.search(premessa):
        return f"Per risponderle bene mi serve una precisazione: intende {domanda}?"
    return f"{premessa} Intende {domanda}?".strip()


# Aiuti a tempo lineare (CodeQL, 21/12/2026): le espressioni con «\s+» davanti o dietro un segno, o con un gruppo
# ripetibile all'inizio, rallentavano in modo quadratico su risposte piene di spazi o di cifre.
def _spazi_semplici(testo: str) -> str:
    """Ogni sequenza di spazi, tabulazioni e a capo diventa uno spazio; niente spazi ai bordi."""
    return " ".join(str(testo or "").split())


def _segno_tra_spazi(testo: str, segno: str, sostituto: str) -> str:
    """«a / b» → «a o b»: il segno si sostituisce solo quando ha spazi da entrambe le parti («1/2» resta)."""
    parti = testo.split(segno)
    risultato = parti[0]
    for parte in parti[1:]:
        if risultato[-1:].isspace() and parte[:1].isspace():
            risultato = risultato.rstrip() + sostituto + parte.lstrip()
        else:
            risultato += segno + parte
    return risultato


def _un_solo_elemento(parlato: str) -> str:
    """«…ha una scadenza aperta. Domenica 20 dicembre, …» → «…aperta: domenica 20 dicembre, …» (due sole frasi)."""
    if not parlato.endswith(".") or parlato.count(".") != 2:
        return parlato
    prima, separatore, seconda = parlato[:-1].partition(". ")
    posizione = prima.find(" ha un")
    if not separatore or not seconda or posizione < 0 or len(prima) <= posizione + len(" ha un"):
        return parlato
    if (seconda + ".").startswith(prima):
        return parlato
    return f"{prima}: {seconda[:1].lower() + seconda[1:]}."


def _importi_prima_di_euro(testo: str) -> str:
    """«118,50 euro» → «118 euro e 50 centesimi»: si parte dalla virgola dei centesimi e si risale alle cifre."""
    pezzi, ultimo = [], 0
    for m in re.finditer(r",(\d{2}) euro", testo):
        inizio = m.start()
        while inizio > ultimo and (testo[inizio - 1].isdigit() or testo[inizio - 1] == "."):
            inizio -= 1
        interi = testo[inizio:m.start()]
        while interi and not re.fullmatch(r"\d{1,3}(?:\.\d{3})*|\d+", interi):
            interi = interi[1:]
            inizio += 1
        if not interi:
            continue
        pezzi.append(testo[ultimo:inizio])
        pezzi.append(f"{interi} euro" + ("" if m[1] == "00" else f" e {int(m[1])} centesimi"))
        ultimo = m.end()
    pezzi.append(testo[ultimo:])
    return "".join(pezzi)


def _senza_parentesi_interne(m: re.Match) -> str:
    """Toglie le parentesi di provenienza interna («(tabelle IUSENTRA)», «( /percorso)»); le altre restano."""
    contenuto = m[1]
    if contenuto.lstrip().startswith("/") or re.search(r"IUSENTRA|tabelle|catalogo|fonte interna", contenuto):
        return ""
    return m[0]


def senza_ripetizioni(testo: str) -> str:
    """Al telefono non si ripete in coda un riferimento già detto («… alle 10. RG 1234/2025, Tribunale di Bari.»)."""
    # Si divide solo dove comincia davvero una frase: il punto di «d.l.» o «art.» non la chiude.
    frasi = re.split(r"(?<=[.!?]) (?=[A-ZÀ-Ý«“\"(])", _spazi_semplici(testo))
    while len(frasi) > 1 and len(frasi[-1]) < 80 and frasi[-1].rstrip(".") in " ".join(frasi[:-1]):
        frasi.pop()
    testo = " ".join(frasi)
    return re.sub(r"\b([Ii])l (oggi|domani|dopodomani)\b", lambda m: m[2] if m[1] == "i" else m[2].capitalize(), testo)


_ROMANI = {"I": "prima", "II": "seconda", "III": "terza", "IV": "quarta", "V": "quinta", "VI": "sesta", "L": "lavoro",
           "U": "unite", "T": "tributaria"}
_LESSICO = [
    (r"\bSez(?:ioni)?\.?\s*Un(?:ite)?\.", "Sezioni Unite"),
    (r"\bCass(?:azione)?\.\s*(?:civ\.|civile)", "Cassazione civile"), (r"\bCass(?:azione)?\.\s*(?:pen\.|penale)", "Cassazione penale"),
    (r"\bCass\.", "Cassazione"), (r"\bCorte\s+[Cc]ost\.", "Corte costituzionale"), (r"\bCons\.\s*St(?:ato)?\.", "Consiglio di Stato"),
    (r"\b[Ss]ez\.\s*(VI|IV|V|III|II|I|L|U|T)\b", lambda m: "sezione " + _ROMANI[m[1]]),
    (r"\b[Ss]ent\.\s*(?=n\.|\d)", "sentenza "), (r"\b[Oo]rd\.\s*(?=n\.|\d)", "ordinanza "),
    (r"\b(sentenza|ordinanza|decreto(?: ingiuntivo)?|Sezioni Unite|Cassazione(?: civile| penale)?)\s*(?:n\.\s*)?(\d{1,6})/((?:19|20)\d\d)\b",
     r"\1 numero \2 del \3"),
    (r"\blett\.\s*([a-z])\)", r"lettera \1"), (r"\blett\.", "lettera"),
    (r"\b(?:ss|segg)\.", "e seguenti"), (r"\bc\.d\.", "cosiddetto"), (r"\bcfr\.", "si veda"), (r"\becc\.", "eccetera"),
    (r"\b[Tt]\.\s?[Uu]\.", "testo unico"), (r"\bG\.?d\.?P\.?(?=\s|$|,)", "giudice di pace"), (r"\bC\.?T\.?P\b\.?", "consulente di parte"),
    (r"\bc\.u\.", "contributo unificato"), (r"\bCPA(?= e IVA|,? IVA)", "cassa forense"),
    (r"\b[Ss]\.?\s?[Rr]\.?\s?[Ll]\b\.?", "esse erre elle"), (r"\b[Ss]\.?\s?[Pp]\.?\s?[Aa]\b\.?", "esse pi a"),
    (r"\bS\.?n\.?c\b\.?", "esse enne ci"), (r"\bS\.?a\.?s\b\.?", "esse a esse"),
    (r"€\s*", "euro "), (r"(?<=\d) ?(?:GG|gg)\b\.?", " giorni"), (r"\bINAMMISSIBILE\b", "inammissibile"),
    (r"\bIMPROCEDIBILE\b", "improcedibile"), (r"\bNULLO\b", "nullo"), (r"\bNULLA\b", "nulla"), (r"\bp\.\s?es\.", "per esempio"), (r"\bu\.s\.", "ultimo scorso"), (r"\bc\.m\.", "corrente mese"),
    (r"\bavv\.", "avvocato"), (r"\bAvv\.", "Avvocato"), (r"\bdott\.(?!ssa)", "dottor"), (r"\bDott\.(?!ssa)", "Dottor"),
    (r"\bproc\.\s*civ\.", "procedura civile"), (r"\bdisp\.\s*trans\.", "disposizioni transitorie"),
    (r"\bReg\.\s*(?:UE|CE)\b", "regolamento europeo"), (r"\bGDPR\b", "regolamento europeo sulla protezione dei dati"),
]


# Risposte di sistema di Lex AI che al telefono vanno dette come le direbbe un collaboratore dello studio.
_FRASI_DI_SISTEMA = [
    (r"^Non ho trovato dati reali sufficienti", "Su questo nel gestionale non trovo dati registrati."),
    (r"^Non risultano presìdi di notifica registrati", "Per questa pratica non risultano notifiche in corso o da completare."),
    (r"^Cabina operativa dello studio aggiornata",
     "Su questa domanda non ho una risposta verificata da darle a voce. Le lascio scritto il quadro dello studio; "
     "se vuole, me la riformuli citando la norma o l’istituto."),
    (r"^Indice Normattiva non disponibile", "In questo momento l’archivio delle norme non è consultabile. Riprovo tra poco, oppure apra Lex Normativa."),
    (r"^Il profilo attivo non consente", "Il suo profilo non è abilitato a questa consultazione: serve l’autorizzazione dell’amministratore dello studio."),
    (r"^Indica un solo fascicolo visibile", "Non ho capito di quale pratica si tratta. Mi dica il cliente o il numero di ruolo."),
]


def _predeposito_parlato(risposta: str) -> str:
    """Esito dei controlli prima del deposito (D.M. 44/2011 artt. 12 e 14) detto come lo riferirebbe un collaboratore."""
    m = re.search(r"Blocchi: (\d+); Avvisi: (\d+)", risposta)
    if not m:
        return ""
    blocchi, avvisi = int(m[1]), int(m[2])
    profilo = "Profilo pratica non determinato" in risposta or "profilo del fascicolo richiede conferma" in risposta
    parti = []
    if profilo:
        parti.append("Prima del deposito va confermato nel gestionale il profilo della pratica: senza quello non posso "
                     "verificare l’atto, la busta e gli allegati richiesti")
    if blocchi:
        parti.append(f"ci sono {blocchi} controlli bloccanti da risolvere" if blocchi > 1 else "c’è un controllo bloccante da risolvere")
    if avvisi:
        parti.append(f"e {avvisi} avvisi da guardare" if avvisi > 1 else "e un avviso da guardare")
    if not parti:
        return "I controlli prima del deposito sono superati: non ci sono blocchi né avvisi. Può procedere con firma e invio."
    if not blocchi and not avvisi:
        parti.append("per il resto non risultano blocchi né avvisi")
    testo = "; ".join(parti).replace("; e ", " e ")
    return testo[:1].upper() + testo[1:] + ". Il dettaglio dei controlli glielo lascio scritto."


def lessico_forense(testo: str) -> str:
    testo = re.sub(r"\b(è|sono) (dott\.ssa|dottoressa) ", r"\1 la dottoressa ", testo)
    testo = re.sub(r"\b(è) (dott\.|dottor) (?=[A-Z])", r"\1 il dottor ", testo)
    return _lessico(testo)


def _lessico(testo: str) -> str:
    """Abbreviazioni del linguaggio forense dette per intero (la sintesi vocale le leggerebbe lettera per lettera)."""
    for forma, sostituto in _LESSICO:
        testo = re.sub(forma, sostituto, testo)
    return testo


def dettagli_parlati(testo: str) -> str:
    """Titoli, preposizioni con gli uffici, telefoni e indirizzi email come si dicono a voce."""
    testo = re.sub(r"(?<=\w) c\. (?=[A-ZÀ-Ú])", " contro ", testo)
    testo = re.sub(r"\bdott\.ssa\b", "dottoressa", testo)
    testo = re.sub(r"\b[dD]ott\.(?=\s)", "dottor", testo)
    testo = re.sub(r"\bavv\.(?=\s)", "avvocato", testo)
    testo = sostituisci_email(testo, _indirizzo)
    testo = re.sub(r"(?<![\d/.,])(?:\+39\s?)?(?:0\d{1,3}|3\d{2})[\s.-]?\d{3,4}[\s.-]?\d{3,4}(?![\d/]|[.,]\d)", _telefono, testo)
    for regola, sostituti in _PREPOSIZIONI:
        testo = regola.sub(lambda m: sostituti[m[1]] + ("" if sostituti[m[1]].endswith("’") else " ") + m[2], testo)
    testo = _segno_tra_spazi(testo, "/", " o ")
    return senza_ripetizioni(del_lei(lessico_forense(_segno_tra_spazi(testo, "-", ", "))))


_VOCE_PEC = re.compile(r"(\d\d/\d\d/\d{4} alle \d\d:\d\d), da (.+?)\. Oggetto: (.+?)\.(?= \d\d/\d\d/\d{4} alle| Di’|$)")


def _elenco_pec_breve(testo: str) -> str:
    """Al telefono: il messaggio più recente per esteso, degli altri solo il mittente."""
    voci = list(_VOCE_PEC.finditer(testo))
    if len(voci) < 2:
        return testo
    altri = [f"uno da {v[2]}" for v in voci[1:]]
    coda = " Poi " + (", ".join(altri[:-1]) + " e " + altri[-1] if len(altri) > 1 else altri[0]) + "."
    return testo[:voci[0].end()] + coda + testo[voci[-1].end():]


def colloquio_parlato(testo: str, rif: date | None = None) -> str:
    """Versione parlata di una risposta del colloquio: stessi fatti, forma da telefonata."""
    if testo.startswith("PEC "):
        testo = _elenco_pec_breve(testo)
    parlato = importi_parlati(date_parlate(testo, rif))
    for regola, sostituto in _VUOTI:
        if regola.search(parlato):
            parlato = regola.sub(sostituto, parlato, count=1)
            break
    for regola, sostituto in _ELENCHI:
        parlato = regola.sub(sostituto, parlato, count=1)
    # Un solo impegno: «Domani ha un’udienza… Domani alle 10, …» diventa «…: alle 10, …».
    parlato = re.sub(r"^(\w+) (ha|è arrivato) (un’|un |una )([^.]+)\. \1 (alle [^,.]+)", r"\1 \2 \3\4: \5", parlato, flags=re.IGNORECASE)
    # Un solo elemento: «…ha una scadenza aperta. Domenica 20 dicembre, …» diventa «…aperta: domenica 20 dicembre, …».
    parlato = _un_solo_elemento(parlato)
    parlato = re.sub(r"^(.+?)\. Telefono: ([^.]+?)\. (?:PEC|Email): (\S+?)\.$", r"\1: il telefono è \2; l’indirizzo di posta certificata è \3.", parlato)
    parlato = re.sub(r"^([^.:]+?)\. Telefono: ([^.]+?)\.$", r"Il telefono di \1 è \2.", parlato)
    for regola, sostituto in _RITOCCHI:
        parlato = regola.sub(sostituto, parlato)
    return _maiuscole(dettagli_parlati(parlato.strip()))


# Il punto di «S.U.», «n.», «dep.» non chiude la frase: dopo non va la maiuscola («dep. giovedì», «S.U. n. 36197»).
_ABBREVIATA = re.compile(r"(?:\bS\.\s?U|\b(?:dep|n|nn|art|artt|sez|cass|cfr|sent|ord|lett|co|lav|civ|pen|disp|att)|\b(?:c\.\s?[cp]|c\.\s?p\.\s?[cp]|d\.\s?lgs))$", re.IGNORECASE)


def _maiuscole(testo: str) -> str:
    """Maiuscola a inizio frase dopo che una data è diventata «oggi» o «martedì 15 dicembre»."""
    return re.sub(r"(^|[.!?]\s+)([a-zàèéìòù])", lambda m: m[0] if m[1].startswith(".") and _ABBREVIATA.search(testo[:m.start()])
                  else m[1] + m[2].upper(), testo)


# Risposte del motore completo di Lex AI (chat): sezioni da lasciare solo scritte.
_SEZIONI_TECNICHE = re.compile(
    r"^[^\S\n]*(?:#+[^\S\n]*)?(?:\*+[^\S\n]*)?(?:quadro verificato|dato certo|ragionamento|qualità della risposta|fonti(?: [a-zà]+)?|"
    r"evidenze(?: [a-zà]+)?|contesto fonte|riferimenti|citazioni|avvertenze|dettaglio tecnico|metadati|"
    r"livello di affidabilit\w*|attendibilit\w*)\b", re.IGNORECASE | re.MULTILINE)
# Spazi «[^\S\n]» (mai l'a capo) e parti facoltative che iniziano con un segno: niente tempo quadratico (CodeQL 21/12/2026).
_INTESTAZIONI = re.compile(r"^[^\S\n]*(?:#+[^\S\n]*)?(?:\*+[^\S\n]*)?(?:sintesi operativa|in sintesi|risposta|sintesi|serve una precisazione)"
                           r"[^\S\n]*(?:\*+[^\S\n]*)?(?::[^\S\n]*)?$",
                           re.IGNORECASE | re.MULTILINE)


_OCCUPATO = re.compile(r"Hai già altre richieste a Lex in corso|Attendi che finiscano prima di inviarne")
_SOVRACCARICO = re.compile(r"Il server è sotto carico|La richiesta è stata interrotta per non bloccare")
_ASTENSIONE = re.compile(r"^(?:Le fonti disponibili non bastano|La richiesta richiede una verifica aggiuntiva)")


def importi_parlati(testo: str) -> str:
    """«€ 118,50» → «118 euro e 50 centesimi»; «€ 10.000,00» → «10.000 euro»."""
    def euro(m: re.Match) -> str:
        interi, cent = m[1], (m[2] or "00")
        return f"{interi} euro" + ("" if cent == "00" else f" e {int(cent)} centesimi")

    testo = re.sub(r"€\s?(\d{1,3}(?:\.\d{3})*|\d+)(?:,(\d{2}))?", euro, testo)
    testo = re.sub(r"\beuro\s?(\d{1,3}(?:\.\d{3})*|\d+)(?:,(\d{2}))?", euro, testo)
    return _importi_prima_di_euro(testo)


def testo_pulito(risposta: str) -> str:
    """Risposta di Lex AI senza markdown, per il riquadro scritto del colloquio."""
    testo = re.sub(r"```.*?```", " ", risposta, flags=re.DOTALL)
    testo = re.sub(r"!?\[([^\[\]]*)\]\([^()]*\)", r"\1", testo)
    testo = re.sub(r"\*\*|__|`", "", testo)
    testo = re.sub(r"^[^\S\n]*#+\s*", "", testo, flags=re.MULTILINE)
    testo = re.sub(r"^[^\S\n]*[-*•]\s+", "", testo, flags=re.MULTILINE)
    return re.sub(r"[ \t]+", " ", testo).strip()


_SEZIONE = re.compile(r"^[^\S\n]*\*\*([^*\n]{3,60})\*\*[^\n]*$", re.MULTILINE)


def _sezioni(risposta: str) -> dict[str, str]:
    """Sezioni della risposta di Lex AI con lo schema dell'avvocato (lex/harness/composizione.py)."""
    titoli = list(_SEZIONE.finditer(risposta))
    return {t[1].strip().lower(): risposta[t.end(): (titoli[i + 1].start() if i + 1 < len(titoli) else len(risposta))].strip()
            for i, t in enumerate(titoli)}


#: Parti di una risposta di diritto che si leggono a richiesta, nell'ordine in cui un collega le direbbe. Restano solo
#: scritte «Cosa ho capito», la giurisprudenza e le norme applicate (elenchi e indirizzi).
_SEZIONI_DA_LEGGERE = ("termini", "cosa fare", "come e perché", "avvertenze", "dubbi e dati da completare")


_DATO_MANCANTE = "Dato da acquisire:"


def _seguito_da_leggere(risposta: str, gia_detto: str) -> list[str]:
    """Le frasi delle altre parti della risposta non ancora dette: i termini, che cosa fare, il perché, i dubbi."""
    sezioni = _sezioni(risposta)
    detto = _spazi_semplici(testo_pulito(gia_detto))
    frasi: list[str] = []
    mancanti: list[str] = []
    for nome in _SEZIONI_DA_LEGGERE:
        testo = re.sub(r"(?m)^[^\S\n]*(?:\d+\.|\*[^*\n]{2,60}\*[^\S\n]*$)", "", sezioni.get(nome, ""))
        testo = re.sub(r"https?://\S+", "", testo_pulito(testo))
        for riga in (r.strip().removeprefix("Giurisprudenza letta — ") for r in testo.split("\n") if r.strip()):
            if riga.startswith(_DATO_MANCANTE):
                mancanti.append(riga[len(_DATO_MANCANTE):].strip(" ."))
            elif riga not in detto:
                frasi.append(riga if riga.endswith((".", "!", "?")) else riga + ".")
    if mancanti:  # un solo elenco, come lo direbbe una persona
        frasi.append("Per completare il quadro mi servono: " + "; ".join(dict.fromkeys(mancanti)) + ".")
    return list(dict.fromkeys(frasi))


def _sezione_per_la_domanda(risposta: str, domanda: str) -> str:
    """La sezione che risponde alla domanda: Termini per «entro quando», Cosa fare per «cosa devo fare», poi Conclusione."""
    sezioni = _sezioni(risposta)
    if not sezioni:
        return ""
    d = domanda.lower()
    chiede_termine = bool(re.search(r"entro quan|termin|quando (?:si|devo|scade)|scadenz|quanto tempo|quanti giorni", d))
    # La regola prima delle eccezioni: se il termine è già nella conclusione si comincia da lì (26/12/2026).
    nella_conclusione = bool(_DURATA.search(sezioni.get("conclusione", "")))
    ordine = (["termini"] if chiede_termine and not nella_conclusione else []) + \
             (["cosa fare"] if re.search(r"cosa (?:devo|dovrei|posso) fare|come (?:procedo|faccio|mi muovo)|"
                                          r"cosa (?:mi )?consigli|prepar", d) else []) + ["conclusione", "cosa fare", "termini"]
    for nome in ordine:
        if sezioni.get(nome):
            righe = [re.sub(r"^\s*(?:[-*•]|\d+\.)\s*", "", r) for r in sezioni[nome].splitlines() if r.strip()]
            if chiede_termine:
                # La sostanza prima: a «entro quando?» si risponde subito con la data calcolata, poi con la regola.
                calcolate = [re.sub(r"^\s*(?:[-*•]|\d+\.)\s*", "", r) for sezione in sezioni.values()
                             for r in sezione.splitlines() if _SCADENZA_CALCOLATA.search(r)]
                righe = list(dict.fromkeys(calcolate + righe))
            return " ".join(r if r.rstrip().endswith((".", "!", "?")) else r.rstrip() + "." for r in righe)
    return ""


_DURATA = re.compile(r"\b(?:giorni|mesi|anni|un anno)\b")
_SCADENZA_CALCOLATA = re.compile(r"\bentro (?:il |(?:lunedì|martedì|mercoledì|giovedì|venerdì|sabato|domenica) )?\d{2}/\d{2}/\d{4}")
_CHIEDE_IL_RESTO = re.compile(r"^(?:si|sì|certo|certamente|volentieri|va bene|d accordo|prego|ok|okay)?,? ?(?:grazie,? ?)?"
                              r"(?:(?:leggi(?:mi|melo)?|mi legga|legga|continua|continui|prosegui|prosegua|vai avanti|vada avanti|avanti)"
                              r"(?: pure)?(?: (?:anche )?(?:il resto|tutto|il seguito|la risposta completa))?|il resto|anche il resto)?[.!]?$")
OFFERTA_DEL_RESTO = "Se vuole, le leggo anche il resto."


def chiede_il_resto(domanda: str) -> bool:
    """«Sì», «continua», «leggimi il resto»: l'avvocato accetta l'offerta di ascoltare il seguito della risposta."""
    piano = " ".join((domanda or "").lower().replace("’", " ").replace("'", " ").split())
    return bool(piano) and bool(_CHIEDE_IL_RESTO.match(piano))


def resto_parlato(resto: str, rif: date | None = None, massimo: int = 600) -> tuple[str, str]:
    """Seguito di una risposta lunga: (porzione da dire adesso, quello che resta ancora da leggere).

    ``resto`` è il testo scritto avanzato da ``lex_parlato(..., resto=[])``. La porzione chiude con l'offerta di
    proseguire solo se avanza altro. Chi governa il colloquio conserva il resto nel proprio stato e richiama
    questa funzione quando ``chiede_il_resto(domanda)`` è vero.
    """
    frasi = [f.strip() for f in re.split(_CONFINE_DI_FRASE, _spazi_semplici(resto or "")) if f.strip()]
    detto, avanzo = "", []
    for indice, frase in enumerate(frasi):
        if detto and len(detto) + len(frase) > massimo:
            avanzo = frasi[indice:]
            break
        detto = f"{detto} {frase}".strip()
    detto = _riferimenti_nella_frase(detto)
    detto = _maiuscole(dettagli_parlati(date_parlate(importi_parlati(detto), rif)))
    if avanzo and detto:
        detto += " " + OFFERTA_DEL_RESTO
    return detto, " ".join(avanzo)


# Il riferimento di legge fra parentesi resta con la frase che lo precede: non è l'inizio di una frase nuova.
_CONFINE_DI_FRASE = r"(?<![A-Z]\.)(?<=[.!?]) (?=[A-ZÀÈÉÌÒÙ«\"(])(?!\(artt?\.)"


def _riferimenti_nella_frase(testo: str) -> str:
    """«…di mediazione. (art. 5 d.lgs. 28/2010)» → «…di mediazione (art. 5 d.lgs. 28/2010).»"""
    return re.sub(r"\.[^\S\n]*(\(artt?\.(?:[^()]|\([^()]*\))*\))\.?", r" \1.", testo)


def _senza_voci_con_indirizzo(testo: str) -> str:
    """Le voci di elenco con un indirizzo internet restano scritte: a voce non si leggono."""
    def di_troppo(riga: str) -> bool:
        return riga.lstrip().startswith(("-", "•")) and ("http://" in riga or "https://" in riga)

    return "\n".join("" if di_troppo(riga) else riga for riga in testo.split("\n"))


def _righe_come_frasi(testo: str) -> str:
    """Le righe si uniscono in un solo discorso: una riga senza segno finale seguita da una che comincia con la
    maiuscola è un titolo o una frase a sé, e prende il punto («Termine per l'appello. Il termine breve…»)."""
    righe = [riga.strip() for riga in testo.split("\n") if riga.strip()]
    for indice, riga in enumerate(righe[:-1]):
        if riga[-1] not in ".?!:;…»\"')" and righe[indice + 1][:1].isupper():
            righe[indice] = riga + "."
    return " ".join(righe)


# Resoconto tecnico dell'agenda scritto da Lex AI: a voce si dicono i numeri, senza intestazioni (27/12/2026).
_AGENDA_DI_LEX = re.compile(r"Periodo: ([^\n]{1,120})\.\s{1,3}Scadenze consultabili: (\d{1,4}) \(([^)\n]{0,60})\)\.\s{1,3}"
                            r"Impegni agenda consultabili: (\d{1,4})\.")


def _agenda_di_lex(m: re.Match, rif: date | None) -> str:
    una, piu = (("scadenza già passata e ancora aperta", "scadenze già passate e ancora aperte") if "già scaduti" in m[3]
                else ("scadenza aperta", "scadenze aperte"))
    scadenze, impegni = int(m[2]), int(m[4])
    quando = _quando(date_parlate(m[1], rif))
    if not scadenze and not impegni:
        return f"{quando} non ha {piu} né appuntamenti in agenda."
    detto = f"ha {_quanti(scadenze, una, piu)}" if scadenze else f"non ha {piu}"
    return f"{quando} {detto} e {'ha ' + _quanti(impegni, 'appuntamento', 'appuntamenti') if impegni else 'non ha appuntamenti'} in agenda."


def lex_parlato(risposta: str, rif: date | None = None, massimo: int = 420, domanda: str = "",
                resto: list[str] | None = None) -> str:
    """Parte discorsiva di una risposta di Lex AI, breve e con le date dette a voce.

    Se si passa ``resto`` (un elenco vuoto), vi si trovano dopo la chiamata le frasi discorsive non dette perché
    la risposta era lunga: la risposta parlata chiude allora con l'offerta di leggerle (``OFFERTA_DEL_RESTO``) e
    il seguito si ottiene con ``resto_parlato``. Senza ``resto`` il comportamento è quello di sempre.
    Codici fiscali, IBAN e targhe si dicono lettera per lettera solo se la domanda lo chiede.
    """
    if controlli := _predeposito_parlato(risposta):
        return controlli
    mirata = _sezione_per_la_domanda(risposta, domanda)
    testo = mirata or risposta
    sezione = _SEZIONI_TECNICHE.search(testo)
    tecnica = bool(sezione)
    if sezione:
        testo = testo[:sezione.start()]
    testo = _AGENDA_DI_LEX.sub(lambda m: _agenda_di_lex(m, rif), testo)
    testo = _INTESTAZIONI.sub("", testo)
    testo = _SEZIONE.sub("", testo)
    # Note di metodo e di provenienza: restano scritte, al telefono non si dicono.
    testo = re.sub(r"(?m)^[^\S\n]*_?Fonte(?: ufficiale)?:.*$", "", testo)
    testo = re.sub(r"(?m)^[^\S\n]*>[^\S\n]*", "", testo)
    testo = re.sub(r"(?m)^[^\S\n]*(?:-[^\S\n]*)?Domanda sul fascicolo aperto:[^\n]*?\.[^\S\n]*$", "", testo)
    # Riferimenti scritti e titoli condizionali: restano nella risposta scritta, a voce non hanno senso («…codice
    # della strada Questi riferimenti sono pertinenti all'ipotesi. Normattiva — art. 201…:», prova del 25/12/2026).
    testo = _senza_voci_con_indirizzo(testo)
    testo = re.sub(r"(?m)^[^\S\n]*\*\*Se il caso riguarda [^\n]*\*\*[^\S\n]*$", "", testo)
    testo = testo.replace("Questi riferimenti sono pertinenti all'ipotesi. ", "")
    testo = re.sub(r"(?<![*\w])[*_]([^*_\n]{2,60})[*_](?![*\w])", r"\1:", testo)
    testo = testo_pulito(testo)
    testo = re.sub(r"https?://\S+", "", testo)
    testo = _righe_come_frasi(testo)
    if not testo:
        testo = testo_pulito(risposta).split("\n", 1)[0]
    if _OCCUPATO.search(risposta):
        return "Sto ancora finendo la ricerca di prima. Mi dia un attimo e me lo richieda."
    if _SOVRACCARICO.search(risposta):
        return "In questo momento la ricerca è lenta e l’ho interrotta. Me lo richiede tra un minuto?"
    if _ASTENSIONE.search(testo):
        return ("Su questo non ho fonti abbastanza sicure per risponderle a voce. "
                "Le ho lasciato scritto che cosa manca.")
    testo = importi_parlati(scelta_parlata(testo))
    if re.search(r"\bIntende [^?]+\?$", testo):
        return _maiuscole(dettagli_parlati(testo))
    frasi = [f for f in re.split(_CONFINE_DI_FRASE, _spazi_semplici(testo)) if f]
    parlato, troncato = "", False
    for indice, frase in enumerate(frasi):
        frase = frase.strip()
        if not frase:
            continue
        if parlato and len(parlato) + len(frase) > massimo:
            troncato = True
            if resto is not None:
                resto.extend(f.strip() for f in frasi[indice:] if f.strip())
            break
        parlato = f"{parlato} {frase}".strip()
    parlato = re.sub(r"[^\S\n]?\(([^()]*)\)", _senza_parentesi_interne, parlato)
    parlato = re.sub(r"\s/[a-z0-9_-]+(?:/[a-z0-9_?=&-]*)*", "", parlato)
    parlato = _riferimenti_nella_frase(parlato)
    parlato = re.sub(r"\.{2,}", ".", parlato)
    parlato = _maiuscole(dettagli_parlati(date_parlate(_ipotesi_detta(risposta) + parlato, rif)))
    for scritto, detto in _FRASI_DI_SISTEMA:
        if re.search(scritto, parlato):
            return detto
    if m := re.match(r"Fonti operative pertinenti trovate: (\d+)\.?$", parlato):
        return f"Ho trovato {m[1]} fonti pertinenti: le ho messe per iscritto qui sotto, con i punti principali."
    if chiede_lettura_per_esteso(domanda):
        parlato = codici_riservati(parlato, per_esteso=True)
    if mirata and resto is not None:
        resto.extend(_seguito_da_leggere(risposta, mirata))
    if resto:
        parlato += " " + OFFERTA_DEL_RESTO
    elif troncato or tecnica or mirata:
        parlato += " Il dettaglio completo glielo lascio scritto qui sotto."
    return parlato


_GIORNO_DETTO = r"(lunedì|martedì|mercoledì|giovedì|venerdì|sabato|domenica)"
# Frasi del quadro della pratica che servono a chi legge lo schermo, non a chi ascolta al telefono.
_SOLO_A_SCHERMO = re.compile(r"^(?:Ultimo file caricato,|Per esaminare il contenuto dica|Lo stato indicato è )")


def quadro_parlato(parlato: str) -> str:
    """Quadro della pratica detto al telefono: gli stessi fatti, senza istruzioni da schermo né ripetizioni.

    Il testo scritto resta completo. A voce non si dicono il nome dell'ultimo file, le istruzioni «dica analizza
    documento uno», lo stato tecnico del deposito e il codice numerico dell'oggetto; l'annotazione futura e l'ultimo
    deposito non si ripetono quando la stessa data è già stata detta (prima scadenza aperta, ultima attività).
    """
    if not parlato.startswith("Ho consultato il fascicolo "):
        return parlato
    frasi = re.split(r"(?<=[.?!]) (?=[A-ZÈL’«])", parlato)
    scadenza = next((f for f in frasi if f.startswith("La prima scadenza aperta che vedo è ")), "")
    attivita = next((f for f in frasi if f.startswith("Ultima attività registrata ")), "")
    dette = []
    for frase in frasi:
        if _SOLO_A_SCHERMO.match(frase):
            continue
        if frase.startswith("Annotazione futura del ") and scadenza:
            giorno = re.search(_GIORNO_DETTO + r" \d{1,2} \w+(?: \d{4})?", frase)
            if giorno and giorno[0] in scadenza:
                continue
        if frase.startswith("L’ultimo deposito registrato è del ") and "eposito" in attivita:
            giorno = re.search(_GIORNO_DETTO + r" \d{1,2} \w+(?: \d{4})?", frase)
            if giorno and giorno[0] in attivita:
                continue
        frase = re.sub(r"^L’oggetto è: \d{4,7}[,\s-]+", "L’oggetto è ", frase)
        frase = re.sub(r"\bregistrata al " + _GIORNO_DETTO, r"registrata \1", frase)
        frase = re.sub(r"\b(futura|è) del " + _GIORNO_DETTO, r"\1 di \2", frase)
        dette.append(frase)
    return " ".join(dette)
