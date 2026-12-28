"""Dal modello di decisione alla risposta: subito, «se ho capito bene…», oppure «intende questo o quello?».

Una domanda detta con parole che nessuna regola prevede passa al modello di decisione (``decisione``), che dice di quale
voce parla e con quale percentuale di certezza. La risposta è sempre quella già scritta nella voce, con le sue norme:

- certezza alta: la risposta, subito;
- certezza buona: risposta pronta, con in testa che cosa Lex ha capito e le altre voci a un clic (decisione dell'avvocato
  del 30/11/2026, «risposta pronta + alternative»);
- meno: Lex propone le due o tre voci in testa e chiede; la scelta resta all'avvocato;
- nessuna voce vicina, oppure non è una questione di diritto: nessuna proposta.

Il modello impara dai nomi delle voci, dalle domande comuni (``dati/domande_comuni.jsonl``) e dai racconti
(``dati/racconti``) con ``scripts/addestra_decisione.py``: nessun dato dello studio. Se il servizio di significato non
risponde, tutto resta com'è senza proposte.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

DATI = Path(__file__).parent / "dati"
DOMANDE = DATI / "domande_comuni.jsonl"
RACCONTI = DATI / "racconti"  # un file per materia, più le frasi che non chiedono la legge
PAROLE_MASSIME = 40           # oltre, è un caso con i suoi fatti: lo leggono gli strumenti
MASSIMO = 3
QUOTA = 0.15                  # si propone una voce solo se vale almeno questa parte della prima
A_DISPOSIZIONE = 0.02         # accanto a una risposta non certa basta questa percentuale per tenere pronta l'altra lettura
FUORI_DAL_DIRITTO = 0.13      # su 484 questioni di legge mai sopra 0,11; su 40 frasi quotidiane quasi sempre oltre
DUBBIO_FUORI = (0.08, 0.30)   # fra questi due valori, se c'è, decide il giudice
# Certo che si parli di diritto: percentuale della voce almeno, «fuori dal diritto» al più.
CERTO_RACCONTO = (0.15, 0.02)
CERTO_DOMANDA = (0.30, 0.02)
CERTO_CORTA = (0.90, 0.01)    # frasi di tre o quattro parole
# Al telefono una risposta sbagliata si ascolta per intero, una domanda dura tre secondi: Lex chiede quando un'altra lettura
# vale almeno un quinto di quella che sta per dire. Misura del 27/12/2026 su cento frasi mai viste: risposte sbagliate dette
# da 17 a 1, giuste subito o dopo una domanda da 81 a 94. Rispetto a una soglia sulla sola certezza chiede dieci volte su
# cento in meno, con gli stessi errori. La seconda cifra vale quando il modello di decisione non risponde.
ALTRA_LETTURA_AL_TELEFONO = 0.20
CERTEZZA_AL_TELEFONO = 0.85

@lru_cache(maxsize=1)
def domande_comuni() -> tuple[tuple[str, str], ...]:
    """(domanda, regola) delle domande comuni verificate."""
    righe = (json.loads(r) for r in DOMANDE.read_text(encoding="utf-8").splitlines() if r.strip())
    return tuple((r["domanda"], r["regola"]) for r in righe)

@lru_cache(maxsize=1)
def racconti() -> tuple[tuple[str, str], ...]:
    """(frase, regola): come un cliente racconta il problema al telefono, senza le parole della legge."""
    righe = (r.split(":", 1) for f in sorted(RACCONTI.glob("*.txt")) for r in f.read_text(encoding="utf-8").splitlines()
             if r.strip() and not r.startswith("#"))
    return tuple((frase.strip(), regola.strip()) for regola, frasi in righe for frase in frasi.split("|") if frase.strip())

def esempi() -> list[tuple[str, str]]:
    """I testi dell'indice con la regola di ciascuno: nomi e modi di dire delle voci, domande comuni e racconti."""
    from . import argomenti
    from .fattispecie.materia_base import SCHEDE

    trovati = [(testo, s.regola) for s in SCHEDE
               for testo in (s.nome, f"Che cos'è {s.nome}?", *(s.situazioni or ())[:3])]
    return list(dict.fromkeys([*trovati, *domande_comuni(), *racconti(), *argomenti.racconti()]))

def nome_della_regola(regola: str) -> str:
    from . import _nome_regola

    return _nome_regola(regola)

def vicine(domanda: str) -> list[tuple[str, float]]:
    """Le voci di legge in testa con la loro percentuale; vuoto se il servizio non c'è o la frase non chiede la legge."""
    from . import decisione, generica

    presa = decisione.decidi(domanda)
    if presa is None or presa.fuori >= FUORI_DAL_DIRITTO or generica.senza_oggetto(domanda):
        return []
    return [(r, p) for r, p in ((presa.regola, presa.certezza), *presa.altre) if r not in decisione.FUORI]

def proposte(domanda: str, soglia: float | None = None) -> list[str]:
    """Al più tre regole da proporre per una domanda di diritto breve e in generale; vuoto se nessuna è abbastanza vicina."""
    from . import decisione, generica

    if len(domanda.split()) > PAROLE_MASSIME:
        return []
    trovate = vicine(domanda)
    if not trovate or trovate[0][1] < (decisione.VICINA if soglia is None else soglia):
        return []
    if generica.generica(domanda):  # non è successo ancora niente: la certezza della prima voce non vuol dire nulla
        return [r for r, _ in trovate][:MASSIMO]
    return [r for r, p in trovate if p >= QUOTA * trovate[0][1]][:MASSIMO]

def _caso_raccontato(domanda: str) -> bool:
    """Date, importi, assistiti: lo leggono gli strumenti specifici, che chiedono i fatti."""
    import re

    from .fattispecie.schede import segnali_del_testo
    from .fattispecie.voce import CASO

    testo = segnali_del_testo(domanda)
    return "strumento:" in domanda or "[importo]" in testo or bool(re.search(CASO, testo))

def _scelta(domanda: str, regola: str) -> dict[str, str] | None:
    """La voce con il suo nome e la domanda che la apre; None se il nome non porta proprio a quella voce."""
    from . import decisione
    from .significato import strumento_indicato

    if regola.startswith("ist_"):  # l'istituto che ha già uno strumento con la stessa risposta apre lo strumento
        regola = next((g for g in sorted(decisione.gemelli().get(regola, ())) if not g.startswith("ist_")), regola)
    nome = nome_della_regola(regola)
    for scritto in (nome, f"{nome} in generale"):
        completa = f"{domanda.strip()} (strumento: {scritto})"
        if strumento_indicato(completa) == regola:
            return {"regola": regola, "nome": scritto, "domanda": completa}
    return None

def _netta(domanda: str) -> tuple[str, float, list[str], bool] | None:
    """(voce, certezza, altre voci vicine, certezza alta) quando il modello è abbastanza certo, oppure quando la voce il cui
    termine è nel racconto è anche la prima per il modello."""
    from . import decisione, generica
    from .fattispecie.materia_base import voce_del_racconto

    if generica.generica(domanda):  # «ho un problema con un contratto»: non c'è ancora un fatto, Lex chiede
        return None
    presa, trovate = decisione.decidi(domanda), vicine(domanda)
    if presa is None or not trovate:  # il servizio dei significati può tacere una volta e rispondere quella dopo
        return None
    prima, certezza = trovate[0]
    if not presa.probabile and not (certezza >= decisione.VICINA and voce_del_racconto(domanda) == prima):
        return None
    return prima, certezza, [r for r, p in trovate[1:] if p >= A_DISPOSIZIONE][:MASSIMO - 1], presa.sicura

def pronta(domanda: str, oggi=None, *, anche_con_fatti: bool = False):
    """La risposta completa della voce riconosciuta, con il dubbio in testa se la certezza non è alta; None se è bassa.
    ``anche_con_fatti``: nessuno strumento ha riconosciuto il caso («l'INPS vuole indietro quattromila euro»), e una
    certezza alta vale più della scelta fra strumenti incerti."""
    if len(domanda.split()) > PAROLE_MASSIME:
        return None
    if (fatti := _caso_raccontato(domanda)) and not anche_con_fatti:
        return None
    netta = _netta(domanda)
    if fatti and netta and not netta[3]:
        return None
    esito = netta and _risposta_della_voce(domanda, netta[0], oggi)
    if not esito:
        return None
    _, certezza, altre, sicura = netta
    if sicura:
        esito.registro = {**esito.registro, "riconoscimento": _riconoscimento(certezza)}
        return esito
    return _dubbio_in_testa(domanda, esito, altre, certezza)

def con_il_dubbio(domanda: str, regola: str, altre: list[str], certezza: float, oggi=None):
    """La risposta della voce con in testa che cosa Lex ha capito e le altre letture a un clic; None se non è verificata."""
    esito = _risposta_della_voce(domanda, regola, oggi)
    return _dubbio_in_testa(domanda, esito, altre, certezza) if esito else None

def _riconoscimento(certezza: float) -> dict:
    return {"fonte": "modello di decisione", "certezza": round(certezza, 3)}

def _altra_lettura_vicina(domanda: str, regola: str, certezza: float) -> bool:
    """Un'altra voce, con una risposta diversa, è quasi altrettanto probabile di quella che Lex sta per dire."""
    from . import decisione

    presa = decisione.decidi(domanda)
    if presa is None:
        return certezza < CERTEZZA_AL_TELEFONO
    uguali = decisione.gemelli().get(regola, frozenset({regola}))
    quote = ((presa.regola, presa.certezza), *presa.altre)
    detta = max((p for r, p in quote if r in uguali), default=0.0)
    altra = max((p for r, p in quote if r not in uguali and r not in decisione.FUORI), default=0.0)
    return altra > 0 and altra >= ALTRA_LETTURA_AL_TELEFONO * detta

def _dubbio_in_testa(domanda: str, esito, altre: list[str], certezza: float):
    from . import AFFIDABILITA_STRUMENTO_PROPOSTO, in_chiamata
    from .chiarimenti import testo_ipotesi_vicina

    nome, alternative = nome_della_regola(esito.regola), [x for r in altre if (x := _scelta(domanda, r))]
    if alternative and in_chiamata.in_corso() and _altra_lettura_vicina(domanda, esito.regola, certezza):
        chiesta = chiede_fra(domanda, [esito.regola, *altre])
        chiesta.registro["riconoscimento"] = _riconoscimento(certezza)
        return chiesta
    esito.testo = testo_ipotesi_vicina(nome, [x["nome"] for x in alternative]) + "\n\n" + esito.testo
    esito.affidabilita = min(esito.affidabilita, AFFIDABILITA_STRUMENTO_PROPOSTO)
    esito.registro = {**esito.registro, "scelta": "proposta", "alternative": alternative,
                      "strumento_proposto": {"regola": esito.regola, "nome": nome}, "riconoscimento": _riconoscimento(certezza)}
    return esito

def _risposta_della_voce(domanda: str, regola: str, oggi=None):
    """La risposta già scritta della voce, solo se tutte le sue norme sono verificate."""
    from . import rispondi

    scelta = _scelta(domanda, regola)
    esito = rispondi(scelta["domanda"], oggi=oggi) if scelta else None
    if (esito is None or esito.regola != regola or not esito.norme_verificate or esito.affermazioni_tolte
            or esito.citazioni_non_verificate):
        return None
    return esito

def storia_vicina(domanda: str) -> bool:
    """Un fatto raccontato («ho regalato la casa a mio figlio e ora mi tratta male») che è un problema da avvocato."""
    from ..ambito_domande import racconto_di_un_fatto

    return racconto_di_un_fatto(domanda) and _da_avvocato(domanda)

def _da_avvocato(domanda: str) -> bool:
    """Per il modello è una questione di diritto e una voce le somiglia; nei casi dubbi lo dice il giudice, se c'è."""
    from . import decisione, giudice

    presa = decisione.decidi(domanda)
    if presa is None or max((p for r, p in ((presa.regola, presa.certezza), *presa.altre) if r not in decisione.FUORI),
                            default=0.0) < decisione.VICINA:
        return False
    if DUBBIO_FUORI[0] <= presa.fuori < DUBBIO_FUORI[1] and (esito := giudice.problema_da_avvocato(domanda)) is not None:
        return esito
    return presa.fuori < FUORI_DAL_DIRITTO

def certo_di_diritto(domanda: str) -> bool:
    """Il modello è certo che si parli di diritto: vale anche se la frase nomina un giorno, un cliente o una email («sono
    stato fermato dalla polizia, vogliono portarmi in carcere domani»), che da soli farebbero pensare allo studio.

    Un fatto raccontato chiede poca certezza sulla voce (Lex può sempre domandare quale), una domanda di più, una frase di
    tre o quattro parole quasi tutta. Su 652 frasi delle prove sullo studio passano solo quelle di legge (27/12/2026)."""
    from . import decisione
    from ..ambito_domande import della_conversazione, ordina_un_lavoro, puo_essere_raccontata, sulle_cose_dello_studio

    parole = len(domanda.split())
    if not 3 <= parole <= PAROLE_MASSIME or della_conversazione(domanda) or ordina_un_lavoro(domanda):
        return False
    racconto, dello_studio = puo_essere_raccontata(domanda), sulle_cose_dello_studio(domanda)
    if not racconto and dello_studio:
        return False
    if (presa := decisione.decidi(domanda)) is None or not presa.di_diritto:
        return False
    if racconto and presa.certezza >= CERTO_RACCONTO[0] and presa.fuori < CERTO_RACCONTO[1]:
        return True
    minimo, massimo_fuori = CERTO_DOMANDA if parole >= 5 else CERTO_CORTA
    return not dello_studio and presa.certezza >= minimo and presa.fuori < massimo_fuori

def questione_di_legge(domanda: str) -> bool:
    """La frase, senza parole previste, somiglia a una domanda di diritto conosciuta: va alla legge, non ai dati dello studio."""
    from ..ambito_domande import (chiede_il_proprio_compenso, puo_essere_una_questione, questione_di_procedura, racconto_di_un_fatto,
                                  storia_con_una_regola)

    if chiede_il_proprio_compenso(domanda):
        return False
    if storia_con_una_regola(domanda) or questione_di_procedura(domanda):
        return True
    return ((racconto_di_un_fatto(domanda) or puo_essere_una_questione(domanda)) and _da_avvocato(domanda)
            or certo_di_diritto(domanda))

def risposta(domanda: str, soglia: float | None = None, *, anche_con_fatti: bool = False):
    """La domanda «intende questo o quello?» con le voci più simili, pronta per la chat e per la voce; None se non ce ne sono.
    ``anche_con_fatti``: nessuno strumento ha riconosciuto il caso con i suoi importi e le sue date, meglio proporre."""
    if not anche_con_fatti and _caso_raccontato(domanda):
        return None
    return chiede_fra(domanda, proposte(domanda, soglia))

def chiede_fra(domanda: str, regole: list[str]):
    """«Intende questo o quello?» fra le voci indicate, ognuna con la domanda che la apre; None se nessuna si apre."""
    from . import RispostaHarness
    from .chiarimenti import testo_chiarimento_strumento

    scelte, nomi = [], []
    for regola in regole:
        scelta = _scelta(domanda, regola)
        if scelta and scelta["nome"] not in nomi:
            nomi.append(scelta["nome"])
            scelte.append(scelta["domanda"])
    if not scelte:
        return None
    return RispostaHarness(testo_chiarimento_strumento(scelte, nomi), "chiarimento", "chiarimento_strumento", 1.0,
                           registro={"rule": "chiarimento_strumento", "scelte": scelte, "nomi_scelte": nomi,
                                     "riconoscimento": {"fonte": "modello di decisione"}})
