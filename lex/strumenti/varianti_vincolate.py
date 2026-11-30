"""Varianti della scelta con il modello a decodifica vincolata (schema JSON generato da ``mappa.json``).

- **D** — il modello sceglie sempre, ma dentro lo schema: non può inventare strumenti, calcolatori, parametri o
  formati. La risposta passa comunque dal validatore (giorni inesistenti, «corrente» senza fascicolo aperto). Lista
  vuota o nulla di valido: «non ho riconosciuto lo strumento» con le categorie vicine. Server spento: le regole.
- **E** — ri-ordinamento: regole, indice per significato e usi dei calcolatori propongono al più 5 candidati; il
  modello sceglie solo fra quelli (schema limitato ai candidati) e compila i parametri, che passano dal validatore.
  Modello spento o nulla di valido: le regole.
"""
from __future__ import annotations

from .schema_vincolato import etichetta, schema
from .varianti import Config, Esito, _regole, interroga_modello, non_riconosciuto


def variante_d(domanda: str, fascicolo_aperto: bool, config: Config) -> Esito:
    esito = Esito()
    if config.modello.attivo or config.interroga:
        valide = interroga_modello(domanda, fascicolo_aperto, config, esito, schema=schema())
        if valide:
            esito.chiamate, esito.origine = valide, "modello"
            return esito
        if esito.modello_disponibile:
            return non_riconosciuto(domanda, esito)
    esito.chiamate = _regole(domanda, fascicolo_aperto)  # modello spento o non configurato: le regole
    esito.origine = "regole" if esito.chiamate else "nessuna"
    return esito if esito.chiamate else non_riconosciuto(domanda, esito)




# ------------------------------------------------------------------------------------------------ variante E
CANDIDATI = 5


def candidati(domanda: str, fascicolo_aperto: bool, config: Config, regole: list[dict]) -> list[str]:
    """I primi candidati: le scelte delle regole, poi i più votati dall'indice per significato, poi i calcolatori
    nominati dagli usi (punteggi delle regole). Al più ``CANDIDATI`` etichette, senza doppioni."""
    from .estrazione import normalizza
    from .scelta_calcoli import punteggi_usi

    uscita = [etichetta(c) for c in regole]
    if config.vicini is not None:
        try:
            uscita += [e for e, _ in config.vicini.voto(domanda, fascicolo_aperto)["classifica"] if e]
        except OSError:
            pass
    usi = punteggi_usi(normalizza(domanda))
    uscita += [f"calcolo:{c}" for c, _ in sorted(usi.items(), key=lambda kv: -kv[1])]
    visti: list[str] = []
    for e in uscita:
        if e and e not in visti:
            visti.append(e)
    return visti[:CANDIDATI]


def variante_e(domanda: str, fascicolo_aperto: bool, config: Config) -> Esito:
    esito = Esito()
    regole = _regole(domanda, fascicolo_aperto)
    ammessi = candidati(domanda, fascicolo_aperto, config, regole)
    esito.dettagli["candidati"] = ammessi
    if ammessi and (config.modello.attivo or config.interroga):
        valide = interroga_modello(domanda, fascicolo_aperto, config, esito, schema=schema(ammessi, almeno=1))
        valide = [c for c in valide if etichetta(c) in ammessi]  # anche se il server ignorasse lo schema
        if valide:
            esito.chiamate, esito.origine = valide, "modello"
            return esito
    esito.chiamate = regole  # modello spento o nulla di valido: le regole
    esito.origine = "regole" if regole else "nessuna"
    return esito if regole else non_riconosciuto(domanda, esito)


__all__ = ["CANDIDATI", "candidati", "variante_d", "variante_e"]
