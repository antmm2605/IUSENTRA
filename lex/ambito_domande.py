"""Ambito delle domande a Lex: che cosa è chiaramente vita di tutti i giorni e che cosa riguarda lo studio o il diritto.

Regole deterministiche condivise dalla chat (risposta «fuori ambito» immediata, senza ricerche negli archivi: collaudo
del 07/12/2026, Q125) e dalla chiamata a voce (risposta onesta in un secondo invece di Lex AI: scelta dell'avvocato
del 25/12/2026). Nel dubbio la domanda resta dello studio: basta una parola del diritto o dello studio perché vada
alle ricerche di Lex, che non vengono mai saltate per una domanda giuridica detta con parole comuni.
"""
from __future__ import annotations

import re
import unicodedata

# Vita di tutti i giorni: cucina, meteo, sport, svago, auto, animali, salute, regali, cultura generale.
_VITA_QUOTIDIANA = re.compile(
    r"\b(?:ricett\w*|cucin\w*|carbonara|lasagn\w*|pizza|torta|dolce al|meteo|previsioni del tempo|che tempo fa\w*|"
    r"oroscopo|barzellett\w*|partita|campionato|calcio|formula 1|serie tv|film da vedere|canzone|poesia su|"
    r"vacanz\w*|itinerario|dieta|allenament\w*|"
    # Chiamata a voce del 25/12/2026: «domani vado al lavaggio, a piedi o in macchina?».
    r"lavaggio|autolavaggio|lavare la macchina|lavare l auto|benzinaio|fare benzina|gomme|tagliando|"
    r"a piedi o in (?:macchina|auto|bici\w*|moto\w*)|in (?:macchina|auto|bici\w*|moto\w*) o a piedi|"
    r"veterinari\w*|palestra|supermercat\w*|fare la spesa|farmacia|mal di testa|raffreddore|febbre|"
    r"cena|pranzo|colazione|aperitivo|cuocere|regal\w*|compleanno|anniversari\w*|capitale d\w*|chi ha vinto|traffico|"
    # Acquisti (prova a voce del 26/12/2026): «dove posso comprare un caricabatterie per il telefono?».
    r"dove (?:posso|potrei|si puo|si|conviene) (?:comprar\w*|compra|acquistar\w*|acquista)|caricabatteri\w*|"
    r"carica ?batteri\w*|carico a batteria|negozi\w*)\b")

# Diritto, studio e software: una sola di queste parole e la domanda non è mai «vita quotidiana».
_DIRITTO_O_STUDIO = re.compile(
    r"\b(?:contratt\w*|risarc\w*|dann\w*|responsabil\w*|causa|cause|giudic\w*|tribunal\w*|sentenz\w*|norma\w*|legge|"
    r"leggi|articol\w*|art|fascicol\w*|client\w*|pratic\w*|scadenz\w*|termin\w*|ricors\w*|denunc\w*|querel\w*|"
    r"sinistr\w*|intossica\w*|ristorante|locale|fornitor\w*|dipendent\w*|lavor\w*|diritt\w*|privacy|marchio|"
    r"copyright|autore|sponsor\w*|biglietto|agenzia|tour operator|pacchetto turistico|"
    r"udienz\w*|pec|avvocat\w*|cancelleri\w*|notific\w*|deposit\w*|atto|atti|citazion\w*|decreto|ingiunzion\w*|"
    r"precetto|pignorament\w*|process\w*|feriale|sospension\w*|multa|multe|sanzion\w*|contravvenzion\w*|verbale|"
    r"incident\w*|assicura\w*|polizz\w*|rimbors\w*|eredit\w*|successione|testament\w*|separazion\w*|divorz\w*|"
    r"affidament\w*|mantenimento|condomin\w*|affitt\w*|locazion\w*|sfratt\w*|licenzi\w*|stipendi\w*|tass\w*|"
    r"impost\w*|fisc\w*|tribut\w*|iva|inps|pension\w*|reato|reati|polizia|carabinier\w*|notai\w*|propriet\w*|"
    r"usucapion\w*|confin\w*|terren\w*|muro|muri|vicin\w* di casa|il vicino|i vicini|del vicino|dei vicini|appello|"
    r"cassazione|prescrizion\w*|compens\w*|parcell\w*|onorar\w*|fattur\w*|preventiv\w*|agenda|appuntament\w*|"
    r"impegn\w*|societ\w*|sociale|stupefacent\w*|droga|obblig\w*|vietat\w*|ho diritto|abbiamo diritto|e legale|"
    r"cosa (?:posso|devo|dovrei|possiamo) fare|cosa faccio|si puo (?:fare|chiedere|denunciare)|puo vietar\w*|"
    r"puo obbligar\w*|iusentra|impostazion\w*|software|programma|menu|pulsante|schermat\w*|"
    # Acquisti con una questione del consumatore: «il negozio non mi cambia il caricabatterie in garanzia».
    r"garanzi\w*|difett\w*|restitu\w*|consumator\w*|contributo unificato)\b")

# Questioni di diritto dette con parole comuni («incidente… a chi chiede i danni?», «multa… posso fare ricorso?»): la
# domanda è per Lex AI anche quando nomina «il cliente» senza dire chi è (prova a voce del 25/12/2026).
_QUESTIONE_GIURIDICA = re.compile(
    r"\b(?:risarc\w*|dann\w*|responsabil\w*|incident\w*|sinistr\w*|multa|multe|sanzion\w*|contravvenzion\w*|"
    r"ricors\w*|denunc\w*|querel\w*|reato|reati|contratt\w*|eredit\w*|successione|testament\w*|separazion\w*|"
    r"divorz\w*|affidament\w*|mantenimento|condomin\w*|affitt\w*|locazion\w*|sfratt\w*|licenzi\w*|stipendi\w*|"
    r"usucapion\w*|prescrizion\w*|recesso|garanzi\w*|rimbors\w*|indennizz\w*|diffamazion\w*|impugna\w*|"
    r"ho diritto|ha diritto|e legale|cosa rischia|cosa rischio)\b")


def piano(testo: str) -> str:
    """Minuscole, senza accenti e senza punteggiatura (la barra resta: «RG 12/2026»)."""
    t = unicodedata.normalize("NFKD", str(testo or "").lower().replace("’", "'"))
    t = "".join(c for c in t if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^a-z0-9/]+", " ", t).split())


def tocca_diritto_o_studio(testo: str) -> bool:
    """La domanda nomina il diritto, lo studio o il software: non è mai vita quotidiana."""
    return bool(_DIRITTO_O_STUDIO.search(piano(testo)))


def estranea_allo_studio(testo: str) -> bool:
    """Vita di tutti i giorni detta con parole sue e nessuna parola del diritto o dello studio."""
    t = piano(testo)
    return bool(t) and bool(_VITA_QUOTIDIANA.search(t)) and not _DIRITTO_O_STUDIO.search(t)


def questione_giuridica(testo: str) -> bool:
    """Una questione di diritto (danni, multe, contratti, famiglia, casa, lavoro), detta anche senza nomi."""
    return bool(_QUESTIONE_GIURIDICA.search(piano(testo)))
