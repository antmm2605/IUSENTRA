"""Azione revocatoria ordinaria: prescrizione quinquennale (art. 2903 c.c.) e azione esecutiva diretta (art. 2929-bis c.c.).

Base normativa (archivio Normattiva del software, aggiornamento del 29/04/2026, consultato il 30/11/2026):
- art. 2903 c.c.: l'azione revocatoria si prescrive in cinque anni dalla data dell'atto;
- art. 2935 c.c.: la prescrizione decorre dal giorno in cui il diritto può essere fatto valere. Cass. civ., sez. III,
  n. 4049 del 09/02/2023 (orientamento ripreso da Cass. n. 30319/2024 e n. 17477/2025, archivio SentenzeWeb del
  software): per l'atto soggetto a pubblicità la prescrizione decorre dal giorno in cui l'atto è stato reso pubblico
  con la trascrizione;
- artt. 2943, primo comma, e 2945, secondo comma, c.c.: la notificazione dell'atto introduttivo interrompe la
  prescrizione e il nuovo periodo non corre fino al passaggio in giudicato della sentenza;
- art. 2963 c.c.: computo a calendario comune, proroga del festivo;
- art. 2929-bis c.c.: contro l'atto a titolo gratuito, successivo al sorgere del credito, che costituisce un vincolo
  di indisponibilità o aliena beni immobili o mobili registrati, il creditore munito di titolo esecutivo può
  procedere a esecuzione senza la sentenza revocatoria se trascrive il pignoramento entro un anno dalla trascrizione
  dell'atto (il creditore anteriore può intervenire nell'esecuzione altrui entro lo stesso anno).

Il calcolatore della prescrizione civile ha un quinquennio generico ma non la decorrenza dalla trascrizione né
l'art. 2929-bis: per questo la revocatoria ha un calcolatore proprio. Non copre la revocatoria fallimentare o della
liquidazione giudiziale, che ha termini propri.
"""
from __future__ import annotations

from typing import Any, Dict, List, Mapping

from pct.calcolatori._base import fmt_date_it, parse_date, safe_bool
from pct.calcolatori._computo_termini import fonte, nota_proroga, proposta, riga, termine, termine_sostanziale

_CC = "https://www.normattiva.it/uri-res/N2Ls?urn:nir:stato:regio.decreto:1942-03-16;262~art"
AGG = "29/04/2026"


def calcola(payload: Mapping[str, Any]) -> Dict[str, Any]:
    atto = parse_date(payload.get("rev_data_atto"))
    if atto is None:
        raise ValueError("Indica la data dell'atto di disposizione da revocare.")
    trascrizione = parse_date(payload.get("rev_data_trascrizione"))
    if trascrizione is not None and trascrizione < atto:
        raise ValueError("La trascrizione non può precedere l'atto.")
    domanda = parse_date(payload.get("rev_data_notifica_domanda"))
    gratuito = safe_bool(payload.get("rev_atto_gratuito_registrato"))

    decorrenza = trascrizione or atto
    norma = "art. 2903 c.c." + ("; art. 2935 c.c. (Cass. n. 4049/2023)" if trascrizione else "")
    esito = termine(decorrenza, 60, unita="months", proroga_festivo=True, norma=norma, nome="Prescrizione dell'azione revocatoria")
    scadenza = esito["data"]
    righe: List[Dict[str, str]] = [riga("Prescrizione dell'azione revocatoria", decorrenza, "5 anni", scadenza, norma)]
    note: List[str] = []
    proposte: List[Dict[str, str]] = []
    risultato: Dict[str, Any] = {
        "data_atto": fmt_date_it(atto),
        "decorrenza_prescrizione": fmt_date_it(decorrenza),
        "prescrizione_azione": fmt_date_it(scadenza),
    }
    if trascrizione:
        note.append("Atto trascritto: la prescrizione decorre dalla trascrizione, quando l'atto è conoscibile dai terzi "
                    "(art. 2935 c.c.; Cass. n. 4049/2023).")
    else:
        note.append("Nessuna trascrizione indicata: la prescrizione decorre dalla data dell'atto (art. 2903 c.c.). Se "
                    "l'atto è soggetto a pubblicità, indica la data della trascrizione.")

    if domanda is not None:
        if domanda < atto:
            raise ValueError("La notificazione della domanda non può precedere l'atto.")
        if domanda <= scadenza:
            risultato["prescrizione_interrotta"] = True
            note.append(f"Domanda notificata il {fmt_date_it(domanda)}, prima della scadenza: la prescrizione è interrotta "
                        "e non corre fino al passaggio in giudicato della sentenza (artt. 2943 e 2945, secondo comma, c.c.).")
        else:
            risultato["prescrizione_interrotta"] = False
            note.append(f"Domanda notificata il {fmt_date_it(domanda)}, dopo la scadenza del {fmt_date_it(scadenza)}: "
                        "l'azione risulta prescritta, se il convenuto eccepisce la prescrizione.")
    else:
        proposte.append(proposta("Revocatoria ordinaria: prescrizione dell'azione (art. 2903 c.c.)", scadenza, "art. 2903 c.c."))

    if gratuito:
        if trascrizione is None:
            raise ValueError("Per l'esecuzione diretta dell'art. 2929-bis c.c. indica la data di trascrizione dell'atto.")
        esecuzione = termine_sostanziale(trascrizione, 12, unita="months", norma="art. 2929-bis c.c.",
                                         nome="Trascrizione del pignoramento")
        anno = esecuzione["prudenziale"]
        note.extend(nota_proroga(anno, esecuzione["con_proroga"]))
        righe.append(riga("Trascrizione del pignoramento senza revocatoria (o intervento del creditore anteriore)",
                          trascrizione, "1 anno", anno, "art. 2929-bis c.c."))
        risultato["termine_pignoramento_2929_bis"] = fmt_date_it(anno)
        proposte.append(proposta("Art. 2929-bis c.c.: trascrizione del pignoramento", anno, "art. 2929-bis c.c."))
        note.append("Atto gratuito su beni immobili o mobili registrati, successivo al credito: con il titolo esecutivo "
                    "si può pignorare senza la sentenza revocatoria, trascrivendo il pignoramento entro un anno dalla "
                    "trascrizione dell'atto (art. 2929-bis c.c.).")

    avvisi = [
        "Il calcolatore considera interruttiva solo la notificazione della domanda giudiziale: l'azione revocatoria "
        "non chiede una prestazione al terzo, e affidarsi a una diffida stragiudiziale è una scelta da valutare caso per "
        "caso.",
        "Non copre la revocatoria fallimentare o della liquidazione giudiziale, che ha termini propri.",
        "Le festività patronali non sono considerate.",
    ]
    risultato.update({
        "termini": righe,
        "scadenze_proposte": proposte,
        "notes": note,
        "warnings": avvisi,
        "sources": [fonte(f"Art. {n} c.c.", f"{_CC}{u}", AGG) for n, u in
                    (("2903", "2903"), ("2935", "2935"), ("2943", "2943"), ("2945", "2945"), ("2929-bis", "2929bis"),
                     ("2963", "2963"))],
    })
    return risultato


__all__ = ["calcola"]
