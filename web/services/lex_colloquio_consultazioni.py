"""Domande parlate sulla pratica → comandi deterministici di Lex AI, già governati da permessi e fonti.

Lex AI espone più di duecento gestori deterministici (``lex/http_*.py``) che rispondono senza modello
linguistico: controlli predeposito (D.M. 44/2011 artt. 12 e 14), presidio delle notifiche (L. 53/1994),
parti processuali, depositi e ricevute, preventivi. L'avvocato al telefono però non dice «esegui i controlli
predeposito del fascicolo 4f2a…» ma «cosa manca per depositare?». Questo modulo traduce la domanda nel
comando esatto, con il fascicolo di cui si sta parlando; non legge né scrive nulla da sé.
"""
from __future__ import annotations

import re

# (domanda parlata normalizzata, comando di Lex AI con {id} del fascicolo)
_CONSULTAZIONI = [
    (r"\b(?:cosa|che cosa) manca (?:per|prima di) (?:il )?deposit\w*|\bposso depositar\w*|\bpront\w* per (?:il )?deposito|"
     r"\bcontroll\w* (?:prima del|pre) ?deposito|\bcheck ?list (?:di |del )?deposito|\bdocumenti richiesti per (?:il )?deposito",
     "mostra la checklist di deposito del fascicolo {id}"),
    (r"\bnotific\w* (?:da fare|da depositare|in corso|pendent\w*|aperte|della (?:pratica|causa))|\bstato delle notifich\w*|"
     r"\b(?:e|sono) stat\w* notificat\w*|\bnotifica (?:e|è) (?:andata|perfezionata|completata)|\bprova della notifica",
     "mostra lo stato delle notifiche del fascicolo {id}"),
    (r"\b(?:ricevute|esito|esiti) (?:del|dei) deposit\w* (?:della|di questa) (?:pratica|causa)|\bricevute pec del deposito",
     "mostra le ricevute dei depositi del fascicolo {id}"),
]


def comando_consultazione(question: str, state: dict) -> tuple[str, str] | None:
    """(comando per Lex AI, domanda di chiarimento) oppure None se la domanda non è una di queste consultazioni."""
    from web.services.lex_colloquio_comandi import fascicolo_unico
    from web.services.lex_colloquio_studio import norm

    q = norm(question)
    for parlata, comando in _CONSULTAZIONI:
        trovata = re.search(parlata, q)
        if not trovata:
            continue
        chiave = ""
        nome = re.search(r"\b(?:della|nella|per la|sulla) (?:pratica|causa) (.+?)$|\b(?:del|nel|per il|sul) fascicolo (.+?)$", q)
        if nome and (nome[1] or nome[2]) and not re.fullmatch(r"(?:aperta|in corso|attuale)", nome[1] or nome[2]):
            chiave, domanda = fascicolo_unico(nome[1] or nome[2])
            if domanda:
                return "", domanda
        chiave = chiave or state.get("case") or (state.get("udienza") or {}).get("case") or state.get("ultimo_fascicolo") or ""
        if not chiave:
            return "", "Di quale pratica parliamo? Mi dica il cliente o il numero di ruolo."
        ruolo = trovata[1] if trovata.re.groups else ""
        return comando.format(id=chiave, ruolo=ruolo), ""
    return None
