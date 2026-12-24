"""Comandi detti al telefono e storpiati dal riconoscimento vocale → il comando che l'avvocato ha detto.

Funzione pubblica: ``comandi_da_parlato(testo)``, applicata da ``domanda_da_parlato`` prima della grafia giuridica.

Il riconoscitore locale sbaglia soprattutto la prima parola, quella che dice che cosa fare: «Segnani una
scadenza», «Fisami un appuntamento», «Triassumilo», «annula», «No, a nulla», «Leggi 1000 articolo 2043»
(prova con audio del 19/12/2026). Qui si corregge soltanto:

* la **prima parola** della frase, quando non è un comando noto e dista una sola lettera da **un solo**
  comando dell'elenco (verbi con il pronome: «segnami», «fissami», «leggimi», «riassumilo»…); le forme
  italiane vicine che sono parole vere («segnali», «fissati», «preparati») non si toccano mai;
* la frase intera che vale «annulla» («annula», «a nulla», «annolla»), anche dopo «no»: annullare è sempre
  la scelta prudente e non scrive nulla;
* «leggi mille articolo …», che è «leggimi l'articolo …» sentito male.

Non si correggono nomi, numeri, date e il testo dettato dopo il comando: la segretaria lo rilegge prima della
conferma. Nessuna conferma («sì», «confermo») viene mai ricostruita da una parola simile.
"""
from __future__ import annotations

import re
import unicodedata

# Verbi con il pronome che aprono una richiesta al telefono. Solo forme lunghe: una lettera di differenza basta
# a riconoscerle senza confonderle con altre parole.
_COMANDI = (
    "leggimi", "leggimelo", "leggimela", "rileggimi", "segnami", "segnamelo", "fissami", "fissamelo", "preparami",
    "riassumilo", "riassumila", "riassumimi", "riassumimelo", "mostrami", "elencami", "spostami", "scrivimi",
    "cercami", "calcolami", "ricordami", "trovami", "aprimi", "registrami", "prenotami", "mandami", "inviami",
    "spiegami", "controllami", "verificami", "correggimi", "correggilo", "aggiungimi", "annotami", "dettami",
)
# Desinenze di parole italiane vere che distano una lettera da un comando («segnali», «fissati», «preparavi»).
_PAROLE_VERE = re.compile(r"(?:ati|ali|avi|ano|are|ato|ata|ate|ici|iti|ivi|ili|imo|ino|ire|iamo)$")
_ANNULLA = re.compile(r"(?:(no|allora|niente)[,.]? )?(?:annula|anulla|annolla|anolla|a nulla|a nullo|annullo|annullare|"
                      r"annullala|annullalo|annulla tutto|annula tutto)[.!]?", re.I)
# Parole sentite male nella prova della chiamata con audio vero (24/12/2026): il riconoscimento divide «l'anagrafica»
# in «la grafica» e perde l'acca di «ho» in fine di domanda («cosa o?»).
_ANAGRAFICA_SENTITA = re.compile(r"\b(?:la|l'|l’) ?(?:grafica|agrafica|anagrafe)\b(?= (?:di|del|della|dello|dei|delle)\b)", re.I)
_HO_SENTITO = re.compile(r"\b((?:cosa|che cosa|che|quanto|quali) )o(?=[?.!]?$)", re.I)
_LEGGI_MILLE = re.compile(r"^legg[io] (?:mille|1000|mila|mi le|mi l) (articol[oi]|art\b)", re.I)


def _piano(testo: str) -> str:
    base = unicodedata.normalize("NFKD", testo.lower())
    return "".join(c for c in base if not unicodedata.combining(c))


def _una_lettera(a: str, b: str) -> bool:
    """Una sola lettera cambiata, mancante o in più."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) == 1
    corta, lunga = (a, b) if len(a) < len(b) else (b, a)
    return any(lunga[:i] + lunga[i + 1:] == corta for i in range(len(lunga)))


def _primo_comando(parola: str) -> str:
    piana = _piano(parola)
    if len(piana) < 6 or piana in _COMANDI or _PAROLE_VERE.search(piana):
        return ""
    vicini = [c for c in _COMANDI if _una_lettera(piana, c)]
    return vicini[0] if len(vicini) == 1 else ""


def comandi_da_parlato(testo: str) -> str:
    """La frase riconosciuta con il comando iniziale riportato a quello detto; il resto resta com'è."""
    testo = " ".join((testo or "").split())
    if not testo:
        return ""
    if m := _ANNULLA.fullmatch(testo):
        return ("No, annulla" if (m[1] or "").lower() == "no" else "Annulla")
    testo = _HO_SENTITO.sub(r"\1ho", _ANAGRAFICA_SENTITA.sub("l'anagrafica", testo))
    testo = _LEGGI_MILLE.sub(lambda m: "Leggimi l'" + ("articolo" if m[1].lower() == "art" else m[1].lower()), testo)
    prima, _, resto = testo.partition(" ")
    nucleo = prima.rstrip(",.;:!?")
    if comando := _primo_comando(nucleo):
        testo = comando.capitalize() + prima[len(nucleo):] + (" " + resto if resto else "")
    return testo
