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
import time
import unicodedata

import requests
from flask import current_app, has_request_context

_log = logging.getLogger(__name__)
MODELLO_PREDEFINITO = "gemma3:4b"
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
Se la frase non corrisponde a nessuna forma o chiede di modificare dati, rispondi solo: NESSUNA.
Rispondi con la sola richiesta, senza altre parole."""

_PARLA = """Sei Lex, la segretaria di uno studio legale italiano, al telefono con l'avvocato.
Ti do la domanda dell'avvocato e i DATI letti dal gestionale. Rispondi come una persona vera: frasi brevi e
naturali, tono cordiale e professionale, dai del lei. Prima il quadro, poi i dettagli più importanti.
Regole ferme: usa solo i fatti dei DATI; non aggiungere date, orari, numeri, nomi o fatti che non ci sono;
mantieni ogni «termine perentorio» e ogni negazione; non dire «secondo i dati» e non usare elenchi puntati.
Leggi a voce TUTTI gli elementi dei DATI, uno per uno, con giorno, orario, numero di ruolo e nome: l'avvocato
vuole ascoltare il dettaglio completo, non solo il riassunto.
Chiudi con una breve domanda solo se offre un passo utile (aprire, leggere, continuare); non chiedere mai di confermare
ciò che hai detto e, se non c'è nulla da approfondire, chiudi senza domanda.  Scrivi in italiano corretto.

Esempio.
DATI: Domani ha 1 udienza e 1 scadenza. Domani alle 09:30, udienza RG 12/2026, Tribunale di Bari. Domani, scade
memoria per Anna Neri, RG 12/2026, termine perentorio.
Risposta: Domani ha un'udienza alle 09:30 al Tribunale di Bari, RG 12/2026. Nella stessa causa scade anche la memoria
di Anna Neri, ed è un termine perentorio. Vuole che le prepari il riepilogo della pratica?"""


def attivo() -> bool:
    """Acceso nelle chiamate reali; spento nei test del colloquio e con ``PCT_LEX_VOCE_NATURALE=0``."""
    if not has_request_context() or current_app.testing:
        return False
    valore = current_app.config.get("LEX_COLLOQUIO_NATURALE")
    if valore is not None:
        return bool(valore)
    return os.getenv("PCT_LEX_VOCE_NATURALE", "1").strip() not in {"0", "false", "no"}


def _modello() -> str:
    return (os.getenv("PCT_LEX_VOCE_MODELLO", "").strip() or MODELLO_PREDEFINITO)


def _indirizzo() -> str:
    from lex.providers.ollama_provider import _resolve_runtime

    return str(_resolve_runtime().get("base_url") or "http://127.0.0.1:11434").rstrip("/")


def _destinazione() -> tuple[str, dict[str, str], bool]:
    """Il PC dello studio (scheda grafica) se raggiungibile, altrimenti il motore del server: indirizzo,
    intestazioni e se è il PC."""
    from web.services.lex_pc_privato import disponibile

    pc = disponibile()
    return (pc[0], pc[1], True) if pc else (_indirizzo(), {}, False)


def _attesa() -> float:
    try:
        return float(os.getenv("PCT_LEX_VOCE_NATURALE_ATTESA", "") or ATTESA_PREDEFINITA)
    except ValueError:
        return ATTESA_PREDEFINITA


# Riformulare una risposta intera richiede un modello veloce (scheda grafica). Sul server senza scheda grafica il modello
# scrive circa 7 parole al secondo e una risposta richiede 10-20 s (prova a voce in produzione del 24/12/2026): se non
# arriva entro pochi secondi, per un quarto d'ora Lex legge subito la frase dei dati, senza far aspettare l'avvocato.
ATTESA_VOCE_PREDEFINITA = 4.0
PAUSA_SE_LENTO = 900.0
_lento_fino = 0.0


def _attesa_voce() -> float:
    try:
        return float(os.getenv("PCT_LEX_VOCE_PARLA_ATTESA", "") or ATTESA_VOCE_PREDEFINITA)
    except ValueError:
        return ATTESA_VOCE_PREDEFINITA


class _Lento(Exception):
    """Il modello non ha risposto in tempo."""


PAUSA_CARICAMENTO = 60.0
_preparato_alle = 0.0


def _caricato() -> bool | None:
    """Il modello della voce è già in memoria? None se Ollama non risponde subito."""
    try:
        base, intestazioni, _ = _destinazione()
        modelli = requests.get(f"{base}/api/ps", headers=intestazioni, timeout=1.5).json().get("models") or []
    except (requests.RequestException, ValueError):
        return None
    return any(str(m.get("name") or m.get("model")) == _modello() for m in modelli)


def _carica_in_sottofondo() -> None:
    """Carica il modello senza far aspettare l'avvocato: chi interrompe la richiesta annullerebbe il caricamento."""
    import threading

    def carica():
        try:
            base, intestazioni, _ = _destinazione()
            requests.post(f"{base}/api/generate", headers=intestazioni, timeout=180, json={
                "model": _modello(), "stream": False, "keep_alive": os.getenv("PCT_LEX_VOCE_KEEP_ALIVE", "").strip() or "30m"})
        except requests.RequestException as exc:
            _log.warning("Modello della voce non caricato (%s)", type(exc).__name__)

    threading.Thread(target=carica, name="lex-voce-carica", daemon=True).start()


def prepara() -> None:
    """All'inizio di ogni turno: se il modello della voce è scarico lo carica in sottofondo (al più ogni 30 s)."""
    global _preparato_alle
    adesso = time.monotonic()
    if not attivo() or adesso < _lento_fino or adesso - _preparato_alle < 30:
        return
    _preparato_alle = adesso
    # Sul server senza scheda grafica caricare il modello della voce toglierebbe dalla memoria quello di Lex AI.
    if _destinazione()[2] and _caricato() is False:
        _carica_in_sottofondo()


def _chiama(messaggi: list[dict[str, str]], *, massimo: int, attesa: float) -> str | None:
    """Una risposta del modello locale, o None se non arriva in tempo: la conversazione non si blocca mai."""
    try:
        base, intestazioni, sul_pc = _destinazione()
        risposta = requests.post(f"{base}/api/chat", headers=intestazioni, timeout=(1.5, attesa), json={
            "model": _modello(), "messages": messaggi, "stream": False,
            "keep_alive": os.getenv("PCT_LEX_VOCE_KEEP_ALIVE", "").strip() or "30m",
            "options": {"temperature": 0.3, "num_predict": massimo},
        })
        risposta.raise_for_status()
        return str((risposta.json().get("message") or {}).get("content") or "").strip() or None
    except requests.ConnectionError as exc:  # anche ConnectTimeout: il PC non risponde, non è lento
        _log.warning("Voce naturale di Lex non disponibile (%s)", type(exc).__name__)
        if sul_pc:
            from web.services.lex_pc_privato import segna_non_raggiungibile

            segna_non_raggiungibile()
        return None
    except requests.Timeout as exc:
        _log.warning("Voce naturale di Lex non disponibile (%s)", type(exc).__name__)
        raise _Lento from exc
    except (requests.RequestException, ValueError) as exc:
        _log.warning("Voce naturale di Lex non disponibile (%s)", type(exc).__name__)
        return None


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


def capisci(domanda: str, storia: list) -> str | None:
    """La richiesta che il colloquio sa leggere, o None se il modello non l'ha capita con certezza."""
    if not attivo() or not str(domanda or "").strip():
        return None
    messaggi = [{"role": "system", "content": _CAPISCI}, *_conversazione(storia), {"role": "user", "content": domanda}]
    try:
        uscita = (_chiama(messaggi, massimo=40, attesa=_attesa()) or "").strip().strip("\"«»'.").splitlines()
    except _Lento:
        return None
    richiesta = uscita[0].strip() if uscita else ""
    if not richiesta or len(richiesta) > 120 or "NESSUNA" in richiesta.upper() or _ORDINI.search(richiesta):
        return None
    if not _FORME_DI_LETTURA.fullmatch(richiesta):
        return None
    detto = _piano(" ".join([domanda] + [str(t[0]) for t in storia or [] if isinstance(t, (list, tuple)) and t]))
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
    for token in re.findall(r"\b\d{1,7}/\d{4}\b|\b\d{1,2}:\d{2}\b", dati):
        essenziali |= _numeri(token)
    if not essenziali <= _numeri(voce):
        return False
    piano_dati, piano_voce = _piano(dati), _piano(voce)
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
    global _lento_fino
    if not attivo() or not str(dati or "").strip() or len(dati) > RISPOSTA_MASSIMA:
        return None
    if time.monotonic() < _lento_fino:
        return None
    if any(t and t not in dati for t in liberi or ()):
        return None  # un testo libero dichiarato che non si ritrova: nel dubbio la voce resta quella dei dati
    coperti, segnaposto = _coperti(dati, liberi)
    avviso = ("\n\nI segnaposto come [T1] sono il nome di una scadenza o di un appuntamento: ripetili identici, ciascuno "
              "una volta, al posto giusto (per esempio «lunedì 28 scade [T1]»)."
              if segnaposto else "")
    messaggi = [{"role": "system", "content": _PARLA + avviso}, *_conversazione(storia),
                {"role": "user", "content": f"Domanda dell'avvocato: {domanda}\n\nDATI: {coperti}"}]
    try:
        voce = _chiama(messaggi, massimo=220, attesa=_attesa_voce())
    except _Lento:
        if _caricato() is False:
            # Era scarico: si carica in sottofondo e si riprova fra un minuto, senza far aspettare l'avvocato.
            _lento_fino = time.monotonic() + PAUSA_CARICAMENTO
            _carica_in_sottofondo()
        else:
            _lento_fino = time.monotonic() + PAUSA_SE_LENTO
            _log.info("Voce naturale di Lex sospesa per %d minuti: il modello è troppo lento", PAUSA_SE_LENTO // 60)
        return None
    if not voce:
        return None
    voce = _scoperti(re.sub(r"\s+", " ", voce.replace("*", "")).strip(), segnaposto)
    if not voce or not _fedele(voce, dati, domanda):
        _log.info("Voce naturale di Lex scartata dalla guardia dei fatti")
        return None
    return voce

