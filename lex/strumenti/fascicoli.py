"""Il fascicolo nominato nella domanda, cercato fra i fascicoli dello studio.

La scelta dello strumento mette nel parametro ``fascicolo`` il nome o il numero che la domanda dice («Mario Rossi»,
«Rossi contro Bianchi», «RG 4521/2024», «2024/118»); «corrente» vale solo se un fascicolo è aperto. Qui il nome diventa
un fascicolo vero:

- **uno** solo corrisponde → si usa quello (``fascicolo_id``);
- **più di uno** corrisponde → Lex non sceglie: propone l'elenco e chiede quale;
- **nessuno** → Lex lo dice e chiede di indicarlo meglio; non ripiega mai sul fascicolo aperto né sul primo trovato.

Leggere il fascicolo sbagliato è un errore grave (si riferirebbero al cliente atti, termini e conti di un'altra causa):
per questo basta un secondo candidato plausibile per chiedere. La somiglianza dei nomi è quella del dominio
(``pct.ricerca_cliente_fascicolo``, la stessa del presidio PEC); in più qui si confrontano numero di ruolo, numero dello
studio e controparte. Il modulo non conosce Flask: riceve l'elenco dei fascicoli (o la funzione che li dà).
"""
from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

CHIEDI_QUALE = "Ho trovato più fascicoli per «{nome}»: quale intendi?"
NON_TROVATO = "Non trovo un fascicolo per «{nome}»: indicami il cliente, la controparte o il numero di ruolo."
QUALE_FASCICOLO = "Di quale fascicolo parli? Nessun fascicolo è aperto: indicami il cliente, la controparte o il numero di ruolo."
MASSIMO_PROPOSTE = 6
_SEPARATORE_PARTI = re.compile(r"\s+(?:contro|c\.|vs\.?)\s+|\s*/\s*(?=[A-Za-z])", re.IGNORECASE)


@dataclass
class Risoluzione:
    stato: str  # uno | piu | nessuno
    indicato: str
    fascicolo_id: str = ""
    candidati: list[dict[str, Any]] = field(default_factory=list)

    @property
    def messaggio(self) -> str:
        if self.stato == "piu":
            return CHIEDI_QUALE.format(nome=self.indicato)
        if self.stato == "nessuno":
            return NON_TROVATO.format(nome=self.indicato)
        return ""

    def to_dict(self) -> dict[str, Any]:
        return {"stato": self.stato, "indicato": self.indicato, "fascicolo_id": self.fascicolo_id, "candidati": self.candidati}


def _campo(oggetto: Any, nome: str) -> str:
    valore = oggetto.get(nome) if isinstance(oggetto, dict) else getattr(oggetto, nome, "")
    return str(valore or "").strip()


def _voce(fascicolo: Any, cliente: str = "") -> dict[str, Any]:
    ruolo = _campo(fascicolo, "numero_rg")
    anno = _campo(fascicolo, "anno_rg")
    parti = [_campo(fascicolo, "numero"), _campo(fascicolo, "titolo"), cliente or _campo(fascicolo, "nome_cliente")]
    if _campo(fascicolo, "controparte"):
        parti.append("contro " + _campo(fascicolo, "controparte"))
    if ruolo and anno not in ("", "0"):
        parti.append(f"RG {ruolo}/{anno}")
    return {"fascicolo_id": _campo(fascicolo, "id"), "etichetta": " — ".join(p for p in parti if p)}


def _per_ruolo(fascicoli: list[Any], indicato: str) -> list[Any] | None:
    """I fascicoli con quel numero di ruolo («RG 4521/2024») o quel numero dello studio («2024/118»); None se il nome
    indicato non è un numero."""
    m = re.fullmatch(r"RG\s*(\d{1,7})/((?:19|20)\d{2})", indicato.strip(), re.IGNORECASE)
    if m:
        numero, anno = m.group(1).lstrip("0"), m.group(2)
        return [f for f in fascicoli if _campo(f, "numero_rg").split("/")[0].lstrip("0") == numero
                and (_campo(f, "anno_rg") == anno or _campo(f, "numero_rg").endswith("/" + anno))]
    if re.fullmatch(r"(?:19|20)\d{2}/\d{1,5}", indicato.strip()):
        anno, progressivo = indicato.strip().split("/")
        uscita = []
        for f in fascicoli:
            pezzi = _campo(f, "numero").split("/")
            if len(pezzi) == 2 and pezzi[0] == anno and pezzi[1].lstrip("0") == progressivo.lstrip("0"):
                uscita.append(f)
        return uscita
    return None


def risolvi(indicato: str, fascicoli: Iterable[Any], *, clienti_per_id: dict[str, Any] | None = None) -> Risoluzione:
    """Il fascicolo che la domanda nomina, fra quelli non archiviati dello studio."""
    from pct.ricerca_cliente_fascicolo import cerca_fascicoli, normalizza, punteggio_nome

    indicato = str(indicato or "").strip()
    elenco = [f for f in fascicoli if _campo(f, "stato").upper() != "ARCHIVIATO"]
    per_id = {_campo(f, "id"): f for f in elenco}
    per_ruolo = _per_ruolo(elenco, indicato)
    if per_ruolo is not None:
        trovati = [_voce(f) for f in per_ruolo]
    else:
        parti = [p.strip() for p in _SEPARATORE_PARTI.split(indicato) if p.strip()]
        principale = parti[0] if parti else indicato
        candidati = cerca_fascicoli(elenco, richiesta=principale, clienti_per_id=clienti_per_id or {}, limite=50)
        ids = [c.fascicolo_id for c in candidati]
        # Anche per controparte: «la causa contro la Beta spa», o il nome detto per primo che è la controparte.
        for f in elenco:
            if _campo(f, "id") not in ids and any(punteggio_nome(p, _campo(f, "controparte")) >= 0.86 or (
                    len(normalizza(p)) >= 4 and normalizza(p) in normalizza(_campo(f, "controparte"))) for p in parti):
                ids.append(_campo(f, "id"))
        if not ids:
            # «sfratto Marchetti», «condominio Via Roma 12»: tutte le parole dette stanno nel fascicolo (titolo, cliente,
            # controparte, numero), anche non di seguito.
            dette = [w for w in normalizza(principale).split() if len(w) >= 3 or w.isdigit()]
            for f in elenco:
                testo = set(normalizza(" ".join(_campo(f, k) for k in ("titolo", "nome_cliente", "controparte", "numero"))).split())
                if dette and all(w in testo for w in dette):
                    ids.append(_campo(f, "id"))
        if len(parti) > 1:  # «Rossi contro Bianchi»: fra i fascicoli di Rossi, quelli con Bianchi dall'altra parte (o viceversa)
            def entrambe(f: Any) -> bool:
                testo = normalizza(" ".join(_campo(f, k) for k in ("titolo", "controparte", "nome_cliente")))
                return all(normalizza(p) in testo or punteggio_nome(p, _campo(f, "controparte")) >= 0.86
                           or punteggio_nome(p, _campo(f, "nome_cliente")) >= 0.86 for p in parti)

            stretti = [i for i in ids if entrambe(per_id[i])]
            ids = stretti or ids
        certi = [c.fascicolo_id for c in candidati if c.certo and c.fascicolo_id in ids]
        # Un solo fascicolo sicuro e gli altri solo somiglianti: resta comunque il dubbio se gli altri sono dello stesso
        # nome (omonimi, più cause dello stesso cliente): si tiene il sicuro solo se è l'unico candidato sicuro.
        if len(certi) == 1 and all(not c.certo for c in candidati if c.fascicolo_id != certi[0]) and len(ids) > 1:
            ids = certi
        etichette = {c.fascicolo_id: c.cliente for c in candidati}
        trovati = [_voce(per_id[i], etichette.get(i, "")) for i in ids if i in per_id]
    if len(trovati) == 1:
        return Risoluzione("uno", indicato, fascicolo_id=trovati[0]["fascicolo_id"], candidati=trovati)
    if not trovati:
        return Risoluzione("nessuno", indicato)
    return Risoluzione("piu", indicato, candidati=trovati[:MASSIMO_PROPOSTE])


_FUORI_DALL_APPLICAZIONE = False


def fascicoli_dello_studio() -> tuple[list[Any], dict[str, Any]]:
    """I fascicoli e i clienti dello studio corrente (dentro l'applicazione); liste vuote se i gestori non ci sono."""
    global _FUORI_DALL_APPLICAZIONE
    if _FUORI_DALL_APPLICAZIONE:
        return [], {}
    try:
        from web.helpers import get_clienti, get_fascicoli
    except Exception:  # fuori dall'applicazione (prove, misure): non si riprova a ogni domanda
        _FUORI_DALL_APPLICAZIONE = True
        return [], {}
    try:
        fascicoli = list(get_fascicoli().tutti(archiviati=False))
        clienti = {str(getattr(c, "id", "") or ""): c for c in get_clienti().tutti()}
        return fascicoli, clienti
    except Exception:
        return [], {}


Cerca = Callable[[str], Risoluzione]


def cerca_nello_studio(indicato: str) -> Risoluzione | None:
    """La ricerca predefinita; None se i fascicoli dello studio non sono leggibili da qui (allora decide chi esegue)."""
    fascicoli, clienti = fascicoli_dello_studio()
    if not fascicoli:
        return None
    return risolvi(indicato, fascicoli, clienti_per_id=clienti)


__all__ = ["CHIEDI_QUALE", "NON_TROVATO", "QUALE_FASCICOLO", "Risoluzione", "cerca_nello_studio", "fascicoli_dello_studio", "risolvi"]
