"""Revoca delle dimissioni e della risoluzione consensuale telematiche (art. 26 D.Lgs. 151/2015).

Base normativa (archivio Normattiva del software, aggiornamento del 19/06/2025, consultato il 30/11/2026):
- art. 26, comma 1, D.Lgs. 14 settembre 2015, n. 151: dimissioni e risoluzione consensuale si fanno, a pena di
  inefficacia, solo con modalità telematiche sui moduli del Ministero del lavoro;
- comma 2: entro sette giorni dalla data di trasmissione del modulo il lavoratore può revocarle con le medesime
  modalità;
- comma 7: i commi 1-4 non si applicano al lavoro domestico e alle dimissioni o risoluzioni intervenute nelle sedi
  dell'art. 2113, quarto comma, c.c. o davanti alle commissioni di certificazione (art. 76 D.Lgs. 276/2003);
- comma 8-bis: la disciplina non si applica ai rapporti alle dipendenze delle amministrazioni pubbliche;
- comma 1, in apertura: restano fuori le ipotesi dell'art. 55, comma 4, D.Lgs. 151/2001 (convalida delle dimissioni
  della lavoratrice o del lavoratore genitore);
- comma 7-bis: con l'assenza ingiustificata oltre il termine del contratto collettivo (o oltre quindici giorni) e la
  comunicazione all'Ispettorato il rapporto si intende risolto per volontà del lavoratore senza questa disciplina.

Computo: sette giorni di calendario dalla trasmissione, escluso il giorno della trasmissione (art. 2963, secondo
comma, c.c., richiamato dall'art. 1187 c.c.). La revoca è telematica e si può trasmettere in qualunque giorno: la
data da rispettare è quella senza proroga; la proroga del festivo è mostrata a parte.
"""
from __future__ import annotations

from typing import Any, Dict, Mapping

from pct.calcolatori._base import clean_text, fmt_date_it, parse_date
from pct.calcolatori._computo_termini import fonte, nota_proroga, proposta, riga, termine_sostanziale

URL_26 = "https://www.normattiva.it/uri-res/N2Ls?urn:nir:stato:decreto.legislativo:2015-09-14;151~art26"
NORMA = "art. 26, comma 2, D.Lgs. 151/2015"

_ATTI = {"dimissioni": "Dimissioni", "risoluzione_consensuale": "Risoluzione consensuale"}
_ESCLUSIONI = {
    "nessuna": "",
    "lavoro_domestico": "Lavoro domestico: la procedura telematica e la revoca dell'art. 26 non si applicano (comma 7).",
    "sede_protetta": "Atto concluso in sede protetta (art. 2113, quarto comma, c.c.) o davanti a una commissione di "
                     "certificazione: la procedura telematica e la revoca non si applicano (comma 7).",
    "pubblica_amministrazione": "Rapporto con una pubblica amministrazione (art. 1, comma 2, D.Lgs. 165/2001): la "
                                "disciplina dell'art. 26 non si applica (comma 8-bis).",
    "genitore_convalida": "Lavoratrice in gravidanza o genitore nei primi tre anni del figlio: le dimissioni si "
                          "convalidano davanti all'Ispettorato (art. 55, comma 4, D.Lgs. 151/2001), non con la revoca "
                          "telematica.",
    "assenza_ingiustificata": "Rapporto risolto per assenza ingiustificata comunicata all'Ispettorato (comma 7-bis): "
                              "non c'è un modulo da revocare; il lavoratore può dimostrare l'impossibilità di comunicare "
                              "i motivi dell'assenza.",
}


def calcola(payload: Mapping[str, Any]) -> Dict[str, Any]:
    atto = clean_text(payload.get("dim_atto")).lower() or "dimissioni"
    if atto not in _ATTI:
        raise ValueError("Tipo di atto non riconosciuto.")
    esclusione = clean_text(payload.get("dim_esclusione")).lower() or "nessuna"
    if esclusione not in _ESCLUSIONI:
        raise ValueError("Caso particolare non riconosciuto.")
    fonti = [fonte("Art. 26 D.Lgs. 151/2015", URL_26, "19/06/2025")]
    if esclusione != "nessuna":
        return {
            "atto": _ATTI[atto],
            "revoca_telematica_applicabile": False,
            "notes": [_ESCLUSIONI[esclusione]],
            "warnings": ["Nessun termine di sette giorni da calcolare in questo caso."],
            "sources": fonti,
        }
    trasmissione = parse_date(payload.get("dim_data_trasmissione"))
    if trasmissione is None:
        raise ValueError("Indica la data di trasmissione del modulo telematico: da lì decorrono i sette giorni.")
    esito = termine_sostanziale(trasmissione, 7, norma=NORMA, nome="Revoca delle dimissioni")
    return {
        "atto": _ATTI[atto],
        "revoca_telematica_applicabile": True,
        "data_trasmissione_modulo": fmt_date_it(trasmissione),
        "revoca_entro": fmt_date_it(esito["prudenziale"]),
        "termini": [riga(f"Revoca: {_ATTI[atto].lower()}", trasmissione, "7 giorni", esito["prudenziale"], NORMA)],
        "passaggi": esito["passaggi"],
        "scadenze_proposte": [proposta(f"Revoca telematica: {_ATTI[atto].lower()}", esito["prudenziale"], NORMA)],
        "notes": [
            "Sette giorni di calendario dalla trasmissione del modulo, escluso il giorno della trasmissione.",
            "La revoca si fa con le stesse modalità telematiche del modulo, anche tramite patronati, sindacati, "
            "consulenti del lavoro o le altre sedi del comma 4.",
            *nota_proroga(esito["prudenziale"], esito["con_proroga"]),
        ],
        "warnings": [
            "La data di trasmissione è quella che il sistema del Ministero attribuisce al modulo: verificala sulla "
            "ricevuta.",
        ],
        "sources": fonti,
    }


__all__ = ["calcola"]
