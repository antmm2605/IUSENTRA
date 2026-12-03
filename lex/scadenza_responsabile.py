"""Selezione esatta del responsabile in creazione e modifica della scadenza."""
from __future__ import annotations


def nome_responsabile(utente) -> str:
    return utente.nome_completo or utente.username


def riferimento_responsabile(gestore, riferimento: str):
    from pct.template_atti_lex_service import normalize_text

    riferimento = riferimento.strip(' «»“”"')
    if riferimento.casefold().startswith("id "):
        candidato = gestore.get(riferimento[3:].strip())
        return candidato if candidato and candidato.attivo else None
    chiave = normalize_text(riferimento)
    if not chiave:
        return None
    candidati = [utente for utente in gestore.tutti(solo_attivi=True) if chiave in {
        normalize_text(utente.nome_completo), normalize_text(utente.username),
    }]
    return candidati[0] if len(candidati) == 1 else None
