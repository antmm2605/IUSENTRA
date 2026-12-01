"""Impugnazione del licenziamento: i termini di decadenza dell'art. 6 L. 604/1966.

Base normativa (testo vigente dal 24/07/2025, www.normattiva.it consultato il 30/11/2026):
- art. 6, primo comma, L. 15 luglio 1966, n. 604: impugnazione a pena di decadenza entro sessanta giorni dalla
  ricezione della comunicazione scritta del licenziamento, ovvero dalla comunicazione scritta dei motivi, ove non
  contestuale, con qualsiasi atto scritto anche extragiudiziale;
- art. 6, secondo comma: l'impugnazione è inefficace se non è seguita, entro il successivo termine di centottanta
  giorni, dal deposito del ricorso nella cancelleria del giudice del lavoro o dalla comunicazione alla controparte
  della richiesta di tentativo di conciliazione o arbitrato; se la conciliazione o l'arbitrato sono rifiutati o non si
  raggiunge l'accordo, il ricorso va depositato entro sessanta giorni dal rifiuto o dal mancato accordo;
- Corte cost. n. 212/2020: anche il deposito del ricorso cautelare ante causam (artt. 669-bis, 669-ter e 700 c.p.c.)
  impedisce la decadenza del secondo comma;
- Corte cost. n. 111/2025 (G.U. 23/07/2025): se il lavoratore è incapace di intendere o di volere alla ricezione della
  comunicazione o durante i sessanta giorni, non opera l'onere della previa impugnazione e il licenziamento si impugna
  con il deposito del ricorso, anche cautelare, o con la richiesta di conciliazione o arbitrato entro il termine
  complessivo di duecentoquaranta giorni dalla ricezione della comunicazione;
- art. 32, commi 2 e 3, L. 183/2010: l'art. 6 si applica a tutti i casi di invalidità del licenziamento e alle altre
  ipotesi elencate dal comma 3.

Computo: termini di decadenza di diritto sostanziale. La sospensione feriale non si applica (art. 1 L. 742/1969
riguarda i termini processuali; comunque l'art. 3 la esclude per le controversie dell'art. 429 c.p.c.) e non si
applica la proroga del sabato (art. 155, quinto comma, c.p.c., propria degli atti processuali). La proroga del
festivo (art. 2963, terzo comma, c.c.) è mostrata a parte; la data da rispettare è quella senza proroga.
Il secondo termine si calcola, per prudenza, dalla data di spedizione dell'impugnazione: è la data più anticipata.
"""
from __future__ import annotations

from typing import Any, Dict, List, Mapping

from pct.calcolatori._base import clean_text, fmt_date_it, parse_date, safe_bool
from pct.calcolatori._computo_termini import fonte, nota_proroga, proposta, riga, termine_sostanziale

NORMA_604 = "art. 6 L. 604/1966"
URL_604 = "https://www.normattiva.it/uri-res/N2Ls?urn:nir:stato:legge:1966-07-15;604~art6"
URL_183 = "https://www.normattiva.it/uri-res/N2Ls?urn:nir:stato:legge:2010-11-04;183~art32"
URL_742 = "https://www.normattiva.it/uri-res/N2Ls?urn:nir:stato:legge:1969-10-07;742~art3"


def calcola(payload: Mapping[str, Any]) -> Dict[str, Any]:
    ricezione = parse_date(payload.get("lic_imp_data_comunicazione"))
    if ricezione is None:
        raise ValueError(
            "Indica la data in cui il lavoratore ha ricevuto la comunicazione scritta del licenziamento: da lì "
            "decorrono i sessanta giorni dell'art. 6 L. 604/1966."
        )
    motivi = parse_date(payload.get("lic_imp_data_motivi"))
    if motivi is not None and motivi < ricezione:
        raise ValueError("La comunicazione dei motivi non può precedere quella del licenziamento.")
    impugnazione = parse_date(payload.get("lic_imp_data_impugnazione"))
    rifiuto = parse_date(payload.get("lic_imp_data_rifiuto"))
    incapacita = safe_bool(payload.get("lic_imp_incapacita"))
    riferimento = clean_text(payload.get("lic_imp_riferimento"))

    righe: List[Dict[str, str]] = []
    proposte: List[Dict[str, str]] = []
    note: List[str] = []
    avvisi: List[str] = []
    risultato: Dict[str, Any] = {"riferimento": riferimento} if riferimento else {}

    if incapacita:
        unico = termine_sostanziale(ricezione, 240, norma=NORMA_604, nome="Termine complessivo di 240 giorni")
        norma = f"{NORMA_604}; Corte cost. n. 111/2025"
        righe.append(riga("Deposito del ricorso (anche cautelare) o richiesta di conciliazione o arbitrato",
                          ricezione, "240 giorni", unico["prudenziale"], norma))
        proposte.append(proposta("Licenziamento: ricorso o richiesta di conciliazione (lavoratore incapace)",
                                 unico["prudenziale"], norma))
        note.append(
            "Lavoratore incapace di intendere o di volere alla ricezione della comunicazione o durante i sessanta "
            "giorni: non serve la previa impugnazione stragiudiziale e vale il termine complessivo di 240 giorni dalla "
            "ricezione (Corte cost. n. 111/2025)."
        )
        note.extend(nota_proroga(unico["prudenziale"], unico["con_proroga"]))
        avvisi.append("Lo stato di incapacità va provato: se è contestabile, conviene impugnare comunque entro i sessanta giorni.")
        risultato.update({
            "regime": "Lavoratore incapace (Corte cost. n. 111/2025)",
            "data_ricezione_comunicazione": fmt_date_it(ricezione),
            "scadenza_da_rispettare": fmt_date_it(unico["prudenziale"]),
        })
        passaggi = unico["passaggi"]
    else:
        decorrenza = motivi if motivi is not None and motivi > ricezione else ricezione
        primo = termine_sostanziale(decorrenza, 60, norma=NORMA_604, nome="Impugnazione del licenziamento")
        righe.append(riga("Impugnazione stragiudiziale del licenziamento", decorrenza, "60 giorni",
                          primo["prudenziale"], f"{NORMA_604}, primo comma"))
        risultato.update({
            "regime": "Ordinario (art. 6 L. 604/1966)",
            "decorrenza": fmt_date_it(decorrenza),
            "termine_impugnazione": fmt_date_it(primo["prudenziale"]),
        })
        note.append(
            "Il termine di sessanta giorni decorre dalla ricezione della comunicazione scritta"
            + (" dei motivi, comunicati dopo il licenziamento." if decorrenza != ricezione else " del licenziamento.")
            + " Basta qualsiasi atto scritto, anche stragiudiziale e anche tramite il sindacato."
        )
        note.extend(nota_proroga(primo["prudenziale"], primo["con_proroga"]))
        passaggi = primo["passaggi"]
        scadenza_attuale = primo["prudenziale"]
        titolo_attuale = "Licenziamento: impugnazione stragiudiziale (60 giorni)"
        norma_attuale = f"{NORMA_604}, primo comma"

        if impugnazione is None:
            note.append(
                "Dalla spedizione dell’impugnazione decorrono i successivi centottanta giorni per il deposito "
                "del ricorso o la richiesta di conciliazione o arbitrato (art. 6, secondo comma, L. 604/1966)."
            )
        if impugnazione is not None:
            if impugnazione < decorrenza:
                raise ValueError("L'impugnazione non può precedere la comunicazione del licenziamento.")
            if impugnazione > primo["con_proroga"]:
                avvisi.append(
                    f"L'impugnazione del {fmt_date_it(impugnazione)} è successiva alla scadenza del "
                    f"{fmt_date_it(primo['prudenziale'])}: il licenziamento risulta non impugnato in tempo."
                )
            secondo = termine_sostanziale(impugnazione, 180, norma=NORMA_604, nome="Ricorso o richiesta di conciliazione")
            righe.append(riga("Deposito del ricorso (anche cautelare) o richiesta di conciliazione o arbitrato",
                              impugnazione, "180 giorni", secondo["prudenziale"], f"{NORMA_604}, secondo comma; Corte cost. n. 212/2020"))
            risultato["termine_ricorso_o_conciliazione"] = fmt_date_it(secondo["prudenziale"])
            note.append(
                "I centottanta giorni sono calcolati dalla data di spedizione dell'impugnazione, la più anticipata: "
                "un deposito entro quella data non è tardivo sotto nessuna lettura. Basta anche il ricorso cautelare "
                "ante causam (Corte cost. n. 212/2020)."
            )
            note.extend(nota_proroga(secondo["prudenziale"], secondo["con_proroga"]))
            scadenza_attuale = secondo["prudenziale"]
            passaggi = secondo["passaggi"]
            titolo_attuale = "Licenziamento: deposito del ricorso o richiesta di conciliazione (180 giorni)"
            norma_attuale = f"{NORMA_604}, secondo comma"

        if rifiuto is not None:
            terzo = termine_sostanziale(rifiuto, 60, norma=NORMA_604, nome="Ricorso dopo il rifiuto della conciliazione")
            righe.append(riga("Deposito del ricorso dopo il rifiuto o il mancato accordo sulla conciliazione",
                              rifiuto, "60 giorni", terzo["prudenziale"], f"{NORMA_604}, secondo comma"))
            risultato["termine_ricorso_dopo_rifiuto"] = fmt_date_it(terzo["prudenziale"])
            note.extend(nota_proroga(terzo["prudenziale"], terzo["con_proroga"]))
            scadenza_attuale = terzo["prudenziale"]
            passaggi = terzo["passaggi"]
            titolo_attuale = "Licenziamento: ricorso dopo il rifiuto della conciliazione (60 giorni)"
            norma_attuale = f"{NORMA_604}, secondo comma"

        risultato["scadenza_da_rispettare"] = fmt_date_it(scadenza_attuale)
        proposte.append(proposta(titolo_attuale, scadenza_attuale, norma_attuale))

    note.append(
        "Termini di decadenza di diritto sostanziale: niente sospensione feriale (art. 3 L. 742/1969 per le "
        "controversie di lavoro) e niente proroga del sabato, che vale solo per gli atti processuali (art. 155, quinto "
        "comma, c.p.c.)."
    )
    avvisi.extend([
        "La decorrenza è la ricezione della comunicazione scritta da parte del lavoratore: per la raccomandata conta la "
        "consegna o la compiuta giacenza, per la PEC la ricevuta di consegna. In caso di dubbio usa la data più anticipata.",
        "Le stesse decadenze valgono per tutti i casi di invalidità del licenziamento e per le altre ipotesi dell'art. 32, "
        "comma 3, L. 183/2010.",
        "Il calendario delle festività è quello nazionale: le festività patronali non sono considerate.",
    ])

    risultato.update({
        "termini": righe,
        "passaggi": passaggi,
        "scadenze_proposte": proposte,
        "notes": note,
        "warnings": avvisi,
        "sources": [
            fonte("Art. 6 L. 604/1966, testo vigente dal 24/07/2025 con le sentenze della Corte cost. 212/2020 e 111/2025", URL_604),
            fonte("Art. 32 L. 183/2010", URL_183, "10/10/2025"),
            fonte("Art. 3 L. 742/1969", URL_742),
        ],
    })
    return risultato
