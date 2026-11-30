"""Coppie di rimedi gemelli: strumenti che si chiedono con parole simili ma cambiano giudice, termine o lato.

Sbagliare fra due gemelli è l'errore più pericoloso del riconoscimento: l'opposizione al decreto ingiuntivo (quaranta
giorni, art. 641 c.p.c.) non è l'istanza sulla provvisoria esecuzione (artt. 648-649 c.p.c.); il reclamo cautelare
(quindici giorni, art. 669-terdecies c.p.c.) non è il ricorso cautelare; l'appello civile (artt. 325-327 c.p.c.) non è
quello penale (art. 585 c.p.p.) né quello tributario; il ricorso al prefetto (sessanta giorni, art. 203 c.d.s.) non è
quello al giudice di pace (trenta giorni, art. 7 d.lgs. 150/2011); chi agisce non ha il rimedio di chi subisce. Quando fra
i primi vicini della domanda ci sono due gemelli, Lex non sceglie da sola: chiede (riconoscimento.py, variante S), salvo
che il testo stesso sciolga il dubbio (lo strumento o la parte assistita sono scritti e le regole non vedono il gemello).

L'elenco viene da tre fonti:
1. ``CATEGORIE``: le famiglie di gemelli dichiarate qui, ognuna con il motivo (che cosa cambia);
2. ``lato.FAMIGLIE``: per ogni famiglia, ogni regola di chi agisce con ogni regola di chi subisce;
3. ``dati/coppie_gemelle.json``: le coppie ``contrasto_con`` dei dataset del classificatore (generate da
   ~/iusentra-controlli/lex/classificatore/coppie_gemelle.py), con almeno ``MINIMO_ESEMPI`` esempi (8: le confusioni
   più attestate; con 3 Lex chiede nell'86% dei casi della validazione, con 8 nel 74%, vedi riconoscimento.py).
Le voci equivalenti dei due cataloghi (classificatore.EQUIVALENTI) valgono come la stessa regola.
"""
from __future__ import annotations

import json
import os
from functools import lru_cache
from itertools import combinations
from pathlib import Path

FILE = Path(__file__).parent / "dati" / "coppie_gemelle.json"
MINIMO_ESEMPI = int(os.environ.get("LEX_GEMELLI_MINIMO_ESEMPI", "8"))

# (categoria, che cosa cambia, gruppi). Il motivo si mostra all'avvocato nella domanda di precisazione: non cita articoli
# (le norme le dà la regola scelta, verificate); gli articoli stanno nei commenti. Dentro una categoria è gemella ogni coppia presa da due gruppi diversi; con un
# solo gruppo, ogni coppia del gruppo.
CATEGORIE: tuple[tuple[str, str, tuple[tuple[str, ...], ...]], ...] = (
    # artt. 645 (quaranta giorni) e 642, 648, 649 c.p.c.
    ("monitorio", "opposizione al decreto ingiuntivo oppure istanza sulla provvisoria esecuzione: atti e termini diversi",
     (("opposizione_decreto_ingiuntivo", "mon_opposizione_di", "mon_opposizione_tardiva"), ("mon_provvisoria_esecuzione",))),
    # art. 669-terdecies c.p.c. (quindici giorni) contro artt. 669-bis, 700, 671 c.p.c.
    ("cautelare", "reclamo contro il provvedimento cautelare oppure ricorso cautelare originario: giudice e termine diversi",
     (("cau_reclamo",), ("cau_700", "cau_sequestro", "sequestro_conservativo", "sequestro_ante_causam", "cau_atp",
                         "cau_istruzione_preventiva", "pos_reintegrazione", "pos_manutenzione", "pos_nuova_opera_danno_temuto",
                         "amm_sospensiva", "sospensione_tributaria"))),
    # artt. 1418, 1425, 1447, 1453 c.c. contro art. 2932 c.c.
    ("contratto", "nullità, annullamento, rescissione o risoluzione del contratto oppure esecuzione in forma specifica: "
                  "domande opposte, con prescrizioni diverse",
     (("con_nullita",), ("con_annullamento",), ("con_rescissione",), ("con_risoluzione",), ("con_esecuzione_2932",))),
    # artt. 33-36 cod. consumo contro art. 1815 c.c. e l. 108/1996
    ("clausole", "clausole vessatorie del consumatore oppure usura o anatocismo: rimedi e prove diversi",
     (("cons_clausole_vessatorie",), ("ban_usura",), ("ban_anatocismo",))),
    # art. 203 c.d.s. (sessanta giorni) contro art. 204-bis c.d.s. e art. 7 d.lgs. 150/2011 (trenta giorni); art. 6 d.lgs. 150/2011
    ("sanzioni", "ricorso al prefetto oppure al giudice di pace, oppure opposizione all'ordinanza-ingiunzione: termini e "
                 "giudici diversi",
     (("cds_prefetto",), ("opposizione_verbale_cds",), ("ordinanza_ingiunzione",))),
    # artt. 325-327 c.p.c., 433 c.p.c., 585 c.p.p., 51 d.lgs. 546/1992, 29 c.p.a.
    ("impugnazioni", "grado e rito dell'impugnazione (appello o cassazione; civile, lavoro, penale, tributario o "
                     "amministrativo): termini e giudici diversi",
     (("civ_appello",), ("civ_cassazione",), ("civ_revocazione",), ("civ_opposizione_terzo",), ("appello_lavoro", "lav_appello"),
      ("appello_tributario",), ("ricorso_tributario",), ("pen_appello", "impugnazione_penale"), ("pen_cassazione",),
      ("pen_riesame",), ("ricorso_tar",), ("ricorso_straordinario",))),
    # artt. 444, 438, 464-bis c.p.p., 129-bis c.p.p.; artt. 131-bis, 162, 162-bis, 162-ter c.p.; art. 461 c.p.p.
    ("riti_penali", "riti alternativi, definizioni anticipate e difese dell'imputato: presupposti, termini e benefici diversi",
     (("pen_patteggiamento",), ("pen_abbreviato",), ("pen_messa_alla_prova",), ("pen_giustizia_riparativa",),
      ("pen_oblazione",), ("pen_tenuita",), ("pen_condotte_riparatorie",), ("pen_difesa_querelato",),
      ("pen_opposizione_decreto_penale",))),
    # artt. 124 e 152 c.p., 410 c.p.p.
    ("querela", "proporre la querela, rimetterla oppure opporsi all'archiviazione: atti e termini diversi",
     (("termine_querela", "pen_querela"), ("pen_remissione_querela",), ("pen_opposizione_archiviazione",))),
    # artt. 615, 617 (venti giorni), 619, 495, 481 c.p.c.
    ("opposizioni_esecutive", "opposizione all'esecuzione, agli atti esecutivi o di terzo, conversione del pignoramento, "
                              "efficacia del precetto: fasi e termini diversi dell'esecuzione",
     (("es_opposizione_esecuzione", "opposizione_precetto"), ("opposizione_atti_esecutivi",), ("es_opposizione_terzo",),
      ("es_conversione_pignoramento",), ("termini_precetto",))),
)


def _stessa(a: str, b: str) -> bool:
    from .classificatore import equivalenti

    return equivalenti(a, b)


@lru_cache(maxsize=1)
def coppie() -> dict[frozenset[str], str]:
    """Ogni coppia di gemelli con il suo motivo (categoria dichiarata, lato della parte o contrasto degli esempi)."""
    from .lato import ATTIVO, FAMIGLIE, PASSIVO

    out: dict[frozenset[str], str] = {}

    def aggiungi(a: str, b: str, motivo: str) -> None:
        if a != b and not _stessa(a, b):
            out.setdefault(frozenset((a, b)), motivo)

    for _nome, motivo, gruppi in CATEGORIE:
        if len(gruppi) == 1:
            for a, b in combinations(gruppi[0], 2):
                aggiungi(a, b, motivo)
        for g1, g2 in combinations(gruppi, 2):
            for a in g1:
                for b in g2:
                    aggiungi(a, b, motivo)
    for nome, lati in FAMIGLIE.items():
        for a in lati[ATTIVO]:
            for b in lati[PASSIVO]:
                aggiungi(a, b, f"chi agisce o chi subisce ({nome}): il rimedio cambia con la parte assistita")
    try:
        dati = json.loads(FILE.read_text(encoding="utf-8"))["coppie"]
    except (OSError, ValueError, KeyError):
        dati = []
    for c in dati:
        if c.get("esempi", 0) >= MINIMO_ESEMPI:
            aggiungi(c["a"], c["b"], "strumenti che gli esempi indicano come facili da confondere")
    return out


def gemelli(a: str | None, b: str | None) -> str | None:
    """Il motivo per cui a e b sono gemelli, o None. Vale anche attraverso le voci equivalenti dei due cataloghi."""
    if not a or not b or _stessa(a, b):
        return None
    tutte = coppie()
    diretto = tutte.get(frozenset((a, b)))
    if diretto:
        return diretto
    from .classificatore import EQUIVALENTI

    def classe(x: str) -> frozenset[str]:
        return next((g for g in EQUIVALENTI if x in g), frozenset((x,)))

    for x in classe(a):
        for y in classe(b):
            motivo = tutte.get(frozenset((x, y)))
            if motivo:
                return motivo
    return None


# Categorie in cui il testo non basta mai a sciogliere il dubbio: sul grado e sul rito dell'impugnazione anche vicini e
# regole concordi sbagliano (misura sulla validazione del 26/11: cassazione scambiata con l'appello di lavoro).
SEMPRE_DA_CHIEDERE = frozenset({"impugnazioni"})


@lru_cache(maxsize=1)
def _categoria_di() -> dict[frozenset[str], str]:
    out: dict[frozenset[str], str] = {}
    for nome, _motivo, gruppi in CATEGORIE:
        for g1, g2 in combinations(gruppi, 2):
            for a in g1:
                for b in g2:
                    out.setdefault(frozenset((a, b)), nome)
    return out


def sempre_da_chiedere(a: str, b: str) -> bool:
    """La coppia è di una categoria in cui si chiede sempre (anche attraverso le voci equivalenti)."""
    from .classificatore import EQUIVALENTI

    def classe(x: str) -> frozenset[str]:
        return next((g for g in EQUIVALENTI if x in g), frozenset((x,)))

    return any(_categoria_di().get(frozenset((x, y))) in SEMPRE_DA_CHIEDERE for x in classe(a) for y in classe(b))


def stesso_lato(a: str, b: str) -> bool | None:
    """Per due regole della stessa famiglia di lato.py: True se sono dello stesso lato, False se di lati opposti; None se
    non sono della stessa famiglia."""
    from .lato import famiglia

    fa, fb = famiglia(a), famiglia(b)
    if not fa or not fb or fa[0] != fb[0]:
        return None
    return fa[1] == fb[1]


def gemello_fra(primo: str | None, altri) -> tuple[str, str] | None:
    """Il primo fra ``altri`` che è gemello di ``primo``, con il motivo."""
    for x in altri:
        motivo = gemelli(primo, x)
        if motivo:
            return x, motivo
    return None
