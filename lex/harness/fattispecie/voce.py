"""Le voci di legge: una parola del diritto spiegata in due frasi con la sua norma («che cos'è la litispendenza?»).

Terzo banco del 26/12/2026: su 110 domande da avvocato mai viste il motore rispondeva subito a 33; per le parole del
diritto chiedeva la materia o cercava per oltre un minuto. Una voce è una scheda generale più corta: il termine, il modo
di chiederlo, le frasi con le parole della norma. Una scheda pratica sulla stessa parola ha la precedenza
(``materia_base.scheda_di_base``).
"""
from __future__ import annotations

from .domanda_generale import generale
from .schede import Punto, Scheda

#: Il modo di chiedere di chi vuole sapere che cosa dice la legge.
CHIEDE = (
    r"\bcos e|(?:^|che |a |di |su )cosa\b|(?:^|e |ma |poi )cosa (?:e|sono|succede|posso|devo|rischi|faccio)|\bcosa (?:significa|comporta|prevede|succede|rischi\w*|posso|devo|faccio|fare)\b|"
    r"\bche (?:succede|capita|rischi|termin|facci|posso|devo|significa|vuol dire|document|differenz|valore|diritt|fa|fine|tipo|maggioranz|requisit|effett|obblig|poter)|\bdifferenz|"
    r"\bcome (?:si|mi|ci|lo|la|funziona|posso|possiamo|faccio|facciamo|viene|vengono|rispond\w+|chied\w+)\b|\bspieg|\bquando\b|\bquant[oiea]\b|\bquali?\b|\bchi\b|\bentro\b|\bdove\b|"
    r"\bposso\b|\bpossono\b|\bpossiamo\b|\bpuo\b|\bdevo\b|\bdobbiamo\b|\bbasta\b|\bho diritto\b|\be (?:obbligator|valid|reato|legal|necessari|possibil|pignorabil)|\bserve\b|\bspett|\bparlami\b|\bdefinizion|"
    r"\bsignificat|\bin cosa consiste|\bottengo\b|\bottenere\b|\be (?:giusto|corretto|regolare|normale)\b|\bconviene\b|\bche cosa\b|\bmi (?:aiut|tocca)")
#: Il modo di chiedere di un reato.
CHIEDE_REATO = (r"\bcos e|\bcosa\b|\bche\b|\bquando\b|\bquant|\bcome\b|\bchi\b|\bspieg|\bdifferenz|\bparlami|\be (?:reato|punibil|procedibil)|"
                r"\bserve\b|\bsi prescriv|\bposso\b|\bsi puo\b|\brischi")
#: Forme di domanda che un fatto raccontato al telefono può non avere (``materia_base._voci_del_racconto``).
MODI_DI_CHIEDERE = frozenset({CHIEDE, CHIEDE_REATO})
#: Un caso raccontato (date, importi, clienti): lo leggono gli strumenti specifici.
CASO = r"\d{1,2}/\d{1,2}/\d{4}|\beuro\b|\bcliente\b|\bclienti\b|(?<!zione )\bassistit"


def voce(regola: str, materia: str, nome: str, termine: str, *frasi: Punto, con: str = "", esclusi: str = "",
         chiede: str = CHIEDE, dati: tuple[str, ...] = (), consigli: tuple[str, ...] = (), caso: str = CASO) -> Scheda:
    """``voce("vp_litispendenza", "processo civile", "litispendenza", r"litispenden", norma(…), norma(…))``."""
    return generale(
        regola, materia, nome, (termine, con, chiede) if con else (termine, chiede), list(frasi[:2]), resto=tuple(frasi[2:]),
        esclusi=f"{caso}|{esclusi}" if esclusi else caso, dati=dati, consigli=consigli,
        sinonimi=(f"significato di {nome}", f"{nome} in generale"),
        situazioni=(f"che cos'è: {nome}", f"come funziona: {nome}", f"quando si applica: {nome}"))
