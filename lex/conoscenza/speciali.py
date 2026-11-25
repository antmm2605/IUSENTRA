"""Ricerca della DISCIPLINA SPECIALE per le sezioni essenziali che si reggono sulla norma generale della materia.

Da avvocato la norma generale non è sempre una lacuna (per molti contratti tipici giudice e prescrizione sono quelli
generali): conta sapere se una disciplina speciale esiste e se è stata trovata. Per ogni sezione essenziale coperta
solo dalla norma generale si cerca:

- nel registro delle norme di Lex (testo vigente di codici, codici di settore e leggi speciali) le frasi della stessa
  sezione (termine, giudice e forma, rimedio) che NOMINANO l'istituto con una parola distintiva del suo nome o dei suoi
  sinonimi (parole rare nel registro, non «contratto» o «diritto»);
- per i reati, dal testo dell'articolo: pena massima, competenza (giudice di pace, corte di assise, tribunale collegiale
  o monocratico: art. 4 d.lgs. 274/2000, artt. 5, 33-bis e 33-ter c.p.p.), citazione diretta (art. 550 c.p.p.),
  tempo necessario a prescrivere (art. 157 c.p.) e procedibilità d'ufficio se il testo non prevede la querela
  (art. 50 c.p.p.).

L'esito si registra nella scheda (``ricerca_speciale``): norma speciale trovata, oppure «nessuna disciplina speciale:
si applica la norma generale» con l'elenco di dove si è cercato.
"""
from __future__ import annotations

import re
from functools import lru_cache

from lex.harness.modello import Punto, Rif

from .testo_norme import _NOZIONE, abrogazione_nelle_note, ancora, classifica, frasi

ETICHETTA_SPECIALE = "Disciplina speciale"
_PRESCRIZIONE = re.compile(r"\bprescri|\bdecad|\bdenunzi|\bentro\b", re.I)
_GENERICHE = frozenset(
    "contratto contratti diritto diritti azione azioni domanda giudice termine termini norma norme disposizioni generale "
    "generali articolo articoli codice parte parti legge procedimento processo obbligazione obbligazioni rapporto "
    "rapporti pagamento somma somme danno danni risarcimento persona persone cosa cose effetti effetto soggetti "
    "relativo relativi materia caso casi istituto ufficio tribunale sentenza ricorso giudizio modifica modifiche "
    "condizioni condizione comune comuni beni bene titolo".split())


def _radici(testo: str) -> set[str]:
    from lex.harness.norme import normalizza

    return {w[:7] for w in re.findall(r"[a-z]+", normalizza(testo)) if len(w) >= 6 and w not in _GENERICHE}


# Dove si cerca la disciplina speciale (insiemi chiusi, dichiarati nella scheda): le norme sulla prescrizione e la
# decadenza del codice civile e dei codici di settore; le norme sulla competenza e sul rito.
CERCA_TERMINI_CC = tuple(f"cc:{n}" for n in list(range(2934, 2970)) + [1137, 1442, 1449, 1495, 1667, 1669, 2378])
ATTI_SETTORE_TERMINI = ("dlgs206", "dlgs28", "l392", "l431", "dlgs209", "tub", "tuf", "ccii")
CERCA_GIUDICE = ("cpc:7", "cpc:20", "cpc:21", "cpc:22", "cpc:23", "cpc:25", "cpc:28", "cpc:50bis", "cpc:409", "cpc:413",
                 "cpc:442", "cpc:447bis", "cpc:473bis", "dlgs168:3", "dlgs206:66bis", "dlgs206:33")
DOVE = {"termini": "norme sulla prescrizione e sulla decadenza del codice civile (artt. 2934-2969, 1137, 1442, 1449, 1495, "
                   "1667, 1669, 2378) e dei codici di settore (consumo, mediazione, locazioni, assicurazioni, TUB, TUF, CCII)",
        "giudice_rito": "norme sulla competenza e sul rito (artt. 7, 20-23, 25, 28, 50-bis, 409, 413, 442, 447-bis, 473-bis "
                        "c.p.c.; art. 3 d.lgs. 168/2003; artt. 33 e 66-bis cod. consumo)",
        "rimedi": "norme dell'istituto e norme generali sui rimedi"}


def _candidate(sezione: str) -> list[str]:
    from lex.harness.norme import NORME

    if sezione == "termini":
        return [k for k in CERCA_TERMINI_CC if k in NORME] + [k for k in NORME if k.split(":")[0] in ATTI_SETTORE_TERMINI]
    if sezione == "giudice_rito":
        return [k for k in CERCA_GIUDICE if k in NORME]
    return []


def radici_nome(nome: str) -> set[str]:
    """Le parole del nome che individuano l'istituto («Trasporto di cose» → «traspor»; «Società in nome collettivo» →
    «societ», «collett»). Senza le parole generiche e senza la parte dopo i due punti («Vendita: disposizioni generali»)."""
    base = re.split(r"[:(]", nome)[0]
    return {r[:6] for r in _radici(base)}


def cerca_speciale(nome: str, sinonimi: list[str], sezione: str, proprie: set[str],
                   limite: int = 2) -> list[tuple[Punto, str]]:
    """Frasi delle norme speciali della sezione che nominano l'istituto con una parola del suo nome."""
    from lex.harness.norme import normalizza

    radici = radici_nome(nome)
    if not radici:
        return []
    out = []
    for chiave in _candidate(sezione):
        if chiave in proprie or abrogazione_nelle_note(chiave):
            continue
        for f in frasi(chiave):
            parole = re.findall(r"[a-z]+", normalizza(f.leggibile))
            if not any(w.startswith(r) for w in parole for r in radici):
                continue
            if sezione == "termini" and not (_PRESCRIZIONE.search(f.leggibile) and classifica(f) == "termini"):
                continue
            a = ancora(f)
            if a:
                out.append((Punto(f.leggibile, [Rif(chiave, a)]), chiave))
                break
        if len(out) >= limite:
            break
    return out


def nozione(norme: list[str], gia: set[str]) -> Punto | None:
    """La frase che dà la nozione o la fattispecie dell'istituto, fra le frasi delle sue norme non già riportate."""
    for chiave in norme:
        for f in frasi(chiave):
            if f.leggibile in gia:
                continue
            if _NOZIONE.search(f.leggibile[:200]) or re.search(r"\bsi ha\b|\bè (?:il|la) \w+ (?:che|con cui|col quale)",
                                                                  f.leggibile[:200], re.I):
                a = ancora(f)
                if a:
                    return Punto(f.leggibile, [Rif(chiave, a)])
    return None


# --------------------------------------------------------------------------------------------- reati
_NUMERI = {"uno": 1, "un": 1, "due": 2, "tre": 3, "quattro": 4, "cinque": 5, "sei": 6, "sette": 7, "otto": 8, "nove": 9,
           "dieci": 10, "undici": 11, "dodici": 12, "tredici": 13, "quattordici": 14, "quindici": 15, "sedici": 16,
           "diciassette": 17, "diciotto": 18, "diciannove": 19, "venti": 20, "ventuno": 21, "ventidue": 22,
           "ventitre": 23, "ventiquattro": 24, "trenta": 30}


def _numero(t: str) -> float | None:
    t = t.lower().strip(" ,.;").replace("'", "")
    if t.isdigit():
        return float(t)
    return float(_NUMERI[t]) if t in _NUMERI else None


@lru_cache(maxsize=2048)
def pena(chiave: str) -> dict | None:
    """Pena del primo comma letta dal testo: {«tipo»: delitto|contravvenzione, «massimo»: anni (None se solo pecuniaria),
    «ergastolo»: bool, «ancora»: parole lette}."""
    from lex.harness.norme import testo_norma

    t = testo_norma(chiave)
    if t is None:
        return None
    testo = " ".join(t.testo.split())[:1500]
    if re.search(r"\bergastolo\b", testo[:400], re.I):
        return {"tipo": "delitto", "massimo": None, "ergastolo": True, "ancora": "ergastolo"}
    pena_rx = (r"(reclusione|arresto)\s+(?:da\s+(\S+)\s+(?:giorni|mesi|anni)\s+a\s+(\S+)\s+(mesi|anni)(?:\s+e\s+(\S+)\s+mesi)?|"
               r"fino\s+a\s+(\S+)\s+(mesi|anni)|non\s+inferiore\s+ad?\s+(?:anni\s+)?(\S+)(?:\s+anni)?)")
    m = re.search(pena_rx, testo, re.I)
    if not m:
        if re.search(r"\b(?:multa|ammenda)\b", testo[:600], re.I):
            tipo = "contravvenzione" if re.search(r"\bammenda\b", testo[:600], re.I) else "delitto"
            return {"tipo": tipo, "massimo": None, "ergastolo": False, "ancora": ""}
        return None
    tipo = "contravvenzione" if m.group(1).lower() == "arresto" else "delitto"
    if m.group(3):
        n, unita = _numero(m.group(3)), m.group(4).lower()
        if n is not None and m.group(5) and _numero(m.group(5)):
            n += _numero(m.group(5)) / 12
    elif m.group(6):
        n, unita = _numero(m.group(6)), m.group(7).lower()
    else:
        n, unita = 24.0, "anni"       # «non inferiore a …»: il massimo è quello della specie di pena (art. 23 c.p.)
    if n is None:
        return None
    massimo = n / 12 if unita == "mesi" else n
    return {"tipo": tipo, "massimo": massimo, "ergastolo": False, "ancora": m.group(0)}


def _nel_testo(chiave_lista: str, numero: str, dopo: str = "", prima: str = "") -> str:
    """Il passo della norma (elenco di articoli) che contiene il numero dell'articolo: ancora letterale o vuoto."""
    from lex.harness.norme import testo_norma

    t = testo_norma(chiave_lista)
    if t is None:
        return ""
    testo = " ".join(t.testo.split())
    i = testo.find(dopo) if dopo else 0
    j = testo.find(prima, i + 1) if prima else len(testo)
    if i < 0:
        return ""
    tratto = testo[i:j if j > 0 else len(testo)]
    n = re.sub(r"^(\d+)([a-z]+)$", r"\1-\2", numero)
    m = re.search(rf"(?<![\d-]){re.escape(n)}(?![\d]|-[a-z])", tratto)
    if not m:
        return ""
    a, b = max(0, m.start() - 40), min(len(tratto), m.end() + 10)
    pezzo = tratto[a:b]
    pezzo = pezzo[pezzo.find(" ") + 1:] if a else pezzo
    pezzo = re.split(r"\(\(|\)\)", pezzo)[0].strip(" ,;")
    return pezzo if len(pezzo) >= 8 else ""


# Delitti esclusi dalla corte di assise anche se aggravati (art. 5, lett. a, c.p.p.): tentato omicidio, rapina,
# estorsione, associazioni di tipo mafioso.
_ESCLUSI_ASSISE = ("628", "629", "416bis")


def punti_reato(chiave: str) -> list[tuple[str, Punto, str]]:
    """Competenza, rito, prescrizione e procedibilità del reato calcolati dal testo dell'articolo (primo comma)."""
    from lex.harness.norme import NORME

    if not chiave.startswith("cp:") or chiave not in NORME:
        return []
    numero = chiave.split(":")[1]
    base = re.match(r"\d+", numero)
    if not base or int(base.group()) < 241:
        return []
    p = pena(chiave)
    if p is None:
        return []
    cit = NORME[chiave].citazione
    out: list[tuple[str, Punto, str]] = []
    rif_pena = [Rif(chiave, p["ancora"])] if p["ancora"] else []
    y = p["massimo"]
    # --- competenza (art. 4 d.lgs. 274/2000, artt. 5, 33-bis, 33-ter c.p.p.)
    gdp = _nel_testo("dlgs274:4", numero, "Il giudice di pace e' competente", "2.")
    lettera_b = 314 <= int(base.group()) <= 335 and numero not in ("329", "331", "332", "334", "335")
    lista_c = _nel_testo("cpp:33bis", numero, "c) delitti previsti dagli articoli", "del codice penale")
    if gdp:
        out.append(("giudice_rito", Punto(f"Il reato dell'{cit} è nell'elenco dei reati di competenza del giudice di pace "
                                          "(art. 4 d.lgs. 274/2000): verificare i limiti scritti accanto all'articolo.",
                                          [Rif("dlgs274:4", gdp)]), "Competenza dal testo"))
    elif p["ergastolo"] or (y is not None and y >= 24 and numero not in _ESCLUSI_ASSISE) or \
            _nel_testo("cpp:5", numero, "b) per i delitti consumati previsti dagli articoli", "del codice penale"):
        out.append(("giudice_rito", Punto(f"{cit}: pena dell'ergastolo o della reclusione non inferiore nel massimo a "
                                          "ventiquattro anni, o delitto elencato: competente la corte di assise (art. 5 "
                                          "c.p.p.).", [Rif("cpp:5", "La corte di assise e' competente")] + rif_pena),
                    "Competenza dal testo"))
    elif lettera_b or lista_c or (y is not None and y > 10):
        motivo = ("delitto dei pubblici ufficiali contro la pubblica amministrazione (art. 33-bis, comma 1, lett. b)"
                  if lettera_b else "delitto elencato nell'art. 33-bis, comma 1, lett. c)" if lista_c
                  else f"pena massima di {y:g} anni, superiore a dieci (art. 33-bis, comma 2)")
        rif = [Rif("cpp:33bis", "Sono attribuiti al tribunale in composizione collegiale")]
        rif += [Rif("cpp:33bis", lista_c)] if lista_c else rif_pena if not lettera_b else []
        out.append(("giudice_rito", Punto(f"{cit}: tribunale in composizione collegiale — {motivo} c.p.p.", rif),
                    "Competenza dal testo"))
    else:
        out.append(("giudice_rito", Punto(f"{cit}: tribunale in composizione monocratica (art. 33-ter, comma 2, c.p.p.)"
                                          + (f", pena massima di {y:g} anni." if y is not None else "."),
                                          [Rif("cpp:33ter", "Il tribunale giudica in composizione monocratica, altresi', "
                                                            "in tutti i casi non previsti dall'articolo 33-bis")] + rif_pena),
                    "Competenza dal testo"))
        if y is not None and y <= 4 or y is None:
            out.append(("giudice_rito", Punto(f"{cit}: pena non superiore nel massimo a quattro anni o pecuniaria: citazione "
                                              "diretta a giudizio del pubblico ministero (art. 550 c.p.p.).",
                                              [Rif("cpp:550", "il pubblico ministero esercita l'azione penale con la "
                                                              "citazione diretta a giudizio")] + rif_pena),
                        "Rito dal testo"))
    # --- prescrizione (art. 157 c.p.)
    if not p["ergastolo"]:
        minimo = 6 if p["tipo"] == "delitto" else 4
        anni = max(y or 0, minimo)
        out.append(("termini", Punto(
            f"{cit}: {'pena massima di ' + format(y, 'g') + ' anni' if y else 'pena solo pecuniaria'} "
            f"({p['tipo']}): tempo necessario a prescrivere {anni:g} anni (art. 157, primo comma, c.p.), salvi gli effetti "
            "delle circostanze ad effetto speciale e degli atti interruttivi.",
            [Rif("cp:157", "La prescrizione estingue il reato decorso il tempo corrispondente al massimo della pena "
                           "edittale stabilita dalla legge")] + rif_pena), "Prescrizione calcolata dal testo"))
    # --- procedibilità
    from lex.harness.norme import testo_norma

    corpo = re.split(r"-{5,}|AGGIORNAMENTO \(", testo_norma(chiave).testo)[0]
    if not re.search(r"\bquerela\b", corpo, re.I):
        out.append(("presupposti", Punto(f"{cit}: il testo non prevede la querela: l'azione penale si esercita d'ufficio "
                                         "(art. 50, comma 2, c.p.p.).",
                                         [Rif("cpp:50", "Quando non e' necessaria la querela, la richiesta, l'istanza o "
                                                        "l'autorizzazione a procedere, l'azione penale e' esercitata di ufficio")]),
                    "Procedibilità dal testo"))
    return out
