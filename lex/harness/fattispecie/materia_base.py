"""Le domande generali di tutte le materie, riunite: una regola di legge detta subito, senza chiedere quale strumento."""
from __future__ import annotations

import re
from dataclasses import replace
from functools import lru_cache
from pathlib import Path

from . import (materia_base_casa, materia_base_concetti, materia_base_contratti, materia_base_debiti, materia_base_eredita,
               materia_base_famiglia, materia_base_lavoro_fisco, materia_base_pa_impresa, materia_base_penale,
               materia_base_penale_comune, materia_base_processo, materia_base_quotidiane, voci_altri_giudizi, voci_casa,
               voci_codice, voci_contratti, voci_domande, voci_domande_cinque, voci_domande_due, voci_domande_quattro,
               voci_domande_dieci, voci_domande_nove, voci_domande_otto, voci_domande_sei, voci_domande_sette, voci_domande_tre, voci_domande_undici, voci_domande_dodici, voci_domande_tredici,
               voci_vita_casa, voci_vita_strada, voci_vita_persone, voci_vita_diritti,
               voci_famiglia, voci_giudizio, voci_impresa, voci_lavoro, voci_penale,
               voci_procedura_penale, voci_processo, voci_pubblico, voci_reati)
from .domanda_generale import PAROLE_MASSIME
from .schede import segnali_del_testo
from .voce import MODI_DI_CHIEDERE

MODULI = (materia_base_famiglia, materia_base_casa, materia_base_contratti, materia_base_debiti, materia_base_penale,
          materia_base_lavoro_fisco, materia_base_pa_impresa, materia_base_processo, materia_base_eredita,
          materia_base_concetti, materia_base_quotidiane, materia_base_penale_comune)
#: Le parole del diritto spiegate con la norma («che cos'è la litispendenza?»): rispondono se nessuna scheda pratica risponde.
MODULI_VOCI = (voci_processo, voci_giudizio, voci_penale, voci_procedura_penale, voci_lavoro, voci_casa, voci_famiglia,
               voci_contratti, voci_impresa, voci_pubblico, voci_codice, voci_reati, voci_altri_giudizi,
               voci_domande, voci_domande_due,
               voci_domande_tre, voci_domande_quattro, voci_domande_cinque,
               voci_domande_sei, voci_domande_sette, voci_domande_otto, voci_domande_nove, voci_domande_dieci, voci_domande_undici, voci_domande_dodici, voci_domande_tredici,
               voci_vita_casa, voci_vita_strada, voci_vita_persone, voci_vita_diritti)
CONFINI = Path(__file__).resolve().parents[1] / "dati" / "confini.txt"


@lru_cache(maxsize=1)
def confini() -> dict[str, str]:
    """Per ogni scheda che ne ha, le parole con cui la domanda è di un'altra regola (``dati/confini.txt``)."""
    righe = (r.split(": ", 1) for r in CONFINI.read_text(encoding="utf-8").splitlines() if r.strip() and not r.startswith("#"))
    return {regola.strip(): espressione.strip() for regola, espressione in righe}


def _con_i_confini(schede):
    fuori = confini()
    return tuple(replace(s, esclusi=(*s.esclusi, fuori[s.regola])) if s.regola in fuori else s for s in schede)


VOCI = _con_i_confini(s for m in MODULI_VOCI for s in m.SCHEDE)
SCHEDE = _con_i_confini(s for m in MODULI for s in m.SCHEDE) + VOCI
_VOCI = frozenset(s.regola for s in VOCI)
NOMI = {s.regola: s.nome for s in SCHEDE}

# Un lavoro o una ricerca nello studio («apri la pratica di successione», «mostrami le sentenze»): non è una domanda di diritto.
_NELLO_STUDIO = re.compile(
    r"^(?:lex )?(?:mi )?(?:apr|mostr|cerc|trov|legg|segn|fiss|aggiung|invi|mand|telefon|chiam(?!ano|ato|ata|ati)|elenc)\w*\b|"
    r"\bfascicol|\br\.?g\.?\b|\bscadenzari|\bin agenda\b|(?<!si apre una )\bpratic\w* (?:di|del|della|dell)\b(?! successione)|\b(?:mie|nostre|nuove) (?:pec|udienz|scadenz)")


PAROLE_RACCONTO = 14
#: Un fatto capitato a chi parla («mi hanno trovato un coltello in macchina», «il testimone ha detto il falso»): al telefono
#: è già una domanda, anche senza «cosa posso fare?».
_FATTO_RACCONTATO = re.compile(
    r"^(?:(?:ma|e|allora|senta|scusi|buongiorno|salve|lex)\W+)*(?:"
    r"(?:non )?(?:mi|ci) (?:\w+ ){0,3}\w{3,}|(?:non )?(?:ho|abbiamo|sono|siamo|ero|eravamo|avevo|stavo|guidavo|lavoro|lavoravo|devo|dovevo) \w{3,}|"
    r"(?:il|la|lo|l|i|gli|le|un|una|uno|hanno|ha|c e|e) (?:\w+ ){0,5}(?:ha|hanno|e|sono|vuole|vogliono|non|mi|ci|dice|dicono|continua)\b|"
    r"(?:mi[oa]|miei|mie|nostr[oaie]|quell[oaie]) \w{3,})")


def voce_del_racconto(domanda: str) -> str | None:
    """La voce il cui termine è in un fatto raccontato senza domanda, se è una sola. Vale solo quando nessuna scheda specifica
    riconosce il caso (``voci_vicine.pronta``)."""
    testo = segnali_del_testo(domanda)
    if "strumento:" in domanda or "[importo]" in testo or not 4 <= len(testo.split()) <= PAROLE_RACCONTO:
        return None
    if _NELLO_STUDIO.search(testo) or not _FATTO_RACCONTATO.search(testo):
        return None
    trovate = sorted((-_ampiezza(s, testo), s.regola) for s in VOCI
                     if s.segnali[-1] in MODI_DI_CHIEDERE and s.corrisponde(testo, senza=MODI_DI_CHIEDERE))
    if not trovate or (len(trovate) > 1 and trovate[0][0] == trovate[1][0]):
        return None
    return trovate[0][1]


def domanda_generale(testo: str) -> bool:
    """La domanda, detta in generale, ha una scheda di base (``testo`` già in minuscolo e senza accenti)."""
    if _NELLO_STUDIO.search(testo) or len(testo.split()) > PAROLE_MASSIME:
        return False
    return any(s.corrisponde(testo) for s in SCHEDE)


def scheda_di_base(domanda: str) -> str | None:
    """La regola di base della domanda (la più precisa, cioè con più segnali richiesti; a parità nessuna): la risposta è quella, senza ricerche né scelte da proporre."""
    testo = segnali_del_testo(domanda)
    if "strumento:" in domanda or "[importo]" in testo or not domanda_generale(testo):
        return None
    # Prima le schede che richiedono più segnali; a parità le schede pratiche, poi le voci con il termine più lungo
    # («giudizio di appello del giudice di pace» prima di «giudice di pace»).
    trovate = sorted(((-len(s.segnali), s.regola in _VOCI, -_ampiezza(s, testo) if s.regola in _VOCI else 0, s.regola)
                      for s in SCHEDE if s.corrisponde(testo)))
    if len(trovate) > 1 and trovate[0][:3] == trovate[1][:3]:
        return None
    return trovate[0][3]


def _ampiezza(scheda, testo: str) -> int:
    """Quante lettere della domanda dicono il termine della voce."""
    return max((m.end() - m.start() for m in re.finditer(scheda.segnali[0], testo)), default=0)
