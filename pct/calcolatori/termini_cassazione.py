"""Giudizio di cassazione: deposito del ricorso (art. 369 c.p.c.) e controricorso (art. 370 c.p.c.).

Base normativa (archivio Normattiva del software, testo aggiornato al 05/03/2026, consultato il 30/11/2026):
- art. 369, primo comma, c.p.c.: il ricorso è depositato, a pena d'improcedibilità, nel termine di venti giorni
  dall'ultima notificazione alle parti contro le quali è proposto;
- art. 370, primo comma, c.p.c. (testo del D.Lgs. 149/2022): la parte contro la quale il ricorso è diretto, se
  intende contraddire, deve farlo mediante controricorso da depositare entro quaranta giorni dalla notificazione del
  ricorso; in mancanza non può presentare memorie, ma soltanto partecipare alla discussione orale;
- art. 35, comma 5, D.Lgs. 149/2022 (come modificato dalla L. 197/2022): le nuove norme sul giudizio di cassazione si
  applicano ai giudizi introdotti con ricorso notificato dal 1° gennaio 2023. Per i ricorsi notificati prima vale il
  testo anteriore dell'art. 370, che il calcolatore non computa;
- art. 155 c.p.c. (proroga del festivo e del sabato: sono atti processuali fuori udienza) e art. 1 L. 742/1969
  (sospensione feriale), esclusa dall'art. 3 per le controversie degli artt. 429 e 459 c.p.c. e gli affari dell'art.
  92 R.D. 12/1941.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Mapping

from pct.calcolatori._base import clean_text, fmt_date_it, parse_date
from pct.calcolatori._computo_termini import fonte, proposta, riga, termine

URL_369 = "https://www.normattiva.it/uri-res/N2Ls?urn:nir:stato:regio.decreto:1940-10-28;1443~art369"
URL_370 = "https://www.normattiva.it/uri-res/N2Ls?urn:nir:stato:regio.decreto:1940-10-28;1443~art370"
URL_155 = "https://www.normattiva.it/uri-res/N2Ls?urn:nir:stato:regio.decreto:1940-10-28;1443~art155"
URL_742 = "https://www.normattiva.it/uri-res/N2Ls?urn:nir:stato:legge:1969-10-07;742~art3"
AGGIORNAMENTO_CPC = "05/03/2026"
DAL_NUOVO_RITO = date(2023, 1, 1)


def _sospensione(payload: Mapping[str, Any], campo: str) -> bool:
    scelta = clean_text(payload.get(campo)).lower() or "applica"
    if scelta not in {"applica", "esclusa"}:
        raise ValueError("Opzione di sospensione feriale non riconosciuta.")
    return scelta == "applica"


def _note_comuni(sospensione: bool) -> List[str]:
    if sospensione:
        return ["Applicata la sospensione feriale dal 1° al 31 agosto (art. 1 L. 742/1969)."]
    return ["Sospensione feriale esclusa: controversia di lavoro o previdenza o affare dell'art. 92 R.D. 12/1941 "
            "(art. 3 L. 742/1969)."]


def _fonti(*extra: Dict[str, str]) -> List[Dict[str, str]]:
    return [*extra, fonte("Art. 155 c.p.c.", URL_155, AGGIORNAMENTO_CPC), fonte("Art. 3 L. 742/1969", URL_742)]


def calcola_deposito(payload: Mapping[str, Any]) -> Dict[str, Any]:
    """Termine di venti giorni per depositare il ricorso per cassazione, dall'ultima notificazione (art. 369 c.p.c.)."""
    date_notifica = [d for d in (parse_date(payload.get(f"cass_dep_notifica_{n}")) for n in (1, 2, 3)) if d]
    if not date_notifica:
        raise ValueError(
            "Indica la data di almeno una notificazione del ricorso: il termine dell'art. 369 c.p.c. decorre "
            "dall'ultima notificazione alle parti contro le quali il ricorso è proposto."
        )
    ultima = max(date_notifica)
    sospensione = _sospensione(payload, "cass_dep_sospensione_feriale")
    norma = "art. 369, primo comma, c.p.c."
    esito = termine(ultima, 20, sospensione_feriale=sospensione, proroga_sabato=True, norma=norma,
                    nome="Deposito del ricorso per cassazione")
    note = [
        f"Notificazioni indicate: {', '.join(fmt_date_it(d) for d in sorted(date_notifica))}. Conta l'ultima, "
        f"del {fmt_date_it(ultima)}.",
        "Il deposito oltre il termine rende il ricorso improcedibile, rilevabile d'ufficio.",
        *_note_comuni(sospensione),
        esito["spiegazione"],
    ]
    return {
        "ultima_notificazione": fmt_date_it(ultima),
        "numero_notificazioni": len(date_notifica),
        "sospensione_feriale": sospensione,
        "scadenza_deposito": fmt_date_it(esito["data"]),
        "scadenza_senza_proroghe": fmt_date_it(esito["grezza"]),
        "termini": [riga("Deposito del ricorso per cassazione", ultima, "20 giorni", esito["data"], norma)],
        "passaggi": esito["passaggi"],
        "scadenze_proposte": [proposta("Cassazione: deposito del ricorso (art. 369 c.p.c.)", esito["data"], norma)],
        "notes": note,
        "warnings": [
            "Per ogni notificazione indica la data in cui si è perfezionata per il destinatario (consegna dell'atto, "
            "ricevuta di avvenuta consegna della PEC). Se è incerta, usa la data più anticipata: il calcolatore "
            "«Perfezionamento della notifica» aiuta a stabilirla.",
            "Con il ricorso vanno depositati, sempre a pena d'improcedibilità, i documenti dell'art. 369, secondo comma, "
            "c.p.c.",
            "Il calendario delle festività è quello nazionale: le festività patronali non sono considerate.",
        ],
        "sources": _fonti(fonte("Art. 369 c.p.c.", URL_369, AGGIORNAMENTO_CPC)),
    }


def calcola_controricorso(payload: Mapping[str, Any]) -> Dict[str, Any]:
    """Termine di quaranta giorni per depositare il controricorso, dalla notificazione del ricorso (art. 370 c.p.c.)."""
    notifica = parse_date(payload.get("cass_contr_notifica"))
    if notifica is None:
        raise ValueError("Indica la data in cui il ricorso per cassazione è stato notificato al tuo assistito.")
    if notifica < DAL_NUOVO_RITO:
        raise ValueError(
            "Ricorso notificato prima del 1° gennaio 2023: si applica il testo dell'art. 370 c.p.c. anteriore al "
            "D.Lgs. 149/2022 (art. 35, comma 5), con un controricorso da notificare e un termine diverso, che il "
            "calcolatore non computa. Verifica il testo previgente su Normattiva."
        )
    sospensione = _sospensione(payload, "cass_contr_sospensione_feriale")
    norma = "art. 370, primo comma, c.p.c."
    esito = termine(notifica, 40, sospensione_feriale=sospensione, proroga_sabato=True, norma=norma,
                    nome="Deposito del controricorso")
    return {
        "notificazione_del_ricorso": fmt_date_it(notifica),
        "sospensione_feriale": sospensione,
        "scadenza_controricorso": fmt_date_it(esito["data"]),
        "scadenza_senza_proroghe": fmt_date_it(esito["grezza"]),
        "termini": [riga("Deposito del controricorso", notifica, "40 giorni", esito["data"], norma)],
        "passaggi": esito["passaggi"],
        "scadenze_proposte": [proposta("Cassazione: deposito del controricorso (art. 370 c.p.c.)", esito["data"], norma)],
        "notes": [
            "Il controricorso si deposita, con gli atti, i documenti e la procura speciale se conferita con atto "
            "separato, entro quaranta giorni dalla notificazione del ricorso (testo del D.Lgs. 149/2022, per i ricorsi "
            "notificati dal 1° gennaio 2023).",
            "Senza controricorso la parte non può presentare memorie e può solo partecipare alla discussione orale.",
            *_note_comuni(sospensione),
            esito["spiegazione"],
        ],
        "warnings": [
            "La data di decorrenza è quella in cui la notificazione del ricorso si è perfezionata per il tuo assistito.",
            "L'eventuale ricorso incidentale segue l'art. 371 c.p.c.: non è calcolato qui.",
            "Il calendario delle festività è quello nazionale: le festività patronali non sono considerate.",
        ],
        "sources": _fonti(fonte("Art. 370 c.p.c.", URL_370, AGGIORNAMENTO_CPC)),
    }


__all__ = ["calcola_controricorso", "calcola_deposito"]
