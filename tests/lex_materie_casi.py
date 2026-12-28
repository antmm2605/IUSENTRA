"""Verifica comune delle regole per materia dell'harness (fattispecie/materia_*.py).

Per ogni frase: la regola scelta deve essere quella attesa e la risposta deve uscire senza affermazioni tolte e senza
riferimenti non verificati. Se il passo d'ingresso (comprensione) non lascia ancora passare la frase, la si porta
all'harness come parere: l'ingresso è corretto a parte (lex/harness/comprensione.py) e qui si collauda la regola.
"""
from __future__ import annotations

import os

os.environ.setdefault("LEX_HARNESS_GIURISPRUDENZA", "0")
os.environ.setdefault("LEX_HARNESS_ARCHIVIO_VIVO", "0")


def risposta(frase: str):
    from lex.harness import rispondi
    from lex.harness.comprensione import Comprensione, atto_richiesto, comprendi

    c = comprendi(frase)
    if not c.per_harness or c.tipo == "norma":
        c = Comprensione("parere", c.atto or atto_richiesto(frase), c.racconto, True, ["collaudo della regola"])
    return rispondi(frase, comprensione=c)


# Strumenti coperti anche dalle regole di fattispecie/pubblico.py ed esecuzione.py (branch lex-regole): a parità di
# punteggio vince la regola che viene prima nell'elenco; entrambe sono risposte corrette sullo stesso strumento.
EQUIVALENTI = {
    "rc_sinistro": {"rc_sinistro_termini"},  # quanto aspettare prima della causa: art. 145 cod. ass. (letta il 27/12/2026)
    "pi_differenze_retributive": {"ricorso_dipendente_pubblico"}, "pi_competenza": {"ricorso_dipendente_pubblico"},
    "pi_esecuzione_pa": {"esecuzione_contro_pa", "ottemperanza"}, "prev_ricorso_amministrativo": {"ricorso_amministrativo_inps"},
    "prev_ricorso_giudiziale": {"ricorso_442"}, "es_pignoramento_terzi": {"pignoramento_terzi", "ar_terzo_pignorato"}, "es_ricerca_beni": {"ricerca_beni"},
    # Regola speciale per l'assegno stabilito e non versato (materia_domande_pratiche.py, 26/12/2026).
    "fam_mantenimento": {"fam_mantenimento_non_pagato", "fam_figlio_adulto", "ar_pagamento_diretto"},
    # Schede di base che rispondono alla domanda detta in generale, più precise dello strumento (lette il 27/12/2026).
    "con_annullamento": {"con_minorenne"}, "lav_appello": {"proc_sospensione_feriale"}, "loc_aggiornamento_istat": {"vy_cedolare"}, "cons_recesso": {"vs_porta_a_porta"},
    "civ_citazione": {"vy_costituzione_attore"}, "ban_usura": {"wc_usura"}, "str_transazione": {"con_impugnare_transazione"},
    "pen_querela": {"pen_querela_o_denuncia"}, "priv_reclamo_garante": {"priv_telefonate_pubblicita"},
    "fam_ordini_protezione": {"fam_violenza_in_casa"},
    # «Serve la mediazione?»: la scheda elenca le materie in cui è obbligatoria (art. 5 d.lgs. 28/2010).
    "suc_divisione": {"vg_mediazione", "vd_comunione"}, "rc_diffamazione": {"vg_mediazione"},
    # Argomenti nati per quel solo punto, letti il 27/12/2026: rispondono alla domanda e lo strumento intero resta a un clic.
    "civ_appello": {"ar_motivi_appello"}, "es_pignoramento_mobiliare": {"ar_pignoramento_non_iscritto"},
    "crisi_concordato_preventivo": {"ar_concordato_azioni_ferme"}, "con_nullita": {"con_nullo_o_annullabile"},
    "pen_appello": {"ar_mandato_impugnare"},
    "civ_cassazione": {"ar_cassazione_motivi", "ar_cassazione_deposito"}, "dr_usucapione": {"vg_mediazione", "ar_usucapione_mediazione", "ar_usucapione_dieci_anni"},
    "pen_remissione_querela": {"ar_querelante_assente"}, "pen_riesame": {"ar_sequestro_preventivo"},
    "suc_beneficio_inventario": {"ar_vivere_casa_defunto"},  # chi abita nella casa del defunto: tre mesi, art. 485 c.c.
    "lav_crediti": {"ar_buca_paga_sbagliata"}, "cons_clausole_vessatorie": {"ar_palestra_disdetta"},
    # Letti il 28/12/2026: tentativo obbligatorio al Corecom (l. 249/1997) e un sesto in meno a chi non appella l'abbreviato.
    "cons_adr": {"ar_conciliazione_telefono"}, "pen_abbreviato": {"ar_limiti_appello_abbreviato"},
}


def equivale(data: str, attesa: str) -> bool:
    """La stessa regola, o una che dà la stessa risposta: quelle qui sopra e i gruppi letti di ``dati/gemelli.txt``."""
    from lex.harness.decisione import gemelli

    return data == attesa or data in EQUIVALENTI.get(attesa, set()) or data in gemelli().get(attesa, ())


def controlla(frase: str, regola: str) -> None:
    r = risposta(frase)
    assert r is not None, f"nessuna regola per: {frase}"
    assert equivale(r.regola, regola), f"{frase} → {r.regola} (attesa {regola})"
    assert not r.affermazioni_tolte, r.affermazioni_tolte
    assert not r.citazioni_non_verificate, r.citazioni_non_verificate
