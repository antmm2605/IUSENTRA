"""Garanzia per i vizi nella vendita: codice civile e codice del consumo vigente.

Base normativa (consultata il 30/11/2026):
- art. 1495 c.c. (archivio Normattiva, aggiornamento del 29/04/2026): il compratore decade dalla garanzia se non
  denuncia i vizi entro otto giorni dalla scoperta, salvo il diverso termine stabilito dalle parti o dalla legge; la
  denuncia non è necessaria se il venditore ha riconosciuto il vizio o l'ha occultato; l'azione si prescrive in ogni
  caso in un anno dalla consegna; il compratore convenuto per l'esecuzione può sempre far valere la garanzia, purché
  il vizio sia stato denunciato entro otto giorni dalla scoperta e prima dell'anno dalla consegna;
- D.Lgs. 206/2005, artt. 128 ss., nel testo del D.Lgs. 170/2021 (contratti conclusi dal 1° gennaio 2022, art. 2,
  comma 1, D.Lgs. 170/2021; www.normattiva.it, art. 133 vigente dal 22/10/2026):
  art. 133, comma 1: il venditore risponde dei difetti di conformità esistenti alla consegna che si manifestano entro
  due anni; comma 1-bis (D.Lgs. 176/2026, contratti conclusi dal 31 luglio 2026): se il rimedio è la riparazione, il
  periodo di responsabilità è esteso una volta di dodici mesi; comma 3: l'azione per i difetti non dolosamente
  occultati si prescrive in ventisei mesi dalla consegna; comma 4: per i beni usati le parti possono ridurre la
  responsabilità e la prescrizione fino a non meno di un anno; art. 135, comma 1: il difetto che si manifesta entro un
  anno dalla consegna si presume esistente a quella data. Il testo vigente degli artt. 128-135-vicies non prevede un
  termine di denuncia del difetto a carico del consumatore (verificato sull'archivio il 30/11/2026).
- Computo: art. 2963 c.c. (calendario comune; proroga del festivo per la prescrizione). Termini sostanziali: niente
  sospensione feriale né proroga del sabato.

I contratti di consumo conclusi prima del 1° gennaio 2022 restano regolati dal testo anteriore dell'art. 132, che il
calcolatore non computa (chiuso per impostazione).
"""
from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Mapping

from pct.calcolatori._base import clean_text, fmt_date_it, parse_date, safe_bool, safe_int
from pct.calcolatori._computo_termini import fonte, nota_proroga, proposta, riga, termine, termine_sostanziale

URL_1495 = "https://www.normattiva.it/uri-res/N2Ls?urn:nir:stato:regio.decreto:1942-03-16;262~art1495"
URL_2963 = "https://www.normattiva.it/uri-res/N2Ls?urn:nir:stato:regio.decreto:1942-03-16;262~art2963"
URL_133 = "https://www.normattiva.it/uri-res/N2Ls?urn:nir:stato:decreto.legislativo:2005-09-06;206~art133"
URL_135 = "https://www.normattiva.it/uri-res/N2Ls?urn:nir:stato:decreto.legislativo:2005-09-06;206~art135"
CONSUMO_DAL = date(2022, 1, 1)
RIPARAZIONE_DAL = date(2026, 7, 31)
# Tetto del termine di denuncia pattuito (art. 1495, primo comma, c.c.: «salvo il diverso termine stabilito dalle
# parti»): i patti sono di giorni o mesi; dieci anni (prescrizione ordinaria, art. 2946 c.c.) è il limite ragionevole.
MASSIMO_GIORNI_DENUNCIA = 3650


def _mesi(evento: date, mesi: int, norma: str, nome: str, *, proroga: bool = True) -> date:
    """Scadenza a mesi secondo il calendario comune; la proroga del festivo (art. 2963 c.c.) vale per la prescrizione,
    non per i periodi in cui il difetto deve manifestarsi (non sono termini per compiere un atto)."""
    return termine(evento, mesi, unita="months", proroga_festivo=proroga, norma=norma, nome=nome)["data"]


def _codice_civile(payload: Mapping[str, Any], consegna: date) -> Dict[str, Any]:
    scoperta = parse_date(payload.get("gv_data_scoperta"))
    giorni_denuncia = safe_int(payload.get("gv_giorni_denuncia_pattuiti")) or 8
    if giorni_denuncia < 1:
        raise ValueError("Il termine di denuncia pattuito deve essere di almeno un giorno.")
    if giorni_denuncia > MASSIMO_GIORNI_DENUNCIA:
        raise ValueError(f"Il termine di denuncia pattuito non può superare {MASSIMO_GIORNI_DENUNCIA} giorni (dieci anni): "
                         "un patto più lungo eccede la stessa prescrizione ordinaria (art. 2946 c.c.) e va verificato a mano.")
    righe: List[Dict[str, str]] = []
    note: List[str] = []
    proposte: List[Dict[str, str]] = []
    prescrizione = _mesi(consegna, 12, "art. 1495, terzo comma, c.c.", "Prescrizione dell'azione di garanzia")
    risultato: Dict[str, Any] = {"regime": "Codice civile (art. 1495 c.c.)", "data_consegna": fmt_date_it(consegna)}
    if scoperta is not None:
        if scoperta < consegna:
            raise ValueError("La scoperta del vizio non può precedere la consegna.")
        denuncia = termine_sostanziale(scoperta, giorni_denuncia, norma="art. 1495, primo comma, c.c.", nome="Denuncia dei vizi")
        righe.append(riga("Denuncia dei vizi al venditore", scoperta, f"{giorni_denuncia} giorni", denuncia["prudenziale"],
                          "art. 1495, primo comma, c.c."))
        risultato["termine_denuncia"] = fmt_date_it(denuncia["prudenziale"])
        note.extend(nota_proroga(denuncia["prudenziale"], denuncia["con_proroga"]))
        proposte.append(proposta("Vendita: denuncia dei vizi (art. 1495 c.c.)", denuncia["prudenziale"], "art. 1495 c.c."))
        if scoperta > prescrizione:
            note.append("Il vizio è stato scoperto dopo l'anno dalla consegna: l'azione di garanzia è già prescritta.")
    else:
        note.append("Indica la data della scoperta per calcolare il termine di denuncia di otto giorni.")
    righe.append(riga("Prescrizione dell'azione di garanzia", consegna, "1 anno", prescrizione, "art. 1495, terzo comma, c.c."))
    proposte.append(proposta("Vendita: prescrizione dell'azione di garanzia (art. 1495 c.c.)", prescrizione, "art. 1495 c.c."))
    risultato["prescrizione_azione"] = fmt_date_it(prescrizione)
    if giorni_denuncia != 8:
        note.append(f"Termine di denuncia pattuito dalle parti o previsto da una legge speciale: {giorni_denuncia} giorni.")
    note.extend([
        "La denuncia non è necessaria se il venditore ha riconosciuto il vizio o lo ha occultato (art. 1495, secondo comma).",
        "Il compratore convenuto per il pagamento può sempre opporre la garanzia, purché abbia denunciato il vizio entro "
        "otto giorni dalla scoperta e prima dell'anno dalla consegna.",
    ])
    risultato.update({"termini": righe, "scadenze_proposte": proposte, "notes": note,
                      "sources": [fonte("Art. 1495 c.c.", URL_1495, "29/04/2026"), fonte("Art. 2963 c.c.", URL_2963, "29/04/2026")]})
    return risultato


def _consumo(payload: Mapping[str, Any], consegna: date, contratto: date) -> Dict[str, Any]:
    usato = safe_bool(payload.get("gv_bene_usato"))
    riparazione = safe_bool(payload.get("gv_riparazione"))
    mesi_resp = safe_int(payload.get("gv_mesi_responsabilita_pattuiti")) or 24
    mesi_presc = safe_int(payload.get("gv_mesi_prescrizione_pattuiti")) or 26
    if not usato and (mesi_resp != 24 or mesi_presc != 26):
        raise ValueError("Le durate ridotte sono ammesse solo per i beni usati (art. 133, comma 4, codice del consumo).")
    if usato and (mesi_resp < 12 or mesi_presc < 12 or mesi_resp > 24 or mesi_presc > 26):
        raise ValueError("Per i beni usati le parti possono ridurre i termini fino a un anno, non sotto (art. 133, comma 4).")
    note: List[str] = []
    estensione = 0
    if riparazione:
        if contratto >= RIPARAZIONE_DAL:
            estensione = 12
            note.append("Bene riparato come rimedio: periodo di responsabilità esteso una volta di dodici mesi "
                        "(art. 133, comma 1-bis, contratti conclusi dal 31 luglio 2026).")
        else:
            note.append("L'estensione di dodici mesi dopo la riparazione (art. 133, comma 1-bis) vale per i contratti "
                        "conclusi dal 31 luglio 2026: qui non si applica.")
    norma_resp = "art. 133, " + ("commi 1 e 1-bis" if estensione else "comma 1") + ", D.Lgs. 206/2005"
    responsabilita = _mesi(consegna, mesi_resp + estensione, norma_resp, "Responsabilità del venditore", proroga=False)
    prescrizione = _mesi(consegna, mesi_presc, "art. 133, comma 3, D.Lgs. 206/2005", "Prescrizione dell'azione")
    presunzione = _mesi(consegna, 12, "art. 135, comma 1, D.Lgs. 206/2005", "Presunzione di preesistenza", proroga=False)
    righe = [
        riga("Il difetto deve manifestarsi entro", consegna, f"{mesi_resp + estensione} mesi", responsabilita, norma_resp),
        riga("Presunzione che il difetto esistesse alla consegna", consegna, "12 mesi", presunzione, "art. 135, comma 1, D.Lgs. 206/2005"),
        riga("Prescrizione dell'azione", consegna, f"{mesi_presc} mesi", prescrizione, "art. 133, comma 3, D.Lgs. 206/2005"),
    ]
    note.extend([
        "Il codice del consumo vigente non prevede un termine di denuncia del difetto a carico del consumatore.",
        "Il consumatore convenuto per l'esecuzione del contratto può sempre far valere i rimedi dell'art. 135-bis "
        "(art. 133, comma 3).",
        "La prescrizione di ventisei mesi non vale per i difetti dolosamente occultati dal venditore.",
    ])
    if usato:
        note.append(f"Bene usato con durate pattuite: responsabilità {mesi_resp} mesi, prescrizione {mesi_presc} mesi.")
    return {
        "regime": "Codice del consumo (artt. 128 ss. D.Lgs. 206/2005, testo del D.Lgs. 170/2021)",
        "data_contratto": fmt_date_it(contratto),
        "data_consegna": fmt_date_it(consegna),
        "venditore_responsabile_fino_al": fmt_date_it(responsabilita),
        "presunzione_di_preesistenza_fino_al": fmt_date_it(presunzione),
        "prescrizione_azione": fmt_date_it(prescrizione),
        "termini": righe,
        "scadenze_proposte": [proposta("Vendita al consumatore: prescrizione dell'azione (art. 133 cod. consumo)",
                                       prescrizione, "art. 133, comma 3, D.Lgs. 206/2005")],
        "notes": note,
        "sources": [fonte("Art. 133 D.Lgs. 206/2005", URL_133, "11/11/2026"), fonte("Art. 135 D.Lgs. 206/2005", URL_135, "11/11/2026"),
                    fonte("Art. 2963 c.c.", URL_2963, "29/04/2026")],
    }


def calcola(payload: Mapping[str, Any]) -> Dict[str, Any]:
    regime = clean_text(payload.get("gv_regime")).lower() or "codice_civile"
    if regime not in {"codice_civile", "consumatore"}:
        raise ValueError("Regime della vendita non riconosciuto.")
    consegna = parse_date(payload.get("gv_data_consegna"))
    if consegna is None:
        raise ValueError("Indica la data di consegna del bene: da lì decorrono la prescrizione e la garanzia.")
    if regime == "consumatore":
        contratto = parse_date(payload.get("gv_data_contratto"))
        if contratto is None:
            raise ValueError("Indica la data del contratto: stabilisce quale testo del codice del consumo si applica.")
        if contratto > consegna:
            raise ValueError("La consegna non può precedere la conclusione del contratto.")
        if contratto < CONSUMO_DAL:
            raise ValueError(
                "Contratto concluso prima del 1° gennaio 2022: si applica il testo dell'art. 132 del codice del consumo "
                "anteriore al D.Lgs. 170/2021, con un termine di denuncia, che il calcolatore non computa. Verifica il "
                "testo previgente su Normattiva."
            )
        risultato = _consumo(payload, consegna, contratto)
    else:
        risultato = _codice_civile(payload, consegna)
    risultato["warnings"] = [
        "Le date sono calcolate sui dati inseriti: la data di consegna" + (" e quella della scoperta vanno provate."
                                                                           if regime == "codice_civile" else " va provata."),
        "Le festività patronali non sono considerate.",
    ]
    return risultato


__all__ = ["calcola"]
