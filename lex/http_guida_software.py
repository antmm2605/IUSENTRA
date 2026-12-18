"""Guida al software in chat: «dove trovo…», «a cosa serve la voce di menu…», «apri…», «verifica la connessione a…».

Collaudo in chat del 07/12/2026 (F18-F20, F31-F33, F37, F38): queste domande finivano nel percorso generico della
ricerca e arrivavano al limite di 60 secondi, o mostravano anagrafiche estranee. Sono domande sul menu di IUSENTRA:
la risposta è la voce di menu, il collegamento alla pagina e che cosa contiene, subito e senza ricerche.

Il catalogo riproduce il menu laterale dell'applicazione React (frontend/src/App.tsx, ``navSections`` e
``studioNav``); il test ``tests/test_lex_guida_software.py`` verifica che ogni collegamento esista nel menu o fra le
pagine registrate (web/blueprints/react_shell.py). Lex non apre sessioni sui portali ministeriali e non prova
connessioni: l'accesso ai portali è dell'avvocato con le sue credenziali (D.M. 44/2011 art. 6; SPID/CIE/CNS).
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass


@dataclass(frozen=True)
class Voce:
    menu: str            # percorso nel menu laterale
    titolo: str
    href: str
    contenuto: str
    parole: tuple[str, ...]


def _v(menu, titolo, href, contenuto, *parole):
    return Voce(menu, titolo, href, contenuto, tuple(parole))


CATALOGO: tuple[Voce, ...] = (
    _v("Panoramica", "Panoramica", "/", "il quadro dello studio: udienze, scadenze, PEC e attività da seguire",
       "panoramica", "cruscotto", "dashboard", "pagina iniziale", "home"),
    _v("Oggi", "Oggi", "/oggi", "il piano della giornata: udienze, scadenze e attività di oggi", "oggi", "piano del giorno"),
    _v("Cerca nello studio", "Cerca nello studio", "/global-search",
       "la ricerca in fascicoli, clienti, documenti, PEC e scadenze dello studio", "cerca nello studio", "ricerca globale"),
    _v("Ore lavorate", "Ore lavorate", "/timesheet", "il registro delle ore lavorate per fascicolo e cliente",
       "ore lavorate", "timesheet"),
    _v("Agenda › Calendario", "Calendario", "/agenda", "udienze e appuntamenti per giorno, settimana e mese",
       "agenda", "calendario", "appuntamenti"),
    _v("Fascicoli › Tutti i Fascicoli", "Fascicoli", "/fascicoli",
       "l'elenco dei fascicoli con filtri per stato, cliente, ufficio e scadenze; dal fascicolo si aprono documenti, "
       "PEC, udienze e depositi", "fascicoli", "tutti i fascicoli", "elenco fascicoli", "pratiche"),
    _v("Fascicoli › Fascicoli archiviati", "Fascicoli archiviati", "/fascicoli/archivio",
       "i fascicoli chiusi e archiviati", "fascicoli archiviati", "archivio fascicoli"),
    _v("Fascicoli › Notifiche legali", "Notifiche legali", "/notifiche-legali",
       "le notifiche in proprio via PEC (l. 53/1994): preparazione, relata e ricevute", "notifiche legali",
       "notifica in proprio", "relata"),
    _v("Fascicoli › Prepara l'udienza", "Prepara l'udienza", "/wizard-pro/",
       "la preparazione guidata dell'udienza", "prepara l udienza", "preparazione udienza"),
    _v("Clienti e Anagrafiche › Elenco clienti", "Elenco clienti", "/clienti",
       "l'anagrafica dei clienti con contatti, fascicoli e documenti", "clienti", "elenco clienti", "anagrafica clienti"),
    _v("Clienti e Anagrafiche › Nuovi incarichi in arrivo", "Nuovi incarichi in arrivo", "/crm",
       "le richieste di nuovi clienti e incarichi", "nuovi incarichi", "crm"),
    _v("Clienti e Anagrafiche › Cartelle Condivise", "Cartelle condivise", "/cartelle-condivise",
       "le cartelle condivise con i clienti e i collegamenti temporanei", "cartelle condivise"),
    _v("Soggetti e Parti › Elenco soggetti e parti", "Soggetti e parti", "/soggetti",
       "controparti, difensori, testimoni e altri soggetti dei procedimenti", "soggetti", "parti", "controparti"),
    _v("Comunicazioni › Email PEC", "Email PEC", "/email/",
       "la casella PEC dello studio: messaggi ricevuti e inviati, ricevute di accettazione e consegna, collegamento ai "
       "fascicoli", "pec", "email pec", "posta certificata", "comunicazioni"),
    _v("Comunicazioni › Email ordinaria", "Email ordinaria", "/email-ordinaria/",
       "la posta elettronica ordinaria dello studio", "email ordinaria", "posta ordinaria"),
    _v("Comunicazioni › SMS e WhatsApp", "SMS e WhatsApp", "/messaggi",
       "i messaggi ai clienti via SMS e WhatsApp", "sms", "whatsapp", "messaggi"),
    _v("Scadenze e Termini › Scadenziario", "Scadenziario", "/scadenziario",
       "tutte le scadenze e i termini dello studio, con priorità, stato e collegamento al fascicolo",
       "scadenziario", "scadenze e termini", "elenco delle scadenze"),
    _v("Scadenze e Termini › Calcola termini processuali", "Calcola termini processuali", "/scadenziario/calcola-termini",
       "il calcolo dei termini processuali con art. 155 c.p.c. e sospensione feriale", "calcola termini",
       "calcolo termini", "termini processuali"),
    _v("Scadenze e Termini › Nuova Scadenza", "Nuova scadenza", "/scadenziario/nuova", "l'inserimento di una scadenza",
       "nuova scadenza"),
    _v("Servizi Telematici › Tutti i depositi telematici", "Depositi telematici", "/telematico",
       "i depositi telematici di tutti i portali con lo stato e le ricevute", "depositi telematici", "servizi telematici",
       "telematico"),
    _v("Servizi Telematici › Civile: PolisWeb e PST", "PolisWeb e PST", "/polisWeb",
       "la consultazione dei registri di cancelleria civili (PolisWeb) e i depositi civili; l'accesso è con le "
       "credenziali dell'avvocato", "polisweb", "pst", "registro di cancelleria", "registri di cancelleria",
       "portale servizi telematici"),
    _v("Servizi Telematici › Penale: portale PDP", "Portale PDP", "/pdp",
       "i depositi penali preparati per il portale PDP", "pdp", "deposito penale", "portale penale"),
    _v("Servizi Telematici › Amministrativo: PAT (TAR)", "PAT (TAR)", "/pat",
       "il processo amministrativo telematico (SIGA): depositi e stato del canale", "pat", "tar", "processo amministrativo telematico",
       "giustizia amministrativa"),
    _v("Servizi Telematici › Tributario: PTT", "PTT (SIGIT)", "/sigit",
       "il processo tributario telematico (SIGIT): depositi e stato del canale", "sigit", "ptt",
       "processo tributario telematico", "giustizia tributaria"),
    _v("Servizi Telematici › Uffici giudiziari e loro PEC", "Uffici giudiziari", "/tribunali",
       "gli uffici giudiziari con indirizzi PEC (ReGIndE)", "uffici giudiziari", "pec dei tribunali", "pec del tribunale",
       "pec dell ufficio", "indirizzi pec"),
    _v("Servizi Telematici › Controlli prima del deposito", "Controlli prima del deposito", "/deposito/checklist",
       "i controlli della busta: PDF/A, firma, dimensioni e codici oggetto", "controlli prima del deposito",
       "checklist deposito"),
    _v("Servizi Telematici › Guida firma digitale", "Guida firma digitale", "/guida/firma-digitale",
       "come configurare la firma digitale e il Local Signer", "firma digitale", "local signer", "smart card"),
    _v("Gestione e strumenti › Documenti", "Documenti", "/documenti",
       "il punto di ingresso ai documenti: documenti dei fascicoli, catalogo dei modelli, redazione atti e ricerca dei "
       "documenti dello studio", "documenti"),
    _v("Gestione e strumenti › Editor di atti e documenti", "Archivio dei documenti", "/editor-professionale",
       "l'archivio di tutti i documenti dello studio: ricerca e filtri, la scheda «Cestino» e, sui documenti "
       "selezionati, il pulsante «Esporta originali»", "archivio documenti", "archivio dei documenti", "esporta",
       "originali dei documenti", "esporta gli originali", "esporto gli originali", "cestino dei documenti",
       "esporto", "originali", "cestino"),
    _v("Gestione e strumenti › Atti da modello", "Atti da modello", "/redazione-atti",
       "la redazione degli atti dai modelli dello studio", "atti da modello", "modelli", "redazione atti"),
    _v("Gestione e strumenti › Parcelle e Fatture", "Parcelle e fatture", "/fatturazione/",
       "parcelle, fatture e incassi", "fatture", "parcelle", "fatturazione"),
    _v("Gestione e strumenti › Preventivi e Incarichi", "Preventivi e incarichi", "/preventivi/",
       "preventivi e conferimenti d'incarico", "preventivi", "incarichi", "conferimento"),
    _v("Gestione e strumenti › Calcolo compensi forensi", "Calcolo compensi forensi", "/compensi-forensi",
       "il calcolo dei compensi con i parametri del D.M. 55/2014", "compensi forensi", "onorari", "parametri forensi"),
    _v("Gestione e strumenti › Prima nota e contabilità", "Prima nota", "/prima-nota",
       "entrate e uscite dello studio", "prima nota", "contabilita"),
    _v("Gestione e strumenti › Statistiche", "Statistiche", "/statistiche/", "i dati sull'attività dello studio",
       "statistiche", "report"),
    _v("Gestione e strumenti › Cerca norme, sentenze e prassi", "Cerca norme, sentenze e prassi", "/ricerca-legale",
       "la ricerca unica in norme, sentenze, prassi, Gazzetta Ufficiale e schede di istituto",
       "ricerca legale", "cerca norme", "ricerca giuridica"),
    _v("Gestione e strumenti › Sfoglia codici e leggi", "Codici e leggi", "/ricerca-legale/codici",
       "i testi vigenti dei codici e delle leggi", "codici e leggi", "sfoglia codici"),
    _v("Gestione e strumenti › Calcolatori (interessi, CU, onorari)", "Calcolatori", "/strumenti-legali/",
       "i calcolatori: interessi, contributo unificato, termini e altri", "calcolatori", "strumenti legali"),
    _v("Impostazioni › Impostazioni Studio", "Impostazioni dello studio", "/impostazioni",
       "dati dello studio, canali PEC e posta, notifiche, pagamenti, backup", "impostazioni"),
    _v("Impostazioni › Backup", "Backup", "/impostazioni?tab=backup", "le copie di sicurezza dei dati", "backup"),
    _v("Impostazioni › Collega Google o Outlook", "Collega il calendario", "/impostazioni/calendario",
       "il collegamento con Google Calendar o Outlook", "collega google", "outlook", "google calendar"),
    _v("Amministrazione › Utenti", "Utenti", "/utenti", "gli utenti dello studio", "utenti"),
    _v("Amministrazione › Profili e Permessi", "Profili e permessi", "/profili", "ruoli e permessi", "profili", "permessi"),
    _v("Amministrazione › Registro attività degli utenti", "Registro attività", "/audit",
       "il registro delle azioni degli utenti", "registro attivita", "audit"),
    _v("Amministrazione › Privacy: registro dei trattamenti", "Registro dei trattamenti", "/privacy/registro",
       "il registro dei trattamenti (art. 30 GDPR)", "registro dei trattamenti", "privacy"),
)

_PORTALI = {"sigit": "/sigit", "ptt": "/sigit", "pat": "/pat", "siga": "/pat", "pst": "/polisWeb", "polisweb": "/polisWeb",
            "pdp": "/pdp", "pec": "/email/"}

_GUIDA = re.compile(
    r"\b(?:voce|voci) (?:di |del )?menu\b|\bnel menu\b|\bdove (?:trovo|si trova|sta|e|posso trovare|vedo)\b|"
    r"^(?:apri|aprimi|vai (?:a|al|alla|nel|nella)|portami (?:a|al|alla)|mostrami la pagina)\b|"
    r"\ba (?:cosa|che cosa) serv\w* (?:la|il|lo|l) ?(?:voce|pagina|menu|sezione)\b|"
    r"\bverific\w* (?:la |il )?(?:connession\w*|collegament\w*)\b|\bcome (?:esporto|si esportano|esportare)\b")


def piano(testo: str) -> str:
    t = unicodedata.normalize("NFKD", str(testo or "").lower().replace("’", "'"))
    t = "".join(c for c in t if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^a-z0-9/]+", " ", t).split())


def voce_per(domanda: str) -> Voce | None:
    """La voce di menu nominata nella domanda: la parola chiave più lunga che compare intera."""
    t = f" {piano(domanda)} "
    migliore, lunghezza = None, 0
    for v in CATALOGO:
        for parola in (v.titolo, *v.parole):
            p = piano(parola)
            if p and f" {p} " in t and len(p) > lunghezza:
                migliore, lunghezza = v, len(p)
    return migliore


_GIURIDICA = re.compile(r"\b(?:termin\w*|entro|ricors\w*|appell\w*|norm\w*|artico\w*|sentenz\w*|giorni|impugn\w*|"
                        r"codice|giurisprudenz\w*|cassazione|reato|contratto)\b")
_SOFTWARE = re.compile(r"\b(?:voce|voci|menu|pagina|sezione|apri|aprimi|vai|portami|connession\w*|collegament\w*|"
                       r"esport\w*|cestino|archivio documenti|archivio dei documenti)\b")


def guida_software_http_payload(question: str) -> dict | None:
    testo = str(question or "").strip()
    t = piano(testo)
    if not t or not _GUIDA.search(t):
        return None
    if _GIURIDICA.search(t) and not _SOFTWARE.search(t):
        return None                      # «dove trovo il termine per il ricorso al TAR?» è una domanda di diritto
    from .http_panoramica_pat_ptt import _CONNESSIONE

    if _CONNESSIONE.fullmatch(testo):
        return None                      # «Verifica la connessione al PAT»: risponde il controllo vero della pagina pubblica
    if re.search(r"\bcestino\b", t) and re.search(r"\b(?:cosa c|che cosa c|mostra|elenca|contenuto)", t):
        from .http_cestino_documenti import cestino_documenti_http_payload

        risposta = cestino_documenti_http_payload("mostra il cestino dei documenti")
        if risposta is not None:
            return risposta
    connessione = re.search(r"\bverific\w* (?:la |il )?(?:connession\w*|collegament\w*)", t)
    portale = next((_PORTALI[p] for p in _PORTALI if re.search(rf"\b{p}\b", t)), "") if connessione else ""
    sezione = None if portale else sezione_per(testo)
    if sezione is not None:
        nome, voci = sezione
        righe = [f"**{nome}** — sezione del menu laterale con {len(voci)} voci:"]
        righe += [f"- [{v.titolo}]({v.href}): {v.contenuto}." for v in voci]
        return _payload(testo, righe, voci[0])
    voce = next((v for v in CATALOGO if v.href == portale), None) if portale else voce_per(testo)
    if voce is None:
        return None
    righe = [f"**{voce.titolo}** — menu «{voce.menu}».",
             f"- Contiene {voce.contenuto}.",
             f"- [Apri {voce.titolo}]({voce.href})"]
    if connessione:
        righe.insert(1, "- Lex non apre sessioni sui portali ministeriali e non prova la connessione al posto tuo: "
                        "l'accesso è con le tue credenziali (SPID, CIE o CNS). Lo stato del canale e del Local Signer "
                        "si vede nella pagina del portale.")
    return _payload(testo, righe, voce)


def sezione_per(domanda: str) -> tuple[str, list[Voce]] | None:
    """Una sezione del menu nominata come tale («la voce di menu Comunicazioni», «la voce Scadenze e termini»)."""
    t = f" {piano(domanda)} "
    if not re.search(r" (?:voce|voci|menu|sezione) ", t):
        return None
    for nome in sorted({v.menu.split(" › ")[0] for v in CATALOGO if " › " in v.menu}, key=len, reverse=True):
        if f" {piano(nome)} " in t:
            voci = [v for v in CATALOGO if v.menu.startswith(nome + " › ")]
            # «Documenti» o «Calcolatori» sono voci dentro una sezione: vale la voce, non la sezione.
            if any(f" {piano(p)} " in t for v in voci for p in (v.titolo, *v.parole) if piano(p) != piano(nome)
                   and len(piano(p)) > len(piano(nome))):
                return None
            return nome, voci
    return None


def _payload(testo: str, righe: list[str], voce: Voce) -> dict:
    from lex.formatting.ui_payloads import direct_answer_payload

    payload = direct_answer_payload(testo, "\n".join(righe), query_type="guida_software",
                                    sources=[{"title": voce.titolo, "url": voce.href}], citations=[])
    payload.update({"confidence": 0.95, "confidence_label": "alta",
                    "confidence_reason": "Voce del menu di IUSENTRA, senza ricerche negli archivi.",
                    "engine": "Lex — guida al software", "focus_topic": "guida_software",
                    "focus_label": "Guida al software"})
    return payload


# Domande chiaramente estranee allo studio (cucina, meteo, sport, svago): risposta immediata, nessuna ricerca negli
# archivi e nessun dato dello studio (collaudo in chat 07/12/2026, Q125: 55 secondi e nomi di clienti come «fonti»).
_FUORI_AMBITO = re.compile(
    r"\b(?:ricett\w*|cucin\w*|carbonara|lasagn\w*|pizza|torta|dolce al|meteo|previsioni del tempo|che tempo fa|"
    r"oroscopo|barzellett\w*|partita|campionato|calcio|formula 1|serie tv|film da vedere|canzone|poesia su|"
    r"vacanz\w*|itinerario|dieta|allenament\w*)\b")
_DIRITTO_O_STUDIO = re.compile(
    r"\b(?:contratt\w*|risarc\w*|danni|responsabil\w*|causa|giudice|tribunale|sentenz\w*|norma\w*|legge|articolo|"
    r"art|fascicol\w*|client\w*|pratic\w*|scadenz\w*|termine|ricors\w*|denunc\w*|querel\w*|sinistro|"
    r"intossica\w*|ristorante|locale|fornitor\w*|dipendent\w*|lavor\w*|diritti|privacy|marchio|copyright|"
    r"autore|sponsor\w*|biglietto|agenzia|tour operator|pacchetto turistico)\b")


def fuori_ambito_http_payload(question: str) -> dict | None:
    testo = str(question or "").strip()
    t = piano(testo)
    if not t or not _FUORI_AMBITO.search(t) or _DIRITTO_O_STUDIO.search(t):
        return None
    from lex.formatting.ui_payloads import direct_answer_payload

    risposta = ("**Domanda fuori dall'ambito di Lex.**\n- Lex è l'assistente dello studio: risponde su questioni di "
                "diritto, sulle pratiche, sui termini e sulle funzioni di IUSENTRA, con le fonti verificate.\n"
                "- Se la domanda riguarda un caso dello studio (per esempio un danno, un contratto o una "
                "responsabilità), riscrivila con i fatti e la richiesta giuridica.")
    payload = direct_answer_payload(testo, risposta, query_type="fuori_ambito", sources=[], citations=[])
    payload.update({"confidence": 0.95, "confidence_label": "alta",
                    "confidence_reason": "Domanda estranea allo studio: nessuna ricerca e nessun dato dello studio.",
                    "engine": "Lex — ambito", "focus_topic": "fuori_ambito", "focus_label": "Fuori ambito"})
    return payload
