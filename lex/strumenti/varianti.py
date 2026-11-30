"""Le varianti della scelta dello strumento, dietro un'unica interfaccia: ``scegli(domanda, variante=…)``.

- **R** — solo regole (``lex.strumenti.scelta.scegli``), deterministica.
- **C** — ibrida: le regole decidono sempre quando scelgono; il modello si interroga solo se le regole tacciono, la
  sua risposta passa dal validatore e si usa solo se valida; altrimenti Lex dice che non ha riconosciuto lo strumento e
  propone le categorie più vicine. Il modello non può mai sostituire un calcolatore scelto dalle regole (non viene
  nemmeno interrogato). Server spento o lento oltre 4 s: restano le regole.
- **D** — modello con decodifica vincolata dallo schema generato dalla mappa (``varianti_vincolate``).
- **E** — ri-ordinamento: il modello vincolato sceglie solo fra 5 candidati di regole e vicini (``varianti_vincolate``).
- **F** — vicini più prossimi per significato sugli esempi d'addestramento, parametri dal codice (``vicini``).
- **G** — voto di R, E e F: se concordano si usa il risultato (con i parametri delle regole quando le regole
  concordano); se discordano su un calcolatore o su uno strumento che cambia un termine (scadenze, udienze,
  notificazioni, deposito) Lex non sceglie e chiede all'avvocato fra le 2-3 proposte; sugli altri decide la
  maggioranza, a parità le regole.

**Modalità predefinita di Lex: C** (``scegli(domanda)`` senza ``variante``; ``LEX_STRUMENTI_VARIANTE`` la cambia). Se il
server del modello non risponde restano le sole regole; dopo un'attesa breve (10 s, che raddoppia se le mancate
risposte si ripetono, fino a 60 s) si riprova (``lex.strumenti.modello``). In ogni modalità il fascicolo nominato si cerca fra quelli dello studio
(``lex.strumenti.fascicoli``): uno → si usa; più di uno, nessuno o non detto senza un fascicolo aperto → Lex chiede e
non esegue («corrente» vale solo per il fascicolo aperto).

Ogni variante restituisce un ``Esito``: le chiamate da eseguire (già valide sulla mappa), da dove vengono, le
chiamate del modello scartate con il motivo, ed eventualmente le scelte da proporre all'avvocato.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from . import modello as mod
from .validatore import Esito as EsitoValidazione
from .mappa import mappa
from .scelta import _STUDIO_NON_CALCOLO, calcolo_senza_calcolatore
from .scelta_calcoli import candidati_incerti
from .validatore import valida_tutte

NON_RICONOSCIUTO = "Non ho riconosciuto quale strumento serve per questa domanda: scegli una di queste categorie."


@dataclass
class Esito:
    chiamate: list[dict[str, Any]] = field(default_factory=list)
    origine: str = "nessuna"  # regole | modello | vicini | voto | nessuna
    scartate: list[dict[str, Any]] = field(default_factory=list)  # chiamate del modello non valide, con i motivi
    correzioni: list[str] = field(default_factory=list)  # forme certe corrette (es. data ISO → gg/mm/aaaa)
    scelte: list[dict[str, Any]] = field(default_factory=list)  # da proporre all'avvocato (categorie o strumenti)
    messaggio: str = ""
    modello_interrogato: bool = False
    modello_disponibile: bool | None = None
    dettagli: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {k: v for k, v in self.__dict__.items()}


@dataclass
class Config:
    modello: mod.ConfigModello = field(default_factory=mod.ConfigModello.da_ambiente)
    # Per le prove: una funzione al posto del server (domanda, fascicolo_aperto, schema, nota) -> lista di chiamate.
    interroga: Callable[..., Any] | None = None
    vicini: Any = None  # indice dei vicini (lex.strumenti.vicini.Indice) per le varianti E, F, G
    # Ricerca del fascicolo nominato: nome -> lex.strumenti.fascicoli.Risoluzione (None = fascicoli non leggibili da
    # qui). Predefinita: i fascicoli dello studio corrente.
    cerca_fascicolo: Callable[[str], Any] | None = None


def _regole(domanda: str, fascicolo_aperto: bool) -> list[dict[str, Any]]:
    from .scelta import scegli as regole

    return [c.to_dict() for c in regole(domanda, fascicolo_aperto=fascicolo_aperto)]


def interroga_modello(domanda: str, fascicolo_aperto: bool, config: Config, esito: Esito, *, schema: dict[str, Any] | None = None,
                      nota: str = "") -> list[dict[str, Any]]:
    """Le chiamate valide del modello; registra nell'esito le scartate e se il server ha risposto."""
    esito.modello_interrogato = True
    try:
        if config.interroga is not None:
            proposte = config.interroga(domanda, fascicolo_aperto, schema=schema, nota=nota)
        else:
            proposte = mod.chiedi(domanda, fascicolo_aperto, config.modello, schema=schema, nota=nota)
    except mod.ModelloNonDisponibile as exc:
        esito.modello_disponibile = False
        esito.dettagli["modello_errore"] = str(exc)
        return []
    esito.modello_disponibile = True
    valide, esiti = valida_tutte(proposte if proposte is not None else [], fascicolo_aperto=fascicolo_aperto)
    esito.scartate += [e.to_dict() for e in esiti if not e.valida]
    esito.correzioni += [c for e in esiti if e.valida for c in e.correzioni]
    esito.dettagli["proposte_modello"] = proposte
    return valide


FUORI_AMBITO = "Il calcolo richiesto non è fra gli strumenti di Lex: nessun calcolatore lo risolve."


def non_riconosciuto(domanda: str, esito: Esito) -> Esito:
    """Nessuno strumento scelto. I calcoli passano solo dai calcolatori del software: senza un calcolatore coerente una
    domanda che non è un calcolo va alla risposta ordinaria (ricerca unica e strumenti legali); un calcolo legale che il
    software non ha si dichiara e si registra fra i calcolatori mancanti; un calcolo non giuridico è fuori ambito."""
    from .calcolatori_mancanti import (CALCOLO_MANCANTE, FUORI_AMBITO, RISPOSTA_ORDINARIA, registra,
                                       spiegazione_senza_termine, tipo_senza_calcolatore)

    esito.chiamate, esito.origine, esito.scelte = [], "nessuna", []
    tipo = tipo_senza_calcolatore(domanda)
    esito.dettagli["senza_calcolatore"] = tipo
    if tipo == "ordinaria":
        esito.messaggio = RISPOSTA_ORDINARIA
        esito.dettagli["percorso"] = "risposta_ordinaria"
    elif tipo == "senza_termine":
        esito.messaggio = spiegazione_senza_termine(domanda)
        esito.dettagli["percorso"] = "spiegazione_senza_termine"
    elif tipo == "mancante":
        esito.messaggio = CALCOLO_MANCANTE
        esito.dettagli["calcolatore_mancante"] = registra(domanda)
    else:
        esito.messaggio = FUORI_AMBITO
        esito.dettagli["fuori_ambito"] = True
    return esito


def variante_r(domanda: str, fascicolo_aperto: bool, config: Config) -> Esito:
    chiamate = _regole(domanda, fascicolo_aperto)
    return Esito(chiamate=chiamate, origine="regole" if chiamate else "nessuna")


def _scelta_di_calcolo(ident: str) -> dict[str, Any]:
    titoli = mappa()["calcolatori"]
    return {"etichetta": f"calcolo:{ident}", "titolo": titoli[ident]["titolo"] if ident in titoli else ident,
            "chiamata": {"nome": "calcolo", "parametri": {"strumento": ident}}}


def variante_c(domanda: str, fascicolo_aperto: bool, config: Config) -> Esito:
    """Decidono le regole. Il modello non decide mai un calcolatore da solo: al massimo ordina i calcolatori proposti
    all'avvocato, e una sua proposta di calcolo diventa una scelta da confermare, non una chiamata."""
    esito = Esito()
    regole = _regole(domanda, fascicolo_aperto)
    if regole:  # le regole decidono sempre: il modello non si interroga e non può sostituire un calcolatore
        esito.chiamate, esito.origine = regole, "regole"
        if any(c.get("deroga") for c in regole):
            esito.dettagli["deroga_senza_gemelli"] = True
        return esito
    modello_attivo = bool(config.modello.attivo or config.interroga)
    # Domanda di calcolo con più calcolatori candidati: calcolo sbagliato è peggio di calcolo mancato, la regola non
    # sceglie; l'avvocato sceglie fra i candidati, che il modello può solo mettere in ordine.
    incerti = candidati_incerti(domanda)
    if incerti:
        if modello_attivo:
            proposti = [c.get("parametri", {}).get("strumento") for c in interroga_modello(domanda, fascicolo_aperto, config, esito)
                        if c.get("nome") == "calcolo"]
            incerti = sorted(incerti, key=lambda i: proposti.index(i) if i in proposti else len(proposti) + incerti.index(i))
        esito.origine, esito.messaggio = "nessuna", DOMANDA_DI_SCELTA
        esito.scelte = [_scelta_di_calcolo(i) for i in incerti]
        return esito
    if not modello_attivo:
        return non_riconosciuto(domanda, esito)
    valide = interroga_modello(domanda, fascicolo_aperto, config, esito)
    # Una domanda di calcolo che le regole non risolvono non va a uno strumento dello studio o di consultazione (scheda
    # cliente, conto, notifiche, PEC, giurisprudenza, giustizia amministrativa, aggiornamenti) nemmeno se lo propone il
    # modello: si chiede all'avvocato fra le categorie.
    if valide and calcolo_senza_calcolatore(domanda) and str(valide[0].get("nome", "")).startswith(_STUDIO_NON_CALCOLO):
        esito.scartate.append({"originale": valide[0], "chiamata": None, "correzioni": [],
                               "errori": ["domanda di calcolo: strumento dello studio o di consultazione scartato"]})
        valide = [c for c in valide if c.get("nome") == "calcolo"]
    # Un calcolatore proposto dal modello non si esegue: si propone all'avvocato insieme alle categorie.
    calcoli = [c for c in valide if c.get("nome") == "calcolo"]
    if calcoli:
        for c in calcoli:
            esito.scartate.append({"originale": c, "chiamata": None, "correzioni": [],
                                   "errori": ["calcolatore proposto dal modello: si chiede conferma all'avvocato"]})
        valide = [c for c in valide if c.get("nome") != "calcolo"]
        if not valide:
            esito = non_riconosciuto(domanda, esito)
            esito.messaggio = DOMANDA_DI_SCELTA
            strumenti = list(dict.fromkeys(c.get("parametri", {}).get("strumento") for c in calcoli))
            esito.scelte = [_scelta_di_calcolo(i) for i in strumenti if i][:3] + esito.scelte
            return esito
    if valide:
        esito.chiamate, esito.origine = valide, "modello"
        return esito
    return non_riconosciuto(domanda, esito)


VARIANTI: dict[str, Callable[[str, bool, Config], Esito]] = {"R": variante_r, "C": variante_c}  # D, E, F, G sotto


# Strumenti che fanno nascere, spostare o leggere un termine: un disaccordo su questi non si risolve a maggioranza.
DELICATI = {"scadenziario", "agenda_udienze", "notifiche_ricevute", "deposito_telematico"}
DOMANDA_DI_SCELTA = "Per questa domanda potrebbero servire strumenti diversi: quale intendi?"


def _delicata(etichetta: str) -> bool:
    return etichetta.startswith("calcolo:") or etichetta in DELICATI


def variante_g(domanda: str, fascicolo_aperto: bool, config: Config) -> Esito:
    from .schema_vincolato import etichetta

    _registra_varianti()
    voti = {nome: VARIANTI[nome](domanda, fascicolo_aperto, config) for nome in ("R", "E", "F")}
    esito = Esito(origine="voto", modello_interrogato=voti["E"].modello_interrogato,
                  modello_disponibile=voti["E"].modello_disponibile, scartate=voti["E"].scartate,
                  correzioni=voti["E"].correzioni)
    primi = {nome: etichetta(e.chiamate[0]) for nome, e in voti.items() if e.chiamate}
    esito.dettagli["voti"] = primi
    if not primi:
        return non_riconosciuto(domanda, esito)
    diverse = list(dict.fromkeys(primi.values()))
    if len(diverse) == 1:
        da = next(n for n in ("R", "E", "F") if n in primi)
        esito.chiamate = voti[da].chiamate
        return esito
    if any(_delicata(e) for e in diverse):
        esito.messaggio = DOMANDA_DI_SCELTA
        for e in diverse[:3]:
            da = [n for n, x in primi.items() if x == e]
            esito.scelte.append({"etichetta": e, "chiamata": voti[da[0]].chiamate[0], "proposta_da": da})
        return esito
    conteggio = {e: sum(1 for x in primi.values() if x == e) for e in diverse}
    maggioranza = [e for e, n in conteggio.items() if n >= 2]
    vincitrice = maggioranza[0] if maggioranza else next(primi[n] for n in ("R", "E", "F") if n in primi)
    da = next(n for n in ("R", "E", "F") if primi.get(n) == vincitrice)
    esito.chiamate = voti[da].chiamate
    return esito


def _registra_varianti() -> None:
    """Le varianti negli altri moduli (importati qui per non avere import circolari)."""
    if "D" not in VARIANTI:
        from .varianti_vincolate import variante_d

        VARIANTI["D"] = variante_d
    if "E" not in VARIANTI:
        from .varianti_vincolate import variante_e

        VARIANTI["E"] = variante_e
    if "F" not in VARIANTI:
        from .vicini import variante_f

        VARIANTI["F"] = variante_f
    VARIANTI.setdefault("G", variante_g)


PREDEFINITA = "C"


def variante_predefinita() -> str:
    """La modalità con cui Lex sceglie lo strumento: C (ibrida) se non è detto altro (``LEX_STRUMENTI_VARIANTE``)."""
    import os

    scelta = os.environ.get("LEX_STRUMENTI_VARIANTE", PREDEFINITA).strip().upper()
    _registra_varianti()
    return scelta if scelta in VARIANTI else PREDEFINITA


def _fascicoli_nominati(esito: Esito, fascicolo_aperto: bool, config: Config) -> Esito:
    """Il fascicolo di ogni chiamata: «corrente» solo se è aperto; il nome detto si cerca fra i fascicoli dello studio
    (uno → ``fascicolo_id``; più di uno o nessuno → Lex chiede e non esegue); il fascicolo non detto si chiede."""
    from . import fascicoli as fasc

    da_eseguire: list[dict[str, Any]] = []
    for chiamata in esito.chiamate:
        parametri = chiamata.get("parametri") or {}
        nome = str(parametri.get("fascicolo") or "").strip()
        if "fascicolo" in (chiamata.get("da_chiedere") or []) or (nome.lower() == "corrente" and not fascicolo_aperto):
            esito.messaggio = esito.messaggio or fasc.QUALE_FASCICOLO
            esito.dettagli.setdefault("in_attesa_del_fascicolo", []).append(chiamata)
            continue
        if not nome or nome.lower() == "corrente":
            da_eseguire.append(chiamata)
            continue
        gia = esito.dettagli.get("fascicoli", {}).get(nome)
        if gia is None:
            cerca = config.cerca_fascicolo or fasc.cerca_nello_studio
            try:
                trovato = cerca(nome)
            except Exception as exc:  # la ricerca non deve fermare Lex: il nome resta da risolvere a chi esegue
                esito.dettagli["fascicoli_errore"] = f"{type(exc).__name__}: {exc}"
                trovato = None
            if trovato is None:
                da_eseguire.append(chiamata)
                continue
            gia = trovato.to_dict()
            esito.dettagli.setdefault("fascicoli", {})[nome] = gia
            if trovato.stato != "uno":
                esito.messaggio = esito.messaggio or trovato.messaggio
                if trovato.stato == "piu" and not esito.scelte:
                    esito.scelte = [{"etichetta": c["etichetta"], "fascicolo_id": c["fascicolo_id"]} for c in trovato.candidati]
        if gia["stato"] == "uno":
            chiamata = {**chiamata, "parametri": {**parametri, "fascicolo_id": gia["fascicolo_id"]}}
            da_eseguire.append(chiamata)
        else:
            esito.dettagli.setdefault("in_attesa_del_fascicolo", []).append(chiamata)
    if esito.dettagli.get("in_attesa_del_fascicolo"):
        # Niente si esegue finché il fascicolo non è certo: anche le altre chiamate della stessa domanda (il calcolo sui
        # dati del fascicolo) dipendono da quello.
        esito.dettagli["in_attesa_del_fascicolo"] = esito.chiamate
        esito.chiamate = []
    else:
        esito.chiamate = da_eseguire
    return esito


def scegli(domanda: str, *, variante: str | None = None, fascicolo_aperto: bool = False, config: Config | None = None) -> Esito:
    """La scelta dello strumento. Senza ``variante`` vale la modalità predefinita di Lex (C, ibrida): se quella non
    riesce per qualunque motivo (server del modello che non risponde, indice mancante, errore) restano le sole regole."""
    _registra_varianti()
    config = config or Config()
    if variante is None:
        nome = variante_predefinita()
        try:
            esito = VARIANTI[nome](domanda, fascicolo_aperto, config)
        except Exception as exc:
            esito = VARIANTI["R"](domanda, fascicolo_aperto, config)
            esito.dettagli["ritorno_alle_regole"] = f"{type(exc).__name__}: {exc}"
        esito.dettagli["variante"] = nome
        if esito.modello_interrogato and esito.modello_disponibile is False:
            esito.dettagli.setdefault("ritorno_alle_regole", esito.dettagli.get("modello_errore", "il modello non risponde"))
    else:
        try:
            funzione = VARIANTI[variante.upper()]
        except KeyError:
            raise ValueError(f"variante «{variante}» sconosciuta: {', '.join(sorted(VARIANTI))}") from None
        esito = funzione(domanda, fascicolo_aperto, config)
    return _fascicoli_nominati(esito, fascicolo_aperto, config)


__all__ = ["NON_RICONOSCIUTO", "PREDEFINITA", "VARIANTI", "Config", "Esito", "EsitoValidazione", "interroga_modello", "non_riconosciuto", "scegli", "variante_predefinita"]
