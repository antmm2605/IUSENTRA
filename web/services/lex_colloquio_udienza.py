"""Per chi è un'udienza: cliente e controparte detti insieme a data, ruolo e ufficio.

Richiesta dell'avvocato del 27/12/2026: «devo sapere per quale cliente, così la risposta è incompleta». L'agenda può
non avere il fascicolo collegato: in quel caso vale l'unico fascicolo dello studio con lo stesso numero di ruolo e lo
stesso ufficio. Con due fascicoli possibili, o nessuno, Lex dice che il cliente non è collegato e non lo indovina.
"""
from __future__ import annotations

from web import helpers
from web.services import lex_colloquio_fonti as db

NON_COLLEGATO = "cliente non collegato in agenda"


def _nome(valore: str, limite: int = 60) -> str:
    from web.services.lex_colloquio_studio import short

    return short(" ".join(p.capitalize() if p.isupper() else p for p in str(valore or "").split()), limite)


_MINUSCOLE = {"di", "del", "della", "dell", "dei", "delle", "per", "i", "il", "la", "e", "in", "a"}
_SIGLE = {"TAR", "CTP", "CTR", "CGT", "INPS", "INAIL"}


def ufficio(evento, limite: int = 75) -> str:
    """«Tribunale di Torino» anche quando in agenda è scritto tutto in maiuscolo."""
    from web.services.lex_colloquio_studio import short

    testo = " ".join(str(getattr(evento, "tribunale", "") or "").split())
    if testo.isupper():
        testo = " ".join(p if p in _SIGLE else p.lower() if n and p.lower() in _MINUSCOLE else p.capitalize()
                         for n, p in enumerate(testo.split()))
    return short(testo, limite)


def fascicolo(evento):
    """Il fascicolo collegato all'evento o l'unico con lo stesso ruolo e lo stesso ufficio, se l'utente può vederlo."""
    from web.services.lex_colloquio_studio import norm, reference, rg

    collegato = getattr(evento, "id_fascicolo", "") or ""
    if collegato:
        return db.case_by_id(collegato)
    ruolo, ufficio = rg(getattr(evento, "procedimento", "")), norm(getattr(evento, "tribunale", ""))
    if not ruolo or not ufficio or not db.allowed("fascicoli.leggi"):
        return None
    try:
        possibili = db.cases(query=ruolo)
    except (db.TooMany, PermissionError):
        return None
    cliente = getattr(evento, "id_cliente", "") or ""
    trovati = [c for c in possibili if reference(c) == ruolo and norm(c.tribunale) == ufficio
               and (not cliente or not c.id_cliente or c.id_cliente == cliente)]
    return db.case_by_id(trovati[0].id) if len(trovati) == 1 else None


def parti(evento) -> tuple[str, str]:
    """(cliente, controparte) come si dicono; stringhe vuote se non risultano."""
    pratica = fascicolo(evento)
    cliente = getattr(pratica, "nome_cliente", "") or ""
    if not cliente:
        identificativo = getattr(evento, "id_cliente", "") or getattr(pratica, "id_cliente", "") or ""
        if identificativo and db.allowed("clienti.leggi") and db.cliente_visibile(identificativo):
            cliente = getattr(helpers.get_clienti().get(identificativo), "nome_completo", "") or ""
    return _nome(cliente or getattr(evento, "cliente", "")), _nome(getattr(pratica, "controparte", ""))


def per_chi(evento) -> str:
    """«per Mario Rossi contro Beta S.r.l.»; senza cliente lo dichiara."""
    cliente, controparte = parti(evento)
    if cliente:
        return f"per {cliente}" + (f" contro {controparte}" if controparte else "")
    if not db.allowed("fascicoli.leggi"):  # non è stato guardato: non si può dire che il collegamento manca
        return ""
    return NON_COLLEGATO + (f", controparte {controparte}" if controparte else "")


def con_cliente(dettaglio: str, evento, pratica=None, cliente=None) -> str:
    """Il dettaglio dell'evento preceduto da «per chi è»: niente se la pratica o il cliente sono già stati detti."""
    if pratica:
        return dettaglio
    if cliente:
        controparte = parti(evento)[1]
        chi = f"contro {controparte}" if controparte else ""
    elif getattr(evento, "tipo", "UDIENZA") == "UDIENZA":
        chi = per_chi(evento)
    else:
        return con_chi(dettaglio, evento)
    return ", ".join(filter(None, [chi, dettaglio]))


def con_chi(dettaglio: str, evento) -> str:
    """Un impegno: «Incontro, Studio, con Mario Rossi» (per un'udienza «per …»), se il nome non è già nel titolo."""
    nome = parti(evento)[0]
    detto = {p for p in dettaglio.lower().replace(",", " ").split() if len(p) > 2}
    if not nome or {p for p in nome.lower().split() if len(p) > 2} <= detto:
        return dettaglio
    return ", ".join(filter(None, [dettaglio, f"{'per' if getattr(evento, 'tipo', '') == 'UDIENZA' else 'con'} {nome}"]))


def ruolo_e_cliente(ruolo: str, evento, pratica=None, cliente=None) -> str:
    """«RG 805/2026 per Mario Rossi contro Beta S.r.l.»: la forma breve per più udienze dette nella stessa frase."""
    if pratica:
        return ruolo
    nome, controparte = parti(evento)
    nome = "" if cliente else nome
    return ruolo + (f" per {nome}" if nome else "") + (f" contro {controparte}" if controparte else "")


__all__ = ["NON_COLLEGATO", "ruolo_e_cliente", "con_chi", "con_cliente", "fascicolo", "parti", "per_chi", "ufficio"]
