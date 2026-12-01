"""Il risultato del calcolatore in italiano, senza conoscere il singolo strumento.

Stesse regole della pagina Strumenti legali (``frontend/src/strumentiLegaliData.ts``):
valori sintetici, tabelle di dettaglio, note, avvertenze e fonti ufficiali.
Gli importi in euro, le date gg/mm/aaaa e i decimali con la virgola.
"""
from __future__ import annotations

import re
from typing import Any

_NON_SINTETICHE = {"notes", "warnings", "sources", "scadenze_proposte", "scadenza_iso", "note", "avvertenze"}
_ETICHETTE = {
    "capital": "Capitale", "covered_days": "Giorni coperti", "days": "Giorni",
    "days_inclusive": "Giorni contando entrambe le date", "end_date": "Data finale",
    "start_date": "Data iniziale", "label": "Descrizione", "mode": "Regime", "total_amount": "Totale dovuto",
    "total_interest": "Interessi totali", "segments": "Dettaglio per periodo", "from": "Dal", "to": "Al",
    "interest": "Interessi", "rate": "Tasso annuo", "reference_rate": "Tasso di riferimento",
    "eta": "Età", "perc_ip": "Invalidità permanente (punti)", "giorni_itt": "Giorni di inabilità totale",
    "giorni_itp": "Giorni di inabilità parziale", "perc_itp": "Percentuale dell'inabilità parziale",
    "totalOfficial": "Uffici nell’elenco ministeriale",
    "totalVisible": "Uffici mostrati",
    "primaryCount": "Uffici principali",
    "offices": "Uffici competenti",
    "name": "Nome", "address": "Indirizzo", "city": "Comune",
    "termine_base_anni": "Termine base (anni)",
    "data_prescrizione_base": "Data di prescrizione base",
    "data_prescrizione_massima": "Data di prescrizione massima",
    "totale": "Totale", "subtotale": "Subtotale", "variazione_perc": "Variazione",
}
_EURO = re.compile(r"(total|totale|importo|interest|interessi|amount|capital|valore|base|compens|quota|spese|contributo|imposta|anticipazione|ritenuta_fiscale|^ritenuta_acconto$|^incremento_mensile$|^prima_rata$|^seconda_rata$|^rigo_differenza$|^reddito_richiedente$|^redditi_conviventi$|^reddito_rilevante$|^limite_applicabile$|^bollo$|^detrazione$|^franchigia$|^rimborsi$|^rata_attuale$|^rata_nuova$|^risparmio_per_rata$|^rata$|^rata_iniziale$|^rata_finale$|^differenza$|netto|lordo|imponibile|^reddito$|^irpef_lorda$|^pensione_dante_causa$|^reversibilita_(?:lorda|spettante|mensile_13)$|^riduzione_cumulo$|^(?:disponibile|massa|relictum|debiti|donatum|per_testa)$|tariffa_oraria|^iva$|residuo|canone|indennit|somma)")
_TASSO = re.compile(r"(^rate$|^rendimento_.*_(annu[oa]|periodo)$|^taeg$|^taeg_preciso$|^tan$|tasso|aliquota|percent|^variazione_perc$|^tegm$|^soglia$|^quota_possesso$|^quota_perc$|^saggio_riferimento$|^variazione_foi$|^variazione_applicata$|^perc_adeguamento$)")
_DATA_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TECNICHE = re.compile(r"(^|_)(code|codice|id|url|mode|tipo|categoria|grado|valore_tipo)$")


def etichetta(chiave: str) -> str:
    if chiave in _ETICHETTE:
        return _ETICHETTE[chiave]
    testo = chiave.replace("_", " ").strip()
    return testo[:1].upper() + testo[1:]


def euro(valore: float) -> str:
    testo = f"{valore:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"€ {testo}"


def valore_leggibile(chiave: str, valore: Any) -> str:
    if isinstance(valore, bool):
        return "sì" if valore else "no"
    if isinstance(valore, (int, float)):
        if _TASSO.search(chiave):
            return f"{float(valore):g}".replace(".", ",") + "%"
        if _EURO.search(chiave) and chiave not in {"indice_base", "punti_totali", "media_anno_base", "anno_base", "mese_base", "totalOfficial", "totalVisible", "termine_base_anni"} and not chiave.endswith(("days", "giorni", "minuti")):
            return euro(float(valore))
        return f"{valore:g}".replace(".", ",") if isinstance(valore, float) else str(valore)
    testo = str(valore)
    if _DATA_ISO.match(testo):
        return f"{testo[8:10]}/{testo[5:7]}/{testo[:4]}"
    return testo


def righe_sintetiche(risultato: dict[str, Any], limite: int = 12) -> list[str]:
    righe: list[tuple[int, str]] = []
    for chiave, valore in risultato.items():
        if chiave in _NON_SINTETICHE or valore in (None, "", [], {}) or isinstance(valore, (dict, list)):
            continue
        if f"{chiave}_label" in risultato or (chiave == "mode" and "label" in risultato):
            continue  # c'è già l'etichetta italiana dello stesso dato
        # prima i risultati in euro, poi i dati usati: il totale non resta mai fuori dal limite
        importo = isinstance(valore, (int, float)) and not isinstance(valore, bool) and bool(_EURO.search(chiave))
        chiave_valore = "somma_pesi" if chiave == "totale_quote" and "riparto" in risultato else chiave
        principale = chiave in {"data_prescrizione_base", "data_prescrizione_massima", "termine_base_anni", "esito"}
        righe.append((0 if importo or principale else 1, f"- {etichetta(chiave.removesuffix('_label'))}: **{valore_leggibile(chiave_valore, valore)}**"))
    return [riga for _, riga in sorted(righe, key=lambda r: r[0])][:limite]


def _liste_di_voci(risultato: dict[str, Any]):
    """Gli elenchi di voci del risultato, anche dentro una sezione (es. «comma 3 → scenari»)."""
    for chiave, valore in risultato.items():
        if chiave in _NON_SINTETICHE or chiave == "scheda_di_calcolo":
            continue
        if isinstance(valore, list) and valore and all(isinstance(v, dict) for v in valore):
            yield chiave, valore
        elif isinstance(valore, dict):
            for interna, contenuto in valore.items():
                if isinstance(contenuto, list) and contenuto and all(isinstance(v, dict) for v in contenuto):
                    yield f"{chiave} {interna}", contenuto


_RIPARTO_UNITA = {"quota": "peso", "incidenza": "incidenza_percentuale"}


def tabella_dettaglio(risultato: dict[str, Any], massimo: int = 6, tabelle: int = 2) -> list[str]:
    righe: list[str] = []
    for numero, (chiave, voci) in enumerate(_liste_di_voci(risultato)):
        if numero >= tabelle:
            break
        if righe:
            righe.append("")
        righe.append(f"{etichetta(chiave)}:")
        for voce in voci[:massimo]:
            unita = _RIPARTO_UNITA if chiave == "riparto" else {"rata": "numero_rata"} if chiave == "piano" else {}
            parti = [f"{etichetta(k)} {valore_leggibile(unita.get(k, k), v)}" for k, v in voce.items()
                     if not isinstance(v, (dict, list)) and v not in (None, "")]
            righe.append("- " + ", ".join(parti[:6]))
        if len(voci) > massimo:
            righe.append(f"- … altre {len(voci) - massimo} righe nella pagina dello strumento.")
    return righe


def testi(risultato: dict[str, Any], chiave: str) -> list[str]:
    valore = risultato.get(chiave)
    return [str(v) for v in valore if isinstance(v, str) and v.strip()] if isinstance(valore, list) else []


def fonti(risultato: dict[str, Any]) -> list[dict[str, str]]:
    elenco = risultato.get("sources")
    if not isinstance(elenco, list):
        return []
    return [{"title": str(v.get("title") or ""), "url": str(v.get("url") or "")}
            for v in elenco if isinstance(v, dict) and v.get("url")]


__all__ = ["etichetta", "euro", "fonti", "righe_sintetiche", "tabella_dettaglio", "testi", "valore_leggibile"]
