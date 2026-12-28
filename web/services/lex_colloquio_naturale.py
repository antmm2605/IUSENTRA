"""Conversazione naturale di Lex parla: il modello piccolo capisce e parla, i dati li legge il software.

Richiesta dell'avvocato del 24/12/2026: «una conversazione naturale, come se parlassi realmente con una persona».
Il colloquio a regole (``lex_colloquio_studio``) resta l'unica fonte dei dati: agenda, scadenziario, anagrafiche,
PEC e fascicoli si leggono solo da lì, con i permessi dell'utente. Il modello locale dello studio (Ollama sullo
stesso host, mai un servizio esterno: i dati dei clienti non escono dallo studio) fa due cose sole:

* ``capisci``: trasforma una frase detta liberamente («tirami fuori i dati di Rossi») in una richiesta che il
  colloquio sa leggere («anagrafica del cliente Rossi»); mai ordini, mai nomi che l'avvocato non ha detto;
* ``parla``: dice la risposta dei dati come la direbbe una segretaria al telefono. La voce si usa solo se ogni
  numero e ogni nome che contiene si trova nei dati e se non perde «perentorio» o una negazione; altrimenti resta
  la risposta dei dati, identica.

Base normativa: nessuna funzione nuova sui dati; principio delle fonti certe (``lex/guards``) e art. 5 GDPR
(minimizzazione: elaborazione solo sul runtime locale dello studio).
"""
from __future__ import annotations

import logging
import os
import re
import unicodedata
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from flask import current_app, has_request_context

from lex.ambito_domande import tocca_diritto_o_studio
from web.services import lex_voce_motore as motori

_log = logging.getLogger(__name__)
ATTESA_PREDEFINITA = 12.0
RISPOSTA_MASSIMA = 1500

_ORDINI = re.compile(r"\b(?:elimina|cancella|crea|invia|manda|sposta|modifica|deposita|firma|notifica|aggiungi|"
                     r"segna|scrivi|annulla|paga|registra)\w*\b", re.IGNORECASE)

# Le sole richieste di lettura che il modello può proporre (revisione di sicurezza del 24/12/2026): un «sì», una
# conferma o un ordine non diventano mai la domanda dell'avvocato.
_FORME_DI_LETTURA = re.compile(
    r"(?:impegni|udienz[ae]|prossima udienza|appuntamenti|scadenze|pec(?: non lette| ricevute)?|anagrafica|recapiti|"
    r"fascicoli|depositi)(?: [\w'’/àèéìòù]+){0,8}|continua", re.IGNORECASE)
# Fonti costruite dai dati strutturati dello studio: solo le loro risposte si riformulano.
FONTI_RIFORMULABILI = ("Agenda e scadenziario", "Agenda", "Scadenziario", "Anagrafica")
_NEGAZIONI = re.compile(r"\b(?:non|nessun\w*|niente|liber\w*)\b")
_ESITI = ("annull", "rinvi", "revoc", "soppress", "cancellat", "saltat", "sospes", "differi", "spostat", "posticip",
          "anticip")

_INIZI_COMUNI = set("""allora poi infine inoltre ecco si sì no certo bene ok vuole desidera le la il lo gli ha c'è ci
per in nella nel non mi ma e quindi oggi domani dopodomani lunedì martedì mercoledì giovedì venerdì sabato domenica
prima dopo questa questo nessun nessuna tutto avvocato buongiorno buonasera purtroppo attenzione infatti alle al dal
del della una un uno due tre quattro cinque sei sette otto nove dieci intanto perfetto subito sempre anche invece
come cosa chi dove quando risulta risultano trovo vedo ho abbiamo nessuno niente c'era ce l'udienza l'appuntamento
lei lui inizio comincio partiamo dunque comunque solo soltanto più già ancora siamo sono è era sarà mentre""".split())

_CAPISCI = """Sei la segretaria di uno studio legale italiano. L'avvocato ti parla al telefono.
Trasforma la sua ultima frase in UNA richiesta breve, scelta tra queste forme (sostituisci le parti tra < >):
- impegni di oggi | impegni di domani | impegni di <giorno della settimana> | impegni della prossima settimana | impegni di questa settimana
- udienze di <periodo> | prossima udienza | appuntamenti di <periodo> | scadenze di <periodo> | scadenze scadute
- pec non lette di oggi | pec ricevute <periodo>
- anagrafica del cliente <nome e cognome> | recapiti del cliente <nome e cognome> | fascicoli del cliente <nome e cognome>
- prossima udienza della pratica <cliente o numero di ruolo> | depositi della pratica <cliente o numero di ruolo>
- continua
Usa la conversazione precedente per capire i seguiti («e domani?»). Usa solo nomi detti dall'avvocato.
«La settimana dopo», «la settimana che viene», «la settimana successiva» sono la prossima settimana; «questa
settimana» è solo quella in corso; «cosa devo fare», «cosa ho», «come sono messo» chiedono gli impegni.
Se la frase non ha senso compiuto (parole storpiate dal riconoscimento vocale, come «Fori P3, per favore»),
rispondi solo: NON CAPITO.
Se la frase non riguarda lo studio, i clienti, le pratiche, l'agenda o il diritto, ma la vita di tutti i giorni
(meteo, traffico, auto, spesa, cucina, sport, viaggi, salute, regali, cultura generale), rispondi solo: FUORI.
Non è FUORI se chiede se l'avvocato ha tempo o è libero (è l'agenda), né se una persona potrebbe chiederla a un
avvocato (danni, incidenti, contratti, multe, lavoro, famiglia, casa, vicini, condominio, tasse, termini).
Se la frase non corrisponde a nessuna forma o chiede di modificare dati, rispondi solo: NESSUNA.
Rispondi con la sola richiesta, senza altre parole."""

_PARLA = """Sei Lex, la segretaria di uno studio legale italiano, al telefono con l'avvocato.
Ti do la domanda dell'avvocato e i DATI letti dal gestionale. Rispondi come una persona vera: frasi brevi e
naturali, tono cordiale e professionale, dai del lei. Prima il quadro, poi i dettagli più importanti.
Comincia subito dalla risposta, come chi risponde al telefono: niente «Certo», «Ok», «Perfetto», «Allora» o «Ecco»
in apertura.
Regole ferme: usa solo i fatti dei DATI; non aggiungere date, orari, numeri, nomi o fatti che non ci sono;
mantieni ogni «termine perentorio» e ogni negazione; non dire «secondo i dati» e non usare elenchi puntati.
Leggi a voce TUTTI gli elementi dei DATI, uno per uno, con giorno, orario, numero di ruolo e nome: l'avvocato
vuole ascoltare il dettaglio completo, non solo il riassunto.
Non fare domande né offerte che non sono nei DATI: se i DATI finiscono con una domanda, chiudi con quella domanda;
altrimenti chiudi senza domanda. Scrivi in italiano corretto.

Esempio.
DATI: Domani ha 1 udienza e 1 scadenza. Domani alle 09:30, udienza RG 12/2026, Tribunale di Bari. Domani, scade
memoria per Anna Neri, RG 12/2026, termine perentorio.
Risposta: Domani ha un'udienza alle 09:30 al Tribunale di Bari, RG 12/2026. Nella stessa causa scade anche la memoria
di Anna Neri, ed è un termine perentorio."""


def attivo() -> bool:
    """Acceso nelle chiamate reali; spento nei test del colloquio e con ``PCT_LEX_VOCE_NATURALE=0``."""
    if not has_request_context() or current_app.testing:
        return False
    valore = current_app.config.get("LEX_COLLOQUIO_NATURALE")
    if valore is not None:
        return bool(valore)
    return os.getenv("PCT_LEX_VOCE_NATURALE", "1").strip() not in {"0", "false", "no"}


def prepara() -> None:
    """All'inizio del turno: carica in sottofondo il modello della voce se serve (vedi ``lex_voce_motore``)."""
    if attivo():
        motori.prepara()
        motori.prepara_significati()


def _attesa() -> float:
    try:
        return float(os.getenv("PCT_LEX_VOCE_NATURALE_ATTESA", "") or ATTESA_PREDEFINITA)
    except ValueError:
        return ATTESA_PREDEFINITA


def _piano(testo: str) -> str:
    testo = unicodedata.normalize("NFKD", str(testo or "")).encode("ascii", "ignore").decode().casefold()
    return re.sub(r"[^a-z0-9]+", " ", testo).strip()


def _numeri(testo: str) -> set[int]:
    return {int(n) for n in re.findall(r"\d+", testo or "")}


def _nomi(testo: str) -> list[tuple[str, bool]]:
    """Parole con l'iniziale maiuscola e se aprono la frase (lì la maiuscola non dice che è un nome)."""
    parole = []
    for inizio, parola in ((m.start(), m.group()) for m in re.finditer(r"[A-ZÀ-Ý][\wÀ-ÿ'’]*", testo or "")):
        prima = testo[:inizio].rstrip()
        parole.append((parola, not prima or prima[-1] in ".!?:;«\"(—-"))
    return parole


def _conversazione(storia: list) -> list[dict[str, str]]:
    messaggi = []
    for turno in (storia or [])[-3:]:
        if isinstance(turno, (list, tuple)) and len(turno) == 2:
            # Al modello va solo ciò che ha detto l'avvocato: le risposte possono riportare testi scritti da altri
            # (oggetti di PEC, documenti), che non devono mai diventare istruzioni (revisione del 24/12/2026).
            messaggi += [{"role": "user", "content": str(turno[0])}, {"role": "assistant", "content": "(Ho risposto.)"}]
    return messaggi


# Frase senza senso compiuto, di solito storpiata dal riconoscimento vocale: si chiede di ripeterla invece di cercarla
# (prova a voce del 25/12/2026: «Fori P3, per favore.» finiva a Lex AI e la risposta arrivava dopo 28 s).
NON_CAPITA = "NON CAPITO"
# Domanda di vita quotidiana («dove compro un caricabatterie?»): la chiamata risponde onestamente che su questo non sa
# aiutare, invece di cercare negli archivi (scelta dell'avvocato del 25/12/2026, vedi ``lex_colloquio_vita``).
FUORI_AMBITO = "FUORI"
# Una richiesta della posta deve avere un appiglio in ciò che l'avvocato ha detto: a «incidente… chi paga i danni?» e
# «multa… posso fare ricorso?» il modello proponeva «pec non lette di oggi» (prova del 25/12/2026).
_POSTA_PROPOSTA = re.compile(r"pec\b", re.IGNORECASE)
_POSTA_DETTA = re.compile(r"\b(?:pec|posta|messagg\w*|mail|email|comunicazion\w*|notific\w*|cancelleri\w*|"
                          r"arrivat\w*|ricevut\w*|letter\w*)\b")
# Lo stesso per l'agenda: a chi raccontava una caduta al supermercato il modello proponeva «impegni di oggi» (telefonata
# del 28/12/2026). Serve una parola del tempo o dell'agenda, oppure un seguito brevissimo («e poi?»).
_AGENDA_PROPOSTA = re.compile(r"(?:impegni|udienz[ae]|prossima udienza|appuntamenti|scadenze)\b", re.IGNORECASE)
_AGENDA_DETTA = re.compile(
    r"\b(?:impegn\w*|udienz\w*|appuntament\w*|scad\w*|agenda|calendario|programma\w*|giornata|giorno|settimana|mese|"
    r"oggi|domani|dopodomani|ieri|stamattina|stasera|mattin\w*|pomeriggi\w*|sera|dopo|poi|prossim\w*|luned\w*|marted\w*|"
    r"mercoled\w*|gioved\w*|venerd\w*|sabat\w*|domenic\w*|liber[oaie]|occupat\w*|termin[ei]|tribunale|causa|cause|"
    r"cosa (?:ho|abbiamo|devo|dobbiamo|c e|mi aspetta)|(?:devo|dobbiamo) (?:fare|andare|vedere|incontrare|sentire)|"
    r"(?:come|dove) (?:sono|siamo|sto) (?:messo|messa|messi|con)|ho (?:qualcosa|qualche|altro|niente)|chi (?:vedo|viene|arriva))\b")


def capisci(domanda: str, storia: list) -> str | None:
    """La richiesta che il colloquio sa leggere, ``NON_CAPITA`` se la frase non ha senso compiuto, o None se il
    modello non l'ha capita con certezza."""
    if not attivo() or not str(domanda or "").strip() or (motore := motori.scegli()) is None:
        return None
    messaggi = [{"role": "system", "content": _CAPISCI}, *_conversazione(storia), {"role": "user", "content": domanda}]
    try:
        uscita = (motori.chiama(messaggi, massimo=40, attesa=_attesa(), motore=motore) or "").strip().strip("\"«»'.").splitlines()
    except motori.Lento:
        motori.rallentato(motore)
        return None
    richiesta = uscita[0].strip() if uscita else ""
    if richiesta.upper() == NON_CAPITA:
        return NON_CAPITA
    if richiesta.upper() == FUORI_AMBITO:
        # Il modello piccolo può sbagliare: una parola del diritto o dello studio basta a lasciare la domanda a Lex.
        return None if tocca_diritto_o_studio(domanda) else FUORI_AMBITO
    if not richiesta or len(richiesta) > 120 or "NESSUNA" in richiesta.upper() or _ORDINI.search(richiesta):
        return None
    if not _FORME_DI_LETTURA.fullmatch(richiesta):
        return None
    detto = _piano(" ".join([domanda] + [str(t[0]) for t in storia or [] if isinstance(t, (list, tuple)) and t]))
    if _POSTA_PROPOSTA.match(richiesta) and not _POSTA_DETTA.search(detto):
        return None
    if _AGENDA_PROPOSTA.match(richiesta) and len(domanda.split()) > 3 and not _AGENDA_DETTA.search(_piano(domanda)):
        return None
    richiesta = richiesta[:1].lower() + richiesta[1:]
    for parola, _ in _nomi(richiesta):
        if _piano(parola) not in detto.split():
            return None
    if _piano(richiesta) == _piano(domanda):
        return None
    return richiesta


def _esiti_per_frase(voce: str, dati: str) -> bool:
    """Una negazione o un annullamento detto su un'udienza (RG, orario) deve stare nella frase dei dati della stessa."""
    frasi_dati = [_piano(f) for f in re.split(r"(?<=[.;:?!])\s+", dati)]
    for frase in re.split(r"(?<=[.;:?!])\s+", voce):
        piana = _piano(frase)
        esiti = [r for r in _ESITI if re.search(rf"\b{r}\w*", piana)] + (["nega"] if _NEGAZIONI.search(piana) else [])
        if not esiti:
            continue
        for token in re.findall(r"\d{1,7}/\d{4}|\d{1,2}:\d{2}", frase):
            stesse = [f for f in frasi_dati if _piano(token) in f]
            for esito in esiti:
                prova = _NEGAZIONI if esito == "nega" else re.compile(rf"\b{esito}\w*")
                if stesse and not any(prova.search(f) for f in stesse):
                    return False
    return True


_SETTIMANA = ("lunedi", "martedi", "mercoledi", "giovedi", "venerdi", "sabato", "domenica")
_RELATIVI = {"ieri": -1, "oggi": 0, "stamattina": 0, "stasera": 0, "stanotte": 0, "domani": 1, "dopodomani": 2}
_GIORNI_DETTI = re.compile(rf"\b(?:{'|'.join(_RELATIVI)}|{'|'.join(_SETTIMANA)})\b")
_GIORNO_E_NUMERO = re.compile(rf"\b({'|'.join(_SETTIMANA)}),? (\d{{1,2}})\b")


def _oggi() -> date:
    return datetime.now(ZoneInfo("Europe/Rome")).date()


def _date_in_cifre(dati: str) -> list[date]:
    date_lette = []
    for g, m, a in re.findall(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b", dati):
        try:
            date_lette.append(date(int(a), int(m), int(g)))
        except ValueError:
            continue
    return date_lette


def _giorni_ammessi(dati: str) -> tuple[set[str], set[tuple[str, int]]]:
    """Giorni che la voce può dire: quelli scritti nei dati e quelli delle date in cifre («28/12/2026» è un lunedì, ed è
    «domani» se oggi è il 27). Mai quelli della sola domanda: «ho qualcosa domani?» non rende vero «domani scade…»."""
    piano = _piano(dati)
    giorni = set(_GIORNI_DETTI.findall(piano))
    coppie = {(g, int(n)) for g, n in _GIORNO_E_NUMERO.findall(piano)}
    oggi = _oggi()
    for giorno in _date_in_cifre(dati):
        giorni.add(_SETTIMANA[giorno.weekday()])
        coppie.add((_SETTIMANA[giorno.weekday()], giorno.day))
        giorni.update(parola for parola, scarto in _RELATIVI.items() if giorno == oggi + timedelta(days=scarto))
    return giorni, coppie


def _giorni_fedeli(voce: str, dati: str) -> bool:
    giorni, coppie = _giorni_ammessi(dati)
    piano = _piano(voce)
    detti = {(g, int(n)) for g, n in _GIORNO_E_NUMERO.findall(piano)}
    return set(_GIORNI_DETTI.findall(piano)) <= giorni and detti <= coppie


_ATTACCO = re.compile(r"^(?:(?:ok|okay|certo|certamente|allora|ecco|dunque|bene|benissimo|perfetto|d[’']accordo|"
                     r"va bene)\s*[,.:;!]\s*|avvocato\s*[.!]\s*)+", re.IGNORECASE)


def _senza_attacco(voce: str) -> str:
    """Senza «Ok, perfetto.», «Certo.», «Allora, ecco:» in apertura: chi risponde al telefono comincia dalla risposta
    (prova a voce del 25/12/2026). «Sì» e «No» restano: sono la risposta."""
    resto = _ATTACCO.sub("", voce).strip()
    return resto[:1].upper() + resto[1:] if resto else voce


# Prime parole che si possono scrivere minuscole dopo «Sì,» o «No,»; un nome proprio resta maiuscolo dopo «No.».
_MINUSCOLA_SICURA = frozenset("""lunedì martedì mercoledì giovedì venerdì sabato domenica oggi domani dopodomani
stamattina stasera questa questo la il lo le gli un una uno ha non c'è ci scade scadono alle nella nel per in è
risulta risultano""".split())


def _domande_dei_dati(voce: str, dati: str) -> str:
    """Solo le domande dei dati, dette come nei dati: un'offerta inventata dal modello («vuole che le prepari il
    riepilogo?») il colloquio non la saprebbe mantenere al «sì» (25/12/2026).

    Dati che finiscono con una domanda: la voce chiude con quella domanda. Dati senza domande: la voce non ne fa.
    Una domanda a metà dei dati (una scelta fra più voci) lascia la voce com'è.
    """
    frasi = [f for f in re.split(r"(?<=[.!?])\s+", voce.strip()) if f]
    tenute = [f for f in frasi if not f.endswith("?")]
    if not tenute:
        return voce
    testo = dati.rstrip()
    if testo.endswith("?"):
        # L'ultima frase dei dati, dal segno di fine frase precedente: ricerca lineare. Con «[^.?!]*\?» il tempo
        # cresceva col quadrato della lunghezza su testo dell'utente (CodeQL py/polynomial-redos, 25/12/2026).
        fine = len(testo) - 1
        inizio = max(testo.rfind(segno, 0, fine) for segno in ".?!")
        domanda = testo[inizio + 1:].strip()
        return " ".join(tenute + [domanda[:1].upper() + domanda[1:]])
    return " ".join(tenute) if "?" not in dati else voce


def _con_risposta(voce: str, dati: str) -> str:
    """Il «Sì» o il «No» con cui comincia la risposta scritta resta anche nella voce: una persona risponde prima sì o no
    («E lunedì ho tempo?» → «No, lunedì 28 scade…»; prova a voce h3 del 25/12/2026). Viene dai dati, non dal modello."""
    risposta = re.match(r"(Sì|No),\s", dati)
    if not risposta or re.match(r"(?:sì|si|no)\b", voce, re.IGNORECASE):
        return voce
    prima = voce.split(maxsplit=1)[0].strip(",.:;").lower() if voce.split() else ""
    if prima in _MINUSCOLA_SICURA:
        return f"{risposta.group(1)}, {voce[:1].lower()}{voce[1:]}"
    return f"{risposta.group(1)}. {voce}"


# La segretaria dà del lei: «avete», «vostro», «hai», «puoi» non sono il suo registro (prova del 25/12/2026, sera:
# «La prossima settimana avete una scadenza»). Con queste forme resta la frase dei dati.
_ALTRO_REGISTRO = re.compile(r"\b(?:avete|siete|potete|dovete|volete|vostr[oaie]|hai|puoi|devi|vuoi|tuo|tua|tuoi|tue)\b")


def _fedele(voce: str, dati: str, domanda: str) -> bool:
    """La voce dice solo ciò che i dati dicono: numeri, nomi, «perentorio» e negazioni."""
    fonte = f"{dati} {domanda}"
    if not _numeri(voce) <= _numeri(fonte):
        return False
    noto = set(_piano(fonte).split())
    nomi = _nomi(voce)
    for indice, (parola, apre) in enumerate(nomi):
        semplice = _piano(parola)
        # A inizio frase la maiuscola è grammatica («Ottimo», «Purtroppo»): si controlla solo se segue un'altra
        # parola maiuscola, cioè se sembra un nome e cognome («Verdi Giuseppe ha…»).
        segue_maiuscola = indice + 1 < len(nomi) and not nomi[indice + 1][1] and \
            voce.find(nomi[indice + 1][0], voce.find(parola)) - voce.find(parola) <= len(parola) + 1
        if apre and (parola.casefold() in _INIZI_COMUNI or semplice in _INIZI_COMUNI or len(semplice) <= 2
                     or not segue_maiuscola):
            continue
        if any(pezzo not in noto for pezzo in semplice.split()):
            return False
    # Il dettaglio va letto tutto: ogni numero di ruolo e ogni orario dei dati deve esserci anche a voce.
    essenziali = set()
    for token in re.findall(r"\b(?<!/)\d{1,7}/\d{4}\b|\b\d{1,2}:\d{2}\b", dati):  # «12/2026» dentro una data non è un RG
        essenziali |= _numeri(token)
    if not essenziali <= _numeri(voce):
        return False
    piano_dati, piano_voce = _piano(dati), _piano(voce)
    if _ALTRO_REGISTRO.search(piano_voce) and not _ALTRO_REGISTRO.search(piano_dati):
        return False
    if not _giorni_fedeli(voce, dati):
        return False  # «domani, lunedì 28» con lunedì fra tre giorni (prova a voce del 25/12/2026)
    if "perentori" in piano_dati and "perentori" not in piano_voce:
        return False
    if re.search(r"\b(?:non|nessun\w*)\b", piano_dati) and not re.search(r"\b(?:non|nessun\w*|liber\w*|niente)\b", piano_voce):
        return False
    if _NEGAZIONI.search(piano_voce) and not _NEGAZIONI.search(piano_dati):
        return False
    if not _esiti_per_frase(voce, dati):
        return False
    # Annullamenti e rinvii: ogni radice detta deve stare nei dati, e una negazione non la giustifica.
    if any(re.search(rf"\b{radice}\w*", piano_voce) and not re.search(rf"\b{radice}\w*", piano_dati) for radice in _ESITI):
        return False
    return len(voce) <= max(len(dati) * 1.6, len(dati) + 200)


def dichiara_testi_liberi(testi) -> None:
    """Chi costruisce una risposta riformulabile dichiara i testi liberi che contiene (anche nessuno)."""
    from flask import g, has_app_context

    if has_app_context():
        g.lex_testi_liberi = [str(t) for t in testi or () if str(t).strip()]


def testi_liberi_dichiarati() -> list[str] | None:
    """I testi liberi dichiarati in questa richiesta, una volta sola; None se nessuno li ha dichiarati."""
    from flask import g, has_app_context

    return g.pop("lex_testi_liberi", None) if has_app_context() else None


def _coperti(dati: str, liberi) -> tuple[str, dict[str, str]]:
    """Titoli, luoghi e pratiche (testi liberi, anche scritti da chi manda una PEC) diventano segnaposto."""
    segnaposto = {}
    for testo in sorted({t.strip() for t in liberi or () if t and t.strip() and t.strip() in dati}, key=len, reverse=True):
        chiave = f"[T{len(segnaposto) + 1}]"
        dati, segnaposto[chiave] = dati.replace(testo, chiave), testo
    return dati, segnaposto


def _scoperti(voce: str, segnaposto: dict[str, str]) -> str | None:
    """Rimette i testi originali; None se il modello ha inventato, tolto o alterato un segnaposto."""
    if set(re.findall(r"\[T\d+\]", voce)) != set(segnaposto):
        return None
    for chiave, testo in segnaposto.items():
        voce = voce.replace(chiave, testo)
    # Il modello non vede il nome dietro il segnaposto e può sbagliare l'articolo: «il appello» diventa «l’appello».
    return re.sub(r"\b([Ii]l|[Ll]o) (?=[aeiouàèéìòùAEIOU])", lambda m: ("L" if m.group(1)[0].isupper() else "l") + "’", voce)


def parla(domanda: str, dati: str, storia: list, liberi=()) -> str | None:
    """La risposta dei dati detta come in una telefonata, o None per lasciare quella dei dati."""
    if not str(dati or "").strip() or len(dati) > RISPOSTA_MASSIMA:
        return None
    if any(t and t not in dati for t in liberi or ()):
        return None  # un testo libero dichiarato che non si ritrova: nel dubbio la voce resta quella dei dati
    if not attivo() or (motore := motori.scegli()) is None:
        return None
    coperti, segnaposto = _coperti(dati, liberi)
    avviso = ("\n\nI segnaposto come [T1] sono il nome di una scadenza o di un appuntamento: ripetili identici, ciascuno "
              "una volta, al posto giusto (per esempio «lunedì 28 scade [T1]»)."
              if segnaposto else "")
    messaggi = [{"role": "system", "content": _PARLA + avviso}, *_conversazione(storia),
                {"role": "user", "content": f"Domanda dell'avvocato: {domanda}\n\nDATI: {coperti}"}]
    try:
        voce = motori.chiama(messaggi, massimo=220, attesa=motori.attesa_voce(), motore=motore)
    except motori.Lento:
        motori.rallentato(motore)
        return None
    if not voce:
        return None
    voce = _senza_attacco(_scoperti(re.sub(r"\s+", " ", voce.replace("*", "")).strip(), segnaposto) or "")
    if not voce or not _fedele(voce, dati, domanda):
        _log.info("Voce naturale di Lex scartata dalla guardia dei fatti")
        return None
    return _con_risposta(_domande_dei_dati(voce, dati), dati)

